"""Quản lý danh sách nhân vật (character) của một cuốn sách."""

from datetime import datetime, timezone
import json
import math
import re
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book
from app.world.author_edit import _detach_removed_ids, _record_character
from app.world.character_card import load_character_card_schema
from app.world.character_core_version import (
    _next_monotonic_created_at,
    _trim_same_chapter_core_versions,
)
from app.world.setting_profile import get_setting_profile
from app.world.timeline import get_current_story_day, get_latest_chapter_id

VALID_GENDERS: frozenset[str] = frozenset(
    {
        "male",
        "female",
        "other",
    }
)

VALID_GENERATIONS: frozenset[str] = frozenset(
    {
        "child",
        "teen",
        "young_adult",
        "middle_aged",
        "elderly",
    }
)

VALID_REGIONAL_VOICES: frozenset[str] = frozenset({"standard"})

_ALLOWED_CHARACTER_KEYS: frozenset[str] = frozenset(
    {
        "name",
        "aliases",
        "gender",
        "age",
        "generation",
        "regional_voice",
        "notes",
        "tier",
        "core_json",
        "dialogue_color_slot",
        "dialogue_color_hue",
        "dialogue_color_light",
        "dialogue_color_dark",
    }
)

_FREE_TEXT_FIELD_SPECS: dict[str, tuple[str, int]] = {
    "notes": ("Ghi chú", 5000),
}

_SELECT_COLUMNS = (
    "id, book_id, name, aliases, gender, age, generation, "
    "role, regional_voice, notes, deleted, "
    "tier, core_json, last_seen_chapter_number, "
    "dialogue_color_slot, dialogue_color_hue, "
    "dialogue_color_light, dialogue_color_dark, now_text"
)

_LEGACY_SELECT_COLUMNS = (
    "id, book_id, name, aliases, gender, age, generation, "
    "role, regional_voice, notes, deleted, "
    "tier, core_json, last_seen_chapter_number"
)


def _has_dialogue_color_columns(connection: sqlite3.Connection) -> bool:
    cols = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(character)").fetchall()
    }
    return "dialogue_color_slot" in cols


def _select_columns_for_connection(connection: sqlite3.Connection) -> str:
    if _has_dialogue_color_columns(connection):
        return _SELECT_COLUMNS
    return _LEGACY_SELECT_COLUMNS

_DIALOGUE_COLOR_SLOTS: dict[int, tuple[str, str, str, str, str]] = {
    1: ("Đỏ", "#ba022f", "#fedfdf", "Hồng", "#fe1f9d"),
    2: ("Vàng", "#776000", "#fdf2cc", "Vàng chanh", "#fff12f"),
    3: ("Xanh lá", "#007314", "#e2ffe0", "Xanh lá", "#10d231"),
    4: ("Xanh dương", "#0554a3", "#dfedff", "Xanh trời", "#16cafd"),
    5: ("Tím hồng", "#af00b3", "#fff0fe", "Tím nhạt", "#da9efe"),
    6: ("Nâu cà phê", "#5b422a", "#f1e6dc", "Vàng đất", "#a79209"),
    7: ("Cam", "#a14900", "#ffebd5", "Đỏ cam", "#fd816e"),
    8: ("Xanh ngọc", "#005f5f", "#c7f8f7", "Xanh ngọc đậm", "#0a9a96"),
}

_DIALOGUE_CARD_BG_LIGHT = "#ece9df"
_DIALOGUE_CARD_BG_DARK = "#1a110d"
_DIALOGUE_HEX_RE = re.compile(r"#[0-9a-fA-F]{6}")
_MAX_COLORED_CHARACTERS_PER_BOOK = 8
_MIN_DIALOGUE_CONTRAST = 4.5


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _linear_to_srgb_byte(value: float) -> int:
    srgb = (
        12.92 * value
        if value <= 0.0031308
        else 1.055 * (value ** (1.0 / 2.4)) - 0.055
    )
    clamped = max(0.0, min(1.0, srgb))
    return int(round(clamped * 255))


def _oklch_hue_to_hex(hue: int, theme: str) -> str:
    """Tính mã hex cho sắc độ OKLCH theo phông light, light_bg (Giấy dó) hoặc dark (Sơn mài)."""
    if theme == "light":
        lightness = 0.47
        chroma = 0.13
        step = 0.005
    elif theme == "light_bg":
        lightness = 0.955
        chroma = 0.03
        step = 0.002
    else:
        lightness = 0.80
        chroma = 0.10
        step = 0.005

    h_rad = math.radians(hue)
    cos_h = math.cos(h_rad)
    sin_h = math.sin(h_rad)

    r_lin = 0.0
    g_lin = 0.0
    b_lin = 0.0
    while chroma > 0:
        a = chroma * cos_h
        b = chroma * sin_h
        l_ = lightness + 0.3963377774 * a + 0.2158037573 * b
        m_ = lightness - 0.1055613458 * a - 0.0638541728 * b
        s_ = lightness - 0.0894841775 * a - 1.2914855480 * b
        l_c = l_ ** 3
        m_c = m_ ** 3
        s_c = s_ ** 3
        r_lin = 4.0767416621 * l_c - 3.3077115913 * m_c + 0.2309699292 * s_c
        g_lin = -1.2684380046 * l_c + 2.6097574011 * m_c - 0.3413193965 * s_c
        b_lin = -0.0041960863 * l_c - 0.7034186147 * m_c + 1.7076147010 * s_c
        if (
            -1e-9 <= r_lin <= 1.0 + 1e-9
            and -1e-9 <= g_lin <= 1.0 + 1e-9
            and -1e-9 <= b_lin <= 1.0 + 1e-9
        ):
            break
        chroma = round(chroma - step, 3)

    return (
        f"#{_linear_to_srgb_byte(r_lin):02x}"
        f"{_linear_to_srgb_byte(g_lin):02x}"
        f"{_linear_to_srgb_byte(b_lin):02x}"
    )


def _relative_luminance(hex_color: str) -> float:
    r_ch = int(hex_color[1:3], 16) / 255.0
    g_ch = int(hex_color[3:5], 16) / 255.0
    b_ch = int(hex_color[5:7], 16) / 255.0

    def _to_lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _to_lin(r_ch) + 0.7152 * _to_lin(g_ch) + 0.0722 * _to_lin(b_ch)


def _contrast_ratio(hex_a: str, hex_b: str) -> float:
    lum_a = _relative_luminance(hex_a)
    lum_b = _relative_luminance(hex_b)
    lighter = max(lum_a, lum_b)
    darker = min(lum_a, lum_b)
    return (lighter + 0.05) / (darker + 0.05)


def _format_contrast_floor_1(ratio: float) -> str:
    floored = math.floor(ratio * 10) / 10
    return f"{floored:.1f}".replace(".", ",")


def _resolve_dialogue_light_bg(slot: int | None, hue: int | None) -> str | None:
    if slot is not None:
        return _DIALOGUE_COLOR_SLOTS[slot][2]
    if hue is not None:
        return _oklch_hue_to_hex(int(hue), "light_bg")
    return None


def _compute_dialogue_colors(
    slot: int | None,
    hue: int | None,
    manual_light: str | None,
    manual_dark: str | None,
) -> dict[str, str] | None:
    if slot is None and hue is None:
        return None
    if slot is not None:
        _l_name, slot_light, slot_bg, _d_name, slot_dark = _DIALOGUE_COLOR_SLOTS[slot]
        light_hex = manual_light if manual_light else slot_light
        light_bg_hex = slot_bg
        dark_hex = manual_dark if manual_dark else slot_dark
    else:
        hue_int = int(hue)  # type: ignore[arg-type]
        light_hex = manual_light if manual_light else _oklch_hue_to_hex(hue_int, "light")
        light_bg_hex = _oklch_hue_to_hex(hue_int, "light_bg")
        dark_hex = manual_dark if manual_dark else _oklch_hue_to_hex(hue_int, "dark")
    return {"light": light_hex, "light_bg": light_bg_hex, "dark": dark_hex}


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        data = dict(row)
    else:
        columns = [col[0] for col in cursor.description]
        data = dict(zip(columns, row))
    raw_aliases = data.get("aliases", "[]")
    if isinstance(raw_aliases, str):
        data["aliases"] = json.loads(raw_aliases)
    raw_core = data.get("core_json", "{}")
    if isinstance(raw_core, str):
        data["core_json"] = json.loads(raw_core)
    data["dialogue_colors"] = _compute_dialogue_colors(
        data.get("dialogue_color_slot"),
        data.get("dialogue_color_hue"),
        data.get("dialogue_color_light"),
        data.get("dialogue_color_dark"),
    )
    return data


