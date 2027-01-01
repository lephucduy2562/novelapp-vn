"""Vai consolidate: Gộp hồi, Gộp arc (kiểm, lọc, ghi kết quả và phát hiện lệch sổ)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any
import unicodedata

import httpx

from app.world.character_card import _snapshot_prompt_label
from app.api import _tag_error
from app.context_pack import (
    ContextBlock,
    DEFAULT_CONTEXT_BUDGET_CHARS,
    ROLE_PACKET_SPECS,
    RolePacket,
    apply_cross_block_references,
    assemble_role_packet,
)
from app.context_pack.builder import _register_role_builder_groups
from app.context_pack.candidates import (
    _fetch_book_character_pairs,
    _fetch_book_relations,
    _format_state_line,
    _ledger_row_effective,
)
from app.pipeline.plan_unit import (
    _clean_str,
    _format_block_with_fallback,
    _format_foreshadow_line,
    _get_plot_unit_row,
    _parse_prefixed_int_id,
)
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.pipeline.writing_step import call_role_json
from app.preset import get_effective_preset
from app.storage import get_book, get_chapter_version
from app.storage.finding import _insert_finding_row
from app.style_check import split_text_parts
from app.world import (
    get_setting_profile,
    list_characters,
    list_foreshadows,
    list_plot_threads,
    list_plot_units,
    list_state_rows,
    load_character_card_schema,
    refresh_story_event_status,
)
from app.world.plot_unit import _chapter_summary_sha256, _parse_cast_json

_ACT_SUMMARY_MAX_CHARS = 1500
_CHARACTER_NOW_MAX_CHARS = 800
_ARC_SO_FAR_MAX_CHARS = 2000
_ARC_SUMMARY_MAX_CHARS = 2000
_BOOK_SO_FAR_MAX_CHARS = 2500
_FINDING_EXCERPT_MAX_CHARS = 300

CONSOLIDATE_ACT_REQUIRED_TOP_KEYS: tuple[str, ...] = (
    "act_summary",
    "character_now",
    "ledger_mismatch",
    "arc_so_far",
)
CONSOLIDATE_ACT_JSON_SCHEMA: dict[str, Any] = {
    "act_summary": None,
    "character_now": [{"character": None, "text": None}],
    "ledger_mismatch": [{"row_id": None, "problem": None, "evidence": None}],
    "arc_so_far": None,
    "core_drafts": [{"character": None, "fields": {"*": None}}],
}

CONSOLIDATE_ARC_REQUIRED_TOP_KEYS: tuple[str, ...] = (
    "arc_summary",
    "book_so_far",
)
CONSOLIDATE_ARC_JSON_SCHEMA: dict[str, Any] = {
    "arc_summary": None,
    "book_so_far": None,
}


class _ConsolidateAIError(ValueError):
    """Lỗi khi AI trả kết quả gộp sai khuôn hai lần (API trả 502)."""


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _truncate_nfc(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = _to_nfc(value).strip()
    if len(cleaned) <= limit:
        return cleaned
    if limit <= 1:
        return "…" if limit == 1 else ""
    return cleaned[: limit - 1].rstrip() + "…"


def _parse_int_id_list(raw_cids: Any) -> list[int]:
    if isinstance(raw_cids, str) and raw_cids.strip():
        try:
            loaded = json.loads(raw_cids)
            raw_cids = loaded if isinstance(loaded, list) else []
        except json.JSONDecodeError:
            return []
    elif not isinstance(raw_cids, list):
        return []
    out: list[int] = []
    seen: set[int] = set()
    for item in raw_cids:
        if not isinstance(item, bool) and isinstance(item, int) and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _find_recently_promoted_characters(
    connection: sqlite3.Connection,
    book_id: int,
    act_id: int,
    all_chars: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Tìm nhân vật nâng hạng từ extra lên support/main từ lần gộp hồi gần nhất."""
    char_cols = {
        str(r[1])
        for r in connection.execute("PRAGMA table_info(character)").fetchall()
    }
    if "promoted_from_extra_at" not in char_cols:
        return []

    prev_row = connection.execute(
        "SELECT MAX(created_at) FROM consolidation "
        "WHERE book_id = ? AND level = 'act' AND undone = 0 AND plot_unit_id <> ?",
        (book_id, act_id),
    ).fetchone()
    prev_consolidated_at = str(prev_row[0]) if prev_row and prev_row[0] else None

    active_by_id = {int(c["id"]): c for c in all_chars}
    promo_rows = connection.execute(
        "SELECT id, promoted_from_extra_at FROM character "
        "WHERE book_id = ? AND deleted = 0 "
        "AND tier IN ('support', 'main') "
        "AND promoted_from_extra_at IS NOT NULL "
        "ORDER BY id ASC",
        (book_id,),
    ).fetchall()
    promoted: list[dict[str, Any]] = []
    for pr in promo_rows:
        cid = int(pr[0])
        promoted_at = str(pr[1])
        if cid not in active_by_id:
            continue
        if prev_consolidated_at is None or promoted_at > prev_consolidated_at:
            promoted.append(active_by_id[cid])
    return promoted


