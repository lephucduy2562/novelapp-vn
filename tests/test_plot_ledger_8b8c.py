"""Kiểm thử X1 (GD8b-NV08c): API Mạch ngầm, Ai biết gì, Biên niên và thùng rác."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app import storage
from app.main import create_app
from app.pipeline.summarize import apply_summary
from app.pipeline.update_state import undo_ledger_change
from app.world import author_edit
from app.world.story_event import create_story_event
from tests.test_character_f5 import _make_summary_payload


def _make_auth_client(tmp_path: Path) -> tuple[TestClient, Path]:
    db_path = tmp_path / "test_8b8c.db"
    config_path = tmp_path / "config.toml"
    app = create_app(database_path=db_path, config_path=config_path)
    client = TestClient(app)
    r = client.post("/api/auth/setup", json={"password": "mat-khau-thu-nghiem-123"})
    assert r.status_code == 204
    assert client.post("/api/auth/login", json={"password": "mat-khau-thu-nghiem-123"}).status_code == 204
    return client, db_path


def _add_written_chapter(client: TestClient, book_id: int, title: str, content: str, plot_unit_id: int | None = None, explicit_unit: bool = False) -> dict:
    ch = client.post(f"/api/books/{book_id}/chapters", json={"title": title}).json()
    if explicit_unit or plot_unit_id is not None:
        r = client.put(f"/api/chapters/{ch['id']}/plot_unit", json={"plot_unit_id": plot_unit_id})
        assert r.status_code == 200
    rv = client.post(f"/api/chapters/{ch['id']}/chapter_versions", json={"content": content})
    assert rv.status_code == 201
    return client.get(f"/api/books/{book_id}/chapters").json()[-1]


def _seed_rich_book(client: TestClient, db_path: Path) -> dict:
    book = client.post("/api/books", json={"title": "Sách thử 8b8c"}).json()
    bid = book["id"]
    arc1 = client.post(f"/api/books/{bid}/plot_units", json={"level": "arc", "title": "Arc một"}).json()
    act1 = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc1["id"], "title": "Mở đầu"}).json()
    act2 = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc1["id"], "title": "Giữa truyện"}).json()
    act3 = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc1["id"], "title": "Cuối truyện"}).json()

    c1 = client.post(f"/api/books/{bid}/characters", json={"name": "Thành", "tier": "main"}).json()
    c2 = client.post(f"/api/books/{bid}/characters", json={"name": "Hạnh", "tier": "main"}).json()
    assert client.put(f"/api/books/{bid}/setting_profile", json={
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
        "narrative_pov": "third_limited",
        "calendar_kind": "solar",
        "calendar_start_date": "2026-01-01",
        "pov_character_id": c1["id"],
    }).status_code == 200

    ch1 = _add_written_chapter(client, bid, "Chương 1", "Thành gặp Hạnh bên bến đò.", act1["id"])
    ch2 = _add_written_chapter(client, bid, "Chương 2", "Hạnh ôm cái túi vải đi ngang chợ.", act1["id"])
    ch3 = _add_written_chapter(client, bid, "Chương 3", "Túi vải rơi xuống bến nước.", act2["id"])
    ch4 = _add_written_chapter(client, bid, "Chương 4", "Mọi chuyện đã rõ bên đò.", act3["id"])

    fs1 = client.post(f"/api/books/{bid}/foreshadows", json={
        "label": "Túi vải", "content": "Trong túi là giấy gọi học", "weight": "major", "kind": "setup",
        "due_by_chapter_number": 5, "earliest_chapter_number": 2,
    }).json()
    ev_t1 = client.post(f"/api/foreshadows/{fs1['id']}/events", json={
        "chapter_id": ch1["id"], "action": "plant", "plant_mode": "passing_detail", "quote": "bến đò",
    }).json()
    ev_t2 = client.post(f"/api/foreshadows/{fs1['id']}/events", json={
        "chapter_id": ch2["id"], "action": "hint", "plant_mode": "odd_behavior", "quote": "cái túi vải",
    }).json()
    ev_t3 = client.post(f"/api/foreshadows/{fs1['id']}/events", json={
        "chapter_id": ch3["id"], "action": "payoff", "payoff_mode": "evidence", "quote": "bến nước",
    }).json()

    sf1 = client.post(f"/api/books/{bid}/story_facts", json={
        "label": "Giấy gọi học", "content": "Hạnh đỗ trung cấp", "is_secret": 1,
    }).json()
    client.put(f"/api/story_facts/{sf1['id']}/knowledge/{c1['id']}", json={
        "status": "believes_false", "how": "told", "belief_text": "Tưởng đi làm xa",
    })
    conn = storage.open_database(db_path)
    try:
        se = create_story_event(conn, bid, {
            "chapter_id": ch1["id"], "story_day": 1, "day_certainty": "exact",
            "content": f"C-{c1['id']} gặp C-{c2['id']} ở bến.", "character_ids": [c1["id"], c2["id"]],
        })
    finally:
        conn.close()
    return {
        "book_id": bid, "arc1": arc1, "act1": act1, "act2": act2, "act3": act3,
        "c1": c1, "c2": c2, "ch1": ch1, "ch2": ch2, "ch3": ch3, "ch4": ch4,
        "fs1": fs1, "sf1": sf1, "se": se, "ev_t1": ev_t1, "ev_t2": ev_t2, "ev_t3": ev_t3,
    }


def test_touches_act_balance_and_next_chapter(tmp_path: Path) -> None:
    """Kiểm touches (đủ trường, đúng thứ tự, bỏ chương đã xóa), act_balance, limits và next chapter."""
    client, db_path = _make_auth_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách đo đạc"}).json()["id"]

    # Sách chưa có chữ -> chapter_number = 1
    assert client.get(f"/api/books/{bid}/foreshadow_health").json()["chapter_number"] == 1

    arc = client.post(f"/api/books/{bid}/plot_units", json={"level": "arc", "title": "Arc"}).json()
    a1 = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc["id"], "title": "H1"}).json()
    a2 = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc["id"], "title": "H2"}).json()
    a3 = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc["id"], "title": "H3"}).json()
    _a4_empty = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc["id"], "title": "H4 trống"}).json()

    ch1 = _add_written_chapter(client, bid, "C1", "Mảnh gỗ trôi qua bến.", a1["id"])
    ch2 = _add_written_chapter(client, bid, "C2", "Mảnh gỗ mắc vào lưới.", a2["id"])
    ch3 = _add_written_chapter(client, bid, "C3", "Đêm mưa gió lớn.", a3["id"])
    ch4_loose = _add_written_chapter(client, bid, "C4 ngoài hồi", "Một chiếc lá rơi.", None)
    conn_tmp = storage.open_database(db_path)
    try:
        conn_tmp.execute("UPDATE chapter SET plot_unit_id = NULL WHERE id = ?", (ch4_loose["id"],))
        conn_tmp.commit()
    finally:
        conn_tmp.close()
    ch5_del = _add_written_chapter(client, bid, "C5 xóa", "Dấu chân lạ trên cát.", a1["id"])
    # Chương 6 trống sau chương 5 có chữ (vì C5 bị xóa nên max written là 4)
    client.delete(f"/api/chapters/{ch5_del['id']}")
    client.post(f"/api/books/{bid}/chapters", json={"title": "C6 trống"})

    h_default = client.get(f"/api/books/{bid}/foreshadow_health").json()
    assert h_default["chapter_number"] == 5
    h_override = client.get(f"/api/books/{bid}/foreshadow_health?chapter_number=12").json()
    assert h_override["chapter_number"] == 12
    assert isinstance(h_default["limits"], dict)
    assert "major_open_cap" in h_default["limits"]
    assert "minor_auto_drop_chapters" in h_default["limits"]

    # Gieo ở H1, giải ở H2 (qua lần chạm)
    fs_a = client.post(f"/api/books/{bid}/foreshadows", json={"label": "Mảnh gỗ", "content": "Nội dung mảnh gỗ", "weight": "major"}).json()
    client.post(f"/api/foreshadows/{fs_a['id']}/events", json={"chapter_id": ch2["id"], "action": "payoff", "payoff_mode": "evidence", "quote": "mắc vào lưới"})
    client.post(f"/api/foreshadows/{fs_a['id']}/events", json={"chapter_id": ch1["id"], "action": "plant", "plant_mode": "passing_detail", "quote": "Mảnh gỗ"})
    # Lần chạm ở chương đã xóa phải bị bỏ khỏi touches
    ch_tmp = _add_written_chapter(client, bid, "C tạm", "Dấu vết tạm.", a1["id"])
    client.post(f"/api/foreshadows/{fs_a['id']}/events", json={"chapter_id": ch_tmp["id"], "action": "mention", "quote": "tạm"})
    client.delete(f"/api/chapters/{ch_tmp['id']}")

    # Mục chỉ có planted_chapter_number ở H1
    client.post(f"/api/books/{bid}/foreshadows", json={"label": "Chỉ gieo", "content": "Mục chỉ đặt số chương", "planted_chapter_number": ch1["number"]})
    # Mục đã bỏ ở H3 (vẫn tính gieo ở H3 theo spec 5.5.4)
    client.post(f"/api/books/{bid}/foreshadows", json={"label": "Đã bỏ", "content": "Mục đã bỏ", "planted_chapter_number": ch3["number"], "status": "dropped"})
    # Mục trong thùng rác (không đếm)
    fs_trash = client.post(f"/api/books/{bid}/foreshadows", json={"label": "Rác", "content": "Mục rác", "planted_chapter_number": ch1["number"]}).json()
    client.delete(f"/api/foreshadows/{fs_trash['id']}")
    # Mục ở chương chưa xếp hồi (không đếm)
    client.post(f"/api/books/{bid}/foreshadows", json={"label": "Ngoài hồi", "content": "Không thuộc hồi", "planted_chapter_number": ch4_loose["number"]})

    # Kiểm touches đủ trường, đúng thứ tự chương tăng dần, không có chương đã xóa
    fs_list = client.get(f"/api/books/{bid}/foreshadows").json()
    got_a = next(x for x in fs_list if x["id"] == fs_a["id"])
    assert [t["chapter_number"] for t in got_a["touches"]] == [ch1["number"], ch2["number"]]
    assert set(got_a["touches"][0].keys()) == {
        "id", "chapter_id", "chapter_number", "action", "quote", "source", "plant_mode", "payoff_mode",
    }

    # Kiểm act_balance: chỉ 3 hồi có chương, H4 trống không có dòng
    h_after = client.get(f"/api/books/{bid}/foreshadow_health").json()
    bal = {r["act_number"]: r for r in h_after["act_balance"]}
    assert sorted(bal.keys()) == [1, 2, 3]
    assert bal[1]["planted"] == 2 and bal[1]["resolved"] == 0
    assert bal[2]["planted"] == 0 and bal[2]["resolved"] == 1
    assert bal[3]["planted"] == 1 and bal[3]["resolved"] == 0

    # Kiểm debt_open_at_arc_close có plot_unit_id và foreshadow_ids
    fs_major_open = client.post(f"/api/books/{bid}/foreshadows", json={
        "label": "Bí mật mở", "content": "Vẫn đang mở", "weight": "major", "planted_chapter_number": ch1["number"],
    }).json()
    for uid in (a1["id"], a2["id"], a3["id"], _a4_empty["id"]):
        u_now = next(u for u in client.get(f"/api/books/{bid}/plot_units").json() if u["id"] == uid)
        if u_now["status"] == "planned":
            assert client.post(f"/api/plot_units/{uid}/open").status_code == 200
        assert client.post(f"/api/plot_units/{uid}/close").status_code == 200
    assert client.post(f"/api/plot_units/{arc['id']}/close").status_code == 200
    h_arc = client.get(f"/api/books/{bid}/foreshadow_health").json()
    arc_warns = [w for w in h_arc["warnings"] if w["code"] == "debt_open_at_arc_close"]
    assert len(arc_warns) == 1
    assert arc_warns[0]["plot_unit_id"] == arc["id"]
    assert {it["weight"] for it in h_arc["items"]} == {"major", "minor"}
    assert arc_warns[0]["foreshadow_ids"] == [fs_major_open["id"]]


def test_ai_chapter_number_and_preserve_machine_fields(tmp_path: Path) -> None:
    """Kiểm ai_chapter_number (máy ghi, tác giả ghi, sửa, hoàn tác) và giữ 3 trường máy ghi khi giữ how."""
    client, db_path = _make_auth_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách ai biết"}).json()["id"]
    ch1 = _add_written_chapter(client, bid, "C1", "Lan nghe Minh kể bí mật.")
    ch2 = _add_written_chapter(client, bid, "C2", "Lan vẫn nhớ lời Minh.")
    lan = client.post(f"/api/books/{bid}/characters", json={"name": "Lan", "tier": "main"}).json()
    minh = client.post(f"/api/books/{bid}/characters", json={"name": "Minh", "tier": "main"}).json()
    sf = client.post(f"/api/books/{bid}/story_facts", json={"label": "Bí mật", "content": "Kho báu dưới giếng"}).json()
    ev = client.post(f"/api/books/{bid}/story_events", json={"content": "Minh kể cho Lan", "chapter_id": ch1["id"], "story_day": 1, "day_certainty": "exact"}).json()

    # Dòng tác giả ghi -> ai_chapter_number = None
    client.put(f"/api/story_facts/{sf['id']}/knowledge/{minh['id']}", json={"status": "knows", "how": "witnessed"})
    facts0 = client.get(f"/api/books/{bid}/story_facts").json()
    assert facts0[0]["knowledge"][0]["ai_chapter_number"] is None

    # Dòng máy ghi ở chương 1 rồi chương 2 (undone=1 ở ch2 -> phải lấy ch1)
    r_ai = client.put(f"/api/story_facts/{sf['id']}/knowledge/{lan['id']}", json={
        "status": "knows",
        "how": "told",
        "via": "in_person",
        "source_story_event_id": ev["id"],
        "told_by_character_id": minh["id"],
    }).json()
    conn = storage.open_database(db_path)
    try:
        conn.execute("UPDATE character_knowledge SET source = 'ai' WHERE id = ?", (r_ai["id"],))
        conn.execute(
            "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, origin, undone, before_json, after_json, created_at) "
            "VALUES (?, 'character_knowledge', ?, 'insert', 'ledger', 0, 'null', '{}', '2026-12-22T10:00:00Z')",
            (ch1["current_chapter_version_id"], r_ai["id"]),
        )
        conn.execute(
            "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, origin, undone, before_json, after_json, created_at) "
            "VALUES (?, 'character_knowledge', ?, 'update', 'ledger', 1, '{}', '{}', '2026-12-22T10:05:00Z')",
            (ch2["current_chapter_version_id"], r_ai["id"]),
        )
        conn.commit()
        lan_ai = next(k for k in client.get(f"/api/books/{bid}/story_facts").json()[0]["knowledge"] if k["character_id"] == lan["id"])
        assert lan_ai["ai_chapter_number"] == ch1["number"]
        # Bỏ dấu hoàn tác ở chương 2 -> lấy dòng mới nhất; đặt lại cho các bước sau
        conn.execute("UPDATE ledger_change SET undone = 0 WHERE chapter_version_id = ?", (ch2["current_chapter_version_id"],))
        conn.commit()
        lan_ai = next(k for k in client.get(f"/api/books/{bid}/story_facts").json()[0]["knowledge"] if k["character_id"] == lan["id"])
        assert lan_ai["ai_chapter_number"] == ch2["number"]
        conn.execute("UPDATE ledger_change SET undone = 1 WHERE chapter_version_id = ?", (ch2["current_chapter_version_id"],))
        conn.commit()
    finally:
        conn.close()

    facts1 = client.get(f"/api/books/{bid}/story_facts").json()
    lan_row = next(k for k in facts1[0]["knowledge"] if k["character_id"] == lan["id"])
    assert lan_row["source"] == "ai"
    assert lan_row["ai_chapter_number"] == ch1["number"]

    # Sửa belief_text nhưng giữ how='told' (không gửi 3 trường máy ghi) -> 3 trường còn nguyên, source='author', ai_chapter_number=None
    upd_keep = client.put(f"/api/story_facts/{sf['id']}/knowledge/{lan['id']}", json={
        "status": "suspects",
        "how": "told",
        "belief_text": "Nghi ngờ dưới giếng",
    }).json()
    assert upd_keep["source"] == "author"
    assert upd_keep["via"] == "in_person"
    assert upd_keep["source_story_event_id"] == ev["id"]
    assert upd_keep["told_by_character_id"] == minh["id"]
    facts2 = client.get(f"/api/books/{bid}/story_facts").json()
    lan_row2 = next(k for k in facts2[0]["knowledge"] if k["character_id"] == lan["id"])
    assert lan_row2["ai_chapter_number"] is None

    # Đổi how='inferred' (không gửi 3 trường) -> 3 trường về None
    upd_chg = client.put(f"/api/story_facts/{sf['id']}/knowledge/{lan['id']}", json={
        "status": "knows",
        "how": "inferred",
        "belief_text": "",
    }).json()
    assert upd_chg["via"] is None
    assert upd_chg["source_story_event_id"] is None
    assert upd_chg["told_by_character_id"] is None

    # Gửi rõ null -> về None dù how giữ nguyên
    client.put(f"/api/story_facts/{sf['id']}/knowledge/{lan['id']}", json={
        "status": "knows", "how": "told", "via": "message", "told_by_character_id": minh["id"],
    })
    upd_null = client.put(f"/api/story_facts/{sf['id']}/knowledge/{lan['id']}", json={
        "status": "knows", "how": "told", "via": None, "told_by_character_id": None, "source_story_event_id": None,
    }).json()
    assert upd_null["via"] is None
    assert upd_null["told_by_character_id"] is None
    assert upd_null["source_story_event_id"] is None

    # Hoàn tác "Đặt về Chưa biết" khi sự kiện nguồn và người kể đã ở thùng rác: trả đủ dòng cũ
    url = f"/api/story_facts/{sf['id']}/knowledge/{lan['id']}"
    old = {
        "status": "knows", "how": "told", "since_day": 1, "belief_text": "", "via": "in_person",
        "source_story_event_id": ev["id"], "told_by_character_id": minh["id"],
    }
    assert client.put(url, json=old).status_code == 200
    client.delete(f"/api/story_events/{ev['id']}")
    client.delete(f"/api/characters/{minh['id']}")
    assert client.delete(url).status_code == 204
    back = client.put(url, json=old)
    assert back.status_code == 200, back.text
    assert {k: back.json()[k] for k in old} == old

    # Khác sách, không tồn tại, hay người kể là chính người biết thì vẫn từ chối
    b2 = client.post("/api/books", json={"title": "Sách khác"}).json()["id"]
    ev2 = client.post(f"/api/books/{b2}/story_events", json={"content": "Việc khác", "story_day": 1, "day_certainty": "exact"}).json()["id"]
    ch2 = client.post(f"/api/books/{b2}/characters", json={"name": "Người khác", "tier": "main"}).json()["id"]
    for field, bad in [
        ("source_story_event_id", ev2), ("source_story_event_id", 9999),
        ("told_by_character_id", ch2), ("told_by_character_id", 9999), ("told_by_character_id", lan["id"]),
    ]:
        assert client.put(url, json={**old, field: bad}).status_code == 400, (field, bad)


def test_trash_dates_purge_and_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Kiểm deleted_at cho 3 bảng, bỏ lặp, lấy lại, xóa hẳn cấp lại id, rollback khi author_edit lỗi, edit_history ẩn."""
    client, db_path = _make_auth_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách thùng rác"}).json()["id"]

    cases = [
        ("foreshadow", f"/api/books/{bid}/foreshadows", {"label": "F1", "content": "Nội dung F1"}, "/api/foreshadows"),
        ("story_fact", f"/api/books/{bid}/story_facts", {"label": "S1", "content": "Nội dung S1"}, "/api/story_facts"),
        ("story_event", f"/api/books/{bid}/story_events", {"content": "Sự kiện E1", "story_day": 1, "day_certainty": "exact"}, "/api/story_events"),
    ]
    for table, list_url, payload, item_base in cases:
        item = client.post(list_url, json=payload).json()
        iid = item["id"]

        # Bỏ 2 lần liền chỉ có 1 dòng author_edit delete
        assert client.delete(f"{item_base}/{iid}").status_code in (200, 204)
        assert client.delete(f"{item_base}/{iid}").status_code in (200, 204)
        conn = storage.open_database(db_path)
        try:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM author_edit WHERE target_table = ? AND target_id = ? AND action = 'delete'",
                (table, iid),
            ).fetchone()[0]
            assert cnt == 1
        finally:
            conn.close()

        first_del = next(x for x in client.get(f"{list_url}?include_deleted=true").json() if x["id"] == iid)
        assert first_del["deleted_at"]

        # Lùi ngày lần bỏ đầu để phân biệt chắc chắn với lần sau
        conn = storage.open_database(db_path)
        try:
            conn.execute(
                "UPDATE author_edit SET created_at = '2026-01-01T00:00:00.000000Z' WHERE target_table = ? AND target_id = ?",
                (table, iid),
            )
            conn.commit()
        finally:
            conn.close()

        # Lấy lại rồi bỏ lần 2 -> deleted_at là lần sau
        assert client.post(f"{item_base}/{iid}/undelete").status_code in (200, 204)
        assert client.delete(f"{item_base}/{iid}").status_code in (200, 204)
        second_del = next(x for x in client.get(f"{list_url}?include_deleted=true").json() if x["id"] == iid)
        assert second_del["deleted_at"] > "2026-01-02"
        conn = storage.open_database(db_path)
        try:
            actions = [r[0] for r in conn.execute(
                "SELECT action FROM author_edit WHERE target_table = ? AND target_id = ? ORDER BY id",
                (table, iid),
            )]
        finally:
            conn.close()
        assert actions == ["delete", "restore", "delete"]

        # Lịch sử sửa khu Thế giới không hiện dòng của 3 bảng
        hist = client.get(f"/api/books/{bid}/edit_history").json()
        assert all(h["target_table"] != table for h in hist)

        # Xóa hẳn mục có id lớn nhất rồi thêm mục mới -> không mang ngày cũ
        assert client.post(f"{item_base}/{iid}/purge").status_code == 204
        conn = storage.open_database(db_path)
        try:
            left = conn.execute(
                "SELECT COUNT(*) FROM author_edit WHERE target_table = ? AND target_id = ?",
                (table, iid),
            ).fetchone()[0]
            assert left == 0
        finally:
            conn.close()

        recreated = client.post(list_url, json=payload).json()
        recreated_row = next(x for x in client.get(f"{list_url}?include_deleted=true").json() if x["id"] == recreated["id"])
        assert recreated_row.get("deleted_at") is None

        # Mục đã xóa sẵn trong DB không có dòng author_edit -> deleted_at trống
        conn = storage.open_database(db_path)
        try:
            conn.execute(f"UPDATE {table} SET deleted = 1 WHERE id = ?", (recreated["id"],))
            conn.commit()
        finally:
            conn.close()
        legacy_del = next(x for x in client.get(f"{list_url}?include_deleted=true").json() if x["id"] == recreated["id"])
        assert legacy_del["deleted_at"] is None

    # Làm hỏng lần ghi author_edit -> deleted cũng không đổi
    def _boom(*_a, **_kw):
        raise RuntimeError("Lỗi ghi author_edit giả")

    pairs = []
    for _table, list_url, payload, item_base in cases:
        live = client.post(list_url, json=payload).json()["id"]
        binned = client.post(list_url, json=payload).json()["id"]
        client.delete(f"{item_base}/{binned}")
        pairs.append((list_url, item_base, live, binned))
    monkeypatch.setattr(author_edit, "_record_edit", _boom)
    for list_url, item_base, live, binned in pairs:
        with pytest.raises(RuntimeError):
            client.delete(f"{item_base}/{live}")
        with pytest.raises(RuntimeError):
            client.post(f"{item_base}/{binned}/undelete")
        rows = {x["id"]: x["deleted"] for x in client.get(f"{list_url}?include_deleted=true").json()}
        assert rows[live] == 0 and rows[binned] == 1, item_base


