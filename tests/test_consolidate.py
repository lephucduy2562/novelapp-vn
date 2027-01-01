"""Bộ kiểm thử cho vai consolidate (Gộp hồi, Gộp arc, trạng thái gộp, API, đọc kết quả gộp ở dàn ý/plan_unit và migration 038)."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.context_pack import build_context_pack
from app.main import create_app
from app.pipeline import (
    approve_outline,
    build_consolidate_prompt,
    build_plan_unit_prompt,
    check_consolidate,
    consolidate_plot_unit,
    create_writing_run,
    list_writing_steps,
    run_summarize,
)
from app.pipeline.consolidate import get_character_now
from app.preset import DEFAULT_PRESET, get_effective_preset, update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    get_book,
    list_findings,
    open_database,
    save_chapter_content,
)
from app.world import (
    close_plot_unit,
    create_character,
    create_foreshadow,
    create_plot_thread,
    create_plot_unit,
    create_state_row,
    create_story_event,
    list_characters,
    list_plot_units,
    set_chapter_plot_unit,
    update_plot_unit,
)
from tests.beats_helpers import make_beat, make_beats_plan

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SAMPLE_PW = "Mat-khau-thu-123"


def _make_config() -> dict[str, Any]:
    return {
        "connection": {
            "first_token_timeout_s": 10,
            "stream_gap_timeout_s": 5,
            "retry_count": 0,
        },
        "defaults": {
            "chat_model": "m-chinh",
            "fallback_model": "",
            "embedding_model": "",
        },
        "provider": [
            {
                "name": "mock",
                "kind": "openai_compatible",
                "base_url": "https://mock.local/v1",
                "api_key": "sk-mock-only",
            }
        ],
        "model": [
            {"name": "m-chinh", "provider": "mock", "max_output_tokens": 4096},
        ],
    }


def _make_queued_transport(
    replies: list[Any],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queue = list(replies)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise httpx.ConnectError("Hết phản hồi giả.", request=request)
        item = queue.pop(0)
        text = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
        if body.get("stream"):
            chunk_json = json.dumps(
                {
                    "choices": [{"delta": {"content": text}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 30},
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
                "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 60},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _make_auth_client(
    tmp_path: Path,
    transport: httpx.BaseTransport | None = None,
    db_name: str = "api_consolidate.db",
) -> tuple[TestClient, Path]:
    db_path = tmp_path / db_name
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    if transport is not None:
        app.state.ai_transport = transport
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    res = client.put(
        "/api/providers",
        json={
            "name": "mock",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-only",
            "chat_model": "m-chinh",
            "max_output_tokens": 4096,
        },
    )
    assert res.status_code == 200
    return client, db_path


def _make_outline(char_ref: str, *, closes_act: bool = False) -> dict[str, Any]:
    life_beat = make_beat(
        "Lan pha trà trong phòng khách yên tĩnh.",
        kind="life",
        actors=[char_ref],
    )
    plot_beat = make_beat(
        "Lan mở hòm thư cũ lấy mảnh giấy.",
        kind="plot",
        because="Lan cần xác nhận chữ ký.",
        actors=[char_ref],
    )
    return {
        "chapter_goal": "Lan tìm manh mối tại nhà trọ.",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": "Nối tiếp ngay"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Nhà trọ",
                "pov": char_ref,
                "present": [char_ref],
                "purpose": "Mở cảnh sáng.",
                "beats": [plot_beat, dict(life_beat), dict(life_beat), dict(life_beat)],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Sân sau",
                "pov": char_ref,
                "present": [char_ref],
                "purpose": "Khép cảnh chiều.",
                "beats": [dict(life_beat) for _ in range(4)],
            },
        ],
        "ends_on": {"kind": "hình ảnh", "text": "Nắng chiều rơi trên hiên gỗ."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": closes_act,
        },
    }


def _make_brief(char_ref: str) -> dict[str, Any]:
    return {
        "scenes": [
            {
                "scene_index": 1,
                "setting": "Nhà trọ sáng sớm",
                "pov": {"character": char_ref, "preoccupied_with": "mảnh giấy"},
                "background": "Yên tĩnh.",
                "people": [{"character": char_ref, "now": "thận trọng"}],
                "callbacks": [],
                "must": [],
                "beats_plan": make_beats_plan(4),
            },
            {
                "scene_index": 2,
                "setting": "Sân sau buổi chiều",
                "pov": {"character": char_ref, "preoccupied_with": "chữ ký"},
                "background": "Gió nhẹ.",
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
    quote: str = "Lan mở hòm thư cũ dưới gầm giường.",
    chapter_summary: str = "Lan mở hòm thư cũ tìm ra mảnh giấy ký tên người quen.",
    one_line: str = "Lan tìm thấy mảnh giấy ký tên.",
) -> dict[str, Any]:
    return {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Nhà trọ",
                "time_of_day": "morning",
                "time_expr": {
                    "text": "buổi sáng",
                    "anchor": "previous_chapter",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": [{"character": char_ref, "mode": "active"}],
                "summary": "Lan xem hòm thư ở nhà trọ.",
            }
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Lan mở hòm thư cũ.",
                "participants": [char_ref],
                "kind": "action",
                "quote": quote,
            }
        ],
        "chapter_summary": chapter_summary,
        "one_line": one_line,
        "new_names": [],
        "ends_at": {"location": "Sân sau", "hanging": "Chờ tin."},
    }


def _get_consolidations(conn: sqlite3.Connection, plot_unit_id: int) -> list[dict[str, Any]]:
    cur = conn.execute(
        "SELECT id, book_id, plot_unit_id, level, before_json, after_json, input_json, undone, created_at "
        "FROM consolidation WHERE plot_unit_id = ? ORDER BY id ASC",
        (plot_unit_id,),
    )
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


# ---------------------------------------------------------------------------
# a) Đóng hồi không gọi AI -> consolidation_state = none
# ---------------------------------------------------------------------------


def test_a_close_act_by_button_and_outline_flag_does_not_call_ai(tmp_path: Path) -> None:
    """a) Đóng hồi (nút và dấu closes_act) không gọi AI; khi mở consolidation_state=None, khi đóng='none'."""
    conn = open_database(tmp_path / "case_a.db")
    try:
        book_id = create_book(conn, "Sách A")["id"]
        update_preset(conn, book_id, {"auto_refine": False})
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act1 = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Hồi đóng nút"},
        )
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act1["id"])
        save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")

        # Trước khi đóng: consolidation_state là None
        units_before = list_plot_units(conn, book_id)
        act1_before = next(u for u in units_before if u["id"] == act1["id"])
        assert act1_before["consolidation_state"] is None

        # 1. Đóng hồi bằng close_plot_unit (nút đóng hồi) -> không gọi AI
        closed1 = close_plot_unit(conn, act1["id"])
        assert closed1["status"] == "closed"
        assert closed1["consolidation_state"] == "none"
        assert list_writing_steps(conn, book_id=book_id) == []

        # 2. Đóng hồi bằng dấu "closes_act" của chương
        act2 = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Hồi đóng dấu"},
        )
        conn.execute("UPDATE plot_unit SET status = 'active' WHERE id = ?", (act2["id"],))
        conn.commit()
        ch2 = create_chapter(conn, book_id, "Chương 2")
        set_chapter_plot_unit(conn, ch2["id"], act2["id"])

        c_ref = f"C-{lan['id']}"
        transport, recorded = _make_queued_transport(
            [
                _make_outline(c_ref, closes_act=True),
                _make_brief(c_ref),
                "Lan mở hòm thư cũ dưới gầm giường.",
                _make_summary(c_ref),
                {"review": "Xong.", "state_changes": [], "relation_changes": [], "goal_changes": []},
            ]
        )
        run = create_writing_run(
            conn,
            ch2["id"],
            "Viết chương đóng hồi",
            config=_make_config(),
            transport=transport,
        )
        approve_outline(
            conn,
            run["id"],
            _make_outline(c_ref, closes_act=True),
            config=_make_config(),
            transport=transport,
        )
        # Chỉ có 5 lời gọi AI của lượt viết, không có lời gọi 'consolidate'
        assert len(recorded) == 5
        steps = list_writing_steps(conn, book_id=book_id)
        assert all(s["role"] != "consolidate" for s in steps)

        act2_after = next(u for u in list_plot_units(conn, book_id) if u["id"] == act2["id"])
        assert act2_after["status"] == "closed"
        assert act2_after["consolidation_state"] == "none"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# b) Gộp hồi: ghi summary, summary_so_far, now_text, consolidation, 8 khối đúng thứ tự
# ---------------------------------------------------------------------------


def test_b_consolidate_act_prompt_blocks_and_writes_results(tmp_path: Path) -> None:
    """b) Gộp hồi: 8 khối đúng thứ tự có [E-..], S-..; ghi summary, arc.summary_so_far, now_text và hàng consolidation."""
    conn = open_database(tmp_path / "case_b.db")
    try:
        book_id = create_book(conn, "Sách B")["id"]
        lan = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {
                    "identity": "Thư ký tòa soạn",
                    "backstory": "Từng mất tích cha năm 10 tuổi.",
                },
            },
        )
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})

        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Mùa sương"})
        conn.execute(
            "UPDATE plot_unit SET summary_so_far = ? WHERE id = ?",
            ("Lan mới đặt chân tới thị trấn.", arc["id"]),
        )
        act = create_plot_unit(
            conn,
            book_id,
            {
                "level": "act",
                "parent_id": arc["id"],
                "title": "Bức thư",
                "purpose": "Khởi đầu điều tra",
                "end_state": "Lan nắm manh mối đầu",
                "turn": "Phát hiện chữ ký giả",
                "stage_notes": "Tới thị trấn\nMở hòm thư",
                "cast_json": {"focus": [minh["id"]], "may_appear": [], "absent": []},
            },
        )
        conn.commit()

        pt = create_plot_thread(
            conn,
            book_id,
            {"title": "Tìm tác giả thư", "status": "active", "level": "main"},
        )
        fs = create_foreshadow(
            conn,
            book_id,
            {"content": "Con dấu sáp đỏ bị vỡ nửa", "label": "Dấu sáp", "weight": "major"},
        )
        conn.execute("UPDATE foreshadow SET planned_plot_unit_id = ? WHERE id = ?", (act["id"], fs["id"]))

        sr = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan["id"],
                "attr_key": "location",
                "value": "Nhà trọ bến sông",
                "from_chapter_number": 1,
            },
        )

        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Nội dung chương 1 đủ dài.")
        conn.execute(
            "UPDATE chapter SET summary = ?, one_line = ?, summarized_chapter_version_id = ? WHERE id = ?",
            ("Lan nhận phòng trọ và nghe phong phanh chuyện hòm thư.", "Lan tới nhà trọ.", ver1["id"], ch1["id"]),
        )
        ev = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": ch1["id"],
                "content": "Lan phát hiện dấu sáp đỏ trên phong bì.",
                "character_ids": [lan["id"], minh["id"]],
                "importance": 3,
                "story_day": 1,
                "day_certainty": "exact",
            },
        )
        conn.commit()

        close_plot_unit(conn, act["id"])

        prompt = build_consolidate_prompt(conn, act["id"], DEFAULT_PRESET)
        expected_headings = [
            "Một hồi của bộ truyện vừa khép.",
            "## Kế hoạch của hồi",
            "## Tuyến và nợ truyện của hồi",
            "## Nhân vật chính",
            "## Nhân vật phụ có đổi lớn trong hồi",
            "## Sự kiện bắt buộc",
            "## Arc tới nay",
            "## Tóm tắt các chương của hồi",
        ]
        positions = [prompt.index(h) for h in expected_headings]
        assert positions == sorted(positions)
        assert f"T-{pt['id']}" in prompt
        assert f"D-{fs['id']}" in prompt
        assert f"[E-{ev['id']}]" in prompt
        assert f"S-{sr['id']}" in prompt
        assert "Từng mất tích cha năm 10 tuổi." in prompt

        ai_reply = {
            "act_summary": f"Lan tới nhà trọ và tìm ra [E-{ev['id']}] trên phong bì.",
            "character_now": [
                {"character": f"C-{lan['id']}", "text": "Đang lần theo manh mối con dấu sáp đỏ."},
                {"character": str(minh["id"]), "text": "Giữ thái độ dè chừng với Lan."},
            ],
            "ledger_mismatch": [],
            "arc_so_far": "Lan đã tới thị trấn và tìm thấy dấu sáp đỏ đầu tiên.",
        }
        transport, _ = _make_queued_transport([ai_reply])
        res = consolidate_plot_unit(conn, act["id"], config=_make_config(), transport=transport)

        assert res["level"] == "act"
        assert res["summary"] == ai_reply["act_summary"]
        assert res["summary_so_far"] == ai_reply["arc_so_far"]
        assert res["inserted_event_ids"] == []
        assert res["mismatch_count"] == 0
        assert res["character_now"] == [
            {"character_id": lan["id"], "text": "Đang lần theo manh mối con dấu sáp đỏ."},
            {"character_id": minh["id"], "text": "Giữ thái độ dè chừng với Lan."},
        ]

        units_after = list_plot_units(conn, book_id)
        act_after = next(u for u in units_after if u["id"] == act["id"])
        arc_after = next(u for u in units_after if u["id"] == arc["id"])
        assert act_after["summary"] == ai_reply["act_summary"]
        assert act_after["consolidation_state"] == "done"
        assert arc_after["summary_so_far"] == ai_reply["arc_so_far"]

        chars_after = {c["id"]: c for c in list_characters(conn, book_id)}
        assert chars_after[lan["id"]]["now_text"] == "Đang lần theo manh mối con dấu sáp đỏ."
        assert chars_after[minh["id"]]["now_text"] == "Giữ thái độ dè chừng với Lan."

        cons_rows = _get_consolidations(conn, act["id"])
        assert len(cons_rows) == 1
        assert cons_rows[0]["undone"] == 0
        assert res["consolidation_id"] == cons_rows[0]["id"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# c) AI bỏ sót [E-id] mức 3 -> chèn dòng sự kiện vào cuối + inserted_event_ids
# ---------------------------------------------------------------------------


def test_c_missing_required_event_appended_to_act_summary(tmp_path: Path) -> None:
    """c) AI bỏ sót một [E-id] mức 3 -> summary có đúng dòng sự kiện đó ở cuối; inserted_event_ids đúng."""
    conn = open_database(tmp_path / "case_c.db")
    try:
        book_id = create_book(conn, "Sách C")["id"]
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc C"})
        act = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi C"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Chữ chương 1.")
        conn.execute(
            "UPDATE chapter SET summary = 'Tóm tắt ch1.', summarized_chapter_version_id = ? WHERE id = ?",
            (ver1["id"], ch1["id"]),
        )
        ev1 = create_story_event(
            conn,
            book_id,
            {"chapter_id": ch1["id"], "content": "Sự kiện đã nhắc.", "importance": 3, "day_certainty": "unknown"},
        )
        ev2 = create_story_event(
            conn,
            book_id,
            {"chapter_id": ch1["id"], "content": "Sự kiện bị quên nhắc.", "importance": 3, "day_certainty": "unknown"},
        )
        conn.commit()
        close_plot_unit(conn, act["id"])

        long_summary = f"Đã nhắc [E-{ev1['id']}] " + ("x" * 1475)
        transport, _ = _make_queued_transport(
            [
                {
                    "act_summary": long_summary,
                    "character_now": [],
                    "ledger_mismatch": [],
                    "arc_so_far": "Arc đang tiếp.",
                }
            ]
        )
        res = consolidate_plot_unit(conn, act["id"], config=_make_config(), transport=transport)
        assert res["inserted_event_ids"] == [ev2["id"]]
        expected_tail = f"[E-{ev2['id']}] (chương 1) Sự kiện bị quên nhắc."
        assert res["summary"].endswith("\n" + expected_tail)
        assert len(res["summary"]) > 1500
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# d) Lọc người support (sự kiện mức 3 / focus / ngoài danh sách) & loại extra
# ---------------------------------------------------------------------------


def test_d_support_character_selection_and_filtering(tmp_path: Path) -> None:
    """d) support ở sự kiện mức 3 hoặc focus -> vào khối 5 và nhận now_text; support khác và extra -> bị loại."""
    conn = open_database(tmp_path / "case_d.db")
    try:
        book_id = create_book(conn, "Sách D")["id"]
        sup_ev = create_character(conn, book_id, {"name": "Bình Sự Kiện", "tier": "support"})
        sup_focus = create_character(conn, book_id, {"name": "Chi Trọng Tâm", "tier": "support"})
        sup_out = create_character(conn, book_id, {"name": "Dũng Ngoài", "tier": "support"})
        extra_ev = create_character(conn, book_id, {"name": "Khách Qua Đường", "tier": "extra"})

        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc D"})
        act = create_plot_unit(
            conn,
            book_id,
            {
                "level": "act",
                "parent_id": arc["id"],
                "title": "Hồi D",
                "cast_json": {"focus": [sup_focus["id"]], "may_appear": [sup_out["id"]], "absent": []},
            },
        )
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Chữ.")
        conn.execute(
            "UPDATE chapter SET summary = 'Tóm tắt.', summarized_chapter_version_id = ? WHERE id = ?",
            (ver1["id"], ch1["id"]),
        )
        ev = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": ch1["id"],
                "content": "Biến cố lớn.",
                "character_ids": [sup_ev["id"], extra_ev["id"]],
                "importance": 3,
                "day_certainty": "unknown",
            },
        )
        conn.commit()
        close_plot_unit(conn, act["id"])

        prompt = build_consolidate_prompt(conn, act["id"], DEFAULT_PRESET)
        b5_start = prompt.index("## Nhân vật phụ có đổi lớn trong hồi")
        b6_start = prompt.index("## Sự kiện bắt buộc")
        b5_text = prompt[b5_start:b6_start]
        assert f"C-{sup_focus['id']}" in b5_text
        assert f"C-{sup_ev['id']}" in b5_text
        assert f"C-{sup_out['id']}" not in b5_text
        assert f"C-{extra_ev['id']}" not in b5_text
        # Thứ tự: người trong focus đứng trước người chỉ có sự kiện mức 3
        assert b5_text.index(f"C-{sup_focus['id']}") < b5_text.index(f"C-{sup_ev['id']}")

        transport, _ = _make_queued_transport(
            [
                {
                    "act_summary": f"Đã qua biến cố [E-{ev['id']}].",
                    "character_now": [
                        {"character": f"C-{sup_ev['id']}", "text": "Đổi lớn sau sự kiện."},
                        {"character": f"C-{sup_focus['id']}", "text": "Giữ vai trò trọng tâm."},
                        {"character": f"C-{sup_out['id']}", "text": "Không được nhận."},
                        {"character": f"C-{extra_ev['id']}", "text": "Extra không được nhận."},
                    ],
                    "ledger_mismatch": [],
                    "arc_so_far": "Arc D tiến triển.",
                }
            ]
        )
        res = consolidate_plot_unit(conn, act["id"], config=_make_config(), transport=transport)
        assert [item["character_id"] for item in res["character_now"]] == [
            sup_ev["id"],
            sup_focus["id"],
        ]
        chars = {c["id"]: c for c in list_characters(conn, book_id)}
        assert chars[sup_ev["id"]]["now_text"] == "Đổi lớn sau sự kiện."
        assert chars[sup_focus["id"]]["now_text"] == "Giữ vai trò trọng tâm."
        assert chars[sup_out["id"]]["now_text"] == ""
        assert chars[extra_ev["id"]]["now_text"] == ""
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# e) Gộp hồi lần hai -> ghi đè + 2 hàng consolidation
# ---------------------------------------------------------------------------


def test_e_reconsolidate_act_overwrites_and_keeps_two_rows(tmp_path: Path) -> None:
    """e) Gộp hồi lần hai -> ghi đè summary mới, tạo hai hàng consolidation."""
    transport, _ = _make_queued_transport(
        [
            {"act_summary": "Tóm tắt lần 1.", "character_now": [], "ledger_mismatch": [], "arc_so_far": "Arc lần 1."},
            {"act_summary": "Tóm tắt lần 2.", "character_now": [], "ledger_mismatch": [], "arc_so_far": "Arc lần 2."},
        ]
    )
    client, db_path = _make_auth_client(tmp_path, transport=transport, db_name="case_e.db")
    conn = open_database(db_path)
    try:
        book_id = create_book(conn, "Sách E")["id"]
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc E"})
        act = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi E"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Chữ chương 1.")
        conn.execute(
            "UPDATE chapter SET summary = 'Tóm tắt ch1.', summarized_chapter_version_id = ? WHERE id = ?",
            (ver1["id"], ch1["id"]),
        )
        conn.commit()
        close_plot_unit(conn, act["id"])
        act_id = act["id"]
    finally:
        conn.close()

    r1 = client.post(f"/api/plot_units/{act_id}/consolidate")
    assert r1.status_code == 200
    assert r1.json()["summary"] == "Tóm tắt lần 1."

    r2 = client.post(f"/api/plot_units/{act_id}/consolidate")
    assert r2.status_code == 200
    assert r2.json()["summary"] == "Tóm tắt lần 2."

    conn2 = open_database(db_path)
    try:
        cons = _get_consolidations(conn2, act_id)
        assert len(cons) == 2
        units = list_plot_units(conn2, book_id)
        act_after = next(u for u in units if u["id"] == act_id)
        assert act_after["summary"] == "Tóm tắt lần 2."
        assert act_after["consolidation_state"] == "done"
    finally:
        conn2.close()


# ---------------------------------------------------------------------------
# f) Đổi summary chương hoặc summarized_chapter_version_id -> redo
# ---------------------------------------------------------------------------


def test_f_chapter_resummarize_or_summary_edit_marks_act_redo(tmp_path: Path) -> None:
    """f) Đổi summary chương hoặc summarized_chapter_version_id -> consolidation_state thành 'redo'."""
    conn = open_database(tmp_path / "case_f.db")
    try:
        book_id = create_book(conn, "Sách F")["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc F"})
        act = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi F"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Lan mở hòm thư cũ dưới gầm giường.")
        conn.execute(
            "UPDATE chapter SET summary = 'Tóm tắt ban đầu.', summarized_chapter_version_id = ? WHERE id = ?",
            (ver1["id"], ch1["id"]),
        )
        conn.commit()
        close_plot_unit(conn, act["id"])

        transport, _ = _make_queued_transport(
            [
                {"act_summary": "Tóm tắt hồi lần 1.", "character_now": [], "ledger_mismatch": [], "arc_so_far": "Arc F."},
                _make_summary(f"C-{lan['id']}", chapter_summary="Tóm tắt ban đầu."),
                {"act_summary": "Tóm tắt hồi lần 2.", "character_now": [], "ledger_mismatch": [], "arc_so_far": "Arc F 2."},
            ]
        )
        consolidate_plot_unit(conn, act["id"], config=_make_config(), transport=transport)
        assert next(u for u in list_plot_units(conn, book_id) if u["id"] == act["id"])["consolidation_state"] == "done"

        # 1. Đổi summary chương -> redo
        conn.execute("UPDATE chapter SET summary = 'Tóm tắt đã sửa.' WHERE id = ?", (ch1["id"],))
        conn.commit()
        assert next(u for u in list_plot_units(conn, book_id) if u["id"] == act["id"])["consolidation_state"] == "redo"

        # Khôi phục summary cũ -> quay lại done
        conn.execute("UPDATE chapter SET summary = 'Tóm tắt ban đầu.' WHERE id = ?", (ch1["id"],))
        conn.commit()
        assert next(u for u in list_plot_units(conn, book_id) if u["id"] == act["id"])["consolidation_state"] == "done"

        # 2. Lưu phiên bản mới + chạy lại summarize đổi summarized_chapter_version_id -> redo
        save_chapter_content(conn, ch1["id"], "Lan mở hòm thư cũ dưới gầm giường trong đêm mưa.")
        run_summarize(conn, ch1["id"], config=_make_config(), transport=transport)
        assert next(u for u in list_plot_units(conn, book_id) if u["id"] == act["id"])["consolidation_state"] == "redo"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# g) Lệch sổ: finding CS2, không nhân đôi khi gộp lại, bỏ row_id lạ
# ---------------------------------------------------------------------------


def test_g_ledger_mismatch_creates_cs2_finding_and_replaces_on_retry(tmp_path: Path) -> None:
    """g) Mục hợp lệ -> finding source='state', rule_id='CS2' ở phiên bản hiện tại chương cuối; gộp lại thay mới; row_id lạ bỏ."""
    conn = open_database(tmp_path / "case_g.db")
    try:
        book_id = create_book(conn, "Sách G")["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc G"})
        act = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi Bảy"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        ch2 = create_chapter(conn, book_id, "Chương 2")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        set_chapter_plot_unit(conn, ch2["id"], act["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Chữ ch1.")
        ver2 = save_chapter_content(conn, ch2["id"], "Chữ ch2.")
        conn.execute(
            "UPDATE chapter SET summary = 'S1.', summarized_chapter_version_id = ? WHERE id = ?",
            (ver1["id"], ch1["id"]),
        )
        conn.execute(
            "UPDATE chapter SET summary = 'S2.', summarized_chapter_version_id = ? WHERE id = ?",
            (ver2["id"], ch2["id"]),
        )
        sr = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan["id"],
                "attr_key": "location",
                "value": "Làng cũ",
                "from_chapter_number": 1,
            },
        )
        ev = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": ch2["id"],
                "content": "Lan đã lên tỉnh.",
                "character_ids": [lan["id"]],
                "importance": 3,
                "day_certainty": "unknown",
            },
        )
        conn.commit()
        close_plot_unit(conn, act["id"])

        transport, _ = _make_queued_transport(
            [
                {
                    "act_summary": f"Lan lên tỉnh [E-{ev['id']}].",
                    "character_now": [],
                    "ledger_mismatch": [
                        {
                            "row_id": f"S-{sr['id']}",
                            "problem": "Sổ vẫn ghi ở Làng cũ dù Lan đã lên tỉnh.",
                            "evidence": f"E-{ev['id']}",
                        },
                        {
                            "row_id": "S-999999",
                            "problem": "Hàng không tồn tại phải bị bỏ.",
                            "evidence": f"E-{ev['id']}",
                        },
                    ],
                    "arc_so_far": "Lan đã lên tỉnh.",
                },
                {
                    "act_summary": f"Lan lên tỉnh [E-{ev['id']}].",
                    "character_now": [],
                    "ledger_mismatch": [
                        {
                            "row_id": str(sr["id"]),
                            "problem": "Vẫn lệch vị trí lần hai.",
                            "evidence": "E-888888",
                        }
                    ],
                    "arc_so_far": "Lan đã lên tỉnh.",
                },
            ]
        )
        res1 = consolidate_plot_unit(conn, act["id"], config=_make_config(), transport=transport)
        assert res1["mismatch_count"] == 1
        assert list_findings(conn, ch1["id"]) == []
        f1 = list_findings(conn, ch2["id"])
        assert len(f1) == 1
        assert f1[0]["chapter_version_id"] == ver2["id"]
        assert f1[0]["source"] == "state"
        assert f1[0]["rule_id"] == "CS2"
        assert f1[0]["severity"] == "suggest"
        assert f"S-{sr['id']}" in f1[0]["excerpt"]
        assert f1[0]["advice"] == f"Gộp Hồi 1: Sổ vẫn ghi ở Làng cũ dù Lan đã lên tỉnh. (sự kiện E-{ev['id']})"

        # Gộp lại lần hai -> không nhân đôi, xóa CS2 cũ và thay bằng mới (bỏ evidence lạ)
        res2 = consolidate_plot_unit(conn, act["id"], config=_make_config(), transport=transport)
        assert res2["mismatch_count"] == 1
        f2 = list_findings(conn, ch2["id"])
        assert len(f2) == 1
        assert f2[0]["advice"] == "Gộp Hồi 1: Vẫn lệch vị trí lần hai."
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# h) Gộp arc: chặn hồi none, bỏ qua hồi trống, ghi summary/book.summary_so_far, hồi mới hơn -> arc redo
# ---------------------------------------------------------------------------


def test_h_consolidate_arc_rules_and_redo_when_act_reconsolidated(tmp_path: Path) -> None:
    """h) Gộp arc: còn hồi none -> 400; hồi không chữ bỏ qua; giữ arc.summary_so_far; gộp lại hồi -> arc redo."""
    transport, _ = _make_queued_transport(
        [
            {"act_summary": "Tóm tắt hồi 1.", "character_now": [], "ledger_mismatch": [], "arc_so_far": "Arc tới nay giữ nguyên."},
            {"arc_summary": "Tóm tắt trọn Arc 1.", "book_so_far": "Toàn truyện tới nay sau Arc 1."},
            {"act_summary": "Tóm tắt hồi 1 mới.", "character_now": [], "ledger_mismatch": [], "arc_so_far": "Arc tới nay mới."},
        ]
    )
    client, db_path = _make_auth_client(tmp_path, transport=transport, db_name="case_h.db")
    conn = open_database(db_path)
    try:
        book_id = create_book(conn, "Sách H")["id"]
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc Một"})
        act1 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi Có Chữ"})
        act_empty = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi Không Chữ"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act1["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Chữ.")
        conn.execute(
            "UPDATE chapter SET summary = 'S1.', summarized_chapter_version_id = ? WHERE id = ?",
            (ver1["id"], ch1["id"]),
        )
        conn.execute("UPDATE plot_unit SET status = 'closed' WHERE id = ?", (act_empty["id"],))
        conn.commit()
        close_plot_unit(conn, act1["id"])
        close_plot_unit(conn, arc["id"])
        arc_id = arc["id"]
        act1_id = act1["id"]
        act_empty_id = act_empty["id"]
    finally:
        conn.close()

    # 1. Hồi có chữ chưa gộp -> 400
    r_block = client.post(f"/api/plot_units/{arc_id}/consolidate")
    assert r_block.status_code == 400
    assert "Còn hồi chưa gộp" in r_block.json()["detail"]

    # 2. Gộp hồi có chữ (hồi không chữ vẫn 'none' nhưng bị bỏ qua)
    r_act = client.post(f"/api/plot_units/{act1_id}/consolidate")
    assert r_act.status_code == 200

    # 3. Gộp arc thành công
    r_arc = client.post(f"/api/plot_units/{arc_id}/consolidate")
    assert r_arc.status_code == 200
    body = r_arc.json()
    assert body["level"] == "arc"
    assert body["summary"] == "Tóm tắt trọn Arc 1."
    assert body["book_so_far"] == "Toàn truyện tới nay sau Arc 1."
    assert body["summary_so_far"] == "Arc tới nay giữ nguyên."

    conn2 = open_database(db_path)
    try:
        book_row = get_book(conn2, book_id)
        assert book_row is not None
        assert book_row["summary_so_far"] == "Toàn truyện tới nay sau Arc 1."
        units = list_plot_units(conn2, book_id)
        arc_row = next(u for u in units if u["id"] == arc_id)
        act_empty_row = next(u for u in units if u["id"] == act_empty_id)
        assert arc_row["summary"] == "Tóm tắt trọn Arc 1."
        assert arc_row["summary_so_far"] == "Arc tới nay giữ nguyên."
        assert arc_row["consolidation_state"] == "done"
        assert act_empty_row["consolidation_state"] == "none"
    finally:
        conn2.close()

    # 4. Gộp lại hồi 1 -> arc thành 'redo'
    r_act_2 = client.post(f"/api/plot_units/{act1_id}/consolidate")
    assert r_act_2.status_code == 200
    conn3 = open_database(db_path)
    try:
        arc_row2 = next(u for u in list_plot_units(conn3, book_id) if u["id"] == arc_id)
        assert arc_row2["consolidation_state"] == "redo"
    finally:
        conn3.close()


# ---------------------------------------------------------------------------
# i) Cắt chữ quá trần; sai khuôn hai lần -> 502; chưa đóng -> 400
# ---------------------------------------------------------------------------


def test_i_truncation_invalid_json_502_and_unclosed_400(tmp_path: Path) -> None:
    """i) Cắt chữ quá trần theo ngưỡng; sai khuôn hai lần -> 502 không ghi DB; chưa đóng -> 400; lạ -> 404."""
    assert len(check_consolidate("không phải dict", "act")) == 1
    assert len(check_consolidate({"act_summary": "", "arc_so_far": "", "character_now": [], "ledger_mismatch": []}, "act")) == 1
    assert len(check_consolidate({"arc_summary": "ok", "book_so_far": ""}, "arc")) == 1

    transport, _ = _make_queued_transport(
        [
            "không phải json",
            {"act_summary": "", "arc_so_far": 123},
            {
                "act_summary": "A" * 1600,
                "character_now": [{"character": "C-1", "text": "B" * 900}],
                "ledger_mismatch": [],
                "arc_so_far": "C" * 2100,
            },
            {
                "arc_summary": "D" * 2200,
                "book_so_far": "E" * 2700,
            },
        ]
    )
    client, db_path = _make_auth_client(tmp_path, transport=transport, db_name="case_i.db")
    conn = open_database(db_path)
    try:
        book_id = create_book(conn, "Sách I")["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        assert lan["id"] == 1
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc I"})
        act = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi I"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Chữ.")
        conn.execute(
            "UPDATE chapter SET summary = 'S1.', summarized_chapter_version_id = ? WHERE id = ?",
            (ver1["id"], ch1["id"]),
        )
        conn.commit()
        act_id = act["id"]
        arc_id = arc["id"]
    finally:
        conn.close()

    # 404 đơn vị không tồn tại
    assert client.post("/api/plot_units/999999/consolidate").status_code == 404
    # 400 hồi chưa đóng
    assert client.post(f"/api/plot_units/{act_id}/consolidate").status_code == 400

    # Đóng hồi và gọi với 2 lần sai khuôn -> 502, DB không đổi
    conn2 = open_database(db_path)
    try:
        close_plot_unit(conn2, act_id)
    finally:
        conn2.close()

    r_502 = client.post(f"/api/plot_units/{act_id}/consolidate")
    assert r_502.status_code == 502
    assert "sai khuôn hai lần" in r_502.json()["detail"]

    conn3 = open_database(db_path)
    try:
        assert _get_consolidations(conn3, act_id) == []
        act_u = next(u for u in list_plot_units(conn3, book_id) if u["id"] == act_id)
        assert act_u["summary"] == ""
    finally:
        conn3.close()

    # Gộp hồi thành công + kiểm cắt quá trần
    r_ok_act = client.post(f"/api/plot_units/{act_id}/consolidate")
    assert r_ok_act.status_code == 200
    d_act = r_ok_act.json()
    assert len(d_act["summary"]) == 1500 and d_act["summary"].endswith("…")
    assert len(d_act["character_now"][0]["text"]) == 800 and d_act["character_now"][0]["text"].endswith("…")
    assert len(d_act["summary_so_far"]) == 2000 and d_act["summary_so_far"].endswith("…")

    # Đóng arc và kiểm cắt quá trần Gộp arc
    conn4 = open_database(db_path)
    try:
        close_plot_unit(conn4, arc_id)
    finally:
        conn4.close()

    r_ok_arc = client.post(f"/api/plot_units/{arc_id}/consolidate")
    assert r_ok_arc.status_code == 200
    d_arc = r_ok_arc.json()
    assert len(d_arc["summary"]) == 2000 and d_arc["summary"].endswith("…")
    assert len(d_arc["book_so_far"]) == 2500 and d_arc["book_so_far"].endswith("…")


# ---------------------------------------------------------------------------
# j) Gói dàn ý và gói plan_unit đọc now_text + book.summary_so_far
# ---------------------------------------------------------------------------


def test_j_outline_and_plan_unit_read_now_text_and_book_summary_so_far(tmp_path: Path) -> None:
    """j) Gói dàn ý có 'Sau hồi gần nhất' và '## Tóm tắt toàn truyện tới nay'; plan_unit dùng '- Toàn truyện tới nay'."""
    conn = open_database(tmp_path / "case_j.db")
    try:
        book_id = create_book(conn, "Sách J")["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        arc1 = create_plot_unit(conn, book_id, {"level": "arc", "title": "Mùa Đông"})
        act1 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc1["id"], "title": "Hồi Một"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act1["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Chữ chương 1.")
        conn.execute(
            "UPDATE chapter SET summary = 'Tóm tắt ch1.', one_line = 'Một dòng ch1.', summarized_chapter_version_id = ? WHERE id = ?",
            (ver1["id"], ch1["id"]),
        )
        conn.commit()
        close_plot_unit(conn, act1["id"])
        close_plot_unit(conn, arc1["id"])

        transport, _ = _make_queued_transport(
            [
                {
                    "act_summary": "Lan đã phá án đầu tiên.",
                    "character_now": [{"character": f"C-{lan['id']}", "text": "Lan đang giữ tấm bản đồ cổ."}],
                    "ledger_mismatch": [],
                    "arc_so_far": "Hành trình khởi đầu.",
                },
                {
                    "arc_summary": "Khép lại mùa đông ở thị trấn cũ.",
                    "book_so_far": "Lan đã rời thị trấn cũ mang theo tấm bản đồ.",
                },
            ]
        )
        consolidate_plot_unit(conn, act1["id"], config=_make_config(), transport=transport)
        consolidate_plot_unit(conn, arc1["id"], config=_make_config(), transport=transport)

        arc2 = create_plot_unit(conn, book_id, {"level": "arc", "title": "Mùa Xuân"})
        act2 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc2["id"], "title": "Hồi Hai"})
        conn.execute("UPDATE plot_unit SET status = 'active' WHERE id IN (?, ?)", (arc2["id"], act2["id"]))
        conn.commit()

        ch2 = create_chapter(conn, book_id, "Chương 2")
        set_chapter_plot_unit(conn, ch2["id"], act2["id"])

        pack = build_context_pack(conn, ch2["id"], role="outline")
        outline_text = pack["text"]
        assert "  Sau hồi gần nhất: Lan đang giữ tấm bản đồ cổ." in outline_text
        assert "## Tóm tắt toàn truyện tới nay\nLan đã rời thị trấn cũ mang theo tấm bản đồ." in outline_text
        assert outline_text.index("## Tóm tắt toàn truyện tới nay") < outline_text.index("## Tóm tắt arc trước")

        pu_prompt = build_plan_unit_prompt(conn, arc2["id"], DEFAULT_PRESET)
        assert "- Toàn truyện tới nay: Lan đã rời thị trấn cũ mang theo tấm bản đồ." in pu_prompt
        assert "- Arc 1: Mùa Đông:" not in pu_prompt
        assert "- Chương 1: Một dòng ch1." not in pu_prompt
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# k) Migration 037 -> 038: cột mới, bỏ summary_stale, bảng consolidation, giữ dữ liệu cũ
# ---------------------------------------------------------------------------


def test_k_migration_037_to_038_schema_and_preserves_data(tmp_path: Path) -> None:
    """k) Nâng cấp DB bản 37 lên 38: thêm book.summary_so_far, character.now_text, bỏ plot_unit.summary_stale, tạo bảng consolidation, giữ dữ liệu cũ."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    migs_v37 = tmp_path / "migs_v37"
    migs_v37.mkdir()
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 37:
            (migs_v37 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v37.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v37) == 37

    cur_b = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v37', 'Mô tả 37', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book_id = int(cur_b.lastrowid)
    cur_c = raw.execute(
        "INSERT INTO character (book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json) "
        "VALUES (?, 'Lan', '[]', '', 'standard', '', 0, 'main', '{}')",
        (book_id,),
    )
    char_id = int(cur_c.lastrowid)
    cur_arc = raw.execute(
        "INSERT INTO plot_unit (book_id, parent_id, level, title, status, summary, summary_so_far, summary_stale) "
        "VALUES (?, NULL, 'arc', 'Arc Cũ 37', 'closed', 'Tóm tắt arc cũ', 'Arc tới nay cũ', 1)",
        (book_id,),
    )
    arc_id = int(cur_arc.lastrowid)
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        book_cols = {r[1] for r in conn.execute("PRAGMA table_info(book)").fetchall()}
        char_cols = {r[1] for r in conn.execute("PRAGMA table_info(character)").fetchall()}
        pu_cols = {r[1] for r in conn.execute("PRAGMA table_info(plot_unit)").fetchall()}
        assert "summary_so_far" in book_cols
        assert "now_text" in char_cols
        assert "summary_stale" not in pu_cols

        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "consolidation" in tables
        indexes = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        }
        assert "idx_consolidation_plot_unit_id" in indexes

        b_after = get_book(conn, book_id)
        assert b_after is not None
        assert b_after["summary_so_far"] == ""
        c_after = next(c for c in list_characters(conn, book_id) if c["id"] == char_id)
        assert c_after["now_text"] == ""
        pu_after = next(u for u in list_plot_units(conn, book_id) if u["id"] == arc_id)
        assert pu_after["title"] == "Arc Cũ 37"
        assert pu_after["summary"] == "Tóm tắt arc cũ"
        assert pu_after["summary_so_far"] == "Arc tới nay cũ"
        assert pu_after["consolidation_state"] == "none"
        assert "summary_stale" not in pu_after
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# l) C5: AI trả arc_so_far rỗng -> giữ arc.summary_so_far cũ, after_json không ghi arc
# ---------------------------------------------------------------------------


