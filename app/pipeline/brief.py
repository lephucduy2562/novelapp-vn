"""Ghép đầu vào và chạy vai bản giao cảnh (brief)."""

from __future__ import annotations

import copy
from itertools import combinations
import json
import re
import sqlite3
from typing import Any
import unicodedata

import httpx

from app.world.character_card import _snapshot_prompt_label
from app.ai_gateway import AIGatewayError
from app.ai_gateway.client import _find_model_info
from app.config import load_config
from app.context_pack import (
    ContextBlock,
    DEFAULT_CONTEXT_BUDGET_CHARS,
    ROLE_PACKET_SPECS,
    RolePacket,
    apply_cross_block_references,
    assemble_role_packet,
    build_world_blocks_for_role,
    render_brief_candidates,
)
from app.context_pack.builder import (
    _build_address_term_entries,
    _build_narrative_pov_lines,
    _register_role_builder_groups,
)
from app.context_pack.candidates import (
    _build_present_dual_card_entries,
    _fetch_book_character_pairs,
    _fetch_book_relations,
    _fetch_book_state_rows,
    _ledger_row_effective,
    _resolve_scene_days,
    gather_candidates,
)
from app.context_pack.scene_lore_entries import _collect_scene_lore, _render_scene_lore, _scene_lore_log
from app.pipeline.outline import (
    _CHAR_ID_RE,
    _untouched_consequences,
    get_chapter_plan,
)
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.pipeline.summarize import _get_previous_active_chapter
from app.pipeline.json_normalize import (
    filter_allowed_keys,
    normalize_enum_value,
    resolve_entity_id,
)
from app.pipeline.writing_step import (
    _resolve_role_call_settings,
    _update_gate_results,
    call_role_json,
)

BRIEF_REQUIRED_TOP_KEYS: tuple[str, ...] = ("scenes",)
BRIEF_JSON_SCHEMA: dict[str, Any] = {
    "frame": {"now": None, "continues_from": None},
    "scenes": [
        {
            "scene_index": None,
            "setting": None,
            "pov": {"character": None, "preoccupied_with": None},
            "background": None,
            "people": [
                {
                    "character": None,
                    "presence": None,
                    "who": None,
                    "looks": None,
                    "past": None,
                    "withheld": None,
                    "now": None,
                    "wants": {"what": None, "from": None, "how": None, "stance": None},
                    "pressure": None,
                    "voice": None,
                    "outward": None,
                    "grasp": None,
                    "knows": None,
                    "not_knows": None,
                    "misbelief": None,
                    "may_guess": None,
                }
            ],
            "callbacks": [{"id": None, "how": None}],
            "must": None,
            "lens": None,
            "physical": None,
            "beats_plan": [{"beat": None, "how": None, "basis": None}],
        }
    ],
    "used_ids": None,
    "additions": [{"scene_index": None, "text": None}],
    "notes_for_next_outline": None,
    "ends_on": None,
}

_MAX_BRIEF_CALLBACKS_PER_SCENE = 5
_VALID_BRIEF_PRESENCES: frozenset[str] = frozenset({"main", "passing"})
_VALID_BRIEF_STANCES: frozenset[str] = frozenset(
    {"thuận có giá", "cưỡng lại", "có điều kiện", "việc riêng", "dửng dưng"}
)
_BRIEF_MULTI_ID_PREFIXES: tuple[str, ...] = ("E", "S", "G", "F", "D")
from app.preset import get_effective_preset, is_switch_on
from app.storage import get_chapter, get_chapter_version, list_chapters
from app.style_check import split_chapter_scenes
from app.world import (
    format_story_day,
    get_setting_profile,
    is_parallel_scene,
    list_characters,
    list_foreshadows,
    list_story_facts,
    load_character_card_schema,
    story_day_to_date,
    strip_entity_ids,
)
from app.world.foreshadow import _display_foreshadow_label
from app.world.timeline import _WEEKDAY_NAMES, _format_year_parts, _parse_start_date

_B5_MIN_OUTPUT_TOKENS = 32000
_DEFAULT_BRIEF_TEXT_CHARS = 48000
_CANDIDATE_LINE_ID_RE = re.compile(r"^- \[([ESG]-[1-9][0-9]*)\]", re.MULTILINE)
_ENTITY_TOKEN_RE = re.compile(r"^[CESGTDF]-[0-9]+$")
_FACT_ID_RE = re.compile(r"^F-([1-9][0-9]*)$")
_DEBT_ID_RE = re.compile(r"^D-([1-9][0-9]*)$")
_TRAILING_SENTENCE_PUNCT = ".?!…;"
_CLOSING_QUOTES_BRACKETS = "\"”'’»)]"


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _resolve_appearance_status(
    char_row: dict[str, Any],
    current_chapter_number: int,
    looks_absent_threshold: int,
    open_appearance: str | None,
) -> str:
    """Tính nhãn trạng thái xuất hiện của nhân vật theo lần gần nhất và diện mạo mở."""
    last_seen = char_row.get("last_seen_chapter_number")
    if last_seen is None:
        return "lần đầu xuất hiện"
    absent_count = current_chapter_number - int(last_seen) - 1
    if absent_count >= looks_absent_threshold:
        return f"vắng {absent_count} chương"
    if open_appearance:
        return "diện mạo vừa đổi"
    return ""


def _fetch_open_appearance_by_char(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int,
    char_by_id: dict[int, dict[str, Any]],
) -> dict[int, str]:
    """Lấy hàng appearance đang mở mới hơn lần xuất hiện gần nhất của từng nhân vật."""
    rows = connection.execute(
        "SELECT id, subject_character_id, value, from_chapter_number, to_chapter_number "
        "FROM state_row "
        "WHERE book_id = ? AND attr_key = 'appearance' AND to_chapter_number IS NULL "
        "ORDER BY id DESC",
        (book_id,),
    ).fetchall()
    result: dict[int, str] = {}
    for row in rows:
        cid = int(row["subject_character_id"])
        if cid in result:
            continue
        char_row = char_by_id.get(cid)
        if char_row is None:
            continue
        fc = row["from_chapter_number"]
        if fc is not None and int(fc) >= chapter_number:
            continue
        last_seen = char_row.get("last_seen_chapter_number")
        if fc is not None and last_seen is not None and int(fc) <= int(last_seen):
            continue
        val = _to_nfc(str(row["value"] or "")).strip()
        if val:
            result[cid] = val
    return result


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


def _extract_outline_scenes_info(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int,
    outline: dict[str, Any],
    char_by_id: dict[int, dict[str, Any]],
) -> tuple[list[int], dict[int, list[int]], list[dict[str, Any]]]:
    """Trả về (thứ tự nhân vật có mặt, {scene_index: [cid]}, thông tin từng cảnh)."""
    scenes_raw = [sc for sc in (outline.get("scenes") or []) if isinstance(sc, dict)]
    scene_days = _resolve_scene_days(connection, book_id, chapter_number, outline)

    ordered_present_cids: list[int] = []
    seen_all_cids: set[int] = set()
    present_by_scene: dict[int, list[int]] = {}
    scene_infos: list[dict[str, Any]] = []

    for scene, (_, scene_day) in zip(scenes_raw, scene_days):
        sc_idx = int(scene["scene_index"])
        sc_present: list[int] = []
        seen_in_scene: set[int] = set()
        for raw_person in scene.get("present") or []:
            match = _CHAR_ID_RE.fullmatch(str(raw_person).strip())
            if match is None:
                continue
            cid = int(match.group(1))
            if cid not in char_by_id or cid in seen_in_scene:
                continue
            seen_in_scene.add(cid)
            sc_present.append(cid)
            if cid not in seen_all_cids:
                seen_all_cids.add(cid)
                ordered_present_cids.append(cid)

        present_by_scene[sc_idx] = sc_present
        scene_infos.append(
            {
                "scene_index": sc_idx,
                "scene_day": scene_day,
                "present_cids": sc_present,
            }
        )

    return ordered_present_cids, present_by_scene, scene_infos


def _build_card_core_parts(
    char_row: dict[str, Any],
    card_schema: dict[str, Any],
    *,
    include_field_keys: bool = False,
) -> dict[str, Any]:
    """Dựng đầu thẻ và đủ các mảng hồ sơ theo thứ tự cấu hình hoặc hộp ba ý."""
    cid = int(char_row["id"])
    char_name = _to_nfc(str(char_row["name"]))
    tiers_meta = card_schema["tiers"]
    tier = str(char_row.get("tier") or "extra")
    if tier not in tiers_meta:
        tier = "extra"
    tier_meta = tiers_meta[tier]
    tier_label = _to_nfc(str(tier_meta["label"]))
    header = f"### {char_name} [C-{cid}] — {tier_label}"

    core = _parse_core_json(char_row.get("core_json"))
    core_items: list[tuple[str, str]] = []
    if tier == "extra":
        snap_val = _to_nfc(str(core.get("snapshot") or "")).strip()
        if snap_val:
            snap_label = _snapshot_prompt_label(card_schema)
            label_text = f"{snap_label} (snapshot)" if include_field_keys else snap_label
            core_items.append(("snapshot", f"{label_text}: {snap_val}"))
    else:
        for field in card_schema.get("fields") or []:
            if tier not in field.get("tiers", ()):
                continue
            fkey = str(field["key"])
            fval = _to_nfc(str(core.get(fkey) or "")).strip()
            if fval:
                flabel = _to_nfc(str(field["label"]))
                label_text = f"{flabel} ({fkey})" if include_field_keys else flabel
                core_items.append((fkey, f"{label_text}: {fval}"))

    return {
        "tier": tier,
        "header": header,
        "core_items": core_items,
    }


def _format_milestone_date(
    story_day: int | None,
    profile: dict[str, Any] | None,
) -> str:
    """Định dạng ngày cho mốc ghi: dương lịch 'thứ … ngày/tháng/năm', lịch khác theo format_story_day."""
    if story_day is None or isinstance(story_day, bool) or not isinstance(story_day, int):
        return ""
    if isinstance(profile, dict) and profile.get("calendar_kind") == "solar":
        target_date = story_day_to_date(story_day, profile)
        if target_date is not None:
            weekday = _WEEKDAY_NAMES[target_date.weekday()]
            start_date = _parse_start_date(profile)
            if start_date is not None:
                custom_text, _ = _format_year_parts(target_date, start_date, profile)
                if custom_text is not None:
                    return f"{weekday} {target_date.day}/{target_date.month}, {custom_text}"
            return f"{weekday} {target_date.day}/{target_date.month}/{target_date.year}"
    return format_story_day(story_day, profile)


def _format_record_milestone(
    chapter_number: int | None,
    story_day: int | None,
    profile: dict[str, Any] | None,
) -> str:
    """Tạo chuỗi mốc '(ghi ở chương X, ...)' hoặc '(ghi ở chương X)'; thiếu chương trả rỗng."""
    if (
        chapter_number is None
        or isinstance(chapter_number, bool)
        or not isinstance(chapter_number, int)
        or chapter_number < 1
    ):
        return ""
    date_str = _format_milestone_date(story_day, profile)
    if date_str:
        return f"(ghi ở chương {chapter_number}, {date_str})"
    return f"(ghi ở chương {chapter_number})"


