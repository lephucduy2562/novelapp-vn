"""Đọc và cập nhật hồ sơ bối cảnh (setting_profile) của một cuốn sách."""

from datetime import date
import json
import re
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book
from app.world import author_edit

VALID_CULTURAL_SPHERES: frozenset[str] = frozenset(
    {
        "vn_indigenous",
        "east_asian_sinosphere",
        "western_euro_american",
        "global_multicultural",
        "fictional_neutral",
    }
)

VALID_TEMPORAL_ERAS: frozenset[str] = frozenset(
    {
        "pre_modern",
        "early_modern_transitional",
        "contemporary_modern",
        "futuristic",
        "apocalypse",
    }
)

VALID_WORLD_RULE_MODES: frozenset[str] = frozenset(
    {
        "mundane_realistic",
        "martial_arts",
        "cultivation_qi_alchemy",
        "magic_supernatural_esoteric",
        "ghost_occult",
    }
)

# Giữ đúng thứ tự trên màn chọn; danh sách lưu trong DB và câu dặn AI đều xếp theo thứ tự này.
VALID_STORY_ELEMENTS: tuple[str, ...] = (
    "transmigration",
    "rebirth",
    "system",
    "game_world",
    "multi_world",
)

VALID_NARRATIVE_POVS: frozenset[str] = frozenset(
    {
        "first_person",
        "second_person",
        "third_limited",
    }
)

VALID_CALENDAR_KINDS: frozenset[str] = frozenset({"none", "solar"})

_DATE_YYYY_MM_DD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_CHAR_REF_RE = re.compile(r"^C-([1-9][0-9]*)$")

_ALLOWED_PROFILE_KEYS: frozenset[str] = frozenset(
    {
        "cultural_sphere",
        "temporal_era",
        "world_rule_mode",
        "story_elements",
        "narrative_pov",
        "pov_character_id",
        "calendar_kind",
        "calendar_start_date",
        "custom_year_start",
        "custom_year_template",
    }
)


def _default_setting_profile(book_id: int) -> dict[str, Any]:
    return {
        "book_id": book_id,
        "cultural_sphere": None,
        "temporal_era": None,
        "world_rule_mode": None,
        "story_elements": None,
        "narrative_pov": "third_limited",
        "pov_character_id": None,
        "calendar_kind": "none",
        "calendar_start_date": None,
        "custom_year_start": None,
        "custom_year_template": None,
    }


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _validate_nullable_enum(
    value: Any,
    valid_set: frozenset[str],
    field_label_vi: str,
) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value not in valid_set:
        raise ValueError(f"{field_label_vi} không hợp lệ: '{value}'.")
    return value


def _validate_story_elements(value: Any) -> list[str] | None:
    """None là chưa chọn, danh sách rỗng là tác giả chọn "Không có"."""
    if value is None:
        return None
    if not isinstance(value, list):
        raise ValueError("Điều đặc biệt phải là một danh sách.")
    for item in value:
        if not isinstance(item, str) or item not in VALID_STORY_ELEMENTS:
            raise ValueError(f"Điều đặc biệt không hợp lệ: '{item}'.")
    return [item for item in VALID_STORY_ELEMENTS if item in value]


def _validate_required_enum(
    value: Any,
    valid_set: frozenset[str],
    field_label_vi: str,
) -> str:
    if not isinstance(value, str) or value not in valid_set:
        raise ValueError(f"{field_label_vi} không hợp lệ: '{value}'.")
    return value


