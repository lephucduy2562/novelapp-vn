"""Quản lý bảng xưng hô theo cặp nhân vật, hai chiều, hiệu lực theo ngày truyện (address_term)."""

import json
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book

VALID_ADDRESS_TERM_SOURCES: frozenset[str] = frozenset(
    {
        "manual",
        "ai_suggested",
    }
)

_ALLOWED_CREATE_KEYS: frozenset[str] = frozenset(
    {
        "speaker_character_id",
        "listener_character_id",
        "self_term",
        "listener_term",
        "valid_from_day",
        "valid_to_day",
        "from_chapter_number",
        "to_chapter_number",
        "change_reason",
        "source",
        "self_term_variants",
        "listener_term_variants",
        "usage_note",
    }
)

_ALLOWED_UPDATE_KEYS: frozenset[str] = frozenset(
    {
        "self_term",
        "listener_term",
        "valid_from_day",
        "valid_to_day",
        "from_chapter_number",
        "to_chapter_number",
        "change_reason",
        "self_term_variants",
        "listener_term_variants",
        "usage_note",
    }
)

_ALLOWED_CHANGE_KEYS: frozenset[str] = frozenset(
    {
        "valid_from_day",
        "self_term",
        "listener_term",
        "change_reason",
        "from_chapter_number",
        "self_term_variants",
        "listener_term_variants",
        "usage_note",
    }
)

_MAX_TERM_LENGTH = 30
_MAX_CHANGE_REASON_LENGTH = 200
_MAX_USAGE_NOTE_LENGTH = 400
_MAX_VARIANTS_COUNT = 10


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        data = dict(row)
    else:
        columns = [col[0] for col in cursor.description]
        data = dict(zip(columns, row))
    raw_self_variants = data.get("self_term_variants", "[]")
    if isinstance(raw_self_variants, str):
        data["self_term_variants"] = json.loads(raw_self_variants)
    raw_listener_variants = data.get("listener_term_variants", "[]")
    if isinstance(raw_listener_variants, str):
        data["listener_term_variants"] = json.loads(raw_listener_variants)
    return data


