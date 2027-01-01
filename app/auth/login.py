"""Quản lý mật khẩu, phiên đăng nhập và bộ chặn đoán sai mật khẩu."""

from datetime import datetime, timedelta
import hashlib
import hmac
import math
import secrets
import sqlite3
import threading
import time
import unicodedata

LOGIN_SESSION_COOKIE_NAME = "novelapp_session"

_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SALT_BYTES = 16
_MIN_PASSWORD_LENGTH = 8
_PASSWORD_HASH_KEY = "password_hash"
_SESSION_TTL_DAYS = 30
_LIMITER_WINDOW_SECONDS = 600.0
_LIMITER_LOCK_SECONDS = 600.0
_LIMITER_MAX_FAILURES = 8


def hash_password(password: str) -> str:
    """Băm mật khẩu bằng hashlib.scrypt kèm muối ngẫu nhiên 16 byte."""
    normalized = unicodedata.normalize("NFC", password)
    salt = secrets.token_bytes(_SALT_BYTES)
    derived = hashlib.scrypt(
        normalized.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${derived.hex()}"


def _verify_password(password: str, password_hash: str) -> bool:
    """So mật khẩu với chuỗi băm scrypt đã lưu (hàm nội bộ)."""
    if not isinstance(password, str) or not isinstance(password_hash, str):
        return False
    parts = password_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n_val = int(parts[1])
        r_val = int(parts[2])
        p_val = int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected_dk = bytes.fromhex(parts[5])
        if n_val <= 1 or r_val <= 0 or p_val <= 0 or not salt or not expected_dk:
            return False
        normalized = unicodedata.normalize("NFC", password)
        actual_dk = hashlib.scrypt(
            normalized.encode("utf-8"),
            salt=salt,
            n=n_val,
            r=r_val,
            p=p_val,
            dklen=len(expected_dk),
        )
        return hmac.compare_digest(actual_dk, expected_dk)
    except Exception:
        return False


def is_password_set(connection: sqlite3.Connection) -> bool:
    """Kiểm tra xem ứng dụng đã được thiết lập mật khẩu hay chưa."""
    row = connection.execute(
        "SELECT value FROM app_setting WHERE key = ?",
        (_PASSWORD_HASH_KEY,),
    ).fetchone()
    return bool(row and row[0])


def set_password(connection: sqlite3.Connection, password: str) -> None:
    """Đặt hoặc cập nhật mật khẩu (tối thiểu 8 ký tự sau chuẩn hóa NFC)."""
    if not isinstance(password, str):
        raise ValueError("Mật khẩu không hợp lệ.")
    normalized = unicodedata.normalize("NFC", password)
    if len(normalized) < _MIN_PASSWORD_LENGTH:
        from app.api import _tag_error

        raise _tag_error(ValueError("Mật khẩu phải có ít nhất 8 ký tự."), "dn_pw_short")
    pw_hash = hash_password(normalized)
    connection.execute(
        "INSERT INTO app_setting (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (_PASSWORD_HASH_KEY, pw_hash),
    )
    connection.commit()


def check_password(connection: sqlite3.Connection, password: str) -> bool:
    """Kiểm tra mật khẩu người dùng nhập với bản băm trong cơ sở dữ liệu."""
    if not isinstance(password, str):
        return False
    row = connection.execute(
        "SELECT value FROM app_setting WHERE key = ?",
        (_PASSWORD_HASH_KEY,),
    ).fetchone()
    if not row or not row[0]:
        return False
    normalized = unicodedata.normalize("NFC", password)
    return _verify_password(normalized, row[0])


def _hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_login_session(connection: sqlite3.Connection) -> str:
    """Tạo phiên đăng nhập mới có hạn 30 ngày, chỉ lưu mã băm vào DB và trả mã thô."""
    token = secrets.token_urlsafe(32)
    token_hash = _hash_session_token(token)
    now_dt = datetime.now().astimezone()
    created_at = now_dt.isoformat(timespec="seconds")
    expires_at = (now_dt + timedelta(days=_SESSION_TTL_DAYS)).isoformat(timespec="seconds")
    connection.execute(
        "INSERT INTO login_session (token_hash, created_at, expires_at) VALUES (?, ?, ?)",
        (token_hash, created_at, expires_at),
    )
    connection.commit()
    return token


def check_login_session(connection: sqlite3.Connection, token: str | None) -> bool:
    """Kiểm tra mã phiên đăng nhập còn tồn tại và chưa hết hạn."""
    if not token or not isinstance(token, str):
        return False
    token_hash = _hash_session_token(token)
    row = connection.execute(
        "SELECT expires_at FROM login_session WHERE token_hash = ?",
        (token_hash,),
    ).fetchone()
    if not row or not row[0]:
        return False
    try:
        expires_dt = datetime.fromisoformat(row[0])
    except ValueError:
        return False
    now_dt = datetime.now().astimezone()
    if expires_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=None)
    return now_dt < expires_dt


