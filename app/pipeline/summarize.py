"""Vai ghi biên niên (summarize): ráp đầu vào, kiểm S1–S4, áp vào sổ và chạy bước biên niên."""

from collections.abc import Callable
from datetime import datetime, timezone
import hashlib
import json
import re
import sqlite3
from typing import Any
import unicodedata

import httpx

from app.context_pack import (
    ContextBlock,
    DEFAULT_CONTEXT_BUDGET_CHARS,
    ROLE_PACKET_SPECS,
    RolePacket,
    assemble_role_packet,
)
from app.context_pack.builder import _register_role_builder_groups
from app.pipeline.outline import get_chapter_plan
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.pipeline.json_normalize import filter_allowed_keys, normalize_enum_value, resolve_entity_id
from app.pipeline.writing_step import _update_gate_results, call_role_json

SUMMARIZE_REQUIRED_TOP_KEYS: tuple[str, ...] = (
    "scenes",
    "events",
    "chapter_summary",
    "one_line",
    "new_names",
    "ends_at",
)

SUMMARIZE_JSON_SCHEMA: dict[str, Any] = {
    "scenes": [
        {
            "scene_index": None,
            "location": None,
            "time_of_day": None,
            "time_expr": {
                "text": None,
                "anchor": None,
                "offset_days": None,
                "certainty": None,
            },
            "present": [{"character": None, "mode": None}],
            "summary": None,
        }
    ],
    "events": [
        {
            "scene_index": None,
            "content": None,
            "participants": None,
            "hidden_witnesses": None,
            "kind": None,
            "quote": None,
        }
    ],
    "chapter_summary": None,
    "one_line": None,
    "new_names": [{"name": None, "kind": None, "note": None}],
    "ends_at": {"location": None, "hanging": None},
    "speakers": [{"dialogue_index": None, "character": None}],
    "character_traces": [{"character": None, "text": None}],
    "hard_facts": [{"scene_index": None, "kind": None, "text": None, "quote": None}],
}

_VALID_HARD_FACT_KINDS: frozenset[str] = frozenset(
    {"number", "money", "deadline", "term", "visibility"}
)
from app.preset import get_effective_preset
from app.style_check import split_text_parts
from app.storage import (
    SaveCheckpointMismatchError,
    get_book,
    get_chapter,
    get_chapter_version,
    get_save_checkpoint,
    list_chapters,
    replace_findings,
    upsert_save_checkpoint,
)
from app.storage.library import _get_last_valid_scene
from app.world import (
    VALID_DAY_CERTAINTIES,
    VALID_HARD_FACT_KINDS,
    VALID_PRESENCE_MODES,
    VALID_STORY_EVENT_KINDS,
    VALID_TIMES_OF_DAY,
    format_story_day,
    get_setting_profile,
    is_parallel_scene,
    list_characters,
    list_lore_entries,
    load_character_card_schema,
    next_chapter_start_day,
)
from app.world.character_scene_trace import replace_character_scene_traces_in_tx
from app.world.ledger_change import _insert_ledger_change_in_tx

_CHAR_ID_RE = re.compile(r"^C-([1-9][0-9]*)$")
_EVENT_ID_RE = re.compile(r"^E-([1-9][0-9]*)$")
_DIALOGUE_MARK_RE = re.compile(r"⟦\d+⟧")
_VALID_ANCHORS: frozenset[str] = frozenset({"previous_scene", "previous_chapter"})
_VALID_NEW_NAME_KINDS: frozenset[str] = frozenset({"person", "place"})
_REGULAR_STORY_EVENT_KINDS: frozenset[str] = VALID_STORY_EVENT_KINDS - {"hard_fact"}

_VIET_TIME_OF_DAY_MAP: dict[str, str] = {
    "buổi sáng": "morning",
    "sáng": "morning",
    "buổi trưa": "noon",
    "trưa": "noon",
    "buổi chiều": "afternoon",
    "chiều": "afternoon",
    "buổi tối": "evening",
    "tối": "evening",
    "ban đêm": "night",
    "buổi đêm": "night",
    "đêm": "night",
}


_QUOTE_MARKS_TRANS = str.maketrans("", "", '"“”„‟«»‘’‹›「」『』')
_EDGE_PUNCT_CHARS = " \t\r\n.,;:!?…-–—()[]"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _normalize_space_nfc(text: str) -> str:
    return re.sub(r"\s+", " ", _to_nfc(text)).strip()


def normalize_quote(text: str) -> str:
    """Chuẩn hóa câu trích và văn bản chương để so khớp làm chứng (S2, U2)."""
    if not isinstance(text, str):
        return ""
    normalized = _to_nfc(text)
    normalized = re.sub(r"(?m)^[ \t]*[-–—][ \t]*", "", normalized)
    normalized = normalized.translate(_QUOTE_MARKS_TRANS)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized.strip(_EDGE_PUNCT_CHARS)


def _number_dialogues(text: str) -> str:
    """Chèn ⟦n⟧ ngay trước dấu ngoặc mở của từng lời thoại để gửi AI."""
    if not isinstance(text, str) or not text:
        return text if isinstance(text, str) else ""
    parts = split_text_parts(text)
    dialogue_parts = [p for p in parts if p.get("text_part") == "dialogue"]
    if not dialogue_parts:
        return text
    out = text
    for part in reversed(dialogue_parts):
        start = int(part["start_offset"])
        d_idx = int(part["dialogue_index"])
        out = out[:start] + f"⟦{d_idx}⟧" + out[start:]
    return out


def _strip_dialogue_marks(text: str) -> str:
    """Bỏ mọi dấu đánh số câu thoại dạng ⟦n⟧ khỏi chuỗi."""
    if not isinstance(text, str):
        return ""
    return _DIALOGUE_MARK_RE.sub("", text)


def _is_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _is_int_min(value: Any, minimum: int) -> bool:
    return _is_int(value) and value >= minimum


def _normalize_time_of_day(raw_value: Any) -> str | None:
    if not isinstance(raw_value, str):
        return None
    cleaned = _normalize_space_nfc(raw_value).casefold()
    if cleaned in VALID_TIMES_OF_DAY:
        return cleaned
    return _VIET_TIME_OF_DAY_MAP.get(cleaned)


def _get_previous_active_chapter(
    connection: sqlite3.Connection,
    book_id: int,
    current_number: int,
) -> dict[str, Any] | None:
    """Tìm chương gần nhất phía trước có nội dung (bỏ qua chương rỗng)."""
    active_chapters = list_chapters(connection, book_id)
    prev_candidates = [
        ch for ch in active_chapters if int(ch["number"]) < int(current_number)
    ]
    if not prev_candidates:
        return None
    prev_candidates.sort(key=lambda ch: (-int(ch["number"]), -int(ch["id"])))
    for ch in prev_candidates:
        cur_ver_id = ch.get("current_chapter_version_id")
        if cur_ver_id is None:
            continue
        ver = get_chapter_version(connection, int(cur_ver_id))
        if (
            ver is not None
            and isinstance(ver.get("content"), str)
            and ver["content"].strip()
        ):
            return ch
    return None


def _get_prev_chapter_day_and_approx(
    connection: sqlite3.Connection,
    prev_chapter: dict[str, Any],
) -> tuple[int | None, bool]:
    prev_day = (
        prev_chapter["story_day_end"]
        if prev_chapter["story_day_end"] is not None
        else prev_chapter["story_day_start"]
    )
    if prev_day is None:
        return None, False

    prev_ver_id = prev_chapter.get("summarized_chapter_version_id")
    if prev_ver_id is None:
        return int(prev_day), False

    rows = connection.execute(
        "SELECT story_day, day_certainty FROM scene "
        "WHERE chapter_id = ? AND chapter_version_id = ? "
        "AND is_flashback = 0 AND story_day IS NOT NULL "
        "ORDER BY scene_index DESC, id DESC",
        (int(prev_chapter["id"]), int(prev_ver_id)),
    ).fetchall()
    if rows:
        for row in rows:
            if int(row["story_day"]) == int(prev_day):
                return int(prev_day), str(row["day_certainty"]) == "approximate"
        return int(prev_day), str(rows[0]["day_certainty"]) == "approximate"
    return int(prev_day), False


def _resolve_scene_day_from_time_expr(
    connection: sqlite3.Connection,
    book_id: int,
    time_expr: dict[str, Any],
    *,
    is_first_scene: bool,
    has_prev_chapter: bool,
    prev_day: int | None,
    prev_day_approx: bool,
    prev_scene_day: int | None,
    prev_scene_approx: bool,
) -> tuple[int | None, str]:
    """Tính (story_day, day_certainty) của một cảnh từ time_expr và chuỗi cảnh/chương trước."""
    anchor = time_expr["anchor"]
    offset_days = int(time_expr["offset_days"])
    ai_certainty = time_expr["certainty"]

    base_day: int | None = None
    base_approx = False
    if anchor == "previous_scene":
        if is_first_scene:
            if not has_prev_chapter:
                if ai_certainty != "unknown":
                    base_day = 1
                    base_approx = False
            else:
                base_day = prev_day
                base_approx = prev_day_approx
        else:
            base_day = prev_scene_day
            base_approx = prev_scene_approx
    elif anchor == "previous_chapter":
        base_day = prev_day
        base_approx = prev_day_approx
    else:
        ev_match = _EVENT_ID_RE.match(anchor)
        if ev_match is not None:
            ref_ev_id = int(ev_match.group(1))
            ref_row = connection.execute(
                "SELECT se.story_day, se.day_certainty "
                "FROM story_event se "
                "LEFT JOIN chapter c ON c.id = se.chapter_id "
                "WHERE se.id = ? AND se.book_id = ? AND se.deleted = 0 "
                "AND ("
                "se.chapter_version_id IS NULL "
                "OR (se.chapter_id IS NOT NULL "
                "AND se.chapter_version_id = c.summarized_chapter_version_id)"
                ")",
                (ref_ev_id, book_id),
            ).fetchone()
            if ref_row is not None and ref_row["story_day"] is not None:
                base_day = int(ref_row["story_day"])
                base_approx = str(ref_row["day_certainty"]) == "approximate"

    if ai_certainty == "unknown" or base_day is None:
        return None, "unknown"

    cand_day = base_day + offset_days
    return cand_day, ("approximate" if base_approx else ai_certainty)


