"""Kiểm thử thẻ nhân vật kiểu mới GĐ6-NV02: ngày truyện hiện tại, lịch sử lõi, quy tắc ứng xử, mục tiêu, trạng thái, quan hệ và nhãn topic."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any
import unicodedata

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.storage.database import open_database
from app.storage.library import (
    create_book,
    create_chapter,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    create_character,
    create_character_goal,
    create_relation,
    create_state_row,
    get_current_story_day,
    list_character_core_versions,
    update_character,
)

_SAMPLE_PW = "Mật-khẩu-thử-123"


def _make_auth_client(tmp_path: Path) -> TestClient:
    """Tạo TestClient và đăng nhập phiên quản trị thử nghiệm."""
    client = TestClient(
        create_app(
            tmp_path / "novelapp.db",
            config_path=tmp_path / "config.toml",
        )
    )
    res = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert res.status_code == 204
    return client


def _insert_scene(
    connection: sqlite3.Connection,
    *,
    chapter_id: int,
    chapter_version_id: int,
    scene_index: int = 1,
    story_day: int | None = None,
) -> int:
    certainty = "exact" if story_day is not None else "unknown"
    cur = connection.execute(
        "INSERT INTO scene ("
        "chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
        "is_flashback, time_of_day, location, pov_character_id, present_json, "
        "summary, hanging, created_at"
        ") VALUES (?, ?, ?, ?, ?, 0, 'morning', 'Sân ga', NULL, '[]', 'Tóm tắt', '', '2026-01-01T00:00:00Z')",
        (chapter_id, chapter_version_id, scene_index, story_day, certainty),
    )
    connection.commit()
    return int(cur.lastrowid)


def _set_summarized_version(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int | None,
) -> None:
    connection.execute(
        "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
        (chapter_version_id, chapter_id),
    )
    connection.commit()


def _create_char_via_api(
    client: TestClient,
    book_id: int,
    name: str,
    tier: str = "main",
    core_json: dict[str, str] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": name,
        "tier": tier,
    }
    if core_json is not None:
        payload["core_json"] = core_json
    res = client.post(f"/api/books/{book_id}/characters", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


# ---------------------------------------------------------------------------
# 1. Ngày truyện hiện tại (get_current_story_day)
# ---------------------------------------------------------------------------


def test_current_story_day_empty_book_returns_none(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Sách trống")
        assert get_current_story_day(conn, int(book["id"])) is None
        with pytest.raises(LookupError):
            get_current_story_day(conn, 99999)
    finally:
        conn.close()


def test_current_story_day_max_chapter_end_and_scene_day(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Biên niên")
        ch1 = create_chapter(conn, int(book["id"]), "Chương 1")
        update_chapter_story_days(conn, int(ch1["id"]), 1, 3)
        ver1 = save_chapter_content(conn, int(ch1["id"]), "Bản 1")
        _set_summarized_version(conn, int(ch1["id"]), int(ver1["id"]))
        _insert_scene(conn, chapter_id=int(ch1["id"]), chapter_version_id=int(ver1["id"]), story_day=5)
        assert get_current_story_day(conn, int(book["id"])) == 5

        ch2 = create_chapter(conn, int(book["id"]), "Chương 2")
        update_chapter_story_days(conn, int(ch2["id"]), 6, 8)
        assert get_current_story_day(conn, int(book["id"])) == 8
    finally:
        conn.close()


def test_current_story_day_ignores_stale_scene_version(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Phiên bản cũ")
        ch1 = create_chapter(conn, int(book["id"]), "Chương 1")
        update_chapter_story_days(conn, int(ch1["id"]), 2, 4)
        ver_old = save_chapter_content(conn, int(ch1["id"]), "Bản cũ")
        ver_new = save_chapter_content(conn, int(ch1["id"]), "Bản mới")
        _insert_scene(
            conn,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(ver_old["id"]),
            scene_index=1,
            story_day=99,
        )
        # Khi chưa có summarized_chapter_version_id: bỏ qua scene
        assert get_current_story_day(conn, int(book["id"])) == 4

        # Khi trỏ sang ver_new thì scene ở ver_old vẫn bị bỏ qua
        _set_summarized_version(conn, int(ch1["id"]), int(ver_new["id"]))
        _insert_scene(
            conn,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(ver_new["id"]),
            scene_index=1,
            story_day=6,
        )
        assert get_current_story_day(conn, int(book["id"])) == 6
    finally:
        conn.close()


def test_current_story_day_ignores_deleted_chapters(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Thùng rác")
        ch1 = create_chapter(conn, int(book["id"]), "Chương giữ")
        update_chapter_story_days(conn, int(ch1["id"]), 1, 4)

        ch2 = create_chapter(conn, int(book["id"]), "Chương xóa")
        update_chapter_story_days(conn, int(ch2["id"]), 10, 12)
        ver2 = save_chapter_content(conn, int(ch2["id"]), "Nội dung xóa")
        _set_summarized_version(conn, int(ch2["id"]), int(ver2["id"]))
        _insert_scene(conn, chapter_id=int(ch2["id"]), chapter_version_id=int(ver2["id"]), story_day=15)

        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (int(ch2["id"]),))
        conn.commit()
        assert get_current_story_day(conn, int(book["id"])) == 4
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Lịch sử lõi character_core_version
# ---------------------------------------------------------------------------


def test_create_character_records_core_versions_for_populated_keys(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Sách A")
        ch1 = create_chapter(conn, int(book["id"]), "Chương 1")
        update_chapter_story_days(conn, int(ch1["id"]), 1, 7)

        char = create_character(
            conn,
            int(book["id"]),
            {
                "name": "Minh",
                "tier": "main",
                "core_json": {
                    "identity": "Thợ rèn làng Đông",
                    "inner_nature": "Chuộc lại lò rèn",
                    "appearance": "",
                },
            },
        )
        versions = list_character_core_versions(conn, int(char["id"]))
        assert len(versions) == 2
        by_key = {row["field"]: row for row in versions}
        assert set(by_key.keys()) == {"identity", "inner_nature"}
        for row in versions:
            assert row["source"] == "manual"
            assert row["confirmed"] == 1
            assert row["chapter_version_id"] is None
            assert row["valid_from_day"] == 7
    finally:
        conn.close()


def test_update_character_records_only_changed_core_keys(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Sách B")
        char = create_character(
            conn,
            int(book["id"]),
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {
                    "identity": "Thủ thư trường huyện",
                    "inner_nature": "Tìm cuốn gia phả thất lạc",
                },
            },
        )
        before = list_character_core_versions(conn, int(char["id"]))
        assert len(before) == 2

        update_character(
            conn,
            int(char["id"]),
            {
                "core_json": {
                    "identity": "Thủ thư trường huyện",
                    "inner_nature": "Bảo vệ kho sách trước trận lụt",
                }
            },
        )
        after = list_character_core_versions(conn, int(char["id"]))
        assert len(after) == 3
        assert after[-1]["field"] == "inner_nature"
        assert after[-1]["value"] == "Bảo vệ kho sách trước trận lụt"
    finally:
        conn.close()


def test_update_character_identical_core_json_records_zero_versions(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Sách C")
        nfc_identity = unicodedata.normalize("NFC", "Bác sĩ trực đêm")
        nfd_identity = unicodedata.normalize("NFD", "Bác sĩ trực đêm")
        char = create_character(
            conn,
            int(book["id"]),
            {
                "name": "Hải",
                "tier": "support",
                "core_json": {"identity": nfc_identity},
            },
        )
        assert len(list_character_core_versions(conn, int(char["id"]))) == 1

        update_character(
            conn,
            int(char["id"]),
            {"core_json": {"identity": nfd_identity}},
        )
        assert len(list_character_core_versions(conn, int(char["id"]))) == 1
    finally:
        conn.close()


def test_update_character_clears_core_key_records_empty_value(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Sách D")
        char = create_character(
            conn,
            int(book["id"]),
            {
                "name": "Tùng",
                "tier": "support",
                "core_json": {"identity": "Lái đò", "inner_nature": "Lên tỉnh"},
            },
        )
        update_character(
            conn,
            int(char["id"]),
            {"core_json": {"identity": "Lái đò", "inner_nature": ""}},
        )
        versions = list_character_core_versions(conn, int(char["id"]))
        assert len(versions) == 3
        cleared = versions[-1]
        assert cleared["field"] == "inner_nature"
        assert cleared["value"] == ""
    finally:
        conn.close()


def test_core_version_uses_story_day_and_rollbacks_on_error(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Sách E")
        ch1 = create_chapter(conn, int(book["id"]), "Chương 1")
        update_chapter_story_days(conn, int(ch1["id"]), 4, 9)

        # Tạo lỗi khóa không thuộc bậc extra: không được để sót character hay lịch sử
        with pytest.raises(ValueError):
            create_character(
                conn,
                int(book["id"]),
                {
                    "name": "Người qua đường",
                    "tier": "extra",
                    "core_json": {"identity": "X"},
                },
            )
        count_rows = conn.execute("SELECT COUNT(*) FROM character_core_version").fetchone()[0]
        assert count_rows == 0

        # Sửa nhân vật có cập nhật valid_from_day = 9, và lỗi khóa lạ ở bậc support thì rollback hết
        char = create_character(
            conn,
            int(book["id"]),
            {
                "name": "Bình",
                "tier": "support",
                "core_json": {"identity": "Thư ký"},
            },
        )
        with pytest.raises(ValueError):
            update_character(
                conn,
                int(char["id"]),
                {
                    "core_json": {"identity": "Thư ký mới", "unknown_field": "X"},
                },
            )
        versions = list_character_core_versions(conn, int(char["id"]))
        assert len(versions) == 1
        assert versions[0]["value"] == "Thư ký"
        assert versions[0]["valid_from_day"] == 9
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. API character_goals, state_rows, relations, character_core_versions
# ---------------------------------------------------------------------------


def test_api_character_goals_create_list_newest_first(tmp_path: Path) -> None:
    client = _make_auth_client(tmp_path)
    book = client.post("/api/books", json={"title": "Mục tiêu"}).json()
    char = _create_char_via_api(client, book["id"], "Ngọc", tier="main")

    g1 = client.post(
        f"/api/characters/{char['id']}/character_goals",
        json={"content": "Trả hết nợ cho tiệm vàng"},
    )
    g2 = client.post(
        f"/api/characters/{char['id']}/character_goals",
        json={"content": "Đưa em trai vào đại học", "opened_chapter_number": 3},
    )
    assert g1.status_code == 201
    assert g2.status_code == 201

    listed = client.get(f"/api/characters/{char['id']}/character_goals").json()
    assert [row["id"] for row in listed] == [g2.json()["id"], g1.json()["id"]]
    assert listed[0]["opened_chapter_number"] == 3


def test_api_character_goals_close_all_statuses_and_reclose_400(tmp_path: Path) -> None:
    client = _make_auth_client(tmp_path)
    book = client.post("/api/books", json={"title": "Đóng mục tiêu"}).json()
    char = _create_char_via_api(client, book["id"], "Phong", tier="main")

    for idx, status_val in enumerate(["achieved", "failed", "abandoned"], start=1):
        created = client.post(
            f"/api/characters/{char['id']}/character_goals",
            json={"content": f"Mục tiêu {idx}"},
        ).json()
        res_close = client.put(
            f"/api/character_goals/{created['id']}",
            json={"status": status_val, "closed_chapter_number": idx + 2},
        )
        assert res_close.status_code == 200
        assert res_close.json()["status"] == status_val
        assert res_close.json()["closed_chapter_number"] == idx + 2

        # Đóng lần 2 phải báo lỗi 400
        res_again = client.put(
            f"/api/character_goals/{created['id']}",
            json={"status": "achieved"},
        )
        assert res_again.status_code == 400

    # Đóng với status sai phải báo 400
    g_bad = client.post(
        f"/api/characters/{char['id']}/character_goals",
        json={"content": "Mục tiêu thử"},
    ).json()
    assert (
        client.put(
            f"/api/character_goals/{g_bad['id']}",
            json={"status": "paused"},
        ).status_code
        == 400
    )


def test_api_state_rows_list_and_pin_unpin(tmp_path: Path) -> None:
    db_path = tmp_path / "novelapp.db"
    client = _make_auth_client(tmp_path)
    book = client.post("/api/books", json={"title": "Trạng thái"}).json()
    char = _create_char_via_api(client, book["id"], "Quân", tier="main")

    conn = open_database(db_path)
    try:
        sr_open = create_state_row(
            conn,
            int(book["id"]),
            {
                "subject_character_id": char["id"],
                "attr_key": "mood",
                "value": "Cảnh giác vì mới mất chìa khóa",
                "from_chapter_number": 1,
                "pinned": 0,
            },
        )
        create_state_row(
            conn,
            int(book["id"]),
            {
                "subject_character_id": char["id"],
                "attr_key": "location",
                "value": "Nhà cũ",
                "from_chapter_number": 1,
                "to_chapter_number": 2,
            },
        )
    finally:
        conn.close()

    listed = client.get(f"/api/characters/{char['id']}/state_rows").json()
    assert [r["id"] for r in listed] == [sr_open["id"]]
    assert listed[0]["pinned"] == 0

    res_pin = client.put(f"/api/state_rows/{sr_open['id']}", json={"pinned": 1})
    assert res_pin.status_code == 200
    assert res_pin.json()["pinned"] == 1

    res_unpin = client.put(f"/api/state_rows/{sr_open['id']}", json={"pinned": 0})
    assert res_unpin.status_code == 200
    assert res_unpin.json()["pinned"] == 0

    assert client.put(f"/api/state_rows/{sr_open['id']}", json={"pinned": 2}).status_code == 400
    assert (
        client.put(f"/api/state_rows/{sr_open['id']}", json={"value": "Sửa lậu"}).status_code
        == 400
    )


def test_api_relations_list_includes_to_character_name(tmp_path: Path) -> None:
    db_path = tmp_path / "novelapp.db"
    client = _make_auth_client(tmp_path)
    book = client.post("/api/books", json={"title": "Quan hệ"}).json()
    c_lan = _create_char_via_api(client, book["id"], "Lan", tier="main")
    c_khoa = _create_char_via_api(client, book["id"], "Khoa", tier="main")

    conn = open_database(db_path)
    try:
        create_relation(
            conn,
            int(book["id"]),
            {
                "from_character_id": c_lan["id"],
                "to_character_id": c_khoa["id"],
                "bond_role": "Đối thủ",
                "note": "Nghi ngờ đã giấu thư",
                "from_chapter_number": 1,
            },
        )
        # Quan hệ chiều ngược lại và quan hệ đã đóng không nằm trong danh sách của Lan
        create_relation(
            conn,
            int(book["id"]),
            {
                "from_character_id": c_khoa["id"],
                "to_character_id": c_lan["id"],
                "bond_role": "Bạn thân",
                "note": "Âm thầm bảo vệ",
                "from_chapter_number": 1,
            },
        )
        create_relation(
            conn,
            int(book["id"]),
            {
                "from_character_id": c_lan["id"],
                "to_character_id": c_khoa["id"],
                "bond_role": "",
                "note": "Chuyện cũ đã qua",
                "from_chapter_number": 1,
                "to_chapter_number": 2,
            },
        )
    finally:
        conn.close()

    rels = client.get(f"/api/characters/{c_lan['id']}/relations").json()
    assert len(rels) == 1
    assert rels[0]["to_character_id"] == c_khoa["id"]
    assert rels[0]["to_character_name"] == "Khoa"
    assert rels[0]["bond_role"] == "Đối thủ"


def test_api_character_core_versions_list_newest_first(tmp_path: Path) -> None:
    client = _make_auth_client(tmp_path)
    book = client.post("/api/books", json={"title": "Lịch sử lõi"}).json()
    char = _create_char_via_api(
        client,
        book["id"],
        "Sơn",
        tier="main",
        core_json={"identity": "Phóng viên tập sự"},
    )
    assert (
        client.put(
            f"/api/characters/{char['id']}",
            json={"core_json": {"identity": "Phóng viên điều tra"}},
        ).status_code
        == 200
    )

    versions = client.get(f"/api/characters/{char['id']}/character_core_versions").json()
    assert len(versions) == 2
    assert versions[0]["id"] > versions[1]["id"]
    assert versions[0]["value"] == "Phóng viên điều tra"
    assert versions[1]["value"] == "Phóng viên tập sự"


def test_api_ledger_endpoints_missing_ids_return_404(tmp_path: Path) -> None:
    client = _make_auth_client(tmp_path)
    missing_calls = [
        ("GET", "/api/characters/99999/character_goals", None),
        ("POST", "/api/characters/99999/character_goals", {"content": "Mục tiêu"}),
        ("PUT", "/api/character_goals/99999", {"status": "achieved"}),
        ("GET", "/api/characters/99999/state_rows", None),
        ("PUT", "/api/state_rows/99999", {"pinned": 1}),
        ("GET", "/api/characters/99999/relations", None),
        ("GET", "/api/characters/99999/character_core_versions", None),
    ]
    for method, url, payload in missing_calls:
        if payload is not None:
            res = client.request(method, url, json=payload)
        else:
            res = client.request(method, url)
        assert res.status_code == 404, f"{method} {url} trả {res.status_code}"
