"""Hàm nội bộ đọc số chương của chặng, tính khoảng chương hồi và quản lý dấu "Cần xem lại"."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error

_PLAN_REVIEW_FIELDS: tuple[str, ...] = ("purpose", "start_state", "end_state", "turn")
_STAGE_HEADER_RE = re.compile(
    r"^(?:chặng\s+\d+\s*)?\(\s*(?:(\d+)\s+chương(?:\s*[,;:]\s*(?:chương\s+|ch\.?\s*)\d+(?:\s*(?:[–—-]|đến|tới)\s*(?:chương\s+|ch\.?\s*)?\d+)?)?|(?:chương\s+|ch\.?\s*)(\d+)(?:\s*(?:[–—-]|đến|tới)\s*(?:chương\s+|ch\.?\s*)?(\d+))?(?:\s*[,;:]\s*\d+\s+chương)?)\s*\)\s*(?:[:.–—-][\s:–—-]*|\s+|$)(.*)$",
    re.IGNORECASE,
)
# AI cũng hay ghi "3 chương — Tên chặng", không có ngoặc. Phải có dấu ngăn ngay sau chữ "chương".
_STAGE_BARE_COUNT_RE = re.compile(
    r"^(?:chặng\s+\d+\s*[:.–—-]\s*)?(\d+)\s+chương\s*[:.–—-][\s:–—-]*(.*)$",
    re.IGNORECASE,
)
_STAGE_PREFIX_ONLY_RE = re.compile(r"^chặng\s+\d+\s*:\s*(.+)$", re.IGNORECASE)


class _PlanReviewStaleError(Exception):
    """Dấu 'Cần xem lại' không còn hiệu lực khi tác giả bấm Giữ như cũ."""


def _to_nfc(text: Any) -> str:
    return unicodedata.normalize("NFC", str(text or "")).strip()


def _split_stage_lines(stage_notes: str | None) -> list[str]:
    if not stage_notes:
        return []
    lines: list[str] = []
    for raw in str(stage_notes).splitlines():
        cleaned = _to_nfc(raw)
        if cleaned:
            lines.append(cleaned)
    return lines


def _parse_stage_line(raw_line: str) -> dict[str, Any]:
    """Đọc số chương ở đầu một dòng chặng; không dùng 'Chương a–b' làm số chương thật."""
    line = _to_nfc(raw_line)
    if not line:
        return {"line": "", "title": "", "chapter_count": None}

    match = _STAGE_HEADER_RE.match(line)
    if match:
        count_str = match.group(1)
        ch_from_str = match.group(2)
        ch_to_str = match.group(3)
        rest = match.group(4).strip()
        chapter_count: int | None = None
        if count_str is not None:
            n = int(count_str)
            if n >= 1:
                chapter_count = n
        elif ch_from_str is not None:
            a = int(ch_from_str)
            if ch_to_str is not None:
                b = int(ch_to_str)
                if a >= 1 and b >= a:
                    chapter_count = b - a + 1
            elif a >= 1:
                chapter_count = 1

        if chapter_count is not None:
            return {
                "line": line,
                "title": rest if rest else line,
                "chapter_count": chapter_count,
            }
        return {"line": line, "title": line, "chapter_count": None}

    bare_match = _STAGE_BARE_COUNT_RE.match(line)
    if bare_match:
        n = int(bare_match.group(1))
        if n >= 1:
            return {"line": line, "title": bare_match.group(2).strip() or line, "chapter_count": n}
        return {"line": line, "title": line, "chapter_count": None}

    prefix_match = _STAGE_PREFIX_ONLY_RE.match(line)
    if prefix_match:
        return {
            "line": line,
            "title": prefix_match.group(1).strip() or line,
            "chapter_count": None,
        }

    return {"line": line, "title": line, "chapter_count": None}


def _compute_act_planned_chapter_numbers(
    act_units: list[dict[str, Any]],
    chapters_by_act: dict[int, list[dict[str, Any]]],
    max_chapter_number: int,
) -> dict[int, list[int]]:
    """Tính các số chương dự kiến cho từng hồi chưa đóng (dùng chung cho overview và API cốt truyện)."""
    result: dict[int, list[int]] = {}
    next_planned_num = max_chapter_number + 1
    for act in act_units:
        aid = int(act["id"])
        act_chaps = chapters_by_act.get(aid, [])
        planned_cap = act.get("planned_chapters")
        planned_ch_numbers: list[int] = []
        if (
            str(act.get("status") or "") != "closed"
            and planned_cap is not None
            and int(planned_cap) > len(act_chaps)
        ):
            missing_cnt = int(planned_cap) - len(act_chaps)
            start_num = next_planned_num
            if act_chaps:
                last_num = max(int(c["number"]) for c in act_chaps)
                start_num = max(start_num, last_num + 1)
            for offset in range(missing_cnt):
                planned_ch_numbers.append(start_num + offset)
            next_planned_num = planned_ch_numbers[-1] + 1
        result[aid] = planned_ch_numbers
    return result


def _collect_book_act_runtime_data(
    connection: sqlite3.Connection,
    book_id: int,
) -> dict[str, Any]:
    """Đọc một lượt các chương chưa xóa và dàn ý đang chờ duyệt của sách."""
    chap_rows = connection.execute(
        "SELECT id, plot_unit_id, number, current_chapter_version_id "
        "FROM chapter WHERE book_id = ? AND deleted = 0 "
        "ORDER BY number ASC, id ASC",
        (book_id,),
    ).fetchall()

    chapters_by_act: dict[int, list[dict[str, Any]]] = {}
    written_nums_by_act: dict[int, set[int]] = {}
    max_chapter_number = 0

    for row in chap_rows:
        num = int(row["number"])
        if num > max_chapter_number:
            max_chapter_number = num
        pu_id = row["plot_unit_id"]
        if pu_id is None:
            continue
        aid = int(pu_id)
        ch_dict = {
            "id": int(row["id"]),
            "number": num,
            "has_text": row["current_chapter_version_id"] is not None,
        }
        chapters_by_act.setdefault(aid, []).append(ch_dict)
        if ch_dict["has_text"]:
            written_nums_by_act.setdefault(aid, set()).add(num)

    wait_rows = connection.execute(
        "SELECT c.id AS chapter_id, c.plot_unit_id, c.number AS chapter_number, "
        "(SELECT s.id FROM writing_step s "
        " WHERE s.writing_run_id = r.id AND s.role = 'outline' "
        " ORDER BY s.id DESC LIMIT 1) AS writing_step_id "
        "FROM chapter c "
        "JOIN writing_run r ON r.chapter_id = c.id "
        "WHERE c.book_id = ? AND c.deleted = 0 "
        "AND r.status = 'awaiting_outline_approval' "
        "ORDER BY c.number ASC, r.id DESC",
        (book_id,),
    ).fetchall()

    waiting_nums_by_act: dict[int, set[int]] = {}
    awaiting_outline_by_act: dict[int, dict[str, Any]] = {}
    for row in wait_rows:
        pu_id = row["plot_unit_id"]
        if pu_id is None:
            continue
        aid = int(pu_id)
        ch_num = int(row["chapter_number"])
        waiting_nums_by_act.setdefault(aid, set()).add(ch_num)
        step_id = row["writing_step_id"]
        if aid not in awaiting_outline_by_act and step_id is not None:
            awaiting_outline_by_act[aid] = {
                "chapter_id": int(row["chapter_id"]),
                "chapter_number": ch_num,
                "writing_step_id": int(step_id),
            }

    return {
        "chapters_by_act": chapters_by_act,
        "written_nums_by_act": written_nums_by_act,
        "waiting_nums_by_act": waiting_nums_by_act,
        "awaiting_outline_by_act": awaiting_outline_by_act,
        "max_chapter_number": max_chapter_number,
    }


def _compute_act_stage_items(
    act: dict[str, Any],
    real_nums: list[int],
    planned_nums: list[int],
    written_nums: set[int],
    waiting_nums: set[int],
) -> list[dict[str, Any]]:
    """Ghép danh sách chương thật + dự kiến vào từng dòng chặng và tính state."""
    all_nums = list(real_nums) + list(planned_nums)
    if all_nums:
        first_unwritten = next(
            (n for n in all_nums if n not in written_nums),
            all_nums[-1] + 1,
        )
    else:
        first_unwritten = None

    items: list[dict[str, Any]] = []
    hit_unknown = False
    cursor = 0
    is_active_act = str(act.get("status") or "") == "active"

    for line in _split_stage_lines(act.get("stage_notes")):
        parsed = _parse_stage_line(line)
        chapter_count = parsed["chapter_count"]
        if hit_unknown or chapter_count is None:
            hit_unknown = True
            items.append(
                {
                    "line": parsed["line"],
                    "title": parsed["title"],
                    "chapter_count": chapter_count,
                    "from_chapter_number": None,
                    "to_chapter_number": None,
                    "state": "unknown",
                    "needs_review": False,
                }
            )
            continue

        if not all_nums:
            items.append(
                {
                    "line": parsed["line"],
                    "title": parsed["title"],
                    "chapter_count": chapter_count,
                    "from_chapter_number": None,
                    "to_chapter_number": None,
                    "state": "upcoming",
                    "needs_review": False,
                }
            )
            continue

        stage_nums: list[int] = []
        last_num = all_nums[-1]
        for offset in range(chapter_count):
            idx = cursor + offset
            if idx < len(all_nums):
                stage_nums.append(all_nums[idx])
            else:
                stage_nums.append(last_num + (idx - len(all_nums) + 1))
        cursor += chapter_count

        if all(n in written_nums for n in stage_nums):
            state = "done"
        elif any(n in waiting_nums for n in stage_nums):
            state = "waiting"
        elif is_active_act and first_unwritten is not None and first_unwritten in stage_nums:
            state = "current"
        else:
            state = "upcoming"

        items.append(
            {
                "line": parsed["line"],
                "title": parsed["title"],
                "chapter_count": chapter_count,
                "from_chapter_number": stage_nums[0],
                "to_chapter_number": stage_nums[-1],
                "state": state,
                "needs_review": False,
            }
        )

    return items


def _parse_plan_review_json(raw_json: Any) -> dict[str, Any] | None:
    if not isinstance(raw_json, str) or not raw_json.strip():
        return None
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    raw_fields = parsed.get("fields")
    fields = [
        f for f in (raw_fields if isinstance(raw_fields, list) else [])
        if isinstance(f, str) and f in _PLAN_REVIEW_FIELDS
    ]
    raw_stages = parsed.get("stages")
    stages = [
        _to_nfc(s) for s in (raw_stages if isinstance(raw_stages, list) else [])
        if isinstance(s, str) and _to_nfc(s)
    ]
    raw_outline = parsed.get("outline")
    outline: dict[str, int] | None = None
    if isinstance(raw_outline, dict):
        cid = raw_outline.get("chapter_id")
        sid = raw_outline.get("writing_step_id")
        if (
            not isinstance(cid, bool) and isinstance(cid, int)
            and not isinstance(sid, bool) and isinstance(sid, int)
        ):
            outline = {"chapter_id": cid, "writing_step_id": sid}
    return {"fields": fields, "stages": stages, "outline": outline}


def _apply_effective_review(
    act_status: str,
    stage_items: list[dict[str, Any]],
    awaiting_row: dict[str, Any] | None,
    raw_review: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[str], dict[str, Any] | None]:
    """Tính dấu còn hiệu lực khi đọc mà không sửa bảng khác."""
    awaiting_outline: dict[str, Any] | None = None
    if awaiting_row is not None:
        awaiting_outline = {
            "chapter_id": int(awaiting_row["chapter_id"]),
            "chapter_number": int(awaiting_row["chapter_number"]),
            "needs_review": False,
        }

    if act_status == "closed" or raw_review is None:
        for item in stage_items:
            item["needs_review"] = False
        return stage_items, [], awaiting_outline

    marked_stages = set(raw_review["stages"])
    any_stage = False
    for item in stage_items:
        needs = item["state"] != "done" and item["line"] in marked_stages
        item["needs_review"] = needs
        if needs:
            any_stage = True

    any_outline = False
    raw_outline = raw_review.get("outline")
    if (
        awaiting_row is not None
        and awaiting_outline is not None
        and raw_outline is not None
        and int(awaiting_row["chapter_id"]) == int(raw_outline["chapter_id"])
        and int(awaiting_row["writing_step_id"]) == int(raw_outline["writing_step_id"])
    ):
        awaiting_outline["needs_review"] = True
        any_outline = True

    if not any_stage and not any_outline:
        return stage_items, [], awaiting_outline

    review_fields: list[str] = []
    for f in _PLAN_REVIEW_FIELDS:
        if f in raw_review["fields"]:
            review_fields.append(f)
    return stage_items, review_fields, awaiting_outline


def _has_plan_review_column(connection: sqlite3.Connection) -> bool:
    cols = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(plot_unit)").fetchall()
    }
    return "plan_review_json" in cols


def _load_act_rows_for_book(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    has_col = _has_plan_review_column(connection)
    extra = ", plan_review_json" if has_col else ""
    rows = connection.execute(
        f"SELECT id, parent_id, status, planned_chapters, stage_notes, "
        f"purpose, start_state, end_state, turn{extra} "
        f"FROM plot_unit WHERE book_id = ? AND level = 'act' ORDER BY id ASC",
        (book_id,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = {
            "id": int(r["id"]),
            "parent_id": int(r["parent_id"]) if r["parent_id"] is not None else None,
            "status": str(r["status"] or ""),
            "planned_chapters": r["planned_chapters"],
            "stage_notes": r["stage_notes"] or "",
            "purpose": r["purpose"] or "",
            "start_state": r["start_state"] or "",
            "end_state": r["end_state"] or "",
            "turn": r["turn"] or "",
            "plan_review_json": r["plan_review_json"] if has_col else None,
        }
        out.append(d)
    return out


def _update_plan_review_in_tx(
    connection: sqlite3.Connection,
    existing_row: dict[str, Any],
    updates: dict[str, Any],
) -> None:
    """Đánh dấu 'Cần xem lại' trong cùng giao dịch khi sửa một trong 4 cột kế hoạch hồi."""
    if str(existing_row.get("level") or "") != "act":
        return
    if str(existing_row.get("status") or "") == "closed":
        return
    if not _has_plan_review_column(connection):
        return

    changed_fields = [
        f
        for f in _PLAN_REVIEW_FIELDS
        if f in updates and _to_nfc(updates[f]) != _to_nfc(existing_row.get(f))
    ]
    if not changed_fields:
        return

    act_id = int(existing_row["id"])
    book_id = int(existing_row["book_id"])

    raw_review_row = connection.execute(
        "SELECT plan_review_json FROM plot_unit WHERE id = ?",
        (act_id,),
    ).fetchone()
    raw_review = _parse_plan_review_json(raw_review_row[0] if raw_review_row else None)

    runtime = _collect_book_act_runtime_data(connection, book_id)
    act_rows_after = _load_act_rows_for_book(connection, book_id)
    planned_map_after = _compute_act_planned_chapter_numbers(
        act_rows_after,
        runtime["chapters_by_act"],
        runtime["max_chapter_number"],
    )

    # Tính các cột còn hiệu lực trước lần lưu này để chỉ hợp với dấu đang còn sống
    act_rows_before = [
        dict(existing_row) if int(r["id"]) == act_id else r
        for r in act_rows_after
    ]
    planned_map_before = _compute_act_planned_chapter_numbers(
        act_rows_before,
        runtime["chapters_by_act"],
        runtime["max_chapter_number"],
    )
    real_nums = [int(c["number"]) for c in runtime["chapters_by_act"].get(act_id, [])]
    written_nums = runtime["written_nums_by_act"].get(act_id, set())
    waiting_nums = runtime["waiting_nums_by_act"].get(act_id, set())
    awaiting_row = runtime["awaiting_outline_by_act"].get(act_id)

    before_stages = _compute_act_stage_items(
        existing_row,
        real_nums,
        planned_map_before.get(act_id, []),
        written_nums,
        waiting_nums,
    )
    _, prev_effective_fields, _ = _apply_effective_review(
        str(existing_row.get("status") or ""),
        before_stages,
        awaiting_row,
        raw_review,
    )

    after_act = next((r for r in act_rows_after if int(r["id"]) == act_id), None)
    if after_act is None:
        return
    after_stages = _compute_act_stage_items(
        after_act,
        real_nums,
        planned_map_after.get(act_id, []),
        written_nums,
        waiting_nums,
    )

    old_stage_set = set(_split_stage_lines(existing_row.get("stage_notes")))
    marked_stages: list[str] = []
    seen_stages: set[str] = set()
    for st in after_stages:
        if st["state"] != "done" and st["line"] in old_stage_set and st["line"] not in seen_stages:
            seen_stages.add(st["line"])
            marked_stages.append(st["line"])

    outline_mark: dict[str, int] | None = None
    if awaiting_row is not None:
        outline_mark = {
            "chapter_id": int(awaiting_row["chapter_id"]),
            "writing_step_id": int(awaiting_row["writing_step_id"]),
        }

    if not marked_stages and outline_mark is None:
        connection.execute(
            "UPDATE plot_unit SET plan_review_json = NULL WHERE id = ?",
            (act_id,),
        )
        return

    merged_fields = [
        f for f in _PLAN_REVIEW_FIELDS
        if f in prev_effective_fields or f in changed_fields
    ]
    new_json = json.dumps(
        {
            "fields": merged_fields,
            "stages": marked_stages,
            "outline": outline_mark,
        },
        ensure_ascii=False,
    )
    connection.execute(
        "UPDATE plot_unit SET plan_review_json = ? WHERE id = ?",
        (new_json, act_id),
    )


def _enrich_plot_units_for_api(
    connection: sqlite3.Connection,
    book_id: int,
    units: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Thêm 4 trường tính ra (act_number, stage_items, review_fields, awaiting_outline) cho hồi ở tầng API."""
    act_units = [u for u in units if u.get("level") == "act"]
    if not act_units:
        return units

    runtime = _collect_book_act_runtime_data(connection, book_id)
    planned_map = _compute_act_planned_chapter_numbers(
        act_units,
        runtime["chapters_by_act"],
        runtime["max_chapter_number"],
    )

    review_json_by_id: dict[int, Any] = {}
    if _has_plan_review_column(connection):
        for r in connection.execute(
            "SELECT id, plan_review_json FROM plot_unit WHERE book_id = ? AND level = 'act'",
            (book_id,),
        ).fetchall():
            review_json_by_id[int(r["id"])] = r["plan_review_json"]

    act_idx = 0
    enriched: list[dict[str, Any]] = []
    for unit in units:
        if unit.get("level") != "act":
            enriched.append(unit)
            continue
        act_idx += 1
        aid = int(unit["id"])
        real_nums = [int(c["number"]) for c in runtime["chapters_by_act"].get(aid, [])]
        planned_nums = planned_map.get(aid, [])
        written_nums = runtime["written_nums_by_act"].get(aid, set())
        waiting_nums = runtime["waiting_nums_by_act"].get(aid, set())
        awaiting_row = runtime["awaiting_outline_by_act"].get(aid)
        raw_review = _parse_plan_review_json(review_json_by_id.get(aid))

        stage_items = _compute_act_stage_items(
            unit, real_nums, planned_nums, written_nums, waiting_nums
        )
        stage_items, review_fields, awaiting_outline = _apply_effective_review(
            str(unit.get("status") or ""),
            stage_items,
            awaiting_row,
            raw_review,
        )

        item = dict(unit)
        item["act_number"] = act_idx
        item["stage_items"] = stage_items
        item["review_fields"] = review_fields
        item["awaiting_outline"] = awaiting_outline
        enriched.append(item)

    return enriched


