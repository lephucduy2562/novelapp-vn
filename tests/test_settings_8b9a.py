"""Kiểm thử X1 (GD8b-NV09a): API nhà cung cấp, model, danh sách model, thử kết nối, used_by và token_usage."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import tomllib
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app import ai_gateway
from app import config as app_config
from app import main as app_main
from app import preset as preset_module
from app import storage


def _make_client(
    tmp_path: Path,
    transport: httpx.BaseTransport | None = None,
    config_text: str | None = None,
) -> tuple[TestClient, Path, Path]:
    db_path = tmp_path / "test.db"
    cfg_path = tmp_path / "config.toml"
    if config_text is not None:
        cfg_path.write_text(config_text, encoding="utf-8")
    app = app_main.create_app(
        database_path=db_path,
        config_path=cfg_path,
    )
    app.state.ai_transport = transport
    client = TestClient(app)
    res = client.post("/api/auth/setup", json={"password": "mat-khau-thu-123"})
    assert res.status_code in (200, 204)
    return client, db_path, cfg_path


def _base_config_toml(secret: str = "FAKE-KEY-SECRET-9876", extra: str = "") -> str:
    return (
        "[connection]\n"
        "first_token_timeout_s = 120\n"
        "stream_gap_timeout_s = 60\n"
        "retry_count = 1\n\n"
        "[defaults]\n"
        'chat_model = "model-a"\n'
        'embedding_model = "embed-m"\n\n'
        "[defaults.role_models]\n"
        'draft = "model-b"\n\n'
        "[logging]\n"
        "ai_call_log_enabled = false\n\n"
        "[[provider]]\n"
        'name = "prov_a"\n'
        'kind = "openai_compatible"\n'
        'base_url = "https://a.example.test/v1"\n'
        f'api_key = "{secret}"\n\n'
        "[[model]]\n"
        'name = "model-a"\n'
        'provider = "prov_a"\n'
        "max_output_tokens = 8192\n"
        "context_window_tokens = 65536\n\n"
        "[[model]]\n"
        'name = "model-b"\n'
        'provider = "prov_a"\n'
        "max_output_tokens = 16384\n\n"
        "[[model]]\n"
        'name = "embed-m"\n'
        'provider = "prov_a"\n'
        "max_output_tokens = 1024\n"
        f"{extra}"
    )


def test_providers_models_crud_errors_and_preserve_config(tmp_path: Path) -> None:
    secret_a = "FAKE-ALPHA-KEY-1111"
    secret_b = "FAKE-BETA-KEY-2222"
    client, _db, cfg_path = _make_client(tmp_path, config_text=_base_config_toml(secret_a))

    # Chưa có file cấu hình thì GET vẫn trả {"configured": False}
    empty_app = app_main.create_app(
        database_path=tmp_path / "empty.db",
        config_path=tmp_path / "missing_config.toml",
    )
    empty_client = TestClient(empty_app)
    empty_client.post("/api/auth/setup", json={"password": "mat-khau-thu-123"})
    r_empty = empty_client.get("/api/providers")
    assert r_empty.status_code == 200
    assert r_empty.json() == {"configured": False}

    # GET đầy đủ trường cũ + mới, tuyệt đối không trả khóa
    r_get = client.get("/api/providers")
    assert r_get.status_code == 200
    data = r_get.json()
    assert data["configured"] is True
    assert secret_a not in json.dumps(data)
    assert "providers" in data and "models" in data
    assert data["providers"][0]["api_key_hint"].endswith("1111")

    # Thêm nhà cung cấp mới: kiểm lỗi tên, URL, trùng
    assert client.post("/api/providers", json={"name": "Bad Name", "base_url": "https://x.test", "api_key": secret_b}).json()["code"] == "cd_provider_name_invalid"
    assert client.post("/api/providers", json={"name": "prov_b", "base_url": "ftp://x.test", "api_key": secret_b}).json()["code"] == "cd_url_invalid"
    r_dup = client.post("/api/providers", json={"name": "prov_a", "base_url": "https://x.test", "api_key": secret_b})
    assert r_dup.status_code == 409 and r_dup.json()["code"] == "cd_provider_dup"

    r_add = client.post("/api/providers", json={"name": "prov_b", "base_url": "https://b.example.test/v1", "api_key": secret_b})
    assert r_add.status_code == 200
    assert secret_b not in r_add.text
    assert any(p["name"] == "prov_b" for p in r_add.json()["providers"])

    # Sửa nhà cung cấp: để trống api_key giữ khóa cũ; đổi tên thì model đổi theo
    r_add_mb = client.post("/api/models", json={"name": "model-c", "provider": "prov_b", "max_output_tokens": 4096})
    assert r_add_mb.status_code == 200
    r_edit_p = client.put("/api/providers/prov_b", json={"base_url": "https://b2.example.test/v1", "api_key": "", "new_name": "prov_b2"})
    assert r_edit_p.status_code == 200
    raw_cfg = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    pb2 = next(p for p in raw_cfg["provider"] if p["name"] == "prov_b2")
    assert pb2["api_key"] == secret_b
    assert pb2["base_url"] == "https://b2.example.test/v1"
    mc = next(m for m in raw_cfg["model"] if m["name"] == "model-c")
    assert mc["provider"] == "prov_b2"

    # Không bỏ được nhà cung cấp đang có model dùng
    r_del_busy = client.delete("/api/providers/prov_b2")
    assert r_del_busy.status_code == 409
    assert r_del_busy.json()["code"] == "cd_provider_in_use"
    assert r_del_busy.json()["params"]["k"] == 1

    # Model: trùng, phạm vi max_output_tokens, sửa chỉ đổi provider/max_output_tokens (giữ context_window_tokens)
    assert client.post("/api/models", json={"name": "", "provider": "prov_a", "max_output_tokens": 1024}).json()["code"] == "cd_model_name_empty"
    assert client.post("/api/models", json={"name": "model-x", "provider": "prov_a", "max_output_tokens": 100}).json()["code"] == "cd_max_tokens_range"
    assert client.post("/api/models", json={"name": "model-x", "provider": "prov_a", "max_output_tokens": 99999}).json()["code"] == "cd_max_tokens_range"
    r_mdup = client.post("/api/models", json={"name": "model-a", "provider": "prov_a", "max_output_tokens": 4096})
    assert r_mdup.status_code == 409 and r_mdup.json()["code"] == "cd_model_dup"

    r_edit_ma = client.put("/api/models", json={"name": "model-a", "provider": "prov_a", "max_output_tokens": 12000})
    assert r_edit_ma.status_code == 200
    raw_cfg = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    ma = next(m for m in raw_cfg["model"] if m["name"] == "model-a")
    assert ma["context_window_tokens"] == 65536
    assert ma["max_output_tokens"] == 12000
    # Giữ nguyên các mục khác trong file
    assert raw_cfg["logging"]["ai_call_log_enabled"] is False
    assert raw_cfg["defaults"]["embedding_model"] == "embed-m"
    assert raw_cfg["defaults"]["role_models"]["draft"] == "model-b"

    # Không bỏ được model mặc định, embedding_model, hoặc model trong defaults.role_models
    assert client.delete("/api/models", params={"name": "model-a"}).json()["code"] == "cd_model_in_use"
    assert client.delete("/api/models", params={"name": "embed-m"}).json()["code"] == "cd_model_in_use"
    assert client.delete("/api/models", params={"name": "model-b"}).json()["code"] == "cd_model_in_use"

    # Đổi mặc định, rồi bỏ model-c và bỏ prov_b2
    r_def = client.put("/api/models/default", json={"name": "model-c"})
    assert r_def.status_code == 200 and r_def.json()["chat_model"] == "model-c"
    assert client.put("/api/models/default", json={"name": "model-a"}).status_code == 200
    assert client.delete("/api/models", params={"name": "model-c"}).status_code == 200
    assert client.delete("/api/providers/prov_b2").status_code == 200

    # PUT /api/providers cũ vẫn chạy bình thường
    r_legacy = client.put(
        "/api/providers",
        json={
            "name": "prov_a",
            "base_url": "https://a.example.test/v1",
            "api_key": "",
            "chat_model": "model-a",
            "max_output_tokens": 8192,
        },
    )
    assert r_legacy.status_code == 200
    assert r_legacy.json()["chat_model"] == "model-a"
    assert secret_a not in r_legacy.text

    # File cũ có max_output_tokens ngoài 256..65536 vẫn đọc được
    old_cfg_path = tmp_path / "old_config.toml"
    old_cfg_path.write_text(
        _base_config_toml(secret_a).replace("max_output_tokens = 16384", "max_output_tokens = 128"),
        encoding="utf-8",
    )
    loaded_old = app_config.load_config(old_cfg_path)
    assert any(m["name"] == "model-b" and m["max_output_tokens"] == 128 for m in loaded_old["model"])


def test_concurrent_config_updates_do_not_lose_entries(tmp_path: Path) -> None:
    client, _db, cfg_path = _make_client(tmp_path, config_text=_base_config_toml("FAKE-LOCK-KEY-1234"))
    errors: list[Any] = []

    def _add_one(idx: int) -> None:
        r = client.post(
            "/api/models",
            json={"name": f"model-par-{idx}", "provider": "prov_a", "max_output_tokens": 2048},
        )
        if r.status_code != 200:
            errors.append((idx, r.status_code, r.text))

    threads = [threading.Thread(target=_add_one, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"Lỗi khi ghi đồng thời: {errors}"
    raw_cfg = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    names = {m["name"] for m in raw_cfg["model"]}
    for i in range(6):
        assert f"model-par-{i}" in names


def test_list_model_usage_global_defaults_books_trash_and_fallback(tmp_path: Path) -> None:
    extra = (
        "\n[[model]]\n"
        'name = "model-fb"\n'
        'provider = "prov_a"\n'
        "max_output_tokens = 4096\n"
    )
    client, db_path, _cfg = _make_client(tmp_path, config_text=_base_config_toml("FAKE-USAGE-1234", extra=extra))

    # Tạo 2 sách, xóa 1 sách vào thùng rác
    b1 = client.post("/api/books", json={"title": "Bến đò"}).json()
    b2 = client.post("/api/books", json={"title": "Sách rác"}).json()
    client.put(
        "/api/presets",
        json={"config_json": {"role_models": {"outline": "model-b"}, "role_fallback_models": {"draft": "model-fb"}}},
    )
    client.put(
        f"/api/presets?book_id={b1['id']}",
        json={"config_json": {"role_models": {"refine": "model-b"}}},
    )
    client.put(
        f"/api/presets?book_id={b2['id']}",
        json={"config_json": {"role_models": {"summarize": "model-fb"}, "role_fallback_models": {"outline": "model-a"}}},
    )
    assert client.delete(f"/api/books/{b2['id']}").status_code in (200, 204)

    res = client.get("/api/providers").json()
    by_name = {m["name"]: m["used_by"] for m in res["models"]}

    # model-b: Thiết lập chung (outline từ preset, draft từ defaults.role_models) + sách Bến đò (refine)
    assert {"role": "outline", "book_id": None, "book_title": "", "usage": "model"} in by_name["model-b"]
    assert {"role": "draft", "book_id": None, "book_title": "", "usage": "model"} in by_name["model-b"]
    assert {"role": "refine", "book_id": b1["id"], "book_title": "Bến đò", "usage": "model"} in by_name["model-b"]

    # model-fb: dự phòng ở Thiết lập chung + sách trong thùng rác
    assert {"role": "draft", "book_id": None, "book_title": "", "usage": "fallback"} in by_name["model-fb"]
    assert {"role": "summarize", "book_id": b2["id"], "book_title": "Sách rác", "usage": "model"} in by_name["model-fb"]

    # model-a: mặc định cho các vai còn lại (outline, draft đã bị ghi đè nên chỉ còn 7 vai chung) + dự phòng sách rác
    global_a = [u for u in by_name["model-a"] if u["book_id"] is None and u["usage"] == "model"]
    assert len(global_a) == 10
    assert {"role": "outline", "book_id": b2["id"], "book_title": "Sách rác", "usage": "fallback"} in by_name["model-a"]

    # Không bỏ được model đang dùng ở sách trong thùng rác
    assert client.delete("/api/models", params={"name": "model-fb"}).json()["code"] == "cd_model_in_use"

    # Kiểm nhãn vai mới
    assert preset_module.preset._ROLE_LABELS["refine"] == "Sửa văn"
    assert preset_module.preset._ROLE_LABELS["plan_unit"] == "Chia chặng"
    assert preset_module.preset._ROLE_LABELS["card_suggest"] == "Thiết kế nhân vật"
    assert preset_module.preset._ROLE_LABELS["hint_select"] == "Gợi ý"
    assert preset_module.preset._ROLE_LABELS["quick_chat"] == "Hỏi nhanh"


def test_check_connection_draft_no_write_redaction_and_empty_200(tmp_path: Path) -> None:
    saved_secret = "FAKE-SAVED-SECRET-0001"
    draft_secret = "FAKE-DRAFT-SECRET-9999"
    seen_requests: list[dict[str, Any]] = []
    mode = {"status": "ok"}

    def _handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization", "")
        seen_requests.append(
            {
                "method": request.method,
                "url": str(request.url),
                "auth": auth,
                "body": request.content.decode("utf-8", errors="replace"),
            }
        )
        if request.url.path.endswith("/models"):
            if mode["status"] == "list_ok":
                return httpx.Response(200, json={"data": [{"id": "models/m-z"}]})
            return httpx.Response(404, text=f"not found with key {draft_secret}")
        if mode["status"] == "empty_200":
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": ""}, "finish_reason": "length"}]},
            )
        if mode["status"] == "auth_401":
            return httpx.Response(401, text=f"bad key {draft_secret} {saved_secret}")
        if mode["status"] == "err_400":
            return httpx.Response(400, text=f"echoed {draft_secret} and {saved_secret}")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]},
        )

    transport = httpx.MockTransport(_handler)
    client, _db, cfg_path = _make_client(tmp_path, transport=transport, config_text=_base_config_toml(saved_secret))
    before_bytes = cfg_path.read_bytes()

    # 1. Thử bằng giá trị đang gõ khác file -> gửi giá trị đang gõ, file không đổi một byte
    r1 = client.post(
        "/api/providers/check_connection",
        json={
            "name": "prov_a",
            "base_url": "https://draft.example.test/v1",
            "api_key": draft_secret,
            "model": "draft-m",
        },
    )
    assert r1.status_code == 200 and r1.json()["model"] == "draft-m"
    assert cfg_path.read_bytes() == before_bytes
    assert seen_requests[-1]["url"].startswith("https://draft.example.test/v1/")
    assert seen_requests[-1]["auth"] == f"Bearer {draft_secret}"

    # 2. Khóa rỗng với provider đã lưu -> dùng khóa đã lưu, chọn model mặc định của provider
    r2 = client.post(
        "/api/providers/check_connection",
        json={"name": "prov_a", "base_url": "https://a.example.test/v1", "api_key": ""},
    )
    assert r2.status_code == 200 and r2.json()["model"] == "model-a"
    assert seen_requests[-1]["auth"] == f"Bearer {saved_secret}"

    # 3. Provider chưa có model nào -> gọi GET /models, trả model rỗng
    mode["status"] = "list_ok"
    r3 = client.post(
        "/api/providers/check_connection",
        json={"name": "prov_new", "base_url": "https://new.example.test/v1", "api_key": draft_secret},
    )
    assert r3.status_code == 200 and r3.json()["model"] == ""
    assert seen_requests[-1]["method"] == "GET"
    assert seen_requests[-1]["url"].endswith("/models")

    # 4. HTTP 200 chữ rỗng + truncated (length) vẫn tính kết nối được
    mode["status"] = "empty_200"
    r4 = client.post("/api/providers/check_connection", json={"model": "model-b"})
    assert r4.status_code == 200 and r4.json()["model"] == "model-b"

    # 5. 401 -> auth_error và không lộ khóa
    mode["status"] = "auth_401"
    r5 = client.post(
        "/api/providers/check_connection",
        json={"name": "prov_a", "base_url": "https://a.example.test/v1", "api_key": draft_secret},
    )
    assert r5.status_code == 502
    assert r5.json()["error_kind"] == "auth_error"
    assert draft_secret not in r5.text and saved_secret not in r5.text

    # 6. 400 có chép khóa trong thân lỗi -> không lộ khóa
    mode["status"] = "err_400"
    r6 = client.post(
        "/api/providers/check_connection",
        json={"name": "prov_a", "base_url": "https://a.example.test/v1", "api_key": draft_secret},
    )
    assert r6.status_code == 502
    assert draft_secret not in r6.text and saved_secret not in r6.text
    assert cfg_path.read_bytes() == before_bytes


def test_list_models_normalization_and_errors(tmp_path: Path) -> None:
    secret = "FAKE-LIST-KEY-5555"
    state = {"mode": "normal"}

    def _handler(request: httpx.Request) -> httpx.Response:
        if state["mode"] == "normal":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "models/zeta"},
                        {"id": "alpha"},
                        {"id": "models/alpha"},
                        {"id": 123},
                        {"id": ""},
                        "bad-entry",
                        {"id": "Beta"},
                    ]
                },
            )
        if state["mode"] == "empty":
            return httpx.Response(200, json={"data": []})
        if state["mode"] == "404":
            return httpx.Response(404, text=f"missing {secret}")
        if state["mode"] == "weird":
            return httpx.Response(200, json={"models": ["a"]})
        if state["mode"] == "timeout":
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(500, text=f"boom {secret}")

    transport = httpx.MockTransport(_handler)
    client, _db, _cfg = _make_client(tmp_path, transport=transport, config_text=_base_config_toml(secret))

    r_ok = client.post("/api/providers/list_models", json={"name": "prov_a", "base_url": "", "api_key": ""})
    assert r_ok.status_code == 200
    assert r_ok.json() == {"model_names": ["alpha", "Beta", "zeta"]}

    state["mode"] = "empty"
    r_empty = client.post("/api/providers/list_models", json={"name": "prov_a"})
    assert r_empty.status_code == 200 and r_empty.json() == {"model_names": []}

    for bad_mode, expected_kind in [
        ("404", "request_error"),
        ("weird", "invalid_json"),
        ("timeout", "first_token_timeout"),
    ]:
        state["mode"] = bad_mode
        r_bad = client.post("/api/providers/list_models", json={"name": "prov_a", "api_key": secret})
        assert r_bad.status_code == 502
        body = r_bad.json()
        assert body["code"] == "cd_model_list_fail"
        assert body["params"]["name"] == "prov_a"
        assert body["error_kind"] == expected_kind
        assert secret not in r_bad.text

    # Gọi trực tiếp hàm ai_gateway.list_models
    state["mode"] = "normal"
    assert ai_gateway.list_models("https://x.test/v1/", secret, transport=transport) == ["alpha", "Beta", "zeta"]


def test_token_usage_all_books_30_day_boundary_and_errors(tmp_path: Path) -> None:
    client, db_path, _cfg = _make_client(tmp_path, config_text=_base_config_toml("FAKE-TOK-1234"))

    b1 = client.post("/api/books", json={"title": "Sách có gọi"}).json()
    b2 = client.post("/api/books", json={"title": "Sách chưa gọi"}).json()
    b_del = client.post("/api/books", json={"title": "Sách đã xóa"}).json()
    ch1 = client.post(f"/api/books/{b1['id']}/chapters", json={"number": 1, "title": "Ch1"}).json()
    client.delete(f"/api/books/{b_del['id']}")

    now = datetime.now(timezone.utc)
    recent_ok = (now - timedelta(days=5)).isoformat(timespec="seconds")
    recent_err = (now - timedelta(days=29, hours=23)).isoformat(timespec="seconds")
    too_old = (now - timedelta(days=30, hours=1)).isoformat(timespec="seconds")

    conn = storage.open_database(db_path)
    try:
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) VALUES (?, 'Test direction', 'done', ?)",
            (ch1["id"], recent_ok),
        )
        writing_run_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        # Dòng gắn trực tiếp qua book_id (trong 30 ngày, ok)
        conn.execute(
            "INSERT INTO writing_step (book_id, role, model, input_json, input_tokens, output_tokens, elapsed_ms, error, created_at) "
            "VALUES (?, 'card_suggest', 'model-a', '{}', 100, 250, 500, '', ?)",
            (b1["id"], recent_ok),
        )
        # Dòng gắn qua writing_run -> chapter (không có book_id trực tiếp, lỗi)
        conn.execute(
            "INSERT INTO writing_step (writing_run_id, role, model, input_json, input_tokens, output_tokens, elapsed_ms, error, error_kind, created_at) "
            "VALUES (?, 'draft', 'model-a', '{}', 50, 20, 800, 'fail', 'server_error', ?)",
            (writing_run_id, recent_err),
        )
        # Dòng cũ hơn 30 ngày -> không tính
        conn.execute(
            "INSERT INTO writing_step (book_id, role, model, input_json, input_tokens, output_tokens, elapsed_ms, error, created_at) "
            "VALUES (?, 'outline', 'model-a', '{}', 999, 999, 999, '', ?)",
            (b1["id"], too_old),
        )
        conn.commit()
    finally:
        conn.close()

    assert client.get("/api/token_usage", params={"days": 0}).status_code == 400
    assert client.get("/api/token_usage", params={"days": 366}).status_code == 400

    res = client.get("/api/token_usage", params={"days": 30})
    assert res.status_code == 200
    books = res.json()["books"]
    ids = [b["book_id"] for b in books]
    assert b1["id"] in ids and b2["id"] in ids
    assert b_del["id"] not in ids

    row1 = next(b for b in books if b["book_id"] == b1["id"])
    assert row1["title"] == "Sách có gọi"
    assert row1["call_count"] == 2
    assert row1["error_call_count"] == 1
    assert row1["input_tokens"] == 150
    assert row1["output_tokens"] == 270

    row2 = next(b for b in books if b["book_id"] == b2["id"])
    assert row2["call_count"] == 0
    assert row2["error_call_count"] == 0
    assert row2["output_tokens"] == 0
    assert row2["last_call_at"] is None


def _assert_no_key_fragment(text: str, secret: str, size: int = 12) -> None:
    for start in range(len(secret) - size + 1):
        assert secret[start : start + size] not in text


@pytest.mark.parametrize("padding", [" ", "\t", "\n"])
def test_provider_key_whitespace(tmp_path: Path, padding: str) -> None:
    """Dùng HTTP thật tại máy để bắt cả lỗi ký tự xuống dòng trong header."""
    secret = "FAKE-TRIMMED-0123456789"
    padded = secret + padding if padding == "\n" else padding + secret
    mode = {"status": 200, "json": True}
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            self._respond()

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self._respond()

        def _respond(self):
            seen.append(self.headers.get("Authorization"))
            if mode["status"] == 200 and mode["json"]:
                if self.path.endswith("/models"):
                    body = json.dumps({"data": [{"id": secret}]})
                else:
                    body = json.dumps({"choices": [{"message": {"content": secret}, "finish_reason": "stop"}]})
            else:
                body = f"<html>{secret}</html>"
            self.send_response(mode["status"])
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1"
        config = _base_config_toml().replace("https://a.example.test/v1", url)
        config = config.replace('"FAKE-KEY-SECRET-9876"', json.dumps(padded))
        client, _db, cfg = _make_client(tmp_path, config_text=config)
        before = cfg.read_bytes()
        for body in [{}, {"name": "prov_a", "api_key": " \t\n"}, {"name": "prov_a", "api_key": padded}]:
            for status, is_json in [(404, False), (500, False), (200, False), (200, True)]:
                mode.update(status=status, json=is_json)
                for endpoint in ["check_connection", "list_models"]:
                    payload = body if endpoint == "check_connection" else {"name": "prov_a", **body}
                    count = len(seen)
                    res = client.post(f"/api/providers/{endpoint}", json=payload)
                    assert res.status_code == (200 if status == 200 and is_json else 502)
                    assert len(seen) > count and seen[-1] == f"Bearer {secret}"
                    _assert_no_key_fragment(res.text, secret)
        assert cfg.read_bytes() == before

        mode.update(status=200, json=True)
        ai_gateway.call_chat([{"role": "user", "content": "Thử"}], config=app_config.load_config(cfg))
        assert seen[-1] == f"Bearer {secret}"
        mode.update(status=404, json=False)
        with pytest.raises(ai_gateway.AIGatewayError) as error:
            ai_gateway.call_chat([{"role": "user", "content": "Thử"}], config=app_config.load_config(cfg))
        _assert_no_key_fragment(str(error.value), secret)
        assert seen[-1] == f"Bearer {secret}"

        for method, path, payload in [
            ("PUT", "/api/providers", {"name": "prov_a", "base_url": url, "chat_model": "model-a"}),
            ("POST", "/api/providers", {"name": "prov_new", "base_url": url}),
            ("PUT", "/api/providers/prov_new", {"base_url": url}),
        ]:
            res = client.request(method, path, json={**payload, "api_key": padded})
            assert res.status_code == 200
            _assert_no_key_fragment(res.text, secret)
            name = payload.get("name", "prov_new")
            saved = next(p for p in app_config.load_config(cfg)["provider"] if p["name"] == name)
            assert saved["api_key"] == secret
            if method == "PUT":
                assert client.request(method, path, json={**payload, "api_key": " \t\n"}).status_code == 200
                saved = next(p for p in app_config.load_config(cfg)["provider"] if p["name"] == name)
                assert saved["api_key"] == secret
        res = client.post("/api/providers", json={"name": "prov_blank", "base_url": url, "api_key": " \t\n"})
        assert res.status_code == 200
        saved = next(p for p in app_config.load_config(cfg)["provider"] if p["name"] == "prov_blank")
        assert saved["api_key"] == ""
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_draft_list_http_errors_and_default_model(tmp_path: Path) -> None:
    seen = []
    status = 200

    def _handler(request):
        seen.append(request)
        if request.url.path.endswith("/models"):
            return httpx.Response(status, json={"data": [{"id": "m"}]})
        return httpx.Response(200, json=[])

    client, _db, _cfg = _make_client(tmp_path, httpx.MockTransport(_handler), _base_config_toml())
    payload = {"name": "prov_a", "base_url": "https://draft.example.test/v1/", "api_key": "FAKE-DRAFT-KEY-9876"}
    res = client.post("/api/providers/list_models", json=payload)
    assert res.json() == {"model_names": ["m"]}
    assert str(seen[-1].url) == "https://draft.example.test/v1/models"
    assert seen[-1].headers["Authorization"] == "Bearer FAKE-DRAFT-KEY-9876"
    for status, kind in [(403, "auth_error"), (429, "rate_limited"), (500, "server_error")]:
        res = client.post("/api/providers/list_models", json=payload)
        assert res.status_code == 502 and res.json()["error_kind"] == kind
    res = client.post("/api/providers/check_connection", json={"name": "prov_a"})
    assert res.status_code == 502 and res.json()["error_kind"] == "invalid_json"

    roles = {role: "model-b" for role in preset_module.preset._ACTIVE_USAGE_ROLES}
    assert len(roles) == 12
    assert client.put("/api/presets", json={"config_json": {"role_models": roles}}).status_code == 200
    models = client.get("/api/providers").json()["models"]
    assert next(m for m in models if m["name"] == "model-a")["used_by"] == []
    res = client.delete("/api/models", params={"name": "model-a"})
    assert res.status_code == 409 and res.json()["code"] == "cd_model_in_use"


def test_key_is_masked_before_text_is_cut(tmp_path: Path) -> None:
    """10.1.1: khóa nằm vắt qua mốc cắt chữ thì không được lộ đoạn nào."""
    secret = "FAKE-KEY-abcdefghijklmnopqrstuvwxyz-0123456789"
    state: dict[str, Any] = {"make": None}
    transport = httpx.MockTransport(lambda _request: state["make"]())
    client, _db, _cfg = _make_client(tmp_path, transport=transport, config_text=_base_config_toml(secret))

    def _json_ok(text: str) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}]})

    def _post(path: str, body: dict[str, Any]) -> str:
        return client.post(f"/api/providers/{path}", json=body).text

    draft = {"name": "prov_a", "api_key": secret}
    for cut, make, path, body in [
        (400, lambda text: httpx.Response(404, text=text), "list_models", draft),
        (300, lambda text: httpx.Response(200, text=text), "list_models", draft),
        (300, lambda text: httpx.Response(200, text=text), "check_connection", draft),
        (200, _json_ok, "check_connection", draft),
        (200, _json_ok, "check_connection", {}),
    ]:
        for pad in range(cut - len(secret) - 2, cut + 3, 3):
            state["make"] = lambda text="x" * pad + secret + " het": make(text)
            answer = _post(path, body)
            assert "xxxx" in answer  # phần chữ thường vẫn được trả về
            _assert_no_key_fragment(answer, secret)


def test_list_models_bad_key_or_bad_url_returns_502(tmp_path: Path) -> None:
    """10.1.2: khóa ngoài ASCII hay địa chỉ hỏng thì báo lỗi có mã, không phải lỗi 500."""
    client, _db, _cfg = _make_client(tmp_path, config_text=_base_config_toml())
    for body in [
        {"name": "x", "base_url": "http://127.0.0.1:9/v1", "api_key": "••••0001"},
        {"name": "x", "base_url": "http://127.0.0.1:9/v1", "api_key": "khóa tiếng Việt"},
        {"name": "x", "base_url": "http://", "api_key": "FAKE-1"},
        {"name": "x", "base_url": "http://[::1", "api_key": "FAKE-1"},
        {"name": "x", "base_url": "http://a:abc/v1", "api_key": "FAKE-1"},
    ]:
        res = client.post("/api/providers/list_models", json=body)
        assert res.status_code == 502, body
        assert res.json()["code"] == "cd_model_list_fail"
        assert res.json()["error_kind"] == "network_error"


def test_list_models_401_one_request_and_20s_timeout(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(401, text="no")

    client, _db, _cfg = _make_client(
        tmp_path, transport=httpx.MockTransport(_handler), config_text=_base_config_toml()
    )
    res = client.post("/api/providers/list_models", json={"name": "prov_a"})
    assert res.status_code == 502 and res.json()["error_kind"] == "auth_error"
    assert len(seen) == 1
    assert set(seen[0].extensions["timeout"].values()) == {20.0}


def test_check_and_list_without_any_key(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": []})

    client, _db, _cfg = _make_client(
        tmp_path, transport=httpx.MockTransport(_handler), config_text=_base_config_toml()
    )
    for path in ("check_connection", "list_models"):
        res = client.post(
            f"/api/providers/{path}",
            json={"name": "chua_luu", "base_url": "https://moi.example.test/v1", "api_key": ""},
        )
        assert res.status_code == 409 and res.json()["code"] == "qa_no_key"
    assert seen == []


def test_check_connection_prefers_default_model_even_when_not_first(tmp_path: Path) -> None:
    text = _base_config_toml().replace('chat_model = "model-a"', 'chat_model = "model-b"')
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(
            200, json={"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]}
        )
    )
    client, _db, _cfg = _make_client(tmp_path, transport=transport, config_text=text)
    res = client.post("/api/providers/check_connection", json={"name": "prov_a", "base_url": "https://b.example.test/v1"})
    assert res.status_code == 200 and res.json()["model"] == "model-b"


def test_rename_duplicate_unused_role_model_and_token_limits(tmp_path: Path) -> None:
    extra = (
        "\n[[provider]]\n"
        'name = "prov_b"\n'
        'kind = "openai_compatible"\n'
        'base_url = "https://b.example.test/v1"\n'
        'api_key = "FAKE-B-0002"\n\n'
        "[[model]]\n"
        'name = "model-goi-y"\n'
        'provider = "prov_b"\n'
        "max_output_tokens = 4096\n"
    )
    text = _base_config_toml(extra=extra).replace(
        '[defaults.role_models]\n', '[defaults.role_models]\nhint_select = "model-goi-y"\n'
    )
    client, _db, cfg_path = _make_client(tmp_path, config_text=text)
    before = cfg_path.read_bytes()

    dup = client.put("/api/providers/prov_b", json={"new_name": "prov_a"})
    assert dup.status_code == 409 and dup.json()["code"] == "cd_provider_dup"

    used = client.delete("/api/models", params={"name": "model-goi-y"})
    assert used.status_code == 409 and used.json()["code"] == "cd_model_in_use"

    for bad in (255, 65537):
        for method in (client.post, client.put):
            name = "moi" if method == client.post else "model-a"
            res = method("/api/models", json={"name": name, "provider": "prov_a", "max_output_tokens": bad})
            assert res.status_code == 400
    assert cfg_path.read_bytes() == before

    for good in (256, 65536):
        res = client.put("/api/models", json={"name": "model-a", "provider": "prov_a", "max_output_tokens": good})
        assert res.status_code == 200
        saved = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
        assert next(m for m in saved["model"] if m["name"] == "model-a")["max_output_tokens"] == good


def test_model_usage_global_preset_wins_over_config_role_models(tmp_path: Path) -> None:
    client, _db, _cfg = _make_client(tmp_path, config_text=_base_config_toml())
    client.put("/api/presets", json={"config_json": {"role_models": {"draft": "model-a"}}})
    used = {m["name"]: m["used_by"] for m in client.get("/api/providers").json()["models"]}
    draft_global = {"role": "draft", "book_id": None, "book_title": "", "usage": "model"}
    assert draft_global in used["model-a"]
    assert draft_global not in used["model-b"]


def test_key_hint_ignores_spaces_around_old_key(tmp_path: Path) -> None:
    """File cấu hình cũ có khóa thừa dấu cách: đuôi khóa hiện đúng bốn ký tự cuối của khóa."""
    client, _db_path, _cfg_path = _make_client(
        tmp_path, config_text=_base_config_toml(secret="  FAKE-KEY-SECRET-9876  ")
    )
    data = client.get("/api/providers").json()
    assert data["providers"][0]["api_key_hint"].endswith("9876")
    assert "FAKE-KEY" not in data["providers"][0]["api_key_hint"]
