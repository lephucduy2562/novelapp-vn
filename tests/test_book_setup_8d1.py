"""Kiểm thử 8d.1: sách đang thiết lập — tạo, lưu dở, mở lại, bỏ, vào viết (Q255, Q260)."""

from __future__ import annotations

from pathlib import Path
import shutil
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app import world
from app.main import create_app
from app.storage import create_book, create_chapter, list_books, open_database
from app.storage.database import apply_migrations

MIGRATIONS = Path(__file__).resolve().parent.parent / "app" / "storage" / "migrations"
EMPTY_CHOICE = {
    "cultural_sphere": None,
    "temporal_era": None,
    "world_rule_mode": None,
    "story_elements": None,
}


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test.db"


@pytest.fixture()
def client(tmp_path: Path, db_path: Path):
    app = create_app(
        database_path=str(db_path),
        config_path=str(tmp_path / "config.toml"),
    )
    with TestClient(app, base_url="http://localhost") as tc:
        assert tc.post("/api/auth/setup", json={"password": "matkhau123"}).status_code == 204
        yield tc


def _create(client: TestClient, **body) -> dict:
    res = client.post("/api/book_setups", json=body or {"author_text": "Một cô gái về quê."})
    assert res.status_code == 201, res.text
    return res.json()


def test_migration_056_keeps_old_books_ready(tmp_path: Path) -> None:
    old_dir = tmp_path / "migrations"
    old_dir.mkdir()
    for path in MIGRATIONS.glob("*.sql"):
        if int(path.name[:3]) <= 55:
            shutil.copy(path, old_dir / path.name)
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.row_factory = sqlite3.Row
    conn.executescript((MIGRATIONS.parent / "schema.sql").read_text(encoding="utf-8"))
    assert apply_migrations(conn, old_dir) == 55
    for index in range(3):
        conn.execute(
            "INSERT INTO book (title, description, created_at, updated_at, deleted) "
            "VALUES (?, '', '2026-01-01', '2026-01-01', ?)",
            (f"Sách {index}", index % 2),
        )
    conn.commit()
    assert apply_migrations(conn, MIGRATIONS) == 56
    rows = conn.execute("SELECT title, deleted, setup_status FROM book ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [
        ("Sách 0", 0, "ready"),
        ("Sách 1", 1, "ready"),
        ("Sách 2", 0, "ready"),
    ]
    assert conn.execute("SELECT COUNT(*) FROM book_setup").fetchone()[0] == 0
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"author_text": "  \n\t"},
        {"setting_choice_json": EMPTY_CHOICE},
        {"author_text": "x", "setting_choice_json": {"cultural_sphere": "sao_hoa"}},
        {"author_text": "x", "setting_choice_json": {"khac": None}},
        {"author_text": 3},
    ],
)
def test_create_needs_text_or_choice_and_leaves_nothing_behind(client, body) -> None:
    res = client.post("/api/book_setups", json=body)
    assert res.status_code == 400, res.text
    assert client.get("/api/books").json() == []


@pytest.mark.parametrize(
    "body",
    [
        {"author_text": "M"},
        {"setting_choice_json": {"world_rule_mode": "martial_arts"}},
        {"setting_choice_json": {"story_elements": []}},
    ],
)
def test_first_letter_or_first_choice_creates_one_book(client, body) -> None:
    setup = _create(client, **body)
    assert setup["title"] == "Sách chưa đặt tên"
    assert (setup["setup_status"], setup["current_step"]) == ("preparing", "idea")
    assert setup["setting_choice_json"] == {**EMPTY_CHOICE, **body.get("setting_choice_json", {})}
    assert [b["setup_status"] for b in client.get("/api/books").json()] == ["preparing"]


