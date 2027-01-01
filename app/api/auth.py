"""Router xác thực cho các đường dẫn /api/auth/setup, /api/auth/login, /api/auth/logout, /api/auth/status, /api/auth/change_password."""

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request, Response

from app.api import _http_error

from app.auth import (
    LOGIN_SESSION_COOKIE_NAME,
    LoginLimiter,
    check_login_session,
    check_password,
    create_login_session,
    delete_login_session,
    delete_other_login_sessions,
    is_password_set,
    set_password,
)
from app.storage import open_database

router = APIRouter()

_COOKIE_MAX_AGE = 30 * 24 * 3600


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        LOGIN_SESSION_COOKIE_NAME,
        token,
        httponly=True,
        samesite="strict",
        max_age=_COOKIE_MAX_AGE,
        path="/",
    )


@router.post("/api/auth/setup", status_code=204)
def setup(request: Request, password: str = Body(embed=True)) -> Response:
    """Thiết lập mật khẩu lần đầu và tạo phiên đăng nhập."""
    connection = open_database(request.app.state.database_path)
    try:
        if is_password_set(connection):
            raise _http_error(
                409,
                "Mật khẩu đã được thiết lập trước đó.",
                code="dn_already_set",
            )
        try:
            set_password(connection, password)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        token = create_login_session(connection)
    finally:
        connection.close()

    response = Response(status_code=204)
    _set_session_cookie(response, token)
    return response


@router.post("/api/auth/login", status_code=204)
def login(request: Request, password: str = Body(embed=True)) -> Response:
    """Đăng nhập bằng mật khẩu, kiểm tra giới hạn đoán sai và đặt cookie phiên."""
    limiter: LoginLimiter = request.app.state.login_limiter
    is_locked, locked_until, remaining_m = limiter._get_lock_info()
    if is_locked:
        raise _http_error(
            429,
            "Nhập sai mật khẩu quá nhiều lần. Vui lòng thử lại sau 10 phút.",
            code="dn_locked",
            params={"m": remaining_m},
            extra={"locked_until": locked_until},
        )

    connection = open_database(request.app.state.database_path)
    try:
        if not is_password_set(connection):
            raise _http_error(
                409,
                "Chưa thiết lập mật khẩu lần đầu.",
                code="dn_not_set",
            )
        if not check_password(connection, password):
            limiter.record_failure()
            is_locked_now, locked_until_now, remaining_m_now = limiter._get_lock_info()
            if is_locked_now:
                raise _http_error(
                    429,
                    "Nhập sai mật khẩu quá nhiều lần. Vui lòng thử lại sau 10 phút.",
                    code="dn_locked",
                    params={"m": remaining_m_now},
                    extra={"locked_until": locked_until_now},
                )
            raise _http_error(
                401,
                "Mật khẩu không đúng.",
                code="dn_wrong",
            )
        limiter.clear()
        token = create_login_session(connection)
    finally:
        connection.close()

    response = Response(status_code=204)
    _set_session_cookie(response, token)
    return response


@router.post("/api/auth/logout", status_code=204)
def logout(request: Request) -> Response:
    """Đăng xuất, xóa phiên trong cơ sở dữ liệu và xóa cookie phiên."""
    token = request.cookies.get(LOGIN_SESSION_COOKIE_NAME)
    connection = open_database(request.app.state.database_path)
    try:
        delete_login_session(connection, token)
    finally:
        connection.close()

    response = Response(status_code=204)
    response.delete_cookie(
        LOGIN_SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="strict",
    )
    return response


@router.get("/api/auth/status")
def status(request: Request) -> dict[str, Any]:
    """Trả về trạng thái đã đặt mật khẩu và đã đăng nhập hay chưa."""
    token = request.cookies.get(LOGIN_SESSION_COOKIE_NAME)
    connection = open_database(request.app.state.database_path)
    try:
        password_set = is_password_set(connection)
        logged_in = check_login_session(connection, token) if password_set else False
    finally:
        connection.close()
    return {"password_set": password_set, "logged_in": logged_in}


@router.post("/api/auth/change_password", status_code=204)
def change_password(
    request: Request,
    old_password: str = Body(embed=True),
    new_password: str = Body(embed=True),
) -> Response:
    """Đổi mật khẩu khi đang đăng nhập và xóa các phiên đăng nhập khác."""
    limiter: LoginLimiter = request.app.state.login_limiter
    is_locked, locked_until, remaining_m = limiter._get_lock_info()
    if is_locked:
        raise _http_error(
            429,
            "Nhập sai mật khẩu quá nhiều lần. Vui lòng thử lại sau 10 phút.",
            code="dn_locked",
            params={"m": remaining_m},
            extra={"locked_until": locked_until},
        )

    token = request.cookies.get(LOGIN_SESSION_COOKIE_NAME)
    connection = open_database(request.app.state.database_path)
    try:
        if not check_password(connection, old_password):
            limiter.record_failure()
            is_locked_now, locked_until_now, remaining_m_now = limiter._get_lock_info()
            if is_locked_now:
                raise _http_error(
                    429,
                    "Nhập sai mật khẩu quá nhiều lần. Vui lòng thử lại sau 10 phút.",
                    code="dn_locked",
                    params={"m": remaining_m_now},
                    extra={"locked_until": locked_until_now},
                )
            raise _http_error(
                401,
                "Mật khẩu cũ không đúng.",
                code="cd_pw_old_wrong",
            )
        try:
            set_password(connection, new_password)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        delete_other_login_sessions(connection, token)
        limiter.clear()
    finally:
        connection.close()

    return Response(status_code=204)

