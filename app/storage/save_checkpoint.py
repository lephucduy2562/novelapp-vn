"""Quản lý bảng mốc lưu (save_checkpoint) cho hai bước lưu sau chương."""

from __future__ import annotations

from datetime import datetime
import json
import sqlite3
from typing import Any

VALID_SAVE_CHECKPOINT_STEPS: frozenset[str] = frozenset(
    {
        "summarize",
        "update_state",
    }
)

VALID_SAVE_CHECKPOINT_STATUSES: frozenset[str] = frozenset(
    {
        "extracted",
        "applied",
        "pending_bundle",
        "text_mismatch",
        "failed",
    }
)

_SAVE_CHECKPOINT_COLUMNS = (
    "id, chapter_version_id, step, text_sha256, status, "
    "output_json, dropped_json, writing_step_id, created_at, applied_at"
)


class SaveCheckpointMismatchError(ValueError):
    """Lỗi khi chữ chương hoặc biên niên thay đổi trước lúc ghi mốc lưu."""


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def get_save_checkpoint(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    step: str,
) -> dict[str, Any] | None:
    """Lấy mốc lưu theo phiên bản chương và bước ('summarize' hoặc 'update_state')."""
    if step not in VALID_SAVE_CHECKPOINT_STEPS:
        raise ValueError(f"Bước mốc lưu không hợp lệ: '{step}'.")
    cur = connection.execute(
        f"SELECT {_SAVE_CHECKPOINT_COLUMNS} FROM save_checkpoint "
        "WHERE chapter_version_id = ? AND step = ?",
        (int(chapter_version_id), step),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def upsert_save_checkpoint(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    step: str,
    text_sha256: str,
    status: str,
    output_json: Any,
    dropped_json: Any = None,
    writing_step_id: int | None = None,
    applied_at: str | None = None,
    *,
    commit: bool = True,
) -> dict[str, Any]:
    """Tạo hoặc cập nhật mốc lưu cho một (chapter_version_id, step)."""
    if step not in VALID_SAVE_CHECKPOINT_STEPS:
        raise ValueError(f"Bước mốc lưu không hợp lệ: '{step}'.")
    if status not in VALID_SAVE_CHECKPOINT_STATUSES:
        raise ValueError(f"Trạng thái mốc lưu không hợp lệ: '{status}'.")

    output_str = (
        output_json
        if isinstance(output_json, str)
        else json.dumps(output_json if output_json is not None else {}, ensure_ascii=False)
    )
    dropped_str = (
        dropped_json
        if isinstance(dropped_json, str)
        else json.dumps(dropped_json if dropped_json is not None else [], ensure_ascii=False)
    )
    now_iso = _now_iso()

    connection.execute(
        "INSERT INTO save_checkpoint ("
        "chapter_version_id, step, text_sha256, status, output_json, "
        "dropped_json, writing_step_id, created_at, applied_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(chapter_version_id, step) DO UPDATE SET "
        "text_sha256 = excluded.text_sha256, "
        "status = excluded.status, "
        "output_json = excluded.output_json, "
        "dropped_json = excluded.dropped_json, "
        "writing_step_id = excluded.writing_step_id, "
        "applied_at = excluded.applied_at",
        (
            int(chapter_version_id),
            step,
            str(text_sha256),
            status,
            output_str,
            dropped_str,
            int(writing_step_id) if writing_step_id is not None else None,
            now_iso,
            applied_at,
        ),
    )
    if commit:
        connection.commit()

    saved = get_save_checkpoint(connection, int(chapter_version_id), step)
    assert saved is not None
    return saved
