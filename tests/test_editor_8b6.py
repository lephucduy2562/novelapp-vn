"""Kiểm thử X1 cho GD8b-NV06: Duyệt dàn ý, trình sửa chương, trang đọc (phía máy chủ)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx

from app.main import create_app
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.storage.finding import create_finding
from app.world import create_character
from tests.test_api import _make_api_sample_outline

_SAMPLE_PW = "Mat-khau-thu-8b6!"


def _write_fake_ai_config(tmp_path: Path) -> Path:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        """
[connection]
first_token_timeout_s = 30
stream_gap_timeout_s = 30
retry_count = 0

[[provider]]
name = "fake"
kind = "openai_compatible"
base_url = "https://fake.local/v1"
api_key = "sk-fake-test-key"

[[model]]
name = "fake-chat"
provider = "fake"
max_output_tokens = 4096

[defaults]
chat_model = "fake-chat"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    return cfg_path


def _make_client_with_fake_ai(tmp_path: Path, handler):
    db_path = tmp_path / "test_8b6.db"
    cfg_path = _write_fake_ai_config(tmp_path)
    transport = httpx.MockTransport(handler)
    app = create_app(db_path, config_path=cfg_path)
    app.state.ai_transport = transport
    client = TestClient(app)
    res = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert res.status_code == 204
    return client, db_path


def _fake_chat_response(content: str) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content=(
            f'data: {json.dumps({"choices": [{"delta": {"content": content}, "finish_reason": None}]})}\n\n'
            f'data: {json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 120, "completion_tokens": 80}})}\n\n'
            "data: [DONE]\n\n"
        ).encode("utf-8"),
    )


def test_redo_outline_stops_waiting_and_error_run_does_not_block(tmp_path: Path) -> None:
    """X1: Dừng lượt chờ duyệt rồi tạo lượt mới nhận đúng 1 lần gọi AI; lượt cũ lỗi không chặn."""
    ai_calls: list[dict] = []
    outline_box: dict = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        ai_calls.append(body)
        return _fake_chat_response(json.dumps(outline_box["payload"], ensure_ascii=False))

    client, db_path = _make_client_with_fake_ai(tmp_path, _handler)
    conn = open_database(db_path)
    try:
        book = create_book(conn, title="Bến sông thử")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        ch = create_chapter(conn, book["id"], "Qua đò", number=1)
        outline_box["payload"] = _make_api_sample_outline(f"C-{lan['id']}", "")
    finally:
        conn.close()

    # Tạo lượt 1 -> chờ duyệt dàn ý
    r1 = client.post(
        "/api/writing_runs",
        json={"chapter_id": ch["id"], "direction": "Hướng ban đầu cho chương 1."},
    )
    assert r1.status_code == 200, r1.text
    run1 = r1.json()
    assert run1["status"] == "awaiting_outline_approval"
    assert len(ai_calls) == 1

    # Dừng lượt 1 rồi tạo lượt 2 với định hướng mới -> đúng 1 lần gọi lập dàn ý mới
    ai_calls.clear()
    r_stop = client.post(f"/api/writing_runs/{run1['id']}/stop")
    assert r_stop.status_code == 200, r_stop.text
    assert r_stop.json()["status"] == "error"

    new_dir = "Hướng mới: Lan gặp Minh ngay ở bến sông trước khi trời sáng."
    r2 = client.post(
        "/api/writing_runs",
        json={"chapter_id": ch["id"], "direction": new_dir},
    )
    assert r2.status_code == 200, r2.text
    run2 = r2.json()
    assert run2["status"] == "awaiting_outline_approval"
    assert run2["direction"] == new_dir
    assert len(ai_calls) == 1

    # Lượt cũ ở trạng thái error (mô phỏng lượt hỏng) không chặn tạo lượt mới
    ai_calls.clear()
    conn = open_database(db_path)
    try:
        conn.execute("UPDATE writing_run SET status = 'error', error = 'Lỗi mạng giả' WHERE id = ?", (run2["id"],))
        conn.commit()
    finally:
        conn.close()

    r3 = client.post(
        "/api/writing_runs",
        json={"chapter_id": ch["id"], "direction": "Hướng thứ ba sau khi lượt trước lỗi."},
    )
    assert r3.status_code == 200, r3.text
    assert r3.json()["status"] == "awaiting_outline_approval"
    assert len(ai_calls) == 1


