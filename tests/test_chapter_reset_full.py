"""Kiểm thử GD7-NV09c: hoàn tác trọn khi viết lại / xóa chương mới nhất (mục đã nhận, luật trùng, địa điểm, mở lại hồi, xem trước)."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.main import create_app
from app.preset import update_preset
from app.pipeline import (
    approve_outline,
    consolidate_plot_unit,
    create_writing_run,
    preview_chapter_reset,
    reset_chapter_ledger,
    run_summarize,
    run_update_state,
)
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    get_book,
    get_chapter,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    accept_proposal,
    address_terms_at,
    close_plot_unit,
    create_address_term,
    create_character,
    create_foreshadow,
    create_lore_entry,
    create_plot_thread,
    create_plot_unit,
    dismiss_proposal,
    list_character_core_versions,
    list_characters,
    list_foreshadows,
    list_ledger_changes,
    list_lore_entries,
    list_plot_threads,
    list_plot_units,
    list_proposals,
    list_state_rows,
    set_chapter_plot_unit,
    update_character,
    update_lore_entry,
)
from tests.beats_helpers import make_beat, make_beats_plan

_REPO_ROOT = Path(__file__).resolve().parent.parent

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


def _make_queue_transport(replies: list[Any]) -> httpx.MockTransport:
    queue = list(replies)

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        if not queue:
            raise httpx.ConnectError("Hết phản hồi giả lập", request=request)
        item = queue.pop(0)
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


def _make_outline(
    char_ref: str,
    *,
    closes_act: bool = False,
) -> dict[str, Any]:
    plot_beat = make_beat(
        "Lan gặp Minh ở bến đò nói chuyện cũ.",
        kind="plot",
        because="Lan cần xác minh phong thư.",
        actors=[char_ref],
    )
    life_beat = make_beat(
        "Lan ngồi xuống ghế gỗ uống ngụm trà ấm.",
        kind="life",
        actors=[char_ref],
    )
    return {
        "chapter_goal": "Lan đi qua bến đò tìm tin.",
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
                "purpose": "Gặp Minh.",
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
    present: list[dict[str, Any]] | None = None,
    participants: list[str] | None = None,
    quote: str = "Lan mở phong thư bên bến đò rồi nhìn Minh.",
    new_names: list[dict[str, str]] | None = None,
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
                "summary": "Lan xem phong thư ở bến đò.",
            }
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Lan mở phong thư ở bến đò.",
                "participants": participants if participants is not None else [char_ref],
                "kind": "action",
                "quote": quote,
            }
        ],
        "chapter_summary": (
            "Lan đi ra bến đò vào buổi sáng để đọc phong thư và trò chuyện cùng Minh trước khi về quán trà. "
            * 4
        ).strip(),
        "one_line": "Lan đọc phong thư ở bến đò.",
        "new_names": new_names if new_names is not None else [],
        "ends_at": {"location": "Quán trà", "hanging": "Chờ tin mới."},
    }


def _insert_proposal_row(
    connection: sqlite3.Connection,
    *,
    book_id: int,
    chapter_version_id: int,
    kind: str,
    character_id: int | None,
    payload: dict[str, Any],
    status: str = "pending",
) -> int:
    cur = connection.execute(
        "INSERT INTO proposal ("
        "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, '2026-11-23T10:00:00Z')",
        (
            book_id,
            chapter_version_id,
            kind,
            character_id,
            json.dumps(payload, ensure_ascii=False),
            status,
        ),
    )
    connection.commit()
    return int(cur.lastrowid)


def _seed_six_accepted_proposals(conn: sqlite3.Connection) -> dict[str, Any]:
    """Dựng 1 sách có ch1, ch2 và 5 mục đề xuất đã nhận ở ch2."""
    book = create_book(conn, "Sách hoàn tác đủ 5 loại")
    book_id = int(book["id"])
    lan = create_character(
        conn,
        book_id,
        {
            "name": "Lan",
            "tier": "main",
            "core_json": {"identity": "Cô gái", "knowledge_voice": "Trầm lặng"},
        },
    )
    minh = create_character(conn, book_id, {"name": "Minh", "tier": "main"})
    hung = create_character(conn, book_id, {"name": "Hùng", "tier": "support"})

    ch1 = create_chapter(conn, book_id, "Chương 1")
    update_chapter_story_days(conn, ch1["id"], 1, 2)
    save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")

    at_old = create_address_term(
        conn,
        book_id,
        {
            "speaker_character_id": lan["id"],
            "listener_character_id": minh["id"],
            "self_term": "tôi",
            "listener_term": "anh",
            "valid_from_day": 1,
            "from_chapter_number": 1,
        },
    )
    debt = create_foreshadow(
        conn,
        book_id,
        {
            "content": "Chiếc trâm bạc bị mất",
            "label": "Trâm bạc",
            "kind": "setup",
            "weight": "major",
        },
    )
    thread = create_plot_thread(
        conn,
        book_id,
        {
            "title": "Tìm gia phả",
            "question": "Ai giữ quyển gia phả?",
            "level": "main",
            "status": "active",
        },
    )

    ch2 = create_chapter(conn, book_id, "Chương 2")
    update_chapter_story_days(conn, ch2["id"], 3, 4)
    ver2 = save_chapter_content(conn, ch2["id"], "Lan mở phong thư ở bến đò rồi nhìn Minh.")

    p_core = _insert_proposal_row(
        conn,
        book_id=book_id,
        chapter_version_id=ver2["id"],
        kind="core_change",
        character_id=lan["id"],
        payload={
            "field": "identity",
            "from": "Cô gái",
            "to": "Chủ tiệm thuốc",
            "change_reason": "Kế thừa tiệm",
            "evidence_story_event_ids": [],
        },
    )
    accept_proposal(conn, p_core, {"value": "Chủ tiệm thuốc"})

    p_addr_chg = _insert_proposal_row(
        conn,
        book_id=book_id,
        chapter_version_id=ver2["id"],
        kind="address_change",
        character_id=lan["id"],
        payload={
            "address_term_id": at_old["id"],
            "listener_character_id": minh["id"],
            "self_term": "em",
            "listener_term": "anh",
            "change_reason": "Thân hơn",
            "quote": "Lan nhìn Minh.",
        },
    )
    accept_proposal(
        conn,
        p_addr_chg,
        {"self_term": "em", "listener_term": "anh", "change_reason": "Thân hơn"},
    )

    p_addr_new = _insert_proposal_row(
        conn,
        book_id=book_id,
        chapter_version_id=ver2["id"],
        kind="address_new",
        character_id=lan["id"],
        payload={
            "listener_character_id": hung["id"],
            "self_term": "cháu",
            "listener_term": "chú",
            "quote": "Chào chú Hùng.",
        },
    )
    accept_proposal(
        conn,
        p_addr_new,
        {"self_term": "cháu", "listener_term": "chú"},
    )

    p_debt = _insert_proposal_row(
        conn,
        book_id=book_id,
        chapter_version_id=ver2["id"],
        kind="debt_drop",
        character_id=None,
        payload={
            "foreshadow_id": debt["id"],
            "label": "Trâm bạc",
            "reason": "Không còn manh mối",
        },
    )
    accept_proposal(conn, p_debt, {})

    p_thread = _insert_proposal_row(
        conn,
        book_id=book_id,
        chapter_version_id=ver2["id"],
        kind="thread_close",
        character_id=None,
        payload={
            "plot_thread_id": thread["id"],
            "title": "Tìm gia phả",
            "reason": "Đã tìm thấy",
            "chapter_number": 2,
        },
    )
    accept_proposal(conn, p_thread, {})

    return {
        "book_id": book_id,
        "lan": lan,
        "minh": minh,
        "hung": hung,
        "ch1": ch1,
        "ch2": ch2,
        "ver2": ver2,
        "at_old": at_old,
        "debt": debt,
        "thread": thread,
    }


def test_a_reset_reverts_six_accepted_proposal_kinds_and_deletes_proposals(
    tmp_path: Path,
) -> None:
    """a) Đủ 5 loại đề xuất đã nhận -> reset_chapter_ledger trả về như trước lúc nhận và xóa mọi proposal."""
    conn = open_database(tmp_path / "case_a.db")
    try:
        env = _seed_six_accepted_proposals(conn)
        book_id = env["book_id"]
        ch2_id = env["ch2"]["id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]
        hung_id = env["hung"]["id"]

        res = reset_chapter_ledger(conn, ch2_id)
        assert res["proposals_removed"] == 5

        lan_after = next(c for c in list_characters(conn, book_id) if c["id"] == lan_id)
        assert lan_after["core_json"]["identity"] == "Cô gái"
        assert [
            v["value"] for v in list_character_core_versions(conn, lan_id, field="identity")
        ] == ["Cô gái"]

        terms_day3 = address_terms_at(conn, book_id, story_day=3)
        assert len(terms_day3) == 1
        assert terms_day3[0]["id"] == env["at_old"]["id"]
        assert terms_day3[0]["self_term"] == "tôi"
        assert terms_day3[0]["listener_term"] == "anh"
        assert terms_day3[0]["valid_to_day"] is None
        assert terms_day3[0]["to_chapter_number"] is None
        assert [
            t
            for t in address_terms_at(conn, book_id)
            if t["speaker_character_id"] == lan_id and t["listener_character_id"] == hung_id
        ] == []

        debt_after = next(d for d in list_foreshadows(conn, book_id) if d["id"] == env["debt"]["id"])
        assert debt_after["status"] == "open"
        assert debt_after["resolved_chapter_number"] is None

        thread_after = next(t for t in list_plot_threads(conn, book_id) if t["id"] == env["thread"]["id"])
        assert thread_after["status"] == "active"
        assert thread_after["closed_chapter_number"] is None
        assert thread_after["last_progress_chapter_number"] is None

        assert list_proposals(conn, ch2_id) == []
    finally:
        conn.close()


def test_b_reset_purges_accepted_new_character_and_reverts_merge_aliases(
    tmp_path: Path,
) -> None:
    """b) Người mới character_new đã nhận -> xóa hẳn; đã gộp vào người sẵn -> aliases người giữ về như trước gộp."""
    conn = open_database(tmp_path / "case_b.db")
    try:
        book_id = create_book(conn, "Sách b")["id"]
        ong_ba = create_character(
            conn,
            book_id,
            {"name": "Ông Ba", "tier": "support", "aliases": ["Ba Lái Đò"]},
        )
        co_tam = create_character(conn, book_id, {"name": "Cô Tám", "tier": "extra"})
        bac_nam = create_character(conn, book_id, {"name": "Bác Năm", "tier": "extra"})

        ch1 = create_chapter(conn, book_id, "Chương 1")
        save_chapter_content(conn, ch1["id"], "Nội dung ch1.")
        ch2 = create_chapter(conn, book_id, "Chương 2")
        ver2 = save_chapter_content(conn, ch2["id"], "Nội dung ch2.")

        p_keep = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver2["id"],
            kind="character_new",
            character_id=co_tam["id"],
            payload={"name": "Cô Tám", "note": "Người qua đường", "suspected_duplicate_ids": []},
        )
        p_merge = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver2["id"],
            kind="character_new",
            character_id=bac_nam["id"],
            payload={"name": "Bác Năm", "note": "Gộp", "suspected_duplicate_ids": [ong_ba["id"]]},
        )

        accept_proposal(conn, p_keep, {})
        accept_proposal(
            conn,
            p_merge,
            {"merge_into_character_id": ong_ba["id"], "keep_names_as_aliases": True},
        )
        ong_ba_mid = next(c for c in list_characters(conn, book_id) if c["id"] == ong_ba["id"])
        assert ong_ba_mid["aliases"] == ["Ba Lái Đò", "Bác Năm"]

        res = reset_chapter_ledger(conn, ch2["id"])
        assert res["characters_purged"] == 1
        assert res["proposals_removed"] == 2

        all_chars = list_characters(conn, book_id, include_deleted=True)
        assert all(c["id"] != co_tam["id"] for c in all_chars)

        ong_ba_after = next(c for c in list_characters(conn, book_id) if c["id"] == ong_ba["id"])
        assert ong_ba_after["deleted"] == 0
        assert ong_ba_after["aliases"] == ["Ba Lái Đò"]
        assert list_proposals(conn, ch2["id"]) == []
    finally:
        conn.close()


def test_c_manual_edits_after_accept_kept_while_unedited_reverted(
    tmp_path: Path,
) -> None:
    """c) Sửa tay sau khi nhận: ô thẻ f sửa tiếp -> giữ và có trong keep; ô g không sửa -> về như trước."""
    conn = open_database(tmp_path / "case_c.db")
    try:
        book_id = create_book(conn, "Sách c")["id"]
        lan = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {"identity": "Thợ may", "knowledge_voice": "Hiền lành"},
            },
        )
        ch1 = create_chapter(conn, book_id, "Chương 1")
        save_chapter_content(conn, ch1["id"], "Ch1.")
        ch2 = create_chapter(conn, book_id, "Chương 2")
        ver2 = save_chapter_content(conn, ch2["id"], "Ch2.")

        p_f = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver2["id"],
            kind="core_change",
            character_id=lan["id"],
            payload={"field": "identity", "from": "Thợ may", "to": "Bà chủ", "change_reason": "Đổi", "evidence_story_event_ids": []},
        )
        p_g = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver2["id"],
            kind="core_change",
            character_id=lan["id"],
            payload={"field": "knowledge_voice", "from": "Hiền lành", "to": "Cứng rắn", "change_reason": "Đổi", "evidence_story_event_ids": []},
        )

        accept_proposal(conn, p_f, {"value": "Bà chủ"})
        accept_proposal(conn, p_g, {"value": "Cứng rắn"})

        # Tác giả sửa tay ô f (identity)
        update_character(conn, lan["id"], {"core_json": {"identity": "Thầy thuốc sửa tay"}})

        preview = preview_chapter_reset(conn, ch2["id"])
        keep_kinds = {item["kind"] for item in preview["keep"]}
        undo_kinds = {item["kind"] for item in preview["undo"]}
        assert "core_change" in keep_kinds
        assert "core_change" in undo_kinds

        reset_chapter_ledger(conn, ch2["id"])

        lan_after = next(c for c in list_characters(conn, book_id) if c["id"] == lan["id"])
        assert lan_after["core_json"]["identity"] == "Thầy thuốc sửa tay"
        assert lan_after["core_json"]["knowledge_voice"] == "Hiền lành"
    finally:
        conn.close()


def test_d_duplicate_rule_clears_on_rewrite_but_persists_on_rerun_update_state(
    tmp_path: Path,
) -> None:
    """d) Luật trùng: bỏ qua cặp xưng hô -> viết lại AI đề xuất lại có ở Chờ duyệt; chạy lại update_state cùng bản -> không đề xuất lại."""
    conn = open_database(tmp_path / "case_d.db")
    try:
        book_id = create_book(conn, "Sách d")["id"]
        update_preset(conn, book_id, {"auto_refine": False})
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "main"})

        ch1 = create_chapter(conn, book_id, "Chương 1")
        update_chapter_story_days(conn, ch1["id"], 1, 2)
        save_chapter_content(conn, ch1["id"], "Ch1.")

        ch2 = create_chapter(conn, book_id, "Chương 2")
        update_chapter_story_days(conn, ch2["id"], 3, 4)
        save_chapter_content(
            conn,
            ch2["id"],
            "Lan mở phong thư bên bến đò rồi nhìn Minh.",
        )

        # Lưu biên niên để tạo scene + story_event cho ch2
        run_summarize(
            conn,
            ch2["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    _make_summary(
                        f"C-{lan['id']}",
                        present=[
                            {"character": f"C-{lan['id']}", "mode": "active"},
                            {"character": f"C-{minh['id']}", "mode": "active"},
                        ],
                        participants=[f"C-{lan['id']}", f"C-{minh['id']}"],
                    )
                ]
            ),
        )

        u_payload = {
            "review": "Phát hiện xưng hô mới Lan -> Minh.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "address_used": [
                {
                    "speaker": f"C-{lan['id']}",
                    "listener": f"C-{minh['id']}",
                    "self_term": "tôi",
                    "listener_term": "anh",
                    "quote": "Lan mở phong thư bên bến đò rồi nhìn Minh.",
                }
            ],
        }
        run_update_state(
            conn,
            ch2["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport([u_payload]),
        )
        props1 = list_proposals(conn, ch2["id"])
        assert len(props1) == 1 and props1[0]["kind"] == "address_new"

        dismiss_proposal(conn, props1[0]["id"])

        # Ca âm: chạy lại update_state trên cùng phiên bản -> không đề xuất lại
        run_update_state(
            conn,
            ch2["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport([u_payload]),
        )
        assert [p for p in list_proposals(conn, ch2["id"]) if p["status"] == "pending"] == []

        # Viết lại chương 2 -> reset_chapter_ledger + chạy lại lượt viết -> AI đề xuất lại có ở Chờ duyệt
        run = create_writing_run(
            conn,
            ch2["id"],
            "Viết lại chương 2",
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport([_make_outline(f"C-{lan['id']}")]),
        )
        assert list_proposals(conn, ch2["id"]) == []

        approve_outline(
            conn,
            run["id"],
            _make_outline(f"C-{lan['id']}"),
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    _make_brief(f"C-{lan['id']}"),
                    "Lan mở phong thư bên bến đò rồi nhìn Minh rất lâu.",
                    _make_summary(
                        f"C-{lan['id']}",
                        present=[
                            {"character": f"C-{lan['id']}", "mode": "active"},
                            {"character": f"C-{minh['id']}", "mode": "active"},
                        ],
                        participants=[f"C-{lan['id']}", f"C-{minh['id']}"],
                    ),
                    u_payload,
                ]
            ),
        )
        props_after = list_proposals(conn, ch2["id"])
        assert len(props_after) == 1
        assert props_after[0]["kind"] == "address_new"
        assert props_after[0]["status"] == "pending"
    finally:
        conn.close()


def test_e_rerun_update_state_preserves_accepted_proposals_lore_and_closed_act(
    tmp_path: Path,
) -> None:
    """e) Chạy lại 'Lưu lại biên niên' (cũ và sửa chữ mới) -> mục đã nhận, địa điểm, hồi đóng còn nguyên."""
    conn = open_database(tmp_path / "case_e.db")
    try:
        book_id = create_book(conn, "Sách e")["id"]
        update_preset(conn, book_id, {"auto_refine": False})
        lan = create_character(
            conn, book_id, {"name": "Lan", "tier": "main", "core_json": {"identity": "Thợ may"}}
        )
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Khởi Đầu"},
        )
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        update_chapter_story_days(conn, ch1["id"], 1, 2)

        run = create_writing_run(
            conn,
            ch1["id"],
            "Viết chương 1",
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport([_make_outline(f"C-{lan['id']}", closes_act=True)]),
        )
        u_state = {
            "review": "Lan lo lắng.",
            "state_changes": [
                {
                    "subject": f"C-{lan['id']}",
                    "attr_key": "mood",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Bất an",
                    "event_ref": 1,
                    "quote": "Lan mở phong thư bên bến đò rồi nhìn Minh.",
                }
            ],
            "relation_changes": [],
            "goal_changes": [],
            "core_change_proposals": [
                {
                    "character": f"C-{lan['id']}",
                    "field": "identity",
                    "from": "Thợ may",
                    "to": "Người giữ thư",
                    "reason": "Nhận thư mật",
                    "event_refs": [1],
                }
            ],
        }
        approve_outline(
            conn,
            run["id"],
            _make_outline(f"C-{lan['id']}", closes_act=True),
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    _make_brief(f"C-{lan['id']}"),
                    "Lan mở phong thư bên bến đò rồi nhìn Minh.",
                    _make_summary(
                        f"C-{lan['id']}",
                        new_names=[{"name": "Đền Cổ", "kind": "place", "note": "Đền hoang"}],
                    ),
                    u_state,
                ]
            ),
        )
        p_core = next(p for p in list_proposals(conn, ch1["id"]) if p["kind"] == "core_change")
        accept_proposal(conn, p_core["id"], {"value": "Người giữ thư"})

        # 1. Chạy lại update_state khi chữ không đổi
        u_state_2 = {
            "review": "Lan bình tĩnh hơn.",
            "state_changes": [
                {
                    "subject": f"C-{lan['id']}",
                    "attr_key": "mood",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Bình tĩnh",
                    "event_ref": 1,
                    "quote": "Lan mở phong thư bên bến đò rồi nhìn Minh.",
                }
            ],
            "relation_changes": [],
            "goal_changes": [],
        }
        run_update_state(
            conn,
            ch1["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport([u_state_2]),
        )

        # 2. Sửa chữ chương -> lưu phiên bản mới -> tóm tắt + update_state
        save_chapter_content(
            conn,
            ch1["id"],
            "Lan mở phong thư bên bến đò rồi nhìn Minh trong ánh nắng chiều.",
        )
        run_summarize(
            conn,
            ch1["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport([_make_summary(f"C-{lan['id']}")]),
        )
        run_update_state(
            conn,
            ch1["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport([u_state_2]),
        )

        lan_after = next(c for c in list_characters(conn, book_id) if c["id"] == lan["id"])
        assert lan_after["core_json"]["identity"] == "Người giữ thư"
        assert any(l["title"] == "Đền Cổ" for l in list_lore_entries(conn, book_id))
        act_after = next(u for u in list_plot_units(conn, book_id) if u["id"] == act["id"])
        assert act_after["status"] == "closed"
        moods = [
            s["value"]
            for s in list_state_rows(conn, book_id, subject_character_id=lan["id"], open_only=True)
            if s["attr_key"] == "mood"
        ]
        assert moods == ["Bình tĩnh"]
    finally:
        conn.close()


def test_f_lore_entry_from_summarize_undo_and_keep_when_edited_or_parent(
    tmp_path: Path,
) -> None:
    """f) Địa điểm từ summarize: ghi origin=summarize; viết lại -> xóa; sửa content -> giữ; có địa điểm con -> giữ."""
    conn = open_database(tmp_path / "case_f.db")
    try:
        book_id = create_book(conn, "Sách f")["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        ver1 = save_chapter_content(conn, ch1["id"], "Lan mở phong thư bên bến đò rồi nhìn Minh.")

        run_summarize(
            conn,
            ch1["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    _make_summary(
                        f"C-{lan['id']}",
                        new_names=[
                            {"name": "Rừng Trúc", "kind": "place", "note": "Rừng vắng"},
                            {"name": "Hồ Sương", "kind": "place", "note": "Hồ mù sương"},
                            {"name": "Bến Đá", "kind": "place", "note": "Bến sông cũ"},
                        ],
                    )
                ]
            ),
        )
        lcs = list_ledger_changes(conn, chapter_version_id=ver1["id"], target_table="lore_entry")
        assert len(lcs) == 3
        assert all(lc["origin"] == "summarize" and lc["action"] == "insert" for lc in lcs)

        lores = {l["title"]: l for l in list_lore_entries(conn, book_id)}
        update_lore_entry(conn, lores["Hồ Sương"]["id"], {"content": "Tác giả sửa tay mô tả hồ"})
        create_lore_entry(
            conn,
            book_id,
            {"title": "Chòi Gác", "parent_id": lores["Bến Đá"]["id"]},
        )

        res = reset_chapter_ledger(conn, ch1["id"])
        assert res["lore_purged"] == 1

        titles_after = {l["title"]: l for l in list_lore_entries(conn, book_id)}
        assert "Rừng Trúc" not in titles_after
        assert titles_after["Hồ Sương"]["content"] == "Tác giả sửa tay mô tả hồ"
        assert "Bến Đá" in titles_after
        assert "Chòi Gác" in titles_after
    finally:
        conn.close()


def test_g_act_close_reopens_on_delete_and_skips_preclosed_act(
    tmp_path: Path,
) -> None:
    """g) Hồi đóng theo dấu chương -> xóa chương hồi mở lại, acts_reopened=1; hồi đóng sẵn bằng nút -> không ghi dòng, không mở."""
    conn = open_database(tmp_path / "case_g.db")
    try:
        book_id = create_book(conn, "Sách g")["id"]
        update_preset(conn, book_id, {"auto_refine": False})
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act1 = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Khởi Hành"},
        )
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act1["id"])

        run1 = create_writing_run(
            conn,
            ch1["id"],
            "Viết chương đóng hồi",
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport([_make_outline(f"C-{lan['id']}", closes_act=True)]),
        )
        approve_outline(
            conn,
            run1["id"],
            _make_outline(f"C-{lan['id']}", closes_act=True),
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    _make_brief(f"C-{lan['id']}"),
                    "Lan mở phong thư bên bến đò rồi nhìn Minh.",
                    _make_summary(f"C-{lan['id']}"),
                    {"review": "Xong.", "state_changes": [], "relation_changes": [], "goal_changes": []},
                ]
            ),
        )
        act1_mid = next(u for u in list_plot_units(conn, book_id) if u["id"] == act1["id"])
        assert act1_mid["status"] == "closed"
        ch1_after = get_chapter(conn, ch1["id"])
        assert ch1_after is not None
        pu_lcs = list_ledger_changes(
            conn,
            chapter_version_id=ch1_after["current_chapter_version_id"],
            target_table="plot_unit",
        )
        assert len(pu_lcs) == 1
        assert pu_lcs[0]["origin"] == "act_close"

        res1 = reset_chapter_ledger(conn, ch1["id"], purge=True)
        assert res1["acts_reopened"] == 1
        act1_after = next(u for u in list_plot_units(conn, book_id) if u["id"] == act1["id"])
        assert act1_after["status"] == "active"

        # Ca 2: hồi đã đóng bằng nút trước đó -> không ghi dòng plot_unit, xóa chương không mở
        act2 = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Chặng Hai"},
        )
        conn.execute("UPDATE plot_unit SET status = 'active' WHERE id = ?", (act2["id"],))
        conn.commit()
        close_plot_unit(conn, act1["id"])
        close_plot_unit(conn, act2["id"])

        ch2 = create_chapter(conn, book_id, "Chương 2")
        set_chapter_plot_unit(conn, ch2["id"], act2["id"])
        run2 = create_writing_run(
            conn,
            ch2["id"],
            "Viết chương khi hồi đã đóng",
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport([_make_outline(f"C-{lan['id']}", closes_act=True)]),
        )
        approve_outline(
            conn,
            run2["id"],
            _make_outline(f"C-{lan['id']}", closes_act=True),
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    _make_brief(f"C-{lan['id']}"),
                    "Lan mở phong thư bên bến đò rồi nhìn Minh.",
                    _make_summary(f"C-{lan['id']}"),
                    {"review": "Xong.", "state_changes": [], "relation_changes": [], "goal_changes": []},
                ]
            ),
        )
        ch2_after = get_chapter(conn, ch2["id"])
        assert ch2_after is not None
        assert (
            list_ledger_changes(
                conn,
                chapter_version_id=ch2_after["current_chapter_version_id"],
                target_table="plot_unit",
            )
            == []
        )

        res2 = reset_chapter_ledger(conn, ch2["id"], purge=True)
        assert res2["acts_reopened"] == 0
        act2_after = next(u for u in list_plot_units(conn, book_id) if u["id"] == act2["id"])
        assert act2_after["status"] == "closed"
    finally:
        conn.close()


def _snapshot_db_tables(conn: sqlite3.Connection) -> dict[str, list[tuple[Any, ...]]]:
    tables = (
        "chapter",
        "chapter_version",
        "character",
        "character_core_version",
        "address_term",
        "foreshadow",
        "plot_thread",
        "lore_entry",
        "plot_unit",
        "proposal",
        "ledger_change",
        "event_link",
        "state_row",
    )
    return {
        tbl: [tuple(r) for r in conn.execute(f"SELECT * FROM {tbl} ORDER BY id ASC").fetchall()]
        for tbl in tables
    }


def test_h_preview_chapter_reset_no_db_change_labels_and_api_codes(
    tmp_path: Path,
) -> None:
    """h) Xem trước: DB không đổi; nhãn đúng 6 loại ca a + ledger_rows; chỉ ledger -> notable=False; API 200/404/409."""
    db_path = tmp_path / "case_h.db"
    client = TestClient(create_app(db_path, config_path=tmp_path / "config.toml"))
    _setup_auth_and_ai(client)

    conn = open_database(db_path)
    try:
        env = _seed_six_accepted_proposals(conn)
        ch1_id = env["ch1"]["id"]
        ch2_id = env["ch2"]["id"]
        ver2_id = env["ver2"]["id"]

        # Thêm 1 dòng sổ thường origin='ledger' trên ch2
        conn.execute(
            "INSERT INTO state_row ("
            "book_id, subject_character_id, attr_key, value, valid_from_day, "
            "valid_to_day, from_chapter_number, to_chapter_number, source, created_at"
            ") VALUES (?, ?, 'mood', 'Vui', 3, NULL, 2, NULL, 'ai', '2026-11-23T10:00:00Z')",
            (env["book_id"], env["lan"]["id"]),
        )
        sr_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.execute(
            "INSERT INTO ledger_change ("
            "chapter_version_id, target_table, target_id, action, before_json, after_json, undone, origin, created_at"
            ") VALUES (?, 'state_row', ?, 'insert', NULL, ?, 0, 'ledger', '2026-11-23T10:00:00Z')",
            (
                ver2_id,
                sr_id,
                json.dumps({"value": "Vui", "valid_to_day": None, "to_chapter_number": None}),
            ),
        )
        conn.commit()

        before_snap = _snapshot_db_tables(conn)
        preview = preview_chapter_reset(conn, ch2_id)
        after_snap = _snapshot_db_tables(conn)
        assert after_snap == before_snap

        assert preview["notable"] is True
        assert preview["ledger_rows"] == 1
        assert preview["keep"] == []
        labels = [item["label"] for item in preview["undo"]]
        assert f"Tuyến T-{env['thread']['id']} Tìm gia phả: mở lại" in labels
        assert f"Nợ D-{env['debt']['id']} Trâm bạc: mở lại" in labels
        assert "Xưng hô Lan → Hùng: bỏ cặp mới nhận" in labels
        assert "Xưng hô Lan → Minh: trả về như trước khi nhận" in labels
        assert "Thẻ của Lan: ô «Thông tin cơ bản» trả về như trước khi nhận" in labels
    finally:
        conn.close()

    r_200 = client.get(f"/api/chapters/{ch2_id}/reset_preview")
    assert r_200.status_code == 200
    assert r_200.json() == preview
    assert client.get(f"/api/chapters/{ch1_id}/reset_preview").status_code == 409
    assert client.get("/api/chapters/999999/reset_preview").status_code == 404

    # Chương chỉ có dòng sổ thường -> notable = False
    conn2 = open_database(tmp_path / "case_h_only_ledger.db")
    try:
        b2 = create_book(conn2, "Sách chỉ sổ")
        c2 = create_character(conn2, b2["id"], {"name": "An", "tier": "main"})
        ch_only = create_chapter(conn2, b2["id"], "Chương 1")
        v_only = save_chapter_content(conn2, ch_only["id"], "Chữ.")
        conn2.execute(
            "INSERT INTO state_row ("
            "book_id, subject_character_id, attr_key, value, valid_from_day, "
            "valid_to_day, from_chapter_number, to_chapter_number, source, created_at"
            ") VALUES (?, ?, 'mood', 'Khỏe', 1, NULL, 1, NULL, 'ai', '2026-11-23T10:00:00Z')",
            (b2["id"], c2["id"]),
        )
        sr2_id = int(conn2.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn2.execute(
            "INSERT INTO ledger_change ("
            "chapter_version_id, target_table, target_id, action, before_json, after_json, undone, origin, created_at"
            ") VALUES (?, 'state_row', ?, 'insert', NULL, ?, 0, 'ledger', '2026-11-23T10:00:00Z')",
            (
                v_only["id"],
                sr2_id,
                json.dumps({"value": "Khỏe", "valid_to_day": None, "to_chapter_number": None}),
            ),
        )
        conn2.commit()

        prev2 = preview_chapter_reset(conn2, ch_only["id"])
        assert prev2 == {"undo": [], "keep": [], "ledger_rows": 1, "notable": False}
    finally:
        conn2.close()


def test_i_legacy_accepted_proposal_without_ledger_resets_cleanly(
    tmp_path: Path,
) -> None:
    """i) Mục đã nhận trước nhiệm vụ (proposal accepted không có ledger_change) -> viết lại không lỗi, xóa mục, không đổi thẻ."""
    conn = open_database(tmp_path / "case_i.db")
    try:
        book_id = create_book(conn, "Sách i")["id"]
        lan = create_character(
            conn, book_id, {"name": "Lan", "tier": "main", "core_json": {"identity": "Thợ may cũ"}}
        )
        ch1 = create_chapter(conn, book_id, "Chương 1")
        ver1 = save_chapter_content(conn, ch1["id"], "Nội dung.")

        _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver1["id"],
            kind="core_change",
            character_id=lan["id"],
            payload={"field": "identity", "from": "Thợ may", "to": "Thợ may cũ", "change_reason": "Cũ", "evidence_story_event_ids": []},
            status="accepted",
        )
        assert list_ledger_changes(conn, chapter_version_id=ver1["id"]) == []

        res = reset_chapter_ledger(conn, ch1["id"])
        assert res["proposals_removed"] == 1
        assert list_proposals(conn, ch1["id"]) == []
        lan_after = next(c for c in list_characters(conn, book_id) if c["id"] == lan["id"])
        assert lan_after["core_json"]["identity"] == "Thợ may cũ"
    finally:
        conn.close()


def test_j_migration_036_to_037_preserves_ledger_change_with_origin_ledger(
    tmp_path: Path,
) -> None:
    """j) Nâng cấp DB bản 36 lên 37: giữ nguyên dòng ledger_change cũ với origin='ledger' và nhận bảng/origin mới."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    migs_v36 = tmp_path / "migs_v36"
    migs_v36.mkdir()
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 36:
            (migs_v36 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v36.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v36) == 36

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v36', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_ch = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương 1', 0)",
        (book["id"],),
    )
    ch = {"id": int(cur_ch.lastrowid)}
    raw.commit()
    ver = save_chapter_content(raw, ch["id"], "Nội dung v36.")
    cur = raw.execute(
        "INSERT INTO ledger_change ("
        "chapter_version_id, target_table, target_id, action, before_json, after_json, undone, created_at"
        ") VALUES (?, 'state_row', 9, 'insert', NULL, '{\"value\":\"Ở trọ\"}', 0, '2026-11-23T09:00:00Z')",
        (ver["id"],),
    )
    old_id = int(cur.lastrowid)
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        kept = list_ledger_changes(conn, chapter_version_id=ver["id"])
        assert len(kept) == 1
        assert kept[0]["id"] == old_id
        assert kept[0]["target_table"] == "state_row"
        assert kept[0]["origin"] == "ledger"

        conn.execute(
            "INSERT INTO ledger_change ("
            "chapter_version_id, target_table, target_id, action, before_json, after_json, undone, origin, created_at"
            ") VALUES (?, 'lore_entry', 1, 'insert', NULL, '{}', 0, 'summarize', '2026-11-23T09:05:00Z')",
            (ver["id"],),
        )
        conn.execute(
            "INSERT INTO ledger_change ("
            "chapter_version_id, target_table, target_id, action, before_json, after_json, undone, origin, created_at"
            ") VALUES (?, 'plot_unit', 1, 'update', '{\"status\":\"active\"}', '{\"status\":\"closed\"}', 0, 'act_close', '2026-11-23T09:06:00Z')",
            (ver["id"],),
        )
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO ledger_change ("
                "chapter_version_id, target_table, target_id, action, before_json, after_json, undone, origin, created_at"
                ") VALUES (?, 'lore_entry', 2, 'insert', NULL, '{}', 0, 'invalid_origin', '2026-11-23T09:07:00Z')",
                (ver["id"],),
            )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# GD7-NV11 (l, m, n): Bỏ kết quả gộp hồi / gộp arc khi viết lại / xóa chương
