"""Quản lý bảng đề xuất chờ duyệt (proposal): liệt kê, nhận và bỏ."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage.save_checkpoint import (
    SaveCheckpointMismatchError,
    get_save_checkpoint,
    upsert_save_checkpoint,
)
from app.world.address_term import (
    _change_address_term_in_tx,
    _create_address_term_in_tx,
    _get_address_term,
)
from app.world.character import (
    _merge_and_validate_core_json,
    _merge_characters_in_tx,
)
from app.world.character_card import load_character_card_schema
from app.world.character_core_version import (
    _next_monotonic_created_at,
    _trim_same_chapter_core_versions,
)
from app.world.character_pair import _create_character_pair_in_tx
from app.world.ledger_change import _insert_ledger_change_in_tx
from app.world.plot_unit import _get_unit_display_title
from app.world.timeline import get_current_story_day

VALID_PROPOSAL_KINDS: frozenset[str] = frozenset(
    {
        "core_change",
        "address_change",
        "address_new",
        "character_new",
        "debt_drop",
        "thread_close",
        "bond_new",
        "core_draft",
        "update_state_bundle",
    }
)

VALID_PROPOSAL_STATUSES: frozenset[str] = frozenset(
    {
        "pending",
        "accepted",
        "dismissed",
    }
)

_ERR_ALREADY_PROCESSED = "Mục này đã được xử lý."
_ERR_ADDRESS_CLOSED = "Xưng hô của cặp này đã đổi, không nhận được mục này."


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _is_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _parse_json_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return {}
    return {}


def _parse_json_str_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [_to_nfc(str(x)) for x in raw if isinstance(x, str)]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [_to_nfc(str(x)) for x in parsed if isinstance(x, str)]
        except json.JSONDecodeError:
            return []
    return []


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


def _build_current_snapshot(
    connection: sqlite3.Connection,
    book_id: int,
    kind: str,
    character_id: int | None,
    payload: dict[str, Any],
    character_core_raw: Any,
    character_tier: str | None = None,
    character_gender: str | None = None,
) -> dict[str, Any] | None:
    if kind == "core_change":
        field = str(payload.get("field") or "")
        core_obj = _parse_json_dict(character_core_raw)
        raw_val = core_obj.get(field)
        val = _to_nfc(raw_val) if isinstance(raw_val, str) else ""
        return {"value": val}

    if kind == "address_change":
        at_id = payload.get("address_term_id")
        if _is_int(at_id):
            return _get_address_term(connection, int(at_id))
        return None

    if kind == "character_new":
        from app.world.name_match import scan_new_character_name

        raw_ids = payload.get("suspected_duplicate_ids") or []
        suspected_ids = sorted(
            {int(x) for x in raw_ids if _is_int(x) and x >= 1}
        )
        suspected_list: list[dict[str, Any]] = []
        if suspected_ids:
            placeholders = ", ".join("?" for _ in suspected_ids)
            rows = connection.execute(
                f"SELECT id, name FROM character "
                f"WHERE id IN ({placeholders}) AND deleted = 0 "
                f"ORDER BY id ASC",
                suspected_ids,
            ).fetchall()
            suspected_list = [
                {"id": int(r["id"]), "name": _to_nfc(str(r["name"]))}
                for r in rows
            ]
        all_chars = [
            {"id": int(r["id"]), "name": str(r["name"]), "deleted": 0}
            for r in connection.execute(
                "SELECT id, name FROM character WHERE book_id = ? AND deleted = 0 ORDER BY id ASC",
                (book_id,),
            ).fetchall()
        ]
        new_name_str = _to_nfc(str(payload.get("name") or "")).strip()
        name_warnings = (
            scan_new_character_name(
                new_name_str,
                all_chars,
                exclude_character_id=character_id,
            )
            if new_name_str
            else []
        )
        return {"suspected": suspected_list, "name_warnings": name_warnings}

    if kind == "bond_new":
        first_cid = payload.get("first_character_id")
        second_cid = payload.get("second_character_id")
        if not (_is_int(first_cid) and _is_int(second_cid)):
            return {
                "first_character_name": None,
                "second_character_name": None,
                "pair_exists": False,
                "existing_pair_id": None,
            }
        first_int, second_int = min(int(first_cid), int(second_cid)), max(int(first_cid), int(second_cid))
        name_rows = connection.execute(
            "SELECT id, name FROM character WHERE id IN (?, ?)",
            (first_int, second_int),
        ).fetchall()
        name_map = {int(r["id"]): _to_nfc(str(r["name"])) for r in name_rows}
        existing_pair = connection.execute(
            "SELECT id FROM character_pair "
            "WHERE book_id = ? AND first_character_id = ? AND second_character_id = ?",
            (book_id, first_int, second_int),
        ).fetchone()
        return {
            "first_character_id": first_int,
            "second_character_id": second_int,
            "first_character_name": name_map.get(first_int),
            "second_character_name": name_map.get(second_int),
            "pair_exists": existing_pair is not None,
            "existing_pair_id": int(existing_pair["id"]) if existing_pair is not None else None,
        }

    if kind == "core_draft":
        tier = str(character_tier or "support")
        core_obj = _parse_json_dict(character_core_raw)
        schema = load_character_card_schema()
        current_fields: dict[str, str] = {}
        field_caps: dict[str, int] = {}
        for fld in schema.get("fields") or []:
            f_tiers = fld.get("tiers") or ()
            if tier not in f_tiers:
                continue
            fkey = str(fld["key"])
            raw_val = core_obj.get(fkey)
            current_fields[fkey] = _to_nfc(raw_val) if isinstance(raw_val, str) else ""
            if character_gender == "female" and "max_chars_female" in fld:
                field_caps[fkey] = int(fld["max_chars_female"][tier])
            else:
                field_caps[fkey] = int(fld["max_chars"][tier])
        return {
            "tier": tier,
            "current_fields": current_fields,
            "field_caps": field_caps,
        }

    return None


def _resolve_listener_name(
    connection: sqlite3.Connection,
    kind: str,
    payload: dict[str, Any],
) -> str | None:
    if kind not in ("address_change", "address_new"):
        return None
    li_cid = payload.get("listener_character_id")
    if not _is_int(li_cid):
        return None
    char_row = connection.execute(
        "SELECT name FROM character WHERE id = ?",
        (int(li_cid),),
    ).fetchone()
    if char_row is None:
        return None
    return _to_nfc(str(char_row["name"]))


def _refresh_plot_unit_title(connection: sqlite3.Connection, payload: dict[str, Any]) -> None:
    """Tên hồi chép trong đề xuất có thể mang số cũ, nên lấy lại theo thứ tự hiện nay."""
    unit_id = payload.get("plot_unit_id")
    title = _get_unit_display_title(connection, int(unit_id)) if _is_int(unit_id) else None
    if title is not None:
        payload["plot_unit_title"] = title


def _row_to_proposal_view(
    connection: sqlite3.Connection,
    row: sqlite3.Row,
) -> dict[str, Any]:
    kind = str(row["kind"])
    raw_char_id = row["character_id"]
    character_id = int(raw_char_id) if raw_char_id is not None else None
    payload = _parse_json_dict(row["payload_json"])
    if kind == "core_draft":
        _refresh_plot_unit_title(connection, payload)
    row_keys = set(row.keys())
    char_tier = str(row["character_tier"]) if "character_tier" in row_keys and row["character_tier"] is not None else None
    char_gender = str(row["character_gender"]) if "character_gender" in row_keys and row["character_gender"] is not None else None
    current = _build_current_snapshot(
        connection,
        int(row["book_id"]),
        kind,
        character_id,
        payload,
        row["character_core_json"],
        character_tier=char_tier,
        character_gender=char_gender,
    )
    listener_name = _resolve_listener_name(connection, kind, payload)
    raw_char_name = row["character_name"]
    character_name = _to_nfc(str(raw_char_name)) if raw_char_name is not None else None
    return {
        "id": int(row["id"]),
        "book_id": int(row["book_id"]),
        "chapter_version_id": int(row["chapter_version_id"]),
        "kind": kind,
        "character_id": character_id,
        "payload_json": payload,
        "status": str(row["status"]),
        "created_at": str(row["created_at"]),
        "character_name": character_name,
        "listener_name": listener_name,
        "current": current,
    }


def _fetch_proposal_with_context(
    connection: sqlite3.Connection,
    proposal_id: int,
) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT p.id, p.book_id, p.chapter_version_id, p.kind, p.character_id, "
        "p.payload_json, p.status, p.created_at, "
        "c.name AS character_name, c.tier AS character_tier, "
        "c.gender AS character_gender, "
        "c.core_json AS character_core_json, "
        "ch.id AS chapter_id, ch.number AS chapter_number, "
        "ch.story_day_start AS story_day_start, ch.story_day_end AS story_day_end "
        "FROM proposal p "
        "JOIN chapter_version cv ON cv.id = p.chapter_version_id "
        "JOIN chapter ch ON ch.id = cv.chapter_id "
        "LEFT JOIN character c ON c.id = p.character_id "
        "WHERE p.id = ?",
        (proposal_id,),
    ).fetchone()


def _proposal_subject_key(
    kind: str,
    character_id: int | None,
    payload: dict[str, Any],
) -> tuple[Any, ...] | None:
    if kind in ("address_change", "address_new"):
        li_cid = payload.get("listener_character_id")
        if character_id is not None and _is_int(li_cid):
            return (kind, int(character_id), int(li_cid))
        return None
    if kind == "bond_new":
        first_cid = payload.get("first_character_id")
        second_cid = payload.get("second_character_id")
        if _is_int(first_cid) and _is_int(second_cid):
            a, b = int(first_cid), int(second_cid)
            return ("bond_new", min(a, b), max(a, b))
        return None
    if kind == "thread_close":
        pt_id = payload.get("plot_thread_id")
        if _is_int(pt_id):
            return ("thread_close", int(pt_id))
        return None
    if kind == "debt_drop":
        fs_id = payload.get("foreshadow_id")
        if _is_int(fs_id):
            return ("debt_drop", int(fs_id))
        return None
    if kind == "core_change":
        field = str(payload.get("field") or "")
        if character_id is not None and field:
            return ("core_change", int(character_id), field)
        return None
    return None


def _list_active_character_ids(connection: sqlite3.Connection) -> set[int]:
    return {int(row[0]) for row in connection.execute("SELECT id FROM character WHERE deleted = 0")}


def _is_about_removed_person(
    kind: str,
    character_id: int | None,
    payload: dict[str, Any],
    active_ids: set[int],
) -> bool:
    """Đề xuất nhắc tới người đã vào thùng rác (hoặc đã xóa hẳn) thì tạm ẩn khi còn chờ, lấy lại người ấy thì hiện lại."""
    if kind == "character_new":
        return False
    people = [
        character_id,
        payload.get("listener_character_id"),
        payload.get("first_character_id"),
        payload.get("second_character_id"),
    ]
    return any(_is_int(person) and person not in active_ids for person in people)


def _latest_proposal_id_by_subject(
    connection: sqlite3.Connection,
    book_id: int,
) -> dict[tuple[Any, ...], int]:
    rows = connection.execute(
        "SELECT p.id, p.kind, p.character_id, p.payload_json "
        "FROM proposal p "
        "JOIN chapter_version cv ON cv.id = p.chapter_version_id "
        "JOIN chapter ch ON ch.id = cv.chapter_id "
        "WHERE p.book_id = ? AND ch.deleted = 0 "
        "ORDER BY ch.number DESC, p.id DESC",
        (book_id,),
    ).fetchall()
    latest: dict[tuple[Any, ...], int] = {}
    for row in rows:
        raw_cid = row["character_id"]
        cid = int(raw_cid) if raw_cid is not None else None
        payload = _parse_json_dict(row["payload_json"])
        skey = _proposal_subject_key(str(row["kind"]), cid, payload)
        if skey is not None and skey not in latest:
            latest[skey] = int(row["id"])
    return latest


def list_proposals(
    connection: sqlite3.Connection,
    chapter_id: int,
    *,
    include_superseded: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê mục Chờ duyệt của mọi phiên bản thuộc chương; pending trước, chỉ giữ mới nhất theo chủ thể."""
    if not _is_int(chapter_id):
        raise ValueError(f"Mã chương không hợp lệ: '{chapter_id}'.")

    chap_row = connection.execute(
        "SELECT id, book_id, deleted FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if chap_row is None or int(chap_row["deleted"]) != 0:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(chap_row["book_id"])
    latest_by_subject = _latest_proposal_id_by_subject(connection, book_id)

    rows = connection.execute(
        "SELECT p.id, p.book_id, p.chapter_version_id, p.kind, p.character_id, "
        "p.payload_json, p.status, p.created_at, "
        "c.name AS character_name, c.tier AS character_tier, "
        "c.gender AS character_gender, c.core_json AS character_core_json "
        "FROM proposal p "
        "JOIN chapter_version cv ON cv.id = p.chapter_version_id "
        "LEFT JOIN character c ON c.id = p.character_id "
        "WHERE cv.chapter_id = ? "
        "ORDER BY CASE p.status "
        "WHEN 'pending' THEN 0 "
        "WHEN 'accepted' THEN 1 "
        "WHEN 'dismissed' THEN 2 "
        "ELSE 3 END ASC, p.id ASC",
        (chapter_id,),
    ).fetchall()
    active_ids = _list_active_character_ids(connection)
    out: list[dict[str, Any]] = []
    for row in rows:
        view = _row_to_proposal_view(connection, row)
        if view["status"] == "pending":
            if _is_about_removed_person(
                view["kind"], view["character_id"], view["payload_json"], active_ids
            ):
                continue
            skey = _proposal_subject_key(
                view["kind"], view["character_id"], view["payload_json"]
            )
            latest_id = latest_by_subject.get(skey) if skey is not None else None
            is_superseded = latest_id is not None and latest_id != view["id"]
            if is_superseded:
                if not include_superseded:
                    continue
                view["superseded"] = True
                view["superseded_by_proposal_id"] = latest_id
        out.append(view)
    return out


def list_book_proposals(
    connection: sqlite3.Connection,
    book_id: int,
    *,
    pending_only: bool = False,
    include_superseded: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê mục Chờ duyệt toàn sách (lọc chỉ giữ mới nhất theo chủ thể cho mục pending)."""
    if not _is_int(book_id):
        raise ValueError(f"Mã sách không hợp lệ: '{book_id}'.")

    latest_by_subject = _latest_proposal_id_by_subject(connection, int(book_id))
    where_status = "AND p.status = 'pending' " if pending_only else ""
    rows = connection.execute(
        "SELECT p.id, p.book_id, p.chapter_version_id, p.kind, p.character_id, "
        "p.payload_json, p.status, p.created_at, "
        "ch.id AS chapter_id, ch.number AS chapter_number, "
        "c.name AS character_name, c.tier AS character_tier, "
        "c.gender AS character_gender, c.core_json AS character_core_json "
        "FROM proposal p "
        "JOIN chapter_version cv ON cv.id = p.chapter_version_id "
        "JOIN chapter ch ON ch.id = cv.chapter_id "
        "LEFT JOIN character c ON c.id = p.character_id "
        f"WHERE p.book_id = ? AND ch.deleted = 0 {where_status}"
        "ORDER BY CASE p.status "
        "WHEN 'pending' THEN 0 "
        "WHEN 'accepted' THEN 1 "
        "WHEN 'dismissed' THEN 2 "
        "ELSE 3 END ASC, ch.number ASC, p.id ASC",
        (int(book_id),),
    ).fetchall()
    active_ids = _list_active_character_ids(connection)
    out: list[dict[str, Any]] = []
    for row in rows:
        view = _row_to_proposal_view(connection, row)
        view["chapter_id"] = int(row["chapter_id"])
        view["chapter_number"] = int(row["chapter_number"])
        if view["status"] == "pending":
            if _is_about_removed_person(
                view["kind"], view["character_id"], view["payload_json"], active_ids
            ):
                continue
            skey = _proposal_subject_key(
                view["kind"], view["character_id"], view["payload_json"]
            )
            latest_id = latest_by_subject.get(skey) if skey is not None else None
            is_superseded = latest_id is not None and latest_id != view["id"]
            if is_superseded:
                if not include_superseded:
                    continue
                view["superseded"] = True
                view["superseded_by_proposal_id"] = latest_id
        out.append(view)
    return out


_BATCH_ACCEPT_KINDS: frozenset[str] = frozenset(
    {
        "core_change",
        "address_change",
        "address_new",
        "bond_new",
        "debt_drop",
        "thread_close",
    }
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _accept_proposal_in_tx(
    connection: sqlite3.Connection,
    proposal_id: int,
    accept: dict[str, Any],
    *,
    accept_batch_id: int | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, int]:
    """Thực thi nhận một mục đề xuất trong giao dịch đang mở (không commit/rollback)."""
    if not _is_int(proposal_id):
        raise ValueError(f"Mã đề xuất không hợp lệ: '{proposal_id}'.")

    row = _fetch_proposal_with_context(connection, proposal_id)
    if row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy đề xuất có id={proposal_id}."),
            "er_not_found",
            {"thing_key": "er_thing_proposal"},
        )
    if str(row["status"]) != "pending":
        raise _tag_error(ValueError(_ERR_ALREADY_PROCESSED), "er_already_handled")

    kind = str(row["kind"])

    if not isinstance(accept, dict):
        raise ValueError("Dữ liệu nhận đề xuất phải là đối tượng.")

    book_id = int(row["book_id"])
    raw_char_id = row["character_id"]
    character_id = int(raw_char_id) if raw_char_id is not None else None
    chapter_version_id = int(row["chapter_version_id"])
    proposal_chapter_id = int(row["chapter_id"])
    proposal_chapter_number = int(row["chapter_number"])
    story_day_start = row["story_day_start"]
    story_day_end = row["story_day_end"]
    raw_tier = row["character_tier"]
    char_tier = str(raw_tier) if raw_tier is not None else ""
    payload = _parse_json_dict(row["payload_json"])
    merge_result: dict[str, Any] | None = None
    bundle_applied: dict[str, Any] | None = None

    if kind in ("core_change", "address_change", "address_new", "character_new", "core_draft"):
        if character_id is None:
            raise ValueError("Đề xuất này thiếu mã nhân vật.")
    if kind == "core_change":
        unknown_keys = set(accept.keys()) - {"value"}
        if unknown_keys:
            raise ValueError(
                f"Trường không hợp lệ khi nhận đổi thẻ lõi: {', '.join(sorted(unknown_keys))}."
            )
        if "value" not in accept or not isinstance(accept["value"], str):
            raise ValueError("Thiếu hoặc sai kiểu giá trị 'value'.")

        field = str(payload.get("field") or "")
        existing_core = _parse_json_dict(row["character_core_json"])
        raw_old_val = existing_core.get(field)
        old_val = _to_nfc(raw_old_val) if isinstance(raw_old_val, str) else ""
        merged_core = _merge_and_validate_core_json(
            existing_core,
            {field: accept["value"]},
            char_tier,
        )
        new_val = merged_core.get(field, "")
        connection.execute(
            "UPDATE character SET core_json = ? WHERE id = ?",
            (json.dumps(merged_core, ensure_ascii=False), character_id),
        )
        _insert_ledger_change_in_tx(
            connection,
            chapter_version_id,
            "character",
            character_id,
            "update",
            {"core_field": field, "value": old_val},
            {"core_field": field, "value": new_val},
            origin="proposal",
            proposal_id=proposal_id,
            accept_batch_id=accept_batch_id,
        )

        eff_day = (
            int(story_day_end)
            if story_day_end is not None
            else get_current_story_day(connection, book_id)
        )
        change_reason = _to_nfc(str(payload.get("change_reason") or "")).strip()
        raw_ev_ids = payload.get("evidence_story_event_ids") or []
        ev_ids = [int(x) for x in raw_ev_ids if _is_int(x) and x >= 1]
        created_at = _next_monotonic_created_at(connection, character_id)

        cur_ccv = connection.execute(
            "INSERT INTO character_core_version ("
            "character_id, field, value, valid_from_day, change_reason, "
            "evidence_story_event_ids, source, confirmed, chapter_version_id, chapter_id, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, 'ai_suggested', 1, ?, ?, ?)",
            (
                character_id,
                field,
                new_val,
                eff_day,
                change_reason,
                json.dumps(ev_ids, ensure_ascii=False),
                chapter_version_id,
                proposal_chapter_id,
                created_at,
            ),
        )
        new_ccv_id = int(cur_ccv.lastrowid)
        ccv_after = _fetch_row_dict(
            connection,
            "SELECT id, character_id, field, value, valid_from_day, change_reason, "
            "evidence_story_event_ids, source, confirmed, chapter_version_id, chapter_id, created_at "
            "FROM character_core_version WHERE id = ?",
            (new_ccv_id,),
        )
        _insert_ledger_change_in_tx(
            connection,
            chapter_version_id,
            "character_core_version",
            new_ccv_id,
            "insert",
            None,
            ccv_after,
            origin="proposal",
            proposal_id=proposal_id,
            accept_batch_id=accept_batch_id,
        )
        _trim_same_chapter_core_versions(
            connection, character_id, field, proposal_chapter_id
        )

    elif kind == "address_change":
        allowed_accept_keys = {"self_term", "listener_term", "change_reason"}
        unknown_keys = set(accept.keys()) - allowed_accept_keys
        if unknown_keys:
            raise ValueError(
                f"Trường không hợp lệ khi nhận đổi xưng hô: {', '.join(sorted(unknown_keys))}."
            )

        at_id = payload.get("address_term_id")
        if not _is_int(at_id):
            raise _tag_error(ValueError(_ERR_ADDRESS_CLOSED), "pd_address_closed")
        existing_at = _get_address_term(connection, int(at_id))
        if existing_at is None or existing_at.get("valid_to_day") is not None:
            raise _tag_error(ValueError(_ERR_ADDRESS_CLOSED), "pd_address_closed")

        eff_day = (
            int(story_day_start)
            if story_day_start is not None
            else get_current_story_day(connection, book_id)
        )
        if eff_day is None:
            eff_day = 1

        new_at_id = _change_address_term_in_tx(
            connection,
            int(at_id),
            {
                "valid_from_day": eff_day,
                "self_term": accept.get("self_term"),
                "listener_term": accept.get("listener_term"),
                "change_reason": accept.get("change_reason"),
                "from_chapter_number": proposal_chapter_number,
            },
        )
        after_closed_at = _get_address_term(connection, int(at_id))
        after_new_at = _get_address_term(connection, new_at_id)
        _insert_ledger_change_in_tx(
            connection,
            chapter_version_id,
            "address_term",
            int(at_id),
            "close",
            existing_at,
            after_closed_at,
            origin="proposal",
            proposal_id=proposal_id,
            accept_batch_id=accept_batch_id,
        )
        _insert_ledger_change_in_tx(
            connection,
            chapter_version_id,
            "address_term",
            new_at_id,
            "insert",
            None,
            after_new_at,
            origin="proposal",
            proposal_id=proposal_id,
            accept_batch_id=accept_batch_id,
        )

    elif kind == "address_new":
        allowed_accept_keys = {"self_term", "listener_term"}
        unknown_keys = set(accept.keys()) - allowed_accept_keys
        if unknown_keys:
            raise ValueError(
                f"Trường không hợp lệ khi nhận xưng hô cặp mới: {', '.join(sorted(unknown_keys))}."
            )

        li_cid = payload.get("listener_character_id")
        if not _is_int(li_cid):
            raise ValueError("Dữ liệu người nghe trong đề xuất không hợp lệ.")

        eff_day = int(story_day_start) if story_day_start is not None else None
        new_at_id = _create_address_term_in_tx(
            connection,
            book_id,
            {
                "speaker_character_id": character_id,
                "listener_character_id": int(li_cid),
                "self_term": accept.get("self_term"),
                "listener_term": accept.get("listener_term"),
                "source": "manual",
                "change_reason": "",
                "valid_from_day": eff_day,
                "from_chapter_number": proposal_chapter_number,
            },
        )
        after_new_at = _get_address_term(connection, new_at_id)
        _insert_ledger_change_in_tx(
            connection,
            chapter_version_id,
            "address_term",
            new_at_id,
            "insert",
            None,
            after_new_at,
            origin="proposal",
            proposal_id=proposal_id,
            accept_batch_id=accept_batch_id,
        )

    elif kind == "character_new":
        allowed_accept_keys = {"merge_into_character_id", "keep_names_as_aliases"}
        unknown_keys = set(accept.keys()) - allowed_accept_keys
        if unknown_keys:
            raise ValueError(
                f"Trường không hợp lệ khi nhận người mới: {', '.join(sorted(unknown_keys))}."
            )
        merge_target = accept.get("merge_into_character_id")
        if "keep_names_as_aliases" in accept and not isinstance(
            accept["keep_names_as_aliases"], bool
        ):
            raise ValueError(
                'Ô "giữ tên cũ làm tên khác" phải là true hoặc false.'
            )
        if merge_target is not None:
            before_aliases: list[str] = []
            if _is_int(merge_target):
                t_row = connection.execute(
                    "SELECT aliases FROM character WHERE id = ?",
                    (int(merge_target),),
                ).fetchone()
                if t_row is not None:
                    before_aliases = _parse_json_str_list(t_row[0])
            keep_aliases = accept.get("keep_names_as_aliases", False)
            merge_result = _merge_characters_in_tx(
                connection,
                character_id=character_id,
                into_character_id=merge_target,
                keep_names_as_aliases=keep_aliases,
            )
            after_aliases = _parse_json_str_list(
                merge_result["character"].get("aliases")
            )
            if after_aliases != before_aliases:
                _insert_ledger_change_in_tx(
                    connection,
                    chapter_version_id,
                    "character",
                    int(merge_target),
                    "update",
                    {"aliases": before_aliases},
                    {"aliases": after_aliases},
                    origin="proposal",
                    proposal_id=proposal_id,
                    accept_batch_id=accept_batch_id,
                )

    elif kind == "debt_drop":
        if accept:
            raise ValueError("Mục bỏ nợ truyện không nhận trường chỉnh sửa.")
        fs_id = payload.get("foreshadow_id")
        if not _is_int(fs_id) or int(fs_id) < 1:
            raise _tag_error(
                ValueError("Nợ truyện này đã đổi trạng thái, không bỏ được nữa."),
                "pd_debt_changed",
            )
        before_fs = _fetch_row_dict(
            connection,
            "SELECT id, book_id, content, status, planted_chapter_number, "
            "resolved_chapter_number, kind, label, weight, holder_character_id, "
            "payoff_plan, key_terms, earliest_chapter_number, after_plot_unit_id, "
            "due_by_chapter_number, remind_every, long_running, nurture_min_plants, "
            "nurture_min_chapters, story_fact_id, source, deleted "
            "FROM foreshadow WHERE id = ? AND book_id = ?",
            (int(fs_id), book_id),
        )
        if (
            before_fs is None
            or int(before_fs["deleted"]) != 0
            or str(before_fs["status"]) not in ("open", "partially")
        ):
            raise _tag_error(
                ValueError("Nợ truyện này đã đổi trạng thái, không bỏ được nữa."),
                "pd_debt_changed",
            )
        connection.execute(
            "UPDATE foreshadow SET status = 'dropped' WHERE id = ?",
            (int(fs_id),),
        )
        after_fs = {**before_fs, "status": "dropped"}
        _insert_ledger_change_in_tx(
            connection,
            chapter_version_id,
            "foreshadow",
            int(fs_id),
            "update",
            before_fs,
            after_fs,
            origin="proposal",
            proposal_id=proposal_id,
            accept_batch_id=accept_batch_id,
        )

    elif kind == "thread_close":
        if accept:
            raise ValueError("Mục đóng tuyến chính không nhận trường chỉnh sửa.")
        pt_id = payload.get("plot_thread_id")
        if not _is_int(pt_id) or int(pt_id) < 1:
            raise _tag_error(
                ValueError("Tuyến này đã đổi trạng thái, không đóng được nữa."),
                "pd_thread_changed",
            )
        before_pt = _fetch_row_dict(
            connection,
            "SELECT id, book_id, parent_id, title, content, status, position, "
            "deleted, deleted_with_parent, question, level, stakes, "
            "opened_chapter_number, closed_chapter_number, "
            "last_progress_chapter_number, source "
            "FROM plot_thread WHERE id = ? AND book_id = ?",
            (int(pt_id), book_id),
        )
        if (
            before_pt is None
            or int(before_pt["deleted"]) != 0
            or str(before_pt["status"]) not in ("planned", "active")
        ):
            raise _tag_error(
                ValueError("Tuyến này đã đổi trạng thái, không đóng được nữa."),
                "pd_thread_changed",
            )
        raw_ch_num = payload.get("chapter_number")
        close_chap = (
            int(raw_ch_num)
            if _is_int(raw_ch_num) and int(raw_ch_num) >= 1
            else proposal_chapter_number
        )
        connection.execute(
            "UPDATE plot_thread "
            "SET status = 'done', closed_chapter_number = ?, last_progress_chapter_number = ? "
            "WHERE id = ?",
            (close_chap, close_chap, int(pt_id)),
        )
        after_pt = {
            **before_pt,
            "status": "done",
            "closed_chapter_number": close_chap,
            "last_progress_chapter_number": close_chap,
        }
        _insert_ledger_change_in_tx(
            connection,
            chapter_version_id,
            "plot_thread",
            int(pt_id),
            "update",
            before_pt,
            after_pt,
            origin="proposal",
            proposal_id=proposal_id,
            accept_batch_id=accept_batch_id,
        )

    elif kind == "bond_new":
        allowed_accept_keys = {"shared_history", "first_to_second", "second_to_first"}
        unknown_keys = set(accept.keys()) - allowed_accept_keys
        if unknown_keys:
            raise ValueError(
                f"Trường không hợp lệ khi nhận thẻ đôi mới: {', '.join(sorted(unknown_keys))}."
            )
        raw_first = payload.get("first_character_id")
        raw_second = payload.get("second_character_id")
        if not (_is_int(raw_first) and _is_int(raw_second)) or int(raw_first) == int(raw_second):
            raise ValueError("Dữ liệu cặp nhân vật trong đề xuất không hợp lệ.")
        first_cid = int(raw_first)
        second_cid = int(raw_second)

        shared_history = (
            accept["shared_history"]
            if "shared_history" in accept
            else payload.get("shared_history", "")
        )
        dir_12 = (
            accept["first_to_second"]
            if "first_to_second" in accept
            else payload.get("first_to_second")
        )
        dir_21 = (
            accept["second_to_first"]
            if "second_to_first" in accept
            else payload.get("second_to_first")
        )
        eff_day = (
            int(story_day_end)
            if story_day_end is not None
            else get_current_story_day(connection, book_id)
        )
        raw_ev_ids = list(payload.get("evidence_story_event_ids") or [])
        if payload.get("story_event_id") is not None:
            raw_ev_ids.append(payload.get("story_event_id"))
        ev_ids = [int(x) for x in raw_ev_ids if _is_int(x) and x >= 1]
        first_ev_id = ev_ids[0] if ev_ids else None

        pair_id, pair_row, relation_changes = _create_character_pair_in_tx(
            connection,
            book_id,
            {
                "first_character_id": first_cid,
                "second_character_id": second_cid,
                "shared_history": shared_history,
                "first_to_second": dir_12,
                "second_to_first": dir_21,
            },
            source="ai_suggested",
            default_day=eff_day,
            chapter_number=proposal_chapter_number,
            from_story_event_id=first_ev_id,
        )
        _insert_ledger_change_in_tx(
            connection,
            chapter_version_id,
            "character_pair",
            pair_id,
            "insert",
            None,
            pair_row,
            origin="proposal",
            proposal_id=proposal_id,
            accept_batch_id=accept_batch_id,
        )
        for rel_chg in relation_changes:
            _insert_ledger_change_in_tx(
                connection,
                chapter_version_id,
                "relation",
                int(rel_chg["target_id"]),
                str(rel_chg["action"]),
                rel_chg["before"],
                rel_chg["after"],
                origin="proposal",
                proposal_id=proposal_id,
                accept_batch_id=accept_batch_id,
            )

    elif kind == "core_draft":
        unknown_keys = set(accept.keys()) - {"fields"}
        if unknown_keys:
            raise ValueError(
                f"Trường không hợp lệ khi nhận hồ sơ soạn sẵn: {', '.join(sorted(unknown_keys))}."
            )
        if "fields" not in accept or not isinstance(accept["fields"], dict):
            raise ValueError("Thiếu hoặc sai kiểu đối tượng 'fields'.")
        if char_tier == "extra":
            char_name = str(row["character_name"] or "Nhân vật này")
            raise _tag_error(
                ValueError("Nhân vật hạng thoáng qua không nhận hồ sơ năm mảng."),
                "pd_core_draft_cameo",
                {"name": char_name},
            )

        existing_core = _parse_json_dict(row["character_core_json"])
        merged_core = _merge_and_validate_core_json(
            existing_core,
            accept["fields"],
            char_tier,
        )
        eff_day = (
            int(story_day_end)
            if story_day_end is not None
            else get_current_story_day(connection, book_id)
        )
        raw_cons_id = payload.get("consolidation_id")
        cons_id = int(raw_cons_id) if _is_int(raw_cons_id) else None
        _refresh_plot_unit_title(connection, payload)
        plot_unit_title = _to_nfc(str(payload.get("plot_unit_title") or "")).strip()
        change_reason = (
            f"Soạn hồ sơ khi gộp {plot_unit_title}"
            if plot_unit_title
            else "Soạn hồ sơ khi gộp hồi"
        )
        schema = load_character_card_schema()
        ordered_keys = [
            str(fld["key"])
            for fld in (schema.get("fields") or [])
            if char_tier in (fld.get("tiers") or ())
        ]
        changed_fields: list[tuple[str, str, str]] = []
        for f_key in ordered_keys:
            raw_old = existing_core.get(f_key)
            old_val = _to_nfc(raw_old).strip() if isinstance(raw_old, str) else ""
            new_val = _to_nfc(str(merged_core.get(f_key) or "")).strip()
            if old_val != new_val:
                changed_fields.append((f_key, old_val, new_val))

        if changed_fields:
            connection.execute(
                "UPDATE character SET core_json = ? WHERE id = ?",
                (json.dumps(merged_core, ensure_ascii=False), character_id),
            )
            for f_key, old_val, new_val in changed_fields:
                before_char_lc: dict[str, Any] = {"core_field": f_key, "value": old_val}
                after_char_lc: dict[str, Any] = {"core_field": f_key, "value": new_val}
                if cons_id is not None:
                    before_char_lc["consolidation_id"] = cons_id
                    after_char_lc["consolidation_id"] = cons_id
                _insert_ledger_change_in_tx(
                    connection,
                    chapter_version_id,
                    "character",
                    character_id,
                    "update",
                    before_char_lc,
                    after_char_lc,
                    origin="proposal",
                    proposal_id=proposal_id,
                    accept_batch_id=accept_batch_id,
                )

                created_at = _next_monotonic_created_at(connection, character_id)
                cur_ccv = connection.execute(
                    "INSERT INTO character_core_version ("
                    "character_id, field, value, valid_from_day, change_reason, "
                    "evidence_story_event_ids, source, confirmed, chapter_version_id, chapter_id, created_at"
                    ") VALUES (?, ?, ?, ?, ?, '[]', 'ai_suggested', 1, ?, ?, ?)",
                    (
                        character_id,
                        f_key,
                        new_val,
                        eff_day,
                        change_reason,
                        chapter_version_id,
                        proposal_chapter_id,
                        created_at,
                    ),
                )
                new_ccv_id = int(cur_ccv.lastrowid)
                ccv_after = _fetch_row_dict(
                    connection,
                    "SELECT id, character_id, field, value, valid_from_day, change_reason, "
                    "evidence_story_event_ids, source, confirmed, chapter_version_id, chapter_id, created_at "
                    "FROM character_core_version WHERE id = ?",
                    (new_ccv_id,),
                )
                assert ccv_after is not None
                if cons_id is not None:
                    ccv_after["consolidation_id"] = cons_id
                _insert_ledger_change_in_tx(
                    connection,
                    chapter_version_id,
                    "character_core_version",
                    new_ccv_id,
                    "insert",
                    None,
                    ccv_after,
                    origin="proposal",
                    proposal_id=proposal_id,
                    accept_batch_id=accept_batch_id,
                )
                _trim_same_chapter_core_versions(
                    connection, character_id, f_key, proposal_chapter_id
                )

    elif kind == "update_state_bundle":
        if accept:
            raise ValueError("Mục áp cả gói cập nhật sổ không nhận trường chỉnh sửa.")
        from app.pipeline.update_state import _apply_checkpoint_bundle_in_tx

        bundle_applied = _apply_checkpoint_bundle_in_tx(
            connection,
            proposal_chapter_id,
            chapter_version_id,
            proposal_id,
        )

    else:
        raise ValueError(f"Loại đề xuất không hợp lệ: '{kind}'.")

    if kind in ("core_change", "bond_new"):
        raw_ev_ids = list(payload.get("evidence_story_event_ids") or [])
        if payload.get("story_event_id") is not None:
            raw_ev_ids.append(payload.get("story_event_id"))
        ev_ids = sorted({int(x) for x in raw_ev_ids if _is_int(x) and x >= 1})
        if ev_ids:
            placeholders = ", ".join("?" for _ in ev_ids)
            connection.execute(
                f"UPDATE story_event SET importance = 3 "
                f"WHERE id IN ({placeholders}) "
                f"AND importance_source = 'derived' "
                f"AND importance <> 3",
                ev_ids,
            )

    connection.execute(
        "UPDATE proposal SET status = 'accepted' WHERE id = ?",
        (proposal_id,),
    )
    return merge_result, bundle_applied, chapter_version_id


def accept_proposal(
    connection: sqlite3.Connection,
    proposal_id: int,
    accept: dict[str, Any],
) -> dict[str, Any]:
    """Nhận một mục đề xuất trong một giao dịch duy nhất và ghi ledger_change."""
    if not _is_int(proposal_id):
        raise ValueError(f"Mã đề xuất không hợp lệ: '{proposal_id}'.")

    row = _fetch_proposal_with_context(connection, proposal_id)
    if row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy đề xuất có id={proposal_id}."),
            "er_not_found",
            {"thing_key": "er_thing_proposal"},
        )
    chapter_version_id = int(row["chapter_version_id"])

    try:
        merge_result, bundle_applied, chapter_version_id = _accept_proposal_in_tx(
            connection,
            proposal_id,
            accept,
            accept_batch_id=None,
        )
        connection.commit()
    except SaveCheckpointMismatchError:
        if connection.in_transaction:
            connection.rollback()
        existing_cp = get_save_checkpoint(connection, chapter_version_id, "update_state")
        if existing_cp is not None:
            upsert_save_checkpoint(
                connection,
                chapter_version_id,
                "update_state",
                existing_cp["text_sha256"],
                "text_mismatch",
                existing_cp["output_json"],
                dropped_json=existing_cp["dropped_json"],
                writing_step_id=existing_cp.get("writing_step_id"),
                applied_at=None,
                commit=True,
            )
        raise
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated_row = _fetch_proposal_with_context(connection, proposal_id)
    assert updated_row is not None
    view = _row_to_proposal_view(connection, updated_row)
    if merge_result is not None:
        view["merge_result"] = merge_result
    if bundle_applied is not None:
        view["bundle_applied"] = bundle_applied
    return view


def _attach_proposal_id_extra(err: BaseException, proposal_id: int) -> None:
    existing = getattr(err, "_error_extra", None)
    extra = dict(existing) if isinstance(existing, dict) else {}
    extra["proposal_id"] = proposal_id
    setattr(err, "_error_extra", extra)


def accept_proposal_batch(
    connection: sqlite3.Connection,
    chapter_id: int,
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Nhận nhiều mục Chờ duyệt của một chương trong một giao dịch duy nhất."""
    if not _is_int(chapter_id) or chapter_id < 1:
        raise ValueError(f"Mã chương không hợp lệ: '{chapter_id}'.")

    chap_row = connection.execute(
        "SELECT id, book_id, deleted FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if chap_row is None or int(chap_row["deleted"]) != 0:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    if not isinstance(items, list) or not items:
        raise ValueError("Danh sách mục nhận cùng lượt phải không rỗng.")

    normalized_items: list[tuple[int, dict[str, Any]]] = []
    seen_ids: set[int] = set()
    for raw in items:
        if not isinstance(raw, dict):
            raise ValueError("Mỗi mục trong lượt nhận phải là đối tượng.")
        pid = raw.get("proposal_id")
        if not _is_int(pid) or int(pid) < 1:
            raise ValueError(f"Mã đề xuất không hợp lệ: '{pid}'.")
        pid_int = int(pid)
        if pid_int in seen_ids:
            err = ValueError(f"Mục đề xuất {pid_int} bị lặp trong lượt nhận.")
            _attach_proposal_id_extra(err, pid_int)
            raise err
        seen_ids.add(pid_int)
        accept_body = raw.get("accept")
        if accept_body is None:
            accept_body = {}
        if not isinstance(accept_body, dict):
            err = ValueError("Dữ liệu nhận đề xuất phải là đối tượng.")
            _attach_proposal_id_extra(err, pid_int)
            raise err
        normalized_items.append((pid_int, accept_body))

    started_tx = False
    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")
        started_tx = True

    try:
        # Kiểm tra toàn bộ mục trước khi tạo accept_batch và áp thay đổi.
        for pid, _ in normalized_items:
            p_row = _fetch_proposal_with_context(connection, pid)
            if p_row is None:
                err = _tag_error(
                    ValueError(f"Không tìm thấy đề xuất có id={pid}."),
                    "er_not_found",
                    {"thing_key": "er_thing_proposal"},
                )
                _attach_proposal_id_extra(err, pid)
                raise err
            if int(p_row["chapter_id"]) != chapter_id:
                err = ValueError("Mục đề xuất không thuộc chương này.")
                _attach_proposal_id_extra(err, pid)
                raise err
            if str(p_row["kind"]) not in _BATCH_ACCEPT_KINDS:
                err = ValueError("Loại đề xuất này phải duyệt riêng, không nhận cùng lượt được.")
                _attach_proposal_id_extra(err, pid)
                raise err
            if str(p_row["status"]) != "pending":
                err = _tag_error(ValueError(_ERR_ALREADY_PROCESSED), "pd_already")
                _attach_proposal_id_extra(err, pid)
                raise err

        created_at = _utc_now_iso()
        cur_batch = connection.execute(
            "INSERT INTO accept_batch (chapter_id, created_at) VALUES (?, ?)",
            (chapter_id, created_at),
        )
        accept_batch_id = int(cur_batch.lastrowid)

        for pid, accept_body in normalized_items:
            try:
                _accept_proposal_in_tx(
                    connection,
                    pid,
                    accept_body,
                    accept_batch_id=accept_batch_id,
                )
            except Exception as err:
                _attach_proposal_id_extra(err, pid)
                raise

        connection.commit()
    except Exception:
        if connection.in_transaction or started_tx:
            connection.rollback()
        raise

    return {
        "accept_batch_id": accept_batch_id,
        "created_at": created_at,
        "proposals": list_proposals(connection, chapter_id=chapter_id),
    }


def dismiss_proposal(
    connection: sqlite3.Connection,
    proposal_id: int,
) -> dict[str, Any]:
    """Đánh dấu một mục đề xuất là dismissed (và chuyển người mới vào thùng rác nếu là character_new)."""
    if not _is_int(proposal_id):
        raise ValueError(f"Mã đề xuất không hợp lệ: '{proposal_id}'.")

    row = _fetch_proposal_with_context(connection, proposal_id)
    if row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy đề xuất có id={proposal_id}."),
            "er_not_found",
            {"thing_key": "er_thing_proposal"},
        )
    if str(row["status"]) != "pending":
        raise _tag_error(ValueError(_ERR_ALREADY_PROCESSED), "er_already_handled")

    try:
        if str(row["kind"]) == "character_new":
            connection.execute(
                "UPDATE character SET deleted = 1 WHERE id = ?",
                (int(row["character_id"]),),
            )
        connection.execute(
            "UPDATE proposal SET status = 'dismissed' WHERE id = ?",
            (proposal_id,),
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated_row = _fetch_proposal_with_context(connection, proposal_id)
    assert updated_row is not None
    return _row_to_proposal_view(connection, updated_row)
