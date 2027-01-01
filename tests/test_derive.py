"""Kiểm thử GD6-NV06: suy diễn độ quan trọng sự kiện, ghim, phép xét tự nhận đổi lõi (tắt)."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.main import create_app
from app.pipeline import (
    apply_summary,
    derive_after_save,
    run_update_state,
)
from app.preset import update_preset
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.world import (
    accept_proposal,
    close_character_goal,
    create_character,
    create_character_core_version,
    create_character_goal,
    create_event_link,
    create_ledger_change,
    create_relation,
    create_state_row,
    create_story_event,
    dismiss_proposal,
    list_character_core_versions,
    list_ledger_changes,
    list_proposals,
    list_story_events,
    update_character,
    update_setting_profile,
    update_story_event,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _seed_ch1_base(tmp_path: Path, db_name: str = "derive.db") -> dict[str, Any]:
    conn = open_database(tmp_path / db_name)
    book = create_book(conn, "Sách suy diễn")
    ngoc = create_character(conn, book["id"], {"name": "Ngọc", "tier": "main"})
    minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
    tho = create_character(conn, book["id"], {"name": "Ông Thợ", "tier": "extra"})
    update_setting_profile(conn, book["id"], {"pov_character_id": ngoc["id"]})
    ch1 = create_chapter(conn, book["id"], "Chương mở")
    content1 = (
        "Ngọc bước vào sân.\n"
        "Minh nhìn theo.\n"
        "Ông Thợ đặt chén trà.\n"
        "Ngọc quyết định lên đường."
    )
    ver1 = save_chapter_content(conn, ch1["id"], content1)
    conn.execute(
        "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
        (ver1["id"], ch1["id"]),
    )
    conn.commit()
    return {
        "conn": conn,
        "book_id": book["id"],
        "ngoc": ngoc,
        "minh": minh,
        "tho": tho,
        "ch1": ch1,
        "ver1": ver1,
    }


def _insert_version_event(
    conn: sqlite3.Connection,
    *,
    book_id: int,
    chapter_id: int,
    chapter_version_id: int,
    content: str,
    character_ids: list[int],
    kind: str = "action",
    quote: str = "Ngọc bước vào sân.",
    importance: int = 2,
    importance_source: str = "derived",
    pinned: int = 0,
    story_day: int = 1,
) -> int:
    cur = conn.execute(
        "INSERT INTO story_event ("
        "book_id, chapter_id, story_day, day_certainty, time_of_day, "
        "content, character_ids, importance, deleted, "
        "scene_index, kind, quote, chapter_version_id, importance_source, pinned"
        ") VALUES (?, ?, ?, 'exact', 'morning', ?, ?, ?, 0, 1, ?, ?, ?, ?, ?)",
        (
            book_id,
            chapter_id,
            story_day,
            content,
            json.dumps(character_ids),
            importance,
            kind,
            quote,
            chapter_version_id,
            importance_source,
            pinned,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def _get_event_row(conn: sqlite3.Connection, event_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT id, importance, importance_source, pinned FROM story_event WHERE id = ?",
        (event_id,),
    ).fetchone()
    assert row is not None
    return row


def test_p1_a_importance_rules_positive_and_negative(tmp_path: Path) -> None:
    """(a) Đủ ca dương/âm cho điều (a)–(f) và mức 1 mặc định."""
    env = _seed_ch1_base(tmp_path, "p1_a.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]
        tho_id = env["tho"]["id"]

        # (a) Quan hệ đổi >= 2 bậc (từ +1 sang -1 -> | -1 - 1 | = 2) -> mức 3
        # (b) Nằm trong evidence của proposal core_change accepted -> mức 3
        ev_b_pos = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Chứng đổi thẻ lõi",
            character_ids=[tho_id],
        )
        conn.execute(
            "INSERT INTO proposal ("
            "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
            ") VALUES (?, ?, 'core_change', ?, ?, 'accepted', '2026-11-17T00:00:00Z')",
            (
                book_id,
                ver1_id,
                ngoc_id,
                json.dumps(
                    {
                        "field": "identity",
                        "from": "cũ",
                        "to": "mới",
                        "change_reason": "lý do",
                        "evidence_story_event_ids": [ev_b_pos],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()

        # (c) decision + event_link tới goal của main/support CÓ trong character_ids -> mức 3
        goal_minh = create_character_goal(
            conn, minh_id, {"content": "Tìm bến đò", "opened_chapter_number": 1}
        )
        ev_c_pos = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Minh quyết định tìm bến đò",
            character_ids=[minh_id],
            kind="decision",
        )
        create_event_link(
            conn,
            {
                "story_event_id": ev_c_pos,
                "target_table": "character_goal",
                "target_id": goal_minh["id"],
                "chapter_version_id": ver1_id,
            },
        )

        # (c âm) decision gắn mục tiêu của người KHÔNG có trong character_ids -> không theo (c)
        # (chỉ có extra tho_id trong character_ids -> cũng không theo (d)/(e) -> mức 1)
        ev_c_neg = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Ông Thợ quyết định việc không gắn với mình",
            character_ids=[tho_id],
            kind="decision",
        )
        create_event_link(
            conn,
            {
                "story_event_id": ev_c_neg,
                "target_table": "character_goal",
                "target_id": goal_minh["id"],
                "chapter_version_id": ver1_id,
            },
        )

        # (d) Có nhân vật main trong character_ids + event_link tới goal đang mở của bất kỳ ai (vd extra) -> mức 2
        goal_tho = create_character_goal(
            conn, tho_id, {"content": "Đóng cửa quán", "opened_chapter_number": 1}
        )
        ev_d_pos = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Ngọc nói chuyện liên quan mục tiêu Ông Thợ",
            character_ids=[ngoc_id],
            kind="talk",
        )
        create_event_link(
            conn,
            {
                "story_event_id": ev_d_pos,
                "target_table": "character_goal",
                "target_id": goal_tho["id"],
                "chapter_version_id": ver1_id,
            },
        )

        # (d/e âm) Chỉ có extra tham gia gắn mục tiêu của extra -> không theo (d)/(e) -> mức 1
        ev_de_neg = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Ông Thợ làm việc của mình",
            character_ids=[tho_id],
            kind="action",
        )
        create_event_link(
            conn,
            {
                "story_event_id": ev_de_neg,
                "target_table": "character_goal",
                "target_id": goal_tho["id"],
                "chapter_version_id": ver1_id,
            },
        )

        # (e) event_link tới goal đang mở của support CÓ trong character_ids (kind != decision) -> mức 2
        ev_e_pos = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Minh hành động vì mục tiêu",
            character_ids=[minh_id],
            kind="action",
        )
        create_event_link(
            conn,
            {
                "story_event_id": ev_e_pos,
                "target_table": "character_goal",
                "target_id": goal_minh["id"],
                "chapter_version_id": ver1_id,
            },
        )

        # (f) state_row mở trong phiên bản này có attr_key = body hoặc role -> mức 2
        ev_f_pos_body = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Ngọc bị thương ở tay",
            character_ids=[ngoc_id],
        )
        sr_body = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": ngoc_id,
                "attr_key": "body",
                "value": "Đau tay trái",
                "from_story_event_id": ev_f_pos_body,
            },
        )
        create_ledger_change(
            conn,
            {
                "chapter_version_id": ver1_id,
                "target_table": "state_row",
                "target_id": sr_body["id"],
                "action": "insert",
                "after_json": sr_body,
            },
        )

        ev_f_pos_role = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Minh nhận chức cai quản",
            character_ids=[minh_id],
        )
        sr_role = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": minh_id,
                "attr_key": "role",
                "value": "Cai quản bến",
                "from_story_event_id": ev_f_pos_role,
            },
        )
        create_ledger_change(
            conn,
            {
                "chapter_version_id": ver1_id,
                "target_table": "state_row",
                "target_id": sr_role["id"],
                "action": "insert",
                "after_json": sr_role,
            },
        )

        # (f âm) state_row attr_key khác body/role (vd location) -> không theo (f) -> mức 1
        ev_f_neg = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Ngọc đi sang phòng bên",
            character_ids=[ngoc_id],
        )
        sr_loc = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": ngoc_id,
                "attr_key": "location",
                "value": "Phòng bên",
                "from_story_event_id": ev_f_neg,
            },
        )
        create_ledger_change(
            conn,
            {
                "chapter_version_id": ver1_id,
                "target_table": "state_row",
                "target_id": sr_loc["id"],
                "action": "insert",
                "after_json": sr_loc,
            },
        )

        # Sự kiện không thỏa gì -> mức 1
        ev_none = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Trời đổ mưa phùn",
            character_ids=[ngoc_id],
        )

        res = derive_after_save(conn, ch1_id)
        assert _get_event_row(conn, ev_b_pos)["importance"] == 3
        assert _get_event_row(conn, ev_c_pos)["importance"] == 3
        assert _get_event_row(conn, ev_c_neg)["importance"] == 1
        assert _get_event_row(conn, ev_d_pos)["importance"] == 2
        assert _get_event_row(conn, ev_de_neg)["importance"] == 1
        assert _get_event_row(conn, ev_e_pos)["importance"] == 2
        assert _get_event_row(conn, ev_f_pos_body)["importance"] == 2
        assert _get_event_row(conn, ev_f_pos_role)["importance"] == 2
        assert _get_event_row(conn, ev_f_neg)["importance"] == 1
        assert _get_event_row(conn, ev_none)["importance"] == 1
        assert res["updated_events"] == 6
    finally:
        conn.close()


def test_p1_c_goal_closed_in_same_chapter_counts_as_open(tmp_path: Path) -> None:
    """(c) Mục tiêu đạt trong chương (achieved, closed_chapter_number=ch1.number) vẫn tính cho (d)."""
    env = _seed_ch1_base(tmp_path, "p1_c.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        tho_id = env["tho"]["id"]

        goal_open = create_character_goal(
            conn,
            tho_id,
            {
                "content": "Giao chìa khóa",
                "opened_chapter_number": 1,
            },
        )
        goal_achieved = close_character_goal(
            conn, goal_open["id"], "achieved", closed_chapter_number=1
        )
        ev_id = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Ngọc chứng kiến việc giao chìa khóa",
            character_ids=[ngoc_id],
            kind="action",
        )
        create_event_link(
            conn,
            {
                "story_event_id": ev_id,
                "target_table": "character_goal",
                "target_id": goal_achieved["id"],
                "chapter_version_id": ver1_id,
            },
        )

        derive_after_save(conn, ch1_id)
        assert _get_event_row(conn, ev_id)["importance"] == 2
    finally:
        conn.close()


def test_p1_d_manual_importance_never_downgraded_and_can_be_upgraded(tmp_path: Path) -> None:
    """(d) Sự kiện manual cố định: mức 3 mã tính 1 -> vẫn 3 & manual; mức 1 mã tính 3 -> vẫn 1 & manual."""
    env = _seed_ch1_base(tmp_path, "p1_d.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]

        ev_keep_high = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Tác giả đặt quan trọng",
            character_ids=[ngoc_id],
            importance=3,
            importance_source="manual",
            pinned=1,
        )

        ev_upgrade = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=ver1_id,
            content="Tác giả đặt phụ nhưng dẫn tới đổi quan hệ mạnh",
            character_ids=[ngoc_id, minh_id],
            importance=1,
            importance_source="manual",
            pinned=0,
        )
        rel = create_relation(
            conn,
            book_id,
            {
                "from_character_id": ngoc_id,
                "to_character_id": minh_id,
                "note": "Trở mặt",
                "from_story_event_id": ev_upgrade,
            },
        )
        create_ledger_change(
            conn,
            {
                "chapter_version_id": ver1_id,
                "target_table": "relation",
                "target_id": rel["id"],
                "action": "insert",
                "after_json": rel,
            },
        )

        res = derive_after_save(conn, ch1_id)
        row_high = _get_event_row(conn, ev_keep_high)
        assert row_high["importance"] == 3
        assert row_high["importance_source"] == "manual"
        assert row_high["pinned"] == 1

        row_up = _get_event_row(conn, ev_upgrade)
        assert row_up["importance"] == 1
        assert row_up["importance_source"] == "manual"
        assert row_up["pinned"] == 0
        assert res["updated_events"] == 0
    finally:
        conn.close()


def test_p1_e_manual_created_event_without_version_is_untouched(tmp_path: Path) -> None:
    """(e) Sự kiện tác giả tự thêm (chapter_version_id trống) không bị đổi."""
    env = _seed_ch1_base(tmp_path, "p1_e.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]

        ev_author = create_story_event(
            conn,
            book_id,
            {
                "chapter_id": ch1_id,
                "story_day": 1,
                "content": "Sự kiện tác giả tự thêm",
                "importance": 2,
            },
        )
        res = derive_after_save(conn, ch1_id)
        assert res["updated_events"] == 0
        row_author = _get_event_row(conn, ev_author["id"])
        assert row_author["importance"] == 2
        assert row_author["importance_source"] == "derived"
    finally:
        conn.close()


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


def _make_queued_transport(
    replies: list[dict[str, Any]],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queue = list(replies)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise httpx.ConnectError("Hết câu trả lời mock.", request=request)
        item = queue.pop(0)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": item["content"]},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _seed_summarized_ch1_via_apply_summary(
    tmp_path: Path, db_name: str
) -> dict[str, Any]:
    conn = open_database(tmp_path / db_name)
    book = create_book(conn, "Sách chạy update_state")
    ngoc = create_character(conn, book["id"], {"name": "Ngọc", "tier": "main"})
    minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
    update_setting_profile(conn, book["id"], {"pov_character_id": ngoc["id"]})
    ch1 = create_chapter(conn, book["id"], "Đêm mưa")
    content1 = (
        "Ngọc nhìn Minh lạnh nhạt rồi quay đi.\n"
        "Minh đặt chiếc áo khoác lên ghế.\n"
        "Gió thổi qua sân vắng."
    )
    ver1 = save_chapter_content(conn, ch1["id"], content1)
    summary1 = {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Sân nhà",
                "time_of_day": "evening",
                "time_expr": {
                    "text": "buổi tối",
                    "anchor": "previous_scene",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": [
                    {"character": f"C-{ngoc['id']}", "mode": "active"},
                    {"character": f"C-{minh['id']}", "mode": "active"},
                ],
                "summary": "Ngọc lạnh nhạt với Minh ngoài sân.",
            }
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Ngọc lạnh nhạt với Minh.",
                "participants": [f"C-{ngoc['id']}", f"C-{minh['id']}"],
                "kind": "change",
                "quote": "Ngọc nhìn Minh lạnh nhạt rồi quay đi.",
            },
            {
                "scene_index": 1,
                "content": "Gió thổi qua sân vắng.",
                "participants": [f"C-{ngoc['id']}"],
                "kind": "detail",
                "quote": "Gió thổi qua sân vắng.",
            },
        ],
        "chapter_summary": ("Ngọc nhìn Minh lạnh nhạt ngoài sân vào buổi tối rồi quay đi. " * 6).strip(),
        "one_line": "Ngọc lạnh nhạt với Minh.",
        "new_names": [],
        "ends_at": {"location": "Sân nhà", "hanging": "Không khí căng thẳng."},
    }
    apply_summary(conn, ch1["id"], ver1["id"], summary1)
    ev_rows = conn.execute(
        "SELECT id, content FROM story_event WHERE chapter_id = ? AND chapter_version_id = ? ORDER BY id ASC",
        (ch1["id"], ver1["id"]),
    ).fetchall()
    return {
        "conn": conn,
        "book_id": book["id"],
        "ngoc": ngoc,
        "minh": minh,
        "ch1": ch1,
        "ver1": ver1,
        "ev_ids": [int(r["id"]) for r in ev_rows],
    }


def test_p2_f_switch_off_still_derives_and_unsummarized_no_error(tmp_path: Path) -> None:
    """(f) Công tắc update_state_enabled tắt: vẫn chấm mức theo DB có sẵn; chương chưa tóm lượt -> không lỗi."""
    env = _seed_summarized_ch1_via_apply_summary(tmp_path, "p2_f.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]
        ev0_id, ev1_id = env["ev_ids"]

        # Seed sẵn proposal core_change đã nhận trỏ vào ev0_id
        conn.execute(
            "INSERT INTO proposal ("
            "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
            ") VALUES (?, ?, 'core_change', ?, ?, 'accepted', '2026-11-17T00:00:00Z')",
            (
                book_id,
                ver1_id,
                ngoc_id,
                json.dumps(
                    {
                        "field": "identity",
                        "from": "cũ",
                        "to": "mới",
                        "change_reason": "lý do",
                        "evidence_story_event_ids": [ev0_id],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()

        # Tắt công tắc update_state_enabled
        update_preset(conn, book_id, {"update_state_enabled": False})
        res = run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG)
        assert res == {"skipped": True}
        assert _get_event_row(conn, ev0_id)["importance"] == 3
        assert _get_event_row(conn, ev1_id)["importance"] == 1

        # Chương chưa tóm lượt khi công tắc tắt -> không lỗi
        ch_unsummarized = create_chapter(conn, book_id, "Chương chưa tóm lượt")
        res_empty = run_update_state(conn, ch_unsummarized["id"], config=_TEST_AI_CONFIG)
        assert res_empty == {"skipped": True}
    finally:
        conn.close()


def test_p2_g_run_update_state_twice_idempotent_importance(tmp_path: Path) -> None:
    """(g) Chạy lại run_update_state hai lần: mức giống nhau, updated_events lần hai = 0."""
    env = _seed_summarized_ch1_via_apply_summary(tmp_path, "p2_g.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        ch1_id = env["ch1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]
        ev0_id, ev1_id = env["ev_ids"]

        ai_reply = json.dumps(
            {
                "review": "Quan hệ giảm mạnh.",
                "state_changes": [],
                "relation_changes": [
                    {
                        "from": f"C-{ngoc_id}",
                        "to": f"C-{minh_id}",
                        "temperature": -2,
                        "note": "Trở mặt",
                        "event_ref": 0,
                        "quote": "Ngọc nhìn Minh lạnh nhạt rồi quay đi.",
                    }
                ],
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
        transport, _ = _make_queued_transport(
            [{"content": ai_reply}, {"content": ai_reply}]
        )

        res1 = run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=transport)
        assert set(res1.keys()) == {"applied", "skipped_same", "dropped", "over_budget"}
        assert _get_event_row(conn, ev0_id)["importance"] == 1
        assert _get_event_row(conn, ev1_id)["importance"] == 1

        res2 = run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=transport)
        assert set(res2.keys()) == {"applied", "skipped_same", "dropped", "over_budget"}
        assert _get_event_row(conn, ev0_id)["importance"] == 1
        assert _get_event_row(conn, ev1_id)["importance"] == 1

        second_derive = derive_after_save(conn, ch1_id)
        assert second_derive["updated_events"] == 0
    finally:
        conn.close()


def _insert_proposal(
    conn: sqlite3.Connection,
    *,
    book_id: int,
    chapter_version_id: int,
    kind: str,
    character_id: int,
    payload: dict[str, Any],
    status: str = "pending",
) -> int:
    cur = conn.execute(
        "INSERT INTO proposal ("
        "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, '2026-11-17T00:00:00Z')",
        (
            book_id,
            chapter_version_id,
            kind,
            character_id,
            json.dumps(payload, ensure_ascii=False),
            status,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def test_p3_i_accept_proposal_promotes_evidence_to_3_dismiss_keeps(tmp_path: Path) -> None:
    """(i) P3 điểm 4: nhận core_change -> sự kiện chứng thành 3 (giữ source); dismiss -> không đổi."""
    env = _seed_ch1_base(tmp_path, "p3_i.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]

        ev_core = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=env["ch1"]["id"],
            chapter_version_id=ver1_id,
            content="Chứng đổi lõi",
            character_ids=[ngoc_id],
            importance=1,
            importance_source="derived",
        )
        ev_dismiss = _insert_version_event(
            conn,
            book_id=book_id,
            chapter_id=env["ch1"]["id"],
            chapter_version_id=ver1_id,
            content="Chứng bị bỏ",
            character_ids=[ngoc_id],
            importance=1,
            importance_source="derived",
        )

        p_core = _insert_proposal(
            conn,
            book_id=book_id,
            chapter_version_id=ver1_id,
            kind="core_change",
            character_id=ngoc_id,
            payload={
                "field": "identity",
                "from": "",
                "to": "Người gác bến",
                "change_reason": "lý do",
                "evidence_story_event_ids": [ev_core],
            },
        )
        p_dismiss = _insert_proposal(
            conn,
            book_id=book_id,
            chapter_version_id=ver1_id,
            kind="core_change",
            character_id=ngoc_id,
            payload={
                "field": "inner_nature",
                "from": "",
                "to": "Bi quan",
                "change_reason": "lý do",
                "evidence_story_event_ids": [ev_dismiss],
            },
        )

        accept_proposal(conn, p_core, {"value": "Người gác bến"})
        row_core = _get_event_row(conn, ev_core)
        assert row_core["importance"] == 3
        assert row_core["importance_source"] == "derived"

        dismiss_proposal(conn, p_dismiss)
        row_dismiss = _get_event_row(conn, ev_dismiss)
        assert row_dismiss["importance"] == 1
    finally:
        conn.close()


def test_p4_j_put_pinned_manual_and_apply_summary_preserves_by_quote(tmp_path: Path) -> None:
    """(j) P4: PUT importance->manual, pinned 0/1 được, 2/true->400; apply_summary lần hai giữ theo normalize_quote."""
    db_path = tmp_path / "p4_j.db"
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app)

    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
    book = client.post("/api/books", json={"title": "Sách P4"}).json()
    ngoc = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Ngọc", "tier": "main"},
    ).json()
    ch1 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
    content1 = (
        '— "Tôi sẽ đi tìm anh," Ngọc nói.\n'
        "Minh đặt chìa khóa lên bàn.\n"
        "Trời bắt đầu mưa nặng hạt."
    )
    ver1 = client.post(
        f"/api/chapters/{ch1['id']}/chapter_versions",
        json={"content": content1},
    ).json()

    # create_story_event vẫn giữ nguyên, không nhận pinned
    r_create_bad = client.post(
        f"/api/books/{book['id']}/story_events",
        json={"content": "Sự kiện thêm tay", "pinned": 1},
    )
    assert r_create_bad.status_code == 400

    conn = open_database(db_path)
    try:
        summary_base = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Hiên nhà",
                    "time_of_day": "evening",
                    "time_expr": {
                        "text": "buổi tối",
                        "anchor": "previous_scene",
                        "offset_days": 0,
                        "certainty": "exact",
                    },
                    "present": [{"character": f"C-{ngoc['id']}", "mode": "active"}],
                    "summary": "Ngọc hứa đi tìm.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc hứa sẽ đi tìm.",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "talk",
                    "quote": '— "Tôi sẽ đi tìm anh," Ngọc nói.',
                },
                {
                    "scene_index": 1,
                    "content": "Minh đặt chìa khóa.",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "action",
                    "quote": "Minh đặt chìa khóa lên bàn.",
                },
            ],
            "chapter_summary": ("Ngọc nói sẽ đi tìm và Minh đặt chìa khóa lên bàn dưới hiên nhà buổi tối. " * 6).strip(),
            "one_line": "Ngọc hứa đi tìm.",
            "new_names": [],
            "ends_at": {"location": "Hiên nhà", "hanging": "Mưa rơi."},
        }
        apply_summary(conn, ch1["id"], ver1["id"], summary_base)

        evs = conn.execute(
            "SELECT id, quote FROM story_event WHERE chapter_id = ? AND chapter_version_id = ? ORDER BY id ASC",
            (ch1["id"], ver1["id"]),
        ).fetchall()
        ev1_id = int(evs[0]["id"])
        ev2_id = int(evs[1]["id"])
    finally:
        conn.close()

    # PUT importance -> manual; pinned 0/1 được; 2 / true -> 400; không có -> 404
    assert client.put("/api/story_events/99999", json={"pinned": 1}).status_code == 404
    assert client.put(f"/api/story_events/{ev1_id}", json={"pinned": 2}).status_code == 400
    assert client.put(f"/api/story_events/{ev1_id}", json={"pinned": True}).status_code == 400

    r_pin = client.put(f"/api/story_events/{ev1_id}", json={"importance": 3, "pinned": 1})
    assert r_pin.status_code == 200
    assert r_pin.json()["importance"] == 3
    assert r_pin.json()["importance_source"] == "manual"
    assert r_pin.json()["pinned"] == 1

    # Chỉ bỏ ghim -> vẫn giữ được
    r_unpin = client.put(f"/api/story_events/{ev1_id}", json={"pinned": 0})
    assert r_unpin.status_code == 200
    assert r_unpin.json()["pinned"] == 0
    assert client.put(f"/api/story_events/{ev1_id}", json={"pinned": 1}).status_code == 200

    # Sự kiện 2 chỉ đặt mức 1 (manual), không ghim
    r_imp1 = client.put(f"/api/story_events/{ev2_id}", json={"importance": 1})
    assert r_imp1.status_code == 200
    assert r_imp1.json()["importance_source"] == "manual"

    # Chạy lại apply_summary lần hai:
    # - Sự kiện 1 giữ nguyên câu trích (dù đổi kiểu ngoặc/gạch) -> giữ mức 3, manual, pinned=1
    # - Sự kiện 2 đổi sang câu trích khác -> mất mức manual (trở về mặc định 2, derived, pinned=0)
    conn2 = open_database(db_path)
    try:
        summary_rerun = {
            **summary_base,
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc tuyên bố đi tìm (viết lại).",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "talk",
                    "quote": '"Tôi sẽ đi tìm anh," Ngọc nói.',
                },
                {
                    "scene_index": 1,
                    "content": "Trời đổ mưa.",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "detail",
                    "quote": "Trời bắt đầu mưa nặng hạt.",
                },
            ],
        }
        apply_summary(conn2, ch1["id"], ver1["id"], summary_rerun)
        rerun_evs = conn2.execute(
            "SELECT content, importance, importance_source, pinned "
            "FROM story_event WHERE chapter_id = ? AND chapter_version_id = ? ORDER BY id ASC",
            (ch1["id"], ver1["id"]),
        ).fetchall()
        assert len(rerun_evs) == 2
        assert rerun_evs[0]["importance"] == 3
        assert rerun_evs[0]["importance_source"] == "manual"
        assert rerun_evs[0]["pinned"] == 1

        assert rerun_evs[1]["importance"] == 2
        assert rerun_evs[1]["importance_source"] == "derived"
        assert rerun_evs[1]["pinned"] == 0

        # Nhiều sự kiện cũ trùng một câu trích (1 cái mức 1 manual pinned=0, 1 cái mức 3 manual pinned=1)
        # -> sau khi tạo lại lấy mức cao nhất (3) và ghim (1).
        summary_dup = {
            **summary_base,
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc hứa đi tìm (bản 1).",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "talk",
                    "quote": '— "Tôi sẽ đi tìm anh," Ngọc nói.',
                },
                {
                    "scene_index": 1,
                    "content": "Ngọc hứa đi tìm (bản 2).",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "talk",
                    "quote": '"Tôi sẽ đi tìm anh," Ngọc nói.',
                },
            ],
        }
        apply_summary(conn2, ch1["id"], ver1["id"], summary_dup)
        dup_ids = [
            int(r[0])
            for r in conn2.execute(
                "SELECT id FROM story_event WHERE chapter_id = ? AND chapter_version_id = ? ORDER BY id ASC",
                (ch1["id"], ver1["id"]),
            ).fetchall()
        ]
        assert len(dup_ids) == 2
        update_story_event(conn2, dup_ids[0], {"importance": 1, "pinned": 0})
        update_story_event(conn2, dup_ids[1], {"importance": 3, "pinned": 1})

        summary_merged = {
            **summary_base,
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc hứa đi tìm (gộp).",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "talk",
                    "quote": '"Tôi sẽ đi tìm anh," Ngọc nói.',
                },
            ],
        }
        apply_summary(conn2, ch1["id"], ver1["id"], summary_merged)
        merged_ev = conn2.execute(
            "SELECT importance, importance_source, pinned FROM story_event "
            "WHERE chapter_id = ? AND chapter_version_id = ?",
            (ch1["id"], ver1["id"]),
        ).fetchone()
        assert merged_ev["importance"] == 3
        assert merged_ev["importance_source"] == "manual"
        assert merged_ev["pinned"] == 1
    finally:
        conn2.close()


def test_p5_k_story_events_js_pin_and_manual_labels() -> None:
    """(k) story_events.js có Ghim sự kiện này, Đã ghim, do bạn đặt; không innerHTML với dữ liệu."""
    js_text = (_REPO_ROOT / "web" / "js" / "story_events.js").read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
        assert forbidden not in js_text
    for expected in ("Ghim sự kiện này", "Đã ghim", '_bnMsg("bn_tag_manual"', "textContent"):
        assert expected in js_text
    # 8b.8c: nhãn mức do tác giả tự đặt nằm ở bảng chữ T3
    ui_text_js = (_REPO_ROOT / "web" / "js" / "ui_text.js").read_text(encoding="utf-8")
    assert "bn_tag_manual: {title: '{level}, do bạn đặt'}" in ui_text_js


def test_p6_h_author_downgrade_preserved_on_rerun_update_state(tmp_path: Path) -> None:
    """(h) Tác giả hạ mức 3 -> 1 bằng PUT rồi chạy lại run_update_state -> vẫn 1, manual, updated_events không đếm."""
    db_path = tmp_path / "p6_h.db"
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app)

    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
    book = client.post("/api/books", json={"title": "Sách P6h"}).json()
    ngoc = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Ngọc", "tier": "main"},
    ).json()
    minh = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Minh", "tier": "support"},
    ).json()
    ch1 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
    content1 = (
        "Ngọc nhìn Minh lạnh nhạt rồi quay đi.\n"
        "Gió thổi qua sân vắng."
    )
    ver1 = client.post(
        f"/api/chapters/{ch1['id']}/chapter_versions",
        json={"content": content1},
    ).json()

    conn = open_database(db_path)
    try:
        summary = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Sân nhà",
                    "time_of_day": "evening",
                    "time_expr": {
                        "text": "buổi tối",
                        "anchor": "previous_scene",
                        "offset_days": 0,
                        "certainty": "exact",
                    },
                    "present": [
                        {"character": f"C-{ngoc['id']}", "mode": "active"},
                        {"character": f"C-{minh['id']}", "mode": "active"},
                    ],
                    "summary": "Ngọc lạnh nhạt với Minh ngoài sân.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc lạnh nhạt với Minh.",
                    "participants": [f"C-{ngoc['id']}", f"C-{minh['id']}"],
                    "kind": "change",
                    "quote": "Ngọc nhìn Minh lạnh nhạt rồi quay đi.",
                },
            ],
            "chapter_summary": ("Ngọc nhìn Minh lạnh nhạt ngoài sân buổi tối rồi quay đi. " * 6).strip(),
            "one_line": "Ngọc lạnh nhạt với Minh.",
            "new_names": [],
            "ends_at": {"location": "Sân nhà", "hanging": "Căng thẳng."},
        }
        apply_summary(conn, ch1["id"], ver1["id"], summary)
        ev_id = int(
            conn.execute(
                "SELECT id FROM story_event WHERE chapter_id = ? AND chapter_version_id = ?",
                (ch1["id"], ver1["id"]),
            ).fetchone()["id"]
        )
        # Đặt mức 3 ban đầu rồi tác giả hạ xuống 1 qua PUT
        conn.execute("UPDATE story_event SET importance = 3 WHERE id = ?", (ev_id,))
        conn.commit()
    finally:
        conn.close()

    r_put = client.put(f"/api/story_events/{ev_id}", json={"importance": 1})
    assert r_put.status_code == 200
    assert r_put.json()["importance"] == 1
    assert r_put.json()["importance_source"] == "manual"

    conn2 = open_database(db_path)
    try:
        ai_reply = json.dumps(
            {
                "review": "Quan hệ giảm mạnh.",
                "state_changes": [],
                "relation_changes": [
                    {
                        "from": f"C-{ngoc['id']}",
                        "to": f"C-{minh['id']}",
                        "temperature": -2,
                        "note": "Trở mặt",
                        "event_ref": 0,
                        "quote": "Ngọc nhìn Minh lạnh nhạt rồi quay đi.",
                    }
                ],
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
        transport, _ = _make_queued_transport([{"content": ai_reply}])
        run_update_state(conn2, ch1["id"], config=_TEST_AI_CONFIG, transport=transport)

        row_after = _get_event_row(conn2, ev_id)
        assert row_after["importance"] == 1
        assert row_after["importance_source"] == "manual"

        derive_res = derive_after_save(conn2, ch1["id"])
        assert derive_res["updated_events"] == 0
    finally:
        conn2.close()



