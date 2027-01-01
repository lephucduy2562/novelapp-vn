"""Kiểm thử GD6-NV05b: migration 020, lịch sử gọn theo chương, proposal CRUD/API và giao diện Chờ duyệt."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    VALID_PROPOSAL_KINDS,
    accept_proposal,
    address_terms_at,
    change_address_term,
    create_address_term,
    create_character,
    create_character_core_version,
    create_story_event,
    dismiss_proposal,
    get_latest_chapter_id,
    list_character_core_versions,
    list_characters,
    list_ledger_changes,
    list_proposals,
    update_character,
)
from app.world.character import undo_character_core

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _insert_proposal_row(
    conn: sqlite3.Connection,
    *,
    book_id: int,
    chapter_version_id: int,
    kind: str,
    character_id: int,
    payload: dict[str, Any],
    status: str = "pending",
    created_at: str = "2026-11-16T00:00:00Z",
) -> int:
    cur = conn.execute(
        "INSERT INTO proposal ("
        "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            book_id,
            chapter_version_id,
            kind,
            character_id,
            json.dumps(payload, ensure_ascii=False),
            status,
            created_at,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


# ---------------------------------------------------------------------------
# (a) Migration 020 trên DB v19 có dữ liệu ledger_change
# ---------------------------------------------------------------------------


def test_p8_a_migration_020_preserves_ledger_and_enforces_checks(tmp_path: Path) -> None:
    """(a) DB user_version=19 có ledger_change mở lên 20 giữ nguyên dữ liệu; ledger_change nhận address_term; CHECK chặn proposal sai."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    migs_v19 = tmp_path / "migs_v19"
    migs_v19.mkdir()
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 19:
            (migs_v19 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v19.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v19) == 19

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v19', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_ch = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương 1', 0)",
        (book["id"],),
    )
    ch = {"id": int(cur_ch.lastrowid)}
    raw.commit()
    ver = save_chapter_content(raw, ch["id"], "Nội dung v19.")
    cur_char = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Ngọc', '[]', '', 'standard', '', 0, 'main', '{}')",
        (book["id"],),
    )
    char = {"id": int(cur_char.lastrowid)}
    cur_char2 = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Minh', '[]', '', 'standard', '', 0, 'support', '{}')",
        (book["id"],),
    )
    char2 = {"id": int(cur_char2.lastrowid)}
    raw.execute(
        "INSERT INTO address_term ("
        "book_id, speaker_character_id, listener_character_id, "
        "self_term, listener_term, situation, valid_from_day, valid_to_day, "
        "from_chapter_number, to_chapter_number, change_reason, source, "
        "self_term_variants, listener_term_variants, usage_note"
        ") VALUES (?, ?, ?, 'em', 'anh', 'default', 2, NULL, 1, NULL, 'ban đầu', 'manual', '[\"bé\"]', '[\"huynh\"]', 'thân mật')",
        (book["id"], char["id"], char2["id"]),
    )
    raw.execute(
        "INSERT INTO ledger_change ("
        "chapter_version_id, target_table, target_id, action, before_json, after_json, undone, created_at"
        ") VALUES (?, 'state_row', 7, 'insert', NULL, '{\"value\":\"Ở trọ\"}', 0, '2026-11-16T00:00:00Z')",
        (ver["id"],),
    )
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 56
        lc_rows = list_ledger_changes(conn, chapter_version_id=ver["id"])
        assert len(lc_rows) == 1
        assert lc_rows[0]["target_table"] == "state_row"
        assert lc_rows[0]["target_id"] == 7

        at_rows = address_terms_at(conn, book["id"], story_day=2)
        assert len(at_rows) == 1
        assert at_rows[0]["self_term"] == "em"
        assert at_rows[0]["listener_term"] == "anh"
        assert at_rows[0]["self_term_variants"] == ["bé"]
        assert at_rows[0]["listener_term_variants"] == ["huynh"]
        assert at_rows[0]["usage_note"] == "thân mật"

        # Ghi ledger_change target_table='address_term' thành công sau nâng cấp
        conn.execute(
            "INSERT INTO ledger_change ("
            "chapter_version_id, target_table, target_id, action, before_json, after_json, undone, created_at"
            ") VALUES (?, 'address_term', 1, 'insert', NULL, '{}', 0, '2026-11-16T00:00:01Z')",
            (ver["id"],),
        )
        conn.commit()
        assert len(list_ledger_changes(conn, chapter_version_id=ver["id"])) == 2

        # proposal.kind và proposal.status lạ bị CHECK chặn
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
                "VALUES (?, ?, 'bad_kind', ?, '{}', 'pending', '2026-11-16T00:00:00Z')",
                (book["id"], ver["id"], char["id"]),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
                "VALUES (?, ?, 'core_change', ?, '{}', 'bad_status', '2026-11-16T00:00:00Z')",
                (book["id"], ver["id"], char["id"]),
            )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (b)-(f) Lịch sử gọn theo chương, undo_character_core, change_address_term, confirmed=0
# ---------------------------------------------------------------------------


