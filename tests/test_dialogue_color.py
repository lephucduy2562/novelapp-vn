"""Bộ kiểm thử cho màu lời thoại trên thẻ nhân vật (GD6-NV10b, Q163)."""

from pathlib import Path
import re
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.storage import apply_migrations, create_book, open_database
from app.world import (
    create_character,
    delete_character,
    list_characters,
    undelete_character,
    update_character,
)
from app.world.character import (
    _DIALOGUE_CARD_BG_DARK,
    _DIALOGUE_CARD_BG_LIGHT,
    _DIALOGUE_COLOR_SLOTS,
    _contrast_ratio,
    _oklch_hue_to_hex,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent

# (tên Giấy dó, chữ Giấy dó, nền nhạt Giấy dó, tên Sơn mài, chữ Sơn mài)
_EXPECTED_SLOT_SPECS: dict[int, tuple[str, str, str, str, str]] = {
    1: ("Đỏ", "#ba022f", "#fedfdf", "Hồng", "#fe1f9d"),
    2: ("Vàng", "#776000", "#fdf2cc", "Vàng chanh", "#fff12f"),
    3: ("Xanh lá", "#007314", "#e2ffe0", "Xanh lá", "#10d231"),
    4: ("Xanh dương", "#0554a3", "#dfedff", "Xanh trời", "#16cafd"),
    5: ("Tím hồng", "#af00b3", "#fff0fe", "Tím nhạt", "#da9efe"),
    6: ("Nâu cà phê", "#5b422a", "#f1e6dc", "Vàng đất", "#a79209"),
    7: ("Cam", "#a14900", "#ffebd5", "Đỏ cam", "#fd816e"),
    8: ("Xanh ngọc", "#005f5f", "#c7f8f7", "Xanh ngọc đậm", "#0a9a96"),
}


# Màu đang hiện, ở tokens.css: pha lại cho hai nền của GĐ8c (31/12/2026). Bảng Q163 ở trên là bản máy chủ
# còn giữ; trang đọc và thẻ nhân vật không lấy màu của ô có sẵn từ đó nữa.
_TOKEN_SLOT_COLORS: dict[int, tuple[str, str]] = {
    1: ("#b5013d", "#ff99c4"),
    2: ("#6f5f00", "#dfc755"),
    3: ("#005f00", "#6dcf8b"),
    4: ("#0657a9", "#81c0f1"),
    5: ("#83399a", "#b68ad5"),
    6: ("#71381b", "#ba9655"),
    7: ("#a13f00", "#f8906d"),
    8: ("#006a76", "#52b1a7"),
}


def _make_auth_client(tmp_path: Path) -> TestClient:
    client = TestClient(
        create_app(
            tmp_path / "novelapp.db",
            config_path=tmp_path / "config.toml",
        )
    )
    res = client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"})
    assert res.status_code == 204
    return client


def test_a_migration_v23_to_v24_adds_dialogue_color_columns_and_checks(tmp_path: Path):
    """(a) DB đang ở user_version 23 có nhân vật mở lên 24: thêm 4 cột, giữ dữ liệu cũ, CHECK hoạt động."""
    migs_v23 = tmp_path / "migs_v23"
    migs_v23.mkdir()
    src_migs = _REPO_ROOT / "app" / "storage" / "migrations"
    for mig in sorted(src_migs.glob("*.sql")):
        ver_num = int(mig.name.split("_", 1)[0])
        if ver_num <= 23:
            (migs_v23 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v23.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys = ON;")
    schema_sql = (_REPO_ROOT / "app" / "storage" / "schema.sql").read_text(encoding="utf-8")
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v23) == 23

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v23', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_lan = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Lan', '[]', '', 'standard', 'Ghi chú cũ', 0, 'main', '{}')",
        (book["id"],),
    )
    lan = {"id": int(cur_lan.lastrowid)}
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        cols = {row[1] for row in conn.execute("PRAGMA table_info(character)").fetchall()}
        assert {
            "dialogue_color_slot",
            "dialogue_color_hue",
            "dialogue_color_light",
            "dialogue_color_dark",
        }.issubset(cols)

        chars = list_characters(conn, book["id"])
        assert len(chars) == 1
        assert chars[0]["name"] == "Lan"
        assert chars[0]["notes"] == "Ghi chú cũ"
        assert chars[0]["dialogue_color_slot"] is None
        assert chars[0]["dialogue_color_hue"] is None
        assert chars[0]["dialogue_color_light"] is None
        assert chars[0]["dialogue_color_dark"] is None
        assert chars[0]["dialogue_colors"] is None

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE character SET dialogue_color_slot = 9 WHERE id = ?",
                (lan["id"],),
            )
    finally:
        conn.close()


