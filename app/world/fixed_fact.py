"""Quản lý danh sách sự thật cố định (fixed_fact) của một cuốn sách.

Lưu ý cho gói ngữ cảnh: các mục đã xóa mềm (deleted = 1) đang nằm trong
thùng rác không được đưa vào gói ngữ cảnh và không gửi cho AI.
"""

import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book
from app.world import author_edit

_MAX_FIXED_FACT_LENGTH = 500


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _validate_content(content: Any) -> str:
    if not isinstance(content, str):
        raise _tag_error(ValueError("Sự thật cố định không được để trống."), "cn_content_empty")
    normalized = _to_nfc(content).strip()
    if not normalized:
        raise _tag_error(ValueError("Sự thật cố định không được để trống."), "cn_content_empty")
    if len(normalized) > _MAX_FIXED_FACT_LENGTH:
        raise _tag_error(ValueError("Sự thật cố định tối đa 500 ký tự."), "cn_too_long")
    return normalized


def _normalize_author_only(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int) and value in (0, 1):
        return value
    raise ValueError("Cờ bí mật của tác giả không hợp lệ.")


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _get_fixed_fact(
    connection: sqlite3.Connection,
    fixed_fact_id: int,
) -> dict[str, Any] | None:
    cur = connection.execute(
        "SELECT id, book_id, content, position, deleted, author_only "
        "FROM fixed_fact WHERE id = ?",
        (fixed_fact_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def _max_active_position(connection: sqlite3.Connection, book_id: int) -> int:
    row = connection.execute(
        "SELECT MAX(position) FROM fixed_fact WHERE book_id = ? AND deleted = 0",
        (book_id,),
    ).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def list_fixed_facts(
    connection: sqlite3.Connection,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê sự thật cố định của sách.

    Mặc định chỉ trả các mục chưa xóa (deleted = 0) theo position tăng dần;
    mục đã xóa không vào gói ngữ cảnh và không gửi cho AI.
    Khi include_deleted=True, trả mục chưa xóa trước theo position, rồi mục đã xóa theo id.
    """
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if include_deleted:
        cur = connection.execute(
            "SELECT id, book_id, content, position, deleted, author_only "
            "FROM fixed_fact WHERE book_id = ? "
            "ORDER BY deleted ASC, CASE WHEN deleted = 0 THEN position ELSE id END ASC, id ASC",
            (book_id,),
        )
    else:
        cur = connection.execute(
            "SELECT id, book_id, content, position, deleted, author_only "
            "FROM fixed_fact WHERE book_id = ? AND deleted = 0 "
            "ORDER BY position ASC, id ASC",
            (book_id,),
        )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_fixed_fact(
    connection: sqlite3.Connection,
    book_id: int,
    content: str,
    author_only: Any = 0,
    *,
    _manual: bool = False,
    _commit: bool = True,
) -> dict[str, Any]:
    """Tạo một sự thật cố định mới ở cuối danh sách chưa xóa của sách."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    norm_content = _validate_content(content)
    norm_author_only = _normalize_author_only(author_only)
    next_position = _max_active_position(connection, book_id) + 1

    try:
        cur = connection.execute(
            "INSERT INTO fixed_fact (book_id, content, position, deleted, author_only) "
            "VALUES (?, ?, ?, 0, ?)",
            (book_id, norm_content, next_position, norm_author_only),
        )
        fact_id = int(cur.lastrowid)
        created = _get_fixed_fact(connection, fact_id)
        assert created is not None
        if _manual:
            author_edit._record_edit(
                connection,
                book_id,
                "fixed_fact",
                fact_id,
                "create",
                None,
                created,
            )
        if _commit:
            connection.commit()
    except Exception:
        if _commit and connection.in_transaction:
            connection.rollback()
        raise
    return created


def update_fixed_fact(
    connection: sqlite3.Connection,
    fixed_fact_id: int,
    content: str | None = None,
    position: int | None = None,
    author_only: Any = None,
    *,
    _action: str | None = None,
    _restored_from_id: int | None = None,
    _commit: bool = True,
) -> dict[str, Any]:
    """Cập nhật nội dung, cờ bí mật và/hoặc đổi vị trí của một sự thật cố định."""
    existing = _get_fixed_fact(connection, fixed_fact_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật cố định có id={fixed_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fixed"},
        )

    new_content = (
        _validate_content(content) if content is not None else existing["content"]
    )
    new_author_only = (
        _normalize_author_only(author_only)
        if author_only is not None
        else existing["author_only"]
    )

    if position is not None:
        if existing["deleted"] == 1:
            raise _tag_error(
                ValueError("Lấy lại sự thật cố định trước khi đổi thứ tự."),
                "er_trashed",
                {"thing": "điều luôn đúng này"},
            )
        if isinstance(position, bool) or not isinstance(position, int):
            raise _tag_error(ValueError("Vị trí sự thật cố định không hợp lệ."), "er_stale_page")

        active_count = _max_active_position(connection, existing["book_id"])
        if position < 1 or position > active_count:
            raise _tag_error(
                ValueError(
                    f"Vị trí sự thật cố định phải nằm trong khoảng 1..{active_count}."
                ),
                "er_stale_page",
            )

        old_pos = int(existing["position"])
        new_pos = int(position)
        book_id = int(existing["book_id"])

        try:
            if new_pos < old_pos:
                connection.execute(
                    "UPDATE fixed_fact SET position = position + 1 "
                    "WHERE book_id = ? AND deleted = 0 AND position >= ? AND position < ?",
                    (book_id, new_pos, old_pos),
                )
            elif new_pos > old_pos:
                connection.execute(
                    "UPDATE fixed_fact SET position = position - 1 "
                    "WHERE book_id = ? AND deleted = 0 AND position > ? AND position <= ?",
                    (book_id, old_pos, new_pos),
                )
            connection.execute(
                "UPDATE fixed_fact SET content = ?, position = ?, author_only = ? WHERE id = ?",
                (new_content, new_pos, new_author_only, fixed_fact_id),
            )
            if _action:
                if new_content != existing["content"]:
                    author_edit._record_edit(
                        connection,
                        book_id,
                        "fixed_fact",
                        fixed_fact_id,
                        _action,
                        existing["content"],
                        new_content,
                        field="content",
                        restored_from_id=_restored_from_id,
                    )
                if new_author_only != existing["author_only"]:
                    author_edit._record_edit(
                        connection,
                        book_id,
                        "fixed_fact",
                        fixed_fact_id,
                        _action,
                        existing["author_only"],
                        new_author_only,
                        field="author_only",
                        restored_from_id=_restored_from_id,
                    )
            if _commit:
                connection.commit()
        except Exception:
            if _commit and connection.in_transaction:
                connection.rollback()
            raise
    else:
        book_id = int(existing["book_id"])
        try:
            connection.execute(
                "UPDATE fixed_fact SET content = ?, author_only = ? WHERE id = ?",
                (new_content, new_author_only, fixed_fact_id),
            )
            if _action:
                if new_content != existing["content"]:
                    author_edit._record_edit(
                        connection,
                        book_id,
                        "fixed_fact",
                        fixed_fact_id,
                        _action,
                        existing["content"],
                        new_content,
                        field="content",
                        restored_from_id=_restored_from_id,
                    )
                if new_author_only != existing["author_only"]:
                    author_edit._record_edit(
                        connection,
                        book_id,
                        "fixed_fact",
                        fixed_fact_id,
                        _action,
                        existing["author_only"],
                        new_author_only,
                        field="author_only",
                        restored_from_id=_restored_from_id,
                    )
            if _commit:
                connection.commit()
        except Exception:
            if _commit and connection.in_transaction:
                connection.rollback()
            raise

    updated = _get_fixed_fact(connection, fixed_fact_id)
    assert updated is not None
    return updated


def delete_fixed_fact(
    connection: sqlite3.Connection,
    fixed_fact_id: int,
    *,
    _manual: bool = False,
) -> dict[str, Any]:
    """Đưa sự thật cố định vào thùng rác (deleted = 1) và dồn vị trí các mục còn lại."""
    existing = _get_fixed_fact(connection, fixed_fact_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật cố định có id={fixed_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fixed"},
        )

    if existing["deleted"] == 1:
        return existing

    old_pos = int(existing["position"])
    book_id = int(existing["book_id"])

    try:
        connection.execute(
            "UPDATE fixed_fact SET deleted = 1 WHERE id = ?",
            (fixed_fact_id,),
        )
        connection.execute(
            "UPDATE fixed_fact SET position = position - 1 "
            "WHERE book_id = ? AND deleted = 0 AND position > ?",
            (book_id, old_pos),
        )
        after = _get_fixed_fact(connection, fixed_fact_id)
        assert after is not None
        if _manual:
            author_edit._record_edit(
                connection,
                book_id,
                "fixed_fact",
                fixed_fact_id,
                "delete",
                existing,
                after,
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_fixed_fact(connection, fixed_fact_id)
    assert updated is not None
    return updated


def undelete_fixed_fact(
    connection: sqlite3.Connection,
    fixed_fact_id: int,
    *,
    _manual: bool = False,
) -> dict[str, Any]:
    """Lấy lại sự thật cố định từ thùng rác và xếp về cuối danh sách chưa xóa."""
    existing = _get_fixed_fact(connection, fixed_fact_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật cố định có id={fixed_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fixed"},
        )

    if existing["deleted"] == 0:
        return existing

    book_id = int(existing["book_id"])
    new_pos = _max_active_position(connection, book_id) + 1

    try:
        connection.execute(
            "UPDATE fixed_fact SET deleted = 0, position = ? WHERE id = ?",
            (new_pos, fixed_fact_id),
        )
        after = _get_fixed_fact(connection, fixed_fact_id)
        assert after is not None
        if _manual:
            author_edit._record_edit(
                connection,
                book_id,
                "fixed_fact",
                fixed_fact_id,
                "restore",
                existing,
                after,
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_fixed_fact(connection, fixed_fact_id)
    assert updated is not None
    return updated


def purge_fixed_fact(
    connection: sqlite3.Connection,
    fixed_fact_id: int,
) -> None:
    """Xóa hẳn một sự thật cố định đang nằm trong thùng rác (deleted = 1)."""
    existing = _get_fixed_fact(connection, fixed_fact_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật cố định có id={fixed_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fixed"},
        )

    if existing["deleted"] == 0:
        raise _tag_error(
            ValueError("Chỉ xóa hẳn được sự thật cố định đang ở thùng rác."),
            "er_purge_not_trashed",
            {"thing": "điều luôn đúng này"},
        )

    try:
        connection.execute(
            "DELETE FROM author_edit WHERE target_table = 'fixed_fact' AND target_id = ?",
            (fixed_fact_id,),
        )
        connection.execute(
            "DELETE FROM fixed_fact WHERE id = ?",
            (fixed_fact_id,),
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
