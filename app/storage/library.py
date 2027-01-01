"""Thao tác lưu trữ sách, chương và phiên bản chương trong SQLite."""

from datetime import datetime
import hashlib
import sqlite3
from typing import Any
import unicodedata

_VALID_CHAPTER_VERSION_SOURCES = ("manual", "ai_draft", "ai_refine", "ai_patch", "restore")
_UNSET = object()


class _ChapterVersionConflictError(ValueError):
    """Lỗi xung đột phiên bản chương khi lưu đè lên bản mới hơn."""

    _error_code = "sf_conflict"

    def __init__(
        self,
        message: str,
        *,
        current_chapter_version_id: int | None,
        chapter_number: int | None,
    ) -> None:
        super().__init__(message)
        self._current_chapter_version_id = current_chapter_version_id
        self._chapter_number = chapter_number


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


ENCODING_CORRUPTION_MESSAGE = (
    "Chữ có ký tự lỗi mã hóa (\ufffd), nên chưa lưu được. Hãy dán lại từ bản gốc."
)
MIDDLE_CHAPTER_NO_LEDGER_UPDATE_NOTICE = (
    "Chương này không phải chương mới nhất, nên sửa chữ ở đây không cập nhật sổ truyện."
)


class EncodingCorruptionError(ValueError):
    """Lỗi khi nội dung chương chứa ký tự thay thế hỏng mã hóa U+FFFD."""

    _error_code = "er_encoding"


def validate_chapter_text_encoding(content: str) -> None:
    """Từ chối lưu chữ chương nếu chứa ký tự thay thế hỏng mã hóa U+FFFD (A2)."""
    if isinstance(content, str) and "\ufffd" in content:
        raise EncodingCorruptionError(ENCODING_CORRUPTION_MESSAGE)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _validate_title(title: str) -> str:
    normalized = _to_nfc(title)
    if not normalized.strip():
        from app.api import _tag_error

        raise _tag_error(ValueError("Tiêu đề không được để trống."), "sh_title_need")
    return normalized


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


_CHAPTER_BASE_COLUMNS = (
    "id, book_id, number, title, current_chapter_version_id, "
    "story_day_start, story_day_end, summary, deleted"
)
_CHAPTER_SELECT_COLUMNS = (
    f"{_CHAPTER_BASE_COLUMNS}, one_line, summarized_chapter_version_id, ledger_undone_pending"
)


def _chapter_select_columns(connection: sqlite3.Connection) -> str:
    cols = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(chapter)").fetchall()
    }
    selected = [_CHAPTER_BASE_COLUMNS]
    if "one_line" in cols and "summarized_chapter_version_id" in cols:
        selected.append("one_line, summarized_chapter_version_id")
    if "ledger_undone_pending" in cols:
        selected.append("ledger_undone_pending")
    return ", ".join(selected)


def _chapter_version_select_columns(connection: sqlite3.Connection) -> str:
    cols = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(chapter_version)").fetchall()
    }
    if "quality_debt" in cols:
        return "id, chapter_id, content, sha256, source, created_at, quality_debt"
    return "id, chapter_id, content, sha256, source, created_at"


def _chapter_row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    data = _row_to_dict(cursor, row)
    data.setdefault("one_line", "")
    data.setdefault("summarized_chapter_version_id", None)
    data.setdefault("ledger_undone_pending", 0)
    summarized_ver_id = data.get("summarized_chapter_version_id")
    current_ver_id = data.get("current_chapter_version_id")
    data["needs_resave"] = bool(
        summarized_ver_id is not None and summarized_ver_id != current_ver_id
    )
    return data


