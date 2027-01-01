"""Vai plan_unit: đề xuất chia arc thành hồi, chia hồi thành chặng (gọi thưa)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
import json
import re
import sqlite3
import threading
from typing import Any
import unicodedata

import httpx

from app.api import _tag_error
from app.context_pack import (
    ContextBlock,
    DEFAULT_CONTEXT_BUDGET_CHARS,
    ROLE_PACKET_SPECS,
    RolePacket,
    apply_cross_block_references,
    assemble_role_packet,
    build_world_blocks_for_role,
)
from app.context_pack.builder import (
    _CHARACTER_GENDER_LABELS,
    _FORESHADOW_KIND_LABELS,
    _FORESHADOW_WEIGHT_LABELS,
    _PLOT_DENSITY_OUTLINE_LINES,
    _build_outline_story_facts_block,
    _first_sentence,
    _register_role_builder_groups,
    build_setting_clauses,
)
from app.context_pack.candidates import _goal_open_at_chapter, _ledger_row_effective
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.pipeline.writing_step import call_role_json
from app.preset import get_effective_preset
from app.storage import get_book, list_chapters
from app.world import (
    create_foreshadow,
    create_plot_unit,
    get_setting_profile,
    list_character_goals,
    list_characters,
    list_foreshadows,
    list_plot_threads,
    list_plot_units,
    list_state_rows,
    list_story_facts,
    load_character_card_schema,
    update_foreshadow,
    update_plot_unit,
)
from app.world.foreshadow import (
    _display_foreshadow_label,
    _fetch_book_foreshadow_events,
    _first_plant_chapter_number,
)

_VALID_HIDDEN_THREAD_CATEGORIES: frozenset[str] = frozenset(
    {"foreshadow", "secret", "misunderstanding", "unsaid"}
)
_TWIST_KEYS: tuple[str, ...] = ("belief", "truth", "first_plant", "misread_clue")
_TWIST_PAYOFF_LABELS: tuple[tuple[str, str], ...] = (
    ("belief", "Đang được tin"),
    ("truth", "Sự thật"),
    ("first_plant", "Gieo lần đầu"),
    ("misread_clue", "Manh mối hiểu khác"),
)
_VALID_ACT_REVISE_FIELDS: frozenset[str] = frozenset(
    {"purpose", "end_state", "turn"}
)

_TIER_LABELS_VI: dict[str, str] = {
    "main": "chính",
    "support": "phụ",
    "extra": "thoáng qua",
}
_UNIT_STATUS_LABELS_VI: dict[str, str] = {
    "planned": "dự định",
    "active": "đang viết",
    "closed": "đã đóng",
}
_THREAD_LEVEL_LABELS_VI: dict[str, str] = {"main": "chính", "sub": "phụ"}
_THREAD_STAKES_LABELS_VI: dict[str, str] = {
    "low": "thấp",
    "medium": "vừa",
    "high": "cao",
}
_CAST_KEYS: tuple[str, ...] = ("focus", "may_appear", "absent")

_HIDDEN_THREAD_ITEM_SCHEMA: dict[str, Any] = {
    "debt": None,
    "label": None,
    "content": None,
    "action": None,
    "category": None,
    "seed": {"ref": None, "detail": None},
    "twist": {"belief": None, "truth": None, "first_plant": None, "misread_clue": None},
}

PLAN_UNIT_SPLIT_ARC_REQUIRED_TOP_KEYS: tuple[str, ...] = ("acts",)
PLAN_UNIT_SPLIT_ARC_JSON_SCHEMA: dict[str, Any] = {
    "acts": [
        {
            "title": None,
            "purpose": None,
            "end_state": None,
            "turn": None,
            "planned_chapters": None,
            "stages": None,
            "cast": {"focus": None, "may_appear": None, "absent": None},
            "hidden_threads": [_HIDDEN_THREAD_ITEM_SCHEMA],
        }
    ],
    "close_in_this_arc": {"threads": None, "debts": None},
}

PLAN_UNIT_SPLIT_ACT_REQUIRED_TOP_KEYS: tuple[str, ...] = ("stages",)
PLAN_UNIT_SPLIT_ACT_JSON_SCHEMA: dict[str, Any] = {
    "stages": None,
    "turn_stage": None,
    "cast": {"focus": None, "may_appear": None, "absent": None},
    "hidden_threads": [_HIDDEN_THREAD_ITEM_SCHEMA],
    "no_longer_fits": [{"debt": None, "reason": None}],
    "act_revise": [{"field": None, "value": None, "reason": None, "source": None}],
}


class _PlanUnitAIError(ValueError):
    """Lỗi khi AI trả đề xuất chia hồi/chặng sai khuôn hai lần (API trả 502)."""


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _clean_str(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return _to_nfc(value).strip()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _parse_prefixed_int_id(raw: Any, prefix: str) -> int | None:
    from app.pipeline.json_normalize import resolve_entity_int_id

    val, _ = resolve_entity_int_id(raw, prefix, allow_bare_int=True)
    return val


def _get_plot_unit_row(
    connection: sqlite3.Connection,
    plot_unit_id: int,
) -> dict[str, Any]:
    if not _is_int(plot_unit_id):
        raise _tag_error(
            LookupError(f"Không tìm thấy đơn vị truyện có id={plot_unit_id}."),
            "er_not_found",
            {"thing_key": "er_thing_unit"},
        )
    cur = connection.execute(
        "SELECT id, book_id, parent_id, level, title, purpose, start_state, "
        "end_state, turn, planned_chapters, stage_notes, status, "
        "summary, summary_so_far, cast_json, last_plan_suggestion_json "
        "FROM plot_unit WHERE id = ?",
        (plot_unit_id,),
    )
    row = cur.fetchone()
    if row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy đơn vị truyện có id={plot_unit_id}."),
            "er_not_found",
            {"thing_key": "er_thing_unit"},
        )
    if isinstance(row, sqlite3.Row):
        return dict(row)
    cols = [c[0] for c in cur.description]
    return dict(zip(cols, row))


def _format_block_with_fallback(title: str, lines: list[str]) -> str:
    body = "\n".join(lines) if lines else "(chưa có)"
    return f"{title}\n{body}"


def _format_foreshadow_line(fs: dict[str, Any], indent: str = "") -> str:
    fs_id = int(fs["id"])
    label = _to_nfc(_display_foreshadow_label(fs)).strip()
    kind_label = _FORESHADOW_KIND_LABELS.get(str(fs.get("kind") or "setup"), "cài cắm")
    weight_label = _FORESHADOW_WEIGHT_LABELS.get(str(fs.get("weight") or "minor"), "phụ")
    content = _clean_str(fs.get("content"))
    return f"{indent}- D-{fs_id} {label} ({kind_label}, {weight_label}): {content}"


def _build_summary_and_arc_so_far_blocks(
    connection: sqlite3.Connection,
    book_id: int,
    units: list[dict[str, Any]],
    arc: dict[str, Any] | None,
) -> tuple[str, str]:
    arcs = [u for u in units if u["level"] == "arc"]
    arc_num_by_id: dict[int, int] = {}
    arc_by_id: dict[int, dict[str, Any]] = {}
    for idx, u in enumerate(arcs, start=1):
        uid = int(u["id"])
        arc_num_by_id[uid] = idx
        arc_by_id[uid] = u

    acts = [u for u in units if u["level"] == "act"]
    act_order_by_parent: dict[int | None, int] = {}
    act_num_by_id: dict[int, int] = {}
    for u in acts:
        parent_id = int(u["parent_id"]) if u.get("parent_id") is not None else None
        order = act_order_by_parent.get(parent_id, 0) + 1
        act_order_by_parent[parent_id] = order
        act_num_by_id[int(u["id"])] = order

    covered_arc_ids: set[int] = set()
    covered_act_ids: set[int] = set()

    arc_lines: list[str] = []
    for u in arcs:
        if u["status"] != "closed":
            continue
        summary = _clean_str(u.get("summary"))
        if not summary:
            continue
        uid = int(u["id"])
        covered_arc_ids.add(uid)
        title = _clean_str(u.get("title")) or "(chưa đặt tên)"
        arc_lines.append(f"- Arc {arc_num_by_id[uid]}: {title}: {summary}")

    book = get_book(connection, book_id)
    book_so_far = _clean_str(book.get("summary_so_far")) if book is not None else ""
    if book_so_far:
        arc_lines = [f"- Toàn truyện tới nay: {book_so_far}"]

    act_lines: list[str] = []
    for u in acts:
        if u["status"] != "closed":
            continue
        parent_id = int(u["parent_id"]) if u.get("parent_id") is not None else None
        parent_arc = arc_by_id.get(parent_id) if parent_id is not None else None
        if parent_arc is not None and parent_arc["status"] == "closed":
            continue
        summary = _clean_str(u.get("summary"))
        if not summary:
            continue
        uid = int(u["id"])
        covered_act_ids.add(uid)
        title = _clean_str(u.get("title")) or "(chưa đặt tên)"
        if parent_id is not None and parent_id in arc_num_by_id:
            act_lines.append(
                f"- Hồi {act_num_by_id[uid]} (arc {arc_num_by_id[parent_id]}): {title}: {summary}"
            )
        else:
            act_lines.append(f"- Hồi {act_num_by_id[uid]}: {title}: {summary}")

    act_parent_by_id: dict[int, int | None] = {
        int(u["id"]): (int(u["parent_id"]) if u.get("parent_id") is not None else None)
        for u in acts
    }
    chap_unit_map: dict[int, int | None] = {
        int(r[0]): (int(r[1]) if r[1] is not None else None)
        for r in connection.execute(
            "SELECT id, plot_unit_id FROM chapter WHERE book_id = ? AND deleted = 0",
            (book_id,),
        ).fetchall()
    }

    chap_lines: list[str] = []
    for ch in list_chapters(connection, book_id):
        if ch.get("current_chapter_version_id") is None:
            continue
        one_line = _clean_str(ch.get("one_line"))
        if not one_line:
            continue
        ch_id = int(ch["id"])
        ch_act_id = chap_unit_map.get(ch_id)
        if ch_act_id is not None:
            if ch_act_id in covered_act_ids:
                continue
            ch_arc_id = act_parent_by_id.get(ch_act_id)
            if ch_arc_id is not None and ch_arc_id in covered_arc_ids:
                continue
        chap_lines.append(f"- Chương {int(ch['number'])}: {one_line}")

    arc_so_far = _clean_str(arc.get("summary_so_far")) if arc is not None else ""
    block5 = f"## Arc tới nay\n{arc_so_far}" if arc_so_far else ""

    policy = ROLE_PACKET_SPECS["plan_unit"]["trim_policy"]
    summary_limit = int(policy["summary_and_arc_max_chars"])
    summary_drop_order = list(policy["summary_drop_order"])
    kind_to_list = {"chapter": chap_lines, "act": act_lines, "arc": arc_lines}

    def _current_len() -> int:
        b4 = _format_block_with_fallback(
            "## Tóm tắt toàn truyện", arc_lines + act_lines + chap_lines
        )
        return len(b4) + (2 + len(block5) if block5 else 0)

    while _current_len() > summary_limit:
        popped = False
        for drop_kind in summary_drop_order:
            target_list = kind_to_list.get(drop_kind)
            if target_list:
                target_list.pop(0)
                popped = True
                break
        if not popped:
            break

    block4 = _format_block_with_fallback(
        "## Tóm tắt toàn truyện", arc_lines + act_lines + chap_lines
    )
    if block5 and len(block4) + 2 + len(block5) > summary_limit:
        max_b5 = max(len("## Arc tới nay\n…"), summary_limit - len(block4) - 2)
        block5 = block5[: max_b5 - 1].rstrip() + "…"
    return block4, block5


def _build_open_threads_and_debts_block(
    connection: sqlite3.Connection,
    book_id: int,
) -> str:
    threads = [
        pt
        for pt in list_plot_threads(connection, book_id)
        if pt.get("status") in ("planned", "active")
    ]
    main_threads = sorted(
        (pt for pt in threads if pt.get("level") == "main"),
        key=lambda pt: int(pt["id"]),
    )
    sub_threads = sorted(
        (pt for pt in threads if pt.get("level") != "main"),
        key=lambda pt: int(pt["id"]),
    )

    def _format_thread_line(pt: dict[str, Any]) -> str:
        status = pt.get("status")
        status_label = "dự định" if status == "planned" else "đang chạy"
        level_label = _THREAD_LEVEL_LABELS_VI.get(str(pt.get("level") or "sub"), "phụ")
        stakes_label = _THREAD_STAKES_LABELS_VI.get(str(pt.get("stakes") or "medium"), "vừa")
        line = (
            f"- T-{pt['id']} {pt['title']} "
            f"({status_label}, tuyến {level_label}, độ nặng {stakes_label})"
        )
        if pt.get("content"):
            line += f": {pt['content']}"
        if pt.get("question"):
            line += f" — câu hỏi: {pt['question']}"
        return line

    debts = [
        fs
        for fs in list_foreshadows(connection, book_id)
        if fs.get("status") in ("open", "partially")
    ]
    major_debts = sorted(
        (fs for fs in debts if fs.get("weight") == "major"),
        key=lambda fs: int(fs["id"]),
    )
    minor_debts = sorted(
        (fs for fs in debts if fs.get("weight") != "major"),
        key=lambda fs: int(fs["id"]),
    )

    lines = (
        [_format_thread_line(pt) for pt in main_threads]
        + [_format_thread_line(pt) for pt in sub_threads]
        + [_format_foreshadow_line(fs) for fs in major_debts]
        + [_format_foreshadow_line(fs) for fs in minor_debts]
    )

    threads_debts_limit = int(ROLE_PACKET_SPECS["plan_unit"]["trim_policy"]["threads_and_debts_max_chars"])
    while lines and len(_format_block_with_fallback("## Tuyến và nợ truyện đang mở", lines)) > threads_debts_limit:
        lines.pop()

    return _format_block_with_fallback("## Tuyến và nợ truyện đang mở", lines)


def _format_plan_unit_main_character(
    char: dict[str, Any],
    schema: dict[str, Any],
    state_attrs: dict[str, str],
    char_state_rows: list[dict[str, Any]],
    char_goals: list[dict[str, Any]],
) -> str:
    header = f"- C-{char['id']} {char['name']}"
    aliases = char.get("aliases") or []
    if aliases:
        header += f" (tên khác: {', '.join(aliases)})"

    meta_parts: list[str] = []
    gender = char.get("gender")
    if gender is not None and gender in _CHARACTER_GENDER_LABELS:
        meta_parts.append(f"Giới tính: {_CHARACTER_GENDER_LABELS[gender]}")
    age = char.get("age")
    if age is not None:
        meta_parts.append(f"Tuổi: {age}")
    first_line = f"{header}: {'; '.join(meta_parts)}" if meta_parts else header
    lines = [first_line]

    raw_core = char.get("core_json")
    if isinstance(raw_core, str):
        try:
            core: dict[str, Any] = json.loads(raw_core)
        except json.JSONDecodeError:
            core = {}
    elif isinstance(raw_core, dict):
        core = raw_core
    else:
        core = {}

    for field in schema.get("fields") or []:
        if field.get("send_mode") not in ("always", "pov_only"):
            continue
        if "main" not in field.get("tiers", ()):
            continue
        val = _clean_str(core.get(field["key"]))
        if val:
            lines.append(f"  {field['label']}: {val}")

    now_text = _clean_str(char.get("now_text"))
    if now_text:
        lines.append(f"  Con người lúc này: {now_text}")
    else:
        fallback_lines: list[str] = []
        for attr_key in state_attrs:
            matching = [
                row for row in char_state_rows if str(row.get("attr_key")) == attr_key
            ]
            matching.sort(
                key=lambda row: (
                    1 if row.get("from_chapter_number") is None else 0,
                    -(
                        int(row["from_chapter_number"])
                        if row.get("from_chapter_number") is not None
                        else 0
                    ),
                    -int(row["id"]),
                )
            )
            attr_label = state_attrs.get(attr_key, attr_key)
            for row in matching:
                val = _clean_str(row.get("value"))
                if val:
                    fallback_lines.append(f"    {attr_label}: {val}")
        for goal in sorted(char_goals, key=lambda g: int(g["id"])):
            content = _clean_str(goal.get("content"))
            if content:
                fallback_lines.append(
                    f"    Mục tiêu đang theo (G-{int(goal['id'])}): {content}"
                )
        if fallback_lines:
            lines.append("  Con người lúc này:")
            lines.extend(fallback_lines)
        else:
            lines.append("  Con người lúc này: (chưa có)")

    return "\n".join(lines)


def _build_main_characters_block(
    connection: sqlite3.Connection,
    book_id: int,
    active_chars: list[dict[str, Any]],
) -> str:
    max_row = connection.execute(
        "SELECT MAX(number) FROM chapter "
        "WHERE book_id = ? AND deleted = 0 AND current_chapter_version_id IS NOT NULL",
        (book_id,),
    ).fetchone()
    max_written = int(max_row[0]) if max_row is not None and max_row[0] is not None else None
    target_chapter_num = (max_written + 1) if max_written is not None else 1

    main_chars = sorted(
        (c for c in active_chars if str(c.get("tier") or "") == "main"),
        key=lambda c: int(c["id"]),
    )
    if not main_chars:
        return "## Nhân vật chính\n(chưa có)"

    main_by_id = {int(c["id"]): c for c in main_chars}
    schema = load_character_card_schema()
    state_attrs = {
        str(k): _to_nfc(str(v))
        for k, v in ((schema.get("state") or {}).get("attrs") or {}).items()
    }

    effective_states: dict[int, list[dict[str, Any]]] = {}
    for row in list_state_rows(connection, book_id, open_only=False):
        cid = int(row["subject_character_id"])
        if cid not in main_by_id:
            continue
        if row.get("attr_key") not in state_attrs:
            continue
        if _ledger_row_effective(row, target_chapter_num, None):
            effective_states.setdefault(cid, []).append(row)

    entries: list[str] = []
    for char in main_chars:
        cid = int(char["id"])
        open_goals = [
            g
            for g in list_character_goals(connection, cid, include_closed=True)
            if _goal_open_at_chapter(g, target_chapter_num)
        ]
        entries.append(
            _format_plan_unit_main_character(
                char,
                schema,
                state_attrs,
                effective_states.get(cid, []),
                open_goals,
            )
        )

    main_chars_limit = int(ROLE_PACKET_SPECS["plan_unit"]["trim_policy"]["main_characters_max_chars"])
    while entries and len(_format_block_with_fallback("## Nhân vật chính", entries)) > main_chars_limit:
        entries.pop()

    return _format_block_with_fallback("## Nhân vật chính", entries)


def _extract_short_intro(char: dict[str, Any], first_field_key: str) -> str:
    raw_core = char.get("core_json")
    if isinstance(raw_core, str):
        try:
            core = json.loads(raw_core)
        except json.JSONDecodeError:
            core = {}
    elif isinstance(raw_core, dict):
        core = raw_core
    else:
        core = {}
    tier = str(char.get("tier") or "support")
    raw_val = core.get("snapshot") if tier == "extra" else core.get(first_field_key)
    if not isinstance(raw_val, str):
        return ""
    return _first_sentence(raw_val)


def _build_character_list_block(active_chars: list[dict[str, Any]]) -> str:
    schema = load_character_card_schema()
    fields = schema.get("fields") or []
    first_field_key = str(fields[0]["key"]) if fields else "identity"
    sorted_chars = sorted(active_chars, key=lambda c: int(c["id"]))
    items: list[tuple[str, str]] = []
    for c in sorted_chars:
        tier = str(c.get("tier") or "support")
        tier_label = _TIER_LABELS_VI.get(tier, "phụ")
        intro = _extract_short_intro(c, first_field_key)
        line = f"- C-{int(c['id'])} {c['name']} ({tier_label})"
        if intro:
            line += f": {intro}"
        items.append((tier, line))

    policy = ROLE_PACKET_SPECS["plan_unit"]["trim_policy"]
    char_list_limit = int(policy["character_list_max_chars"])
    drop_tiers = list(policy["character_list_drop_tiers"])

    def _current_len() -> int:
        return len(_format_block_with_fallback("## Danh sách nhân vật", [x[1] for x in items]))

    while items and _current_len() > char_list_limit:
        drop_idx: int | None = None
        for drop_tier in drop_tiers:
            for idx in range(len(items) - 1, -1, -1):
                if items[idx][0] == drop_tier:
                    drop_idx = idx
                    break
            if drop_idx is not None:
                break
        if drop_idx is None:
            drop_idx = len(items) - 1
        items.pop(drop_idx)

    return _format_block_with_fallback("## Danh sách nhân vật", [x[1] for x in items])


def _build_density_and_setting_blocks(
    connection: sqlite3.Connection,
    book_id: int,
    preset: dict[str, Any] | None,
) -> list[str]:
    plot_density = str((preset or {}).get("plot_density") or "balanced")
    density_line = _PLOT_DENSITY_OUTLINE_LINES.get(
        plot_density, _PLOT_DENSITY_OUTLINE_LINES["balanced"]
    )
    block3 = f"## Mật độ cốt truyện\n{density_line}"
    clauses_text = build_setting_clauses(get_setting_profile(connection, book_id))
    if not clauses_text:
        return [block3]
    density_setting_limit = int(ROLE_PACKET_SPECS["plan_unit"]["trim_policy"]["density_and_setting_max_chars"])
    block4 = f"## Câu dặn bối cảnh\n{clauses_text}"
    if len(block3) + 2 + len(block4) > density_setting_limit:
        max_b4 = max(
            len("## Câu dặn bối cảnh\n…"),
            density_setting_limit - len(block3) - 2,
        )
        block4 = block4[: max_b4 - 1].rstrip() + "…"
    return [block3, block4]


def _build_story_facts_block(
    connection: sqlite3.Connection,
    book_id: int,
    active_chars: list[dict[str, Any]],
) -> str:
    char_by_id = {int(c["id"]): c for c in active_chars}
    raw_block = _build_outline_story_facts_block(connection, book_id, char_by_id)
    story_facts_limit = int(ROLE_PACKET_SPECS["plan_unit"]["trim_policy"]["story_facts_max_chars"])
    if not raw_block or len(raw_block) <= story_facts_limit:
        return raw_block

    header = "## Sự thật theo dõi\n"
    body = raw_block[len(header) :] if raw_block.startswith(header) else raw_block
    entries: list[list[str]] = []
    for line in body.splitlines():
        if line.startswith("- F-") or not entries:
            entries.append([line])
        else:
            entries[-1].append(line)

    while entries:
        candidate = header + "\n".join("\n".join(entry) for entry in entries)
        if len(candidate) <= story_facts_limit:
            return candidate
        entries.pop()
    return ""


def _collect_act_major_debts(
    connection: sqlite3.Connection,
    book_id: int,
    act_id: int,
) -> list[tuple[dict[str, Any], int | None]]:
    planned_fs_ids = {
        int(r[0])
        for r in connection.execute(
            "SELECT id FROM foreshadow "
            "WHERE book_id = ? AND planned_plot_unit_id = ? AND deleted = 0",
            (book_id, act_id),
        ).fetchall()
    }
    act_chapter_numbers = {
        int(r[0])
        for r in connection.execute(
            "SELECT number FROM chapter WHERE book_id = ? AND plot_unit_id = ? AND deleted = 0",
            (book_id, act_id),
        ).fetchall()
    }
    events_by_fs = _fetch_book_foreshadow_events(connection, book_id)
    act_debts: list[tuple[dict[str, Any], int | None]] = []
    for fs in list_foreshadows(connection, book_id, include_deleted=False):
        if fs.get("weight") != "major" or int(fs.get("long_running") or 0) != 0:
            continue
        if fs.get("status") not in ("open", "partially"):
            continue
        fs_id = int(fs["id"])
        first_plant = _first_plant_chapter_number(
            events_by_fs.get(fs_id, []),
            fs.get("planted_chapter_number"),
        )
        if fs_id in planned_fs_ids or (
            first_plant is not None and int(first_plant) in act_chapter_numbers
        ):
            act_debts.append((fs, first_plant))
    act_debts.sort(key=lambda item: int(item[0]["id"]))
    return act_debts


def _build_arc_and_act_plan_blocks(
    connection: sqlite3.Connection,
    book_id: int,
    units: list[dict[str, Any]],
    arc: dict[str, Any] | None,
    unit: dict[str, Any],
    task: str,
) -> list[str]:
    arc_lines: list[str] = []
    if arc is not None:
        title = _clean_str(arc.get("title"))
        if title:
            arc_lines.append(f"- Tên: {title}")
        purpose = _clean_str(arc.get("purpose"))
        if purpose:
            arc_lines.append(f"- Mục đích: {purpose}")
        start_state = _clean_str(arc.get("start_state"))
        if start_state:
            arc_lines.append(f"- Mở đầu ở tình thế: {start_state}")
        end_state = _clean_str(arc.get("end_state"))
        if end_state:
            arc_lines.append(f"- Kết ở tình thế: {end_state}")
        turn = _clean_str(arc.get("turn"))
        if turn:
            arc_lines.append(f"- Cao trào / điểm ngoặt: {turn}")
        planned = arc.get("planned_chapters")
        if planned is not None:
            arc_lines.append(f"- Số chương dự kiến của arc: {int(planned)}")

        arc_id = int(arc["id"])
        child_acts = [
            u for u in units if u["level"] == "act" and u.get("parent_id") == arc_id
        ]
        if child_acts:
            arc_lines.append("- Các hồi đã có của arc:")
            for idx, act_u in enumerate(child_acts, start=1):
                act_name = _clean_str(act_u.get("title")) or "(chưa đặt tên)"
                st_label = _UNIT_STATUS_LABELS_VI.get(
                    str(act_u.get("status") or ""), str(act_u.get("status") or "")
                )
                meta_parts = [st_label, f"đã có {int(act_u.get('chapter_count', 0))} chương"]
                act_planned = act_u.get("planned_chapters")
                if act_planned is not None:
                    meta_parts.append(f"dự kiến {int(act_planned)} chương")
                act_line = f"  - Hồi {idx}: {act_name} ({'; '.join(meta_parts)})"
                act_purpose = _clean_str(act_u.get("purpose"))
                if act_purpose:
                    act_line += f": {act_purpose}"
                arc_lines.append(act_line)

    author_plan_limit = int(ROLE_PACKET_SPECS["plan_unit"]["trim_policy"]["author_plan_max_chars"])
    block9 = _format_block_with_fallback("## Arc của tác giả", arc_lines)
    if task == "split_arc":
        if len(block9) > author_plan_limit:
            block9 = block9[: author_plan_limit - 1].rstrip() + "…"
        return [block9]

    act_lines: list[str] = []
    act_purpose = _clean_str(unit.get("purpose"))
    if act_purpose:
        act_lines.append(f"- Mục đích: {act_purpose}")
    act_end = _clean_str(unit.get("end_state"))
    if act_end:
        act_lines.append(f"- Điều đổi sau hồi: {act_end}")
    act_turn = _clean_str(unit.get("turn"))
    if act_turn:
        act_lines.append(f"- Điểm ngoặt: {act_turn}")
    act_planned = unit.get("planned_chapters")
    if act_planned is not None:
        act_lines.append(f"- Số chương ước: {int(act_planned)}")

    act_id = int(unit["id"])
    written_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM chapter "
            "WHERE book_id = ? AND plot_unit_id = ? AND deleted = 0 "
            "AND current_chapter_version_id IS NOT NULL",
            (book_id, act_id),
        ).fetchone()[0]
    )
    act_lines.append(f"- Số chương đã viết của hồi: {written_count}")

    stage_raw = _to_nfc(str(unit.get("stage_notes") or ""))
    stages = [line.strip() for line in stage_raw.splitlines() if line.strip()]
    if stages:
        act_lines.append("- Các chặng đang có:")
        for st in stages:
            act_lines.append(f"  - {st}")

    act_debts = _collect_act_major_debts(connection, book_id, act_id)
    if act_debts:
        act_lines.append("- Mạch ngầm chính của hồi:")
        for fs, first_plant in act_debts:
            if fs.get("status") == "partially":
                suffix = " — đã giải một phần"
            elif first_plant is None:
                suffix = " — chưa gieo"
            else:
                suffix = " — đã gieo"
            act_lines.append(_format_foreshadow_line(fs, indent="  ") + suffix)
    else:
        act_lines.append("- Mạch ngầm chính của hồi: (chưa có)")

    block10 = _format_block_with_fallback("## Kế hoạch của hồi", act_lines)
    if len(block9) + 2 + len(block10) > author_plan_limit:
        min_b10 = len("## Kế hoạch của hồi\n…")
        if len(block9) + 2 + min_b10 > author_plan_limit:
            max_b9 = max(len("## Arc của tác giả\n…"), author_plan_limit - 2 - min_b10)
            block9 = block9[: max_b9 - 1].rstrip() + "…"
        max_b10 = author_plan_limit - len(block9) - 2
        if len(block10) > max_b10:
            block10 = block10[: max(1, max_b10 - 1)].rstrip() + "…"
    return [block9, block10]


_PLAN_UNIT_BUILDER_GROUPS: frozenset[str] = frozenset(
    {
        "role_prompt",
        "plot_density",
        *ROLE_PACKET_SPECS["plan_unit"]["world_groups"],
        "open_threads_and_debts",
        "story_facts",
        "main_characters",
        "character_list",
        "plan_task",
        "story_summary",
        "arc_so_far",
        "author_arc_plan",
        "author_act_plan",
    }
)
_register_role_builder_groups("plan_unit", _PLAN_UNIT_BUILDER_GROUPS)


def build_plan_unit_packet(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    preset: dict[str, Any],
) -> RolePacket:
    """Ráp gói đầu vào có nhãn, ổn định theo sách trước và tham chiếu trùng cho vai plan_unit."""
    unit = _get_plot_unit_row(connection, plot_unit_id)
    if unit["status"] == "closed":
        raise _tag_error(ValueError("Arc / hồi đã đóng, không đề xuất được."), "ah_plan_closed")

    book_id = int(unit["book_id"])
    task = "split_arc" if unit["level"] == "arc" else "split_act"
    units = list_plot_units(connection, book_id)

    if task == "split_arc":
        arc = next((u for u in units if int(u["id"]) == plot_unit_id), unit)
    else:
        parent_id = unit.get("parent_id")
        arc = (
            next((u for u in units if int(u["id"]) == int(parent_id)), None)
            if parent_id is not None
            else None
        )

    prompt_template, _ = load_prompt_file("plan_unit.md")
    role_prompt_text = build_role_prompt("plan_unit", [prompt_template], preset)
    task_line = "Chia arc thành hồi" if task == "split_arc" else "Chia hồi thành chặng"
    block2 = f"## Việc lần này\n{task_line}"

    plot_density = str((preset or {}).get("plot_density") or "balanced")
    density_line = _PLOT_DENSITY_OUTLINE_LINES.get(
        plot_density, _PLOT_DENSITY_OUTLINE_LINES["balanced"]
    )
    block3 = f"## Mật độ cốt truyện\n{density_line}"

    density_setting_limit = int(ROLE_PACKET_SPECS["plan_unit"]["trim_policy"]["density_and_setting_max_chars"])
    world_blocks = build_world_blocks_for_role(connection, "plan_unit", book_id)
    clauses_blocks: list[ContextBlock] = []
    for wb in world_blocks:
        if wb.group == "setting_clauses" and len(block3) + 2 + len(wb.content) > density_setting_limit:
            max_b4 = max(
                len("## Câu dặn bối cảnh\n…"),
                density_setting_limit - len(block3) - 2,
            )
            trimmed_b4 = wb.content[: max_b4 - 1].rstrip() + "…"
            clauses_blocks.append(
                ContextBlock(
                    group=wb.group,
                    stability=wb.stability,
                    content=trimmed_b4,
                    droppable=wb.droppable,
                    label=wb.label,
                    status="trimmed",
                    reason=f"vượt trần {density_setting_limit:,} ký tự của khối mật độ + bối cảnh",
                )
            )
        else:
            clauses_blocks.append(wb)

    block5, block6 = _build_summary_and_arc_so_far_blocks(
        connection, book_id, units, arc
    )
    block7 = _build_open_threads_and_debts_block(connection, book_id)

    active_chars = list_characters(connection, book_id)
    block8 = _build_story_facts_block(connection, book_id, active_chars)
    block9 = _build_main_characters_block(connection, book_id, active_chars)
    block10 = _build_character_list_block(active_chars)
    tail_blocks = _build_arc_and_act_plan_blocks(
        connection, book_id, units, arc, unit, task
    )

    spec_meta = {item["group"]: item for item in ROLE_PACKET_SPECS["plan_unit"]["groups"]}

    def _blk(group: str, content: str) -> ContextBlock:
        if group not in _PLAN_UNIT_BUILDER_GROUPS:
            raise _tag_error(
                ValueError(f"Nhóm '{group}' chưa được khai trong _PLAN_UNIT_BUILDER_GROUPS."),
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

    raw_blocks: list[ContextBlock] = [
        _blk("role_prompt", role_prompt_text),
        _blk("plot_density", block3),
        *clauses_blocks,
        _blk("open_threads_and_debts", block7),
    ]
    if block8:
        raw_blocks.append(_blk("story_facts", block8))
    raw_blocks.extend(
        [
            _blk("main_characters", block9),
            _blk("character_list", block10),
            _blk("plan_task", block2),
            _blk("story_summary", block5),
        ]
    )
    if block6:
        raw_blocks.append(_blk("arc_so_far", block6))
    if tail_blocks:
        raw_blocks.append(_blk("author_arc_plan", tail_blocks[0]))
    if len(tail_blocks) >= 2:
        raw_blocks.append(_blk("author_act_plan", tail_blocks[1]))

    ref_blocks, ref_count = apply_cross_block_references("plan_unit", raw_blocks)
    packet = assemble_role_packet(
        "plan_unit",
        ref_blocks,
        extra_log={"reference_count": ref_count},
    )

    budget_map = preset.get("context_budget_chars") if isinstance(preset, dict) else None
    if isinstance(budget_map, dict) and "plan_unit" in budget_map:
        budget = int(budget_map["plan_unit"])
    else:
        budget = int(DEFAULT_CONTEXT_BUDGET_CHARS["plan_unit"])

    if len(packet.text) > budget:
        raise _tag_error(
            ValueError(
                f"Đầu vào đề xuất kế hoạch vượt trần {budget:,} ký tự (hiện {len(packet.text):,})."
            ),
            "er_input_over_budget",
            {"step": "Chia chặng", "k": len(packet.text), "budget": budget},
        )
    return packet


def build_plan_unit_prompt(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    preset: dict[str, Any],
) -> str:
    """Dựng đầu vào hoàn chỉnh theo bản 2 cho vai plan_unit."""
    return build_plan_unit_packet(connection, plot_unit_id, preset).text


def check_plan_unit(data: Any, task: str) -> list[dict[str, str]]:
    """Kiểm tra khuôn JSON AI trả cho vai plan_unit (mã lỗi PU1)."""
    if task not in ("split_arc", "split_act"):
        raise ValueError(f"Việc không hợp lệ: '{task}'.")

    errors: list[dict[str, str]] = []
    if not isinstance(data, dict):
        return [{"code": "PU1", "message": "Kết quả AI phải là một đối tượng JSON."}]

    from app.pipeline.json_normalize import filter_allowed_keys

    schema = (
        PLAN_UNIT_SPLIT_ARC_JSON_SCHEMA
        if task == "split_arc"
        else PLAN_UNIT_SPLIT_ACT_JSON_SCHEMA
    )
    data = filter_allowed_keys(data, schema)

    if task == "split_arc":
        for req_key in PLAN_UNIT_SPLIT_ARC_REQUIRED_TOP_KEYS:
            if req_key not in data:
                errors.append(
                    {"code": "PU1", "message": f"Thiếu trường '{req_key}'."}
                )
        acts = data.get("acts")
        if "acts" in data and (not isinstance(acts, list) or len(acts) == 0):
            errors.append(
                {"code": "PU1", "message": "Trường 'acts' phải là danh sách không rỗng."}
            )
        elif isinstance(acts, list) and len(acts) > 0:
            for idx, act_item in enumerate(acts, start=1):
                if not isinstance(act_item, dict):
                    errors.append(
                        {"code": "PU1", "message": f"Hồi thứ {idx} trong 'acts' phải là đối tượng."}
                    )
                    continue
                title = act_item.get("title")
                if not isinstance(title, str) or not _to_nfc(title).strip():
                    errors.append(
                        {"code": "PU1", "message": f"Hồi thứ {idx} thiếu tên ('title') khác trống."}
                    )
                stages = act_item.get("stages")
                if not isinstance(stages, list) or any(not isinstance(s, str) for s in stages):
                    errors.append(
                        {"code": "PU1", "message": f"Hồi thứ {idx}: 'stages' phải là danh sách chuỗi."}
                    )
                planned = act_item.get("planned_chapters")
                if planned is not None and (not _is_int(planned) or planned < 1):
                    errors.append(
                        {
                            "code": "PU1",
                            "message": f"Hồi thứ {idx}: 'planned_chapters' phải là số nguyên >= 1 hoặc null.",
                        }
                    )
                if "cast" in act_item and act_item["cast"] is not None and not isinstance(act_item["cast"], dict):
                    errors.append(
                        {"code": "PU1", "message": f"Hồi thứ {idx}: 'cast' phải là đối tượng."}
                    )
                if (
                    "hidden_threads" in act_item
                    and act_item["hidden_threads"] is not None
                    and not isinstance(act_item["hidden_threads"], list)
                ):
                    errors.append(
                        {"code": "PU1", "message": f"Hồi thứ {idx}: 'hidden_threads' phải là danh sách."}
                    )

        if (
            "close_in_this_arc" in data
            and data["close_in_this_arc"] is not None
            and not isinstance(data["close_in_this_arc"], dict)
        ):
            errors.append(
                {"code": "PU1", "message": "Trường 'close_in_this_arc' phải là đối tượng."}
            )
    else:
        for req_key in PLAN_UNIT_SPLIT_ACT_REQUIRED_TOP_KEYS:
            if req_key not in data:
                errors.append(
                    {"code": "PU1", "message": f"Thiếu trường '{req_key}'."}
                )
        stages = data.get("stages")
        if "stages" in data and (
            not isinstance(stages, list)
            or len(stages) == 0
            or any(not isinstance(s, str) for s in stages)
        ):
            errors.append(
                {"code": "PU1", "message": "Trường 'stages' phải là danh sách chuỗi không rỗng."}
            )
        if "turn_stage" in data and data["turn_stage"] is not None and not _is_int(data["turn_stage"]):
            errors.append(
                {"code": "PU1", "message": "Trường 'turn_stage' phải là số nguyên hoặc null."}
            )
        if "cast" in data and data["cast"] is not None and not isinstance(data["cast"], dict):
            errors.append({"code": "PU1", "message": "Trường 'cast' phải là đối tượng."})
        if (
            "hidden_threads" in data
            and data["hidden_threads"] is not None
            and not isinstance(data["hidden_threads"], list)
        ):
            errors.append(
                {"code": "PU1", "message": "Trường 'hidden_threads' phải là danh sách."}
            )
        if (
            "no_longer_fits" in data
            and data["no_longer_fits"] is not None
            and not isinstance(data["no_longer_fits"], list)
        ):
            errors.append(
                {"code": "PU1", "message": "Trường 'no_longer_fits' phải là danh sách."}
            )
        if (
            "act_revise" in data
            and data["act_revise"] is not None
            and not isinstance(data["act_revise"], list)
        ):
            errors.append(
                {"code": "PU1", "message": "Trường 'act_revise' phải là danh sách."}
            )

    return errors


def _filter_cast(raw_cast: Any, valid_char_ids: set[int]) -> dict[str, list[int]]:
    deduped: dict[str, list[int]] = {k: [] for k in _CAST_KEYS}
    if isinstance(raw_cast, dict):
        for role_key in _CAST_KEYS:
            raw_list = raw_cast.get(role_key)
            if not isinstance(raw_list, list):
                continue
            seen: set[int] = set()
            for item in raw_list:
                cid = _parse_prefixed_int_id(item, "C")
                if cid is not None and cid in valid_char_ids and cid not in seen:
                    seen.add(cid)
                    deduped[role_key].append(cid)

    in_focus = set(deduped["focus"])
    in_may = set(deduped["may_appear"])
    in_absent = set(deduped["absent"])
    multi = (in_focus & in_may) | (in_focus & in_absent) | (in_may & in_absent)

    final_focus = [cid for cid in deduped["focus"] if cid not in multi]
    final_absent = [cid for cid in deduped["absent"] if cid not in multi]
    final_may = list(deduped["may_appear"])
    may_seen = set(final_may)
    for cid in deduped["focus"] + deduped["absent"]:
        if cid in multi and cid not in may_seen:
            final_may.append(cid)
            may_seen.add(cid)

    return {"focus": final_focus, "may_appear": final_may, "absent": final_absent}


def _normalize_seed_ref(
    raw_ref: Any,
    open_debt_ids: set[int],
    open_thread_ids: set[int],
    valid_fact_ids: set[int],
    valid_char_ids: set[int],
    valid_chapter_numbers: set[int],
) -> str | None:
    if not isinstance(raw_ref, str):
        return None
    compact = re.sub(r"\s+", "", _to_nfc(raw_ref))
    if not compact:
        return None
    m_id = re.fullmatch(r"([DTFC])-([1-9][0-9]*)", compact, flags=re.IGNORECASE)
    if m_id is not None:
        prefix = m_id.group(1).upper()
        num = int(m_id.group(2))
        if prefix == "D" and num in open_debt_ids:
            return f"D-{num}"
        if prefix == "T" and num in open_thread_ids:
            return f"T-{num}"
        if prefix == "F" and num in valid_fact_ids:
            return f"F-{num}"
        if prefix == "C" and num in valid_char_ids:
            return f"C-{num}"
        return None
    m_ch = re.fullmatch(r"(?:ch|chương)([1-9][0-9]*)", compact, flags=re.IGNORECASE)
    if m_ch is not None:
        ch_num = int(m_ch.group(1))
        if ch_num in valid_chapter_numbers:
            return f"ch{ch_num}"
    return None


def _filter_hidden_threads(
    raw_threads: Any,
    open_debt_ids: set[int],
    open_thread_ids: set[int],
    valid_fact_ids: set[int],
    valid_char_ids: set[int],
    valid_chapter_numbers: set[int],
) -> tuple[list[dict[str, Any]], int]:
    if not isinstance(raw_threads, list):
        return [], 0
    result: list[dict[str, Any]] = []
    dropped_count = 0
    for ht in raw_threads:
        if not isinstance(ht, dict):
            dropped_count += 1
            continue
        from app.pipeline.json_normalize import normalize_enum_value

        category = normalize_enum_value(
            ht.get("category"),
            _VALID_HIDDEN_THREAD_CATEGORIES,
            field_key="hidden_thread_category",
        )
        if category is None:
            dropped_count += 1
            continue

        raw_twist = ht.get("twist")
        if raw_twist is None:
            twist_out: dict[str, str] | None = None
        elif isinstance(raw_twist, dict):
            twist_parsed = {k: _clean_str(raw_twist.get(k)) for k in _TWIST_KEYS}
            if all(twist_parsed.values()):
                twist_out = twist_parsed
            else:
                dropped_count += 1
                continue
        else:
            dropped_count += 1
            continue

        debt_id = _parse_prefixed_int_id(ht.get("debt"), "D")
        if debt_id not in open_debt_ids:
            debt_id = None

        raw_seed = ht.get("seed")
        seed_out: dict[str, str] | None = None
        if isinstance(raw_seed, dict):
            seed_detail = _clean_str(raw_seed.get("detail"))
            seed_ref = _normalize_seed_ref(
                raw_seed.get("ref"),
                open_debt_ids,
                open_thread_ids,
                valid_fact_ids,
                valid_char_ids,
                valid_chapter_numbers,
            )
            if seed_detail and seed_ref is not None:
                seed_out = {"ref": seed_ref, "detail": seed_detail}

        label = _clean_str(ht.get("label"))
        content = _clean_str(ht.get("content"))
        if debt_id is None and (not label or not content or seed_out is None):
            dropped_count += 1
            continue

        raw_action = normalize_enum_value(
            ht.get("action"), ("open", "resolve"), field_key="hidden_thread_action"
        )
        action = raw_action if raw_action is not None else "open"
        result.append(
            {
                "debt": debt_id,
                "label": label,
                "content": content,
                "action": action,
                "category": category,
                "seed": seed_out,
                "twist": twist_out,
                "state": "pending",
            }
        )
    return result, dropped_count


def _filter_no_longer_fits(
    raw_items: Any,
    act_major_debt_ids: set[int],
) -> tuple[list[dict[str, Any]], int]:
    if not isinstance(raw_items, list):
        return [], 0
    result: list[dict[str, Any]] = []
    seen_debts: set[int] = set()
    dropped_count = 0
    for item in raw_items:
        if not isinstance(item, dict):
            dropped_count += 1
            continue
        debt_id = _parse_prefixed_int_id(item.get("debt"), "D")
        reason = _clean_str(item.get("reason"))
        if (
            debt_id is None
            or debt_id not in act_major_debt_ids
            or not reason
            or debt_id in seen_debts
        ):
            dropped_count += 1
            continue
        seen_debts.add(debt_id)
        result.append({"debt": debt_id, "reason": reason, "state": "pending"})
    return result, dropped_count


def _filter_act_revise(raw_items: Any) -> tuple[list[dict[str, Any]], int]:
    if not isinstance(raw_items, list):
        return [], 0
    result: list[dict[str, Any]] = []
    dropped_count = 0
    for item in raw_items:
        if not isinstance(item, dict):
            dropped_count += 1
            continue
        field = _clean_str(item.get("field"))
        val_str = _clean_str(item.get("value"))
        reason = _clean_str(item.get("reason"))
        source = _clean_str(item.get("source"))
        if (
            field not in _VALID_ACT_REVISE_FIELDS
            or not val_str
            or not reason
            or not source
        ):
            dropped_count += 1
            continue
        result.append(
            {
                "field": field,
                "value": val_str,
                "reason": reason,
                "source": source,
                "state": "pending",
            }
        )
    return result, dropped_count


def _filter_plan_unit_output(
    connection: sqlite3.Connection,
    book_id: int,
    task: str,
    data: dict[str, Any],
    plot_unit_id: int | None = None,
) -> dict[str, Any]:
    from app.pipeline.json_normalize import filter_allowed_keys

    schema = (
        PLAN_UNIT_SPLIT_ARC_JSON_SCHEMA
        if task == "split_arc"
        else PLAN_UNIT_SPLIT_ACT_JSON_SCHEMA
    )
    data = filter_allowed_keys(data, schema)
    valid_char_ids = {int(c["id"]) for c in list_characters(connection, book_id)}
    open_thread_ids = {
        int(pt["id"])
        for pt in list_plot_threads(connection, book_id)
        if pt.get("status") in ("planned", "active")
    }
    open_debt_ids = {
        int(fs["id"])
        for fs in list_foreshadows(connection, book_id)
        if fs.get("status") in ("open", "partially")
    }
    valid_fact_ids = {
        int(sf["id"]) for sf in list_story_facts(connection, book_id, include_deleted=False)
    }
    valid_chapter_numbers = {
        int(ch["number"])
        for ch in list_chapters(connection, book_id)
        if ch.get("current_chapter_version_id") is not None
    }
    invalid_item_count = 0

    if task == "split_arc":
        acts_out: list[dict[str, Any]] = []
        for act in data.get("acts") or []:
            if not isinstance(act, dict):
                continue
            raw_pc = act.get("planned_chapters")
            planned = raw_pc if _is_int(raw_pc) and raw_pc >= 1 else None
            stages = [s for s in (_clean_str(x) for x in (act.get("stages") or [])) if s]
            hts, ht_dropped = _filter_hidden_threads(
                act.get("hidden_threads"),
                open_debt_ids,
                open_thread_ids,
                valid_fact_ids,
                valid_char_ids,
                valid_chapter_numbers,
            )
            invalid_item_count += ht_dropped
            acts_out.append(
                {
                    "title": _clean_str(act.get("title")),
                    "purpose": _clean_str(act.get("purpose")),
                    "end_state": _clean_str(act.get("end_state")),
                    "turn": _clean_str(act.get("turn")),
                    "planned_chapters": planned,
                    "stages": stages,
                    "cast": _filter_cast(act.get("cast"), valid_char_ids),
                    "hidden_threads": hts,
                    "state": "pending",
                }
            )

        raw_close = data.get("close_in_this_arc")
        close_threads: list[int] = []
        close_debts: list[int] = []
        if isinstance(raw_close, dict):
            seen_t: set[int] = set()
            for item in raw_close.get("threads") or []:
                tid = _parse_prefixed_int_id(item, "T")
                if tid is not None and tid in open_thread_ids and tid not in seen_t:
                    seen_t.add(tid)
                    close_threads.append(tid)
            seen_d: set[int] = set()
            for item in raw_close.get("debts") or []:
                did = _parse_prefixed_int_id(item, "D")
                if did is not None and did in open_debt_ids and did not in seen_d:
                    seen_d.add(did)
                    close_debts.append(did)

        return {
            "task": "split_arc",
            "created_at": _utc_now_iso(),
            "invalid_item_count": invalid_item_count,
            "acts": acts_out,
            "close_in_this_arc": {"threads": close_threads, "debts": close_debts},
        }

    stages = [s for s in (_clean_str(x) for x in (data.get("stages") or [])) if s]
    raw_ts = data.get("turn_stage")
    turn_stage = (
        int(raw_ts)
        if _is_int(raw_ts) and 2 <= raw_ts <= len(stages)
        else None
    )
    cast_filtered = _filter_cast(data.get("cast"), valid_char_ids)
    hidden_threads, ht_dropped = _filter_hidden_threads(
        data.get("hidden_threads"),
        open_debt_ids,
        open_thread_ids,
        valid_fact_ids,
        valid_char_ids,
        valid_chapter_numbers,
    )
    invalid_item_count += ht_dropped

    act_major_debt_ids = (
        {
            int(fs["id"])
            for fs, _ in _collect_act_major_debts(
                connection, book_id, int(plot_unit_id)
            )
        }
        if plot_unit_id is not None
        else set()
    )
    no_longer_fits, nlf_dropped = _filter_no_longer_fits(
        data.get("no_longer_fits"), act_major_debt_ids
    )
    invalid_item_count += nlf_dropped

    act_revise, ar_dropped = _filter_act_revise(data.get("act_revise"))
    invalid_item_count += ar_dropped

    return {
        "task": "split_act",
        "created_at": _utc_now_iso(),
        "invalid_item_count": invalid_item_count,
        "stages": {
            "stages": stages,
            "turn_stage": turn_stage,
            "state": "pending",
        },
        "cast": {
            **cast_filtered,
            "state": "pending",
        },
        "hidden_threads": hidden_threads,
        "no_longer_fits": no_longer_fits,
        "act_revise": act_revise,
    }


def _save_last_plan_suggestion(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    payload: dict[str, Any],
) -> None:
    connection.execute(
        "UPDATE plot_unit SET last_plan_suggestion_json = ? WHERE id = ?",
        (json.dumps(payload, ensure_ascii=False), plot_unit_id),
    )
    connection.commit()


def suggest_plot_unit_plan(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    *,
    stop_event: threading.Event | None = None,
    save: Callable[[Callable[[], dict[str, Any]]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Gọi AI đề xuất chia hồi cho arc hoặc chia chặng cho hồi, lọc và lưu bản gần nhất.

    save bọc quanh lúc ghi, để nơi gọi chặn được khi tác giả vừa bấm Dừng.
    """
    unit = _get_plot_unit_row(connection, plot_unit_id)
    if unit["status"] == "closed":
        raise _tag_error(ValueError("Arc / hồi đã đóng, không đề xuất được."), "ah_plan_closed")

    book_id = int(unit["book_id"])
    task = "split_arc" if unit["level"] == "arc" else "split_act"
    preset = get_effective_preset(connection, book_id)

    packet = build_plan_unit_packet(connection, plot_unit_id, preset)
    _, ver = load_prompt_file("plan_unit.md")

    res = call_role_json(
        connection,
        "plan_unit",
        packet.messages,
        preset,
        check=lambda data: check_plan_unit(data, task),
        retry_prompt=None,
        writing_run_id=None,
        prompt_version={"plan_unit.md": ver},
        config=config,
        transport=transport,
        book_id=book_id,
        packet_log=packet.packet_log,
        stop_event=stop_event,
    )

    if res["result"] == "fell_back" or not isinstance(res.get("data"), dict):
        raise _tag_error(
            _PlanUnitAIError(
                "AI trả đề xuất sai khuôn hai lần, chưa ghi gì. Thử lại sau."
            ),
            "er_ai_shape_twice",
            {"task": "Chia chặng"},
        )

    filtered = _filter_plan_unit_output(
        connection, book_id, task, res["data"], plot_unit_id=plot_unit_id
    )

    def write() -> dict[str, Any]:
        _save_last_plan_suggestion(connection, plot_unit_id, filtered)
        return filtered

    return save(write) if save else write()


