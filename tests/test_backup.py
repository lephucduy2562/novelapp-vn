"""Bộ kiểm thử cho đơn vị sao lưu, khôi phục và xuất văn bản (app/backup/)."""

from pathlib import Path
import sqlite3
import zipfile

import pytest

from app.backup import (
    create_backup,
    export_book,
    export_chapter,
    list_backups,
    restore_backup,
)
from app.storage import (
    create_book,
    create_chapter,
    list_books,
    list_chapters,
    open_database,
    save_chapter_content,
)


def _setup_sample_db(db_path: Path) -> tuple[int, int]:
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Hồi ức mùa hạ ở phố Hàng Đường", "Truyện ngắn Hà Nội")
        chap = create_chapter(conn, book["id"], "Tiếng ve đầu mùa")
        save_chapter_content(conn, chap["id"], "Nắng chiều trải dài trên mái ngói cổ.")
        return int(book["id"]), int(chap["id"])
    finally:
        conn.close()


def test_backup_default_excludes_config_even_when_present(tmp_path: Path):
    """1. Sao lưu mặc định: có file cấu hình (giả) nhưng zip chỉ có novelapp.db."""
    db_path = tmp_path / "novelapp.db"
    backups_dir = tmp_path / "backups"
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text('api_key = "khoa-gia-12345678"\n', encoding="utf-8")

    _setup_sample_db(db_path)

    b_name = create_backup(
        database_path=db_path,
        include_config=False,
        backups_dir=backups_dir,
        config_path=cfg_path,
    )
    zip_file = backups_dir / b_name
    assert zip_file.is_file()

    with zipfile.ZipFile(zip_file, "r") as zf:
        assert zf.namelist() == ["novelapp.db"]


def test_backup_include_config_when_requested(tmp_path: Path):
    """2. include_config=True -> zip có cả novelapp.db và config.toml."""
    db_path = tmp_path / "novelapp.db"
    backups_dir = tmp_path / "backups"
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text('[defaults]\nchat_model = "model-gia"\n', encoding="utf-8")

    _setup_sample_db(db_path)

    b_name = create_backup(
        database_path=db_path,
        include_config=True,
        backups_dir=backups_dir,
        config_path=cfg_path,
    )
    with zipfile.ZipFile(backups_dir / b_name, "r") as zf:
        assert set(zf.namelist()) == {"novelapp.db", "config.toml"}


def test_list_backups_order_and_same_second_collision(tmp_path: Path):
    """3. Hai lần sao lưu trong cùng giây có tên khác nhau; list_backups mới nhất trước, include_config đúng."""
    db_path = tmp_path / "novelapp.db"
    backups_dir = tmp_path / "backups"
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text('[defaults]\nchat_model = "m"\n', encoding="utf-8")

    _setup_sample_db(db_path)

    # Thư mục chưa có -> []
    assert list_backups(backups_dir=tmp_path / "chua_co") == []

    name1 = create_backup(
        database_path=db_path,
        include_config=False,
        backups_dir=backups_dir,
        config_path=cfg_path,
    )
    name2 = create_backup(
        database_path=db_path,
        include_config=True,
        backups_dir=backups_dir,
        config_path=cfg_path,
    )
    assert name1 != name2

    items = list_backups(backups_dir=backups_dir)
    assert len(items) == 2
    # Mới nhất trước (name2 trước name1)
    assert items[0]["backup_name"] == name2
    assert items[0]["include_config"] is True
    assert items[0]["size_bytes"] > 0
    assert "T" in items[0]["created_at"]

    assert items[1]["backup_name"] == name1
    assert items[1]["include_config"] is False


