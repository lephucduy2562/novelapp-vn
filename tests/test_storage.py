"""Bộ kiểm thử cho đơn vị lưu trữ SQLite (app/storage)."""

import hashlib
from pathlib import Path
import sqlite3
import unicodedata

import pytest

from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    delete_book,
    get_book,
    get_chapter,
    get_chapter_version,
    list_books,
    list_chapter_versions,
    list_chapters,
    open_database,
    purge_book,
    purge_chapter,
    restore_chapter_version,
    save_chapter_content,
    undelete_book,
    update_book,
    update_chapter,
)


def test_new_database_schema_and_reopen(tmp_path: Path):
    """1. DB mới: đủ 18 bảng, user_version=11, không còn cột default_register và vn_period, foreign_keys=1; mở lại dữ liệu còn nguyên."""
    db_file = tmp_path / "novelapp.db"
    conn = open_database(db_file)

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    expected_tables = {
        "book",
        "chapter",
        "chapter_version",
        "login_session",
        "app_setting",
        "setting_profile",
        "fixed_fact",
        "chapter_context",
        "character",
        "lore_entry",
        "plot_thread",
        "foreshadow",
        "foreshadow_event",
        "address_term",
        "story_event",
        "calendar_mark",
        "preset",
        "writing_run",
        "writing_step",
        "chapter_plan",
        "scene",
        "story_fact",
        "character_knowledge",
        "character_pair",
    }
    assert expected_tables.issubset(tables)

    sp_cols = {
        row[1]
        for row in conn.execute("PRAGMA table_info(setting_profile)").fetchall()
    }
    assert "default_register" not in sp_cols
    assert "vn_period" not in sp_cols

    user_ver = conn.execute("PRAGMA user_version").fetchone()[0]
    assert user_ver == 56

    fk_enabled = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    assert fk_enabled == 1

    book = create_book(conn, "Tiểu thuyết thử nghiệm", "Mô tả ban đầu")
    conn.close()

    conn2 = open_database(db_file)
    reloaded = get_book(conn2, book["id"])
    assert reloaded is not None
    assert reloaded["title"] == "Tiểu thuyết thử nghiệm"
    assert reloaded["description"] == "Mô tả ban đầu"
    conn2.close()


def test_upgrade_v1_database_with_existing_data_to_v2(tmp_path: Path):
    """1b. DB v1 có sẵn sách/chương (tạo bằng schema.sql) -> mở bằng open_database -> lên v8, dữ liệu còn nguyên."""
    db_file = tmp_path / "legacy_v1.db"
    schema_path = Path(__file__).resolve().parent.parent / "app" / "storage" / "schema.sql"

    raw_conn = sqlite3.connect(str(db_file))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript(schema_path.read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 1

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách từ bản v1', 'Mô tả v1', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_chap = raw_conn.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương 1 v1', 0)",
        (book["id"],),
    )
    chap = {"id": int(cur_chap.lastrowid)}
    raw_conn.commit()
    ver = save_chapter_content(raw_conn, chap["id"], "Nội dung chương 1 ở bản v1.")
    raw_conn.close()

    conn = open_database(db_file)
    assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert {
        "book",
        "chapter",
        "chapter_version",
        "login_session",
        "app_setting",
        "setting_profile",
        "fixed_fact",
        "chapter_context",
        "character",
        "lore_entry",
        "plot_thread",
        "foreshadow",
        "foreshadow_event",
        "address_term",
    }.issubset(tables)

    reloaded_book = get_book(conn, book["id"])
    reloaded_chap = get_chapter(conn, chap["id"])
    reloaded_ver = get_chapter_version(conn, ver["id"])
    assert reloaded_book is not None and reloaded_book["title"] == "Sách từ bản v1"
    assert reloaded_chap is not None and reloaded_chap["title"] == "Chương 1 v1"
    assert reloaded_ver is not None and reloaded_ver["content"] == "Nội dung chương 1 ở bản v1."
    conn.close()