def test_partial_save_survives_reopen(client, db_path: Path) -> None:
    book_id = _create(client)["book_id"]
    url = f"/api/books/{book_id}/book_setup"
    choice = {
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": None,
        "story_elements": ["system", "transmigration"],
    }
    text = "Dòng một.\n\n  Dòng hai có 'nháy' và <b>thẻ</b>.  "
    assert client.patch(url, json={"author_text": text}).status_code == 200
    assert client.patch(url, json={"setting_choice_json": choice}).status_code == 200
    assert client.patch(url, json={"current_step": "world"}).status_code == 200

    conn = open_database(str(db_path))
    saved = world.get_book_setup(conn, book_id)
    conn.close()
    assert saved["author_text"] == text
    assert saved["setting_choice_json"] == {
        **choice,
        "story_elements": ["transmigration", "system"],
    }
    assert saved["current_step"] == "world"
    del saved["setting_draft_json"]
    assert client.get(url).json() == {**saved, "cards": [], "ai_run": None, "ai_error": None}
    # Chưa vào viết thì hồ sơ thật vẫn trống.
    profile = client.get(f"/api/books/{book_id}/setting_profile").json()
    assert all(profile[key] is None for key in EMPTY_CHOICE)


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"current_step": "xong"},
        {"author_text": None},
        {"title": " "},
        {"deleted": 1},
        {"question_rounds_json": []},
        {"author_text": "mới", "current_step": "xong"},
        {
            "setting_choice_json": {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "early_modern_transitional",
            }
        },
    ],
)
def test_bad_save_changes_nothing(client, changes) -> None:
    before = _create(client)
    url = f"/api/books/{before['book_id']}/book_setup"
    assert client.patch(url, json=changes).status_code == 400
    assert client.get(url).json() == before


def test_finish_copies_choice_then_locks_setup(client) -> None:
    choice = {
        "cultural_sphere": "east_asian_sinosphere",
        "temporal_era": "pre_modern",
        "world_rule_mode": None,
        "story_elements": [],
    }
    book_id = _create(client, setting_choice_json=choice)["book_id"]
    url = f"/api/books/{book_id}/book_setup"
    assert client.post(f"{url}/finish").json()["setup_status"] == "ready"
    profile = client.get(f"/api/books/{book_id}/setting_profile").json()
    assert {key: profile[key] for key in choice} == choice
    assert profile["narrative_pov"] == "third_limited"

    again = client.post(f"{url}/finish")
    assert (again.status_code, again.json()["setup_status"]) == (200, "ready")
    locked = client.patch(url, json={"author_text": "muộn"})
    assert (locked.status_code, locked.json()["code"]) == (400, "bs_already_ready")
    assert client.get(url).json()["setting_choice_json"] == choice


def test_finish_keeps_profile_already_accepted(client) -> None:
    book_id = _create(client, setting_choice_json={"cultural_sphere": "vn_indigenous"})["book_id"]
    accepted = {"cultural_sphere": "western_euro_american", "world_rule_mode": "ghost_occult"}
    profile_url = f"/api/books/{book_id}/setting_profile"
    assert client.put(profile_url, json=accepted).status_code == 200
    assert client.post(f"/api/books/{book_id}/book_setup/finish").status_code == 200
    profile = client.get(profile_url).json()
    assert {key: profile[key] for key in EMPTY_CHOICE} == {**EMPTY_CHOICE, **accepted}


def test_manual_book_and_missing_book_have_no_setup(client) -> None:
    manual = client.post("/api/books", json={"title": "Tự tạo"}).json()
    assert manual["setup_status"] == "ready"
    for book_id in (manual["id"], 9999):
        url = f"/api/books/{book_id}/book_setup"
        for res in (
            client.get(url),
            client.patch(url, json={"author_text": "x"}),
            client.post(f"{url}/finish"),
        ):
            assert (res.status_code, res.json()["code"]) == (404, "er_not_found")