def test_restore_backup_reverts_data_and_creates_safety_backup(tmp_path: Path):
    """4. Sao lưu -> đổi dữ liệu (thêm sách, sửa chương) -> khôi phục -> dữ liệu như lúc sao lưu; bản an toàn chứa dữ liệu mới."""
    db_path = tmp_path / "novelapp.db"
    backups_dir = tmp_path / "backups"
    book_id, chap_id = _setup_sample_db(db_path)

    backup_initial = create_backup(database_path=db_path, backups_dir=backups_dir)

    # Thay đổi dữ liệu sau khi sao lưu
    conn = open_database(db_path)
    try:
        create_book(conn, "Sách viết thêm sau sao lưu")
        save_chapter_content(conn, chap_id, "Nội dung chương đã bị sửa đổi mới.")
    finally:
        conn.close()

    safety_name = restore_backup(
        backup_name=backup_initial,
        database_path=db_path,
        backups_dir=backups_dir,
    )
    assert safety_name != backup_initial
    assert (backups_dir / safety_name).is_file()

    # Kiểm tra DB hiện tại đã quay về trạng thái ban đầu
    conn_after = open_database(db_path)
    try:
        books_after = list_books(conn_after)
        assert len(books_after) == 1
        assert books_after[0]["id"] == book_id
        _, chap_txt = export_chapter(conn_after, chap_id, "txt")
        assert "Nắng chiều trải dài trên mái ngói cổ." in chap_txt
        assert "Nội dung chương đã bị sửa đổi mới." not in chap_txt
    finally:
        conn_after.close()

    # Kiểm tra bản an toàn chứa dữ liệu mới trước lúc khôi phục
    extracted_safety_db = tmp_path / "safety_check.db"
    with zipfile.ZipFile(backups_dir / safety_name, "r") as zf:
        extracted_safety_db.write_bytes(zf.read("novelapp.db"))

    conn_safety = open_database(extracted_safety_db)
    try:
        books_in_safety = list_books(conn_safety)
        assert len(books_in_safety) == 2
        titles = {b["title"] for b in books_in_safety}
        assert "Sách viết thêm sau sao lưu" in titles
        _, safety_chap_txt = export_chapter(conn_safety, chap_id, "txt")
        assert "Nội dung chương đã bị sửa đổi mới." in safety_chap_txt
    finally:
        conn_safety.close()


def test_restore_backup_invalid_name_and_missing_file(tmp_path: Path):
    """5. Tên sai mẫu (../x.zip, novelapp_1.zip) -> ValueError; đúng mẫu nhưng không có file -> LookupError."""
    db_path = tmp_path / "novelapp.db"
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir(parents=True)
    _setup_sample_db(db_path)

    for bad_name in ("../x.zip", "..\\x.zip", "a/novelapp_20261105_120000.zip", "novelapp_1.zip"):
        with pytest.raises(ValueError):
            restore_backup(bad_name, database_path=db_path, backups_dir=backups_dir)

    with pytest.raises(LookupError):
        restore_backup(
            "novelapp_20990101_000000.zip",
            database_path=db_path,
            backups_dir=backups_dir,
        )


def test_restore_backup_corrupted_zip_keeps_db_and_creates_no_safety_backup(tmp_path: Path):
    """6. Zip hỏng (mục novelapp.db là chữ rác) -> ValueError, DB hiện tại không đổi, không tạo bản an toàn."""
    db_path = tmp_path / "novelapp.db"
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir(parents=True)
    _setup_sample_db(db_path)

    bad_zip_name = "novelapp_20261105_101010.zip"
    bad_zip_path = backups_dir / bad_zip_name
    with zipfile.ZipFile(bad_zip_path, "w") as zf:
        zf.writestr("novelapp.db", b"chu-rac-khong-phai-sqlite-db")

    before_bytes = db_path.read_bytes()

    with pytest.raises(ValueError):
        restore_backup(bad_zip_name, database_path=db_path, backups_dir=backups_dir)

    assert db_path.read_bytes() == before_bytes
    all_backups = list_backups(backups_dir=backups_dir)
    assert [b["backup_name"] for b in all_backups] == [bad_zip_name]


def test_restore_backup_missing_book_table_or_user_version_zero_rejected(tmp_path: Path):
    """7. DB trong zip có user_version=0 hoặc thiếu bảng book -> ValueError, DB hiện tại không đổi."""
    db_path = tmp_path / "novelapp.db"
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir(parents=True)
    _setup_sample_db(db_path)

    empty_sqlite = tmp_path / "empty.db"
    conn = sqlite3.connect(str(empty_sqlite))
    conn.execute("CREATE TABLE dummy (id INT);")
    conn.commit()
    conn.close()

    bad_zip_name = "novelapp_20261105_111111.zip"
    with zipfile.ZipFile(backups_dir / bad_zip_name, "w") as zf:
        zf.write(empty_sqlite, arcname="novelapp.db")

    with pytest.raises(ValueError):
        restore_backup(bad_zip_name, database_path=db_path, backups_dir=backups_dir)

    # DB hiện tại vẫn còn nguyên sách ban đầu
    conn_check = open_database(db_path)
    try:
        assert len(list_books(conn_check)) == 1
    finally:
        conn_check.close()