def test_p8_b_core_version_history_trimmed_per_chapter_and_null_group(tmp_path: Path) -> None:
    """(b) Cùng chương lưu 3 lần giữ 2 bản mới nhất của chương đó; chương khác giữ đủ; sách chưa có chương giữ tối đa 2."""
    conn = open_database(tmp_path / "trim_chap.db")
    try:
        book = create_book(conn, "Sách lịch sử chương")
        book_id = book["id"]
        assert get_latest_chapter_id(conn, book_id) is None

        # Sách chưa có chương: lưu 3 lần -> chỉ giữ 2 bản (chapter_id IS NULL)
        char_no_chap = create_character(
            conn, book_id, {"name": "An", "tier": "main", "core_json": {"identity": "Không chương 1"}}
        )
        update_character(conn, char_no_chap["id"], {"core_json": {"identity": "Không chương 2"}})
        update_character(conn, char_no_chap["id"], {"core_json": {"identity": "Không chương 3"}})
        vers_null = list_character_core_versions(conn, char_no_chap["id"], field="identity")
        assert [v["value"] for v in vers_null] == ["Không chương 2", "Không chương 3"]
        assert all(v["chapter_id"] is None for v in vers_null)

        # Chương 1: lưu 2 lần
        ch1 = create_chapter(conn, book_id, "Chương 1")
        assert get_latest_chapter_id(conn, book_id) == ch1["id"]
        char = create_character(
            conn, book_id, {"name": "Ngọc", "tier": "main", "core_json": {"identity": "C1 bản 1"}}
        )
        update_character(conn, char["id"], {"core_json": {"identity": "C1 bản 2"}})
        assert len(list_character_core_versions(conn, char["id"], field="identity")) == 2

        # Chương 2: lưu 3 lần -> chương 2 giữ 2 bản mới nhất, chương 1 vẫn nguyên 2 bản -> tổng 4 bản
        ch2 = create_chapter(conn, book_id, "Chương 2")
        assert get_latest_chapter_id(conn, book_id) == ch2["id"]
        update_character(conn, char["id"], {"core_json": {"identity": "C2 bản 1"}})
        update_character(conn, char["id"], {"core_json": {"identity": "C2 bản 2"}})
        update_character(conn, char["id"], {"core_json": {"identity": "C2 bản 3"}})

        all_vers = list_character_core_versions(conn, char["id"], field="identity")
        c1_vers = [v for v in all_vers if v["chapter_id"] == ch1["id"]]
        c2_vers = [v for v in all_vers if v["chapter_id"] == ch2["id"]]
        assert [v["value"] for v in c1_vers] == ["C1 bản 1", "C1 bản 2"]
        assert [v["value"] for v in c2_vers] == ["C2 bản 2", "C2 bản 3"]

        # Chương 2 đánh dấu deleted=1 -> get_latest_chapter_id quay về chương 1
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch2["id"],))
        conn.commit()
        assert get_latest_chapter_id(conn, book_id) == ch1["id"]
    finally:
        conn.close()


def test_p8_c_undo_character_core_scoped_to_latest_chapter(tmp_path: Path) -> None:
    """(c) undo_character_core tìm lần lưu trong chương hiện tại; sang chương mới chưa lưu báo lỗi và giữ nguyên bản cũ."""
    conn = open_database(tmp_path / "undo_chap.db")
    try:
        book_id = create_book(conn, "Sách hoàn tác thẻ")["id"]
        ch1 = create_chapter(conn, book_id, "Chương 1")
        char = create_character(
            conn, book_id, {"name": "Minh", "tier": "main", "core_json": {"identity": "Bản đầu"}}
        )
        update_character(conn, char["id"], {"core_json": {"identity": "Bản hai"}})

        # Cùng chương 1: hoàn tác về Bản đầu
        undone = undo_character_core(conn, char["id"])
        assert undone["core_json"]["identity"] == "Bản đầu"

        # Thêm chương 2 (chưa có lần lưu nào ở chương 2, kể cả khi story_day giống nhau) -> từ chối
        ch2 = create_chapter(conn, book_id, "Chương 2")
        before_vers = list_character_core_versions(conn, char["id"], field="identity")
        with pytest.raises(ValueError, match="Không còn bản trước để trả về."):
            undo_character_core(conn, char["id"])
        assert list_character_core_versions(conn, char["id"], field="identity") == before_vers

        # Lưu ở chương 2 -> hoàn tác được ở chương 2
        update_character(conn, char["id"], {"core_json": {"identity": "Bản chương 2"}})
        undone_ch2 = undo_character_core(conn, char["id"])
        assert undone_ch2["core_json"]["identity"] == "Bản đầu"
        c2_vers = [
            v
            for v in list_character_core_versions(conn, char["id"], field="identity")
            if v["chapter_id"] == ch2["id"]
        ]
        assert len(c2_vers) == 2
        assert ch1["id"] != ch2["id"]
    finally:
        conn.close()


