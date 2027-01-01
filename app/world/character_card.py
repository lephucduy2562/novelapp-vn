"""Đọc, kiểm khuôn và đệm cấu hình hồ sơ nhân vật từ app/world/character_card.toml."""

import copy
from pathlib import Path
import re
import tomllib
from typing import Any
import unicodedata

_DEFAULT_SCHEMA_PATH = Path(__file__).resolve().parent / "character_card.toml"

_REQUIRED_TOP_KEYS: tuple[str, ...] = (
    "version",
    "card_label",
    "scene_trace_limit",
    "fields",
    "snapshot",
    "tiers",
    "state",
    "goal",
    "relation",
    "card_suggest",
    "proposals",
)
_ALLOWED_TOP_KEYS: frozenset[str] = frozenset(_REQUIRED_TOP_KEYS)

_REQUIRED_PROPOSALS_STR_KEYS: tuple[str, ...] = (
    "bond_new_label",
    "bond_new_direction_title",
    "bond_new_empty_value",
    "bond_new_address_note",
    "bond_new_already_exists_note",
    "bond_new_save_button",
    "bond_new_saved_toast",
    "core_draft_label",
    "core_draft_from_act_note",
    "core_draft_edit_hint",
    "core_draft_empty_preview",
    "core_draft_current_prefix",
    "core_draft_field_length_info",
    "core_draft_save_button",
    "core_draft_saved_toast",
    "quote_toggle_label",
    "ledger_character_pair_label",
)

_REQUIRED_CARD_SUGGEST_STR_KEYS: tuple[str, ...] = (
    "open_button_label",
    "review_button_label",
    "modal_title",
    "review_modal_title",
    "save_first_hint",
    "author_input_title",
    "author_input_label",
    "author_input_hint",
    "author_input_placeholder",
    "author_chars_count",
    "run_button_label",
    "running_button_label",
    "log_redacted_placeholder",
    "similar_title",
    "similar_hint",
    "similar_item_format",
    "directions_title",
    "directions_hint",
    "option_tab_label",
    "thin_tab_label",
    "thin_summary",
    "tab_issue_badge",
    "empty_field_placeholder",
    "current_field_prefix",
    "field_length_info",
    "over_cap_warning",
    "role_word_warning",
    "role_word_item_format",
    "apply_option_button",
    "apply_thin_button",
    "applied_button_label",
    "applied_toast",
    "filtered_title",
    "filtered_hint",
    "filtered_original_prefix",
    "routed_title",
    "routed_hint",
    "accept_routed_button",
    "accepting_routed_button",
    "routed_item_accepted_badge",
    "accept_routed_none_selected",
    "accept_routed_empty_text",
    "accept_routed_toast",
    "no_suggestion_toast",
    "close_button_label",
)
_REQUIRED_ROUTED_LABEL_KEYS: tuple[str, ...] = (
    "state",
    "goal",
    "fact",
    "bond",
    "bond_note",
    "foreshadow",
)
_REQUIRED_ROUTED_AUTOFILL_NOTE_KEYS: tuple[str, ...] = (
    "state",
    "goal",
    "fact",
    "bond_new",
    "bond_existing",
    "bond_invalid_with",
    "foreshadow",
)
_ALLOWED_CARD_SUGGEST_KEYS: frozenset[str] = frozenset(
    (
        "role_word_threshold",
        "role_words",
        "routed_labels",
        "routed_autofill_notes",
        *_REQUIRED_CARD_SUGGEST_STR_KEYS,
    )
)

_REQUIRED_FIELD_KEYS: tuple[str, ...] = (
    "key",
    "label",
    "hint",
    "tiers",
    "send_mode",
    "max_chars",
)
_ALLOWED_FIELD_KEYS: frozenset[str] = frozenset(
    (*_REQUIRED_FIELD_KEYS, "max_chars_female")
)
_FIELD_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_VALID_FIELD_TIERS: tuple[str, ...] = ("main", "support")
_VALID_SEND_MODES: frozenset[str] = frozenset({"always", "select", "pov_only"})

_REQUIRED_SNAPSHOT_KEYS: tuple[str, ...] = ("label", "hint", "max_chars")
_ALLOWED_SNAPSHOT_KEYS: frozenset[str] = frozenset(_REQUIRED_SNAPSHOT_KEYS)