def test_b_slot_table_matches_24_q163_hex_colors():
    """(b) Bảng 8 ô khớp đúng 24 mã và tên hai phông theo bảng Q163."""
    assert set(_DIALOGUE_COLOR_SLOTS.keys()) == set(range(1, 9))
    for slot, expected_spec in _EXPECTED_SLOT_SPECS.items():
        assert _DIALOGUE_COLOR_SLOTS[slot] == expected_spec


def test_c_all_360_hues_have_wcag_contrast_at_least_4_5():
    """(c) Đủ 360 sắc (0..359): Giấy dó so với #ece9df và light_bg >= 4,5; Sơn mài so với #1a110d >= 4,5."""
    for hue in range(360):
        light_hex = _oklch_hue_to_hex(hue, "light")
        light_bg_hex = _oklch_hue_to_hex(hue, "light_bg")
        dark_hex = _oklch_hue_to_hex(hue, "dark")
        assert _contrast_ratio(light_hex, _DIALOGUE_CARD_BG_LIGHT) >= 4.5, f"hue={hue} light={light_hex}"
        assert _contrast_ratio(light_hex, light_bg_hex) >= 4.5, f"hue={hue} light={light_hex} bg={light_bg_hex}"
        assert _contrast_ratio(dark_hex, _DIALOGUE_CARD_BG_DARK) >= 4.5, f"hue={hue} dark={dark_hex}"


def test_d_create_with_slot_hue_and_manual_override(tmp_path: Path):
    """(d) dialogue_colors có đủ light, light_bg, dark; chỉnh tay light không đổi light_bg."""
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Truyện màu")
        c1 = create_character(conn, book["id"], {"name": "Lan", "dialogue_color_slot": 1})
        assert c1["dialogue_colors"] == {
            "light": "#ba022f",
            "light_bg": "#fedfdf",
            "dark": "#fe1f9d",
        }

        c2 = create_character(conn, book["id"], {"name": "Minh", "dialogue_color_hue": 210})
        assert c2["dialogue_colors"] == {
            "light": _oklch_hue_to_hex(210, "light"),
            "light_bg": _oklch_hue_to_hex(210, "light_bg"),
            "dark": _oklch_hue_to_hex(210, "dark"),
        }

        c3 = create_character(
            conn,
            book["id"],
            {
                "name": "Hùng",
                "dialogue_color_slot": 4,
                "dialogue_color_light": "#114422",
            },
        )
        assert c3["dialogue_colors"] == {
            "light": "#114422",
            "light_bg": "#dfedff",
            "dark": "#16cafd",
        }

        listed = list_characters(conn, book["id"])
        assert [c["dialogue_colors"] for c in listed] == [
            c1["dialogue_colors"],
            c2["dialogue_colors"],
            c3["dialogue_colors"],
        ]
    finally:
        conn.close()


def test_e_reject_both_slot_and_hue(tmp_path: Path):
    """(e) Gửi cả slot lẫn hue bị từ chối đúng thông báo."""
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Truyện")
        with pytest.raises(ValueError, match=r"^Chỉ chọn một: ô màu có sẵn hoặc sắc tùy ý\.$"):
            create_character(
                conn,
                book["id"],
                {"name": "Lan", "dialogue_color_slot": 2, "dialogue_color_hue": 45},
            )
    finally:
        conn.close()


