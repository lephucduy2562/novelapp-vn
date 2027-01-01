"""Router API quy trình viết: lượt viết, nhật ký bước chạy và lời dặn các vai."""

import asyncio
import json
import time
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app import config as app_config
from app import pipeline as pipeline_module
from app import storage
from app.api import _http_error
from app.api.books import _attach_run_steps
from app.pipeline.draft import _stream_state_snapshot
from app.style_check.text_parts import split_chapter_scenes

router = APIRouter()
_STREAM_POLL_INTERVAL_S = 0.05
_STREAM_STATE_HEARTBEAT_S = 1.0


def _load_ai_config(request: Request) -> dict[str, Any]:
    try:
        return app_config.load_config(request.app.state.config_path)
    except app_config.ConfigMissingError as err:
        raise _http_error(
            409,
            "Chưa cài nhà cung cấp AI. Hãy điền và lưu thông tin nhà cung cấp trước.",
            code="er_ai_not_set",
        ) from err
    except app_config.ConfigError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err


@router.post("/api/writing_runs")
def create_writing_run(
    request: Request,
    chapter_id: int = Body(..., embed=True),
    direction: Any = Body("", embed=True),
    ignore_previous_resave: bool = Body(False, embed=True),
) -> Any:
    """Tạo lượt viết mới cho chương và chạy bước lập dàn ý."""
    cfg = _load_ai_config(request)
    from app.pipeline.action_lock import ActionInProgressError, acquire_ai_action_lock

    try:
        with acquire_ai_action_lock("writing_run_create", chapter_id):
            connection = storage.open_database(request.app.state.database_path)
            try:
                return pipeline_module.create_writing_run(
                    connection,
                    chapter_id=chapter_id,
                    direction=direction,
                    config=cfg,
                    transport=request.app.state.ai_transport,
                    ignore_previous_resave=bool(ignore_previous_resave),
                )
            finally:
                connection.close()
    except ActionInProgressError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except pipeline_module.PreviousChapterNeedsResaveError as err:
        return JSONResponse(
            status_code=409,
            content={
                "detail": str(err),
                "code": err.code,
                "previous_chapter_id": err.previous_chapter_id,
                "previous_chapter_number": err.previous_chapter_number,
                "chapter_number": err.chapter_number,
            },
        )
    except pipeline_module.WritingRunStateError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.get("/api/writing_runs")
def list_unfinished_writing_runs(request: Request) -> list[dict[str, Any]]:
    """Liệt kê các lượt viết chưa xong mới nhất theo từng chương."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        runs = pipeline_module.list_unfinished_writing_runs(connection)
        _attach_run_steps(connection, runs)
        return runs
    finally:
        connection.close()


@router.get("/api/chapters/{chapter_id}/writing_runs")
def list_writing_runs(
    request: Request,
    chapter_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi lượt viết của một chương."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return pipeline_module.list_writing_runs(connection, chapter_id=chapter_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/writing_runs/{writing_run_id}")
def get_writing_run(
    request: Request,
    writing_run_id: int,
) -> dict[str, Any]:
    """Lấy thông tin một lượt viết theo id (kèm số lần gọi thật theo từng vai)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        run = pipeline_module.get_writing_run(
            connection, writing_run_id, include_call_counts=True
        )
        if run is None:
            raise _http_error(
                404,
                f"Không tìm thấy lượt viết có id={writing_run_id}.",
                code="er_not_found",
                params={"thing_key": "er_thing_run"},
            )
        return run
    finally:
        connection.close()


def _compute_stream_scenes(text: str, planned_scenes: int) -> tuple[int | None, int | None]:
    if planned_scenes < 2 or not text.strip():
        return None, None
    received_count = len(split_chapter_scenes(text))
    if 1 <= received_count <= planned_scenes:
        return received_count, planned_scenes
    return None, None


def _format_sse_state(
    stage: str,
    snap: dict[str, Any] | None,
    planned_scenes: int,
) -> str:
    text = str(snap["text"]) if snap is not None else ""
    elapsed_ms = int(snap["elapsed_ms"]) if snap is not None else 0
    first_token_ms = snap["first_token_ms"] if snap is not None else None
    scene_index, scene_count = (
        _compute_stream_scenes(text, planned_scenes)
        if stage in ("receiving", "checking", "done")
        else (None, None)
    )
    payload = json.dumps(
        {
            "stage": stage,
            "elapsed_ms": elapsed_ms,
            "first_token_ms": first_token_ms,
            "scene_index": scene_index,
            "scene_count": scene_count,
        },
        ensure_ascii=False,
    )
    return f"event: state\ndata: {payload}\n\n"


