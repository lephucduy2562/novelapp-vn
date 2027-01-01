"""Router API quản lý sách (/api/books)."""

from contextlib import nullcontext
import json
import threading
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request, Response

from app import backup
from app import config as app_config
from app import preset as preset_module
from app import storage
from app import world
from app.api import _extract_error_meta, _http_error
from app.pipeline import writing_run as writing_run_module
from app.pipeline import writing_step as writing_step_module
from app.pipeline.book_setup_run import stop_book_setup_run
from app.pipeline.brief import _B5_MIN_OUTPUT_TOKENS
from app.pipeline.draft import _stream_snapshot
from app.pipeline.refine import REFINE_MIN_OUTPUT_TOKENS
from app.preset.preset import _ACTIVE_USAGE_ROLES
from app.style_check.checker import count_words
from app.style_check.text_parts import split_chapter_scenes
from app.world.plot_unit import _format_unit_title

router = APIRouter()


@router.get("/api/books")
def list_books(request: Request, include_deleted: bool = False) -> list[dict[str, Any]]:
    """Liệt kê danh sách sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return storage.list_books(connection, include_deleted=include_deleted)
    finally:
        connection.close()


def _raise_create_book_part_error(
    err: Exception,
    part: str,
    extra_params: dict[str, Any] | None = None,
) -> None:
    """Ném HTTP 400 cho lỗi tạo sách kèm mã gốc và params.part."""
    code, params, error_kind = _extract_error_meta(err)
    merged_params = dict(params) if params else {}
    if extra_params:
        merged_params.update(extra_params)
    merged_params["part"] = part
    raise _http_error(
        400,
        str(err),
        code=code,
        params=merged_params,
        error_kind=error_kind,
    ) from err


@router.post("/api/books", status_code=201)
def create_book(
    request: Request,
    title: str = Body(embed=True),
    description: str = Body("", embed=True),
    request_key: str | None = Body(None, embed=True),
    setting_profile: Any = Body(None, embed=True),
    fixed_facts: Any = Body(None, embed=True),
    config_json: Any = Body(None, embed=True),
) -> dict[str, Any]:
    """Tạo một sách mới trọn vẹn trong một giao dịch (hỗ trợ request_key chống tạo trùng)."""
    normalized_key = request_key.strip() if isinstance(request_key, str) and request_key.strip() else None
    key_lock: threading.Lock | None = None
    keys_map: dict[str, int] | None = getattr(request.app.state, "_book_request_keys", None)
    map_lock: threading.Lock | None = getattr(request.app.state, "_book_request_keys_lock", None)
    key_locks: dict[str, threading.Lock] | None = getattr(request.app.state, "_book_request_key_locks", None)
    if normalized_key and isinstance(keys_map, dict) and map_lock is not None and isinstance(key_locks, dict):
        with map_lock:
            key_lock = key_locks.get(normalized_key)
            if key_lock is None:
                key_lock = threading.Lock()
                key_locks[normalized_key] = key_lock

    with (key_lock if key_lock is not None else nullcontext()):
        connection = storage.open_database(request.app.state.database_path)
        try:
            if normalized_key and isinstance(keys_map, dict) and map_lock is not None:
                with map_lock:
                    existing_id = keys_map.get(normalized_key)
                if existing_id is not None:
                    existing_book = storage.get_book(connection, int(existing_id))
                    if existing_book is not None and int(existing_book.get("deleted") or 0) == 0:
                        return existing_book

            connection.execute("BEGIN IMMEDIATE")
            current_part = "book"
            extra_params: dict[str, Any] | None = None
            try:
                created = storage.create_book(
                    connection,
                    title=title,
                    description=description,
                    _commit=False,
                )
                book_id = int(created["id"])

                if setting_profile is not None:
                    current_part = "setting_profile"
                    if not isinstance(setting_profile, dict):
                        raise ValueError("Hồ sơ bối cảnh không hợp lệ.")
                    world.update_setting_profile(
                        connection,
                        book_id,
                        setting_profile,
                        _action=None,
                        _commit=False,
                    )

                if fixed_facts is not None:
                    current_part = "fixed_facts"
                    if not isinstance(fixed_facts, list):
                        raise ValueError("Danh sách điều luôn đúng không hợp lệ.")
                    for idx, raw_item in enumerate(fixed_facts, start=1):
                        extra_params = {"index": idx}
                        if not isinstance(raw_item, str):
                            raise ValueError("Điều luôn đúng phải là chuỗi chữ.")
                        if not raw_item.strip():
                            continue
                        world.create_fixed_fact(
                            connection,
                            book_id,
                            raw_item,
                            author_only=0,
                            _manual=False,
                            _commit=False,
                        )
                    extra_params = None

                if config_json is not None:
                    current_part = "config_json"
                    if not isinstance(config_json, dict):
                        raise ValueError("Thiết lập sẵn không hợp lệ.")
                    if config_json:
                        try:
                            cfg = app_config.load_config(request.app.state.config_path)
                        except (app_config.ConfigMissingError, app_config.ConfigError):
                            cfg = None
                        preset_module.update_preset(
                            connection,
                            book_id,
                            config_json,
                            config=cfg,
                            _commit=False,
                        )

                connection.commit()
            except ValueError as err:
                if connection.in_transaction:
                    connection.rollback()
                _raise_create_book_part_error(err, current_part, extra_params)
            except Exception:
                if connection.in_transaction:
                    connection.rollback()
                raise

            if normalized_key and isinstance(keys_map, dict) and map_lock is not None:
                with map_lock:
                    keys_map[normalized_key] = int(created["id"])
            return created
        finally:
            connection.close()


@router.get("/api/books/{book_id}")
def get_book(request: Request, book_id: int) -> dict[str, Any]:
    """Lấy thông tin một sách theo id."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        book = storage.get_book(connection, book_id)
        if book is None:
            raise _http_error(
                404,
                "Không tìm thấy sách.",
                code="er_not_found",
                params={"thing_key": "er_thing_book"},
            )
        return book
    finally:
        connection.close()


@router.patch("/api/books/{book_id}")
def update_book(
    request: Request,
    book_id: int,
    title: str | None = Body(None, embed=True),
    description: str | None = Body(None, embed=True),
) -> dict[str, Any]:
    """Cập nhật tiêu đề và/hoặc mô tả sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return storage.update_book(
            connection,
            book_id=book_id,
            title=title,
            description=description,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.delete("/api/books/{book_id}", status_code=204)
def delete_book(request: Request, book_id: int) -> Response:
    """Đưa sách vào thùng rác (xóa mềm)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        storage.delete_book(connection, book_id)
        stop_book_setup_run(connection, book_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/books/{book_id}/undelete")
def undelete_book(request: Request, book_id: int) -> dict[str, Any]:
    """Lấy lại sách từ thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return storage.undelete_book(connection, book_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/purge", status_code=204)
def purge_book(request: Request, book_id: int) -> Response:
    """Xóa hẳn sách đang ở thùng rác cùng mọi chương và phiên bản."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        storage.purge_book(connection, book_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/books/{book_id}/export")