def test_p8_e_change_address_term_same_day_allowed_and_earlier_rejected(tmp_path: Path) -> None:
    """(e) change_address_term cùng ngày bắt đầu hàng cũ -> được, address_terms_at trả hàng mới; nhỏ hơn -> lỗi."""
    conn = open_database(tmp_path / "addr_same_day.db")
    try:
        book_id = create_book(conn, "Sách xưng hô cùng ngày")["id"]
        c1 = create_character(conn, book_id, {"name": "Ngọc"})["id"]
        c2 = create_character(conn, book_id, {"name": "Minh"})["id"]

        old_row = create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": c1,
                "listener_character_id": c2,
                "self_term": "tôi",
                "listener_term": "cậu",
                "valid_from_day": 5,
            },
        )
        with pytest.raises(
            ValueError,
            match="Ngày đổi không được trước ngày bắt đầu của xưng hô cũ.",
        ):
            change_address_term(
                conn,
                old_row["id"],
                {
                    "valid_from_day": 4,
                    "self_term": "em",
                    "listener_term": "anh",
                    "change_reason": "quá sớm",
                },
            )

        new_row = change_address_term(
            conn,
            old_row["id"],
            {
                "valid_from_day": 5,
                "self_term": "em",
                "listener_term": "anh",
                "change_reason": "thay đổi ngay ngày 5",
            },
        )
        at_day5 = address_terms_at(conn, book_id, story_day=5)
        assert [r["id"] for r in at_day5] == [new_row["id"]]
        assert at_day5[0]["self_term"] == "em"
        assert at_day5[0]["listener_term"] == "anh"
    finally:
        conn.close()


def test_p8_f_create_character_core_version_rejects_confirmed_zero(tmp_path: Path) -> None:
    """(f) create_character_core_version mặc định confirmed=1, truyền confirmed=0 -> ValueError."""
    conn = open_database(tmp_path / "confirmed_zero.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        cid = create_character(conn, book_id, {"name": "Lan"})["id"]
        created = create_character_core_version(
            conn, cid, {"field": "identity", "value": "Bán hoa"}
        )
        assert created["confirmed"] == 1
        with pytest.raises(ValueError):
            create_character_core_version(
                conn, cid, {"field": "identity", "value": "Đề xuất", "confirmed": 0}
            )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (l)-(n) accept_proposal, dismiss_proposal, API proposals
# ---------------------------------------------------------------------------


def test_p8_l_m_accept_and_dismiss_proposal_all_kinds_and_rollback(tmp_path: Path) -> None:
    """(l) & (m) accept_proposal cho 3 loại + kiểm lỗi, rollback, không ghi ledger_change; dismiss_proposal."""
    conn = open_database(tmp_path / "proposals_crud.db")
    try:
        book_id = create_book(conn, "Sách duyệt")["id"]
        ngoc = create_character(
            conn,
            book_id,
            {"name": "Ngọc", "tier": "support", "core_json": {"identity": "Thợ may"}},
        )
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "main"})
        extra_c = create_character(conn, book_id, {"name": "Khách", "tier": "extra"})

        ch1 = create_chapter(conn, book_id, "Chương 1")
        update_chapter_story_days(conn, ch1["id"], 2, 3)
        ver1 = save_chapter_content(conn, ch1["id"], "Lời thoại chương 1.")
        ev1 = create_story_event(
            conn,
            book_id,
            {"content": "Ngọc nhận tiệm mới", "chapter_id": ch1["id"], "day_certainty": "unknown"},
        )

        ch2 = create_chapter(conn, book_id, "Chương 2")
        update_chapter_story_days(conn, ch2["id"], 4, 6)
        ver2 = save_chapter_content(conn, ch2["id"], "Lời thoại chương 2.")

        at_open = create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": ngoc["id"],
                "listener_character_id": minh["id"],
                "self_term": "tôi",
                "listener_term": "anh",
                "valid_from_day": 1,
            },
        )

        # 1. core_change (từ ch1) -> dùng chữ tác giả gửi, ghi ledger_change origin=proposal
        p_core = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver1["id"],
            kind="core_change",
            character_id=ngoc["id"],
            payload={
                "field": "identity",
                "from": "Thợ may",
                "to": "Chủ tiệm may",
                "change_reason": "Mở tiệm riêng",
                "evidence_story_event_ids": [ev1["id"]],
            },
        )
        # Sai kiểu giá trị -> ValueError, status vẫn pending và core_json không đổi
        p_extra_over = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver1["id"],
            kind="core_change",
            character_id=extra_c["id"],
            payload={
                "field": "snapshot",
                "from": "",
                "to": "Ngắn",
                "change_reason": "Thử",
                "evidence_story_event_ids": [],
            },
        )
        with pytest.raises(ValueError):
            accept_proposal(conn, p_extra_over, {"value": 123})
        still_pending = [p for p in list_proposals(conn, ch1["id"]) if p["id"] == p_extra_over][0]
        assert still_pending["status"] == "pending"
        extra_row = [c for c in list_characters(conn, book_id) if c["id"] == extra_c["id"]][0]
        assert extra_row["core_json"] == {}

        # Nhận đề xuất lõi vượt trần extra (400) -> accepted, core_json lưu đủ giá trị mới
        acc_extra_over = accept_proposal(conn, p_extra_over, {"value": "x" * 401})
        assert acc_extra_over["status"] == "accepted"
        extra_after = [c for c in list_characters(conn, book_id) if c["id"] == extra_c["id"]][0]
        assert extra_after["core_json"]["snapshot"] == "x" * 401

        acc_core = accept_proposal(conn, p_core, {"value": "Chủ tiệm may phố Đông"})
        assert acc_core["status"] == "accepted"
        core_vers = list_character_core_versions(conn, ngoc["id"], field="identity")
        latest_ver = core_vers[-1]
        assert latest_ver["value"] == "Chủ tiệm may phố Đông"
        assert latest_ver["source"] == "ai_suggested"
        assert latest_ver["confirmed"] == 1
        assert latest_ver["chapter_id"] == ch1["id"]
        assert latest_ver["valid_from_day"] == 3
        assert latest_ver["change_reason"] == "Mở tiệm riêng"
        assert latest_ver["evidence_story_event_ids"] == [ev1["id"]]
        lcs_v1 = list_ledger_changes(conn, chapter_version_id=ver1["id"])
        assert len(lcs_v1) == 4
        assert all(lc["origin"] == "proposal" for lc in lcs_v1)

        # Nhận lần 2 và bỏ mục đã nhận -> ValueError
        with pytest.raises(ValueError, match="Mục này đã được xử lý."):
            accept_proposal(conn, p_core, {"value": "Sửa lại"})
        with pytest.raises(ValueError, match="Mục này đã được xử lý."):
            dismiss_proposal(conn, p_core)

        # 2. address_change: đóng hàng cũ mở hàng mới manual; hàng đã đóng trước -> ValueError
        p_addr = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver2["id"],
            kind="address_change",
            character_id=ngoc["id"],
            payload={
                "address_term_id": at_open["id"],
                "listener_character_id": minh["id"],
                "self_term": "em",
                "listener_term": "anh",
                "change_reason": "Thân thiết hơn",
                "quote": "Anh đợi em chút.",
            },
        )
        p_addr_stale = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver2["id"],
            kind="address_change",
            character_id=ngoc["id"],
            payload={
                "address_term_id": at_open["id"],
                "listener_character_id": minh["id"],
                "self_term": "mình",
                "listener_term": "cậu",
                "change_reason": "Lý do khác",
                "quote": "Cậu ở lại nhé.",
            },
        )
        acc_addr = accept_proposal(
            conn,
            p_addr,
            {"self_term": "em", "listener_term": "anh", "change_reason": "Tác giả chỉnh lý do"},
        )
        assert acc_addr["status"] == "accepted"
        at_day4 = address_terms_at(conn, book_id, story_day=4)
        assert len(at_day4) == 1
        assert at_day4[0]["source"] == "manual"
        assert at_day4[0]["self_term"] == "em"
        assert at_day4[0]["from_chapter_number"] == 2
        assert at_day4[0]["valid_from_day"] == 4

        with pytest.raises(
            ValueError,
            match="Xưng hô của cặp này đã đổi, không nhận được mục này.",
        ):
            accept_proposal(
                conn,
                p_addr_stale,
                {"self_term": "mình", "listener_term": "cậu", "change_reason": "Không được"},
            )

        # 4. dismiss_proposal & kind 'tier_upgrade' bị CHECK chặn
        dis_res = dismiss_proposal(conn, p_addr_stale)
        assert dis_res["status"] == "dismissed"
        with pytest.raises(sqlite3.IntegrityError):
            _insert_proposal_row(
                conn,
                book_id=book_id,
                chapter_version_id=ver2["id"],
                kind="tier_upgrade",
                character_id=extra_c["id"],
                payload={},
            )
    finally:
        conn.close()