def _format_promoted_char_entry(
    connection: sqlite3.Connection,
    char: dict[str, Any],
    schema: dict[str, Any],
    book_id: int,
    act_id: int,
    act_chapters: list[dict[str, Any]],
    min_act_chap_num: int,
    eff_states_by_cid: dict[int, list[dict[str, Any]]],
    dialogues_by_ver: dict[int, list[str]],
) -> str:
    """Dựng hồ sơ và chất liệu trang truyện cho một nhân vật vừa được nâng hạng."""
    cid = int(char["id"])
    tier = str(char.get("tier") or "support")
    gender = char.get("gender")
    tiers_meta = schema.get("tiers") or {}
    tier_label = _clean_str((tiers_meta.get(tier) or {}).get("label")) or tier
    char_name = _clean_str(char.get("name"))
    lines = [f"- C-{cid} {char_name} (hạng mới: {tier_label})"]

    raw_core = char.get("core_json")
    core = raw_core if isinstance(raw_core, dict) else {}
    snap_val = _clean_str(core.get("snapshot"))
    if snap_val:
        snap_label = _snapshot_prompt_label(schema)
        lines.append(f"  {snap_label}: {snap_val}")

    lines.append("  Các phần hồ sơ:")
    for fld in schema.get("fields") or []:
        if tier not in (fld.get("tiers") or ()):
            continue
        fkey = str(fld["key"])
        flabel = _to_nfc(str(fld["label"]))
        fhint = _to_nfc(str(fld.get("hint") or "")).strip()
        if gender == "female" and "max_chars_female" in fld:
            cap = int(fld["max_chars_female"][tier])
        else:
            cap = int(fld["max_chars"][tier])
        lines.append(f"    - {flabel} ({fkey}, tối đa {cap} ký tự): {fhint}")
        existing_val = _clean_str(core.get(fkey))
        if existing_val:
            lines.append(f"      Chữ đang có: {existing_val}")

    # Sự kiện còn hiệu lực trong hồi; nếu trong hồi chưa có thì lấy tối đa 10 sự kiện gần nhất ở chương trước
    all_ev_rows = connection.execute(
        "SELECT se.id, se.chapter_id, se.content, se.character_ids, se.hidden_witness_ids, "
        "c.number AS chapter_number, c.plot_unit_id "
        "FROM story_event se "
        "JOIN chapter c ON c.id = se.chapter_id "
        "WHERE se.book_id = ? AND se.deleted = 0 AND c.deleted = 0 "
        "AND (se.chapter_version_id IS NULL OR se.chapter_version_id = c.summarized_chapter_version_id) "
        "ORDER BY c.number ASC, se.id ASC",
        (book_id,),
    ).fetchall()
    act_events: list[tuple[int, int, str, bool]] = []
    prior_events: list[tuple[int, int, str, bool]] = []
    for ev_r in all_ev_rows:
        p_cids = set(_parse_int_id_list(ev_r["character_ids"]))
        h_cids = set(_parse_int_id_list(ev_r["hidden_witness_ids"]))
        if cid not in p_cids and cid not in h_cids:
            continue
        is_hidden = cid not in p_cids and cid in h_cids
        item_tuple = (
            int(ev_r["id"]),
            int(ev_r["chapter_number"]),
            _clean_str(ev_r["content"]),
            is_hidden,
        )
        if ev_r["plot_unit_id"] == act_id:
            act_events.append(item_tuple)
        elif int(ev_r["chapter_number"]) < min_act_chap_num:
            prior_events.append(item_tuple)

    chosen_events = act_events if act_events else prior_events[-10:]
    if chosen_events:
        lines.append("  Sự kiện liên quan:")
        for ev_id, ch_num, ev_content, is_hidden in chosen_events:
            hidden_note = " (biết lén)" if is_hidden else ""
            lines.append(f"    - [E-{ev_id}] (Ch.{ch_num}){hidden_note} {ev_content}")

    knowhow_rows = [
        sr
        for sr in sorted(eff_states_by_cid.get(cid, []), key=lambda r: int(r["id"]))
        if str(sr.get("attr_key") or "") == "world_knowhow"
    ]
    if knowhow_rows:
        lines.append("  Hiểu biết đời thường đã lộ:")
        for sr in knowhow_rows:
            val_text = _clean_str(sr.get("value"))
            if val_text:
                lines.append(f"    - {val_text}")

    speech_lines: list[str] = []
    for ch in act_chapters:
        ver_id = ch.get("summarized_chapter_version_id") or ch.get("current_chapter_version_id")
        if ver_id is None:
            continue
        ver_id_int = int(ver_id)
        dialogues = dialogues_by_ver.get(ver_id_int)
        if dialogues is None:
            ver_row = get_chapter_version(connection, ver_id_int)
            raw_content = str(ver_row.get("content") or "") if ver_row else ""
            dialogues = [
                _clean_str(part.get("text"))
                for part in split_text_parts(raw_content)
                if part.get("text_part") == "dialogue"
            ]
            dialogues_by_ver[ver_id_int] = dialogues

        sp_rows = connection.execute(
            "SELECT dialogue_index FROM dialogue_speaker "
            "WHERE chapter_version_id = ? AND character_id = ? "
            "ORDER BY dialogue_index ASC",
            (ver_id_int, cid),
        ).fetchall()
        ch_num = int(ch["number"])
        for sp_r in sp_rows:
            d_idx = int(sp_r[0])
            if 1 <= d_idx <= len(dialogues) and dialogues[d_idx - 1]:
                speech_lines.append(f"    - (Ch.{ch_num}) {dialogues[d_idx - 1]}")
    if speech_lines:
        lines.append("  Lời thoại trong hồi:")
        lines.extend(speech_lines)

    return "\n".join(lines)