def test_export_chapter_txt_and_md_exact_format(tmp_path: Path):
    """8. Xuất chương TXT và MD đúng định dạng mục 5.4 và tên file đúng."""
    db_path = tmp_path / "novelapp.db"
    book_id, chap_id = _setup_sample_db(db_path)

    conn = open_database(db_path)
    try:
        fname_txt, content_txt = export_chapter(conn, chap_id, "txt")
        assert fname_txt == "hoi_uc_mua_ha_o_pho_hang_duong_chuong_1.txt"
        assert content_txt == (
            "Chương 1: Tiếng ve đầu mùa\n\n"
            "Nắng chiều trải dài trên mái ngói cổ.\n"
        )

        fname_md, content_md = export_chapter(conn, chap_id, "md")
        assert fname_md == "hoi_uc_mua_ha_o_pho_hang_duong_chuong_1.md"
        assert content_md == (
            "# Chương 1: Tiếng ve đầu mùa\n\n"
            "Nắng chiều trải dài trên mái ngói cổ.\n"
        )
    finally:
        conn.close()


def test_export_book_skips_deleted_chapters_and_orders_by_number(tmp_path: Path):
    """9. Xuất sách TXT/MD bỏ chương đã xóa mềm và sắp theo thứ tự number."""
    db_path = tmp_path / "novelapp.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Hồi ức mùa hạ ở phố Hàng Đường")
        c2 = create_chapter(conn, book["id"], "Mưa đầu hạ", number=2)
        save_chapter_content(conn, c2["id"], "Cơn mưa rào bất chợt.")
        c1 = create_chapter(conn, book["id"], "Nắng sớm", number=1)
        save_chapter_content(conn, c1["id"], "Ánh nắng ban mai.")
        c_del = create_chapter(conn, book["id"], "Chương nháp bỏ đi", number=3)
        save_chapter_content(conn, c_del["id"], "Đoạn nháp không xuất.")
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (c_del["id"],))
        conn.commit()

        fname_md, text_md = export_book(conn, book["id"], "md")
        assert fname_md == "hoi_uc_mua_ha_o_pho_hang_duong.md"
        assert text_md == (
            "# Hồi ức mùa hạ ở phố Hàng Đường\n\n"
            "## Chương 1: Nắng sớm\n\n"
            "Ánh nắng ban mai.\n\n"
            "## Chương 2: Mưa đầu hạ\n\n"
            "Cơn mưa rào bất chợt.\n"
        )

        fname_txt, text_txt = export_book(conn, book["id"], "txt")
        assert fname_txt == "hoi_uc_mua_ha_o_pho_hang_duong.txt"
        assert text_txt == (
            "Hồi ức mùa hạ ở phố Hàng Đường\n\n"
            "Chương 1: Nắng sớm\n\n"
            "Ánh nắng ban mai.\n\n"
            "Chương 2: Mưa đầu hạ\n\n"
            "Cơn mưa rào bất chợt.\n"
        )
    finally:
        conn.close()


def test_export_slug_fallback_and_validation_errors(tmp_path: Path):
    """10. Tên sách toàn ký tự đặc biệt -> sach_{book_id}; export_format='pdf' -> ValueError; id lạ -> LookupError."""
    db_path = tmp_path / "novelapp.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "!!! @@@ ###")
        chap = create_chapter(conn, book["id"], "Mở màn")

        fname_book, _ = export_book(conn, book["id"], "txt")
        assert fname_book == f"sach_{book['id']}.txt"

        fname_chap, content_chap = export_chapter(conn, chap["id"], "txt")
        assert fname_chap == f"sach_{book['id']}_chuong_1.txt"
        assert content_chap == "Chương 1: Mở màn\n"

        with pytest.raises(ValueError):
            export_book(conn, book["id"], "pdf")
        with pytest.raises(ValueError):
            export_chapter(conn, chap["id"], "pdf")

        with pytest.raises(LookupError):
            export_book(conn, 99999, "txt")
        with pytest.raises(LookupError):
            export_chapter(conn, 99999, "txt")
    finally:
        conn.close()