def _normalize_summary_enums_and_ids_in_place(summary: Any) -> None:
    """Chuẩn hóa nhẹ liệt kê (B2) và mã thực thể (B4) trong biên niên JSON."""
    if not isinstance(summary, dict):
        return

    def _norm_char_ref(raw_ref: Any) -> Any:
        resolved, _ = resolve_entity_id(raw_ref, "C", allow_bare_int=True)
        return resolved if resolved is not None else raw_ref

    scenes = summary.get("scenes")
    if isinstance(scenes, list):
        for sc in scenes:
            if not isinstance(sc, dict):
                continue
            te = sc.get("time_expr")
            if isinstance(te, dict):
                if isinstance(te.get("anchor"), str):
                    norm_anc = normalize_enum_value(
                        te["anchor"], _VALID_ANCHORS, field_key="anchor"
                    )
                    if norm_anc is not None:
                        te["anchor"] = norm_anc
                    else:
                        res_ev, _ = resolve_entity_id(
                            te["anchor"], "E", allow_bare_int=False
                        )
                        if res_ev is not None:
                            te["anchor"] = res_ev
                if isinstance(te.get("certainty"), str):
                    norm_cert = normalize_enum_value(
                        te["certainty"], VALID_DAY_CERTAINTIES, field_key="certainty"
                    )
                    if norm_cert is not None:
                        te["certainty"] = norm_cert
            present = sc.get("present")
            if isinstance(present, list):
                for p_item in present:
                    if not isinstance(p_item, dict):
                        continue
                    if "character" in p_item:
                        p_item["character"] = _norm_char_ref(p_item["character"])
                    if isinstance(p_item.get("mode"), str):
                        norm_mode = normalize_enum_value(
                            p_item["mode"], VALID_PRESENCE_MODES, field_key="mode"
                        )
                        if norm_mode is not None:
                            p_item["mode"] = norm_mode

    events = summary.get("events")
    if isinstance(events, list):
        for ev in events:
            if not isinstance(ev, dict):
                continue
            if isinstance(ev.get("kind"), str):
                norm_kind = normalize_enum_value(
                    ev["kind"], _REGULAR_STORY_EVENT_KINDS, field_key="kind"
                )
                if norm_kind is not None:
                    ev["kind"] = norm_kind
            if isinstance(ev.get("participants"), list):
                ev["participants"] = [_norm_char_ref(x) for x in ev["participants"]]
            if isinstance(ev.get("hidden_witnesses"), list):
                ev["hidden_witnesses"] = [
                    _norm_char_ref(x) for x in ev["hidden_witnesses"]
                ]

    new_names = summary.get("new_names")
    if isinstance(new_names, list):
        for nn in new_names:
            if isinstance(nn, dict) and isinstance(nn.get("kind"), str):
                norm_nn_kind = normalize_enum_value(
                    nn["kind"], _VALID_NEW_NAME_KINDS, field_key="new_name_kind"
                )
                if norm_nn_kind is not None:
                    nn["kind"] = norm_nn_kind

    speakers = summary.get("speakers")
    if isinstance(speakers, list):
        for sp in speakers:
            if isinstance(sp, dict) and "character" in sp:
                sp["character"] = _norm_char_ref(sp["character"])

    traces = summary.get("character_traces")
    if isinstance(traces, list):
        for tr in traces:
            if isinstance(tr, dict) and "character" in tr:
                tr["character"] = _norm_char_ref(tr["character"])

    hard_facts = summary.get("hard_facts")
    if isinstance(hard_facts, list):
        for hf in hard_facts:
            if isinstance(hf, dict) and isinstance(hf.get("kind"), str):
                norm_hf_kind = normalize_enum_value(
                    hf["kind"], _VALID_HARD_FACT_KINDS, field_key="hard_fact_kind"
                )
                if norm_hf_kind is not None:
                    hf["kind"] = norm_hf_kind


def _validate_summary_shape(summary: Any) -> list[dict[str, str]]:
    """Kiểm tra khuôn JSON §6 của summarize (mã S1); không ném ngoại lệ."""
    errors: list[dict[str, str]] = []

    def _add(msg: str) -> None:
        errors.append({"code": "S1", "message": msg})

    if not isinstance(summary, dict):
        _add("Biên niên phải là một đối tượng JSON.")
        return errors

    _normalize_summary_enums_and_ids_in_place(summary)

    for key in SUMMARIZE_REQUIRED_TOP_KEYS:
        if key not in summary:
            _add(f"Biên niên sai khuôn: thiếu trường '{key}'.")

    scenes = summary.get("scenes")
    valid_scene_indices: set[int] = set()
    if "scenes" in summary:
        if not isinstance(scenes, list):
            _add("Biên niên sai khuôn: 'scenes' phải là danh sách.")
        elif len(scenes) == 0:
            _add("Biên niên sai khuôn: 'scenes' không được rỗng.")
        else:
            for idx, sc in enumerate(scenes, start=1):
                prefix = f"scenes[{idx}]"
                if not isinstance(sc, dict):
                    _add(f"Biên niên sai khuôn: '{prefix}' phải là đối tượng.")
                    continue
                for key in ("scene_index", "location", "time_of_day", "time_expr", "present", "summary"):
                    if key not in sc:
                        _add(f"Biên niên sai khuôn: thiếu trường '{prefix}.{key}'.")
                if "scene_index" in sc:
                    s_idx = sc["scene_index"]
                    if not _is_int_min(s_idx, 1):
                        _add(f"Biên niên sai khuôn: '{prefix}.scene_index' phải là số nguyên từ 1.")
                    elif s_idx in valid_scene_indices:
                        _add(f"Biên niên sai khuôn: 'scene_index' {s_idx} bị trùng.")
                    else:
                        valid_scene_indices.add(s_idx)
                if "location" in sc and not isinstance(sc["location"], str):
                    _add(f"Biên niên sai khuôn: '{prefix}.location' phải là chuỗi.")
                if "time_of_day" in sc and not isinstance(sc["time_of_day"], str):
                    _add(f"Biên niên sai khuôn: '{prefix}.time_of_day' phải là chuỗi.")
                if "summary" in sc and not isinstance(sc["summary"], str):
                    _add(f"Biên niên sai khuôn: '{prefix}.summary' phải là chuỗi.")
                if "time_expr" in sc:
                    te = sc["time_expr"]
                    if not isinstance(te, dict):
                        _add(f"Biên niên sai khuôn: '{prefix}.time_expr' phải là đối tượng.")
                    else:
                        for te_key in ("text", "anchor", "offset_days", "certainty"):
                            if te_key not in te:
                                _add(f"Biên niên sai khuôn: thiếu trường '{prefix}.time_expr.{te_key}'.")
                        if "text" in te and not isinstance(te["text"], str):
                            _add(f"Biên niên sai khuôn: '{prefix}.time_expr.text' phải là chuỗi.")
                        if "anchor" in te:
                            anc = te["anchor"]
                            if not isinstance(anc, str) or (
                                anc not in _VALID_ANCHORS and _EVENT_ID_RE.match(anc) is None
                            ):
                                _add(
                                    f"Biên niên sai khuôn: '{prefix}.time_expr.anchor' phải là "
                                    "previous_scene, previous_chapter hoặc E-<số>."
                                )
                        if "offset_days" in te and not _is_int(te["offset_days"]):
                            _add(f"Biên niên sai khuôn: '{prefix}.time_expr.offset_days' phải là số nguyên.")
                        if "certainty" in te:
                            cert = te["certainty"]
                            if not isinstance(cert, str) or cert not in VALID_DAY_CERTAINTIES:
                                _add(
                                    f"Biên niên sai khuôn: '{prefix}.time_expr.certainty' phải là "
                                    "exact, approximate hoặc unknown."
                                )
                if "present" in sc:
                    present = sc["present"]
                    if not isinstance(present, list):
                        _add(f"Biên niên sai khuôn: '{prefix}.present' phải là danh sách.")
                    else:
                        for p_idx, p_item in enumerate(present, start=1):
                            p_path = f"{prefix}.present[{p_idx}]"
                            if not isinstance(p_item, dict):
                                _add(f"Biên niên sai khuôn: '{p_path}' phải là đối tượng.")
                                continue
                            for p_key in ("character", "mode"):
                                if p_key not in p_item:
                                    _add(f"Biên niên sai khuôn: thiếu trường '{p_path}.{p_key}'.")
                            if "character" in p_item and not isinstance(p_item["character"], str):
                                _add(f"Biên niên sai khuôn: '{p_path}.character' phải là chuỗi.")
                            if "mode" in p_item:
                                mode = p_item["mode"]
                                if not isinstance(mode, str) or mode not in VALID_PRESENCE_MODES:
                                    _add(
                                        f"Biên niên sai khuôn: '{p_path}.mode' phải là "
                                        "active, silent hoặc overheard."
                                    )

    if "events" in summary:
        events = summary["events"]
        if not isinstance(events, list):
            _add("Biên niên sai khuôn: 'events' phải là danh sách.")
        else:
            for idx, ev in enumerate(events, start=1):
                prefix = f"events[{idx}]"
                if not isinstance(ev, dict):
                    _add(f"Biên niên sai khuôn: '{prefix}' phải là đối tượng.")
                    continue
                for key in ("scene_index", "content", "participants", "kind", "quote"):
                    if key not in ev:
                        _add(f"Biên niên sai khuôn: thiếu trường '{prefix}.{key}'.")
                if "scene_index" in ev:
                    ev_sc_idx = ev["scene_index"]
                    if not _is_int_min(ev_sc_idx, 1):
                        _add(f"Biên niên sai khuôn: '{prefix}.scene_index' phải là số nguyên từ 1.")
                    elif valid_scene_indices and ev_sc_idx not in valid_scene_indices:
                        _add(
                            f"Biên niên sai khuôn: '{prefix}.scene_index' ({ev_sc_idx}) "
                            "không khớp cảnh nào trong scenes."
                        )
                if "content" in ev:
                    if not isinstance(ev["content"], str) or not ev["content"].strip():
                        _add(f"Biên niên sai khuôn: '{prefix}.content' phải là chuỗi khác rỗng.")
                if "participants" in ev:
                    parts = ev["participants"]
                    if not isinstance(parts, list) or any(not isinstance(item, str) for item in parts):
                        _add(f"Biên niên sai khuôn: '{prefix}.participants' phải là danh sách chuỗi.")
                if "hidden_witnesses" in ev:
                    hws = ev["hidden_witnesses"]
                    if not isinstance(hws, list) or any(not isinstance(item, str) for item in hws):
                        _add(
                            f"Biên niên sai khuôn: '{prefix}.hidden_witnesses' phải là danh sách chuỗi."
                        )
                if "kind" in ev:
                    kind = ev["kind"]
                    if not isinstance(kind, str) or kind not in _REGULAR_STORY_EVENT_KINDS:
                        _add(
                            f"Biên niên sai khuôn: '{prefix}.kind' phải thuộc "
                            "action, talk, decision, reveal, change, detail."
                        )
                if "quote" in ev:
                    if not isinstance(ev["quote"], str) or not ev["quote"].strip():
                        _add(f"Biên niên sai khuôn: '{prefix}.quote' phải là chuỗi khác rỗng.")

    if "chapter_summary" in summary and not isinstance(summary["chapter_summary"], str):
        _add("Biên niên sai khuôn: 'chapter_summary' phải là chuỗi.")
    if "one_line" in summary and not isinstance(summary["one_line"], str):
        _add("Biên niên sai khuôn: 'one_line' phải là chuỗi.")

    if "new_names" in summary:
        new_names = summary["new_names"]
        if not isinstance(new_names, list):
            _add("Biên niên sai khuôn: 'new_names' phải là danh sách.")
        else:
            for idx, nn in enumerate(new_names, start=1):
                prefix = f"new_names[{idx}]"
                if not isinstance(nn, dict):
                    _add(f"Biên niên sai khuôn: '{prefix}' phải là đối tượng.")
                    continue
                for key in ("name", "kind", "note"):
                    if key not in nn:
                        _add(f"Biên niên sai khuôn: thiếu trường '{prefix}.{key}'.")
                if "name" in nn:
                    if not isinstance(nn["name"], str) or not nn["name"].strip():
                        _add(f"Biên niên sai khuôn: '{prefix}.name' phải là chuỗi khác rỗng.")
                if "kind" in nn:
                    nn_kind = nn["kind"]
                    if not isinstance(nn_kind, str) or nn_kind not in _VALID_NEW_NAME_KINDS:
                        _add(f"Biên niên sai khuôn: '{prefix}.kind' phải là person hoặc place.")
                if "note" in nn and not isinstance(nn["note"], str):
                    _add(f"Biên niên sai khuôn: '{prefix}.note' phải là chuỗi.")

    if "ends_at" in summary:
        ends_at = summary["ends_at"]
        if not isinstance(ends_at, dict):
            _add("Biên niên sai khuôn: 'ends_at' phải là đối tượng.")
        else:
            for key in ("location", "hanging"):
                if key not in ends_at:
                    _add(f"Biên niên sai khuôn: thiếu trường 'ends_at.{key}'.")
                elif not isinstance(ends_at[key], str):
                    _add(f"Biên niên sai khuôn: 'ends_at.{key}' phải là chuỗi.")

    if "character_traces" in summary:
        traces = summary["character_traces"]
        if not isinstance(traces, list):
            _add("Biên niên sai khuôn: 'character_traces' phải là danh sách.")
        else:
            for idx, tr in enumerate(traces, start=1):
                prefix = f"character_traces[{idx}]"
                if not isinstance(tr, dict):
                    _add(f"Biên niên sai khuôn: '{prefix}' phải là đối tượng.")
                    continue
                for key in ("character", "text"):
                    if key not in tr:
                        _add(f"Biên niên sai khuôn: thiếu trường '{prefix}.{key}'.")
                if "character" in tr and not isinstance(tr["character"], str):
                    _add(f"Biên niên sai khuôn: '{prefix}.character' phải là chuỗi.")
                if "text" in tr and not isinstance(tr["text"], str):
                    _add(f"Biên niên sai khuôn: '{prefix}.text' phải là chuỗi.")

    if "hard_facts" in summary and not isinstance(summary["hard_facts"], list):
        _add("Biên niên sai khuôn: 'hard_facts' phải là danh sách.")

    return errors


