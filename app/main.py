"""Khởi tạo ứng dụng web FastAPI và middleware kiểm tra phiên đăng nhập."""

from pathlib import Path
import threading

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.ai_gateway import is_call_log_enabled, start_call_log_session
from app.api import _extract_error_extra, _extract_error_meta
from app.api.about import router as about_router
from app.api.auth import router as auth_router
from app.api.backups import router as backups_router
from app.api.book_setup import router as book_setup_router
from app.api.books import router as books_router
from app.api.chapters import router as chapters_router
from app.api.context_pack import router as context_pack_router
from app.api.pipeline import router as pipeline_router
from app.api.preset import router as preset_router
from app.api.providers import router as providers_router
from app.api.shelf import router as shelf_router
from app.api.style_rules import router as style_rules_router
from app.api.world import router as world_router
from app.auth import LOGIN_SESSION_COOKIE_NAME, LoginLimiter, check_login_session
from app.config import ConfigError, ConfigMissingError, load_config
from app.pipeline import recover_writing_runs
from app.storage import open_database

_PUBLIC_API_PATHS = {"/api/auth/setup", "/api/auth/login", "/api/auth/status"}
_WEB_DIR = Path(__file__).resolve().parent.parent / "web"
_STATIC_SUBDIRS = ("css", "js", "fonts")


def create_app(
    database_path: Path | str | None = None,
    config_path: Path | str | None = None,
) -> FastAPI:
    """Tạo đối tượng FastAPI, gắn bộ chặn đoán sai, middleware xác thực và các router."""
    app = FastAPI()
    app.state.database_path = database_path
    app.state.config_path = config_path
    app.state.ai_transport = None
    app.state.login_limiter = LoginLimiter()
    app.state._book_request_keys = {}
    app.state._book_request_keys_lock = threading.Lock()
    app.state._book_request_key_locks = {}

    recovery_conn = open_database(database_path)
    try:
        recover_writing_runs(recovery_conn)
    finally:
        recovery_conn.close()

    log_enabled = True
    try:
        cfg = load_config(config_path)
        log_enabled = is_call_log_enabled(cfg)
    except (ConfigMissingError, ConfigError):
        log_enabled = True
    start_call_log_session(enabled=log_enabled)

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(request: Request, exc: StarletteHTTPException):
        code, params, error_kind = _extract_error_meta(exc)
        extra = _extract_error_extra(exc)
        if isinstance(exc.detail, dict):
            content: dict[str, object] = {"detail": exc.detail}
            if code and "code" not in exc.detail:
                content["code"] = code
            if params:
                content["params"] = params
            if error_kind:
                content["error_kind"] = error_kind
            if extra:
                for ek, ev in extra.items():
                    if ek not in content:
                        content[ek] = ev
            return JSONResponse(
                status_code=exc.status_code,
                content=content,
                headers=exc.headers,
            )

        resolved_code = code
        if not resolved_code:
            if exc.status_code == 400:
                resolved_code = "er_internal_request"
            elif exc.status_code == 401:
                resolved_code = "er_session_expired"
            elif exc.status_code >= 500:
                resolved_code = "er_unknown"

        body: dict[str, object] = {"detail": exc.detail}
        if resolved_code:
            body["code"] = resolved_code
        if params:
            body["params"] = params
        if error_kind:
            body["error_kind"] = error_kind
        if extra:
            for ek, ev in extra.items():
                if ek not in body:
                    body[ek] = ev
        return JSONResponse(
            status_code=exc.status_code,
            content=body,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_exception(
        request: Request, exc: RequestValidationError
    ):
        return JSONResponse(
            status_code=422,
            content={
                "detail": jsonable_encoder(exc.errors()),
                "code": "er_unknown",
            },
        )

    @app.exception_handler(Exception)
    async def _handle_unhandled_exception(request: Request, exc: Exception):
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Lỗi máy chủ nội bộ.",
                "code": "er_unknown",
            },
        )

    @app.middleware("http")
    async def _require_session_middleware(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/") and path not in _PUBLIC_API_PATHS:
            token = request.cookies.get(LOGIN_SESSION_COOKIE_NAME)
            connection = open_database(app.state.database_path)
            try:
                is_valid = check_login_session(connection, token)
            finally:
                connection.close()
            if not is_valid:
                return JSONResponse(
                    status_code=401,
                    content={
                        "detail": "Chưa đăng nhập hoặc phiên đã hết hạn.",
                        "code": "er_session_expired",
                    },
                )
        return await call_next(request)

    app.include_router(auth_router)
    app.include_router(books_router)
    app.include_router(book_setup_router)
    app.include_router(shelf_router)
    app.include_router(chapters_router)
    app.include_router(providers_router)
    app.include_router(backups_router)
    app.include_router(about_router)
    app.include_router(world_router)
    app.include_router(context_pack_router)
    app.include_router(preset_router)
    app.include_router(style_rules_router)
    app.include_router(pipeline_router)

    index_path = _WEB_DIR / "index.html"
    if index_path.exists():
        @app.get("/", include_in_schema=False)
        def _serve_index() -> FileResponse:
            # Trình duyệt luôn hỏi lại bản mới; CSS, JS vẫn được cất vì địa chỉ có ?v= riêng.
            return FileResponse(index_path, headers={"Cache-Control": "no-cache"})

        for subdir_name in _STATIC_SUBDIRS:
            subdir_path = _WEB_DIR / subdir_name
            if subdir_path.exists():
                app.mount(
                    f"/{subdir_name}",
                    StaticFiles(directory=str(subdir_path)),
                    name=f"web_{subdir_name}",
                )

    return app