def test_f_invalid_values_and_uppercase_hex_normalization(tmp_path: Path):
    """(f) Giá trị sai báo lỗi đúng chữ; mã chữ hoa lưu chữ thường."""
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Truyện")

        for bad_slot in (0, 9, True, "1"):
            with pytest.raises(ValueError, match=r"^Ô màu phải là số từ 1 đến 8\.$"):
                create_character(conn, book["id"], {"name": "A", "dialogue_color_slot": bad_slot})

        for bad_hue in (-1, 360, True, "90"):
            with pytest.raises(ValueError, match=r"^Sắc tùy ý phải là số từ 0 đến 359\.$"):
                create_character(conn, book["id"], {"name": "A", "dialogue_color_hue": bad_hue})

        for bad_hex in ("#12345", "red", "123456"):
            with pytest.raises(ValueError, match=r"^Mã màu phải có dạng #rrggbb\.$"):
                create_character(
                    conn,
                    book["id"],
                    {"name": "A", "dialogue_color_slot": 1, "dialogue_color_light": bad_hex},
                )

        # #AABBCC đủ tương phản với nền tối #1a110d
        created = create_character(
            conn,
            book["id"],
            {
                "name": "Bình",
                "dialogue_color_slot": 3,
                "dialogue_color_dark": "#AABBCC",
            },
        )
        assert created["dialogue_color_dark"] == "#aabbcc"
        assert created["dialogue_colors"]["dark"] == "#aabbcc"
    finally:
        conn.close()


def test_g_slot_uniqueness_per_book_and_trash_frees_slot(tmp_path: Path):
    """(g) Trùng ô trong cùng sách báo lỗi đủ tên hai phông; sách khác được; vào thùng rác trả ô."""
    conn = open_database(tmp_path / "novelapp.db")
    try:
        b1 = create_book(conn, "Sách 1")
        b2 = create_book(conn, "Sách 2")

        lan = create_character(conn, b1["id"], {"name": "Lan", "dialogue_color_slot": 5})

        with pytest.raises(ValueError) as exc_info:
            create_character(conn, b1["id"], {"name": "Minh", "dialogue_color_slot": 5})
        assert str(exc_info.value) == "Ô màu 5 (Tím hồng / Tím nhạt) đang dùng cho Lan."

        other_book_char = create_character(
            conn, b2["id"], {"name": "Tú", "dialogue_color_slot": 5}
        )
        assert other_book_char["dialogue_color_slot"] == 5

        delete_character(conn, lan["id"])
        minh = create_character(conn, b1["id"], {"name": "Minh", "dialogue_color_slot": 5})
        assert minh["dialogue_color_slot"] == 5
    finally:
        conn.close()


def test_h_max_eight_colored_characters_and_self_edit_allowed(tmp_path: Path):
    """(h) Sách đủ 8 nhân vật có màu chặn người thứ 9; sửa chính người đang có màu vẫn được."""
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Sách đủ 8")
        chars = []
        for idx in range(1, 9):
            chars.append(
                create_character(
                    conn,
                    book["id"],
                    {"name": f"NV{idx}", "dialogue_color_slot": idx},
                )
            )

        with pytest.raises(
            ValueError,
            match=r"^Sách đã có 8 nhân vật có màu lời thoại; bỏ màu một người trước\.$",
        ):
            create_character(conn, book["id"], {"name": "NV9", "dialogue_color_hue": 120})

        updated = update_character(
            conn,
            chars[0]["id"],
            {"dialogue_color_slot": None, "dialogue_color_hue": 120},
        )
        assert updated["dialogue_color_slot"] is None
        assert updated["dialogue_color_hue"] == 120
    finally:
        conn.close()


def test_i_manual_hex_contrast_check(tmp_path: Path):
    """(i) Đo tương phản với cả light_bg và #ece9df (cắt xuống 1 chữ số); Sơn mài đo với #1a110d."""
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Truyện tương phản")

        # #686868 qua #ece9df (4,58) nhưng trượt nền nhạt ô 1 (#fedfdf -> 4,467 -> cắt xuống 4,4)
        with pytest.raises(ValueError) as exc_1:
            create_character(
                conn,
                book["id"],
                {"name": "A1", "dialogue_color_slot": 1, "dialogue_color_light": "#686868"},
            )
        assert (
            str(exc_1.value)
            == "Mã màu #686868 khó đọc trên nền nhạt Giấy dó (tương phản 4,4:1, cần ít nhất 4,5:1)."
        )

        # #737373 ở ô 4: nền nhạt #dfedff 3,995, nền giấy #ece9df 3,903 thấp hơn nên báo nền giấy
        with pytest.raises(ValueError) as exc_4:
            create_character(
                conn,
                book["id"],
                {"name": "A4", "dialogue_color_slot": 4, "dialogue_color_light": "#737373"},
            )
        assert (
            str(exc_4.value)
            == "Mã màu #737373 khó đọc trên nền Giấy dó (tương phản 3,9:1, cần ít nhất 4,5:1)."
        )

        # #cccccc báo nền nhạt Giấy dó
        with pytest.raises(ValueError) as exc_l:
            create_character(
                conn,
                book["id"],
                {"name": "A", "dialogue_color_slot": 1, "dialogue_color_light": "#cccccc"},
            )
        assert "Mã màu #cccccc khó đọc trên nền nhạt Giấy dó" in str(exc_l.value)

        # #333333 trên nền Sơn mài #1a110d -> 1,4:1
        with pytest.raises(ValueError) as exc_d:
            create_character(
                conn,
                book["id"],
                {"name": "B", "dialogue_color_slot": 2, "dialogue_color_dark": "#333333"},
            )
        assert (
            str(exc_d.value)
            == "Mã màu #333333 khó đọc trên nền Sơn mài (tương phản 1,4:1, cần ít nhất 4,5:1)."
        )

        ok = create_character(
            conn,
            book["id"],
            {
                "name": "C",
                "dialogue_color_slot": 6,
                "dialogue_color_light": "#113355",
                "dialogue_color_dark": "#dceeff",
            },
        )
        assert ok["dialogue_colors"] == {
            "light": "#113355",
            "light_bg": "#f1e6dc",
            "dark": "#dceeff",
        }
    finally:
        conn.close()


