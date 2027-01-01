"""Kiểm tra dàn ý chương, chuyển dàn ý thành chữ cho vai viết và chạy bước lập dàn ý."""

import copy
from itertools import combinations
import json
import re
import sqlite3
import tomllib
from typing import Any
import unicodedata

import httpx

from app.context_pack import build_context_pack
from app.context_pack.candidates import _resolve_scene_days
from app.context_pack.scene_lore_entries import (
    _choose_scene_lore,
    _list_scene_lore_entries,
    _normalize_lore_ids,
)
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.pipeline.json_normalize import (
    filter_allowed_keys,
    normalize_enum_value,
    resolve_entity_id,
)
from app.pipeline.writing_step import _update_gate_results, call_role_json

OUTLINE_REQUIRED_TOP_KEYS: tuple[str, ...] = (
    "chapter_goal",
    "time_plan",
    "scenes",
    "ends_on",
    "recall_queries",
    "proposals",
)

OUTLINE_JSON_SCHEMA: dict[str, Any] = {
    "chapter_goal": None,
    "time_plan": {
        "gap_days": None,
        "gap_months": None,
        "gap_years": None,
        "certainty": None,
        "note": None,
    },
    "scenes": [
        {
            "scene_index": None,
            "day_offset": None,
            "flashback_day": None,
            "time_of_day": None,
            "location": None,
            "pov": None,
            "present": None,
            "anchor": {"kind": None, "id": None},
            "purpose": None,
            "lore_ids": None,
            "beats": [
                {
                    "kind": None,
                    "mode": None,
                    "setup": None,
                    "wants": [{"who": None, "want": None}],
                    "outcome": None,
                    "aim": None,
                    "actors": None,
                    "because": None,
                    "threads": None,
                    "debt_actions": [{"debt_id": None, "action": None, "mode": None}],
                    "reveals": [{"fact_id": None, "to": None}],
                    "relies_on": [{"character": None, "fact_id": None}],
                }
            ],
        }
    ],
    "ends_on": {"kind": None, "text": None},
    "recall_queries": None,
    "proposals": {
        "new_characters": [{"name": None, "note": None}],
        "new_threads": None,
        "new_debts": None,
        "new_facts": [{"label": None, "content": None}],
        "closes_act": None,
    },
}

_MAX_RECALL_QUERIES = 6
_VALID_DEBT_ACTION_NAMES: frozenset[str] = frozenset({"hint", "mention", "partial", "payoff"})
_ANCHOR_KIND_TO_PREFIX: dict[str, str] = {
    "debt": "D",
    "thread": "T",
    "goal": "G",
    "fact": "F",
}
from app.preset import get_effective_preset
from app.storage import get_chapter
from app.world import (
    VALID_TIMES_OF_DAY,
    get_plot_thread_health,
    get_setting_profile,
    is_parallel_scene,
    last_parallel_chapter_number,
    list_characters,
    list_plot_threads,
)
from app.world.character_card import load_character_card_schema
from app.world.foreshadow import get_foreshadow_health, list_foreshadows
from app.world.foreshadow_event import VALID_PAYOFF_MODES, VALID_PLANT_MODES
from app.world.story_fact import list_story_facts

_OUTLINE_RETRY_PROMPT = "Dàn ý vừa rồi có lỗi sau. Sửa đúng các chỗ này, giữ nguyên phần còn lại, trả lại trọn JSON:"

_CHAR_ID_RE = re.compile(r"^C-([1-9][0-9]*)$")

_VALID_BEAT_KINDS: frozenset[str] = frozenset({"plot", "life", "character"})
_VALID_BEAT_MODES: frozenset[str] = frozenset({"open", "fixed"})
_VALID_ANCHOR_KINDS: frozenset[str] = frozenset({"debt", "thread", "goal", "fact"})

_PLOT_DENSITY_RANGES: dict[str, tuple[int, int, str]] = {
    "slice_of_life": (60, 80, "Đời thường"),
    "balanced": (30, 50, "Cân bằng"),
    "driven": (0, 20, "Dồn dập"),
}

_NON_PLOT_KIND_LABELS: dict[str, str] = {
    "life": "đời thường",
    "character": "nhân vật",
}

_TIME_OF_DAY_LABELS: dict[str, str] = {
    "morning": "buổi sáng",
    "noon": "buổi trưa",
    "afternoon": "buổi chiều",
    "evening": "buổi tối",
    "night": "ban đêm",
}


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _load_summary_phrases() -> tuple[str, ...]:
    content, _ = load_prompt_file("summary_phrases.toml")
    from app.api import _tag_error

    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        raise _tag_error(ValueError("File 'summary_phrases.toml' sai khuôn TOML."), "er_app_file_broken") from exc
    if not isinstance(data, dict) or "summary_phrases" not in data:
        raise _tag_error(ValueError("File 'summary_phrases.toml' thiếu khóa 'summary_phrases'."), "er_app_file_broken")
    raw_phrases = data["summary_phrases"]
    if (
        not isinstance(raw_phrases, list)
        or len(raw_phrases) == 0
        or any(not isinstance(item, str) or not _to_nfc(item).strip() for item in raw_phrases)
    ):
        raise _tag_error(
            ValueError(
                "Khóa 'summary_phrases' trong 'summary_phrases.toml' phải là danh sách chuỗi không rỗng."
            ),
            "er_app_file_broken",
        )
    seen: set[str] = set()
    phrases: list[str] = []
    for item in raw_phrases:
        norm = _to_nfc(item).lower()
        if norm not in seen:
            seen.add(norm)
            phrases.append(norm)
    return tuple(phrases)


_SUMMARY_PHRASES: tuple[str, ...] = _load_summary_phrases()


def _has_whole_phrase(text_lower_nfc: str, phrase_lower_nfc: str) -> bool:
    start = 0
    phrase_len = len(phrase_lower_nfc)
    text_len = len(text_lower_nfc)
    while True:
        idx = text_lower_nfc.find(phrase_lower_nfc, start)
        if idx < 0:
            return False
        end = idx + phrase_len
        before_ok = idx == 0 or not text_lower_nfc[idx - 1].isalnum()
        after_ok = end == text_len or not text_lower_nfc[end].isalnum()
        if before_ok and after_ok:
            return True
        start = idx + 1


def _is_int_min(value: Any, minimum: int) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= minimum


def _is_list_of_strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _normalize_because_value(raw_val: Any) -> tuple[bool, str | None]:
    """Chuẩn hóa trường because: None -> bỏ, chuỗi -> giữ, list[str] -> nối '; '; kiểu khác -> (False, None)."""
    if raw_val is None:
        return True, None
    if isinstance(raw_val, str):
        return True, raw_val
    if isinstance(raw_val, list) and all(isinstance(item, str) for item in raw_val):
        parts: list[str] = []
        for item in raw_val:
            cleaned = _to_nfc(item).strip().rstrip(";").strip()
            if cleaned:
                parts.append(cleaned)
        return True, "; ".join(parts)
    return False, None


def _normalize_outline_because_in_place(outline: Any) -> None:
    """Chuẩn hóa khóa because trong từng nhịp trước khi kiểm và lưu dàn ý."""
    if not isinstance(outline, dict):
        return
    scenes = outline.get("scenes")
    if not isinstance(scenes, list):
        return
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        beats = scene.get("beats")
        if not isinstance(beats, list):
            continue
        for beat in beats:
            if not isinstance(beat, dict) or "because" not in beat:
                continue
            ok, norm_val = _normalize_because_value(beat["because"])
            if not ok:
                continue
            if norm_val is None:
                beat.pop("because", None)
            else:
                beat["because"] = norm_val


def _shape_err(message: str) -> dict[str, str]:
    return {"code": "K5", "message": message}


def _missing_err(path: str) -> dict[str, str]:
    return _shape_err(f"Dàn ý sai khuôn: thiếu trường '{path}'.")


def _type_err(path: str, type_label: str) -> dict[str, str]:
    return _shape_err(f"Dàn ý sai khuôn: '{path}' phải là {type_label}.")


def _normalize_outline_enums_and_ids_in_place(
    outline: Any,
    characters: Any = None,
) -> None:
    """Chuẩn hóa nhẹ giá trị liệt kê (B2) và mã thực thể (B4) trong bản dàn ý."""
    if not isinstance(outline, dict):
        return

    tp = outline.get("time_plan")
    if isinstance(tp, dict) and isinstance(tp.get("certainty"), str):
        norm_cert = normalize_enum_value(
            tp["certainty"], ("exact", "approximate"), field_key="certainty"
        )
        if norm_cert is not None:
            tp["certainty"] = norm_cert

    new_char_names: set[str] = set()
    new_fact_labels: set[str] = set()
    prop = outline.get("proposals")
    if isinstance(prop, dict):
        raw_nc = prop.get("new_characters")
        if isinstance(raw_nc, list):
            for nc in raw_nc:
                if isinstance(nc, str) and nc.strip():
                    new_char_names.add(_to_nfc(nc).strip().casefold())
                elif isinstance(nc, dict) and isinstance(nc.get("name"), str) and nc["name"].strip():
                    new_char_names.add(_to_nfc(nc["name"]).strip().casefold())
        raw_nf = prop.get("new_facts")
        if isinstance(raw_nf, list):
            for nf in raw_nf:
                if isinstance(nf, dict) and isinstance(nf.get("label"), str) and nf["label"].strip():
                    new_fact_labels.add(_to_nfc(nf["label"]).strip().casefold())

    char_list = (
        [c for c in characters if isinstance(c, dict)]
        if isinstance(characters, (list, tuple))
        else None
    )

    def _norm_char_ref(raw_ref: Any) -> Any:
        if isinstance(raw_ref, str) and _to_nfc(raw_ref).strip().casefold() in new_char_names:
            return raw_ref
        resolved, _ = resolve_entity_id(
            raw_ref, "C", allow_bare_int=True, characters=char_list
        )
        return resolved if resolved is not None else raw_ref

    def _norm_fact_ref(raw_ref: Any) -> Any:
        if isinstance(raw_ref, str) and _to_nfc(raw_ref).strip().casefold() in new_fact_labels:
            return _to_nfc(raw_ref).strip()
        resolved, _ = resolve_entity_id(raw_ref, "F", allow_bare_int=True)
        return resolved if resolved is not None else raw_ref

    scenes = outline.get("scenes")
    if not isinstance(scenes, list):
        return

    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        if isinstance(scene.get("time_of_day"), str):
            norm_tod = normalize_enum_value(
                scene["time_of_day"], VALID_TIMES_OF_DAY, field_key="time_of_day"
            )
            if norm_tod is not None:
                scene["time_of_day"] = norm_tod
        if "pov" in scene:
            scene["pov"] = _norm_char_ref(scene["pov"])
        if isinstance(scene.get("present"), list):
            scene["present"] = [_norm_char_ref(x) for x in scene["present"]]
        if "lore_ids" in scene:
            scene["lore_ids"] = _normalize_lore_ids(scene["lore_ids"])

        anchor_val = scene.get("anchor")
        if isinstance(anchor_val, dict):
            if isinstance(anchor_val.get("kind"), str):
                norm_ak = normalize_enum_value(
                    anchor_val["kind"], _VALID_ANCHOR_KINDS, field_key="anchor_kind"
                )
                if norm_ak is not None:
                    anchor_val["kind"] = norm_ak
            a_kind = anchor_val.get("kind")
            a_prefix = _ANCHOR_KIND_TO_PREFIX.get(str(a_kind or ""))
            if a_prefix and isinstance(anchor_val.get("id"), str):
                res_aid, _ = resolve_entity_id(anchor_val["id"], a_prefix, allow_bare_int=True)
                if res_aid is not None:
                    anchor_val["id"] = res_aid

        beats = scene.get("beats")
        if not isinstance(beats, list):
            continue
        for beat in beats:
            if not isinstance(beat, dict):
                continue
            if isinstance(beat.get("mode"), str):
                norm_mode = normalize_enum_value(
                    beat["mode"], _VALID_BEAT_MODES, field_key="mode"
                )
                if norm_mode is not None:
                    beat["mode"] = norm_mode
            if isinstance(beat.get("kind"), str):
                norm_kind = normalize_enum_value(
                    beat["kind"], _VALID_BEAT_KINDS, field_key="kind"
                )
                if norm_kind is not None:
                    beat["kind"] = norm_kind
            if isinstance(beat.get("actors"), list):
                beat["actors"] = [_norm_char_ref(x) for x in beat["actors"]]
            if isinstance(beat.get("wants"), list):
                for w_entry in beat["wants"]:
                    if isinstance(w_entry, dict) and "who" in w_entry:
                        w_entry["who"] = _norm_char_ref(w_entry["who"])
            if isinstance(beat.get("threads"), list):
                new_threads: list[Any] = []
                for th_ref in beat["threads"]:
                    res_th, _ = resolve_entity_id(th_ref, "T", allow_bare_int=True)
                    new_threads.append(res_th if res_th is not None else th_ref)
                beat["threads"] = new_threads
            if isinstance(beat.get("debt_actions"), list):
                for da in beat["debt_actions"]:
                    if not isinstance(da, dict):
                        continue
                    if "debt_id" in da:
                        res_d, _ = resolve_entity_id(da["debt_id"], "D", allow_bare_int=True)
                        if res_d is not None:
                            da["debt_id"] = res_d
                    if isinstance(da.get("action"), str):
                        norm_act = normalize_enum_value(
                            da["action"], _VALID_DEBT_ACTION_NAMES, field_key="action"
                        )
                        if norm_act is not None:
                            da["action"] = norm_act
            if isinstance(beat.get("reveals"), list):
                for rev in beat["reveals"]:
                    if not isinstance(rev, dict):
                        continue
                    if "fact_id" in rev:
                        rev["fact_id"] = _norm_fact_ref(rev["fact_id"])
                    if isinstance(rev.get("to"), list):
                        rev["to"] = [_norm_char_ref(x) for x in rev["to"]]
            if isinstance(beat.get("relies_on"), list):
                for rel in beat["relies_on"]:
                    if not isinstance(rel, dict):
                        continue
                    if "character" in rel:
                        rel["character"] = _norm_char_ref(rel["character"])
                    if "fact_id" in rel:
                        rel["fact_id"] = _norm_fact_ref(rel["fact_id"])


