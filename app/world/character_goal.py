"""CRUD và kiểm tra hợp lệ cho bảng mục tiêu của nhân vật (character_goal)."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error

_VALID_STATUSES: frozenset[str] = frozenset(
    {"active", "achieved", "failed", "abandoned"}
)
_CLOSED_STATUSES: frozenset[str] = frozenset({"achieved", "failed", "abandoned"})
_VALID_SOURCES: frozenset[str] = frozenset({"manual", "ai", "ai_suggested"})

_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "content",
        "status",
        "opened_chapter_number",
        "closed_chapter_number",
        "plot_thread_id",
        "from_story_event_id",
        "source",
    }
)

_SELECT_COLUMNS = (
    "id, character_id, content, status, opened_chapter_number, "
    "closed_chapter_number, plot_thread_id, from_story_event_id, source, created_at"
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


def _get_character_book_id(connection: sqlite3.Connection, character_id: Any) -> int:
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
    return int(row[0])


def _validate_content(value: Any) -> str:
    if not isinstance(value, str):
        raise _tag_error(
            ValueError("Nội dung mục tiêu (content) phải là chuỗi không rỗng."),
            "goal_empty_text",
        )
    normalized = _to_nfc(value).strip()
    if not normalized:
        raise _tag_error(
            ValueError("Nội dung mục tiêu (content) không được để trống."),
            "goal_empty_text",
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


def _validate_source(value: Any) -> str:
    if value is None:
        return "manual"
    if not isinstance(value, str):
        raise ValueError("Trường 'source' phải là chuỗi.")
    normalized = _to_nfc(value).strip()
    if normalized not in _VALID_SOURCES:
        raise ValueError(f"Nguồn dữ liệu không hợp lệ: '{normalized}'.")
    return normalized


def get_character_goal(
    connection: sqlite3.Connection,
    character_goal_id: int,
) -> dict[str, Any] | None:
    """Lấy một mục tiêu nhân vật theo id; trả None nếu không có."""
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} FROM character_goal WHERE id = ?",
        (character_goal_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def list_character_goals(
    connection: sqlite3.Connection,
    character_id: int,
    status: str | None = None,
    include_closed: bool = True,
) -> list[dict[str, Any]]:
    """Liệt kê mục tiêu của nhân vật, lọc theo trạng thái nếu có."""
    _get_character_book_id(connection, character_id)
    clauses = ["character_id = ?"]
    params: list[Any] = [character_id]
    if status is not None:
        if not isinstance(status, str):
            raise ValueError("Trạng thái mục tiêu phải là chuỗi.")
        norm_status = _to_nfc(status).strip()
        if norm_status not in _VALID_STATUSES:
            raise ValueError(f"Trạng thái mục tiêu không hợp lệ: '{norm_status}'.")
        clauses.append("status = ?")
        params.append(norm_status)
    elif not include_closed:
        clauses.append("status = 'active'")
    where_sql = " AND ".join(clauses)
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} FROM character_goal WHERE {where_sql} ORDER BY id ASC",
        tuple(params),
    )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_character_goal(
    connection: sqlite3.Connection,
    character_id: int,
    character_goal: dict[str, Any],
) -> dict[str, Any]:
    """Tạo một mục tiêu mới (luôn ở trạng thái 'active') cho nhân vật."""
    book_id = _get_character_book_id(connection, character_id)
    if not isinstance(character_goal, dict):
        raise ValueError("Dữ liệu mục tiêu nhân vật phải là đối tượng.")
    for key in character_goal:
        if key not in _ALLOWED_KEYS:
            raise ValueError(f"Trường không hợp lệ trong character_goal: '{key}'.")

    content = _validate_content(character_goal.get("content"))
    raw_status = character_goal.get("status", "active")
    if not isinstance(raw_status, str) or _to_nfc(raw_status).strip() != "active":
        raise ValueError("Mục tiêu mới tạo luôn phải có trạng thái 'active'.")

    opened_chapter_number = _validate_optional_int(
        character_goal.get("opened_chapter_number"),
        "opened_chapter_number",
        min_value=1,
    )
    closed_chapter_number = _validate_optional_int(
        character_goal.get("closed_chapter_number"),
        "closed_chapter_number",
        min_value=1,
    )
    plot_thread_id = _validate_optional_int(
        character_goal.get("plot_thread_id"),
        "plot_thread_id",
        min_value=1,
    )
    if plot_thread_id is not None:
        pt_row = connection.execute(
            "SELECT book_id FROM plot_thread WHERE id = ?",
            (plot_thread_id,),
        ).fetchone()
        if pt_row is None:
            raise _tag_error(
                LookupError(f"Không tìm thấy tuyến truyện có id={plot_thread_id}."),
                "er_not_found",
                {"thing_key": "er_thing_thread"},
            )
        if int(pt_row[0]) != book_id:
            raise _tag_error(
                ValueError(f"Tuyến truyện id={plot_thread_id} không thuộc sách id={book_id}."),
                "er_stale_page",
            )

    from_story_event_id = _validate_optional_int(
        character_goal.get("from_story_event_id"),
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

    source = _validate_source(character_goal.get("source", "manual"))
    created_at = _utc_now_iso()

    cur = connection.execute(
        "INSERT INTO character_goal ("
        "character_id, content, status, opened_chapter_number, closed_chapter_number, "
        "plot_thread_id, from_story_event_id, source, created_at"
        ") VALUES (?, ?, 'active', ?, ?, ?, ?, ?, ?)",
        (
            character_id,
            content,
            opened_chapter_number,
            closed_chapter_number,
            plot_thread_id,
            from_story_event_id,
            source,
            created_at,
        ),
    )
    connection.commit()
    created = get_character_goal(connection, int(cur.lastrowid))
    assert created is not None
    return created


def close_character_goal(
    connection: sqlite3.Connection,
    character_goal_id: int,
    status: str,
    closed_chapter_number: int | None = None,
) -> dict[str, Any]:
    """Đóng một mục tiêu nhân vật với trạng thái achieved / failed / abandoned."""
    existing = get_character_goal(connection, character_goal_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy mục tiêu nhân vật có id={character_goal_id}."),
            "er_not_found",
            {"thing_key": "er_thing_goal"},
        )
    if existing["status"] != "active":
        raise _tag_error(
            ValueError("Mục tiêu nhân vật này đã đóng, không đóng lại được nữa."),
            "er_already_closed",
            {"thing": "mục tiêu này"},
        )
    if not isinstance(status, str):
        raise ValueError("Trạng thái đóng mục tiêu phải là chuỗi.")
    norm_status = _to_nfc(status).strip()
    if norm_status not in _CLOSED_STATUSES:
        raise ValueError(
            "Trạng thái đóng mục tiêu chỉ nhận 'achieved', 'failed' hoặc 'abandoned'."
        )
    norm_closed_chapter = _validate_optional_int(
        closed_chapter_number,
        "closed_chapter_number",
        min_value=1,
    )

    connection.execute(
        "UPDATE character_goal SET status = ?, closed_chapter_number = ? WHERE id = ?",
        (norm_status, norm_closed_chapter, character_goal_id),
    )
    connection.commit()
    updated = get_character_goal(connection, character_goal_id)
    assert updated is not None
    return updated
