"""Đọc bảng tham chiếu xưng hô (address_reference.json) và tra gợi ý theo bối cảnh, quan hệ, giới tính, tuổi."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import re
import sqlite3
from typing import Any
import unicodedata

from app.storage import get_book
from app.world.relation import list_relations
from app.world.setting_profile import (
    VALID_CULTURAL_SPHERES,
    VALID_STORY_ELEMENTS,
    VALID_TEMPORAL_ERAS,
    VALID_WORLD_RULE_MODES,
    get_setting_profile,
)

_DEFAULT_REFERENCE_PATH = Path(__file__).resolve().parent / "address_reference.json"

_VALID_LEVELS: frozenset[str] = frozenset({"natural", "restrained", "avoid"})
_VALID_AGE_RULES: frozenset[str] = frozenset(
    {
        "speaker_older",
        "speaker_younger",
        "same_age",
        "speaker_generation_older",
        "speaker_generation_younger",
    }
)
_VALID_CHOICE_GENDERS: frozenset[str] = frozenset({"male", "female"})

# Vai dưới -> các vai trên trong nhà, dùng luôn làm từ xưng hô.
_KIN_ELDERS: dict[str, frozenset[str]] = {
    "con": frozenset({"bố", "mẹ", "cha"}),
    "cháu": frozenset(
        {"ông", "bà", "bác", "bá", "chú", "thím", "cô", "dì", "cậu", "mợ", "dượng"}
    ),
    "em": frozenset({"anh", "chị"}),
}
# Đã gọi nhau bằng các từ này thì chiều ngược lại là chính cặp từ ấy đổi chỗ.
_KIN_TERMS: frozenset[str] = frozenset(_KIN_ELDERS).union(*_KIN_ELDERS.values())
# Từ của bối cảnh Trung Hoa xưa ứng với vai ghi bằng lời thường.
_SINO_KIN_TERMS: dict[str, str] = {
    "bác": "bá phụ",
    "chú": "thúc phụ",
    "cô": "cô mẫu",
    "cậu": "cữu phụ",
    "dì": "di mẫu",
}
_SWORN_ELDERS: dict[str, str] = {"male": "huynh", "female": "tỷ"}
_SWORN_YOUNGERS: dict[str, str] = {"male": "đệ", "female": "muội"}
_SWORN_TERMS: frozenset[str] = frozenset({*_SWORN_ELDERS.values(), *_SWORN_YOUNGERS.values()})
_STRANGER_ROLES: frozenset[str] = frozenset({"người lạ", "người mới quen"})

_MAX_SUGGESTIONS = 3
_SAME_AGE_DIFF = 3

_REFERENCE_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}


def _clear_address_reference_cache() -> None:
    _REFERENCE_CACHE.clear()


def _normalize_for_match(text: str) -> str:
    nfc = unicodedata.normalize("NFC", text).casefold()
    return re.sub(r"\s+", " ", nfc).strip()


def _find_first_syllable_pos(haystack_norm: str, needle_norm: str) -> int | None:
    if not haystack_norm or not needle_norm:
        return None
    pattern = r"(?<!\w)" + re.escape(needle_norm) + r"(?!\w)"
    match = re.search(pattern, haystack_norm)
    return match.start() if match is not None else None


def _contains_whole_syllable(haystack_norm: str, needle_norm: str) -> bool:
    return _find_first_syllable_pos(haystack_norm, needle_norm) is not None


def _validate_axes_list(
    raw_value: Any,
    valid_set: frozenset[str] | tuple[str, ...],
    field_name: str,
    owner_label: str,
) -> list[str]:
    if not isinstance(raw_value, list) or not raw_value:
        raise ValueError(f"{owner_label}: '{field_name}' phải là danh sách khác rỗng.")
    out: list[str] = []
    for item in raw_value:
        if not isinstance(item, str) or (item != "*" and item not in valid_set):
            raise ValueError(f"{owner_label}: giá trị '{field_name}' không hợp lệ: {item!r}.")
        out.append(item)
    return out


def _validate_choices_list(
    raw_value: Any,
    field_name: str,
    code: str,
    *,
    require_non_empty: bool,
) -> list[dict[str, str]]:
    if not isinstance(raw_value, list):
        raise ValueError(f"Dòng {code}: '{field_name}' phải là danh sách.")
    if require_non_empty and not raw_value:
        raise ValueError(f"Dòng {code}: '{field_name}' không được rỗng.")
    out: list[dict[str, str]] = []
    for item in raw_value:
        if not isinstance(item, dict) or not isinstance(item.get("term"), str):
            raise ValueError(f"Dòng {code}: mục trong '{field_name}' không hợp lệ.")
        term = unicodedata.normalize("NFC", item["term"]).strip()
        if not term:
            raise ValueError(f"Dòng {code}: từ trong '{field_name}' không được rỗng.")
        cleaned: dict[str, str] = {"term": term}
        if "gender" in item and item["gender"] is not None:
            g = item["gender"]
            if g not in _VALID_CHOICE_GENDERS:
                raise ValueError(f"Dòng {code}: giới tính '{g}' trong '{field_name}' không hợp lệ.")
            cleaned["gender"] = g
        out.append(cleaned)
    return out


def _validate_age_ladder(raw_ladder: Any) -> None:
    if not isinstance(raw_ladder, list) or not raw_ladder:
        raise ValueError("address_reference.json: 'age_ladder' phải là danh sách khác rỗng.")
    for idx, rung in enumerate(raw_ladder):
        if not isinstance(rung, dict):
            raise ValueError(f"age_ladder[{idx}] phải là đối tượng.")
        min_gap = rung.get("min_gap")
        if isinstance(min_gap, bool) or not isinstance(min_gap, int) or min_gap < 0:
            raise ValueError(f"age_ladder[{idx}]: 'min_gap' không hợp lệ.")
        max_gap = rung.get("max_gap")
        if max_gap is not None:
            if isinstance(max_gap, bool) or not isinstance(max_gap, int) or max_gap < min_gap:
                raise ValueError(f"age_ladder[{idx}]: 'max_gap' không hợp lệ.")
        label = f"age_ladder[{idx}]"
        _validate_choices_list(
            rung.get("older_terms"), "older_terms", label, require_non_empty=True
        )
        _validate_choices_list(
            rung.get("younger_terms"), "younger_terms", label, require_non_empty=True
        )


def _validate_reference_data(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("address_reference.json phải là đối tượng JSON.")
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError("address_reference.json: 'version' phải là số nguyên >= 1.")

    gen_gap = data.get("generation_min_gap")
    if isinstance(gen_gap, bool) or not isinstance(gen_gap, int) or gen_gap < 1:
        raise ValueError("address_reference.json: 'generation_min_gap' phải là số nguyên >= 1.")
    _validate_age_ladder(data.get("age_ladder"))

    raw_rules = data.get("inherit_rules")
    if not isinstance(raw_rules, list):
        raise ValueError("address_reference.json: 'inherit_rules' phải là danh sách.")
    for idx, rule in enumerate(raw_rules):
        if not isinstance(rule, dict):
            raise ValueError(f"inherit_rules[{idx}] phải là đối tượng.")
        label = f"inherit_rules[{idx}]"
        _validate_axes_list(
            rule.get("cultural_sphere"), VALID_CULTURAL_SPHERES, "cultural_sphere", label
        )
        _validate_axes_list(
            rule.get("temporal_era"), VALID_TEMPORAL_ERAS, "temporal_era", label
        )
        _validate_axes_list(
            rule.get("world_rule_mode"), VALID_WORLD_RULE_MODES, "world_rule_mode", label
        )
        for key in ("from_blocks", "groups"):
            val = rule.get(key)
            if not isinstance(val, list) or not val or not all(
                isinstance(x, str) and x.strip() for x in val
            ):
                raise ValueError(f"{label}: '{key}' phải là danh sách chuỗi khác rỗng.")

    raw_rows = data.get("rows")
    if not isinstance(raw_rows, list) or not raw_rows:
        raise ValueError("address_reference.json: 'rows' phải là danh sách khác rỗng.")

    seen_codes: set[str] = set()
    for idx, row in enumerate(raw_rows):
        if not isinstance(row, dict):
            raise ValueError(f"rows[{idx}] phải là đối tượng.")
        code = row.get("code")
        if not isinstance(code, str) or not code.strip():
            raise ValueError(f"rows[{idx}]: thiếu 'code'.")
        if code in seen_codes:
            raise ValueError(f"Trùng mã dòng '{code}' trong address_reference.json.")
        seen_codes.add(code)

        level = row.get("level")
        if level not in _VALID_LEVELS:
            raise ValueError(f"Dòng {code}: 'level' không hợp lệ: {level!r}.")

        _validate_axes_list(
            row.get("cultural_sphere"), VALID_CULTURAL_SPHERES, "cultural_sphere", code
        )
        _validate_axes_list(
            row.get("temporal_era"), VALID_TEMPORAL_ERAS, "temporal_era", code
        )
        _validate_axes_list(
            row.get("world_rule_mode"), VALID_WORLD_RULE_MODES, "world_rule_mode", code
        )
        _validate_axes_list(
            row.get("story_elements"), VALID_STORY_ELEMENTS, "story_elements", code
        )

        for str_key in (
            "block",
            "group",
            "speaker_label",
            "listener_label",
            "condition",
            "use_when",
            "avoid_when",
            "variants_text",
            "source",
            "usage_note",
        ):
            if not isinstance(row.get(str_key), str):
                raise ValueError(f"Dòng {code}: '{str_key}' phải là chuỗi.")
        if len(row["usage_note"]) > 400:
            raise ValueError(f"Dòng {code}: 'usage_note' vượt 400 ký tự.")

        if "age_rule" in row and row["age_rule"] is not None:
            if row["age_rule"] not in _VALID_AGE_RULES:
                raise ValueError(f"Dòng {code}: 'age_rule' không hợp lệ: {row['age_rule']!r}.")
        for bool_key in ("age_based", "age_fallback"):
            if bool_key in row and not isinstance(row[bool_key], bool):
                raise ValueError(f"Dòng {code}: '{bool_key}' phải là kiểu bool.")
        if "max_age" in row and row["max_age"] is not None:
            if isinstance(row["max_age"], bool) or not isinstance(row["max_age"], int) or row["max_age"] < 0:
                raise ValueError(f"Dòng {code}: 'max_age' phải là số nguyên >= 0.")

        is_avoid = level == "avoid"
        _validate_choices_list(
            row.get("self_term_choices"),
            "self_term_choices",
            code,
            require_non_empty=not is_avoid,
        )
        _validate_choices_list(
            row.get("listener_term_choices"),
            "listener_term_choices",
            code,
            require_non_empty=not is_avoid,
        )

        for var_key in ("self_term_variants", "listener_term_variants"):
            validated_vars = _validate_choices_list(
                row.get(var_key),
                var_key,
                code,
                require_non_empty=False,
            )
            if len(validated_vars) > 10:
                raise ValueError(f"Dòng {code}: '{var_key}' tối đa 10 mục.")
            for item in validated_vars:
                if len(item["term"]) > 30:
                    raise ValueError(
                        f"Dòng {code}: biến thể trong '{var_key}' vượt 30 ký tự: {item['term']!r}."
                    )

        for kw_key in ("speaker_keywords", "listener_keywords"):
            kws = row.get(kw_key)
            if not isinstance(kws, list) or not all(
                isinstance(k, str) and k.strip() for k in kws
            ):
                raise ValueError(f"Dòng {code}: '{kw_key}' phải là danh sách chuỗi khác rỗng.")
        if not is_avoid and len(row["speaker_keywords"]) < 1:
            raise ValueError(f"Dòng {code}: dòng không tránh phải có ít nhất một 'speaker_keywords'.")

    return data


def load_address_reference(path: Path | None = None) -> dict[str, Any]:
    """Đọc và kiểm khuôn bảng tham chiếu xưng hô từ address_reference.json (đệm trong bộ nhớ)."""
    target = (path or _DEFAULT_REFERENCE_PATH).resolve()
    cache_key = str(target)
    mtime_ns = target.stat().st_mtime_ns
    cached = _REFERENCE_CACHE.get(cache_key)
    if cached is not None and cached[0] == mtime_ns:
        return copy.deepcopy(cached[1])

    try:
        raw_text = target.read_text(encoding="utf-8")
        parsed = json.loads(raw_text)
        validated = _validate_reference_data(parsed)
    except ValueError as err:
        from app.api import _tag_error

        raise _tag_error(err, "er_app_file_broken")
    _REFERENCE_CACHE[cache_key] = (mtime_ns, validated)
    return copy.deepcopy(validated)


def _axes_match(
    book_profile: dict[str, Any],
    cultural_sphere_list: list[str],
    temporal_era_list: list[str],
    world_rule_mode_list: list[str],
) -> bool:
    pairs = (
        (book_profile.get("cultural_sphere"), cultural_sphere_list),
        (book_profile.get("temporal_era"), temporal_era_list),
        (book_profile.get("world_rule_mode"), world_rule_mode_list),
    )
    for book_val, allowed in pairs:
        if allowed == ["*"]:
            continue
        if book_val is None or book_val not in allowed:
            return False
    return True


def _clean_display_text(text: str) -> str:
    """Đổi bốn mã hoàn cảnh cũ và bỏ dấu ` cho chữ hiện với tác giả."""
    cleaned = text.replace("`", "")
    for old, new in (
        ("default", "thường ngày"),
        ("private", "riêng tư"),
        ("public", "nơi đông người"),
        ("angry", "khi giận"),
    ):
        cleaned = re.sub(rf"\b{old}\b", new, cleaned)
    return unicodedata.normalize("NFC", cleaned)