def test_act_balance_edges_and_touches_of_binned_chapter(tmp_path: Path) -> None:
    """Hồi trống đứng đầu vẫn được đếm số; lấy lần giải cuối; mục chưa Đã giải không đếm; bỏ lần chạm ở chương trong thùng rác."""
    client, db_path = _make_auth_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách đếm hồi"}).json()["id"]
    arc = client.post(f"/api/books/{bid}/plot_units", json={"level": "arc", "title": "Arc"}).json()
    acts = [
        client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc["id"], "title": f"H{i}"}).json()["id"]
        for i in range(1, 4)
    ]
    ch1 = _add_written_chapter(client, bid, "C1", "Mảnh gỗ trôi.", acts[1])
    ch2 = _add_written_chapter(client, bid, "C2", "Mảnh gỗ mắc lưới.", acts[2])
    ch3 = _add_written_chapter(client, bid, "C3", "Mảnh gỗ về bến.", acts[2])
    ids = {}
    for label in ("Giải hai lần", "Mở lại sau khi giải"):
        fid = client.post(f"/api/books/{bid}/foreshadows", json={"label": label, "content": "Mảnh gỗ"}).json()["id"]
        ids[label] = fid
        for ch, action in ((ch1, "plant"), (ch1, "payoff"), (ch2, "payoff"), (ch3, "mention")):
            assert client.post(
                f"/api/foreshadows/{fid}/events", json={"chapter_id": ch["id"], "action": action, "quote": "Mảnh gỗ"},
            ).status_code in (200, 201)
    conn = storage.open_database(db_path)
    try:
        conn.execute("UPDATE foreshadow SET status = 'open', resolved_chapter_number = NULL WHERE id = ?", (ids["Mở lại sau khi giải"],))
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch3["id"],))
        conn.commit()
    finally:
        conn.close()

    assert client.get(f"/api/books/{bid}/foreshadow_health").json()["act_balance"] == [
        {"plot_unit_id": acts[1], "act_number": 2, "planted": 2, "resolved": 0},
        {"plot_unit_id": acts[2], "act_number": 3, "planted": 0, "resolved": 1},
    ]
    for item in client.get(f"/api/books/{bid}/foreshadows").json():
        assert [t["chapter_number"] for t in item["touches"]] == [1, 1, 2]