def test_l_empty_arc_so_far_keeps_existing_summary_so_far(tmp_path: Path) -> None:
    """l) C5: arc đã có summary_so_far='Cũ'; AI trả arc_so_far='' -> giữ 'Cũ'; after_json không có summary_so_far của arc."""
    conn = open_database(tmp_path / "case_c5.db")
    try:
        book_id = create_book(conn, "Sách C5")["id"]
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc C5"})
        conn.execute(
            "UPDATE plot_unit SET summary_so_far = ? WHERE id = ?",
            ("Cũ", arc["id"]),
        )
        act = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Hồi C5"},
        )
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Chữ chương 1.")
        conn.execute(
            "UPDATE chapter SET summary = 'S1.', summarized_chapter_version_id = ? WHERE id = ?",
            (ver1["id"], ch1["id"]),
        )
        conn.commit()
        close_plot_unit(conn, act["id"])

        transport, _ = _make_queued_transport(
            [
                {
                    "act_summary": "Tóm tắt hồi C5.",
                    "character_now": [],
                    "ledger_mismatch": [],
                    "arc_so_far": "",
                }
            ]
        )
        res = consolidate_plot_unit(
            conn, act["id"], config=_make_config(), transport=transport
        )
        assert res["summary"] == "Tóm tắt hồi C5."
        assert res["summary_so_far"] == "Cũ"

        units_after = list_plot_units(conn, book_id)
        arc_after = next(u for u in units_after if u["id"] == arc["id"])
        assert arc_after["summary_so_far"] == "Cũ"

        cons_rows = _get_consolidations(conn, act["id"])
        assert len(cons_rows) == 1
        after_obj = json.loads(cons_rows[0]["after_json"])
        assert str(arc["id"]) not in after_obj["plot_unit"]
        assert all(
            "summary_so_far" not in vals for vals in after_obj["plot_unit"].values()
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# m) C9: context_budget_chars.consolidate quá nhỏ -> ValueError và 400, không gọi AI
# ---------------------------------------------------------------------------


def test_m_consolidate_over_budget_raises_and_api_400_without_ai_call(
    tmp_path: Path,
) -> None:
    """m) C9: trần consolidate quá nhỏ -> build_consolidate_prompt báo ValueError, API -> 400, không gọi AI, DB không đổi."""
    transport, recorded = _make_queued_transport([])
    client, db_path = _make_auth_client(
        tmp_path, transport=transport, db_name="case_c9.db"
    )
    conn = open_database(db_path)
    try:
        book_id = create_book(conn, "Sách C9")["id"]
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc C9"})
        act = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Hồi C9"},
        )
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")
        long_summary = "Lan điều tra manh mối mới ở bến sông. " * 40
        conn.execute(
            "UPDATE chapter SET summary = ?, summarized_chapter_version_id = ? WHERE id = ?",
            (long_summary, ver1["id"], ch1["id"]),
        )
        conn.commit()
        close_plot_unit(conn, act["id"])

        tiny_preset = {
            **DEFAULT_PRESET,
            "context_budget_chars": {
                **DEFAULT_PRESET["context_budget_chars"],
                "consolidate": 500,
            },
        }
        with pytest.raises(ValueError):
            build_consolidate_prompt(conn, act["id"], tiny_preset)

        update_preset(conn, book_id, {"context_budget_chars": {"consolidate": 1000}})
        with pytest.raises(ValueError):
            build_consolidate_prompt(
                conn, act["id"], get_effective_preset(conn, book_id)
            )
        act_id = act["id"]
    finally:
        conn.close()

    r_400 = client.post(f"/api/plot_units/{act_id}/consolidate")
    assert r_400.status_code == 400
    assert recorded == []

    conn2 = open_database(db_path)
    try:
        assert _get_consolidations(conn2, act_id) == []
        act_after = next(
            u for u in list_plot_units(conn2, book_id) if u["id"] == act_id
        )
        assert act_after["summary"] == ""
        assert act_after["consolidation_state"] == "none"
    finally:
        conn2.close()