def delete_login_session(connection: sqlite3.Connection, token: str | None) -> None:
    """Xóa phiên đăng nhập ứng với mã phiên đã cho."""
    if not token or not isinstance(token, str):
        return
    token_hash = _hash_session_token(token)
    connection.execute(
        "DELETE FROM login_session WHERE token_hash = ?",
        (token_hash,),
    )
    connection.commit()


def delete_all_login_sessions(connection: sqlite3.Connection) -> None:
    """Xóa toàn bộ các phiên đăng nhập hiện có."""
    connection.execute("DELETE FROM login_session")
    connection.commit()


def delete_other_login_sessions(connection: sqlite3.Connection, token: str | None) -> None:
    """Xóa mọi phiên đăng nhập trừ phiên ứng với mã phiên đang dùng."""
    if not token or not isinstance(token, str):
        delete_all_login_sessions(connection)
        return
    token_hash = _hash_session_token(token)
    connection.execute(
        "DELETE FROM login_session WHERE token_hash != ?",
        (token_hash,),
    )
    connection.commit()


class LoginLimiter:
    """Bộ đếm chặn đoán sai mật khẩu: sai 8 lần trong 10 phút thì khóa 10 phút."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failure_times: list[float] = []
        self._locked_until: float | None = None
        self._locked_until_wall: datetime | None = None

    def _current_time(self, now: float | None) -> float:
        return time.monotonic() if now is None else float(now)

    def _get_lock_info(self, now: float | None = None) -> tuple[bool, str | None, int]:
        """Trả về (đang_khóa, thời_điểm_mở_ISO, số_phút_còn_lại)."""
        with self._lock:
            current = self._current_time(now)
            if self._locked_until is not None:
                if current < self._locked_until:
                    remaining_s = max(0.0, self._locked_until - current)
                    remaining_m = max(1, math.ceil(remaining_s / 60.0))
                    wall = self._locked_until_wall
                    if wall is None:
                        wall = datetime.now().astimezone() + timedelta(seconds=remaining_s)
                    return True, wall.isoformat(timespec="seconds"), remaining_m
                self._locked_until = None
                self._locked_until_wall = None
            return False, None, 0

    def is_locked(self, now: float | None = None) -> bool:
        """Kiểm tra hiện tại có đang trong thời gian khóa đăng nhập hay không."""
        with self._lock:
            current = self._current_time(now)
            if self._locked_until is not None:
                if current < self._locked_until:
                    return True
                self._locked_until = None
                self._locked_until_wall = None
            return False

    def record_failure(self, now: float | None = None) -> None:
        """Ghi nhận một lần nhập sai mật khẩu và kích hoạt khóa nếu đủ 8 lần trong 10 phút."""
        with self._lock:
            current = self._current_time(now)
            cutoff = current - _LIMITER_WINDOW_SECONDS
            self._failure_times = [t for t in self._failure_times if t > cutoff]
            self._failure_times.append(current)
            if len(self._failure_times) >= _LIMITER_MAX_FAILURES:
                self._locked_until = current + _LIMITER_LOCK_SECONDS
                self._locked_until_wall = datetime.now().astimezone() + timedelta(
                    seconds=_LIMITER_LOCK_SECONDS
                )
                self._failure_times.clear()

    def clear(self) -> None:
        """Xóa bộ đếm sai và trạng thái khóa sau khi đăng nhập thành công."""
        with self._lock:
            self._failure_times.clear()
            self._locked_until = None
            self._locked_until_wall = None
