"""Ráp đầu vào cho vai draft, chạy bước viết chương có stream và đệm phát trực tiếp."""

import json
import logging
import re
import sqlite3
import threading
import time
from typing import Any
import unicodedata

import httpx

logger = logging.getLogger(__name__)

from app.context_pack import (
    ContextBlock,
    DEFAULT_CONTEXT_BUDGET_CHARS,
    ROLE_PACKET_SPECS,
    RolePacket,
    assemble_role_packet,
    build_world_blocks_for_role,
)
from app.context_pack.builder import (
    _build_narrative_pov_lines,
    _register_role_builder_groups,
)
from app.context_pack.candidates import _resolve_scene_days
from app.context_pack.scene_lore_entries import _collect_scene_lore, _render_scene_lore, _scene_lore_log
from app.pipeline.brief_fallback import (
    _load_active_char_map,
    build_fallback_brief,
    render_brief_text,
)
from app.pipeline.outline import _CHAR_ID_RE, get_chapter_plan, render_outline_text
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.pipeline.summarize import _get_previous_active_chapter
from app.pipeline.writing_step import _update_gate_results, call_role
from app.preset import get_effective_preset
from app.storage import (
    get_chapter,
    get_chapter_version,
    list_chapters,
    save_chapter_content,
)
from app.style_check import count_words, split_chapter_scenes
from app.style_check.truncation import has_incomplete_story_ending
from app.world import (
    add_weekdays_to_dates,
    get_chapter_context,
    get_setting_profile,
    list_characters,
    list_fixed_facts,
    list_lore_entries,
    strip_entity_ids,
)

SHORT_CHAPTER_WORDS = 2200
LONG_CHAPTER_WORDS = 4000

_DRAFT_TASK_PROMPT = "Viết chương {so_chuong}, một chương giữa truyện; truyện còn tiếp sau chương này. Chỉ trả về nội dung chương."
_DRAFT_CONTINUE_PROMPT = 'Chương đang viết dở ở trên. Viết tiếp ngay từ sau câu cuối, không lặp lại gì đã viết, hoàn tất các nhịp còn lại của dàn ý rồi dừng theo mục "ends_on".'
_DRAFT_INCOMPLETE_ENDING_MESSAGE = (
    "Bản nháp dừng giữa câu nên chương bị cụt; lượt viết dừng trước bước sửa văn. "
    "Bản đã viết được lưu thành phiên bản AI; bấm Chạy tiếp để viết lại."
)
_SYSTEM_NOTICE_LINE = "- Thông báo hệ thống đặt trong ngoặc vuông […] trên dòng riêng."
_SCENE_BREAK_MARKER = "- Ngắt cảnh bằng một dòng chỉ có ***"
_SCENE_HEADER_LINE_RE = re.compile(r"^CẢNH\s+(\d+)\b")

_STREAM_LOCK = threading.Lock()
_STREAM_BUFFERS: dict[int, dict[str, Any]] = {}


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _new_stream_entry(generation: int) -> dict[str, Any]:
    return {
        "text": "",
        "done": False,
        "stage": "waiting_first",
        "stages": ["waiting_first"],
        "generation": generation,
        "started_at": time.monotonic(),
        "first_token_ms": None,
    }


def _stream_reset(writing_run_id: int) -> None:
    with _STREAM_LOCK:
        prev = _STREAM_BUFFERS.get(writing_run_id)
        next_gen = int(prev.get("generation", 0)) + 1 if prev is not None else 1
        _STREAM_BUFFERS[writing_run_id] = _new_stream_entry(next_gen)


def _stream_append(writing_run_id: int, chunk: str) -> None:
    if not chunk:
        return
    with _STREAM_LOCK:
        entry = _STREAM_BUFFERS.get(writing_run_id)
        if entry is None:
            entry = _new_stream_entry(1)
            _STREAM_BUFFERS[writing_run_id] = entry
        if entry["first_token_ms"] is None:
            entry["first_token_ms"] = max(
                0, int((time.monotonic() - float(entry["started_at"])) * 1000)
            )
        if entry["stage"] != "receiving":
            entry["stage"] = "receiving"
            stages = entry["stages"]
            if not stages or stages[-1] != "receiving":
                stages.append("receiving")
        entry["text"] += chunk


