"""Bộ kiểm thử cho API sách, chương, phiên bản chương và phục vụ giao diện web."""

from pathlib import Path
import json
import time
import unicodedata

from fastapi.testclient import TestClient
import httpx
import pytest

from app import APP_VERSION
import app.api.about as about_module
from app.auth import LOGIN_SESSION_COOKIE_NAME
from app.config import load_config
from app.main import create_app
from app.pipeline import call_role, format_card_field_placeholders, load_prompt_file
from app.pipeline import writing_run as writing_run_module
from app.preset import DEFAULT_PRESET
from app.storage import open_database
from tests.beats_helpers import make_beat

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SAMPLE_PW = "Mật-khẩu-thử-123"


def _make_auth_client(tmp_path: Path) -> TestClient:
    """Tạo TestClient và thiết lập mật khẩu lần đầu để có phiên đăng nhập."""
    client = TestClient(
        create_app(
            tmp_path / "novelapp.db",
            config_path=tmp_path / "config.toml",
        )
    )
    res = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert res.status_code == 204
    return client


def test_api_unauthenticated_blocked_for_all_new_endpoints(tmp_path: Path):
    """(a1) Chưa đăng nhập: mọi đường dẫn mới ở mục 5.1 đều trả 401."""
    client = TestClient(create_app(tmp_path / "novelapp.db"))

    endpoints = [
        ("GET", "/api/books", None),
        ("POST", "/api/books", {"title": "Sách thử"}),
        ("GET", "/api/books/1", None),
        ("PATCH", "/api/books/1", {"title": "Sách sửa"}),
        ("DELETE", "/api/books/1", None),
        ("POST", "/api/books/1/undelete", None),
        ("GET", "/api/books/1/chapters", None),
        ("POST", "/api/books/1/chapters", {"title": "Chương 1"}),
        ("GET", "/api/chapters/1", None),
        ("PATCH", "/api/chapters/1", {"title": "Chương sửa"}),
        ("DELETE", "/api/chapters/1", None),
        ("GET", "/api/chapters/1/chapter_versions", None),
        ("GET", "/api/chapters/1/chapter_versions/1", None),
        ("POST", "/api/chapters/1/chapter_versions", {"content": "Nội dung"}),
        ("POST", "/api/chapters/1/chapter_versions/1/restore", None),
    ]

    for method, url, payload in endpoints:
        if payload is not None:
            res = client.request(method, url, json=payload)
        else:
            res = client.request(method, url)
        assert res.status_code == 401, f"Mong đợi 401 cho {method} {url}, nhận {res.status_code}"


def test_api_auth_status_transitions(tmp_path: Path):
    """(a2) GET /api/auth/status trước setup, sau setup và sau logout."""
    client = TestClient(create_app(tmp_path / "novelapp.db"))

    res1 = client.get("/api/auth/status")
    assert res1.status_code == 200
    assert res1.json() == {"password_set": False, "logged_in": False}

    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    res2 = client.get("/api/auth/status")
    assert res2.status_code == 200
    assert res2.json() == {"password_set": True, "logged_in": True}

    assert client.post("/api/auth/logout").status_code == 204
    res3 = client.get("/api/auth/status")
    assert res3.status_code == 200
    assert res3.json() == {"password_set": True, "logged_in": False}


def test_books_create_list_get_and_update(tmp_path: Path):
    """(b1) Sách: tạo (201, đủ trường cột), liệt kê, lấy và sửa."""
    client = _make_auth_client(tmp_path)

    res_create = client.post(
        "/api/books",
        json={"title": "Bóng chiều Hà Nội", "description": "Tiểu thuyết lịch sử"},
    )
    assert res_create.status_code == 201
    book = res_create.json()
    assert set(book.keys()) == {
        "id",
        "title",
        "description",
        "summary_so_far",
        "setup_status",
        "created_at",
        "updated_at",
        "deleted",
    }
    assert book["title"] == "Bóng chiều Hà Nội"
    assert book["description"] == "Tiểu thuyết lịch sử"
    assert book["deleted"] == 0
    book_id = book["id"]

    res_list = client.get("/api/books")
    assert res_list.status_code == 200
    assert len(res_list.json()) == 1
    assert res_list.json()[0]["id"] == book_id

    res_get = client.get(f"/api/books/{book_id}")
    assert res_get.status_code == 200
    assert res_get.json()["title"] == "Bóng chiều Hà Nội"

    res_patch = client.patch(
        f"/api/books/{book_id}",
        json={"title": "Bóng chiều Thăng Long", "description": "Mô tả mới"},
    )
    assert res_patch.status_code == 200
    assert res_patch.json()["title"] == "Bóng chiều Thăng Long"
    assert res_patch.json()["description"] == "Mô tả mới"


def test_books_validation_and_not_found(tmp_path: Path):
    """(b2) Sách: title rỗng -> 400; id lạ -> 404."""
    client = _make_auth_client(tmp_path)

    assert client.post("/api/books", json={"title": "   "}).status_code == 400

    res_create = client.post("/api/books", json={"title": "Sách hợp lệ"})
    assert res_create.status_code == 201
    book_id = res_create.json()["id"]

    assert client.patch(f"/api/books/{book_id}", json={"title": ""}).status_code == 400

    assert client.get("/api/books/9999").status_code == 404
    assert client.patch("/api/books/9999", json={"title": "Tên mới"}).status_code == 404
    assert client.delete("/api/books/9999").status_code == 404
    assert client.post("/api/books/9999/undelete").status_code == 404


def test_books_delete_and_undelete(tmp_path: Path):
    """(b3) Sách: xóa -> 204, ẩn khỏi danh sách mặc định, hiện khi include_deleted=true, undelete trở lại."""
    client = _make_auth_client(tmp_path)

    book_id = client.post("/api/books", json={"title": "Sách sắp xóa"}).json()["id"]

    res_del = client.delete(f"/api/books/{book_id}")
    assert res_del.status_code == 204

    assert client.get("/api/books").json() == []

    deleted_list = client.get("/api/books?include_deleted=true").json()
    assert len(deleted_list) == 1
    assert deleted_list[0]["id"] == book_id
    assert deleted_list[0]["deleted"] == 1

    res_undel = client.post(f"/api/books/{book_id}/undelete")
    assert res_undel.status_code == 200
    assert res_undel.json()["deleted"] == 0

    active_list = client.get("/api/books").json()
    assert len(active_list) == 1
    assert active_list[0]["id"] == book_id


def test_chapters_create_numbering_update_and_not_found(tmp_path: Path):
    """(c1) Chương: tạo 2 chương -> number 1, 2; sách lạ -> 404; sửa tên; title rỗng -> 400."""
    client = _make_auth_client(tmp_path)

    book_id = client.post("/api/books", json={"title": "Sách chương"}).json()["id"]

    res_c1 = client.post(f"/api/books/{book_id}/chapters", json={"title": "Mở đầu"})
    assert res_c1.status_code == 201
    c1 = res_c1.json()
    assert c1["number"] == 1
    assert c1["title"] == "Mở đầu"

    res_c2 = client.post(f"/api/books/{book_id}/chapters", json={"title": "Biến cố"})
    assert res_c2.status_code == 201
    c2 = res_c2.json()
    assert c2["number"] == 2

    # Sách lạ -> 404
    assert client.get("/api/books/9999/chapters").status_code == 404
    assert client.post("/api/books/9999/chapters", json={"title": "Chương"}).status_code == 404

    # Chương lạ -> 404
    assert client.get("/api/chapters/9999").status_code == 404
    assert client.patch("/api/chapters/9999", json={"title": "Sửa"}).status_code == 404
    assert client.delete("/api/chapters/9999").status_code == 404

    # Sửa tên chương
    res_patch = client.patch(f"/api/chapters/{c1['id']}", json={"title": "Khởi đầu mới"})
    assert res_patch.status_code == 200
    assert res_patch.json()["title"] == "Khởi đầu mới"

    # Tiêu đề rỗng -> 400
    assert client.patch(f"/api/chapters/{c1['id']}", json={"title": "  "}).status_code == 400


def test_chapters_create_with_explicit_number_and_list(tmp_path: Path):
    """(c1b) Chương: tạo chương có truyền number cụ thể và liệt kê danh sách chương."""
    client = _make_auth_client(tmp_path)

    book_id = client.post("/api/books", json={"title": "Sách thứ tự"}).json()["id"]
    res = client.post(
        f"/api/books/{book_id}/chapters",
        json={"title": "Chương đặc biệt", "number": 5},
    )
    assert res.status_code == 201
    chap = res.json()
    assert chap["number"] == 5

    res_list = client.get(f"/api/books/{book_id}/chapters")
    assert res_list.status_code == 200
    assert len(res_list.json()) == 1
    assert res_list.json()[0]["number"] == 5

    res_re = client.patch(f"/api/chapters/{chap['id']}", json={"number": 10})
    assert res_re.status_code == 200
    assert res_re.json()["number"] == 10


def test_chapter_versions_save_list_without_content_and_get_single(tmp_path: Path):
    """(d1) Phiên bản: lưu 2 lần -> danh sách 2 hàng không có khóa content, source=='manual'; lấy 1 bản có content."""
    client = _make_auth_client(tmp_path)

    book_id = client.post("/api/books", json={"title": "Sách phiên bản"}).json()["id"]
    chap_id = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 1"}).json()["id"]

    res_v1 = client.post(
        f"/api/chapters/{chap_id}/chapter_versions",
        json={"content": "Nội dung bản một."},
    )
    assert res_v1.status_code == 201
    v1 = res_v1.json()
    assert v1["source"] == "manual"
    assert v1["content"] == "Nội dung bản một."

    res_v2 = client.post(
        f"/api/chapters/{chap_id}/chapter_versions",
        json={"content": "Nội dung bản hai."},
    )
    assert res_v2.status_code == 201
    v2 = res_v2.json()
    assert v2["source"] == "manual"

    res_list = client.get(f"/api/chapters/{chap_id}/chapter_versions")
    assert res_list.status_code == 200
    versions = res_list.json()
    assert len(versions) == 2
    assert [v["id"] for v in versions] == [v1["id"], v2["id"]]
    for item in versions:
        assert "content" not in item
        assert item["source"] == "manual"
        assert set(item.keys()) == {"id", "chapter_id", "sha256", "source", "created_at", "quality_debt"}

    res_get_v1 = client.get(f"/api/chapters/{chap_id}/chapter_versions/{v1['id']}")
    assert res_get_v1.status_code == 200
    assert res_get_v1.json()["content"] == "Nội dung bản một."


def test_chapter_versions_cross_chapter_404_and_ignore_client_source(tmp_path: Path):
    """(d2) Bản của chương khác -> 404; gửi source='ai_draft' trong thân khi lưu bị bỏ qua, vẫn là 'manual'."""
    client = _make_auth_client(tmp_path)

    book_id = client.post("/api/books", json={"title": "Sách chéo"}).json()["id"]
    c1_id = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 1"}).json()["id"]
    c2_id = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 2"}).json()["id"]

    res_save = client.post(
        f"/api/chapters/{c1_id}/chapter_versions",
        json={"content": "Bản chương 1", "source": "ai_draft"},
    )
    assert res_save.status_code == 201
    v1 = res_save.json()
    assert v1["source"] == "manual"

    # Lấy hoặc khôi phục bản của chương 1 qua đường dẫn chương 2 -> 404
    assert client.get(f"/api/chapters/{c2_id}/chapter_versions/{v1['id']}").status_code == 404
    assert (
        client.post(f"/api/chapters/{c2_id}/chapter_versions/{v1['id']}/restore").status_code
        == 404
    )
    assert client.get("/api/chapters/9999/chapter_versions").status_code == 404


def test_chapter_versions_restore(tmp_path: Path):
    """(d3) Khôi phục bản 1 -> 201, source=='restore', content bằng bản 1, current_chapter_version_id trỏ bản mới."""
    client = _make_auth_client(tmp_path)

    book_id = client.post("/api/books", json={"title": "Sách khôi phục"}).json()["id"]
    chap_id = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 1"}).json()["id"]

    v1 = client.post(
        f"/api/chapters/{chap_id}/chapter_versions",
        json={"content": "Văn bản gốc ban đầu."},
    ).json()
    v2 = client.post(
        f"/api/chapters/{chap_id}/chapter_versions",
        json={"content": "Văn bản đã sửa đổi."},
    ).json()
    assert v2["id"] != v1["id"]

    res_restore = client.post(f"/api/chapters/{chap_id}/chapter_versions/{v1['id']}/restore")
    assert res_restore.status_code == 201
    v_restored = res_restore.json()
    assert v_restored["id"] > v2["id"]
    assert v_restored["source"] == "restore"
    assert v_restored["content"] == "Văn bản gốc ban đầu."

    chap = client.get(f"/api/chapters/{chap_id}").json()
    assert chap["current_chapter_version_id"] == v_restored["id"]


def test_chapter_versions_not_found_errors(tmp_path: Path):
    """(d4) Phiên bản không tồn tại hoặc chương không tồn tại khi lấy/lưu/khôi phục -> 404."""
    client = _make_auth_client(tmp_path)

    book_id = client.post("/api/books", json={"title": "Sách kiểm 404"}).json()["id"]
    chap_id = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 1"}).json()["id"]

    assert (
        client.post("/api/chapters/9999/chapter_versions", json={"content": "Thử"}).status_code
        == 404
    )
    assert client.get("/api/chapters/9999/chapter_versions/1").status_code == 404
    assert client.get(f"/api/chapters/{chap_id}/chapter_versions/9999").status_code == 404
    assert client.post("/api/chapters/9999/chapter_versions/1/restore").status_code == 404
    assert client.post(f"/api/chapters/{chap_id}/chapter_versions/9999/restore").status_code == 404


def test_vietnamese_nfd_normalized_to_nfc_via_api(tmp_path: Path):
    """(e) Tiếng Việt: gửi sách/chương/nội dung ở dạng NFD -> đọc lại là NFC."""
    client = _make_auth_client(tmp_path)

    raw_title = "Tiếng Việt cổ kính"
    raw_desc = "Một thoáng hương xưa"
    raw_chap = "Chương mở đầu: Ánh trăng"
    raw_content = "Đêm xuống, gió thổi qua hàng cây xào xạc."

    book = client.post(
        "/api/books",
        json={
            "title": unicodedata.normalize("NFD", raw_title),
            "description": unicodedata.normalize("NFD", raw_desc),
        },
    ).json()
    assert book["title"] == unicodedata.normalize("NFC", raw_title)
    assert book["description"] == unicodedata.normalize("NFC", raw_desc)

    chap = client.post(
        f"/api/books/{book['id']}/chapters",
        json={"title": unicodedata.normalize("NFD", raw_chap)},
    ).json()
    assert chap["title"] == unicodedata.normalize("NFC", raw_chap)

    ver = client.post(
        f"/api/chapters/{chap['id']}/chapter_versions",
        json={"content": unicodedata.normalize("NFD", raw_content)},
    ).json()
    assert ver["content"] == unicodedata.normalize("NFC", raw_content)

    ver_read = client.get(f"/api/chapters/{chap['id']}/chapter_versions/{ver['id']}").json()
    assert ver_read["content"] == unicodedata.normalize("NFC", raw_content)


@pytest.mark.skipif(
    not (_REPO_ROOT / "web" / "index.html").exists(),
    reason="chưa có web/",
)
def test_web_static_files_and_unknown_api_404(tmp_path: Path):
    """(f) Trang web: GET / -> 200 text/html có lang='vi'; GET /css/app.css -> 200; GET /api/khong_co -> 404."""
    client = _make_auth_client(tmp_path)

    res_root = client.get("/")
    assert res_root.status_code == 200
    assert "text/html" in res_root.headers.get("content-type", "")
    assert 'lang="vi"' in res_root.text

    res_css = client.get("/css/app.css")
    assert res_css.status_code == 200

    res_missing_api = client.get("/api/khong_co")
    assert res_missing_api.status_code == 404
    assert "text/html" not in res_missing_api.headers.get("content-type", "")


def test_nv04_unauthenticated_blocked_for_providers_backups_and_exports(tmp_path: Path):
    """Chưa đăng nhập: mọi đường dẫn mới của NV04 đều trả 401."""
    client = TestClient(
        create_app(
            tmp_path / "novelapp.db",
            config_path=tmp_path / "config.toml",
        )
    )

    nv04_endpoints = [
        ("GET", "/api/providers", None),
        (
            "PUT",
            "/api/providers",
            {
                "name": "gemini",
                "base_url": "https://api.example.com/v1",
                "api_key": "khoa-gia-12345678",
                "chat_model": "model-1",
            },
        ),
        ("POST", "/api/providers/check_connection", None),
        ("GET", "/api/backups", None),
        ("POST", "/api/backups", {"include_config": False}),
        ("POST", "/api/backups/novelapp_20261105_120000.zip/restore", None),
        ("GET", "/api/books/1/export?export_format=txt", None),
        ("GET", "/api/chapters/1/export?export_format=md", None),
    ]

    for method, url, payload in nv04_endpoints:
        if payload is not None:
            res = client.request(method, url, json=payload)
        else:
            res = client.request(method, url)
        assert res.status_code == 401, f"Mong đợi 401 cho {method} {url}, nhận {res.status_code}"


