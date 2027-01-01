"""Kiểm thử X2: đối chiếu mã lỗi thật từ máy chủ tới người đọc (5.3)."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from app.ai_gateway.client import AIGatewayError, VALID_WRITING_STEP_ERROR_KINDS
from app.main import create_app
from app.pipeline.writing_run import _record_run_error_meta, get_writing_run
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.world import (
    create_address_term,
    create_character,
    create_lore_entry,
    create_plot_thread,
    delete_character,
    undelete_character,
)
from app.preset import update_preset

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_DIR = REPO_ROOT / "app"


def _run_node(script: str) -> dict:
    env = {"PATH": os.environ.get("PATH", "")}
    if "SystemRoot" in os.environ:
        env["SystemRoot"] = os.environ["SystemRoot"]
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"Node lỗi ({proc.returncode}):\n{proc.stderr}"
    return json.loads(proc.stdout.strip())


def _collect_backend_error_codes() -> tuple[set[str], set[str]]:
    """Quét AST toàn bộ app/**/*.py để lấy mọi mã lỗi API và khóa er_thing_* gắn trong mã nguồn."""
    codes: set[str] = set()
    thing_keys: set[str] = set()

    for py_file in sorted(APP_DIR.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                fname = node.func.id
                if fname == "_tag_error":
                    if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                        codes.add(node.args[1].value)
                    for kw in node.keywords:
                        if kw.arg == "code" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            codes.add(kw.value.value)
                    # thing_key trong dict params
                    for arg in node.args[2:]:
                        if isinstance(arg, ast.Dict):
                            for k, v in zip(arg.keys, arg.values):
                                if (
                                    isinstance(k, ast.Constant)
                                    and k.value == "thing_key"
                                    and isinstance(v, ast.Constant)
                                    and isinstance(v.value, str)
                                ):
                                    thing_keys.add(v.value)
                elif fname in ("_http_error", "_ai_action_502"):
                    if fname == "_http_error" and len(node.args) >= 3 and isinstance(node.args[2], ast.Constant) and isinstance(node.args[2].value, str):
                        codes.add(node.args[2].value)
                    for kw in node.keywords:
                        if kw.arg in ("code", "code_override") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            codes.add(kw.value.value)
                        if kw.arg in ("params", "params_override") and isinstance(kw.value, ast.Dict):
                            for k, v in zip(kw.value.keys, kw.value.values):
                                if (
                                    isinstance(k, ast.Constant)
                                    and k.value == "thing_key"
                                    and isinstance(v, ast.Constant)
                                    and isinstance(v.value, str)
                                ):
                                    thing_keys.add(v.value)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "_error_code":
                        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                            codes.add(node.value.value)
                    elif isinstance(target, ast.Attribute) and target.attr == "_error_code":
                        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                            codes.add(node.value.value)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "JSONResponse":
                for kw in node.keywords:
                    if kw.arg == "content" and isinstance(kw.value, ast.Dict):
                        for k, v in zip(kw.value.keys, kw.value.values):
                            if (
                                isinstance(k, ast.Constant)
                                and k.value == "code"
                                and isinstance(v, ast.Constant)
                                and isinstance(v.value, str)
                                and v.value != "PREVIOUS_CHAPTER_NEEDS_RESAVE"
                            ):
                                codes.add(v.value)

    # Luôn bao gồm các mã mặc định sinh từ main.py và _ai_action_502
    codes.update({"er_internal_request", "er_session_expired", "er_unknown", "er_ai_action"})
    return codes, thing_keys


def _load_ui_text_message_keys() -> set[str]:
    data = _run_node(
        """
        const fs = require('fs'), vm = require('vm');
        const t = vm.runInNewContext(fs.readFileSync('web/js/ui_text.js', 'utf8') + '; UI_TEXT', {});
        console.log(JSON.stringify({ keys: Object.keys(t.messages) }));
        """
    )
    return set(data["keys"])


def test_all_backend_codes_and_step_error_kinds_exist_in_ui_text_with_negative_checks() -> None:
    """Đếm bằng mã mọi mã API & 13 loại lỗi bước từ nguồn thật so với bảng chữ, thiếu 0, và kiểm ca âm."""
    backend_codes, thing_keys = _collect_backend_error_codes()
    ui_msg_keys = _load_ui_text_message_keys()

    step_kinds = set(VALID_WRITING_STEP_ERROR_KINDS)
    assert len(step_kinds) == 13, f"Kỳ vọng 13 VALID_WRITING_STEP_ERROR_KINDS, thấy {len(step_kinds)}"

    expected_ai_keys = {f"ai_err_{kind}" for kind in step_kinds}
    missing_codes = sorted(backend_codes - ui_msg_keys)
    missing_things = sorted(thing_keys - ui_msg_keys)
    missing_ai = sorted(expected_ai_keys - ui_msg_keys)

    print(
        f"\n[X2] Backend error codes={len(backend_codes)}, thing_keys={len(thing_keys)}, "
        f"step_error_kinds={len(step_kinds)}, "
        f"missing_codes={len(missing_codes)}, missing_things={len(missing_things)}, missing_ai={len(missing_ai)}"
    )
    assert len(backend_codes) >= 120
    assert len(thing_keys) >= 20
    assert missing_codes == [], f"Mã API thiếu trong UI_TEXT.messages: {missing_codes}"
    assert missing_things == [], f"Khóa er_thing_* thiếu trong UI_TEXT.messages: {missing_things}"
    assert missing_ai == [], f"Khóa ai_err_* thiếu trong UI_TEXT.messages: {missing_ai}"

    # Ca âm 1: cố tình thêm mã mới chưa có trong bảng chữ -> phải bị bắt
    fake_backend = set(backend_codes) | {"er_fake_unmapped_code_xyz"}
    assert "er_fake_unmapped_code_xyz" in (fake_backend - ui_msg_keys)

    # Ca âm 2: cố tình bỏ một khóa đang dùng khỏi bản thử -> phải bị bắt
    shrunk_ui = set(ui_msg_keys) - {"er_busy", "ai_err_gateway_cut"}
    assert "er_busy" in (backend_codes - shrunk_ui)
    assert "ai_err_gateway_cut" in (expected_ai_keys - shrunk_ui)


def _setup_authed_client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    db_path = tmp_path / "test.db"
    cfg_path = tmp_path / "config.toml"
    app = create_app(database_path=db_path, config_path=cfg_path)
    client = TestClient(app, raise_server_exceptions=False)
    r = client.post("/api/auth/setup", json={"password": "matkhau_hop_le_123"})
    assert r.status_code == 204
    return client, db_path, cfg_path


def test_http_error_codes_and_branches_5_3(tmp_path: Path) -> None:
    """Kiểm đường đi HTTP thật trả đúng code, params, error_kind mà vẫn giữ HTTP và detail cũ."""
    client, db_path, cfg_path = _setup_authed_client(tmp_path)

    # 1. 401 khi chưa đăng nhập -> er_session_expired
    anon = TestClient(create_app(database_path=db_path, config_path=cfg_path))
    r401 = anon.get("/api/books")
    assert r401.status_code == 401
    assert r401.json()["code"] == "er_session_expired"
    assert "detail" in r401.json()

    # 2. 422 danh sách FastAPI -> giữ detail là list + code er_unknown
    r422 = client.post("/api/books", json={})
    assert r422.status_code == 422
    assert isinstance(r422.json()["detail"], list)
    assert r422.json()["code"] == "er_unknown"

    # 3. 404 er_not_found + er_thing_book / er_thing_chapter
    r404_book = client.get("/api/books/99999")
    assert r404_book.status_code == 404
    assert r404_book.json()["code"] == "er_not_found"
    assert r404_book.json()["params"]["thing_key"] == "er_thing_book"

    r404_ch = client.get("/api/chapters/99999")
    assert r404_ch.status_code == 404
    assert r404_ch.json()["code"] == "er_not_found"
    assert r404_ch.json()["params"]["thing_key"] == "er_thing_chapter"

    # 4. 400 chưa gắn mã -> er_internal_request
    r400_role = client.get("/api/chapters/99999/context_pack?role=invalid_role_xyz")
    assert r400_role.status_code == 404 or r400_role.json()["code"] in ("er_not_found", "er_internal_request")

    book = client.post("/api/books", json={"title": "Truyện thử"}).json()
    book_id = book["id"]
    ch = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 1"}).json()
    ch_id = ch["id"]

    r400_internal = client.get(f"/api/chapters/{ch_id}/context_pack?role=invalid_role_xyz")
    assert r400_internal.status_code == 400
    assert r400_internal.json()["code"] == "er_internal_request"

    # 5. Nhánh lr_depth vs th_depth (cây > 5 tầng)
    conn = open_database(db_path)
    try:
        parent_lore = None
        for i in range(5):
            e = create_lore_entry(conn, book_id, {"title": f"Mục {i+1}", "parent_id": parent_lore})
            parent_lore = e["id"]
        r_lr = client.post(
            f"/api/books/{book_id}/lore_entries",
            json={"title": "Mục 6", "parent_id": parent_lore},
        )
        assert r_lr.status_code == 400
        assert r_lr.json()["code"] == "lr_depth"

        parent_th = None
        for i in range(5):
            t = create_plot_thread(conn, book_id, {"title": f"Tuyến {i+1}", "parent_id": parent_th})
            parent_th = t["id"]
        r_th = client.post(
            f"/api/books/{book_id}/plot_threads",
            json={"title": "Tuyến 6", "parent_id": parent_th},
        )
        assert r_th.status_code == 400
        assert r_th.json()["code"] == "th_depth"

        # 6. Nhánh set_* trong preset
        r_set_len = client.put("/api/presets", json={"config_json": {"chapter_length_words": 50}})
        assert r_set_len.status_code == 400
        assert r_set_len.json()["code"] == "set_len_range"

        r_set_temp = client.put("/api/presets", json={"config_json": {"role_temperatures": {"draft": 5}}})
        assert r_set_temp.status_code == 400
        assert r_set_temp.json()["code"] == "set_temp_range"

        # 7. Nhánh char_name_taken vs tr_restore_dup
        c1 = create_character(conn, book_id, {"name": "Lan"})
        other = client.post(f"/api/books/{book_id}/characters", json={"name": "Mai mới"}).json()
        r_dup = client.put(f"/api/characters/{other['id']}", json={"name": "Lan"})
        assert r_dup.status_code == 400
        assert r_dup.json()["code"] == "char_name_taken"

        delete_character(conn, c1["id"])
        create_character(conn, book_id, {"name": "Lan"})
        r_restore_dup = client.post(f"/api/characters/{c1['id']}/undelete")
        assert r_restore_dup.status_code == 400
        assert r_restore_dup.json()["code"] == "tr_restore_dup"

        # 8. Nhánh xh_alt_self_many vs xh_alt_call_many
        c_a = create_character(conn, book_id, {"name": "Minh"})
        c_b = create_character(conn, book_id, {"name": "Hải"})
        too_many = [f"v{i}" for i in range(11)]
        r_self_many = client.post(
            f"/api/books/{book_id}/address_terms",
            json={
                "speaker_character_id": c_a["id"],
                "listener_character_id": c_b["id"],
                "self_term": "tôi",
                "listener_term": "anh",
                "self_term_variants": too_many,
            },
        )
        assert r_self_many.status_code == 400
        assert r_self_many.json()["code"] == "xh_alt_self_many"

        r_call_many = client.post(
            f"/api/books/{book_id}/address_terms",
            json={
                "speaker_character_id": c_a["id"],
                "listener_character_id": c_b["id"],
                "self_term": "tôi",
                "listener_term": "anh",
                "listener_term_variants": too_many,
            },
        )
        assert r_call_many.status_code == 400
        assert r_call_many.json()["code"] == "xh_alt_call_many"

        # 9. cd_max_tokens_range ở config.py (256..65536)
        r_tok = client.put(
            "/api/providers",
            json={
                "name": "myprov",
                "base_url": "https://api.example.com/v1",
                "api_key": "sk-test-key-1234",
                "chat_model": "gpt-test",
                "max_output_tokens": 100,
            },
        )
        assert r_tok.status_code == 400
        assert r_tok.json()["code"] == "cd_max_tokens_range"
    finally:
        conn.close()


def test_502_ai_actions_and_provider_check_return_error_kind(tmp_path: Path, monkeypatch) -> None:
    """Kiểm 502 AI lẻ trả er_ai_action + error_kind, auth_error riêng và check_connection trả cd_test_fail."""
    client, db_path, cfg_path = _setup_authed_client(tmp_path)
    # Lưu cấu hình AI giả
    r_cfg = client.put(
        "/api/providers",
        json={
            "name": "testprov",
            "base_url": "https://api.example.com/v1",
            "api_key": "sk-secret-key-999999",
            "chat_model": "test-model",
            "max_output_tokens": 4096,
        },
    )
    assert r_cfg.status_code == 200

    # Thử kết nối thất bại -> cd_test_fail + error_kind
    from app import ai_gateway

    def _fail_check(*args, **kwargs):
        raise AIGatewayError("Khóa API không đúng", error_kind="auth_error")

    monkeypatch.setattr(ai_gateway, "check_connection", _fail_check)
    r_cc = client.post("/api/providers/check_connection")
    assert r_cc.status_code == 502
    body_cc = r_cc.json()
    assert body_cc["code"] == "cd_test_fail"
    assert body_cc["error_kind"] == "auth_error"

    # Sửa văn thất bại do AI -> er_ai_action + error_kind
    book = client.post("/api/books", json={"title": "Sách AI"}).json()
    ch = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
    conn = open_database(db_path)
    try:
        save_chapter_content(conn, ch["id"], "Một đoạn văn mẫu có nội dung đầy đủ.", source="manual")
    finally:
        conn.close()

    from app import pipeline as pipeline_module

    def _fail_refine(*args, **kwargs):
        raise AIGatewayError("Cổng cắt", error_kind="gateway_cut")

    monkeypatch.setattr(pipeline_module, "run_refine", _fail_refine)
    r_ref = client.post(f"/api/chapters/{ch['id']}/refine")
    assert r_ref.status_code == 502
    assert r_ref.json()["code"] == "er_ai_action"
    assert r_ref.json()["error_kind"] == "gateway_cut"
    assert r_ref.json()["params"]["task"] == "Sửa văn"

    # Lưu lại biên niên sai khóa -> er_ai_action + error_kind='auth_error'
    def _fail_sum(*args, **kwargs):
        raise AIGatewayError("Sai khóa", error_kind="auth_error")

    monkeypatch.setattr(pipeline_module, "run_summarize", _fail_sum)
    r_sum = client.post(f"/api/chapters/{ch['id']}/summarize")
    assert r_sum.status_code == 502
    assert r_sum.json()["code"] == "er_ai_action"
    assert r_sum.json()["error_kind"] == "auth_error"


def test_writing_run_error_kind_isolation_and_frontend_resolution(tmp_path: Path) -> None:
    """Kiểm 5.3.4: không lấy lỗi lần thử cũ đã thành công, giữ nguyên nhân gốc khi không bản nháp, thoát HTML, ẩn bí mật."""
    db_path = tmp_path / "run_err.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách lượt viết")
        ch = create_chapter(conn, book["id"], "Chương 1")

        # Ca A: Lần 1 draft bị gateway_cut, lần 2 draft thành công (error=''), sau đó kết thúc vì cụt câu (run_draft_mid_sentence)
        cur = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, draft_chapter_version_id, created_at) "
            "VALUES (?, 'định hướng', 'error', 'drafting', 'Bản nháp dừng giữa câu.', NULL, '2026-12-18T10:00:00+07:00')",
            (ch["id"],),
        )
        run_id_a = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO writing_step (writing_run_id, role, model, input_json, output_text, error, error_kind, created_at) "
            "VALUES (?, 'draft', 'm', '{}', '', 'Cổng cắt', 'gateway_cut', '2026-12-18T10:00:01+07:00')",
            (run_id_a,),
        )
        conn.execute(
            "INSERT INTO writing_step (writing_run_id, role, model, input_json, output_text, error, error_kind, created_at) "
            "VALUES (?, 'draft', 'm', '{}', 'chữ chương', '', NULL, '2026-12-18T10:00:02+07:00')",
            (run_id_a,),
        )
        conn.commit()
        _record_run_error_meta(
            run_id_a,
            failed_status="drafting",
            error_message="Bản nháp dừng giữa câu.",
            error_code="run_draft_mid_sentence",
        )
        run_a = get_writing_run(conn, run_id_a)
        assert run_a is not None
        assert run_a["error_kind"] is None, "Không được lấy gateway_cut từ lần thử cũ đã thành công!"
        assert run_a["error_code"] == "run_draft_mid_sentence"

        # Ca B: Không có bản nháp, bước lỗi mới nhất là empty_response -> giữ nguyên nhân gốc
        cur_b = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, draft_chapter_version_id, created_at) "
            "VALUES (?, 'định hướng', 'error', 'drafting', 'Trả rỗng', NULL, '2026-12-18T10:01:00+07:00')",
            (ch["id"],),
        )
        run_id_b = int(cur_b.lastrowid)
        conn.execute(
            "INSERT INTO writing_step (writing_run_id, role, model, input_json, output_text, error, error_kind, created_at) "
            "VALUES (?, 'draft', 'm', '{}', '', 'Trả rỗng', 'empty_response', '2026-12-18T10:01:01+07:00')",
            (run_id_b,),
        )
        conn.commit()
        run_b = get_writing_run(conn, run_id_b)
        assert run_b is not None
        assert run_b["error_kind"] == "empty_response"

        # Ca C: Tác giả bấm dừng -> phân biệt với lỗi
        cur_c = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, draft_chapter_version_id, created_at) "
            "VALUES (?, 'định hướng', 'error', 'drafting', 'Đã dừng theo yêu cầu.', NULL, '2026-12-18T10:02:00+07:00')",
            (ch["id"],),
        )
        run_id_c = int(cur_c.lastrowid)
        conn.commit()
        run_c = get_writing_run(conn, run_id_c)
        assert run_c is not None
        assert run_c["error_kind"] == "stopped"
        assert run_c["error_code"] == "ai_err_stopped"
    finally:
        conn.close()

    # Kiểm phía trình duyệt (Node): cả 13 error_kind, 502 auth_error, thoát HTML, ẩn bí mật, silentError
    js_res = _run_node(
        """
        const fs = require('fs'), vm = require('vm');
        const ctx = {};
        vm.runInNewContext(fs.readFileSync('web/js/ui_text.js', 'utf8') + `
          globalThis.__E = {
            _uiResolveApiError,
            _uiResolveWritingRunError,
            _uiMaskTechnicalSecrets,
            _UI_AI_ERROR_KINDS
          };
        `, ctx);
        const { _uiResolveApiError, _uiResolveWritingRunError, _uiMaskTechnicalSecrets, _UI_AI_ERROR_KINDS } = ctx.__E;

        // 1. Kiểm đủ 13 error_kind không lộ {placeholder}
        const runKindResults = _UI_AI_ERROR_KINDS.map((kind) => {
          const r = _uiResolveWritingRunError({
            status: 'error',
            failed_status: 'drafting',
            chapter_number: 2,
            error_kind: kind,
            error: 'Chi tiết có sk-secret1234567890abcdef và Bearer tok_abc1234567890 <script>alert(1)</script>'
          });
          return { kind, title: r.title, body: r.body, action: r.action, technical: r.technical, isStopped: r.isStopped };
        });

        // 2. 502 auth_error -> câu trọn và action open_settings
        const auth502 = _uiResolveApiError({
          status: 502,
          data: {
            code: 'er_ai_action',
            error_kind: 'auth_error',
            params: { task: 'Sửa văn' },
            detail: 'HTTP 401 api_key=AIzaSySecretKey12345678901234567890'
          }
        });

        // 3. Lỗi mạng -> er_server_unreachable; 500/422 -> er_unknown; 400 chưa mã -> er_internal_request
        const netErr = _uiResolveApiError({ isNetworkError: true });
        const err422 = _uiResolveApiError({ status: 422, data: { detail: [{ loc: ['body'], msg: 'missing' }] } });
        const err500 = _uiResolveApiError({ status: 500, data: { detail: 'Traceback...' } });
        const err400 = _uiResolveApiError({ status: 400, data: { detail: 'Trường lạ.' } });
        const errNf = _uiResolveApiError({ status: 404, data: { code: 'er_not_found', params: { thing_key: 'er_thing_chapter' }, detail: 'Not found' } });
        const errTest = _uiResolveApiError({ status: 502, data: { code: 'cd_test_fail', error_kind: 'first_token_timeout', detail: 'Quá 120 giây' } });

        console.log(JSON.stringify({ runKindResults, auth502, netErr, err422, err500, err400, errNf, errTest }));
        """
    )
    assert len(js_res["runKindResults"]) == 13
    for item in js_res["runKindResults"]:
        assert "{" not in item["title"], f"Lộ placeholder ở {item['kind']}: {item['title']}"
        assert "sk-secret" not in item["technical"]
        assert "tok_abc1234567890" not in item["technical"]
        if item["kind"] == "stopped":
            assert item["isStopped"] is True
        if item["kind"] == "auth_error":
            assert item["action"] == "open_settings"

    assert js_res["auth502"]["code"] == "ai_err_auth_error"
    assert js_res["auth502"]["action"] == "open_settings"
    assert "AIzaSySecretKey" not in js_res["auth502"]["technical"]
    assert js_res["netErr"]["code"] == "er_server_unreachable"
    assert js_res["err422"]["code"] == "er_unknown"
    assert js_res["err500"]["code"] == "er_unknown"
    assert js_res["err400"]["code"] == "er_internal_request"
    assert "chương" in js_res["errNf"]["title"].lower()
    assert "{" not in js_res["errTest"]["title"]
    assert "{" not in js_res["errTest"]["body"]


def test_call_api_respects_silent_error_and_escapes_html_in_writing_runs() -> None:
    """Kiểm callApi tôn trọng silentError và writing_runs.js không chèn HTML thô từ currentRun.error."""
    res = _run_node(
        """
        const fs = require('fs'), vm = require('vm');
        const toasts = [];
        const docNodes = [];
        function mkEl(tag) {
          const el = {
            tagName: tag.toUpperCase(),
            className: '',
            children: [],
            attrs: {},
            style: { setProperty: () => {} },
            classList: { add: () => {}, remove: () => {} },
            setAttribute(k, v) { this.attrs[k] = String(v); },
            appendChild(c) { this.children.push(c); return c; },
            replaceChildren(...cs) { this.children = cs; },
            addEventListener() {},
            set textContent(v) { this._text = String(v); },
            get textContent() { return this._text || ''; },
          };
          return el;
        }
        const ctx = {
          document: {
            getElementById: () => null,
            createElement: mkEl,
            createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }),
          },
          window: { location: { hash: '#/shelf' } },
          fetch: async () => ({
            ok: false,
            status: 500,
            headers: { get: () => 'application/json' },
            json: async () => ({ detail: '<img src=x onerror=alert(1)> sk-secret9999999999999' }),
          }),
          setTimeout, clearTimeout, console, Promise, Error, Object, Array, Set, String, Number, Boolean, RegExp, JSON,
        };
        vm.runInNewContext(fs.readFileSync('web/js/ui_text.js', 'utf8'), ctx);
        vm.runInNewContext(fs.readFileSync('web/js/api.js', 'utf8'), ctx);
        ctx.showToast = (msg, isErr) => { toasts.push({ msg, isErr }); };
        ctx._uiMakeRiver = () => {};
        vm.runInNewContext(fs.readFileSync('web/js/writing_runs.js', 'utf8'), ctx);

        (async () => {
          let silentCaught = false;
          try {
            await ctx.callApi('/api/books', { silentError: true });
          } catch (e) {
            silentCaught = true;
          }
          const toastAfterSilent = toasts.length;

          try {
            await ctx.callApi('/api/books');
          } catch (e) {}
          const toastAfterLoud = toasts.length;

          const container = mkEl('div');
          container.isConnected = true;
          ctx._renderWritingRunsDom(container, 1, 0, [{
            id: 10,
            chapter_id: 1,
            chapter_number: 1,
            chapter_title: 'Mở đầu',
            status: 'error',
            failed_status: 'drafting',
            error_kind: 'gateway_cut',
            error: '<script>evil()</script> sk-abc1234567890abcdef'
          }]);

          // Đệ quy đọc cây DOM vừa dựng: đảm bảo không có thẻ SCRIPT và tech detail nằm trong DETAILS>PRE
          let foundScriptTag = false;
          let foundRawInMainTitle = false;
          let foundTechPre = '';
          function walk(n) {
            if (!n) return;
            if (n.tagName === 'SCRIPT') foundScriptTag = true;
            if (n.tagName === 'B' && String(n.textContent).includes('<script>')) foundRawInMainTitle = true;
            if (n.tagName === 'PRE') foundTechPre = n.textContent;
            for (const c of (n.children || [])) walk(c);
          }
          walk(container);

          console.log(JSON.stringify({
            silentCaught,
            toastAfterSilent,
            toastAfterLoud,
            toastMsg: toasts[0] ? toasts[0].msg : '',
            foundScriptTag,
            foundRawInMainTitle,
            foundTechPre
          }));
        })();
        """
    )
    assert res["silentCaught"] is True
    assert res["toastAfterSilent"] == 0, "silentError=true không được hiện toast!"
    assert res["toastAfterLoud"] == 1
    assert "<img" not in res["toastMsg"]
    assert res["foundScriptTag"] is False
    assert res["foundRawInMainTitle"] is False
    assert "sk-abc1234567890abcdef" not in res["foundTechPre"]
    assert "***" in res["foundTechPre"]


def test_chapter_action_404_http_and_end_to_end_error_banner(tmp_path: Path) -> None:
    """Hồi quy 10.2.4 & 10.2.5: 3 tuyến POST /refine, /summarize, /update_state 404 trả er_not_found + er_thing_chapter và hiện đủ hướng dẫn + Tải lại + Chi tiết kỹ thuật."""
    from app.pipeline.refine import run_refine as pipeline_run_refine
    from app.storage import open_database

    db_path = tmp_path / "err_404.db"
    cfg_path = tmp_path / "cfg.toml"
    app = create_app(database_path=db_path, config_path=cfg_path)
    client = TestClient(app)

    assert client.post("/api/auth/setup", json={"password": "MatKhauThu123!"}).status_code == 204

    endpoints = [
        "/api/chapters/999/refine",
        "/api/chapters/999/summarize",
        "/api/chapters/999/update_state",
    ]
    http_payloads: dict[str, dict] = {}
    for ep in endpoints:
        resp = client.post(ep)
        assert resp.status_code == 404, f"{ep} phải trả 404, nhận {resp.status_code}"
        body = resp.json()
        assert body.get("detail") == "Không tìm thấy chương."
        assert body.get("code") == "er_not_found", f"{ep} thiếu code er_not_found: {body}"
        assert body.get("params") == {"thing_key": "er_thing_chapter"}, (
            f"{ep} thiếu params thing_key er_thing_chapter: {body}"
        )
        http_payloads[ep] = body

    # Kiểm trực tiếp tầng pipeline/refine.py:3068 gắn mã lỗi er_not_found + er_thing_chapter
    conn = open_database(db_path)
    try:
        try:
            pipeline_run_refine(conn, chapter_id=999)
            raise AssertionError("run_refine(chapter_id=999) phải ném LookupError")
        except LookupError as exc:
            assert getattr(exc, "_error_code", None) == "er_not_found"
            assert getattr(exc, "_error_params", None) == {"thing_key": "er_thing_chapter"}
    finally:
        conn.close()

    # Đưa chính JSON 404 thật qua callApi -> #ui-api-error banner, kiểm không báo trùng, silentError im lặng,
    # mọi nút trong _uiResolveApiError đều có action, không bịa 120/60s và kiểm câu thật của 30 dòng JS
    payload_json = json.dumps(http_payloads["/api/chapters/999/refine"], ensure_ascii=False)
    js_res = _run_node(
        f"""
        const fs = require('fs'), vm = require('vm');
        const payload404 = {payload_json};
        const toasts = [];
        let reloadCount = 0;
        function mkEl(tag) {{
          const el = {{
            tagName: tag.toUpperCase(),
            id: '',
            className: '',
            hidden: false,
            open: false,
            children: [],
            attrs: {{}},
            listeners: {{}},
            style: {{ setProperty: () => {{}} }},
            classList: {{
              add(...cs) {{ this._s = new Set([...(this._s || []), ...cs]); el.className = [...this._s].join(' '); }},
              remove(...cs) {{ this._s = new Set([...(this._s || [])].filter(x => !cs.includes(x))); el.className = [...this._s].join(' '); }},
            }},
            setAttribute(k, v) {{ this.attrs[k] = String(v); }},
            getAttribute(k) {{ return this.attrs[k] || null; }},
            appendChild(c) {{ this.children.push(c); return c; }},
            replaceChildren(...cs) {{ this.children = cs; }},
            addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
            set textContent(v) {{ this._text = String(v); }},
            get textContent() {{
              if (this._text !== undefined && this.children.length === 0) return this._text;
              return (this._text || '') + this.children.map(c => c.textContent || '').join(' ');
            }},
          }};
          return el;
        }}
        const bannerHost = mkEl('div');
        bannerHost.id = 'ui-api-error';
        bannerHost.hidden = true;
        const toastEl = mkEl('div');
        toastEl.id = 'toast';
        toastEl.hidden = true;
        const ctx = {{
          document: {{
            getElementById: (id) => id === 'ui-api-error' ? bannerHost : id === 'toast' ? toastEl : null,
            createElement: mkEl,
            createTextNode: (t) => ({{ nodeType: 3, textContent: String(t) }}),
          }},
          window: {{
            location: {{ hash: '#/books/1', reload() {{ reloadCount += 1; }} }},
          }},
          fetch: async () => ({{
            ok: false,
            status: 404,
            headers: {{ get: () => 'application/json' }},
            json: async () => payload404,
          }}),
          setTimeout, clearTimeout, console, Promise, Error, Object, Array, Set, String, Number, Boolean, RegExp, JSON,
        }};
        const vmCtx = vm.createContext(ctx);
        vm.runInContext(fs.readFileSync('web/js/ui_text.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/api.js', 'utf8'), vmCtx);
        const uiTextObj = vm.runInContext('UI_TEXT', vmCtx);
        const origToast = ctx.showToast;
        ctx.showToast = (msg, opts) => {{ toasts.push({{ msg, opts }}); origToast(msg, opts); }};

        (async () => {{
          // 1. silentError=true: không hiện banner và không hiện toast
          try {{ await ctx.callApi('/api/chapters/999/refine', {{ method: 'POST', silentError: true }}); }} catch (_e) {{}}
          const silentBannerHidden = bannerHost.hidden;
          const silentToasts = toasts.length;

          // 2. callApi thường: hiện đủ banner (#ui-api-error), KHÔNG báo trùng toast
          try {{ await ctx.callApi('/api/chapters/999/refine', {{ method: 'POST' }}); }} catch (_e) {{}}
          const loudBannerHidden = bannerHost.hidden;
          const loudToasts = toasts.length;
          const bannerText = bannerHost.textContent;
          let detailsFound = null;
          let reloadBtn = null;
          function walk(n) {{
            if (!n) return;
            if (n.tagName === 'DETAILS') detailsFound = n;
            if (n.tagName === 'BUTTON' && n.textContent.trim() === 'Tải lại') reloadBtn = n;
            for (const c of (n.children || [])) walk(c);
          }}
          walk(bannerHost);
          if (reloadBtn && reloadBtn.listeners.click) {{
            reloadBtn.listeners.click.forEach(fn => fn());
          }}

          // 3. Kiểm mọi mã lỗi trong _uiResolveApiError có button thì phải có action
          const buttonWithoutAction = [];
          for (const key of Object.keys(uiTextObj.messages)) {{
            const entry = uiTextObj.messages[key];
            if (!entry || !entry.button) continue;
            if (key.startsWith('er_') || key.startsWith('run_') || key.startsWith('ol_') || key.startsWith('cd_') || key === 'vh_cast_stale' || key === 'save_failed') {{
              const r = ctx._uiResolveApiError({{ status: 400, code: key, detail: 'raw' }}, {{}});
              if (r.button && !r.action) {{
                buttonWithoutAction.push({{ key, button: r.button }});
              }}
            }}
          }}
          const r500 = ctx._uiResolveApiError({{ status: 500, detail: 'boom' }}, {{}});
          const r400 = ctx._uiResolveApiError({{ status: 400, detail: 'bad' }}, {{}});

          // 4. Không bịa 120/60 giây khi không rõ cấu hình, vẫn giữ số thật khi có
          const runNoSec = ctx._uiResolveWritingRunError({{
            status: 'error', failed_status: 'drafting', error_kind: 'first_token_timeout', error: 'timeout'
          }});
          const runWithSec = ctx._uiResolveWritingRunError({{
            status: 'error', failed_status: 'drafting', error_kind: 'first_token_timeout', error: 'Hết giờ sau 45 giây'
          }});

          // 5. Kiểm câu hiển thị thực của các dòng JS mục 10.2 (có đủ biến)
          const jsTexts = {{
            loadCard: ctx._uiGetMessage('er_load_failed', {{ what: 'dữ liệu thẻ' }}).title,
            loadReader: ctx._uiGetMessage('er_load_failed', {{ what: 'nội dung chương' }}).title,
            gapDays: ctx._uiGetMessage('ol_gap_invalid', {{ unit: 'ngày' }}).title,
            gapMonths: ctx._uiGetMessage('ol_gap_invalid', {{ unit: 'tháng' }}).title,
            gapYears: ctx._uiGetMessage('ol_gap_invalid', {{ unit: 'năm' }}).title,
            testFail: ctx._uiGetUserErrorText({{ status: 500, detail: 'x' }}, 'cd_test_fail', {{ name: 'OpenAI' }}),
            resaveFail: ctx._uiGetUserErrorText({{ status: 500, detail: 'x' }}, 'run_prev_resave_failed', {{ p: 2, n: 3 }}),
            saveFail: ctx._uiGetUserErrorText({{ status: 500, detail: 'x' }}, 'save_failed', {{ field: 'mục mạch ngầm' }}),
            dnErr: ctx._uiGetUserErrorText({{ status: 500, detail: 'x' }}, 'dn_error'),
          }};

          console.log(JSON.stringify({{
            silentBannerHidden,
            silentToasts,
            loudBannerHidden,
            loudToasts,
            bannerText,
            hasDetails: Boolean(detailsFound),
            detailsInitiallyClosed: detailsFound ? detailsFound.open === false : false,
            detailsText: detailsFound ? detailsFound.textContent : '',
            reloadCount,
            buttonWithoutAction,
            r500Action: r500.action,
            r400Action: r400.action,
            runNoSecTitle: runNoSec.title,
            runWithSecTitle: runWithSec.title,
            jsTexts,
          }}));
        }})();
        """
    )
    assert js_res["silentBannerHidden"] is True
    assert js_res["silentToasts"] == 0
    assert js_res["loudBannerHidden"] is False
    assert js_res["loudToasts"] == 0, "Đã hiện banner lỗi đầu màn thì không báo trùng toast!"
    assert "Không tìm thấy chương này." in js_res["bannerText"]
    assert "Tải lại trang để xem danh sách mới." in js_res["bannerText"]
    assert js_res["hasDetails"] is True
    assert js_res["detailsInitiallyClosed"] is True
    assert "POST /api/chapters/999/refine" in js_res["detailsText"]
    assert "HTTP 404" in js_res["detailsText"]
    assert js_res["reloadCount"] == 1
    assert js_res["buttonWithoutAction"] == []
    assert js_res["r500Action"] == "reload"
    assert js_res["r400Action"] == "reload"
    assert "120" not in js_res["runNoSecTitle"] and "thời gian chờ" in js_res["runNoSecTitle"]
    assert "45 giây" in js_res["runWithSecTitle"]
    assert js_res["jsTexts"]["loadCard"] == "Chưa tải được dữ liệu thẻ."
    assert js_res["jsTexts"]["loadReader"] == "Chưa tải được nội dung chương."
    assert js_res["jsTexts"]["gapDays"] == "Số ngày phải là số nguyên từ 0."
    assert js_res["jsTexts"]["gapMonths"] == "Số tháng phải là số nguyên từ 0."
    assert js_res["jsTexts"]["gapYears"] == "Số năm phải là số nguyên từ 0."
    assert "OpenAI" in js_res["jsTexts"]["testFail"]
    assert "chương 2" in js_res["jsTexts"]["resaveFail"] and "chương 3" in js_res["jsTexts"]["resaveFail"]
    assert "mục mạch ngầm" in js_res["jsTexts"]["saveFail"]
    assert "Chưa đăng nhập được." in js_res["jsTexts"]["dnErr"]


def test_review2_error_details_and_actions_login_foreshadow_outline() -> None:
    """Hồi quy 12.1 nhóm 2: login/tạo mật khẩu hiện details gập không lộ mật khẩu; foreshadows hiện nút Lưu lại gửi nội dung mới; outline 409->summarize 500 giữ 2 số chương + Thử lại đúng thứ tự."""
    res = _run_node(
        r"""
        const fs = require('fs'), vm = require('vm');
        class El {
          getBoundingClientRect() { return { top: 0, bottom: 0, height: 0 }; }
          constructor(tag) {
            this.tagName = tag.toUpperCase();
            this.nodeType = 1;
            this.id = '';
            this.attributes = {};
            this.type = '';
            this.childNodes = [];
            this.parentElement = null;
            this.listeners = {};
            this.style = { setProperty() {} };
            this.dataset = {};
            this.hidden = false;
            this.disabled = false;
            this.open = false;
            this.checked = false;
            this.value = '';
            this.autocomplete = '';
            this.placeholder = '';
            this.htmlFor = '';
            this.isConnected = true;
            this.classList = {
              _s: new Set(),
              add(...cs) { cs.forEach(c => c && this._s.add(c)); },
              remove(...cs) { cs.forEach(c => this._s.delete(c)); },
              toggle(c, f) { const on = f === undefined ? !this._s.has(c) : Boolean(f); on ? this._s.add(c) : this._s.delete(c); return on; },
              contains(c) { return this._s.has(c); },
            };
          }
          get className() { return [...this.classList._s].join(' '); }
          set className(v) { this.classList._s = new Set(String(v || '').split(/\s+/).filter(Boolean)); }
          get type() { return this.attributes.type || ''; }
          set type(v) { this.setAttribute('type', v); }
          get children() { return this.childNodes.filter(c => c.nodeType === 1); }
          get textContent() { return this.childNodes.map(c => c.nodeType === 3 ? c.nodeValue : c.textContent).join(''); }
          set textContent(v) {
            this.childNodes = [];
            if (v !== '' && v !== null && v !== undefined) this.appendChild(doc.createTextNode(String(v)));
          }
          appendChild(c) { c.parentElement = this; this.childNodes.push(c); return c; }
          append(...cs) { cs.forEach(c => this.appendChild(c)); }
          replaceChildren(...cs) { this.childNodes = []; cs.forEach(c => this.appendChild(c)); }
          setAttribute(k, v) { this.attributes[k] = String(v); if (k === 'id') this.id = String(v); }
          getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
          hasAttribute(k) { return k in this.attributes; }
          removeAttribute(k) { delete this.attributes[k]; }
          addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
          removeEventListener() {}
          focus() { doc.activeElement = this; }
          click() {
            if (this.disabled) return;
            this.dispatch('click');
            if (this.tagName === 'BUTTON' && (!this.type || this.type === 'submit')) {
              const form = this.closest('form');
              if (form) form.dispatch('submit');
            }
          }
          dispatch(ev, extra = {}) {
            const evt = Object.assign({
              type: ev,
              target: this,
              defaultPrevented: false,
              _stopped: false,
              preventDefault() { this.defaultPrevented = true; },
              stopPropagation() { this._stopped = true; },
              stopImmediatePropagation() { this._stopped = true; },
            }, extra);
            for (const fn of (this.listeners[ev] || [])) {
              fn(evt);
              if (evt._stopped) break;
            }
            return evt;
          }
          contains(other) {
            let cur = other;
            while (cur) { if (cur === this) return true; cur = cur.parentElement; }
            return false;
          }
          matches(sel) { return sel.split(',').some(p => _matchSimple(this, p.trim())); }
          closest(sel) {
            let cur = this;
            while (cur) { if (cur.matches && cur.matches(sel)) return cur; cur = cur.parentElement; }
            return null;
          }
          querySelectorAll(sel) {
            const parts = sel.split(',').map(s => s.trim()).filter(Boolean);
            const out = [];
            const walk = (n) => {
              for (const c of n.childNodes) {
                if (c.nodeType === 1) {
                  if (parts.some(p => _matchComplex(c, p))) out.push(c);
                  walk(c);
                }
              }
            };
            walk(this);
            return out;
          }
          querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
        }
        function _matchSimple(el, sel) {
          let rest = sel;
          const tagM = rest.match(/^[a-zA-Z0-9_-]+/);
          if (tagM) { if (el.tagName.toLowerCase() !== tagM[0].toLowerCase()) return false; rest = rest.slice(tagM[0].length); }
          const attrRe = /\[([a-zA-Z0-9_-]+)(?:=["']([^"']*)["'])?\]/g;
          let am;
          while ((am = attrRe.exec(rest)) !== null) {
            if (!el.hasAttribute(am[1])) return false;
            if (am[2] !== undefined && el.getAttribute(am[1]) !== am[2]) return false;
          }
          rest = rest.replace(attrRe, '');
          const idM = rest.match(/#([a-zA-Z0-9_-]+)/);
          if (idM && el.id !== idM[1]) return false;
          rest = rest.replace(/#[a-zA-Z0-9_-]+/g, '');
          const clsRe = /\.([a-zA-Z0-9_-]+)/g;
          let cm;
          while ((cm = clsRe.exec(rest)) !== null) { if (!el.classList.contains(cm[1])) return false; }
          return true;
        }
        function _matchComplex(el, sel) {
          const toks = sel.trim().split(/\s+/);
          if (!_matchSimple(el, toks[toks.length - 1])) return false;
          let cur = el.parentElement;
          let i = toks.length - 2;
          while (cur && i >= 0) { if (_matchSimple(cur, toks[i])) i--; cur = cur.parentElement; }
          return i < 0;
        }
        const docListeners = {};
        const doc = {
          documentElement: new El('html'),
          body: new El('body'),
          activeElement: null,
          createElement: (t) => new El(t),
          createElementNS: (_ns, t) => new El(t),
          createTextNode: (v) => ({ nodeType: 3, nodeValue: String(v), parentElement: null }),
          getElementById: (id) => doc.body.querySelector('#' + id),
          querySelector: (s) => doc.body.querySelector(s),
          querySelectorAll: (s) => doc.body.querySelectorAll(s),
          contains: (el) => doc.body.contains(el),
          addEventListener(ev, fn) { (docListeners[ev] = docListeners[ev] || []).push(fn); },
          removeEventListener() {},
        };
        const apiErrHost = new El('div'); apiErrHost.id = 'ui-api-error'; apiErrHost.hidden = true;
        const appRoot = new El('main'); appRoot.id = 'app-root';
        const dialog = new El('div'); dialog.id = 'ui-dialog'; dialog.hidden = true;
        const drawer = new El('aside'); drawer.id = 'ui-drawer'; drawer.hidden = true;
        const pop = new El('div'); pop.id = 'ui-pop'; pop.hidden = true;
        const popT = new El('span'); popT.id = 'ui-pop-t';
        const popB = new El('div'); popB.id = 'ui-pop-b';
        pop.append(popT, popB);
        const menu = new El('div'); menu.id = 'ui-menu'; menu.hidden = true;
        const scrim = new El('div'); scrim.id = 'ui-scrim'; scrim.hidden = true;
        const modal = new El('div'); modal.id = 'modal-root'; modal.className = 'hidden';
        const toast = new El('div'); toast.id = 'toast'; toast.hidden = true;
        doc.body.append(apiErrHost, appRoot, dialog, drawer, pop, menu, scrim, modal, toast);

        let fetchHandler = async () => ({ ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => ({}) });
        const win = {
          document: doc,
          innerWidth: 1360,
          innerHeight: 820,
          location: { hash: '#/login', search: '', pathname: '/', reload() {} },
          history: { replaceState() {} },
          addEventListener() {},
          removeEventListener() {},
          matchMedia: () => ({ matches: false }),
        };
        const ctx = {
          document: doc,
          window: win,
          URLSearchParams,
          localStorage: { getItem: () => null, setItem() {} },
          fetch: (url, opts) => fetchHandler(url, opts),
          requestAnimationFrame: (fn) => fn(),
          setTimeout: () => 1,
          clearTimeout() {},
          console, Date, Math, JSON, Object, Array, Set, Map, RegExp, String, Number, Boolean, Error, Promise,
          encodeURIComponent, decodeURIComponent, parseInt, isNaN,
          formatDateTimeVi: () => '18/12 10:00',
          formatTimeVi: () => '10:00',
          updateTopbar() {},
          navigateTo(h) { win.location.hash = h; },
        };
        ctx.globalThis = ctx;
        const vmCtx = vm.createContext(ctx);
        vm.runInContext(fs.readFileSync('web/js/ui_text.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/api.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/app.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/login.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/foreshadows.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/plot_ledger.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/story_events.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/outline_review.js', 'utf8'), vmCtx);

        const tick = () => new Promise(r => setImmediate(r));
        const jsonRes = (status, obj) => ({
          ok: status >= 200 && status < 300,
          status,
          headers: { get: () => 'application/json' },
          json: async () => obj,
        });

        (async () => {
          // A. login.js — tạo mật khẩu & đăng nhập khi 500 phải có <details> gập sẵn, không lộ mật khẩu, vẫn giữ lỗi gõ sai tại ô
          fetchHandler = async (url) => {
            if (url === '/api/auth/status') return jsonRes(200, { password_set: false, logged_in: false });
            if (url === '/api/auth/setup') return jsonRes(500, { code: 'er_unknown', detail: 'Lỗi DB setup giả lập' });
            return jsonRes(200, {});
          };
          const setupBox = new El('div');
          appRoot.appendChild(setupBox);
          await ctx.renderLoginScreen(setupBox);
          const pw1 = setupBox.querySelector('#login-password-new');
          const pw2 = setupBox.querySelector('#login-password-confirm');
          const setupBtn = setupBox.querySelector('button[type="submit"]');
          // Thử lỗi gõ sai tại ô (hai ô khác nhau) -> chỉ lỗi tại ô, không có details
          pw1.value = 'MatKhauBiMat99!';
          pw2.value = 'KhacMatKhau99!';
          setupBtn.click();
          await tick();
          const mismatchHasDetails = Boolean(setupBox.querySelector('.form-error details'));
          const mismatchText = (setupBox.querySelector('.form-error') || {}).textContent || '';
          // Gửi hai ô hợp lệ -> máy chủ trả 500
          pw2.value = 'MatKhauBiMat99!';
          setupBtn.click();
          await tick();
          await tick();
          const setupErrBox = setupBox.querySelector('.form-error');
          const setupDet = setupErrBox ? setupErrBox.querySelector('details.tech') : null;
          const setupDetText = setupDet ? setupDet.textContent : '';
          const setupBannerStillHidden = apiErrHost.hidden;

          // Đăng nhập khi 500
          fetchHandler = async (url) => {
            if (url === '/api/auth/status') return jsonRes(200, { password_set: true, logged_in: false });
            if (url === '/api/auth/login') return jsonRes(500, { code: 'er_unknown', detail: 'Lỗi DB login giả lập' });
            return jsonRes(200, {});
          };
          const loginBox = new El('div');
          appRoot.appendChild(loginBox);
          await ctx.renderLoginScreen(loginBox);
          const loginPw = loginBox.querySelector('#login-password');
          loginPw.value = 'MatKhauDangNhap88!';
          loginBox.querySelector('button[type="submit"]').click();
          await tick();
          await tick();
          const loginDet = loginBox.querySelector('.form-error details.tech');
          const loginDetText = loginDet ? loginDet.textContent : '';

          // B. foreshadows.js — lỗi 500 giữ chữ, hiện nút Lưu lại thật, sửa nội dung rồi bấm gửi đúng 1 yêu cầu mỗi lần
          let reloadCount = 0;
          win.location.reload = () => { reloadCount += 1; };
          const fsPosts = [];
          let fsNextStatus = 500;
          let fsSavedCount = 0;
          fetchHandler = async (url, opts = {}) => {
            if (url === '/api/books/1/foreshadows' && opts.method === 'POST') {
              fsPosts.push(JSON.parse(opts.body));
              if (fsNextStatus >= 400) {
                return jsonRes(fsNextStatus, { code: 'er_unknown', detail: 'Lỗi lưu mục mạch ngầm' });
              }
              return jsonRes(201, { id: 99 });
            }
            return jsonRes(200, {});
          };
          // 8b.8c: biểu mẫu nằm trong hộp thoại #ui-dialog, ô lỗi là .bn-dlg-err
          const btnIn = (root, label) => root ? root.querySelectorAll('button').find(b => b.textContent.trim() === label) : null;
          const typeInto = (el, value) => { el.value = value; el.dispatch('input'); };
          const openFsDialog = () => ctx._mnOpenAddEditDialog({
            bookId: 1,
            existing: null,
            charactersList: [],
            factsList: [],
            actsList: [],
            lookupMaps: {},
            trigger: null,
            onSaved: async () => { fsSavedCount += 1; },
            isStale: () => false,
          });
          openFsDialog();
          let fsTextarea = dialog.querySelector('#mn-dlg-content');
          let fsErrBox = dialog.querySelector('.bn-dlg-err');
          typeInto(fsTextarea, 'Chiếc trâm gãy');
          btnIn(dialog, 'Lưu mục').click();
          await tick();
          await tick();
          const fsRetryBtn1 = btnIn(fsErrBox, 'Lưu lại');
          const fsDet1 = fsErrBox.querySelector('details.tech');
          const fsPostsAfterFirstFail = fsPosts.length;
          const fsTextKept = fsTextarea.value;
          // Sửa nội dung rồi bấm Lưu lại (vẫn cho lỗi 500)
          typeInto(fsTextarea, 'Chiếc trâm gãy bản 2');
          if (fsRetryBtn1) fsRetryBtn1.click();
          await tick();
          await tick();
          const fsRetryBtn2 = btnIn(fsErrBox, 'Lưu lại');
          const fsPostsAfterSecondFail = fsPosts.length;
          const fsContentSecond = fsPosts[1] ? fsPosts[1].content : '';
          // Sửa tiếp rồi bấm Lưu lại (cho thành công 201)
          fsNextStatus = 201;
          typeInto(fsTextarea, 'Chiếc trâm gãy bản 3');
          if (fsRetryBtn2) fsRetryBtn2.click();
          await tick();
          await tick();
          const fsClosedAfterSave = dialog.hidden;

          // Lỗi nhập phải nhìn thấy, còn Tải lại không được gửi lại lệnh ghi.
          const localError = () => dialog.querySelectorAll('.f-error').map(e => e.textContent.trim()).join('|');
          openFsDialog();
          fsTextarea = dialog.querySelector('#mn-dlg-content');
          fsErrBox = dialog.querySelector('.bn-dlg-err');
          typeInto(fsTextarea, '   ');
          btnIn(dialog, 'Lưu mục').click();
          await tick();
          const blankItem = localError();
          let writes = 0;
          fetchHandler = async () => {
            writes += 1;
            return jsonRes(404, { code: 'er_not_found', detail: 'Không tìm thấy mục.' });
          };
          typeInto(fsTextarea, 'Thử tải lại');
          btnIn(dialog, 'Lưu mục').click();
          await tick();
          await tick();
          btnIn(fsErrBox, 'Tải lại').click();
          await tick();
          ctx._uiCloseDialog(false, true);

          // Việc ngoài trang nay ghi ở hộp Thêm sự kiện của Biên niên
          ctx._bnOpenEventDialog({
            bookId: 1,
            existing: null,
            chaptersList: [],
            charactersList: [],
            offstageTargets: [{ value: 'fs:1', label: 'Mục' }],
            lookupMaps: {},
            trigger: null,
            onSaved: async () => {},
            isStale: () => false,
          });
          const offText = dialog.querySelector('#bn-dlg-content');
          const offError = dialog.querySelector('.bn-dlg-err');
          typeInto(dialog.querySelector('#bn-dlg-day'), '3');
          dialog.querySelectorAll('.ui-switch').find(b => b.textContent.includes('Việc ngoài trang')).click();
          const offSelect = dialog.querySelector('#bn-dlg-fs-link');
          offSelect.value = 'fs:1';
          offSelect.dispatch('change');
          typeInto(offText, '   ');
          btnIn(dialog, 'Lưu sự kiện').click();
          await tick();
          const blankEvent = localError();
          typeInto(offText, 'Việc thử');
          fetchHandler = async () => {
            writes += 1;
            return jsonRes(500, { code: 'er_unknown', detail: 'Lỗi thử' });
          };
          btnIn(dialog, 'Lưu sự kiện').click();
          await tick();
          await tick();
          typeInto(offText, '');
          btnIn(offError, 'Lưu lại').click();
          await tick();
          const retryBlocked = writes === 2;
          ctx._uiCloseDialog(false, true);

          // C. outline_review.js — 409 -> lưu lại chương 1 -> summarize 500 -> giữ đủ 2 số chương + có Thử lại & Đóng + đúng thứ tự & số lệnh
          const olCalls = [];
          let summarizeStatus = 500;
          fetchHandler = async (url, opts = {}) => {
            const method = (opts && opts.method) || 'GET';
            olCalls.push(`${method} ${url}`);
            if (url.includes('/reset_preview')) return jsonRes(200, { notable: false });
            if (url === '/api/writing_runs' && method === 'POST') {
              if (olCalls.filter(c => c === 'POST /api/writing_runs').length === 1) {
                return jsonRes(409, {
                  detail: 'Chương 1 đã sửa sau lần lưu gần nhất.',
                  code: 'PREVIOUS_CHAPTER_NEEDS_RESAVE',
                  previous_chapter_id: 10,
                  previous_chapter_number: 1,
                  chapter_number: 2,
                });
              }
              return jsonRes(201, { id: 77, chapter_id: 11, status: 'outlining' });
            }
            if (url === '/api/chapters/10/summarize' && method === 'POST') {
              if (summarizeStatus >= 400) {
                return jsonRes(summarizeStatus, { code: 'er_unknown', detail: 'Lỗi summarize 500' });
              }
              return jsonRes(200, { ok: true });
            }
            return jsonRes(200, []);
          };
          const olBox = new El('div');
          appRoot.appendChild(olBox);
          ctx._renderOutlineStateA(olBox, 11, null, 1, { id: 11, number: 2, middle_locked: false });
          olBox.querySelector('textarea').value = 'Viết tiếp chương 2';
          olBox.querySelectorAll('button').find(b => b.textContent.trim() === 'Lập dàn ý').click();
          await tick();
          await tick();
          await tick();
          const dialogChoices = dialog.querySelectorAll('button').map(b => b.textContent.trim());
          const saveFirstBtn = dialog.querySelectorAll('button').find(b => b.textContent.includes('Lưu lại chương 1'));
          saveFirstBtn.click();
          await tick();
          await tick();
          await tick();
          const olBannerAfter500 = apiErrHost.hidden ? '' : apiErrHost.textContent;
          const olBannerBtns = apiErrHost.querySelectorAll('button').map(b => b.textContent.trim());
          const olBannerDetails = apiErrHost.querySelector('details.tech');
          const callsAfterSummarizeFail1 = [...olCalls];
          // Bấm Thử lại khi summarize vẫn 500
          const olRetryBtn1 = apiErrHost.querySelectorAll('button').find(b => b.textContent.trim() === 'Thử lại');
          if (olRetryBtn1) olRetryBtn1.click();
          await tick();
          await tick();
          await tick();
          const callsAfterRetryFail = [...olCalls];
          // Bấm Thử lại khi summarize thành công -> mới chạy POST /api/writing_runs
          summarizeStatus = 200;
          const olRetryBtn2 = apiErrHost.querySelectorAll('button').find(b => b.textContent.trim() === 'Thử lại');
          if (olRetryBtn2) olRetryBtn2.click();
          await tick();
          await tick();
          await tick();
          const callsAfterRetryOk = [...olCalls];

          // Kiểm bấm Đóng trên banner không gửi gì
          ctx._uiClearApiErrorBanner(true);
          summarizeStatus = 500;
          const callsCloseCheckStart = olCalls.length;
          // Dựng lại nhanh một lần 409->500 để bấm Đóng
          let force409 = true;
          fetchHandler = async (url, opts = {}) => {
            const method = (opts && opts.method) || 'GET';
            olCalls.push(`${method} ${url}`);
            if (url.includes('/reset_preview')) return jsonRes(200, { notable: false });
            if (url === '/api/writing_runs' && method === 'POST' && force409) {
              force409 = false;
              return jsonRes(409, { code: 'PREVIOUS_CHAPTER_NEEDS_RESAVE', previous_chapter_id: 10, previous_chapter_number: 1, chapter_number: 2 });
            }
            if (url === '/api/chapters/10/summarize') return jsonRes(500, { code: 'er_unknown', detail: 'fail' });
            return jsonRes(200, []);
          };
          const olBox2 = new El('div');
          appRoot.appendChild(olBox2);
          ctx._renderOutlineStateA(olBox2, 11, null, 1, { id: 11, number: 2, middle_locked: false });
          olBox2.querySelector('textarea').value = 'Định hướng 2';
          olBox2.querySelectorAll('button').find(b => b.textContent.trim() === 'Lập dàn ý').click();
          await tick(); await tick(); await tick();
          dialog.querySelectorAll('button').find(b => b.textContent.includes('Lưu lại chương 1')).click();
          await tick(); await tick(); await tick();
          const beforeCloseCount = olCalls.length;
          const closeBtn = apiErrHost.querySelectorAll('button').find(b => b.textContent.trim() === 'Đóng');
          if (closeBtn) closeBtn.click();
          await tick();
          const bannerHiddenAfterClose = apiErrHost.hidden;
          const afterCloseCount = olCalls.length;

          console.log(JSON.stringify({
            mismatchHasDetails,
            mismatchText,
            setupHasDetails: Boolean(setupDet),
            setupDetClosed: setupDet ? setupDet.open === false : false,
            setupDetText,
            setupLeaksPassword: setupDetText.includes('MatKhauBiMat99!') || (setupErrBox && setupErrBox.textContent.includes('MatKhauBiMat99!')),
            setupBannerStillHidden,
            loginHasDetails: Boolean(loginDet),
            loginDetClosed: loginDet ? loginDet.open === false : false,
            loginDetText,
            loginLeaksPassword: loginDetText.includes('MatKhauDangNhap88!'),
            fsTextKept,
            fsClosedAfterSave,
            fsHasRetryBtn: Boolean(fsRetryBtn1),
            fsHasDetails: Boolean(fsDet1),
            fsDetClosed: fsDet1 ? fsDet1.open === false : false,
            fsPostsAfterFirstFail,
            fsPostsAfterSecondFail,
            fsContentSecond,
            blankItem, blankEvent, retryBlocked, reloadCount, writes,
            fsPostsTotal: fsPosts.length,
            fsContentThird: fsPosts[2] ? fsPosts[2].content : '',
            fsSavedCount,
            dialogChoices,
            olBannerAfter500,
            olBannerBtns,
            olHasDetails: Boolean(olBannerDetails),
            olDetailsClosed: olBannerDetails ? olBannerDetails.open === false : false,
            callsAfterSummarizeFail1,
            callsAfterRetryFail,
            callsAfterRetryOk,
            bannerHiddenAfterClose,
            callsSentOnClose: afterCloseCount - beforeCloseCount,
          }));
        })();
        """
    )
    # login.js
    assert res["mismatchHasDetails"] is False
    assert "khớp" in res["mismatchText"]
    assert res["setupHasDetails"] is True
    assert res["setupDetClosed"] is True
    assert "POST /api/auth/setup" in res["setupDetText"] and "HTTP 500" in res["setupDetText"]
    assert res["setupLeaksPassword"] is False
    assert res["setupBannerStillHidden"] is True
    assert res["loginHasDetails"] is True
    assert res["loginDetClosed"] is True
    assert "POST /api/auth/login" in res["loginDetText"] and "HTTP 500" in res["loginDetText"]
    assert res["loginLeaksPassword"] is False
    # foreshadows.js
    assert res["fsTextKept"] == "Chiếc trâm gãy"
    assert res["fsClosedAfterSave"] is True
    assert res["fsHasRetryBtn"] is True
    assert res["fsHasDetails"] is True and res["fsDetClosed"] is True
    assert res["fsPostsAfterFirstFail"] == 1
    assert res["fsPostsAfterSecondFail"] == 2
    assert res["fsContentSecond"] == "Chiếc trâm gãy bản 2"
    assert res["fsPostsTotal"] == 3
    assert res["fsContentThird"] == "Chiếc trâm gãy bản 3"
    assert res["fsSavedCount"] == 1
    assert res["reloadCount"] == 1
    assert res["blankItem"] == "Nội dung thật không được để trống."
    assert res["blankEvent"] == "Ghi việc đã xảy ra trước khi lưu."
    assert res["retryBlocked"] and res["writes"] == 2
    # outline_review.js
    assert len(res["dialogChoices"]) == 3
    assert "chương 1" in res["olBannerAfter500"].lower() and "chương 2" in res["olBannerAfter500"].lower()
    assert "Thử lại" in res["olBannerBtns"] and "Đóng" in res["olBannerBtns"]
    assert res["olHasDetails"] is True and res["olDetailsClosed"] is True
    assert res["callsAfterSummarizeFail1"] == [
        "GET /api/chapters/11/reset_preview",
        "POST /api/writing_runs",
        "POST /api/chapters/10/summarize",
    ]
    assert res["callsAfterRetryFail"] == [
        "GET /api/chapters/11/reset_preview",
        "POST /api/writing_runs",
        "POST /api/chapters/10/summarize",
        "POST /api/chapters/10/summarize",
    ]
    assert res["callsAfterRetryOk"] == [
        "GET /api/chapters/11/reset_preview",
        "POST /api/writing_runs",
        "POST /api/chapters/10/summarize",
        "POST /api/chapters/10/summarize",
        "POST /api/chapters/10/summarize",
        "POST /api/writing_runs",
    ]
    assert res["bannerHiddenAfterClose"] is True
    assert res["callsSentOnClose"] == 0