def _fetch_act_written_chapters(
    connection: sqlite3.Connection,
    book_id: int,
    act_id: int,
) -> list[dict[str, Any]]:
    cur = connection.execute(
        "SELECT id, number, title, summary, one_line, "
        "current_chapter_version_id, summarized_chapter_version_id "
        "FROM chapter "
        "WHERE book_id = ? AND plot_unit_id = ? AND deleted = 0 "
        "AND current_chapter_version_id IS NOT NULL "
        "ORDER BY number ASC, id ASC",
        (book_id, act_id),
    )
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _collect_act_prompt_parts(
    connection: sqlite3.Connection,
    unit: dict[str, Any],
    units: list[dict[str, Any]],
) -> dict[str, Any]:
    book_id = int(unit["book_id"])
    act_id = int(unit["id"])
    act_chapters = _fetch_act_written_chapters(connection, book_id, act_id)
    if unit["status"] != "closed" or not act_chapters:
        raise _tag_error(
            ValueError("Chỉ gộp được hồi đã đóng và có chương đã viết."),
            "ah_cons_need_closed",
        )

    act_chap_ids = {int(ch["id"]) for ch in act_chapters}
    act_chap_nums = {int(ch["number"]) for ch in act_chapters}
    max_chap_num = max(act_chap_nums)

    parent_id = unit.get("parent_id")
    parent_arc = (
        next(
            (u for u in units if int(u["id"]) == int(parent_id) and u.get("level") == "arc"),
            None,
        )
        if parent_id is not None
        else None
    )

    policy = ROLE_PACKET_SPECS["consolidate"]["trim_policy"]
    act_plan_threads_limit = int(policy["act_plan_and_threads_max_chars"])
    act_main_chars_limit = int(policy["act_main_characters_max_chars"])
    act_support_chars_limit = int(policy["act_support_characters_max_chars"])
    act_promoted_chars_limit = int(policy["act_promoted_characters_max_chars"])
    act_major_events_limit = int(policy["act_major_events_max_chars"])
    act_chap_summaries_limit = int(policy["act_chapter_summaries_max_chars"])

    prompt_template, prompt_ver = load_prompt_file("consolidate.md")

    # Khối 2: Kế hoạch của hồi
    plan_lines: list[str] = []
    title = _clean_str(unit.get("title"))
    if title:
        plan_lines.append(f"- Tên: {title}")
    purpose = _clean_str(unit.get("purpose"))
    if purpose:
        plan_lines.append(f"- Mục đích: {purpose}")
    end_state = _clean_str(unit.get("end_state"))
    if end_state:
        plan_lines.append(f"- Điều đổi sau hồi: {end_state}")
    turn = _clean_str(unit.get("turn"))
    if turn:
        plan_lines.append(f"- Điểm ngoặt: {turn}")
    stage_raw = _to_nfc(str(unit.get("stage_notes") or ""))
    stages = [line.strip() for line in stage_raw.splitlines() if line.strip()]
    if stages:
        plan_lines.append("- Các chặng:")
        for st in stages:
            plan_lines.append(f"  - {st}")
    block2 = _format_block_with_fallback("## Kế hoạch của hồi", plan_lines)

    # Khối 3: Tuyến và nợ truyện của hồi
    thread_debt_lines: list[str] = []
    for pt in list_plot_threads(connection, book_id):
        status = str(pt.get("status") or "")
        closed_num = pt.get("closed_chapter_number")
        if status in ("planned", "active") or (
            closed_num is not None and int(closed_num) in act_chap_nums
        ):
            pt_title = _clean_str(pt.get("title")) or "(chưa đặt tên)"
            thread_debt_lines.append(f"- T-{int(pt['id'])} {pt_title} — {status}")

    planned_fs_ids = {
        int(r[0])
        for r in connection.execute(
            "SELECT id FROM foreshadow WHERE book_id = ? AND planned_plot_unit_id = ? AND deleted = 0",
            (book_id, act_id),
        ).fetchall()
    }
    placeholders = ", ".join("?" for _ in act_chap_ids)
    touched_fs_ids = {
        int(r[0])
        for r in connection.execute(
            f"SELECT DISTINCT foreshadow_id FROM foreshadow_event WHERE chapter_id IN ({placeholders})",
            sorted(act_chap_ids),
        ).fetchall()
    }
    for fs in list_foreshadows(connection, book_id, include_deleted=False):
        fs_id = int(fs["id"])
        if fs_id in planned_fs_ids or fs_id in touched_fs_ids:
            thread_debt_lines.append(_format_foreshadow_line(fs))

    while thread_debt_lines:
        candidate_b3 = _format_block_with_fallback(
            "## Tuyến và nợ truyện của hồi", thread_debt_lines
        )
        if len(block2) + 2 + len(candidate_b3) <= act_plan_threads_limit:
            break
        thread_debt_lines.pop()
    block3 = _format_block_with_fallback(
        "## Tuyến và nợ truyện của hồi", thread_debt_lines
    )

    # Thu thập sự kiện mức 3 của hồi (còn hiệu lực theo phiên bản chương)
    ev_cur = connection.execute(
        "SELECT se.id, se.chapter_id, se.content, se.character_ids, c.number AS chapter_number "
        "FROM story_event se "
        "JOIN chapter c ON c.id = se.chapter_id "
        "WHERE se.book_id = ? "
        "AND se.deleted = 0 "
        "AND se.importance = 3 "
        "AND c.deleted = 0 "
        "AND c.plot_unit_id = ? "
        "AND c.current_chapter_version_id IS NOT NULL "
        "AND (se.chapter_version_id IS NULL OR se.chapter_version_id = c.summarized_chapter_version_id) "
        "ORDER BY c.number ASC, se.id ASC",
        (book_id, act_id),
    )
    ev_cols = [c[0] for c in ev_cur.description]
    raw_imp3_events = [dict(zip(ev_cols, r)) for r in ev_cur.fetchall()]

    imp3_count_by_cid: dict[int, int] = {}
    for ev in raw_imp3_events:
        raw_cids = ev.get("character_ids")
        parsed_cids: list[Any] = []
        if isinstance(raw_cids, str) and raw_cids.strip():
            try:
                loaded = json.loads(raw_cids)
                if isinstance(loaded, list):
                    parsed_cids = loaded
            except json.JSONDecodeError:
                parsed_cids = []
        elif isinstance(raw_cids, list):
            parsed_cids = raw_cids
        seen_in_ev: set[int] = set()
        for item in parsed_cids:
            if not isinstance(item, bool) and isinstance(item, int) and item not in seen_in_ev:
                seen_in_ev.add(item)
                imp3_count_by_cid[item] = imp3_count_by_cid.get(item, 0) + 1

    # Khối 4 & 5: Nhân vật chính & Nhân vật phụ có đổi lớn
    schema = load_character_card_schema()
    state_attrs = {
        str(k): _to_nfc(str(v))
        for k, v in ((schema.get("state") or {}).get("attrs") or {}).items()
    }
    profile = get_setting_profile(connection, book_id)
    all_chars = list_characters(connection, book_id)
    char_by_id = {int(c["id"]): c for c in all_chars}
    all_state_rows = list_state_rows(connection, book_id, open_only=False)
    all_pairs = _fetch_book_character_pairs(connection, book_id)
    all_relations = _fetch_book_relations(connection, book_id)

    eff_states_by_cid: dict[int, list[dict[str, Any]]] = {}
    for row in all_state_rows:
        if str(row.get("attr_key") or "") not in state_attrs:
            continue
        if _ledger_row_effective(row, max_chap_num + 1, None):
            eff_states_by_cid.setdefault(int(row["subject_character_id"]), []).append(row)

    eff_rels_by_dir: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for rel in all_relations:
        if _ledger_row_effective(rel, max_chap_num + 1, None):
            eff_rels_by_dir.setdefault(
                (int(rel["from_character_id"]), int(rel["to_character_id"])), []
            ).append(rel)

    pairs_by_cid: dict[int, list[dict[str, Any]]] = {}
    for pair in all_pairs:
        f_id = int(pair["first_character_id"])
        s_id = int(pair["second_character_id"])
        if f_id in char_by_id and s_id in char_by_id:
            pairs_by_cid.setdefault(f_id, []).append(pair)
            pairs_by_cid.setdefault(s_id, []).append(pair)

    def _format_char_block_entry(char: dict[str, Any]) -> tuple[str, dict[int, str]]:
        cid = int(char["id"])
        lines = [f"- C-{cid} {_clean_str(char.get('name'))}"]
        raw_core = char.get("core_json")
        core = raw_core if isinstance(raw_core, dict) else {}
        for fld in schema["fields"]:
            val = _clean_str(core.get(fld["key"]))
            if val:
                lines.append(f"  {fld['label']}: {val}")
        if str(char.get("tier") or "") == "extra":
            snap_val = _clean_str(core.get("snapshot"))
            if snap_val:
                snap_label = _snapshot_prompt_label(schema)
                lines.append(f"  {snap_label}: {snap_val}")
        old_now = _clean_str(char.get("now_text"))
        if old_now:
            lines.append(f"  Con người lúc này (cũ): {old_now}")
        c_rows = sorted(eff_states_by_cid.get(cid, []), key=lambda r: int(r["id"]))
        row_lines_map: dict[int, str] = {}
        for s_row in c_rows:
            s_line = _format_state_line(s_row, state_attrs, profile=profile)
            lines.append(f"  {s_line}")
            row_lines_map[int(s_row["id"])] = s_line
        for pair in pairs_by_cid.get(cid, ()):
            f_id = int(pair["first_character_id"])
            s_id = int(pair["second_character_id"])
            other_id = s_id if f_id == cid else f_id
            other_name = _clean_str(char_by_id[other_id].get("name"))
            shared_val = _clean_str(pair.get("shared_history"))
            pair_parts: list[str] = []
            if shared_val:
                pair_parts.append(shared_val)
            for dir_from, dir_to in ((cid, other_id), (other_id, cid)):
                dir_from_name = _clean_str(char_by_id[dir_from].get("name"))
                dir_to_name = _clean_str(char_by_id[dir_to].get("name"))
                for rel in eff_rels_by_dir.get((dir_from, dir_to), ()):
                    b_role = _clean_str(rel.get("bond_role"))
                    r_note = _clean_str(rel.get("note"))
                    if b_role and r_note:
                        pair_parts.append(f"{dir_from_name} → {dir_to_name} [{b_role}]: {r_note}")
                    elif b_role:
                        pair_parts.append(f"{dir_from_name} → {dir_to_name} [{b_role}]")
                    elif r_note:
                        pair_parts.append(f"{dir_from_name} → {dir_to_name}: {r_note}")
            if pair_parts:
                lines.append(f"  Thẻ đôi với C-{other_id} {other_name}: {'; '.join(pair_parts)}")
        return "\n".join(lines), row_lines_map

    # Khối 4: Nhân vật chính
    main_chars = sorted(
        (c for c in all_chars if str(c.get("tier") or "") == "main"),
        key=lambda c: int(c["id"]),
    )
    main_items: list[tuple[int, str, dict[int, str]]] = []
    for char in main_chars:
        entry_str, row_map = _format_char_block_entry(char)
        main_items.append((int(char["id"]), entry_str, row_map))
    while main_items:
        candidate_b4 = _format_block_with_fallback(
            "## Nhân vật chính", [it[1] for it in main_items]
        )
        if len(candidate_b4) <= act_main_chars_limit:
            break
        main_items.pop()
    block4 = _format_block_with_fallback(
        "## Nhân vật chính", [it[1] for it in main_items]
    )

    # Khối 5: Nhân vật phụ có đổi lớn trong hồi
    cast_data = _parse_cast_json(unit.get("cast_json"))
    focus_set = (
        {int(x) for x in (cast_data.get("focus") or [])}
        if cast_data is not None
        else set()
    )
    support_chars = [
        c
        for c in all_chars
        if str(c.get("tier") or "") == "support"
        and (int(c["id"]) in focus_set or imp3_count_by_cid.get(int(c["id"]), 0) > 0)
    ]
    support_chars.sort(
        key=lambda c: (
            0 if int(c["id"]) in focus_set else 1,
            -imp3_count_by_cid.get(int(c["id"]), 0),
            int(c["id"]),
        )
    )
    support_items: list[tuple[int, str, dict[int, str]]] = []
    for char in support_chars:
        entry_str, row_map = _format_char_block_entry(char)
        support_items.append((int(char["id"]), entry_str, row_map))
    while support_items:
        candidate_b5 = _format_block_with_fallback(
            "## Nhân vật phụ có đổi lớn trong hồi", [it[1] for it in support_items]
        )
        if len(candidate_b5) <= act_support_chars_limit:
            break
        support_items.pop()
    block5 = _format_block_with_fallback(
        "## Nhân vật phụ có đổi lớn trong hồi", [it[1] for it in support_items]
    )

    kept_char_ids: set[int] = set()
    kept_state_rows: dict[int, str] = {}
    for cid, _, row_map in main_items + support_items:
        kept_char_ids.add(cid)
        kept_state_rows.update(row_map)

    # Khối 5b: Người vừa được nâng hạng (nếu có; không có ai thì bỏ khối)
    min_act_chap_num = min(act_chap_nums)
    promoted_chars = _find_recently_promoted_characters(
        connection, book_id, act_id, all_chars
    )
    promoted_char_ids: set[int] = set()
    promoted_entries: list[str] = []
    dialogues_by_ver: dict[int, list[str]] = {}
    for p_char in promoted_chars:
        p_cid = int(p_char["id"])
        promoted_char_ids.add(p_cid)
        promoted_entries.append(
            _format_promoted_char_entry(
                connection,
                p_char,
                schema,
                book_id,
                act_id,
                act_chapters,
                min_act_chap_num,
                eff_states_by_cid,
                dialogues_by_ver,
            )
        )
    while len(promoted_entries) > 1:
        cand_promo = "## Người vừa được nâng hạng\n" + "\n\n".join(promoted_entries)
        if len(cand_promo) <= act_promoted_chars_limit:
            break
        promoted_entries.pop()
    block_promoted = (
        "## Người vừa được nâng hạng\n" + "\n\n".join(promoted_entries)
        if promoted_entries
        else ""
    )

    # Khối 6: Sự kiện bắt buộc
    event_items: list[tuple[int, str]] = []
    for ev in raw_imp3_events:
        ev_id = int(ev["id"])
        ch_num = int(ev["chapter_number"])
        ev_content = _clean_str(ev.get("content"))
        body_line = f"[E-{ev_id}] (chương {ch_num}) {ev_content}"
        event_items.append((ev_id, body_line))
    while event_items:
        candidate_b6 = _format_block_with_fallback(
            "## Sự kiện bắt buộc", [f"- {line}" for _, line in event_items]
        )
        if len(candidate_b6) <= act_major_events_limit:
            break
        event_items.pop()
    block6 = _format_block_with_fallback(
        "## Sự kiện bắt buộc", [f"- {line}" for _, line in event_items]
    )

    # Khối 7: Arc tới nay
    arc_so_far_old = _clean_str(parent_arc.get("summary_so_far")) if parent_arc is not None else ""
    block7 = _format_block_with_fallback(
        "## Arc tới nay", [arc_so_far_old] if arc_so_far_old else []
    )

    # Khối 8: Tóm tắt các chương của hồi
    chap_entries: list[dict[str, Any]] = []
    for ch in act_chapters:
        ch_num = int(ch["number"])
        s_text = _clean_str(ch.get("summary"))
        o_text = _clean_str(ch.get("one_line"))
        initial_text = s_text if s_text else o_text
        line_str = f"- Chương {ch_num}: {initial_text or '(chưa có)'}"
        chap_entries.append(
            {
                "number": ch_num,
                "used_summary": bool(s_text),
                "one_line": o_text,
                "line": line_str,
            }
        )

    def _b8_text() -> str:
        return _format_block_with_fallback(
            "## Tóm tắt các chương của hồi", [e["line"] for e in chap_entries]
        )

    if len(_b8_text()) > act_chap_summaries_limit:
        for entry in chap_entries:
            if entry["used_summary"] and entry["one_line"]:
                entry["line"] = f"- Chương {entry['number']}: {entry['one_line']}"
                entry["used_summary"] = False
                if len(_b8_text()) <= act_chap_summaries_limit:
                    break

    while chap_entries and len(_b8_text()) > act_chap_summaries_limit:
        chap_entries.pop(0)
    block8 = _b8_text()

    named_blocks: list[tuple[str, str]] = [
        ("role_prompt", prompt_template),
        ("act_plan", block2),
        ("act_open_threads_and_debts", block3),
        ("act_main_characters", block4),
        ("act_changed_support_characters", block5),
    ]
    if block_promoted:
        named_blocks.append(("act_promoted_characters", block_promoted))
    named_blocks.extend(
        [
            ("act_major_events", block6),
            ("arc_so_far", block7),
            ("act_chapter_summaries", block8),
        ]
    )

    return {
        "level": "act",
        "book_id": book_id,
        "unit": unit,
        "parent_arc": parent_arc,
        "act_chapters": act_chapters,
        "prompt_file": "consolidate.md",
        "prompt_version": prompt_ver,
        "blocks": [b for _, b in named_blocks],
        "named_blocks": named_blocks,
        "kept_char_ids": kept_char_ids,
        "kept_state_rows": kept_state_rows,
        "kept_required_events": event_items,
        "promoted_char_ids": promoted_char_ids,
        "char_by_id": char_by_id,
        "schema": schema,
    }