def test_p8_n_o_proposal_api_endpoints_and_findings_js_static(tmp_path: Path) -> None:
    """(n) & (o) Ba đường API proposal (401/200/400/404) và kiểm tĩnh thẻ Chờ duyệt ở findings.js."""
    db_path = tmp_path / "api_prop.db"
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app)

    # Chưa đăng nhập -> 401
    assert client.get("/api/chapters/1/proposals").status_code == 401
    assert client.post("/api/proposals/1/accept", json={"value": "x"}).status_code == 401
    assert client.post("/api/proposals/1/dismiss").status_code == 401

    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204

    book = client.post("/api/books", json={"title": "Sách API Chờ duyệt"}).json()
    ngoc = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Ngọc", "tier": "main", "core_json": {"identity": "Thợ rèn"}},
    ).json()
    chap = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
    ver = client.post(
        f"/api/chapters/{chap['id']}/chapter_versions",
        json={"content": "Ngọc nhóm lò rèn."},
    ).json()

    conn = open_database(db_path)
    try:
        p1 = _insert_proposal_row(
            conn,
            book_id=book["id"],
            chapter_version_id=ver["id"],
            kind="core_change",
            character_id=ngoc["id"],
            payload={
                "field": "identity",
                "from": "Thợ rèn",
                "to": "Thợ rèn bậc thầy",
                "change_reason": "Rèn thành công thanh kiếm",
                "evidence_story_event_ids": [],
            },
        )
        p2 = _insert_proposal_row(
            conn,
            book_id=book["id"],
            chapter_version_id=ver["id"],
            kind="core_change",
            character_id=ngoc["id"],
            payload={
                "field": "inner_nature",
                "from": "",
                "to": "Kiểm tra búa trước khi ngủ",
                "change_reason": "Cẩn thận",
                "evidence_story_event_ids": [],
            },
        )
    finally:
        conn.close()

    # 404 khi không tồn tại
    assert client.get("/api/chapters/99999/proposals").status_code == 404
    assert client.post("/api/proposals/99999/accept", json={"value": "x"}).status_code == 404
    assert client.post("/api/proposals/99999/dismiss").status_code == 404

    # 200 GET list
    r_list = client.get(f"/api/chapters/{chap['id']}/proposals")
    assert r_list.status_code == 200
    items = r_list.json()
    assert [x["id"] for x in items] == [p1, p2]
    assert items[0]["character_name"] == "Ngọc"
    assert items[0]["current"] == {"value": "Thợ rèn"}
    assert items[1]["current"] == {"value": ""}

    # 400 khi lỗi dữ liệu (value không phải chuỗi cho core_change)
    r_bad = client.post(
        f"/api/proposals/{p2}/accept",
        json={"value": 123},
    )
    assert r_bad.status_code == 400

    # 200 accept & dismiss -> pending xếp trước accepted/dismissed khi liệt kê
    r_dis = client.post(f"/api/proposals/{p1}/dismiss")
    assert r_dis.status_code == 200
    assert r_dis.json()["status"] == "dismissed"

    r_after_dis = client.get(f"/api/chapters/{chap['id']}/proposals").json()
    assert [x["id"] for x in r_after_dis] == [p2, p1]

    r_acc = client.post(
        f"/api/proposals/{p2}/accept",
        json={"value": "Thận trọng hơn"},
    )
    assert r_acc.status_code == 200
    assert r_acc.json()["status"] == "accepted"

    # Nhận lại mục đã nhận -> 400
    assert (
        client.post(f"/api/proposals/{p1}/accept", json={"value": "Sửa"}).status_code == 400
    )

    # (o) Kiểm tĩnh web/js/findings.js
    findings_js = (_REPO_ROOT / "web" / "js" / "findings.js").read_text(encoding="utf-8")
    for forbidden in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        ".style.",
        "Sắp có: đề xuất đổi thẻ nhân vật",
        "tier_upgrade",
        "Nâng hạng",
        "Đổi quy tắc ứng xử",
        "choice_rule",
    ):
        assert forbidden not in findings_js
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", findings_js)
    ui_text_js = (_REPO_ROOT / "web" / "js" / "ui_text.js").read_text(encoding="utf-8")
    combined_findings = findings_js + "\n" + ui_text_js
    for expected in (
        "Không còn mục nào chờ duyệt ở chương {n}.",
        "Nhận",
        "Bỏ qua",
        "Đã nhận",
        "Đã bỏ qua",
        "Đang có",
        "Sau khi nhận",
        "Vì sao:",
        "Sửa hồ sơ",
        "Đổi xưng hô",
        "Xưng hô cặp mới",
        "Xưng hô",
        "/api/chapters/${state.chapterId}/proposals",
        "/api/proposals/${item.id}/${action}",
    ):
        assert expected in combined_findings, f"Thiếu chuỗi {expected!r}"
    for removed_text in (
        "Chưa gắn quy tắc nào",
        "Quy tắc cần sửa",
        "Thêm quy tắc mới",
    ):
        assert removed_text not in findings_js