def _get_last_valid_scene(
    connection: sqlite3.Connection,
    chapter: dict[str, Any],
) -> dict[str, Any] | None:
    """Lấy cảnh cuối cùng còn hiệu lực của một chương (None nếu chưa ghi biên niên)."""
    summarized_ver_id = chapter.get("summarized_chapter_version_id")
    if summarized_ver_id is None:
        return None
    cur = connection.execute(
        "SELECT id, chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
        "is_flashback, time_of_day, location, pov_character_id, present_json, "
        "summary, hanging, created_at "
        "FROM scene "
        "WHERE chapter_id = ? AND chapter_version_id = ? "
        "ORDER BY scene_index DESC, id DESC LIMIT 1",
        (int(chapter["id"]), int(summarized_ver_id)),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def create_book(
    connection: sqlite3.Connection,
    title: str,
    description: str = "",
    *,
    _commit: bool = True,
) -> dict[str, Any]:
    """Tạo một sách mới và trả về dict chứa các cột của sách."""
    norm_title = _validate_title(title)
    norm_desc = _to_nfc(description)
    now = _now_iso()

    cur = connection.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES (?, ?, ?, ?, 0)",
        (norm_title, norm_desc, now, now),
    )
    book_id = cur.lastrowid
    if _commit:
        connection.commit()
    book = get_book(connection, int(book_id))
    assert book is not None
    return book


