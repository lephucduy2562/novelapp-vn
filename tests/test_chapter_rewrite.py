"""Kiểm thử GD7-NV09b: khóa chương giữa, hoàn tác khi viết lại / xóa hẳn, và công tắc xóa cờ."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.context_pack import gather_candidates
from app.main import create_app
from app.pipeline import (
    approve_outline,
    create_writing_run,
    reset_chapter_ledger,
    run_update_state,
)
from app.preset import get_effective_preset, update_preset
from app.storage import (
    create_book,
    create_chapter,
    get_chapter,
    is_middle_chapter,
    list_chapters,
    open_database,
    save_chapter_content,
)
from app.world import (
    accept_proposal,
    create_character,
    create_foreshadow,
    create_plot_thread,
    create_story_event,
    create_story_fact,
    dismiss_proposal,
    list_characters,
    list_foreshadows,
    list_plot_threads,
    list_proposals,
    list_state_rows,
    list_story_events,
    list_story_facts,
    update_setting_profile,
)
from tests.beats_helpers import make_beat, make_beats_plan

_LOCKED_MSG = (
    "Chỉ chương mới nhất được chạy AI lại hoặc xóa. Chương này vẫn sửa chữ tay được."
)

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 10,
        "stream_gap_timeout_s": 5,
        "retry_count": 0,
    },
    "defaults": {
        "chat_model": "mock-model",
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
        {"name": "mock-model", "provider": "mock", "max_output_tokens": 4096},
    ],
}


def _setup_auth_and_ai(client: TestClient) -> None:
    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
    res = client.put(
        "/api/providers",
        json={
            "name": "mock",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-secret",
            "chat_model": "mock-model",
            "max_output_tokens": 4096,
        },
    )
    assert res.status_code == 200


def _make_outline(
    char_ref: str,
    *,
    goal: str = "Lan đi qua bến đò tìm tin.",
    proposals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    plot_beat = make_beat(
        "Lan gặp người đưa tin ở bến đò.",
        kind="plot",
        because="Lan cần xác minh phong thư cũ.",
        actors=[char_ref],
    )
    life_beat = make_beat(
        "Lan ngồi xuống ghế gỗ uống ngụm trà ấm.",
        kind="life",
        actors=[char_ref],
    )
    return {
        "chapter_goal": goal,
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": "Nối tiếp ngay"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Bến đò",
                "pov": char_ref,
                "present": [char_ref],
                "purpose": "Gặp người đưa tin.",
                "beats": [plot_beat, dict(life_beat), dict(life_beat), dict(life_beat)],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "evening",
                "location": "Quán trà",
                "pov": char_ref,
                "present": [char_ref],
                "purpose": "Suy nghĩ về phong thư.",
                "beats": [dict(life_beat) for _ in range(4)],
            },
        ],
        "ends_on": {"kind": "lửng", "text": "Tiếng mái chèo vang xa."},
        "recall_queries": [],
        "proposals": proposals
        if proposals is not None
        else {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _make_brief(char_ref: str) -> dict[str, Any]:
    return {
        "scenes": [
            {
                "scene_index": 1,
                "setting": "Bến đò buổi sáng yên ắng",
                "pov": {"character": char_ref, "preoccupied_with": "phong thư cũ"},
                "background": "Sương nhẹ trên sông.",
                "people": [{"character": char_ref, "now": "cảnh giác"}],
                "callbacks": [],
                "must": [],
                "beats_plan": make_beats_plan(4),
            },
            {
                "scene_index": 2,
                "setting": "Quán trà vắng buổi tối",
                "pov": {"character": char_ref, "preoccupied_with": "manh mối mới"},
                "background": "Đèn dầu cháy đều.",
                "people": [{"character": char_ref, "now": "trầm ngâm"}],
                "callbacks": [],
                "must": [],
                "beats_plan": make_beats_plan(4),
            },
        ],
        "used_ids": [],
    }


def _make_summary(
    char_ref: str,
    *,
    participants: list[str] | None = None,
    present: list[dict[str, Any]] | None = None,
    quote: str = "Lan mở phong thư bên bến đò rồi trở về quán trà.",
    new_names: list[dict[str, str]] | None = None,
    event_content: str = "Lan mở phong thư ở bến đò.",
) -> dict[str, Any]:
    return {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Bến đò",
                "time_of_day": "morning",
                "time_expr": {
                    "text": "buổi sáng",
                    "anchor": "previous_chapter",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": present
                if present is not None
                else [{"character": char_ref, "mode": "active"}],
                "summary": "Lan xem phong thư ở bến đò rồi về quán trà.",
            }
        ],
        "events": [
            {
                "scene_index": 1,
                "content": event_content,
                "participants": participants if participants is not None else [char_ref],
                "kind": "action",
                "quote": quote,
            }
        ],
        "chapter_summary": (
            "Lan đi ra bến đò vào buổi sáng để đọc phong thư và ghi nhớ mọi dấu hiệu trước khi quay lại quán trà. "
            * 4
        ).strip(),
        "one_line": "Lan đọc phong thư ở bến đò.",
        "new_names": new_names if new_names is not None else [],
        "ends_at": {"location": "Quán trà", "hanging": "Chờ tin mới."},
    }


def _seed_book_with_ch1_and_ch2(
    client: TestClient,
    db_path: Path,
) -> dict[str, Any]:
    book = client.post("/api/books", json={"title": "Sách viết lại chương"}).json()
    b_id = int(book["id"])

    conn = open_database(db_path)
    try:
        update_preset(conn, b_id, {"plot_density": "slice_of_life", "auto_refine": False})
        lan = create_character(
            conn,
            b_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {"identity": "Thợ đóng sách trẻ tuổi"},
            },
        )
        update_setting_profile(conn, b_id, {"pov_character_id": lan["id"]})

        # Hàng tác giả tạo tay và hàng từ dàn ý ch1 (không được mất khi đụng ch2)
        author_char = create_character(conn, b_id, {"name": "Ông Cả Tay", "tier": "support"})
        author_thread = create_plot_thread(
            conn, b_id, {"title": "Tuyến Tác Giả", "level": "main"}
        )
        author_debt = create_foreshadow(
            conn, b_id, {"label": "Nợ Tác Giả", "content": "Chiếc trâm gỗ."}
        )
        author_fact = create_story_fact(
            conn, b_id, {"label": "F-TAC-GIA", "content": "Nhà cũ ở cuối xóm."}
        )
        baseline_state = create_character_state = None
        del create_character_state, baseline_state
    finally:
        conn.close()

    ch1 = client.post(f"/api/books/{b_id}/chapters", json={"title": "Chương 1"}).json()
    ch1_id = int(ch1["id"])
    ch1_text = "Lan bước ra sân trước nhà gỗ nhìn mặt sông buổi sớm."
    client.post(
        f"/api/chapters/{ch1_id}/chapter_versions",
        json={"content": ch1_text, "source": "manual"},
    )

    # Dựng ch1 đã có hàng tạo lúc duyệt dàn ý ch1 + sự kiện biên niên ch1
    conn = open_database(db_path)
    try:
        lan_ref = f"C-{lan['id']}"
        ch1_outline = _make_outline(
            lan_ref,
            proposals={
                "new_characters": [{"name": "Khách Ch1", "note": "Khách ở chương 1"}],
                "new_threads": [{"title": "Tuyến Ch1", "question": "Ai?", "level": "sub", "stakes": "low"}],
                "new_debts": [{"label": "Nợ Ch1", "content": "Mảnh giấy Ch1", "kind": "setup", "weight": "minor", "holder": lan_ref, "long_running": False}],
                "new_facts": [{"label": "F-CH1", "content": "Sự thật chương 1"}],
                "closes_act": False,
            },
        )
        # Đặt writing_run cho ch1 qua API? Dùng create_writing_run cho ch1 khi ch2 chưa có chữ
        ch1_draft = ch1_text
        ch1_sum = _make_summary(
            lan_ref,
            quote=ch1_text,
            event_content="Lan nhìn mặt sông buổi sớm ở chương 1.",
        )
        ch1_state = {
            "review": "Ổn định.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
        }
        client.app.state.ai_transport = _make_queue_transport(
            [
                ch1_outline,
                _make_brief(lan_ref),
                ch1_draft,
                ch1_sum,
                ch1_state,
            ]
        )
    finally:
        conn.close()

    r1 = client.post(
        "/api/writing_runs",
        json={"chapter_id": ch1_id, "direction": "Viết chương 1"},
    )
    assert r1.status_code == 200
    run1_id = int(r1.json()["id"])
    a1 = client.post(
        f"/api/writing_runs/{run1_id}/approve_outline",
        json={
            "outline": ch1_outline,
            "accepted_new_characters": ["Khách Ch1"],
            "accepted_new_threads": ["Tuyến Ch1"],
            "accepted_new_debts": ["Nợ Ch1"],
            "accepted_new_facts": ["F-CH1"],
        },
    )
    assert a1.status_code == 200
    assert a1.json()["status"] == "done"

    # Tạo ch2 và chạy hết với dàn ý tạo 4 hàng mới + biên niên có character_new + update_state có state/knowledge/event_link/proposal
    ch2 = client.post(f"/api/books/{b_id}/chapters", json={"title": "Chương 2"}).json()
    ch2_id = int(ch2["id"])
    ch2_outline = _make_outline(
        f"C-{lan['id']}",
        proposals={
            "new_characters": [{"name": "Khách Ch2 Dàn Ý", "note": "Người lạ trong dàn ý ch2"}],
            "new_threads": [
                {
                    "title": "Tuyến Ch2 Dàn Ý",
                    "question": "Phong thư đến từ đâu?",
                    "level": "sub",
                    "stakes": "medium",
                }
            ],
            "new_debts": [
                {
                    "label": "Nợ Ch2 Dàn Ý",
                    "content": "Con dấu sáp ch2",
                    "kind": "setup",
                    "weight": "minor",
                    "holder": f"C-{lan['id']}",
                    "long_running": False,
                }
            ],
            "new_facts": [
                {"label": "F-CH2-DY", "content": "Sự thật bí mật chương 2 từ dàn ý"}
            ],
            "closes_act": False,
        },
    )
    ch2_draft = (
        "Lan mở phong thư bên bến đò rồi trở về quán trà. "
        "Người Chờ Ch2 đặt chiếc giỏ tre xuống cạnh bàn gỗ."
    )
    ch2_sum = _make_summary(
        f"C-{lan['id']}",
        participants=[f"C-{lan['id']}", "Người Chờ Ch2"],
        present=[
            {"character": f"C-{lan['id']}", "mode": "active"},
            {"character": "Người Chờ Ch2", "mode": "active"},
        ],
        quote="Lan mở phong thư bên bến đò rồi trở về quán trà.",
        new_names=[
            {"name": "Người Chờ Ch2", "kind": "person", "note": "Người bán giỏ tre ch2"}
        ],
        event_content="Lan mở phong thư bên bến đò trước mặt Người Chờ Ch2.",
    )
    # Bước 1: chạy tới summarizing xong, dừng giả lỗi trước update_state để biết id fact F-CH2-DY trước khi update_state chạy
    client.app.state.ai_transport = _make_queue_transport(
        [
            ch2_outline,
            _make_brief(f"C-{lan['id']}"),
            ch2_draft,
            ch2_sum,
            {"__status": 500, "text": "Tạm dừng trước update_state"},
        ]
    )
    r2 = client.post(
        "/api/writing_runs",
        json={"chapter_id": ch2_id, "direction": "Viết chương 2"},
    )
    assert r2.status_code == 200
    run2_id = int(r2.json()["id"])
    a2 = client.post(
        f"/api/writing_runs/{run2_id}/approve_outline",
        json={
            "outline": ch2_outline,
            "accepted_new_characters": ["Khách Ch2 Dàn Ý"],
            "accepted_new_threads": ["Tuyến Ch2 Dàn Ý"],
            "accepted_new_debts": ["Nợ Ch2 Dàn Ý"],
            "accepted_new_facts": ["F-CH2-DY"],
        },
    )
    assert a2.status_code == 200
    assert a2.json()["status"] == "error"

    conn = open_database(db_path)
    try:
        facts = list_story_facts(conn, b_id)
        f_ch2 = next(f for f in facts if f["label"] == "F-CH2-DY")
        f_ch2_id = int(f_ch2["id"])
    finally:
        conn.close()

    ch2_state = {
        "review": "Lan đổi tâm trạng thành cảnh giác cao độ và biết sự thật ch2.",
        "state_changes": [
            {
                "subject": f"C-{lan['id']}",
                "attr_key": "mood",
                "op": "set",
                "row_id": None,
                "new_value": "MOOD_CH2_CU_BI_HOAN_TAC",
                "event_ref": 1,
                "quote": "Lan mở phong thư bên bến đò rồi trở về quán trà.",
            }
        ],
        "relation_changes": [],
        "goal_changes": [],
        "knowledge": [
            {
                "character": f"C-{lan['id']}",
                "fact_id": f"F-{f_ch2_id}",
                "status": "knows",
                "how": "witnessed",
                "told_by": None,
                "via": "in_person",
                "belief_text": None,
                "event_ref": 1,
                "quote": "Lan mở phong thư bên bến đò rồi trở về quán trà.",
            }
        ],
        "core_change_proposals": [
            {
                "character": f"C-{lan['id']}",
                "field": "identity",
                "from": "Thợ đóng sách trẻ tuổi",
                "to": "Người giữ bí mật bến đò",
                "reason": "Sau biến cố phong thư ở chương 2",
                "event_refs": [1],
            }
        ],
    }
    client.app.state.ai_transport = _make_queue_transport([ch2_state])
    res2 = client.post(f"/api/writing_runs/{run2_id}/resume")
    assert res2.status_code == 200
    assert res2.json()["status"] == "done"

    return {
        "book_id": b_id,
        "lan": lan,
        "author_char": author_char,
        "author_thread": author_thread,
        "author_debt": author_debt,
        "author_fact": author_fact,
        "ch1_id": ch1_id,
        "ch2_id": ch2_id,
        "f_ch2_id": f_ch2_id,
    }


def _make_queue_transport(
    replies: list[Any],
    on_request: Any = None,
) -> httpx.MockTransport:
    queue = list(replies)

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        if on_request is not None:
            on_request(body)
        if not queue:
            raise httpx.ConnectError("Hết phản hồi giả lập", request=request)
        item = queue.pop(0)
        if isinstance(item, dict) and "__status" in item:
            return httpx.Response(int(item["__status"]), text=item.get("text", "Err"))
        text_content = (
            item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
        )
        if body.get("stream"):
            chunk_json = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": text_content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 40},
                },
                ensure_ascii=False,
            )
            return httpx.Response(
                200,
                content=f"data: {chunk_json}\n\ndata: [DONE]\n\n".encode("utf-8"),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": text_content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 40},
            },
        )

    return httpx.MockTransport(_handler)


# ---------------------------------------------------------------------------
# a) Chương giữa & mở khóa khi xóa chương cuối
# ---------------------------------------------------------------------------


def test_a_middle_chapter_definition_and_unlock_on_delete(tmp_path: Path) -> None:
    """a) ch1 (có chữ), ch2 (có chữ), ch3 (chưa chữ): middle_locked ở get_chapter, list_chapters, is_middle_chapter; xóa ch3 và ch2."""
    db_path = tmp_path / "middle.db"
    client = TestClient(create_app(db_path, config_path=tmp_path / "config.toml"))
    _setup_auth_and_ai(client)

    book_id = client.post("/api/books", json={"title": "Sách 3 chương"}).json()["id"]
    c1 = client.post(f"/api/books/{book_id}/chapters", json={"title": "Ch 1"}).json()
    c2 = client.post(f"/api/books/{book_id}/chapters", json={"title": "Ch 2"}).json()
    c3 = client.post(f"/api/books/{book_id}/chapters", json={"title": "Ch 3"}).json()

    client.post(f"/api/chapters/{c1['id']}/chapter_versions", json={"content": "Chữ 1"})
    client.post(f"/api/chapters/{c2['id']}/chapter_versions", json={"content": "Chữ 2"})

    g1 = client.get(f"/api/chapters/{c1['id']}").json()
    g2 = client.get(f"/api/chapters/{c2['id']}").json()
    g3 = client.get(f"/api/chapters/{c3['id']}").json()
    assert g1["middle_locked"] is True
    assert g2["middle_locked"] is False
    assert g3["middle_locked"] is False

    listed = client.get(f"/api/books/{book_id}/chapters").json()
    assert [(c["id"], c["middle_locked"]) for c in listed] == [
        (c1["id"], True),
        (c2["id"], False),
        (c3["id"], False),
    ]

    conn = open_database(db_path)
    try:
        assert is_middle_chapter(conn, c1["id"]) is True
        assert is_middle_chapter(conn, c2["id"]) is False
        assert is_middle_chapter(conn, c3["id"]) is False
        with pytest.raises(LookupError):
            is_middle_chapter(conn, 999999)
    finally:
        conn.close()

    # Xóa ch3 (chưa chữ) được; ch1 vẫn khóa, ch2 không khóa
    assert client.delete(f"/api/chapters/{c3['id']}").status_code == 204
    assert client.get(f"/api/chapters/{c1['id']}").json()["middle_locked"] is True

    # Xóa ch2 -> ch1 hết khóa
    assert client.delete(f"/api/chapters/{c2['id']}").status_code == 204
    assert client.get(f"/api/chapters/{c1['id']}").json()["middle_locked"] is False


# ---------------------------------------------------------------------------
# b) Chặn ở chương giữa
# ---------------------------------------------------------------------------


def test_b_middle_chapter_blocked_for_ai_and_delete_but_manual_save_allowed(
    tmp_path: Path,
) -> None:
    """b) Chương giữa bị chặn 409 với thông điệp P2 (0 lần gọi AI), lưu chữ tay vẫn 201; chương mới nhất không bị chặn."""
    db_path = tmp_path / "block.db"
    client = TestClient(create_app(db_path, config_path=tmp_path / "config.toml"))
    _setup_auth_and_ai(client)

    book_id = client.post("/api/books", json={"title": "Sách chặn"}).json()["id"]
    c1 = client.post(f"/api/books/{book_id}/chapters", json={"title": "Ch 1"}).json()
    c2 = client.post(f"/api/books/{book_id}/chapters", json={"title": "Ch 2"}).json()
    client.post(f"/api/chapters/{c1['id']}/chapter_versions", json={"content": "Chữ 1"})
    client.post(f"/api/chapters/{c2['id']}/chapter_versions", json={"content": "Chữ 2"})

    ai_calls = 0

    def _count_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal ai_calls
        ai_calls += 1
        return httpx.Response(500, text="Không được phép gọi AI")

    client.app.state.ai_transport = httpx.MockTransport(_count_handler)

    # Dựng sẵn một writing_run error ở c1 để thử /resume, và một state_row làm mốc
    conn = open_database(db_path)
    try:
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'd', 'error', 'outlining', 'Lỗi cũ', '2026-11-22T09:00:00+07:00')",
            (c1["id"],),
        )
        err_run_id = int(
            conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        )
        conn.commit()
    finally:
        conn.close()

    r_create = client.post(
        "/api/writing_runs", json={"chapter_id": c1["id"], "direction": "Viết lại"}
    )
    assert r_create.status_code == 409
    assert r_create.json()["detail"] == _LOCKED_MSG

    r_resume = client.post(f"/api/writing_runs/{err_run_id}/resume")
    assert r_resume.status_code == 409
    assert r_resume.json()["detail"] == _LOCKED_MSG

    r_sum = client.post(f"/api/chapters/{c1['id']}/summarize")
    assert r_sum.status_code == 409
    assert r_sum.json()["detail"] == _LOCKED_MSG

    r_us = client.post(f"/api/chapters/{c1['id']}/update_state")
    assert r_us.status_code == 409
    assert r_us.json()["detail"] == _LOCKED_MSG

    r_del = client.delete(f"/api/chapters/{c1['id']}")
    assert r_del.status_code == 409
    assert r_del.json()["detail"] == _LOCKED_MSG

    assert ai_calls == 0

    conn = open_database(db_path)
    try:
        # Không có writing_run mới nào được tạo thêm ngoài run error dựng sẵn
        runs = conn.execute(
            "SELECT id FROM writing_run WHERE chapter_id = ?", (c1["id"],)
        ).fetchall()
        assert [int(r[0]) for r in runs] == [err_run_id]
        assert get_chapter(conn, c1["id"]) is not None
        assert list_state_rows(conn, lan["id"]) == []
    finally:
        conn.close()

    # Sửa chữ tay ở c1 vẫn 201
    r_save = client.post(
        f"/api/chapters/{c1['id']}/chapter_versions",
        json={"content": "Chữ 1 đã sửa tay", "source": "manual"},
    )
    assert r_save.status_code == 201

    # Ở ch2 (chương mới nhất): không bị chặn
    lan_ref = f"C-{lan['id']}"
    client.app.state.ai_transport = _make_queue_transport([_make_outline(lan_ref)])
    r_ch2 = client.post(
        "/api/writing_runs", json={"chapter_id": c2["id"], "direction": "Viết lại ch2"}
    )
    assert r_ch2.status_code == 200


# ---------------------------------------------------------------------------
# c) Viết lại chương mới nhất hoàn tác đủ & làm sạch đầu vào AI; xong -> cờ 0
# ---------------------------------------------------------------------------


def test_c_rewrite_latest_chapter_resets_ledger_before_outline_and_clears_flag_when_done(
    tmp_path: Path,
) -> None:
    """c) Tạo lượt viết lại ch2 hoàn tác trước khi gọi outline, đầu vào sạch, chạy hết lượt -> cờ 0."""
    db_path = tmp_path / "rewrite_c.db"
    client = TestClient(create_app(db_path, config_path=tmp_path / "config.toml"))
    _setup_auth_and_ai(client)
    env = _seed_book_with_ch1_and_ch2(client, db_path)

    b_id = env["book_id"]
    lan = env["lan"]
    ch2_id = env["ch2_id"]
    lan_ref = f"C-{lan['id']}"

    forbidden_markers = [
        "MOOD_CH2_CU_BI_HOAN_TAC",
        "F-CH2-DY",
        "Sự thật bí mật chương 2 từ dàn ý",
        "Tuyến Ch2 Dàn Ý",
        "Nợ Ch2 Dàn Ý",
        "Khách Ch2 Dàn Ý",
        "Người Chờ Ch2",
    ]

    snapshot_before_outline_reply: dict[str, Any] = {}
    captured_requests: list[str] = []

    def _inspect_before_reply(body: dict[str, Any]) -> None:
        captured_requests.append(json.dumps(body, ensure_ascii=False))
        if len(captured_requests) == 1:
            # Ngay trước khi AI trả lời bước outline -> kiểm DB đã hoàn tác sạch và đặt cờ = 1
            c_check = open_database(db_path)
            try:
                ch2_now = get_chapter(c_check, ch2_id)
                assert ch2_now is not None
                snapshot_before_outline_reply["ledger_undone_pending"] = ch2_now[
                    "ledger_undone_pending"
                ]
                snapshot_before_outline_reply["state_rows"] = list_state_rows(
                    c_check, lan["id"]
                )
                snapshot_before_outline_reply["knowledge_count"] = c_check.execute(
                    "SELECT COUNT(*) FROM character_knowledge WHERE story_fact_id = ?",
                    (env["f_ch2_id"],),
                ).fetchone()[0]
                snapshot_before_outline_reply["event_links"] = c_check.execute(
                    "SELECT COUNT(*) FROM event_link WHERE target_table = 'story_fact' AND target_id = ?",
                    (env["f_ch2_id"],),
                ).fetchone()[0]
                snapshot_before_outline_reply["pending_proposals"] = [
                    p
                    for p in list_proposals(c_check, ch2_id)
                    if p["status"] == "pending"
                ]
                snapshot_before_outline_reply["char_names"] = {
                    c["name"] for c in list_characters(c_check, b_id, include_deleted=True)
                }
                snapshot_before_outline_reply["thread_titles"] = {
                    t["title"] for t in list_plot_threads(c_check, b_id, include_deleted=True)
                }
                snapshot_before_outline_reply["debt_labels"] = {
                    d["label"] for d in list_foreshadows(c_check, b_id, include_deleted=True)
                }
                snapshot_before_outline_reply["fact_labels"] = {
                    f["label"] for f in list_story_facts(c_check, b_id, include_deleted=True)
                }
            finally:
                c_check.close()

    new_outline = _make_outline(lan_ref, goal="Lan đi lối mới ở chương 2.")
    new_draft = "Lan đi lối nhỏ ven sông rồi trở về căn nhà cũ."
    new_sum = _make_summary(
        lan_ref,
        quote=new_draft,
        event_content="Lan đi lối nhỏ ven sông.",
    )
    new_state = {
        "review": "Lan bình tĩnh hơn.",
        "state_changes": [],
        "relation_changes": [],
        "goal_changes": [],
    }

    client.app.state.ai_transport = _make_queue_transport(
        [new_outline, _make_brief(lan_ref), new_draft, new_sum, new_state],
        on_request=_inspect_before_reply,
    )

    r_new = client.post(
        "/api/writing_runs", json={"chapter_id": ch2_id, "direction": "Viết lại ch2 mới"}
    )
    assert r_new.status_code == 200
    run_new_id = int(r_new.json()["id"])

    assert snapshot_before_outline_reply["ledger_undone_pending"] == 1
    assert snapshot_before_outline_reply["state_rows"] == []
    assert snapshot_before_outline_reply["knowledge_count"] == 0
    assert snapshot_before_outline_reply["event_links"] == 0
    assert snapshot_before_outline_reply["pending_proposals"] == []
    assert "Người Chờ Ch2" not in snapshot_before_outline_reply["char_names"]
    assert "Khách Ch2 Dàn Ý" not in snapshot_before_outline_reply["char_names"]
    assert "Tuyến Ch2 Dàn Ý" not in snapshot_before_outline_reply["thread_titles"]
    assert "Nợ Ch2 Dàn Ý" not in snapshot_before_outline_reply["debt_labels"]
    assert "F-CH2-DY" not in snapshot_before_outline_reply["fact_labels"]

    # Đi tiếp qua approve -> brief -> draft -> summarize -> update_state
    a_new = client.post(
        f"/api/writing_runs/{run_new_id}/approve_outline",
        json={"outline": new_outline},
    )
    assert a_new.status_code == 200
    assert a_new.json()["status"] == "done"

    # Kiểm đầu vào của outline, brief và update_state trong bảng nhật ký writing_step
    conn = open_database(db_path)
    try:
        steps = conn.execute(
            "SELECT role, input_json FROM writing_step WHERE writing_run_id = ? ORDER BY id ASC",
            (run_new_id,),
        ).fetchall()
        by_role = {str(s["role"]): str(s["input_json"]) for s in steps}
        for role in ("outline", "brief", "update_state"):
            assert role in by_role
            for marker in forbidden_markers:
                assert marker not in by_role[role], f"Thấy '{marker}' trong đầu vào '{role}'"

        ch2_final = get_chapter(conn, ch2_id)
        assert ch2_final is not None
        assert ch2_final["ledger_undone_pending"] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# d) Ca âm: giữ đồ tác giả tạo tay, hàng ch1, proposal đã xử lý, người mới đã Giữ
# ---------------------------------------------------------------------------


def test_d_negative_cases_keep_author_items_ch1_and_resolved_proposals(
    tmp_path: Path,
) -> None:
    """d) Viết lại ch2 không xóa đồ tác giả tạo, đồ dàn ý ch1, proposal accepted/dismissed, và người mới đã Giữ."""
    db_path = tmp_path / "neg.db"
    client = TestClient(create_app(db_path, config_path=tmp_path / "config.toml"))
    _setup_auth_and_ai(client)
    env = _seed_book_with_ch1_and_ch2(client, db_path)

    b_id = env["book_id"]
    ch2_id = env["ch2_id"]

    conn = open_database(db_path)
    try:
        props = list_proposals(conn, ch2_id)
        p_char_new = next(p for p in props if p["kind"] == "character_new")
        p_core = next(p for p in props if p["kind"] == "core_change")
        kept_char_id = int(p_char_new["character_id"])

        # Tác giả bấm "Giữ" người mới của biên niên ch2 và "Bỏ qua" đề xuất core_change
        accept_proposal(conn, p_char_new["id"], {})
        dismiss_proposal(conn, p_core["id"])

        # Tạo lượt viết lại ch2 -> chạy tới bước outline
        client.app.state.ai_transport = _make_queue_transport(
            [_make_outline(f"C-{env['lan']['id']}")]
        )
    finally:
        conn.close()

    r_rew = client.post(
        "/api/writing_runs", json={"chapter_id": ch2_id, "direction": "Viết lại"}
    )
    assert r_rew.status_code == 200

    conn = open_database(db_path)
    try:
        char_names = {c["name"] for c in list_characters(conn, b_id)}
        thread_titles = {t["title"] for t in list_plot_threads(conn, b_id)}
        debt_labels = {d["label"] for d in list_foreshadows(conn, b_id)}
        fact_labels = {f["label"] for f in list_story_facts(conn, b_id)}

        # Đồ tác giả và đồ ch1 còn nguyên
        assert "Ông Cả Tay" in char_names
        assert "Khách Ch1" in char_names
        assert "Tuyến Tác Giả" in thread_titles
        assert "Tuyến Ch1" in thread_titles
        assert "Nợ Tác Giả" in debt_labels
        assert "Nợ Ch1" in debt_labels
        assert "F-TAC-GIA" in fact_labels
        assert "F-CH1" in fact_labels

        # Người mới đã nhận không gộp của ch2 bị xóa hẳn và mọi proposal của ch2 bị xóa (GD7-NV09c)
        assert all(
            c["id"] != kept_char_id
            for c in list_characters(conn, b_id, include_deleted=True)
        )
        assert list_proposals(conn, ch2_id) == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# e) Chương mới chưa có gì -> tạo lượt viết giữ cờ 0, reset trả bảy số 0
# ---------------------------------------------------------------------------


def test_e_empty_chapter_reset_returns_zeros_and_keeps_flag_zero(
    tmp_path: Path,
) -> None:
    """e) Chương mới chưa chữ: reset_chapter_ledger trả bảy số 0; create_writing_run giữ ledger_undone_pending=0."""
    conn = open_database(tmp_path / "empty_ch.db")
    try:
        book = create_book(conn, "Sách trống")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        ch = create_chapter(conn, book["id"], "Chương 1")

        counts = reset_chapter_ledger(conn, ch["id"])
        assert counts == {
            "undone": 0,
            "skipped": 0,
            "proposals_removed": 0,
            "characters_purged": 0,
            "threads_purged": 0,
            "debts_purged": 0,
            "facts_purged": 0,
            "lore_purged": 0,
            "acts_reopened": 0,
            "consolidations_undone": 0,
        }
        ch_after_reset = get_chapter(conn, ch["id"])
        assert ch_after_reset is not None
        assert ch_after_reset["ledger_undone_pending"] == 0

        t_out = _make_queue_transport([_make_outline(f"C-{lan['id']}")])
        create_writing_run(
            conn, ch["id"], "Viết lần đầu", config=_TEST_AI_CONFIG, transport=t_out
        )
        ch_after_run = get_chapter(conn, ch["id"])
        assert ch_after_run is not None
        assert ch_after_run["ledger_undone_pending"] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# f) Xóa chương mới nhất = hoàn tác + xóa sự kiện + xóa hẳn; L27; bỏ /undelete & /purge
# ---------------------------------------------------------------------------


def test_f_delete_latest_chapter_purges_all_and_excludes_from_candidates_l27(
    tmp_path: Path,
) -> None:
    """f) DELETE ch2 -> 204; xóa sổ/dàn ý/sự kiện (cả tác giả tự thêm); ch1 mở khóa; gói ứng viên ch2 mới không chứa ch2 cũ; /undelete & /purge -> 404/405."""
    db_path = tmp_path / "delete_f.db"
    client = TestClient(create_app(db_path, config_path=tmp_path / "config.toml"))
    _setup_auth_and_ai(client)
    env = _seed_book_with_ch1_and_ch2(client, db_path)

    b_id = env["book_id"]
    ch1_id = env["ch1_id"]
    ch2_id = env["ch2_id"]

    # Tác giả tự thêm một story_event gắn ch2 và gắn một event_link cho nó
    conn = open_database(db_path)
    try:
        manual_ev = create_story_event(
            conn,
            b_id,
            {
                "content": "SU_KIEN_TAC_GIA_CH2_BI_XOA",
                "chapter_id": ch2_id,
                "story_day": 3,
                "day_certainty": "exact",
            },
        )
        conn.execute(
            "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
            "VALUES (?, 'plot_thread', ?, NULL, 'advanced')",
            (manual_ev["id"], env["author_thread"]["id"]),
        )
        conn.commit()
        ch2_ev_ids = [
            int(r[0])
            for r in conn.execute(
                "SELECT id FROM story_event WHERE chapter_id = ?", (ch2_id,)
            ).fetchall()
        ]
        assert len(ch2_ev_ids) >= 2
    finally:
        conn.close()

    # Đường API thùng rác chương bị bỏ -> 404 hoặc 405
    assert client.post(f"/api/chapters/{ch2_id}/undelete").status_code in (404, 405)
    assert client.post(f"/api/chapters/{ch2_id}/purge").status_code in (404, 405)

    # Xóa ch2 -> 204
    res_del = client.delete(f"/api/chapters/{ch2_id}")
    assert res_del.status_code == 204

    # ch1 thành chương mới nhất (hết khóa)
    assert client.get(f"/api/chapters/{ch1_id}").json()["middle_locked"] is False

    conn = open_database(db_path)
    try:
        assert get_chapter(conn, ch2_id) is None
        assert conn.execute(
            "SELECT COUNT(*) FROM chapter_version WHERE chapter_id = ?", (ch2_id,)
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM story_event WHERE chapter_id = ?", (ch2_id,)
        ).fetchone()[0] == 0
        placeholders = ", ".join("?" for _ in ch2_ev_ids)
        assert conn.execute(
            f"SELECT COUNT(*) FROM event_link WHERE story_event_id IN ({placeholders})",
            ch2_ev_ids,
        ).fetchone()[0] == 0
        assert list_state_rows(conn, env["lan"]["id"]) == []
        assert conn.execute(
            "SELECT COUNT(*) FROM character_knowledge WHERE story_fact_id = ?",
            (env["f_ch2_id"],),
        ).fetchone()[0] == 0
        assert "Người Chờ Ch2" not in {
            c["name"] for c in list_characters(conn, b_id, include_deleted=True)
        }
        assert "Khách Ch2 Dàn Ý" not in {
            c["name"] for c in list_characters(conn, b_id, include_deleted=True)
        }
        assert "Tuyến Ch2 Dàn Ý" not in {
            t["title"] for t in list_plot_threads(conn, b_id, include_deleted=True)
        }
        assert "Nợ Ch2 Dàn Ý" not in {
            d["label"] for d in list_foreshadows(conn, b_id, include_deleted=True)
        }
        assert "F-CH2-DY" not in {
            f["label"] for f in list_story_facts(conn, b_id, include_deleted=True)
        }
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()

    # Ca L27: Tạo ch2 mới, gói ứng viên và đầu vào outline không chứa sự kiện nào của ch2 cũ
    new_ch2 = client.post(
        f"/api/books/{b_id}/chapters", json={"title": "Chương 2 mới"}
    ).json()
    new_ch2_id = int(new_ch2["id"])

    conn = open_database(db_path)
    try:
        cands = gather_candidates(
            conn, new_ch2_id, "outline", get_effective_preset(conn, b_id)
        )
        cands_text = json.dumps(cands, ensure_ascii=False)
        assert "SU_KIEN_TAC_GIA_CH2_BI_XOA" not in cands_text
        assert "Người Chờ Ch2" not in cands_text
        assert "Lan mở phong thư bên bến đò trước mặt Người Chờ Ch2." not in cands_text
    finally:
        conn.close()

    client.app.state.ai_transport = _make_queue_transport(
        [_make_outline(f"C-{env['lan']['id']}")]
    )
    r_new2 = client.post(
        "/api/writing_runs", json={"chapter_id": new_ch2_id, "direction": "Viết ch2 mới"}
    )
    assert r_new2.status_code == 200
    conn = open_database(db_path)
    try:
        step_row = conn.execute(
            "SELECT input_json FROM writing_step WHERE writing_run_id = ? AND role = 'outline'",
            (r_new2.json()["id"],),
        ).fetchone()
        assert step_row is not None
        assert "SU_KIEN_TAC_GIA_CH2_BI_XOA" not in str(step_row["input_json"])
        assert "Người Chờ Ch2" not in str(step_row["input_json"])
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# g) Công tắc update_state_enabled tắt: xong lượt viết -> cờ 0
# ---------------------------------------------------------------------------


def test_g_update_state_disabled_clears_ledger_undone_pending_when_done(
    tmp_path: Path,
) -> None:
    """g) Khi tắt update_state_enabled, lượt viết lại xong (bỏ qua update_state) vẫn xóa cờ ledger_undone_pending về 0."""
    db_path = tmp_path / "us_off.db"
    client = TestClient(create_app(db_path, config_path=tmp_path / "config.toml"))
    _setup_auth_and_ai(client)
    env = _seed_book_with_ch1_and_ch2(client, db_path)

    b_id = env["book_id"]
    ch2_id = env["ch2_id"]
    lan_ref = f"C-{env['lan']['id']}"

    conn = open_database(db_path)
    try:
        update_preset(
            conn, b_id, {"brief_enabled": False, "auto_refine": False, "update_state_enabled": False}
        )
    finally:
        conn.close()

    out_new = _make_outline(lan_ref)
    draft_new = "Lan ngồi bên bàn gỗ viết lại bức thư mới."
    sum_new = _make_summary(
        lan_ref,
        quote=draft_new,
        event_content="Lan viết bức thư mới.",
    )
    client.app.state.ai_transport = _make_queue_transport([out_new, draft_new, sum_new])

    r_create = client.post(
        "/api/writing_runs", json={"chapter_id": ch2_id, "direction": "Viết lại khi tắt sổ"}
    )
    assert r_create.status_code == 200
    writing_run_id = int(r_create.json()["id"])

    conn = open_database(db_path)
    try:
        ch_mid = get_chapter(conn, ch2_id)
        assert ch_mid is not None and ch_mid["ledger_undone_pending"] == 1
    finally:
        conn.close()

    r_app = client.post(
        f"/api/writing_runs/{writing_run_id}/approve_outline",
        json={"outline": out_new},
    )
    assert r_app.status_code == 200
    assert r_app.json()["status"] == "done"

    conn = open_database(db_path)
    try:
        ch_done = get_chapter(conn, ch2_id)
        assert ch_done is not None and ch_done["ledger_undone_pending"] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# h) Lưới an toàn: vòng hoàn tác trong run_update_state vẫn chạy
# ---------------------------------------------------------------------------


def test_h_safety_net_run_update_state_still_undoes_previous_run_on_latest_chapter(
    tmp_path: Path,
) -> None:
    """h) Gọi run_update_state lại trên chương mới nhất vẫn hoàn tác các dòng sổ cũ và đưa cờ về 0."""
    conn = open_database(tmp_path / "safety_net.db")
    try:
        book = create_book(conn, "Sách lưới an toàn")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        ch1 = create_chapter(conn, book["id"], "Chương 1")
        text = "Lan đặt ngọn đèn dầu xuống bàn rồi nhắm mắt nghỉ."
        ver = save_chapter_content(conn, ch1["id"], text)
        from app.pipeline.summarize import apply_summary

        apply_summary(
            conn,
            ch1["id"],
            ver["id"],
            _make_summary(f"C-{lan['id']}", quote=text, event_content="Lan đặt đèn dầu."),
        )

        # Chạy lần 1 đặt mood = "Mệt mỏi"
        t1 = _make_queue_transport(
            [
                {
                    "review": "Lần 1.",
                    "state_changes": [
                        {
                            "subject": f"C-{lan['id']}",
                            "attr_key": "mood",
                            "op": "set",
                            "row_id": None,
                            "new_value": "Mệt mỏi",
                            "event_ref": 1,
                            "quote": text,
                        }
                    ],
                    "relation_changes": [],
                    "goal_changes": [],
                }
            ]
        )
        run_update_state(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=t1)
        assert [r["value"] for r in list_state_rows(conn, lan["id"])] == ["Mệt mỏi"]

        # Đặt giả lập cờ 1 rồi chạy lại run_update_state với kết quả AI mới -> xóa mốc cũ để ép gọi AI lại (L2)
        conn.execute("UPDATE chapter SET ledger_undone_pending = 1 WHERE id = ?", (ch1["id"],))
        conn.execute(
            "DELETE FROM save_checkpoint WHERE chapter_version_id = ? AND step = 'update_state'",
            (ver["id"],),
        )
        conn.commit()
        t2 = _make_queue_transport(
            [
                {
                    "review": "Lần 2 không đổi.",
                    "state_changes": [],
                    "relation_changes": [],
                    "goal_changes": [],
                }
            ]
        )
        run_update_state(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=t2)
        assert list_state_rows(conn, lan["id"]) == []
        ch_after = get_chapter(conn, ch1["id"])
        assert ch_after is not None and ch_after["ledger_undone_pending"] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# i) Chặn xóa chương khi đang có lượt viết chạy (L28)
# ---------------------------------------------------------------------------


def test_i_delete_blocked_while_writing_run_active(tmp_path: Path) -> None:
    """i) Chương mới nhất đang có lượt viết chạy -> DELETE bị chặn 409, không hoàn tác sổ; xong -> DELETE 204."""
    db_path = tmp_path / "delete_active_run.db"
    client = TestClient(create_app(db_path, config_path=tmp_path / "config.toml"))
    _setup_auth_and_ai(client)

    book_id = client.post("/api/books", json={"title": "Sách chặn xóa"}).json()["id"]
    c1 = client.post(f"/api/books/{book_id}/chapters", json={"title": "Ch 1"}).json()
    res_ver = client.post(
        f"/api/chapters/{c1['id']}/chapter_versions",
        json={"content": "Chữ chương 1"},
    )
    assert res_ver.status_code == 201

    conn = open_database(db_path)
    try:
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'd', 'awaiting_outline_approval', '2026-11-23T10:00:00+07:00')",
            (c1["id"],),
        )
        writing_run_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.commit()
        ch_before = get_chapter(conn, c1["id"])
        assert ch_before is not None
        pending_before = ch_before["ledger_undone_pending"]
        ver_ids_before = [
            int(r[0])
            for r in conn.execute(
                "SELECT id FROM chapter_version WHERE chapter_id = ?", (c1["id"],)
            ).fetchall()
        ]
        assert len(ver_ids_before) == 1
    finally:
        conn.close()

    res_blocked = client.delete(f"/api/chapters/{c1['id']}")
    assert res_blocked.status_code == 409
    assert res_blocked.json()["detail"] == "Chương đang có lượt viết chưa xong."

    conn = open_database(db_path)
    try:
        ch_still = get_chapter(conn, c1["id"])
        assert ch_still is not None
        assert ch_still["ledger_undone_pending"] == pending_before
        ver_ids_after = [
            int(r[0])
            for r in conn.execute(
                "SELECT id FROM chapter_version WHERE chapter_id = ?", (c1["id"],)
            ).fetchall()
        ]
        assert ver_ids_after == ver_ids_before
        run_row = conn.execute(
            "SELECT status FROM writing_run WHERE id = ?", (writing_run_id,)
        ).fetchone()
        assert run_row is not None and run_row[0] == "awaiting_outline_approval"

        conn.execute(
            "UPDATE writing_run SET status = 'done' WHERE id = ?", (writing_run_id,)
        )
        conn.commit()
    finally:
        conn.close()

    res_deleted = client.delete(f"/api/chapters/{c1['id']}")
    assert res_deleted.status_code == 204

    conn = open_database(db_path)
    try:
        assert get_chapter(conn, c1["id"]) is None
    finally:
        conn.close()
