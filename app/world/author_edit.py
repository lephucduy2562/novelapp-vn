"""Lưu các thay đổi do tác giả thực hiện trong chính giao dịch đang sửa."""

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any


from app.api import _tag_error
from app.storage import get_book

_WORLD_EDIT_TABLES = ("setting_profile", "fixed_fact", "lore_entry")
_CALENDAR_FIELDS = (
    "calendar_kind",
    "calendar_start_date",
    "custom_year_start",
    "custom_year_template",
)
_SETTING_PROFILE_SCALAR_FIELDS = (
    "cultural_sphere",
    "temporal_era",
    "world_rule_mode",
    "story_elements",
    "narrative_pov",
    "pov_character_id",
)
_LORE_ENTRY_FIELDS = (
    "title",
    "content",
    "always_include",
    "author_only",
    "parent_id",
)


def _calendar_snapshot(profile: dict[str, Any]) -> dict[str, Any]:
    return {key: profile.get(key) for key in _CALENDAR_FIELDS}


def _world_edit_is_same(
    target_table: str,
    field: str,
    before_val: Any,
    current_row: dict[str, Any],
) -> bool:
    if target_table == "setting_profile" and field == "calendar_kind":
        expected = before_val if isinstance(before_val, dict) else {}
        return _calendar_snapshot(current_row) == _calendar_snapshot(expected)
    return current_row.get(field) == before_val


def _compute_world_restore_state(
    target_table: str,
    field: str | None,
    before_val: Any,
    current_row: dict[str, Any] | None,
) -> str | None:
    if not field:
        return None
    if current_row is None:
        return None
    if target_table in ("fixed_fact", "lore_entry") and int(current_row.get("deleted") or 0) == 1:
        return "trashed"
    if _world_edit_is_same(target_table, field, before_val, current_row):
        return "same"
    return "ok"


