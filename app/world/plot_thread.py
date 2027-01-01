"""Quản lý tuyến truyện (plot_thread) dạng cây có thứ tự của một cuốn sách."""

import json
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book
from app.world.timeline import get_latest_chapter_id

VALID_PLOT_THREAD_STATUSES: frozenset[str] = frozenset(
    {
        "planned",
        "active",
        "done",
        "dropped",
    }
)

VALID_PLOT_THREAD_LEVELS: frozenset[str] = frozenset({"main", "sub"})

VALID_PLOT_THREAD_STAKES: frozenset[str] = frozenset({"low", "medium", "high"})

_ALLOWED_CREATE_KEYS: frozenset[str] = frozenset(
    {
        "parent_id",
        "title",
        "content",
        "status",
        "question",
        "level",
        "stakes",
    }
)

_ALLOWED_UPDATE_KEYS: frozenset[str] = frozenset(
    {
        "parent_id",
        "title",
        "content",
        "status",
        "position",
        "question",
        "level",
        "stakes",
        "opened_chapter_number",
        "closed_chapter_number",
    }
)

_PLOT_THREAD_COLUMNS = (
    "id, book_id, parent_id, title, content, status, position, "
    "deleted, deleted_with_parent, question, level, stakes, "
    "opened_chapter_number, closed_chapter_number, last_progress_chapter_number, source"
)

