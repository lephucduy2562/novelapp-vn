"""Quản lý sự thật theo dõi (story_fact) của một cuốn sách."""

import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book
from app.world import author_edit

_ALLOWED_STORY_FACT_KEYS: frozenset[str] = frozenset(
    {
        "label",
        "content",
        "is_secret",
        "author_only",
        "common_knowledge",
        "parallel_reader_reveal",
    }
)

_FLAG_KEYS: tuple[str, ...] = (
    "is_secret",
    "author_only",
    "common_knowledge",
    "parallel_reader_reveal",
)

_MAX_LABEL_LENGTH = 200
_MAX_CONTENT_LENGTH = 4000

_STORY_FACT_COLUMNS = (
    "id, book_id, label, content, is_secret, author_only, common_knowledge, "
    "reader_knows_from_chapter_number, parallel_reader_reveal, deleted"
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        data = dict(row)
    else:
        columns = [col[0] for col in cursor.description]
        data = dict(zip(columns, row))
    for key in (*_FLAG_KEYS, "deleted"):
        data[key] = int(data.get(key) or 0)
    return data


def _validate_label(value: Any) -> str:
    if not isinstance(value, str):
        raise _tag_error(
            ValueError("Tên gọi của sự thật không được để trống (tối đa 200 ký tự)."),
            "ab_label_empty",
        )
    normalized = _to_nfc(value).strip()
    if not normalized or len(normalized) > _MAX_LABEL_LENGTH:
        raise _tag_error(
            ValueError("Tên gọi của sự thật không được để trống (tối đa 200 ký tự)."),
            "ab_label_empty",
        )
    return normalized


def _validate_content(value: Any) -> str:
    if not isinstance(value, str):
        raise _tag_error(
            ValueError("Nội dung sự thật không được để trống (tối đa 4000 ký tự)."),
            "ab_content_empty",
        )
    normalized = _to_nfc(value).strip()
    if not normalized or len(normalized) > _MAX_CONTENT_LENGTH:
        raise _tag_error(
            ValueError("Nội dung sự thật không được để trống (tối đa 4000 ký tự)."),
            "ab_content_empty",
        )
    return normalized


def _validate_flag(key: str, value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int) and value in (0, 1):
        return value
    raise ValueError(f"Cờ '{key}' phải là true hoặc false.")


def _fetch_knowledge_by_fact_ids(
    connection: sqlite3.Connection,
    fact_ids: list[int],
) -> dict[int, list[dict[str, Any]]]:
    result: dict[int, list[dict[str, Any]]] = {fid: [] for fid in fact_ids}
    if not fact_ids:
        return result
    placeholders = ", ".join("?" for _ in fact_ids)
    cur = connection.execute(
        "SELECT ck.id, ck.character_id, ck.story_fact_id, ck.status, ck.belief_text, "
        "ck.how, ck.since_day, ck.source_story_event_id, ck.told_by_character_id, "
        "ck.via, ck.source, ck.created_at, ck.updated_at, c.name AS character_name "
        "FROM character_knowledge ck "
        "JOIN character c ON c.id = ck.character_id "
        f"WHERE ck.story_fact_id IN ({placeholders}) "
        "ORDER BY ck.character_id ASC",
        fact_ids,
    )
    cols = [col[0] for col in cur.description]
    for row in cur.fetchall():
        item = dict(row) if isinstance(row, sqlite3.Row) else dict(zip(cols, row))
        result[int(item["story_fact_id"])].append(item)
    return result


def _get_story_fact(
    connection: sqlite3.Connection,
    story_fact_id: int,
) -> dict[str, Any] | None:
    if isinstance(story_fact_id, bool) or not isinstance(story_fact_id, int):
        return None
    cur = connection.execute(
        f"SELECT {_STORY_FACT_COLUMNS} FROM story_fact WHERE id = ?",
        (story_fact_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    data = _row_to_dict(cur, row)
    k_map = _fetch_knowledge_by_fact_ids(connection, [int(data["id"])])
    data["knowledge"] = k_map.get(int(data["id"]), [])
    return data


def list_story_facts(
    connection: sqlite3.Connection,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách sự thật theo dõi của một cuốn sách kèm bảng ai biết gì."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if include_deleted:
        cur = connection.execute(
            f"SELECT {_STORY_FACT_COLUMNS} "
            "FROM story_fact WHERE book_id = ? "
            "ORDER BY deleted ASC, id ASC",
            (book_id,),
        )
    else:
        cur = connection.execute(
            f"SELECT {_STORY_FACT_COLUMNS} "
            "FROM story_fact WHERE book_id = ? AND deleted = 0 "
            "ORDER BY id ASC",
            (book_id,),
        )
    facts = [_row_to_dict(cur, row) for row in cur.fetchall()]
    k_map = _fetch_knowledge_by_fact_ids(
        connection, [int(item["id"]) for item in facts]
    )
    for item in facts:
        item["knowledge"] = k_map.get(int(item["id"]), [])
    return facts


def create_story_fact(
    connection: sqlite3.Connection,
    book_id: int,
    story_fact: dict[str, Any],
) -> dict[str, Any]:
    """Tạo một sự thật theo dõi mới cho cuốn sách."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if not isinstance(story_fact, dict):
        raise ValueError("Dữ liệu sự thật không hợp lệ.")

    for key in story_fact:
        if key not in _ALLOWED_STORY_FACT_KEYS:
            raise ValueError(f"Trường không hợp lệ trong sự thật: '{key}'.")

    norm_label = _validate_label(story_fact.get("label"))
    norm_content = _validate_content(story_fact.get("content"))
    is_secret = _validate_flag("is_secret", story_fact.get("is_secret", 1))
    author_only = _validate_flag("author_only", story_fact.get("author_only", 0))
    common_knowledge = _validate_flag(
        "common_knowledge", story_fact.get("common_knowledge", 0)
    )
    parallel_reader_reveal = _validate_flag(
        "parallel_reader_reveal", story_fact.get("parallel_reader_reveal", 0)
    )

    cur = connection.execute(
        "INSERT INTO story_fact ("
        "book_id, label, content, is_secret, author_only, common_knowledge, "
        "reader_knows_from_chapter_number, parallel_reader_reveal, deleted"
        ") VALUES (?, ?, ?, ?, ?, ?, NULL, ?, 0)",
        (
            book_id,
            norm_label,
            norm_content,
            is_secret,
            author_only,
            common_knowledge,
            parallel_reader_reveal,
        ),
    )
    fact_id = int(cur.lastrowid)
    connection.commit()

    created = _get_story_fact(connection, fact_id)
    assert created is not None
    return created


def update_story_fact(
    connection: sqlite3.Connection,
    story_fact_id: int,
    story_fact: dict[str, Any],
) -> dict[str, Any]:
    """Cập nhật thông tin một sự thật theo dõi chưa xóa."""
    existing = _get_story_fact(connection, story_fact_id)
    if existing is None or int(existing["deleted"]) == 1:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật có id={story_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fact"},
        )

    if not isinstance(story_fact, dict):
        raise ValueError("Dữ liệu sự thật không hợp lệ.")

    for key in story_fact:
        if key not in _ALLOWED_STORY_FACT_KEYS:
            raise ValueError(f"Trường không hợp lệ trong sự thật: '{key}'.")

    if not story_fact:
        return existing

    updates: dict[str, Any] = {}
    if "label" in story_fact:
        updates["label"] = _validate_label(story_fact["label"])
    if "content" in story_fact:
        updates["content"] = _validate_content(story_fact["content"])
    for flag_key in _FLAG_KEYS:
        if flag_key in story_fact:
            updates[flag_key] = _validate_flag(flag_key, story_fact[flag_key])

    set_clauses = [f"{col} = ?" for col in updates]
    params = [*updates.values(), story_fact_id]
    connection.execute(
        f"UPDATE story_fact SET {', '.join(set_clauses)} WHERE id = ?",
        params,
    )
    connection.commit()

    updated = _get_story_fact(connection, story_fact_id)
    assert updated is not None
    return updated


def delete_story_fact(
    connection: sqlite3.Connection,
    story_fact_id: int,
    *,
    _manual: bool = False,
) -> dict[str, Any]:
    """Đưa sự thật theo dõi vào thùng rác (deleted = 1)."""
    existing = _get_story_fact(connection, story_fact_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật có id={story_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fact"},
        )

    if existing["deleted"] == 1:
        return existing

    try:
        connection.execute(
            "UPDATE story_fact SET deleted = 1 WHERE id = ?",
            (story_fact_id,),
        )
        after = _get_story_fact(connection, story_fact_id)
        assert after is not None
        if _manual:
            author_edit._record_edit(
                connection,
                int(existing["book_id"]),
                "story_fact",
                story_fact_id,
                "delete",
                existing,
                after,
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_story_fact(connection, story_fact_id)
    assert updated is not None
    return updated


def undelete_story_fact(
    connection: sqlite3.Connection,
    story_fact_id: int,
    *,
    _manual: bool = False,
) -> dict[str, Any]:
    """Lấy lại sự thật theo dõi từ thùng rác (deleted = 0)."""
    existing = _get_story_fact(connection, story_fact_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật có id={story_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fact"},
        )

    if existing["deleted"] == 0:
        return existing

    try:
        connection.execute(
            "UPDATE story_fact SET deleted = 0 WHERE id = ?",
            (story_fact_id,),
        )
        after = _get_story_fact(connection, story_fact_id)
        assert after is not None
        if _manual:
            author_edit._record_edit(
                connection,
                int(existing["book_id"]),
                "story_fact",
                story_fact_id,
                "restore",
                existing,
                after,
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_story_fact(connection, story_fact_id)
    assert updated is not None
    return updated


def _purge_story_fact_in_tx(
    connection: sqlite3.Connection,
    story_fact_id: int,
) -> bool:
    """Xóa hẳn một sự thật theo dõi trong giao dịch hiện có (không kiểm thùng rác, không commit)."""
    existing = _get_story_fact(connection, story_fact_id)
    if existing is None:
        return False

    connection.execute(
        "DELETE FROM author_edit WHERE target_table = 'story_fact' AND target_id = ?",
        (story_fact_id,),
    )
    connection.execute(
        "DELETE FROM story_fact WHERE id = ?",
        (story_fact_id,),
    )
    return True


def purge_story_fact(
    connection: sqlite3.Connection,
    story_fact_id: int,
) -> None:
    """Xóa hẳn một sự thật theo dõi đang nằm trong thùng rác (deleted = 1)."""
    existing = _get_story_fact(connection, story_fact_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật có id={story_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fact"},
        )

    if existing["deleted"] == 0:
        raise _tag_error(
            ValueError("Chỉ xóa hẳn được sự thật đang ở thùng rác."),
            "er_purge_not_trashed",
            {"thing": "sự thật này"},
        )

    try:
        _purge_story_fact_in_tx(connection, story_fact_id)
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
