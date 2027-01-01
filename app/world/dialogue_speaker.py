"""Quản lý người nói từng câu thoại theo phiên bản chương (dialogue_speaker)."""

import sqlite3
from typing import Any

from app.style_check import split_text_parts


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "chapter_version_id": int(row["chapter_version_id"]),
        "dialogue_index": int(row["dialogue_index"]),
        "character_id": int(row["character_id"]) if row["character_id"] is not None else None,
        "source": str(row["source"]),
    }


def _ensure_chapter_version_exists(
    connection: sqlite3.Connection,
    chapter_version_id: Any,
) -> sqlite3.Row:
    if isinstance(chapter_version_id, bool) or not isinstance(chapter_version_id, int):
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy phiên bản chương có id={chapter_version_id}."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )
    row = connection.execute(
        "SELECT cv.id, cv.content, c.book_id "
        "FROM chapter_version cv "
        "JOIN chapter c ON c.id = cv.chapter_id "
        "WHERE cv.id = ?",
        (chapter_version_id,),
    ).fetchone()
    if row is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy phiên bản chương có id={chapter_version_id}."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )
    return row


def list_dialogue_speakers(
    connection: sqlite3.Connection,
    chapter_version_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê các hàng người nói câu thoại của một phiên bản chương theo dialogue_index tăng dần."""
    _ensure_chapter_version_exists(connection, chapter_version_id)
    rows = connection.execute(
        "SELECT chapter_version_id, dialogue_index, character_id, source "
        "FROM dialogue_speaker "
        "WHERE chapter_version_id = ? "
        "ORDER BY dialogue_index ASC",
        (chapter_version_id,),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def set_dialogue_speaker(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    dialogue_index: int,
    character_id: int | None,
) -> dict[str, Any]:
    """Đặt hoặc sửa người nói thủ công (source = 'manual') cho một câu thoại trong phiên bản chương."""
    ver_row = _ensure_chapter_version_exists(connection, chapter_version_id)

    dialogue_count = sum(
        1
        for part in split_text_parts(str(ver_row["content"] or ""))
        if part.get("text_part") == "dialogue"
    )
    if (
        isinstance(dialogue_index, bool)
        or not isinstance(dialogue_index, int)
        or dialogue_index < 1
        or dialogue_index > dialogue_count
    ):
        from app.api import _tag_error

        raise _tag_error(
            ValueError(f"Không có câu thoại số {dialogue_index} trong phiên bản này."),
            "er_stale_page",
        )

    resolved_char_id: int | None = None
    if character_id is not None:
        if isinstance(character_id, bool) or not isinstance(character_id, int):
            from app.api import _tag_error

            raise _tag_error(ValueError("Nhân vật không thuộc sách này."), "er_stale_page")
        book_id = int(ver_row["book_id"])
        char_row = connection.execute(
            "SELECT id FROM character WHERE id = ? AND book_id = ? AND deleted = 0",
            (character_id, book_id),
        ).fetchone()
        if char_row is None:
            from app.api import _tag_error

            raise _tag_error(ValueError("Nhân vật không thuộc sách này."), "er_stale_page")
        resolved_char_id = int(char_row["id"])

    try:
        connection.execute(
            "INSERT INTO dialogue_speaker (chapter_version_id, dialogue_index, character_id, source) "
            "VALUES (?, ?, ?, 'manual') "
            "ON CONFLICT (chapter_version_id, dialogue_index) "
            "DO UPDATE SET character_id = excluded.character_id, source = 'manual'",
            (chapter_version_id, dialogue_index, resolved_char_id),
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    saved = connection.execute(
        "SELECT chapter_version_id, dialogue_index, character_id, source "
        "FROM dialogue_speaker "
        "WHERE chapter_version_id = ? AND dialogue_index = ?",
        (chapter_version_id, dialogue_index),
    ).fetchone()
    assert saved is not None
    return _row_to_dict(saved)
