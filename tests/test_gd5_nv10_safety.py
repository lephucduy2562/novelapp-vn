"""Test GD5-NV10 Nhóm A: an toàn dữ liệu khi lưu (A1, A2, A3, A4, A5, A6)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.main import create_app
from app.pipeline.action_lock import (
    ACTION_BUSY_MESSAGE,
    STALE_INPUT_REFINE_MESSAGE,
    STALE_INPUT_RUN_MESSAGE,
)
from app.pipeline.brief import run_brief
from app.pipeline.refine import run_refine
from app.pipeline.summarize import apply_summary
from app.pipeline.update_state import apply_update_state, run_update_state
from app.pipeline.writing_run import (
    approve_outline,
    create_writing_run,
    get_writing_run,
    resume_writing_run,
)
from app.preset import update_preset
from app.storage import (
    create_book,
    create_chapter,
    get_chapter,
    get_chapter_version,
    list_chapter_versions,
    list_findings,
    open_database,
    save_chapter_content,
)
from app.storage.library import ENCODING_CORRUPTION_MESSAGE
from app.world import (
    address_terms_at,
    create_address_term,
    create_calendar_mark,
    create_character,
    create_character_goal,
    create_character_pair,
    create_foreshadow,
    create_plot_thread,
    create_relation,
    create_state_row,
    create_story_event,
    create_story_fact,
    list_plot_threads,
    list_character_goals,
    list_character_knowledge,
    list_character_pairs,
    list_foreshadows,
    list_proposals,
    list_relations,
    list_state_rows,
    set_character_knowledge,
    set_dialogue_speaker,
    update_character,
    update_setting_profile,
    update_story_fact,
)


_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 120,
        "stream_gap_timeout_s": 60,
        "retry_count": 1,
    },
    "defaults": {
        "chat_model": "test-model",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "test_provider",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-test-key",
        }
    ],
    "model": [
        {
            "name": "test-model",
            "provider": "test_provider",
            "max_output_tokens": 4096,
        }
    ],
}


def _make_stream_response(content: str, finish_reason: str = "stop") -> httpx.Response:
    chunk = json.dumps(
        {
            "choices": [
                {
                    "delta": {"content": content},
                    "finish_reason": finish_reason,
                }
            ],
            "usage": {"prompt_tokens": 50, "completion_tokens": 40},
        },
        ensure_ascii=False,
    )
    return httpx.Response(
        200,
        content=f"data: {chunk}\n\ndata: [DONE]\n\n".encode("utf-8"),
        headers={"content-type": "text/event-stream"},
    )


def _valid_outline_dict(lan_id: int, minh_id: int) -> dict[str, Any]:
    return {
        "chapter_goal": "Lan hỏi Minh về bức thư cũ.",
        "time_plan": {
            "gap_days": 0,
            "gap_months": 0,
            "gap_years": 0,
            "certainty": "exact",
            "note": "Cùng buổi tối.",
        },
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "evening",
                "location": "Quán trà",
                "pov": f"C-{lan_id}",
                "present": [f"C-{lan_id}", f"C-{minh_id}"],
                "anchor": None,
                "purpose": "Mở chuyện bức thư.",
                "beats": [
                    {
                        "kind": "life",
                        "mode": "open",
                        "setup": "Lan rót trà mời Minh.",
                        "wants": [{"who": f"C-{lan_id}", "want": "Giữ không khí êm."}],
                        "outcome": None,
                        "aim": "Dựng bối cảnh.",
                        "actors": [f"C-{lan_id}"],
                        "because": "",
                        "threads": [],
                        "debt_actions": [],
                        "reveals": [],
                        "relies_on": [],
                    },
                    {
                        "kind": "character",
                        "mode": "open",
                        "setup": "Minh nhắc lại chuyến đò sáng nay.",
                        "wants": [{"who": f"C-{minh_id}", "want": "Lảng chuyện."}],
                        "outcome": None,
                        "aim": "Lộ thái độ của Minh.",
                        "actors": [f"C-{minh_id}"],
                        "because": "",
                        "threads": [],
                        "debt_actions": [],
                        "reveals": [],
                        "relies_on": [],
                    },
                ],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "night",
                "location": "Sân gạch",
                "pov": f"C-{lan_id}",
                "present": [f"C-{lan_id}", f"C-{minh_id}"],
                "anchor": None,
                "purpose": "Hai người chia tay dưới mưa.",
                "beats": [
                    {
                        "kind": "character",
                        "mode": "open",
                        "setup": "Lan đứng dưới hiên nhìn Minh bước ra cổng.",
                        "wants": [{"who": f"C-{lan_id}", "want": "Hỏi nốt một câu."}],
                        "outcome": None,
                        "aim": "Giữ dư âm.",
                        "actors": [f"C-{lan_id}"],
                        "because": "",
                        "threads": [],
                        "debt_actions": [],
                        "reveals": [],
                        "relies_on": [],
                    },
                    {
                        "kind": "life",
                        "mode": "open",
                        "setup": "Minh khép cổng gỗ rồi đi dọc con đường đất.",
                        "wants": [{"who": f"C-{minh_id}", "want": "Về sớm."}],
                        "outcome": None,
                        "aim": "Khép buổi tối.",
                        "actors": [f"C-{minh_id}"],
                        "because": "",
                        "threads": [],
                        "debt_actions": [],
                        "reveals": [],
                        "relies_on": [],
                    },
                ],
            },
        ],
        "ends_on": {"kind": "hình ảnh", "text": "Ngọn đèn dầu chao nghiêng trước gió."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _valid_brief_dict(lan_id: int, minh_id: int) -> dict[str, Any]:
    return {
        "frame": {"now": "Buổi tối mưa nhẹ.", "continues_from": "Sau bữa cơm."},
        "scenes": [
            {
                "scene_index": 1,
                "setting": "Quán trà nhỏ ven đường.",
                "pov": {"character": f"C-{lan_id}", "preoccupied_with": "Bức thư cũ."},
                "background": "",
                "people": [
                    {
                        "character": f"C-{lan_id}",
                        "presence": "main",
                        "who": "",
                        "looks": "",
                        "past": "",
                        "withheld": [],
                        "now": "Cầm ấm trà nóng.",
                        "wants": {"what": "Hỏi chuyện", "from": f"C-{minh_id}", "how": "Nhẹ nhàng", "stance": "việc riêng"},
                        "pressure": "",
                        "voice": "",
                        "outward": "",
                        "grasp": "",
                        "knows": "",
                        "not_knows": "",
                        "misbelief": "",
                        "may_guess": "",
                    },
                    {
                        "character": f"C-{minh_id}",
                        "presence": "main",
                        "who": "",
                        "looks": "",
                        "past": "",
                        "withheld": [],
                        "now": "Áo ướt vai.",
                        "wants": {"what": "Đổi chuyện", "from": f"C-{lan_id}", "how": "Cười trừ", "stance": "cưỡng lại"},
                        "pressure": "",
                        "voice": "",
                        "outward": "Nét mặt bình thản.",
                        "grasp": "",
                        "knows": "",
                        "not_knows": "",
                        "misbelief": "",
                        "may_guess": "",
                    },
                ],
                "callbacks": [],
                "must": [],
                "lens": "Ấm trà và mưa ngoài hiên.",
                "physical": "Lan ngồi bên bàn, Minh đứng cạnh cửa.",
                "beats_plan": [
                    {"beat": 1, "how": "Lan rót trà đặt trước mặt Minh.", "basis": "Tính điềm tĩnh."},
                    {"beat": 2, "how": "Minh nhắc chuyện chuyến đò để tránh câu hỏi.", "basis": "Tính kín tiếng."},
                ],
            },
            {
                "scene_index": 2,
                "setting": "Sân gạch ướt mưa.",
                "pov": {"character": f"C-{lan_id}", "preoccupied_with": "Lời hẹn."},
                "background": "",
                "people": [
                    {
                        "character": f"C-{lan_id}",
                        "presence": "main",
                        "who": "",
                        "looks": "",
                        "past": "",
                        "withheld": [],
                        "now": "Đứng dưới hiên.",
                        "wants": {"what": "Nhìn theo", "from": f"C-{minh_id}", "how": "Lặng lẽ", "stance": "việc riêng"},
                        "pressure": "",
                        "voice": "",
                        "outward": "",
                        "grasp": "",
                        "knows": "",
                        "not_knows": "",
                        "misbelief": "",
                        "may_guess": "",
                    },
                    {
                        "character": f"C-{minh_id}",
                        "presence": "main",
                        "who": "",
                        "looks": "",
                        "past": "",
                        "withheld": [],
                        "now": "Khoác áo tơi.",
                        "wants": {"what": "Rời đi", "from": f"C-{lan_id}", "how": "Bước nhanh", "stance": "việc riêng"},
                        "pressure": "",
                        "voice": "",
                        "outward": "Quay lưng ra cổng.",
                        "grasp": "",
                        "knows": "",
                        "not_knows": "",
                        "misbelief": "",
                        "may_guess": "",
                    },
                ],
                "callbacks": [],
                "must": [],
                "lens": "Cánh cổng gỗ và ngọn đèn dầu.",
                "physical": "Lan cầm đèn dầu, Minh ở ngoài cổng.",
                "beats_plan": [
                    {"beat": 1, "how": "Lan nhìn theo bóng Minh dưới mưa.", "basis": "Đang phân vân."},
                    {"beat": 2, "how": "Minh khép cổng rồi bước dọc đường đất.", "basis": "Không muốn nán lại."},
                ],
            },
        ],
        "used_ids": [],
        "additions": [],
        "notes_for_next_outline": [],
        "ends_on": None,
    }


def _make_authed_client(tmp_path: Path, db_name: str, transport: httpx.BaseTransport | None = None) -> tuple[TestClient, Path]:
    db_path = tmp_path / db_name
    cfg_path = tmp_path / f"{db_name}_config.toml"
    import app.config as app_cfg

    app_cfg.save_config(_TEST_AI_CONFIG, path=cfg_path)
    app = create_app(
        database_path=db_path,
        config_path=cfg_path,
    )
    app.state.ai_transport = transport
    client = TestClient(app)
    resp = client.post("/api/auth/setup", json={"password": "mat-khau-thu-nghiem-123"})
    assert resp.status_code == 204
    return client, db_path


# =============================================================================
# A1 — Đầu vào bị sửa giữa chừng thì không lưu kết quả
# =============================================================================


def test_a1_outline_stale_input_rejects_save_and_resume_works(tmp_path: Path) -> None:
    db_path = tmp_path / "a1_outline.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện A1 Dàn ý")
        other_book = create_book(conn, "Sách khác")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        update_setting_profile(conn, book["id"], {"pov_character_id": lan["id"]})
        update_preset(conn, book["id"], {"plot_density": "slice_of_life"})

        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        save_chapter_content(conn, ch1["id"], "Lan gặp Minh ở quán trà ven đê buổi sáng.")
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)

        outline_json = json.dumps(_valid_outline_dict(lan["id"], minh["id"]), ensure_ascii=False)
        calls = 0

        def _mutating_handler(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                # Sửa dữ liệu nằm trong gói outline (hồ sơ nhân vật) trong lúc chờ AI
                c2 = open_database(db_path)
                try:
                    update_character(c2, lan["id"], {"core_json": {"identity": "Thợ may phố cũ vừa đổi giữa chừng"}})
                finally:
                    c2.close()
            elif calls == 2:
                # Lần Chạy tiếp: chỉ sửa sách khác (ngoài gói) -> vẫn lưu như thường
                c2 = open_database(db_path)
                try:
                    create_character(c2, other_book["id"], {"name": "Người sách khác", "tier": "support"})
                finally:
                    c2.close()
            return _make_stream_response(outline_json)

        transport = httpx.MockTransport(_mutating_handler)
        run1 = create_writing_run(
            conn,
            ch2["id"],
            "Lan hỏi Minh về bức thư",
            config=_TEST_AI_CONFIG,
            transport=transport,
            ignore_previous_resave=True,
        )
        assert calls == 1  # Không gọi lại AI
        assert run1["status"] == "error"
        assert run1["failed_status"] == "outlining"
        assert run1["error"] == STALE_INPUT_RUN_MESSAGE
        # Không lưu normalized_outline vào writing_step
        step_row = conn.execute(
            "SELECT gate_results_json FROM writing_step WHERE writing_run_id = ? AND role = 'outline' ORDER BY id DESC LIMIT 1",
            (run1["id"],),
        ).fetchone()
        assert step_row is not None
        gates = json.loads(step_row["gate_results_json"])
        assert not any(isinstance(g, dict) and "normalized_outline" in g for g in gates)

        # Chạy tiếp (và chỉ có thay đổi ngoài gói ở sách khác) -> lưu được bình thường
        run2 = resume_writing_run(conn, run1["id"], config=_TEST_AI_CONFIG, transport=transport)
        assert calls == 2
        assert run2["status"] == "awaiting_outline_approval"
    finally:
        conn.close()


def test_a1_brief_stale_input_rejects_and_out_of_packet_still_saves(tmp_path: Path) -> None:
    db_path = tmp_path / "a1_brief.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện A1 Bản giao")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main", "core_json": {"identity": "Thợ may phố cũ"}})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        absent = create_character(conn, book["id"], {"name": "Hùng", "tier": "support", "core_json": {"identity": "Người vắng mặt"}})
        update_setting_profile(conn, book["id"], {"pov_character_id": lan["id"]})
        update_preset(conn, book["id"], {"plot_density": "slice_of_life", "brief_enabled": True, "auto_refine": False})

        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        outline = _valid_outline_dict(lan["id"], minh["id"])
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) VALUES (?, ?, '2026-12-15T10:00:00Z', '2026-12-15T10:00:00Z')",
            (ch1["id"], json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()

        brief_json = json.dumps(_valid_brief_dict(lan["id"], minh["id"]), ensure_ascii=False)
        calls = 0

        def _handler_mutate_in_packet(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            c2 = open_database(db_path)
            try:
                update_character(c2, lan["id"], {"core_json": {"identity": "Chủ hiệu thuốc mới đổi"}})
            finally:
                c2.close()
            return _make_stream_response(brief_json)

        with pytest.raises(ValueError, match="Dữ liệu dùng cho bước này đã đổi"):
            run_brief(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=httpx.MockTransport(_handler_mutate_in_packet))
        assert calls == 1
        plan_row = conn.execute("SELECT brief_json FROM chapter_plan WHERE chapter_id = ?", (ch1["id"],)).fetchone()
        assert plan_row["brief_json"] is None

        # Ca âm: sửa nhân vật KHÔNG có mặt trong dàn ý -> vẫn lưu như thường
        def _handler_mutate_outside(_request: httpx.Request) -> httpx.Response:
            c2 = open_database(db_path)
            try:
                update_character(c2, absent["id"], {"core_json": {"identity": "Đổi người ngoài cảnh"}})
            finally:
                c2.close()
            return _make_stream_response(brief_json)

        saved_brief = run_brief(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=httpx.MockTransport(_handler_mutate_outside))
        assert isinstance(saved_brief, dict)
        plan_row2 = conn.execute("SELECT brief_json FROM chapter_plan WHERE chapter_id = ?", (ch1["id"],)).fetchone()
        assert plan_row2["brief_json"] is not None
    finally:
        conn.close()


def test_a1_refine_chapter_and_patch_stale_input_409_and_out_of_packet(tmp_path: Path) -> None:
    draft_text = (
        "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên sân gạch cũ.\n\n"
        "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ.\n\n"
        "Hai người im lặng nghe tiếng gió thổi qua rặng tre ngoài ngõ trước khi Lan lên tiếng hỏi."
    )
    refined_text = (
        "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên mặt sân gạch cũ.\n\n"
        "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ.\n\n"
        "Hai người im lặng nghe tiếng gió thổi qua rặng tre ngoài ngõ trước khi Lan lên tiếng hỏi."
    )
    patch_json = json.dumps(
        {
            "patches": [
                {
                    "para": 1,
                    "find": "trên sân gạch cũ.",
                    "replace": "trên mặt sân gạch cũ.",
                    "fixes": ["so-tay"],
                    "why": "Cụ thể hơn.",
                }
            ],
            "no_change": [],
            "notes": [],
        },
        ensure_ascii=False,
    )

    state = {"mode": "mutate_version", "calls": 0, "chapter_id": 0, "other_book_id": 0, "db_path": None}

    def _handler(_request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        c2 = open_database(state["db_path"])
        try:
            if state["mode"] == "mutate_version":
                save_chapter_content(c2, state["chapter_id"], draft_text + "\n\nTác giả vừa gõ thêm dòng mới.")
            elif state["mode"] == "mutate_other_book":
                create_character(c2, state["other_book_id"], {"name": "Người sách khác", "tier": "support"})
        finally:
            c2.close()
        if state["mode"] == "patch_mutate":
            c3 = open_database(state["db_path"])
            try:
                save_chapter_content(c3, state["chapter_id"], draft_text + "\n\nTác giả vừa sửa tay lúc vá.")
            finally:
                c3.close()
            return _make_stream_response(patch_json)
        return _make_stream_response(refined_text)

    client, db_path = _make_authed_client(tmp_path, "a1_refine.db", transport=httpx.MockTransport(_handler))
    state["db_path"] = db_path
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện A1 Refine")
        other_book = create_book(conn, "Sách khác")
        state["other_book_id"] = other_book["id"]
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        ch = create_chapter(conn, book["id"], "Chương 1", number=1)
        state["chapter_id"] = ch["id"]
        save_chapter_content(conn, ch["id"], draft_text)
        before_vers = len(list_chapter_versions(conn, ch["id"]))

        # 1. Chế độ chapter: tác giả lưu tay giữa chừng -> 409 đúng câu chốt, không lưu phiên bản ai_refine
        resp1 = client.post(f"/api/chapters/{ch['id']}/refine")
        assert resp1.status_code == 409
        assert resp1.json()["detail"] == STALE_INPUT_REFINE_MESSAGE
        assert state["calls"] == 1
        vers_after1 = list_chapter_versions(conn, ch["id"])
        assert len(vers_after1) == before_vers + 1  # Chỉ có bản manual tác giả vừa lưu
        assert vers_after1[-1]["source"] == "manual"

        # 2. Chế độ patch: tác giả lưu tay giữa chừng -> 409 đúng câu chốt, không lưu bản ai_patch
        update_preset(conn, book["id"], {"refine_unit": "patch"})
        save_chapter_content(conn, ch["id"], draft_text)
        before_patch_vers = len(list_chapter_versions(conn, ch["id"]))
        state["mode"] = "patch_mutate"
        state["calls"] = 0
        resp2 = client.post(f"/api/chapters/{ch['id']}/refine")
        assert resp2.status_code == 409
        assert resp2.json()["detail"] == STALE_INPUT_REFINE_MESSAGE
        assert state["calls"] == 1
        vers_after2 = list_chapter_versions(conn, ch["id"])
        assert len(vers_after2) == before_patch_vers + 1
        assert vers_after2[-1]["source"] == "manual"

        # 3. Ca âm: chỉ đổi sách khác (ngoài gói) -> lưu được bình thường
        update_preset(conn, book["id"], {"refine_unit": "chapter"})
        save_chapter_content(conn, ch["id"], draft_text)
        state["mode"] = "mutate_other_book"
        resp3 = client.post(f"/api/chapters/{ch['id']}/refine")
        assert resp3.status_code == 200
        assert resp3.json()["refined"] is True
    finally:
        conn.close()


def test_a1_refine_packet_hash_change_without_new_version_409(tmp_path: Path) -> None:
    """Điểm 3(a): đổi dữ liệu nằm trong gói refine (style_note) mà KHÔNG lưu phiên bản chương mới -> 409 câu chốt."""
    draft_text = (
        "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên sân gạch cũ.\n\n"
        "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ.\n\n"
        "Hai người im lặng nghe tiếng gió thổi qua rặng tre ngoài ngõ trước khi Lan lên tiếng hỏi."
    )
    refined_text = (
        "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên mặt sân gạch cũ.\n\n"
        "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ.\n\n"
        "Hai người im lặng nghe tiếng gió thổi qua rặng tre ngoài ngõ trước khi Lan lên tiếng hỏi."
    )
    patch_json = json.dumps(
        {
            "patches": [
                {
                    "para": 1,
                    "find": "trên sân gạch cũ.",
                    "replace": "trên mặt sân gạch cũ.",
                    "fixes": ["so-tay"],
                    "why": "Cụ thể hơn.",
                }
            ],
            "no_change": [],
            "notes": [],
        },
        ensure_ascii=False,
    )

    state: dict[str, Any] = {"mode": "chapter", "calls": 0, "book_id": 0, "db_path": None}

    def _handler(_request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        c2 = open_database(state["db_path"])
        try:
            # Đổi style_note (nằm trong gói refine), KHÔNG tạo phiên bản chương mới
            update_preset(
                c2,
                state["book_id"],
                {"style_note": f"Ghi chú giọng văn đổi lúc chờ AI lần {state['calls']}."},
            )
        finally:
            c2.close()
        return _make_stream_response(patch_json if state["mode"] == "patch" else refined_text)

    client, db_path = _make_authed_client(
        tmp_path, "a1_refine_packet_hash.db", transport=httpx.MockTransport(_handler)
    )
    state["db_path"] = db_path
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện A1 Băm Gói Refine")
        state["book_id"] = book["id"]
        update_preset(conn, book["id"], {"style_note": "Ghi chú ban đầu."})
        ch = create_chapter(conn, book["id"], "Chương 1", number=1)
        base_ver = save_chapter_content(conn, ch["id"], draft_text)
        vers_before = len(list_chapter_versions(conn, ch["id"]))

        # 1. Chế độ chapter
        resp_ch = client.post(f"/api/chapters/{ch['id']}/refine")
        assert resp_ch.status_code == 409
        assert resp_ch.json()["detail"] == STALE_INPUT_REFINE_MESSAGE
        assert state["calls"] == 1
        assert get_chapter(conn, ch["id"])["current_chapter_version_id"] == base_ver["id"]
        assert len(list_chapter_versions(conn, ch["id"])) == vers_before

        # 2. Chế độ patch
        update_preset(conn, book["id"], {"refine_unit": "patch"})
        state["mode"] = "patch"
        state["calls"] = 0
        resp_patch = client.post(f"/api/chapters/{ch['id']}/refine")
        assert resp_patch.status_code == 409
        assert resp_patch.json()["detail"] == STALE_INPUT_REFINE_MESSAGE
        assert state["calls"] == 1
        assert get_chapter(conn, ch["id"])["current_chapter_version_id"] == base_ver["id"]
        assert len(list_chapter_versions(conn, ch["id"])) == vers_before
    finally:
        conn.close()


def test_a1_brief_and_refine_stale_input_in_writing_run_and_resume(tmp_path: Path) -> None:
    """Điểm 3(b): brief và refine chạy trong lượt viết gặp đổi đầu vào -> lỗi câu chốt rồi Chạy tiếp thành công."""
    db_path = tmp_path / "a1_run_brief_refine.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện A1 Lượt Viết")
        lan = create_character(
            conn, book["id"], {"name": "Lan", "tier": "main", "core_json": {"identity": "Thợ may phố cũ"}}
        )
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        update_setting_profile(conn, book["id"], {"pov_character_id": lan["id"]})

        outline_obj = _valid_outline_dict(lan["id"], minh["id"])
        outline_json = json.dumps(outline_obj, ensure_ascii=False)
        brief_json = json.dumps(_valid_brief_dict(lan["id"], minh["id"]), ensure_ascii=False)
        draft_text = (
            "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên sân gạch cũ.\n\n"
            "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ.\n\n"
            "Hai người im lặng nghe tiếng gió thổi qua rặng tre ngoài ngõ trước khi Lan lên tiếng hỏi."
        )
        refined_text = (
            "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên mặt sân gạch cũ.\n\n"
            "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ.\n\n"
            "Hai người im lặng nghe tiếng gió thổi qua rặng tre ngoài ngõ trước khi Lan lên tiếng hỏi."
        )
        summary_json = json.dumps(
            {
                "scenes": [
                    {
                        "scene_index": 1,
                        "location": "Hiên nhà",
                        "time_of_day": "morning",
                        "time_expr": {"text": "Sáng hôm đó", "anchor": "previous_chapter", "offset_days": 0, "certainty": "exact"},
                        "present": [
                            {"character": f"C-{lan['id']}", "mode": "active"},
                            {"character": f"C-{minh['id']}", "mode": "active"},
                        ],
                        "summary": "Lan và Minh gặp nhau dưới hiên nhà trời mưa.",
                    }
                ],
                "events": [
                    {
                        "scene_index": 1,
                        "content": "Minh bước vào cổng khép ô vải đặt xuống thềm gỗ.",
                        "participants": [f"C-{lan['id']}", f"C-{minh['id']}"],
                        "hidden_witnesses": [],
                        "kind": "action",
                        "quote": "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ.",
                    }
                ],
                "chapter_summary": "Lan gặp Minh dưới hiên nhà lúc trời mưa.",
                "one_line": "Minh đến gặp Lan trong buổi sáng mưa.",
                "new_names": [],
                "ends_at": {"location": "Hiên nhà", "hanging": ""},
                "speakers": [],
                "character_traces": [],
                "hard_facts": [],
            },
            ensure_ascii=False,
        )
        update_state_json = json.dumps(
            {
                "review": "Không có thay đổi sổ đáng kể.",
                "state_changes": [],
                "relation_changes": [],
                "bond_proposals": [],
                "goal_changes": [],
                "knowledge": [],
                "thread_updates": [],
                "debt_updates": [],
                "new_debts": [],
                "address_used": [],
                "core_change_proposals": [],
            },
            ensure_ascii=False,
        )

        # --- Phần 1: vai brief trong writing_run ---
        update_preset(
            conn,
            book["id"],
            {"plot_density": "slice_of_life", "brief_enabled": True, "auto_refine": False},
        )
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        brief_seq: list[tuple[str, bool]] = [
            (outline_json, False),
            (brief_json, True),   # Lần brief 1: đổi thẻ Lan giữa chừng -> lỗi câu chốt
            (brief_json, False),  # Lần Chạy tiếp: brief thành công
            (draft_text, False),
            (summary_json, False),
            (update_state_json, False),
        ]
        brief_idx = {"i": 0}

        def _brief_run_handler(_request: httpx.Request) -> httpx.Response:
            idx = brief_idx["i"]
            brief_idx["i"] += 1
            reply_text, should_mutate = brief_seq[idx]
            if should_mutate:
                c2 = open_database(db_path)
                try:
                    update_character(c2, lan["id"], {"core_json": {"identity": "Chủ tiệm vải đổi giữa chừng"}})
                finally:
                    c2.close()
            return _make_stream_response(reply_text)

        t_brief = httpx.MockTransport(_brief_run_handler)
        run_b1 = create_writing_run(
            conn, ch1["id"], "Viết chương 1", config=_TEST_AI_CONFIG, transport=t_brief, ignore_previous_resave=True
        )
        assert run_b1["status"] == "awaiting_outline_approval"

        run_b_err = approve_outline(
            conn, run_b1["id"], outline_obj, config=_TEST_AI_CONFIG, transport=t_brief
        )
        assert brief_idx["i"] == 2  # Không gọi lại AI sau lỗi stale
        assert run_b_err["status"] == "error"
        assert run_b_err["failed_status"] == "briefing"
        assert run_b_err["error"] == STALE_INPUT_RUN_MESSAGE
        plan_b = conn.execute("SELECT brief_json FROM chapter_plan WHERE chapter_id = ?", (ch1["id"],)).fetchone()
        assert plan_b["brief_json"] is None

        run_b_done = resume_writing_run(
            conn, run_b1["id"], config=_TEST_AI_CONFIG, transport=t_brief
        )
        assert run_b_done["status"] == "done"
        plan_b2 = conn.execute("SELECT brief_json FROM chapter_plan WHERE chapter_id = ?", (ch1["id"],)).fetchone()
        assert plan_b2["brief_json"] is not None

        # --- Phần 2: vai refine trong writing_run ---
        update_preset(
            conn,
            book["id"],
            {
                "plot_density": "slice_of_life",
                "brief_enabled": False,
                "auto_refine": True,
                "refine_unit": "chapter",
                "style_note": "Ghi chú ban đầu cho refine trong lượt viết.",
            },
        )
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        refine_seq: list[tuple[str, bool]] = [
            (outline_json, False),
            (draft_text, False),
            (refined_text, True),   # Lần refine 1: đổi style_note giữa chừng -> lỗi câu chốt
            (refined_text, False),  # Lần Chạy tiếp: refine thành công
            (summary_json, False),
            (update_state_json, False),
        ]
        refine_idx = {"i": 0}

        def _refine_run_handler(_request: httpx.Request) -> httpx.Response:
            idx = refine_idx["i"]
            refine_idx["i"] += 1
            reply_text, should_mutate = refine_seq[idx]
            if should_mutate:
                c2 = open_database(db_path)
                try:
                    update_preset(
                        c2, book["id"], {"style_note": "Ghi chú đổi giữa chừng trong lúc refine chạy."}
                    )
                finally:
                    c2.close()
            return _make_stream_response(reply_text)

        t_ref = httpx.MockTransport(_refine_run_handler)
        run_r1 = create_writing_run(
            conn, ch2["id"], "Viết chương 2", config=_TEST_AI_CONFIG, transport=t_ref, ignore_previous_resave=True
        )
        assert run_r1["status"] == "awaiting_outline_approval"

        run_r_err = approve_outline(
            conn, run_r1["id"], outline_obj, config=_TEST_AI_CONFIG, transport=t_ref
        )
        assert refine_idx["i"] == 3  # outline + draft + 1 lần refine (không retry)
        assert run_r_err["status"] == "error"
        assert run_r_err["failed_status"] == "refining"
        assert run_r_err["error"] == STALE_INPUT_RUN_MESSAGE
        vers_err = list_chapter_versions(conn, ch2["id"])
        assert [v["source"] for v in vers_err] == ["ai_draft"]

        run_r_done = resume_writing_run(
            conn, run_r1["id"], config=_TEST_AI_CONFIG, transport=t_ref
        )
        assert run_r_done["status"] == "done"
        vers_done = list_chapter_versions(conn, ch2["id"])
        assert [v["source"] for v in vers_done] == ["ai_draft", "ai_refine"]
    finally:
        conn.close()


# =============================================================================
# A2 — Không lưu chữ có ký tự hỏng mã hóa U+FFFD
# =============================================================================


def test_a2_reject_ufffd_on_manual_restore_draft_and_refine(tmp_path: Path) -> None:
    draft_good = (
        "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên sân gạch cũ.\n\n"
        "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ."
    )
    bad_refine_text = (
        "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên sân gạch \ufffd.\n\n"
        "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ."
    )

    ai_calls = 0

    def _bad_refine_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal ai_calls
        ai_calls += 1
        return _make_stream_response(bad_refine_text)

    client, db_path = _make_authed_client(tmp_path, "a2.db", transport=httpx.MockTransport(_bad_refine_handler))
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện A2")
        ch = create_chapter(conn, book["id"], "Chương 1", number=1)

        # 1. Lưu tay chữ có U+FFFD -> 400 đúng câu chốt, không tạo phiên bản
        resp_bad = client.post(
            f"/api/chapters/{ch['id']}/chapter_versions",
            json={"content": "Một câu có ký tự lỗi \ufffd ở giữa."},
        )
        assert resp_bad.status_code == 400
        assert resp_bad.json()["detail"] == ENCODING_CORRUPTION_MESSAGE
        assert list_chapter_versions(conn, ch["id"]) == []

        # 2. Chữ thường -> lưu được 201
        resp_ok = client.post(
            f"/api/chapters/{ch['id']}/chapter_versions",
            json={"content": draft_good},
        )
        assert resp_ok.status_code == 201
        assert len(list_chapter_versions(conn, ch["id"])) == 1

        # 3. Khôi phục phiên bản hỏng có U+FFFD (chèn thẳng vào DB) -> 400 đúng câu chốt
        cur = conn.execute(
            "INSERT INTO chapter_version (chapter_id, content, sha256, source, created_at) "
            "VALUES (?, ?, 'deadbeef', 'manual', '2026-12-15T10:00:00Z')",
            (ch["id"], "Bản cũ bị hỏng \ufffd."),
        )
        bad_ver_id = int(cur.lastrowid)
        conn.commit()
        resp_restore = client.post(f"/api/chapters/{ch['id']}/chapter_versions/{bad_ver_id}/restore")
        assert resp_restore.status_code == 400
        assert resp_restore.json()["detail"] == ENCODING_CORRUPTION_MESSAGE

        # 4. Bước AI refine trả chữ có U+FFFD -> không lưu phiên bản mới, dùng đúng 1 lần gọi lại sẵn có
        vers_before_refine = len(list_chapter_versions(conn, ch["id"]))
        resp_ref = client.post(f"/api/chapters/{ch['id']}/refine")
        assert resp_ref.status_code == 200
        assert resp_ref.json()["refined"] is False
        assert ai_calls == 2
        assert len(list_chapter_versions(conn, ch["id"])) == vers_before_refine

        # 5. Bước AI draft trả chữ có U+FFFD -> dừng ở lỗi, không lưu phiên bản mới
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        update_setting_profile(conn, book["id"], {"pov_character_id": lan["id"]})
        update_preset(conn, book["id"], {"plot_density": "slice_of_life", "brief_enabled": False, "auto_refine": False})
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        outline_str = json.dumps(_valid_outline_dict(lan["id"], minh["id"]), ensure_ascii=False)
        draft_calls = {"n": 0}

        def _draft_handler(_request: httpx.Request) -> httpx.Response:
            draft_calls["n"] += 1
            if draft_calls["n"] == 1:
                return _make_stream_response(outline_str)
            return _make_stream_response("Đoạn văn AI viết bị hỏng mã \ufffd.")

        t_draft = httpx.MockTransport(_draft_handler)
        run = create_writing_run(
            conn,
            ch2["id"],
            "Viết chương 2",
            config=_TEST_AI_CONFIG,
            transport=t_draft,
            ignore_previous_resave=True,
        )
        assert run["status"] == "awaiting_outline_approval"
        run_after = approve_outline(
            conn,
            run["id"],
            _valid_outline_dict(lan["id"], minh["id"]),
            config=_TEST_AI_CONFIG,
            transport=t_draft,
        )
        assert run_after["status"] == "error"
        assert run_after["failed_status"] == "drafting"
        assert run_after["error"] == ENCODING_CORRUPTION_MESSAGE
        assert list_chapter_versions(conn, ch2["id"]) == []
    finally:
        conn.close()


def test_a2_reject_ufffd_in_refine_patch(tmp_path: Path) -> None:
    """Điểm 6: bản vá có replace chứa U+FFFD -> không tạo phiên bản, gate_results_json có lỗi 'encoding'."""
    draft_good = (
        "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên sân gạch cũ.\n\n"
        "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ.\n\n"
        "Hai người im lặng nghe tiếng gió thổi qua rặng tre ngoài ngõ trước khi Lan lên tiếng hỏi."
    )
    bad_patch_json = json.dumps(
        {
            "patches": [
                {
                    "para": 1,
                    "find": "trên sân gạch cũ.",
                    "replace": "trên sân gạch \ufffd.",
                    "fixes": ["so-tay"],
                    "why": "Thử ký tự hỏng mã hóa.",
                }
            ],
            "no_change": [],
            "notes": [],
        },
        ensure_ascii=False,
    )
    ai_calls = {"n": 0}

    def _bad_patch_handler(_request: httpx.Request) -> httpx.Response:
        ai_calls["n"] += 1
        return _make_stream_response(bad_patch_json)

    client, db_path = _make_authed_client(
        tmp_path, "a2_patch.db", transport=httpx.MockTransport(_bad_patch_handler)
    )
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện A2 Bản Vá")
        update_preset(conn, book["id"], {"refine_unit": "patch"})
        ch = create_chapter(conn, book["id"], "Chương 1", number=1)
        save_chapter_content(conn, ch["id"], draft_good)
        vers_before = list_chapter_versions(conn, ch["id"])

        resp = client.post(f"/api/chapters/{ch['id']}/refine")
        assert resp.status_code == 200
        assert resp.json()["refined"] is False
        assert ai_calls["n"] == 2
        assert len(list_chapter_versions(conn, ch["id"])) == len(vers_before)

        steps = conn.execute(
            "SELECT gate_results_json FROM writing_step WHERE chapter_id = ? AND role = 'refine' ORDER BY id ASC",
            (ch["id"],),
        ).fetchall()
        assert len(steps) == 2
        for st in steps:
            gates = json.loads(st["gate_results_json"])
            assert any(
                err.get("code") == "encoding"
                for g in gates
                for err in (g.get("errors") or [])
            )
    finally:
        conn.close()


# =============================================================================
# A3 — Chống bấm đúp các nút chạy AI (máy + kiểm tĩnh JS)
# =============================================================================


def test_a3_double_click_lock_refine_and_create_run_and_parallel_chapters(tmp_path: Path) -> None:
    draft_text = (
        "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên sân gạch cũ.\n\n"
        "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ."
    )
    refined_text = (
        "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên mặt sân gạch cũ.\n\n"
        "Minh bước qua cổng, khép chiếc ô vải lại rồi đặt gọn bên thềm gỗ."
    )
    entered = threading.Event()
    release = threading.Event()
    calls_lock = threading.Lock()
    refine_calls = 0

    def _slow_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal refine_calls
        with calls_lock:
            refine_calls += 1
        entered.set()
        release.wait(timeout=5.0)
        return _make_stream_response(refined_text)

    client, db_path = _make_authed_client(tmp_path, "a3_refine.db", transport=httpx.MockTransport(_slow_handler))
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện A3")
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        save_chapter_content(conn, ch1["id"], draft_text)
        save_chapter_content(conn, ch2["id"], draft_text)

        # 1. Hai yêu cầu Sửa văn đến cùng lúc trên cùng chương
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(client.post, f"/api/chapters/{ch1['id']}/refine")
            assert entered.wait(timeout=5.0)
            f2 = pool.submit(client.post, f"/api/chapters/{ch1['id']}/refine")
            r2 = f2.result(timeout=5.0)
            release.set()
            r1 = f1.result(timeout=5.0)

        assert r1.status_code == 200
        assert r2.status_code == 409
        assert r2.json()["detail"] == ACTION_BUSY_MESSAGE
        assert refine_calls == 1

        # 2. Sau khi yêu cầu đầu xong, bấm lại chạy được
        r3 = client.post(f"/api/chapters/{ch1['id']}/refine")
        assert r3.status_code == 200
        assert refine_calls == 2

        # 3. Hai chương khác nhau chạy cùng lúc không chặn nhau
        entered.clear()
        release.clear()
        two_started = threading.Barrier(2, timeout=5.0)

        def _parallel_handler(_request: httpx.Request) -> httpx.Response:
            two_started.wait()
            return _make_stream_response(refined_text)

        client.app.state.ai_transport = httpx.MockTransport(_parallel_handler)
        with ThreadPoolExecutor(max_workers=2) as pool:
            fa = pool.submit(client.post, f"/api/chapters/{ch1['id']}/refine")
            fb = pool.submit(client.post, f"/api/chapters/{ch2['id']}/refine")
            ra = fa.result(timeout=5.0)
            rb = fb.result(timeout=5.0)
        assert ra.status_code == 200
        assert rb.status_code == 200
    finally:
        conn.close()


def test_a3_double_click_lock_create_writing_run_and_js_static(tmp_path: Path) -> None:
    entered = threading.Event()
    release = threading.Event()
    run_calls = 0

    lan_holder: dict[str, int] = {}

    def _slow_outline(_request: httpx.Request) -> httpx.Response:
        nonlocal run_calls
        run_calls += 1
        entered.set()
        release.wait(timeout=5.0)
        return _make_stream_response(
            json.dumps(_valid_outline_dict(lan_holder["lan"], lan_holder["minh"]), ensure_ascii=False)
        )

    client, db_path = _make_authed_client(tmp_path, "a3_run.db", transport=httpx.MockTransport(_slow_outline))
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện A3 Run")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        lan_holder["lan"] = lan["id"]
        lan_holder["minh"] = minh["id"]
        update_setting_profile(conn, book["id"], {"pov_character_id": lan["id"]})
        update_preset(conn, book["id"], {"plot_density": "slice_of_life"})
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(
                client.post,
                "/api/writing_runs",
                json={"chapter_id": ch1["id"], "direction": "Mở đầu"},
            )
            assert entered.wait(timeout=5.0)
            f2 = pool.submit(
                client.post,
                "/api/writing_runs",
                json={"chapter_id": ch1["id"], "direction": "Mở đầu"},
            )
            r2 = f2.result(timeout=5.0)
            release.set()
            r1 = f1.result(timeout=5.0)

        assert r1.status_code == 200
        assert r2.status_code == 409
        assert r2.json()["detail"] == ACTION_BUSY_MESSAGE
        assert run_calls == 1
        total_runs = conn.execute("SELECT COUNT(*) FROM writing_run WHERE chapter_id = ?", (ch1["id"],)).fetchone()[0]
        assert total_runs == 1
    finally:
        conn.close()

    # Kiểm tĩnh JS các nút chạy AI mờ đi khi bấm và mở lại khi xong/lỗi
    repo_root = Path(__file__).resolve().parent.parent
    wr_js = (repo_root / "web" / "js" / "writing_runs.js").read_text(encoding="utf-8")
    assert "stopBtn.disabled = true;" in wr_js
    assert "resumeBtn.disabled = true;" in wr_js
    assert "fbBtn.disabled = true;" in wr_js
    or_js = (repo_root / "web" / "js" / "outline_review.js").read_text(encoding="utf-8")
    assert "submitBtn.disabled = true;" in or_js
    assert "approveBtn.disabled = true;" in or_js
    assert "approveBtn.disabled = false;" in or_js
    pu_js = (repo_root / "web" / "js" / "plot_units.js").read_text(encoding="utf-8")
    # Hai nút AI chia chặng và Gộp khóa, mở ở một chỗ; bấm thật ở test_ui_plot_ai_8c9.py.
    assert "btn.disabled = running;" in pu_js
    assert 'markRunning(consBtn, "consUnit"' in pu_js
    assert 'markRunning(aiBtn, "aiUnit"' in pu_js


# =============================================================================
# A4 — Không sửa nhân vật khi lượt viết đang chạy
# =============================================================================


def test_a4_character_locked_during_ai_running_steps_only(tmp_path: Path) -> None:
    expected_msg = (
        "Đang có lượt viết chạy, nên chưa sửa được nhân vật. "
        "Đợi lượt viết xong hoặc bấm Dừng rồi sửa."
    )
    client, db_path = _make_authed_client(tmp_path, "a4.db")
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện A4")
        ch = create_chapter(conn, book["id"], "Chương 1", number=1)
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        goal = create_character_goal(conn, lan["id"], {"content": "Tìm sổ"})
        sr = create_state_row(conn, book["id"], {"subject_character_id": lan["id"], "attr_key": "location", "value": "Nhà"})

        # Chưa có lượt viết -> sửa được
        assert client.put(f"/api/characters/{lan['id']}", json={"name": "Lan", "notes": "Ghi chú 1"}).status_code == 200

        # Tạo lượt viết đang ở bước drafting -> chặn mọi đường sửa nhân vật đã có, KHÔNG chặn thêm người mới
        cur = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, '', 'drafting', NULL, '', '2026-12-15T10:00:00Z')",
            (ch["id"],),
        )
        writing_run_id = int(cur.lastrowid)
        conn.commit()

        for method, url, payload in [
            ("PUT", f"/api/characters/{lan['id']}", {"name": "Lan đổi"}),
            ("DELETE", f"/api/characters/{lan['id']}", None),
            ("POST", f"/api/characters/{lan['id']}/undelete", None),
            ("POST", f"/api/characters/{lan['id']}/purge", None),
            ("POST", f"/api/characters/{minh['id']}/merge", {"into_character_id": lan["id"]}),
            ("POST", f"/api/characters/{lan['id']}/card_suggest", {}),
            ("POST", f"/api/characters/{lan['id']}/card_suggest/accept_routed", {"items": []}),
            ("POST", f"/api/characters/{lan['id']}/core_undo", None),
            ("POST", f"/api/characters/{lan['id']}/character_goals", {"content": "Mục tiêu mới"}),
            ("PUT", f"/api/character_goals/{goal['id']}", {"status": "achieved"}),
            ("PUT", f"/api/state_rows/{sr['id']}", {"pinned": 1}),
            ("POST", f"/api/books/{book['id']}/character_pairs", {"first_character_id": lan["id"], "second_character_id": minh["id"], "shared_history": "Quen nhau"}),
        ]:
            resp = client.request(method, url, json=payload) if payload is not None else client.request(method, url)
            assert resp.status_code == 409, f"{method} {url} trả {resp.status_code}"
            assert resp.json()["detail"] == expected_msg

        # Thêm người mới KHÔNG bị chặn
        resp_new = client.post(f"/api/books/{book['id']}/characters", json={"name": "Người Mới", "tier": "support"})
        assert resp_new.status_code == 201

        # Lượt viết chuyển sang awaiting_outline_approval -> sửa nhân vật được!
        conn.execute("UPDATE writing_run SET status = 'awaiting_outline_approval' WHERE id = ?", (writing_run_id,))
        conn.commit()
        assert client.put(f"/api/characters/{lan['id']}", json={"name": "Lan", "notes": "Sửa lúc chờ duyệt"}).status_code == 200
    finally:
        conn.close()


def test_a4_proposal_accept_locked_only_for_character_edits_during_ai_run(tmp_path: Path) -> None:
    """Điểm 1: nhận đề xuất sửa nhân vật/thẻ đôi/gộp người bị 409 khi lượt viết chạy AI; thêm người mới và đề xuất khác vẫn được."""
    expected_msg = (
        "Đang có lượt viết chạy, nên chưa sửa được nhân vật. "
        "Đợi lượt viết xong hoặc bấm Dừng rồi sửa."
    )
    client, db_path = _make_authed_client(tmp_path, "a4_proposals.db")
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Truyện A4 Đề Xuất")
        ch = create_chapter(conn, book["id"], "Chương 1", number=1)
        ver = save_chapter_content(conn, ch["id"], "Lan gặp Minh ngoài cổng làng vào buổi sáng.")
        lan = create_character(
            conn, book["id"], {"name": "Lan", "tier": "main", "core_json": {"identity": "Thợ may"}}
        )
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        new_char_merge = create_character(conn, book["id"], {"name": "Lan Nhỏ", "tier": "extra"})
        new_char_keep = create_character(conn, book["id"], {"name": "An", "tier": "extra"})

        def _insert_proposal(kind: str, char_id: int | None, payload: dict[str, Any]) -> int:
            cur = conn.execute(
                "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'pending', '2026-12-15T10:00:00Z')",
                (book["id"], ver["id"], kind, char_id, json.dumps(payload, ensure_ascii=False)),
            )
            return int(cur.lastrowid)

        p_core_change = _insert_proposal(
            "core_change",
            lan["id"],
            {"field": "identity", "from": "Thợ may", "to": "Thợ thêu", "reason": "Đổi nghề"},
        )
        p_core_draft = _insert_proposal(
            "core_draft",
            lan["id"],
            {"fields": {"identity": "Thợ thêu phố cổ"}},
        )
        p_bond_new = _insert_proposal(
            "bond_new",
            lan["id"],
            {
                "first_character_id": lan["id"],
                "second_character_id": minh["id"],
                "shared_history": "Cùng lớn lên ở xóm cũ.",
                "a_to_b": {"bond_role": "bạn cũ", "note": "Tin cậy"},
                "b_to_a": {"bond_role": "bạn cũ", "note": "Quý mến"},
            },
        )
        p_char_merge = _insert_proposal(
            "character_new",
            new_char_merge["id"],
            {"name": "Lan Nhỏ", "note": "Nghi trùng Lan"},
        )
        p_char_keep = _insert_proposal(
            "character_new",
            new_char_keep["id"],
            {"name": "An", "note": "Người mới xuất hiện"},
        )
        p_addr_new = _insert_proposal(
            "address_new",
            lan["id"],
            {
                "listener_character_id": minh["id"],
                "self_term": "tôi",
                "listener_term": "anh",
                "context": "Nói chuyện thường ngày",
            },
        )

        cur_run = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, '', 'drafting', NULL, '', '2026-12-15T10:00:00Z')",
            (ch["id"],),
        )
        writing_run_id = int(cur_run.lastrowid)
        conn.commit()

        # Lượt ở drafting -> 4 loại sửa người đã có / thẻ đôi / gộp đều 409 câu chốt và không đổi gì
        for pid, body in [
            (p_core_change, {"value": "Thợ thêu"}),
            (p_core_draft, {"fields": {"identity": "Thợ thêu phố cổ"}}),
            (p_bond_new, {"shared_history": "Cùng lớn lên ở xóm cũ."}),
            (p_char_merge, {"merge_into_character_id": lan["id"]}),
        ]:
            resp = client.post(f"/api/proposals/{pid}/accept", json=body)
            assert resp.status_code == 409, f"proposal {pid} trả {resp.status_code}"
            assert resp.json()["detail"] == expected_msg

        lan_after_blocked = conn.execute(
            "SELECT core_json FROM character WHERE id = ?", (lan["id"],)
        ).fetchone()
        assert json.loads(lan_after_blocked["core_json"])["identity"] == "Thợ may"
        assert list_character_pairs(conn, book["id"]) == []

        # Nhận character_new là thêm người mới thật (không gộp) -> KHÔNG chặn
        resp_keep = client.post(f"/api/proposals/{p_char_keep}/accept", json={})
        assert resp_keep.status_code == 200

        # Các loại đề xuất khác (address_new) -> giữ như cũ, KHÔNG chặn
        resp_addr = client.post(
            f"/api/proposals/{p_addr_new}/accept",
            json={"self_term": "tôi", "listener_term": "anh"},
        )
        assert resp_addr.status_code == 200

        # Chuyển lượt sang awaiting_outline_approval -> nhận core_change thành công và thẻ đổi
        conn.execute(
            "UPDATE writing_run SET status = 'awaiting_outline_approval' WHERE id = ?",
            (writing_run_id,),
        )
        conn.commit()
        resp_ok = client.post(f"/api/proposals/{p_core_change}/accept", json={"value": "Thợ thêu"})
        assert resp_ok.status_code == 200
        lan_after_ok = conn.execute(
            "SELECT core_json FROM character WHERE id = ?", (lan["id"],)
        ).fetchone()
        assert json.loads(lan_after_ok["core_json"])["identity"] == "Thợ thêu"
    finally:
        conn.close()


# =============================================================================
# A5 — AI không đổi hay đóng hàng do tác giả tự ghi
# =============================================================================


def test_a5_ai_never_overwrites_or_closes_author_rows(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "a5.db")
    try:
        book = create_book(conn, "Truyện A5")
        book_id = book["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main", "core_json": {"identity": "Lõi tác giả"}})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})
        update_setting_profile(conn, book_id, {"pov_character_id": lan["id"]})

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        text = (
            '— "Anh đi đâu vậy?" Lan hỏi Minh dưới hiên nhà.\n'
            "Minh rời quán trà ra bến đò và buông chiếc đèn dầu xuống.\n"
            "Lan và Minh nhìn nhau thật lâu rồi quyết định khép lại vụ điều tra.\n"
            "Minh mở chiếc rương gỗ cũ tìm thấy lá thư bí mật."
        )
        ver1 = save_chapter_content(conn, ch1["id"], text)

        # 1. Tạo hàng do tác giả ghi ở tất cả các bảng sổ
        sr_loc = create_state_row(conn, book_id, {"subject_character_id": minh["id"], "attr_key": "location", "value": "Quán trà tác giả", "source": "manual"})
        sr_poss = create_state_row(conn, book_id, {"subject_character_id": minh["id"], "attr_key": "possession", "value": "Đèn dầu tác giả", "source": "manual"})
        rel_author = create_relation(conn, book_id, {"from_character_id": lan["id"], "to_character_id": minh["id"], "bond_role": "Bạn cũ", "note": "Thái độ tác giả", "source": "manual"})
        pair_author = create_character_pair(conn, book_id, {"first_character_id": lan["id"], "second_character_id": minh["id"], "shared_history": "Chuyện chung tác giả"})
        goal_author = create_character_goal(conn, minh["id"], {"content": "Mục tiêu tác giả", "source": "manual"})
        sf = create_story_fact(conn, book_id, {"label": "Lá thư bí mật", "content": "Nội dung thư"})
        conn.execute("UPDATE story_fact SET reader_knows_from_chapter_number = 1 WHERE id = ?", (sf["id"],))
        conn.commit()
        set_character_knowledge(conn, sf["id"], lan["id"], {"status": "suspects", "how": "inferred"})
        pt_sub_author = create_plot_thread(conn, book_id, {"title": "Tuyến phụ tác giả", "level": "sub", "status": "planned"})
        pt_adv_author = create_plot_thread(conn, book_id, {"title": "Tuyến đang tiến tác giả", "level": "sub", "status": "planned"})
        debt_author = create_foreshadow(conn, book_id, {"label": "Rương gỗ cũ", "content": "Nợ tác giả", "status": "open"})
        addr_author = create_address_term(conn, book_id, {"speaker_character_id": lan["id"], "listener_character_id": minh["id"], "self_term": "tôi", "listener_term": "cậu", "source": "manual"})
        cal_author = create_calendar_mark(conn, book_id, {"story_day": 1, "label": "Ngày lễ tác giả"})
        ev_manual = create_story_event(conn, book_id, {"content": "Sự kiện tác giả tự ghi ngoài chương", "story_day": 1})
        set_dialogue_speaker(conn, ver1["id"], 1, lan["id"])  # source='manual'

        # 2. Chạy summarize -> không ghi đè dialogue_speaker (source='manual'), calendar_mark, story_event ngoài chương
        summary_payload = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Hiên nhà",
                    "time_of_day": "evening",
                    "time_expr": {"text": "", "anchor": "previous_scene", "offset_days": 0, "certainty": "unknown"},
                    "present": [
                        {"character": f"C-{lan['id']}", "mode": "active"},
                        {"character": f"C-{minh['id']}", "mode": "active"},
                    ],
                    "summary": "Lan hỏi Minh và Minh mở chiếc rương gỗ.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Minh mở rương gỗ tìm thấy lá thư bí mật trước mặt Lan.",
                    "participants": [f"C-{lan['id']}", f"C-{minh['id']}"],
                    "hidden_witnesses": [],
                    "kind": "reveal",
                    "quote": "Minh mở chiếc rương gỗ cũ tìm thấy lá thư bí mật.",
                }
            ],
            "chapter_summary": ("Lan và Minh nói chuyện dưới hiên nhà rồi cùng mở chiếc rương gỗ cũ tìm thấy lá thư bí mật trong buổi tối yên tĩnh. " * 4).strip(),
            "one_line": "Minh mở rương gỗ cũ trước mặt Lan.",
            "new_names": [],
            "ends_at": {"location": "Hiên nhà", "hanging": "Đang đọc thư."},
            "speakers": [{"dialogue_index": 1, "character": f"C-{minh['id']}"}],
            "character_traces": [],
            "hard_facts": [],
        }
        apply_summary(conn, ch1["id"], ver1["id"], summary_payload)
        sp_row = conn.execute(
            "SELECT character_id, source FROM dialogue_speaker WHERE chapter_version_id = ? AND dialogue_index = 1",
            (ver1["id"],),
        ).fetchone()
        assert int(sp_row["character_id"]) == lan["id"] and sp_row["source"] == "manual"
        assert conn.execute("SELECT label FROM calendar_mark WHERE id = ?", (cal_author["id"],)).fetchone()["label"] == "Ngày lễ tác giả"
        assert conn.execute("SELECT content FROM story_event WHERE id = ?", (ev_manual["id"],)).fetchone()["content"] == "Sự kiện tác giả tự ghi ngoài chương"

        # 3. Chạy update_state đòi sửa/đóng mọi hàng tác giả đã ghi
        us_payload = {
            "review": "Kiểm bảo vệ hàng tác giả.",
            "state_changes": [
                {"subject": f"C-{minh['id']}", "attr_key": "location", "op": "set", "row_id": None, "new_value": "Bến đò", "when": "now", "event_ref": 0, "quote": "Minh rời quán trà ra bến đò và buông chiếc đèn dầu xuống."},
                {"subject": f"C-{minh['id']}", "attr_key": "possession", "op": "remove", "row_id": f"S-{sr_poss['id']}", "new_value": "", "when": None, "event_ref": 0, "quote": "Minh rời quán trà ra bến đò và buông chiếc đèn dầu xuống."},
            ],
            "relation_changes": [
                {"from": f"C-{lan['id']}", "to": f"C-{minh['id']}", "note": "Thái độ AI muốn đè", "event_ref": 0, "quote": "Lan và Minh nhìn nhau thật lâu rồi quyết định khép lại vụ điều tra."},
            ],
            "bond_proposals": [
                {"a": f"C-{lan['id']}", "b": f"C-{minh['id']}", "shared_history": "AI bịa chuyện chung", "a_to_b": {"bond_role": "Mới", "note": "Mới"}, "b_to_a": {"bond_role": "Mới", "note": "Mới"}, "event_ref": 0, "quote": "Lan và Minh nhìn nhau thật lâu rồi quyết định khép lại vụ điều tra."},
            ],
            "goal_changes": [
                {"character": f"C-{minh['id']}", "goal_id": f"G-{goal_author['id']}", "status": "achieved", "text": "", "event_ref": 0, "quote": "Minh mở chiếc rương gỗ cũ tìm thấy lá thư bí mật."},
            ],
            "knowledge": [
                {"character": f"C-{lan['id']}", "fact_id": f"F-{sf['id']}", "status": "knows", "how": "witnessed", "told_by": None, "via": "in_person", "belief_text": None, "event_ref": 0, "quote": "Minh mở chiếc rương gỗ cũ tìm thấy lá thư bí mật."},
            ],
            "thread_updates": [
                {"thread_id": f"T-{pt_sub_author['id']}", "progress": "resolved", "note": "AI muốn đóng", "event_ref": 0, "quote": "Lan và Minh nhìn nhau thật lâu rồi quyết định khép lại vụ điều tra."},
                {"thread_id": f"T-{pt_adv_author['id']}", "progress": "advanced", "note": "AI muốn đổi trạng thái", "event_ref": 0, "quote": "Lan và Minh nhìn nhau thật lâu rồi quyết định khép lại vụ điều tra."},
            ],
            "debt_updates": [
                {"debt_id": f"D-{debt_author['id']}", "action": "payoff", "event_ref": 0, "quote": "Minh mở chiếc rương gỗ cũ tìm thấy lá thư bí mật."},
            ],
            "new_debts": [],
            "address_used": [
                {"speaker": f"C-{lan['id']}", "listener": f"C-{minh['id']}", "self_term": "em", "listener_term": "anh", "quote": "Lan hỏi Minh dưới hiên nhà."},
            ],
            "core_change_proposals": [
                {"character": f"C-{lan['id']}", "field": "identity", "from": "Lõi tác giả", "to": "Lõi AI muốn đổi", "reason": "Thử", "event_refs": [0]},
            ],
        }
        res = apply_update_state(conn, ch1["id"], ver1["id"], us_payload)

        # Kiểm từng bảng: hàng tác giả giữ nguyên 100%
        open_states = list_state_rows(conn, book_id, subject_character_id=minh["id"], open_only=True)
        assert {(r["attr_key"], r["value"]) for r in open_states} == {("location", "Quán trà tác giả"), ("possession", "Đèn dầu tác giả")}
        open_rels = list_relations(conn, book_id, from_character_id=lan["id"], open_only=True)
        assert len(open_rels) == 1 and open_rels[0]["note"] == "Thái độ tác giả"
        pairs = list_character_pairs(conn, book_id)
        assert len(pairs) == 1 and pairs[0]["shared_history"] == "Chuyện chung tác giả"
        goals = list_character_goals(conn, minh["id"])
        assert len(goals) == 1 and goals[0]["status"] == "active"
        cks = list_character_knowledge(conn, sf["id"])
        assert len(cks) == 1 and cks[0]["status"] == "suspects" and cks[0]["source"] == "author"
        sf_after = conn.execute("SELECT reader_knows_from_chapter_number FROM story_fact WHERE id = ?", (sf["id"],)).fetchone()
        assert int(sf_after["reader_knows_from_chapter_number"]) == 1
        pt_by_id = {pt["id"]: pt for pt in list_plot_threads(conn, book_id)}
        assert pt_by_id[pt_sub_author["id"]]["status"] == "planned"
        assert pt_by_id[pt_adv_author["id"]]["status"] == "planned"
        debts = list_foreshadows(conn, book_id)
        assert len(debts) == 1 and debts[0]["status"] == "open"
        addrs = address_terms_at(conn, book_id)
        assert len(addrs) == 1 and addrs[0]["self_term"] == "tôi" and addrs[0]["listener_term"] == "cậu"
        lan_core = json.loads(conn.execute("SELECT core_json FROM character WHERE id = ?", (lan["id"],)).fetchone()[0])
        assert lan_core["identity"] == "Lõi tác giả"

        # Đường đề xuất vẫn hoạt động: thread_close cho tuyến phụ tác giả + core_change cho lõi
        prop_kinds = {p["kind"] for p in list_proposals(conn, ch1["id"])}
        assert "thread_close" in prop_kinds
        assert "core_change" in prop_kinds
        # Lý do bỏ được ghi vào dropped mã U3
        u3_msgs = [d["message"] for d in res["dropped"] if d["code"] == "U3"]
        assert len(u3_msgs) >= 6
    finally:
        conn.close()


# =============================================================================
# A6 — reader_knows_from_chapter_number chỉ tự điền khi biết trên trang
# =============================================================================


def test_a6_reader_knows_only_set_on_onstage_event(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "a6.db")
    try:
        book = create_book(conn, "Truyện A6")
        book_id = book["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})
        ch = create_chapter(conn, book_id, "Chương 3", number=3)
        text = "Lan đọc bức thư trên bàn. Minh nghe tin từ người quen ở ngoài cảnh. Lan nhớ ra chuyện cũ."
        ver = save_chapter_content(conn, ch["id"], text)
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (ver["id"], ch["id"]))

        # Sự kiện 0: trên trang (offstage = 0)
        conn.execute(
            "INSERT INTO story_event (book_id, chapter_id, chapter_version_id, scene_index, content, character_ids, hidden_witness_ids, kind, quote, day_certainty, offstage, deleted) "
            "VALUES (?, ?, ?, 1, 'Lan đọc thư', ?, '[]', 'reveal', 'Lan đọc bức thư trên bàn.', 'unknown', 0, 0)",
            (book_id, ch["id"], ver["id"], json.dumps([lan["id"]])),
        )
        # Sự kiện 1: ngoài trang (offstage = 1)
        conn.execute(
            "INSERT INTO story_event (book_id, chapter_id, chapter_version_id, scene_index, content, character_ids, hidden_witness_ids, kind, quote, day_certainty, offstage, deleted) "
            "VALUES (?, ?, ?, 1, 'Minh biết ở ngoài cảnh', ?, '[]', 'reveal', 'Minh nghe tin từ người quen ở ngoài cảnh.', 'unknown', 1, 0)",
            (book_id, ch["id"], ver["id"], json.dumps([minh["id"]])),
        )
        conn.commit()

        sf_onstage = create_story_fact(conn, book_id, {"label": "Sự thật trên trang", "content": "Nội dung 1"})
        sf_offstage = create_story_fact(conn, book_id, {"label": "Sự thật ngoài trang", "content": "Nội dung 2"})
        sf_no_event = create_story_fact(conn, book_id, {"label": "Sự thật không gắn sự kiện", "content": "Nội dung 3"})

        payload = {
            "review": "Kiểm A6.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "knowledge": [
                {
                    "character": f"C-{lan['id']}",
                    "fact_id": f"F-{sf_onstage['id']}",
                    "status": "knows",
                    "how": "witnessed",
                    "told_by": None,
                    "via": "in_person",
                    "belief_text": None,
                    "event_ref": 0,
                    "quote": "Lan đọc bức thư trên bàn.",
                },
                {
                    "character": f"C-{minh['id']}",
                    "fact_id": f"F-{sf_offstage['id']}",
                    "status": "knows",
                    "how": "told",
                    "told_by": None,
                    "via": "rumor",
                    "belief_text": None,
                    "event_ref": 1,
                    "quote": "Minh nghe tin từ người quen ở ngoài cảnh.",
                },
                {
                    "character": f"C-{lan['id']}",
                    "fact_id": f"F-{sf_no_event['id']}",
                    "status": "knows",
                    "how": "inferred",
                    "told_by": None,
                    "via": "trace",
                    "belief_text": None,
                    "event_ref": None,
                    "quote": "Lan nhớ ra chuyện cũ.",
                },
            ],
        }
        res = apply_update_state(conn, ch["id"], ver["id"], payload)

        # 1. Trên trang -> điền cột người đọc = 3 và ghi hàng ai biết gì
        r_on = conn.execute("SELECT reader_knows_from_chapter_number FROM story_fact WHERE id = ?", (sf_onstage["id"],)).fetchone()
        assert r_on["reader_knows_from_chapter_number"] == 3
        assert len(list_character_knowledge(conn, sf_onstage["id"])) == 1

        # 2. Ngoài trang -> hàng ai biết gì vẫn ghi, cột người đọc để NULL
        r_off = conn.execute("SELECT reader_knows_from_chapter_number FROM story_fact WHERE id = ?", (sf_offstage["id"],)).fetchone()
        assert r_off["reader_knows_from_chapter_number"] is None
        assert len(list_character_knowledge(conn, sf_offstage["id"])) == 1

        # 3. Không gắn sự kiện -> bị bỏ theo luật U5, không ghi hàng mới, cột người đọc vẫn NULL
        r_no = conn.execute("SELECT reader_knows_from_chapter_number FROM story_fact WHERE id = ?", (sf_no_event["id"],)).fetchone()
        assert r_no["reader_knows_from_chapter_number"] is None
        assert len(list_character_knowledge(conn, sf_no_event["id"])) == 0
        assert any(d.get("code") == "U5" for d in res["dropped"])
        assert any(f["rule_id"] == "U5" for f in list_findings(conn, ch["id"]))

        # 4. Nếu cột này đã có giá trị sẵn thì không bị xóa hay ghi đè
        conn.execute("UPDATE story_fact SET reader_knows_from_chapter_number = 5 WHERE id = ?", (sf_offstage["id"],))
        conn.commit()
        r_manual = conn.execute("SELECT reader_knows_from_chapter_number FROM story_fact WHERE id = ?", (sf_offstage["id"],)).fetchone()
        assert int(r_manual["reader_knows_from_chapter_number"]) == 5
    finally:
        conn.close()
