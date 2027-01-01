"""Bộ kiểm thử cho xác thực, phiên đăng nhập, chặn đoán sai và máy chủ cục bộ."""

import logging
from pathlib import Path
import threading
import unicodedata

from fastapi.testclient import TestClient
import pytest
import uvicorn

import app.__main__ as app_entry
from app.auth import (
    LOGIN_SESSION_COOKIE_NAME,
    LoginLimiter,
    check_login_session,
    check_password,
    create_login_session,
    delete_all_login_sessions,
    delete_login_session,
    delete_other_login_sessions,
    hash_password,
    is_password_set,
    set_password,
)
import app.auth.reset_password as reset_pw_module
from app.auth.reset_password import reset_password
from app.main import create_app
from app.storage import open_database

_SAMPLE_PW = "Mật-khẩu-thử-123"
_WRONG_PW = "Mật-khẩu-sai-999"


def _make_client_with_dummy_routes(db_path: Path) -> TestClient:
    app = create_app(db_path)

    @app.get("/api/books")
    def _dummy_books():
        return []

    @app.get("/health")
    def _dummy_page():
        return {"ok": True}

    return TestClient(app)


def test_hash_and_check_password_and_corrupted_hash(tmp_path: Path):
    """1. Băm bắt đầu scrypt$, không chứa mật khẩu, hai lần khác nhau; check_password đúng/sai và chịu được chuỗi hỏng."""
    h1 = hash_password(_SAMPLE_PW)
    h2 = hash_password(_SAMPLE_PW)
    assert h1.startswith("scrypt$16384$8$1$")
    assert h2.startswith("scrypt$16384$8$1$")
    assert _SAMPLE_PW not in h1
    assert h1 != h2

    conn = open_database(tmp_path / "novelapp.db")
    assert check_password(conn, _SAMPLE_PW) is False

    set_password(conn, _SAMPLE_PW)
    assert check_password(conn, _SAMPLE_PW) is True
    assert check_password(conn, _WRONG_PW) is False

    # Ghi đè password_hash bằng chuỗi hỏng -> trả False, không ném lỗi
    conn.execute("UPDATE app_setting SET value = 'hong' WHERE key = 'password_hash'")
    conn.commit()
    assert check_password(conn, _SAMPLE_PW) is False
    conn.close()


def test_set_password_length_is_password_set_and_nfc_normalization(tmp_path: Path):
    """2. set_password < 8 ký tự -> ValueError; is_password_set trước/sau; NFD khớp NFC."""
    conn = open_database(tmp_path / "novelapp.db")
    assert is_password_set(conn) is False

    with pytest.raises(ValueError):
        set_password(conn, "Ngắn12")  # 6 ký tự

    with pytest.raises(ValueError):
        set_password(conn, "1234567")  # 7 ký tự

    # 7 ký tự tiếng Việt có dấu ở dạng NFD (dài > 8 code point ở NFD nhưng chuẩn hóa NFC chỉ 7 ký tự)
    nfd_7_chars = unicodedata.normalize("NFD", "Mậtkhẩu")
    assert len(unicodedata.normalize("NFC", nfd_7_chars)) == 7
    with pytest.raises(ValueError):
        set_password(conn, nfd_7_chars)

    assert is_password_set(conn) is False

    pw_nfd = unicodedata.normalize("NFD", "Mật khẩu tiếng Việt 123")
    pw_nfc = unicodedata.normalize("NFC", "Mật khẩu tiếng Việt 123")
    assert pw_nfd != pw_nfc

    set_password(conn, pw_nfd)
    assert is_password_set(conn) is True
    assert check_password(conn, pw_nfc) is True
    assert check_password(conn, pw_nfd) is True
    conn.close()


def test_api_setup_and_login_status_codes_and_cookie_flags(tmp_path: Path):
    """3. Chưa có mật khẩu -> login 409; setup -> 204 + cookie chuẩn; setup lần 2 -> 409; setup ngắn -> 400."""
    db_path = tmp_path / "novelapp.db"
    client = _make_client_with_dummy_routes(db_path)

    # Chưa có mật khẩu -> login trả 409
    res_login_before = client.post("/api/auth/login", json={"password": _SAMPLE_PW})
    assert res_login_before.status_code == 409

    # Mật khẩu ngắn khi DB mới -> 400
    res_short = client.post("/api/auth/setup", json={"password": "1234567"})
    assert res_short.status_code == 400

    # Setup hợp lệ -> 204 + Set-Cookie đầy đủ cờ
    res_setup = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert res_setup.status_code == 204
    set_cookie_header = res_setup.headers.get("set-cookie", "")
    set_cookie_lower = set_cookie_header.lower()
    assert LOGIN_SESSION_COOKIE_NAME in set_cookie_header
    assert "httponly" in set_cookie_lower
    assert "samesite=strict" in set_cookie_lower
    assert "max-age=2592000" in set_cookie_lower
    assert "path=/" in set_cookie_lower
    assert "secure" not in set_cookie_lower

    # Setup lần hai -> 409
    res_setup_again = client.post("/api/auth/setup", json={"password": "Mật-khẩu-khác-456"})
    assert res_setup_again.status_code == 409