@router.get("/api/writing_runs/{writing_run_id}/stream")
async def stream_writing_run(
    request: Request,
    writing_run_id: int,
) -> StreamingResponse:
    """Phát trực tiếp chữ đang viết của một lượt viết dưới dạng SSE (text/event-stream)."""
    db_path = request.app.state.database_path
    connection = storage.open_database(db_path)
    try:
        run = pipeline_module.get_writing_run(connection, writing_run_id)
        planned_scenes = 0
        if run is not None:
            cp_row = connection.execute(
                "SELECT outline_json FROM chapter_plan WHERE chapter_id = ?",
                (int(run["chapter_id"]),),
            ).fetchone()
            if cp_row is not None and cp_row["outline_json"]:
                try:
                    outline_obj = json.loads(str(cp_row["outline_json"]))
                    scenes = (
                        outline_obj.get("scenes")
                        if isinstance(outline_obj, dict)
                        else None
                    )
                    if isinstance(scenes, list):
                        planned_scenes = len(scenes)
                except Exception:
                    planned_scenes = 0
    finally:
        connection.close()

    if run is None:
        raise _http_error(
            404,
            f"Không tìm thấy lượt viết có id={writing_run_id}.",
            code="er_not_found",
            params={"thing_key": "er_thing_run"},
        )

    async def _event_stream():
        sent_len = 0
        last_generation: int | None = None
        sent_stage_idx = 0
        last_state_sent_at = 0.0
        last_scene_index: int | None = None
        last_first_token_ms: int | None = None
        last_emitted_stage: str | None = None
        last_db_check_at = 0.0

        while True:
            if await request.is_disconnected():
                break

            now = time.monotonic()
            snap = _stream_state_snapshot(writing_run_id)
            if snap is not None:
                cur_gen = int(snap["generation"])
                text = str(snap["text"])
                stages = list(snap["stages"])
                is_done = bool(snap["done"])

                if last_generation is None:
                    last_generation = cur_gen
                    # Khi mới kết nối giữa chừng, chỉ phát chặng hiện tại.
                    sent_stage_idx = max(0, len(stages) - 1)
                elif cur_gen != last_generation or len(text) < sent_len:
                    last_generation = cur_gen
                    sent_len = 0
                    sent_stage_idx = 0
                    last_scene_index = None
                    last_first_token_ms = None
                    last_emitted_stage = None
                    yield "event: reset\ndata: {}\n\n"

                # Phát tuần tự các chặng mới (không bỏ sót checking giữa receiving và done).
                while sent_stage_idx < len(stages):
                    st = str(stages[sent_stage_idx])
                    sent_stage_idx += 1
                    yield _format_sse_state(st, snap, planned_scenes)
                    last_emitted_stage = st
                    last_state_sent_at = now
                    last_first_token_ms = snap["first_token_ms"]
                    last_scene_index, _ = _compute_stream_scenes(text, planned_scenes)

                if len(text) > sent_len:
                    delta = text[sent_len:]
                    sent_len = len(text)
                    payload = json.dumps({"text": delta}, ensure_ascii=False)
                    yield f"data: {payload}\n\n"

                if not is_done and last_emitted_stage in ("waiting_first", "receiving"):
                    cur_scene_idx, _ = _compute_stream_scenes(text, planned_scenes)
                    meta_changed = (
                        cur_scene_idx != last_scene_index
                        or snap["first_token_ms"] != last_first_token_ms
                    )
                    if meta_changed or (now - last_state_sent_at) >= _STREAM_STATE_HEARTBEAT_S:
                        yield _format_sse_state(last_emitted_stage, snap, planned_scenes)
                        last_state_sent_at = now
                        last_scene_index = cur_scene_idx
                        last_first_token_ms = snap["first_token_ms"]

                if is_done:
                    if last_emitted_stage != "done":
                        yield _format_sse_state("done", snap, planned_scenes)
                    yield "event: done\ndata: {}\n\n"
                    break

            if (now - last_db_check_at) >= 0.25:
                last_db_check_at = now
                conn_check = storage.open_database(db_path)
                try:
                    latest_run = pipeline_module.get_writing_run(
                        conn_check, writing_run_id
                    )
                finally:
                    conn_check.close()

                if latest_run is None or latest_run["status"] != "drafting":
                    final_snap = _stream_state_snapshot(writing_run_id)
                    if final_snap is not None:
                        cur_gen = int(final_snap["generation"])
                        final_text = str(final_snap["text"])
                        final_stages = list(final_snap["stages"])
                        if last_generation is not None and (
                            cur_gen != last_generation or len(final_text) < sent_len
                        ):
                            sent_len = 0
                            sent_stage_idx = 0
                            yield "event: reset\ndata: {}\n\n"
                        while sent_stage_idx < len(final_stages):
                            st = str(final_stages[sent_stage_idx])
                            sent_stage_idx += 1
                            yield _format_sse_state(st, final_snap, planned_scenes)
                            last_emitted_stage = st
                        if len(final_text) > sent_len:
                            payload = json.dumps(
                                {"text": final_text[sent_len:]}, ensure_ascii=False
                            )
                            yield f"data: {payload}\n\n"
                    if last_emitted_stage != "done":
                        yield _format_sse_state("done", final_snap, planned_scenes)
                    yield "event: done\ndata: {}\n\n"
                    break

            await asyncio.sleep(_STREAM_POLL_INTERVAL_S)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/writing_runs/{writing_run_id}/approve_outline")