def _is_placeholder_term(term: str) -> bool:
    norm = _normalize_for_match(term)
    return norm in {"chức danh", "mã hiệu", "tên hệ thống"} or "[" in term or "+" in term


def _resolve_terms_for_side(
    choices: list[dict[str, Any]],
    variants: list[dict[str, Any]],
    character_name: str,
    character_gender: str | None = None,
) -> tuple[list[str], list[str], str, list[str], list[str]]:
    """Thay chữ giữ chỗ 'tên', chọn từ chính không giữ chỗ và tách lựa chọn/biến thể còn lại."""
    resolved_choices: list[str] = []
    seen_choices: set[str] = set()
    for ch in choices:
        term = unicodedata.normalize("NFC", str(ch["term"])).strip()
        if _normalize_for_match(term) == "tên" and character_name:
            term = character_name
        key = _normalize_for_match(term)
        if key and key not in seen_choices:
            seen_choices.add(key)
            resolved_choices.append(term)

    filtered_variants = _filter_choices_by_gender(variants, character_gender)
    resolved_variants: list[str] = []
    seen_variants: set[str] = set()
    for raw_var in filtered_variants:
        var = unicodedata.normalize("NFC", str(raw_var["term"])).strip()
        if _normalize_for_match(var) == "tên" and character_name:
            var = character_name
        key = _normalize_for_match(var)
        if key and key not in seen_variants:
            seen_variants.add(key)
            resolved_variants.append(var)

    primary_idx = next(
        (idx for idx, term in enumerate(resolved_choices) if not _is_placeholder_term(term)),
        None,
    )
    if primary_idx is None:
        primary_term = ""
        other_terms = list(resolved_choices)
    else:
        primary_term = resolved_choices[primary_idx]
        other_terms = [
            term for idx, term in enumerate(resolved_choices) if idx != primary_idx
        ]

    primary_key = _normalize_for_match(primary_term) if primary_term else ""
    final_variants = [
        v for v in resolved_variants if not primary_key or _normalize_for_match(v) != primary_key
    ]
    return resolved_choices, resolved_variants, primary_term, other_terms, final_variants