def test_nv04_providers_unconfigured_and_put_masks_api_key(tmp_path: Path):
    """GET /api/providers khi chưa có cấu hình -> configured:false; PUT lưu khóa giả chỉ trả api_key_hint, giữ khóa khi api_key rỗng."""
    client = _make_auth_client(tmp_path)
    cfg_path = tmp_path / "config.toml"

    res_init = client.get("/api/providers")
    assert res_init.status_code == 200
    assert res_init.json() == {"configured": False}

    res_chk_unconf = client.post("/api/providers/check_connection")
    assert res_chk_unconf.status_code == 409
    assert "Chưa cài nhà cung cấp AI" in res_chk_unconf.json()["detail"]

    fake_key = "khoa-gia-12345678"
    res_put = client.put(
        "/api/providers",
        json={
            "name": "gemini",
            "base_url": "https://api.example.com/v1",
            "api_key": fake_key,
            "chat_model": "gemini-2.5-flash",
            "max_output_tokens": 4096,
        },
    )
    assert res_put.status_code == 200
    assert fake_key not in res_put.text
    put_data = res_put.json()
    assert put_data["configured"] is True
    assert put_data["name"] == "gemini"
    assert put_data["base_url"] == "https://api.example.com/v1"
    assert put_data["api_key_hint"] == "••••5678"
    assert put_data["chat_model"] == "gemini-2.5-flash"
    assert put_data["max_output_tokens"] == 4096
    assert put_data["model_names"] == ["gemini-2.5-flash"]
    # 8b.9a (4b): PUT/GET /api/providers trả thêm providers và models kèm used_by
    assert put_data["providers"] == [
        {
            "name": "gemini",
            "base_url": "https://api.example.com/v1",
            "api_key_hint": "••••5678",
        }
    ]
    assert len(put_data["models"]) == 1
    assert put_data["models"][0]["name"] == "gemini-2.5-flash"
    assert put_data["models"][0]["provider"] == "gemini"
    assert put_data["models"][0]["max_output_tokens"] == 4096
    assert isinstance(put_data["models"][0]["used_by"], list)
    assert "api_key" not in put_data

    res_get = client.get("/api/providers")
    assert res_get.status_code == 200
    assert fake_key not in res_get.text
    assert res_get.json() == put_data

    # PUT lần hai với api_key="" -> giữ nguyên khóa cũ trong file
    res_put2 = client.put(
        "/api/providers",
        json={
            "name": "gemini",
            "base_url": "https://api2.example.com/v1",
            "api_key": "",
            "chat_model": "gemini-2.5-pro",
            "max_output_tokens": 8192,
        },
    )
    assert res_put2.status_code == 200
    assert res_put2.json()["api_key_hint"] == "••••5678"

    saved_cfg = load_config(cfg_path)
    assert saved_cfg["provider"][0]["api_key"] == fake_key

    # PUT base_url sai -> 400
    res_bad = client.put(
        "/api/providers",
        json={
            "name": "gemini",
            "base_url": "ftp://sai-giao-thuc",
            "api_key": "",
            "chat_model": "gemini-2.5-pro",
        },
    )
    assert res_bad.status_code == 400


def test_nv04_providers_check_connection_mock_transport(tmp_path: Path):
    """POST /api/providers/check_connection: thành công 200 (max_tokens==16), 401 -> 502, ReadTimeout -> 502 nhanh, khóa rỗng -> 409."""
    app_instance = create_app(
        tmp_path / "novelapp.db",
        config_path=tmp_path / "config.toml",
    )
    client = TestClient(app_instance)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204

    # 1. Lưu provider với khóa rỗng -> check_connection trả 409 "Chưa nhập khóa API"
    assert (
        client.put(
            "/api/providers",
            json={
                "name": "gemini",
                "base_url": "https://api.example.com/v1",
                "api_key": "",
                "chat_model": "model-chinh",
            },
        ).status_code
        == 200
    )
    res_empty_key = client.post("/api/providers/check_connection")
    assert res_empty_key.status_code == 409
    assert "Chưa nhập khóa API" in res_empty_key.json()["detail"]

    # 2. Lưu khóa giả hợp lệ
    assert (
        client.put(
            "/api/providers",
            json={
                "name": "gemini",
                "base_url": "https://api.example.com/v1",
                "api_key": "khoa-gia-12345678",
                "chat_model": "model-chinh",
            },
        ).status_code
        == 200
    )

    received_payloads: list[dict] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        received_payloads.append(body)
        return httpx.Response(
            200,
            json={
                "model": "model-chinh",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "OK"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    app_instance.state.ai_transport = httpx.MockTransport(ok_handler)
    res_ok = client.post("/api/providers/check_connection")
    assert res_ok.status_code == 200
    ok_json = res_ok.json()
    assert ok_json["model"] == "model-chinh"
    assert ok_json["text"] == "OK"
    assert isinstance(ok_json["elapsed_ms"], (int, float))
    assert len(received_payloads) == 1
    assert received_payloads[0].get("max_tokens") == 16

    # 3. Máy chủ giả trả 401 -> 502 có "Khóa API không đúng"
    def auth_err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "invalid_api_key"})

    app_instance.state.ai_transport = httpx.MockTransport(auth_err_handler)
    res_401 = client.post("/api/providers/check_connection")
    assert res_401.status_code == 502
    assert "Khóa API không đúng" in res_401.json()["detail"]

    # 4. Máy chủ giả ném ReadTimeout -> 502 có "quá lâu", xong dưới 5 giây
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout giả")

    app_instance.state.ai_transport = httpx.MockTransport(timeout_handler)
    t0 = time.perf_counter()
    res_timeout = client.post("/api/providers/check_connection")
    elapsed_s = time.perf_counter() - t0
    assert elapsed_s < 5.0
    assert res_timeout.status_code == 502
    assert "quá lâu" in res_timeout.json()["detail"]


def test_nv04_backups_create_list_restore_via_api(tmp_path: Path):
    """Sao lưu qua API: POST -> 201, GET có bản đó, thêm sách, restore -> 200 có safety_backup_name, sách thêm sau không còn; tên sai -> 400."""
    client = _make_auth_client(tmp_path)

    b1 = client.post("/api/books", json={"title": "Sách gốc trước sao lưu"}).json()

    res_create = client.post("/api/backups", json={"include_config": False})
    assert res_create.status_code == 201
    created_backup = res_create.json()
    backup_name = created_backup["backup_name"]
    assert created_backup["include_config"] is False
    assert created_backup["size_bytes"] > 0

    res_list = client.get("/api/backups")
    assert res_list.status_code == 200
    assert any(item["backup_name"] == backup_name for item in res_list.json())

    # Thêm sách mới sau khi sao lưu
    client.post("/api/books", json={"title": "Sách thêm sau sao lưu"})
    assert len(client.get("/api/books").json()) == 2

    res_restore = client.post(f"/api/backups/{backup_name}/restore")
    assert res_restore.status_code == 200
    safety_name = res_restore.json().get("safety_backup_name")
    assert safety_name and safety_name.endswith(".zip")

    # Đăng nhập lại nếu phiên bị thay đổi sau khôi phục
    books_res = client.get("/api/books")
    if books_res.status_code == 401:
        assert client.post("/api/auth/login", json={"password": _SAMPLE_PW}).status_code == 204
        books_res = client.get("/api/books")

    assert books_res.status_code == 200
    books_after = books_res.json()
    assert len(books_after) == 1
    assert books_after[0]["id"] == b1["id"]

    # Tên bản sao lưu sai định dạng -> 400
    res_bad_restore = client.post("/api/backups/novelapp_sai_ten.zip/restore")
    assert res_bad_restore.status_code == 400


def test_nv04_export_book_and_chapter_via_api(tmp_path: Path):
    """Xuất qua API: content-type text/markdown hoặc text/plain, content-disposition có attachment và tên file đúng; export_format=pdf -> 400."""
    client = _make_auth_client(tmp_path)

    book = client.post(
        "/api/books",
        json={"title": "Hồi ức mùa hạ ở phố Hàng Đường"},
    ).json()
    chap = client.post(
        f"/api/books/{book['id']}/chapters",
        json={"title": "Chiều cuối thu"},
    ).json()
    client.post(
        f"/api/chapters/{chap['id']}/chapter_versions",
        json={"content": "Lá vàng rơi trên mặt hồ."},
    )

    res_book_md = client.get(f"/api/books/{book['id']}/export?export_format=md")
    assert res_book_md.status_code == 200
    assert res_book_md.headers["content-type"].startswith("text/markdown")
    cd_book = res_book_md.headers.get("content-disposition", "")
    assert "attachment" in cd_book
    assert "hoi_uc_mua_ha_o_pho_hang_duong.md" in cd_book
    assert "# Hồi ức mùa hạ ở phố Hàng Đường" in res_book_md.text
    assert "## Chương 1: Chiều cuối thu" in res_book_md.text

    res_chap_txt = client.get(f"/api/chapters/{chap['id']}/export?export_format=txt")
    assert res_chap_txt.status_code == 200
    assert res_chap_txt.headers["content-type"].startswith("text/plain")
    cd_chap = res_chap_txt.headers.get("content-disposition", "")
    assert "attachment" in cd_chap
    assert "hoi_uc_mua_ha_o_pho_hang_duong_chuong_1.txt" in cd_chap
    assert res_chap_txt.text == "Chương 1: Chiều cuối thu\n\nLá vàng rơi trên mặt hồ.\n"

    assert client.get(f"/api/books/{book['id']}/export?export_format=pdf").status_code == 400
    assert client.get(f"/api/chapters/{chap['id']}/export?export_format=pdf").status_code == 400
    assert client.get("/api/books/9999/export?export_format=txt").status_code == 404
    assert client.get("/api/chapters/9999/export?export_format=txt").status_code == 404


def test_api_purge_book_and_errors(tmp_path: Path):
    """5.1.4: POST /api/books/{book_id}/purge -> 204 khi ở thùng rác; chưa ở thùng rác -> 409; không có -> 404; chưa đăng nhập -> 401."""
    db_path = tmp_path / "novelapp.db"
    app_instance = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app_instance)
    unauth_client = TestClient(app_instance)

    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    assert unauth_client.post("/api/books/1/purge").status_code == 401

    b1 = client.post("/api/books", json={"title": "Sách 1 xóa hẳn"}).json()
    b2 = client.post("/api/books", json={"title": "Sách 2 giữ nguyên"}).json()

    c1 = client.post(f"/api/books/{b1['id']}/chapters", json={"title": "Chương 1 sách 1"}).json()
    client.post(f"/api/chapters/{c1['id']}/chapter_versions", json={"content": "Nội dung sách 1"})

    c2 = client.post(f"/api/books/{b2['id']}/chapters", json={"title": "Chương 1 sách 2"}).json()
    client.post(f"/api/chapters/{c2['id']}/chapter_versions", json={"content": "Nội dung sách 2"})

    # Chưa ở thùng rác -> 409
    res_not_trashed = client.post(f"/api/books/{b1['id']}/purge")
    assert res_not_trashed.status_code == 409
    assert res_not_trashed.json()["detail"] == "Chỉ xóa hẳn được sách đang ở thùng rác."

    # Không tồn tại -> 404
    assert client.post("/api/books/9999/purge").status_code == 404

    # Đưa b1 vào thùng rác rồi xóa hẳn -> 204
    assert client.delete(f"/api/books/{b1['id']}").status_code == 204
    res_purge = client.post(f"/api/books/{b1['id']}/purge")
    assert res_purge.status_code == 204

    assert client.get(f"/api/books/{b1['id']}").status_code == 404
    assert client.get(f"/api/chapters/{c1['id']}").status_code == 404
    assert client.get(f"/api/books/{b2['id']}").status_code == 200
    assert client.get(f"/api/chapters/{c2['id']}").status_code == 200

    conn = open_database(db_path)
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM chapter WHERE book_id = ?",
            (b1["id"],),
        ).fetchone()[0]
        == 0
    )
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM chapter_version WHERE chapter_id = ?",
            (c1["id"],),
        ).fetchone()[0]
        == 0
    )
    conn.close()


def test_api_change_password_success_and_revokes_other_sessions(tmp_path: Path):
    """5.2.3: Đổi mật khẩu thành công -> đăng nhập mật khẩu mới được, mật khẩu cũ không; phiên khác bị 401, phiên đang dùng vẫn 200."""
    app_instance = create_app(
        tmp_path / "novelapp.db",
        config_path=tmp_path / "config.toml",
    )
    client1 = TestClient(app_instance)
    client2 = TestClient(app_instance)

    assert client1.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    assert client2.post("/api/auth/login", json={"password": _SAMPLE_PW}).status_code == 204

    assert client1.get("/api/books").status_code == 200
    assert client2.get("/api/books").status_code == 200

    new_pw = "Mật-khẩu-mới-789"
    res_change = client1.post(
        "/api/auth/change_password",
        json={"old_password": _SAMPLE_PW, "new_password": new_pw},
    )
    assert res_change.status_code == 204

    # Phiên đang dùng (client1) vẫn dùng được (200), phiên thứ hai (client2) bị 401
    assert client1.get("/api/books").status_code == 200
    assert client2.get("/api/books").status_code == 401

    # Đăng nhập bằng mật khẩu cũ thất bại (401), mật khẩu mới thành công (204)
    client3 = TestClient(app_instance)
    assert client3.post("/api/auth/login", json={"password": _SAMPLE_PW}).status_code == 401
    assert client3.post("/api/auth/login", json={"password": new_pw}).status_code == 204


def test_api_change_password_wrong_old_short_new_and_brute_force_lockout(tmp_path: Path):
    """5.2.3: Mật khẩu cũ sai -> 401, mật khẩu không đổi; mật khẩu mới ngắn -> 400; sai 8 lần -> 429; chưa đăng nhập -> 401."""
    app_instance = create_app(
        tmp_path / "novelapp.db",
        config_path=tmp_path / "config.toml",
    )
    client = TestClient(app_instance)
    unauth = TestClient(app_instance)

    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    assert (
        unauth.post(
            "/api/auth/change_password",
            json={"old_password": _SAMPLE_PW, "new_password": "Mật-khẩu-mới-789"},
        ).status_code
        == 401
    )

    # Mật khẩu mới quá ngắn (< 8 ký tự) -> 400
    res_short = client.post(
        "/api/auth/change_password",
        json={"old_password": _SAMPLE_PW, "new_password": "Ngắn12"},
    )
    assert res_short.status_code == 400
    assert "8 ký tự" in res_short.json()["detail"]

    # Sai mật khẩu cũ 7 lần đầu -> 401 "Mật khẩu cũ không đúng."
    for _ in range(7):
        res_wrong = client.post(
            "/api/auth/change_password",
            json={"old_password": "Sai-mật-khẩu-123", "new_password": "Mật-khẩu-mới-789"},
        )
        assert res_wrong.status_code == 401
        assert res_wrong.json()["detail"] == "Mật khẩu cũ không đúng."

    # Lần thứ 8 sai -> 429
    res_8th = client.post(
        "/api/auth/change_password",
        json={"old_password": "Sai-mật-khẩu-123", "new_password": "Mật-khẩu-mới-789"},
    )
    assert res_8th.status_code == 429
    assert "10 phút" in res_8th.json()["detail"]

    # Khi đang khóa, gửi mật khẩu cũ đúng vẫn bị 429 và mật khẩu chưa đổi
    res_locked = client.post(
        "/api/auth/change_password",
        json={"old_password": _SAMPLE_PW, "new_password": "Mật-khẩu-mới-789"},
    )
    assert res_locked.status_code == 429

    app_instance.state.login_limiter.clear()
    check_client = TestClient(app_instance)
    assert check_client.post("/api/auth/login", json={"password": _SAMPLE_PW}).status_code == 204


def test_api_about_returns_version_and_notice_and_requires_auth(tmp_path: Path):
    """5.3.3: GET /api/about trả 200, app_version đúng hằng APP_VERSION, notice_text có chữ AGPL-3.0; chưa đăng nhập -> 401."""
    app_instance = create_app(
        tmp_path / "novelapp.db",
        config_path=tmp_path / "config.toml",
    )
    unauth = TestClient(app_instance)
    assert unauth.get("/api/about").status_code == 401

    client = _make_auth_client(tmp_path)
    res = client.get("/api/about")
    assert res.status_code == 200
    body = res.json()
    assert body["app_version"] == APP_VERSION
    assert body["app_version"] == "0.3.0"
    assert "AGPL-3.0" in body["notice_text"]


def test_api_about_missing_notice_file_returns_empty_string(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """5.3.2: Khi thiếu file NOTICE.md thì GET /api/about trả notice_text rỗng, không lỗi."""
    monkeypatch.setattr(about_module, "_NOTICE_PATH", tmp_path / "khong_co_notice.md")
    client = _make_auth_client(tmp_path)
    res = client.get("/api/about")
    assert res.status_code == 200
    assert res.json() == {"app_version": APP_VERSION, "notice_text": ""}


def test_api_world_unauthenticated_blocked(tmp_path: Path):
    """5.5.4: Chưa đăng nhập -> 401 ở các đường dẫn mới của phần Thiết định."""
    client = TestClient(create_app(tmp_path / "novelapp.db"))

    world_endpoints = [
        ("GET", "/api/books/1/setting_profile", None),
        ("PUT", "/api/books/1/setting_profile", {}),
        ("GET", "/api/books/1/fixed_facts", None),
        ("POST", "/api/books/1/fixed_facts", {"content": "Thử"}),
        ("PUT", "/api/fixed_facts/1", {"content": "Sửa"}),
        ("DELETE", "/api/fixed_facts/1", None),
        ("POST", "/api/fixed_facts/1/undelete", None),
        ("POST", "/api/fixed_facts/1/purge", None),
        ("GET", "/api/chapters/1/chapter_context", None),
        ("PUT", "/api/chapters/1/chapter_context", {}),
    ]
    for method, url, payload in world_endpoints:
        if payload is not None:
            res = client.request(method, url, json=payload)
        else:
            res = client.request(method, url)
        assert res.status_code == 401


def test_api_setting_profile_default_and_update(tmp_path: Path):
    """5.5.4: Hồ sơ qua API: mặc định khi chưa có hàng; ghi và đọc lại đúng; sách không có -> 404."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách hồ sơ API"}).json()["id"]

    assert client.get("/api/books/9999/setting_profile").status_code == 404
    assert client.put("/api/books/9999/setting_profile", json={}).status_code == 404

    res_def = client.get(f"/api/books/{book_id}/setting_profile")
    assert res_def.status_code == 200
    assert res_def.json() == {
        "book_id": book_id,
        "cultural_sphere": None,
        "temporal_era": None,
        "world_rule_mode": None,
        "story_elements": None,
        "narrative_pov": "third_limited",
        "pov_character_id": None,
        "calendar_kind": "none",
        "calendar_start_date": None,
        "custom_year_start": None,
        "custom_year_template": None,
    }

    valid_payload = {
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
        "story_elements": ["rebirth", "system"],
        "narrative_pov": "first_person",
    }
    res_put = client.put(f"/api/books/{book_id}/setting_profile", json=valid_payload)
    assert res_put.status_code == 200
    assert res_put.json() == {
        "book_id": book_id,
        **valid_payload,
        "pov_character_id": None,
        "calendar_kind": "none",
        "calendar_start_date": None,
        "custom_year_start": None,
        "custom_year_template": None,
    }
    assert client.get(f"/api/books/{book_id}/setting_profile").json() == res_put.json()


def test_api_setting_profile_invalid_enum_fields_report_vietnamese_names(tmp_path: Path):
    """5.5.4: Mỗi trường liệt kê của setting_profile nhận giá trị sai -> 400 có tên trường chữ Việt."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách lỗi liệt kê API"}).json()["id"]

    bad_field_cases = [
        ({"cultural_sphere": "sai_van_hoa"}, "Nếp sống"),
        ({"temporal_era": "sai_thoi_dai"}, "Thời của truyện"),
        ({"world_rule_mode": "sai_luat"}, "Sức mạnh khác thường"),
        ({"narrative_pov": "sai_ngoi"}, "Ngôi kể"),
    ]
    for bad_body, field_vi in bad_field_cases:
        res_bad = client.put(f"/api/books/{book_id}/setting_profile", json=bad_body)
        assert res_bad.status_code == 400
        assert field_vi in res_bad.json()["detail"]