def test_revert_paragraph_restore_version_skip_finding_and_manual_speaker(tmp_path: Path) -> None:
    """X1: trả đoạn cũ, khôi phục phiên bản, bỏ qua phát hiện, sửa người nói manual & kiểm trường JSON."""
    client, db_path = _make_client_with_fake_ai(
        tmp_path,
        lambda _req: httpx.Response(500, json={"error": "not expected"}),
    )
    conn = open_database(db_path)
    try:
        book = create_book(conn, title="Sách kiểm thử 8b.6")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        ch = create_chapter(conn, book["id"], "Đêm trên bến", number=1)
        ch2 = create_chapter(conn, book["id"], "Chương hai trống", number=2)
        conn.execute(
            "UPDATE chapter SET story_day_start = 5 WHERE id = ?",
            (ch["id"],),
        )
        draft_text = (
            "Đoạn một giữ nguyên.\n\n"
            "\"Trời sắp mưa rồi,\" Lan khẽ nói.\n\n"
            "Đoạn ba cũ trước khi sửa văn."
        )
        v_draft = save_chapter_content(conn, ch["id"], draft_text, source="ai_draft")
        refined_text = (
            "Đoạn một giữ nguyên.\n\n"
            "\"Trời sắp mưa rồi,\" Lan khẽ nói.\n\n"
            "Đoạn ba đã được sửa văn mượt hơn."
        )
        v_ref = save_chapter_content(conn, ch["id"], refined_text, source="ai_refine")
        finding = create_finding(
            conn,
            v_ref["id"],
            {
                "rule_id": "TEST_RULE",
                "source": "rule",
                "severity": "observe",
                "start_offset": 0,
                "end_offset": 8,
                "advice": "Câu mở đầu nên rõ hơn.",
            },
        )
        conn.execute(
            "INSERT INTO dialogue_speaker (chapter_version_id, dialogue_index, character_id, source) "
            "VALUES (?, 1, ?, 'ai')",
            (v_ref["id"], lan["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    # 1. Kiểm mọi trường JSON refine_view mà JS đọc đều có trong phản hồi thật
    rv_res = client.get(f"/api/chapters/{ch['id']}/refine_view")
    assert rv_res.status_code == 200
    rv = rv_res.json()
    assert rv["current_chapter_version"]["id"] == v_ref["id"]
    assert rv["current_chapter_version"]["source"] == "ai_refine"
    assert rv["previous_chapter_version"]["id"] == v_draft["id"]
    assert rv["diff"]["has_changes"] is True
    assert isinstance(rv["diff"]["blocks"], list)
    assert any(b["kind"] != "equal" for b in rv["diff"]["blocks"])

    # Kiểm trường JSON chapter (story_day_start, middle_locked, current_chapter_version_id)
    ch_json = client.get(f"/api/chapters/{ch['id']}").json()
    for key in ("id", "book_id", "number", "title", "story_day_start", "current_chapter_version_id", "middle_locked"):
        assert key in ch_json, f"Thiếu trường chapter.{key}"
    assert ch_json["story_day_start"] == 5

    # Kiểm trường JSON overview (chapters, plot_units, rewrite_allowed, rewrite_lock_code)
    ov_json = client.get(f"/api/books/{book['id']}/overview").json()
    assert "chapters" in ov_json and "plot_units" in ov_json
    ov_ch1 = next(c for c in ov_json["chapters"] if c["id"] == ch["id"])
    for key in ("id", "number", "status_label", "has_text", "rewrite_allowed", "rewrite_lock_code"):
        assert key in ov_ch1, f"Thiếu trường overview.chapters[].{key}"

    # Kiểm trường JSON style_avoid_pairs
    av_created = client.post(
        f"/api/books/{book['id']}/style_avoid_pairs",
        json={"avoid_text": "khẽ nói", "prefer_text": "nói nhỏ", "note": "Chương 1"},
    )
    assert av_created.status_code == 201, av_created.text
    av_item = av_created.json()
    for key in ("id", "book_id", "avoid_text", "prefer_text", "note"):
        assert key in av_item, f"Thiếu trường style_avoid_pairs.{key}"

    # Kiểm trường JSON findings (id, severity, advice, start_offset, utf16_start, status)
    f_list = client.get(f"/api/chapters/{ch['id']}/findings?status=open").json()
    assert len(f_list) == 1
    for key in ("id", "severity", "advice", "start_offset", "utf16_start", "status"):
        assert key in f_list[0], f"Thiếu trường findings[].{key}"

    # 2. Bỏ qua phát hiện bằng đúng lệnh của trang Kiểm tra
    put_f = client.put(f"/api/findings/{finding['id']}", json={"status": "dismissed"})
    assert put_f.status_code == 200
    assert put_f.json()["status"] == "dismissed"
    open_after = client.get(f"/api/chapters/{ch['id']}/findings?status=open").json()
    assert open_after == []

    # 3. Sửa người nói qua API ghi source = 'manual'
    put_sp = client.put(
        f"/api/chapter_versions/{v_ref['id']}/dialogue_speakers/1",
        json={"character_id": minh["id"]},
    )
    assert put_sp.status_code == 200, put_sp.text
    sp_data = put_sp.json()
    assert sp_data["character_id"] == minh["id"]
    assert sp_data["source"] == "manual"

    # 4. Trả đoạn cũ: lưu chữ thay đúng 1 đoạn -> tạo đúng 1 bản manual mới, bản ai_refine còn nguyên
    before_vers = client.get(f"/api/chapters/{ch['id']}/chapter_versions").json()
    reverted_text = (
        "Đoạn một giữ nguyên.\n\n"
        "\"Trời sắp mưa rồi,\" Lan khẽ nói.\n\n"
        "Đoạn ba cũ trước khi sửa văn."
    )
    save_res = client.post(
        f"/api/chapters/{ch['id']}/chapter_versions",
        json={"content": reverted_text, "base_chapter_version_id": v_ref["id"]},
    )
    assert save_res.status_code == 201, save_res.text
    manual_ver = save_res.json()
    assert manual_ver["source"] == "manual"
    after_revert_vers = client.get(f"/api/chapters/{ch['id']}/chapter_versions").json()
    assert len(after_revert_vers) == len(before_vers) + 1
    assert any(v["id"] == v_ref["id"] and v["source"] == "ai_refine" for v in after_revert_vers)

    # 5. Khôi phục phiên bản tạo bản restore, không xóa bản nào
    rest_res = client.post(
        f"/api/chapters/{ch['id']}/chapter_versions/{v_ref['id']}/restore"
    )
    assert rest_res.status_code == 201, rest_res.text
    rest_ver = rest_res.json()
    assert rest_ver["source"] == "restore"
    after_restore_vers = client.get(f"/api/chapters/{ch['id']}/chapter_versions").json()
    assert len(after_restore_vers) == len(after_revert_vers) + 1
    assert all(
        any(v["id"] == old["id"] for v in after_restore_vers)
        for old in after_revert_vers
    )
    # Chương 2 trống tồn tại để đảm bảo dữ liệu đọc không bị nhầm
    assert client.get(f"/api/chapters/{ch2['id']}/text_parts").json() == []
