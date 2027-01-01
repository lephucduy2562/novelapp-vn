"""Kiểm thử an toàn cơ sở dữ liệu: test dùng DB tạm và sao lưu trước khi nâng cấp."""

from __future__ import annotations

from pathlib import Path
import re
import sqlite3

import pytest

import app.storage.database
from app.main import create_app
from app.storage import apply_migrations, create_book, get_book, open_database
from app.storage.database import _default_db_path as _real_default_db_path

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _snapshot_file_state(path: Path) -> tuple[bool, int | None, int | None]:
    if not path.exists():
        return (False, None, None)
    stat = path.stat()
    return (True, stat.st_size, stat.st_mtime_ns)


def _create_v25_database(tmp_path: Path, db_name: str = "v25.db") -> tuple[Path, int]:
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    real_mig_dir = storage_dir / "migrations"
    v25_migs_dir = tmp_path / "migs_v25"
    v25_migs_dir.mkdir(exist_ok=True)
    for mig in sorted(real_mig_dir.glob("*.sql")):
        ver = int(mig.name.split("_", 1)[0])
        if ver <= 25:
            (v25_migs_dir / mig.name).write_text(
                mig.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

    db_path = tmp_path / db_name
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    try:
        raw.executescript(schema_sql)
        raw.execute("PRAGMA foreign_keys = ON;")
        assert apply_migrations(raw, v25_migs_dir) == 25
        cur_book = raw.execute(
            "INSERT INTO book (title, description, created_at, updated_at, deleted) "
            "VALUES ('Sách thử sao lưu', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
        )
        book_id = int(cur_book.lastrowid)
        raw.commit()
        return db_path, book_id
    finally:
        raw.close()


def test_a_real_default_db_path_points_to_data_dir() -> None:
    """(a) Hàm _default_db_path thật trỏ đúng tới <gốc repo>/data/novelapp.db."""
    assert _real_default_db_path().resolve() == (_REPO_ROOT / "data" / "novelapp.db").resolve()


def test_b_open_database_without_args_uses_tmp_db(tmp_path: Path) -> None:
    """(b) Gọi open_database() không đối số không đụng DB thật, tạo DB tạm bản 26."""
    real_db = _real_default_db_path()
    before_state = _snapshot_file_state(real_db)

    conn = open_database()
    try:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    finally:
        conn.close()

    assert _snapshot_file_state(real_db) == before_state
    tmp_db = tmp_path / "default_novelapp.db"
    assert tmp_db.is_file()
    assert version == 56


def test_c_create_app_without_args_uses_tmp_db(tmp_path: Path) -> None:
    """(c) Gọi create_app() không đối số không đụng DB thật."""
    real_db = _real_default_db_path()
    before_state = _snapshot_file_state(real_db)

    app_instance = create_app()
    assert app_instance is not None

    assert _snapshot_file_state(real_db) == before_state
    tmp_db = tmp_path / "default_novelapp.db"
    assert tmp_db.is_file()
    check_conn = sqlite3.connect(str(tmp_db))
    try:
        assert int(check_conn.execute("PRAGMA user_version").fetchone()[0])  == 56
    finally:
        check_conn.close()


def test_d_backup_created_before_upgrade_from_v25(tmp_path: Path) -> None:
    """(d) Mở DB bản 025 tạo đúng 1 file .bak giống hệt bytes cũ rồi nâng cấp lên 26."""
    db_path, book_id = _create_v25_database(tmp_path)
    before_bytes = db_path.read_bytes()

    conn = open_database(db_path)
    try:
        assert int(conn.execute("PRAGMA user_version").fetchone()[0])  == 56
        book = get_book(conn, book_id)
        assert book is not None
        assert book["title"] == "Sách thử sao lưu"
    finally:
        conn.close()

    bak_files = list(db_path.parent.glob("*.bak"))
    assert len(bak_files) == 1
    pattern = rf"^{re.escape(db_path.name)}\.v025_\d{{8}}_\d{{6}}\.bak$"
    assert re.match(pattern, bak_files[0].name)
    assert bak_files[0].read_bytes() == before_bytes


def test_e_reopen_latest_db_does_not_create_extra_backup(tmp_path: Path) -> None:
    """(e) Mở lại DB đã nâng cấp lên bản mới nhất không sinh thêm file .bak."""
    db_path, _ = _create_v25_database(tmp_path)

    conn1 = open_database(db_path)
    conn1.close()
    assert len(list(db_path.parent.glob("*.bak"))) == 1

    conn2 = open_database(db_path)
    conn2.close()
    assert len(list(db_path.parent.glob("*.bak"))) == 1


def test_f_open_new_database_does_not_create_backup(tmp_path: Path) -> None:
    """(f) Mở đường dẫn DB chưa tồn tại không tạo file .bak."""
    fresh_dir = tmp_path / "fresh"
    conn = open_database(fresh_dir / "brand_new.db")
    conn.close()

    assert list(fresh_dir.glob("*.bak")) == []


def test_g_backup_failure_aborts_upgrade(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(g) Sao lưu gặp OSError phải báo lỗi rõ và không nâng cấp DB."""
    db_path, _ = _create_v25_database(tmp_path)

    def _fail_copy2(*_args: object, **_kwargs: object) -> None:
        raise OSError("x")

    monkeypatch.setattr(app.storage.database.shutil, "copy2", _fail_copy2)

    with pytest.raises(
        OSError,
        match=r"Không sao lưu được cơ sở dữ liệu trước khi nâng cấp: x",
    ):
        open_database(db_path)

    check_conn = sqlite3.connect(str(db_path))
    try:
        assert int(check_conn.execute("PRAGMA user_version").fetchone()[0]) == 25
    finally:
        check_conn.close()