def test_api_setting_profile_vn_period_unknown_key_and_pov_character_errors(tmp_path: Path):
    """5.5.4: vn_period -> 400 khóa lạ; Việt Nam + Cận đại -> 400; khóa lạ -> 400; pov_character_id khác null -> 400."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách lỗi mốc VN API"}).json()["id"]

    res_vn_period = client.put(
        f"/api/books/{book_id}/setting_profile",
        json={"vn_period": "since_2000"},
    )
    assert res_vn_period.status_code == 400
    assert (
        res_vn_period.json()["detail"]
        == "Trường không hợp lệ trong hồ sơ bối cảnh: 'vn_period'."
    )

    res_vn_wrong_era = client.put(
        f"/api/books/{book_id}/setting_profile",
        json={
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "early_modern_transitional",
        },
    )
    assert res_vn_wrong_era.status_code == 400
    assert (
        res_vn_wrong_era.json()["detail"]
        == "Truyện ở Việt Nam không chọn được thời Cận đại. Hãy chọn thời khác, hoặc chọn nếp sống Trung Hoa."
    )

    assert (
        client.put(
            f"/api/books/{book_id}/setting_profile",
            json={"unknown_key": "x"},
        ).status_code
        == 400
    )

    res_reg = client.put(
        f"/api/books/{book_id}/setting_profile",
        json={"default_register": "standard"},
    )
    assert res_reg.status_code == 400
    assert (
        res_reg.json()["detail"]
        == "Trường không hợp lệ trong hồ sơ bối cảnh: 'default_register'."
    )

    res_pov = client.put(
        f"/api/books/{book_id}/setting_profile",
        json={"pov_character_id": 5},
    )
    assert res_pov.status_code == 400
    assert res_pov.json()["detail"] == "Nhân vật điểm nhìn không hợp lệ: '5'."


def test_api_fixed_facts_create_reorder_trash_undelete_and_purge(tmp_path: Path):
    """5.5.4: Sự thật cố định qua API: tạo 3 mục 1..3; chuyển 3 lên 1; xóa mềm mục giữa; lấy lại về cuối; xóa hẳn."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách sự thật API"}).json()["id"]

    f1 = client.post(
        f"/api/books/{book_id}/fixed_facts",
        json={"content": "Sự thật thứ nhất"},
    )
    f2 = client.post(
        f"/api/books/{book_id}/fixed_facts",
        json={"content": "Sự thật thứ hai"},
    )
    f3 = client.post(
        f"/api/books/{book_id}/fixed_facts",
        json={"content": "Sự thật thứ ba"},
    )
    assert f1.status_code == 201 and f2.status_code == 201 and f3.status_code == 201
    id1, id2, id3 = f1.json()["id"], f2.json()["id"], f3.json()["id"]
    assert [f1.json()["position"], f2.json()["position"], f3.json()["position"]] == [1, 2, 3]

    # Chuyển mục 3 lên vị trí 1 -> thứ tự mới: id3 (1), id1 (2), id2 (3)
    res_move = client.put(f"/api/fixed_facts/{id3}", json={"position": 1})
    assert res_move.status_code == 200
    list_after_move = client.get(f"/api/books/{book_id}/fixed_facts").json()
    assert [item["id"] for item in list_after_move] == [id3, id1, id2]
    assert [item["position"] for item in list_after_move] == [1, 2, 3]

    # Xóa mềm mục giữa (id1, đang ở vị trí 2) -> 204
    res_del = client.delete(f"/api/fixed_facts/{id1}")
    assert res_del.status_code == 204

    active_list = client.get(f"/api/books/{book_id}/fixed_facts").json()
    assert [item["id"] for item in active_list] == [id3, id2]
    assert [item["position"] for item in active_list] == [1, 2]

    all_list = client.get(f"/api/books/{book_id}/fixed_facts?include_deleted=true").json()
    assert len(all_list) == 3
    assert [item["id"] for item in all_list] == [id3, id2, id1]
    assert all_list[2]["deleted"] == 1

    # Lấy lại -> 204, mục đó về cuối (vị trí 3)
    res_undel = client.post(f"/api/fixed_facts/{id1}/undelete")
    assert res_undel.status_code == 204
    restored_list = client.get(f"/api/books/{book_id}/fixed_facts").json()
    assert [item["id"] for item in restored_list] == [id3, id2, id1]
    assert [item["position"] for item in restored_list] == [1, 2, 3]

    # Xóa lại rồi xóa hẳn -> mất hẳn khỏi include_deleted=true
    assert client.delete(f"/api/fixed_facts/{id1}").status_code == 204
    assert client.post(f"/api/fixed_facts/{id1}/purge").status_code == 204
    after_purge = client.get(
        f"/api/books/{book_id}/fixed_facts?include_deleted=true"
    ).json()
    assert [item["id"] for item in after_purge] == [id3, id2]


def test_api_fixed_facts_validation_and_not_found_errors(tmp_path: Path):
    """5.5.4: Sự thật cố định qua API: rỗng/501 ký tự -> 400; xóa hẳn mục chưa xóa -> 400; chuyển vị trí mục đã xóa -> 400; không có -> 404."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách lỗi sự thật API"}).json()["id"]

    assert (
        client.post(
            f"/api/books/{book_id}/fixed_facts",
            json={"content": "   "},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/books/{book_id}/fixed_facts",
            json={"content": "a" * 501},
        ).status_code
        == 400
    )

    fact_id = client.post(
        f"/api/books/{book_id}/fixed_facts",
        json={"content": "Sự thật hợp lệ"},
    ).json()["id"]

    # Xóa hẳn mục chưa xóa -> 400
    assert client.post(f"/api/fixed_facts/{fact_id}/purge").status_code == 400

    # Đưa vào thùng rác rồi thử chuyển vị trí -> 400
    assert client.delete(f"/api/fixed_facts/{fact_id}").status_code == 204
    assert client.put(f"/api/fixed_facts/{fact_id}", json={"position": 1}).status_code == 400

    # Không có -> 404
    assert client.get("/api/books/9999/fixed_facts").status_code == 404
    assert (
        client.post("/api/books/9999/fixed_facts", json={"content": "Thử"}).status_code
        == 404
    )
    assert client.put("/api/fixed_facts/9999", json={"content": "Thử"}).status_code == 404
    assert client.delete("/api/fixed_facts/9999").status_code == 404
    assert client.post("/api/fixed_facts/9999/undelete").status_code == 404
    assert client.post("/api/fixed_facts/9999/purge").status_code == 404


def test_api_chapter_context_default_update_and_validation(tmp_path: Path):
    """5.5.4: Bối cảnh chương qua API: mặc định; ghi/đọc lại; tone/story_layer sai -> 400; present_character_ids khác rỗng -> 400; chương lạ -> 404."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách bối cảnh chương API"}).json()["id"]
    c1_id = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 1"}).json()["id"]

    res_def = client.get(f"/api/chapters/{c1_id}/chapter_context")
    assert res_def.status_code == 200
    assert res_def.json() == {
        "chapter_id": c1_id,
        "location": "",
        "present_character_ids": [],
        "tone": None,
        "story_layer": "main",
    }

    res_put = client.put(
        f"/api/chapters/{c1_id}/chapter_context",
        json={
            "location": "Phòng khách nhà cổ",
            "present_character_ids": [],
            "tone": "formal",
            "story_layer": "nested_story",
        },
    )
    assert res_put.status_code == 200
    assert res_put.json() == {
        "chapter_id": c1_id,
        "location": "Phòng khách nhà cổ",
        "present_character_ids": [],
        "tone": "formal",
        "story_layer": "nested_story",
    }
    assert client.get(f"/api/chapters/{c1_id}/chapter_context").json() == res_put.json()

    assert (
        client.put(
            f"/api/chapters/{c1_id}/chapter_context",
            json={"tone": "sai_tone"},
        ).status_code
        == 400
    )
    assert (
        client.put(
            f"/api/chapters/{c1_id}/chapter_context",
            json={"story_layer": "sai_tang"},
        ).status_code
        == 400
    )
    res_bad_chars = client.put(
        f"/api/chapters/{c1_id}/chapter_context",
        json={"present_character_ids": [1, 2]},
    )
    assert res_bad_chars.status_code == 400
    assert res_bad_chars.json()["detail"] == "Nhân vật có mặt không hợp lệ: '1'."
    assert client.get("/api/chapters/9999/chapter_context").status_code == 404
    assert client.put("/api/chapters/9999/chapter_context", json={}).status_code == 404


def test_api_purge_book_and_chapter_with_world_data(tmp_path: Path):
    """5.5.4: Xóa hẳn sách có hồ sơ + 2 sự thật (1 chưa xóa, 1 ở thùng rác) + bối cảnh chương; xóa hẳn chương có bối cảnh."""
    db_path = tmp_path / "novelapp.db"
    app_instance = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app_instance)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204

    book_id = client.post("/api/books", json={"title": "Sách xóa hẳn kèm thiết định"}).json()["id"]
    c1_id = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 1"}).json()["id"]
    c2_id = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 2"}).json()["id"]

    assert (
        client.put(
            f"/api/books/{book_id}/setting_profile",
            json={"cultural_sphere": "vn_indigenous"},
        ).status_code
        == 200
    )
    f_keep = client.post(
        f"/api/books/{book_id}/fixed_facts",
        json={"content": "Sự thật giữ lại"},
    ).json()
    f_trash = client.post(
        f"/api/books/{book_id}/fixed_facts",
        json={"content": "Sự thật đã xóa"},
    ).json()
    assert f_keep["id"] != f_trash["id"]
    assert client.delete(f"/api/fixed_facts/{f_trash['id']}").status_code == 204
    assert (
        client.put(
            f"/api/chapters/{c1_id}/chapter_context",
            json={"location": "Phòng khách"},
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/chapters/{c2_id}/chapter_context",
            json={"location": "Sân ga"},
        ).status_code
        == 200
    )

    assert client.delete(f"/api/chapters/{c1_id}").status_code == 204

    assert client.delete(f"/api/books/{book_id}").status_code == 204
    assert client.post(f"/api/books/{book_id}/purge").status_code == 204

    conn = open_database(db_path)
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM setting_profile WHERE book_id = ?",
            (book_id,),
        ).fetchone()[0]
        == 0
    )
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM fixed_fact WHERE book_id = ?",
            (book_id,),
        ).fetchone()[0]
        == 0
    )
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM chapter_context WHERE chapter_id IN (?, ?)",
            (c1_id, c2_id),
        ).fetchone()[0]
        == 0
    )
    conn.close()


def test_api_character_unauthenticated(tmp_path: Path):
    """Chưa đăng nhập trả về 401 ở GET /api/books/1/characters và các endpoint nhân vật."""
    client = TestClient(create_app(tmp_path / "novelapp.db"))
    res = client.get("/api/books/1/characters")
    assert res.status_code == 401

    assert client.post("/api/books/1/characters", json={"name": "A"}).status_code == 401
    assert client.put("/api/characters/1", json={"name": "B"}).status_code == 401
    assert client.delete("/api/characters/1").status_code == 401
    assert client.post("/api/characters/1/undelete").status_code == 401
    assert client.post("/api/characters/1/purge").status_code == 401


def test_api_character_create_and_list_json_schema(tmp_path: Path):
    """POST -> 201, GET -> 200, trường JSON đúng tên 15 cột, aliases là mảng."""
    client = _make_auth_client(tmp_path)
    book = client.post("/api/books", json={"title": "Sách thử nhân vật"}).json()
    b_id = book["id"]

    res_create = client.post(
        f"/api/books/{b_id}/characters",
        json={
            "name": "Lê Văn C",
            "aliases": ["C bé", "Ba C"],
            "gender": "male",
            "age": 30,
            "generation": "young_adult",
            "tier": "support",
            "core_json": {
                "identity": "Thương nhân nhanh nhẹn",
                "knowledge_voice": "Hào sảng",
                "inner_nature": "Mở rộng tiệm",
            },
            "regional_voice": "standard",
            "notes": "Nhân vật hỗ trợ",
        },
    )
    assert res_create.status_code == 201
    data = res_create.json()
    assert data["book_id"] == b_id
    assert data["name"] == "Lê Văn C"
    assert isinstance(data["aliases"], list)
    assert data["aliases"] == ["C bé", "Ba C"]
    assert data["gender"] == "male"
    assert data["age"] == 30
    assert data["generation"] == "young_adult"
    assert data["role"] == ""
    assert data["tier"] == "support"
    assert data["core_json"] == {
        "identity": "Thương nhân nhanh nhẹn",
        "knowledge_voice": "Hào sảng",
        "inner_nature": "Mở rộng tiệm",
    }
    assert data["regional_voice"] == "standard"
    assert data["notes"] == "Nhân vật hỗ trợ"
    assert data["deleted"] == 0
    assert "id" in data

    res_list = client.get(f"/api/books/{b_id}/characters")
    assert res_list.status_code == 200
    items = res_list.json()
    assert len(items) == 1
    assert items[0]["name"] == "Lê Văn C"
    assert isinstance(items[0]["aliases"], list)


def test_api_character_validation_errors_and_not_found(tmp_path: Path):
    """Lỗi dữ liệu -> 400 kèm detail đúng chữ; sách không có -> 404."""
    client = _make_auth_client(tmp_path)
    book = client.post("/api/books", json={"title": "Sách thử lỗi"}).json()
    b_id = book["id"]

    # Tên rỗng -> 400
    r_empty = client.post(f"/api/books/{b_id}/characters", json={"name": ""})
    assert r_empty.status_code == 400
    assert r_empty.json()["detail"] == "Tên nhân vật không được để trống."

    # Khóa lạ -> 400
    r_bad_key = client.post(
        f"/api/books/{b_id}/characters",
        json={"name": "Linh", "invalid_key": "x"},
    )
    assert r_bad_key.status_code == 400
    assert r_bad_key.json()["detail"] == "Trường không hợp lệ trong nhân vật: 'invalid_key'."

    # Gửi role -> 400
    r_role = client.post(
        f"/api/books/{b_id}/characters",
        json={"name": "Linh", "role": "Vai phụ"},
    )
    assert r_role.status_code == 400
    assert r_role.json()["detail"] == "Trường không hợp lệ trong nhân vật: 'role'."

    # Giọng vùng ngoài standard -> 400
    r_locked_voice = client.post(
        f"/api/books/{b_id}/characters",
        json={"name": "Linh", "regional_voice": "southern"},
    )
    assert r_locked_voice.status_code == 400
    assert (
        r_locked_voice.json()["detail"]
        == "Giá trị regional_voice không hợp lệ: 'southern'."
    )

    # Sách không có -> 404
    r_no_book = client.post("/api/books/9999/characters", json={"name": "Linh"})
    assert r_no_book.status_code == 404
    assert r_no_book.json()["detail"] == "Không tìm thấy sách có id=9999."

    r_no_book_list = client.get("/api/books/9999/characters")
    assert r_no_book_list.status_code == 404
    assert r_no_book_list.json()["detail"] == "Không tìm thấy sách có id=9999."


def test_api_character_crud_lifecycle_and_trash(tmp_path: Path):
    """PUT sửa từng phần, DELETE, include_deleted, undelete (kể cả trùng tên), purge, 404."""
    client = _make_auth_client(tmp_path)
    book = client.post("/api/books", json={"title": "Sách vòng đời"}).json()
    b_id = book["id"]

    c1 = client.post(f"/api/books/{b_id}/characters", json={"name": "Linh"}).json()
    c1_id = c1["id"]

    # PUT sửa từng phần -> 200
    res_put = client.put(
        f"/api/characters/{c1_id}",
        json={"core_json": {"inner_nature": "Học võ"}},
    )
    assert res_put.status_code == 200
    assert res_put.json()["core_json"] == {"inner_nature": "Học võ"}
    assert res_put.json()["name"] == "Linh"

    # DELETE -> 204
    assert client.delete(f"/api/characters/{c1_id}").status_code == 204

    # GET ?include_deleted=true thấy deleted: 1
    res_inc = client.get(f"/api/books/{b_id}/characters?include_deleted=true")
    assert res_inc.status_code == 200
    assert len(res_inc.json()) == 1
    assert res_inc.json()[0]["deleted"] == 1

    # Tạo nhân vật khác cùng tên khi c1 đang ở thùng rác -> 201
    c2 = client.post(f"/api/books/{b_id}/characters", json={"name": "Linh"}).json()
    assert c2["id"] != c1_id

    # /undelete khi trùng tên -> 400
    res_undel_dup = client.post(f"/api/characters/{c1_id}/undelete")
    assert res_undel_dup.status_code == 400
    assert res_undel_dup.json()["detail"] == "Đã có nhân vật tên 'Linh' trong sách này."

    # Xóa c2 để lấy lại c1
    assert client.delete(f"/api/characters/{c2['id']}").status_code == 204

    # /undelete -> 204
    assert client.post(f"/api/characters/{c1_id}/undelete").status_code == 204

    # /purge nhân vật chưa xóa -> 400
    res_purge_active = client.post(f"/api/characters/{c1_id}/purge")
    assert res_purge_active.status_code == 400
    assert res_purge_active.json()["detail"] == "Chỉ xóa hẳn được nhân vật đang ở thùng rác."

    # DELETE rồi /purge -> 204
    assert client.delete(f"/api/characters/{c1_id}").status_code == 204
    assert client.post(f"/api/characters/{c1_id}/purge").status_code == 204

    # PUT/DELETE/undelete/purge id không có -> 404
    assert client.put("/api/characters/9999", json={"name": "A"}).status_code == 404
    assert client.delete("/api/characters/9999").status_code == 404
    assert client.post("/api/characters/9999/undelete").status_code == 404
    assert client.post("/api/characters/9999/purge").status_code == 404


