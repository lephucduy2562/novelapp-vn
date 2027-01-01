"""Quản lý đơn vị cốt truyện (plot_unit): arc và hồi của một cuốn sách."""

import hashlib
import json
import re
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book, get_chapter
from app.world.story_event import refresh_story_event_status

VALID_PLOT_UNIT_LEVELS: frozenset[str] = frozenset({"arc", "act"})
VALID_PLOT_UNIT_STATUSES: frozenset[str] = frozenset(
    {"planned", "active", "closed"}
)

_ALLOWED_CREATE_KEYS: frozenset[str] = frozenset(
    {
        "level",
        "parent_id",
        "title",
        "purpose",
        "start_state",
        "end_state",
        "turn",
        "planned_chapters",
        "stage_notes",
        "cast_json",
    }
)

_ALLOWED_UPDATE_KEYS: frozenset[str] = frozenset(
    {
        "title",
        "purpose",
        "start_state",
        "end_state",
        "turn",
        "planned_chapters",
        "stage_notes",
        "cast_json",
    }
)

_TEXT_FIELD_SPECS: dict[str, tuple[str, int]] = {
    "title": ("Tên", 200),
    "purpose": ("Mục đích", 2000),
    "start_state": ("Mở đầu ở tình thế", 2000),
    "end_state": ("Kết ở tình thế", 2000),
    "turn": ("Điểm ngoặt", 2000),
    "stage_notes": ("Các chặng", 3000),
}


# Phần số ở đầu tên, ví dụ "Hồi 1: " hay "Arc II - ". Chữ số thì bỏ luôn; số La Mã và chữ "một" tới
# "mười" chỉ bỏ khi ngay sau là dấu ngăn hoặc hết tên. Phải khớp với _UI_UNIT_PREFIX ở web/js/ui_text.js.
_UNIT_PREFIX_RES: dict[str, re.Pattern[str]] = {
    level: re.compile(
        rf"^{word}"
        r"(?:\s*[0-9]+(?![0-9]|[.,/–-][0-9]|[^\W\d_])"
        r"|\s+(?:x{1,3}(?:ix|iv|v?i{0,3})|ix|iv|vi{0,3}|i{1,3}|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)"
        r"(?=\s*$|\s*[:·|)]|\s+[-–—]|[-–—]+(?:\s|$)|\.(?:\s|$)))"
        r"\s*(?:[:·|,)]|[-–—]+|\.(?!\.))?\s*",
        re.IGNORECASE,
    )
    for level, word in (("arc", "arc"), ("act", "hồi"))
}


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _format_unit_title(level: str, number: int, title: Any) -> str:
    """Tên hiện trên màn: "Hồi 2" hoặc "Hồi 2 · Tên". number là thứ tự trong cả sách; tên đã lưu không đổi."""
    name = _UNIT_PREFIX_RES[level].sub("", _to_nfc(str(title or "")).strip())
    label = f"{'Arc' if level == 'arc' else 'Hồi'} {number}"
    return f"{label} · {name}" if name else label


def _get_unit_display_title(connection: sqlite3.Connection, plot_unit_id: int) -> str | None:
    """Tên hiện trên màn của một arc hoặc hồi; None khi arc, hồi ấy không còn."""
    row = connection.execute(
        "SELECT p.level, p.title, (SELECT COUNT(*) FROM plot_unit q "
        "WHERE q.book_id = p.book_id AND q.level = p.level AND q.id <= p.id) "
        "FROM plot_unit p WHERE p.id = ?",
        (plot_unit_id,),
    ).fetchone()
    return _format_unit_title(str(row[0]), int(row[2]), row[1]) if row is not None else None


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _validate_text_field(value: Any, field: str) -> str:
    label, max_len = _TEXT_FIELD_SPECS[field]
    if not isinstance(value, str):
        raise ValueError(f"{label} phải là chuỗi.")
    normalized = _to_nfc(value).strip()
    if len(normalized) > max_len:
        raise _tag_error(
            ValueError(f"{label} tối đa {max_len} ký tự."),
            "ah_field_too_long",
            {"field": label, "max": max_len},
        )
    return normalized


