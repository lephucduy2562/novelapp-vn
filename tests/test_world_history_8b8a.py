"""Kiểm thử X1 cho GD8b-NV08a: Ghi lịch sử sửa, giao dịch, khôi phục, restore_state, xóa hẳn và trường danh sách."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.pipeline.update_state import undo_ledger_change
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.world import author_edit
from app.world.character import create_character, delete_character, purge_character
from app.world.fixed_fact import create_fixed_fact, delete_fixed_fact, purge_fixed_fact, undelete_fixed_fact, update_fixed_fact
from app.world.ledger_change import _insert_ledger_change_in_tx
from app.world.lore_entry import create_lore_entry, delete_lore_entry, purge_lore_entry, undelete_lore_entry, update_lore_entry
from app.world.setting_profile import get_setting_profile, update_setting_profile

_SAMPLE_PW = "Mat-khau-8b8a!"


def _make_client(tmp_path: Path) -> tuple[TestClient, Path]:
    db_path = tmp_path / "test_8b8a.db"
    app = create_app(database_path=db_path)
    client = TestClient(app)
    r = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert r.status_code in (200, 201, 204), r.text
    return client, db_path


def _full_profile_payload(base: dict | None = None, **overrides) -> dict:
    keys = (
        "cultural_sphere",
        "temporal_era",
        "world_rule_mode",
        "narrative_pov",
        "pov_character_id",
        "calendar_kind",
        "calendar_start_date",
        "custom_year_start",
        "custom_year_template",
    )
    out = {
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
        "narrative_pov": "third_limited",
        "pov_character_id": None,
        "calendar_kind": "none",
        "calendar_start_date": None,
        "custom_year_start": None,
        "custom_year_template": None,
    }
    if base:
        for k in keys:
            if k in base:
                out[k] = base[k]
    out.update(overrides)
    return out


def test_record_edit_all_three_tables_and_noop_skip(tmp_path: Path) -> None:
    client, db_path = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Sách thử"}).json()
    bid = book["id"]
    char_res = client.post(
        f"/api/books/{bid}/characters",
        json={"name": "Thành", "tier": "main"},
    )
    assert char_res.status_code == 201, char_res.text
    cid = char_res.json()["id"]

    # 1. setting_profile: đổi nhiều cột và 3 cột lịch cùng lúc -> 1 dòng calendar_kind
    r = client.put(
        f"/api/books/{bid}/setting_profile",
        json=_full_profile_payload(
            pov_character_id=cid,
            calendar_kind="solar",
            calendar_start_date="1971-08-03",
            custom_year_start=3,
            custom_year_template="năm Thiên Bảo thứ {n}",
        ),
    )
    assert r.status_code == 200, r.text
    hist = client.get(f"/api/books/{bid}/edit_history").json()
    sp_rows = [h for h in hist if h["target_table"] == "setting_profile"]
    # So với mặc định (cultural/era/law = None, narrative_pov = third_limited, pov_character_id = None, cal = none)
    fields = {h["field"] for h in sp_rows}
    assert fields == {
        "cultural_sphere",
        "temporal_era",
        "world_rule_mode",
        "pov_character_id",
        "calendar_kind",
    }
    cal_row = next(h for h in sp_rows if h["field"] == "calendar_kind")
    assert cal_row["target_id"] == bid
    assert cal_row["after"] == {
        "calendar_kind": "solar",
        "calendar_start_date": "1971-08-03",
        "custom_year_start": 3,
        "custom_year_template": "năm Thiên Bảo thứ {n}",
    }
    assert cal_row["before"] == {
        "calendar_kind": "none",
        "calendar_start_date": None,
        "custom_year_start": None,
        "custom_year_template": None,
    }
    pov_row = next(h for h in sp_rows if h["field"] == "pov_character_id")
    assert pov_row["before_title"] is None
    assert pov_row["after_title"] == "Thành"

    # Lưu lại y hệt -> không sinh thêm dòng nào
    prev_len = len(hist)
    r = client.put(f"/api/books/{bid}/setting_profile", json=_full_profile_payload(r.json()))
    assert r.status_code == 200
    assert len(client.get(f"/api/books/{bid}/edit_history").json()) == prev_len

    # Đổi 3 cột lịch cùng lúc (ngày, năm, mẫu) -> vẫn đúng 1 dòng calendar_kind
    r = client.put(
        f"/api/books/{bid}/setting_profile",
        json=_full_profile_payload(
            r.json(),
            calendar_start_date="1972-01-01",
            custom_year_start=4,
            custom_year_template="năm thứ {n}",
        ),
    )
    assert r.status_code == 200
    hist = client.get(f"/api/books/{bid}/edit_history").json()
    assert len(hist) == prev_len + 1
    assert hist[0]["field"] == "calendar_kind"

    # 2. fixed_fact: create, update (content + author_only), reorder (no row), noop (no row), delete, undelete
    f1 = client.post(f"/api/books/{bid}/fixed_facts", json={"content": "Điều một"}).json()
    f2 = client.post(f"/api/books/{bid}/fixed_facts", json={"content": "Điều hai"}).json()
    hist = client.get(f"/api/books/{bid}/edit_history").json()
    ff_creates = [h for h in hist if h["target_table"] == "fixed_fact" and h["action"] == "create"]
    assert len(ff_creates) == 2
    assert ff_creates[0]["field"] is None and ff_creates[0]["before"] is None
    assert ff_creates[0]["after"]["content"] == "Điều hai"

    before_len = len(hist)
    # Đổi thứ tự không ghi dòng
    assert client.put(f"/api/fixed_facts/{f2['id']}", json={"position": 1}).status_code == 200
    assert len(client.get(f"/api/books/{bid}/edit_history").json()) == before_len
    # Lưu không đổi gì không ghi dòng
    assert client.put(f"/api/fixed_facts/{f2['id']}", json={"content": "Điều hai", "author_only": 0}).status_code == 200
    assert len(client.get(f"/api/books/{bid}/edit_history").json()) == before_len

    # Đổi content và author_only -> 2 dòng
    assert client.put(f"/api/fixed_facts/{f1['id']}", json={"content": "Điều một mới", "author_only": 1}).status_code == 200
    hist = client.get(f"/api/books/{bid}/edit_history").json()
    assert len(hist) == before_len + 2
    assert {hist[0]["field"], hist[1]["field"]} == {"content", "author_only"}

    # Delete & undelete
    assert client.delete(f"/api/fixed_facts/{f1['id']}").status_code == 204
    assert client.post(f"/api/fixed_facts/{f1['id']}/undelete").status_code == 204
    hist = client.get(f"/api/books/{bid}/edit_history").json()
    assert hist[0]["action"] == "restore" and hist[0]["field"] is None and hist[0]["restored_from_id"] is None
    assert hist[1]["action"] == "delete" and hist[1]["field"] is None

    # 3. lore_entry: create, update 5 cột, noop, delete nhánh (1 dòng gốc), undelete nhánh (1 dòng gốc)
    parent = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Địa danh", "content": ""}).json()
    other_parent = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Nếp sống", "content": ""}).json()
    child = client.post(
        f"/api/books/{bid}/lore_entries",
        json={"title": "Bến Vạn", "content": "Bến cũ", "parent_id": parent["id"]},
    ).json()
    hist = client.get(f"/api/books/{bid}/edit_history").json()
    before_len = len(hist)

    # Noop
    assert client.put(f"/api/lore_entries/{child['id']}", json={"title": "Bến Vạn", "content": "Bến cũ"}).status_code == 200
    assert len(client.get(f"/api/books/{bid}/edit_history").json()) == before_len

    # Đổi cả 5 cột -> 5 dòng
    assert client.put(
        f"/api/lore_entries/{child['id']}",
        json={
            "title": "Bến Đò",
            "content": "Bến mới",
            "always_include": 1,
            "author_only": 1,
            "parent_id": other_parent["id"],
        },
    ).status_code == 200
    hist = client.get(f"/api/books/{bid}/edit_history").json()
    new_rows = hist[:5]
    assert {r["field"] for r in new_rows} == {"title", "content", "always_include", "author_only", "parent_id"}
    parent_row = next(r for r in new_rows if r["field"] == "parent_id")
    assert parent_row["before_title"] == "Địa danh"
    assert parent_row["after_title"] == "Nếp sống"

    # Chuyển về parent rồi xóa nhánh -> chỉ 1 dòng delete của mục gốc
    assert client.put(f"/api/lore_entries/{child['id']}", json={"parent_id": parent["id"]}).status_code == 200
    before_len = len(client.get(f"/api/books/{bid}/edit_history").json())
    assert client.delete(f"/api/lore_entries/{parent['id']}").status_code == 204
    hist = client.get(f"/api/books/{bid}/edit_history").json()
    assert len(hist) == before_len + 1
    assert hist[0]["action"] == "delete" and hist[0]["target_id"] == parent["id"] and hist[0]["field"] is None

    # Undelete nhánh -> 1 dòng restore field trống của mục gốc
    assert client.post(f"/api/lore_entries/{parent['id']}/undelete").status_code == 204
    hist = client.get(f"/api/books/{bid}/edit_history").json()
    assert len(hist) == before_len + 2
    assert hist[0]["action"] == "restore" and hist[0]["target_id"] == parent["id"] and hist[0]["field"] is None

    # Không trả dòng của nhân vật
    assert client.put(f"/api/characters/{cid}", json={"name": "Thành mới"}).status_code == 200
    hist = client.get(f"/api/books/{bid}/edit_history").json()
    assert all(h["target_table"] in ("setting_profile", "fixed_fact", "lore_entry") for h in hist)

    # DB check trực tiếp cũng khớp
    conn = open_database(db_path)
    try:
        char_edits = conn.execute(
            "SELECT COUNT(*) FROM author_edit WHERE book_id = ? AND target_table = 'character'",
            (bid,),
        ).fetchone()[0]
        assert char_edits >= 1
    finally:
        conn.close()


def test_transaction_rollback_when_record_edit_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, db_path = _make_client(tmp_path)
    conn = open_database(db_path)
    try:
        book = create_book(conn, title="Sách giao dịch")
        bid = book["id"]
        fact = create_fixed_fact(conn, bid, "Điều gốc")
        entry = create_lore_entry(conn, bid, {"title": "Mục gốc", "content": "Nội dung gốc"})
        update_setting_profile(conn, bid, _full_profile_payload())
        before_prof = get_setting_profile(conn, bid)

        def _boom(*args, **kwargs):
            raise RuntimeError("Lỗi ghi lịch sử giả lập")

        monkeypatch.setattr(author_edit, "_record_edit", _boom)

        with pytest.raises(RuntimeError):
            update_setting_profile(
                conn,
                bid,
                _full_profile_payload(before_prof, temporal_era="pre_modern"),
                _action="update",
            )
        assert get_setting_profile(conn, bid) == before_prof

        with pytest.raises(RuntimeError):
            update_fixed_fact(conn, fact["id"], content="Sửa hỏng", _action="update")
        row_f = conn.execute("SELECT content, deleted FROM fixed_fact WHERE id = ?", (fact["id"],)).fetchone()
        assert row_f["content"] == "Điều gốc" and row_f["deleted"] == 0

        with pytest.raises(RuntimeError):
            delete_fixed_fact(conn, fact["id"], _manual=True)
        row_f = conn.execute("SELECT deleted FROM fixed_fact WHERE id = ?", (fact["id"],)).fetchone()
        assert row_f["deleted"] == 0

        with pytest.raises(RuntimeError):
            update_lore_entry(conn, entry["id"], {"title": "Sửa hỏng"}, _action="update")
        row_l = conn.execute("SELECT title, deleted FROM lore_entry WHERE id = ?", (entry["id"],)).fetchone()
        assert row_l["title"] == "Mục gốc" and row_l["deleted"] == 0

        with pytest.raises(RuntimeError):
            delete_lore_entry(conn, entry["id"], _manual=True)
        row_l = conn.execute("SELECT deleted FROM lore_entry WHERE id = ?", (entry["id"],)).fetchone()
        assert row_l["deleted"] == 0
    finally:
        conn.close()


def test_restore_all_fields_roundtrip_and_calendar_four_cols(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách khôi phục"}).json()["id"]
    c1 = client.post(f"/api/books/{bid}/characters", json={"name": "A", "tier": "main"}).json()
    c2 = client.post(f"/api/books/{bid}/characters", json={"name": "B", "tier": "main"}).json()

    # Thiết lập ban đầu đủ giá trị (Dương lịch + năm tự đặt)
    init_prof = client.put(
        f"/api/books/{bid}/setting_profile",
        json=_full_profile_payload(
            cultural_sphere="vn_indigenous",
            temporal_era="contemporary_modern",
            world_rule_mode="mundane_realistic",
            narrative_pov="third_limited",
            pov_character_id=c1["id"],
            calendar_kind="solar",
            calendar_start_date="1971-08-03",
            custom_year_start=3,
            custom_year_template="năm Thiên Bảo thứ {n}",
        ),
    ).json()

    # Dương lịch có năm tự đặt -> Không lịch -> khôi phục về đủ 4 cột
    no_cal = client.put(
        f"/api/books/{bid}/setting_profile",
        json=_full_profile_payload(init_prof, calendar_kind="none"),
    ).json()
    assert no_cal["calendar_start_date"] is None
    cal_edit = client.get(f"/api/books/{bid}/edit_history").json()[0]
    assert cal_edit["field"] == "calendar_kind" and cal_edit["restore_state"] == "ok"

    res = client.post(f"/api/books/{bid}/edit_history/restore", json={"id": cal_edit["id"]})
    assert res.status_code == 200, res.text
    assert res.json() == {"target_table": "setting_profile", "target_id": bid, "field": "calendar_kind"}
    restored_prof = client.get(f"/api/books/{bid}/setting_profile").json()
    assert restored_prof == init_prof

    # Khôi phục tiếp dòng restore -> quay về Không lịch
    restore_row = client.get(f"/api/books/{bid}/edit_history").json()[0]
    assert restore_row["action"] == "restore" and restore_row["restored_from_id"] == cal_edit["id"]
    assert client.post(f"/api/books/{bid}/edit_history/restore", json={"id": restore_row["id"]}).status_code == 200
    assert client.get(f"/api/books/{bid}/setting_profile").json()["calendar_kind"] == "none"

    # Đưa về lại init_prof cho các cột khác
    base_prof = client.put(f"/api/books/{bid}/setting_profile", json=_full_profile_payload(init_prof)).json()
    # Sửa từng cột còn lại của setting_profile và khôi phục
    changes = [
        ("cultural_sphere", "east_asian_sinosphere"),
        ("temporal_era", "pre_modern"),
        ("world_rule_mode", "cultivation_qi_alchemy"),
        ("narrative_pov", "first_person"),
        ("pov_character_id", c2["id"]),
    ]
    for field, new_val in changes:
        before_snap = client.get(f"/api/books/{bid}/setting_profile").json()
        client.put(f"/api/books/{bid}/setting_profile", json=_full_profile_payload(before_snap, **{field: new_val}))
        edit_row = next(h for h in client.get(f"/api/books/{bid}/edit_history").json() if h["field"] == field)
        assert client.post(f"/api/books/{bid}/edit_history/restore", json={"id": edit_row["id"]}).status_code == 200
        assert client.get(f"/api/books/{bid}/setting_profile").json() == before_snap

    # fixed_fact: content, author_only
    fact = client.post(f"/api/books/{bid}/fixed_facts", json={"content": "Cũ", "author_only": 0}).json()
    for body, field in (({"content": "Mới"}, "content"), ({"author_only": 1}, "author_only")):
        before_row = next(f for f in client.get(f"/api/books/{bid}/fixed_facts").json() if f["id"] == fact["id"])
        client.put(f"/api/fixed_facts/{fact['id']}", json=body)
        edit_row = next(
            h for h in client.get(f"/api/books/{bid}/edit_history").json()
            if h["target_table"] == "fixed_fact" and h["field"] == field
        )
        assert client.post(f"/api/books/{bid}/edit_history/restore", json={"id": edit_row["id"]}).status_code == 200
        after_row = next(f for f in client.get(f"/api/books/{bid}/fixed_facts").json() if f["id"] == fact["id"])
        assert {k: after_row[k] for k in ("content", "author_only", "deleted")} == {
            k: before_row[k] for k in ("content", "author_only", "deleted")
        }

    # lore_entry: title, content, always_include, author_only, parent_id
    p1 = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Cha 1"}).json()
    p2 = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Cha 2"}).json()
    entry = client.post(
        f"/api/books/{bid}/lore_entries",
        json={"title": "Gốc", "content": "Nội dung", "always_include": 0, "author_only": 0, "parent_id": p1["id"]},
    ).json()
    for body, field in (
        ({"title": "Đổi tên"}, "title"),
        ({"content": "Đổi chữ"}, "content"),
        ({"always_include": 1}, "always_include"),
        ({"author_only": 1}, "author_only"),
        ({"parent_id": p2["id"]}, "parent_id"),
    ):
        before_row = next(e for e in client.get(f"/api/books/{bid}/lore_entries").json() if e["id"] == entry["id"])
        client.put(f"/api/lore_entries/{entry['id']}", json=body)
        edit_row = next(
            h for h in client.get(f"/api/books/{bid}/edit_history").json()
            if h["target_table"] == "lore_entry" and h["target_id"] == entry["id"] and h["field"] == field
        )
        assert client.post(f"/api/books/{bid}/edit_history/restore", json={"id": edit_row["id"]}).status_code == 200
        after_row = next(e for e in client.get(f"/api/books/{bid}/lore_entries").json() if e["id"] == entry["id"])
        for k in ("title", "content", "always_include", "author_only", "parent_id", "deleted"):
            assert after_row[k] == before_row[k]


def test_restore_rejections_and_state_consistency(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    bid1 = client.post("/api/books", json={"title": "Sách 1"}).json()["id"]
    bid2 = client.post("/api/books", json={"title": "Sách 2"}).json()["id"]
    char = client.post(f"/api/books/{bid1}/characters", json={"name": "Người kể", "tier": "main"}).json()

    # 1. pf_era_mismatch
    client.put(
        f"/api/books/{bid1}/setting_profile",
        json=_full_profile_payload(cultural_sphere="vn_indigenous", temporal_era="contemporary_modern"),
    )
    client.put(
        f"/api/books/{bid1}/setting_profile",
        json=_full_profile_payload(cultural_sphere="east_asian_sinosphere", temporal_era="contemporary_modern"),
    )
    # Bây giờ chuyển sang Trung Hoa + Cận đại, rồi thử khôi phục cultural_sphere về Việt Nam
    client.put(
        f"/api/books/{bid1}/setting_profile",
        json=_full_profile_payload(cultural_sphere="east_asian_sinosphere", temporal_era="early_modern_transitional"),
    )
    vn_edit = next(
        h for h in client.get(f"/api/books/{bid1}/edit_history").json()
        if h["field"] == "cultural_sphere" and h["before"] == "vn_indigenous"
    )
    r = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": vn_edit["id"]})
    assert r.status_code == 400 and r.json().get("code") == "pf_era_mismatch"

    # 2. pf_narr_invalid (người kể cũ đã xóa hẳn)
    client.put(
        f"/api/books/{bid1}/setting_profile",
        json=_full_profile_payload(cultural_sphere="east_asian_sinosphere", temporal_era="contemporary_modern", pov_character_id=char["id"]),
    )
    client.put(
        f"/api/books/{bid1}/setting_profile",
        json=_full_profile_payload(cultural_sphere="east_asian_sinosphere", temporal_era="contemporary_modern", pov_character_id=None),
    )
    narr_edit = next(
        h for h in client.get(f"/api/books/{bid1}/edit_history").json()
        if h["field"] == "pov_character_id" and h["before"] == char["id"]
    )
    client.delete(f"/api/characters/{char['id']}")
    client.post(f"/api/characters/{char['id']}/purge")
    r = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": narr_edit["id"]})
    assert r.status_code == 400 and r.json().get("code") == "pf_narr_invalid"

    # 3. hs_restore_same & hs_restore_trashed
    fact = client.post(f"/api/books/{bid1}/fixed_facts", json={"content": "Gốc"}).json()
    client.put(f"/api/fixed_facts/{fact['id']}", json={"content": "Sửa 1"})
    client.put(f"/api/fixed_facts/{fact['id']}", json={"content": "Gốc"})
    same_edit = next(
        h for h in client.get(f"/api/books/{bid1}/edit_history").json()
        if h["target_table"] == "fixed_fact" and h["field"] == "content" and h["before"] == "Gốc"
    )
    assert same_edit["restore_state"] == "same"
    r = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": same_edit["id"]})
    assert r.status_code == 400 and r.json().get("code") == "hs_restore_same"

    client.delete(f"/api/fixed_facts/{fact['id']}")
    trashed_edit = next(
        h for h in client.get(f"/api/books/{bid1}/edit_history").json()
        if h["target_table"] == "fixed_fact" and h["field"] == "content" and h["before"] == "Gốc"
    )
    assert trashed_edit["restore_state"] == "trashed"
    r = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": trashed_edit["id"]})
    assert r.status_code == 400 and r.json().get("code") == "hs_restore_trashed"

    # 4. hs_restore_parent_gone (cha ở thùng rác và cha đã xóa hẳn)
    p_trash = client.post(f"/api/books/{bid1}/lore_entries", json={"title": "Cha rác"}).json()
    child = client.post(f"/api/books/{bid1}/lore_entries", json={"title": "Con", "parent_id": p_trash["id"]}).json()
    client.put(f"/api/lore_entries/{child['id']}", json={"parent_id": None})
    client.delete(f"/api/lore_entries/{p_trash['id']}")
    parent_edit = next(
        h for h in client.get(f"/api/books/{bid1}/edit_history").json()
        if h["target_table"] == "lore_entry" and h["field"] == "parent_id" and h["before"] == p_trash["id"]
    )
    r = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": parent_edit["id"]})
    assert r.status_code == 400 and r.json().get("code") == "hs_restore_parent_gone"
    client.post(f"/api/lore_entries/{p_trash['id']}/purge")
    r = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": parent_edit["id"]})
    assert r.status_code == 400 and r.json().get("code") == "hs_restore_parent_gone"

    # 5. er_parent_loop & lr_depth (qua cả PUT lẫn POST edit_history/restore)
    l1 = client.post(f"/api/books/{bid1}/lore_entries", json={"title": "T1"}).json()
    l2 = client.post(f"/api/books/{bid1}/lore_entries", json={"title": "T2", "parent_id": l1["id"]}).json()
    l3 = client.post(f"/api/books/{bid1}/lore_entries", json={"title": "T3", "parent_id": l2["id"]}).json()
    l4 = client.post(f"/api/books/{bid1}/lore_entries", json={"title": "T4", "parent_id": l3["id"]}).json()
    client.post(f"/api/books/{bid1}/lore_entries", json={"title": "T5", "parent_id": l4["id"]}).json()
    # Chuyển l1 vào l2 -> er_parent_loop
    r = client.put(f"/api/lore_entries/{l1['id']}", json={"parent_id": l2["id"]})
    assert r.status_code == 400 and r.json().get("code") == "er_parent_loop"
    # Khôi phục parent_id tạo vòng lặp: A con của B -> chuyển A ra gốc -> đặt B con của A -> khôi phục parent_id của A về B -> 400 er_parent_loop
    lb = client.post(f"/api/books/{bid1}/lore_entries", json={"title": "LB"}).json()
    la = client.post(f"/api/books/{bid1}/lore_entries", json={"title": "LA", "parent_id": lb["id"]}).json()
    client.put(f"/api/lore_entries/{la['id']}", json={"parent_id": None})
    client.put(f"/api/lore_entries/{lb['id']}", json={"parent_id": la["id"]})
    loop_edit = next(
        h for h in client.get(f"/api/books/{bid1}/edit_history").json()
        if h["target_table"] == "lore_entry" and h["target_id"] == la["id"] and h["field"] == "parent_id" and h["before"] == lb["id"]
    )
    r = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": loop_edit["id"]})
    assert r.status_code == 400 and r.json().get("code") == "er_parent_loop"
    la_after = next(e for e in client.get(f"/api/books/{bid1}/lore_entries").json() if e["id"] == la["id"])
    assert la_after["parent_id"] is None

    # Chuyển nhánh 2 tầng vào l4 -> lr_depth (cả PUT và restore)
    a = client.post(f"/api/books/{bid1}/lore_entries", json={"title": "A"}).json()
    client.post(f"/api/books/{bid1}/lore_entries", json={"title": "B", "parent_id": a["id"]}).json()
    r = client.put(f"/api/lore_entries/{a['id']}", json={"parent_id": l4["id"]})
    assert r.status_code == 400 and r.json().get("code") == "lr_depth"
    # Restore parent_id gây quá 5 tầng: d5 đang ở tầng 5 (con l4) -> tách ra gốc -> thêm con dưới d5 -> khôi phục về l4 -> 400 lr_depth
    d5 = client.post(f"/api/books/{bid1}/lore_entries", json={"title": "D5", "parent_id": l4["id"]}).json()
    client.put(f"/api/lore_entries/{d5['id']}", json={"parent_id": None})
    client.post(f"/api/books/{bid1}/lore_entries", json={"title": "D5Con", "parent_id": d5["id"]}).json()
    depth_edit = next(
        h for h in client.get(f"/api/books/{bid1}/edit_history").json()
        if h["target_table"] == "lore_entry" and h["target_id"] == d5["id"] and h["field"] == "parent_id" and h["before"] == l4["id"]
    )
    r = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": depth_edit["id"]})
    assert r.status_code == 400 and r.json().get("code") == "lr_depth"
    d5_after = next(e for e in client.get(f"/api/books/{bid1}/lore_entries").json() if e["id"] == d5["id"])
    assert d5_after["parent_id"] is None

    # 6. Dòng của sách khác, của nhân vật, dòng field trống -> 404 er_not_found
    other_fact = client.post(f"/api/books/{bid2}/fixed_facts", json={"content": "S2"}).json()
    client.put(f"/api/fixed_facts/{other_fact['id']}", json={"content": "S2 mới"})
    other_edit = client.get(f"/api/books/{bid2}/edit_history").json()[0]
    r = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": other_edit["id"]})
    assert r.status_code == 404 and r.json().get("code") == "er_not_found"

    # field trống
    create_edit = next(h for h in client.get(f"/api/books/{bid1}/edit_history").json() if h["field"] is None)
    r = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": create_edit["id"]})
    assert r.status_code == 404 and r.json().get("code") == "er_not_found"

    # dòng của nhân vật
    c2 = client.post(f"/api/books/{bid1}/characters", json={"name": "C2", "tier": "main"}).json()
    client.put(f"/api/characters/{c2['id']}", json={"name": "C2 mới"})
    char_edit = client.get(f"/api/characters/{c2['id']}/edit_history").json()[0]
    r = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": char_edit["id"]})
    assert r.status_code == 404 and r.json().get("code") == "er_not_found"

    # restore_state khớp kết quả gọi thật cho trashed và same
    hist = client.get(f"/api/books/{bid1}/edit_history").json()
    for h in hist:
        if h["restore_state"] == "trashed":
            rr = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": h["id"]})
            assert rr.status_code == 400 and rr.json().get("code") == "hs_restore_trashed"
        elif h["restore_state"] == "same":
            rr = client.post(f"/api/books/{bid1}/edit_history/restore", json={"id": h["id"]})
            assert rr.status_code == 400 and rr.json().get("code") == "hs_restore_same"


def test_purge_clears_history_and_list_fields(tmp_path: Path) -> None:
    client, db_path = _make_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách xóa hẳn"}).json()["id"]

    # fixed_fact: xóa hẳn mục id lớn nhất rồi tạo lại -> chỉ còn dòng create mới
    ff = client.post(f"/api/books/{bid}/fixed_facts", json={"content": "Cũ"}).json()
    old_ff_id = ff["id"]
    client.put(f"/api/fixed_facts/{old_ff_id}", json={"content": "Cũ 2"})
    client.delete(f"/api/fixed_facts/{old_ff_id}")
    listed_ff = client.get(f"/api/books/{bid}/fixed_facts?include_deleted=true").json()
    deleted_ff = next(x for x in listed_ff if x["id"] == old_ff_id)
    assert deleted_ff["deleted_at"]
    assert client.post(f"/api/fixed_facts/{old_ff_id}/purge").status_code == 204
    new_ff = client.post(f"/api/books/{bid}/fixed_facts", json={"content": "Mới"}).json()
    ff_hist = [
        h for h in client.get(f"/api/books/{bid}/edit_history").json()
        if h["target_table"] == "fixed_fact" and h["target_id"] == new_ff["id"]
    ]
    assert len(ff_hist) == 1 and ff_hist[0]["action"] == "create"

    # lore_entry cả nhánh: xóa hẳn -> tạo lại -> chỉ còn dòng create mới
    parent = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Nhánh cha"}).json()
    child = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Nhánh con", "parent_id": parent["id"]}).json()
    client.put(f"/api/lore_entries/{child['id']}", json={"content": "Đã sửa"})
    # Kiểm last_edited_at chỉ tính update/restore có field
    entries = client.get(f"/api/books/{bid}/lore_entries").json()
    assert next(e for e in entries if e["id"] == parent["id"])["last_edited_at"] is None
    assert next(e for e in entries if e["id"] == child["id"])["last_edited_at"] is not None

    client.delete(f"/api/lore_entries/{parent['id']}")
    listed_lore = client.get(f"/api/books/{bid}/lore_entries?include_deleted=true").json()
    assert next(e for e in listed_lore if e["id"] == parent["id"])["deleted_at"]
    assert client.post(f"/api/lore_entries/{parent['id']}/purge").status_code == 204
    conn = open_database(db_path)
    try:
        rem = conn.execute(
            "SELECT COUNT(*) FROM author_edit WHERE target_table = 'lore_entry' AND target_id IN (?, ?)",
            (parent["id"], child["id"]),
        ).fetchone()[0]
        assert rem == 0
    finally:
        conn.close()

    # Mục do Biên niên thêm bị hoàn tác ở Sổ đã đổi -> xóa cả lịch sử author_edit và mất chronicle_chapter_*
    conn = open_database(db_path)
    try:
        ch = create_chapter(conn, book_id=bid, number=1, title="Chương 1")
        cv = save_chapter_content(conn, ch["id"], "Nội dung chương 1.")
        cur = conn.execute(
            "INSERT INTO lore_entry (book_id, parent_id, title, content, always_include, author_only, deleted, deleted_with_parent) "
            "VALUES (?, NULL, ?, ?, 0, 0, 0, 0)",
            (bid, "Xóm Bãi Trên", "Mô tả"),
        )
        lid = int(cur.lastrowid)
        lc_id = _insert_ledger_change_in_tx(
            conn,
            cv["id"],
            "lore_entry",
            lid,
            "insert",
            None,
            {
                "id": lid,
                "book_id": bid,
                "parent_id": None,
                "title": "Xóm Bãi Trên",
                "content": "Mô tả",
                "always_include": 0,
                "author_only": 0,
                "deleted": 0,
                "deleted_with_parent": 0,
            },
            origin="summarize",
        )
        author_edit._record_edit(conn, bid, "lore_entry", lid, "update", "Mô tả", "Mô tả 2", field="content")
        conn.commit()
    finally:
        conn.close()

    listed_lore = client.get(f"/api/books/{bid}/lore_entries").json()
    chron_entry = next(e for e in listed_lore if e["id"] == lid)
    assert chron_entry["chronicle_chapter_id"] == ch["id"]
    assert chron_entry["chronicle_chapter_number"] == 1

    # Hoàn tác dòng sổ -> xóa mục và xóa luôn author_edit của mục ấy
    conn = open_database(db_path)
    try:
        undo_ledger_change(conn, lc_id)
        rem = conn.execute(
            "SELECT COUNT(*) FROM author_edit WHERE target_table = 'lore_entry' AND target_id = ?",
            (lid,),
        ).fetchone()[0]
        assert rem == 0
    finally:
        conn.close()
    assert all(e["id"] != lid for e in client.get(f"/api/books/{bid}/lore_entries").json())


def _history(client: TestClient, bid: int, **match) -> list[dict]:
    return [
        h for h in client.get(f"/api/books/{bid}/edit_history").json()
        if all(h[k] == v for k, v in match.items())
    ]


def _restore(client: TestClient, bid: int, edit_id: int):
    return client.post(f"/api/books/{bid}/edit_history/restore", json={"id": edit_id})


def _world_dump(db_path: Path) -> dict[str, list]:
    conn = open_database(db_path)
    try:
        return {
            t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()]
            for t in ("setting_profile", "fixed_fact", "lore_entry", "author_edit", "ledger_change")
        }
    finally:
        conn.close()


def _add_chronicle_entry(db_path: Path, bid: int, title: str, origin: str = "summarize") -> tuple[int, int]:
    """Thêm một mục Sổ thiết lập kèm dòng sổ `insert`, như bước Cập nhật sổ truyện làm."""
    conn = open_database(db_path)
    try:
        ch = create_chapter(conn, book_id=bid, title="Chương thử")
        cv = save_chapter_content(conn, ch["id"], "Nội dung chương.")
        cur = conn.execute(
            "INSERT INTO lore_entry (book_id, parent_id, title, content, always_include, author_only, deleted, deleted_with_parent) "
            "VALUES (?, NULL, ?, 'Mô tả', 0, 0, 0, 0)",
            (bid, title),
        )
        lid = int(cur.lastrowid)
        lc_id = _insert_ledger_change_in_tx(
            conn,
            cv["id"],
            "lore_entry",
            lid,
            "insert",
            None,
            {
                "id": lid,
                "book_id": bid,
                "parent_id": None,
                "title": title,
                "content": "Mô tả",
                "always_include": 0,
                "author_only": 0,
                "deleted": 0,
                "deleted_with_parent": 0,
            },
            origin=origin,
        )
        conn.commit()
        return lid, lc_id
    finally:
        conn.close()


@pytest.mark.parametrize("removed_by", ["purge", "purge_branch", "undo_chronicle"])
def test_reused_lore_id_never_matches_old_parent(tmp_path: Path, removed_by: str) -> None:
    """Mục mới nhận lại id của mục cha đã mất: lịch sử cũ không được trỏ sang mục mới."""
    client, db_path = _make_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách cấp lại id"}).json()["id"]
    kid = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Con"}).json()

    if removed_by == "undo_chronicle":
        old_id, lc_id = _add_chronicle_entry(db_path, bid, "Cha cũ")
    elif removed_by == "purge_branch":
        top = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Ông"}).json()
        old_id = client.post(
            f"/api/books/{bid}/lore_entries", json={"title": "Cha cũ", "parent_id": top["id"]}
        ).json()["id"]
    else:
        old_id = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Cha cũ"}).json()["id"]

    assert client.put(f"/api/lore_entries/{kid['id']}", json={"parent_id": old_id}).status_code == 200
    assert client.put(f"/api/lore_entries/{kid['id']}", json={"parent_id": None}).status_code == 200
    from_old = _history(client, bid, target_id=kid["id"], field="parent_id", before=old_id)[0]
    to_old = _history(client, bid, target_id=kid["id"], field="parent_id", after=old_id)[0]
    assert from_old["before_title"] == "Cha cũ" and to_old["after_title"] == "Cha cũ"

    if removed_by == "undo_chronicle":
        conn = open_database(db_path)
        try:
            undo_ledger_change(conn, lc_id)
        finally:
            conn.close()
    else:
        root_id = top["id"] if removed_by == "purge_branch" else old_id
        assert client.delete(f"/api/lore_entries/{root_id}").status_code in (200, 204)
        assert client.post(f"/api/lore_entries/{root_id}/purge").status_code == 204

    # Thêm mục mới cho tới khi một mục nhận đúng id cũ
    new_ids = [
        client.post(f"/api/books/{bid}/lore_entries", json={"title": f"Mục mới {i}"}).json()["id"]
        for i in range(2)
    ]
    assert old_id in new_ids, "Ca thử phải dựng được id cấp lại"

    rows = {h["id"]: h for h in client.get(f"/api/books/{bid}/edit_history").json()}
    assert rows[from_old["id"]]["before"] is not None and rows[from_old["id"]]["before_title"] is None
    assert rows[to_old["id"]]["after"] is not None and rows[to_old["id"]]["after_title"] is None

    before = _world_dump(db_path)
    r = _restore(client, bid, from_old["id"])
    assert r.status_code == 400 and r.json()["code"] == "hs_restore_parent_gone"
    assert _world_dump(db_path) == before


def test_reused_character_id_never_matches_old_narrator(tmp_path: Path) -> None:
    """Nhân vật mới nhận lại id của người kể đã xóa hẳn: lịch sử cũ không được trỏ sang người mới."""
    client, db_path = _make_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách cấp lại id"}).json()["id"]
    old = client.post(f"/api/books/{bid}/characters", json={"name": "Người kể cũ", "tier": "main"}).json()
    client.put(f"/api/books/{bid}/setting_profile", json=_full_profile_payload(pov_character_id=old["id"]))
    client.put(f"/api/books/{bid}/setting_profile", json=_full_profile_payload(pov_character_id=None))
    from_old = _history(client, bid, field="pov_character_id", before=old["id"])[0]
    to_old = _history(client, bid, field="pov_character_id", after=old["id"])[0]
    client.delete(f"/api/characters/{old['id']}")
    assert client.post(f"/api/characters/{old['id']}/purge").status_code == 204

    new = client.post(f"/api/books/{bid}/characters", json={"name": "Người mới", "tier": "main"}).json()
    assert new["id"] == old["id"], "Ca thử phải dựng được id cấp lại"

    rows = {h["id"]: h for h in client.get(f"/api/books/{bid}/edit_history").json()}
    assert rows[from_old["id"]]["before"] is not None and rows[from_old["id"]]["before_title"] is None
    assert rows[to_old["id"]]["after"] is not None and rows[to_old["id"]]["after_title"] is None

    before = _world_dump(db_path)
    r = _restore(client, bid, from_old["id"])
    assert r.status_code == 400 and r.json()["code"] == "pf_narr_invalid"
    assert _world_dump(db_path) == before


def test_create_lore_entry_rolls_back_when_history_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db_path = _make_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách"}).json()["id"]
    before = _world_dump(db_path)

    def _boom(*args, **kwargs):
        raise RuntimeError("Lỗi ghi lịch sử")

    conn = open_database(db_path)
    try:
        with monkeypatch.context() as m:
            m.setattr(author_edit, "_record_edit", _boom)
            with pytest.raises(RuntimeError):
                create_lore_entry(conn, bid, {"title": "Không được lưu"}, _manual=True)
        assert not conn.in_transaction
    finally:
        conn.close()
    assert _world_dump(db_path) == before


def test_restore_lore_entry_same_trashed_and_restored_from_id(tmp_path: Path) -> None:
    client, db_path = _make_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách"}).json()["id"]
    entry = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Bến Đò", "content": "Gốc"}).json()
    client.put(f"/api/lore_entries/{entry['id']}", json={"content": "Sửa"})
    edit = _history(client, bid, target_id=entry["id"], field="content", before="Gốc")[0]

    # Khôi phục thật: dòng mới mang đúng restored_from_id
    assert _restore(client, bid, edit["id"]).status_code == 200
    newest = _history(client, bid, target_id=entry["id"], field="content")[0]
    assert newest["action"] == "restore" and newest["restored_from_id"] == edit["id"]
    assert (newest["before"], newest["after"]) == ("Sửa", "Gốc")

    # Giống bản đang dùng
    before = _world_dump(db_path)
    r = _restore(client, bid, edit["id"])
    assert r.status_code == 400 and r.json()["code"] == "hs_restore_same"
    assert _world_dump(db_path) == before

    # Đang ở thùng rác
    client.delete(f"/api/lore_entries/{entry['id']}")
    before = _world_dump(db_path)
    r = _restore(client, bid, newest["id"])
    assert r.status_code == 400 and r.json()["code"] == "hs_restore_trashed"
    assert _world_dump(db_path) == before


def test_lore_list_fields_ignore_trash_and_other_origins(tmp_path: Path) -> None:
    client, db_path = _make_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách"}).json()["id"]

    def _entry(lid: int) -> dict:
        return next(e for e in client.get(f"/api/books/{bid}/lore_entries").json() if e["id"] == lid)

    # Bỏ vào thùng rác rồi lấy lại không phải là một lần sửa
    lid = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Bến Đò"}).json()["id"]
    client.delete(f"/api/lore_entries/{lid}")
    client.post(f"/api/lore_entries/{lid}/undelete")
    assert _entry(lid)["last_edited_at"] is None
    client.put(f"/api/lore_entries/{lid}", json={"content": "Có chữ"})
    edited_at = _entry(lid)["last_edited_at"]
    assert edited_at
    client.delete(f"/api/lore_entries/{lid}")
    client.post(f"/api/lore_entries/{lid}/undelete")
    assert _entry(lid)["last_edited_at"] == edited_at

    # Chỉ dòng sổ do Biên niên thêm mới cho số chương
    by_chronicle, _ = _add_chronicle_entry(db_path, bid, "Do Biên niên")
    by_other, _ = _add_chronicle_entry(db_path, bid, "Nguồn khác", origin="proposal")
    assert _entry(by_chronicle)["chronicle_chapter_id"] and _entry(by_chronicle)["chronicle_chapter_number"]
    assert _entry(by_other)["chronicle_chapter_id"] is None
    assert _entry(by_other)["chronicle_chapter_number"] is None


def test_restore_rejects_rows_of_other_book_for_every_table(tmp_path: Path) -> None:
    client, db_path = _make_client(tmp_path)
    bid1 = client.post("/api/books", json={"title": "Sách 1"}).json()["id"]
    bid2 = client.post("/api/books", json={"title": "Sách 2"}).json()["id"]
    client.put(f"/api/books/{bid2}/setting_profile", json=_full_profile_payload())
    client.put(f"/api/books/{bid2}/setting_profile", json=_full_profile_payload(world_rule_mode=None))
    entry = client.post(f"/api/books/{bid2}/lore_entries", json={"title": "Mục", "content": "Gốc"}).json()
    client.put(f"/api/lore_entries/{entry['id']}", json={"content": "Sửa"})

    before = _world_dump(db_path)
    for edit in (
        _history(client, bid2, target_table="setting_profile", field="world_rule_mode")[0],
        _history(client, bid2, target_table="lore_entry", field="content")[0],
    ):
        assert edit["restore_state"] == "ok"
        r = _restore(client, bid1, edit["id"])
        assert r.status_code == 404 and r.json()["code"] == "er_not_found"
        assert _world_dump(db_path) == before


def test_lore_list_ignores_reused_id_from_purged_chronicle_entry(tmp_path: Path) -> None:
    """5.0.1: Mục biên niên bị xóa hẳn rồi tác giả tạo mục mới trùng id không được gắn nhãn Biên niên thêm."""
    client, db_path = _make_client(tmp_path)
    bid = client.post("/api/books", json={"title": "Sách"}).json()["id"]

    old_id, _ = _add_chronicle_entry(db_path, bid, "Mục biên niên cũ")
    old_row = next(e for e in client.get(f"/api/books/{bid}/lore_entries").json() if e["id"] == old_id)
    assert old_row["chronicle_chapter_id"] is not None
    assert old_row["chronicle_chapter_number"] is not None

    assert client.delete(f"/api/lore_entries/{old_id}").status_code == 204
    assert client.post(f"/api/lore_entries/{old_id}/purge").status_code == 204

    new_entry = client.post(
        f"/api/books/{bid}/lore_entries",
        json={"title": "Mục tác giả mới", "content": "Nội dung mới"},
    ).json()
    assert new_entry["id"] == old_id

    fetched = next(e for e in client.get(f"/api/books/{bid}/lore_entries").json() if e["id"] == new_entry["id"])
    assert fetched["chronicle_chapter_id"] is None
    assert fetched["chronicle_chapter_number"] is None