def test_p6_a_migration_021_from_v20_proposal_address_new(tmp_path: Path) -> None:
    """P6.a: DB user_version=20 có proposal (core_change, address_change) lên 21 giữ đủ dữ liệu; nhận address_new, chặn tier_upgrade."""
    assert VALID_PROPOSAL_KINDS == frozenset(
        {
            "core_change",
            "address_change",
            "address_new",
            "character_new",
            "debt_drop",
            "thread_close",
            "bond_new",
            "core_draft",
            "update_state_bundle",
        }
    )
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    migs_v20 = tmp_path / "migs_v20"
    migs_v20.mkdir()
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 20:
            (migs_v20 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v20.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v20) == 20

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v20', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_ch = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương 1', 0)",
        (book["id"],),
    )
    ch = {"id": int(cur_ch.lastrowid)}
    raw.commit()
    ver = save_chapter_content(raw, ch["id"], "Nội dung v20.")
    cur_c1 = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Ngọc', '[]', '', 'standard', '', 0, 'main', '{}')",
        (book["id"],),
    )
    c1 = {"id": int(cur_c1.lastrowid)}
    cur_c2 = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Minh', '[]', '', 'standard', '', 0, 'support', '{}')",
        (book["id"],),
    )
    c2 = {"id": int(cur_c2.lastrowid)}
    p_core = _insert_proposal_row(
        raw,
        book_id=book["id"],
        chapter_version_id=ver["id"],
        kind="core_change",
        character_id=c1["id"],
        payload={"field": "identity", "from": "", "to": "Thợ rèn", "change_reason": "Rèn", "evidence_story_event_ids": []},
    )
    p_addr = _insert_proposal_row(
        raw,
        book_id=book["id"],
        chapter_version_id=ver["id"],
        kind="address_change",
        character_id=c1["id"],
        payload={"address_term_id": 1, "listener_character_id": c2["id"], "self_term": "em", "listener_term": "anh", "change_reason": "Đổi", "quote": "Anh ơi"},
    )
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 56
        idx_row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_proposal_chapter_version_id'"
        ).fetchone()
        assert idx_row is not None

        props = list_proposals(conn, ch["id"])
        assert [(p["id"], p["kind"]) for p in props] == [
            (p_core, "core_change"),
            (p_addr, "address_change"),
        ]

        # Ghi kind='address_new' thành công
        p_new = _insert_proposal_row(
            conn,
            book_id=book["id"],
            chapter_version_id=ver["id"],
            kind="address_new",
            character_id=c1["id"],
            payload={"listener_character_id": c2["id"], "self_term": "em", "listener_term": "anh", "quote": "Anh ơi"},
        )
        assert p_new > 0

        # Ghi kind='tier_upgrade' bị CHECK chặn
        with pytest.raises(sqlite3.IntegrityError):
            _insert_proposal_row(
                conn,
                book_id=book["id"],
                chapter_version_id=ver["id"],
                kind="tier_upgrade",
                character_id=c1["id"],
                payload={},
            )
    finally:
        conn.close()


