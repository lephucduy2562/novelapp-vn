"""Dựng và chuyển đổi bản giao lối lùi đầy đủ khi tắt vai brief."""

from __future__ import annotations

from itertools import combinations
import json
import re
import sqlite3
from typing import Any
import unicodedata

from app.world.character_card import _snapshot_prompt_label
from app.context_pack.builder import _build_address_term_entries, _first_sentence
from app.context_pack.candidates import (
    _fetch_book_character_pairs,
    _fetch_book_relations,
    _fetch_book_state_rows,
    _ledger_row_effective,
    _resolve_scene_days,
    _state_row_sort_key,
    gather_candidates,
)
from app.pipeline.brief import (
    _collect_withheld_by_cid,
    _compile_withheld_patterns,
    _fetch_character_now_milestones,
    _fetch_open_appearance_by_char,
    _format_record_milestone,
    _remove_withheld_from_text,
    _resolve_appearance_status,
)
from app.pipeline.outline import _CHAR_ID_RE, _TIME_OF_DAY_LABELS, get_chapter_plan
from app.pipeline.summarize import _get_previous_active_chapter
from app.preset import get_effective_preset
from app.storage import get_chapter, list_chapters
from app.storage.library import _get_last_valid_scene
from app.world import (
    add_weekdays_to_dates,
    get_setting_profile,
    is_parallel_scene,
    list_characters,
    list_story_facts,
    load_character_card_schema,
    strip_entity_ids,
)

_CANDIDATE_LINE_ID_RE = re.compile(r"^- \[([ESG]-[1-9][0-9]*)\]", re.MULTILINE)
_PATH_D_EVENT_RE = re.compile(r"^- \[(E-[1-9][0-9]*)\]")
_NOW_ATTR_ORDER: dict[str, int] = {"body": 0, "possession": 1, "mood": 2}


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _strip_with_names(value: Any, names_by_char_id: dict[int, str]) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    return strip_entity_ids(text, names_by_char_id, strip_debt_fact_ids=True)


def _strip_and_withhold(
    raw_val: Any,
    names_by_char_id: dict[int, str],
    patterns: list[re.Pattern[str]],
) -> str:
    if raw_val is None:
        return ""
    raw_str = _to_nfc(str(raw_val)).strip()
    if not raw_str:
        return ""
    if not patterns:
        return _strip_with_names(raw_str, names_by_char_id)
    work = _remove_withheld_from_text(raw_str, patterns)
    if not work:
        return ""
    cleaned = _strip_with_names(work, names_by_char_id)
    if not cleaned:
        return ""
    return _remove_withheld_from_text(cleaned, patterns)


def _resolve_character_name(
    raw_char_id: Any,
    char_by_id: dict[int, dict[str, Any]],
) -> str:
    if not isinstance(raw_char_id, str):
        return ""
    match = _CHAR_ID_RE.fullmatch(raw_char_id.strip())
    if match is None:
        return ""
    char = char_by_id.get(int(match.group(1)))
    if char is None:
        return ""
    return _to_nfc(str(char["name"]))


def _format_list_or_str(
    value: Any,
    names_by_char_id: dict[int, str],
) -> str:
    if isinstance(value, list):
        parts = [_strip_with_names(item, names_by_char_id) for item in value]
        return "; ".join(p for p in parts if p)
    return _strip_with_names(value, names_by_char_id)


def _load_active_char_map(
    connection: sqlite3.Connection | None,
    chapter_id: int | None,
) -> tuple[int | None, dict[int, dict[str, Any]]]:
    if connection is None:
        return None, {}

    book_id: int | None = None
    if chapter_id is not None:
        chapter = get_chapter(connection, chapter_id)
        if chapter is not None:
            book_id = int(chapter["book_id"])

    if book_id is not None:
        chars = list_characters(connection, book_id, include_deleted=False)
        return book_id, {int(c["id"]): c for c in chars}

    rows = connection.execute(
        "SELECT DISTINCT book_id FROM character WHERE deleted = 0 ORDER BY book_id ASC"
    ).fetchall()
    char_by_id: dict[int, dict[str, Any]] = {}
    inferred_book_id: int | None = None
    for row in rows:
        bid = int(row["book_id"])
        if inferred_book_id is None:
            inferred_book_id = bid
        for ch in list_characters(connection, bid, include_deleted=False):
            char_by_id[int(ch["id"])] = ch
    return inferred_book_id, char_by_id


def _parse_core_json(raw_core: Any) -> dict[str, Any]:
    if isinstance(raw_core, dict):
        return raw_core
    if isinstance(raw_core, str):
        try:
            parsed = json.loads(raw_core)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _build_looks_text(
    char_row: dict[str, Any],
    core: dict[str, Any],
    current_chapter_number: int,
    looks_absent_threshold: int,
    open_appearance: str | None,
) -> str:
    status_label = _resolve_appearance_status(
        char_row, current_chapter_number, looks_absent_threshold, open_appearance
    )
    if not status_label:
        return ""

    raw_app = core.get("appearance")
    base_look = _first_sentence(raw_app) if isinstance(raw_app, str) and raw_app.strip() else ""

    app_part = f"diện mạo hiện tại: {open_appearance}" if open_appearance else ""
    if base_look and app_part:
        detail = f"{base_look}; {app_part}"
    else:
        detail = base_look or app_part
    if not detail:
        return ""
    return f"({status_label}) {detail}"