# ---------------------------------------------------------------------------


def _setup_closed_act_and_arc_for_consolidation(
    conn: sqlite3.Connection,
    *,
    book_title: str = "Sách gộp",
) -> dict[str, Any]:
    book_id = int(create_book(conn, book_title)["id"])
    update_preset(conn, book_id, {"auto_refine": False})
    lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
    arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc Một"})
    act1 = create_plot_unit(
        conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi Một"}
    )
    ch1 = create_chapter(conn, book_id, "Chương 1")
    set_chapter_plot_unit(conn, ch1["id"], act1["id"])

    c_ref = f"C-{lan['id']}"
    run1 = create_writing_run(
        conn,
        ch1["id"],
        "Viết chương đóng hồi",
        config=_TEST_AI_CONFIG,
        transport=_make_queue_transport([_make_outline(c_ref, closes_act=True)]),
    )
    approve_outline(
        conn,
        run1["id"],
        _make_outline(c_ref, closes_act=True),
        config=_TEST_AI_CONFIG,
        transport=_make_queue_transport(
            [
                _make_brief(c_ref),
                "Lan mở phong thư bên bến đò rồi nhìn Minh.",
                _make_summary(c_ref),
                {"review": "Xong.", "state_changes": [], "relation_changes": [], "goal_changes": []},
            ]
        ),
    )
    close_plot_unit(conn, arc["id"])
    return {"book_id": book_id, "lan": lan, "arc": arc, "act1": act1, "ch1": ch1}