def _collect_arc_prompt_parts(
    connection: sqlite3.Connection,
    unit: dict[str, Any],
    units: list[dict[str, Any]],
) -> dict[str, Any]:
    book_id = int(unit["book_id"])
    arc_id = int(unit["id"])
    if unit["status"] != "closed":
        raise _tag_error(ValueError("Chỉ gộp được arc đã đóng."), "ah_cons_arc_need_closed")

    child_acts = [
        u
        for u in units
        if u.get("level") == "act"
        and u.get("parent_id") is not None
        and int(u["parent_id"]) == arc_id
    ]
    written_counts_by_act = {
        int(r[0]): int(r[1])
        for r in connection.execute(
            "SELECT plot_unit_id, COUNT(*) "
            "FROM chapter "
            "WHERE book_id = ? AND deleted = 0 "
            "AND current_chapter_version_id IS NOT NULL "
            "AND plot_unit_id IS NOT NULL "
            "GROUP BY plot_unit_id",
            (book_id,),
        ).fetchall()
    }
    written_act_ids: list[int] = []
    for act_u in child_acts:
        aid = int(act_u["id"])
        if written_counts_by_act.get(aid, 0) > 0:
            if act_u.get("consolidation_state") in ("none", None):
                raise _tag_error(
                    ValueError("Còn hồi chưa gộp: gộp hồi trước."),
                    "ah_cons_acts_first",
                )
            written_act_ids.append(aid)

    prompt_template, prompt_ver = load_prompt_file("consolidate_arc.md")

    # Khối 2: Tóm tắt các hồi của arc
    act_summary_lines: list[str] = []
    for idx, act_u in enumerate(child_acts, start=1):
        act_sum = _clean_str(act_u.get("summary"))
        if not act_sum:
            continue
        act_title = _clean_str(act_u.get("title"))
        prefix = f"Hồi {idx} {act_title}" if act_title else f"Hồi {idx}"
        act_summary_lines.append(f"- {prefix}: {act_sum}")
    block2 = _format_block_with_fallback(
        "## Tóm tắt các hồi của arc", act_summary_lines
    )

    # Khối 3: Arc tới nay
    arc_so_far = _clean_str(unit.get("summary_so_far"))
    block3 = _format_block_with_fallback(
        "## Arc tới nay", [arc_so_far] if arc_so_far else []
    )

    # Khối 4: Tóm tắt toàn truyện cũ
    book = get_book(connection, book_id)
    assert book is not None
    book_so_far_old = _clean_str(book.get("summary_so_far"))
    block4 = _format_block_with_fallback(
        "## Tóm tắt toàn truyện cũ", [book_so_far_old] if book_so_far_old else []
    )

    # Khối 5: Tuyến và nợ truyện chính còn mở
    open_lines: list[str] = []
    for pt in list_plot_threads(connection, book_id):
        status = str(pt.get("status") or "")
        if status in ("planned", "active"):
            pt_title = _clean_str(pt.get("title")) or "(chưa đặt tên)"
            open_lines.append(f"- T-{int(pt['id'])} {pt_title} — {status}")
    for fs in list_foreshadows(connection, book_id, include_deleted=False):
        if fs.get("weight") == "major" and fs.get("status") in ("open", "partially"):
            open_lines.append(_format_foreshadow_line(fs))
    arc_threads_limit = int(ROLE_PACKET_SPECS["consolidate"]["trim_policy"]["arc_threads_and_debts_max_chars"])
    while open_lines:
        candidate_b5 = _format_block_with_fallback(
            "## Tuyến và nợ truyện chính còn mở", open_lines
        )
        if len(candidate_b5) <= arc_threads_limit:
            break
        open_lines.pop()
    block5 = _format_block_with_fallback(
        "## Tuyến và nợ truyện chính còn mở", open_lines
    )

    named_blocks = [
        ("role_prompt", prompt_template),
        ("old_book_summary", block4),
        ("open_threads_and_major_debts", block5),
        ("act_summaries", block2),
        ("arc_so_far", block3),
    ]
    return {
        "level": "arc",
        "book_id": book_id,
        "book": book,
        "unit": unit,
        "written_act_ids": written_act_ids,
        "prompt_file": "consolidate_arc.md",
        "prompt_version": prompt_ver,
        "blocks": [b for _, b in named_blocks],
        "named_blocks": named_blocks,
    }