def test_ledger_undo_and_resummarize_drop_trash_dates(tmp_path: Path) -> None:
    """Hoàn tác dòng thêm mạch ngầm và lưu lại biên niên xóa hẳn mục, nên xóa luôn dòng author_edit của mục."""
    client, db_path = _make_auth_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách xóa hẳn"}).json()["id"]
    lan = client.post(f"/api/books/{bid}/characters", json={"name": "Lan", "tier": "main"}).json()["id"]
    text = "Lan gõ bàn tính ba nhịp."
    ch = _add_written_chapter(client, bid, "C1", text)
    ver_id = ch["current_chapter_version_id"]
    summary = _make_summary_payload(
        "Sân gạch",
        [{"character": f"C-{lan}", "mode": "active"}],
        [{
            "scene_index": 1, "content": "Lan gõ bàn tính", "participants": [f"C-{lan}"],
            "hidden_witnesses": [], "kind": "action", "quote": text,
        }],
    )
    fid = client.post(f"/api/books/{bid}/foreshadows", json={"label": "Bàn tính", "content": "Ba nhịp"}).json()["id"]
    conn = storage.open_database(db_path)
    try:
        apply_summary(conn, ch["id"], ver_id, summary)
        event_id = conn.execute("SELECT id FROM story_event WHERE chapter_id = ?", (ch["id"],)).fetchone()[0]
        after = {k: v for k, v in dict(conn.execute("SELECT * FROM foreshadow WHERE id = ?", (fid,)).fetchone()).items()}
        change_id = conn.execute(
            "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, origin, undone, before_json, after_json, created_at) "
            "VALUES (?, 'foreshadow', ?, 'insert', 'ledger', 0, NULL, ?, '2026-12-22T10:00:00Z')",
            (ver_id, fid, json.dumps(after, ensure_ascii=False)),
        ).lastrowid
        conn.commit()
        assert client.delete(f"/api/foreshadows/{fid}").status_code == 204
        assert client.delete(f"/api/story_events/{event_id}").status_code == 200
        assert conn.execute("SELECT COUNT(*) FROM author_edit WHERE target_table IN ('foreshadow', 'story_event')").fetchone()[0] == 2

        undo_ledger_change(conn, change_id)
        apply_summary(conn, ch["id"], ver_id, summary)
        assert conn.execute("SELECT COUNT(*) FROM foreshadow WHERE id = ?", (fid,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM author_edit WHERE target_table IN ('foreshadow', 'story_event')").fetchone()[0] == 0
    finally:
        conn.close()