def test_l_reset_and_purge_chapter_undoes_act_and_arc_consolidations(
    tmp_path: Path,
) -> None:
    """l) Hồi đóng theo dấu + Gộp hồi + Gộp arc -> xóa chương cuối (và ca viết lại) -> hoàn tác toàn bộ kết quả gộp."""
    for use_purge, db_name in ((True, "case_l_purge.db"), (False, "case_l_rewrite.db")):
        conn = open_database(tmp_path / db_name)
        try:
            env = _setup_closed_act_and_arc_for_consolidation(conn)
            book_id = env["book_id"]
            lan_id = int(env["lan"]["id"])
            arc_id = int(env["arc"]["id"])
            act1_id = int(env["act1"]["id"])
            ch1_id = int(env["ch1"]["id"])

            consolidate_plot_unit(
                conn,
                act1_id,
                config=_TEST_AI_CONFIG,
                transport=_make_queue_transport(
                    [
                        {
                            "act_summary": "Tóm tắt Hồi 1 sau khi đóng.",
                            "character_now": [{"character": f"C-{lan_id}", "text": "Lan giữ thư."}],
                            "ledger_mismatch": [],
                            "arc_so_far": "Arc 1 tới nay sau hồi 1.",
                        }
                    ]
                ),
            )
            consolidate_plot_unit(
                conn,
                arc_id,
                config=_TEST_AI_CONFIG,
                transport=_make_queue_transport(
                    [
                        {
                            "arc_summary": "Tóm tắt trọn Arc 1.",
                            "book_so_far": "Toàn truyện tới nay sau Arc 1.",
                        }
                    ]
                ),
            )

            res = reset_chapter_ledger(conn, ch1_id, purge=use_purge)
            assert res["acts_reopened"] == 1
            assert res["consolidations_undone"] == 2

            cons_rows = conn.execute(
                "SELECT undone FROM consolidation WHERE book_id = ? ORDER BY id ASC",
                (book_id,),
            ).fetchall()
            assert [int(r[0]) for r in cons_rows] == [1, 1]

            units = list_plot_units(conn, book_id)
            act_after = next(u for u in units if u["id"] == act1_id)
            arc_after = next(u for u in units if u["id"] == arc_id)
            assert act_after["status"] == "active"
            assert act_after["consolidation_state"] is None
            assert act_after["summary"] == ""
            assert arc_after["summary"] == ""
            assert arc_after["summary_so_far"] == ""
            assert arc_after["consolidation_state"] == "none"

            book_after = get_book(conn, book_id)
            assert book_after is not None
            assert book_after["summary_so_far"] == ""
            lan_after = next(c for c in list_characters(conn, book_id) if c["id"] == lan_id)
            assert lan_after["now_text"] == ""
        finally:
            conn.close()