def test_api_character_purge_book_with_characters(tmp_path: Path):
    """POST /api/books/{id}/purge (sách ở thùng rác, có nhân vật) -> 204."""
    db_path = tmp_path / "novelapp.db"
    app_instance = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app_instance)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204

    book = client.post("/api/books", json={"title": "Sách xóa kèm nhân vật"}).json()
    b_id = book["id"]

    c_active = client.post(f"/api/books/{b_id}/characters", json={"name": "NV Active"}).json()
    c_trash = client.post(f"/api/books/{b_id}/characters", json={"name": "NV Trash"}).json()
    assert client.delete(f"/api/characters/{c_trash['id']}").status_code == 204

    # Đưa sách vào thùng rác rồi xóa hẳn sách
    assert client.delete(f"/api/books/{b_id}").status_code == 204
    assert client.post(f"/api/books/{b_id}/purge").status_code == 204

    conn = open_database(db_path)
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM character WHERE book_id = ?",
            (b_id,),
        ).fetchone()[0]
        == 0
    )
    conn.close()


def test_api_foreshadow_unauthenticated_and_crud_lifecycle(tmp_path: Path):
    """Chưa đăng nhập -> 401 cho cả 18 đường dẫn mới; vòng đời đầy đủ của phục bút qua API."""
    unauth = TestClient(create_app(tmp_path / "novelapp.db"))
    for res_plural, item_body in (
        ("lore_entries", {"title": "A"}),
        ("plot_threads", {"title": "A"}),
        ("foreshadows", {"content": "A"}),
    ):
        assert unauth.get(f"/api/books/1/{res_plural}").status_code == 401
        assert (
            unauth.post(f"/api/books/1/{res_plural}", json=item_body).status_code
            == 401
        )
        assert unauth.put(f"/api/{res_plural}/1", json=item_body).status_code == 401
        assert unauth.delete(f"/api/{res_plural}/1").status_code == 401
        assert unauth.post(f"/api/{res_plural}/1/undelete").status_code == 401
        assert unauth.post(f"/api/{res_plural}/1/purge").status_code == 401

    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách phục bút API"}).json()["id"]

    res_create = client.post(
        f"/api/books/{b_id}/foreshadows",
        json={
            "content": "Chiếc trâm ngọc bị gãy làm đôi.",
            "status": "open",
            "planted_chapter_number": 1,
            "long_running": True,
        },
    )
    assert res_create.status_code == 201
    f1 = res_create.json()
    assert f1["book_id"] == b_id
    assert f1["content"] == "Chiếc trâm ngọc bị gãy làm đôi."
    assert f1["status"] == "open"
    assert f1["planted_chapter_number"] == 1
    assert f1["resolved_chapter_number"] is None
    assert f1["long_running"] == 1
    assert f1["deleted"] == 0

    res_list = client.get(f"/api/books/{b_id}/foreshadows")
    assert res_list.status_code == 200
    assert len(res_list.json()) == 1

    res_put = client.put(
        f"/api/foreshadows/{f1['id']}",
        json={"status": "resolved", "resolved_chapter_number": 4},
    )
    assert res_put.status_code == 200
    assert res_put.json()["status"] == "resolved"
    assert res_put.json()["resolved_chapter_number"] == 4

    assert client.delete(f"/api/foreshadows/{f1['id']}").status_code == 204
    assert client.get(f"/api/books/{b_id}/foreshadows").json() == []
    inc_list = client.get(
        f"/api/books/{b_id}/foreshadows?include_deleted=true"
    ).json()
    assert len(inc_list) == 1 and inc_list[0]["deleted"] == 1

    assert client.post(f"/api/foreshadows/{f1['id']}/undelete").status_code == 204
    assert len(client.get(f"/api/books/{b_id}/foreshadows").json()) == 1

    assert client.delete(f"/api/foreshadows/{f1['id']}").status_code == 204
    assert client.post(f"/api/foreshadows/{f1['id']}/purge").status_code == 204
    assert (
        client.get(f"/api/books/{b_id}/foreshadows?include_deleted=true").json()
        == []
    )


def test_api_foreshadow_validation_400_and_not_found_404(tmp_path: Path):
    """Phục bút qua API: lỗi dữ liệu -> 400 kèm detail đúng chữ; id không có -> 404."""
    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách lỗi phục bút"}).json()["id"]

    f1 = client.post(
        f"/api/books/{b_id}/foreshadows", json={"content": "Phục bút hợp lệ"}
    ).json()

    r_bad_key = client.post(
        f"/api/books/{b_id}/foreshadows",
        json={"content": "Thử", "bad_key": 1},
    )
    assert r_bad_key.status_code == 400
    assert (
        r_bad_key.json()["detail"]
        == "Trường không hợp lệ trong phục bút: 'bad_key'."
    )

    r_chap_order = client.post(
        f"/api/books/{b_id}/foreshadows",
        json={
            "content": "Thử",
            "planted_chapter_number": 5,
            "resolved_chapter_number": 3,
        },
    )
    assert r_chap_order.status_code == 400
    assert (
        r_chap_order.json()["detail"]
        == "Chương giải phải từ chương gieo trở về sau."
    )

    r_purge_active = client.post(f"/api/foreshadows/{f1['id']}/purge")
    assert r_purge_active.status_code == 400
    assert (
        r_purge_active.json()["detail"]
        == "Chỉ xóa hẳn được phục bút đang ở thùng rác."
    )

    assert client.get("/api/books/9999/foreshadows").status_code == 404
    assert (
        client.post(
            "/api/books/9999/foreshadows", json={"content": "Thử"}
        ).status_code
        == 404
    )
    assert (
        client.put("/api/foreshadows/9999", json={"content": "Thử"}).status_code
        == 404
    )
    assert client.delete("/api/foreshadows/9999").status_code == 404
    assert client.post("/api/foreshadows/9999/undelete").status_code == 404
    assert client.post("/api/foreshadows/9999/purge").status_code == 404


def test_api_lore_entry_crud_tree_trash_and_deleted_with_parent(tmp_path: Path):
    """Sổ thiết lập qua API: tạo cây, sửa, xóa mềm cả nhánh kèm deleted_with_parent, lấy lại và xóa hẳn."""
    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách sổ thiết lập API"}).json()[
        "id"
    ]

    r_a = client.post(
        f"/api/books/{b_id}/lore_entries",
        json={"title": "Mục gốc A", "content": "Nội dung A", "always_include": True},
    )
    assert r_a.status_code == 201
    node_a = r_a.json()
    assert node_a["always_include"] == 1
    assert node_a["deleted_with_parent"] == 0

    node_b = client.post(
        f"/api/books/{b_id}/lore_entries",
        json={"title": "Mục con B", "parent_id": node_a["id"]},
    ).json()
    node_c = client.post(
        f"/api/books/{b_id}/lore_entries",
        json={"title": "Mục cháu C", "parent_id": node_b["id"]},
    ).json()

    r_put = client.put(
        f"/api/lore_entries/{node_b['id']}",
        json={"content": "Nội dung B đã sửa"},
    )
    assert r_put.status_code == 200
    assert r_put.json()["content"] == "Nội dung B đã sửa"

    # Xóa A -> cả nhánh vào thùng rác: A có deleted_with_parent=0, B và C có deleted_with_parent=1
    assert client.delete(f"/api/lore_entries/{node_a['id']}").status_code == 204
    assert client.get(f"/api/books/{b_id}/lore_entries").json() == []

    trashed = {
        x["id"]: x
        for x in client.get(
            f"/api/books/{b_id}/lore_entries?include_deleted=true"
        ).json()
    }
    assert trashed[node_a["id"]]["deleted"] == 1
    assert trashed[node_a["id"]]["deleted_with_parent"] == 0
    assert trashed[node_b["id"]]["deleted"] == 1
    assert trashed[node_b["id"]]["deleted_with_parent"] == 1
    assert trashed[node_c["id"]]["deleted"] == 1
    assert trashed[node_c["id"]]["deleted_with_parent"] == 1

    # Lấy lại C khi cha còn ở thùng rác -> 400
    r_undel_child = client.post(f"/api/lore_entries/{node_c['id']}/undelete")
    assert r_undel_child.status_code == 400
    assert r_undel_child.json()["detail"] == "Lấy lại mục cha trước."

    # Lấy lại A -> cả A, B, C về
    assert client.post(f"/api/lore_entries/{node_a['id']}/undelete").status_code == 204
    assert len(client.get(f"/api/books/{b_id}/lore_entries").json()) == 3

    # Xóa mềm B rồi xóa hẳn B -> mất B và C, còn A
    assert client.delete(f"/api/lore_entries/{node_b['id']}").status_code == 204
    assert client.post(f"/api/lore_entries/{node_b['id']}/purge").status_code == 204
    remaining = client.get(
        f"/api/books/{b_id}/lore_entries?include_deleted=true"
    ).json()
    assert [x["id"] for x in remaining] == [node_a["id"]]


def test_api_lore_entry_validation_400_and_not_found_404(tmp_path: Path):
    """Sổ thiết lập qua API: 400 kèm detail đúng chữ (khóa lạ, cha sai, vượt 5 tầng, xóa hẳn chưa xóa) và 404."""
    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách lỗi sổ thiết lập"}).json()[
        "id"
    ]

    r_bad_key = client.post(
        f"/api/books/{b_id}/lore_entries",
        json={"title": "Thử", "position": 1},
    )
    assert r_bad_key.status_code == 400
    assert (
        r_bad_key.json()["detail"]
        == "Trường không hợp lệ trong sổ thiết lập: 'position'."
    )

    r_bad_parent = client.post(
        f"/api/books/{b_id}/lore_entries",
        json={"title": "Thử", "parent_id": 9999},
    )
    assert r_bad_parent.status_code == 400
    assert r_bad_parent.json()["detail"] == "Mục cha không hợp lệ: '9999'."

    # Tạo 5 tầng rồi thử tầng 6 -> 400 "Cây tối đa 5 tầng."
    parent_id = None
    first_id = None
    for depth in range(1, 6):
        node = client.post(
            f"/api/books/{b_id}/lore_entries",
            json={"title": f"Tầng {depth}", "parent_id": parent_id},
        ).json()
        if first_id is None:
            first_id = node["id"]
        parent_id = node["id"]

    r_depth_6 = client.post(
        f"/api/books/{b_id}/lore_entries",
        json={"title": "Tầng 6", "parent_id": parent_id},
    )
    assert r_depth_6.status_code == 400
    assert r_depth_6.json()["detail"] == "Cây tối đa 5 tầng."

    r_purge_active = client.post(f"/api/lore_entries/{first_id}/purge")
    assert r_purge_active.status_code == 400
    assert (
        r_purge_active.json()["detail"]
        == "Chỉ xóa hẳn được mục đang ở thùng rác."
    )

    assert client.get("/api/books/9999/lore_entries").status_code == 404
    assert (
        client.post("/api/books/9999/lore_entries", json={"title": "A"}).status_code
        == 404
    )
    assert client.put("/api/lore_entries/9999", json={"title": "A"}).status_code == 404
    assert client.delete("/api/lore_entries/9999").status_code == 404
    assert client.post("/api/lore_entries/9999/undelete").status_code == 404
    assert client.post("/api/lore_entries/9999/purge").status_code == 404


def test_api_plot_thread_crud_ordering_tree_trash_and_errors(tmp_path: Path):
    """Tuyến truyện qua API: tạo, thứ tự, sửa, xóa nhánh kèm deleted_with_parent, lấy lại, xóa hẳn, 400 và 404."""
    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách tuyến truyện API"}).json()[
        "id"
    ]

    p1 = client.post(
        f"/api/books/{b_id}/plot_threads",
        json={"title": "Quyển 1", "status": "active"},
    )
    assert p1.status_code == 201
    p1_id = p1.json()["id"]
    assert p1.json()["position"] == 1

    p2_id = client.post(
        f"/api/books/{b_id}/plot_threads",
        json={"title": "Quyển 2"},
    ).json()["id"]

    c1_id = client.post(
        f"/api/books/{b_id}/plot_threads",
        json={"title": "Hồi 1", "parent_id": p1_id},
    ).json()["id"]

    # Đổi thứ tự Quyển 2 lên vị trí 1
    res_reorder = client.put(f"/api/plot_threads/{p2_id}", json={"position": 1})
    assert res_reorder.status_code == 200
    assert res_reorder.json()["position"] == 1

    # Xóa mềm p1 (có con c1) -> 204; include_deleted thấy p1 (cờ 0), c1 (cờ 1)
    assert client.delete(f"/api/plot_threads/{p1_id}").status_code == 204
    by_id = {
        x["id"]: x
        for x in client.get(
            f"/api/books/{b_id}/plot_threads?include_deleted=true"
        ).json()
    }
    assert by_id[p1_id]["deleted"] == 1
    assert by_id[p1_id]["deleted_with_parent"] == 0
    assert by_id[c1_id]["deleted"] == 1
    assert by_id[c1_id]["deleted_with_parent"] == 1

    # Lấy lại c1 khi cha p1 ở thùng rác -> 400
    r_undel_c1 = client.post(f"/api/plot_threads/{c1_id}/undelete")
    assert r_undel_c1.status_code == 400
    assert r_undel_c1.json()["detail"] == "Lấy lại mục cha trước."

    # Lấy lại p1 -> 204, cả p1 và c1 về hoạt động
    assert client.post(f"/api/plot_threads/{p1_id}/undelete").status_code == 204
    assert len(client.get(f"/api/books/{b_id}/plot_threads").json()) == 3

    # Các lỗi 400 đặc thù của plot_thread
    r_pos_create = client.post(
        f"/api/books/{b_id}/plot_threads",
        json={"title": "Thử", "position": 1},
    )
    assert r_pos_create.status_code == 400
    assert (
        r_pos_create.json()["detail"]
        == "Trường không hợp lệ trong tuyến truyện: 'position'."
    )

    r_both = client.put(
        f"/api/plot_threads/{p2_id}",
        json={"parent_id": p1_id, "position": 1},
    )
    assert r_both.status_code == 400
    assert (
        r_both.json()["detail"]
        == "Đổi mục cha và đổi thứ tự làm riêng từng lần."
    )

    r_bad_pos = client.put(f"/api/plot_threads/{p2_id}", json={"position": 99})
    assert r_bad_pos.status_code == 400
    assert (
        r_bad_pos.json()["detail"]
        == "Vị trí tuyến truyện phải nằm trong khoảng 1..2."
    )

    r_purge_active = client.post(f"/api/plot_threads/{p2_id}/purge")
    assert r_purge_active.status_code == 400
    assert (
        r_purge_active.json()["detail"]
        == "Chỉ xóa hẳn được mục đang ở thùng rác."
    )

    # Xóa mềm rồi xóa hẳn p1 -> mất cả p1 và c1
    assert client.delete(f"/api/plot_threads/{p1_id}").status_code == 204
    assert client.post(f"/api/plot_threads/{p1_id}/purge").status_code == 204
    remaining = client.get(
        f"/api/books/{b_id}/plot_threads?include_deleted=true"
    ).json()
    assert [x["id"] for x in remaining] == [p2_id]

    # 404
    assert client.get("/api/books/9999/plot_threads").status_code == 404
    assert (
        client.post("/api/books/9999/plot_threads", json={"title": "A"}).status_code
        == 404
    )
    assert client.put("/api/plot_threads/9999", json={"title": "A"}).status_code == 404
    assert client.delete("/api/plot_threads/9999").status_code == 404
    assert client.post("/api/plot_threads/9999/undelete").status_code == 404
    assert client.post("/api/plot_threads/9999/purge").status_code == 404


def test_api_foreshadow_lore_plot_purge_book_with_all_three_tables(tmp_path: Path):
    """POST /api/books/{id}/purge sách có đủ 3 bảng mới (cả cây và mục đã xóa) -> 204, sạch dữ liệu."""
    db_path = tmp_path / "novelapp.db"
    app_instance = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app_instance)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204

    b_id = client.post("/api/books", json={"title": "Sách xóa hẳn đủ 3 bảng"}).json()[
        "id"
    ]

    l1 = client.post(
        f"/api/books/{b_id}/lore_entries", json={"title": "Thiết lập gốc"}
    ).json()
    l2 = client.post(
        f"/api/books/{b_id}/lore_entries",
        json={"title": "Thiết lập con", "parent_id": l1["id"]},
    ).json()
    assert client.delete(f"/api/lore_entries/{l2['id']}").status_code == 204

    p1 = client.post(
        f"/api/books/{b_id}/plot_threads", json={"title": "Tuyến gốc"}
    ).json()
    p2 = client.post(
        f"/api/books/{b_id}/plot_threads",
        json={"title": "Tuyến con", "parent_id": p1["id"]},
    ).json()
    assert client.delete(f"/api/plot_threads/{p2['id']}").status_code == 204

    f1 = client.post(
        f"/api/books/{b_id}/foreshadows", json={"content": "Phục bút 1"}
    ).json()
    assert client.delete(f"/api/foreshadows/{f1['id']}").status_code == 204

    assert client.delete(f"/api/books/{b_id}").status_code == 204
    assert client.post(f"/api/books/{b_id}/purge").status_code == 204

    conn = open_database(db_path)
    for table in ("lore_entry", "plot_thread", "foreshadow"):
        assert (
            conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE book_id = ?",
                (b_id,),
            ).fetchone()[0]
            == 0
        )
    conn.close()