def _validate_planned_chapters(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _tag_error(
            ValueError("Số chương dự kiến phải là số nguyên từ 1 trở lên hoặc để trống."),
            "ah_count_invalid",
        )
    return value


def _parse_cast_json(raw_val: Any) -> dict[str, list[int]] | None:
    if raw_val is None or raw_val == "":
        return None
    if isinstance(raw_val, dict):
        return raw_val
    if isinstance(raw_val, str):
        try:
            parsed = json.loads(raw_val)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def _validate_cast_json(
    connection: sqlite3.Connection,
    book_id: int,
    level: str,
    raw_cast: Any,
) -> str | None:
    if raw_cast is None:
        return None
    if level != "act":
        raise ValueError("Danh sách vai chỉ đặt ở hồi.")
    if not isinstance(raw_cast, dict):
        raise ValueError("Danh sách vai (cast_json) phải là đối tượng JSON.")
    expected_keys = {"focus", "may_appear", "absent"}
    if set(raw_cast.keys()) != expected_keys:
        raise ValueError(
            "Danh sách vai (cast_json) phải có đúng ba khóa: focus, may_appear, absent."
        )

    deduped: dict[str, list[int]] = {}
    all_cids: set[int] = set()
    for role_key in ("focus", "may_appear", "absent"):
        raw_list = raw_cast[role_key]
        if not isinstance(raw_list, list):
            raise ValueError(f"Danh sách '{role_key}' trong cast_json phải là mảng.")
        seen_in_list: set[int] = set()
        clean_list: list[int] = []
        for item in raw_list:
            if isinstance(item, bool) or not isinstance(item, int):
                raise ValueError("Id nhân vật trong danh sách vai phải là số nguyên.")
            if item not in seen_in_list:
                seen_in_list.add(item)
                clean_list.append(item)
                all_cids.add(item)
        deduped[role_key] = clean_list

    if all_cids:
        placeholders = ", ".join("?" for _ in all_cids)
        rows = connection.execute(
            f"SELECT id FROM character WHERE book_id = ? AND deleted = 0 AND id IN ({placeholders})",
            [book_id, *sorted(all_cids)],
        ).fetchall()
        valid_cids = {int(r[0]) for r in rows}
        invalid_cids = sorted(all_cids - valid_cids)
        if invalid_cids:
            raise _tag_error(
                ValueError(
                    f"Danh sách vai chứa nhân vật không hợp lệ hoặc đã xóa: {invalid_cids}."
                ),
                "vh_cast_stale",
            )

    in_focus = set(deduped["focus"])
    in_may = set(deduped["may_appear"])
    in_absent = set(deduped["absent"])
    multi = (in_focus & in_may) | (in_focus & in_absent) | (in_may & in_absent)

    final_focus = [cid for cid in deduped["focus"] if cid not in multi]
    final_absent = [cid for cid in deduped["absent"] if cid not in multi]
    final_may = list(deduped["may_appear"])
    may_seen = set(final_may)
    for cid in deduped["focus"] + deduped["absent"]:
        if cid in multi and cid not in may_seen:
            final_may.append(cid)
            may_seen.add(cid)

    if not final_focus and not final_may and not final_absent:
        return None

    return json.dumps(
        {
            "focus": final_focus,
            "may_appear": final_may,
            "absent": final_absent,
        },
        ensure_ascii=False,
    )


def _plot_unit_select_columns(connection: sqlite3.Connection) -> str:
    cols = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(plot_unit)").fetchall()
    }
    base = (
        "id, book_id, parent_id, level, title, purpose, start_state, "
        "end_state, turn, planned_chapters, stage_notes, status, "
        "summary, summary_so_far"
    )
    if "cast_json" in cols:
        return base + ", cast_json"
    return base


def _chapter_summary_sha256(summary: str | None) -> str:
    return hashlib.sha256(_to_nfc(str(summary or "")).encode("utf-8")).hexdigest()


def _collect_act_written_chapters(
    connection: sqlite3.Connection,
    book_id: int,
) -> dict[int, list[dict[str, Any]]]:
    cur = connection.execute(
        "SELECT id, plot_unit_id, number, summarized_chapter_version_id, summary "
        "FROM chapter "
        "WHERE book_id = ? AND deleted = 0 AND current_chapter_version_id IS NOT NULL "
        "AND plot_unit_id IS NOT NULL "
        "ORDER BY number ASC, id ASC",
        (book_id,),
    )
    by_act: dict[int, list[dict[str, Any]]] = {}
    for raw_row in cur.fetchall():
        row = _row_to_dict(cur, raw_row)
        act_id = int(row["plot_unit_id"])
        scvid = row["summarized_chapter_version_id"]
        by_act.setdefault(act_id, []).append(
            {
                "chapter_id": int(row["id"]),
                "summarized_chapter_version_id": (
                    int(scvid) if scvid is not None else None
                ),
                "summary_sha256": _chapter_summary_sha256(row["summary"]),
            }
        )
    return by_act