def test_m_reset_two_act_consolidations_reverts_to_initial_and_keeps_overwritten_now_text(
    tmp_path: Path,
) -> None:
    """m) Gộp hai lần -> bỏ về trước lần đầu; now_text bị lần gộp hồi khác ghi đè -> giữ và hiện trong keep."""
    conn = open_database(tmp_path / "case_m.db")
    try:
        book_id = int(create_book(conn, "Sách m")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        lan_id = int(lan["id"])
        conn.execute("UPDATE character SET now_text = 'Ban đầu trước gộp' WHERE id = ?", (lan_id,))
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc M"})
        conn.execute("UPDATE plot_unit SET summary_so_far = 'Arc ban đầu' WHERE id = ?", (arc["id"],))
        act1 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi Một"})
        act2 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi Hai"})
        conn.execute("UPDATE plot_unit SET status = 'active' WHERE id = ?", (act1["id"],))
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act1["id"])
        v1 = save_chapter_content(conn, ch1["id"], "Chữ ch1.")
        conn.execute(
            "UPDATE chapter SET summary = 'S1.', summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.commit()
        close_plot_unit(conn, act1["id"])

        consolidate_plot_unit(
            conn,
            act1["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    {
                        "act_summary": "Tóm tắt lần 1.",
                        "character_now": [{"character": f"C-{lan_id}", "text": "Lan sau lần 1."}],
                        "ledger_mismatch": [],
                        "arc_so_far": "Arc sau lần 1.",
                    }
                ]
            ),
        )
        consolidate_plot_unit(
            conn,
            act1["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    {
                        "act_summary": "Tóm tắt lần 2.",
                        "character_now": [{"character": f"C-{lan_id}", "text": "Lan sau lần 2."}],
                        "ledger_mismatch": [],
                        "arc_so_far": "Arc sau lần 2.",
                    }
                ]
            ),
        )

        # Hồi 2 đóng và gộp, ghi đè now_text của Lan -> sau đó bỏ gộp hồi 1 phải giữ giá trị này
        conn.execute("UPDATE plot_unit SET status = 'active' WHERE id = ?", (act2["id"],))
        ch2 = create_chapter(conn, book_id, "Chương 2")
        set_chapter_plot_unit(conn, ch2["id"], act2["id"])
        v2 = save_chapter_content(conn, ch2["id"], "Chữ ch2.")
        conn.execute(
            "UPDATE chapter SET summary = 'S2.', summarized_chapter_version_id = ? WHERE id = ?",
            (v2["id"], ch2["id"]),
        )
        conn.commit()
        close_plot_unit(conn, act2["id"])
        consolidate_plot_unit(
            conn,
            act2["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    {
                        "act_summary": "Tóm tắt Hồi 2.",
                        "character_now": [{"character": f"C-{lan_id}", "text": "Lan ở Hồi Hai."}],
                        "ledger_mismatch": [],
                        "arc_so_far": "Arc sau lần 2.",
                    }
                ]
            ),
        )

        prev = preview_chapter_reset(conn, ch1["id"])
        assert prev["notable"] is True
        assert any(
            k["kind"] == "consolidation"
            and k["label"] == 'Giữ (đã đổi sau đó): thẻ "hiện tại" của Lan của Hồi 1'
            for k in prev["keep"]
        )

        res = reset_chapter_ledger(conn, ch1["id"])
        assert res["consolidations_undone"] == 2
        units = list_plot_units(conn, book_id)
        act1_after = next(u for u in units if u["id"] == act1["id"])
        arc_after = next(u for u in units if u["id"] == arc["id"])
        assert act1_after["summary"] == ""
        assert arc_after["summary_so_far"] == "Arc ban đầu"
        lan_after = next(c for c in list_characters(conn, book_id) if c["id"] == lan_id)
        assert lan_after["now_text"] == "Lan ở Hồi Hai."
    finally:
        conn.close()