def test_upgrade_v2_database_with_world_data_to_v3(tmp_path: Path):
    """1c. DB v2 có sẵn thiết định -> mở bằng open_database -> lên v8, có character và các bảng mới, dữ liệu còn nguyên."""
    db_file = tmp_path / "legacy_v2.db"
    root_dir = Path(__file__).resolve().parent.parent
    schema_path = root_dir / "app" / "storage" / "schema.sql"
    mig_002_path = root_dir / "app" / "storage" / "migrations" / "002_setting_profile.sql"

    temp_mig_dir = tmp_path / "v2_migrations"
    temp_mig_dir.mkdir()
    (temp_mig_dir / "002_setting_profile.sql").write_text(
        mig_002_path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    raw_conn = sqlite3.connect(str(db_file))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript(schema_path.read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 1

    ver = apply_migrations(raw_conn, temp_mig_dir)
    assert ver == 2
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 2

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách ở v2', 'Mô tả sách v2', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    raw_conn.execute(
        "INSERT INTO setting_profile (book_id, temporal_era) VALUES (?, ?)",
        (book["id"], "contemporary_modern"),
    )
    raw_conn.execute(
        "INSERT INTO fixed_fact (book_id, content, position, deleted) VALUES (?, ?, 1, 0)",
        (book["id"], "Sự thật cố định ở bản v2"),
    )
    raw_conn.commit()
    raw_conn.close()

    conn = open_database(db_file)
    assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert {
        "book",
        "chapter",
        "chapter_version",
        "login_session",
        "app_setting",
        "setting_profile",
        "fixed_fact",
        "chapter_context",
        "character",
        "lore_entry",
        "plot_thread",
        "foreshadow",
        "foreshadow_event",
        "address_term",
    }.issubset(tables)

    reloaded_book = get_book(conn, book["id"])
    assert reloaded_book is not None and reloaded_book["title"] == "Sách ở v2"

    profile_row = conn.execute(
        "SELECT temporal_era FROM setting_profile WHERE book_id = ?",
        (book["id"],),
    ).fetchone()
    assert profile_row is not None and profile_row[0] == "contemporary_modern"

    fact_row = conn.execute(
        "SELECT content FROM fixed_fact WHERE book_id = ?",
        (book["id"],),
    ).fetchone()
    assert fact_row is not None and fact_row[0] == "Sự thật cố định ở bản v2"
    conn.close()


def test_upgrade_v3_database_with_characters_to_v4(tmp_path: Path):
    """1d. DB v3 có sẵn sách, nhân vật, sự thật cố định -> mở bằng open_database -> lên v8, có các bảng mới, dữ liệu cũ còn nguyên."""
    db_file = tmp_path / "legacy_v3.db"
    root_dir = Path(__file__).resolve().parent.parent
    schema_path = root_dir / "app" / "storage" / "schema.sql"
    mig_002_path = root_dir / "app" / "storage" / "migrations" / "002_setting_profile.sql"
    mig_003_path = root_dir / "app" / "storage" / "migrations" / "003_character.sql"

    temp_mig_dir = tmp_path / "v3_migrations"
    temp_mig_dir.mkdir()
    (temp_mig_dir / "002_setting_profile.sql").write_text(
        mig_002_path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (temp_mig_dir / "003_character.sql").write_text(
        mig_003_path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    raw_conn = sqlite3.connect(str(db_file))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript(schema_path.read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 1

    ver = apply_migrations(raw_conn, temp_mig_dir)
    assert ver == 3
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 3

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách ở v3', 'Mô tả sách v3', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    raw_conn.execute(
        "INSERT INTO character (book_id, name, deleted) VALUES (?, ?, 0)",
        (book["id"], "Nhân vật ở bản v3"),
    )
    raw_conn.execute(
        "INSERT INTO fixed_fact (book_id, content, position, deleted) VALUES (?, ?, 1, 0)",
        (book["id"], "Sự thật cố định ở bản v3"),
    )
    raw_conn.commit()
    raw_conn.close()

    conn = open_database(db_file)
    assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert {
        "book",
        "chapter",
        "chapter_version",
        "login_session",
        "app_setting",
        "setting_profile",
        "fixed_fact",
        "chapter_context",
        "character",
        "lore_entry",
        "plot_thread",
        "foreshadow",
        "foreshadow_event",
        "address_term",
    }.issubset(tables)

    reloaded_book = get_book(conn, book["id"])
    assert reloaded_book is not None and reloaded_book["title"] == "Sách ở v3"

    char_row = conn.execute(
        "SELECT name FROM character WHERE book_id = ?",
        (book["id"],),
    ).fetchone()
    assert char_row is not None and char_row[0] == "Nhân vật ở bản v3"

    fact_row = conn.execute(
        "SELECT content FROM fixed_fact WHERE book_id = ?",
        (book["id"],),
    ).fetchone()
    assert fact_row is not None and fact_row[0] == "Sự thật cố định ở bản v3"
    conn.close()


def test_upgrade_v4_database_drops_default_register_to_v5(tmp_path: Path):
    """1e. DB v4 có sẵn sách, setting_profile đủ mọi cột và nhân vật -> mở bằng open_database -> lên v8, bỏ default_register, các cột khác còn nguyên."""
    db_file = tmp_path / "legacy_v4.db"
    root_dir = Path(__file__).resolve().parent.parent
    schema_path = root_dir / "app" / "storage" / "schema.sql"
    migs_src_dir = root_dir / "app" / "storage" / "migrations"

    temp_mig_dir = tmp_path / "v4_migrations"
    temp_mig_dir.mkdir()
    for mig_name in (
        "002_setting_profile.sql",
        "003_character.sql",
        "004_lore_plot_foreshadow.sql",
    ):
        (temp_mig_dir / mig_name).write_text(
            (migs_src_dir / mig_name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    raw_conn = sqlite3.connect(str(db_file))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript(schema_path.read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 1

    ver = apply_migrations(raw_conn, temp_mig_dir)
    assert ver == 4
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 4

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách ở v4', 'Mô tả sách v4', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    raw_conn.execute(
        "INSERT INTO setting_profile ("
        "book_id, cultural_sphere, temporal_era, world_rule_mode, "
        "vn_period, default_register, narrative_pov, pov_character_id"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
        (
            book["id"],
            "vn_indigenous",
            "contemporary_modern",
            "mundane_realistic",
            "since_2015",
            "literary",
            "first_person",
        ),
    )
    raw_conn.execute(
        "INSERT INTO character (book_id, name, deleted) VALUES (?, ?, 0)",
        (book["id"], "Nhân vật ở bản v4"),
    )
    raw_conn.commit()
    raw_conn.close()

    conn = open_database(db_file)
    assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56

    sp_cols = [
        row[1]
        for row in conn.execute("PRAGMA table_info(setting_profile)").fetchall()
    ]
    assert "default_register" not in sp_cols
    assert "vn_period" not in sp_cols

    prof_row = conn.execute(
        "SELECT book_id, cultural_sphere, temporal_era, world_rule_mode, "
        "narrative_pov, pov_character_id "
        "FROM setting_profile WHERE book_id = ?",
        (book["id"],),
    ).fetchone()
    assert prof_row is not None
    assert dict(prof_row) == {
        "book_id": book["id"],
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
        "narrative_pov": "first_person",
        "pov_character_id": None,
    }

    char_row = conn.execute(
        "SELECT name FROM character WHERE book_id = ?",
        (book["id"],),
    ).fetchone()
    assert char_row is not None and char_row[0] == "Nhân vật ở bản v4"

    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


def test_upgrade_v5_database_drops_vn_period_to_v6(tmp_path: Path):
    """1f. DB v5 có sẵn sách, setting_profile (có vn_period) và nhân vật -> mở bằng open_database -> lên v8, bỏ vn_period, các cột khác còn nguyên."""
    db_file = tmp_path / "legacy_v5.db"
    root_dir = Path(__file__).resolve().parent.parent
    schema_path = root_dir / "app" / "storage" / "schema.sql"
    migs_src_dir = root_dir / "app" / "storage" / "migrations"

    temp_mig_dir = tmp_path / "v5_migrations"
    temp_mig_dir.mkdir()
    for mig_name in (
        "002_setting_profile.sql",
        "003_character.sql",
        "004_lore_plot_foreshadow.sql",
        "005_drop_default_register.sql",
    ):
        (temp_mig_dir / mig_name).write_text(
            (migs_src_dir / mig_name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    raw_conn = sqlite3.connect(str(db_file))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript(schema_path.read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 1

    ver = apply_migrations(raw_conn, temp_mig_dir)
    assert ver == 5
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 5

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách ở v5', 'Mô tả sách v5', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    raw_conn.execute(
        "INSERT INTO setting_profile ("
        "book_id, cultural_sphere, temporal_era, world_rule_mode, "
        "vn_period, narrative_pov, pov_character_id"
        ") VALUES (?, ?, ?, ?, ?, ?, NULL)",
        (
            book["id"],
            "vn_indigenous",
            "contemporary_modern",
            "mundane_realistic",
            "since_2015",
            "first_person",
        ),
    )
    raw_conn.execute(
        "INSERT INTO character (book_id, name, deleted) VALUES (?, ?, 0)",
        (book["id"], "Nhân vật ở bản v5"),
    )
    raw_conn.commit()
    raw_conn.close()

    conn = open_database(db_file)
    assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56

    sp_cols = [
        row[1]
        for row in conn.execute("PRAGMA table_info(setting_profile)").fetchall()
    ]
    assert "vn_period" not in sp_cols

    prof_row = conn.execute(
        "SELECT book_id, cultural_sphere, temporal_era, world_rule_mode, "
        "narrative_pov, pov_character_id "
        "FROM setting_profile WHERE book_id = ?",
        (book["id"],),
    ).fetchone()
    assert prof_row is not None
    assert dict(prof_row) == {
        "book_id": book["id"],
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
        "narrative_pov": "first_person",
        "pov_character_id": None,
    }

    char_row = conn.execute(
        "SELECT name FROM character WHERE book_id = ?",
        (book["id"],),
    ).fetchone()
    assert char_row is not None and char_row[0] == "Nhân vật ở bản v5"

    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


def test_upgrade_v6_database_with_characters_to_v7(tmp_path: Path):
    """1g. DB v6 có sẵn sách, 2 nhân vật và hồ sơ -> mở bằng open_database -> lên v8, có bảng address_term, dữ liệu cũ còn nguyên."""
    db_file = tmp_path / "legacy_v6.db"
    root_dir = Path(__file__).resolve().parent.parent
    schema_path = root_dir / "app" / "storage" / "schema.sql"
    migs_src_dir = root_dir / "app" / "storage" / "migrations"

    temp_mig_dir = tmp_path / "v6_migrations"
    temp_mig_dir.mkdir()
    for mig_name in (
        "002_setting_profile.sql",
        "003_character.sql",
        "004_lore_plot_foreshadow.sql",
        "005_drop_default_register.sql",
        "006_drop_vn_period.sql",
    ):
        (temp_mig_dir / mig_name).write_text(
            (migs_src_dir / mig_name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    raw_conn = sqlite3.connect(str(db_file))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript(schema_path.read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 1

    ver = apply_migrations(raw_conn, temp_mig_dir)
    assert ver == 6
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 6

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách ở v6', 'Mô tả sách v6', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_c1 = raw_conn.execute(
        "INSERT INTO character (book_id, name, deleted) VALUES (?, ?, 0)",
        (book["id"], "Cháu Ngọc"),
    )
    c1_id = int(cur_c1.lastrowid)
    raw_conn.execute(
        "INSERT INTO character (book_id, name, deleted) VALUES (?, ?, 0)",
        (book["id"], "Bá Hiền"),
    )
    raw_conn.execute(
        "INSERT INTO setting_profile ("
        "book_id, cultural_sphere, temporal_era, world_rule_mode, "
        "narrative_pov, pov_character_id"
        ") VALUES (?, ?, ?, ?, ?, ?)",
        (
            book["id"],
            "vn_indigenous",
            "contemporary_modern",
            "mundane_realistic",
            "first_person",
            c1_id,
        ),
    )
    raw_conn.commit()
    raw_conn.close()

    conn = open_database(db_file)
    assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert "address_term" in tables

    reloaded_book = get_book(conn, book["id"])
    assert reloaded_book is not None and reloaded_book["title"] == "Sách ở v6"

    char_names = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM character WHERE book_id = ? ORDER BY id ASC",
            (book["id"],),
        ).fetchall()
    ]
    assert char_names == ["Cháu Ngọc", "Bá Hiền"]

    prof_row = conn.execute(
        "SELECT cultural_sphere, temporal_era, world_rule_mode, narrative_pov, pov_character_id "
        "FROM setting_profile WHERE book_id = ?",
        (book["id"],),
    ).fetchone()
    assert prof_row is not None
    assert dict(prof_row) == {
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
        "narrative_pov": "first_person",
        "pov_character_id": c1_id,
    }

    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


def test_upgrade_v7_database_with_address_terms_to_v8(tmp_path: Path):
    """1h. DB v7 có sẵn sách, nhân vật và 1 hàng xưng hô -> mở bằng open_database -> lên v8, có 3 cột mới với giá trị mặc định, dữ liệu cũ còn nguyên."""
    db_file = tmp_path / "legacy_v7.db"
    root_dir = Path(__file__).resolve().parent.parent
    schema_path = root_dir / "app" / "storage" / "schema.sql"
    migs_src_dir = root_dir / "app" / "storage" / "migrations"

    temp_mig_dir = tmp_path / "v7_migrations"
    temp_mig_dir.mkdir()
    for mig_name in (
        "002_setting_profile.sql",
        "003_character.sql",
        "004_lore_plot_foreshadow.sql",
        "005_drop_default_register.sql",
        "006_drop_vn_period.sql",
        "007_address_term.sql",
    ):
        (temp_mig_dir / mig_name).write_text(
            (migs_src_dir / mig_name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    raw_conn = sqlite3.connect(str(db_file))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript(schema_path.read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 1

    ver = apply_migrations(raw_conn, temp_mig_dir)
    assert ver == 7
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 7

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách ở v7', 'Mô tả sách v7', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_c1 = raw_conn.execute(
        "INSERT INTO character (book_id, name, deleted) VALUES (?, ?, 0)",
        (book["id"], "Cậu Khoa"),
    )
    c1_id = int(cur_c1.lastrowid)
    cur_c2 = raw_conn.execute(
        "INSERT INTO character (book_id, name, deleted) VALUES (?, ?, 0)",
        (book["id"], "Cháu Tuấn"),
    )
    c2_id = int(cur_c2.lastrowid)

    raw_conn.execute(
        "INSERT INTO address_term ("
        "book_id, speaker_character_id, listener_character_id, "
        "self_term, listener_term, situation, "
        "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
        "change_reason, source"
        ") VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, ?, 'manual')",
        (book["id"], c1_id, c2_id, "cậu", "cháu", "default", "Gặp nhau lần đầu"),
    )
    raw_conn.commit()
    raw_conn.close()

    conn = open_database(db_file)
    assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56

    at_cols = [
        row[1]
        for row in conn.execute("PRAGMA table_info(address_term)").fetchall()
    ]
    assert "self_term_variants" in at_cols
    assert "listener_term_variants" in at_cols
    assert "usage_note" in at_cols

    reloaded_book = get_book(conn, book["id"])
    assert reloaded_book is not None and reloaded_book["title"] == "Sách ở v7"

    term_row = conn.execute(
        "SELECT id, book_id, speaker_character_id, listener_character_id, "
        "self_term, listener_term, valid_from_day, valid_to_day, "
        "from_chapter_number, to_chapter_number, change_reason, source, "
        "self_term_variants, listener_term_variants, usage_note "
        "FROM address_term WHERE book_id = ?",
        (book["id"],),
    ).fetchone()
    assert term_row is not None
    assert term_row["self_term"] == "cậu"
    assert term_row["listener_term"] == "cháu"
    assert term_row["change_reason"] == "Gặp nhau lần đầu"
    assert term_row["self_term_variants"] == "[]"
    assert term_row["listener_term_variants"] == "[]"
    assert term_row["usage_note"] == ""

    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


def test_upgrade_v8_database_with_address_terms_to_v9(tmp_path: Path):
    """1i. DB v8 có sẵn sách, 2 nhân vật, 1 hàng xưng hô và 1 chương có story_day_start -> mở bằng open_database -> lên v9, có 2 bảng mới, dữ liệu cũ còn nguyên."""
    db_file = tmp_path / "legacy_v8.db"
    root_dir = Path(__file__).resolve().parent.parent
    schema_path = root_dir / "app" / "storage" / "schema.sql"
    migs_src_dir = root_dir / "app" / "storage" / "migrations"

    temp_mig_dir = tmp_path / "v8_migrations"
    temp_mig_dir.mkdir()
    for mig_name in (
        "002_setting_profile.sql",
        "003_character.sql",
        "004_lore_plot_foreshadow.sql",
        "005_drop_default_register.sql",
        "006_drop_vn_period.sql",
        "007_address_term.sql",
        "008_address_term_variants.sql",
    ):
        (temp_mig_dir / mig_name).write_text(
            (migs_src_dir / mig_name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    raw_conn = sqlite3.connect(str(db_file))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript(schema_path.read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 1

    ver = apply_migrations(raw_conn, temp_mig_dir)
    assert ver == 8
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 8

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách ở v8', 'Mô tả sách v8', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_c1 = raw_conn.execute(
        "INSERT INTO character (book_id, name, deleted) VALUES (?, ?, 0)",
        (book["id"], "Cháu Ngọc"),
    )
    c1_id = int(cur_c1.lastrowid)
    cur_c2 = raw_conn.execute(
        "INSERT INTO character (book_id, name, deleted) VALUES (?, ?, 0)",
        (book["id"], "Bá Hiền"),
    )
    c2_id = int(cur_c2.lastrowid)

    raw_conn.execute(
        "INSERT INTO address_term ("
        "book_id, speaker_character_id, listener_character_id, "
        "self_term, listener_term, situation, "
        "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
        "change_reason, source, self_term_variants, listener_term_variants, usage_note"
        ") VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, ?, 'manual', '[]', '[]', '')",
        (book["id"], c1_id, c2_id, "cháu", "bá", "default", "Chào hỏi bình thường"),
    )

    cur_chap = raw_conn.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương 1 v8', 0)",
        (book["id"],),
    )
    chap = {"id": int(cur_chap.lastrowid)}
    raw_conn.execute(
        "UPDATE chapter SET story_day_start = 5 WHERE id = ?",
        (chap["id"],),
    )
    raw_conn.commit()
    raw_conn.close()

    conn = open_database(db_file)
    assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert "story_event" in tables
    assert "calendar_mark" in tables

    reloaded_book = get_book(conn, book["id"])
    assert reloaded_book is not None and reloaded_book["title"] == "Sách ở v8"

    chars = conn.execute(
        "SELECT id, name FROM character WHERE book_id = ? ORDER BY id ASC",
        (book["id"],),
    ).fetchall()
    assert len(chars) == 2
    assert chars[0]["name"] == "Cháu Ngọc"
    assert chars[1]["name"] == "Bá Hiền"

    term_row = conn.execute(
        "SELECT self_term, listener_term FROM address_term WHERE book_id = ?",
        (book["id"],),
    ).fetchone()
    assert term_row is not None
    assert term_row["self_term"] == "cháu"
    assert term_row["listener_term"] == "bá"

    reloaded_chap = get_chapter(conn, chap["id"])
    assert reloaded_chap is not None
    assert reloaded_chap["title"] == "Chương 1 v8"
    assert reloaded_chap["story_day_start"] == 5

    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


def test_apply_migrations_success_and_idempotent(tmp_path: Path):
    """2a. Nâng cấp lược đồ với 002_add_note.sql và chạy lại không lỗi."""
    db_file = tmp_path / "novelapp.db"
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()

    mig_002 = mig_dir / "002_add_note.sql"
    mig_002.write_text("CREATE TABLE note (id INTEGER PRIMARY KEY, body TEXT NOT NULL);", encoding="utf-8")

    conn = open_database(db_file)
    conn.execute("PRAGMA user_version = 1;")
    ver = apply_migrations(conn, mig_dir)
    assert ver == 2

    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    assert "note" in tables

    # Gọi lại lần nữa -> vẫn trả 2, không chạy lại CREATE TABLE nên không lỗi
    ver_again = apply_migrations(conn, mig_dir)
    assert ver_again == 2
    conn.close()


def test_apply_migrations_broken_rollback_and_duplicate_version(tmp_path: Path):
    """2b. File 003_broken.sql lỗi giữ nguyên user_version=2; trùng số 002 ném ValueError."""
    db_file = tmp_path / "novelapp.db"
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()

    (mig_dir / "002_add_note.sql").write_text(
        "CREATE TABLE note (id INTEGER PRIMARY KEY);",
        encoding="utf-8",
    )
    conn = open_database(db_file)
    conn.execute("PRAGMA user_version = 1;")
    assert apply_migrations(conn, mig_dir) == 2

    # Thêm 003_broken.sql tạo bảng tạm rồi gặp câu SQL sai
    (mig_dir / "003_broken.sql").write_text(
        "CREATE TABLE temp_broken (id INTEGER PRIMARY KEY);\nTHIS IS INVALID SQL;",
        encoding="utf-8",
    )
    with pytest.raises(sqlite3.Error):
        apply_migrations(conn, mig_dir)

    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    assert "temp_broken" not in tables

    # Xóa 003, thêm một file trùng số 002
    (mig_dir / "003_broken.sql").unlink()
    (mig_dir / "002_duplicate.sql").write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(ValueError) as exc_info:
        apply_migrations(conn, mig_dir)
    assert "002_add_note.sql" in str(exc_info.value)
    assert "002_duplicate.sql" in str(exc_info.value)
    conn.close()


def test_book_crud_and_errors(tmp_path: Path):
    """3. Sách: tạo, lấy, liệt kê, sửa; title rỗng -> ValueError; id lạ -> None / LookupError."""
    conn = open_database(tmp_path / "novelapp.db")

    b1 = create_book(conn, "Sách Một", "Mô tả 1")
    b2 = create_book(conn, "Sách Hai")
    assert b1["id"] == 1
    assert b1["deleted"] == 0
    assert b1["created_at"] == b1["updated_at"]
    assert b2["id"] == 2
    assert b2["description"] == ""

    fetched = get_book(conn, b1["id"])
    assert fetched == b1

    books = list_books(conn)
    assert [b["id"] for b in books] == [1, 2]

    updated = update_book(conn, b1["id"], title="Sách Một (Đã sửa)")
    assert updated["title"] == "Sách Một (Đã sửa)"
    assert updated["description"] == "Mô tả 1"

    with pytest.raises(ValueError):
        create_book(conn, "   \t\n  ")

    with pytest.raises(ValueError):
        update_book(conn, b1["id"], title="   ")

    assert get_book(conn, 9999) is None

    with pytest.raises(LookupError) as exc_info:
        update_book(conn, 9999, title="Tên mới")
    assert "9999" in str(exc_info.value)
    conn.close()


def test_soft_delete_and_undelete_book_and_chapter(tmp_path: Path):
    """4. Xóa mềm rồi lấy lại cho sách (chương giữ lại để kiểm dữ liệu cũ nếu có)."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách thử xóa mềm")
    create_chapter(conn, book["id"], "Chương 1")

    # Xóa mềm sách
    del_book = delete_book(conn, book["id"])
    assert del_book["deleted"] == 1
    assert list_books(conn) == []
    all_books = list_books(conn, include_deleted=True)
    assert len(all_books) == 1 and all_books[0]["deleted"] == 1
    assert get_book(conn, book["id"]) is not None

    # Lấy lại sách
    undel_book = undelete_book(conn, book["id"])
    assert undel_book["deleted"] == 0
    assert len(list_books(conn)) == 1
    conn.close()


def test_chapter_auto_increment_number_including_deleted(tmp_path: Path):
    """5. Số chương tự tăng: tạo 2 chương -> 1, 2; đánh dấu chương 2 deleted=1 rồi tạo mới -> 3."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách đếm chương")

    c1 = create_chapter(conn, book["id"], "Mở đầu")
    c2 = create_chapter(conn, book["id"], "Biến cố")
    assert c1["number"] == 1
    assert c2["number"] == 2

    conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (c2["id"],))
    conn.commit()
    c3 = create_chapter(conn, book["id"], "Cao trào")
    assert c3["number"] == 3

    updated_c3 = update_chapter(conn, c3["id"], title="Cao trào mới", number=5)
    assert updated_c3["title"] == "Cao trào mới"
    assert updated_c3["number"] == 5
    conn.close()


def test_save_chapter_content_three_versions(tmp_path: Path):
    """6. Lưu 3 lần -> 3 phiên bản, thứ tự đúng, sha256 đúng, current_chapter_version_id trỏ bản 3."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách phiên bản")
    chap = create_chapter(conn, book["id"], "Chương 1")
    assert chap["current_chapter_version_id"] is None

    v1 = save_chapter_content(conn, chap["id"], "Nội dung bản 1")
    v2 = save_chapter_content(conn, chap["id"], "Nội dung bản 2")
    v3 = save_chapter_content(conn, chap["id"], "Nội dung bản 3")

    versions = list_chapter_versions(conn, chap["id"])
    assert len(versions) == 3
    assert [v["id"] for v in versions] == [v1["id"], v2["id"], v3["id"]]

    for idx, ver in enumerate(versions, start=1):
        expected_text = f"Nội dung bản {idx}"
        expected_sha = hashlib.sha256(expected_text.encode("utf-8")).hexdigest()
        assert ver["content"] == expected_text
        assert ver["sha256"] == expected_sha
        assert ver["source"] == "manual"
        assert get_chapter_version(conn, ver["id"]) == ver

    chap_now = get_chapter(conn, chap["id"])
    assert chap_now is not None
    assert chap_now["current_chapter_version_id"] == v3["id"]
    conn.close()


def test_restore_chapter_version_creates_fourth_version(tmp_path: Path):
    """7. Khôi phục bản 1 -> tạo bản 4 có source='restore', nội dung/sha256 bằng bản 1, bản 1-3 giữ nguyên."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách khôi phục")
    chap = create_chapter(conn, book["id"], "Chương 1")

    v1 = save_chapter_content(conn, chap["id"], "Bản nháp đầu tiên")
    v2 = save_chapter_content(conn, chap["id"], "Bản AI viết", source="ai_draft")
    v3 = save_chapter_content(conn, chap["id"], "Bản AI tinh chỉnh", source="ai_refine")

    v4 = restore_chapter_version(conn, chap["id"], v1["id"])
    assert v4["id"] > v3["id"]
    assert v4["source"] == "restore"
    assert v4["content"] == v1["content"]
    assert v4["sha256"] == v1["sha256"]

    versions = list_chapter_versions(conn, chap["id"])
    assert len(versions) == 4
    assert versions[0] == v1
    assert versions[1] == v2
    assert versions[2] == v3
    assert versions[3] == v4

    chap_now = get_chapter(conn, chap["id"])
    assert chap_now is not None
    assert chap_now["current_chapter_version_id"] == v4["id"]
    conn.close()


def test_version_and_restore_validation_errors(tmp_path: Path):
    """8. Khôi phục bản của chương khác -> ValueError; source='abc' -> ValueError; chương không có -> LookupError."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách kiểm lỗi")
    c1 = create_chapter(conn, book["id"], "Chương 1")
    c2 = create_chapter(conn, book["id"], "Chương 2")

    v_c2 = save_chapter_content(conn, c2["id"], "Nội dung của chương 2")

    with pytest.raises(ValueError):
        restore_chapter_version(conn, c1["id"], v_c2["id"])

    with pytest.raises(ValueError):
        save_chapter_content(conn, c1["id"], "Nội dung", source="abc")

    with pytest.raises(LookupError):
        save_chapter_content(conn, 9999, "Nội dung")

    with pytest.raises(LookupError):
        create_chapter(conn, 9999, "Chương của sách không tồn tại")
    conn.close()


def test_nfd_to_nfc_normalization(tmp_path: Path):
    """9. NFD -> NFC cho tiêu đề sách, tiêu đề chương và nội dung chương; sha256 tính trên NFC."""
    conn = open_database(tmp_path / "novelapp.db")
    sample_nfc = unicodedata.normalize("NFC", "Nguyễn Thị Hoà, tiếng Việt")
    sample_nfd = unicodedata.normalize("NFD", "Nguyễn Thị Hoà, tiếng Việt")
    assert sample_nfc != sample_nfd

    book = create_book(conn, sample_nfd, description=sample_nfd)
    chap = create_chapter(conn, book["id"], sample_nfd)
    ver = save_chapter_content(conn, chap["id"], sample_nfd)

    read_book = get_book(conn, book["id"])
    read_chap = get_chapter(conn, chap["id"])
    read_ver = get_chapter_version(conn, ver["id"])

    assert read_book is not None and read_chap is not None and read_ver is not None
    assert read_book["title"] == sample_nfc
    assert unicodedata.is_normalized("NFC", read_book["title"])
    assert read_book["description"] == sample_nfc
    assert unicodedata.is_normalized("NFC", read_book["description"])

    assert read_chap["title"] == sample_nfc
    assert unicodedata.is_normalized("NFC", read_chap["title"])

    assert read_ver["content"] == sample_nfc
    assert unicodedata.is_normalized("NFC", read_ver["content"])
    expected_sha = hashlib.sha256(sample_nfc.encode("utf-8")).hexdigest()
    assert read_ver["sha256"] == expected_sha
    conn.close()


def test_foreign_key_constraint_enforced(tmp_path: Path):
    """10. Thêm thẳng bằng SQL một chapter có book_id không tồn tại -> sqlite3.IntegrityError."""
    conn = open_database(tmp_path / "novelapp.db")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO chapter (book_id, number, title, deleted) VALUES (9999, 1, 'Lỗi FK', 0)"
        )
    conn.close()


def test_identical_content_still_creates_new_version(tmp_path: Path):
    """Lưu hai lần cùng nội dung vẫn tạo hai phiên bản riêng biệt."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách trùng nội dung")
    chap = create_chapter(conn, book["id"], "Chương 1")

    v1 = save_chapter_content(conn, chap["id"], "Cùng một nội dung")
    v2 = save_chapter_content(conn, chap["id"], "Cùng một nội dung")
    assert v2["id"] != v1["id"]
    assert len(list_chapter_versions(conn, chap["id"])) == 2
    conn.close()


def test_operate_on_soft_deleted_items_allowed(tmp_path: Path):
    """Cho phép thao tác (sửa, lưu phiên bản, lấy thông tin) trên mục đang ở thùng rác."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách trong thùng rác")
    chap = create_chapter(conn, book["id"], "Chương trong thùng rác")

    delete_book(conn, book["id"])
    conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (chap["id"],))
    conn.commit()

    updated_book = update_book(conn, book["id"], description="Mô tả mới khi đã xóa mềm")
    assert updated_book["deleted"] == 1
    assert updated_book["description"] == "Mô tả mới khi đã xóa mềm"

    ver = save_chapter_content(conn, chap["id"], "Nội dung lưu khi chương đang ở thùng rác")
    assert ver["content"] == "Nội dung lưu khi chương đang ở thùng rác"
    conn.close()


def test_apply_migrations_comment_with_semicolon(tmp_path: Path):
    """Ý 0 (a): File nâng cấp có chú thích chứa dấu ';' chạy thành công, user_version = 2."""
    db_file = tmp_path / "novelapp.db"
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()

    (mig_dir / "002_comment_semi.sql").write_text(
        "-- Bảng ghi chú; dùng cho GĐ3\nCREATE TABLE note (id INTEGER PRIMARY KEY);",
        encoding="utf-8",
    )

    conn = open_database(db_file)
    conn.execute("PRAGMA user_version = 1;")
    ver = apply_migrations(conn, mig_dir)
    assert ver == 2
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    conn.execute("INSERT INTO note (id) VALUES (1)")
    assert conn.execute("SELECT id FROM note").fetchone()[0] == 1
    conn.close()


def test_apply_migrations_string_literal_with_semicolon(tmp_path: Path):
    """Ý 0 (b): File nâng cấp có chuỗi mặc định chứa dấu ';' chạy thành công, đọc lại đúng 'a;b'."""
    db_file = tmp_path / "novelapp.db"
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()

    (mig_dir / "002_default_semi.sql").write_text(
        "CREATE TABLE note (id INTEGER PRIMARY KEY, body TEXT NOT NULL DEFAULT 'a;b');",
        encoding="utf-8",
    )

    conn = open_database(db_file)
    conn.execute("PRAGMA user_version = 1;")
    ver = apply_migrations(conn, mig_dir)
    assert ver == 2
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    conn.execute("INSERT INTO note DEFAULT VALUES")
    row = conn.execute("SELECT body FROM note WHERE id = 1").fetchone()
    assert row is not None
    assert row["body"] == "a;b"
    conn.close()


def test_apply_migrations_with_trigger(tmp_path: Path):
    """Ý 0 (c): File nâng cấp có CREATE TRIGGER chạy thành công, trigger hoạt động đúng."""
    db_file = tmp_path / "novelapp.db"
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()

    (mig_dir / "002_trigger.sql").write_text(
        "CREATE TABLE note (id INTEGER PRIMARY KEY, n INTEGER);\n"
        "CREATE TRIGGER note_set_n AFTER INSERT ON note "
        "BEGIN UPDATE note SET n = 1 WHERE id = new.id; END;",
        encoding="utf-8",
    )

    conn = open_database(db_file)
    conn.execute("PRAGMA user_version = 1;")
    ver = apply_migrations(conn, mig_dir)
    assert ver == 2
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    conn.execute("INSERT INTO note (id) VALUES (1)")
    row = conn.execute("SELECT n FROM note WHERE id = 1").fetchone()
    assert row is not None
    assert row["n"] == 1
    conn.close()


def test_apply_migrations_mid_file_error_rolls_back_all_and_keeps_connection_usable(tmp_path: Path):
    """Ý 0: File 002_broken.sql lỗi giữa chừng -> hoàn tác cả a lẫn b, user_version=1, vẫn create_book được."""
    db_file = tmp_path / "novelapp.db"
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()

    (mig_dir / "002_broken.sql").write_text(
        "CREATE TABLE a (id INTEGER);\n"
        "CREATE TABLE b (id INTEGER);\n"
        "SYNTAX ERROR HERE;",
        encoding="utf-8",
    )

    conn = open_database(db_file)
    conn.execute("PRAGMA user_version = 1;")
    with pytest.raises(sqlite3.Error) as exc_info:
        apply_migrations(conn, mig_dir)

    assert "002_broken.sql" in str(exc_info.value)
    assert not conn.in_transaction
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1

    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    assert "a" not in tables
    assert "b" not in tables

    book = create_book(conn, "Sách sau khi nâng cấp lỗi")
    assert book["title"] == "Sách sau khi nâng cấp lỗi"
    conn.close()


def test_purge_chapter_removes_chapter_and_versions_keeps_other_chapters(tmp_path: Path):
    """5.1.4: Xóa hẳn chương trong thùng rác -> mất chapter và chapter_version của chương đó, chương khác cùng sách còn nguyên."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách thử xóa hẳn chương")
    c1 = create_chapter(conn, book["id"], "Chương 1")
    c2 = create_chapter(conn, book["id"], "Chương 2")

    save_chapter_content(conn, c1["id"], "Bản 1 của chương 1")
    save_chapter_content(conn, c1["id"], "Bản 2 của chương 1")
    v_c2 = save_chapter_content(conn, c2["id"], "Bản 1 của chương 2")

    purge_chapter(conn, c1["id"])

    assert get_chapter(conn, c1["id"]) is None
    assert list_chapter_versions(conn, c1["id"]) == []
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM chapter_version WHERE chapter_id = ?",
            (c1["id"],),
        ).fetchone()[0]
        == 0
    )

    # Chương 2 cùng sách vẫn còn nguyên và giữ nguyên số thứ tự
    remaining_c2 = get_chapter(conn, c2["id"])
    assert remaining_c2 is not None
    assert remaining_c2["number"] == 2
    assert remaining_c2["current_chapter_version_id"] == v_c2["id"]
    assert len(list_chapter_versions(conn, c2["id"])) == 1
    conn.close()


def test_purge_chapter_errors_when_not_in_trash_or_not_found(tmp_path: Path):
    """5.1.4: purge_chapter xóa được chương bất kể deleted; không tồn tại -> LookupError."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách kiểm lỗi xóa hẳn chương")
    chap = create_chapter(conn, book["id"], "Chương đang hoạt động")
    save_chapter_content(conn, chap["id"], "Nội dung đang có")

    purge_chapter(conn, chap["id"])
    assert get_chapter(conn, chap["id"]) is None

    with pytest.raises(LookupError):
        purge_chapter(conn, 9999)
    conn.close()


def test_purge_book_removes_book_chapters_and_versions_keeps_other_books(tmp_path: Path):
    """5.1.4: Xóa hẳn sách trong thùng rác -> mất book, mọi chapter và chapter_version của sách, sách khác còn nguyên."""
    conn = open_database(tmp_path / "novelapp.db")
    b1 = create_book(conn, "Sách 1 sẽ xóa hẳn")
    b2 = create_book(conn, "Sách 2 giữ lại")

    b1_c1 = create_chapter(conn, b1["id"], "Chương 1 sách 1 (chưa xóa mềm)")
    b1_c2 = create_chapter(conn, b1["id"], "Chương 2 sách 1 (đã xóa mềm)")
    save_chapter_content(conn, b1_c1["id"], "Nội dung c1 b1")
    save_chapter_content(conn, b1_c2["id"], "Nội dung c2 b1")
    conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (b1_c2["id"],))
    conn.commit()

    b2_c1 = create_chapter(conn, b2["id"], "Chương 1 sách 2")
    v_b2 = save_chapter_content(conn, b2_c1["id"], "Nội dung c1 b2")

    delete_book(conn, b1["id"])
    purge_book(conn, b1["id"])

    assert get_book(conn, b1["id"]) is None
    assert get_chapter(conn, b1_c1["id"]) is None
    assert get_chapter(conn, b1_c2["id"]) is None
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM chapter WHERE book_id = ?",
            (b1["id"],),
        ).fetchone()[0]
        == 0
    )
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM chapter_version WHERE chapter_id IN (?, ?)",
            (b1_c1["id"], b1_c2["id"]),
        ).fetchone()[0]
        == 0
    )

    # Sách 2 và chương/phiên bản của sách 2 còn nguyên
    assert get_book(conn, b2["id"]) is not None
    assert get_chapter(conn, b2_c1["id"]) is not None
    assert get_chapter_version(conn, v_b2["id"]) is not None
    conn.close()


def test_purge_book_errors_when_not_in_trash_or_not_found(tmp_path: Path):
    """5.1.4: purge_book khi sách chưa ở thùng rác -> ValueError; không tồn tại -> LookupError."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách đang mở")
    create_chapter(conn, book["id"], "Chương 1")

    with pytest.raises(ValueError) as exc_val:
        purge_book(conn, book["id"])
    assert str(exc_val.value) == "Chỉ xóa hẳn được sách đang ở thùng rác."
    assert get_book(conn, book["id"]) is not None

    with pytest.raises(LookupError):
        purge_book(conn, 9999)
    conn.close()


def test_migrate_v11_to_v12_adds_chapter_plan_and_keeps_data(tmp_path: Path):
    """DB ở user_version 11 mở bằng mã mới -> lên 12, có bảng chapter_plan, dữ liệu cũ còn nguyên."""
    storage_dir = Path(__file__).resolve().parent.parent / "app" / "storage"
    schema_path = storage_dir / "schema.sql"
    real_mig_dir = storage_dir / "migrations"
    temp_mig_dir = tmp_path / "migs_v11"
    temp_mig_dir.mkdir()
    for ver_prefix in ("002_", "003_", "004_", "005_", "006_", "007_", "008_", "009_", "010_", "011_"):
        for mig in real_mig_dir.glob(f"{ver_prefix}*.sql"):
            (temp_mig_dir / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_file = tmp_path / "v11_old.db"
    raw_conn = sqlite3.connect(str(db_file))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript(schema_path.read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw_conn, temp_mig_dir) == 11

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách ở v11', 'Dữ liệu trước 4.5', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_chap = raw_conn.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương cũ', 0)",
        (book["id"],),
    )
    chap = {"id": int(cur_chap.lastrowid)}
    raw_conn.execute(
        "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
        "VALUES (?, 'Giữ lại', 'awaiting_outline_approval', '2026-11-14T08:00:00+07:00')",
        (chap["id"],),
    )
    raw_conn.commit()
    raw_conn.close()

    conn = open_database(db_file)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "chapter_plan" in tables
        reloaded_book = get_book(conn, book["id"])
        assert reloaded_book is not None and reloaded_book["title"] == "Sách ở v11"
        run_row = conn.execute(
            "SELECT direction, status FROM writing_run WHERE chapter_id = ?",
            (chap["id"],),
        ).fetchone()
        assert run_row is not None and run_row["direction"] == "Giữ lại"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()