def _compute_act_consolidation_state(
    raw_input_json: Any,
    current_chapters: list[dict[str, Any]],
) -> str:
    if not isinstance(raw_input_json, str) or not raw_input_json.strip():
        return "redo"
    try:
        parsed = json.loads(raw_input_json)
    except json.JSONDecodeError:
        return "redo"
    if not isinstance(parsed, dict) or not isinstance(parsed.get("chapters"), list):
        return "redo"
    recorded: dict[int, tuple[int | None, str]] = {}
    for entry in parsed["chapters"]:
        if not isinstance(entry, dict):
            return "redo"
        cid = entry.get("chapter_id")
        if isinstance(cid, bool) or not isinstance(cid, int) or cid in recorded:
            return "redo"
        scvid = entry.get("summarized_chapter_version_id")
        if scvid is not None and (
            isinstance(scvid, bool) or not isinstance(scvid, int)
        ):
            return "redo"
        sha = entry.get("summary_sha256")
        if not isinstance(sha, str):
            return "redo"
        recorded[cid] = (scvid, sha)

    current_map = {
        int(ch["chapter_id"]): (
            ch["summarized_chapter_version_id"],
            str(ch["summary_sha256"]),
        )
        for ch in current_chapters
    }
    return "done" if recorded == current_map else "redo"


def _compute_arc_consolidation_state(
    arc_cons: dict[str, Any] | None,
    children: list[dict[str, Any]],
    written_by_act: dict[int, list[dict[str, Any]]],
    act_states: dict[int, str | None],
    latest_cons_by_unit: dict[int, dict[str, Any]],
) -> str:
    if arc_cons is None:
        return "none"
    arc_cons_id = int(arc_cons["id"])
    for child in children:
        child_id = int(child["id"])
        if not written_by_act.get(child_id):
            continue
        if act_states.get(child_id) != "done":
            return "redo"
        child_cons = latest_cons_by_unit.get(child_id)
        if child_cons is None or int(child_cons["id"]) > arc_cons_id:
            return "redo"
    return "done"


