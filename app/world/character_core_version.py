"""CRUD và kiểm tra hợp lệ cho bảng lịch sử thẻ lõi nhân vật (character_core_version)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import sqlite3
from typing import Any
import unicodedata

from app.world.character_card import load_character_card_schema
from app.world.timeline import get_latest_chapter_id

_VALID_SOURCES: frozenset[str] = frozenset({"manual", "ai", "ai_suggested"})

_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "field",
        "value",
        "valid_from_day",
        "change_reason",
        "evidence_story_event_ids",
        "source",
        "confirmed",
        "chapter_version_id",
        "chapter_id",
    }
)

_SELECT_COLUMNS = (
    "id, character_id, field, value, valid_from_day, change_reason, "
    "evidence_story_event_ids, source, confirmed, chapter_version_id, chapter_id, created_at"
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse_iso_utc(raw: str) -> datetime | None:
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _next_monotonic_created_at(
    connection: sqlite3.Connection,
    character_id: int,
) -> str:
    """Sinh mốc created_at tăng chặt theo thứ tự từ điển cho một lần lưu thẻ lõi."""
    now_dt = datetime.now(timezone.utc)
    candidate = now_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    row = connection.execute(
        "SELECT MAX(created_at) FROM character_core_version WHERE character_id = ?",
        (character_id,),
    ).fetchone()
    max_existing = row[0] if row else None
    if not isinstance(max_existing, str) or not max_existing:
        return candidate
    if candidate > max_existing:
        return candidate
    parsed_max = _parse_iso_utc(max_existing)
    if parsed_max is not None:
        bumped = max(now_dt, parsed_max) + timedelta(microseconds=1)
        bumped_str = bumped.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        if bumped_str > max_existing:
            return bumped_str
        # Nếu mốc cũ không có microsecond ('...Z' > '...%fZ'), nhích sang giây tiếp theo.
        next_sec = (parsed_max + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        if next_sec > max_existing:
            return next_sec
    return max_existing + "1"


def _trim_same_chapter_core_versions(
    connection: sqlite3.Connection,
    character_id: int,
    field: str,
    chapter_id: int | None,
) -> None:
    """Chỉ giữ tối đa 2 hàng lịch sử mới nhất cho cùng nhân vật, ô và chương (hoặc nhóm chưa có chương)."""
    if chapter_id is None:
        rows = connection.execute(
            "SELECT id FROM character_core_version "
            "WHERE character_id = ? AND field = ? AND chapter_id IS NULL "
            "ORDER BY created_at DESC, id DESC",
            (character_id, field),
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT id FROM character_core_version "
            "WHERE character_id = ? AND field = ? AND chapter_id = ? "
            "ORDER BY created_at DESC, id DESC",
            (character_id, field, chapter_id),
        ).fetchall()
    if len(rows) > 2:
        delete_ids = [int(row[0]) for row in rows[2:]]
        placeholders = ",".join("?" for _ in delete_ids)
        connection.execute(
            f"DELETE FROM character_core_version WHERE id IN ({placeholders})",
            delete_ids,
        )


def _ensure_character_exists(connection: sqlite3.Connection, character_id: Any) -> int:
    if isinstance(character_id, bool) or not isinstance(character_id, int):
        raise ValueError(f"Mã nhân vật không hợp lệ: '{character_id}'.")
    row = connection.execute(
        "SELECT id, book_id FROM character WHERE id = ?",
        (character_id,),
    ).fetchone()
    if row is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )
    return int(row[1])


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        data = dict(row)
    else:
        columns = [col[0] for col in cursor.description]
        data = dict(zip(columns, row))
    raw_ids = data.get("evidence_story_event_ids", "[]")
    if isinstance(raw_ids, str):
        data["evidence_story_event_ids"] = json.loads(raw_ids)
    return data


def _validate_field(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Tên trường hồ sơ nhân vật (field) phải là chuỗi.")
    normalized = _to_nfc(value).strip()
    valid_fields = {
        field["key"] for field in load_character_card_schema()["fields"]
    } | {"snapshot"}
    if normalized not in valid_fields:
        raise ValueError(f"Khóa hồ sơ nhân vật không hợp lệ: '{normalized}'.")
    return normalized


def _validate_value(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Giá trị thẻ lõi (value) phải là chuỗi.")
    return _to_nfc(value).strip()


def _validate_optional_int(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Trường '{field_name}' phải là số nguyên.")
    return value


def _validate_optional_text(value: Any, field_name: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"Trường '{field_name}' phải là chuỗi.")
    return _to_nfc(value).strip()


def _validate_evidence_ids(value: Any) -> list[int]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("Danh sách evidence_story_event_ids phải là mảng số nguyên.")
    result: list[int] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or item < 1:
            raise ValueError(f"Mã sự kiện dẫn chứng không hợp lệ: '{item}'.")
        result.append(item)
    return result


def _validate_source(value: Any) -> str:
    if value is None:
        return "manual"
    if not isinstance(value, str):
        raise ValueError("Trường 'source' phải là chuỗi.")
    normalized = _to_nfc(value).strip()
    if normalized not in _VALID_SOURCES:
        raise ValueError(f"Nguồn dữ liệu không hợp lệ: '{normalized}'.")
    return normalized


def _validate_confirmed(value: Any) -> int:
    if value is None:
        return 1
    if isinstance(value, bool) or not isinstance(value, int) or value != 1:
        raise ValueError("Trường 'confirmed' chỉ nhận 1 (đề xuất lưu ở bảng proposal).")
    return value


def get_character_core_version(
    connection: sqlite3.Connection,
    character_core_version_id: int,
) -> dict[str, Any] | None:
    """Lấy một bản ghi lịch sử thẻ lõi theo id; trả None nếu không có."""
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} FROM character_core_version WHERE id = ?",
        (character_core_version_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def list_character_core_versions(
    connection: sqlite3.Connection,
    character_id: int,
    field: str | None = None,
) -> list[dict[str, Any]]:
    """Liệt kê lịch sử thay đổi thẻ lõi của nhân vật, lọc theo field nếu có."""
    _ensure_character_exists(connection, character_id)
    if field is not None:
        norm_field = _validate_field(field)
        cur = connection.execute(
            f"SELECT {_SELECT_COLUMNS} FROM character_core_version "
            "WHERE character_id = ? AND field = ? ORDER BY id ASC",
            (character_id, norm_field),
        )
    else:
        cur = connection.execute(
            f"SELECT {_SELECT_COLUMNS} FROM character_core_version "
            "WHERE character_id = ? ORDER BY id ASC",
            (character_id,),
        )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_character_core_version(
    connection: sqlite3.Connection,
    character_id: int,
    character_core_version: dict[str, Any],
) -> dict[str, Any]:
    """Thêm một bản ghi lịch sử thay đổi thẻ lõi cho nhân vật."""
    book_id = _ensure_character_exists(connection, character_id)
    if not isinstance(character_core_version, dict):
        raise ValueError("Dữ liệu lịch sử thẻ lõi phải là đối tượng.")
    for key in character_core_version:
        if key not in _ALLOWED_KEYS:
            raise ValueError(f"Trường không hợp lệ trong character_core_version: '{key}'.")

    field = _validate_field(character_core_version.get("field"))
    value = _validate_value(character_core_version.get("value"))
    valid_from_day = _validate_optional_int(
        character_core_version.get("valid_from_day"),
        "valid_from_day",
    )
    change_reason = _validate_optional_text(
        character_core_version.get("change_reason", ""),
        "change_reason",
    )
    evidence_ids = _validate_evidence_ids(
        character_core_version.get("evidence_story_event_ids", []),
    )
    source = _validate_source(character_core_version.get("source", "manual"))
    confirmed = _validate_confirmed(character_core_version.get("confirmed", 1))
    chapter_version_id = _validate_optional_int(
        character_core_version.get("chapter_version_id"),
        "chapter_version_id",
    )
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

    if "chapter_id" in character_core_version:
        chapter_id = _validate_optional_int(
            character_core_version.get("chapter_id"),
            "chapter_id",
        )
        if chapter_id is not None:
            ch_row = connection.execute(
                "SELECT id FROM chapter WHERE id = ?",
                (chapter_id,),
            ).fetchone()
            if ch_row is None:
                from app.api import _tag_error

                raise _tag_error(
                    LookupError(f"Không tìm thấy chương có id={chapter_id}."),
                    "er_not_found",
                    {"thing_key": "er_thing_chapter"},
                )
    else:
        chapter_id = get_latest_chapter_id(connection, book_id)

    created_at = _next_monotonic_created_at(connection, character_id)
    cur = connection.execute(
        "INSERT INTO character_core_version ("
        "character_id, field, value, valid_from_day, change_reason, "
        "evidence_story_event_ids, source, confirmed, chapter_version_id, chapter_id, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            character_id,
            field,
            value,
            valid_from_day,
            change_reason,
            json.dumps(evidence_ids, ensure_ascii=False),
            source,
            confirmed,
            chapter_version_id,
            chapter_id,
            created_at,
        ),
    )
    new_id = int(cur.lastrowid)
    _trim_same_chapter_core_versions(connection, character_id, field, chapter_id)
    connection.commit()
    created = get_character_core_version(connection, new_id)
    assert created is not None
    return created