def get_last_plan_suggestion(
    connection: sqlite3.Connection,
    plot_unit_id: int,
) -> dict[str, Any] | None:
    """Đọc đề xuất gần nhất đã lưu của arc / hồi; trả None nếu chưa có."""
    unit = _get_plot_unit_row(connection, plot_unit_id)
    raw = unit.get("last_plan_suggestion_json")
    if not raw:
        return None
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, dict) else None


def _resolve_plan_item_target(
    payload: dict[str, Any],
    item: Any,
) -> tuple[str, dict[str, Any]]:
    if not isinstance(item, dict):
        raise ValueError("Mục đề xuất không hợp lệ.")
    kind = item.get("kind")
    task = payload.get("task")

    if task == "split_arc":
        if kind == "act":
            idx = item.get("index")
            acts = payload.get("acts")
            if not _is_int(idx) or not isinstance(acts, list) or not (0 <= idx < len(acts)):
                raise _tag_error(ValueError("Mục hồi không tồn tại trong đề xuất."), "er_stale_page")
            return "act", acts[idx]
        if kind == "hidden_thread":
            act_idx = item.get("act_index")
            idx = item.get("index")
            acts = payload.get("acts")
            if (
                not _is_int(act_idx)
                or not isinstance(acts, list)
                or not (0 <= act_idx < len(acts))
            ):
                raise _tag_error(ValueError("Mục mạch ngầm không tồn tại trong đề xuất."), "er_stale_page")
            hts = acts[act_idx].get("hidden_threads")
            if not _is_int(idx) or not isinstance(hts, list) or not (0 <= idx < len(hts)):
                raise _tag_error(ValueError("Mục mạch ngầm không tồn tại trong đề xuất."), "er_stale_page")
            return "hidden_thread", hts[idx]
        raise _tag_error(ValueError("Loại mục không khớp với đề xuất của arc."), "er_stale_page")

    if task == "split_act":
        if kind == "stages":
            target = payload.get("stages")
            if not isinstance(target, dict):
                raise _tag_error(ValueError("Mục chặng không tồn tại trong đề xuất."), "er_stale_page")
            return "stages", target
        if kind == "cast":
            target = payload.get("cast")
            if not isinstance(target, dict):
                raise _tag_error(ValueError("Mục danh sách vai không tồn tại trong đề xuất."), "er_stale_page")
            return "cast", target
        if kind == "hidden_thread":
            idx = item.get("index")
            hts = payload.get("hidden_threads")
            if not _is_int(idx) or not isinstance(hts, list) or not (0 <= idx < len(hts)):
                raise _tag_error(ValueError("Mục mạch ngầm không tồn tại trong đề xuất."), "er_stale_page")
            return "hidden_thread", hts[idx]
        if kind == "no_longer_fits":
            idx = item.get("index")
            nlfs = payload.get("no_longer_fits")
            if not _is_int(idx) or not isinstance(nlfs, list) or not (0 <= idx < len(nlfs)):
                raise _tag_error(ValueError("Mục không còn hợp không tồn tại trong đề xuất."), "er_stale_page")
            return "no_longer_fits", nlfs[idx]
        if kind == "act_revise":
            idx = item.get("index")
            revs = payload.get("act_revise")
            if not _is_int(idx) or not isinstance(revs, list) or not (0 <= idx < len(revs)):
                raise _tag_error(ValueError("Mục đề xuất sửa hồi không tồn tại trong đề xuất."), "er_stale_page")
            return "act_revise", revs[idx]
        raise _tag_error(ValueError("Loại mục không khớp với đề xuất của hồi."), "er_stale_page")

    raise ValueError("Đề xuất không hợp lệ.")


