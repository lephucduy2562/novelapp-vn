"""Quản lý khung lượt viết chương (writing_run): trạng thái, chạy tiếp, dừng và khôi phục."""

import copy
from datetime import datetime
import hashlib
import json
import sqlite3
import threading
from typing import Any, Callable
import unicodedata

import httpx

from app.ai_gateway import AIGatewayError, AIGatewayStoppedError
from app.ai_gateway.client import VALID_WRITING_STEP_ERROR_KINDS
from app.api import _extract_error_meta, _tag_error
from app.pipeline.brief import _run_briefing_step
from app.pipeline.draft import _run_drafting_step
from app.pipeline.outline import (
    _k14_errors,
    _outline_shape_errors,
    _parse_proposed_debts,
    _parse_proposed_facts,
    _parse_proposed_threads,
    _run_outline_step,
)
from app.pipeline.refine import _run_refining_step
from app.pipeline.summarize import _run_summarizing_step
from app.pipeline.update_state import _run_updating_state_step, reset_chapter_ledger
from app.storage import get_book, get_chapter, is_middle_chapter
from app.storage.library import _VALID_CHAPTER_VERSION_SOURCES
from app.world.character import (
    _FREE_TEXT_FIELD_SPECS,
    _validate_free_text,
    _validate_name,
    list_characters,
)
from app.world.foreshadow import (
    _validate_content as _validate_foreshadow_content,
    _validate_kind as _validate_foreshadow_kind,
    _validate_label as _validate_foreshadow_label,
    _validate_weight as _validate_foreshadow_weight,
)
from app.world.ledger_change import _insert_ledger_change_in_tx
from app.world.plot_thread import (
    _max_active_position,
    _validate_level as _validate_thread_level,
    _validate_question as _validate_thread_question,
    _validate_stakes as _validate_thread_stakes,
    _validate_title as _validate_thread_title,
)
from app.world.story_fact import (
    _validate_content as _validate_fact_content,
    _validate_label as _validate_fact_label,
)

VALID_WRITING_RUN_STATUSES: frozenset[str] = frozenset(
    {
        "outlining",
        "awaiting_outline_approval",
        "briefing",
        "drafting",
        "refining",
        "summarizing",
        "updating_state",
        "done",
        "error",
    }
)

_MAX_DIRECTION_LENGTH = 2000
_MIDDLE_CHAPTER_LOCKED_MESSAGE = (
    "Chỉ chương mới nhất được chạy AI lại hoặc xóa. Chương này vẫn sửa chữ tay được."
)
_IN_PROGRESS_STATUSES: frozenset[str] = frozenset(
    {
        "outlining",
        "awaiting_outline_approval",
        "briefing",
        "drafting",
        "refining",
        "summarizing",
        "updating_state",
    }
)
_RUNNING_STEP_STATUSES: frozenset[str] = frozenset(
    {"outlining", "briefing", "drafting", "refining", "summarizing", "updating_state"}
)
_NEXT_STATUS: dict[str, str] = {
    "outlining": "awaiting_outline_approval",
    "briefing": "drafting",
    "drafting": "refining",
    "refining": "summarizing",
    "summarizing": "updating_state",
    "updating_state": "done",
}
_STEP_STATUS_TO_ROLE: dict[str, str] = {
    "outlining": "outline",
    "briefing": "brief",
    "drafting": "draft",
    "refining": "refine",
    "summarizing": "summarize",
    "updating_state": "update_state",
}

_STEP_HANDLERS: dict[str, Callable[..., None]] = {
    "outlining": _run_outline_step,
    "briefing": _run_briefing_step,
    "drafting": _run_drafting_step,
    "refining": _run_refining_step,
    "summarizing": _run_summarizing_step,
    "updating_state": _run_updating_state_step,
}


class WritingRunStateError(ValueError):
    """Ném ra khi thao tác không hợp lệ với trạng thái hiện tại của lượt viết."""


class PreviousChapterNeedsResaveError(WritingRunStateError):
    """Ném ra khi chương có chữ gần nhất đứng trước mang cờ 'cần lưu lại'."""

    code = "PREVIOUS_CHAPTER_NEEDS_RESAVE"

    def __init__(
        self,
        previous_chapter_id: int,
        previous_chapter_number: int,
        chapter_number: int,
    ) -> None:
        self.previous_chapter_id = int(previous_chapter_id)
        self.previous_chapter_number = int(previous_chapter_number)
        self.chapter_number = int(chapter_number)
        super().__init__(
            f"Chương {self.previous_chapter_number} đã sửa sau lần lưu gần nhất; "
            f"cần lưu lại trước khi lập dàn ý chương {self.chapter_number}."
        )