def test_unauthenticated_api_blocked_and_authenticated_allowed(tmp_path: Path):
    """4. Chưa đăng nhập gọi /api/books và /api/auth/logout -> 401; sau đăng nhập -> 200; ngoài /api/ không chặn."""
    db_path = tmp_path / "novelapp.db"
    client = _make_client_with_dummy_routes(db_path)

    # Thiết lập mật khẩu rồi xóa cookie trên client để giả lập chưa đăng nhập
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    client.cookies.clear()

    expected_unauth_json = {
        "detail": "Chưa đăng nhập hoặc phiên đã hết hạn.",
        "code": "er_session_expired",
    }

    res_books_unauth = client.get("/api/books")
    assert res_books_unauth.status_code == 401
    assert res_books_unauth.json() == expected_unauth_json

    res_logout_unauth = client.post("/api/auth/logout")
    assert res_logout_unauth.status_code == 401
    assert res_logout_unauth.json() == expected_unauth_json

    # Đường dẫn ngoài /api/ không bị chặn
    res_page = client.get("/health")
    assert res_page.status_code == 200

    # Đăng nhập -> gọi lại /api/books trả 200
    res_login = client.post("/api/auth/login", json={"password": _SAMPLE_PW})
    assert res_login.status_code == 204

    res_books_auth = client.get("/api/books")
    assert res_books_auth.status_code == 200
    assert res_books_auth.json() == []


def test_session_token_in_query_url_rejected(tmp_path: Path):
    """5. Mã phiên hợp lệ gửi qua URL (?novelapp_session=<mã>) không có cookie -> 401."""
    db_path = tmp_path / "novelapp.db"
    client = _make_client_with_dummy_routes(db_path)

    res_setup = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert res_setup.status_code == 204
    raw_token = client.cookies.get(LOGIN_SESSION_COOKIE_NAME)
    assert raw_token

    client.cookies.clear()
    res = client.get(f"/api/books?{LOGIN_SESSION_COOKIE_NAME}={raw_token}")
    assert res.status_code == 401


def test_logout_deletes_session_row_and_revokes_access(tmp_path: Path):
    """6. logout -> 204, hàng login_session bị xóa, gọi lại API -> 401."""
    db_path = tmp_path / "novelapp.db"
    client = _make_client_with_dummy_routes(db_path)

    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    raw_token = client.cookies.get(LOGIN_SESSION_COOKIE_NAME)
    assert raw_token

    res_logout = client.post("/api/auth/logout")
    assert res_logout.status_code == 204

    conn = open_database(db_path)
    count = conn.execute("SELECT COUNT(*) FROM login_session").fetchone()[0]
    assert count == 0
    assert check_login_session(conn, raw_token) is False
    conn.close()

    # Kể cả cố gửi lại cookie cũ vẫn bị 401
    client.cookies.set(LOGIN_SESSION_COOKIE_NAME, raw_token)
    assert client.get("/api/books").status_code == 401


def test_expired_session_rejected(tmp_path: Path):
    """7. Phiên hết hạn (sửa expires_at về quá khứ bằng SQL) -> 401."""
    db_path = tmp_path / "novelapp.db"
    client = _make_client_with_dummy_routes(db_path)

    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    assert client.get("/api/books").status_code == 200

    conn = open_database(db_path)
    conn.execute("UPDATE login_session SET expires_at = '2000-01-01T00:00:00+07:00'")
    conn.commit()
    conn.close()

    assert client.get("/api/books").status_code == 401


