"""Kiểm thử GD7-NV09b (P7): gộp nhân vật chuyển mục Chờ duyệt sang người giữ."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.world import (
    accept_proposal,
    create_address_term,
    create_character,
    create_foreshadow,
    create_plot_thread,
    merge_characters,
)


def _insert_proposal(
    conn,
    book_id: int,
    ver_id: int,
    kind: str,
    character_id: int | None,
    payload: dict[str, Any],
    *,
    status: str = "pending",
) -> int:
    cur = conn.execute(
        "INSERT INTO proposal ("
        "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, '2026-11-22T10:00:00Z')",
        (
            book_id,
            ver_id,
            kind,
            character_id,
            json.dumps(payload, ensure_ascii=False),
            status,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def _fetch_proposal(conn, prop_id: int) -> dict[str, Any]:
    row = conn.execute(
        "SELECT id, kind, character_id, payload_json, status FROM proposal WHERE id = ?",
        (prop_id,),
    ).fetchone()
    assert row is not None
    return {
        "id": int(row["id"]),
        "kind": str(row["kind"]),
        "character_id": int(row["character_id"]) if row["character_id"] is not None else None,
        "payload": json.loads(row["payload_json"]),
        "status": str(row["status"]),
    }


def test_merge_transfers_valid_proposals_and_keeps_history(tmp_path: Path) -> None:
    """Chuyển core_change, address_new B->L & X->B, address_change hợp lệ (nhận được); giữ character_new, accepted/dismissed, debt_drop/thread_close."""
    conn = open_database(tmp_path / "merge_transfer.db")
    try:
        book = create_book(conn, "Sách chuyển chờ duyệt")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        ver = save_chapter_content(conn, ch["id"], "Nội dung chương 1.")

        a = create_character(conn, b_id, {"name": "Bác Liêm", "tier": "main"})
        b = create_character(conn, b_id, {"name": "Ông Liêm", "tier": "extra"})
        l1 = create_character(conn, b_id, {"name": "Lan", "tier": "support"})
        l2 = create_character(conn, b_id, {"name": "Minh", "tier": "support"})
        l3 = create_character(conn, b_id, {"name": "Hùng", "tier": "support"})
        x = create_character(conn, b_id, {"name": "Chú Tư", "tier": "support"})

        a_id, b_id_char = int(a["id"]), int(b["id"])
        l1_id, l2_id, l3_id, x_id = int(l1["id"]), int(l2["id"]), int(l3["id"]), int(x["id"])

        # Hàng address_term B -> L2 (A chưa có với L2 -> được chuyển sang A khi gộp)
        at_b_l2 = create_address_term(
            conn,
            b_id,
            {
                "speaker_character_id": b_id_char,
                "listener_character_id": l2_id,
                "self_term": "tôi",
                "listener_term": "cháu",
            },
        )
        # Hàng address_term A -> L1 đã đóng (ca âm: chỉ đụng khi A->L1 đang mở)
        create_address_term(
            conn,
            b_id,
            {
                "speaker_character_id": a_id,
                "listener_character_id": l1_id,
                "self_term": "bác",
                "listener_term": "cháu",
                "valid_from_day": 1,
                "valid_to_day": 5,
            },
        )

        # 1. core_change của B -> chuyển sang A nguyên payload
        core_payload = {
            "field": "appearance",
            "from": "Áo nâu",
            "to": "Áo sờn vai",
            "reason": "Sau trận mưa",
        }
        p_core = _insert_proposal(conn, b_id, ver["id"], "core_change", b_id_char, core_payload)

        # 2. address_new B -> L3 (cả A và B chưa có hàng mở với L3) -> A -> L3 pending
        p_an_bl3 = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "address_new",
            b_id_char,
            {
                "listener_character_id": l3_id,
                "self_term": "ông",
                "listener_term": "cậu",
                "quote": "Cậu tới rồi à?",
            },
        )

        # 3. address_new X -> B -> X -> A pending
        p_an_xb = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "address_new",
            x_id,
            {
                "listener_character_id": b_id_char,
                "self_term": "tôi",
                "listener_term": "ông",
                "quote": "Chào ông.",
            },
        )

        # 4. Ca âm: address_new B -> L1 khi A chỉ có hàng đã đóng với L1 -> vẫn pending
        p_an_diff_sit = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "address_new",
            b_id_char,
            {
                "listener_character_id": l1_id,
                "self_term": "tại hạ",
                "listener_term": "cô nương",
                "quote": "Xin phép cô nương.",
            },
        )

        # 5. address_change trên hàng at_b_l2 (được chuyển sang A) -> pending, accept_proposal không lỗi
        p_ac_moved = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "address_change",
            b_id_char,
            {
                "address_term_id": at_b_l2["id"],
                "listener_character_id": l2_id,
                "self_term": "bác",
                "listener_term": "cháu",
                "change_reason": "Thân hơn",
                "quote": "Cháu ngồi đi.",
            },
        )

        # 6. character_new của B -> giữ như cũ (accepted + merged_into_character_id = A)
        p_char_new = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "character_new",
            b_id_char,
            {"name": "Ông Liêm", "note": "Trùng"},
        )

        # 7. Mục đã accepted / dismissed sẵn của B không đổi
        p_old_acc = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "core_change",
            b_id_char,
            {"field": "identity", "from": "A", "to": "B", "reason": "X"},
            status="accepted",
        )
        p_old_dis = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "core_change",
            b_id_char,
            {"field": "knowledge_voice", "from": "C", "to": "D", "reason": "Y"},
            status="dismissed",
        )

        # 8. debt_drop và thread_close (không gắn người) không đổi
        debt = create_foreshadow(conn, b_id, {"label": "Nợ 1", "content": "Nội dung nợ"})
        thread = create_plot_thread(conn, b_id, {"title": "Tuyến 1", "level": "main"})
        p_debt = _insert_proposal(
            conn, b_id, ver["id"], "debt_drop", None, {"foreshadow_id": debt["id"], "reason": "Hết"}
        )
        p_thread = _insert_proposal(
            conn, b_id, ver["id"], "thread_close", None, {"plot_thread_id": thread["id"], "reason": "Xong"}
        )

        res = merge_characters(conn, b_id_char, a_id)
        assert res["moved"]["proposal"] == 5
        assert res["conflicts"] == []

        c_res = _fetch_proposal(conn, p_core)
        assert c_res["character_id"] == a_id
        assert c_res["status"] == "pending"
        assert c_res["payload"] == core_payload

        bl3_res = _fetch_proposal(conn, p_an_bl3)
        assert bl3_res["character_id"] == a_id
        assert bl3_res["payload"]["listener_character_id"] == l3_id
        assert bl3_res["status"] == "pending"

        xb_res = _fetch_proposal(conn, p_an_xb)
        assert xb_res["character_id"] == x_id
        assert xb_res["payload"]["listener_character_id"] == a_id
        assert xb_res["status"] == "pending"

        sit_res = _fetch_proposal(conn, p_an_diff_sit)
        assert sit_res["character_id"] == a_id
        assert sit_res["status"] == "pending"

        ac_res = _fetch_proposal(conn, p_ac_moved)
        assert ac_res["character_id"] == a_id
        assert ac_res["status"] == "pending"
        # Nhận được không lỗi
        accepted_ac = accept_proposal(
            conn,
            p_ac_moved,
            {"self_term": "bác", "listener_term": "cháu", "change_reason": "Thân hơn"},
        )
        assert accepted_ac["status"] == "accepted"

        cn_res = _fetch_proposal(conn, p_char_new)
        assert cn_res["character_id"] == b_id_char
        assert cn_res["status"] == "accepted"
        assert cn_res["payload"]["merged_into_character_id"] == a_id

        assert _fetch_proposal(conn, p_old_acc)["character_id"] == b_id_char
        assert _fetch_proposal(conn, p_old_acc)["status"] == "accepted"
        assert _fetch_proposal(conn, p_old_dis)["character_id"] == b_id_char
        assert _fetch_proposal(conn, p_old_dis)["status"] == "dismissed"

        assert _fetch_proposal(conn, p_debt)["character_id"] is None
        assert _fetch_proposal(conn, p_debt)["status"] == "pending"
        assert _fetch_proposal(conn, p_thread)["character_id"] is None
        assert _fetch_proposal(conn, p_thread)["status"] == "pending"
    finally:
        conn.close()


def test_merge_dismisses_conflicting_and_orphaned_proposals_with_conflicts(
    tmp_path: Path,
) -> None:
    """Đặt dismissed và ghi conflicts cho tự trỏ, trùng address_term mở, mất address_term gốc, trùng ô với A."""
    conn = open_database(tmp_path / "merge_conflicts_prop.db")
    try:
        book = create_book(conn, "Sách xung đột chờ duyệt")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        ver = save_chapter_content(conn, ch["id"], "Nội dung chương 1.")

        a = create_character(conn, b_id, {"name": "Bác Liêm", "tier": "main"})
        b = create_character(conn, b_id, {"name": "Ông Liêm", "tier": "extra"})
        l1 = create_character(conn, b_id, {"name": "Lan", "tier": "support"})
        l2 = create_character(conn, b_id, {"name": "Minh", "tier": "support"})
        l3 = create_character(conn, b_id, {"name": "Hùng", "tier": "support"})

        a_id, b_id_char = int(a["id"]), int(b["id"])
        l1_id, l2_id, l3_id = int(l1["id"]), int(l2["id"]), int(l3["id"])

        at_a_l1 = create_address_term(
            conn,
            b_id,
            {
                "speaker_character_id": a_id,
                "listener_character_id": l1_id,
                "self_term": "bác",
                "listener_term": "cháu",
            },
        )
        at_b_l1 = create_address_term(
            conn,
            b_id,
            {
                "speaker_character_id": b_id_char,
                "listener_character_id": l1_id,
                "self_term": "tôi",
                "listener_term": "cô",
            },
        )
        create_address_term(
            conn,
            b_id,
            {
                "speaker_character_id": a_id,
                "listener_character_id": l2_id,
                "self_term": "chú",
                "listener_term": "con",
            },
        )

        # Ca 4b: address_new B -> L2 trùng hàng mở của A -> L2 -> dismissed
        p_an_open = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "address_new",
            b_id_char,
            {
                "listener_character_id": l2_id,
                "self_term": "tôi",
                "listener_term": "cậu",
                "quote": "Này cậu.",
            },
        )

        # Ca 4a: address_new A -> B (thành A -> A) -> dismissed
        p_an_self = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "address_new",
            a_id,
            {
                "listener_character_id": b_id_char,
                "self_term": "tôi",
                "listener_term": "ông",
                "quote": "Chào ông.",
            },
        )

        # Ca 4c: address_change trên at_b_l1 (bị xóa ở bước 12 vì A đã có at_a_l1) -> dismissed
        p_ac_lost = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "address_change",
            b_id_char,
            {
                "address_term_id": at_b_l1["id"],
                "listener_character_id": l1_id,
                "self_term": "tôi",
                "listener_term": "chị",
                "change_reason": "Đổi",
                "quote": "Chị ơi.",
            },
        )

        # Ca 4d: A và B cùng có mục chờ address_new tới L3 (A chưa có hàng mở với L3) -> giữ của A, dismissed của B
        # Cố tình chèn của B trước để kiểm ưu tiên giữ mục có từ trước của A bất kể thứ tự id
        p_an_b_l3 = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "address_new",
            b_id_char,
            {
                "listener_character_id": l3_id,
                "self_term": "tôi",
                "listener_term": "anh",
                "quote": "Anh ơi.",
            },
        )
        p_an_a_l3 = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "address_new",
            a_id,
            {
                "listener_character_id": l3_id,
                "self_term": "bác",
                "listener_term": "anh",
                "quote": "Anh à.",
            },
        )

        # Ca 4d thêm: A và B cùng có core_change cùng field 'mood' -> giữ của A, dismissed của B
        p_core_b = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "core_change",
            b_id_char,
            {"field": "identity", "from": "A", "to": "Mục B"},
        )
        p_core_a = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "core_change",
            a_id,
            {"field": "identity", "from": "A", "to": "Mục A"},
        )

        # Giữ thêm 1 mục hợp lệ từ B để kiểm moved['proposal'] == 1
        p_core_valid = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "core_change",
            b_id_char,
            {"field": "knowledge_voice", "from": "Cũ", "to": "Mới"},
        )

        res = merge_characters(conn, b_id_char, a_id)
        assert res["moved"]["proposal"] == 1

        # Kiểm trạng thái các mục bị bỏ
        for pid in (p_an_open, p_an_self, p_ac_lost, p_an_b_l3, p_core_b):
            assert _fetch_proposal(conn, pid)["status"] == "dismissed"

        # Kiểm mục giữ của A và mục chuyển hợp lệ
        assert _fetch_proposal(conn, p_an_a_l3)["status"] == "pending"
        assert _fetch_proposal(conn, p_core_a)["status"] == "pending"
        assert _fetch_proposal(conn, p_core_valid)["status"] == "pending"
        assert _fetch_proposal(conn, p_core_valid)["character_id"] == a_id

        # Kiểm conflicts: 1 dòng cho at_b_l1 (table address_term) + 5 dòng cho table='proposal'
        prop_conflicts = [c for c in res["conflicts"] if c["table"] == "proposal"]
        assert len(prop_conflicts) == 5
        assert all(c["code"] == "merge_conflict" and c["message"] for c in prop_conflicts)
        by_dropped = {c["dropped_id"]: c for c in prop_conflicts}
        assert set(by_dropped.keys()) == {
            p_an_open,
            p_an_self,
            p_ac_lost,
            p_an_b_l3,
            p_core_b,
        }
        assert by_dropped[p_an_open]["kept_id"] is None
        assert by_dropped[p_an_self]["kept_id"] is None
        assert by_dropped[p_ac_lost]["kept_id"] is None
        assert by_dropped[p_an_b_l3]["kept_id"] == p_an_a_l3
        assert by_dropped[p_core_b]["kept_id"] == p_core_a

        at_conflicts = [c for c in res["conflicts"] if c["table"] == "address_term"]
        assert len(at_conflicts) == 1
        assert at_conflicts[0]["kept_id"] == at_a_l1["id"]
        assert at_conflicts[0]["dropped_id"] == at_b_l1["id"]
    finally:
        conn.close()


def test_merge_proposals_same_open_address_dismissed(
    tmp_path: Path,
) -> None:
    """address_new trùng cặp-chiều đang mở -> dismissed; core_change không trùng của B -> chuyển sang A pending."""
    conn = open_database(tmp_path / "merge_prop_extra.db")
    try:
        book = create_book(conn, "Sách phụ chờ duyệt")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        ver = save_chapter_content(conn, ch["id"], "Nội dung.")

        a = create_character(conn, b_id, {"name": "Lan", "tier": "main"})
        b = create_character(conn, b_id, {"name": "Lan B", "tier": "extra"})
        l1 = create_character(conn, b_id, {"name": "Minh", "tier": "support"})

        a_id, b_id_char, l1_id = int(a["id"]), int(b["id"]), int(l1["id"])
        create_address_term(
            conn,
            b_id,
            {
                "speaker_character_id": a_id,
                "listener_character_id": l1_id,
                "self_term": "tôi",
                "listener_term": "anh",
            },
        )

        p_same_sit = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "address_new",
            b_id_char,
            {
                "listener_character_id": l1_id,
                "self_term": "em",
                "listener_term": "anh",
                "quote": "Anh ơi.",
            },
        )
        p_core_new = _insert_proposal(
            conn,
            b_id,
            ver["id"],
            "core_change",
            b_id_char,
            {
                "field": "knowledge_voice",
                "from": "Khi thấy lửa thì bỏ chạy",
                "to": "Ở lại dập lửa",
            },
        )

        res = merge_characters(conn, b_id_char, a_id)
        assert res["moved"]["proposal"] == 1
        assert _fetch_proposal(conn, p_same_sit)["status"] == "dismissed"
        cr_res = _fetch_proposal(conn, p_core_new)
        assert cr_res["status"] == "pending"
        assert cr_res["character_id"] == a_id
        assert len(res["conflicts"]) == 1
        assert res["conflicts"][0]["table"] == "proposal"
        assert res["conflicts"][0]["dropped_id"] == p_same_sit
    finally:
        conn.close()