# ---------------------------------------------------------------------------
# n) P3: Đổi summary của chương trong hồi sau khi đã gộp arc -> hồi redo và arc redo
# ---------------------------------------------------------------------------


def test_n_changing_chapter_summary_marks_act_and_arc_redo(tmp_path: Path) -> None:
    """n) P3: Gộp hồi và gộp arc -> arc done; chỉ đổi summary của một chương trong hồi -> hồi redo và arc redo."""
    transport, _ = _make_queued_transport(
        [
            {
                "act_summary": "Tóm tắt hồi 1.",
                "character_now": [],
                "ledger_mismatch": [],
                "arc_so_far": "Arc tới nay.",
            },
            {
                "arc_summary": "Tóm tắt trọn Arc 1.",
                "book_so_far": "Toàn truyện tới nay.",
            },
        ]
    )
    client, db_path = _make_auth_client(
        tmp_path, transport=transport, db_name="case_p3.db"
    )
    conn = open_database(db_path)
    try:
        book_id = create_book(conn, "Sách P3")["id"]
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc P3"})
        act = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Hồi P3"},
        )
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Chữ chương 1.")
        conn.execute(
            "UPDATE chapter SET summary = 'Tóm tắt ban đầu.', summarized_chapter_version_id = ? WHERE id = ?",
            (ver1["id"], ch1["id"]),
        )
        conn.commit()
        close_plot_unit(conn, act["id"])
        close_plot_unit(conn, arc["id"])
        arc_id = arc["id"]
        act_id = act["id"]
        ch1_id = ch1["id"]
    finally:
        conn.close()

    assert client.post(f"/api/plot_units/{act_id}/consolidate").status_code == 200
    assert client.post(f"/api/plot_units/{arc_id}/consolidate").status_code == 200

    conn2 = open_database(db_path)
    try:
        units_done = list_plot_units(conn2, book_id)
        assert (
            next(u for u in units_done if u["id"] == act_id)["consolidation_state"]
            == "done"
        )
        assert (
            next(u for u in units_done if u["id"] == arc_id)["consolidation_state"]
            == "done"
        )

        conn2.execute(
            "UPDATE chapter SET summary = 'Tóm tắt mới sửa.' WHERE id = ?",
            (ch1_id,),
        )
        conn2.commit()

        units_redo = list_plot_units(conn2, book_id)
        assert (
            next(u for u in units_redo if u["id"] == act_id)["consolidation_state"]
            == "redo"
        )
        assert (
            next(u for u in units_redo if u["id"] == arc_id)["consolidation_state"]
            == "redo"
        )
    finally:
        conn2.close()