def _parse_cast_dict_from_value(
    raw_cast: Any,
    fallback_cast: dict[str, Any],
) -> dict[str, list[int]]:
    source = raw_cast if isinstance(raw_cast, dict) else fallback_cast
    out: dict[str, list[int]] = {}
    for role_key in _CAST_KEYS:
        raw_list = source.get(role_key) if role_key in source else fallback_cast.get(role_key, [])
        if not isinstance(raw_list, list):
            raise ValueError(f"Danh sách '{role_key}' trong cast phải là mảng.")
        parsed_ids: list[int] = []
        for x in raw_list:
            cid = _parse_prefixed_int_id(x, "C")
            if cid is None:
                raise ValueError("Id nhân vật trong danh sách vai phải là số nguyên.")
            parsed_ids.append(cid)
        out[role_key] = parsed_ids
    return out


def dismiss_plan_item(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    item: dict[str, Any],
) -> dict[str, Any]:
    """Đánh dấu bỏ qua một mục trong bản đề xuất lưu của arc / hồi."""
    payload = get_last_plan_suggestion(connection, plot_unit_id)
    if payload is None:
        raise _tag_error(ValueError("Mục này đã nhận hoặc đã bỏ qua."), "er_already_handled")
    _, target = _resolve_plan_item_target(payload, item)
    if target.get("state") != "pending":
        raise _tag_error(ValueError("Mục này đã nhận hoặc đã bỏ qua."), "er_already_handled")

    target["state"] = "dismissed"
    _save_last_plan_suggestion(connection, plot_unit_id, payload)
    return payload