def _empty_merge_counts():
    return dict(scene=0, dialogue_speaker=0, story_event=0, state_row=0,
                character_pair=0, address_term=0, character_goal=0, foreshadow=0)


def test_api_character_usage_and_pov_present_integration(tmp_path: Path):
    """GET /api/characters/{character_id}/usage trả 200 / 404 / 401; tích hợp pov_character_id, present_character_ids và purge qua API."""
    app_instance = create_app(
        tmp_path / "novelapp.db",
        config_path=tmp_path / "config.toml",
    )
    unauth = TestClient(app_instance)
    assert unauth.get("/api/characters/1/usage").status_code == 401

    client = TestClient(app_instance)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204

    assert client.get("/api/characters/9999/usage").status_code == 404

    b_id = client.post("/api/books", json={"title": "Sách tích hợp nhân vật API"}).json()[
        "id"
    ]
    ch1_id = client.post(
        f"/api/books/{b_id}/chapters", json={"title": "Chương 1", "number": 1}
    ).json()["id"]
    ch2_id = client.post(
        f"/api/books/{b_id}/chapters", json={"title": "Chương 2", "number": 2}
    ).json()["id"]
    ch3_id = client.post(
        f"/api/books/{b_id}/chapters", json={"title": "Chương 3", "number": 3}
    ).json()["id"]

    c1 = client.post(f"/api/books/{b_id}/characters", json={"name": "Ngọc"}).json()
    c2 = client.post(f"/api/books/{b_id}/characters", json={"name": "Bá Hiền"}).json()

    # Chưa dùng
    res_u0 = client.get(f"/api/characters/{c1['id']}/usage")
    assert res_u0.status_code == 200
    assert res_u0.json() == {
        "merge_counts": _empty_merge_counts(),
        "is_pov_character": False,
        "present_chapter_numbers": [],
        "written_chapter_numbers": [],
    }

    # Đặt c1 làm điểm nhìn và có mặt ở chương 3, chương 1, chương 2 (chương 2 xóa mềm)
    res_prof = client.put(
        f"/api/books/{b_id}/setting_profile",
        json={"pov_character_id": c1["id"]},
    )
    assert res_prof.status_code == 200
    assert res_prof.json()["pov_character_id"] == c1["id"]

    assert (
        client.put(
            f"/api/chapters/{ch3_id}/chapter_context",
            json={"present_character_ids": [c2["id"], c1["id"]]},
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/chapters/{ch1_id}/chapter_context",
            json={"present_character_ids": [c1["id"]]},
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/chapters/{ch2_id}/chapter_context",
            json={"present_character_ids": [c1["id"]]},
        ).status_code
        == 200
    )
    assert client.delete(f"/api/chapters/{ch2_id}").status_code == 204

    res_u1 = client.get(f"/api/characters/{c1['id']}/usage")
    assert res_u1.status_code == 200
    assert res_u1.json() == {
        "merge_counts": _empty_merge_counts(),
        "is_pov_character": True,
        "present_chapter_numbers": [1, 3],
        "written_chapter_numbers": [],
    }

    # Xóa mềm c1 -> giữ id ở hồ sơ và bối cảnh chương; xóa hẳn -> gỡ id
    assert client.delete(f"/api/characters/{c1['id']}").status_code == 204
    assert (
        client.get(f"/api/books/{b_id}/setting_profile").json()["pov_character_id"]
        == c1["id"]
    )
    assert client.post(f"/api/characters/{c1['id']}/purge").status_code == 204
    assert (
        client.get(f"/api/books/{b_id}/setting_profile").json()["pov_character_id"]
        is None
    )
    assert client.get(f"/api/chapters/{ch3_id}/chapter_context").json()[
        "present_character_ids"
    ] == [c2["id"]]


def test_api_setting_profile_pov_character_validation_400_and_trash_keep(
    tmp_path: Path,
):
    """PUT /api/books/{id}/setting_profile: pov_character_id không hợp lệ -> 400; đang ở thùng rác giữ id -> 200."""
    client = _make_auth_client(tmp_path)
    b1_id = client.post("/api/books", json={"title": "Sách 1"}).json()["id"]
    b2_id = client.post("/api/books", json={"title": "Sách 2"}).json()["id"]

    c1 = client.post(f"/api/books/{b1_id}/characters", json={"name": "Ngọc"}).json()
    c_other = client.post(
        f"/api/books/{b2_id}/characters", json={"name": "Khác sách"}
    ).json()
    c_trash = client.post(
        f"/api/books/{b1_id}/characters", json={"name": "Đã xóa"}
    ).json()
    assert client.delete(f"/api/characters/{c_trash['id']}").status_code == 204

    for bad_pov in (c_other["id"], c_trash["id"], 9999, "1", True):
        r_bad = client.put(
            f"/api/books/{b1_id}/setting_profile",
            json={"pov_character_id": bad_pov},
        )
        assert r_bad.status_code == 400
        assert (
            r_bad.json()["detail"]
            == f"Nhân vật điểm nhìn không hợp lệ: '{bad_pov}'."
        )

    assert (
        client.put(
            f"/api/books/{b1_id}/setting_profile",
            json={"pov_character_id": c1["id"]},
        ).status_code
        == 200
    )
    assert client.delete(f"/api/characters/{c1['id']}").status_code == 204

    r_keep = client.put(
        f"/api/books/{b1_id}/setting_profile",
        json={"pov_character_id": c1["id"], "cultural_sphere": "vn_indigenous"},
    )
    assert r_keep.status_code == 200
    assert r_keep.json()["pov_character_id"] == c1["id"]
    assert r_keep.json()["cultural_sphere"] == "vn_indigenous"


def test_api_chapter_context_present_character_ids_validation_400_and_trash_keep(
    tmp_path: Path,
):
    """PUT /api/chapters/{id}/chapter_context: present_character_ids sai -> 400; giữ id ở thùng rác -> 200."""
    client = _make_auth_client(tmp_path)
    b1_id = client.post("/api/books", json={"title": "Sách 1"}).json()["id"]
    b2_id = client.post("/api/books", json={"title": "Sách 2"}).json()["id"]
    ch_id = client.post(
        f"/api/books/{b1_id}/chapters", json={"title": "Chương 1"}
    ).json()["id"]

    c1 = client.post(f"/api/books/{b1_id}/characters", json={"name": "Ngọc"}).json()
    c2 = client.post(f"/api/books/{b1_id}/characters", json={"name": "Bá Hiền"}).json()
    c_other = client.post(
        f"/api/books/{b2_id}/characters", json={"name": "Khác sách"}
    ).json()
    c_trash = client.post(
        f"/api/books/{b1_id}/characters", json={"name": "Đã xóa"}
    ).json()
    assert client.delete(f"/api/characters/{c_trash['id']}").status_code == 204

    for bad_id in (c_other["id"], c_trash["id"], 9999):
        r_bad = client.put(
            f"/api/chapters/{ch_id}/chapter_context",
            json={"present_character_ids": [c1["id"], bad_id]},
        )
        assert r_bad.status_code == 400
        assert (
            r_bad.json()["detail"]
            == f"Nhân vật có mặt không hợp lệ: '{bad_id}'."
        )

    assert (
        client.put(
            f"/api/chapters/{ch_id}/chapter_context",
            json={"present_character_ids": [c2["id"], c1["id"]]},
        ).status_code
        == 200
    )
    assert client.delete(f"/api/characters/{c2['id']}").status_code == 204

    r_keep = client.put(
        f"/api/chapters/{ch_id}/chapter_context",
        json={
            "location": "Quán nước",
            "present_character_ids": [c2["id"], c1["id"]],
        },
    )
    assert r_keep.status_code == 200
    assert r_keep.json()["present_character_ids"] == [c2["id"], c1["id"]]


def test_api_character_usage_trashed_character_and_deleted_chapters(tmp_path: Path):
    """GET /api/characters/{id}/usage khi nhân vật ở thùng rác vẫn báo đúng chỗ dùng ở chương chưa xóa."""
    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách chỗ dùng API"}).json()["id"]
    ch1_id = client.post(
        f"/api/books/{b_id}/chapters", json={"title": "Chương 1", "number": 1}
    ).json()["id"]
    ch4_id = client.post(
        f"/api/books/{b_id}/chapters", json={"title": "Chương 4", "number": 4}
    ).json()["id"]

    c1 = client.post(f"/api/books/{b_id}/characters", json={"name": "Ngọc"}).json()
    client.put(
        f"/api/chapters/{ch4_id}/chapter_context",
        json={"present_character_ids": [c1["id"]]},
    )
    client.put(
        f"/api/chapters/{ch1_id}/chapter_context",
        json={"present_character_ids": [c1["id"]]},
    )
    assert client.delete(f"/api/characters/{c1['id']}").status_code == 204

    res = client.get(f"/api/characters/{c1['id']}/usage")
    assert res.status_code == 200
    assert res.json() == {
        "is_pov_character": False,
        "present_chapter_numbers": [1, 4],
        "written_chapter_numbers": [],
        "merge_counts": _empty_merge_counts(),
    }


def test_api_address_term_unauthenticated(tmp_path: Path):
    """Chưa đăng nhập trả về 401 cho cả 5 đường dẫn xưng hô."""
    unauth = TestClient(create_app(tmp_path / "novelapp.db"))
    assert unauth.get("/api/books/1/address_terms").status_code == 401
    assert (
        unauth.post(
            "/api/books/1/address_terms",
            json={
                "speaker_character_id": 1,
                "listener_character_id": 2,
                "self_term": "cháu",
                "listener_term": "bá",
            },
        ).status_code
        == 401
    )
    assert (
        unauth.put(
            "/api/address_terms/1", json={"self_term": "con"}
        ).status_code
        == 401
    )
    assert (
        unauth.post(
            "/api/address_terms/1/change",
            json={
                "valid_from_day": 10,
                "self_term": "anh",
                "listener_term": "em",
                "change_reason": "lý do",
            },
        ).status_code
        == 401
    )
    assert unauth.post("/api/address_terms/1/purge").status_code == 401


def test_api_address_term_create_list_update_and_change(tmp_path: Path):
    """POST 201, GET 200, PUT 200 sửa từng phần, POST /change 201 trả hàng mới và GET thấy đủ lịch sử."""
    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách xưng hô API"}).json()[
        "id"
    ]
    c_nam = client.post(
        f"/api/books/{b_id}/characters", json={"name": "Quân"}
    ).json()
    c_nu = client.post(
        f"/api/books/{b_id}/characters", json={"name": "Thảo"}
    ).json()

    r_create = client.post(
        f"/api/books/{b_id}/address_terms",
        json={
            "speaker_character_id": c_nam["id"],
            "listener_character_id": c_nu["id"],
            "self_term": "anh",
            "listener_term": "chị",
            "from_chapter_number": 1,
        },
    )
    assert r_create.status_code == 201
    row_1 = r_create.json()
    assert len(row_1) == 15
    assert row_1["self_term"] == "anh"
    assert row_1["listener_term"] == "chị"
    assert "situation" not in row_1
    assert row_1["valid_from_day"] is None
    assert row_1["valid_to_day"] is None
    assert row_1["self_term_variants"] == []
    assert row_1["listener_term_variants"] == []
    assert row_1["usage_note"] == ""

    # PUT sửa từng phần -> 200
    r_put = client.put(
        f"/api/address_terms/{row_1['id']}",
        json={"change_reason": "gọi lịch sự lúc mới quen"},
    )
    assert r_put.status_code == 200
    assert r_put.json()["change_reason"] == "gọi lịch sự lúc mới quen"
    assert r_put.json()["listener_term"] == "chị"

    # POST /change -> 201 trả hàng mới
    r_change = client.post(
        f"/api/address_terms/{row_1['id']}/change",
        json={
            "valid_from_day": 55,
            "self_term": "anh",
            "listener_term": "em",
            "change_reason": "thành người yêu",
            "from_chapter_number": 12,
        },
    )
    assert r_change.status_code == 201
    row_2 = r_change.json()
    assert row_2["id"] != row_1["id"]
    assert row_2["valid_from_day"] == 55
    assert row_2["valid_to_day"] is None
    assert row_2["listener_term"] == "em"
    assert row_2["change_reason"] == "thành người yêu"

    # GET thấy cả hai hàng
    r_list = client.get(f"/api/books/{b_id}/address_terms")
    assert r_list.status_code == 200
    items = r_list.json()
    assert [x["id"] for x in items] == [row_1["id"], row_2["id"]]
    assert items[0]["valid_to_day"] == 55
    assert items[0]["to_chapter_number"] == 12
    assert items[1]["valid_to_day"] is None


def test_api_address_term_purge_and_reopen(tmp_path: Path):
    """POST /api/address_terms/{id}/purge trả 204; xóa hàng mới vừa đổi thì mở lại hàng cũ."""
    client = _make_auth_client(tmp_path)
    b_id = client.post(
        "/api/books", json={"title": "Sách xóa xưng hô API"}
    ).json()["id"]
    c1 = client.post(
        f"/api/books/{b_id}/characters", json={"name": "Ngọc"}
    ).json()
    c2 = client.post(
        f"/api/books/{b_id}/characters", json={"name": "Bá Hiền"}
    ).json()

    r1 = client.post(
        f"/api/books/{b_id}/address_terms",
        json={
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "cháu",
            "listener_term": "bá",
        },
    ).json()
    r2 = client.post(
        f"/api/address_terms/{r1['id']}/change",
        json={
            "valid_from_day": 30,
            "self_term": "con",
            "listener_term": "bá",
            "change_reason": "nhận làm con nuôi",
            "from_chapter_number": 8,
        },
    ).json()

    r_purge = client.post(f"/api/address_terms/{r2['id']}/purge")
    assert r_purge.status_code == 204

    items = client.get(f"/api/books/{b_id}/address_terms").json()
    assert len(items) == 1
    assert items[0]["id"] == r1["id"]
    assert items[0]["valid_to_day"] is None
    assert items[0]["to_chapter_number"] is None


def test_api_address_term_validation_400_and_not_found_404(tmp_path: Path):
    """Kiểm tra 400 đúng chữ (chồng khoảng, người nói = người nghe, đổi hàng đã đóng) và 404 ở các đường dẫn."""
    client = _make_auth_client(tmp_path)
    b_id = client.post(
        "/api/books", json={"title": "Sách lỗi xưng hô API"}
    ).json()["id"]
    c1 = client.post(
        f"/api/books/{b_id}/characters", json={"name": "Quân"}
    ).json()
    c2 = client.post(
        f"/api/books/{b_id}/characters", json={"name": "Thảo"}
    ).json()

    # Người nói = người nghe -> 400
    r_same = client.post(
        f"/api/books/{b_id}/address_terms",
        json={
            "speaker_character_id": c1["id"],
            "listener_character_id": c1["id"],
            "self_term": "tôi",
            "listener_term": "tôi",
        },
    )
    assert r_same.status_code == 400
    assert (
        r_same.json()["detail"]
        == "Người nói và người nghe phải là hai nhân vật khác nhau."
    )

    row_1 = client.post(
        f"/api/books/{b_id}/address_terms",
        json={
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "anh",
            "listener_term": "chị",
        },
    ).json()

    # Chồng khoảng -> 400
    r_overlap = client.post(
        f"/api/books/{b_id}/address_terms",
        json={
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "anh",
            "listener_term": "em",
            "valid_from_day": 10,
        },
    )
    assert r_overlap.status_code == 400
    assert (
        r_overlap.json()["detail"]
        == "Ở thời điểm này trong truyện, chiều này đã có cách xưng hô. Muốn đổi cách gọi thì bấm Đổi xưng hô."
    )

    # Đổi sang hàng 2 để đóng hàng 1, rồi thử đổi tiếp hàng 1 đã đóng -> 400
    client.post(
        f"/api/address_terms/{row_1['id']}/change",
        json={
            "valid_from_day": 55,
            "self_term": "anh",
            "listener_term": "em",
            "change_reason": "thành người yêu",
        },
    )
    r_closed = client.post(
        f"/api/address_terms/{row_1['id']}/change",
        json={
            "valid_from_day": 60,
            "self_term": "mình",
            "listener_term": "em",
            "change_reason": "cưới nhau",
        },
    )
    assert r_closed.status_code == 400
    assert (
        r_closed.json()["detail"]
        == "Chỉ đổi được xưng hô đang dùng (hàng chưa đóng)."
    )

    # 404 ở GET/POST theo sách và PUT / /change / /purge theo id
    assert client.get("/api/books/9999/address_terms").status_code == 404
    assert (
        client.post(
            "/api/books/9999/address_terms",
            json={
                "speaker_character_id": c1["id"],
                "listener_character_id": c2["id"],
                "self_term": "anh",
                "listener_term": "em",
            },
        ).status_code
        == 404
    )
    assert (
        client.put(
            "/api/address_terms/9999", json={"self_term": "tôi"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/address_terms/9999/change",
            json={
                "valid_from_day": 10,
                "self_term": "anh",
                "listener_term": "em",
                "change_reason": "lý do",
            },
        ).status_code
        == 404
    )
    assert client.post("/api/address_terms/9999/purge").status_code == 404


def test_api_address_term_variants_create_update_change(tmp_path: Path):
    """API xưng hô hỗ trợ đầy đủ self_term_variants, listener_term_variants và usage_note."""
    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách test API xưng hô biến thể"}).json()[
        "id"
    ]
    c1 = client.post(
        f"/api/books/{b_id}/characters", json={"name": "Cậu Khoa"}
    ).json()
    c2 = client.post(
        f"/api/books/{b_id}/characters", json={"name": "Cháu Tuấn"}
    ).json()

    # 1. POST tạo có 3 trường mới
    payload = {
        "speaker_character_id": c1["id"],
        "listener_character_id": c2["id"],
        "self_term": "cậu",
        "listener_term": "cháu",
        "self_term_variants": ["tao"],
        "listener_term_variants": ["Khoa", "cu", "mày"],
        "usage_note": "Gọi 'cu', 'mày' khi trêu hay sai vặt; trước mặt khách gọi 'cháu'.",
    }
    res_create = client.post(f"/api/books/{b_id}/address_terms", json=payload)
    assert res_create.status_code == 201
    created = res_create.json()
    assert created["self_term_variants"] == ["tao"]
    assert created["listener_term_variants"] == ["Khoa", "cu", "mày"]
    assert created["usage_note"] == payload["usage_note"]

    # 2. GET danh sách trả đúng các trường
    res_list = client.get(f"/api/books/{b_id}/address_terms")
    assert res_list.status_code == 200
    items = res_list.json()
    assert len(items) == 1
    assert items[0]["self_term_variants"] == ["tao"]
    assert items[0]["listener_term_variants"] == ["Khoa", "cu", "mày"]
    assert items[0]["usage_note"] == payload["usage_note"]

    # 3. PUT sửa từng phần
    res_put = client.put(
        f"/api/address_terms/{created['id']}",
        json={
            "self_term_variants": ["mình"],
            "usage_note": "Ghi chú đã cập nhật.",
        },
    )
    assert res_put.status_code == 200
    updated = res_put.json()
    assert updated["self_term_variants"] == ["mình"]
    assert updated["listener_term_variants"] == ["Khoa", "cu", "mày"]
    assert updated["usage_note"] == "Ghi chú đã cập nhật."

    # 4. POST /change mang theo 3 trường
    res_change = client.post(
        f"/api/address_terms/{created['id']}/change",
        json={
            "valid_from_day": 30,
            "self_term": "tôi",
            "listener_term": "anh",
            "change_reason": "bất hòa",
            "self_term_variants": [],
            "listener_term_variants": ["ông"],
            "usage_note": "Chỉ gọi ông khi bực tức.",
        },
    )
    assert res_change.status_code == 201
    changed = res_change.json()
    assert changed["self_term_variants"] == []
    assert changed["listener_term_variants"] == ["ông"]
    assert changed["usage_note"] == "Chỉ gọi ông khi bực tức."

    # 5. Bắt lỗi 400 khi dữ liệu không hợp lệ
    res_err = client.post(
        f"/api/books/{b_id}/address_terms",
        json={
            "speaker_character_id": c2["id"],
            "listener_character_id": c1["id"],
            "self_term": "cháu",
            "listener_term": "cậu",
            "self_term_variants": ["cháu"],  # trùng cách chính
        },
    )
    assert res_err.status_code == 400
    assert "Cách xưng khác bị trùng: 'cháu'." in res_err.json()["detail"]


