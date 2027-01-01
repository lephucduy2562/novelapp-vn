"""Kiểm thử GD7-NV12: quên có kiểm soát (Đã vào tóm tắt, Tạm quên), ghim, đuôi (cũ)."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.context_pack import gather_candidates
from app.main import create_app
from app.pipeline import (
    build_consolidate_prompt,
    consolidate_plot_unit,
    derive_after_save,
    reset_chapter_ledger,
)
from app.preset import DEFAULT_PRESET, get_effective_preset, update_preset
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    close_plot_unit,
    create_character,
    create_event_link,
    create_foreshadow,
    create_plot_thread,
    create_plot_unit,
    create_story_event,
    create_story_fact,
    list_story_events,
    rebuild_memory_fts,
    refresh_story_event_status,
    reopen_plot_unit,
    set_chapter_plot_unit,
    update_foreshadow,
    update_plot_thread,
    update_story_event,
    update_story_fact,
)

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
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 60},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _seed_act_with_chapter(
    conn: sqlite3.Connection,
    book_id: int,
    *,
    chapter_title: str = "Chương 1",
    event_content: str = "Lan mở phong bì có dấu sáp đỏ.",
    importance: int = 2,
) -> dict[str, Any]:
    lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
    arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Mùa sương"})
    act = create_plot_unit(
        conn,
        book_id,
        {"level": "act", "parent_id": arc["id"], "title": "Hồi Một"},
    )
    ch1 = create_chapter(conn, book_id, chapter_title)
    set_chapter_plot_unit(conn, ch1["id"], act["id"])
    ver1 = save_chapter_content(conn, ch1["id"], "Nội dung chương một đủ rõ ràng.")
    conn.execute(
        "UPDATE chapter SET summary = ?, one_line = ?, summarized_chapter_version_id = ? WHERE id = ?",
        ("Tóm tắt chương một.", "Mở đầu.", ver1["id"], ch1["id"]),
    )
    conn.commit()
    ev = create_story_event(
        conn,
        book_id,
        {
            "chapter_id": ch1["id"],
            "content": event_content,
            "character_ids": [lan["id"]],
            "importance": importance,
            "story_day": 1,
            "day_certainty": "exact",
        },
    )
    return {"lan": lan, "arc": arc, "act": act, "ch1": ch1, "ver1": ver1, "ev": ev}


def _consolidate_act(
    conn: sqlite3.Connection,
    act_id: int,
    ev_id: int,
    *,
    summary_text: str = "Tóm tắt hồi gọn.",
) -> dict[str, Any]:
    ai_reply = {
        "act_summary": f"{summary_text} [E-{ev_id}]",
        "character_now": [],
        "ledger_mismatch": [],
        "arc_so_far": "Mở màn điều tra.",
    }
    transport, _ = _make_queued_transport([ai_reply])
    return consolidate_plot_unit(conn, act_id, config=_make_config(), transport=transport)


def _get_event_row(conn: sqlite3.Connection, book_id: int, ev_id: int) -> dict[str, Any]:
    return next(e for e in list_story_events(conn, book_id) if e["id"] == ev_id)


def test_a_digested_when_closed_and_consolidated_and_negative_cases(tmp_path: Path) -> None:
    """(a) Hồi đóng và đã gộp -> digested; chưa gộp / bỏ gộp / mở lại hồi -> active."""
    conn = open_database(tmp_path / "forgetting_a.db")
    try:
        book = create_book(conn, "Sách quên A")
        seeded = _seed_act_with_chapter(conn, book["id"], importance=2)
        act_id = seeded["act"]["id"]
        ev_id = seeded["ev"]["id"]
        ch1_id = seeded["ch1"]["id"]

        # Ca âm 1: hồi đóng nhưng chưa gộp -> vẫn active
        close_plot_unit(conn, act_id)
        assert _get_event_row(conn, book["id"], ev_id)["status"] == "active"

        # Gộp hồi -> digested
        _consolidate_act(conn, act_id, ev_id)
        assert _get_event_row(conn, book["id"], ev_id)["status"] == "digested"

        # Ca âm 2: bỏ kết quả gộp qua reset_chapter_ledger chương cuối -> về active
        reset_chapter_ledger(conn, ch1_id)
        assert _get_event_row(conn, book["id"], ev_id)["status"] == "active"

        # Gộp lại -> digested, rồi mở lại hồi -> active
        close_plot_unit(conn, act_id) if next(
            r[0] for r in conn.execute("SELECT status FROM plot_unit WHERE id = ?", (act_id,))
        ) == "active" else None
        _consolidate_act(conn, act_id, ev_id, summary_text="Gộp lại.")
        assert _get_event_row(conn, book["id"], ev_id)["status"] == "digested"

        reopen_plot_unit(conn, act_id)
        assert _get_event_row(conn, book["id"], ev_id)["status"] == "active"
    finally:
        conn.close()


def test_b_open_linked_items_keep_active_and_closing_makes_digested(tmp_path: Path) -> None:
    """(b) Sự kiện gắn nợ mở / sự thật bí mật / tuyến đang mở -> active; đóng các mục -> digested."""
    conn = open_database(tmp_path / "forgetting_b.db")
    try:
        book = create_book(conn, "Sách quên B")
        book_id = book["id"]
        seeded = _seed_act_with_chapter(conn, book_id, importance=2)
        act_id = seeded["act"]["id"]
        ch1_id = seeded["ch1"]["id"]
        lan_id = seeded["lan"]["id"]

        ev_debt = seeded["ev"]
        ev_fact = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": ch1_id,
                "content": "Lan giấu chìa khóa dưới bậc thềm.",
                "character_ids": [lan_id],
                "importance": 2,
            },
        )
        ev_thread = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": ch1_id,
                "content": "Lan nhận lời tìm bức thư mất.",
                "character_ids": [lan_id],
                "importance": 2,
            },
        )

        debt = create_foreshadow(
            conn,
            book_id,
            {"content": "Con dấu sáp vỡ", "label": "Dấu sáp", "status": "open"},
        )
        fact = create_story_fact(
            conn,
            book_id,
            {
                "label": "Chìa khóa giấu",
                "content": "Chìa khóa nằm dưới bậc thềm.",
                "is_secret": 1,
                "common_knowledge": 0,
            },
        )
        thread = create_plot_thread(
            conn,
            book_id,
            {"title": "Tìm bức thư", "status": "active", "level": "sub"},
        )

        create_event_link(
            conn,
            {"story_event_id": ev_debt["id"], "target_table": "foreshadow", "target_id": debt["id"]},
        )
        create_event_link(
            conn,
            {"story_event_id": ev_fact["id"], "target_table": "story_fact", "target_id": fact["id"]},
        )
        create_event_link(
            conn,
            {"story_event_id": ev_thread["id"], "target_table": "plot_thread", "target_id": thread["id"]},
        )

        close_plot_unit(conn, act_id)
        ai_reply = {
            "act_summary": f"Tóm [E-{ev_debt['id']}] [E-{ev_fact['id']}] [E-{ev_thread['id']}].",
            "character_now": [],
            "ledger_mismatch": [],
            "arc_so_far": "Mở đầu.",
        }
        transport, _ = _make_queued_transport([ai_reply])
        consolidate_plot_unit(conn, act_id, config=_make_config(), transport=transport)

        # Cả 3 đều gắn mục mở -> vẫn active dù hồi đã đóng và gộp
        assert _get_event_row(conn, book_id, ev_debt["id"])["status"] == "active"
        assert _get_event_row(conn, book_id, ev_fact["id"])["status"] == "active"
        assert _get_event_row(conn, book_id, ev_thread["id"])["status"] == "active"

        # Đóng lần lượt từng mục và tính lại
        update_foreshadow(conn, debt["id"], {"status": "resolved"})
        refresh_story_event_status(conn, book_id)
        conn.commit()
        assert _get_event_row(conn, book_id, ev_debt["id"])["status"] == "digested"
        assert _get_event_row(conn, book_id, ev_fact["id"])["status"] == "active"

        update_story_fact(conn, fact["id"], {"common_knowledge": 1})
        refresh_story_event_status(conn, book_id)
        conn.commit()
        assert _get_event_row(conn, book_id, ev_fact["id"])["status"] == "digested"
        assert _get_event_row(conn, book_id, ev_thread["id"])["status"] == "active"

        update_plot_thread(conn, thread["id"], {"status": "done"})
        refresh_story_event_status(conn, book_id)
        conn.commit()
        assert _get_event_row(conn, book_id, ev_thread["id"])["status"] == "digested"
    finally:
        conn.close()


def test_c_retired_after_threshold_and_custom_preset_and_chapter_fallback(tmp_path: Path) -> None:
    """(c) Mức 1 cách >= 20 chương -> retired, 19 -> không; đổi preset = 5; chưa dùng lấy số chương."""
    conn = open_database(tmp_path / "forgetting_c.db")
    try:
        book = create_book(conn, "Sách quên C")
        book_id = book["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})

        chapters = []
        for idx in range(1, 22):
            ch = create_chapter(conn, book_id, f"Chương {idx}", number=idx)
            save_chapter_content(conn, ch["id"], f"Nội dung chương {idx}.")
            chapters.append(ch)

        ev_used_20 = create_story_event(
            conn,
            book_id,
            {"chapter_id": chapters[0]["id"], "content": "Dùng ở ch1.", "character_ids": [lan["id"]], "importance": 1},
        )
        ev_used_19 = create_story_event(
            conn,
            book_id,
            {"chapter_id": chapters[0]["id"], "content": "Dùng ở ch2.", "character_ids": [lan["id"]], "importance": 1},
        )
        ev_unused_ch1 = create_story_event(
            conn,
            book_id,
            {"chapter_id": chapters[0]["id"], "content": "Chưa dùng ch1.", "character_ids": [lan["id"]], "importance": 1},
        )
        ev_unused_ch16 = create_story_event(
            conn,
            book_id,
            {"chapter_id": chapters[15]["id"], "content": "Chưa dùng ch16.", "character_ids": [lan["id"]], "importance": 1},
        )
        conn.execute("UPDATE story_event SET last_used_chapter_number = 1 WHERE id = ?", (ev_used_20["id"],))
        conn.execute("UPDATE story_event SET last_used_chapter_number = 2 WHERE id = ?", (ev_used_19["id"],))
        conn.commit()

        refresh_story_event_status(conn, book_id)
        conn.commit()
        assert _get_event_row(conn, book_id, ev_used_20["id"])["status"] == "retired"
        assert _get_event_row(conn, book_id, ev_used_19["id"])["status"] == "active"
        assert _get_event_row(conn, book_id, ev_unused_ch1["id"])["status"] == "retired"
        assert _get_event_row(conn, book_id, ev_unused_ch16["id"])["status"] == "active"

        # Đổi preset sách event_retire_after_chapters = 5 -> ch16 (21 - 16 = 5) cũng retired
        update_preset(conn, book_id, {"event_retire_after_chapters": 5})
        refresh_story_event_status(conn, book_id)
        conn.commit()
        assert _get_event_row(conn, book_id, ev_unused_ch16["id"])["status"] == "retired"
    finally:
        conn.close()


def test_d_negative_importance_2_3_and_pin_unpin(tmp_path: Path) -> None:
    """(d) Mức 2/3 cũ lâu không retired; ghim -> active dù gộp và cũ; bỏ ghim -> về theo luật."""
    conn = open_database(tmp_path / "forgetting_d.db")
    try:
        book = create_book(conn, "Sách quên D")
        book_id = book["id"]
        seeded = _seed_act_with_chapter(conn, book_id, importance=3)
        act_id = seeded["act"]["id"]
        ch1_id = seeded["ch1"]["id"]
        lan_id = seeded["lan"]["id"]

        for idx in range(2, 23):
            ch = create_chapter(conn, book_id, f"Chương {idx}", number=idx)
            save_chapter_content(conn, ch["id"], f"Chữ {idx}.")

        ev_imp3 = seeded["ev"]
        ev_imp2 = create_story_event(
            conn,
            book_id,
            {"chapter_id": ch1_id, "content": "Sự kiện mức 2 cũ.", "character_ids": [lan_id], "importance": 2},
        )
        ev_pin_both = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": ch1_id,
                "content": "Sự kiện mức 1 cũ được ghim.",
                "character_ids": [lan_id],
                "importance": 1,
            },
        )
        update_story_event(conn, ev_pin_both["id"], {"pinned": 1})
        fs_closed = create_foreshadow(
            conn,
            book_id,
            {"content": "Nợ đã giải.", "label": "Nợ cũ", "status": "resolved"},
        )
        ev_offstage = create_story_event(
            conn,
            book_id,
            {
                "content": "Sự kiện ngoài trang chưa dùng.",
                "character_ids": [lan_id],
                "importance": 1,
                "offstage": True,
                "foreshadow_id": fs_closed["id"],
            },
        )

        # Trước khi gộp hồi: mức 3 và mức 2 cũ lâu vẫn active; sự kiện ngoài trang chưa dùng vẫn active
        refresh_story_event_status(conn, book_id)
        conn.commit()
        assert _get_event_row(conn, book_id, ev_imp3["id"])["status"] == "active"
        assert _get_event_row(conn, book_id, ev_imp2["id"])["status"] == "active"
        assert _get_event_row(conn, book_id, ev_pin_both["id"])["status"] == "active"
        assert _get_event_row(conn, book_id, ev_offstage["id"])["status"] == "active"

        # Đóng và gộp hồi: ev_pin_both vẫn active nhờ ghim; bỏ ghim -> retired
        close_plot_unit(conn, act_id)
        ai_reply = {
            "act_summary": f"Tóm [E-{ev_imp3['id']}] [E-{ev_imp2['id']}] [E-{ev_pin_both['id']}].",
            "character_now": [],
            "ledger_mismatch": [],
            "arc_so_far": "Xong hồi.",
        }
        transport, _ = _make_queued_transport([ai_reply])
        consolidate_plot_unit(conn, act_id, config=_make_config(), transport=transport)
        assert _get_event_row(conn, book_id, ev_imp3["id"])["status"] == "digested"
        assert _get_event_row(conn, book_id, ev_imp2["id"])["status"] == "digested"
        assert _get_event_row(conn, book_id, ev_pin_both["id"])["status"] == "active"

        update_story_event(conn, ev_pin_both["id"], {"pinned": 0})
        assert _get_event_row(conn, book_id, ev_pin_both["id"])["status"] == "retired"
    finally:
        conn.close()


def test_e_pin_via_update_and_api_and_manual_importance_upgrade(tmp_path: Path) -> None:
    """(e) Ghim qua update_story_event và API PUT đổi status ngay; đổi mức 1->2 hết retired."""
    db_path = tmp_path / "forgetting_e.db"
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204

    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách quên E")
        book_id = book["id"]
        seeded = _seed_act_with_chapter(conn, book_id, importance=1)
        act_id = seeded["act"]["id"]
        ev_id = seeded["ev"]["id"]
        for idx in range(2, 22):
            ch = create_chapter(conn, book_id, f"Chương {idx}", number=idx)
            save_chapter_content(conn, ch["id"], f"Chữ {idx}.")

        close_plot_unit(conn, act_id)
        _consolidate_act(conn, act_id, ev_id)
        assert _get_event_row(conn, book_id, ev_id)["status"] == "retired"

        # Đổi mức tay 1 -> 2 ở hồi đã gộp: hết retired (sang digested), nếu hồi mở -> active
        reopen_plot_unit(conn, act_id)
        assert _get_event_row(conn, book_id, ev_id)["status"] == "retired"
        updated_imp = update_story_event(conn, ev_id, {"importance": 2})
        assert updated_imp["status"] == "active"

        # Đưa về mức 1 -> retired lại, rồi ghim qua API PUT
        updated_back = update_story_event(conn, ev_id, {"importance": 1})
        assert updated_back["status"] == "retired"

        res_pin = client.put(f"/api/story_events/{ev_id}", json={"pinned": 1})
        assert res_pin.status_code == 200
        assert res_pin.json()["status"] == "active"

        res_unpin = client.put(f"/api/story_events/{ev_id}", json={"pinned": 0})
        assert res_unpin.status_code == 200
        assert res_unpin.json()["status"] == "retired"
    finally:
        conn.close()


def test_f_derive_after_save_and_close_plot_unit_refresh_status(tmp_path: Path) -> None:
    """(f) derive_after_save trả status_changed đúng; close_plot_unit gọi tính lại."""
    conn = open_database(tmp_path / "forgetting_f.db")
    try:
        book = create_book(conn, "Sách quên F")
        book_id = book["id"]
        seeded = _seed_act_with_chapter(conn, book_id, importance=1)
        act_id = seeded["act"]["id"]
        ev_old_id = seeded["ev"]["id"]
        ev_normal = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": seeded["ch1"]["id"],
                "content": "Lan pha trà buổi sáng.",
                "character_ids": [seeded["lan"]["id"]],
                "importance": 2,
            },
        )

        # Tạo thêm chương tới chương 21 có chữ -> gọi derive_after_save
        last_ch = None
        for idx in range(2, 22):
            last_ch = create_chapter(conn, book_id, f"Chương {idx}", number=idx)
            save_chapter_content(conn, last_ch["id"], f"Chữ chương {idx}.")
        assert last_ch is not None

        res_derive = derive_after_save(conn, last_ch["id"])
        assert res_derive["status_changed"] == 1
        assert _get_event_row(conn, book_id, ev_old_id)["status"] == "retired"
        assert _get_event_row(conn, book_id, ev_normal["id"])["status"] == "active"

        # Tạo thêm sự kiện mức 1 cũ khác chưa tính lại, rồi gọi close_plot_unit -> tự thành retired, còn ev_normal (chưa gộp) vẫn active
        ev_old2 = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": seeded["ch1"]["id"],
                "content": "Lan quét sân sáng sớm.",
                "character_ids": [seeded["lan"]["id"]],
                "importance": 1,
            },
        )
        assert _get_event_row(conn, book_id, ev_old2["id"])["status"] == "active"

        close_plot_unit(conn, act_id)
        assert _get_event_row(conn, book_id, ev_old2["id"])["status"] == "retired"
        assert _get_event_row(conn, book_id, ev_normal["id"])["status"] == "active"
    finally:
        conn.close()


def test_g_candidates_filter_and_recall_queries_cu_suffix(tmp_path: Path) -> None:
    """(g) Bản giao lọc bỏ digested/retired khỏi đường c/d/e/...; đường g recall_queries giữ kèm (cũ)."""
    conn = open_database(tmp_path / "forgetting_g.db")
    try:
        book = create_book(conn, "Sách quên G")
        book_id = book["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})

        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi 1"})

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        update_chapter_story_days(conn, ch1["id"], 1, 1)
        update_chapter_story_days(conn, ch2["id"], 2, 2)
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung 1.")
        v2 = save_chapter_content(conn, ch2["id"], "Nội dung 2.")
        conn.execute(
            "UPDATE chapter SET summary = 'Tóm tắt 1', summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.execute(
            "UPDATE chapter SET summary = 'Tóm tắt 2', summarized_chapter_version_id = ? WHERE id = ?",
            (v2["id"], ch2["id"]),
        )
        conn.commit()

        fact_closed = create_story_fact(
            conn,
            book_id,
            {"label": "Sự thật cũ", "content": "Đã công khai.", "is_secret": 1, "common_knowledge": 1},
        )
        ev_dig = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": ch1["id"],
                "content": "Lan cất trâm ngọc lục bảo trong rương.",
                "character_ids": [lan["id"], minh["id"]],
                "importance": 2,
                "story_day": 1,
                "day_certainty": "exact",
            },
        )
        ev_ret = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": ch2["id"],
                "content": "Minh nhặt mảnh trâm ngọc vỡ ngoài hiên.",
                "character_ids": [lan["id"], minh["id"]],
                "importance": 1,
                "story_day": 2,
                "day_certainty": "exact",
            },
        )
        ev_act = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": ch2["id"],
                "content": "Lan cất trâm ngọc trong tay áo.",
                "character_ids": [lan["id"]],
                "importance": 2,
                "story_day": 2,
                "day_certainty": "exact",
            },
        )
        create_event_link(
            conn,
            {"story_event_id": ev_dig["id"], "target_table": "story_fact", "target_id": fact_closed["id"]},
        )
        conn.execute("UPDATE story_event SET status = 'digested' WHERE id = ?", (ev_dig["id"],))
        conn.execute("UPDATE story_event SET status = 'retired' WHERE id = ?", (ev_ret["id"],))
        conn.commit()
        rebuild_memory_fts(conn, book_id)

        outline_no_query = {
            "chapter_goal": "Kiểm tra cảnh mới.",
            "time_plan": {"gap_days": 1, "certainty": "exact", "note": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "morning",
                    "location": "Nhà trọ",
                    "pov": f"C-{lan['id']}",
                    "present": [f"C-{lan['id']}", f"C-{minh['id']}"],
                    "purpose": "Mục đích.",
                    "beats": [{"kind": "plot", "facts": [f"F-{fact_closed['id']}"]}],
                }
            ],
            "ends_on": {"kind": "lắng", "text": "Kết."},
            "recall_queries": ["từ khóa không khớp gì cả"],
            "proposals": {},
        }
        preset = get_effective_preset(conn, book_id)
        res_no_hit = gather_candidates(conn, ch3["id"], outline_no_query, preset)

        # Không khớp tìm chữ -> digested/retired không xuất hiện ở đường c, d, e hay bất kỳ đâu
        all_no_hit = "\n".join(
            line for lines in res_no_hit["lines_by_path"].values() for line in lines
        )
        assert f"[E-{ev_dig['id']}]" not in all_no_hit
        assert f"[E-{ev_ret['id']}]" not in all_no_hit
        assert f"[E-{ev_act['id']}]" in all_no_hit

        # Khớp recall_queries (chỉ tìm thấy khi active không chiếm hết hoặc bỏ lọc đường c bằng scene không có người đó ở đường d/c):
        # Đưa ev_dig/ev_ret qua tìm chữ "trâm ngọc" trong cảnh có nhân vật khác (hoặc seen_event_ids chưa chứa chúng vì đã bị lọc ở c/d/e)
        outline_hit = dict(outline_no_query)
        outline_hit["recall_queries"] = ["trâm ngọc"]
        # Đảm bảo ev_act khớp được kiểm ở đường g (cho recent_chapters=0 nếu muốn vào g, hoặc giữ scene không trùng c/d):
        # Kiểm riêng ev_act ở đường g bằng cách tạo thêm sự kiện active không nằm trong recent_chapters/shared_past:
        ev_act_far = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": ch1["id"],
                "content": "Ông hàng xóm nhắc chuyện chiếc trâm ngọc xưa.",
                "character_ids": [],
                "importance": 2,
                "story_day": 1,
                "day_certainty": "exact",
            },
        )
        rebuild_memory_fts(conn, book_id)

        preset_small_c = get_effective_preset(conn, book_id)
        preset_small_c["candidate_caps"]["recent_chapters"] = 1
        res_hit = gather_candidates(conn, ch3["id"], outline_hit, preset_small_c)

        lines_g = res_hit["lines_by_path"]["g"]
        dig_line = next(l for l in lines_g if f"[E-{ev_dig['id']}]" in l)
        ret_line = next(l for l in lines_g if f"[E-{ev_ret['id']}]" in l)
        act_line = next(l for l in lines_g if f"[E-{ev_act_far['id']}]" in l)

        assert dig_line.endswith(" (cũ)")
        assert ret_line.endswith(" (cũ)")
        assert not act_line.endswith(" (cũ)")

        # Ngoài đường g, không đường nào có ev_dig hay ev_ret
        for path_k, lines_k in res_hit["lines_by_path"].items():
            if path_k == "g":
                continue
            joined_k = "\n".join(lines_k)
            assert f"[E-{ev_dig['id']}]" not in joined_k
            assert f"[E-{ev_ret['id']}]" not in joined_k
    finally:
        conn.close()


def test_h_consolidate_still_includes_digested_importance_3_events(tmp_path: Path) -> None:
    """(h) Gộp hồi vẫn đọc sự kiện mức 3 đã digested (gộp lại lần hai vẫn có ở Sự kiện bắt buộc)."""
    conn = open_database(tmp_path / "forgetting_h.db")
    try:
        book = create_book(conn, "Sách quên H")
        seeded = _seed_act_with_chapter(conn, book["id"], importance=3)
        act_id = seeded["act"]["id"]
        ev_id = seeded["ev"]["id"]

        close_plot_unit(conn, act_id)
        _consolidate_act(conn, act_id, ev_id, summary_text="Gộp lần 1.")
        assert _get_event_row(conn, book["id"], ev_id)["status"] == "digested"

        prompt_second = build_consolidate_prompt(conn, act_id, DEFAULT_PRESET)
        idx_req = prompt_second.index("## Sự kiện bắt buộc")
        idx_arc = prompt_second.index("## Arc tới nay")
        required_block = prompt_second[idx_req:idx_arc]
        assert f"[E-{ev_id}]" in required_block
    finally:
        conn.close()


def test_i_preset_event_retire_after_chapters_validation_and_default(tmp_path: Path) -> None:
    """(i) Preset mặc định 20; giá trị 0, 1001, chữ -> lỗi tiếng Việt."""
    assert DEFAULT_PRESET["event_retire_after_chapters"] == 20
    conn = open_database(tmp_path / "forgetting_i.db")
    try:
        book = create_book(conn, "Sách quên I")
        eff = get_effective_preset(conn, book["id"])
        assert eff["event_retire_after_chapters"] == 20

        expected_msg = "Số chương để tạm quên sự kiện phụ phải là số nguyên từ 1 đến 1000."
        for bad_val in (0, 1001, "20", True):
            with pytest.raises(ValueError, match=expected_msg):
                update_preset(conn, book["id"], {"event_retire_after_chapters": bad_val})
    finally:
        conn.close()


def test_j_partially_debt_keeps_active_and_resolving_makes_digested(
    tmp_path: Path,
) -> None:
    """(j) Sự kiện gắn nợ partially -> active sau Gộp hồi; đổi nợ thành resolved -> digested."""
    conn = open_database(tmp_path / "forgetting_j.db")
    try:
        book = create_book(conn, "Sách quên J")
        book_id = book["id"]
        seeded = _seed_act_with_chapter(conn, book_id, importance=2)
        act_id = seeded["act"]["id"]
        ev_id = seeded["ev"]["id"]

        debt = create_foreshadow(
            conn,
            book_id,
            {"content": "Bức ảnh bị cắt nửa", "label": "Ảnh cắt", "status": "partially"},
        )
        create_event_link(
            conn,
            {"story_event_id": ev_id, "target_table": "foreshadow", "target_id": debt["id"]},
        )

        close_plot_unit(conn, act_id)
        _consolidate_act(conn, act_id, ev_id, summary_text="Tóm tắt hồi có nợ giải dở.")
        assert _get_event_row(conn, book_id, ev_id)["status"] == "active"

        update_foreshadow(conn, debt["id"], {"status": "resolved"})
        refresh_story_event_status(conn, book_id)
        conn.commit()
        assert _get_event_row(conn, book_id, ev_id)["status"] == "digested"
    finally:
        conn.close()


def test_k_planned_thread_keeps_active_and_closing_makes_digested(
    tmp_path: Path,
) -> None:
    """(k) Sự kiện gắn tuyến planned -> active sau Gộp hồi; đổi tuyến thành done -> digested."""
    conn = open_database(tmp_path / "forgetting_k.db")
    try:
        book = create_book(conn, "Sách quên K")
        book_id = book["id"]
        seeded = _seed_act_with_chapter(conn, book_id, importance=2)
        act_id = seeded["act"]["id"]
        ev_id = seeded["ev"]["id"]

        thread = create_plot_thread(
            conn,
            book_id,
            {"title": "Tuyến dự kiến", "status": "planned", "level": "sub"},
        )
        create_event_link(
            conn,
            {"story_event_id": ev_id, "target_table": "plot_thread", "target_id": thread["id"]},
        )

        close_plot_unit(conn, act_id)
        _consolidate_act(conn, act_id, ev_id, summary_text="Tóm tắt hồi có tuyến dự kiến.")
        assert _get_event_row(conn, book_id, ev_id)["status"] == "active"

        update_plot_thread(conn, thread["id"], {"status": "done"})
        refresh_story_event_status(conn, book_id)
        conn.commit()
        assert _get_event_row(conn, book_id, ev_id)["status"] == "digested"
    finally:
        conn.close()