def test_o_get_character_now_and_api_endpoint(tmp_path: Path) -> None:
    """o) Thẻ 'hiện tại' get_character_now + GET /api/characters/{id}/now: chưa gộp, hồi A/B/C/D, người khác, now_text rỗng, undone, 404."""
    transport, _ = _make_queued_transport(
        [
            {
                "act_summary": "Tóm tắt hồi A.",
                "character_now": [
                    {"character": "C-1", "text": "Lan đang giữ chìa khóa."},
                ],
                "ledger_mismatch": [],
                "arc_so_far": "Arc sau hồi A.",
            },
            {
                "act_summary": "Tóm tắt hồi B lần 1.",
                "character_now": [],
                "ledger_mismatch": [],
                "arc_so_far": "Arc sau hồi B lần 1.",
            },
            {
                "act_summary": "Tóm tắt hồi B lần 2.",
                "character_now": [
                    {"character": "C-1", "text": "Lan đã tới bến tàu.\nChuẩn bị lên thuyền."},
                ],
                "ledger_mismatch": [],
                "arc_so_far": "Arc sau hồi B lần 2.",
            },
            {
                "act_summary": "Tóm tắt hồi C không tên.",
                "character_now": [
                    {"character": "C-1", "text": "Lan ở hồi chưa đặt tên."},
                ],
                "ledger_mismatch": [],
                "arc_so_far": "Arc sau hồi C.",
            },
            {
                "act_summary": "Tóm tắt hồi D chỉ có Minh.",
                "character_now": [
                    {"character": "C-2", "text": "Minh đang trực đêm."},
                ],
                "ledger_mismatch": [],
                "arc_so_far": "Arc sau hồi D.",
            },
        ]
    )
    client, db_path = _make_auth_client(
        tmp_path, transport=transport, db_name="case_char_now.db"
    )
    conn = open_database(db_path)
    try:
        book_id = create_book(conn, "Sách Hiện Tại")["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})
        assert lan["id"] == 1
        assert minh["id"] == 2

        # (a) Chưa có lần gộp nào
        assert get_character_now(conn, lan["id"]) == {
            "now_text": "",
            "plot_unit_id": None,
            "plot_unit_title": None,
        }

        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act_a = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Hồi A"},
        )
        act_b = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Hồi B"},
        )

        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act_a["id"])
        ver1 = save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")
        conn.execute(
            "UPDATE chapter SET summary = ?, summarized_chapter_version_id = ? WHERE id = ?",
            ("Tóm tắt chương 1.", ver1["id"], ch1["id"]),
        )

        ch2 = create_chapter(conn, book_id, "Chương 2")
        set_chapter_plot_unit(conn, ch2["id"], act_b["id"])
        ver2 = save_chapter_content(conn, ch2["id"], "Nội dung chương 2.")
        conn.execute(
            "UPDATE chapter SET summary = ?, summarized_chapter_version_id = ? WHERE id = ?",
            ("Tóm tắt chương 2.", ver2["id"], ch2["id"]),
        )
        conn.commit()

        close_plot_unit(conn, act_a["id"])
        conn.execute(
            "UPDATE plot_unit SET status = 'active' WHERE id = ?",
            (act_b["id"],),
        )
        conn.commit()
        close_plot_unit(conn, act_b["id"])

        # (b) Gộp hồi A có Lan
        consolidate_plot_unit(
            conn, act_a["id"], config=_make_config(), transport=transport
        )
        assert get_character_now(conn, lan["id"]) == {
            "now_text": "Lan đang giữ chìa khóa.",
            "plot_unit_id": act_a["id"],
            "plot_unit_title": "Hồi 1 · Hồi A (Arc 1)",
        }

        # (c) Gộp hồi B lần 1 không có Lan -> vẫn A; lần 2 có Lan -> B
        consolidate_plot_unit(
            conn, act_b["id"], config=_make_config(), transport=transport
        )
        assert get_character_now(conn, lan["id"]) == {
            "now_text": "Lan đang giữ chìa khóa.",
            "plot_unit_id": act_a["id"],
            "plot_unit_title": "Hồi 1 · Hồi A (Arc 1)",
        }

        consolidate_plot_unit(
            conn, act_b["id"], config=_make_config(), transport=transport
        )
        assert get_character_now(conn, lan["id"]) == {
            "now_text": "Lan đã tới bến tàu.\nChuẩn bị lên thuyền.",
            "plot_unit_id": act_b["id"],
            "plot_unit_title": "Hồi 2 · Hồi B (Arc 1)",
        }

        # (d) Đặt undone = 1 cho các hàng consolidation của B -> trả về A; now_text lấy từ bảng character
        conn.execute(
            "UPDATE consolidation SET undone = 1 WHERE plot_unit_id = ?",
            (act_b["id"],),
        )
        conn.commit()
        assert get_character_now(conn, lan["id"]) == {
            "now_text": "Lan đã tới bến tàu.\nChuẩn bị lên thuyền.",
            "plot_unit_id": act_a["id"],
            "plot_unit_title": "Hồi 1 · Hồi A (Arc 1)",
        }

        lan_id = lan["id"]
        act_a_id = act_a["id"]
        arc_id = arc["id"]
    finally:
        conn.close()

    # (e) API: 200 đúng ba khóa; character_id không có -> 404
    r_ok = client.get(f"/api/characters/{lan_id}/now")
    assert r_ok.status_code == 200
    assert r_ok.json() == {
        "now_text": "Lan đã tới bến tàu.\nChuẩn bị lên thuyền.",
        "plot_unit_id": act_a_id,
        "plot_unit_title": "Hồi 1 · Hồi A (Arc 1)",
    }

    r_404 = client.get("/api/characters/999999/now")
    assert r_404.status_code == 404

    conn2 = open_database(db_path)
    try:
        # (f) Hồi không đặt tên (title rỗng) thứ 3 trong Arc 1 -> 'Hồi 3 (Arc 1)'
        act_c = create_plot_unit(
            conn2,
            book_id,
            {"level": "act", "parent_id": arc_id, "title": ""},
        )
        ch3 = create_chapter(conn2, book_id, "Chương 3")
        set_chapter_plot_unit(conn2, ch3["id"], act_c["id"])
        ver3 = save_chapter_content(conn2, ch3["id"], "Nội dung chương 3.")
        conn2.execute(
            "UPDATE chapter SET summary = ?, summarized_chapter_version_id = ? WHERE id = ?",
            ("Tóm tắt chương 3.", ver3["id"], ch3["id"]),
        )
        conn2.execute(
            "UPDATE plot_unit SET status = 'active' WHERE id = ?",
            (act_c["id"],),
        )
        conn2.commit()
        close_plot_unit(conn2, act_c["id"])
        consolidate_plot_unit(
            conn2, act_c["id"], config=_make_config(), transport=transport
        )
        assert get_character_now(conn2, lan_id) == {
            "now_text": "Lan ở hồi chưa đặt tên.",
            "plot_unit_id": act_c["id"],
            "plot_unit_title": "Hồi 3 (Arc 1)",
        }

        # (g) Lần gộp mới nhất chỉ chứa người khác (Minh) -> vẫn trả về hồi cũ hơn có Lan (act_c)
        act_d = create_plot_unit(
            conn2,
            book_id,
            {"level": "act", "parent_id": arc_id, "title": "Hồi D"},
        )
        ch4 = create_chapter(conn2, book_id, "Chương 4")
        set_chapter_plot_unit(conn2, ch4["id"], act_d["id"])
        ver4 = save_chapter_content(conn2, ch4["id"], "Nội dung chương 4.")
        conn2.execute(
            "UPDATE chapter SET summary = ?, summarized_chapter_version_id = ? WHERE id = ?",
            ("Tóm tắt chương 4.", ver4["id"], ch4["id"]),
        )
        conn2.execute(
            "UPDATE plot_unit SET status = 'active' WHERE id = ?",
            (act_d["id"],),
        )
        conn2.commit()
        close_plot_unit(conn2, act_d["id"])
        consolidate_plot_unit(
            conn2, act_d["id"], config=_make_config(), transport=transport
        )
        assert get_character_now(conn2, lan_id) == {
            "now_text": "Lan ở hồi chưa đặt tên.",
            "plot_unit_id": act_c["id"],
            "plot_unit_title": "Hồi 3 (Arc 1)",
        }

        # (h) Có lần gộp nhưng character.now_text đặt '' bằng SQL -> hai ô sau là None
        conn2.execute(
            "UPDATE character SET now_text = '' WHERE id = ?",
            (lan_id,),
        )
        conn2.commit()
        assert get_character_now(conn2, lan_id) == {
            "now_text": "",
            "plot_unit_id": None,
            "plot_unit_title": None,
        }
    finally:
        conn2.close()


