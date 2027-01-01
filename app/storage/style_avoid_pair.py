"""Quản lý thư viện cặp 'tránh / dùng thay' riêng của từng sách (style_avoid_pair)."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any
import unicodedata


MAX_STYLE_AVOID_PAIRS = 12


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _row_to_dict(row: sqlite3.Row | tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id": int(row[0]),
        "book_id": int(row[1]),
        "avoid_text": _to_nfc(str(row[2] or "")),
        "prefer_text": _to_nfc(str(row[3] or "")),
        "note": _to_nfc(str(row[4] or "")),
        "created_at": str(row[5] or ""),
    }


def _ensure_book_exists(connection: sqlite3.Connection, book_id: int) -> None:
    if isinstance(book_id, bool) or not isinstance(book_id, int):
        raise ValueError(f"Mã sách không hợp lệ: '{book_id}'.")
    row = connection.execute(
        "SELECT id FROM book WHERE id = ? AND deleted = 0",
        (book_id,),
    ).fetchone()
    if row is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )


def _normalize_optional_text(value: Any, field_label: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"Trường '{field_label}' phải là chuỗi ký tự.")
    return _to_nfc(value).strip()


def _normalize_required_avoid_text(value: Any) -> str:
    if not isinstance(value, str):
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Vế 'Tránh' phải là chuỗi ký tự và không được để trống."),
            "av_need_a",
        )
    cleaned = _to_nfc(value).strip()
    if not cleaned:
        from app.api import _tag_error

        raise _tag_error(ValueError("Vế 'Tránh' không được để trống."), "av_need_a")
    return cleaned


def list_style_avoid_pairs(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi cặp tránh / dùng thay của sách theo thứ tự thêm vào."""
    _ensure_book_exists(connection, book_id)
    rows = connection.execute(
        "SELECT id, book_id, avoid_text, prefer_text, note, created_at "
        "FROM style_avoid_pair "
        "WHERE book_id = ? "
        "ORDER BY id ASC",
        (book_id,),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def get_style_avoid_pair(
    connection: sqlite3.Connection,
    style_avoid_pair_id: int,
) -> dict[str, Any] | None:
    """Đọc một cặp tránh theo id; không thấy thì trả None."""
    if isinstance(style_avoid_pair_id, bool) or not isinstance(style_avoid_pair_id, int):
        raise ValueError(f"Mã cặp tránh không hợp lệ: '{style_avoid_pair_id}'.")
    row = connection.execute(
        "SELECT id, book_id, avoid_text, prefer_text, note, created_at "
        "FROM style_avoid_pair WHERE id = ?",
        (style_avoid_pair_id,),
    ).fetchone()
    return _row_to_dict(row) if row is not None else None


def _avoid_key(text: str) -> str:
    """Khóa so hai cách viết của cột "Tránh": không kể chữ hoa hay chữ thường."""
    return _to_nfc(text).strip().casefold()


def create_style_avoid_pair(
    connection: sqlite3.Connection,
    book_id: int,
    pair: dict[str, Any],
) -> dict[str, Any]:
    """Thêm một cặp tránh cho sách; trùng avoid_text (không kể hoa thường) trong cùng sách thì gộp vào dòng cũ."""
    _ensure_book_exists(connection, book_id)
    if not isinstance(pair, dict):
        raise ValueError("Dữ liệu cặp tránh phải là một đối tượng.")

    avoid_text = _normalize_required_avoid_text(pair.get("avoid_text"))
    prefer_text = _normalize_optional_text(pair.get("prefer_text"), "Dùng thay")
    note = _normalize_optional_text(pair.get("note"), "Ghi chú")

    # Đếm và thêm trong cùng một giao dịch, để hai lần thêm cùng lúc không vượt trần.
    started_tx = not connection.in_transaction
    if started_tx:
        connection.execute("BEGIN IMMEDIATE")
    try:
        return _create_style_avoid_pair_in_tx(
            connection, book_id, avoid_text, prefer_text, note
        )
    except Exception:
        if started_tx and connection.in_transaction:
            connection.rollback()
        raise


def _create_style_avoid_pair_in_tx(
    connection: sqlite3.Connection,
    book_id: int,
    avoid_text: str,
    prefer_text: str,
    note: str,
) -> dict[str, Any]:
    existing = connection.execute(
        "SELECT id, book_id, avoid_text, prefer_text, note, created_at "
        "FROM style_avoid_pair "
        "WHERE book_id = ? AND avoid_text = ?",
        (book_id, avoid_text),
    ).fetchone()
    if existing is None:
        # "Khẽ cười" và "khẽ cười" là một; cũng phòng dữ liệu cũ chưa chuẩn NFC
        all_rows = connection.execute(
            "SELECT id, book_id, avoid_text, prefer_text, note, created_at "
            "FROM style_avoid_pair WHERE book_id = ? ORDER BY id ASC",
            (book_id,),
        ).fetchall()
        for candidate in all_rows:
            if _avoid_key(str(candidate[2] or "")) == _avoid_key(avoid_text):
                existing = candidate
                break

    if existing is not None:
        existing_id = int(existing[0])
        merged_prefer = prefer_text if prefer_text else _to_nfc(str(existing[3] or ""))
        merged_note = note if note else _to_nfc(str(existing[4] or ""))
        connection.execute(
            "UPDATE style_avoid_pair SET avoid_text = ?, prefer_text = ?, note = ? WHERE id = ?",
            (avoid_text, merged_prefer, merged_note, existing_id),
        )
        connection.commit()
        updated = get_style_avoid_pair(connection, existing_id)
        assert updated is not None
        return updated

    pair_count = connection.execute(
        "SELECT COUNT(*) FROM style_avoid_pair WHERE book_id = ?",
        (book_id,),
    ).fetchone()[0]
    if pair_count >= MAX_STYLE_AVOID_PAIRS:
        from app.api import _tag_error

        raise _tag_error(
            ValueError(f"Sách đã đủ {MAX_STYLE_AVOID_PAIRS} cặp tránh."),
            "av_full",
        )

    now = _now_iso()
    cur = connection.execute(
        "INSERT INTO style_avoid_pair (book_id, avoid_text, prefer_text, note, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (book_id, avoid_text, prefer_text, note, now),
    )
    connection.commit()
    created = get_style_avoid_pair(connection, int(cur.lastrowid))
    assert created is not None
    return created


def update_style_avoid_pair(
    connection: sqlite3.Connection,
    style_avoid_pair_id: int,
    pair: dict[str, Any],
) -> dict[str, Any]:
    """Cập nhật một cặp tránh; nếu sửa avoid_text trùng dòng khác cùng sách thì gộp vào dòng cũ hơn."""
    existing = get_style_avoid_pair(connection, style_avoid_pair_id)
    if existing is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy cặp tránh có id={style_avoid_pair_id}."),
            "er_not_found",
            {"thing_key": "er_thing_avoid"},
        )
    if not isinstance(pair, dict):
        raise ValueError("Dữ liệu cặp tránh phải là một đối tượng.")

    avoid_text = (
        _normalize_required_avoid_text(pair["avoid_text"])
        if "avoid_text" in pair
        else existing["avoid_text"]
    )
    prefer_text = (
        _normalize_optional_text(pair["prefer_text"], "Dùng thay")
        if "prefer_text" in pair
        else existing["prefer_text"]
    )
    note = (
        _normalize_optional_text(pair["note"], "Ghi chú")
        if "note" in pair
        else existing["note"]
    )

    book_id = int(existing["book_id"])
    dup_row = connection.execute(
        "SELECT id, book_id, avoid_text, prefer_text, note, created_at "
        "FROM style_avoid_pair WHERE book_id = ? AND id != ? ORDER BY id ASC",
        (book_id, style_avoid_pair_id),
    ).fetchall()
    duplicate = next(
        (r for r in dup_row if _avoid_key(str(r[2] or "")) == _avoid_key(avoid_text)),
        None,
    )

    if duplicate is not None:
        dup_id = int(duplicate[0])
        merged_prefer = prefer_text if prefer_text else _to_nfc(str(duplicate[3] or ""))
        merged_note = note if note else _to_nfc(str(duplicate[4] or ""))
        connection.execute(
            "UPDATE style_avoid_pair SET avoid_text = ?, prefer_text = ?, note = ? WHERE id = ?",
            (avoid_text, merged_prefer, merged_note, dup_id),
        )
        connection.execute("DELETE FROM style_avoid_pair WHERE id = ?", (style_avoid_pair_id,))
        connection.commit()
        merged = get_style_avoid_pair(connection, dup_id)
        assert merged is not None
        return merged

    connection.execute(
        "UPDATE style_avoid_pair SET avoid_text = ?, prefer_text = ?, note = ? WHERE id = ?",
        (avoid_text, prefer_text, note, style_avoid_pair_id),
    )
    connection.commit()
    updated = get_style_avoid_pair(connection, style_avoid_pair_id)
    assert updated is not None
    return updated


def delete_style_avoid_pair(
    connection: sqlite3.Connection,
    style_avoid_pair_id: int,
) -> None:
    """Xóa hẳn một cặp tránh khỏi cơ sở dữ liệu."""
    existing = get_style_avoid_pair(connection, style_avoid_pair_id)
    if existing is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy cặp tránh có id={style_avoid_pair_id}."),
            "er_not_found",
            {"thing_key": "er_thing_avoid"},
        )
    connection.execute("DELETE FROM style_avoid_pair WHERE id = ?", (style_avoid_pair_id,))
    connection.commit()