def _get_raw_plot_unit(
    connection: sqlite3.Connection,
    plot_unit_id: int,
) -> dict[str, Any] | None:
    if isinstance(plot_unit_id, bool) or not isinstance(plot_unit_id, int):
        return None
    cols = _plot_unit_select_columns(connection)
    cur = connection.execute(
        f"SELECT {cols} FROM plot_unit WHERE id = ?",
        (plot_unit_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def _get_enriched_plot_unit(
    connection: sqlite3.Connection,
    book_id: int,
    plot_unit_id: int,
) -> dict[str, Any]:
    for item in list_plot_units(connection, book_id):
        if int(item["id"]) == plot_unit_id:
            return item
    raise _tag_error(
        LookupError(f"Không tìm thấy đơn vị truyện có id={plot_unit_id}."),
        "er_not_found",
        {"thing_key": "er_thing_unit"},
    )


def list_plot_units(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi arc và hồi của sách theo thứ tự id, kèm các khóa tính ra."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    from app.world.foreshadow import get_act_debt_progress

    cols = _plot_unit_select_columns(connection)
    cur = connection.execute(
        f"SELECT {cols} FROM plot_unit WHERE book_id = ? ORDER BY id",
        (book_id,),
    )
    rows = [_row_to_dict(cur, row) for row in cur.fetchall()]

    count_cur = connection.execute(
        "SELECT plot_unit_id, COUNT(*) AS cnt "
        "FROM chapter "
        "WHERE book_id = ? AND deleted = 0 AND plot_unit_id IS NOT NULL "
        "GROUP BY plot_unit_id",
        (book_id,),
    )
    counts_by_act: dict[int, int] = {
        int(r["plot_unit_id"]): int(r["cnt"]) for r in count_cur.fetchall()
    }

    children_by_arc: dict[int | None, list[dict[str, Any]]] = {}
    for row in rows:
        if row["level"] == "act":
            parent_key = (
                int(row["parent_id"]) if row["parent_id"] is not None else None
            )
            children_by_arc.setdefault(parent_key, []).append(row)

    written_by_act = _collect_act_written_chapters(connection, book_id)
    cons_cur = connection.execute(
        "SELECT id, plot_unit_id, level, input_json "
        "FROM consolidation "
        "WHERE book_id = ? AND undone = 0 "
        "ORDER BY id ASC",
        (book_id,),
    )
    latest_cons_by_unit: dict[int, dict[str, Any]] = {}
    for raw_cons in cons_cur.fetchall():
        c_dict = _row_to_dict(cons_cur, raw_cons)
        latest_cons_by_unit[int(c_dict["plot_unit_id"])] = c_dict

    act_consolidation_states: dict[int, str | None] = {}
    for row in rows:
        if row["level"] != "act":
            continue
        act_id = int(row["id"])
        if str(row.get("status") or "") != "closed":
            act_consolidation_states[act_id] = None
            continue
        cons = latest_cons_by_unit.get(act_id)
        if cons is None:
            act_consolidation_states[act_id] = "none"
        else:
            act_consolidation_states[act_id] = _compute_act_consolidation_state(
                cons.get("input_json"),
                written_by_act.get(act_id, []),
            )

    arc_order = 0
    act_order = 0
    result: list[dict[str, Any]] = []

    for row in rows:
        item = dict(row)
        unit_id = int(item["id"])
        title = str(item.get("title") or "")
        status = str(item.get("status") or "")

        if item["level"] == "arc":
            arc_order += 1
            children = children_by_arc.get(unit_id, [])
            chapter_count = sum(
                counts_by_act.get(int(c["id"]), 0) for c in children
            )
            display_title = _format_unit_title("arc", arc_order, title)
            length_reminder = False
            major_debt_total = 0
            major_debt_resolved = 0
            close_suggested = (
                status == "active"
                and len(children) > 0
                and all(c["status"] == "closed" for c in children)
            )
            consolidation_state = (
                _compute_arc_consolidation_state(
                    latest_cons_by_unit.get(unit_id),
                    children,
                    written_by_act,
                    act_consolidation_states,
                    latest_cons_by_unit,
                )
                if status == "closed"
                else None
            )
        else:
            act_order += 1
            chapter_count = counts_by_act.get(unit_id, 0)
            display_title = _format_unit_title("act", act_order, title)
            planned = item["planned_chapters"]
            target = int(planned) if planned is not None else 15
            length_reminder = (
                status == "active"
                and chapter_count >= target
                and (chapter_count - target) % 5 == 0
            )
            debt_progress = get_act_debt_progress(connection, unit_id)
            major_debt_total = int(debt_progress["major_total"])
            major_debt_resolved = int(debt_progress["major_resolved"])
            close_suggested = (
                status == "active"
                and major_debt_total >= 1
                and major_debt_resolved * 5 >= major_debt_total * 4
            )
            consolidation_state = act_consolidation_states.get(unit_id)

        item["chapter_count"] = chapter_count
        item["display_title"] = display_title
        item["length_reminder"] = length_reminder
        item["close_suggested"] = close_suggested
        item["major_debt_total"] = major_debt_total
        item["major_debt_resolved"] = major_debt_resolved
        item["consolidation_state"] = consolidation_state
        item["cast_json"] = _parse_cast_json(item.get("cast_json"))
        result.append(item)

    return result


def create_plot_unit(
    connection: sqlite3.Connection,
    book_id: int,
    plot_unit: dict[str, Any],
    *,
    _commit: bool = True,
) -> dict[str, Any]:
    """Tạo một arc hoặc hồi mới ở trạng thái planned."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if not isinstance(plot_unit, dict):
        raise ValueError("Dữ liệu đơn vị truyện không hợp lệ.")

    for key in plot_unit:
        if key not in _ALLOWED_CREATE_KEYS:
            raise ValueError(f"Trường không hợp lệ: '{key}'.")

    level = plot_unit.get("level")
    if not isinstance(level, str) or level not in VALID_PLOT_UNIT_LEVELS:
        raise ValueError("Cấp đơn vị truyện phải là 'arc' hoặc 'act'.")

    raw_parent_id = plot_unit.get("parent_id")
    if level == "arc":
        if raw_parent_id is not None:
            raise ValueError("Arc không được có mục cha.")
        parent_id: int | None = None
    else:
        if isinstance(raw_parent_id, bool) or not isinstance(raw_parent_id, int):
            raise _tag_error(
                ValueError(
                    "Hồi phải nằm trong một arc chưa đóng của sách này."
                ),
                "ah_add_arc_closed",
            )
        parent_row = _get_raw_plot_unit(connection, raw_parent_id)
        if (
            parent_row is None
            or int(parent_row["book_id"]) != book_id
            or parent_row["level"] != "arc"
            or parent_row["status"] == "closed"
        ):
            raise _tag_error(
                ValueError(
                    "Hồi phải nằm trong một arc chưa đóng của sách này."
                ),
                "ah_add_arc_closed",
            )
        parent_id = raw_parent_id

    validated_texts = {
        field: _validate_text_field(plot_unit.get(field, ""), field)
        for field in _TEXT_FIELD_SPECS
    }
    planned_chapters = _validate_planned_chapters(
        plot_unit.get("planned_chapters")
    )
    cast_json_raw = (
        _validate_cast_json(connection, book_id, level, plot_unit["cast_json"])
        if "cast_json" in plot_unit
        else None
    )

    cur = connection.execute(
        "INSERT INTO plot_unit ("
        "book_id, parent_id, level, title, purpose, start_state, end_state, "
        "turn, planned_chapters, stage_notes, status, cast_json"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'planned', ?)",
        (
            book_id,
            parent_id,
            level,
            validated_texts["title"],
            validated_texts["purpose"],
            validated_texts["start_state"],
            validated_texts["end_state"],
            validated_texts["turn"],
            planned_chapters,
            validated_texts["stage_notes"],
            cast_json_raw,
        ),
    )
    new_id = int(cur.lastrowid)
    if _commit:
        connection.commit()
    return _get_enriched_plot_unit(connection, book_id, new_id)


def get_current_act(
    connection: sqlite3.Connection,
    book_id: int,
) -> dict[str, Any]:
    """Lấy hồi đang viết của sách, hoặc tự mở hồi/arc kế theo quy tắc."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    active_act_row = connection.execute(
        "SELECT id FROM plot_unit "
        "WHERE book_id = ? AND level = 'act' AND status = 'active' "
        "ORDER BY id LIMIT 1",
        (book_id,),
    ).fetchone()
    if active_act_row is not None:
        return _get_enriched_plot_unit(
            connection, book_id, int(active_act_row["id"])
        )

    active_arc_row = connection.execute(
        "SELECT id FROM plot_unit "
        "WHERE book_id = ? AND level = 'arc' AND status = 'active' "
        "ORDER BY id LIMIT 1",
        (book_id,),
    ).fetchone()
    if active_arc_row is not None:
        arc_id = int(active_arc_row["id"])
    else:
        planned_arc_row = connection.execute(
            "SELECT id FROM plot_unit "
            "WHERE book_id = ? AND level = 'arc' AND status = 'planned' "
            "ORDER BY id LIMIT 1",
            (book_id,),
        ).fetchone()
        if planned_arc_row is not None:
            arc_id = int(planned_arc_row["id"])
            connection.execute(
                "UPDATE plot_unit SET status = 'active' WHERE id = ?",
                (arc_id,),
            )
        else:
            cur_arc = connection.execute(
                "INSERT INTO plot_unit (book_id, parent_id, level, title, status) "
                "VALUES (?, NULL, 'arc', '', 'active')",
                (book_id,),
            )
            arc_id = int(cur_arc.lastrowid)

    planned_act_row = connection.execute(
        "SELECT id FROM plot_unit "
        "WHERE book_id = ? AND parent_id = ? AND level = 'act' AND status = 'planned' "
        "ORDER BY id LIMIT 1",
        (book_id, arc_id),
    ).fetchone()
    if planned_act_row is not None:
        act_id = int(planned_act_row["id"])
        connection.execute(
            "UPDATE plot_unit SET status = 'active' WHERE id = ?",
            (act_id,),
        )
    else:
        cur_act = connection.execute(
            "INSERT INTO plot_unit (book_id, parent_id, level, title, status) "
            "VALUES (?, ?, 'act', '', 'active')",
            (book_id, arc_id),
        )
        act_id = int(cur_act.lastrowid)

    connection.commit()
    return _get_enriched_plot_unit(connection, book_id, act_id)


def close_plot_unit(
    connection: sqlite3.Connection,
    plot_unit_id: int,
) -> dict[str, Any]:
    """Đóng một arc hoặc hồi đang viết (active -> closed)."""
    existing = _get_raw_plot_unit(connection, plot_unit_id)
    if existing is None:
        raise _tag_error(
        LookupError(f"Không tìm thấy đơn vị truyện có id={plot_unit_id}."),
        "er_not_found",
        {"thing_key": "er_thing_unit"},
    )

    if existing["status"] != "active":
        raise _tag_error(
            ValueError("Chỉ đóng được arc hoặc hồi đang viết."),
            "ah_close_need_active",
        )

    if existing["level"] == "arc":
        open_child = connection.execute(
            "SELECT 1 FROM plot_unit "
            "WHERE parent_id = ? AND level = 'act' AND status IN ('active', 'planned') "
            "LIMIT 1",
            (plot_unit_id,),
        ).fetchone()
        if open_child is not None:
            raise _tag_error(
                ValueError("Arc còn hồi chưa đóng: đóng hồi trước."),
                "ah_close_arc_open_acts",
            )

    connection.execute(
        "UPDATE plot_unit SET status = 'closed' WHERE id = ?",
        (plot_unit_id,),
    )
    refresh_story_event_status(connection, int(existing["book_id"]))
    connection.commit()
    return _get_enriched_plot_unit(
        connection, int(existing["book_id"]), plot_unit_id
    )


def reopen_plot_unit(
    connection: sqlite3.Connection,
    plot_unit_id: int,
) -> dict[str, Any]:
    """Mở lại một arc hoặc hồi đã đóng (closed -> active)."""
    existing = _get_raw_plot_unit(connection, plot_unit_id)
    if existing is None:
        raise _tag_error(
        LookupError(f"Không tìm thấy đơn vị truyện có id={plot_unit_id}."),
        "er_not_found",
        {"thing_key": "er_thing_unit"},
    )

    if existing["status"] != "closed":
        raise _tag_error(
            ValueError("Chỉ mở lại được arc hoặc hồi đã đóng."),
            "er_stale_page",
        )

    book_id = int(existing["book_id"])
    if existing["level"] == "arc":
        other_active = connection.execute(
            "SELECT 1 FROM plot_unit "
            "WHERE book_id = ? AND level = 'arc' AND status = 'active' LIMIT 1",
            (book_id,),
        ).fetchone()
        if other_active is not None:
            raise _tag_error(
                ValueError("Đang có arc khác đang viết; không mở lại được."),
                "ah_reopen_arc_other",
            )
    else:
        other_active = connection.execute(
            "SELECT 1 FROM plot_unit "
            "WHERE book_id = ? AND level = 'act' AND status = 'active' LIMIT 1",
            (book_id,),
        ).fetchone()
        if other_active is not None:
            raise _tag_error(
                ValueError("Đang có hồi khác đang viết; không mở lại được."),
                "ah_reopen_blocked",
            )
        parent_id = existing.get("parent_id")
        parent_row = (
            _get_raw_plot_unit(connection, int(parent_id))
            if parent_id is not None
            else None
        )
        if parent_row is None or parent_row["status"] != "active":
            raise _tag_error(
                ValueError(
                    "Arc chứa hồi này chưa ở trạng thái đang viết; không mở lại được."
                ),
                "ah_reopen_arc_not_active",
            )

    connection.execute(
        "UPDATE plot_unit SET status = 'active' WHERE id = ?",
        (plot_unit_id,),
    )
    refresh_story_event_status(connection, book_id)
    connection.commit()
    return _get_enriched_plot_unit(connection, book_id, plot_unit_id)


def open_plot_unit(
    connection: sqlite3.Connection,
    plot_unit_id: int,
) -> dict[str, Any]:
    """Mở viết một arc hoặc hồi đang ở trạng thái dự định (planned -> active)."""
    existing = _get_raw_plot_unit(connection, plot_unit_id)
    if existing is None:
        raise _tag_error(
        LookupError(f"Không tìm thấy đơn vị truyện có id={plot_unit_id}."),
        "er_not_found",
        {"thing_key": "er_thing_unit"},
    )

    if existing["status"] != "planned":
        raise _tag_error(
            ValueError("Chỉ mở viết được đơn vị truyện đang ở trạng thái dự định."),
            "er_stale_page",
        )

    book_id = int(existing["book_id"])
    if existing["level"] == "arc":
        other_active = connection.execute(
            "SELECT 1 FROM plot_unit "
            "WHERE book_id = ? AND level = 'arc' AND status = 'active' LIMIT 1",
            (book_id,),
        ).fetchone()
        if other_active is not None:
            raise _tag_error(ValueError("Sách đang có một arc đang viết."), "ah_open_arc_blocked")
    else:
        other_active = connection.execute(
            "SELECT 1 FROM plot_unit "
            "WHERE book_id = ? AND level = 'act' AND status = 'active' LIMIT 1",
            (book_id,),
        ).fetchone()
        if other_active is not None:
            raise _tag_error(ValueError("Sách đang có một hồi đang viết."), "ah_open_blocked")
        parent_id = existing.get("parent_id")
        parent_row = (
            _get_raw_plot_unit(connection, int(parent_id))
            if parent_id is not None
            else None
        )
        if parent_row is None or parent_row["status"] == "closed":
            raise _tag_error(
                ValueError("Không thể mở viết hồi thuộc arc đã đóng."),
                "ah_open_arc_closed",
            )
        if parent_row["status"] == "planned":
            other_active_arc = connection.execute(
                "SELECT 1 FROM plot_unit "
                "WHERE book_id = ? AND level = 'arc' AND status = 'active' LIMIT 1",
                (book_id,),
            ).fetchone()
            if other_active_arc is not None:
                raise _tag_error(
                    ValueError("Sách đang có một arc khác đang viết."),
                    "ah_open_arc_blocked",
                )
            connection.execute(
                "UPDATE plot_unit SET status = 'active' WHERE id = ?",
                (int(parent_row["id"]),),
            )

    connection.execute(
        "UPDATE plot_unit SET status = 'active' WHERE id = ?",
        (plot_unit_id,),
    )
    refresh_story_event_status(connection, book_id)
    connection.commit()
    return _get_enriched_plot_unit(connection, book_id, plot_unit_id)


def purge_plot_unit(
    connection: sqlite3.Connection,
    plot_unit_id: int,
) -> None:
    """Xóa hẳn một arc hoặc hồi dự định (planned) chưa gắn chương."""
    existing = _get_raw_plot_unit(connection, plot_unit_id)
    if existing is None:
        raise _tag_error(
        LookupError(f"Không tìm thấy đơn vị truyện có id={plot_unit_id}."),
        "er_not_found",
        {"thing_key": "er_thing_unit"},
    )

    if existing["status"] != "planned":
        raise _tag_error(
            ValueError("Chỉ xóa được đơn vị truyện đang ở trạng thái dự định."),
            "ah_delete_need_planned",
        )

    if existing["level"] == "act":
        ch_count = int(
            connection.execute(
                "SELECT COUNT(*) FROM chapter WHERE plot_unit_id = ?",
                (plot_unit_id,),
            ).fetchone()[0]
        )
        if ch_count > 0:
            raise _tag_error(ValueError("Không thể xóa hồi đã gắn chương."), "ah_delete_locked")
        connection.execute(
            "UPDATE foreshadow SET after_plot_unit_id = NULL WHERE after_plot_unit_id = ?",
            (plot_unit_id,),
        )
        connection.execute(
            "DELETE FROM plot_unit WHERE id = ?",
            (plot_unit_id,),
        )
        connection.commit()
        return

    child_rows = connection.execute(
        "SELECT id, status FROM plot_unit WHERE parent_id = ?",
        (plot_unit_id,),
    ).fetchall()
    for child in child_rows:
        if child["status"] != "planned":
            raise _tag_error(
                ValueError(
                    "Chỉ xóa được arc khi mọi hồi bên trong còn ở trạng thái dự định."
                ),
                "ah_delete_arc_locked",
            )
    child_ids = [int(child["id"]) for child in child_rows]
    if child_ids:
        placeholders = ", ".join("?" for _ in child_ids)
        ch_count = int(
            connection.execute(
                f"SELECT COUNT(*) FROM chapter WHERE plot_unit_id IN ({placeholders})",
                tuple(child_ids),
            ).fetchone()[0]
        )
        if ch_count > 0:
            raise _tag_error(
                ValueError("Không thể xóa arc đã có chương."),
                "ah_delete_arc_locked",
            )
        connection.execute(
            f"UPDATE foreshadow SET after_plot_unit_id = NULL "
            f"WHERE after_plot_unit_id IN ({placeholders})",
            tuple(child_ids),
        )
        connection.execute(
            "DELETE FROM plot_unit WHERE parent_id = ?",
            (plot_unit_id,),
        )
    connection.execute(
        "UPDATE foreshadow SET after_plot_unit_id = NULL WHERE after_plot_unit_id = ?",
        (plot_unit_id,),
    )
    connection.execute(
        "DELETE FROM plot_unit WHERE id = ?",
        (plot_unit_id,),
    )
    connection.commit()


def update_plot_unit(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    plot_unit: dict[str, Any],
    *,
    _commit: bool = True,
) -> dict[str, Any]:
    """Cập nhật các trường chữ và số chương dự kiến của một arc hoặc hồi."""
    existing = _get_raw_plot_unit(connection, plot_unit_id)
    if existing is None:
        raise _tag_error(
        LookupError(f"Không tìm thấy đơn vị truyện có id={plot_unit_id}."),
        "er_not_found",
        {"thing_key": "er_thing_unit"},
    )

    if not isinstance(plot_unit, dict):
        raise ValueError("Dữ liệu đơn vị truyện không hợp lệ.")

    for key in plot_unit:
        if key not in _ALLOWED_UPDATE_KEYS:
            raise ValueError(f"Trường không hợp lệ: '{key}'.")

    book_id = int(existing["book_id"])
    if not plot_unit:
        return _get_enriched_plot_unit(connection, book_id, plot_unit_id)

    updates: dict[str, Any] = {}
    for field in _TEXT_FIELD_SPECS:
        if field in plot_unit:
            updates[field] = _validate_text_field(plot_unit[field], field)

    if "planned_chapters" in plot_unit:
        updates["planned_chapters"] = _validate_planned_chapters(
            plot_unit["planned_chapters"]
        )

    if "cast_json" in plot_unit:
        updates["cast_json"] = _validate_cast_json(
            connection,
            book_id,
            str(existing["level"]),
            plot_unit["cast_json"],
        )

    assignments = ", ".join(f"{col} = ?" for col in updates)
    params = [*updates.values(), plot_unit_id]
    from app.world.plan_review import _update_plan_review_in_tx

    try:
        connection.execute(
            f"UPDATE plot_unit SET {assignments} WHERE id = ?",
            params,
        )
        _update_plan_review_in_tx(connection, existing, updates)
        if _commit:
            connection.commit()
    except Exception:
        if _commit and connection.in_transaction:
            connection.rollback()
        raise
    return _get_enriched_plot_unit(connection, book_id, plot_unit_id)


def get_chapter_plot_unit_id(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> int | None:
    """Đọc plot_unit_id của chương; không tìm thấy chương ném LookupError."""
    if isinstance(chapter_id, bool) or not isinstance(chapter_id, int):
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    row = connection.execute(
        "SELECT plot_unit_id FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    raw_val = row["plot_unit_id"]
    return int(raw_val) if raw_val is not None else None


def set_chapter_plot_unit(
    connection: sqlite3.Connection,
    chapter_id: int,
    plot_unit_id: int,
) -> None:
    """Gắn chương vào một hồi (act) của cùng cuốn sách."""
    if isinstance(chapter_id, bool) or not isinstance(chapter_id, int):
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    if isinstance(plot_unit_id, bool) or not isinstance(plot_unit_id, int):
        raise _tag_error(
            ValueError("Chương chỉ gắn được vào một hồi của sách này."),
            "er_stale_page",
        )

    target = _get_raw_plot_unit(connection, plot_unit_id)
    if target is None:
        raise _tag_error(
        LookupError(f"Không tìm thấy đơn vị truyện có id={plot_unit_id}."),
        "er_not_found",
        {"thing_key": "er_thing_unit"},
    )

    if (
        target["level"] != "act"
        or int(target["book_id"]) != int(chapter["book_id"])
    ):
        raise _tag_error(
            ValueError("Chương chỉ gắn được vào một hồi của sách này."),
            "er_stale_page",
        )

    connection.execute(
        "UPDATE chapter SET plot_unit_id = ? WHERE id = ?",
        (plot_unit_id, chapter_id),
    )
    connection.commit()
