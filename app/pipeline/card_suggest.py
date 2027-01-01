"""Vai thiết kế nhân vật (card_suggest bản 3): đầu vào, kiểm khuôn, mã kiểm, lưu và nhận theo lô."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
import json
import logging
import re
import sqlite3
import threading
from typing import Any
import unicodedata

import httpx

from app.api import _tag_error
from app.context_pack import (
    ContextBlock,
    ROLE_PACKET_SPECS,
    RolePacket,
    assemble_role_packet,
    build_world_blocks_for_role,
)
from app.context_pack.builder import (
    _CHARACTER_GENDER_LABELS,
    _register_role_builder_groups,
    build_setting_clauses,
)
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.pipeline.writing_step import _update_gate_results, call_role_json
from app.preset import get_effective_preset
from app.storage import get_book, list_chapters
from app.world import (
    VALID_GENDERS,
    get_current_story_day,
    get_setting_profile,
    list_characters,
    list_lore_entries,
    list_plot_units,
    load_character_card_schema,
    search_memory,
    strip_entity_ids,
)

logger = logging.getLogger(__name__)

_SUGGEST_TIERS: frozenset[str] = frozenset({"main", "support"})
_ALL_TIERS: frozenset[str] = frozenset({"main", "support", "extra"})
_META_NOTE_KEYS: frozenset[str] = frozenset({"name", "gender", "age", "tier"})
_OTHER_CHARACTER_SUMMARY_KEYS: tuple[str, ...] = (
    "appearance",
    "knowledge_voice",
    "inner_nature",
)

_ROUTED_KINDS: frozenset[str] = frozenset({"state", "goal", "fact", "bond", "foreshadow"})
_FILTERED_ACTIONS: frozenset[str] = frozenset(
    {"đổi thành nét tính nết", "bỏ", "chuyển sang manh mối"}
)
_TOP_OUTPUT_KEYS: tuple[str, ...] = (
    "routed",
    "filtered",
    "similar_to",
    "options",
    "thin",
)
CARD_SUGGEST_REQUIRED_TOP_KEYS: tuple[str, ...] = _TOP_OUTPUT_KEYS
CARD_SUGGEST_JSON_SCHEMA: dict[str, Any] = {
    "routed": [{"kind": None, "with": None, "text": None}],
    "filtered": [{"original": None, "action": None, "reason": None}],
    "similar_to": [{"character": None, "how": None}],
    "options": [{"summary": None, "fields": {"*": None}}],
    "thin": {"*": None},
}

_FACT_AUTO_LABEL_MAX_CHARS = 80
_FACT_CONTENT_MAX_CHARS = 4000
_FORESHADOW_CONTENT_MAX_CHARS = 2000
_BOND_SHARED_HISTORY_MAX_CHARS = 5000

_CHAR_ID_REF_RE = re.compile(r"^(?:C-)?([1-9][0-9]*)$", re.IGNORECASE)


class _CardSuggestAIError(ValueError):
    """Lỗi khi AI trả kết quả thiết kế nhân vật sai khuôn hai lần (API trả 502)."""


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _clean_str(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return _to_nfc(value).strip()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _format_int_vi(value: int) -> str:
    return f"{int(value):,}".replace(",", ".")


def _extract_hint_parts(hint: str) -> tuple[str, str]:
    """Tách phần 'Ghi gì' và 'Không ghi' trong chú thích của một mảng hồ sơ."""
    text = _to_nfc(hint).strip()
    what = ""
    not_what = ""

    what_idx = text.find("Ghi gì:")
    not_idx = text.find("Không ghi:")

    if what_idx != -1:
        what_start = what_idx + len("Ghi gì:")
        what_end = not_idx if (not_idx != -1 and not_idx > what_start) else len(text)
        what = text[what_start:what_end].strip()
    elif not_idx != -1:
        what = text[:not_idx].strip()
    else:
        what = text

    if not_idx != -1:
        not_start = not_idx + len("Không ghi:")
        not_what = text[not_start:].strip()

    for end_marker in (" · AI dùng để:", " · Ví dụ:"):
        if end_marker in what:
            what = what.split(end_marker, 1)[0].strip()
        if end_marker in not_what:
            not_what = not_what.split(end_marker, 1)[0].strip()

    return what, not_what


def _resolve_field_cap(field_meta: dict[str, Any], tier: str, gender: str | None) -> int:
    if gender == "female" and isinstance(field_meta.get("max_chars_female"), dict):
        female_caps = field_meta["max_chars_female"]
        if tier in female_caps:
            return int(female_caps[tier])
    caps = field_meta.get("max_chars") or {}
    return int(caps.get(tier, 0))


def _parse_character_id_ref(
    raw_ref: Any,
    *,
    characters: list[dict[str, Any]] | None = None,
) -> int | None:
    from app.pipeline.json_normalize import resolve_entity_int_id

    cid, _ = resolve_entity_int_id(
        raw_ref,
        "C",
        allow_bare_int=True,
        characters=characters,
    )
    return cid


def _load_and_validate_input(
    connection: sqlite3.Connection,
    character_id: int,
    current_fields: Any,
    author_text: Any = "",
) -> tuple[dict[str, Any], dict[str, Any], str, dict[str, Any]]:
    """Kiểm tra nhân vật, hạng, current_fields và author_text."""
    if isinstance(character_id, bool) or not isinstance(character_id, int):
        raise ValueError(f"Mã nhân vật không hợp lệ: '{character_id}'.")

    row = connection.execute(
        "SELECT id, book_id, name, aliases, gender, age, tier, deleted "
        "FROM character WHERE id = ?",
        (character_id,),
    ).fetchone()
    if row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )

    try:
        aliases_raw = json.loads(row["aliases"]) if row["aliases"] else []
    except json.JSONDecodeError:
        aliases_raw = []
    aliases = [
        _clean_str(item)
        for item in (aliases_raw if isinstance(aliases_raw, list) else [])
        if _clean_str(item)
    ]

    character = {
        "id": int(row["id"]),
        "book_id": int(row["book_id"]),
        "name": _clean_str(row["name"]),
        "aliases": aliases,
        "gender": _clean_str(row["gender"]) or None,
        "age": int(row["age"]) if row["age"] is not None else None,
        "tier": str(row["tier"]),
        "deleted": int(row["deleted"]),
    }

    book = get_book(connection, character["book_id"])
    if character["deleted"] != 0 or book is None or book["deleted"] != 0:
        raise _tag_error(
            ValueError("Nhân vật đang ở thùng rác, không dùng được Thiết kế nhân vật."),
            "er_trashed",
            {"thing": "nhân vật này"},
        )

    if current_fields is None:
        current_fields = {}
    if not isinstance(current_fields, dict):
        raise ValueError("Dữ liệu ô hiện có đầu vào (current_fields) phải là đối tượng JSON.")

    if author_text is None:
        clean_author_text = ""
    elif not isinstance(author_text, str):
        raise ValueError("Chữ tác giả viết thêm (author_text) phải là chuỗi.")
    else:
        clean_author_text = _to_nfc(author_text).strip()

    effective_tier = character["tier"]
    if "tier" in current_fields and current_fields["tier"] is not None:
        raw_tier = current_fields["tier"]
        if not isinstance(raw_tier, str) or _to_nfc(raw_tier).strip() not in _ALL_TIERS:
            raise ValueError(f"Hạng nhân vật không hợp lệ: '{raw_tier}'.")
        effective_tier = _to_nfc(raw_tier).strip()

    if effective_tier not in _SUGGEST_TIERS:
        raise _tag_error(
            ValueError("Chỉ thiết kế hồ sơ cho nhân vật Chính hoặc Phụ."),
            "cs_tier_only",
            {"name": str(character.get("name") or "")},
        )

    schema = load_character_card_schema()
    valid_keys = {
        str(field["key"])
        for field in schema["fields"]
        if effective_tier in field["tiers"]
    }

    clean_fields: dict[str, Any] = {}
    if effective_tier != character["tier"] or "tier" in current_fields:
        clean_fields["tier"] = effective_tier

    for key, val in current_fields.items():
        if not isinstance(key, str) or (key not in valid_keys and key not in _META_NOTE_KEYS):
            raise ValueError(f"Khóa hồ sơ không hợp lệ trong current_fields: '{key}'.")
        if key == "tier":
            continue
        if key == "name":
            if not isinstance(val, str):
                raise ValueError("Giá trị của ô 'name' trong current_fields phải là chuỗi.")
            trimmed = _to_nfc(val).strip()
            if trimmed:
                clean_fields["name"] = trimmed
        elif key == "gender":
            if val is None:
                clean_fields["gender"] = None
                continue
            if not isinstance(val, str):
                raise ValueError(f"Giới tính không hợp lệ: '{val}'.")
            trimmed = _to_nfc(val).strip()
            if trimmed:
                if trimmed not in VALID_GENDERS:
                    raise ValueError(f"Giới tính không hợp lệ: '{val}'.")
                clean_fields["gender"] = trimmed
            else:
                clean_fields["gender"] = None
        elif key == "age":
            if val is None or (isinstance(val, str) and val.strip() == ""):
                continue
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                raise ValueError(f"Tuổi không hợp lệ: '{val}'.")
            clean_fields["age"] = val
        else:
            if val is None:
                continue
            if not isinstance(val, str):
                raise ValueError(f"Giá trị của ô '{key}' trong current_fields phải là chuỗi.")
            trimmed = _to_nfc(val).strip()
            if trimmed:
                clean_fields[key] = trimmed

    return character, clean_fields, clean_author_text, schema


def _build_lore_entries_block(connection: sqlite3.Connection, book_id: int) -> str:
    entries = list_lore_entries(connection, book_id, include_deleted=False)
    if not entries:
        return ""

    by_id: dict[int, dict[str, Any]] = {int(e["id"]): e for e in entries}

    def _depth(entry: dict[str, Any]) -> int:
        depth = 0
        cur_parent = entry.get("parent_id")
        seen: set[int] = set()
        while cur_parent is not None:
            pid = int(cur_parent)
            if pid in seen or pid not in by_id:
                break
            seen.add(pid)
            depth += 1
            cur_parent = by_id[pid].get("parent_id")
        return depth

    lines: list[str] = ["## Sổ thiết lập"]
    for entry in entries:
        title = _clean_str(entry.get("title"))
        content = _clean_str(entry.get("content"))
        indent = "  " * _depth(entry)
        if content:
            lines.append(f"{indent}- {title}: {content}")
        else:
            lines.append(f"{indent}- {title}")
    return "\n".join(lines)


def _build_card_parts_block(
    schema: dict[str, Any],
    effective_tier: str,
    effective_gender: str | None,
) -> str:
    lines: list[str] = ["## Các phần của hồ sơ"]
    for fld in schema["fields"]:
        if effective_tier not in fld["tiers"]:
            continue
        cap = _resolve_field_cap(fld, effective_tier, effective_gender)
        what, not_what = _extract_hint_parts(fld["hint"])
        lines.append(f"- {fld['key']} — {fld['label']} (tối đa {cap} ký tự):")
        if what:
            lines.append(f"  + Ghi gì: {what}")
        if not_what:
            lines.append(f"  + Không ghi: {not_what}")
    return "\n".join(lines)


def _build_existing_cast_block(
    connection: sqlite3.Connection,
    book_id: int,
    exclude_character_id: int,
    schema: dict[str, Any],
) -> str:
    all_chars = list_characters(connection, book_id, include_deleted=False)
    others = [
        ch
        for ch in all_chars
        if int(ch["id"]) != exclude_character_id and ch.get("tier") in _SUGGEST_TIERS
    ]
    if not others:
        return ""

    field_by_key = {str(f["key"]): f for f in schema["fields"]}
    tiers_cfg = schema["tiers"]
    lines: list[str] = ["## Dàn nhân vật đã có"]

    for ch in others:
        tier_key = str(ch["tier"])
        tier_label = str((tiers_cfg.get(tier_key) or {}).get("label") or tier_key)
        lines.append(f"- C-{ch['id']} — {ch['name']} (hạng: {tier_label})")
        core = ch.get("core_json")
        core_dict = core if isinstance(core, dict) else {}
        for f_key in _OTHER_CHARACTER_SUMMARY_KEYS:
            f_meta = field_by_key.get(f_key)
            if f_meta is None:
                continue
            val = _clean_str(core_dict.get(f_key))
            if val:
                lines.append(f"  + {f_meta['label']}: {val}")

    return "\n".join(lines)


def _build_story_progress_block(connection: sqlite3.Connection, book_id: int) -> str:
    chapters = list_chapters(connection, book_id)
    if not chapters:
        return ""

    book = get_book(connection, book_id)
    book_so_far = _clean_str(book.get("summary_so_far")) if book is not None else ""
    units = list_plot_units(connection, book_id)

    arcs = [u for u in units if u.get("level") == "arc"]
    arc_num_by_id: dict[int, int] = {}
    arc_by_id: dict[int, dict[str, Any]] = {}
    for idx, u in enumerate(arcs, start=1):
        uid = int(u["id"])
        arc_num_by_id[uid] = idx
        arc_by_id[uid] = u

    acts = [u for u in units if u.get("level") == "act"]
    act_order_by_parent: dict[int | None, int] = {}
    act_num_by_id: dict[int, int] = {}
    act_parent_by_id: dict[int, int | None] = {}
    for u in acts:
        uid = int(u["id"])
        parent_id = int(u["parent_id"]) if u.get("parent_id") is not None else None
        order = act_order_by_parent.get(parent_id, 0) + 1
        act_order_by_parent[parent_id] = order
        act_num_by_id[uid] = order
        act_parent_by_id[uid] = parent_id

    covered_arc_ids: set[int] = set()
    covered_act_ids: set[int] = set()
    summary_lines: list[str] = []

    if book_so_far:
        summary_lines.append(f"- Toàn truyện tới nay: {book_so_far}")
        for u in arcs:
            if u.get("status") == "closed" and _clean_str(u.get("summary")):
                covered_arc_ids.add(int(u["id"]))
    else:
        for u in arcs:
            if u.get("status") != "closed":
                continue
            arc_sum = _clean_str(u.get("summary"))
            if not arc_sum:
                continue
            uid = int(u["id"])
            covered_arc_ids.add(uid)
            title = _clean_str(u.get("title")) or f"Arc {arc_num_by_id[uid]}"
            summary_lines.append(f"- Arc {arc_num_by_id[uid]} ({title}): {arc_sum}")

    for u in acts:
        if u.get("status") != "closed":
            continue
        parent_id = act_parent_by_id.get(int(u["id"]))
        if parent_id is not None and parent_id in covered_arc_ids:
            continue
        act_sum = _clean_str(u.get("summary"))
        if not act_sum:
            continue
        uid = int(u["id"])
        covered_act_ids.add(uid)
        title = _clean_str(u.get("title")) or f"Hồi {act_num_by_id[uid]}"
        if parent_id is not None and parent_id in arc_num_by_id:
            summary_lines.append(
                f"- Hồi {act_num_by_id[uid]} (Arc {arc_num_by_id[parent_id]}, {title}): {act_sum}"
            )
        else:
            summary_lines.append(f"- Hồi {act_num_by_id[uid]} ({title}): {act_sum}")

    chap_unit_map: dict[int, int | None] = {
        int(r[0]): (int(r[1]) if r[1] is not None else None)
        for r in connection.execute(
            "SELECT id, plot_unit_id FROM chapter WHERE book_id = ? AND deleted = 0",
            (book_id,),
        ).fetchall()
    }
    for ch in chapters:
        ch_id = int(ch["id"])
        ch_act_id = chap_unit_map.get(ch_id)
        if ch_act_id is not None:
            if ch_act_id in covered_act_ids:
                continue
            ch_arc_id = act_parent_by_id.get(ch_act_id)
            if ch_arc_id is not None and ch_arc_id in covered_arc_ids:
                continue
        text = _clean_str(ch.get("one_line")) or _clean_str(ch.get("summary"))
        if text:
            summary_lines.append(f"- Chương {int(ch['number'])}: {text}")

    active_arcs = [u for u in arcs if u.get("status") == "active"]
    cur_arc = active_arcs[-1] if active_arcs else None
    if cur_arc is None:
        for u in reversed(arcs):
            if _clean_str(u.get("summary_so_far")):
                cur_arc = u
                break
    if cur_arc is not None:
        arc_so_far = _clean_str(cur_arc.get("summary_so_far"))
        if arc_so_far:
            summary_lines.append(f"- Arc đang viết tới nay: {arc_so_far}")

    if not summary_lines:
        return ""

    return "## Mạch truyện tới nay\n" + "\n".join(summary_lines)


def _build_memory_excerpts_block(
    connection: sqlite3.Connection,
    book_id: int,
    character: dict[str, Any],
    display_name: str,
) -> str:
    queries: list[str] = []
    seen_q: set[str] = set()
    for raw_q in [display_name, character.get("name"), *(character.get("aliases") or [])]:
        norm_q = _clean_str(raw_q)
        if norm_q and norm_q.casefold() not in seen_q:
            seen_q.add(norm_q.casefold())
            queries.append(norm_q)

    if not queries:
        return ""

    valid_event_rows = connection.execute(
        "SELECT se.id "
        "FROM story_event se "
        "LEFT JOIN chapter c ON c.id = se.chapter_id "
        "WHERE se.book_id = ? AND se.deleted = 0 "
        "AND ("
        "se.chapter_version_id IS NULL "
        "OR (se.chapter_id IS NOT NULL AND c.deleted = 0 AND se.chapter_version_id = c.summarized_chapter_version_id)"
        ")",
        (book_id,),
    ).fetchall()
    valid_event_ids = {int(r[0]) for r in valid_event_rows}
    if not valid_event_ids:
        return ""

    char_rows = connection.execute(
        "SELECT id, name FROM character WHERE book_id = ?",
        (book_id,),
    ).fetchall()
    names_by_id = {int(r[0]): _clean_str(r[1]) for r in char_rows}

    cs_policy = ROLE_PACKET_SPECS["card_suggest"]["trim_policy"]
    excerpt_limit = int(cs_policy["excerpt_limit"])
    excerpt_max_chars = int(cs_policy["excerpt_max_chars"])

    excerpts: list[str] = []
    seen_event_ids: set[int] = set()
    total_chars = 0

    for query_text in queries:
        if len(excerpts) >= excerpt_limit:
            break
        hits = search_memory(connection, book_id, query_text, limit=excerpt_limit)
        for hit in hits:
            if hit.get("target_table") != "story_event":
                continue
            ev_id = int(hit["target_id"])
            if ev_id in seen_event_ids or ev_id not in valid_event_ids:
                continue
            seen_event_ids.add(ev_id)
            stripped = _clean_str(
                strip_entity_ids(
                    str(hit.get("content") or ""),
                    names_by_id,
                    strip_debt_fact_ids=True,
                )
            )
            if not stripped:
                continue
            line = f"- {stripped}"
            added_len = len(line) + (1 if excerpts else 0)
            if total_chars + added_len > excerpt_max_chars:
                if not excerpts:
                    max_text = max(20, excerpt_max_chars - 3)
                    excerpts.append(line[:max_text].rstrip() + "…")
                    total_chars = len(excerpts[0])
                break
            excerpts.append(line)
            total_chars += added_len
            if len(excerpts) >= excerpt_limit:
                break

    if not excerpts:
        return ""

    return f"## Các đoạn đã viết có nhắc tới {display_name}\n" + "\n".join(excerpts)


_CARD_SUGGEST_BUILDER_GROUPS: frozenset[str] = frozenset(
    {
        "role_prompt",
        *ROLE_PACKET_SPECS["card_suggest"]["world_groups"],
        "story_progress",
        "card_parts_guide",
        "existing_cast",
        "character_memory_excerpts",
        "author_character_notes",
        "setup_blocks",
    }
)
_register_role_builder_groups("card_suggest", _CARD_SUGGEST_BUILDER_GROUPS)


def _build_card_suggest_packets(
    connection: sqlite3.Connection,
    character_id: int,
    current_fields: Any = None,
    author_text: Any = "",
    preset: dict[str, Any] | None = None,
    setup_blocks: list[str] | None = None,
) -> tuple[
    RolePacket,
    RolePacket,
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, int],
]:
    character, clean_fields, clean_author_text, schema = _load_and_validate_input(
        connection, character_id, current_fields, author_text=author_text
    )
    book_id = int(character["book_id"])
    effective_tier = str(clean_fields.get("tier") or character["tier"])
    effective_gender = (
        clean_fields["gender"] if "gender" in clean_fields else character["gender"]
    )
    effective_preset = preset if preset is not None else get_effective_preset(connection, book_id)

    # 1. Lời dặn bản 3 -> system
    instruction_block, card_suggest_ver = load_prompt_file("card_suggest.md")
    role_prompt_text = build_role_prompt("card_suggest", [instruction_block], effective_preset)

    # 2 & 3. Các khối thế giới theo bảng khai (Câu dặn bối cảnh, Sổ thiết lập)
    profile = get_setting_profile(connection, book_id)
    _, clauses_ver = load_prompt_file("setting_clauses.toml")
    world_blocks = build_world_blocks_for_role(
        connection,
        "card_suggest",
        book_id,
        profile=profile,
        lore_filter="tree_indented",
    )

    # 4. Các phần của hồ sơ
    card_parts_block = _build_card_parts_block(schema, effective_tier, effective_gender)

    # 5. Dàn nhân vật đã có
    cast_block = _build_existing_cast_block(
        connection,
        book_id=book_id,
        exclude_character_id=int(character["id"]),
        schema=schema,
    )

    # 6. Mạch truyện tới nay (book)
    progress_block = _build_story_progress_block(connection, book_id)

    # 7. Các đoạn đã viết có nhắc tới <tên>
    display_name = clean_fields.get("name") or character["name"]
    memory_block = _build_memory_excerpts_block(
        connection,
        book_id=book_id,
        character=character,
        display_name=display_name,
    )

    # 8. Tác giả viết về <tên>
    meta_lines: list[str] = []
    if isinstance(clean_fields.get("name"), str) and clean_fields["name"]:
        meta_lines.append(f"- Tên: {clean_fields['name']}")
    if clean_fields.get("gender"):
        meta_lines.append(
            f"- Giới tính: {_CHARACTER_GENDER_LABELS[clean_fields['gender']]}"
        )
    if "age" in clean_fields and clean_fields["age"] is not None:
        meta_lines.append(f"- Tuổi: {clean_fields['age']}")
    tier_label = str((schema["tiers"].get(effective_tier) or {}).get("label") or effective_tier)
    if "tier" in clean_fields:
        meta_lines.append(f"- Hạng: {tier_label}")

    field_lines: list[str] = []
    needed_fields = [f for f in schema["fields"] if effective_tier in f["tiers"]]
    for fld in needed_fields:
        f_key = str(fld["key"])
        if f_key in clean_fields:
            field_lines.append(f"- {fld['label']}: {clean_fields[f_key]}")

    real_parts = [*meta_lines, *field_lines]
    logged_parts = [*meta_lines, *field_lines]
    if clean_author_text:
        real_parts.append(clean_author_text)
        placeholder = schema["card_suggest"]["log_redacted_placeholder"].format(
            chars=_format_int_vi(len(clean_author_text))
        )
        logged_parts.append(placeholder)
    elif not field_lines:
        real_parts.append("(chưa ghi gì)")
        logged_parts.append("(chưa ghi gì)")

    header = f"## Tác giả viết về {display_name}"
    real_authored_block = f"{header}\n" + "\n".join(real_parts)
    logged_authored_block = f"{header}\n" + "\n".join(logged_parts)

    spec_meta = {item["group"]: item for item in ROLE_PACKET_SPECS["card_suggest"]["groups"]}

    def _blk(group: str, content: str) -> ContextBlock:
        if group not in _CARD_SUGGEST_BUILDER_GROUPS:
            raise _tag_error(
                ValueError(f"Nhóm '{group}' chưa được khai trong _CARD_SUGGEST_BUILDER_GROUPS."),
                "er_app_file_broken",
            )
        m = spec_meta[group]
        return ContextBlock(
            group=group,
            stability=str(m["stability"]),
            content=content,
            droppable=bool(m["droppable"]),
            label=str(m["label"]),
        )

    shared_blocks: list[ContextBlock] = [_blk("role_prompt", role_prompt_text)]
    shared_blocks.extend(world_blocks)
    if progress_block:
        shared_blocks.append(_blk("story_progress", progress_block))
    shared_blocks.append(_blk("card_parts_guide", card_parts_block))
    if cast_block:
        shared_blocks.append(_blk("existing_cast", cast_block))
    if memory_block:
        shared_blocks.append(_blk("character_memory_excerpts", memory_block))

    last_blocks = [_blk("setup_blocks", text) for text in setup_blocks or []]

    real_packet = assemble_role_packet(
        "card_suggest",
        [*shared_blocks, _blk("author_character_notes", real_authored_block), *last_blocks],
    )
    logged_packet = assemble_role_packet(
        "card_suggest",
        [*shared_blocks, _blk("author_character_notes", logged_authored_block), *last_blocks],
    )

    prompt_version = {
        "card_suggest.md": card_suggest_ver,
        "character_card.toml": int(schema["version"]),
        "setting_clauses.toml": clauses_ver,
    }
    return real_packet, logged_packet, character, clean_fields, schema, prompt_version


def _build_card_suggest_prompts(
    connection: sqlite3.Connection,
    character_id: int,
    current_fields: Any = None,
    author_text: Any = "",
    preset: dict[str, Any] | None = None,
) -> tuple[str, str, dict[str, Any], dict[str, Any], dict[str, Any], dict[str, int]]:
    real_pkt, logged_pkt, character, clean_fields, schema, prompt_version = (
        _build_card_suggest_packets(
            connection,
            character_id,
            current_fields=current_fields,
            author_text=author_text,
            preset=preset,
        )
    )
    return real_pkt.text, logged_pkt.text, character, clean_fields, schema, prompt_version


def build_card_suggest_packet(
    connection: sqlite3.Connection,
    character_id: int,
    current_fields: dict[str, Any] | None = None,
    author_text: str = "",
    preset: dict[str, Any] | None = None,
) -> RolePacket:
    """Dựng gói đầu vào có nhãn và nhật ký cho vai thiết kế nhân vật (card_suggest)."""
    real_pkt, _, _, _, _, _ = _build_card_suggest_packets(
        connection,
        character_id,
        current_fields=current_fields,
        author_text=author_text,
        preset=preset,
    )
    return real_pkt


def build_card_suggest_prompt(
    connection: sqlite3.Connection,
    character_id: int,
    current_fields: dict[str, Any] | None = None,
    author_text: str = "",
    preset: dict[str, Any] | None = None,
) -> str:
    """Dựng đầy đủ lời gửi cho vai thiết kế nhân vật (card_suggest bản 3)."""
    return build_card_suggest_packet(
        connection,
        character_id,
        current_fields=current_fields,
        author_text=author_text,
        preset=preset,
    ).text


def check_card_suggest(
    data: Any,
    valid_field_keys: set[str],
) -> list[dict[str, str]]:
    """Kiểm tra khuôn JSON AI trả về cho vai thiết kế nhân vật bản 3 (mã lỗi C1)."""
    if not isinstance(data, dict):
        return [{"code": "C1", "message": "Kết quả thiết kế nhân vật phải là một đối tượng JSON."}]

    from app.pipeline.json_normalize import filter_allowed_keys

    data = filter_allowed_keys(data, CARD_SUGGEST_JSON_SCHEMA)
    errors: list[dict[str, str]] = []

    for req_key in _TOP_OUTPUT_KEYS:
        if req_key not in data:
            errors.append(
                {"code": "C1", "message": f"Thiếu khóa bắt buộc '{req_key}' trong kết quả JSON."}
            )
    if errors:
        return errors

    # 1. routed
    routed = data["routed"]
    if not isinstance(routed, list):
        errors.append({"code": "C1", "message": "Khóa 'routed' phải là danh sách."})
    else:
        for idx, item in enumerate(routed, start=1):
            if not isinstance(item, dict):
                errors.append({"code": "C1", "message": f"routed[{idx}] phải là đối tượng."})
                continue
            kind = item.get("kind")
            from app.pipeline.json_normalize import normalize_enum_value

            norm_kind = normalize_enum_value(kind, _ROUTED_KINDS, field_key="routed_kind")
            if norm_kind is None:
                errors.append(
                    {
                        "code": "C1",
                        "message": f"routed[{idx}].kind phải là một trong state, goal, fact, bond, foreshadow.",
                    }
                )
            else:
                item["kind"] = norm_kind
            text = item.get("text")
            if not isinstance(text, str) or not _to_nfc(text).strip():
                errors.append(
                    {"code": "C1", "message": f"routed[{idx}].text phải là chuỗi khác rỗng."}
                )
            if "with" in item and item["with"] is not None:
                raw_with = item["with"]
                if isinstance(raw_with, bool) or not isinstance(raw_with, (str, int)):
                    errors.append(
                        {"code": "C1", "message": f"routed[{idx}].with phải là chuỗi id hoặc số."}
                    )

    # 2. filtered
    filtered = data["filtered"]
    if not isinstance(filtered, list):
        errors.append({"code": "C1", "message": "Khóa 'filtered' phải là danh sách."})
    else:
        for idx, item in enumerate(filtered, start=1):
            if not isinstance(item, dict):
                errors.append({"code": "C1", "message": f"filtered[{idx}] phải là đối tượng."})
                continue
            if not isinstance(item.get("original"), str):
                errors.append(
                    {"code": "C1", "message": f"filtered[{idx}].original phải là chuỗi."}
                )
            action = item.get("action")
            from app.pipeline.json_normalize import normalize_enum_value

            norm_action = normalize_enum_value(
                action, _FILTERED_ACTIONS, field_key="filtered_action"
            )
            if norm_action is None:
                errors.append(
                    {
                        "code": "C1",
                        "message": (
                            f"filtered[{idx}].action phải là một trong "
                            "'đổi thành nét tính nết', 'bỏ', 'chuyển sang manh mối'."
                        ),
                    }
                )
            else:
                item["action"] = norm_action
            if not isinstance(item.get("reason"), str):
                errors.append(
                    {"code": "C1", "message": f"filtered[{idx}].reason phải là chuỗi."}
                )

    # 3. similar_to
    similar_to = data["similar_to"]
    if not isinstance(similar_to, list):
        errors.append({"code": "C1", "message": "Khóa 'similar_to' phải là danh sách."})
    else:
        for idx, item in enumerate(similar_to, start=1):
            if not isinstance(item, dict):
                errors.append({"code": "C1", "message": f"similar_to[{idx}] phải là đối tượng."})
                continue
            char_ref = item.get("character")
            if (
                isinstance(char_ref, bool)
                or not isinstance(char_ref, (str, int))
                or (isinstance(char_ref, str) and not _to_nfc(char_ref).strip())
            ):
                errors.append(
                    {
                        "code": "C1",
                        "message": f"similar_to[{idx}].character phải là mã hoặc tên nhân vật.",
                    }
                )
            how = item.get("how")
            if not isinstance(how, str) or not _to_nfc(how).strip():
                errors.append(
                    {"code": "C1", "message": f"similar_to[{idx}].how phải là chuỗi khác rỗng."}
                )

    # 4. options (bắt buộc đúng 3 hướng)
    options = data["options"]
    if not isinstance(options, list) or len(options) != 3:
        errors.append(
            {"code": "C1", "message": "Khóa 'options' phải là danh sách gồm đúng 3 hướng."}
        )
    else:
        for idx, opt in enumerate(options, start=1):
            if not isinstance(opt, dict):
                errors.append({"code": "C1", "message": f"options[{idx}] phải là đối tượng."})
                continue
            if not isinstance(opt.get("summary"), str):
                errors.append(
                    {"code": "C1", "message": f"options[{idx}].summary phải là chuỗi."}
                )
            fields = opt.get("fields")
            if not isinstance(fields, dict):
                errors.append(
                    {"code": "C1", "message": f"options[{idx}].fields phải là đối tượng."}
                )
                continue
            for f_key, f_val in fields.items():
                if f_key in valid_field_keys and f_val is not None and not isinstance(f_val, str):
                    errors.append(
                        {
                            "code": "C1",
                            "message": f"options[{idx}].fields.{f_key} phải là chuỗi.",
                        }
                    )

    # 5. thin
    thin = data["thin"]
    if not isinstance(thin, dict):
        errors.append({"code": "C1", "message": "Khóa 'thin' phải là đối tượng."})
    else:
        for f_key, f_val in thin.items():
            if f_key in valid_field_keys and f_val is not None and not isinstance(f_val, str):
                errors.append(
                    {"code": "C1", "message": f"thin.{f_key} phải là chuỗi."}
                )

    return errors


def _filter_fields_map(
    raw_fields: dict[str, Any],
    needed_keys: list[str],
    context_label: str,
) -> tuple[dict[str, str], list[dict[str, str]]]:
    valid_set = set(needed_keys)
    clean_map: dict[str, str] = {}
    warnings: list[dict[str, str]] = []

    for raw_key in raw_fields:
        if raw_key not in valid_set:
            msg = f"Bỏ khóa mảng lạ '{raw_key}' trong {context_label}."
            logger.warning(msg)
            warnings.append({"code": "unknown_field", "message": msg})

    for key in needed_keys:
        if key not in raw_fields:
            continue
        val = raw_fields.get(key)
        if isinstance(val, str):
            trimmed = _to_nfc(val).strip()
            if trimmed:
                clean_map[key] = trimmed

    return clean_map, warnings


def _normalize_card_suggest_output(
    raw_data: dict[str, Any],
    needed_keys: list[str],
    *,
    characters: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    from app.pipeline.json_normalize import filter_allowed_keys, normalize_enum_value

    raw_data = filter_allowed_keys(raw_data, CARD_SUGGEST_JSON_SCHEMA)
    warnings: list[dict[str, str]] = []

    routed_out: list[dict[str, Any]] = []
    for item in raw_data["routed"]:
        norm_kind = normalize_enum_value(item.get("kind"), _ROUTED_KINDS, field_key="routed_kind")
        kind = norm_kind if norm_kind is not None else _clean_str(item.get("kind"))
        text = _clean_str(item["text"])
        entry: dict[str, Any] = {"kind": kind, "text": text, "accepted": False}
        if kind == "bond":
            raw_with = item.get("with")
            parsed_id = _parse_character_id_ref(raw_with, characters=characters)
            if parsed_id is not None:
                entry["with"] = f"C-{parsed_id}"
            elif isinstance(raw_with, str) and _clean_str(raw_with):
                entry["with"] = _clean_str(raw_with)
            else:
                entry["with"] = None
        routed_out.append(entry)

    filtered_out: list[dict[str, str]] = []
    for item in raw_data["filtered"]:
        norm_action = normalize_enum_value(
            item.get("action"), _FILTERED_ACTIONS, field_key="filtered_action"
        )
        filtered_out.append(
            {
                "original": _clean_str(item.get("original")),
                "action": norm_action if norm_action is not None else _clean_str(item.get("action")),
                "reason": _clean_str(item.get("reason")),
            }
        )

    similar_out: list[dict[str, str]] = []
    for item in raw_data["similar_to"]:
        raw_char = item.get("character")
        parsed_id = _parse_character_id_ref(raw_char, characters=characters)
        char_str = f"C-{parsed_id}" if parsed_id is not None else _clean_str(str(raw_char))
        similar_out.append(
            {
                "character": char_str,
                "how": _clean_str(item.get("how")),
            }
        )

    options_out: list[dict[str, Any]] = []
    for idx, opt in enumerate(raw_data["options"], start=1):
        clean_opt_fields, opt_warnings = _filter_fields_map(
            opt["fields"],
            needed_keys=needed_keys,
            context_label=f"options[{idx}].fields",
        )
        warnings.extend(opt_warnings)
        options_out.append(
            {
                "summary": _clean_str(opt.get("summary")),
                "fields": clean_opt_fields,
            }
        )

    thin_out, thin_warnings = _filter_fields_map(
        raw_data["thin"],
        needed_keys=needed_keys,
        context_label="thin",
    )
    warnings.extend(thin_warnings)

    return (
        {
            "routed": routed_out,
            "filtered": filtered_out,
            "similar_to": similar_out,
            "options": options_out,
            "thin": thin_out,
        },
        warnings,
    )


def _count_role_words_in_fields(
    fields_map: dict[str, str],
    needed_keys: list[str],
    role_words: list[str],
    threshold: int,
) -> list[dict[str, Any]]:
    if not role_words or threshold < 1:
        return []
    combined_text = "\n".join(
        _to_nfc(fields_map[key]).strip()
        for key in needed_keys
        if isinstance(fields_map.get(key), str) and _to_nfc(fields_map[key]).strip()
    )
    if not combined_text:
        return []

    lowered = combined_text.casefold()
    sorted_words = sorted(role_words, key=lambda w: (-len(w), w))
    pattern = re.compile(
        r"(?<![^\W_])(?:" + "|".join(re.escape(w) for w in sorted_words) + r")(?![^\W_])"
    )
    counts: dict[str, int] = {}
    for match in pattern.finditer(lowered):
        matched_word = match.group(0)
        counts[matched_word] = counts.get(matched_word, 0) + 1

    return [
        {"word": w, "count": counts[w]}
        for w in role_words
        if counts.get(w, 0) >= threshold
    ]


def _check_direction_fields(
    fields_map: dict[str, str],
    needed_fields: list[dict[str, Any]],
    tier: str,
    gender: str | None,
    role_words: list[str],
    threshold: int,
) -> dict[str, Any]:
    from app.style_check.foreign_script import scan_foreign_script
    from app.world.card_quality import scan_generic_card_phrases

    card_warnings: list[dict[str, Any]] = []
    field_warnings: dict[str, list[dict[str, str]]] = {}
    needed_keys = [str(f["key"]) for f in needed_fields]
    for fld in needed_fields:
        key = str(fld["key"])
        val = fields_map.get(key)
        if not isinstance(val, str):
            continue
        chars = len(_to_nfc(val))
        cap = _resolve_field_cap(fld, tier, gender)
        if cap > 0 and chars > cap:
            card_warnings.append(
                {
                    "field": key,
                    "label": str(fld["label"]),
                    "chars": chars,
                    "cap": cap,
                }
            )
        per_field: list[dict[str, str]] = []
        per_field.extend(scan_generic_card_phrases(val))
        per_field.extend(scan_foreign_script(val))
        if per_field:
            field_warnings[key] = per_field
    repeated_roles = _count_role_words_in_fields(
        fields_map,
        needed_keys=needed_keys,
        role_words=role_words,
        threshold=threshold,
    )
    return {
        "card_warnings": card_warnings,
        "role_words": repeated_roles,
        "field_warnings": field_warnings,
    }


def _attach_runtime_checks(
    connection: sqlite3.Connection,
    book_id: int,
    character_id: int,
    payload: dict[str, Any],
    schema: dict[str, Any],
    effective_tier: str,
    effective_gender: str | None,
) -> dict[str, Any]:
    tier_for_check = effective_tier if effective_tier in _SUGGEST_TIERS else "support"
    needed_fields = [f for f in schema["fields"] if tier_for_check in f["tiers"]]
    cs_cfg = schema["card_suggest"]
    role_words = list(cs_cfg["role_words"])
    threshold = int(cs_cfg["role_word_threshold"])

    option_checks = [
        _check_direction_fields(
            opt.get("fields") or {},
            needed_fields=needed_fields,
            tier=tier_for_check,
            gender=effective_gender,
            role_words=role_words,
            threshold=threshold,
        )
        for opt in payload.get("options", [])
    ]
    thin_check = _check_direction_fields(
        payload.get("thin") or {},
        needed_fields=needed_fields,
        tier=tier_for_check,
        gender=effective_gender,
        role_words=role_words,
        threshold=threshold,
    )

    active_chars = list_characters(connection, book_id, include_deleted=False)
    active_by_id = {int(c["id"]): c for c in active_chars}
    existing_pairs_rows = connection.execute(
        "SELECT first_character_id, second_character_id "
        "FROM character_pair WHERE book_id = ?",
        (book_id,),
    ).fetchall()
    existing_pairs = {
        (int(r[0]), int(r[1]))
        for r in existing_pairs_rows
    }

    routed_checks: list[dict[str, Any]] = []
    for item in payload.get("routed", []):
        kind = item.get("kind")
        if kind != "bond":
            routed_checks.append(
                {
                    "valid_bond": False,
                    "selectable": True,
                    "other_character_id": None,
                    "other_character_name": "",
                    "has_existing_pair": False,
                }
            )
            continue

        other_id = _parse_character_id_ref(item.get("with"), characters=active_chars)
        other_char = (
            active_by_id.get(other_id)
            if other_id is not None and other_id != character_id
            else None
        )
        if other_char is None:
            routed_checks.append(
                {
                    "valid_bond": False,
                    "selectable": False,
                    "other_character_id": None,
                    "other_character_name": "",
                    "has_existing_pair": False,
                }
            )
        else:
            pair_key = (
                min(character_id, int(other_char["id"])),
                max(character_id, int(other_char["id"])),
            )
            routed_checks.append(
                {
                    "valid_bond": True,
                    "selectable": True,
                    "other_character_id": int(other_char["id"]),
                    "other_character_name": str(other_char["name"]),
                    "has_existing_pair": pair_key in existing_pairs,
                }
            )

    similar_checks: list[dict[str, Any]] = []
    for item in payload.get("similar_to", []):
        raw_char = item.get("character")
        parsed_id = _parse_character_id_ref(raw_char, characters=active_chars)
        matched = active_by_id.get(parsed_id) if parsed_id is not None else None
        if matched is not None:
            similar_checks.append(
                {
                    "character_id": int(matched["id"]),
                    "character_name": str(matched["name"]),
                }
            )
        else:
            similar_checks.append(
                {
                    "character_id": None,
                    "character_name": _clean_str(str(raw_char or "")),
                }
            )

    normalized_routed = [
        {**item, "accepted": bool(item.get("accepted"))}
        if isinstance(item, dict)
        else item
        for item in payload.get("routed", [])
    ]

    return {
        **payload,
        "routed": normalized_routed,
        "checks": {
            "options": option_checks,
            "thin": thin_check,
            "routed": routed_checks,
            "similar_to": similar_checks,
        },
    }


def _save_last_card_suggestion(
    connection: sqlite3.Connection,
    character_id: int,
    suggestion: dict[str, Any],
) -> dict[str, Any]:
    payload = {
        **suggestion,
        "created_at": _utc_now_iso(),
    }
    connection.execute(
        "UPDATE character SET last_card_suggestion_json = ? WHERE id = ?",
        (json.dumps(payload, ensure_ascii=False), character_id),
    )
    connection.commit()
    return payload


def _is_v3_card_suggestion(obj: Any) -> bool:
    if not isinstance(obj, dict):
        return False
    for key in _TOP_OUTPUT_KEYS:
        if key not in obj:
            return False
    if not isinstance(obj["routed"], list) or not isinstance(obj["filtered"], list):
        return False
    if not isinstance(obj["similar_to"], list) or not isinstance(obj["thin"], dict):
        return False
    options = obj["options"]
    if not isinstance(options, list) or len(options) != 3:
        return False
    for opt in options:
        if not isinstance(opt, dict) or not isinstance(opt.get("fields"), dict):
            return False
    return True


def _run_suggest_with_validated_input(
    connection: sqlite3.Connection,
    character: dict[str, Any],
    clean_fields: dict[str, Any],
    author_text: str,
    schema: dict[str, Any],
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    stop_event: threading.Event | None = None,
    save: Callable[[Callable[[], dict[str, Any]]], dict[str, Any]] | None = None,
    setup_blocks: list[str] | None = None,
) -> dict[str, Any]:
    book_id = int(character["book_id"])
    effective_tier = str(clean_fields.get("tier") or character["tier"])
    effective_gender = (
        clean_fields["gender"] if "gender" in clean_fields else character["gender"]
    )
    needed_fields = [f for f in schema["fields"] if effective_tier in f["tiers"]]
    needed_keys = [str(f["key"]) for f in needed_fields]
    valid_field_keys = set(needed_keys)

    effective_preset = get_effective_preset(connection, book_id)
    (
        real_packet,
        logged_packet,
        _,
        _,
        _,
        prompt_version,
    ) = _build_card_suggest_packets(
        connection,
        character_id=int(character["id"]),
        current_fields=clean_fields,
        author_text=author_text,
        preset=effective_preset,
        setup_blocks=setup_blocks,
    )

    res = call_role_json(
        connection,
        "card_suggest",
        real_packet.messages,
        effective_preset,
        check=lambda data: check_card_suggest(data, valid_field_keys),
        retry_prompt=None,
        writing_run_id=None,
        prompt_version=prompt_version,
        config=config,
        transport=transport,
        logged_prompt=logged_packet.messages,
        book_id=book_id,
        packet_log=real_packet.packet_log,
        stop_event=stop_event,
    )

    if res["result"] == "fell_back" or not isinstance(res.get("data"), dict):
        raise _tag_error(
            _CardSuggestAIError(
                "AI trả kết quả thiết kế sai khuôn hai lần, chưa ghi gì. Thử lại sau."
            ),
            "er_ai_shape_twice",
            {"task": "Thiết kế nhân vật"},
        )

    normalized, warnings = _normalize_card_suggest_output(
        res["data"],
        needed_keys=needed_keys,
        characters=list_characters(connection, book_id),
    )

    if warnings:
        step_row = connection.execute(
            "SELECT id, gate_results_json FROM writing_step "
            "WHERE writing_run_id IS NULL AND role = 'card_suggest' "
            "ORDER BY id DESC LIMIT 1",
        ).fetchone()
        if step_row is not None:
            raw_gates = json.loads(step_row["gate_results_json"] or "[]")
            gate_entry = (
                dict(raw_gates[0])
                if isinstance(raw_gates, list) and raw_gates and isinstance(raw_gates[0], dict)
                else {"gate": "card_suggest", "result": res["result"], "errors": []}
            )
            existing_warnings = gate_entry.get("warnings")
            combined_warnings = (
                list(existing_warnings) if isinstance(existing_warnings, list) else []
            )
            combined_warnings.extend(warnings)
            gate_entry["warnings"] = combined_warnings
            _update_gate_results(connection, int(step_row["id"]), [gate_entry])

    def write() -> dict[str, Any]:
        return _save_last_card_suggestion(connection, int(character["id"]), normalized)

    saved = save(write) if save else write()
    return _attach_runtime_checks(
        connection,
        book_id=book_id,
        character_id=int(character["id"]),
        payload=saved,
        schema=schema,
        effective_tier=effective_tier,
        effective_gender=effective_gender,
    )


def suggest_character_card(
    connection: sqlite3.Connection,
    character_id: int,
    current_fields: dict[str, Any] | None = None,
    author_text: str = "",
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    stop_event: threading.Event | None = None,
    save: Callable[[Callable[[], dict[str, Any]]], dict[str, Any]] | None = None,
    setup_blocks: list[str] | None = None,
) -> dict[str, Any]:
    """Gọi vai thiết kế nhân vật (card_suggest bản 3), kiểm khuôn và lưu đề xuất gần nhất.

    setup_blocks là các khối chữ riêng của nơi thiết lập sách, đặt ở cuối gói.
    save bọc quanh lúc ghi, để nơi gọi chặn được khi tác giả vừa bấm Dừng.
    """
    character, clean_fields, clean_author_text, schema = _load_and_validate_input(
        connection, character_id, current_fields, author_text=author_text
    )
    return _run_suggest_with_validated_input(
        connection,
        character=character,
        clean_fields=clean_fields,
        author_text=clean_author_text,
        schema=schema,
        config=config,
        transport=transport,
        stop_event=stop_event,
        save=save,
        setup_blocks=setup_blocks,
    )


def get_last_card_suggestion(
    connection: sqlite3.Connection,
    character_id: int,
) -> dict[str, Any] | None:
    """Đọc đề xuất thiết kế nhân vật gần nhất; khuôn cũ hoặc chưa có trả None."""
    if isinstance(character_id, bool) or not isinstance(character_id, int):
        raise ValueError(f"Mã nhân vật không hợp lệ: '{character_id}'.")

    row = connection.execute(
        "SELECT id, book_id, tier, gender, deleted, last_card_suggestion_json "
        "FROM character WHERE id = ?",
        (character_id,),
    ).fetchone()
    if row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )

    raw = row["last_card_suggestion_json"]
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not _is_v3_card_suggestion(parsed):
        return None

    schema = load_character_card_schema()
    return _attach_runtime_checks(
        connection,
        book_id=int(row["book_id"]),
        character_id=int(row["id"]),
        payload=parsed,
        schema=schema,
        effective_tier=str(row["tier"]),
        effective_gender=_clean_str(row["gender"]) or None,
    )


def _derive_fact_label(text: str) -> str:
    cleaned = _clean_str(text)
    if not cleaned:
        return ""
    first_line = cleaned.splitlines()[0].strip()
    sentence = re.split(r"(?<=[.!?;:—])\s+", first_line, maxsplit=1)[0].strip()
    candidate = sentence.rstrip(".:;— ").strip() or first_line
    if len(candidate) <= _FACT_AUTO_LABEL_MAX_CHARS:
        return candidate
    cut = candidate[: _FACT_AUTO_LABEL_MAX_CHARS - 1].rstrip()
    last_space = cut.rfind(" ")
    if last_space >= _FACT_AUTO_LABEL_MAX_CHARS // 2:
        cut = cut[:last_space].rstrip()
    return cut + "…"


def accept_card_suggest_routed(
    connection: sqlite3.Connection,
    character_id: int,
    items: list[dict[str, Any]],
    *,
    _commit: bool = True,
) -> dict[str, Any]:
    """Nhận theo lô các mục phân luồng (routed) vào đúng bảng đích trong một giao dịch."""
    if isinstance(character_id, bool) or not isinstance(character_id, int):
        raise ValueError(f"Mã nhân vật không hợp lệ: '{character_id}'.")

    char_row = connection.execute(
        "SELECT id, book_id, deleted, last_card_suggestion_json FROM character WHERE id = ?",
        (character_id,),
    ).fetchone()
    if char_row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )

    book_id = int(char_row["book_id"])
    book = get_book(connection, book_id)
    if int(char_row["deleted"]) != 0 or book is None or book["deleted"] != 0:
        raise _tag_error(
            ValueError("Nhân vật đang ở thùng rác, không nhận được mục phân luồng."),
            "er_trashed",
            {"thing": "nhân vật này"},
        )

    if not isinstance(items, list) or not items:
        raise _tag_error(ValueError("Hãy chọn ít nhất một mục để nhận."), "cs_routed_none")

    raw_saved = char_row["last_card_suggestion_json"]
    if not isinstance(raw_saved, str) or not raw_saved.strip():
        raise _tag_error(
            ValueError("Chưa có bản thiết kế nào được lưu cho nhân vật này."),
            "cs_last_none",
        )
    try:
        saved_payload = json.loads(raw_saved)
    except json.JSONDecodeError as err:
        raise _tag_error(
            ValueError("Chưa có bản thiết kế nào được lưu cho nhân vật này."),
            "cs_last_none",
        ) from err
    if not _is_v3_card_suggestion(saved_payload):
        raise _tag_error(
            ValueError("Chưa có bản thiết kế nào được lưu cho nhân vật này."),
            "cs_last_none",
        )

    saved_routed: list[dict[str, Any]] = saved_payload["routed"]
    normalized_items: list[dict[str, Any]] = []
    allowed_item_keys = {"index", "text"}
    for idx, raw_item in enumerate(items, start=1):
        if not isinstance(raw_item, dict):
            raise ValueError(f"Mục thứ {idx} không hợp lệ.")
        extra_keys = set(raw_item.keys()) - allowed_item_keys
        if extra_keys:
            raise ValueError(
                f"Mục thứ {idx} chứa khóa không hợp lệ: '{sorted(extra_keys)[0]}'."
            )
        raw_index = raw_item.get("index")
        if (
            isinstance(raw_index, bool)
            or not isinstance(raw_index, int)
            or not (0 <= raw_index < len(saved_routed))
        ):
            raise ValueError(f"Vị trí mục thứ {idx} không hợp lệ.")
        target_entry = saved_routed[raw_index]
        if not isinstance(target_entry, dict):
            raise ValueError(f"Vị trí mục thứ {idx} không hợp lệ.")

        if "text" in raw_item and raw_item["text"] is not None:
            if not isinstance(raw_item["text"], str):
                raise ValueError(f"Nội dung mục thứ {idx} không hợp lệ.")
            text = _clean_str(raw_item["text"])
        else:
            text = _clean_str(target_entry.get("text"))
        if not text:
            raise _tag_error(
                ValueError(f"Nội dung mục thứ {idx} không được để trống."),
                "cs_routed_blank",
            )
        normalized_items.append({"index": raw_index, "text": text})

    current_day = get_current_story_day(connection, book_id)
    latest_chap_row = connection.execute(
        "SELECT MAX(number) FROM chapter WHERE book_id = ? AND deleted = 0",
        (book_id,),
    ).fetchone()
    latest_chap_num = (
        int(latest_chap_row[0])
        if latest_chap_row is not None and latest_chap_row[0] is not None
        else None
    )
    now_iso = _utc_now_iso()

    active_chars_rows = connection.execute(
        "SELECT id, name FROM character WHERE book_id = ? AND deleted = 0",
        (book_id,),
    ).fetchall()
    active_char_names = {int(r[0]): _clean_str(r[1]) for r in active_chars_rows}

    created_records: list[dict[str, Any]] = []
    savepoint = "sp_accept_card_suggest_routed"
    connection.execute(f"SAVEPOINT {savepoint}")
    try:
        for idx, item in enumerate(normalized_items, start=1):
            item_idx = int(item["index"])
            text = item["text"]
            target_entry = saved_routed[item_idx]
            if bool(target_entry.get("accepted")):
                continue

            kind = _clean_str(target_entry.get("kind"))
            if kind not in _ROUTED_KINDS:
                raise ValueError(f"Loại mục không hợp lệ ở mục thứ {idx}: '{kind}'.")

            if kind == "state":
                cur = connection.execute(
                    "INSERT INTO state_row ("
                    "book_id, subject_character_id, attr_key, value, valid_from_day, "
                    "valid_to_day, from_chapter_number, to_chapter_number, from_story_event_id, "
                    "pinned, last_used_chapter_number, source, created_at"
                    ") VALUES (?, ?, 'other', ?, ?, NULL, ?, NULL, NULL, 0, NULL, 'ai_suggested', ?)",
                    (book_id, character_id, text, current_day, latest_chap_num, now_iso),
                )
                created_records.append(
                    {
                        "index": item_idx,
                        "kind": "state",
                        "table": "state_row",
                        "id": int(cur.lastrowid),
                        "action": "inserted",
                    }
                )

            elif kind == "goal":
                cur = connection.execute(
                    "INSERT INTO character_goal ("
                    "character_id, content, status, opened_chapter_number, closed_chapter_number, "
                    "plot_thread_id, from_story_event_id, source, created_at"
                    ") VALUES (?, ?, 'active', ?, NULL, NULL, NULL, 'ai_suggested', ?)",
                    (character_id, text, latest_chap_num, now_iso),
                )
                created_records.append(
                    {
                        "index": item_idx,
                        "kind": "goal",
                        "table": "character_goal",
                        "id": int(cur.lastrowid),
                        "action": "inserted",
                    }
                )

            elif kind == "fact":
                if len(text) > _FACT_CONTENT_MAX_CHARS:
                    raise _tag_error(
                        ValueError(
                            f"Mục sự thật thứ {idx} vượt quá {_FACT_CONTENT_MAX_CHARS} ký tự."
                        ),
                        "cs_routed_long",
                        {"k": idx, "max": _FACT_CONTENT_MAX_CHARS},
                    )
                auto_label = _derive_fact_label(text)
                cur = connection.execute(
                    "INSERT INTO story_fact ("
                    "book_id, label, content, is_secret, author_only, common_knowledge, "
                    "reader_knows_from_chapter_number, parallel_reader_reveal, deleted"
                    ") VALUES (?, ?, ?, 1, 0, 0, NULL, 0, 0)",
                    (book_id, auto_label, text),
                )
                created_records.append(
                    {
                        "index": item_idx,
                        "kind": "fact",
                        "table": "story_fact",
                        "id": int(cur.lastrowid),
                        "action": "inserted",
                        "label": auto_label,
                    }
                )

            elif kind == "foreshadow":
                if len(text) > _FORESHADOW_CONTENT_MAX_CHARS:
                    raise _tag_error(
                        ValueError(
                            f"Mục phục bút thứ {idx} vượt quá {_FORESHADOW_CONTENT_MAX_CHARS} ký tự."
                        ),
                        "cs_routed_long",
                        {"k": idx, "max": _FORESHADOW_CONTENT_MAX_CHARS},
                    )
                cur = connection.execute(
                    "INSERT INTO foreshadow ("
                    "book_id, content, status, planted_chapter_number, "
                    "resolved_chapter_number, kind, label, weight, holder_character_id, "
                    "payoff_plan, key_terms, earliest_chapter_number, after_plot_unit_id, "
                    "due_by_chapter_number, remind_every, long_running, nurture_min_plants, "
                    "nurture_min_chapters, story_fact_id, source, deleted"
                    ") VALUES (?, ?, 'open', NULL, NULL, 'setup', '', 'minor', ?, '', '[]', "
                    "NULL, NULL, NULL, NULL, 0, NULL, NULL, NULL, 'ai', 0)",
                    (book_id, text, character_id),
                )
                created_records.append(
                    {
                        "index": item_idx,
                        "kind": "foreshadow",
                        "table": "foreshadow",
                        "id": int(cur.lastrowid),
                        "action": "inserted",
                    }
                )

            elif kind == "bond":
                other_id = _parse_character_id_ref(target_entry.get("with"))
                if (
                    other_id is None
                    or other_id == character_id
                    or other_id not in active_char_names
                ):
                    raise _tag_error(
                        ValueError(
                            f"Mục quan hệ thứ {idx} không trỏ tới một nhân vật hợp lệ khác trong sách."
                        ),
                        "er_stale_page",
                    )
                first_id = min(character_id, other_id)
                second_id = max(character_id, other_id)
                existing_pair = connection.execute(
                    "SELECT id, shared_history FROM character_pair "
                    "WHERE book_id = ? AND first_character_id = ? AND second_character_id = ?",
                    (book_id, first_id, second_id),
                ).fetchone()
                if existing_pair is None:
                    if len(text) > _BOND_SHARED_HISTORY_MAX_CHARS:
                        raise _tag_error(
                            ValueError(
                                f"Nội dung lịch sử chung ở mục thứ {idx} vượt quá {_BOND_SHARED_HISTORY_MAX_CHARS} ký tự."
                            ),
                            "cs_routed_bond_long",
                            {"k": idx, "max": _BOND_SHARED_HISTORY_MAX_CHARS},
                        )
                    cur = connection.execute(
                        "INSERT INTO character_pair ("
                        "book_id, first_character_id, second_character_id, "
                        "shared_history, source, created_at, updated_at"
                        ") VALUES (?, ?, ?, ?, 'ai_suggested', ?, ?)",
                        (book_id, first_id, second_id, text, now_iso, now_iso),
                    )
                    created_records.append(
                        {
                            "index": item_idx,
                            "kind": "bond",
                            "table": "character_pair",
                            "id": int(cur.lastrowid),
                            "action": "inserted",
                        }
                    )
                else:
                    pair_id = int(existing_pair["id"])
                    old_history = _clean_str(existing_pair["shared_history"])
                    if not old_history:
                        merged_history = text
                    elif text in old_history:
                        merged_history = old_history
                    else:
                        merged_history = f"{old_history}\n\n{text}"
                    if len(merged_history) > _BOND_SHARED_HISTORY_MAX_CHARS:
                        raise _tag_error(
                            ValueError(
                                f"Khi nối thêm vào lịch sử chung của thẻ đôi đã có, mục thứ {idx} "
                                f"vượt quá trần {_BOND_SHARED_HISTORY_MAX_CHARS} ký tự."
                            ),
                            "cs_routed_bond_long",
                            {"k": idx, "max": _BOND_SHARED_HISTORY_MAX_CHARS},
                        )
                    connection.execute(
                        "UPDATE character_pair SET shared_history = ?, updated_at = ? WHERE id = ?",
                        (merged_history, now_iso, pair_id),
                    )
                    created_records.append(
                        {
                            "index": item_idx,
                            "kind": "bond",
                            "table": "character_pair",
                            "id": pair_id,
                            "action": "appended",
                        }
                    )

            target_entry["accepted"] = True
            target_entry["text"] = text

        for entry in saved_routed:
            if isinstance(entry, dict):
                entry["accepted"] = bool(entry.get("accepted"))

        connection.execute(
            "UPDATE character SET last_card_suggestion_json = ? WHERE id = ?",
            (json.dumps(saved_payload, ensure_ascii=False), character_id),
        )
    except Exception:
        connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
        connection.execute(f"RELEASE SAVEPOINT {savepoint}")
        raise

    connection.execute(f"RELEASE SAVEPOINT {savepoint}")
    if _commit:
        connection.commit()

    return {
        "created_count": len(created_records),
        "items": created_records,
    }
