"""CRUD và kiểm tra hợp lệ cho bảng nhật ký thay đổi sổ nhân vật (ledger_change)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any
import unicodedata

_VALID_TARGET_TABLES: frozenset[str] = frozenset(
    {
        "state_row",
        "relation",
        "character_goal",
        "character_core_version",
        "character",
        "address_term",
        "foreshadow",
        "foreshadow_event",
        "plot_thread",
        "character_knowledge",
        "lore_entry",
        "plot_unit",
        "character_pair",
    }
)

_VALID_ACTIONS: frozenset[str] = frozenset({"insert", "update", "close"})
_VALID_ORIGINS: frozenset[str] = frozenset({"ledger", "proposal", "summarize", "act_close"})

_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "chapter_version_id",
        "target_table",
        "target_id",
        "action",
        "before_json",
        "after_json",
        "undone",
        "origin",
    }
)

_SELECT_COLUMNS = (
    "id, chapter_version_id, target_table, target_id, action, "
    "before_json, after_json, undone, origin, created_at"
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


def _validate_target_table(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Tên bảng đích (target_table) phải là chuỗi.")
    normalized = _to_nfc(value).strip()
    if normalized not in _VALID_TARGET_TABLES:
        raise ValueError(f"Bảng đích không hợp lệ trong ledger_change: '{normalized}'.")
    return normalized


def _validate_action(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Hành động (action) phải là chuỗi.")
    normalized = _to_nfc(value).strip()
    if normalized not in _VALID_ACTIONS:
        raise ValueError(f"Hành động không hợp lệ trong ledger_change: '{normalized}'.")
    return normalized


def _validate_origin(value: Any) -> str:
    if value is None:
        return "ledger"
    if not isinstance(value, str):
        raise ValueError("Nguồn ghi sổ (origin) phải là chuỗi.")
    normalized = _to_nfc(value).strip()
    if normalized not in _VALID_ORIGINS:
        raise ValueError(f"Nguồn ghi sổ không hợp lệ trong ledger_change: '{normalized}'.")
    return normalized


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


def _validate_json_text(value: Any, field_name: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return _to_nfc(json.dumps(value, ensure_ascii=False))
    if not isinstance(value, str):
        raise ValueError(f"Trường '{field_name}' phải là chuỗi JSON hợp lệ hoặc trống.")
    normalized = _to_nfc(value)
    try:
        json.loads(normalized)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Trường '{field_name}' không phải JSON hợp lệ.") from exc
    return normalized


def _validate_undone(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value not in (0, 1):
        raise ValueError("Trường 'undone' chỉ nhận 0 hoặc 1.")
    return value


def _execute_ledger_change_insert(
    connection: sqlite3.Connection,
    chapter_version_id: int | None,
    target_table: str,
    target_id: int,
    action: str,
    before_json: str | None,
    after_json: str | None,
    undone: int,
    origin: str,
    created_at: str,
    proposal_id: int | None = None,
    accept_batch_id: int | None = None,
) -> int:
    cur = connection.execute(
        "INSERT INTO ledger_change ("
        "chapter_version_id, target_table, target_id, action, "
        "before_json, after_json, undone, origin, created_at, "
        "proposal_id, accept_batch_id"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            chapter_version_id,
            target_table,
            target_id,
            action,
            before_json,
            after_json,
            undone,
            origin,
            created_at,
            proposal_id,
            accept_batch_id,
        ),
    )
    return int(cur.lastrowid)


def _insert_ledger_change_in_tx(
    connection: sqlite3.Connection,
    chapter_version_id: int | None,
    target_table: str,
    target_id: int,
    action: str,
    before_row: dict[str, Any] | None,
    after_row: dict[str, Any] | None,
    created_at: str | None = None,
    origin: str = "ledger",
    proposal_id: int | None = None,
    accept_batch_id: int | None = None,
) -> int:
    """Ghi một dòng nhật ký đổi sổ trong giao dịch đang mở (không commit)."""
    norm_table = _validate_target_table(target_table)
    norm_action = _validate_action(action)
    norm_origin = _validate_origin(origin)
    before_str = (
        _to_nfc(json.dumps(before_row, ensure_ascii=False))
        if before_row is not None
        else None
    )
    after_str = (
        _to_nfc(json.dumps(after_row, ensure_ascii=False))
        if after_row is not None
        else None
    )
    eff_created_at = created_at if created_at is not None else _utc_now_iso()
    return _execute_ledger_change_insert(
        connection,
        chapter_version_id,
        norm_table,
        target_id,
        norm_action,
        before_str,
        after_str,
        0,
        norm_origin,
        eff_created_at,
        proposal_id=proposal_id,
        accept_batch_id=accept_batch_id,
    )


def get_ledger_change(
    connection: sqlite3.Connection,
    ledger_change_id: int,
) -> dict[str, Any] | None:
    """Lấy một dòng nhật ký đổi sổ theo id; trả None nếu không có."""
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} FROM ledger_change WHERE id = ?",
        (ledger_change_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def list_ledger_changes(
    connection: sqlite3.Connection,
    chapter_version_id: int | None = None,
    target_table: str | None = None,
    target_id: int | None = None,
) -> list[dict[str, Any]]:
    """Liệt kê nhật ký đổi sổ, lọc theo phiên bản chương / bảng / id nếu có."""
    clauses: list[str] = []
    params: list[Any] = []
    if chapter_version_id is not None:
        clauses.append(
            "chapter_version_id = ?"
        )
        params.append(_validate_required_id(chapter_version_id, "chapter_version_id"))
    if target_table is not None:
        clauses.append("target_table = ?")
        params.append(_validate_target_table(target_table))
    if target_id is not None:
        clauses.append("target_id = ?")
        params.append(_validate_required_id(target_id, "target_id"))

    where_sql = f"WHERE {' AND '.join(clauses)} " if clauses else ""
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} FROM ledger_change {where_sql}ORDER BY id ASC",
        tuple(params),
    )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_ledger_change(
    connection: sqlite3.Connection,
    ledger_change: dict[str, Any] | int | None,
    chapter_version_id: int | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Ghi một dòng nhật ký đổi sổ nhân vật mới."""
    if isinstance(chapter_version_id, dict) and (
        ledger_change is None or (isinstance(ledger_change, int) and not isinstance(ledger_change, bool))
    ):
        payload = chapter_version_id
        arg_cv_id = ledger_change
    else:
        payload = ledger_change
        arg_cv_id = chapter_version_id

    if not isinstance(payload, dict):
        raise ValueError("Dữ liệu nhật ký đổi sổ phải là đối tượng.")
    for key in payload:
        if key not in _ALLOWED_KEYS:
            raise ValueError(f"Trường không hợp lệ trong ledger_change: '{key}'.")

    raw_cv_id = payload.get("chapter_version_id", arg_cv_id)
    norm_cv_id = _validate_optional_id(raw_cv_id, "chapter_version_id")
    if norm_cv_id is not None:
        cv_row = connection.execute(
            "SELECT id FROM chapter_version WHERE id = ?",
            (norm_cv_id,),
        ).fetchone()
        if cv_row is None:
            from app.api import _tag_error

            raise _tag_error(
                LookupError(f"Không tìm thấy phiên bản chương có id={norm_cv_id}."),
                "er_not_found",
                {"thing_key": "er_thing_version"},
            )

    target_table = _validate_target_table(payload.get("target_table"))
    target_id = _validate_required_id(payload.get("target_id"), "target_id")
    action = _validate_action(payload.get("action"))
    before_json = _validate_json_text(payload.get("before_json"), "before_json")
    after_json = _validate_json_text(payload.get("after_json"), "after_json")
    undone = _validate_undone(payload.get("undone", 0))
    origin = _validate_origin(payload.get("origin", "ledger"))
    created_at = _utc_now_iso()

    row_id = _execute_ledger_change_insert(
        connection,
        norm_cv_id,
        target_table,
        target_id,
        action,
        before_json,
        after_json,
        undone,
        origin,
        created_at,
    )
    connection.commit()
    created = get_ledger_change(connection, row_id)
    assert created is not None
    return created