def _get_address_term(
    connection: sqlite3.Connection,
    address_term_id: int,
) -> dict[str, Any] | None:
    cur = connection.execute(
        "SELECT id, book_id, speaker_character_id, listener_character_id, "
        "self_term, listener_term, valid_from_day, valid_to_day, "
        "from_chapter_number, to_chapter_number, change_reason, source, "
        "self_term_variants, listener_term_variants, usage_note "
        "FROM address_term WHERE id = ?",
        (address_term_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def _validate_character_in_book(
    connection: sqlite3.Connection,
    book_id: int,
    raw_character_id: Any,
    label_vi: str,
) -> int:
    if isinstance(raw_character_id, bool) or not isinstance(raw_character_id, int):
        raise ValueError(f"{label_vi} không hợp lệ: '{raw_character_id}'.")
    cur = connection.execute(
        "SELECT book_id, deleted FROM character WHERE id = ?",
        (raw_character_id,),
    )
    row = cur.fetchone()
    if row is None or int(row[0]) != book_id or int(row[1]) != 0:
        raise ValueError(f"{label_vi} không hợp lệ: '{raw_character_id}'.")
    return raw_character_id


def _validate_self_term(value: Any) -> str:
    if not isinstance(value, str):
        raise _tag_error(ValueError("Tự xưng không được để trống."), "xh_self_missing")
    normalized = _to_nfc(value).strip()
    if not normalized:
        raise _tag_error(ValueError("Tự xưng không được để trống."), "xh_self_missing")
    if len(normalized) > _MAX_TERM_LENGTH:
        raise _tag_error(ValueError("Tự xưng tối đa 30 ký tự."), "xh_term_too_long")
    return normalized


def _validate_listener_term(value: Any) -> str:
    if not isinstance(value, str):
        raise _tag_error(ValueError("Cách gọi người kia không được để trống."), "xh_call_missing")
    normalized = _to_nfc(value).strip()
    if not normalized:
        raise _tag_error(ValueError("Cách gọi người kia không được để trống."), "xh_call_missing")
    if len(normalized) > _MAX_TERM_LENGTH:
        raise _tag_error(ValueError("Cách gọi người kia tối đa 30 ký tự."), "xh_term_too_long")
    return normalized


def _validate_source(value: Any) -> str:
    if not isinstance(value, str) or value not in VALID_ADDRESS_TERM_SOURCES:
        raise ValueError(f"Nguồn xưng hô không hợp lệ: '{value}'.")
    return value


def _validate_story_day(value: Any, *, allow_none: bool = True) -> int | None:
    if value is None:
        if allow_none:
            return None
        raise _tag_error(ValueError(f"Ngày truyện không hợp lệ: '{value}'."), "bn_day_invalid")
    if isinstance(value, bool) or not isinstance(value, int):
        raise _tag_error(ValueError(f"Ngày truyện không hợp lệ: '{value}'."), "bn_day_invalid")
    return value


def _validate_chapter_number(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _tag_error(ValueError(f"Số chương không hợp lệ: '{value}'."), "bn_day_invalid")
    return value


def _validate_change_reason(value: Any, *, required: bool = False) -> str:
    if not isinstance(value, str):
        if required:
            raise _tag_error(ValueError("Cần ghi lý do đổi xưng hô."), "xh_change_reason_missing")
        raise _tag_error(ValueError("Lý do đổi tối đa 200 ký tự."), "xh_change_reason_long")
    normalized = _to_nfc(value).strip()
    if required and not normalized:
        raise _tag_error(ValueError("Cần ghi lý do đổi xưng hô."), "xh_change_reason_missing")
    if len(normalized) > _MAX_CHANGE_REASON_LENGTH:
        raise _tag_error(ValueError("Lý do đổi tối đa 200 ký tự."), "xh_change_reason_long")
    return normalized


def _validate_variants(value: Any, *, variant_type: str) -> list[str]:
    """variant_type: 'self' hoặc 'listener'."""
    is_self = variant_type == "self"
    invalid_msg = (
        "Cách xưng khác không hợp lệ."
        if is_self
        else "Cách gọi khác không hợp lệ."
    )
    max_count_msg = (
        "Tối đa 10 cách xưng khác."
        if is_self
        else "Tối đa 10 cách gọi khác."
    )
    max_len_msg = (
        "Mỗi cách xưng khác tối đa 30 ký tự."
        if is_self
        else "Mỗi cách gọi khác tối đa 30 ký tự."
    )

    if not isinstance(value, list):
        raise ValueError(invalid_msg)
    if len(value) > _MAX_VARIANTS_COUNT:
        raise _tag_error(
            ValueError(max_count_msg),
            "xh_alt_self_many" if is_self else "xh_alt_call_many",
        )

    normalized_list: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(invalid_msg)
        norm_item = _to_nfc(item).strip()
        if not norm_item:
            raise ValueError(invalid_msg)
        if len(norm_item) > _MAX_TERM_LENGTH:
            raise _tag_error(ValueError(max_len_msg), "xh_term_too_long")
        normalized_list.append(norm_item)
    return normalized_list


def _check_variants_duplicates(
    primary_term: str,
    variants: list[str],
    *,
    variant_type: str,
) -> None:
    is_self = variant_type == "self"
    seen = {primary_term.casefold()}
    for variant in variants:
        cf = variant.casefold()
        if cf in seen:
            if is_self:
                raise _tag_error(
                    ValueError(f"Cách xưng khác bị trùng: '{variant}'."),
                    "xh_alt_dup",
                    {"term": variant},
                )
            raise _tag_error(
                ValueError(f"Cách gọi khác bị trùng: '{variant}'."),
                "xh_alt_dup",
                {"term": variant},
            )
        seen.add(cf)


def _validate_usage_note(value: Any) -> str:
    if not isinstance(value, str):
        raise _tag_error(ValueError("Ghi chú cách dùng tối đa 400 ký tự."), "xh_note_too_long")
    normalized = _to_nfc(value).strip()
    if len(normalized) > _MAX_USAGE_NOTE_LENGTH:
        raise _tag_error(ValueError("Ghi chú cách dùng tối đa 400 ký tự."), "xh_note_too_long")
    return normalized


def _intervals_overlap(
    from_1: int | None,
    to_1: int | None,
    from_2: int | None,
    to_2: int | None,
) -> bool:
    cond_1 = from_1 is None or to_2 is None or from_1 < to_2
    cond_2 = from_2 is None or to_1 is None or from_2 < to_1
    return cond_1 and cond_2


def _check_no_overlap(
    connection: sqlite3.Connection,
    book_id: int,
    speaker_character_id: int,
    listener_character_id: int,
    valid_from_day: int | None,
    valid_to_day: int | None,
    exclude_id: int | None = None,
) -> None:
    if exclude_id is None:
        cur = connection.execute(
            "SELECT valid_from_day, valid_to_day FROM address_term "
            "WHERE book_id = ? AND speaker_character_id = ? "
            "AND listener_character_id = ?",
            (book_id, speaker_character_id, listener_character_id),
        )
    else:
        cur = connection.execute(
            "SELECT valid_from_day, valid_to_day FROM address_term "
            "WHERE book_id = ? AND speaker_character_id = ? "
            "AND listener_character_id = ? AND id != ?",
            (
                book_id,
                speaker_character_id,
                listener_character_id,
                exclude_id,
            ),
        )
    for row in cur.fetchall():
        other_from = row[0]
        other_to = row[1]
        if _intervals_overlap(valid_from_day, valid_to_day, other_from, other_to):
            sp_row = connection.execute(
                "SELECT name FROM character WHERE id = ?",
                (speaker_character_id,),
            ).fetchone()
            li_row = connection.execute(
                "SELECT name FROM character WHERE id = ?",
                (listener_character_id,),
            ).fetchone()
            sp_name = str(sp_row[0]) if sp_row else "Nhân vật"
            li_name = str(li_row[0]) if li_row else "người kia"
            raise _tag_error(
                ValueError(
                    "Ở thời điểm này trong truyện, chiều này đã có cách xưng hô. "
                    "Muốn đổi cách gọi thì bấm Đổi xưng hô."
                ),
                "xh_overlap",
                {"name": sp_name, "other": li_name},
            )


def _is_effective_at_day(
    valid_from_day: int | None,
    valid_to_day: int | None,
    story_day: int,
) -> bool:
    from_ok = valid_from_day is None or valid_from_day <= story_day
    to_ok = valid_to_day is None or story_day < valid_to_day
    return from_ok and to_ok


def list_address_terms(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi hàng xưng hô của một cuốn sách (kể cả hàng đã đóng)."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    cur = connection.execute(
        "SELECT id, book_id, speaker_character_id, listener_character_id, "
        "self_term, listener_term, valid_from_day, valid_to_day, "
        "from_chapter_number, to_chapter_number, change_reason, source, "
        "self_term_variants, listener_term_variants, usage_note "
        "FROM address_term WHERE book_id = ? "
        "ORDER BY speaker_character_id ASC, listener_character_id ASC, "
        "CASE WHEN valid_from_day IS NULL THEN 0 ELSE 1 END ASC, "
        "valid_from_day ASC, id ASC",
        (book_id,),
    )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def _create_address_term_in_tx(
    connection: sqlite3.Connection,
    book_id: int,
    address_term: dict[str, Any],
) -> int:
    """Phần lõi của create_address_term chạy trong giao dịch do người gọi quản lý."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if not isinstance(address_term, dict):
        raise ValueError("Dữ liệu xưng hô không hợp lệ.")

    for key in address_term:
        if key not in _ALLOWED_CREATE_KEYS:
            raise ValueError(f"Trường không hợp lệ trong xưng hô: '{key}'.")

    speaker_character_id = _validate_character_in_book(
        connection,
        book_id,
        address_term.get("speaker_character_id"),
        "Người nói",
    )
    listener_character_id = _validate_character_in_book(
        connection,
        book_id,
        address_term.get("listener_character_id"),
        "Người nghe",
    )
    if speaker_character_id == listener_character_id:
        raise _tag_error(
            ValueError("Người nói và người nghe phải là hai nhân vật khác nhau."),
            "er_same_person",
        )

    self_term = _validate_self_term(address_term.get("self_term"))
    listener_term = _validate_listener_term(address_term.get("listener_term"))

    self_term_variants = (
        _validate_variants(address_term["self_term_variants"], variant_type="self")
        if "self_term_variants" in address_term
        else []
    )
    listener_term_variants = (
        _validate_variants(address_term["listener_term_variants"], variant_type="listener")
        if "listener_term_variants" in address_term
        else []
    )
    _check_variants_duplicates(self_term, self_term_variants, variant_type="self")
    _check_variants_duplicates(listener_term, listener_term_variants, variant_type="listener")

    usage_note = (
        _validate_usage_note(address_term["usage_note"])
        if "usage_note" in address_term
        else ""
    )

    valid_from_day = _validate_story_day(address_term.get("valid_from_day"))
    valid_to_day = _validate_story_day(address_term.get("valid_to_day"))
    if (
        valid_from_day is not None
        and valid_to_day is not None
        and valid_to_day <= valid_from_day
    ):
        raise _tag_error(ValueError("Ngày kết thúc phải sau ngày bắt đầu."), "w_ctx_day_order")

    from_chapter_number = _validate_chapter_number(
        address_term.get("from_chapter_number")
    )
    to_chapter_number = _validate_chapter_number(
        address_term.get("to_chapter_number")
    )

    raw_reason = (
        address_term["change_reason"] if "change_reason" in address_term else ""
    )
    change_reason = _validate_change_reason(raw_reason, required=False)

    raw_source = address_term["source"] if "source" in address_term else "manual"
    source = _validate_source(raw_source)

    _check_no_overlap(
        connection,
        book_id,
        speaker_character_id,
        listener_character_id,
        valid_from_day,
        valid_to_day,
    )

    cur = connection.execute(
        "INSERT INTO address_term ("
        "book_id, speaker_character_id, listener_character_id, "
        "self_term, listener_term, "
        "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
        "change_reason, source, "
        "self_term_variants, listener_term_variants, usage_note"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            book_id,
            speaker_character_id,
            listener_character_id,
            self_term,
            listener_term,
            valid_from_day,
            valid_to_day,
            from_chapter_number,
            to_chapter_number,
            change_reason,
            source,
            json.dumps(self_term_variants, ensure_ascii=False),
            json.dumps(listener_term_variants, ensure_ascii=False),
            usage_note,
        ),
    )
    return int(cur.lastrowid)


def create_address_term(
    connection: sqlite3.Connection,
    book_id: int,
    address_term: dict[str, Any],
) -> dict[str, Any]:
    """Tạo một hàng xưng hô mới cho cuốn sách."""
    new_id = _create_address_term_in_tx(connection, book_id, address_term)
    connection.commit()

    created = _get_address_term(connection, new_id)
    assert created is not None
    return created


def update_address_term(
    connection: sqlite3.Connection,
    address_term_id: int,
    address_term: dict[str, Any],
    *,
    _commit: bool = True,
) -> dict[str, Any]:
    """Sửa từng phần một hàng xưng hô (dùng để sửa chữ gõ sai)."""
    existing = _get_address_term(connection, address_term_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy xưng hô có id={address_term_id}."),
            "er_not_found",
            {"thing_key": "er_thing_address"},
        )

    if not isinstance(address_term, dict):
        raise ValueError("Dữ liệu xưng hô không hợp lệ.")

    for key in address_term:
        if key not in _ALLOWED_UPDATE_KEYS:
            raise ValueError(f"Trường không hợp lệ trong xưng hô: '{key}'.")

    if not address_term:
        return existing

    updates: dict[str, Any] = {"source": "manual"}

    if "self_term" in address_term:
        effective_self_term = _validate_self_term(address_term["self_term"])
    else:
        effective_self_term = existing["self_term"]

    if "listener_term" in address_term:
        effective_listener_term = _validate_listener_term(
            address_term["listener_term"]
        )
    else:
        effective_listener_term = existing["listener_term"]

    if "self_term_variants" in address_term:
        norm_self_variants = _validate_variants(
            address_term["self_term_variants"], variant_type="self"
        )
        effective_self_variants = norm_self_variants
    else:
        effective_self_variants = existing["self_term_variants"]

    if "listener_term_variants" in address_term:
        norm_listener_variants = _validate_variants(
            address_term["listener_term_variants"], variant_type="listener"
        )
        effective_listener_variants = norm_listener_variants
    else:
        effective_listener_variants = existing["listener_term_variants"]

    _check_variants_duplicates(
        effective_self_term, effective_self_variants, variant_type="self"
    )
    _check_variants_duplicates(
        effective_listener_term, effective_listener_variants, variant_type="listener"
    )

    if "self_term" in address_term:
        updates["self_term"] = effective_self_term
    if "listener_term" in address_term:
        updates["listener_term"] = effective_listener_term
    if "self_term_variants" in address_term:
        updates["self_term_variants"] = json.dumps(
            norm_self_variants, ensure_ascii=False
        )
    if "listener_term_variants" in address_term:
        updates["listener_term_variants"] = json.dumps(
            norm_listener_variants, ensure_ascii=False
        )

    if "usage_note" in address_term:
        updates["usage_note"] = _validate_usage_note(address_term["usage_note"])

    if "valid_from_day" in address_term:
        effective_from = _validate_story_day(address_term["valid_from_day"])
        updates["valid_from_day"] = effective_from
    else:
        effective_from = existing["valid_from_day"]

    if "valid_to_day" in address_term:
        effective_to = _validate_story_day(address_term["valid_to_day"])
        updates["valid_to_day"] = effective_to
    else:
        effective_to = existing["valid_to_day"]

    if (
        effective_from is not None
        and effective_to is not None
        and effective_to <= effective_from
    ):
        raise _tag_error(ValueError("Ngày kết thúc phải sau ngày bắt đầu."), "w_ctx_day_order")

    if "from_chapter_number" in address_term:
        updates["from_chapter_number"] = _validate_chapter_number(
            address_term["from_chapter_number"]
        )

    if "to_chapter_number" in address_term:
        updates["to_chapter_number"] = _validate_chapter_number(
            address_term["to_chapter_number"]
        )

    if "change_reason" in address_term:
        updates["change_reason"] = _validate_change_reason(
            address_term["change_reason"], required=False
        )

    _check_no_overlap(
        connection,
        int(existing["book_id"]),
        int(existing["speaker_character_id"]),
        int(existing["listener_character_id"]),
        effective_from,
        effective_to,
        exclude_id=address_term_id,
    )

    set_clauses: list[str] = []
    params: list[Any] = []
    for col, val in updates.items():
        set_clauses.append(f"{col} = ?")
        params.append(val)
    params.append(address_term_id)

    connection.execute(
        f"UPDATE address_term SET {', '.join(set_clauses)} WHERE id = ?",
        params,
    )
    if _commit:
        connection.commit()

    updated = _get_address_term(connection, address_term_id)
    assert updated is not None
    return updated


def _change_address_term_in_tx(
    connection: sqlite3.Connection,
    address_term_id: int,
    change: dict[str, Any],
) -> int:
    """Phần lõi của change_address_term chạy trong giao dịch do người gọi quản lý."""
    existing = _get_address_term(connection, address_term_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy xưng hô có id={address_term_id}."),
            "er_not_found",
            {"thing_key": "er_thing_address"},
        )

    if not isinstance(change, dict):
        raise ValueError("Dữ liệu xưng hô không hợp lệ.")

    for key in change:
        if key not in _ALLOWED_CHANGE_KEYS:
            raise ValueError(f"Trường không hợp lệ trong xưng hô: '{key}'.")

    if existing["valid_to_day"] is not None:
        raise _tag_error(
            ValueError("Chỉ đổi được xưng hô đang dùng (hàng chưa đóng)."),
            "xh_change_closed",
        )

    new_from_day = _validate_story_day(
        change.get("valid_from_day"), allow_none=False
    )
    assert new_from_day is not None

    old_from_day = existing["valid_from_day"]
    if old_from_day is not None and new_from_day < int(old_from_day):
        raise _tag_error(
            ValueError("Ngày đổi không được trước ngày bắt đầu của xưng hô cũ."),
            "xh_change_too_early",
            {"n": int(old_from_day)},
        )

    self_term = _validate_self_term(change.get("self_term"))
    listener_term = _validate_listener_term(change.get("listener_term"))
    self_term_variants = (
        _validate_variants(change["self_term_variants"], variant_type="self")
        if "self_term_variants" in change
        else []
    )
    listener_term_variants = (
        _validate_variants(change["listener_term_variants"], variant_type="listener")
        if "listener_term_variants" in change
        else []
    )
    _check_variants_duplicates(self_term, self_term_variants, variant_type="self")
    _check_variants_duplicates(listener_term, listener_term_variants, variant_type="listener")

    usage_note = (
        _validate_usage_note(change["usage_note"])
        if "usage_note" in change
        else ""
    )
    change_reason = _validate_change_reason(
        change.get("change_reason"), required=True
    )
    from_chapter_number = _validate_chapter_number(
        change.get("from_chapter_number")
    )

    book_id = int(existing["book_id"])
    speaker_character_id = int(existing["speaker_character_id"])
    listener_character_id = int(existing["listener_character_id"])

    connection.execute(
        "UPDATE address_term SET valid_to_day = ?, to_chapter_number = ? WHERE id = ?",
        (new_from_day, from_chapter_number, address_term_id),
    )
    cur = connection.execute(
        "INSERT INTO address_term ("
        "book_id, speaker_character_id, listener_character_id, "
        "self_term, listener_term, "
        "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
        "change_reason, source, "
        "self_term_variants, listener_term_variants, usage_note"
        ") VALUES (?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?, 'manual', ?, ?, ?)",
        (
            book_id,
            speaker_character_id,
            listener_character_id,
            self_term,
            listener_term,
            new_from_day,
            from_chapter_number,
            change_reason,
            json.dumps(self_term_variants, ensure_ascii=False),
            json.dumps(listener_term_variants, ensure_ascii=False),
            usage_note,
        ),
    )
    return int(cur.lastrowid)


def change_address_term(
    connection: sqlite3.Connection,
    address_term_id: int,
    change: dict[str, Any],
) -> dict[str, Any]:
    """Đổi xưng hô: đóng hàng cũ ở ngày đổi và mở hàng mới kèm lý do."""
    try:
        new_id = _change_address_term_in_tx(connection, address_term_id, change)
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    created = _get_address_term(connection, new_id)
    assert created is not None
    return created


def purge_address_term(
    connection: sqlite3.Connection,
    address_term_id: int,
    *,
    _commit: bool = True,
) -> None:
    """Xóa hẳn một hàng xưng hô; nếu là hàng đang mở vừa đổi thì mở lại hàng liền trước."""
    existing = _get_address_term(connection, address_term_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy xưng hô có id={address_term_id}."),
            "er_not_found",
            {"thing_key": "er_thing_address"},
        )

    try:
        connection.execute(
            "DELETE FROM address_term WHERE id = ?",
            (address_term_id,),
        )
        if (
            existing["valid_to_day"] is None
            and existing["valid_from_day"] is not None
        ):
            connection.execute(
                "UPDATE address_term "
                "SET valid_to_day = NULL, to_chapter_number = NULL "
                "WHERE book_id = ? AND speaker_character_id = ? "
                "AND listener_character_id = ? AND valid_to_day = ?",
                (
                    existing["book_id"],
                    existing["speaker_character_id"],
                    existing["listener_character_id"],
                    existing["valid_from_day"],
                ),
            )
        if _commit:
            connection.commit()
    except Exception:
        if _commit and connection.in_transaction:
            connection.rollback()
        raise


# Gói ngữ cảnh gọi hàm này với ngày truyện của cảnh và nhân vật có mặt; hồi tưởng tự lấy xưng hô cũ.
def address_terms_at(
    connection: sqlite3.Connection,
    book_id: int,
    story_day: int | None = None,
    character_ids: list[int] | None = None,
) -> list[dict[str, Any]]:
    """Lấy các hàng xưng hô có hiệu lực ở một ngày truyện (hoặc đang mở nếu story_day=None)."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if story_day is not None:
        _validate_story_day(story_day, allow_none=False)

    if character_ids is not None and len(character_ids) == 0:
        return []

    char_set = set(character_ids) if character_ids is not None else None

    cur = connection.execute(
        "SELECT at.id, at.book_id, at.speaker_character_id, at.listener_character_id, "
        "at.self_term, at.listener_term, "
        "at.valid_from_day, at.valid_to_day, "
        "at.from_chapter_number, at.to_chapter_number, "
        "at.change_reason, at.source, "
        "at.self_term_variants, at.listener_term_variants, at.usage_note "
        "FROM address_term at "
        "JOIN character sp ON sp.id = at.speaker_character_id "
        "JOIN character li ON li.id = at.listener_character_id "
        "WHERE at.book_id = ? AND sp.deleted = 0 AND li.deleted = 0 "
        "ORDER BY at.speaker_character_id ASC, at.listener_character_id ASC, "
        "CASE WHEN at.valid_from_day IS NULL THEN 0 ELSE 1 END ASC, "
        "at.valid_from_day ASC, at.id ASC",
        (book_id,),
    )
    results: list[dict[str, Any]] = []
    for row in cur.fetchall():
        item = _row_to_dict(cur, row)
        if char_set is not None:
            if (
                item["speaker_character_id"] not in char_set
                or item["listener_character_id"] not in char_set
            ):
                continue
        if story_day is None:
            if item["valid_to_day"] is not None:
                continue
        else:
            if not _is_effective_at_day(
                item["valid_from_day"], item["valid_to_day"], story_day
            ):
                continue
        results.append(item)
    return results