def _stream_set_stage(writing_run_id: int, stage: str) -> None:
    with _STREAM_LOCK:
        entry = _STREAM_BUFFERS.get(writing_run_id)
        if entry is None:
            entry = _new_stream_entry(1)
            _STREAM_BUFFERS[writing_run_id] = entry
        entry["stage"] = stage
        stages = entry["stages"]
        if not stages or stages[-1] != stage:
            stages.append(stage)


def _stream_finish(writing_run_id: int) -> None:
    with _STREAM_LOCK:
        entry = _STREAM_BUFFERS.get(writing_run_id)
        if entry is None:
            entry = _new_stream_entry(1)
            _STREAM_BUFFERS[writing_run_id] = entry
        entry["done"] = True
        entry["stage"] = "done"
        stages = entry["stages"]
        if not stages or stages[-1] != "done":
            stages.append("done")


def _stream_snapshot(writing_run_id: int) -> tuple[str, bool] | None:
    with _STREAM_LOCK:
        entry = _STREAM_BUFFERS.get(writing_run_id)
        if entry is None:
            return None
        return str(entry["text"]), bool(entry["done"])


def _stream_state_snapshot(writing_run_id: int) -> dict[str, Any] | None:
    with _STREAM_LOCK:
        entry = _STREAM_BUFFERS.get(writing_run_id)
        if entry is None:
            return None
        elapsed_ms = max(0, int((time.monotonic() - float(entry["started_at"])) * 1000))
        return {
            "text": str(entry["text"]),
            "done": bool(entry["done"]),
            "stage": str(entry["stage"]),
            "stages": list(entry["stages"]),
            "generation": int(entry["generation"]),
            "elapsed_ms": elapsed_ms,
            "first_token_ms": (
                int(entry["first_token_ms"])
                if entry["first_token_ms"] is not None
                else None
            ),
        }


def _build_style_core_block(
    preset: dict[str, Any],
    setting_profile: dict[str, Any],
    chapter_context: dict[str, Any],
) -> str:
    raw_core, _ = load_prompt_file("style_core.md")
    target_words = int(preset.get("chapter_length_words", 3000))
    rendered = raw_core.replace("{so_chu}", str(target_words))

    include_system_notice = (
        "system" in (setting_profile.get("story_elements") or [])
        or chapter_context.get("story_layer") == "game"
    )
    if include_system_notice:
        lines = rendered.splitlines()
        new_lines: list[str] = []
        inserted = False
        for line in lines:
            new_lines.append(line)
            if not inserted and line == _SCENE_BREAK_MARKER:
                new_lines.append(_SYSTEM_NOTICE_LINE)
                inserted = True
        if not inserted:
            new_lines.append(_SYSTEM_NOTICE_LINE)
        rendered = "\n".join(new_lines)

    return _to_nfc(rendered)


def check_chapter_length(words: int) -> str | None:
    """Phân loại độ dài chương: 'short' (<2200), 'long' (>4000) hoặc None."""
    if words < SHORT_CHAPTER_WORDS:
        return "short"
    if words > LONG_CHAPTER_WORDS:
        return "long"
    return None


def _strip_text_lines(
    text: str,
    names_by_char_id: dict[int, str],
    *,
    keep_indent: bool = False,
) -> str:
    """Bỏ mã định danh theo từng dòng, giữ dòng trống (và thụt đầu dòng nếu cần)."""
    if not text:
        return ""
    cleaned_lines: list[str] = []
    for raw_line in text.splitlines():
        indent = ""
        if keep_indent:
            indent_len = len(raw_line) - len(raw_line.lstrip(" "))
            indent = raw_line[:indent_len]
        cleaned_body = strip_entity_ids(
            raw_line, names_by_char_id, strip_debt_fact_ids=True
        )
        if keep_indent:
            cleaned_lines.append(f"{indent}{cleaned_body}" if cleaned_body else "")
        else:
            cleaned_lines.append(cleaned_body)
    return _to_nfc("\n".join(cleaned_lines))


