"""Quản lý dấu vết hành xử của nhân vật theo phiên bản chương (character_scene_trace)."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any
import unicodedata

from app.storage.library import get_book
from app.world.character_card import load_character_card_schema

_SELECT_COLUMNS = (
    "id, book_id, character_id, chapter_id, chapter_version_id, content, created_at"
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


def list_character_scene_traces(
    connection: sqlite3.Connection,
    book_id: int,
    character_id: int | None = None,
    chapter_id: int | None = None,
    valid_only: bool = True,
) -> list[dict[str, Any]]:
    """Liệt kê dấu vết hành xử của nhân vật trong sách."""
    if get_book(connection, book_id) is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    clauses = ["t.book_id = ?"]
    params: list[Any] = [book_id]
    if valid_only:
        clauses.append("c.deleted = 0")
        clauses.append("c.summarized_chapter_version_id = t.chapter_version_id")
    if character_id is not None:
        if isinstance(character_id, bool) or not isinstance(character_id, int):
            raise ValueError(f"Mã nhân vật không hợp lệ: '{character_id}'.")
        clauses.append("t.character_id = ?")
        params.append(character_id)
    if chapter_id is not None:
        if isinstance(chapter_id, bool) or not isinstance(chapter_id, int):
            raise ValueError(f"Mã chương không hợp lệ: '{chapter_id}'.")
        clauses.append("t.chapter_id = ?")
        params.append(chapter_id)

    where_sql = " AND ".join(clauses)
    cur = connection.execute(
        "SELECT t.id, t.book_id, t.character_id, t.chapter_id, "
        "t.chapter_version_id, t.content, t.created_at, "
        "c.number AS chapter_number "
        "FROM character_scene_trace t "
        "JOIN chapter c ON c.id = t.chapter_id "
        f"WHERE {where_sql} "
        "ORDER BY c.number ASC, t.id ASC",
        tuple(params),
    )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def list_recent_character_scene_traces(
    connection: sqlite3.Connection,
    book_id: int,
    character_ids: list[int] | set[int],
    before_chapter_number: int,
    limit_per_character: int | None = None,
) -> dict[int, list[dict[str, Any]]]:
    """Lấy tối đa scene_trace_limit dấu vết hiệu lực gần nhất (tính cả cách đây N chương) cho mỗi nhân vật."""
    resolved_ids = sorted(
        {
            int(cid)
            for cid in character_ids
            if not isinstance(cid, bool) and isinstance(cid, int) and cid >= 1
        }
    )
    if not resolved_ids:
        return {}

    if limit_per_character is None:
        limit = int(load_character_card_schema()["scene_trace_limit"])
    else:
        limit = int(limit_per_character)
    if limit < 1:
        return {}

    placeholders = ", ".join("?" for _ in resolved_ids)
    cur = connection.execute(
        "SELECT t.id, t.book_id, t.character_id, t.chapter_id, "
        "t.chapter_version_id, t.content, t.created_at, "
        "c.number AS chapter_number "
        "FROM character_scene_trace t "
        "JOIN chapter c ON c.id = t.chapter_id "
        f"WHERE t.book_id = ? AND t.character_id IN ({placeholders}) "
        "AND c.deleted = 0 AND c.summarized_chapter_version_id = t.chapter_version_id "
        "AND c.number < ? "
        "ORDER BY c.number DESC, t.id DESC",
        (book_id, *resolved_ids, int(before_chapter_number)),
    )
    by_char: dict[int, list[dict[str, Any]]] = {}
    for row in cur.fetchall():
        item = _row_to_dict(cur, row)
        cid = int(item["character_id"])
        bucket = by_char.setdefault(cid, [])
        if len(bucket) >= limit:
            continue
        item["chapters_ago"] = int(before_chapter_number) - int(item["chapter_number"])
        bucket.append(item)
    return by_char


def replace_character_scene_traces_in_tx(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_id: int,
    chapter_version_id: int,
    traces: list[tuple[int, str]],
    now_iso: str | None = None,
) -> int:
    """Thay toàn bộ dấu vết hành xử của một phiên bản chương trong giao dịch hiện có."""
    connection.execute(
        "DELETE FROM character_scene_trace "
        "WHERE chapter_id = ? AND chapter_version_id = ?",
        (chapter_id, chapter_version_id),
    )
    timestamp = now_iso or _utc_now_iso()
    seen: set[int] = set()
    inserted = 0
    for character_id, raw_text in traces:
        cid = int(character_id)
        if cid in seen:
            continue
        content = _to_nfc(str(raw_text or "")).strip()
        if not content:
            continue
        seen.add(cid)
        connection.execute(
            "INSERT INTO character_scene_trace ("
            "book_id, character_id, chapter_id, chapter_version_id, content, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?)",
            (book_id, cid, chapter_id, chapter_version_id, content, timestamp),
        )
        inserted += 1
    return inserted