def test_shelf_splits_groups_and_trash_round_trip(client) -> None:
    ready_id = client.post("/api/books", json={"title": "Đang viết"}).json()["id"]
    book_id = _create(client, author_text="\n Bà ngoại mất. Nhà bỏ trống.")["book_id"]
    url = f"/api/books/{book_id}/book_setup"
    client.patch(url, json={"current_step": "direction"})

    shelf = client.get("/api/shelf").json()
    assert [b["id"] for b in shelf["books"]] == [ready_id]
    (row,) = shelf["setup_books"]
    assert row.pop("last_edited_at")
    assert row == {
        "id": book_id,
        "title": "Sách chưa đặt tên",
        "current_step": "direction",
        "author_text_excerpt": "Bà ngoại mất.",
        "waiting_item": None,
    }

    before = client.get(url).json()
    assert client.delete(f"/api/books/{book_id}").status_code in (200, 204)
    shelf = client.get("/api/shelf").json()
    assert shelf["setup_books"] == []
    assert [(b["id"], b["current_step"], b["author_text_excerpt"]) for b in shelf["trashed_books"]] == [
        (book_id, "direction", "Bà ngoại mất.")
    ]
    trashed_save = client.patch(url, json={"author_text": "x"})
    assert (trashed_save.status_code, trashed_save.json()["code"]) == (400, "er_trashed")
    trashed_finish = client.post(f"{url}/finish")
    assert (trashed_finish.status_code, trashed_finish.json()["code"]) == (400, "er_trashed")

    assert client.post(f"/api/books/{book_id}/undelete").status_code == 200
    assert client.get(url).json() == before
    assert client.post(f"{url}/finish").status_code == 200
    shelf = client.get("/api/shelf").json()
    assert shelf["setup_books"] == []
    assert {b["id"] for b in shelf["books"]} == {ready_id, book_id}

    client.delete(f"/api/books/{book_id}")
    (trashed,) = client.get("/api/shelf").json()["trashed_books"]
    assert (trashed["current_step"], trashed["author_text_excerpt"]) == (None, "")


def test_shelf_orders_setup_books_by_last_edit(client, db_path: Path) -> None:
    ids = [_create(client, author_text=f"Truyện {i}")["book_id"] for i in range(3)]
    conn = open_database(str(db_path))
    for book_id, stamp in zip(ids, ("2026-12-02", "2026-12-03", "2026-12-01")):
        conn.execute("UPDATE book SET updated_at = ? WHERE id = ?", (f"{stamp}T08:00:00+07:00", book_id))
    conn.commit()
    conn.close()
    rows = client.get("/api/shelf").json()["setup_books"]
    assert [b["id"] for b in rows] == [ids[1], ids[0], ids[2]]
    client.patch(f"/api/books/{ids[2]}/book_setup", json={"author_text": "vừa sửa"})
    assert client.get("/api/shelf").json()["setup_books"][0]["id"] == ids[2]


@pytest.mark.parametrize(
    ("text", "excerpt"),
    [
        ("", ""),
        ("Không có dấu chấm", "Không có dấu chấm"),
        ("Giá 3.500 đồng thôi! Rồi sao?", "Giá 3.500 đồng thôi!"),
        ("Khoan... đã. Hết.", "Khoan..."),
        ("a" * 300, "a" * 199 + "…"),
    ],
)
def test_shelf_excerpt(text: str, excerpt: str) -> None:
    from app.api.shelf import _author_text_excerpt

    assert _author_text_excerpt(text) == excerpt


def test_preparing_book_cannot_open_writing_run(client, db_path: Path, tmp_path: Path) -> None:
    from app import pipeline

    book_id = _create(client)["book_id"]
    conn = open_database(str(db_path))
    chapter_id = create_chapter(conn, book_id, "Chương 1")["id"]
    with pytest.raises(pipeline.WritingRunStateError) as caught:
        pipeline.create_writing_run(conn, chapter_id, "Mở đầu", config={})
    assert caught.value._error_code == "er_book_preparing"
    assert conn.execute("SELECT COUNT(*) FROM writing_run").fetchone()[0] == 0
    conn.close()


def test_purge_removes_setup_row(client, db_path: Path) -> None:
    book_id = _create(client)["book_id"]
    client.delete(f"/api/books/{book_id}")
    assert client.post(f"/api/books/{book_id}/purge").status_code in (200, 204)
    conn = open_database(str(db_path))
    assert conn.execute("SELECT COUNT(*) FROM book_setup").fetchone()[0] == 0
    assert list_books(conn, include_deleted=True) == []
    create_book(conn, "Còn dùng được")
    conn.close()


def test_writing_packets_never_read_book_setup() -> None:
    root = Path(__file__).resolve().parent.parent / "app"
    allowed = {
        "api/book_setup.py", "api/books.py", "api/shelf.py", "main.py", "storage/library.py",
        "pipeline/book_setup_run.py", "pipeline/story_directions.py", "pipeline/story_questions.py",
        "pipeline/opening_plan.py", "pipeline/setting_suggest.py", "pipeline/setup_card.py",
        "world/__init__.py", "world/book_setup.py", "world/setting_draft.py",
    }
    users = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if "book_setup" in path.read_text(encoding="utf-8")
    }
    assert users == allowed
