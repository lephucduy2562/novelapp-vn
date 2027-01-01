"""Bộ kiểm thử GD7-NV08: update_state ghi sổ cốt truyện, event_link, mức 3, đường gom e/h, P10/P11."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any
import unicodedata

import httpx
import pytest

from app.context_pack import gather_candidates
from app.pipeline import (
    approve_outline,
    build_update_state_prompt,
    create_writing_run,
    derive_after_save,
    run_update_state,
    undo_chapter_version_changes,
)
from app.preset import get_effective_preset, update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    list_findings,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    accept_proposal,
    create_character,
    create_character_goal,
    create_event_link,
    create_foreshadow,
    create_plot_thread,
    create_story_event,
    create_story_fact,
    dismiss_proposal,
    list_character_knowledge,
    list_event_links,
    list_foreshadow_events,
    list_foreshadows,
    list_ledger_changes,
    list_proposals,
    set_character_knowledge,
    update_foreshadow,
    update_plot_thread,
)
from app.world.foreshadow import _get_foreshadow as get_foreshadow
from app.world.plot_thread import _get_plot_thread as get_plot_thread
from tests.beats_helpers import make_beat

_REPO_ROOT = Path(__file__).resolve().parent.parent

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 10,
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
        {"name": "model-chinh", "provider": "mock", "max_output_tokens": 4096},
    ],
}


def _make_queued_transport(responses: list[dict[str, Any]]) -> httpx.MockTransport:
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        if not queue:
            raise AssertionError("Hết phản hồi giả trong hàng đợi.")
        body = json.loads(request.read().decode("utf-8"))
        item = queue.pop(0)
        status_code = int(item.get("status", 200))
        if status_code != 200:
            return httpx.Response(status_code=status_code, text=str(item.get("text", "err")))
        if body.get("stream"):
            chunk_json = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": item["content"]},
                            "finish_reason": item.get("finish_reason", "stop"),
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10},
                },
                ensure_ascii=False,
            )
            return httpx.Response(
                200,
                content=f"data: {chunk_json}\n\ndata: [DONE]\n\n".encode("utf-8"),
                headers={"content-type": "text/event-stream"},
            )
        resp_body = {
            "id": "chatcmpl-mock",
            "choices": [{"message": {"role": "assistant", "content": item["content"]}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }
        return httpx.Response(status_code=200, json=resp_body)

    return httpx.MockTransport(handler)


def _insert_scene_and_event(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_id: int,
    chapter_version_id: int,
    *,
    scene_index: int = 1,
    content: str,
    quote: str,
    character_ids: list[int],
    hidden_witness_ids: list[int] | None = None,
    story_day: int | None = 5,
    kind: str = "action",
) -> int:
    certainty = "exact" if story_day is not None else "unknown"
    connection.execute(
        "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, location, story_day, day_certainty, created_at) "
        "VALUES (?, ?, ?, 'Bến đò', ?, ?, '2026-11-20T00:00:00Z')",
        (chapter_id, chapter_version_id, scene_index, story_day, certainty),
    )
    cur = connection.execute(
        "INSERT INTO story_event ("
        "book_id, chapter_id, chapter_version_id, scene_index, story_day, "
        "day_certainty, time_of_day, content, character_ids, hidden_witness_ids, "
        "importance, importance_source, status, kind, quote, deleted"
        ") VALUES (?, ?, ?, ?, ?, ?, 'evening', ?, ?, ?, 1, 'derived', 'active', ?, ?, 0)",
        (
            book_id,
            chapter_id,
            chapter_version_id,
            scene_index,
            story_day,
            certainty,
            content,
            json.dumps(character_ids),
            json.dumps(hidden_witness_ids or []),
            kind,
            quote,
        ),
    )
    connection.commit()
    return int(cur.lastrowid)


def _seed_summarized_chapter(
    tmp_path: Path,
    db_name: str,
    chapter_text: str,
    *,
    chapter_number: int = 1,
    story_day: int = 5,
) -> dict[str, Any]:
    conn = open_database(tmp_path / db_name)
    book = create_book(conn, "Sách thử cốt truyện")
    book_id = int(book["id"])
    update_preset(conn, book_id, {"update_state_enabled": True, "brief_enabled": False})
    lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
    minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})
    tam = create_character(conn, book_id, {"name": "Tâm", "tier": "extra"})
    ch = create_chapter(conn, book_id, f"Chương {chapter_number}", number=chapter_number)
    update_chapter_story_days(conn, ch["id"], story_day, story_day)
    ver = save_chapter_content(conn, ch["id"], chapter_text)
    conn.execute(
        "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
        (ver["id"], ch["id"]),
    )
    conn.commit()
    return {
        "conn": conn,
        "book_id": book_id,
        "lan": lan,
        "minh": minh,
        "tam": tam,
        "chapter": ch,
        "version": ver,
        "preset": get_effective_preset(conn, book_id),
    }


def _save_chapter_plan(
    connection: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
) -> None:
    connection.execute(
        "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
        "VALUES (?, ?, '2026-11-20T00:00:00Z', '2026-11-20T00:00:00Z')",
        (chapter_id, json.dumps(outline, ensure_ascii=False)),
    )
    connection.commit()


def _plant_quote_event(
    connection: sqlite3.Connection,
    foreshadow_id: int,
    chapter_id: int,
    *,
    action: str = "plant",
    quote: str = "Câu chứng đã gieo.",
    source: str = "author",
) -> None:
    connection.execute(
        "INSERT INTO foreshadow_event ("
        "foreshadow_id, chapter_id, chapter_version_id, action, quote, source, created_at"
        ") VALUES (?, ?, NULL, ?, ?, ?, '2026-11-20T00:00:00Z')",
        (foreshadow_id, chapter_id, action, quote, source),
    )
    connection.commit()


def _base_state_payload(review: str = "Tóm lượt thử.") -> dict[str, Any]:
    return {
        "review": review,
        "state_changes": [],
        "relation_changes": [],
        "goal_changes": [],
        "knowledge": [],
        "thread_updates": [],
        "debt_updates": [],
        "new_debts": [],
        "address_used": [],
        "core_change_proposals": [],
    }


def test_a_prompt_real_blocks_and_empty_placeholders(tmp_path: Path) -> None:
    """a) Đầu vào thật P1: tuyến chính/phụ, nợ locked không ẩn nội dung, sự thật 3 mức biết, rỗng -> (chưa có)."""
    env = _seed_summarized_chapter(tmp_path, "p1_prompt.db", "Lan đứng ở bến đò.", chapter_number=2)
    conn: sqlite3.Connection = env["conn"]
    try:
        ch_id = env["chapter"]["id"]
        ver_id = env["version"]["id"]
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]

        _insert_scene_and_event(
            conn,
            book_id,
            ch_id,
            ver_id,
            content="Lan đứng ở bến đò.",
            quote="Lan đứng ở bến đò.",
            character_ids=[lan_id],
        )

        # Khi chưa có tuyến / nợ / sự thật
        empty_prompt = build_update_state_prompt(conn, ch_id, env["preset"])
        assert "## Tuyến của arc\n(chưa có)" in empty_prompt
        assert "## Nợ truyện\n(chưa có)" in empty_prompt
        assert "## Sự thật theo dõi\n(chưa có)" in empty_prompt

        # Thêm tuyến chính (có question), tuyến phụ (không question), tuyến done (không hiện)
        pt_main = create_plot_thread(
            conn,
            book_id,
            {"title": "Án mạng bến đò", "level": "main", "status": "active", "question": "Ai giết ông Tư?"},
        )
        pt_sub = create_plot_thread(
            conn,
            book_id,
            {"title": "Mảnh giấy ướt", "level": "sub", "status": "planned", "question": ""},
        )
        pt_done = create_plot_thread(
            conn,
            book_id,
            {"title": "Tuyến đã xong", "level": "sub", "status": "done", "question": "Đã rõ"},
        )

        # Thêm nợ đang mở ở ô locked (vẫn phải hiện đủ nội dung + Lời giải dự kiến + Người mang) và nợ resolved
        d_locked = create_foreshadow(
            conn,
            book_id,
            {
                "label": "Chiếc trâm gãy",
                "content": "Lan giấu trâm dưới gầm giường.",
                "kind": "consequence",
                "weight": "major",
                "status": "partially",
                "holder_character_id": lan_id,
                "payoff_plan": "Minh tìm thấy trâm khi dọn phòng.",
                "earliest_chapter_number": 99,
            },
        )
        d_done = create_foreshadow(
            conn,
            book_id,
            {"label": "Nợ cũ đã xong", "content": "Đã giải", "status": "resolved"},
        )

        # Thêm sự thật theo dõi có đủ 3 mức biết
        sf_secret = create_story_fact(
            conn,
            book_id,
            {
                "label": "Chìa khóa thật",
                "content": "Minh giữ chìa kho thuốc.",
                "is_secret": True,
                "author_only": True,
            },
        )
        set_character_knowledge(conn, sf_secret["id"], lan_id, {"status": "knows", "how": "witnessed"})
        set_character_knowledge(conn, sf_secret["id"], minh_id, {"status": "suspects", "how": "inferred"})
        tam_id = env["tam"]["id"]
        set_character_knowledge(
            conn,
            sf_secret["id"],
            tam_id,
            {"status": "believes_false", "how": "lied_to", "belief_text": "Chìa đã rơi xuống sông"},
        )

        real_prompt = build_update_state_prompt(conn, ch_id, env["preset"])
        assert f"- T-{pt_main['id']} Án mạng bến đò (chính): Ai giết ông Tư?" in real_prompt
        assert f"- T-{pt_sub['id']} Mảnh giấy ướt (phụ)\n" in real_prompt
        assert f"T-{pt_done['id']}" not in real_prompt

        assert (
            f"- D-{d_locked['id']} Chiếc trâm gãy (hậu quả, chính, đã giải một phần): "
            "Lan giấu trâm dưới gầm giường."
        ) in real_prompt
        assert "  Lời giải dự kiến: Minh tìm thấy trâm khi dọn phòng." in real_prompt
        assert f"  Người mang: C-{lan_id} Lan." in real_prompt
        assert f"D-{d_done['id']}" not in real_prompt

        assert f"- F-{sf_secret['id']} Chìa khóa thật: Minh giữ chìa kho thuốc. (chỉ tác giả biết)" in real_prompt
        assert (
            f"  Ai biết: C-{lan_id} Lan (biết); C-{minh_id} Minh (đang ngờ); "
            f"C-{tam_id} Tâm (tin sai: Chìa đã rơi xuống sông)"
        ) in real_prompt
    finally:
        conn.close()


def test_b_knowledge_rules_u5_author_wins_and_reader_knows(tmp_path: Path) -> None:
    """b) knowledge: vắng mặt -> U5; biết lén -> nhận; event_ref lạ -> U5; U2 bỏ; author thắng; reader_knows_from."""
    text = (
        "Lan nói với Minh về con dấu giả. Tâm nấp sau cánh cửa nghe trọn câu chuyện. "
        "Một cơn gió thổi qua sân gạch."
    )
    env = _seed_summarized_chapter(tmp_path, "p3_knowledge.db", text, chapter_number=4, story_day=12)
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch_id = env["chapter"]["id"]
        ver_id = env["version"]["id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]
        tam_id = env["tam"]["id"]

        # Sự kiện 0: Lan và Minh có mặt, Tâm biết lén
        ev_0 = _insert_scene_and_event(
            conn,
            book_id,
            ch_id,
            ver_id,
            content="Lan nói với Minh về con dấu giả.",
            quote="Lan nói với Minh về con dấu giả.",
            character_ids=[lan_id, minh_id],
            hidden_witness_ids=[tam_id],
            story_day=12,
        )
        # Sự kiện 1: chỉ Lan có mặt
        _insert_scene_and_event(
            conn,
            book_id,
            ch_id,
            ver_id,
            scene_index=2,
            content="Lan ra sân gạch.",
            quote="Một cơn gió thổi qua sân gạch.",
            character_ids=[lan_id],
            story_day=12,
        )

        sf_seal = create_story_fact(
            conn, book_id, {"label": "Con dấu giả", "content": "Con dấu trong hộp là giả."}
        )
        sf_author = create_story_fact(
            conn, book_id, {"label": "Mật thư cũ", "content": "Tác giả đã khóa mức biết của Lan."}
        )
        set_character_knowledge(conn, sf_author["id"], lan_id, {"status": "suspects", "how": "inferred"})

        payload = _base_state_payload()
        payload["knowledge"] = [
            # Tâm biết lén ở ev_0 -> nhận + đặt reader_knows_from_chapter_number=4
            {
                "character": f"C-{tam_id}",
                "fact_id": f"F-{sf_seal['id']}",
                "status": "knows",
                "how": "told",
                "told_by": "C-999",  # told_by lạ -> coi như trống, không bỏ mục
                "via": "overheard",
                "belief_text": None,
                "event_ref": 0,
                "quote": "Tâm nấp sau cánh cửa nghe trọn câu chuyện.",
            },
            # Minh vắng mặt ở ev_1 -> bỏ + U5
            {
                "character": f"C-{minh_id}",
                "fact_id": f"F-{sf_seal['id']}",
                "status": "suspects",
                "how": "inferred",
                "told_by": None,
                "via": "trace",
                "belief_text": "",
                "event_ref": 1,
                "quote": "Một cơn gió thổi qua sân gạch.",
            },
            # event_ref lạ (99) -> bỏ + U5
            {
                "character": f"C-{minh_id}",
                "fact_id": f"F-{sf_seal['id']}",
                "status": "believes_false",
                "how": "lied_to",
                "told_by": f"C-{lan_id}",
                "via": "in_person",
                "belief_text": "Con dấu là thật",
                "event_ref": 99,
                "quote": "Lan nói với Minh về con dấu giả.",
            },
            # câu trích bịa -> U2 bỏ, không ghi U5 hay event_link
            {
                "character": f"C-{minh_id}",
                "fact_id": f"F-{sf_seal['id']}",
                "status": "knows",
                "how": "witnessed",
                "told_by": None,
                "via": "in_person",
                "belief_text": None,
                "event_ref": 0,
                "quote": "Câu trích không hề tồn tại trong chương.",
            },
            # hàng tác giả đặt -> giữ nguyên, vào dropped
            {
                "character": f"C-{lan_id}",
                "fact_id": f"F-{sf_author['id']}",
                "status": "knows",
                "how": "witnessed",
                "told_by": None,
                "via": "in_person",
                "belief_text": None,
                "event_ref": 0,
                "quote": "Lan nói với Minh về con dấu giả.",
            },
        ]

        transport = _make_queued_transport([{"content": json.dumps(payload, ensure_ascii=False)}])
        res = run_update_state(conn, ch_id, config=_TEST_AI_CONFIG, transport=transport)

        # Kiểm Tâm được nhận
        k_seal = list_character_knowledge(conn, sf_seal["id"])
        assert len(k_seal) == 1
        assert k_seal[0]["character_id"] == tam_id
        assert k_seal[0]["status"] == "knows"
        assert k_seal[0]["how"] == "told"
        assert k_seal[0]["via"] == "overheard"
        assert k_seal[0]["told_by_character_id"] is None
        assert k_seal[0]["since_day"] == 12
        assert k_seal[0]["source_story_event_id"] == ev_0
        assert k_seal[0]["source"] == "ai"

        # reader_knows_from_chapter_number đặt = 4
        sf_reloaded = conn.execute(
            "SELECT reader_knows_from_chapter_number FROM story_fact WHERE id = ?",
            (sf_seal["id"],),
        ).fetchone()
        assert sf_reloaded["reader_knows_from_chapter_number"] == 4

        # Hàng tác giả giữ nguyên
        k_author = list_character_knowledge(conn, sf_author["id"])
        assert len(k_author) == 1
        assert k_author[0]["status"] == "suspects"
        assert k_author[0]["source"] == "author"
        assert any(
            d["message"] == "knowledge[5]: hàng ai biết do tác giả đặt, giữ nguyên."
            for d in res["dropped"]
        )

        # Đúng một event_link action = 'knows'
        sf_links = list_event_links(conn, target_table="story_fact", target_id=sf_seal["id"])
        assert len(sf_links) == 1
        assert sf_links[0]["story_event_id"] == ev_0
        assert sf_links[0]["action"] == "knows"

        # Phát hiện U5 đúng từng chữ
        findings = list_findings(conn, ch_id)
        u5_list = [f for f in findings if f["rule_id"] == "U5"]
        assert len(u5_list) == 2
        assert all(f["source"] == "knowledge" and f["severity"] == "observe" for f in u5_list)
        assert (
            u5_list[0]["advice"]
            == 'Minh được ghi là đang ngờ "Con dấu giả" nhưng không có mặt ở sự kiện làm căn cứ; mã bỏ.'
        )
        assert (
            u5_list[1]["advice"]
            == 'Minh được ghi là tin sai "Con dấu giả" nhưng không có mặt ở sự kiện làm căn cứ; mã bỏ.'
        )
        assert any(d["code"] == "U2" for d in res["dropped"])
    finally:
        conn.close()


def test_c_thread_updates_advanced_sub_main_proposal_and_done_u3(tmp_path: Path) -> None:
    """c) thread_updates: advanced, sub resolved -> done, main resolved -> thread_close, done -> U3 bỏ."""
    text = "Lan lần theo dấu chân tới bến. Minh khóa cửa kho. Mọi manh mối đều dẫn về nhà cũ."
    env = _seed_summarized_chapter(tmp_path, "p4_threads.db", text, chapter_number=6, story_day=20)
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch_id = env["chapter"]["id"]
        ver_id = env["version"]["id"]
        lan_id = env["lan"]["id"]

        ev_0 = _insert_scene_and_event(
            conn,
            book_id,
            ch_id,
            ver_id,
            content="Lan lần theo dấu chân tới bến.",
            quote="Lan lần theo dấu chân tới bến.",
            character_ids=[lan_id],
        )

        pt_adv = create_plot_thread(conn, book_id, {"title": "Tìm nhân chứng", "level": "sub", "status": "planned"})
        pt_sub = create_plot_thread(conn, book_id, {"title": "Khóa cửa kho", "level": "sub", "status": "active"})
        pt_main = create_plot_thread(conn, book_id, {"title": "Bí mật nhà cũ", "level": "main", "status": "active"})
        pt_done = create_plot_thread(conn, book_id, {"title": "Tuyến đã đóng", "level": "sub", "status": "done"})
        # GD5-NV10 A5 bảo vệ tuyến source='author'; đặt source='ai' cho các tuyến AI cập nhật trong ca này
        conn.execute(
            "UPDATE plot_thread SET source = 'ai' WHERE id IN (?, ?, ?)",
            (pt_adv["id"], pt_sub["id"], pt_main["id"]),
        )
        conn.commit()

        payload = _base_state_payload()
        payload["thread_updates"] = [
            {
                "thread_id": f" T-{pt_adv['id']} ",
                "progress": "advanced",
                "note": "Lan đã tới bến.",
                "event_ref": 0,
                "quote": "Lan lần theo dấu chân tới bến.",
            },
            {
                "thread_id": f"T-{pt_sub['id']}",
                "progress": "resolved",
                "note": "Kho đã khóa xong.",
                "event_ref": 0,
                "quote": "Minh khóa cửa kho.",
            },
            {
                "thread_id": f"T-{pt_main['id']}",
                "progress": "resolved",
                "note": "Tất cả rõ ràng tại nhà cũ.",
                "event_ref": 0,
                "quote": "Mọi manh mối đều dẫn về nhà cũ.",
            },
            {
                "thread_id": f"T-{pt_done['id']}",
                "progress": "advanced",
                "note": "Chạm tuyến đã đóng.",
                "event_ref": 0,
                "quote": "Lan lần theo dấu chân tới bến.",
            },
        ]

        transport = _make_queued_transport([{"content": json.dumps(payload, ensure_ascii=False)}])
        res = run_update_state(conn, ch_id, config=_TEST_AI_CONFIG, transport=transport)

        assert any(d["code"] == "U3" and f"T-{pt_done['id']}" in d["message"] for d in res["dropped"])

        adv_after = get_plot_thread(conn, pt_adv["id"])
        assert adv_after["status"] == "active"
        assert adv_after["opened_chapter_number"] == 6
        assert adv_after["last_progress_chapter_number"] == 6
        assert adv_after["closed_chapter_number"] is None

        sub_after = get_plot_thread(conn, pt_sub["id"])
        assert sub_after["status"] == "done"
        assert sub_after["closed_chapter_number"] == 6
        assert sub_after["last_progress_chapter_number"] == 6

        main_after = get_plot_thread(conn, pt_main["id"])
        assert main_after["status"] == "active"
        assert main_after["closed_chapter_number"] is None
        assert main_after["last_progress_chapter_number"] == 6

        props = list_proposals(conn, ch_id)
        close_props = [p for p in props if p["kind"] == "thread_close"]
        assert len(close_props) == 1
        assert close_props[0]["character_id"] is None
        assert close_props[0]["payload_json"] == {
            "plot_thread_id": pt_main["id"],
            "title": "Bí mật nhà cũ",
            "note": "Tất cả rõ ràng tại nhà cũ.",
            "quote": "Mọi manh mối đều dẫn về nhà cũ.",
            "story_event_id": ev_0,
            "chapter_number": 6,
        }

        # Nhận đề xuất -> đóng tuyến main đúng số chương
        accepted = accept_proposal(conn, close_props[0]["id"], {})
        assert accepted["status"] == "accepted"
        main_closed = get_plot_thread(conn, pt_main["id"])
        assert main_closed["status"] == "done"
        assert main_closed["closed_chapter_number"] == 6
        assert main_closed["last_progress_chapter_number"] == 6

        # Tuyến đã đổi trạng thái trước khi nhận đề xuất mới -> ValueError đúng chữ
        pt_changed = create_plot_thread(
            conn, book_id, {"title": "Tuyến đổi trạng thái", "level": "main", "status": "active"}
        )
        cur_p = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'thread_close', NULL, ?, 'pending', '2026-11-20T00:00:00Z')",
            (
                book_id,
                ver_id,
                json.dumps(
                    {
                        "plot_thread_id": pt_changed["id"],
                        "title": "Tuyến đổi trạng thái",
                        "note": "Xong",
                        "quote": "Mọi manh mối đều dẫn về nhà cũ.",
                        "story_event_id": ev_0,
                        "chapter_number": 6,
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()
        update_plot_thread(conn, pt_changed["id"], {"status": "dropped"})
        with pytest.raises(ValueError, match="Tuyến này đã đổi trạng thái, không đóng được nữa."):
            accept_proposal(conn, int(cur_p.lastrowid), {})
    finally:
        conn.close()


def test_d_debt_updates_downgrade_u6_modes_drop_and_resolved_u3(tmp_path: Path) -> None:
    """d) debt_updates: hạ U6 (ngoài kế hoạch / chưa tới cổng), giải qua cổng & không dàn ý, partial, drop, resolved U3."""
    text = (
        "Lan nhắc lại chiếc nhẫn cũ. Minh mở hộp gỗ lấy lá thư đã nuôi từ lâu. "
        "Lan phá vỡ niêm phong thứ ba. Minh xé tờ giấy nợ không còn giá trị. "
        "Lan chạm nhẹ vào chiếc hộp sắt. Minh vứt chiếc áo cũ xuống sông."
    )
    env = _seed_summarized_chapter(tmp_path, "p5_debts.db", text, chapter_number=10, story_day=30)
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch10_id = env["chapter"]["id"]
        ver10_id = env["version"]["id"]
        lan_id = env["lan"]["id"]

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        _insert_scene_and_event(
            conn,
            book_id,
            ch10_id,
            ver10_id,
            content="Các việc xảy ra với nợ truyện.",
            quote="Lan nhắc lại chiếc nhẫn cũ.",
            character_ids=[lan_id],
        )

        # Nợ 1: đủ nuôi (eligible) nhưng dàn ý KHÔNG có nhịp giải -> hạ U6 "ngoài kế hoạch"
        d_no_beat = create_foreshadow(
            conn, book_id, {"label": "Chiếc nhẫn cũ", "content": "Nhẫn của mẹ", "status": "open"}
        )
        _plant_quote_event(conn, d_no_beat["id"], ch1["id"], action="plant")
        _plant_quote_event(conn, d_no_beat["id"], ch2["id"], action="hint")

        # Nợ 2: có nhịp giải trong dàn ý nhưng là nợ major mới gieo 1 lần -> ô locked -> hạ U6 "chưa tới cổng"
        d_locked = create_foreshadow(
            conn, book_id, {"label": "Chiếc hộp sắt", "content": "Hộp sắt khóa", "weight": "major", "status": "open"}
        )
        _plant_quote_event(conn, d_locked["id"], ch1["id"], action="plant")

        # Nợ 3: đủ nuôi (eligible) + dàn ý có nhịp payoff -> resolved + payoff_mode
        d_ready = create_foreshadow(
            conn, book_id, {"label": "Lá thư hộp gỗ", "content": "Thư thú tội", "status": "open"}
        )
        _plant_quote_event(conn, d_ready["id"], ch1["id"], action="plant")
        _plant_quote_event(conn, d_ready["id"], ch2["id"], action="hint")

        # Nợ 4: partial được nhận -> partially
        d_partial = create_foreshadow(
            conn, book_id, {"label": "Niêm phong thứ ba", "content": "Ba lớp khóa", "status": "open"}
        )
        _plant_quote_event(conn, d_partial["id"], ch1["id"], action="plant")
        _plant_quote_event(conn, d_partial["id"], ch2["id"], action="hint")

        # Nợ 5: drop -> lập debt_drop
        d_drop = create_foreshadow(
            conn, book_id, {"label": "Tờ giấy nợ", "content": "Giấy nợ cũ", "status": "open"}
        )
        # GD5-NV10 A5 bảo vệ nợ source='author'; đặt source='ai' để kiểm luồng AI cập nhật nợ/hạ U6
        conn.execute(
            "UPDATE foreshadow SET source = 'ai' WHERE id IN (?, ?, ?, ?, ?)",
            (d_no_beat["id"], d_locked["id"], d_ready["id"], d_partial["id"], d_drop["id"]),
        )
        conn.commit()

        # Nợ 6: đã resolved từ trước -> U3 bỏ, không ghi foreshadow_event mới
        d_closed = create_foreshadow(
            conn, book_id, {"label": "Áo cũ", "content": "Áo đã vứt", "status": "resolved"}
        )

        outline_ch10 = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Bến đò",
                    "pov": f"C-{lan_id}",
                    "present": [f"C-{lan_id}"],
                    "beats": [
                        make_beat(
                            "Chạm các nợ",
                            debt_actions=[
                                {"debt_id": f"D-{d_no_beat['id']}", "action": "hint", "mode": "passing_detail"},
                                {"debt_id": f"D-{d_locked['id']}", "action": "payoff", "mode": "evidence"},
                                {"debt_id": f"D-{d_ready['id']}", "action": "payoff", "mode": "confession"},
                                {"debt_id": f"D-{d_partial['id']}", "action": "partial", "mode": "recontext"},
                            ],
                        )
                    ],
                }
            ]
        }
        _save_chapter_plan(conn, ch10_id, outline_ch10)

        payload = _base_state_payload()
        payload["debt_updates"] = [
            {"debt_id": f"D-{d_no_beat['id']}", "action": "payoff", "event_ref": 0, "quote": "Lan nhắc lại chiếc nhẫn cũ."},
            {"debt_id": f"D-{d_locked['id']}", "action": "payoff", "event_ref": 0, "quote": "Lan chạm nhẹ vào chiếc hộp sắt."},
            {"debt_id": f"D-{d_ready['id']}", "action": "payoff", "event_ref": 0, "quote": "Minh mở hộp gỗ lấy lá thư đã nuôi từ lâu."},
            {"debt_id": f"D-{d_partial['id']}", "action": "partial", "event_ref": 0, "quote": "Lan phá vỡ niêm phong thứ ba."},
            {"debt_id": f"D-{d_drop['id']}", "action": "drop", "event_ref": 0, "quote": "Minh xé tờ giấy nợ không còn giá trị."},
            {"debt_id": f"D-{d_closed['id']}", "action": "mention", "event_ref": 0, "quote": "Minh vứt chiếc áo cũ xuống sông."},
        ]

        transport = _make_queued_transport([{"content": json.dumps(payload, ensure_ascii=False)}])
        res = run_update_state(conn, ch10_id, config=_TEST_AI_CONFIG, transport=transport)

        assert any(d["code"] == "U3" and f"D-{d_closed['id']}" in d["message"] for d in res["dropped"])
        assert list_foreshadow_events(conn, d_closed["id"]) == []

        # d_no_beat bị hạ thành mention, plant_mode='passing_detail', nợ vẫn open
        evs_no_beat = [e for e in list_foreshadow_events(conn, d_no_beat["id"]) if e["chapter_id"] == ch10_id]
        assert len(evs_no_beat) == 1
        assert evs_no_beat[0]["action"] == "mention"
        assert evs_no_beat[0]["plant_mode"] == "passing_detail"
        assert evs_no_beat[0]["source"] == "ai"
        assert get_foreshadow(conn, d_no_beat["id"])["status"] == "open"

        # d_locked bị hạ thành mention, nợ vẫn open
        evs_locked = [e for e in list_foreshadow_events(conn, d_locked["id"]) if e["chapter_id"] == ch10_id]
        assert len(evs_locked) == 1
        assert evs_locked[0]["action"] == "mention"
        assert get_foreshadow(conn, d_locked["id"])["status"] == "open"

        # Phát hiện U6 đúng chữ
        u6_list = [f for f in list_findings(conn, ch10_id) if f["rule_id"] == "U6"]
        assert len(u6_list) == 2
        assert all(f["source"] == "plot" and f["severity"] == "suggest" for f in u6_list)
        assert "ngoài kế hoạch" in u6_list[0]["advice"]
        assert "chưa tới cổng" in u6_list[1]["advice"]

        # d_ready -> resolved, payoff_mode='confession'
        assert get_foreshadow(conn, d_ready["id"])["status"] == "resolved"
        evs_ready = [e for e in list_foreshadow_events(conn, d_ready["id"]) if e["chapter_id"] == ch10_id]
        assert evs_ready[0]["action"] == "payoff"
        assert evs_ready[0]["payoff_mode"] == "confession"

        # d_partial -> partially
        assert get_foreshadow(conn, d_partial["id"])["status"] == "partially"

        # d_drop -> không ghi lần chạm, lập đề xuất debt_drop
        assert list_foreshadow_events(conn, d_drop["id"]) == []
        drop_props = [p for p in list_proposals(conn, ch10_id) if p["kind"] == "debt_drop"]
        assert len(drop_props) == 1
        assert drop_props[0]["character_id"] is None
        accept_proposal(conn, drop_props[0]["id"], {})
        assert get_foreshadow(conn, d_drop["id"])["status"] == "dropped"

        # Nợ đã đổi trạng thái trước khi nhận debt_drop -> ValueError
        d_other = create_foreshadow(conn, book_id, {"label": "Nợ đổi", "content": "Nội dung"})
        cur_dp = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'debt_drop', NULL, ?, 'pending', '2026-11-20T00:00:00Z')",
            (book_id, ver10_id, json.dumps({"foreshadow_id": d_other["id"], "label": "Nợ đổi", "quote": "q", "story_event_id": None})),
        )
        conn.commit()
        update_foreshadow(conn, d_other["id"], {"status": "resolved"})
        with pytest.raises(ValueError, match="Nợ truyện này đã đổi trạng thái, không bỏ được nữa."):
            accept_proposal(conn, int(cur_dp.lastrowid), {})

        # Chương viết tay không có dàn ý đã duyệt, nợ qua cổng -> nhận payoff
        ch11 = create_chapter(conn, book_id, "Chương 11", number=11)
        v11 = save_chapter_content(conn, ch11["id"], "Lan trả lại chiếc nhẫn cũ.")
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (v11["id"], ch11["id"]))
        conn.commit()
        _insert_scene_and_event(
            conn,
            book_id,
            ch11["id"],
            v11["id"],
            content="Lan trả nhẫn.",
            quote="Lan trả lại chiếc nhẫn cũ.",
            character_ids=[lan_id],
            story_day=31,
        )
        p11 = _base_state_payload()
        p11["debt_updates"] = [
            {"debt_id": f"D-{d_no_beat['id']}", "action": "payoff", "event_ref": 0, "quote": "Lan trả lại chiếc nhẫn cũ."}
        ]
        t11 = _make_queued_transport([{"content": json.dumps(p11, ensure_ascii=False)}])
        run_update_state(conn, ch11["id"], config=_TEST_AI_CONFIG, transport=t11)
        assert get_foreshadow(conn, d_no_beat["id"])["status"] == "resolved"
    finally:
        conn.close()


def test_e_new_debts_dedup_prev_chapter_cap_life_beats_and_plant(tmp_path: Path) -> None:
    """e) new_debts: trùng nợ mở, trùng chương liền trước, trần 2, nhịp life không/có debt_actions, plant."""
    text = (
        "Lan nhặt mẩu giấy rách trong bếp. "
        "Minh nhìn chằm chằm chiếc cúc áo rơi. "
        "Lan hứa sẽ hỏi lại ông lái đò. "
        "Chiếc đồng hồ ngừng chạy đúng nửa đêm. "
        "Ngọn đèn dầu chớp nhẹ trên bàn. "
        "Cánh cửa sổ khép hờ trong gió."
    )
    env = _seed_summarized_chapter(tmp_path, "p6_new_debts.db", text, chapter_number=2, story_day=10)
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch2_id = env["chapter"]["id"]
        ver2_id = env["version"]["id"]
        lan_id = env["lan"]["id"]

        # Chương 1 có nợ AI tạo (dù đã resolved vẫn chặn trùng ở chương liền trước)
        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        d_open = create_foreshadow(
            conn, book_id, {"label": "Chiếc cúc áo rơi", "content": "Cúc áo đồng", "status": "open"}
        )
        d_prev_ai = conn.execute(
            "INSERT INTO foreshadow ("
            "book_id, content, status, planted_chapter_number, kind, label, weight, source, deleted"
            ") VALUES (?, 'Mẩu giấy', 'resolved', 1, 'setup', 'Mẩu giấy rách', 'minor', 'ai', 0)",
            (book_id,),
        )
        prev_ai_id = int(d_prev_ai.lastrowid)
        _plant_quote_event(conn, prev_ai_id, ch1["id"], action="plant", source="ai")

        # Cảnh 1: life thuần túy không debt_actions; Cảnh 2: life có debt_actions; Cảnh 3: plot bình thường
        _insert_scene_and_event(
            conn, book_id, ch2_id, ver2_id, scene_index=1,
            content="Cảnh đời thường.", quote="Ngọn đèn dầu chớp nhẹ trên bàn.", character_ids=[lan_id],
        )
        _insert_scene_and_event(
            conn, book_id, ch2_id, ver2_id, scene_index=2,
            content="Cảnh đời thường có debt_actions.", quote="Chiếc đồng hồ ngừng chạy đúng nửa đêm.", character_ids=[lan_id],
        )
        ev_2 = _insert_scene_and_event(
            conn, book_id, ch2_id, ver2_id, scene_index=3,
            content="Cảnh chính.", quote="Lan hứa sẽ hỏi lại ông lái đò.", character_ids=[lan_id],
        )

        outline = {
            "scenes": [
                {"scene_index": 1, "location": "Bếp", "pov": f"C-{lan_id}", "present": [f"C-{lan_id}"], "beats": [make_beat("Pha trà", kind="life")]},
                {
                    "scene_index": 2,
                    "location": "Phòng",
                    "pov": f"C-{lan_id}",
                    "present": [f"C-{lan_id}"],
                    "beats": [
                        make_beat("Đêm yên", kind="life", debt_actions=[{"debt_id": f"D-{d_open['id']}", "action": "hint"}])
                    ],
                },
                {"scene_index": 3, "location": "Bến", "pov": f"C-{lan_id}", "present": [f"C-{lan_id}"], "beats": [make_beat("Hứa hẹn", kind="plot")]},
            ]
        }
        _save_chapter_plan(conn, ch2_id, outline)

        payload = _base_state_payload()
        payload["new_debts"] = [
            # 1. Trùng nợ đang mở (khác hoa thường, dấu câu, khoảng trắng, NFD)
            {
                "kind": "setup",
                "label": unicodedata.normalize("NFD", "chiếc  cúc áo, rơi!"),
                "holder": f"C-{lan_id}",
                "note": "Trùng nợ mở",
                "event_ref": 2,
                "quote": "Minh nhìn chằm chằm chiếc cúc áo rơi.",
            },
            # 2. Trùng nợ AI chương liền trước
            {
                "kind": "setup",
                "label": "Mẩu  giấy rách?",
                "holder": None,
                "note": "Trùng chương 1",
                "event_ref": 2,
                "quote": "Lan nhặt mẩu giấy rách trong bếp.",
            },
            # 3. Cảnh toàn nhịp life không debt_actions -> bỏ U7
            {
                "kind": "setup",
                "label": "Ngọn đèn chớp",
                "holder": None,
                "note": "Từ cảnh life",
                "event_ref": 0,
                "quote": "Ngọn đèn dầu chớp nhẹ trên bàn.",
            },
            # 4. Cảnh life nhưng có nhịp có debt_actions -> nhận (#1)
            {
                "kind": "question",
                "label": "Đồng hồ ngừng chạy",
                "holder": f"C-{lan_id}",
                "note": "Vì sao đồng hồ dừng lúc nửa đêm?",
                "event_ref": 1,
                "quote": "Chiếc đồng hồ ngừng chạy đúng nửa đêm.",
            },
            # 5. Hợp lệ ở cảnh plot -> nhận (#2)
            {
                "kind": "consequence",
                "label": "Lời hứa với ông lái đò",
                "holder": f"C-{lan_id}",
                "note": "",
                "event_ref": 2,
                "quote": "Lan hứa sẽ hỏi lại ông lái đò.",
            },
            # 6. Mục thứ 3 được xét nhận -> vượt trần -> bỏ U7
            {
                "kind": "setup",
                "label": "Cánh cửa sổ khép hờ",
                "holder": None,
                "note": "Vượt trần",
                "event_ref": 2,
                "quote": "Cánh cửa sổ khép hờ trong gió.",
            },
        ]

        transport = _make_queued_transport([{"content": json.dumps(payload, ensure_ascii=False)}])
        res = run_update_state(conn, ch2_id, config=_TEST_AI_CONFIG, transport=transport)

        ai_debts = [d for d in list_foreshadows(conn, book_id) if d["source"] == "ai" and d["planted_chapter_number"] == 2]
        assert len(ai_debts) == 2
        assert [d["label"] for d in ai_debts] == ["Đồng hồ ngừng chạy", "Lời hứa với ông lái đò"]
        assert ai_debts[0]["weight"] == "minor"
        assert ai_debts[0]["long_running"] == 0
        assert ai_debts[0]["content"] == "Vì sao đồng hồ dừng lúc nửa đêm?"
        assert ai_debts[1]["content"] == "Lời hứa với ông lái đò"
        assert ai_debts[0]["holder_character_id"] == lan_id

        for debt_row, expected_quote in zip(ai_debts, ["Chiếc đồng hồ ngừng chạy đúng nửa đêm.", "Lan hứa sẽ hỏi lại ông lái đò."]):
            fe_rows = list_foreshadow_events(conn, debt_row["id"])
            assert len(fe_rows) == 1
            assert fe_rows[0]["action"] == "plant"
            assert fe_rows[0]["source"] == "ai"
            assert fe_rows[0]["quote"] == expected_quote

        # Liên kết cho nợ #2 trỏ về ev_2
        links_d2 = list_event_links(conn, target_table="foreshadow", target_id=ai_debts[1]["id"])
        assert len(links_d2) == 1
        assert links_d2[0]["story_event_id"] == ev_2
        assert links_d2[0]["action"] == "plant"

        u7_findings = [f for f in list_findings(conn, ch2_id) if f["rule_id"] == "U7"]
        assert len(u7_findings) == 4
        assert all(f["source"] == "plot" and f["severity"] == "observe" for f in u7_findings)
        assert any("trùng nợ D-" in f["advice"] for f in u7_findings)
        assert any("sinh từ cảnh đời thường" in f["advice"] for f in u7_findings)
        assert any("vượt trần 2 nợ mới mỗi chương" in f["advice"] for f in u7_findings)
        assert sum(1 for d in res["dropped"] if d["code"] == "U7") == 4
    finally:
        conn.close()


def test_f_event_link_actions_all_five_lists(tmp_path: Path) -> None:
    """f) event_link: mỗi mục áp của cả 5 danh sách có đúng 1 liên kết & action; mục bị bỏ không có."""
    text = (
        "Lan đặt mục tiêu tìm bức ảnh. "
        "Minh từ bỏ ý định đi xa. "
        "Lan phát hiện sự thật trong ngăn kéo. "
        "Minh thúc đẩy cuộc điều tra. "
        "Lan nhắc tới chiếc vòng cổ. "
        "Minh tìm thấy chìa khóa đồng mới."
    )
    env = _seed_summarized_chapter(tmp_path, "p7_links.db", text, chapter_number=2, story_day=8)
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch_id = env["chapter"]["id"]
        ver_id = env["version"]["id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]

        ev_0 = _insert_scene_and_event(
            conn, book_id, ch_id, ver_id,
            content="Tổng hợp các thay đổi.",
            quote="Lan đặt mục tiêu tìm bức ảnh.",
            character_ids=[lan_id, minh_id],
        )

        goal_old = create_character_goal(conn, minh_id, {"content": "Đi xa", "source": "ai"})
        sf = create_story_fact(conn, book_id, {"label": "Ngăn kéo bí mật", "content": "Có mật thư"})
        pt = create_plot_thread(conn, book_id, {"title": "Điều tra", "level": "sub", "status": "active"})
        conn.execute("UPDATE plot_thread SET source = 'ai' WHERE id = ?", (pt["id"],))
        conn.commit()
        debt = create_foreshadow(conn, book_id, {"label": "Chiếc vòng cổ", "content": "Vòng của mẹ"})

        payload = _base_state_payload()
        payload["goal_changes"] = [
            {"character": f"C-{lan_id}", "goal_id": None, "status": "new", "text": "Tìm bức ảnh", "event_ref": 0, "quote": "Lan đặt mục tiêu tìm bức ảnh."},
            {"character": f"C-{minh_id}", "goal_id": f"G-{goal_old['id']}", "status": "abandoned", "text": "", "event_ref": 0, "quote": "Minh từ bỏ ý định đi xa."},
            {"character": f"C-{lan_id}", "goal_id": None, "status": "new", "text": "Bị bỏ U2", "event_ref": 0, "quote": "Câu trích bịa."},
        ]
        payload["knowledge"] = [
            {"character": f"C-{lan_id}", "fact_id": f"F-{sf['id']}", "status": "knows", "how": "witnessed", "told_by": None, "via": "in_person", "belief_text": None, "event_ref": 0, "quote": "Lan phát hiện sự thật trong ngăn kéo."},
        ]
        payload["thread_updates"] = [
            {"thread_id": f"T-{pt['id']}", "progress": "advanced", "note": "Tiến triển", "event_ref": 0, "quote": "Minh thúc đẩy cuộc điều tra."},
        ]
        payload["debt_updates"] = [
            {"debt_id": f"D-{debt['id']}", "action": "hint", "event_ref": 0, "quote": "Lan nhắc tới chiếc vòng cổ."},
        ]
        payload["new_debts"] = [
            {"kind": "setup", "label": "Chìa khóa đồng", "holder": f"C-{minh_id}", "note": "Chìa lạ", "event_ref": 0, "quote": "Minh tìm thấy chìa khóa đồng mới."},
        ]

        transport = _make_queued_transport([{"content": json.dumps(payload, ensure_ascii=False)}])
        run_update_state(conn, ch_id, config=_TEST_AI_CONFIG, transport=transport)

        all_links = list_event_links(conn, story_event_id=ev_0)
        new_debt_id = next(d["id"] for d in list_foreshadows(conn, book_id) if d["label"] == "Chìa khóa đồng")
        new_goal_id = next(g["id"] for g in conn.execute("SELECT id FROM character_goal WHERE character_id = ?", (lan_id,)).fetchall())

        observed = {(lnk["target_table"], lnk["target_id"], lnk["action"]) for lnk in all_links}
        expected = {
            ("character_goal", new_goal_id, "new"),
            ("character_goal", goal_old["id"], "abandoned"),
            ("story_fact", sf["id"], "knows"),
            ("plot_thread", pt["id"], "advanced"),
            ("foreshadow", debt["id"], "hint"),
            ("foreshadow", new_debt_id, "plant"),
        }
        assert len(all_links) == 6
        assert observed == expected
    finally:
        conn.close()


def test_g_derive_importance_level_3_and_manual_fixed(tmp_path: Path) -> None:
    """g) Mức 3 mới: knows, plant/partial/payoff, thread resolved, main decision + thread; hint âm tính; manual cố định."""
    conn = open_database(tmp_path / "p8_derive.db")
    try:
        book = create_book(conn, "Sách mức 3")
        b_id = book["id"]
        lan = create_character(conn, b_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, b_id, {"name": "Minh", "tier": "support"})
        ch = create_chapter(conn, b_id, "Chương 1", number=1)
        ver = save_chapter_content(conn, ch["id"], "Nội dung.")
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (ver["id"], ch["id"]))
        conn.commit()

        def _add_ev(chars: list[int], kind: str = "action", imp_source: str = "derived") -> int:
            cur = conn.execute(
                "INSERT INTO story_event ("
                "book_id, chapter_id, chapter_version_id, scene_index, story_day, "
                "day_certainty, content, character_ids, importance, importance_source, status, kind, quote, deleted"
                ") VALUES (?, ?, ?, 1, 1, 'exact', 'Sự kiện', ?, 1, ?, 'active', ?, 'q', 0)",
                (b_id, ch["id"], ver["id"], json.dumps(chars), imp_source, kind),
            )
            conn.commit()
            return int(cur.lastrowid)

        ev_knows = _add_ev([lan["id"]])
        ev_plant = _add_ev([lan["id"]])
        ev_payoff = _add_ev([lan["id"]])
        ev_t_close = _add_ev([lan["id"]])
        ev_dec_main = _add_ev([lan["id"]], kind="decision")
        ev_hint_neg = _add_ev([minh["id"]], kind="action")
        ev_dec_sup_neg = _add_ev([minh["id"]], kind="decision")
        ev_manual = _add_ev([lan["id"]], imp_source="manual")

        sf = create_story_fact(conn, b_id, {"label": "S1", "content": "C1"})
        debt = create_foreshadow(conn, b_id, {"label": "D1", "content": "C1"})
        pt = create_plot_thread(conn, b_id, {"title": "T1", "level": "main"})

        create_event_link(conn, ev_knows, {"target_table": "story_fact", "target_id": sf["id"], "action": "knows"})
        create_event_link(conn, ev_plant, {"target_table": "foreshadow", "target_id": debt["id"], "action": "plant"})
        create_event_link(conn, ev_payoff, {"target_table": "foreshadow", "target_id": debt["id"], "action": "payoff"})
        create_event_link(conn, ev_t_close, {"target_table": "plot_thread", "target_id": pt["id"], "action": "resolved"})
        create_event_link(conn, ev_dec_main, {"target_table": "plot_thread", "target_id": pt["id"], "action": None})
        create_event_link(conn, ev_hint_neg, {"target_table": "foreshadow", "target_id": debt["id"], "action": "hint"})
        create_event_link(conn, ev_dec_sup_neg, {"target_table": "plot_thread", "target_id": pt["id"], "action": "advanced"})
        create_event_link(conn, ev_manual, {"target_table": "story_fact", "target_id": sf["id"], "action": "knows"})

        derive_after_save(conn, ch["id"])

        rows = {
            int(r["id"]): int(r["importance"])
            for r in conn.execute("SELECT id, importance FROM story_event WHERE chapter_id = ?", (ch["id"],)).fetchall()
        }
        assert rows[ev_knows] == 3
        assert rows[ev_plant] == 3
        assert rows[ev_payoff] == 3
        assert rows[ev_t_close] == 3
        assert rows[ev_dec_main] == 3
        assert rows[ev_hint_neg] == 1
        assert rows[ev_dec_sup_neg] == 1
        assert rows[ev_manual] == 1
    finally:
        conn.close()


def test_h_candidates_path_e_threads_debts_and_path_h_consequence(tmp_path: Path) -> None:
    """h) Đường e thêm tuyến/nợ (cả action trống); đường h hậu quả phải thấy & không bị cắt."""
    conn = open_database(tmp_path / "p9_cand.db")
    try:
        book = create_book(conn, "Sách gom ứng viên")
        b_id = book["id"]
        lan = create_character(conn, b_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, b_id, {"name": "Minh", "tier": "support"})

        ch1 = create_chapter(conn, b_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, b_id, "Chương 2", number=2)
        update_chapter_story_days(conn, ch1["id"], 1, 2)
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung c1.")
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (v1["id"], ch1["id"]))
        conn.commit()

        # Sự kiện cũ chương 1 không có Lan/Minh để không vào đường a/d/k/c? Chờ: c lấy 2 chương gần nhất!
        # Dùng thêm ch1b, ch1c, ch2 để đẩy ch1 ra khỏi "2 chương gần nhất" (c) nếu muốn test riêng đường e,
        # hoặc tạo sự kiện ở ch1 với ch1..ch10 (9 chương gần nhất theo DEFAULT_CANDIDATE_CAPS["recent_chapters"]=9).
        # Đặt recent_chapters = 1 trong preset để ch1 không nằm trong đường c!
        update_preset(conn, b_id, {"candidate_caps": {"recent_chapters": 1}})
        ch_mid = create_chapter(conn, b_id, "Chương giữa", number=2)
        update_chapter_story_days(conn, ch_mid["id"], 3, 4)
        save_chapter_content(conn, ch_mid["id"], "Nội dung c2.")
        ch_cur = create_chapter(conn, b_id, "Chương đang viết", number=3)

        ev_t = _insert_scene_and_event(
            conn, b_id, ch1["id"], v1["id"], scene_index=1,
            content="Ông lái đò kể chuyện cũ ở bến vắng.",
            quote="q",
            character_ids=[],
            story_day=1,
        )
        ev_d = _insert_scene_and_event(
            conn, b_id, ch1["id"], v1["id"], scene_index=2,
            content="Chìa khóa đồng bị bỏ lại trên gác.",
            quote="q",
            character_ids=[],
            story_day=2,
        )

        pt = create_plot_thread(conn, b_id, {"title": "Chuyện bến vắng", "level": "main"})
        d_linked = create_foreshadow(conn, b_id, {"label": "Chìa đồng", "content": "Cửa kho"})
        # Liên kết cũ action=None và action='hint'
        create_event_link(conn, ev_t, {"target_table": "plot_thread", "target_id": pt["id"], "action": None})
        create_event_link(conn, ev_d, {"target_table": "foreshadow", "target_id": d_linked["id"], "action": "hint"})

        # Nợ hậu quả: 1 của người có mặt (Lan), 1 của người vắng mặt (Minh)
        d_conseq_lan = create_foreshadow(
            conn, b_id,
            {
                "kind": "consequence",
                "label": "Tay trái bị thương",
                "content": "Lan không nâng nổi vật nặng.",
                "holder_character_id": lan["id"],
            },
        )
        d_conseq_minh = create_foreshadow(
            conn, b_id,
            {
                "kind": "consequence",
                "label": "Nợ vắng mặt",
                "content": "Minh đang bị cảm.",
                "holder_character_id": minh["id"],
            },
        )

        outline = {
            "gap_days": 1,
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "location": "Chợ huyện",
                    "pov": f"C-{lan['id']}",
                    "present": [f"C-{lan['id']}"],
                    "beats": [
                        make_beat(
                            "Đẩy tuyến và nợ",
                            threads=[f"T-{pt['id']}"],
                            debt_actions=[{"debt_id": f"D-{d_linked['id']}", "action": "mention"}],
                        )
                    ],
                }
            ],
        }
        res = gather_candidates(conn, ch_cur["id"], outline, get_effective_preset(conn, b_id))
        lines_e = res["lines_by_path"]["e"]
        assert any(f"[E-{ev_t}]" in line for line in lines_e)
        assert any(f"[E-{ev_d}]" in line for line in lines_e)

        lines_h = res["lines_by_path"]["h"]
        expected_h = f"- [D-{d_conseq_lan['id']}] Hậu quả phải thấy của Lan: Tay trái bị thương — Lan không nâng nổi vật nặng."
        assert lines_h == [expected_h]
        assert not any(f"D-{d_conseq_minh['id']}" in line for line in lines_h)
        assert f"D-{d_conseq_lan['id']}" in res["items_by_id"]

        # Kiểm đường h không bị cắt khi vượt total_chars (>= 1000 theo ngưỡng preset)
        _insert_scene_and_event(
            conn, b_id, ch_mid["id"], save_chapter_content(conn, ch_mid["id"], "Ch2.")["id"],
            scene_index=1, content="Sự kiện rất dài " + ("x" * 1200), quote="q", character_ids=[lan["id"]], story_day=3,
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = current_chapter_version_id WHERE id = ?",
            (ch_mid["id"],),
        )
        conn.commit()
        update_preset(conn, b_id, {"candidate_caps": {"recent_chapters": 1, "total_chars": 1000}})
        res_cut = gather_candidates(conn, ch_cur["id"], outline, get_effective_preset(conn, b_id))
        assert res_cut["over_budget"] is True
        assert res_cut["lines_by_path"]["h"] == [expected_h]
    finally:
        conn.close()


def test_i_rerun_idempotent_and_full_undo(tmp_path: Path) -> None:
    """i) Chạy lại 2 lần ra cùng sổ; hoàn tác về sạch như trước lần chạy đầu."""
    text = (
        "Lan nhìn thấy bí mật trên tường. "
        "Minh thúc đẩy tuyến phụ tới hồi kết. "
        "Lan mở được một nửa chiếc rương. "
        "Minh nhặt bức tượng gỗ lạ trên bàn."
    )
    env = _seed_summarized_chapter(tmp_path, "p11_rerun.db", text, chapter_number=3, story_day=15)
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch_id = env["chapter"]["id"]
        ver_id = env["version"]["id"]
        lan_id = env["lan"]["id"]

        _insert_scene_and_event(
            conn, book_id, ch_id, ver_id,
            content="Chuỗi biến cố chương 3.",
            quote="Lan nhìn thấy bí mật trên tường.",
            character_ids=[lan_id],
            story_day=15,
        )

        sf = create_story_fact(conn, book_id, {"label": "Bí mật tường", "content": "Có mật thất"})
        pt_sub = create_plot_thread(conn, book_id, {"title": "Tuyến phụ", "level": "sub", "status": "planned"})
        pt_main = create_plot_thread(conn, book_id, {"title": "Tuyến chính", "level": "main", "status": "active"})
        debt_p = create_foreshadow(conn, book_id, {"label": "Chiếc rương", "content": "Rương khóa", "status": "open"})
        conn.execute("UPDATE plot_thread SET source = 'ai' WHERE id IN (?, ?)", (pt_sub["id"], pt_main["id"]))
        conn.execute("UPDATE foreshadow SET source = 'ai' WHERE id = ?", (debt_p["id"],))
        conn.commit()

        payload = _base_state_payload()
        payload["knowledge"] = [
            {"character": f"C-{lan_id}", "fact_id": f"F-{sf['id']}", "status": "knows", "how": "witnessed", "told_by": None, "via": "in_person", "belief_text": None, "event_ref": 0, "quote": "Lan nhìn thấy bí mật trên tường."}
        ]
        payload["thread_updates"] = [
            {"thread_id": f"T-{pt_sub['id']}", "progress": "resolved", "note": "Xong", "event_ref": 0, "quote": "Minh thúc đẩy tuyến phụ tới hồi kết."},
            {"thread_id": f"T-{pt_main['id']}", "progress": "resolved", "note": "Chờ đóng", "event_ref": 0, "quote": "Minh thúc đẩy tuyến phụ tới hồi kết."},
        ]
        payload["debt_updates"] = [
            {"debt_id": f"D-{debt_p['id']}", "action": "partial", "event_ref": 0, "quote": "Lan mở được một nửa chiếc rương."},
            {"debt_id": f"D-{debt_p['id']}", "action": "drop", "event_ref": 0, "quote": "Lan mở được một nửa chiếc rương."},
        ]
        payload["new_debts"] = [
            {"kind": "setup", "label": "Bức tượng gỗ", "holder": f"C-{lan_id}", "note": "Tượng lạ", "event_ref": 0, "quote": "Minh nhặt bức tượng gỗ lạ trên bàn."}
        ]

        def _snapshot() -> dict[str, Any]:
            sf_r = conn.execute("SELECT reader_knows_from_chapter_number FROM story_fact WHERE id = ?", (sf["id"],)).fetchone()
            return {
                "debts": [(d["label"], d["status"]) for d in list_foreshadows(conn, book_id)],
                "debt_events": conn.execute("SELECT COUNT(*) FROM foreshadow_event").fetchone()[0],
                "knowledge": [(k["character_id"], k["status"]) for k in list_character_knowledge(conn, sf["id"])],
                "reader_knows": sf_r["reader_knows_from_chapter_number"],
                "threads": [(get_plot_thread(conn, pt_sub["id"])["status"], get_plot_thread(conn, pt_main["id"])["status"])],
                "links": [(l["target_table"], l["action"]) for l in list_event_links(conn)],
                "pending_proposals": sorted(p["kind"] for p in list_proposals(conn, ch_id) if p["status"] == "pending"),
            }

        before_snap = _snapshot()

        t1 = _make_queued_transport([{"content": json.dumps(payload, ensure_ascii=False)}])
        run_update_state(conn, ch_id, config=_TEST_AI_CONFIG, transport=t1)
        snap1 = _snapshot()

        t2 = _make_queued_transport([{"content": json.dumps(payload, ensure_ascii=False)}])
        run_update_state(conn, ch_id, config=_TEST_AI_CONFIG, transport=t2)
        snap2 = _snapshot()
        assert snap1 == snap2

        # Hoàn tác mọi thay đổi của phiên bản -> về đúng như trước lần chạy đầu
        undone = undo_chapter_version_changes(conn, ver_id)
        assert undone > 0
        after_undo_snap = _snapshot()
        # pending_proposals giữ khi chỉ undo ledger_change (hành vi hiện có của proposal), các bảng sổ về nguyên bản
        for k_key in ("debts", "debt_events", "knowledge", "reader_knows", "threads", "links"):
            assert after_undo_snap[k_key] == before_snap[k_key]

        # Kiểm thêm done_slots: bỏ qua đề xuất thread_close, chạy lại không lập lại đề xuất đó
        close_prop = next(p for p in list_proposals(conn, ch_id) if p["kind"] == "thread_close")
        dismiss_proposal(conn, close_prop["id"])
        t3 = _make_queued_transport([{"content": json.dumps(payload, ensure_ascii=False)}])
        run_update_state(conn, ch_id, config=_TEST_AI_CONFIG, transport=t3)
        assert [p for p in list_proposals(conn, ch_id) if p["kind"] == "thread_close" and p["status"] == "pending"] == []
    finally:
        conn.close()


def test_j_writing_run_done_respects_update_state_enabled(tmp_path: Path) -> None:
    """j) Nguồn ghi lúc done: bật update_state_enabled -> không ghi source='outline'; tắt -> ghi như cũ trừ nợ đã giải."""
    conn = open_database(tmp_path / "p10_source.db")
    try:
        book = create_book(conn, "Sách nguồn ghi")
        b_id = book["id"]
        lan = create_character(conn, b_id, {"name": "Lan", "tier": "main"})
        pt1 = create_plot_thread(conn, b_id, {"title": "Tuyến 1", "level": "main", "status": "planned"})
        d_open = create_foreshadow(conn, b_id, {"label": "Nợ mở", "content": "Nội dung mở"})
        d_done = create_foreshadow(conn, b_id, {"label": "Nợ đã giải", "content": "Đã xong", "status": "resolved"})

        def _make_outline(thread_id: int, debt_ids: list[int]) -> dict[str, Any]:
            char_ref = f"C-{lan['id']}"
            beat_main = make_beat(
                "Lan bước ra bến đò.",
                kind="plot",
                because="Cần lần theo đầu mối cũ.",
                actors=[char_ref],
                threads=[f"T-{thread_id}"],
                debt_actions=[{"debt_id": f"D-{did}", "action": "hint", "mode": "misread"} for did in debt_ids],
            )
            life_beat = make_beat(
                "Lan pha ấm trà nóng đặt xuống bàn gỗ.",
                kind="life",
                actors=[char_ref],
            )
            return {
                "chapter_goal": "Đi bến đò.",
                "time_plan": {"gap_days": 0, "certainty": "exact", "note": "Nối tiếp ngay"},
                "scenes": [
                    {
                        "scene_index": 1,
                        "day_offset": 0,
                        "flashback_day": None,
                        "time_of_day": "evening",
                        "location": "Bến đò",
                        "pov": char_ref,
                        "present": [char_ref],
                        "purpose": "Gieo chi tiết.",
                        "beats": [beat_main, dict(life_beat), dict(life_beat), dict(life_beat)],
                    },
                    {
                        "scene_index": 2,
                        "day_offset": 0,
                        "flashback_day": None,
                        "time_of_day": "night",
                        "location": "Nhà gỗ",
                        "pov": char_ref,
                        "present": [char_ref],
                        "purpose": "Về nhà.",
                        "beats": [dict(life_beat) for _ in range(4)],
                    },
                ],
                "ends_on": {"kind": "lửng", "text": "Đêm xuống."},
                "recall_queries": [],
                "proposals": {"new_characters": [], "new_threads": [], "new_debts": [], "new_facts": [], "closes_act": False},
            }

        draft_txt = "Lan bước ra bến đò giữa buổi chiều muộn và nhìn xuống mặt nước.\nLan về nhà gỗ đóng cửa lại."
        sum_payload = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Bến đò",
                    "time_of_day": "evening",
                    "time_expr": {"text": "tối", "anchor": "previous_scene", "offset_days": 0, "certainty": "exact"},
                    "present": [{"character": f"C-{lan['id']}", "mode": "active"}],
                    "summary": "Lan ra bến đò rồi về.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Lan bước ra bến đò.",
                    "participants": [f"C-{lan['id']}"],
                    "kind": "action",
                    "quote": "Lan bước ra bến đò giữa buổi chiều muộn và nhìn xuống mặt nước.",
                }
            ],
            "chapter_summary": ("Lan bước ra bến đò giữa buổi chiều muộn. " * 9).strip()[:450],
            "one_line": "Lan ra bến đò.",
            "new_names": [],
            "ends_at": {"location": "Bến đò", "hanging": "Mặt nước lặng."},
        }

        # 1. Bật update_state_enabled=True -> không ghi outline foreshadow_event hay record_plot_thread_progress
        update_preset(conn, b_id, {"plot_density": "slice_of_life", "brief_enabled": False, "auto_refine": False, "update_state_enabled": True})
        ch1 = create_chapter(conn, b_id, "Chương 1", number=1)
        out1 = _make_outline(pt1["id"], [d_open["id"]])
        state_empty = _base_state_payload("Không đổi gì thêm.")
        t_on = _make_queued_transport(
            [
                {"content": json.dumps(out1, ensure_ascii=False)},
                {"content": draft_txt},
                {"content": json.dumps(sum_payload, ensure_ascii=False)},
                {"content": json.dumps(state_empty, ensure_ascii=False)},
            ]
        )
        run1 = create_writing_run(conn, ch1["id"], "Mục tiêu 1", config=_TEST_AI_CONFIG, transport=t_on)
        done1 = approve_outline(conn, run1["id"], out1, config=_TEST_AI_CONFIG, transport=t_on)
        assert done1["status"] == "done", (done1.get("failed_status"), done1.get("error"))
        assert [e for e in list_foreshadow_events(conn, d_open["id"]) if e["source"] == "outline"] == []
        assert get_plot_thread(conn, pt1["id"])["last_progress_chapter_number"] is None

        # 2. Tắt update_state_enabled=False -> ghi source='outline' cho nợ mở, KHÔNG ghi cho nợ đã resolved, và đẩy tuyến
        from app.pipeline import resume_writing_run

        d_will_resolve = create_foreshadow(conn, b_id, {"label": "Nợ sắp giải", "content": "Sắp xong"})
        update_preset(conn, b_id, {"plot_density": "slice_of_life", "brief_enabled": False, "auto_refine": False, "update_state_enabled": False})
        ch2 = create_chapter(conn, b_id, "Chương 2", number=2)
        out2 = _make_outline(pt1["id"], [d_open["id"], d_will_resolve["id"]])
        t_off = _make_queued_transport(
            [
                {"content": json.dumps(out2, ensure_ascii=False)},
                {"content": draft_txt},
                {"status": 500, "text": "Pause before summarize"},
            ]
        )
        run2 = create_writing_run(conn, ch2["id"], "Mục tiêu 2", config=_TEST_AI_CONFIG, transport=t_off)
        paused2 = approve_outline(conn, run2["id"], out2, config=_TEST_AI_CONFIG, transport=t_off)
        assert paused2["status"] == "error"
        # Đánh dấu d_will_resolve đã giải trước khi lượt viết chạm bước done
        update_foreshadow(conn, d_will_resolve["id"], {"status": "resolved"})
        t_res = _make_queued_transport([{"content": json.dumps(sum_payload, ensure_ascii=False)}])
        done2 = resume_writing_run(conn, run2["id"], config=_TEST_AI_CONFIG, transport=t_res)
        assert done2["status"] == "done", (done2.get("failed_status"), done2.get("error"))
        evs_open = [e for e in list_foreshadow_events(conn, d_open["id"]) if e["source"] == "outline"]
        assert len(evs_open) == 1
        assert list_foreshadow_events(conn, d_will_resolve["id"]) == []
        assert list_foreshadow_events(conn, d_done["id"]) == []
        assert get_plot_thread(conn, pt1["id"])["last_progress_chapter_number"] == 2
    finally:
        conn.close()


def test_k_migration_033_from_032_and_constraints(tmp_path: Path) -> None:
    """k) DB bản 032 nâng lên 033: giữ hàng cũ, proposal không cần character_id, ledger_change 4 bảng mới, event_link.action."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    migs_032 = tmp_path / "migs_032"
    migs_032.mkdir()
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 32:
            (migs_032 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v032.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_032) == 32

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách 032', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_ch = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương 1', 0)",
        (book["id"],),
    )
    ch = {"id": int(cur_ch.lastrowid)}
    raw.commit()
    ver = save_chapter_content(raw, ch["id"], "Nội dung.")
    cur_lan = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Lan', '[]', '', 'standard', '', 0, 'main', '{}')",
        (book["id"],),
    )
    lan = {"id": int(cur_lan.lastrowid)}
    cur_ev = raw.execute(
        "INSERT INTO story_event (book_id, story_day, day_certainty, content, character_ids) "
        "VALUES (?, NULL, 'unknown', 'Sự kiện cũ', '[]')",
        (book["id"],),
    )
    ev = {"id": int(cur_ev.lastrowid)}

    cur_p = raw.execute(
        "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
        "VALUES (?, ?, 'core_change', ?, '{\"field\":\"identity\"}', 'pending', '2026-11-20T00:00:00Z')",
        (book["id"], ver["id"], lan["id"]),
    )
    old_prop_id = int(cur_p.lastrowid)
    cur_lc = raw.execute(
        "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, before_json, after_json, undone, created_at) "
        "VALUES (?, 'state_row', 1, 'insert', NULL, '{}', 0, '2026-11-20T00:00:00Z')",
        (ver["id"],),
    )
    old_lc_id = int(cur_lc.lastrowid)
    raw.execute(
        "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id) "
        "VALUES (?, 'character_goal', 1, ?)",
        (ev["id"], ver["id"]),
    )
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        kept_prop = conn.execute("SELECT id, kind, character_id FROM proposal WHERE id = ?", (old_prop_id,)).fetchone()
        assert kept_prop is not None and kept_prop["kind"] == "core_change"
        kept_lc = conn.execute("SELECT id, target_table FROM ledger_change WHERE id = ?", (old_lc_id,)).fetchone()
        assert kept_lc is not None and kept_lc["target_table"] == "state_row"
        old_link = list_event_links(conn, story_event_id=ev["id"])[0]
        assert old_link["action"] is None

        # proposal nhận character_id=NULL và 2 loại mới
        for new_kind in ("debt_drop", "thread_close"):
            conn.execute(
                "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
                "VALUES (?, ?, ?, NULL, '{}', 'pending', '2026-11-20T00:00:01Z')",
                (book["id"], ver["id"], new_kind),
            )
        # ledger_change nhận 4 bảng mới
        for new_tbl in ("foreshadow", "foreshadow_event", "plot_thread", "character_knowledge"):
            conn.execute(
                "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, before_json, after_json, undone, created_at) "
                "VALUES (?, ?, 1, 'insert', NULL, '{}', 0, '2026-11-20T00:00:01Z')",
                (ver["id"], new_tbl),
            )
        el = create_event_link(conn, ev["id"], {"target_table": "foreshadow", "target_id": 9, "action": "plant"})
        assert el["action"] == "plant"
        conn.commit()
    finally:
        conn.close()


def test_l_findings_js_pending_proposals_static() -> None:
    """l) Kiểm tĩnh web/js/findings.js: có 2 nhãn mới, không innerHTML/outerHTML/insertAdjacentHTML/.style."""
    findings_js = (_REPO_ROOT / "web" / "js" / "findings.js").read_text(encoding="utf-8")
    assert "Bỏ chi tiết cần nhớ" in findings_js
    assert "Đóng tuyến chính" in findings_js
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
        assert banned not in findings_js