def _load_active_character(
    connection: sqlite3.Connection,
    book_id: int,
    character_id: Any,
    label_vi: str,
) -> dict[str, Any]:
    if isinstance(character_id, bool) or not isinstance(character_id, int):
        raise ValueError(f"{label_vi} không hợp lệ: '{character_id}'.")
    row = connection.execute(
        "SELECT id, book_id, name, gender, age, deleted FROM character WHERE id = ?",
        (character_id,),
    ).fetchone()
    if row is None or int(row[1]) != book_id or int(row[5]) != 0:
        raise ValueError(f"{label_vi} không hợp lệ: '{character_id}'.")
    return {
        "id": int(row[0]),
        "name": unicodedata.normalize("NFC", str(row[2] or "")).strip(),
        "gender": row[3],
        "age": int(row[4]) if row[4] is not None else None,
    }


def _resolve_bond_roles(
    connection: sqlite3.Connection,
    book_id: int,
    speaker_character_id: int,
    listener_character_id: int,
) -> tuple[str, str, bool]:
    """Trả (vai của người nói, vai của người nghe, thiếu bond_role hay không)."""
    open_ab = list_relations(
        connection,
        book_id,
        from_character_id=speaker_character_id,
        to_character_id=listener_character_id,
        open_only=True,
    )
    ab_role = (open_ab[-1].get("bond_role") or "").strip() if open_ab else ""
    if ab_role:
        if "—" in ab_role:
            left, right = ab_role.split("—", 1)
            return left.strip(), right.strip(), False
        return ab_role, "", False

    open_ba = list_relations(
        connection,
        book_id,
        from_character_id=listener_character_id,
        to_character_id=speaker_character_id,
        open_only=True,
    )
    ba_role = (open_ba[-1].get("bond_role") or "").strip() if open_ba else ""
    if ba_role:
        if "—" in ba_role:
            left, right = ba_role.split("—", 1)
            return right.strip(), left.strip(), False
        return "", ba_role, False

    return "", "", True