def _add_weekdays_to_outline_text(
    outline_text: str,
    scene_day_by_idx: dict[int, int | None],
    chapter_ref_day: int | None,
    profile: dict[str, Any],
) -> str:
    """Chèn thứ cho ngày dương lịch trong khối dàn ý gửi vai viết."""
    if not outline_text or profile.get("calendar_kind") != "solar":
        return outline_text
    out_lines: list[str] = []
    cur_ref_day = chapter_ref_day
    for line in outline_text.splitlines():
        if line.startswith("DÀN Ý CHƯƠNG "):
            out_lines.append(line)
            continue
        if line.startswith("Kết chương:"):
            out_lines.append(add_weekdays_to_dates(line, chapter_ref_day, profile))
            continue
        m_sc = _SCENE_HEADER_LINE_RE.match(line)
        if m_sc is not None:
            sc_idx = int(m_sc.group(1))
            sc_day = scene_day_by_idx.get(sc_idx)
            cur_ref_day = sc_day if sc_day is not None else chapter_ref_day
        out_lines.append(add_weekdays_to_dates(line, cur_ref_day, profile))
    return _to_nfc("\n".join(out_lines))


def _resolve_draft_budget(preset: dict[str, Any]) -> int:
    """Lấy trần ký tự ngân sách cho vai draft."""
    budget_map = preset.get("context_budget_chars")
    if isinstance(budget_map, dict) and "draft" in budget_map:
        return int(budget_map["draft"])
    return int(DEFAULT_CONTEXT_BUDGET_CHARS["draft"])


def _sanitize_draft_preset(
    preset: dict[str, Any],
    names_by_char_id: dict[int, str],
) -> dict[str, Any]:
    """Tạo bản sao preset đã bỏ mã định danh ở lời dặn bổ sung và ghi chú."""
    clean_preset = dict(preset)
    extra_prompts = preset.get("extra_role_prompts")
    if isinstance(extra_prompts, dict):
        clean_extra = dict(extra_prompts)
        if isinstance(clean_extra.get("draft"), str):
            clean_extra["draft"] = _strip_text_lines(
                clean_extra["draft"],
                names_by_char_id,
            )
        clean_preset["extra_role_prompts"] = clean_extra
    if isinstance(preset.get("custom_notes"), str):
        clean_preset["custom_notes"] = _strip_text_lines(
            preset["custom_notes"],
            names_by_char_id,
        )
    return clean_preset


def _parse_scene_present_ids(raw_present: Any) -> set[int]:
    """Lấy tập id nhân vật có mặt từ một dòng present_json của bảng scene."""
    if not isinstance(raw_present, str) or not raw_present.strip():
        return set()
    try:
        parsed = json.loads(raw_present)
    except json.JSONDecodeError:
        return set()
    if not isinstance(parsed, list):
        return set()
    result: set[int] = set()
    for entry in parsed:
        if isinstance(entry, dict):
            cid = entry.get("character_id")
            if not isinstance(cid, bool) and isinstance(cid, int):
                result.add(cid)
    return result


def _build_previous_chapter_block(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int,
    outline: dict[str, Any],
    names_by_char_id: dict[int, str],
) -> str:
    """Dựng khối CHƯƠNG TRƯỚC (chỉ các cảnh có mặt điểm nhìn)."""
    latest_prev = _get_previous_active_chapter(connection, book_id, chapter_number)
    if latest_prev is None:
        return ""

    cur_ver_id = latest_prev.get("current_chapter_version_id")
    if cur_ver_id is None:
        return ""

    ver = get_chapter_version(connection, int(cur_ver_id))
    if ver is None or not isinstance(ver.get("content"), str) or not ver["content"].strip():
        return ""
    raw_content = ver["content"]

    scenes = outline.get("scenes") if isinstance(outline, dict) else None
    first_pov = (
        scenes[0].get("pov")
        if isinstance(scenes, list) and scenes and isinstance(scenes[0], dict)
        else None
    )
    pov_match = (
        _CHAR_ID_RE.fullmatch(first_pov) if isinstance(first_pov, str) else None
    )
    if pov_match is None:
        return ""
    pov_cid = int(pov_match.group(1))

    sum_ver_id = latest_prev.get("summarized_chapter_version_id")
    if sum_ver_id is None:
        return ""
    scene_rows = connection.execute(
        "SELECT present_json FROM scene "
        "WHERE chapter_id = ? AND chapter_version_id = ? "
        "ORDER BY scene_index ASC, id ASC",
        (int(latest_prev["id"]), int(sum_ver_id)),
    ).fetchall()
    if not scene_rows:
        return ""

    scene_present_sets = [
        _parse_scene_present_ids(row["present_json"]) for row in scene_rows
    ]
    if all(pov_cid in pset for pset in scene_present_sets):
        selected_content = raw_content
    elif int(sum_ver_id) != int(cur_ver_id):
        return ""
    else:
        segments = split_chapter_scenes(raw_content)
        if len(segments) != len(scene_present_sets):
            return ""
        kept_segments = [
            segments[idx]
            for idx, pset in enumerate(scene_present_sets)
            if pov_cid in pset
        ]
        if not kept_segments:
            return ""
        selected_content = "\n\n***\n\n".join(kept_segments)

    cleaned_body = _strip_text_lines(selected_content, names_by_char_id).strip("\n")
    if not cleaned_body.strip():
        return ""
    return _to_nfc(f"CHƯƠNG TRƯỚC\n{cleaned_body}")


