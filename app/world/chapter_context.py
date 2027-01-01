"""Đọc và cập nhật bối cảnh vi mô của một chương (chapter_context)."""

import json
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_chapter

VALID_TONES: frozenset[str] = frozenset(
    {
        "private",
        "formal",
    }
)

VALID_STORY_LAYERS: frozenset[str] = frozenset(
    {
        "main",
        "nested_story",
        "filming",
        "game",
        "dream_or_flashback",
    }
)

_ALLOWED_CONTEXT_KEYS: frozenset[str] = frozenset(
    {
        "location",
        "present_character_ids",
        "tone",
        "story_layer",
    }
)

_MAX_LOCATION_LENGTH = 200


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _default_chapter_context(chapter_id: int) -> dict[str, Any]:
    return {
        "chapter_id": chapter_id,
        "location": "",
        "present_character_ids": [],
        "tone": None,
        "story_layer": "main",
    }


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        data = dict(row)
    else:
        columns = [col[0] for col in cursor.description]
        data = dict(zip(columns, row))
    raw_ids = data.get("present_character_ids", "[]")
    if isinstance(raw_ids, str):
        data["present_character_ids"] = json.loads(raw_ids)
    return data


def get_chapter_context(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> dict[str, Any]:
    """Đọc bối cảnh của chương; nếu chưa có hàng thì trả về mặc định (không ghi DB)."""
    if get_chapter(connection, chapter_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    cur = connection.execute(
        "SELECT chapter_id, location, present_character_ids, tone, story_layer "
        "FROM chapter_context WHERE chapter_id = ?",
        (chapter_id,),
    )
    row = cur.fetchone()
    if row is None:
        return _default_chapter_context(chapter_id)
    return _row_to_dict(cur, row)


def update_chapter_context(
    connection: sqlite3.Connection,
    chapter_id: int,
    context: dict[str, Any],
) -> dict[str, Any]:
    """Ghi đè bối cảnh của chương (tạo mới nếu chưa có hàng)."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    if not isinstance(context, dict):
        raise ValueError("Bối cảnh chương không hợp lệ.")

    for key in context:
        if key not in _ALLOWED_CONTEXT_KEYS:
            raise ValueError(f"Trường không hợp lệ trong bối cảnh chương: '{key}'.")

    raw_location = context["location"] if "location" in context else ""
    if not isinstance(raw_location, str):
        raise ValueError("Nơi chốn không hợp lệ.")
    norm_location = _to_nfc(raw_location).strip()
    if len(norm_location) > _MAX_LOCATION_LENGTH:
        raise _tag_error(
            ValueError("Nơi chốn tối đa 200 ký tự."),
            "er_field_long",
            {"field": "Nơi chốn", "max": _MAX_LOCATION_LENGTH},
        )

    raw_present = (
        context["present_character_ids"]
        if "present_character_ids" in context
        else []
    )
    if not isinstance(raw_present, list):
        raise ValueError("Danh sách nhân vật có mặt không hợp lệ.")

    seen_ids: set[int] = set()
    for char_id in raw_present:
        if isinstance(char_id, bool) or not isinstance(char_id, int) or char_id <= 0:
            raise ValueError("Danh sách nhân vật có mặt không hợp lệ.")
        if char_id in seen_ids:
            raise ValueError("Danh sách nhân vật có mặt không được trùng.")
        seen_ids.add(char_id)

    book_id = int(chapter["book_id"])
    current_ctx = get_chapter_context(connection, chapter_id)
    stored_ids = set(current_ctx.get("present_character_ids", []))
    for char_id in raw_present:
        if char_id in stored_ids:
            continue
        cur = connection.execute(
            "SELECT book_id, deleted FROM character WHERE id = ?",
            (char_id,),
        )
        row = cur.fetchone()
        if row is None or int(row[0]) != book_id or int(row[1]) != 0:
            raise _tag_error(
                ValueError(f"Nhân vật có mặt không hợp lệ: '{char_id}'."),
                "er_stale_page",
            )

    raw_tone = context.get("tone", None)
    if raw_tone is not None:
        if not isinstance(raw_tone, str) or raw_tone not in VALID_TONES:
            raise ValueError(f"Không khí không hợp lệ: '{raw_tone}'.")

    raw_layer = context["story_layer"] if "story_layer" in context else "main"
    if not isinstance(raw_layer, str) or raw_layer not in VALID_STORY_LAYERS:
        raise ValueError(f"Tầng truyện không hợp lệ: '{raw_layer}'.")

    present_json = json.dumps(raw_present)

    connection.execute(
        "INSERT INTO chapter_context ("
        "chapter_id, location, present_character_ids, tone, story_layer"
        ") VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(chapter_id) DO UPDATE SET "
        "location = excluded.location, "
        "present_character_ids = excluded.present_character_ids, "
        "tone = excluded.tone, "
        "story_layer = excluded.story_layer",
        (
            chapter_id,
            norm_location,
            present_json,
            raw_tone,
            raw_layer,
        ),
    )
    connection.commit()
    return get_chapter_context(connection, chapter_id)