def approve_outline(
    request: Request,
    writing_run_id: int,
    outline: Any = Body(..., embed=True),
    accepted_new_characters: Any = Body(None, embed=True),
    linked_new_characters: Any = Body(None, embed=True),
    accepted_new_threads: Any = Body(None, embed=True),
    accepted_new_debts: Any = Body(None, embed=True),
    accepted_new_facts: Any = Body(None, embed=True),
) -> dict[str, Any]:
    """Duyệt dàn ý cho lượt viết đang chờ duyệt và chạy tiếp."""
    cfg = _load_ai_config(request)
    from app.pipeline.action_lock import ActionInProgressError, acquire_ai_action_lock

    try:
        with acquire_ai_action_lock("writing_run_approve", writing_run_id):
            connection = storage.open_database(request.app.state.database_path)
            try:
                return pipeline_module.approve_outline(
                    connection,
                    writing_run_id=writing_run_id,
                    outline=outline,
                    accepted_new_characters=accepted_new_characters,
                    linked_new_characters=linked_new_characters,
                    accepted_new_threads=accepted_new_threads,
                    accepted_new_debts=accepted_new_debts,
                    accepted_new_facts=accepted_new_facts,
                    config=cfg,
                    transport=request.app.state.ai_transport,
                )
            finally:
                connection.close()
    except ActionInProgressError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except pipeline_module.WritingRunStateError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.post("/api/writing_runs/{writing_run_id}/resume")
def resume_writing_run(
    request: Request,
    writing_run_id: int,
    payload: dict[str, Any] | None = Body(default=None),
) -> dict[str, Any]:
    """Chạy tiếp lượt viết đang ở trạng thái lỗi (tùy chọn dùng model dự phòng)."""
    use_fallback_model = False
    if payload is not None:
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Dữ liệu gửi lên không hợp lệ.")
        raw_flag = payload.get("use_fallback_model", False)
        if not isinstance(raw_flag, bool):
            raise HTTPException(
                status_code=400,
                detail="Tham số 'use_fallback_model' phải là đúng hoặc sai.",
            )
        use_fallback_model = raw_flag

    cfg = _load_ai_config(request)
    from app.pipeline.action_lock import ActionInProgressError, acquire_ai_action_lock

    try:
        with acquire_ai_action_lock("writing_run_resume", writing_run_id):
            connection = storage.open_database(request.app.state.database_path)
            try:
                return pipeline_module.resume_writing_run(
                    connection,
                    writing_run_id=writing_run_id,
                    config=cfg,
                    transport=request.app.state.ai_transport,
                    use_fallback_model=use_fallback_model,
                )
            finally:
                connection.close()
    except ActionInProgressError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except pipeline_module.WritingRunStateError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.post("/api/writing_runs/{writing_run_id}/stop")
def stop_writing_run(
    request: Request,
    writing_run_id: int,
) -> dict[str, Any]:
    """Dừng một lượt viết đang dở."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return pipeline_module.stop_writing_run(connection, writing_run_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except pipeline_module.WritingRunStateError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/writing_steps")
def list_writing_steps(
    request: Request,
    book_id: int | None = None,
    chapter_id: int | None = None,
    before_id: int | None = None,
) -> list[dict[str, Any]]:
    """Liệt kê nhật ký bước chạy (có thể lọc theo book_id, chapter_id; before_id để lấy tiếp phần cũ)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return pipeline_module.list_writing_steps(
            connection,
            book_id=book_id,
            chapter_id=chapter_id,
            before_id=before_id,
        )
    finally:
        connection.close()


@router.get("/api/writing_steps/{writing_step_id}")
def get_writing_step(
    request: Request,
    writing_step_id: int,
) -> dict[str, Any]:
    """Xem chi tiết một bước chạy gồm đầu vào và câu trả lời đầy đủ."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return pipeline_module.get_writing_step(connection, writing_step_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/chapters/{chapter_id}/chapter_plan")
def get_chapter_plan(request: Request, chapter_id: int) -> dict[str, Any] | None:
    """Đọc dàn ý đã duyệt gần nhất của chương (null nếu chưa duyệt)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return pipeline_module.get_chapter_plan(connection, chapter_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/chapters/{chapter_id}/token_usage")
def get_chapter_token_usage(
    request: Request,
    chapter_id: int,
) -> dict[str, Any]:
    """Thống kê số lần gọi AI thật và tổng token theo từng vai của một chương."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return pipeline_module.get_chapter_token_usage(connection, chapter_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/token_usage")
def _get_all_books_token_usage(
    request: Request,
    days: int = 30,
) -> dict[str, Any]:
    """Cộng số lần gọi AI, lần lỗi và token trong N ngày gần đây cho mọi sách chưa xóa."""
    if isinstance(days, bool) or not (1 <= days <= 365):
        raise HTTPException(status_code=400, detail="Tham số days phải từ 1 đến 365.")
    from app.pipeline import writing_step as writing_step_module

    connection = storage.open_database(request.app.state.database_path)
    try:
        return writing_step_module._get_all_books_token_usage(connection, days=days)
    finally:
        connection.close()


@router.get("/api/role_prompts")
def list_role_prompts() -> dict[str, Any]:
    """Trả về danh sách lời dặn gốc theo vai hiện có trong thư mục lời dặn."""
    return pipeline_module.list_role_prompts()
