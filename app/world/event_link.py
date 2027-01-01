"""CRUD và kiểm tra hợp lệ cho bảng gắn kết sự kiện với mục tiêu/tuyến truyện (event_link)."""

from __future__ import annotations

import sqlite3
from typing import Any
import unicodedata

_VALID_TARGET_TABLES: frozenset[str] = frozenset(
    {"character_goal", "plot_thread", "foreshadow", "story_fact"}
)

_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"story_event_id", "target_table", "target_id", "chapter_version_id", "action"}
)

_SELECT_COLUMNS = "id, story_event_id, target_table, target_id, chapter_version_id, action"


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _validate_required_id(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"Trường '{field_name}' phải là số nguyên >= 1.")
    return value


def _validate_optional_id(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"Trường '{field_name}' phải là số nguyên >= 1.")
    return value


def _validate_target_table(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Tên bảng đích (target_table) phải là chuỗi.")
    normalized = _to_nfc(value).strip()
    if normalized not in _VALID_TARGET_TABLES:
        raise ValueError(f"Bảng đích không hợp lệ trong event_link: '{normalized}'.")
    return normalized


def _validate_action(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Hành động (action) phải là chuỗi hoặc để trống.")
    normalized = _to_nfc(value).strip()
    return normalized or None


def _ensure_story_event_exists(connection: sqlite3.Connection, story_event_id: Any) -> int:
    ev_id = _validate_required_id(story_event_id, "story_event_id")
    row = connection.execute(
        "SELECT id FROM story_event WHERE id = ?",
        (ev_id,),
    ).fetchone()
    if row is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sự kiện có id={ev_id}."),
            "er_not_found",
            {"thing_key": "er_thing_event"},
        )
    return ev_id


def get_event_link(
    connection: sqlite3.Connection,
    event_link_id: int,
) -> dict[str, Any] | None:
    """Lấy một liên kết sự kiện theo id; trả None nếu không có."""
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} FROM event_link WHERE id = ?",
        (event_link_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def list_event_links(
    connection: sqlite3.Connection,
    story_event_id: int | None = None,
    target_table: str | None = None,
    target_id: int | None = None,
) -> list[dict[str, Any]]:
    """Liệt kê liên kết sự kiện, lọc theo story_event_id / target_table / target_id nếu có."""
    clauses: list[str] = []
    params: list[Any] = []
    if story_event_id is not None:
        ev_id = _ensure_story_event_exists(connection, story_event_id)
        clauses.append("story_event_id = ?")
        params.append(ev_id)
    if target_table is not None:
        clauses.append("target_table = ?")
        params.append(_validate_target_table(target_table))
    if target_id is not None:
        clauses.append("target_id = ?")
        params.append(_validate_required_id(target_id, "target_id"))

    where_sql = f"WHERE {' AND '.join(clauses)} " if clauses else ""
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} FROM event_link {where_sql}ORDER BY id ASC",
        tuple(params),
    )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_event_link(
    connection: sqlite3.Connection,
    story_event_id: int | dict[str, Any],
    event_link: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tạo một liên kết mới gắn story_event với mục tiêu / tuyến truyện / phục bút."""
    if isinstance(story_event_id, dict) and event_link is None:
        payload = story_event_id
        raw_ev_id = payload.get("story_event_id")
    else:
        payload = event_link if event_link is not None else {}
        if not isinstance(payload, dict):
            raise ValueError("Dữ liệu liên kết sự kiện phải là đối tượng.")
        raw_ev_id = payload.get("story_event_id", story_event_id)

    for key in payload:
        if key not in _ALLOWED_KEYS:
            raise ValueError(f"Trường không hợp lệ trong event_link: '{key}'.")

    valid_ev_id = _ensure_story_event_exists(connection, raw_ev_id)
    target_table = _validate_target_table(payload.get("target_table"))
    target_id = _validate_required_id(payload.get("target_id"), "target_id")
    chapter_version_id = _validate_optional_id(
        payload.get("chapter_version_id"),
        "chapter_version_id",
    )
    action = _validate_action(payload.get("action"))
    if chapter_version_id is not None:
        cv_row = connection.execute(
            "SELECT id FROM chapter_version WHERE id = ?",
            (chapter_version_id,),
        ).fetchone()
        if cv_row is None:
            from app.api import _tag_error

            raise _tag_error(
                LookupError(f"Không tìm thấy phiên bản chương có id={chapter_version_id}."),
                "er_not_found",
                {"thing_key": "er_thing_version"},
            )

    cur = connection.execute(
        "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
        "VALUES (?, ?, ?, ?, ?)",
        (valid_ev_id, target_table, target_id, chapter_version_id, action),
    )
    connection.commit()
    created = get_event_link(connection, int(cur.lastrowid))
    assert created is not None
    return created
