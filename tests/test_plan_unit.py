"""Bộ kiểm thử cho vai plan_unit (bản 2), cast_json, gói outline và cảnh báo cast_absent (GD7-NV10 & GD7-NV10b)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import save_config
from app.context_pack import build_context_pack
from app.main import create_app
from app.pipeline import (
    accept_plan_item,
    build_plan_unit_prompt,
    create_writing_run,
    dismiss_plan_item,
    get_last_plan_suggestion,
    list_writing_steps,
    suggest_plot_unit_plan,
)
from app.pipeline.plan_unit import _PlanUnitAIError
from app.preset import DEFAULT_PRESET
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.world import (
    close_plot_unit,
    create_character,
    create_foreshadow,
    create_plot_thread,
    create_plot_unit,
    create_story_fact,
    delete_character,
    list_foreshadows,
    list_plot_units,
    set_chapter_plot_unit,
    set_character_knowledge,
    update_character,
    update_foreshadow,
    update_plot_unit,
    update_setting_profile,
)
from tests.beats_helpers import make_beat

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
    replies: list[dict[str, Any] | str],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queue = list(replies)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise httpx.ConnectError("Hết phản hồi giả.", request=request)
        item = queue.pop(0)
        text = item if isinstance(item, str) else item.get("content", "")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            },
        )

    return httpx.MockTransport(_handler), recorded


def test_a_split_arc_accept_first_act(tmp_path: Path) -> None:
    """a) Việc A: nhận hồi đầu tạo plot_unit level=act, parent_id=arc, status=planned, đúng stage_notes/cast_json và lưu created_plot_unit_id."""
    conn = open_database(tmp_path / "a.db")
    try:
        book = create_book(conn, "Sách A")
        c1 = create_character(conn, book["id"], {"name": "An", "tier": "main"})
        c2 = create_character(conn, book["id"], {"name": "Bình", "tier": "support"})
        c3 = create_character(conn, book["id"], {"name": "Cường", "tier": "extra"})
        arc = create_plot_unit(
            conn,
            book["id"],
            {"level": "arc", "title": "Arc mở", "purpose": "Khởi đầu hành trình"},
        )

        ai_reply = {
            "acts": [
                {
                    "title": "Hồi 1: Ra khơi",
                    "purpose": "Rời làng",
                    "end_state": "Lên thuyền",
                    "turn": "Bão lớn ập tới",
                    "planned_chapters": 10,
                    "stages": ["Gặp thuyền trưởng", "Xuống bến", "Ra khơi"],
                    "cast": {
                        "focus": [f"C-{c1['id']}"],
                        "may_appear": [c2["id"]],
                        "absent": [str(c3["id"])],
                    },
                    "hidden_threads": [
                        {
                            "debt": None,
                            "label": "Bản đồ rách",
                            "content": "Tấm bản đồ thiếu một góc",
                            "action": "open",
                            "category": "foreshadow",
                            "seed": {"ref": f"C-{c1['id']}", "detail": "An giữ tấm bản đồ"},
                            "twist": None,
                        }
                    ],
                }
            ],
            "close_in_this_arc": {"threads": [], "debts": []},
        }
        transport, _ = _make_queued_transport([json.dumps(ai_reply, ensure_ascii=False)])
        saved = suggest_plot_unit_plan(
            conn, arc["id"], config=_make_config(), transport=transport
        )
        assert saved["task"] == "split_arc"
        assert saved["acts"][0]["state"] == "pending"

        res = accept_plan_item(
            conn,
            arc["id"],
            {"kind": "act", "index": 0},
            {"title": "Hồi 1: Vượt sóng", "planned_chapters": 12},
        )
        assert res["acts"][0]["state"] == "accepted"
        created_act = res["created"]
        assert res["acts"][0]["created_plot_unit_id"] == created_act["id"]
        assert created_act["level"] == "act"
        assert created_act["parent_id"] == arc["id"]
        assert created_act["status"] == "planned"
        assert created_act["title"] == "Hồi 1: Vượt sóng"
        assert created_act["planned_chapters"] == 12
        assert created_act["stage_notes"] == "Gặp thuyền trưởng\nXuống bến\nRa khơi"
        assert created_act["cast_json"] == {
            "focus": [c1["id"]],
            "may_appear": [c2["id"]],
            "absent": [c3["id"]],
        }

        units = list_plot_units(conn, book["id"])
        assert any(u["id"] == created_act["id"] for u in units)
    finally:
        conn.close()


def test_b_dismiss_plan_item_does_not_write_and_blocks_reaccept(tmp_path: Path) -> None:
    """b) Bỏ qua một hồi -> không đổi số hàng plot_unit/foreshadow; state=dismissed; nhận lại -> ValueError/400."""
    conn = open_database(tmp_path / "b.db")
    try:
        book = create_book(conn, "Sách B")
        c1 = create_character(conn, book["id"], {"name": "An", "tier": "main"})
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc B"})

        ai_reply = {
            "acts": [
                {
                    "title": "Hồi bị bỏ",
                    "purpose": "P",
                    "end_state": "E",
                    "turn": "T",
                    "planned_chapters": 8,
                    "stages": ["S1"],
                    "cast": {"focus": [c1["id"]], "may_appear": [], "absent": []},
                    "hidden_threads": [],
                }
            ],
            "close_in_this_arc": {"threads": [], "debts": []},
        }
        transport, _ = _make_queued_transport([json.dumps(ai_reply, ensure_ascii=False)])
        suggest_plot_unit_plan(conn, arc["id"], config=_make_config(), transport=transport)

        before_units = len(list_plot_units(conn, book["id"]))
        before_debts = len(list_foreshadows(conn, book["id"]))

        dismissed = dismiss_plan_item(conn, arc["id"], {"kind": "act", "index": 0})
        assert dismissed["acts"][0]["state"] == "dismissed"
        assert len(list_plot_units(conn, book["id"])) == before_units
        assert len(list_foreshadows(conn, book["id"])) == before_debts

        with pytest.raises(ValueError, match="đã nhận hoặc đã bỏ qua"):
            accept_plan_item(conn, arc["id"], {"kind": "act", "index": 0}, {})
    finally:
        conn.close()


def test_c_retry_once_and_fail_preserves_old_suggestion(tmp_path: Path) -> None:
    """c) JSON hỏng lần 1, đúng lần 2 -> 2 lần gọi AI, có bản lưu; hỏng cả 2 -> lỗi, giữ bản cũ."""
    conn = open_database(tmp_path / "c.db")
    try:
        book = create_book(conn, "Sách C")
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc C"})

        good_reply = {
            "acts": [
                {
                    "title": "Hồi chuẩn",
                    "purpose": "Mục đích",
                    "end_state": "Kết",
                    "turn": "Ngoặt",
                    "planned_chapters": 9,
                    "stages": ["Chặng 1", "Chặng 2"],
                }
            ]
        }
        t_retry, rec_retry = _make_queued_transport(
            ["{không phải json", json.dumps(good_reply, ensure_ascii=False)]
        )
        saved = suggest_plot_unit_plan(
            conn, arc["id"], config=_make_config(), transport=t_retry
        )
        assert len(rec_retry) == 2
        assert saved["acts"][0]["title"] == "Hồi chuẩn"

        # Hỏng khuôn cả 2 lần -> _PlanUnitAIError, bản cũ giữ nguyên
        t_fail, rec_fail = _make_queued_transport(
            [json.dumps({"acts": []}), json.dumps({"acts": [{"title": ""}]})]
        )
        with pytest.raises(_PlanUnitAIError):
            suggest_plot_unit_plan(
                conn, arc["id"], config=_make_config(), transport=t_fail
            )
        assert len(rec_fail) == 2
        current_saved = get_last_plan_suggestion(conn, arc["id"])
        assert current_saved == saved
    finally:
        conn.close()


def test_d_filtering_invalid_ids_cast_overlap_debt_and_turn_stage(tmp_path: Path) -> None:
    """d) Lọc: bỏ id nhân vật không có; người ở focus & absent -> chỉ may_appear; debt đóng -> mới hoặc bỏ; turn_stage=1 -> null."""
    conn = open_database(tmp_path / "d.db")
    try:
        book = create_book(conn, "Sách D")
        c1 = create_character(conn, book["id"], {"name": "An", "tier": "main"})
        c2 = create_character(conn, book["id"], {"name": "Bình", "tier": "support"})
        c_del = create_character(conn, book["id"], {"name": "Đã xóa", "tier": "extra"})
        delete_character(conn, c_del["id"])

        debt_open = create_foreshadow(
            conn, book["id"], {"label": "Nợ mở", "content": "Nội dung mở"}
        )
        debt_closed = create_foreshadow(
            conn,
            book["id"],
            {"label": "Nợ xong", "content": "Nội dung xong", "status": "resolved"},
        )
        thread_open = create_plot_thread(conn, book["id"], {"title": "Tuyến mở", "status": "active"})
        thread_closed = create_plot_thread(
            conn, book["id"], {"title": "Tuyến đóng", "status": "done"}
        )

        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc D"})
        act = create_plot_unit(
            conn, book["id"], {"level": "act", "parent_id": arc["id"], "title": "Hồi D"}
        )

        # Kiểm việc A lọc cast, hidden_threads, close_in_this_arc
        reply_a = {
            "acts": [
                {
                    "title": "Hồi lọc",
                    "stages": ["S1", ""],
                    "cast": {
                        "focus": [c1["id"], 99999, c_del["id"]],
                        "may_appear": [c2["id"]],
                        "absent": [f"C-{c1['id']}"],
                    },
                    "hidden_threads": [
                        {
                            "debt": f"D-{debt_closed['id']}",
                            "label": "Nợ thay thế",
                            "content": "Nội dung mới thay thế",
                            "action": "invalid_act",
                            "category": "foreshadow",
                            "seed": {"ref": f"C-{c1['id']}", "detail": "An chứng kiến"},
                        },
                        {
                            "debt": debt_closed["id"],
                            "label": "",
                            "content": "Thiếu nhãn",
                            "action": "open",
                            "category": "foreshadow",
                            "seed": {"ref": f"C-{c1['id']}", "detail": "An giữ"},
                        },
                        {
                            "debt": debt_open["id"],
                            "label": "",
                            "content": "",
                            "action": "resolve",
                            "category": "secret",
                            "seed": None,
                        },
                    ],
                }
            ],
            "close_in_this_arc": {
                "threads": [f"T-{thread_open['id']}", thread_closed["id"], 88888],
                "debts": [debt_open["id"], debt_closed["id"]],
            },
        }
        t_a, _ = _make_queued_transport([json.dumps(reply_a, ensure_ascii=False)])
        saved_a = suggest_plot_unit_plan(
            conn, arc["id"], config=_make_config(), transport=t_a
        )
        act_out = saved_a["acts"][0]
        assert act_out["stages"] == ["S1"]
        assert act_out["cast"] == {
            "focus": [],
            "may_appear": [c2["id"], c1["id"]],
            "absent": [],
        }
        hts = act_out["hidden_threads"]
        assert len(hts) == 2
        assert hts[0]["debt"] is None
        assert hts[0]["label"] == "Nợ thay thế"
        assert hts[0]["action"] == "open"
        assert hts[1]["debt"] == debt_open["id"]
        assert hts[1]["action"] == "resolve"
        assert saved_a["invalid_item_count"] == 1
        assert saved_a["close_in_this_arc"] == {
            "threads": [thread_open["id"]],
            "debts": [debt_open["id"]],
        }

        # Kiểm việc B turn_stage = 1 -> null
        reply_b = {
            "stages": ["Chặng 1", "Chặng 2", "Chặng 3"],
            "turn_stage": 1,
            "cast": {"focus": [c1["id"]], "may_appear": [], "absent": [c1["id"]]},
            "hidden_threads": [],
        }
        t_b, _ = _make_queued_transport([json.dumps(reply_b, ensure_ascii=False)])
        saved_b = suggest_plot_unit_plan(
            conn, act["id"], config=_make_config(), transport=t_b
        )
        assert saved_b["task"] == "split_act"
        assert saved_b["stages"]["turn_stage"] is None
        assert saved_b["cast"]["focus"] == []
        assert saved_b["cast"]["may_appear"] == [c1["id"]]
    finally:
        conn.close()


def test_e_accept_hidden_thread_new_and_upgrade_minor(tmp_path: Path) -> None:
    """e) Mạch ngầm: nhận mục mới -> nợ major, open, chưa gieo; nhận mục trỏ nợ minor -> nâng major không tạo mới."""
    conn = open_database(tmp_path / "e.db")
    try:
        book = create_book(conn, "Sách E")
        minor_debt = create_foreshadow(
            conn,
            book["id"],
            {"label": "Khăn tay cũ", "content": "Chiếc khăn dính mực", "weight": "minor"},
        )
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc E"})

        reply = {
            "acts": [
                {
                    "title": "Hồi E",
                    "stages": ["Chặng 1"],
                    "hidden_threads": [
                        {
                            "debt": None,
                            "label": "Bức thư mật",
                            "content": "Thư giấu trong ngăn kéo",
                            "action": "open",
                            "category": "secret",
                            "seed": {
                                "ref": f"D-{minor_debt['id']}",
                                "detail": "Khăn tay dính mực dẫn tới ngăn kéo",
                            },
                        },
                        {
                            "debt": minor_debt["id"],
                            "label": "",
                            "content": "",
                            "action": "resolve",
                            "category": "foreshadow",
                            "seed": None,
                        },
                    ],
                }
            ]
        }
        t, _ = _make_queued_transport([json.dumps(reply, ensure_ascii=False)])
        suggest_plot_unit_plan(conn, arc["id"], config=_make_config(), transport=t)

        # Nhận hồi trước rồi mới nhận mạch ngầm của hồi đó
        act_res = accept_plan_item(conn, arc["id"], {"kind": "act", "index": 0}, {})
        created_act_id = act_res["acts"][0]["created_plot_unit_id"]

        # Nhận mục mới (index 0)
        res_new = accept_plan_item(
            conn,
            arc["id"],
            {"kind": "hidden_thread", "act_index": 0, "index": 0},
            {"label": "Phong thư sáp", "content": "Nội dung thư sáp"},
        )
        new_debt = res_new["created"]
        assert new_debt["weight"] == "major"
        assert new_debt["status"] == "open"
        assert new_debt["planted_chapter_number"] is None
        assert new_debt["label"] == "Phong thư sáp"
        assert new_debt["content"] == "Nội dung thư sáp"
        assert res_new["acts"][0]["hidden_threads"][0]["state"] == "accepted"
        assert (
            conn.execute(
                "SELECT planned_plot_unit_id FROM foreshadow WHERE id = ?",
                (new_debt["id"],),
            ).fetchone()[0]
            == created_act_id
        )

        # Nhận mục trỏ nợ minor (index 1) -> nâng thành major, tổng số nợ không đổi
        before_count = len(list_foreshadows(conn, book["id"]))
        res_up = accept_plan_item(
            conn,
            arc["id"],
            {"kind": "hidden_thread", "act_index": 0, "index": 1},
            {},
        )
        assert res_up["created"]["id"] == minor_debt["id"]
        assert res_up["created"]["weight"] == "major"
        assert len(list_foreshadows(conn, book["id"])) == before_count
        assert (
            conn.execute(
                "SELECT planned_plot_unit_id FROM foreshadow WHERE id = ?",
                (minor_debt["id"],),
            ).fetchone()[0]
            == created_act_id
        )
    finally:
        conn.close()


def test_f_split_act_accept_stages_turn_stage_and_cast(tmp_path: Path) -> None:
    """f) Việc B: nhận stages với turn_stage=2 -> stage_notes có đuôi ' (điểm ngoặt)' ở dòng 2; nhận cast -> cast_json đúng."""
    conn = open_database(tmp_path / "f.db")
    try:
        book = create_book(conn, "Sách F")
        c1 = create_character(conn, book["id"], {"name": "An", "tier": "main"})
        c2 = create_character(conn, book["id"], {"name": "Bình", "tier": "support"})
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc F"})
        act = create_plot_unit(
            conn, book["id"], {"level": "act", "parent_id": arc["id"], "title": "Hồi F"}
        )

        reply = {
            "stages": ["Thăm dò", "Đối mặt sự thật", "Rút lui"],
            "turn_stage": 2,
            "cast": {
                "focus": [c1["id"]],
                "may_appear": [],
                "absent": [c2["id"]],
            },
            "hidden_threads": [],
        }
        t, _ = _make_queued_transport([json.dumps(reply, ensure_ascii=False)])
        saved = suggest_plot_unit_plan(conn, act["id"], config=_make_config(), transport=t)
        assert saved["stages"]["turn_stage"] == 2

        res_stages = accept_plan_item(
            conn,
            act["id"],
            {"kind": "stages"},
            {"stages": ["Thăm dò", "Đối mặt sự thật", "Rút lui"], "turn_stage": 2},
        )
        assert res_stages["stages"]["state"] == "accepted"
        assert res_stages["created"]["stage_notes"] == (
            "Thăm dò\nĐối mặt sự thật (điểm ngoặt)\nRút lui"
        )

        res_cast = accept_plan_item(conn, act["id"], {"kind": "cast"}, {})
        assert res_cast["cast"]["state"] == "accepted"
        assert res_cast["created"]["cast_json"] == {
            "focus": [c1["id"]],
            "may_appear": [],
            "absent": [c2["id"]],
        }
    finally:
        conn.close()


def test_g_prompt_sections_order_summaries_and_truncation(tmp_path: Path) -> None:
    """g) Đầu vào đủ khối P4 đúng thứ tự; tóm tắt toàn truyện dùng one_line của chương chưa đóng hồi/arc; cắt chương cũ nhất trước."""
    conn = open_database(tmp_path / "g.db")
    try:
        book = create_book(conn, "Sách G")
        create_character(
            conn, book["id"], {"name": "An", "tier": "main", "core_json": {"identity": "Thợ rèn"}}
        )
        arc = create_plot_unit(
            conn,
            book["id"],
            {
                "level": "arc",
                "title": "Arc đang viết",
                "purpose": "Tìm kiếm báu vật",
                "planned_chapters": 20,
            },
        )
        act_closed = create_plot_unit(
            conn, book["id"], {"level": "act", "parent_id": arc["id"], "title": "Hồi đã xong"}
        )
        act_open = create_plot_unit(
            conn, book["id"], {"level": "act", "parent_id": arc["id"], "title": "Hồi hiện tại"}
        )
        conn.execute("UPDATE plot_unit SET status = 'active' WHERE id IN (?, ?)", (arc["id"], act_closed["id"]))
        conn.commit()

        ch1 = create_chapter(conn, book["id"], "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act_closed["id"])
        save_chapter_content(conn, ch1["id"], "Nội dung chương 1")
        conn.execute("UPDATE chapter SET one_line = 'Tóm tắt một dòng C1' WHERE id = ?", (ch1["id"],))

        ch2 = create_chapter(conn, book["id"], "Chương 2")
        set_chapter_plot_unit(conn, ch2["id"], act_open["id"])
        save_chapter_content(conn, ch2["id"], "Nội dung chương 2")
        conn.execute("UPDATE chapter SET one_line = 'Tóm tắt một dòng C2' WHERE id = ?", (ch2["id"],))

        ch3 = create_chapter(conn, book["id"], "Chương 3")
        set_chapter_plot_unit(conn, ch3["id"], act_open["id"])
        save_chapter_content(conn, ch3["id"], "Nội dung chương 3")
        conn.execute("UPDATE chapter SET one_line = 'Tóm tắt một dòng C3' WHERE id = ?", (ch3["id"],))
        conn.commit()

        # Khi chưa đóng hồi nào -> cả C1, C2, C3 có trong Tóm tắt toàn truyện
        prompt_all_open = build_plan_unit_prompt(conn, arc["id"], DEFAULT_PRESET)
        expected_headers = [
            "## Mật độ cốt truyện",
            "## Tuyến và nợ truyện đang mở",
            "## Nhân vật chính",
            "## Danh sách nhân vật",
            "## Việc lần này",
            "## Tóm tắt toàn truyện",
            "## Arc của tác giả",
        ]
        positions = [prompt_all_open.index(h) for h in expected_headers]
        assert positions == sorted(positions)
        assert "- Chương 1: Tóm tắt một dòng C1" in prompt_all_open
        assert "- Chương 2: Tóm tắt một dòng C2" in prompt_all_open
        assert "- Chương 3: Tóm tắt một dòng C3" in prompt_all_open

        # Đóng act_closed và có summary -> C1 không còn dòng one_line riêng nữa
        close_plot_unit(conn, act_closed["id"])
        conn.execute(
            "UPDATE plot_unit SET summary = 'Tổng kết hồi đầu.' WHERE id = ?",
            (act_closed["id"],),
        )
        conn.commit()
        prompt_after_close = build_plan_unit_prompt(conn, arc["id"], DEFAULT_PRESET)
        assert "- Hồi 1 (arc 1): Hồi đã xong: Tổng kết hồi đầu." in prompt_after_close
        assert "- Chương 1: Tóm tắt một dòng C1" not in prompt_after_close
        assert "- Chương 2: Tóm tắt một dòng C2" in prompt_after_close

        # Việc B trên act_open có thêm ## Kế hoạch của hồi
        prompt_b = build_plan_unit_prompt(conn, act_open["id"], DEFAULT_PRESET)
        assert "## Kế hoạch của hồi" in prompt_b
        assert prompt_b.index("## Arc của tác giả") < prompt_b.index("## Kế hoạch của hồi")

        # Vượt trần 10.000 ở khối 4+5 -> bỏ chương cũ nhất trước, chương mới nhất còn
        long_line = "X" * 5500
        ch4 = create_chapter(conn, book["id"], "Chương 4")
        set_chapter_plot_unit(conn, ch4["id"], act_open["id"])
        save_chapter_content(conn, ch4["id"], "Nội dung C4")
        conn.execute("UPDATE chapter SET one_line = ? WHERE id = ?", ("C4_" + long_line, ch4["id"]))

        ch5 = create_chapter(conn, book["id"], "Chương 5")
        set_chapter_plot_unit(conn, ch5["id"], act_open["id"])
        save_chapter_content(conn, ch5["id"], "Nội dung C5")
        conn.execute("UPDATE chapter SET one_line = ? WHERE id = ?", ("C5_" + long_line, ch5["id"]))

        ch6 = create_chapter(conn, book["id"], "Chương 6")
        set_chapter_plot_unit(conn, ch6["id"], act_open["id"])
        save_chapter_content(conn, ch6["id"], "Nội dung C6")
        conn.execute("UPDATE chapter SET one_line = 'CHUONG_MOI_NHAT' WHERE id = ?", (ch6["id"],))
        conn.commit()

        prompt_cut = build_plan_unit_prompt(conn, arc["id"], DEFAULT_PRESET)
        assert "- Chương 2: Tóm tắt một dòng C2" not in prompt_cut
        assert "- Chương 6: CHUONG_MOI_NHAT" in prompt_cut
    finally:
        conn.close()


def test_h_closed_unit_rejected_without_ai_call(tmp_path: Path) -> None:
    """h) Arc / hồi đã đóng -> ValueError / 400 và không gọi AI."""
    db_path = tmp_path / "h.db"
    cfg_path = tmp_path / "config.toml"
    app = create_app(db_path, config_path=cfg_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    save_config(_make_config(), cfg_path)

    book_id = client.post("/api/books", json={"title": "Sách H"}).json()["id"]
    conn = open_database(db_path)
    try:
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc đóng"})
        act = create_plot_unit(
            conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi đóng"}
        )
        conn.execute("UPDATE plot_unit SET status = 'active' WHERE id IN (?, ?)", (arc["id"], act["id"]))
        conn.commit()
        close_plot_unit(conn, act["id"])
        close_plot_unit(conn, arc["id"])

        transport, recorded = _make_queued_transport(["{}"])
        app.state.ai_transport = transport

        with pytest.raises(ValueError, match="đã đóng"):
            suggest_plot_unit_plan(conn, arc["id"], config=_make_config(), transport=transport)
        assert len(recorded) == 0

        r_arc = client.post(f"/api/plot_units/{arc['id']}/plan_suggestion")
        r_act = client.post(f"/api/plot_units/{act['id']}/plan_suggestion")
        assert r_arc.status_code == 400
        assert r_act.status_code == 400
        assert len(recorded) == 0
    finally:
        conn.close()


def test_i_outline_pack_cast_json_and_null_parity(tmp_path: Path) -> None:
    """i) Gói outline: absent không vào khối nhân vật (nhưng giữ ở người nối sổ); may_appear chính 1 dòng; focus extra đầy đủ; pov luôn đầy đủ; NULL như cũ."""
    conn = open_database(tmp_path / "i.db")
    try:
        book = create_book(conn, "Sách I")
        pov_char = create_character(
            conn, book["id"], {"name": "Lan POV", "tier": "main", "core_json": {"identity": "Nữ chính"}}
        )
        main_may = create_character(
            conn, book["id"], {"name": "Hùng May", "tier": "main", "core_json": {"identity": "Sư huynh"}}
        )
        extra_focus = create_character(
            conn, book["id"], {"name": "Tý Focus", "tier": "extra", "core_json": {"snapshot": "Thư đồng"}}
        )
        abs_no_debt = create_character(
            conn, book["id"], {"name": "Khách Vắng", "tier": "main", "core_json": {"identity": "Người đi xa"}}
        )
        abs_with_debt = create_character(
            conn, book["id"], {"name": "Lão Nợ", "tier": "support", "core_json": {"identity": "Chủ tiệm"}}
        )
        update_setting_profile(conn, book["id"], {"pov_character_id": pov_char["id"]})
        create_foreshadow(
            conn,
            book["id"],
            {
                "label": "Món nợ cũ",
                "content": "Lão Nợ còn giữ khế ước",
                "holder_character_id": abs_with_debt["id"],
            },
        )

        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc I"})
        act = create_plot_unit(
            conn, book["id"], {"level": "act", "parent_id": arc["id"], "title": "Hồi I"}
        )
        ch = create_chapter(conn, book["id"], "Chương 1")
        set_chapter_plot_unit(conn, ch["id"], act["id"])

        # Trước khi có cast_json
        pack_before = build_context_pack(conn, ch["id"], "outline")
        assert "## Nhân vật\n" in pack_before["text"]

        # Gắn cast_json
        update_plot_unit(
            conn,
            act["id"],
            {
                "cast_json": {
                    "focus": [extra_focus["id"]],
                    "may_appear": [main_may["id"]],
                    "absent": [pov_char["id"], abs_no_debt["id"], abs_with_debt["id"]],
                }
            },
        )
        pack_cast = build_context_pack(conn, ch["id"], "outline")
        chars_block = pack_cast["text"].split("## Nhân vật\n", 1)[1].split("## Bây giờ\n", 1)[0]

        # Phân tách hai phần ## Nhân vật và ## Người khác đã có trong truyện
        main_section, extra_section = chars_block.split("## Người khác đã có trong truyện", 1)

        # POV dù ở absent vẫn mục đầy đủ trong ## Nhân vật
        assert f"- C-{pov_char['id']} Lan POV" in main_section
        assert "Nữ chính" in main_section
        # extra trong focus được mục đầy đủ trong ## Nhân vật
        assert f"- C-{extra_focus['id']} Tý Focus" in main_section
        assert "Thư đồng" in main_section
        # main trong may_appear chỉ 1 dòng ở khối phụ, không ở ## Nhân vật
        assert f"C-{main_may['id']} Hùng May" not in main_section
        assert f"- C-{main_may['id']} Hùng May\n" in extra_section or extra_section.endswith(
            f"- C-{main_may['id']} Hùng May"
        )
        # absent không có nợ bị loại khỏi cả hai khối
        assert f"C-{abs_no_debt['id']} Khách Vắng" not in chars_block
        # absent có nợ đang mang vẫn 1 dòng ở người nối sổ
        assert f"C-{abs_with_debt['id']} Lão Nợ" not in main_section
        assert f"- C-{abs_with_debt['id']} Lão Nợ" in extra_section

        # Xóa cast_json về NULL -> gói giống hệt trước khi đặt cast_json
        update_plot_unit(conn, act["id"], {"cast_json": None})
        pack_reset = build_context_pack(conn, ch["id"], "outline")
        assert pack_reset["text"] == pack_before["text"]
    finally:
        conn.close()


def test_j_outline_warning_cast_absent_does_not_block(tmp_path: Path) -> None:
    """j) Cảnh báo cast_absent: người absent xuất hiện trong present -> có cảnh báo nhưng vẫn tới bước duyệt."""
    conn = open_database(tmp_path / "j.db")
    try:
        book = create_book(conn, "Sách J")
        c_ok = create_character(conn, book["id"], {"name": "An", "tier": "main"})
        c_abs = create_character(conn, book["id"], {"name": "Vắng Mặt", "tier": "support"})
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc J"})
        act_no_cast = create_plot_unit(
            conn, book["id"], {"level": "act", "parent_id": arc["id"], "title": "Hồi không cast"}
        )
        act_with_cast = create_plot_unit(
            conn,
            book["id"],
            {
                "level": "act",
                "parent_id": arc["id"],
                "title": "Hồi có cast",
                "cast_json": {"focus": [c_ok["id"]], "may_appear": [], "absent": [c_abs["id"]]},
            },
        )
        ch1 = create_chapter(conn, book["id"], "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act_no_cast["id"])
        ch2 = create_chapter(conn, book["id"], "Chương 2")
        set_chapter_plot_unit(conn, ch2["id"], act_with_cast["id"])

        life_beat = make_beat("An ngồi uống trà bên hiên nhà.", actors=[f"C-{c_ok['id']}"])
        outline_obj = {
            "chapter_goal": "An trò chuyện trong sân.",
            "time_plan": {"gap_days": 0, "certainty": "exact", "note": "Liên tiếp"},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "morning",
                    "location": "Sân nhà",
                    "pov": f"C-{c_ok['id']}",
                    "present": [f"C-{c_ok['id']}", f"C-{c_abs['id']}"],
                    "purpose": "Mở cảnh",
                    "beats": [dict(life_beat) for _ in range(4)],
                },
                {
                    "scene_index": 2,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "afternoon",
                    "location": "Phòng khách",
                    "pov": f"C-{c_ok['id']}",
                    "present": [f"C-{c_ok['id']}"],
                    "purpose": "Đóng cảnh",
                    "beats": [dict(life_beat) for _ in range(4)],
                },
            ],
            "ends_on": {"kind": "hình ảnh", "text": "Bóng nắng nghiêng qua thềm."},
            "recall_queries": [],
            "proposals": {
                "new_characters": [],
                "new_threads": [],
                "new_debts": [],
                "new_facts": [],
                "closes_act": False,
            },
        }

        t1, _ = _make_queued_transport([json.dumps(outline_obj, ensure_ascii=False)])
        run1 = create_writing_run(conn, ch1["id"], "Ch1", config=_make_config(), transport=t1)
        assert run1["status"] == "awaiting_outline_approval"
        step1 = [s for s in list_writing_steps(conn, chapter_id=ch1["id"]) if s["writing_run_id"] == run1["id"]][0]
        assert not [w for w in step1["gate_results_json"][0]["warnings"] if w["code"] == "cast_absent"]

        t2, _ = _make_queued_transport([json.dumps(outline_obj, ensure_ascii=False)])
        run2 = create_writing_run(conn, ch2["id"], "Ch2", config=_make_config(), transport=t2)
        assert run2["status"] == "awaiting_outline_approval"
        step2 = [s for s in list_writing_steps(conn, chapter_id=ch2["id"]) if s["writing_run_id"] == run2["id"]][0]
        cast_warns = [w for w in step2["gate_results_json"][0]["warnings"] if w["code"] == "cast_absent"]
        assert len(cast_warns) == 1
        assert cast_warns[0]["message"] == (
            f"Dàn ý đưa Vắng Mặt (C-{c_abs['id']}) vào cảnh 1, mà danh sách vai của hồi ghi người này vắng mặt cả hồi."
        )
    finally:
        conn.close()


def test_k_character_arc_removed(tmp_path: Path) -> None:
    """k) Không còn character_arc: bảng không có, 3 đường API -> 404/405, gói outline không có 'Kế hoạch đổi', nhận kind='character_arc' -> 400."""
    db_path = tmp_path / "k.db"
    cfg_path = tmp_path / "config.toml"
    app = create_app(db_path, config_path=cfg_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    save_config(_make_config(), cfg_path)

    book_id = client.post("/api/books", json={"title": "Sách K"}).json()["id"]
    char_id = client.post(
        f"/api/books/{book_id}/characters", json={"name": "An", "tier": "main"}
    ).json()["id"]
    arc_id = client.post(
        f"/api/books/{book_id}/plot_units", json={"level": "arc", "title": "Arc K"}
    ).json()["id"]
    act_id = client.post(
        f"/api/books/{book_id}/plot_units",
        json={"level": "act", "parent_id": arc_id, "title": "Hồi K"},
    ).json()["id"]

    conn = open_database(db_path)
    try:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "character_arc" not in tables

        ch = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch["id"], act_id)
        pack = build_context_pack(conn, ch["id"], "outline")
        assert "Kế hoạch đổi" not in pack["text"]
    finally:
        conn.close()

    assert client.get(f"/api/plot_units/{arc_id}/character_arcs").status_code in (404, 405)
    assert client.put(
        f"/api/plot_units/{arc_id}/character_arcs/{char_id}",
        json={"from_text": "A", "to_text": "B"},
    ).status_code in (404, 405)
    assert client.delete(
        f"/api/plot_units/{arc_id}/character_arcs/{char_id}"
    ).status_code in (404, 405)

    t_ok, _ = _make_queued_transport([
        json.dumps({"acts": [{"title": "H1", "stages": ["S1"]}], "close_in_this_arc": {"threads": [], "debts": []}}, ensure_ascii=False)
    ])
    app.state.ai_transport = t_ok
    assert client.post(f"/api/plot_units/{arc_id}/plan_suggestion").status_code == 200
    r_acc_ca = client.post(
        f"/api/plot_units/{arc_id}/plan_suggestion/accept",
        json={"item": {"kind": "character_arc", "index": 0}, "value": {}},
    )
    assert r_acc_ca.status_code == 400


def test_l_api_plan_suggestion_and_cast_validation(tmp_path: Path) -> None:
    """l) API: 4 đường plan_suggestion đủ vòng (POST->GET->accept->dismiss); PUT cast_json sai sách / trên arc -> 400."""
    db_path = tmp_path / "l.db"
    cfg_path = tmp_path / "config.toml"
    app = create_app(db_path, config_path=cfg_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    save_config(_make_config(), cfg_path)

    book1 = client.post("/api/books", json={"title": "Sách 1"}).json()["id"]
    book2 = client.post("/api/books", json={"title": "Sách 2"}).json()["id"]
    char1 = client.post(
        f"/api/books/{book1}/characters", json={"name": "An", "tier": "main"}
    ).json()["id"]
    char_other = client.post(
        f"/api/books/{book2}/characters", json={"name": "Khác", "tier": "main"}
    ).json()["id"]

    arc_id = client.post(
        f"/api/books/{book1}/plot_units", json={"level": "arc", "title": "Arc L"}
    ).json()["id"]
    act_id = client.post(
        f"/api/books/{book1}/plot_units",
        json={"level": "act", "parent_id": arc_id, "title": "Hồi L"},
    ).json()["id"]

    # PUT cast_json sai sách -> 400; PUT cast_json trên arc -> 400
    assert (
        client.put(
            f"/api/plot_units/{act_id}",
            json={"cast_json": {"focus": [char_other], "may_appear": [], "absent": []}},
        ).status_code
        == 400
    )
    assert (
        client.put(
            f"/api/plot_units/{arc_id}",
            json={"cast_json": {"focus": [char1], "may_appear": [], "absent": []}},
        ).status_code
        == 400
    )

    # GET trước khi gọi AI -> null
    r_get_empty = client.get(f"/api/plot_units/{arc_id}/plan_suggestion")
    assert r_get_empty.status_code == 200
    assert r_get_empty.json() is None

    # POST -> gọi AI giả
    ai_reply = {
        "acts": [
            {
                "title": "Hồi A1",
                "purpose": "Mục đích 1",
                "stages": ["S1", "S2"],
                "cast": {"focus": [char1], "may_appear": [], "absent": []},
            },
            {
                "title": "Hồi A2",
                "purpose": "Mục đích 2",
                "stages": ["S3"],
            },
        ],
        "close_in_this_arc": {"threads": [], "debts": []},
    }
    t_ok, _ = _make_queued_transport([json.dumps(ai_reply, ensure_ascii=False)])
    app.state.ai_transport = t_ok
    r_post = client.post(f"/api/plot_units/{arc_id}/plan_suggestion")
    assert r_post.status_code == 200
    assert len(r_post.json()["acts"]) == 2

    # GET sau khi gọi
    r_get = client.get(f"/api/plot_units/{arc_id}/plan_suggestion")
    assert r_get.status_code == 200
    assert r_get.json()["acts"][0]["title"] == "Hồi A1"

    # Accept hồi 0
    r_acc = client.post(
        f"/api/plot_units/{arc_id}/plan_suggestion/accept",
        json={"item": {"kind": "act", "index": 0}, "value": {"title": "Hồi A1 sửa"}},
    )
    assert r_acc.status_code == 200
    assert r_acc.json()["acts"][0]["state"] == "accepted"
    assert r_acc.json()["created"]["title"] == "Hồi A1 sửa"

    # Dismiss hồi 1
    r_dis = client.post(
        f"/api/plot_units/{arc_id}/plan_suggestion/dismiss",
        json={"item": {"kind": "act", "index": 1}},
    )
    assert r_dis.status_code == 200
    assert r_dis.json()["acts"][1]["state"] == "dismissed"

    # Accept lại hồi đã dismiss -> 400
    assert (
        client.post(
            f"/api/plot_units/{arc_id}/plan_suggestion/accept",
            json={"item": {"kind": "act", "index": 1}, "value": {}},
        ).status_code
        == 400
    )
    assert client.get("/api/plot_units/99999/plan_suggestion").status_code == 404


def test_m_prompt_setting_clauses_story_facts_and_written_chapters(tmp_path: Path) -> None:
    """m) Đầu vào: khối Câu dặn bối cảnh & Sự thật theo dõi đúng vị trí, khớp outline; không có dữ liệu thì bỏ khối; việc B có Số chương đã viết của hồi."""
    conn = open_database(tmp_path / "m.db")
    try:
        book = create_book(conn, "Sách M")
        c1 = create_character(conn, book["id"], {"name": "An", "tier": "main"})
        c2 = create_character(conn, book["id"], {"name": "Bình", "tier": "support"})
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc M"})
        act = create_plot_unit(
            conn,
            book["id"],
            {"level": "act", "parent_id": arc["id"], "title": "Hồi M", "planned_chapters": 8},
        )
        ch1 = create_chapter(conn, book["id"], "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])

        # Chưa có hồ sơ bối cảnh & sự thật -> không có hai khối mới, số chương đã viết = 0
        prompt_empty = build_plan_unit_prompt(conn, act["id"], DEFAULT_PRESET)
        assert "## Câu dặn bối cảnh" not in prompt_empty
        assert "## Sự thật theo dõi" not in prompt_empty
        assert "- Số chương đã viết của hồi: 0" in prompt_empty

        # Có hồ sơ bối cảnh, sự thật giấu và 1 chương đã viết
        update_setting_profile(
            conn,
            book["id"],
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "pre_modern",
                "world_rule_mode": "mundane_realistic",
            },
        )
        sf = create_story_fact(
            conn,
            book["id"],
            {
                "label": "Bí mật thanh kiếm",
                "content": "Thanh kiếm thật đã bị tráo đổi",
                "is_secret": True,
            },
        )
        set_character_knowledge(conn, sf["id"], c1["id"], {"status": "knows"})
        set_character_knowledge(
            conn,
            sf["id"],
            c2["id"],
            {"status": "believes_false", "belief_text": "Thanh kiếm vẫn còn ở kho"},
        )
        save_chapter_content(conn, ch1["id"], "Nội dung chương 1 đã viết.")

        prompt_full = build_plan_unit_prompt(conn, act["id"], DEFAULT_PRESET)
        headers = [
            "## Mật độ cốt truyện",
            "## Câu dặn bối cảnh",
            "## Tuyến và nợ truyện đang mở",
            "## Sự thật theo dõi",
            "## Nhân vật chính",
            "## Tóm tắt toàn truyện",
            "## Kế hoạch của hồi",
        ]
        positions = [prompt_full.index(h) for h in headers]
        assert positions == sorted(positions)
        assert "- Số chương đã viết của hồi: 1" in prompt_full

        pack_outline = build_context_pack(conn, ch1["id"], "outline")
        outline_sf_block = (
            "## Sự thật theo dõi\n"
            + pack_outline["text"].split("## Sự thật theo dõi\n", 1)[1].split("\n\n## ", 1)[0]
        )
        plan_sf_block = (
            "## Sự thật theo dõi\n"
            + prompt_full.split("## Sự thật theo dõi\n", 1)[1].split("\n\n## ", 1)[0]
        )
        assert plan_sf_block == outline_sf_block
    finally:
        conn.close()


def test_n_planned_plot_unit_id_in_act_major_debts(tmp_path: Path) -> None:
    """n) Việc B nhận mạch ngầm mới -> planned_plot_unit_id = hồi; gọi prompt lại trên hồi chưa có chương thấy nợ đó đuôi chưa gieo; hồi khác không có."""
    conn = open_database(tmp_path / "n.db")
    try:
        book = create_book(conn, "Sách N")
        c1 = create_character(conn, book["id"], {"name": "An", "tier": "main"})
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc N"})
        act1 = create_plot_unit(conn, book["id"], {"level": "act", "parent_id": arc["id"], "title": "Hồi 1"})
        act2 = create_plot_unit(conn, book["id"], {"level": "act", "parent_id": arc["id"], "title": "Hồi 2"})

        reply = {
            "stages": ["Chặng 1", "Chặng 2"],
            "turn_stage": 2,
            "hidden_threads": [
                {
                    "debt": None,
                    "label": "Chiếc trâm gãy",
                    "content": "Trâm gãy là dấu vết hung thủ",
                    "action": "open",
                    "category": "foreshadow",
                    "seed": {"ref": f"C-{c1['id']}", "detail": "An giữ hộp đồ cũ"},
                }
            ],
        }
        t, _ = _make_queued_transport([json.dumps(reply, ensure_ascii=False)])
        suggest_plot_unit_plan(conn, act1["id"], config=_make_config(), transport=t)
        res = accept_plan_item(
            conn,
            act1["id"],
            {"kind": "hidden_thread", "index": 0},
            {},
        )
        created_debt_id = res["created"]["id"]
        assert (
            conn.execute(
                "SELECT planned_plot_unit_id FROM foreshadow WHERE id = ?",
                (created_debt_id,),
            ).fetchone()[0]
            == act1["id"]
        )

        prompt_act1 = build_plan_unit_prompt(conn, act1["id"], DEFAULT_PRESET)
        assert f"- D-{created_debt_id} Chiếc trâm gãy" in prompt_act1
        assert " — chưa gieo" in prompt_act1

        prompt_act2 = build_plan_unit_prompt(conn, act2["id"], DEFAULT_PRESET)
        assert f"D-{created_debt_id} Chiếc trâm gãy" not in prompt_act2.split("## Kế hoạch của hồi", 1)[1]
    finally:
        conn.close()


def test_o_split_arc_accept_hidden_thread_requires_act_accepted_first(tmp_path: Path) -> None:
    """o) Việc A: nhận mạch ngầm của hồi chưa nhận -> 400/ValueError, không tạo nợ; nhận hồi -> có created_plot_unit_id -> nhận mạch ngầm đặt planned_plot_unit_id."""
    db_path = tmp_path / "o.db"
    cfg_path = tmp_path / "config.toml"
    app = create_app(db_path, config_path=cfg_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    save_config(_make_config(), cfg_path)

    book_id = client.post("/api/books", json={"title": "Sách O"}).json()["id"]
    char_id = client.post(
        f"/api/books/{book_id}/characters", json={"name": "An", "tier": "main"}
    ).json()["id"]
    arc_id = client.post(
        f"/api/books/{book_id}/plot_units", json={"level": "arc", "title": "Arc O"}
    ).json()["id"]

    reply = {
        "acts": [
            {
                "title": "Hồi O1",
                "stages": ["S1"],
                "hidden_threads": [
                    {
                        "debt": None,
                        "label": "Bí mật giếng cổ",
                        "content": "Đáy giếng có đường hầm",
                        "action": "open",
                        "category": "secret",
                        "seed": {"ref": f"C-{char_id}", "detail": "An nhìn xuống giếng"},
                    }
                ],
            }
        ]
    }
    t, _ = _make_queued_transport([json.dumps(reply, ensure_ascii=False)])
    app.state.ai_transport = t
    assert client.post(f"/api/plot_units/{arc_id}/plan_suggestion").status_code == 200

    # Hồi chưa nhận -> nhận mạch ngầm báo 400 và không tạo nợ mới
    r_fail = client.post(
        f"/api/plot_units/{arc_id}/plan_suggestion/accept",
        json={"item": {"kind": "hidden_thread", "act_index": 0, "index": 0}, "value": {}},
    )
    assert r_fail.status_code == 400
    assert "Nhận hồi này trước" in r_fail.json()["detail"]

    conn = open_database(db_path)
    try:
        assert list_foreshadows(conn, book_id) == []
    finally:
        conn.close()

    # Nhận hồi trước
    r_act = client.post(
        f"/api/plot_units/{arc_id}/plan_suggestion/accept",
        json={"item": {"kind": "act", "index": 0}, "value": {}},
    )
    assert r_act.status_code == 200
    created_act_id = r_act.json()["acts"][0]["created_plot_unit_id"]
    assert isinstance(created_act_id, int)

    # Nhận mạch ngầm sau khi đã nhận hồi
    r_ht = client.post(
        f"/api/plot_units/{arc_id}/plan_suggestion/accept",
        json={"item": {"kind": "hidden_thread", "act_index": 0, "index": 0}, "value": {}},
    )
    assert r_ht.status_code == 200
    created_debt_id = r_ht.json()["created"]["id"]

    conn = open_database(db_path)
    try:
        planned_id = conn.execute(
            "SELECT planned_plot_unit_id FROM foreshadow WHERE id = ?",
            (created_debt_id,),
        ).fetchone()[0]
        assert planned_id == created_act_id
    finally:
        conn.close()


def test_p_filter_hidden_threads_seed_category_twist_and_invalid_count(tmp_path: Path) -> None:
    """p) Lọc seed/category/twist/invalid_item_count, ref viết thường, nợ có sẵn seed=null, giữ cả 3 mục cùng category."""
    conn = open_database(tmp_path / "p.db")
    try:
        book = create_book(conn, "Sách P")
        c1 = create_character(conn, book["id"], {"name": "An", "tier": "main"})
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc P"})
        act = create_plot_unit(
            conn, book["id"], {"level": "act", "parent_id": arc["id"], "title": "Hồi P"}
        )
        ch1 = create_chapter(conn, book["id"], "Chương 1")
        save_chapter_content(conn, ch1["id"], "Nội dung chương 1")
        d1 = create_foreshadow(conn, book["id"], {"label": "Nợ 1", "content": "Nội dung nợ 1"})

        reply = {
            "stages": ["S1", "S2"],
            "turn_stage": 2,
            "hidden_threads": [
                # 1. Thiếu seed (bỏ)
                {
                    "debt": None,
                    "label": "Thiếu gốc",
                    "content": "Nội dung",
                    "action": "open",
                    "category": "foreshadow",
                },
                # 2. seed.ref D-999 không có (bỏ)
                {
                    "debt": None,
                    "label": "Sai ref D",
                    "content": "Nội dung",
                    "action": "open",
                    "category": "foreshadow",
                    "seed": {"ref": "D-999", "detail": "Chi tiết"},
                },
                # 3. seed.ref ch999 không có (bỏ)
                {
                    "debt": None,
                    "label": "Sai ref ch",
                    "content": "Nội dung",
                    "action": "open",
                    "category": "foreshadow",
                    "seed": {"ref": "ch999", "detail": "Chi tiết"},
                },
                # 4. category lạ (bỏ)
                {
                    "debt": None,
                    "label": "Sai loại",
                    "content": "Nội dung",
                    "action": "open",
                    "category": "mystery",
                    "seed": {"ref": f"C-{c1['id']}", "detail": "Chi tiết"},
                },
                # 5. twist thiếu 1 khóa misread_clue (bỏ)
                {
                    "debt": None,
                    "label": "Twist thiếu",
                    "content": "Nội dung",
                    "action": "open",
                    "category": "secret",
                    "seed": {"ref": f"C-{c1['id']}", "detail": "Chi tiết"},
                    "twist": {"belief": "A", "truth": "B", "first_plant": "C"},
                },
                # 6. Hợp lệ có twist và ref chữ thường d-{id} (giữ)
                {
                    "debt": None,
                    "label": "Mục tốt 1",
                    "content": "Nội dung tốt 1",
                    "action": "open",
                    "category": "secret",
                    "seed": {"ref": f" d-{d1['id']} ", "detail": "Gốc nợ 1"},
                    "twist": {
                        "belief": "Tin A",
                        "truth": "Thật B",
                        "first_plant": "Gieo C",
                        "misread_clue": "Manh mối D",
                    },
                },
                # 7. Mục dùng debt có sẵn, thiếu seed -> giữ với seed = null
                {
                    "debt": f"D-{d1['id']}",
                    "label": "",
                    "content": "",
                    "action": "resolve",
                    "category": "secret",
                    "seed": {"ref": "D-999", "detail": "Gốc hỏng"},
                },
                # 8. Mục tốt thứ 3 cùng loại secret -> giữ cả 3
                {
                    "debt": None,
                    "label": "Mục tốt 3",
                    "content": "Nội dung tốt 3",
                    "action": "open",
                    "category": "secret",
                    "seed": {"ref": "chương 1", "detail": "Chi tiết chương 1"},
                    "twist": None,
                },
            ],
        }
        t, _ = _make_queued_transport([json.dumps(reply, ensure_ascii=False)])
        saved = suggest_plot_unit_plan(conn, act["id"], config=_make_config(), transport=t)
        assert saved["invalid_item_count"] == 5
        hts = saved["hidden_threads"]
        assert len(hts) == 3
        assert hts[0]["label"] == "Mục tốt 1"
        assert hts[0]["seed"] == {"ref": f"D-{d1['id']}", "detail": "Gốc nợ 1"}
        assert hts[0]["twist"] == {
            "belief": "Tin A",
            "truth": "Thật B",
            "first_plant": "Gieo C",
            "misread_clue": "Manh mối D",
        }
        assert hts[1]["debt"] == d1["id"]
        assert hts[1]["seed"] is None
        assert hts[2]["seed"] == {"ref": "ch1", "detail": "Chi tiết chương 1"}
    finally:
        conn.close()


def test_q_no_longer_fits_filter_accept_and_dismiss(tmp_path: Path) -> None:
    """q) no_longer_fits: lọc nợ ngoài dòng mạch ngầm chính của hồi; nhận -> status dropped, deleted=0; bỏ qua -> giữ nguyên."""
    conn = open_database(tmp_path / "q.db")
    try:
        book = create_book(conn, "Sách Q")
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc Q"})
        act = create_plot_unit(conn, book["id"], {"level": "act", "parent_id": arc["id"], "title": "Hồi Q"})

        d_in1 = create_foreshadow(conn, book["id"], {"label": "Nợ hồi 1", "content": "N1", "weight": "major"})
        d_in2 = create_foreshadow(conn, book["id"], {"label": "Nợ hồi 2", "content": "N2", "weight": "major"})
        d_out = create_foreshadow(conn, book["id"], {"label": "Nợ ngoài", "content": "N3", "weight": "major"})
        conn.execute(
            "UPDATE foreshadow SET planned_plot_unit_id = ? WHERE id IN (?, ?)",
            (act["id"], d_in1["id"], d_in2["id"]),
        )
        conn.commit()

        reply = {
            "stages": ["S1", "S2"],
            "turn_stage": 2,
            "no_longer_fits": [
                {"debt": f"D-{d_in1['id']}", "reason": "Nhân vật đã rẽ hướng khác"},
                {"debt": f"D-{d_in2['id']}", "reason": "Tình huống không còn xảy ra"},
                {"debt": f"D-{d_out['id']}", "reason": "Không nằm trong hồi"},
            ],
        }
        t, _ = _make_queued_transport([json.dumps(reply, ensure_ascii=False)])
        saved = suggest_plot_unit_plan(conn, act["id"], config=_make_config(), transport=t)
        assert saved["invalid_item_count"] == 1
        assert [x["debt"] for x in saved["no_longer_fits"]] == [d_in1["id"], d_in2["id"]]

        res_drop = accept_plan_item(
            conn, act["id"], {"kind": "no_longer_fits", "index": 0}, {}
        )
        assert res_drop["no_longer_fits"][0]["state"] == "accepted"
        all_debts = {int(f["id"]): f for f in list_foreshadows(conn, book["id"], include_deleted=True)}
        assert all_debts[d_in1["id"]]["status"] == "dropped"
        assert all_debts[d_in1["id"]]["deleted"] == 0

        res_keep = dismiss_plan_item(
            conn, act["id"], {"kind": "no_longer_fits", "index": 1}
        )
        assert res_keep["no_longer_fits"][1]["state"] == "dismissed"
        all_debts2 = {int(f["id"]): f for f in list_foreshadows(conn, book["id"], include_deleted=True)}
        assert all_debts2[d_in2["id"]]["status"] == "open"
    finally:
        conn.close()


def test_r_act_revise_filter_and_accept(tmp_path: Path) -> None:
    """r) act_revise: mục field='title' bị bỏ; nhận mục field='turn' với chữ sửa -> cập nhật ô turn của hồi."""
    conn = open_database(tmp_path / "r.db")
    try:
        book = create_book(conn, "Sách R")
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc R"})
        act = create_plot_unit(
            conn,
            book["id"],
            {"level": "act", "parent_id": arc["id"], "title": "Hồi R", "turn": "Điểm ngoặt cũ"},
        )
        reply = {
            "stages": ["S1", "S2"],
            "turn_stage": 2,
            "act_revise": [
                {
                    "field": "turn",
                    "value": "Điểm ngoặt AI đề xuất",
                    "reason": "Chương đã viết mở ra nút thắt mới",
                    "source": "ch1",
                },
                {
                    "field": "title",
                    "value": "Tên mới",
                    "reason": "Không hợp lệ",
                    "source": "ch1",
                },
            ],
        }
        t, _ = _make_queued_transport([json.dumps(reply, ensure_ascii=False)])
        saved = suggest_plot_unit_plan(conn, act["id"], config=_make_config(), transport=t)
        assert saved["invalid_item_count"] == 1
        assert len(saved["act_revise"]) == 1
        assert saved["act_revise"][0]["field"] == "turn"

        res = accept_plan_item(
            conn,
            act["id"],
            {"kind": "act_revise", "index": 0},
            {"value": "Điểm ngoặt tác giả chốt"},
        )
        assert res["act_revise"][0]["state"] == "accepted"
        assert res["created"]["turn"] == "Điểm ngoặt tác giả chốt"
    finally:
        conn.close()


def test_s_story_facts_block_budget_and_total_prompt_budget(tmp_path: Path) -> None:
    """s) Trần: khối Sự thật theo dõi > 7.000 bỏ mục từ cuối (F đầu còn); lời nhắn > 70.000 -> ValueError, không gọi AI."""
    conn = open_database(tmp_path / "s.db")
    try:
        book = create_book(conn, "Sách S")
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc S"})

        sf1 = create_story_fact(conn, book["id"], {"label": "Sự thật 1", "content": "A" * 2800})
        sf2 = create_story_fact(conn, book["id"], {"label": "Sự thật 2", "content": "B" * 2800})
        sf3 = create_story_fact(conn, book["id"], {"label": "Sự thật 3", "content": "C" * 2800})

        prompt = build_plan_unit_prompt(conn, arc["id"], DEFAULT_PRESET)
        sf_block = (
            "## Sự thật theo dõi\n"
            + prompt.split("## Sự thật theo dõi\n", 1)[1].split("\n\n## ", 1)[0]
        )
        assert len(sf_block) <= 7000
        assert f"- F-{sf1['id']} Sự thật 1:" in sf_block
        assert f"- F-{sf2['id']} Sự thật 2:" in sf_block
        assert f"- F-{sf3['id']} Sự thật 3:" not in sf_block

        # Đẩy đầu vào vượt trần mặc định 70.000 ký tự bằng dữ liệu thật các khối + ghi chú preset -> ValueError, không gọi AI
        from app.preset import update_preset

        create_story_fact(conn, book["id"], {"label": "Sự thật 4", "content": "X" * 1100})
        update_setting_profile(
            conn,
            book["id"],
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "pre_modern",
                "world_rule_mode": "mundane_realistic",
            },
        )
        update_plot_unit(
            conn,
            arc["id"],
            {
                "purpose": "P" * 1800,
                "start_state": "A" * 1800,
                "end_state": "E" * 1800,
                "turn": "T" * 1800,
            },
        )
        act = create_plot_unit(
            conn,
            book["id"],
            {
                "level": "act",
                "parent_id": arc["id"],
                "title": "Hồi S",
                "purpose": "Q" * 1950,
                "end_state": "R" * 1950,
                "turn": "W" * 1950,
            },
        )
        conn.execute(
            "UPDATE plot_unit SET summary_so_far = ? WHERE id = ?",
            ("S" * 9800, arc["id"]),
        )
        conn.execute("UPDATE story_fact SET content = ? WHERE id = ?", ("C" * 1100, sf3["id"]))
        for idx in range(13):
            create_foreshadow(
                conn,
                book["id"],
                {"label": f"Nợ {idx}", "content": "D" * 1140, "weight": "major"},
            )
        for idx in range(42):
            create_character(
                conn,
                book["id"],
                {
                    "name": f"Nhân Vật {idx}",
                    "tier": "main",
                    "core_json": {"identity": ("G" * 120) + ". " + ("M" * 2680)},
                },
            )
        for idx in range(60):
            create_character(
                conn,
                book["id"],
                {
                    "name": f"Nhân Vật Phụ {idx}",
                    "tier": "support",
                    "core_json": {"identity": "Vai phụ " + ("P" * 60)},
                },
            )
        conn.commit()
        update_preset(
            conn,
            book["id"],
            {
                "extra_role_prompts": {"plan_unit": "Z" * 4000},
                "custom_notes": "Y" * 4000,
            },
        )
        t, recorded = _make_queued_transport(["{}"])
        with pytest.raises(ValueError, match="vượt trần 170,000"):
            suggest_plot_unit_plan(conn, act["id"], config=_make_config(), transport=t)
        assert len(recorded) == 0
    finally:
        conn.close()


def test_t_outline_pack_focus_character_not_cut_under_budget(tmp_path: Path) -> None:
    """t) Gói outline: hồi có cast_json, người focus có thẻ rất dài và gói phải cắt nhân vật -> người focus không bị cắt."""
    conn = open_database(tmp_path / "t.db")
    try:
        book = create_book(conn, "Sách T")
        c_other = create_character(
            conn,
            book["id"],
            {
                "name": "Nhân Vật Phụ Cắt",
                "tier": "support",
                "core_json": {"identity": "THE_CUTTABLE_CARD_" + ("O" * 1800)},
            },
        )
        c_focus = create_character(
            conn,
            book["id"],
            {
                "name": "Nhân Vật Focus",
                "tier": "support",
                "core_json": {"identity": "THE_FOCUS_CARD_" + ("F" * 1800)},
            },
        )
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc T"})
        act = create_plot_unit(
            conn,
            book["id"],
            {
                "level": "act",
                "parent_id": arc["id"],
                "title": "Hồi T",
                "cast_json": {
                    "focus": [c_focus["id"]],
                    "may_appear": [],
                    "absent": [],
                },
            },
        )
        ch1 = create_chapter(conn, book["id"], "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        ch2 = create_chapter(conn, book["id"], "Chương 2")
        set_chapter_plot_unit(conn, ch2["id"], act["id"])
        conn.execute(
            "UPDATE character SET last_seen_chapter_number = 1 WHERE id IN (?, ?)",
            (c_focus["id"], c_other["id"]),
        )
        conn.commit()

        full_pack = build_context_pack(conn, ch2["id"], "outline", budget_chars=60000)
        assert "THE_FOCUS_CARD_" in full_pack["text"]
        assert "THE_CUTTABLE_CARD_" in full_pack["text"]

        tight_budget = len(full_pack["text"]) - 500
        cut_pack = build_context_pack(conn, ch2["id"], "outline", budget_chars=tight_budget)
        assert "THE_FOCUS_CARD_" in cut_pack["text"]
        assert "THE_CUTTABLE_CARD_" not in cut_pack["text"]
    finally:
        conn.close()


def test_u_accept_hidden_thread_merges_seed_and_twist_into_payoff_plan(
    tmp_path: Path,
) -> None:
    """u) Nhận mạch ngầm: ghép seed + twist vào payoff_plan theo thứ tự, không ghi đè, kiểm trần 2.000 ký tự."""
    conn = open_database(tmp_path / "u.db")
    try:
        book = create_book(conn, "Sách U")
        seed_debt = create_foreshadow(
            conn,
            book["id"],
            {"label": "Móc khóa", "content": "Móc khóa đồng cũ", "weight": "minor"},
        )
        debt_with_payoff = create_foreshadow(
            conn,
            book["id"],
            {
                "label": "Nợ có sẵn",
                "content": "Chữ ký mờ",
                "weight": "major",
                "payoff_plan": "Cũ",
            },
        )
        debt_empty_payoff = create_foreshadow(
            conn,
            book["id"],
            {
                "label": "Nợ không seed twist",
                "content": "Vết bùn",
                "weight": "minor",
                "payoff_plan": "Giữ nguyên",
            },
        )
        debt_long = create_foreshadow(
            conn,
            book["id"],
            {
                "label": "Nợ gần đầy",
                "content": "Lọ thuốc",
                "weight": "minor",
                "payoff_plan": "A" * 1990,
            },
        )
        arc = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc U"})

        twist_obj = {
            "belief": "Bác sĩ là người cứu",
            "truth": "Bác sĩ mới là thủ phạm",
            "first_plant": "Chương 1 rơi lọ thuốc",
            "misread_clue": "Nhãn thuốc bị xé góc",
        }
        reply = {
            "acts": [
                {
                    "title": "Hồi U",
                    "stages": ["Chặng 1"],
                    "hidden_threads": [
                        # (a) Mới có seed + twist
                        {
                            "debt": None,
                            "label": "Bác sĩ khả nghi",
                            "content": "Bác sĩ che giấu bệnh án",
                            "action": "open",
                            "category": "secret",
                            "seed": {
                                "ref": f"D-{seed_debt['id']}",
                                "detail": "Móc khóa rớt cạnh phòng khám",
                            },
                            "twist": twist_obj,
                        },
                        # (b) Có sẵn có payoff_plan='Cũ', có twist, seed=None
                        {
                            "debt": debt_with_payoff["id"],
                            "label": "",
                            "content": "",
                            "action": "resolve",
                            "category": "misunderstanding",
                            "seed": None,
                            "twist": twist_obj,
                        },
                        # (c) Có sẵn, seed=None, twist=None
                        {
                            "debt": debt_empty_payoff["id"],
                            "label": "",
                            "content": "",
                            "action": "resolve",
                            "category": "foreshadow",
                            "seed": None,
                            "twist": None,
                        },
                        # (d) Mới có seed, twist=None
                        {
                            "debt": None,
                            "label": "Chiếc hộp gỗ",
                            "content": "Hộp khóa hai lớp",
                            "action": "open",
                            "category": "unsaid",
                            "seed": {
                                "ref": f"D-{seed_debt['id']}",
                                "detail": "Móc khóa khớp ổ khóa hộp",
                            },
                            "twist": None,
                        },
                        # (e) Có sẵn 1.990 ký tự + twist -> vượt 2.000
                        {
                            "debt": debt_long["id"],
                            "label": "",
                            "content": "",
                            "action": "resolve",
                            "category": "secret",
                            "seed": None,
                            "twist": twist_obj,
                        },
                    ],
                }
            ]
        }
        t, _ = _make_queued_transport([json.dumps(reply, ensure_ascii=False)])
        suggest_plot_unit_plan(conn, arc["id"], config=_make_config(), transport=t)
        accept_plan_item(conn, arc["id"], {"kind": "act", "index": 0}, {})

        # (a)
        res_a = accept_plan_item(
            conn,
            arc["id"],
            {"kind": "hidden_thread", "act_index": 0, "index": 0},
            {},
        )
        assert res_a["created"]["payoff_plan"] == (
            f"Gốc: D-{seed_debt['id']} — Móc khóa rớt cạnh phòng khám\n"
            "Đang được tin: Bác sĩ là người cứu\n"
            "Sự thật: Bác sĩ mới là thủ phạm\n"
            "Gieo lần đầu: Chương 1 rơi lọ thuốc\n"
            "Manh mối hiểu khác: Nhãn thuốc bị xé góc"
        )

        # (b)
        res_b = accept_plan_item(
            conn,
            arc["id"],
            {"kind": "hidden_thread", "act_index": 0, "index": 1},
            {},
        )
        assert res_b["created"]["payoff_plan"] == (
            "Cũ\n"
            "Đang được tin: Bác sĩ là người cứu\n"
            "Sự thật: Bác sĩ mới là thủ phạm\n"
            "Gieo lần đầu: Chương 1 rơi lọ thuốc\n"
            "Manh mối hiểu khác: Nhãn thuốc bị xé góc"
        )

        # (c)
        res_c = accept_plan_item(
            conn,
            arc["id"],
            {"kind": "hidden_thread", "act_index": 0, "index": 2},
            {},
        )
        assert res_c["created"]["payoff_plan"] == "Giữ nguyên"

        # (d)
        res_d = accept_plan_item(
            conn,
            arc["id"],
            {"kind": "hidden_thread", "act_index": 0, "index": 3},
            {},
        )
        assert (
            res_d["created"]["payoff_plan"]
            == f"Gốc: D-{seed_debt['id']} — Móc khóa khớp ổ khóa hộp"
        )

        # (e)
        count_before = len(list_foreshadows(conn, book["id"]))
        with pytest.raises(
            ValueError,
            match="Lời giải dự kiến sau khi ghép gốc và twist vượt 2.000 ký tự; rút gọn ô này ở màn Phục bút rồi nhận lại.",
        ):
            accept_plan_item(
                conn,
                arc["id"],
                {"kind": "hidden_thread", "act_index": 0, "index": 4},
                {},
            )

        assert len(list_foreshadows(conn, book["id"])) == count_before
        long_after = next(
            fs for fs in list_foreshadows(conn, book["id"]) if fs["id"] == debt_long["id"]
        )
        assert long_after["payoff_plan"] == "A" * 1990
        assert long_after["weight"] == "minor"
        last_sug = get_last_plan_suggestion(conn, arc["id"])
        assert last_sug["acts"][0]["hidden_threads"][4]["state"] == "pending"
    finally:
        conn.close()
