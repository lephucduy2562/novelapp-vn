"""Kiểm thử X1 cho GD8b-NV07: nhận/hoàn tác cả lượt, sổ theo chương, since_refine, overview, migration 053."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import sqlite3

from fastapi.testclient import TestClient
import httpx

from app.config import save_config
from app.main import create_app
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.storage.finding import create_finding
from app.world import (
    create_address_term,
    create_character,
)
from app.world.author_edit import _record_edit
from app.world.foreshadow import create_foreshadow
from app.world.ledger_change import _insert_ledger_change_in_tx
from app.world.plot_thread import create_plot_thread
from app.world.state_row import create_state_row

_SAMPLE_PW = "Mat-khau-test-8b7!"

_LEDGER_TABLES = (
    "state_row",
    "relation",
    "character_goal",
    "address_term",
    "character",
    "character_core_version",
    "character_pair",
    "plot_thread",
    "foreshadow",
)


def _snapshot_tables(conn: sqlite3.Connection) -> dict[str, list[dict]]:
    snap: dict[str, list[dict]] = {}
    for tbl in _LEDGER_TABLES:
        cur = conn.execute(f"SELECT * FROM {tbl} ORDER BY id ASC")
        cols = [c[0] for c in cur.description]
        rows = []
        for r in cur.fetchall():
            d = dict(zip(cols, r))
            d.pop("created_at", None)
            d.pop("updated_at", None)
            rows.append(d)
        snap[tbl] = rows
    return snap


def _setup_app(tmp_path: Path):
    db_path = tmp_path / "test_8b7.db"
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text("", encoding="utf-8")
    app = create_app(database_path=db_path, config_path=cfg_path)
    client = TestClient(app)
    res = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert res.status_code in (200, 204)
    return client, db_path


def _insert_proposal(
    conn: sqlite3.Connection,
    book_id: int,
    chapter_version_id: int,
    kind: str,
    character_id: int | None,
    payload: dict,
    status: str = "pending",
) -> int:
    cur = conn.execute(
        "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, '2026-12-20T10:00:00Z')",
        (book_id, chapter_version_id, kind, character_id, json.dumps(payload, ensure_ascii=False), status),
    )
    conn.commit()
    return int(cur.lastrowid)


def test_accept_batch_six_kinds_undo_and_reaccept(tmp_path: Path) -> None:
    """Nhận cả lượt 6 loại -> hoàn tác cả lượt trả y hệt trạng thái -> nhận lại được."""
    client, db_path = _setup_app(tmp_path)
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Bến đò")
        ch1 = create_chapter(conn, book["id"], "Mở đầu", 1)
        ver1 = save_chapter_content(conn, ch1["id"], "Đoạn một.\n\nĐoạn hai.", source="ai_draft")
        conn.execute("UPDATE chapter SET story_day_start = 1, story_day_end = 1 WHERE id = ?", (ch1["id"],))
        conn.commit()

        c1 = create_character(conn, book["id"], {"name": "Hạnh", "tier": "main", "core_json": {"identity": "Thợ may"}})
        c2 = create_character(conn, book["id"], {"name": "Thành", "tier": "main", "core_json": {"identity": "Chài lưới"}})
        c3 = create_character(conn, book["id"], {"name": "Toàn", "tier": "support"})

        at_old = create_address_term(conn, book["id"], {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "em",
            "listener_term": "anh",
            "valid_from_day": 1,
        })
        fs = create_foreshadow(conn, book["id"], {"content": "Chiếc nón lá rách", "status": "open", "planted_chapter_number": 1})
        pt = create_plot_thread(conn, book["id"], {"title": "Tìm chỗ ở", "status": "active"})

        p_core = _insert_proposal(conn, book["id"], ver1["id"], "core_change", c1["id"], {
            "field": "identity",
            "from": "Thợ may",
            "to": "Thợ may kiêm lái đò",
            "change_reason": "Giúp đò qua sông",
            "evidence_story_event_ids": [],
        })
        p_addr_chg = _insert_proposal(conn, book["id"], ver1["id"], "address_change", c1["id"], {
            "address_term_id": at_old["id"],
            "listener_character_id": c2["id"],
            "self_term": "tôi",
            "listener_term": "anh",
            "change_reason": "Xa cách dần",
            "quote": "Tôi không đi nữa.",
        })
        p_addr_new = _insert_proposal(conn, book["id"], ver1["id"], "address_new", c2["id"], {
            "listener_character_id": c3["id"],
            "self_term": "mình",
            "listener_term": "cậu",
            "quote": "Mình với cậu cùng đi.",
        })
        p_bond = _insert_proposal(conn, book["id"], ver1["id"], "bond_new", c2["id"], {
            "first_character_id": c2["id"],
            "second_character_id": c3["id"],
            "shared_history": "Lớn lên cùng xóm",
            "first_to_second": {"bond_role": "Bạn", "note": "Tin tưởng"},
            "second_to_first": {"bond_role": "Bạn", "note": "Hơi dè chừng"},
            "quote": "Cùng lớn lên ở bến.",
        })
        p_debt = _insert_proposal(conn, book["id"], ver1["id"], "debt_drop", None, {
            "foreshadow_id": fs["id"],
            "label": "Chiếc nón lá",
            "content": "Chiếc nón lá rách",
        })
        p_thread = _insert_proposal(conn, book["id"], ver1["id"], "thread_close", None, {
            "plot_thread_id": pt["id"],
            "title": "Tìm chỗ ở",
            "chapter_number": 1,
        })

        before_snap = _snapshot_tables(conn)

        items = [
            {"proposal_id": p_core, "accept": {"value": "Thợ may kiêm lái đò"}},
            {"proposal_id": p_addr_chg, "accept": {"self_term": "tôi", "listener_term": "anh", "change_reason": "Xa cách dần"}},
            {"proposal_id": p_addr_new, "accept": {"self_term": "mình", "listener_term": "cậu"}},
            {"proposal_id": p_bond, "accept": {"shared_history": "Lớn lên cùng xóm", "first_to_second": {"bond_role": "Bạn", "note": "Tin tưởng"}, "second_to_first": {"bond_role": "Bạn", "note": "Hơi dè chừng"}}},
            {"proposal_id": p_debt, "accept": {}},
            {"proposal_id": p_thread, "accept": {}},
        ]

        res = client.post(f"/api/chapters/{ch1['id']}/proposals/accept_batch", json={"items": items})
        assert res.status_code == 200, res.text
        body = res.json()
        batch_id = body["accept_batch_id"]
        assert isinstance(batch_id, int) and batch_id >= 1
        assert body["created_at"]
        assert len(body["proposals"]) == 6
        assert all(p["status"] == "accepted" for p in body["proposals"])

        # Đúng 1 dòng accept_batch và mọi dòng sổ mới đều mang proposal_id + accept_batch_id
        batch_cnt = conn.execute("SELECT COUNT(*) FROM accept_batch").fetchone()[0]
        assert batch_cnt == 1
        lc_rows = conn.execute("SELECT id, proposal_id, accept_batch_id, target_table, action FROM ledger_change WHERE accept_batch_id = ?", (batch_id,)).fetchall()
        assert len(lc_rows) >= 6
        assert all(r["proposal_id"] is not None for r in lc_rows)

        # Kiểm GET /api/chapters/{id}/ledger_changes
        lc_api = client.get(f"/api/chapters/{ch1['id']}/ledger_changes")
        assert lc_api.status_code == 200
        lc_list = lc_api.json()
        assert all(r["change_group"] == "batch" for r in lc_list)
        assert all(r["accept_batch_id"] == batch_id for r in lc_list)
        assert all(r["undo_locked"] is False and r["undo_lock_reason"] is None for r in lc_list)
        assert {r["proposal_id"] for r in lc_list} == {p_core, p_addr_chg, p_addr_new, p_bond, p_debt, p_thread}
        # Mỗi dòng có character_ids đúng cho xưng hô, thẻ đôi, hồ sơ
        for r in lc_list:
            if r["target_table"] == "address_term" and r["proposal_id"] == p_addr_chg:
                assert set(r["character_ids"]) == {c1["id"], c2["id"]}
            if r["target_table"] == "character_pair":
                assert set(r["character_ids"]) == {c2["id"], c3["id"]}
            if r["target_table"] == "character":
                assert r["character_ids"] == [c1["id"]]

        # Gửi lặp lại cùng lượt bị từ chối (chống bấm đúp)
        dup_res = client.post(f"/api/chapters/{ch1['id']}/proposals/accept_batch", json={"items": items})
        assert dup_res.status_code == 400
        assert dup_res.json().get("code") == "pd_already"

        # Hoàn tác cả lượt
        u_res = client.post(f"/api/accept_batches/{batch_id}/undo")
        assert u_res.status_code == 200, u_res.text
        u_body = u_res.json()
        assert set(u_body["undone_proposal_ids"]) == {p_core, p_addr_chg, p_addr_new, p_bond, p_debt, p_thread}
        assert u_body["kept_proposal_ids"] == []

        after_undo_snap = _snapshot_tables(conn)
        assert after_undo_snap == before_snap

        # Các đề xuất về lại pending
        statuses = {r["id"]: r["status"] for r in conn.execute("SELECT id, status FROM proposal").fetchall()}
        assert all(v == "pending" for v in statuses.values())

        # Dòng sổ cũ vẫn giữ undone = 1
        old_undone = conn.execute("SELECT undone FROM ledger_change WHERE accept_batch_id = ?", (batch_id,)).fetchall()
        assert all(int(r[0]) == 1 for r in old_undone)

        # Nhận lại cùng các mục -> tạo lượt mới và dòng sổ mới
        re_res = client.post(f"/api/chapters/{ch1['id']}/proposals/accept_batch", json={"items": items})
        assert re_res.status_code == 200, re_res.text
        assert re_res.json()["accept_batch_id"] != batch_id

        # 404 khi không có accept_batch
        miss_undo = client.post("/api/accept_batches/999999/undo")
        assert miss_undo.status_code == 404
        assert miss_undo.json().get("code") == "er_not_found"
    finally:
        conn.close()


def test_accept_batch_rollback_and_rejections(tmp_path: Path) -> None:
    """Rút lui cả lượt khi 1 mục lỗi; 400 cho loại cấm hoặc mục của chương khác."""
    client, db_path = _setup_app(tmp_path)
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Thử rollback")
        ch1 = create_chapter(conn, book["id"], "Ch1", 1)
        ch2 = create_chapter(conn, book["id"], "Ch2", 2)
        v1 = save_chapter_content(conn, ch1["id"], "Một.", source="ai_draft")
        v2 = save_chapter_content(conn, ch2["id"], "Hai.", source="ai_draft")

        c1 = create_character(conn, book["id"], {"name": "An", "tier": "main", "core_json": {"identity": "Cũ"}})
        c2 = create_character(conn, book["id"], {"name": "Bình", "tier": "main"})
        c3 = create_character(conn, book["id"], {"name": "Cúc", "tier": "extra"})

        at = create_address_term(conn, book["id"], {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "tôi",
            "listener_term": "bạn",
            "valid_from_day": 1,
        })
        p_ok = _insert_proposal(conn, book["id"], v1["id"], "core_change", c1["id"], {
            "field": "identity", "from": "Cũ", "to": "Mới", "change_reason": "Test",
        })
        p_bad_addr = _insert_proposal(conn, book["id"], v1["id"], "address_change", c1["id"], {
            "address_term_id": at["id"], "listener_character_id": c2["id"],
            "self_term": "anh", "listener_term": "em", "change_reason": "Đổi",
        })
        # Đóng xưng hô để mục p_bad_addr lỗi khi nhận
        conn.execute("UPDATE address_term SET valid_to_day = 2 WHERE id = ?", (at["id"],))
        conn.commit()

        r1 = client.post(f"/api/chapters/{ch1['id']}/proposals/accept_batch", json={
            "items": [
                {"proposal_id": p_ok, "accept": {"value": "Mới"}},
                {"proposal_id": p_bad_addr, "accept": {"self_term": "anh", "listener_term": "em", "change_reason": "Đổi"}},
            ]
        })
        assert r1.status_code == 400
        j1 = r1.json()
        assert j1.get("code") == "pd_address_closed"
        assert j1.get("proposal_id") == p_bad_addr
        assert conn.execute("SELECT COUNT(*) FROM accept_batch").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM ledger_change").fetchone()[0] == 0
        assert conn.execute("SELECT status FROM proposal WHERE id = ?", (p_ok,)).fetchone()[0] == "pending"

        # Từ chối loại cấm
        for bad_kind, bad_char, bad_payload in [
            ("character_new", c3["id"], {"name": "Cúc"}),
            ("core_draft", c1["id"], {"fields": {"identity": "A"}}),
            ("update_state_bundle", None, {"checkpoint_id": 1}),
        ]:
            p_bad_kind = _insert_proposal(conn, book["id"], v1["id"], bad_kind, bad_char, bad_payload)
            rk = client.post(f"/api/chapters/{ch1['id']}/proposals/accept_batch", json={
                "items": [{"proposal_id": p_bad_kind, "accept": {}}]
            })
            assert rk.status_code == 400
            assert rk.json().get("proposal_id") == p_bad_kind

        # Từ chối mục của chương khác
        p_ch2 = _insert_proposal(conn, book["id"], v2["id"], "core_change", c1["id"], {
            "field": "identity", "from": "Cũ", "to": "Khác", "change_reason": "Ch2",
        })
        r_ch = client.post(f"/api/chapters/{ch1['id']}/proposals/accept_batch", json={
            "items": [{"proposal_id": p_ch2, "accept": {"value": "Khác"}}]
        })
        assert r_ch.status_code == 400
        assert r_ch.json().get("proposal_id") == p_ch2
    finally:
        conn.close()


def test_partial_undo_and_lock_reasons_match_real_undo(tmp_path: Path) -> None:
    """Hoàn tác một phần sau sửa tay; undo_locked khớp kết quả hoàn tác thật trên bản sao DB."""
    client, db_path = _setup_app(tmp_path)
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Khóa hoàn tác")
        ch1 = create_chapter(conn, book["id"], "Ch1", 1)
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung.", source="ai_draft")
        v2 = save_chapter_content(conn, ch1["id"], "Nội dung sửa.", source="manual")

        c1 = create_character(conn, book["id"], {"name": "Lan", "tier": "main", "core_json": {"identity": "Gốc"}})
        c2 = create_character(conn, book["id"], {"name": "Minh", "tier": "main"})
        sr_old = create_state_row(conn, book["id"], {
            "subject_character_id": c1["id"], "attr_key": "location", "value": "Nhà", "valid_from_day": 1,
        })
        # Dòng AI ghi trên v1 (cũ) và dòng AI ghi trên v2 (mới hơn)
        _insert_ledger_change_in_tx(conn, v1["id"], "state_row", sr_old["id"], "insert", None, dict(sr_old), origin="ledger")
        sr_v2 = create_state_row(conn, book["id"], {
            "subject_character_id": c2["id"], "attr_key": "location", "value": "Chợ", "valid_from_day": 1,
        })
        _insert_ledger_change_in_tx(conn, v2["id"], "state_row", sr_v2["id"], "insert", None, dict(sr_v2), origin="ledger")
        conn.commit()

        # Nhận lượt trên v1 (phiên bản cũ) vẫn phải hiện ở ledger_changes của chương
        p1 = _insert_proposal(conn, book["id"], v1["id"], "core_change", c1["id"], {
            "field": "identity", "from": "Gốc", "to": "Mới từ AI", "change_reason": "R1",
        })
        fs = create_foreshadow(conn, book["id"], {"content": "Vật cũ", "status": "open", "planted_chapter_number": 1})
        p2 = _insert_proposal(conn, book["id"], v1["id"], "debt_drop", None, {
            "foreshadow_id": fs["id"], "content": "Vật cũ",
        })
        res = client.post(f"/api/chapters/{ch1['id']}/proposals/accept_batch", json={
            "items": [
                {"proposal_id": p1, "accept": {"value": "Mới từ AI"}},
                {"proposal_id": p2, "accept": {}},
            ]
        })
        assert res.status_code == 200
        batch_id = res.json()["accept_batch_id"]

        # Sửa tay hồ sơ Lan sau lượt nhận -> khóa bởi author_edit
        upd = client.put(f"/api/characters/{c1['id']}", json={"core_json": {"identity": "Tác giả sửa tay"}})
        assert upd.status_code == 200
        # Ghi nhận author_edit có timestamp sau ledger_change của p1
        conn.execute(
            "UPDATE author_edit SET created_at = '2099-01-01T00:00:00.000000Z' WHERE target_table = 'character' AND target_id = ?",
            (c1["id"],),
        )
        # Đổi trạng thái sr_v2 trực tiếp (không có author_edit) -> khóa bởi changed_later
        conn.execute("UPDATE state_row SET value = 'Bến' WHERE id = ?", (sr_v2["id"],))
        conn.commit()

        lc_list = client.get(f"/api/chapters/{ch1['id']}/ledger_changes").json()
        # Không còn dòng ai_update của v1
        assert not any(r["change_group"] == "ai_update" and r["chapter_version_id"] == v1["id"] for r in lc_list)
        # Có dòng ai_update của v2
        assert any(r["change_group"] == "ai_update" and r["chapter_version_id"] == v2["id"] for r in lc_list)
        # Vẫn có dòng batch từ đề xuất trên v1
        assert any(r["change_group"] == "batch" and r["chapter_version_id"] == v1["id"] for r in lc_list)

        # Kiểm undo_lock_reason
        p1_rows = [r for r in lc_list if r["proposal_id"] == p1]
        assert any(r["undo_locked"] is True and r["undo_lock_reason"] == "author_edit" for r in p1_rows)
        sr_v2_row = next(r for r in lc_list if r["target_table"] == "state_row" and r["target_id"] == sr_v2["id"])
        assert sr_v2_row["undo_locked"] is True and sr_v2_row["undo_lock_reason"] == "changed_later"

        # Đối chiếu undo_locked với kết quả gọi hoàn tác thật trên bản sao DB
        for r in lc_list:
            if r["undone"] == 1:
                assert r["undo_locked"] is False
                continue
            copy_path = tmp_path / f"copy_{r['id']}.db"
            shutil.copyfile(db_path, copy_path)
            copy_cfg = tmp_path / "copy_cfg.toml"
            copy_cfg.write_text("", encoding="utf-8")
            copy_app = create_app(database_path=copy_path, config_path=copy_cfg)
            copy_client = TestClient(copy_app)
            copy_client.post("/api/auth/login", json={"password": _SAMPLE_PW})
            u_real = copy_client.post(f"/api/ledger_changes/{r['id']}/undo")
            if r["undo_locked"]:
                assert u_real.status_code == 409, f"Row {r['id']} expected locked"
            else:
                assert u_real.status_code == 200, f"Row {r['id']} expected undoable"

        # Hoàn tác cả lượt: p1 bị giữ nguyên, p2 về pending
        u_batch = client.post(f"/api/accept_batches/{batch_id}/undo").json()
        assert u_batch["undone_proposal_ids"] == [p2]
        assert u_batch["kept_proposal_ids"] == [p1]
    finally:
        conn.close()


def test_single_accept_sets_proposal_id_and_since_refine_and_overview(tmp_path: Path) -> None:
    """Nhận lẻ gắn proposal_id; since_refine=true so bản trước sửa văn với bản đang dùng; overview đúng."""
    client, db_path = _setup_app(tmp_path)
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Tổng quan & So hai bản")
        ch = create_chapter(conn, book["id"], "Ch1", 1)
        v_draft = save_chapter_content(conn, ch["id"], "Đoạn gốc một.\n\nĐoạn gốc hai.", source="ai_draft")
        v_ref = save_chapter_content(conn, ch["id"], "Đoạn sửa một.\n\nĐoạn gốc hai.", source="ai_refine")
        v_man = save_chapter_content(conn, ch["id"], "Đoạn sửa một.\n\nĐoạn tay hai.", source="manual")

        # Không có since_refine -> phản hồi cũ, không có refine_chapter_version, diff is None
        rv_old = client.get(f"/api/chapters/{ch['id']}/refine_view").json()
        assert "refine_chapter_version" not in rv_old
        assert rv_old["diff"] is None

        # Có since_refine=true -> so v_draft với v_man
        rv_new = client.get(f"/api/chapters/{ch['id']}/refine_view?since_refine=true").json()
        assert rv_new["refine_chapter_version"]["id"] == v_ref["id"]
        assert rv_new["previous_chapter_version"]["id"] == v_draft["id"]
        assert rv_new["current_chapter_version"]["id"] == v_man["id"]
        assert rv_new["diff"] is not None and rv_new["diff"]["has_changes"] is True

        # Tổng quan: REFINE_NOTE_MINOR/MAJOR không tính; REFINE_UNRESOLVED tính open_refine_unresolved
        f_minor = create_finding(conn, v_man["id"], {
            "source": "refine", "rule_id": "REFINE_NOTE_MINOR", "severity": "observe", "advice": "Nhỏ",
        })
        f_major = create_finding(conn, v_man["id"], {
            "source": "refine", "rule_id": "REFINE_NOTE_MAJOR", "severity": "block", "advice": "Lớn",
        })
        f_unres = create_finding(conn, v_man["id"], {
            "source": "refine", "rule_id": "REFINE_UNRESOLVED", "severity": "block", "advice": "Chưa đạt",
        })
        ov1 = client.get(f"/api/books/{book['id']}/overview").json()
        c_ov1 = ov1["chapters"][0]
        assert c_ov1["open_refine_unresolved"] is True
        assert c_ov1["open_finding_count"] == 1
        assert c_ov1["work_count"] == 1
        assert ov1["check_work_count"] == 1
        assert c_ov1["max_finding_severity"] == "block"

        # Bỏ qua REFINE_UNRESOLVED -> open_refine_unresolved = False, count = 0
        client.put(f"/api/findings/{f_unres['id']}", json={"status": "dismissed"})
        ov2 = client.get(f"/api/books/{book['id']}/overview").json()
        c_ov2 = ov2["chapters"][0]
        assert c_ov2["open_refine_unresolved"] is False
        assert c_ov2["open_finding_count"] == 0
        assert c_ov2["work_count"] == 0
        assert c_ov2["max_finding_severity"] is None

        # Mở lại REFINE_UNRESOLVED -> True
        client.put(f"/api/findings/{f_unres['id']}", json={"status": "open"})
        ov3 = client.get(f"/api/books/{book['id']}/overview").json()
        assert ov3["chapters"][0]["open_refine_unresolved"] is True
        assert f_minor["id"] and f_major["id"]

        # Nhận lẻ gắn proposal_id
        c1 = create_character(conn, book["id"], {"name": "Mai", "tier": "main", "core_json": {"identity": "A"}})
        p_single = _insert_proposal(conn, book["id"], v_man["id"], "core_change", c1["id"], {
            "field": "identity", "from": "A", "to": "B", "change_reason": "Single",
        })
        acc = client.post(f"/api/proposals/{p_single}/accept", json={"value": "B"})
        assert acc.status_code == 200
        s_rows = conn.execute("SELECT proposal_id, accept_batch_id FROM ledger_change WHERE proposal_id = ?", (p_single,)).fetchall()
        assert len(s_rows) == 2
        assert all(r["accept_batch_id"] is None for r in s_rows)
        lc_single = client.get(f"/api/chapters/{ch['id']}/ledger_changes").json()
        assert all(r["change_group"] == "single" for r in lc_single if r["proposal_id"] == p_single)
    finally:
        conn.close()


def test_migration_053_upgrade_from_52(tmp_path: Path) -> None:
    """Nâng cấp DB từ mốc schema 52 (có dòng ledger_change cũ) lên 53 đạt integrity_check & foreign_key_check."""
    mig_dir = Path(__file__).resolve().parent.parent / "app" / "storage" / "migrations"
    schema_sql = (Path(__file__).resolve().parent.parent / "app" / "storage" / "schema.sql").read_text(encoding="utf-8")
    old_db = tmp_path / "old_52.db"
    conn = sqlite3.connect(old_db)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(schema_sql)
    for sql_file in sorted(mig_dir.glob("*.sql")):
        ver = int(sql_file.name.split("_", 1)[0])
        if ver > 52:
            continue
        conn.executescript(sql_file.read_text(encoding="utf-8"))
        conn.execute(f"PRAGMA user_version = {ver}")
    conn.execute("INSERT INTO book (title, created_at, updated_at) VALUES ('Sách cũ', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')")
    conn.execute("INSERT INTO chapter (book_id, number, title) VALUES (1, 1, 'Ch1')")
    conn.execute("INSERT INTO chapter_version (chapter_id, source, content, sha256, created_at) VALUES (1, 'manual', 'Chữ cũ', 'abc', '2026-01-01T00:00:00Z')")
    conn.execute(
        "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, before_json, after_json, undone, origin, created_at) "
        "VALUES (1, 'state_row', 99, 'insert', NULL, '{}', 0, 'proposal', '2026-01-01T00:00:00Z')"
    )
    conn.commit()
    conn.close()

    upgraded = open_database(old_db)
    try:
        assert int(upgraded.execute("PRAGMA user_version").fetchone()[0]) == 56
        assert upgraded.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert upgraded.execute("PRAGMA foreign_key_check").fetchall() == []
        row = upgraded.execute("SELECT proposal_id, accept_batch_id, origin FROM ledger_change WHERE id = 1").fetchone()
        assert row["proposal_id"] is None
        assert row["accept_batch_id"] is None
        assert row["origin"] == "proposal"
    finally:
        upgraded.close()


def test_accept_bundle_sets_proposal_id_and_bundle_group(tmp_path: Path) -> None:
    """Nhận gói update_state_bundle qua luồng thật gắn proposal_id và xếp vào change_group='bundle'."""
    db_path = tmp_path / "bundle_8b7.db"
    cfg_path = tmp_path / "bundle_config.toml"
    save_config(
        {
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
                    "api_key": "mock-api-key",
                }
            ],
            "model": [
                {
                    "name": "model-chinh",
                    "provider": "mock",
                    "max_output_tokens": 16000,
                }
            ],
        },
        cfg_path,
    )
    app = create_app(database_path=db_path, config_path=cfg_path)

    def _make_transport(replies_by_role: dict[str, list[str]]) -> tuple[httpx.MockTransport, list[str]]:
        queues = {k: list(v) for k, v in replies_by_role.items()}
        called_roles: list[str] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            messages = body.get("messages") or []
            sys_txt = str(messages[0].get("content") or "") if messages else ""
            if "người giữ sổ" in sys_txt:
                role = "update_state"
            elif "người ghi biên niên" in sys_txt:
                role = "summarize"
            elif (
                "làm cho nó thành bản cuối" in sys_txt
                or "danh sách miếng vá" in sys_txt
                or "chỉ sửa những chỗ" in sys_txt
            ):
                role = "refine"
            else:
                role = "draft"
            called_roles.append(role)
            q = queues.get(role, [])
            if not q:
                raise AssertionError(f"Không mong đợi gọi AI cho vai '{role}'.")
            return httpx.Response(
                200,
                json={
                    "id": "mock-resp",
                    "model": body.get("model", "model-chinh"),
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": q.pop(0)},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
                },
            )

        return httpx.MockTransport(_handler), called_roles

    base_sentences = [
        "Lan đặt chiếc ấm sứ lên mặt bàn gỗ bên cửa sổ rồi nhìn ra con ngõ nhỏ.",
        "Minh bước vào hiên nhà, đặt túi vải xuống ghế tre và khẽ gật đầu chào.",
        "Lan rót hai chén trà nóng, hơi nước bốc lên làm mờ mép kính bàn.",
        'Minh nói: "Sáng mai ta cần mang sổ sách qua bến đò trả ông chủ tiệm."',
        'Lan đáp: "Hạn cuối là trưa thứ năm, trễ hơn sẽ mất phần tiền đặt cọc."',
    ]
    draft_text = "\n\n".join(" ".join(base_sentences) for _ in range(12))

    with TestClient(app) as client:
        assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
        book = client.post("/api/books", json={"title": "Sách thử gói"}).json()
        lan = client.post(f"/api/books/{book['id']}/characters", json={"name": "Lan", "tier": "main"}).json()
        minh = client.post(f"/api/books/{book['id']}/characters", json={"name": "Minh", "tier": "support"}).json()
        ch1 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
        client.post(f"/api/chapters/{ch1['id']}/chapter_versions", json={"content": draft_text})

        # 1) Trượt chốt sửa văn -> quality_debt = 1
        t_fail, _ = _make_transport({"refine": ["Quá ngắn.", "Vẫn quá ngắn."]})
        app.state.ai_transport = t_fail
        r_fail = client.post(f"/api/chapters/{ch1['id']}/refine")
        assert r_fail.status_code == 200
        assert r_fail.json()["refined"] is False

        # 2) Chạy summarize -> update_state tạo đúng 1 proposal update_state_bundle
        sum_payload = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Nhà Lan",
                    "time_of_day": "morning",
                    "time_expr": {
                        "text": "",
                        "anchor": "previous_chapter",
                        "offset_days": 0,
                        "certainty": "unknown",
                    },
                    "present": [
                        {"character": f"C-{lan['id']}", "mode": "active"},
                        {"character": f"C-{minh['id']}", "mode": "active"},
                    ],
                    "summary": "Lan và Minh bàn chuyện trả sổ sách trước hạn.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Lan hẹn Minh mang sổ sách qua bến đò trước trưa thứ năm.",
                    "participants": [f"C-{lan['id']}", f"C-{minh['id']}"],
                    "hidden_witnesses": [],
                    "kind": "talk",
                    "quote": "Hạn cuối là trưa thứ năm, trễ hơn sẽ mất phần tiền đặt cọc.",
                }
            ],
            "chapter_summary": (
                "Lan đón Minh trong gian nhà gỗ bên cửa sổ, rót trà nóng rồi cả hai bàn "
                "chuyện mang sổ sách qua bến đò trước hạn chót trưa thứ năm để giữ tiền cọc. "
                * 4
            ).strip(),
            "one_line": "Lan và Minh hẹn mang sổ sách qua bến đò trước trưa thứ năm.",
            "new_names": [],
            "ends_at": {"location": "Nhà Lan", "hanging": "Cả hai chuẩn bị rời nhà."},
            "speakers": [],
            "character_traces": [],
            "hard_facts": [],
        }
        us_payload = {
            "review": "Kiểm tra thay đổi của chương.",
            "state_changes": [
                {
                    "subject": f"C-{lan['id']}",
                    "attr_key": "location",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Nhà Lan bên ngõ nhỏ",
                    "when": "now",
                    "event_ref": 0,
                    "quote": "Lan đặt chiếc ấm sứ lên mặt bàn gỗ bên cửa sổ rồi nhìn ra con ngõ nhỏ.",
                }
            ],
            "relation_changes": [],
            "bond_proposals": [],
            "goal_changes": [],
            "knowledge": [],
            "thread_updates": [],
            "debt_updates": [],
            "new_debts": [],
            "address_used": [],
            "core_change_proposals": [],
        }
        t_save, calls_save = _make_transport(
            {
                "summarize": [json.dumps(sum_payload, ensure_ascii=False)],
                "update_state": [json.dumps(us_payload, ensure_ascii=False)],
            }
        )
        app.state.ai_transport = t_save
        res_sum = client.post(f"/api/chapters/{ch1['id']}/summarize")
        assert res_sum.status_code == 200, res_sum.text
        assert calls_save == ["summarize", "update_state"]
        assert res_sum.json()["update_state"]["pending_bundle"] is True

        props_res = client.get(f"/api/chapters/{ch1['id']}/proposals")
        assert props_res.status_code == 200
        props = props_res.json()
        assert len(props) == 1
        assert props[0]["kind"] == "update_state_bundle"
        bundle_pid = props[0]["id"]

        conn = open_database(db_path)
        try:
            before_ids = {int(r[0]) for r in conn.execute("SELECT id FROM ledger_change").fetchall()}
            assert before_ids == set()
        finally:
            conn.close()

        # 3) Nhận gói (không gọi AI)
        t_no_ai, calls_no_ai = _make_transport({})
        app.state.ai_transport = t_no_ai
        acc_res = client.post(f"/api/proposals/{bundle_pid}/accept", json={})
        assert acc_res.status_code == 200, acc_res.text
        assert calls_no_ai == []

        # (a) Mọi dòng ledger_change mới mang proposal_id của gói và accept_batch_id rỗng
        conn = open_database(db_path)
        try:
            new_rows = conn.execute(
                "SELECT id, proposal_id, accept_batch_id FROM ledger_change ORDER BY id ASC"
            ).fetchall()
            new_ids = {int(r["id"]) for r in new_rows if int(r["id"]) not in before_ids}
            assert len(new_ids) >= 1
            for r in new_rows:
                assert r["proposal_id"] == bundle_pid, f"Dòng sổ {r['id']} thiếu proposal_id của gói"
                assert r["accept_batch_id"] is None
        finally:
            conn.close()

        # (b) GET /api/chapters/{id}/ledger_changes trả các dòng ấy với change_group = 'bundle'
        lc_res = client.get(f"/api/chapters/{ch1['id']}/ledger_changes")
        assert lc_res.status_code == 200, lc_res.text
        lc_rows = lc_res.json()
        lc_new = [r for r in lc_rows if r["id"] in new_ids]
        assert len(lc_new) == len(new_ids)
        for r in lc_new:
            assert r["change_group"] == "bundle"
            assert r["proposal_id"] == bundle_pid
            assert r["accept_batch_id"] is None