def _build_hidden_thread_payoff_lines(target: dict[str, Any]) -> list[str]:
    """Dựng các dòng gốc và twist theo thứ tự chuẩn để ghép vào lời giải dự kiến."""
    lines: list[str] = []
    seed_obj = target.get("seed")
    if isinstance(seed_obj, dict):
        seed_ref = _clean_str(seed_obj.get("ref"))
        seed_detail = _clean_str(seed_obj.get("detail"))
        lines.append(f"Gốc: {seed_ref} — {seed_detail}")

    twist_obj = target.get("twist")
    if isinstance(twist_obj, dict):
        for key, label_vi in _TWIST_PAYOFF_LABELS:
            lines.append(f"{label_vi}: {_clean_str(twist_obj.get(key))}")
    return lines


def _merge_payoff_plan(existing_payoff: str, new_payoff_text: str) -> str:
    """Ghép chữ mới vào sau lời giải dự kiến đang có và kiểm tra trần 2.000 ký tự."""
    merged = f"{existing_payoff}\n{new_payoff_text}" if existing_payoff else new_payoff_text
    merged = _to_nfc(merged).strip()
    if len(merged) > 2000:
        raise _tag_error(
            ValueError(
                "Lời giải dự kiến sau khi ghép gốc và twist vượt 2.000 ký tự; rút gọn ô này ở màn Phục bút rồi nhận lại."
            ),
            "ah_prop_solution_long",
        )
    return merged