def _filter_choices_by_gender(
    choices: list[dict[str, Any]],
    gender: str | None,
) -> list[dict[str, Any]]:
    if gender not in ("male", "female"):
        return list(choices)
    return [c for c in choices if c.get("gender") is None or c.get("gender") == gender]


def _age_rule_satisfied(
    age_rule: str | None,
    speaker_age: int | None,
    listener_age: int | None,
    generation_min_gap: int = 15,
) -> bool:
    if age_rule is None or speaker_age is None or listener_age is None:
        return True
    if age_rule == "speaker_older":
        return speaker_age > listener_age
    if age_rule == "speaker_younger":
        return speaker_age < listener_age
    if age_rule == "same_age":
        return abs(speaker_age - listener_age) <= _SAME_AGE_DIFF
    if age_rule == "speaker_generation_older":
        return (speaker_age - listener_age) >= generation_min_gap
    if age_rule == "speaker_generation_younger":
        return (listener_age - speaker_age) >= generation_min_gap
    return True


def _max_age_satisfied(
    max_age: int | None,
    speaker_age: int | None,
    listener_age: int | None,
) -> bool:
    if max_age is None or speaker_age is None or listener_age is None:
        return True
    return speaker_age <= max_age and listener_age <= max_age


def _find_age_ladder_rung(
    age_ladder: list[dict[str, Any]],
    gap: int,
) -> dict[str, Any] | None:
    for rung in age_ladder:
        min_gap = int(rung["min_gap"])
        max_gap = rung.get("max_gap")
        if gap >= min_gap and (max_gap is None or gap <= int(max_gap)):
            return rung
    return None