def _outline_shape_errors(outline: Any) -> list[dict[str, str]]:
    """Kiểm khuôn JSON của dàn ý theo quy tắc K5 (không ném ngoại lệ)."""
    if not isinstance(outline, dict):
        return [_type_err("outline", "đối tượng")]

    _normalize_outline_enums_and_ids_in_place(outline)
    errors: list[dict[str, str]] = []
    for req_top in OUTLINE_REQUIRED_TOP_KEYS:
        if req_top not in outline:
            errors.append(_missing_err(req_top))

    # chapter_goal
    if "chapter_goal" in outline and not isinstance(outline["chapter_goal"], str):
        errors.append(_type_err("chapter_goal", "chuỗi"))

    # time_plan
    if "time_plan" in outline:
        if not isinstance(outline["time_plan"], dict):
            errors.append(_type_err("time_plan", "đối tượng"))
        else:
            tp = outline["time_plan"]
            if "gap_days" not in tp:
                errors.append(_missing_err("time_plan.gap_days"))
            elif not _is_int_min(tp["gap_days"], 0):
                errors.append(_type_err("time_plan.gap_days", "số nguyên từ 0"))

            for gap_field in ("gap_months", "gap_years"):
                if gap_field in tp and not _is_int_min(tp[gap_field], 0):
                    errors.append(_type_err(f"time_plan.{gap_field}", "số nguyên từ 0"))

            if "certainty" not in tp:
                errors.append(_missing_err("time_plan.certainty"))
            elif not isinstance(tp["certainty"], str) or tp["certainty"] not in (
                "exact",
                "approximate",
            ):
                errors.append(_type_err("time_plan.certainty", "exact hoặc approximate"))

            if "note" not in tp:
                errors.append(_missing_err("time_plan.note"))
            elif not isinstance(tp["note"], str):
                errors.append(_type_err("time_plan.note", "chuỗi"))

    # scenes
    if "scenes" in outline and not isinstance(outline["scenes"], list):
        errors.append(_type_err("scenes", "danh sách"))
    elif "scenes" in outline:
        for s_idx, scene in enumerate(outline["scenes"], start=1):
            s_path = f"scenes[{s_idx}]"
            if not isinstance(scene, dict):
                errors.append(_type_err(s_path, "đối tượng"))
                continue

            if "scene_index" not in scene:
                errors.append(_missing_err(f"{s_path}.scene_index"))
            elif not _is_int_min(scene["scene_index"], 1):
                errors.append(_type_err(f"{s_path}.scene_index", "số nguyên từ 1"))

            if "day_offset" not in scene:
                errors.append(_missing_err(f"{s_path}.day_offset"))
            elif not _is_int_min(scene["day_offset"], 0):
                errors.append(_type_err(f"{s_path}.day_offset", "số nguyên từ 0"))

            if "flashback_day" not in scene:
                errors.append(_missing_err(f"{s_path}.flashback_day"))
            elif scene["flashback_day"] is not None and (
                isinstance(scene["flashback_day"], bool)
                or not isinstance(scene["flashback_day"], int)
            ):
                errors.append(
                    _type_err(f"{s_path}.flashback_day", "số nguyên hoặc null")
                )

            if "time_of_day" not in scene:
                errors.append(_missing_err(f"{s_path}.time_of_day"))
            elif (
                not isinstance(scene["time_of_day"], str)
                or scene["time_of_day"] not in VALID_TIMES_OF_DAY
            ):
                errors.append(
                    _type_err(
                        f"{s_path}.time_of_day",
                        "một buổi: morning, noon, afternoon, evening, night",
                    )
                )

            for str_field in ("location", "pov", "purpose"):
                f_path = f"{s_path}.{str_field}"
                if str_field not in scene:
                    errors.append(_missing_err(f_path))
                elif not isinstance(scene[str_field], str):
                    errors.append(_type_err(f_path, "chuỗi"))

            for list_str_field in ("present",):
                f_path = f"{s_path}.{list_str_field}"
                if list_str_field not in scene:
                    errors.append(_missing_err(f_path))
                elif not _is_list_of_strings(scene[list_str_field]):
                    errors.append(_type_err(f_path, "danh sách chuỗi"))

            if "anchor" in scene and scene["anchor"] is not None:
                anchor_val = scene["anchor"]
                a_path = f"{s_path}.anchor"
                if not isinstance(anchor_val, dict):
                    errors.append(_type_err(a_path, "đối tượng hoặc null"))
                else:
                    extra_anchor_keys = set(anchor_val.keys()) - {"kind", "id"}
                    if extra_anchor_keys:
                        errors.append(
                            _shape_err(
                                f"Cảnh {s_idx}: anchor chứa khóa lạ ({', '.join(sorted(extra_anchor_keys))})."
                            )
                        )
                    if "kind" not in anchor_val:
                        errors.append(_missing_err(f"{a_path}.kind"))
                    elif (
                        not isinstance(anchor_val["kind"], str)
                        or anchor_val["kind"] not in _VALID_ANCHOR_KINDS
                    ):
                        errors.append(
                            _type_err(
                                f"{a_path}.kind",
                                "debt, thread, goal hoặc fact",
                            )
                        )
                    if "id" not in anchor_val:
                        errors.append(_missing_err(f"{a_path}.id"))
                    elif (
                        not isinstance(anchor_val["id"], str)
                        or not _to_nfc(anchor_val["id"]).strip()
                    ):
                        errors.append(_type_err(f"{a_path}.id", "chuỗi"))

            if "beats" not in scene:
                errors.append(_missing_err(f"{s_path}.beats"))
            elif not isinstance(scene["beats"], list):
                errors.append(_type_err(f"{s_path}.beats", "danh sách"))
            else:
                for b_idx, beat in enumerate(scene["beats"], start=1):
                    b_path = f"{s_path}.beats[{b_idx}]"
                    if not isinstance(beat, dict):
                        errors.append(_type_err(b_path, "đối tượng"))
                        continue

                    if "mode" not in beat:
                        errors.append(_missing_err(f"{b_path}.mode"))
                    else:
                        mode_val = beat["mode"]
                        if (
                            not isinstance(mode_val, str)
                            or mode_val not in _VALID_BEAT_MODES
                        ):
                            errors.append(
                                _shape_err(
                                    f"Cảnh {s_idx}, nhịp {b_idx}: dạng nhịp '{mode_val}' không hợp lệ "
                                    "(chỉ nhận open, fixed)."
                                )
                            )

                    if "setup" not in beat:
                        errors.append(_missing_err(f"{b_path}.setup"))
                    elif not isinstance(beat["setup"], str):
                        errors.append(_type_err(f"{b_path}.setup", "chuỗi"))

                    if "wants" in beat:
                        wants_val = beat["wants"]
                        if not isinstance(wants_val, list):
                            errors.append(_type_err(f"{b_path}.wants", "danh sách"))
                        else:
                            for w_idx, w_entry in enumerate(wants_val, start=1):
                                w_path = f"{b_path}.wants[{w_idx}]"
                                if not isinstance(w_entry, dict):
                                    errors.append(_type_err(w_path, "đối tượng"))
                                    continue
                                for w_key in ("who", "want"):
                                    wk_path = f"{w_path}.{w_key}"
                                    if w_key not in w_entry:
                                        errors.append(_missing_err(wk_path))
                                    elif not isinstance(w_entry[w_key], str):
                                        errors.append(_type_err(wk_path, "chuỗi"))

                    for opt_nullable_field in ("outcome", "aim"):
                        if (
                            opt_nullable_field in beat
                            and beat[opt_nullable_field] is not None
                            and not isinstance(beat[opt_nullable_field], str)
                        ):
                            errors.append(
                                _type_err(
                                    f"{b_path}.{opt_nullable_field}",
                                    "chuỗi hoặc null",
                                )
                            )

                    if "because" in beat:
                        ok_because, _ = _normalize_because_value(beat["because"])
                        if not ok_because:
                            errors.append(
                                _type_err(
                                    f"{b_path}.because",
                                    "chuỗi, danh sách chuỗi hoặc null",
                                )
                            )

                    if "kind" in beat:
                        kind_val = beat["kind"]
                        if (
                            not isinstance(kind_val, str)
                            or kind_val not in _VALID_BEAT_KINDS
                        ):
                            errors.append(
                                _shape_err(
                                    f"Cảnh {s_idx}, nhịp {b_idx}: loại nhịp '{kind_val}' không hợp lệ "
                                    "(chỉ nhận plot, life, character)."
                                )
                            )

                    for list_str_field in ("actors", "threads"):
                        f_path = f"{b_path}.{list_str_field}"
                        if list_str_field not in beat:
                            errors.append(_missing_err(f_path))
                        elif not _is_list_of_strings(beat[list_str_field]):
                            errors.append(_type_err(f_path, "danh sách chuỗi"))

                    for list_dict_field in ("debt_actions", "reveals", "relies_on"):
                        f_path = f"{b_path}.{list_dict_field}"
                        if list_dict_field not in beat:
                            errors.append(_missing_err(f_path))
                        elif not isinstance(beat[list_dict_field], list):
                            errors.append(_type_err(f_path, "danh sách"))
                        else:
                            for e_idx, entry in enumerate(
                                beat[list_dict_field], start=1
                            ):
                                if not isinstance(entry, dict):
                                    errors.append(
                                        _type_err(f"{f_path}[{e_idx}]", "đối tượng")
                                    )
                                elif (
                                    list_dict_field == "debt_actions"
                                    and "mode" in entry
                                    and not isinstance(entry["mode"], str)
                                ):
                                    errors.append(
                                        _type_err(f"{f_path}[{e_idx}].mode", "chuỗi")
                                    )

    # ends_on
    if "ends_on" in outline:
        if not isinstance(outline["ends_on"], dict):
            errors.append(_type_err("ends_on", "đối tượng"))
        else:
            eo = outline["ends_on"]
            for str_field in ("kind", "text"):
                f_path = f"ends_on.{str_field}"
                if str_field not in eo:
                    errors.append(_missing_err(f_path))
                elif not isinstance(eo[str_field], str):
                    errors.append(_type_err(f_path, "chuỗi"))

    # recall_queries
    if "recall_queries" in outline and not _is_list_of_strings(outline["recall_queries"]):
        errors.append(_type_err("recall_queries", "danh sách chuỗi"))

    # proposals
    if "proposals" in outline and not isinstance(outline["proposals"], dict):
        errors.append(_type_err("proposals", "đối tượng"))
    elif "proposals" in outline:
        prop = outline["proposals"]
        if "new_characters" not in prop:
            errors.append(_missing_err("proposals.new_characters"))
        elif not isinstance(prop["new_characters"], list):
            errors.append(_type_err("proposals.new_characters", "danh sách"))
        else:
            seen_names: set[str] = set()
            for nc_idx, nc_item in enumerate(prop["new_characters"], start=1):
                nc_path = f"proposals.new_characters[{nc_idx}]"
                candidate_name: str | None = None
                if isinstance(nc_item, str):
                    trimmed = _to_nfc(nc_item).strip()
                    if not trimmed:
                        errors.append(_type_err(nc_path, "chuỗi"))
                    else:
                        candidate_name = trimmed
                elif isinstance(nc_item, dict):
                    if "name" not in nc_item:
                        errors.append(_missing_err(f"{nc_path}.name"))
                    elif (
                        not isinstance(nc_item["name"], str)
                        or not _to_nfc(nc_item["name"]).strip()
                    ):
                        errors.append(_type_err(f"{nc_path}.name", "chuỗi"))
                    else:
                        candidate_name = _to_nfc(nc_item["name"]).strip()
                    if "note" in nc_item and not isinstance(nc_item["note"], str):
                        errors.append(_type_err(f"{nc_path}.note", "chuỗi"))
                else:
                    errors.append(_type_err(nc_path, "chuỗi"))

                if candidate_name is not None:
                    folded = candidate_name.casefold()
                    if folded in seen_names:
                        errors.append(
                            _shape_err(
                                f"Dàn ý sai khuôn: tên nhân vật mới '{candidate_name}' bị trùng."
                            )
                        )
                    else:
                        seen_names.add(folded)

        for list_field in ("new_threads", "new_debts", "new_facts"):
            f_path = f"proposals.{list_field}"
            if list_field not in prop:
                errors.append(_missing_err(f_path))
            elif not isinstance(prop[list_field], list):
                errors.append(_type_err(f_path, "danh sách"))
            elif list_field == "new_facts":
                seen_fact_labels: set[str] = set()
                for nf_idx, nf_item in enumerate(prop["new_facts"], start=1):
                    nf_path = f"proposals.new_facts[{nf_idx}]"
                    if not isinstance(nf_item, dict):
                        errors.append(_type_err(nf_path, "đối tượng"))
                        continue
                    candidate_label: str | None = None
                    if "label" not in nf_item:
                        errors.append(_missing_err(f"{nf_path}.label"))
                    elif (
                        not isinstance(nf_item["label"], str)
                        or not _to_nfc(nf_item["label"]).strip()
                    ):
                        errors.append(_type_err(f"{nf_path}.label", "chuỗi"))
                    else:
                        candidate_label = _to_nfc(nf_item["label"]).strip()

                    if "content" not in nf_item:
                        errors.append(_missing_err(f"{nf_path}.content"))
                    elif (
                        not isinstance(nf_item["content"], str)
                        or not _to_nfc(nf_item["content"]).strip()
                    ):
                        errors.append(_type_err(f"{nf_path}.content", "chuỗi"))

                    if candidate_label is not None:
                        folded = candidate_label.casefold()
                        if folded in seen_fact_labels:
                            errors.append(
                                _shape_err(
                                    f"Dàn ý sai khuôn: nhãn sự thật mới '{candidate_label}' bị trùng."
                                )
                            )
                        else:
                            seen_fact_labels.add(folded)

        if "closes_act" not in prop:
            errors.append(_missing_err("proposals.closes_act"))
        elif not isinstance(prop["closes_act"], bool):
            errors.append(_type_err("proposals.closes_act", "true hoặc false"))

    return errors