def test_api_brute_force_eight_failures_locks_out(tmp_path: Path):
    """8a. Qua API: sai 7 lần đầu -> 401, lần 8 -> 429, sau đó mật khẩu đúng vẫn -> 429."""
    db_path = tmp_path / "novelapp.db"
    client = _make_client_with_dummy_routes(db_path)

    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    client.cookies.clear()

    for _ in range(7):
        res = client.post("/api/auth/login", json={"password": _WRONG_PW})
        assert res.status_code == 401

    res_8th = client.post("/api/auth/login", json={"password": _WRONG_PW})
    assert res_8th.status_code == 429

    # Kể cả mật khẩu đúng vẫn bị 429 khi đang khóa
    res_correct_while_locked = client.post("/api/auth/login", json={"password": _SAMPLE_PW})
    assert res_correct_while_locked.status_code == 429


def test_login_limiter_time_window_unlock_and_clear():
    """8b. LoginLimiter với now giả: hết 600s mở khóa; 8 lần cách nhau 90s không khóa; clear() xóa bộ đếm."""
    limiter = LoginLimiter()
    t0 = 1000.0

    for idx in range(7):
        limiter.record_failure(now=t0 + idx)
        assert limiter.is_locked(now=t0 + idx) is False

    limiter.record_failure(now=t0 + 7)
    assert limiter.is_locked(now=t0 + 7) is True
    assert limiter.is_locked(now=t0 + 7 + 599.9) is True
    # Đúng 600 giây sau thì hết khóa
    assert limiter.is_locked(now=t0 + 7 + 600.0) is False

    # 8 lần sai rải đều cách nhau 90 giây (7 * 90 = 630s > 600s) -> không bao giờ đủ 8 lần trong 10 phút
    limiter2 = LoginLimiter()
    for idx in range(8):
        now_val = 2000.0 + idx * 90.0
        limiter2.record_failure(now=now_val)
        assert limiter2.is_locked(now=now_val) is False

    # clear() xóa bộ đếm trước khi chạm 8
    limiter3 = LoginLimiter()
    for idx in range(7):
        limiter3.record_failure(now=3000.0 + idx)
    limiter3.clear()
    limiter3.record_failure(now=3010.0)
    assert limiter3.is_locked(now=3010.0) is False