def test_j_no_color_rejects_manual_and_clear_with_four_nones(tmp_path: Path):
    """(j) Không màu không nhận mã tay; gửi 4 None xóa sạch màu."""
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Truyện")
        with pytest.raises(
            ValueError,
            match=r"^Chưa chọn màu lời thoại thì không chỉnh tay mã màu được\.$",
        ):
            create_character(
                conn,
                book["id"],
                {"name": "A", "dialogue_color_light": "#113355"},
            )

        char = create_character(
            conn,
            book["id"],
            {
                "name": "Lan",
                "dialogue_color_slot": 2,
                "dialogue_color_light": "#113355",
            },
        )
        cleared = update_character(
            conn,
            char["id"],
            {
                "dialogue_color_slot": None,
                "dialogue_color_hue": None,
                "dialogue_color_light": None,
                "dialogue_color_dark": None,
            },
        )
        assert cleared["dialogue_color_slot"] is None
        assert cleared["dialogue_color_hue"] is None
        assert cleared["dialogue_color_light"] is None
        assert cleared["dialogue_color_dark"] is None
        assert cleared["dialogue_colors"] is None
    finally:
        conn.close()


def test_k_undelete_keeps_or_clears_color_depending_on_conflict_and_cap(tmp_path: Path):
    """(k) Lấy lại từ thùng rác: ô trống giữ màu; trùng ô hoặc sách đủ 8 về không màu."""
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Truyện thùng rác")

        # Ca 1: ô còn trống -> giữ màu
        c1 = create_character(conn, book["id"], {"name": "C1", "dialogue_color_slot": 1})
        delete_character(conn, c1["id"])
        restored1 = undelete_character(conn, c1["id"])
        assert restored1["dialogue_color_slot"] == 1
        assert restored1["dialogue_colors"] == {
            "light": "#ba022f",
            "light_bg": "#fedfdf",
            "dark": "#fe1f9d",
        }

        # Ca 2: ô đã có người khác dùng -> về không màu
        delete_character(conn, c1["id"])
        c2 = create_character(conn, book["id"], {"name": "C2", "dialogue_color_slot": 1})
        assert c2["dialogue_color_slot"] == 1
        restored2 = undelete_character(conn, c1["id"])
        assert restored2["dialogue_color_slot"] is None
        assert restored2["dialogue_color_hue"] is None
        assert restored2["dialogue_color_light"] is None
        assert restored2["dialogue_color_dark"] is None
        assert restored2["dialogue_colors"] is None

        # Ca 3: sách đã đủ 8 -> người dùng hue lấy lại về không màu
        c_hue = create_character(
            conn,
            book["id"],
            {
                "name": "C_hue",
                "dialogue_color_hue": 45,
                "dialogue_color_light": "#113355",
            },
        )
        delete_character(conn, c_hue["id"])
        for slot in range(2, 9):
            create_character(conn, book["id"], {"name": f"Slot{slot}", "dialogue_color_slot": slot})
        restored3 = undelete_character(conn, c_hue["id"])
        assert restored3["dialogue_color_slot"] is None
        assert restored3["dialogue_color_hue"] is None
        assert restored3["dialogue_color_light"] is None
        assert restored3["dialogue_color_dark"] is None
        assert restored3["dialogue_colors"] is None
    finally:
        conn.close()