def _extract_new_character_names(outline: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for nc_item in outline["proposals"]["new_characters"]:
        if isinstance(nc_item, str):
            names.add(_to_nfc(nc_item).strip())
        elif isinstance(nc_item, dict):
            names.add(_to_nfc(nc_item["name"]).strip())
    return names


def _replace_outline_character_refs(
    outline: dict[str, Any],
    replacements: dict[str, str],
) -> None:
    if not replacements:
        return
    for scene in outline["scenes"]:
        pov_val = scene.get("pov")
        if isinstance(pov_val, str):
            norm_pov = _to_nfc(pov_val).strip()
            if norm_pov in replacements:
                scene["pov"] = replacements[norm_pov]

        present_list = scene["present"]
        for idx, val in enumerate(present_list):
            if isinstance(val, str):
                norm_val = _to_nfc(val).strip()
                if norm_val in replacements:
                    present_list[idx] = replacements[norm_val]

        for beat in scene["beats"]:
            actors_list = beat["actors"]
            for idx, val in enumerate(actors_list):
                if isinstance(val, str):
                    norm_val = _to_nfc(val).strip()
                    if norm_val in replacements:
                        actors_list[idx] = replacements[norm_val]

            for rev in beat["reveals"]:
                if isinstance(rev, dict) and isinstance(rev.get("to"), list):
                    to_list = rev["to"]
                    for idx, val in enumerate(to_list):
                        if isinstance(val, str):
                            norm_val = _to_nfc(val).strip()
                            if norm_val in replacements:
                                to_list[idx] = replacements[norm_val]

            for rel in beat["relies_on"]:
                if isinstance(rel, dict) and isinstance(rel.get("character"), str):
                    norm_char = _to_nfc(rel["character"]).strip()
                    if norm_char in replacements:
                        rel["character"] = replacements[norm_char]


def _dedupe_list_preserve_order(items: list[Any]) -> list[Any]:
    seen_strs: set[str] = set()
    deduped: list[Any] = []
    for item in items:
        if isinstance(item, str):
            if item in seen_strs:
                continue
            seen_strs.add(item)
        deduped.append(item)
    return deduped


def normalize_outline_characters(
    outline: Any,
    characters: Any,
) -> tuple[Any, list[dict[str, Any]]]:
    """Đổi tên tạm id -> name, gợi ý K13 khi trùng tên/tên khác và bỏ trùng; không đổi đầu vào."""
    copied = copy.deepcopy(outline)
    _normalize_outline_because_in_place(copied)
    _normalize_outline_enums_and_ids_in_place(copied, characters=characters)
    if _outline_shape_errors(copied):
        return copied, []

    new_chars = copied["proposals"]["new_characters"]
    id_to_name: dict[str, str] = {}
    for nc_item in new_chars:
        if not isinstance(nc_item, dict):
            continue
        norm_name = _to_nfc(nc_item["name"]).strip()
        if "id" in nc_item:
            raw_id = nc_item.pop("id")
            if isinstance(raw_id, str):
                norm_id = _to_nfc(raw_id).strip()
                if norm_id and norm_id != norm_name and norm_id not in id_to_name:
                    id_to_name[norm_id] = norm_name

    if id_to_name:
        _replace_outline_character_refs(copied, id_to_name)

    from app.world.name_match import match_character_name

    char_by_id: dict[int, dict[str, Any]] = {}
    try:
        char_iter = [ch for ch in (characters if characters is not None else []) if isinstance(ch, dict)]
    except TypeError:
        char_iter = []

    for ch in char_iter:
        raw_cid = ch.get("id")
        if raw_cid is None or isinstance(raw_cid, bool):
            continue
        try:
            cid = int(raw_cid)
        except (TypeError, ValueError):
            continue
        char_by_id[cid] = ch

    warnings: list[dict[str, Any]] = []

    for nc_item in new_chars:
        if isinstance(nc_item, str):
            norm_name = _to_nfc(nc_item).strip()
        else:
            norm_name = _to_nfc(nc_item["name"]).strip()

        match_res = match_character_name(norm_name, char_iter)
        matched_cids = list(match_res.matched_ids)
        if match_res.status == "matched" and match_res.character_id is not None:
            cid = match_res.character_id
            c_ref = f"C-{cid}"
            current_name = _to_nfc(str(char_by_id[cid].get("name") or "")).strip()
            warnings.append(
                {
                    "code": "K13",
                    "name": norm_name,
                    "character_ids": matched_cids,
                    "message": (
                        f"Người mới '{norm_name}' có vẻ trùng {c_ref} {current_name} "
                        'đã có trong truyện; màn duyệt đã chọn sẵn "là người cũ" — xem lại trước khi duyệt.'
                    ),
                }
            )
        elif match_res.status == "ambiguous":
            joined_ids = ", ".join(f"C-{cid}" for cid in matched_cids)
            warnings.append(
                {
                    "code": "K13",
                    "name": norm_name,
                    "character_ids": matched_cids,
                    "message": (
                        f"Người mới '{norm_name}' trùng tên với nhiều nhân vật đã có "
                        f"({joined_ids}); nếu là người cũ thì chọn ở màn duyệt."
                    ),
                }
            )

    for scene in copied["scenes"]:
        scene["present"] = _dedupe_list_preserve_order(scene["present"])
        for beat in scene["beats"]:
            beat["actors"] = _dedupe_list_preserve_order(beat["actors"])
            for rev in beat["reveals"]:
                if isinstance(rev, dict) and isinstance(rev.get("to"), list):
                    rev["to"] = _dedupe_list_preserve_order(rev["to"])

    return copied, warnings


def _k14_errors(outline: Any) -> list[dict[str, str]]:
    """Kiểm tra luật K14 về nhịp mở / nhịp chốt trên từng nhịp của dàn ý."""
    if not isinstance(outline, dict):
        return []
    scenes = outline.get("scenes")
    if not isinstance(scenes, list):
        return []

    errors: list[dict[str, str]] = []
    for scene_idx, scene in enumerate(scenes, start=1):
        if not isinstance(scene, dict):
            continue
        beats = scene.get("beats")
        if not isinstance(beats, list):
            continue
        for beat_idx, beat in enumerate(beats, start=1):
            if not isinstance(beat, dict):
                continue
            mode = beat.get("mode")
            raw_outcome = beat.get("outcome")
            outcome_text = (
                _to_nfc(raw_outcome).strip() if isinstance(raw_outcome, str) else ""
            )

            if mode == "open":
                if outcome_text:
                    errors.append(
                        {
                            "code": "K14",
                            "message": (
                                f"Cảnh {scene_idx}, nhịp {beat_idx} là nhịp mở mà có kết quả (outcome); "
                                "nhịp mở để outcome null, hoặc đổi thành nhịp chốt."
                            ),
                        }
                    )
                reveals = beat.get("reveals")
                if isinstance(reveals, list) and len(reveals) > 0:
                    errors.append(
                        {
                            "code": "K14",
                            "message": (
                                f"Cảnh {scene_idx}, nhịp {beat_idx} là nhịp mở mà có reveals; "
                                "việc này chỉ ở nhịp chốt."
                            ),
                        }
                    )
                debt_actions = beat.get("debt_actions")
                if isinstance(debt_actions, list) and any(
                    isinstance(act, dict) and act.get("action") in ("partial", "payoff")
                    for act in debt_actions
                ):
                    errors.append(
                        {
                            "code": "K14",
                            "message": (
                                f"Cảnh {scene_idx}, nhịp {beat_idx} là nhịp mở mà có giải nợ; "
                                "việc này chỉ ở nhịp chốt."
                            ),
                        }
                    )
                threads = beat.get("threads")
                if isinstance(threads, list) and len(threads) > 0:
                    errors.append(
                        {
                            "code": "K14",
                            "message": (
                                f"Cảnh {scene_idx}, nhịp {beat_idx} là nhịp mở mà có đẩy tuyến; "
                                "việc này chỉ ở nhịp chốt."
                            ),
                        }
                    )
            elif mode == "fixed":
                if not outcome_text:
                    errors.append(
                        {
                            "code": "K14",
                            "message": (
                                f"Cảnh {scene_idx}, nhịp {beat_idx} là nhịp chốt mà chưa ghi kết quả (outcome)."
                            ),
                        }
                    )

    return errors


def check_outline(
    outline: Any,
    known_ids: Any,
) -> list[dict[str, str]]:
    """Kiểm dàn ý theo khuôn và các luật K5, K1, K2, K14; không bao giờ ném ngoại lệ."""
    shape_errors = _outline_shape_errors(outline)
    if shape_errors:
        return shape_errors

    try:
        known_set = {str(item) for item in known_ids} if known_ids is not None else set()
    except TypeError:
        known_set = set()

    k5_errors: list[dict[str, str]] = []
    k1_errors: list[dict[str, str]] = []
    k2_errors: list[dict[str, str]] = []

    scenes = outline["scenes"]
    if not (2 <= len(scenes) <= 4):
        k5_errors.append(
            {"code": "K5", "message": f"Chương phải có 2–4 cảnh, đang có {len(scenes)}."}
        )
    recall_queries = outline["recall_queries"]
    if len(recall_queries) > _MAX_RECALL_QUERIES:
        k5_errors.append(
            {
                "code": "K5",
                "message": (
                    f"Danh sách 'recall_queries' tối đa {_MAX_RECALL_QUERIES} mục, "
                    f"đang có {len(recall_queries)}."
                ),
            }
        )

    new_char_names = _extract_new_character_names(outline)
    new_fact_labels = {
        _to_nfc(nf["label"]).strip()
        for nf in outline["proposals"]["new_facts"]
        if isinstance(nf, dict)
        and isinstance(nf.get("label"), str)
        and _to_nfc(nf["label"]).strip()
    }

    def _is_valid_character(ref: str) -> bool:
        if ref.startswith("C-") and ref in known_set:
            return True
        return _to_nfc(ref).strip() in new_char_names

    def _is_valid_fact(ref: Any) -> bool:
        if not isinstance(ref, str):
            return False
        norm_ref = _to_nfc(ref).strip()
        if not norm_ref:
            return False
        if norm_ref.startswith("F-") and norm_ref in known_set:
            return True
        return norm_ref in new_fact_labels

    for scene_idx, scene in enumerate(scenes, start=1):
        beats = scene["beats"]
        if not (2 <= len(beats) <= 5):
            k5_errors.append(
                {
                    "code": "K5",
                    "message": f"Cảnh {scene_idx} phải có 2–5 nhịp, đang có {len(beats)}.",
                }
            )

        # K1 trên pov và present của cảnh
        pov_ref = scene["pov"]
        if not _is_valid_character(pov_ref):
            k1_errors.append(
                {
                    "code": "K1",
                    "message": (
                        f"Cảnh {scene_idx}: '{pov_ref}' ở pov không phải nhân vật có thật, "
                        f"cũng không phải tên đã khai ở proposals.new_characters."
                    ),
                }
            )
        for present_ref in scene["present"]:
            if not _is_valid_character(present_ref):
                k1_errors.append(
                    {
                        "code": "K1",
                        "message": (
                            f"Cảnh {scene_idx}: '{present_ref}' ở present không phải nhân vật có thật, "
                            f"cũng không phải tên đã khai ở proposals.new_characters."
                        ),
                    }
                )

        present_set = set(scene["present"])

        for beat_idx, beat in enumerate(beats, start=1):
            for actor_ref in beat["actors"]:
                if not _is_valid_character(actor_ref):
                    k1_errors.append(
                        {
                            "code": "K1",
                            "message": (
                                f"Cảnh {scene_idx}: '{actor_ref}' ở nhịp {beat_idx} actors "
                                f"không phải nhân vật có thật, cũng không phải tên đã khai ở proposals.new_characters."
                            ),
                        }
                    )
                if actor_ref not in present_set:
                    k2_errors.append(
                        {
                            "code": "K2",
                            "message": (
                                f"Cảnh {scene_idx}, nhịp {beat_idx}: '{actor_ref}' ở actors "
                                f"không có trong present của cảnh."
                            ),
                        }
                    )

            for thread_ref in beat["threads"]:
                if not (thread_ref.startswith("T-") and thread_ref in known_set):
                    k1_errors.append(
                        {
                            "code": "K1",
                            "message": f"Cảnh {scene_idx}, nhịp {beat_idx}: tuyến '{thread_ref}' không có thật.",
                        }
                    )

            for da in beat["debt_actions"]:
                debt_ref = da.get("debt_id")
                if not (
                    isinstance(debt_ref, str)
                    and debt_ref.startswith("D-")
                    and debt_ref in known_set
                ):
                    shown_debt = debt_ref if debt_ref is not None else ""
                    k1_errors.append(
                        {
                            "code": "K1",
                            "message": f"Cảnh {scene_idx}, nhịp {beat_idx}: nợ truyện '{shown_debt}' không có hoặc đã đóng.",
                        }
                    )

            for rev in beat["reveals"]:
                raw_fact_id = rev.get("fact_id")
                if not _is_valid_fact(raw_fact_id):
                    shown_fact = raw_fact_id if raw_fact_id is not None else ""
                    k1_errors.append(
                        {
                            "code": "K1",
                            "message": (
                                f"Cảnh {scene_idx}, nhịp {beat_idx}: sự thật '{shown_fact}' "
                                "không có thật, cũng không phải nhãn đã khai ở proposals.new_facts."
                            ),
                        }
                    )
                to_list = rev.get("to")
                if isinstance(to_list, list):
                    for char_ref in to_list:
                        if isinstance(char_ref, str) and char_ref not in present_set:
                            k2_errors.append(
                                {
                                    "code": "K2",
                                    "message": (
                                        f"Cảnh {scene_idx}, nhịp {beat_idx}: '{char_ref}' ở reveals.to "
                                        f"không có trong present của cảnh."
                                    ),
                                }
                            )

            for rel in beat["relies_on"]:
                raw_fact_id = rel.get("fact_id")
                if not _is_valid_fact(raw_fact_id):
                    shown_fact = raw_fact_id if raw_fact_id is not None else ""
                    k1_errors.append(
                        {
                            "code": "K1",
                            "message": (
                                f"Cảnh {scene_idx}, nhịp {beat_idx}: sự thật '{shown_fact}' "
                                "không có thật, cũng không phải nhãn đã khai ở proposals.new_facts."
                            ),
                        }
                    )
                char_ref = rel.get("character")
                if isinstance(char_ref, str) and char_ref not in present_set:
                    k2_errors.append(
                        {
                            "code": "K2",
                            "message": (
                                f"Cảnh {scene_idx}, nhịp {beat_idx}: '{char_ref}' ở relies_on.character "
                                f"không có trong present của cảnh."
                            ),
                        }
                    )

    k14_errors = _k14_errors(outline)
    return [*k5_errors, *k1_errors, *k2_errors, *k14_errors]


def check_outline_warnings(
    outline: Any,
    plot_density: str = "balanced",
) -> list[dict[str, str]]:
    """Kiểm tra các cảnh báo không chặn K6, K8, K12 cho dàn ý chương."""
    if not isinstance(outline, dict):
        return []

    warnings: list[dict[str, str]] = []
    scenes = outline.get("scenes")
    if isinstance(scenes, list):
        plot_total = 0
        plot_missing_because = 0
        non_plot_total = 0
        total_beats = 0

        for scene in scenes:
            if not isinstance(scene, dict):
                continue
            beats = scene.get("beats")
            if not isinstance(beats, list):
                continue
            for beat in beats:
                if not isinstance(beat, dict):
                    continue
                total_beats += 1
                raw_kind = beat.get("kind")
                kind = raw_kind if isinstance(raw_kind, str) and raw_kind else "plot"

                if kind == "plot":
                    plot_total += 1
                    ok_because, norm_because = _normalize_because_value(beat.get("because"))
                    if (
                        not ok_because
                        or not isinstance(norm_because, str)
                        or not _to_nfc(norm_because).strip()
                    ):
                        plot_missing_because += 1
                elif kind in _NON_PLOT_KIND_LABELS:
                    non_plot_total += 1

        if plot_total > 0 and plot_missing_because * 10 > plot_total * 3:
            warnings.append(
                {
                    "code": "K6",
                    "message": (
                        "Hơn 30% nhịp cốt truyện chưa ghi lý do (because): "
                        f"{plot_missing_because}/{plot_total} nhịp."
                    ),
                }
            )

        if total_beats > 0:
            pct = round(non_plot_total * 100 / total_beats)
            low, high, density_label = _PLOT_DENSITY_RANGES.get(
                plot_density, _PLOT_DENSITY_RANGES["balanced"]
            )
            if pct < low - 20 or pct > high + 20:
                warnings.append(
                    {
                        "code": "K8",
                        "message": (
                            f"Nhịp đời thường và nhân vật chiếm {pct}%, "
                            f'lệch xa khoảng {low}–{high}% của mật độ "{density_label}".'
                        ),
                    }
                )

    ends_on = outline.get("ends_on")
    if isinstance(ends_on, dict):
        ends_text = ends_on.get("text")
        if isinstance(ends_text, str):
            text_norm = _to_nfc(ends_text).lower()
            matched = [
                phrase
                for phrase in _SUMMARY_PHRASES
                if _has_whole_phrase(text_norm, phrase)
            ]
            if matched:
                joined = ", ".join(f'"{phrase}"' for phrase in matched)
                warnings.append(
                    {
                        "code": "K12",
                        "message": (
                            f"Kết chương có cụm kiểu tổng kết: {joined}. "
                            "Nên dừng ở một việc đang diễn ra; chương sau mở tiếp từ đó."
                        ),
                    }
                )

    return warnings


def _extract_new_fact_labels(outline: dict[str, Any]) -> set[str]:
    labels: set[str] = set()
    proposals = outline.get("proposals")
    if not isinstance(proposals, dict):
        return labels
    for nf in proposals.get("new_facts") or []:
        if isinstance(nf, dict) and isinstance(nf.get("label"), str):
            norm = _to_nfc(nf["label"]).strip()
            if norm:
                labels.add(norm)
    return labels


def _beat_changes_parallel_anchor(
    beat: dict[str, Any],
    anchor_kind: str,
    anchor_id: str,
    pov_ref: str,
) -> bool:
    raw_kind = beat.get("kind")
    beat_kind = raw_kind if isinstance(raw_kind, str) and raw_kind else "plot"
    if beat_kind != "plot":
        return False
    if anchor_kind == "debt":
        for da in beat.get("debt_actions") or []:
            if isinstance(da, dict) and _to_nfc(str(da.get("debt_id") or "")).strip() == anchor_id:
                return True
        return False
    if anchor_kind == "thread":
        for tid in beat.get("threads") or []:
            if _to_nfc(str(tid)).strip() == anchor_id:
                return True
        return False
    if anchor_kind == "fact":
        for rev in beat.get("reveals") or []:
            if isinstance(rev, dict) and _to_nfc(str(rev.get("fact_id") or "")).strip() == anchor_id:
                return True
        return False
    if anchor_kind == "goal":
        return any(
            _to_nfc(str(actor)).strip() == pov_ref
            for actor in (beat.get("actors") or [])
        )
    return False


def _evaluate_parallel_scenes_k10(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int,
    outline: dict[str, Any],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Kiểm K10 cho cảnh song song; trả về (errors, warnings)."""
    profile = get_setting_profile(connection, book_id)
    raw_main = profile.get("pov_character_id")
    if raw_main is None:
        return [], []

    main_id = int(raw_main)
    main_ref = f"C-{main_id}"
    preset = get_effective_preset(connection, book_id)
    limits = preset.get("parallel_scene_limits") or {}
    max_per_ch = int(limits.get("max_per_chapter", 1))
    min_gap = int(limits.get("min_gap_chapters", 5))

    open_debts = {
        f"D-{int(fs['id'])}"
        for fs in list_foreshadows(connection, book_id, include_deleted=False)
        if fs.get("status") in ("open", "partially")
    }
    open_threads = {
        f"T-{int(pt['id'])}"
        for pt in list_plot_threads(connection, book_id, include_deleted=False)
        if pt.get("status") in ("planned", "active")
    }
    reveal_facts = {
        f"F-{int(sf['id'])}"
        for sf in list_story_facts(connection, book_id, include_deleted=False)
        if int(sf.get("parallel_reader_reveal") or 0) == 1
    }
    goal_owner_by_ref = {
        f"G-{int(row[0])}": f"C-{int(row[1])}"
        for row in connection.execute(
            "SELECT cg.id, cg.character_id "
            "FROM character_goal cg "
            "JOIN character c ON c.id = cg.character_id "
            "WHERE c.book_id = ? AND c.deleted = 0 AND cg.status = 'active'",
            (book_id,),
        ).fetchall()
    }

    scenes = outline.get("scenes") or []
    ordered_scenes = [
        sc
        for _, sc in sorted(
            enumerate(scenes),
            key=lambda pair: (int(pair[1]["scene_index"]), pair[0]),
        )
    ]

    k10_errors: list[dict[str, str]] = []
    k10_warnings: list[dict[str, str]] = []
    parallel_entries: list[dict[str, Any]] = []

    for pos, scene in enumerate(ordered_scenes):
        sc_num = int(scene["scene_index"])
        pov_ref = _to_nfc(str(scene["pov"])).strip()
        present_refs = [_to_nfc(str(p)).strip() for p in scene["present"]]
        anchor = scene.get("anchor")

        if pov_ref == main_ref:
            if anchor is not None:
                k10_errors.append(
                    {
                        "code": "K10",
                        "message": f"Cảnh {sc_num}: anchor chỉ dùng cho cảnh song song.",
                    }
                )
            continue

        if main_ref in present_refs:
            k10_errors.append(
                {
                    "code": "K10",
                    "message": (
                        f"Cảnh {sc_num}: người điểm nhìn khác người điểm nhìn chính "
                        "khi người điểm nhìn chính có mặt trong cảnh (điểm nhìn chỉ đổi ở cảnh song song)."
                    ),
                }
            )
            continue

        parallel_entries.append({"pos": pos, "sc_num": sc_num, "scene": scene})

        # (a) Kiểm anchor có thật và đang mở
        anchor_valid = False
        a_kind = ""
        a_id = ""
        if anchor is None:
            k10_errors.append(
                {
                    "code": "K10",
                    "message": f"Cảnh {sc_num}: cảnh song song thiếu mục neo (anchor).",
                }
            )
        else:
            a_kind = str(anchor["kind"])
            a_id = _to_nfc(str(anchor["id"])).strip()
            if a_kind == "debt":
                anchor_valid = a_id in open_debts
                if not anchor_valid:
                    k10_errors.append(
                        {
                            "code": "K10",
                            "message": (
                                f"Cảnh {sc_num}: mục neo nợ truyện '{a_id}' "
                                "không có thật hoặc không còn mở."
                            ),
                        }
                    )
            elif a_kind == "thread":
                anchor_valid = a_id in open_threads
                if not anchor_valid:
                    k10_errors.append(
                        {
                            "code": "K10",
                            "message": (
                                f"Cảnh {sc_num}: mục neo tuyến truyện '{a_id}' "
                                "không có thật hoặc không còn mở."
                            ),
                        }
                    )
            elif a_kind == "goal":
                anchor_valid = goal_owner_by_ref.get(a_id) == pov_ref
                if not anchor_valid:
                    k10_errors.append(
                        {
                            "code": "K10",
                            "message": (
                                f"Cảnh {sc_num}: mục neo mục tiêu '{a_id}' "
                                f"không phải mục tiêu đang mở của người điểm nhìn {pov_ref}."
                            ),
                        }
                    )
            elif a_kind == "fact":
                anchor_valid = a_id in reveal_facts
                if not anchor_valid:
                    k10_errors.append(
                        {
                            "code": "K10",
                            "message": (
                                f"Cảnh {sc_num}: mục neo sự thật '{a_id}' "
                                "không có thật hoặc chưa bật cờ cho người đọc biết trước."
                            ),
                        }
                    )

        # (b) Có ít nhất một nhịp plot đổi mục neo
        if anchor_valid:
            beats = scene.get("beats") or []
            if not any(
                isinstance(beat, dict)
                and _beat_changes_parallel_anchor(beat, a_kind, a_id, pov_ref)
                for beat in beats
            ):
                k10_errors.append(
                    {
                        "code": "K10",
                        "message": (
                            f"Cảnh {sc_num}: cảnh song song không có nhịp cốt truyện (plot) "
                            f"nào làm đổi mục neo {a_id}."
                        ),
                    }
                )

        # (d) Cảnh song song phải đứng cuối chương
        if pos != len(ordered_scenes) - 1:
            k10_errors.append(
                {
                    "code": "K10",
                    "message": f"Cảnh {sc_num}: cảnh song song phải đứng cuối chương.",
                }
            )

        # (e) day_offset không muộn hơn cảnh liền trước nó (cảnh mạch chính cuối)
        prev_main_scene = None
        for prev_pos in range(pos - 1, -1, -1):
            cand = ordered_scenes[prev_pos]
            cand_pov = _to_nfc(str(cand["pov"])).strip()
            cand_present = [_to_nfc(str(p)).strip() for p in cand["present"]]
            if not is_parallel_scene(main_ref, cand_pov, cand_present):
                prev_main_scene = cand
                break
        if prev_main_scene is not None:
            sc_day_offset = int(scene["day_offset"])
            prev_day_offset = int(prev_main_scene["day_offset"])
            if sc_day_offset > prev_day_offset:
                k10_errors.append(
                    {
                        "code": "K10",
                        "message": (
                            f"Cảnh {sc_num}: day_offset của cảnh song song ({sc_day_offset}) "
                            f"muộn hơn cảnh trước ({prev_day_offset})."
                        ),
                    }
                )

    if parallel_entries:
        # (c) Vượt số cảnh song song tối đa mỗi chương
        if len(parallel_entries) > max_per_ch:
            k10_errors.append(
                {
                    "code": "K10",
                    "message": (
                        f"Cảnh {parallel_entries[-1]['sc_num']}: chương có {len(parallel_entries)} "
                        f"cảnh song song, vượt mức tối đa {max_per_ch} cảnh mỗi chương."
                    ),
                }
            )

        # (f) Khoảng cách tối thiểu giữa hai chương có cảnh song song (chỉ cảnh báo)
        last_par = last_parallel_chapter_number(connection, book_id, chapter_number)
        if last_par is not None:
            gap = chapter_number - int(last_par)
            if gap < min_gap:
                gap_msg = (
                    f"Cảnh {parallel_entries[0]['sc_num']}: cách chương {last_par} có cảnh song song "
                    f"mới {gap} chương, chưa đủ khoảng cách tối thiểu {min_gap} chương."
                )
                k10_warnings.append({"code": "K10", "message": gap_msg})

    return k10_errors, k10_warnings


def _evaluate_parallel_scenes_k11(
    connection: sqlite3.Connection,
    book_id: int,
    outline: dict[str, Any],
) -> list[dict[str, str]]:
    """Cảnh báo K11: cảnh song song có quá nửa số nhịp xoay quanh người điểm nhìn chính."""
    profile = get_setting_profile(connection, book_id)
    raw_main = profile.get("pov_character_id")
    if raw_main is None:
        return []

    main_id = int(raw_main)
    main_ref = f"C-{main_id}"

    chars = list_characters(connection, book_id, include_deleted=False)
    main_char = next((c for c in chars if int(c["id"]) == main_id), None)
    raw_terms: list[str] = []
    if main_char is not None:
        raw_name = main_char.get("name")
        if isinstance(raw_name, str) and _to_nfc(raw_name).strip():
            raw_terms.append(_to_nfc(raw_name).strip().lower())
        raw_aliases = main_char.get("aliases") or []
        if isinstance(raw_aliases, str):
            try:
                raw_aliases = json.loads(raw_aliases)
            except json.JSONDecodeError:
                raw_aliases = []
        if isinstance(raw_aliases, list):
            for al in raw_aliases:
                if isinstance(al, str) and _to_nfc(al).strip():
                    raw_terms.append(_to_nfc(al).strip().lower())

    unique_terms = sorted(set(raw_terms), key=len, reverse=True)
    term_patterns = [
        re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.UNICODE)
        for term in unique_terms
    ]

    def _mentions_main(text_val: Any) -> bool:
        if not isinstance(text_val, str) or not text_val.strip():
            return False
        norm = _to_nfc(text_val).lower()
        return any(pat.search(norm) is not None for pat in term_patterns)

    warnings: list[dict[str, str]] = []
    for s_idx, scene in enumerate(outline.get("scenes") or [], start=1):
        if not isinstance(scene, dict):
            continue
        if not is_parallel_scene(main_ref, scene.get("pov"), scene.get("present") or []):
            continue
        raw_sc_idx = scene.get("scene_index")
        sc_num = (
            raw_sc_idx
            if isinstance(raw_sc_idx, int) and not isinstance(raw_sc_idx, bool)
            else s_idx
        )
        beats = [b for b in (scene.get("beats") or []) if isinstance(b, dict)]
        if not beats:
            continue
        hit_count = 0
        for beat in beats:
            actors = [
                _to_nfc(str(a)).strip()
                for a in (beat.get("actors") or [])
                if isinstance(a, str)
            ]
            has_main = main_ref in actors
            if not has_main:
                texts_to_check: list[Any] = [
                    beat.get("setup"),
                    beat.get("outcome"),
                    beat.get("aim"),
                ]
                for w in beat.get("wants") or []:
                    if isinstance(w, dict):
                        texts_to_check.append(w.get("want"))
                has_main = any(_mentions_main(t) for t in texts_to_check)
            if has_main:
                hit_count += 1
        if hit_count * 2 > len(beats):
            warnings.append(
                {
                    "code": "K11",
                    "message": (
                        f"Cảnh {sc_num}: cảnh song song có {hit_count}/{len(beats)} "
                        "nhịp xoay quanh người điểm nhìn chính."
                    ),
                }
            )
    return warnings


def _check_outline_ledger(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: Any,
) -> list[dict[str, str]]:
    """Kiểm K3 (giải nợ chưa mở cổng / chưa nuôi đủ) và K4 (dựa vào sự thật chưa biết); không ném lỗi."""
    if _outline_shape_errors(outline):
        return []
    chap_row = connection.execute(
        "SELECT id, book_id, number FROM chapter WHERE id = ? AND deleted = 0",
        (chapter_id,),
    ).fetchone()
    if chap_row is None:
        return []

    book_id = int(chap_row["book_id"])
    chapter_number = int(chap_row["number"])
    errors: list[dict[str, str]] = []

    health = get_foreshadow_health(
        connection, book_id, chapter_number=max(1, chapter_number)
    )
    locked_by_ref = {
        f"D-{int(it['foreshadow_id'])}": it
        for it in (health.get("items") or [])
        if it.get("cell") == "locked"
    }

    facts_by_ref = {
        f"F-{int(sf['id'])}": sf for sf in list_story_facts(connection, book_id)
    }
    valid_chars = {
        f"C-{int(c['id'])}" for c in list_characters(connection, book_id)
    } | _extract_new_character_names(outline)
    new_fact_labels = _extract_new_fact_labels(outline)
    scene_days = _resolve_scene_days(connection, book_id, chapter_number, outline)
    revealed_before: set[tuple[str, str]] = set()

    for scene_idx, scene in enumerate(outline["scenes"], start=1):
        scene_day = (
            scene_days[scene_idx - 1][1]
            if scene_idx - 1 < len(scene_days)
            else None
        )
        for beat_idx, beat in enumerate(scene["beats"], start=1):
            for da in beat["debt_actions"]:
                debt_ref = da.get("debt_id")
                action = da.get("action")
                if (
                    isinstance(debt_ref, str)
                    and debt_ref in locked_by_ref
                    and action in ("partial", "payoff")
                ):
                    it = locked_by_ref[debt_ref]
                    errors.append(
                        {
                            "code": "K3",
                            "message": (
                                f'Cảnh {scene_idx}, nhịp {beat_idx}: nợ truyện D-{int(it["foreshadow_id"])} '
                                f'"{it["label"]}" chưa được giải (chưa tới cổng hoặc chưa nuôi đủ), '
                                "chỉ được hint hoặc mention."
                            ),
                        }
                    )

            for rel in beat["relies_on"]:
                raw_char = rel.get("character")
                raw_fact = rel.get("fact_id")
                if not isinstance(raw_char, str) or not isinstance(raw_fact, str):
                    continue
                char_ref = _to_nfc(raw_char).strip()
                fact_ref = _to_nfc(raw_fact).strip()
                if char_ref not in valid_chars:
                    continue

                if fact_ref in facts_by_ref:
                    sf = facts_by_ref[fact_ref]
                    fact_label = _to_nfc(str(sf.get("label") or "")).strip()
                    known_ok = bool(sf.get("common_knowledge"))
                    if not known_ok:
                        for k_row in sf.get("knowledge") or []:
                            if f"C-{int(k_row['character_id'])}" != char_ref:
                                continue
                            if k_row.get("status") not in (
                                "knows",
                                "suspects",
                                "believes_false",
                            ):
                                continue
                            since_day = k_row.get("since_day")
                            if (
                                since_day is None
                                or scene_day is None
                                or int(since_day) <= int(scene_day)
                            ):
                                known_ok = True
                                break
                    if not known_ok and (char_ref, fact_ref) not in revealed_before:
                        errors.append(
                            {
                                "code": "K4",
                                "message": (
                                    f'Cảnh {scene_idx}, nhịp {beat_idx}: {char_ref} dựa vào sự thật '
                                    f'{fact_ref} "{fact_label}" mà chưa biết '
                                    "(bảng ai biết chưa có tới ngày của cảnh, cũng chưa nhịp nào trước lộ cho người này)."
                                ),
                            }
                        )
                elif fact_ref in new_fact_labels:
                    if (char_ref, fact_ref) not in revealed_before:
                        errors.append(
                            {
                                "code": "K4",
                                "message": (
                                    f'Cảnh {scene_idx}, nhịp {beat_idx}: {char_ref} dựa vào sự thật '
                                    f'{fact_ref} "{fact_ref}" mà chưa biết '
                                    "(bảng ai biết chưa có tới ngày của cảnh, cũng chưa nhịp nào trước lộ cho người này)."
                                ),
                            }
                        )

            for rev in beat["reveals"]:
                raw_rev_fact = rev.get("fact_id")
                if not isinstance(raw_rev_fact, str):
                    continue
                rev_fact = _to_nfc(raw_rev_fact).strip()
                if not rev_fact:
                    continue
                for raw_to in rev.get("to") or []:
                    if isinstance(raw_to, str):
                        norm_to = _to_nfc(raw_to).strip()
                        if norm_to:
                            revealed_before.add((norm_to, rev_fact))

    k10_errors, _ = _evaluate_parallel_scenes_k10(
        connection,
        book_id,
        chapter_number,
        outline,
    )
    errors.extend(k10_errors)

    return errors


def _untouched_consequences(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: Any,
) -> list[dict[str, Any]]:
    """Liệt kê nợ hậu quả tới hạn hoặc lâu chưa nhắc của người có mặt nhưng không nhịp nào chạm."""
    if not isinstance(outline, dict) or not isinstance(outline.get("scenes"), list):
        return []
    chap_row = connection.execute(
        "SELECT id, book_id, number FROM chapter WHERE id = ? AND deleted = 0",
        (chapter_id,),
    ).fetchone()
    if chap_row is None:
        return []

    book_id = int(chap_row["book_id"])
    chapter_number = int(chap_row["number"])

    touched_debts: set[str] = set()
    first_scene_by_char: dict[str, int] = {}
    for s_idx, scene in enumerate(outline["scenes"], start=1):
        if not isinstance(scene, dict):
            continue
        raw_sc_idx = scene.get("scene_index")
        sc_num = (
            raw_sc_idx
            if isinstance(raw_sc_idx, int) and not isinstance(raw_sc_idx, bool)
            else s_idx
        )
        for p_ref in scene.get("present") or []:
            if isinstance(p_ref, str):
                norm_p = _to_nfc(p_ref).strip()
                if norm_p and norm_p not in first_scene_by_char:
                    first_scene_by_char[norm_p] = sc_num
        for beat in scene.get("beats") or []:
            if not isinstance(beat, dict):
                continue
            for da in beat.get("debt_actions") or []:
                if isinstance(da, dict) and isinstance(da.get("debt_id"), str):
                    norm_d = _to_nfc(da["debt_id"]).strip()
                    if norm_d:
                        touched_debts.add(norm_d)

    health = get_foreshadow_health(
        connection, book_id, chapter_number=max(1, chapter_number)
    )
    health_by_id = {
        int(it["foreshadow_id"]): it for it in (health.get("items") or [])
    }
    char_by_id = {int(c["id"]): c for c in list_characters(connection, book_id)}

    result: list[dict[str, Any]] = []
    for fs in list_foreshadows(connection, book_id):
        if fs.get("kind") != "consequence":
            continue
        if fs.get("status") not in ("open", "partially"):
            continue
        raw_holder = fs.get("holder_character_id")
        if raw_holder is None:
            continue
        holder_cid = int(raw_holder)
        if holder_cid not in char_by_id:
            continue
        fs_id = int(fs["id"])
        it = health_by_id.get(fs_id)
        if it is None:
            continue
        if it.get("cell") != "due" and not it.get("stale"):
            continue
        holder_ref = f"C-{holder_cid}"
        if holder_ref not in first_scene_by_char:
            continue
        if f"D-{fs_id}" in touched_debts:
            continue
        result.append(
            {
                "foreshadow_id": fs_id,
                "label": _to_nfc(str(it["label"])).strip(),
                "holder_character_id": holder_cid,
                "holder_name": char_by_id[holder_cid]["name"],
                "scene_index": first_scene_by_char[holder_ref],
            }
        )
    return result


def _outline_ledger_warnings(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: Any,
) -> list[dict[str, str]]:
    """Cảnh báo K3 (thiếu/sai cách gieo hoặc giải) và K7 (hậu quả tới hạn chưa chạm)."""
    if not isinstance(outline, dict):
        return []

    warnings: list[dict[str, str]] = []
    scenes = outline.get("scenes")
    if isinstance(scenes, list):
        for s_idx, scene in enumerate(scenes, start=1):
            if not isinstance(scene, dict):
                continue
            raw_sc_idx = scene.get("scene_index")
            scene_num = (
                raw_sc_idx
                if isinstance(raw_sc_idx, int) and not isinstance(raw_sc_idx, bool)
                else s_idx
            )
            beats = scene.get("beats")
            if not isinstance(beats, list):
                continue
            for b_idx, beat in enumerate(beats, start=1):
                if not isinstance(beat, dict):
                    continue
                for da in beat.get("debt_actions") or []:
                    if not isinstance(da, dict):
                        continue
                    raw_debt_id = da.get("debt_id")
                    debt_id = (
                        _to_nfc(raw_debt_id).strip()
                        if isinstance(raw_debt_id, str)
                        else ""
                    )
                    raw_action = da.get("action")
                    action = (
                        _to_nfc(raw_action).strip()
                        if isinstance(raw_action, str)
                        else ""
                    )
                    raw_mode = da.get("mode")
                    mode = (
                        _to_nfc(raw_mode).strip()
                        if isinstance(raw_mode, str)
                        else ""
                    )
                    if action in ("hint", "mention"):
                        if not mode:
                            warnings.append(
                                {
                                    "code": "K3",
                                    "message": (
                                        f"Cảnh {scene_num}, nhịp {b_idx}: chưa ghi cách gieo (mode) "
                                        f"cho nợ truyện {debt_id}."
                                    ),
                                }
                            )
                        elif mode not in VALID_PLANT_MODES:
                            warnings.append(
                                {
                                    "code": "K3",
                                    "message": (
                                        f"Cảnh {scene_num}, nhịp {b_idx}: cách gieo '{mode}' "
                                        f"của nợ truyện {debt_id} không có trong danh sách."
                                    ),
                                }
                            )
                    elif action in ("partial", "payoff"):
                        if not mode:
                            warnings.append(
                                {
                                    "code": "K3",
                                    "message": (
                                        f"Cảnh {scene_num}, nhịp {b_idx}: chưa ghi cách giải (mode) "
                                        f"cho nợ truyện {debt_id}."
                                    ),
                                }
                            )
                        elif mode not in VALID_PAYOFF_MODES:
                            warnings.append(
                                {
                                    "code": "K3",
                                    "message": (
                                        f"Cảnh {scene_num}, nhịp {b_idx}: cách giải '{mode}' "
                                        f"của nợ truyện {debt_id} không có trong danh sách."
                                    ),
                                }
                            )

    for uc in _untouched_consequences(connection, chapter_id, outline):
        warnings.append(
            {
                "code": "K7",
                "message": (
                    f'Hậu quả "{uc["label"]}" của {uc["holder_name"]} (D-{uc["foreshadow_id"]}) '
                    "đã tới hạn hoặc lâu chưa nhắc mà không nhịp nào chạm; app sẽ dặn bản giao cho thấy nó."
                ),
            }
        )

    if not _outline_shape_errors(outline):
        chap_row = connection.execute(
            "SELECT id, book_id, number FROM chapter WHERE id = ? AND deleted = 0",
            (chapter_id,),
        ).fetchone()
        if chap_row is not None:
            book_id = int(chap_row["book_id"])
            chapter_number = int(chap_row["number"])
            _, k10_warnings = _evaluate_parallel_scenes_k10(
                connection,
                book_id,
                chapter_number,
                outline,
            )
            warnings.extend(k10_warnings)
            warnings.extend(_evaluate_parallel_scenes_k11(connection, book_id, outline))

    return warnings


def _extract_brief_beat_hows_and_end(
    brief: Any,
) -> tuple[dict[tuple[int, int], str], str]:
    """Rút bản đồ (scene_index, beat) -> how và ends_on từ bản giao nếu có."""
    how_map: dict[tuple[int, int], str] = {}
    brief_ends_on = ""
    if not isinstance(brief, dict):
        return how_map, brief_ends_on

    raw_ends_on = brief.get("ends_on")
    if isinstance(raw_ends_on, str):
        trimmed_end = _to_nfc(raw_ends_on).strip()
        if trimmed_end:
            brief_ends_on = trimmed_end

    raw_scenes = brief.get("scenes")
    if isinstance(raw_scenes, list):
        for sc in raw_scenes:
            if not isinstance(sc, dict):
                continue
            sc_idx = sc.get("scene_index")
            if isinstance(sc_idx, bool) or not isinstance(sc_idx, int):
                continue
            beats_plan = sc.get("beats_plan")
            if not isinstance(beats_plan, list):
                continue
            for bp in beats_plan:
                if not isinstance(bp, dict):
                    continue
                beat_num = bp.get("beat")
                raw_how = bp.get("how")
                if (
                    not isinstance(beat_num, bool)
                    and isinstance(beat_num, int)
                    and isinstance(raw_how, str)
                ):
                    how_text = _to_nfc(raw_how).strip()
                    if how_text:
                        how_map[(sc_idx, beat_num)] = how_text

    return how_map, brief_ends_on


def render_outline_text(
    outline: dict[str, Any],
    chapter_number: int,
    brief: dict[str, Any] | None = None,
) -> str:
    """Chuyển dàn ý JSON thành văn bản cho vai viết (bỏ id, nhãn hoàn cảnh, actors, wants)."""
    how_by_scene_beat, brief_ends_on = _extract_brief_beat_hows_and_end(brief)
    lines: list[str] = [f"DÀN Ý CHƯƠNG {chapter_number}"]
    raw_scenes = outline.get("scenes") if isinstance(outline, dict) else []
    if not isinstance(raw_scenes, list):
        raw_scenes = []

    for s_idx, scene in enumerate(raw_scenes, start=1):
        if not isinstance(scene, dict):
            continue
        raw_scene_idx = scene.get("scene_index")
        scene_num = (
            raw_scene_idx
            if isinstance(raw_scene_idx, int) and not isinstance(raw_scene_idx, bool)
            else s_idx
        )
        tod_val = scene.get("time_of_day", "")
        tod_label = _TIME_OF_DAY_LABELS.get(tod_val, str(tod_val))
        flashback_part = (
            "; hồi tưởng" if scene.get("flashback_day") is not None else ""
        )
        location = scene.get("location", "")
        purpose = scene.get("purpose", "")
        lines.append(
            f"CẢNH {scene_num} — {location}, {tod_label}{flashback_part}. "
            f"Để: {purpose}"
        )
        raw_beats = scene.get("beats")
        if not isinstance(raw_beats, list):
            continue
        for beat_idx, beat in enumerate(raw_beats, start=1):
            if not isinstance(beat, dict):
                continue
            raw_kind = beat.get("kind")
            kind_label = (
                _NON_PLOT_KIND_LABELS.get(raw_kind, "cốt truyện")
                if isinstance(raw_kind, str)
                else "cốt truyện"
            )
            raw_setup = beat.get("setup")
            setup_text = raw_setup if isinstance(raw_setup, str) else ""
            beat_line = f"  Nhịp {beat_idx} ({kind_label}): {setup_text}"

            if beat.get("mode") == "fixed":
                raw_outcome = beat.get("outcome")
                if isinstance(raw_outcome, str) and raw_outcome.strip():
                    beat_line += f" Kết quả: {raw_outcome.strip()}"

            how_text = how_by_scene_beat.get((scene_num, beat_idx), "")
            if how_text:
                beat_line += f" Diễn biến: {how_text}"
            else:
                raw_aim = beat.get("aim")
                if isinstance(raw_aim, str) and raw_aim.strip():
                    beat_line += f" Để: {raw_aim.strip()}"

            ok_because, norm_because = _normalize_because_value(beat.get("because"))
            if ok_because and isinstance(norm_because, str) and norm_because.strip():
                beat_line += f" Vì: {norm_because.strip()}"

            lines.append(beat_line)

    ends_on = outline.get("ends_on") if isinstance(outline, dict) else None
    if not isinstance(ends_on, dict):
        ends_on = {}
    ends_kind = ends_on.get("kind", "")
    ends_text = brief_ends_on if brief_ends_on else ends_on.get("text", "")
    lines.append(f"Kết chương: {ends_kind} — {ends_text}")
    return _to_nfc("\n".join(lines))


def build_outline_input(
    outline: dict[str, Any],
    chapter_number: int,
) -> dict[str, Any]:
    """Dựng đầu vào outline chuẩn cho build_context_pack(role='draft')."""
    pair_set: set[tuple[int, int]] = set()

    for scene in outline["scenes"]:
        for beat in scene["beats"]:
            char_ids_in_beat: set[int] = set()
            for actor in beat.get("actors") or []:
                match = _CHAR_ID_RE.fullmatch(str(actor))
                if match is not None:
                    char_ids_in_beat.add(int(match.group(1)))
            for cid_a, cid_b in combinations(sorted(char_ids_in_beat), 2):
                pair_set.add((cid_a, cid_b))

    return {
        "text": render_outline_text(outline, chapter_number),
        "speaking_pairs": [[a, b] for a, b in sorted(pair_set)],
    }


def _parse_proposed_threads(raw_threads: Any) -> list[dict[str, str]]:
    """Đọc danh sách tuyến mới từ proposals.new_threads một cách dễ dãi."""
    if not isinstance(raw_threads, list):
        return []
    result: list[dict[str, str]] = []
    for item in raw_threads:
        if isinstance(item, str):
            title = _to_nfc(item).strip()
            if not title:
                continue
            result.append(
                {
                    "title": title,
                    "question": "",
                    "level": "sub",
                    "stakes": "medium",
                }
            )
        elif isinstance(item, dict):
            raw_title = item.get("title")
            if not isinstance(raw_title, str):
                continue
            title = _to_nfc(raw_title).strip()
            if not title:
                continue
            raw_q = item.get("question")
            question = _to_nfc(raw_q).strip() if isinstance(raw_q, str) else ""
            level = "main" if item.get("level") == "main" else "sub"
            raw_stakes = item.get("stakes")
            stakes = (
                raw_stakes if raw_stakes in ("low", "medium", "high") else "medium"
            )
            result.append(
                {
                    "title": title,
                    "question": question,
                    "level": level,
                    "stakes": stakes,
                }
            )
    return result


def _parse_proposed_debts(
    raw_debts: Any,
    active_char_ids: set[int],
) -> list[dict[str, Any]]:
    """Đọc danh sách nợ mới từ proposals.new_debts một cách dễ dãi."""
    if not isinstance(raw_debts, list):
        return []
    result: list[dict[str, Any]] = []
    for item in raw_debts:
        if isinstance(item, str):
            text = _to_nfc(item).strip()
            if not text:
                continue
            result.append(
                {
                    "label": text,
                    "content": text,
                    "kind": "setup",
                    "weight": "minor",
                    "long_running": False,
                    "holder_character_id": None,
                }
            )
        elif isinstance(item, dict):
            raw_lbl = item.get("label")
            raw_cnt = item.get("content")
            lbl = _to_nfc(raw_lbl).strip() if isinstance(raw_lbl, str) else ""
            cnt = _to_nfc(raw_cnt).strip() if isinstance(raw_cnt, str) else ""
            if not lbl and not cnt:
                continue
            label = lbl or cnt
            content = cnt or lbl
            raw_kind = item.get("kind")
            kind = (
                raw_kind
                if raw_kind in ("setup", "question", "consequence")
                else "setup"
            )
            weight = "major" if item.get("weight") == "major" else "minor"
            long_running = item.get("long_running") is True
            holder_cid: int | None = None
            raw_holder = item.get("holder")
            if isinstance(raw_holder, str):
                match = _CHAR_ID_RE.match(_to_nfc(raw_holder).strip())
                if match is not None:
                    cid = int(match.group(1))
                    if cid in active_char_ids:
                        holder_cid = cid
            result.append(
                {
                    "label": label,
                    "content": content,
                    "kind": kind,
                    "weight": weight,
                    "long_running": long_running,
                    "holder_character_id": holder_cid,
                }
            )
    return result


def _parse_proposed_facts(raw_facts: Any) -> list[dict[str, str]]:
    """Đọc danh sách sự thật mới từ proposals.new_facts."""
    if not isinstance(raw_facts, list):
        return []
    result: list[dict[str, str]] = []
    for item in raw_facts:
        if not isinstance(item, dict):
            continue
        raw_lbl = item.get("label")
        raw_cnt = item.get("content")
        lbl = _to_nfc(raw_lbl).strip() if isinstance(raw_lbl, str) else ""
        cnt = _to_nfc(raw_cnt).strip() if isinstance(raw_cnt, str) else ""
        if lbl and cnt:
            result.append({"label": lbl, "content": cnt})
    return result


def get_chapter_plan(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> dict[str, Any] | None:
    """Đọc kế hoạch chương đã duyệt; chương không có -> LookupError, chưa duyệt -> None."""
    if isinstance(chapter_id, bool) or not isinstance(chapter_id, int):
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    if get_chapter(connection, chapter_id) is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    row = connection.execute(
        "SELECT id, chapter_id, outline_json, brief_json, brief_text, approved_at, created_at "
        "FROM chapter_plan WHERE chapter_id = ?",
        (chapter_id,),
    ).fetchone()
    if row is None:
        return None
    raw_brief_json = row["brief_json"]
    return {
        "id": int(row["id"]),
        "chapter_id": int(row["chapter_id"]),
        "outline_json": json.loads(row["outline_json"]),
        "brief_json": json.loads(raw_brief_json) if raw_brief_json is not None else None,
        "brief_text": row["brief_text"],
        "approved_at": row["approved_at"],
        "created_at": row["created_at"],
    }


def _run_outline_step(
    connection: sqlite3.Connection,
    run: dict[str, Any],
    outline: Any,
    config: dict[str, Any] | None,
    transport: httpx.BaseTransport | None,
) -> None:
    del outline
    chapter_id = int(run["chapter_id"])
    book_id = int(run["book_id"])

    preset = get_effective_preset(connection, book_id)
    prompt_text, v1 = load_prompt_file("outline.md")
    _, v3 = load_prompt_file("setting_clauses.toml")
    card_schema = load_character_card_schema()

    header = build_role_prompt("outline", [prompt_text], preset)
    total = int(preset["context_budget_chars"]["outline"])
    pack_budget = max(1, total - len(header) - 2)

    from app.pipeline.action_lock import (
        STALE_INPUT_RUN_MESSAGE,
        StaleInputError,
        compute_input_hash,
    )

    pack = build_context_pack(
        connection,
        chapter_id,
        "outline",
        budget_chars=pack_budget,
        direction=run["direction"],
    )
    prompt = build_role_prompt("outline", [prompt_text, pack["text"]], preset)
    initial_input_hash = compute_input_hash(prompt)
    over_budget = bool(pack.get("over_budget")) or len(prompt) > total

    characters = list_characters(connection, book_id)
    char_ids = {f"C-{int(c['id'])}" for c in characters}
    thread_ids = {
        f"T-{int(pt['id'])}"
        for pt in list_plot_threads(connection, book_id)
        if pt.get("status") in ("planned", "active")
    }
    debt_ids = {
        f"D-{int(fs['id'])}"
        for fs in list_foreshadows(connection, book_id)
        if fs.get("status") in ("open", "partially")
    }
    fact_ids = {
        f"F-{int(sf['id'])}" for sf in list_story_facts(connection, book_id)
    }
    known_ids = char_ids | thread_ids | debt_ids | fact_ids

    def _check_outline_with_ledger(data: Any) -> list[dict[str, str]]:
        norm_data, _ = normalize_outline_characters(data, characters)
        errs = check_outline(
            norm_data,
            known_ids,
        )
        if errs:
            return errs
        return _check_outline_ledger(
            connection,
            chapter_id,
            norm_data,
        )

    pack_text = str(pack.get("text") or "")
    outline_log_blocks: list[dict[str, Any]] = [
        {
            "group": "outline_header",
            "label": "Lời dặn vai",
            "stability": "book",
            "droppable": False,
            "chars": len(header),
            "status": "sent",
            "reason": None,
        }
    ]
    if pack_text:
        pack_sections = list(pack.get("sections") or [])
        any_truncated = any(bool(s.get("truncated")) for s in pack_sections)
        dropped_sec_items = [
            {"section": s.get("section"), "dropped_items": s.get("dropped_items")}
            for s in pack_sections
            if int(s.get("dropped_items") or 0) > 0
        ]
        outline_log_blocks.append(
            {
                "group": "outline_section",
                "label": "Gói ngữ cảnh dàn ý",
                "stability": "chapter",
                "droppable": True,
                "chars": len(pack_text),
                "status": "trimmed" if any_truncated else "sent",
                "reason": ("vượt trần, bớt mục ưu tiên" if any_truncated else None),
            }
        )
    else:
        dropped_sec_items = []

    lore_entries = _list_scene_lore_entries(connection, book_id)
    index_section = next(s for s in pack["sections"] if s["section"] == "lore_index")
    n_index_sent = len(lore_entries) - int(index_section["dropped_items"])
    sent_lore_ids = {f"L-{int(e['id'])}" for e in lore_entries[:n_index_sent]}

    outline_packet_log: dict[str, Any] = {
        "role": "outline",
        "message_count": 1,
        "system_chars": 0,
        "user_chars": len(prompt),
        "total_sent_chars": len(prompt),
        "blocks": outline_log_blocks,
        "reference_count": 0,
        "dropped_items": dropped_sec_items,
        "lore_index": [
            {
                "lore_id": f"L-{int(e['id'])}",
                "title": e["title"],
                "status": "sent" if idx < n_index_sent else "dropped",
            }
            for idx, e in enumerate(lore_entries)
        ],
    }

    res = call_role_json(
        connection,
        "outline",
        prompt,
        preset,
        check=_check_outline_with_ledger,
        retry_prompt=_OUTLINE_RETRY_PROMPT,
        writing_run_id=int(run["id"]),
        prompt_version={
            "outline.md": v1,
            "setting_clauses.toml": v3,
            "character_card.toml": int(card_schema["version"]),
        },
        config=config,
        transport=transport,
        packet_log=outline_packet_log,
    )
    if res["data"] is None or _outline_shape_errors(res["data"]):
        from app.api import _tag_error

        raise _tag_error(
            ValueError(
                "AI chưa trả được dàn ý đúng khuôn sau hai lần. Bấm Chạy tiếp để lập lại."
            ),
            "ai_err_invalid_json",
            error_kind="invalid_json",
        )

    normalized, merge_warnings = normalize_outline_characters(
        res["data"], characters
    )
    normalized = filter_allowed_keys(normalized, OUTLINE_JSON_SCHEMA)
    _choose_scene_lore(normalized, lore_entries, sent_lore_ids)
    plot_density = str(preset.get("plot_density") or "balanced")
    warnings = (
        merge_warnings
        + check_outline_warnings(normalized, plot_density)
        + _outline_ledger_warnings(
            connection,
            chapter_id,
            normalized,
        )
    )

    from app.world.plot_unit import get_chapter_plot_unit_id, list_plot_units

    act_id = get_chapter_plot_unit_id(connection, chapter_id)
    act_item: dict[str, Any] | None = None
    if act_id is not None:
        act_item = next(
            (
                u
                for u in list_plot_units(connection, book_id)
                if int(u["id"]) == act_id
            ),
            None,
        )
        if act_item is not None and act_item.get("length_reminder") is True:
            ch_count = int(act_item["chapter_count"])
            planned = act_item.get("planned_chapters")
            if planned is not None:
                act_msg = (
                    f"Hồi này đã có {ch_count} chương (dự kiến {int(planned)}). "
                    "Việc của hồi đã xong chưa? Chưa thì cứ viết tiếp hoặc tăng số chương dự kiến ở mục Arc và hồi (trang Thế giới); "
                    'xong thì tích "Đóng hồi sau chương này".'
                )
            else:
                act_msg = (
                    f"Hồi này đã có {ch_count} chương (chưa đặt số chương dự kiến, app lấy mốc 15). "
                    "Việc của hồi đã xong chưa? Chưa thì cứ viết tiếp hoặc đặt số chương dự kiến ở mục Arc và hồi (trang Thế giới); "
                    'xong thì tích "Đóng hồi sau chương này".'
                )
            warnings.append({"code": "act_length", "message": act_msg})

        if act_item is not None and isinstance(act_item.get("cast_json"), dict):
            absent_ids = {
                int(cid)
                for cid in (act_item["cast_json"].get("absent") or [])
                if not isinstance(cid, bool) and isinstance(cid, int)
            }
            if absent_ids:
                char_name_by_id = {int(c["id"]): str(c["name"]) for c in characters}
                for scene_idx, scene in enumerate(
                    normalized.get("scenes") or [], start=1
                ):
                    if not isinstance(scene, dict):
                        continue
                    seen_in_scene: set[int] = set()
                    for raw_ref in scene.get("present") or []:
                        if not isinstance(raw_ref, str):
                            continue
                        match = _CHAR_ID_RE.match(_to_nfc(raw_ref).strip())
                        if match is None:
                            continue
                        cid = int(match.group(1))
                        if cid in absent_ids and cid not in seen_in_scene:
                            seen_in_scene.add(cid)
                            c_name = char_name_by_id.get(cid, f"C-{cid}")
                            warnings.append(
                                {
                                    "code": "cast_absent",
                                    "message": (
                                        f"Dàn ý đưa {c_name} (C-{cid}) vào cảnh {scene_idx}, "
                                        "mà danh sách vai của hồi ghi người này vắng mặt cả hồi."
                                    ),
                                }
                            )

    raw_chap_num = run.get("chapter_number")
    if raw_chap_num is None:
        chap_num_row = connection.execute(
            "SELECT number FROM chapter WHERE id = ?",
            (chapter_id,),
        ).fetchone()
        chap_num = int(chap_num_row[0]) if chap_num_row is not None else 0
    else:
        chap_num = int(raw_chap_num)
    thread_health = get_plot_thread_health(
        connection, book_id, chapter_number=chap_num
    )
    warnings.extend(thread_health.get("warnings", []))

    from app.world.foreshadow import check_debt_cap

    if act_item is not None and act_item.get("close_suggested") is True:
        warnings.append(
            {
                "code": "act_debts_resolved",
                "message": (
                    f'Đã giải {int(act_item["major_debt_resolved"])}/{int(act_item["major_debt_total"])} '
                    "mạch ngầm chính của hồi này. Nếu việc của hồi đã xong, tích "
                    '"Đóng hồi sau chương này".'
                ),
            }
        )
    warnings.extend(
        check_debt_cap(connection, book_id, normalized.get("proposals"))
    )

    from app.pipeline.writing_run import _assert_run_step_active

    try:
        connection.execute("BEGIN IMMEDIATE")
        _assert_run_step_active(connection, int(run["id"]), "outlining")

        live_preset = get_effective_preset(connection, book_id)
        live_header = build_role_prompt("outline", [prompt_text], live_preset)
        live_total = int(live_preset["context_budget_chars"]["outline"])
        live_pack_budget = max(1, live_total - len(live_header) - 2)
        live_pack = build_context_pack(
            connection,
            chapter_id,
            "outline",
            budget_chars=live_pack_budget,
            direction=run["direction"],
        )
        live_prompt = build_role_prompt("outline", [prompt_text, live_pack["text"]], live_preset)
        if compute_input_hash(live_prompt) != initial_input_hash:
            from app.api import _tag_error

            connection.rollback()
            chap_row = get_chapter(connection, int(run["chapter_id"]))
            chap_num = int(chap_row["number"]) if chap_row is not None else int(run["chapter_id"])
            raise _tag_error(
                StaleInputError(STALE_INPUT_RUN_MESSAGE),
                "sf_run_stale",
                {"n": chap_num, "step": "lập dàn ý"},
            )

        step_row = connection.execute(
            "SELECT id, gate_results_json FROM writing_step "
            "WHERE writing_run_id = ? AND role = 'outline' "
            "ORDER BY id DESC LIMIT 1",
            (int(run["id"]),),
        ).fetchone()
        if step_row is not None:
            raw_gates = json.loads(step_row["gate_results_json"] or "[]")
            if isinstance(raw_gates, list) and raw_gates and isinstance(raw_gates[0], dict):
                gate_entry = dict(raw_gates[0])
            else:
                gate_entry = {"gate": "outline", "result": res["result"], "errors": []}
            gate_entry["warnings"] = warnings
            gate_entry["normalized_outline"] = normalized
            if over_budget:
                gate_entry["over_budget"] = True
            connection.execute(
                "UPDATE writing_step SET gate_results_json = ? WHERE id = ?",
                (json.dumps([gate_entry], ensure_ascii=False), int(step_row["id"])),
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
