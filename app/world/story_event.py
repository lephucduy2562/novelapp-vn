"""Quản lý danh sách sự kiện theo ngày truyện (story_event) của một cuốn sách."""

import json
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book
from app.world import author_edit

VALID_DAY_CERTAINTIES: frozenset[str] = frozenset(
    {
        "exact",
        "approximate",
        "unknown",
    }
)

VALID_TIMES_OF_DAY: frozenset[str] = frozenset(
    {
        "morning",
        "noon",
        "afternoon",
        "evening",
        "night",
    }
)

VALID_STORY_EVENT_KINDS: frozenset[str] = frozenset(
    {
        "action",
        "talk",
        "decision",
        "reveal",
        "change",
        "detail",
        "hard_fact",
    }
)

VALID_HARD_FACT_KINDS: frozenset[str] = frozenset(
    {
        "number",
        "money",
        "deadline",
        "term",
        "visibility",
    }
)

VALID_PRESENCE_MODES: frozenset[str] = frozenset(
    {
        "active",
        "silent",
        "overheard",
    }
)

_ALLOWED_STORY_EVENT_KEYS: frozenset[str] = frozenset(
    {
        "chapter_id",
        "story_day",
        "day_certainty",
        "time_of_day",
        "content",
        "character_ids",
        "hidden_witness_ids",
        "importance",
        "pinned",
    }
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        data = dict(row)
    else:
        columns = [col[0] for col in cursor.description]
        data = dict(zip(columns, row))
    raw_character_ids = data.get("character_ids", "[]")
    if isinstance(raw_character_ids, str):
        data["character_ids"] = json.loads(raw_character_ids)
    raw_hidden_witness_ids = data.get("hidden_witness_ids", "[]")
    if isinstance(raw_hidden_witness_ids, str):
        data["hidden_witness_ids"] = json.loads(raw_hidden_witness_ids)
    data["offstage"] = int(data.get("offstage") or 0)
    return data


_STORY_EVENT_COLUMNS = (
    "id, book_id, chapter_id, story_day, day_certainty, time_of_day, "
    "content, character_ids, hidden_witness_ids, importance, deleted, "
    "scene_index, kind, quote, chapter_version_id, "
    "importance_source, status, pinned, last_used_chapter_number, offstage, hard_fact_kind"
)


def _get_story_event(
    connection: sqlite3.Connection,
    story_event_id: int,
) -> dict[str, Any] | None:
    cur = connection.execute(
        f"SELECT {_STORY_EVENT_COLUMNS} FROM story_event WHERE id = ?",
        (story_event_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def _validate_content(content: Any) -> str:
    if not isinstance(content, str):
        raise _tag_error(ValueError("Nội dung sự kiện không được để trống."), "bn_what_empty")
    normalized = _to_nfc(content).strip()
    if not normalized:
        raise _tag_error(ValueError("Nội dung sự kiện không được để trống."), "bn_what_empty")
    if len(normalized) > 3000:
        raise _tag_error(ValueError("Nội dung sự kiện tối đa 3000 ký tự."), "bn_what_long")
    return normalized


def _validate_story_day(day: Any) -> int | None:
    if day is None:
        return None
    if isinstance(day, bool) or not isinstance(day, int):
        raise _tag_error(ValueError(f"Ngày truyện không hợp lệ: '{day}'."), "bn_day_invalid")
    return day


def _validate_day_certainty(certainty: Any) -> str:
    if not isinstance(certainty, str) or certainty not in VALID_DAY_CERTAINTIES:
        raise ValueError(f"Độ chắc của ngày không hợp lệ: '{certainty}'.")
    return certainty


def _check_day_certainty_consistency(story_day: int | None, day_certainty: str) -> None:
    if (day_certainty == "unknown") != (story_day is None):
        raise _tag_error(
            ValueError(
                "Sự kiện không rõ ngày thì để trống ngày truyện; "
                "có ngày truyện thì chọn \"chắc chắn\" hoặc \"khoảng\"."
            ),
            "bn_day_sure_rule",
        )


def _validate_time_of_day(time_of_day: Any) -> str | None:
    if time_of_day is None:
        return None
    if not isinstance(time_of_day, str) or time_of_day not in VALID_TIMES_OF_DAY:
        raise ValueError(f"Buổi không hợp lệ: '{time_of_day}'.")
    return time_of_day


def _validate_chapter_id(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_id: Any,
) -> int | None:
    if chapter_id is None:
        return None
    if isinstance(chapter_id, bool) or not isinstance(chapter_id, int):
        raise ValueError(f"Chương không hợp lệ: '{chapter_id}'.")
    cur = connection.execute(
        "SELECT book_id, deleted FROM chapter WHERE id = ?",
        (chapter_id,),
    )
    row = cur.fetchone()
    if row is None or int(row[0]) != book_id or int(row[1]) != 0:
        raise ValueError(f"Chương không hợp lệ: '{chapter_id}'.")
    return chapter_id


def _validate_character_ids(
    connection: sqlite3.Connection,
    book_id: int,
    character_ids: Any,
    stored_ids: set[int] | None = None,
) -> list[int]:
    if not isinstance(character_ids, list):
        raise ValueError(f"Nhân vật không hợp lệ: '{character_ids}'.")

    if stored_ids is None:
        stored_ids = set()

    seen: set[int] = set()
    validated_ids: list[int] = []

    for cid in character_ids:
        if isinstance(cid, bool) or not isinstance(cid, int) or cid < 1:
            raise ValueError(f"Nhân vật không hợp lệ: '{cid}'.")
        if cid in seen:
            raise ValueError(f"Nhân vật bị lặp trong sự kiện: '{cid}'.")
        seen.add(cid)

        if cid in stored_ids:
            # Id đã lưu giữ được kể cả nhân vật đã ở thùng rác, nhưng phải thuộc sách này
            cur = connection.execute(
                "SELECT book_id FROM character WHERE id = ?",
                (cid,),
            )
            row = cur.fetchone()
            if row is None or int(row[0]) != book_id:
                raise ValueError(f"Nhân vật không hợp lệ: '{cid}'.")
        else:
            # Id mới phải là nhân vật cùng sách và chưa xóa
            cur = connection.execute(
                "SELECT book_id, deleted FROM character WHERE id = ?",
                (cid,),
            )
            row = cur.fetchone()
            if row is None or int(row[0]) != book_id or int(row[1]) != 0:
                raise ValueError(f"Nhân vật không hợp lệ: '{cid}'.")

        validated_ids.append(cid)

    return validated_ids


def _validate_importance(importance: Any) -> int:
    if isinstance(importance, bool) or not isinstance(importance, int) or importance not in (1, 2, 3):
        raise ValueError("Mức quan trọng phải là 1, 2 hoặc 3.")
    return importance


def _validate_pinned(pinned: Any) -> int:
    if isinstance(pinned, bool) or not isinstance(pinned, int) or pinned not in (0, 1):
        raise ValueError("Cờ ghim (pinned) chỉ nhận 0 hoặc 1.")
    return pinned


def list_story_events(
    connection: sqlite3.Connection,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê sự kiện của sách, sắp xếp theo story_day tăng dần (None cuối), rồi buổi, rồi id."""
    book = get_book(connection, book_id)
    if book is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    query = (
        "SELECT se.id, se.book_id, se.chapter_id, se.story_day, se.day_certainty, "
        "se.time_of_day, se.content, se.character_ids, se.hidden_witness_ids, "
        "se.importance, se.deleted, "
        "se.scene_index, se.kind, se.quote, se.chapter_version_id, "
        "se.importance_source, se.status, se.pinned, se.last_used_chapter_number, "
        "se.offstage, se.hard_fact_kind "
        "FROM story_event se "
        "LEFT JOIN chapter c ON c.id = se.chapter_id "
        "WHERE se.book_id = ? "
        "AND ("
        "se.chapter_version_id IS NULL "
        "OR (se.chapter_id IS NOT NULL AND se.chapter_version_id = c.summarized_chapter_version_id)"
        ")"
    )
    params: list[Any] = [book_id]
    if not include_deleted:
        query += " AND se.deleted = 0"

    query += (
        " ORDER BY "
        "(se.story_day IS NULL) ASC, "
        "se.story_day ASC, "
        "CASE se.time_of_day "
        "WHEN 'morning' THEN 1 "
        "WHEN 'noon' THEN 2 "
        "WHEN 'afternoon' THEN 3 "
        "WHEN 'evening' THEN 4 "
        "WHEN 'night' THEN 5 "
        "ELSE 0 "
        "END ASC, "
        "(se.scene_index IS NULL) ASC, "
        "se.scene_index ASC, "
        "se.id ASC"
    )

    cur = connection.execute(query, params)
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_story_event(
    connection: sqlite3.Connection,
    book_id: int,
    story_event: dict[str, Any],
) -> dict[str, Any]:
    """Tạo một sự kiện mới cho cuốn sách."""
    book = get_book(connection, book_id)
    if book is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if not isinstance(story_event, dict):
        raise ValueError("Dữ liệu sự kiện không hợp lệ.")

    allowed_create_keys = (_ALLOWED_STORY_EVENT_KEYS - {"pinned"}) | {
        "offstage",
        "foreshadow_id",
        "story_fact_id",
    }
    for key in story_event:
        if key not in allowed_create_keys:
            raise ValueError(f"Trường không hợp lệ trong sự kiện: '{key}'.")

    if "content" not in story_event:
        raise _tag_error(ValueError("Nội dung sự kiện không được để trống."), "bn_what_empty")
    norm_content = _validate_content(story_event["content"])

    offstage_flag = 0
    if "offstage" in story_event:
        raw_offstage = story_event["offstage"]
        if not isinstance(raw_offstage, bool):
            raise ValueError("Cờ ngoài trang phải là true hoặc false.")
        offstage_flag = 1 if raw_offstage else 0

    story_day = _validate_story_day(story_event.get("story_day"))

    if "day_certainty" in story_event:
        day_certainty = _validate_day_certainty(story_event["day_certainty"])
    else:
        day_certainty = "exact" if story_day is not None else "unknown"

    _check_day_certainty_consistency(story_day, day_certainty)

    time_of_day = _validate_time_of_day(story_event.get("time_of_day"))
    chapter_id = _validate_chapter_id(connection, book_id, story_event.get("chapter_id"))

    offstage_link: tuple[str, int] | None = None
    raw_fid = story_event.get("foreshadow_id")
    raw_sfid = story_event.get("story_fact_id")
    if offstage_flag == 1:
        if chapter_id is not None:
            raise ValueError("Việc ngoài trang không gắn với chương nào.")
        if raw_fid is not None and raw_sfid is not None:
            raise ValueError("Việc ngoài trang chỉ gắn một mục mạch ngầm.")
        if raw_fid is None and raw_sfid is None:
            raise _tag_error(
                ValueError("Việc ngoài trang phải gắn một mục mạch ngầm."),
                "bn_offstage_need_link",
            )
        if raw_fid is not None:
            if isinstance(raw_fid, bool) or not isinstance(raw_fid, int) or raw_fid < 1:
                raise _tag_error(
                    ValueError(
                        f"Không tìm thấy mục mạch ngầm có id={raw_fid} trong sách này."
                    ),
                    "er_stale_page",
                )
            fs_row = connection.execute(
                "SELECT book_id, deleted FROM foreshadow WHERE id = ?",
                (raw_fid,),
            ).fetchone()
            if fs_row is None or int(fs_row[0]) != book_id or int(fs_row[1]) != 0:
                raise _tag_error(
                    ValueError(
                        f"Không tìm thấy mục mạch ngầm có id={raw_fid} trong sách này."
                    ),
                    "er_stale_page",
                )
            offstage_link = ("foreshadow", int(raw_fid))
        else:
            if isinstance(raw_sfid, bool) or not isinstance(raw_sfid, int) or raw_sfid < 1:
                raise _tag_error(
                    ValueError(
                        f"Không tìm thấy sự thật theo dõi có id={raw_sfid} trong sách này."
                    ),
                    "er_stale_page",
                )
            sf_row = connection.execute(
                "SELECT book_id, deleted FROM story_fact WHERE id = ?",
                (raw_sfid,),
            ).fetchone()
            if sf_row is None or int(sf_row[0]) != book_id or int(sf_row[1]) != 0:
                raise _tag_error(
                    ValueError(
                        f"Không tìm thấy sự thật theo dõi có id={raw_sfid} trong sách này."
                    ),
                    "er_stale_page",
                )
            offstage_link = ("story_fact", int(raw_sfid))
    elif raw_fid is not None or raw_sfid is not None:
        raise ValueError("Chỉ việc ngoài trang mới gắn mục mạch ngầm khi tạo.")

    raw_char_ids = story_event.get("character_ids", [])
    character_ids = _validate_character_ids(connection, book_id, raw_char_ids)

    raw_hidden_ids = story_event.get("hidden_witness_ids", [])
    hidden_witness_ids = _validate_character_ids(connection, book_id, raw_hidden_ids)
    overlap_cids = set(character_ids) & set(hidden_witness_ids)
    if overlap_cids:
        first_cid = min(overlap_cids)
        c_row = connection.execute("SELECT name FROM character WHERE id = ?", (first_cid,)).fetchone()
        c_name = str(c_row[0]) if c_row else "Nhân vật này"
        raise _tag_error(
            ValueError("Người biết lén không được trùng với người tham gia sự kiện."),
            "bn_spy_same",
            {"name": c_name},
        )

    importance = _validate_importance(story_event.get("importance", 2))

    try:
        cur = connection.execute(
            "INSERT INTO story_event ("
            "book_id, chapter_id, story_day, day_certainty, time_of_day, "
            "content, character_ids, hidden_witness_ids, importance, offstage, deleted"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
            (
                book_id,
                chapter_id,
                story_day,
                day_certainty,
                time_of_day,
                norm_content,
                json.dumps(character_ids),
                json.dumps(hidden_witness_ids),
                importance,
                offstage_flag,
            ),
        )
        story_event_id = int(cur.lastrowid)
        if offstage_flag == 1 and offstage_link is not None:
            target_table, target_id = offstage_link
            connection.execute(
                "INSERT INTO event_link ("
                "story_event_id, target_table, target_id, chapter_version_id"
                ") VALUES (?, ?, ?, NULL)",
                (story_event_id, target_table, target_id),
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    created = _get_story_event(connection, story_event_id)
    assert created is not None
    return created


def update_story_event(
    connection: sqlite3.Connection,
    story_event_id: int,
    story_event: dict[str, Any],
) -> dict[str, Any]:
    """Cập nhật thông tin một sự kiện (chỉ sửa các khóa có trong dict)."""
    existing = _get_story_event(connection, story_event_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự kiện có id={story_event_id}."),
            "er_not_found",
            {"thing_key": "er_thing_event"},
        )

    if not isinstance(story_event, dict):
        raise ValueError("Dữ liệu sự kiện không hợp lệ.")

    for key in story_event:
        if key not in _ALLOWED_STORY_EVENT_KEYS:
            raise ValueError(f"Trường không hợp lệ trong sự kiện: '{key}'.")

    if not story_event:
        return existing

    book_id = int(existing["book_id"])
    updates: dict[str, Any] = {}

    if "content" in story_event:
        updates["content"] = _validate_content(story_event["content"])

    # Xử lý story_day và day_certainty gộp
    if "story_day" in story_event:
        effective_day = _validate_story_day(story_event["story_day"])
        updates["story_day"] = effective_day
    else:
        effective_day = existing["story_day"]

    if "day_certainty" in story_event:
        effective_certainty = _validate_day_certainty(story_event["day_certainty"])
        updates["day_certainty"] = effective_certainty
    else:
        effective_certainty = existing["day_certainty"]

    _check_day_certainty_consistency(effective_day, effective_certainty)

    if "time_of_day" in story_event:
        updates["time_of_day"] = _validate_time_of_day(story_event["time_of_day"])

    if "chapter_id" in story_event:
        updates["chapter_id"] = _validate_chapter_id(
            connection, book_id, story_event["chapter_id"]
        )

    effective_cids = list(existing.get("character_ids", []))
    if "character_ids" in story_event:
        stored_cids = set(existing.get("character_ids", []))
        validated_cids = _validate_character_ids(
            connection, book_id, story_event["character_ids"], stored_ids=stored_cids
        )
        updates["character_ids"] = json.dumps(validated_cids)
        effective_cids = validated_cids

    effective_hidden_ids = list(existing.get("hidden_witness_ids", []))
    if "hidden_witness_ids" in story_event:
        stored_hids = set(existing.get("hidden_witness_ids", []))
        validated_hids = _validate_character_ids(
            connection,
            book_id,
            story_event["hidden_witness_ids"],
            stored_ids=stored_hids,
        )
        updates["hidden_witness_ids"] = json.dumps(validated_hids)
        effective_hidden_ids = validated_hids

    overlap_eff = set(effective_cids) & set(effective_hidden_ids)
    if overlap_eff:
        first_cid = min(overlap_eff)
        c_row = connection.execute("SELECT name FROM character WHERE id = ?", (first_cid,)).fetchone()
        c_name = str(c_row[0]) if c_row else "Nhân vật này"
        raise _tag_error(
            ValueError("Người biết lén không được trùng với người tham gia sự kiện."),
            "bn_spy_same",
            {"name": c_name},
        )

    if "importance" in story_event:
        updates["importance"] = _validate_importance(story_event["importance"])
        updates["importance_source"] = "manual"

    if "pinned" in story_event:
        updates["pinned"] = _validate_pinned(story_event["pinned"])

    set_clauses: list[str] = []
    params: list[Any] = []
    for col, val in updates.items():
        set_clauses.append(f"{col} = ?")
        params.append(val)
    params.append(story_event_id)

    connection.execute(
        f"UPDATE story_event SET {', '.join(set_clauses)} WHERE id = ?",
        params,
    )
    if "pinned" in updates or "importance" in updates:
        refresh_story_event_status(connection, book_id)
    connection.commit()

    updated = _get_story_event(connection, story_event_id)
    assert updated is not None
    return updated


def delete_story_event(
    connection: sqlite3.Connection,
    story_event_id: int,
    *,
    _manual: bool = False,
) -> dict[str, Any]:
    """Đưa sự kiện vào thùng rác (deleted = 1)."""
    existing = _get_story_event(connection, story_event_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự kiện có id={story_event_id}."),
            "er_not_found",
            {"thing_key": "er_thing_event"},
        )

    if existing["deleted"] == 1:
        return existing

    try:
        connection.execute(
            "UPDATE story_event SET deleted = 1 WHERE id = ?",
            (story_event_id,),
        )
        after = _get_story_event(connection, story_event_id)
        assert after is not None
        if _manual:
            author_edit._record_edit(
                connection,
                int(existing["book_id"]),
                "story_event",
                story_event_id,
                "delete",
                existing,
                after,
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_story_event(connection, story_event_id)
    assert updated is not None
    return updated


def undelete_story_event(
    connection: sqlite3.Connection,
    story_event_id: int,
    *,
    _manual: bool = False,
) -> dict[str, Any]:
    """Lấy lại sự kiện từ thùng rác (deleted = 0)."""
    existing = _get_story_event(connection, story_event_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự kiện có id={story_event_id}."),
            "er_not_found",
            {"thing_key": "er_thing_event"},
        )

    if existing["deleted"] == 0:
        return existing

    try:
        connection.execute(
            "UPDATE story_event SET deleted = 0 WHERE id = ?",
            (story_event_id,),
        )
        after = _get_story_event(connection, story_event_id)
        assert after is not None
        if _manual:
            author_edit._record_edit(
                connection,
                int(existing["book_id"]),
                "story_event",
                story_event_id,
                "restore",
                existing,
                after,
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_story_event(connection, story_event_id)
    assert updated is not None
    return updated


def _purge_story_event_in_tx(
    connection: sqlite3.Connection,
    story_event_id: int,
) -> bool:
    """Xóa hẳn một sự kiện cùng các liên kết và chỉ mục tìm chữ trong giao dịch hiện có."""
    existing = _get_story_event(connection, story_event_id)
    if existing is None:
        return False

    connection.execute(
        "DELETE FROM author_edit WHERE target_table = 'story_event' AND target_id = ?",
        (story_event_id,),
    )
    connection.execute(
        "DELETE FROM event_link WHERE story_event_id = ?",
        (story_event_id,),
    )
    connection.execute(
        "DELETE FROM story_event WHERE id = ?",
        (story_event_id,),
    )
    connection.execute(
        "DELETE FROM memory_fts WHERE target_table = 'story_event' AND target_id = ?",
        (story_event_id,),
    )
    return True


def purge_story_event(
    connection: sqlite3.Connection,
    story_event_id: int,
) -> None:
    """Xóa hẳn một sự kiện đang nằm trong thùng rác (deleted = 1)."""
    existing = _get_story_event(connection, story_event_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự kiện có id={story_event_id}."),
            "er_not_found",
            {"thing_key": "er_thing_event"},
        )

    if existing["deleted"] == 0:
        raise _tag_error(
            ValueError("Chỉ xóa hẳn được sự kiện đang ở thùng rác."),
            "er_purge_not_trashed",
            {"thing": "sự kiện này"},
        )

    try:
        _purge_story_event_in_tx(connection, story_event_id)
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise


def refresh_story_event_status(
    connection: sqlite3.Connection,
    book_id: int,
) -> dict[str, int]:
    """Tính lại trạng thái nhớ (active/digested/retired) cho mọi sự kiện chưa xóa của sách."""
    book = get_book(connection, book_id)
    if book is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    from app.preset import get_effective_preset

    retire_after = int(
        get_effective_preset(connection, book_id)["event_retire_after_chapters"]
    )

    max_chap_row = connection.execute(
        "SELECT MAX(number) FROM chapter "
        "WHERE book_id = ? AND deleted = 0 AND current_chapter_version_id IS NOT NULL",
        (book_id,),
    ).fetchone()
    latest_chapter_number: int | None = (
        int(max_chap_row[0])
        if max_chap_row is not None and max_chap_row[0] is not None
        else None
    )

    open_linked_rows = connection.execute(
        "SELECT DISTINCT el.story_event_id "
        "FROM event_link el "
        "JOIN story_event se ON se.id = el.story_event_id "
        "WHERE se.book_id = ? AND se.deleted = 0 AND ("
        "  (el.target_table = 'character_goal' AND EXISTS ("
        "    SELECT 1 FROM character_goal cg "
        "    WHERE cg.id = el.target_id AND cg.status = 'active'"
        "  )) "
        "  OR (el.target_table = 'plot_thread' AND EXISTS ("
        "    SELECT 1 FROM plot_thread pt "
        "    WHERE pt.id = el.target_id AND pt.deleted = 0 "
        "      AND pt.status IN ('planned', 'active')"
        "  )) "
        "  OR (el.target_table = 'foreshadow' AND EXISTS ("
        "    SELECT 1 FROM foreshadow fs "
        "    WHERE fs.id = el.target_id AND fs.deleted = 0 "
        "      AND fs.status IN ('open', 'partially')"
        "  )) "
        "  OR (el.target_table = 'story_fact' AND EXISTS ("
        "    SELECT 1 FROM story_fact sf "
        "    WHERE sf.id = el.target_id AND sf.deleted = 0 "
        "      AND sf.is_secret = 1 AND sf.common_knowledge = 0"
        "  ))"
        ")",
        (book_id,),
    ).fetchall()
    open_linked_ids: set[int] = {int(row[0]) for row in open_linked_rows}

    event_rows = connection.execute(
        "SELECT "
        "  se.id, se.status, se.pinned, se.importance, "
        "  se.last_used_chapter_number, c.number, pu.id, pu.status, "
        "  EXISTS ("
        "    SELECT 1 FROM consolidation cons "
        "    WHERE cons.plot_unit_id = pu.id AND cons.undone = 0"
        "  ) "
        "FROM story_event se "
        "LEFT JOIN chapter c ON c.id = se.chapter_id "
        "LEFT JOIN plot_unit pu ON pu.id = c.plot_unit_id "
        "WHERE se.book_id = ? AND se.deleted = 0",
        (book_id,),
    ).fetchall()

    counts = {"active": 0, "digested": 0, "retired": 0}
    updates: list[tuple[str, int]] = []

    for row in event_rows:
        ev_id = int(row[0])
        old_status = str(row[1])
        pinned = int(row[2] or 0)
        importance = int(row[3])
        last_used = int(row[4]) if row[4] is not None else None
        chapter_num = int(row[5]) if row[5] is not None else None
        plot_unit_id = row[6]
        plot_unit_status = str(row[7]) if row[7] is not None else None
        has_consolidation = bool(row[8])

        if pinned == 1 or ev_id in open_linked_ids:
            new_status = "active"
        else:
            milestone = last_used if last_used is not None else chapter_num
            if (
                importance == 1
                and latest_chapter_number is not None
                and milestone is not None
                and (latest_chapter_number - milestone) >= retire_after
            ):
                new_status = "retired"
            elif (
                plot_unit_id is not None
                and plot_unit_status == "closed"
                and has_consolidation
            ):
                new_status = "digested"
            else:
                new_status = "active"

        counts[new_status] += 1
        if new_status != old_status:
            updates.append((new_status, ev_id))

    if updates:
        connection.executemany(
            "UPDATE story_event SET status = ? WHERE id = ?",
            updates,
        )

    return {
        "active": counts["active"],
        "digested": counts["digested"],
        "retired": counts["retired"],
        "changed": len(updates),
    }
