"""Các bộ định tuyến HTTP API của ứng dụng NovelApp-VN và tiện ích nội bộ gắn mã lỗi."""

from typing import Any, TypeVar

from fastapi import HTTPException

_ExcT = TypeVar("_ExcT", bound=BaseException)


def _tag_error(
    err: _ExcT,
    code: str,
    params: dict[str, Any] | None = None,
    *,
    error_kind: str | None = None,
) -> _ExcT:
    """Gắn mã lỗi giao diện (và tham số nếu có) lên đối tượng ngoại lệ mà không đổi detail."""
    setattr(err, "_error_code", code)
    if params is not None:
        setattr(err, "_error_params", dict(params))
    if error_kind is not None:
        setattr(err, "_error_kind", error_kind)
    return err


def _http_error(
    status_code: int,
    detail: Any,
    code: str | None = None,
    *,
    params: dict[str, Any] | None = None,
    error_kind: str | None = None,
    extra: dict[str, Any] | None = None,
) -> HTTPException:
    """Tạo HTTPException giữ nguyên detail cũ kèm mã lỗi ổn định cho tầng giao diện."""
    err = HTTPException(status_code=status_code, detail=detail)
    if code is not None:
        setattr(err, "_error_code", code)
    if params is not None:
        setattr(err, "_error_params", dict(params))
    if error_kind is not None:
        setattr(err, "_error_kind", error_kind)
    if extra is not None:
        setattr(err, "_error_extra", dict(extra))
    return err


def _extract_error_extra(exc: BaseException) -> dict[str, Any] | None:
    """Lấy các trường phụ gắn trên chuỗi ngoại lệ (ví dụ locked_until)."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        raw_extra = getattr(cur, "_error_extra", None)
        if isinstance(raw_extra, dict) and raw_extra:
            return dict(raw_extra)
        cur = cur.__cause__ if cur.__cause__ is not None else cur.__context__
    return None


def _extract_error_meta(
    exc: BaseException,
) -> tuple[str | None, dict[str, Any] | None, str | None]:
    """Lấy mã lỗi, tham số và loại lỗi AI từ ngoại lệ hoặc chuỗi nguyên nhân trực tiếp."""
    code: str | None = None
    params: dict[str, Any] | None = None
    error_kind: str | None = None

    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if code is None:
            raw_code = getattr(cur, "_error_code", None)
            if isinstance(raw_code, str) and raw_code:
                code = raw_code
        if params is None:
            raw_params = getattr(cur, "_error_params", None)
            if isinstance(raw_params, dict):
                params = dict(raw_params)
        if error_kind is None:
            raw_kind = getattr(cur, "_error_kind", None)
            if not raw_kind:
                raw_kind = getattr(cur, "error_kind", None)
            if isinstance(raw_kind, str) and raw_kind:
                error_kind = raw_kind
        nxt = cur.__cause__ if cur.__cause__ is not None else cur.__context__
        cur = nxt

    return code, params, error_kind


def _ai_action_502(
    err: BaseException,
    *,
    task: str,
    detail: str | None = None,
    code_override: str | None = None,
    params_override: dict[str, Any] | None = None,
) -> HTTPException:
    """Tạo HTTP 502 cho việc gọi AI lẻ, giữ nguyên mã riêng nếu ngoại lệ đã gắn sẵn."""
    text = detail if detail is not None else str(err)
    code, params, error_kind = _extract_error_meta(err)
    if code_override is not None:
        final_code = code_override
        final_params = dict(params_override) if params_override is not None else (params or {"task": task})
    elif code is not None:
        final_code = code
        final_params = params
    else:
        final_code = "er_ai_action"
        final_params = {"task": task}
    return _http_error(
        502,
        text,
        code=final_code,
        params=final_params,
        error_kind=error_kind,
    )