def find_previous_written_chapter_needing_resave(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> dict[str, Any] | None:
    """Tìm chương có chữ gần nhất đứng trước chương N nếu nó đang mang cờ 'cần lưu lại'."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        return None
    row = connection.execute(
        "SELECT id "
        "FROM chapter "
        "WHERE book_id = ? AND deleted = 0 AND number < ? "
        "AND current_chapter_version_id IS NOT NULL "
        "ORDER BY number DESC, id DESC LIMIT 1",
        (int(chapter["book_id"]), int(chapter["number"])),
    ).fetchone()
    if row is None:
        return None
    prev_ch = get_chapter(connection, int(row["id"]))
    if prev_ch is not None and bool(prev_ch.get("needs_resave")):
        return prev_ch
    return None


_STOP_EVENTS_LOCK = threading.Lock()
_STOP_DB_LOCK = threading.Lock()
_STOP_EVENTS: dict[int, threading.Event] = {}
_STEP_MODEL_OVERRIDES_LOCK = threading.Lock()
_STEP_MODEL_OVERRIDES: dict[int, tuple[str, str]] = {}
_RUN_ERROR_META_LOCK = threading.Lock()
_RUN_ERROR_META: dict[int, dict[str, Any]] = {}
_STARTUP_INTERRUPTED_LOCK = threading.Lock()
_STARTUP_INTERRUPTED_RUN_KEYS: set[tuple[str, int]] = set()
_STEP_STARTED_AT_LOCK = threading.Lock()
_STEP_STARTED_AT: dict[int, tuple[str, str]] = {}


def _record_step_started(writing_run_id: int, step_status: str) -> None:
    """Ghi nhận thời điểm bắt đầu bước đang chạy trong bộ nhớ (chỉ đọc ở overview)."""
    with _STEP_STARTED_AT_LOCK:
        _STEP_STARTED_AT[int(writing_run_id)] = (str(step_status), _now_iso())


def _get_step_started_at(writing_run_id: int, step_status: str) -> str | None:
    """Lấy thời điểm bắt đầu bước đang chạy nếu khớp trạng thái hiện tại."""
    with _STEP_STARTED_AT_LOCK:
        entry = _STEP_STARTED_AT.get(int(writing_run_id))
        if entry is not None and entry[0] == str(step_status):
            return entry[1]
        return None


def _clear_step_started(writing_run_id: int) -> None:
    """Xóa mốc bắt đầu bước khi lượt viết rời trạng thái đang chạy."""
    with _STEP_STARTED_AT_LOCK:
        _STEP_STARTED_AT.pop(int(writing_run_id), None)


def _db_identity(connection: sqlite3.Connection) -> str:
    try:
        rows = connection.execute("PRAGMA database_list").fetchall()
        for r in rows:
            if r[1] == "main":
                file_path = str(r[2] or "").strip()
                if file_path:
                    return file_path
    except Exception:
        pass
    return f"mem:{id(connection)}"


def _clear_interrupted_flag(
    connection: sqlite3.Connection,
    writing_run_id: int,
) -> None:
    key = (_db_identity(connection), int(writing_run_id))
    with _STARTUP_INTERRUPTED_LOCK:
        _STARTUP_INTERRUPTED_RUN_KEYS.discard(key)


def _attach_interrupted_flag(
    connection: sqlite3.Connection,
    run: dict[str, Any],
) -> None:
    key = (_db_identity(connection), int(run["id"]))
    is_server_off_error = (
        run.get("status") == "error"
        and str(run.get("error") or "").strip() == "Máy chủ đã tắt khi lượt viết đang chạy."
    )
    with _STARTUP_INTERRUPTED_LOCK:
        if not is_server_off_error:
            _STARTUP_INTERRUPTED_RUN_KEYS.discard(key)
            run["interrupted_at_startup"] = False
        else:
            run["interrupted_at_startup"] = key in _STARTUP_INTERRUPTED_RUN_KEYS


def _record_run_error_meta(
    writing_run_id: int,
    *,
    failed_status: str,
    error_message: str,
    error_code: str | None = None,
    error_params: dict[str, Any] | None = None,
    error_kind: str | None = None,
) -> None:
    with _RUN_ERROR_META_LOCK:
        _RUN_ERROR_META[writing_run_id] = {
            "failed_status": failed_status,
            "error": error_message,
            "error_code": error_code,
            "error_params": dict(error_params) if isinstance(error_params, dict) else None,
            "error_kind": error_kind,
        }


def _clear_run_error_meta(writing_run_id: int) -> None:
    with _RUN_ERROR_META_LOCK:
        _RUN_ERROR_META.pop(writing_run_id, None)


def _resolve_run_step_error_kind(
    connection: sqlite3.Connection,
    run: dict[str, Any],
) -> str | None:
    """Lấy error_kind từ bước lỗi mới nhất của đúng lượt và vai, chỉ xét sau lần chạy thành công gần nhất."""
    if run.get("status") != "error":
        return None
    if str(run.get("error") or "").strip() == "Đã dừng theo yêu cầu.":
        return "stopped"
    role = _STEP_STATUS_TO_ROLE.get(str(run.get("failed_status") or ""))
    if not role:
        return None
    rows = connection.execute(
        "SELECT id, error, error_kind FROM writing_step "
        "WHERE writing_run_id = ? AND role = ? "
        "ORDER BY id DESC",
        (int(run["id"]), role),
    ).fetchall()
    for row in rows:
        err_text = str(row["error"] or "").strip()
        err_kind = row["error_kind"]
        if not err_text and not err_kind:
            return None
        if isinstance(err_kind, str) and err_kind in VALID_WRITING_STEP_ERROR_KINDS:
            return err_kind
    return None


def _enrich_run_error_fields(
    connection: sqlite3.Connection,
    run: dict[str, Any],
) -> None:
    """Bổ sung error_kind, error_code, error_params cho lượt đang ở trạng thái error."""
    if run.get("status") != "error":
        return

    raw_err = str(run.get("error") or "").strip()
    if raw_err == "Đã dừng theo yêu cầu.":
        run["error_kind"] = "stopped"
        run["error_code"] = "ai_err_stopped"
        run["error_params"] = None
        return
    if raw_err == "Máy chủ đã tắt khi lượt viết đang chạy.":
        run["error_kind"] = None
        run["error_code"] = "run_now_server_off"
        run["error_params"] = None
        return
    from app.pipeline.action_lock import STALE_INPUT_RUN_MESSAGE

    if raw_err == STALE_INPUT_RUN_MESSAGE:
        stale_step_labels = {
            "outlining": "lập dàn ý",
            "briefing": "soạn bản giao",
            "drafting": "viết chương",
            "refining": "sửa văn",
            "summarizing": "ghi biên niên",
            "updating_state": "cập nhật sổ",
        }
        run["error_kind"] = None
        run["error_code"] = "sf_run_stale"
        run["error_params"] = {
            "n": run.get("chapter_number"),
            "step": stale_step_labels.get(str(run.get("failed_status") or ""), ""),
        }
        return

    step_error_kind = _resolve_run_step_error_kind(connection, run)
    cached: dict[str, Any] | None = None
    with _RUN_ERROR_META_LOCK:
        entry = _RUN_ERROR_META.get(int(run["id"]))
        if (
            entry is not None
            and entry.get("failed_status") == run.get("failed_status")
            and entry.get("error") == run.get("error")
        ):
            cached = dict(entry)

    error_code = cached.get("error_code") if cached else None
    error_params = cached.get("error_params") if cached else None
    final_error_kind = step_error_kind
    if final_error_kind is None and cached:
        cached_kind = cached.get("error_kind")
        # Chỉ dùng error_kind từ cache khi chưa có error_code riêng (tránh gán nhầm lỗi lần trước)
        if (
            not error_code
            and isinstance(cached_kind, str)
            and cached_kind in VALID_WRITING_STEP_ERROR_KINDS
        ):
            final_error_kind = cached_kind

    run["error_kind"] = final_error_kind
    run["error_code"] = error_code
    run["error_params"] = error_params


def _set_step_model_override(
    writing_run_id: int,
    role: str,
    model_name: str,
) -> None:
    with _STEP_MODEL_OVERRIDES_LOCK:
        _STEP_MODEL_OVERRIDES[writing_run_id] = (role, model_name)


def _get_step_model_override(
    writing_run_id: int | None,
    role: str,
) -> str | None:
    if writing_run_id is None:
        return None
    with _STEP_MODEL_OVERRIDES_LOCK:
        entry = _STEP_MODEL_OVERRIDES.get(writing_run_id)
        if entry is not None and entry[0] == role:
            return entry[1]
    return None


def _clear_step_model_override(writing_run_id: int) -> None:
    with _STEP_MODEL_OVERRIDES_LOCK:
        _STEP_MODEL_OVERRIDES.pop(writing_run_id, None)


def _resolve_run_fallback_model(
    connection: sqlite3.Connection,
    run: dict[str, Any],
) -> str | None:
    if run.get("status") != "error":
        return None
    role = _STEP_STATUS_TO_ROLE.get(str(run.get("failed_status") or ""))
    if not role:
        return None
    book_id = run.get("book_id")
    if book_id is None:
        return None
    from app.preset import get_effective_preset

    effective = get_effective_preset(connection, int(book_id))
    fb_map = effective.get("role_fallback_models")
    raw_fb = fb_map.get(role) if isinstance(fb_map, dict) else None
    if isinstance(raw_fb, str) and raw_fb.strip():
        return raw_fb.strip()
    return None


def _register_stop_event(writing_run_id: int) -> threading.Event:
    ev = threading.Event()
    with _STOP_EVENTS_LOCK:
        _STOP_EVENTS[writing_run_id] = ev
    return ev


def _get_stop_event(writing_run_id: int | None) -> threading.Event | None:
    if writing_run_id is None:
        return None
    with _STOP_EVENTS_LOCK:
        return _STOP_EVENTS.get(writing_run_id)


def _signal_stop_event(writing_run_id: int) -> None:
    with _STOP_EVENTS_LOCK:
        ev = _STOP_EVENTS.get(writing_run_id)
        if ev is not None:
            ev.set()


def _unset_stop_event(writing_run_id: int) -> None:
    with _STOP_EVENTS_LOCK:
        ev = _STOP_EVENTS.get(writing_run_id)
        if ev is not None:
            ev.clear()


def _clear_stop_event(
    writing_run_id: int,
    expected: threading.Event | None = None,
) -> None:
    with _STOP_EVENTS_LOCK:
        if expected is None or _STOP_EVENTS.get(writing_run_id) is expected:
            _STOP_EVENTS.pop(writing_run_id, None)


def _assert_run_step_active(
    connection: sqlite3.Connection,
    writing_run_id: int | None,
    expected_status: str,
) -> None:
    """Kiểm lượt viết chưa bị dừng (bộ nhớ và DB trong cùng giao dịch) trước khi ghi kết quả."""
    if writing_run_id is None:
        return
    ev = _get_stop_event(writing_run_id)
    if ev is None:
        return
    if ev.is_set():
        if connection.in_transaction:
            connection.rollback()
        raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")

    row = connection.execute(
        "SELECT status FROM writing_run WHERE id = ?",
        (writing_run_id,),
    ).fetchone()
    if row is None or str(row["status"]) != expected_status:
        if connection.in_transaction:
            connection.rollback()
        raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")


def _save_chapter_content_in_tx(
    connection: sqlite3.Connection,
    chapter_id: int,
    content: str,
    source: str,
) -> int:
    """Chèn phiên bản chương và trỏ current_chapter_version_id trong giao dịch hiện tại (không commit)."""
    if source not in _VALID_CHAPTER_VERSION_SOURCES:
        raise ValueError(
            f"Nguồn phiên bản không hợp lệ: '{source}'. "
            f"Chỉ chấp nhận: {', '.join(_VALID_CHAPTER_VERSION_SOURCES)}."
        )
    existing = get_chapter(connection, chapter_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    from app.storage.library import validate_chapter_text_encoding

    norm_content = unicodedata.normalize("NFC", content)
    validate_chapter_text_encoding(norm_content)
    digest = hashlib.sha256(norm_content.encode("utf-8")).hexdigest()
    now = _now_iso()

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
    return version_row_id


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _row_to_run_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "chapter_id": row["chapter_id"],
        "direction": row["direction"],
        "status": row["status"],
        "failed_status": row["failed_status"],
        "error": row["error"],
        "draft_chapter_version_id": row["draft_chapter_version_id"],
        "created_at": row["created_at"],
        "book_id": row["book_id"],
        "chapter_number": row["chapter_number"],
        "chapter_title": row["chapter_title"],
    }


def _pick_latest_iso(candidates: list[str | None]) -> str | None:
    """Chọn mốc thời gian ISO-8601 muộn nhất trong danh sách."""
    best_raw: str | None = None
    best_key: tuple[int, float, str] | None = None
    for val in candidates:
        if not val:
            continue
        raw = str(val)
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            key = (1, dt.timestamp(), raw)
        except Exception:
            key = (0, 0.0, raw)
        if best_key is None or key > best_key:
            best_key = key
            best_raw = raw
    return best_raw


def _attach_last_activity_at(
    connection: sqlite3.Connection,
    runs: list[dict[str, Any]],
) -> None:
    """Gắn last_activity_at = muộn nhất trong created_at lượt, approved_at dàn ý và created_at lần gọi AI cuối."""
    if not runs:
        return
    run_ids = [int(r["id"]) for r in runs if r.get("id") is not None]
    chapter_ids = list({int(r["chapter_id"]) for r in runs if r.get("chapter_id") is not None})

    step_times_by_run: dict[int, list[str | None]] = {}
    if run_ids:
        r_ph = ", ".join("?" for _ in run_ids)
        step_rows = connection.execute(
            f"SELECT writing_run_id, created_at FROM writing_step "
            f"WHERE writing_run_id IN ({r_ph})",
            tuple(run_ids),
        ).fetchall()
        for s_row in step_rows:
            step_times_by_run.setdefault(int(s_row["writing_run_id"]), []).append(
                str(s_row["created_at"]) if s_row["created_at"] else None
            )

    approved_by_chap: dict[int, str | None] = {}
    if chapter_ids:
        c_ph = ", ".join("?" for _ in chapter_ids)
        cp_rows = connection.execute(
            f"SELECT chapter_id, approved_at FROM chapter_plan "
            f"WHERE chapter_id IN ({c_ph})",
            tuple(chapter_ids),
        ).fetchall()
        for cp_row in cp_rows:
            approved_by_chap[int(cp_row["chapter_id"])] = (
                str(cp_row["approved_at"]) if cp_row["approved_at"] else None
            )

    for run_dict in runs:
        rid = int(run_dict["id"])
        cid = int(run_dict["chapter_id"])
        candidates: list[str | None] = [
            str(run_dict["created_at"]) if run_dict.get("created_at") else None,
            approved_by_chap.get(cid),
        ]
        candidates.extend(step_times_by_run.get(rid, []))
        run_dict["last_activity_at"] = _pick_latest_iso(candidates)


def _validate_chapter_not_trashed(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> dict[str, Any]:
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    book = get_book(connection, chapter["book_id"])
    if chapter["deleted"] != 0 or book is None or book["deleted"] != 0:
        raise _tag_error(
            ValueError("Chương đang ở thùng rác, không viết được."),
            "er_trashed",
            {"thing": "chương này"},
        )
    return chapter


def _validate_book_ready(connection: sqlite3.Connection, book_id: int) -> None:
    book = get_book(connection, book_id)
    if book is not None and book["setup_status"] != "ready":
        raise _tag_error(
            WritingRunStateError("Sách đang thiết lập nên chưa viết chương được."),
            "er_book_preparing",
        )


def _validate_direction(direction: Any) -> str:
    if not isinstance(direction, str):
        raise _tag_error(ValueError("Hãy gõ định hướng cho chương."), "run_direction_empty")
    normalized = unicodedata.normalize("NFC", direction).strip()
    if not normalized:
        raise _tag_error(ValueError("Hãy gõ định hướng cho chương."), "run_direction_empty")
    if len(normalized) > _MAX_DIRECTION_LENGTH:
        raise _tag_error(
            ValueError("Định hướng dài quá 2000 ký tự."),
            "run_direction_long",
            {"k": len(normalized)},
        )
    return normalized


def _ensure_no_other_in_progress_run(
    connection: sqlite3.Connection,
    chapter_id: int,
    exclude_run_id: int | None = None,
) -> None:
    if exclude_run_id is None:
        row = connection.execute(
            "SELECT id FROM writing_run "
            "WHERE chapter_id = ? "
            "AND status IN ('outlining', 'awaiting_outline_approval', 'briefing', 'drafting', 'refining', 'summarizing', 'updating_state') "
            "ORDER BY id DESC LIMIT 1",
            (chapter_id,),
        ).fetchone()
    else:
        row = connection.execute(
            "SELECT id FROM writing_run "
            "WHERE chapter_id = ? AND id != ? "
            "AND status IN ('outlining', 'awaiting_outline_approval', 'briefing', 'drafting', 'refining', 'summarizing', 'updating_state') "
            "ORDER BY id DESC LIMIT 1",
            (chapter_id, exclude_run_id),
        ).fetchone()

    if row is not None:
        chap_row = get_chapter(connection, chapter_id)
        chap_num = chap_row["number"] if chap_row is not None else chapter_id
        raise _tag_error(
            WritingRunStateError(
                f"Chương này đang có lượt viết chưa xong (lượt {row['id']}). Hãy dừng lượt đó trước."
            ),
            "run_already",
            {"n": chap_num},
        )


def _mark_run_error(
    connection: sqlite3.Connection,
    writing_run_id: int,
    failed_status: str,
    error_message: str,
) -> None:
    connection.execute(
        "UPDATE writing_run SET status = 'error', failed_status = ?, error = ? "
        "WHERE id = ? AND status = ?",
        (failed_status, error_message, writing_run_id, failed_status),
    )
    connection.commit()


def _execute_steps(
    connection: sqlite3.Connection,
    writing_run_id: int,
    outline: Any,
    config: dict[str, Any] | None,
    transport: httpx.BaseTransport | None,
    *,
    first_step_model_override: tuple[str, str] | None = None,
) -> None:
    current_outline = outline
    pending_override = first_step_model_override
    stop_event = _register_stop_event(writing_run_id)
    try:
        while True:
            if stop_event.is_set():
                break
            run = get_writing_run(connection, writing_run_id)
            if run is None or run["status"] not in _RUNNING_STEP_STATUSES:
                break

            step_status = run["status"]
            handler = _STEP_HANDLERS.get(step_status)
            if handler is None:
                _mark_run_error(
                    connection,
                    writing_run_id,
                    step_status,
                    f"Chưa có vai cho bước '{step_status}'.",
                )
                break

            step_outline = current_outline if step_status == "drafting" else None
            active_override_role: str | None = None
            if (
                pending_override is not None
                and pending_override[0] == step_status
                and step_status in _STEP_STATUS_TO_ROLE
            ):
                active_override_role = _STEP_STATUS_TO_ROLE[step_status]
                _set_step_model_override(
                    writing_run_id, active_override_role, pending_override[1]
                )
                pending_override = None

            try:
                _record_step_started(writing_run_id, step_status)
                try:
                    handler(connection, run, step_outline, config, transport)
                except AIGatewayStoppedError:
                    if connection.in_transaction:
                        connection.rollback()
                    with _STOP_DB_LOCK:
                        latest = get_writing_run(connection, writing_run_id)
                        if latest is not None and latest["status"] != "error":
                            target_failed = (
                                latest["status"]
                                if latest["status"] in _IN_PROGRESS_STATUSES
                                else step_status
                            )
                            _mark_run_error(
                                connection,
                                writing_run_id,
                                target_failed,
                                "Đã dừng theo yêu cầu.",
                            )
                    break
                except (AIGatewayError, ValueError) as err:
                    if connection.in_transaction:
                        connection.rollback()
                    err_code, err_params, err_kind = _extract_error_meta(err)
                    _record_run_error_meta(
                        writing_run_id,
                        failed_status=step_status,
                        error_message=str(err),
                        error_code=err_code,
                        error_params=err_params,
                        error_kind=err_kind,
                    )
                    _mark_run_error(connection, writing_run_id, step_status, str(err))
                    break
                except Exception as err:
                    if connection.in_transaction:
                        connection.rollback()
                    err_code, err_params, err_kind = _extract_error_meta(err)
                    _record_run_error_meta(
                        writing_run_id,
                        failed_status=step_status,
                        error_message=str(err),
                        error_code=err_code,
                        error_params=err_params,
                        error_kind=err_kind,
                    )
                    _mark_run_error(connection, writing_run_id, step_status, str(err))
                    raise
            finally:
                if active_override_role is not None:
                    _clear_step_model_override(writing_run_id)

            if stop_event.is_set():
                with _STOP_DB_LOCK:
                    latest = get_writing_run(connection, writing_run_id)
                    if latest is not None and latest["status"] != "error":
                        _mark_run_error(
                            connection,
                            writing_run_id,
                            step_status,
                            "Đã dừng theo yêu cầu.",
                        )
                break

            next_status = _NEXT_STATUS[step_status]
            cur = connection.execute(
                "UPDATE writing_run SET status = ? WHERE id = ? AND status = ?",
                (next_status, writing_run_id, step_status),
            )
            connection.commit()
            if cur.rowcount == 0:
                break

            if next_status == "done":
                from app.pipeline.outline import get_chapter_plan
                from app.preset import get_effective_preset, is_switch_on
                from app.world.foreshadow import (
                    auto_drop_stale_debts,
                    record_foreshadow_touches,
                )
                from app.world.plot_thread import record_plot_thread_progress
                from app.world.plot_unit import close_plot_unit, get_chapter_plot_unit_id

                chap_info = connection.execute(
                    "SELECT book_id, number FROM chapter WHERE id = ? AND deleted = 0",
                    (int(run["chapter_id"]),),
                ).fetchone()
                update_state_on = (
                    is_switch_on(
                        get_effective_preset(connection, int(chap_info["book_id"])),
                        "update_state_enabled",
                    )
                    if chap_info is not None
                    else False
                )

                if not update_state_on:
                    try:
                        record_plot_thread_progress(connection, int(run["chapter_id"]))
                    except (ValueError, LookupError):
                        pass

                    try:
                        record_foreshadow_touches(connection, int(run["chapter_id"]))
                    except (ValueError, LookupError):
                        pass

                    connection.execute(
                        "UPDATE chapter SET ledger_undone_pending = 0 WHERE id = ?",
                        (int(run["chapter_id"]),),
                    )
                    connection.commit()

                try:
                    if chap_info is not None:
                        auto_drop_stale_debts(
                            connection,
                            int(chap_info["book_id"]),
                            int(chap_info["number"]),
                        )
                except (ValueError, LookupError):
                    pass

                try:
                    plan = get_chapter_plan(connection, int(run["chapter_id"]))
                    outline_obj = plan.get("outline_json") if plan is not None else None
                    proposals = (
                        outline_obj.get("proposals")
                        if isinstance(outline_obj, dict)
                        else None
                    )
                    if isinstance(proposals, dict) and proposals.get("closes_act") is True:
                        act_id = get_chapter_plot_unit_id(
                            connection, int(run["chapter_id"])
                        )
                        if act_id is not None:
                            act_row = connection.execute(
                                "SELECT status FROM plot_unit WHERE id = ?",
                                (int(act_id),),
                            ).fetchone()
                            if act_row is not None and str(act_row["status"]) != "closed":
                                old_status = str(act_row["status"])
                                close_plot_unit(connection, act_id)
                                chap_cv_row = connection.execute(
                                    "SELECT COALESCE(summarized_chapter_version_id, current_chapter_version_id) "
                                    "FROM chapter WHERE id = ?",
                                    (int(run["chapter_id"]),),
                                ).fetchone()
                                cv_id = (
                                    int(chap_cv_row[0])
                                    if chap_cv_row is not None and chap_cv_row[0] is not None
                                    else run.get("draft_chapter_version_id")
                                )
                                _insert_ledger_change_in_tx(
                                    connection,
                                    int(cv_id) if cv_id is not None else None,
                                    "plot_unit",
                                    int(act_id),
                                    "update",
                                    {"status": old_status},
                                    {"status": "closed"},
                                    origin="act_close",
                                )
                                connection.commit()
                except (ValueError, LookupError):
                    pass

            if step_status == "drafting":
                current_outline = None
            if next_status not in _RUNNING_STEP_STATUSES:
                break
    finally:
        _clear_step_started(writing_run_id)
        _clear_stop_event(writing_run_id, stop_event)


def get_writing_run(
    connection: sqlite3.Connection,
    writing_run_id: int,
    *,
    include_call_counts: bool = False,
) -> dict[str, Any] | None:
    """Đọc một lượt viết theo id (trả về None nếu không tìm thấy)."""
    row = connection.execute(
        "SELECT wr.id, wr.chapter_id, wr.direction, "
        "wr.status, wr.failed_status, wr.error, wr.draft_chapter_version_id, wr.created_at, "
        "c.book_id AS book_id, c.number AS chapter_number, c.title AS chapter_title "
        "FROM writing_run wr "
        "JOIN chapter c ON wr.chapter_id = c.id "
        "WHERE wr.id = ?",
        (writing_run_id,),
    ).fetchone()
    if row is None:
        return None
    result = _row_to_run_dict(row)
    result["fallback_model"] = _resolve_run_fallback_model(connection, result)
    _enrich_run_error_fields(connection, result)
    _attach_interrupted_flag(connection, result)
    _attach_last_activity_at(connection, [result])
    if include_call_counts:
        count_rows = connection.execute(
            "SELECT role, COUNT(*) AS cnt FROM writing_step "
            "WHERE writing_run_id = ? GROUP BY role",
            (writing_run_id,),
        ).fetchall()
        result["role_call_counts"] = {
            str(r["role"]): int(r["cnt"]) for r in count_rows
        }
    return result


def list_writing_runs(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi lượt viết của một chương, id giảm dần."""
    if get_chapter(connection, chapter_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    rows = connection.execute(
        "SELECT wr.id, wr.chapter_id, wr.direction, "
        "wr.status, wr.failed_status, wr.error, wr.draft_chapter_version_id, wr.created_at, "
        "c.book_id AS book_id, c.number AS chapter_number, c.title AS chapter_title "
        "FROM writing_run wr "
        "JOIN chapter c ON wr.chapter_id = c.id "
        "WHERE wr.chapter_id = ? "
        "ORDER BY wr.id DESC",
        (chapter_id,),
    ).fetchall()
    items = []
    for row in rows:
        item = _row_to_run_dict(row)
        item["fallback_model"] = _resolve_run_fallback_model(connection, item)
        _enrich_run_error_fields(connection, item)
        _attach_interrupted_flag(connection, item)
        items.append(item)
    _attach_last_activity_at(connection, items)
    return items


def list_unfinished_writing_runs(
    connection: sqlite3.Connection,
) -> list[dict[str, Any]]:
    """Lấy lượt mới nhất của mỗi chương có trạng thái khác done và chương/sách chưa xóa."""
    rows = connection.execute(
        "SELECT wr.id, wr.chapter_id, wr.direction, "
        "wr.status, wr.failed_status, wr.error, wr.draft_chapter_version_id, wr.created_at, "
        "c.book_id AS book_id, c.number AS chapter_number, c.title AS chapter_title "
        "FROM writing_run wr "
        "JOIN chapter c ON wr.chapter_id = c.id "
        "JOIN book b ON c.book_id = b.id "
        "WHERE wr.id IN (SELECT MAX(id) FROM writing_run GROUP BY chapter_id) "
        "AND wr.status != 'done' "
        "AND c.deleted = 0 "
        "AND b.deleted = 0 "
        "ORDER BY wr.id DESC"
    ).fetchall()
    items = []
    for row in rows:
        item = _row_to_run_dict(row)
        item["fallback_model"] = _resolve_run_fallback_model(connection, item)
        _enrich_run_error_fields(connection, item)
        _attach_interrupted_flag(connection, item)
        items.append(item)
    _attach_last_activity_at(connection, items)
    return items


def create_writing_run(
    connection: sqlite3.Connection,
    chapter_id: int,
    direction: str,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    *,
    ignore_previous_resave: bool = False,
) -> dict[str, Any]:
    """Tạo lượt viết mới ở trạng thái outlining rồi chạy bước outlining."""
    chapter = _validate_chapter_not_trashed(connection, chapter_id)
    _validate_book_ready(connection, chapter["book_id"])
    normalized_direction = _validate_direction(direction)
    _ensure_no_other_in_progress_run(connection, chapter_id)
    if is_middle_chapter(connection, chapter_id):
        raise _tag_error(WritingRunStateError(_MIDDLE_CHAPTER_LOCKED_MESSAGE), "run_middle_locked")

    if not ignore_previous_resave:
        prev_resave = find_previous_written_chapter_needing_resave(
            connection, chapter_id
        )
        if prev_resave is not None:
            cur_ch = get_chapter(connection, chapter_id)
            assert cur_ch is not None
            raise PreviousChapterNeedsResaveError(
                int(prev_resave["id"]),
                int(prev_resave["number"]),
                int(cur_ch["number"]),
            )

    reset_chapter_ledger(connection, chapter_id)

    cur = connection.execute(
        "INSERT INTO writing_run ("
        "chapter_id, direction, status, failed_status, error, "
        "draft_chapter_version_id, created_at"
        ") VALUES (?, ?, 'outlining', NULL, '', NULL, ?)",
        (chapter_id, normalized_direction, _now_iso()),
    )
    writing_run_id = int(cur.lastrowid)
    connection.commit()

    _execute_steps(connection, writing_run_id, None, config, transport)
    created = get_writing_run(connection, writing_run_id)
    assert created is not None
    return created


def _normalize_nfc_value(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, list):
        return [_normalize_nfc_value(item) for item in value]
    if isinstance(value, dict):
        return {
            (unicodedata.normalize("NFC", k) if isinstance(k, str) else k): _normalize_nfc_value(v)
            for k, v in value.items()
        }
    return value


def _dedupe_str_list(items: list[Any]) -> list[Any]:
    seen: set[str] = set()
    result: list[Any] = []
    for item in items:
        if isinstance(item, str):
            if item in seen:
                continue
            seen.add(item)
        result.append(item)
    return result


def _rewrite_outline_character_refs(
    outline_copy: dict[str, Any],
    name_to_char_id: dict[str, str],
) -> None:
    if not name_to_char_id:
        return

    def _map_ref(ref: str) -> str:
        norm_ref = unicodedata.normalize("NFC", ref).strip()
        return name_to_char_id.get(norm_ref, ref)

    for scene in outline_copy.get("scenes", []):
        scene["pov"] = _map_ref(scene["pov"])
        scene["present"] = _dedupe_str_list(
            [_map_ref(item) for item in scene["present"]]
        )
        for beat in scene.get("beats", []):
            beat["actors"] = _dedupe_str_list(
                [_map_ref(item) for item in beat["actors"]]
            )
            for rev in beat.get("reveals", []):
                to_list = rev.get("to")
                if isinstance(to_list, list):
                    rev["to"] = _dedupe_str_list(
                        [
                            (_map_ref(item) if isinstance(item, str) else item)
                            for item in to_list
                        ]
                    )
            for rel in beat.get("relies_on", []):
                char_ref = rel.get("character")
                if isinstance(char_ref, str):
                    rel["character"] = _map_ref(char_ref)


def _parse_accepted_proposal_names(
    raw_accepted: Any,
    proposed_keys: dict[str, Any],
) -> list[str]:
    if raw_accepted is None:
        raw_list: list[str] = []
    elif isinstance(raw_accepted, list) and all(
        isinstance(item, str) for item in raw_accepted
    ):
        raw_list = raw_accepted
    else:
        raise ValueError("Danh sách đề xuất được nhận phải là danh sách chuỗi.")

    accepted_unique: list[str] = []
    seen: set[str] = set()
    for raw_item in raw_list:
        norm_item = unicodedata.normalize("NFC", raw_item).strip()
        if norm_item not in proposed_keys:
            raise _tag_error(ValueError(f"Đề xuất không có trong dàn ý: '{norm_item}'."), "er_stale_page")
        if norm_item not in seen:
            seen.add(norm_item)
            accepted_unique.append(norm_item)
    return accepted_unique


def _rewrite_outline_fact_refs(
    outline_copy: dict[str, Any],
    accepted_fact_map: dict[str, str],
    rejected_fact_labels: set[str],
) -> None:
    if not accepted_fact_map and not rejected_fact_labels:
        return
    for scene in outline_copy.get("scenes", []):
        for beat in scene.get("beats", []):
            kept_reveals = []
            for rev in beat.get("reveals", []):
                raw_fid = rev.get("fact_id")
                if isinstance(raw_fid, str):
                    norm_fid = unicodedata.normalize("NFC", raw_fid).strip()
                    if norm_fid in accepted_fact_map:
                        rev["fact_id"] = accepted_fact_map[norm_fid]
                    elif norm_fid in rejected_fact_labels:
                        continue
                kept_reveals.append(rev)
            beat["reveals"] = kept_reveals

            kept_relies = []
            for rel in beat.get("relies_on", []):
                raw_fid = rel.get("fact_id")
                if isinstance(raw_fid, str):
                    norm_fid = unicodedata.normalize("NFC", raw_fid).strip()
                    if norm_fid in accepted_fact_map:
                        rel["fact_id"] = accepted_fact_map[norm_fid]
                    elif norm_fid in rejected_fact_labels:
                        continue
                kept_relies.append(rel)
            beat["relies_on"] = kept_relies


def approve_outline(
    connection: sqlite3.Connection,
    writing_run_id: int,
    outline: Any,
    accepted_new_characters: Any = None,
    linked_new_characters: Any = None,
    accepted_new_threads: Any = None,
    accepted_new_debts: Any = None,
    accepted_new_facts: Any = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Duyệt dàn ý cho lượt đang chờ duyệt, lưu chapter_plan và chạy tiếp drafting -> summarizing."""
    run = get_writing_run(connection, writing_run_id)
    if run is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy lượt viết có id={writing_run_id}."),
            "er_not_found",
            {"thing_key": "er_thing_run"},
        )

    _validate_chapter_not_trashed(connection, run["chapter_id"])

    if run["status"] != "awaiting_outline_approval":
        raise _tag_error(WritingRunStateError("Lượt viết không ở bước chờ duyệt dàn ý."), "ol_not_waiting")

    shape_errors = _outline_shape_errors(outline)
    if shape_errors:
        raise ValueError(shape_errors[0]["message"])

    k14_errors = _k14_errors(outline)
    if k14_errors:
        raise _tag_error(ValueError(k14_errors[0]["message"]), "ol_beat_needs_result")

    if accepted_new_characters is None:
        raw_accepted: list[str] = []
    elif isinstance(accepted_new_characters, list) and all(
        isinstance(item, str) for item in accepted_new_characters
    ):
        raw_accepted = accepted_new_characters
    else:
        raise ValueError("Danh sách nhân vật mới được nhận phải là danh sách chuỗi.")

    if linked_new_characters is None:
        raw_linked: dict[str, int] = {}
    elif isinstance(linked_new_characters, dict) and all(
        isinstance(k, str) and not isinstance(v, bool) and isinstance(v, int)
        for k, v in linked_new_characters.items()
    ):
        raw_linked = linked_new_characters
    else:
        raise ValueError(
            "Danh sách người mới là người cũ phải là đối tượng {tên: mã nhân vật}."
        )

    proposed_notes: dict[str, str] = {}
    for nc_item in outline["proposals"]["new_characters"]:
        if isinstance(nc_item, str):
            norm_proposed = unicodedata.normalize("NFC", nc_item).strip()
            proposed_notes[norm_proposed] = ""
        elif isinstance(nc_item, dict):
            norm_proposed = unicodedata.normalize("NFC", nc_item["name"]).strip()
            proposed_notes[norm_proposed] = nc_item.get("note", "")

    accepted_unique: list[str] = []
    seen_accepted: set[str] = set()
    for raw_name in raw_accepted:
        norm_name = unicodedata.normalize("NFC", raw_name).strip()
        if norm_name not in proposed_notes:
            raise _tag_error(
                ValueError(f"Tên nhân vật mới không có trong đề xuất: '{norm_name}'."),
                "er_stale_page",
            )
        if norm_name not in seen_accepted:
            seen_accepted.add(norm_name)
            accepted_unique.append(norm_name)

    book_id = int(run["book_id"])
    linked_map: dict[str, str] = {}
    for raw_name, target_cid in raw_linked.items():
        norm_name = unicodedata.normalize("NFC", raw_name).strip()
        if norm_name not in proposed_notes:
            raise _tag_error(
                ValueError(f"Tên nhân vật mới không có trong đề xuất: '{norm_name}'."),
                "er_stale_page",
            )
        if norm_name in seen_accepted:
            raise ValueError(
                f"Người mới '{norm_name}' không thể vừa tạo mới vừa là người cũ."
            )
        target_row = connection.execute(
            "SELECT id FROM character WHERE id = ? AND book_id = ? AND deleted = 0",
            (target_cid, book_id),
        ).fetchone()
        if target_row is None:
            raise _tag_error(
                ValueError(f"Không tìm thấy nhân vật có id={target_cid} trong sách này."),
                "er_stale_page",
            )
        linked_map[norm_name] = f"C-{target_cid}"

    notes_label, notes_max_len = _FREE_TEXT_FIELD_SPECS["notes"]
    validated_new_chars: list[tuple[str, str, str]] = []
    for acc_name in accepted_unique:
        val_name = _validate_name(acc_name)
        val_note = _validate_free_text(
            proposed_notes[acc_name], notes_label, notes_max_len
        )
        validated_new_chars.append((acc_name, val_name, val_note))

    active_char_ids = {int(c["id"]) for c in list_characters(connection, book_id)}
    proposals = outline["proposals"]
    proposed_threads_by_title: dict[str, dict[str, str]] = {}
    for th in _parse_proposed_threads(proposals.get("new_threads")):
        proposed_threads_by_title.setdefault(th["title"], th)
    proposed_debts_by_label: dict[str, dict[str, Any]] = {}
    for db_item in _parse_proposed_debts(proposals.get("new_debts"), active_char_ids):
        proposed_debts_by_label.setdefault(db_item["label"], db_item)
    proposed_facts_by_label: dict[str, dict[str, str]] = {}
    for sf_item in _parse_proposed_facts(proposals.get("new_facts")):
        proposed_facts_by_label.setdefault(sf_item["label"], sf_item)

    accepted_thread_titles = _parse_accepted_proposal_names(
        accepted_new_threads, proposed_threads_by_title
    )
    accepted_debt_labels = _parse_accepted_proposal_names(
        accepted_new_debts, proposed_debts_by_label
    )
    accepted_fact_labels = _parse_accepted_proposal_names(
        accepted_new_facts, proposed_facts_by_label
    )

    chapter_id_int = int(run["chapter_id"])
    chapter_row = get_chapter(connection, chapter_id_int)
    chapter_number = int(chapter_row["number"]) if chapter_row is not None else None

    approved_outline_copy = copy.deepcopy(outline)
    try:
        name_to_char_id: dict[str, str] = {}
        for orig_name, val_name, val_note in validated_new_chars:
            cur_char = connection.execute(
                "INSERT INTO character (book_id, name, notes, deleted, outline_chapter_id) "
                "VALUES (?, ?, ?, 0, ?)",
                (book_id, val_name, val_note, chapter_id_int),
            )
            name_to_char_id[orig_name] = f"C-{int(cur_char.lastrowid)}"
        name_to_char_id.update(linked_map)

        next_thread_pos = _max_active_position(connection, book_id, None) + 1
        for title_key in accepted_thread_titles:
            th = proposed_threads_by_title[title_key]
            val_title = _validate_thread_title(th["title"])
            val_question = _validate_thread_question(th["question"])
            val_level = _validate_thread_level(th["level"])
            val_stakes = _validate_thread_stakes(th["stakes"])
            connection.execute(
                "INSERT INTO plot_thread ("
                "book_id, parent_id, title, content, status, position, "
                "deleted, deleted_with_parent, question, level, stakes, "
                "opened_chapter_number, source, outline_chapter_id"
                ") VALUES (?, NULL, ?, '', 'active', ?, 0, 0, ?, ?, ?, ?, 'ai', ?)",
                (
                    book_id,
                    val_title,
                    next_thread_pos,
                    val_question,
                    val_level,
                    val_stakes,
                    chapter_number,
                    chapter_id_int,
                ),
            )
            next_thread_pos += 1

        for label_key in accepted_debt_labels:
            db_item = proposed_debts_by_label[label_key]
            val_label = _validate_foreshadow_label(db_item["label"])
            val_content = _validate_foreshadow_content(db_item["content"])
            val_kind = _validate_foreshadow_kind(db_item["kind"])
            val_weight = _validate_foreshadow_weight(db_item["weight"])
            connection.execute(
                "INSERT INTO foreshadow ("
                "book_id, content, status, planted_chapter_number, "
                "kind, label, weight, holder_character_id, "
                "long_running, source, deleted, outline_chapter_id"
                ") VALUES (?, ?, 'open', NULL, ?, ?, ?, ?, ?, 'ai', 0, ?)",
                (
                    book_id,
                    val_content,
                    val_kind,
                    val_label,
                    val_weight,
                    db_item["holder_character_id"],
                    int(bool(db_item["long_running"])),
                    chapter_id_int,
                ),
            )

        accepted_fact_map: dict[str, str] = {}
        for label_key in accepted_fact_labels:
            sf_item = proposed_facts_by_label[label_key]
            val_label = _validate_fact_label(sf_item["label"])
            val_content = _validate_fact_content(sf_item["content"])
            cur_fact = connection.execute(
                "INSERT INTO story_fact (book_id, label, content, deleted, outline_chapter_id) "
                "VALUES (?, ?, ?, 0, ?)",
                (book_id, val_label, val_content, chapter_id_int),
            )
            accepted_fact_map[label_key] = f"F-{int(cur_fact.lastrowid)}"

        rejected_fact_labels = set(proposed_facts_by_label.keys()) - set(
            accepted_fact_map.keys()
        )
        _rewrite_outline_character_refs(approved_outline_copy, name_to_char_id)
        _rewrite_outline_fact_refs(
            approved_outline_copy, accepted_fact_map, rejected_fact_labels
        )
        from app.pipeline.json_normalize import filter_allowed_keys
        from app.pipeline.outline import OUTLINE_JSON_SCHEMA

        normalized_outline = filter_allowed_keys(
            _normalize_nfc_value(approved_outline_copy),
            OUTLINE_JSON_SCHEMA,
        )

        now_iso = _now_iso()
        outline_json_str = json.dumps(normalized_outline, ensure_ascii=False)
        connection.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, brief_text, approved_at, created_at) "
            "VALUES (?, ?, NULL, NULL, ?, ?) "
            "ON CONFLICT(chapter_id) DO UPDATE SET "
            "outline_json = excluded.outline_json, "
            "brief_json = NULL, "
            "brief_text = NULL, "
            "approved_at = excluded.approved_at",
            (int(run["chapter_id"]), outline_json_str, now_iso, now_iso),
        )

        cur = connection.execute(
            "UPDATE writing_run SET status = 'briefing' "
            "WHERE id = ? AND status = 'awaiting_outline_approval'",
            (writing_run_id,),
        )
        if cur.rowcount == 0:
            if connection.in_transaction:
                connection.rollback()
            raise _tag_error(WritingRunStateError("Lượt viết không ở bước chờ duyệt dàn ý."), "ol_not_waiting")
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    _execute_steps(connection, writing_run_id, normalized_outline, config, transport)
    updated = get_writing_run(connection, writing_run_id)
    assert updated is not None
    return updated


def resume_writing_run(
    connection: sqlite3.Connection,
    writing_run_id: int,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    use_fallback_model: bool = False,
) -> dict[str, Any]:
    """Chạy tiếp lượt viết đang ở trạng thái error từ đúng bước đã lỗi/dừng."""
    run = get_writing_run(connection, writing_run_id)
    if run is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy lượt viết có id={writing_run_id}."),
            "er_not_found",
            {"thing_key": "er_thing_run"},
        )
    if run["status"] != "error":
        raise _tag_error(
            WritingRunStateError(
                "Lượt viết không ở trạng thái lỗi nên không chạy tiếp được."
            ),
            "run_resume_not_error",
        )

    _validate_chapter_not_trashed(connection, run["chapter_id"])
    _ensure_no_other_in_progress_run(
        connection, run["chapter_id"], exclude_run_id=writing_run_id
    )
    if is_middle_chapter(connection, int(run["chapter_id"])):
        raise _tag_error(WritingRunStateError(_MIDDLE_CHAPTER_LOCKED_MESSAGE), "run_middle_locked")

    target_status = run["failed_status"]
    if target_status not in _IN_PROGRESS_STATUSES:
        raise _tag_error(
            WritingRunStateError(
                "Lượt viết không ở trạng thái lỗi nên không chạy tiếp được."
            ),
            "run_resume_not_error",
        )

    first_override: tuple[str, str] | None = None
    if use_fallback_model:
        failed_role = _STEP_STATUS_TO_ROLE.get(str(target_status))
        fb_model = _resolve_run_fallback_model(connection, run)
        if not fb_model:
            from app.preset.preset import _ROLE_LABELS

            role_label = (
                _ROLE_LABELS.get(failed_role, failed_role)
                if failed_role
                else str(target_status)
            )
            raise _tag_error(
                ValueError(f"Vai {role_label} chưa cài model dự phòng."),
                "run_no_fallback",
                {"step": role_label},
            )
        first_override = (str(target_status), fb_model)

    cur = connection.execute(
        "UPDATE writing_run "
        "SET status = failed_status, failed_status = NULL, error = '' "
        "WHERE id = ? AND status = 'error'",
        (writing_run_id,),
    )
    if cur.rowcount == 0:
        if connection.in_transaction:
            connection.rollback()
        raise _tag_error(
            WritingRunStateError(
                "Lượt viết không ở trạng thái lỗi nên không chạy tiếp được."
            ),
            "run_resume_not_error",
        )
    connection.commit()
    _clear_run_error_meta(writing_run_id)
    _clear_interrupted_flag(connection, writing_run_id)

    if target_status in _RUNNING_STEP_STATUSES:
        _execute_steps(
            connection,
            writing_run_id,
            None,
            config,
            transport,
            first_step_model_override=first_override,
        )

    updated = get_writing_run(connection, writing_run_id)
    assert updated is not None
    return updated


def stop_writing_run(
    connection: sqlite3.Connection,
    writing_run_id: int,
) -> dict[str, Any]:
    """Dừng một lượt viết đang dở, chuyển về error, nhớ trạng thái cũ và bật tín hiệu dừng."""
    run = get_writing_run(connection, writing_run_id)
    if run is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy lượt viết có id={writing_run_id}."),
            "er_not_found",
            {"thing_key": "er_thing_run"},
        )

    old_status = run["status"]
    if old_status not in _IN_PROGRESS_STATUSES:
        raise _tag_error(
            WritingRunStateError(
                "Lượt viết đã kết thúc, không có gì để dừng."
            ),
            "run_already_ended",
        )

    _signal_stop_event(writing_run_id)

    with _STOP_DB_LOCK:
        cur = connection.execute(
            "UPDATE writing_run "
            "SET failed_status = status, status = 'error', error = 'Đã dừng theo yêu cầu.' "
            "WHERE id = ? AND status IN "
            "('outlining', 'awaiting_outline_approval', 'briefing', 'drafting', 'refining', 'summarizing', 'updating_state')",
            (writing_run_id,),
        )
        if cur.rowcount == 0:
            if connection.in_transaction:
                connection.rollback()
            _unset_stop_event(writing_run_id)
            raise _tag_error(
                WritingRunStateError(
                    "Lượt viết đã kết thúc, không có gì để dừng."
                ),
                "run_already_ended",
            )
        connection.commit()
    _signal_stop_event(writing_run_id)
    _clear_interrupted_flag(connection, writing_run_id)

    updated = get_writing_run(connection, writing_run_id)
    assert updated is not None
    return updated


def recover_writing_runs(connection: sqlite3.Connection) -> int:
    """Chuyển mọi lượt viết đang chạy bước lúc máy chủ tắt về error và nhớ cờ khởi động."""
    recovered_rows = connection.execute(
        "SELECT id FROM writing_run "
        "WHERE status IN ('outlining', 'briefing', 'drafting', 'refining', 'summarizing', 'updating_state')"
    ).fetchall()
    recovered_ids = [int(r[0]) for r in recovered_rows]
    if not recovered_ids:
        return 0
    cur = connection.execute(
        "UPDATE writing_run "
        "SET failed_status = status, "
        "status = 'error', "
        "error = 'Máy chủ đã tắt khi lượt viết đang chạy.' "
        "WHERE status IN ('outlining', 'briefing', 'drafting', 'refining', 'summarizing', 'updating_state')"
    )
    connection.commit()
    db_id = _db_identity(connection)
    with _STARTUP_INTERRUPTED_LOCK:
        for old_key in [k for k in _STARTUP_INTERRUPTED_RUN_KEYS if k[0] == db_id]:
            _STARTUP_INTERRUPTED_RUN_KEYS.discard(old_key)
        for wr_id in recovered_ids:
            _STARTUP_INTERRUPTED_RUN_KEYS.add((db_id, wr_id))
    return cur.rowcount