def test_api_story_event_lifecycle_and_errors(tmp_path: Path):
    """Kiểm tra API story_event: 401, luồng tạo, list, put, delete (200), undelete (200), purge (204), 404."""
    # 1. 401 khi chưa xác thực
    unauth_client = TestClient(create_app(tmp_path / "unauth.db"))
    assert unauth_client.get("/api/books/1/story_events").status_code == 401
    assert unauth_client.post("/api/books/1/story_events", json={"content": "A"}).status_code == 401
    assert unauth_client.put("/api/story_events/1", json={"content": "A"}).status_code == 401
    assert unauth_client.delete("/api/story_events/1").status_code == 401
    assert unauth_client.post("/api/story_events/1/undelete").status_code == 401
    assert unauth_client.post("/api/story_events/1/purge").status_code == 401

    # 2. Luồng có xác thực
    client = _make_auth_client(tmp_path)
    res_b = client.post("/api/books", json={"title": "Sách sự kiện API"})
    assert res_b.status_code == 201
    b_id = res_b.json()["id"]

    # Tạo
    res_create = client.post(
        f"/api/books/{b_id}/story_events",
        json={"content": "Ngọc cãi nhau với bá Hiền ở bếp", "story_day": 10},
    )
    assert res_create.status_code == 201
    ev = res_create.json()
    assert ev["content"] == "Ngọc cãi nhau với bá Hiền ở bếp"
    assert ev["story_day"] == 10
    assert ev["day_certainty"] == "exact"
    ev_id = ev["id"]

    # GET list
    res_list = client.get(f"/api/books/{b_id}/story_events")
    assert res_list.status_code == 200
    assert len(res_list.json()) == 1

    # PUT sửa
    res_put = client.put(
        f"/api/story_events/{ev_id}",
        json={"content": "Ngọc làm hòa với bá Hiền"},
    )
    assert res_put.status_code == 200
    assert res_put.json()["content"] == "Ngọc làm hòa với bá Hiền"

    # DELETE xóa mềm: 200 trả hàng
    res_del = client.delete(f"/api/story_events/{ev_id}")
    assert res_del.status_code == 200
    assert res_del.json()["deleted"] == 1

    # List mặc định trống, include_deleted=true có 1
    assert len(client.get(f"/api/books/{b_id}/story_events").json()) == 0
    res_inc = client.get(f"/api/books/{b_id}/story_events?include_deleted=true")
    assert len(res_inc.json()) == 1

    # POST undelete: 200
    res_undel = client.post(f"/api/story_events/{ev_id}/undelete")
    assert res_undel.status_code == 200
    assert res_undel.json()["deleted"] == 0

    # Purge khi deleted = 0 -> 400
    res_purge_fail = client.post(f"/api/story_events/{ev_id}/purge")
    assert res_purge_fail.status_code == 400
    assert res_purge_fail.json()["detail"] == "Chỉ xóa hẳn được sự kiện đang ở thùng rác."

    # Xóa mềm rồi purge -> 204
    client.delete(f"/api/story_events/{ev_id}")
    res_purge = client.post(f"/api/story_events/{ev_id}/purge")
    assert res_purge.status_code == 204
    assert len(client.get(f"/api/books/{b_id}/story_events?include_deleted=true").json()) == 0

    # 404
    assert client.get("/api/books/9999/story_events").status_code == 404
    assert client.post("/api/books/9999/story_events", json={"content": "A"}).status_code == 404
    assert client.put("/api/story_events/9999", json={"content": "A"}).status_code == 404
    assert client.delete("/api/story_events/9999").status_code == 404
    assert client.post("/api/story_events/9999/undelete").status_code == 404
    assert client.post("/api/story_events/9999/purge").status_code == 404


def test_api_story_event_validation_400(tmp_path: Path):
    """Kiểm tra phản hồi 400 đúng từng chữ của story_event qua API."""
    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách lỗi API"}).json()["id"]

    # Thiếu nội dung
    res1 = client.post(f"/api/books/{b_id}/story_events", json={})
    assert res1.status_code == 400
    assert res1.json()["detail"] == "Nội dung sự kiện không được để trống."

    # Khóa lạ
    res2 = client.post(f"/api/books/{b_id}/story_events", json={"content": "A", "khoa_la": 1})
    assert res2.status_code == 400
    assert res2.json()["detail"] == "Trường không hợp lệ trong sự kiện: 'khoa_la'."

    # Sai day_certainty
    res3 = client.post(
        f"/api/books/{b_id}/story_events",
        json={"content": "A", "story_day": 1, "day_certainty": "sai_roi"},
    )
    assert res3.status_code == 400
    assert res3.json()["detail"] == "Độ chắc của ngày không hợp lệ: 'sai_roi'."

    # unknown có ngày
    res4 = client.post(
        f"/api/books/{b_id}/story_events",
        json={"content": "A", "story_day": 1, "day_certainty": "unknown"},
    )
    assert res4.status_code == 400
    assert (
        res4.json()["detail"]
        == 'Sự kiện không rõ ngày thì để trống ngày truyện; có ngày truyện thì chọn "chắc chắn" hoặc "khoảng".'
    )


def test_api_calendar_mark_lifecycle_and_errors(tmp_path: Path):
    """Kiểm tra API calendar_mark: 401, luồng tạo, list, put, purge (204), 400, 404."""
    unauth_client = TestClient(create_app(tmp_path / "unauth_cal.db"))
    assert unauth_client.get("/api/books/1/calendar_marks").status_code == 401
    assert unauth_client.post("/api/books/1/calendar_marks", json={"story_day": 1, "label": "T"}).status_code == 401
    assert unauth_client.put("/api/calendar_marks/1", json={"label": "T"}).status_code == 401
    assert unauth_client.post("/api/calendar_marks/1/purge").status_code == 401

    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách mốc lịch API"}).json()["id"]

    # Tạo
    res_c = client.post(
        f"/api/books/{b_id}/calendar_marks",
        json={"story_day": 40, "label": "Tết Nguyên Đán"},
    )
    assert res_c.status_code == 201
    m_id = res_c.json()["id"]

    # GET list
    res_l = client.get(f"/api/books/{b_id}/calendar_marks")
    assert res_l.status_code == 200
    assert len(res_l.json()) == 1

    # PUT
    res_u = client.put(f"/api/calendar_marks/{m_id}", json={"label": "Tết Cổ Truyền"})
    assert res_u.status_code == 200
    assert res_u.json()["label"] == "Tết Cổ Truyền"

    # 400 trùng ngày
    res_dup = client.post(
        f"/api/books/{b_id}/calendar_marks",
        json={"story_day": 40, "label": "Lễ khác"},
    )
    assert res_dup.status_code == 400
    assert res_dup.json()["detail"] == "Ngày 40 đã có mốc lịch."

    # Purge: 204
    res_p = client.post(f"/api/calendar_marks/{m_id}/purge")
    assert res_p.status_code == 204
    assert len(client.get(f"/api/books/{b_id}/calendar_marks").json()) == 0

    # 404
    assert client.get("/api/books/9999/calendar_marks").status_code == 404
    assert client.post("/api/books/9999/calendar_marks", json={"story_day": 1, "label": "T"}).status_code == 404
    assert client.put("/api/calendar_marks/9999", json={"label": "T"}).status_code == 404
    assert client.post("/api/calendar_marks/9999/purge").status_code == 404


def test_api_chapter_story_days_and_errors(tmp_path: Path):
    """Kiểm tra API PUT /api/chapters/{chapter_id}/story_days: 200, 400, 401, 404."""
    unauth_client = TestClient(create_app(tmp_path / "unauth_chap.db"))
    assert unauth_client.put("/api/chapters/1/story_days", json={}).status_code == 401

    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách ngày chương API"}).json()["id"]
    ch_id = client.post(f"/api/books/{b_id}/chapters", json={"title": "Chương 1"}).json()["id"]

    # 200 ghi cả hai ngày
    res = client.put(
        f"/api/chapters/{ch_id}/story_days",
        json={"story_day_start": 5, "story_day_end": 7},
    )
    assert res.status_code == 200
    assert res.json()["story_day_start"] == 5
    assert res.json()["story_day_end"] == 7

    # 200 xóa về None
    res_none = client.put(
        f"/api/chapters/{ch_id}/story_days",
        json={"story_day_start": None, "story_day_end": None},
    )
    assert res_none.status_code == 200
    assert res_none.json()["story_day_start"] is None
    assert res_none.json()["story_day_end"] is None

    # 200 thiếu khóa = None
    res_miss = client.put(
        f"/api/chapters/{ch_id}/story_days",
        json={"story_day_start": 3},
    )
    assert res_miss.status_code == 200
    assert res_miss.json()["story_day_start"] == 3
    assert res_miss.json()["story_day_end"] is None

    # 400 kết thúc trước bắt đầu
    res_err1 = client.put(
        f"/api/chapters/{ch_id}/story_days",
        json={"story_day_start": 10, "story_day_end": 5},
    )
    assert res_err1.status_code == 400
    assert res_err1.json()["detail"] == "Ngày kết thúc của chương không được trước ngày bắt đầu."

    # 400 có kết thúc mà không có bắt đầu
    res_err2 = client.put(
        f"/api/chapters/{ch_id}/story_days",
        json={"story_day_end": 5},
    )
    assert res_err2.status_code == 400
    assert res_err2.json()["detail"] == "Cần ghi ngày bắt đầu của chương trước ngày kết thúc."

    # 400 khóa lạ
    res_err3 = client.put(
        f"/api/chapters/{ch_id}/story_days",
        json={"story_day_start": 1, "la_lung": 123},
    )
    assert res_err3.status_code == 400
    assert res_err3.json()["detail"] == "Trường không hợp lệ: 'la_lung'."

    # 404 chương không tồn tại
    assert client.put("/api/chapters/9999/story_days", json={}).status_code == 404


def test_api_backward_story_days(tmp_path: Path):
    """Kiểm tra API GET /api/books/{book_id}/backward_story_days: 200, 401, 404."""
    unauth_client = TestClient(create_app(tmp_path / "unauth_back.db"))
    assert unauth_client.get("/api/books/1/backward_story_days").status_code == 401

    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách lùi API"}).json()["id"]

    c1_id = client.post(f"/api/books/{b_id}/chapters", json={"title": "Chương 1"}).json()["id"]
    client.put(f"/api/chapters/{c1_id}/story_days", json={"story_day_start": 3})

    c2_id = client.post(f"/api/books/{b_id}/chapters", json={"title": "Chương 2"}).json()["id"]
    client.put(f"/api/chapters/{c2_id}/story_days", json={"story_day_start": 5})

    c3_id = client.post(f"/api/books/{b_id}/chapters", json={"title": "Chương 3"}).json()["id"]
    client.put(f"/api/chapters/{c3_id}/story_days", json={"story_day_start": 4})

    res = client.get(f"/api/books/{b_id}/backward_story_days")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 1
    assert data[0] == {
        "chapter_id": c3_id,
        "chapter_number": 3,
        "story_day_start": 4,
        "previous_chapter_number": 2,
        "previous_story_day_start": 5,
    }

    # 404
    assert client.get("/api/books/9999/backward_story_days").status_code == 404