def test_no_raw_password_or_token_in_db_files_or_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    """9. Không lưu thô mật khẩu và mã phiên trong file DB (-wal, -journal) hay trong bản ghi log."""
    db_path = tmp_path / "novelapp.db"
    client = _make_client_with_dummy_routes(db_path)

    with caplog.at_level(logging.DEBUG):
        res_setup = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
        assert res_setup.status_code == 204
        token_1 = client.cookies.get(LOGIN_SESSION_COOKIE_NAME)
        assert token_1

        client.cookies.clear()
        res_bad = client.post("/api/auth/login", json={"password": _WRONG_PW})
        assert res_bad.status_code == 401

        res_login = client.post("/api/auth/login", json={"password": _SAMPLE_PW})
        assert res_login.status_code == 204
        token_2 = client.cookies.get(LOGIN_SESSION_COOKIE_NAME)
        assert token_2

    pw_bytes = _SAMPLE_PW.encode("utf-8")
    wrong_pw_bytes = _WRONG_PW.encode("utf-8")
    t1_bytes = token_1.encode("utf-8")
    t2_bytes = token_2.encode("utf-8")

    for suffix in ("", "-wal", "-journal"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            raw_bytes = candidate.read_bytes()
            assert pw_bytes not in raw_bytes
            assert wrong_pw_bytes not in raw_bytes
            assert t1_bytes not in raw_bytes
            assert t2_bytes not in raw_bytes

    for record in caplog.records:
        msg = record.getMessage()
        assert _SAMPLE_PW not in msg
        assert _WRONG_PW not in msg


def test_reset_password_updates_password_and_clears_all_sessions(tmp_path: Path):
    """10a. reset_password đổi mật khẩu mới, vô hiệu mật khẩu cũ, xóa mọi phiên; mật khẩu ngắn -> ValueError."""
    db_path = tmp_path / "novelapp.db"
    conn = open_database(db_path)

    set_password(conn, _SAMPLE_PW)
    t1 = create_login_session(conn)
    t2 = create_login_session(conn)
    assert check_login_session(conn, t1) is True
    assert check_login_session(conn, t2) is True

    with pytest.raises(ValueError):
        reset_password(conn, "Ngắn123")

    new_pw = "Mật-khẩu-mới-456"
    reset_password(conn, new_pw)

    assert check_password(conn, _SAMPLE_PW) is False
    assert check_password(conn, new_pw) is True
    assert check_login_session(conn, t1) is False
    assert check_login_session(conn, t2) is False
    assert conn.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 0
    conn.close()


def test_reset_password_cli_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """10b. CLI reset_password.main(): nhập 2 lần lệch -> mã 1; quá ngắn -> mã 1; khớp và đủ dài -> mã 0."""
    db_path = tmp_path / "novelapp.db"
    monkeypatch.setattr(reset_pw_module, "open_database", lambda: open_database(db_path))

    # Hai lần nhập khác nhau -> mã thoát 1
    answers = iter(["Mật-khẩu-mới-123", "Mật-khẩu-khác-123"])
    monkeypatch.setattr(reset_pw_module.getpass, "getpass", lambda prompt="": next(answers))
    with pytest.raises(SystemExit) as exc_mismatch:
        reset_pw_module.main()
    assert exc_mismatch.value.code == 1

    # Quá ngắn -> mã thoát 1
    answers_short = iter(["1234567", "1234567"])
    monkeypatch.setattr(reset_pw_module.getpass, "getpass", lambda prompt="": next(answers_short))
    with pytest.raises(SystemExit) as exc_short:
        reset_pw_module.main()
    assert exc_short.value.code == 1

    # Hợp lệ -> mã thoát 0, in đúng thông báo
    answers_ok = iter(["Mật-khẩu-mới-123", "Mật-khẩu-mới-123"])
    monkeypatch.setattr(reset_pw_module.getpass, "getpass", lambda prompt="": next(answers_ok))
    with pytest.raises(SystemExit) as exc_ok:
        reset_pw_module.main()
    assert exc_ok.value.code == 0
    captured = capsys.readouterr()
    assert "Đã đặt lại mật khẩu. Mọi phiên đăng nhập cũ đã bị xóa." in captured.out


def test_server_binds_only_to_localhost(monkeypatch: pytest.MonkeyPatch):
    """11. app.__main__.main() chỉ nghe 127.0.0.1:8899."""
    called: dict[str, object] = {}

    def _fake_run(app_obj, *, host: str, port: int, **kwargs):
        called["app"] = app_obj
        called["host"] = host
        called["port"] = port

    monkeypatch.setattr(uvicorn, "run", _fake_run)
    app_entry.main()

    assert app_entry.SERVER_HOST == "127.0.0.1"
    assert app_entry.SERVER_PORT == 8899
    assert called["host"] == "127.0.0.1"
    assert called["port"] == 8899


def test_no_cors_headers_on_evil_origin(tmp_path: Path):
    """12. Không bật CORS: yêu cầu có Origin lạ không nhận header access-control-allow-origin."""
    db_path = tmp_path / "novelapp.db"
    client = _make_client_with_dummy_routes(db_path)

    res = client.post(
        "/api/auth/login",
        json={"password": _SAMPLE_PW},
        headers={"Origin": "http://evil.example"},
    )
    assert "access-control-allow-origin" not in {k.lower() for k in res.headers.keys()}


def test_session_helper_edge_cases(tmp_path: Path):
    """13. Các ca biên của hàm phiên: token rỗng/None, delete_login_session và delete_all_login_sessions."""
    conn = open_database(tmp_path / "novelapp.db")
    assert check_login_session(conn, None) is False
    assert check_login_session(conn, "") is False
    assert check_login_session(conn, "khong-ton-tai") is False

    # Xóa mã không tồn tại hoặc rỗng không gây lỗi
    delete_login_session(conn, None)
    delete_login_session(conn, "")
    delete_login_session(conn, "khong-ton-tai")

    t1 = create_login_session(conn)
    t2 = create_login_session(conn)
    delete_all_login_sessions(conn)
    assert check_login_session(conn, t1) is False
    assert check_login_session(conn, t2) is False
    conn.close()


def test_delete_other_login_sessions_keeps_current_and_deletes_others(tmp_path: Path):
    """5.2.1: delete_other_login_sessions giữ lại phiên đang dùng và xóa mọi phiên khác."""
    conn = open_database(tmp_path / "novelapp.db")
    t1 = create_login_session(conn)
    t2 = create_login_session(conn)
    t3 = create_login_session(conn)

    delete_other_login_sessions(conn, t1)
    assert check_login_session(conn, t1) is True
    assert check_login_session(conn, t2) is False
    assert check_login_session(conn, t3) is False
    conn.close()


def test_login_limiter_thread_safety_eight_threads():
    """5.4.2: 8 luồng cùng gọi record_failure một lần -> sau đó is_locked() là True."""
    limiter = LoginLimiter()
    barrier = threading.Barrier(8)

    def _worker() -> None:
        barrier.wait()
        limiter.record_failure()

    threads = [threading.Thread(target=_worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert limiter.is_locked() is True