def build_fallback_brief(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
) -> dict[str, Any]:
    """Dựng từ điển bản giao lối lùi đầy đủ từ ứng viên ký ức và hồ sơ nhân vật."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(chapter["book_id"])
    current_num = int(chapter["number"])
    main_pov_cid = get_setting_profile(connection, book_id).get("pov_character_id")
    active_chars = list_characters(connection, book_id, include_deleted=False)
    char_by_id = {int(c["id"]): c for c in active_chars}
    char_name_by_id = {cid: _to_nfc(str(c["name"])) for cid, c in char_by_id.items()}

    preset = get_effective_preset(connection, book_id)
    looks_absent_threshold = int(preset.get("looks_absent_chapters", 10))
    knowledge_on = (
        bool(preset.get("knowledge_tracking_enabled", True))
        if isinstance(preset, dict)
        else True
    )
    fallback_facts: list[tuple[dict[str, Any], dict[int, dict[str, Any]]]] = []
    if knowledge_on:
        for fact in list_story_facts(connection, book_id, include_deleted=False):
            if int(fact["common_knowledge"]) == 0 and int(fact["author_only"]) == 0:
                k_by_cid = {
                    int(k["character_id"]): k
                    for k in (fact.get("knowledge") or [])
                }
                fallback_facts.append((fact, k_by_cid))

    candidates = gather_candidates(connection, chapter_id, outline, preset)
    items_by_id: dict[str, dict[str, Any]] = candidates["items_by_id"]
    lines_by_path: dict[str, list[str]] = candidates["lines_by_path"]
    cand_text: str = candidates["text"]

    card_schema = load_character_card_schema()
    state_attrs: dict[str, str] = {
        str(k): str(v) for k, v in (card_schema["state"]["attrs"] or {}).items()
    }

    first_pos: dict[str, int] = {}
    for match in _CANDIDATE_LINE_ID_RE.finditer(cand_text):
        uid = match.group(1)
        if uid not in first_pos:
            first_pos[uid] = match.start()

    state_items_by_char: dict[int, list[tuple[int, int, dict[str, Any]]]] = {}
    goal_items_by_char: dict[int, list[tuple[int, dict[str, Any]]]] = {}
    event_items: list[dict[str, Any]] = []

    for uid, item in items_by_id.items():
        pos = first_pos.get(uid, 0)
        if uid.startswith("S-"):
            attr_key = str(item.get("attr_key") or "")
            if attr_key in _NOW_ATTR_ORDER:
                state_items_by_char.setdefault(int(item["character_id"]), []).append(
                    (_NOW_ATTR_ORDER[attr_key], pos, item)
                )
        elif uid.startswith("G-"):
            goal_items_by_char.setdefault(int(item["character_id"]), []).append((pos, item))
        elif uid.startswith("E-"):
            event_items.append(item)

    for s_list in state_items_by_char.values():
        s_list.sort(key=lambda tup: (tup[0], tup[1]))
    for g_list in goal_items_by_char.values():
        g_list.sort(key=lambda tup: tup[0])

    path_d_event_uids: list[str] = []
    for line in lines_by_path.get("d") or []:
        m = _PATH_D_EVENT_RE.match(line)
        if m is not None:
            path_d_event_uids.append(m.group(1))

    open_appearance_by_char = _fetch_open_appearance_by_char(
        connection, book_id, current_num, char_by_id
    )

    scenes_raw = [sc for sc in (outline.get("scenes") or []) if isinstance(sc, dict)]
    scene_days = _resolve_scene_days(connection, book_id, current_num, outline)

    time_plan = outline.get("time_plan") or {}
    raw_years = time_plan.get("gap_years", 0)
    raw_months = time_plan.get("gap_months", 0)
    raw_days = time_plan.get("gap_days", 0)
    gap_years = int(raw_years) if not isinstance(raw_years, bool) and isinstance(raw_years, int) and raw_years > 0 else 0
    gap_months = int(raw_months) if not isinstance(raw_months, bool) and isinstance(raw_months, int) and raw_months > 0 else 0
    gap_days = int(raw_days) if not isinstance(raw_days, bool) and isinstance(raw_days, int) and raw_days > 0 else 0
    gap_parts: list[str] = []
    if gap_years > 0:
        gap_parts.append(f"{gap_years} năm")
    if gap_months > 0:
        gap_parts.append(f"{gap_months} tháng")
    if gap_days > 0:
        gap_parts.append(f"{gap_days} ngày")
    gap_text = (
        f"cách cuối chương trước {' '.join(gap_parts)}"
        if gap_parts
        else "nối liền cuối chương trước"
    )
    frame_now = gap_text
    if scenes_raw:
        first_tod = scenes_raw[0].get("time_of_day")
        first_tod_label = _TIME_OF_DAY_LABELS.get(str(first_tod), str(first_tod or ""))
        if first_tod_label:
            frame_now = f"{first_tod_label}, {gap_text}"

    # Chuẩn bị danh sách người có mặt và điểm nhìn từng cảnh (để xét cảnh vắng cho p)
    parsed_scenes: list[dict[str, Any]] = []
    for scene, (_, scene_day) in zip(scenes_raw, scene_days):
        present_cids: list[int] = []
        seen_cids: set[int] = set()
        for raw_person in scene.get("present") or []:
            match = _CHAR_ID_RE.fullmatch(str(raw_person).strip())
            if match is None:
                continue
            cid = int(match.group(1))
            if cid in char_by_id and cid not in seen_cids:
                seen_cids.add(cid)
                present_cids.append(cid)

        pov_raw = str(scene.get("pov") or "")
        pov_match = _CHAR_ID_RE.fullmatch(pov_raw.strip())
        p_cid = (
            int(pov_match.group(1))
            if pov_match is not None and int(pov_match.group(1)) in char_by_id
            else None
        )
        parsed_scenes.append(
            {
                "scene": scene,
                "scene_index": int(scene["scene_index"]),
                "scene_day": scene_day,
                "present_cids": present_cids,
                "present_set": seen_cids,
                "pov_raw": pov_raw,
                "p_cid": p_cid,
            }
        )

    brief_scenes: list[dict[str, Any]] = []
    used_callback_eids: set[int] = set()
    used_ids_list: list[str] = []
    seen_used_ids: set[str] = set()

    for p_info in parsed_scenes:
        scene = p_info["scene"]
        scene_index: int = p_info["scene_index"]
        present_cids: list[int] = p_info["present_cids"]
        present_set: set[int] = p_info["present_set"]
        pov_raw: str = p_info["pov_raw"]
        p_cid: int | None = p_info["p_cid"]

        location = str(scene.get("location") or "").strip()
        tod_raw = str(scene.get("time_of_day") or "")
        tod_label = _TIME_OF_DAY_LABELS.get(tod_raw, tod_raw)
        if location and tod_label:
            setting = f"{location}, {tod_label}"
        else:
            setting = location or tod_label
        if scene.get("flashback_day") is not None:
            setting = f"{setting}; hồi tưởng" if setting else "hồi tưởng"

        scene_is_parallel = is_parallel_scene(
            main_pov_cid, pov_raw, scene.get("present") or []
        )

        people: list[dict[str, Any]] = []
        for cid in present_cids:
            char_row = char_by_id[cid]
            core = _parse_core_json(char_row.get("core_json"))
            char_tier = str(char_row.get("tier") or "extra")

            # now
            now_parts = [
                f"{state_attrs.get(str(it['attr_key']), str(it['attr_key']))}: {it['value']}"
                for _, _, it in state_items_by_char.get(cid, [])
            ]
            now_str = "; ".join(now_parts)

            # wants.what: chỉ lấy từ mục tiêu đang mở
            goal_entries = goal_items_by_char.get(cid, [])
            wants_what = (
                "; ".join(str(it["content"]) for _, it in goal_entries)
                if goal_entries
                else ""
            )

            # looks (không tả cho người điểm nhìn p và người hạng extra)
            if cid != p_cid and char_tier != "extra":
                looks_str = _build_looks_text(
                    char_row,
                    core,
                    current_num,
                    looks_absent_threshold,
                    open_appearance_by_char.get(cid),
                )
            else:
                looks_str = ""

            # not_knows: lối lùi luôn để rỗng (quyết định 17/11)
            not_knows_list: list[str] = []

            knows_parts: list[str] = []
            misbelief_parts: list[str] = []
            if knowledge_on and fallback_facts:
                for fact, k_by_cid in fallback_facts:
                    p_row = k_by_cid.get(cid)
                    if p_row is None:
                        continue
                    v_knows = (
                        p_cid is not None
                        and p_cid in k_by_cid
                        and str(k_by_cid[p_cid]["status"]) == "knows"
                    )
                    p_status = str(p_row["status"])
                    if p_status == "knows":
                        if (p_cid is not None and cid == p_cid) or v_knows:
                            if (
                                scene_is_parallel
                                and int(fact.get("parallel_reader_reveal") or 0) == 0
                            ):
                                knows_parts.append(str(fact["label"]))
                            else:
                                knows_parts.append(f"{fact['label']}: {fact['content']}")
                        elif int(fact["is_secret"]) == 1:
                            knows_parts.append(f"đang giấu chuyện {fact['label']}")
                    elif p_status == "believes_false":
                        if (p_cid is not None and cid == p_cid) or v_knows:
                            belief = _to_nfc(str(p_row.get("belief_text") or "")).strip()
                            if belief:
                                misbelief_parts.append(belief)

            people.append(
                {
                    "character": f"C-{cid}",
                    "presence": "main",
                    "who": "",
                    "looks": looks_str,
                    "past": "",
                    "now": now_str,
                    "wants": {
                        "what": wants_what,
                        "from": "",
                        "how": "",
                        "stance": "",
                    },
                    "pressure": "",
                    "voice": "",
                    "outward": "",
                    "grasp": "",
                    "knows": "; ".join(knows_parts),
                    "not_knows": not_knows_list,
                    "misbelief": "; ".join(misbelief_parts),
                    "may_guess": "",
                }
            )

        # callbacks (tối đa 3, theo thứ tự đường d, không lặp giữa các cảnh)
        callbacks: list[dict[str, str]] = []
        if p_cid is not None:
            for ev_uid in path_d_event_uids:
                ev_it = items_by_id.get(ev_uid)
                if ev_it is None:
                    continue
                ev_id = int(ev_it["id"])
                if ev_id in used_callback_eids:
                    continue
                ev_cids = set(ev_it["character_ids"])
                if p_cid not in ev_cids:
                    continue
                if len(present_set & ev_cids) < 2:
                    continue
                used_callback_eids.add(ev_id)
                callbacks.append({"id": ev_uid, "how": str(ev_it["content"])})
                if ev_uid not in seen_used_ids:
                    seen_used_ids.add(ev_uid)
                    used_ids_list.append(ev_uid)
                if len(callbacks) >= 3:
                    break

        # background (tối đa 10 từ items_by_id, xếp lại theo ngày -> chương -> id)
        background_str = ""
        if p_cid is not None:
            bg_candidates = [
                ev_it
                for ev_it in event_items
                if p_cid in (ev_it.get("character_ids") or [])
                or p_cid in (ev_it.get("hidden_witness_ids") or [])
            ]
            top_bg = sorted(
                bg_candidates,
                key=lambda it: (
                    -float(it["score"]),
                    -(int(it["chapter_number"]) if it["chapter_number"] is not None else 0),
                    -int(it["id"]),
                ),
            )[:10]
            reordered_bg = sorted(
                top_bg,
                key=lambda it: (
                    1 if it["story_day"] is None else 0,
                    int(it["story_day"]) if it["story_day"] is not None else 0,
                    int(it["chapter_number"]) if it["chapter_number"] is not None else 0,
                    int(it["id"]),
                ),
            )
            bg_parts: list[str] = []
            for it in reordered_bg:
                ev_text = (
                    _to_nfc(str(it.get("content") or ""))
                    .strip()
                    .rstrip(".;, \t\r\n")
                )
                if not ev_text:
                    continue
                ev_cids = [int(ev_cid) for ev_cid in (it.get("character_ids") or [])]
                ev_hwids = [
                    int(ev_cid) for ev_cid in (it.get("hidden_witness_ids") or [])
                ]
                ev_names = [
                    char_name_by_id[ev_cid]
                    for ev_cid in ev_cids
                    if ev_cid in char_name_by_id
                ]
                p_is_participant = p_cid in ev_cids
                p_is_hidden = (not p_is_participant) and (p_cid in ev_hwids)
                if p_is_hidden and p_cid in char_name_by_id:
                    p_name = char_name_by_id[p_cid]
                    if ev_names:
                        bg_parts.append(
                            f"{ev_text} (có mặt: {', '.join(ev_names)}; "
                            f"{p_name} nghe lỏm, họ không biết)"
                        )
                    else:
                        bg_parts.append(
                            f"{ev_text} ({p_name} nghe lỏm, họ không biết)"
                        )
                elif ev_names:
                    bg_parts.append(f"{ev_text} (có mặt: {', '.join(ev_names)})")
                else:
                    bg_parts.append(ev_text)
            background_str = "; ".join(bg_parts)

        brief_scenes.append(
            {
                "scene_index": scene_index,
                "setting": setting,
                "pov": {
                    "character": pov_raw,
                    "preoccupied_with": "",
                },
                "background": background_str,
                "people": people,
                "callbacks": callbacks,
                "must": [],
                "lens": "",
                "physical": "",
            }
        )

    prev_chapter = _get_previous_active_chapter(connection, book_id, current_num)
    continues_from = ""
    if prev_chapter is not None:
        last_scene = _get_last_valid_scene(connection, prev_chapter)
        if last_scene is not None:
            continues_from = _to_nfc(str(last_scene.get("hanging") or "")).strip()

    return {
        "frame": {
            "now": _to_nfc(frame_now),
            "continues_from": continues_from,
        },
        "scenes": brief_scenes,
        "used_ids": used_ids_list,
    }


def _resolve_char_ref_id(
    raw_char_id: Any,
    char_by_id: dict[int, dict[str, Any]],
) -> int | None:
    if not isinstance(raw_char_id, str):
        return None
    match = _CHAR_ID_RE.fullmatch(raw_char_id.strip())
    if match is None:
        return None
    cid = int(match.group(1))
    return cid if cid in char_by_id else None


def _build_scene_relation_lines(
    main_cids_in_scene: list[int],
    pair_rows: list[dict[str, Any]],
    relations_by_pair: dict[tuple[int, int], list[dict[str, Any]]],
    names_by_char_id: dict[int, str],
    chapter_number: int,
    sc_day: int | None,
    last_printed_pair: dict[tuple[int, int], tuple[str, ...]],
    withheld_by_cid: dict[int, list[str]] | None = None,
) -> list[str]:
    """Dựng các dòng khối Quan hệ cho những cặp cả hai cùng có presence == 'main' trong cảnh."""
    if len(main_cids_in_scene) < 2 or not pair_rows:
        return []
    pos_by_cid = {cid: idx for idx, cid in enumerate(main_cids_in_scene)}
    main_set = set(main_cids_in_scene)
    matching = [
        row
        for row in pair_rows
        if int(row["first_character_id"]) in main_set
        and int(row["second_character_id"]) in main_set
    ]
    matching.sort(
        key=lambda row: (
            min(pos_by_cid[int(row["first_character_id"])], pos_by_cid[int(row["second_character_id"])]),
            max(pos_by_cid[int(row["first_character_id"])], pos_by_cid[int(row["second_character_id"])]),
            int(row["id"]),
        )
    )

    out_lines: list[str] = []
    for pair_row in matching:
        first_id = int(pair_row["first_character_id"])
        second_id = int(pair_row["second_character_id"])
        name_a = names_by_char_id[first_id]
        name_b = names_by_char_id[second_id]
        pair_patterns = (
            _compile_withheld_patterns(
                [*withheld_by_cid.get(first_id, ()), *withheld_by_cid.get(second_id, ())]
            )
            if withheld_by_cid
            else []
        )
        shared_clean = _strip_and_withhold(
            pair_row.get("shared_history"), names_by_char_id, pair_patterns
        )

        dir_strs: list[str] = []
        for from_id, to_id in ((first_id, second_id), (second_id, first_id)):
            from_name = names_by_char_id[from_id]
            to_name = names_by_char_id[to_id]
            for rel in relations_by_pair.get((from_id, to_id), ()):
                if not _ledger_row_effective(rel, chapter_number, sc_day):
                    continue
                role_clean = _strip_and_withhold(
                    rel.get("bond_role"), names_by_char_id, pair_patterns
                )
                note_clean = _strip_and_withhold(
                    rel.get("note"), names_by_char_id, pair_patterns
                )
                if role_clean and note_clean:
                    body = (
                        _remove_withheld_from_text(
                            f"{role_clean} — {note_clean}", pair_patterns
                        )
                        if pair_patterns
                        else f"{role_clean} — {note_clean}"
                    )
                    if body in ("—", "-"):
                        body = ""
                else:
                    body = role_clean or note_clean
                if body:
                    full_dir = f"{from_name} với {to_name}: {body}"
                    if pair_patterns:
                        after_dir = _remove_withheld_from_text(full_dir, pair_patterns)
                        if not after_dir or after_dir == f"{from_name} với {to_name}:":
                            continue
                        dir_strs.append(after_dir)
                    else:
                        dir_strs.append(full_dir)

        if not shared_clean and not dir_strs:
            continue
        if shared_clean:
            pair_lines = [
                f"  - {name_a} và {name_b}: {shared_clean}",
                *(f"    {d}" for d in dir_strs),
            ]
        else:
            pair_lines = [
                f"  - {dir_strs[0]}",
                *(f"    {d}" for d in dir_strs[1:]),
            ]

        canon = (first_id, second_id)
        pair_key = tuple(pair_lines)
        if last_printed_pair.get(canon) == pair_key:
            continue
        last_printed_pair[canon] = pair_key
        out_lines.extend(pair_lines)
    return out_lines


def _build_pov_state_summary(
    pov_cid: int,
    state_rows_by_char: dict[int, list[dict[str, Any]]],
    state_attrs: dict[str, str],
    names_by_char_id: dict[int, str],
    chapter_number: int,
    sc_day: int | None,
    withheld_patterns: list[re.Pattern[str]] | None = None,
    profile: dict[str, Any] | None = None,
) -> str:
    """Ghép các hàng state_row hiệu lực tại ngày cảnh của người điểm nhìn."""
    rows = [
        row
        for row in state_rows_by_char.get(pov_cid, ())
        if _ledger_row_effective(row, chapter_number, sc_day)
    ]
    rows.sort(key=_state_row_sort_key)
    parts: list[str] = []
    for row in rows:
        attr_key = str(row.get("attr_key") or "")
        attr_label = _to_nfc(str(state_attrs.get(attr_key, attr_key)))
        val_clean = _strip_and_withhold(
            row.get("value"), names_by_char_id, withheld_patterns or []
        )
        if not val_clean:
            continue
        attr_entry = f"{attr_label}: {val_clean}"
        if withheld_patterns:
            after_entry = _remove_withheld_from_text(attr_entry, withheld_patterns)
            if not after_entry or after_entry == f"{attr_label}:":
                continue
            item_text = after_entry
        else:
            item_text = attr_entry
        stamp = _format_record_milestone(
            row.get("from_chapter_number"), row.get("valid_from_day"), profile
        )
        if stamp:
            item_text = f"{item_text} {stamp}"
        parts.append(item_text)
    return "; ".join(parts)


def render_brief_text(
    brief: dict[str, Any],
    connection: sqlite3.Connection | None = None,
    chapter_id: int | None = None,
    outline: dict[str, Any] | None = None,
) -> str:
    """Chuyển bản giao thành văn bản tiếng Việt đúng khuôn 08 §3.1 gửi vai viết."""
    book_id, char_by_id = _load_active_char_map(connection, chapter_id)
    names_by_char_id: dict[int, str] = {
        cid: _to_nfc(str(c["name"])) for cid, c in char_by_id.items()
    }
    effective_outline = outline
    if effective_outline is None and connection is not None and chapter_id is not None:
        try:
            plan = get_chapter_plan(connection, chapter_id)
        except LookupError:
            plan = None
        if plan is not None and isinstance(plan.get("outline_json"), dict):
            effective_outline = plan["outline_json"]
    outline_scenes_by_idx: dict[int, dict[str, Any]] = {}
    if isinstance(effective_outline, dict):
        for o_sc in effective_outline.get("scenes") or []:
            if isinstance(o_sc, dict):
                o_idx = o_sc.get("scene_index")
                if isinstance(o_idx, int) and not isinstance(o_idx, bool):
                    outline_scenes_by_idx[o_idx] = o_sc

    card_schema = load_character_card_schema()
    schema_fields = list(card_schema.get("fields") or [])
    snap_label = _snapshot_prompt_label(card_schema)
    state_attrs: dict[str, str] = {
        str(k): _to_nfc(str(v))
        for k, v in ((card_schema.get("state") or {}).get("attrs") or {}).items()
    }

    profile: dict[str, Any] = {}
    main_pov_cid: int | None = None
    chapter_number = 1
    chapter_ref_day: int | None = None
    scene_day_by_idx: dict[int, int | None] = {}
    state_rows_by_char: dict[int, list[dict[str, Any]]] = {}
    pair_rows: list[dict[str, Any]] = []
    relations_by_pair: dict[tuple[int, int], list[dict[str, Any]]] = {}

    if connection is not None and book_id is not None:
        profile = get_setting_profile(connection, book_id) or {}
        main_pov_cid = profile.get("pov_character_id")
        ch_row = get_chapter(connection, chapter_id) if chapter_id is not None else None
        if ch_row is not None:
            chapter_number = int(ch_row["number"])
        else:
            all_ch = list_chapters(connection, book_id)
            chapter_number = max((int(ch["number"]) for ch in all_ch), default=1)
        if isinstance(effective_outline, dict):
            o_scenes = [
                sc for sc in (effective_outline.get("scenes") or []) if isinstance(sc, dict)
            ]
            resolved_days = _resolve_scene_days(
                connection, book_id, chapter_number, effective_outline, profile=profile
            )
            for o_sc, (is_fb, s_day) in zip(o_scenes, resolved_days):
                sc_idx_val = o_sc.get("scene_index")
                if isinstance(sc_idx_val, int) and not isinstance(sc_idx_val, bool):
                    scene_day_by_idx[sc_idx_val] = s_day
                if chapter_ref_day is None and not is_fb and s_day is not None:
                    chapter_ref_day = s_day
            if chapter_ref_day is None:
                for _, s_day in resolved_days:
                    if s_day is not None:
                        chapter_ref_day = s_day
                        break
        if chapter_ref_day is None and ch_row is not None:
            raw_day = ch_row.get("story_day_start")
            if raw_day is None:
                raw_day = ch_row.get("story_day_end")
            if raw_day is not None:
                chapter_ref_day = int(raw_day)
        if chapter_ref_day is None:
            prev_ch = _get_previous_active_chapter(connection, book_id, chapter_number)
            if prev_ch is not None:
                raw_day = prev_ch.get("story_day_end")
                if raw_day is None:
                    raw_day = prev_ch.get("story_day_start")
                if raw_day is not None:
                    chapter_ref_day = int(raw_day)
        for sr in _fetch_book_state_rows(connection, book_id):
            state_rows_by_char.setdefault(int(sr["subject_character_id"]), []).append(sr)
        pair_rows = _fetch_book_character_pairs(connection, book_id)
        for rel in _fetch_book_relations(connection, book_id):
            relations_by_pair.setdefault(
                (int(rel["from_character_id"]), int(rel["to_character_id"])), []
            ).append(rel)

    additions_by_scene: dict[int, list[str]] = {}
    for add_item in brief.get("additions") or []:
        if not isinstance(add_item, dict):
            continue
        add_idx = add_item.get("scene_index")
        if isinstance(add_idx, bool) or not isinstance(add_idx, int):
            continue
        cleaned_add = _strip_with_names(add_item.get("text"), names_by_char_id)
        if cleaned_add:
            additions_by_scene.setdefault(add_idx, []).append(cleaned_add)

    printed_profile_items: set[tuple[int, str]] = set()
    last_printed_pov_state: dict[int, str] = {}
    last_printed_pair: dict[tuple[int, int], tuple[str, ...]] = {}
    withheld_by_cid = _collect_withheld_by_cid(brief, char_by_id)
    withheld_patterns_by_cid = {
        cid: compiled
        for cid, sents in withheld_by_cid.items()
        if (compiled := _compile_withheld_patterns(sents))
    }

    now_milestone_by_cid: dict[int, str] = {}
    if connection is not None and book_id is not None and char_by_id:
        now_milestone_by_cid = _fetch_character_now_milestones(
            connection, book_id, list(char_by_id.keys()), profile
        )

    is_solar_book = profile.get("calendar_kind") == "solar"

    def _with_weekdays(val: str, ref_day: int | None) -> str:
        if not val or not is_solar_book:
            return val
        return add_weekdays_to_dates(val, ref_day, profile)

    lines: list[str] = ["BẢN GIAO"]
    frame = brief.get("frame") or {}
    frame_now = _with_weekdays(
        _strip_with_names(frame.get("now"), names_by_char_id), chapter_ref_day
    )
    if frame_now:
        lines.append(f"Bây giờ: {frame_now}")
    continues_from = _with_weekdays(
        _strip_with_names(frame.get("continues_from"), names_by_char_id),
        chapter_ref_day,
    )
    if continues_from:
        lines.append(f"Nối từ: {continues_from}")

    for scene in sorted(
        (sc for sc in (brief.get("scenes") or []) if isinstance(sc, dict)),
        key=lambda sc: int(sc["scene_index"]),
    ):
        lines.append("")
        scene_index = int(scene["scene_index"])
        sc_day = scene_day_by_idx.get(scene_index)
        sc_ref_day = sc_day if sc_day is not None else chapter_ref_day
        setting = _with_weekdays(
            _strip_with_names(scene.get("setting"), names_by_char_id), sc_ref_day
        )
        pov = scene.get("pov") or {}
        pov_cid = _resolve_char_ref_id(pov.get("character"), char_by_id)
        pov_name = _resolve_character_name(pov.get("character"), char_by_id)

        o_sc = outline_scenes_by_idx.get(scene_index)
        if o_sc is not None:
            scene_is_parallel = is_parallel_scene(
                main_pov_cid, o_sc.get("pov"), o_sc.get("present") or []
            )
            if pov_cid is None:
                pov_cid = _resolve_char_ref_id(o_sc.get("pov"), char_by_id)
            if not pov_name:
                # Bản giao không ghi, hoặc ghi tên thay cho mã: lấy theo dàn ý đã duyệt
                pov_name = _resolve_character_name(o_sc.get("pov"), char_by_id)
        else:
            people_refs = [
                p.get("character")
                for p in (scene.get("people") or [])
                if isinstance(p, dict)
            ]
            scene_is_parallel = is_parallel_scene(
                main_pov_cid, pov.get("character"), people_refs
            )

        if scene_is_parallel:
            par_suffix = (
                f" (cảnh song song: viết ngôi thứ ba, bám {pov_name})"
                if pov_name
                else " (cảnh song song: viết ngôi thứ ba)"
            )
            if setting:
                lines.append(f"CẢNH {scene_index} — {setting}{par_suffix}")
            else:
                lines.append(f"CẢNH {scene_index}{par_suffix}")
        elif setting:
            lines.append(f"CẢNH {scene_index} — {setting}")
        else:
            lines.append(f"CẢNH {scene_index}")

        preoccupied = _with_weekdays(
            _strip_with_names(pov.get("preoccupied_with"), names_by_char_id),
            sc_ref_day,
        )
        if pov_name and preoccupied:
            lines.append(f"Điểm nhìn: {pov_name} — đang bận tâm: {preoccupied}")
        elif pov_name:
            lines.append(f"Điểm nhìn: {pov_name}")
        elif preoccupied:
            lines.append(f"Điểm nhìn: đang bận tâm: {preoccupied}")

        scene_char_ids: list[int] = []
        main_cids_in_scene: list[int] = []
        eff_presence_by_cid: dict[int, str] = {}
        seen_cids: set[int] = set()
        for person in scene.get("people") or []:
            if not isinstance(person, dict):
                continue
            cid = _resolve_char_ref_id(person.get("character"), char_by_id)
            if cid is None or cid in seen_cids:
                continue
            seen_cids.add(cid)
            scene_char_ids.append(cid)
            raw_pres = str(person.get("presence") or "").strip()
            eff_pres = "passing" if (raw_pres == "passing" and cid != pov_cid) else "main"
            eff_presence_by_cid[cid] = eff_pres
            if eff_pres == "main":
                main_cids_in_scene.append(cid)

        if connection is not None and book_id is not None and len(scene_char_ids) >= 2:
            pairs = list(combinations(sorted(scene_char_ids), 2))
            addr_entries = _build_address_term_entries(
                connection,
                book_id,
                None,
                pairs,
                char_by_id,
            )
            if addr_entries:
                lines.append("Xưng hô:")
                for entry in addr_entries:
                    for raw_subline in str(entry.get("full") or "").splitlines():
                        cleaned_sub = _strip_with_names(raw_subline, names_by_char_id)
                        if cleaned_sub:
                            indent = "    " if raw_subline.startswith("  ") else "  "
                            lines.append(f"{indent}{cleaned_sub}")

        if connection is not None and book_id is not None:
            rel_lines = _build_scene_relation_lines(
                main_cids_in_scene=main_cids_in_scene,
                pair_rows=pair_rows,
                relations_by_pair=relations_by_pair,
                names_by_char_id=names_by_char_id,
                chapter_number=chapter_number,
                sc_day=sc_day,
                last_printed_pair=last_printed_pair,
                withheld_by_cid=withheld_by_cid,
            )
            if rel_lines:
                lines.append("Quan hệ:")
                lines.extend(rel_lines)

        background_val = _with_weekdays(
            _strip_with_names(scene.get("background"), names_by_char_id), sc_ref_day
        )
        if background_val:
            lines.append(f"Chuyện cũ cần nắm: {background_val}")

        people_lines: list[str] = []
        for person in scene.get("people") or []:
            if not isinstance(person, dict):
                continue
            person_name = _resolve_character_name(person.get("character"), char_by_id)
            if not person_name:
                continue
            cid = _resolve_char_ref_id(person.get("character"), char_by_id)
            assert cid is not None
            char_row = char_by_id[cid]
            char_tier = str(char_row.get("tier") or "extra")
            is_pov = pov_cid is not None and cid == pov_cid
            eff_pres = eff_presence_by_cid.get(cid, "main")

            header_suffix = " (ghé qua)" if eff_pres == "passing" else ""
            people_lines.append(f"- {person_name}{header_suffix}")

            if eff_pres == "passing" and char_tier != "extra":
                p_who = _with_weekdays(
                    _strip_with_names(person.get("who"), names_by_char_id), sc_ref_day
                )
                if p_who:
                    people_lines.append(f"  Là ai: {p_who}")

            core = _parse_core_json(char_row.get("core_json"))
            char_patterns = withheld_patterns_by_cid.get(cid, [])
            if char_tier == "extra":
                if (cid, "snapshot") not in printed_profile_items:
                    snap_clean = _strip_and_withhold(
                        core.get("snapshot"), names_by_char_id, char_patterns
                    )
                    if snap_clean:
                        people_lines.append(f"  {snap_label}: {snap_clean}")
                    printed_profile_items.add((cid, "snapshot"))
            elif eff_pres == "main":
                for field in schema_fields:
                    fkey = str(field["key"])
                    if char_tier not in (field.get("tiers") or ()):
                        continue
                    send_mode = str(field.get("send_mode") or "always")
                    eligible = send_mode == "always" or (send_mode == "pov_only" and is_pov)
                    if not eligible or (cid, fkey) in printed_profile_items:
                        continue
                    fval_clean = _strip_and_withhold(
                        core.get(fkey), names_by_char_id, char_patterns
                    )
                    if fval_clean:
                        flabel = _to_nfc(str(field["label"]))
                        people_lines.append(f"  {flabel}: {fval_clean}")
                    printed_profile_items.add((cid, fkey))

            if is_pov:
                if (cid, "__now_text__") not in printed_profile_items:
                    now_text_clean = _strip_and_withhold(
                        char_row.get("now_text"), names_by_char_id, char_patterns
                    )
                    if now_text_clean:
                        now_ms = now_milestone_by_cid.get(cid, "")
                        if now_ms:
                            people_lines.append(f"  Con người lúc này {now_ms}: {now_text_clean}")
                        else:
                            people_lines.append(f"  Con người lúc này: {now_text_clean}")
                    printed_profile_items.add((cid, "__now_text__"))

                if connection is not None and book_id is not None:
                    state_str = _build_pov_state_summary(
                        pov_cid=cid,
                        state_rows_by_char=state_rows_by_char,
                        state_attrs=state_attrs,
                        names_by_char_id=names_by_char_id,
                        chapter_number=chapter_number,
                        sc_day=sc_day,
                        withheld_patterns=char_patterns,
                        profile=profile,
                    )
                    if state_str and last_printed_pov_state.get(cid) != state_str:
                        people_lines.append(f"  Tình trạng hiện tại: {state_str}")
                        last_printed_pov_state[cid] = state_str

            p_looks = _strip_with_names(person.get("looks"), names_by_char_id)
            if p_looks:
                people_lines.append(f"  Ngoại hình: {p_looks}")

            p_past = _strip_with_names(person.get("past"), names_by_char_id)
            if p_past:
                people_lines.append(f"  Chuyện cũ liên quan: {p_past}")

            p_now = _with_weekdays(
                _strip_with_names(person.get("now"), names_by_char_id), sc_ref_day
            )
            if p_now:
                people_lines.append(f"  Lúc này: {p_now}")

            wants = person.get("wants") or {}
            w_what = _with_weekdays(
                _strip_with_names(wants.get("what"), names_by_char_id), sc_ref_day
            )
            w_from = _strip_with_names(wants.get("from"), names_by_char_id)
            w_how = _with_weekdays(
                _strip_with_names(wants.get("how"), names_by_char_id), sc_ref_day
            )
            w_stance = _with_weekdays(
                _strip_with_names(wants.get("stance"), names_by_char_id), sc_ref_day
            )
            wants_parts: list[str] = []
            if w_what:
                wants_parts.append(w_what)
            if w_from:
                wants_parts.append(f"từ {w_from}")
            if w_how:
                wants_parts.append(f"bằng cách: {w_how}")
            if w_stance:
                wants_parts.append(f"thái độ: {w_stance}")
            if wants_parts:
                people_lines.append(f"  Muốn: {' — '.join(wants_parts)}")

            p_pressure = _with_weekdays(
                _strip_with_names(person.get("pressure"), names_by_char_id), sc_ref_day
            )
            if p_pressure:
                people_lines.append(f"  Điều đè nặng: {p_pressure}")

            p_voice = _with_weekdays(
                _strip_with_names(person.get("voice"), names_by_char_id), sc_ref_day
            )
            if p_voice:
                people_lines.append(f"  Giọng: {p_voice}")

            if eff_pres == "main" and not is_pov:
                p_outward = _with_weekdays(
                    _strip_with_names(person.get("outward"), names_by_char_id),
                    sc_ref_day,
                )
                if p_outward:
                    people_lines.append(f"  Lộ ra bên ngoài: {p_outward}")

            p_grasp = _with_weekdays(
                _strip_with_names(person.get("grasp"), names_by_char_id), sc_ref_day
            )
            if p_grasp:
                people_lines.append(f"  Tầm hiểu biết ở cảnh này: {p_grasp}")

            p_knows = _with_weekdays(
                _format_list_or_str(person.get("knows"), names_by_char_id), sc_ref_day
            )
            if p_knows:
                people_lines.append(f"  Biết: {p_knows}")

            p_not_knows = _with_weekdays(
                _format_list_or_str(person.get("not_knows"), names_by_char_id),
                sc_ref_day,
            )
            if p_not_knows:
                people_lines.append(f"  Chưa biết: {p_not_knows}")

            p_misbelief = _with_weekdays(
                _strip_with_names(person.get("misbelief"), names_by_char_id), sc_ref_day
            )
            if p_misbelief:
                people_lines.append(f"  Tin sai: {p_misbelief}")

            p_may_guess = _with_weekdays(
                _format_list_or_str(person.get("may_guess"), names_by_char_id),
                sc_ref_day,
            )
            if p_may_guess:
                people_lines.append(f"  Được đoán: {p_may_guess}")

        if people_lines:
            lines.append("Người có mặt:")
            lines.extend(people_lines)

        cb_lines: list[str] = []
        for cb in scene.get("callbacks") or []:
            raw_cb = cb.get("how") if isinstance(cb, dict) else cb
            cleaned_cb = _with_weekdays(
                _strip_with_names(raw_cb, names_by_char_id), sc_ref_day
            )
            if cleaned_cb:
                cb_lines.append(f"  - {cleaned_cb}")
        if cb_lines:
            lines.append("Chi tiết cũ nên chạm:")
            lines.extend(cb_lines)

        must_lines: list[str] = []
        for m_item in scene.get("must") or []:
            cleaned_m = _with_weekdays(
                _strip_with_names(m_item, names_by_char_id), sc_ref_day
            )
            if cleaned_m:
                must_lines.append(f"  - {cleaned_m}")
        for add_text in additions_by_scene.get(scene_index, ()):
            add_with_wd = _with_weekdays(add_text, sc_ref_day)
            if add_with_wd:
                must_lines.append(f"  - {add_with_wd}")
        if must_lines:
            lines.append("Buộc:")
            lines.extend(must_lines)

        lens_val = _with_weekdays(
            _strip_with_names(scene.get("lens"), names_by_char_id), sc_ref_day
        )
        if lens_val:
            lines.append(f"Ống kính: {lens_val}")

        physical_val = _with_weekdays(
            _strip_with_names(scene.get("physical"), names_by_char_id), sc_ref_day
        )
        if physical_val:
            lines.append(f"Trạng thái vật lý: {physical_val}")

    return _to_nfc("\n".join(lines))