def test_p6_f_accept_address_new_rules_and_errors(tmp_path: Path) -> None:
    """P6.f: Nhận address_new tạo hàng manual/default theo chữ tác giả, đúng ngày/chương, không ledger_change; kiểm lỗi trùng/rỗng/nhận lần 2/khóa lạ."""
    conn = open_database(tmp_path / "accept_addr_new.db")
    try:
        book_id = create_book(conn, "Sách cặp mới")["id"]
        ngoc = create_character(conn, book_id, {"name": "Ngọc", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "support"})

        ch1 = create_chapter(conn, book_id, "Chương 1")
        update_chapter_story_days(conn, ch1["id"], 4, 5)
        ver1 = save_chapter_content(conn, ch1["id"], "Lời thoại chương 1.")

        ch2 = create_chapter(conn, book_id, "Chương 2")
        ver2 = save_chapter_content(conn, ch2["id"], "Lời thoại chương 2.")

        p_ok = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver1["id"],
            kind="address_new",
            character_id=ngoc["id"],
            payload={
                "listener_character_id": minh["id"],
                "self_term": "em",
                "listener_term": "anh",
                "quote": "Anh đi đâu?",
            },
        )

        # Khóa lạ -> ValueError, mục vẫn pending
        with pytest.raises(ValueError):
            accept_proposal(
                conn,
                p_ok,
                {"self_term": "tớ", "listener_term": "cậu", "change_reason": "Không cho"},
            )
        # self_term rỗng -> ValueError
        with pytest.raises(ValueError, match="Tự xưng"):
            accept_proposal(conn, p_ok, {"self_term": "   ", "listener_term": "cậu"})
        # Quá 30 ký tự -> ValueError
        with pytest.raises(ValueError, match="30 ký tự"):
            accept_proposal(conn, p_ok, {"self_term": "a" * 31, "listener_term": "cậu"})
        assert [p["status"] for p in list_proposals(conn, ch1["id"])] == ["pending"]

        # Nhận hợp lệ với chữ tác giả sửa
        accepted = accept_proposal(
            conn, p_ok, {"self_term": "tớ", "listener_term": "cậu"}
        )
        assert accepted["status"] == "accepted"
        assert accepted["current"] is None
        lcs_addr = list_ledger_changes(conn, chapter_version_id=ver1["id"])
        assert len(lcs_addr) == 1
        assert lcs_addr[0]["target_table"] == "address_term"
        assert lcs_addr[0]["action"] == "insert"
        assert lcs_addr[0]["origin"] == "proposal"

        terms = address_terms_at(conn, book_id, story_day=4)
        assert len(terms) == 1
        assert terms[0]["speaker_character_id"] == ngoc["id"]
        assert terms[0]["listener_character_id"] == minh["id"]
        assert terms[0]["self_term"] == "tớ"
        assert terms[0]["listener_term"] == "cậu"
        assert "situation" not in terms[0]
        assert terms[0]["source"] == "manual"
        assert terms[0]["change_reason"] == ""
        assert terms[0]["valid_from_day"] == 4
        assert terms[0]["from_chapter_number"] == ch1["number"]

        # Nhận lần hai -> ValueError
        with pytest.raises(ValueError, match="Mục này đã được xử lý."):
            accept_proposal(conn, p_ok, {"self_term": "em", "listener_term": "anh"})

        # Chương không có story_day_start -> valid_from_day là None
        p_no_day = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver2["id"],
            kind="address_new",
            character_id=ngoc["id"],
            payload={
                "listener_character_id": lan["id"],
                "self_term": "chị",
                "listener_term": "em",
                "quote": "Em lại đây.",
            },
        )
        accept_proposal(conn, p_no_day, {"self_term": "mình", "listener_term": "em"})
        lan_term = [
            r
            for r in address_terms_at(conn, book_id, story_day=None)
            if r["listener_character_id"] == lan["id"]
        ][0]
        assert lan_term["valid_from_day"] is None
        assert lan_term["from_chapter_number"] == ch2["number"]

        # Đã có hàng default trùng khoảng -> ValueError, mục vẫn pending
        p_overlap = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver1["id"],
            kind="address_new",
            character_id=ngoc["id"],
            payload={
                "listener_character_id": minh["id"],
                "self_term": "tôi",
                "listener_term": "ông",
                "quote": "Ông đi đâu?",
            },
        )
        with pytest.raises(
            ValueError,
            match="Ở thời điểm này trong truyện, chiều này đã có cách xưng hô",
        ):
            accept_proposal(conn, p_overlap, {"self_term": "tôi", "listener_term": "ông"})
        still = [p for p in list_proposals(conn, ch1["id"]) if p["id"] == p_overlap][0]
        assert still["status"] == "pending"
    finally:
        conn.close()


