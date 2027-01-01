"""Lưu trữ các phát hiện (finding) theo phiên bản chương."""

from collections.abc import Sequence
import sqlite3
from typing import Any
import unicodedata

__all__ = [
    "create_finding",
    "list_findings",
    "update_finding_status",
    "replace_findings",
]

_VALID_FINDING_SOURCES: frozenset[str] = frozenset(
    {"rule", "repetition", "timeline", "address", "brief", "state", "knowledge", "plot", "refine"}
)
_VALID_FINDING_SEVERITIES: frozenset[str] = frozenset(
    {"block", "observe", "suggest"}
)
_VALID_FINDING_STATUSES: frozenset[str] = frozenset(
    {"open", "resolved", "dismissed"}
)
_ALLOWED_FINDING_KEYS: frozenset[str] = frozenset(
    {
        "source",
        "rule_id",
        "error_code",
        "severity",
        "start_offset",
        "end_offset",
        "excerpt",
        "advice",
    }
)

_FINDING_COLUMNS = (
    "id, chapter_version_id, source, rule_id, error_code, severity, "
    "start_offset, end_offset, excerpt, advice, status"
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _ensure_chapter_version_exists(
    connection: sqlite3.Connection,
    chapter_version_id: Any,
) -> int:
    if isinstance(chapter_version_id, bool) or not isinstance(chapter_version_id, int):
        raise ValueError(f"Mã phiên bản chương không hợp lệ: '{chapter_version_id}'.")
    row = connection.execute(
        "SELECT id FROM chapter_version WHERE id = ?",
        (chapter_version_id,),
    ).fetchone()
    if row is None:
        from app.api import _tag_error

        raise _tag_error(
            ValueError(f"Không tìm thấy phiên bản chương có id={chapter_version_id}."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )
    return int(row[0])


def _validate_finding_source(source: Any) -> str:
    if not isinstance(source, str) or source not in _VALID_FINDING_SOURCES:
        raise ValueError(f"Nguồn phát hiện không hợp lệ: '{source}'.")
    return source


def _validate_finding_severity(severity: Any) -> str:
    if not isinstance(severity, str) or severity not in _VALID_FINDING_SEVERITIES:
        raise ValueError(f"Mức phát hiện không hợp lệ: '{severity}'.")
    return severity


def _validate_finding_status(status: Any) -> str:
    if not isinstance(status, str) or status not in _VALID_FINDING_STATUSES:
        raise ValueError(f"Trạng thái phát hiện không hợp lệ: '{status}'.")
    return status


def _validate_offset(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"Vị trí '{field_name}' phải là số nguyên không âm hoặc trống.")
    return int(value)


def _validate_finding_payload(
    finding: Any,
    *,
    expected_source: str | None = None,
) -> dict[str, Any]:
    if not isinstance(finding, dict):
        raise ValueError("Dữ liệu phát hiện phải là một đối tượng (dict).")

    if "status" in finding:
        raise ValueError("Không nhận trường 'status' khi tạo phát hiện.")

    unknown_keys = set(finding.keys()) - _ALLOWED_FINDING_KEYS
    if unknown_keys:
        raise ValueError(f"Trường không hợp lệ trong phát hiện: {', '.join(sorted(unknown_keys))}.")

    source = _validate_finding_source(finding.get("source"))
    if expected_source is not None and source != expected_source:
        raise ValueError(
            f"Nguồn phát hiện '{source}' không khớp nguồn cần thay '{expected_source}'."
        )

    severity = _validate_finding_severity(finding.get("severity"))

    raw_rule_id = finding.get("rule_id")
    if raw_rule_id is None:
        rule_id: str | None = None
    elif isinstance(raw_rule_id, str):
        stripped_rule = _to_nfc(raw_rule_id).strip()
        rule_id = stripped_rule if stripped_rule else None
    else:
        raise ValueError("Mã luật 'rule_id' phải là chuỗi hoặc trống.")

    raw_error_code = finding.get("error_code")
    if raw_error_code is None:
        error_code: str | None = None
    elif isinstance(raw_error_code, str):
        stripped_code = _to_nfc(raw_error_code).strip()
        error_code = stripped_code if stripped_code else None
    else:
        raise ValueError("Mã lỗi 'error_code' phải là chuỗi hoặc trống.")

    start_offset = _validate_offset(finding.get("start_offset"), "start_offset")
    end_offset = _validate_offset(finding.get("end_offset"), "end_offset")
    if start_offset is not None and end_offset is not None and end_offset < start_offset:
        raise ValueError("Vị trí kết thúc (end_offset) phải lớn hơn hoặc bằng start_offset.")

    raw_excerpt = finding.get("excerpt")
    if raw_excerpt is None:
        excerpt = ""
    elif isinstance(raw_excerpt, str):
        excerpt = _to_nfc(raw_excerpt)
    else:
        raise ValueError("Đoạn trích 'excerpt' phải là chuỗi.")

    raw_advice = finding.get("advice")
    if raw_advice is None:
        advice = ""
    elif isinstance(raw_advice, str):
        advice = _to_nfc(raw_advice)
    else:
        raise ValueError("Lời khuyên 'advice' phải là chuỗi.")

    return {
        "source": source,
        "rule_id": rule_id,
        "error_code": error_code,
        "severity": severity,
        "start_offset": start_offset,
        "end_offset": end_offset,
        "excerpt": excerpt,
        "advice": advice,
    }


def _get_finding_row(
    connection: sqlite3.Connection,
    finding_id: int,
) -> dict[str, Any] | None:
    cur = connection.execute(
        f"SELECT {_FINDING_COLUMNS} FROM finding WHERE id = ?",
        (finding_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def _insert_finding_row(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    clean: dict[str, Any],
    *,
    status: str = "open",
) -> dict[str, Any]:
    cur = connection.execute(
        "INSERT INTO finding ("
        "chapter_version_id, source, rule_id, error_code, severity, "
        "start_offset, end_offset, excerpt, advice, status"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            chapter_version_id,
            clean["source"],
            clean["rule_id"],
            clean.get("error_code"),
            clean["severity"],
            clean["start_offset"],
            clean["end_offset"],
            clean["excerpt"],
            clean["advice"],
            status,
        ),
    )
    created = _get_finding_row(connection, int(cur.lastrowid))
    assert created is not None
    return created


def _finding_dedup_key(item: dict[str, Any]) -> tuple[Any, ...]:
    start_offset = item.get("start_offset")
    end_offset = item.get("end_offset")
    if start_offset is not None or end_offset is not None:
        return (
            "offset",
            item.get("source"),
            item.get("rule_id"),
            start_offset,
            end_offset,
        )
    return (
        "excerpt",
        item.get("source"),
        item.get("rule_id"),
        item.get("excerpt") or "",
    )


def create_finding(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    finding: dict[str, Any],
) -> dict[str, Any]:
    """Tạo một phát hiện mới ở trạng thái 'open' cho phiên bản chương và commit."""
    ver_id = _ensure_chapter_version_exists(connection, chapter_version_id)
    clean = _validate_finding_payload(finding)
    created = _insert_finding_row(connection, ver_id, clean)
    connection.commit()
    return created


def replace_findings(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    source: str,
    findings: Sequence[dict[str, Any]],
    *,
    rule_id: str | None = None,
    preserve_statuses: bool = False,
) -> list[dict[str, Any]]:
    """Xóa mọi phát hiện cùng phiên bản, source (và rule_id nếu truyền) rồi ghi bộ mới.

    Khi preserve_statuses=True, giữ trạng thái dismissed/resolved cho các phát hiện trùng.
    Không tự commit; người gọi phải tự quản lý giao dịch (commit/rollback).
    """
    ver_id = _ensure_chapter_version_exists(connection, chapter_version_id)
    valid_source = _validate_finding_source(source)

    filter_rule_id: str | None = None
    if rule_id is not None:
        if not isinstance(rule_id, str) or not _to_nfc(rule_id).strip():
            raise ValueError("Mã luật 'rule_id' lọc phải là chuỗi khác rỗng.")
        filter_rule_id = _to_nfc(rule_id).strip()

    if isinstance(findings, (str, bytes, dict)) or not isinstance(findings, Sequence):
        raise ValueError("Danh sách phát hiện phải là một danh sách.")

    cleaned_items = [
        _validate_finding_payload(item, expected_source=valid_source)
        for item in findings
    ]
    if filter_rule_id is not None:
        for clean in cleaned_items:
            if clean["rule_id"] != filter_rule_id:
                raise ValueError(
                    f"Mã luật '{clean['rule_id']}' không khớp mã cần thay '{filter_rule_id}'."
                )

    preserved_statuses: dict[tuple[Any, ...], str] = {}
    if preserve_statuses:
        if filter_rule_id is not None:
            cur = connection.execute(
                "SELECT source, rule_id, start_offset, end_offset, excerpt, status "
                "FROM finding WHERE chapter_version_id = ? AND source = ? "
                "AND rule_id = ? AND status IN ('dismissed', 'resolved')",
                (ver_id, valid_source, filter_rule_id),
            )
        else:
            cur = connection.execute(
                "SELECT source, rule_id, start_offset, end_offset, excerpt, status "
                "FROM finding WHERE chapter_version_id = ? AND source = ? "
                "AND status IN ('dismissed', 'resolved')",
                (ver_id, valid_source),
            )
        for row in cur.fetchall():
            row_dict = _row_to_dict(cur, row)
            preserved_statuses[_finding_dedup_key(row_dict)] = str(row_dict["status"])

    if filter_rule_id is not None:
        connection.execute(
            "DELETE FROM finding WHERE chapter_version_id = ? AND source = ? AND rule_id = ?",
            (ver_id, valid_source, filter_rule_id),
        )
    else:
        connection.execute(
            "DELETE FROM finding WHERE chapter_version_id = ? AND source = ?",
            (ver_id, valid_source),
        )

    inserted: list[dict[str, Any]] = []
    for clean in cleaned_items:
        restored_status = preserved_statuses.get(_finding_dedup_key(clean), "open")
        inserted.append(
            _insert_finding_row(connection, ver_id, clean, status=restored_status)
        )
    return inserted


def list_findings(
    connection: sqlite3.Connection,
    chapter_id: int,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """Liệt kê phát hiện của phiên bản hiện hành của chương theo mức rồi id."""
    if isinstance(chapter_id, bool) or not isinstance(chapter_id, int):
        raise ValueError(f"Mã chương không hợp lệ: '{chapter_id}'.")

    chap_row = connection.execute(
        "SELECT id, current_chapter_version_id, deleted FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if chap_row is None or int(chap_row["deleted"]) != 0:
        from app.api import _tag_error

        raise _tag_error(
            ValueError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    valid_status: str | None = None
    if status is not None:
        valid_status = _validate_finding_status(status)

    current_ver_id = chap_row["current_chapter_version_id"]
    if current_ver_id is None:
        return []

    params: list[Any] = [int(current_ver_id)]
    where_status = ""
    if valid_status is not None:
        where_status = " AND status = ?"
        params.append(valid_status)

    cur = connection.execute(
        f"SELECT {_FINDING_COLUMNS} FROM finding "
        f"WHERE chapter_version_id = ?{where_status} "
        "ORDER BY CASE severity "
        "WHEN 'block' THEN 0 "
        "WHEN 'observe' THEN 1 "
        "WHEN 'suggest' THEN 2 "
        "ELSE 3 END ASC, id ASC",
        tuple(params),
    )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def update_finding_status(
    connection: sqlite3.Connection,
    finding_id: int,
    status: str,
) -> dict[str, Any]:
    """Đổi trạng thái một phát hiện ('open', 'resolved', 'dismissed') và commit."""
    if isinstance(finding_id, bool) or not isinstance(finding_id, int):
        raise ValueError(f"Mã phát hiện không hợp lệ: '{finding_id}'.")

    valid_status = _validate_finding_status(status)
    existing = _get_finding_row(connection, finding_id)
    if existing is None:
        from app.api import _tag_error

        raise _tag_error(
            ValueError(f"Không tìm thấy phát hiện có id={finding_id}."),
            "er_not_found",
            {"thing_key": "er_thing_finding"},
        )

    connection.execute(
        "UPDATE finding SET status = ? WHERE id = ?",
        (valid_status, finding_id),
    )
    connection.commit()
    updated = _get_finding_row(connection, finding_id)
    assert updated is not None
    return updated
