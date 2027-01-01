"""Sao lưu và khôi phục cơ sở dữ liệu dưới dạng file nén zip."""

from datetime import datetime
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from typing import Any
import zipfile

from app import config as app_config
from app.storage.database import open_database

_BACKUP_FILENAME_RE = re.compile(r"^novelapp_(\d{8})_(\d{6})(?:_(\d+))?\.zip$")


def _resolve_db_path(database_path: Path | str | None) -> Path:
    if database_path is None:
        return app_config._REPO_ROOT / "data" / "novelapp.db"
    return Path(database_path)


def _resolve_backups_dir(
    backups_dir: Path | str | None,
    database_path: Path | str | None,
) -> Path:
    if backups_dir is not None:
        return Path(backups_dir)
    db_path = _resolve_db_path(database_path)
    return db_path.parent / "backups"


def _resolve_config_path(config_path: Path | str | None) -> Path:
    if config_path is not None:
        return Path(config_path)
    return app_config._REPO_ROOT / "data" / "config.toml"


def _next_backup_filename(b_dir: Path) -> str:
    now = datetime.now()
    stamp = now.strftime("%Y%m%d_%H%M%S")
    base_name = f"novelapp_{stamp}.zip"
    if not (b_dir / base_name).exists():
        return base_name
    suffix = 1
    while True:
        candidate = f"novelapp_{stamp}_{suffix}.zip"
        if not (b_dir / candidate).exists():
            return candidate
        suffix += 1


def _parse_created_at_from_name(name: str) -> str:
    m = _BACKUP_FILENAME_RE.match(name)
    if not m:
        return ""
    date_part, time_part, _ = m.groups()
    try:
        dt = datetime.strptime(f"{date_part}_{time_part}", "%Y%m%d_%H%M%S")
        return dt.isoformat(timespec="seconds")
    except ValueError:
        return ""


def _backup_sort_key(name: str) -> tuple[str, str, int]:
    m = _BACKUP_FILENAME_RE.match(name)
    if not m:
        return ("", "", 0)
    date_part, time_part, idx_part = m.groups()
    idx_num = int(idx_part) if idx_part is not None else 0
    return (date_part, time_part, idx_num)


def _zip_has_config(zip_path: Path) -> bool:
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            return "config.toml" in zf.namelist()
    except Exception:
        return False


def create_backup(
    database_path: Path | str | None = None,
    include_config: bool = False,
    backups_dir: Path | str | None = None,
    config_path: Path | str | None = None,
) -> str:
    """Tạo bản sao lưu zip nhất quán của novelapp.db (và tùy chọn config.toml)."""
    db_path = _resolve_db_path(database_path)
    b_dir = _resolve_backups_dir(backups_dir, database_path)
    cfg_path = _resolve_config_path(config_path)

    b_dir.mkdir(parents=True, exist_ok=True)

    # Đảm bảo DB tồn tại và có lược đồ
    src_conn = open_database(db_path)

    fd, tmp_db_name = tempfile.mkstemp(prefix=".backup_db_", suffix=".db", dir=str(b_dir))
    os.close(fd)
    tmp_db_path = Path(tmp_db_name)

    try:
        dst_conn = sqlite3.connect(str(tmp_db_path))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        backup_name = _next_backup_filename(b_dir)
        zip_path = b_dir / backup_name

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(tmp_db_path, arcname="novelapp.db")
            if include_config and cfg_path.is_file():
                zf.write(cfg_path, arcname="config.toml")

        return backup_name
    finally:
        if tmp_db_path.exists():
            try:
                tmp_db_path.unlink()
            except OSError:
                pass