def get_book(connection: sqlite3.Connection, book_id: int) -> dict[str, Any] | None:
    """Lấy thông tin một sách theo id (trả về None nếu không tìm thấy)."""
    cur = connection.execute(
        "SELECT id, title, description, created_at, updated_at, deleted, summary_so_far, setup_status "
        "FROM book WHERE id = ?",
        (book_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def list_books(
    connection: sqlite3.Connection,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách các sách theo id tăng dần."""
    if include_deleted:
        cur = connection.execute(
            "SELECT id, title, description, created_at, updated_at, deleted, setup_status "
            "FROM book ORDER BY id ASC"
        )
    else:
        cur = connection.execute(
            "SELECT id, title, description, created_at, updated_at, deleted, setup_status "
            "FROM book WHERE deleted = 0 ORDER BY id ASC"
        )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def update_book(
    connection: sqlite3.Connection,
    book_id: int,
    title: str | None = None,
    description: str | None = None,
    *,
    _commit: bool = True,
) -> dict[str, Any]:
    """Cập nhật tiêu đề và/hoặc mô tả sách, cập nhật updated_at và trả về sách."""
    existing = get_book(connection, book_id)
    if existing is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    new_title = _validate_title(title) if title is not None else existing["title"]
    new_desc = _to_nfc(description) if description is not None else existing["description"]
    now = _now_iso()

    connection.execute(
        "UPDATE book SET title = ?, description = ?, updated_at = ? WHERE id = ?",
        (new_title, new_desc, now, book_id),
    )
    if _commit:
        connection.commit()
    updated = get_book(connection, book_id)
    assert updated is not None
    return updated


def delete_book(connection: sqlite3.Connection, book_id: int) -> dict[str, Any]:
    """Đưa sách vào thùng rác (xóa mềm: deleted = 1)."""
    existing = get_book(connection, book_id)
    if existing is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    now = _now_iso()
    connection.execute(
        "UPDATE book SET deleted = 1, updated_at = ? WHERE id = ?",
        (now, book_id),
    )
    connection.commit()
    updated = get_book(connection, book_id)
    assert updated is not None
    return updated


def undelete_book(connection: sqlite3.Connection, book_id: int) -> dict[str, Any]:
    """Lấy lại sách từ thùng rác (deleted = 0)."""
    existing = get_book(connection, book_id)
    if existing is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    now = _now_iso()
    connection.execute(
        "UPDATE book SET deleted = 0, updated_at = ? WHERE id = ?",
        (now, book_id),
    )
    connection.commit()
    updated = get_book(connection, book_id)
    assert updated is not None
    return updated


def purge_book(connection: sqlite3.Connection, book_id: int) -> None:
    """Xóa hẳn sách đang ở thùng rác cùng toàn bộ chương và phiên bản chương."""
    existing = get_book(connection, book_id)
    if existing is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )
    if existing["deleted"] == 0:
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Chỉ xóa hẳn được sách đang ở thùng rác."),
            "er_purge_not_trashed",
            {"thing": "sách này"},
        )

    try:
        connection.execute(
            "UPDATE chapter SET current_chapter_version_id = NULL, summarized_chapter_version_id = NULL "
            "WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM writing_step WHERE writing_run_id IN "
            "(SELECT id FROM writing_run WHERE chapter_id IN "
            "(SELECT id FROM chapter WHERE book_id = ?))",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM writing_run WHERE chapter_id IN "
            "(SELECT id FROM chapter WHERE book_id = ?)",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM chapter_plan WHERE chapter_id IN "
            "(SELECT id FROM chapter WHERE book_id = ?)",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM scene WHERE chapter_id IN "
            "(SELECT id FROM chapter WHERE book_id = ?)",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM character_scene_trace WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM story_event WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM finding WHERE chapter_version_id IN "
            "(SELECT id FROM chapter_version WHERE chapter_id IN "
            "(SELECT id FROM chapter WHERE book_id = ?))",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM chapter_version WHERE chapter_id IN "
            "(SELECT id FROM chapter WHERE book_id = ?)",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM chapter_context WHERE chapter_id IN "
            "(SELECT id FROM chapter WHERE book_id = ?)",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM calendar_mark WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM chapter WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM setting_profile WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM book_setup WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM fixed_fact WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM character_pair WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM address_term WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM character WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM lore_entry WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM plot_thread WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM foreshadow WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM preset WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM style_avoid_pair WHERE book_id = ?",
            (book_id,),
        )
        # bảng mới có cột book_id (GĐ3 trở đi) phải được xóa ở đây
        connection.execute(
            "DELETE FROM plot_unit WHERE book_id = ? AND level = 'act'",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM plot_unit WHERE book_id = ?",
            (book_id,),
        )
        connection.execute(
            "DELETE FROM book WHERE id = ?",
            (book_id,),
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise


def create_chapter(
    connection: sqlite3.Connection,
    book_id: int,
    title: str,
    number: int | None = None,
) -> dict[str, Any]:
    """Tạo một chương mới trong sách."""
    if get_book(connection, book_id) is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    norm_title = _validate_title(title)

    if number is None:
        row = connection.execute(
            "SELECT MAX(number) FROM chapter WHERE book_id = ?",
            (book_id,),
        ).fetchone()
        max_num = row[0] if row and row[0] is not None else 0
        chap_number = int(max_num) + 1
    else:
        chap_number = int(number)

    cur = connection.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, ?, ?, 0)",
        (book_id, chap_number, norm_title),
    )
    chapter_id = cur.lastrowid
    cols = {
        str(col_row[1])
        for col_row in connection.execute("PRAGMA table_info(chapter)").fetchall()
    }
    if "plot_unit_id" in cols:
        from app.world.plot_unit import get_current_act

        current_act = get_current_act(connection, book_id)
        connection.execute(
            "UPDATE chapter SET plot_unit_id = ? WHERE id = ?",
            (int(current_act["id"]), int(chapter_id)),
        )
    connection.commit()
    chapter = get_chapter(connection, int(chapter_id))
    assert chapter is not None
    return chapter


def _has_newer_written_chapter(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_id: int,
    chapter_number: int,
) -> bool:
    other = connection.execute(
        "SELECT 1 FROM chapter "
        "WHERE book_id = ? AND id != ? AND deleted = 0 "
        "AND number > ? AND current_chapter_version_id IS NOT NULL "
        "LIMIT 1",
        (book_id, chapter_id, chapter_number),
    ).fetchone()
    return other is not None


def is_middle_chapter(connection: sqlite3.Connection, chapter_id: int) -> bool:
    """Kiểm tra chương có phải chương giữa (chưa xóa, đã có chữ và có chương sau đã có chữ)."""
    row = connection.execute(
        "SELECT id, book_id, number, current_chapter_version_id, deleted "
        "FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if row is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    if int(row["deleted"]) != 0 or row["current_chapter_version_id"] is None:
        return False
    return _has_newer_written_chapter(
        connection,
        int(row["book_id"]),
        int(row["id"]),
        int(row["number"]),
    )


def get_chapter(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> dict[str, Any] | None:
    """Lấy thông tin một chương theo id (trả về None nếu không tìm thấy)."""
    cols = _chapter_select_columns(connection)
    cur = connection.execute(
        f"SELECT {cols} FROM chapter WHERE id = ?",
        (chapter_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    data = _chapter_row_to_dict(cur, row)
    data["middle_locked"] = (
        _has_newer_written_chapter(
            connection,
            int(data["book_id"]),
            int(data["id"]),
            int(data["number"]),
        )
        if int(data["deleted"]) == 0 and data["current_chapter_version_id"] is not None
        else False
    )
    return data


def list_chapters(
    connection: sqlite3.Connection,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách các chương của một sách theo number rồi id tăng dần."""
    cols = _chapter_select_columns(connection)
    if include_deleted:
        cur = connection.execute(
            f"SELECT {cols} "
            "FROM chapter WHERE book_id = ? ORDER BY number ASC, id ASC",
            (book_id,),
        )
    else:
        cur = connection.execute(
            f"SELECT {cols} "
            "FROM chapter WHERE book_id = ? AND deleted = 0 ORDER BY number ASC, id ASC",
            (book_id,),
        )
    chapters = [_chapter_row_to_dict(cur, row) for row in cur.fetchall()]
    max_row = connection.execute(
        "SELECT MAX(number) AS max_number "
        "FROM chapter "
        "WHERE book_id = ? AND deleted = 0 AND current_chapter_version_id IS NOT NULL",
        (book_id,),
    ).fetchone()
    max_written_number = (
        int(max_row[0]) if max_row is not None and max_row[0] is not None else None
    )
    for ch in chapters:
        ch["middle_locked"] = bool(
            max_written_number is not None
            and int(ch.get("deleted") or 0) == 0
            and ch.get("current_chapter_version_id") is not None
            and int(ch["number"]) < max_written_number
        )
    return chapters


def update_chapter(
    connection: sqlite3.Connection,
    chapter_id: int,
    title: str | None = None,
    number: int | None = None,
) -> dict[str, Any]:
    """Cập nhật tiêu đề và/hoặc số thứ tự của chương."""
    existing = get_chapter(connection, chapter_id)
    if existing is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    new_title = _validate_title(title) if title is not None else existing["title"]
    new_number = int(number) if number is not None else existing["number"]

    connection.execute(
        "UPDATE chapter SET title = ?, number = ? WHERE id = ?",
        (new_title, new_number, chapter_id),
    )
    connection.commit()
    updated = get_chapter(connection, chapter_id)
    assert updated is not None
    return updated


def update_chapter_story_days(
    connection: sqlite3.Connection,
    chapter_id: int,
    story_day_start: int | None,
    story_day_end: int | None,
) -> dict[str, Any]:
    """Cập nhật ngày truyện bắt đầu và kết thúc của một chương."""
    existing = get_chapter(connection, chapter_id)
    if existing is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    if story_day_start is not None:
        if isinstance(story_day_start, bool) or not isinstance(story_day_start, int):
            from app.api import _tag_error

            raise _tag_error(
                ValueError(f"Ngày truyện không hợp lệ: '{story_day_start}'."),
                "w_ctx_day_invalid",
            )

    if story_day_end is not None:
        if isinstance(story_day_end, bool) or not isinstance(story_day_end, int):
            from app.api import _tag_error

            raise _tag_error(
                ValueError(f"Ngày truyện không hợp lệ: '{story_day_end}'."),
                "w_ctx_day_invalid",
            )

    if story_day_end is not None and story_day_start is None:
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Cần ghi ngày bắt đầu của chương trước ngày kết thúc."),
            "w_ctx_day_need_start",
        )

    if (
        story_day_start is not None
        and story_day_end is not None
        and story_day_end < story_day_start
    ):
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Ngày kết thúc của chương không được trước ngày bắt đầu."),
            "w_ctx_day_order",
        )

    connection.execute(
        "UPDATE chapter SET story_day_start = ?, story_day_end = ? WHERE id = ?",
        (story_day_start, story_day_end, chapter_id),
    )
    connection.commit()

    updated = get_chapter(connection, chapter_id)
    assert updated is not None
    return updated


def _purge_chapter_in_tx(connection: sqlite3.Connection, chapter_id: int) -> None:
    """Xóa hẳn chương cùng toàn bộ phiên bản và sự kiện của chương trong giao dịch hiện có."""
    from app.world.story_event import _purge_story_event_in_tx

    existing = get_chapter(connection, chapter_id)
    if existing is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    connection.execute(
        "UPDATE chapter SET current_chapter_version_id = NULL, summarized_chapter_version_id = NULL WHERE id = ?",
        (chapter_id,),
    )
    connection.execute(
        "DELETE FROM writing_step WHERE writing_run_id IN "
        "(SELECT id FROM writing_run WHERE chapter_id = ?)",
        (chapter_id,),
    )
    connection.execute(
        "DELETE FROM writing_run WHERE chapter_id = ?",
        (chapter_id,),
    )
    connection.execute(
        "DELETE FROM chapter_plan WHERE chapter_id = ?",
        (chapter_id,),
    )
    connection.execute(
        "DELETE FROM scene WHERE chapter_id = ?",
        (chapter_id,),
    )
    connection.execute(
        "DELETE FROM character_scene_trace WHERE chapter_id = ?",
        (chapter_id,),
    )
    event_rows = connection.execute(
        "SELECT id FROM story_event "
        "WHERE chapter_id = ? "
        "OR chapter_version_id IN (SELECT id FROM chapter_version WHERE chapter_id = ?) "
        "ORDER BY id ASC",
        (chapter_id, chapter_id),
    ).fetchall()
    for ev_row in event_rows:
        _purge_story_event_in_tx(connection, int(ev_row[0]))
    connection.execute(
        "DELETE FROM finding WHERE chapter_version_id IN "
        "(SELECT id FROM chapter_version WHERE chapter_id = ?)",
        (chapter_id,),
    )
    connection.execute(
        "DELETE FROM chapter_version WHERE chapter_id = ?",
        (chapter_id,),
    )
    connection.execute(
        "DELETE FROM chapter_context WHERE chapter_id = ?",
        (chapter_id,),
    )
    # bảng mới có cột chapter_id (GĐ3 trở đi) phải được xóa ở đây
    connection.execute(
        "DELETE FROM chapter WHERE id = ?",
        (chapter_id,),
    )


def purge_chapter(connection: sqlite3.Connection, chapter_id: int) -> None:
    """Xóa hẳn chương cùng toàn bộ phiên bản và sự kiện của chương đó."""
    existing = get_chapter(connection, chapter_id)
    if existing is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    try:
        _purge_chapter_in_tx(connection, chapter_id)
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise


def save_chapter_content(
    connection: sqlite3.Connection,
    chapter_id: int,
    content: str,
    source: str = "manual",
    base_chapter_version_id: Any = _UNSET,
) -> dict[str, Any]:
    """Lưu nội dung chương bằng cách thêm một phiên bản mới và trỏ chương vào đó."""
    if source not in _VALID_CHAPTER_VERSION_SOURCES:
        raise ValueError(
            f"Nguồn phiên bản không hợp lệ: '{source}'. "
            f"Chỉ chấp nhận: {', '.join(_VALID_CHAPTER_VERSION_SOURCES)}."
        )

    if base_chapter_version_id is not _UNSET and base_chapter_version_id is not None:
        if isinstance(base_chapter_version_id, bool) or not isinstance(base_chapter_version_id, int):
            raise ValueError("Phiên bản gốc của chương không hợp lệ.")

    norm_content = _to_nfc(content)
    validate_chapter_text_encoding(norm_content)
    digest = hashlib.sha256(norm_content.encode("utf-8")).hexdigest()
    now = _now_iso()
    started_tx = False

    try:
        if not connection.in_transaction:
            connection.execute("BEGIN IMMEDIATE")
            started_tx = True

        row = connection.execute(
            "SELECT id, number, current_chapter_version_id FROM chapter WHERE id = ?",
            (chapter_id,),
        ).fetchone()
        if row is None:
            from app.api import _tag_error

            if started_tx and connection.in_transaction:
                connection.rollback()
            raise _tag_error(
                LookupError(f"Không tìm thấy chương có id={chapter_id}."),
                "er_not_found",
                {"thing_key": "er_thing_chapter"},
            )

        current_cv_id = int(row[2]) if row[2] is not None else None
        if base_chapter_version_id is not _UNSET and current_cv_id != base_chapter_version_id:
            if started_tx and connection.in_transaction:
                connection.rollback()
            raise _ChapterVersionConflictError(
                "Chương đã được lưu phiên bản mới hơn ở nơi khác.",
                current_chapter_version_id=current_cv_id,
                chapter_number=int(row[1]),
            )

        cur = connection.execute(
            "INSERT INTO chapter_version (chapter_id, content, sha256, source, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (chapter_id, norm_content, digest, source, now),
        )
        version_row_id = int(cur.lastrowid)
        connection.execute(
            "UPDATE chapter SET current_chapter_version_id = ? WHERE id = ?",
            (version_row_id, chapter_id),
        )
        connection.commit()
    except Exception:
        if started_tx and connection.in_transaction:
            connection.rollback()
        raise

    new_ver = get_chapter_version(connection, version_row_id)
    assert new_ver is not None
    return new_ver


def list_chapter_versions(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê các phiên bản của một chương theo id tăng dần (cũ -> mới)."""
    cols = _chapter_version_select_columns(connection)
    cur = connection.execute(
        f"SELECT {cols} "
        "FROM chapter_version WHERE chapter_id = ? ORDER BY id ASC",
        (chapter_id,),
    )
    out: list[dict[str, Any]] = []
    for row in cur.fetchall():
        item = _row_to_dict(cur, row)
        item["quality_debt"] = int(item.get("quality_debt") or 0)
        out.append(item)
    return out


def get_chapter_version(
    connection: sqlite3.Connection,
    chapter_version_id: int,
) -> dict[str, Any] | None:
    """Lấy một phiên bản chương theo id (trả về None nếu không tìm thấy)."""
    cols = _chapter_version_select_columns(connection)
    cur = connection.execute(
        f"SELECT {cols} "
        "FROM chapter_version WHERE id = ?",
        (chapter_version_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    item = _row_to_dict(cur, row)
    item["quality_debt"] = int(item.get("quality_debt") or 0)
    return item


def restore_chapter_version(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int,
) -> dict[str, Any]:
    """Khôi phục một phiên bản chương bằng cách tạo phiên bản mới có source='restore'."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    target_ver = get_chapter_version(connection, chapter_version_id)
    if target_ver is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy phiên bản chương có id={chapter_version_id}."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )

    if target_ver["chapter_id"] != chapter_id:
        from app.api import _tag_error

        raise _tag_error(
            ValueError(
                f"Phiên bản id={chapter_version_id} không thuộc về chương id={chapter_id}."
            ),
            "er_stale_page",
        )

    validate_chapter_text_encoding(str(target_ver.get("content") or ""))

    now = _now_iso()
    try:
        cur = connection.execute(
            "INSERT INTO chapter_version (chapter_id, content, sha256, source, created_at) "
            "VALUES (?, ?, ?, 'restore', ?)",
            (chapter_id, target_ver["content"], target_ver["sha256"], now),
        )
        new_ver_id = int(cur.lastrowid)
        connection.execute(
            "UPDATE chapter SET current_chapter_version_id = ? WHERE id = ?",
            (new_ver_id, chapter_id),
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    restored = get_chapter_version(connection, new_ver_id)
    assert restored is not None
    return restored