_CONSOLIDATE_BUILDER_GROUPS: frozenset[str] = frozenset(
    {
        "role_prompt",
        "old_book_summary",
        "open_threads_and_major_debts",
        "act_summaries",
        "act_plan",
        "act_open_threads_and_debts",
        "act_main_characters",
        "act_changed_support_characters",
        "act_promoted_characters",
        "act_major_events",
        "arc_so_far",
        "act_chapter_summaries",
    }
)
_register_role_builder_groups("consolidate", _CONSOLIDATE_BUILDER_GROUPS)


def _build_consolidate_packet_with_context(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    preset: dict[str, Any],
) -> tuple[RolePacket, dict[str, Any]]:
    unit = _get_plot_unit_row(connection, plot_unit_id)
    book_id = int(unit["book_id"])
    units = list_plot_units(connection, book_id)
    enriched_unit = next(
        (u for u in units if int(u["id"]) == int(plot_unit_id)), unit
    )

    if enriched_unit["level"] == "act":
        ctx = _collect_act_prompt_parts(connection, enriched_unit, units)
    elif enriched_unit["level"] == "arc":
        ctx = _collect_arc_prompt_parts(connection, enriched_unit, units)
    else:
        raise ValueError(f"Cấp đơn vị không hợp lệ: '{enriched_unit['level']}'.")

    spec_meta = {item["group"]: item for item in ROLE_PACKET_SPECS["consolidate"]["groups"]}
    pkt_blocks: list[ContextBlock] = []
    for group_name, raw_content in ctx["named_blocks"]:
        if group_name not in _CONSOLIDATE_BUILDER_GROUPS:
            raise _tag_error(
                ValueError(f"Nhóm '{group_name}' chưa được khai trong _CONSOLIDATE_BUILDER_GROUPS."),
                "er_app_file_broken",
            )
        m = spec_meta[group_name]
        content = (
            build_role_prompt("consolidate", [raw_content], preset)
            if group_name == "role_prompt"
            else raw_content
        )
        pkt_blocks.append(
            ContextBlock(
                group=group_name,
                stability=str(m["stability"]),
                content=content,
                droppable=bool(m["droppable"]),
                label=str(m["label"]),
            )
        )

    ref_blocks, ref_count = apply_cross_block_references("consolidate", pkt_blocks)
    packet = assemble_role_packet(
        "consolidate",
        ref_blocks,
        extra_log={"reference_count": ref_count},
    )

    budget_map = preset.get("context_budget_chars") if isinstance(preset, dict) else None
    if isinstance(budget_map, dict) and "consolidate" in budget_map:
        budget = int(budget_map["consolidate"])
    else:
        budget = int(DEFAULT_CONTEXT_BUDGET_CHARS["consolidate"])

    if len(packet.text) > budget:
        raise _tag_error(
            ValueError(
                f"Đầu vào gộp vượt trần {budget:,} ký tự (hiện {len(packet.text):,})."
            ),
            "er_input_over_budget",
            {"step": "Gộp hồi", "k": len(packet.text), "budget": budget},
        )
    ctx["enriched_unit"] = enriched_unit
    return packet, ctx


