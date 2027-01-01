"""CRUD và kiểm tra hợp lệ cho bảng quan hệ một chiều giữa hai nhân vật (relation)."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage.library import get_book

_VALID_SOURCES: frozenset[str] = frozenset({"manual", "ai", "ai_suggested"})

_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "from_character_id",
        "to_character_id",
        "bond_role",
        "note",
        "valid_from_day",
        "valid_to_day",
        "from_chapter_number",
        "to_chapter_number",
        "from_story_event_id",
        "source",
    }
)

_SELECT_COLUMNS = (
    "id, book_id, from_character_id, to_character_id, bond_role, note, "
    "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
    "from_story_event_id, source, created_at"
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
    label_vi: str,
) -> int:
    if isinstance(character_id, bool) or not isinstance(character_id, int):
        raise ValueError(f"{label_vi} không hợp lệ: '{character_id}'.")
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
            ValueError(f"{label_vi} id={character_id} không thuộc sách id={book_id}."),
            "er_stale_page",
        )
    return character_id


def _validate_optional_text(value: Any, field_name: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"Trường '{field_name}' phải là chuỗi.")
    return _to_nfc(value).strip()


def _validate_optional_int(value: Any, field_name: str, *, min_value: int | None = None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Trường '{field_name}' phải là số nguyên.")
    if min_value is not None and value < min_value:
        raise ValueError(f"Trường '{field_name}' phải lớn hơn hoặc bằng {min_value}.")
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


def get_relation(
    connection: sqlite3.Connection,
    relation_id: int,
) -> dict[str, Any] | None:
    """Lấy một quan hệ theo id; trả None nếu không có."""
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} FROM relation WHERE id = ?",
        (relation_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def list_relations(
    connection: sqlite3.Connection,
    book_id: int,
    from_character_id: int | None = None,
    to_character_id: int | None = None,
    open_only: bool = True,
) -> list[dict[str, Any]]:
    """Liệt kê quan hệ giữa các nhân vật trong sách."""
    _ensure_book_exists(connection, book_id)
    clauses = ["book_id = ?"]
    params: list[Any] = [book_id]
    if from_character_id is not None:
        if isinstance(from_character_id, bool) or not isinstance(from_character_id, int):
            raise ValueError(f"Mã nhân vật nguồn không hợp lệ: '{from_character_id}'.")
        clauses.append("from_character_id = ?")
        params.append(from_character_id)
    if to_character_id is not None:
        if isinstance(to_character_id, bool) or not isinstance(to_character_id, int):
            raise ValueError(f"Mã nhân vật đích không hợp lệ: '{to_character_id}'.")
        clauses.append("to_character_id = ?")
        params.append(to_character_id)
    if open_only:
        clauses.append("to_chapter_number IS NULL AND valid_to_day IS NULL")
    where_sql = " AND ".join(clauses)
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} FROM relation WHERE {where_sql} ORDER BY id ASC",
        tuple(params),
    )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_relation(
    connection: sqlite3.Connection,
    book_id: int,
    relation: dict[str, Any],
) -> dict[str, Any]:
    """Tạo một quan hệ một chiều mới giữa hai nhân vật cùng sách."""
    _ensure_book_exists(connection, book_id)
    if not isinstance(relation, dict):
        raise ValueError("Dữ liệu quan hệ phải là đối tượng.")
    for key in relation:
        if key not in _ALLOWED_KEYS:
            raise ValueError(f"Trường không hợp lệ trong relation: '{key}'.")

    from_character_id = _validate_character_in_book(
        connection,
        book_id,
        relation.get("from_character_id"),
        "Nhân vật nguồn",
    )
    to_character_id = _validate_character_in_book(
        connection,
        book_id,
        relation.get("to_character_id"),
        "Nhân vật đích",
    )
    if from_character_id == to_character_id:
        raise _tag_error(
            ValueError("Hai nhân vật trong quan hệ phải khác nhau."),
            "er_same_person",
        )

    bond_role = _validate_optional_text(relation.get("bond_role", ""), "bond_role")
    note = _validate_optional_text(relation.get("note", ""), "note")
    valid_from_day = _validate_optional_int(relation.get("valid_from_day"), "valid_from_day")
    valid_to_day = _validate_optional_int(relation.get("valid_to_day"), "valid_to_day")
    from_chapter_number = _validate_optional_int(
        relation.get("from_chapter_number"),
        "from_chapter_number",
        min_value=1,
    )
    to_chapter_number = _validate_optional_int(
        relation.get("to_chapter_number"),
        "to_chapter_number",
        min_value=1,
    )
    from_story_event_id = _validate_optional_int(
        relation.get("from_story_event_id"),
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

    source = _validate_source(relation.get("source", "manual"))
    created_at = _utc_now_iso()

    cur = connection.execute(
        "INSERT INTO relation ("
        "book_id, from_character_id, to_character_id, bond_role, note, "
        "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
        "from_story_event_id, source, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            book_id,
            from_character_id,
            to_character_id,
            bond_role,
            note,
            valid_from_day,
            valid_to_day,
            from_chapter_number,
            to_chapter_number,
            from_story_event_id,
            source,
            created_at,
        ),
    )
    connection.commit()
    created = get_relation(connection, int(cur.lastrowid))
    assert created is not None
    return created


def close_relation(
    connection: sqlite3.Connection,
    relation_id: int,
    to_chapter_number: int,
    valid_to_day: int | None = None,
) -> dict[str, Any]:
    """Đóng một quan hệ tại chương kết thúc (và ngày kết thúc nếu có)."""
    existing = get_relation(connection, relation_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy quan hệ có id={relation_id}."),
            "er_not_found",
            {"thing_key": "er_thing_relation"},
        )
    if existing["to_chapter_number"] is not None or existing["valid_to_day"] is not None:
        raise _tag_error(
            ValueError("Quan hệ này đã đóng, không đóng lại được nữa."),
            "er_already_closed",
            {"thing": "quan hệ này"},
        )
    if isinstance(to_chapter_number, bool) or not isinstance(to_chapter_number, int) or to_chapter_number < 1:
        raise ValueError("Số chương đóng (to_chapter_number) phải là số nguyên >= 1.")
    norm_to_day = _validate_optional_int(valid_to_day, "valid_to_day")

    if norm_to_day is not None:
        connection.execute(
            "UPDATE relation SET to_chapter_number = ?, valid_to_day = ? WHERE id = ?",
            (to_chapter_number, norm_to_day, relation_id),
        )
    else:
        connection.execute(
            "UPDATE relation SET to_chapter_number = ? WHERE id = ?",
            (to_chapter_number, relation_id),
        )
    connection.commit()
    updated = get_relation(connection, relation_id)
    assert updated is not None
    return updated