def list_backups(
    backups_dir: Path | str | None = None,
    database_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách các bản sao lưu hợp lệ trong backups_dir (mới nhất trước)."""
    b_dir = _resolve_backups_dir(backups_dir, database_path)
    if not b_dir.exists() or not b_dir.is_dir():
        return []

    matched_files: list[Path] = []
    for entry in b_dir.iterdir():
        if entry.is_file() and _BACKUP_FILENAME_RE.match(entry.name):
            matched_files.append(entry)

    matched_files.sort(key=lambda p: _backup_sort_key(p.name), reverse=True)

    results: list[dict[str, Any]] = []
    for zpath in matched_files:
        stat = zpath.stat()
        results.append(
            {
                "backup_name": zpath.name,
                "size_bytes": int(stat.st_size),
                "created_at": _parse_created_at_from_name(zpath.name),
                "include_config": _zip_has_config(zpath),
            }
        )
    return results


def _validate_sqlite_backup_file(tmp_db_path: Path) -> None:
    from app.api import _tag_error

    try:
        conn = sqlite3.connect(str(tmp_db_path))
    except sqlite3.Error as err:
        raise _tag_error(
            ValueError(f"File cơ sở dữ liệu trong bản sao lưu không mở được: {err}"),
            "cc_restore_bad",
        ) from err

    try:
        ic_row = conn.execute("PRAGMA integrity_check").fetchone()
        if not ic_row or str(ic_row[0]).lower() != "ok":
            raise _tag_error(
                ValueError("Cơ sở dữ liệu trong bản sao lưu bị hỏng (integrity_check không đạt)."),
                "cc_restore_bad",
            )

        uv_row = conn.execute("PRAGMA user_version").fetchone()
        user_version = int(uv_row[0]) if uv_row else 0
        if user_version < 1:
            raise _tag_error(
                ValueError("Cơ sở dữ liệu trong bản sao lưu không hợp lệ (user_version < 1)."),
                "cc_restore_bad",
            )

        tbl_row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='book'"
        ).fetchone()
        if not tbl_row:
            raise _tag_error(
                ValueError("Cơ sở dữ liệu trong bản sao lưu thiếu bảng dữ liệu bắt buộc ('book')."),
                "cc_restore_bad",
            )
    except sqlite3.Error as err:
        raise _tag_error(
            ValueError("File trong bản sao lưu không phải cơ sở dữ liệu SQLite hợp lệ."),
            "cc_restore_bad",
        ) from err
    finally:
        conn.close()


def restore_backup(
    backup_name: str,
    database_path: Path | str | None = None,
    backups_dir: Path | str | None = None,
) -> str:
    """Khôi phục cơ sở dữ liệu từ một bản sao lưu zip sau khi tự sao lưu bản hiện tại."""
    if not isinstance(backup_name, str) or not _BACKUP_FILENAME_RE.match(backup_name):
        raise ValueError("Tên bản sao lưu không hợp lệ.")

    db_path = _resolve_db_path(database_path)
    b_dir = _resolve_backups_dir(backups_dir, database_path)
    zip_path = b_dir / backup_name

    if not zip_path.is_file():
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy bản sao lưu '{backup_name}'."),
            "cc_restore_missing",
        )

    fd, tmp_db_name = tempfile.mkstemp(prefix=".restore_db_", suffix=".db", dir=str(b_dir))
    os.close(fd)
    tmp_db_path = Path(tmp_db_name)

    try:
        # 1. Kiểm tra file zip và trích xuất riêng mục novelapp.db ra file tạm
        from app.api import _tag_error

        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                if "novelapp.db" not in zf.namelist():
                    raise _tag_error(
                        ValueError("Bản sao lưu không chứa file 'novelapp.db'."),
                        "cc_restore_bad",
                    )
                with zf.open("novelapp.db") as src_stream, open(tmp_db_path, "wb") as dst_file:
                    while True:
                        chunk = src_stream.read(65536)
                        if not chunk:
                            break
                        dst_file.write(chunk)
        except zipfile.BadZipFile as err:
            raise _tag_error(
                ValueError("File sao lưu không phải định dạng zip hợp lệ."),
                "cc_restore_bad",
            ) from err

        # 2. Kiểm tra tính toàn vẹn của DB trong file tạm trước khi đụng vào DB hiện tại
        _validate_sqlite_backup_file(tmp_db_path)

        # 3. Tự sao lưu bản hiện tại (không kèm cấu hình)
        safety_backup_name = create_backup(
            database_path=db_path,
            include_config=False,
            backups_dir=b_dir,
        )

        # 4. Chép từ file tạm sang DB hiện tại bằng API sao lưu của sqlite
        db_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_conn = sqlite3.connect(str(tmp_db_path))
        target_conn = sqlite3.connect(str(db_path))
        try:
            tmp_conn.backup(target_conn)
        finally:
            target_conn.close()
            tmp_conn.close()

        # Mở qua open_database để chạy nâng cấp lược đồ nếu bản sao lưu ở phiên bản cũ hơn
        upgraded_conn = open_database(db_path)
        upgraded_conn.close()

        return safety_backup_name
    finally:
        if tmp_db_path.exists():
            try:
                tmp_db_path.unlink()
            except OSError:
                pass
