"""Router API màn Tủ sách (/api/shelf) — chỉ đọc, tính gộp bằng SQL."""

from datetime import datetime
import re
from typing import Any

from fastapi import APIRouter, Request

from app import storage
from app.pipeline import writing_run as writing_run_module
from app.pipeline.book_setup_run import read_book_setup_ai_state
from app.world.book_setup import _decode_setup_row
from app.world.plan_review import _compute_act_planned_chapter_numbers
from app.world.plot_unit import _format_unit_title
from app.world.proposal import (
    _is_about_removed_person,
    _list_active_character_ids,
    _parse_json_dict,
    _proposal_subject_key,
)

router = APIRouter()

_EXCERPT_MAX_CHARS = 200

_SQL_WS_CHARS = (
    "' ' || char(9) || char(10) || char(11) || char(12) || char(13) "
    "|| char(160) || char(12288)"
)


def _parse_iso_to_datetime(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return dt


def _parse_timestamp_utc(raw: str | None) -> float | None:
    dt = _parse_iso_to_datetime(raw)
    if dt is None:
        return None
    return dt.timestamp()


def _normalize_iso_with_tz(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    dt = _parse_iso_to_datetime(text)
    if dt is None:
        return text
    if text.endswith("Z"):
        return text
    if dt.tzinfo is not None:
        tail = text[10:]
        if "+" in tail or "-" in tail:
            return text
    return dt.isoformat(timespec="seconds")


def _pick_latest_timestamp(candidates: list[str | None]) -> str:
    best_raw = ""
    best_ts: float | None = None
    for cand in candidates:
        if not cand:
            continue
        ts = _parse_timestamp_utc(cand)
        if ts is None:
            continue
        if best_ts is None or ts > best_ts:
            best_ts = ts
            best_raw = str(cand)
    if best_raw:
        return _normalize_iso_with_tz(best_raw)
    for cand in candidates:
        if cand:
            return _normalize_iso_with_tz(str(cand))
    return ""


def _build_waiting_item_for_book(
    chapters: list[dict[str, Any]],
    latest_run_by_chap: dict[int, dict[str, Any]],
    pending_prop_total: int,
    max_prop_chapter: tuple[int, int] | None,
) -> dict[str, Any] | None:
    """Chọn đúng 1 việc chờ theo ưu tiên: duyệt dàn ý > dừng lỗi > đang chạy > đề xuất."""
    best_outline: dict[str, Any] | None = None
    best_error: dict[str, Any] | None = None
    best_running: dict[str, Any] | None = None

    for ch in chapters:
        cid = int(ch["id"])
        cnum = int(ch["number"])
        run = latest_run_by_chap.get(cid)
        if not run:
            continue
        status = str(run.get("status") or "")
        if status == "awaiting_outline_approval":
            if best_outline is None or (cnum, cid) > (
                best_outline["chapter_number"],
                best_outline["chapter_id"],
            ):
                best_outline = {
                    "kind": "outline_waiting",
                    "chapter_id": cid,
                    "chapter_number": cnum,
                    "count": None,
                }
        elif status == "error" and not ch["middle_locked"]:
            if best_error is None or (cnum, cid) > (
                best_error["chapter_number"],
                best_error["chapter_id"],
            ):
                best_error = {
                    "kind": "run_error",
                    "chapter_id": cid,
                    "chapter_number": cnum,
                    "count": None,
                }
        elif status in writing_run_module._RUNNING_STEP_STATUSES:
            if best_running is None or (cnum, cid) > (
                best_running["chapter_number"],
                best_running["chapter_id"],
            ):
                best_running = {
                    "kind": "run_running",
                    "chapter_id": cid,
                    "chapter_number": cnum,
                    "count": None,
                }

    if best_outline is not None:
        return best_outline
    if best_error is not None:
        return best_error
    if best_running is not None:
        return best_running
    if pending_prop_total > 0 and max_prop_chapter is not None:
        return {
            "kind": "proposals_waiting",
            "chapter_id": max_prop_chapter[1],
            "chapter_number": max_prop_chapter[0],
            "count": pending_prop_total,
        }
    return None


_SETUP_ROLE_SUBJECTS = {
    "story_directions": "directions",
    "setting_suggest": "world",
    "card_suggest": "card",
    "plan_unit": "plan",
}
_SETUP_SUBJECT_STEPS = {
    "direction": "direction",
    "directions": "direction",
    "world": "world",
    "card": "character",
    "plan": "opening",
}


def _build_setup_waiting_item(
    setup: dict[str, Any], ai_state: dict[str, Any]
) -> dict[str, Any] | None:
    """Việc của sách đang thiết lập: AI đang chạy > AI lỗi > kết quả chờ tác giả."""
    ai_run, ai_error = ai_state["ai_run"], ai_state["ai_error"]
    active = ai_run or ai_error
    if active:
        subject = _SETUP_ROLE_SUBJECTS.get(active["role"]) or (
            "scenes" if active["scenes"] else "questions"
        )
        return {
            "kind": f"{subject}_{'running' if ai_run else 'error'}",
            "started_at": ai_run["started_at"] if ai_run else None,
        }
    kind = None
    latest = setup["question_rounds_json"][-1] if setup["question_rounds_json"] else None
    # Ý tưởng đã sửa sau lượt hỏi thì tác giả đang viết tiếp, câu hỏi cũ không còn chờ.
    is_asking = latest is not None and latest["basis"] == setup["idea_basis"]
    if setup["current_step"] != "idea":
        # Đã có ba hướng rồi mới sửa ý: các câu hỏi theo ý mới chờ tới khi trả lời hết.
        is_asking = (
            is_asking
            and "direction" in setup["stale_steps"]
            and (not latest["questions"] or any(q["answer"] is None for q in latest["questions"]))
        )
    if is_asking and latest["questions"]:
        kind = "scenes_waiting" if latest["scenes"] else "questions_waiting"
    elif is_asking and latest["mismatch"]:
        kind = "mismatch_waiting"
    elif setup["current_step"] == "direction" and setup["direction_rounds_json"]:
        chosen = setup["chosen_direction_json"]
        is_settled = chosen and chosen["round_count"] == len(setup["direction_rounds_json"])
        kind = "direction_chosen" if is_settled else "directions_waiting"
    elif setup["current_step"] == "world":
        world = setup["setting_draft_json"].get("world")
        kind = "world_waiting" if world and not world["is_accepted"] else None
    elif setup["current_step"] == "character":
        people = setup["setting_draft_json"].get("people") or {"card_choices": {}}
        if any(choice["pick"] is None for choice in people["card_choices"].values()):
            kind = "card_waiting"
    elif setup["current_step"] == "opening":
        opening = setup["setting_draft_json"].get("opening")
        kind = "plan_waiting" if opening and opening["plan"] else None
    return {"kind": kind, "started_at": None} if kind else None


def _author_text_excerpt(text: str) -> str:
    """Câu đầu của ô ý tưởng, để nhận ra cuốn chưa đặt tên."""
    line = next((part.strip() for part in text.splitlines() if part.strip()), "")
    matched = re.match(r".*?[.!?…]+(?=\s|$)", line)
    sentence = matched.group(0) if matched else line
    if len(sentence) <= _EXCERPT_MAX_CHARS:
        return sentence
    return sentence[: _EXCERPT_MAX_CHARS - 1].rstrip() + "…"


def _build_shelf_payload(connection: Any) -> dict[str, Any]:
    """Đọc toàn bộ dữ liệu tủ sách và thùng rác bằng số câu SQL cố định."""
    all_books = [
        dict(row)
        for row in connection.execute(
            "SELECT id, title, description, created_at, updated_at, deleted, setup_status "
            "FROM book ORDER BY id ASC"
        ).fetchall()
    ]
    setup_by_book = {
        int(row["book_id"]): _decode_setup_row(dict(row))
        for row in connection.execute(
            "SELECT s.* FROM book_setup s "
            "JOIN book b ON b.id = s.book_id WHERE b.setup_status = 'preparing'"
        ).fetchall()
    }

    # 1. Chương chưa xóa của mọi sách (kèm cờ has_text tính ngay ở SQLite)
    chapters_by_book: dict[int, list[dict[str, Any]]] = {}
    chap_rows = connection.execute(
        f"SELECT c.id, c.book_id, c.number, c.title, c.plot_unit_id, "
        f"c.current_chapter_version_id, c.summarized_chapter_version_id, "
        f"c.ledger_undone_pending, "
        f"CASE WHEN c.current_chapter_version_id IS NOT NULL "
        f"AND TRIM(COALESCE(cv.content, ''), {_SQL_WS_CHARS}) != '' "
        f"THEN 1 ELSE 0 END AS has_text "
        f"FROM chapter c "
        f"LEFT JOIN chapter_version cv ON cv.id = c.current_chapter_version_id "
        f"WHERE c.deleted = 0 "
        f"ORDER BY c.book_id ASC, c.number ASC, c.id ASC"
    ).fetchall()
    for row in chap_rows:
        bid = int(row["book_id"])
        cur_ver_id = (
            int(row["current_chapter_version_id"])
            if row["current_chapter_version_id"] is not None
            else None
        )
        sum_ver_id = (
            int(row["summarized_chapter_version_id"])
            if row["summarized_chapter_version_id"] is not None
            else None
        )
        raw_pu_id = row["plot_unit_id"]
        chapters_by_book.setdefault(bid, []).append(
            {
                "id": int(row["id"]),
                "book_id": bid,
                "number": int(row["number"]),
                "title": str(row["title"]),
                "plot_unit_id": int(raw_pu_id) if raw_pu_id is not None else None,
                "current_chapter_version_id": cur_ver_id,
                "summarized_chapter_version_id": sum_ver_id,
                "has_text": bool(row["has_text"]),
                "needs_resave": bool(sum_ver_id is not None and sum_ver_id != cur_ver_id),
                "ledger_undone_pending": bool(row["ledger_undone_pending"]),
                "middle_locked": False,
            }
        )

    for book_chaps in chapters_by_book.values():
        max_with_ver = max(
            (
                ch["number"]
                for ch in book_chaps
                if ch["current_chapter_version_id"] is not None
            ),
            default=None,
        )
        if max_with_ver is not None:
            for ch in book_chaps:
                ch["middle_locked"] = bool(
                    ch["current_chapter_version_id"] is not None
                    and ch["number"] < max_with_ver
                )

    # 2. Hồi của mọi sách
    acts_by_book: dict[int, list[dict[str, Any]]] = {}
    act_rows = connection.execute(
        "SELECT id, book_id, parent_id, title, status, planned_chapters "
        "FROM plot_unit WHERE level = 'act' ORDER BY book_id ASC, id ASC"
    ).fetchall()
    for row in act_rows:
        acts_by_book.setdefault(int(row["book_id"]), []).append(dict(row))

    # 3. Lượt viết mới nhất của mỗi chương chưa xóa
    latest_run_by_book: dict[int, dict[int, dict[str, Any]]] = {}
    run_rows = connection.execute(
        "SELECT wr.id, wr.chapter_id, wr.status, c.book_id, c.number AS chapter_number "
        "FROM writing_run wr "
        "JOIN chapter c ON wr.chapter_id = c.id "
        "WHERE c.deleted = 0 "
        "AND wr.id IN ("
        "    SELECT MAX(wr2.id) "
        "    FROM writing_run wr2 "
        "    JOIN chapter c2 ON wr2.chapter_id = c2.id "
        "    WHERE c2.deleted = 0 "
        "    GROUP BY wr2.chapter_id"
        ")"
    ).fetchall()
    for row in run_rows:
        bid = int(row["book_id"])
        cid = int(row["chapter_id"])
        latest_run_by_book.setdefault(bid, {})[cid] = {
            "id": int(row["id"]),
            "chapter_id": cid,
            "status": str(row["status"] or ""),
            "chapter_number": int(row["chapter_number"]),
        }

    # 4. Đề xuất chờ duyệt (lọc bỏ bản superseded và mục của người đã bỏ theo cùng logic với list_book_proposals)
    latest_prop_by_book_subject: dict[int, dict[tuple[Any, ...], int]] = {}
    prop_count_by_book: dict[int, int] = {}
    max_prop_chap_by_book: dict[int, tuple[int, int]] = {}
    prop_rows = connection.execute(
        "SELECT p.id, p.book_id, p.kind, p.character_id, p.payload_json, p.status, "
        "ch.id AS chapter_id, ch.number AS chapter_number "
        "FROM proposal p "
        "JOIN chapter_version cv ON cv.id = p.chapter_version_id "
        "JOIN chapter ch ON ch.id = cv.chapter_id "
        "JOIN book b ON b.id = p.book_id "
        "WHERE b.deleted = 0 AND ch.deleted = 0 "
        "ORDER BY p.book_id ASC, ch.number DESC, p.id DESC"
    ).fetchall()
    active_ids = _list_active_character_ids(connection)
    for row in prop_rows:
        bid = int(row["book_id"])
        pid = int(row["id"])
        raw_cid = row["character_id"]
        char_id = int(raw_cid) if raw_cid is not None else None
        payload = _parse_json_dict(row["payload_json"])
        skey = _proposal_subject_key(str(row["kind"]), char_id, payload)
        subj_map = latest_prop_by_book_subject.setdefault(bid, {})
        if skey is not None and skey not in subj_map:
            subj_map[skey] = pid
        if str(row["status"]) != "pending":
            continue
        if skey is not None and subj_map.get(skey) != pid:
            continue
        if _is_about_removed_person(str(row["kind"]), char_id, payload, active_ids):
            continue
        prop_count_by_book[bid] = prop_count_by_book.get(bid, 0) + 1
        chap_key = (int(row["chapter_number"]), int(row["chapter_id"]))
        prev_max = max_prop_chap_by_book.get(bid)
        if prev_max is None or chap_key > prev_max:
            max_prop_chap_by_book[bid] = chap_key

    # 5. Năm câu SQL gộp lấy mốc sửa mới nhất theo thời điểm thật (julianday)
    max_ts_candidates: dict[int, list[str | None]] = {}

    def _collect_max_ts(sql: str) -> None:
        for r in connection.execute(sql).fetchall():
            max_ts_candidates.setdefault(int(r[0]), []).append(str(r[1]))

    _collect_max_ts(
        "SELECT c.book_id, cv.created_at, MAX(julianday(cv.created_at)) "
        "FROM chapter_version cv "
        "JOIN chapter c ON c.id = cv.chapter_id "
        "WHERE c.deleted = 0 AND julianday(cv.created_at) IS NOT NULL "
        "GROUP BY c.book_id"
    )
    _collect_max_ts(
        "SELECT c.book_id, wr.created_at, MAX(julianday(wr.created_at)) "
        "FROM writing_run wr "
        "JOIN chapter c ON c.id = wr.chapter_id "
        "WHERE c.deleted = 0 AND julianday(wr.created_at) IS NOT NULL "
        "GROUP BY c.book_id"
    )
    _collect_max_ts(
        "SELECT book_id, created_at, MAX(julianday(created_at)) "
        "FROM author_edit "
        "WHERE julianday(created_at) IS NOT NULL "
        "GROUP BY book_id"
    )
    _collect_max_ts(
        "SELECT ch.book_id, ccv.created_at, MAX(julianday(ccv.created_at)) "
        "FROM character_core_version ccv "
        "JOIN character ch ON ch.id = ccv.character_id "
        "WHERE julianday(ccv.created_at) IS NOT NULL "
        "GROUP BY ch.book_id"
    )
    _collect_max_ts(
        "SELECT book_id, updated_at, MAX(julianday(updated_at)) "
        "FROM character_pair "
        "WHERE julianday(updated_at) IS NOT NULL "
        "GROUP BY book_id"
    )

    books_out: list[dict[str, Any]] = []
    trashed_out: list[dict[str, Any]] = []
    setup_out: list[dict[str, Any]] = []

    for book in all_books:
        bid = int(book["id"])
        setup = setup_by_book.get(bid)
        setup_info = {
            "current_step": setup["current_step"] if setup is not None else None,
            "author_text_excerpt": (
                _author_text_excerpt(setup["author_text"]) if setup is not None else ""
            ),
        }
        chaps = chapters_by_book.get(bid, [])
        written_chapters = [c for c in chaps if c["has_text"]]
        written_count = len(written_chapters)

        if int(book.get("deleted") or 0) != 0:
            trashed_out.append(
                {
                    "id": bid,
                    "title": str(book.get("title") or ""),
                    "written_chapter_count": written_count,
                    "updated_at": _normalize_iso_with_tz(str(book.get("updated_at") or "")),
                    **setup_info,
                }
            )
            continue

        if str(book["setup_status"]) == "preparing":
            waiting_item = None
            if setup is not None:
                waiting_item = _build_setup_waiting_item(
                    setup, read_book_setup_ai_state(connection, bid)
                )
                if waiting_item:
                    # Tên phần đi theo việc đang chờ: lần đầu xin ba hướng thì current_step còn là idea.
                    subject = waiting_item["kind"].split("_")[0]
                    setup_info["current_step"] = _SETUP_SUBJECT_STEPS.get(subject, "idea")
            setup_out.append(
                {
                    "id": bid,
                    "title": str(book.get("title") or ""),
                    **setup_info,
                    "last_edited_at": _normalize_iso_with_tz(str(book.get("updated_at") or "")),
                    "waiting_item": waiting_item,
                }
            )
            continue

        act_units = acts_by_book.get(bid, [])
        has_acts = len(act_units) > 0
        chapters_by_act: dict[int, list[dict[str, Any]]] = {}
        unassigned_chapters: list[dict[str, Any]] = []
        act_ids_set = {int(u["id"]) for u in act_units}
        for ch in chaps:
            pu_id = ch.get("plot_unit_id")
            if pu_id is not None and pu_id in act_ids_set:
                chapters_by_act.setdefault(pu_id, []).append(ch)
            else:
                unassigned_chapters.append(ch)

        act_views: list[dict[str, Any]] = []
        act_view_by_id: dict[int, dict[str, Any]] = {}
        planned_total_chapters = 0
        if has_acts:
            running_max_num = max((c["number"] for c in chaps), default=0)
            planned_map = _compute_act_planned_chapter_numbers(
                act_units, chapters_by_act, running_max_num
            )
            for act_idx, act in enumerate(act_units, start=1):
                aid = int(act["id"])
                act_chaps = chapters_by_act.get(aid, [])
                raw_title = str(act.get("title") or "").strip()
                display_title = _format_unit_title("act", act_idx, raw_title)
                planned_ch_numbers = planned_map.get(aid, [])
                planned_total_chapters += len(act_chaps) + len(planned_ch_numbers)
                av = {
                    "id": aid,
                    "act_number": act_idx,
                    "display_title": display_title,
                    "status": str(act.get("status") or ""),
                }
                act_views.append(av)
                act_view_by_id[aid] = av
            planned_total_chapters += len(unassigned_chapters)
        else:
            planned_total_chapters = len(chaps)

        latest_written = written_chapters[-1] if written_chapters else None
        latest_written_num = latest_written["number"] if latest_written else 0
        next_unwritten = next(
            (c for c in chaps if not c["has_text"] and c["number"] > latest_written_num),
            None,
        )
        if next_unwritten is not None:
            next_chapter_id: int | None = next_unwritten["id"]
            next_chapter_number = next_unwritten["number"]
            next_act_id = next_unwritten.get("plot_unit_id")
        else:
            next_chapter_id = None
            next_chapter_number = chaps[-1]["number"] + 1 if chaps else 1
            active_or_planned = next(
                (a for a in act_views if a["status"] == "active"), None
            ) or next((a for a in act_views if a["status"] == "planned"), None)
            next_act_id = active_or_planned["id"] if active_or_planned else None

        next_act = act_view_by_id.get(next_act_id) if next_act_id is not None else None
        if next_act is None and act_views:
            next_act = next(
                (a for a in act_views if a["status"] == "active"), None
            ) or next((a for a in act_views if a["status"] == "planned"), None)

        current_act_view = next_act or (act_views[-1] if act_views else None)
        current_act_number = current_act_view["act_number"] if current_act_view else None
        current_act_title = current_act_view["display_title"] if current_act_view else None

        previous_resave_chapter: dict[str, Any] | None = None
        if latest_written is not None and (
            latest_written["needs_resave"] or latest_written["ledger_undone_pending"]
        ):
            previous_resave_chapter = {
                "id": latest_written["id"],
                "number": latest_written["number"],
                "title": latest_written["title"],
                "needs_resave": bool(latest_written["needs_resave"]),
                "ledger_undone_pending": bool(latest_written["ledger_undone_pending"]),
            }

        waiting_item = _build_waiting_item_for_book(
            chaps,
            latest_run_by_book.get(bid, {}),
            prop_count_by_book.get(bid, 0),
            max_prop_chap_by_book.get(bid),
        )

        candidates = [str(book.get("updated_at") or "")] + max_ts_candidates.get(bid, [])
        last_edited_at = _pick_latest_timestamp(candidates)

        books_out.append(
            {
                "id": bid,
                "title": str(book.get("title") or ""),
                "description": str(book.get("description") or ""),
                "created_at": _normalize_iso_with_tz(str(book.get("created_at") or "")),
                "last_edited_at": last_edited_at,
                "written_chapter_count": written_count,
                "planned_total_chapters": planned_total_chapters,
                "current_act_number": current_act_number,
                "current_act_title": current_act_title,
                "next_chapter_id": next_chapter_id,
                "next_chapter_number": next_chapter_number,
                "previous_resave_chapter": previous_resave_chapter,
                "waiting_item": waiting_item,
            }
        )

    books_out.sort(
        key=lambda b: (_parse_timestamp_utc(b["last_edited_at"]) or 0.0, int(b["id"])),
        reverse=True,
    )
    setup_out.sort(
        key=lambda b: (_parse_timestamp_utc(b["last_edited_at"]) or 0.0, int(b["id"])),
        reverse=True,
    )
    trashed_out.sort(
        key=lambda b: (_parse_timestamp_utc(b["updated_at"]) or 0.0, int(b["id"])),
        reverse=True,
    )
    return {
        "books": books_out,
        "setup_books": setup_out,
        "trashed_books": trashed_out,
    }


@router.get("/api/shelf")
def get_shelf(request: Request) -> dict[str, Any]:
    """Trả dữ liệu chỉ đọc cho màn Tủ sách và Thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return _build_shelf_payload(connection)
    finally:
        connection.close()