_MAX_TREE_DEPTH = 5


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _get_plot_thread(
    connection: sqlite3.Connection,
    plot_thread_id: int,
) -> dict[str, Any] | None:
    cur = connection.execute(
        f"SELECT {_PLOT_THREAD_COLUMNS} FROM plot_thread WHERE id = ?",
        (plot_thread_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def _validate_title(title: Any) -> str:
    if not isinstance(title, str):
        raise _tag_error(ValueError("Tiêu đề không được để trống."), "th_title_empty")
    normalized = _to_nfc(title).strip()
    if not normalized:
        raise _tag_error(ValueError("Tiêu đề không được để trống."), "th_title_empty")
    if len(normalized) > 200:
        raise _tag_error(ValueError("Tiêu đề tối đa 200 ký tự."), "th_title_long")
    return normalized


def _validate_content(content: Any) -> str:
    if not isinstance(content, str):
        raise _tag_error(ValueError("Nội dung tối đa 10000 ký tự."), "th_content_long")
    normalized = _to_nfc(content).strip()
    if len(normalized) > 10000:
        raise _tag_error(ValueError("Nội dung tối đa 10000 ký tự."), "th_content_long")
    return normalized


def _validate_status(status: Any) -> str:
    if not isinstance(status, str) or status not in VALID_PLOT_THREAD_STATUSES:
        raise ValueError(f"Trạng thái không hợp lệ: '{status}'.")
    return status


def _validate_question(question: Any) -> str:
    if not isinstance(question, str):
        raise _tag_error(
            ValueError("Câu hỏi của tuyến phải là chuỗi, tối đa 1000 ký tự."),
            "th_q_long",
        )
    normalized = _to_nfc(question).strip()
    if len(normalized) > 1000:
        raise _tag_error(
            ValueError("Câu hỏi của tuyến phải là chuỗi, tối đa 1000 ký tự."),
            "th_q_long",
        )
    return normalized


def _validate_level(level: Any) -> str:
    if not isinstance(level, str) or level not in VALID_PLOT_THREAD_LEVELS:
        raise ValueError("Mức tuyến phải là 'main' hoặc 'sub'.")
    return level


def _validate_stakes(stakes: Any) -> str:
    if not isinstance(stakes, str) or stakes not in VALID_PLOT_THREAD_STAKES:
        raise ValueError("Độ nặng phải là 'low', 'medium' hoặc 'high'.")
    return stakes


def _validate_chapter_number(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _tag_error(
            ValueError("Số chương phải là số nguyên từ 1 trở lên hoặc để trống."),
            "th_ch_invalid",
        )
    return int(value)


def _get_latest_chapter_number(
    connection: sqlite3.Connection,
    book_id: int,
) -> int | None:
    latest_id = get_latest_chapter_id(connection, book_id)
    if latest_id is None:
        return None
    row = connection.execute(
        "SELECT number FROM chapter WHERE id = ?",
        (latest_id,),
    ).fetchone()
    return int(row[0]) if row is not None else None


def _max_active_position(
    connection: sqlite3.Connection,
    book_id: int,
    parent_id: int | None,
) -> int:
    row = connection.execute(
        "SELECT MAX(position) FROM plot_thread "
        "WHERE book_id = ? AND parent_id IS ? AND deleted = 0",
        (book_id, parent_id),
    ).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def _load_book_tree_nodes(
    connection: sqlite3.Connection,
    book_id: int,
) -> tuple[dict[int, dict[str, Any]], dict[int | None, list[dict[str, Any]]]]:
    cur = connection.execute(
        "SELECT id, parent_id, deleted, deleted_with_parent "
        "FROM plot_thread WHERE book_id = ?",
        (book_id,),
    )
    nodes_by_id: dict[int, dict[str, Any]] = {}
    children_by_parent: dict[int | None, list[dict[str, Any]]] = {}
    for row in cur.fetchall():
        node = _row_to_dict(cur, row)
        nid = int(node["id"])
        pid = int(node["parent_id"]) if node["parent_id"] is not None else None
        nodes_by_id[nid] = node
        children_by_parent.setdefault(pid, []).append(node)
    return nodes_by_id, children_by_parent


def _get_all_descendants(
    children_by_parent: dict[int | None, list[dict[str, Any]]],
    root_id: int,
) -> set[int]:
    descendants: set[int] = set()
    stack = [int(c["id"]) for c in children_by_parent.get(root_id, [])]
    while stack:
        cid = stack.pop()
        if cid not in descendants:
            descendants.add(cid)
            for child in children_by_parent.get(cid, []):
                stack.append(int(child["id"]))
    return descendants


def _get_subtree_height(
    children_by_parent: dict[int | None, list[dict[str, Any]]],
    root_id: int,
) -> int:
    children = children_by_parent.get(root_id, [])
    if not children:
        return 1
    return 1 + max(
        _get_subtree_height(children_by_parent, int(c["id"])) for c in children
    )


def _get_node_depth(
    nodes_by_id: dict[int, dict[str, Any]],
    node_id: int,
) -> int:
    depth = 0
    current_id: int | None = node_id
    visited: set[int] = set()
    while current_id is not None and current_id not in visited:
        visited.add(current_id)
        depth += 1
        node = nodes_by_id.get(current_id)
        if node is None or node["parent_id"] is None:
            break
        current_id = int(node["parent_id"])
    return depth


def _validate_parent_id(
    connection: sqlite3.Connection,
    book_id: int,
    parent_id: Any,
    item_id: int | None = None,
) -> int | None:
    if parent_id is None:
        return None
    if isinstance(parent_id, bool) or not isinstance(parent_id, int):
        raise ValueError(f"Mục cha không hợp lệ: '{parent_id}'.")

    parent_row = _get_plot_thread(connection, parent_id)
    if parent_row is None or int(parent_row["book_id"]) != book_id:
        raise ValueError(f"Mục cha không hợp lệ: '{parent_id}'.")

    nodes_by_id, children_by_parent = _load_book_tree_nodes(connection, book_id)

    if item_id is not None:
        descendants = _get_all_descendants(children_by_parent, item_id)
        if parent_id == item_id or parent_id in descendants:
            raise _tag_error(
                ValueError(
                    "Không chọn được mục cha là chính mục này hoặc mục con của nó."
                ),
                "er_parent_loop",
            )

    if int(parent_row["deleted"]) != 0:
        raise ValueError(f"Mục cha không hợp lệ: '{parent_id}'.")

    parent_depth = _get_node_depth(nodes_by_id, parent_id)
    branch_height = (
        1
        if item_id is None
        else _get_subtree_height(children_by_parent, item_id)
    )
    if parent_depth + branch_height > _MAX_TREE_DEPTH:
        raise _tag_error(ValueError("Cây tối đa 5 tầng."), "th_depth")

    return parent_id


def list_plot_threads(
    connection: sqlite3.Connection,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách phẳng các tuyến truyện của sách.

    Mặc định chỉ trả các mục chưa xóa (deleted = 0), xếp theo (parent_id — NULL trước, position, id).
    Khi include_deleted=True, trả mục chưa xóa trước (như trên), rồi mục đã xóa theo id.
    """
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if include_deleted:
        cur = connection.execute(
            f"SELECT {_PLOT_THREAD_COLUMNS} FROM plot_thread WHERE book_id = ?",
            (book_id,),
        )
    else:
        cur = connection.execute(
            f"SELECT {_PLOT_THREAD_COLUMNS} FROM plot_thread "
            "WHERE book_id = ? AND deleted = 0",
            (book_id,),
        )
    items = [_row_to_dict(cur, row) for row in cur.fetchall()]
    items.sort(
        key=lambda r: (
            (
                0,
                0 if r["parent_id"] is None else 1,
                int(r["parent_id"]) if r["parent_id"] is not None else 0,
                int(r["position"]),
                int(r["id"]),
            )
            if r["deleted"] == 0
            else (1, 0, 0, 0, int(r["id"]))
        )
    )
    return items


def create_plot_thread(
    connection: sqlite3.Connection,
    book_id: int,
    plot_thread: dict[str, Any],
) -> dict[str, Any]:
    """Tạo một tuyến truyện mới ở cuối danh sách cùng mục cha."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if not isinstance(plot_thread, dict):
        raise ValueError("Dữ liệu tuyến truyện không hợp lệ.")

    for key in plot_thread:
        if key not in _ALLOWED_CREATE_KEYS:
            raise ValueError(f"Trường không hợp lệ trong tuyến truyện: '{key}'.")

    if "title" not in plot_thread:
        raise _tag_error(ValueError("Tiêu đề không được để trống."), "th_title_empty")
    norm_title = _validate_title(plot_thread["title"])

    raw_content = plot_thread.get("content", "")
    norm_content = _validate_content(raw_content)

    raw_status = plot_thread.get("status", "planned")
    status = _validate_status(raw_status)

    norm_question = _validate_question(plot_thread.get("question", ""))
    level = _validate_level(plot_thread.get("level", "sub"))
    stakes = _validate_stakes(plot_thread.get("stakes", "medium"))

    raw_parent_id = plot_thread.get("parent_id")
    parent_id = _validate_parent_id(
        connection, book_id, raw_parent_id, item_id=None
    )

    next_position = _max_active_position(connection, book_id, parent_id) + 1

    cur = connection.execute(
        "INSERT INTO plot_thread ("
        "book_id, parent_id, title, content, status, position, "
        "deleted, deleted_with_parent, question, level, stakes"
        ") VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)",
        (
            book_id,
            parent_id,
            norm_title,
            norm_content,
            status,
            next_position,
            norm_question,
            level,
            stakes,
        ),
    )
    plot_thread_id = int(cur.lastrowid)
    connection.commit()

    created = _get_plot_thread(connection, plot_thread_id)
    assert created is not None
    return created


def update_plot_thread(
    connection: sqlite3.Connection,
    plot_thread_id: int,
    plot_thread: dict[str, Any],
) -> dict[str, Any]:
    """Cập nhật thông tin một tuyến truyện (chỉ sửa các khóa có trong dict)."""
    existing = _get_plot_thread(connection, plot_thread_id)
    if existing is None:
        raise _tag_error(
            LookupError(
                f"Không tìm thấy tuyến truyện có id={plot_thread_id}."
            ),
            "er_not_found",
            {"thing_key": "er_thing_thread"},
        )

    if not isinstance(plot_thread, dict):
        raise ValueError("Dữ liệu tuyến truyện không hợp lệ.")

    for key in plot_thread:
        if key not in _ALLOWED_UPDATE_KEYS:
            raise ValueError(f"Trường không hợp lệ trong tuyến truyện: '{key}'.")

    if not plot_thread:
        return existing

    book_id = int(existing["book_id"])
    updates: dict[str, Any] = {}

    if "title" in plot_thread:
        updates["title"] = _validate_title(plot_thread["title"])

    if "content" in plot_thread:
        updates["content"] = _validate_content(plot_thread["content"])

    if "question" in plot_thread:
        updates["question"] = _validate_question(plot_thread["question"])

    if "level" in plot_thread:
        updates["level"] = _validate_level(plot_thread["level"])

    if "stakes" in plot_thread:
        updates["stakes"] = _validate_stakes(plot_thread["stakes"])

    if "opened_chapter_number" in plot_thread:
        updates["opened_chapter_number"] = _validate_chapter_number(
            plot_thread["opened_chapter_number"]
        )

    if "closed_chapter_number" in plot_thread:
        updates["closed_chapter_number"] = _validate_chapter_number(
            plot_thread["closed_chapter_number"]
        )

    if "status" in plot_thread:
        new_status = _validate_status(plot_thread["status"])
        old_status = existing["status"]
        updates["status"] = new_status
        if new_status != old_status:
            latest_num = _get_latest_chapter_number(connection, book_id)
            if new_status in ("done", "dropped"):
                if (
                    "closed_chapter_number" not in plot_thread
                    and existing["closed_chapter_number"] is None
                    and latest_num is not None
                ):
                    updates["closed_chapter_number"] = latest_num
            elif old_status in ("done", "dropped") and new_status in (
                "planned",
                "active",
            ):
                if "closed_chapter_number" not in plot_thread:
                    updates["closed_chapter_number"] = None
            if (
                new_status == "active"
                and "opened_chapter_number" not in plot_thread
                and existing["opened_chapter_number"] is None
                and latest_num is not None
            ):
                updates["opened_chapter_number"] = latest_num

    changing_parent = False
    if "parent_id" in plot_thread:
        raw_parent_id = plot_thread["parent_id"]
        is_same_parent = (
            not isinstance(raw_parent_id, bool)
            and raw_parent_id == existing["parent_id"]
        )
        changing_parent = not is_same_parent

    has_position = "position" in plot_thread

    if changing_parent and has_position:
        raise ValueError("Đổi mục cha và đổi thứ tự làm riêng từng lần.")

    new_parent_id: int | None = existing["parent_id"]
    if changing_parent:
        if existing["deleted"] == 1:
            raise _tag_error(
                ValueError("Lấy lại mục này trước khi đổi mục cha."),
                "er_trashed",
                {"thing": "tuyến này"},
            )
        new_parent_id = _validate_parent_id(
            connection,
            book_id,
            plot_thread["parent_id"],
            item_id=plot_thread_id,
        )
        updates["parent_id"] = new_parent_id

    new_pos: int | None = None
    if has_position:
        if existing["deleted"] == 1:
            raise _tag_error(
                ValueError("Lấy lại tuyến truyện trước khi đổi thứ tự."),
                "er_trashed",
                {"thing": "tuyến này"},
            )
        raw_pos = plot_thread["position"]
        active_count = _max_active_position(
            connection, book_id, existing["parent_id"]
        )
        if (
            isinstance(raw_pos, bool)
            or not isinstance(raw_pos, int)
            or raw_pos < 1
            or raw_pos > active_count
        ):
            raise _tag_error(
                ValueError(
                    f"Vị trí tuyến truyện phải nằm trong khoảng 1..{active_count}."
                ),
                "er_stale_page",
            )
        new_pos = int(raw_pos)
        updates["position"] = new_pos

    if not updates:
        return existing

    old_parent_id = existing["parent_id"]
    old_pos = int(existing["position"])

    try:
        if changing_parent:
            dest_pos = _max_active_position(connection, book_id, new_parent_id) + 1
            updates["position"] = dest_pos
            connection.execute(
                "UPDATE plot_thread SET position = position - 1 "
                "WHERE book_id = ? AND parent_id IS ? AND deleted = 0 AND position > ?",
                (book_id, old_parent_id, old_pos),
            )
        elif new_pos is not None:
            if new_pos < old_pos:
                connection.execute(
                    "UPDATE plot_thread SET position = position + 1 "
                    "WHERE book_id = ? AND parent_id IS ? AND deleted = 0 "
                    "AND position >= ? AND position < ?",
                    (book_id, old_parent_id, new_pos, old_pos),
                )
            elif new_pos > old_pos:
                connection.execute(
                    "UPDATE plot_thread SET position = position - 1 "
                    "WHERE book_id = ? AND parent_id IS ? AND deleted = 0 "
                    "AND position > ? AND position <= ?",
                    (book_id, old_parent_id, old_pos, new_pos),
                )

        set_clauses: list[str] = []
        params: list[Any] = []
        for col, val in updates.items():
            set_clauses.append(f"{col} = ?")
            params.append(val)
        params.append(plot_thread_id)

        connection.execute(
            f"UPDATE plot_thread SET {', '.join(set_clauses)} WHERE id = ?",
            params,
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_plot_thread(connection, plot_thread_id)
    assert updated is not None
    return updated


def delete_plot_thread(
    connection: sqlite3.Connection,
    plot_thread_id: int,
) -> dict[str, Any]:
    """Đưa tuyến truyện và cả nhánh con cháu vào thùng rác, dồn thứ tự mục cùng cha."""
    existing = _get_plot_thread(connection, plot_thread_id)
    if existing is None:
        raise _tag_error(
            LookupError(
                f"Không tìm thấy tuyến truyện có id={plot_thread_id}."
            ),
            "er_not_found",
            {"thing_key": "er_thing_thread"},
        )

    if existing["deleted"] == 1:
        return existing

    book_id = int(existing["book_id"])
    old_parent_id = existing["parent_id"]
    old_pos = int(existing["position"])
    _, children_by_parent = _load_book_tree_nodes(connection, book_id)
    descendants = _get_all_descendants(children_by_parent, plot_thread_id)

    try:
        connection.execute(
            "UPDATE plot_thread SET deleted = 1, deleted_with_parent = 0 "
            "WHERE id = ?",
            (plot_thread_id,),
        )
        if descendants:
            sorted_desc = sorted(descendants)
            placeholders = ", ".join("?" for _ in sorted_desc)
            connection.execute(
                f"UPDATE plot_thread SET deleted = 1, deleted_with_parent = 1 "
                f"WHERE id IN ({placeholders}) AND deleted = 0",
                sorted_desc,
            )
        connection.execute(
            "UPDATE plot_thread SET position = position - 1 "
            "WHERE book_id = ? AND parent_id IS ? AND deleted = 0 AND position > ?",
            (book_id, old_parent_id, old_pos),
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_plot_thread(connection, plot_thread_id)
    assert updated is not None
    return updated


def undelete_plot_thread(
    connection: sqlite3.Connection,
    plot_thread_id: int,
) -> dict[str, Any]:
    """Lấy lại tuyến truyện về cuối danh sách cùng cha, kéo theo nhánh con đi cùng."""
    existing = _get_plot_thread(connection, plot_thread_id)
    if existing is None:
        raise _tag_error(
            LookupError(
                f"Không tìm thấy tuyến truyện có id={plot_thread_id}."
            ),
            "er_not_found",
            {"thing_key": "er_thing_thread"},
        )

    if existing["deleted"] == 0:
        return existing

    if existing["parent_id"] is not None:
        parent_row = _get_plot_thread(connection, int(existing["parent_id"]))
        if parent_row is not None and parent_row["deleted"] == 1:
            raise _tag_error(ValueError("Lấy lại mục cha trước."), "er_parent_trashed")

    book_id = int(existing["book_id"])
    parent_id = existing["parent_id"]
    new_pos = _max_active_position(connection, book_id, parent_id) + 1

    _, children_by_parent = _load_book_tree_nodes(connection, book_id)
    desc_ids_to_undelete: list[int] = []
    stack = list(children_by_parent.get(plot_thread_id, []))
    while stack:
        child = stack.pop()
        if child["deleted"] == 1 and child["deleted_with_parent"] == 1:
            cid = int(child["id"])
            desc_ids_to_undelete.append(cid)
            stack.extend(children_by_parent.get(cid, []))

    try:
        connection.execute(
            "UPDATE plot_thread SET deleted = 0, deleted_with_parent = 0, "
            "position = ? WHERE id = ?",
            (new_pos, plot_thread_id),
        )
        if desc_ids_to_undelete:
            placeholders = ", ".join("?" for _ in desc_ids_to_undelete)
            connection.execute(
                f"UPDATE plot_thread SET deleted = 0, deleted_with_parent = 0 "
                f"WHERE id IN ({placeholders})",
                desc_ids_to_undelete,
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_plot_thread(connection, plot_thread_id)
    assert updated is not None
    return updated


def _purge_plot_thread_in_tx(
    connection: sqlite3.Connection,
    plot_thread_id: int,
) -> bool:
    """Xóa hẳn tuyến truyện cùng mọi con cháu trong giao dịch hiện có (không kiểm thùng rác, không commit)."""
    existing = _get_plot_thread(connection, plot_thread_id)
    if existing is None:
        return False

    book_id = int(existing["book_id"])
    _, children_by_parent = _load_book_tree_nodes(connection, book_id)
    descendants = _get_all_descendants(children_by_parent, plot_thread_id)
    all_ids = [plot_thread_id, *sorted(descendants)]

    if existing["deleted"] == 0:
        connection.execute(
            "UPDATE plot_thread SET position = position - 1 "
            "WHERE book_id = ? AND parent_id IS ? AND deleted = 0 "
            "AND position > ?",
            (book_id, existing["parent_id"], int(existing["position"])),
        )
    elif existing["deleted_with_parent"] == 1:
        connection.execute(
            "UPDATE plot_thread SET position = position - 1 "
            "WHERE book_id = ? AND parent_id IS ? AND deleted = 1 "
            "AND deleted_with_parent = 1 AND position > ?",
            (book_id, existing["parent_id"], int(existing["position"])),
        )
    placeholders = ", ".join("?" for _ in all_ids)
    connection.execute(
        f"UPDATE plot_thread SET parent_id = NULL WHERE id IN ({placeholders})",
        all_ids,
    )
    connection.execute(
        f"DELETE FROM plot_thread WHERE id IN ({placeholders})",
        all_ids,
    )
    return True


def purge_plot_thread(
    connection: sqlite3.Connection,
    plot_thread_id: int,
) -> None:
    """Xóa hẳn một tuyến truyện đang ở thùng rác cùng mọi con cháu của nó."""
    existing = _get_plot_thread(connection, plot_thread_id)
    if existing is None:
        raise _tag_error(
            LookupError(
                f"Không tìm thấy tuyến truyện có id={plot_thread_id}."
            ),
            "er_not_found",
            {"thing_key": "er_thing_thread"},
        )

    if existing["deleted"] == 0:
        raise _tag_error(
            ValueError("Chỉ xóa hẳn được mục đang ở thùng rác."),
            "er_purge_not_trashed",
            {"thing": "tuyến này"},
        )

    try:
        _purge_plot_thread_in_tx(connection, plot_thread_id)
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise


def _extract_outline_thread_ids(outline_json_raw: Any) -> set[int]:
    """Lấy tập mã tuyến (số nguyên >= 1) được nhắc trong beats[].threads của dàn ý JSON."""
    if not outline_json_raw:
        return set()
    try:
        outline_obj = (
            json.loads(outline_json_raw)
            if isinstance(outline_json_raw, str)
            else outline_json_raw
        )
    except (json.JSONDecodeError, TypeError):
        return set()

    if not isinstance(outline_obj, dict):
        return set()

    thread_ids: set[int] = set()
    scenes = outline_obj.get("scenes")
    if isinstance(scenes, list):
        for scene in scenes:
            if not isinstance(scene, dict):
                continue
            beats = scene.get("beats")
            if not isinstance(beats, list):
                continue
            for beat in beats:
                if not isinstance(beat, dict):
                    continue
                threads = beat.get("threads")
                if not isinstance(threads, list):
                    continue
                for item in threads:
                    if not isinstance(item, str) or not item.startswith("T-"):
                        continue
                    id_part = item[2:]
                    if id_part.isdigit():
                        tid = int(id_part)
                        if tid >= 1:
                            thread_ids.add(tid)
    return thread_ids


def _collect_plot_thread_progress_chapters(
    connection: sqlite3.Connection,
    book_id: int,
) -> tuple[dict[int, set[int]], set[int]]:
    """Đọc một lượt chương còn trong sách và những tuyến được dàn ý nhắc tới."""
    rows = connection.execute(
        "SELECT c.number, cp.outline_json "
        "FROM chapter c "
        "LEFT JOIN chapter_plan cp ON cp.chapter_id = c.id "
        "WHERE c.book_id = ? AND c.deleted = 0",
        (book_id,),
    ).fetchall()
    by_thread: dict[int, set[int]] = {}
    chapter_numbers: set[int] = set()
    for row in rows:
        ch_num = int(row["number"])
        chapter_numbers.add(ch_num)
        for tid in _extract_outline_thread_ids(row["outline_json"]):
            by_thread.setdefault(tid, set()).add(ch_num)
    return by_thread, chapter_numbers


def _get_latest_written_chapter_number(
    connection: sqlite3.Connection,
    book_id: int,
) -> int:
    """Số chương lớn nhất có chính văn (chưa xóa); trả 0 nếu chưa có chương nào có chữ."""
    row = connection.execute(
        "SELECT MAX(number) FROM chapter "
        "WHERE book_id = ? AND deleted = 0 AND current_chapter_version_id IS NOT NULL",
        (book_id,),
    ).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def record_plot_thread_progress(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> None:
    """Ghi nhận tiến độ các tuyến truyện được nhắc trong dàn ý đã lưu của chương."""
    chap_row = connection.execute(
        "SELECT id, book_id, number FROM chapter WHERE id = ? AND deleted = 0",
        (chapter_id,),
    ).fetchone()
    if chap_row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(chap_row["book_id"])
    chapter_number = int(chap_row["number"])

    plan_row = connection.execute(
        "SELECT outline_json FROM chapter_plan WHERE chapter_id = ?",
        (chapter_id,),
    ).fetchone()
    if plan_row is None or not plan_row["outline_json"]:
        return

    thread_ids = _extract_outline_thread_ids(plan_row["outline_json"])
    if not thread_ids:
        return

    for tid in sorted(thread_ids):
        row = connection.execute(
            "SELECT id, book_id, status, deleted, "
            "opened_chapter_number, last_progress_chapter_number "
            "FROM plot_thread WHERE id = ?",
            (tid,),
        ).fetchone()
        if row is None:
            continue
        if int(row["book_id"]) != book_id or int(row["deleted"]) != 0:
            continue
        if row["status"] not in ("planned", "active"):
            continue

        old_last = row["last_progress_chapter_number"]
        new_last = (
            chapter_number
            if old_last is None
            else max(int(old_last), chapter_number)
        )
        old_opened = row["opened_chapter_number"]
        new_opened = chapter_number if old_opened is None else int(old_opened)
        new_status = "active" if row["status"] == "planned" else row["status"]

        connection.execute(
            "UPDATE plot_thread "
            "SET last_progress_chapter_number = ?, opened_chapter_number = ?, status = ? "
            "WHERE id = ?",
            (new_last, new_opened, new_status, tid),
        )

    connection.commit()


def _resolve_plot_thread_limits(preset: dict[str, Any]) -> dict[str, int]:
    from app.preset import DEFAULT_PRESET

    defaults = dict(DEFAULT_PRESET["plot_thread_limits"])
    raw = preset.get("plot_thread_limits")
    if isinstance(raw, dict):
        for key, default_val in defaults.items():
            val = raw.get(key)
            if not isinstance(val, bool) and isinstance(val, int) and val >= 1:
                defaults[key] = int(val)
            else:
                defaults[key] = int(default_val)
    return defaults


def get_plot_thread_health(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int | None = None,
) -> dict[str, Any]:
    """Tính danh sách tuyến ngủ quên và cảnh báo số tuyến đang chạy của sách."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if chapter_number is not None:
        if (
            isinstance(chapter_number, bool)
            or not isinstance(chapter_number, int)
            or chapter_number < 0
        ):
            raise ValueError("Số chương phải là số nguyên từ 0 trở lên.")
        target_chapter = int(chapter_number)
    else:
        latest_num = _get_latest_chapter_number(connection, book_id)
        target_chapter = latest_num if latest_num is not None else 0

    from app.preset import get_effective_preset

    preset = get_effective_preset(connection, book_id)
    plot_density = str(preset.get("plot_density") or "balanced")
    if plot_density not in ("slice_of_life", "balanced", "driven"):
        plot_density = "balanced"
    limits = _resolve_plot_thread_limits(preset)

    main_rest_limit = limits[f"main_rest_{plot_density}"]
    sub_rest_limit = limits["sub_rest"]
    main_open_cap = limits["main_open_cap"]
    sub_open_cap = limits["sub_open_cap"]

    threads = list_plot_threads(connection, book_id, include_deleted=False)

    active_main_count = 0
    active_sub_count = 0
    dormant: list[dict[str, Any]] = []

    for pt in threads:
        if pt.get("status") != "active":
            continue
        level = str(pt.get("level") or "sub")
        if level == "main":
            active_main_count += 1
        else:
            active_sub_count += 1

        anchor = pt.get("last_progress_chapter_number")
        if anchor is None:
            anchor = pt.get("opened_chapter_number")
        if anchor is None:
            continue

        rest_chapters = target_chapter - int(anchor) - 1
        limit = main_rest_limit if level == "main" else sub_rest_limit
        if rest_chapters >= limit:
            dormant.append(
                {
                    "plot_thread_id": int(pt["id"]),
                    "title": pt["title"],
                    "level": level,
                    "rest_chapters": rest_chapters,
                    "limit": limit,
                }
            )

    dormant.sort(
        key=lambda item: (
            0 if item["level"] == "main" else 1,
            -int(item["rest_chapters"]),
            int(item["plot_thread_id"]),
        )
    )

    warnings: list[dict[str, str]] = []
    if active_main_count > main_open_cap:
        warnings.append(
            {
                "code": "thread_count",
                "message": (
                    f"Đang có {active_main_count} tuyến chính đang chạy "
                    f"(nên không quá {main_open_cap}). Cân nhắc gộp hoặc khép bớt một tuyến chính."
                ),
            }
        )
    if active_sub_count > sub_open_cap:
        warnings.append(
            {
                "code": "thread_count",
                "message": (
                    f"Đang có {active_sub_count} tuyến phụ đang chạy "
                    f"(nên không quá {sub_open_cap}). Cân nhắc khép bớt tuyến phụ đã xong việc."
                ),
            }
        )

    next_chapter_number = _get_latest_written_chapter_number(connection, book_id) + 1
    overdue: list[dict[str, Any]] = []
    for pt in threads:
        if pt.get("status") != "active":
            continue
        closed_num = pt.get("closed_chapter_number")
        if closed_num is not None and int(closed_num) < next_chapter_number:
            overdue.append(
                {
                    "plot_thread_id": int(pt["id"]),
                    "title": pt["title"],
                    "level": str(pt.get("level") or "sub"),
                    "closed_chapter_number": int(closed_num),
                    "overdue_chapters": next_chapter_number - int(closed_num),
                }
            )
    overdue.sort(
        key=lambda item: (
            0 if item["level"] == "main" else 1,
            -int(item["overdue_chapters"]),
            int(item["plot_thread_id"]),
        )
    )

    return {
        "chapter_number": target_chapter,
        "next_chapter_number": next_chapter_number,
        "dormant": dormant,
        "overdue": overdue,
        "warnings": warnings,
    }


def build_arc_close_report(
    connection: sqlite3.Connection,
    plot_unit_id: int,
) -> dict[str, Any]:
    """Lập báo cáo tuyến truyện khi đóng một arc (chỉ báo, không chặn)."""
    unit_row = connection.execute(
        "SELECT id, book_id, level FROM plot_unit WHERE id = ?",
        (plot_unit_id,),
    ).fetchone()
    if unit_row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy đơn vị truyện có id={plot_unit_id}."),
            "er_not_found",
            {"thing_key": "er_thing_unit"},
        )
    if unit_row["level"] != "arc":
        raise ValueError("Báo cáo đóng chỉ có cho arc.")

    book_id = int(unit_row["book_id"])

    range_row = connection.execute(
        "SELECT MIN(c.number) AS min_num, MAX(c.number) AS max_num "
        "FROM chapter c "
        "JOIN plot_unit pu ON c.plot_unit_id = pu.id "
        "WHERE pu.parent_id = ? AND pu.level = 'act' "
        "AND c.book_id = ? AND c.deleted = 0",
        (plot_unit_id, book_id),
    ).fetchone()
    min_num: int | None = (
        int(range_row["min_num"])
        if range_row is not None and range_row["min_num"] is not None
        else None
    )
    max_num: int | None = (
        int(range_row["max_num"])
        if range_row is not None and range_row["max_num"] is not None
        else None
    )

    threads = list_plot_threads(connection, book_id, include_deleted=False)
    threads.sort(key=lambda pt: int(pt["id"]))

    open_threads: list[dict[str, Any]] = []
    opened_in_arc = 0
    closed_in_arc = 0

    for pt in threads:
        if pt.get("status") in ("planned", "active"):
            open_threads.append(
                {
                    "plot_thread_id": int(pt["id"]),
                    "title": pt["title"],
                    "level": pt["level"],
                }
            )
        if min_num is not None and max_num is not None:
            opened_num = pt.get("opened_chapter_number")
            if opened_num is not None and min_num <= int(opened_num) <= max_num:
                opened_in_arc += 1
            closed_num = pt.get("closed_chapter_number")
            if closed_num is not None and min_num <= int(closed_num) <= max_num:
                closed_in_arc += 1

    from app.world.foreshadow import _display_foreshadow_label, list_foreshadows

    debts = list_foreshadows(connection, book_id, include_deleted=False)
    open_major_debts = [
        {
            "foreshadow_id": int(fs["id"]),
            "label": _display_foreshadow_label(fs),
        }
        for fs in debts
        if fs["weight"] == "major" and fs["status"] in ("open", "partially")
    ]

    return {
        "open_threads": open_threads,
        "opened_in_arc": opened_in_arc,
        "closed_in_arc": closed_in_arc,
        "open_major_debts": open_major_debts,
    }