def _build_consolidate_prompt_with_context(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    preset: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    packet, ctx = _build_consolidate_packet_with_context(connection, plot_unit_id, preset)
    return packet.text, ctx


def build_consolidate_packet(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    preset: dict[str, Any],
) -> RolePacket:
    """Dựng gói đầu vào có nhãn và nhật ký cho vai consolidate (Gộp hồi hoặc Gộp arc)."""
    packet, _ = _build_consolidate_packet_with_context(connection, plot_unit_id, preset)
    return packet


def build_consolidate_prompt(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    preset: dict[str, Any],
) -> str:
    """Dựng đầu vào hoàn chỉnh cho vai consolidate (Gộp hồi hoặc Gộp arc)."""
    prompt, _ = _build_consolidate_prompt_with_context(connection, plot_unit_id, preset)
    return prompt


def check_consolidate(data: Any, level: str) -> list[dict[str, str]]:
    """Kiểm tra khuôn JSON AI trả cho vai consolidate (Gộp hồi hoặc Gộp arc)."""
    if level not in ("act", "arc"):
        raise ValueError(f"Cấp gộp không hợp lệ: '{level}'.")

    if not isinstance(data, dict):
        return [{"code": "CS1", "message": "Kết quả phải là một đối tượng JSON."}]

    from app.pipeline.json_normalize import filter_allowed_keys

    schema = (
        CONSOLIDATE_ACT_JSON_SCHEMA
        if level == "act"
        else CONSOLIDATE_ARC_JSON_SCHEMA
    )
    data = filter_allowed_keys(data, schema)

    errors: list[dict[str, str]] = []
    if level == "act":
        for req_key in CONSOLIDATE_ACT_REQUIRED_TOP_KEYS:
            if req_key not in data:
                errors.append(
                    {"code": "CS1", "message": f"Thiếu trường '{req_key}'."}
                )
        act_summary = data.get("act_summary")
        if "act_summary" in data and (not isinstance(act_summary, str) or not _to_nfc(act_summary).strip()):
            errors.append(
                {"code": "CS1", "message": "Trường 'act_summary' phải là chuỗi không trống."}
            )
        arc_so_far = data.get("arc_so_far")
        if "arc_so_far" in data and not isinstance(arc_so_far, str):
            errors.append(
                {"code": "CS1", "message": "Trường 'arc_so_far' phải là chuỗi."}
            )
        if "character_now" in data and not isinstance(data.get("character_now"), list):
            errors.append(
                {"code": "CS1", "message": "Trường 'character_now' phải là danh sách."}
            )
        if "ledger_mismatch" in data and not isinstance(data.get("ledger_mismatch"), list):
            errors.append(
                {"code": "CS1", "message": "Trường 'ledger_mismatch' phải là danh sách."}
            )
        if "core_drafts" in data:
            raw_drafts = data.get("core_drafts")
            if not isinstance(raw_drafts, list):
                errors.append(
                    {"code": "CS1", "message": "Trường 'core_drafts' phải là danh sách."}
                )
            else:
                for idx, d_item in enumerate(raw_drafts, start=1):
                    if not isinstance(d_item, dict):
                        errors.append(
                            {
                                "code": "CS1",
                                "message": f"core_drafts[{idx}] phải là đối tượng JSON.",
                            }
                        )
                        continue
                    if not isinstance(d_item.get("character"), str):
                        errors.append(
                            {
                                "code": "CS1",
                                "message": f"core_drafts[{idx}].character phải là chuỗi.",
                            }
                        )
                    raw_fields = d_item.get("fields")
                    if not isinstance(raw_fields, dict) or any(
                        not isinstance(fk, str) or not isinstance(fv, str)
                        for fk, fv in raw_fields.items()
                    ):
                        errors.append(
                            {
                                "code": "CS1",
                                "message": f"core_drafts[{idx}].fields phải là đối tượng chuỗi.",
                            }
                        )
    else:
        for req_key in CONSOLIDATE_ARC_REQUIRED_TOP_KEYS:
            if req_key not in data:
                errors.append(
                    {"code": "CS1", "message": f"Thiếu trường '{req_key}'."}
                )
        arc_summary = data.get("arc_summary")
        if "arc_summary" in data and (not isinstance(arc_summary, str) or not _to_nfc(arc_summary).strip()):
            errors.append(
                {"code": "CS1", "message": "Trường 'arc_summary' phải là chuỗi không trống."}
            )
        book_so_far = data.get("book_so_far")
        if "book_so_far" in data and (not isinstance(book_so_far, str) or not _to_nfc(book_so_far).strip()):
            errors.append(
                {"code": "CS1", "message": "Trường 'book_so_far' phải là chuỗi không trống."}
            )
    return errors


def _apply_act_consolidation(
    connection: sqlite3.Connection,
    ctx: dict[str, Any],
    raw_data: dict[str, Any],
) -> dict[str, Any]:
    from app.pipeline.json_normalize import filter_allowed_keys

    raw_data = filter_allowed_keys(raw_data, CONSOLIDATE_ACT_JSON_SCHEMA)
    book_id = int(ctx["book_id"])
    unit = ctx["enriched_unit"]
    act_id = int(unit["id"])
    parent_arc = ctx["parent_arc"]
    act_chapters = ctx["act_chapters"]
    kept_char_ids: set[int] = ctx["kept_char_ids"]
    kept_state_rows: dict[int, str] = ctx["kept_state_rows"]
    kept_required_events: list[tuple[int, str]] = ctx["kept_required_events"]
    promoted_char_ids: set[int] = ctx["promoted_char_ids"]
    char_by_id: dict[int, dict[str, Any]] = ctx["char_by_id"]
    schema: dict[str, Any] = ctx["schema"]

    act_summary = _truncate_nfc(raw_data.get("act_summary"), _ACT_SUMMARY_MAX_CHARS)
    arc_so_far = _truncate_nfc(raw_data.get("arc_so_far"), _ARC_SO_FAR_MAX_CHARS)

    # Kiểm tra độ phủ sự kiện bắt buộc sau khi cắt
    inserted_event_ids: list[int] = []
    for ev_id, body_line in kept_required_events:
        if f"[E-{ev_id}]" not in act_summary:
            act_summary = f"{act_summary}\n{body_line}"
            inserted_event_ids.append(ev_id)

    # Lọc character_now
    filtered_char_now: list[dict[str, Any]] = []
    seen_cids: set[int] = set()
    for item in raw_data.get("character_now", []):
        if not isinstance(item, dict):
            continue
        cid = _parse_prefixed_int_id(item.get("character"), "C")
        if cid is None or cid not in kept_char_ids or cid in seen_cids:
            continue
        now_val = _truncate_nfc(item.get("text"), _CHARACTER_NOW_MAX_CHARS)
        if not now_val:
            continue
        seen_cids.add(cid)
        filtered_char_now.append({"character_id": cid, "text": now_val})

    # Lọc ledger_mismatch
    valid_event_ids = {
        int(r[0])
        for r in connection.execute(
            "SELECT id FROM story_event WHERE book_id = ? AND deleted = 0",
            (book_id,),
        ).fetchall()
    }
    filtered_mismatches: list[dict[str, Any]] = []
    for item in raw_data.get("ledger_mismatch", []):
        if not isinstance(item, dict):
            continue
        row_id = _parse_prefixed_int_id(item.get("row_id"), "S")
        if row_id is None or row_id not in kept_state_rows:
            continue
        problem = _to_nfc(item.get("problem")).strip() if isinstance(item.get("problem"), str) else ""
        if not problem:
            continue
        ev_id = _parse_prefixed_int_id(item.get("evidence"), "E")
        if ev_id is not None and ev_id not in valid_event_ids:
            ev_id = None
        filtered_mismatches.append(
            {"row_id": row_id, "problem": problem, "evidence_id": ev_id}
        )

    # Lọc core_drafts: chỉ nhận nhân vật trong khối Người vừa được nâng hạng
    tier_valid_field_keys: dict[str, set[str]] = {
        tier_key: {
            str(fld["key"])
            for fld in (schema.get("fields") or [])
            if tier_key in (fld.get("tiers") or ())
        }
        for tier_key in ("main", "support")
    }
    filtered_core_drafts: list[dict[str, Any]] = []
    seen_draft_cids: set[int] = set()
    for d_item in raw_data.get("core_drafts") or []:
        if not isinstance(d_item, dict):
            continue
        cid = _parse_prefixed_int_id(d_item.get("character"), "C")
        if cid is None or cid not in promoted_char_ids or cid in seen_draft_cids:
            continue
        raw_fields = d_item.get("fields")
        if not isinstance(raw_fields, dict):
            continue
        char_tier = str((char_by_id.get(cid) or {}).get("tier") or "support")
        allowed_keys = tier_valid_field_keys.get(char_tier, set())
        cleaned_fields: dict[str, str] = {}
        for raw_fk, raw_fv in raw_fields.items():
            if not isinstance(raw_fk, str) or not isinstance(raw_fv, str):
                continue
            fk = _to_nfc(raw_fk).strip()
            fv = _to_nfc(raw_fv).strip()
            if fk in allowed_keys and fv:
                cleaned_fields[fk] = fv
        if not cleaned_fields:
            continue
        seen_draft_cids.add(cid)
        filtered_core_drafts.append({"character_id": cid, "fields": cleaned_fields})

    snapshot_chapters = [
        {
            "chapter_id": int(ch["id"]),
            "summarized_chapter_version_id": (
                int(ch["summarized_chapter_version_id"])
                if ch["summarized_chapter_version_id"] is not None
                else None
            ),
            "summary_sha256": _chapter_summary_sha256(ch.get("summary")),
        }
        for ch in act_chapters
    ]
    input_obj = {"chapters": snapshot_chapters}
    target_chapter_version_id = int(act_chapters[-1]["current_chapter_version_id"])
    act_display_title = _clean_str(unit.get("display_title")) or f"Hồi #{act_id}"

    now_iso = _utc_now_iso()
    try:
        old_act_row = connection.execute(
            "SELECT summary FROM plot_unit WHERE id = ?",
            (act_id,),
        ).fetchone()
        old_act_summary = str(old_act_row[0]) if old_act_row is not None else ""

        before_plot_unit: dict[str, dict[str, str]] = {
            str(act_id): {"summary": old_act_summary}
        }
        after_plot_unit: dict[str, dict[str, str]] = {
            str(act_id): {"summary": act_summary}
        }
        connection.execute(
            "UPDATE plot_unit SET summary = ? WHERE id = ?",
            (act_summary, act_id),
        )

        effective_arc_so_far = ""
        if parent_arc is not None:
            arc_id = int(parent_arc["id"])
            old_arc_row = connection.execute(
                "SELECT summary_so_far FROM plot_unit WHERE id = ?",
                (arc_id,),
            ).fetchone()
            old_arc_so_far = str(old_arc_row[0]) if old_arc_row is not None else ""
            if arc_so_far:
                before_plot_unit[str(arc_id)] = {"summary_so_far": old_arc_so_far}
                after_plot_unit[str(arc_id)] = {"summary_so_far": arc_so_far}
                connection.execute(
                    "UPDATE plot_unit SET summary_so_far = ? WHERE id = ?",
                    (arc_so_far, arc_id),
                )
                effective_arc_so_far = arc_so_far
            else:
                effective_arc_so_far = old_arc_so_far

        before_chars: dict[str, str] = {}
        after_chars: dict[str, str] = {}
        for c_item in filtered_char_now:
            cid = int(c_item["character_id"])
            new_now = str(c_item["text"])
            old_c_row = connection.execute(
                "SELECT now_text FROM character WHERE id = ?",
                (cid,),
            ).fetchone()
            if old_c_row is None:
                continue
            before_chars[str(cid)] = str(old_c_row[0])
            after_chars[str(cid)] = new_now
            connection.execute(
                "UPDATE character SET now_text = ? WHERE id = ?",
                (new_now, cid),
            )

        connection.execute(
            "DELETE FROM finding "
            "WHERE chapter_version_id = ? AND source = 'state' AND rule_id = 'CS2'",
            (target_chapter_version_id,),
        )
        for m_item in filtered_mismatches:
            row_id = int(m_item["row_id"])
            excerpt = _truncate_nfc(kept_state_rows[row_id], _FINDING_EXCERPT_MAX_CHARS)
            advice = f"Gộp {act_display_title}: {m_item['problem']}"
            if m_item["evidence_id"] is not None:
                advice += f" (sự kiện E-{int(m_item['evidence_id'])})"
            _insert_finding_row(
                connection,
                target_chapter_version_id,
                {
                    "source": "state",
                    "rule_id": "CS2",
                    "severity": "suggest",
                    "start_offset": None,
                    "end_offset": None,
                    "excerpt": excerpt,
                    "advice": advice,
                },
            )

        before_obj: dict[str, Any] = {"plot_unit": before_plot_unit}
        after_obj: dict[str, Any] = {"plot_unit": after_plot_unit}
        if before_chars:
            before_obj["character"] = before_chars
            after_obj["character"] = after_chars

        cons_cur = connection.execute(
            "INSERT INTO consolidation ("
            "book_id, plot_unit_id, level, before_json, after_json, input_json, undone, created_at"
            ") VALUES (?, ?, 'act', ?, ?, ?, 0, ?)",
            (
                book_id,
                act_id,
                json.dumps(before_obj, ensure_ascii=False),
                json.dumps(after_obj, ensure_ascii=False),
                json.dumps(input_obj, ensure_ascii=False),
                now_iso,
            ),
        )
        consolidation_id = int(cons_cur.lastrowid)

        # Xóa core_draft pending cũ của cùng hồi và tạo bộ mới cho người chưa duyệt/bỏ qua
        connection.execute(
            "DELETE FROM proposal "
            "WHERE book_id = ? AND kind = 'core_draft' AND status = 'pending' "
            "AND json_valid(payload_json) "
            "AND json_extract(payload_json, '$.plot_unit_id') = ?",
            (book_id, act_id),
        )
        done_draft_cids: set[int] = set()
        if filtered_core_drafts:
            done_rows = connection.execute(
                "SELECT p.character_id, json_extract(p.payload_json, '$.consolidation_id') "
                "FROM proposal p "
                "WHERE p.book_id = ? AND p.kind = 'core_draft' "
                "AND p.status IN ('accepted', 'dismissed') "
                "AND p.character_id IS NOT NULL "
                "AND json_valid(p.payload_json) "
                "AND json_extract(p.payload_json, '$.plot_unit_id') = ?",
                (book_id, act_id),
            ).fetchall()
            active_cons_ids = {
                int(r[0])
                for r in connection.execute(
                    "SELECT id FROM consolidation WHERE book_id = ? AND plot_unit_id = ? AND undone = 0",
                    (book_id, act_id),
                ).fetchall()
            }
            for dr in done_rows:
                ref_cid = dr[0]
                ref_cons = dr[1]
                if (
                    ref_cid is not None
                    and ref_cons is not None
                    and int(ref_cons) in active_cons_ids
                ):
                    done_draft_cids.add(int(ref_cid))

        core_draft_count = 0
        for d_item in filtered_core_drafts:
            cid = int(d_item["character_id"])
            if cid in done_draft_cids:
                continue
            draft_payload = {
                "fields": d_item["fields"],
                "consolidation_id": consolidation_id,
                "plot_unit_id": act_id,
                "plot_unit_title": act_display_title,
            }
            connection.execute(
                "INSERT INTO proposal ("
                "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
                ") VALUES (?, ?, 'core_draft', ?, ?, 'pending', ?)",
                (
                    book_id,
                    target_chapter_version_id,
                    cid,
                    json.dumps(draft_payload, ensure_ascii=False),
                    now_iso,
                ),
            )
            core_draft_count += 1

        refresh_story_event_status(connection, book_id)
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    book_row = get_book(connection, book_id)
    current_book_so_far = (
        _clean_str(book_row.get("summary_so_far")) if book_row is not None else ""
    )
    return {
        "consolidation_id": consolidation_id,
        "level": "act",
        "summary": act_summary,
        "summary_so_far": effective_arc_so_far,
        "book_so_far": current_book_so_far,
        "character_now": filtered_char_now,
        "mismatch_count": len(filtered_mismatches),
        "core_draft_count": core_draft_count,
        "inserted_event_ids": inserted_event_ids,
    }


def _apply_arc_consolidation(
    connection: sqlite3.Connection,
    ctx: dict[str, Any],
    raw_data: dict[str, Any],
) -> dict[str, Any]:
    from app.pipeline.json_normalize import filter_allowed_keys

    raw_data = filter_allowed_keys(raw_data, CONSOLIDATE_ARC_JSON_SCHEMA)
    book_id = int(ctx["book_id"])
    unit = ctx["enriched_unit"]
    arc_id = int(unit["id"])
    written_act_ids: list[int] = ctx["written_act_ids"]

    arc_summary = _truncate_nfc(raw_data.get("arc_summary"), _ARC_SUMMARY_MAX_CHARS)
    book_so_far = _truncate_nfc(raw_data.get("book_so_far"), _BOOK_SO_FAR_MAX_CHARS)

    act_consolidation_ids: list[int] = []
    for aid in written_act_ids:
        row = connection.execute(
            "SELECT id FROM consolidation "
            "WHERE plot_unit_id = ? AND undone = 0 "
            "ORDER BY id DESC LIMIT 1",
            (aid,),
        ).fetchone()
        if row is not None:
            act_consolidation_ids.append(int(row[0]))

    input_obj = {"act_consolidation_ids": act_consolidation_ids}
    now_iso = _utc_now_iso()

    try:
        old_arc_row = connection.execute(
            "SELECT summary, summary_so_far FROM plot_unit WHERE id = ?",
            (arc_id,),
        ).fetchone()
        old_arc_summary = str(old_arc_row[0]) if old_arc_row is not None else ""
        kept_arc_so_far = str(old_arc_row[1]) if old_arc_row is not None else ""

        old_book_row = connection.execute(
            "SELECT summary_so_far FROM book WHERE id = ?",
            (book_id,),
        ).fetchone()
        old_book_so_far = str(old_book_row[0]) if old_book_row is not None else ""

        connection.execute(
            "UPDATE plot_unit SET summary = ? WHERE id = ?",
            (arc_summary, arc_id),
        )
        connection.execute(
            "UPDATE book SET summary_so_far = ? WHERE id = ?",
            (book_so_far, book_id),
        )

        before_obj = {
            "plot_unit": {str(arc_id): {"summary": old_arc_summary}},
            "book": {"summary_so_far": old_book_so_far},
        }
        after_obj = {
            "plot_unit": {str(arc_id): {"summary": arc_summary}},
            "book": {"summary_so_far": book_so_far},
        }
        cons_cur = connection.execute(
            "INSERT INTO consolidation ("
            "book_id, plot_unit_id, level, before_json, after_json, input_json, undone, created_at"
            ") VALUES (?, ?, 'arc', ?, ?, ?, 0, ?)",
            (
                book_id,
                arc_id,
                json.dumps(before_obj, ensure_ascii=False),
                json.dumps(after_obj, ensure_ascii=False),
                json.dumps(input_obj, ensure_ascii=False),
                now_iso,
            ),
        )
        consolidation_id = int(cons_cur.lastrowid)
        refresh_story_event_status(connection, book_id)
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    return {
        "consolidation_id": consolidation_id,
        "level": "arc",
        "summary": arc_summary,
        "summary_so_far": kept_arc_so_far,
        "book_so_far": book_so_far,
        "character_now": [],
        "mismatch_count": 0,
        "inserted_event_ids": [],
    }


def consolidate_plot_unit(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Gọi AI gộp hồi hoặc gộp arc, lọc, kiểm độ phủ sự kiện và ghi vào cơ sở dữ liệu."""
    unit = _get_plot_unit_row(connection, plot_unit_id)
    book_id = int(unit["book_id"])
    preset = get_effective_preset(connection, book_id)

    packet, ctx = _build_consolidate_packet_with_context(
        connection, plot_unit_id, preset
    )
    level = str(ctx["level"])
    prompt_file = str(ctx["prompt_file"])
    prompt_ver = int(ctx["prompt_version"])

    prompt_versions: dict[str, int] = {prompt_file: prompt_ver}
    if level == "act" and "schema" in ctx:
        prompt_versions["character_card.toml"] = int(ctx["schema"]["version"])

    res = call_role_json(
        connection,
        "consolidate",
        packet.messages,
        preset,
        check=lambda data: check_consolidate(data, level),
        retry_prompt=None,
        writing_run_id=None,
        prompt_version=prompt_versions,
        config=config,
        transport=transport,
        book_id=book_id,
        packet_log=packet.packet_log,
    )

    if res["result"] == "fell_back" or not isinstance(res.get("data"), dict):
        raise _tag_error(
            _ConsolidateAIError(
                "AI trả kết quả gộp sai khuôn hai lần, chưa ghi gì. Thử lại sau."
            ),
            "er_ai_shape_twice",
            {"task": "Gộp hồi"},
        )

    if level == "act":
        return _apply_act_consolidation(connection, ctx, res["data"])
    return _apply_arc_consolidation(connection, ctx, res["data"])


def get_character_now(
    connection: sqlite3.Connection,
    character_id: int,
) -> dict[str, Any]:
    """Lấy thẻ 'hiện tại' (now_text) của nhân vật và hồi từ lần Gộp hồi gần nhất."""
    char_row = connection.execute(
        "SELECT book_id, now_text FROM character WHERE id = ?",
        (character_id,),
    ).fetchone()
    if char_row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )

    book_id = int(char_row[0])
    now_text = _clean_str(char_row[1])
    if not now_text:
        return {
            "now_text": "",
            "plot_unit_id": None,
            "plot_unit_title": None,
        }

    cons_rows = connection.execute(
        "SELECT c.plot_unit_id, c.after_json "
        "FROM consolidation c "
        "WHERE c.book_id = ? AND c.level = 'act' AND c.undone = 0 "
        "ORDER BY c.id DESC",
        (book_id,),
    ).fetchall()

    char_key = str(character_id)
    found_unit_id: int | None = None
    for row in cons_rows:
        after_raw = row[1]
        if not isinstance(after_raw, str) or not after_raw:
            continue
        try:
            after_obj = json.loads(after_raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(after_obj, dict):
            continue
        chars_map = after_obj.get("character")
        if isinstance(chars_map, dict) and char_key in chars_map:
            found_unit_id = int(row[0]) if row[0] is not None else None
            break

    found_unit_title: str | None = None
    if found_unit_id is not None:
        unit_by_id = {
            int(unit["id"]): unit
            for unit in list_plot_units(connection, book_id)
        }
        act_unit = unit_by_id.get(found_unit_id)
        if act_unit is None:
            found_unit_id = None
        else:
            act_display = _clean_str(act_unit.get("display_title"))
            parent_id = act_unit.get("parent_id")
            arc_unit = (
                unit_by_id.get(int(parent_id))
                if parent_id is not None
                else None
            )
            arc_display = (
                _clean_str(arc_unit.get("display_title"))
                if arc_unit is not None
                else ""
            )
            if act_display and arc_display:
                found_unit_title = f"{act_display} ({arc_display})"
            elif act_display:
                found_unit_title = act_display

    return {
        "now_text": now_text,
        "plot_unit_id": found_unit_id,
        "plot_unit_title": found_unit_title,
    }
