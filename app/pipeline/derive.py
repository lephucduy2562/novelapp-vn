"""Suy diễn bằng mã sau cập nhật sổ: chấm độ quan trọng sự kiện, bắt hồi quy và phục bút trùng."""

from __future__ import annotations

import json
import sqlite3
from typing import Any
import unicodedata

from app.storage.finding import replace_findings
from app.world import find_duplicate_open_foreshadows, refresh_story_event_status


_RECOVERY_PHRASES: tuple[str, ...] = (
    "lấy lại",
    "tìm lại",
    "nhặt lại",
    "nhận lại",
    "chuộc lại",
    "trả lại",
    "tìm thấy",
    "mua lại",
    "tặng lại",
    "giành lại",
    "đoạt lại",
    "khôi phục",
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _norm_item_value(text: str) -> str:
    nfc = _to_nfc(text).casefold()
    cleaned = "".join(
        " " if unicodedata.category(ch).startswith("P") else ch
        for ch in nfc
    )
    return " ".join(cleaned.split())


def _is_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _parse_json_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return {}
    return {}


def _parse_int_list(raw: Any) -> list[int]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return []
    if not isinstance(raw, list):
        return []
    return [int(x) for x in raw if _is_int(x) and x >= 1]


def _collect_accepted_proposal_event_ids(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> set[int]:
    rows = connection.execute(
        "SELECT p.payload_json "
        "FROM proposal p "
        "JOIN chapter_version cv ON cv.id = p.chapter_version_id "
        "WHERE cv.chapter_id = ? "
        "AND p.kind = 'core_change' "
        "AND p.status = 'accepted'",
        (chapter_id,),
    ).fetchall()
    matched: set[int] = set()
    for row in rows:
        payload = _parse_json_dict(row["payload_json"])
        matched.update(_parse_int_list(payload.get("evidence_story_event_ids")))
    return matched


def _collect_level2_state_event_ids(
    connection: sqlite3.Connection,
    chapter_version_id: int,
) -> set[int]:
    rows = connection.execute(
        "SELECT after_json "
        "FROM ledger_change "
        "WHERE chapter_version_id = ? AND target_table = 'state_row' "
        "AND action = 'insert' AND undone = 0",
        (chapter_version_id,),
    ).fetchall()
    matched: set[int] = set()
    for row in rows:
        obj = _parse_json_dict(row["after_json"])
        if obj.get("attr_key") in ("body", "role"):
            from_ev_id = obj.get("from_story_event_id")
            if _is_int(from_ev_id):
                matched.add(int(from_ev_id))
    return matched


def _derive_event_importance_in_tx(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_number: int,
    chapter_version_id: int,
) -> int:
    events = connection.execute(
        "SELECT id, kind, character_ids, importance, importance_source "
        "FROM story_event "
        "WHERE chapter_id = ? AND chapter_version_id = ? AND deleted = 0 "
        "ORDER BY id ASC",
        (chapter_id, chapter_version_id),
    ).fetchall()
    if not events:
        return 0

    level3_b_ids = _collect_accepted_proposal_event_ids(connection, chapter_id)
    level2_f_ids = _collect_level2_state_event_ids(connection, chapter_version_id)

    event_ids = [int(ev["id"]) for ev in events]
    event_char_ids_map: dict[int, set[int]] = {}
    all_char_ids: set[int] = set()
    for ev in events:
        ev_id = int(ev["id"])
        cid_set = set(_parse_int_list(ev["character_ids"]))
        event_char_ids_map[ev_id] = cid_set
        all_char_ids.update(cid_set)

    char_tier_by_id: dict[int, str] = {}
    if all_char_ids:
        char_placeholders = ", ".join("?" for _ in all_char_ids)
        for ch_row in connection.execute(
            f"SELECT id, tier FROM character WHERE id IN ({char_placeholders})",
            tuple(sorted(all_char_ids)),
        ).fetchall():
            char_tier_by_id[int(ch_row["id"])] = str(ch_row["tier"])

    ev_placeholders = ", ".join("?" for _ in event_ids)
    links_by_event: dict[int, list[sqlite3.Row]] = {}
    for lnk in connection.execute(
        f"SELECT el.story_event_id, cg.character_id AS goal_owner_id, "
        f"cg.status AS goal_status, cg.closed_chapter_number, ch.tier AS owner_tier "
        f"FROM event_link el "
        f"JOIN character_goal cg ON cg.id = el.target_id "
        f"JOIN character ch ON ch.id = cg.character_id "
        f"WHERE el.target_table = 'character_goal' "
        f"AND el.story_event_id IN ({ev_placeholders})",
        event_ids,
    ).fetchall():
        links_by_event.setdefault(int(lnk["story_event_id"]), []).append(lnk)

    level3_fact_ids: set[int] = set()
    level3_debt_ids: set[int] = set()
    level3_thread_close_ids: set[int] = set()
    thread_linked_event_ids: set[int] = set()
    for p_lnk in connection.execute(
        f"SELECT story_event_id, target_table, action "
        f"FROM event_link "
        f"WHERE target_table IN ('story_fact', 'foreshadow', 'plot_thread') "
        f"AND story_event_id IN ({ev_placeholders})",
        event_ids,
    ).fetchall():
        ev_id_val = int(p_lnk["story_event_id"])
        tbl = str(p_lnk["target_table"])
        act = p_lnk["action"]
        if tbl == "story_fact" and act == "knows":
            level3_fact_ids.add(ev_id_val)
        elif tbl == "foreshadow" and act in ("plant", "partial", "payoff"):
            level3_debt_ids.add(ev_id_val)
        elif tbl == "plot_thread":
            thread_linked_event_ids.add(ev_id_val)
            if act == "resolved":
                level3_thread_close_ids.add(ev_id_val)

    def _is_goal_open_in_chapter(lnk: sqlite3.Row) -> bool:
        if str(lnk["goal_status"]) == "active":
            return True
        closed_num = lnk["closed_chapter_number"]
        return _is_int(closed_num) and int(closed_num) == chapter_number

    updated_events = 0
    for ev in events:
        ev_id = int(ev["id"])
        ev_cids = event_char_ids_map[ev_id]
        links = links_by_event.get(ev_id, [])
        has_main_char = any(char_tier_by_id.get(cid) == "main" for cid in ev_cids)

        cond_b = ev_id in level3_b_ids
        cond_c = str(ev["kind"]) == "decision" and any(
            str(lnk["owner_tier"]) in ("main", "support") and int(lnk["goal_owner_id"]) in ev_cids
            for lnk in links
        )
        cond_plot_3 = (
            ev_id in level3_fact_ids
            or ev_id in level3_debt_ids
            or ev_id in level3_thread_close_ids
            or (
                str(ev["kind"]) == "decision"
                and has_main_char
                and ev_id in thread_linked_event_ids
            )
        )
        if cond_b or cond_c or cond_plot_3:
            computed = 3
        else:
            cond_d = has_main_char and any(_is_goal_open_in_chapter(lnk) for lnk in links)
            cond_e = any(
                _is_goal_open_in_chapter(lnk)
                and str(lnk["owner_tier"]) == "support"
                and int(lnk["goal_owner_id"]) in ev_cids
                for lnk in links
            )
            cond_f = ev_id in level2_f_ids
            if cond_d or cond_e or cond_f:
                computed = 2
            else:
                computed = 1

        old_imp = int(ev["importance"])
        imp_source = str(ev["importance_source"])
        if imp_source == "manual":
            continue
        new_imp = computed

        if new_imp != old_imp:
            connection.execute(
                "UPDATE story_event SET importance = ? WHERE id = ?",
                (new_imp, ev_id),
            )
            updated_events += 1

    return updated_events


def capture_ledger_snapshot(
    connection: sqlite3.Connection,
    book_id: int,
) -> dict[str, Any]:
    """Chụp nhanh trạng thái sổ hiện hành bằng khóa đóng trước khi áp thay đổi mới."""
    knowledge: dict[tuple[int, int], str] = {}
    for row in connection.execute(
        "SELECT ck.character_id, ck.story_fact_id, ck.status "
        "FROM character_knowledge ck "
        "JOIN character c ON c.id = ck.character_id "
        "JOIN story_fact sf ON sf.id = ck.story_fact_id "
        "WHERE c.book_id = ? AND c.deleted = 0 AND sf.deleted = 0",
        (book_id,),
    ).fetchall():
        knowledge[(int(row["character_id"]), int(row["story_fact_id"]))] = str(row["status"])

    foreshadows: dict[int, dict[str, Any]] = {}
    for row in connection.execute(
        "SELECT id, status, planted_chapter_number, label, content "
        "FROM foreshadow "
        "WHERE book_id = ? AND deleted = 0",
        (book_id,),
    ).fetchall():
        lbl = _to_nfc(str(row["label"] or row["content"] or "")).strip()
        foreshadows[int(row["id"])] = {
            "status": str(row["status"]),
            "planted_chapter_number": row["planted_chapter_number"],
            "label": lbl,
        }

    open_possessions: dict[tuple[int, str], dict[str, Any]] = {}
    closed_possessions: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for row in connection.execute(
        "SELECT sr.id, sr.subject_character_id, sr.value, sr.from_chapter_number, "
        "sr.to_chapter_number, sr.from_story_event_id "
        "FROM state_row sr "
        "JOIN character c ON c.id = sr.subject_character_id "
        "WHERE sr.book_id = ? AND c.deleted = 0 AND sr.attr_key = 'possession'",
        (book_id,),
    ).fetchall():
        cid = int(row["subject_character_id"])
        raw_val = _to_nfc(str(row["value"] or "")).strip()
        norm_val = _norm_item_value(raw_val)
        if not norm_val:
            continue
        item = {
            "id": int(row["id"]),
            "value": raw_val,
            "from_chapter_number": row["from_chapter_number"],
            "to_chapter_number": row["to_chapter_number"],
            "from_story_event_id": row["from_story_event_id"],
        }
        if row["to_chapter_number"] is None:
            open_possessions[(cid, norm_val)] = item
        else:
            closed_possessions.setdefault((cid, norm_val), []).append(item)

    return {
        "knowledge": knowledge,
        "foreshadows": foreshadows,
        "open_possessions": open_possessions,
        "closed_possessions": closed_possessions,
    }


def _event_mentions_recovery(
    event_text_norm: str,
    item_norm: str,
) -> bool:
    if item_norm not in event_text_norm:
        return False
    return any(phrase in event_text_norm for phrase in _RECOVERY_PHRASES)


def detect_ledger_regressions(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_id: int | None = None,
    chapter_version_id: int | None = None,
    *,
    before_snapshot: dict[str, Any] | None = None,
    write_findings: bool = True,
) -> list[dict[str, Any]]:
    """So bản chụp trước/sau (hoặc sổ hiện có) để bắt 4 loại hồi quy, ghi vào finding không chặn chương."""
    after_snap = capture_ledger_snapshot(connection, book_id)
    char_names: dict[int, str] = {
        int(r["id"]): _to_nfc(str(r["name"] or "")).strip()
        for r in connection.execute(
            "SELECT id, name FROM character WHERE book_id = ?",
            (book_id,),
        ).fetchall()
    }
    fact_labels: dict[int, str] = {
        int(r["id"]): _to_nfc(str(r["label"] or "")).strip()
        for r in connection.execute(
            "SELECT id, label FROM story_fact WHERE book_id = ?",
            (book_id,),
        ).fetchall()
    }

    chapter_number: int | None = None
    if chapter_id is not None:
        ch_row = connection.execute(
            "SELECT number, summarized_chapter_version_id FROM chapter WHERE id = ?",
            (chapter_id,),
        ).fetchone()
        if ch_row is not None:
            chapter_number = int(ch_row["number"])
            if chapter_version_id is None and ch_row["summarized_chapter_version_id"] is not None:
                chapter_version_id = int(ch_row["summarized_chapter_version_id"])

    findings_by_rule: dict[str, list[dict[str, Any]]] = {
        "REG_KNOWLEDGE_DOWNGRADE": [],
        "REG_DEBT_LIFECYCLE": [],
        "REG_LOST_ITEM_REUSED": [],
        "REG_ITEM_TRANSFER_UNCLOSED": [],
    }

    # 1. Kiến thức tụt bậc (knows -> suspects, believes_false hoặc không biết)
    if before_snapshot is not None:
        before_k = before_snapshot.get("knowledge") or {}
        after_k = after_snap["knowledge"]
        for (cid, fid), prev_status in sorted(before_k.items()):
            if prev_status != "knows":
                continue
            cur_status = after_k.get((cid, fid))
            if cur_status is None or cur_status in ("suspects", "believes_false"):
                cname = char_names.get(cid, f"C-{cid}")
                flabel = fact_labels.get(fid, f"F-{fid}")
                if cur_status is None:
                    cur_label = "không biết"
                elif cur_status == "suspects":
                    cur_label = "ngờ (suspects)"
                else:
                    cur_label = "tin sai (believes_false)"
                findings_by_rule["REG_KNOWLEDGE_DOWNGRADE"].append(
                    {
                        "source": "knowledge",
                        "rule_id": "REG_KNOWLEDGE_DOWNGRADE",
                        "error_code": "REG_KNOWLEDGE_DOWNGRADE",
                        "severity": "observe",
                        "start_offset": None,
                        "end_offset": None,
                        "excerpt": "",
                        "advice": (
                            f'Hồi quy ai biết gì: {cname} vốn đã biết "{flabel}" '
                            f"nhưng sau chương lại thành {cur_label}."
                        ),
                    }
                )
    else:
        lc_k_rows = connection.execute(
            "SELECT lc.before_json, lc.after_json "
            "FROM ledger_change lc "
            "JOIN chapter_version cv ON cv.id = lc.chapter_version_id "
            "JOIN chapter ch ON ch.id = cv.chapter_id "
            "WHERE ch.book_id = ? AND ch.deleted = 0 "
            "AND lc.target_table = 'character_knowledge' AND lc.undone = 0 "
            "ORDER BY lc.id ASC",
            (book_id,),
        ).fetchall()
        for row in lc_k_rows:
            b_obj = _parse_json_dict(row["before_json"])
            a_obj = _parse_json_dict(row["after_json"])
            if b_obj.get("status") == "knows" and a_obj.get("status") in (
                "suspects",
                "believes_false",
                None,
            ):
                cid = int(b_obj.get("character_id") or 0)
                fid = int(b_obj.get("story_fact_id") or 0)
                cname = char_names.get(cid, f"C-{cid}")
                flabel = fact_labels.get(fid, f"F-{fid}")
                findings_by_rule["REG_KNOWLEDGE_DOWNGRADE"].append(
                    {
                        "source": "knowledge",
                        "rule_id": "REG_KNOWLEDGE_DOWNGRADE",
                        "error_code": "REG_KNOWLEDGE_DOWNGRADE",
                        "severity": "observe",
                        "start_offset": None,
                        "end_offset": None,
                        "excerpt": "",
                        "advice": (
                            f'Hồi quy ai biết gì: {cname} vốn đã biết "{flabel}" '
                            f"nhưng bị hạ thành {a_obj.get('status') or 'không biết'}."
                        ),
                    }
                )

    # 2. Phục bút: đã giải bị mở lại, hoặc giải mà chưa từng gieo
    planted_fs_ids = {
        int(r[0])
        for r in connection.execute(
            "SELECT DISTINCT fe.foreshadow_id "
            "FROM foreshadow_event fe "
            "JOIN foreshadow f ON f.id = fe.foreshadow_id "
            "LEFT JOIN chapter c ON c.id = fe.chapter_id "
            "WHERE f.book_id = ? AND f.deleted = 0 "
            "AND fe.action IN ('plant', 'hint') "
            "AND (c.id IS NULL OR c.deleted = 0)",
            (book_id,),
        ).fetchall()
    }
    after_fs = after_snap["foreshadows"]
    reported_fs_reopened: set[int] = set()

    if before_snapshot is not None:
        before_fs = before_snapshot.get("foreshadows") or {}
        touched_in_ver: set[int] = set()
        if chapter_version_id is not None:
            touched_in_ver = {
                int(r[0])
                for r in connection.execute(
                    "SELECT DISTINCT foreshadow_id FROM foreshadow_event WHERE chapter_version_id = ?",
                    (chapter_version_id,),
                ).fetchall()
            }
        for fs_id, a_info in sorted(after_fs.items()):
            b_info = before_fs.get(fs_id)
            if (
                b_info is not None
                and b_info["status"] == "resolved"
                and (a_info["status"] in ("open", "partially") or fs_id in touched_in_ver)
            ):
                reported_fs_reopened.add(fs_id)
                findings_by_rule["REG_DEBT_LIFECYCLE"].append(
                    {
                        "source": "plot",
                        "rule_id": "REG_DEBT_LIFECYCLE",
                        "error_code": "REG_DEBT_LIFECYCLE",
                        "severity": "observe",
                        "start_offset": None,
                        "end_offset": None,
                        "excerpt": "",
                        "advice": (
                            f'Hồi quy phục bút: nợ D-{fs_id} "{a_info["label"]}" '
                            "vốn đã giải nhưng lại bị mở hoặc đụng lại."
                        ),
                    }
                )
            if a_info["status"] == "resolved" and (
                b_info is None or b_info["status"] != "resolved" or fs_id in touched_in_ver
            ):
                if a_info["planted_chapter_number"] is None and fs_id not in planted_fs_ids:
                    findings_by_rule["REG_DEBT_LIFECYCLE"].append(
                        {
                            "source": "plot",
                            "rule_id": "REG_DEBT_LIFECYCLE",
                            "error_code": "REG_DEBT_LIFECYCLE",
                            "severity": "observe",
                            "start_offset": None,
                            "end_offset": None,
                            "excerpt": "",
                            "advice": (
                                f'Hồi quy phục bút: nợ D-{fs_id} "{a_info["label"]}" '
                                "được đánh dấu đã giải nhưng chưa từng có lần gieo nào."
                            ),
                        }
                    )
    else:
        lc_fs_rows = connection.execute(
            "SELECT lc.target_id, lc.before_json, lc.after_json "
            "FROM ledger_change lc "
            "JOIN chapter_version cv ON cv.id = lc.chapter_version_id "
            "JOIN chapter ch ON ch.id = cv.chapter_id "
            "WHERE ch.book_id = ? AND ch.deleted = 0 "
            "AND lc.target_table = 'foreshadow' AND lc.undone = 0 "
            "ORDER BY lc.id ASC",
            (book_id,),
        ).fetchall()
        for row in lc_fs_rows:
            b_obj = _parse_json_dict(row["before_json"])
            a_obj = _parse_json_dict(row["after_json"])
            fs_id = int(row["target_id"])
            if (
                b_obj.get("status") == "resolved"
                and a_obj.get("status") in ("open", "partially")
                and fs_id not in reported_fs_reopened
            ):
                reported_fs_reopened.add(fs_id)
                lbl = _to_nfc(str(a_obj.get("label") or a_obj.get("content") or f"D-{fs_id}")).strip()
                findings_by_rule["REG_DEBT_LIFECYCLE"].append(
                    {
                        "source": "plot",
                        "rule_id": "REG_DEBT_LIFECYCLE",
                        "error_code": "REG_DEBT_LIFECYCLE",
                        "severity": "observe",
                        "start_offset": None,
                        "end_offset": None,
                        "excerpt": "",
                        "advice": (
                            f'Hồi quy phục bút: nợ D-{fs_id} "{lbl}" '
                            "từng ở trạng thái đã giải nhưng bị mở lại."
                        ),
                    }
                )
        for fs_id, a_info in sorted(after_fs.items()):
            if (
                a_info["status"] == "resolved"
                and a_info["planted_chapter_number"] is None
                and fs_id not in planted_fs_ids
            ):
                findings_by_rule["REG_DEBT_LIFECYCLE"].append(
                    {
                        "source": "plot",
                        "rule_id": "REG_DEBT_LIFECYCLE",
                        "error_code": "REG_DEBT_LIFECYCLE",
                        "severity": "observe",
                        "start_offset": None,
                        "end_offset": None,
                        "excerpt": "",
                        "advice": (
                            f'Hồi quy phục bút: nợ D-{fs_id} "{a_info["label"]}" '
                            "ở trạng thái đã giải nhưng chưa từng có lần gieo nào."
                        ),
                    }
                )

    # 3. Đồ vật đã mất hay đã hủy lại được dùng khi chưa có sự kiện lấy lại
    open_poss = after_snap["open_possessions"]
    closed_poss = after_snap["closed_possessions"]

    def _check_chapter_lost_items(
        target_ch_id: int,
        target_ch_num: int,
        target_ver_id: int,
    ) -> None:
        ch_events = connection.execute(
            "SELECT id, content, quote, character_ids "
            "FROM story_event "
            "WHERE chapter_id = ? AND chapter_version_id = ? AND deleted = 0 "
            "ORDER BY id ASC",
            (target_ch_id, target_ver_id),
        ).fetchall()
        ev_by_id = {int(ev["id"]): ev for ev in ch_events}

        for (cid, norm_val), closed_list in sorted(closed_poss.items()):
            if len(norm_val) < 3:
                continue
            closed_nums = [
                int(c["to_chapter_number"])
                for c in closed_list
                if c.get("to_chapter_number") is not None
            ]
            if not closed_nums:
                continue
            last_closed_num = max(closed_nums)
            display_item = closed_list[-1]["value"]
            cname = char_names.get(cid, f"C-{cid}")

            open_entry = open_poss.get((cid, norm_val))
            if open_entry is None:
                continue
            from_num = open_entry.get("from_chapter_number")
            from_ev_id = open_entry.get("from_story_event_id")
            if from_num is not None and int(from_num) == target_ch_num and last_closed_num <= target_ch_num:
                recovery_for_pair = False
                for ev in ch_events:
                    ev_cids = set(_parse_int_list(ev["character_ids"]))
                    if cid not in ev_cids and ev_cids:
                        continue
                    ev_text_norm = _norm_item_value(
                        f"{ev['content'] or ''} {ev['quote'] or ''}"
                    )
                    if _event_mentions_recovery(ev_text_norm, norm_val):
                        recovery_for_pair = True
                        break
                has_linked_recovery = False
                if from_ev_id is not None and int(from_ev_id) in ev_by_id:
                    linked_ev = ev_by_id[int(from_ev_id)]
                    linked_norm = _norm_item_value(
                        f"{linked_ev['content'] or ''} {linked_ev['quote'] or ''}"
                    )
                    if _event_mentions_recovery(linked_norm, norm_val):
                        has_linked_recovery = True
                if not recovery_for_pair and not has_linked_recovery:
                    findings_by_rule["REG_LOST_ITEM_REUSED"].append(
                        {
                            "source": "state",
                            "rule_id": "REG_LOST_ITEM_REUSED",
                            "error_code": "REG_LOST_ITEM_REUSED",
                            "severity": "observe",
                            "start_offset": None,
                            "end_offset": None,
                            "excerpt": "",
                            "advice": (
                                f'Hồi quy đồ vật: "{display_item}" của {cname} từng bị đóng ở chương '
                                f"{last_closed_num}, nay mở lại ở chương {target_ch_num} nhưng chưa có sự kiện lấy lại."
                            ),
                        }
                    )

    if chapter_id is not None and chapter_number is not None and chapter_version_id is not None:
        _check_chapter_lost_items(chapter_id, chapter_number, chapter_version_id)
    elif chapter_id is None:
        for ch_r in connection.execute(
            "SELECT id, number, summarized_chapter_version_id "
            "FROM chapter "
            "WHERE book_id = ? AND deleted = 0 AND summarized_chapter_version_id IS NOT NULL "
            "ORDER BY number ASC, id ASC",
            (book_id,),
        ).fetchall():
            _check_chapter_lost_items(
                int(ch_r["id"]),
                int(ch_r["number"]),
                int(ch_r["summarized_chapter_version_id"]),
            )

    # 4. Chuyển đồ sang người khác mà không đóng hàng của người trao
    holders_by_item: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for (cid, norm_val), info in sorted(open_poss.items()):
        if len(norm_val) < 3:
            continue
        holders_by_item.setdefault(norm_val, []).append((cid, info))

    for norm_val, holder_list in sorted(holders_by_item.items()):
        if len(holder_list) < 2:
            continue
        if before_snapshot is not None:
            before_open = before_snapshot.get("open_possessions") or {}
            newly_opened = [
                (cid, info)
                for cid, info in holder_list
                if (cid, norm_val) not in before_open
            ]
            still_open_old = [
                (cid, info)
                for cid, info in holder_list
                if (cid, norm_val) in before_open
            ]
            if not newly_opened:
                continue
            if still_open_old:
                holder_desc = ", ".join(char_names.get(cid, f"C-{cid}") for cid, _ in holder_list)
                display_item = newly_opened[0][1]["value"]
                findings_by_rule["REG_ITEM_TRANSFER_UNCLOSED"].append(
                    {
                        "source": "state",
                        "rule_id": "REG_ITEM_TRANSFER_UNCLOSED",
                        "error_code": "REG_ITEM_TRANSFER_UNCLOSED",
                        "severity": "observe",
                        "start_offset": None,
                        "end_offset": None,
                        "excerpt": "",
                        "advice": (
                            f'Hồi quy chuyển đồ: "{display_item}" vừa ghi cho người nhận mới '
                            f"nhưng vẫn còn đang mở ở nhiều người ({holder_desc})."
                        ),
                    }
                )
            elif len(newly_opened) >= 2:
                holder_desc = ", ".join(char_names.get(cid, f"C-{cid}") for cid, _ in holder_list)
                display_item = newly_opened[0][1]["value"]
                findings_by_rule["REG_ITEM_TRANSFER_UNCLOSED"].append(
                    {
                        "source": "state",
                        "rule_id": "REG_ITEM_TRANSFER_UNCLOSED",
                        "error_code": "REG_ITEM_TRANSFER_UNCLOSED",
                        "severity": "observe",
                        "start_offset": None,
                        "end_offset": None,
                        "excerpt": "",
                        "advice": (
                            f'Hồi quy chuyển đồ: "{display_item}" đang mở cùng lúc cho nhiều người ({holder_desc}).'
                        ),
                    }
                )
        else:
            holder_desc = ", ".join(char_names.get(cid, f"C-{cid}") for cid, _ in holder_list)
            display_item = holder_list[0][1]["value"]
            findings_by_rule["REG_ITEM_TRANSFER_UNCLOSED"].append(
                {
                    "source": "state",
                    "rule_id": "REG_ITEM_TRANSFER_UNCLOSED",
                    "error_code": "REG_ITEM_TRANSFER_UNCLOSED",
                    "severity": "observe",
                    "start_offset": None,
                    "end_offset": None,
                    "excerpt": "",
                    "advice": (
                        f'Hồi quy chuyển đồ: "{display_item}" đang mở cùng lúc ở nhiều người ({holder_desc}).'
                    ),
                }
            )

    if write_findings and chapter_version_id is not None:
        rule_source_map = {
            "REG_KNOWLEDGE_DOWNGRADE": "knowledge",
            "REG_DEBT_LIFECYCLE": "plot",
            "REG_LOST_ITEM_REUSED": "state",
            "REG_ITEM_TRANSFER_UNCLOSED": "state",
        }
        for rule_code, src in rule_source_map.items():
            replace_findings(
                connection,
                chapter_version_id,
                src,
                findings_by_rule[rule_code],
                rule_id=rule_code,
            )

    all_findings: list[dict[str, Any]] = []
    for items in findings_by_rule.values():
        all_findings.extend(items)
    return all_findings


def _derive_after_save_in_tx(
    connection: sqlite3.Connection,
    chapter_id: int,
    *,
    before_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Phần lõi suy diễn chạy trong giao dịch có sẵn (không tự commit)."""
    if not _is_int(chapter_id) or chapter_id < 1:
        raise ValueError(f"Mã chương không hợp lệ: '{chapter_id}'.")

    row = connection.execute(
        "SELECT id, book_id, number, summarized_chapter_version_id "
        "FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if row is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(row["book_id"])
    summarized_ver_id = row["summarized_chapter_version_id"]
    if not _is_int(summarized_ver_id):
        status_result = refresh_story_event_status(connection, book_id)
        return {
            "updated_events": 0,
            "status_changed": status_result["changed"],
        }

    chapter_number = int(row["number"])
    ver_id_int = int(summarized_ver_id)
    updated_events = _derive_event_importance_in_tx(
        connection,
        chapter_id,
        chapter_number,
        ver_id_int,
    )
    status_result = refresh_story_event_status(connection, book_id)
    if before_snapshot is not None:
        detect_ledger_regressions(
            connection,
            book_id,
            chapter_id,
            ver_id_int,
            before_snapshot=before_snapshot,
            write_findings=True,
        )
    created_fs_ids = {
        int(r[0])
        for r in connection.execute(
            "SELECT DISTINCT target_id "
            "FROM ledger_change "
            "WHERE chapter_version_id = ? "
            "AND target_table = 'foreshadow' "
            "AND action = 'insert' "
            "AND undone = 0",
            (ver_id_int,),
        ).fetchall()
    }
    created_fs_ids.update(
        int(r[0])
        for r in connection.execute(
            "SELECT id "
            "FROM foreshadow "
            "WHERE book_id = ? AND deleted = 0 "
            "AND (outline_chapter_id = ? OR (source = 'author' AND planted_chapter_number = ?))",
            (book_id, chapter_id, chapter_number),
        ).fetchall()
    )
    dup_debts = (
        [
            item
            for item in find_duplicate_open_foreshadows(connection, book_id)
            if item["foreshadow_id"] in created_fs_ids
            or item["existing_foreshadow_id"] in created_fs_ids
        ]
        if created_fs_ids
        else []
    )
    dup_findings = [
        {
            "source": "plot",
            "rule_id": "DUPLICATE_OPEN_DEBT",
            "error_code": "DUPLICATE_OPEN_DEBT",
            "severity": "observe",
            "start_offset": None,
            "end_offset": None,
            "excerpt": "",
            "advice": item["message"],
        }
        for item in dup_debts
    ]
    replace_findings(
        connection,
        ver_id_int,
        "plot",
        dup_findings,
        rule_id="DUPLICATE_OPEN_DEBT",
    )

    return {
        "updated_events": updated_events,
        "status_changed": status_result["changed"],
    }


def derive_after_save(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> dict[str, Any]:
    """Suy diễn độ quan trọng sự kiện cho một chương."""
    try:
        result = _derive_after_save_in_tx(connection, chapter_id)
        connection.commit()
        return result
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