def _reorder_side_by_ladder(
    side_choices: list[dict[str, Any]],
    side_gender: str | None,
    ladder_choices: list[dict[str, Any]],
    all_ladder_terms_norm: set[str],
) -> list[dict[str, Any]] | None:
    uses_ladder = any(
        _normalize_for_match(ch["term"]) in all_ladder_terms_norm
        for ch in side_choices
    )
    if not uses_ladder:
        return side_choices

    allowed_choices = _filter_choices_by_gender(ladder_choices, side_gender)
    allowed_norm = {_normalize_for_match(ch["term"]) for ch in allowed_choices}
    pick_idx = next(
        (
            idx
            for idx, ch in enumerate(side_choices)
            if _normalize_for_match(ch["term"]) in allowed_norm
        ),
        None,
    )
    if pick_idx is None:
        return None
    if pick_idx == 0:
        return side_choices
    return [side_choices[pick_idx]] + [
        ch for idx, ch in enumerate(side_choices) if idx != pick_idx
    ]


def _apply_age_ladder_to_choices(
    filtered_self: list[dict[str, Any]],
    filtered_listener: list[dict[str, Any]],
    speaker: dict[str, Any],
    listener: dict[str, Any],
    age_ladder: list[dict[str, Any]],
    all_ladder_terms_norm: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
    speaker_age = speaker["age"]
    listener_age = listener["age"]
    if speaker_age is None or listener_age is None:
        return filtered_self, filtered_listener

    gap = abs(listener_age - speaker_age)
    rung = _find_age_ladder_rung(age_ladder, gap)
    if rung is None:
        return None

    speaker_ladder = rung["older_terms"] if speaker_age >= listener_age else rung["younger_terms"]
    listener_ladder = rung["older_terms"] if listener_age >= speaker_age else rung["younger_terms"]

    new_self = _reorder_side_by_ladder(
        filtered_self, speaker["gender"], speaker_ladder, all_ladder_terms_norm
    )
    if new_self is None:
        return None
    new_listener = _reorder_side_by_ladder(
        filtered_listener, listener["gender"], listener_ladder, all_ladder_terms_norm
    )
    if new_listener is None:
        return None
    return new_self, new_listener


def _row_context_match(
    profile: dict[str, Any],
    active_inherit_rules: list[dict[str, Any]],
    row: dict[str, Any],
) -> int | None:
    """Trả 0 nếu dòng khớp thẳng, 1 trở lên nếu khớp nhờ luật thừa kế thứ mấy, None nếu không khớp."""
    story_elements = row["story_elements"]
    if story_elements != ["*"] and not set(story_elements) & set(profile["story_elements"] or []):
        return None
    if _axes_match(
        profile,
        row["cultural_sphere"],
        row["temporal_era"],
        row["world_rule_mode"],
    ):
        return 0
    for rank, rule in enumerate(active_inherit_rules, start=1):
        if row["block"] in rule["from_blocks"] and (
            rule["groups"] == ["*"] or row["group"] in rule["groups"]
        ):
            return rank
    return None


def _is_context_specific(row: dict[str, Any]) -> bool:
    return row["world_rule_mode"] != ["*"] or row["story_elements"] != ["*"]


def _prepare_row_choices(
    row: dict[str, Any],
    speaker: dict[str, Any],
    listener: dict[str, Any],
    generation_min_gap: int,
    age_ladder: list[dict[str, Any]],
    all_ladder_terms_norm: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
    filtered_self = _filter_choices_by_gender(row["self_term_choices"], speaker["gender"])
    filtered_listener = _filter_choices_by_gender(row["listener_term_choices"], listener["gender"])
    if not filtered_self or not filtered_listener:
        return None

    if not _age_rule_satisfied(
        row.get("age_rule"), speaker["age"], listener["age"], generation_min_gap
    ):
        return None
    if not _max_age_satisfied(row.get("max_age"), speaker["age"], listener["age"]):
        return None

    if row.get("age_based") is True:
        return _apply_age_ladder_to_choices(
            filtered_self,
            filtered_listener,
            speaker,
            listener,
            age_ladder,
            all_ladder_terms_norm,
        )
    return filtered_self, filtered_listener


def _put_named_term_first(
    choices: list[dict[str, Any]], role_norm: str
) -> list[dict[str, Any]]:
    """Vai đã gọi tên sẵn ("dì út", "cậu ruột") thì từ ấy đứng trước các từ khác của dòng."""
    sino_term = _SINO_KIN_TERMS.get(role_norm.split(" ", 1)[0])
    return sorted(
        choices,
        key=lambda ch: ch["term"] != sino_term
        and _find_first_syllable_pos(role_norm, _normalize_for_match(ch["term"])) != 0,
    )


def _row_term_sets_norm(
    self_choices: list[dict[str, Any]],
    listener_choices: list[dict[str, Any]],
    self_variants: list[dict[str, Any]],
    listener_variants: list[dict[str, Any]],
) -> tuple[set[str], set[str]]:
    self_set = {_normalize_for_match(c["term"]) for c in self_choices}
    self_set.update(_normalize_for_match(v["term"]) for v in self_variants)
    listener_set = {_normalize_for_match(c["term"]) for c in listener_choices}
    listener_set.update(_normalize_for_match(v["term"]) for v in listener_variants)
    return self_set, listener_set


def suggest_address_terms(
    connection: sqlite3.Connection,
    book_id: int,
    speaker_character_id: int,
    listener_character_id: int,
    self_term: str | None = None,
    listener_term: str | None = None,
    *,
    _roles: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """Tra gợi ý xưng hô cho một chiều A → B từ bảng tham chiếu (chỉ đọc).

    _roles (vai người nói, vai người nghe) dùng thay quan hệ đã ghi; để trống cả hai thì chọn theo tuổi.
    """
    if get_book(connection, book_id) is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    speaker = _load_active_character(
        connection, book_id, speaker_character_id, "Người nói"
    )
    listener = _load_active_character(
        connection, book_id, listener_character_id, "Người nghe"
    )
    if speaker["id"] == listener["id"]:
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Người nói và người nghe phải là hai nhân vật khác nhau."),
            "er_same_person",
        )

    if (self_term is None) != (listener_term is None):
        raise ValueError("Cần truyền đủ cả self_term và listener_term khi đối chiếu.")
    if self_term is not None and (not isinstance(self_term, str) or not isinstance(listener_term, str)):
        raise ValueError("self_term và listener_term phải là chuỗi.")

    check_terms = self_term is not None and listener_term is not None
    profile = get_setting_profile(connection, book_id)
    speaker_role, listener_role, missing_bond_role = _resolve_bond_roles(
        connection, book_id, speaker["id"], listener["id"]
    )
    if _roles is not None:
        speaker_role, listener_role = _roles
        missing_bond_role = not any(_roles)
    both_have_age = speaker["age"] is not None and listener["age"] is not None

    if (missing_bond_role or not _normalize_for_match(speaker_role)) and not both_have_age:
        result: dict[str, Any] = {
            "suggestions": [],
            "missing_bond_role": missing_bond_role,
            "age_fallback": False,
        }
        if check_terms:
            result["in_reference"] = False
            result["avoid_matches"] = []
        return result

    speaker_role_norm = _normalize_for_match(speaker_role)
    listener_role_norm = _normalize_for_match(listener_role)

    reference = load_address_reference()
    generation_min_gap = int(reference["generation_min_gap"])
    age_ladder = reference["age_ladder"]
    all_ladder_terms_norm: set[str] = set()
    for rung in age_ladder:
        for ch in (*rung["older_terms"], *rung["younger_terms"]):
            all_ladder_terms_norm.add(_normalize_for_match(ch["term"]))

    active_inherit_rules = [
        rule
        for rule in reference["inherit_rules"]
        if _axes_match(
            profile,
            rule["cultural_sphere"],
            rule["temporal_era"],
            rule["world_rule_mode"],
        )
    ]

    norm_check_self = _normalize_for_match(self_term) if check_terms else ""
    norm_check_listener = _normalize_for_match(listener_term) if check_terms else ""

    candidates: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    avoid_matches: list[dict[str, Any]] = []

    if speaker_role_norm:
        for row_idx, row in enumerate(reference["rows"]):
            context_rank = _row_context_match(profile, active_inherit_rules, row)
            if context_rank is None:
                continue

            matched_kws: list[tuple[str, int]] = []
            for kw in row["speaker_keywords"]:
                pos = _find_first_syllable_pos(speaker_role_norm, _normalize_for_match(kw))
                if pos is not None:
                    matched_kws.append((kw, pos))
            if not matched_kws:
                continue

            if row["level"] == "avoid":
                if check_terms:
                    s_set, l_set = _row_term_sets_norm(
                        row["self_term_choices"],
                        row["listener_term_choices"],
                        row["self_term_variants"],
                        row["listener_term_variants"],
                    )
                    if norm_check_self in s_set and norm_check_listener in l_set:
                        avoid_matches.append(
                            {
                                "code": row["code"],
                                "speaker_label": _clean_display_text(row["speaker_label"]),
                                "listener_label": _clean_display_text(row["listener_label"]),
                                "condition": _clean_display_text(row["condition"]),
                                "avoid_when": _clean_display_text(row["avoid_when"]),
                            }
                        )
                continue

            prepared = _prepare_row_choices(
                row, speaker, listener, generation_min_gap, age_ladder, all_ladder_terms_norm
            )
            if prepared is None:
                continue
            filtered_self, filtered_listener = prepared
            if row.get("age_based") is not True:
                filtered_self = _put_named_term_first(filtered_self, speaker_role_norm)
                filtered_listener = _put_named_term_first(filtered_listener, listener_role_norm)

            listener_matched = bool(
                listener_role_norm
                and any(
                    _contains_whole_syllable(listener_role_norm, _normalize_for_match(kw))
                    for kw in row["listener_keywords"]
                )
            )
            earliest_speaker_pos = min(pos for _, pos in matched_kws)
            max_speaker_syllables = max(
                len(_normalize_for_match(kw).split()) for kw, _ in matched_kws
            )
            sort_key = (
                0 if listener_matched else 1,
                earliest_speaker_pos,
                -max_speaker_syllables,
                context_rank,
                0 if _is_context_specific(row) else 1,
                0 if row["level"] == "natural" else 1,
                row_idx,
            )
            candidates.append(
                (
                    sort_key,
                    {
                        "row": row,
                        "filtered_self": filtered_self,
                        "filtered_listener": filtered_listener,
                    },
                )
            )

    used_age_fallback = False
    if not candidates and both_have_age:
        fallback_candidates: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        for row_idx, row in enumerate(reference["rows"]):
            if row.get("age_fallback") is not True or row["level"] == "avoid":
                continue
            context_rank = _row_context_match(profile, active_inherit_rules, row)
            if context_rank is None:
                continue
            prepared = _prepare_row_choices(
                row, speaker, listener, generation_min_gap, age_ladder, all_ladder_terms_norm
            )
            if prepared is None:
                continue
            filtered_self, filtered_listener = prepared
            fb_sort_key = (
                0 if row.get("age_rule") == "same_age" else 1,
                0 if row.get("age_rule") is not None else 1,
                context_rank,
                0 if _is_context_specific(row) else 1,
                0 if row["level"] == "natural" else 1,
                row_idx,
            )
            fallback_candidates.append(
                (
                    fb_sort_key,
                    {
                        "row": row,
                        "filtered_self": filtered_self,
                        "filtered_listener": filtered_listener,
                    },
                )
            )
        fallback_candidates.sort(key=lambda item: item[0])
        top_candidates = fallback_candidates[:_MAX_SUGGESTIONS]
        used_age_fallback = bool(top_candidates)
    else:
        candidates.sort(key=lambda item: item[0])
        top_candidates = candidates[:_MAX_SUGGESTIONS]

    suggestions: list[dict[str, Any]] = []
    in_reference = False
    for _key, entry in top_candidates:
        row = entry["row"]
        f_self = entry["filtered_self"]
        f_list = entry["filtered_listener"]

        (
            resolved_self_choices,
            resolved_self_variants,
            primary_self,
            other_self,
            self_variants,
        ) = _resolve_terms_for_side(
            f_self, row["self_term_variants"], speaker["name"], speaker["gender"]
        )
        (
            resolved_list_choices,
            resolved_list_variants,
            primary_listener,
            other_listener,
            listener_variants,
        ) = _resolve_terms_for_side(
            f_list, row["listener_term_variants"], listener["name"], listener["gender"]
        )

        if check_terms and not in_reference:
            s_set = {_normalize_for_match(t) for t in resolved_self_choices}
            s_set.update(_normalize_for_match(v) for v in resolved_self_variants)
            l_set = {_normalize_for_match(t) for t in resolved_list_choices}
            l_set.update(_normalize_for_match(v) for v in resolved_list_variants)
            if norm_check_self in s_set and norm_check_listener in l_set:
                in_reference = True

        suggestions.append(
            {
                "code": row["code"],
                "speaker_label": _clean_display_text(row["speaker_label"]),
                "listener_label": _clean_display_text(row["listener_label"]),
                "condition": _clean_display_text(row["condition"]),
                "self_term": primary_self,
                "listener_term": primary_listener,
                "other_self_terms": other_self,
                "other_listener_terms": other_listener,
                "self_term_variants": self_variants,
                "listener_term_variants": listener_variants,
                "usage_note": row["usage_note"],
                "level": row["level"],
            }
        )

    result = {
        "suggestions": suggestions,
        "missing_bond_role": missing_bond_role,
        "age_fallback": used_age_fallback,
    }
    if check_terms:
        result["in_reference"] = in_reference
        result["avoid_matches"] = avoid_matches
    return result


def _read_kin_terms(
    connection: sqlite3.Connection, book_id: int, first_id: int, second_id: int
) -> dict[str, str] | None:
    """Hai người là họ hàng thì gọi theo vai, dù tuổi gần nhau (dì út chỉ hơn cháu vài tuổi)."""
    roles = _resolve_bond_roles(connection, book_id, first_id, second_id)[:2]
    own, other = (role.casefold().split(" ", 1)[0] for role in roles)
    if other in _KIN_ELDERS.get(own, ()) or own in _KIN_ELDERS.get(other, ()):
        return {"self_term": own, "listener_term": other}
    return None


def _find_row(result: dict[str, Any]) -> dict[str, Any]:
    code = result["suggestions"][0]["code"]
    return next(row for row in load_address_reference()["rows"] if row["code"] == code)


def _is_listener_matched(result: dict[str, Any], listener_role: str) -> bool:
    """Dòng gợi ý đầu tiên chọn theo quan hệ, và vai người nghe đúng là vai này."""
    if result["age_fallback"] or not result["suggestions"]:
        return False
    listener_norm = _normalize_for_match(listener_role)
    return any(
        _contains_whole_syllable(listener_norm, _normalize_for_match(kw))
        for kw in _find_row(result)["listener_keywords"]
    )


def _is_sure_match(result: dict[str, Any], speaker_role: str, listener_role: str) -> bool:
    """Dòng gợi ý có đúng là nói về quan hệ này không.

    "Khách thuê" cũng chứa chữ "khách" của dòng "khách gọi tiểu nhị", còn "chủ nhà" cho thuê không phải
    "chủ nhà" gọi người ở. Vai người kia đã ghi thì phải khớp; chưa ghi thì vai mình phải đúng nguyên từ.
    """
    if result["age_fallback"] or not result["suggestions"]:
        return False
    if _normalize_for_match(listener_role):
        return _is_listener_matched(result, listener_role)
    speaker_norm = _normalize_for_match(speaker_role)
    return any(
        speaker_norm == _normalize_for_match(kw) for kw in _find_row(result)["speaker_keywords"]
    )


def _pair_sworn_terms(people: list[dict[str, Any]]) -> tuple[dict[str, str], dict[str, str]]:
    """Bạn thân thời xưa: người lớn tuổi hơn là huynh hoặc tỷ, bằng tuổi thì người thứ nhất làm lớn."""
    ages = [person["age"] for person in people]
    is_first_older = None in ages or ages[0] >= ages[1]
    first, second = (
        (_SWORN_ELDERS if is_older else _SWORN_YOUNGERS)[
            "female" if person["gender"] == "female" else "male"
        ]
        for person, is_older in zip(people, (is_first_older, not is_first_older))
    )
    return (
        {"self_term": first, "listener_term": second},
        {"self_term": second, "listener_term": first},
    )


def suggest_address_pair(
    connection: sqlite3.Connection,
    book_id: int,
    first_character_id: int,
    second_character_id: int,
) -> dict[str, Any]:
    """Chọn sẵn cách xưng hô cho cả hai chiều sao cho hai bên khớp nhau.

    Trả first và second ({self_term, listener_term} hoặc None), age_fallback khi phải đoán theo tuổi.
    """
    first_role, second_role, _missing = _resolve_bond_roles(
        connection, book_id, first_character_id, second_character_id
    )

    def ask_first(own: str, other: str) -> dict[str, Any]:
        return suggest_address_terms(
            connection, book_id, first_character_id, second_character_id, _roles=(own, other)
        )

    def ask_second(own: str, other: str) -> dict[str, Any]:
        return suggest_address_terms(
            connection, book_id, second_character_id, first_character_id, _roles=(own, other)
        )

    def terms(item: dict[str, Any]) -> dict[str, str]:
        return {"self_term": item["self_term"], "listener_term": item["listener_term"]}

    def mirror(chosen: dict[str, str], others: list[dict[str, Any]]) -> dict[str, str] | None:
        swapped = {"self_term": chosen["listener_term"], "listener_term": chosen["self_term"]}
        if set(swapped.values()) <= _KIN_TERMS or any(
            swapped["self_term"] in (item["self_term"], *item["other_self_terms"])
            and swapped["listener_term"] in (item["listener_term"], *item["other_listener_terms"])
            for item in others
        ):
            return swapped
        return terms(others[0]) if others else None

    def answer(sure: dict[str, Any], role: str, ask: Any) -> dict[str, Any]:
        """Chỉ chắc một bên (tác giả ghi mỗi "sư phụ") thì tìm bên kia bằng vai đi cặp với dòng đã khớp."""
        for keyword in _find_row(sure)["listener_keywords"]:
            result = ask(keyword, role)
            if _is_listener_matched(result, role):
                return result
        return ask("", "")

    people = [
        _load_active_character(connection, book_id, character_id, "Nhân vật")
        for character_id in (first_character_id, second_character_id)
    ]
    ages = [person["age"] for person in people]
    written_roles = {_normalize_for_match(role) for role in (first_role, second_role)} - {""}
    if (
        written_roles
        and written_roles <= _STRANGER_ROLES
        and None not in ages
        and abs(ages[0] - ages[1]) >= load_address_reference()["generation_min_gap"]
    ):
        # Người lạ cách nhau một thế hệ thì gọi theo tuổi, không gọi bà cụ là "cô nương".
        first_role = second_role = ""

    forward = ask_first(first_role, second_role)
    backward = ask_second(second_role, first_role)
    is_forward_sure = _is_sure_match(forward, first_role, second_role)
    is_backward_sure = _is_sure_match(backward, second_role, first_role)
    if not is_forward_sure and not is_backward_sure:
        kin = _read_kin_terms(connection, book_id, first_character_id, second_character_id)
        if kin:
            return {"first": kin, "second": mirror(kin, []), "age_fallback": False}
        forward, backward = ask_first("", ""), ask_second("", "")
    elif not is_backward_sure:
        backward = answer(forward, first_role, ask_second)
    elif not is_forward_sure:
        forward = answer(backward, second_role, ask_first)

    if is_backward_sure and not is_forward_sure:
        second = terms(backward["suggestions"][0])
        first = mirror(second, forward["suggestions"])
    else:
        first = terms(forward["suggestions"][0]) if forward["suggestions"] else None
        second = mirror(first, backward["suggestions"]) if first else None
    if first and second and {*first.values(), *second.values()} <= _SWORN_TERMS:
        first, second = _pair_sworn_terms(people)
    return {"first": first, "second": second, "age_fallback": forward["age_fallback"] or backward["age_fallback"]}
