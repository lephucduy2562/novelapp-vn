"""Mở kết nối SQLite, khởi tạo lược đồ gốc và nâng cấp lược đồ theo từng bước.

Lưu ý: Các file nâng cấp (*.sql) được chạy trọn vẹn trong một giao dịch do
apply_migrations quản lý, vì vậy file nâng cấp không tự viết BEGIN/COMMIT.
"""

from datetime import datetime
from pathlib import Path
import re
import shutil
import sqlite3

_MIGRATION_FILE_RE = re.compile(r"^(\d{3})_([a-z0-9_]+)\.sql$")


def _default_db_path() -> Path:
    """Trả về đường dẫn mặc định tới file cơ sở dữ liệu của ứng dụng."""
    storage_dir = Path(__file__).resolve().parent
    repo_root = storage_dir.parent.parent
    return repo_root / "data" / "novelapp.db"


def _latest_migration_version(migrations_dir: Path | None = None) -> int:
    """Trả về số phiên bản lớn nhất trong thư mục file nâng cấp."""
    if migrations_dir is None:
        mig_path = Path(__file__).resolve().parent / "migrations"
    else:
        mig_path = Path(migrations_dir)

    if not mig_path.exists() or not mig_path.is_dir():
        return 0

    latest = 0
    for entry in mig_path.iterdir():
        if not entry.is_file():
            continue
        match = _MIGRATION_FILE_RE.match(entry.name)
        if match:
            ver = int(match.group(1))
            if ver > latest:
                latest = ver
    return latest


def _get_user_version(connection: sqlite3.Connection) -> int:
    row = connection.execute("PRAGMA user_version").fetchone()
    return int(row[0]) if row else 0


def open_database(path: Path | str | None = None) -> sqlite3.Connection:
    """Mở (hoặc tạo mới) cơ sở dữ liệu SQLite và nâng cấp lược đồ nếu cần."""
    storage_dir = Path(__file__).resolve().parent

    if path is None:
        db_path = _default_db_path()
    else:
        db_path = Path(path)

    db_path.parent.mkdir(parents=True, exist_ok=True)

    if db_path.is_file() and db_path.stat().st_size > 0:
        ro_conn = sqlite3.connect(
            f"{db_path.resolve().as_uri()}?mode=ro",
            uri=True,
        )
        try:
            existing_version = _get_user_version(ro_conn)
        finally:
            ro_conn.close()

        latest_version = _latest_migration_version(storage_dir / "migrations")
        if 1 <= existing_version < latest_version:
            backup_path = db_path.with_name(
                f"{db_path.name}.v{existing_version:03d}_{datetime.now():%Y%m%d_%H%M%S}.bak"
            )
            try:
                shutil.copy2(db_path, backup_path)
            except OSError as err:
                raise OSError(
                    f"Không sao lưu được cơ sở dữ liệu trước khi nâng cấp: {err}"
                ) from err

    connection = sqlite3.connect(str(db_path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON;")

    if _get_user_version(connection) == 0:
        schema_path = storage_dir / "schema.sql"
        schema_sql = schema_path.read_text(encoding="utf-8")
        connection.executescript(schema_sql)
        connection.execute("PRAGMA foreign_keys = ON;")

    apply_migrations(connection)
    return connection


def apply_migrations(
    connection: sqlite3.Connection,
    migrations_dir: Path | str | None = None,
) -> int:
    """Áp dụng các bản nâng cấp lược đồ lớn hơn user_version hiện tại."""
    if migrations_dir is None:
        mig_path = Path(__file__).resolve().parent / "migrations"
    else:
        mig_path = Path(migrations_dir)

    current_version = _get_user_version(connection)
    if not mig_path.exists() or not mig_path.is_dir():
        return current_version

    migrations_by_ver: dict[int, Path] = {}
    for entry in sorted(mig_path.iterdir(), key=lambda p: p.name):
        if not entry.is_file():
            continue
        match = _MIGRATION_FILE_RE.match(entry.name)
        if not match:
            continue
        ver = int(match.group(1))
        if ver in migrations_by_ver:
            existing_name = migrations_by_ver[ver].name
            raise ValueError(
                f"Phát hiện hai file nâng cấp trùng số phiên bản {ver:03d}: "
                f"'{existing_name}' và '{entry.name}'."
            )
        migrations_by_ver[ver] = entry

    for ver in sorted(migrations_by_ver.keys()):
        if ver <= current_version:
            continue
        mig_file = migrations_by_ver[ver]
        sql = mig_file.read_text(encoding="utf-8")

        was_fk_on = bool(connection.execute("PRAGMA foreign_keys").fetchone()[0])
        try:
            if was_fk_on:
                connection.execute("PRAGMA foreign_keys = OFF;")
            connection.executescript(
                "BEGIN;\n" + sql + f"\nPRAGMA user_version = {ver};\n"
            )
            if was_fk_on:
                fk_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
                if fk_errors:
                    first = fk_errors[0]
                    raise sqlite3.IntegrityError(
                        f"Vi phạm khóa ngoại (bảng '{first[0]}', rowid={first[1]} trỏ tới '{first[2]}'; "
                        f"tổng {len(fk_errors)} dòng lỗi)"
                    )
            if connection.in_transaction:
                connection.commit()
            current_version = ver
        except sqlite3.Error as err:
            if connection.in_transaction:
                connection.rollback()
            raise type(err)(
                f"Lỗi khi chạy file nâng cấp {mig_file.name}: {err}"
            ) from err
        finally:
            if was_fk_on:
                connection.execute("PRAGMA foreign_keys = ON;")

    return _get_user_version(connection)
