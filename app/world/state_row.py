"""CRUD và kiểm tra hợp lệ cho bảng hàng trạng thái nhân vật (state_row)."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage.library import get_book
from app.world.character_card import load_character_card_schema

_VALID_SOURCES: frozenset[str] = frozenset({"manual", "ai", "ai_suggested"})

_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "subject_character_id",
        "attr_key",
        "value",
        "quote",
        "valid_from_day",
        "valid_to_day",
        "from_chapter_number",
        "to_chapter_number",
        "from_story_event_id",
        "pinned",
        "last_used_chapter_number",
        "source",
    }
)

_SELECT_COLUMNS = (
    "id, book_id, subject_character_id, attr_key, value, quote, valid_from_day, "
    "valid_to_day, from_chapter_number, to_chapter_number, from_story_event_id, "
    "pinned, last_used_chapter_number, source, created_at"
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _ensure_book_exists(connection: sqlite3.Connection, book_id: int) -> None:
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )


def _validate_character_in_book(
    connection: sqlite3.Connection,
    book_id: int,
    character_id: Any,
) -> int:
    if isinstance(character_id, bool) or not isinstance(character_id, int):
        raise ValueError(f"Mã nhân vật không hợp lệ: '{character_id}'.")
    row = connection.execute(
        "SELECT book_id FROM character WHERE id = ?",
        (character_id,),
    ).fetchone()
    if row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )
    if int(row[0]) != book_id:
        raise _tag_error(
            ValueError(f"Nhân vật id={character_id} không thuộc sách id={book_id}."),
            "er_stale_page",
        )
    return character_id


def _validate_attr_key(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Loại trạng thái (attr_key) phải là chuỗi.")
    normalized = _to_nfc(value).strip()
    valid_attrs = load_character_card_schema()["state"]["attrs"]
    if normalized not in valid_attrs:
        raise ValueError(f"Loại trạng thái không hợp lệ: '{normalized}'.")
    return normalized


def _validate_value(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Giá trị trạng thái (value) phải là chuỗi không rỗng.")
    normalized = _to_nfc(value).strip()
    if not normalized:
        raise _tag_error(
            ValueError("Giá trị trạng thái (value) không được để trống."),
            "char_now_value_empty",
        )
    return normalized


def _validate_optional_int(value: Any, field_name: str, *, min_value: int | None = None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Trường '{field_name}' phải là số nguyên.")
    if min_value is not None and value < min_value:
        raise ValueError(f"Trường '{field_name}' phải lớn hơn hoặc bằng {min_value}.")
    return value


def _validate_flag_01(value: Any, field_name: str, *, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value not in (0, 1):
        raise ValueError(f"Trường '{field_name}' chỉ nhận 0 hoặc 1.")
    return value


def _validate_source(value: Any) -> str:
    if value is None:
        return "manual"
    if not isinstance(value, str):
        raise ValueError("Trường 'source' phải là chuỗi.")
    normalized = _to_nfc(value).strip()
    if normalized not in _VALID_SOURCES:
        raise ValueError(f"Nguồn dữ liệu không hợp lệ: '{normalized}'.")
    return normalized


def get_state_row(
    connection: sqlite3.Connection,
    state_row_id: int,
) -> dict[str, Any] | None:
    """Lấy một hàng trạng thái theo id; trả None nếu không có."""
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} FROM state_row WHERE id = ?",
        (state_row_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def list_state_rows(
    connection: sqlite3.Connection,
    book_id: int,
    subject_character_id: int | None = None,
    open_only: bool = True,
) -> list[dict[str, Any]]:
    """Liệt kê hàng trạng thái của sách (lọc theo nhân vật và trạng thái mở)."""
    _ensure_book_exists(connection, book_id)
    clauses = ["book_id = ?"]
    params: list[Any] = [book_id]
    if subject_character_id is not None:
        if isinstance(subject_character_id, bool) or not isinstance(subject_character_id, int):
            raise ValueError(f"Mã nhân vật không hợp lệ: '{subject_character_id}'.")
        clauses.append("subject_character_id = ?")
        params.append(subject_character_id)
    if open_only:
        clauses.append("to_chapter_number IS NULL")
    where_sql = " AND ".join(clauses)
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} FROM state_row WHERE {where_sql} ORDER BY id ASC",
        tuple(params),
    )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_state_row(
    connection: sqlite3.Connection,
    book_id: int,
    state_row: dict[str, Any],
) -> dict[str, Any]:
    """Tạo một hàng trạng thái mới cho nhân vật trong sách."""
    created = _insert_state_row(connection, book_id, state_row)
    connection.commit()
    return created


def _insert_state_row(
    connection: sqlite3.Connection,
    book_id: int,
    state_row: dict[str, Any],
) -> dict[str, Any]:
    """Ghi dòng trong giao dịch của bên gọi."""
    _ensure_book_exists(connection, book_id)
    if not isinstance(state_row, dict):
        raise ValueError("Dữ liệu hàng trạng thái phải là đối tượng.")
    for key in state_row:
        if key not in _ALLOWED_KEYS:
            raise ValueError(f"Trường không hợp lệ trong state_row: '{key}'.")

    subject_character_id = _validate_character_in_book(
        connection,
        book_id,
        state_row.get("subject_character_id"),
    )
    attr_key = _validate_attr_key(state_row.get("attr_key"))
    value = _validate_value(state_row.get("value"))
    raw_quote = state_row.get("quote", "")
    if raw_quote is None:
        quote = ""
    elif not isinstance(raw_quote, str):
        raise ValueError("Câu làm chứng (quote) phải là chuỗi.")
    else:
        quote = _to_nfc(raw_quote).strip()
    valid_from_day = _validate_optional_int(state_row.get("valid_from_day"), "valid_from_day")
    valid_to_day = _validate_optional_int(state_row.get("valid_to_day"), "valid_to_day")
    from_chapter_number = _validate_optional_int(
        state_row.get("from_chapter_number"),
        "from_chapter_number",
        min_value=1,
    )
    to_chapter_number = _validate_optional_int(
        state_row.get("to_chapter_number"),
        "to_chapter_number",
        min_value=1,
    )
    from_story_event_id = _validate_optional_int(
        state_row.get("from_story_event_id"),
        "from_story_event_id",
        min_value=1,
    )
    if from_story_event_id is not None:
        ev_row = connection.execute(
            "SELECT book_id FROM story_event WHERE id = ?",
            (from_story_event_id,),
        ).fetchone()
        if ev_row is None:
            raise _tag_error(
                LookupError(f"Không tìm thấy sự kiện có id={from_story_event_id}."),
                "er_not_found",
                {"thing_key": "er_thing_event"},
            )
        if int(ev_row[0]) != book_id:
            raise _tag_error(
                ValueError(f"Sự kiện id={from_story_event_id} không thuộc sách id={book_id}."),
                "er_stale_page",
            )

    pinned = _validate_flag_01(state_row.get("pinned", 0), "pinned")
    last_used_chapter_number = _validate_optional_int(
        state_row.get("last_used_chapter_number"),
        "last_used_chapter_number",
        min_value=1,
    )
    source = _validate_source(state_row.get("source", "manual"))
    created_at = _utc_now_iso()

    cur = connection.execute(
        "INSERT INTO state_row ("
        "book_id, subject_character_id, attr_key, value, quote, valid_from_day, "
        "valid_to_day, from_chapter_number, to_chapter_number, from_story_event_id, "
        "pinned, last_used_chapter_number, source, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            book_id,
            subject_character_id,
            attr_key,
            value,
            quote,
            valid_from_day,
            valid_to_day,
            from_chapter_number,
            to_chapter_number,
            from_story_event_id,
            pinned,
            last_used_chapter_number,
            source,
            created_at,
        ),
    )
    created = get_state_row(connection, int(cur.lastrowid))
    assert created is not None
    return created


def update_state_row(
    connection: sqlite3.Connection,
    state_row_id: int,
    state_row: dict[str, Any],
) -> dict[str, Any]:
    """Cập nhật hàng trạng thái (chỉ nhận khóa pinned: 0 hoặc 1)."""
    existing = get_state_row(connection, state_row_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy hàng trạng thái có id={state_row_id}."),
            "er_not_found",
            {"thing_key": "er_thing_state"},
        )
    if not isinstance(state_row, dict):
        raise ValueError("Dữ liệu hàng trạng thái phải là đối tượng.")
    for key in state_row:
        if key != "pinned":
            raise ValueError(f"Trường không hợp lệ khi cập nhật state_row: '{key}'.")
    if "pinned" not in state_row:
        return existing
    raw_pinned = state_row["pinned"]
    if isinstance(raw_pinned, bool) or not isinstance(raw_pinned, int) or raw_pinned not in (0, 1):
        raise ValueError("Trường 'pinned' chỉ nhận 0 hoặc 1.")

    connection.execute(
        "UPDATE state_row SET pinned = ? WHERE id = ?",
        (raw_pinned, state_row_id),
    )
    connection.commit()
    updated = get_state_row(connection, state_row_id)
    assert updated is not None
    return updated


def close_state_row(
    connection: sqlite3.Connection,
    state_row_id: int,
    to_chapter_number: int,
    valid_to_day: int | None = None,
) -> dict[str, Any]:
    """Đóng một hàng trạng thái tại chương kết thúc (và ngày kết thúc nếu có)."""
    existing = get_state_row(connection, state_row_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy hàng trạng thái có id={state_row_id}."),
            "er_not_found",
            {"thing_key": "er_thing_state"},
        )
    if existing["to_chapter_number"] is not None:
        raise _tag_error(
            ValueError("Hàng trạng thái này đã đóng, không đóng lại được nữa."),
            "er_already_closed",
            {"thing": "trạng thái này"},
        )
    if isinstance(to_chapter_number, bool) or not isinstance(to_chapter_number, int) or to_chapter_number < 1:
        raise ValueError("Số chương đóng (to_chapter_number) phải là số nguyên >= 1.")
    norm_to_day = _validate_optional_int(valid_to_day, "valid_to_day")

    if norm_to_day is not None:
        connection.execute(
            "UPDATE state_row SET to_chapter_number = ?, valid_to_day = ? WHERE id = ?",
            (to_chapter_number, norm_to_day, state_row_id),
        )
    else:
        connection.execute(
            "UPDATE state_row SET to_chapter_number = ? WHERE id = ?",
            (to_chapter_number, state_row_id),
        )
    connection.commit()
    updated = get_state_row(connection, state_row_id)
    assert updated is not None
    return updated