def get_setting_profile(
    connection: sqlite3.Connection,
    book_id: int,
) -> dict[str, Any]:
    """Đọc hồ sơ bối cảnh của sách; nếu chưa có hàng thì trả về mặc định (không ghi DB)."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    cur = connection.execute(
        "SELECT book_id, cultural_sphere, temporal_era, world_rule_mode, story_elements, "
        "narrative_pov, pov_character_id, calendar_kind, calendar_start_date, "
        "custom_year_start, custom_year_template "
        "FROM setting_profile WHERE book_id = ?",
        (book_id,),
    )
    row = cur.fetchone()
    if row is None:
        return _default_setting_profile(book_id)
    profile = _row_to_dict(cur, row)
    if profile["story_elements"] is not None:
        profile["story_elements"] = json.loads(profile["story_elements"])
    return profile


def _validate_pov_character_id(
    connection: sqlite3.Connection,
    book_id: int,
    raw_value: Any,
    current_value: int | None,
) -> int | None:
    if raw_value is None:
        return None
    if isinstance(raw_value, bool) or not isinstance(raw_value, int):
        raise _tag_error(
            ValueError(f"Nhân vật điểm nhìn không hợp lệ: '{raw_value}'."),
            "pf_narr_invalid",
        )
    if current_value is not None and raw_value == current_value:
        return raw_value
    cur = connection.execute(
        "SELECT book_id, deleted FROM character WHERE id = ?",
        (raw_value,),
    )
    row = cur.fetchone()
    if row is None or int(row[0]) != book_id or int(row[1]) != 0:
        raise _tag_error(
            ValueError(f"Nhân vật điểm nhìn không hợp lệ: '{raw_value}'."),
            "pf_narr_invalid",
        )
    return raw_value


def _validate_calendar_start_date(raw_value: Any) -> str:
    if not isinstance(raw_value, str) or _DATE_YYYY_MM_DD_RE.fullmatch(raw_value) is None:
        raise _tag_error(
            ValueError(f"Ngày mở đầu không hợp lệ: '{raw_value}'."),
            "pf_day1_invalid",
        )
    year = int(raw_value[:4])
    if year < 1 or year > 9999:
        raise _tag_error(
            ValueError(f"Ngày mở đầu không hợp lệ: '{raw_value}'."),
            "pf_day1_invalid",
        )
    try:
        date.fromisoformat(raw_value)
    except ValueError as err:
        raise _tag_error(
            ValueError(f"Ngày mở đầu không hợp lệ: '{raw_value}'."),
            "pf_day1_invalid",
        ) from err
    return raw_value


def _validate_custom_year(
    raw_year_start: Any,
    raw_year_template: Any,
) -> tuple[int | None, str | None]:
    if (raw_year_start is None) != (raw_year_template is None):
        raise _tag_error(
            ValueError("Năm tự đặt cần cả số năm và mẫu chữ năm."),
            "pf_year_need_both",
        )
    if raw_year_start is None:
        return None, None
    if isinstance(raw_year_start, bool) or not isinstance(raw_year_start, int):
        raise _tag_error(
            ValueError(f"Năm tự đặt không hợp lệ: '{raw_year_start}'."),
            "pf_year_invalid",
        )
    if not isinstance(raw_year_template, str):
        raise _tag_error(
            ValueError("Mẫu chữ năm phải có đúng một {n}, tối đa 60 ký tự."),
            "pf_year_tpl_invalid",
        )
    normalized_template = unicodedata.normalize("NFC", raw_year_template).strip()
    if (
        len(normalized_template) < 1
        or len(normalized_template) > 60
        or normalized_template.count("{n}") != 1
    ):
        raise _tag_error(
            ValueError("Mẫu chữ năm phải có đúng một {n}, tối đa 60 ký tự."),
            "pf_year_tpl_invalid",
        )
    return raw_year_start, normalized_template


def _normalize_char_token(raw_value: Any) -> tuple[str, Any] | None:
    if raw_value is None or isinstance(raw_value, bool):
        return None
    if isinstance(raw_value, int):
        return ("id", raw_value)
    if isinstance(raw_value, str):
        norm = unicodedata.normalize("NFC", raw_value).strip()
        if not norm:
            return None
        matched = _CHAR_REF_RE.fullmatch(norm)
        if matched is not None:
            return ("id", int(matched.group(1)))
        return ("str", norm)
    return None


def is_parallel_scene(
    main_pov_character_id: Any,
    pov_character_id: Any,
    present_ids: Any,
) -> bool:
    """Trả True nếu cảnh có điểm nhìn khác người điểm nhìn chính và người đó vắng mặt."""
    main_token = _normalize_char_token(main_pov_character_id)
    pov_token = _normalize_char_token(pov_character_id)
    if main_token is None or pov_token is None or pov_token == main_token:
        return False

    present_tokens: set[tuple[str, Any]] = set()
    try:
        iterator = iter(present_ids if present_ids is not None else ())
    except TypeError:
        iterator = iter(())
    for item in iterator:
        tok = _normalize_char_token(item)
        if tok is not None:
            present_tokens.add(tok)

    return main_token not in present_tokens


def update_setting_profile(
    connection: sqlite3.Connection,
    book_id: int,
    profile: dict[str, Any],
    *,
    _action: str | None = None,
    _restored_from_id: int | None = None,
    _commit: bool = True,
) -> dict[str, Any]:
    """Ghi đè toàn bộ hồ sơ bối cảnh của sách (tạo mới nếu chưa có hàng)."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if not isinstance(profile, dict):
        raise ValueError("Hồ sơ bối cảnh không hợp lệ.")

    for key in profile:
        if key not in _ALLOWED_PROFILE_KEYS:
            raise ValueError(f"Trường không hợp lệ trong hồ sơ bối cảnh: '{key}'.")

    current_profile = get_setting_profile(connection, book_id)
    pov_character_id = _validate_pov_character_id(
        connection,
        book_id,
        profile.get("pov_character_id", None),
        current_profile.get("pov_character_id"),
    )

    cultural_sphere = _validate_nullable_enum(
        profile.get("cultural_sphere", None),
        VALID_CULTURAL_SPHERES,
        "Nếp sống",
    )
    temporal_era = _validate_nullable_enum(
        profile.get("temporal_era", None),
        VALID_TEMPORAL_ERAS,
        "Thời của truyện",
    )
    world_rule_mode = _validate_nullable_enum(
        profile.get("world_rule_mode", None),
        VALID_WORLD_RULE_MODES,
        "Sức mạnh khác thường",
    )
    story_elements = _validate_story_elements(profile.get("story_elements", None))
    narrative_pov = _validate_required_enum(
        profile["narrative_pov"] if "narrative_pov" in profile else "third_limited",
        VALID_NARRATIVE_POVS,
        "Ngôi kể",
    )

    if cultural_sphere == "vn_indigenous" and temporal_era == "early_modern_transitional":
        raise _tag_error(
            ValueError(
                "Truyện ở Việt Nam không chọn được thời Cận đại. Hãy chọn thời khác, hoặc chọn nếp sống Trung Hoa."
            ),
            "pf_era_mismatch",
        )

    calendar_kind = _validate_required_enum(
        profile["calendar_kind"] if "calendar_kind" in profile else "none",
        VALID_CALENDAR_KINDS,
        "Kiểu lịch",
    )
    if calendar_kind == "none":
        calendar_start_date = None
        custom_year_start = None
        custom_year_template = None
    else:
        calendar_start_date = _validate_calendar_start_date(
            profile.get("calendar_start_date", None)
        )
        custom_year_start, custom_year_template = _validate_custom_year(
            profile.get("custom_year_start", None),
            profile.get("custom_year_template", None),
        )

    new_profile_values = {
        "cultural_sphere": cultural_sphere,
        "temporal_era": temporal_era,
        "world_rule_mode": world_rule_mode,
        "story_elements": story_elements,
        "narrative_pov": narrative_pov,
        "pov_character_id": pov_character_id,
        "calendar_kind": calendar_kind,
        "calendar_start_date": calendar_start_date,
        "custom_year_start": custom_year_start,
        "custom_year_template": custom_year_template,
    }
    try:
        connection.execute(
            "INSERT INTO setting_profile ("
            "book_id, cultural_sphere, temporal_era, world_rule_mode, story_elements, "
            "narrative_pov, pov_character_id, calendar_kind, calendar_start_date, "
            "custom_year_start, custom_year_template"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(book_id) DO UPDATE SET "
            "cultural_sphere = excluded.cultural_sphere, "
            "temporal_era = excluded.temporal_era, "
            "world_rule_mode = excluded.world_rule_mode, "
            "story_elements = excluded.story_elements, "
            "narrative_pov = excluded.narrative_pov, "
            "pov_character_id = excluded.pov_character_id, "
            "calendar_kind = excluded.calendar_kind, "
            "calendar_start_date = excluded.calendar_start_date, "
            "custom_year_start = excluded.custom_year_start, "
            "custom_year_template = excluded.custom_year_template",
            (
                book_id,
                cultural_sphere,
                temporal_era,
                world_rule_mode,
                None if story_elements is None else json.dumps(story_elements),
                narrative_pov,
                pov_character_id,
                calendar_kind,
                calendar_start_date,
                custom_year_start,
                custom_year_template,
            ),
        )
        if _action:
            for field in author_edit._SETTING_PROFILE_SCALAR_FIELDS:
                old_val = current_profile.get(field)
                new_val = new_profile_values.get(field)
                if old_val != new_val:
                    author_edit._record_edit(
                        connection,
                        book_id,
                        "setting_profile",
                        book_id,
                        _action,
                        old_val,
                        new_val,
                        field=field,
                        restored_from_id=_restored_from_id,
                    )
            old_cal = author_edit._calendar_snapshot(current_profile)
            new_cal = author_edit._calendar_snapshot(new_profile_values)
            if old_cal != new_cal:
                author_edit._record_edit(
                    connection,
                    book_id,
                    "setting_profile",
                    book_id,
                    _action,
                    old_cal,
                    new_cal,
                    field="calendar_kind",
                    restored_from_id=_restored_from_id,
                )
        if _commit:
            connection.commit()
    except Exception:
        if _commit and connection.in_transaction:
            connection.rollback()
        raise
    return get_setting_profile(connection, book_id)
