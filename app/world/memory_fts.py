"""Chỉ mục tìm kiếm toàn văn FTS5 cho ký ức (story_event và state_row)."""

from __future__ import annotations

import sqlite3
from typing import Any
import unicodedata

from app.storage.library import get_book


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _ensure_book_exists(connection: sqlite3.Connection, book_id: Any) -> int:
    if isinstance(book_id, bool) or not isinstance(book_id, int):
        raise ValueError(f"Mã sách không hợp lệ: '{book_id}'.")
    if get_book(connection, book_id) is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )
    return book_id


def _build_fts_match_query(query: str) -> str:
    cleaned = _to_nfc(query).replace('"', " ")
    terms: list[str] = []
    for raw_part in cleaned.split():
        if not any(ch.isalnum() for ch in raw_part):
            continue
        terms.append(f'"{raw_part}"')
    return " AND ".join(terms)


def rebuild_memory_fts(
    connection: sqlite3.Connection,
    book_id: int | None = None,
) -> None:
    """Xóa và dựng lại chỉ mục memory_fts từ story_event (deleted = 0) và state_row."""
    if book_id is None:
        connection.execute("DELETE FROM memory_fts")
        connection.execute(
            "INSERT INTO memory_fts (content, target_table, target_id) "
            "SELECT content, 'story_event', id FROM story_event WHERE deleted = 0"
        )
        connection.execute(
            "INSERT INTO memory_fts (content, target_table, target_id) "
            "SELECT value, 'state_row', id FROM state_row"
        )
        connection.commit()
        return

    valid_book_id = _ensure_book_exists(connection, book_id)
    connection.execute(
        "DELETE FROM memory_fts "
        "WHERE target_table = 'story_event' "
        "AND CAST(target_id AS INTEGER) IN (SELECT id FROM story_event WHERE book_id = ?)",
        (valid_book_id,),
    )
    connection.execute(
        "DELETE FROM memory_fts "
        "WHERE target_table = 'state_row' "
        "AND CAST(target_id AS INTEGER) IN (SELECT id FROM state_row WHERE book_id = ?)",
        (valid_book_id,),
    )
    connection.execute(
        "INSERT INTO memory_fts (content, target_table, target_id) "
        "SELECT content, 'story_event', id FROM story_event "
        "WHERE book_id = ? AND deleted = 0",
        (valid_book_id,),
    )
    connection.execute(
        "INSERT INTO memory_fts (content, target_table, target_id) "
        "SELECT value, 'state_row', id FROM state_row WHERE book_id = ?",
        (valid_book_id,),
    )
    connection.commit()


def search_memory(
    connection: sqlite3.Connection,
    book_id: int,
    query: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Tìm kiếm sự kiện và trạng thái của sách trong memory_fts theo độ khớp."""
    valid_book_id = _ensure_book_exists(connection, book_id)
    if not isinstance(query, str):
        raise ValueError("Câu tìm kiếm (query) phải là chuỗi.")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("Giới hạn kết quả (limit) phải là số nguyên >= 1.")

    fts_query = _build_fts_match_query(query)
    if not fts_query:
        return []

    rows = connection.execute(
        "SELECT memory_fts.target_table, memory_fts.target_id, memory_fts.content "
        "FROM memory_fts "
        "LEFT JOIN story_event "
        "ON memory_fts.target_table = 'story_event' "
        "AND story_event.id = CAST(memory_fts.target_id AS INTEGER) "
        "LEFT JOIN state_row "
        "ON memory_fts.target_table = 'state_row' "
        "AND state_row.id = CAST(memory_fts.target_id AS INTEGER) "
        "WHERE memory_fts MATCH ? "
        "AND ("
        "(memory_fts.target_table = 'story_event' AND story_event.book_id = ? AND story_event.deleted = 0) "
        "OR (memory_fts.target_table = 'state_row' AND state_row.book_id = ?)"
        ") "
        "ORDER BY bm25(memory_fts) ASC, memory_fts.rowid ASC "
        "LIMIT ?",
        (fts_query, valid_book_id, valid_book_id, limit),
    ).fetchall()

    return [
        {
            "target_table": str(row[0]),
            "target_id": int(row[1]),
            "content": str(row[2]),
        }
        for row in rows
    ]