def _world_edit_history(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    from app.world.setting_profile import get_setting_profile

    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    current_profile = get_setting_profile(connection, book_id)
    facts_by_id = {
        int(r["id"]): dict(r)
        for r in connection.execute(
            "SELECT id, book_id, content, position, deleted, author_only "
            "FROM fixed_fact WHERE book_id = ?",
            (book_id,),
        ).fetchall()
    }
    lore_by_id = {
        int(r["id"]): dict(r)
        for r in connection.execute(
            "SELECT id, book_id, parent_id, title, content, always_include, "
            "author_only, deleted, deleted_with_parent "
            "FROM lore_entry WHERE book_id = ?",
            (book_id,),
        ).fetchall()
    }
    chars_by_id = {
        int(r["id"]): str(r["name"])
        for r in connection.execute(
            "SELECT id, name FROM character WHERE book_id = ?",
            (book_id,),
        ).fetchall()
    }

    rows = connection.execute(
        "SELECT e.id, e.target_table, e.target_id, e.field, e.action, "
        "e.before_json, e.after_json, e.restored_from_id, e.created_at, "
        "r.created_at AS restored_from_created_at "
        "FROM author_edit e "
        "LEFT JOIN author_edit r ON r.id = e.restored_from_id "
        "WHERE e.book_id = ? AND e.target_table IN ('setting_profile', 'fixed_fact', 'lore_entry') "
        "ORDER BY e.created_at DESC, e.id DESC",
        (book_id,),
    ).fetchall()

    items: list[dict[str, Any]] = []
    for row in rows:
        target_table = str(row["target_table"])
        target_id = int(row["target_id"])
        field = row["field"]
        before_val = json.loads(row["before_json"]) if row["before_json"] is not None else None
        after_val = json.loads(row["after_json"]) if row["after_json"] is not None else None

        current_row: dict[str, Any] | None = None
        target_title: str | None = None
        target_position: int | None = None
        if target_table == "setting_profile":
            current_row = current_profile
        elif target_table == "fixed_fact":
            current_row = facts_by_id.get(target_id)
            if current_row is not None:
                target_title = str(current_row["content"])
                if int(current_row["deleted"]) == 0:
                    target_position = int(current_row["position"])
        elif target_table == "lore_entry":
            current_row = lore_by_id.get(target_id)
            if current_row is not None:
                target_title = str(current_row["title"])

        before_title: str | None = None
        after_title: str | None = None
        if field == "parent_id":
            if isinstance(before_val, int) and before_val in lore_by_id:
                before_title = str(lore_by_id[before_val]["title"])
            if isinstance(after_val, int) and after_val in lore_by_id:
                after_title = str(lore_by_id[after_val]["title"])
        elif field == "pov_character_id":
            if isinstance(before_val, int) and before_val in chars_by_id:
                before_title = chars_by_id[before_val]
            if isinstance(after_val, int) and after_val in chars_by_id:
                after_title = chars_by_id[after_val]

        items.append(
            {
                "id": int(row["id"]),
                "target_table": target_table,
                "target_id": target_id,
                "field": field,
                "action": str(row["action"]),
                "before": before_val,
                "after": after_val,
                "created_at": str(row["created_at"]),
                "restored_from_id": int(row["restored_from_id"]) if row["restored_from_id"] is not None else None,
                "restored_from_created_at": (
                    str(row["restored_from_created_at"])
                    if row["restored_from_created_at"] is not None
                    else None
                ),
                "target_title": target_title,
                "target_position": target_position,
                "before_title": before_title,
                "after_title": after_title,
                "restore_state": _compute_world_restore_state(
                    target_table, field, before_val, current_row
                ),
            }
        )
    return items


def _restore_world_edit(
    connection: sqlite3.Connection,
    book_id: int,
    body: dict[str, Any],
) -> dict[str, Any]:
    from app.world.fixed_fact import _get_fixed_fact, update_fixed_fact
    from app.world.lore_entry import _get_lore_entry, update_lore_entry
    from app.world.setting_profile import (
        _ALLOWED_PROFILE_KEYS,
        get_setting_profile,
        update_setting_profile,
    )

    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    edit_id = body.get("id") if isinstance(body, dict) else None
    if isinstance(edit_id, bool) or not isinstance(edit_id, int):
        raise _tag_error(LookupError("Không tìm thấy bản trước."), "er_not_found")

    row = connection.execute(
        "SELECT id, book_id, target_table, target_id, field, before_json "
        "FROM author_edit WHERE id = ?",
        (edit_id,),
    ).fetchone()
    if (
        row is None
        or int(row["book_id"]) != book_id
        or str(row["target_table"]) not in _WORLD_EDIT_TABLES
        or not row["field"]
    ):
        raise _tag_error(LookupError("Không tìm thấy bản trước."), "er_not_found")

    target_table = str(row["target_table"])
    target_id = int(row["target_id"])
    field = str(row["field"])
    before_val = json.loads(row["before_json"]) if row["before_json"] is not None else None

    if target_table == "setting_profile":
        current = get_setting_profile(connection, book_id)
        if _world_edit_is_same(target_table, field, before_val, current):
            raise _tag_error(
                ValueError("Bản trước này giống bản đang dùng."),
                "hs_restore_same",
            )
        payload = {k: current.get(k) for k in _ALLOWED_PROFILE_KEYS}
        if field == "calendar_kind":
            expected = before_val if isinstance(before_val, dict) else {}
            for cal_key in _CALENDAR_FIELDS:
                payload[cal_key] = expected.get(cal_key)
        else:
            payload[field] = before_val
        update_setting_profile(
            connection,
            book_id,
            payload,
            _action="restore",
            _restored_from_id=edit_id,
        )
    elif target_table == "fixed_fact":
        current = _get_fixed_fact(connection, target_id)
        if current is None or int(current["book_id"]) != book_id:
            raise _tag_error(LookupError("Không tìm thấy bản trước."), "er_not_found")
        if int(current["deleted"]) == 1:
            raise _tag_error(
                ValueError("Mục này đang ở thùng rác."),
                "hs_restore_trashed",
            )
        if _world_edit_is_same(target_table, field, before_val, current):
            raise _tag_error(
                ValueError("Bản trước này giống bản đang dùng."),
                "hs_restore_same",
            )
        update_fixed_fact(
            connection,
            target_id,
            content=before_val if field == "content" else None,
            author_only=before_val if field == "author_only" else None,
            _action="restore",
            _restored_from_id=edit_id,
        )
    elif target_table == "lore_entry":
        current = _get_lore_entry(connection, target_id)
        if current is None or int(current["book_id"]) != book_id:
            raise _tag_error(LookupError("Không tìm thấy bản trước."), "er_not_found")
        if int(current["deleted"]) == 1:
            raise _tag_error(
                ValueError("Mục này đang ở thùng rác."),
                "hs_restore_trashed",
            )
        if _world_edit_is_same(target_table, field, before_val, current):
            raise _tag_error(
                ValueError("Bản trước này giống bản đang dùng."),
                "hs_restore_same",
            )
        if field == "parent_id" and before_val is not None:
            if isinstance(before_val, bool) or not isinstance(before_val, int):
                raise _tag_error(
                    ValueError("Mục cha cũ không còn dùng được."),
                    "hs_restore_parent_gone",
                )
            parent_row = _get_lore_entry(connection, before_val)
            if (
                parent_row is None
                or int(parent_row["book_id"]) != book_id
                or int(parent_row["deleted"]) != 0
            ):
                raise _tag_error(
                    ValueError("Mục cha cũ không còn dùng được."),
                    "hs_restore_parent_gone",
                )
        update_lore_entry(
            connection,
            target_id,
            {field: before_val},
            _action="restore",
            _restored_from_id=edit_id,
        )

    return {"target_table": target_table, "target_id": target_id, "field": field}


def _record_edit(connection: sqlite3.Connection, book_id: int, target_table: str,
                 target_id: int, action: str, before: Any, after: Any,
                 field: str | None = None, restored_from_id: int | None = None) -> None:
    connection.execute(
        "INSERT INTO author_edit (book_id, target_table, target_id, field, action, "
        "before_json, after_json, restored_from_id, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (book_id, target_table, target_id, field, action,
         json.dumps(before, ensure_ascii=False), json.dumps(after, ensure_ascii=False),
         restored_from_id, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")),
    )


def _detach_removed_ids(
    connection: sqlite3.Connection,
    target_table: str,
    field: str,
    removed_ids: list[int],
) -> None:
    """Đổi id đã xóa hẳn trong lịch sử của dòng khác thành số âm, không commit.

    SQLite cấp lại id lớn nhất đã xóa, nên để nguyên thì bản cũ trỏ nhầm sang dòng mới.
    """
    for column in ("before_json", "after_json"):
        connection.executemany(
            f"UPDATE author_edit SET {column} = ? "
            f"WHERE target_table = ? AND field = ? AND {column} = ?",
            [(str(-rid), target_table, field, str(rid)) for rid in removed_ids],
        )


def _record_character(connection, before, after, action, restored_from_id=None):
    args = (connection, after["book_id"], "character", after["id"], action)
    if action in ("create", "delete") or before["deleted"] != after["deleted"]:
        _record_edit(*args, before, after)
        return
    for key, value in after.items():
        if key == "core_json":
            old = before[key]
            for field in sorted(old.keys() | value.keys()):
                if old.get(field) != value.get(field):
                    _record_edit(*args, old.get(field), value.get(field), field, restored_from_id)
        elif key != "dialogue_colors" and value != before.get(key):
            _record_edit(*args, before.get(key), value, key, restored_from_id)


def _edit_history(connection, character_id):
    rows = connection.execute(
        """SELECT e.*,
           (SELECT MAX(c.number) FROM chapter c JOIN chapter_version v ON v.chapter_id=c.id
            WHERE c.book_id=e.book_id AND c.deleted=0 AND trim(v.content)<>''
            AND julianday(v.created_at)<=julianday(e.created_at)) AS chapter_number
           FROM author_edit e WHERE e.target_table='character' AND e.target_id=?
           AND (e.action='create' OR e.field IS NOT NULL)""", (character_id,))
    history = [
        dict(source="author_edit", id=r["id"],
             who="author" if r["action"] == "update" else r["action"], field=r["field"],
             before=json.loads(r["before_json"]), after=json.loads(r["after_json"]),
             created_at=r["created_at"], chapter_number=r["chapter_number"])
        for r in rows
    ]
    rows = connection.execute(
        """SELECT v.*, c.number AS chapter_number,
           lag(v.value) OVER (PARTITION BY v.field ORDER BY v.created_at, v.id) AS previous
           FROM character_core_version v
           LEFT JOIN chapter_version cv ON cv.id=v.chapter_version_id
           LEFT JOIN chapter c ON c.id=coalesce(cv.chapter_id,v.chapter_id)
           WHERE v.character_id=?""", (character_id,))
    for row in rows:
        if row["chapter_version_id"] is not None:
            history.append(dict(source="character_core_version", id=row["id"], who="accept",
                                field=row["field"], before=row["previous"], after=row["value"],
                                created_at=row["created_at"], chapter_number=row["chapter_number"]))
    return sorted(history, key=lambda item: (item["created_at"], item["id"]), reverse=True)


def _restore_edit(connection, character_id, body):
    from app.world.character import update_character
    from app.world.character_card import load_character_card_schema

    item = next((item for item in _edit_history(connection, character_id)
                 if item["source"] == body.get("source") and item["id"] == body.get("id")), None)
    if not item or not item["field"]:
        raise LookupError("Không tìm thấy bản trước.")
    field = item["field"]
    value = item["before"]
    fields = {f["key"] for f in load_character_card_schema()["fields"]} | {"snapshot"}
    change = {"core_json": {field: value or ""}} if field in fields else {field: value}
    return update_character(connection, character_id, change, _action="restore",
                            _restored_from_id=item["id"] if item["source"] == "author_edit" else None)