_REQUIRED_TIER_KEYS: tuple[str, ...] = ("main", "support", "extra")
_ALLOWED_TIER_KEYS: frozenset[str] = frozenset(_REQUIRED_TIER_KEYS)
_REQUIRED_GOAL_STATUSES: tuple[str, ...] = ("achieved", "failed", "abandoned")

_SCHEMA_CACHE: dict[tuple[str, int], dict[str, Any]] = {}


def _clear_character_card_schema_cache() -> None:
    """Xóa bộ đệm cấu hình hồ sơ nhân vật (dùng trong kiểm thử)."""
    _SCHEMA_CACHE.clear()


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _require_non_empty_str(value: Any, key_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Khóa '{key_name}' phải là chuỗi.")
    normalized = _to_nfc(value)
    if not normalized.strip():
        raise ValueError(f"Khóa '{key_name}' không được để trống.")
    return normalized


def _require_str(value: Any, key_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Khóa '{key_name}' phải là chuỗi.")
    return _to_nfc(value)


def _require_positive_int(value: Any, key_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"Khóa '{key_name}' phải là số nguyên >= 1.")
    return int(value)


def _validate_tier_caps(
    raw_caps: Any,
    expected_tiers: list[str],
    key_prefix: str,
) -> dict[str, int]:
    if not isinstance(raw_caps, dict):
        raise ValueError(f"Khóa '{key_prefix}' phải là bảng.")
    expected_set = set(expected_tiers)
    actual_set = set(raw_caps.keys())
    missing = sorted(expected_set - actual_set)
    if missing:
        raise ValueError(f"Bảng '{key_prefix}' thiếu hạng '{missing[0]}'.")
    extra = sorted(actual_set - expected_set)
    if extra:
        raise ValueError(f"Bảng '{key_prefix}' chứa hạng không hợp lệ '{extra[0]}'.")
    return {
        tier: _require_positive_int(raw_caps[tier], f"{key_prefix}.{tier}")
        for tier in expected_tiers
    }


def _validate_and_normalize_schema(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Cấu hình hồ sơ nhân vật phải là bảng TOML hợp lệ.")

    for top_key in _REQUIRED_TOP_KEYS:
        if top_key not in raw:
            raise ValueError(f"Cấu hình hồ sơ nhân vật thiếu khóa '{top_key}'.")

    extra_top = sorted(set(raw.keys()) - _ALLOWED_TOP_KEYS)
    if extra_top:
        raise ValueError(
            f"Cấu hình hồ sơ nhân vật chứa khóa không hợp lệ '{extra_top[0]}'."
        )

    version = _require_positive_int(raw["version"], "version")
    card_label = _require_non_empty_str(raw["card_label"], "card_label")
    scene_trace_limit = _require_positive_int(
        raw["scene_trace_limit"], "scene_trace_limit"
    )

    # fields
    raw_fields = raw["fields"]
    if not isinstance(raw_fields, list) or not raw_fields:
        raise ValueError("Khóa 'fields' phải là danh sách không rỗng.")
    fields: list[dict[str, Any]] = []
    field_keys: set[str] = set()
    for idx, fld in enumerate(raw_fields):
        if not isinstance(fld, dict):
            raise ValueError(f"Mục 'fields[{idx}]' phải là bảng.")
        key_hint = fld.get("key", idx)
        for req_fk in _REQUIRED_FIELD_KEYS:
            if req_fk not in fld:
                raise ValueError(f"Mảng '{key_hint}' trong 'fields' thiếu khóa '{req_fk}'.")
        extra_fk = sorted(set(fld.keys()) - _ALLOWED_FIELD_KEYS)
        if extra_fk:
            raise ValueError(
                f"Mảng '{key_hint}' trong 'fields' chứa khóa không hợp lệ '{extra_fk[0]}'."
            )

        f_key = _require_non_empty_str(fld["key"], f"fields[{idx}].key")
        if not _FIELD_KEY_RE.fullmatch(f_key):
            raise ValueError(
                f"Khóa mảng '{f_key}' phải ở dạng snake_case ASCII (chữ thường, số, gạch dưới)."
            )
        if f_key == "snapshot":
            raise ValueError("Khóa 'snapshot' dành riêng cho hộp ba ý, không đặt trong 'fields'.")
        if f_key in field_keys:
            raise ValueError(f"Khóa mảng bị trùng trong 'fields': '{f_key}'.")
        field_keys.add(f_key)

        f_label = _require_non_empty_str(fld["label"], f"fields.{f_key}.label")
        f_hint = _require_non_empty_str(fld["hint"], f"fields.{f_key}.hint")

        raw_f_tiers = fld["tiers"]
        if not isinstance(raw_f_tiers, list) or not raw_f_tiers:
            raise ValueError(f"Khóa 'fields.{f_key}.tiers' phải là danh sách không rỗng.")
        f_tiers: list[str] = []
        f_tier_set: set[str] = set()
        for raw_tier in raw_f_tiers:
            t_norm = _require_non_empty_str(raw_tier, f"fields.{f_key}.tiers")
            if t_norm not in _VALID_FIELD_TIERS:
                raise ValueError(
                    f"Hạng '{t_norm}' trong 'fields.{f_key}.tiers' không hợp lệ."
                )
            if t_norm in f_tier_set:
                raise ValueError(
                    f"Hạng '{t_norm}' bị lặp trong 'fields.{f_key}.tiers'."
                )
            f_tier_set.add(t_norm)
            f_tiers.append(t_norm)

        f_send_mode = _require_non_empty_str(
            fld["send_mode"], f"fields.{f_key}.send_mode"
        )
        if f_send_mode not in _VALID_SEND_MODES:
            raise ValueError(
                f"Giá trị send_mode '{f_send_mode}' của mảng '{f_key}' không hợp lệ."
            )

        f_max_chars = _validate_tier_caps(
            fld["max_chars"], f_tiers, f"fields.{f_key}.max_chars"
        )

        field_entry: dict[str, Any] = {
            "key": f_key,
            "label": f_label,
            "hint": f_hint,
            "tiers": f_tiers,
            "send_mode": f_send_mode,
            "max_chars": f_max_chars,
        }
        if "max_chars_female" in fld:
            field_entry["max_chars_female"] = _validate_tier_caps(
                fld["max_chars_female"],
                f_tiers,
                f"fields.{f_key}.max_chars_female",
            )
        fields.append(field_entry)

    # snapshot
    raw_snapshot = raw["snapshot"]
    if not isinstance(raw_snapshot, dict):
        raise ValueError("Khóa 'snapshot' phải là bảng.")
    for req_sk in _REQUIRED_SNAPSHOT_KEYS:
        if req_sk not in raw_snapshot:
            raise ValueError(f"Khóa 'snapshot' thiếu '{req_sk}'.")
    extra_sk = sorted(set(raw_snapshot.keys()) - _ALLOWED_SNAPSHOT_KEYS)
    if extra_sk:
        raise ValueError(f"Khóa 'snapshot' chứa khóa không hợp lệ '{extra_sk[0]}'.")
    snapshot = {
        "label": _require_non_empty_str(raw_snapshot["label"], "snapshot.label"),
        "hint": _require_non_empty_str(raw_snapshot["hint"], "snapshot.hint"),
        "max_chars": _require_positive_int(
            raw_snapshot["max_chars"], "snapshot.max_chars"
        ),
    }

    # tiers
    raw_tiers = raw["tiers"]
    if not isinstance(raw_tiers, dict):
        raise ValueError("Khóa 'tiers' phải là bảng.")
    for req_tier in _REQUIRED_TIER_KEYS:
        if req_tier not in raw_tiers:
            raise ValueError(f"Khóa 'tiers' thiếu hạng '{req_tier}'.")
    extra_tiers = sorted(set(raw_tiers.keys()) - _ALLOWED_TIER_KEYS)
    if extra_tiers:
        raise ValueError(f"Khóa 'tiers' chứa hạng không hợp lệ '{extra_tiers[0]}'.")
    tiers: dict[str, dict[str, str]] = {}
    for tier_key in _REQUIRED_TIER_KEYS:
        tier_raw = raw_tiers[tier_key]
        if not isinstance(tier_raw, dict):
            raise ValueError(f"Hạng 'tiers.{tier_key}' phải là bảng.")
        if set(tier_raw.keys()) != {"label"}:
            missing_or_extra = sorted(set(tier_raw.keys()) ^ {"label"})
            raise ValueError(
                f"Hạng 'tiers.{tier_key}' chỉ được có khóa 'label' (lệch ở '{missing_or_extra[0]}')."
            )
        tiers[tier_key] = {
            "label": _require_non_empty_str(
                tier_raw["label"], f"tiers.{tier_key}.label"
            )
        }

    # state
    raw_state = raw["state"]
    if not isinstance(raw_state, dict):
        raise ValueError("Khóa 'state' phải là bảng.")
    for req_st in (
        "label",
        "note",
        "world_knowhow_section_label",
        "world_knowhow_section_note",
        "attrs",
    ):
        if req_st not in raw_state:
            raise ValueError(f"Khóa 'state' thiếu '{req_st}'.")
    st_label = _require_non_empty_str(raw_state["label"], "state.label")
    st_note = _require_str(raw_state["note"], "state.note")
    st_wk_label = _require_non_empty_str(
        raw_state["world_knowhow_section_label"],
        "state.world_knowhow_section_label",
    )
    st_wk_note = _require_str(
        raw_state["world_knowhow_section_note"],
        "state.world_knowhow_section_note",
    )
    raw_attrs = raw_state["attrs"]
    if not isinstance(raw_attrs, dict) or not raw_attrs:
        raise ValueError("Khóa 'state.attrs' phải là bảng không rỗng.")
    st_attrs: dict[str, str] = {}
    for a_key, a_val in raw_attrs.items():
        ak_norm = _require_non_empty_str(a_key, "state.attrs")
        st_attrs[ak_norm] = _require_non_empty_str(a_val, f"state.attrs.{ak_norm}")
    state = {
        "label": st_label,
        "note": st_note,
        "world_knowhow_section_label": st_wk_label,
        "world_knowhow_section_note": st_wk_note,
        "attrs": st_attrs,
    }

    # goal
    raw_goal = raw["goal"]
    if not isinstance(raw_goal, dict):
        raise ValueError("Khóa 'goal' phải là bảng.")
    for req_gl in ("label", "note", "status_labels"):
        if req_gl not in raw_goal:
            raise ValueError(f"Khóa 'goal' thiếu '{req_gl}'.")
    gl_label = _require_non_empty_str(raw_goal["label"], "goal.label")
    gl_note = _require_str(raw_goal["note"], "goal.note")
    raw_statuses = raw_goal["status_labels"]
    if not isinstance(raw_statuses, dict) or not raw_statuses:
        raise ValueError("Khóa 'goal.status_labels' phải là bảng không rỗng.")
    for req_st_k in _REQUIRED_GOAL_STATUSES:
        if req_st_k not in raw_statuses:
            raise ValueError(f"Khóa 'goal.status_labels' thiếu '{req_st_k}'.")
    gl_statuses: dict[str, str] = {}
    for s_key, s_val in raw_statuses.items():
        sk_norm = _require_non_empty_str(s_key, "goal.status_labels")
        gl_statuses[sk_norm] = _require_non_empty_str(
            s_val, f"goal.status_labels.{sk_norm}"
        )
    goal = {"label": gl_label, "note": gl_note, "status_labels": gl_statuses}

    # relation
    raw_relation = raw["relation"]
    if not isinstance(raw_relation, dict):
        raise ValueError("Khóa 'relation' phải là bảng.")
    if "warmth_labels" in raw_relation:
        raise ValueError("Khóa 'relation.warmth_labels' đã bị bỏ.")
    required_relation_str_keys = (
        "label",
        "note",
        "shared_history_label",
        "shared_history_hint",
        "bond_role_label",
        "bond_role_hint",
        "attitude_label",
        "attitude_hint",
        "address_label",
    )
    for req_rel in required_relation_str_keys:
        if req_rel not in raw_relation:
            raise ValueError(f"Khóa 'relation' thiếu '{req_rel}'.")
    relation: dict[str, str] = {}
    for req_rel in required_relation_str_keys:
        if req_rel == "note":
            relation[req_rel] = _require_str(raw_relation[req_rel], "relation.note")
        else:
            relation[req_rel] = _require_non_empty_str(
                raw_relation[req_rel], f"relation.{req_rel}"
            )

    return {
        "version": version,
        "card_label": card_label,
        "scene_trace_limit": scene_trace_limit,
        "fields": fields,
        "snapshot": snapshot,
        "tiers": tiers,
        "state": state,
        "goal": goal,
        "relation": relation,
        "card_suggest": _validate_card_suggest_section(raw["card_suggest"]),
        "proposals": _validate_str_subtable(
            raw["proposals"],
            "proposals",
            _REQUIRED_PROPOSALS_STR_KEYS,
        ),
    }


def _validate_str_subtable(
    raw_table: Any,
    section_name: str,
    required_keys: tuple[str, ...],
) -> dict[str, str]:
    if not isinstance(raw_table, dict):
        raise ValueError(f"Khóa '{section_name}' phải là bảng.")
    for req_key in required_keys:
        if req_key not in raw_table:
            raise ValueError(f"Khóa '{section_name}' thiếu '{req_key}'.")
    extra = sorted(set(raw_table.keys()) - set(required_keys))
    if extra:
        raise ValueError(f"Khóa '{section_name}' chứa khóa không hợp lệ '{extra[0]}'.")
    return {
        req_key: _require_non_empty_str(raw_table[req_key], f"{section_name}.{req_key}")
        for req_key in required_keys
    }


def _validate_card_suggest_section(raw_cs: Any) -> dict[str, Any]:
    if not isinstance(raw_cs, dict):
        raise ValueError("Khóa 'card_suggest' phải là bảng.")
    for req_key in ("role_word_threshold", "role_words", "routed_labels", "routed_autofill_notes", *_REQUIRED_CARD_SUGGEST_STR_KEYS):
        if req_key not in raw_cs:
            raise ValueError(f"Khóa 'card_suggest' thiếu '{req_key}'.")
    extra_cs = sorted(set(raw_cs.keys()) - _ALLOWED_CARD_SUGGEST_KEYS)
    if extra_cs:
        raise ValueError(f"Khóa 'card_suggest' chứa khóa không hợp lệ '{extra_cs[0]}'.")

    threshold = _require_positive_int(
        raw_cs["role_word_threshold"],
        "card_suggest.role_word_threshold",
    )
    raw_words = raw_cs["role_words"]
    if not isinstance(raw_words, list):
        raise ValueError("Khóa 'card_suggest.role_words' phải là danh sách chuỗi.")
    role_words: list[str] = []
    seen_words: set[str] = set()
    for idx, item in enumerate(raw_words):
        word_norm = _require_non_empty_str(
            item, f"card_suggest.role_words[{idx}]"
        ).strip().casefold()
        if word_norm not in seen_words:
            seen_words.add(word_norm)
            role_words.append(word_norm)

    result: dict[str, Any] = {
        "role_word_threshold": threshold,
        "role_words": role_words,
        "routed_labels": _validate_str_subtable(
            raw_cs["routed_labels"],
            "card_suggest.routed_labels",
            _REQUIRED_ROUTED_LABEL_KEYS,
        ),
        "routed_autofill_notes": _validate_str_subtable(
            raw_cs["routed_autofill_notes"],
            "card_suggest.routed_autofill_notes",
            _REQUIRED_ROUTED_AUTOFILL_NOTE_KEYS,
        ),
    }
    for req_key in _REQUIRED_CARD_SUGGEST_STR_KEYS:
        result[req_key] = _require_non_empty_str(
            raw_cs[req_key],
            f"card_suggest.{req_key}",
        )
    return result


def load_character_card_schema(path: Path | str | None = None) -> dict[str, Any]:
    """Đọc, kiểm khuôn và trả về từ điển cấu hình hồ sơ nhân vật (được đệm theo mtime)."""
    target_path = Path(path) if path is not None else _DEFAULT_SCHEMA_PATH
    resolved_key = str(target_path.resolve())
    try:
        mtime_ns = target_path.stat().st_mtime_ns
    except OSError as err:
        from app.api import _tag_error

        raise _tag_error(
            ValueError(
                f"Không đọc được file cấu hình hồ sơ nhân vật '{target_path}': {err}"
            ),
            "er_app_file_broken",
        ) from err

    cache_key = (resolved_key, mtime_ns)
    cached = _SCHEMA_CACHE.get(cache_key)
    if cached is not None:
        return copy.deepcopy(cached)

    try:
        content = target_path.read_text(encoding="utf-8")
        raw_data = tomllib.loads(content)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as err:
        from app.api import _tag_error

        raise _tag_error(
            ValueError(
                f"File cấu hình hồ sơ nhân vật '{target_path}' không hợp lệ: {err}"
            ),
            "er_app_file_broken",
        ) from err

    try:
        normalized = _validate_and_normalize_schema(raw_data)
    except ValueError as err:
        from app.api import _tag_error

        raise _tag_error(err, "er_app_file_broken")
    _SCHEMA_CACHE[cache_key] = normalized
    return copy.deepcopy(normalized)


def _snapshot_prompt_label(schema: dict[str, Any]) -> str:
    """Giữ nguyên nhãn trong gói AI khi đổi tên ô trên màn hình ở GĐ8b."""
    label = (schema.get("snapshot") or {}).get("label")
    return "Hộp ba ý" if not label or label == "Phác họa ngắn" else str(label)
