"""Quản lý thiết lập sẵn (preset) chung và theo từng sách cùng các công tắc quy trình viết."""

import copy
from datetime import datetime
import json
import math
import re
import sqlite3
import threading
from typing import Any
import unicodedata

from app.context_pack import DEFAULT_CONTEXT_BUDGET_CHARS
from app.storage import get_book

_UNSET = object()
_PRESET_LOCK = threading.Lock()
_PRESET_UPDATED_AT: dict[tuple[str, int | None], str] = {}


class _PresetConflictError(ValueError):
    """Lỗi xung đột phiên bản Thiết lập khi lưu đè lên bản mới hơn."""

    _error_code = "set_conflict"

    def __init__(
        self,
        message: str,
        *,
        current_config_json: dict[str, Any],
        updated_time: str,
        scope_label: str,
    ) -> None:
        super().__init__(message)
        self._current_config_json = current_config_json
        self._updated_time = updated_time
        self._scope_label = scope_label


def _json_values_equal(left: Any, right: Any) -> bool:
    """So sánh hai giá trị JSON theo ngữ nghĩa (1 và 1.0 là bằng nhau, tách riêng bool)."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        if math.isnan(left) or math.isnan(right):
            return False
        return float(left) == float(right)
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            _json_values_equal(left[k], right[k]) for k in left
        )
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            _json_values_equal(a, b) for a, b in zip(left, right)
        )
    return type(left) is type(right) and left == right


def _preset_db_key(
    connection: sqlite3.Connection,
    book_id: int | None,
) -> tuple[str, int | None]:
    try:
        rows = connection.execute("PRAGMA database_list").fetchall()
        for r in rows:
            if r[1] == "main":
                file_path = str(r[2] or "").strip()
                if file_path:
                    return (file_path, book_id)
    except Exception:
        pass
    return (f"mem:{id(connection)}", book_id)

_MIN_CHAPTER_LENGTH_WORDS = 500
_MAX_CHAPTER_LENGTH_WORDS = 20000
_MAX_STYLE_NOTE_LENGTH = 1000
_MAX_EXTRA_ROLE_PROMPT_LENGTH = 4000
_MAX_CUSTOM_NOTES_LENGTH = 4000
_MAX_ROLE_MODEL_LENGTH = 200
_MIN_CONTEXT_BUDGET_CHARS = 1000
_MAX_CONTEXT_BUDGET_CHARS = 500000
_MIN_TEMPERATURE = 0.0
_MAX_TEMPERATURE = 2.0
_MIN_LOOKS_ABSENT_CHAPTERS = 1
_MAX_LOOKS_ABSENT_CHAPTERS = 1000
_MIN_EVENT_RETIRE_AFTER_CHAPTERS = 1
_MAX_EVENT_RETIRE_AFTER_CHAPTERS = 1000
_MIN_BRIEF_TEXT_CHARS = 1000
_MAX_BRIEF_TEXT_CHARS = 200000
_MIN_BRIEF_CARD_CHARS = 1000
_MAX_BRIEF_CARD_CHARS = 500000
_MIN_RECALL_MIN_MATCH_SCORE = 0.0
_MAX_RECALL_MIN_MATCH_SCORE = 1.0
_MIN_RECALL_CHAPTER_DECAY = 0.0
_MAX_RECALL_CHAPTER_DECAY = 1.0

VALID_WRITING_STEP_ROLES: frozenset[str] = frozenset(
    {
        "outline",
        "brief",
        "draft",
        "hint_select",
        "refine",
        "summarize",
        "update_state",
        "consolidate",
        "plan_unit",
        "quick_chat",
        "card_suggest",
        "story_questions",
        "story_directions",
        "setting_suggest",
    }
)

_ROLE_LABELS: dict[str, str] = {
    "outline": "Lập dàn ý",
    "brief": "Chuẩn bị cảnh",
    "draft": "Viết chương",
    "hint_select": "Gợi ý",
    "refine": "Sửa văn",
    "summarize": "Biên niên",
    "update_state": "Cập nhật sổ truyện",
    "consolidate": "Gộp hồi",
    "plan_unit": "Chia chặng",
    "quick_chat": "Hỏi nhanh",
    "card_suggest": "Thiết kế nhân vật",
    "story_questions": "Hỏi ý tác giả",
    "story_directions": "Đưa hướng truyện",
    "setting_suggest": "Gợi ý bối cảnh",
}

_ACTIVE_USAGE_ROLES: tuple[str, ...] = (
    "outline",
    "brief",
    "draft",
    "refine",
    "summarize",
    "update_state",
    "plan_unit",
    "consolidate",
    "card_suggest",
    "story_questions",
    "story_directions",
    "setting_suggest",
)


def _format_vn_int(value: int) -> str:
    return f"{value:,}".replace(",", ".")

VALID_REFINE_UNITS: frozenset[str] = frozenset({"chapter", "segment", "patch"})

VALID_PLOT_DENSITIES: frozenset[str] = frozenset(
    {"slice_of_life", "balanced", "driven"}
)

VALID_REASONING_EFFORTS: frozenset[str] = frozenset(
    {"none", "low", "medium", "high"}
)

AVAILABLE_SWITCHES: frozenset[str] = frozenset(
    {"auto_refine", "brief_enabled", "update_state_enabled"}
)

_BOOLEAN_SWITCH_KEYS: frozenset[str] = frozenset(
    {
        "auto_refine",
        "brief_enabled",
        "lexicon_reduplicative_enabled",
        "lexicon_idiom_enabled",
        "knowledge_tracking_enabled",
        "update_state_enabled",
    }
)

_ROLE_TABLE_KEYS: frozenset[str] = frozenset(
    {
        "extra_role_prompts",
        "role_models",
        "role_temperatures",
        "role_max_output_tokens",
        "role_reasoning_efforts",
        "role_fallback_models",
        "context_budget_chars",
        "candidate_caps",
        "plot_thread_limits",
        "foreshadow_limits",
        "parallel_scene_limits",
        "rule_switches",
    }
)

_MIN_CANDIDATE_TOTAL_CHARS = 1000
_MAX_CANDIDATE_TOTAL_CHARS = 1000000
_MIN_CANDIDATE_CAP = 1
_MAX_CANDIDATE_CAP = 10000
_DEFAULT_CANDIDATE_CAPS: dict[str, int] = {
    "total_chars": 230000,
    "state_rows_per_person": 60,
    "recent_chapters": 9,
    "shared_past": 120,
    "per_linked_item": 90,
    "same_place": 60,
    "per_recall_query": 45,
    "recent_absence": 90,
}

_DEFAULT_PLOT_THREAD_LIMITS: dict[str, int] = {
    "main_rest_slice_of_life": 12,
    "main_rest_balanced": 8,
    "main_rest_driven": 4,
    "sub_rest": 40,
    "main_open_cap": 3,
    "sub_open_cap": 8,
}

_DEFAULT_FORESHADOW_LIMITS: dict[str, int] = {
    "nurture_min_plants_major": 3,
    "nurture_min_chapters_major": 8,
    "nurture_min_plants_minor": 1,
    "nurture_min_chapters_minor": 2,
    "major_open_cap": 5,
    "long_running_cap": 2,
    "remind_every_major": 15,
    "remind_every_minor": 30,
    "minor_auto_drop_chapters": 60,
}

_DEFAULT_PARALLEL_SCENE_LIMITS: dict[str, int] = {
    "max_per_chapter": 1,
    "min_gap_chapters": 5,
}
_PARALLEL_SCENE_LIMIT_RANGES: dict[str, tuple[int, int]] = {
    "max_per_chapter": (1, 3),
    "min_gap_chapters": (1, 100),
}

DEFAULT_PRESET: dict[str, Any] = {
    "chapter_length_words": 3000,
    "style_note": "",
    "auto_refine": True,
    "brief_enabled": True,
    "refine_unit": "chapter",
    "lexicon_reduplicative_enabled": True,
    "lexicon_idiom_enabled": True,
    "knowledge_tracking_enabled": True,
    "update_state_enabled": True,
    "extra_role_prompts": {},
    "custom_notes": "",
    "role_models": {},
    "role_temperatures": {
        "summarize": 0.2,
        "update_state": 0.2,
        "consolidate": 0.2,
    },
    "role_max_output_tokens": {},
    "role_reasoning_efforts": {},
    "role_fallback_models": {},
    "context_budget_chars": dict(DEFAULT_CONTEXT_BUDGET_CHARS),
    "candidate_caps": dict(_DEFAULT_CANDIDATE_CAPS),
    "plot_thread_limits": dict(_DEFAULT_PLOT_THREAD_LIMITS),
    "foreshadow_limits": dict(_DEFAULT_FORESHADOW_LIMITS),
    "parallel_scene_limits": dict(_DEFAULT_PARALLEL_SCENE_LIMITS),
    "looks_absent_chapters": 10,
    "event_retire_after_chapters": 20,
    "brief_text_chars": 48000,
    "brief_card_chars": 90000,
    "plot_density": "balanced",
    "recall_min_match_score": 0.20,
    "recall_chapter_decay": 0.02,
    "rule_switches": {},
}

_ALLOWED_PRESET_KEYS: frozenset[str] = frozenset(DEFAULT_PRESET.keys())


def _normalize_text(value: str) -> str:
    return unicodedata.normalize("NFC", value).strip()


def _validate_int_range(
    value: Any,
    min_val: int,
    max_val: int,
    error_msg: str,
    *,
    error_code: str | None = None,
    error_params: dict[str, Any] | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < min_val or value > max_val:
        err = ValueError(error_msg)
        if error_code:
            from app.api import _tag_error

            _tag_error(err, error_code, error_params)
        raise err
    return value


def _validate_float_range(
    value: Any,
    min_val: float,
    max_val: float,
    error_msg: str,
    *,
    error_code: str | None = None,
    error_params: dict[str, Any] | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        err = ValueError(error_msg)
        if error_code:
            from app.api import _tag_error

            _tag_error(err, error_code, error_params)
        raise err
    fval = float(value)
    if math.isnan(fval) or math.isinf(fval) or fval < min_val or fval > max_val:
        err = ValueError(error_msg)
        if error_code:
            from app.api import _tag_error

            _tag_error(err, error_code, error_params)
        raise err
    return fval


def _validate_text_field(
    value: Any,
    max_length: int,
    error_msg: str,
    *,
    error_code: str | None = None,
    error_params: dict[str, Any] | None = None,
) -> str:
    if not isinstance(value, str):
        err = ValueError(error_msg)
        if error_code:
            from app.api import _tag_error

            _tag_error(err, error_code, error_params)
        raise err
    normalized = _normalize_text(value)
    if len(normalized) > max_length:
        err = ValueError(error_msg)
        if error_code:
            from app.api import _tag_error

            params = dict(error_params) if error_params else {}
            if error_code == "set_style_long":
                params["k"] = len(normalized)
            _tag_error(err, error_code, params)
        raise err
    return normalized


def _validate_extra_role_prompts(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError("Lời dặn bổ sung phải là bảng theo vai.")
    result: dict[str, str] = {}
    for role, prompt_val in value.items():
        if role not in VALID_WRITING_STEP_ROLES:
            raise ValueError(f"Vai không hợp lệ: '{role}'.")
        result[role] = _validate_text_field(
            prompt_val,
            _MAX_EXTRA_ROLE_PROMPT_LENGTH,
            (
                f"Lời dặn bổ sung cho vai '{role}' phải là chữ, "
                f"tối đa {_MAX_EXTRA_ROLE_PROMPT_LENGTH} ký tự."
            ),
            error_code="set_extra_long",
            error_params={"role": _ROLE_LABELS.get(role, role)},
        )
    return result


def _validate_role_models(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError("Model cho từng vai phải là bảng theo vai.")
    result: dict[str, str] = {}
    for role, model_name in value.items():
        if role not in VALID_WRITING_STEP_ROLES:
            raise ValueError(f"Vai không hợp lệ: '{role}'.")
        if not isinstance(model_name, str):
            raise ValueError(f"Tên model cho vai '{role}' không hợp lệ.")
        normalized = _normalize_text(model_name)
        if not normalized or len(normalized) > _MAX_ROLE_MODEL_LENGTH:
            raise ValueError(f"Tên model cho vai '{role}' không hợp lệ.")
        result[role] = normalized
    return result


def _validate_context_budget_chars(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        raise ValueError("Ngân sách gói ngữ cảnh phải là bảng theo vai.")
    result: dict[str, int] = {}
    for role, budget in value.items():
        if role not in DEFAULT_CONTEXT_BUDGET_CHARS:
            raise ValueError(f"Vai không hợp lệ: '{role}'.")
        result[role] = _validate_int_range(
            budget,
            _MIN_CONTEXT_BUDGET_CHARS,
            _MAX_CONTEXT_BUDGET_CHARS,
            f"Ngân sách gói ngữ cảnh không hợp lệ: '{budget}'.",
            error_code="set_budget_range",
            error_params={"role": _ROLE_LABELS.get(role, role)},
        )
    return result


def _validate_candidate_caps(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        raise ValueError("Trần ứng viên ký ức phải là bảng.")
    result: dict[str, int] = {}
    for cap_key, cap_val in value.items():
        if cap_key not in _DEFAULT_CANDIDATE_CAPS:
            raise ValueError(f"Khóa không hợp lệ trong candidate_caps: '{cap_key}'.")
        if cap_key == "total_chars":
            result[cap_key] = _validate_int_range(
                cap_val,
                _MIN_CANDIDATE_TOTAL_CHARS,
                _MAX_CANDIDATE_TOTAL_CHARS,
                f"Giá trị 'total_chars' trong candidate_caps không hợp lệ: '{cap_val}'.",
            )
        else:
            result[cap_key] = _validate_int_range(
                cap_val,
                _MIN_CANDIDATE_CAP,
                _MAX_CANDIDATE_CAP,
                f"Giá trị '{cap_key}' trong candidate_caps không hợp lệ: '{cap_val}'.",
            )
    return result


def _validate_plot_thread_limits(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        raise ValueError("Giới hạn tuyến truyện phải là bảng.")
    result: dict[str, int] = {}
    for limit_key, limit_val in value.items():
        if limit_key not in _DEFAULT_PLOT_THREAD_LIMITS:
            raise ValueError(
                f"Khóa không hợp lệ trong plot_thread_limits: '{limit_key}'."
            )
        if (
            isinstance(limit_val, bool)
            or not isinstance(limit_val, int)
            or limit_val < 1
        ):
            raise ValueError(
                f"Giá trị '{limit_key}' trong plot_thread_limits không hợp lệ: '{limit_val}'."
            )
        result[limit_key] = int(limit_val)
    return result


def _validate_foreshadow_limits(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        raise ValueError("Giới hạn nợ truyện phải là bảng.")
    result: dict[str, int] = {}
    for limit_key, limit_val in value.items():
        if limit_key not in _DEFAULT_FORESHADOW_LIMITS:
            raise ValueError(
                f"Khóa không hợp lệ trong foreshadow_limits: '{limit_key}'."
            )
        if (
            isinstance(limit_val, bool)
            or not isinstance(limit_val, int)
            or limit_val < 1
        ):
            raise ValueError(
                f"Giá trị '{limit_key}' trong foreshadow_limits không hợp lệ: '{limit_val}'."
            )
        result[limit_key] = int(limit_val)
    return result


def _validate_parallel_scene_limits(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        raise ValueError("Giới hạn cảnh song song phải là bảng.")
    result: dict[str, int] = {}
    for limit_key, limit_val in value.items():
        if limit_key not in _DEFAULT_PARALLEL_SCENE_LIMITS:
            raise ValueError(
                f"Khóa không hợp lệ trong parallel_scene_limits: '{limit_key}'."
            )
        min_v, max_v = _PARALLEL_SCENE_LIMIT_RANGES[limit_key]
        if (
            isinstance(limit_val, bool)
            or not isinstance(limit_val, int)
            or limit_val < min_v
            or limit_val > max_v
        ):
            raise ValueError(
                f"Giá trị '{limit_key}' trong parallel_scene_limits phải là số nguyên từ {min_v} đến {max_v}."
            )
        result[limit_key] = int(limit_val)
    return result


def _validate_role_temperatures(value: Any) -> dict[str, float | None]:
    if not isinstance(value, dict):
        raise ValueError("Nhiệt độ từng vai phải là bảng theo vai.")
    result: dict[str, float | None] = {}
    err_msg = "Nhiệt độ phải là số từ 0 đến 2, hoặc để trống."
    for role, temp_val in value.items():
        if role not in VALID_WRITING_STEP_ROLES:
            raise ValueError(f"Vai không hợp lệ: '{role}'.")
        if temp_val is None:
            result[role] = None
            continue
        if isinstance(temp_val, bool) or not isinstance(temp_val, (int, float)):
            from app.api import _tag_error

            raise _tag_error(
                ValueError(err_msg),
                "set_temp_range",
                {"role": _ROLE_LABELS.get(role, role)},
            )
        float_val = float(temp_val)
        if math.isnan(float_val) or math.isinf(float_val):
            from app.api import _tag_error

            raise _tag_error(
                ValueError(err_msg),
                "set_temp_range",
                {"role": _ROLE_LABELS.get(role, role)},
            )
        if float_val < _MIN_TEMPERATURE or float_val > _MAX_TEMPERATURE:
            from app.api import _tag_error

            raise _tag_error(
                ValueError(err_msg),
                "set_temp_range",
                {"role": _ROLE_LABELS.get(role, role)},
            )
        result[role] = float_val
    return result


def _validate_role_max_output_tokens(value: Any) -> dict[str, int | None]:
    if not isinstance(value, dict):
        raise ValueError("Trần đầu ra từng vai phải là bảng theo vai.")
    result: dict[str, int | None] = {}
    for role, cap_val in value.items():
        if role not in VALID_WRITING_STEP_ROLES:
            raise ValueError(f"Vai không hợp lệ: '{role}'.")
        if cap_val is None:
            result[role] = None
            continue
        if isinstance(cap_val, bool) or not isinstance(cap_val, int) or cap_val < 1:
            from app.api import _tag_error

            raise _tag_error(
                ValueError(
                    f"Trần đầu ra cho vai '{role}' phải là số nguyên dương, hoặc để trống."
                ),
                "set_out_invalid",
                {"role": _ROLE_LABELS.get(role, role)},
            )
        result[role] = int(cap_val)
    return result


def _validate_role_reasoning_efforts(value: Any) -> dict[str, str | None]:
    if not isinstance(value, dict):
        raise ValueError("Mức suy nghĩ từng vai phải là bảng theo vai.")
    result: dict[str, str | None] = {}
    for role, effort_val in value.items():
        if role not in VALID_WRITING_STEP_ROLES:
            raise ValueError(f"Vai không hợp lệ: '{role}'.")
        if effort_val is None:
            result[role] = None
            continue
        if not isinstance(effort_val, str):
            raise ValueError(f"Mức suy nghĩ cho vai '{role}' không hợp lệ.")
        normalized = _normalize_text(effort_val)
        if not normalized:
            result[role] = None
            continue
        if normalized not in VALID_REASONING_EFFORTS:
            raise ValueError(
                f"Mức suy nghĩ cho vai '{role}' không hợp lệ: '{normalized}'."
            )
        result[role] = normalized
    return result


def _validate_role_fallback_models(value: Any) -> dict[str, str | None]:
    if not isinstance(value, dict):
        raise ValueError("Model dự phòng từng vai phải là bảng theo vai.")
    result: dict[str, str | None] = {}
    for role, model_name in value.items():
        if role not in VALID_WRITING_STEP_ROLES:
            raise ValueError(f"Vai không hợp lệ: '{role}'.")
        if model_name is None:
            result[role] = None
            continue
        if not isinstance(model_name, str):
            raise ValueError(f"Tên model dự phòng cho vai '{role}' không hợp lệ.")
        normalized = _normalize_text(model_name)
        if not normalized or len(normalized) > _MAX_ROLE_MODEL_LENGTH:
            raise ValueError(f"Tên model dự phòng cho vai '{role}' không hợp lệ.")
        result[role] = normalized
    return result


def _validate_rule_switches(value: Any) -> dict[str, bool]:
    if not isinstance(value, dict):
        raise ValueError("Công tắc từng luật phải là một bảng dữ liệu.")
    from app.style_check import resolve_rule

    result: dict[str, bool] = {}
    for rule_id, is_on in value.items():
        if not isinstance(is_on, bool):
            raise ValueError(f"Giá trị bật/tắt của luật '{rule_id}' không hợp lệ.")
        # Luật đã bỏ khỏi bộ thì lặng lẽ bỏ qua, để Thiết lập cũ vẫn lưu được.
        rule = resolve_rule(rule_id)
        if rule is not None and rule.id == rule_id:
            result[rule_id] = is_on
    return result


def _validate_and_normalize_preset(config_json: Any) -> dict[str, Any]:
    if not isinstance(config_json, dict):
        raise ValueError("Thiết lập sẵn không hợp lệ.")

    normalized: dict[str, Any] = {}
    for key, value in config_json.items():
        if key not in _ALLOWED_PRESET_KEYS:
            raise ValueError(f"Khóa không hợp lệ trong thiết lập sẵn: '{key}'.")

        if key == "chapter_length_words":
            normalized[key] = _validate_int_range(
                value,
                _MIN_CHAPTER_LENGTH_WORDS,
                _MAX_CHAPTER_LENGTH_WORDS,
                (
                    f"Độ dài chương phải là số nguyên từ {_MIN_CHAPTER_LENGTH_WORDS} "
                    f"đến {_MAX_CHAPTER_LENGTH_WORDS} từ."
                ),
                error_code="set_len_range",
            )
        elif key == "style_note":
            normalized[key] = _validate_text_field(
                value,
                _MAX_STYLE_NOTE_LENGTH,
                f"Mô tả văn phong phải là chữ, tối đa {_MAX_STYLE_NOTE_LENGTH} ký tự.",
                error_code="set_style_long",
            )
        elif key in _BOOLEAN_SWITCH_KEYS:
            if not isinstance(value, bool):
                raise ValueError(f"Giá trị bật/tắt không hợp lệ: '{key}'.")
            normalized[key] = value
        elif key == "refine_unit":
            if not isinstance(value, str) or value not in VALID_REFINE_UNITS:
                raise ValueError(f"Cách sửa văn không hợp lệ: '{value}'.")
            normalized[key] = value
        elif key == "extra_role_prompts":
            normalized[key] = _validate_extra_role_prompts(value)
        elif key == "custom_notes":
            normalized[key] = _validate_text_field(
                value,
                _MAX_CUSTOM_NOTES_LENGTH,
                f"Ghi chú tùy chỉnh phải là chữ, tối đa {_MAX_CUSTOM_NOTES_LENGTH} ký tự.",
                error_code="set_notes_long",
            )
        elif key == "role_models":
            normalized[key] = _validate_role_models(value)
        elif key == "role_temperatures":
            normalized[key] = _validate_role_temperatures(value)
        elif key == "role_max_output_tokens":
            normalized[key] = _validate_role_max_output_tokens(value)
        elif key == "role_reasoning_efforts":
            normalized[key] = _validate_role_reasoning_efforts(value)
        elif key == "role_fallback_models":
            normalized[key] = _validate_role_fallback_models(value)
        elif key == "context_budget_chars":
            normalized[key] = _validate_context_budget_chars(value)
        elif key == "candidate_caps":
            normalized[key] = _validate_candidate_caps(value)
        elif key == "plot_thread_limits":
            normalized[key] = _validate_plot_thread_limits(value)
        elif key == "foreshadow_limits":
            normalized[key] = _validate_foreshadow_limits(value)
        elif key == "parallel_scene_limits":
            normalized[key] = _validate_parallel_scene_limits(value)
        elif key == "looks_absent_chapters":
            normalized[key] = _validate_int_range(
                value,
                _MIN_LOOKS_ABSENT_CHAPTERS,
                _MAX_LOOKS_ABSENT_CHAPTERS,
                (
                    f"Số chương vắng mặt để nhắc ngoại hình phải là số nguyên từ "
                    f"{_MIN_LOOKS_ABSENT_CHAPTERS} đến {_MAX_LOOKS_ABSENT_CHAPTERS}."
                ),
            )
        elif key == "event_retire_after_chapters":
            normalized[key] = _validate_int_range(
                value,
                _MIN_EVENT_RETIRE_AFTER_CHAPTERS,
                _MAX_EVENT_RETIRE_AFTER_CHAPTERS,
                (
                    f"Số chương để tạm quên sự kiện phụ phải là số nguyên từ "
                    f"{_MIN_EVENT_RETIRE_AFTER_CHAPTERS} đến {_MAX_EVENT_RETIRE_AFTER_CHAPTERS}."
                ),
            )
        elif key == "brief_text_chars":
            normalized[key] = _validate_int_range(
                value,
                _MIN_BRIEF_TEXT_CHARS,
                _MAX_BRIEF_TEXT_CHARS,
                (
                    f"Độ dài phần chữ bản giao phải là số nguyên từ "
                    f"{_MIN_BRIEF_TEXT_CHARS} đến {_MAX_BRIEF_TEXT_CHARS}."
                ),
            )
        elif key == "brief_card_chars":
            normalized[key] = _validate_int_range(
                value,
                _MIN_BRIEF_CARD_CHARS,
                _MAX_BRIEF_CARD_CHARS,
                (
                    f"Trần phần thẻ nhân vật của bản giao phải là số nguyên từ "
                    f"{_MIN_BRIEF_CARD_CHARS} đến {_MAX_BRIEF_CARD_CHARS}."
                ),
            )
        elif key == "plot_density":
            if not isinstance(value, str) or value not in VALID_PLOT_DENSITIES:
                raise ValueError(f"Mật độ cốt truyện không hợp lệ: '{value}'.")
            normalized[key] = value
        elif key == "recall_min_match_score":
            normalized[key] = _validate_float_range(
                value,
                _MIN_RECALL_MIN_MATCH_SCORE,
                _MAX_RECALL_MIN_MATCH_SCORE,
                (
                    "Ngưỡng độ khớp đường tìm chữ phải là số thực từ "
                    f"{_MIN_RECALL_MIN_MATCH_SCORE} đến {_MAX_RECALL_MIN_MATCH_SCORE}."
                ),
            )
        elif key == "recall_chapter_decay":
            normalized[key] = _validate_float_range(
                value,
                _MIN_RECALL_CHAPTER_DECAY,
                _MAX_RECALL_CHAPTER_DECAY,
                (
                    "Hệ số hạ điểm khoảng cách chương phải là số thực từ "
                    f"{_MIN_RECALL_CHAPTER_DECAY} đến {_MAX_RECALL_CHAPTER_DECAY}."
                ),
            )
        elif key == "rule_switches":
            normalized[key] = _validate_rule_switches(value)

    return normalized


def _validate_book_id(connection: sqlite3.Connection, book_id: int | None) -> None:
    if book_id is None:
        return
    if isinstance(book_id, bool) or not isinstance(book_id, int):
        raise ValueError(f"Mã sách không hợp lệ: '{book_id}'.")
    if get_book(connection, book_id) is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )


def _load_raw_override(connection: sqlite3.Connection, book_id: int | None) -> dict[str, Any]:
    if book_id is None:
        row = connection.execute(
            "SELECT config_json FROM preset WHERE book_id IS NULL"
        ).fetchone()
    else:
        row = connection.execute(
            "SELECT config_json FROM preset WHERE book_id = ?",
            (book_id,),
        ).fetchone()
    if row is None:
        return {}
    raw = json.loads(row[0])
    if not isinstance(raw, dict):
        return {}
    return {
        k: copy.deepcopy(v)
        for k, v in raw.items()
        if k in _ALLOWED_PRESET_KEYS
    }


def _apply_override(target: dict[str, Any], override: dict[str, Any]) -> None:
    for key, value in override.items():
        if key in _ROLE_TABLE_KEYS and isinstance(value, dict):
            target[key] = {**target[key], **copy.deepcopy(value)}
        else:
            target[key] = copy.deepcopy(value)


def get_effective_preset(
    connection: sqlite3.Connection,
    book_id: int | None = None,
) -> dict[str, Any]:
    """Trả về thiết lập sẵn đủ khóa đã gộp: mặc định app <- mặc định chung <- sách."""
    _validate_book_id(connection, book_id)
    result = copy.deepcopy(DEFAULT_PRESET)
    _apply_override(result, _load_raw_override(connection, None))
    if book_id is not None:
        _apply_override(result, _load_raw_override(connection, book_id))
    return result


def get_preset(
    connection: sqlite3.Connection,
    book_id: int | None = None,
) -> dict[str, Any]:
    """Đọc thiết lập sẵn của cấp chung (book_id=None) hoặc một cuốn sách."""
    _validate_book_id(connection, book_id)
    return {
        "book_id": book_id,
        "config_json": _load_raw_override(connection, book_id),
        "effective_preset": get_effective_preset(connection, book_id),
    }


def _validate_role_max_output_tokens_against_config(
    effective_preset: dict[str, Any],
    config: dict[str, Any],
) -> None:
    role_caps = effective_preset.get("role_max_output_tokens")
    if not isinstance(role_caps, dict) or not role_caps:
        return

    models_list = config.get("model")
    if not isinstance(models_list, list):
        return
    model_max_by_name: dict[str, int] = {}
    for m in models_list:
        if not isinstance(m, dict):
            continue
        name = m.get("name")
        max_out = m.get("max_output_tokens")
        if (
            isinstance(name, str)
            and name
            and not isinstance(max_out, bool)
            and isinstance(max_out, int)
            and max_out > 0
        ):
            model_max_by_name[name] = max_out

    role_models = effective_preset.get("role_models")
    defaults = config.get("defaults")
    default_role_models = (
        defaults.get("role_models") if isinstance(defaults, dict) else None
    )
    chat_model = defaults.get("chat_model") if isinstance(defaults, dict) else None

    for role, cap in role_caps.items():
        if cap is None:
            continue
        selected_model = None
        if isinstance(role_models, dict):
            raw_rm = role_models.get(role)
            if isinstance(raw_rm, str) and raw_rm.strip():
                selected_model = raw_rm.strip()
        if selected_model is None and isinstance(default_role_models, dict):
            raw_drm = default_role_models.get(role)
            if isinstance(raw_drm, str) and raw_drm.strip():
                selected_model = raw_drm.strip()
        if selected_model is None and isinstance(chat_model, str) and chat_model.strip():
            selected_model = chat_model.strip()

        if not selected_model:
            continue
        model_max = model_max_by_name.get(selected_model)
        if model_max is not None and cap > model_max:
            from app.api import _tag_error

            role_label = _ROLE_LABELS.get(role, role)
            raise _tag_error(
                ValueError(
                    f"Số chữ ra tối đa của vai {role_label} ({_format_vn_int(cap)} token) "
                    f"lớn hơn trần của model {selected_model} ({_format_vn_int(model_max)} token)."
                ),
                "set_out_over_model",
                {
                    "role": role_label,
                    "k": _format_vn_int(cap),
                    "model": selected_model,
                    "cap": _format_vn_int(model_max),
                },
            )


def update_preset(
    connection: sqlite3.Connection,
    book_id: int | None,
    config_json: dict[str, Any],
    config: dict[str, Any] | None = None,
    base_config_json: Any = _UNSET,
    *,
    _commit: bool = True,
) -> dict[str, Any]:
    """Kiểm tra và ghi đè toàn bộ các khóa ghi đè của cấp chung hoặc một cuốn sách."""
    _validate_book_id(connection, book_id)
    if base_config_json is not _UNSET and not isinstance(base_config_json, dict):
        raise ValueError("base_config_json phải là một đối tượng JSON.")
    normalized = _validate_and_normalize_preset(config_json)

    started_tx = False
    try:
        if _commit and not connection.in_transaction:
            connection.execute("BEGIN IMMEDIATE")
            started_tx = True

        if base_config_json is not _UNSET:
            current_raw = _load_raw_override(connection, book_id)
            if not _json_values_equal(current_raw, base_config_json):
                if started_tx and connection.in_transaction:
                    connection.rollback()
                db_key = _preset_db_key(connection, book_id)
                with _PRESET_LOCK:
                    updated_time = _PRESET_UPDATED_AT.get(db_key) or datetime.now().astimezone().strftime("%H:%M")
                scope_label = "Thiết lập của sách" if book_id is not None else "Thiết lập chung"
                raise _PresetConflictError(
                    f"{scope_label} vừa được lưu ở nơi khác.",
                    current_config_json=current_raw,
                    updated_time=updated_time,
                    scope_label=scope_label,
                )

        if config is not None:
            candidate_effective = copy.deepcopy(DEFAULT_PRESET)
            if book_id is None:
                _apply_override(candidate_effective, normalized)
            else:
                _apply_override(candidate_effective, _load_raw_override(connection, None))
                _apply_override(candidate_effective, normalized)
            _validate_role_max_output_tokens_against_config(candidate_effective, config)

        payload = json.dumps(normalized, ensure_ascii=False)

        if book_id is None:
            row = connection.execute(
                "SELECT id FROM preset WHERE book_id IS NULL"
            ).fetchone()
            if row is None:
                connection.execute(
                    "INSERT INTO preset (book_id, config_json) VALUES (NULL, ?)",
                    (payload,),
                )
            else:
                connection.execute(
                    "UPDATE preset SET config_json = ? WHERE id = ?",
                    (payload, row[0]),
                )
        else:
            connection.execute(
                "INSERT INTO preset (book_id, config_json) VALUES (?, ?) "
                "ON CONFLICT(book_id) DO UPDATE SET config_json = excluded.config_json",
                (book_id, payload),
            )
        if _commit:
            connection.commit()
    except Exception:
        if _commit and started_tx and connection.in_transaction:
            connection.rollback()
        raise

    if _commit:
        db_key = _preset_db_key(connection, book_id)
        with _PRESET_LOCK:
            _PRESET_UPDATED_AT[db_key] = datetime.now().astimezone().strftime("%H:%M")
    return get_preset(connection, book_id)


def list_model_usage(
    connection: sqlite3.Connection,
    config: dict[str, Any] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Liệt kê vai nào (ở Thiết lập chung và từng sách, kể cả thùng rác) đang dùng model nào."""
    usage: dict[str, list[dict[str, Any]]] = {}

    def _add(model_name: str, role: str, book_id: int | None, book_title: str, kind: str) -> None:
        if not model_name:
            return
        usage.setdefault(model_name, []).append(
            {
                "role": role,
                "book_id": book_id,
                "book_title": book_title,
                "usage": kind,
            }
        )

    global_override = _load_raw_override(connection, None)
    global_rm = global_override.get("role_models") if isinstance(global_override.get("role_models"), dict) else {}
    global_fb = (
        global_override.get("role_fallback_models")
        if isinstance(global_override.get("role_fallback_models"), dict)
        else {}
    )
    defaults = config.get("defaults") if isinstance(config, dict) else {}
    default_rm = defaults.get("role_models") if isinstance(defaults.get("role_models"), dict) else {}
    default_chat = str(defaults.get("chat_model", "") or "").strip() if isinstance(defaults, dict) else ""

    for role in _ACTIVE_USAGE_ROLES:
        chosen = ""
        raw_gr = global_rm.get(role)
        if isinstance(raw_gr, str) and raw_gr.strip():
            chosen = raw_gr.strip()
        if not chosen:
            raw_dr = default_rm.get(role)
            if isinstance(raw_dr, str) and raw_dr.strip():
                chosen = raw_dr.strip()
        if not chosen:
            chosen = default_chat
        if chosen:
            _add(chosen, role, None, "", "model")

        raw_gfb = global_fb.get(role)
        if isinstance(raw_gfb, str) and raw_gfb.strip():
            _add(raw_gfb.strip(), role, None, "", "fallback")

    rows = connection.execute(
        "SELECT p.book_id, b.title, p.config_json "
        "FROM preset p "
        "JOIN book b ON b.id = p.book_id "
        "WHERE p.book_id IS NOT NULL "
        "ORDER BY p.book_id ASC"
    ).fetchall()

    for row in rows:
        book_id = int(row[0])
        book_title = str(row[1] or "")
        try:
            raw_cfg = json.loads(row[2] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(raw_cfg, dict):
            continue
        b_rm = raw_cfg.get("role_models") if isinstance(raw_cfg.get("role_models"), dict) else {}
        b_fb = (
            raw_cfg.get("role_fallback_models")
            if isinstance(raw_cfg.get("role_fallback_models"), dict)
            else {}
        )
        for role in _ACTIVE_USAGE_ROLES:
            raw_m = b_rm.get(role)
            if isinstance(raw_m, str) and raw_m.strip():
                _add(raw_m.strip(), role, book_id, book_title, "model")
            raw_f = b_fb.get(role)
            if isinstance(raw_f, str) and raw_f.strip():
                _add(raw_f.strip(), role, book_id, book_title, "fallback")

    return usage


def get_style_check_options(effective_preset: dict[str, Any]) -> dict[str, Any]:
    """Đổi công tắc bộ luật của thiết lập thành tham số cho check_text."""
    switches = effective_preset.get("rule_switches")
    return {
        "disabled_rule_ids": {
            rule_id for rule_id, is_on in (switches or {}).items() if is_on is False
        },
    }


def is_switch_on(effective_preset: dict[str, Any], switch: str) -> bool:
    """Kiểm tra một trong sáu công tắc bật/tắt có bật thực sự (đã có thành phần và được bật)."""
    if not isinstance(switch, str) or switch not in _BOOLEAN_SWITCH_KEYS:
        raise ValueError(f"Công tắc không hợp lệ: '{switch}'.")
    if switch not in AVAILABLE_SWITCHES:
        return False
    return effective_preset.get(switch) is True