def test_p6_g_list_proposals_listener_name_and_current(tmp_path: Path) -> None:
    """P6.g: list_proposals trả listener_name cho address_change/address_new (NFC), None cho loại khác hoặc mất nhân vật; current của address_new là None."""
    conn = open_database(tmp_path / "list_prop_names.db")
    try:
        book_id = create_book(conn, "Sách listener_name")["id"]
        ngoc = create_character(conn, book_id, {"name": "Ngọc", "tier": "main"})
        nfd_minh = "Mi" + "nh"
        minh_nfd_name = "Ho\u0300a"  # NFD của "Hòa"
        hoa = create_character(conn, book_id, {"name": minh_nfd_name, "tier": "support"})
        del nfd_minh
        ch = create_chapter(conn, book_id, "Chương 1")
        ver = save_chapter_content(conn, ch["id"], "Lời thoại.")

        at = create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": ngoc["id"],
                "listener_character_id": hoa["id"],
                "self_term": "tôi",
                "listener_term": "cậu",
            },
        )
        p_core = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver["id"],
            kind="core_change",
            character_id=ngoc["id"],
            payload={"field": "identity", "from": "", "to": "Thợ", "change_reason": "", "evidence_story_event_ids": []},
        )
        p_core_empty = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver["id"],
            kind="core_change",
            character_id=ngoc["id"],
            payload={"field": "inner_nature", "from": "", "to": "Nói thẳng", "change_reason": "", "evidence_story_event_ids": []},
        )
        p_addr_chg = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver["id"],
            kind="address_change",
            character_id=ngoc["id"],
            payload={"address_term_id": at["id"], "listener_character_id": hoa["id"], "self_term": "em", "listener_term": "anh", "change_reason": "Đổi", "quote": "Anh"},
        )
        p_addr_new = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver["id"],
            kind="address_new",
            character_id=hoa["id"],
            payload={"listener_character_id": ngoc["id"], "self_term": "anh", "listener_term": "em", "quote": "Em"},
        )
        p_missing_li = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver["id"],
            kind="address_new",
            character_id=ngoc["id"],
            payload={"listener_character_id": 99999, "self_term": "em", "listener_term": "cô", "quote": "Cô"},
        )

        by_id = {p["id"]: p for p in list_proposals(conn, ch["id"])}
        assert by_id[p_core]["listener_name"] is None
        assert by_id[p_core_empty]["current"] == {"value": ""}
        assert by_id[p_addr_chg]["listener_name"] == "Hòa"
        assert by_id[p_addr_new]["listener_name"] == "Ngọc"
        assert by_id[p_addr_new]["current"] is None
        # Người nghe không còn trong sách: đang chờ thì ẩn, đã xử lý thì vẫn liệt kê.
        assert p_missing_li not in by_id
        conn.execute("UPDATE proposal SET status = 'accepted' WHERE id = ?", (p_missing_li,))
        by_id = {p["id"]: p for p in list_proposals(conn, ch["id"])}
        assert by_id[p_missing_li]["listener_name"] is None
    finally:
        conn.close()