_SUMMARIZE_BUILDER_GROUPS: frozenset[str] = frozenset(
    {
        "role_prompt",
        "existing_characters",
        "previous_chapter_ending",
        "chapter_text",
    }
)
_register_role_builder_groups("summarize", _SUMMARIZE_BUILDER_GROUPS)


def build_summarize_packet(
    connection: sqlite3.Connection,
    chapter_id: int,
    preset: dict[str, Any],
) -> RolePacket:
    """Ráp gói đầu vào có nhãn và nhật ký cho vai summarize."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    current_ver_id = chapter.get("current_chapter_version_id")
    if current_ver_id is None:
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Chương chưa có nội dung để ghi biên niên."),
            "ch_chron_empty",
            {"n": int(chapter["number"])},
        )
    version = get_chapter_version(connection, int(current_ver_id))
    if version is None or not isinstance(version.get("content"), str) or not version["content"].strip():
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Chương chưa có nội dung để ghi biên niên."),
            "ch_chron_empty",
            {"n": int(chapter["number"])},
        )

    book_id = int(chapter["book_id"])
    prompt_text, _ = load_prompt_file("summarize.md")
    role_prompt_text = build_role_prompt("summarize", [prompt_text], preset)

    profile = get_setting_profile(connection, book_id) or {}
    pov_id = profile.get("pov_character_id")
    characters = list_characters(connection, book_id)
    characters.sort(key=lambda ch: (0 if ch["id"] == pov_id else 1, int(ch["id"])))

    char_lines: list[str] = []
    for ch in characters:
        aliases = [
            _to_nfc(a).strip()
            for a in (ch.get("aliases") or [])
            if isinstance(a, str) and a.strip()
        ]
        alias_suffix = f" (tên gọi khác: {', '.join(aliases)})" if aliases else ""
        char_lines.append(f"- C-{int(ch['id'])} {_to_nfc(ch['name'])}{alias_suffix}")

    prev_chapter = _get_previous_active_chapter(
        connection, book_id, int(chapter["number"])
    )
    if prev_chapter is None:
        prev_lines = ["- Đây là chương đầu tiên."]
    else:
        prev_day, _ = _get_prev_chapter_day_and_approx(connection, prev_chapter)
        if prev_day is not None:
            if profile.get("calendar_kind") == "solar":
                day_line = f"- Ngày truyện: {format_story_day(prev_day, profile)}"
            else:
                day_line = f"- Ngày truyện: ngày {prev_day}"
        else:
            day_line = "- Ngày truyện: chưa rõ"
        prev_lines = [day_line]
        last_scene = _get_last_valid_scene(connection, prev_chapter)
        if last_scene is not None:
            loc = _to_nfc(last_scene.get("location") or "").strip()
            hang = _to_nfc(last_scene.get("hanging") or "").strip()
            if loc:
                prev_lines.append(f"- Nơi: {loc}")
            if hang:
                prev_lines.append(f"- Việc đang dở: {hang}")

    prev_block = "## Chương trước kết thúc\n" + "\n".join(prev_lines)
    numbered_content = _number_dialogues(version["content"])
    chapter_block = f"## Chương {int(chapter['number'])}: {chapter['title']}\n{numbered_content}"

    spec_meta = {item["group"]: item for item in ROLE_PACKET_SPECS["summarize"]["groups"]}

    def _blk(group: str, content: str) -> ContextBlock:
        if group not in _SUMMARIZE_BUILDER_GROUPS:
            from app.api import _tag_error

            raise _tag_error(
                ValueError(f"Nhóm '{group}' chưa được khai trong _SUMMARIZE_BUILDER_GROUPS."),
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

    pkt_blocks: list[ContextBlock] = [_blk("role_prompt", role_prompt_text)]
    if char_lines:
        pkt_blocks.append(
            _blk("existing_characters", "## Nhân vật đã có\n" + "\n".join(char_lines))
        )
    pkt_blocks.extend(
        [
            _blk("previous_chapter_ending", prev_block),
            _blk("chapter_text", chapter_block),
        ]
    )
    return assemble_role_packet("summarize", pkt_blocks)


def build_summarize_prompt(
    connection: sqlite3.Connection,
    chapter_id: int,
    preset: dict[str, Any],
) -> str:
    """Ráp toàn bộ đầu vào cho vai summarize theo đúng thứ tự §6."""
    return build_summarize_packet(connection, chapter_id, preset).text


def _make_person_ref_checker(
    known_ids: Any,
    summary: dict[str, Any],
) -> Callable[[str], bool]:
    """Tạo hàm kiểm tra mã/tên nhân vật hợp lệ theo danh sách đã có và new_names kiểu person."""
    known_id_set: set[str] = set()
    known_text_counts: dict[str, int] = {}
    if known_ids is not None:
        try:
            for item in known_ids:
                norm_item = _to_nfc(str(item)).strip()
                if not norm_item:
                    continue
                if _CHAR_ID_RE.match(norm_item):
                    known_id_set.add(norm_item)
                else:
                    cf_item = norm_item.casefold()
                    known_text_counts[cf_item] = known_text_counts.get(cf_item, 0) + 1
        except TypeError:
            known_id_set = set()
            known_text_counts = {}

    unique_known_text_cfs = {
        cf for cf, count in known_text_counts.items() if count == 1
    }

    raw_new_names = summary.get("new_names")
    new_person_names = {
        _to_nfc(nn["name"]).strip()
        for nn in (raw_new_names if isinstance(raw_new_names, list) else [])
        if isinstance(nn, dict)
        and nn.get("kind") == "person"
        and isinstance(nn.get("name"), str)
    }

    def _is_valid_person_ref(ref: str) -> bool:
        norm_ref = _to_nfc(ref).strip()
        if _CHAR_ID_RE.match(norm_ref):
            return norm_ref in known_id_set
        if norm_ref.casefold() in unique_known_text_cfs:
            return True
        return norm_ref in new_person_names

    return _is_valid_person_ref


def _valid_speakers(
    summary: dict[str, Any],
    chapter_text: Any,
    is_valid_person_ref: Callable[[str], bool],
) -> tuple[list[tuple[int, str]], list[dict[str, str]]]:
    """Kiểm tra và lọc danh sách speakers theo luật S5; dùng chung cho check_summary và apply_summary."""
    if "speakers" not in summary:
        return [], []

    raw_speakers = summary["speakers"]
    if not isinstance(raw_speakers, list):
        return [], [
            {
                "code": "S5",
                "message": "Biên niên: 'speakers' phải là danh sách (bỏ phần người nói).",
            }
        ]

    if isinstance(chapter_text, str) and chapter_text:
        dialogue_count = sum(
            1
            for part in split_text_parts(chapter_text)
            if part.get("text_part") == "dialogue"
        )
    else:
        dialogue_count = 0

    valid: list[tuple[int, str]] = []
    errors: list[dict[str, str]] = []
    seen_indices: set[int] = set()

    for k, item in enumerate(raw_speakers, start=1):
        if (
            not isinstance(item, dict)
            or "dialogue_index" not in item
            or "character" not in item
            or not _is_int(item["dialogue_index"])
            or not isinstance(item["character"], str)
        ):
            errors.append(
                {
                    "code": "S5",
                    "message": f"Người nói {k}: sai khuôn (bỏ mục này).",
                }
            )
            continue

        d_idx = int(item["dialogue_index"])
        char_ref = item["character"]

        if d_idx < 1 or d_idx > dialogue_count:
            errors.append(
                {
                    "code": "S5",
                    "message": (
                        f"Người nói {k}: không có câu thoại số {d_idx} trong chương (bỏ mục này)."
                    ),
                }
            )
            continue

        if not is_valid_person_ref(char_ref):
            errors.append(
                {
                    "code": "S5",
                    "message": (
                        f"Người nói {k}: '{char_ref}' không phải nhân vật đã có "
                        "hay tên mới kiểu person (bỏ mục này)."
                    ),
                }
            )
            continue

        if d_idx in seen_indices:
            errors.append(
                {
                    "code": "S5",
                    "message": (
                        f"Người nói {k}: câu thoại số {d_idx} bị ghi hai lần (giữ lần đầu)."
                    ),
                }
            )
            continue

        seen_indices.add(d_idx)
        valid.append((d_idx, char_ref))

    return valid, errors


def check_summary(
    summary: Any,
    chapter_text: Any,
    known_ids: Any,
) -> list[dict[str, str]]:
    """Kiểm biên niên theo khuôn và các luật S1, S2, S3, S4, S5; không bao giờ ném ngoại lệ."""
    if isinstance(summary, dict):
        summary = filter_allowed_keys(summary, SUMMARIZE_JSON_SCHEMA)
    s1_errors = _validate_summary_shape(summary)
    if s1_errors:
        return s1_errors

    _is_valid_person_ref = _make_person_ref_checker(known_ids, summary)

    norm_chapter = (
        normalize_quote(chapter_text) if isinstance(chapter_text, str) else ""
    )

    s2_errors: list[dict[str, str]] = []
    s3_errors: list[dict[str, str]] = []
    s4_errors: list[dict[str, str]] = []

    for sc in summary["scenes"]:
        sc_idx = int(sc["scene_index"])
        for p_item in sc["present"]:
            char_ref = p_item["character"]
            if not _is_valid_person_ref(char_ref):
                s3_errors.append(
                    {
                        "code": "S3",
                        "message": (
                            f"Cảnh {sc_idx}: '{char_ref}' trong present không phải nhân vật "
                            "đã có hay tên mới kiểu person."
                        ),
                    }
                )

    events_per_scene: dict[int, int] = {}
    for ev_idx, ev in enumerate(summary["events"], start=1):
        ev_sc_idx = int(ev["scene_index"])
        events_per_scene[ev_sc_idx] = events_per_scene.get(ev_sc_idx, 0) + 1

        norm_quote = normalize_quote(_strip_dialogue_marks(ev["quote"]))
        if not norm_quote or norm_quote not in norm_chapter:
            s2_errors.append(
                {
                    "code": "S2",
                    "message": (
                        f"Sự kiện {ev_idx}: không tìm thấy câu trích \"{ev['quote']}\" "
                        "trong chương (sẽ bỏ sự kiện này)."
                    ),
                }
            )

        for p_ref in ev["participants"]:
            if not _is_valid_person_ref(p_ref):
                s3_errors.append(
                    {
                        "code": "S3",
                        "message": (
                            f"Sự kiện {ev_idx}: '{p_ref}' trong participants không phải "
                            "nhân vật đã có hay tên mới kiểu person."
                        ),
                    }
                )

        for h_ref in ev.get("hidden_witnesses") or []:
            if not _is_valid_person_ref(h_ref):
                s3_errors.append(
                    {
                        "code": "S3",
                        "message": (
                            f"Sự kiện {ev_idx}: '{h_ref}' trong hidden_witnesses không phải "
                            "nhân vật đã có hay tên mới kiểu person."
                        ),
                    }
                )

        content_len = len(_to_nfc(ev["content"]).strip())
        if content_len > 160:
            s4_errors.append(
                {
                    "code": "S4",
                    "message": f"Sự kiện {ev_idx}: nội dung dài {content_len} ký tự, quá 160.",
                }
            )

    for sc in summary["scenes"]:
        sc_idx = int(sc["scene_index"])
        ev_cnt = events_per_scene.get(sc_idx, 0)
        if ev_cnt < 2 or ev_cnt > 5:
            s4_errors.append(
                {
                    "code": "S4",
                    "message": f"Cảnh {sc_idx}: có {ev_cnt} sự kiện (nên có 2–5 sự kiện).",
                }
            )
        sc_sum_len = len(_to_nfc(sc["summary"]).strip())
        if sc_sum_len > 200:
            s4_errors.append(
                {
                    "code": "S4",
                    "message": f"Cảnh {sc_idx}: tóm tắt cảnh dài {sc_sum_len} ký tự, quá 200.",
                }
            )

    chap_sum_len = len(_to_nfc(summary["chapter_summary"]).strip())
    if chap_sum_len < 400 or chap_sum_len > 600:
        s4_errors.append(
            {
                "code": "S4",
                "message": (
                    f"chapter_summary dài {chap_sum_len} ký tự (ngoài khoảng 400–600 ký tự)."
                ),
            }
        )

    one_line_len = len(_to_nfc(summary["one_line"]).strip())
    if one_line_len > 120:
        s4_errors.append(
            {
                "code": "S4",
                "message": f"one_line dài {one_line_len} ký tự, quá 120.",
            }
        )

    _, s5_errors = _valid_speakers(summary, chapter_text, _is_valid_person_ref)

    present_refs_cf: set[str] = set()
    for sc in summary["scenes"]:
        for p_item in sc["present"]:
            cf_val = _to_nfc(str(p_item["character"])).strip().casefold()
            if cf_val:
                present_refs_cf.add(cf_val)

    for tr_idx, tr in enumerate(summary.get("character_traces") or [], start=1):
        char_ref = tr["character"]
        norm_ref = _to_nfc(char_ref).strip()
        if not _is_valid_person_ref(char_ref):
            s3_errors.append(
                {
                    "code": "S3",
                    "message": (
                        f"Dấu vết {tr_idx}: '{char_ref}' trong character_traces "
                        "không phải nhân vật đã có hay tên mới kiểu person."
                    ),
                }
            )
        elif norm_ref.casefold() not in present_refs_cf:
            s3_errors.append(
                {
                    "code": "S3",
                    "message": (
                        f"Dấu vết {tr_idx}: '{char_ref}' không có mặt trong cảnh nào của chương (sẽ bỏ)."
                    ),
                }
            )

    valid_scene_indices = {
        int(sc["scene_index"])
        for sc in summary["scenes"]
        if isinstance(sc, dict) and _is_int_min(sc.get("scene_index"), 1)
    }
    norm_chapter_q = normalize_quote(chapter_text) if isinstance(chapter_text, str) else ""
    for hf_idx, hf in enumerate(summary.get("hard_facts") or [], start=1):
        prefix = f"hard_facts[{hf_idx}]"
        if not isinstance(hf, dict):
            s3_errors.append({"code": "S6", "message": f"{prefix}: mục phải là đối tượng JSON."})
            continue
        hf_sc = hf.get("scene_index")
        hf_kind = hf.get("kind")
        hf_text = hf.get("text")
        hf_quote = hf.get("quote")
        bad_shape = False
        if not _is_int_min(hf_sc, 1) or int(hf_sc) not in valid_scene_indices:
            s3_errors.append({"code": "S6", "message": f"{prefix}: 'scene_index' không hợp lệ."})
            bad_shape = True
        if not isinstance(hf_kind, str) or hf_kind not in VALID_HARD_FACT_KINDS:
            s3_errors.append({"code": "S6", "message": f"{prefix}: 'kind' ({hf_kind!r}) không hợp lệ."})
            bad_shape = True
        if not isinstance(hf_text, str) or not _to_nfc(hf_text).strip():
            s3_errors.append({"code": "S6", "message": f"{prefix}: 'text' phải là chuỗi khác rỗng."})
            bad_shape = True
        if not isinstance(hf_quote, str) or not _to_nfc(hf_quote).strip():
            s3_errors.append({"code": "S6", "message": f"{prefix}: 'quote' phải là chuỗi khác rỗng."})
            bad_shape = True
        if bad_shape:
            continue
        norm_hf_q = normalize_quote(_strip_dialogue_marks(hf_quote))
        if not norm_hf_q or norm_hf_q not in norm_chapter_q:
            s2_errors.append(
                {
                    "code": "S2",
                    "message": (
                        f"Chi tiết cứng {hf_idx}: không tìm thấy câu trích \"{hf_quote}\" "
                        "trong chương (sẽ bỏ chi tiết cứng này)."
                    ),
                }
            )

    return s2_errors + s3_errors + s4_errors + s5_errors


def apply_summary(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int,
    summary: dict[str, Any],
) -> dict[str, Any]:
    """Áp biên niên đã qua S1 vào sổ trong một giao dịch duy nhất: tên mới, thay theo phiên bản, cảnh, sự kiện, ngày truyện và chương."""
    return _apply_summary_core(
        connection,
        chapter_id,
        chapter_version_id,
        summary,
        before_commit=None,
    )


def _check_live_chapter_text_matches_or_fail(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int,
    expected_text_sha256: str,
    *,
    writing_step_id: int | None = None,
    summary_data: Any = None,
) -> None:
    live_ch = connection.execute(
        "SELECT current_chapter_version_id FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    live_ver = connection.execute(
        "SELECT content FROM chapter_version WHERE id = ?",
        (chapter_version_id,),
    ).fetchone()
    live_sha = (
        hashlib.sha256(_to_nfc(str(live_ver["content"])).encode("utf-8")).hexdigest()
        if live_ver is not None
        else ""
    )
    if (
        live_ch is None
        or live_ch["current_chapter_version_id"] is None
        or int(live_ch["current_chapter_version_id"]) != int(chapter_version_id)
        or live_sha != expected_text_sha256
    ):
        if connection.in_transaction:
            connection.rollback()
        existing_cp = get_save_checkpoint(connection, chapter_version_id, "summarize")
        cp_output = (
            existing_cp["output_json"]
            if existing_cp is not None
            else (summary_data if summary_data is not None else {})
        )
        cp_step_id = (
            writing_step_id
            if writing_step_id is not None
            else (existing_cp["writing_step_id"] if existing_cp is not None else None)
        )
        upsert_save_checkpoint(
            connection,
            chapter_version_id,
            "summarize",
            expected_text_sha256,
            "text_mismatch",
            cp_output,
            dropped_json=[],
            writing_step_id=cp_step_id,
            applied_at=None,
            commit=True,
        )
        from app.api import _tag_error

        chap_row = get_chapter(connection, chapter_id)
        chap_num = int(chap_row["number"]) if chap_row is not None else chapter_id
        raise _tag_error(
            SaveCheckpointMismatchError(
                "Chữ chương đã đổi trong lúc lưu biên niên; không ghi kết quả cũ. Hãy lưu lại chương."
            ),
            "ch_chron_stale",
            {"n": chap_num},
        )


def _apply_summary_core(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int,
    summary: dict[str, Any],
    *,
    before_commit: Callable[[], None] | None = None,
    expected_text_sha256: str | None = None,
    checkpoint_writing_step_id: int | None = None,
) -> dict[str, Any]:
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    version = get_chapter_version(connection, chapter_version_id)
    if version is None or int(version["chapter_id"]) != int(chapter_id):
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy phiên bản chương có id={chapter_version_id}."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )

    raw_summary = summary
    if isinstance(summary, dict):
        summary = filter_allowed_keys(summary, SUMMARIZE_JSON_SCHEMA)

    s1_errors = _validate_summary_shape(summary)
    if s1_errors:
        raise ValueError(s1_errors[0]["message"])

    if expected_text_sha256 is not None:
        _check_live_chapter_text_matches_or_fail(
            connection,
            chapter_id,
            chapter_version_id,
            expected_text_sha256,
            writing_step_id=checkpoint_writing_step_id,
            summary_data=raw_summary,
        )

    book_id = int(chapter["book_id"])
    chapter_number = int(chapter["number"])

    from app.world.name_match import match_character_name

    existing_chars = list_characters(connection, book_id)
    active_char_ids: set[int] = {int(ch["id"]) for ch in existing_chars}

    existing_lore_by_cf: dict[str, int] = {}
    for lore in list_lore_entries(connection, book_id):
        title_cf = _to_nfc(lore["title"]).strip().casefold()
        if title_cf not in existing_lore_by_cf:
            existing_lore_by_cf[title_cf] = int(lore["id"])

    prev_chapter = _get_previous_active_chapter(connection, book_id, chapter_number)
    has_prev_chapter = prev_chapter is not None
    if prev_chapter is not None:
        prev_day, prev_day_approx = _get_prev_chapter_day_and_approx(connection, prev_chapter)
    else:
        prev_day, prev_day_approx = None, False

    plan = get_chapter_plan(connection, chapter_id)
    sorted_scenes = sorted(summary["scenes"], key=lambda sc: int(sc["scene_index"]))
    use_plan_days = (
        plan is not None
        and bool(plan.get("approved_at"))
        and isinstance(plan.get("outline_json"), dict)
        and isinstance(plan["outline_json"].get("scenes"), list)
        and len(sorted_scenes) == len(plan["outline_json"]["scenes"])
    )

    norm_chapter_text = _normalize_space_nfc(version["content"])
    now_iso = _now_iso()

    known_char_refs = _build_known_char_refs(existing_chars)
    is_valid_person_ref = _make_person_ref_checker(known_char_refs, summary)
    valid_speaker_items, _ = _valid_speakers(
        summary,
        version["content"],
        is_valid_person_ref,
    )

    new_character_ids: list[int] = []
    new_lore_entry_ids: list[int] = []
    new_person_by_cf: dict[str, int | None] = {}

    active_on_page_cfs: set[str] = set()
    for _, sp_ref in valid_speaker_items:
        norm_sp = _to_nfc(sp_ref).strip()
        if norm_sp and _CHAR_ID_RE.match(norm_sp) is None:
            active_on_page_cfs.add(norm_sp.casefold())
    for ev in summary["events"]:
        for ev_ref in [*ev["participants"], *(ev.get("hidden_witnesses") or [])]:
            norm_ev_ref = _to_nfc(ev_ref).strip()
            if norm_ev_ref and _CHAR_ID_RE.match(norm_ev_ref) is None:
                active_on_page_cfs.add(norm_ev_ref.casefold())

    prev_proposals_by_cf: dict[str, dict[str, Any]] = {}
    prev_prop_rows = connection.execute(
        "SELECT p.character_id, p.payload_json, c.deleted "
        "FROM proposal p "
        "JOIN character c ON c.id = p.character_id "
        "WHERE p.chapter_version_id IN (SELECT id FROM chapter_version WHERE chapter_id = ?) "
        "AND p.kind = 'character_new' "
        "ORDER BY p.id ASC",
        (chapter_id,),
    ).fetchall()
    for p_row in prev_prop_rows:
        try:
            p_payload = json.loads(p_row[1] or "{}")
        except json.JSONDecodeError:
            p_payload = {}
        if not isinstance(p_payload, dict):
            continue
        raw_p_name = p_payload.get("name")
        if isinstance(raw_p_name, str) and raw_p_name.strip():
            p_cf = _to_nfc(raw_p_name).strip().casefold()
            if p_cf not in prev_proposals_by_cf:
                prev_proposals_by_cf[p_cf] = {
                    "character_id": int(p_row[0]),
                    "deleted": int(p_row[2]),
                    "merged_into_character_id": p_payload.get(
                        "merged_into_character_id"
                    ),
                }

    try:
        # 1. Tên mới (new_names)
        for nn in summary["new_names"]:
            norm_name = _to_nfc(nn["name"]).strip()
            cf_name = norm_name.casefold()
            norm_note = _to_nfc(nn["note"]).strip()
            if nn["kind"] == "person":
                if cf_name in new_person_by_cf:
                    continue
                if cf_name not in active_on_page_cfs:
                    new_person_by_cf[cf_name] = None
                    continue
                if cf_name in prev_proposals_by_cf:
                    prev_info = prev_proposals_by_cf[cf_name]
                    if prev_info["deleted"] == 0:
                        reused_cid = int(prev_info["character_id"])
                        new_person_by_cf[cf_name] = reused_cid
                        active_char_ids.add(reused_cid)
                    else:
                        merged_cid = prev_info["merged_into_character_id"]
                        if (
                            not isinstance(merged_cid, bool)
                            and isinstance(merged_cid, int)
                            and merged_cid in active_char_ids
                        ):
                            new_person_by_cf[cf_name] = merged_cid
                        else:
                            new_person_by_cf[cf_name] = None
                    continue

                snap_cap = int(load_character_card_schema()["snapshot"]["max_chars"])
                snapshot_text = norm_note[:snap_cap].strip()
                core_payload = {"snapshot": snapshot_text} if snapshot_text else {}
                cur = connection.execute(
                    "INSERT INTO character (book_id, name, notes, deleted, tier, core_json) "
                    "VALUES (?, ?, ?, 0, 'extra', ?)",
                    (
                        book_id,
                        norm_name,
                        norm_note,
                        json.dumps(core_payload, ensure_ascii=False),
                    ),
                )
                new_cid = int(cur.lastrowid)
                new_character_ids.append(new_cid)
                new_person_by_cf[cf_name] = new_cid
                active_char_ids.add(new_cid)

                suspected_match = match_character_name(norm_name, existing_chars)
                suspected_ids = sorted(
                    cid
                    for cid in suspected_match.matched_ids
                    if cid != new_cid
                )
                prop_payload = {
                    "name": norm_name,
                    "note": norm_note,
                    "suspected_duplicate_ids": suspected_ids,
                }
                connection.execute(
                    "INSERT INTO proposal ("
                    "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
                    ") VALUES (?, ?, 'character_new', ?, ?, 'pending', ?)",
                    (
                        book_id,
                        chapter_version_id,
                        new_cid,
                        json.dumps(prop_payload, ensure_ascii=False),
                        now_iso,
                    ),
                )
            elif nn["kind"] == "place":
                if cf_name not in existing_lore_by_cf:
                    cur = connection.execute(
                        "INSERT INTO lore_entry ("
                        "book_id, parent_id, title, content, always_include, author_only, "
                        "deleted, deleted_with_parent"
                        ") VALUES (?, NULL, ?, ?, 0, 0, 0, 0)",
                        (book_id, norm_name, norm_note),
                    )
                    new_lid = int(cur.lastrowid)
                    new_lore_entry_ids.append(new_lid)
                    existing_lore_by_cf[cf_name] = new_lid
                    _insert_ledger_change_in_tx(
                        connection,
                        chapter_version_id,
                        "lore_entry",
                        new_lid,
                        "insert",
                        None,
                        {
                            "id": new_lid,
                            "book_id": book_id,
                            "parent_id": None,
                            "title": norm_name,
                            "content": norm_note,
                            "always_include": 0,
                            "author_only": 0,
                            "deleted": 0,
                            "deleted_with_parent": 0,
                        },
                        created_at=now_iso,
                        origin="summarize",
                    )

        def _resolve_char_id(ref: str) -> int | None:
            norm_ref = _to_nfc(ref).strip()
            match = _CHAR_ID_RE.match(norm_ref)
            if match is not None:
                cid = int(match.group(1))
                return cid if cid in active_char_ids else None
            cf_ref = norm_ref.casefold()
            if cf_ref in new_person_by_cf:
                return new_person_by_cf[cf_ref]
            match_res = match_character_name(norm_ref, existing_chars)
            if match_res.status == "matched":
                return match_res.character_id
            return None

        # 2. Ghi lại mức tác giả đặt / ghim theo câu trích trước khi xóa cảnh và sự kiện phiên bản
        preserved_by_quote: dict[str, tuple[int, int]] = {}
        prev_manual_rows = connection.execute(
            "SELECT importance, pinned, quote "
            "FROM story_event "
            "WHERE chapter_id = ? AND chapter_version_id = ? "
            "AND deleted = 0 "
            "AND (importance_source = 'manual' OR pinned = 1)",
            (chapter_id, chapter_version_id),
        ).fetchall()
        for prev_row in prev_manual_rows:
            norm_prev_q = normalize_quote(str(prev_row["quote"] or ""))
            if not norm_prev_q:
                continue
            prev_imp = int(prev_row["importance"])
            prev_pin = 1 if int(prev_row["pinned"]) == 1 else 0
            if norm_prev_q in preserved_by_quote:
                old_imp, old_pin = preserved_by_quote[norm_prev_q]
                preserved_by_quote[norm_prev_q] = (
                    max(old_imp, prev_imp),
                    max(old_pin, prev_pin),
                )
            else:
                preserved_by_quote[norm_prev_q] = (prev_imp, prev_pin)

        connection.execute(
            "DELETE FROM scene WHERE chapter_id = ? AND chapter_version_id = ?",
            (chapter_id, chapter_version_id),
        )
        connection.execute(
            "DELETE FROM author_edit WHERE target_table = 'story_event' AND target_id IN ("
            "SELECT id FROM story_event WHERE chapter_id = ? AND chapter_version_id = ?)",
            (chapter_id, chapter_version_id),
        )
        connection.execute(
            "DELETE FROM story_event WHERE chapter_id = ? AND chapter_version_id = ?",
            (chapter_id, chapter_version_id),
        )

        # 3 & 5. Tính ngày truyện và ghi cảnh (scene)
        max_scene_index = max(int(sc["scene_index"]) for sc in sorted_scenes)
        ends_hanging = _to_nfc(summary["ends_at"]["hanging"]).strip()

        scene_meta_by_index: dict[int, tuple[int | None, str, str | None]] = {}
        non_flashback_days: list[int] = []

        book_profile = get_setting_profile(connection, book_id)
        main_pov_cid = book_profile.get("pov_character_id")

        if use_plan_days:
            assert plan is not None
            outline_json = plan["outline_json"]
            time_plan = outline_json["time_plan"]
            plan_certainty = str(time_plan["certainty"])
            plan_scenes = outline_json["scenes"]
            if not has_prev_chapter:
                start_day: int | None = 1
            elif prev_day is None:
                start_day = None
            else:
                start_day = next_chapter_start_day(prev_day, time_plan, book_profile)
        else:
            start_day = None
            plan_certainty = "unknown"
            plan_scenes = []

        prev_scene_day: int | None = None
        prev_scene_approx = False
        text_prev_scene_day: int | None = None
        text_prev_scene_approx = False
        timeline_mismatches: list[dict[str, Any]] = []
        chapter_present_cids: set[int] = set()

        for idx, sc in enumerate(sorted_scenes):
            sc_idx = int(sc["scene_index"])
            sc_location = _to_nfc(sc["location"]).strip()
            sc_summary = _to_nfc(sc["summary"]).strip()
            sc_hanging = ends_hanging if sc_idx == max_scene_index else ""

            present_list: list[dict[str, Any]] = []
            seen_present_cids: set[int] = set()
            for p_item in sc["present"]:
                cid = _resolve_char_id(p_item["character"])
                if cid is not None and cid not in seen_present_cids:
                    seen_present_cids.add(cid)
                    present_list.append({"character_id": cid, "mode": p_item["mode"]})

            if use_plan_days:
                p_sc = plan_scenes[idx]
                flashback_day = p_sc.get("flashback_day")
                if flashback_day is not None:
                    is_flashback = 1
                    story_day: int | None = int(flashback_day)
                    day_certainty = plan_certainty
                else:
                    is_flashback = 0
                    if start_day is not None:
                        story_day = start_day + int(p_sc["day_offset"])
                        day_certainty = plan_certainty
                    else:
                        story_day = None
                        day_certainty = "unknown"

                text_day, text_certainty = _resolve_scene_day_from_time_expr(
                    connection,
                    book_id,
                    sc["time_expr"],
                    is_first_scene=(idx == 0),
                    has_prev_chapter=has_prev_chapter,
                    prev_day=prev_day,
                    prev_day_approx=prev_day_approx,
                    prev_scene_day=text_prev_scene_day,
                    prev_scene_approx=text_prev_scene_approx,
                )
                text_prev_scene_day = text_day
                text_prev_scene_approx = text_certainty == "approximate"
                if (
                    flashback_day is None
                    and story_day is not None
                    and text_day is not None
                    and story_day != text_day
                ):
                    timeline_mismatches.append(
                        {
                            "scene_index": sc_idx,
                            "plan_day": story_day,
                            "text_day": text_day,
                            "time_expr_text": sc["time_expr"].get("text", ""),
                        }
                    )

                p_tod = p_sc.get("time_of_day")
                sc_tod = (
                    p_tod
                    if isinstance(p_tod, str) and p_tod in VALID_TIMES_OF_DAY
                    else _normalize_time_of_day(sc["time_of_day"])
                )
                pov_match = _CHAR_ID_RE.match(_to_nfc(str(p_sc.get("pov", ""))).strip())
                if pov_match is not None:
                    cand_pov = int(pov_match.group(1))
                    pov_character_id: int | None = cand_pov if cand_pov in active_char_ids else None
                else:
                    pov_character_id = None
            else:
                is_flashback = 0
                pov_character_id = None
                sc_tod = _normalize_time_of_day(sc["time_of_day"])

                story_day, day_certainty = _resolve_scene_day_from_time_expr(
                    connection,
                    book_id,
                    sc["time_expr"],
                    is_first_scene=(idx == 0),
                    has_prev_chapter=has_prev_chapter,
                    prev_day=prev_day,
                    prev_day_approx=prev_day_approx,
                    prev_scene_day=prev_scene_day,
                    prev_scene_approx=prev_scene_approx,
                )

                prev_scene_day = story_day
                prev_scene_approx = day_certainty == "approximate"

            connection.execute(
                "INSERT INTO scene ("
                "chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
                "is_flashback, time_of_day, location, pov_character_id, present_json, "
                "summary, hanging, created_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    chapter_id,
                    chapter_version_id,
                    sc_idx,
                    story_day,
                    day_certainty,
                    is_flashback,
                    sc_tod,
                    sc_location,
                    pov_character_id,
                    json.dumps(present_list, ensure_ascii=False),
                    sc_summary,
                    sc_hanging,
                    now_iso,
                ),
            )
            scene_meta_by_index[sc_idx] = (story_day, day_certainty, sc_tod)
            present_cids_in_scene = [int(it["character_id"]) for it in present_list]
            chapter_present_cids.update(present_cids_in_scene)
            if use_plan_days:
                scene_is_parallel = is_parallel_scene(
                    main_pov_cid,
                    pov_character_id
                    if pov_character_id is not None
                    else p_sc.get("pov"),
                    present_cids_in_scene,
                )
            else:
                scene_is_parallel = is_parallel_scene(
                    main_pov_cid, pov_character_id, present_cids_in_scene
                )
            if story_day is not None and is_flashback == 0 and not scene_is_parallel:
                non_flashback_days.append(story_day)

        # 4. Sự kiện (bỏ S2, bỏ người S3)
        dropped_items: list[dict[str, Any]] = []
        written_events = 0
        dropped_events = 0
        for ev in summary["events"]:
            ev_quote = _to_nfc(_strip_dialogue_marks(ev["quote"])).strip()
            norm_quote = _normalize_space_nfc(ev_quote)
            if not norm_quote or norm_quote not in norm_chapter_text:
                dropped_events += 1
                dropped_items.append(
                    {
                        "code": "S2",
                        "section": "events",
                        "message": f"Không tìm thấy câu trích \"{ev['quote']}\" trong chương.",
                        "item": ev,
                    }
                )
                continue

            ev_char_ids: list[int] = []
            seen_p_cids: set[int] = set()
            for p_ref in ev["participants"]:
                cid = _resolve_char_id(p_ref)
                if cid is not None and cid not in seen_p_cids:
                    seen_p_cids.add(cid)
                    ev_char_ids.append(cid)

            ev_hidden_ids: list[int] = []
            seen_h_cids: set[int] = set()
            for h_ref in ev.get("hidden_witnesses") or []:
                cid = _resolve_char_id(h_ref)
                if cid is not None and cid not in seen_p_cids and cid not in seen_h_cids:
                    seen_h_cids.add(cid)
                    ev_hidden_ids.append(cid)

            ev_sc_idx = int(ev["scene_index"])
            s_day, s_cert, s_tod = scene_meta_by_index[ev_sc_idx]
            ev_content = _to_nfc(ev["content"]).strip()

            norm_ev_q = normalize_quote(ev_quote)
            preserved = preserved_by_quote.get(norm_ev_q) if norm_ev_q else None
            if preserved is not None:
                ev_importance, ev_pinned = preserved
                ev_importance_source = "manual"
            else:
                ev_importance = 2
                ev_importance_source = "derived"
                ev_pinned = 0

            connection.execute(
                "INSERT INTO story_event ("
                "book_id, chapter_id, story_day, day_certainty, time_of_day, "
                "content, character_ids, hidden_witness_ids, importance, deleted, "
                "scene_index, kind, quote, chapter_version_id, importance_source, pinned"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)",
                (
                    book_id,
                    chapter_id,
                    s_day,
                    s_cert,
                    s_tod,
                    ev_content,
                    json.dumps(ev_char_ids),
                    json.dumps(ev_hidden_ids),
                    ev_importance,
                    ev_sc_idx,
                    ev["kind"],
                    ev_quote,
                    chapter_version_id,
                    ev_importance_source,
                    ev_pinned,
                ),
            )
            written_events += 1

        # 4a. Chi tiết cứng (hard_facts -> story_event kind = 'hard_fact')
        norm_chapter_q = normalize_quote(version["content"])
        written_hard_facts = 0
        dropped_hard_facts = 0
        for hf in summary.get("hard_facts") or []:
            if not isinstance(hf, dict):
                dropped_hard_facts += 1
                dropped_items.append(
                    {
                        "code": "S6",
                        "section": "hard_facts",
                        "message": "Chi tiết cứng không phải đối tượng JSON.",
                        "item": hf,
                    }
                )
                continue
            hf_sc_raw = hf.get("scene_index")
            hf_kind = hf.get("kind")
            hf_text_raw = hf.get("text")
            hf_quote_raw = hf.get("quote")
            if (
                not _is_int_min(hf_sc_raw, 1)
                or int(hf_sc_raw) not in scene_meta_by_index
                or not isinstance(hf_kind, str)
                or hf_kind not in VALID_HARD_FACT_KINDS
                or not isinstance(hf_text_raw, str)
                or not _to_nfc(hf_text_raw).strip()
                or not isinstance(hf_quote_raw, str)
                or not _to_nfc(hf_quote_raw).strip()
            ):
                dropped_hard_facts += 1
                dropped_items.append(
                    {
                        "code": "S6",
                        "section": "hard_facts",
                        "message": "Chi tiết cứng sai khuôn hoặc thiếu trường bắt buộc.",
                        "item": hf,
                    }
                )
                continue

            hf_quote = _to_nfc(_strip_dialogue_marks(hf_quote_raw)).strip()
            norm_hf_q = normalize_quote(hf_quote)
            if not norm_hf_q or norm_hf_q not in norm_chapter_q:
                dropped_hard_facts += 1
                dropped_items.append(
                    {
                        "code": "S2",
                        "section": "hard_facts",
                        "message": f"Không tìm thấy câu trích chi tiết cứng \"{hf_quote_raw}\" trong chương.",
                        "item": hf,
                    }
                )
                continue

            hf_sc_idx = int(hf_sc_raw)
            s_day, s_cert, s_tod = scene_meta_by_index[hf_sc_idx]
            hf_text = _to_nfc(hf_text_raw).strip()
            preserved = preserved_by_quote.get(norm_hf_q)
            if preserved is not None:
                hf_importance, hf_pinned = preserved
                hf_importance_source = "manual"
            else:
                hf_importance = 2
                hf_importance_source = "derived"
                hf_pinned = 0

            connection.execute(
                "INSERT INTO story_event ("
                "book_id, chapter_id, story_day, day_certainty, time_of_day, "
                "content, character_ids, hidden_witness_ids, importance, deleted, "
                "scene_index, kind, quote, chapter_version_id, importance_source, pinned, hard_fact_kind"
                ") VALUES (?, ?, ?, ?, ?, ?, '[]', '[]', ?, 0, ?, 'hard_fact', ?, ?, ?, ?, ?)",
                (
                    book_id,
                    chapter_id,
                    s_day,
                    s_cert,
                    s_tod,
                    hf_text,
                    hf_importance,
                    hf_sc_idx,
                    hf_quote,
                    chapter_version_id,
                    hf_importance_source,
                    hf_pinned,
                    hf_kind,
                ),
            )
            written_hard_facts += 1

        # 4b. Người nói từng câu thoại (giữ hàng manual, thay hàng ai)
        manual_dialogue_indices = {
            int(row[0])
            for row in connection.execute(
                "SELECT dialogue_index FROM dialogue_speaker "
                "WHERE chapter_version_id = ? AND source = 'manual'",
                (chapter_version_id,),
            ).fetchall()
        }
        connection.execute(
            "DELETE FROM dialogue_speaker WHERE chapter_version_id = ? AND source = 'ai'",
            (chapter_version_id,),
        )
        speaker_count = 0
        for d_idx, char_ref in valid_speaker_items:
            if d_idx in manual_dialogue_indices:
                continue
            cid = _resolve_char_id(char_ref)
            if cid is None:
                continue
            connection.execute(
                "INSERT INTO dialogue_speaker "
                "(chapter_version_id, dialogue_index, character_id, source) "
                "VALUES (?, ?, ?, 'ai')",
                (chapter_version_id, d_idx, cid),
            )
            speaker_count += 1

        # 4c. Dấu vết hành xử (chỉ giữ người thật sự có mặt trong chương; thay theo chapter_version_id)
        valid_trace_pairs: list[tuple[int, str]] = []
        raw_traces = summary.get("character_traces")
        if isinstance(raw_traces, list):
            for tr in raw_traces:
                if not isinstance(tr, dict):
                    continue
                tr_char = tr.get("character")
                tr_text = tr.get("text")
                if not isinstance(tr_char, str) or not isinstance(tr_text, str):
                    continue
                cid = _resolve_char_id(tr_char)
                if cid is None or cid not in chapter_present_cids:
                    continue
                cleaned_text = _to_nfc(tr_text).strip()
                if cleaned_text:
                    valid_trace_pairs.append((cid, cleaned_text))
        trace_count = replace_character_scene_traces_in_tx(
            connection,
            book_id,
            chapter_id,
            chapter_version_id,
            valid_trace_pairs,
            now_iso=now_iso,
        )

        # 5 & 6. Cập nhật ngày truyện (nếu có cảnh thường có ngày) và chương
        norm_chap_summary = _to_nfc(summary["chapter_summary"]).strip()
        norm_one_line = _to_nfc(summary["one_line"]).strip()
        if non_flashback_days:
            connection.execute(
                "UPDATE chapter SET "
                "story_day_start = ?, story_day_end = ?, "
                "summary = ?, one_line = ?, summarized_chapter_version_id = ? "
                "WHERE id = ?",
                (
                    min(non_flashback_days),
                    max(non_flashback_days),
                    norm_chap_summary,
                    norm_one_line,
                    chapter_version_id,
                    chapter_id,
                ),
            )
        else:
            connection.execute(
                "UPDATE chapter SET "
                "summary = ?, one_line = ?, summarized_chapter_version_id = ? "
                "WHERE id = ?",
                (
                    norm_chap_summary,
                    norm_one_line,
                    chapter_version_id,
                    chapter_id,
                ),
            )

        _recalculate_last_seen_chapter_numbers(connection, book_id)

        timeline_findings: list[dict[str, Any]] = []
        if use_plan_days and timeline_mismatches:
            first_excerpt = _to_nfc(str(timeline_mismatches[0]["time_expr_text"])).strip()[:200]
            start_offset: int | None = None
            end_offset: int | None = None
            if first_excerpt:
                raw_version_content = _to_nfc(str(version["content"] or ""))
                found_idx = raw_version_content.find(first_excerpt)
                if found_idx != -1:
                    start_offset = found_idx
                    end_offset = found_idx + len(first_excerpt)
            is_solar = (
                isinstance(book_profile, dict)
                and book_profile.get("calendar_kind") == "solar"
            )
            detail_parts = "; ".join(
                (
                    f"cảnh {m['scene_index']}: dàn ý {format_story_day(m['plan_day'], book_profile)}, "
                    f"chữ gợi ra {format_story_day(m['text_day'], book_profile)}"
                    if is_solar
                    else f"cảnh {m['scene_index']}: dàn ý ngày {m['plan_day']}, chữ gợi ra ngày {m['text_day']}"
                )
                for m in timeline_mismatches
            )
            advice = (
                f"Ngày theo dàn ý khác ngày chữ trong chương gợi ra: {detail_parts}. "
                "App giữ ngày theo dàn ý; xem lại câu chỉ thời gian trong chương."
            )
            timeline_findings.append(
                {
                    "source": "timeline",
                    "rule_id": "T1",
                    "severity": "observe",
                    "start_offset": start_offset,
                    "end_offset": end_offset,
                    "excerpt": first_excerpt,
                    "advice": advice,
                }
            )
        replace_findings(connection, chapter_version_id, "timeline", timeline_findings)

        # B7: Dò chữ lạ trong các trường chữ AI viết vào biên niên (chỉ báo mức observe)
        from app.style_check.foreign_script import scan_foreign_script

        summary_foreign_findings: list[dict[str, Any]] = []
        fields_to_scan: list[tuple[str, str]] = [
            ("tóm tắt chương", str(summary.get("chapter_summary") or "")),
            ("tóm tắt một dòng", str(summary.get("one_line") or "")),
        ]
        for sc in sorted_scenes:
            fields_to_scan.append(
                (f"tóm tắt cảnh {sc.get('scene_index')}", str(sc.get("summary") or ""))
            )
        for ev_idx_f, ev in enumerate(summary.get("events") or [], start=1):
            if isinstance(ev, dict):
                fields_to_scan.append(
                    (f"sự kiện {ev_idx_f}", str(ev.get("content") or ""))
                )
        for tr in summary.get("character_traces") or []:
            if isinstance(tr, dict):
                fields_to_scan.append(
                    ("dấu vết hành xử", str(tr.get("text") or ""))
                )
        for hf in summary.get("hard_facts") or []:
            if isinstance(hf, dict):
                fields_to_scan.append(
                    ("chi tiết cứng", str(hf.get("text") or ""))
                )
        for label_txt, raw_val in fields_to_scan:
            for hit in scan_foreign_script(raw_val):
                summary_foreign_findings.append(
                    {
                        "source": "state",
                        "rule_id": "FOREIGN_SCRIPT_SUMMARY",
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
            summary_foreign_findings,
            rule_id="FOREIGN_SCRIPT_SUMMARY",
        )

        if expected_text_sha256 is not None:
            _check_live_chapter_text_matches_or_fail(
                connection,
                chapter_id,
                chapter_version_id,
                expected_text_sha256,
                writing_step_id=checkpoint_writing_step_id,
                summary_data=raw_summary,
            )
            upsert_save_checkpoint(
                connection,
                chapter_version_id,
                "summarize",
                expected_text_sha256,
                "applied",
                raw_summary,
                dropped_json=dropped_items,
                writing_step_id=checkpoint_writing_step_id,
                applied_at=_now_iso(),
                commit=False,
            )

        if before_commit is not None:
            before_commit()
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    return {
        "scenes": len(sorted_scenes),
        "events": written_events,
        "dropped_events": dropped_events,
        "hard_facts": written_hard_facts,
        "dropped_hard_facts": dropped_hard_facts,
        "dropped": dropped_items,
        "new_characters": new_character_ids,
        "new_lore_entries": new_lore_entry_ids,
        "speaker_count": speaker_count,
        "character_traces": trace_count,
    }


def _recalculate_last_seen_chapter_numbers(
    connection: sqlite3.Connection,
    book_id: int,
) -> None:
    rows = connection.execute(
        "SELECT c.number, s.pov_character_id, s.present_json "
        "FROM scene AS s "
        "JOIN chapter AS c ON c.id = s.chapter_id "
        "WHERE c.book_id = ? "
        "AND c.deleted = 0 "
        "AND c.summarized_chapter_version_id IS NOT NULL "
        "AND s.chapter_version_id = c.summarized_chapter_version_id",
        (book_id,),
    ).fetchall()

    max_seen_by_cid: dict[int, int] = {}
    for row in rows:
        chap_num = row[0]
        if chap_num is None:
            continue
        num = int(chap_num)
        pov_cid = row[1]
        if pov_cid is not None:
            cid = int(pov_cid)
            if num > max_seen_by_cid.get(cid, -1):
                max_seen_by_cid[cid] = num
        raw_present = row[2]
        if isinstance(raw_present, str):
            try:
                present_items = json.loads(raw_present)
            except json.JSONDecodeError:
                present_items = []
        elif isinstance(raw_present, list):
            present_items = raw_present
        else:
            present_items = []
        for item in present_items:
            if isinstance(item, dict) and item.get("character_id") is not None:
                cid = int(item["character_id"])
                if num > max_seen_by_cid.get(cid, -1):
                    max_seen_by_cid[cid] = num

    char_rows = connection.execute(
        "SELECT id FROM character WHERE book_id = ?",
        (book_id,),
    ).fetchall()
    for char_row in char_rows:
        cid = int(char_row[0])
        connection.execute(
            "UPDATE character SET last_seen_chapter_number = ? WHERE id = ?",
            (max_seen_by_cid.get(cid), cid),
        )


def _build_known_char_refs(characters: list[dict[str, Any]]) -> list[str]:
    """Tập C-<id>, tên và mọi tên gọi khác (NFC) của các nhân vật còn hiệu lực."""
    refs: list[str] = []
    for ch in characters:
        refs.append(f"C-{int(ch['id'])}")
        seen_cf: set[str] = set()
        for raw_name in [ch.get("name"), *(ch.get("aliases") or [])]:
            if not isinstance(raw_name, str):
                continue
            norm_name = _to_nfc(raw_name).strip()
            if not norm_name or _CHAR_ID_RE.match(norm_name):
                continue
            cf_name = norm_name.casefold()
            if cf_name not in seen_cf:
                seen_cf.add(cf_name)
                refs.append(norm_name)
    return refs


def run_summarize(
    connection: sqlite3.Connection,
    chapter_id: int,
    writing_run_id: int | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Chạy bước ghi biên niên: kiểm mốc lưu, gọi AI nếu cần, kiểm S1–S6, lưu mốc và áp vào sổ."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(chapter["book_id"])
    book = get_book(connection, book_id)
    if chapter["deleted"] != 0 or book is None or book["deleted"] != 0:
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Chương đang ở thùng rác, không viết được."),
            "er_trashed",
            {"thing": "chương này"},
        )

    preset = get_effective_preset(connection, book_id)
    packet = build_summarize_packet(connection, chapter_id, preset)

    budget_map = preset.get("context_budget_chars")
    if isinstance(budget_map, dict) and "summarize" in budget_map:
        budget = int(budget_map["summarize"])
    else:
        budget = int(DEFAULT_CONTEXT_BUDGET_CHARS["summarize"])
    over_budget = len(packet.text) > budget

    ver_id = int(chapter["current_chapter_version_id"])
    ver = get_chapter_version(connection, ver_id)
    assert ver is not None
    chapter_text = ver["content"]
    expected_sha256 = hashlib.sha256(_to_nfc(chapter_text).encode("utf-8")).hexdigest()

    known_ids = _build_known_char_refs(list_characters(connection, book_id))
    _, prompt_version = load_prompt_file("summarize.md")

    def _find_summarize_step_row() -> sqlite3.Row | None:
        if writing_run_id is not None:
            return connection.execute(
                "SELECT id, gate_results_json FROM writing_step "
                "WHERE writing_run_id = ? AND role = 'summarize' "
                "ORDER BY id DESC LIMIT 1",
                (writing_run_id,),
            ).fetchone()
        return connection.execute(
            "SELECT id, gate_results_json FROM writing_step "
            "WHERE writing_run_id IS NULL AND chapter_id = ? AND role = 'summarize' "
            "ORDER BY id DESC LIMIT 1",
            (chapter_id,),
        ).fetchone()

    existing_cp = get_save_checkpoint(connection, ver_id, "summarize")
    summary_data: dict[str, Any] | None = None
    step_row: sqlite3.Row | None = None
    step_id: int | None = None
    reused_checkpoint = False

    if (
        existing_cp is not None
        and existing_cp["text_sha256"] == expected_sha256
        and existing_cp["status"] in ("extracted", "applied")
    ):
        try:
            parsed_cp = json.loads(existing_cp["output_json"] or "{}")
        except json.JSONDecodeError:
            parsed_cp = None
        if isinstance(parsed_cp, dict) and not any(
            err.get("code") == "S1"
            for err in check_summary(parsed_cp, chapter_text, known_ids)
        ):
            summary_data = parsed_cp
            step_id = existing_cp.get("writing_step_id")
            reused_checkpoint = True

    if summary_data is None:
        res = call_role_json(
            connection,
            "summarize",
            packet.messages,
            preset,
            check=lambda data: [
                err for err in check_summary(data, chapter_text, known_ids)
                if err.get("code") == "S1"
            ],
            retry_prompt=None,
            writing_run_id=writing_run_id,
            prompt_version={"summarize.md": prompt_version},
            config=config,
            transport=transport,
            chapter_id=chapter_id,
            packet_log=packet.packet_log,
        )
        step_row = _find_summarize_step_row()
        step_id = int(step_row["id"]) if step_row is not None else None
        s1_errors = (
            [
                err
                for err in check_summary(res["data"], chapter_text, known_ids)
                if err.get("code") == "S1"
            ]
            if res["data"] is not None
            else [{"code": "S1", "message": "AI không trả về JSON hợp lệ."}]
        )
        if res["data"] is None or s1_errors:
            upsert_save_checkpoint(
                connection,
                ver_id,
                "summarize",
                expected_sha256,
                "failed",
                res["data"] if res["data"] is not None else {},
                dropped_json=s1_errors,
                writing_step_id=step_id,
                applied_at=None,
                commit=True,
            )
            from app.api import _tag_error

            raise _tag_error(
                ValueError(
                    "AI chưa trả được biên niên đúng khuôn sau hai lần. Bấm Chạy tiếp để thử lại."
                ),
                "ai_err_invalid_json",
                error_kind="invalid_json",
            )

        summary_data = res["data"]
        upsert_save_checkpoint(
            connection,
            ver_id,
            "summarize",
            expected_sha256,
            "extracted",
            summary_data,
            dropped_json=[],
            writing_step_id=step_id,
            applied_at=None,
            commit=True,
        )
    else:
        res = {"result": "passed", "data": summary_data}

    all_errors = check_summary(summary_data, chapter_text, known_ids)
    non_s1_errors = [err for err in all_errors if err.get("code") != "S1"]

    from app.pipeline.writing_run import _assert_run_step_active

    before_commit_cb = (
        (lambda: _assert_run_step_active(connection, writing_run_id, "summarizing"))
        if writing_run_id is not None
        else None
    )
    applied = _apply_summary_core(
        connection,
        chapter_id,
        ver_id,
        summary_data,
        before_commit=before_commit_cb,
        expected_text_sha256=expected_sha256,
        checkpoint_writing_step_id=step_id,
    )

    if not reused_checkpoint and step_row is not None:
        raw_gates = json.loads(step_row["gate_results_json"] or "[]")
        if isinstance(raw_gates, list) and raw_gates and isinstance(raw_gates[0], dict):
            gate_entry = dict(raw_gates[0])
        else:
            gate_entry = {"gate": "summarize", "result": res["result"], "errors": []}
        gate_entry["errors"] = non_s1_errors
        if over_budget:
            gate_entry["over_budget"] = True
        _update_gate_results(connection, int(step_row["id"]), [gate_entry])

    return {**applied, "over_budget": over_budget, "reused_checkpoint": reused_checkpoint}


def _run_summarizing_step(
    connection: sqlite3.Connection,
    run: dict[str, Any],
    outline: Any,
    config: dict[str, Any] | None,
    transport: httpx.BaseTransport | None,
) -> None:
    del outline
    run_summarize(
        connection,
        int(run["chapter_id"]),
        writing_run_id=int(run["id"]),
        config=config,
        transport=transport,
    )