def test_n_preview_consolidation_labels_no_db_change_and_rerun_update_state_keeps_consolidation(
    tmp_path: Path,
) -> None:
    """n) Xem trước có 2 mục consolidation đúng chữ, DB không đổi; run_update_state chạy lại giữ nguyên kết quả gộp."""
    conn = open_database(tmp_path / "case_n.db")
    try:
        env = _setup_closed_act_and_arc_for_consolidation(conn, book_title="Sách n")
        book_id = env["book_id"]
        lan_id = int(env["lan"]["id"])
        arc_id = int(env["arc"]["id"])
        act1_id = int(env["act1"]["id"])
        ch1_id = int(env["ch1"]["id"])

        consolidate_plot_unit(
            conn,
            act1_id,
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    {
                        "act_summary": "Tóm tắt Hồi 1.",
                        "character_now": [{"character": f"C-{lan_id}", "text": "Lan giữ phong thư."}],
                        "ledger_mismatch": [],
                        "arc_so_far": "Arc 1 tới nay.",
                    }
                ]
            ),
        )
        consolidate_plot_unit(
            conn,
            arc_id,
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    {
                        "arc_summary": "Tóm tắt Arc 1.",
                        "book_so_far": "Toàn truyện tới nay.",
                    }
                ]
            ),
        )

        before_snap = _snapshot_db_tables(conn)
        before_cons = conn.execute("SELECT * FROM consolidation ORDER BY id ASC").fetchall()
        prev = preview_chapter_reset(conn, ch1_id)
        after_snap = _snapshot_db_tables(conn)
        after_cons = conn.execute("SELECT * FROM consolidation ORDER BY id ASC").fetchall()
        assert after_snap == before_snap
        assert [tuple(r) for r in after_cons] == [tuple(r) for r in before_cons]

        assert prev["notable"] is True
        cons_undos = [u["label"] for u in prev["undo"] if u["kind"] == "consolidation"]
        assert cons_undos == [
            "Gộp Arc 1: bỏ kết quả (tóm tắt arc, tóm tắt toàn truyện)",
            'Gộp Hồi 1: bỏ kết quả (tóm tắt hồi, thẻ "hiện tại", arc tới nay)',
        ]

        # Chạy lại update_state trên chương của hồi đã gộp -> kết quả gộp còn nguyên
        run_update_state(
            conn,
            ch1_id,
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    {
                        "review": "Chạy lại sổ.",
                        "state_changes": [],
                        "relation_changes": [],
                        "goal_changes": [],
                    }
                ]
            ),
        )
        cons_after = conn.execute("SELECT undone FROM consolidation ORDER BY id ASC").fetchall()
        assert [int(r[0]) for r in cons_after] == [0, 0]
        units = list_plot_units(conn, book_id)
        assert next(u for u in units if u["id"] == act1_id)["summary"] == "Tóm tắt Hồi 1."
        assert next(u for u in units if u["id"] == arc_id)["summary"] == "Tóm tắt Arc 1."
        assert get_book(conn, book_id)["summary_so_far"] == "Toàn truyện tới nay."
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4 test còn thiếu của GD7-NV09c (L35): K3, K18, K19, K21
# ---------------------------------------------------------------------------