def _get_character(
    connection: sqlite3.Connection,
    character_id: int,
) -> dict[str, Any] | None:
    select_cols = _select_columns_for_connection(connection)
    cur = connection.execute(
        f"SELECT {select_cols} FROM character WHERE id = ?",
        (character_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def _validate_tier(value: Any) -> str:
    if value is None:
        return "support"
    if not isinstance(value, str):
        raise ValueError("Hạng nhân vật (tier) phải là chuỗi.")
    normalized = _to_nfc(value).strip()
    valid_tiers = load_character_card_schema()["tiers"]
    if normalized not in valid_tiers:
        raise ValueError(f"Hạng nhân vật không hợp lệ: '{normalized}'.")
    return normalized


def _record_core_version_changes(
    connection: sqlite3.Connection,
    book_id: int,
    character_id: int,
    old_core: dict[str, Any],
    new_core: dict[str, str],
) -> None:
    """Ghi một hàng character_core_version cho mỗi khóa hồ sơ hợp lệ thực sự thay đổi."""
    schema = load_character_card_schema()
    valid_keys = {field["key"] for field in schema["fields"]} | {"snapshot"}
    changed: list[tuple[str, str]] = []
    for key, new_val in new_core.items():
        if key not in valid_keys:
            continue
        raw_old = old_core.get(key)
        old_val = _to_nfc(raw_old).strip() if isinstance(raw_old, str) else ""
        if old_val != new_val:
            changed.append((key, new_val))
    for key, raw_old in old_core.items():
        if key not in valid_keys:
            continue
        if key not in new_core:
            old_val = _to_nfc(raw_old).strip() if isinstance(raw_old, str) else ""
            if old_val != "":
                changed.append((key, ""))

    if not changed:
        return

    valid_from_day = get_current_story_day(connection, book_id)
    cols = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(character_core_version)").fetchall()
    }
    has_chapter_id = "chapter_id" in cols
    chapter_id = get_latest_chapter_id(connection, book_id) if has_chapter_id else None
    created_at = _next_monotonic_created_at(connection, character_id)
    for field, value in changed:
        if has_chapter_id:
            connection.execute(
                "INSERT INTO character_core_version ("
                "character_id, field, value, valid_from_day, change_reason, "
                "evidence_story_event_ids, source, confirmed, chapter_version_id, chapter_id, created_at"
                ") VALUES (?, ?, ?, ?, '', '[]', 'manual', 1, NULL, ?, ?)",
                (character_id, field, value, valid_from_day, chapter_id, created_at),
            )
            _trim_same_chapter_core_versions(connection, character_id, field, chapter_id)
        else:
            connection.execute(
                "INSERT INTO character_core_version ("
                "character_id, field, value, valid_from_day, change_reason, "
                "evidence_story_event_ids, source, confirmed, chapter_version_id, created_at"
                ") VALUES (?, ?, ?, ?, '', '[]', 'manual', 1, NULL, ?)",
                (character_id, field, value, valid_from_day, created_at),
            )


def _merge_and_validate_core_json(
    existing_core: dict[str, str],
    incoming_core: Any,
    effective_tier: str,
) -> dict[str, str]:
    if not isinstance(incoming_core, dict):
        raise ValueError("Hồ sơ nhân vật (core_json) phải là đối tượng JSON.")

    schema = load_character_card_schema()
    schema_field_keys = {field["key"] for field in schema["fields"]}
    valid_schema_keys = schema_field_keys | {"snapshot"}
    if effective_tier == "extra":
        allowed_keys = {"snapshot"}
    else:
        allowed_keys = {
            field["key"]
            for field in schema["fields"]
            if effective_tier in field["tiers"]
        }

    merged: dict[str, str] = {
        str(k): _to_nfc(str(v))
        for k, v in existing_core.items()
        if isinstance(v, str) and v != ""
    }

    for raw_key, raw_val in incoming_core.items():
        if not isinstance(raw_key, str):
            raise ValueError(f"Khóa hồ sơ nhân vật không hợp lệ: '{raw_key}'.")
        key = _to_nfc(raw_key).strip()
        if key not in valid_schema_keys:
            raise ValueError(f"Khóa hồ sơ nhân vật lạ: '{key}'.")
        if key not in allowed_keys:
            raise ValueError(
                f"Khóa '{key}' không thuộc hạng nhân vật '{effective_tier}'."
            )
        if not isinstance(raw_val, str):
            raise ValueError(f"Giá trị khóa '{key}' trong core_json phải là chuỗi.")
        norm_val = _to_nfc(raw_val).strip()
        if norm_val == "":
            merged.pop(key, None)
        else:
            merged[key] = norm_val

    return merged


def _card_cap_warnings(
    core: dict[str, Any],
    tier: str,
    gender: str | None = None,
) -> list[dict[str, Any]]:
    """Tính danh sách cảnh báo vượt trần cho từng mảng hồ sơ hoặc hộp ba ý theo hạng và giới tính."""
    schema = load_character_card_schema()
    warnings: list[dict[str, Any]] = []
    if tier == "extra":
        snap_val = core.get("snapshot")
        if isinstance(snap_val, str):
            chars = len(_to_nfc(snap_val))
            cap = int(schema["snapshot"]["max_chars"])
            if chars > cap:
                warnings.append({"field": "snapshot", "chars": chars, "cap": cap})
        return warnings

    for field in schema["fields"]:
        if tier not in field["tiers"]:
            continue
        f_key = str(field["key"])
        raw_val = core.get(f_key)
        if not isinstance(raw_val, str):
            continue
        chars = len(_to_nfc(raw_val))
        if gender == "female" and "max_chars_female" in field:
            cap = int(field["max_chars_female"][tier])
        else:
            cap = int(field["max_chars"][tier])
        if chars > cap:
            warnings.append({"field": f_key, "chars": chars, "cap": cap})
    return warnings


def _validate_name(name: Any) -> str:
    if not isinstance(name, str):
        raise _tag_error(ValueError("Tên nhân vật không được để trống."), "add_name_missing")
    normalized = _to_nfc(name).strip()
    if not normalized:
        raise _tag_error(ValueError("Tên nhân vật không được để trống."), "add_name_missing")
    if len(normalized) > 100:
        raise _tag_error(ValueError("Tên nhân vật tối đa 100 ký tự."), "char_name_long")
    return normalized


def _validate_aliases(aliases: Any) -> list[str]:
    if not isinstance(aliases, list):
        raise ValueError("Tên gọi khác không hợp lệ.")
    if len(aliases) > 20:
        raise _tag_error(ValueError("Tối đa 20 tên gọi khác."), "char_alias_many")
    normalized_list: list[str] = []
    for item in aliases:
        if not isinstance(item, str):
            raise ValueError("Tên gọi khác không hợp lệ.")
        norm_item = _to_nfc(item).strip()
        if not norm_item:
            raise ValueError("Tên gọi khác không hợp lệ.")
        if len(norm_item) > 100:
            raise _tag_error(ValueError("Mỗi tên gọi khác tối đa 100 ký tự."), "char_alias_long")
        normalized_list.append(norm_item)
    return normalized_list


def _check_alias_duplicates(name: str, aliases: list[str]) -> None:
    seen = {name.casefold()}
    for alias in aliases:
        cf = alias.casefold()
        if cf in seen:
            raise _tag_error(
                ValueError(f"Tên gọi khác bị trùng: '{alias}'."),
                "char_alias_dup",
                {"term": alias},
            )
        seen.add(cf)


def _validate_gender(gender: Any) -> str | None:
    if gender is None:
        return None
    if not isinstance(gender, str) or gender not in VALID_GENDERS:
        raise ValueError(f"Giới tính không hợp lệ: '{gender}'.")
    return gender


def _validate_age(age: Any) -> int | None:
    if age is None:
        return None
    if isinstance(age, bool) or not isinstance(age, int) or age < 0 or age > 10000:
        raise _tag_error(ValueError(f"Tuổi không hợp lệ: '{age}'."), "char_age_invalid")
    return age


def _validate_generation(generation: Any) -> str | None:
    if generation is None:
        return None
    if not isinstance(generation, str) or generation not in VALID_GENERATIONS:
        raise ValueError(f"Thế hệ không hợp lệ: '{generation}'.")
    return generation


def _validate_regional_voice(regional_voice: Any) -> str:
    if not isinstance(regional_voice, str) or regional_voice not in VALID_REGIONAL_VOICES:
        raise ValueError(f"Giá trị regional_voice không hợp lệ: '{regional_voice}'.")
    return regional_voice


def _validate_free_text(value: Any, label: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise _tag_error(
            ValueError(f"{label} tối đa {max_length} ký tự."),
            "er_field_long",
            {"field": label, "max": max_length},
        )
    normalized = _to_nfc(value).strip()
    if len(normalized) > max_length:
        raise _tag_error(
            ValueError(f"{label} tối đa {max_length} ký tự."),
            "er_field_long",
            {"field": label, "max": max_length},
        )
    return normalized


def _validate_dialogue_color_slot(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > 8:
        raise ValueError("Ô màu phải là số từ 1 đến 8.")
    return value


def _validate_dialogue_color_hue(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 359:
        raise _tag_error(ValueError("Sắc tùy ý phải là số từ 0 đến 359."), "color_hue_range")
    return value


def _validate_dialogue_color_hex(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not _DIALOGUE_HEX_RE.fullmatch(value):
        raise _tag_error(ValueError("Mã màu phải có dạng #rrggbb."), "color_hex_invalid")
    return value.lower()


def _find_slot_owner(
    connection: sqlite3.Connection,
    book_id: int,
    slot: int,
    exclude_character_id: int | None = None,
) -> str | None:
    if exclude_character_id is None:
        row = connection.execute(
            "SELECT name FROM character "
            "WHERE book_id = ? AND deleted = 0 AND dialogue_color_slot = ? "
            "ORDER BY id ASC LIMIT 1",
            (book_id, slot),
        ).fetchone()
    else:
        row = connection.execute(
            "SELECT name FROM character "
            "WHERE book_id = ? AND deleted = 0 AND dialogue_color_slot = ? AND id != ? "
            "ORDER BY id ASC LIMIT 1",
            (book_id, slot, exclude_character_id),
        ).fetchone()
    return str(row[0]) if row is not None else None


def _count_colored_characters(
    connection: sqlite3.Connection,
    book_id: int,
    exclude_character_id: int | None = None,
) -> int:
    if exclude_character_id is None:
        row = connection.execute(
            "SELECT COUNT(*) FROM character "
            "WHERE book_id = ? AND deleted = 0 "
            "AND (dialogue_color_slot IS NOT NULL OR dialogue_color_hue IS NOT NULL)",
            (book_id,),
        ).fetchone()
    else:
        row = connection.execute(
            "SELECT COUNT(*) FROM character "
            "WHERE book_id = ? AND deleted = 0 AND id != ? "
            "AND (dialogue_color_slot IS NOT NULL OR dialogue_color_hue IS NOT NULL)",
            (book_id, exclude_character_id),
        ).fetchone()
    return int(row[0]) if row is not None else 0


def _validate_effective_dialogue_color(
    connection: sqlite3.Connection,
    book_id: int,
    slot: int | None,
    hue: int | None,
    light_hex: str | None,
    dark_hex: str | None,
    exclude_character_id: int | None = None,
    check_book_limits: bool = True,
) -> None:
    if slot is not None and hue is not None:
        raise ValueError("Chỉ chọn một: ô màu có sẵn hoặc sắc tùy ý.")

    has_color = slot is not None or hue is not None
    if not has_color and (light_hex is not None or dark_hex is not None):
        raise _tag_error(
            ValueError("Chưa chọn màu lời thoại thì không chỉnh tay mã màu được."),
            "color_need_slot",
        )

    if light_hex is not None:
        light_bg_hex = _resolve_dialogue_light_bg(slot, hue)
        assert light_bg_hex is not None
        ratio_bg = _contrast_ratio(light_hex, light_bg_hex)
        ratio_card = _contrast_ratio(light_hex, _DIALOGUE_CARD_BG_LIGHT)
        min_ratio = min(ratio_bg, ratio_card)
        if min_ratio < _MIN_DIALOGUE_CONTRAST:
            ratio_str = _format_contrast_floor_1(min_ratio)
            if ratio_bg < ratio_card:
                raise _tag_error(
                    ValueError(
                        f"Mã màu {light_hex} khó đọc trên nền nhạt Giấy dó "
                        f"(tương phản {ratio_str}:1, cần ít nhất 4,5:1)."
                    ),
                    "color_low_contrast",
                    {"hex": light_hex, "theme": "Giấy dó", "ratio": ratio_str},
                )
            raise _tag_error(
                ValueError(
                    f"Mã màu {light_hex} khó đọc trên nền Giấy dó "
                    f"(tương phản {ratio_str}:1, cần ít nhất 4,5:1)."
                ),
                "color_low_contrast",
                {"hex": light_hex, "theme": "Giấy dó", "ratio": ratio_str},
            )

    if dark_hex is not None:
        ratio = _contrast_ratio(dark_hex, _DIALOGUE_CARD_BG_DARK)
        if ratio < _MIN_DIALOGUE_CONTRAST:
            ratio_str = _format_contrast_floor_1(ratio)
            raise _tag_error(
                ValueError(
                    f"Mã màu {dark_hex} khó đọc trên nền Sơn mài "
                    f"(tương phản {ratio_str}:1, cần ít nhất 4,5:1)."
                ),
                "color_low_contrast",
                {"hex": dark_hex, "theme": "Sơn mài", "ratio": ratio_str},
            )

    if not check_book_limits:
        return

    if slot is not None:
        owner_name = _find_slot_owner(
            connection, book_id, slot, exclude_character_id=exclude_character_id
        )
        if owner_name is not None:
            light_name = _DIALOGUE_COLOR_SLOTS[slot][0]
            dark_name = _DIALOGUE_COLOR_SLOTS[slot][3]
            raise _tag_error(
                ValueError(
                    f"Ô màu {slot} ({light_name} / {dark_name}) đang dùng cho {owner_name}."
                ),
                "color_taken",
                {"other": owner_name},
            )

    if has_color:
        if (
            _count_colored_characters(
                connection, book_id, exclude_character_id=exclude_character_id
            )
            >= _MAX_COLORED_CHARACTERS_PER_BOOK
        ):
            raise _tag_error(
                ValueError(
                    "Sách đã có 8 nhân vật có màu lời thoại; bỏ màu một người trước."
                ),
                "color_full",
            )


def _check_duplicate_character_name(
    connection: sqlite3.Connection,
    book_id: int,
    name: str,
    exclude_character_id: int | None = None,
    *,
    error_code: str = "char_name_taken",
) -> None:
    target_cf = name.casefold()
    if exclude_character_id is None:
        cur = connection.execute(
            "SELECT name FROM character WHERE book_id = ? AND deleted = 0",
            (book_id,),
        )
    else:
        cur = connection.execute(
            "SELECT name FROM character WHERE book_id = ? AND deleted = 0 AND id != ?",
            (book_id, exclude_character_id),
        )
    for row in cur.fetchall():
        if _to_nfc(row[0]).strip().casefold() == target_cf:
            raise _tag_error(
                ValueError(f"Đã có nhân vật tên '{name}' trong sách này."),
                error_code,
                {"name": name},
            )


def list_characters(
    connection: sqlite3.Connection,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách nhân vật của sách.

    Mặc định chỉ trả các mục chưa xóa (deleted = 0) theo id tăng dần.
    Khi include_deleted=True, trả mục chưa xóa trước theo id, rồi mục đã xóa theo id.
    """
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    select_cols = _select_columns_for_connection(connection)
    if include_deleted:
        cur = connection.execute(
            f"SELECT {select_cols} "
            "FROM character WHERE book_id = ? "
            "ORDER BY deleted ASC, id ASC",
            (book_id,),
        )
    else:
        cur = connection.execute(
            f"SELECT {select_cols} "
            "FROM character WHERE book_id = ? AND deleted = 0 "
            "ORDER BY id ASC",
            (book_id,),
        )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_character(
    connection: sqlite3.Connection,
    book_id: int,
    character: dict[str, Any],
    *, _manual: bool = False, _commit: bool = True,
) -> dict[str, Any]:
    """Tạo một nhân vật mới cho cuốn sách."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if not isinstance(character, dict):
        raise ValueError("Dữ liệu nhân vật không hợp lệ.")

    for key in character:
        if key not in _ALLOWED_CHARACTER_KEYS:
            raise ValueError(f"Trường không hợp lệ trong nhân vật: '{key}'.")

    if "name" not in character:
        raise _tag_error(ValueError("Tên nhân vật không được để trống."), "add_name_missing")
    norm_name = _validate_name(character["name"])

    raw_aliases = character.get("aliases", [])
    norm_aliases = _validate_aliases(raw_aliases)
    _check_alias_duplicates(norm_name, norm_aliases)

    gender = _validate_gender(character.get("gender"))
    age = _validate_age(character.get("age"))
    generation = _validate_generation(character.get("generation"))

    raw_voice = character.get("regional_voice", "standard")
    regional_voice = _validate_regional_voice(raw_voice)

    tier = _validate_tier(character.get("tier"))
    if "core_json" in character:
        merged_core = _merge_and_validate_core_json({}, character["core_json"], tier)
    else:
        merged_core = {}

    free_text_vals: dict[str, str] = {}
    for col, (label, max_len) in _FREE_TEXT_FIELD_SPECS.items():
        if col in character:
            free_text_vals[col] = _validate_free_text(character[col], label, max_len)
        else:
            free_text_vals[col] = ""

    has_color_cols = _has_dialogue_color_columns(connection)
    color_slot = _validate_dialogue_color_slot(character.get("dialogue_color_slot"))
    color_hue = _validate_dialogue_color_hue(character.get("dialogue_color_hue"))
    color_light = _validate_dialogue_color_hex(character.get("dialogue_color_light"))
    color_dark = _validate_dialogue_color_hex(character.get("dialogue_color_dark"))
    if has_color_cols:
        _validate_effective_dialogue_color(
            connection,
            book_id,
            color_slot,
            color_hue,
            color_light,
            color_dark,
        )

    try:
        if has_color_cols:
            cur = connection.execute(
                "INSERT INTO character ("
                "book_id, name, aliases, gender, age, generation, "
                "role, regional_voice, notes, deleted, tier, core_json, "
                "dialogue_color_slot, dialogue_color_hue, "
                "dialogue_color_light, dialogue_color_dark"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)",
                (
                    book_id,
                    norm_name,
                    json.dumps(norm_aliases, ensure_ascii=False),
                    gender,
                    age,
                    generation,
                    "",
                    regional_voice,
                    free_text_vals["notes"],
                    tier,
                    json.dumps(merged_core, ensure_ascii=False),
                    color_slot,
                    color_hue,
                    color_light,
                    color_dark,
                ),
            )
        else:
            cur = connection.execute(
                "INSERT INTO character ("
                "book_id, name, aliases, gender, age, generation, "
                "role, regional_voice, notes, deleted, tier, core_json"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
                (
                    book_id,
                    norm_name,
                    json.dumps(norm_aliases, ensure_ascii=False),
                    gender,
                    age,
                    generation,
                    "",
                    regional_voice,
                    free_text_vals["notes"],
                    tier,
                    json.dumps(merged_core, ensure_ascii=False),
                ),
            )
        character_id = int(cur.lastrowid)
        if merged_core:
            _record_core_version_changes(
                connection, book_id, character_id, {}, merged_core
            )
        if _manual:
            _record_character(connection, None, _get_character(connection, character_id), "create")
        if _commit:
            connection.commit()
    except Exception:
        if _commit and connection.in_transaction:
            connection.rollback()
        raise

    created = _get_character(connection, character_id)
    assert created is not None
    core_dict = created["core_json"] if isinstance(created.get("core_json"), dict) else {}
    created["card_warnings"] = _card_cap_warnings(
        core_dict, str(created["tier"]), created.get("gender")
    )
    return created


def update_character(
    connection: sqlite3.Connection,
    character_id: int,
    character: dict[str, Any],
    *, _action: str | None = None, _restored_from_id: int | None = None, _commit: bool = True,
) -> dict[str, Any]:
    """Cập nhật thông tin một nhân vật (chỉ sửa các khóa có trong dict)."""
    existing = _get_character(connection, character_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )

    if not isinstance(character, dict):
        raise ValueError("Dữ liệu nhân vật không hợp lệ.")

    for key in character:
        if key not in _ALLOWED_CHARACTER_KEYS:
            raise ValueError(f"Trường không hợp lệ trong nhân vật: '{key}'.")

    if not character:
        core_dict = existing["core_json"] if isinstance(existing.get("core_json"), dict) else {}
        existing["card_warnings"] = _card_cap_warnings(
            core_dict, str(existing["tier"]), existing.get("gender")
        )
        return existing

    book_id = int(existing["book_id"])
    updates: dict[str, Any] = {}

    if "name" in character:
        norm_name = _validate_name(character["name"])
        if existing["deleted"] == 0 and norm_name != existing["name"]:
            _check_duplicate_character_name(
                connection, book_id, norm_name, exclude_character_id=character_id
            )
        updates["name"] = norm_name
        effective_name = norm_name
    else:
        effective_name = existing["name"]

    if "aliases" in character:
        norm_aliases = _validate_aliases(character["aliases"])
        updates["aliases"] = json.dumps(norm_aliases, ensure_ascii=False)
        effective_aliases = norm_aliases
    else:
        effective_aliases = existing["aliases"]

    if "name" in character or "aliases" in character:
        _check_alias_duplicates(effective_name, effective_aliases)

    if "gender" in character:
        updates["gender"] = _validate_gender(character["gender"])

    if "age" in character:
        updates["age"] = _validate_age(character["age"])

    if "generation" in character:
        updates["generation"] = _validate_generation(character["generation"])

    if "regional_voice" in character:
        updates["regional_voice"] = _validate_regional_voice(character["regional_voice"])

    if "tier" in character:
        if character["tier"] is None:
            raise ValueError("Hạng nhân vật (tier) không được để trống.")
        effective_tier = _validate_tier(character["tier"])
        updates["tier"] = effective_tier
        old_tier = str(existing["tier"])
        if old_tier != effective_tier:
            char_cols = {
                str(r[1])
                for r in connection.execute("PRAGMA table_info(character)").fetchall()
            }
            if "promoted_from_extra_at" in char_cols:
                if old_tier == "extra" and effective_tier in ("support", "main"):
                    updates["promoted_from_extra_at"] = datetime.now(
                        timezone.utc
                    ).strftime("%Y-%m-%dT%H:%M:%SZ")
                elif effective_tier == "extra":
                    updates["promoted_from_extra_at"] = None
    else:
        effective_tier = str(existing["tier"])

    base_core: dict[str, Any] = {}
    merged_core: dict[str, str] | None = None
    if existing["tier"] == "extra" and effective_tier != "extra" and _action != "restore":
        snapshot = existing["core_json"].get("snapshot")
        if snapshot and isinstance(character.get("core_json", {}), dict):
            core = dict(character.get("core_json", {}))
            identity = core.get("identity", existing["core_json"].get("identity", ""))
            if isinstance(identity, str) and not identity.startswith(snapshot):
                core["identity"] = "\n".join(filter(None, (snapshot, identity)))
            character = {**character, "core_json": core}
    if "core_json" in character:
        existing_core = existing.get("core_json")
        base_core = existing_core if isinstance(existing_core, dict) else {}
        merged_core = _merge_and_validate_core_json(
            base_core,
            character["core_json"],
            effective_tier,
        )
        updates["core_json"] = json.dumps(merged_core, ensure_ascii=False)

    for col, (label, max_len) in _FREE_TEXT_FIELD_SPECS.items():
        if col in character:
            updates[col] = _validate_free_text(character[col], label, max_len)

    if "dialogue_color_slot" in character:
        effective_slot = _validate_dialogue_color_slot(character["dialogue_color_slot"])
        updates["dialogue_color_slot"] = effective_slot
    else:
        effective_slot = existing.get("dialogue_color_slot")

    if "dialogue_color_hue" in character:
        effective_hue = _validate_dialogue_color_hue(character["dialogue_color_hue"])
        updates["dialogue_color_hue"] = effective_hue
    else:
        effective_hue = existing.get("dialogue_color_hue")

    if "dialogue_color_light" in character:
        effective_light = _validate_dialogue_color_hex(character["dialogue_color_light"])
        updates["dialogue_color_light"] = effective_light
    else:
        effective_light = existing.get("dialogue_color_light")

    if "dialogue_color_dark" in character:
        effective_dark = _validate_dialogue_color_hex(character["dialogue_color_dark"])
        updates["dialogue_color_dark"] = effective_dark
    else:
        effective_dark = existing.get("dialogue_color_dark")

    if any(
        k in character
        for k in (
            "dialogue_color_slot",
            "dialogue_color_hue",
            "dialogue_color_light",
            "dialogue_color_dark",
        )
    ):
        _validate_effective_dialogue_color(
            connection,
            book_id,
            effective_slot,
            effective_hue,
            effective_light,
            effective_dark,
            exclude_character_id=character_id,
            check_book_limits=(existing["deleted"] == 0),
        )

    set_clauses: list[str] = []
    params: list[Any] = []
    for col, val in updates.items():
        set_clauses.append(f"{col} = ?")
        params.append(val)
    params.append(character_id)

    try:
        connection.execute(
            f"UPDATE character SET {', '.join(set_clauses)} WHERE id = ?",
            params,
        )
        if merged_core is not None:
            _record_core_version_changes(
                connection, book_id, character_id, base_core, merged_core
            )
        if _action:
            _record_character(connection, existing, _get_character(connection, character_id),
                              _action, _restored_from_id)
        if _commit:
            connection.commit()
    except Exception:
        if _commit and connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_character(connection, character_id)
    assert updated is not None
    core_dict = updated["core_json"] if isinstance(updated.get("core_json"), dict) else {}
    updated["card_warnings"] = _card_cap_warnings(
        core_dict, str(updated["tier"]), updated.get("gender")
    )
    return updated


def delete_character(
    connection: sqlite3.Connection,
    character_id: int,
    *, _manual: bool = False,
) -> dict[str, Any]:
    """Đưa nhân vật vào thùng rác (deleted = 1)."""
    existing = _get_character(connection, character_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )

    if existing["deleted"] == 1:
        return existing

    connection.execute(
        "UPDATE character SET deleted = 1 WHERE id = ?",
        (character_id,),
    )
    if _manual:
        _record_character(connection, existing, _get_character(connection, character_id), "delete")
    connection.commit()

    updated = _get_character(connection, character_id)
    assert updated is not None
    return updated


def undelete_character(
    connection: sqlite3.Connection,
    character_id: int,
    *, _manual: bool = False,
) -> dict[str, Any]:
    """Lấy lại nhân vật từ thùng rác (deleted = 0)."""
    existing = _get_character(connection, character_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )

    if existing["deleted"] == 0:
        return existing

    book_id = int(existing["book_id"])
    _check_duplicate_character_name(
        connection,
        book_id,
        existing["name"],
        exclude_character_id=character_id,
        error_code="tr_restore_dup",
    )

    slot = existing.get("dialogue_color_slot")
    hue = existing.get("dialogue_color_hue")
    clear_color = False
    if slot is not None or hue is not None:
        if (
            slot is not None
            and _find_slot_owner(
                connection, book_id, slot, exclude_character_id=character_id
            )
            is not None
        ):
            clear_color = True
        elif (
            _count_colored_characters(
                connection, book_id, exclude_character_id=character_id
            )
            >= _MAX_COLORED_CHARACTERS_PER_BOOK
        ):
            clear_color = True

    if clear_color:
        connection.execute(
            "UPDATE character SET deleted = 0, "
            "dialogue_color_slot = NULL, dialogue_color_hue = NULL, "
            "dialogue_color_light = NULL, dialogue_color_dark = NULL "
            "WHERE id = ?",
            (character_id,),
        )
    else:
        connection.execute(
            "UPDATE character SET deleted = 0 WHERE id = ?",
            (character_id,),
        )
    if _manual:
        _record_character(connection, existing, _get_character(connection, character_id), "restore")
    connection.commit()

    updated = _get_character(connection, character_id)
    assert updated is not None
    return updated


def _purge_character_in_tx(
    connection: sqlite3.Connection,
    character_id: int,
) -> bool:
    """Xóa hẳn một nhân vật trong giao dịch hiện có (không kiểm thùng rác, không commit)."""
    existing = _get_character(connection, character_id)
    if existing is None:
        return False

    book_id = int(existing["book_id"])

    connection.execute(
        "UPDATE setting_profile SET pov_character_id = NULL WHERE pov_character_id = ?",
        (character_id,),
    )
    cur = connection.execute(
        "SELECT cc.chapter_id, cc.present_character_ids "
        "FROM chapter_context cc "
        "JOIN chapter c ON c.id = cc.chapter_id "
        "WHERE c.book_id = ?",
        (book_id,),
    )
    for row in cur.fetchall():
        chap_id = int(row[0])
        raw_ids = row[1]
        ids_list = json.loads(raw_ids) if isinstance(raw_ids, str) else list(raw_ids)
        if character_id in ids_list:
            filtered = [cid for cid in ids_list if cid != character_id]
            connection.execute(
                "UPDATE chapter_context SET present_character_ids = ? WHERE chapter_id = ?",
                (json.dumps(filtered), chap_id),
            )
    cur_ev = connection.execute(
        "SELECT id, character_ids, hidden_witness_ids FROM story_event WHERE book_id = ?",
        (book_id,),
    )
    for row in cur_ev.fetchall():
        ev_id = int(row[0])
        raw_cids = row[1]
        cids_list = json.loads(raw_cids) if isinstance(raw_cids, str) else list(raw_cids)
        raw_hwids = row[2]
        hwids_list = (
            json.loads(raw_hwids) if isinstance(raw_hwids, str) else list(raw_hwids)
        )
        cids_changed = character_id in cids_list
        hwids_changed = character_id in hwids_list
        if cids_changed or hwids_changed:
            filtered_cids = [cid for cid in cids_list if cid != character_id]
            filtered_hwids = [cid for cid in hwids_list if cid != character_id]
            connection.execute(
                "UPDATE story_event SET character_ids = ?, hidden_witness_ids = ? WHERE id = ?",
                (json.dumps(filtered_cids), json.dumps(filtered_hwids), ev_id),
            )
    connection.execute(
        "DELETE FROM character_scene_trace WHERE character_id = ?",
        (character_id,),
    )
    connection.execute(
        "DELETE FROM character_pair WHERE first_character_id = ? OR second_character_id = ?",
        (character_id, character_id),
    )
    connection.execute(
        "DELETE FROM address_term WHERE speaker_character_id = ? OR listener_character_id = ?",
        (character_id, character_id),
    )
    _detach_removed_ids(connection, "setting_profile", "pov_character_id", [character_id])
    connection.execute(
        "DELETE FROM character WHERE id = ?",
        (character_id,),
    )
    return True


def purge_character(
    connection: sqlite3.Connection,
    character_id: int,
) -> None:
    """Xóa hẳn một nhân vật đang nằm trong thùng rác (deleted = 1)."""
    existing = _get_character(connection, character_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )

    if existing["deleted"] == 0:
        raise _tag_error(
            ValueError("Chỉ xóa hẳn được nhân vật đang ở thùng rác."),
            "er_purge_not_trashed",
            {"thing": "nhân vật này"},
        )

    try:
        _purge_character_in_tx(connection, character_id)
        connection.execute(
            "DELETE FROM author_edit WHERE target_table='character' AND target_id=?", (character_id,)
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise


def get_character_usage(
    connection: sqlite3.Connection,
    character_id: int,
) -> dict[str, Any]:
    """Cho biết nhân vật đang được dùng ở đâu (điểm nhìn của sách, số thứ tự chương có mặt)."""
    existing = _get_character(connection, character_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )

    book_id = int(existing["book_id"])
    profile = get_setting_profile(connection, book_id)
    is_pov = profile.get("pov_character_id") == character_id

    cur = connection.execute(
        "SELECT c.number, cc.present_character_ids "
        "FROM chapter c "
        "JOIN chapter_context cc ON cc.chapter_id = c.id "
        "WHERE c.book_id = ? AND c.deleted = 0 "
        "ORDER BY c.number ASC, c.id ASC",
        (book_id,),
    )
    present_numbers: list[int] = []
    for row in cur.fetchall():
        chap_num = int(row[0])
        raw_ids = row[1]
        ids_list = json.loads(raw_ids) if isinstance(raw_ids, str) else list(raw_ids)
        if character_id in ids_list:
            present_numbers.append(chap_num)

    return {
        "is_pov_character": is_pov,
        "present_chapter_numbers": present_numbers,
    }


def undo_character_core(
    connection: sqlite3.Connection,
    character_id: int,
    *, _manual: bool = False,
) -> dict[str, Any]:
    """Trả các ô thẻ lõi của lần lưu gần nhất (trong chương hiện tại) về bản trước."""
    if isinstance(character_id, bool) or not isinstance(character_id, int):
        raise ValueError(f"Mã nhân vật không hợp lệ: '{character_id}'.")

    existing = _get_character(connection, character_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )

    book_id = int(existing["book_id"])
    current_day = get_current_story_day(connection, book_id)
    current_chapter_id = get_latest_chapter_id(connection, book_id)

    max_row = connection.execute(
        "SELECT MAX(created_at) FROM character_core_version WHERE character_id = ?",
        (character_id,),
    ).fetchone()
    max_created_at = max_row[0] if max_row else None
    if max_created_at is None:
        raise _tag_error(ValueError("Không còn bản trước để trả về."), "char_no_prev")

    if current_chapter_id is None:
        latest_rows = connection.execute(
            "SELECT id, field FROM character_core_version "
            "WHERE character_id = ? AND created_at = ? AND chapter_id IS NULL "
            "ORDER BY id ASC",
            (character_id, max_created_at),
        ).fetchall()
    else:
        latest_rows = connection.execute(
            "SELECT id, field FROM character_core_version "
            "WHERE character_id = ? AND created_at = ? AND chapter_id = ? "
            "ORDER BY id ASC",
            (character_id, max_created_at, current_chapter_id),
        ).fetchall()

    if not latest_rows:
        raise _tag_error(ValueError("Không còn bản trước để trả về."), "char_no_prev")

    # Mỗi field lấy hàng mới nhất trong lần lưu gần nhất (phòng có trùng field).
    latest_row_by_field: dict[str, int] = {}
    for row in latest_rows:
        latest_row_by_field[str(row["field"])] = int(row["id"])

    new_core: dict[str, str] = (
        dict(existing["core_json"])
        if isinstance(existing.get("core_json"), dict)
        else {}
    )
    to_insert: list[tuple[str, str]] = []
    for field, latest_row_id in latest_row_by_field.items():
        prev_row = connection.execute(
            "SELECT value FROM character_core_version "
            "WHERE character_id = ? AND field = ? "
            "AND (created_at < ? OR (created_at = ? AND id < ?)) "
            "ORDER BY created_at DESC, id DESC LIMIT 1",
            (
                character_id,
                field,
                max_created_at,
                max_created_at,
                latest_row_id,
            ),
        ).fetchone()
        prev_val = (
            _to_nfc(str(prev_row["value"])).strip() if prev_row is not None else ""
        )
        if prev_val == "":
            new_core.pop(field, None)
        else:
            new_core[field] = prev_val
        to_insert.append((field, prev_val))

    try:
        # Không xóa hàng lịch sử; ghi thành một lần lưu mới để có thể đổi qua lại.
        new_created_at = _next_monotonic_created_at(connection, character_id)
        for field, prev_val in to_insert:
            connection.execute(
                "INSERT INTO character_core_version ("
                "character_id, field, value, valid_from_day, change_reason, "
                "evidence_story_event_ids, source, confirmed, chapter_version_id, chapter_id, created_at"
                ") VALUES (?, ?, ?, ?, '', '[]', 'manual', 1, NULL, ?, ?)",
                (character_id, field, prev_val, current_day, current_chapter_id, new_created_at),
            )
            _trim_same_chapter_core_versions(connection, character_id, field, current_chapter_id)

        connection.execute(
            "UPDATE character SET core_json = ? WHERE id = ?",
            (json.dumps(new_core, ensure_ascii=False), character_id),
        )
        if _manual:
            _record_character(connection, existing, _get_character(connection, character_id), "update")
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_character(connection, character_id)
    assert updated is not None
    return updated


def _dedupe_int_list_preserve_order(items: list[Any]) -> list[int]:
    result: list[int] = []
    seen: set[int] = set()
    for item in items:
        if isinstance(item, bool) or not isinstance(item, int):
            continue
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _rewrite_json_exact_char_ref(
    value: Any,
    old_ref: str,
    new_ref: str,
) -> tuple[Any, bool]:
    if isinstance(value, str):
        if value == old_ref:
            return new_ref, True
        return value, False
    if isinstance(value, list):
        new_items: list[Any] = []
        any_changed = False
        for item in value:
            rewritten, item_changed = _rewrite_json_exact_char_ref(
                item, old_ref, new_ref
            )
            new_items.append(rewritten)
            if item_changed:
                any_changed = True
        if not any_changed:
            return value, False
        if all(isinstance(item, str) for item in new_items):
            deduped: list[str] = []
            seen: set[str] = set()
            for item in new_items:
                if item not in seen:
                    seen.add(item)
                    deduped.append(item)
            return deduped, True
        return new_items, True
    if isinstance(value, dict):
        new_dict: dict[Any, Any] = {}
        any_changed = False
        for key, val in value.items():
            rewritten, val_changed = _rewrite_json_exact_char_ref(
                val, old_ref, new_ref
            )
            new_dict[key] = rewritten
            if val_changed:
                any_changed = True
        if not any_changed:
            return value, False
        return new_dict, True
    return value, False


def _merge_characters_in_tx(
    connection: sqlite3.Connection,
    character_id: int,
    into_character_id: int,
    keep_names_as_aliases: bool = False,
) -> dict[str, Any]:
    """Gộp nhân vật character_id (B) vào into_character_id (A) trong giao dịch hiện có (không tự commit)."""
    if isinstance(character_id, bool) or not isinstance(character_id, int):
        raise ValueError(f"Mã nhân vật không hợp lệ: '{character_id}'.")
    if isinstance(into_character_id, bool) or not isinstance(into_character_id, int):
        raise ValueError(f"Mã nhân vật không hợp lệ: '{into_character_id}'.")

    char_b = _get_character(connection, character_id)
    if char_b is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )
    char_a = _get_character(connection, into_character_id)
    if char_a is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={into_character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )

    if character_id == into_character_id:
        raise _tag_error(ValueError("Không gộp một nhân vật vào chính nó."), "er_same_person")
    if int(char_b["book_id"]) != int(char_a["book_id"]):
        raise ValueError("Hai nhân vật phải cùng một sách.")
    if int(char_b["deleted"]) != 0 or int(char_a["deleted"]) != 0:
        raise _tag_error(
            ValueError("Không gộp được nhân vật đang ở mục Đã xóa."),
            "merge_trashed",
        )
    if not isinstance(keep_names_as_aliases, bool):
        raise ValueError('Ô "giữ tên cũ làm tên khác" phải là true hoặc false.')

    book_id = int(char_a["book_id"])
    name_a = _to_nfc(str(char_a["name"])).strip()
    name_b = _to_nfc(str(char_b["name"])).strip()

    existing_aliases_a = [
        _to_nfc(str(a)).strip()
        for a in (char_a.get("aliases") or [])
        if isinstance(a, str) and _to_nfc(a).strip()
    ]
    merged_aliases = list(existing_aliases_a)
    if keep_names_as_aliases:
        seen_cf = {name_a.casefold()} | {a.casefold() for a in merged_aliases}
        for candidate in [name_b, *(char_b.get("aliases") or [])]:
            if isinstance(candidate, str):
                norm_cand = _to_nfc(candidate).strip()
                if norm_cand and norm_cand.casefold() not in seen_cf:
                    seen_cf.add(norm_cand.casefold())
                    merged_aliases.append(norm_cand)
        if len(merged_aliases) > 20:
            raise _tag_error(
                ValueError(
                    f"Sau khi gộp, {name_a} có quá 20 tên khác; bớt tên khác rồi gộp lại."
                ),
                "merge_alias_over",
                {"name": name_a},
            )

    char_name_by_id = {
        int(row[0]): _to_nfc(str(row[1])).strip()
        for row in connection.execute(
            "SELECT id, name FROM character WHERE book_id = ?",
            (book_id,),
        ).fetchall()
    }

    moved: dict[str, int] = {
        "scene": 0,
        "story_event": 0,
        "chapter_context": 0,
        "setting_profile": 0,
        "chapter_plan": 0,
        "character_goal": 0,
        "foreshadow": 0,
        "dialogue_speaker": 0,
        "character_knowledge": 0,
        "state_row": 0,
        "relation": 0,
        "character_pair": 0,
        "address_term": 0,
        "character_scene_trace": 0,
        "proposal": 0,
    }
    conflicts: list[dict[str, Any]] = []

    # 1. scene: pov_character_id và present_json
    scene_rows = connection.execute(
        "SELECT s.id, s.pov_character_id, s.present_json "
        "FROM scene s "
        "JOIN chapter c ON c.id = s.chapter_id "
        "WHERE c.book_id = ?",
        (book_id,),
    ).fetchall()
    for sc_row in scene_rows:
        sc_id = int(sc_row[0])
        old_pov = sc_row[1]
        new_pov = into_character_id if old_pov == character_id else old_pov
        raw_present = sc_row[2]
        try:
            present_list = (
                json.loads(raw_present)
                if isinstance(raw_present, str)
                else list(raw_present or [])
            )
        except json.JSONDecodeError:
            present_list = []
        if not isinstance(present_list, list):
            present_list = []

        new_present: list[Any] = []
        seen_present_cids: set[int] = set()
        present_has_b = False
        for entry in present_list:
            if isinstance(entry, dict):
                raw_ecid = entry.get("character_id")
                if not isinstance(raw_ecid, bool) and isinstance(raw_ecid, int):
                    if raw_ecid == character_id:
                        present_has_b = True
                        mapped_cid = into_character_id
                    else:
                        mapped_cid = raw_ecid
                    if mapped_cid in seen_present_cids:
                        continue
                    seen_present_cids.add(mapped_cid)
                    if mapped_cid != raw_ecid:
                        new_entry = dict(entry)
                        new_entry["character_id"] = mapped_cid
                        new_present.append(new_entry)
                    else:
                        new_present.append(entry)
                    continue
            new_present.append(entry)

        if old_pov == character_id or present_has_b:
            connection.execute(
                "UPDATE scene SET pov_character_id = ?, present_json = ? WHERE id = ?",
                (
                    new_pov,
                    json.dumps(new_present, ensure_ascii=False),
                    sc_id,
                ),
            )
            moved["scene"] += 1

    # 2. story_event: character_ids và hidden_witness_ids
    ev_rows = connection.execute(
        "SELECT id, character_ids, hidden_witness_ids "
        "FROM story_event WHERE book_id = ?",
        (book_id,),
    ).fetchall()
    for ev_row in ev_rows:
        ev_id = int(ev_row[0])
        try:
            orig_cids = json.loads(ev_row[1] or "[]")
        except json.JSONDecodeError:
            orig_cids = []
        try:
            orig_hwids = json.loads(ev_row[2] or "[]")
        except json.JSONDecodeError:
            orig_hwids = []
        if not isinstance(orig_cids, list):
            orig_cids = []
        if not isinstance(orig_hwids, list):
            orig_hwids = []

        has_b = character_id in orig_cids or character_id in orig_hwids
        if not has_b:
            continue

        mapped_cids = _dedupe_int_list_preserve_order(
            [into_character_id if cid == character_id else cid for cid in orig_cids]
        )
        mapped_hwids = _dedupe_int_list_preserve_order(
            [into_character_id if cid == character_id else cid for cid in orig_hwids]
        )
        if into_character_id in mapped_cids:
            mapped_hwids = [cid for cid in mapped_hwids if cid != into_character_id]

        connection.execute(
            "UPDATE story_event SET character_ids = ?, hidden_witness_ids = ? WHERE id = ?",
            (
                json.dumps(mapped_cids, ensure_ascii=False),
                json.dumps(mapped_hwids, ensure_ascii=False),
                ev_id,
            ),
        )
        moved["story_event"] += 1

    # 3. chapter_context: present_character_ids
    cc_rows = connection.execute(
        "SELECT cc.chapter_id, cc.present_character_ids "
        "FROM chapter_context cc "
        "JOIN chapter c ON c.id = cc.chapter_id "
        "WHERE c.book_id = ?",
        (book_id,),
    ).fetchall()
    for cc_row in cc_rows:
        chap_id = int(cc_row[0])
        try:
            orig_ids = json.loads(cc_row[1] or "[]")
        except json.JSONDecodeError:
            orig_ids = []
        if isinstance(orig_ids, list) and character_id in orig_ids:
            mapped_ids = _dedupe_int_list_preserve_order(
                [into_character_id if cid == character_id else cid for cid in orig_ids]
            )
            connection.execute(
                "UPDATE chapter_context SET present_character_ids = ? WHERE chapter_id = ?",
                (json.dumps(mapped_ids, ensure_ascii=False), chap_id),
            )
            moved["chapter_context"] += 1

    # 4. setting_profile: pov_character_id
    cur_sp = connection.execute(
        "UPDATE setting_profile SET pov_character_id = ? "
        "WHERE book_id = ? AND pov_character_id = ?",
        (into_character_id, book_id, character_id),
    )
    moved["setting_profile"] = int(cur_sp.rowcount)

    # 5. chapter_plan: outline_json và brief_json (không đổi brief_text)
    old_ref = f"C-{character_id}"
    new_ref = f"C-{into_character_id}"
    cp_rows = connection.execute(
        "SELECT cp.id, cp.outline_json, cp.brief_json "
        "FROM chapter_plan cp "
        "JOIN chapter c ON c.id = cp.chapter_id "
        "WHERE c.book_id = ?",
        (book_id,),
    ).fetchall()
    for cp_row in cp_rows:
        cp_id = int(cp_row[0])
        raw_outline = cp_row[1]
        raw_brief = cp_row[2]
        plan_changed = False
        new_outline_str = raw_outline
        new_brief_str = raw_brief

        if isinstance(raw_outline, str) and raw_outline.strip():
            try:
                outline_obj = json.loads(raw_outline)
            except json.JSONDecodeError:
                outline_obj = None
            if outline_obj is not None:
                rewritten_outline, outline_changed = _rewrite_json_exact_char_ref(
                    outline_obj, old_ref, new_ref
                )
                if outline_changed:
                    new_outline_str = json.dumps(rewritten_outline, ensure_ascii=False)
                    plan_changed = True

        if isinstance(raw_brief, str) and raw_brief.strip():
            try:
                brief_obj = json.loads(raw_brief)
            except json.JSONDecodeError:
                brief_obj = None
            if brief_obj is not None:
                rewritten_brief, brief_changed = _rewrite_json_exact_char_ref(
                    brief_obj, old_ref, new_ref
                )
                if brief_changed:
                    new_brief_str = json.dumps(rewritten_brief, ensure_ascii=False)
                    plan_changed = True

        if plan_changed:
            connection.execute(
                "UPDATE chapter_plan SET outline_json = ?, brief_json = ? WHERE id = ?",
                (new_outline_str, new_brief_str, cp_id),
            )
            moved["chapter_plan"] += 1

    # 6. character_goal
    cur_cg = connection.execute(
        "UPDATE character_goal SET character_id = ? WHERE character_id = ?",
        (into_character_id, character_id),
    )
    moved["character_goal"] = int(cur_cg.rowcount)

    # 7. foreshadow.holder_character_id
    cur_fs = connection.execute(
        "UPDATE foreshadow SET holder_character_id = ? "
        "WHERE book_id = ? AND holder_character_id = ?",
        (into_character_id, book_id, character_id),
    )
    moved["foreshadow"] = int(cur_fs.rowcount)

    # 8. dialogue_speaker.character_id
    cur_ds = connection.execute(
        "UPDATE dialogue_speaker SET character_id = ? WHERE character_id = ?",
        (into_character_id, character_id),
    )
    moved["dialogue_speaker"] = int(cur_ds.rowcount)

    # 9. character_knowledge: character_id (trùng story_fact_id -> giữ A, xóa B) & told_by_character_id
    moved_ck_ids: set[int] = set()
    a_ck_rows = connection.execute(
        "SELECT id, story_fact_id FROM character_knowledge WHERE character_id = ?",
        (into_character_id,),
    ).fetchall()
    a_ck_by_fact = {int(r[1]): int(r[0]) for r in a_ck_rows}

    b_ck_rows = connection.execute(
        "SELECT id, story_fact_id FROM character_knowledge "
        "WHERE character_id = ? ORDER BY id ASC",
        (character_id,),
    ).fetchall()
    for b_ck in b_ck_rows:
        b_ck_id = int(b_ck[0])
        sf_id = int(b_ck[1])
        if sf_id in a_ck_by_fact:
            fact_row = connection.execute(
                "SELECT label FROM story_fact WHERE id = ?", (sf_id,)
            ).fetchone()
            fact_label = str(fact_row[0]) if fact_row is not None else ""
            connection.execute(
                "DELETE FROM character_knowledge WHERE id = ?",
                (b_ck_id,),
            )
            conflicts.append(
                {
                    "code": "merge_conflict",
                    "table": "character_knowledge",
                    "kept_id": a_ck_by_fact[sf_id],
                    "dropped_id": b_ck_id,
                    "message": (
                        f'Cả {name_b} và {name_a} đều có ghi chép về "{fact_label}" '
                        f"trong Ai biết gì; app giữ phần của {name_a}."
                    ),
                }
            )
        else:
            connection.execute(
                "UPDATE character_knowledge SET character_id = ? WHERE id = ?",
                (into_character_id, b_ck_id),
            )
            a_ck_by_fact[sf_id] = b_ck_id
            moved_ck_ids.add(b_ck_id)

    told_b_rows = connection.execute(
        "SELECT id, character_id FROM character_knowledge WHERE told_by_character_id = ?",
        (character_id,),
    ).fetchall()
    for tb_row in told_b_rows:
        tb_id = int(tb_row[0])
        new_told = (
            None if int(tb_row[1]) == into_character_id else into_character_id
        )
        connection.execute(
            "UPDATE character_knowledge SET told_by_character_id = ? WHERE id = ?",
            (new_told, tb_id),
        )
        moved_ck_ids.add(tb_id)

    self_told_rows = connection.execute(
        "SELECT id FROM character_knowledge "
        "WHERE character_id = ? AND told_by_character_id = ?",
        (into_character_id, into_character_id),
    ).fetchall()
    for st_row in self_told_rows:
        st_id = int(st_row[0])
        connection.execute(
            "UPDATE character_knowledge SET told_by_character_id = NULL WHERE id = ?",
            (st_id,),
        )
        moved_ck_ids.add(st_id)
    moved["character_knowledge"] = len(moved_ck_ids)

    # 10. state_row: trùng attr_key đang mở (valid_to_day IS NULL) -> giữ A, xóa B
    attr_labels = load_character_card_schema()["state"]["attrs"]
    a_open_states = {
        str(r[1]): int(r[0])
        for r in connection.execute(
            "SELECT id, attr_key FROM state_row "
            "WHERE subject_character_id = ? AND valid_to_day IS NULL",
            (into_character_id,),
        ).fetchall()
    }
    b_state_rows = connection.execute(
        "SELECT id, attr_key, valid_to_day FROM state_row "
        "WHERE subject_character_id = ? ORDER BY id ASC",
        (character_id,),
    ).fetchall()
    for bs_row in b_state_rows:
        bs_id = int(bs_row[0])
        attr_key = str(bs_row[1])
        if bs_row[2] is None and attr_key in a_open_states:
            connection.execute("DELETE FROM state_row WHERE id = ?", (bs_id,))
            conflicts.append(
                {
                    "code": "merge_conflict",
                    "table": "state_row",
                    "kept_id": a_open_states[attr_key],
                    "dropped_id": bs_id,
                    "message": (
                        f'Cả {name_b} và {name_a} đều có mục "{attr_labels.get(attr_key, attr_key)}" '
                        f"trong Tình trạng hiện tại; app giữ phần của {name_a}."
                    ),
                }
            )
        else:
            connection.execute(
                "UPDATE state_row SET subject_character_id = ? WHERE id = ?",
                (into_character_id, bs_id),
            )
            moved["state_row"] += 1

    # 11. relation: tự trỏ A -> A hoặc trùng cặp đang mở -> giữ A, xóa B
    a_open_rels = {
        (int(r[1]), int(r[2])): int(r[0])
        for r in connection.execute(
            "SELECT id, from_character_id, to_character_id FROM relation "
            "WHERE (from_character_id = ? OR to_character_id = ?) "
            "AND to_chapter_number IS NULL AND valid_to_day IS NULL",
            (into_character_id, into_character_id),
        ).fetchall()
    }
    b_rel_rows = connection.execute(
        "SELECT id, from_character_id, to_character_id, to_chapter_number, valid_to_day "
        "FROM relation WHERE from_character_id = ? OR to_character_id = ? ORDER BY id ASC",
        (character_id, character_id),
    ).fetchall()
    for br_row in b_rel_rows:
        br_id = int(br_row[0])
        orig_from = int(br_row[1])
        orig_to = int(br_row[2])
        new_from = into_character_id if orig_from == character_id else orig_from
        new_to = into_character_id if orig_to == character_id else orig_to
        if new_from == new_to:
            connection.execute("DELETE FROM relation WHERE id = ?", (br_id,))
            conflicts.append(
                {
                    "code": "merge_conflict",
                    "table": "relation",
                    "kept_id": None,
                    "dropped_id": br_id,
                    "message": (
                        f"Bỏ quan hệ giữa {name_b} và {name_a}, "
                        f"vì hai người nay là một."
                    ),
                }
            )
        elif (
            br_row[3] is None
            and br_row[4] is None
            and (new_from, new_to) in a_open_rels
        ):
            other_id = new_to if new_from == into_character_id else new_from
            other_name = char_name_by_id.get(other_id, f"C-{other_id}")
            connection.execute("DELETE FROM relation WHERE id = ?", (br_id,))
            conflicts.append(
                {
                    "code": "merge_conflict",
                    "table": "relation",
                    "kept_id": a_open_rels[(new_from, new_to)],
                    "dropped_id": br_id,
                    "message": (
                        f"Cả {name_b} và {name_a} đều có quan hệ "
                        f"với {other_name}; app giữ phần của {name_a}."
                    ),
                }
            )
        else:
            connection.execute(
                "UPDATE relation SET from_character_id = ?, to_character_id = ? WHERE id = ?",
                (new_from, new_to, br_id),
            )
            moved["relation"] += 1

    # 11b. character_pair: tự trỏ A <-> A -> xóa; trùng cặp với người thứ ba -> giữ A, xóa B; giữ first < second
    a_pairs = {
        (int(r[1]), int(r[2])): int(r[0])
        for r in connection.execute(
            "SELECT id, first_character_id, second_character_id "
            "FROM character_pair "
            "WHERE first_character_id = ? OR second_character_id = ?",
            (into_character_id, into_character_id),
        ).fetchall()
    }
    b_pair_rows = connection.execute(
        "SELECT id, first_character_id, second_character_id "
        "FROM character_pair "
        "WHERE first_character_id = ? OR second_character_id = ? ORDER BY id ASC",
        (character_id, character_id),
    ).fetchall()
    for bp_row in b_pair_rows:
        bp_id = int(bp_row[0])
        orig_first = int(bp_row[1])
        orig_second = int(bp_row[2])
        raw_first = into_character_id if orig_first == character_id else orig_first
        raw_second = into_character_id if orig_second == character_id else orig_second
        if raw_first == raw_second:
            connection.execute("DELETE FROM character_pair WHERE id = ?", (bp_id,))
            conflicts.append(
                {
                    "code": "merge_conflict",
                    "table": "character_pair",
                    "kept_id": None,
                    "dropped_id": bp_id,
                    "message": (
                        f"Bỏ thẻ đôi giữa {name_b} và {name_a}, "
                        f"vì hai người nay là một."
                    ),
                }
            )
            continue
        new_first, new_second = min(raw_first, raw_second), max(raw_first, raw_second)
        if (new_first, new_second) in a_pairs:
            other_id = new_second if new_first == into_character_id else new_first
            other_name = char_name_by_id.get(other_id, f"C-{other_id}")
            connection.execute("DELETE FROM character_pair WHERE id = ?", (bp_id,))
            conflicts.append(
                {
                    "code": "merge_conflict",
                    "table": "character_pair",
                    "kept_id": a_pairs[(new_first, new_second)],
                    "dropped_id": bp_id,
                    "message": (
                        f"Cả {name_b} và {name_a} đều có thẻ đôi "
                        f"với {other_name}; app giữ thẻ của {name_a}."
                    ),
                }
            )
        else:
            connection.execute(
                "UPDATE character_pair SET first_character_id = ?, second_character_id = ? "
                "WHERE id = ?",
                (new_first, new_second, bp_id),
            )
            a_pairs[(new_first, new_second)] = bp_id
            moved["character_pair"] += 1

    # 12. address_term: tự trỏ A <-> A hoặc trùng (speaker, listener) đang mở -> giữ A, xóa B
    a_open_ats = {
        (int(r[1]), int(r[2])): int(r[0])
        for r in connection.execute(
            "SELECT id, speaker_character_id, listener_character_id "
            "FROM address_term "
            "WHERE (speaker_character_id = ? OR listener_character_id = ?) "
            "AND valid_to_day IS NULL",
            (into_character_id, into_character_id),
        ).fetchall()
    }
    b_at_rows = connection.execute(
        "SELECT id, speaker_character_id, listener_character_id, valid_to_day "
        "FROM address_term "
        "WHERE speaker_character_id = ? OR listener_character_id = ? ORDER BY id ASC",
        (character_id, character_id),
    ).fetchall()
    for bat_row in b_at_rows:
        bat_id = int(bat_row[0])
        orig_spk = int(bat_row[1])
        orig_lst = int(bat_row[2])
        new_spk = into_character_id if orig_spk == character_id else orig_spk
        new_lst = into_character_id if orig_lst == character_id else orig_lst
        if new_spk == new_lst:
            connection.execute("DELETE FROM address_term WHERE id = ?", (bat_id,))
            conflicts.append(
                {
                    "code": "merge_conflict",
                    "table": "address_term",
                    "kept_id": None,
                    "dropped_id": bat_id,
                    "message": (
                        f"Bỏ cách xưng hô giữa {name_b} và {name_a}, "
                        f"vì hai người nay là một."
                    ),
                }
            )
        elif bat_row[3] is None and (new_spk, new_lst) in a_open_ats:
            other_id = new_lst if new_spk == into_character_id else new_spk
            other_name = char_name_by_id.get(other_id, f"C-{other_id}")
            connection.execute("DELETE FROM address_term WHERE id = ?", (bat_id,))
            conflicts.append(
                {
                    "code": "merge_conflict",
                    "table": "address_term",
                    "kept_id": a_open_ats[(new_spk, new_lst)],
                    "dropped_id": bat_id,
                    "message": (
                        f"Cả {name_b} và {name_a} đều có cách xưng hô "
                        f"với {other_name}; app giữ phần của {name_a}."
                    ),
                }
            )
        else:
            connection.execute(
                "UPDATE address_term SET speaker_character_id = ?, listener_character_id = ? "
                "WHERE id = ?",
                (new_spk, new_lst, bat_id),
            )
            moved["address_term"] += 1

    # 12b. character_scene_trace: trùng (chapter_id, chapter_version_id) -> ghép nội dung B vào A rồi xóa B
    a_traces: dict[tuple[int, int], tuple[int, str]] = {}
    for r in connection.execute(
        "SELECT id, chapter_id, chapter_version_id, content FROM character_scene_trace "
        "WHERE character_id = ? ORDER BY id ASC",
        (into_character_id,),
    ).fetchall():
        key = (int(r[1]), int(r[2]))
        if key not in a_traces:
            a_traces[key] = (int(r[0]), str(r[3] or ""))

    b_trace_rows = connection.execute(
        "SELECT id, chapter_id, chapter_version_id, content FROM character_scene_trace "
        "WHERE character_id = ? ORDER BY id ASC",
        (character_id,),
    ).fetchall()
    for bt_row in b_trace_rows:
        bt_id = int(bt_row[0])
        bt_key = (int(bt_row[1]), int(bt_row[2]))
        if bt_key in a_traces:
            a_id, a_content_raw = a_traces[bt_key]
            a_text = _to_nfc(a_content_raw).strip()
            b_text = _to_nfc(str(bt_row[3] or "")).strip()
            if b_text and b_text != a_text:
                merged_text = b_text if not a_text else f"{a_text} {b_text}"
                connection.execute(
                    "UPDATE character_scene_trace SET content = ? WHERE id = ?",
                    (merged_text, a_id),
                )
                a_traces[bt_key] = (a_id, merged_text)
            connection.execute(
                "DELETE FROM character_scene_trace WHERE id = ?",
                (bt_id,),
            )
        else:
            connection.execute(
                "UPDATE character_scene_trace SET character_id = ? WHERE id = ?",
                (into_character_id, bt_id),
            )
            a_traces[bt_key] = (bt_id, str(bt_row[3] or ""))
            moved["character_scene_trace"] += 1

    # 13. proposal của B: giữ character_new như cũ; chuyển các mục pending khác sang A rồi lọc trùng/mất chỗ trỏ
    pending_new_proposals = connection.execute(
        "SELECT id, payload_json FROM proposal "
        "WHERE character_id = ? AND kind = 'character_new' AND status = 'pending'",
        (character_id,),
    ).fetchall()
    for p_row in pending_new_proposals:
        try:
            p_obj = json.loads(p_row[1] or "{}")
            if not isinstance(p_obj, dict):
                p_obj = {}
        except json.JSONDecodeError:
            p_obj = {}
        p_obj["merged_into_character_id"] = into_character_id
        connection.execute(
            "UPDATE proposal SET status = 'accepted', payload_json = ? WHERE id = ?",
            (json.dumps(p_obj, ensure_ascii=False), int(p_row[0])),
        )

    from app.pipeline.update_state import _proposal_slot_key

    def _is_int_id(val: Any) -> bool:
        return not isinstance(val, bool) and isinstance(val, int)

    def _dismiss_merge_proposal(
        prop_id: int,
        kept_id: int | None,
        message: str,
    ) -> None:
        connection.execute(
            "UPDATE proposal SET status = 'dismissed' WHERE id = ?",
            (prop_id,),
        )
        conflicts.append(
            {
                "code": "merge_conflict",
                "table": "proposal",
                "kept_id": kept_id,
                "dropped_id": prop_id,
                "message": message,
            }
        )

    all_pending_rows = connection.execute(
        "SELECT id, kind, character_id, payload_json FROM proposal "
        "WHERE book_id = ? AND status = 'pending' AND kind != 'character_new' "
        "ORDER BY id ASC",
        (book_id,),
    ).fetchall()

    proposal_items: list[dict[str, Any]] = []
    for p_row in all_pending_rows:
        prop_id = int(p_row[0])
        kind = str(p_row[1])
        orig_cid = int(p_row[2]) if p_row[2] is not None else None
        try:
            payload = json.loads(p_row[3] or "{}")
            if not isinstance(payload, dict):
                payload = {}
        except json.JSONDecodeError:
            payload = {}

        orig_li = payload.get("listener_character_id")
        has_listener_b = (
            kind in ("address_new", "address_change")
            and _is_int_id(orig_li)
            and int(orig_li) == character_id
        )
        orig_p_first = payload.get("first_character_id")
        orig_p_second = payload.get("second_character_id")
        has_bond_b = kind == "bond_new" and (
            (_is_int_id(orig_p_first) and int(orig_p_first) == character_id)
            or (_is_int_id(orig_p_second) and int(orig_p_second) == character_id)
        )
        from_b = (orig_cid == character_id) or has_listener_b or has_bond_b
        new_cid = into_character_id if orig_cid == character_id else orig_cid
        payload_changed = False
        if has_listener_b:
            payload["listener_character_id"] = into_character_id
            payload_changed = True
        if has_bond_b and _is_int_id(orig_p_first) and _is_int_id(orig_p_second):
            mapped_first = (
                into_character_id
                if int(orig_p_first) == character_id
                else int(orig_p_first)
            )
            mapped_second = (
                into_character_id
                if int(orig_p_second) == character_id
                else int(orig_p_second)
            )
            if mapped_first != mapped_second and mapped_first > mapped_second:
                mapped_first, mapped_second = mapped_second, mapped_first
                old_12 = payload.get("first_to_second")
                old_21 = payload.get("second_to_first")
                if old_21 is not None or old_12 is not None:
                    payload["first_to_second"] = old_21 if isinstance(old_21, dict) else {}
                    payload["second_to_first"] = old_12 if isinstance(old_12, dict) else {}
            payload["first_character_id"] = mapped_first
            payload["second_character_id"] = mapped_second
            new_cid = mapped_first
            payload_changed = True

        if new_cid != orig_cid or payload_changed:
            connection.execute(
                "UPDATE proposal SET character_id = ?, payload_json = ? WHERE id = ?",
                (
                    new_cid,
                    json.dumps(payload, ensure_ascii=False),
                    prop_id,
                ),
            )

        proposal_items.append(
            {
                "id": prop_id,
                "kind": kind,
                "character_id": new_cid,
                "payload": payload,
                "from_b": from_b,
                "dismissed": False,
            }
        )

    for item in proposal_items:
        if not item["from_b"]:
            continue
        prop_id = int(item["id"])
        kind = str(item["kind"])
        cid = item["character_id"]
        payload = item["payload"]

        if kind == "bond_new":
            b_first = payload.get("first_character_id")
            b_second = payload.get("second_character_id")
            if _is_int_id(b_first) and _is_int_id(b_second):
                if int(b_first) == int(b_second):
                    _dismiss_merge_proposal(
                        prop_id,
                        None,
                        f"Bỏ đề xuất thẻ đôi giữa {name_b} và {name_a}, vì hai người nay là một.",
                    )
                    item["dismissed"] = True
                    continue
                if (int(b_first), int(b_second)) in a_pairs:
                    _dismiss_merge_proposal(
                        prop_id,
                        None,
                        f"Bỏ một đề xuất thẻ đôi của {name_b}, vì {name_a} đã có thẻ đôi với người ấy.",
                    )
                    item["dismissed"] = True
                    continue
            continue

        if kind in ("address_new", "address_change"):
            li_id = payload.get("listener_character_id")
            if cid is not None and _is_int_id(li_id) and int(cid) == int(li_id):
                _dismiss_merge_proposal(
                    prop_id,
                    None,
                    f"Bỏ đề xuất xưng hô giữa {name_b} và {name_a}, vì hai người nay là một.",
                )
                item["dismissed"] = True
                continue

        if kind == "address_change":
            at_id = payload.get("address_term_id")
            at_exists = (
                _is_int_id(at_id)
                and connection.execute(
                    "SELECT 1 FROM address_term WHERE id = ?",
                    (int(at_id),),
                ).fetchone()
                is not None
            )
            if not at_exists:
                _dismiss_merge_proposal(
                    prop_id,
                    None,
                    f"Bỏ một đề xuất đổi xưng hô của {name_b}, vì cách xưng hô cần đổi không còn.",
                )
                item["dismissed"] = True
                continue

        elif kind == "address_new":
            li_id = payload.get("listener_character_id")
            if cid is not None and _is_int_id(li_id):
                open_at = connection.execute(
                    "SELECT id FROM address_term "
                    "WHERE speaker_character_id = ? AND listener_character_id = ? "
                    "AND valid_to_day IS NULL "
                    "ORDER BY id ASC LIMIT 1",
                    (int(cid), int(li_id)),
                ).fetchone()
                if open_at is not None:
                    _dismiss_merge_proposal(
                        prop_id,
                        None,
                        f"Bỏ một đề xuất xưng hô mới của {name_b}, vì cặp ấy đã có cách xưng hô.",
                    )
                    item["dismissed"] = True
                    continue

    seen_proposal_slots: dict[tuple[Any, ...], int] = {}
    for item in proposal_items:
        if item["dismissed"] or item["from_b"]:
            continue
        slot = _proposal_slot_key(
            str(item["kind"]),
            item["character_id"],
            item["payload"],
        )
        seen_proposal_slots.setdefault(slot, int(item["id"]))

    for item in proposal_items:
        if item["dismissed"] or not item["from_b"]:
            continue
        prop_id = int(item["id"])
        slot = _proposal_slot_key(
            str(item["kind"]),
            item["character_id"],
            item["payload"],
        )
        if slot in seen_proposal_slots:
            _dismiss_merge_proposal(
                prop_id,
                seen_proposal_slots[slot],
                f"Cả {name_b} và {name_a} đều có đề xuất chờ duyệt cho cùng một mục; app giữ đề xuất của {name_a}.",
            )
            item["dismissed"] = True
        else:
            seen_proposal_slots[slot] = prop_id
            moved["proposal"] += 1

    # 14. Cập nhật A (tên khác nếu chọn, last_seen_chapter_number) và đưa B vào thùng rác
    last_a = char_a.get("last_seen_chapter_number")
    last_b = char_b.get("last_seen_chapter_number")
    if last_a is not None and last_b is not None:
        new_last_seen: int | None = max(int(last_a), int(last_b))
    elif last_a is not None:
        new_last_seen = int(last_a)
    elif last_b is not None:
        new_last_seen = int(last_b)
    else:
        new_last_seen = None

    if keep_names_as_aliases:
        connection.execute(
            "UPDATE character SET aliases = ?, last_seen_chapter_number = ? WHERE id = ?",
            (
                json.dumps(merged_aliases, ensure_ascii=False),
                new_last_seen,
                into_character_id,
            ),
        )
    elif new_last_seen != last_a:
        connection.execute(
            "UPDATE character SET last_seen_chapter_number = ? WHERE id = ?",
            (new_last_seen, into_character_id),
        )

    connection.execute(
        "UPDATE character SET deleted = 1 WHERE id = ?",
        (character_id,),
    )

    # 15. Ghi một dòng nhật ký ledger_change
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    connection.execute(
        "INSERT INTO ledger_change ("
        "chapter_version_id, target_table, target_id, action, "
        "before_json, after_json, undone, created_at"
        ") VALUES (NULL, 'character', ?, 'update', ?, ?, 0, ?)",
        (
            character_id,
            json.dumps({"deleted": 0}, ensure_ascii=False),
            json.dumps(
                {
                    "deleted": 1,
                    "merged_into_character_id": into_character_id,
                    "moved": moved,
                    "conflicts": conflicts,
                },
                ensure_ascii=False,
            ),
            created_at,
        ),
    )

    updated_a = _get_character(connection, into_character_id)
    assert updated_a is not None
    return {
        "character": updated_a,
        "merged_character_id": character_id,
        "moved": moved,
        "conflicts": conflicts,
    }


def merge_characters(
    connection: sqlite3.Connection,
    character_id: int,
    into_character_id: int,
    keep_names_as_aliases: bool = False,
    *, _manual: bool = False,
) -> dict[str, Any]:
    """Gộp nhân vật character_id vào into_character_id trong một giao dịch duy nhất."""
    try:
        before = _get_character(connection, character_id) if _manual else None
        result = _merge_characters_in_tx(
            connection,
            character_id=character_id,
            into_character_id=into_character_id,
            keep_names_as_aliases=keep_names_as_aliases,
        )
        if _manual:
            _record_character(connection, before, _get_character(connection, character_id), "delete")
        connection.commit()
        return result
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