def _fetch_character_now_milestones(
    connection: sqlite3.Connection,
    book_id: int,
    character_ids: list[int],
    profile: dict[str, Any] | None,
) -> dict[int, str]:
    """Tìm mốc '(đúc kết sau chương X, ...)' cho now_text từ lần Gộp hồi mới nhất chưa hoàn tác."""
    target_cids = {
        int(cid)
        for cid in character_ids
        if not isinstance(cid, bool) and isinstance(cid, int)
    }
    if not target_cids:
        return {}

    cons_rows = connection.execute(
        "SELECT plot_unit_id, after_json "
        "FROM consolidation "
        "WHERE book_id = ? AND level = 'act' AND undone = 0 "
        "ORDER BY id DESC",
        (book_id,),
    ).fetchall()

    act_id_by_cid: dict[int, int] = {}
    remaining = set(target_cids)
    for row in cons_rows:
        if not remaining:
            break
        raw_after = row[1]
        if not isinstance(raw_after, str) or not raw_after:
            continue
        try:
            after_obj = json.loads(raw_after)
        except json.JSONDecodeError:
            continue
        if not isinstance(after_obj, dict):
            continue
        chars_map = after_obj.get("character")
        if not isinstance(chars_map, dict):
            continue
        act_id = int(row[0]) if row[0] is not None else None
        if act_id is None:
            continue
        matched_now = [cid for cid in remaining if str(cid) in chars_map]
        for cid in matched_now:
            act_id_by_cid[cid] = act_id
            remaining.remove(cid)

    if not act_id_by_cid:
        return {}

    milestone_by_act_id: dict[int, str] = {}
    for act_id in set(act_id_by_cid.values()):
        ch_rows = connection.execute(
            "SELECT id, number, current_chapter_version_id, story_day_start, story_day_end "
            "FROM chapter "
            "WHERE book_id = ? AND plot_unit_id = ? AND deleted = 0 "
            "ORDER BY number DESC, id DESC",
            (book_id, act_id),
        ).fetchall()
        chosen_ch: sqlite3.Row | tuple[Any, ...] | None = None
        for ch_row in ch_rows:
            cur_ver_id = ch_row[2]
            if cur_ver_id is None:
                continue
            ver = get_chapter_version(connection, int(cur_ver_id))
            if (
                ver is not None
                and isinstance(ver.get("content"), str)
                and ver["content"].strip()
            ):
                chosen_ch = ch_row
                break
        if chosen_ch is None:
            milestone_by_act_id[act_id] = ""
            continue
        ch_num = int(chosen_ch[1])
        day_val = chosen_ch[4] if chosen_ch[4] is not None else chosen_ch[3]
        day_int = int(day_val) if day_val is not None else None
        date_str = _format_milestone_date(day_int, profile)
        if date_str:
            milestone_by_act_id[act_id] = f"(đúc kết sau chương {ch_num}, {date_str})"
        else:
            milestone_by_act_id[act_id] = f"(đúc kết sau chương {ch_num})"

    return {
        cid: m_str
        for cid, act_id in act_id_by_cid.items()
        if (m_str := milestone_by_act_id.get(act_id, ""))
    }


