"""Kiểm tra máy chủ khu Nhân vật theo tiêu chí X1 của GD8b-NV05."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3
import shutil

import pytest
from fastapi.testclient import TestClient

from tests.test_book_overview import _setup_authed_client
from app.storage.database import apply_migrations, open_database
from app.storage import create_book, create_chapter, save_chapter_content
from app.world import create_character




def _make_client(tmp_path: Path) -> tuple[TestClient, Path]:
    client, db_path, _ = _setup_authed_client(tmp_path)
    return client, db_path


def _table_columns(connection: sqlite3.Connection, table_name: str) -> set[str]:
    return {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table_name})")}


def test_migration_052_creates_author_edit_on_051_database(tmp_path: Path) -> None:
    """Nâng một DB có dữ liệu nhân vật từ lược đồ 051 và giữ toàn vẹn."""
    migrations_dir = Path("app/storage/migrations")
    old_migrations = tmp_path / "migrations_051"
    old_migrations.mkdir()
    for migration_path in sorted(migrations_dir.glob("*.sql")):
        if not migration_path.name.startswith(("052_", "053_", "054_", "055_", "056_")):
            (old_migrations / migration_path.name).write_text(
                migration_path.read_text(encoding="utf-8"), encoding="utf-8"
            )

    db_path = tmp_path / "from_051.db"
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(Path("app/storage/schema.sql").read_text(encoding="utf-8"))
    apply_migrations(connection, migrations_dir=old_migrations)
    assert connection.execute("PRAGMA user_version").fetchone()[0] == 51
    # Ghi thẳng bằng SQL: hàm của app đọc cột book.setup_status, lược đồ 051 chưa có.
    book_id = connection.execute(
        "INSERT INTO book (title, created_at, updated_at) VALUES ('Trước khi nâng cấp', '2026', '2026')"
    ).lastrowid
    person = {
        "id": connection.execute(
            "INSERT INTO character (book_id, name) VALUES (?, 'Hồng')",
            (book_id,),
        ).lastrowid
    }
    connection.commit()
    connection.close()

    connection = open_database(db_path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 56
        assert connection.execute("SELECT name FROM character WHERE id=?", (person["id"],)).fetchone()[0] == "Hồng"
        assert {"id", "book_id", "target_table", "target_id", "field", "action", "before_json", "after_json", "restored_from_id", "created_at"} <= _table_columns(connection, "author_edit")
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_character_area_read_apis_return_expected_shapes_and_do_not_write(tmp_path: Path) -> None:
    """Các API chỉ đọc trả cấu trúc đúng và không làm đổi DB."""
    client, db_path = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Sách thử"}).json()
    character = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "An", "tier": "main"},
    ).json()
    before = hashlib.sha256(db_path.read_bytes()).hexdigest()
    presence = client.get(f"/api/books/{book['id']}/character_presence")
    impact = client.get(f"/api/characters/{character['id']}/impact")
    history = client.get(f"/api/characters/{character['id']}/edit_history")
    after = hashlib.sha256(db_path.read_bytes()).hexdigest()
    assert presence.status_code == 200
    assert set(presence.json()) >= {"chapters", "marks"}
    assert impact.status_code == 200
    assert set(impact.json()) >= {"items", "written_chapter_numbers", "next_chapter_number"}
    assert history.status_code == 200
    assert isinstance(history.json(), list)
    assert before == after


def test_character_state_row_manual_write_is_available_from_character_route(tmp_path: Path) -> None:
    """Ghi trạng thái thủ công theo đường API mới."""
    client, _ = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Trạng thái"}).json()
    character = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Bình", "tier": "main"},
    ).json()
    response = client.post(
        f"/api/characters/{character['id']}/state_rows",
        json={"attr_key": "mood", "value": "Bình tĩnh"},
    )
    assert response.status_code == 201
    assert response.json()["source"] == "manual"


def test_book_proposals_route_is_book_scoped(tmp_path: Path) -> None:
    """Danh sách đề xuất theo sách trả thành công và có khuôn danh sách."""
    client, _ = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Đề xuất"}).json()
    response = client.get(f"/api/books/{book['id']}/proposals")
    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_character_edit_history_restore_endpoint_rejects_missing_record(tmp_path: Path) -> None:
    """Đường khôi phục lịch sử trả lỗi rõ ràng khi bản ghi không tồn tại."""
    client, _ = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Lịch sử"}).json()
    character = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Chi", "tier": "main"},
    ).json()
    response = client.post(
        f"/api/characters/{character['id']}/edit_history/restore",
        json={"source": "author_edit", "id": 999999},
    )
    assert response.status_code in {400, 404}


def test_author_edit_history_records_profile_changes_and_restores_in_both_directions(tmp_path: Path) -> None:
    """Tạo, sửa hồ sơ và khôi phục tạo các dòng lịch sử đúng dữ liệu DB."""
    client, db_path = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Lịch sử sửa"}).json()
    character = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Hà", "tier": "main", "core_json": {"identity": "Thợ may"}},
    ).json()
    character_id = character["id"]
    edit_history_url = f"/api/characters/{character_id}/edit_history"
    assert isinstance(client.get(edit_history_url).json(), list)

    renamed = client.put(f"/api/characters/{character_id}", json={"name": "Hà mới"})
    assert renamed.status_code == 200
    updated = client.put(
        f"/api/characters/{character_id}",
        json={"core_json": {"identity": "Thợ may ở bến sông"}},
    )
    assert updated.status_code == 200

    history = client.get(edit_history_url).json()
    assert len(history) >= 2
    assert history[0]["who"] == "author"
    assert history[0]["field"] == "identity"
    assert history[0]["before"] == "Thợ may"
    assert history[0]["after"] == "Thợ may ở bến sông"
    assert history[0]["source"] == "author_edit"

    restored = client.post(
        f"{edit_history_url}/restore",
        json={"source": history[0]["source"], "id": history[0]["id"]},
    )
    assert restored.status_code == 200
    assert restored.json()["core_json"]["identity"] == "Thợ may"
    assert client.get(edit_history_url).json()[0]["who"] == "restore"

    undo_row = client.get(edit_history_url).json()[0]
    undone = client.post(
        f"{edit_history_url}/restore",
        json={"source": undo_row["source"], "id": undo_row["id"]},
    )
    assert undone.status_code == 200
    assert undone.json()["core_json"]["identity"] == "Thợ may ở bến sông"

    connection = open_database(db_path)
    try:
        rows = connection.execute(
            "SELECT action, field, before_json, after_json FROM author_edit "
            "WHERE target_table = 'character' AND target_id = ? ORDER BY id",
            (character_id,),
        ).fetchall()
        assert any(row["action"] == "create" for row in rows)
        assert any(row["action"] == "update" and row["field"] == "name" for row in rows)
        assert any(row["action"] == "restore" for row in rows)
        assert [row["action"] for row in rows] == ["create", "update", "update", "restore", "restore"]
        assert rows[-1]["after_json"] == rows[2]["after_json"]
        assert rows[-2]["after_json"] == rows[2]["before_json"]
        assert json.loads(connection.execute("SELECT core_json FROM character WHERE id=?", (character_id,)).fetchone()[0]) == updated.json()["core_json"]
    finally:
        connection.close()


def test_character_presence_returns_shape_and_excludes_deleted_chapters(tmp_path: Path) -> None:
    """Presence trả cấu trúc và dấu chương còn hoạt động; chương trong thùng rác bị loại."""
    client, db_path = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Theo chương"}).json()
    character = client.post(
        f"/api/books/{book['id']}/characters", json={"name": "Vy", "tier": "main"}
    ).json()
    connection = open_database(db_path)
    try:
        ch = create_chapter(connection, book["id"], "Chương một")
        save_chapter_content(connection, ch["id"], "Vy bước vào phòng. Vy nhìn quanh.")
        version = connection.execute(
            "SELECT id FROM chapter_version WHERE chapter_id = ? ORDER BY id DESC LIMIT 1",
            (ch["id"],),
        ).fetchone()
        connection.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, day_certainty, pov_character_id, present_json, summary, hanging, created_at) "
            "VALUES (?, ?, 1, 'unknown', ?, ?, 'Cảnh một', '', '2026-12-01T00:00:00Z')",
            (ch["id"], version["id"], character["id"], json.dumps([{"character_id": character["id"], "mode": "active"}])),
        )
        connection.commit()
    finally:
        connection.close()
    response = client.get(f"/api/books/{book['id']}/character_presence")
    assert response.status_code == 200
    result = response.json()
    marker = next(row for row in result["marks"] if row["character_id"] == character["id"])
    assert marker["mark"] == "pov"
    assert marker["scene_count"] == 1
    assert marker["dialogue_count"] >= 0
    assert any(row["number"] == 1 and row["has_text"] for row in result["chapters"])


def test_character_impact_returns_shape(tmp_path: Path) -> None:
    """Impact trả cấu trúc cơ bản và danh sách chương đã viết."""
    client, _ = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Tác động"}).json()
    character = client.post(
        f"/api/books/{book['id']}/characters", json={"name": "Tâm", "tier": "main"}
    ).json()
    response = client.get(f"/api/characters/{character['id']}/impact")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) >= {"items", "written_chapter_numbers", "next_chapter_number"}
    assert {row["kind"] for row in payload["items"]} <= {"outline", "pair", "now", "proposal"}
    assert isinstance(payload["written_chapter_numbers"], list)
    assert isinstance(payload["next_chapter_number"], int)


def test_create_duplicate_name_is_allowed_but_rename_and_undelete_are_blocked(tmp_path: Path) -> None:
    """Tên trùng được tạo mới theo thiết kế, nhưng đổi tên/lấy lại vẫn báo lỗi."""
    client, _ = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Tên trùng"}).json()
    first = client.post(f"/api/books/{book['id']}/characters", json={"name": "Linh"})
    assert first.status_code == 201
    second = client.post(f"/api/books/{book['id']}/characters", json={"name": "linh"})
    assert second.status_code == 201
    third = client.post(f"/api/books/{book['id']}/characters", json={"name": "Mai"}).json()
    rename = client.put(f"/api/characters/{third['id']}", json={"name": "LINH"})
    assert rename.status_code == 400
    delete = client.delete(f"/api/characters/{first.json()['id']}")
    assert delete.status_code in {200, 204}
    restore = client.post(f"/api/characters/{first.json()['id']}/undelete")
    assert restore.status_code == 400
    assert rename.json()["code"] == "char_name_taken"
    assert restore.json()["code"] == "tr_restore_dup"


def test_copy_database(tmp_path):
    original = Path("data/novelapp.db")
    if not original.is_file():
        pytest.skip("không có DB thật")
    checksum = hashlib.sha256(original.read_bytes()).digest()
    copy = tmp_path / "copy.db"
    shutil.copyfile(original, copy)
    conn = open_database(copy)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] >= 52
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()
        assert hashlib.sha256(original.read_bytes()).digest() == checksum


def test_regenerate_once(tmp_path):
    from tests.test_update_state import (
        _seed_book_with_summarized_ch1, _make_queued_transport, _TEST_AI_CONFIG, run_update_state,
    )
    env = _seed_book_with_summarized_ch1(tmp_path, "regen.db")
    conn = env["conn"]
    cid, chapter = env["ngoc"]["id"], env["ch1"]["id"]
    try:
        version = conn.execute("SELECT current_chapter_version_id FROM chapter WHERE id=?", (chapter,)).fetchone()[0]
        for kind in ("character_new", "core_draft"):
            conn.execute("INSERT INTO proposal(book_id,chapter_version_id,kind,character_id,payload_json,status,created_at) "
                         "VALUES (?,?,?,?, '{}','pending','2026-01-01')", (env["book_id"], version, kind, cid))
        conn.commit()

        def _reply(value):
            change = dict(character=f"C-{cid}", field="identity", to=value, reason="Đã nhắc tới", event_refs=[1])
            change["from"] = ""
            return {"content": json.dumps(dict(review="Đọc lại", state_changes=[], relation_changes=[],
                    goal_changes=[], address_used=[], core_change_proposals=[change, change]), ensure_ascii=False)}

        transport, calls = _make_queued_transport([_reply("Bản cũ"), _reply("Bản mới")])
        for force, count in [(False, 1), (False, 1), (True, 2)]:
            run_update_state(conn, chapter, config=_TEST_AI_CONFIG, transport=transport,
                             **({"ignore_checkpoint": True} if force else {}))
            assert len(calls) == count
        rows = conn.execute("SELECT kind,payload_json FROM proposal WHERE status='pending' ORDER BY id").fetchall()
        assert [row[0] for row in rows] == ["character_new", "core_draft", "core_change"]
        assert json.loads(rows[-1][1])["to"] == "Bản mới"
        assert not conn.execute("SELECT 1 FROM author_edit").fetchone()
    finally:
        conn.close()


def test_update_state_api_forwards_ignore_checkpoint_and_regenerates_proposal(tmp_path, monkeypatch):
    """Gọi qua API lần nữa chỉ thay đề xuất khi bỏ qua mốc lưu."""
    from tests.test_update_state import _make_queued_transport, _seed_book_with_summarized_ch1, _TEST_AI_CONFIG

    client, db_path = _make_client(tmp_path)
    seed = _seed_book_with_summarized_ch1(tmp_path, db_path.name)
    seed["conn"].close()
    chapter_id = seed["ch1"]["id"]
    character_id = seed["ngoc"]["id"]
    monkeypatch.setattr("app.api.chapters._load_ai_config", lambda request: _TEST_AI_CONFIG)

    def _reply(value):
        change = {"character": f"C-{character_id}", "field": "identity", "from": "",
                  "to": value, "reason": "Đã nhắc tới", "event_refs": [1]}
        return {"content": json.dumps({"review": "Đọc lại", "state_changes": [], "relation_changes": [],
                "goal_changes": [], "address_used": [], "core_change_proposals": [change]}, ensure_ascii=False)}

    path = f"/api/chapters/{chapter_id}/update_state"
    client.app.state.ai_transport, initial = _make_queued_transport([_reply("Bến cũ")])
    assert client.post(path).status_code == 200 and len(initial) == 1
    client.app.state.ai_transport, calls = _make_queued_transport([_reply("Bến mới")])
    assert client.post(path).status_code == 200 and not calls
    proposals = f"/api/books/{seed['book_id']}/proposals"
    assert [p["payload_json"]["to"] for p in client.get(proposals).json()] == ["Bến cũ"]
    assert client.post(path + "?ignore_checkpoint=true").status_code == 200
    assert len(calls) == 1
    assert [p["payload_json"]["to"] for p in client.get(proposals).json()] == ["Bến mới"]


def test_pair_recreated_with_empty_directions(tmp_path):
    """Bỏ thẻ rồi tạo lại với cả hai chiều để trống như biểu mẫu."""
    client, _ = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Chuyện xưa"}).json()
    path = f"/api/books/{book['id']}"
    first, second = [client.post(path + "/characters", json={"name": name}).json()["id"]
                     for name in ("Liên", "Thu")]
    pair = dict(first_character_id=first, second_character_id=second)
    directions = dict(first_to_second=dict(bond_role="Chị", note="Lo cho em"),
                      second_to_first=dict(bond_role="Em", note="Tin chị"))
    created = client.post(path + "/character_pairs", json={**pair, **directions, "shared_history": "Cùng lớn lên"})
    assert created.status_code == 201
    assert client.delete(f"/api/character_pairs/{created.json()['id']}").status_code == 204
    blank = dict(bond_role="", note="")
    again = client.post(path + "/character_pairs", json={**pair, "first_to_second": blank,
                                                        "second_to_first": blank, "shared_history": ""})
    assert again.status_code == 201
    result = again.json()
    assert result["shared_history"] == ""
    # Không gửi hai chiều và gửi hai chuỗi rỗng là hai thao tác khác nhau.
    for key in directions:
        assert result[key]["bond_role"] == ""
        assert result[key]["note"] == ""


def test_character_merge_usage_trash_restore_purge_and_author_edit_cleanup(tmp_path: Path) -> None:
    """Gộp, lấy lại và xóa hẳn kiểm tra số liệu, thùng rác và bản ghi sửa."""
    client, db_path = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Gộp nhân vật"}).json()
    source = client.post(f"/api/books/{book['id']}/characters", json={"name": "Người nguồn", "tier": "support"}).json()
    target = client.post(f"/api/books/{book['id']}/characters", json={"name": "Người đích", "tier": "main"}).json()
    assert client.post(f"/api/characters/{source['id']}/state_rows", json={"attr_key": "mood", "value": "Lo"}).status_code == 201
    usage = client.get(f"/api/characters/{source['id']}/usage?into_character_id={target['id']}").json()
    merged = client.post(f"/api/characters/{source['id']}/merge", json={"into_character_id": target["id"], "keep_names_as_aliases": True})
    assert merged.status_code == 200
    assert usage["merge_counts"]["state_row"] == 1
    for table, count in usage["merge_counts"].items():
        assert merged.json()["moved"][table] == count
    trashed = client.get(f"/api/books/{book['id']}/characters?include_deleted=true")
    deleted_source = next(item for item in trashed.json() if item["id"] == source["id"])
    assert deleted_source["deleted_at"]
    history = client.get(f"/api/characters/{source['id']}/edit_history").json()
    assert [row["who"] for row in history] == ["create"]
    assert client.post(f"/api/characters/{source['id']}/undelete").status_code == 204
    assert client.delete(f"/api/characters/{source['id']}").status_code == 204
    connection = open_database(db_path)
    try:
        assert [row[0] for row in connection.execute(
            "SELECT action FROM author_edit WHERE target_id=? ORDER BY id", (source["id"],)
        )] == ["create", "delete", "restore", "delete"]
    finally:
        connection.close()
    assert client.post(f"/api/characters/{source['id']}/purge").status_code == 204
    connection = open_database(db_path)
    try:
        assert connection.execute("SELECT 1 FROM author_edit WHERE target_id = ?", (source["id"],)).fetchone() is None
        assert connection.execute("SELECT 1 FROM character WHERE id = ?", (source["id"],)).fetchone() is None
    finally:
        connection.close()


def test_state_row_replacement_closes_previous_row_at_prior_chapter(tmp_path: Path) -> None:
    """Thay dòng tình trạng đóng dòng cũ ở chương trước chương sắp viết."""
    from app.world import create_state_row

    client, db_path = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Tình trạng theo chương"}).json()
    character = client.post(f"/api/books/{book['id']}/characters", json={"name": "An", "tier": "main"}).json()
    connection = open_database(db_path)
    try:
        old = create_state_row(connection, int(book["id"]), {"subject_character_id": character["id"], "attr_key": "mood", "value": "Lo lắng", "from_chapter_number": 1})
        chapter = create_chapter(connection, int(book["id"]), "Chương một")
        save_chapter_content(connection, int(chapter["id"]), "An chờ tin.")
    finally:
        connection.close()
    response = client.post(f"/api/characters/{character['id']}/state_rows", json={"attr_key": "mood", "value": "Bình tĩnh", "replaces_state_row_id": old["id"]})
    assert response.status_code == 201
    assert response.json()["from_chapter_number"] == 2
    connection = open_database(db_path)
    try:
        assert connection.execute("SELECT to_chapter_number FROM state_row WHERE id = ?", (old["id"],)).fetchone()[0] == 1
    finally:
        connection.close()


def test_replace_unused_state_row_then_close_after_writing(tmp_path: Path) -> None:
    client, db_path = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Hai lần sửa"}).json()
    person = client.post(f"/api/books/{book['id']}/characters", json={"name": "An", "tier": "main"}).json()
    path = f"/api/characters/{person['id']}/state_rows"
    connection = open_database(db_path)
    try:
        chapter = create_chapter(connection, book["id"], "Bến vắng")
        save_chapter_content(connection, chapter["id"], "An chờ tin.")
        old = client.post(path, json={"attr_key": "mood", "value": "Lo"}).json()
        saved = client.post(path, json={"attr_key": "mood", "value": "Mừng", "replaces_state_row_id": old["id"]})
        assert saved.status_code == 201
        current = saved.json()
        assert current["from_chapter_number"] == 2 and current["value"] == "Mừng"
        assert connection.execute("SELECT 1 FROM state_row WHERE id=?", (old["id"],)).fetchone() is None
        chapter = create_chapter(connection, book["id"], "Thư đến")
        save_chapter_content(connection, chapter["id"], "An nhận thư.")
        saved = client.post(path, json={"attr_key": "mood", "value": "Vui", "replaces_state_row_id": current["id"]})
        assert saved.status_code == 201 and saved.json()["from_chapter_number"] == 3
        assert connection.execute("SELECT to_chapter_number FROM state_row WHERE id=?", (current["id"],)).fetchone()[0] == 2
        assert not connection.execute("SELECT 1 FROM state_row WHERE to_chapter_number < from_chapter_number").fetchall()
    finally:
        connection.close()


def test_address_term_ai_suggested_becomes_manual_after_put(tmp_path: Path) -> None:
    """Sửa cặp xưng hô do AI gợi ý sẽ đổi nguồn thành thủ công."""
    client, _ = _make_client(tmp_path)
    book = client.post("/api/books", json={"title": "Xưng hô"}).json()
    speaker = client.post(f"/api/books/{book['id']}/characters", json={"name": "Mai"}).json()
    listener = client.post(f"/api/books/{book['id']}/characters", json={"name": "Lan"}).json()
    created = client.post(f"/api/books/{book['id']}/address_terms", json={"speaker_character_id": speaker["id"], "listener_character_id": listener["id"], "self_term": "tôi", "listener_term": "bạn", "source": "ai_suggested"})
    assert created.status_code == 201
    updated = client.put(f"/api/address_terms/{created.json()['id']}", json={"listener_term": "chị"})
    assert updated.status_code == 200
    assert updated.json()["listener_term"] == "chị"
    assert updated.json()["source"] == "manual"

def test_ledger_marks_impact_history_and_locks(tmp_path):
    """Cùng một sổ thử cho các thao tác đọc, sửa tay, nhận và hoàn tác."""
    from tests.test_update_state import _seed_book_with_summarized_ch1
    from tests.test_card_suggest import _sample_ai_card_payload

    client, path = _make_client(tmp_path)
    seed = _seed_book_with_summarized_ch1(tmp_path, path.name)
    conn = seed["conn"]
    book = seed["book_id"]
    ngoc, minh, tho = (seed[name]["id"] for name in ("ngoc", "minh", "tho"))
    first = seed["ch1"]["id"]
    base = f"/api/books/{book}"
    card = f"/api/characters/{ngoc}"
    stamp = "2020-01-02T00:00:00Z"
    try:
        version = conn.execute("SELECT current_chapter_version_id FROM chapter WHERE id=?", (first,)).fetchone()[0]
        second = create_chapter(conn, book, "Dàn ý")["id"]
        third = create_chapter(conn, book, "Đã bỏ")["id"]
        save_chapter_content(conn, third, "Bản trong thùng rác")
        conn.execute("UPDATE chapter SET deleted=1 WHERE id=?", (third,))
        conn.execute("UPDATE character SET deleted=1 WHERE id=?", (tho,))
        conn.execute("UPDATE scene SET pov_character_id=? WHERE chapter_id=?", (ngoc, first))
        conn.executemany("INSERT OR REPLACE INTO dialogue_speaker VALUES (?,?,?,'manual')",
                         [(version, 1, ngoc), (version, 2, ngoc), (version, 3, minh)])
        conn.execute("INSERT INTO chapter_plan (chapter_id,outline_json,approved_at,created_at) VALUES (?,?,?,?)",
                     (second, json.dumps({"scenes": [{"present": [f"C-{ngoc}", f"C-{tho}"]}]}), stamp, stamp))
        payload = {"field": "identity", "from": "Lái đò", "to": "Giữ đèn", "reason": "Đã đổi việc"}
        # Mục đã bỏ qua cũ hơn không được che đề xuất mới cùng trường.
        for status in ("dismissed", "pending"):
            conn.execute("INSERT INTO proposal(book_id,chapter_version_id,kind,character_id,payload_json,status,created_at) "
                         "VALUES (?,?,'core_change',?,?,?,?)", (book, version, ngoc, json.dumps(payload), status, stamp))
        conn.execute("UPDATE character SET last_card_suggestion_json=? WHERE id=?",
                     (json.dumps(dict(_sample_ai_card_payload(), created_at=stamp)), ngoc))
        conn.commit()
        assert not conn.execute("SELECT 1 FROM author_edit").fetchone()
        assert client.put(card, json={"core_json": {"identity": "Lái đò"}}).status_code == 200
        assert client.get(card + "/card_suggest").json()["stale_fields"] == ["identity"]
        assert client.post(base + "/character_pairs", json={
            "first_character_id": ngoc, "second_character_id": minh, "shared_history": "Ở bến sông",
        }).status_code == 201
        state = {"attr_key": "mood", "value": "Lo"}
        assert client.post(card + "/state_rows", json=state).status_code == 201
        before = hashlib.sha256(path.read_bytes()).digest()
        presence = client.get(base + "/character_presence").json()
        assert [c["chapter_id"] for c in presence["chapters"]] == [first, second]
        assert {(m["character_id"], m["chapter_id"], m["mark"], m["scene_count"], m["dialogue_count"])
                for m in presence["marks"]} == {
            (ngoc, first, "pov", 1, 2), (minh, first, "present", 1, 1), (ngoc, second, "planned", 0, 0)}
        impact = client.get(card + "/impact").json()
        assert sorted(i["kind"] for i in impact["items"]) == ["now", "outline", "pair", "proposal"]
        assert impact["written_chapter_numbers"] == [1] and impact["next_chapter_number"] == 2
        pending = client.get(base + "/proposals").json()
        assert [(p["status"], p["chapter_number"], p["chapter_id"]) for p in pending] == [("pending", 1, first)]
        assert before == hashlib.sha256(path.read_bytes()).digest()
        conn.execute("DELETE FROM chapter_plan WHERE chapter_id=?", (second,))
        run = conn.execute("INSERT INTO writing_run(chapter_id,direction,status,created_at) "
                           "VALUES (?,'','awaiting_outline_approval',?)", (second, stamp)).lastrowid
        gates = [{"normalized_outline": {"scenes": [{"present": [f"C-{ngoc}"]}]}}]
        conn.execute("INSERT INTO writing_step(writing_run_id,role,input_json,gate_results_json,created_at) "
                     "VALUES (?,'outline','{}',?,?)", (run, json.dumps(gates), stamp))
        conn.commit()
        assert client.get(card + "/impact").json() == impact
        assert not any(m["mark"] == "planned" for m in client.get(base + "/character_presence").json()["marks"])
        result = client.post(f"/api/proposals/{pending[0]['id']}/accept", json={"value": "Giữ đèn"})
        assert result.status_code == 200, result.text
        history = client.get(card + "/edit_history").json()
        assert [(r["who"], r["chapter_number"]) for r in history] == [("accept", 1), ("author", 1)]
        assert history[0]["before"] == "Lái đò" and history[0]["after"] == "Giữ đèn"
        assert conn.execute("SELECT count(*) FROM author_edit").fetchone()[0] == 1
        for expected in ("Lái đò", "Giữ đèn"):
            row = client.get(card + "/edit_history").json()[0]
            restored = client.post(card + "/edit_history/restore", json={"source": row["source"], "id": row["id"]})
            assert restored.status_code == 200
            core = conn.execute("SELECT core_json FROM character WHERE id=?", (ngoc,)).fetchone()[0]
            assert json.loads(core)["identity"] == expected
        conn.execute("UPDATE writing_run SET status='drafting' WHERE id=?", (run,))
        conn.commit()
        assert client.post(card + "/state_rows", json=state).status_code == 409
        save_chapter_content(conn, second, "Ngọc đi tiếp.")
        locked = client.post(f"/api/chapters/{first}/update_state?ignore_checkpoint=true")
        assert locked.status_code == 409 and locked.json()["code"] == "w_chron_locked"
    finally:
        conn.close()
