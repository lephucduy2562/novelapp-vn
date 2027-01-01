"""Bộ kiểm thử an toàn bấm và lưu phía máy chủ (GD8b-NV02, X1)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app import pipeline as pipeline_module
from app import storage as storage_module
from app.ai_gateway.client import AIGatewayStoppedError, _chat_once, call_chat
from app.config import save_config
from app.main import create_app
from app.pipeline.action_lock import compute_input_hash
from app.pipeline.refine import _finalize_refine_win
from app.pipeline.writing_run import (
    get_writing_run,
    list_writing_runs,
    recover_writing_runs,
    resume_writing_run,
)
from app.pipeline.writing_step import _call_role_with_diagnostics
from app.preset.preset import _json_values_equal
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    get_chapter,
    open_database,
    save_chapter_content,
)
from app.world import create_character, create_story_event, list_proposals


_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 5,
        "stream_gap_timeout_s": 5,
        "retry_count": 0,
    },
    "defaults": {
        "chat_model": "model-chinh",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "mock",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-secret",
        }
    ],
    "model": [
        {
            "name": "model-chinh",
            "provider": "mock",
            "max_output_tokens": 16000,
        }
    ],
}


def _make_auth_client(tmp_path: Path, name: str = "safety.db") -> tuple[Path, Any, TestClient]:
    db_path = tmp_path / name
    cfg_path = tmp_path / f"{name}.toml"
    save_config(_TEST_AI_CONFIG, cfg_path)
    app = create_app(db_path, config_path=cfg_path)
    client = TestClient(app)
    res = client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"})
    assert res.status_code == 204
    return db_path, app, client


def test_create_book_request_key_idempotent_serial_and_concurrent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path, _app, client = _make_auth_client(tmp_path, "books_idem.db")

    # 1. Nối tiếp cùng request_key -> cùng 1 sách
    r1 = client.post(
        "/api/books",
        json={"title": "Bí ẩn rừng thẳm", "description": "Mô tả", "request_key": "rk-serial-1"},
    )
    assert r1.status_code == 201
    b1 = r1.json()
    r2 = client.post(
        "/api/books",
        json={"title": "Bí ẩn rừng thẳm", "description": "Mô tả", "request_key": "rk-serial-1"},
    )
    assert r2.status_code == 201
    b2 = r2.json()
    assert b1["id"] == b2["id"]

    # 2. Đồng thời cùng request_key -> cả hai trả cùng 1 id, trong DB chỉ có 1 sách mới
    orig_create = storage_module.create_book
    entered = threading.Event()

    def _slow_create(conn: Any, title: str, description: str = "", **kwargs: Any) -> dict[str, Any]:
        entered.set()
        time.sleep(0.1)
        return orig_create(conn, title, description=description, **kwargs)

    monkeypatch.setattr(storage_module, "create_book", _slow_create)

    def _send_concurrent() -> dict[str, Any]:
        with TestClient(_app) as tc:
            tc.cookies.update(client.cookies)
            resp = tc.post(
                "/api/books",
                json={"title": "Bí ẩn song song", "description": "", "request_key": "rk-race-2"},
            )
            assert resp.status_code == 201
            return resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_send_concurrent)
        entered.wait(timeout=2.0)
        f2 = pool.submit(_send_concurrent)
        res1 = f1.result(timeout=5.0)
        res2 = f2.result(timeout=5.0)

    assert res1["id"] == res2["id"]

    conn = open_database(db_path)
    try:
        rows = conn.execute("SELECT id FROM book WHERE deleted = 0 ORDER BY id ASC").fetchall()
        assert len(rows) == 2
    finally:
        conn.close()


def test_concurrent_create_writing_run_rejected_in_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path, app_inst, client = _make_auth_client(tmp_path, "concurrent_wr.db")
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện khóa bấm")
        chap = create_chapter(conn, int(book["id"]), "Chương mở")
        chapter_id = int(chap["id"])
    finally:
        conn.close()

    started = threading.Event()
    release = threading.Event()

    def _slow_create_writing_run(*args: Any, **kwargs: Any) -> dict[str, Any]:
        started.set()
        release.wait(timeout=3.0)
        return {
            "id": 999,
            "chapter_id": chapter_id,
            "status": "waiting_outline",
            "outline_text": "dàn ý",
            "outline_json": {"beats": []},
            "steps": [],
            "warnings": [],
        }

    monkeypatch.setattr(pipeline_module, "create_writing_run", _slow_create_writing_run)

    def _call_create(delay: bool = False) -> Any:
        with TestClient(app_inst) as tc:
            tc.cookies.update(client.cookies)
            if delay:
                assert started.wait(timeout=2.0)
            return tc.post(
                "/api/writing_runs",
                json={"chapter_id": chapter_id, "direction": "viết mở đầu"},
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut1 = pool.submit(_call_create, False)
        fut2 = pool.submit(_call_create, True)
        try:
            resp2 = fut2.result(timeout=5.0)
        finally:
            release.set()
        resp1 = fut1.result(timeout=5.0)

    statuses = sorted([resp1.status_code, resp2.status_code])
    assert statuses == [200, 409]


def test_chapter_version_conflict_and_omitted_base_compat(tmp_path: Path) -> None:
    db_path, _app, client = _make_auth_client(tmp_path, "chap_conflict.db")
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách đụng bản")
        chap = create_chapter(conn, int(book["id"]), "Chương 1")
        v1 = save_chapter_content(conn, int(chap["id"]), "Bản một", source="manual")
        cv1 = int(v1["id"])
        chapter_id = int(chap["id"])
    finally:
        conn.close()

    # Lưu hợp lệ với base_chapter_version_id = cv1 -> lên cv2
    r_ok = client.post(
        f"/api/chapters/{chapter_id}/chapter_versions",
        json={"content": "Bản hai từ tab A", "base_chapter_version_id": cv1},
    )
    assert r_ok.status_code == 201
    cv2 = int(r_ok.json()["id"])
    assert cv2 > cv1

    # Tab B vẫn giữ cv1 -> báo 409 sf_conflict kèm current_chapter_version_id = cv2
    r_conflict = client.post(
        f"/api/chapters/{chapter_id}/chapter_versions",
        json={"content": "Bản của tab B", "base_chapter_version_id": cv1},
    )
    assert r_conflict.status_code == 409
    body = r_conflict.json()
    assert body["code"] == "sf_conflict"
    assert body["current_chapter_version_id"] == cv2

    # Bỏ qua base_chapter_version_id vẫn lưu bình thường (tương thích ngược)
    r_compat = client.post(
        f"/api/chapters/{chapter_id}/chapter_versions",
        json={"content": "Bản ba không kèm base"},
    )
    assert r_compat.status_code == 201
    assert int(r_compat.json()["id"]) > cv2


def test_preset_conflict_and_omitted_base_compat(tmp_path: Path) -> None:
    _db_path, _app, client = _make_auth_client(tmp_path, "preset_conflict.db")

    cur = client.get("/api/presets?scope=global").json()
    cfg_orig = dict(cur["config_json"])

    cfg_tab_a = dict(cfg_orig)
    cfg_tab_a["chapter_length_words"] = 3200
    r_a = client.put(
        "/api/presets",
        json={
            "scope": "global",
            "config_json": cfg_tab_a,
            "base_config_json": cfg_orig,
        },
    )
    assert r_a.status_code == 200
    server_cfg = r_a.json()["config_json"]
    assert server_cfg["chapter_length_words"] == 3200

    # Tab B gửi base_config_json cũ -> 409 set_conflict + config_json mới nhất
    cfg_tab_b = dict(cfg_orig)
    cfg_tab_b["chapter_length_words"] = 2800
    r_b = client.put(
        "/api/presets",
        json={
            "scope": "global",
            "config_json": cfg_tab_b,
            "base_config_json": cfg_orig,
        },
    )
    assert r_b.status_code == 409
    err_body = r_b.json()
    assert err_body["code"] == "set_conflict"
    assert err_body["config_json"]["chapter_length_words"] == 3200

    # Không gửi base_config_json -> tương thích ngược vẫn lưu được
    cfg_compat = dict(server_cfg)
    cfg_compat["chapter_length_words"] = 2600
    r_c = client.put(
        "/api/presets",
        json={"scope": "global", "config_json": cfg_compat},
    )
    assert r_c.status_code == 200
    assert r_c.json()["config_json"]["chapter_length_words"] == 2600


def test_startup_recovery_sets_and_clears_interrupted_at_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path, _app, client = _make_auth_client(tmp_path, "startup_rec.db")
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách khôi phục")
        chap = create_chapter(conn, int(book["id"]), "Chương 1")
        chapter_id = int(chap["id"])
        now_iso = "2026-01-01T00:00:00+00:00"
        cur = conn.execute(
            "INSERT INTO writing_run ("
            "chapter_id, direction, status, failed_status, error, draft_chapter_version_id, created_at"
            ") VALUES (?, ?, 'drafting', NULL, '', NULL, ?)",
            (chapter_id, "hướng viết", now_iso),
        )
        writing_run_id = int(cur.lastrowid)
        conn.commit()

        recovered = recover_writing_runs(conn)
        assert recovered >= 1

        row = get_writing_run(conn, writing_run_id)
        assert row is not None
        assert row["status"] == "error"
        assert row["interrupted_at_startup"] is True
        assert any(
            int(item["id"]) == writing_run_id and item.get("interrupted_at_startup") is True
            for item in list_writing_runs(conn, chapter_id=chapter_id)
        )
    finally:
        conn.close()

    r_list = client.get(f"/api/writing_runs?chapter_id={chapter_id}")
    assert r_list.status_code == 200
    assert r_list.json()[0]["interrupted_at_startup"] is True

    r_one = client.get(f"/api/writing_runs/{writing_run_id}")
    assert r_one.status_code == 200
    assert r_one.json()["interrupted_at_startup"] is True

    monkeypatch.setattr("app.pipeline.writing_run._execute_steps", lambda *a, **kw: None)
    conn2 = open_database(db_path)
    try:
        resumed = resume_writing_run(
            conn2,
            writing_run_id,
            config=_TEST_AI_CONFIG,
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={})),
        )
        assert resumed["interrupted_at_startup"] is False
    finally:
        conn2.close()

    r_after = client.get(f"/api/writing_runs/{writing_run_id}")
    assert r_after.status_code == 200
    assert r_after.json()["interrupted_at_startup"] is False


def test_auth_rate_limit_429_returns_locked_until(tmp_path: Path) -> None:
    _db_path, app_inst, client = _make_auth_client(tmp_path, "rate_limit.db")

    # Kiểm tra change_password bị khóa trả về 429 có locked_until hợp lệ
    last_pw_resp = None
    for _ in range(10):
        last_pw_resp = client.post(
            "/api/auth/change_password",
            json={"old_password": "sai-mat-khau", "new_password": "Mat-khau-moi-123"},
        )
        if last_pw_resp.status_code == 429:
            break
    assert last_pw_resp is not None and last_pw_resp.status_code == 429
    pw_body = last_pw_resp.json()
    assert pw_body["locked_until"]
    locked_dt = datetime.fromisoformat(pw_body["locked_until"])
    assert locked_dt > datetime.now(timezone.utc)

    # Kiểm tra /api/auth/login sai nhiều lần trả về 429 có locked_until
    anon = TestClient(app_inst)
    last_login_resp = None
    for _ in range(10):
        last_login_resp = anon.post("/api/auth/login", json={"password": "sai-mat-khau"})
        if last_login_resp.status_code == 429:
            break
    assert last_login_resp is not None and last_login_resp.status_code == 429
    login_body = last_login_resp.json()
    assert login_body["code"] == "dn_locked"
    assert login_body["locked_until"]
    login_locked_dt = datetime.fromisoformat(login_body["locked_until"])
    assert login_locked_dt > datetime.now(timezone.utc)


def test_core_change_proposal_stores_input_hash(tmp_path: Path) -> None:
    db_path = tmp_path / "core_hash.db"
    conn = open_database(db_path)
    apply_migrations(conn)
    try:
        book = create_book(conn, "Sách đề xuất")
        book_id = int(book["id"])
        char = create_character(
            conn,
            book_id,
            {
                "name": "Ngọc",
                "tier": "main",
                "core_json": {"identity": "Thợ rèn làng Đông"},
            },
        )
        ngoc_id = int(char["id"])
        chap = create_chapter(conn, book_id, "Chương 1")
        cv = save_chapter_content(conn, int(chap["id"]), "Ngọc nhận sắc phong.", source="manual")
        cv_id = int(cv["id"])
        ev = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": int(chap["id"]),
                "content": "Ngọc trở thành cận vệ.",
            },
        )
        ev_id = int(ev["id"])

        from app.pipeline.update_state import apply_update_state

        parsed = {
            "review": "Tốt",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "address_used": [],
            "core_change_proposals": [
                {
                    "character": f"C-{ngoc_id}",
                    "field": "identity",
                    "from": "Thợ rèn làng Đông",
                    "to": "Cận vệ phủ thành",
                    "reason": "Nhận sắc phong cuối chương.",
                    "event_refs": [0],
                }
            ],
        }
        apply_update_state(conn, int(chap["id"]), cv_id, parsed)

        props = list_proposals(conn, int(chap["id"]))
        core_props = [p for p in props if p["kind"] == "core_change"]
        assert len(core_props) == 1
        assert core_props[0]["payload_json"]["input_hash"] == compute_input_hash(
            "Thợ rèn làng Đông"
        )
    finally:
        conn.close()


def test_stop_event_aborts_non_stream_and_retry_without_extra_ai_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Dừng ngay khi chờ phản hồi non-stream (stream=False)
    entered_req = threading.Event()
    stop_ev = threading.Event()

    def _blocking_handler(request: httpx.Request) -> httpx.Response:
        entered_req.set()
        stop_ev.wait(timeout=3.0)
        # Đợi ngắn để vòng poll _chat_once kịp nhận stop_event và set reader_stop
        time.sleep(0.25)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "muộn"}, "finish_reason": "stop"}]},
        )

    transport = httpx.MockTransport(_blocking_handler)
    timer = threading.Timer(0.12, stop_ev.set)
    timer.start()
    t0 = time.perf_counter()
    try:
        with pytest.raises(AIGatewayStoppedError):
            _chat_once(
                model_name="model-chinh",
                model_info={"name": "model-chinh", "max_output_tokens": 1000},
                provider_info={
                    "name": "mock",
                    "base_url": "https://mock.local/v1",
                    "api_key": "sk-test",
                },
                messages=[{"role": "user", "content": "Xin chào"}],
                stream=False,
                params=None,
                on_chunk=None,
                client_timeout=httpx.Timeout(10.0),
                transport=transport,
                stop_event=stop_ev,
            )
    finally:
        timer.cancel()
    elapsed = time.perf_counter() - t0
    assert entered_req.is_set()
    assert elapsed < 1.5

    # 2. Dừng ngay trong vòng retry / pre-call check -> không gọi AI thêm lần nào
    db_path = tmp_path / "stop_retry.db"
    conn = open_database(db_path)
    apply_migrations(conn)
    try:
        book = create_book(conn, "Sách dừng")
        chap = create_chapter(conn, int(book["id"]), "Chương 1")
        cur = conn.execute(
            "INSERT INTO writing_run "
            "(chapter_id, direction, status, failed_status, error, draft_chapter_version_id, created_at) "
            "VALUES (?, '', 'drafting', NULL, '', NULL, '2026-01-01T00:00:00+00:00')",
            (int(chap["id"]),),
        )
        writing_run_id = int(cur.lastrowid)
        conn.execute(
            "UPDATE writing_run SET status = 'error', error = 'Đã dừng theo yêu cầu.' WHERE id = ?",
            (writing_run_id,),
        )
        conn.commit()

        call_count = 0

        def _should_not_be_called(*args: Any, **kwargs: Any) -> Any:
            nonlocal call_count
            call_count += 1
            raise AssertionError("Không được gọi AI sau khi lượt đã dừng")

        with pytest.raises(Exception):
            _call_role_with_diagnostics(
                conn,
                client=SimpleNamespace(call_chat=_should_not_be_called),
                config=_TEST_AI_CONFIG,
                role="writer",
                messages=[{"role": "user", "content": "Viết"}],
                step_kind="draft",
                chapter_id=int(chap["id"]),
                writing_run_id=writing_run_id,
            )
        assert call_count == 0
    finally:
        conn.close()

    # 3. Dừng trong lúc đang chờ thử lại (retry wait) -> ngắt chờ ngay và không gọi lần 2
    retry_attempts = 0
    retry_stop_ev = threading.Event()

    def _retry_503_handler(request: httpx.Request) -> httpx.Response:
        nonlocal retry_attempts
        retry_attempts += 1
        return httpx.Response(503, headers={"Retry-After": "5"}, json={"error": "busy"})

    retry_cfg = {
        **_TEST_AI_CONFIG,
        "connection": {
            **_TEST_AI_CONFIG["connection"],
            "retry_count": 2,
        },
    }
    retry_timer = threading.Timer(0.12, retry_stop_ev.set)
    retry_timer.start()
    t1 = time.perf_counter()
    try:
        with pytest.raises(AIGatewayStoppedError):
            call_chat(
                messages=[{"role": "user", "content": "Viết"}],
                config=retry_cfg,
                transport=httpx.MockTransport(_retry_503_handler),
                stop_event=retry_stop_ev,
            )
    finally:
        retry_timer.cancel()
    assert retry_attempts == 1
    assert (time.perf_counter() - t1) < 1.5


def test_refine_post_commit_check_failure_commits_and_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "refine_warn.db"
    conn = open_database(db_path)
    apply_migrations(conn)
    try:
        book = create_book(conn, "Sách sửa văn")
        chap = create_chapter(conn, int(book["id"]), "Chương 1")
        chapter_id = int(chap["id"])
        base_cv = save_chapter_content(conn, chapter_id, "Bản nháp đầu tiên.", source="ai_draft")
        base_cv_id = int(base_cv["id"])

        monkeypatch.setattr(
            "app.pipeline.refine.check_chapter_version",
            lambda _c, _cv_id: (_ for _ in ()).throw(RuntimeError("Lỗi hậu kiểm giả lập")),
        )

        res = _finalize_refine_win(
            connection=conn,
            chapter_id=chapter_id,
            writing_run_id=None,
            base_cv_id=base_cv_id,
            winning_text="Bản văn đã được gọt giũa mượt hơn.",
            version_source="ai_refine",
            winning_notes=[],
            draft_rep=SimpleNamespace(block_per_1000=0.0, observe_per_1000=0.0, words=5),
            draft_rates={"block_per_1000": 0.0, "observe_per_1000": 0.0, "words": 5},
            warnings=[],
            chosen_examples={},
            pack1={"missing_outline": False, "missing_brief": False},
            final_step_id=None,
            step1_for_patch=None,
            final_result="clean",
            final_attempt=1,
            final_gates={},
            final_over_budget=False,
            refine_unit="chapter",
            patch_meta=None,
        )

        assert res["refined"] is True
        assert int(res["chapter_version_id"]) > base_cv_id
        assert set(res.keys()) == {
            "chapter_id",
            "refined",
            "skipped",
            "result",
            "draft_chapter_version_id",
            "chapter_version_id",
            "draft_rates",
            "final_rates",
            "note_findings_count",
            "warnings",
        }
        codes = [w.get("code") for w in res["warnings"]]
        assert "kt_refine_saved_check_failed" in codes

        fresh_chap = get_chapter(conn, chapter_id)
        assert fresh_chap is not None
        assert int(fresh_chap["current_chapter_version_id"]) == int(res["chapter_version_id"])
    finally:
        conn.close()


def test_preset_base_config_round_float_vs_int_no_false_conflict(tmp_path: Path) -> None:
    assert _json_values_equal(True, 1) is False
    assert _json_values_equal(False, 0) is False
    assert _json_values_equal({"role_temperatures": {"draft": 1.0}}, {"role_temperatures": {"draft": 1}}) is True

    _db_path, _app, client = _make_auth_client(tmp_path, "preset_float_cmp.db")

    # 1. Lưu Thiết lập có nhiệt độ 1.0 và target_words 2500
    r1 = client.put(
        "/api/presets",
        json={
            "scope": "global",
            "config_json": {
                "chapter_length_words": 2500,
                "role_temperatures": {"draft": 1.0},
            },
        },
    )
    assert r1.status_code == 200
    saved1 = client.get("/api/presets?scope=global").json()["config_json"]
    assert saved1["role_temperatures"]["draft"] == 1.0

    # 2. Đổi số thực tròn 1.0 thành số nguyên 1 như JSON.stringify của trình duyệt,
    #    gửi làm base_config_json kèm thay đổi một ô khác -> 200, không báo xung đột giả
    browser_roundtrip_base = json.loads(json.dumps(saved1))
    browser_roundtrip_base["role_temperatures"]["draft"] = 1
    next_cfg = dict(browser_roundtrip_base)
    next_cfg["chapter_length_words"] = 3000
    r2 = client.put(
        "/api/presets",
        json={
            "scope": "global",
            "config_json": next_cfg,
            "base_config_json": browser_roundtrip_base,
        },
    )
    assert r2.status_code == 200
    assert r2.json()["config_json"]["chapter_length_words"] == 3000

    # 3. Gửi lại base_config_json thật sự cũ -> vẫn trả 409 set_conflict
    r3 = client.put(
        "/api/presets",
        json={
            "scope": "global",
            "config_json": {
                "chapter_length_words": 3500,
                "role_temperatures": {"draft": 1},
            },
            "base_config_json": saved1,
        },
    )
    assert r3.status_code == 409
    assert r3.json()["code"] == "set_conflict"
