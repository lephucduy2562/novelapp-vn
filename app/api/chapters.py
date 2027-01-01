"""Router API quản lý chương và phiên bản chương."""

import logging
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from app import backup
from app import pipeline as pipeline_module
from app import repetition_check
from app import storage
from app import style_check
from app import world
from app.ai_gateway import AIGatewayError
from app.api import _ai_action_502, _http_error
from app.api.pipeline import _load_ai_config
from app.pipeline.update_state import (
    _build_ledger_change_subject_labels,
    _get_latest_update_state_step,
    _strip_proposal_codes_for_view,
)
from app.preset import get_effective_preset, is_switch_on
from app.style_check import (
    enrich_findings_for_view,
    get_chapter_refine_view as build_chapter_refine_view,
    split_text_parts,
)

logger = logging.getLogger(__name__)
router = APIRouter()

_MIDDLE_CHAPTER_LOCKED_MESSAGE = (
    "Chỉ chương mới nhất được chạy AI lại hoặc xóa. Chương này vẫn sửa chữ tay được."
)


@router.get("/api/books/{book_id}/chapters")
def list_chapters(
    request: Request,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách các chương của một sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        if storage.get_book(connection, book_id) is None:
            raise _http_error(
                404,
                "Không tìm thấy sách.",
                code="er_not_found",
                params={"thing_key": "er_thing_book"},
            )
        return storage.list_chapters(connection, book_id=book_id, include_deleted=include_deleted)
    finally:
        connection.close()


@router.post("/api/books/{book_id}/chapters", status_code=201)
def create_chapter(
    request: Request,
    book_id: int,
    title: str = Body(embed=True),
    number: int | None = Body(None, embed=True),
) -> dict[str, Any]:
    """Tạo một chương mới trong sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return storage.create_chapter(
            connection,
            book_id=book_id,
            title=title,
            number=number,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/chapters/{chapter_id}")
def get_chapter(request: Request, chapter_id: int) -> dict[str, Any]:
    """Lấy thông tin một chương theo id."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        chapter = storage.get_chapter(connection, chapter_id)
        if chapter is None:
            raise _http_error(
                404,
                "Không tìm thấy chương.",
                code="er_not_found",
                params={"thing_key": "er_thing_chapter"},
            )
        return chapter
    finally:
        connection.close()


@router.patch("/api/chapters/{chapter_id}")
def update_chapter(
    request: Request,
    chapter_id: int,
    title: str | None = Body(None, embed=True),
    number: int | None = Body(None, embed=True),
) -> dict[str, Any]:
    """Cập nhật tiêu đề và/hoặc số thứ tự chương."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return storage.update_chapter(
            connection,
            chapter_id=chapter_id,
            title=title,
            number=number,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/chapters/{chapter_id}/reset_preview")
def preview_chapter_reset(request: Request, chapter_id: int) -> dict[str, Any]:
    """Xem trước các mục sẽ hoàn tác và sẽ giữ trước khi viết lại hay xóa chương."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        if storage.get_chapter(connection, chapter_id) is None:
            raise _http_error(
                404,
                "Không tìm thấy chương.",
                code="er_not_found",
                params={"thing_key": "er_thing_chapter"},
            )
        if storage.is_middle_chapter(connection, chapter_id):
            raise _http_error(
                409,
                _MIDDLE_CHAPTER_LOCKED_MESSAGE,
                code="ch_delete_locked",
            )
        return pipeline_module.preview_chapter_reset(connection, chapter_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.delete("/api/chapters/{chapter_id}", status_code=204)
def delete_chapter(request: Request, chapter_id: int) -> Response:
    """Hoàn tác sổ và xóa hẳn một chương (chỉ chương không bị khóa giữa và không có lượt viết chạy)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        _ensure_no_active_writing_run_for_chapter(connection, chapter_id)
        if storage.is_middle_chapter(connection, chapter_id):
            raise _http_error(
                409,
                _MIDDLE_CHAPTER_LOCKED_MESSAGE,
                code="ch_delete_locked",
            )
        pipeline_module.reset_chapter_ledger(connection, chapter_id, purge=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/chapters/{chapter_id}/chapter_versions")
def list_chapter_versions(request: Request, chapter_id: int) -> list[dict[str, Any]]:
    """Liệt kê các phiên bản của một chương (cũ -> mới), không bao gồm content."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        if storage.get_chapter(connection, chapter_id) is None:
            raise _http_error(
                404,
                "Không tìm thấy chương.",
                code="er_not_found",
                params={"thing_key": "er_thing_chapter"},
            )
        versions = storage.list_chapter_versions(connection, chapter_id)
        return [{k: v for k, v in ver.items() if k != "content"} for ver in versions]
    finally:
        connection.close()


@router.get("/api/chapters/{chapter_id}/chapter_versions/{chapter_version_id}")
def get_chapter_version(
    request: Request,
    chapter_id: int,
    chapter_version_id: int,
) -> dict[str, Any]:
    """Lấy thông tin đầy đủ (có content) của một phiên bản chương."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        if storage.get_chapter(connection, chapter_id) is None:
            raise _http_error(
                404,
                "Không tìm thấy chương.",
                code="er_not_found",
                params={"thing_key": "er_thing_chapter"},
            )
        version = storage.get_chapter_version(connection, chapter_version_id)
        if version is None or version["chapter_id"] != chapter_id:
            raise _http_error(
                404,
                "Không tìm thấy phiên bản chương.",
                code="er_not_found",
                params={"thing_key": "er_thing_version"},
            )
        return version
    finally:
        connection.close()


@router.post("/api/chapters/{chapter_id}/chapter_versions", status_code=201)
def save_chapter_content(
    request: Request,
    chapter_id: int,
    payload: dict[str, Any] = Body(...),
) -> Any:
    """Lưu nội dung chương thủ công (luôn có source = 'manual'), có kiểm phiên bản gốc."""
    if not isinstance(payload, dict) or "content" not in payload or not isinstance(payload.get("content"), str):
        raise HTTPException(status_code=422, detail="Thiếu hoặc sai kiểu trường 'content'.")

    save_kwargs: dict[str, Any] = {}
    if "base_chapter_version_id" in payload:
        save_kwargs["base_chapter_version_id"] = payload["base_chapter_version_id"]

    connection = storage.open_database(request.app.state.database_path)
    try:
        ver = storage.save_chapter_content(
            connection,
            chapter_id=chapter_id,
            content=payload["content"],
            source="manual",
            **save_kwargs,
        )
        try:
            ver_id = int(ver["id"])
            style_check.check_chapter_version(connection, ver_id)
            rep = repetition_check.check_chapter_repetition(connection, ver_id)
            repetition_check.record_chapter_stat(
                connection,
                ver_id,
                block_per_1000=rep.block_per_1000,
                observe_per_1000=rep.observe_per_1000,
            )
        except Exception:
            logger.exception("Lỗi chạy bộ luật khi lưu bản tay chương #%s.", chapter_id)
        ver["ledger_notice"] = (
            storage.MIDDLE_CHAPTER_NO_LEDGER_UPDATE_NOTICE
            if storage.is_middle_chapter(connection, chapter_id)
            else ""
        )
        return ver
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        if getattr(err, "_error_code", None) == "sf_conflict":
            return JSONResponse(
                status_code=409,
                content={
                    "detail": str(err),
                    "code": "sf_conflict",
                    "current_chapter_version_id": getattr(err, "_current_chapter_version_id", None),
                },
            )
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/chapters/{chapter_id}/chapter_versions/{chapter_version_id}/restore", status_code=201)
def restore_chapter_version(
    request: Request,
    chapter_id: int,
    chapter_version_id: int,
) -> dict[str, Any]:
    """Khôi phục một phiên bản chương cũ thành phiên bản mới."""
    from app.storage.library import EncodingCorruptionError

    connection = storage.open_database(request.app.state.database_path)
    try:
        restored = storage.restore_chapter_version(
            connection,
            chapter_id=chapter_id,
            chapter_version_id=chapter_version_id,
        )
        restored["ledger_notice"] = (
            storage.MIDDLE_CHAPTER_NO_LEDGER_UPDATE_NOTICE
            if storage.is_middle_chapter(connection, chapter_id)
            else ""
        )
        return restored
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except EncodingCorruptionError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/chapter_versions/{chapter_version_id}/dialogue_speakers")
def list_dialogue_speakers(
    request: Request,
    chapter_version_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê người nói từng câu thoại của một phiên bản chương."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.list_dialogue_speakers(connection, chapter_version_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/chapter_versions/{chapter_version_id}/dialogue_speakers/{dialogue_index}")
def set_dialogue_speaker(
    request: Request,
    chapter_version_id: int,
    dialogue_index: int,
    payload: Any = Body(...),
) -> dict[str, Any]:
    """Đặt hoặc sửa người nói thủ công cho một câu thoại trong phiên bản chương."""
    if not isinstance(payload, dict) or set(payload.keys()) != {"character_id"}:
        raise HTTPException(
            status_code=400,
            detail="Thân yêu cầu phải là JSON chỉ chứa trường 'character_id'.",
        )
    raw_char_id = payload.get("character_id")
    if raw_char_id is not None and (
        isinstance(raw_char_id, bool) or not isinstance(raw_char_id, int)
    ):
        raise HTTPException(
            status_code=400,
            detail="Trường 'character_id' phải là số nguyên hoặc null.",
        )

    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.set_dialogue_speaker(
            connection,
            chapter_version_id=chapter_version_id,
            dialogue_index=dialogue_index,
            character_id=raw_char_id,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/chapters/{chapter_id}/export")
def export_chapter(
    request: Request,
    chapter_id: int,
    export_format: str = "txt",
) -> Response:
    """Xuất một chương ra file TXT hoặc MD."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        filename, content = backup.export_chapter(
            connection,
            chapter_id=chapter_id,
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


@router.get("/api/chapters/{chapter_id}/text_parts")
def text_parts(request: Request, chapter_id: int) -> list[dict[str, Any]]:
    """Tách nội dung phiên bản hiện hành của chương thành bảy phần văn bản."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        chapter = storage.get_chapter(connection, chapter_id)
        if chapter is None:
            raise _http_error(
                404,
                "Không tìm thấy chương.",
                code="er_not_found",
                params={"thing_key": "er_thing_chapter"},
            )
        chapter_version_id = chapter.get("current_chapter_version_id")
        if chapter_version_id is None:
            return []
        version = storage.get_chapter_version(connection, int(chapter_version_id))
        if version is None:
            return []
        return split_text_parts(str(version.get("content") or ""))
    finally:
        connection.close()


@router.put("/api/chapters/{chapter_id}/story_days")
def update_chapter_story_days(
    request: Request,
    chapter_id: int,
    payload: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Cập nhật ngày truyện bắt đầu và kết thúc của một chương."""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Dữ liệu không hợp lệ.")

    allowed_keys = {"story_day_start", "story_day_end"}
    for key in payload:
        if key not in allowed_keys:
            raise HTTPException(status_code=400, detail=f"Trường không hợp lệ: '{key}'.")

    story_day_start = payload.get("story_day_start")
    story_day_end = payload.get("story_day_end")

    connection = storage.open_database(request.app.state.database_path)
    try:
        return storage.update_chapter_story_days(
            connection,
            chapter_id=chapter_id,
            story_day_start=story_day_start,
            story_day_end=story_day_end,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/chapters/{chapter_id}/plot_unit")
def set_chapter_plot_unit(
    request: Request,
    chapter_id: int,
    payload: Any = Body(...),
) -> dict[str, Any]:
    """Gắn một chương vào một hồi (act) của cùng sách."""
    if not isinstance(payload, dict) or set(payload.keys()) != {"plot_unit_id"}:
        raise HTTPException(
            status_code=400,
            detail="Thân yêu cầu phải là JSON chỉ chứa trường 'plot_unit_id'.",
        )
    plot_unit_id = payload.get("plot_unit_id")

    connection = storage.open_database(request.app.state.database_path)
    try:
        world.set_chapter_plot_unit(
            connection,
            chapter_id=chapter_id,
            plot_unit_id=plot_unit_id,
        )
        return {"chapter_id": chapter_id, "plot_unit_id": plot_unit_id}
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


def _ensure_no_active_writing_run_for_chapter(connection: Any, chapter_id: int) -> None:
    active_run = connection.execute(
        "SELECT id FROM writing_run "
        "WHERE chapter_id = ? "
        "AND status IN ('outlining', 'awaiting_outline_approval', 'briefing', 'drafting', 'refining', 'summarizing', 'updating_state') "
        "LIMIT 1",
        (chapter_id,),
    ).fetchone()
    if active_run is not None:
        chap_row = storage.get_chapter(connection, chapter_id)
        chap_num = chap_row["number"] if chap_row is not None else chapter_id
        raise _http_error(
            409,
            "Chương đang có lượt viết chưa xong.",
            code="run_already",
            params={"n": chap_num},
        )


@router.post("/api/chapters/{chapter_id}/refine")
def run_refine(request: Request, chapter_id: int) -> dict[str, Any]:
    """Chạy riêng bước sửa văn cho bản hiện hành của chương (không tự chạy lại hai bước lưu)."""
    from app.pipeline.action_lock import (
        ActionInProgressError,
        StaleInputError,
        acquire_ai_action_lock,
    )

    try:
        with acquire_ai_action_lock("chapter_refine", chapter_id):
            connection = storage.open_database(request.app.state.database_path)
            try:
                chapter = storage.get_chapter(connection, chapter_id)
                if chapter is None:
                    raise _http_error(
                        404,
                        "Không tìm thấy chương.",
                        code="er_not_found",
                        params={"thing_key": "er_thing_chapter"},
                    )

                _ensure_no_active_writing_run_for_chapter(connection, chapter_id)

                book = storage.get_book(connection, int(chapter["book_id"]))
                if chapter["deleted"] != 0 or book is None or book["deleted"] != 0:
                    raise _http_error(
                        400,
                        "Chương đang ở thùng rác, không viết được.",
                        code="er_trashed",
                        params={"thing": "chương này"},
                    )

                if (
                    chapter.get("summarized_chapter_version_id") is not None
                    and storage.is_middle_chapter(connection, chapter_id)
                ):
                    raise _http_error(
                        409,
                        _MIDDLE_CHAPTER_LOCKED_MESSAGE,
                        code="kt_refine_locked",
                        params={"n": chapter["number"]},
                    )

                chapter_version_id = chapter.get("current_chapter_version_id")
                chapter_version = (
                    storage.get_chapter_version(connection, int(chapter_version_id))
                    if chapter_version_id is not None
                    else None
                )
                if chapter_version is None or not str(chapter_version.get("content") or "").strip():
                    raise _http_error(
                        400,
                        "Chương chưa có nội dung để sửa văn.",
                        code="kt_refine_empty",
                        params={"n": chapter["number"]},
                    )

                cfg = _load_ai_config(request)
                return pipeline_module.run_refine(
                    connection,
                    chapter_id=chapter_id,
                    writing_run_id=None,
                    config=cfg,
                    transport=request.app.state.ai_transport,
                )
            finally:
                connection.close()
    except ActionInProgressError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except StaleInputError as err:
        raise _http_error(409, str(err), code="kt_refine_stale") from err
    except pipeline_module.WritingRunStateError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except (AIGatewayError, ValueError) as err:
        raise _ai_action_502(err, task="Sửa văn") from err


@router.post("/api/chapters/{chapter_id}/summarize")
def run_summarize(request: Request, chapter_id: int) -> dict[str, Any]:
    """Chạy vai ghi biên niên cho phiên bản hiện hành đã lưu của chương, rồi cập nhật sổ."""
    from app.pipeline.action_lock import ActionInProgressError, acquire_ai_action_lock

    try:
        with acquire_ai_action_lock("chapter_summarize", chapter_id):
            connection = storage.open_database(request.app.state.database_path)
            try:
                chapter = storage.get_chapter(connection, chapter_id)
                if chapter is None:
                    raise _http_error(
                        404,
                        "Không tìm thấy chương.",
                        code="er_not_found",
                        params={"thing_key": "er_thing_chapter"},
                    )

                _ensure_no_active_writing_run_for_chapter(connection, chapter_id)

                book = storage.get_book(connection, int(chapter["book_id"]))
                if chapter["deleted"] != 0 or book is None or book["deleted"] != 0:
                    raise _http_error(
                        400,
                        "Chương đang ở thùng rác, không viết được.",
                        code="er_trashed",
                        params={"thing": "chương này"},
                    )

                if storage.is_middle_chapter(connection, chapter_id):
                    raise _http_error(
                        409,
                        _MIDDLE_CHAPTER_LOCKED_MESSAGE,
                        code="w_chron_locked",
                    )

                chapter_version_id = chapter.get("current_chapter_version_id")
                chapter_version = (
                    storage.get_chapter_version(connection, int(chapter_version_id))
                    if chapter_version_id is not None
                    else None
                )
                if chapter_version is None or not str(chapter_version.get("content") or "").strip():
                    raise _http_error(
                        400,
                        "Chương chưa có nội dung để ghi biên niên.",
                        code="ch_chron_empty",
                        params={"n": chapter["number"]},
                    )

                cfg = _load_ai_config(request)
                summary_res = pipeline_module.run_summarize(
                    connection,
                    chapter_id=chapter_id,
                    writing_run_id=None,
                    config=cfg,
                    transport=request.app.state.ai_transport,
                )
                try:
                    update_res = pipeline_module.run_update_state(
                        connection,
                        chapter_id=chapter_id,
                        writing_run_id=None,
                        config=cfg,
                        transport=request.app.state.ai_transport,
                    )
                except storage.SaveCheckpointMismatchError as err:
                    raise HTTPException(status_code=409, detail=str(err)) from err
                except (AIGatewayError, ValueError) as err:
                    raise _ai_action_502(
                        err,
                        task="Lưu lại biên niên",
                        detail=f"Biên niên đã lưu; cập nhật sổ lỗi: {err}",
                        code_override="ch_chron_update_failed",
                        params_override={"n": chapter["number"]},
                    ) from err
                return {**summary_res, "update_state": update_res}
            finally:
                connection.close()
    except ActionInProgressError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except storage.SaveCheckpointMismatchError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except (AIGatewayError, ValueError) as err:
        raise _ai_action_502(err, task="Lưu lại biên niên") from err


@router.post("/api/chapters/{chapter_id}/update_state")
def run_update_state(request: Request, chapter_id: int, ignore_checkpoint: bool = False) -> dict[str, Any]:
    """Chạy riêng bước cập nhật sổ cho chương đã ghi biên niên."""
    from app.pipeline.action_lock import ActionInProgressError, acquire_ai_action_lock

    try:
        with acquire_ai_action_lock("chapter_update_state", chapter_id):
            connection = storage.open_database(request.app.state.database_path)
            try:
                chapter = storage.get_chapter(connection, chapter_id)
                if chapter is None:
                    raise _http_error(
                        404,
                        "Không tìm thấy chương.",
                        code="er_not_found",
                        params={"thing_key": "er_thing_chapter"},
                    )

                _ensure_no_active_writing_run_for_chapter(connection, chapter_id)

                book = storage.get_book(connection, int(chapter["book_id"]))
                if chapter["deleted"] != 0 or book is None or book["deleted"] != 0:
                    raise _http_error(
                        400,
                        "Chương đang ở thùng rác, không viết được.",
                        code="er_trashed",
                        params={"thing": "chương này"},
                    )

                if storage.is_middle_chapter(connection, chapter_id):
                    raise _http_error(
                        409,
                        _MIDDLE_CHAPTER_LOCKED_MESSAGE,
                        code="w_chron_locked",
                    )

                if chapter.get("summarized_chapter_version_id") is None:
                    raise _http_error(
                        400,
                        "Chương chưa có biên niên; hãy lưu lại biên niên trước.",
                        code="ch_update_need_chron",
                        params={"n": chapter["number"]},
                    )

                preset = get_effective_preset(connection, int(chapter["book_id"]))
                cfg = (
                    _load_ai_config(request)
                    if is_switch_on(preset, "update_state_enabled")
                    else None
                )
                return pipeline_module.run_update_state(
                    connection,
                    chapter_id=chapter_id,
                    writing_run_id=None,
                    config=cfg,
                    transport=request.app.state.ai_transport,
                    ignore_checkpoint=ignore_checkpoint,
                )
            finally:
                connection.close()
    except ActionInProgressError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except storage.SaveCheckpointMismatchError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except (AIGatewayError, ValueError) as err:
        raise _ai_action_502(err, task="Lưu lại biên niên") from err


@router.get("/api/chapters/{chapter_id}/update_state")
def update_state(request: Request, chapter_id: int) -> dict[str, Any] | None:
    """Lấy kết quả lần cập nhật sổ gần nhất của chương (hoặc null nếu chưa có)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        chapter = storage.get_chapter(connection, chapter_id)
        if chapter is None:
            raise _http_error(
                404,
                "Không tìm thấy chương.",
                code="er_not_found",
                params={"thing_key": "er_thing_chapter"},
            )
        return _get_latest_update_state_step(connection, chapter_id)
    finally:
        connection.close()


@router.get("/api/chapter_versions/{chapter_version_id}/ledger_changes")
def list_ledger_changes(
    request: Request,
    chapter_version_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê các dòng nhật ký đổi sổ của một phiên bản chương kèm subject_label."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        version = storage.get_chapter_version(connection, chapter_version_id)
        if version is None:
            raise _http_error(
                404,
                "Không tìm thấy phiên bản chương.",
                code="er_not_found",
                params={"thing_key": "er_thing_version"},
            )
        changes = world.list_ledger_changes(
            connection,
            chapter_version_id=chapter_version_id,
        )
        return _build_ledger_change_subject_labels(connection, changes)
    finally:
        connection.close()


@router.get("/api/chapters/{chapter_id}/ledger_changes")
def list_chapter_ledger_changes(
    request: Request,
    chapter_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi dòng nhật ký đổi sổ theo chương cho thẻ Sổ đã đổi."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return pipeline_module.list_chapter_ledger_changes(connection, chapter_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/accept_batches/{accept_batch_id}/undo")
def undo_accept_batch(
    request: Request,
    accept_batch_id: int,
) -> dict[str, Any]:
    """Hoàn tác cả lượt nhận nhiều mục Chờ duyệt."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return pipeline_module.undo_accept_batch(connection, accept_batch_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/ledger_changes/{ledger_change_id}/undo")
def undo_ledger_change(
    request: Request,
    ledger_change_id: int,
) -> dict[str, Any]:
    """Hoàn tác một dòng nhật ký đổi sổ (hoặc cặp đóng–mở)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return pipeline_module.undo_ledger_change(connection, ledger_change_id)
    except ValueError as err:
        msg = str(err)
        status_code = 404 if msg.startswith("Không tìm thấy") else 409
        raise HTTPException(status_code=status_code, detail=msg) from err
    finally:
        connection.close()


@router.get("/api/chapters/{chapter_id}/findings")
def list_findings(
    request: Request,
    chapter_id: int,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """Liệt kê phát hiện của phiên bản hiện hành của chương kèm câu trích và vị trí UTF-16."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        chapter = storage.get_chapter(connection, chapter_id)
        if chapter is None or int(chapter["deleted"]) != 0:
            raise _http_error(
                404,
                "Không tìm thấy chương.",
                code="er_not_found",
                params={"thing_key": "er_thing_chapter"},
            )
        findings = storage.list_findings(
            connection,
            chapter_id=chapter_id,
            status=status,
        )
        if not findings:
            return []
        cur_ver_id = chapter.get("current_chapter_version_id")
        content = ""
        if cur_ver_id is not None:
            ver = storage.get_chapter_version(connection, int(cur_ver_id))
            if ver is not None:
                content = str(ver.get("content") or "")
        return enrich_findings_for_view(findings, content)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/chapters/{chapter_id}/refine_view")
def get_chapter_refine_view(
    request: Request,
    chapter_id: int,
    since_refine: bool = False,
) -> dict[str, Any]:
    """Lấy dữ liệu sửa văn cho trang Kiểm tra: bản hiện hành/trước, hai số đo, cờ nút và phần so."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return build_chapter_refine_view(connection, chapter_id, since_refine=since_refine)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/findings/{finding_id}")
def update_finding_status(
    request: Request,
    finding_id: int,
    payload: Any = Body(...),
) -> dict[str, Any]:
    """Đổi trạng thái một phát hiện (open / resolved / dismissed)."""
    if not isinstance(payload, dict) or set(payload.keys()) != {"status"}:
        raise HTTPException(
            status_code=400,
            detail="Thân yêu cầu phải là JSON chỉ chứa trường 'status'.",
        )
    new_status = payload.get("status")
    if not isinstance(new_status, str) or new_status not in {"open", "resolved", "dismissed"}:
        raise HTTPException(
            status_code=400,
            detail=f"Trạng thái phát hiện không hợp lệ: '{new_status}'.",
        )

    connection = storage.open_database(request.app.state.database_path)
    try:
        return storage.update_finding_status(
            connection,
            finding_id=finding_id,
            status=new_status,
        )
    except ValueError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/chapters/{chapter_id}/proposals")
def list_proposals(request: Request, chapter_id: int) -> list[dict[str, Any]]:
    """Liệt kê mục Chờ duyệt của một chương."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return _strip_proposal_codes_for_view(
            connection, world.list_proposals(connection, chapter_id=chapter_id)
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/chapters/{chapter_id}/proposals/accept_batch")
def accept_proposal_batch(
    request: Request,
    chapter_id: int,
    payload: Any = Body(...),
) -> dict[str, Any]:
    """Nhận nhiều mục Chờ duyệt của một chương trong một giao dịch duy nhất."""
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise HTTPException(
            status_code=400,
            detail="Thân yêu cầu phải là JSON chứa mảng 'items'.",
        )
    items = payload["items"]
    connection = storage.open_database(request.app.state.database_path)
    try:
        chap_row = connection.execute(
            "SELECT id, book_id, deleted FROM chapter WHERE id = ?",
            (chapter_id,),
        ).fetchone()
        if chap_row is None or int(chap_row["deleted"]) != 0:
            raise _http_error(
                404,
                "Không tìm thấy chương.",
                code="er_not_found",
                params={"thing_key": "er_thing_chapter"},
            )
        pids = [
            int(it["proposal_id"])
            for it in items
            if isinstance(it, dict)
            and isinstance(it.get("proposal_id"), int)
            and not isinstance(it.get("proposal_id"), bool)
        ]
        if pids:
            ph = ", ".join("?" for _ in pids)
            has_char_edit = connection.execute(
                f"SELECT 1 FROM proposal WHERE id IN ({ph}) "
                "AND kind IN ('core_change', 'bond_new') LIMIT 1",
                tuple(pids),
            ).fetchone()
            if has_char_edit is not None:
                from app.api.world import _ensure_no_running_writing_run_for_book

                _ensure_no_running_writing_run_for_book(connection, int(chap_row["book_id"]))
        return world.accept_proposal_batch(connection, chapter_id=chapter_id, items=items)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/proposals/{proposal_id}/accept")
def accept_proposal(
    request: Request,
    proposal_id: int,
    accept: Any = Body(...),
) -> dict[str, Any]:
    """Nhận một mục Chờ duyệt với nội dung đã duyệt."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        prop_row = connection.execute(
            "SELECT book_id, kind FROM proposal WHERE id = ?",
            (proposal_id,),
        ).fetchone()
        if prop_row is not None:
            prop_kind = str(prop_row["kind"])
            is_character_edit_proposal = prop_kind in (
                "core_change",
                "core_draft",
                "bond_new",
            ) or (
                prop_kind == "character_new"
                and isinstance(accept, dict)
                and accept.get("merge_into_character_id") is not None
            )
            if is_character_edit_proposal:
                from app.api.world import _ensure_no_running_writing_run_for_book

                _ensure_no_running_writing_run_for_book(connection, int(prop_row["book_id"]))
        return world.accept_proposal(connection, proposal_id=proposal_id, accept=accept)
    except storage.SaveCheckpointMismatchError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/proposals/{proposal_id}/dismiss")
def dismiss_proposal(request: Request, proposal_id: int) -> dict[str, Any]:
    """Bỏ qua một mục Chờ duyệt."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.dismiss_proposal(connection, proposal_id=proposal_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


