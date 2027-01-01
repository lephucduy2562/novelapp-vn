"""Quản lý sổ thiết lập (lore_entry) dạng cây của một cuốn sách."""

import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book
from app.world import author_edit

_ALLOWED_LORE_ENTRY_KEYS: frozenset[str] = frozenset(
    {
        "parent_id",
        "title",
        "content",
        "always_include",
        "author_only",
    }
)

_MAX_TREE_DEPTH = 5


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _get_lore_entry(
    connection: sqlite3.Connection,
    lore_entry_id: int,
) -> dict[str, Any] | None:
    cur = connection.execute(
        "SELECT id, book_id, parent_id, title, content, always_include, "
        "author_only, deleted, deleted_with_parent "
        "FROM lore_entry WHERE id = ?",
        (lore_entry_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def _validate_title(title: Any) -> str:
    if not isinstance(title, str):
        raise _tag_error(ValueError("Tiêu đề không được để trống."), "lr_title_empty")
    normalized = _to_nfc(title).strip()
    if not normalized:
        raise _tag_error(ValueError("Tiêu đề không được để trống."), "lr_title_empty")
    if len(normalized) > 200:
        raise _tag_error(ValueError("Tiêu đề tối đa 200 ký tự."), "lr_title_long")
    return normalized


def _validate_content(content: Any) -> str:
    if not isinstance(content, str):
        raise _tag_error(ValueError("Nội dung tối đa 10000 ký tự."), "lr_content_long")
    normalized = _to_nfc(content).strip()
    if len(normalized) > 10000:
        raise _tag_error(ValueError("Nội dung tối đa 10000 ký tự."), "lr_content_long")
    return normalized


def _validate_always_include(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int) and value in (0, 1):
        return value
    raise ValueError(f"Luôn đưa vào AI không hợp lệ: '{value}'.")


def _normalize_author_only(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int) and value in (0, 1):
        return value
    raise ValueError("Cờ bí mật của tác giả không hợp lệ.")


def _load_book_tree_nodes(
    connection: sqlite3.Connection,
    book_id: int,
) -> tuple[dict[int, dict[str, Any]], dict[int | None, list[dict[str, Any]]]]:
    cur = connection.execute(
        "SELECT id, parent_id, deleted, deleted_with_parent "
        "FROM lore_entry WHERE book_id = ?",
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

    parent_row = _get_lore_entry(connection, parent_id)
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
        raise _tag_error(ValueError("Cây tối đa 5 tầng."), "lr_depth")

    return parent_id


def list_lore_entries(
    connection: sqlite3.Connection,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách phẳng các mục sổ thiết lập của sách.

    Mặc định chỉ trả các mục chưa xóa (deleted = 0), xếp theo (title.casefold(), id).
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
            "SELECT id, book_id, parent_id, title, content, always_include, "
            "author_only, deleted, deleted_with_parent "
            "FROM lore_entry WHERE book_id = ?",
            (book_id,),
        )
    else:
        cur = connection.execute(
            "SELECT id, book_id, parent_id, title, content, always_include, "
            "author_only, deleted, deleted_with_parent "
            "FROM lore_entry WHERE book_id = ? AND deleted = 0",
            (book_id,),
        )
    items = [_row_to_dict(cur, row) for row in cur.fetchall()]
    items.sort(
        key=lambda r: (
            (0, r["title"].casefold(), int(r["id"]))
            if r["deleted"] == 0
            else (1, "", int(r["id"]))
        )
    )
    return items


def create_lore_entry(
    connection: sqlite3.Connection,
    book_id: int,
    lore_entry: dict[str, Any],
    *,
    _manual: bool = False,
    _commit: bool = True,
) -> dict[str, Any]:
    """Tạo một mục sổ thiết lập mới cho cuốn sách."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if not isinstance(lore_entry, dict):
        raise ValueError("Dữ liệu sổ thiết lập không hợp lệ.")

    for key in lore_entry:
        if key not in _ALLOWED_LORE_ENTRY_KEYS:
            raise ValueError(f"Trường không hợp lệ trong sổ thiết lập: '{key}'.")

    if "title" not in lore_entry:
        raise _tag_error(ValueError("Tiêu đề không được để trống."), "lr_title_empty")
    norm_title = _validate_title(lore_entry["title"])

    raw_content = lore_entry.get("content", "")
    norm_content = _validate_content(raw_content)

    raw_always = lore_entry.get("always_include", 0)
    always_include = _validate_always_include(raw_always)

    raw_author_only = lore_entry.get("author_only", 0)
    author_only = _normalize_author_only(raw_author_only)

    raw_parent_id = lore_entry.get("parent_id")
    parent_id = _validate_parent_id(
        connection, book_id, raw_parent_id, item_id=None
    )

    try:
        cur = connection.execute(
            "INSERT INTO lore_entry ("
            "book_id, parent_id, title, content, always_include, author_only, "
            "deleted, deleted_with_parent"
            ") VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
            (
                book_id,
                parent_id,
                norm_title,
                norm_content,
                always_include,
                author_only,
            ),
        )
        lore_entry_id = int(cur.lastrowid)
        created = _get_lore_entry(connection, lore_entry_id)
        assert created is not None
        if _manual:
            author_edit._record_edit(
                connection,
                book_id,
                "lore_entry",
                lore_entry_id,
                "create",
                None,
                created,
            )
        if _commit:
            connection.commit()
    except Exception:
        if _commit and connection.in_transaction:
            connection.rollback()
        raise

    return created


def update_lore_entry(
    connection: sqlite3.Connection,
    lore_entry_id: int,
    lore_entry: dict[str, Any],
    *,
    _action: str | None = None,
    _restored_from_id: int | None = None,
    _commit: bool = True,
) -> dict[str, Any]:
    """Cập nhật thông tin một mục sổ thiết lập (chỉ sửa các khóa có trong dict)."""
    existing = _get_lore_entry(connection, lore_entry_id)
    if existing is None:
        raise _tag_error(
            LookupError(
                f"Không tìm thấy mục sổ thiết lập có id={lore_entry_id}."
            ),
            "er_not_found",
            {"thing_key": "er_thing_lore"},
        )

    if not isinstance(lore_entry, dict):
        raise ValueError("Dữ liệu sổ thiết lập không hợp lệ.")

    for key in lore_entry:
        if key not in _ALLOWED_LORE_ENTRY_KEYS:
            raise ValueError(f"Trường không hợp lệ trong sổ thiết lập: '{key}'.")

    if not lore_entry:
        return existing

    book_id = int(existing["book_id"])
    updates: dict[str, Any] = {}

    if "title" in lore_entry:
        updates["title"] = _validate_title(lore_entry["title"])

    if "content" in lore_entry:
        updates["content"] = _validate_content(lore_entry["content"])

    if "always_include" in lore_entry:
        updates["always_include"] = _validate_always_include(
            lore_entry["always_include"]
        )

    if "author_only" in lore_entry:
        updates["author_only"] = _normalize_author_only(
            lore_entry["author_only"]
        )

    if "parent_id" in lore_entry:
        raw_parent_id = lore_entry["parent_id"]
        is_same_parent = (
            not isinstance(raw_parent_id, bool)
            and raw_parent_id == existing["parent_id"]
        )
        if not is_same_parent:
            if existing["deleted"] == 1:
                raise _tag_error(
                    ValueError("Lấy lại mục này trước khi đổi mục cha."),
                    "er_trashed",
                    {"thing": "mục này"},
                )
            updates["parent_id"] = _validate_parent_id(
                connection,
                book_id,
                raw_parent_id,
                item_id=lore_entry_id,
            )

    if not updates:
        return existing

    changed_cols = [
        col
        for col in author_edit._LORE_ENTRY_FIELDS
        if col in updates and updates[col] != existing.get(col)
    ]
    if not changed_cols:
        return existing

    set_clauses: list[str] = []
    params: list[Any] = []
    for col, val in updates.items():
        set_clauses.append(f"{col} = ?")
        params.append(val)
    params.append(lore_entry_id)

    try:
        connection.execute(
            f"UPDATE lore_entry SET {', '.join(set_clauses)} WHERE id = ?",
            params,
        )
        if _action:
            for col in changed_cols:
                author_edit._record_edit(
                    connection,
                    book_id,
                    "lore_entry",
                    lore_entry_id,
                    _action,
                    existing.get(col),
                    updates[col],
                    field=col,
                    restored_from_id=_restored_from_id,
                )
        if _commit:
            connection.commit()
    except Exception:
        if _commit and connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_lore_entry(connection, lore_entry_id)
    assert updated is not None
    return updated


def delete_lore_entry(
    connection: sqlite3.Connection,
    lore_entry_id: int,
    *,
    _manual: bool = False,
) -> dict[str, Any]:
    """Đưa mục sổ thiết lập và toàn bộ nhánh con cháu vào thùng rác."""
    existing = _get_lore_entry(connection, lore_entry_id)
    if existing is None:
        raise _tag_error(
            LookupError(
                f"Không tìm thấy mục sổ thiết lập có id={lore_entry_id}."
            ),
            "er_not_found",
            {"thing_key": "er_thing_lore"},
        )

    if existing["deleted"] == 1:
        return existing

    book_id = int(existing["book_id"])
    _, children_by_parent = _load_book_tree_nodes(connection, book_id)
    descendants = _get_all_descendants(children_by_parent, lore_entry_id)

    try:
        connection.execute(
            "UPDATE lore_entry SET deleted = 1, deleted_with_parent = 0 "
            "WHERE id = ?",
            (lore_entry_id,),
        )
        if descendants:
            sorted_desc = sorted(descendants)
            placeholders = ", ".join("?" for _ in sorted_desc)
            connection.execute(
                f"UPDATE lore_entry SET deleted = 1, deleted_with_parent = 1 "
                f"WHERE id IN ({placeholders}) AND deleted = 0",
                sorted_desc,
            )
        after = _get_lore_entry(connection, lore_entry_id)
        assert after is not None
        if _manual:
            author_edit._record_edit(
                connection,
                book_id,
                "lore_entry",
                lore_entry_id,
                "delete",
                existing,
                after,
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_lore_entry(connection, lore_entry_id)
    assert updated is not None
    return updated


def undelete_lore_entry(
    connection: sqlite3.Connection,
    lore_entry_id: int,
    *,
    _manual: bool = False,
) -> dict[str, Any]:
    """Lấy lại mục sổ thiết lập từ thùng rác cùng các mục con đã đi theo nó."""
    existing = _get_lore_entry(connection, lore_entry_id)
    if existing is None:
        raise _tag_error(
            LookupError(
                f"Không tìm thấy mục sổ thiết lập có id={lore_entry_id}."
            ),
            "er_not_found",
            {"thing_key": "er_thing_lore"},
        )

    if existing["deleted"] == 0:
        return existing

    if existing["parent_id"] is not None:
        parent_row = _get_lore_entry(connection, int(existing["parent_id"]))
        if parent_row is not None and parent_row["deleted"] == 1:
            raise _tag_error(ValueError("Lấy lại mục cha trước."), "er_parent_trashed")

    book_id = int(existing["book_id"])
    _, children_by_parent = _load_book_tree_nodes(connection, book_id)

    ids_to_undelete: list[int] = [lore_entry_id]
    stack = list(children_by_parent.get(lore_entry_id, []))
    while stack:
        child = stack.pop()
        if child["deleted"] == 1 and child["deleted_with_parent"] == 1:
            cid = int(child["id"])
            ids_to_undelete.append(cid)
            stack.extend(children_by_parent.get(cid, []))

    try:
        placeholders = ", ".join("?" for _ in ids_to_undelete)
        connection.execute(
            f"UPDATE lore_entry SET deleted = 0, deleted_with_parent = 0 "
            f"WHERE id IN ({placeholders})",
            ids_to_undelete,
        )
        after = _get_lore_entry(connection, lore_entry_id)
        assert after is not None
        if _manual:
            author_edit._record_edit(
                connection,
                book_id,
                "lore_entry",
                lore_entry_id,
                "restore",
                existing,
                after,
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_lore_entry(connection, lore_entry_id)
    assert updated is not None
    return updated


def purge_lore_entry(
    connection: sqlite3.Connection,
    lore_entry_id: int,
) -> None:
    """Xóa hẳn một mục sổ thiết lập đang ở thùng rác cùng mọi con cháu của nó."""
    existing = _get_lore_entry(connection, lore_entry_id)
    if existing is None:
        raise _tag_error(
            LookupError(
                f"Không tìm thấy mục sổ thiết lập có id={lore_entry_id}."
            ),
            "er_not_found",
            {"thing_key": "er_thing_lore"},
        )

    if existing["deleted"] == 0:
        raise _tag_error(
            ValueError("Chỉ xóa hẳn được mục đang ở thùng rác."),
            "er_purge_not_trashed",
            {"thing": "mục này"},
        )

    book_id = int(existing["book_id"])
    _, children_by_parent = _load_book_tree_nodes(connection, book_id)
    descendants = _get_all_descendants(children_by_parent, lore_entry_id)
    all_ids = [lore_entry_id, *sorted(descendants)]

    try:
        placeholders = ", ".join("?" for _ in all_ids)
        connection.execute(
            f"DELETE FROM author_edit WHERE target_table = 'lore_entry' AND target_id IN ({placeholders})",
            all_ids,
        )
        author_edit._detach_removed_ids(connection, "lore_entry", "parent_id", all_ids)
        connection.execute(
            f"DELETE FROM lore_entry WHERE id IN ({placeholders})",
            all_ids,
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
