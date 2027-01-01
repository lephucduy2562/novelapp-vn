"""Quản lý danh sách mốc lịch truyện (calendar_mark) của một cuốn sách."""

import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book

_ALLOWED_CALENDAR_MARK_KEYS: frozenset[str] = frozenset(
    {
        "story_day",
        "label",
    }
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _get_calendar_mark(
    connection: sqlite3.Connection,
    calendar_mark_id: int,
) -> dict[str, Any] | None:
    cur = connection.execute(
        "SELECT id, book_id, story_day, label FROM calendar_mark WHERE id = ?",
        (calendar_mark_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def _validate_story_day(day: Any) -> int:
    if day is None or isinstance(day, bool) or not isinstance(day, int):
        raise _tag_error(ValueError(f"Ngày truyện không hợp lệ: '{day}'."), "bn_day_invalid")
    return day


def _validate_label(label: Any) -> str:
    if not isinstance(label, str):
        raise _tag_error(ValueError("Nhãn mốc lịch không được để trống."), "bn_mark_label_empty")
    normalized = _to_nfc(label).strip()
    if not normalized:
        raise _tag_error(ValueError("Nhãn mốc lịch không được để trống."), "bn_mark_label_empty")
    if len(normalized) > 100:
        raise _tag_error(ValueError("Nhãn mốc lịch tối đa 100 ký tự."), "bn_mark_label_long")
    return normalized


def _check_duplicate_story_day(
    connection: sqlite3.Connection,
    book_id: int,
    story_day: int,
    exclude_id: int | None = None,
) -> None:
    query = "SELECT id FROM calendar_mark WHERE book_id = ? AND story_day = ?"
    params: list[Any] = [book_id, story_day]
    if exclude_id is not None:
        query += " AND id != ?"
        params.append(exclude_id)
    cur = connection.execute(query, params)
    dup_row = cur.fetchone()
    if dup_row is not None:
        existing_label_row = connection.execute(
            "SELECT label FROM calendar_mark WHERE book_id = ? AND story_day = ? LIMIT 1",
            (book_id, story_day),
        ).fetchone()
        existing_label = str(existing_label_row[0]) if existing_label_row else ""
        raise _tag_error(
            ValueError(f"Ngày {story_day} đã có mốc lịch."),
            "bn_mark_dup",
            {"d": story_day, "label": existing_label},
        )


def list_calendar_marks(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mốc lịch của sách, xếp theo story_day tăng dần."""
    book = get_book(connection, book_id)
    if book is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    cur = connection.execute(
        "SELECT id, book_id, story_day, label FROM calendar_mark "
        "WHERE book_id = ? ORDER BY story_day ASC, id ASC",
        (book_id,),
    )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_calendar_mark(
    connection: sqlite3.Connection,
    book_id: int,
    calendar_mark: dict[str, Any],
) -> dict[str, Any]:
    """Tạo mốc lịch mới cho cuốn sách."""
    book = get_book(connection, book_id)
    if book is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if not isinstance(calendar_mark, dict):
        raise ValueError("Dữ liệu mốc lịch không hợp lệ.")

    for key in calendar_mark:
        if key not in _ALLOWED_CALENDAR_MARK_KEYS:
            raise ValueError(f"Trường không hợp lệ trong mốc lịch: '{key}'.")

    if "story_day" not in calendar_mark:
        raise _tag_error(
            ValueError(f"Ngày truyện không hợp lệ: '{calendar_mark.get('story_day')}'."),
            "bn_day_invalid",
        )
    story_day = _validate_story_day(calendar_mark["story_day"])

    if "label" not in calendar_mark:
        raise _tag_error(ValueError("Nhãn mốc lịch không được để trống."), "bn_mark_label_empty")
    label = _validate_label(calendar_mark["label"])

    _check_duplicate_story_day(connection, book_id, story_day)

    cur = connection.execute(
        "INSERT INTO calendar_mark (book_id, story_day, label) VALUES (?, ?, ?)",
        (book_id, story_day, label),
    )
    calendar_mark_id = int(cur.lastrowid)
    connection.commit()

    created = _get_calendar_mark(connection, calendar_mark_id)
    assert created is not None
    return created


def update_calendar_mark(
    connection: sqlite3.Connection,
    calendar_mark_id: int,
    calendar_mark: dict[str, Any],
) -> dict[str, Any]:
    """Cập nhật mốc lịch (chỉ sửa các khóa có trong dict)."""
    existing = _get_calendar_mark(connection, calendar_mark_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy mốc lịch có id={calendar_mark_id}."),
            "er_not_found",
            {"thing_key": "er_thing_calendar"},
        )

    if not isinstance(calendar_mark, dict):
        raise ValueError("Dữ liệu mốc lịch không hợp lệ.")

    for key in calendar_mark:
        if key not in _ALLOWED_CALENDAR_MARK_KEYS:
            raise ValueError(f"Trường không hợp lệ trong mốc lịch: '{key}'.")

    if not calendar_mark:
        return existing

    book_id = int(existing["book_id"])
    updates: dict[str, Any] = {}

    if "story_day" in calendar_mark:
        new_day = _validate_story_day(calendar_mark["story_day"])
        _check_duplicate_story_day(connection, book_id, new_day, exclude_id=calendar_mark_id)
        updates["story_day"] = new_day

    if "label" in calendar_mark:
        updates["label"] = _validate_label(calendar_mark["label"])

    set_clauses: list[str] = []
    params: list[Any] = []
    for col, val in updates.items():
        set_clauses.append(f"{col} = ?")
        params.append(val)
    params.append(calendar_mark_id)

    connection.execute(
        f"UPDATE calendar_mark SET {', '.join(set_clauses)} WHERE id = ?",
        params,
    )
    connection.commit()

    updated = _get_calendar_mark(connection, calendar_mark_id)
    assert updated is not None
    return updated


def purge_calendar_mark(
    connection: sqlite3.Connection,
    calendar_mark_id: int,
) -> None:
    """Xóa hẳn một mốc lịch."""
    existing = _get_calendar_mark(connection, calendar_mark_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy mốc lịch có id={calendar_mark_id}."),
            "er_not_found",
            {"thing_key": "er_thing_calendar"},
        )

    connection.execute(
        "DELETE FROM calendar_mark WHERE id = ?",
        (calendar_mark_id,),
    )
    connection.commit()