def test_p_check_consolidate_uses_cs1_for_non_dict_and_missing_keys() -> None:
    """p) check_consolidate trả mã CS1 cho đầu vào không phải đối tượng và thiếu khóa ở cả act lẫn arc."""
    for level in ("act", "arc"):
        for bad_input in (None, [], "chuỗi", 123):
            errs = check_consolidate(bad_input, level)
            assert len(errs) == 1
            assert errs[0]["code"] == "CS1"

    act_missing_errs = check_consolidate({}, "act")
    assert len(act_missing_errs) == 4
    assert all(e["code"] == "CS1" for e in act_missing_errs)

    arc_missing_errs = check_consolidate({}, "arc")
    assert len(arc_missing_errs) == 2
    assert all(e["code"] == "CS1" for e in arc_missing_errs)


def test_l39_get_character_now_latest_consolidation_other_char_and_missing_act(
    tmp_path: Path,
) -> None:
    """L39: get_character_now khi lần gộp mới nhất chỉ có người khác và khi hồi không còn."""
    conn = open_database(tmp_path / "l39_now.db")
    try:
        book_id = create_book(conn, "Sách L39")["id"]
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act1 = create_plot_unit(
            conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi 1"}
        )
        act2 = create_plot_unit(
            conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi 2"}
        )
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "main"})

        # Ca 1: Lần gộp mới nhất chỉ có Minh, còn Lan có now_text nhưng không nằm trong lần gộp nào -> plot_unit_* là None
        conn.execute(
            "UPDATE character SET now_text = 'Lan đang chờ tin.' WHERE id = ?",
            (lan["id"],),
        )
        conn.execute(
            "INSERT INTO consolidation (book_id, plot_unit_id, level, before_json, after_json, input_json, undone, created_at) "
            "VALUES (?, ?, 'act', '{}', ?, '{}', 0, '2026-11-25T00:00:00Z')",
            (
                book_id,
                act2["id"],
                json.dumps(
                    {"character": {str(minh["id"]): "Minh mới rời bến."}},
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()
        assert get_character_now(conn, lan["id"]) == {
            "now_text": "Lan đang chờ tin.",
            "plot_unit_id": None,
            "plot_unit_title": None,
        }

        # Ca 2: Lan có trong lần gộp của act1, nhưng act1 bị xóa khỏi plot_unit -> trả plot_unit_id=None, plot_unit_title=None
        conn.execute(
            "INSERT INTO consolidation (book_id, plot_unit_id, level, before_json, after_json, input_json, undone, created_at) "
            "VALUES (?, ?, 'act', '{}', ?, '{}', 0, '2026-11-25T00:01:00Z')",
            (
                book_id,
                act1["id"],
                json.dumps(
                    {"character": {str(lan["id"]): "Lan đang chờ tin."}},
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("DELETE FROM plot_unit WHERE id = ?", (act1["id"],))
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.commit()
        assert get_character_now(conn, lan["id"]) == {
            "now_text": "Lan đang chờ tin.",
            "plot_unit_id": None,
            "plot_unit_title": None,
        }
    finally:
        conn.close()