def test_p6_h_api_accept_address_new(tmp_path: Path) -> None:
    """P6.h: API POST /api/proposals/{id}/accept với address_new -> 200; thân sai -> 400; không có -> 404."""
    db_path = tmp_path / "api_addr_new.db"
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app)

    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
    book = client.post("/api/books", json={"title": "Sách API cặp mới"}).json()
    ngoc = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Ngọc", "tier": "main"},
    ).json()
    minh = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Minh", "tier": "support"},
    ).json()
    chap = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
    client.put(
        f"/api/chapters/{chap['id']}/story_days",
        json={"story_day_start": 3, "story_day_end": 4},
    )
    ver = client.post(
        f"/api/chapters/{chap['id']}/chapter_versions",
        json={"content": "Ngọc chào Minh."},
    ).json()

    conn = open_database(db_path)
    try:
        p_new = _insert_proposal_row(
            conn,
            book_id=book["id"],
            chapter_version_id=ver["id"],
            kind="address_new",
            character_id=ngoc["id"],
            payload={
                "listener_character_id": minh["id"],
                "self_term": "em",
                "listener_term": "anh",
                "quote": "Chào anh.",
            },
        )
    finally:
        conn.close()

    assert client.post("/api/proposals/99999/accept", json={"self_term": "em", "listener_term": "anh"}).status_code == 404
    assert client.post(f"/api/proposals/{p_new}/accept", json={"self_term": "", "listener_term": "anh"}).status_code == 400
    assert client.post(f"/api/proposals/{p_new}/accept", json={"self_term": "em", "listener_term": "anh", "extra": 1}).status_code == 400

    res = client.post(
        f"/api/proposals/{p_new}/accept",
        json={"self_term": "mình", "listener_term": "bạn"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "accepted"
    assert body["listener_name"] == "Minh"

    terms = client.get(f"/api/books/{book['id']}/address_terms").json()
    assert len(terms) == 1
    assert terms[0]["self_term"] == "mình"
    assert terms[0]["listener_term"] == "bạn"
    assert terms[0]["source"] == "manual"
    assert terms[0]["valid_from_day"] == 3


def test_p5_3_accept_core_change_trims_to_two_versions_per_chapter(tmp_path: Path) -> None:
    """P5.3: Nhận core_change khi chương đó đã có 2 bản của ô -> chỉ còn 2 bản của chương đó, bản chương khác còn nguyên."""
    conn = open_database(tmp_path / "trim_accept.db")
    try:
        book_id = create_book(conn, "Sách cắt bản")["id"]
        ch1 = create_chapter(conn, book_id, "Chương 1")
        ngoc = create_character(
            conn, book_id, {"name": "Ngọc", "tier": "main", "core_json": {"identity": "C1 bản 1"}}
        )

        ch2 = create_chapter(conn, book_id, "Chương 2")
        ver2 = save_chapter_content(conn, ch2["id"], "Nội dung chương 2.")
        update_character(conn, ngoc["id"], {"core_json": {"identity": "C2 bản 1"}})
        update_character(conn, ngoc["id"], {"core_json": {"identity": "C2 bản 2"}})

        p_core = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver2["id"],
            kind="core_change",
            character_id=ngoc["id"],
            payload={
                "field": "identity",
                "from": "C2 bản 2",
                "to": "C2 bản 3",
                "change_reason": "Bước ngoặt",
                "evidence_story_event_ids": [],
            },
        )
        accept_proposal(conn, p_core, {"value": "C2 bản 3"})

        all_vers = list_character_core_versions(conn, ngoc["id"], field="identity")
        c1_vers = [v for v in all_vers if v["chapter_id"] == ch1["id"]]
        c2_vers = [v for v in all_vers if v["chapter_id"] == ch2["id"]]
        assert [v["value"] for v in c1_vers] == ["C1 bản 1"]
        assert [v["value"] for v in c2_vers] == ["C2 bản 2", "C2 bản 3"]
    finally:
        conn.close()


def test_p6_i_accept_proposal_keeps_manual_evidence_and_promotes_derived(tmp_path: Path) -> None:
    """(i) Nhận core_change có chứng manual mức 1 -> vẫn 1; derived mức 1 -> 3; importance_source giữ nguyên."""
    conn = open_database(tmp_path / "prop_manual_ev.db")
    try:
        book_id = create_book(conn, "Sách giữ manual")["id"]
        ch1 = create_chapter(conn, book_id, "Chương 1")
        ver1 = save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")
        ngoc = create_character(
            conn,
            book_id,
            {"name": "Ngọc", "tier": "main", "core_json": {"identity": "Thợ may"}},
        )
        ev_manual = create_story_event(
            conn,
            book_id,
            {
                "content": "Chứng tác giả đặt mức 1",
                "chapter_id": ch1["id"],
                "day_certainty": "unknown",
                "importance": 1,
            },
        )
        # create_story_event mặc định importance_source='derived'; đặt lại 'manual' đúng như khi tác giả sửa tay
        conn.execute(
            "UPDATE story_event SET importance_source = 'manual' WHERE id = ?",
            (ev_manual["id"],),
        )
        ev_derived = create_story_event(
            conn,
            book_id,
            {
                "content": "Chứng mã suy ra mức 1",
                "chapter_id": ch1["id"],
                "day_certainty": "unknown",
                "importance": 1,
            },
        )
        conn.commit()

        p_core = _insert_proposal_row(
            conn,
            book_id=book_id,
            chapter_version_id=ver1["id"],
            kind="core_change",
            character_id=ngoc["id"],
            payload={
                "field": "identity",
                "from": "Thợ may",
                "to": "Chủ tiệm may",
                "change_reason": "Đổi vai trò",
                "evidence_story_event_ids": [ev_manual["id"], ev_derived["id"]],
            },
        )
        accept_proposal(conn, p_core, {"value": "Chủ tiệm may"})

        row_manual = conn.execute(
            "SELECT importance, importance_source FROM story_event WHERE id = ?",
            (ev_manual["id"],),
        ).fetchone()
        row_derived = conn.execute(
            "SELECT importance, importance_source FROM story_event WHERE id = ?",
            (ev_derived["id"],),
        ).fetchone()

        assert row_manual["importance"] == 1
        assert row_manual["importance_source"] == "manual"
        assert row_derived["importance"] == 3
        assert row_derived["importance_source"] == "derived"
    finally:
        conn.close()
