"""Vai update_state: ghép đầu vào, kiểm U1–U3, áp vào sổ nhân vật, nhật ký đổi sổ và hoàn tác."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from itertools import combinations
import json
import re
import sqlite3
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
)
from app.context_pack.builder import (
    _build_outline_story_facts_block,
    _register_role_builder_groups,
)
from app.pipeline.derive import (
    _derive_after_save_in_tx,
    capture_ledger_snapshot,
    derive_after_save,
)
from app.pipeline.json_normalize import filter_allowed_keys, normalize_enum_value, resolve_entity_id
from app.pipeline.outline import get_chapter_plan
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.pipeline.summarize import normalize_quote
from app.pipeline.writing_step import (
    _parse_json_object,
    _update_gate_results,
    call_role_json,
)

UPDATE_STATE_REQUIRED_TOP_KEYS: tuple[str, ...] = (
    "review",
    "state_changes",
    "relation_changes",
    "goal_changes",
)
UPDATE_STATE_JSON_SCHEMA: dict[str, Any] = {
    "review": None,
    "state_changes": [
        {
            "subject": None,
            "attr_key": None,
            "op": None,
            "row_id": None,
            "new_value": None,
            "when": None,
            "event_ref": None,
            "quote": None,
        }
    ],
    "relation_changes": [{"from": None, "to": None, "note": None, "event_ref": None, "quote": None}],
    "bond_proposals": [
        {
            "a": None,
            "b": None,
            "shared_history": None,
            "a_to_b": {"bond_role": None, "note": None},
            "b_to_a": {"bond_role": None, "note": None},
            "event_ref": None,
            "quote": None,
        }
    ],
    "goal_changes": [
        {"character": None, "goal_id": None, "status": None, "text": None, "event_ref": None, "quote": None}
    ],
    "knowledge": [
        {
            "character": None,
            "fact_id": None,
            "status": None,
            "how": None,
            "told_by": None,
            "via": None,
            "belief_text": None,
            "event_ref": None,
            "quote": None,
        }
    ],
    "thread_updates": [{"thread_id": None, "progress": None, "note": None, "event_ref": None, "quote": None}],
    "debt_updates": [{"debt_id": None, "action": None, "event_ref": None, "quote": None}],
    "new_debts": [
        {"kind": None, "label": None, "holder": None, "note": None, "horizon": None, "event_ref": None, "quote": None}
    ],
    "address_used": [{"speaker": None, "listener": None, "self_term": None, "listener_term": None, "quote": None}],
    "core_change_proposals": [
        {"character": None, "field": None, "from": None, "to": None, "reason": None, "event_refs": None}
    ],
}
_MAX_UPDATE_STATE_REVIEW_CHARS = 1200
_VALID_DEBT_HORIZONS: frozenset[str] = frozenset({"next", "few", "long"})
_AUTHOR_LEDGER_SOURCES: frozenset[str] = frozenset({"manual", "author"})
from app.preset import get_effective_preset, is_switch_on
from app.storage import (
    SaveCheckpointMismatchError,
    get_book,
    get_chapter,
    get_chapter_version,
    get_save_checkpoint,
    replace_findings,
    upsert_save_checkpoint,
)
from app.storage.library import _purge_chapter_in_tx
from app.world import (
    address_terms_at,
    format_story_day,
    get_setting_profile,
    list_character_goals,
    list_characters,
    list_plot_units,
    list_relations,
    list_state_rows,
    load_character_card_schema,
    refresh_story_event_status,
    strip_entity_ids,
)
from app.world.author_edit import _detach_removed_ids
from app.world.character import _purge_character_in_tx
from app.world.character_knowledge import (
    VALID_KNOWLEDGE_HOWS,
    VALID_KNOWLEDGE_STATUSES,
    VALID_KNOWLEDGE_VIAS,
)
from app.world.foreshadow import (
    VALID_FORESHADOW_KINDS,
    _display_foreshadow_label,
    _purge_foreshadow_in_tx,
    get_foreshadow_health,
    list_foreshadows,
)
from app.world.plot_thread import _purge_plot_thread_in_tx
from app.world.plot_unit import _get_unit_display_title
from app.world.story_fact import _purge_story_fact_in_tx
from app.world.foreshadow_event import (
    VALID_PAYOFF_MODES,
    VALID_PLANT_MODES,
    _PAYOFF_SIDE_ACTIONS,
    _PLANT_SIDE_ACTIONS,
)
from app.world.ledger_change import (
    _insert_ledger_change_in_tx as _world_insert_ledger_change_in_tx,
)

_CHAR_ID_RE = re.compile(r"^C-([1-9][0-9]*)$")
_STATE_ID_RE = re.compile(r"^S-([1-9][0-9]*)$")
_GOAL_ID_RE = re.compile(r"^G-([1-9][0-9]*)$")
_THREAD_ID_RE = re.compile(r"^T-([1-9][0-9]*)$")
_DEBT_ID_RE = re.compile(r"^D-([1-9][0-9]*)$")
_FACT_ID_RE = re.compile(r"^F-([1-9][0-9]*)$")

_SINGLE_STATE_ATTR_KEYS: frozenset[str] = frozenset(
    {"location", "body", "mood", "preoccupation", "role", "appearance"}
)
_MULTI_STATE_ATTR_KEYS: frozenset[str] = frozenset(
    {"possession", "habit", "skill", "world_knowhow", "other"}
)
_VALID_STATE_ATTR_KEYS: frozenset[str] = _SINGLE_STATE_ATTR_KEYS | _MULTI_STATE_ATTR_KEYS
_VALID_STATE_OPS: frozenset[str] = frozenset({"set", "add", "remove"})
_WHEN_APPLICABLE_ATTR_KEYS: frozenset[str] = frozenset({"location", "body"})
_VALID_STATE_WHEN_VALUES: frozenset[str] = frozenset(
    {"now", "past", "dream", "plan", "told"}
)
_STATE_WHEN_LABELS_VI: dict[str, str] = {
    "past": "hồi tưởng (past)",
    "dream": "giấc mơ (dream)",
    "plan": "dự định / bàn tính (plan)",
    "told": "lời kể lại (told)",
}
_VALID_GOAL_CHANGE_STATUSES: frozenset[str] = frozenset(
    {"new", "achieved", "failed", "abandoned"}
)
_OPTIONAL_LIST_KEYS: tuple[str, ...] = (
    "bond_proposals",
    "knowledge",
    "thread_updates",
    "debt_updates",
    "new_debts",
    "address_used",
    "core_change_proposals",
)

_STATE_ROW_COLUMNS = (
    "id, book_id, subject_character_id, attr_key, value, quote, valid_from_day, "
    "valid_to_day, from_chapter_number, to_chapter_number, from_story_event_id, "
    "pinned, last_used_chapter_number, source, created_at"
)
_RELATION_COLUMNS = (
    "id, book_id, from_character_id, to_character_id, bond_role, note, "
    "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
    "from_story_event_id, source, created_at"
)
_GOAL_COLUMNS = (
    "id, character_id, content, status, opened_chapter_number, "
    "closed_chapter_number, plot_thread_id, from_story_event_id, source, created_at"
)
_ADDRESS_TERM_COLUMNS = (
    "id, book_id, speaker_character_id, listener_character_id, "
    "self_term, listener_term, valid_from_day, valid_to_day, "
    "from_chapter_number, to_chapter_number, change_reason, source, "
    "self_term_variants, listener_term_variants, usage_note"
)
_LEDGER_CHANGE_COLUMNS = (
    "id, chapter_version_id, target_table, target_id, action, "
    "before_json, after_json, undone, origin, created_at"
)
_CHARACTER_KNOWLEDGE_COLUMNS = (
    "id, character_id, story_fact_id, status, belief_text, how, since_day, "
    "source_story_event_id, told_by_character_id, via, source, created_at, updated_at"
)
_PLOT_THREAD_COLUMNS = (
    "id, book_id, parent_id, title, content, status, position, "
    "deleted, deleted_with_parent, question, level, stakes, "
    "opened_chapter_number, closed_chapter_number, last_progress_chapter_number, source"
)
_FORESHADOW_COLUMNS = (
    "id, book_id, content, status, planted_chapter_number, "
    "resolved_chapter_number, kind, label, weight, holder_character_id, "
    "payoff_plan, key_terms, earliest_chapter_number, after_plot_unit_id, "
    "due_by_chapter_number, remind_every, long_running, nurture_min_plants, "
    "nurture_min_chapters, story_fact_id, source, deleted"
)
_FORESHADOW_EVENT_COLUMNS = (
    "id, foreshadow_id, chapter_id, chapter_version_id, action, quote, "
    "source, plant_mode, payoff_mode, created_at"
)
_CHARACTER_COLUMNS = "id, book_id, name, aliases, tier, core_json, deleted"
_CHARACTER_CORE_VERSION_COLUMNS = (
    "id, character_id, field, value, valid_from_day, change_reason, "
    "evidence_story_event_ids, source, confirmed, chapter_version_id, chapter_id, created_at"
)
_LORE_ENTRY_COLUMNS = (
    "id, book_id, parent_id, title, content, always_include, author_only, "
    "deleted, deleted_with_parent"
)
_PLOT_UNIT_COLUMNS = "id, book_id, parent_id, level, title, status"
_CHARACTER_PAIR_COLUMNS = (
    "id, book_id, first_character_id, second_character_id, "
    "shared_history, source, created_at, updated_at"
)

_SUBSEQUENT_CHANGE_FIELDS: dict[str, tuple[str, ...]] = {
    "state_row": ("value", "valid_to_day", "to_chapter_number"),
    "relation": ("bond_role", "note", "valid_to_day", "to_chapter_number"),
    "character_goal": ("content", "status", "closed_chapter_number"),
    "address_term": ("self_term", "listener_term", "source", "valid_to_day", "to_chapter_number"),
    "character_knowledge": (
        "status",
        "belief_text",
        "how",
        "since_day",
        "source_story_event_id",
        "told_by_character_id",
        "via",
        "source",
    ),
    "plot_thread": (
        "status",
        "opened_chapter_number",
        "closed_chapter_number",
        "last_progress_chapter_number",
    ),
    "foreshadow": ("status", "resolved_chapter_number"),
    "foreshadow_event": ("action", "quote", "source", "plant_mode", "payoff_mode"),
    "character": ("core_json", "aliases", "deleted"),
    "character_core_version": ("value",),
    "lore_entry": (
        "title",
        "content",
        "parent_id",
        "always_include",
        "author_only",
        "deleted",
    ),
    "plot_unit": ("status",),
    "character_pair": ("shared_history",),
}

_INSERT_MISSING_OK_TABLES: frozenset[str] = frozenset(
    {
        "character_core_version",
        "address_term",
        "lore_entry",
        "character_pair",
    }
)

_ERR_ALREADY_UNDONE = "Dòng này đã hoàn tác."
_ERR_CHANGED_LATER = "Sổ đã đổi tiếp ở chương sau, không hoàn tác được dòng này."

_THREAD_LEVEL_LABELS: dict[str, str] = {
    "main": "chính",
    "sub": "phụ",
}

_FORESHADOW_KIND_LABELS: dict[str, str] = {
    "setup": "cài cắm",
    "question": "câu hỏi",
    "consequence": "hậu quả",
}

_FORESHADOW_WEIGHT_LABELS: dict[str, str] = {
    "major": "chính",
    "minor": "phụ",
}

_FORESHADOW_STATUS_LABELS: dict[str, str] = {
    "open": "đang mở",
    "partially": "đã giải một phần",
}

_KNOWLEDGE_STATUS_VI: dict[str, str] = {
    "knows": "biết",
    "suspects": "đang ngờ",
    "believes_false": "tin sai",
}

_VALID_THREAD_PROGRESS: frozenset[str] = frozenset({"advanced", "resolved"})
_VALID_DEBT_UPDATE_ACTIONS: frozenset[str] = frozenset(
    {"hint", "mention", "partial", "payoff", "drop"}
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _norm_id_ref(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return _to_nfc(value).strip()


def _normalize_debt_label(text: str) -> str:
    nfc = _to_nfc(text).casefold()
    cleaned = "".join(
        " " if unicodedata.category(ch).startswith("P") else ch
        for ch in nfc
    )
    return " ".join(cleaned.split())


def _parse_int_id_set(raw: Any) -> set[int]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return set()
    if not isinstance(raw, list):
        return set()
    return {int(x) for x in raw if _is_int(x) and x >= 1}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _is_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _get_summarized_version_or_raise(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    sum_ver_id = chapter.get("summarized_chapter_version_id")
    if sum_ver_id is None:
        raise _tag_error(
            ValueError("Chương chưa có biên niên; hãy lưu lại biên niên trước."),
            "ch_update_need_chron",
            {"n": int(chapter["number"])},
        )
    version = get_chapter_version(connection, int(sum_ver_id))
    if version is None or int(version["chapter_id"]) != int(chapter_id):
        raise _tag_error(
            ValueError("Chương chưa có biên niên; hãy lưu lại biên niên trước."),
            "ch_update_need_chron",
            {"n": int(chapter["number"])},
        )
    return chapter, version


def _get_present_characters_for_version(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_id: int,
    chapter_version_id: int,
) -> list[dict[str, Any]]:
    active_chars = list_characters(connection, book_id, include_deleted=False)
    char_by_id = {int(ch["id"]): ch for ch in active_chars}

    scene_rows = connection.execute(
        "SELECT present_json FROM scene "
        "WHERE chapter_id = ? AND chapter_version_id = ? "
        "ORDER BY scene_index ASC, id ASC",
        (chapter_id, chapter_version_id),
    ).fetchall()

    seen_ids: set[int] = set()
    present_chars: list[dict[str, Any]] = []
    for row in scene_rows:
        try:
            present_list = json.loads(row["present_json"] or "[]")
        except json.JSONDecodeError:
            continue
        if not isinstance(present_list, list):
            continue
        for item in present_list:
            if not isinstance(item, dict):
                continue
            cid = item.get("character_id")
            if not _is_int(cid):
                continue
            cid_int = int(cid)
            if cid_int in seen_ids or cid_int not in char_by_id:
                continue
            seen_ids.add(cid_int)
            present_chars.append(char_by_id[cid_int])
    return present_chars


_UPDATE_STATE_BUILDER_GROUPS: frozenset[str] = frozenset(
    {
        "role_prompt",
        "arc_threads",
        "open_debts",
        "story_facts",
        "present_characters",
        "present_character_cards",
        "present_characters_state",
        "present_dual_cards_state",
        "present_character_goals",
        "address_terms",
        "brief_address_proposals",
        "chapter_outline",
        "chapter_summary_events",
        "chapter_text",
    }
)
_register_role_builder_groups("update_state", _UPDATE_STATE_BUILDER_GROUPS)


def build_update_state_packet(
    connection: sqlite3.Connection,
    chapter_id: int,
    preset: dict[str, Any],
) -> RolePacket:
    """Ráp gói đầu vào có nhãn, ổn định theo sách trước rồi mới tới khối theo chương cho update_state."""
    chapter, version = _get_summarized_version_or_raise(connection, chapter_id)
    book_id = int(chapter["book_id"])
    ver_id = int(version["id"])

    prompt_text, _ = load_prompt_file("update_state.md")
    role_prompt_text = build_role_prompt("update_state", [prompt_text], preset)
    schema = load_character_card_schema()
    tier_labels = {
        key: str(val.get("label") or key)
        for key, val in (schema.get("tiers") or {}).items()
        if isinstance(val, dict)
    }

    present_chars = _get_present_characters_for_version(
        connection, book_id, chapter_id, ver_id
    )
    present_by_id = {int(ch["id"]): ch for ch in present_chars}
    present_id_set = set(present_by_id.keys())

    from app.pipeline.brief import _build_present_core_cards

    # 2. Người có mặt
    if present_chars:
        present_lines = [
            f"- C-{int(ch['id'])} {_to_nfc(ch['name'])} "
            f"(hạng: {tier_labels.get(str(ch.get('tier') or 'support'), 'Phụ')})"
            for ch in present_chars
        ]
    else:
        present_lines = ["(chưa có)"]

    # 2b. Hồ sơ nhân vật có mặt
    present_cards_block = _build_present_core_cards(
        connection,
        chapter_id,
        [int(ch["id"]) for ch in present_chars],
        preset,
        for_update_state=True,
    )

    # 3. Tình trạng hiện tại
    open_states = list_state_rows(connection, book_id, open_only=True)
    state_lines = [
        f"- S-{int(row['id'])} · C-{int(row['subject_character_id'])} "
        f"{_to_nfc(present_by_id[int(row['subject_character_id'])]['name'])} · "
        f"{row['attr_key']}: {_to_nfc(row['value'])}"
        for row in open_states
        if int(row["subject_character_id"]) in present_id_set
    ]
    if not state_lines:
        state_lines = ["(chưa có)"]

    # 4. Quan hệ (thẻ đôi các cặp có mặt; cặp chưa có ghi "chưa có thẻ đôi")
    from app.context_pack.candidates import _fetch_book_character_pairs

    pair_rows = _fetch_book_character_pairs(connection, book_id)
    pair_by_canon: dict[tuple[int, int], dict[str, Any]] = {
        (int(p["first_character_id"]), int(p["second_character_id"])): p
        for p in pair_rows
    }
    open_relations = list_relations(connection, book_id, open_only=True)
    open_rel_by_dir: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for rel in open_relations:
        from_id = int(rel["from_character_id"])
        to_id = int(rel["to_character_id"])
        if from_id in present_id_set and to_id in present_id_set:
            open_rel_by_dir.setdefault((from_id, to_id), []).append(rel)

    shared_label = _to_nfc(
        str(
            (schema.get("relation") or {}).get("shared_history_label")
            or "Điểm xuất phát và lịch sử chung"
        )
    )
    non_extra_present_ids = sorted(
        int(ch["id"])
        for ch in present_chars
        if str(ch.get("tier") or "support") != "extra"
    )
    relation_lines: list[str] = []
    for a_id, b_id in combinations(non_extra_present_ids, 2):
        a_name = _to_nfc(str(present_by_id[a_id]["name"]))
        b_name = _to_nfc(str(present_by_id[b_id]["name"]))
        pair_row = pair_by_canon.get((a_id, b_id))
        if pair_row is not None:
            shared_text = _to_nfc(str(pair_row.get("shared_history") or "")).strip() or "(chưa ghi)"
            relation_lines.append(
                f"- C-{a_id} {a_name} — C-{b_id} {b_name} · {shared_label}: {shared_text}"
            )
        else:
            relation_lines.append(
                f"- C-{a_id} {a_name} — C-{b_id} {b_name}: chưa có thẻ đôi"
            )
        for f_id, t_id in ((a_id, b_id), (b_id, a_id)):
            for rel in open_rel_by_dir.get((f_id, t_id), ()):
                bond_role = _to_nfc(str(rel.get("bond_role") or "")).strip()
                note = _to_nfc(str(rel.get("note") or "")).strip()
                if bond_role and note:
                    relation_lines.append(f"  - C-{f_id} → C-{t_id} [{bond_role}]: {note}")
                elif bond_role:
                    relation_lines.append(f"  - C-{f_id} → C-{t_id} [{bond_role}]")
                elif note:
                    relation_lines.append(f"  - C-{f_id} → C-{t_id}: {note}")
    if not relation_lines:
        relation_lines = ["(chưa có)"]

    # 5. Mục tiêu đang theo đuổi (chỉ hạng main / support)
    goal_lines: list[str] = []
    for ch in present_chars:
        tier = str(ch.get("tier") or "support")
        if tier not in ("main", "support"):
            continue
        cid = int(ch["id"])
        goals = list_character_goals(connection, cid, include_closed=False)
        for goal in goals:
            goal_lines.append(
                f"- G-{int(goal['id'])} · C-{cid} {_to_nfc(ch['name'])}: "
                f"{_to_nfc(goal['content'])}"
            )
    if not goal_lines:
        goal_lines = ["(chưa có)"]

    # 5b. Tuyến của arc (book)
    thread_rows = connection.execute(
        "SELECT id, title, level, question "
        "FROM plot_thread "
        "WHERE book_id = ? AND deleted = 0 AND status IN ('planned', 'active') "
        "ORDER BY position ASC, id ASC",
        (book_id,),
    ).fetchall()
    thread_lines: list[str] = []
    for tr in thread_rows:
        t_level = _THREAD_LEVEL_LABELS.get(str(tr["level"]), "phụ")
        t_title = _to_nfc(str(tr["title"] or "")).strip()
        t_question = _to_nfc(str(tr["question"] or "")).strip()
        if t_question:
            thread_lines.append(f"- T-{int(tr['id'])} {t_title} ({t_level}): {t_question}")
        else:
            thread_lines.append(f"- T-{int(tr['id'])} {t_title} ({t_level})")
    if not thread_lines:
        thread_lines = ["(chưa có)"]

    # 5c. Nợ truyện (book)
    all_active_chars = list_characters(connection, book_id, include_deleted=False)
    all_char_by_id = {
        int(ch["id"]): {**ch, "name": _to_nfc(str(ch["name"]))}
        for ch in all_active_chars
    }
    open_debts = sorted(
        (
            d
            for d in list_foreshadows(connection, book_id, include_deleted=False)
            if d.get("status") in ("open", "partially")
        ),
        key=lambda d: int(d["id"]),
    )
    debt_fact_links: dict[int, int] = {}
    debt_lines: list[str] = []
    for debt in open_debts:
        d_id = int(debt["id"])
        if debt.get("story_fact_id") is not None:
            debt_fact_links[d_id] = int(debt["story_fact_id"])
        d_label = _to_nfc(_display_foreshadow_label(debt)).strip()
        d_kind = _FORESHADOW_KIND_LABELS.get(str(debt.get("kind") or "setup"), str(debt.get("kind") or ""))
        d_weight = _FORESHADOW_WEIGHT_LABELS.get(str(debt.get("weight") or "minor"), str(debt.get("weight") or ""))
        d_status = _FORESHADOW_STATUS_LABELS.get(str(debt.get("status") or "open"), str(debt.get("status") or ""))
        d_content = _to_nfc(str(debt.get("content") or "")).strip()
        debt_lines.append(
            f"- D-{d_id} {d_label} ({d_kind}, {d_weight}, {d_status}): {d_content}"
        )
        payoff_plan = _to_nfc(str(debt.get("payoff_plan") or "")).strip()
        if payoff_plan:
            debt_lines.append(f"  Lời giải dự kiến: {payoff_plan}")
        holder_cid = debt.get("holder_character_id")
        if holder_cid is not None and int(holder_cid) in all_char_by_id:
            holder_name = all_char_by_id[int(holder_cid)]["name"]
            debt_lines.append(f"  Người mang: C-{int(holder_cid)} {holder_name}.")
    if not debt_lines:
        debt_lines = ["(chưa có)"]

    # 5d. Sự thật theo dõi (book)
    story_facts_block = _build_outline_story_facts_block(
        connection, book_id, all_char_by_id
    )
    if not story_facts_block:
        story_facts_block = "## Sự thật theo dõi\n(chưa có)"

    # 6. Xưng hô hiện hành
    open_terms = address_terms_at(
        connection,
        book_id,
        story_day=None,
        character_ids=list(present_id_set),
    )
    address_lines: list[str] = []
    for term in open_terms:
        sp_id = int(term["speaker_character_id"])
        li_id = int(term["listener_character_id"])
        if sp_id not in present_by_id or li_id not in present_by_id:
            continue
        sp_name = _to_nfc(str(present_by_id[sp_id]["name"]))
        li_name = _to_nfc(str(present_by_id[li_id]["name"]))
        line = (
            f'- C-{sp_id} {sp_name} → C-{li_id} {li_name}: '
            f'xưng "{_to_nfc(str(term["self_term"]))}", '
            f'gọi "{_to_nfc(str(term["listener_term"]))}"'
        )
        self_variants = [
            f'"{_to_nfc(str(v))}"'
            for v in (term.get("self_term_variants") or [])
            if isinstance(v, str) and _to_nfc(v).strip()
        ]
        if self_variants:
            line += f"; cách xưng khác: {', '.join(self_variants)}"
        listener_variants = [
            f'"{_to_nfc(str(v))}"'
            for v in (term.get("listener_term_variants") or [])
            if isinstance(v, str) and _to_nfc(v).strip()
        ]
        if listener_variants:
            line += f"; cách gọi khác: {', '.join(listener_variants)}"
        if term.get("source") == "ai_suggested":
            line += " (AI đề xuất)"
        address_lines.append(line)
    if not address_lines:
        address_lines = ["(chưa có)"]

    # 7. Dàn ý đã duyệt: nợ và tiết lộ
    plan = get_chapter_plan(connection, chapter_id)
    debt_actions: list[Any] = []
    reveals: list[Any] = []
    if plan is not None and isinstance(plan.get("outline_json"), dict):
        for sc in plan["outline_json"].get("scenes") or []:
            if not isinstance(sc, dict):
                continue
            for beat in sc.get("beats") or []:
                if not isinstance(beat, dict):
                    continue
                if isinstance(beat.get("debt_actions"), list):
                    debt_actions.extend(beat["debt_actions"])
                if isinstance(beat.get("reveals"), list):
                    reveals.extend(beat["reveals"])
    if debt_actions or reveals:
        plan_lines = [
            f"debt_actions: {json.dumps(debt_actions, ensure_ascii=False)}",
            f"reveals: {json.dumps(reveals, ensure_ascii=False)}",
        ]
    else:
        plan_lines = ["(chưa có)"]

    # 8. Biên niên vừa rút
    profile = get_setting_profile(connection, book_id)
    is_solar = isinstance(profile, dict) and profile.get("calendar_kind") == "solar"
    event_rows = connection.execute(
        "SELECT id, content, story_day FROM story_event "
        "WHERE chapter_id = ? AND chapter_version_id = ? AND deleted = 0 "
        "ORDER BY id ASC",
        (chapter_id, ver_id),
    ).fetchall()
    if event_rows:
        event_lines = []
        for idx, ev in enumerate(event_rows):
            content = _to_nfc(str(ev["content"]))
            if ev["story_day"] is not None:
                day_text = (
                    format_story_day(int(ev["story_day"]), profile)
                    if is_solar
                    else f"ngày {int(ev['story_day'])}"
                )
                event_lines.append(f"- [{idx}] {content} ({day_text})")
            else:
                event_lines.append(f"- [{idx}] {content}")
    else:
        event_lines = ["(chưa có)"]

    # 9. Chương
    chapter_block = (
        f"## Chương {int(chapter['number'])}: {_to_nfc(str(chapter['title']))}\n"
        f"{_to_nfc(str(version['content']))}"
    )

    spec_meta = {item["group"]: item for item in ROLE_PACKET_SPECS["update_state"]["groups"]}

    def _blk(group: str, content: str) -> ContextBlock:
        if group not in _UPDATE_STATE_BUILDER_GROUPS:
            raise _tag_error(
                ValueError(f"Nhóm '{group}' chưa được khai trong _UPDATE_STATE_BUILDER_GROUPS."),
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
        _blk("arc_threads", "## Tuyến của arc\n" + "\n".join(thread_lines)),
        _blk("open_debts", "## Nợ truyện\n" + "\n".join(debt_lines)),
        _blk("story_facts", story_facts_block),
        _blk("present_characters", "## Người có mặt\n" + "\n".join(present_lines)),
        _blk("present_character_cards", present_cards_block),
        _blk("present_characters_state", "## Tình trạng hiện tại\n" + "\n".join(state_lines)),
        _blk("present_dual_cards_state", "## Quan hệ\n" + "\n".join(relation_lines)),
        _blk("present_character_goals", "## Mục tiêu đang theo đuổi\n" + "\n".join(goal_lines)),
        _blk("address_terms", "## Xưng hô hiện hành\n" + "\n".join(address_lines)),
        _blk("brief_address_proposals", "## Đề xuất xưng hô của bản giao\n(chưa có)"),
        _blk("chapter_outline", "## Dàn ý đã duyệt: nợ và tiết lộ\n" + "\n".join(plan_lines)),
        _blk("chapter_summary_events", "## Biên niên vừa rút\n" + "\n".join(event_lines)),
        _blk("chapter_text", chapter_block),
    ]
    ref_blocks, ref_count = apply_cross_block_references(
        "update_state", raw_blocks, debt_fact_links=debt_fact_links
    )
    return assemble_role_packet(
        "update_state",
        ref_blocks,
        extra_log={"reference_count": ref_count},
    )


def build_update_state_prompt(
    connection: sqlite3.Connection,
    chapter_id: int,
    preset: dict[str, Any],
) -> str:
    """Ghép đầu vào vai update_state theo đúng thứ tự khối."""
    return build_update_state_packet(connection, chapter_id, preset).text


def _check_u1_errors(data: Any) -> list[dict[str, str]]:
    if not isinstance(data, dict):
        return [{"code": "U1", "message": "Kết quả cập nhật sổ phải là một đối tượng JSON."}]

    errors: list[dict[str, str]] = []
    for req_key in UPDATE_STATE_REQUIRED_TOP_KEYS:
        if req_key == "review":
            if not isinstance(data.get("review"), str):
                errors.append({"code": "U1", "message": "Thiếu hoặc sai kiểu trường 'review' (chuỗi)."})
            elif len(_to_nfc(data["review"])) > _MAX_UPDATE_STATE_REVIEW_CHARS:
                errors.append(
                    {
                        "code": "U1",
                        "message": (
                            f"Trường 'review' dài {len(_to_nfc(data['review']))} ký tự, "
                            f"quá {_MAX_UPDATE_STATE_REVIEW_CHARS} ký tự."
                        ),
                    }
                )
        else:
            if req_key not in data or not isinstance(data[req_key], list):
                errors.append({"code": "U1", "message": f"Thiếu hoặc sai kiểu danh sách '{req_key}'."})

    for key in _OPTIONAL_LIST_KEYS:
        if key in data and not isinstance(data[key], list):
            errors.append({"code": "U1", "message": f"Trường '{key}' phải là danh sách."})

    return errors


def _build_known_state_ids(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_id: int | None = None,
    chapter_version_id: int | None = None,
) -> dict[str, Any]:
    characters: dict[str, str] = {}
    character_list: list[dict[str, Any]] = []
    for ch in list_characters(connection, book_id, include_deleted=False):
        characters[f"C-{int(ch['id'])}"] = str(ch.get("tier") or "support")
        character_list.append(
            {
                "id": int(ch["id"]),
                "name": ch.get("name"),
                "aliases": ch.get("aliases") or [],
                "deleted": 0,
            }
        )

    state_rows: dict[str, tuple[str, str]] = {}
    for sr in list_state_rows(connection, book_id, open_only=True):
        state_rows[f"S-{int(sr['id'])}"] = (
            f"C-{int(sr['subject_character_id'])}",
            str(sr["attr_key"]),
        )

    goals: dict[str, str] = {}
    goal_rows = connection.execute(
        "SELECT g.id, g.character_id FROM character_goal g "
        "JOIN character c ON g.character_id = c.id "
        "WHERE c.book_id = ? AND c.deleted = 0 AND g.status = 'active'",
        (book_id,),
    ).fetchall()
    for row in goal_rows:
        goals[f"G-{int(row['id'])}"] = f"C-{int(row['character_id'])}"

    present_characters: list[str] | None = None
    if chapter_id is not None and chapter_version_id is not None:
        has_scenes = connection.execute(
            "SELECT 1 FROM scene WHERE chapter_id = ? AND chapter_version_id = ? LIMIT 1",
            (chapter_id, chapter_version_id),
        ).fetchone()
        if has_scenes is not None:
            present_chars = _get_present_characters_for_version(
                connection, book_id, chapter_id, chapter_version_id
            )
            present_characters = [f"C-{int(ch['id'])}" for ch in present_chars]
    if present_characters is None:
        present_characters = list(characters.keys())

    plot_threads: dict[str, dict[str, Any]] = {}
    pt_rows = connection.execute(
        "SELECT id, level, title FROM plot_thread "
        "WHERE book_id = ? AND deleted = 0 AND status IN ('planned', 'active')",
        (book_id,),
    ).fetchall()
    for row in pt_rows:
        plot_threads[f"T-{int(row['id'])}"] = {
            "level": str(row["level"]),
            "title": _to_nfc(str(row["title"] or "")).strip(),
        }

    foreshadows: dict[str, str] = {}
    for debt in list_foreshadows(connection, book_id, include_deleted=False):
        if debt.get("status") in ("open", "partially"):
            foreshadows[f"D-{int(debt['id'])}"] = _to_nfc(
                _display_foreshadow_label(debt)
            ).strip()

    story_facts: dict[str, str] = {}
    sf_rows = connection.execute(
        "SELECT id, label FROM story_fact WHERE book_id = ? AND deleted = 0",
        (book_id,),
    ).fetchall()
    for row in sf_rows:
        story_facts[f"F-{int(row['id'])}"] = _to_nfc(str(row["label"] or "")).strip()

    return {
        "characters": characters,
        "character_list": character_list,
        "state_rows": state_rows,
        "goals": goals,
        "present_characters": present_characters,
        "plot_threads": plot_threads,
        "foreshadows": foreshadows,
        "story_facts": story_facts,
    }


def _parse_known_ids(
    known_ids: Any,
) -> tuple[
    dict[str, str],
    dict[str, tuple[str, str] | None],
    dict[str, str | None],
    set[str],
    bool,
]:
    if isinstance(known_ids, dict) and (
        "characters" in known_ids or "state_rows" in known_ids or "goals" in known_ids
    ):
        raw_chars = known_ids.get("characters") or {}
        raw_states = known_ids.get("state_rows") or {}
        raw_goals = known_ids.get("goals") or {}
        chars = {str(k): str(v) for k, v in raw_chars.items()} if isinstance(raw_chars, dict) else {}
        states: dict[str, tuple[str, str] | None] = {}
        if isinstance(raw_states, dict):
            for k, v in raw_states.items():
                if isinstance(v, (tuple, list)) and len(v) == 2:
                    states[str(k)] = (str(v[0]), str(v[1]))
                else:
                    states[str(k)] = None
        goals: dict[str, str | None] = {}
        if isinstance(raw_goals, dict):
            for k, v in raw_goals.items():
                goals[str(k)] = str(v) if v is not None else None
        raw_present = known_ids.get("present_characters")
        if isinstance(raw_present, (list, set, tuple, frozenset)):
            present_chars = {str(x) for x in raw_present}
        else:
            present_chars = set(chars.keys())
        return chars, states, goals, present_chars, True

    chars = {}
    states = {}
    goals = {}
    if known_ids is not None:
        try:
            for item in known_ids:
                ref = _to_nfc(str(item)).strip()
                if _CHAR_ID_RE.fullmatch(ref):
                    chars[ref] = "support"
                elif _STATE_ID_RE.fullmatch(ref):
                    states[ref] = None
                elif _GOAL_ID_RE.fullmatch(ref):
                    goals[ref] = None
        except TypeError:
            pass
    return chars, states, goals, set(chars.keys()), False


def _validate_quote_u2(
    item: dict[str, Any],
    norm_chapter: str,
    prefix: str,
) -> dict[str, str] | None:
    raw_quote = item.get("quote")
    if not isinstance(raw_quote, str):
        return {"code": "U2", "message": f"{prefix}: thiếu hoặc rỗng câu trích làm chứng."}
    norm_q = normalize_quote(raw_quote)
    if not norm_q or norm_q not in norm_chapter:
        return {
            "code": "U2",
            "message": f"{prefix}: không tìm thấy câu trích \"{raw_quote}\" trong chương.",
        }
    return None


def _validate_items(
    data: dict[str, Any],
    chapter_text: Any,
    known_ids: Any,
) -> tuple[
    list[dict[str, str]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    char_tiers, open_states, active_goals, present_chars, strict_meta = _parse_known_ids(known_ids)
    char_list = (
        known_ids.get("character_list")
        if isinstance(known_ids, dict) and isinstance(known_ids.get("character_list"), list)
        else None
    )
    norm_chapter = normalize_quote(chapter_text) if isinstance(chapter_text, str) else ""
    schema = load_character_card_schema()
    schema_field_keys = {str(f["key"]) for f in schema.get("fields") or []}
    all_valid_fields = schema_field_keys | {"snapshot"}
    tier_allowed_fields: dict[str, set[str]] = {
        tier_key: {
            str(f["key"])
            for f in (schema.get("fields") or [])
            if tier_key in (f.get("tiers") or ())
        }
        for tier_key in ("main", "support")
    }
    tier_allowed_fields["extra"] = {"snapshot"}

    errors: list[dict[str, str]] = []
    valid_states: list[dict[str, Any]] = []
    valid_relations: list[dict[str, Any]] = []
    valid_goals: list[dict[str, Any]] = []
    valid_address_used: list[dict[str, Any]] = []
    valid_core_proposals: list[dict[str, Any]] = []

    # 1. state_changes
    for idx, item in enumerate(data["state_changes"], start=1):
        prefix = f"state_changes[{idx}]"
        if not isinstance(item, dict):
            errors.append({"code": "U3", "message": f"{prefix}: mục phải là đối tượng JSON."})
            continue
        item_errors: list[dict[str, str]] = []
        u2_err = _validate_quote_u2(item, norm_chapter, prefix)
        if u2_err is not None:
            item_errors.append(u2_err)

        raw_subject = item.get("subject")
        raw_attr_key = item.get("attr_key")
        raw_op = item.get("op")
        raw_row_id = item.get("row_id")
        new_value = item.get("new_value")

        subject, _ = resolve_entity_id(
            raw_subject,
            "C",
            allowed_ids=char_tiers,
            allow_bare_int=True,
            characters=char_list,
        )
        valid_subject = subject is not None
        if not valid_subject:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'subject' ({raw_subject!r}) không phải nhân vật hợp lệ."})

        attr_key = normalize_enum_value(raw_attr_key, _VALID_STATE_ATTR_KEYS, field_key="attr_key")
        valid_attr = attr_key is not None
        if not valid_attr:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'attr_key' ({raw_attr_key!r}) không hợp lệ."})

        op = normalize_enum_value(raw_op, _VALID_STATE_OPS, field_key="op")
        valid_op = op is not None
        if not valid_op:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'op' ({raw_op!r}) không hợp lệ."})

        if valid_op and op in ("set", "add"):
            if not isinstance(new_value, str) or not _to_nfc(new_value).strip():
                item_errors.append({"code": "U3", "message": f"{prefix}: 'new_value' không được rỗng."})

        row_id: str | None = None
        if valid_op and (op == "remove" or (op == "set" and raw_row_id is not None)):
            row_id, _ = resolve_entity_id(
                raw_row_id, "S", allowed_ids=open_states, allow_bare_int=True
            )
            if row_id is None:
                item_errors.append({"code": "U3", "message": f"{prefix}: 'row_id' ({raw_row_id!r}) không phải hàng trạng thái đang mở."})
            elif strict_meta and valid_subject and valid_attr:
                meta = open_states[row_id]
                if meta is None or meta != (subject, attr_key):
                    item_errors.append({"code": "U3", "message": f"{prefix}: 'row_id' ({row_id}) không khớp subject/attr_key."})

        resolved_when = "now"
        if valid_attr and attr_key in _WHEN_APPLICABLE_ATTR_KEYS:
            raw_when = item.get("when")
            if raw_when is None:
                resolved_when = "now"
            elif isinstance(raw_when, str):
                cleaned_when = _to_nfc(raw_when).strip()
                if not cleaned_when:
                    resolved_when = "now"
                else:
                    norm_when = normalize_enum_value(
                        cleaned_when, _VALID_STATE_WHEN_VALUES, field_key="when"
                    )
                    if norm_when is None:
                        item_errors.append(
                            {"code": "U3", "message": f"{prefix}: 'when' ({raw_when!r}) không hợp lệ."}
                        )
                    else:
                        resolved_when = norm_when
            else:
                item_errors.append(
                    {"code": "U3", "message": f"{prefix}: 'when' phải là chuỗi."}
                )

        if item_errors:
            errors.extend(item_errors)
        else:
            norm_state_item = {
                **item,
                "subject": subject,
                "attr_key": attr_key,
                "op": op,
                "row_id": row_id if row_id is not None else raw_row_id,
            }
            if valid_attr and attr_key in _WHEN_APPLICABLE_ATTR_KEYS:
                norm_state_item["when"] = resolved_when
            valid_states.append(norm_state_item)

    # 2. relation_changes
    for idx, item in enumerate(data["relation_changes"], start=1):
        prefix = f"relation_changes[{idx}]"
        if not isinstance(item, dict):
            errors.append({"code": "U3", "message": f"{prefix}: mục phải là đối tượng JSON."})
            continue
        item_errors = []
        u2_err = _validate_quote_u2(item, norm_chapter, prefix)
        if u2_err is not None:
            item_errors.append(u2_err)

        raw_from = item.get("from")
        raw_to = item.get("to")
        note = item.get("note")

        from_ref, _ = resolve_entity_id(
            raw_from, "C", allowed_ids=char_tiers, allow_bare_int=True, characters=char_list
        )
        to_ref, _ = resolve_entity_id(
            raw_to, "C", allowed_ids=char_tiers, allow_bare_int=True, characters=char_list
        )
        valid_from = from_ref is not None
        valid_to = to_ref is not None
        if not valid_from:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'from' ({raw_from!r}) không phải nhân vật hợp lệ."})
        if not valid_to:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'to' ({raw_to!r}) không phải nhân vật hợp lệ."})
        if valid_from and valid_to and from_ref == to_ref:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'from' và 'to' không được trùng nhau."})
        if valid_from and char_tiers.get(str(from_ref)) == "extra":
            item_errors.append({"code": "U3", "message": f"{prefix}: nhân vật hạng thoáng qua ({from_ref}) không theo dõi quan hệ."})
        if valid_to and char_tiers.get(str(to_ref)) == "extra":
            item_errors.append({"code": "U3", "message": f"{prefix}: nhân vật hạng thoáng qua ({to_ref}) không theo dõi quan hệ."})
        if note is not None and not isinstance(note, str):
            item_errors.append({"code": "U3", "message": f"{prefix}: 'note' phải là chuỗi."})

        if item_errors:
            errors.extend(item_errors)
        else:
            valid_relations.append({**item, "from": from_ref, "to": to_ref})

    # 3. goal_changes
    for idx, item in enumerate(data["goal_changes"], start=1):
        prefix = f"goal_changes[{idx}]"
        if not isinstance(item, dict):
            errors.append({"code": "U3", "message": f"{prefix}: mục phải là đối tượng JSON."})
            continue
        item_errors = []
        u2_err = _validate_quote_u2(item, norm_chapter, prefix)
        if u2_err is not None:
            item_errors.append(u2_err)

        raw_char = item.get("character")
        raw_goal_id = item.get("goal_id")
        raw_status = item.get("status")
        text = item.get("text")

        char_ref, _ = resolve_entity_id(
            raw_char, "C", allowed_ids=char_tiers, allow_bare_int=True, characters=char_list
        )
        valid_char = char_ref is not None
        if not valid_char:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'character' ({raw_char!r}) không phải nhân vật hợp lệ."})
        elif char_tiers.get(str(char_ref)) == "extra":
            item_errors.append({"code": "U3", "message": f"{prefix}: nhân vật hạng thoáng qua ({char_ref}) không theo dõi mục tiêu."})

        status = normalize_enum_value(raw_status, _VALID_GOAL_CHANGE_STATUSES, field_key="status")
        goal_id: str | None = None
        if status is None:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'status' ({raw_status!r}) không hợp lệ."})
        elif status == "new":
            if raw_goal_id is not None:
                item_errors.append({"code": "U3", "message": f"{prefix}: mục tiêu mới không được có 'goal_id'."})
            if not isinstance(text, str) or not _to_nfc(text).strip():
                item_errors.append({"code": "U3", "message": f"{prefix}: mục tiêu mới phải có 'text' khác rỗng."})
        else:
            goal_id, _ = resolve_entity_id(
                raw_goal_id, "G", allowed_ids=active_goals, allow_bare_int=True
            )
            if goal_id is None:
                item_errors.append({"code": "U3", "message": f"{prefix}: 'goal_id' ({raw_goal_id!r}) không phải mục tiêu đang mở."})
            elif strict_meta and valid_char and active_goals[goal_id] != char_ref:
                item_errors.append({"code": "U3", "message": f"{prefix}: 'goal_id' ({goal_id}) không thuộc nhân vật {char_ref}."})

        if item_errors:
            errors.extend(item_errors)
        else:
            valid_goals.append(
                {
                    **item,
                    "character": char_ref,
                    "goal_id": goal_id if goal_id is not None else raw_goal_id,
                    "status": status,
                }
            )

    # 4. address_used
    for idx, item in enumerate(data.get("address_used") or [], start=1):
        prefix = f"address_used[{idx}]"
        if not isinstance(item, dict):
            errors.append({"code": "U3", "message": f"{prefix}: mục phải là đối tượng JSON."})
            continue
        item_errors = []
        u2_err = _validate_quote_u2(item, norm_chapter, prefix)
        if u2_err is not None:
            item_errors.append(u2_err)

        raw_speaker = item.get("speaker")
        raw_listener = item.get("listener")
        self_term = item.get("self_term")
        listener_term = item.get("listener_term")

        speaker, _ = resolve_entity_id(
            raw_speaker, "C", allowed_ids=present_chars, allow_bare_int=True, characters=char_list
        )
        listener, _ = resolve_entity_id(
            raw_listener, "C", allowed_ids=present_chars, allow_bare_int=True, characters=char_list
        )
        valid_sp = speaker is not None
        valid_li = listener is not None
        if not valid_sp:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'speaker' ({raw_speaker!r}) không phải người có mặt."})
        if not valid_li:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'listener' ({raw_listener!r}) không phải người có mặt."})
        if valid_sp and valid_li and speaker == listener:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'speaker' và 'listener' không được trùng nhau."})

        if not isinstance(self_term, str) or not _to_nfc(self_term).strip() or len(_to_nfc(self_term).strip()) > 30:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'self_term' phải khác rỗng và tối đa 30 ký tự."})
        if not isinstance(listener_term, str) or not _to_nfc(listener_term).strip() or len(_to_nfc(listener_term).strip()) > 30:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'listener_term' phải khác rỗng và tối đa 30 ký tự."})

        if item_errors:
            errors.extend(item_errors)
        else:
            valid_address_used.append({**item, "speaker": speaker, "listener": listener})

    # 5. core_change_proposals
    for idx, item in enumerate(data.get("core_change_proposals") or [], start=1):
        prefix = f"core_change_proposals[{idx}]"
        if not isinstance(item, dict):
            errors.append({"code": "U3", "message": f"{prefix}: mục phải là đối tượng JSON."})
            continue
        item_errors = []

        raw_char_ref = item.get("character")
        field = item.get("field")
        raw_from = item.get("from")
        raw_to = item.get("to")
        raw_reason = item.get("reason")
        event_refs = item.get("event_refs")

        char_ref, _ = resolve_entity_id(
            raw_char_ref, "C", allowed_ids=present_chars, allow_bare_int=True, characters=char_list
        )
        valid_char = char_ref is not None
        if not valid_char:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'character' ({raw_char_ref!r}) không phải người có mặt."})

        valid_field = isinstance(field, str) and bool(_to_nfc(field).strip())
        if not valid_field:
            item_errors.append({"code": "U3", "message": f"{prefix}: 'field' phải là chuỗi khác rỗng."})

        if not isinstance(raw_to, str) or not _to_nfc(raw_to).strip():
            item_errors.append({"code": "U3", "message": f"{prefix}: 'to' phải là chuỗi khác rỗng."})

        if raw_from is not None and not isinstance(raw_from, str):
            item_errors.append({"code": "U3", "message": f"{prefix}: 'from' phải là chuỗi."})
        if raw_reason is not None and not isinstance(raw_reason, str):
            item_errors.append({"code": "U3", "message": f"{prefix}: 'reason' phải là chuỗi."})

        if not isinstance(event_refs, list) or not all(_is_int(ev) for ev in event_refs):
            item_errors.append({"code": "U3", "message": f"{prefix}: 'event_refs' phải là danh sách số nguyên."})

        if valid_char and valid_field:
            norm_field = _to_nfc(str(field)).strip()
            if norm_field not in all_valid_fields:
                continue
            if norm_field != "backstory":
                char_tier = char_tiers.get(char_ref, "support")
                if norm_field not in tier_allowed_fields.get(char_tier, set()):
                    item_errors.append({
                        "code": "U3",
                        "message": f"{prefix}: khóa '{norm_field}' không thuộc hạng '{char_tier}'.",
                    })

        if item_errors:
            errors.extend(item_errors)
        else:
            valid_core_proposals.append({**item, "character": char_ref})

    return errors, valid_states, valid_relations, valid_goals, valid_address_used, valid_core_proposals


def _parse_plot_known_ids(
    known_ids: Any,
) -> tuple[set[str], set[str], dict[str, str]]:
    if isinstance(known_ids, dict):
        raw_threads = known_ids.get("plot_threads") or {}
        raw_debts = known_ids.get("foreshadows") or {}
        raw_facts = known_ids.get("story_facts") or {}
        threads = set(raw_threads.keys()) if isinstance(raw_threads, dict) else set(raw_threads)
        debts = set(raw_debts.keys()) if isinstance(raw_debts, dict) else set(raw_debts)
        if isinstance(raw_facts, dict):
            facts = {str(k): _to_nfc(str(v)).strip() for k, v in raw_facts.items()}
        else:
            facts = {str(k): "" for k in raw_facts}
        return {str(x) for x in threads}, {str(x) for x in debts}, facts

    threads_set: set[str] = set()
    debts_set: set[str] = set()
    facts_map: dict[str, str] = {}
    if known_ids is not None:
        try:
            for item in known_ids:
                ref = _to_nfc(str(item)).strip()
                if _THREAD_ID_RE.fullmatch(ref):
                    threads_set.add(ref)
                elif _DEBT_ID_RE.fullmatch(ref):
                    debts_set.add(ref)
                elif _FACT_ID_RE.fullmatch(ref):
                    facts_map[ref] = ""
        except TypeError:
            pass
    return threads_set, debts_set, facts_map


def _validate_plot_items(
    data: dict[str, Any],
    chapter_text: Any,
    known_ids: Any,
) -> tuple[
    list[dict[str, str]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    char_tiers, _, _, _, _ = _parse_known_ids(known_ids)
    char_list = (
        known_ids.get("character_list")
        if isinstance(known_ids, dict) and isinstance(known_ids.get("character_list"), list)
        else None
    )
    known_threads, known_debts, known_facts = _parse_plot_known_ids(known_ids)
    norm_chapter = normalize_quote(chapter_text) if isinstance(chapter_text, str) else ""

    errors: list[dict[str, str]] = []
    valid_knowledge: list[dict[str, Any]] = []
    valid_thread_updates: list[dict[str, Any]] = []
    valid_debt_updates: list[dict[str, Any]] = []
    valid_new_debts: list[dict[str, Any]] = []

    # 6. knowledge
    for idx, item in enumerate(data.get("knowledge") or [], start=1):
        prefix = f"knowledge[{idx}]"
        if not isinstance(item, dict):
            errors.append({"code": "U3", "message": f"{prefix}: mục phải là đối tượng JSON."})
            continue
        item_errors: list[dict[str, str]] = []
        u2_err = _validate_quote_u2(item, norm_chapter, prefix)
        if u2_err is not None:
            item_errors.append(u2_err)

        char_ref, _ = resolve_entity_id(
            item.get("character"),
            "C",
            allowed_ids=char_tiers,
            allow_bare_int=True,
            characters=char_list,
        )
        valid_char = char_ref is not None
        if not valid_char:
            item_errors.append(
                {
                    "code": "U3",
                    "message": f"{prefix}: 'character' ({item.get('character')!r}) không phải nhân vật hợp lệ.",
                }
            )

        fact_ref, _ = resolve_entity_id(
            item.get("fact_id"),
            "F",
            allowed_ids=known_facts,
            allow_bare_int=True,
        )
        valid_fact = fact_ref is not None
        if not valid_fact:
            item_errors.append(
                {
                    "code": "U3",
                    "message": f"{prefix}: 'fact_id' ({item.get('fact_id')!r}) không phải sự thật hợp lệ.",
                }
            )

        raw_status = item.get("status")
        status = normalize_enum_value(raw_status, VALID_KNOWLEDGE_STATUSES, field_key="knowledge_status")
        if status is None:
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: 'status' ({raw_status!r}) không hợp lệ."}
            )

        raw_how = item.get("how")
        how = normalize_enum_value(raw_how, VALID_KNOWLEDGE_HOWS, field_key="how")
        if how is None:
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: 'how' ({raw_how!r}) không hợp lệ."}
            )

        raw_via = item.get("via")
        via_val: str | None = None
        if raw_via is not None:
            if not isinstance(raw_via, str):
                item_errors.append({"code": "U3", "message": f"{prefix}: 'via' phải là chuỗi."})
            else:
                cleaned_via = _to_nfc(raw_via).strip()
                if cleaned_via:
                    norm_via = normalize_enum_value(cleaned_via, VALID_KNOWLEDGE_VIAS, field_key="via")
                    if norm_via is None:
                        item_errors.append(
                            {"code": "U3", "message": f"{prefix}: 'via' ({raw_via!r}) không hợp lệ."}
                        )
                    else:
                        via_val = norm_via

        raw_belief = item.get("belief_text")
        if raw_belief is not None and not isinstance(raw_belief, str):
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: 'belief_text' phải là chuỗi."}
            )
        belief_val = _to_nfc(raw_belief).strip()[:1000] if isinstance(raw_belief, str) else ""

        told_ref, _ = resolve_entity_id(
            item.get("told_by"),
            "C",
            allowed_ids=char_tiers,
            allow_bare_int=True,
            characters=char_list,
        )
        told_by_val: str | None = None
        if told_ref is not None and (not valid_char or told_ref != char_ref):
            told_by_val = told_ref

        if item_errors:
            errors.extend(item_errors)
        else:
            valid_knowledge.append(
                {
                    **item,
                    "_index": idx,
                    "character": char_ref,
                    "fact_id": fact_ref,
                    "status": status,
                    "how": how,
                    "via": via_val,
                    "belief_text": belief_val,
                    "told_by": told_by_val,
                }
            )

    # 7. thread_updates
    for idx, item in enumerate(data.get("thread_updates") or [], start=1):
        prefix = f"thread_updates[{idx}]"
        if not isinstance(item, dict):
            errors.append({"code": "U3", "message": f"{prefix}: mục phải là đối tượng JSON."})
            continue
        item_errors = []
        u2_err = _validate_quote_u2(item, norm_chapter, prefix)
        if u2_err is not None:
            item_errors.append(u2_err)

        thread_ref, _ = resolve_entity_id(
            item.get("thread_id"),
            "T",
            allowed_ids=known_threads,
            allow_bare_int=True,
        )
        if thread_ref is None:
            item_errors.append(
                {
                    "code": "U3",
                    "message": f"{prefix}: 'thread_id' ({item.get('thread_id')!r}) không phải tuyến đang mở.",
                }
            )

        raw_progress = item.get("progress")
        progress = normalize_enum_value(raw_progress, _VALID_THREAD_PROGRESS, field_key="progress")
        if progress is None:
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: 'progress' ({raw_progress!r}) không hợp lệ."}
            )

        note = item.get("note")
        if note is not None and not isinstance(note, str):
            item_errors.append({"code": "U3", "message": f"{prefix}: 'note' phải là chuỗi."})

        if item_errors:
            errors.extend(item_errors)
        else:
            valid_thread_updates.append({**item, "thread_id": thread_ref, "progress": progress})

    # 8. debt_updates
    for idx, item in enumerate(data.get("debt_updates") or [], start=1):
        prefix = f"debt_updates[{idx}]"
        if not isinstance(item, dict):
            errors.append({"code": "U3", "message": f"{prefix}: mục phải là đối tượng JSON."})
            continue
        item_errors = []
        u2_err = _validate_quote_u2(item, norm_chapter, prefix)
        if u2_err is not None:
            item_errors.append(u2_err)

        debt_ref, _ = resolve_entity_id(
            item.get("debt_id"),
            "D",
            allowed_ids=known_debts,
            allow_bare_int=True,
        )
        if debt_ref is None:
            item_errors.append(
                {
                    "code": "U3",
                    "message": f"{prefix}: 'debt_id' ({item.get('debt_id')!r}) không phải nợ truyện đang mở.",
                }
            )

        raw_action = item.get("action")
        action = normalize_enum_value(raw_action, _VALID_DEBT_UPDATE_ACTIONS, field_key="action")
        if action is None:
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: 'action' ({raw_action!r}) không hợp lệ."}
            )

        if item_errors:
            errors.extend(item_errors)
        else:
            valid_debt_updates.append({**item, "debt_id": debt_ref, "action": action})

    # 9. new_debts
    for idx, item in enumerate(data.get("new_debts") or [], start=1):
        prefix = f"new_debts[{idx}]"
        if not isinstance(item, dict):
            errors.append({"code": "U3", "message": f"{prefix}: mục phải là đối tượng JSON."})
            continue
        item_errors = []
        u2_err = _validate_quote_u2(item, norm_chapter, prefix)
        if u2_err is not None:
            item_errors.append(u2_err)

        raw_kind = item.get("kind")
        kind = normalize_enum_value(raw_kind, VALID_FORESHADOW_KINDS, field_key="kind")
        if kind is None:
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: 'kind' ({raw_kind!r}) không hợp lệ."}
            )

        raw_label = item.get("label")
        if not isinstance(raw_label, str) or not _to_nfc(raw_label).strip():
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: 'label' phải là chuỗi khác rỗng."}
            )

        raw_holder = item.get("holder")
        holder_val: str | None = None
        if raw_holder is not None:
            if isinstance(raw_holder, bool) or not isinstance(raw_holder, (str, int)):
                item_errors.append({"code": "U3", "message": f"{prefix}: 'holder' phải là chuỗi."})
            else:
                holder_ref, _ = resolve_entity_id(
                    raw_holder,
                    "C",
                    allowed_ids=char_tiers,
                    allow_bare_int=True,
                    characters=char_list,
                )
                if holder_ref is not None:
                    holder_val = holder_ref

        raw_horizon = item.get("horizon")
        horizon_val: str | None = None
        if isinstance(raw_horizon, str) and _to_nfc(raw_horizon).strip():
            norm_h = normalize_enum_value(raw_horizon, _VALID_DEBT_HORIZONS, field_key="horizon")
            horizon_val = norm_h if norm_h is not None else _to_nfc(raw_horizon).strip()

        note = item.get("note")
        if note is not None and not isinstance(note, str):
            item_errors.append({"code": "U3", "message": f"{prefix}: 'note' phải là chuỗi."})

        if item_errors:
            errors.extend(item_errors)
        else:
            valid_new_debts.append(
                {**item, "kind": kind, "holder": holder_val, "horizon": horizon_val}
            )

    return errors, valid_knowledge, valid_thread_updates, valid_debt_updates, valid_new_debts


def _validate_bond_proposals(
    data: dict[str, Any],
    chapter_text: Any,
    known_ids: Any,
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    char_tiers, _, _, present_chars, _ = _parse_known_ids(known_ids)
    char_list = (
        known_ids.get("character_list")
        if isinstance(known_ids, dict) and isinstance(known_ids.get("character_list"), list)
        else None
    )
    norm_chapter = normalize_quote(chapter_text) if isinstance(chapter_text, str) else ""
    errors: list[dict[str, str]] = []
    valid_bonds: list[dict[str, Any]] = []

    def _validate_dir_obj(
        raw_obj: Any,
        dir_label: str,
        prefix: str,
        item_errs: list[dict[str, str]],
    ) -> dict[str, str]:
        if raw_obj is None:
            return {"bond_role": "", "note": ""}
        if not isinstance(raw_obj, dict):
            item_errs.append(
                {"code": "U3", "message": f"{prefix}: '{dir_label}' phải là đối tượng JSON."}
            )
            return {"bond_role": "", "note": ""}
        out: dict[str, str] = {}
        for sub_key in ("bond_role", "note"):
            sub_val = raw_obj.get(sub_key)
            if sub_val is not None and not isinstance(sub_val, str):
                item_errs.append(
                    {
                        "code": "U3",
                        "message": f"{prefix}: '{dir_label}.{sub_key}' phải là chuỗi.",
                    }
                )
                out[sub_key] = ""
            else:
                out[sub_key] = _to_nfc(str(sub_val or "")).strip()
        return out

    for idx, item in enumerate(data.get("bond_proposals") or [], start=1):
        prefix = f"bond_proposals[{idx}]"
        if not isinstance(item, dict):
            errors.append({"code": "U3", "message": f"{prefix}: mục phải là đối tượng JSON."})
            continue
        item_errors: list[dict[str, str]] = []
        u2_err = _validate_quote_u2(item, norm_chapter, prefix)
        if u2_err is not None:
            item_errors.append(u2_err)

        a_ref, _ = resolve_entity_id(
            item.get("a"),
            "C",
            allowed_ids=present_chars,
            allow_bare_int=True,
            characters=char_list,
        )
        b_ref, _ = resolve_entity_id(
            item.get("b"),
            "C",
            allowed_ids=present_chars,
            allow_bare_int=True,
            characters=char_list,
        )
        valid_a = a_ref is not None
        valid_b = b_ref is not None
        if not valid_a:
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: 'a' ({item.get('a')!r}) không phải người có mặt."}
            )
        if not valid_b:
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: 'b' ({item.get('b')!r}) không phải người có mặt."}
            )
        if valid_a and valid_b and a_ref == b_ref:
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: 'a' và 'b' không được trùng nhau."}
            )
        if valid_a and char_tiers.get(str(a_ref)) == "extra":
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: nhân vật hạng thoáng qua ({a_ref}) không lập thẻ đôi."}
            )
        if valid_b and char_tiers.get(str(b_ref)) == "extra":
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: nhân vật hạng thoáng qua ({b_ref}) không lập thẻ đôi."}
            )

        raw_shared = item.get("shared_history")
        if raw_shared is not None and not isinstance(raw_shared, str):
            item_errors.append({"code": "U3", "message": f"{prefix}: 'shared_history' phải là chuỗi."})
            shared_val = ""
        else:
            shared_val = _to_nfc(str(raw_shared or "")).strip()

        dir_ab = _validate_dir_obj(item.get("a_to_b"), "a_to_b", prefix, item_errors)
        dir_ba = _validate_dir_obj(item.get("b_to_a"), "b_to_a", prefix, item_errors)
        if (
            not shared_val
            and not dir_ab["bond_role"]
            and not dir_ab["note"]
            and not dir_ba["bond_role"]
            and not dir_ba["note"]
        ):
            item_errors.append(
                {"code": "U3", "message": f"{prefix}: nội dung đề xuất thẻ đôi không được trống toàn bộ."}
            )

        if item_errors:
            errors.extend(item_errors)
        else:
            valid_bonds.append(
                {
                    **item,
                    "a": a_ref,
                    "b": b_ref,
                    "shared_history": shared_val,
                    "a_to_b": dir_ab,
                    "b_to_a": dir_ba,
                }
            )

    return errors, valid_bonds


def check_update_state(
    data: Any,
    chapter_text: Any,
    known_ids: Any,
) -> list[dict[str, str]]:
    """Kiểm khuôn U1 và các mục U2/U3 của update_state; không ném ngoại lệ."""
    if isinstance(data, dict):
        data = filter_allowed_keys(data, UPDATE_STATE_JSON_SCHEMA)
    u1_errors = _check_u1_errors(data)
    if u1_errors:
        return u1_errors
    item_errors, _, _, _, _, _ = _validate_items(data, chapter_text, known_ids)
    bond_errors, _ = _validate_bond_proposals(data, chapter_text, known_ids)
    plot_errors, _, _, _, _ = _validate_plot_items(data, chapter_text, known_ids)
    return item_errors + bond_errors + plot_errors


def _fetch_row_dict(
    connection: sqlite3.Connection,
    table_name: str,
    columns: str,
    row_id: int,
) -> dict[str, Any] | None:
    cur = connection.execute(
        f"SELECT {columns} FROM {table_name} WHERE id = ?",
        (row_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def _insert_ledger_change_in_tx(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    target_table: str,
    target_id: int,
    action: str,
    before_row: dict[str, Any] | None,
    after_row: dict[str, Any] | None,
    created_at: str,
) -> int:
    return _world_insert_ledger_change_in_tx(
        connection,
        chapter_version_id,
        target_table,
        target_id,
        action,
        before_row,
        after_row,
        created_at,
        origin="ledger",
    )


def _close_state_row_in_tx(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    row_dict: dict[str, Any],
    chapter_number: int,
    valid_to_day: int | None,
    now_iso: str,
) -> None:
    row_id = int(row_dict["id"])
    connection.execute(
        "UPDATE state_row SET to_chapter_number = ?, valid_to_day = ? WHERE id = ?",
        (chapter_number, valid_to_day, row_id),
    )
    after_row = _fetch_row_dict(connection, "state_row", _STATE_ROW_COLUMNS, row_id)
    assert after_row is not None
    _insert_ledger_change_in_tx(
        connection,
        chapter_version_id,
        "state_row",
        row_id,
        "close",
        row_dict,
        after_row,
        now_iso,
    )


def _insert_state_row_in_tx(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    book_id: int,
    subject_cid: int,
    attr_key: str,
    value: str,
    valid_from_day: int | None,
    chapter_number: int,
    from_story_event_id: int | None,
    now_iso: str,
    *,
    quote: str = "",
) -> None:
    cur = connection.execute(
        "INSERT INTO state_row ("
        "book_id, subject_character_id, attr_key, value, quote, valid_from_day, "
        "valid_to_day, from_chapter_number, to_chapter_number, from_story_event_id, "
        "pinned, last_used_chapter_number, source, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?, 0, NULL, 'ai', ?)",
        (
            book_id,
            subject_cid,
            attr_key,
            value,
            quote,
            valid_from_day,
            chapter_number,
            from_story_event_id,
            now_iso,
        ),
    )
    new_id = int(cur.lastrowid)
    after_row = _fetch_row_dict(connection, "state_row", _STATE_ROW_COLUMNS, new_id)
    assert after_row is not None
    _insert_ledger_change_in_tx(
        connection,
        chapter_version_id,
        "state_row",
        new_id,
        "insert",
        None,
        after_row,
        now_iso,
    )


def _close_relation_in_tx(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    row_dict: dict[str, Any],
    chapter_number: int,
    valid_to_day: int | None,
    now_iso: str,
) -> None:
    row_id = int(row_dict["id"])
    connection.execute(
        "UPDATE relation SET to_chapter_number = ?, valid_to_day = ? WHERE id = ?",
        (chapter_number, valid_to_day, row_id),
    )
    after_row = _fetch_row_dict(connection, "relation", _RELATION_COLUMNS, row_id)
    assert after_row is not None
    _insert_ledger_change_in_tx(
        connection,
        chapter_version_id,
        "relation",
        row_id,
        "close",
        row_dict,
        after_row,
        now_iso,
    )


def _insert_relation_in_tx(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    book_id: int,
    from_cid: int,
    to_cid: int,
    bond_role: str,
    note: str,
    valid_from_day: int | None,
    chapter_number: int,
    from_story_event_id: int | None,
    now_iso: str,
) -> None:
    cur = connection.execute(
        "INSERT INTO relation ("
        "book_id, from_character_id, to_character_id, bond_role, note, "
        "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
        "from_story_event_id, source, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?, 'ai', ?)",
        (
            book_id,
            from_cid,
            to_cid,
            bond_role,
            note,
            valid_from_day,
            chapter_number,
            from_story_event_id,
            now_iso,
        ),
    )
    new_id = int(cur.lastrowid)
    after_row = _fetch_row_dict(connection, "relation", _RELATION_COLUMNS, new_id)
    assert after_row is not None
    _insert_ledger_change_in_tx(
        connection,
        chapter_version_id,
        "relation",
        new_id,
        "insert",
        None,
        after_row,
        now_iso,
    )


def _parse_variants_json(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(v) for v in raw if isinstance(v, str)]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(v) for v in parsed if isinstance(v, str)]
        except json.JSONDecodeError:
            return []
    return []


def _address_row_matches(
    row_dict: dict[str, Any],
    self_cf: str,
    listener_cf: str,
) -> bool:
    self_set = {_to_nfc(str(row_dict.get("self_term") or "")).strip().casefold()}
    for v in _parse_variants_json(row_dict.get("self_term_variants")):
        norm_v = _to_nfc(v).strip().casefold()
        if norm_v:
            self_set.add(norm_v)
    listener_set = {_to_nfc(str(row_dict.get("listener_term") or "")).strip().casefold()}
    for v in _parse_variants_json(row_dict.get("listener_term_variants")):
        norm_v = _to_nfc(v).strip().casefold()
        if norm_v:
            listener_set.add(norm_v)
    return self_cf in self_set and listener_cf in listener_set


def _proposal_slot_key(
    kind: str,
    character_id: int | None,
    payload: dict[str, Any],
) -> tuple[Any, ...]:
    if kind == "debt_drop":
        return ("debt_drop", int(payload.get("foreshadow_id") or 0))
    if kind == "thread_close":
        return ("thread_close", int(payload.get("plot_thread_id") or 0))
    if kind == "bond_new":
        first_id = int(payload.get("first_character_id") or 0)
        second_id = int(payload.get("second_character_id") or 0)
        return ("bond_new", min(first_id, second_id), max(first_id, second_id))
    cid = int(character_id or 0)
    if kind == "core_draft":
        return ("core_draft", cid, int(payload.get("plot_unit_id") or 0))
    if kind == "core_change":
        return ("core_change", cid, str(payload.get("field") or ""))
    if kind in ("address_change", "address_new"):
        return (
            kind,
            cid,
            int(payload.get("listener_character_id") or 0),
        )
    return (kind, cid)


def _insert_proposal_in_tx(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_version_id: int,
    kind: str,
    character_id: int | None,
    payload: dict[str, Any],
    now_iso: str,
) -> int:
    cur = connection.execute(
        "INSERT INTO proposal ("
        "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
        ") VALUES (?, ?, ?, ?, ?, 'pending', ?)",
        (
            book_id,
            chapter_version_id,
            kind,
            character_id,
            _to_nfc(json.dumps(payload, ensure_ascii=False)),
            now_iso,
        ),
    )
    return int(cur.lastrowid)


def _apply_update_state_in_tx(
    connection: sqlite3.Connection,
    chapter: dict[str, Any],
    version: dict[str, Any],
    data: Any,
    *,
    exclude_proposal_id: int | None = None,
) -> dict[str, Any]:
    if isinstance(data, dict):
        data = filter_allowed_keys(data, UPDATE_STATE_JSON_SCHEMA)
    u1_errors = _check_u1_errors(data)
    if u1_errors:
        raise ValueError(u1_errors[0]["message"])

    chapter_id = int(chapter["id"])
    chapter_version_id = int(version["id"])
    book_id = int(chapter["book_id"])
    chapter_number = int(chapter["number"])
    chapter_day_end = chapter.get("story_day_end")

    # Chạy lại: xóa mọi mục proposal pending của mọi phiên bản thuộc chương này (giữ character_new và core_draft).
    if exclude_proposal_id is not None:
        connection.execute(
            "DELETE FROM proposal "
            "WHERE status = 'pending' "
            "AND id != ? "
            "AND kind NOT IN ('character_new', 'core_draft') "
            "AND chapter_version_id IN (SELECT id FROM chapter_version WHERE chapter_id = ?)",
            (int(exclude_proposal_id), chapter_id),
        )
    else:
        connection.execute(
            "DELETE FROM proposal "
            "WHERE status = 'pending' "
            "AND kind NOT IN ('character_new', 'core_draft') "
            "AND chapter_version_id IN (SELECT id FROM chapter_version WHERE chapter_id = ?)",
            (chapter_id,),
        )

    done_slots: set[tuple[Any, ...]] = set()
    done_rows = connection.execute(
        "SELECT p.kind, p.character_id, p.payload_json "
        "FROM proposal p "
        "JOIN chapter_version cv ON cv.id = p.chapter_version_id "
        "WHERE cv.chapter_id = ? AND p.status IN ('accepted', 'dismissed')",
        (chapter_id,),
    ).fetchall()
    for d_row in done_rows:
        p_obj = _parse_json_field(d_row["payload_json"])
        if p_obj is not None:
            d_cid = int(d_row["character_id"]) if d_row["character_id"] is not None else None
            done_slots.add(
                _proposal_slot_key(str(d_row["kind"]), d_cid, p_obj)
            )

    event_rows = connection.execute(
        "SELECT id, story_day, character_ids, hidden_witness_ids, scene_index, offstage "
        "FROM story_event "
        "WHERE chapter_id = ? AND chapter_version_id = ? AND deleted = 0 "
        "ORDER BY id ASC",
        (chapter_id, chapter_version_id),
    ).fetchall()

    known_ids = _build_known_state_ids(
        connection,
        book_id,
        chapter_id=chapter_id,
        chapter_version_id=chapter_version_id,
    )
    (
        dropped,
        valid_states,
        valid_relations,
        valid_goals,
        valid_address_used,
        valid_core_proposals,
    ) = _validate_items(data, version["content"], known_ids)
    bond_dropped, valid_bond_proposals = _validate_bond_proposals(
        data, version["content"], known_ids
    )
    dropped.extend(bond_dropped)
    (
        plot_dropped,
        valid_knowledge,
        valid_thread_updates,
        valid_debt_updates,
        valid_new_debts,
    ) = _validate_plot_items(data, version["content"], known_ids)
    dropped.extend(plot_dropped)

    def _resolve_event(item: dict[str, Any]) -> tuple[int | None, int | None]:
        ev_ref = item.get("event_ref")
        if _is_int(ev_ref) and 0 <= ev_ref < len(event_rows):
            ev_row = event_rows[ev_ref]
            ev_id = int(ev_row["id"])
            ev_day = ev_row["story_day"]
            day_val = int(ev_day) if ev_day is not None else chapter_day_end
            return ev_id, day_val
        return None, chapter_day_end

    def _resolve_event_row(item: dict[str, Any]) -> sqlite3.Row | None:
        ev_ref = item.get("event_ref")
        if _is_int(ev_ref) and 0 <= ev_ref < len(event_rows):
            return event_rows[ev_ref]
        return None

    applied = {"state_rows": 0, "relations": 0, "goals": 0}
    skipped_same = 0
    now_iso = _utc_now_iso()
    non_present_when_findings: list[dict[str, Any]] = []
    char_name_by_id: dict[int, str] = {}
    for ch_r in connection.execute(
        "SELECT id, name FROM character WHERE book_id = ? AND deleted = 0",
        (book_id,),
    ).fetchall():
        char_name_by_id[int(ch_r["id"])] = _to_nfc(str(ch_r["name"] or "")).strip()

    # 1. Trạng thái
    for item in valid_states:
        subject_cid = int(item["subject"].split("-", 1)[1])
        attr_key = str(item["attr_key"])
        op = str(item["op"])
        quote_text = _to_nfc(str(item.get("quote") or "")).strip()
        if attr_key in _WHEN_APPLICABLE_ATTR_KEYS:
            when_val = str(item.get("when") or "now")
            if when_val != "now":
                cname = char_name_by_id.get(subject_cid, f"C-{subject_cid}")
                when_vi = _STATE_WHEN_LABELS_VI.get(when_val, when_val)
                attr_vi = "nơi ở" if attr_key == "location" else "thân thể"
                val_desc = _to_nfc(str(item.get("new_value") or "")).strip()
                non_present_when_findings.append(
                    {
                        "source": "state",
                        "rule_id": "STATE_NON_PRESENT_WHEN",
                        "error_code": "STATE_NON_PRESENT_WHEN",
                        "severity": "observe",
                        "excerpt": quote_text[:300],
                        "advice": (
                            f"Thay đổi {attr_vi} của {cname}"
                            + (f' ("{val_desc}")' if val_desc else "")
                            + f" thuộc {when_vi}, không đổi sổ hiện tại."
                        ),
                    }
                )
                continue
        ev_id, effective_day = _resolve_event(item)

        if attr_key in _SINGLE_STATE_ATTR_KEYS:
            if op in ("set", "add"):
                new_val = _to_nfc(str(item["new_value"])).strip()
                cur = connection.execute(
                    f"SELECT {_STATE_ROW_COLUMNS} FROM state_row "
                    "WHERE book_id = ? AND subject_character_id = ? "
                    "AND attr_key = ? AND to_chapter_number IS NULL "
                    "ORDER BY id ASC",
                    (book_id, subject_cid, attr_key),
                )
                open_rows = [_row_to_dict(cur, r) for r in cur.fetchall()]
                if any(_to_nfc(str(r["value"])).strip() == new_val for r in open_rows):
                    skipped_same += 1
                    continue
                if any(str(r.get("source") or "") in _AUTHOR_LEDGER_SOURCES for r in open_rows):
                    dropped.append(
                        {
                            "code": "U3",
                            "message": (
                                f"state_changes: hàng tình trạng '{attr_key}' của C-{subject_cid} "
                                "do tác giả đặt, giữ nguyên."
                            ),
                        }
                    )
                    continue
                for r in open_rows:
                    _close_state_row_in_tx(
                        connection, chapter_version_id, r, chapter_number, effective_day, now_iso
                    )
                _insert_state_row_in_tx(
                    connection,
                    chapter_version_id,
                    book_id,
                    subject_cid,
                    attr_key,
                    new_val,
                    effective_day,
                    chapter_number,
                    ev_id,
                    now_iso,
                    quote=quote_text,
                )
                applied["state_rows"] += 1
            else:
                target_id = int(str(item["row_id"]).split("-", 1)[1])
                target_row = _fetch_row_dict(connection, "state_row", _STATE_ROW_COLUMNS, target_id)
                if target_row is not None and target_row["to_chapter_number"] is None:
                    if str(target_row.get("source") or "") in _AUTHOR_LEDGER_SOURCES:
                        dropped.append(
                            {
                                "code": "U3",
                                "message": f"state_changes: hàng S-{target_id} do tác giả đặt, giữ nguyên.",
                            }
                        )
                        continue
                    _close_state_row_in_tx(
                        connection, chapter_version_id, target_row, chapter_number, effective_day, now_iso
                    )
                    applied["state_rows"] += 1
        else:
            if op == "remove":
                target_id = int(str(item["row_id"]).split("-", 1)[1])
                target_row = _fetch_row_dict(connection, "state_row", _STATE_ROW_COLUMNS, target_id)
                if target_row is not None and target_row["to_chapter_number"] is None:
                    if str(target_row.get("source") or "") in _AUTHOR_LEDGER_SOURCES:
                        dropped.append(
                            {
                                "code": "U3",
                                "message": f"state_changes: hàng S-{target_id} do tác giả đặt, giữ nguyên.",
                            }
                        )
                        continue
                    _close_state_row_in_tx(
                        connection, chapter_version_id, target_row, chapter_number, effective_day, now_iso
                    )
                    applied["state_rows"] += 1
            elif op == "set" and item.get("row_id") is not None:
                new_val = _to_nfc(str(item["new_value"])).strip()
                target_id = int(str(item["row_id"]).split("-", 1)[1])
                target_row = _fetch_row_dict(connection, "state_row", _STATE_ROW_COLUMNS, target_id)
                if target_row is not None and target_row["to_chapter_number"] is None:
                    if _to_nfc(str(target_row["value"])).strip() == new_val:
                        skipped_same += 1
                        continue
                    if str(target_row.get("source") or "") in _AUTHOR_LEDGER_SOURCES:
                        dropped.append(
                            {
                                "code": "U3",
                                "message": f"state_changes: hàng S-{target_id} do tác giả đặt, giữ nguyên.",
                            }
                        )
                        continue
                    _close_state_row_in_tx(
                        connection, chapter_version_id, target_row, chapter_number, effective_day, now_iso
                    )
                    _insert_state_row_in_tx(
                        connection,
                        chapter_version_id,
                        book_id,
                        subject_cid,
                        attr_key,
                        new_val,
                        effective_day,
                        chapter_number,
                        ev_id,
                        now_iso,
                        quote=quote_text,
                    )
                    applied["state_rows"] += 1
            else:
                new_val = _to_nfc(str(item["new_value"])).strip()
                cur = connection.execute(
                    f"SELECT {_STATE_ROW_COLUMNS} FROM state_row "
                    "WHERE book_id = ? AND subject_character_id = ? "
                    "AND attr_key = ? AND to_chapter_number IS NULL "
                    "ORDER BY id ASC",
                    (book_id, subject_cid, attr_key),
                )
                open_rows = [_row_to_dict(cur, r) for r in cur.fetchall()]
                if any(_to_nfc(str(r["value"])).strip() == new_val for r in open_rows):
                    skipped_same += 1
                    continue
                _insert_state_row_in_tx(
                    connection,
                    chapter_version_id,
                    book_id,
                    subject_cid,
                    attr_key,
                    new_val,
                    effective_day,
                    chapter_number,
                    ev_id,
                    now_iso,
                    quote=quote_text,
                )
                applied["state_rows"] += 1

    # 2. Quan hệ
    for item in valid_relations:
        from_cid = int(item["from"].split("-", 1)[1])
        to_cid = int(item["to"].split("-", 1)[1])
        note_val = _to_nfc(str(item.get("note") or "")).strip()
        ev_id, effective_day = _resolve_event(item)

        cur = connection.execute(
            f"SELECT {_RELATION_COLUMNS} FROM relation "
            "WHERE book_id = ? AND from_character_id = ? AND to_character_id = ? "
            "AND to_chapter_number IS NULL AND valid_to_day IS NULL ORDER BY id ASC",
            (book_id, from_cid, to_cid),
        )
        open_rels = [_row_to_dict(cur, r) for r in cur.fetchall()]
        if any(
            _to_nfc(str(r["note"])).strip() == note_val
            for r in open_rels
        ):
            skipped_same += 1
            continue
        if any(str(r.get("source") or "") in _AUTHOR_LEDGER_SOURCES for r in open_rels):
            dropped.append(
                {
                    "code": "U3",
                    "message": (
                        f"relation_changes: quan hệ C-{from_cid} -> C-{to_cid} "
                        "do tác giả đặt, giữ nguyên."
                    ),
                }
            )
            continue
        inherited_bond_role = (
            _to_nfc(str(open_rels[-1].get("bond_role") or "")).strip()
            if open_rels
            else ""
        )
        for r in open_rels:
            _close_relation_in_tx(
                connection, chapter_version_id, r, chapter_number, effective_day, now_iso
            )
        _insert_relation_in_tx(
            connection,
            chapter_version_id,
            book_id,
            from_cid,
            to_cid,
            inherited_bond_role,
            note_val,
            effective_day,
            chapter_number,
            ev_id,
            now_iso,
        )
        applied["relations"] += 1

    # 2b. Đề xuất thẻ đôi mới (bond_proposals -> proposal bond_new)
    if valid_bond_proposals:
        existing_pair_set = {
            (int(r[0]), int(r[1]))
            for r in connection.execute(
                "SELECT first_character_id, second_character_id "
                "FROM character_pair WHERE book_id = ?",
                (book_id,),
            ).fetchall()
        }
    else:
        existing_pair_set = set()

    # Tạm khai báo batch_slots sớm để bond_proposals cũng chống trùng theo cặp
    batch_slots: set[tuple[Any, ...]] = set()
    for item in valid_bond_proposals:
        a_cid = int(str(item["a"]).split("-", 1)[1])
        b_cid = int(str(item["b"]).split("-", 1)[1])
        raw_ab = item.get("a_to_b") or {"bond_role": "", "note": ""}
        raw_ba = item.get("b_to_a") or {"bond_role": "", "note": ""}
        if a_cid < b_cid:
            first_cid, second_cid = a_cid, b_cid
            dir_12, dir_21 = raw_ab, raw_ba
        else:
            first_cid, second_cid = b_cid, a_cid
            dir_12, dir_21 = raw_ba, raw_ab

        if (first_cid, second_cid) in existing_pair_set:
            dropped.append(
                {
                    "code": "U3",
                    "message": (
                        f"bond_proposals: Cặp C-{first_cid} và C-{second_cid} "
                        "đã có thẻ đôi; bỏ."
                    ),
                }
            )
            continue

        ev_id, _ = _resolve_event(item)
        ev_ids = [ev_id] if ev_id is not None else []
        bond_payload = {
            "first_character_id": first_cid,
            "second_character_id": second_cid,
            "shared_history": _to_nfc(str(item.get("shared_history") or "")).strip(),
            "first_to_second": {
                "bond_role": _to_nfc(str(dir_12.get("bond_role") or "")).strip(),
                "note": _to_nfc(str(dir_12.get("note") or "")).strip(),
            },
            "second_to_first": {
                "bond_role": _to_nfc(str(dir_21.get("bond_role") or "")).strip(),
                "note": _to_nfc(str(dir_21.get("note") or "")).strip(),
            },
            "quote": _to_nfc(str(item.get("quote") or "")).strip(),
            "story_event_id": ev_id,
            "evidence_story_event_ids": ev_ids,
        }
        slot = _proposal_slot_key("bond_new", first_cid, bond_payload)
        if slot in done_slots or slot in batch_slots:
            continue
        batch_slots.add(slot)
        _insert_proposal_in_tx(
            connection,
            book_id,
            chapter_version_id,
            "bond_new",
            first_cid,
            bond_payload,
            now_iso,
        )

    # 3. Mục tiêu
    for item in valid_goals:
        char_cid = int(item["character"].split("-", 1)[1])
        status = str(item["status"])
        ev_id, _ = _resolve_event(item)

        if status == "new":
            content = _to_nfc(str(item["text"])).strip()
            cur = connection.execute(
                "INSERT INTO character_goal ("
                "character_id, content, status, opened_chapter_number, "
                "closed_chapter_number, plot_thread_id, from_story_event_id, source, created_at"
                ") VALUES (?, ?, 'active', ?, NULL, NULL, ?, 'ai', ?)",
                (char_cid, content, chapter_number, ev_id, now_iso),
            )
            new_goal_id = int(cur.lastrowid)
            after_goal = _fetch_row_dict(connection, "character_goal", _GOAL_COLUMNS, new_goal_id)
            assert after_goal is not None
            _insert_ledger_change_in_tx(
                connection,
                chapter_version_id,
                "character_goal",
                new_goal_id,
                "insert",
                None,
                after_goal,
                now_iso,
            )
            if ev_id is not None:
                connection.execute(
                    "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                    "VALUES (?, 'character_goal', ?, ?, 'new')",
                    (ev_id, new_goal_id, chapter_version_id),
                )
            applied["goals"] += 1
        else:
            goal_id = int(str(item["goal_id"]).split("-", 1)[1])
            before_goal = _fetch_row_dict(connection, "character_goal", _GOAL_COLUMNS, goal_id)
            if before_goal is not None and before_goal["status"] == "active":
                if str(before_goal.get("source") or "") in _AUTHOR_LEDGER_SOURCES:
                    dropped.append(
                        {
                            "code": "U3",
                            "message": f"goal_changes: mục tiêu G-{goal_id} do tác giả đặt, giữ nguyên.",
                        }
                    )
                    continue
                connection.execute(
                    "UPDATE character_goal SET status = ?, closed_chapter_number = ? WHERE id = ?",
                    (status, chapter_number, goal_id),
                )
                after_goal = _fetch_row_dict(connection, "character_goal", _GOAL_COLUMNS, goal_id)
                assert after_goal is not None
                _insert_ledger_change_in_tx(
                    connection,
                    chapter_version_id,
                    "character_goal",
                    goal_id,
                    "close",
                    before_goal,
                    after_goal,
                    now_iso,
                )
                if ev_id is not None:
                    connection.execute(
                        "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                        "VALUES (?, 'character_goal', ?, ?, ?)",
                        (ev_id, goal_id, chapter_version_id, status),
                    )
                applied["goals"] += 1

    # 4 & 5. Xưng hô và đề xuất đổi thẻ lõi
    active_chars_list = list_characters(connection, book_id, include_deleted=False)
    char_name_by_id = {
        int(ch["id"]): _to_nfc(str(ch["name"]))
        for ch in active_chars_list
    }
    char_core_by_id: dict[int, dict[str, Any]] = {}
    for ch in active_chars_list:
        raw_core = ch.get("core_json")
        if isinstance(raw_core, str):
            try:
                parsed_core = json.loads(raw_core)
                char_core_by_id[int(ch["id"])] = parsed_core if isinstance(parsed_core, dict) else {}
            except Exception:
                char_core_by_id[int(ch["id"])] = {}
        elif isinstance(raw_core, dict):
            char_core_by_id[int(ch["id"])] = raw_core
        else:
            char_core_by_id[int(ch["id"])] = {}
    relation_notes_by_pair: dict[tuple[int, int], str] = {}
    for rel_item in valid_relations:
        f_cid = int(rel_item["from"].split("-", 1)[1])
        t_cid = int(rel_item["to"].split("-", 1)[1])
        rel_note = _to_nfc(str(rel_item.get("note") or "")).strip()[:200].strip()
        relation_notes_by_pair.setdefault((f_cid, t_cid), rel_note)

    seen_address_used: set[tuple[int, int, str, str]] = set()
    proposed_address_pairs: set[tuple[int, int]] = set()
    address_findings: list[dict[str, Any]] = []

    def _emit_address_mismatch(
        ref_row: dict[str, Any],
        sp_cid: int,
        li_cid: int,
        sp_name: str,
        li_name: str,
        self_term: str,
        listener_term: str,
        quote_text: str,
    ) -> None:
        ref_self = _to_nfc(str(ref_row["self_term"]))
        ref_listener = _to_nfc(str(ref_row["listener_term"]))
        address_findings.append(
            {
                "source": "address",
                "rule_id": "A1",
                "severity": "observe",
                "excerpt": quote_text,
                "advice": (
                    f'Trên trang {sp_name} xưng "{self_term}", gọi {li_name} là "{listener_term}"; '
                    f'bảng đang ghi xưng "{ref_self}", gọi "{ref_listener}". '
                    "Sửa ở mục Xưng hô nếu cách mới đúng."
                ),
            }
        )
        has_rel_change = (sp_cid, li_cid) in relation_notes_by_pair or (
            li_cid,
            sp_cid,
        ) in relation_notes_by_pair
        if (
            has_rel_change
            and ref_row.get("valid_to_day") is None
            and (sp_cid, li_cid) not in proposed_address_pairs
        ):
            proposed_address_pairs.add((sp_cid, li_cid))
            if (sp_cid, li_cid) in relation_notes_by_pair:
                raw_note = relation_notes_by_pair[(sp_cid, li_cid)]
            else:
                raw_note = relation_notes_by_pair[(li_cid, sp_cid)]
            reason_val = raw_note if raw_note else f"Quan hệ đổi trong chương {chapter_number}"
            addr_payload = {
                "address_term_id": int(ref_row["id"]),
                "listener_character_id": li_cid,
                "self_term": self_term,
                "listener_term": listener_term,
                "change_reason": reason_val,
                "quote": quote_text,
            }
            slot = _proposal_slot_key("address_change", sp_cid, addr_payload)
            if slot not in done_slots and slot not in batch_slots:
                batch_slots.add(slot)
                _insert_proposal_in_tx(
                    connection,
                    book_id,
                    chapter_version_id,
                    "address_change",
                    sp_cid,
                    addr_payload,
                    now_iso,
                )

    for item in valid_address_used:
        sp_cid = int(item["speaker"].split("-", 1)[1])
        li_cid = int(item["listener"].split("-", 1)[1])
        self_term = _to_nfc(str(item["self_term"])).strip()
        listener_term = _to_nfc(str(item["listener_term"])).strip()
        quote_text = _to_nfc(str(item["quote"])).strip()
        dedup_key = (sp_cid, li_cid, self_term.casefold(), listener_term.casefold())
        if dedup_key in seen_address_used:
            continue
        seen_address_used.add(dedup_key)

        sp_name = char_name_by_id.get(sp_cid, f"Nhân vật #{sp_cid}")
        li_name = char_name_by_id.get(li_cid, f"Nhân vật #{li_cid}")

        cur = connection.execute(
            f"SELECT {_ADDRESS_TERM_COLUMNS} FROM address_term "
            "WHERE book_id = ? AND speaker_character_id = ? "
            "AND listener_character_id = ? AND valid_to_day IS NULL "
            "ORDER BY id ASC",
            (book_id, sp_cid, li_cid),
        )
        open_terms = [_row_to_dict(cur, r) for r in cur.fetchall()]

        if open_terms:
            self_cf = self_term.casefold()
            li_cf = listener_term.casefold()
            if any(_address_row_matches(r, self_cf, li_cf) for r in open_terms):
                continue
            ref_row = open_terms[0]
            _emit_address_mismatch(
                ref_row,
                sp_cid,
                li_cid,
                sp_name,
                li_name,
                self_term,
                listener_term,
                quote_text,
            )
        else:
            new_payload = {
                "listener_character_id": li_cid,
                "self_term": self_term,
                "listener_term": listener_term,
                "quote": quote_text,
            }
            slot = _proposal_slot_key("address_new", sp_cid, new_payload)
            if slot not in done_slots and slot not in batch_slots:
                batch_slots.add(slot)
                _insert_proposal_in_tx(
                    connection,
                    book_id,
                    chapter_version_id,
                    "address_new",
                    sp_cid,
                    new_payload,
                    now_iso,
                )

    replace_findings(
        connection, chapter_version_id, "address", address_findings, rule_id="A1"
    )

    # 5. Đề xuất đổi hồ sơ nhân vật
    seen_backstory_chars: set[int] = set()
    state_findings: list[dict[str, Any]] = []

    for item in valid_core_proposals:
        char_cid = int(item["character"].split("-", 1)[1])
        char_name = char_name_by_id.get(char_cid, f"Nhân vật #{char_cid}")
        field_name = _to_nfc(str(item["field"])).strip()
        from_val = _to_nfc(str(item.get("from") or "")).strip()
        to_val = _to_nfc(str(item["to"])).strip()
        reason_val = _to_nfc(str(item.get("reason") or "")).strip()[:200].strip()

        ev_ids: list[int] = []
        seen_ev_ids: set[int] = set()
        for ev_ref in item["event_refs"]:
            if 0 <= ev_ref < len(event_rows):
                ev_id = int(event_rows[ev_ref]["id"])
                if ev_id not in seen_ev_ids:
                    seen_ev_ids.add(ev_id)
                    ev_ids.append(ev_id)

        if field_name == "backstory":
            if char_cid in seen_backstory_chars:
                continue
            seen_backstory_chars.add(char_cid)
            state_findings.append(
                {
                    "source": "state",
                    "rule_id": "U4",
                    "severity": "suggest",
                    "excerpt": to_val[:300],
                    "advice": (
                        f"AI muốn đổi mảng Chuyện cũ của {char_name}; "
                        "app không nhận vì quá khứ không đổi. Việc mới xảy ra nằm ở biên niên."
                    ),
                }
            )
            continue

        from app.pipeline.action_lock import compute_input_hash

        raw_cur_field = (char_core_by_id.get(char_cid) or {}).get(field_name)
        cur_field_val = _to_nfc(raw_cur_field) if isinstance(raw_cur_field, str) else ""
        prop_kind = "core_change"
        prop_payload = {
            "field": field_name,
            "from": from_val,
            "to": to_val,
            "change_reason": reason_val,
            "evidence_story_event_ids": ev_ids,
            "input_hash": compute_input_hash(cur_field_val),
        }

        slot = _proposal_slot_key(prop_kind, char_cid, prop_payload)
        if slot in done_slots or slot in batch_slots:
            continue
        batch_slots.add(slot)
        _insert_proposal_in_tx(
            connection,
            book_id,
            chapter_version_id,
            prop_kind,
            char_cid,
            prop_payload,
            now_iso,
        )

    replace_findings(
        connection,
        chapter_version_id,
        "state",
        non_present_when_findings,
        rule_id="STATE_NON_PRESENT_WHEN",
    )
    replace_findings(
        connection,
        chapter_version_id,
        "state",
        state_findings,
        rule_id="U4",
    )

    # 6. Ai biết gì (knowledge)
    story_fact_labels = known_ids.get("story_facts") or {}
    knowledge_findings: list[dict[str, Any]] = []
    for item in valid_knowledge:
        char_cid = int(item["character"].split("-", 1)[1])
        fact_ref = str(item["fact_id"])
        fact_id = int(fact_ref.split("-", 1)[1])
        status = str(item["status"])
        how = str(item["how"])
        via_val = item["via"]
        belief_val = str(item["belief_text"])
        told_by_cid = (
            int(item["told_by"].split("-", 1)[1])
            if isinstance(item.get("told_by"), str)
            else None
        )
        quote_nfc = _to_nfc(str(item["quote"])).strip()
        char_name = char_name_by_id.get(char_cid, f"Nhân vật #{char_cid}")
        fact_label = story_fact_labels.get(fact_ref, fact_ref)

        ev_row = _resolve_event_row(item)
        ev_id, effective_day = _resolve_event(item)
        ev_present = (
            _parse_int_id_set(ev_row["character_ids"])
            | _parse_int_id_set(ev_row["hidden_witness_ids"])
            if ev_row is not None
            else set()
        )
        if ev_id is None or char_cid not in ev_present:
            advice = (
                f'{char_name} được ghi là {_KNOWLEDGE_STATUS_VI[status]} "{fact_label}" '
                "nhưng không có mặt ở sự kiện làm căn cứ; mã bỏ."
            )
            dropped.append({"code": "U5", "message": advice})
            knowledge_findings.append(
                {
                    "source": "knowledge",
                    "rule_id": "U5",
                    "severity": "observe",
                    "excerpt": quote_nfc[:300],
                    "advice": advice,
                }
            )
            continue

        existing_ck_row = connection.execute(
            f"SELECT {_CHARACTER_KNOWLEDGE_COLUMNS} FROM character_knowledge "
            "WHERE character_id = ? AND story_fact_id = ?",
            (char_cid, fact_id),
        ).fetchone()

        if existing_ck_row is not None:
            existing_ck = dict(existing_ck_row)
            if str(existing_ck["source"]) in _AUTHOR_LEDGER_SOURCES:
                dropped.append(
                    {
                        "code": "U3",
                        "message": f"knowledge[{item['_index']}]: hàng ai biết do tác giả đặt, giữ nguyên.",
                    }
                )
                continue
            if str(existing_ck["status"]) == status:
                skipped_same += 1
                continue

        sf_row = connection.execute(
            "SELECT reader_knows_from_chapter_number FROM story_fact WHERE id = ?",
            (fact_id,),
        ).fetchone()
        ev_is_onstage = (
            ev_row is not None
            and int(ev_row["offstage"] or 0) == 0
        )
        set_reader_knows = (
            status == "knows"
            and ev_is_onstage
            and sf_row is not None
            and sf_row["reader_knows_from_chapter_number"] is None
        )

        if existing_ck_row is None:
            cur_ck = connection.execute(
                "INSERT INTO character_knowledge ("
                "character_id, story_fact_id, status, belief_text, how, since_day, "
                "source_story_event_id, told_by_character_id, via, source, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ai', ?, ?)",
                (
                    char_cid,
                    fact_id,
                    status,
                    belief_val,
                    how,
                    effective_day,
                    ev_id,
                    told_by_cid,
                    via_val,
                    now_iso,
                    now_iso,
                ),
            )
            new_ck_id = int(cur_ck.lastrowid)
            after_ck = _fetch_row_dict(
                connection, "character_knowledge", _CHARACTER_KNOWLEDGE_COLUMNS, new_ck_id
            )
            assert after_ck is not None
            before_ck: dict[str, Any] | None = None
            if set_reader_knows:
                connection.execute(
                    "UPDATE story_fact SET reader_knows_from_chapter_number = ? WHERE id = ?",
                    (chapter_number, fact_id),
                )
                before_ck = {
                    "story_fact_id": fact_id,
                    "reader_knows_from_chapter_number": None,
                }
                after_ck["reader_knows_from_chapter_number"] = chapter_number
            _insert_ledger_change_in_tx(
                connection,
                chapter_version_id,
                "character_knowledge",
                new_ck_id,
                "insert",
                before_ck,
                after_ck,
                now_iso,
            )
        else:
            ck_id = int(existing_ck_row["id"])
            before_ck = dict(existing_ck_row)
            connection.execute(
                "UPDATE character_knowledge "
                "SET status = ?, belief_text = ?, how = ?, since_day = ?, "
                "source_story_event_id = ?, told_by_character_id = ?, via = ?, "
                "source = 'ai', updated_at = ? "
                "WHERE id = ?",
                (
                    status,
                    belief_val,
                    how,
                    effective_day,
                    ev_id,
                    told_by_cid,
                    via_val,
                    now_iso,
                    ck_id,
                ),
            )
            after_ck = _fetch_row_dict(
                connection, "character_knowledge", _CHARACTER_KNOWLEDGE_COLUMNS, ck_id
            )
            assert after_ck is not None
            if set_reader_knows:
                connection.execute(
                    "UPDATE story_fact SET reader_knows_from_chapter_number = ? WHERE id = ?",
                    (chapter_number, fact_id),
                )
                before_ck["reader_knows_from_chapter_number"] = None
                after_ck["reader_knows_from_chapter_number"] = chapter_number
            _insert_ledger_change_in_tx(
                connection,
                chapter_version_id,
                "character_knowledge",
                ck_id,
                "update",
                before_ck,
                after_ck,
                now_iso,
            )

        if ev_id is not None:
            connection.execute(
                "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                "VALUES (?, 'story_fact', ?, ?, ?)",
                (ev_id, fact_id, chapter_version_id, status),
            )

    replace_findings(connection, chapter_version_id, "knowledge", knowledge_findings)

    # 7. Tuyến truyện (thread_updates)
    for item in valid_thread_updates:
        pt_id = int(item["thread_id"].split("-", 1)[1])
        progress = str(item["progress"])
        note_val = _to_nfc(str(item.get("note") or "")).strip()
        quote_nfc = _to_nfc(str(item["quote"])).strip()
        ev_id, _ = _resolve_event(item)

        before_pt = _fetch_row_dict(connection, "plot_thread", _PLOT_THREAD_COLUMNS, pt_id)
        if (
            before_pt is None
            or int(before_pt["deleted"]) != 0
            or str(before_pt["status"]) not in ("planned", "active")
        ):
            dropped.append(
                {
                    "code": "U3",
                    "message": f"thread_updates: tuyến T-{pt_id} không còn mở.",
                }
            )
            continue

        if str(before_pt.get("source") or "") in _AUTHOR_LEDGER_SOURCES:
            if progress == "resolved":
                prop_payload = {
                    "plot_thread_id": pt_id,
                    "title": _to_nfc(str(before_pt["title"])),
                    "note": note_val,
                    "quote": quote_nfc,
                    "story_event_id": ev_id,
                    "chapter_number": chapter_number,
                }
                slot = _proposal_slot_key("thread_close", None, prop_payload)
                if slot not in done_slots and slot not in batch_slots:
                    batch_slots.add(slot)
                    _insert_proposal_in_tx(
                        connection,
                        book_id,
                        chapter_version_id,
                        "thread_close",
                        None,
                        prop_payload,
                        now_iso,
                    )
            else:
                dropped.append(
                    {
                        "code": "U3",
                        "message": f"thread_updates: tuyến T-{pt_id} do tác giả đặt, giữ nguyên.",
                    }
                )
            continue

        old_last = before_pt["last_progress_chapter_number"]
        new_last = (
            chapter_number
            if old_last is None
            else max(int(old_last), chapter_number)
        )
        old_opened = before_pt["opened_chapter_number"]
        new_opened = chapter_number if old_opened is None else int(old_opened)
        new_status = "active" if before_pt["status"] == "planned" else str(before_pt["status"])
        new_closed = before_pt["closed_chapter_number"]

        if progress == "resolved":
            if str(before_pt["level"]) == "sub":
                new_status = "done"
                new_closed = chapter_number
            else:
                prop_payload: dict[str, Any] = {
                    "plot_thread_id": pt_id,
                    "title": _to_nfc(str(before_pt["title"])),
                    "note": note_val,
                    "quote": quote_nfc,
                    "story_event_id": ev_id,
                    "chapter_number": chapter_number,
                }
                slot = _proposal_slot_key("thread_close", None, prop_payload)
                if slot not in done_slots and slot not in batch_slots:
                    batch_slots.add(slot)
                    _insert_proposal_in_tx(
                        connection,
                        book_id,
                        chapter_version_id,
                        "thread_close",
                        None,
                        prop_payload,
                        now_iso,
                    )

        if (
            new_status != before_pt["status"]
            or new_opened != before_pt["opened_chapter_number"]
            or new_closed != before_pt["closed_chapter_number"]
            or new_last != before_pt["last_progress_chapter_number"]
        ):
            connection.execute(
                "UPDATE plot_thread "
                "SET status = ?, opened_chapter_number = ?, closed_chapter_number = ?, "
                "last_progress_chapter_number = ? "
                "WHERE id = ?",
                (new_status, new_opened, new_closed, new_last, pt_id),
            )
            after_pt = _fetch_row_dict(connection, "plot_thread", _PLOT_THREAD_COLUMNS, pt_id)
            assert after_pt is not None
            _insert_ledger_change_in_tx(
                connection,
                chapter_version_id,
                "plot_thread",
                pt_id,
                "update",
                before_pt,
                after_pt,
                now_iso,
            )

        if ev_id is not None:
            connection.execute(
                "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                "VALUES (?, 'plot_thread', ?, ?, ?)",
                (ev_id, pt_id, chapter_version_id, progress),
            )

    # Chuẩn bị dữ liệu dàn ý cho nợ truyện
    plan = get_chapter_plan(connection, chapter_id)
    has_approved_plan = plan is not None and isinstance(plan.get("outline_json"), dict)
    plan_debt_actions_by_id: dict[int, list[dict[str, Any]]] = {}
    scene_beats_by_index: dict[int, list[dict[str, Any]]] = {}
    if has_approved_plan:
        assert plan is not None
        for idx_sc, sc in enumerate(plan["outline_json"].get("scenes") or [], start=1):
            if not isinstance(sc, dict):
                continue
            raw_sc_idx = sc.get("scene_index")
            sc_idx = int(raw_sc_idx) if _is_int(raw_sc_idx) else idx_sc
            sc_beats: list[dict[str, Any]] = []
            for beat in sc.get("beats") or []:
                if not isinstance(beat, dict):
                    continue
                sc_beats.append(beat)
                for act_entry in beat.get("debt_actions") or []:
                    if not isinstance(act_entry, dict):
                        continue
                    raw_did = _norm_id_ref(act_entry.get("debt_id"))
                    if raw_did is not None and _DEBT_ID_RE.fullmatch(raw_did) is not None:
                        plan_debt_actions_by_id.setdefault(
                            int(raw_did.split("-", 1)[1]), []
                        ).append(act_entry)
            scene_beats_by_index[sc_idx] = sc_beats

    plot_findings: list[dict[str, Any]] = []

    # 8. Lần chạm nợ (debt_updates)
    debt_cell_by_id: dict[int, str] = {}
    if valid_debt_updates:
        health = get_foreshadow_health(connection, book_id, chapter_number=chapter_number)
        debt_cell_by_id = {
            int(it["foreshadow_id"]): str(it["cell"])
            for it in (health.get("items") or [])
        }

    for item in valid_debt_updates:
        fs_id = int(item["debt_id"].split("-", 1)[1])
        raw_action = str(item["action"])
        quote_nfc = _to_nfc(str(item["quote"])).strip()
        ev_id, _ = _resolve_event(item)

        before_fs = _fetch_row_dict(connection, "foreshadow", _FORESHADOW_COLUMNS, fs_id)
        if (
            before_fs is None
            or int(before_fs["deleted"]) != 0
            or str(before_fs["status"]) not in ("open", "partially")
        ):
            dropped.append(
                {
                    "code": "U3",
                    "message": f"debt_updates: nợ D-{fs_id} không còn mở.",
                }
            )
            continue

        fs_label = _to_nfc(_display_foreshadow_label(before_fs)).strip()
        if raw_action == "drop":
            prop_payload = {
                "foreshadow_id": fs_id,
                "label": fs_label,
                "quote": quote_nfc,
                "story_event_id": ev_id,
            }
            slot = _proposal_slot_key("debt_drop", None, prop_payload)
            if slot not in done_slots and slot not in batch_slots:
                batch_slots.add(slot)
                _insert_proposal_in_tx(
                    connection,
                    book_id,
                    chapter_version_id,
                    "debt_drop",
                    None,
                    prop_payload,
                    now_iso,
                )
            continue

        effective_action = raw_action
        plan_entries = plan_debt_actions_by_id.get(fs_id, [])
        if raw_action in ("partial", "payoff"):
            has_payoff_beat = any(
                e.get("action") in ("partial", "payoff") for e in plan_entries
            )
            plan_allows = (not has_approved_plan) or has_payoff_beat
            cell = debt_cell_by_id.get(fs_id, "eligible")
            if not plan_allows:
                effective_action = "mention"
                plot_findings.append(
                    {
                        "source": "plot",
                        "rule_id": "U6",
                        "severity": "suggest",
                        "excerpt": quote_nfc[:300],
                        "advice": (
                            f'Nợ truyện D-{fs_id} "{fs_label}" có vẻ đã được giải ngoài kế hoạch '
                            "(dàn ý không có nhịp giải); mã ghi là nhắc tới, tác giả quyết."
                        ),
                    }
                )
            elif cell == "locked":
                effective_action = "mention"
                plot_findings.append(
                    {
                        "source": "plot",
                        "rule_id": "U6",
                        "severity": "suggest",
                        "excerpt": quote_nfc[:300],
                        "advice": (
                            f'Nợ truyện D-{fs_id} "{fs_label}" được giải khi chưa tới cổng hoặc '
                            "chưa nuôi đủ; mã ghi là nhắc tới, tác giả quyết."
                        ),
                    }
                )

        if effective_action in ("partial", "payoff") and str(before_fs.get("source") or "") in _AUTHOR_LEDGER_SOURCES:
            dropped.append(
                {
                    "code": "U3",
                    "message": f"debt_updates: nợ D-{fs_id} do tác giả đặt, giữ nguyên.",
                }
            )
            continue

        plant_mode: str | None = None
        payoff_mode: str | None = None
        if effective_action in ("hint", "mention"):
            for entry in plan_entries:
                if entry.get("action") in _PLANT_SIDE_ACTIONS:
                    mode = entry.get("mode")
                    if isinstance(mode, str) and mode in VALID_PLANT_MODES:
                        plant_mode = mode
                        break
        elif effective_action in ("partial", "payoff"):
            for entry in plan_entries:
                if entry.get("action") in _PAYOFF_SIDE_ACTIONS:
                    mode = entry.get("mode")
                    if isinstance(mode, str) and mode in VALID_PAYOFF_MODES:
                        payoff_mode = mode
                        break

        cur_fe = connection.execute(
            "INSERT INTO foreshadow_event ("
            "foreshadow_id, chapter_id, chapter_version_id, action, quote, "
            "source, plant_mode, payoff_mode, created_at"
            ") VALUES (?, ?, ?, ?, ?, 'ai', ?, ?, ?)",
            (
                fs_id,
                chapter_id,
                chapter_version_id,
                effective_action,
                quote_nfc,
                plant_mode,
                payoff_mode,
                now_iso,
            ),
        )
        new_fe_id = int(cur_fe.lastrowid)
        after_fe = _fetch_row_dict(
            connection, "foreshadow_event", _FORESHADOW_EVENT_COLUMNS, new_fe_id
        )
        assert after_fe is not None
        _insert_ledger_change_in_tx(
            connection,
            chapter_version_id,
            "foreshadow_event",
            new_fe_id,
            "insert",
            None,
            after_fe,
            now_iso,
        )

        if effective_action == "partial" and str(before_fs["status"]) == "open":
            connection.execute(
                "UPDATE foreshadow SET status = 'partially' WHERE id = ?",
                (fs_id,),
            )
            after_fs = _fetch_row_dict(connection, "foreshadow", _FORESHADOW_COLUMNS, fs_id)
            assert after_fs is not None
            _insert_ledger_change_in_tx(
                connection,
                chapter_version_id,
                "foreshadow",
                fs_id,
                "update",
                before_fs,
                after_fs,
                now_iso,
            )
        elif effective_action == "payoff":
            resolved_num = (
                before_fs["resolved_chapter_number"]
                if before_fs["resolved_chapter_number"] is not None
                else chapter_number
            )
            connection.execute(
                "UPDATE foreshadow SET status = 'resolved', resolved_chapter_number = ? WHERE id = ?",
                (resolved_num, fs_id),
            )
            after_fs = _fetch_row_dict(connection, "foreshadow", _FORESHADOW_COLUMNS, fs_id)
            assert after_fs is not None
            _insert_ledger_change_in_tx(
                connection,
                chapter_version_id,
                "foreshadow",
                fs_id,
                "update",
                before_fs,
                after_fs,
                now_iso,
            )

        if ev_id is not None:
            connection.execute(
                "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                "VALUES (?, 'foreshadow', ?, ?, ?)",
                (ev_id, fs_id, chapter_version_id, effective_action),
            )

    # 9. Nợ mới (new_debts)
    if valid_new_debts:
        existing_debt_norm_map: dict[str, int] = {}
        for debt in sorted(
            (
                d
                for d in list_foreshadows(connection, book_id, include_deleted=False)
                if d.get("status") in ("open", "partially")
            ),
            key=lambda d: int(d["id"]),
        ):
            norm_lbl = _normalize_debt_label(_display_foreshadow_label(debt))
            if norm_lbl:
                existing_debt_norm_map.setdefault(norm_lbl, int(debt["id"]))

        prev_ch_row = connection.execute(
            "SELECT id FROM chapter "
            "WHERE book_id = ? AND deleted = 0 AND number < ? "
            "ORDER BY number DESC, id DESC LIMIT 1",
            (book_id, chapter_number),
        ).fetchone()
        if prev_ch_row is not None:
            prev_ch_id = int(prev_ch_row["id"])
            prev_ai_rows = connection.execute(
                "SELECT f.id, f.label, f.content "
                "FROM foreshadow f "
                "JOIN foreshadow_event fe ON fe.foreshadow_id = f.id "
                "WHERE f.book_id = ? AND f.deleted = 0 AND f.source = 'ai' "
                "AND fe.chapter_id = ? AND fe.action = 'plant' AND fe.source = 'ai' "
                "ORDER BY f.id ASC",
                (book_id, prev_ch_id),
            ).fetchall()
            for p_row in prev_ai_rows:
                norm_lbl = _normalize_debt_label(_display_foreshadow_label(dict(p_row)))
                if norm_lbl:
                    existing_debt_norm_map.setdefault(norm_lbl, int(p_row["id"]))

        accepted_new_debt_norms: set[str] = set()
        accepted_new_debt_count = 0

        for item in valid_new_debts:
            kind_val = str(item["kind"])
            label_nfc = _to_nfc(str(item["label"])).strip()
            note_val = _to_nfc(str(item.get("note") or "")).strip()
            quote_nfc = _to_nfc(str(item["quote"])).strip()
            holder_cid = (
                int(item["holder"].split("-", 1)[1])
                if isinstance(item.get("holder"), str)
                else None
            )
            ev_row = _resolve_event_row(item)
            ev_id, _ = _resolve_event(item)

            # 1) Nhịp đời thường
            ev_sc_idx = ev_row["scene_index"] if ev_row is not None else None
            if (
                has_approved_plan
                and ev_sc_idx is not None
                and int(ev_sc_idx) in scene_beats_by_index
            ):
                sc_beats = scene_beats_by_index[int(ev_sc_idx)]
                has_debt_act = any(
                    isinstance(b.get("debt_actions"), list) and len(b["debt_actions"]) > 0
                    for b in sc_beats
                )
                if (
                    sc_beats
                    and all(b.get("kind") == "life" for b in sc_beats)
                    and not has_debt_act
                ):
                    msg = f'Nợ mới "{label_nfc}" sinh từ cảnh đời thường; mã bỏ.'
                    dropped.append({"code": "U7", "message": msg})
                    plot_findings.append(
                        {
                            "source": "plot",
                            "rule_id": "U7",
                            "severity": "observe",
                            "excerpt": quote_nfc[:300],
                            "advice": msg,
                        }
                    )
                    continue

            # 2) Trùng nhãn
            norm_lbl = _normalize_debt_label(label_nfc)
            dup_id = existing_debt_norm_map.get(norm_lbl)
            if dup_id is not None:
                msg = f'Nợ mới "{label_nfc}" trùng nợ D-{dup_id} đang có; mã bỏ.'
                dropped.append({"code": "U7", "message": msg})
                plot_findings.append(
                    {
                        "source": "plot",
                        "rule_id": "U7",
                        "severity": "observe",
                        "excerpt": quote_nfc[:300],
                        "advice": msg,
                    }
                )
                continue
            if norm_lbl and norm_lbl in accepted_new_debt_norms:
                msg = f'Nợ mới "{label_nfc}" trùng một nợ mới khác của chương này; mã bỏ.'
                dropped.append({"code": "U7", "message": msg})
                plot_findings.append(
                    {
                        "source": "plot",
                        "rule_id": "U7",
                        "severity": "observe",
                        "excerpt": quote_nfc[:300],
                        "advice": msg,
                    }
                )
                continue

            # 3) Trần 2 nợ mới mỗi chương
            if accepted_new_debt_count >= 2:
                msg = f'Nợ mới "{label_nfc}" vượt trần 2 nợ mới mỗi chương; mã bỏ.'
                dropped.append({"code": "U7", "message": msg})
                plot_findings.append(
                    {
                        "source": "plot",
                        "rule_id": "U7",
                        "severity": "observe",
                        "excerpt": quote_nfc[:300],
                        "advice": msg,
                    }
                )
                continue

            # 4) Nhận nợ mới
            due_by_chap: int | None = None
            if kind_val == "question":
                raw_horizon = item.get("horizon")
                h_clean = _to_nfc(raw_horizon).strip() if isinstance(raw_horizon, str) else ""
                if h_clean == "next":
                    due_by_chap = chapter_number + 1
                elif h_clean == "long":
                    due_by_chap = None
                else:
                    due_by_chap = chapter_number + 3

            content_val = note_val if note_val else label_nfc
            cur_fs = connection.execute(
                "INSERT INTO foreshadow ("
                "book_id, content, status, planted_chapter_number, resolved_chapter_number, "
                "kind, label, weight, holder_character_id, payoff_plan, key_terms, "
                "earliest_chapter_number, after_plot_unit_id, due_by_chapter_number, "
                "remind_every, long_running, nurture_min_plants, nurture_min_chapters, "
                "story_fact_id, source, deleted"
                ") VALUES (?, ?, 'open', ?, NULL, ?, ?, 'minor', ?, '', '[]', "
                "NULL, NULL, ?, NULL, 0, NULL, NULL, NULL, 'ai', 0)",
                (
                    book_id,
                    content_val,
                    chapter_number,
                    kind_val,
                    label_nfc,
                    holder_cid,
                    due_by_chap,
                ),
            )
            new_fs_id = int(cur_fs.lastrowid)
            after_fs = _fetch_row_dict(
                connection, "foreshadow", _FORESHADOW_COLUMNS, new_fs_id
            )
            assert after_fs is not None
            _insert_ledger_change_in_tx(
                connection,
                chapter_version_id,
                "foreshadow",
                new_fs_id,
                "insert",
                None,
                after_fs,
                now_iso,
            )

            cur_fe = connection.execute(
                "INSERT INTO foreshadow_event ("
                "foreshadow_id, chapter_id, chapter_version_id, action, quote, "
                "source, plant_mode, payoff_mode, created_at"
                ") VALUES (?, ?, ?, 'plant', ?, 'ai', NULL, NULL, ?)",
                (new_fs_id, chapter_id, chapter_version_id, quote_nfc, now_iso),
            )
            new_fe_id = int(cur_fe.lastrowid)
            after_fe = _fetch_row_dict(
                connection, "foreshadow_event", _FORESHADOW_EVENT_COLUMNS, new_fe_id
            )
            assert after_fe is not None
            _insert_ledger_change_in_tx(
                connection,
                chapter_version_id,
                "foreshadow_event",
                new_fe_id,
                "insert",
                None,
                after_fe,
                now_iso,
            )

            if ev_id is not None:
                connection.execute(
                    "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                    "VALUES (?, 'foreshadow', ?, ?, 'plant')",
                    (ev_id, new_fs_id, chapter_version_id),
                )

            if norm_lbl:
                accepted_new_debt_norms.add(norm_lbl)
            accepted_new_debt_count += 1

    replace_findings(connection, chapter_version_id, "plot", plot_findings)

    # B7: Dò chữ lạ trong các trường chữ AI viết vào sổ (chỉ báo mức observe)
    from app.style_check.foreign_script import scan_foreign_script

    state_foreign_findings: list[dict[str, Any]] = []
    state_texts_to_scan: list[tuple[str, str]] = []
    for it in valid_states:
        if isinstance(it.get("new_value"), str) and it["new_value"].strip():
            state_texts_to_scan.append(
                (f"tình trạng {it.get('attr_key')}", str(it["new_value"]))
            )
    for it in valid_relations:
        if isinstance(it.get("note"), str) and it["note"].strip():
            state_texts_to_scan.append(("ghi chú quan hệ", str(it["note"])))
    for it in valid_goals:
        if isinstance(it.get("text"), str) and it["text"].strip():
            state_texts_to_scan.append(("mục tiêu nhân vật", str(it["text"])))
    for it in valid_thread_updates:
        if isinstance(it.get("note"), str) and it["note"].strip():
            state_texts_to_scan.append(("ghi chú tuyến truyện", str(it["note"])))
    for it in valid_new_debts:
        if isinstance(it.get("label"), str) and it["label"].strip():
            state_texts_to_scan.append(("tên nợ truyện mới", str(it["label"])))
        if isinstance(it.get("note"), str) and it["note"].strip():
            state_texts_to_scan.append(("ghi chú nợ truyện mới", str(it["note"])))
    for it in valid_bond_proposals:
        if isinstance(it.get("shared_history"), str) and it["shared_history"].strip():
            state_texts_to_scan.append(("chuyện chung thẻ đôi", str(it["shared_history"])))
        for dir_key in ("a_to_b", "b_to_a"):
            dir_obj = it.get(dir_key)
            if isinstance(dir_obj, dict):
                for sub_k in ("bond_role", "note"):
                    val_s = dir_obj.get(sub_k)
                    if isinstance(val_s, str) and val_s.strip():
                        state_texts_to_scan.append(("thẻ đôi đề xuất", val_s))
    for label_txt, raw_val in state_texts_to_scan:
        for hit in scan_foreign_script(raw_val):
            state_foreign_findings.append(
                {
                    "source": "state",
                    "rule_id": "FOREIGN_SCRIPT_STATE",
                    "error_code": "FOREIGN_SCRIPT",
                    "severity": "observe",
                    "excerpt": _to_nfc(raw_val).strip()[:300],
                    "advice": f"Trường {label_txt} có chữ không phải tiếng Việt: {hit['snippet']}.",
                }
            )
    replace_findings(
        connection,
        chapter_version_id,
        "state",
        state_foreign_findings,
        rule_id="FOREIGN_SCRIPT_STATE",
    )

    return {
        "applied": applied,
        "skipped_same": skipped_same,
        "dropped": dropped,
    }


def apply_update_state(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int,
    data: Any,
) -> dict[str, Any]:
    """Kiểm từng mục và áp thay đổi sổ nhân vật trong một giao dịch duy nhất."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    version = get_chapter_version(connection, chapter_version_id)
    if version is None or int(version["chapter_id"]) != int(chapter_id):
        raise _tag_error(
            LookupError(f"Không tìm thấy phiên bản chương có id={chapter_version_id}."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )

    try:
        result = _apply_update_state_in_tx(connection, chapter, version, data)
        connection.commit()
        return result
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise


def _parse_json_field(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _ledger_pair_key(
    target_table: str,
    row_dict: dict[str, Any],
) -> tuple[Any, ...] | None:
    obj = _parse_json_field(row_dict.get("after_json")) or _parse_json_field(
        row_dict.get("before_json")
    )
    if obj is None:
        return None
    if target_table == "state_row":
        return (obj.get("subject_character_id"), obj.get("attr_key"))
    if target_table == "relation":
        return (obj.get("from_character_id"), obj.get("to_character_id"))
    if target_table == "address_term":
        return (
            obj.get("speaker_character_id"),
            obj.get("listener_character_id"),
        )
    return None


def _parse_json_list(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            return []
    return []


def _core_change_pair_key(lc: dict[str, Any]) -> tuple[int, str] | None:
    table = str(lc["target_table"])
    obj = _parse_json_field(lc.get("after_json"))
    if obj is None:
        return None
    if table == "character" and "core_field" in obj:
        return (int(lc["target_id"]), str(obj["core_field"]))
    if table == "character_core_version" and "character_id" in obj and "field" in obj:
        cid = obj.get("character_id")
        if _is_int(cid):
            return (int(cid), str(obj["field"]))
    return None


def _resolve_undo_group(
    connection: sqlite3.Connection,
    lc: dict[str, Any],
) -> list[dict[str, Any]]:
    """Trả danh sách dòng cần hoàn tác theo thứ tự thực hiện (insert trước, close/update sau nếu là cặp)."""
    table = str(lc["target_table"])
    action = str(lc["action"])
    cv_id = lc.get("chapter_version_id")
    lc_id = int(lc["id"])
    lc_origin = str(lc.get("origin") or "ledger")

    if cv_id is None:
        return [lc]

    if table == "character_core_version" and action == "insert":
        key = _core_change_pair_key(lc)
        if key is not None:
            cur = connection.execute(
                f"SELECT {_LEDGER_CHANGE_COLUMNS} FROM ledger_change "
                "WHERE chapter_version_id = ? AND id < ? "
                "ORDER BY id DESC LIMIT 1",
                (cv_id, lc_id),
            )
            prev_raw = cur.fetchone()
            if prev_raw is not None:
                prev = _row_to_dict(cur, prev_raw)
                if (
                    prev["target_table"] == "character"
                    and prev["action"] == "update"
                    and int(prev["undone"]) == 0
                    and str(prev.get("origin") or "ledger") == lc_origin
                    and _core_change_pair_key(prev) == key
                ):
                    return [lc, prev]
        return [lc]

    if table == "character" and action == "update":
        key = _core_change_pair_key(lc)
        if key is not None:
            cur = connection.execute(
                f"SELECT {_LEDGER_CHANGE_COLUMNS} FROM ledger_change "
                "WHERE chapter_version_id = ? AND id > ? "
                "ORDER BY id ASC LIMIT 1",
                (cv_id, lc_id),
            )
            next_raw = cur.fetchone()
            if next_raw is not None:
                nxt = _row_to_dict(cur, next_raw)
                if (
                    nxt["target_table"] == "character_core_version"
                    and nxt["action"] == "insert"
                    and int(nxt["undone"]) == 0
                    and str(nxt.get("origin") or "ledger") == lc_origin
                    and _core_change_pair_key(nxt) == key
                ):
                    return [nxt, lc]
        return [lc]

    if table == "character_pair" and action == "insert" and lc_origin == "proposal":
        pair_obj = _parse_json_field(lc.get("after_json")) or _parse_json_field(lc.get("before_json")) or {}
        f_id = pair_obj.get("first_character_id")
        s_id = pair_obj.get("second_character_id")
        if _is_int(f_id) and _is_int(s_id):
            canon_pair = {int(f_id), int(s_id)}
            cur = connection.execute(
                f"SELECT {_LEDGER_CHANGE_COLUMNS} FROM ledger_change "
                "WHERE chapter_version_id = ? AND id > ? "
                "AND origin = 'proposal' AND undone = 0 "
                "ORDER BY id ASC",
                (cv_id, lc_id),
            )
            rel_inserts: list[dict[str, Any]] = []
            rel_others: list[dict[str, Any]] = []
            for r_raw in cur.fetchall():
                r_item = _row_to_dict(cur, r_raw)
                if r_item["target_table"] != "relation":
                    continue
                r_obj = _parse_json_field(r_item.get("after_json")) or _parse_json_field(r_item.get("before_json")) or {}
                rf = r_obj.get("from_character_id")
                rt = r_obj.get("to_character_id")
                if _is_int(rf) and _is_int(rt) and {int(rf), int(rt)} == canon_pair:
                    if r_item["action"] == "insert":
                        rel_inserts.append(r_item)
                    else:
                        rel_others.append(r_item)
            if rel_inserts or rel_others:
                return [*rel_inserts, *rel_others, lc]
        return [lc]

    if table == "relation" and lc_origin == "proposal":
        rel_key = _ledger_pair_key("relation", lc)
        if rel_key is not None and _is_int(rel_key[0]) and _is_int(rel_key[1]):
            canon_pair = {int(rel_key[0]), int(rel_key[1])}
            cur = connection.execute(
                f"SELECT {_LEDGER_CHANGE_COLUMNS} FROM ledger_change "
                "WHERE chapter_version_id = ? AND id < ? "
                "AND target_table = 'character_pair' AND action = 'insert' "
                "AND origin = 'proposal' AND undone = 0 "
                "ORDER BY id DESC",
                (cv_id, lc_id),
            )
            for p_raw in cur.fetchall():
                p_item = _row_to_dict(cur, p_raw)
                p_obj = _parse_json_field(p_item.get("after_json")) or _parse_json_field(p_item.get("before_json")) or {}
                pf = p_obj.get("first_character_id")
                ps = p_obj.get("second_character_id")
                if _is_int(pf) and _is_int(ps) and {int(pf), int(ps)} == canon_pair:
                    return _resolve_undo_group(connection, p_item)

    if table not in ("state_row", "relation", "address_term"):
        return [lc]

    key = _ledger_pair_key(table, lc)
    if key is None:
        return [lc]

    if action == "insert":
        cur = connection.execute(
            f"SELECT {_LEDGER_CHANGE_COLUMNS} FROM ledger_change "
            "WHERE chapter_version_id = ? AND id < ? "
            "ORDER BY id DESC LIMIT 1",
            (cv_id, lc_id),
        )
        prev_raw = cur.fetchone()
        if prev_raw is not None:
            prev = _row_to_dict(cur, prev_raw)
            if (
                prev["action"] == "close"
                and int(prev["undone"]) == 0
                and prev["target_table"] == table
                and str(prev.get("origin") or "ledger") == lc_origin
                and _ledger_pair_key(table, prev) == key
            ):
                return [lc, prev]
    elif action == "close":
        cur = connection.execute(
            f"SELECT {_LEDGER_CHANGE_COLUMNS} FROM ledger_change "
            "WHERE chapter_version_id = ? AND id > ? "
            "ORDER BY id ASC LIMIT 1",
            (cv_id, lc_id),
        )
        next_raw = cur.fetchone()
        if next_raw is not None:
            nxt = _row_to_dict(cur, next_raw)
            if (
                nxt["action"] == "insert"
                and int(nxt["undone"]) == 0
                and nxt["target_table"] == table
                and str(nxt.get("origin") or "ledger") == lc_origin
                and _ledger_pair_key(table, nxt) == key
            ):
                return [nxt, lc]

    return [lc]


def _check_character_not_changed_later(
    current: dict[str, Any],
    after_obj: dict[str, Any],
) -> None:
    if int(current.get("deleted") or 0) != 0:
        raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")
    if "core_field" in after_obj:
        f_key = str(after_obj["core_field"])
        cur_core = _parse_json_field(current.get("core_json")) or {}
        cur_raw = cur_core.get(f_key)
        cur_val = _to_nfc(cur_raw) if isinstance(cur_raw, str) else ""
        after_raw = after_obj.get("value")
        after_val = _to_nfc(after_raw) if isinstance(after_raw, str) else ""
        if cur_val != after_val:
            raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")
        return
    if "aliases" in after_obj:
        cur_aliases = _parse_json_list(current.get("aliases"))
        after_aliases = _parse_json_list(after_obj.get("aliases"))
        if cur_aliases != after_aliases:
            raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")
        return
    raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")


def _check_not_changed_later(
    connection: sqlite3.Connection,
    lc: dict[str, Any],
) -> None:
    table = str(lc["target_table"])
    action = str(lc["action"])
    target_id = int(lc["target_id"])
    after_obj = _parse_json_field(lc.get("after_json"))
    if after_obj is None:
        raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")

    col_map = {
        "state_row": _STATE_ROW_COLUMNS,
        "relation": _RELATION_COLUMNS,
        "character_goal": _GOAL_COLUMNS,
        "address_term": _ADDRESS_TERM_COLUMNS,
        "character_knowledge": _CHARACTER_KNOWLEDGE_COLUMNS,
        "plot_thread": _PLOT_THREAD_COLUMNS,
        "foreshadow": _FORESHADOW_COLUMNS,
        "foreshadow_event": _FORESHADOW_EVENT_COLUMNS,
        "character": _CHARACTER_COLUMNS,
        "character_core_version": _CHARACTER_CORE_VERSION_COLUMNS,
        "lore_entry": _LORE_ENTRY_COLUMNS,
        "plot_unit": _PLOT_UNIT_COLUMNS,
        "character_pair": _CHARACTER_PAIR_COLUMNS,
    }
    if table not in col_map:
        raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")

    current = _fetch_row_dict(connection, table, col_map[table], target_id)
    if current is None:
        if action == "insert" and table in _INSERT_MISSING_OK_TABLES:
            return
        raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")

    if table == "character":
        _check_character_not_changed_later(current, after_obj)
        return

    for col in _SUBSEQUENT_CHANGE_FIELDS[table]:
        if current.get(col) != after_obj.get(col):
            raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")

    if table == "lore_entry":
        child_row = connection.execute(
            "SELECT 1 FROM lore_entry WHERE parent_id = ? LIMIT 1",
            (target_id,),
        ).fetchone()
        if child_row is not None:
            raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")


def _revert_character_in_tx(
    connection: sqlite3.Connection,
    target_id: int,
    before_obj: dict[str, Any],
) -> None:
    if "core_field" in before_obj:
        row = connection.execute(
            "SELECT core_json FROM character WHERE id = ?",
            (target_id,),
        ).fetchone()
        if row is None:
            raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")
        core_dict = _parse_json_field(row[0]) or {}
        f_key = str(before_obj["core_field"])
        old_raw = before_obj.get("value")
        old_val = _to_nfc(old_raw) if isinstance(old_raw, str) else ""
        if old_val == "":
            core_dict.pop(f_key, None)
        else:
            core_dict[f_key] = old_val
        connection.execute(
            "UPDATE character SET core_json = ? WHERE id = ?",
            (_to_nfc(json.dumps(core_dict, ensure_ascii=False)), target_id),
        )
        return

    if "aliases" in before_obj:
        aliases_val = _parse_json_list(before_obj.get("aliases"))
        connection.execute(
            "UPDATE character SET aliases = ? WHERE id = ?",
            (_to_nfc(json.dumps(aliases_val, ensure_ascii=False)), target_id),
        )
        return

    raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")


def _revert_single_ledger_change_in_tx(
    connection: sqlite3.Connection,
    lc: dict[str, Any],
) -> None:
    table = str(lc["target_table"])
    target_id = int(lc["target_id"])
    action = str(lc["action"])
    cv_id = lc.get("chapter_version_id")

    if table == "character_goal":
        if cv_id is not None:
            connection.execute(
                "DELETE FROM event_link "
                "WHERE target_table = 'character_goal' AND target_id = ? AND chapter_version_id = ?",
                (target_id, int(cv_id)),
            )
        elif action == "insert":
            connection.execute(
                "DELETE FROM event_link WHERE target_table = 'character_goal' AND target_id = ?",
                (target_id,),
            )
        else:
            connection.execute(
                "DELETE FROM event_link "
                "WHERE target_table = 'character_goal' AND target_id = ? AND chapter_version_id IS NULL",
                (target_id,),
            )

    if table == "character_knowledge":
        before_obj_ck = _parse_json_field(lc.get("before_json"))
        if (
            before_obj_ck is not None
            and "reader_knows_from_chapter_number" in before_obj_ck
            and before_obj_ck["reader_knows_from_chapter_number"] is None
        ):
            sf_id = before_obj_ck.get("story_fact_id")
            if _is_int(sf_id):
                connection.execute(
                    "UPDATE story_fact SET reader_knows_from_chapter_number = NULL WHERE id = ?",
                    (int(sf_id),),
                )

    if action == "insert":
        if table in ("lore_entry", "foreshadow"):
            connection.execute(
                "DELETE FROM author_edit WHERE target_table = ? AND target_id = ?",
                (table, target_id),
            )
        if table == "lore_entry":
            _detach_removed_ids(connection, "lore_entry", "parent_id", [target_id])
        connection.execute(f"DELETE FROM {table} WHERE id = ?", (target_id,))
    elif action in ("close", "update"):
        before_obj = _parse_json_field(lc.get("before_json"))
        if before_obj is None:
            raise _tag_error(ValueError(_ERR_CHANGED_LATER), "lg_locked")
        if table == "state_row":
            connection.execute(
                "UPDATE state_row SET value = ?, valid_to_day = ?, to_chapter_number = ? "
                "WHERE id = ?",
                (
                    before_obj.get("value"),
                    before_obj.get("valid_to_day"),
                    before_obj.get("to_chapter_number"),
                    target_id,
                ),
            )
        elif table == "relation":
            cols = [
                col
                for col in _SUBSEQUENT_CHANGE_FIELDS["relation"]
                if col in before_obj
            ]
            if cols:
                assignments = ", ".join(f"{col} = ?" for col in cols)
                params = [before_obj.get(col) for col in cols]
                params.append(target_id)
                connection.execute(
                    f"UPDATE relation SET {assignments} WHERE id = ?",
                    params,
                )
        elif table == "character_goal":
            connection.execute(
                "UPDATE character_goal SET content = ?, status = ?, closed_chapter_number = ? "
                "WHERE id = ?",
                (
                    before_obj.get("content"),
                    before_obj.get("status"),
                    before_obj.get("closed_chapter_number"),
                    target_id,
                ),
            )
        elif table == "address_term":
            cols = [
                col
                for col in _SUBSEQUENT_CHANGE_FIELDS["address_term"]
                if col in before_obj
            ]
            if cols:
                assignments = ", ".join(f"{col} = ?" for col in cols)
                params: list[Any] = [before_obj.get(col) for col in cols]
                params.append(target_id)
                connection.execute(
                    f"UPDATE address_term SET {assignments} WHERE id = ?",
                    params,
                )
        elif table == "character_knowledge":
            connection.execute(
                "UPDATE character_knowledge "
                "SET status = ?, belief_text = ?, how = ?, since_day = ?, "
                "source_story_event_id = ?, told_by_character_id = ?, via = ?, "
                "source = ?, created_at = ?, updated_at = ? "
                "WHERE id = ?",
                (
                    before_obj.get("status"),
                    before_obj.get("belief_text", ""),
                    before_obj.get("how"),
                    before_obj.get("since_day"),
                    before_obj.get("source_story_event_id"),
                    before_obj.get("told_by_character_id"),
                    before_obj.get("via"),
                    before_obj.get("source"),
                    before_obj.get("created_at"),
                    before_obj.get("updated_at"),
                    target_id,
                ),
            )
        elif table == "plot_thread":
            connection.execute(
                "UPDATE plot_thread "
                "SET status = ?, opened_chapter_number = ?, closed_chapter_number = ?, "
                "last_progress_chapter_number = ? "
                "WHERE id = ?",
                (
                    before_obj.get("status"),
                    before_obj.get("opened_chapter_number"),
                    before_obj.get("closed_chapter_number"),
                    before_obj.get("last_progress_chapter_number"),
                    target_id,
                ),
            )
        elif table == "foreshadow":
            connection.execute(
                "UPDATE foreshadow "
                "SET status = ?, resolved_chapter_number = ? "
                "WHERE id = ?",
                (
                    before_obj.get("status"),
                    before_obj.get("resolved_chapter_number"),
                    target_id,
                ),
            )
        elif table == "character":
            _revert_character_in_tx(connection, target_id, before_obj)
        elif table == "plot_unit":
            connection.execute(
                "UPDATE plot_unit SET status = ? WHERE id = ?",
                (before_obj.get("status"), target_id),
            )
    connection.execute(
        "UPDATE ledger_change SET undone = 1 WHERE id = ?",
        (int(lc["id"]),),
    )


def _undo_ledger_change_in_tx(
    connection: sqlite3.Connection,
    ledger_change_id: int,
) -> dict[str, Any]:
    cur = connection.execute(
        f"SELECT {_LEDGER_CHANGE_COLUMNS} FROM ledger_change WHERE id = ?",
        (ledger_change_id,),
    )
    row = cur.fetchone()
    if row is None:
        raise _tag_error(
            ValueError(f"Không tìm thấy dòng nhật ký đổi sổ có id={ledger_change_id}."),
            "er_not_found",
            {"thing_key": "er_thing_ledger"},
        )
    lc = _row_to_dict(cur, row)
    if int(lc["undone"]) == 1:
        raise _tag_error(ValueError(_ERR_ALREADY_UNDONE), "lg_already")

    group = _resolve_undo_group(connection, lc)
    for item in group:
        _check_not_changed_later(connection, item)
    for item in group:
        _revert_single_ledger_change_in_tx(connection, item)

    return {"undone_ids": [int(item["id"]) for item in group]}


def undo_ledger_change(
    connection: sqlite3.Connection,
    ledger_change_id: int,
) -> dict[str, Any]:
    """Hoàn tác một dòng nhật ký đổi sổ (hoặc cả cặp đóng–mở đi kèm)."""
    try:
        result = _undo_ledger_change_in_tx(connection, ledger_change_id)
        connection.commit()
        return result
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise


def _extract_ledger_character_ids(
    lc: dict[str, Any],
    obj: dict[str, Any] | None,
) -> list[int]:
    table = str(lc["target_table"])
    raw_ids: list[Any] = []
    if table == "character":
        raw_ids.append(lc.get("target_id"))
    elif obj is not None:
        if table == "state_row":
            raw_ids.append(obj.get("subject_character_id"))
        elif table == "relation":
            raw_ids.extend([obj.get("from_character_id"), obj.get("to_character_id")])
        elif table in ("character_goal", "character_knowledge", "character_core_version"):
            raw_ids.append(obj.get("character_id"))
        elif table == "address_term":
            raw_ids.extend([obj.get("speaker_character_id"), obj.get("listener_character_id")])
        elif table == "character_pair":
            raw_ids.extend([obj.get("first_character_id"), obj.get("second_character_id")])
        elif table == "foreshadow":
            raw_ids.append(obj.get("holder_character_id"))
    out: list[int] = []
    seen: set[int] = set()
    for cid in raw_ids:
        if _is_int(cid) and int(cid) >= 1 and int(cid) not in seen:
            seen.add(int(cid))
            out.append(int(cid))
    return out


def _has_later_author_edit(
    connection: sqlite3.Connection,
    item: dict[str, Any],
) -> bool:
    table = str(item["target_table"])
    target_id = int(item["target_id"])
    created_at = str(item.get("created_at") or "")
    after_obj = _parse_json_field(item.get("after_json")) or {}
    core_field = (
        str(after_obj["core_field"])
        if table == "character" and "core_field" in after_obj
        else None
    )
    after_aliases = (
        _parse_json_list(after_obj.get("aliases"))
        if table == "character" and "aliases" in after_obj
        else None
    )
    after_val = (
        _to_nfc(after_obj.get("value"))
        if table == "character" and isinstance(after_obj.get("value"), str)
        else ""
    )

    rows = connection.execute(
        "SELECT field, action, before_json, after_json, created_at "
        "FROM author_edit "
        "WHERE target_table = ? AND target_id = ? AND action <> 'create' "
        "AND julianday(created_at) >= julianday(?) "
        "ORDER BY id DESC",
        (table, target_id, created_at),
    ).fetchall()
    if not rows:
        return False

    for r in rows:
        ae_action = str(r["action"] or "")
        ae_field = r["field"]
        ae_ts = str(r["created_at"] or "")
        # Cùng giây nguyên: chỉ tính nếu nội dung sau sửa khác trạng thái ledger_change vừa ghi
        # (tránh nhận nhầm lần sửa tay trước đó trong cùng giây).
        same_second = ae_ts[:19] == created_at[:19]
        if table == "character":
            if ae_action == "delete":
                return True
            if core_field is not None:
                if ae_field != core_field:
                    continue
                if same_second:
                    ae_after = _parse_json_field(r["after_json"])
                    if isinstance(ae_after, str) and _to_nfc(ae_after) == after_val:
                        continue
                return True
            if after_aliases is not None:
                if ae_field != "aliases":
                    continue
                if same_second:
                    ae_after = _parse_json_field(r["after_json"])
                    if isinstance(ae_after, list) and _parse_json_list(ae_after) == after_aliases:
                        continue
                return True
            return True
        if not same_second:
            return True
        return True
    return False


def _compute_ledger_undo_lock(
    connection: sqlite3.Connection,
    lc: dict[str, Any],
) -> tuple[bool, str | None]:
    if int(lc["undone"]) == 1:
        return False, None
    group = _resolve_undo_group(connection, lc)
    blocked = False
    for item in group:
        try:
            _check_not_changed_later(connection, item)
        except ValueError:
            blocked = True
            break
    if not blocked:
        return False, None
    for item in group:
        if _has_later_author_edit(connection, item):
            return True, "author_edit"
    return True, "changed_later"


def list_chapter_ledger_changes(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi dòng nhật ký đổi sổ theo chương kèm nhóm, khóa hoàn tác và character_ids."""
    if not _is_int(chapter_id) or chapter_id < 1:
        raise ValueError(f"Mã chương không hợp lệ: '{chapter_id}'.")

    chap_row = connection.execute(
        "SELECT id, deleted FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if chap_row is None or int(chap_row["deleted"]) != 0:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    latest_row = connection.execute(
        "SELECT MAX(cv.id) FROM chapter_version cv "
        "JOIN ledger_change lc ON lc.chapter_version_id = cv.id "
        "WHERE cv.chapter_id = ? AND lc.proposal_id IS NULL AND lc.origin <> 'proposal'",
        (chapter_id,),
    ).fetchone()
    latest_non_proposal_cv_id = (
        int(latest_row[0]) if latest_row is not None and latest_row[0] is not None else None
    )

    if latest_non_proposal_cv_id is not None:
        cur = connection.execute(
            "SELECT lc.id, lc.chapter_version_id, lc.target_table, lc.target_id, "
            "lc.action, lc.before_json, lc.after_json, lc.undone, lc.origin, lc.created_at, "
            "lc.proposal_id, p.kind AS proposal_kind, "
            "lc.accept_batch_id, ab.created_at AS accept_batch_created_at "
            "FROM ledger_change lc "
            "JOIN chapter_version cv ON cv.id = lc.chapter_version_id "
            "LEFT JOIN proposal p ON p.id = lc.proposal_id "
            "LEFT JOIN accept_batch ab ON ab.id = lc.accept_batch_id "
            "WHERE cv.chapter_id = ? "
            "AND ((lc.proposal_id IS NOT NULL OR lc.origin = 'proposal') "
            "OR (lc.chapter_version_id = ? AND lc.proposal_id IS NULL AND lc.origin <> 'proposal')) "
            "ORDER BY lc.id ASC",
            (chapter_id, latest_non_proposal_cv_id),
        )
    else:
        cur = connection.execute(
            "SELECT lc.id, lc.chapter_version_id, lc.target_table, lc.target_id, "
            "lc.action, lc.before_json, lc.after_json, lc.undone, lc.origin, lc.created_at, "
            "lc.proposal_id, p.kind AS proposal_kind, "
            "lc.accept_batch_id, ab.created_at AS accept_batch_created_at "
            "FROM ledger_change lc "
            "JOIN chapter_version cv ON cv.id = lc.chapter_version_id "
            "LEFT JOIN proposal p ON p.id = lc.proposal_id "
            "LEFT JOIN accept_batch ab ON ab.id = lc.accept_batch_id "
            "WHERE cv.chapter_id = ? "
            "AND (lc.proposal_id IS NOT NULL OR lc.origin = 'proposal') "
            "ORDER BY lc.id ASC",
            (chapter_id,),
        )

    raw_rows = [_row_to_dict(cur, r) for r in cur.fetchall()]
    if not raw_rows:
        return []

    labeled = _build_ledger_change_subject_labels(connection, raw_rows)
    out: list[dict[str, Any]] = []
    for row in labeled:
        proposal_id = int(row["proposal_id"]) if row.get("proposal_id") is not None else None
        proposal_kind = str(row["proposal_kind"]) if row.get("proposal_kind") else None
        accept_batch_id = (
            int(row["accept_batch_id"]) if row.get("accept_batch_id") is not None else None
        )
        accept_batch_created_at = (
            str(row["accept_batch_created_at"]) if row.get("accept_batch_created_at") else None
        )
        origin = str(row.get("origin") or "ledger")

        if accept_batch_id is not None:
            change_group = "batch"
        elif proposal_kind == "update_state_bundle":
            change_group = "bundle"
        elif proposal_id is not None or origin == "proposal":
            change_group = "single"
        else:
            change_group = "ai_update"

        undo_locked, undo_lock_reason = _compute_ledger_undo_lock(connection, row)
        obj = _parse_json_field(row.get("after_json")) or _parse_json_field(row.get("before_json"))
        character_ids = _extract_ledger_character_ids(row, obj)

        out.append(
            {
                **row,
                "proposal_id": proposal_id,
                "proposal_kind": proposal_kind,
                "accept_batch_id": accept_batch_id,
                "accept_batch_created_at": accept_batch_created_at,
                "change_group": change_group,
                "undo_locked": undo_locked,
                "undo_lock_reason": undo_lock_reason,
                "character_ids": character_ids,
            }
        )
    return out


def undo_accept_batch(
    connection: sqlite3.Connection,
    accept_batch_id: int,
) -> dict[str, Any]:
    """Hoàn tác cả lượt nhận nhiều mục trong một giao dịch; mục nào đã đổi tiếp thì giữ nguyên."""
    if not _is_int(accept_batch_id) or accept_batch_id < 1:
        raise ValueError(f"Mã lượt nhận không hợp lệ: '{accept_batch_id}'.")

    batch_row = connection.execute(
        "SELECT id, chapter_id, created_at FROM accept_batch WHERE id = ?",
        (accept_batch_id,),
    ).fetchone()
    if batch_row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy lượt nhận có id={accept_batch_id}."),
            "er_not_found",
            {"thing_key": "er_thing_ledger"},
        )

    cur = connection.execute(
        f"SELECT {_LEDGER_CHANGE_COLUMNS}, proposal_id FROM ledger_change "
        "WHERE accept_batch_id = ? AND proposal_id IS NOT NULL "
        "ORDER BY id DESC",
        (accept_batch_id,),
    )
    rows = [_row_to_dict(cur, r) for r in cur.fetchall()]

    # Gom theo proposal_id giữ thứ tự ngược chiều ghi (mục nhận sau hoàn tác trước).
    ordered_pids: list[int] = []
    rows_by_pid: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        pid = int(r["proposal_id"])
        if pid not in rows_by_pid:
            ordered_pids.append(pid)
            rows_by_pid[pid] = []
        rows_by_pid[pid].append(r)

    undone_proposal_ids: list[int] = []
    kept_proposal_ids: list[int] = []

    try:
        for pid in ordered_pids:
            active_rows = [r for r in rows_by_pid[pid] if int(r["undone"]) == 0]
            if not active_rows:
                continue

            can_undo = True
            seen_check_ids: set[int] = set()
            for r in active_rows:
                group = _resolve_undo_group(connection, r)
                for item in group:
                    item_id = int(item["id"])
                    if item_id in seen_check_ids:
                        continue
                    seen_check_ids.add(item_id)
                    try:
                        _check_not_changed_later(connection, item)
                    except ValueError:
                        can_undo = False
                        break
                if not can_undo:
                    break

            if not can_undo:
                kept_proposal_ids.append(pid)
                continue

            for r in active_rows:
                r_id = int(r["id"])
                cur_undone = connection.execute(
                    "SELECT undone FROM ledger_change WHERE id = ?",
                    (r_id,),
                ).fetchone()
                if cur_undone is None or int(cur_undone[0]) == 1:
                    continue
                _undo_ledger_change_in_tx(connection, r_id)

            connection.execute(
                "UPDATE proposal SET status = 'pending' WHERE id = ?",
                (pid,),
            )
            undone_proposal_ids.append(pid)

        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    return {
        "accept_batch_id": accept_batch_id,
        "undone_proposal_ids": undone_proposal_ids,
        "kept_proposal_ids": kept_proposal_ids,
    }


def _undo_chapter_version_changes_in_tx(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    origin: str | None = None,
    stats: dict[str, Any] | None = None,
) -> tuple[int, int]:
    if origin is None:
        cur = connection.execute(
            f"SELECT {_LEDGER_CHANGE_COLUMNS} FROM ledger_change "
            "WHERE chapter_version_id = ? AND undone = 0 "
            "ORDER BY id DESC",
            (chapter_version_id,),
        )
    else:
        cur = connection.execute(
            f"SELECT {_LEDGER_CHANGE_COLUMNS} FROM ledger_change "
            "WHERE chapter_version_id = ? AND undone = 0 AND origin = ? "
            "ORDER BY id DESC",
            (chapter_version_id, origin),
        )
    rows = [_row_to_dict(cur, r) for r in cur.fetchall()]
    visited_ids: set[int] = set()
    undone_count = 0
    skipped_count = 0

    for lc in rows:
        lc_id = int(lc["id"])
        if lc_id in visited_ids:
            continue
        latest = _fetch_row_dict(connection, "ledger_change", _LEDGER_CHANGE_COLUMNS, lc_id)
        if latest is None or int(latest["undone"]) == 1:
            continue

        group = _resolve_undo_group(connection, latest)
        group_ids = [int(item["id"]) for item in group]
        try:
            for item in group:
                _check_not_changed_later(connection, item)
        except ValueError as err:
            if str(err) == _ERR_CHANGED_LATER:
                visited_ids.update(group_ids)
                skipped_count += len(group_ids)
                if stats is not None:
                    stats["keep_groups"].append(
                        [
                            _snapshot_group_item_for_preview(connection, item)
                            for item in group
                        ]
                    )
                continue
            raise

        preview_items = (
            [
                _snapshot_group_item_for_preview(connection, item)
                for item in group
            ]
            if stats is not None
            else None
        )
        lore_removed_in_group = 0
        acts_reopened_in_group = 0
        for item in group:
            item_table = str(item["target_table"])
            item_action = str(item["action"])
            existed_before = False
            if item_table == "lore_entry" and item_action == "insert":
                existed_before = (
                    connection.execute(
                        "SELECT 1 FROM lore_entry WHERE id = ?",
                        (int(item["target_id"]),),
                    ).fetchone()
                    is not None
                )
            _revert_single_ledger_change_in_tx(connection, item)
            if item_table == "lore_entry" and item_action == "insert" and existed_before:
                lore_removed_in_group += 1
            elif item_table == "plot_unit" and item_action == "update":
                acts_reopened_in_group += 1
        if stats is not None:
            stats["lore_purged"] += lore_removed_in_group
            stats["acts_reopened"] += acts_reopened_in_group
            assert preview_items is not None
            stats["undo_groups"].append(preview_items)
        visited_ids.update(group_ids)
        undone_count += len(group_ids)

    connection.execute(
        "DELETE FROM event_link "
        "WHERE chapter_version_id = ? "
        "AND target_table IN ('plot_thread', 'foreshadow', 'story_fact')",
        (chapter_version_id,),
    )

    return undone_count, skipped_count


def undo_chapter_version_changes(
    connection: sqlite3.Connection,
    chapter_version_id: int,
) -> int:
    """Hoàn tác mọi dòng nhật ký chưa hoàn tác của một phiên bản theo id giảm dần."""
    try:
        undone_count, _ = _undo_chapter_version_changes_in_tx(
            connection, chapter_version_id
        )
        connection.commit()
        return undone_count
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise


def _snapshot_group_item_for_preview(
    connection: sqlite3.Connection,
    lc: dict[str, Any],
) -> dict[str, Any]:
    """Chụp thông tin mục sổ trước khi hoàn tác để dựng nhãn xem trước."""
    table = str(lc["target_table"])
    action = str(lc["action"])
    target_id = int(lc["target_id"])
    origin = str(lc.get("origin") or "ledger")
    after_obj = _parse_json_field(lc.get("after_json")) or {}
    before_obj = _parse_json_field(lc.get("before_json")) or {}
    existed = True
    if action == "insert" and table in _INSERT_MISSING_OK_TABLES:
        existed = (
            connection.execute(
                f"SELECT 1 FROM {table} WHERE id = ?",
                (target_id,),
            ).fetchone()
            is not None
        )

    def _char_name(cid: Any) -> str:
        if not _is_int(cid):
            return ""
        row = connection.execute(
            "SELECT name FROM character WHERE id = ?",
            (int(cid),),
        ).fetchone()
        return _to_nfc(str(row[0])).strip() if row is not None else f"Nhân vật #{int(cid)}"

    names: dict[str, str] = {}
    obj = after_obj or before_obj
    if table == "character":
        names["char_name"] = _char_name(target_id)
    elif table == "character_core_version":
        names["char_name"] = _char_name(obj.get("character_id"))
    elif table == "address_term":
        names["speaker_name"] = _char_name(obj.get("speaker_character_id"))
        names["listener_name"] = _char_name(obj.get("listener_character_id"))
    elif table == "character_pair":
        names["first_name"] = _char_name(obj.get("first_character_id"))
        names["second_name"] = _char_name(obj.get("second_character_id"))
    elif table == "lore_entry":
        title = _to_nfc(str(obj.get("title") or "")).strip()
        if not title:
            row = connection.execute(
                "SELECT title FROM lore_entry WHERE id = ?",
                (target_id,),
            ).fetchone()
            if row is not None:
                title = _to_nfc(str(row[0] or "")).strip()
        names["lore_title"] = title or f"#{target_id}"
    elif table == "plot_unit":
        names["act_title"] = _get_unit_display_title(connection, target_id) or f"Hồi #{target_id}"
    elif table == "foreshadow":
        d_label = _to_nfc(_display_foreshadow_label(obj)).strip()
        if not d_label:
            row = connection.execute(
                "SELECT label, content FROM foreshadow WHERE id = ?",
                (target_id,),
            ).fetchone()
            if row is not None:
                d_label = _to_nfc(
                    _display_foreshadow_label({"label": row[0], "content": row[1]})
                ).strip()
        names["debt_label"] = d_label
    elif table == "plot_thread":
        t_title = _to_nfc(str(obj.get("title") or "")).strip()
        if not t_title:
            row = connection.execute(
                "SELECT title FROM plot_thread WHERE id = ?",
                (target_id,),
            ).fetchone()
            if row is not None:
                t_title = _to_nfc(str(row[0] or "")).strip()
        names["thread_title"] = t_title

    return {
        "lc": lc,
        "table": table,
        "action": action,
        "target_id": target_id,
        "origin": origin,
        "after_obj": after_obj,
        "before_obj": before_obj,
        "existed": existed,
        "names": names,
    }


def _undo_chapter_consolidations_in_tx(
    connection: sqlite3.Connection,
    chapter_id: int,
    stats: dict[str, Any],
) -> int:
    """Hoàn tác mọi lần gộp chưa bỏ của hồi chứa chương và arc chứa hồi đó."""
    chap_row = connection.execute(
        "SELECT book_id, plot_unit_id FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if chap_row is None or chap_row["plot_unit_id"] is None:
        return 0

    book_id = int(chap_row["book_id"])
    act_id = int(chap_row["plot_unit_id"])
    act_row = connection.execute(
        "SELECT parent_id FROM plot_unit WHERE id = ?",
        (act_id,),
    ).fetchone()
    unit_ids: list[int] = [act_id]
    if act_row is not None and act_row["parent_id"] is not None:
        unit_ids.append(int(act_row["parent_id"]))

    units = list_plot_units(connection, book_id)
    display_title_by_id = {
        int(u["id"]): str(u.get("display_title") or f"#{int(u['id'])}")
        for u in units
    }
    level_by_id = {int(u["id"]): str(u.get("level") or "") for u in units}

    placeholders = ", ".join("?" for _ in unit_ids)
    cons_rows = connection.execute(
        f"SELECT id, plot_unit_id, level, before_json, after_json "
        f"FROM consolidation "
        f"WHERE undone = 0 AND plot_unit_id IN ({placeholders}) "
        f"ORDER BY id DESC",
        tuple(unit_ids),
    ).fetchall()

    consolidations_undone = 0
    for cons_row in cons_rows:
        cons_id = int(cons_row["id"])
        cons_unit_id = int(cons_row["plot_unit_id"])
        cons_level = str(cons_row["level"])
        unit_name = display_title_by_id.get(cons_unit_id, f"#{cons_unit_id}")

        before_obj = json.loads(str(cons_row["before_json"]))
        after_obj = json.loads(str(cons_row["after_json"]))

        for uid_str, after_fields in (after_obj.get("plot_unit") or {}).items():
            target_uid = int(uid_str)
            before_fields = (before_obj.get("plot_unit") or {}).get(uid_str, {})
            cur_pu = connection.execute(
                "SELECT summary, summary_so_far FROM plot_unit WHERE id = ?",
                (target_uid,),
            ).fetchone()
            if cur_pu is None:
                continue
            target_name = display_title_by_id.get(target_uid, unit_name)
            target_level = level_by_id.get(target_uid, cons_level)
            for field_name in ("summary", "summary_so_far"):
                if field_name not in after_fields:
                    continue
                after_val = after_fields[field_name]
                before_val = before_fields.get(field_name, "")
                if str(cur_pu[field_name]) == str(after_val):
                    connection.execute(
                        f"UPDATE plot_unit SET {field_name} = ? WHERE id = ?",
                        (before_val, target_uid),
                    )
                else:
                    if field_name == "summary":
                        field_desc = "tóm tắt hồi" if target_level == "act" else "tóm tắt arc"
                    else:
                        field_desc = "arc tới nay"
                    stats["consolidation_keep"].append(
                        f"Giữ (đã đổi sau đó): {field_desc} của {target_name}"
                    )

        after_book = after_obj.get("book") or {}
        if "summary_so_far" in after_book:
            before_book = before_obj.get("book") or {}
            cur_book = connection.execute(
                "SELECT summary_so_far FROM book WHERE id = ?",
                (book_id,),
            ).fetchone()
            if cur_book is not None:
                if str(cur_book["summary_so_far"]) == str(after_book["summary_so_far"]):
                    connection.execute(
                        "UPDATE book SET summary_so_far = ? WHERE id = ?",
                        (before_book.get("summary_so_far", ""), book_id),
                    )
                else:
                    stats["consolidation_keep"].append(
                        f"Giữ (đã đổi sau đó): tóm tắt toàn truyện của {unit_name}"
                    )

        for cid_str, after_now in (after_obj.get("character") or {}).items():
            target_cid = int(cid_str)
            before_now = (before_obj.get("character") or {}).get(cid_str, "")
            cur_char = connection.execute(
                "SELECT name, now_text FROM character WHERE id = ?",
                (target_cid,),
            ).fetchone()
            if cur_char is None:
                continue
            if str(cur_char["now_text"]) == str(after_now):
                connection.execute(
                    "UPDATE character SET now_text = ? WHERE id = ?",
                    (before_now, target_cid),
                )
            else:
                char_name = _to_nfc(str(cur_char["name"])).strip()
                stats["consolidation_keep"].append(
                    f'Giữ (đã đổi sau đó): thẻ "hiện tại" của {char_name} của {unit_name}'
                )

        # Bỏ các hồ sơ soạn sẵn (core_draft) thuộc lần gộp này (mọi trạng thái)
        connection.execute(
            "DELETE FROM proposal "
            "WHERE kind = 'core_draft' "
            "AND json_valid(payload_json) "
            "AND json_extract(payload_json, '$.consolidation_id') = ?",
            (cons_id,),
        )
        draft_cur = connection.execute(
            f"SELECT {_LEDGER_CHANGE_COLUMNS} FROM ledger_change "
            "WHERE undone = 0 AND origin = 'proposal' "
            "AND json_valid(after_json) "
            "AND json_extract(after_json, '$.consolidation_id') = ? "
            "ORDER BY id DESC",
            (cons_id,),
        )
        draft_rows = [_row_to_dict(draft_cur, r) for r in draft_cur.fetchall()]
        visited_draft_lc_ids: set[int] = set()
        for d_lc in draft_rows:
            d_lc_id = int(d_lc["id"])
            if d_lc_id in visited_draft_lc_ids:
                continue
            latest_lc = _fetch_row_dict(connection, "ledger_change", _LEDGER_CHANGE_COLUMNS, d_lc_id)
            if latest_lc is None or int(latest_lc["undone"]) == 1:
                continue
            group = _resolve_undo_group(connection, latest_lc)
            group_ids = [int(it["id"]) for it in group]
            try:
                for it in group:
                    _check_not_changed_later(connection, it)
            except ValueError as err:
                if str(err) == _ERR_CHANGED_LATER:
                    visited_draft_lc_ids.update(group_ids)
                    stats["keep_groups"].append(
                        [
                            _snapshot_group_item_for_preview(connection, it)
                            for it in group
                        ]
                    )
                    continue
                raise
            preview_items = [
                _snapshot_group_item_for_preview(connection, it)
                for it in group
            ]
            for it in group:
                _revert_single_ledger_change_in_tx(connection, it)
            stats["undo_groups"].append(preview_items)
            visited_draft_lc_ids.update(group_ids)

        connection.execute(
            "UPDATE consolidation SET undone = 1 WHERE id = ?",
            (cons_id,),
        )
        consolidations_undone += 1
        if cons_level == "act":
            stats["consolidation_undo"].append(
                f'Gộp {unit_name}: bỏ kết quả (tóm tắt hồi, thẻ "hiện tại", arc tới nay)'
            )
        else:
            stats["consolidation_undo"].append(
                f"Gộp {unit_name}: bỏ kết quả (tóm tắt arc, tóm tắt toàn truyện)"
            )

    return consolidations_undone


def _reset_chapter_ledger_in_tx(
    connection: sqlite3.Connection,
    chapter_id: int,
    purge: bool = False,
    stats: dict[str, Any] | None = None,
) -> dict[str, int]:
    """Phần lõi không commit của reset_chapter_ledger."""
    if stats is None:
        stats = {
            "lore_purged": 0,
            "acts_reopened": 0,
            "undo_groups": [],
            "keep_groups": [],
            "purged_new_chars": [],
            "outline_debts": [],
            "outline_threads": [],
            "outline_facts": [],
            "outline_chars": [],
            "consolidation_undo": [],
            "consolidation_keep": [],
        }

    undone_count = 0
    skipped_count = 0
    proposals_removed = 0
    characters_purged = 0
    threads_purged = 0
    debts_purged = 0
    facts_purged = 0
    had_ledger_version = False

    ver_rows = connection.execute(
        "SELECT DISTINCT cv.id AS chapter_version_id "
        "FROM chapter_version cv "
        "WHERE cv.chapter_id = ? "
        "AND ("
        "EXISTS ("
        "SELECT 1 FROM ledger_change lc "
        "WHERE lc.chapter_version_id = cv.id AND lc.undone = 0"
        ") "
        "OR EXISTS ("
        "SELECT 1 FROM event_link el "
        "WHERE el.chapter_version_id = cv.id "
        "AND el.target_table IN ('plot_thread', 'foreshadow', 'story_fact')"
        ")"
        ") "
        "ORDER BY cv.id DESC",
        (chapter_id,),
    ).fetchall()
    if ver_rows:
        had_ledger_version = True
    for v_row in ver_rows:
        u_part, s_part = _undo_chapter_version_changes_in_tx(
            connection,
            int(v_row["chapter_version_id"]),
            stats=stats,
        )
        undone_count += u_part
        skipped_count += s_part

    char_new_rows = connection.execute(
        "SELECT id, character_id, status, payload_json "
        "FROM proposal "
        "WHERE kind = 'character_new' "
        "AND status IN ('pending', 'accepted') "
        "AND character_id IS NOT NULL "
        "AND chapter_version_id IN ("
        "SELECT id FROM chapter_version WHERE chapter_id = ?"
        ") "
        "ORDER BY character_id ASC, id ASC",
        (chapter_id,),
    ).fetchall()
    purge_new_char_ids: list[int] = []
    seen_new_cids: set[int] = set()
    for cn_row in char_new_rows:
        cid = int(cn_row["character_id"])
        if cid in seen_new_cids:
            continue
        if str(cn_row["status"]) == "accepted":
            p_obj = _parse_json_field(cn_row["payload_json"])
            if p_obj is not None and p_obj.get("merged_into_character_id") is not None:
                continue
        seen_new_cids.add(cid)
        purge_new_char_ids.append(cid)

    new_char_names: dict[int, str] = {}
    for cid in purge_new_char_ids:
        c_row = connection.execute(
            "SELECT name FROM character WHERE id = ?",
            (cid,),
        ).fetchone()
        if c_row is not None:
            new_char_names[cid] = _to_nfc(str(c_row[0])).strip()

    del_prop_cur = connection.execute(
        "DELETE FROM proposal "
        "WHERE chapter_version_id IN ("
        "SELECT id FROM chapter_version WHERE chapter_id = ?"
        ")",
        (chapter_id,),
    )
    proposals_removed = int(del_prop_cur.rowcount)

    for cid in purge_new_char_ids:
        if _purge_character_in_tx(connection, cid):
            characters_purged += 1
            stats["purged_new_chars"].append(
                {"id": cid, "name": new_char_names.get(cid, f"Nhân vật #{cid}")}
            )

    for row in connection.execute(
        "SELECT id, label, content FROM foreshadow WHERE outline_chapter_id = ? ORDER BY id ASC",
        (chapter_id,),
    ).fetchall():
        d_id = int(row[0])
        d_label = _to_nfc(
            _display_foreshadow_label({"label": row[1], "content": row[2]})
        ).strip()
        if _purge_foreshadow_in_tx(connection, d_id):
            debts_purged += 1
            stats["outline_debts"].append(
                {"id": d_id, "name": d_label or f"D-{d_id}"}
            )

    for row in connection.execute(
        "SELECT id, title FROM plot_thread WHERE outline_chapter_id = ? ORDER BY id ASC",
        (chapter_id,),
    ).fetchall():
        t_id = int(row[0])
        t_title = _to_nfc(str(row[1] or "")).strip()
        if _purge_plot_thread_in_tx(connection, t_id):
            threads_purged += 1
            stats["outline_threads"].append(
                {"id": t_id, "name": t_title or f"T-{t_id}"}
            )

    for row in connection.execute(
        "SELECT id, label, content FROM story_fact WHERE outline_chapter_id = ? ORDER BY id ASC",
        (chapter_id,),
    ).fetchall():
        f_id = int(row[0])
        f_label = _to_nfc(str(row[1] or row[2] or "")).strip()
        if _purge_story_fact_in_tx(connection, f_id):
            facts_purged += 1
            stats["outline_facts"].append(
                {"id": f_id, "name": f_label or f"F-{f_id}"}
            )

    for row in connection.execute(
        "SELECT id, name FROM character WHERE outline_chapter_id = ? ORDER BY id ASC",
        (chapter_id,),
    ).fetchall():
        c_id = int(row[0])
        c_name = _to_nfc(str(row[1] or "")).strip()
        if _purge_character_in_tx(connection, c_id):
            characters_purged += 1
            stats["outline_chars"].append(
                {"id": c_id, "name": c_name or f"Nhân vật #{c_id}"}
            )

    lore_purged = int(stats["lore_purged"])
    acts_reopened = int(stats["acts_reopened"])
    del_trace_cur = connection.execute(
        "DELETE FROM character_scene_trace WHERE chapter_id = ?",
        (chapter_id,),
    )
    traces_purged = int(del_trace_cur.rowcount)
    consolidations_undone = _undo_chapter_consolidations_in_tx(
        connection,
        chapter_id,
        stats=stats,
    )

    did_work = (
        had_ledger_version
        or undone_count > 0
        or skipped_count > 0
        or proposals_removed > 0
        or characters_purged > 0
        or threads_purged > 0
        or debts_purged > 0
        or facts_purged > 0
        or lore_purged > 0
        or acts_reopened > 0
        or traces_purged > 0
        or consolidations_undone > 0
    )
    if not purge and did_work:
        connection.execute(
            "UPDATE chapter SET ledger_undone_pending = 1 WHERE id = ?",
            (chapter_id,),
        )

    chap_book_row = connection.execute(
        "SELECT book_id FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    chapter_book_id = int(chap_book_row[0]) if chap_book_row is not None else None

    if purge:
        _purge_chapter_in_tx(connection, chapter_id)

    if chapter_book_id is not None:
        refresh_story_event_status(connection, chapter_book_id)

    return {
        "undone": undone_count,
        "skipped": skipped_count,
        "proposals_removed": proposals_removed,
        "characters_purged": characters_purged,
        "threads_purged": threads_purged,
        "debts_purged": debts_purged,
        "facts_purged": facts_purged,
        "lore_purged": lore_purged,
        "acts_reopened": acts_reopened,
        "consolidations_undone": consolidations_undone,
    }


def reset_chapter_ledger(
    connection: sqlite3.Connection,
    chapter_id: int,
    purge: bool = False,
) -> dict[str, int]:
    """Hoàn tác sổ, mục chờ duyệt và thứ tạo từ dàn ý của một chương (tùy chọn xóa hẳn chương)."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    try:
        result = _reset_chapter_ledger_in_tx(connection, chapter_id, purge=purge)
        connection.commit()
        return result
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise


def _format_preview_group_item(
    group_items: list[dict[str, Any]],
    field_labels: dict[str, str],
) -> dict[str, str]:
    first = group_items[0]
    table = str(first["table"])
    action = str(first["action"])
    target_id = int(first["target_id"])

    pair_item = next(
        (it for it in group_items if it["table"] == "character_pair"),
        None,
    )
    if pair_item is not None:
        first_name = pair_item["names"].get("first_name", "")
        second_name = pair_item["names"].get("second_name", "")
        return {
            "kind": "bond_new",
            "label": f"Thẻ đôi {first_name} — {second_name}: bỏ thẻ đôi mới nhận",
        }

    char_item = next(
        (it for it in group_items if it["table"] == "character"),
        None,
    )
    if char_item is not None:
        obj = char_item["after_obj"] or char_item["before_obj"]
        char_name = char_item["names"].get("char_name", "")
        if "core_field" in obj:
            f_key = str(obj["core_field"])
            f_label = field_labels.get(f_key, f_key)
            return {
                "kind": "core_change",
                "label": f"Thẻ của {char_name}: ô «{f_label}» trả về như trước khi nhận",
            }
        if "aliases" in obj:
            return {
                "kind": "character_merge_alias",
                "label": f"Tên khác thêm cho {char_name} lúc gộp: bỏ",
            }

    if table == "character_core_version":
        obj = first["after_obj"] or first["before_obj"]
        char_name = first["names"].get("char_name", "")
        f_key = str(obj.get("field") or "")
        f_label = field_labels.get(f_key, f_key)
        return {
            "kind": "core_change",
            "label": f"Thẻ của {char_name}: ô «{f_label}» trả về như trước khi nhận",
        }

    if table == "address_term":
        speaker = first["names"].get("speaker_name", "")
        listener = first["names"].get("listener_name", "")
        if len(group_items) > 1 or action in ("close", "update"):
            return {
                "kind": "address_change",
                "label": f"Xưng hô {speaker} → {listener}: trả về như trước khi nhận",
            }
        return {
            "kind": "address_new",
            "label": f"Xưng hô {speaker} → {listener}: bỏ cặp mới nhận",
        }

    if table == "foreshadow":
        debt_label = first["names"].get("debt_label", "")
        suffix = f" {debt_label}" if debt_label else ""
        return {
            "kind": "debt_drop",
            "label": f"Nợ D-{target_id}{suffix}: mở lại",
        }

    if table == "plot_thread":
        thread_title = first["names"].get("thread_title", "")
        suffix = f" {thread_title}" if thread_title else ""
        return {
            "kind": "thread_close",
            "label": f"Tuyến T-{target_id}{suffix}: mở lại",
        }

    if table == "lore_entry":
        lore_title = first["names"].get("lore_title", "")
        return {
            "kind": "lore_entry",
            "label": f"Địa điểm {lore_title}: xóa",
        }

    if table == "plot_unit":
        return {
            "kind": "act_reopen",
            "label": f"{first['names']['act_title']}: mở lại",
        }

    return {"kind": table, "label": f"{table} #{target_id}"}


def preview_chapter_reset(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> dict[str, Any]:
    """Xem trước các mục sẽ hoàn tác và sẽ giữ khi viết lại hay xóa chương (không đổi DB)."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    stats: dict[str, Any] = {
        "lore_purged": 0,
        "acts_reopened": 0,
        "undo_groups": [],
        "keep_groups": [],
        "purged_new_chars": [],
        "outline_debts": [],
        "outline_threads": [],
        "outline_facts": [],
        "outline_chars": [],
        "consolidation_undo": [],
        "consolidation_keep": [],
    }
    sp_name = "sp_preview_chapter_reset"
    connection.execute(f"SAVEPOINT {sp_name}")
    try:
        _reset_chapter_ledger_in_tx(connection, chapter_id, purge=False, stats=stats)
    finally:
        connection.execute(f"ROLLBACK TO SAVEPOINT {sp_name}")
        connection.execute(f"RELEASE SAVEPOINT {sp_name}")

    schema = load_character_card_schema()
    field_labels: dict[str, str] = {
        str(fld["key"]): _to_nfc(str(fld["label"]))
        for fld in schema.get("fields", [])
        if isinstance(fld, dict) and "key" in fld and "label" in fld
    }
    snap_meta = schema.get("snapshot") or {}
    if isinstance(snap_meta, dict) and snap_meta.get("label"):
        field_labels["snapshot"] = _to_nfc(str(snap_meta["label"]))

    undo: list[dict[str, str]] = []
    ledger_rows = 0
    for group_items in stats["undo_groups"]:
        origin = str(group_items[0]["origin"])
        if origin == "ledger":
            ledger_rows += len(group_items)
        elif any(it["existed"] for it in group_items):
            undo.append(_format_preview_group_item(group_items, field_labels))

    for item in stats["purged_new_chars"]:
        undo.append(
            {
                "kind": "character_new",
                "label": f"Người mới {item['name']}: xóa hẳn",
            }
        )

    for item in stats["outline_chars"]:
        undo.append(
            {
                "kind": "outline_character",
                "label": f"Dàn ý đã tạo nhân vật {item['name']}: xóa hẳn",
            }
        )
    for item in stats["outline_threads"]:
        undo.append(
            {
                "kind": "outline_thread",
                "label": f"Dàn ý đã tạo tuyến {item['name']}: xóa hẳn",
            }
        )
    for item in stats["outline_debts"]:
        undo.append(
            {
                "kind": "outline_debt",
                "label": f"Dàn ý đã tạo nợ {item['name']}: xóa hẳn",
            }
        )
    for item in stats["outline_facts"]:
        undo.append(
            {
                "kind": "outline_fact",
                "label": f"Dàn ý đã tạo sự thật {item['name']}: xóa hẳn",
            }
        )
    for label in stats["consolidation_undo"]:
        undo.append(
            {
                "kind": "consolidation",
                "label": label,
            }
        )

    keep: list[dict[str, str]] = []
    kept_ledger_rows = 0
    for group_items in stats["keep_groups"]:
        origin = str(group_items[0]["origin"])
        if origin == "ledger":
            kept_ledger_rows += len(group_items)
        else:
            formatted = _format_preview_group_item(group_items, field_labels)
            keep.append(
                {
                    "kind": formatted["kind"],
                    "label": f"Giữ (đã sửa tay sau đó): {formatted['label']}",
                }
            )
    seen_cons_keep: set[str] = set()
    for label in stats["consolidation_keep"]:
        if label not in seen_cons_keep:
            seen_cons_keep.add(label)
            keep.append(
                {
                    "kind": "consolidation",
                    "label": label,
                }
            )
    if kept_ledger_rows > 0:
        keep.append(
            {
                "kind": "ledger",
                "label": f"Giữ {kept_ledger_rows} dòng sổ đã đổi tiếp sau chương này",
            }
        )

    return {
        "undo": undo,
        "keep": keep,
        "ledger_rows": ledger_rows,
        "notable": bool(undo or keep),
    }


def _compute_summary_signature(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int,
) -> str:
    """Tính chữ ký biên niên của một phiên bản chương để so trước lúc áp update_state."""
    scene_rows = connection.execute(
        "SELECT id, scene_index, summary, present_json "
        "FROM scene "
        "WHERE chapter_id = ? AND chapter_version_id = ? "
        "ORDER BY id ASC",
        (chapter_id, chapter_version_id),
    ).fetchall()
    event_rows = connection.execute(
        "SELECT id, scene_index, content, kind, quote "
        "FROM story_event "
        "WHERE chapter_id = ? AND chapter_version_id = ? AND deleted = 0 "
        "ORDER BY id ASC",
        (chapter_id, chapter_version_id),
    ).fetchall()
    payload = {
        "chapter_version_id": int(chapter_version_id),
        "scenes": [
            [int(r["id"]), int(r["scene_index"]), str(r["summary"]), str(r["present_json"])]
            for r in scene_rows
        ],
        "events": [
            [
                int(r["id"]),
                int(r["scene_index"] or 0),
                str(r["content"]),
                str(r["kind"] or ""),
                str(r["quote"] or ""),
            ]
            for r in event_rows
        ],
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _validate_bundle_for_checkpoint(
    connection: sqlite3.Connection,
    chapter: dict[str, Any],
    version: dict[str, Any],
    data: dict[str, Any],
) -> tuple[list[dict[str, str]], dict[str, int]]:
    known_ids = _build_known_state_ids(
        connection,
        int(chapter["book_id"]),
        chapter_id=int(chapter["id"]),
        chapter_version_id=int(version["id"]),
    )
    (
        dropped,
        valid_states,
        valid_relations,
        valid_goals,
        valid_address_used,
        valid_core_proposals,
    ) = _validate_items(data, version["content"], known_ids)
    bond_dropped, valid_bond_proposals = _validate_bond_proposals(
        data, version["content"], known_ids
    )
    dropped.extend(bond_dropped)
    (
        plot_dropped,
        valid_knowledge,
        valid_thread_updates,
        valid_debt_updates,
        valid_new_debts,
    ) = _validate_plot_items(data, version["content"], known_ids)
    dropped.extend(plot_dropped)

    state_now_count = sum(
        1
        for st in valid_states
        if st.get("attr_key") not in _WHEN_APPLICABLE_ATTR_KEYS
        or str(st.get("when") or "now") == "now"
    )
    counts = {
        "state_changes": state_now_count,
        "relation_changes": len(valid_relations),
        "bond_proposals": len(valid_bond_proposals),
        "goal_changes": len(valid_goals),
        "knowledge": len(valid_knowledge),
        "thread_updates": len(valid_thread_updates),
        "debt_updates": len(valid_debt_updates),
        "new_debts": len(valid_new_debts),
        "address_used": len(valid_address_used),
        "core_change_proposals": len(valid_core_proposals),
    }
    return dropped, counts


def _check_live_update_state_matches_or_raise(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int,
    expected_sha256: str,
    *,
    expected_summary_sig: str | None = None,
    error_message: str = (
        "Chữ chương hoặc biên niên đã đổi trong lúc cập nhật sổ; "
        "không ghi kết quả cũ. Hãy lưu lại chương."
    ),
) -> tuple[dict[str, Any], dict[str, Any]]:
    live_chapter = get_chapter(connection, chapter_id)
    live_version = get_chapter_version(connection, chapter_version_id)
    live_sha = (
        hashlib.sha256(_to_nfc(str(live_version["content"])).encode("utf-8")).hexdigest()
        if live_version is not None
        else ""
    )
    mismatch = (
        live_chapter is None
        or live_version is None
        or live_chapter.get("current_chapter_version_id") != chapter_version_id
        or live_chapter.get("summarized_chapter_version_id") != chapter_version_id
        or live_sha != expected_sha256
    )
    if not mismatch and expected_summary_sig is not None:
        live_summary_sig = _compute_summary_signature(
            connection, chapter_id, chapter_version_id
        )
        if live_summary_sig != expected_summary_sig:
            mismatch = True
    if mismatch:
        chap_num = (
            int(live_chapter["number"])
            if live_chapter is not None
            else (
                int((get_chapter(connection, chapter_id) or {}).get("number") or chapter_id)
            )
        )
        raise _tag_error(
            SaveCheckpointMismatchError(error_message),
            "pd_bundle_stale",
            {"n": chap_num},
        )
    assert live_chapter is not None and live_version is not None
    return live_chapter, live_version


def _apply_checkpoint_bundle_in_tx(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int,
    proposal_id: int,
) -> dict[str, Any]:
    """Áp kết quả update_state từ mốc lưu khi tác giả nhận gói chờ duyệt của chương cờ nợ."""
    chap_for_err = get_chapter(connection, chapter_id)
    chap_num_err = int(chap_for_err["number"]) if chap_for_err is not None else chapter_id
    cp = get_save_checkpoint(connection, chapter_version_id, "update_state")
    if cp is None:
        raise _tag_error(
            ValueError("Không tìm thấy mốc lưu update_state của phiên bản chương này."),
            "pd_bundle_broken",
            {"n": chap_num_err},
        )
    try:
        data = json.loads(cp["output_json"] or "{}")
    except json.JSONDecodeError as err:
        raise _tag_error(
            ValueError("Mốc lưu update_state bị hỏng, không đọc được JSON."),
            "pd_bundle_broken",
            {"n": chap_num_err},
        ) from err
    if not isinstance(data, dict) or _check_u1_errors(data):
        raise _tag_error(
            ValueError("Mốc lưu update_state không hợp lệ để áp."),
            "pd_bundle_broken",
            {"n": chap_num_err},
        )

    if get_chapter(connection, chapter_id) is None or get_chapter_version(connection, chapter_version_id) is None:
        raise _tag_error(
            LookupError("Không tìm thấy chương hoặc phiên bản chương."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )

    bundle_mismatch_msg = (
        "Chữ chương hoặc biên niên đã đổi sau lần lưu mốc; "
        "không thể áp gói cũ. Hãy lưu lại chương."
    )
    expected_summary_sig = _compute_summary_signature(
        connection, chapter_id, chapter_version_id
    )
    live_chapter, live_version = _check_live_update_state_matches_or_raise(
        connection,
        chapter_id,
        chapter_version_id,
        cp["text_sha256"],
        expected_summary_sig=expected_summary_sig,
        error_message=bundle_mismatch_msg,
    )

    ver_rows = connection.execute(
        "SELECT DISTINCT cv.id AS chapter_version_id "
        "FROM chapter_version cv "
        "WHERE cv.chapter_id = ? "
        "AND ("
        "EXISTS ("
        "SELECT 1 FROM ledger_change lc "
        "WHERE lc.chapter_version_id = cv.id AND lc.undone = 0"
        ") "
        "OR EXISTS ("
        "SELECT 1 FROM event_link el "
        "WHERE el.chapter_version_id = cv.id "
        "AND el.target_table IN ('plot_thread', 'foreshadow', 'story_fact')"
        ")"
        ") "
        "ORDER BY cv.id DESC",
        (chapter_id,),
    ).fetchall()
    for v_row in ver_rows:
        _undo_chapter_version_changes_in_tx(
            connection,
            int(v_row["chapter_version_id"]),
            origin="ledger",
        )

    book_id = int(live_chapter["book_id"])
    before_snap = capture_ledger_snapshot(connection, book_id)
    max_lc_row = connection.execute(
        "SELECT COALESCE(MAX(id), 0) FROM ledger_change"
    ).fetchone()
    max_lc_id = int(max_lc_row[0]) if max_lc_row is not None else 0
    applied = _apply_update_state_in_tx(
        connection,
        live_chapter,
        live_version,
        data,
        exclude_proposal_id=proposal_id,
    )
    connection.execute(
        "UPDATE ledger_change SET proposal_id = ? "
        "WHERE id > ? AND chapter_version_id = ? AND proposal_id IS NULL",
        (proposal_id, max_lc_id, chapter_version_id),
    )
    _derive_after_save_in_tx(connection, chapter_id, before_snapshot=before_snap)
    connection.execute(
        "UPDATE chapter SET ledger_undone_pending = 0 WHERE id = ?",
        (chapter_id,),
    )
    upsert_save_checkpoint(
        connection,
        chapter_version_id,
        "update_state",
        cp["text_sha256"],
        "applied",
        data,
        dropped_json=applied["dropped"],
        writing_step_id=cp.get("writing_step_id"),
        applied_at=_utc_now_iso(),
        commit=False,
    )
    _check_live_update_state_matches_or_raise(
        connection,
        chapter_id,
        chapter_version_id,
        cp["text_sha256"],
        expected_summary_sig=expected_summary_sig,
        error_message=bundle_mismatch_msg,
    )
    return applied


def run_update_state(
    connection: sqlite3.Connection,
    chapter_id: int,
    writing_run_id: int | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    ignore_checkpoint: bool = False,
) -> dict[str, Any]:
    """Chạy vai update_state: kiểm mốc lưu, gọi AI nếu cần, so chữ/biên niên, hoàn tác và áp (hoặc giữ gói nếu cờ nợ)."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(chapter["book_id"])
    book = get_book(connection, book_id)
    if chapter["deleted"] != 0 or book is None or book["deleted"] != 0:
        raise _tag_error(
            ValueError("Chương đang ở thùng rác, không viết được."),
            "er_trashed",
            {"thing": "chương này"},
        )

    preset = get_effective_preset(connection, book_id)
    if not is_switch_on(preset, "update_state_enabled"):
        if chapter.get("summarized_chapter_version_id") is not None:
            derive_after_save(connection, chapter_id)
        return {"skipped": True}

    start_chapter, start_version = _get_summarized_version_or_raise(connection, chapter_id)
    ver_id = int(start_version["id"])
    expected_sha256 = hashlib.sha256(_to_nfc(str(start_version["content"])).encode("utf-8")).hexdigest()
    expected_summary_sig = _compute_summary_signature(connection, chapter_id, ver_id)

    packet = build_update_state_packet(connection, chapter_id, preset)

    budget_map = preset.get("context_budget_chars")
    if isinstance(budget_map, dict) and "update_state" in budget_map:
        budget = int(budget_map["update_state"])
    else:
        budget = int(DEFAULT_CONTEXT_BUDGET_CHARS["update_state"])
    over_budget = len(packet.text) > budget

    _, prompt_version = load_prompt_file("update_state.md")
    card_version = int(load_character_card_schema()["version"])

    def _find_update_state_step_row() -> sqlite3.Row | None:
        if writing_run_id is not None:
            return connection.execute(
                "SELECT id, gate_results_json FROM writing_step "
                "WHERE writing_run_id = ? AND role = 'update_state' "
                "ORDER BY id DESC LIMIT 1",
                (writing_run_id,),
            ).fetchone()
        return connection.execute(
            "SELECT id, gate_results_json FROM writing_step "
            "WHERE writing_run_id IS NULL AND chapter_id = ? AND role = 'update_state' "
            "ORDER BY id DESC LIMIT 1",
            (chapter_id,),
        ).fetchone()

    existing_cp = None if ignore_checkpoint else get_save_checkpoint(connection, ver_id, "update_state")
    update_data: dict[str, Any] | None = None
    step_row: sqlite3.Row | None = None
    step_id: int | None = None
    reused_checkpoint = False

    if (
        existing_cp is not None
        and existing_cp["text_sha256"] == expected_sha256
        and existing_cp["status"] in ("extracted", "applied", "pending_bundle")
    ):
        try:
            parsed_cp = json.loads(existing_cp["output_json"] or "{}")
        except json.JSONDecodeError:
            parsed_cp = None
        if isinstance(parsed_cp, dict) and not _check_u1_errors(parsed_cp):
            update_data = parsed_cp
            step_id = existing_cp.get("writing_step_id")
            reused_checkpoint = True

    if update_data is None:
        res = call_role_json(
            connection,
            "update_state",
            packet.messages,
            preset,
            check=_check_u1_errors,
            retry_prompt=None,
            writing_run_id=writing_run_id,
            prompt_version={
                "update_state.md": prompt_version,
                "character_card.toml": card_version,
            },
            config=config,
            transport=transport,
            chapter_id=chapter_id,
            packet_log=packet.packet_log,
        )
        step_row = _find_update_state_step_row()
        step_id = int(step_row["id"]) if step_row is not None else None
        u1_errors = (
            _check_u1_errors(res["data"])
            if res["data"] is not None
            else [{"code": "U1", "message": "AI không trả về JSON hợp lệ."}]
        )
        if res["data"] is None or u1_errors:
            upsert_save_checkpoint(
                connection,
                ver_id,
                "update_state",
                expected_sha256,
                "failed",
                res["data"] if res["data"] is not None else {},
                dropped_json=u1_errors,
                writing_step_id=step_id,
                applied_at=None,
                commit=True,
            )
            raise _tag_error(
                ValueError("AI chưa trả được bản cập nhật sổ đúng khuôn sau hai lần."),
                "ai_err_invalid_json",
                error_kind="invalid_json",
            )

        update_data = res["data"]
        upsert_save_checkpoint(
            connection,
            ver_id,
            "update_state",
            expected_sha256,
            "extracted",
            update_data,
            dropped_json=[],
            writing_step_id=step_id,
            applied_at=None,
            commit=True,
        )
    else:
        res = {"result": "passed", "data": update_data}

    undo_skipped = 0
    pending_bundle = False
    bundle_proposal_id: int | None = None

    try:
        live_chapter, live_version = _check_live_update_state_matches_or_raise(
            connection,
            chapter_id,
            ver_id,
            expected_sha256,
            expected_summary_sig=expected_summary_sig,
        )

        from app.pipeline.writing_run import _assert_run_step_active

        if int(live_version.get("quality_debt") or 0) == 1:
            dropped, bundle_counts = _validate_bundle_for_checkpoint(
                connection, live_chapter, live_version, update_data
            )
            saved_cp = upsert_save_checkpoint(
                connection,
                ver_id,
                "update_state",
                expected_sha256,
                "pending_bundle",
                update_data,
                dropped_json=dropped,
                writing_step_id=step_id,
                applied_at=None,
                commit=False,
            )
            connection.execute(
                "DELETE FROM proposal "
                "WHERE status = 'pending' "
                "AND kind NOT IN ('character_new', 'core_draft') "
                "AND chapter_version_id IN (SELECT id FROM chapter_version WHERE chapter_id = ?)",
                (chapter_id,),
            )
            bundle_payload = {
                "checkpoint_id": int(saved_cp["id"]),
                "chapter_version_id": ver_id,
                "text_sha256": expected_sha256,
                "counts": bundle_counts,
                "total_items": sum(bundle_counts.values()),
                "review": _to_nfc(str(update_data.get("review") or "")).strip()[:300],
            }
            cur_prop = connection.execute(
                "INSERT INTO proposal ("
                "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
                ") VALUES (?, ?, 'update_state_bundle', NULL, ?, 'pending', ?)",
                (
                    book_id,
                    ver_id,
                    json.dumps(bundle_payload, ensure_ascii=False),
                    _utc_now_iso(),
                ),
            )
            bundle_proposal_id = int(cur_prop.lastrowid)
            pending_bundle = True
            applied = {
                "applied": {"state_rows": 0, "relations": 0, "goals": 0},
                "skipped_same": 0,
                "dropped": dropped,
            }
            _assert_run_step_active(connection, writing_run_id, "updating_state")
            _check_live_update_state_matches_or_raise(
                connection,
                chapter_id,
                ver_id,
                expected_sha256,
                expected_summary_sig=expected_summary_sig,
            )
            connection.commit()
        else:
            ver_rows = connection.execute(
                "SELECT DISTINCT cv.id AS chapter_version_id "
                "FROM chapter_version cv "
                "WHERE cv.chapter_id = ? "
                "AND ("
                "EXISTS ("
                "SELECT 1 FROM ledger_change lc "
                "WHERE lc.chapter_version_id = cv.id AND lc.undone = 0"
                ") "
                "OR EXISTS ("
                "SELECT 1 FROM event_link el "
                "WHERE el.chapter_version_id = cv.id "
                "AND el.target_table IN ('plot_thread', 'foreshadow', 'story_fact')"
                ")"
                ") "
                "ORDER BY cv.id DESC",
                (chapter_id,),
            ).fetchall()

            for v_row in ver_rows:
                _, skipped_part = _undo_chapter_version_changes_in_tx(
                    connection,
                    int(v_row["chapter_version_id"]),
                    origin="ledger",
                )
                undo_skipped += skipped_part

            reloaded_chapter, reloaded_version = _check_live_update_state_matches_or_raise(
                connection,
                chapter_id,
                ver_id,
                expected_sha256,
                expected_summary_sig=expected_summary_sig,
            )
            before_snap = capture_ledger_snapshot(connection, book_id)
            applied = _apply_update_state_in_tx(
                connection, reloaded_chapter, reloaded_version, update_data
            )
            _derive_after_save_in_tx(
                connection, chapter_id, before_snapshot=before_snap
            )
            connection.execute(
                "UPDATE chapter SET ledger_undone_pending = 0 WHERE id = ?",
                (chapter_id,),
            )
            upsert_save_checkpoint(
                connection,
                ver_id,
                "update_state",
                expected_sha256,
                "applied",
                update_data,
                dropped_json=applied["dropped"],
                writing_step_id=step_id,
                applied_at=_utc_now_iso(),
                commit=False,
            )

            _assert_run_step_active(connection, writing_run_id, "updating_state")
            _check_live_update_state_matches_or_raise(
                connection,
                chapter_id,
                ver_id,
                expected_sha256,
                expected_summary_sig=expected_summary_sig,
            )
            connection.commit()
    except SaveCheckpointMismatchError:
        if connection.in_transaction:
            connection.rollback()
        upsert_save_checkpoint(
            connection,
            ver_id,
            "update_state",
            expected_sha256,
            "text_mismatch",
            update_data,
            dropped_json=[],
            writing_step_id=step_id,
            applied_at=None,
            commit=True,
        )
        raise
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    if not reused_checkpoint and step_row is not None:
        raw_gates = json.loads(step_row["gate_results_json"] or "[]")
        if isinstance(raw_gates, list) and raw_gates and isinstance(raw_gates[0], dict):
            gate_entry = dict(raw_gates[0])
        else:
            gate_entry = {"gate": "update_state", "result": res["result"], "errors": []}
        gate_entry["errors"] = applied["dropped"]
        if over_budget:
            gate_entry["over_budget"] = True
        if undo_skipped > 0:
            gate_entry["undo_skipped"] = undo_skipped
        _update_gate_results(connection, int(step_row["id"]), [gate_entry])
    elif reused_checkpoint and undo_skipped > 0 and step_id is not None:
        reused_step_row = connection.execute(
            "SELECT id, gate_results_json FROM writing_step WHERE id = ?",
            (int(step_id),),
        ).fetchone()
        if reused_step_row is not None:
            raw_gates = json.loads(reused_step_row["gate_results_json"] or "[]")
            if isinstance(raw_gates, list) and raw_gates and isinstance(raw_gates[0], dict):
                gate_entry = dict(raw_gates[0])
            else:
                gate_entry = {"gate": "update_state", "result": "passed", "errors": applied["dropped"]}
            gate_entry["undo_skipped"] = undo_skipped
            _update_gate_results(connection, int(reused_step_row["id"]), [gate_entry])

    out_res: dict[str, Any] = {
        **applied,
        "over_budget": over_budget,
    }
    if pending_bundle:
        out_res["pending_bundle"] = True
        out_res["bundle_proposal_id"] = bundle_proposal_id
    return out_res


def _run_updating_state_step(
    connection: sqlite3.Connection,
    run: dict[str, Any],
    outline: Any,
    config: dict[str, Any] | None,
    transport: httpx.BaseTransport | None,
) -> None:
    del outline
    run_update_state(
        connection,
        int(run["chapter_id"]),
        writing_run_id=int(run["id"]),
        config=config,
        transport=transport,
    )


def _strip_codes_for_view(
    connection: sqlite3.Connection,
    book_id: int,
    texts: list[str],
) -> list[str]:
    """Bỏ mã C-/D-/T-/F-/S-/G-/E- trong lời AI trước khi hiện cho tác giả; thứ có tên thì hiện tên."""
    names = {
        int(row["id"]): str(row["name"])
        for row in connection.execute(
            "SELECT id, name FROM character WHERE book_id = ?", (book_id,)
        )
    }
    labels: dict[str, str] = {}
    for prefix, column, table in (
        ("D", "label", "foreshadow"),
        ("T", "title", "plot_thread"),
        ("F", "label", "story_fact"),
    ):
        for row in connection.execute(
            f"SELECT id, {column} AS label FROM {table} WHERE book_id = ?", (book_id,)
        ):
            if str(row["label"] or "").strip():
                labels[f"{prefix}-{row['id']}"] = f"“{str(row['label']).strip()}”"

    out: list[str] = []
    for text in texts:
        # AI hay ghi "C-14 Thảo" cho người tên "Chị Thảo": bỏ phần tên lặp lại ngay sau mã
        plain = re.sub(
            r"\b(C-([1-9][0-9]*)) (\w+)",
            lambda m: m.group(1)
            if names.get(int(m.group(2)), "").endswith(f" {m.group(3)}")
            else m.group(0),
            unicodedata.normalize("NFC", str(text or "")),
        )
        lines = []
        for line in plain.splitlines():
            labeled = re.sub(
                r"\b[DTF]-[1-9][0-9]*\b", lambda m: labels.get(m.group(0), m.group(0)), line
            )
            lines.append(strip_entity_ids(labeled, names, strip_debt_fact_ids=True))
        out.append("\n".join(lines))
    return out


def _strip_proposal_codes_for_view(
    connection: sqlite3.Connection,
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Bỏ mã trong phần tóm và lý do của các đề xuất trả về cho giao diện."""
    for item in items:
        payload = item.get("payload_json")
        if not isinstance(payload, dict):
            continue
        keys = [
            key
            for key in ("review", "change_reason", "reason")
            if isinstance(payload.get(key), str) and payload[key]
        ]
        if not keys:
            continue
        cleaned = _strip_codes_for_view(
            connection, int(item["book_id"]), [payload[key] for key in keys]
        )
        item["payload_json"] = {**payload, **dict(zip(keys, cleaned))}
    return items


def _get_latest_update_state_step(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> dict[str, Any] | None:
    """Đọc lần cập nhật sổ gần nhất có chapter_id này và đọc được JSON đầu ra."""
    rows = connection.execute(
        "SELECT output_text, gate_results_json, created_at, error "
        "FROM writing_step "
        "WHERE chapter_id = ? AND role = 'update_state' "
        "ORDER BY id DESC",
        (chapter_id,),
    ).fetchall()
    for row in rows:
        if row["error"]:
            continue
        parsed, parse_errs = _parse_json_object(str(row["output_text"] or ""))
        if parse_errs or parsed is None or not isinstance(parsed.get("review"), str):
            continue
        book_id = connection.execute(
            "SELECT book_id FROM chapter WHERE id = ?", (chapter_id,)
        ).fetchone()["book_id"]
        return {
            "review": _strip_codes_for_view(connection, book_id, [parsed["review"]])[0],
            "gate_results": json.loads(row["gate_results_json"] or "[]"),
            "created_at": row["created_at"],
        }
    return None


def _build_ledger_change_subject_labels(
    connection: sqlite3.Connection,
    changes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Bổ sung subject_label tiếng Việt cho từng dòng ledger_change trả về API."""
    if not changes:
        return []

    char_ids: set[int] = set()
    parsed_items: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    for ch in changes:
        obj = _parse_json_field(ch.get("after_json")) or _parse_json_field(
            ch.get("before_json")
        )
        parsed_items.append((ch, obj))
        if obj is None:
            continue
        table = str(ch["target_table"])
        if table == "state_row":
            cid = obj.get("subject_character_id")
            if _is_int(cid):
                char_ids.add(int(cid))
        elif table == "relation":
            for k in ("from_character_id", "to_character_id"):
                cid = obj.get(k)
                if _is_int(cid):
                    char_ids.add(int(cid))
        elif table == "character_goal":
            cid = obj.get("character_id")
            if _is_int(cid):
                char_ids.add(int(cid))
        elif table == "character_knowledge":
            cid = obj.get("character_id")
            if _is_int(cid):
                char_ids.add(int(cid))
        elif table == "address_term":
            for k in ("speaker_character_id", "listener_character_id"):
                cid = obj.get(k)
                if _is_int(cid):
                    char_ids.add(int(cid))
        elif table == "character_pair":
            for k in ("first_character_id", "second_character_id"):
                cid = obj.get(k)
                if _is_int(cid):
                    char_ids.add(int(cid))
        elif table == "character_core_version":
            cid = obj.get("character_id")
            if _is_int(cid):
                char_ids.add(int(cid))
    for ch, _obj in parsed_items:
        if str(ch["target_table"]) == "character" and _is_int(ch.get("target_id")):
            char_ids.add(int(ch["target_id"]))

    name_by_id: dict[int, str] = {}
    if char_ids:
        placeholders = ", ".join("?" for _ in char_ids)
        rows = connection.execute(
            f"SELECT id, name FROM character WHERE id IN ({placeholders})",
            tuple(sorted(char_ids)),
        ).fetchall()
        name_by_id = {int(r["id"]): _to_nfc(str(r["name"])) for r in rows}

    def _name_of(cid: Any) -> str:
        if not _is_int(cid):
            return ""
        return name_by_id.get(int(cid), f"Nhân vật #{int(cid)}")

    def _debt_label_of(foreshadow_id: Any) -> str:
        row = connection.execute(
            "SELECT label, content FROM foreshadow WHERE id = ?", (foreshadow_id,)
        ).fetchone()
        text = _to_nfc(_display_foreshadow_label(dict(row))).strip() if row else ""
        return f"Nợ: {text}" if text else "Chi tiết đã xóa"

    result: list[dict[str, Any]] = []
    for ch, obj in parsed_items:
        label = ""
        table = str(ch["target_table"])
        if table == "character":
            label = _name_of(ch.get("target_id"))
        elif obj is not None:
            if table == "character_core_version":
                label = _name_of(obj.get("character_id"))
            elif table == "state_row":
                label = _name_of(obj.get("subject_character_id"))
            elif table == "relation":
                label = f"{_name_of(obj.get('from_character_id'))} → {_name_of(obj.get('to_character_id'))}"
            elif table == "character_goal":
                label = _name_of(obj.get("character_id"))
            elif table == "character_knowledge":
                label = _name_of(obj.get("character_id"))
            elif table == "plot_thread":
                t_title = _to_nfc(str(obj.get("title") or "")).strip()
                label = f"Tuyến: {t_title}" if t_title else f"T-{int(ch['target_id'])}"
            elif table == "foreshadow":
                d_label = _to_nfc(_display_foreshadow_label(obj)).strip()
                label = f"Nợ: {d_label}" if d_label else f"D-{int(ch['target_id'])}"
            elif table == "foreshadow_event":
                label = _debt_label_of(obj.get("foreshadow_id"))
            elif table == "address_term":
                label = (
                    f"Xưng hô: {_name_of(obj.get('speaker_character_id'))} → "
                    f"{_name_of(obj.get('listener_character_id'))}"
                )
            elif table == "character_pair":
                label = (
                    f"Thẻ đôi: {_name_of(obj.get('first_character_id'))} — "
                    f"{_name_of(obj.get('second_character_id'))}"
                )
            elif table == "lore_entry":
                l_title = _to_nfc(str(obj.get("title") or "")).strip()
                label = l_title if l_title else f"Địa điểm #{int(ch['target_id'])}"
            elif table == "plot_unit":
                unit_id = int(ch["target_id"])
                label = _get_unit_display_title(connection, unit_id) or f"Hồi #{unit_id}"
        result.append({**ch, "subject_label": label})
    return result