def accept_plan_item(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    item: dict[str, Any],
    value: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Nhận một mục đề xuất (với giá trị tác giả sửa nếu có), ghi vào sổ và đổi state = accepted."""
    unit = _get_plot_unit_row(connection, plot_unit_id)
    book_id = int(unit["book_id"])

    payload = get_last_plan_suggestion(connection, plot_unit_id)
    if payload is None:
        raise _tag_error(ValueError("Mục này đã nhận hoặc đã bỏ qua."), "er_already_handled")
    kind, target = _resolve_plan_item_target(payload, item)
    if target.get("state") != "pending":
        raise _tag_error(ValueError("Mục này đã nhận hoặc đã bỏ qua."), "er_already_handled")

    if value is not None and not isinstance(value, dict):
        raise ValueError("Giá trị sửa phải là đối tượng JSON.")
    val = value if isinstance(value, dict) else {}

    created: dict[str, Any] | None = None

    if kind == "act":
        title = val["title"] if "title" in val else target.get("title", "")
        purpose = val["purpose"] if "purpose" in val else target.get("purpose", "")
        end_state = val["end_state"] if "end_state" in val else target.get("end_state", "")
        turn = val["turn"] if "turn" in val else target.get("turn", "")
        planned = (
            val["planned_chapters"]
            if "planned_chapters" in val
            else target.get("planned_chapters")
        )
        raw_stages = val["stages"] if "stages" in val else target.get("stages", [])
        if isinstance(raw_stages, str):
            stage_lines = [s.strip() for s in _to_nfc(raw_stages).splitlines() if s.strip()]
            stage_notes = "\n".join(stage_lines)
        elif isinstance(raw_stages, list):
            stage_lines = [
                _clean_str(s) for s in raw_stages if isinstance(s, str) and _clean_str(s)
            ]
            stage_notes = "\n".join(stage_lines)
        else:
            raise ValueError("Danh sách chặng của hồi không hợp lệ.")

        cast_dict = _parse_cast_dict_from_value(
            val.get("cast") if "cast" in val else None,
            target.get("cast") or {},
        )
        created = create_plot_unit(
            connection,
            book_id,
            {
                "level": "act",
                "parent_id": plot_unit_id,
                "title": title,
                "purpose": purpose,
                "end_state": end_state,
                "turn": turn,
                "planned_chapters": planned,
                "stage_notes": stage_notes,
                "cast_json": cast_dict,
            },
        )
        target["created_plot_unit_id"] = int(created["id"])
    elif kind == "hidden_thread":
        if payload.get("task") == "split_arc":
            parent_act = payload["acts"][int(item["act_index"])]
            created_act_id = parent_act.get("created_plot_unit_id")
            if parent_act.get("state") != "accepted" or not _is_int(created_act_id):
                raise _tag_error(
                    ValueError("Nhận hồi này trước rồi mới nhận mạch ngầm của nó."),
                    "ah_prop_need_act_first",
                )
            planned_unit_id = int(created_act_id)
        else:
            planned_unit_id = plot_unit_id

        payoff_lines = _build_hidden_thread_payoff_lines(target)
        new_payoff_text = "\n".join(payoff_lines) if payoff_lines else None

        debt_raw = val["debt"] if "debt" in val else target.get("debt")
        if debt_raw is not None:
            debt_id = _parse_prefixed_int_id(debt_raw, "D")
            if debt_id is None:
                raise ValueError("Mã nợ truyện không hợp lệ.")
            open_debts = {
                int(fs["id"]): fs
                for fs in list_foreshadows(connection, book_id)
                if fs.get("status") in ("open", "partially")
            }
            existing_fs = open_debts.get(debt_id)
            if existing_fs is None:
                raise _tag_error(ValueError("Nợ truyện này không còn mở."), "ah_prop_debt_closed")
            updates: dict[str, Any] = {}
            if new_payoff_text is not None:
                updates["payoff_plan"] = _merge_payoff_plan(
                    _clean_str(existing_fs.get("payoff_plan")),
                    new_payoff_text,
                )
            if existing_fs.get("weight") == "minor":
                updates["weight"] = "major"
            if updates:
                created = update_foreshadow(connection, debt_id, updates)
            else:
                created = existing_fs
            target_debt_id = debt_id
        else:
            label = _clean_str(val["label"] if "label" in val else target.get("label"))
            content = _clean_str(
                val["content"] if "content" in val else target.get("content")
            )
            if not content:
                raise _tag_error(
                    ValueError("Nội dung mạch ngầm không được để trống."),
                    "ah_prop_content_empty",
                )
            create_fields: dict[str, Any] = {
                "label": label,
                "content": content,
                "weight": "major",
            }
            if new_payoff_text is not None:
                create_fields["payoff_plan"] = _merge_payoff_plan("", new_payoff_text)
            created = create_foreshadow(connection, book_id, create_fields)
            target_debt_id = int(created["id"])

        connection.execute(
            "UPDATE foreshadow SET planned_plot_unit_id = ? WHERE id = ?",
            (planned_unit_id, target_debt_id),
        )
    elif kind == "no_longer_fits":
        debt_id = _parse_prefixed_int_id(target.get("debt"), "D")
        if debt_id is None:
            raise ValueError("Mã nợ truyện không hợp lệ.")
        open_debts = {
            int(fs["id"]): fs
            for fs in list_foreshadows(connection, book_id)
            if fs.get("status") in ("open", "partially")
        }
        if debt_id not in open_debts:
            raise _tag_error(ValueError("Nợ truyện này không còn mở."), "ah_prop_debt_closed")
        created = update_foreshadow(connection, debt_id, {"status": "dropped"})
    elif kind == "act_revise":
        field = _clean_str(target.get("field"))
        if field not in _VALID_ACT_REVISE_FIELDS:
            raise ValueError("Trường sửa hồi không hợp lệ.")
        if "value" in val and val["value"] is not None:
            new_val = _clean_str(val["value"])
        elif field in val and val[field] is not None:
            new_val = _clean_str(val[field])
        else:
            new_val = _clean_str(target.get("value"))
        if not new_val:
            raise _tag_error(
                ValueError("Nội dung sửa hồi không được để trống."),
                "ah_prop_revise_empty",
            )
        created = update_plot_unit(connection, plot_unit_id, {field: new_val})
    elif kind == "stages":
        raw_stages = val["stages"] if "stages" in val else target.get("stages", [])
        if isinstance(raw_stages, str):
            stage_lines = [s.strip() for s in _to_nfc(raw_stages).splitlines() if s.strip()]
        elif isinstance(raw_stages, list):
            stage_lines = [
                _clean_str(s) for s in raw_stages if isinstance(s, str) and _clean_str(s)
            ]
        else:
            raise ValueError("Danh sách chặng phải là mảng chuỗi.")
        if not stage_lines:
            raise _tag_error(
                ValueError("Danh sách chặng không được để trống."),
                "ah_prop_stages_empty",
            )
        raw_ts = val["turn_stage"] if "turn_stage" in val else target.get("turn_stage")
        if raw_ts is not None and _is_int(raw_ts) and 1 <= raw_ts <= len(stage_lines):
            if not stage_lines[raw_ts - 1].endswith(" (điểm ngoặt)"):
                stage_lines[raw_ts - 1] = f"{stage_lines[raw_ts - 1]} (điểm ngoặt)"
        created = update_plot_unit(
            connection,
            plot_unit_id,
            {"stage_notes": "\n".join(stage_lines)},
        )
    elif kind == "cast":
        cast_dict = _parse_cast_dict_from_value(val if val else None, target)
        created = update_plot_unit(
            connection,
            plot_unit_id,
            {"cast_json": cast_dict},
        )

    target["state"] = "accepted"
    _save_last_plan_suggestion(connection, plot_unit_id, payload)
    return {**payload, "created": created}