def test_api_context_pack_auth_and_success_draft_and_outline(tmp_path: Path):
    """Kiểm tra GET /api/chapters/{chapter_id}/context_pack: 401 khi chưa đăng nhập; outline 11 sections; draft 409 khi chưa duyệt dàn ý và 200 khi đã duyệt."""
    unauth_client = TestClient(create_app(tmp_path / "unauth_cp.db"))
    assert (
        unauth_client.get("/api/chapters/1/context_pack?role=draft").status_code
        == 401
    )

    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách gói ngữ cảnh API"}).json()["id"]
    ch_id = client.post(
        f"/api/books/{b_id}/chapters", json={"title": "Chương mở đầu"}
    ).json()["id"]

    res_draft_unplanned = client.get(f"/api/chapters/{ch_id}/context_pack?role=draft")
    assert res_draft_unplanned.status_code == 409
    assert (
        res_draft_unplanned.json()["detail"]
        == "Chương chưa có dàn ý đã duyệt. Lập và duyệt dàn ý trước."
    )

    res_outline = client.get(f"/api/chapters/{ch_id}/context_pack?role=outline")
    assert res_outline.status_code == 200
    body_outline = res_outline.json()
    assert body_outline["role"] == "outline"
    assert body_outline["budget_chars"] == 110000
    assert len(body_outline["sections"]) == 19

    c_id = client.post(f"/api/books/{b_id}/characters", json={"name": "Lan"}).json()["id"]
    sample_outline = _make_api_sample_outline(f"C-{c_id}", "")
    conn = open_database(client.app.state.database_path)
    try:
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-15T10:00:00+07:00', '2026-11-15T10:00:00+07:00')",
            (ch_id, json.dumps(sample_outline, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()

    res_draft = client.get(f"/api/chapters/{ch_id}/context_pack?role=draft")
    assert res_draft.status_code == 200
    body_draft = res_draft.json()
    assert body_draft["role"] == "draft"
    assert body_draft["budget_chars"] == 90000
    assert "BẢN GIAO" in body_draft["text"]
    assert body_draft["total_chars"] == len(body_draft["text"])
    assert len(body_draft["sections"]) > 0
    assert all(
        {"label", "chars", "status", "required", "dropped_count", "text"} <= set(s.keys())
        for s in body_draft["sections"]
    )


def test_api_context_pack_invalid_role_and_not_found(tmp_path: Path):
    """Kiểm tra GET /api/chapters/{chapter_id}/context_pack: 400 khi role sai (đúng chữ), 404 khi chương không có."""
    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách lỗi gói ngữ cảnh"}).json()["id"]
    ch_id = client.post(
        f"/api/books/{b_id}/chapters", json={"title": "Chương 1"}
    ).json()["id"]

    res_bad_role = client.get(
        f"/api/chapters/{ch_id}/context_pack?role=sai_vai"
    )
    assert res_bad_role.status_code == 400
    assert res_bad_role.json()["detail"] == "Vai không hợp lệ: 'sai_vai'."

    res_not_found = client.get("/api/chapters/9999/context_pack?role=draft")
    assert res_not_found.status_code == 404
    assert (
        res_not_found.json()["detail"]
        == "Không tìm thấy chương có id=9999."
    )


def test_api_context_pack_budget_exceeded_by_fixed_facts(tmp_path: Path):
    """Kiểm tra GET /api/chapters/{chapter_id}/context_pack: draft vượt trần vẫn trả 200 kèm total_chars > budget_chars (P8.4)."""
    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách vượt ngân sách"}).json()["id"]
    ch_id = client.post(
        f"/api/books/{b_id}/chapters", json={"title": "Chương 1"}
    ).json()["id"]

    c_id = client.post(f"/api/books/{b_id}/characters", json={"name": "Lan"}).json()["id"]
    sample_outline = _make_api_sample_outline(f"C-{c_id}", "")
    conn = open_database(client.app.state.database_path)
    try:
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-15T10:00:00+07:00', '2026-11-15T10:00:00+07:00')",
            (ch_id, json.dumps(sample_outline, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()

    fact_line = "Sự thật cố định rất dài. " * 20  # 500 ký tự trước strip -> 499 ký tự
    for _ in range(38):
        res_f = client.post(
            f"/api/books/{b_id}/fixed_facts",
            json={"content": fact_line},
        )
        assert res_f.status_code == 201

    res_preset = client.put(
        f"/api/presets?book_id={b_id}",
        json={"config_json": {"context_budget_chars": {"draft": 15000}}},
    )
    assert res_preset.status_code == 200

    res_over = client.get(f"/api/chapters/{ch_id}/context_pack?role=draft")
    assert res_over.status_code == 200
    body_over = res_over.json()
    assert body_over["role"] == "draft"
    assert body_over["budget_chars"] == 15000
    assert body_over["total_chars"] > body_over["budget_chars"]


def test_api_preset_unauthenticated_blocked(tmp_path: Path):
    """Chưa đăng nhập: GET/PUT /api/presets trả 401."""
    client = TestClient(create_app(tmp_path / "novelapp.db"))
    assert client.get("/api/presets").status_code == 401
    assert client.put("/api/presets", json={"config_json": {}}).status_code == 401


def test_api_preset_default_when_empty(tmp_path: Path):
    """GET /api/presets trên DB mới trả book_id=null, config_json={}, effective_preset đủ 29 khóa."""
    client = _make_auth_client(tmp_path)
    res = client.get("/api/presets")
    assert res.status_code == 200
    body = res.json()
    assert body["book_id"] is None
    assert body["config_json"] == {}
    assert len(body["effective_preset"]) == 29
    assert body["effective_preset"]["chapter_length_words"] == 3000
    assert body["effective_preset"]["refine_unit"] == "chapter"


def test_api_preset_put_global_and_book_merge(tmp_path: Path):
    """PUT chung rồi PUT ?book_id=... -> GET ?book_id=... có effective_preset gộp đúng."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách preset"}).json()["id"]

    res_global = client.put(
        "/api/presets",
        json={
            "config_json": {
                "chapter_length_words": 2500,
                "role_models": {"outline": "flash"},
                "context_budget_chars": {"draft": 20000},
            }
        },
    )
    assert res_global.status_code == 200

    res_book = client.put(
        f"/api/presets?book_id={book_id}",
        json={
            "config_json": {
                "style_note": "Gần lời nói thường.",
                "refine_unit": "segment",
                "role_models": {"draft": "pro"},
            }
        },
    )
    assert res_book.status_code == 200

    res_get = client.get(f"/api/presets?book_id={book_id}")
    assert res_get.status_code == 200
    eff = res_get.json()["effective_preset"]
    assert eff["chapter_length_words"] == 2500
    assert eff["style_note"] == "Gần lời nói thường."
    assert eff["refine_unit"] == "segment"
    assert eff["role_models"] == {"outline": "flash", "draft": "pro"}
    assert eff["context_budget_chars"] == {
        "outline": 110000,
        "brief": 366000,
        "draft": 20000,
        "refine": 110000,
        "summarize": 30000,
        "update_state": 132000,
        "plan_unit": 170000,
        "consolidate": 120000,
    }


def test_api_preset_validation_error_and_not_found(tmp_path: Path):
    """PUT sai (gồm critic_enabled) -> 400 đúng chữ; ?book_id=9999 -> 404."""
    client = _make_auth_client(tmp_path)

    res_bad = client.put("/api/presets", json={"config_json": {"critic_enabled": True}})
    assert res_bad.status_code == 400
    assert (
        res_bad.json()["detail"]
        == "Khóa không hợp lệ trong thiết lập sẵn: 'critic_enabled'."
    )

    res_404_get = client.get("/api/presets?book_id=9999")
    assert res_404_get.status_code == 404
    assert res_404_get.json()["detail"] == "Không tìm thấy sách có id=9999."

    res_404_put = client.put("/api/presets?book_id=9999", json={"config_json": {}})
    assert res_404_put.status_code == 404
    assert res_404_put.json()["detail"] == "Không tìm thấy sách có id=9999."


def test_api_providers_model_names(tmp_path: Path):
    """GET /api/providers: chưa cấu hình -> không có model_names; đã lưu -> có model_names chứa model chat."""
    client = _make_auth_client(tmp_path)

    res_unconf = client.get("/api/providers")
    assert res_unconf.status_code == 200
    assert res_unconf.json() == {"configured": False}
    assert "model_names" not in res_unconf.json()

    res_put = client.put(
        "/api/providers",
        json={
            "name": "gemini",
            "base_url": "https://example.invalid/v1",
            "api_key": "sk-test-123456",
            "chat_model": "gemini-flash",
            "max_output_tokens": 8192,
        },
    )
    assert res_put.status_code == 200
    assert res_put.json()["model_names"] == ["gemini-flash"]

    res_get = client.get("/api/providers")
    assert res_get.status_code == 200
    assert res_get.json()["model_names"] == ["gemini-flash"]


def _setup_api_provider_config(client: TestClient) -> None:
    res = client.put(
        "/api/providers",
        json={
            "name": "mock",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-test",
            "chat_model": "mock-model",
            "max_output_tokens": 4096,
        },
    )
    assert res.status_code == 200


def _create_sample_book_and_chapter(client: TestClient) -> tuple[int, int]:
    book_id = client.post("/api/books", json={"title": "Sách quy trình"}).json()["id"]
    chapter_id = client.post(
        f"/api/books/{book_id}/chapters",
        json={"title": "Chương 1"},
    ).json()["id"]
    return book_id, chapter_id


def test_api_writing_run_unauthenticated_blocked_all_routes(tmp_path: Path):
    """Chưa đăng nhập: mọi đường dẫn mới của quy trình viết trả 401."""
    client = TestClient(
        create_app(tmp_path / "novelapp.db", config_path=tmp_path / "config.toml")
    )
    routes = [
        ("POST", "/api/writing_runs", {"chapter_id": 1, "direction": "d"}),
        ("GET", "/api/writing_runs", None),
        ("GET", "/api/chapters/1/writing_runs", None),
        ("GET", "/api/chapters/1/chapter_plan", None),
        ("GET", "/api/writing_runs/1", None),
        ("GET", "/api/writing_runs/1/stream", None),
        ("POST", "/api/writing_runs/1/approve_outline", {"outline": {}}),
        ("POST", "/api/writing_runs/1/resume", None),
        ("POST", "/api/writing_runs/1/stop", None),
        ("GET", "/api/writing_steps", None),
        ("GET", "/api/writing_steps/1", None),
        ("GET", "/api/role_prompts", None),
    ]
    for method, url, payload in routes:
        res = client.request(method, url, json=payload) if payload is not None else client.request(method, url)
        assert res.status_code == 401, f"{method} {url} -> {res.status_code}"


def test_api_writing_run_missing_config_returns_409_without_creating_run(tmp_path: Path):
    """Chưa có cấu hình AI: POST /api/writing_runs trả 409 đúng chữ và không tạo lượt."""
    client = _make_auth_client(tmp_path)
    _, chapter_id = _create_sample_book_and_chapter(client)

    res = client.post(
        "/api/writing_runs",
        json={"chapter_id": chapter_id, "direction": "Viết mở đầu"},
    )
    assert res.status_code == 409
    assert (
        res.json()["detail"]
        == "Chưa cài nhà cung cấp AI. Hãy điền và lưu thông tin nhà cung cấp trước."
    )
    assert client.get(f"/api/chapters/{chapter_id}/writing_runs").json() == []


def _make_api_sample_outline(
    char_ref: str = "C-1",
    thread_ref: str = "T-1",
    new_characters: list | None = None,
) -> dict:
    """Dàn ý mẫu đúng khuôn dùng chung cho các test API."""
    return {
        "chapter_goal": "Tìm manh mối trong đêm",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": ""},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "evening",
                "location": "Sân nhà",
                "pov": char_ref,
                "present": [char_ref],
                "purpose": "Mở đầu cảnh 1",
                "beats": [
                    make_beat(
                        "Nhân vật quan sát sân nhà",
                        because="Nghe tiếng động",
                        actors=[char_ref],
                        threads=[thread_ref] if thread_ref else [],
                    ),
                    make_beat(
                        "Nhặt phong bì dưới hiên",
                        because="Sợ ướt mưa",
                        actors=[char_ref],
                    ),
                ],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "night",
                "location": "Trong buồng",
                "pov": char_ref,
                "present": [char_ref],
                "purpose": "Đọc thư trong buồng",
                "beats": [
                    make_beat(
                        "Mở phong bì dưới đèn dầu",
                        because="Muốn biết ai gửi",
                        actors=[char_ref],
                    ),
                    make_beat(
                        "Cất kỹ tờ giấy vào tráp",
                        because="Tránh người ngoài thấy",
                        actors=[char_ref],
                    ),
                ],
            },
        ],
        "ends_on": {"kind": "quyết định", "text": "Sáng mai lên huyện"},
        "recall_queries": ["nét chữ cũ"],
        "proposals": {
            "new_characters": [] if new_characters is None else new_characters,
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def test_api_writing_run_full_flow_and_duplicate_conflict(tmp_path: Path, monkeypatch):
    """Tạo -> awaiting_outline_approval; tạo lần hai cùng chương -> 409; approve_outline -> done."""
    client = _make_auth_client(tmp_path)
    _setup_api_provider_config(client)
    _, chapter_id = _create_sample_book_and_chapter(client)

    monkeypatch.setattr(
        client.app.state,
        "ai_transport",
        httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            )
        ),
    )

    def fake_outline(conn, run, outline, cfg, transport):
        call_role(conn, "outline", "Lập dàn ý", DEFAULT_PRESET, writing_run_id=run["id"], config=cfg, transport=transport)

    monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "outlining", fake_outline)
    monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "briefing", lambda c, r, o, cfg, t: None)
    monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "drafting", lambda c, r, o, cfg, t: None)
    monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "refining", lambda c, r, o, cfg, t: None)
    monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "summarizing", lambda c, r, o, cfg, t: None)
    monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "updating_state", lambda c, r, o, cfg, t: None)

    res_create = client.post(
        "/api/writing_runs",
        json={"chapter_id": chapter_id, "direction": "Cảnh gặp mặt"},
    )
    assert res_create.status_code == 200
    run = res_create.json()
    assert run["status"] == "awaiting_outline_approval"

    res_dup = client.post(
        "/api/writing_runs",
        json={"chapter_id": chapter_id, "direction": "Lượt khác"},
    )
    assert res_dup.status_code == 409

    res_approve = client.post(
        f"/api/writing_runs/{run['id']}/approve_outline",
        json={"outline": _make_api_sample_outline()},
    )
    assert res_approve.status_code == 200
    assert res_approve.json()["status"] == "done"


def test_api_writing_run_resume_and_stop_states(tmp_path: Path, monkeypatch):
    """resume khi không lỗi -> 409; stop -> 200; resume sau stop -> 200 awaiting_outline_approval."""
    client = _make_auth_client(tmp_path)
    _setup_api_provider_config(client)
    _, chapter_id = _create_sample_book_and_chapter(client)

    monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "outlining", lambda c, r, o, cfg, t: None)

    run = client.post(
        "/api/writing_runs",
        json={"chapter_id": chapter_id, "direction": "Định hướng"},
    ).json()

    res_bad_resume = client.post(f"/api/writing_runs/{run['id']}/resume")
    assert res_bad_resume.status_code == 409

    res_stop = client.post(f"/api/writing_runs/{run['id']}/stop")
    assert res_stop.status_code == 200
    assert res_stop.json()["status"] == "error"
    assert res_stop.json()["failed_status"] == "awaiting_outline_approval"

    res_resume = client.post(f"/api/writing_runs/{run['id']}/resume")
    assert res_resume.status_code == 200
    assert res_resume.json()["status"] == "awaiting_outline_approval"


def test_api_writing_run_validation_and_missing_handler_returns_200_error(tmp_path: Path, monkeypatch):
    """Định hướng rỗng -> 400; không có vai -> 200 với lượt ở trạng thái error."""
    client = _make_auth_client(tmp_path)
    _setup_api_provider_config(client)
    _, chapter_id = _create_sample_book_and_chapter(client)

    res_empty = client.post(
        "/api/writing_runs",
        json={"chapter_id": chapter_id, "direction": "   "},
    )
    assert res_empty.status_code == 400

    monkeypatch.delitem(writing_run_module._STEP_HANDLERS, "outlining")
    res_no_handler = client.post(
        "/api/writing_runs",
        json={"chapter_id": chapter_id, "direction": "Chạy thử không có vai"},
    )
    assert res_no_handler.status_code == 200
    body = res_no_handler.json()
    assert body["status"] == "error"
    assert body["failed_status"] == "outlining"
    assert body["error"] == "Chưa có vai cho bước 'outlining'."


def test_api_writing_run_lists_get_and_404(tmp_path: Path, monkeypatch):
    """GET /api/writing_runs, GET /api/chapters/{id}/writing_runs, GET /api/writing_runs/{id} và 404."""
    client = _make_auth_client(tmp_path)
    _setup_api_provider_config(client)
    _, chapter_id = _create_sample_book_and_chapter(client)
    monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "outlining", lambda c, r, o, cfg, t: None)

    created = client.post(
        "/api/writing_runs",
        json={"chapter_id": chapter_id, "direction": "Thử danh sách"},
    ).json()

    unfinished = client.get("/api/writing_runs")
    assert unfinished.status_code == 200
    assert [r["id"] for r in unfinished.json()] == [created["id"]]

    by_chap = client.get(f"/api/chapters/{chapter_id}/writing_runs")
    assert by_chap.status_code == 200
    assert [r["id"] for r in by_chap.json()] == [created["id"]]

    one = client.get(f"/api/writing_runs/{created['id']}")
    assert one.status_code == 200
    assert one.json()["id"] == created["id"]

    assert client.get("/api/writing_runs/9999").status_code == 404
    assert client.get("/api/chapters/9999/writing_runs").status_code == 404


def test_api_writing_step_list_detail_and_404(tmp_path: Path, monkeypatch):
    """GET /api/writing_steps?chapter_id= không có input_json; GET /api/writing_steps/{id} có đủ; 404 khi không có."""
    client = _make_auth_client(tmp_path)
    _setup_api_provider_config(client)
    _, chapter_id = _create_sample_book_and_chapter(client)

    monkeypatch.setattr(
        client.app.state,
        "ai_transport",
        httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "Dàn ý mẫu"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 8},
                },
            )
        ),
    )

    def fake_outline(conn, run, outline, cfg, transport):
        call_role(
            conn,
            "outline",
            "Gọi từ API",
            DEFAULT_PRESET,
            writing_run_id=run["id"],
            config=cfg,
            transport=transport,
        )

    monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "outlining", fake_outline)

    res_run = client.post(
        "/api/writing_runs",
        json={"chapter_id": chapter_id, "direction": "Lấy bước"},
    )
    assert res_run.status_code == 200

    res_steps = client.get(f"/api/writing_steps?chapter_id={chapter_id}")
    assert res_steps.status_code == 200
    steps = res_steps.json()
    assert len(steps) == 1
    assert "input_json" not in steps[0]
    assert "output_text" not in steps[0]

    step_id = steps[0]["id"]
    res_detail = client.get(f"/api/writing_steps/{step_id}")
    assert res_detail.status_code == 200
    detail = res_detail.json()
    assert detail["input_json"]["messages"] == [{"role": "user", "content": "Gọi từ API"}]
    assert detail["output_text"] == "Dàn ý mẫu"

    assert client.get("/api/writing_steps/9999").status_code == 404


def test_api_role_prompts_empty(tmp_path: Path):
    """GET /api/role_prompts trả danh sách lời dặn gốc hiện có trong thư mục lời dặn (card_suggest v2, draft v2, outline v2, summarize v2)."""
    client = _make_auth_client(tmp_path)
    res = client.get("/api/role_prompts")
    assert res.status_code == 200
    data = res.json()
    assert list(data.keys()) == [
        "brief",
        "card_suggest",
        "consolidate",
        "draft",
        "outline",
        "plan_unit",
        "refine",
        "setting_suggest",
        "story_directions",
        "story_questions",
        "summarize",
        "update_state",
    ]
    assert data["brief"]["version"] == 9
    assert data["card_suggest"]["version"] == 3
    assert data["consolidate"]["version"] == 2
    assert data["draft"]["version"] == 7
    assert data["outline"]["version"] == 8
    assert data["plan_unit"]["version"] == 3
    assert data["refine"]["version"] == 4
    assert data["setting_suggest"]["version"] == 10
    assert data["story_directions"]["version"] == 6
    assert data["story_questions"]["version"] == 4
    assert data["summarize"]["version"] == 6
    assert data["update_state"]["version"] == 5


def test_api_outline_approval_and_chapter_plan(tmp_path: Path, monkeypatch):
    """Mục 12: approve_outline (200/400/404/409, accepted_new_characters) và GET .../chapter_plan."""
    client = _make_auth_client(tmp_path)
    _setup_api_provider_config(client)
    book_id, chapter_id = _create_sample_book_and_chapter(client)

    char_res = client.post(f"/api/books/{book_id}/characters", json={"name": "Lan"})
    assert char_res.status_code == 201
    char_id = char_res.json()["id"]

    # Chưa duyệt -> null; chương lạ -> 404
    res_null = client.get(f"/api/chapters/{chapter_id}/chapter_plan")
    assert res_null.status_code == 200
    assert res_null.json() is None
    assert client.get("/api/chapters/9999/chapter_plan").status_code == 404

    sample_outline = _make_api_sample_outline(
        char_ref=f"C-{char_id}",
        thread_ref="",
        new_characters=[{"name": "Bà Ba", "note": "Chủ quán trà"}],
    )
    sample_outline["scenes"][0]["present"].append("Bà Ba")

    def _handle_ai(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.read().decode("utf-8"))
        msgs = body.get("messages") or []
        last_content = str(msgs[-1].get("content", "")) if msgs else ""
        is_draft_call = "Chỉ trả về nội dung chương." in last_content
        reply_text = (
            "Chương nháp mẫu qua API."
            if is_draft_call
            else json.dumps(sample_outline, ensure_ascii=False)
        )
        if body.get("stream"):
            chunk_json = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": reply_text},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 40, "completion_tokens": 12},
                },
                ensure_ascii=False,
            )
            return httpx.Response(
                200,
                content=f"data: {chunk_json}\n\ndata: [DONE]\n\n".encode("utf-8"),
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": reply_text},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 30, "completion_tokens": 40},
            },
        )

    monkeypatch.setattr(
        client.app.state,
        "ai_transport",
        httpx.MockTransport(_handle_ai),
    )

    run_res = client.post(
        "/api/writing_runs",
        json={"chapter_id": chapter_id, "direction": "Lập dàn ý cảnh mở đầu"},
    )
    assert run_res.status_code == 200
    writing_run_id = run_res.json()["id"]
    assert run_res.json()["status"] == "awaiting_outline_approval"

    # 404 lượt lạ
    assert (
        client.post(
            "/api/writing_runs/9999/approve_outline",
            json={"outline": sample_outline},
        ).status_code
        == 404
    )
    # 400 sai khuôn
    assert (
        client.post(
            f"/api/writing_runs/{writing_run_id}/approve_outline",
            json={"outline": {"scenes": []}},
        ).status_code
        == 400
    )
    # 400 tên nhận không có trong đề xuất
    assert (
        client.post(
            f"/api/writing_runs/{writing_run_id}/approve_outline",
            json={"outline": sample_outline, "accepted_new_characters": ["Không Có"]},
        ).status_code
        == 400
    )

    # 200 duyệt hợp lệ kèm accepted_new_characters
    res_ok = client.post(
        f"/api/writing_runs/{writing_run_id}/approve_outline",
        json={"outline": sample_outline, "accepted_new_characters": ["Bà Ba"]},
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["status"] == "error"
    assert res_ok.json()["failed_status"] == "summarizing"

    chars = client.get(f"/api/books/{book_id}/characters").json()
    ba_ba = [c for c in chars if c["name"] == "Bà Ba"]
    assert len(ba_ba) == 1
    assert ba_ba[0]["notes"] == "Chủ quán trà"

    res_plan = client.get(f"/api/chapters/{chapter_id}/chapter_plan")
    assert res_plan.status_code == 200
    plan = res_plan.json()
    assert plan is not None
    assert plan["chapter_id"] == chapter_id
    assert isinstance(plan["brief_json"], dict)
    assert isinstance(plan["brief_text"], str) and plan["brief_text"]
    assert f"C-{ba_ba[0]['id']}" in plan["outline_json"]["scenes"][0]["present"]

    # 409 duyệt lại lượt không còn awaiting_outline_approval
    res_conflict = client.post(
        f"/api/writing_runs/{writing_run_id}/approve_outline",
        json={"outline": sample_outline},
    )
    assert res_conflict.status_code == 409


def test_api_chapter_text_parts_requires_auth(tmp_path: Path):
    """Chưa đăng nhập gọi GET /api/chapters/{id}/text_parts phải trả 401."""
    client = TestClient(create_app(tmp_path / "novelapp.db"))
    res = client.get("/api/chapters/1/text_parts")
    assert res.status_code == 401


def test_api_chapter_text_parts_flows(tmp_path: Path):
    """Kiểm thử API text_parts: chưa có phiên bản -> [], có chữ -> danh sách, lạ -> 404."""
    client = _make_auth_client(tmp_path)
    book = client.post("/api/books", json={"title": "Truyện thử"}).json()
    chapter = client.post(
        f"/api/books/{book['id']}/chapters",
        json={"title": "Chương đầu"},
    ).json()
    chapter_id = chapter["id"]

    res_empty = client.get(f"/api/chapters/{chapter_id}/text_parts")
    assert res_empty.status_code == 200
    assert res_empty.json() == []

    sample_content = "“Xin chào.” anh **mỉm cười**.\n\n*Liệu có ổn không?*\n\n[Hệ thống sẵn sàng.]"
    save_res = client.post(
        f"/api/chapters/{chapter_id}/chapter_versions",
        json={"content": sample_content, "source": "manual"},
    )
    assert save_res.status_code == 201

    res_parts = client.get(f"/api/chapters/{chapter_id}/text_parts")
    assert res_parts.status_code == 200
    parts = res_parts.json()
    assert len(parts) == 4
    assert [p["text_part"] for p in parts] == [
        "dialogue",
        "narration",
        "thought",
        "system_text",
    ]
    assert parts[0]["dialogue_index"] == 1
    assert parts[1]["text"] == " anh mỉm cười."
    assert parts[1]["emphasis_spans"] == [[5, 13]]
    assert parts[2]["text"] == "Liệu có ổn không?"
    assert parts[3]["text"] == "Hệ thống sẵn sàng."

    res_missing = client.get("/api/chapters/999999/text_parts")
    assert res_missing.status_code == 404


def test_api_chapter_summarize_auth_errors_and_success(tmp_path: Path):
    """Kiểm tra POST /api/chapters/{id}/summarize (401/404/400/409/502/200) và one_line, needs_resave."""
    unauth = TestClient(create_app(tmp_path / "unauth_sum.db", config_path=tmp_path / "cfg.toml"))
    assert unauth.post("/api/chapters/1/summarize").status_code == 401

    client = _make_auth_client(tmp_path)
    book_id, ch_id = _create_sample_book_and_chapter(client)
    lan_id = client.post(f"/api/books/{book_id}/characters", json={"name": "Lan"}).json()["id"]

    # 404 chương không tồn tại
    assert client.post("/api/chapters/99999/summarize").status_code == 404

    # 400 chương chưa có nội dung (kiểm trước config AI)
    res_empty = client.post(f"/api/chapters/{ch_id}/summarize")
    assert res_empty.status_code == 400
    assert res_empty.json()["detail"] == "Chương chưa có nội dung để ghi biên niên."

    # Kiểm tra one_line và needs_resave mặc định ở GET chapter và list chapters
    ch_data = client.get(f"/api/chapters/{ch_id}").json()
    assert ch_data["one_line"] == ""
    assert ch_data["needs_resave"] is False
    ch_list = client.get(f"/api/books/{book_id}/chapters").json()
    assert ch_list[0]["one_line"] == ""
    assert ch_list[0]["needs_resave"] is False

    # Lưu nội dung chương
    chap_text = "Lan đẩy cửa gỗ bước vào quán trà yên tĩnh. Anh đặt phong thư lên bàn."
    assert (
        client.post(
            f"/api/chapters/{ch_id}/chapter_versions",
            json={"content": chap_text, "source": "manual"},
        ).status_code
        == 201
    )

    # 409 khi có lượt viết chưa xong
    conn = open_database(client.app.state.database_path)
    try:
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'd', 'awaiting_outline_approval', '2026-11-15T10:00:00+07:00')",
            (ch_id,),
        )
        conn.commit()
    finally:
        conn.close()
    res_busy = client.post(f"/api/chapters/{ch_id}/summarize")
    assert res_busy.status_code == 409
    assert res_busy.json()["detail"] == "Chương đang có lượt viết chưa xong."

    conn = open_database(client.app.state.database_path)
    try:
        conn.execute("DELETE FROM writing_run WHERE chapter_id = ?", (ch_id,))
        conn.commit()
    finally:
        conn.close()

    _setup_api_provider_config(client)

    # 502 khi AI trả sai khuôn 2 lần
    try:
        client.app.state.ai_transport = httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2},
                },
            )
        )
        res_bad_ai = client.post(f"/api/chapters/{ch_id}/summarize")
        assert res_bad_ai.status_code == 502

        # 200 thành công
        chap_sum_420 = ("Lan bước vào quán trà yên tĩnh và đặt bức thư mật lên mặt bàn gỗ cũ. " * 7).strip()
        valid_summary = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Quán trà",
                    "time_of_day": "evening",
                    "time_expr": {
                        "text": "buổi tối",
                        "anchor": "previous_scene",
                        "offset_days": 0,
                        "certainty": "exact",
                    },
                    "present": [{"character": f"C-{lan_id}", "mode": "active"}],
                    "summary": "Lan vào quán trà và đặt phong thư lên bàn.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Lan đẩy cửa gỗ bước vào quán trà.",
                    "participants": [f"C-{lan_id}"],
                    "kind": "action",
                    "quote": "Lan đẩy cửa gỗ bước vào quán trà yên tĩnh.",
                },
                {
                    "scene_index": 1,
                    "content": "Lan đặt phong thư lên bàn.",
                    "participants": [f"C-{lan_id}"],
                    "kind": "action",
                    "quote": "Anh đặt phong thư lên bàn.",
                },
            ],
            "chapter_summary": chap_sum_420,
            "one_line": "Lan tới quán trà đặt lại phong thư.",
            "new_names": [],
            "ends_at": {"location": "Quán trà", "hanging": "Chờ người nhận thư tới."},
        }
        empty_state = {
            "review": "Không đổi.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
        }

        def _sum_and_state_handler(req: httpx.Request) -> httpx.Response:
            body_req = json.loads(req.read().decode("utf-8"))
            first_msg = str((body_req.get("messages") or [{}])[0].get("content") or "")
            reply_obj = empty_state if "Bạn là người giữ sổ" in first_msg else valid_summary
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"content": json.dumps(reply_obj, ensure_ascii=False)},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 30, "completion_tokens": 50},
                },
            )

        client.app.state.ai_transport = httpx.MockTransport(_sum_and_state_handler)
        res_ok = client.post(f"/api/chapters/{ch_id}/summarize")
        assert res_ok.status_code == 200
        body = res_ok.json()
        assert body["scenes"] == 1
        assert body["events"] == 2
        assert body["dropped_events"] == 0
        assert body["over_budget"] is False

        ch_after = client.get(f"/api/chapters/{ch_id}").json()
        assert ch_after["one_line"] == "Lan tới quán trà đặt lại phong thư."
        assert ch_after["needs_resave"] is False

        # Sửa chương lưu bản mới -> needs_resave thành True
        assert (
            client.post(
                f"/api/chapters/{ch_id}/chapter_versions",
                json={"content": chap_text + " Trời đổ mưa.", "source": "manual"},
            ).status_code
            == 201
        )
        assert client.get(f"/api/chapters/{ch_id}").json()["needs_resave"] is True

        # Lưu lại biên niên -> needs_resave về False
        assert client.post(f"/api/chapters/{ch_id}/summarize").status_code == 200
        assert client.get(f"/api/chapters/{ch_id}").json()["needs_resave"] is False
    finally:
        client.app.state.ai_transport = None


def test_api_context_pack_draft_409_and_summarize_role_over_budget(tmp_path: Path):
    """Kiểm tra context_pack?role=draft chưa có dàn ý -> 409; role=summarize -> 400 khi rỗng, 200 có over_budget."""
    client = _make_auth_client(tmp_path)
    book_id, ch_id = _create_sample_book_and_chapter(client)

    res_draft_409 = client.get(f"/api/chapters/{ch_id}/context_pack?role=draft")
    assert res_draft_409.status_code == 409
    assert (
        res_draft_409.json()["detail"]
        == "Chương chưa có dàn ý đã duyệt. Lập và duyệt dàn ý trước."
    )

    res_sum_400 = client.get(f"/api/chapters/{ch_id}/context_pack?role=summarize")
    assert res_sum_400.status_code == 400
    assert res_sum_400.json()["detail"] == "Chương chưa có nội dung để ghi biên niên."

    long_content = (
        "Đoạn văn bản mẫu rất dài để kiểm tra ngân sách vai biên niên. " * 25
    ).strip()
    assert (
        client.post(
            f"/api/chapters/{ch_id}/chapter_versions",
            json={"content": long_content, "source": "manual"},
        ).status_code
        == 201
    )

    res_sum_ok = client.get(f"/api/chapters/{ch_id}/context_pack?role=summarize")
    assert res_sum_ok.status_code == 200
    pack_ok = res_sum_ok.json()
    assert pack_ok["role"] == "summarize"
    assert pack_ok["budget_chars"] == 30000
    assert pack_ok["over_budget"] is False
    assert pack_ok["sections"]
    assert all(
        {"label", "chars", "status", "required", "dropped_count", "text"} <= set(s.keys())
        for s in pack_ok["sections"]
    )
    assert pack_ok["total_chars"] == len(pack_ok["text"])
    assert long_content in pack_ok["text"]

    # Giảm ngân sách summarize xuống 1000 -> over_budget=True nhưng vẫn giữ nguyên văn chương
    assert (
        client.put(
            "/api/presets",
            json={"config_json": {"context_budget_chars": {"summarize": 1000}}},
        ).status_code
        == 200
    )
    res_sum_over = client.get(f"/api/chapters/{ch_id}/context_pack?role=summarize")
    assert res_sum_over.status_code == 200
    pack_over = res_sum_over.json()
    assert pack_over["budget_chars"] == 1000
    assert pack_over["over_budget"] is True
    assert long_content in pack_over["text"]


def test_api_context_pack_brief_update_state_and_draft_over_budget(tmp_path: Path):
    """Kiểm tra context_pack?role=brief, role=update_state (409 khi thiếu điều kiện, 200 khi đủ) và over_budget ở role=draft."""
    client = _make_auth_client(tmp_path)
    book_id, ch_id = _create_sample_book_and_chapter(client)
    lan_id = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Lan", "tier": "main"},
    ).json()["id"]

    # Chưa có dàn ý -> role=brief trả 409 đúng chữ của draft
    res_brief_409 = client.get(f"/api/chapters/{ch_id}/context_pack?role=brief")
    assert res_brief_409.status_code == 409
    assert (
        res_brief_409.json()["detail"]
        == "Chương chưa có dàn ý đã duyệt. Lập và duyệt dàn ý trước."
    )

    # Chưa có biên niên -> role=update_state trả 409 đúng chữ ValueError
    res_us_409 = client.get(f"/api/chapters/{ch_id}/context_pack?role=update_state")
    assert res_us_409.status_code == 409
    assert (
        res_us_409.json()["detail"]
        == "Chương chưa có biên niên; hãy lưu lại biên niên trước."
    )

    # Ghi chapter_plan đã duyệt
    sample_outline = _make_api_sample_outline(f"C-{lan_id}", "")
    conn = open_database(client.app.state.database_path)
    try:
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-17T10:00:00+07:00', '2026-11-17T10:00:00+07:00')",
            (ch_id, json.dumps(sample_outline, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()

    brief_prompt_text, _ = load_prompt_file("brief.md")
    expected_brief_head = format_card_field_placeholders(brief_prompt_text)
    res_brief_ok = client.get(f"/api/chapters/{ch_id}/context_pack?role=brief")
    assert res_brief_ok.status_code == 200
    pack_brief = res_brief_ok.json()
    assert pack_brief["role"] == "brief"
    assert pack_brief["budget_chars"] == 366000
    assert pack_brief["total_chars"] == len(pack_brief["text"])
    assert pack_brief["over_budget"] is False
    assert pack_brief["sections"]
    assert all(
        {"label", "chars", "status", "required", "dropped_count", "text"} <= set(s.keys())
        for s in pack_brief["sections"]
    )
    assert pack_brief["text"].startswith(expected_brief_head)

    # role=draft có over_budget=False rồi True khi giảm ngân sách
    res_draft_ok = client.get(f"/api/chapters/{ch_id}/context_pack?role=draft")
    assert res_draft_ok.status_code == 200
    pack_draft = res_draft_ok.json()
    assert pack_draft["over_budget"] is False

    assert (
        client.put(
            "/api/presets",
            json={
                "config_json": {
                    "context_budget_chars": {"draft": 1000, "brief": 1000, "update_state": 1000},
                    "update_state_enabled": False,
                }
            },
        ).status_code
        == 200
    )
    res_draft_over = client.get(f"/api/chapters/{ch_id}/context_pack?role=draft")
    assert res_draft_over.status_code == 200
    assert res_draft_over.json()["over_budget"] is True

    res_brief_over = client.get(f"/api/chapters/{ch_id}/context_pack?role=brief")
    assert res_brief_over.status_code == 200
    assert res_brief_over.json()["over_budget"] is True

    # Lưu nội dung và ghi biên niên -> role=update_state trả 200 ngay cả khi công tắc update_state_enabled=False
    chap_text = "Lan bước vào phòng nhỏ và nhìn tờ giấy trên bàn."
    ver = client.post(
        f"/api/chapters/{ch_id}/chapter_versions",
        json={"content": chap_text, "source": "manual"},
    ).json()
    conn = open_database(client.app.state.database_path)
    try:
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (ver["id"], ch_id),
        )
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, location, time_of_day, present_json, created_at) "
            "VALUES (?, ?, 1, 'Phòng nhỏ', 'morning', ?, '2026-11-17T10:00:00+07:00')",
            (ch_id, ver["id"], json.dumps([{"character_id": lan_id, "mode": "active"}])),
        )
        conn.commit()
    finally:
        conn.close()

    us_prompt_text, _ = load_prompt_file("update_state.md")
    expected_us_head = format_card_field_placeholders(us_prompt_text)
    res_us_ok = client.get(f"/api/chapters/{ch_id}/context_pack?role=update_state")
    assert res_us_ok.status_code == 200
    pack_us = res_us_ok.json()
    assert pack_us["role"] == "update_state"
    assert pack_us["budget_chars"] == 1000
    assert pack_us["total_chars"] == len(pack_us["text"])
    assert pack_us["over_budget"] is True
    assert pack_us["sections"]
    assert all(
        {"label", "chars", "status", "required", "dropped_count", "text"} <= set(s.keys())
        for s in pack_us["sections"]
    )
    assert pack_us["text"].startswith(expected_us_head)