def test_l_api_update_character_color_and_duplicate_slot_400(tmp_path: Path):
    """(l) API PUT /api/characters/{id} cập nhật màu trả 200; trùng ô trả 400 đúng chữ."""
    client = _make_auth_client(tmp_path)
    book = client.post("/api/books", json={"title": "Sách API"}).json()
    c1 = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Lan", "dialogue_color_slot": 7},
    ).json()
    c2 = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Minh"},
    ).json()

    res_ok = client.put(
        f"/api/characters/{c2['id']}",
        json={"dialogue_color_slot": 8},
    )
    assert res_ok.status_code == 200
    body_ok = res_ok.json()
    assert body_ok["dialogue_colors"] == {
        "light": "#005f5f",
        "light_bg": "#c7f8f7",
        "dark": "#0a9a96",
    }

    res_dup = client.put(
        f"/api/characters/{c2['id']}",
        json={"dialogue_color_slot": 7},
    )
    assert res_dup.status_code == 400
    assert res_dup.json()["detail"] == "Ô màu 7 (Cam / Đỏ cam) đang dùng cho Lan."
    assert c1["dialogue_colors"] == {
        "light": "#a14900",
        "light_bg": "#ffebd5",
        "dark": "#fd816e",
    }


def test_m_tokens_css_has_matching_sp_color_variables():
    """(m) tokens.css có --sp-c1..8 ở hai phông, không còn tên biến cũ."""
    tokens_text = (_REPO_ROOT / "web" / "css" / "tokens.css").read_text(encoding="utf-8")
    old_prefix = "--dialo" + "gue-"
    assert old_prefix not in tokens_text

    cleaned = re.sub(r"/\*.*?\*/", "", tokens_text, flags=re.S)
    light_match = re.search(r':root,\s*\[data-theme="light"\]\s*\{([^}]*)\}', cleaned, flags=re.S)
    dark_match = re.search(r'\[data-theme="dark"\]\s*\{([^}]*)\}', cleaned, flags=re.S)
    assert light_match is not None
    assert dark_match is not None

    def _parse_vars(block: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for m in re.finditer(r"(--sp-c[1-8])\s*:\s*(#[0-9a-fA-F]{6})\s*;", block):
            out[m.group(1)] = m.group(2).lower()
        return out

    light_vars = _parse_vars(light_match.group(1))
    dark_vars = _parse_vars(dark_match.group(1))
    for slot, (exp_light, exp_dark) in _TOKEN_SLOT_COLORS.items():
        c_var = f"--sp-c{slot}"
        assert light_vars.get(c_var) == exp_light
        assert dark_vars.get(c_var) == exp_dark
        assert _contrast_ratio(exp_light, _DIALOGUE_CARD_BG_LIGHT) >= 4.5
        assert _contrast_ratio(exp_dark, _DIALOGUE_CARD_BG_DARK) >= 4.5


def test_n_reject_overlong_hex_color(tmp_path: Path):
    """(n) Mã hex quá dài (#aabbcc12) bị từ chối đúng chữ."""
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Truyện hex dài")
        with pytest.raises(ValueError, match=r"^Mã màu phải có dạng #rrggbb\.$"):
            create_character(
                conn,
                book["id"],
                {"name": "Lan", "dialogue_color_slot": 1, "dialogue_color_light": "#aabbcc12"},
            )
    finally:
        conn.close()


def test_o_update_character_can_take_slot_freed_by_trashed_character(tmp_path: Path):
    """(o) Người A dùng ô 1 vào thùng rác; người B (chưa màu) sửa sang ô 1 bằng update_character được."""
    conn = open_database(tmp_path / "novelapp.db")
    try:
        book = create_book(conn, "Truyện đổi ô")
        char_a = create_character(conn, book["id"], {"name": "Bắc", "dialogue_color_slot": 1})
        char_b = create_character(conn, book["id"], {"name": "Nam"})
        delete_character(conn, char_a["id"])

        updated_b = update_character(conn, char_b["id"], {"dialogue_color_slot": 1})
        assert updated_b["dialogue_color_slot"] == 1
        assert updated_b["dialogue_colors"] == {
            "light": "#ba022f",
            "light_bg": "#fedfdf",
            "dark": "#fe1f9d",
        }
    finally:
        conn.close()
