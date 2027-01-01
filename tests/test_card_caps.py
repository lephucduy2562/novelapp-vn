"""Bộ kiểm thử GD6-NV09b: trần thẻ gấp đôi, vượt trần chỉ cảnh báo và chuỗi giao diện characters.js."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.world import (
    accept_proposal,
    create_character,
    list_characters,
    update_character,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_CHARACTERS_JS_PATH = _REPO_ROOT / "web" / "js" / "characters.js"
_SAMPLE_PW = "Mật-khẩu-thử-123"


def _make_auth_client(tmp_path: Path) -> TestClient:
    client = TestClient(
        create_app(
            tmp_path / "novelapp.db",
            config_path=tmp_path / "config.toml",
        )
    )
    res = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert res.status_code == 204
    return client


def test_card_caps_main_under_exact_and_over_saves_with_warnings(tmp_path: Path) -> None:
    """main: identity 1.400 và đúng 1.500 không cảnh báo; 1.600 lưu đủ DB và có card_warnings."""
    conn = open_database(tmp_path / "caps_main.db")
    try:
        book_id = int(create_book(conn, "Sách trần main")["id"])

        under = create_character(
            conn,
            book_id,
            {"name": "Lan Dưới", "tier": "main", "core_json": {"identity": "a" * 1400}},
        )
        assert under["card_warnings"] == []

        exact = create_character(
            conn,
            book_id,
            {"name": "Lan Đúng", "tier": "main", "core_json": {"identity": "b" * 1500}},
        )
        assert exact["card_warnings"] == []

        over = create_character(
            conn,
            book_id,
            {"name": "Lan Vượt", "tier": "main", "core_json": {"identity": "c" * 1600}},
        )
        assert over["card_warnings"] == [{"field": "identity", "chars": 1600, "cap": 1500}]
        stored = [c for c in list_characters(conn, book_id) if c["id"] == over["id"]][0]
        assert len(stored["core_json"]["identity"]) == 1600
        assert stored["core_json"]["identity"] == "c" * 1600
    finally:
        conn.close()


def test_card_caps_looks_and_both_over_warning_order(tmp_path: Path) -> None:
    """Ngoại hình nữ main 2.600 -> appearance warning; cùng vượt backstory -> theo thứ tự TOML."""
    conn = open_database(tmp_path / "caps_looks.db")
    try:
        book_id = int(create_book(conn, "Sách ngoại hình")["id"])
        ch = create_character(
            conn,
            book_id,
            {
                "name": "Mai",
                "tier": "main",
                "gender": "female",
                "core_json": {"identity": "Người chính", "appearance": "x" * 2600},
            },
        )
        assert ch["card_warnings"] == [{"field": "appearance", "chars": 2600, "cap": 2500}]

        both = update_character(
            conn,
            int(ch["id"]),
            {"core_json": {"backstory": "y" * 2100}},
        )
        assert both["card_warnings"] == [
            {"field": "appearance", "chars": 2600, "cap": 2500},
            {"field": "backstory", "chars": 2100, "cap": 2000},
        ]
    finally:
        conn.close()


def test_card_caps_support_extra_and_tier_downgrade(tmp_path: Path) -> None:
    """support 1.100, extra 401 và hạ main 1.200 xuống support đều lưu được kèm cảnh báo đúng trần."""
    conn = open_database(tmp_path / "caps_tiers.db")
    try:
        book_id = int(create_book(conn, "Sách ba hạng")["id"])

        sup = create_character(
            conn,
            book_id,
            {"name": "Phụ", "tier": "support", "core_json": {"identity": "s" * 1100}},
        )
        assert len(sup["core_json"]["identity"]) == 1100
        assert sup["card_warnings"] == [{"field": "identity", "chars": 1100, "cap": 1000}]

        ext = create_character(
            conn,
            book_id,
            {"name": "Thoáng", "tier": "extra", "core_json": {"snapshot": "e" * 401}},
        )
        assert len(ext["core_json"]["snapshot"]) == 401
        assert ext["card_warnings"] == [{"field": "snapshot", "chars": 401, "cap": 400}]

        main_ch = create_character(
            conn,
            book_id,
            {"name": "Hạ Hạng", "tier": "main", "core_json": {"identity": "m" * 1200}},
        )
        assert main_ch["card_warnings"] == []

        downgraded = update_character(
            conn,
            int(main_ch["id"]),
            {"tier": "support"},
        )
        assert downgraded["tier"] == "support"
        assert len(downgraded["core_json"]["identity"]) == 1200
        assert downgraded["card_warnings"] == [{"field": "identity", "chars": 1200, "cap": 1000}]
    finally:
        conn.close()


def test_card_caps_api_post_put_and_accept_proposal_over_cap(tmp_path: Path) -> None:
    """API POST/PUT với identity 1.600 đều thành công kèm card_warnings; accept_proposal vượt trần nhận được."""
    client = _make_auth_client(tmp_path)
    book_id = int(client.post("/api/books", json={"title": "Sách API"}).json()["id"])

    # POST vượt trần -> 201 + card_warnings
    res_post = client.post(
        f"/api/books/{book_id}/characters",
        json={
            "name": "Hùng",
            "tier": "main",
            "core_json": {"identity": "h" * 1600},
        },
    )
    assert res_post.status_code == 201
    post_body = res_post.json()
    assert len(post_body["core_json"]["identity"]) == 1600
    assert post_body["card_warnings"] == [{"field": "identity", "chars": 1600, "cap": 1500}]

    # PUT (gồm mô phỏng nhận từ Đề xuất thẻ rồi lưu) vượt trần -> 200 + card_warnings
    res_put_init = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Tâm", "tier": "main", "core_json": {"identity": "Ngắn"}},
    )
    assert res_put_init.status_code == 201
    tam_id = int(res_put_init.json()["id"])

    res_put = client.put(
        f"/api/characters/{tam_id}",
        json={"core_json": {"identity": "t" * 1600}},
    )
    assert res_put.status_code == 200
    put_body = res_put.json()
    assert len(put_body["core_json"]["identity"]) == 1600
    assert put_body["card_warnings"] == [{"field": "identity", "chars": 1600, "cap": 1500}]

    # accept_proposal đổi thẻ lõi làm lõi vượt trần -> nhận được, core_json có giá trị mới
    ch = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 1"}).json()
    ver = client.post(
        f"/api/chapters/{ch['id']}/chapter_versions",
        json={"content": "Tâm bước vào phòng."},
    ).json()

    conn = open_database(client.app.state.database_path)
    try:
        cur = conn.execute(
            "INSERT INTO proposal ("
            "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
            ") VALUES (?, ?, 'core_change', ?, ?, 'pending', '2026-11-17T10:00:00Z')",
            (
                book_id,
                ver["id"],
                tam_id,
                json.dumps(
                    {
                        "field": "backstory",
                        "from": "",
                        "to": "Quá khứ mới",
                        "change_reason": "Bổ sung",
                        "evidence_story_event_ids": [],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        prop_id = int(cur.lastrowid)
        conn.commit()

        acc = accept_proposal(conn, prop_id, {"value": "q" * 2100})
        assert acc["status"] == "accepted"
        tam_row = [c for c in list_characters(conn, book_id) if c["id"] == tam_id][0]
        assert tam_row["core_json"]["backstory"] == "q" * 2100
    finally:
        conn.close()


def test_characters_js_never_asks_to_shorten_before_saving() -> None:
    """Vượt mức nên có chỉ nhắc ở bộ đếm (test_over_cap_only_warns_and_still_saves), không chặn việc lưu."""
    js_text = _CHARACTERS_JS_PATH.read_text(encoding="utf-8")
    assert "rút gọn trước khi lưu" not in js_text