def _keep_plan_review_item(
    connection: sqlite3.Connection,
    plot_unit_id: int,
    payload: Any,
) -> dict[str, Any]:
    """Bỏ dấu 'Cần xem lại' của một chặng hoặc dàn ý chờ duyệt."""
    if not isinstance(payload, dict):
        raise ValueError("Dữ liệu gửi lên không hợp lệ.")
    kind = payload.get("kind")
    if kind not in ("stage", "outline"):
        raise ValueError("Loại dấu không hợp lệ.")
    norm_line = ""
    if kind == "stage":
        raw_line = payload.get("line")
        if not isinstance(raw_line, str) or not _to_nfc(raw_line):
            raise ValueError("Thiếu dòng chặng cần giữ.")
        norm_line = _to_nfc(raw_line)

    unit_row = connection.execute(
        "SELECT id, book_id, level FROM plot_unit WHERE id = ?",
        (plot_unit_id,),
    ).fetchone()
    if unit_row is None or str(unit_row["level"] or "") != "act":
        raise _tag_error(
            LookupError(f"Không tìm thấy hồi có id={plot_unit_id}."),
            "er_not_found",
            {"thing_key": "er_thing_unit"},
        )

    book_id = int(unit_row["book_id"])
    from app.world.plot_unit import list_plot_units

    raw_units = list_plot_units(connection, book_id)
    enriched_units = _enrich_plot_units_for_api(connection, book_id, raw_units)
    target_unit = next((u for u in enriched_units if int(u["id"]) == plot_unit_id), None)
    if target_unit is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy hồi có id={plot_unit_id}."),
            "er_not_found",
            {"thing_key": "er_thing_unit"},
        )

    raw_review_row = connection.execute(
        "SELECT plan_review_json FROM plot_unit WHERE id = ?",
        (plot_unit_id,),
    ).fetchone()
    raw_review = _parse_plan_review_json(raw_review_row[0] if raw_review_row else None)

    if kind == "stage":
        has_mark = any(
            st["line"] == norm_line and bool(st["needs_review"])
            for st in target_unit.get("stage_items") or []
        )
        if not has_mark or raw_review is None:
            raise _tag_error(
                _PlanReviewStaleError("Dấu cần xem lại của chặng này không còn."),
                "er_stale_page",
            )
        next_stages = [s for s in raw_review["stages"] if s != norm_line]
        next_outline = raw_review["outline"]
    else:
        ao = target_unit.get("awaiting_outline")
        has_mark = bool(ao and ao.get("needs_review"))
        if not has_mark or raw_review is None:
            raise _tag_error(
                _PlanReviewStaleError("Dấu cần xem lại của dàn ý này không còn."),
                "er_stale_page",
            )
        next_stages = list(raw_review["stages"])
        next_outline = None

    runtime = _collect_book_act_runtime_data(connection, book_id)
    act_units = [u for u in raw_units if u.get("level") == "act"]
    planned_map = _compute_act_planned_chapter_numbers(
        act_units,
        runtime["chapters_by_act"],
        runtime["max_chapter_number"],
    )
    real_nums = [int(c["number"]) for c in runtime["chapters_by_act"].get(plot_unit_id, [])]
    candidate_review = {
        "fields": raw_review["fields"],
        "stages": next_stages,
        "outline": next_outline,
    }
    check_stages = _compute_act_stage_items(
        target_unit,
        real_nums,
        planned_map.get(plot_unit_id, []),
        runtime["written_nums_by_act"].get(plot_unit_id, set()),
        runtime["waiting_nums_by_act"].get(plot_unit_id, set()),
    )
    _, remaining_fields, _ = _apply_effective_review(
        str(target_unit.get("status") or ""),
        check_stages,
        runtime["awaiting_outline_by_act"].get(plot_unit_id),
        candidate_review,
    )

    if not remaining_fields:
        connection.execute(
            "UPDATE plot_unit SET plan_review_json = NULL WHERE id = ?",
            (plot_unit_id,),
        )
    else:
        connection.execute(
            "UPDATE plot_unit SET plan_review_json = ? WHERE id = ?",
            (
                json.dumps(
                    {
                        "fields": remaining_fields,
                        "stages": next_stages,
                        "outline": next_outline,
                    },
                    ensure_ascii=False,
                ),
                plot_unit_id,
            ),
        )
    connection.commit()

    refreshed = _enrich_plot_units_for_api(connection, book_id, list_plot_units(connection, book_id))
    updated = next((u for u in refreshed if int(u["id"]) == plot_unit_id), None)
    assert updated is not None
    return updated