def _build_char_card_entry(
    char_row: dict[str, Any],
    chapter_number: int,
    looks_absent_threshold: int,
    open_appearance: str | None,
    card_schema: dict[str, Any],
    state_attrs: dict[str, str],
    cand_text: str,
    first_pos: dict[str, int],
    items_by_id: dict[str, dict[str, Any]],
    *,
    now_milestone: str = "",
    state_meta_by_id: dict[int, tuple[int | None, int | None]] | None = None,
    goal_meta_by_id: dict[int, int | None] | None = None,
    chapter_start_day_by_num: dict[int, int | None] | None = None,
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Chuẩn bị dữ liệu từng phần trong hồ sơ của một nhân vật để hỗ trợ cắt theo bậc."""
    cid = int(char_row["id"])
    core_parts = _build_card_core_parts(char_row, card_schema)
    tier = core_parts["tier"]
    header = core_parts["header"]
    core_items = core_parts["core_items"]

    tail_lines: list[str] = []
    appearance_status: str | None = None
    if tier != "extra":
        status_label = _resolve_appearance_status(
            char_row, chapter_number, looks_absent_threshold, open_appearance
        )
        appearance_status = status_label or "đã tả gần đây"
        tail_lines.append(f"Xuất hiện: {appearance_status}")

        now_text = _to_nfc(str(char_row.get("now_text") or "")).strip()
        if now_text:
            if now_milestone:
                tail_lines.append(f"Con người lúc này {now_milestone}: {now_text}")
            else:
                tail_lines.append(f"Con người lúc này: {now_text}")

    # Tình trạng hiện tại (chỉ lấy S-, G- theo thứ tự trong candidates["text"]; thẻ đôi tách khối riêng)
    sg_entries: list[tuple[int, str, str]] = []
    for uid, item in items_by_id.items():
        if not uid.startswith(("S-", "G-")):
            continue
        if int(item.get("character_id", -1)) != cid:
            continue
        pos = first_pos.get(uid, len(cand_text))
        if uid.startswith("S-"):
            attr_key = str(item.get("attr_key") or "")
            attr_label = state_attrs.get(attr_key, attr_key)
            s_id = int(item.get("id", -1))
            ch_num, valid_day = (state_meta_by_id or {}).get(s_id, (None, None))
            stamp = _format_record_milestone(ch_num, valid_day, profile)
            stamp_suffix = f" {stamp}" if stamp else ""
            line = f"- [{uid}] {attr_label}: {_to_nfc(str(item.get('value') or ''))}{stamp_suffix}"
        else:
            g_id = int(item.get("id", -1))
            opened_ch = (goal_meta_by_id or {}).get(g_id)
            opened_day = (
                (chapter_start_day_by_num or {}).get(int(opened_ch))
                if opened_ch is not None
                else None
            )
            stamp = _format_record_milestone(opened_ch, opened_day, profile)
            stamp_suffix = f" {stamp}" if stamp else ""
            line = f"- [{uid}] Mục tiêu đang theo: {_to_nfc(str(item.get('content') or ''))}{stamp_suffix}"
        sg_entries.append((pos, uid, line))
    sg_entries.sort(key=lambda tup: (tup[0], tup[1]))

    current_lines = [tup[2] for tup in sg_entries]
    if current_lines:
        tail_lines.append("Tình trạng hiện tại (mới hơn hồ sơ, trái nhau thì theo phần này):")
        tail_lines.extend(current_lines)

    return {
        "tier": tier,
        "header": header,
        "core_items": core_items,
        "tail_lines": tail_lines,
        "appearance_status": appearance_status,
    }


def _strip_candidate_section(cand_text: str, heading: str) -> str:
    """Loại bỏ một tiểu mục ### khỏi văn bản ứng viên ký ức để tránh in lặp."""
    if not cand_text.strip():
        return ""
    lines = cand_text.splitlines()
    kept_lines: list[str] = []
    skipping = False
    for line in lines:
        if line.startswith("### "):
            skipping = line.strip() == heading
        if not skipping:
            kept_lines.append(line)
    if not any(line.startswith("### ") for line in kept_lines):
        return ""
    return "\n".join(kept_lines)


def _build_present_dual_cards_block(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int,
    scene_infos: list[dict[str, Any]],
    ordered_present_cids: list[int],
    char_by_id: dict[int, dict[str, Any]],
    card_schema: dict[str, Any],
) -> str:
    """Dựng khối thẻ đôi các cặp có mặt đặt ngay sau thẻ nhân vật có mặt (không cắt)."""
    if not scene_infos:
        return ""
    pair_rows = _fetch_book_character_pairs(connection, book_id)
    if not pair_rows:
        return ""
    all_relations = _fetch_book_relations(connection, book_id)
    relations_by_pair: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for rel in all_relations:
        relations_by_pair.setdefault(
            (int(rel["from_character_id"]), int(rel["to_character_id"])), []
        ).append(rel)

    parsed_scenes = [
        {
            "present_ids": list(info["present_cids"]),
            "scene_day": info.get("scene_day"),
        }
        for info in scene_infos
    ]
    active_char_name_by_id = {
        cid: _to_nfc(str(ch["name"])).strip() for cid, ch in char_by_id.items()
    }
    present_rank_by_cid = {cid: idx for idx, cid in enumerate(ordered_present_cids)}
    entries = _build_present_dual_card_entries(
        parsed_scenes=parsed_scenes,
        pair_rows=pair_rows,
        relations_by_pair=relations_by_pair,
        active_char_name_by_id=active_char_name_by_id,
        present_rank_by_cid=present_rank_by_cid,
        current_chapter_number=chapter_number,
    )
    if not entries:
        return ""

    shared_label = _to_nfc(
        str(card_schema["relation"].get("shared_history_label") or "Điểm xuất phát và lịch sử chung")
    )
    pair_blocks: list[str] = []
    for entry in entries:
        shared_text = entry["shared_history"] or "(chưa ghi)"
        block_lines = [
            f"### {entry['first_character_name']} — {entry['second_character_name']}",
            f"{shared_label}: {shared_text}",
            *entry["direction_lines"],
        ]
        pair_blocks.append("\n".join(block_lines))
    return "## Thẻ đôi các cặp có mặt\n" + "\n\n".join(pair_blocks)


def _render_block4_with_trimming(
    char_entries: list[dict[str, Any]],
    fields_send_mode: dict[str, str],
    max_chars: int,
    *,
    header_title: str = "## Hồ sơ nhân vật có mặt",
    card_trim_order: list[str] | None = None,
    card_trim_tiers: list[str] | None = None,
) -> str:
    """Dựng khối 4 và cắt dần theo card_trim_order / card_trim_tiers từ ROLE_PACKET_SPECS; hết bậc vẫn vượt thì giữ nguyên."""
    if not char_entries:
        return ""

    policy = ROLE_PACKET_SPECS["brief"]["trim_policy"]
    eff_order = list(
        card_trim_order if card_trim_order is not None else policy["card_trim_order"]
    )
    eff_tiers = list(
        card_trim_tiers if card_trim_tiers is not None else policy["card_trim_tiers"]
    )
    trim_steps: list[tuple[str, str | None]] = []
    for fkey_t in eff_order:
        if fkey_t == "appearance":
            trim_steps.append(("appearance", None))
        else:
            for tier_t in eff_tiers:
                trim_steps.append((str(fkey_t), str(tier_t)))

    def _render(stage: int) -> str:
        active_cuts = set(trim_steps[:stage])
        blocks: list[str] = []
        for entry in char_entries:
            tier = entry["tier"]
            app_status = entry.get("appearance_status")
            core_lines: list[str] = []
            for fkey, line in entry["core_items"]:
                send_mode = fields_send_mode.get(fkey, "always")
                if send_mode == "select":
                    if fkey == "appearance":
                        if ("appearance", None) in active_cuts and app_status == "đã tả gần đây":
                            continue
                    elif (fkey, tier) in active_cuts:
                        continue
                core_lines.append(line)
            blocks.append("\n".join([entry["header"], *core_lines, *entry["tail_lines"]]))
        return f"{header_title}\n" + "\n\n".join(blocks)

    block_4 = _render(0)
    for stage in range(1, len(trim_steps) + 1):
        if len(block_4) <= max_chars:
            break
        block_4 = _render(stage)
    return block_4


def _build_present_core_cards(
    connection: sqlite3.Connection,
    chapter_id: int,
    character_ids: list[int],
    preset: dict[str, Any],
    *,
    for_update_state: bool = False,
) -> str:
    """Dựng khối hồ sơ người có mặt cho brief hoặc update_state."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    book_id = int(chapter["book_id"])

    chars = list_characters(connection, book_id, include_deleted=False)
    char_by_id = {int(c["id"]): c for c in chars}

    ordered_cids: list[int] = []
    seen_cids: set[int] = set()
    for raw_cid in character_ids:
        if isinstance(raw_cid, bool):
            continue
        cid = int(raw_cid)
        if cid in char_by_id and cid not in seen_cids:
            seen_cids.add(cid)
            ordered_cids.append(cid)

    header_title = "## Hồ sơ nhân vật có mặt"
    if not ordered_cids:
        return f"{header_title}\n(chưa có)"

    card_schema = load_character_card_schema()
    fields_send_mode = {
        str(f["key"]): str(f.get("send_mode") or "always")
        for f in (card_schema.get("fields") or [])
    }

    entries: list[dict[str, Any]] = []
    for cid in ordered_cids:
        core_parts = _build_card_core_parts(
            char_by_id[cid],
            card_schema,
            include_field_keys=for_update_state,
        )
        entries.append({**core_parts, "tail_lines": [], "appearance_status": None})

    brief_card_chars = int(preset.get("brief_card_chars", 90000))
    policy_role = "update_state" if for_update_state else "brief"
    card_policy = ROLE_PACKET_SPECS[policy_role]["trim_policy"]
    return _render_block4_with_trimming(
        entries,
        fields_send_mode,
        brief_card_chars,
        header_title=header_title,
        card_trim_order=list(card_policy["card_trim_order"]),
        card_trim_tiers=list(card_policy["card_trim_tiers"]),
    )


def _build_prev_chapter_section_with_number(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int,
) -> tuple[str, int | None]:
    """Dựng khối CHƯƠNG TRƯỚC trọn vẹn không lọc điểm nhìn cho vai brief và trả kèm số chương."""
    latest_prev = _get_previous_active_chapter(connection, book_id, chapter_number)
    if latest_prev is None:
        return "", None
    ver_id = latest_prev.get("current_chapter_version_id")
    if ver_id is None:
        return "", None
    ver = get_chapter_version(connection, int(ver_id))
    if ver is None or not isinstance(ver.get("content"), str) or not ver["content"].strip():
        return "", None

    segments = split_chapter_scenes(ver["content"])
    if not segments:
        return "", None
    parts = [f"CẢNH {idx}\n{_to_nfc(seg)}" for idx, seg in enumerate(segments, start=1)]
    return "## CHƯƠNG TRƯỚC\n" + "\n\n".join(parts), int(latest_prev["number"])


def _build_prev_chapter_section(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int,
) -> str:
    """Dựng khối CHƯƠNG TRƯỚC trọn vẹn không lọc điểm nhìn cho vai brief."""
    section_text, _ = _build_prev_chapter_section_with_number(
        connection, book_id, chapter_number
    )
    return section_text


def _compact_outline_for_brief(obj: Any) -> Any:
    """Thu gọn dàn ý cho brief: bỏ khóa có giá trị là mảng rỗng và lore_ids (đã có khối riêng), giữ nguyên khóa null."""
    if isinstance(obj, dict):
        result: dict[str, Any] = {}
        for k, v in obj.items():
            if isinstance(v, list):
                if len(v) == 0 or k == "lore_ids":
                    continue
                result[k] = [_compact_outline_for_brief(item) for item in v]
            elif isinstance(v, dict):
                result[k] = _compact_outline_for_brief(v)
            else:
                result[k] = v
        return result
    if isinstance(obj, list):
        return [_compact_outline_for_brief(item) for item in obj]
    return obj


def _build_unknown_list_with_meta(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
    preset: dict[str, Any] | None = None,
) -> tuple[dict[int, list[dict[str, Any]]], set[int]]:
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(chapter["book_id"])
    eff_preset = (
        preset
        if isinstance(preset, dict)
        else get_effective_preset(connection, book_id)
    )
    knowledge_on = bool(eff_preset.get("knowledge_tracking_enabled", True))

    chars = list_characters(connection, book_id, include_deleted=False)
    char_by_id = {int(c["id"]): c for c in chars}

    raw_scenes = (outline.get("scenes") or []) if isinstance(outline, dict) else []
    dict_scenes = [sc for sc in raw_scenes if isinstance(sc, dict)]

    parsed_scenes: list[dict[str, Any]] = []
    resolved_debt_ids: set[int] = set()
    for idx, scene in enumerate(dict_scenes, start=1):
        raw_sc_idx = scene.get("scene_index")
        sc_idx = (
            int(raw_sc_idx)
            if not isinstance(raw_sc_idx, bool) and isinstance(raw_sc_idx, int)
            else idx
        )

        pov_cid: int | None = None
        pov_raw = scene.get("pov")
        if isinstance(pov_raw, str):
            m_pov = _CHAR_ID_RE.fullmatch(pov_raw.strip())
            if m_pov is not None:
                cand_cid = int(m_pov.group(1))
                if cand_cid in char_by_id:
                    pov_cid = cand_cid

        present_cids: list[int] = []
        seen_cids: set[int] = set()
        for raw_person in scene.get("present") or []:
            m_char = _CHAR_ID_RE.fullmatch(str(raw_person).strip())
            if m_char is None:
                continue
            cid = int(m_char.group(1))
            if cid in char_by_id and cid not in seen_cids:
                seen_cids.add(cid)
                present_cids.append(cid)

        scene_revealed_fids: set[int] = set()
        for beat in scene.get("beats") or []:
            if not isinstance(beat, dict):
                continue
            for rev in beat.get("reveals") or []:
                if not isinstance(rev, dict):
                    continue
                raw_fid = rev.get("fact_id")
                if isinstance(raw_fid, str):
                    m_fact = _FACT_ID_RE.fullmatch(raw_fid.strip())
                    if m_fact is not None:
                        scene_revealed_fids.add(int(m_fact.group(1)))
            for act in beat.get("debt_actions") or []:
                if not isinstance(act, dict):
                    continue
                if act.get("action") not in ("partial", "payoff"):
                    continue
                raw_did = act.get("debt_id")
                if isinstance(raw_did, str):
                    m_debt = _DEBT_ID_RE.fullmatch(raw_did.strip())
                    if m_debt is not None:
                        resolved_debt_ids.add(int(m_debt.group(1)))

        parsed_scenes.append(
            {
                "scene_index": sc_idx,
                "pov_cid": pov_cid,
                "present_cids": present_cids,
                "revealed_fids": scene_revealed_fids,
            }
        )

    parsed_scenes.sort(key=lambda item: int(item["scene_index"]))

    active_facts = [
        fact
        for fact in list_story_facts(connection, book_id, include_deleted=False)
        if int(fact["common_knowledge"]) == 0
    ]
    author_only_fact_ids = {
        int(fact["id"]) for fact in active_facts if int(fact["author_only"]) == 1
    }

    unresolved_debts = [
        debt
        for debt in list_foreshadows(connection, book_id, include_deleted=False)
        if debt.get("status") in ("open", "partially")
        and int(debt["id"]) not in resolved_debt_ids
    ]

    result: dict[int, list[dict[str, Any]]] = {}
    for idx_pos, sc in enumerate(parsed_scenes):
        sc_idx = int(sc["scene_index"])
        pov_cid = sc["pov_cid"]
        present_cids = sc["present_cids"]
        effective_revealed_fids: set[int] = set(sc["revealed_fids"])
        if pov_cid is not None:
            for prev_sc in parsed_scenes[:idx_pos]:
                if pov_cid in prev_sc["present_cids"]:
                    effective_revealed_fids.update(prev_sc["revealed_fids"])

        items: list[dict[str, Any]] = []
        for fact in active_facts:
            fid = int(fact["id"])
            if int(fact["author_only"]) == 1:
                items.append(
                    {
                        "kind": "fact",
                        "id": fid,
                        "label": str(fact["label"]),
                        "hiders": [],
                    }
                )
                continue
            if not knowledge_on:
                continue
            k_status_by_cid = {
                int(k["character_id"]): str(k["status"])
                for k in (fact.get("knowledge") or [])
            }
            pov_knows = pov_cid is not None and k_status_by_cid.get(pov_cid) == "knows"
            if pov_knows or fid in effective_revealed_fids:
                continue
            if int(fact["is_secret"]) == 1:
                hiders = [
                    str(char_by_id[cid]["name"])
                    for cid in present_cids
                    if cid != pov_cid and k_status_by_cid.get(cid) == "knows"
                ]
            else:
                hiders = []
            items.append(
                {
                    "kind": "fact",
                    "id": fid,
                    "label": str(fact["label"]),
                    "hiders": hiders,
                }
            )

        for debt in unresolved_debts:
            items.append(
                {
                    "kind": "debt",
                    "id": int(debt["id"]),
                    "label": _display_foreshadow_label(debt),
                    "hiders": [],
                }
            )
        result[sc_idx] = items

    return result, author_only_fact_ids


def build_unknown_list(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
) -> dict[int, list[dict[str, Any]]]:
    """Lập danh sách sự thật điểm nhìn chưa biết và nợ truyện chưa giải theo từng cảnh."""
    unknown_by_scene, _ = _build_unknown_list_with_meta(
        connection, chapter_id, outline
    )
    return unknown_by_scene


def _resolve_anchor_display_name(
    connection: sqlite3.Connection,
    book_id: int,
    anchor: Any,
) -> tuple[str, str]:
    if not isinstance(anchor, dict):
        return "", ""
    kind = str(anchor.get("kind") or "")
    raw_id = _to_nfc(str(anchor.get("id") or "")).strip()
    if not raw_id:
        return "", ""
    parts = raw_id.split("-", 1)
    if len(parts) != 2 or not parts[1].isdigit():
        return raw_id, ""
    num_id = int(parts[1])
    if kind == "debt":
        row = connection.execute(
            "SELECT label, content FROM foreshadow WHERE id = ? AND book_id = ?",
            (num_id, book_id),
        ).fetchone()
        if row is not None:
            name = _to_nfc(str(row[0] or "")).strip() or _to_nfc(str(row[1] or "")).strip()
            return raw_id, name
    elif kind == "thread":
        row = connection.execute(
            "SELECT title FROM plot_thread WHERE id = ? AND book_id = ?",
            (num_id, book_id),
        ).fetchone()
        if row is not None:
            return raw_id, _to_nfc(str(row[0] or "")).strip()
    elif kind == "goal":
        row = connection.execute(
            "SELECT content FROM character_goal WHERE id = ?",
            (num_id,),
        ).fetchone()
        if row is not None:
            return raw_id, _to_nfc(str(row[0] or "")).strip()
    elif kind == "fact":
        row = connection.execute(
            "SELECT label FROM story_fact WHERE id = ? AND book_id = ?",
            (num_id, book_id),
        ).fetchone()
        if row is not None:
            return raw_id, _to_nfc(str(row[0] or "")).strip()
    return raw_id, ""


def _build_parallel_scene_outline_notes(
    connection: sqlite3.Connection,
    book_id: int,
    outline: dict[str, Any],
    profile: dict[str, Any],
    char_by_id: dict[int, dict[str, Any]],
) -> list[str]:
    main_pov_cid = profile.get("pov_character_id")
    if main_pov_cid is None:
        return []
    raw_scenes = [sc for sc in (outline.get("scenes") or []) if isinstance(sc, dict)]
    ordered_scenes = [
        sc
        for _, sc in sorted(
            enumerate(raw_scenes),
            key=lambda pair: (int(pair[1].get("scene_index") or 0), pair[0]),
        )
    ]
    notes: list[str] = []
    for sc in ordered_scenes:
        pov_raw = _to_nfc(str(sc.get("pov") or "")).strip()
        if not is_parallel_scene(main_pov_cid, pov_raw, sc.get("present") or []):
            continue
        sc_idx = int(sc["scene_index"])
        m_pov = _CHAR_ID_RE.fullmatch(pov_raw)
        if m_pov is not None and int(m_pov.group(1)) in char_by_id:
            cid = int(m_pov.group(1))
            pov_display = f"C-{cid} {_to_nfc(str(char_by_id[cid].get('name') or '')).strip()}"
        else:
            pov_display = pov_raw
        anchor_id, anchor_name = _resolve_anchor_display_name(
            connection, book_id, sc.get("anchor")
        )
        if anchor_id and anchor_name:
            anchor_display = f"{anchor_id} {anchor_name}"
        elif anchor_id:
            anchor_display = anchor_id
        else:
            anchor_display = "(chưa có)"
        notes.append(
            f"Cảnh {sc_idx} là cảnh song song (điểm nhìn {pov_display}; neo: {anchor_display})."
        )
    return notes


_BRIEF_BUILDER_GROUPS: frozenset[str] = frozenset(
    {
        "role_prompt",
        "pov_directive",
        *ROLE_PACKET_SPECS["brief"]["world_groups"],
        "scene_lore_entries",
        "present_character_cards",
        "present_dual_cards",
        "memory_candidates",
        "open_debts",
        "forbidden_reveals",
        "address_terms",
        "previous_chapter",
        "author_direction",
        "chapter_outline",
    }
)
_register_role_builder_groups("brief", _BRIEF_BUILDER_GROUPS)


def _resolve_brief_budget(preset: dict[str, Any]) -> int:
    """Lấy trần ký tự ngân sách cho vai brief."""
    budget_map = preset.get("context_budget_chars")
    if isinstance(budget_map, dict) and "brief" in budget_map:
        return int(budget_map["brief"])
    return int(DEFAULT_CONTEXT_BUDGET_CHARS["brief"])


def _build_brief_packet_with_candidates(
    connection: sqlite3.Connection,
    chapter_id: int,
    preset: dict[str, Any],
    direction: str | None = None,
) -> tuple[RolePacket, dict[str, Any]]:
    """Ráp RolePacket cho vai brief kèm kết quả render_brief_candidates."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    plan = get_chapter_plan(connection, chapter_id)
    if plan is None or not isinstance(plan.get("outline_json"), dict):
        from app.api import _tag_error

        raise _tag_error(ValueError("Chương chưa có dàn ý đã duyệt."), "w_pack_need_outline")

    outline = plan["outline_json"]
    book_id = int(chapter["book_id"])
    chapter_number = int(chapter["number"])

    # Dựng trước khối CHƯƠNG TRƯỚC để đường c biết có bản chương trước có chữ hay không
    block_9, prev_active_ch_num = _build_prev_chapter_section_with_number(
        connection, book_id, chapter_number
    )
    drop_order = list(ROLE_PACKET_SPECS["brief"]["trim_policy"]["candidate_drop_order"])
    cand_res = render_brief_candidates(
        connection,
        chapter_id,
        outline,
        preset,
        prev_active_chapter_number=prev_active_ch_num,
        drop_order=drop_order,
    )
    candidates = cand_res["candidates"]

    profile = get_setting_profile(connection, book_id) or {}
    chars = list_characters(connection, book_id, include_deleted=False)
    char_by_id = {int(c["id"]): c for c in chars}
    card_schema = load_character_card_schema()

    ordered_present_cids, _, scene_infos = _extract_outline_scenes_info(
        connection, book_id, chapter_number, outline, char_by_id
    )

    # 1. Lời dặn vai brief (+ bổ sung/ghi chú của preset -> system)
    brief_md_text, _ = load_prompt_file("brief.md")
    role_prompt_text = build_role_prompt("brief", [brief_md_text], preset)

    # 2. Ngôi kể (book)
    pov_lines = [
        line
        for line in _build_narrative_pov_lines(profile, char_by_id, include_char_id=True)
        if line.strip()
    ]
    block_2 = "## Ngôi kể\n" + "\n".join(pov_lines) if pov_lines else ""

    # 3. Các khối thế giới qua bảng khai (mặc định: Câu dặn bối cảnh)
    world_blocks = build_world_blocks_for_role(
        connection, "brief", book_id, profile=profile
    )

    # 4. Hồ sơ nhân vật có mặt (có cắt bậc khi vượt brief_card_chars)
    fields_send_mode = {
        str(f["key"]): str(f.get("send_mode") or "always")
        for f in (card_schema.get("fields") or [])
    }
    state_attrs = {
        str(k): _to_nfc(str(v)) for k, v in (card_schema["state"]["attrs"] or {}).items()
    }
    looks_absent_threshold = int(preset.get("looks_absent_chapters", 10))
    open_appearance_by_char = _fetch_open_appearance_by_char(
        connection, book_id, chapter_number, char_by_id
    )

    lines_a = (candidates.get("lines_by_path") or {}).get("a") or []
    cand_text_for_pos = _to_nfc(
        "\n".join(lines_a) + "\n" + str(candidates.get("text") or "")
    )
    first_pos: dict[str, int] = {}
    for match in _CANDIDATE_LINE_ID_RE.finditer(cand_text_for_pos):
        uid = match.group(1)
        if uid not in first_pos:
            first_pos[uid] = match.start()

    items_by_id = candidates.get("items_by_id") or {}
    now_milestone_by_cid = _fetch_character_now_milestones(
        connection, book_id, ordered_present_cids, profile
    )
    state_meta_by_id = {
        int(sr["id"]): (sr.get("from_chapter_number"), sr.get("valid_from_day"))
        for sr in _fetch_book_state_rows(connection, book_id)
    }
    goal_rows = connection.execute(
        "SELECT cg.id, cg.opened_chapter_number "
        "FROM character_goal cg "
        "JOIN character c ON c.id = cg.character_id "
        "WHERE c.book_id = ? AND c.deleted = 0",
        (book_id,),
    ).fetchall()
    goal_meta_by_id = {
        int(r[0]): (int(r[1]) if r[1] is not None else None) for r in goal_rows
    }
    chapter_start_day_by_num = {
        int(ch["number"]): (
            int(ch["story_day_start"]) if ch.get("story_day_start") is not None else None
        )
        for ch in list_chapters(connection, book_id)
    }
    char_entries = [
        _build_char_card_entry(
            char_row=char_by_id[cid],
            chapter_number=chapter_number,
            looks_absent_threshold=looks_absent_threshold,
            open_appearance=open_appearance_by_char.get(cid),
            card_schema=card_schema,
            state_attrs=state_attrs,
            cand_text=cand_text_for_pos,
            first_pos=first_pos,
            items_by_id=items_by_id,
            now_milestone=now_milestone_by_cid.get(cid, ""),
            state_meta_by_id=state_meta_by_id,
            goal_meta_by_id=goal_meta_by_id,
            chapter_start_day_by_num=chapter_start_day_by_num,
            profile=profile,
        )
        for cid in ordered_present_cids
    ]

    # Kiểm chẵn lẻ đường a với khối "Tình trạng hiện tại": lệch thì giữ dòng đường a của người đó và ghi nhật ký, không ném lỗi
    present_sg_by_cid: dict[int, set[str]] = {}
    for cid_p, c_entry in zip(ordered_present_cids, char_entries):
        sg_set: set[str] = set()
        for tail_ln in c_entry.get("tail_lines") or []:
            m_tail = _CANDIDATE_LINE_ID_RE.match(tail_ln)
            if m_tail is not None and m_tail.group(1).startswith(("S-", "G-")):
                sg_set.add(m_tail.group(1))
        present_sg_by_cid[int(cid_p)] = sg_set

    has_missing_path_a = False
    for ln_a in lines_a:
        m_a = _CANDIDATE_LINE_ID_RE.match(ln_a)
        if m_a is None:
            continue
        uid_a = m_a.group(1)
        item_a = items_by_id.get(uid_a) or {}
        owner_cid = item_a.get("character_id")
        if owner_cid is None or uid_a not in present_sg_by_cid.get(int(owner_cid), set()):
            has_missing_path_a = True
            break

    if has_missing_path_a:
        cand_res = render_brief_candidates(
            connection,
            chapter_id,
            outline,
            preset,
            prev_active_chapter_number=prev_active_ch_num,
            drop_order=drop_order,
            present_card_sg_uids_by_cid=present_sg_by_cid,
        )
        candidates = cand_res["candidates"]

    brief_card_chars = int(preset.get("brief_card_chars", 90000))
    brief_policy = ROLE_PACKET_SPECS["brief"]["trim_policy"]
    block_4 = _render_block4_with_trimming(
        char_entries,
        fields_send_mode,
        brief_card_chars,
        card_trim_order=list(brief_policy["card_trim_order"]),
        card_trim_tiers=list(brief_policy["card_trim_tiers"]),
    )
    block_4b = _build_present_dual_cards_block(
        connection=connection,
        book_id=book_id,
        chapter_number=chapter_number,
        scene_infos=scene_infos,
        ordered_present_cids=ordered_present_cids,
        char_by_id=char_by_id,
        card_schema=card_schema,
    )

    # 5. Khối ứng viên + Bảng ai biết gì (đã bỏ đường a & b và lọc theo 1.1)
    cand_text = _to_nfc(str(cand_res.get("text") or ""))
    cand_section = (
        cand_text.strip()
        if cand_text.strip()
        else "## Ứng viên ký ức\n(chưa có)"
    )
    has_path_i = bool((candidates.get("lines_by_path") or {}).get("i"))
    if has_path_i:
        block_5 = cand_section
    else:
        block_5 = f"{cand_section}\n### Bảng ai biết gì\n(chưa có)"

    # 6. Nợ truyện
    block_6 = "## Nợ truyện\n(chưa có)"

    # 7. Danh sách cấm lộ ở chương này
    unknown_by_scene, author_only_fact_ids = _build_unknown_list_with_meta(
        connection, chapter_id, outline, preset=preset
    )
    unknown_lines: list[str] = []
    seen_debt_items: dict[int, str] = {}
    for sc_idx in sorted(unknown_by_scene):
        for item in unknown_by_scene[sc_idx]:
            if item["kind"] == "fact":
                fid = int(item["id"])
                label = item["label"]
                if fid in author_only_fact_ids:
                    unknown_lines.append(
                        f'- Cảnh {sc_idx}: sự thật "{label}" chỉ tác giả biết — '
                        "không đưa vào phần gửi vai viết."
                    )
                else:
                    line = (
                        f'- Cảnh {sc_idx}: người điểm nhìn chưa biết sự thật "{label}" — '
                        "không đưa nội dung của nó vào phần gửi vai viết."
                    )
                    if item["hiders"]:
                        hiders_str = ", ".join(item["hiders"])
                        line = (
                            f"{line} {hiders_str} đang giấu: "
                            "chỉ ghi tên gọi ở dòng của người giấu."
                        )
                    unknown_lines.append(line)
            elif item["kind"] == "debt":
                did = int(item["id"])
                if did not in seen_debt_items:
                    seen_debt_items[did] = str(item["label"])
    for did in sorted(seen_debt_items):
        unknown_lines.append(
            f'- Cả chương: nợ truyện "{seen_debt_items[did]}" chưa được giải ở chương này — '
            "không đưa lời giải vào phần gửi vai viết."
        )
    block_7 = "## Danh sách cấm lộ ở chương này\n" + (
        "\n".join(unknown_lines) if unknown_lines else "(chưa có)"
    )

    # 8. Xưng hô hiện có (chỉ in dòng cặp, bỏ dòng Ghi chú ở brief)
    pairs: list[tuple[int, int]] = []
    seen_pairs: set[tuple[int, int]] = set()
    for info in scene_infos:
        sc_cids = info["present_cids"]
        if len(sc_cids) < 2:
            continue
        for cid_a, cid_b in combinations(sc_cids, 2):
            pair = (min(cid_a, cid_b), max(cid_a, cid_b))
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                pairs.append(pair)
    addr_entries = _build_address_term_entries(
        connection,
        book_id,
        None,
        pairs,
        char_by_id,
    )
    addr_lines = [
        _to_nfc(str(entry["pair_line"]))
        for entry in addr_entries
        if entry.get("pair_line")
    ]
    block_8 = "## Xưng hô hiện có\n" + (
        "\n".join(addr_lines) if addr_lines else "(chưa có)"
    )

    # 9b. Định hướng của tác giả (nguyên văn; trống thì bỏ khối)
    norm_direction = _to_nfc(direction).strip() if isinstance(direction, str) else ""
    block_direction = (
        f"## Định hướng của tác giả\n{norm_direction}" if norm_direction else ""
    )

    # 10. Dàn ý đã duyệt (JSON gọn không thụt dòng, bỏ mảng rỗng, giữ null)
    parallel_notes = _build_parallel_scene_outline_notes(
        connection, book_id, outline, profile, char_by_id
    )
    compacted_outline = _compact_outline_for_brief(outline)
    outline_json_text = json.dumps(
        compacted_outline, ensure_ascii=False, separators=(",", ":")
    )
    if parallel_notes:
        block_10 = (
            "## Dàn ý đã duyệt\n"
            + "\n".join(parallel_notes)
            + "\n"
            + outline_json_text
        )
    else:
        block_10 = "## Dàn ý đã duyệt\n" + outline_json_text

    spec_meta = {item["group"]: item for item in ROLE_PACKET_SPECS["brief"]["groups"]}

    def _blk(group: str, content: str, *, status: str = "sent", reason: str | None = None, meta: dict[str, Any] | None = None) -> ContextBlock:
        if group not in _BRIEF_BUILDER_GROUPS:
            from app.api import _tag_error

            raise _tag_error(
                ValueError(f"Nhóm '{group}' chưa được khai trong _BRIEF_BUILDER_GROUPS."),
                "er_app_file_broken",
            )
        m = spec_meta[group]
        return ContextBlock(
            group=group,
            stability=str(m["stability"]),
            content=content,
            droppable=bool(m["droppable"]),
            label=str(m["label"]),
            status=status,
            reason=reason,
            meta=dict(meta or {}),
        )

    raw_blocks: list[ContextBlock] = [
        _blk("role_prompt", role_prompt_text),
    ]
    if block_2:
        raw_blocks.append(_blk("pov_directive", block_2))
    raw_blocks.extend(world_blocks)
    if block_4:
        card_status = "trimmed" if len(block_4) > brief_card_chars else "sent"
        raw_blocks.append(
            _blk(
                "present_character_cards",
                block_4,
                status=card_status,
                reason=(f"vượt trần thẻ {brief_card_chars:,} ký tự" if card_status == "trimmed" else None),
            )
        )
    if block_4b:
        raw_blocks.append(_blk("present_dual_cards", block_4b))
    raw_blocks.append(
        _blk(
            "memory_candidates",
            block_5,
            status=str(cand_res["status"]),
            reason=cand_res["reason"],
            meta={"dropped_items": list(cand_res.get("dropped_items") or [])},
        )
    )
    raw_blocks.extend(
        [
            _blk("open_debts", block_6),
            _blk("forbidden_reveals", block_7),
            _blk("address_terms", block_8),
        ]
    )
    if block_9:
        raw_blocks.append(_blk("previous_chapter", block_9))
    if block_direction:
        raw_blocks.append(_blk("author_direction", block_direction))
    raw_blocks.append(_blk("chapter_outline", block_10))

    ref_blocks, ref_count = apply_cross_block_references(
        "brief",
        raw_blocks,
        debt_fact_links=cand_res.get("debt_fact_links") or {},
    )
    stats_with_refs = dict(cand_res.get("stats") or {})
    stats_with_refs["reference_count"] = ref_count

    # Thông tin thế giới theo cảnh: gói quá dài thì bớt từ mục của cảnh cuối
    lore_items = _collect_scene_lore(connection, book_id, outline)
    brief_budget = _resolve_brief_budget(preset)

    def _assemble(n_lore: int) -> RolePacket:
        extra_log: dict[str, Any] = {
            "reference_count": ref_count,
            "brief_candidates_stats": stats_with_refs,
        }
        blocks = list(ref_blocks)
        if lore_items:
            blocks.append(
                _blk("scene_lore_entries", **_render_scene_lore(lore_items, n_lore, brief_budget))
            )
            extra_log["scene_lore_entries"] = _scene_lore_log(lore_items, n_lore)
        return assemble_role_packet("brief", blocks, extra_log=extra_log)

    n_lore = len(lore_items)
    packet = _assemble(n_lore)
    while n_lore > 0 and len(packet.text) > brief_budget:
        n_lore -= 1
        packet = _assemble(n_lore)
    return packet, cand_res


def build_brief_packet(
    connection: sqlite3.Connection,
    chapter_id: int,
    preset: dict[str, Any],
    direction: str | None = None,
) -> RolePacket:
    """Ráp gói đầu vào có nhãn và nhật ký cho vai brief."""
    packet, _ = _build_brief_packet_with_candidates(
        connection, chapter_id, preset, direction=direction
    )
    return packet


def build_brief_prompt(
    connection: sqlite3.Connection,
    chapter_id: int,
    preset: dict[str, Any],
    direction: str | None = None,
) -> str:
    """Ráp toàn bộ đầu vào cho vai brief (giữ nguyên mã C-, E-, S-, G-)."""
    return build_brief_packet(
        connection, chapter_id, preset, direction=direction
    ).text


def _count_brief_text_chars(brief: dict[str, Any]) -> int:
    """Đếm tổng len mọi giá trị chuỗi trong bản giao, trừ mã id và khóa used_ids."""
    total = 0

    def _walk(node: Any) -> None:
        nonlocal total
        if isinstance(node, str):
            if _ENTITY_TOKEN_RE.fullmatch(node) is None:
                total += len(node)
        elif isinstance(node, list):
            for item in node:
                _walk(item)
        elif isinstance(node, dict):
            for val in node.values():
                _walk(val)

    for key, value in brief.items():
        if key == "used_ids":
            continue
        _walk(value)
    return total


def _resolve_char_cid(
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


def _compile_withheld_pattern(raw_sentence: str) -> tuple[re.Pattern[str], int] | None:
    """Biên dịch một câu withheld thành regex khớp trọn câu (chỉ nới khoảng trắng và dấu câu cuối)."""
    if not isinstance(raw_sentence, str):
        return None
    sentence_nfc = _to_nfc(raw_sentence).strip()
    if not sentence_nfc:
        return None
    core = sentence_nfc.rstrip(_TRAILING_SENTENCE_PUNCT).strip()
    if not core:
        return None
    trailing = sentence_nfc[len(core) :].strip()
    tokens = core.split()
    if not tokens:
        return None
    core_re = r"\s+".join(re.escape(tok) for tok in tokens)
    closing_cls = re.escape(_CLOSING_QUOTES_BRACKETS)
    prefix_re = rf"(?P<prefix>(?:^|\r?\n)[ \t]*|[.?!…;][{closing_cls}]*[ \t]+)"
    right_word_bound = r"(?!\w)" if re.match(r"\w", core[-1]) else ""
    if trailing:
        right_part = rf"(?:{re.escape(trailing)}(?=$|\s)|{right_word_bound}(?=$|\r?\n))"
    elif core[-1] in _CLOSING_QUOTES_BRACKETS:
        inner = core.rstrip(_CLOSING_QUOTES_BRACKETS).strip()
        if inner and inner[-1] in _TRAILING_SENTENCE_PUNCT:
            right_part = r"(?:\.\.\.|[.?!…;])?(?=$|\s)"
        else:
            right_part = r"(?:(?:\.\.\.|[.?!…;])(?=$|\s)|(?=$|\r?\n))"
    else:
        right_part = rf"{right_word_bound}(?:(?:\.\.\.|[.?!…;])(?=$|\s)|(?=$|\r?\n))"
    return re.compile(f"{prefix_re}{core_re}{right_part}"), len(core)


def _compile_withheld_patterns(sentences: list[str]) -> list[re.Pattern[str]]:
    """Biên dịch và sắp danh sách câu withheld theo độ dài giảm dần."""
    compiled: list[tuple[int, re.Pattern[str]]] = []
    for raw in sentences:
        item = _compile_withheld_pattern(raw)
        if item is not None:
            pat, core_len = item
            compiled.append((core_len, pat))
    compiled.sort(key=lambda pair: -pair[0])
    return [pat for _, pat in compiled]


def _remove_withheld_from_text(text: str, patterns: list[re.Pattern[str]]) -> str:
    """Xóa mọi câu khớp patterns khỏi text và dọn khoảng trắng, dấu câu, dòng trống thừa."""
    text_nfc = _to_nfc(text)
    if not text_nfc or not patterns:
        return text_nfc
    work = text_nfc
    changed = False
    for pat in patterns:
        while True:
            work, count = pat.subn(r"\g<prefix>", work)
            if count == 0:
                break
            changed = True
    if not changed:
        return text_nfc

    cleaned_lines: list[str] = []
    for raw_line in work.splitlines():
        line = re.sub(r"[ \t]{2,}", " ", raw_line)
        line = re.sub(r"[ \t]+([.,;:?!…])", r"\1", line)
        line = re.sub(r"(?:[ \t]*;[ \t]*){2,}", "; ", line)
        line = re.sub(r",[ \t]*,", ",", line)
        line = re.sub(r"^[ \t]*[;,:]+[ \t]*", "", line)
        line = re.sub(r"[ \t]*[;,]+$", "", line)
        line = line.strip()
        if line:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


def _collect_withheld_by_cid(
    brief: dict[str, Any],
    char_by_id: dict[int, dict[str, Any]],
) -> dict[int, list[str]]:
    """Gom toàn bộ câu withheld theo cid trên mọi cảnh của chương."""
    result: dict[int, list[str]] = {}
    seen_by_cid: dict[int, set[str]] = {}
    for sc in brief.get("scenes") or []:
        if not isinstance(sc, dict):
            continue
        for person in sc.get("people") or []:
            if not isinstance(person, dict):
                continue
            cid = _resolve_char_cid(person.get("character"), char_by_id)
            if cid is None:
                continue
            raw_list = person.get("withheld")
            if not isinstance(raw_list, list):
                continue
            seen = seen_by_cid.setdefault(cid, set())
            out = result.setdefault(cid, [])
            for raw_item in raw_list:
                if not isinstance(raw_item, str):
                    continue
                cleaned = _to_nfc(raw_item).strip()
                if cleaned and cleaned not in seen:
                    seen.add(cleaned)
                    out.append(cleaned)
    return result


def _build_always_sent_texts_by_cid(
    connection: sqlite3.Connection,
    chapter_id: int | None,
    brief: dict[str, Any],
    outline: dict[str, Any] | None = None,
) -> dict[int, list[str]]:
    """Thu thập các đoạn chữ phần luôn gửi của từng nhân vật để đối chiếu withheld (02 §6.4 điểm 5)."""
    book_id: int | None = None
    ch_row = get_chapter(connection, chapter_id) if chapter_id is not None else None
    if ch_row is not None:
        book_id = int(ch_row["book_id"])
    else:
        row = connection.execute(
            "SELECT DISTINCT book_id FROM character WHERE deleted = 0 ORDER BY book_id ASC LIMIT 1"
        ).fetchone()
        if row is not None:
            book_id = int(row["book_id"])
    if book_id is None:
        return {}

    chars = list_characters(connection, book_id, include_deleted=False)
    char_by_id = {int(c["id"]): c for c in chars}
    if not char_by_id:
        return {}
    names_by_char_id = {cid: _to_nfc(str(c["name"])) for cid, c in char_by_id.items()}

    if ch_row is not None:
        chapter_number = int(ch_row["number"])
    else:
        all_ch = list_chapters(connection, book_id)
        chapter_number = max((int(ch["number"]) for ch in all_ch), default=1)

    effective_outline = outline
    if effective_outline is None and chapter_id is not None:
        try:
            plan = get_chapter_plan(connection, chapter_id)
        except LookupError:
            plan = None
        if plan is not None and isinstance(plan.get("outline_json"), dict):
            effective_outline = plan["outline_json"]

    outline_scenes_by_idx: dict[int, dict[str, Any]] = {}
    scene_day_by_idx: dict[int, int | None] = {}
    if isinstance(effective_outline, dict):
        o_scenes = [
            sc for sc in (effective_outline.get("scenes") or []) if isinstance(sc, dict)
        ]
        for o_sc in o_scenes:
            o_idx = o_sc.get("scene_index")
            if isinstance(o_idx, int) and not isinstance(o_idx, bool):
                outline_scenes_by_idx[o_idx] = o_sc
        for o_sc, (_, s_day) in zip(
            o_scenes,
            _resolve_scene_days(connection, book_id, chapter_number, effective_outline),
        ):
            sc_idx_val = o_sc.get("scene_index")
            if isinstance(sc_idx_val, int) and not isinstance(sc_idx_val, bool):
                scene_day_by_idx[sc_idx_val] = s_day

    extra_present_cids: set[int] = set()
    main_present_cids: set[int] = set()
    pov_days_by_cid: dict[int, list[int | None]] = {}
    pair_days_by_canon: dict[tuple[int, int], list[int | None]] = {}

    for sc in brief.get("scenes") or []:
        if not isinstance(sc, dict):
            continue
        raw_sc_idx = sc.get("scene_index")
        sc_idx = (
            int(raw_sc_idx)
            if isinstance(raw_sc_idx, int) and not isinstance(raw_sc_idx, bool)
            else None
        )
        sc_day = scene_day_by_idx.get(sc_idx) if sc_idx is not None else None
        o_sc = outline_scenes_by_idx.get(sc_idx) if sc_idx is not None else None

        pov_cid: int | None = None
        if o_sc is not None:
            pov_cid = _resolve_char_cid(o_sc.get("pov"), char_by_id)
        if pov_cid is None and isinstance(sc.get("pov"), dict):
            pov_cid = _resolve_char_cid(sc["pov"].get("character"), char_by_id)
        if pov_cid is not None:
            pov_days_by_cid.setdefault(pov_cid, []).append(sc_day)

        main_cids_in_scene: list[int] = []
        seen_in_scene: set[int] = set()
        for person in sc.get("people") or []:
            if not isinstance(person, dict):
                continue
            cid = _resolve_char_cid(person.get("character"), char_by_id)
            if cid is None or cid in seen_in_scene:
                continue
            seen_in_scene.add(cid)
            char_tier = str(char_by_id[cid].get("tier") or "extra")
            if char_tier == "extra":
                extra_present_cids.add(cid)
                continue
            raw_pres = str(person.get("presence") or "").strip()
            eff_pres = "passing" if (raw_pres == "passing" and cid != pov_cid) else "main"
            if eff_pres == "main":
                main_present_cids.add(cid)
                main_cids_in_scene.append(cid)

        for idx_a, cid_a in enumerate(main_cids_in_scene):
            for cid_b in main_cids_in_scene[idx_a + 1 :]:
                canon = (min(cid_a, cid_b), max(cid_a, cid_b))
                pair_days_by_canon.setdefault(canon, []).append(sc_day)

    card_schema = load_character_card_schema()
    schema_fields = list(card_schema.get("fields") or [])
    state_attrs: dict[str, str] = {
        str(k): _to_nfc(str(v))
        for k, v in ((card_schema.get("state") or {}).get("attrs") or {}).items()
    }

    sources_by_cid: dict[int, list[str]] = {}

    def _add_source(cid: int, raw_val: Any) -> None:
        if raw_val is None:
            return
        raw_str = _to_nfc(str(raw_val)).strip()
        if not raw_str:
            return
        bucket = sources_by_cid.setdefault(cid, [])
        bucket.append(raw_str)
        stripped = _to_nfc(
            strip_entity_ids(raw_str, names_by_char_id, strip_debt_fact_ids=True)
        ).strip()
        if stripped and stripped != raw_str:
            bucket.append(stripped)

    for cid in extra_present_cids:
        core = _parse_core_json(char_by_id[cid].get("core_json"))
        _add_source(cid, core.get("snapshot"))

    for cid in main_present_cids:
        char_row = char_by_id[cid]
        char_tier = str(char_row.get("tier") or "extra")
        core = _parse_core_json(char_row.get("core_json"))
        is_pov_any = cid in pov_days_by_cid
        for field in schema_fields:
            if char_tier not in (field.get("tiers") or ()):
                continue
            send_mode = str(field.get("send_mode") or "always")
            if send_mode == "always" or (send_mode == "pov_only" and is_pov_any):
                _add_source(cid, core.get(str(field["key"])))

    if pov_days_by_cid:
        state_rows_by_char: dict[int, list[dict[str, Any]]] = {}
        for sr in _fetch_book_state_rows(connection, book_id):
            state_rows_by_char.setdefault(int(sr["subject_character_id"]), []).append(sr)
        for cid, pov_days in pov_days_by_cid.items():
            _add_source(cid, char_by_id[cid].get("now_text"))
            for sr in state_rows_by_char.get(cid, ()):
                if any(_ledger_row_effective(sr, chapter_number, s_day) for s_day in pov_days):
                    raw_val = sr.get("value")
                    _add_source(cid, raw_val)
                    attr_key = str(sr.get("attr_key") or "")
                    attr_label = state_attrs.get(attr_key, attr_key)
                    val_nfc = _to_nfc(str(raw_val or "")).strip()
                    if val_nfc:
                        _add_source(cid, f"{attr_label}: {val_nfc}")

    if pair_days_by_canon:
        pair_rows = _fetch_book_character_pairs(connection, book_id)
        relations_by_pair: dict[tuple[int, int], list[dict[str, Any]]] = {}
        for rel in _fetch_book_relations(connection, book_id):
            relations_by_pair.setdefault(
                (int(rel["from_character_id"]), int(rel["to_character_id"])), []
            ).append(rel)

        for pair_row in pair_rows:
            first_id = int(pair_row["first_character_id"])
            second_id = int(pair_row["second_character_id"])
            canon = (first_id, second_id)
            sc_days = pair_days_by_canon.get(canon)
            if not sc_days:
                continue
            shared_raw = pair_row.get("shared_history")
            _add_source(first_id, shared_raw)
            _add_source(second_id, shared_raw)
            for from_id, to_id in ((first_id, second_id), (second_id, first_id)):
                from_name = names_by_char_id.get(from_id, "")
                to_name = names_by_char_id.get(to_id, "")
                for rel in relations_by_pair.get((from_id, to_id), ()):
                    if not any(
                        _ledger_row_effective(rel, chapter_number, s_day)
                        for s_day in sc_days
                    ):
                        continue
                    role_raw = rel.get("bond_role")
                    note_raw = rel.get("note")
                    _add_source(first_id, role_raw)
                    _add_source(second_id, role_raw)
                    _add_source(first_id, note_raw)
                    _add_source(second_id, note_raw)
                    role_clean = _to_nfc(
                        strip_entity_ids(
                            str(role_raw or ""),
                            names_by_char_id,
                            strip_debt_fact_ids=True,
                        )
                    ).strip()
                    note_clean = _to_nfc(
                        strip_entity_ids(
                            str(note_raw or ""),
                            names_by_char_id,
                            strip_debt_fact_ids=True,
                        )
                    ).strip()
                    if role_clean and note_clean:
                        body = f"{role_clean} — {note_clean}"
                        _add_source(first_id, body)
                        _add_source(second_id, body)
                    else:
                        body = role_clean or note_clean
                    if body and from_name and to_name:
                        full_line = f"{from_name} với {to_name}: {body}"
                        _add_source(first_id, full_line)
                        _add_source(second_id, full_line)

    return sources_by_cid


def check_brief(
    brief: Any,
    candidates: dict[str, Any],
    present_character_ids: dict[int, list[int]],
    max_text_chars: int = _DEFAULT_BRIEF_TEXT_CHARS,
    outline: dict[str, Any] | None = None,
    connection: sqlite3.Connection | None = None,
    chapter_id: int | None = None,
) -> list[dict[str, str]]:
    """Kiểm bản giao theo B1–B4, B6 (chỉ kiểm, không sửa)."""
    errors: list[dict[str, str]] = []

    # B1: bỏ chốt dò từ khóa; giữ sườn rỗng tới khi phiên tổng thể dọn.
    forbidden_secrets: list[Any] = []
    if forbidden_secrets:
        for secret in forbidden_secrets:
            errors.append({"code": "B1", "message": str(secret)})

    if not isinstance(brief, dict):
        return errors

    scenes = [sc for sc in (brief.get("scenes") or []) if isinstance(sc, dict)]
    scenes_by_idx: dict[int, dict[str, Any]] = {}
    for sc in scenes:
        sc_idx = sc.get("scene_index")
        if not isinstance(sc_idx, bool) and isinstance(sc_idx, int):
            scenes_by_idx[sc_idx] = sc

    outline_scenes_by_idx: dict[int, dict[str, Any]] = {}
    if isinstance(outline, dict) and isinstance(outline.get("scenes"), list):
        for o_sc in outline["scenes"]:
            if isinstance(o_sc, dict):
                o_idx = o_sc.get("scene_index")
                if not isinstance(o_idx, bool) and isinstance(o_idx, int):
                    outline_scenes_by_idx[o_idx] = o_sc

    # B2: callbacks[].id hoặc used_ids[] không có trong candidates["used_ids"]
    valid_uids = {
        str(uid)
        for uid in ((candidates or {}).get("used_ids") or [])
        if isinstance(uid, str)
    }
    for sc in scenes:
        sc_idx = sc.get("scene_index")
        for cb in sc.get("callbacks") or []:
            cb_id = cb.get("id") if isinstance(cb, dict) else cb
            if not isinstance(cb_id, str) or cb_id not in valid_uids:
                errors.append(
                    {
                        "code": "B2",
                        "message": (
                            f"Cảnh {sc_idx}: callbacks có mã '{cb_id}' "
                            "không nằm trong danh sách ứng viên."
                        ),
                    }
                )
    for uid in brief.get("used_ids") or []:
        if not isinstance(uid, str) or uid not in valid_uids:
            errors.append(
                {
                    "code": "B2",
                    "message": (
                        f"Mục used_ids có mã '{uid}' không nằm trong danh sách ứng viên."
                    ),
                }
            )

    # B3: thiếu nhân vật có mặt, thiếu/sai presence, hoặc main không phải điểm nhìn thiếu outward
    for sc_idx, expected_cids in present_character_ids.items():
        sc = scenes_by_idx.get(sc_idx)
        pov_token = ""
        o_sc = outline_scenes_by_idx.get(sc_idx)
        if o_sc is not None and isinstance(o_sc.get("pov"), str):
            pov_token = o_sc["pov"].strip()
        if not pov_token and sc is not None and isinstance(sc.get("pov"), dict):
            raw_pov = sc["pov"].get("character")
            if isinstance(raw_pov, str):
                pov_token = raw_pov.strip()

        person_by_token: dict[str, dict[str, Any]] = {}
        if sc is not None:
            for person in sc.get("people") or []:
                if isinstance(person, dict) and isinstance(person.get("character"), str):
                    tok = person["character"].strip()
                    if tok not in person_by_token:
                        person_by_token[tok] = person

        for cid in expected_cids:
            token = f"C-{int(cid)}"
            if token not in person_by_token:
                errors.append(
                    {
                        "code": "B3",
                        "message": f"Cảnh {sc_idx}: thiếu nhân vật có mặt {token}.",
                    }
                )
                continue
            person = person_by_token[token]
            raw_presence = person.get("presence")
            presence = raw_presence.strip() if isinstance(raw_presence, str) else ""
            if presence not in ("main", "passing"):
                errors.append(
                    {
                        "code": "B3",
                        "message": f"Cảnh {sc_idx}: nhân vật {token} thiếu hoặc sai 'presence'.",
                    }
                )
                continue
            if presence == "main" and token != pov_token:
                raw_outward = person.get("outward")
                if not isinstance(raw_outward, str) or not _to_nfc(raw_outward).strip():
                    errors.append(
                        {
                            "code": "B3",
                            "message": (
                                f"Cảnh {sc_idx}: nhân vật tương tác chính {token} "
                                "(không phải điểm nhìn) thiếu 'outward'."
                            ),
                        }
                    )

    # B4: vượt trần chữ bản giao
    text_chars = _count_brief_text_chars(brief)
    if text_chars > max_text_chars:
        errors.append(
            {
                "code": "B4",
                "message": (
                    f"Bản giao dài {text_chars} ký tự, vượt trần {max_text_chars} ký tự."
                ),
            }
        )

    # B6: câu trong withheld phải có nguyên văn trong phần luôn gửi của đúng nhân vật đó (02 §6.4 điểm 5)
    if connection is not None:
        has_any_withheld = any(
            isinstance(person, dict) and person.get("withheld") not in (None, [])
            for sc in scenes
            for person in (sc.get("people") or [])
        )
        if has_any_withheld:
            always_sent_by_cid = _build_always_sent_texts_by_cid(
                connection, chapter_id, brief, outline
            )
            for sc in scenes:
                sc_idx = sc.get("scene_index")
                for person in sc.get("people") or []:
                    if not isinstance(person, dict):
                        continue
                    raw_withheld = person.get("withheld")
                    if raw_withheld is None or raw_withheld == []:
                        continue
                    raw_tok = person.get("character")
                    tok = raw_tok.strip() if isinstance(raw_tok, str) else ""
                    if not isinstance(raw_withheld, list):
                        errors.append(
                            {
                                "code": "B6",
                                "message": f"Cảnh {sc_idx}: khóa 'withheld' của {tok} phải là danh sách.",
                            }
                        )
                        continue
                    m_tok = _CHAR_ID_RE.fullmatch(tok)
                    cid = int(m_tok.group(1)) if m_tok is not None else None
                    sources = always_sent_by_cid.get(cid, []) if cid is not None else []
                    for item in raw_withheld:
                        if not isinstance(item, str):
                            errors.append(
                                {
                                    "code": "B6",
                                    "message": f"Cảnh {sc_idx}: mục trong 'withheld' của {tok} phải là chuỗi.",
                                }
                            )
                            continue
                        compiled = _compile_withheld_pattern(item)
                        if compiled is None or not any(
                            compiled[0].search(src) for src in sources
                        ):
                            cleaned_item = _to_nfc(item).strip()
                            errors.append(
                                {
                                    "code": "B6",
                                    "message": (
                                        f"Cảnh {sc_idx}: câu trong 'withheld' của {tok} "
                                        f"không có nguyên văn trong phần luôn gửi của nhân vật này: '{cleaned_item}'."
                                    ),
                                }
                            )

    return errors


def _compute_b5_warnings(
    preset: dict[str, Any],
    effective_config: dict[str, Any],
    writing_run_id: int | None = None,
) -> list[dict[str, str]]:
    model_override = None
    if writing_run_id is not None:
        from app.pipeline.writing_run import _get_step_model_override

        model_override = _get_step_model_override(writing_run_id, "brief")

    try:
        _, _, max_tokens, _ = _resolve_role_call_settings(
            "brief",
            preset,
            effective_config,
            model_override=model_override,
        )
    except AIGatewayError:
        return []

    if max_tokens is None:
        return []
    if max_tokens < _B5_MIN_OUTPUT_TOKENS:
        return [
            {
                "code": "B5",
                "message": (
                    f"Số token ra tối đa của model vai brief là {max_tokens}, "
                    "dưới 32.000: bản giao dài có thể bị cắt. Nâng ở màn Cài đặt."
                ),
            }
        ]
    return []


def _normalize_brief_multi_id(raw_ref: Any) -> Any:
    if not isinstance(raw_ref, str):
        return raw_ref
    for pfx in _BRIEF_MULTI_ID_PREFIXES:
        resolved, _ = resolve_entity_id(raw_ref, pfx, allow_bare_int=False)
        if resolved is not None:
            return resolved
    return raw_ref


def _normalize_brief_enums_and_ids_in_place(data: Any) -> None:
    """Chuẩn hóa nhẹ liệt kê (B2) và mã thực thể (B4) trong bản giao JSON."""
    if not isinstance(data, dict):
        return
    if isinstance(data.get("used_ids"), list):
        data["used_ids"] = [_normalize_brief_multi_id(x) for x in data["used_ids"]]
    scenes = data.get("scenes")
    if not isinstance(scenes, list):
        return
    for sc in scenes:
        if not isinstance(sc, dict):
            continue
        pov = sc.get("pov")
        if isinstance(pov, str):
            pov = sc["pov"] = {"character": pov}
        if isinstance(pov, dict) and "character" in pov:
            res_pov, _ = resolve_entity_id(pov["character"], "C", allow_bare_int=True)
            if res_pov is not None:
                pov["character"] = res_pov
        people = sc.get("people")
        if isinstance(people, list):
            for person in people:
                if not isinstance(person, dict):
                    continue
                if "character" in person:
                    res_p, _ = resolve_entity_id(person["character"], "C", allow_bare_int=True)
                    if res_p is not None:
                        person["character"] = res_p
                if isinstance(person.get("presence"), str):
                    norm_pres = normalize_enum_value(
                        person["presence"], _VALID_BRIEF_PRESENCES, field_key="presence"
                    )
                    if norm_pres is not None:
                        person["presence"] = norm_pres
                wants = person.get("wants")
                if isinstance(wants, dict):
                    if "from" in wants and wants["from"]:
                        res_from, _ = resolve_entity_id(wants["from"], "C", allow_bare_int=True)
                        if res_from is not None:
                            wants["from"] = res_from
                    if isinstance(wants.get("stance"), str):
                        norm_st = normalize_enum_value(
                            wants["stance"], _VALID_BRIEF_STANCES, field_key="stance"
                        )
                        if norm_st is not None:
                            wants["stance"] = norm_st
        callbacks = sc.get("callbacks")
        if isinstance(callbacks, list):
            for cb in callbacks:
                if isinstance(cb, dict) and "id" in cb:
                    cb["id"] = _normalize_brief_multi_id(cb["id"])


def _check_brief_shape(
    data: Any,
    expected_scene_indices: list[int],
    outline: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Kiểm khuôn JSON đầu ra của vai brief (mã lỗi 'json')."""
    if not isinstance(data, dict):
        return [{"code": "json", "message": "Bản giao phải là đối tượng JSON."}]

    _normalize_brief_enums_and_ids_in_place(data)
    errors: list[dict[str, str]] = []
    for req_top in BRIEF_REQUIRED_TOP_KEYS:
        if req_top not in data:
            errors.append(
                {"code": "json", "message": f"Bản giao thiếu danh sách '{req_top}'."}
            )
            return errors
    if "frame" in data and not isinstance(data["frame"], dict):
        errors.append(
            {"code": "json", "message": "Khóa 'frame' của bản giao phải là đối tượng."}
        )
    for key in ("used_ids", "additions", "notes_for_next_outline"):
        if key in data and not isinstance(data[key], list):
            errors.append(
                {
                    "code": "json",
                    "message": f"Khóa '{key}' của bản giao phải là danh sách.",
                }
            )
    if (
        "ends_on" in data
        and data["ends_on"] is not None
        and not isinstance(data["ends_on"], str)
    ):
        errors.append(
            {
                "code": "json",
                "message": "Khóa 'ends_on' của bản giao phải là chuỗi hoặc null.",
            }
        )

    raw_scenes = data.get("scenes")
    if not isinstance(raw_scenes, list):
        errors.append(
            {"code": "json", "message": "Bản giao thiếu danh sách 'scenes'."}
        )
        return errors

    outline_scenes_by_idx: dict[int, dict[str, Any]] = {}
    if isinstance(outline, dict) and isinstance(outline.get("scenes"), list):
        for o_sc in outline["scenes"]:
            if not isinstance(o_sc, dict):
                continue
            o_idx = o_sc.get("scene_index")
            if not isinstance(o_idx, bool) and isinstance(o_idx, int):
                outline_scenes_by_idx[o_idx] = o_sc

    seen_indices: list[int] = []
    seen_set: set[int] = set()
    for pos, sc in enumerate(raw_scenes, start=1):
        if not isinstance(sc, dict):
            errors.append(
                {"code": "json", "message": f"Mục scenes[{pos}] phải là đối tượng."}
            )
            continue
        sc_idx = sc.get("scene_index")
        if isinstance(sc_idx, bool) or not isinstance(sc_idx, int):
            errors.append(
                {
                    "code": "json",
                    "message": f"Cảnh vị trí {pos} thiếu 'scene_index' là số nguyên.",
                }
            )
            continue
        if sc_idx in seen_set:
            errors.append(
                {
                    "code": "json",
                    "message": f"Bản giao bị trùng scene_index {sc_idx}.",
                }
            )
        seen_set.add(sc_idx)
        seen_indices.append(sc_idx)

        if sc.get("pov") is not None and not isinstance(sc["pov"], dict):
            errors.append(
                {
                    "code": "json",
                    "message": f"Cảnh {sc_idx}: khóa 'pov' phải là đối tượng.",
                }
            )
        people = sc.get("people")
        if not isinstance(people, list):
            errors.append(
                {
                    "code": "json",
                    "message": f"Cảnh {sc_idx}: khóa 'people' phải là danh sách.",
                }
            )
        else:
            for p_pos, person in enumerate(people, start=1):
                if not isinstance(person, dict) or not isinstance(
                    person.get("character"), str
                ):
                    errors.append(
                        {
                            "code": "json",
                            "message": (
                                f"Cảnh {sc_idx}, people[{p_pos}]: phải là đối tượng "
                                "có trường 'character' là chuỗi."
                            ),
                        }
                    )
                elif "withheld" in person:
                    raw_withheld = person["withheld"]
                    if not isinstance(raw_withheld, list) or not all(
                        isinstance(item, str) for item in raw_withheld
                    ):
                        errors.append(
                            {
                                "code": "json",
                                "message": (
                                    f"Cảnh {sc_idx}, people[{p_pos}]: khóa 'withheld' "
                                    "phải là danh sách chuỗi."
                                ),
                            }
                        )

        for sc_list_key in ("callbacks", "must"):
            if sc_list_key in sc and not isinstance(sc[sc_list_key], list):
                errors.append(
                    {
                        "code": "json",
                        "message": f"Cảnh {sc_idx}: khóa '{sc_list_key}' phải là danh sách.",
                    }
                )
        if (
            isinstance(sc.get("callbacks"), list)
            and len(sc["callbacks"]) > _MAX_BRIEF_CALLBACKS_PER_SCENE
        ):
            errors.append(
                {
                    "code": "json",
                    "message": (
                        f"Cảnh {sc_idx}: 'callbacks' tối đa {_MAX_BRIEF_CALLBACKS_PER_SCENE} mục, "
                        f"đang có {len(sc['callbacks'])}."
                    ),
                }
            )

        if sc_idx in outline_scenes_by_idx:
            raw_o_beats = outline_scenes_by_idx[sc_idx].get("beats")
            o_beats = raw_o_beats if isinstance(raw_o_beats, list) else []
            num_beats = len(o_beats)
            beats_plan = sc.get("beats_plan")
            if not isinstance(beats_plan, list):
                errors.append(
                    {
                        "code": "json",
                        "message": f"Cảnh {sc_idx}: thiếu 'beats_plan' (danh sách diễn biến từng nhịp).",
                    }
                )
            else:
                seen_beats: set[int] = set()
                reported_dup_beats: set[int] = set()
                for bp_pos, entry in enumerate(beats_plan, start=1):
                    if not isinstance(entry, dict):
                        errors.append(
                            {
                                "code": "json",
                                "message": (
                                    f"Cảnh {sc_idx}, beats_plan[{bp_pos}]: cần 'beat' là số thứ tự "
                                    "nhịp trong cảnh và 'how' là chuỗi khác rỗng."
                                ),
                            }
                        )
                        continue
                    beat_num = entry.get("beat")
                    raw_how = entry.get("how")
                    valid_beat_num = (
                        not isinstance(beat_num, bool)
                        and isinstance(beat_num, int)
                        and 1 <= beat_num <= num_beats
                    )
                    valid_how = isinstance(raw_how, str) and bool(
                        _to_nfc(raw_how).strip()
                    )
                    if not valid_beat_num or not valid_how:
                        errors.append(
                            {
                                "code": "json",
                                "message": (
                                    f"Cảnh {sc_idx}, beats_plan[{bp_pos}]: cần 'beat' là số thứ tự "
                                    "nhịp trong cảnh và 'how' là chuỗi khác rỗng."
                                ),
                            }
                        )
                        continue
                    raw_basis = entry.get("basis")
                    valid_basis = isinstance(raw_basis, str) and bool(
                        _to_nfc(raw_basis).strip()
                    )
                    if not valid_basis:
                        errors.append(
                            {
                                "code": "json",
                                "message": (
                                    f"Cảnh {sc_idx}, beats_plan[{bp_pos}]: "
                                    "cần 'basis' là chuỗi khác rỗng."
                                ),
                            }
                        )
                        continue
                    if beat_num in seen_beats:
                        if beat_num not in reported_dup_beats:
                            reported_dup_beats.add(beat_num)
                            errors.append(
                                {
                                    "code": "json",
                                    "message": (
                                        f"Cảnh {sc_idx}: nhịp {beat_num} bị ghi hai lần ở 'beats_plan'."
                                    ),
                                }
                            )
                    else:
                        seen_beats.add(beat_num)

                for k, o_beat in enumerate(o_beats, start=1):
                    beat_mode = o_beat.get("mode") if isinstance(o_beat, dict) else None
                    if beat_mode != "fixed" and k not in seen_beats:
                        errors.append(
                            {
                                "code": "json",
                                "message": (
                                    f"Cảnh {sc_idx}: nhịp mở {k} chưa có diễn biến ở 'beats_plan'."
                                ),
                            }
                        )

    expected_set = set(expected_scene_indices)
    missing = [idx for idx in expected_scene_indices if idx not in seen_set]
    extra = [idx for idx in seen_indices if idx not in expected_set]
    if missing:
        errors.append(
            {
                "code": "json",
                "message": f"Bản giao thiếu cảnh scene_index: {missing}.",
            }
        )
    if extra:
        errors.append(
            {
                "code": "json",
                "message": f"Bản giao dư cảnh scene_index lạ: {extra}.",
            }
        )

    return errors


def _truncate_head_at_whitespace(text: str, max_len: int) -> str:
    if max_len <= 0 or not text:
        return ""
    if len(text) <= max_len:
        return text
    if text[max_len].isspace():
        return text[:max_len].rstrip()
    head = text[:max_len]
    for idx in range(len(head) - 1, -1, -1):
        if head[idx].isspace():
            return head[:idx].rstrip()
    return head


def _trim_brief_to_budget(brief: dict[str, Any], max_text_chars: int) -> None:
    """Cắt callbacks rồi background rồi setting từ cảnh cuối khi vượt trần B4."""
    scenes = [sc for sc in (brief.get("scenes") or []) if isinstance(sc, dict)]

    for sc in reversed(scenes):
        callbacks = sc.get("callbacks")
        if not isinstance(callbacks, list):
            continue
        while callbacks and _count_brief_text_chars(brief) > max_text_chars:
            callbacks.pop()
        if _count_brief_text_chars(brief) <= max_text_chars:
            return

    for field_name in ("background", "setting"):
        for sc in reversed(scenes):
            excess = _count_brief_text_chars(brief) - max_text_chars
            if excess <= 0:
                return
            raw_val = sc.get(field_name)
            if isinstance(raw_val, str) and raw_val:
                target_len = max(0, len(raw_val) - excess)
                sc[field_name] = _truncate_head_at_whitespace(raw_val, target_len)


def _repair_brief(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
    brief_dict: dict[str, Any],
    candidates: dict[str, Any],
    present_by_scene: dict[int, list[int]],
    errors: list[dict[str, str]],
    max_text_chars: int,
) -> None:
    """Sửa B2, B3, B4 trên bản giao AI trả về (thực hiện ngay trên dict)."""
    error_codes = {err["code"] for err in errors}

    if "B2" in error_codes:
        valid_uids = {
            str(uid)
            for uid in ((candidates or {}).get("used_ids") or [])
            if isinstance(uid, str)
        }
        for sc in brief_dict.get("scenes") or []:
            if isinstance(sc, dict) and isinstance(sc.get("callbacks"), list):
                sc["callbacks"] = [
                    cb
                    for cb in sc["callbacks"]
                    if isinstance(cb, dict)
                    and isinstance(cb.get("id"), str)
                    and cb["id"] in valid_uids
                ]
        if isinstance(brief_dict.get("used_ids"), list):
            brief_dict["used_ids"] = [
                uid
                for uid in brief_dict["used_ids"]
                if isinstance(uid, str) and uid in valid_uids
            ]

    if "B3" in error_codes:
        from app.pipeline.brief_fallback import build_fallback_brief

        fallback_brief = build_fallback_brief(connection, chapter_id, outline)
        fb_people_by_scene: dict[int, dict[str, dict[str, Any]]] = {}
        for fb_sc in fallback_brief.get("scenes") or []:
            if not isinstance(fb_sc, dict):
                continue
            sc_idx = fb_sc.get("scene_index")
            if isinstance(sc_idx, bool) or not isinstance(sc_idx, int):
                continue
            by_token: dict[str, dict[str, Any]] = {}
            for person in fb_sc.get("people") or []:
                if isinstance(person, dict) and isinstance(person.get("character"), str):
                    by_token[person["character"].strip()] = person
            fb_people_by_scene[sc_idx] = by_token

        for sc in brief_dict.get("scenes") or []:
            if not isinstance(sc, dict):
                continue
            sc_idx = sc.get("scene_index")
            if isinstance(sc_idx, bool) or not isinstance(sc_idx, int):
                continue
            people_list = sc.get("people")
            if not isinstance(people_list, list):
                continue
            existing_tokens = {
                p["character"].strip()
                for p in people_list
                if isinstance(p, dict) and isinstance(p.get("character"), str)
            }
            for person in people_list:
                if not isinstance(person, dict):
                    continue
                raw_presence = person.get("presence")
                if not isinstance(raw_presence, str) or raw_presence.strip() not in ("main", "passing"):
                    person["presence"] = "main"
                else:
                    person["presence"] = raw_presence.strip()
            fb_map = fb_people_by_scene.get(sc_idx, {})
            for cid in present_by_scene.get(sc_idx, []):
                token = f"C-{cid}"
                if token not in existing_tokens and token in fb_map:
                    people_list.append(copy.deepcopy(fb_map[token]))
                    existing_tokens.add(token)

    if "B6" in error_codes:
        always_sent_by_cid = _build_always_sent_texts_by_cid(
            connection, chapter_id, brief_dict, outline
        )
        for sc in brief_dict.get("scenes") or []:
            if not isinstance(sc, dict):
                continue
            for person in sc.get("people") or []:
                if not isinstance(person, dict):
                    continue
                raw_withheld = person.get("withheld")
                if raw_withheld is None:
                    continue
                if not isinstance(raw_withheld, list):
                    person["withheld"] = []
                    continue
                raw_tok = person.get("character")
                tok = raw_tok.strip() if isinstance(raw_tok, str) else ""
                m_tok = _CHAR_ID_RE.fullmatch(tok)
                cid = int(m_tok.group(1)) if m_tok is not None else None
                sources = always_sent_by_cid.get(cid, []) if cid is not None else []
                kept_withheld: list[str] = []
                for item in raw_withheld:
                    if not isinstance(item, str):
                        continue
                    compiled = _compile_withheld_pattern(item)
                    if compiled is not None and any(
                        compiled[0].search(src) for src in sources
                    ):
                        kept_withheld.append(item)
                person["withheld"] = kept_withheld

    if _count_brief_text_chars(brief_dict) > max_text_chars:
        _trim_brief_to_budget(brief_dict, max_text_chars)


def run_brief(
    connection: sqlite3.Connection,
    chapter_id: int,
    writing_run_id: int | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Chạy vai brief, sửa lỗi B2–B4 hoặc rơi về lối lùi, lưu chapter_plan và trả bản giao."""
    from app.pipeline.brief_fallback import build_fallback_brief, render_brief_text

    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    plan = get_chapter_plan(connection, chapter_id)
    if plan is None or not isinstance(plan.get("outline_json"), dict):
        from app.api import _tag_error

        raise _tag_error(ValueError("Chương chưa có dàn ý đã duyệt."), "w_pack_need_outline")

    outline = plan["outline_json"]
    book_id = int(chapter["book_id"])
    chapter_number = int(chapter["number"])
    preset = get_effective_preset(connection, book_id)

    run_direction: str | None = None
    if writing_run_id is not None:
        dir_row = connection.execute(
            "SELECT direction FROM writing_run WHERE id = ?",
            (writing_run_id,),
        ).fetchone()
        if dir_row is not None:
            run_direction = dir_row[0]

    from app.pipeline.action_lock import (
        STALE_INPUT_RUN_MESSAGE,
        StaleInputError,
        compute_input_hash,
    )

    packet, cand_res = _build_brief_packet_with_candidates(
        connection, chapter_id, preset, direction=run_direction
    )
    prompt = packet.text
    initial_input_hash = compute_input_hash(prompt)
    effective_config = load_config() if config is None else config
    warnings = _compute_b5_warnings(preset, effective_config, writing_run_id=writing_run_id)

    over_budget = len(prompt) > _resolve_brief_budget(preset)

    _, brief_version = load_prompt_file("brief.md")
    expected_scene_indices = [
        int(sc["scene_index"])
        for sc in (outline.get("scenes") or [])
        if isinstance(sc, dict)
    ]

    res = call_role_json(
        connection,
        "brief",
        packet.messages,
        preset,
        check=lambda data: _check_brief_shape(data, expected_scene_indices, outline),
        writing_run_id=writing_run_id,
        prompt_version={"brief.md": brief_version},
        config=effective_config,
        transport=transport,
        chapter_id=chapter_id,
        packet_log=packet.packet_log,
    )

    if res["result"] == "fell_back" or not isinstance(res["data"], dict):
        brief_dict = copy.deepcopy(build_fallback_brief(connection, chapter_id, outline))
        gate_errors = list(res.get("errors") or [])
    else:
        brief_dict = copy.deepcopy(res["data"])
        chars = list_characters(connection, book_id, include_deleted=False)
        char_by_id = {int(c["id"]): c for c in chars}
        _, present_by_scene, _ = _extract_outline_scenes_info(
            connection, book_id, chapter_number, outline, char_by_id
        )
        candidates = cand_res["candidates"]
        brief_text_chars = int(preset.get("brief_text_chars", _DEFAULT_BRIEF_TEXT_CHARS))
        gate_errors = check_brief(
            brief_dict,
            candidates,
            present_by_scene,
            max_text_chars=brief_text_chars,
            outline=outline,
            connection=connection,
            chapter_id=chapter_id,
        )
        _repair_brief(
            connection=connection,
            chapter_id=chapter_id,
            outline=outline,
            brief_dict=brief_dict,
            candidates=candidates,
            present_by_scene=present_by_scene,
            errors=gate_errors,
            max_text_chars=brief_text_chars,
        )

    _inject_untouched_consequences_into_brief(
        connection, chapter_id, outline, brief_dict
    )
    brief_dict = filter_allowed_keys(brief_dict, BRIEF_JSON_SCHEMA)
    brief_text = render_brief_text(
        brief_dict,
        connection=connection,
        chapter_id=chapter_id,
        outline=outline,
    )
    from app.pipeline.writing_run import _assert_run_step_active

    try:
        connection.execute("BEGIN IMMEDIATE")
        _assert_run_step_active(connection, writing_run_id, "briefing")
        live_preset = get_effective_preset(connection, book_id)
        live_packet, _ = _build_brief_packet_with_candidates(
            connection, chapter_id, live_preset, direction=run_direction
        )
        if compute_input_hash(live_packet.text) != initial_input_hash:
            from app.api import _tag_error

            connection.rollback()
            raise _tag_error(
                StaleInputError(STALE_INPUT_RUN_MESSAGE),
                "sf_run_stale",
                {"n": int(chapter["number"]), "step": "soạn bản giao"},
            )
        connection.execute(
            "UPDATE chapter_plan SET brief_json = ?, brief_text = ? WHERE chapter_id = ?",
            (json.dumps(brief_dict, ensure_ascii=False), brief_text, chapter_id),
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    if writing_run_id is not None:
        step_row = connection.execute(
            "SELECT id, gate_results_json FROM writing_step "
            "WHERE writing_run_id = ? AND role = 'brief' "
            "ORDER BY id DESC LIMIT 1",
            (writing_run_id,),
        ).fetchone()
    else:
        step_row = connection.execute(
            "SELECT id, gate_results_json FROM writing_step "
            "WHERE writing_run_id IS NULL AND chapter_id = ? AND role = 'brief' "
            "ORDER BY id DESC LIMIT 1",
            (chapter_id,),
        ).fetchone()

    if step_row is not None:
        raw_gates = json.loads(step_row["gate_results_json"] or "[]")
        if isinstance(raw_gates, list) and raw_gates and isinstance(raw_gates[0], dict):
            gate_entry = dict(raw_gates[0])
        else:
            gate_entry = {"gate": "brief", "result": res["result"], "errors": []}
        gate_entry["errors"] = gate_errors
        gate_entry["warnings"] = warnings
        if over_budget:
            gate_entry["over_budget"] = True
        _update_gate_results(connection, int(step_row["id"]), [gate_entry])

    return brief_dict


def _inject_untouched_consequences_into_brief(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: Any,
    brief_dict: dict[str, Any],
) -> None:
    items = _untouched_consequences(connection, chapter_id, outline)
    if not items:
        return
    scenes = brief_dict.get("scenes")
    if not isinstance(scenes, list):
        return
    scenes_by_idx: dict[int, dict[str, Any]] = {}
    for sc in scenes:
        if isinstance(sc, dict):
            sc_idx = sc.get("scene_index")
            if isinstance(sc_idx, int) and not isinstance(sc_idx, bool):
                scenes_by_idx[sc_idx] = sc
    for uc in items:
        sc = scenes_by_idx.get(int(uc["scene_index"]))
        if sc is None:
            continue
        sentence = f"Cho thấy {uc['holder_name']} vẫn đang chịu hậu quả: {uc['label']}."
        must_list = sc.get("must")
        if not isinstance(must_list, list):
            must_list = []
            sc["must"] = must_list
        if sentence not in must_list:
            must_list.append(sentence)


def _run_briefing_step(
    connection: sqlite3.Connection,
    run: dict[str, Any],
    outline: Any,
    config: dict[str, Any] | None,
    transport: httpx.BaseTransport | None,
) -> None:
    """Chạy bước chuẩn bị bản giao (dùng vai AI brief nếu bật công tắc, ngược lại lối lùi)."""
    del outline
    chapter_id = int(run["chapter_id"])
    book_id = int(run["book_id"])
    preset = get_effective_preset(connection, book_id)

    if is_switch_on(preset, "brief_enabled"):
        run_brief(
            connection,
            chapter_id,
            writing_run_id=int(run["id"]),
            config=config,
            transport=transport,
        )
        return

    from app.pipeline.brief_fallback import build_fallback_brief, render_brief_text

    plan = get_chapter_plan(connection, chapter_id)
    if plan is None or not isinstance(plan.get("outline_json"), dict):
        from app.api import _tag_error

        raise _tag_error(ValueError("Chương chưa có dàn ý đã duyệt."), "w_pack_need_outline")

    plan_outline = plan["outline_json"]
    brief_dict = build_fallback_brief(connection, chapter_id, plan_outline)
    _inject_untouched_consequences_into_brief(
        connection, chapter_id, plan_outline, brief_dict
    )
    brief_text = render_brief_text(
        brief_dict,
        connection=connection,
        chapter_id=chapter_id,
        outline=plan_outline,
    )
    from app.pipeline.writing_run import _assert_run_step_active

    try:
        connection.execute(
            "UPDATE chapter_plan SET brief_json = ?, brief_text = ? WHERE chapter_id = ?",
            (json.dumps(brief_dict, ensure_ascii=False), brief_text, chapter_id),
        )
        _assert_run_step_active(connection, int(run["id"]), "briefing")
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