def export_book(
    request: Request,
    book_id: int,
    export_format: str = "txt",
) -> Response:
    """Xuất toàn bộ sách ra file TXT hoặc MD."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        filename, content = backup.export_book(
            connection,
            book_id=book_id,
            export_format=export_format,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()

    media_type = (
        "text/markdown; charset=utf-8"
        if export_format == "md"
        else "text/plain; charset=utf-8"
    )
    return Response(
        content=content.encode("utf-8"),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/books/{book_id}/style_avoid_pairs")
def list_style_avoid_pairs(request: Request, book_id: int) -> list[dict[str, Any]]:
    """Liệt kê các cặp tránh / dùng thay của một sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return storage.list_style_avoid_pairs(connection, book_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/style_avoid_pairs", status_code=201)
def create_style_avoid_pair(
    request: Request,
    book_id: int,
    payload: Any = Body(None),
) -> dict[str, Any]:
    """Thêm một cặp tránh / dùng thay cho sách (trùng avoid_text sau NFC thì gộp)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return storage.create_style_avoid_pair(connection, book_id, payload)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        status_code = 409 if getattr(err, "_error_code", None) == "av_full" else 400
        raise HTTPException(status_code=status_code, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/style_avoid_pairs/{style_avoid_pair_id}")
def update_style_avoid_pair(
    request: Request,
    style_avoid_pair_id: int,
    payload: Any = Body(None),
) -> dict[str, Any]:
    """Cập nhật một cặp tránh / dùng thay."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return storage.update_style_avoid_pair(connection, style_avoid_pair_id, payload)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.delete("/api/style_avoid_pairs/{style_avoid_pair_id}", status_code=204)
def delete_style_avoid_pair(
    request: Request,
    style_avoid_pair_id: int,
) -> Response:
    """Xóa hẳn một cặp tránh / dùng thay."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        storage.delete_style_avoid_pair(connection, style_avoid_pair_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


_WRITING_RUN_STEP_ORDER: tuple[str, ...] = (
    "outlining",
    "awaiting_outline_approval",
    "briefing",
    "drafting",
    "refining",
    "summarizing",
    "updating_state",
)
_SEVERITY_RANK: dict[str, int] = {"block": 0, "observe": 1, "suggest": 2}


def _parse_json_object_safe(raw_value: Any) -> dict[str, Any] | None:
    if isinstance(raw_value, dict):
        return raw_value
    if not isinstance(raw_value, str) or not raw_value.strip():
        return None
    try:
        parsed = json.loads(raw_value)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _compute_step_states_for_run(
    run: dict[str, Any],
    done_by_role: dict[str, str],
    approved_at: str | None,
) -> tuple[list[dict[str, Any]], str | None]:
    status = str(run.get("status") or "")
    failed_status = str(run.get("failed_status") or "")
    step_states: list[dict[str, Any]] = []

    active_idx: int | None = None
    error_idx: int | None = None
    if status == "done":
        active_idx = len(_WRITING_RUN_STEP_ORDER)
    elif status in _WRITING_RUN_STEP_ORDER:
        active_idx = _WRITING_RUN_STEP_ORDER.index(status)
    elif status == "error":
        error_idx = (
            _WRITING_RUN_STEP_ORDER.index(failed_status)
            if failed_status in _WRITING_RUN_STEP_ORDER
            else 0
        )

    for idx, step_status in enumerate(_WRITING_RUN_STEP_ORDER):
        if status == "done":
            step_state = "done"
        elif status == "error":
            assert error_idx is not None
            if idx < error_idx:
                step_state = "done"
            elif idx == error_idx:
                step_state = "err"
            else:
                step_state = "todo"
        elif active_idx is not None:
            if idx < active_idx:
                step_state = "done"
            elif idx == active_idx:
                step_state = "wait" if step_status == "awaiting_outline_approval" else "now"
            else:
                step_state = "todo"
        else:
            step_state = "todo"

        done_at: str | None = None
        if step_state == "done":
            if step_status == "awaiting_outline_approval":
                done_at = approved_at or None
            else:
                role = writing_run_module._STEP_STATUS_TO_ROLE.get(step_status)
                if role:
                    done_at = done_by_role.get(role) or None

        step_states.append(
            {
                "status": step_status,
                "state": step_state,
                "done_at": done_at,
            }
        )

    step_start_at: str | None = None
    if status in writing_run_module._RUNNING_STEP_STATUSES:
        step_start_at = writing_run_module._get_step_started_at(
            int(run["id"]), status
        )
        if not step_start_at and active_idx is not None:
            for prev_idx in range(active_idx - 1, -1, -1):
                candidate = step_states[prev_idx].get("done_at")
                if candidate:
                    step_start_at = str(candidate)
                    break
            if not step_start_at and active_idx == 0:
                step_start_at = str(run.get("created_at") or "") or None

    return step_states, step_start_at


def _attach_run_steps(connection: Any, runs: list[dict[str, Any]]) -> None:
    """Dùng cùng giờ bước và số cảnh cho Tổng quan và ô lượt viết."""
    if not runs:
        return
    chapter_ids = [int(run["chapter_id"]) for run in runs]
    plan_by_chap: dict[int, dict[str, Any]] = {}
    done_by_run: dict[int, dict[str, str]] = {}
    ch_ph = ", ".join("?" for _ in chapter_ids)
    cp_cur = connection.execute(
        f"SELECT chapter_id, outline_json, approved_at "
        f"FROM chapter_plan WHERE chapter_id IN ({ch_ph})",
        tuple(chapter_ids),
    )
    for row in cp_cur.fetchall():
        outline_obj = _parse_json_object_safe(row["outline_json"])
        scenes = outline_obj.get("scenes") if outline_obj else None
        plan_by_chap[int(row["chapter_id"])] = {
            "approved_at": str(row["approved_at"] or "") or None,
            "scene_count": len(scenes) if isinstance(scenes, list) else 0,
        }

    latest_run_ids = [int(run["id"]) for run in runs]
    run_ph = ", ".join("?" for _ in latest_run_ids)
    ws_rows = connection.execute(
        "SELECT writing_run_id, role, created_at FROM writing_step "
        f"WHERE writing_run_id IN ({run_ph}) AND error = '' ORDER BY id ASC",
        tuple(latest_run_ids),
    )
    for row in ws_rows:
        # Lấy lần thành công cuối của từng vai nếu một bước chạy nhiều lần.
        done_by_run.setdefault(int(row["writing_run_id"]), {})[row["role"]] = row["created_at"]

    for run_dict in runs:
        cid = int(run_dict["chapter_id"])
        rid = int(run_dict["id"])
        done_by_role = done_by_run.get(rid, {})
        plan_info = plan_by_chap.get(cid)
        approved_at = plan_info.get("approved_at") if plan_info else None
        step_states, step_start_at = _compute_step_states_for_run(
            run_dict, done_by_role, approved_at
        )
        run_dict["step_states"] = step_states
        run_dict["step_start_at"] = step_start_at

        scene_index: int | None = None
        scene_count: int | None = None
        if run_dict["status"] == "drafting" and plan_info:
            planned_scenes = int(plan_info.get("scene_count") or 0)
            if planned_scenes >= 2:
                snap = _stream_snapshot(rid)
                if snap is not None and snap[0].strip():
                    received_count = len(split_chapter_scenes(snap[0]))
                    if 1 <= received_count <= planned_scenes:
                        scene_index = received_count
                        scene_count = planned_scenes
        run_dict["scene_index"] = scene_index
        run_dict["scene_count"] = scene_count
    writing_run_module._attach_last_activity_at(connection, runs)


def _build_book_overview(connection: Any, book_id: int) -> dict[str, Any]:
    """Gom dữ liệu chỉ đọc cho màn Tổng quan sách và số đếm thanh bên."""
    book = storage.get_book(connection, book_id)
    if book is None:
        raise _http_error(
            404,
            "Không tìm thấy sách.",
            code="er_not_found",
            params={"thing_key": "er_thing_book"},
        )

    raw_chapters = storage.list_chapters(connection, book_id, include_deleted=False)
    chapter_ids = [int(ch["id"]) for ch in raw_chapters]

    plot_unit_by_chap: dict[int, int | None] = {}
    if chapter_ids:
        pu_rows = connection.execute(
            "SELECT id, plot_unit_id FROM chapter WHERE book_id = ? AND deleted = 0",
            (book_id,),
        ).fetchall()
        for pu_row in pu_rows:
            raw_pu_id = pu_row["plot_unit_id"]
            plot_unit_by_chap[int(pu_row["id"])] = (
                int(raw_pu_id) if raw_pu_id is not None else None
            )

    version_map: dict[int, dict[str, Any]] = {}
    cur_ver_ids = [
        int(ch["current_chapter_version_id"])
        for ch in raw_chapters
        if ch.get("current_chapter_version_id") is not None
    ]
    if cur_ver_ids:
        placeholders = ", ".join("?" for _ in cur_ver_ids)
        ver_cur = connection.execute(
            f"SELECT id, chapter_id, content, source, created_at "
            f"FROM chapter_version WHERE id IN ({placeholders})",
            tuple(cur_ver_ids),
        )
        for row in ver_cur.fetchall():
            version_map[int(row["id"])] = dict(row)

    # Thống kê biên niên của từng chương (chỉ đọc)
    scene_count_by_chap_ver: dict[tuple[int, int], int] = {}
    scene_time_by_chap_ver: dict[tuple[int, int], str] = {}
    event_count_by_chap_ver: dict[tuple[int, int], int] = {}
    summarize_time_by_ver: dict[int, str] = {}

    sum_ver_pairs = [
        (int(ch["id"]), int(ch["summarized_chapter_version_id"]))
        for ch in raw_chapters
        if ch.get("summarized_chapter_version_id") is not None
    ]
    if sum_ver_pairs:
        sum_ver_ids = sorted({ver_id for _cid, ver_id in sum_ver_pairs})
        sum_ph = ", ".join("?" for _ in sum_ver_ids)
        sc_rows = connection.execute(
            f"SELECT chapter_id, chapter_version_id, COUNT(*) AS cnt, MAX(created_at) AS max_ts "
            f"FROM scene WHERE chapter_version_id IN ({sum_ph}) "
            f"GROUP BY chapter_id, chapter_version_id",
            tuple(sum_ver_ids),
        ).fetchall()
        for row in sc_rows:
            key = (int(row["chapter_id"]), int(row["chapter_version_id"]))
            scene_count_by_chap_ver[key] = int(row["cnt"])
            if row["max_ts"]:
                scene_time_by_chap_ver[key] = str(row["max_ts"])

        ev_rows = connection.execute(
            f"SELECT chapter_id, chapter_version_id, COUNT(*) AS cnt "
            f"FROM story_event WHERE chapter_version_id IN ({sum_ph}) AND deleted = 0 "
            f"GROUP BY chapter_id, chapter_version_id",
            tuple(sum_ver_ids),
        ).fetchall()
        for row in ev_rows:
            key = (int(row["chapter_id"]), int(row["chapter_version_id"]))
            event_count_by_chap_ver[key] = int(row["cnt"])

        cp_rows = connection.execute(
            f"SELECT chapter_version_id, COALESCE(applied_at, created_at) AS ts "
            f"FROM save_checkpoint WHERE chapter_version_id IN ({sum_ph}) AND step = 'summarize'",
            tuple(sum_ver_ids),
        ).fetchall()
        for row in cp_rows:
            if row["ts"]:
                summarize_time_by_ver[int(row["chapter_version_id"])] = str(row["ts"])

    # Phát hiện đang mở theo phiên bản hiện hành của từng chương (loại ghi chú đã sửa của bước Sửa văn)
    finding_counts_by_ver: dict[int, int] = {}
    max_sev_by_ver: dict[int, str] = {}
    open_refine_unresolved_vers: set[int] = set()
    if cur_ver_ids:
        ver_ph = ", ".join("?" for _ in cur_ver_ids)
        f_rows = connection.execute(
            f"SELECT chapter_version_id, severity, COUNT(*) AS cnt "
            f"FROM finding WHERE chapter_version_id IN ({ver_ph}) AND status = 'open' "
            f"AND COALESCE(rule_id, '') NOT IN ('REFINE_NOTE_MINOR', 'REFINE_NOTE_MAJOR') "
            f"GROUP BY chapter_version_id, severity",
            tuple(cur_ver_ids),
        ).fetchall()
        for row in f_rows:
            vid = int(row["chapter_version_id"])
            sev = str(row["severity"])
            cnt = int(row["cnt"])
            finding_counts_by_ver[vid] = finding_counts_by_ver.get(vid, 0) + cnt
            cur_sev = max_sev_by_ver.get(vid)
            if cur_sev is None or _SEVERITY_RANK.get(sev, 9) < _SEVERITY_RANK.get(cur_sev, 9):
                max_sev_by_ver[vid] = sev

        unres_rows = connection.execute(
            f"SELECT DISTINCT chapter_version_id FROM finding "
            f"WHERE chapter_version_id IN ({ver_ph}) AND status = 'open' "
            f"AND source = 'refine' AND rule_id = 'REFINE_UNRESOLVED'",
            tuple(cur_ver_ids),
        ).fetchall()
        open_refine_unresolved_vers = {int(r["chapter_version_id"]) for r in unres_rows}

    # Đề xuất đang chờ duyệt (chỉ đọc, lọc bỏ bản superseded như trang Kiểm tra)
    pending_proposals = world.list_book_proposals(
        connection,
        book_id,
        pending_only=True,
        include_superseded=False,
    )
    prop_count_by_chap: dict[int, int] = {}
    non_char_prop_by_chap: dict[int, dict[str, Any]] = {}
    char_prop_groups: dict[int, dict[str, Any]] = {}
    character_proposal_count = 0

    for prop in pending_proposals:
        cid = int(prop["chapter_id"])
        cnum = int(prop["chapter_number"])
        prop_count_by_chap[cid] = prop_count_by_chap.get(cid, 0) + 1
        char_id = prop.get("character_id")
        if char_id is not None:
            character_proposal_count += 1
            char_id_int = int(char_id)
            grp = char_prop_groups.get(char_id_int)
            if grp is None:
                char_prop_groups[char_id_int] = {
                    "character_id": char_id_int,
                    "character_name": prop.get("character_name") or "",
                    "proposal_count": 1,
                    "chapter_id": cid,
                    "chapter_number": cnum,
                }
            else:
                grp["proposal_count"] += 1
                if cnum >= grp["chapter_number"]:
                    grp["chapter_id"] = cid
                    grp["chapter_number"] = cnum
        else:
            entry = non_char_prop_by_chap.setdefault(
                cid,
                {"chapter_id": cid, "chapter_number": cnum, "count": 0, "has_bundle": False},
            )
            entry["count"] += 1
            if prop.get("kind") == "update_state_bundle":
                entry["has_bundle"] = True

    # Kế hoạch chương & lượt viết mới nhất của từng chương
    latest_run_by_chap: dict[int, dict[str, Any]] = {}
    all_runs_desc: list[dict[str, Any]] = []

    if chapter_ids:
        run_rows = connection.execute(
            "SELECT wr.id, wr.chapter_id, wr.direction, wr.status, wr.failed_status, "
            "wr.error, wr.draft_chapter_version_id, wr.created_at, "
            "c.book_id AS book_id, c.number AS chapter_number, c.title AS chapter_title "
            "FROM writing_run wr "
            "JOIN chapter c ON wr.chapter_id = c.id "
            "WHERE c.book_id = ? AND c.deleted = 0 "
            "ORDER BY wr.id DESC",
            (book_id,),
        ).fetchall()

        for raw_row in run_rows:
            run_dict = writing_run_module._row_to_run_dict(raw_row)
            all_runs_desc.append(run_dict)
            cid = int(run_dict["chapter_id"])
            if cid not in latest_run_by_chap:
                latest_run_by_chap[cid] = run_dict

        _attach_run_steps(connection, list(latest_run_by_chap.values()))
        for run_dict in latest_run_by_chap.values():
            run_dict["fallback_model"] = writing_run_module._resolve_run_fallback_model(
                connection, run_dict
            )
            writing_run_module._enrich_run_error_fields(connection, run_dict)
            writing_run_module._attach_interrupted_flag(connection, run_dict)

            done_at: str | None = None
            if run_dict["status"] == "done":
                for step in reversed(run_dict["step_states"]):
                    if step["done_at"]:
                        done_at = step["done_at"]
                        break
                if not done_at:
                    done_at = str(run_dict.get("created_at") or "") or None
            run_dict["done_at"] = done_at

    # Tổng hợp thông tin từng chương thật và gán 1 trong 7 nhãn trạng thái
    enriched_chapters: list[dict[str, Any]] = []
    total_word_count = 0
    total_open_findings = 0
    written_chapter_count = 0

    for raw_ch in raw_chapters:
        cid = int(raw_ch["id"])
        ver_id = (
            int(raw_ch["current_chapter_version_id"])
            if raw_ch.get("current_chapter_version_id") is not None
            else None
        )
        ver = version_map.get(ver_id) if ver_id is not None else None
        content = str(ver.get("content") or "") if ver else ""
        ver_source = str(ver.get("source") or "") if ver else None
        word_count = count_words(content) if content else 0
        has_text = bool(ver_id is not None and content.strip() != "")
        if has_text:
            written_chapter_count += 1
        total_word_count += word_count

        open_findings = finding_counts_by_ver.get(ver_id, 0) if ver_id is not None else 0
        total_open_findings += open_findings
        pending_props = prop_count_by_chap.get(cid, 0)
        work_count = open_findings + pending_props

        latest_run = latest_run_by_chap.get(cid)
        run_status = str(latest_run["status"]) if latest_run else ""
        has_active_run = (
            latest_run is not None
            and run_status in writing_run_module._IN_PROGRESS_STATUSES
        )
        middle_locked = bool(raw_ch.get("middle_locked"))

        delete_allowed = (not middle_locked) and (not has_active_run)
        if middle_locked:
            delete_lock_code = "ch_delete_locked"
        elif has_active_run:
            delete_lock_code = "ch_delete_run_active"
        else:
            delete_lock_code = None

        rewrite_allowed = has_text and (not middle_locked) and (not has_active_run)
        if middle_locked:
            rewrite_lock_code = "run_middle_locked"
        elif has_active_run:
            rewrite_lock_code = "run_already"
        else:
            rewrite_lock_code = None

        # 7 nhãn theo đúng thứ tự ưu tiên ở 5.3.2
        if run_status in writing_run_module._RUNNING_STEP_STATUSES:
            status_label = "run"
        elif run_status == "awaiting_outline_approval":
            status_label = "wait"
        elif run_status == "error" and not middle_locked:
            status_label = "err"
        elif work_count > 0:
            status_label = "issue"
        elif has_text and ver_source == "manual":
            status_label = "hand"
        elif has_text:
            status_label = "done"
        else:
            status_label = "todo"

        sum_ver_id = (
            int(raw_ch["summarized_chapter_version_id"])
            if raw_ch.get("summarized_chapter_version_id") is not None
            else None
        )
        sum_key = (cid, sum_ver_id) if sum_ver_id is not None else None
        sum_scenes = scene_count_by_chap_ver.get(sum_key, 0) if sum_key else 0
        sum_events = event_count_by_chap_ver.get(sum_key, 0) if sum_key else 0
        sum_at = (
            summarize_time_by_ver.get(sum_ver_id)
            or (scene_time_by_chap_ver.get(sum_key) if sum_key else None)
            if sum_ver_id is not None
            else None
        )

        enriched_chapters.append(
            {
                "id": cid,
                "book_id": int(raw_ch["book_id"]),
                "number": int(raw_ch["number"]),
                "title": str(raw_ch["title"]),
                "plot_unit_id": plot_unit_by_chap.get(cid),
                "current_chapter_version_id": ver_id,
                "current_chapter_version_source": ver_source,
                "summarized_chapter_version_id": sum_ver_id,
                "word_count": word_count,
                "has_text": has_text,
                "needs_resave": bool(raw_ch.get("needs_resave")),
                "ledger_undone_pending": bool(raw_ch.get("ledger_undone_pending")),
                "middle_locked": middle_locked,
                "open_finding_count": open_findings,
                "open_refine_unresolved": bool(
                    ver_id is not None and ver_id in open_refine_unresolved_vers
                ),
                "max_finding_severity": (
                    max_sev_by_ver.get(ver_id) if ver_id is not None else None
                ),
                "pending_proposal_count": pending_props,
                "has_pending_bundle": bool(
                    non_char_prop_by_chap.get(cid, {}).get("has_bundle")
                ),
                "work_count": work_count,
                "status_label": status_label,
                "delete_allowed": delete_allowed,
                "delete_lock_code": delete_lock_code,
                "rewrite_allowed": rewrite_allowed,
                "rewrite_lock_code": rewrite_lock_code,
                "summarized_scene_count": sum_scenes,
                "summarized_event_count": sum_events,
                "summarized_at": sum_at,
                "writing_run": latest_run,
            }
        )

    # Nhóm mục lục theo hồi (chỉ khi sách có plot_unit level='act')
    all_units = world.list_plot_units(connection, book_id)
    act_units = [u for u in all_units if u.get("level") == "act"]
    has_acts = len(act_units) > 0

    chapters_by_act: dict[int, list[dict[str, Any]]] = {}
    unassigned_chapters: list[dict[str, Any]] = []
    act_ids_set = {int(u["id"]) for u in act_units}
    for ch in enriched_chapters:
        pu_id = ch.get("plot_unit_id")
        if pu_id is not None and pu_id in act_ids_set:
            chapters_by_act.setdefault(pu_id, []).append(ch)
        else:
            unassigned_chapters.append(ch)

    plot_unit_views: list[dict[str, Any]] = []
    running_max_num = max((c["number"] for c in enriched_chapters), default=0)
    planned_total_chapters = 0
    act_view_by_id: dict[int, dict[str, Any]] = {}

    if has_acts:
        from app.world.plan_review import _compute_act_planned_chapter_numbers

        planned_map = _compute_act_planned_chapter_numbers(
            act_units, chapters_by_act, running_max_num
        )
        for act_idx, act in enumerate(act_units, start=1):
            aid = int(act["id"])
            act_chaps = chapters_by_act.get(aid, [])
            raw_title = str(act.get("title") or "").strip()
            display_title = _format_unit_title("act", act_idx, raw_title)

            planned_cap = act.get("planned_chapters")
            planned_ch_numbers = planned_map.get(aid, [])

            total_in_act = len(act_chaps) + len(planned_ch_numbers)
            planned_total_chapters += total_in_act

            all_nums_in_act = [c["number"] for c in act_chaps] + planned_ch_numbers
            if not all_nums_in_act:
                span_label = (
                    f"dự kiến {planned_cap} chương"
                    if planned_cap is not None
                    else "0 chương"
                )
            else:
                lo_num = min(all_nums_in_act)
                hi_num = max(all_nums_in_act)
                range_part = (
                    f"Chương {lo_num}" if lo_num == hi_num else f"Chương {lo_num}–{hi_num}"
                )
                if len(act_chaps) == 0 and planned_ch_numbers:
                    span_label = f"{range_part} · dự kiến {len(planned_ch_numbers)} chương"
                elif planned_ch_numbers:
                    span_label = f"{range_part} · dự kiến {total_in_act} chương"
                else:
                    span_label = f"{range_part} · {len(act_chaps)} chương"

            act_view = {
                "id": aid,
                "act_number": act_idx,
                "parent_id": act.get("parent_id"),
                "title": raw_title,
                "display_title": display_title,
                "status": str(act.get("status") or ""),
                "planned_chapters": planned_cap,
                "cast_json": act.get("cast_json") or {"focus": [], "may_appear": [], "absent": []},
                "consolidation_state": act.get("consolidation_state"),
                "chapter_count": len(act_chaps),
                "chapter_span_label": span_label,
                "chapters": act_chaps,
                "planned_chapter_numbers": planned_ch_numbers,
                "act_end_chapter_number": max(all_nums_in_act) if all_nums_in_act else None,
            }
            plot_unit_views.append(act_view)
            act_view_by_id[aid] = act_view
        planned_total_chapters += len(unassigned_chapters)
    else:
        planned_total_chapters = len(enriched_chapters)

    # Chương sắp viết & hồi tương ứng
    written_chapters = [c for c in enriched_chapters if c["has_text"]]
    latest_written = written_chapters[-1] if written_chapters else None
    latest_written_num = latest_written["number"] if latest_written else 0

    next_unwritten = next(
        (
            c
            for c in enriched_chapters
            if not c["has_text"] and c["number"] > latest_written_num
        ),
        None,
    )
    if next_unwritten is not None:
        next_chapter_id: int | None = next_unwritten["id"]
        next_chapter_number = next_unwritten["number"]
        next_act_id = next_unwritten.get("plot_unit_id")
    else:
        next_chapter_id = None
        next_chapter_number = (
            enriched_chapters[-1]["number"] + 1 if enriched_chapters else 1
        )
        active_or_planned = next(
            (
                a
                for a in plot_unit_views
                if a["status"] == "active"
            ),
            None,
        ) or next(
            (
                a
                for a in plot_unit_views
                if a["status"] == "planned"
            ),
            None,
        )
        next_act_id = active_or_planned["id"] if active_or_planned else None

    next_act = act_view_by_id.get(next_act_id) if next_act_id is not None else None
    if next_act is None and plot_unit_views:
        next_act = next(
            (a for a in plot_unit_views if a["status"] == "active"),
            None,
        ) or next(
            (a for a in plot_unit_views if a["status"] == "planned"),
            None,
        )

    next_act_number = next_act["act_number"] if next_act else None
    next_act_title = next_act["display_title"] if next_act else None
    next_act_missing_focus = bool(
        next_act is not None
        and len((next_act.get("cast_json") or {}).get("focus") or []) == 0
    )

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

    # Thẻ giai đoạn cho đầu màn và thanh bên
    current_act_view = next_act or (plot_unit_views[-1] if plot_unit_views else None)
    current_act_number = current_act_view["act_number"] if current_act_view else None
    projected_act_end_chapter = (
        current_act_view.get("act_end_chapter_number")
        if current_act_view and current_act_view.get("planned_chapters") is not None
        else None
    )

    if len(enriched_chapters) == 0 and written_chapter_count == 0:
        stage_label = "Sách mới"
    elif has_acts and current_act_number is not None:
        stage_label = (
            f"Hồi {current_act_number} · chương {written_chapter_count} trong {planned_total_chapters}"
        )
    else:
        stage_label = f"Chương {written_chapter_count} trong {len(enriched_chapters)}"

    # Danh sách "Việc chờ bạn" theo ba mức
    waiting_items: list[dict[str, Any]] = []
    for ch in enriched_chapters:
        run = ch.get("writing_run")
        if run and run.get("status") == "awaiting_outline_approval":
            waiting_items.append(
                {
                    "kind": "outline_waiting",
                    "level": "block",
                    "chapter_id": ch["id"],
                    "chapter_number": ch["number"],
                    "target_hash": f"#/chapters/{ch['id']}/edit",
                }
            )
        elif run and run.get("status") == "error" and not ch["middle_locked"]:
            waiting_items.append(
                {
                    "kind": "run_error",
                    "level": "block",
                    "chapter_id": ch["id"],
                    "chapter_number": ch["number"],
                    "failed_status": run.get("failed_status"),
                    "target_hash": f"#/chapters/{ch['id']}/edit",
                }
            )

    if previous_resave_chapter is not None:
        waiting_items.append(
            {
                "kind": "chapter_needs_resave",
                "level": "observe",
                "chapter_id": previous_resave_chapter["id"],
                "chapter_number": previous_resave_chapter["number"],
                "target_hash": f"#/chapters/{previous_resave_chapter['id']}/edit",
            }
        )

    for ch in enriched_chapters:
        if ch["open_finding_count"] > 0:
            waiting_items.append(
                {
                    "kind": "chapter_findings",
                    "level": ch["max_finding_severity"] or "observe",
                    "chapter_id": ch["id"],
                    "chapter_number": ch["number"],
                    "count": ch["open_finding_count"],
                    "target_hash": f"#/chapters/{ch['id']}/findings",
                }
            )

    for cid, info in non_char_prop_by_chap.items():
        waiting_items.append(
            {
                "kind": "chapter_proposals",
                "level": "observe" if info["has_bundle"] else "suggest",
                "chapter_id": cid,
                "chapter_number": info["chapter_number"],
                "count": info["count"],
                "target_hash": f"#/chapters/{cid}/findings",
            }
        )

    char_proposals_list = sorted(
        char_prop_groups.values(),
        key=lambda item: (item["chapter_number"], item["character_id"]),
    )
    for cp in char_proposals_list:
        waiting_items.append(
            {
                "kind": "character_proposals",
                "level": "suggest",
                "character_id": cp["character_id"],
                "character_name": cp["character_name"],
                "chapter_id": cp["chapter_id"],
                "chapter_number": cp["chapter_number"],
                "count": cp["proposal_count"],
                "target_hash": f"#/chapters/{cp['chapter_id']}/findings",
            }
        )

    if next_act_missing_focus and next_act is not None:
        waiting_items.append(
            {
                "kind": "act_without_cast",
                "level": "suggest",
                "plot_unit_id": next_act["id"],
                "act_number": next_act["act_number"],
                "target_hash": "#/world/plot_ledger",
            }
        )

    for act in plot_unit_views:
        if (
            act["status"] == "closed"
            and act["chapter_count"] > 0
            and act["consolidation_state"] in ("none", "redo")
        ):
            waiting_items.append(
                {
                    "kind": "act_consolidation_needed",
                    "consolidation_state": act["consolidation_state"],
                    "level": "suggest",
                    "plot_unit_id": act["id"],
                    "act_number": act["act_number"],
                    "target_hash": "#/world/plot_ledger",
                }
            )

    waiting_items.sort(
        key=lambda item: _SEVERITY_RANK.get(str(item.get("level") or "suggest"), 9)
    )

    # Danh sách "Máy đang làm" (chỉ các việc nền có trạng thái thật trong writing_run)
    background_runs: list[dict[str, Any]] = []
    middle_ids = {ch["id"] for ch in enriched_chapters if ch["middle_locked"]}
    for ch_run in latest_run_by_chap.values():
        st = str(ch_run.get("status") or "")
        fst = str(ch_run.get("failed_status") or "")
        cnum = int(ch_run.get("chapter_number") or 0)
        cid = int(ch_run.get("chapter_id") or 0)
        rid = int(ch_run.get("id") or 0)
        if st in ("summarizing", "updating_state"):
            task_label = (
                f"Ghi biên niên chương {cnum}"
                if st == "summarizing"
                else f"Cập nhật sổ truyện chương {cnum}"
            )
            background_runs.append(
                {
                    "writing_run_id": rid,
                    "chapter_id": cid,
                    "chapter_number": cnum,
                    "status": st,
                    "state": "running",
                    "task_label": task_label,
                    "step_start_at": ch_run.get("step_start_at"),
                }
            )
        elif st == "error" and cid not in middle_ids and fst in ("summarizing", "updating_state"):
            task_label = (
                f"Ghi biên niên chương {cnum}"
                if fst == "summarizing"
                else f"Cập nhật sổ truyện chương {cnum}"
            )
            background_runs.append(
                {
                    "writing_run_id": rid,
                    "chapter_id": cid,
                    "chapter_number": cnum,
                    "status": st,
                    "failed_status": fst,
                    "state": "failed",
                    "task_label": task_label,
                    "error": ch_run.get("error") or "",
                    "error_kind": ch_run.get("error_kind"),
                    "error_code": ch_run.get("error_code"),
                    "error_params": ch_run.get("error_params"),
                    "fallback_model": ch_run.get("fallback_model"),
                }
            )

    latest_done_run = next(
        (
            r
            for r in all_runs_desc
            if str(r.get("status") or "") == "done"
        ),
        None,
    )
    if latest_done_run is not None:
        done_rid = int(latest_done_run["id"])
        enriched_done = latest_run_by_chap.get(int(latest_done_run["chapter_id"]))
        done_at = (
            enriched_done.get("done_at")
            if enriched_done and int(enriched_done["id"]) == done_rid
            else None
        )
        if not done_at:
            ws_done = connection.execute(
                "SELECT created_at FROM writing_step "
                "WHERE writing_run_id = ? AND role IN ('summarize', 'update_state') AND error = '' "
                "ORDER BY id DESC LIMIT 1",
                (done_rid,),
            ).fetchone()
            done_at = (
                str(ws_done["created_at"])
                if ws_done and ws_done["created_at"]
                else str(latest_done_run.get("created_at") or "") or None
            )
        background_runs.append(
            {
                "writing_run_id": done_rid,
                "chapter_id": int(latest_done_run["chapter_id"]),
                "chapter_number": int(latest_done_run["chapter_number"]),
                "status": "done",
                "state": "done",
                "task_label": f"Ghi biên niên và cập nhật sổ của chương {latest_done_run['chapter_number']}",
                "done_at": done_at,
            }
        )

    latest_writing_run = None
    if all_runs_desc:
        top_run = all_runs_desc[0]
        top_cid = int(top_run["chapter_id"])
        top_enriched = latest_run_by_chap.get(top_cid)
        latest_writing_run = (
            top_enriched
            if top_enriched and int(top_enriched["id"]) == int(top_run["id"])
            else top_run
        )

    return {
        "book": {
            "id": int(book["id"]),
            "title": str(book["title"]),
            "description": str(book.get("description") or ""),
            "deleted": int(book.get("deleted") or 0),
            "created_at": str(book.get("created_at") or ""),
            "updated_at": str(book.get("updated_at") or ""),
        },
        "stage_label": stage_label,
        "has_acts": has_acts,
        "plot_units": plot_unit_views,
        "chapters": enriched_chapters,
        "unassigned_chapters": unassigned_chapters,
        "check_work_count": total_open_findings + len(pending_proposals),
        "open_finding_count": total_open_findings,
        "pending_proposal_count": len(pending_proposals),
        "character_proposal_count": character_proposal_count,
        "character_proposals": char_proposals_list,
        "next_chapter_id": next_chapter_id,
        "next_chapter_number": next_chapter_number,
        "next_act_id": next_act_id,
        "next_act_number": next_act_number,
        "next_act_title": next_act_title,
        "next_act_missing_focus": next_act_missing_focus,
        "previous_resave_chapter": previous_resave_chapter,
        "waiting_items": waiting_items,
        "background_runs": background_runs,
        "progress_counts": {
            "written_chapter_count": written_chapter_count,
            "planned_total_chapters": planned_total_chapters,
            "planned_act_end_chapter": projected_act_end_chapter,
            "current_act_number": current_act_number,
            "word_count": total_word_count,
            "latest_writing_run": latest_writing_run,
        },
    }


@router.get("/api/books/{book_id}/overview")
def _get_book_overview(request: Request, book_id: int) -> dict[str, Any]:
    """Lấy toàn bộ dữ liệu chỉ đọc cho màn Tổng quan sách và thanh bên theo sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return _build_book_overview(connection, book_id)
    finally:
        connection.close()


def _ready_row(condition: str, status: str, code: str, **params: Any) -> dict[str, Any]:
    return {"condition": condition, "status": status, "code": code, "params": params}


# Vai của lượt viết chỉ chạy khi công tắc này bật; vai không có ở đây thì lúc nào cũng chạy.
_RUN_ROLE_SWITCHES = {
    "brief": "brief_enabled",
    "refine": "auto_refine",
    "update_state": "update_state_enabled",
}


# Bước hay bị cắt vì model dùng một phần trần đầu ra để suy nghĩ.
_RUN_ROLE_MIN_OUTPUT_TOKENS = {
    "brief": _B5_MIN_OUTPUT_TOKENS,
    "refine": REFINE_MIN_OUTPUT_TOKENS,
}


def _is_role_in_writing_run(role: str, effective: dict[str, Any]) -> bool:
    if role not in writing_run_module._STEP_STATUS_TO_ROLE.values():
        return False
    switch = _RUN_ROLE_SWITCHES.get(role)
    return switch is None or preset_module.is_switch_on(effective, switch)


def _check_ready_models(
    effective: dict[str, Any],
    own: dict[str, Any],
    config: dict[str, Any],
) -> dict[str, Any]:
    known = {m.get("name") for m in config.get("model", []) if isinstance(m, dict)}
    # Vai lượt viết có dùng được nêu trước, vì chỉ vai ấy làm lượt viết dừng.
    for role in sorted(
        _ACTIVE_USAGE_ROLES, key=lambda r: not _is_role_in_writing_run(r, effective)
    ):
        # Trống là vai dùng model mặc định; load_config đã kiểm model này có thật.
        model = writing_step_module._resolve_role_call_settings(role, effective, config)[0]
        if model is not None and model not in known:
            code = (
                "ready_models_gone"
                if _is_role_in_writing_run(role, effective)
                else "ready_models_gone_unused"
            )
            return _ready_row("role_models", "soon", code, role=role, model=model)
    for role, min_tokens in _RUN_ROLE_MIN_OUTPUT_TOKENS.items():
        if not _is_role_in_writing_run(role, effective):
            continue
        model, _, max_tokens, source = writing_step_module._resolve_role_call_settings(
            role, effective, config
        )
        if max_tokens is not None and max_tokens < min_tokens:
            return _ready_row(
                "role_models",
                "soon",
                "ready_models_low_out" if source == "model" else "ready_models_low_out_role",
                role=role,
                model=model or (config.get("defaults") or {}).get("chat_model"),
                k=max_tokens,
                min=min_tokens,
            )
    own_models = own.get("role_models") or {}
    return _ready_row(
        "role_models",
        "ok",
        "ready_models_ok",
        k=len(_ACTIVE_USAGE_ROLES),
        own=sum(1 for role in _ACTIVE_USAGE_ROLES if own_models.get(role)),
    )


def _check_ready_main_characters(characters: list[dict[str, Any]]) -> dict[str, Any]:
    mains = [c for c in characters if c.get("tier") == "main"]
    if not mains:
        return _ready_row("main_characters", "soon", "ready_main_none")
    for character in mains:
        if not str((character.get("core_json") or {}).get("identity") or "").strip():
            return _ready_row(
                "main_characters",
                "soon",
                "ready_main_missing",
                name=character["name"],
                character_id=character["id"],
            )
    if len(mains) == 1:
        return _ready_row("main_characters", "ok", "ready_main_ok_one", name=mains[0]["name"])
    return _ready_row("main_characters", "ok", "ready_main_ok", k=len(mains))


def _check_ready_act(
    connection: Any,
    book_id: int,
    act_id: int | None,
    next_number: int,
) -> dict[str, Any]:
    from app.world.plan_review import _enrich_plot_units_for_api

    units = _enrich_plot_units_for_api(
        connection, book_id, world.list_plot_units(connection, book_id)
    )
    act = next((u for u in units if u.get("level") == "act" and u["id"] == act_id), None)
    if act is None:
        return _ready_row("act_plan", "soon", "ready_act_none", next=next_number)

    stages = act.get("stage_items") or []
    missing = [
        field
        for field, is_filled in (
            ("purpose", str(act.get("purpose") or "").strip()),
            ("turn", str(act.get("turn") or "").strip()),
            ("stage_notes", stages),
        )
        if not is_filled
    ]
    base = {"act": act["act_number"], "next": next_number}
    if missing:
        return _ready_row("act_plan", "soon", "ready_act_missing", fields=missing, **base)
    # Xét chương sắp viết là chương thứ mấy của hồi, không dựa vào số chương dự kiến của chặng:
    # số ấy lệch khi hồi trước còn dự kiến hay chương của hồi không liền số.
    position = 1 + connection.execute(
        "SELECT COUNT(*) FROM chapter WHERE plot_unit_id = ? AND deleted = 0 AND number < ?",
        (act_id, next_number),
    ).fetchone()[0]
    stage_end = 0
    for index, stage in enumerate(stages, start=1):
        if stage["chapter_count"] is None:
            break
        stage_end += stage["chapter_count"]
        if position <= stage_end:
            return _ready_row(
                "act_plan",
                "ok",
                "ready_act_ok",
                k=len(stages),
                stage=index,
                title=stage["title"],
                **base,
            )
    last_number = stages[-1]["to_chapter_number"]
    if last_number is not None:
        return _ready_row(
            "act_plan", "ok", "ready_act_past_stages", k=len(stages), last=last_number, **base
        )
    return _ready_row("act_plan", "ok", "ready_act_ok_no_stage", k=len(stages), **base)


def _check_ready_address(
    connection: Any,
    book_id: int,
    characters: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if len(characters) < 2:
        return None
    pairs = {
        (int(t["speaker_character_id"]), int(t["listener_character_id"]))
        for t in world.address_terms_at(connection, book_id)
    }
    if not pairs:
        return _ready_row("address_terms", "soon", "ready_address_none")

    by_id = {int(c["id"]): c for c in characters}
    # (a, b): b đã có cách gọi a, mà a gọi b thì chưa.
    missing = [
        (listener, speaker)
        for speaker, listener in pairs
        if (listener, speaker) not in pairs and speaker in by_id and listener in by_id
    ]
    if not missing:
        return _ready_row("address_terms", "ok", "ready_address_ok")
    missing.sort(
        key=lambda pair: (-sum(by_id[cid].get("tier") == "main" for cid in pair), pair)
    )
    first_id, other_id = missing[0]
    return _ready_row(
        "address_terms",
        "soon",
        "ready_address_missing",
        a=by_id[first_id]["name"],
        b=by_id[other_id]["name"],
        more=len(missing) - 1,
    )


def _build_book_readiness(
    connection: Any,
    book_id: int,
    config: dict[str, Any] | None,
) -> dict[str, Any]:
    """Xét sách đã đủ để viết chương sắp tới chưa; chỉ đọc, không gọi AI."""
    overview = _build_book_overview(connection, book_id)
    next_number = overview["next_chapter_number"]
    preset_view = preset_module.get_preset(connection, book_id)
    effective = preset_view["effective_preset"]
    characters = world.list_characters(connection, book_id)
    rows: list[dict[str, Any] | None] = []

    if config is None:
        rows.append(_ready_row("ai_connection", "miss", "ready_ai_miss"))
    else:
        chat_model = str(config["defaults"]["chat_model"])
        provider = next(
            (m.get("provider") for m in config["model"] if m.get("name") == chat_model), ""
        )
        rows.append(
            _ready_row(
                "ai_connection", "ok", "ready_ai_ok", provider=provider, model=chat_model
            )
        )
        rows.append(_check_ready_models(effective, preset_view["config_json"], config))

    profile = world.get_setting_profile(connection, book_id)
    missing_fields = [
        key
        for key in ("cultural_sphere", "temporal_era", "world_rule_mode")
        if not profile.get(key)
    ]
    if missing_fields:
        rows.append(
            _ready_row("setting_profile", "soon", "ready_profile_missing", fields=missing_fields)
        )
    else:
        pov = next(
            (c["name"] for c in characters if c["id"] == profile.get("pov_character_id")), ""
        )
        rows.append(
            _ready_row(
                "setting_profile",
                "ok",
                "ready_profile_ok",
                cultural_sphere=profile["cultural_sphere"],
                temporal_era=profile["temporal_era"],
                world_rule_mode=profile["world_rule_mode"],
                story_elements=profile["story_elements"],
                narrative_pov=profile["narrative_pov"],
                pov_name=pov,
            )
        )

    rows.append(_check_ready_main_characters(characters))
    # Chương sắp viết đã tạo mà không gắn hồi thì Lập dàn ý không nhận kế hoạch hồi nào.
    act_view = next(
        (a for a in overview["plot_units"] if a["id"] == overview["next_act_id"]), None
    )
    rows.append(
        _check_ready_act(connection, book_id, act_view["id"] if act_view else None, next_number)
    )

    open_statuses = writing_run_module._IN_PROGRESS_STATUSES | {"error"}
    open_runs = [
        ch
        for ch in overview["chapters"]
        if ch["writing_run"]
        and ch["writing_run"]["status"] in open_statuses
        and not (ch["middle_locked"] and ch["writing_run"]["status"] == "error")
    ]
    run_chapter = open_runs[-1] if open_runs else None
    active_run = run_chapter["writing_run"] if run_chapter else None
    if active_run and active_run["status"] == "awaiting_outline_approval":
        rows.append(
            _ready_row(
                "writing_run",
                "wait",
                "ready_outline_wait",
                n=run_chapter["number"],
                chapter_id=run_chapter["id"],
            )
        )
    elif active_run and active_run["status"] == "error":
        rows.append(
            _ready_row(
                "writing_run",
                "wait",
                "ready_run_error",
                n=run_chapter["number"],
                chapter_id=run_chapter["id"],
                step=active_run.get("failed_status") or "outlining",
            )
        )

    resave = overview["previous_resave_chapter"]
    if resave is not None:
        rows.append(
            _ready_row(
                "previous_resave",
                "wait",
                "ready_resave",
                n=resave["number"],
                next=next_number,
                chapter_id=resave["id"],
            )
        )

    if act_view is not None:
        focus = (act_view.get("cast_json") or {}).get("focus") or []
        rows.append(
            _ready_row(
                "act_cast",
                "ok" if focus else "soon",
                "ready_cast_ok" if focus else "ready_cast_missing",
                act=act_view["act_number"],
                k=len(focus),
            )
        )

    rows.append(_check_ready_address(connection, book_id, characters))

    style_note = str(effective.get("style_note") or "").strip()
    rows.append(
        _ready_row(
            "writing_style",
            "ok" if style_note else "soon",
            "ready_style_ok" if style_note else "ready_style_empty",
            k=len(style_note),
            chapter_length_words=effective["chapter_length_words"],
            plot_density=effective["plot_density"],
        )
    )

    return {
        "next_chapter_id": overview["next_chapter_id"],
        "next_chapter_number": next_number,
        "active_run": active_run,
        "previous_resave_chapter": resave,
        "conditions": [row for row in rows if row is not None],
    }


@router.get("/api/books/{book_id}/readiness")
def _get_book_readiness(request: Request, book_id: int) -> dict[str, Any]:
    """Các điều kiện trước khi viết chương sắp tới, cho trang Sẵn sàng."""
    try:
        config = app_config.load_config(request.app.state.config_path)
    except (app_config.ConfigMissingError, app_config.ConfigError):
        config = None
    connection = storage.open_database(request.app.state.database_path)
    try:
        return _build_book_readiness(connection, book_id, config)
    finally:
        connection.close()


@router.get("/api/books/{book_id}/token_usage")
def _get_book_token_usage(request: Request, book_id: int) -> dict[str, Any]:
    """Thống kê số lần gọi AI thật, tổng token và thời gian cả sách (chỉ đọc)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return writing_step_module._get_book_token_usage(connection, book_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()