def _build_setting_clauses_block(
    profile: dict[str, Any],
    names_by_char_id: dict[int, str],
) -> str:
    clauses_text = _strip_text_lines(
        build_setting_clauses(profile),
        names_by_char_id,
    ).strip()
    return f"## Câu dặn bối cảnh\n{clauses_text}" if clauses_text else ""


def _build_pov_block(
    profile: dict[str, Any],
    char_by_id: dict[int, dict[str, Any]],
) -> str:
    return "## Ngôi kể\n" + _to_nfc("\n".join(_build_narrative_pov_lines(profile, char_by_id)))


def _build_style_note_block(
    preset: dict[str, Any],
    names_by_char_id: dict[int, str],
) -> str:
    raw_style_note = preset.get("style_note")
    style_note = (
        _strip_text_lines(raw_style_note, names_by_char_id).strip()
        if isinstance(raw_style_note, str)
        else ""
    )
    return f"## Văn phong của truyện\n{style_note}" if style_note else ""


def _build_brief_block(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
    plan: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    resolved_plan = get_chapter_plan(connection, chapter_id) if plan is None else plan
    saved_brief_json = resolved_plan.get("brief_json") if resolved_plan is not None else None
    saved_brief_text = resolved_plan.get("brief_text") if resolved_plan is not None else None
    if (
        isinstance(saved_brief_json, dict)
        and isinstance(saved_brief_text, str)
        and saved_brief_text.strip()
    ):
        return saved_brief_json, saved_brief_text
    brief_dict = build_fallback_brief(connection, chapter_id, outline)
    block_brief = render_brief_text(
        brief_dict,
        connection=connection,
        chapter_id=chapter_id,
        outline=outline,
    )
    return brief_dict, block_brief


def _build_outline_block(
    connection: sqlite3.Connection,
    chapter: dict[str, Any],
    outline: dict[str, Any],
    brief_dict: dict[str, Any] | None,
    profile: dict[str, Any],
    names_by_char_id: dict[int, str],
) -> str:
    book_id = int(chapter["book_id"])
    chapter_number = int(chapter["number"])
    raw_outline_text = render_outline_text(outline, chapter_number, brief=brief_dict)
    block_outline = _strip_text_lines(
        raw_outline_text,
        names_by_char_id,
        keep_indent=True,
    )
    if profile.get("calendar_kind") == "solar" and isinstance(outline, dict):
        scene_day_by_idx: dict[int, int | None] = {}
        chapter_ref_day: int | None = None
        o_scenes = [sc for sc in (outline.get("scenes") or []) if isinstance(sc, dict)]
        resolved_days = _resolve_scene_days(
            connection, book_id, chapter_number, outline, profile=profile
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
        if chapter_ref_day is None:
            raw_day = chapter.get("story_day_start")
            if raw_day is None:
                raw_day = chapter.get("story_day_end")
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
        block_outline = _add_weekdays_to_outline_text(
            block_outline,
            scene_day_by_idx,
            chapter_ref_day,
            profile,
        )
    return block_outline


_DRAFT_BUILDER_GROUPS: frozenset[str] = frozenset(
    {
        "role_prompt",
        "pov_directive",
        *ROLE_PACKET_SPECS["draft"]["world_groups"],
        "scene_lore_entries",
        "style_note",
        "style_core",
        "previous_chapter",
        "writing_brief",
        "chapter_outline",
        "partial_draft",
        "task_prompt",
    }
)
_register_role_builder_groups("draft", _DRAFT_BUILDER_GROUPS)


def _build_draft_packet_with_brief(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
    preset: dict[str, Any],
    *,
    partial_draft: str | None = None,
    continue_prompt: str | None = None,
) -> tuple[RolePacket, dict[str, Any]]:
    """Ráp RolePacket cho vai draft (hệ thống trước, sách trước, chương sau, câu nhiệm vụ cuối)."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(chapter["book_id"])
    chapter_number = int(chapter["number"])

    profile = get_setting_profile(connection, book_id) or {}
    chapter_ctx = get_chapter_context(connection, chapter_id) or {}
    _, char_by_id = _load_active_char_map(connection, chapter_id)
    names_by_char_id = {cid: _to_nfc(str(c["name"])) for cid, c in char_by_id.items()}

    # 1. Lời dặn draft.md (+ lời dặn bổ sung, ghi chú của preset đã sạch mã -> system)
    draft_md_text, _ = load_prompt_file("draft.md")
    clean_preset = _sanitize_draft_preset(preset, names_by_char_id)
    block_prompt = build_role_prompt("draft", [draft_md_text], clean_preset)

    # 2. Các khối thế giới theo bảng khai (mặc định: Câu dặn bối cảnh, Sự thật cố định, Sổ thiết lập)
    fixed_facts_rows = list_fixed_facts(connection, book_id)
    lore_rows = list_lore_entries(connection, book_id)
    draft_policy = ROLE_PACKET_SPECS["draft"]["trim_policy"]
    lore_filter = str(draft_policy["lore_filter"])
    world_blocks = build_world_blocks_for_role(
        connection,
        "draft",
        book_id,
        profile=profile,
        names_by_char_id=names_by_char_id,
        lore_entries=lore_rows,
        fixed_facts=fixed_facts_rows,
        lore_filter=lore_filter,
    )
    lore_lines: list[str] = []
    other_world_blocks: list[ContextBlock] = []
    for wb in world_blocks:
        if wb.group == "lore_entries":
            lines_w = wb.content.splitlines()
            if lines_w and lines_w[0] == "## Sổ thiết lập":
                lore_lines = lines_w[1:]
        else:
            other_world_blocks.append(wb)

    # 2b. Thông tin thế giới theo cảnh (chapter)
    lore_items = _collect_scene_lore(connection, book_id, outline)
    for item in lore_items:
        for key in ("title", "content"):
            item[key] = strip_entity_ids(
                item[key], names_by_char_id, strip_debt_fact_ids=True
            )

    # 3. Văn phong của truyện (book)
    block_style_note = _build_style_note_block(preset, names_by_char_id)

    # 4. Lõi văn phong (chapter — vì thêm dòng game theo story_layer của chương)
    block_style_core = _build_style_core_block(preset, profile, chapter_ctx)

    # 5. CHƯƠNG TRƯỚC (chapter)
    block_prev_chapter = _build_previous_chapter_block(
        connection,
        book_id,
        chapter_number,
        outline,
        names_by_char_id,
    )

    # 6. Bản giao (chapter)
    plan = get_chapter_plan(connection, chapter_id)
    brief_dict, block_brief = _build_brief_block(
        connection, chapter_id, outline, plan=plan
    )

    # 7. Dàn ý dạng chữ (chapter)
    block_outline = _build_outline_block(
        connection,
        chapter,
        outline,
        brief_dict,
        profile,
        names_by_char_id,
    )

    # 8. Bản viết dở (nếu gọi viết tiếp) và Câu nhiệm vụ (call, luôn ở cuối cùng)
    block_task = (
        _to_nfc(continue_prompt).strip()
        if isinstance(continue_prompt, str) and continue_prompt.strip()
        else _DRAFT_TASK_PROMPT.replace("{so_chuong}", str(chapter_number))
    )

    spec_meta = {item["group"]: item for item in ROLE_PACKET_SPECS["draft"]["groups"]}

    def _blk(
        group: str,
        content: str,
        *,
        status: str = "sent",
        reason: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> ContextBlock:
        if group not in _DRAFT_BUILDER_GROUPS:
            from app.api import _tag_error

            raise _tag_error(
                ValueError(f"Nhóm '{group}' chưa được khai trong _DRAFT_BUILDER_GROUPS."),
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

    budget_chars = _resolve_draft_budget(preset)

    def _assemble(n_lore: int, n_scene_lore: int) -> RolePacket:
        pkt_blocks: list[ContextBlock] = [
            _blk("role_prompt", block_prompt),
            _blk("pov_directive", _build_pov_block(profile, char_by_id)),
        ]
        pkt_blocks.extend(other_world_blocks)
        if block_style_note:
            pkt_blocks.append(_blk("style_note", block_style_note))
        if lore_lines:
            kept_lore = lore_lines[:n_lore]
            dropped_count = len(lore_lines) - n_lore
            if kept_lore:
                lore_status = "trimmed" if dropped_count > 0 else "sent"
                lore_reason = (
                    f"vượt trần {budget_chars:,} ký tự, bớt {dropped_count} mục sổ thiết lập"
                    if dropped_count > 0
                    else None
                )
                pkt_blocks.append(
                    _blk(
                        "lore_entries",
                        "## Sổ thiết lập\n" + "\n".join(kept_lore),
                        status=lore_status,
                        reason=lore_reason,
                        meta={"dropped_items": [{"group": "lore_entries", "line": ln} for ln in lore_lines[n_lore:]]},
                    )
                )
            else:
                pkt_blocks.append(
                    _blk(
                        "lore_entries",
                        "",
                        status="dropped",
                        reason=f"vượt trần {budget_chars:,} ký tự, bỏ toàn bộ {dropped_count} mục sổ thiết lập",
                        meta={"dropped_items": [{"group": "lore_entries", "line": ln} for ln in lore_lines]},
                    )
                )
        extra_log: dict[str, Any] = {}
        if lore_items:
            pkt_blocks.append(
                _blk(
                    "scene_lore_entries",
                    **_render_scene_lore(lore_items, n_scene_lore, budget_chars),
                )
            )
            extra_log["scene_lore_entries"] = _scene_lore_log(lore_items, n_scene_lore)
        pkt_blocks.append(_blk("style_core", block_style_core))
        if block_prev_chapter:
            pkt_blocks.append(_blk("previous_chapter", block_prev_chapter))
        pkt_blocks.append(_blk("writing_brief", block_brief))
        pkt_blocks.append(_blk("chapter_outline", block_outline))
        if isinstance(partial_draft, str) and partial_draft:
            pkt_blocks.append(_blk("partial_draft", partial_draft))
        pkt_blocks.append(_blk("task_prompt", block_task))
        return assemble_role_packet("draft", pkt_blocks, extra_log=extra_log)

    trim_order = list(draft_policy["trim_order"])
    n_lore = len(lore_lines)
    n_scene_lore = len(lore_items)
    packet = _assemble(n_lore, n_scene_lore)
    for trim_group in trim_order:
        if len(packet.text) <= budget_chars:
            break
        if trim_group == "scene_lore_entries":
            while n_scene_lore > 0 and len(packet.text) > budget_chars:
                n_scene_lore -= 1
                packet = _assemble(n_lore, n_scene_lore)
        if trim_group == "lore_entries":
            while n_lore > 0 and len(packet.text) > budget_chars:
                n_lore -= 1
                packet = _assemble(n_lore, n_scene_lore)

    return packet, brief_dict


def build_draft_packet(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
    preset: dict[str, Any],
) -> RolePacket:
    """Ráp gói đầu vào có nhãn và nhật ký cho vai draft."""
    packet, _ = _build_draft_packet_with_brief(connection, chapter_id, outline, preset)
    return packet


def build_draft_prompt(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
    preset: dict[str, Any],
) -> str:
    """Ráp toàn bộ đầu vào cho vai draft theo đúng khối và ngân sách ký tự (không ghi DB)."""
    return build_draft_packet(connection, chapter_id, outline, preset).text


def _run_drafting_step(
    connection: sqlite3.Connection,
    run: dict[str, Any],
    outline: Any,
    config: dict[str, Any] | None,
    transport: httpx.BaseTransport | None,
) -> None:
    del outline
    chapter_id = int(run["chapter_id"])
    book_id = int(run["book_id"])
    writing_run_id = int(run["id"])

    plan = get_chapter_plan(connection, chapter_id)
    if plan is None:
        from app.api import _tag_error

        raise _tag_error(ValueError("Chương chưa có dàn ý đã duyệt."), "w_pack_need_outline")
    approved_outline = plan["outline_json"]

    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    chapter_number = int(chapter["number"])

    preset = get_effective_preset(connection, book_id)
    _, v_draft = load_prompt_file("draft.md")
    _, v_style_core = load_prompt_file("style_core.md")
    _, v_clauses = load_prompt_file("setting_clauses.toml")
    prompt_versions = {
        "draft.md": v_draft,
        "style_core.md": v_style_core,
        "setting_clauses.toml": v_clauses,
    }

    packet, brief_dict = _build_draft_packet_with_brief(
        connection,
        chapter_id,
        approved_outline,
        preset,
    )
    budget_chars = _resolve_draft_budget(preset)
    over_budget = len(packet.text) > budget_chars

    def _on_chunk(chunk_text: str) -> None:
        _stream_append(writing_run_id, chunk_text)

    _stream_reset(writing_run_id)
    try:
        from app.pipeline.writing_run import (
            _assert_run_step_active,
            _save_chapter_content_in_tx,
        )

        res1 = call_role(
            connection,
            "draft",
            packet.messages,
            preset,
            writing_run_id=writing_run_id,
            stream=True,
            on_chunk=_on_chunk,
            prompt_version=prompt_versions,
            config=config,
            transport=transport,
            packet_log=packet.packet_log,
        )

        from app.storage.library import ENCODING_CORRUPTION_MESSAGE, EncodingCorruptionError

        used_retry = False
        still_length_truncated = False
        continue_finish_reason: str | None = None
        if not res1.text.strip():
            _assert_run_step_active(connection, writing_run_id, "drafting")
            _stream_reset(writing_run_id)
            used_retry = True
            res2 = call_role(
                connection,
                "draft",
                packet.messages,
                preset,
                writing_run_id=writing_run_id,
                stream=True,
                on_chunk=_on_chunk,
                prompt_version=prompt_versions,
                config=config,
                transport=transport,
                packet_log=packet.packet_log,
            )
            chapter_text = res2.text
            still_length_truncated = res2.finish_reason == "length"
            if not chapter_text.strip():
                from app.api import _tag_error

                raise _tag_error(
                    ValueError(
                        "AI trả về nội dung chương rỗng sau hai lần gọi. "
                        "Bấm Chạy tiếp để viết lại."
                    ),
                    "ai_err_empty_response",
                    error_kind="empty_response",
                )
        elif "\ufffd" in res1.text:
            _assert_run_step_active(connection, writing_run_id, "drafting")
            _stream_reset(writing_run_id)
            used_retry = True
            res2 = call_role(
                connection,
                "draft",
                packet.messages,
                preset,
                writing_run_id=writing_run_id,
                stream=True,
                on_chunk=_on_chunk,
                prompt_version=prompt_versions,
                config=config,
                transport=transport,
                packet_log=packet.packet_log,
            )
            chapter_text = res2.text
            still_length_truncated = res2.finish_reason == "length"
            if not chapter_text.strip():
                from app.api import _tag_error

                raise _tag_error(
                    ValueError(
                        "AI trả về nội dung chương rỗng sau hai lần gọi. "
                        "Bấm Chạy tiếp để viết lại."
                    ),
                    "ai_err_empty_response",
                    error_kind="empty_response",
                )
        elif res1.finish_reason == "length" or (
            res1.finish_reason != "stop" and has_incomplete_story_ending(res1.text)
        ):
            _assert_run_step_active(connection, writing_run_id, "drafting")
            used_retry = True
            continue_finish_reason = (
                res1.finish_reason if res1.finish_reason is not None else ""
            )
            cont_packet, _ = _build_draft_packet_with_brief(
                connection,
                chapter_id,
                approved_outline,
                preset,
                partial_draft=res1.text,
                continue_prompt=_DRAFT_CONTINUE_PROMPT,
            )

            res2 = call_role(
                connection,
                "draft",
                cont_packet.messages,
                preset,
                writing_run_id=writing_run_id,
                stream=True,
                on_chunk=_on_chunk,
                prompt_version=prompt_versions,
                config=config,
                transport=transport,
                packet_log=cont_packet.packet_log,
            )
            chapter_text = res1.text + res2.text
            still_length_truncated = (
                res1.finish_reason == "length" and res2.finish_reason == "length"
            )
        else:
            chapter_text = res1.text
            still_length_truncated = False

        _stream_set_stage(writing_run_id, "checking")
        if "\ufffd" in chapter_text:
            enc_step_row = connection.execute(
                "SELECT id FROM writing_step "
                "WHERE writing_run_id = ? AND role = 'draft' "
                "ORDER BY id DESC LIMIT 1",
                (writing_run_id,),
            ).fetchone()
            if enc_step_row is not None:
                _update_gate_results(
                    connection,
                    int(enc_step_row["id"]),
                    [
                        {
                            "gate": "draft",
                            "result": "fell_back" if used_retry else "failed",
                            "errors": [
                                {"code": "encoding", "message": ENCODING_CORRUPTION_MESSAGE}
                            ],
                        }
                    ],
                )
            from app.api import _tag_error

            raise _tag_error(EncodingCorruptionError(ENCODING_CORRUPTION_MESSAGE), "run_ai_encoding")

        try:
            saved_version_id = _save_chapter_content_in_tx(
                connection,
                chapter_id,
                chapter_text,
                source="ai_draft",
            )
            connection.execute(
                "UPDATE writing_run SET draft_chapter_version_id = ? WHERE id = ?",
                (saved_version_id, writing_run_id),
            )
            used_event_ids: list[int] = []
            used_state_ids: list[int] = []
            for raw_uid in brief_dict.get("used_ids", []):
                if not isinstance(raw_uid, str):
                    continue
                if raw_uid.startswith("E-") and raw_uid[2:].isdigit():
                    used_event_ids.append(int(raw_uid[2:]))
                elif raw_uid.startswith("S-") and raw_uid[2:].isdigit():
                    used_state_ids.append(int(raw_uid[2:]))
            if used_event_ids:
                placeholders = ",".join("?" for _ in used_event_ids)
                connection.execute(
                    f"UPDATE story_event SET last_used_chapter_number = ? "
                    f"WHERE id IN ({placeholders})",
                    [chapter_number, *used_event_ids],
                )
            if used_state_ids:
                placeholders = ",".join("?" for _ in used_state_ids)
                connection.execute(
                    f"UPDATE state_row SET last_used_chapter_number = ? "
                    f"WHERE id IN ({placeholders})",
                    [chapter_number, *used_state_ids],
                )
            _assert_run_step_active(connection, writing_run_id, "drafting")
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise

        still_incomplete_ending = (
            not still_length_truncated and has_incomplete_story_ending(chapter_text)
        )
        length_flag = (
            "truncated"
            if (still_length_truncated or still_incomplete_ending)
            else check_chapter_length(count_words(chapter_text))
        )
        try:
            last_step_row = connection.execute(
                "SELECT id FROM writing_step "
                "WHERE writing_run_id = ? AND role = 'draft' "
                "ORDER BY id DESC LIMIT 1",
                (writing_run_id,),
            ).fetchone()
        except Exception as exc:
            logger.warning("Không đọc được writing_step của draft: %s", exc)
            last_step_row = None
        if last_step_row is not None:
            gate_entry: dict[str, Any] = {
                "gate": "draft",
                "result": "passed",
                "errors": [],
                "length_flag": length_flag,
            }
            if over_budget:
                gate_entry["over_budget"] = True
            if continue_finish_reason is not None:
                gate_entry["continue_finish_reason"] = continue_finish_reason
            _update_gate_results(
                connection,
                int(last_step_row["id"]),
                [gate_entry],
            )

        if still_length_truncated:
            from app.api import _tag_error

            raise _tag_error(
                ValueError(
                    "Chương vẫn bị cắt sau lần viết tiếp. "
                    "Bản đã viết được lưu thành phiên bản AI; bấm Chạy tiếp để viết lại."
                ),
                "run_draft_cut",
            )
        if still_incomplete_ending:
            from app.api import _tag_error

            raise _tag_error(ValueError(_DRAFT_INCOMPLETE_ENDING_MESSAGE), "run_draft_mid_sentence")
    finally:
        _stream_finish(writing_run_id)
