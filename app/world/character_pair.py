"""Quản lý thẻ đôi quan hệ theo cặp nhân vật (character_pair)."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage.library import get_book
from app.world.address_term import list_address_terms
from app.world.relation import (
    _SELECT_COLUMNS as _RELATION_SELECT_COLUMNS,
    _validate_source as _validate_relation_source,
    list_relations,
)
from app.world.timeline import get_current_story_day

_ALLOWED_CREATE_KEYS: frozenset[str] = frozenset(
    {
        "first_character_id",
        "second_character_id",
        "shared_history",
        "first_to_second",
        "second_to_first",
    }
)

_ALLOWED_UPDATE_KEYS: frozenset[str] = frozenset(
    {
        "shared_history",
        "first_to_second",
        "second_to_first",
    }
)

_ALLOWED_DIRECTION_KEYS: frozenset[str] = frozenset(
    {
        "bond_role",
        "note",
        "valid_from_day",
    }
)

_VALID_PAIR_SOURCES: frozenset[str] = frozenset({"manual", "ai_suggested"})

_SELECT_PAIR_COLUMNS = (
    "id, book_id, first_character_id, second_character_id, "
    "shared_history, source, created_at, updated_at"
)


def _fetch_row_dict(
    connection: sqlite3.Connection,
    sql: str,
    params: tuple[Any, ...],
) -> dict[str, Any] | None:
    cur = connection.execute(sql, params)
    row = cur.fetchone()
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cur.description]
    return dict(zip(columns, row))


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ensure_book_exists(connection: sqlite3.Connection, book_id: int) -> None:
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )


def _validate_character_id(
    connection: sqlite3.Connection,
    book_id: int,
    raw_id: Any,
    label_vi: str,
) -> int:
    if isinstance(raw_id, bool) or not isinstance(raw_id, int):
        raise ValueError(f"{label_vi} không hợp lệ: '{raw_id}'.")
    row = connection.execute(
        "SELECT book_id, deleted FROM character WHERE id = ?",
        (raw_id,),
    ).fetchone()
    if row is None or int(row[0]) != book_id or int(row[1]) != 0:
        raise ValueError(f"{label_vi} không hợp lệ: '{raw_id}'.")
    return int(raw_id)


def _validate_text(value: Any, field_name: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"Trường '{field_name}' phải là chuỗi.")
    return _to_nfc(value).strip()


def _validate_optional_day(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise _tag_error(ValueError(f"Ngày truyện không hợp lệ: '{value}'."), "bn_day_invalid")
    return value


def _validate_direction_payload(
    raw_dir: Any,
    direction_name: str,
) -> dict[str, Any]:
    if raw_dir is None:
        return {}
    if not isinstance(raw_dir, dict):
        raise ValueError(f"Trường '{direction_name}' phải là đối tượng.")
    for key in raw_dir:
        if key not in _ALLOWED_DIRECTION_KEYS:
            raise ValueError(
                f"Trường không hợp lệ trong '{direction_name}': '{key}'."
            )
    parsed: dict[str, Any] = {}
    if "bond_role" in raw_dir:
        parsed["bond_role"] = _validate_text(
            raw_dir["bond_role"], f"{direction_name}.bond_role"
        )
    if "note" in raw_dir:
        parsed["note"] = _validate_text(raw_dir["note"], f"{direction_name}.note")
    if "valid_from_day" in raw_dir:
        parsed["valid_from_day"] = _validate_optional_day(raw_dir["valid_from_day"])
    return parsed


def _latest_chapter_number(
    connection: sqlite3.Connection,
    book_id: int,
) -> int | None:
    row = connection.execute(
        "SELECT MAX(number) FROM chapter WHERE book_id = ? AND deleted = 0",
        (book_id,),
    ).fetchone()
    if row is None or row[0] is None:
        return None
    num = int(row[0])
    return num if num >= 1 else None


def _insert_relation_in_tx(
    connection: sqlite3.Connection,
    book_id: int,
    from_character_id: int,
    to_character_id: int,
    bond_role: str,
    note: str,
    valid_from_day: int | None,
    from_chapter_number: int | None,
    from_story_event_id: int | None,
    source: str,
    created_at: str,
) -> dict[str, Any]:
    validated_source = _validate_relation_source(source)
    cur = connection.execute(
        "INSERT INTO relation ("
        "book_id, from_character_id, to_character_id, bond_role, note, "
        "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
        "from_story_event_id, source, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?, ?, ?)",
        (
            book_id,
            from_character_id,
            to_character_id,
            bond_role,
            note,
            valid_from_day,
            from_chapter_number,
            from_story_event_id,
            validated_source,
            created_at,
        ),
    )
    new_id = int(cur.lastrowid)
    created = _fetch_row_dict(
        connection,
        f"SELECT {_RELATION_SELECT_COLUMNS} FROM relation WHERE id = ?",
        (new_id,),
    )
    assert created is not None
    return created


def _close_relation_in_tx(
    connection: sqlite3.Connection,
    relation_id: int,
    to_chapter_number: int,
    valid_to_day: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    before_row = _fetch_row_dict(
        connection,
        f"SELECT {_RELATION_SELECT_COLUMNS} FROM relation WHERE id = ?",
        (relation_id,),
    )
    if before_row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy quan hệ có id={relation_id}."),
            "er_not_found",
            {"thing_key": "er_thing_relation"},
        )
    if before_row["to_chapter_number"] is not None or before_row["valid_to_day"] is not None:
        raise _tag_error(
            ValueError("Quan hệ này đã đóng, không đóng lại được nữa."),
            "er_already_closed",
            {"thing": "quan hệ này"},
        )
    if isinstance(to_chapter_number, bool) or not isinstance(to_chapter_number, int) or to_chapter_number < 1:
        raise ValueError("Số chương đóng (to_chapter_number) phải là số nguyên >= 1.")
    norm_to_day = _validate_optional_day(valid_to_day)

    if norm_to_day is not None:
        connection.execute(
            "UPDATE relation SET to_chapter_number = ?, valid_to_day = ? WHERE id = ?",
            (to_chapter_number, norm_to_day, relation_id),
        )
    else:
        connection.execute(
            "UPDATE relation SET to_chapter_number = ? WHERE id = ?",
            (to_chapter_number, relation_id),
        )
    after_row = _fetch_row_dict(
        connection,
        f"SELECT {_RELATION_SELECT_COLUMNS} FROM relation WHERE id = ?",
        (relation_id,),
    )
    assert after_row is not None
    return before_row, after_row


def _sync_direction_relation_in_tx(
    connection: sqlite3.Connection,
    book_id: int,
    from_character_id: int,
    to_character_id: int,
    direction_data: dict[str, Any],
    default_day: int | None,
    max_chapter: int | None,
    *,
    source: str = "manual",
    from_story_event_id: int | None = None,
    now_iso: str | None = None,
) -> list[dict[str, Any]]:
    """Đồng bộ quan hệ một chiều trong giao dịch hiện có; trả danh sách thay đổi đã thực hiện."""
    if not direction_data:
        return []

    timestamp = now_iso or _utc_now_iso()
    open_rows = [
        r
        for r in list_relations(
            connection,
            book_id,
            from_character_id=from_character_id,
            to_character_id=to_character_id,
            open_only=True,
        )
    ]
    current_open = open_rows[-1] if open_rows else None
    changes: list[dict[str, Any]] = []

    if current_open is None:
        new_bond_role = direction_data.get("bond_role", "")
        new_note = direction_data.get("note", "")
        if not new_bond_role and not new_note:
            return []
        eff_day = direction_data.get("valid_from_day")
        if eff_day is None:
            eff_day = default_day
        after_rel = _insert_relation_in_tx(
            connection,
            book_id,
            from_character_id,
            to_character_id,
            new_bond_role,
            new_note,
            eff_day,
            max_chapter,
            from_story_event_id,
            source,
            timestamp,
        )
        changes.append(
            {
                "action": "insert",
                "target_id": int(after_rel["id"]),
                "before": None,
                "after": after_rel,
            }
        )
        return changes

    new_bond_role = (
        direction_data["bond_role"]
        if "bond_role" in direction_data
        else str(current_open["bond_role"])
    )
    new_note = (
        direction_data["note"]
        if "note" in direction_data
        else str(current_open["note"])
    )
    old_bond_role = str(current_open["bond_role"])
    old_note = str(current_open["note"])

    if new_note == old_note:
        if new_bond_role != old_bond_role:
            before_rel = _fetch_row_dict(
                connection,
                f"SELECT {_RELATION_SELECT_COLUMNS} FROM relation WHERE id = ?",
                (int(current_open["id"]),),
            )
            connection.execute(
                "UPDATE relation SET bond_role = ? WHERE id = ?",
                (new_bond_role, int(current_open["id"])),
            )
            after_rel = _fetch_row_dict(
                connection,
                f"SELECT {_RELATION_SELECT_COLUMNS} FROM relation WHERE id = ?",
                (int(current_open["id"]),),
            )
            if before_rel is not None and after_rel is not None:
                changes.append(
                    {
                        "action": "update",
                        "target_id": int(after_rel["id"]),
                        "before": before_rel,
                        "after": after_rel,
                    }
                )
        return changes

    eff_day = direction_data.get("valid_from_day")
    if eff_day is None:
        eff_day = default_day
    if eff_day is not None:
        for row in open_rows:
            open_start = row["valid_from_day"]
            if open_start is not None and eff_day < int(open_start):
                raise _tag_error(
                    ValueError(
                        f"Ngày bắt đầu ({eff_day}) không được sớm hơn ngày bắt đầu của thái độ đang mở ({int(open_start)})."
                    ),
                    "pair_day_before_open",
                    {"d": int(open_start)},
                )
    close_chap = max_chapter if max_chapter is not None else 1

    for row in open_rows:
        before_rel, after_closed = _close_relation_in_tx(
            connection,
            int(row["id"]),
            to_chapter_number=close_chap,
            valid_to_day=eff_day,
        )
        changes.append(
            {
                "action": "close",
                "target_id": int(row["id"]),
                "before": before_rel,
                "after": after_closed,
            }
        )
    after_rel = _insert_relation_in_tx(
        connection,
        book_id,
        from_character_id,
        to_character_id,
        new_bond_role,
        new_note,
        eff_day,
        max_chapter,
        from_story_event_id,
        source,
        timestamp,
    )
    changes.append(
        {
            "action": "insert",
            "target_id": int(after_rel["id"]),
            "before": None,
            "after": after_rel,
        }
    )
    return changes


def _build_direction_view(
    from_id: int,
    to_id: int,
    relations_by_dir: dict[tuple[int, int], list[dict[str, Any]]],
    addresses_by_dir: dict[tuple[int, int], list[dict[str, Any]]],
) -> dict[str, Any]:
    rels = relations_by_dir.get((from_id, to_id), [])
    open_rels = [
        r
        for r in rels
        if r["to_chapter_number"] is None and r["valid_to_day"] is None
    ]
    current_rel = open_rels[-1] if open_rels else None
    closed_rels = sorted(
        (
            r
            for r in rels
            if r["to_chapter_number"] is not None or r["valid_to_day"] is not None
        ),
        key=lambda r: int(r["id"]),
        reverse=True,
    )

    ats = addresses_by_dir.get((from_id, to_id), [])
    open_ats = [a for a in ats if a["valid_to_day"] is None]
    current_at = open_ats[-1] if open_ats else None
    closed_ats = sorted(
        (a for a in ats if a["valid_to_day"] is not None),
        key=lambda a: int(a["id"]),
        reverse=True,
    )

    return {
        "from_character_id": from_id,
        "to_character_id": to_id,
        "relation_id": int(current_rel["id"]) if current_rel else None,
        "bond_role": str(current_rel["bond_role"]) if current_rel else "",
        "note": str(current_rel["note"]) if current_rel else "",
        "valid_from_day": current_rel["valid_from_day"] if current_rel else None,
        "history": closed_rels,
        "address_term": current_at,
        "address_history": closed_ats,
    }


def _enrich_pairs(
    connection: sqlite3.Connection,
    book_id: int,
    pair_rows: list[tuple[Any, ...]],
) -> list[dict[str, Any]]:
    if not pair_rows:
        return []

    char_rows = connection.execute(
        "SELECT id, name, tier, deleted FROM character WHERE book_id = ?",
        (book_id,),
    ).fetchall()
    char_info = {
        int(r[0]): {
            "name": _to_nfc(str(r[1])).strip(),
            "tier": str(r[2]),
            "deleted": int(r[3]),
        }
        for r in char_rows
    }

    all_rels = list_relations(connection, book_id, open_only=False)
    rels_by_dir: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for rel in all_rels:
        key = (int(rel["from_character_id"]), int(rel["to_character_id"]))
        rels_by_dir.setdefault(key, []).append(rel)

    all_ats = list_address_terms(connection, book_id)
    ats_by_dir: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for at in all_ats:
        key = (int(at["speaker_character_id"]), int(at["listener_character_id"]))
        ats_by_dir.setdefault(key, []).append(at)

    results: list[dict[str, Any]] = []
    for row in pair_rows:
        pair_id = int(row[0])
        first_id = int(row[2])
        second_id = int(row[3])
        c1 = char_info.get(first_id, {"name": "", "tier": "support", "deleted": 1})
        c2 = char_info.get(second_id, {"name": "", "tier": "support", "deleted": 1})
        if c1["deleted"] != 0 or c2["deleted"] != 0:
            continue
        results.append(
            {
                "id": pair_id,
                "book_id": int(row[1]),
                "first_character_id": first_id,
                "second_character_id": second_id,
                "first_character_name": c1["name"],
                "second_character_name": c2["name"],
                "first_character_tier": c1["tier"],
                "second_character_tier": c2["tier"],
                "shared_history": str(row[4]),
                "source": str(row[5]),
                "created_at": str(row[6]),
                "updated_at": str(row[7]),
                "first_to_second": _build_direction_view(
                    first_id, second_id, rels_by_dir, ats_by_dir
                ),
                "second_to_first": _build_direction_view(
                    second_id, first_id, rels_by_dir, ats_by_dir
                ),
            }
        )
    return results


def list_character_pairs(
    connection: sqlite3.Connection,
    book_id: int,
    character_id: int | None = None,
) -> list[dict[str, Any]]:
    """Liệt kê thẻ đôi của một sách (tùy chọn lọc theo một nhân vật)."""
    _ensure_book_exists(connection, book_id)
    if character_id is not None:
        if isinstance(character_id, bool) or not isinstance(character_id, int):
            raise ValueError(f"Mã nhân vật không hợp lệ: '{character_id}'.")
        rows = connection.execute(
            f"SELECT {_SELECT_PAIR_COLUMNS} FROM character_pair "
            "WHERE book_id = ? AND (first_character_id = ? OR second_character_id = ?) "
            "ORDER BY id ASC",
            (book_id, character_id, character_id),
        ).fetchall()
    else:
        rows = connection.execute(
            f"SELECT {_SELECT_PAIR_COLUMNS} FROM character_pair "
            "WHERE book_id = ? ORDER BY id ASC",
            (book_id,),
        ).fetchall()
    return _enrich_pairs(connection, book_id, rows)


def get_character_pair(
    connection: sqlite3.Connection,
    character_pair_id: int,
) -> dict[str, Any] | None:
    """Lấy một thẻ đôi theo id kèm quan hệ và xưng hô hai chiều; trả None nếu không có."""
    if isinstance(character_pair_id, bool) or not isinstance(character_pair_id, int):
        raise ValueError(f"Mã thẻ đôi không hợp lệ: '{character_pair_id}'.")
    row = connection.execute(
        f"SELECT {_SELECT_PAIR_COLUMNS} FROM character_pair WHERE id = ?",
        (character_pair_id,),
    ).fetchone()
    if row is None:
        return None
    enriched = _enrich_pairs(connection, int(row[1]), [row])
    if not enriched:
        return None
    return enriched[0]


def _create_character_pair_in_tx(
    connection: sqlite3.Connection,
    book_id: int,
    pair: dict[str, Any],
    *,
    source: str = "manual",
    default_day: int | None = None,
    chapter_number: int | None = None,
    from_story_event_id: int | None = None,
) -> tuple[int, dict[str, Any], list[dict[str, Any]]]:
    """Phần lõi tạo thẻ đôi + hai chiều relation trong một giao dịch (không tự commit)."""
    _ensure_book_exists(connection, book_id)
    if source not in _VALID_PAIR_SOURCES:
        raise ValueError(f"Nguồn thẻ đôi không hợp lệ: '{source}'.")
    if not isinstance(pair, dict):
        raise ValueError("Dữ liệu thẻ đôi phải là đối tượng.")
    for key in pair:
        if key not in _ALLOWED_CREATE_KEYS:
            raise ValueError(f"Trường không hợp lệ trong thẻ đôi: '{key}'.")

    raw_first = _validate_character_id(
        connection, book_id, pair.get("first_character_id"), "Người thứ nhất"
    )
    raw_second = _validate_character_id(
        connection, book_id, pair.get("second_character_id"), "Người thứ hai"
    )
    if raw_first == raw_second:
        raise _tag_error(ValueError("Hãy chọn hai nhân vật khác nhau."), "er_same_person")

    shared_history = _validate_text(pair.get("shared_history", ""), "shared_history")
    dir_ab = _validate_direction_payload(pair.get("first_to_second"), "first_to_second")
    dir_ba = _validate_direction_payload(pair.get("second_to_first"), "second_to_first")

    if raw_first < raw_second:
        norm_first, norm_second = raw_first, raw_second
        norm_12, norm_21 = dir_ab, dir_ba
    else:
        norm_first, norm_second = raw_second, raw_first
        norm_12, norm_21 = dir_ba, dir_ab

    existing = connection.execute(
        "SELECT id FROM character_pair "
        "WHERE book_id = ? AND first_character_id = ? AND second_character_id = ?",
        (book_id, norm_first, norm_second),
    ).fetchone()
    if existing is not None:
        raise _tag_error(ValueError("Cặp nhân vật này đã có thẻ đôi."), "pair_exists")

    now_iso = _utc_now_iso()
    cur = connection.execute(
        "INSERT INTO character_pair ("
        "book_id, first_character_id, second_character_id, "
        "shared_history, source, created_at, updated_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?)",
        (book_id, norm_first, norm_second, shared_history, source, now_iso, now_iso),
    )
    pair_id = int(cur.lastrowid)
    pair_row = _fetch_row_dict(
        connection,
        f"SELECT {_SELECT_PAIR_COLUMNS} FROM character_pair WHERE id = ?",
        (pair_id,),
    )
    assert pair_row is not None

    eff_day = default_day if default_day is not None else get_current_story_day(connection, book_id)
    eff_chapter = chapter_number if chapter_number is not None else _latest_chapter_number(connection, book_id)
    relation_source = "ai_suggested" if source == "ai_suggested" else "manual"
    relation_changes: list[dict[str, Any]] = []
    relation_changes.extend(
        _sync_direction_relation_in_tx(
            connection,
            book_id,
            norm_first,
            norm_second,
            norm_12,
            eff_day,
            eff_chapter,
            source=relation_source,
            from_story_event_id=from_story_event_id,
            now_iso=now_iso,
        )
    )
    relation_changes.extend(
        _sync_direction_relation_in_tx(
            connection,
            book_id,
            norm_second,
            norm_first,
            norm_21,
            eff_day,
            eff_chapter,
            source=relation_source,
            from_story_event_id=from_story_event_id,
            now_iso=now_iso,
        )
    )
    return pair_id, pair_row, relation_changes


def create_character_pair(
    connection: sqlite3.Connection,
    book_id: int,
    pair: dict[str, Any],
) -> dict[str, Any]:
    """Tạo một thẻ đôi mới cho cặp nhân vật (tự chuẩn hóa first < second) trong một giao dịch."""
    own_tx = not connection.in_transaction
    if own_tx:
        connection.execute("BEGIN")
    else:
        connection.execute("SAVEPOINT sp_character_pair")
    try:
        pair_id, _, _ = _create_character_pair_in_tx(connection, book_id, pair)
        if own_tx:
            connection.commit()
        else:
            connection.execute("RELEASE SAVEPOINT sp_character_pair")
    except Exception:
        if own_tx:
            if connection.in_transaction:
                connection.rollback()
        else:
            connection.execute("ROLLBACK TO SAVEPOINT sp_character_pair")
            connection.execute("RELEASE SAVEPOINT sp_character_pair")
        raise

    created = get_character_pair(connection, pair_id)
    assert created is not None
    return created


def update_character_pair(
    connection: sqlite3.Connection,
    character_pair_id: int,
    pair: dict[str, Any],
) -> dict[str, Any]:
    """Cập nhật lịch sử chung, vai vế và thái độ hai chiều của thẻ đôi trong một giao dịch."""
    if isinstance(character_pair_id, bool) or not isinstance(character_pair_id, int):
        raise ValueError(f"Mã thẻ đôi không hợp lệ: '{character_pair_id}'.")
    row = connection.execute(
        f"SELECT {_SELECT_PAIR_COLUMNS} FROM character_pair WHERE id = ?",
        (character_pair_id,),
    ).fetchone()
    if row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy thẻ đôi có id={character_pair_id}."),
            "er_not_found",
            {"thing_key": "er_thing_pair"},
        )

    if not isinstance(pair, dict):
        raise ValueError("Dữ liệu thẻ đôi phải là đối tượng.")
    for key in pair:
        if key not in _ALLOWED_UPDATE_KEYS:
            raise ValueError(f"Trường không hợp lệ trong thẻ đôi: '{key}'.")

    book_id = int(row[1])
    first_id = int(row[2])
    second_id = int(row[3])
    shared_history = (
        _validate_text(pair["shared_history"], "shared_history")
        if "shared_history" in pair
        else str(row[4])
    )
    dir_12 = _validate_direction_payload(pair.get("first_to_second"), "first_to_second")
    dir_21 = _validate_direction_payload(pair.get("second_to_first"), "second_to_first")

    now_iso = _utc_now_iso()
    default_day = get_current_story_day(connection, book_id)
    max_chapter = _latest_chapter_number(connection, book_id)
    own_tx = not connection.in_transaction
    if own_tx:
        connection.execute("BEGIN")
    else:
        connection.execute("SAVEPOINT sp_character_pair")
    try:
        connection.execute(
            "UPDATE character_pair SET shared_history = ?, updated_at = ? WHERE id = ?",
            (shared_history, now_iso, character_pair_id),
        )
        _sync_direction_relation_in_tx(
            connection,
            book_id,
            first_id,
            second_id,
            dir_12,
            default_day,
            max_chapter,
            now_iso=now_iso,
        )
        _sync_direction_relation_in_tx(
            connection,
            book_id,
            second_id,
            first_id,
            dir_21,
            default_day,
            max_chapter,
            now_iso=now_iso,
        )
        if own_tx:
            connection.commit()
        else:
            connection.execute("RELEASE SAVEPOINT sp_character_pair")
    except Exception:
        if own_tx:
            if connection.in_transaction:
                connection.rollback()
        else:
            connection.execute("ROLLBACK TO SAVEPOINT sp_character_pair")
            connection.execute("RELEASE SAVEPOINT sp_character_pair")
        raise

    updated = get_character_pair(connection, character_pair_id)
    assert updated is not None
    return updated


def delete_character_pair(
    connection: sqlite3.Connection,
    character_pair_id: int,
) -> None:
    """Bỏ thẻ đôi (chỉ xóa hàng character_pair, giữ nguyên relation và address_term)."""
    if isinstance(character_pair_id, bool) or not isinstance(character_pair_id, int):
        raise ValueError(f"Mã thẻ đôi không hợp lệ: '{character_pair_id}'.")
    existing = connection.execute(
        "SELECT id FROM character_pair WHERE id = ?",
        (character_pair_id,),
    ).fetchone()
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy thẻ đôi có id={character_pair_id}."),
            "er_not_found",
            {"thing_key": "er_thing_pair"},
        )
    connection.execute("DELETE FROM character_pair WHERE id = ?", (character_pair_id,))
    connection.commit()
