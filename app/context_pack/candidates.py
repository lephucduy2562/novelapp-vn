"""Gom ứng viên ký ức từ sổ nhân vật và biên niên cho vai bản giao (brief)."""

from __future__ import annotations

import re
import sqlite3
from typing import Any
import unicodedata

from app.context_pack.builder import ROLE_PACKET_SPECS, _TIME_OF_DAY_LABELS
from app.storage import get_chapter, list_chapters
from app.world import (
    calendar_day_label,
    format_story_day,
    get_setting_profile,
    list_calendar_marks,
    list_characters,
    list_story_events,
    list_story_facts,
    load_character_card_schema,
    list_recent_character_scene_traces,
    next_chapter_start_day,
    relative_day_label,
    story_day_to_date,
)
from app.world.foreshadow import _display_foreshadow_label, list_foreshadows

_PRIORITY_ATTR_RANK: dict[str, int] = {
    "body": 0,
    "location": 1,
    "possession": 2,
    "mood": 3,
}

_PATH_KEYS: tuple[str, ...] = ("a", "b", "c", "d", "e", "f", "g", "h", "i", "k", "l")
_RECALL_SATURATION_UNITS: float = 8.0

_MULTI_SPACE_RE = re.compile(r"\s+")
_FTS_CLAUSE_SPLIT_RE = re.compile(r'[,.;:!?()\[\]{}"\'«»“”‘’—–/\\\n\r]+')
_WORD_TOKEN_RE = re.compile(r"[^\W_]+", flags=re.UNICODE)
_LINE_ID_PREFIX_RE = re.compile(r"^- \[([EGSFD])-([1-9][0-9]*)\]")
_FACT_ID_RE = re.compile(r"^F-([1-9][0-9]*)$")
_DEBT_ID_RE = re.compile(r"^D-([1-9][0-9]*)$")
_THREAD_ID_RE = re.compile(r"^T-([1-9][0-9]*)$")
_KNOWLEDGE_HOW_LABELS: dict[str, str] = {
    "witnessed": "tận mắt",
    "told": "được kể",
    "inferred": "tự suy ra",
    "lied_to": "bị lừa",
}


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _normalize_location_key(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    return _MULTI_SPACE_RE.sub(" ", _to_nfc(text)).strip().casefold()


def _normalize_location_display(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    return _to_nfc(text).strip()


def _is_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _resolve_caps(preset: Any) -> dict[str, int]:
    from app.preset.preset import _DEFAULT_CANDIDATE_CAPS

    caps = dict(_DEFAULT_CANDIDATE_CAPS)
    if isinstance(preset, dict):
        raw_caps = preset.get("candidate_caps")
        if isinstance(raw_caps, dict):
            for key, default_val in _DEFAULT_CANDIDATE_CAPS.items():
                val = raw_caps.get(key)
                if _is_int(val):
                    caps[key] = int(val)
                else:
                    caps[key] = default_val
    return caps


def _tokenize_words(text: str) -> list[str]:
    return _WORD_TOKEN_RE.findall(_to_nfc(text).casefold())


def _extract_query_clauses(query: str) -> list[list[str]]:
    cleaned = _to_nfc(query)
    clauses: list[list[str]] = []
    for seg in _FTS_CLAUSE_SPLIT_RE.split(cleaned):
        tokens = _tokenize_words(seg)
        if tokens:
            clauses.append(tokens)
    return clauses


def _fetch_multiword_character_names(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[tuple[str, ...]]:
    """Lấy mọi tên và biệt danh >= 2 âm tiết của nhân vật trong sách, xếp dài trước."""
    seen: set[tuple[str, ...]] = set()
    for ch in list_characters(connection, book_id, include_deleted=False):
        raw_names: list[Any] = [ch.get("name")]
        aliases = ch.get("aliases")
        if isinstance(aliases, list):
            raw_names.extend(aliases)
        for raw in raw_names:
            if not isinstance(raw, str):
                continue
            toks = tuple(_tokenize_words(raw))
            if len(toks) >= 2:
                seen.add(toks)
    return sorted(seen, key=lambda item: (-len(item), item))


def _build_phrase_query_plan(
    query: str,
    name_tuples: list[tuple[str, ...]] | None = None,
) -> dict[str, Any]:
    """Dựng kế hoạch tìm FTS5 theo cụm liền nhau cho câu hỏi đường g."""
    clauses = _extract_query_clauses(query)
    total_tokens = sum(len(c) for c in clauses)
    if total_tokens == 0:
        return {
            "fts_query": "",
            "content_segments": [],
            "content_bigrams": [],
            "name_phrases": [],
            "use_name_only": False,
        }

    if len(clauses) == 1 and len(clauses[0]) == 1:
        tok = clauses[0][0]
        return {
            "fts_query": f'"{tok}"',
            "content_segments": [clauses[0]],
            "content_bigrams": [tok],
            "name_phrases": [],
            "use_name_only": False,
        }

    if len(clauses) == 1 and len(clauses[0]) == 2:
        phrase = f"{clauses[0][0]} {clauses[0][1]}"
        return {
            "fts_query": f'"{phrase}"',
            "content_segments": [clauses[0]],
            "content_bigrams": [phrase],
            "name_phrases": [],
            "use_name_only": False,
        }

    names_sorted = name_tuples or []
    content_segments: list[list[str]] = []
    content_singles: list[str] = []
    seen_singles: set[str] = set()
    name_phrases: list[str] = []
    seen_names: set[str] = set()

    for clause in clauses:
        if len(clause) < 2:
            tok = clause[0]
            if tok not in seen_singles:
                seen_singles.add(tok)
                content_singles.append(tok)
            continue
        buf: list[str] = []
        idx = 0
        while idx < len(clause):
            matched_name: tuple[str, ...] | None = None
            for nt in names_sorted:
                nlen = len(nt)
                if idx + nlen <= len(clause) and tuple(clause[idx : idx + nlen]) == nt:
                    matched_name = nt
                    break
            if matched_name is not None:
                if len(buf) >= 2:
                    content_segments.append(buf)
                elif len(buf) == 1 and buf[0] not in seen_singles:
                    seen_singles.add(buf[0])
                    content_singles.append(buf[0])
                buf = []
                n_str = " ".join(matched_name)
                if n_str not in seen_names:
                    seen_names.add(n_str)
                    name_phrases.append(n_str)
                idx += len(matched_name)
            else:
                buf.append(clause[idx])
                idx += 1
        if len(buf) >= 2:
            content_segments.append(buf)
        elif len(buf) == 1 and buf[0] not in seen_singles:
            seen_singles.add(buf[0])
            content_singles.append(buf[0])

    content_bigrams: list[str] = []
    seen_bi: set[str] = set()
    for seg in content_segments:
        for i in range(len(seg) - 1):
            bi = f"{seg[i]} {seg[i + 1]}"
            if bi not in seen_bi:
                seen_bi.add(bi)
                content_bigrams.append(bi)

    if content_bigrams:
        fts_query = " OR ".join(f'"{bi}"' for bi in content_bigrams)
        return {
            "fts_query": fts_query,
            "content_segments": content_segments,
            "content_bigrams": content_bigrams,
            "name_phrases": name_phrases,
            "use_name_only": False,
        }

    # Câu có tên người kèm chữ đơn nội dung (vd "Minh Khoa ngã", "ô Ngọc Hân"):
    # bắt buộc khớp ít nhất một chữ nội dung, dùng tên người để xếp ưu tiên lên trước
    if content_singles:
        fts_query = " OR ".join(f'"{tok}"' for tok in content_singles)
        return {
            "fts_query": fts_query,
            "content_segments": [[tok] for tok in content_singles],
            "content_bigrams": content_singles,
            "name_phrases": name_phrases,
            "use_name_only": False,
        }

    if name_phrases:
        fts_query = " OR ".join(f'"{np}"' for np in name_phrases)
        return {
            "fts_query": fts_query,
            "content_segments": [],
            "content_bigrams": [],
            "name_phrases": name_phrases,
            "use_name_only": True,
        }

    return {
        "fts_query": "",
        "content_segments": [],
        "content_bigrams": [],
        "name_phrases": [],
        "use_name_only": False,
    }


def _collect_doc_ngrams(tokens: list[str], max_len: int) -> set[tuple[str, ...]]:
    ngrams: set[tuple[str, ...]] = set()
    tlen = len(tokens)
    for n in range(1, min(max_len, tlen) + 1):
        for i in range(tlen - n + 1):
            ngrams.add(tuple(tokens[i : i + n]))
    return ngrams


def _ledger_row_effective(
    row: dict[str, Any],
    chapter_number: int,
    scene_day: int | None,
) -> bool:
    """Kiểm hiệu lực hàng state_row hoặc relation theo trục kể (< N) và trục truyện (ngày D)."""
    fc = row.get("from_chapter_number")
    if fc is not None and int(fc) >= chapter_number:
        return False

    tc = row.get("to_chapter_number")
    unclosed_by_chapter = tc is None or int(tc) >= chapter_number
    if scene_day is None:
        return unclosed_by_chapter

    vf = row.get("valid_from_day")
    if vf is not None and int(vf) > scene_day:
        return False
    if unclosed_by_chapter:
        return True

    vt = row.get("valid_to_day")
    return vt is not None and scene_day < int(vt)


def _goal_open_at_chapter(goal: dict[str, Any], chapter_number: int) -> bool:
    """Kiểm mục tiêu đang mở tính tới chương N."""
    opened = goal.get("opened_chapter_number")
    if opened is not None and int(opened) >= chapter_number:
        return False
    if str(goal.get("status")) == "active":
        return True
    closed = goal.get("closed_chapter_number")
    return closed is not None and int(closed) >= chapter_number


def _event_passes_scene_day(event: dict[str, Any], scene_day: int | None) -> bool:
    if scene_day is None:
        return True
    ev_day = event.get("story_day")
    if ev_day is None:
        return True
    return int(ev_day) <= scene_day


def _state_row_sort_key(row: dict[str, Any]) -> tuple[int, int, int, int, int, int]:
    attr_rank = _PRIORITY_ATTR_RANK.get(str(row.get("attr_key") or ""), 4)
    fc = row.get("from_chapter_number")
    lu = row.get("last_used_chapter_number")
    return (
        attr_rank,
        1 if fc is None else 0,
        -(int(fc) if fc is not None else 0),
        1 if lu is None else 0,
        -(int(lu) if lu is not None else 0),
        -int(row["id"]),
    )


def _goal_sort_key(goal: dict[str, Any]) -> tuple[int, int, int]:
    oc = goal.get("opened_chapter_number")
    return (
        1 if oc is None else 0,
        -(int(oc) if oc is not None else 0),
        int(goal["id"]),
    )


def _format_state_line(
    row: dict[str, Any],
    attrs_map: dict[str, str],
    *,
    char_name: str | None = None,
    profile: dict[str, Any] | None = None,
) -> str:
    attr_key = str(row["attr_key"])
    attr_label = attrs_map.get(attr_key, attr_key)
    vf = row.get("valid_from_day")
    if vf is not None:
        vf_int = int(vf)
        if isinstance(profile, dict) and profile.get("calendar_kind") == "solar":
            day_suffix = f" (từ {format_story_day(vf_int, profile)})"
        else:
            day_suffix = f" (từ ngày {vf_int})"
    else:
        day_suffix = ""
    prefix = f"{char_name}: " if char_name is not None else ""
    return f"- [S-{int(row['id'])}] {prefix}{attr_label}: {row['value']}{day_suffix}"


def _format_goal_line(goal: dict[str, Any]) -> str:
    return f"- [G-{int(goal['id'])}] Mục tiêu đang theo: {goal['content']}"


def _format_dual_card_directions(
    pair_row: dict[str, Any],
    shared_scenes: list[tuple[int, int | None]],
    relations_by_pair: dict[tuple[int, int], list[dict[str, Any]]],
    char_name_by_id: dict[int, str],
    current_chapter_number: int,
) -> dict[str, Any]:
    """Chuẩn bị dữ liệu hiển thị thẻ đôi (lịch sử chung + hai chiều theo ngày từng cảnh)."""
    first_id = int(pair_row["first_character_id"])
    second_id = int(pair_row["second_character_id"])
    name_a = char_name_by_id[first_id]
    name_b = char_name_by_id[second_id]
    shared_history = _to_nfc(str(pair_row.get("shared_history") or "")).strip()

    direction_lines: list[str] = []
    for from_id, to_id in ((first_id, second_id), (second_id, first_id)):
        from_name = char_name_by_id[from_id]
        to_name = char_name_by_id[to_id]
        pair_rels = relations_by_pair.get((from_id, to_id), [])

        per_scene_states: list[tuple[int, tuple[tuple[str, str], ...]]] = []
        for sc_idx, sc_day in shared_scenes:
            matched = tuple(
                (
                    _to_nfc(str(rel.get("bond_role") or "")).strip(),
                    _to_nfc(str(rel.get("note") or "")).strip(),
                )
                for rel in pair_rels
                if _ledger_row_effective(rel, current_chapter_number, sc_day)
            )
            per_scene_states.append((sc_idx, matched))

        unique_states = {state for _, state in per_scene_states}
        if len(unique_states) <= 1:
            only_state = per_scene_states[0][1] if per_scene_states else ()
            if not only_state:
                direction_lines.append(f"- {from_name} → {to_name}: (chưa ghi)")
            else:
                for bond_role, note in only_state:
                    role_part = f" [{bond_role}]" if bond_role else ""
                    note_part = f": {note}" if note else ""
                    direction_lines.append(f"- {from_name} → {to_name}{role_part}{note_part}")
        else:
            grouped_scenes: list[tuple[tuple[tuple[str, str], ...], list[int]]] = []
            group_idx_by_state: dict[tuple[tuple[str, str], ...], int] = {}
            for sc_idx, state in per_scene_states:
                if state not in group_idx_by_state:
                    group_idx_by_state[state] = len(grouped_scenes)
                    grouped_scenes.append((state, []))
                grouped_scenes[group_idx_by_state[state]][1].append(sc_idx)

            for state, sc_indices in grouped_scenes:
                sc_label = ", ".join(str(idx) for idx in sc_indices)
                scene_prefix = f" (cảnh {sc_label})"
                if not state:
                    direction_lines.append(
                        f"- {from_name} → {to_name}{scene_prefix}: (chưa ghi)"
                    )
                else:
                    for bond_role, note in state:
                        role_part = f" [{bond_role}]" if bond_role else ""
                        note_part = f": {note}" if note else ""
                        direction_lines.append(
                            f"- {from_name} → {to_name}{scene_prefix}{role_part}{note_part}"
                        )

    return {
        "first_character_id": first_id,
        "second_character_id": second_id,
        "first_character_name": name_a,
        "second_character_name": name_b,
        "shared_history": shared_history,
        "direction_lines": direction_lines,
    }


def _format_event_line(
    ev: dict[str, Any],
    anchor_day: int | None,
    active_chapter_by_id: dict[int, dict[str, Any]],
    scene_loc_by_key: dict[tuple[int, int, int], str],
    all_char_name_by_id: dict[int, str],
    profile: dict[str, Any] | None = None,
    marks_by_day: dict[int, str] | None = None,
) -> str:
    is_solar = isinstance(profile, dict) and profile.get("calendar_kind") == "solar"
    ev_day = ev.get("story_day")
    tod = ev.get("time_of_day")
    tod_part = f", {_TIME_OF_DAY_LABELS[tod]}" if tod in _TIME_OF_DAY_LABELS else ""

    if ev_day is not None:
        s_day = int(ev_day)
        if is_solar:
            certainty = ev.get("day_certainty") or "exact"
            mark = marks_by_day.get(s_day) if marks_by_day else None
            mark_part = f", {mark}" if mark else ""
            if certainty == "exact":
                if anchor_day is not None:
                    try:
                        rel_label = calendar_day_label(s_day, anchor_day, profile, tod)
                        date_part = f"{rel_label}, ngày truyện {s_day}{mark_part}"
                        if (
                            story_day_to_date(s_day, profile) is not None
                            and story_day_to_date(anchor_day, profile) is not None
                        ):
                            tod_part = ""
                    except ValueError:
                        date_part = f"{format_story_day(s_day, profile)}{mark_part}"
                else:
                    date_part = f"{format_story_day(s_day, profile)}{mark_part}"
            else:
                date_part = f"khoảng {format_story_day(s_day, profile)}{mark_part}"
        elif anchor_day is not None:
            try:
                rel_label = relative_day_label(s_day, anchor_day)
                date_part = f"{rel_label} (ngày {s_day})"
            except ValueError:
                date_part = f"ngày {s_day}"
        else:
            date_part = f"ngày {s_day}"
    else:
        ev_chap_id = ev.get("chapter_id")
        if ev_chap_id is not None and int(ev_chap_id) in active_chapter_by_id:
            chap_num = int(active_chapter_by_id[int(ev_chap_id)]["number"])
            date_part = f"không rõ ngày (chương {chap_num})"
        else:
            date_part = "không rõ ngày"

    ev_chap_id = ev.get("chapter_id")
    ev_ver_id = ev.get("chapter_version_id")
    ev_sc_idx = ev.get("scene_index")
    loc_display = ""
    if ev_chap_id is not None and ev_ver_id is not None and ev_sc_idx is not None:
        loc_display = scene_loc_by_key.get(
            (int(ev_chap_id), int(ev_ver_id), int(ev_sc_idx)), ""
        )
    loc_part = f", tại {loc_display}" if loc_display else ""

    cids = ev.get("character_ids") or []
    names = [
        all_char_name_by_id[int(cid)]
        for cid in cids
        if _is_int(cid) and int(cid) in all_char_name_by_id
    ]
    part_part = f" — có mặt: {', '.join(names)}" if names else ""

    hwids = ev.get("hidden_witness_ids") or []
    hw_names = [
        all_char_name_by_id[int(cid)]
        for cid in hwids
        if _is_int(cid) and int(cid) in all_char_name_by_id
    ]
    hw_part = (
        f" — biết lén (người có mặt không biết): {', '.join(hw_names)}"
        if hw_names
        else ""
    )

    offstage_part = " (ngoài trang)" if ev.get("offstage") else ""

    return f"- [E-{int(ev['id'])}] {date_part}{tod_part}{loc_part} — {ev['content']}{offstage_part}{part_part}{hw_part}"


def _fetch_book_state_rows(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    cur = connection.execute(
        "SELECT id, book_id, subject_character_id, attr_key, value, quote, valid_from_day, "
        "valid_to_day, from_chapter_number, to_chapter_number, from_story_event_id, "
        "pinned, last_used_chapter_number, source, created_at "
        "FROM state_row WHERE book_id = ? ORDER BY id ASC",
        (book_id,),
    )
    cols = [col[0] for col in cur.description]
    return [
        dict(row) if isinstance(row, sqlite3.Row) else dict(zip(cols, row))
        for row in cur.fetchall()
    ]


def _fetch_book_relations(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    cur = connection.execute(
        "SELECT id, book_id, from_character_id, to_character_id, bond_role, note, "
        "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
        "from_story_event_id, source, created_at "
        "FROM relation WHERE book_id = ? ORDER BY id ASC",
        (book_id,),
    )
    cols = [col[0] for col in cur.description]
    return [
        dict(row) if isinstance(row, sqlite3.Row) else dict(zip(cols, row))
        for row in cur.fetchall()
    ]


def _fetch_book_character_pairs(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    cur = connection.execute(
        "SELECT id, book_id, first_character_id, second_character_id, "
        "shared_history, source, created_at, updated_at "
        "FROM character_pair WHERE book_id = ? ORDER BY id ASC",
        (book_id,),
    )
    cols = [col[0] for col in cur.description]
    return [
        dict(row) if isinstance(row, sqlite3.Row) else dict(zip(cols, row))
        for row in cur.fetchall()
    ]


def _build_present_dual_card_entries(
    parsed_scenes: list[dict[str, Any]],
    pair_rows: list[dict[str, Any]],
    relations_by_pair: dict[tuple[int, int], list[dict[str, Any]]],
    active_char_name_by_id: dict[int, str],
    present_rank_by_cid: dict[int, int],
    current_chapter_number: int,
) -> list[dict[str, Any]]:
    """Tìm các thẻ đôi có hai nhân vật cùng có mặt trong ít nhất một cảnh và định dạng nội dung."""
    if not parsed_scenes or not pair_rows:
        return []

    scenes_by_pair: dict[tuple[int, int], list[tuple[int, int | None]]] = {}
    for sc_idx, p_sc in enumerate(parsed_scenes, start=1):
        sc_cids = p_sc["present_ids"]
        if len(sc_cids) < 2:
            continue
        sc_day = p_sc["scene_day"]
        for idx_a, cid_a in enumerate(sc_cids):
            for cid_b in sc_cids[idx_a + 1 :]:
                canon = (min(cid_a, cid_b), max(cid_a, cid_b))
                scenes_by_pair.setdefault(canon, []).append((sc_idx, sc_day))

    matching_pairs: list[dict[str, Any]] = []
    for pair_row in pair_rows:
        first_id = int(pair_row["first_character_id"])
        second_id = int(pair_row["second_character_id"])
        if first_id not in active_char_name_by_id or second_id not in active_char_name_by_id:
            continue
        if (first_id, second_id) in scenes_by_pair:
            matching_pairs.append(pair_row)

    matching_pairs.sort(
        key=lambda row: (
            min(
                present_rank_by_cid[int(row["first_character_id"])],
                present_rank_by_cid[int(row["second_character_id"])],
            ),
            max(
                present_rank_by_cid[int(row["first_character_id"])],
                present_rank_by_cid[int(row["second_character_id"])],
            ),
            int(row["id"]),
        )
    )

    entries: list[dict[str, Any]] = []
    for pair_row in matching_pairs:
        canon = (
            int(pair_row["first_character_id"]),
            int(pair_row["second_character_id"]),
        )
        entries.append(
            _format_dual_card_directions(
                pair_row=pair_row,
                shared_scenes=scenes_by_pair[canon],
                relations_by_pair=relations_by_pair,
                char_name_by_id=active_char_name_by_id,
                current_chapter_number=current_chapter_number,
            )
        )
    return entries


def _fetch_book_goals(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    cur = connection.execute(
        "SELECT cg.id, cg.character_id, cg.content, cg.status, cg.opened_chapter_number, "
        "cg.closed_chapter_number, cg.plot_thread_id, cg.from_story_event_id, "
        "cg.source, cg.created_at "
        "FROM character_goal cg "
        "JOIN character c ON c.id = cg.character_id "
        "WHERE c.book_id = ? AND c.deleted = 0 "
        "ORDER BY cg.id ASC",
        (book_id,),
    )
    cols = [col[0] for col in cur.description]
    return [
        dict(row) if isinstance(row, sqlite3.Row) else dict(zip(cols, row))
        for row in cur.fetchall()
    ]


def _fetch_book_table_event_links(
    connection: sqlite3.Connection,
    book_id: int,
    target_table: str,
) -> list[tuple[int, int]]:
    rows = connection.execute(
        "SELECT el.story_event_id, el.target_id "
        "FROM event_link el "
        "JOIN story_event se ON se.id = el.story_event_id "
        "WHERE se.book_id = ? AND se.deleted = 0 AND el.target_table = ? "
        "ORDER BY el.id ASC",
        (book_id, target_table),
    ).fetchall()
    return [(int(row[0]), int(row[1])) for row in rows]


def _fetch_book_goal_event_links(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[tuple[int, int]]:
    return _fetch_book_table_event_links(connection, book_id, "character_goal")


def _fetch_book_scene_locations(
    connection: sqlite3.Connection,
    book_id: int,
) -> tuple[dict[tuple[int, int, int], str], dict[tuple[int, int, int], str]]:
    rows = connection.execute(
        "SELECT s.chapter_id, s.chapter_version_id, s.scene_index, s.location "
        "FROM scene s "
        "JOIN chapter c ON c.id = s.chapter_id "
        "WHERE c.book_id = ? AND c.deleted = 0 "
        "ORDER BY s.id ASC",
        (book_id,),
    ).fetchall()
    display_by_key: dict[tuple[int, int, int], str] = {}
    norm_by_key: dict[tuple[int, int, int], str] = {}
    for row in rows:
        key = (int(row[0]), int(row[1]), int(row[2]))
        if key not in display_by_key:
            raw_loc = row[3]
            display_by_key[key] = _normalize_location_display(raw_loc)
            norm_by_key[key] = _normalize_location_key(raw_loc)
    return display_by_key, norm_by_key


def _search_memory_book_scored(
    connection: sqlite3.Connection,
    book_id: int,
    query: str,
    *,
    name_tuples: list[tuple[str, ...]] | None = None,
    present_single_names: set[str] | None = None,
) -> list[dict[str, Any]]:
    resolved_names = (
        _fetch_multiword_character_names(connection, book_id)
        if name_tuples is None
        else name_tuples
    )
    plan = _build_phrase_query_plan(query, name_tuples=resolved_names)
    fts_query = str(plan["fts_query"])
    if not fts_query:
        return []
    try:
        rows = connection.execute(
            "SELECT memory_fts.target_table, memory_fts.target_id, "
            "bm25(memory_fts) AS bm25_score, "
            "CASE "
            "  WHEN memory_fts.target_table = 'story_event' THEN story_event.content "
            "  ELSE state_row.value "
            "END AS doc_text "
            "FROM memory_fts "
            "LEFT JOIN story_event "
            "ON memory_fts.target_table = 'story_event' "
            "AND story_event.id = CAST(memory_fts.target_id AS INTEGER) "
            "LEFT JOIN state_row "
            "ON memory_fts.target_table = 'state_row' "
            "AND state_row.id = CAST(memory_fts.target_id AS INTEGER) "
            "WHERE memory_fts MATCH ? "
            "AND ("
            "(memory_fts.target_table = 'story_event' AND story_event.book_id = ? AND story_event.deleted = 0) "
            "OR (memory_fts.target_table = 'state_row' AND state_row.book_id = ?)"
            ") "
            "ORDER BY bm25(memory_fts) ASC, memory_fts.rowid ASC",
            (fts_query, book_id, book_id),
        ).fetchall()
    except sqlite3.OperationalError:
        return []

    if not rows:
        return []

    content_segments: list[list[str]] = plan["content_segments"]
    name_phrases: list[str] = plan["name_phrases"]
    use_name_only: bool = bool(plan["use_name_only"])

    raw_unit_strings = list(plan.get("content_bigrams") or ())
    if not raw_unit_strings and name_phrases:
        raw_unit_strings = list(name_phrases)
    match_unit_tuples = [
        tuple(_tokenize_words(u)) for u in raw_unit_strings if _tokenize_words(u)
    ]
    match_max_len = max((len(u) for u in match_unit_tuples), default=2)

    content_unit_tuples: list[tuple[str, ...]] = []
    seen_unit_tuples: set[tuple[str, ...]] = set()
    content_all_ngrams: list[tuple[str, ...]] = []
    max_ngram_len = max(2, match_max_len)
    for seg in content_segments:
        if len(seg) == 1:
            unit = (seg[0],)
            content_all_ngrams.append(unit)
            if unit not in seen_unit_tuples:
                seen_unit_tuples.add(unit)
                content_unit_tuples.append(unit)
            continue
        for n in range(2, len(seg) + 1):
            if n > max_ngram_len:
                max_ngram_len = n
            for i in range(len(seg) - n + 1):
                ng = tuple(seg[i : i + n])
                content_all_ngrams.append(ng)
                if n == 2 and ng not in seen_unit_tuples:
                    seen_unit_tuples.add(ng)
                    content_unit_tuples.append(ng)
    name_tuples_in_q = [tuple(np.split()) for np in name_phrases]
    for nt in name_tuples_in_q:
        if len(nt) > max_ngram_len:
            max_ngram_len = len(nt)

    is_short_or_name_only = use_name_only or (
        not name_phrases
        and len(content_segments) <= 1
        and (not content_segments or len(content_segments[0]) <= 2)
    )

    row_doc_ngrams: list[set[tuple[str, ...]]] = [
        _collect_doc_ngrams(_tokenize_words(str(row[3] or "")), max_ngram_len)
        for row in rows
    ]

    mem_count_row = connection.execute(
        "SELECT (SELECT COUNT(*) FROM story_event WHERE book_id = ? AND deleted = 0) "
        "+ (SELECT COUNT(*) FROM state_row WHERE book_id = ?)",
        (book_id, book_id),
    ).fetchone()
    n_mem = int(mem_count_row[0]) if mem_count_row is not None else 0

    scene_loc_rows = connection.execute(
        "SELECT s.location FROM scene s "
        "JOIN chapter c ON c.id = s.chapter_id "
        "WHERE c.book_id = ? AND c.deleted = 0 "
        "AND s.chapter_version_id = c.summarized_chapter_version_id "
        "AND s.location IS NOT NULL AND TRIM(s.location) != ''",
        (book_id,),
    ).fetchall()
    scene_loc_ngrams = [
        _collect_doc_ngrams(_tokenize_words(str(r[0])), max_ngram_len)
        for r in scene_loc_rows
    ]
    n_scenes = len(scene_loc_ngrams)

    m_units = len(match_unit_tuples)
    raw_weights: list[float] = []
    for u in match_unit_tuples:
        df_mem = sum(1 for ngs in row_doc_ngrams if u in ngs)
        r_mem = (df_mem / n_mem) if (n_mem >= 5 and df_mem >= 3) else 0.0
        df_loc = sum(1 for ngs in scene_loc_ngrams if u in ngs)
        r_loc = (df_loc / n_scenes) if (n_scenes >= 4 and df_loc >= 3) else 0.0
        r = max(r_mem, r_loc)
        w_raw = max(0.05, (1.0 - r) ** 2) if r > 0.25 else 1.0
        if (
            present_single_names
            and m_units > 2
            and any(tok in present_single_names for tok in u)
        ):
            if all(tok in present_single_names for tok in u):
                w_raw *= 0.10
            else:
                w_raw *= 0.35
        raw_weights.append(w_raw)

    w_max = max(raw_weights, default=1.0)
    unit_weights = [(w / w_max if w_max > 0 else 1.0) for w in raw_weights]
    denom = min(float(m_units), _RECALL_SATURATION_UNITS) if m_units else 1.0

    scored_rows: list[dict[str, Any]] = []
    for idx, row in enumerate(rows):
        ttable = str(row[0])
        tid = int(row[1])
        bm25_val = float(row[2]) if row[2] is not None else 0.0
        doc_ngrams = row_doc_ngrams[idx]

        hit_weight = sum(
            unit_weights[i] for i, u in enumerate(match_unit_tuples) if u in doc_ngrams
        )
        match_score = min(1.0, hit_weight / denom) if match_unit_tuples else 1.0

        unit_hits = (
            0
            if is_short_or_name_only
            else sum(1 for unit in content_unit_tuples if unit in doc_ngrams)
        )
        max_hit_len = (
            0
            if is_short_or_name_only
            else max(
                (len(ng) for ng in content_all_ngrams if ng in doc_ngrams),
                default=0,
            )
        )
        name_hits = (
            0
            if is_short_or_name_only
            else sum(1 for nt in name_tuples_in_q if nt in doc_ngrams)
        )
        scored_rows.append(
            {
                "target_table": ttable,
                "target_id": tid,
                "match_score": float(match_score),
                "hit_weight": float(hit_weight),
                "sort_key": (
                    (idx,)
                    if is_short_or_name_only
                    else (-unit_hits, -max_hit_len, -name_hits, bm25_val, idx)
                ),
            }
        )

    if not is_short_or_name_only:
        scored_rows.sort(key=lambda item: item["sort_key"])
    return scored_rows


def _search_memory_book_unbounded(
    connection: sqlite3.Connection,
    book_id: int,
    query: str,
) -> list[tuple[str, int]]:
    hits = _search_memory_book_scored(connection, book_id, query)
    return [(str(item["target_table"]), int(item["target_id"])) for item in hits]


def _render_candidate_text(
    anchor_day: int | None,
    path_a_groups: list[tuple[str, list[str]]],
    lines_b: list[str],
    lines_c: list[str],
    lines_d: list[str],
    lines_e: list[str],
    lines_f: list[str],
    path_g_groups: list[tuple[str, list[str]]],
    lines_k: list[str],
    profile: dict[str, Any] | None = None,
    lines_i: list[str] | None = None,
    lines_h: list[str] | None = None,
    lines_l: list[str] | None = None,
) -> str:
    sections: list[str] = []

    if path_a_groups:
        sec_a = ["### Người có mặt: tình trạng và mục tiêu"]
        for char_name, char_lines in path_a_groups:
            sec_a.append(f"{char_name}:")
            sec_a.extend(char_lines)
        sections.extend(sec_a)

    if lines_b:
        sections.append("### Từng cặp: quan hệ")
        sections.extend(lines_b)

    if lines_c:
        sections.append("### Vừa xảy ra")
        sections.extend(lines_c)

    if lines_d:
        sections.append("### Chuyện cũ có chung người có mặt")
        sections.extend(lines_d)

    if lines_e:
        sections.append("### Gắn với mục tiêu đang theo")
        sections.extend(lines_e)

    if lines_f:
        sections.append("### Từng xảy ra ở nơi này")
        sections.extend(lines_f)

    if path_g_groups:
        sec_g = ["### Tìm theo điều dàn ý muốn nhớ"]
        for query_text, q_lines in path_g_groups:
            sec_g.append(f"Câu hỏi: {query_text}")
            sec_g.extend(q_lines)
        sections.extend(sec_g)

    if lines_k:
        sections.append("### Việc gần đây có người vắng mặt")
        sections.extend(lines_k)

    if lines_h:
        sections.append("### Hậu quả phải thấy")
        sections.extend(lines_h)

    if lines_i:
        sections.append("### Bảng ai biết gì")
        sections.extend(lines_i)

    if lines_l:
        sections.append("### Dấu vết hành xử")
        sections.extend(lines_l)

    if not sections:
        return ""

    header_lines = ["## Ứng viên ký ức"]
    if anchor_day is not None:
        if isinstance(profile, dict) and profile.get("calendar_kind") == "solar":
            anchor_text = format_story_day(anchor_day, profile)
        else:
            anchor_text = f"ngày {anchor_day}"
        header_lines.append(f"Mốc tính ngày: {anchor_text} (cảnh đầu chương này)")
    return "\n".join([*header_lines, *sections])


def _extract_used_ids(lines_by_path: dict[str, list[str]]) -> list[str]:
    parsed: set[tuple[str, int]] = set()
    for path_key in _PATH_KEYS:
        for line in lines_by_path[path_key]:
            match = _LINE_ID_PREFIX_RE.match(line)
            if match is not None:
                parsed.add((match.group(1), int(match.group(2))))
    return [f"{kind}-{num}" for kind, num in sorted(parsed)]


def _resolve_scene_days(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int,
    outline: Any,
    profile: dict[str, Any] | None = None,
) -> list[tuple[bool, int | None]]:
    """Tính (is_flashback, scene_day) cho từng cảnh hợp lệ trong dàn ý."""
    from app.pipeline.summarize import (
        _get_prev_chapter_day_and_approx,
        _get_previous_active_chapter,
    )

    prev_chapter = _get_previous_active_chapter(connection, book_id, chapter_number)
    if prev_chapter is None:
        start_day: int | None = 1
    else:
        prev_day, _ = _get_prev_chapter_day_and_approx(connection, prev_chapter)
        if prev_day is None:
            start_day = None
        else:
            time_plan = (
                (outline.get("time_plan") or {}) if isinstance(outline, dict) else {}
            )
            effective_profile = (
                profile if profile is not None else get_setting_profile(connection, book_id)
            )
            start_day = next_chapter_start_day(prev_day, time_plan, effective_profile)

    raw_scenes = (outline.get("scenes") or []) if isinstance(outline, dict) else []
    result: list[tuple[bool, int | None]] = []
    for sc in raw_scenes:
        if not isinstance(sc, dict):
            continue
        flashback_val = sc.get("flashback_day")
        if flashback_val is not None:
            is_flashback = True
            scene_day: int | None = int(flashback_val) if _is_int(flashback_val) else None
        else:
            is_flashback = False
            day_offset = sc.get("day_offset", 0)
            if start_day is not None and _is_int(day_offset):
                scene_day = start_day + int(day_offset)
            else:
                scene_day = None
        result.append((is_flashback, scene_day))
    return result


def _gather_candidates_core(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
    preset: dict[str, Any],
    *,
    for_brief: bool = False,
    prev_active_chapter_number: int | None = None,
    drop_order: list[str] | None = None,
    present_card_sg_uids_by_cid: dict[int, set[str]] | None = None,
) -> dict[str, Any]:
    """Lõi gom ứng viên ký ức dùng chung cho gather_candidates và render_brief_candidates."""
    from app.pipeline.outline import _CHAR_ID_RE

    if not _is_int(chapter_id):
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(chapter["book_id"])
    current_chapter_number = int(chapter["number"])
    caps = _resolve_caps(preset)
    min_match_score = float(preset.get("recall_min_match_score", 0.20)) if isinstance(preset, dict) else 0.20
    chapter_decay = float(preset.get("recall_chapter_decay", 0.02)) if isinstance(preset, dict) else 0.02
    profile = get_setting_profile(connection, book_id)
    marks_by_day: dict[int, str] = (
        {
            int(m["story_day"]): str(m["label"])
            for m in list_calendar_marks(connection, book_id)
        }
        if isinstance(profile, dict) and profile.get("calendar_kind") == "solar"
        else {}
    )

    all_chars = list_characters(connection, book_id, include_deleted=True)
    all_char_name_by_id: dict[int, str] = {
        int(c["id"]): str(c["name"]) for c in all_chars
    }
    active_char_by_id: dict[int, dict[str, Any]] = {
        int(c["id"]): c for c in all_chars if int(c["deleted"]) == 0
    }
    active_char_name_by_id: dict[int, str] = {
        cid: str(c["name"]) for cid, c in active_char_by_id.items()
    }

    active_chapters = list_chapters(connection, book_id, include_deleted=False)
    active_chapter_by_id: dict[int, dict[str, Any]] = {
        int(ch["id"]): ch for ch in active_chapters
    }
    non_empty_chapter_ids: set[int] = {
        int(r[0])
        for r in connection.execute(
            "SELECT c.id, cv.content FROM chapter c "
            "JOIN chapter_version cv ON cv.id = c.current_chapter_version_id "
            "WHERE c.book_id = ? AND c.deleted = 0",
            (book_id,),
        ).fetchall()
        if isinstance(r[1], str) and r[1].strip()
    }

    # Ngày bắt đầu chương và ngày từng cảnh
    raw_scenes = (outline.get("scenes") or []) if isinstance(outline, dict) else []
    dict_scenes = [sc for sc in raw_scenes if isinstance(sc, dict)]
    scene_days = _resolve_scene_days(
        connection, book_id, current_chapter_number, outline, profile=profile
    )
    parsed_scenes: list[dict[str, Any]] = []
    ordered_present_cids: list[int] = []
    seen_present_cids: set[int] = set()

    for idx, (sc, (is_flashback, scene_day)) in enumerate(
        zip(dict_scenes, scene_days), start=1
    ):
        scene_present_ids: list[int] = []
        seen_in_scene: set[int] = set()
        for raw_ref in sc.get("present") or []:
            if not isinstance(raw_ref, str):
                continue
            match = _CHAR_ID_RE.fullmatch(raw_ref.strip())
            if match is None:
                continue
            cid = int(match.group(1))
            if cid in active_char_by_id and cid not in seen_in_scene:
                seen_in_scene.add(cid)
                scene_present_ids.append(cid)
                if cid not in seen_present_cids:
                    seen_present_cids.add(cid)
                    ordered_present_cids.append(cid)

        raw_sc_idx = sc.get("scene_index")
        sc_idx = int(raw_sc_idx) if _is_int(raw_sc_idx) else idx
        beat_fact_ids: set[int] = set()
        beat_debt_ids: set[int] = set()
        beat_thread_ids: set[int] = set()
        for beat in sc.get("beats") or []:
            if not isinstance(beat, dict):
                continue
            for ref_key in ("reveals", "relies_on"):
                for entry in beat.get(ref_key) or []:
                    if not isinstance(entry, dict):
                        continue
                    raw_fid = entry.get("fact_id")
                    if isinstance(raw_fid, str):
                        m_fact = _FACT_ID_RE.fullmatch(raw_fid.strip())
                        if m_fact is not None:
                            beat_fact_ids.add(int(m_fact.group(1)))
            for entry in beat.get("debt_actions") or []:
                if not isinstance(entry, dict):
                    continue
                raw_did = entry.get("debt_id")
                if isinstance(raw_did, str):
                    m_debt = _DEBT_ID_RE.fullmatch(raw_did.strip())
                    if m_debt is not None:
                        beat_debt_ids.add(int(m_debt.group(1)))
            for raw_tid in beat.get("threads") or []:
                if isinstance(raw_tid, str):
                    m_thread = _THREAD_ID_RE.fullmatch(raw_tid.strip())
                    if m_thread is not None:
                        beat_thread_ids.add(int(m_thread.group(1)))

        parsed_scenes.append(
            {
                "scene_index": sc_idx,
                "is_flashback": is_flashback,
                "scene_day": scene_day,
                "present_ids": scene_present_ids,
                "present_set": set(scene_present_ids),
                "norm_loc": _normalize_location_key(sc.get("location")),
                "beat_fact_ids": beat_fact_ids,
                "beat_debt_ids": beat_debt_ids,
                "beat_thread_ids": beat_thread_ids,
            }
        )

    present_rank_by_cid: dict[int, int] = {
        cid: idx for idx, cid in enumerate(ordered_present_cids)
    }

    anchor_day: int | None = None
    for p_sc in parsed_scenes:
        if not p_sc["is_flashback"] and p_sc["scene_day"] is not None:
            anchor_day = int(p_sc["scene_day"])
            break

    # Nạp dữ liệu sách một lần từ DB
    card_schema = load_character_card_schema()
    attrs_map: dict[str, str] = {
        str(k): str(v) for k, v in (card_schema["state"]["attrs"] or {}).items()
    }

    all_events = list_story_events(connection, book_id, include_deleted=False)
    p31_events: list[dict[str, Any]] = []
    ev_chap_num_by_id: dict[int, int] = {}
    for ev in all_events:
        ev_chap_id = ev.get("chapter_id")
        if ev_chap_id is None:
            p31_events.append(ev)
            ev_chap_num_by_id[int(ev["id"])] = 0
        else:
            chap_obj = active_chapter_by_id.get(int(ev_chap_id))
            if chap_obj is None:
                continue
            chap_num = int(chap_obj["number"])
            if chap_num < current_chapter_number:
                p31_events.append(ev)
                ev_chap_num_by_id[int(ev["id"])] = chap_num

    recall_pool_by_id: dict[int, dict[str, Any]] = {
        int(ev["id"]): ev for ev in p31_events
    }
    p31_events = [
        ev for ev in p31_events if (ev.get("status") or "active") == "active"
    ]
    p31_events_by_id: dict[int, dict[str, Any]] = {
        int(ev["id"]): ev for ev in p31_events
    }

    all_state_rows = _fetch_book_state_rows(connection, book_id)
    state_rows_by_id: dict[int, dict[str, Any]] = {
        int(sr["id"]): sr for sr in all_state_rows
    }
    state_rows_by_char: dict[int, list[dict[str, Any]]] = {}
    for sr in all_state_rows:
        state_rows_by_char.setdefault(int(sr["subject_character_id"]), []).append(sr)

    all_relations = _fetch_book_relations(connection, book_id)
    relations_by_pair: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for rel in all_relations:
        relations_by_pair.setdefault(
            (int(rel["from_character_id"]), int(rel["to_character_id"])), []
        ).append(rel)
    all_character_pairs = _fetch_book_character_pairs(connection, book_id)

    all_goals = _fetch_book_goals(connection, book_id)
    open_goals_by_id: dict[int, dict[str, Any]] = {}
    open_goals_by_char: dict[int, list[dict[str, Any]]] = {}
    for goal in all_goals:
        if _goal_open_at_chapter(goal, current_chapter_number):
            gid = int(goal["id"])
            open_goals_by_id[gid] = goal
            open_goals_by_char.setdefault(int(goal["character_id"]), []).append(goal)

    goal_links = _fetch_book_goal_event_links(connection, book_id)
    open_goal_event_ids: set[int] = set()
    event_ids_by_open_goal: dict[int, list[int]] = {}
    seen_ev_per_goal: dict[int, set[int]] = {}
    for ev_id, target_goal_id in goal_links:
        if target_goal_id not in open_goals_by_id or ev_id not in p31_events_by_id:
            continue
        open_goal_event_ids.add(ev_id)
        seen_set = seen_ev_per_goal.setdefault(target_goal_id, set())
        if ev_id not in seen_set:
            seen_set.add(ev_id)
            event_ids_by_open_goal.setdefault(target_goal_id, []).append(ev_id)

    outline_thread_ids: list[int] = []
    seen_outline_tids: set[int] = set()
    outline_debt_ids: list[int] = []
    seen_outline_dids: set[int] = set()
    for p_sc in parsed_scenes:
        for tid in sorted(p_sc["beat_thread_ids"]):
            if tid not in seen_outline_tids:
                seen_outline_tids.add(tid)
                outline_thread_ids.append(tid)
        for did in sorted(p_sc["beat_debt_ids"]):
            if did not in seen_outline_dids:
                seen_outline_dids.add(did)
                outline_debt_ids.append(did)

    event_ids_by_thread: dict[int, list[int]] = {}
    if seen_outline_tids:
        seen_ev_per_thread: dict[int, set[int]] = {}
        for ev_id, target_tid in _fetch_book_table_event_links(
            connection, book_id, "plot_thread"
        ):
            if target_tid not in seen_outline_tids or ev_id not in p31_events_by_id:
                continue
            t_seen = seen_ev_per_thread.setdefault(target_tid, set())
            if ev_id not in t_seen:
                t_seen.add(ev_id)
                event_ids_by_thread.setdefault(target_tid, []).append(ev_id)

    event_ids_by_debt: dict[int, list[int]] = {}
    if seen_outline_dids:
        seen_ev_per_debt: dict[int, set[int]] = {}
        for ev_id, target_did in _fetch_book_table_event_links(
            connection, book_id, "foreshadow"
        ):
            if target_did not in seen_outline_dids or ev_id not in p31_events_by_id:
                continue
            d_seen = seen_ev_per_debt.setdefault(target_did, set())
            if ev_id not in d_seen:
                d_seen.add(ev_id)
                event_ids_by_debt.setdefault(target_did, []).append(ev_id)

    scene_loc_display_by_key, scene_loc_norm_by_key = _fetch_book_scene_locations(
        connection, book_id
    )

    # Chuẩn bị phần bất biến để tính điểm sự kiện
    ev_char_sets: dict[int, set[int]] = {}
    ev_hidden_sets: dict[int, set[int]] = {}
    ev_base_score: dict[int, float] = {}
    for ev in recall_pool_by_id.values():
        ev_id = int(ev["id"])
        ev_char_sets[ev_id] = {
            int(cid) for cid in (ev.get("character_ids") or []) if _is_int(cid)
        }
        ev_hidden_sets[ev_id] = {
            int(cid) for cid in (ev.get("hidden_witness_ids") or []) if _is_int(cid)
        }
        imp_part = int(ev["importance"]) / 3.0
        goal_part = 1.0 if ev_id in open_goal_event_ids else 0.0
        pin_part = 1.0 if int(ev["pinned"]) == 1 else 0.0
        ev_base_score[ev_id] = imp_part + goal_part + pin_part

    def _score_event_in_scene(ev: dict[str, Any], p_sc: dict[str, Any]) -> float:
        ev_id = int(ev["id"])
        scene_day = p_sc["scene_day"]
        ev_day = ev.get("story_day")
        if scene_day is not None and ev_day is not None:
            recency_part = 1.0 / (1.0 + (scene_day - int(ev_day)))
        else:
            recency_part = 0.0

        present_set = p_sc["present_set"]
        if present_set:
            present_part = len(ev_char_sets[ev_id] & present_set) / len(present_set)
        else:
            present_part = 0.0

        return ev_base_score[ev_id] + recency_part + present_part

    def _event_score_sort_key(item: tuple[int, float]) -> tuple[float, int, int]:
        ev_id, sc_val = item
        return (-sc_val, -ev_chap_num_by_id[ev_id], -ev_id)

    # Đường a: Người có mặt (state_row + character_goal)
    included_state_ids: set[int] = set()
    path_a_groups: list[tuple[str, list[str]]] = []
    path_a_by_cid: list[tuple[int, str, list[str]]] = []
    lines_a: list[str] = []

    if parsed_scenes:
        for cid in ordered_present_cids:
            char_days = [
                p_sc["scene_day"]
                for p_sc in parsed_scenes
                if cid in p_sc["present_set"]
            ]
            matched_states = [
                sr
                for sr in state_rows_by_char.get(cid, [])
                if any(
                    _ledger_row_effective(sr, current_chapter_number, d)
                    for d in char_days
                )
            ]
            matched_states.sort(key=_state_row_sort_key)
            knowhow_states = [
                sr for sr in matched_states if str(sr.get("attr_key") or "") == "world_knowhow"
            ]
            regular_states = [
                sr for sr in matched_states if str(sr.get("attr_key") or "") != "world_knowhow"
            ]
            capped_states = [
                *regular_states[: caps["state_rows_per_person"]],
                *knowhow_states,
            ]
            for sr in capped_states:
                included_state_ids.add(int(sr["id"]))

            matched_goals = list(open_goals_by_char.get(cid, []))
            matched_goals.sort(key=_goal_sort_key)

            char_lines = [
                *(
                    _format_state_line(sr, attrs_map, profile=profile)
                    for sr in capped_states
                ),
                *(_format_goal_line(g) for g in matched_goals),
            ]
            if char_lines:
                path_a_groups.append((active_char_name_by_id[cid], char_lines))
                path_a_by_cid.append((cid, active_char_name_by_id[cid], char_lines))
                lines_a.extend(char_lines)

    # Đường b: Thẻ đôi các cặp có mặt
    lines_b: list[str] = []
    dual_card_entries = _build_present_dual_card_entries(
        parsed_scenes=parsed_scenes,
        pair_rows=all_character_pairs,
        relations_by_pair=relations_by_pair,
        active_char_name_by_id=active_char_name_by_id,
        present_rank_by_cid=present_rank_by_cid,
        current_chapter_number=current_chapter_number,
    )
    shared_history_label = _to_nfc(
        str(card_schema["relation"].get("shared_history_label") or "Điểm xuất phát và lịch sử chung")
    )
    for entry in dual_card_entries:
        pair_title = f"{entry['first_character_name']} — {entry['second_character_name']}"
        if entry["shared_history"]:
            lines_b.append(
                f"- {pair_title}: {shared_history_label}: {entry['shared_history']}"
            )
        else:
            lines_b.append(f"- {pair_title}")
        lines_b.extend(entry["direction_lines"])

    seen_event_ids: set[int] = set()

    # Đường c: Vừa xảy ra (luôn chạy cả khi outline không có cảnh nào; chỉ đếm chương có chữ)
    prev_chapters_desc = sorted(
        (
            ch
            for ch in active_chapters
            if int(ch["number"]) < current_chapter_number
            and int(ch["id"]) in non_empty_chapter_ids
        ),
        key=lambda ch: (-int(ch["number"]), -int(ch["id"])),
    )
    recent_chap_ids = {
        int(ch["id"]) for ch in prev_chapters_desc[: caps["recent_chapters"]]
    }
    path_c_events: list[dict[str, Any]] = []
    if recent_chap_ids:
        for ev in p31_events:
            ev_chap_id = ev.get("chapter_id")
            if ev_chap_id is None or int(ev_chap_id) not in recent_chap_ids:
                continue
            if parsed_scenes:
                if not any(
                    _event_passes_scene_day(ev, p_sc["scene_day"])
                    for p_sc in parsed_scenes
                ):
                    continue
            path_c_events.append(ev)

    path_c_events.sort(
        key=lambda ev: (
            ev_chap_num_by_id[int(ev["id"])],
            0 if ev.get("scene_index") is None else 1,
            int(ev["scene_index"]) if ev.get("scene_index") is not None else 0,
            int(ev["id"]),
        )
    )
    lines_c: list[str] = []
    c_before_count = len(path_c_events)
    for ev in path_c_events:
        ev_id = int(ev["id"])
        seen_event_ids.add(ev_id)
        if (
            for_brief
            and prev_active_chapter_number is not None
            and ev_chap_num_by_id.get(ev_id) == prev_active_chapter_number
        ):
            continue
        lines_c.append(
            _format_event_line(
                ev,
                anchor_day,
                active_chapter_by_id,
                scene_loc_display_by_key,
                all_char_name_by_id,
                profile=profile,
                marks_by_day=marks_by_day,
            )
        )

    # Đường e: Theo mục tiêu đang mở của người có mặt
    lines_e: list[str] = []
    if parsed_scenes:
        e_best_scores: dict[int, float] = {}
        for cid in ordered_present_cids:
            owner_scenes = [
                p_sc for p_sc in parsed_scenes if cid in p_sc["present_set"]
            ]
            if not owner_scenes:
                continue
            for goal in open_goals_by_char.get(cid, []):
                gid = int(goal["id"])
                goal_scored: list[tuple[int, float]] = []
                for ev_id in event_ids_by_open_goal.get(gid, []):
                    if ev_id in seen_event_ids:
                        continue
                    ev = p31_events_by_id[ev_id]
                    qualifying_scenes = [
                        p_sc
                        for p_sc in owner_scenes
                        if _event_passes_scene_day(ev, p_sc["scene_day"])
                    ]
                    if not qualifying_scenes:
                        continue
                    best_sc = max(
                        _score_event_in_scene(ev, p_sc) for p_sc in qualifying_scenes
                    )
                    goal_scored.append((ev_id, best_sc))
                goal_scored.sort(key=_event_score_sort_key)
                for ev_id, sc_val in goal_scored[: caps["per_linked_item"]]:
                    prev_best = e_best_scores.get(ev_id)
                    if prev_best is None or sc_val > prev_best:
                        e_best_scores[ev_id] = sc_val

        for tid in outline_thread_ids:
            thread_scenes = [
                p_sc for p_sc in parsed_scenes if tid in p_sc["beat_thread_ids"]
            ]
            if not thread_scenes:
                continue
            thread_scored: list[tuple[int, float]] = []
            for ev_id in event_ids_by_thread.get(tid, []):
                if ev_id in seen_event_ids:
                    continue
                ev = p31_events_by_id[ev_id]
                qualifying_scenes = [
                    p_sc
                    for p_sc in thread_scenes
                    if _event_passes_scene_day(ev, p_sc["scene_day"])
                ]
                if not qualifying_scenes:
                    continue
                best_sc = max(
                    _score_event_in_scene(ev, p_sc) for p_sc in qualifying_scenes
                )
                thread_scored.append((ev_id, best_sc))
            thread_scored.sort(key=_event_score_sort_key)
            for ev_id, sc_val in thread_scored[: caps["per_linked_item"]]:
                prev_best = e_best_scores.get(ev_id)
                if prev_best is None or sc_val > prev_best:
                    e_best_scores[ev_id] = sc_val

        for did in outline_debt_ids:
            debt_scenes = [
                p_sc for p_sc in parsed_scenes if did in p_sc["beat_debt_ids"]
            ]
            if not debt_scenes:
                continue
            debt_scored: list[tuple[int, float]] = []
            for ev_id in event_ids_by_debt.get(did, []):
                if ev_id in seen_event_ids:
                    continue
                ev = p31_events_by_id[ev_id]
                qualifying_scenes = [
                    p_sc
                    for p_sc in debt_scenes
                    if _event_passes_scene_day(ev, p_sc["scene_day"])
                ]
                if not qualifying_scenes:
                    continue
                best_sc = max(
                    _score_event_in_scene(ev, p_sc) for p_sc in qualifying_scenes
                )
                debt_scored.append((ev_id, best_sc))
            debt_scored.sort(key=_event_score_sort_key)
            for ev_id, sc_val in debt_scored[: caps["per_linked_item"]]:
                prev_best = e_best_scores.get(ev_id)
                if prev_best is None or sc_val > prev_best:
                    e_best_scores[ev_id] = sc_val

        sorted_e = sorted(e_best_scores.items(), key=_event_score_sort_key)
        for ev_id, _ in sorted_e:
            seen_event_ids.add(ev_id)
            lines_e.append(
                _format_event_line(
                    p31_events_by_id[ev_id],
                    anchor_day,
                    active_chapter_by_id,
                    scene_loc_display_by_key,
                    all_char_name_by_id,
                    profile=profile,
                    marks_by_day=marks_by_day,
                )
            )

    # Đường d: Chung quá khứ (>= 2 người có mặt của cùng một cảnh tham gia)
    lines_d: list[str] = []
    if parsed_scenes:
        d_best_scores: dict[int, float] = {}
        for p_sc in parsed_scenes:
            present_set = p_sc["present_set"]
            if len(present_set) < 2:
                continue
            sc_day = p_sc["scene_day"]
            for ev in p31_events:
                ev_id = int(ev["id"])
                if ev_id in seen_event_ids:
                    continue
                if not _event_passes_scene_day(ev, sc_day):
                    continue
                if len(ev_char_sets[ev_id] & present_set) >= 2:
                    sc_val = _score_event_in_scene(ev, p_sc)
                    prev_best = d_best_scores.get(ev_id)
                    if prev_best is None or sc_val > prev_best:
                        d_best_scores[ev_id] = sc_val

        sorted_d = sorted(d_best_scores.items(), key=_event_score_sort_key)
        capped_d = sorted_d[: caps["shared_past"]]
        for ev_id, _ in capped_d:
            seen_event_ids.add(ev_id)
            lines_d.append(
                _format_event_line(
                    p31_events_by_id[ev_id],
                    anchor_day,
                    active_chapter_by_id,
                    scene_loc_display_by_key,
                    all_char_name_by_id,
                    profile=profile,
                    marks_by_day=marks_by_day,
                )
            )

    # Đường f: Cùng nơi
    lines_f: list[str] = []
    if parsed_scenes:
        f_best_scores: dict[int, float] = {}
        for p_sc in parsed_scenes:
            target_loc = p_sc["norm_loc"]
            if not target_loc:
                continue
            sc_day = p_sc["scene_day"]
            for ev in p31_events:
                ev_id = int(ev["id"])
                if ev_id in seen_event_ids:
                    continue
                if not _event_passes_scene_day(ev, sc_day):
                    continue
                ev_chap_id = ev.get("chapter_id")
                ev_ver_id = ev.get("chapter_version_id")
                ev_sc_idx = ev.get("scene_index")
                if ev_chap_id is None or ev_ver_id is None or ev_sc_idx is None:
                    continue
                ev_loc = scene_loc_norm_by_key.get(
                    (int(ev_chap_id), int(ev_ver_id), int(ev_sc_idx)), ""
                )
                if ev_loc == target_loc:
                    sc_val = _score_event_in_scene(ev, p_sc)
                    prev_best = f_best_scores.get(ev_id)
                    if prev_best is None or sc_val > prev_best:
                        f_best_scores[ev_id] = sc_val

        sorted_f = sorted(f_best_scores.items(), key=_event_score_sort_key)
        capped_f = sorted_f[: caps["same_place"]]
        for ev_id, _ in capped_f:
            seen_event_ids.add(ev_id)
            lines_f.append(
                _format_event_line(
                    p31_events_by_id[ev_id],
                    anchor_day,
                    active_chapter_by_id,
                    scene_loc_display_by_key,
                    all_char_name_by_id,
                    profile=profile,
                    marks_by_day=marks_by_day,
                )
            )

    # Đường g: Tìm chữ FTS5 theo recall_queries
    path_g_groups: list[tuple[str, list[str]]] = []
    recall_low_match_dropped = 0
    recall_duplicate_dropped = 0
    recall_raw_hits_count = 0
    recall_query_details: list[dict[str, Any]] = []
    path_g_kept_uids: set[str] = set()

    if parsed_scenes and isinstance(outline, dict):
        raw_queries = outline.get("recall_queries") or []
        seen_state_ids_g = set(included_state_ids)
        name_tuples_cached = _fetch_multiword_character_names(connection, book_id)
        present_single_names: set[str] = set()
        for cid_p in ordered_present_cids:
            ch_p = active_char_by_id.get(cid_p)
            if ch_p is None:
                continue
            raw_p_names: list[Any] = [ch_p.get("name")]
            aliases_p = ch_p.get("aliases")
            if isinstance(aliases_p, list):
                raw_p_names.extend(aliases_p)
            for raw_pn in raw_p_names:
                if not isinstance(raw_pn, str):
                    continue
                toks_pn = _tokenize_words(raw_pn)
                if len(toks_pn) == 1:
                    present_single_names.add(toks_pn[0])
        q_idx = 0
        for raw_q in raw_queries:
            if not isinstance(raw_q, str):
                continue
            q_display = _to_nfc(raw_q).strip()
            if not q_display:
                continue
            q_idx += 1
            scored_hits = _search_memory_book_scored(
                connection,
                book_id,
                q_display,
                name_tuples=name_tuples_cached,
                present_single_names=present_single_names,
            )
            if not for_brief:
                if not scored_hits:
                    continue
                q_lines: list[str] = []
                for hit in scored_hits:
                    target_table = str(hit["target_table"])
                    target_id = int(hit["target_id"])
                    if target_table == "story_event":
                        if target_id in seen_event_ids:
                            continue
                        ev = recall_pool_by_id.get(target_id)
                        if ev is None:
                            continue
                        if not any(
                            _event_passes_scene_day(ev, p_sc["scene_day"])
                            for p_sc in parsed_scenes
                        ):
                            continue
                        seen_event_ids.add(target_id)
                        formatted_ev = _format_event_line(
                            ev,
                            anchor_day,
                            active_chapter_by_id,
                            scene_loc_display_by_key,
                            all_char_name_by_id,
                            profile=profile,
                            marks_by_day=marks_by_day,
                        )
                        if (ev.get("status") or "active") != "active":
                            formatted_ev = f"{formatted_ev} (cũ)"
                        q_lines.append(formatted_ev)
                    elif target_table == "state_row":
                        if target_id in seen_state_ids_g:
                            continue
                        sr = state_rows_by_id.get(target_id)
                        if sr is None:
                            continue
                        subj_cid = int(sr["subject_character_id"])
                        if subj_cid not in active_char_name_by_id:
                            continue
                        if not any(
                            _ledger_row_effective(
                                sr, current_chapter_number, p_sc["scene_day"]
                            )
                            for p_sc in parsed_scenes
                        ):
                            continue
                        seen_state_ids_g.add(target_id)
                        q_lines.append(
                            _format_state_line(
                                sr,
                                attrs_map,
                                char_name=active_char_name_by_id[subj_cid],
                                profile=profile,
                            )
                        )
                    if len(q_lines) >= caps["per_recall_query"]:
                        break

                if q_lines:
                    path_g_groups.append((q_display, q_lines))
            else:
                q_candidates: list[dict[str, Any]] = []
                q_audit_items: list[dict[str, Any]] = []
                for hit in scored_hits:
                    target_table = str(hit["target_table"])
                    target_id = int(hit["target_id"])
                    m_score = float(hit["match_score"])

                    if target_table == "story_event":
                        ev = recall_pool_by_id.get(target_id)
                        if ev is None or not any(
                            _event_passes_scene_day(ev, p_sc["scene_day"])
                            for p_sc in parsed_scenes
                        ):
                            continue
                        recall_raw_hits_count += 1
                        item_chap_num = ev_chap_num_by_id.get(target_id)
                        pinned_flag = int(ev.get("pinned") or 0) == 1
                        dist = (
                            0
                            if pinned_flag
                            else max(
                                0,
                                current_chapter_number
                                - (item_chap_num if item_chap_num is not None else 0),
                            )
                        )
                        rank_sc = m_score / (1.0 + chapter_decay * dist)
                        uid = f"E-{target_id}"
                        if target_id in seen_event_ids:
                            recall_duplicate_dropped += 1
                            q_audit_items.append(
                                {
                                    "uid": uid,
                                    "match_score": round(m_score, 4),
                                    "rank_score": round(rank_sc, 4),
                                    "chapter_number": item_chap_num,
                                    "pinned": pinned_flag,
                                    "kept": False,
                                    "drop_reason": "trùng đường khác",
                                }
                            )
                            continue
                        if m_score < min_match_score:
                            recall_low_match_dropped += 1
                            q_audit_items.append(
                                {
                                    "uid": uid,
                                    "match_score": round(m_score, 4),
                                    "rank_score": round(rank_sc, 4),
                                    "chapter_number": item_chap_num,
                                    "pinned": pinned_flag,
                                    "kept": False,
                                    "drop_reason": f"độ khớp thấp ({m_score:.3f} < {min_match_score})",
                                }
                            )
                            continue
                        formatted_ev = _format_event_line(
                            ev,
                            anchor_day,
                            active_chapter_by_id,
                            scene_loc_display_by_key,
                            all_char_name_by_id,
                            profile=profile,
                            marks_by_day=marks_by_day,
                        )
                        if (ev.get("status") or "active") != "active":
                            formatted_ev = f"{formatted_ev} (cũ)"
                        q_candidates.append(
                            {
                                "uid": uid,
                                "table": "story_event",
                                "id": target_id,
                                "match_score": m_score,
                                "hit_weight": float(hit.get("hit_weight", 0.0)),
                                "rank_score": rank_sc,
                                "chapter_number": item_chap_num,
                                "pinned": pinned_flag,
                                "line": formatted_ev,
                            }
                        )
                    elif target_table == "state_row":
                        sr = state_rows_by_id.get(target_id)
                        if sr is None:
                            continue
                        subj_cid = int(sr["subject_character_id"])
                        if subj_cid not in active_char_name_by_id:
                            continue
                        if not any(
                            _ledger_row_effective(
                                sr, current_chapter_number, p_sc["scene_day"]
                            )
                            for p_sc in parsed_scenes
                        ):
                            continue
                        recall_raw_hits_count += 1
                        fc_num = sr.get("from_chapter_number")
                        item_chap_num = int(fc_num) if fc_num is not None else None
                        pinned_flag = int(sr.get("pinned") or 0) == 1
                        dist = (
                            0
                            if pinned_flag
                            else max(
                                0,
                                current_chapter_number
                                - (item_chap_num if item_chap_num is not None else 0),
                            )
                        )
                        rank_sc = m_score / (1.0 + chapter_decay * dist)
                        uid = f"S-{target_id}"
                        if target_id in seen_state_ids_g:
                            recall_duplicate_dropped += 1
                            q_audit_items.append(
                                {
                                    "uid": uid,
                                    "match_score": round(m_score, 4),
                                    "rank_score": round(rank_sc, 4),
                                    "chapter_number": item_chap_num,
                                    "pinned": pinned_flag,
                                    "kept": False,
                                    "drop_reason": "trùng đường khác",
                                }
                            )
                            continue
                        if m_score < min_match_score:
                            recall_low_match_dropped += 1
                            q_audit_items.append(
                                {
                                    "uid": uid,
                                    "match_score": round(m_score, 4),
                                    "rank_score": round(rank_sc, 4),
                                    "chapter_number": item_chap_num,
                                    "pinned": pinned_flag,
                                    "kept": False,
                                    "drop_reason": f"độ khớp thấp ({m_score:.3f} < {min_match_score})",
                                }
                            )
                            continue
                        q_candidates.append(
                            {
                                "uid": uid,
                                "table": "state_row",
                                "id": target_id,
                                "match_score": m_score,
                                "hit_weight": float(hit.get("hit_weight", 0.0)),
                                "rank_score": rank_sc,
                                "chapter_number": item_chap_num,
                                "pinned": pinned_flag,
                                "line": _format_state_line(
                                    sr,
                                    attrs_map,
                                    char_name=active_char_name_by_id[subj_cid],
                                    profile=profile,
                                ),
                            }
                        )

                q_candidates.sort(
                    key=lambda c_it: (
                        -float(c_it["rank_score"]),
                        -float(c_it["hit_weight"]),
                        -float(c_it["match_score"]),
                        -(int(c_it["chapter_number"]) if c_it["chapter_number"] is not None else -1),
                        int(c_it["id"]),
                    )
                )
                q_lines_kept: list[str] = []
                for c_it in q_candidates:
                    if c_it["table"] == "story_event":
                        seen_event_ids.add(int(c_it["id"]))
                    else:
                        seen_state_ids_g.add(int(c_it["id"]))
                    path_g_kept_uids.add(str(c_it["uid"]))
                    q_lines_kept.append(str(c_it["line"]))
                    q_audit_items.append(
                        {
                            "uid": c_it["uid"],
                            "match_score": round(float(c_it["match_score"]), 4),
                            "rank_score": round(float(c_it["rank_score"]), 4),
                            "chapter_number": c_it["chapter_number"],
                            "pinned": bool(c_it["pinned"]),
                            "kept": True,
                            "drop_reason": None,
                        }
                    )
                path_g_groups.append((q_display, q_lines_kept))
                recall_query_details.append(
                    {"query_index": q_idx, "items": q_audit_items}
                )

    # Đường k: Vắng mặt gần đây ([D - 2, D]; chạy dù knowledge_tracking_enabled tắt)
    k_items: list[dict[str, Any]] = []
    if parsed_scenes:
        k_best_scores: dict[int, float] = {}
        k_absent_cids: dict[int, set[int]] = {}
        for p_sc in parsed_scenes:
            sc_day = p_sc["scene_day"]
            present_set = p_sc["present_set"]
            if sc_day is None or len(present_set) < 2:
                continue
            min_day = sc_day - 2
            for ev in p31_events:
                ev_day = ev.get("story_day")
                if ev_day is None:
                    continue
                ev_day_int = int(ev_day)
                if not (min_day <= ev_day_int <= sc_day):
                    continue
                ev_id = int(ev["id"])
                ev_cids = ev_char_sets[ev_id]
                if not (ev_cids & present_set):
                    continue
                absent_in_sc = present_set - ev_cids - ev_hidden_sets[ev_id]
                if not absent_in_sc:
                    continue
                sc_val = _score_event_in_scene(ev, p_sc)
                prev_best = k_best_scores.get(ev_id)
                if prev_best is None or sc_val > prev_best:
                    k_best_scores[ev_id] = sc_val
                k_absent_cids.setdefault(ev_id, set()).update(absent_in_sc)

        sorted_k = sorted(k_best_scores.items(), key=_event_score_sort_key)
        for ev_id, _ in sorted_k[: caps["recent_absence"]]:
            base_line = _format_event_line(
                p31_events_by_id[ev_id],
                anchor_day,
                active_chapter_by_id,
                scene_loc_display_by_key,
                all_char_name_by_id,
                profile=profile,
                marks_by_day=marks_by_day,
            )
            ordered_absent = sorted(
                k_absent_cids[ev_id], key=lambda cid: present_rank_by_cid[cid]
            )
            absent_names_str = ", ".join(
                active_char_name_by_id[cid] for cid in ordered_absent
            )
            k_items.append(
                {
                    "ev_id": ev_id,
                    "absent_character_ids": ordered_absent,
                    "base_line": base_line,
                    "short_line": f"- [E-{ev_id}] vắng mặt: {absent_names_str}",
                    "full_line": f"{base_line} — vắng mặt: {absent_names_str}",
                }
            )

    def _build_lines_k() -> list[str]:
        cedfg_eids: set[int] = set()
        for line_list in (lines_c, lines_e, lines_d, lines_f):
            for ln in line_list:
                m = _LINE_ID_PREFIX_RE.match(ln)
                if m is not None and m.group(1) == "E":
                    cedfg_eids.add(int(m.group(2)))
        for _, q_lines in path_g_groups:
            for ln in q_lines:
                m = _LINE_ID_PREFIX_RE.match(ln)
                if m is not None and m.group(1) == "E":
                    cedfg_eids.add(int(m.group(2)))
        if not for_brief:
            return [
                item["short_line"] if item["ev_id"] in cedfg_eids else item["full_line"]
                for item in k_items
            ]

        prev_chap_eids: set[int] = (
            {
                int(item["ev_id"])
                for item in k_items
                if ev_chap_num_by_id.get(int(item["ev_id"])) == prev_active_chapter_number
            }
            if prev_active_chapter_number is not None
            else set()
        )
        already_printed_eids = cedfg_eids | prev_chap_eids

        result_k: list[str] = []
        seen_unprinted: set[int] = set()
        for item in k_items:
            ev_id_k = int(item["ev_id"])
            if ev_id_k not in already_printed_eids and ev_id_k not in seen_unprinted:
                seen_unprinted.add(ev_id_k)
                result_k.append(str(item["base_line"]))

        eids_by_cid: dict[int, list[str]] = {}
        for item in k_items:
            ev_id_k = int(item["ev_id"])
            uid_str = (
                f"E-{ev_id_k} (chương trước)"
                if (ev_id_k in prev_chap_eids and ev_id_k not in cedfg_eids)
                else f"E-{ev_id_k}"
            )
            for cid in item["absent_character_ids"]:
                eids_by_cid.setdefault(int(cid), []).append(uid_str)
        for cid in ordered_present_cids:
            missed = eids_by_cid.get(int(cid))
            if missed:
                c_name = active_char_name_by_id[int(cid)]
                result_k.append(f"- {c_name} vắng: {', '.join(missed)}")
        return result_k

    # Đường h: Hậu quả phải thấy (không trần; không bị cắt khi vượt trần; nhãn trùng mô tả in 1 lần)
    lines_h: list[str] = []
    consequence_debts_by_id: dict[int, dict[str, Any]] = {}
    if parsed_scenes:
        all_debts = sorted(
            list_foreshadows(connection, book_id, include_deleted=False),
            key=lambda d: int(d["id"]),
        )
        for debt in all_debts:
            if debt.get("kind") != "consequence":
                continue
            if debt.get("status") not in ("open", "partially"):
                continue
            holder_cid = debt.get("holder_character_id")
            if not _is_int(holder_cid) or int(holder_cid) not in present_rank_by_cid:
                continue
            did = int(debt["id"])
            holder_name = _to_nfc(active_char_name_by_id[int(holder_cid)])
            d_label = _to_nfc(_display_foreshadow_label(debt)).strip()
            d_content = _to_nfc(str(debt.get("content") or "")).strip()
            if not d_label or d_label.casefold() == d_content.casefold():
                lines_h.append(
                    f"- [D-{did}] Hậu quả phải thấy của {holder_name}: {d_content or d_label}"
                )
            else:
                lines_h.append(
                    f"- [D-{did}] Hậu quả phải thấy của {holder_name}: {d_label} — {d_content}"
                )
            consequence_debts_by_id[did] = debt

    # Đường i: Ai biết gì (khi knowledge_tracking_enabled bật; không bị cắt khi vượt trần)
    lines_i: list[str] = []
    path_i_meta_by_id: dict[int, dict[str, Any]] = {}
    debt_fact_links: dict[int, int] = {}
    knowledge_on = (
        bool(preset.get("knowledge_tracking_enabled", True))
        if isinstance(preset, dict)
        else True
    )
    if knowledge_on and parsed_scenes:
        all_facts = list_story_facts(connection, book_id, include_deleted=False)
        debt_fact_rows = connection.execute(
            "SELECT id, story_fact_id FROM foreshadow "
            "WHERE book_id = ? AND deleted = 0 AND story_fact_id IS NOT NULL",
            (book_id,),
        ).fetchall()
        debt_to_fact_id: dict[int, int] = {
            int(row[0]): int(row[1]) for row in debt_fact_rows
        }
        debt_fact_links.update(debt_to_fact_id)
        scene_debt_fact_sets: list[set[int]] = [
            {
                debt_to_fact_id[did]
                for did in p_sc["beat_debt_ids"]
                if did in debt_to_fact_id
            }
            for p_sc in parsed_scenes
        ]

        for fact in all_facts:
            if int(fact["common_knowledge"]) == 1:
                continue
            fid = int(fact["id"])
            k_by_cid = {int(k["character_id"]): k for k in fact.get("knowledge") or []}

            matched_scene_indices: list[int] = []
            seen_sc_idx: set[int] = set()
            involved_cids_set: set[int] = set()
            for p_sc, sc_debt_fids in zip(parsed_scenes, scene_debt_fact_sets):
                touches = (
                    fid in p_sc["beat_fact_ids"]
                    or fid in sc_debt_fids
                    or any(cid in k_by_cid for cid in p_sc["present_ids"])
                )
                if not touches:
                    continue
                sc_idx = int(p_sc["scene_index"])
                if sc_idx not in seen_sc_idx:
                    seen_sc_idx.add(sc_idx)
                    matched_scene_indices.append(sc_idx)
                involved_cids_set.update(p_sc["present_ids"])

            if not matched_scene_indices:
                continue

            ordered_involved = sorted(
                involved_cids_set, key=lambda cid: present_rank_by_cid[cid]
            )
            people_parts: list[str] = []
            for cid in ordered_involved:
                c_name = active_char_name_by_id[cid]
                k_row = k_by_cid.get(cid)
                if k_row is None:
                    level_text = "không biết"
                else:
                    status = str(k_row["status"])
                    if status == "knows":
                        detail_parts: list[str] = []
                        how = k_row.get("how")
                        if isinstance(how, str) and how in _KNOWLEDGE_HOW_LABELS:
                            detail_parts.append(_KNOWLEDGE_HOW_LABELS[how])
                        since_day = k_row.get("since_day")
                        if since_day is not None:
                            detail_parts.append(
                                f"từ {format_story_day(int(since_day), profile)}"
                            )
                        level_text = (
                            f"biết ({', '.join(detail_parts)})"
                            if detail_parts
                            else "biết"
                        )
                    elif status == "suspects":
                        level_text = "ngờ"
                    else:
                        belief = str(k_row.get("belief_text") or "")
                        level_text = f'tin sai: "{belief}"'
                people_parts.append(f"{c_name}: {level_text}")

            label_part = (
                f"{fact['label']} (chỉ tác giả)"
                if int(fact["author_only"]) == 1
                else str(fact["label"])
            )
            scenes_text = ", ".join(str(n) for n in matched_scene_indices)
            line = f"- [F-{fid}] {label_part}: {fact['content']} — cảnh {scenes_text}"
            if int(fact.get("parallel_reader_reveal") or 0) == 1:
                line = f"{line} — cho người đọc biết trước"
            if people_parts:
                line = f"{line} — {'; '.join(people_parts)}"
            lines_i.append(line)
            path_i_meta_by_id[fid] = {
                "id": fid,
                "label": str(fact["label"]),
                "content": str(fact["content"]),
                "scene_indices": matched_scene_indices,
            }

    # Đường l: Dấu vết hành xử gần nhất của người có mặt (không tính vào trần tổng)
    lines_l: list[str] = []
    if ordered_present_cids:
        recent_traces_by_cid = list_recent_character_scene_traces(
            connection,
            book_id,
            ordered_present_cids,
            before_chapter_number=current_chapter_number,
        )
        for cid in ordered_present_cids:
            char_name = active_char_name_by_id[cid]
            for tr in recent_traces_by_cid.get(cid, ()):
                tr_text = _to_nfc(str(tr.get("content") or "")).strip()
                if tr_text:
                    lines_l.append(
                        f"- C-{cid} ({char_name}), Ch.{int(tr['chapter_number'])} "
                        f"(cách đây {int(tr['chapters_ago'])} chương): {tr_text}"
                    )

    # Ghi nhận số lượng trước khi lọc/bỏ ở brief
    g_before_kept_count = sum(len(ql) for _, ql in path_g_groups)
    paths_before: dict[str, int] = {
        "a": len(lines_a),
        "b": len(lines_b),
        "c": c_before_count,
        "d": len(lines_d),
        "e": len(lines_e),
        "f": len(lines_f),
        "g": recall_raw_hits_count if for_brief else g_before_kept_count,
        "h": len(lines_h),
        "i": len(lines_i),
        "k": len(k_items),
        "l": len(lines_l),
    }

    # Ở chế độ brief: kiểm chẵn lẻ đường a; thiếu trong Tình trạng hiện tại thì giữ dòng đường a và ghi nhật ký thay vì nổ lỗi
    effective_path_a = list(path_a_groups)
    effective_lines_b = list(lines_b)
    kept_path_a_line_count = 0
    kept_path_a_reasons: list[str] = []
    if for_brief:
        kept_a_groups: list[tuple[str, list[str]]] = []
        if present_card_sg_uids_by_cid is not None:
            for cid_a, cname_a, clines_a in path_a_by_cid:
                present_card_sg = present_card_sg_uids_by_cid.get(int(cid_a), set())
                missing_lines_a: list[str] = []
                missing_uids_a: list[str] = []
                for ln_a in clines_a:
                    m_a = _LINE_ID_PREFIX_RE.match(ln_a)
                    if m_a is not None:
                        uid_a = f"{m_a.group(1)}-{m_a.group(2)}"
                        if uid_a not in present_card_sg:
                            missing_lines_a.append(ln_a)
                            missing_uids_a.append(uid_a)
                if missing_lines_a:
                    kept_a_groups.append((cname_a, missing_lines_a))
                    kept_path_a_line_count += len(missing_lines_a)
                    kept_path_a_reasons.append(
                        f"giữ đường a của {cname_a} (C-{cid_a}) do thiếu trong Tình trạng hiện tại của hồ sơ: {', '.join(missing_uids_a)}"
                    )
        effective_path_a = kept_a_groups
        effective_lines_b = []

    def _render_for_budget() -> str:
        cur_k = _build_lines_k()
        if not for_brief:
            return _render_candidate_text(
                anchor_day,
                effective_path_a,
                effective_lines_b,
                lines_c,
                lines_d,
                lines_e,
                lines_f,
                path_g_groups,
                cur_k,
                profile=profile,
                lines_i=lines_i,
                lines_h=lines_h,
                lines_l=lines_l,
            )

        # Ở chế độ brief, đường g hiển thị thêm "— không tìm thấy" cho câu hỏi không còn mục nào
        rendered_g_groups: list[tuple[str, list[str]]] = [
            (q_text, q_lines if q_lines else [])
            for q_text, q_lines in path_g_groups
        ]
        # Dùng _render_candidate_text rồi chuẩn hóa riêng dòng Câu hỏi rỗng và mục Bảng ai biết gì
        sections_brief: list[str] = []
        if effective_path_a:
            sec_a = ["### Người có mặt: tình trạng và mục tiêu"]
            for char_name_a, char_lines_a in effective_path_a:
                sec_a.append(f"{char_name_a}:")
                sec_a.extend(char_lines_a)
            sections_brief.extend(sec_a)
        if lines_c:
            sections_brief.append("### Vừa xảy ra")
            sections_brief.extend(lines_c)
        if lines_d:
            sections_brief.append("### Chuyện cũ có chung người có mặt")
            sections_brief.extend(lines_d)
        if lines_e:
            sections_brief.append("### Gắn với mục tiêu đang theo")
            sections_brief.extend(lines_e)
        if lines_f:
            sections_brief.append("### Từng xảy ra ở nơi này")
            sections_brief.extend(lines_f)
        if rendered_g_groups:
            sec_g = ["### Tìm theo điều dàn ý muốn nhớ"]
            for query_text, q_lines in rendered_g_groups:
                if q_lines:
                    sec_g.append(f"Câu hỏi: {query_text}")
                    sec_g.extend(q_lines)
                else:
                    sec_g.append(f"Câu hỏi: {query_text} — không tìm thấy")
            sections_brief.extend(sec_g)
        if cur_k:
            sections_brief.append("### Việc gần đây có người vắng mặt")
            sections_brief.extend(cur_k)
        if lines_h:
            sections_brief.append("### Hậu quả phải thấy")
            sections_brief.extend(lines_h)
        if lines_i:
            sections_brief.append("### Bảng ai biết gì")
            sections_brief.extend(lines_i)
        if lines_l:
            sections_brief.append("### Dấu vết hành xử")
            sections_brief.extend(lines_l)
        if not sections_brief:
            return ""
        hdr = ["## Ứng viên ký ức"]
        if anchor_day is not None:
            anchor_txt = (
                format_story_day(anchor_day, profile)
                if isinstance(profile, dict) and profile.get("calendar_kind") == "solar"
                else f"ngày {anchor_day}"
            )
            hdr.append(f"Mốc tính ngày: {anchor_txt} (cảnh đầu chương này)")
        return "\n".join([*hdr, *sections_brief])

    # Cắt trần tổng total_chars theo drop_order từ bảng khai ROLE_PACKET_SPECS['brief']['trim_policy']
    total_chars = caps["total_chars"]
    effective_drop_order = list(
        drop_order
        if drop_order is not None
        else ROLE_PACKET_SPECS["brief"]["trim_policy"]["candidate_drop_order"]
    )
    dropped_budget_items: list[dict[str, Any]] = []
    dropped_paths_in_order: list[str] = []
    lines_k = _build_lines_k()
    text = _render_for_budget()
    while len(text) > total_chars:
        popped = False
        for d_path in effective_drop_order:
            if d_path == "f" and lines_f:
                rm = lines_f.pop()
                dropped_budget_items.append({"path": "f", "line": rm})
                if "f" not in dropped_paths_in_order:
                    dropped_paths_in_order.append("f")
                popped = True
                break
            if d_path == "g" and any(ql for _, ql in path_g_groups):
                for idx_g in range(len(path_g_groups) - 1, -1, -1):
                    q_txt_g, ql_g = path_g_groups[idx_g]
                    if ql_g:
                        rm = ql_g.pop()
                        dropped_budget_items.append({"path": "g", "line": rm})
                        if not ql_g and not for_brief:
                            path_g_groups.pop(idx_g)
                        if "g" not in dropped_paths_in_order:
                            dropped_paths_in_order.append("g")
                        popped = True
                        break
                if popped:
                    break
            if d_path == "d" and lines_d:
                rm = lines_d.pop()
                dropped_budget_items.append({"path": "d", "line": rm})
                if "d" not in dropped_paths_in_order:
                    dropped_paths_in_order.append("d")
                popped = True
                break
        if not popped:
            break
        lines_k = _build_lines_k()
        text = _render_for_budget()

    over_budget = len(text) > total_chars
    lines_g = [line for _, q_lines in path_g_groups for line in q_lines]
    lines_by_path: dict[str, list[str]] = {
        "a": lines_a,
        "b": lines_b,
        "c": lines_c,
        "d": lines_d,
        "e": lines_e,
        "f": lines_f,
        "g": lines_g,
        "h": lines_h,
        "i": lines_i,
        "k": lines_k,
        "l": lines_l,
    }
    used_ids = _extract_used_ids(lines_by_path)
    if for_brief:
        # Bảo đảm valid_uids chứa trọn vẹn mọi E-/S-/G- hợp lệ của đường c, g và k
        used_set = set(used_ids)
        for ev in path_c_events:
            used_set.add(f"E-{int(ev['id'])}")
        for _, q_lines in path_g_groups:
            for ln in q_lines:
                m_g = _LINE_ID_PREFIX_RE.match(ln)
                if m_g is not None:
                    used_set.add(f"{m_g.group(1)}-{m_g.group(2)}")
        for k_it in k_items:
            used_set.add(f"E-{int(k_it['ev_id'])}")
        used_ids = sorted(
            used_set,
            key=lambda u: (u.split("-", 1)[0], int(u.split("-", 1)[1])),
        )

    absent_by_eid: dict[int, list[int]] = {
        int(item["ev_id"]): list(item["absent_character_ids"]) for item in k_items
    }
    items_by_id: dict[str, dict[str, Any]] = {}
    for uid in used_ids:
        kind_prefix, raw_num = uid.split("-", 1)
        item_id = int(raw_num)
        if kind_prefix == "E":
            ev = recall_pool_by_id[item_id]
            qualifying_scenes = [
                p_sc
                for p_sc in parsed_scenes
                if _event_passes_scene_day(ev, p_sc["scene_day"])
            ]
            ev_score = float(
                max(
                    (_score_event_in_scene(ev, p_sc) for p_sc in qualifying_scenes),
                    default=ev_base_score[item_id],
                )
            )
            ev_char_ids = [
                int(cid) for cid in (ev.get("character_ids") or []) if _is_int(cid)
            ]
            ev_hidden_ids = [
                int(cid) for cid in (ev.get("hidden_witness_ids") or []) if _is_int(cid)
            ]
            ev_story_day = ev.get("story_day")
            ev_chap_id = ev.get("chapter_id")
            ev_chap_num = (
                int(active_chapter_by_id[int(ev_chap_id)]["number"])
                if ev_chap_id is not None and int(ev_chap_id) in active_chapter_by_id
                else None
            )
            items_by_id[uid] = {
                "id": item_id,
                "score": ev_score,
                "character_ids": ev_char_ids,
                "hidden_witness_ids": ev_hidden_ids,
                "story_day": int(ev_story_day) if ev_story_day is not None else None,
                "chapter_number": ev_chap_num,
                "content": str(ev["content"]),
                "absent_character_ids": absent_by_eid.get(item_id, []),
            }
        elif kind_prefix == "S":
            sr = state_rows_by_id[item_id]
            items_by_id[uid] = {
                "id": item_id,
                "character_id": int(sr["subject_character_id"]),
                "attr_key": str(sr["attr_key"]),
                "value": str(sr["value"]),
            }
        elif kind_prefix == "G":
            goal = open_goals_by_id[item_id]
            items_by_id[uid] = {
                "id": item_id,
                "character_id": int(goal["character_id"]),
                "content": str(goal["content"]),
            }
        elif kind_prefix == "F":
            meta = path_i_meta_by_id[item_id]
            items_by_id[uid] = {
                "id": item_id,
                "label": meta["label"],
                "content": meta["content"],
                "scene_indices": list(meta["scene_indices"]),
            }
        elif kind_prefix == "D":
            debt = consequence_debts_by_id[item_id]
            items_by_id[uid] = {
                "id": item_id,
                "holder_character_id": int(debt["holder_character_id"]),
                "label": _to_nfc(_display_foreshadow_label(debt)).strip(),
                "content": _to_nfc(str(debt.get("content") or "")).strip(),
            }

    base_result = {
        "text": text,
        "lines_by_path": lines_by_path,
        "used_ids": used_ids,
        "over_budget": over_budget,
        "items_by_id": items_by_id,
    }
    if not for_brief:
        return base_result

    paths_after: dict[str, int] = {
        "a": kept_path_a_line_count,
        "b": 0,
        "c": len(lines_c),
        "d": len(lines_d),
        "e": len(lines_e),
        "f": len(lines_f),
        "g": len(lines_g),
        "h": len(lines_h),
        "i": len(lines_i),
        "k": len(k_items),
        "l": len(lines_l),
    }
    reason_parts: list[str] = []
    if dropped_budget_items:
        order_str = ", ".join(effective_drop_order)
        trimmed_str = ", ".join(dropped_paths_in_order)
        trim_status = "trimmed"
        reason_parts.append(
            f"vượt trần ứng viên, bỏ theo thứ tự {order_str}: đã bỏ mục ở đường {trimmed_str}"
        )
    else:
        trim_status = "sent"
    if kept_path_a_reasons:
        reason_parts.extend(kept_path_a_reasons)
    trim_reason = "; ".join(reason_parts) if reason_parts else None

    return {
        "text": text,
        "status": trim_status,
        "reason": trim_reason,
        "dropped_items": dropped_budget_items,
        "candidates": base_result,
        "debt_fact_links": debt_fact_links,
        "kept_uids": sorted(path_g_kept_uids),
        "stats": {
            "paths_before": paths_before,
            "paths_after": paths_after,
            "recall_low_match_dropped": recall_low_match_dropped,
            "recall_duplicate_dropped": recall_duplicate_dropped,
            "recall_query_details": recall_query_details,
            "path_a_kept_reasons": kept_path_a_reasons,
        },
    }


def gather_candidates(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
    preset: dict[str, Any],
) -> dict[str, Any]:
    """Gom ứng viên ký ức theo đường a–g, k cho chương sắp viết; không gọi AI."""
    return _gather_candidates_core(
        connection,
        chapter_id,
        outline,
        preset,
        for_brief=False,
    )


def render_brief_candidates(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
    preset: dict[str, Any],
    *,
    prev_active_chapter_number: int | None = None,
    drop_order: list[str] | None = None,
    present_card_sg_uids_by_cid: dict[int, set[str]] | None = None,
) -> dict[str, Any]:
    """In khối ứng viên ký ức cho brief theo 7 điểm bớt trùng và thứ tự cắt từ bảng khai."""
    return _gather_candidates_core(
        connection,
        chapter_id,
        outline,
        preset,
        for_brief=True,
        prev_active_chapter_number=prev_active_chapter_number,
        drop_order=drop_order,
        present_card_sg_uids_by_cid=present_card_sg_uids_by_cid,
    )