def test_k3_merge_alias_edited_by_author_is_kept_and_listed_in_preview_keep(
    tmp_path: Path,
) -> None:
    """K3: Nhận character_new gộp vào người cũ (thêm tên khác) -> tác giả sửa aliases -> reset giữ nguyên & preview có keep."""
    conn = open_database(tmp_path / "case_k3.db")
    try:
        book_id = int(create_book(conn, "Sách K3")["id"])
        ong_ba = create_character(
            conn, book_id, {"name": "Ông Ba", "tier": "support", "aliases": ["Ba Lái Đò"]}
        )
        bac_nam = create_character(conn, book_id, {"name": "Bác Năm", "tier": "extra"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")

        p_merge = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=v1["id"],
            kind="character_new",
            character_id=bac_nam["id"],
            payload={"name": "Bác Năm", "note": "Gộp", "suspected_duplicate_ids": [ong_ba["id"]]},
        )
        accept_proposal(
            conn,
            p_merge,
            {"merge_into_character_id": ong_ba["id"], "keep_names_as_aliases": True},
        )
        update_character(
            conn,
            ong_ba["id"],
            {"aliases": ["Ba Lái Đò", "Bác Năm", "Lão Ngư"]},
        )

        prev = preview_chapter_reset(conn, ch1["id"])
        assert any(k["kind"] == "character_merge_alias" for k in prev["keep"])

        res = reset_chapter_ledger(conn, ch1["id"])
        assert res["skipped"] >= 1
        ong_ba_after = next(c for c in list_characters(conn, book_id) if c["id"] == ong_ba["id"])
        assert ong_ba_after["aliases"] == ["Ba Lái Đò", "Bác Năm", "Lão Ngư"]
    finally:
        conn.close()


def test_k18_rerun_update_state_does_not_reopen_address_term_closed_by_proposal(
    tmp_path: Path,
) -> None:
    """K18: Cùng phiên bản có address_term close origin=proposal và insert cùng cặp origin=ledger -> chạy lại update_state không mở lại cặp proposal."""
    conn = open_database(tmp_path / "case_k18.db")
    try:
        book_id = int(create_book(conn, "Sách K18")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "main"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        update_chapter_story_days(conn, ch1["id"], 1, 1)
        save_chapter_content(conn, ch1["id"], "Chương 1.")
        at_old = create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": lan["id"],
                "listener_character_id": minh["id"],
                "self_term": "tôi",
                "listener_term": "anh",
                "valid_from_day": 1,
                "from_chapter_number": 1,
            },
        )

        ch2 = create_chapter(conn, book_id, "Chương 2")
        update_chapter_story_days(conn, ch2["id"], 2, 2)
        ver2 = save_chapter_content(conn, ch2["id"], "Lan mở phong thư ở bến đò rồi nhìn Minh.")

        # Đề xuất đóng cặp cũ và mở cặp mới qua proposal (origin='proposal')
        p_addr = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver2["id"],
            kind="address_change",
            character_id=lan["id"],
            payload={
                "address_term_id": at_old["id"],
                "listener_character_id": minh["id"],
                "self_term": "em",
                "listener_term": "anh",
                "change_reason": "Thân hơn",
                "quote": "Lan mở phong thư ở bến đò rồi nhìn Minh.",
            },
        )
        accept_proposal(
            conn,
            p_addr,
            {"self_term": "em", "listener_term": "anh", "change_reason": "Thân hơn"},
        )

        # Thêm 1 dòng address_term insert cùng cặp ở cùng phiên bản với origin='ledger'
        cur_at_ledger = conn.execute(
            "INSERT INTO address_term ("
            "book_id, speaker_character_id, listener_character_id, self_term, listener_term, "
            "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
            "change_reason, source, self_term_variants, listener_term_variants, usage_note"
            ") VALUES (?, ?, ?, 'cháu', 'chú', 2, NULL, 2, NULL, '', 'ai_suggested', '[]', '[]', '')",
            (book_id, lan["id"], minh["id"]),
        )
        at_ledger_id = int(cur_at_ledger.lastrowid)
        conn.execute(
            "INSERT INTO ledger_change ("
            "chapter_version_id, target_table, target_id, action, before_json, after_json, undone, origin, created_at"
            ") VALUES (?, 'address_term', ?, 'insert', NULL, ?, 0, 'ledger', '2026-11-23T10:00:00Z')",
            (
                ver2["id"],
                at_ledger_id,
                json.dumps(
                    {
                        "speaker_character_id": lan["id"],
                        "listener_character_id": minh["id"],
                        "self_term": "cháu",
                        "listener_term": "chú",
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()

        # Biên niên mới nhất cho ch2 để run_update_state chạy lại được
        run_summarize(
            conn,
            ch2["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport([_make_summary(f"C-{lan['id']}")]),
        )
        run_update_state(
            conn,
            ch2["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [{"review": "Chạy lại.", "state_changes": [], "relation_changes": [], "goal_changes": []}]
            ),
        )

        # Dòng proposal close vẫn undone=0 và cặp cũ vẫn đóng
        prop_lcs = [
            lc
            for lc in list_ledger_changes(conn, chapter_version_id=ver2["id"])
            if lc["origin"] == "proposal" and lc["target_table"] == "address_term" and lc["action"] == "close"
        ]
        assert len(prop_lcs) == 1
        assert prop_lcs[0]["undone"] == 0

        old_row = conn.execute(
            "SELECT valid_to_day, to_chapter_number FROM address_term WHERE id = ?",
            (at_old["id"],),
        ).fetchone()
        assert old_row["valid_to_day"] == 2
        assert old_row["to_chapter_number"] == 2
    finally:
        conn.close()


def test_k19_preview_ledger_rows_counts_exact_origin_ledger_rows(tmp_path: Path) -> None:
    """K19: Chương có ít nhất 3 dòng sổ origin=ledger (gồm cặp đóng + thêm) -> ledger_rows bằng đúng số dòng."""
    conn = open_database(tmp_path / "case_k19.db")
    try:
        book_id = int(create_book(conn, "Sách K19")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        v1 = save_chapter_content(conn, ch1["id"], "Chữ.")

        conn.execute(
            "INSERT INTO state_row ("
            "book_id, subject_character_id, attr_key, value, valid_from_day, valid_to_day, "
            "from_chapter_number, to_chapter_number, source, created_at"
            ") VALUES (?, ?, 'mood', 'Vui', 1, 2, 1, 2, 'ai', '2026-11-23T10:00:00Z')",
            (book_id, lan["id"]),
        )
        sr1_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.execute(
            "INSERT INTO state_row ("
            "book_id, subject_character_id, attr_key, value, valid_from_day, valid_to_day, "
            "from_chapter_number, to_chapter_number, source, created_at"
            ") VALUES (?, ?, 'mood', 'Lo âu', 2, NULL, 2, NULL, 'ai', '2026-11-23T10:00:00Z')",
            (book_id, lan["id"]),
        )
        sr2_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.execute(
            "INSERT INTO state_row ("
            "book_id, subject_character_id, attr_key, value, valid_from_day, valid_to_day, "
            "from_chapter_number, to_chapter_number, source, created_at"
            ") VALUES (?, ?, 'location', 'Bến đò', 2, NULL, 2, NULL, 'ai', '2026-11-23T10:00:00Z')",
            (book_id, lan["id"]),
        )
        sr3_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])

        # 3 dòng origin='ledger': close sr1 + insert sr2 (1 cặp) và insert sr3
        conn.execute(
            "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, before_json, after_json, undone, origin, created_at) "
            "VALUES (?, 'state_row', ?, 'close', ?, ?, 0, 'ledger', '2026-11-23T10:00:00Z')",
            (
                v1["id"],
                sr1_id,
                json.dumps({"value": "Vui", "valid_to_day": None, "to_chapter_number": None}),
                json.dumps({"value": "Vui", "valid_to_day": 2, "to_chapter_number": 2}),
            ),
        )
        conn.execute(
            "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, before_json, after_json, undone, origin, created_at) "
            "VALUES (?, 'state_row', ?, 'insert', NULL, ?, 0, 'ledger', '2026-11-23T10:00:00Z')",
            (v1["id"], sr2_id, json.dumps({"value": "Lo âu", "valid_to_day": None, "to_chapter_number": None})),
        )
        conn.execute(
            "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, before_json, after_json, undone, origin, created_at) "
            "VALUES (?, 'state_row', ?, 'insert', NULL, ?, 0, 'ledger', '2026-11-23T10:00:00Z')",
            (v1["id"], sr3_id, json.dumps({"value": "Bến đò", "valid_to_day": None, "to_chapter_number": None})),
        )
        conn.commit()

        prev = preview_chapter_reset(conn, ch1["id"])
        assert prev["ledger_rows"] == 3
        assert prev["notable"] is False
    finally:
        conn.close()


def test_k21_two_accepted_core_changes_same_field_same_chapter_reverts_cleanly(
    tmp_path: Path,
) -> None:
    """K21: Nhận hai lần core_change cùng ô, cùng chương -> reset đưa về trước lần đầu; skipped=0; keep rỗng."""
    conn = open_database(tmp_path / "case_k21.db")
    try:
        book_id = int(create_book(conn, "Sách K21")["id"])
        lan = create_character(
            conn, book_id, {"name": "Lan", "tier": "main", "core_json": {"identity": "Thợ may"}}
        )
        ch1 = create_chapter(conn, book_id, "Chương 1")
        v1 = save_chapter_content(conn, ch1["id"], "Bản 1.")
        v2 = save_chapter_content(conn, ch1["id"], "Bản 2.")

        p1 = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=v1["id"],
            kind="core_change",
            character_id=lan["id"],
            payload={"field": "identity", "from": "Thợ may", "to": "Chủ tiệm", "change_reason": "Lần 1", "evidence_story_event_ids": []},
        )
        accept_proposal(conn, p1, {"value": "Chủ tiệm"})

        p2 = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=v2["id"],
            kind="core_change",
            character_id=lan["id"],
            payload={"field": "identity", "from": "Chủ tiệm", "to": "Bà chủ lớn", "change_reason": "Lần 2", "evidence_story_event_ids": []},
        )
        accept_proposal(conn, p2, {"value": "Bà chủ lớn"})

        prev = preview_chapter_reset(conn, ch1["id"])
        assert prev["keep"] == []

        res = reset_chapter_ledger(conn, ch1["id"])
        assert res["skipped"] == 0
        lan_after = next(c for c in list_characters(conn, book_id) if c["id"] == lan["id"])
        assert lan_after["core_json"]["identity"] == "Thợ may"
    finally:
        conn.close()


def test_n_reset_chapter_keeps_manually_edited_act_summary_and_reverts_other_fields(
    tmp_path: Path,
) -> None:
    """U2: Gộp hồi xong, sửa thẳng plot_unit.summary -> reset giữ summary đã sửa, preview có keep 'tóm tắt hồi', các ô khác vẫn hoàn tác."""
    conn = open_database(tmp_path / "case_u2.db")
    try:
        book_id = int(create_book(conn, "Sách U2")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        lan_id = int(lan["id"])
        conn.execute(
            "UPDATE character SET now_text = 'Lan ban đầu.' WHERE id = ?", (lan_id,)
        )
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc U2"})
        conn.execute(
            "UPDATE plot_unit SET summary_so_far = 'Arc ban đầu.' WHERE id = ?",
            (arc["id"],),
        )
        act = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Hồi Một"},
        )
        conn.execute(
            "UPDATE plot_unit SET status = 'active' WHERE id = ?", (act["id"],)
        )
        ch1 = create_chapter(conn, book_id, "Chương 1")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        v1 = save_chapter_content(conn, ch1["id"], "Chữ chương 1.")
        conn.execute(
            "UPDATE chapter SET summary = 'S1.', summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.commit()
        close_plot_unit(conn, act["id"])

        consolidate_plot_unit(
            conn,
            act["id"],
            config=_TEST_AI_CONFIG,
            transport=_make_queue_transport(
                [
                    {
                        "act_summary": "Tóm tắt hồi sau gộp.",
                        "character_now": [
                            {"character": f"C-{lan_id}", "text": "Lan sau gộp."}
                        ],
                        "ledger_mismatch": [],
                        "arc_so_far": "Arc sau gộp.",
                    }
                ]
            ),
        )

        # Sửa thẳng tóm tắt hồi bằng SQL (giả lập đã đổi sau lần gộp)
        conn.execute(
            "UPDATE plot_unit SET summary = 'Tóm tắt hồi sửa tay.' WHERE id = ?",
            (act["id"],),
        )
        conn.commit()

        prev = preview_chapter_reset(conn, ch1["id"])
        assert prev["notable"] is True
        assert any(
            k["kind"] == "consolidation" and "tóm tắt hồi" in k["label"]
            for k in prev["keep"]
        )

        res = reset_chapter_ledger(conn, ch1["id"])
        assert res["consolidations_undone"] == 1

        units = list_plot_units(conn, book_id)
        act_after = next(u for u in units if u["id"] == act["id"])
        arc_after = next(u for u in units if u["id"] == arc["id"])
        assert act_after["summary"] == "Tóm tắt hồi sửa tay."
        assert arc_after["summary_so_far"] == "Arc ban đầu."
        lan_after = next(c for c in list_characters(conn, book_id) if c["id"] == lan_id)
        assert lan_after["now_text"] == "Lan ban đầu."
    finally:
        conn.close()
