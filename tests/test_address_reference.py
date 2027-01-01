"""Kiểm thử bảng tham chiếu xưng hô, hàm tra gợi ý và API address_suggestions."""

from collections import Counter
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.storage import create_book, open_database
from app.world import (
    VALID_CULTURAL_SPHERES,
    VALID_TEMPORAL_ERAS,
    VALID_WORLD_RULE_MODES,
    create_address_term,
    create_character,
    create_relation,
    load_address_reference,
    suggest_address_terms,
    update_address_term,
    update_setting_profile,
)
from tests.design_doc_helpers import read_design_doc


def _setup_client(tmp_path: Path) -> TestClient:
    client = TestClient(
        create_app(
            tmp_path / "novelapp.db",
            config_path=tmp_path / "config.toml",
        )
    )
    res = client.post("/api/auth/setup", json={"password": "Mật-khẩu-thử-123"})
    assert res.status_code == 204
    return client


def test_address_reference_codes_match_source_table():
    """Tiêu chí 3: mã các dòng đúng thứ tự và đủ so với bảng gốc."""
    codes = [r["code"] for r in load_address_reference()["rows"]]
    source_codes = [
        line.split("|")[1].strip()
        for line in read_design_doc("BANG_XUNG_HO.md", folder="nghien_cuu").splitlines()
        if line.startswith("| XH")
    ]
    assert codes == source_codes


def test_address_reference_data_file_valid_and_complete():
    """Tiêu chí 3: file dữ liệu đủ 251 dòng, đúng thứ tự, mức, trục, giới hạn chữ."""
    data = load_address_reference()
    assert data["version"] >= 1
    assert isinstance(data["inherit_rules"], list) and len(data["inherit_rules"]) >= 4

    rows = data["rows"]
    assert len(rows) == 251

    codes = [r["code"] for r in rows]
    assert len(set(codes)) == 251

    level_counts = Counter(r["level"] for r in rows)
    assert level_counts == {"natural": 222, "restrained": 5, "avoid": 24}

    for row in rows:
        for val in row["cultural_sphere"]:
            assert val == "*" or val in VALID_CULTURAL_SPHERES
        for val in row["temporal_era"]:
            assert val == "*" or val in VALID_TEMPORAL_ERAS
        for val in row["world_rule_mode"]:
            assert val == "*" or val in VALID_WORLD_RULE_MODES

        for key in (
            "speaker_label",
            "listener_label",
            "condition",
            "use_when",
            "avoid_when",
            "variants_text",
            "source",
            "usage_note",
        ):
            assert row[key] == unicodedata.normalize("NFC", row[key])

        assert len(row["usage_note"]) <= 400
        assert "`" not in row["usage_note"]
        for forbidden_tag in ("default", "private", "public", "angry"):
            assert re.search(rf"\b{forbidden_tag}\b", row["usage_note"]) is None

        for var_key in ("self_term_variants", "listener_term_variants"):
            assert len(row[var_key]) <= 10
            for item in row[var_key]:
                assert isinstance(item, dict)
                assert isinstance(item["term"], str) and item["term"].strip()
                assert len(item["term"]) <= 30
                if "gender" in item:
                    assert item["gender"] in ("male", "female")

        assert "dân" not in row["speaker_keywords"], f"{row['code']} vẫn còn từ khóa 'dân'"
        assert "dân" not in row["listener_keywords"], f"{row['code']} vẫn còn từ khóa 'dân'"

        for choice_key in ("self_term_choices", "listener_term_choices"):
            for choice in row[choice_key]:
                assert len(choice["term"]) <= 30

        if row["level"] != "avoid":
            assert len(row["speaker_keywords"]) >= 1
            assert len(row["self_term_choices"]) >= 1
            assert len(row["listener_term_choices"]) >= 1

    # Tiêu chí 4 phần B: age_ladder, generation_min_gap, age_based, age_fallback, max_age
    assert data["generation_min_gap"] == 15
    assert [
        (r["min_gap"], r["max_gap"], r["older_terms"], r["younger_terms"])
        for r in data["age_ladder"]
    ] == [
        (0, 3, [{"term": "anh", "gender": "male"}, {"term": "chị", "gender": "female"}, {"term": "em"}], [{"term": "anh", "gender": "male"}, {"term": "chị", "gender": "female"}, {"term": "em"}]),
        (4, 14, [{"term": "anh", "gender": "male"}, {"term": "chị", "gender": "female"}], [{"term": "em"}]),
        (15, 29, [{"term": "chú", "gender": "male"}, {"term": "cô", "gender": "female"}], [{"term": "cháu"}]),
        (30, 44, [{"term": "bác"}], [{"term": "cháu"}]),
        (45, None, [{"term": "ông", "gender": "male"}, {"term": "bà", "gender": "female"}], [{"term": "cháu"}]),
    ]
    assert {r["code"] for r in rows if r.get("age_based")} == {
        "XH1-045", "XH1-046", "XH1-052", "XH1-053", "XH1-055", "XH1-056",
        "XH1-057", "XH1-058", "XH1-059", "XH1-060", "XH1-061", "XH1-062",
        "XH1-071", "XH1-072",
        "XH2-027", "XH2-028", "XH2-029", "XH2-030", "XH2-031", "XH2-043", "XH2-044",
        "XH3-013", "XH3-014", "XH3-016",
        "XH4-038",
        "XH6-018", "XH6-019", "XH6-025", "XH6-026", "XH6-027", "XH6-028", "XH6-029",
        "XH6-036", "XH6-037",
    }
    assert {r["code"] for r in rows if r.get("age_fallback")} == {
        "XH1-045", "XH1-046", "XH1-057", "XH1-058", "XH1-059",
        "XH2-027", "XH2-028", "XH2-029",
        "XH3-014",
        "XH4-026", "XH4-027", "XH4-028",
        "XH6-018", "XH6-019", "XH6-025", "XH6-026", "XH6-027",
    }
    assert {r["code"]: r.get("max_age") for r in rows if "max_age" in r} == {
        "XH1-044": 39,
        "XH1-070": 39,
        "XH6-035": 39,
    }

    # Kiểm mục 9.D Câu 1: bỏ các từ khóa 1 âm tiết dễ nhầm theo chốt của Claude
    rows_by_code = {r["code"]: r for r in rows}
    assert "cụ" not in rows_by_code["XH1-010"]["speaker_keywords"]
    for qcode in ("XH2-033", "XH2-037"):
        assert "quan" not in rows_by_code[qcode]["speaker_keywords"]
        for added_kw in ("quan huyện", "quan phủ", "quan lớn"):
            assert added_kw in rows_by_code[qcode]["speaker_keywords"]
    assert "quan" not in rows_by_code["XH4-032"]["speaker_keywords"]
    for ccode in ("XH4-025", "XH6-024"):
        assert "chủ" not in rows_by_code[ccode]["speaker_keywords"]
    assert "thần" not in rows_by_code["XH7d-002"]["speaker_keywords"]
    for bcode in ("XH2-019", "XH3-003", "XH4-005", "XH4-019"):
        assert "bạn" not in rows_by_code[bcode]["speaker_keywords"]


def test_suggest_mother_daughter_and_reverse(tmp_path: Path):
    """Tiêu chí 4: mẹ–con gái hai chiều ở sách Việt Nam hiện đại."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Gia đình hiện đại")["id"]
    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    mom = create_character(conn, book_id, {"name": "Bà Lan", "gender": "female", "age": 45})
    daughter = create_character(conn, book_id, {"name": "Vy", "gender": "female", "age": 18})
    create_relation(
        conn,
        book_id,
        {
            "from_character_id": mom["id"],
            "to_character_id": daughter["id"],
            "bond_role": "Mẹ — con gái út",
        },
    )
    create_relation(
        conn,
        book_id,
        {
            "from_character_id": daughter["id"],
            "to_character_id": mom["id"],
            "bond_role": "Con gái út — mẹ",
        },
    )

    res_ab = suggest_address_terms(conn, book_id, mom["id"], daughter["id"])
    assert res_ab["missing_bond_role"] is False
    assert len(res_ab["suggestions"]) >= 1
    first_ab = res_ab["suggestions"][0]
    assert first_ab["code"] == "XH1-002"
    assert first_ab["self_term"] == "mẹ"
    assert first_ab["listener_term"] == "con"

    res_ba = suggest_address_terms(conn, book_id, daughter["id"], mom["id"])
    assert len(res_ba["suggestions"]) >= 1
    first_ba = res_ba["suggestions"][0]
    assert first_ba["code"] == "XH1-001"
    assert first_ba["self_term"] == "con"
    assert first_ba["listener_term"] == "mẹ"

    # Áp thẳng gợi ý vào create_address_term phải lưu được (không trùng biến thể)
    created = create_address_term(
        conn,
        book_id,
        {
            "speaker_character_id": mom["id"],
            "listener_character_id": daughter["id"],
            "self_term": first_ab["self_term"],
            "listener_term": first_ab["listener_term"],
            "self_term_variants": first_ab["self_term_variants"],
            "listener_term_variants": first_ab["listener_term_variants"],
            "usage_note": first_ab["usage_note"],
            "source": "manual",
        },
    )
    assert created["self_term"] == "mẹ"
    assert created["usage_note"] == first_ab["usage_note"]
    conn.close()


def test_suggest_gender_filtering(tmp_path: Path):
    """Tiêu chí 5: lọc đúng theo giới tính (bố và chồng→vợ khi người nói nữ)."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Lọc giới tính")["id"]
    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    dad = create_character(conn, book_id, {"name": "Ông Hùng", "gender": "male", "age": 48})
    daughter = create_character(conn, book_id, {"name": "Linh", "gender": "female", "age": 18})
    wife = create_character(conn, book_id, {"name": "Chị Mai", "gender": "female", "age": 30})
    husband = create_character(conn, book_id, {"name": "Anh Nam", "gender": "male", "age": 32})

    create_relation(
        conn,
        book_id,
        {
            "from_character_id": dad["id"],
            "to_character_id": daughter["id"],
            "bond_role": "Bố — con gái út",
        },
    )
    res_dad = suggest_address_terms(conn, book_id, dad["id"], daughter["id"])
    assert res_dad["suggestions"][0]["code"] == "XH1-002"
    assert res_dad["suggestions"][0]["self_term"] == "bố"

    # Chiều có bond_role "Chồng — vợ" nhưng người nói là nữ: XH1-041 (chồng→vợ) phải bị loại
    create_relation(
        conn,
        book_id,
        {
            "from_character_id": wife["id"],
            "to_character_id": husband["id"],
            "bond_role": "Chồng — vợ",
        },
    )
    res_wrong_gender = suggest_address_terms(conn, book_id, wife["id"], husband["id"])
    codes = [s["code"] for s in res_wrong_gender["suggestions"]]
    assert "XH1-041" not in codes
    conn.close()


def test_suggest_reverse_direction_fallback(tmp_path: Path):
    """Tiêu chí 6: A→B chưa có bond_role thì đảo từ B→A."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Đảo chiều")["id"]
    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    mom = create_character(conn, book_id, {"name": "Mẹ", "gender": "female", "age": 45})
    daughter = create_character(conn, book_id, {"name": "Con", "gender": "female", "age": 18})
    create_relation(
        conn,
        book_id,
        {
            "from_character_id": daughter["id"],
            "to_character_id": mom["id"],
            "bond_role": "Con gái út — mẹ",
        },
    )

    res = suggest_address_terms(conn, book_id, mom["id"], daughter["id"])
    assert res["missing_bond_role"] is False
    assert res["suggestions"][0]["code"] == "XH1-002"
    assert res["suggestions"][0]["self_term"] == "mẹ"
    assert res["suggestions"][0]["listener_term"] == "con"
    conn.close()


def test_suggest_no_em_dash_and_age_rule(tmp_path: Path):
    """Tiêu chí 7: bond_role không có dấu gạch dài và lọc same_age theo tuổi."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Bạn bè")["id"]
    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    a = create_character(conn, book_id, {"name": "An", "gender": "female", "age": 30})
    b = create_character(conn, book_id, {"name": "Bình", "gender": "female", "age": 30})
    c = create_character(conn, book_id, {"name": "Cúc", "gender": "female", "age": 40})

    create_relation(
        conn,
        book_id,
        {
            "from_character_id": a["id"],
            "to_character_id": b["id"],
            "bond_role": "Bạn thân nối khố từ thời phổ thông",
        },
    )
    res_same = suggest_address_terms(conn, book_id, a["id"], b["id"])
    assert any(s["code"] == "XH1-044" for s in res_same["suggestions"])

    create_relation(
        conn,
        book_id,
        {
            "from_character_id": a["id"],
            "to_character_id": c["id"],
            "bond_role": "Bạn thân nối khố từ thời phổ thông",
        },
    )
    res_diff = suggest_address_terms(conn, book_id, a["id"], c["id"])
    assert all(s["code"] != "XH1-044" for s in res_diff["suggestions"])
    assert any(s["code"] == "XH1-045" for s in res_diff["suggestions"])
    conn.close()


def test_suggest_negative_cases(tmp_path: Path):
    """Tiêu chí 8: các ca âm trả suggestions rỗng."""
    conn = open_database(tmp_path / "novelapp.db")
    book_vn = create_book(conn, "Hiện đại VN")["id"]
    update_setting_profile(
        conn,
        book_vn,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    a = create_character(conn, book_vn, {"name": "A", "gender": "male"})
    b = create_character(conn, book_vn, {"name": "B", "gender": "male"})

    # Chưa có bond_role nào và thiếu tuổi -> rỗng, age_fallback = False
    res_empty = suggest_address_terms(conn, book_vn, a["id"], b["id"])
    assert res_empty["suggestions"] == []
    assert res_empty["missing_bond_role"] is True
    assert res_empty["age_fallback"] is False

    # Chưa có bond_role nào nhưng biết tuổi -> age_fallback = True
    older = create_character(conn, book_vn, {"name": "Ông Cửu", "gender": "male", "age": 63})
    younger = create_character(conn, book_vn, {"name": "Khải", "gender": "male", "age": 31})
    res_age_fb = suggest_address_terms(conn, book_vn, younger["id"], older["id"])
    assert res_age_fb["missing_bond_role"] is True
    assert res_age_fb["age_fallback"] is True
    assert res_age_fb["suggestions"][0]["self_term"] == "cháu"
    assert res_age_fb["suggestions"][0]["listener_term"] == "bác"

    # Không khớp dòng nào ("Người máy phục vụ — chủ nhân" không thuộc hiện đại VN)
    create_relation(
        conn,
        book_vn,
        {
            "from_character_id": a["id"],
            "to_character_id": b["id"],
            "bond_role": "Người máy phục vụ — chủ nhân",
        },
    )
    res_robot = suggest_address_terms(conn, book_vn, a["id"], b["id"])
    assert res_robot["suggestions"] == []
    assert res_robot["missing_bond_role"] is False

    # Từ "mẹo" không khớp "mẹ" (khớp trọn âm tiết)
    c = create_character(conn, book_vn, {"name": "C", "gender": "female"})
    create_relation(
        conn,
        book_vn,
        {
            "from_character_id": a["id"],
            "to_character_id": c["id"],
            "bond_role": "Người bày mẹo — người nghe",
        },
    )
    res_syllable = suggest_address_terms(conn, book_vn, a["id"], c["id"])
    assert res_syllable["suggestions"] == []

    # Sách chưa đặt trục bối cảnh nào
    book_unset = create_book(conn, "Chưa đặt bối cảnh")["id"]
    u1 = create_character(conn, book_unset, {"name": "Mẹ", "gender": "female"})
    u2 = create_character(conn, book_unset, {"name": "Con", "gender": "female"})
    create_relation(
        conn,
        book_unset,
        {
            "from_character_id": u1["id"],
            "to_character_id": u2["id"],
            "bond_role": "Mẹ — con gái",
        },
    )
    res_unset = suggest_address_terms(conn, book_unset, u1["id"], u2["id"])
    assert res_unset["suggestions"] == []
    conn.close()


def test_suggest_inherit_rules_east_asian_modern(tmp_path: Path):
    """Tiêu chí 9: sách Trung Hoa hiện đại mượn Khối 1 cho nhóm N01."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Đô thị Trung Hoa")["id"]
    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "east_asian_sinosphere",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    mom = create_character(conn, book_id, {"name": "Lâm phu nhân", "gender": "female", "age": 45})
    daughter = create_character(conn, book_id, {"name": "Lâm Vi", "gender": "female", "age": 18})
    create_relation(
        conn,
        book_id,
        {
            "from_character_id": mom["id"],
            "to_character_id": daughter["id"],
            "bond_role": "Mẹ — con gái út",
        },
    )
    res = suggest_address_terms(conn, book_id, mom["id"], daughter["id"])
    assert res["suggestions"][0]["code"] == "XH1-002"
    conn.close()


def test_suggest_cultivation_overlay(tmp_path: Path):
    """Tiêu chí 10: tu tiên chồng lên cổ trang Trung Hoa."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Tu tiên cổ trang")["id"]
    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "east_asian_sinosphere",
            "temporal_era": "pre_modern",
            "world_rule_mode": "cultivation_qi_alchemy",
        },
    )
    master = create_character(conn, book_id, {"name": "Huyền Thanh", "gender": "male"})
    disciple = create_character(conn, book_id, {"name": "Lý Mặc", "gender": "male"})
    mom = create_character(conn, book_id, {"name": "Mẫu thân", "gender": "female"})

    create_relation(
        conn,
        book_id,
        {
            "from_character_id": master["id"],
            "to_character_id": disciple["id"],
            "bond_role": "Sư phụ — đệ tử chân truyền",
        },
    )
    res_master = suggest_address_terms(conn, book_id, master["id"], disciple["id"])
    assert res_master["suggestions"][0]["code"] == "XH5-007"

    create_relation(
        conn,
        book_id,
        {
            "from_character_id": mom["id"],
            "to_character_id": disciple["id"],
            "bond_role": "Mẹ — con trai",
        },
    )
    res_mom = suggest_address_terms(conn, book_id, mom["id"], disciple["id"])
    assert res_mom["suggestions"][0]["code"] == "XH4-002"
    conn.close()


def test_suggest_address_new_in_reference_and_avoid_matches(tmp_path: Path):
    """Tiêu chí 11: đối chiếu cặp từ cho address_new."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Chờ duyệt xưng hô")["id"]
    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    daughter = create_character(conn, book_id, {"name": "Vy", "gender": "female", "age": 18})
    mom = create_character(conn, book_id, {"name": "Bà Lan", "gender": "female", "age": 45})
    create_relation(
        conn,
        book_id,
        {
            "from_character_id": daughter["id"],
            "to_character_id": mom["id"],
            "bond_role": "Con gái — mẹ",
        },
    )

    res_bad = suggest_address_terms(
        conn,
        book_id,
        daughter["id"],
        mom["id"],
        self_term="tôi",
        listener_term="bạn",
    )
    assert res_bad["in_reference"] is False
    assert any(m["code"] == "XH1-003" for m in res_bad["avoid_matches"])

    res_ok = suggest_address_terms(
        conn,
        book_id,
        daughter["id"],
        mom["id"],
        self_term="con",
        listener_term="mẹ",
    )
    assert res_ok["in_reference"] is True
    assert res_ok["avoid_matches"] == []
    conn.close()


def test_api_address_suggestions_and_400_char_usage_note(tmp_path: Path):
    """Tiêu chí 12 & 13: API trả đúng, 4xx khi người không thuộc sách, không ghi DB, usage_note 400."""
    client = _setup_client(tmp_path)
    book1 = client.post("/api/books", json={"title": "Sách 1"}).json()
    book2 = client.post("/api/books", json={"title": "Sách 2"}).json()
    b1_id = book1["id"]
    b2_id = book2["id"]

    res_sp = client.put(
        f"/api/books/{b1_id}/setting_profile",
        json={
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    assert res_sp.status_code == 200

    mom = client.post(
        f"/api/books/{b1_id}/characters",
        json={"name": "Mẹ", "gender": "female", "age": 45},
    ).json()
    daughter = client.post(
        f"/api/books/{b1_id}/characters",
        json={"name": "Con", "gender": "female", "age": 18},
    ).json()
    outsider = client.post(
        f"/api/books/{b2_id}/characters",
        json={"name": "Người ngoài", "gender": "female"},
    ).json()

    pair_res = client.post(
        f"/api/books/{b1_id}/character_pairs",
        json={
            "first_character_id": mom["id"],
            "second_character_id": daughter["id"],
            "shared_history": "",
            "first_to_second": {"bond_role": "Mẹ — con gái út", "note": ""},
            "second_to_first": {"bond_role": "Con gái út — mẹ", "note": ""},
        },
    )
    assert pair_res.status_code == 201

    resp = client.get(
        f"/api/books/{b1_id}/address_suggestions",
        params={
            "speaker_character_id": mom["id"],
            "listener_character_id": daughter["id"],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["suggestions"][0]["code"] == "XH1-002"
    assert len(body["suggestions"][0]["usage_note"]) <= 400

    # Không tự ghi hàng address_term nào vào DB
    terms_after = client.get(f"/api/books/{b1_id}/address_terms").json()
    assert terms_after == []

    # Người nói / người nghe không thuộc sách → 4xx
    bad_outsider = client.get(
        f"/api/books/{b1_id}/address_suggestions",
        params={
            "speaker_character_id": mom["id"],
            "listener_character_id": outsider["id"],
        },
    )
    assert 400 <= bad_outsider.status_code < 500

    bad_missing_book = client.get(
        "/api/books/999999/address_suggestions",
        params={
            "speaker_character_id": mom["id"],
            "listener_character_id": daughter["id"],
        },
    )
    assert 400 <= bad_missing_book.status_code < 500

    bad_same_char = client.get(
        f"/api/books/{b1_id}/address_suggestions",
        params={
            "speaker_character_id": mom["id"],
            "listener_character_id": mom["id"],
        },
    )
    assert 400 <= bad_same_char.status_code < 500

    # Trần usage_note 400 ở API
    ok_note = "a" * 400
    create_ok = client.post(
        f"/api/books/{b1_id}/address_terms",
        json={
            "speaker_character_id": mom["id"],
            "listener_character_id": daughter["id"],
            "self_term": "mẹ",
            "listener_term": "con",
            "usage_note": ok_note,
        },
    )
    assert create_ok.status_code == 201
    assert len(create_ok.json()["usage_note"]) == 400

    too_long = client.post(
        f"/api/books/{b1_id}/address_terms",
        json={
            "speaker_character_id": daughter["id"],
            "listener_character_id": mom["id"],
            "self_term": "con",
            "listener_term": "mẹ",
            "usage_note": "a" * 401,
        },
    )
    assert too_long.status_code == 400

    # Cũng kiểm update_address_term với 400 và 401
    conn = open_database(tmp_path / "novelapp.db")
    updated_400 = update_address_term(
        conn, create_ok.json()["id"], {"usage_note": "b" * 400}
    )
    assert len(updated_400["usage_note"]) == 400
    with pytest.raises(ValueError, match=r"400 ký tự"):
        update_address_term(conn, create_ok.json()["id"], {"usage_note": "b" * 401})
    conn.close()


def test_suggest_placeholder_terms_and_display_text_cleaning(tmp_path: Path):
    """Kiểm thay 'tên' bằng tên nhân vật, tránh chọn giữ chỗ làm chính, và lọc mã hoàn cảnh."""
    conn = open_database(tmp_path / "novelapp.db")

    # 1. XH1-049 & XH1-050: điều kiện sạch mã hoàn cảnh, 'chức danh' không làm listener_term chính
    b_vn = create_book(conn, "Công sở")["id"]
    update_setting_profile(
        conn,
        b_vn,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    staff = create_character(conn, b_vn, {"name": "Minh", "gender": "male", "age": 24})
    boss = create_character(conn, b_vn, {"name": "Sếp Hùng", "gender": "male", "age": 35})
    create_relation(
        conn,
        b_vn,
        {
            "from_character_id": staff["id"],
            "to_character_id": boss["id"],
            "bond_role": "Nhân viên — cấp trên",
        },
    )
    res_office = suggest_address_terms(conn, b_vn, staff["id"], boss["id"])
    by_code = {s["code"]: s for s in res_office["suggestions"]}
    assert "XH1-049" in by_code and "XH1-050" in by_code
    assert "`" not in by_code["XH1-049"]["condition"]
    assert "default" not in by_code["XH1-049"]["condition"]
    assert "private" not in by_code["XH1-049"]["condition"]
    assert "thường ngày" in by_code["XH1-049"]["condition"]
    assert "riêng tư" in by_code["XH1-049"]["condition"]
    assert by_code["XH1-050"]["listener_term"] == "anh"
    assert "chức danh" in by_code["XH1-050"]["other_listener_terms"]
    assert "trong cuộc họp ở công sở" in by_code["XH1-050"]["usage_note"]

    # 2. Thay 'tên' bằng tên nhân vật thực tế & so in_reference
    mom = create_character(conn, b_vn, {"name": "Bà Lan", "gender": "female", "age": 45})
    dau = create_character(conn, b_vn, {"name": "Vy", "gender": "female", "age": 18})
    create_relation(
        conn,
        b_vn,
        {
            "from_character_id": mom["id"],
            "to_character_id": dau["id"],
            "bond_role": "Mẹ — con gái út",
        },
    )
    res_mom_name = suggest_address_terms(
        conn,
        b_vn,
        mom["id"],
        dau["id"],
        self_term="mẹ",
        listener_term="Vy",
    )
    assert res_mom_name["in_reference"] is True
    assert "Vy" in res_mom_name["suggestions"][0]["listener_term_variants"]

    # 3. XH3-012: chỉ có giữ chỗ '[Họ] tổng' -> listener_term rỗng, '[Họ] tổng' ở other_listener_terms
    b_cn = create_book(conn, "Trung Hoa hiện đại")["id"]
    update_setting_profile(
        conn,
        b_cn,
        {
            "cultural_sphere": "east_asian_sinosphere",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    emp = create_character(conn, b_cn, {"name": "Tiểu Hạ", "gender": "female"})
    ceo = create_character(conn, b_cn, {"name": "Lục tổng", "gender": "male"})
    create_relation(
        conn,
        b_cn,
        {
            "from_character_id": emp["id"],
            "to_character_id": ceo["id"],
            "bond_role": "Nhân viên — cấp trên",
        },
    )
    res_cn = suggest_address_terms(conn, b_cn, emp["id"], ceo["id"])
    xh3_012 = next(s for s in res_cn["suggestions"] if s["code"] == "XH3-012")
    assert xh3_012["listener_term"] == ""
    assert "[Họ] tổng" in xh3_012["other_listener_terms"]

    # 4. XH7b-002: 'tên' thành tên nhân vật robot, 'mã hiệu' vào other_listener_terms
    b_scifi = create_book(conn, "Tương lai")["id"]
    update_setting_profile(
        conn,
        b_scifi,
        {
            "cultural_sphere": "fictional_neutral",
            "temporal_era": "futuristic",
            "world_rule_mode": "mundane_realistic",
        },
    )
    human = create_character(conn, b_scifi, {"name": "An", "gender": "male"})
    bot = create_character(conn, b_scifi, {"name": "Eros", "gender": "other"})
    someone = create_character(conn, b_scifi, {"name": "Ai đó", "gender": "male"})
    create_relation(
        conn,
        b_scifi,
        {
            "from_character_id": human["id"],
            "to_character_id": bot["id"],
            "bond_role": "Con người — người máy đồng hành",
        },
    )
    res_bot = suggest_address_terms(conn, b_scifi, human["id"], bot["id"])
    xh7b_002 = next(s for s in res_bot["suggestions"] if s["code"] == "XH7b-002")
    assert xh7b_002["listener_term"] == "Eros"
    assert "mã hiệu" in xh7b_002["other_listener_terms"]

    # Từ khóa "ai" đã bỏ khỏi XH7b-002/003 nên không khớp nhầm chữ "ai"
    create_relation(
        conn,
        b_scifi,
        {
            "from_character_id": human["id"],
            "to_character_id": someone["id"],
            "bond_role": "Không rõ là ai — người lạ",
        },
    )
    res_no_ai = suggest_address_terms(conn, b_scifi, human["id"], someone["id"])
    assert all(s["code"] not in ("XH7b-002", "XH7b-003") for s in res_no_ai["suggestions"])

    # 5. XH1-041/042 không khớp "phu nhân" ở sách hiện đại; XH7e-004 đã bỏ lặp "(nơi đông người)"
    lady = create_character(conn, b_vn, {"name": "Phu nhân", "gender": "female"})
    aide = create_character(conn, b_vn, {"name": "Trợ lý", "gender": "male"})
    create_relation(
        conn,
        b_vn,
        {
            "from_character_id": lady["id"],
            "to_character_id": aide["id"],
            "bond_role": "Phu nhân giám đốc — trợ lý",
        },
    )
    res_lady = suggest_address_terms(conn, b_vn, lady["id"], aide["id"])
    assert all(s["code"] not in ("XH1-041", "XH1-042") for s in res_lady["suggestions"])

    ref_by_code = {r["code"]: r for r in load_address_reference()["rows"]}
    assert "khi ở chỗ đông người:" in ref_by_code["XH7e-004"]["usage_note"]
    assert "(nơi đông người)" not in ref_by_code["XH7e-004"]["usage_note"]
    conn.close()


def test_suggest_age_ladder_and_social_identity_part_b(tmp_path: Path):
    """Tiêu chí 5 (1)-(10) Phần B: bậc tuổi, vị trí khớp từ khóa, luật khác thế hệ, max_age, biến thể theo giới."""
    conn = open_database(tmp_path / "part_b.db")
    try:
        book_id = create_book(conn, "Khu tập thể")["id"]
        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
            },
        )

        # (1) & (2) Ông Thịnh (63, nam) <-> Ngọc Mai (28, nữ)
        thinh = create_character(conn, book_id, {"name": "Ông Thịnh", "gender": "male", "age": 63})
        mai = create_character(conn, book_id, {"name": "Ngọc Mai", "gender": "female", "age": 28})
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": thinh["id"],
                "to_character_id": mai["id"],
                "bond_role": "Bác hàng xóm coi như con cháu — bạn thân của Hiền",
            },
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": mai["id"],
                "to_character_id": thinh["id"],
                "bond_role": "Bạn thân của Hiền — bác hàng xóm bậc cha chú",
            },
        )
        res_1 = suggest_address_terms(conn, book_id, thinh["id"], mai["id"])
        assert res_1["suggestions"][0]["self_term"] == "bác"
        assert res_1["suggestions"][0]["listener_term"] == "cháu"
        assert all(
            s["code"] not in ("XH1-001", "XH1-002", "XH1-007", "XH1-008")
            for s in res_1["suggestions"]
        )

        res_2 = suggest_address_terms(conn, book_id, mai["id"], thinh["id"])
        assert res_2["age_fallback"] is True
        assert res_2["suggestions"][0]["self_term"] == "cháu"
        assert res_2["suggestions"][0]["listener_term"] == "bác"

        # (3) Ông 58 (Tổ trưởng dân phố) -> cô 28 (cháu gái giữ nghề)
        dung = create_character(conn, book_id, {"name": "Bác Dũng", "gender": "male", "age": 58})
        hien = create_character(conn, book_id, {"name": "Hiền", "gender": "female", "age": 28})
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": dung["id"],
                "to_character_id": hien["id"],
                "bond_role": "Tổ trưởng dân phố — cháu gái giữ nghề trong khu tập thể",
            },
        )
        res_3 = suggest_address_terms(conn, book_id, dung["id"], hien["id"])
        assert all(s["code"] != "XH1-065" for s in res_3["suggestions"])
        assert res_3["suggestions"][0]["self_term"] == "bác"
        assert res_3["suggestions"][0]["listener_term"] == "cháu"

        # (4) Cô 28 -> chị 34: "Cháu gái trong ngõ — chị hàng xóm hay giúp đỡ"
        thao = create_character(conn, book_id, {"name": "Chị Thảo", "gender": "female", "age": 34})
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": hien["id"],
                "to_character_id": thao["id"],
                "bond_role": "Cháu gái trong ngõ — chị hàng xóm hay giúp đỡ",
            },
        )
        res_4 = suggest_address_terms(conn, book_id, hien["id"], thao["id"])
        assert all(
            s["code"] not in ("XH1-004", "XH1-005", "XH1-007", "XH1-008", "XH1-011", "XH1-015", "XH1-017", "XH1-019", "XH1-021", "XH1-023", "XH1-025", "XH1-027")
            for s in res_4["suggestions"]
        )
        assert res_4["suggestions"][0]["self_term"] == "em"
        assert res_4["suggestions"][0]["listener_term"] == "chị"

        # (5) Ông 65 -> ông 63 bạn già (không có tớ-cậu) vs hai bạn 30 tuổi (có tớ-cậu)
        bach = create_character(conn, book_id, {"name": "Ông Bách", "gender": "male", "age": 65})
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": bach["id"],
                "to_character_id": thinh["id"],
                "bond_role": "Bạn già tri kỷ cùng khu tập thể mấy chục năm",
            },
        )
        res_5a = suggest_address_terms(conn, book_id, bach["id"], thinh["id"])
        assert all(s["self_term"] != "tớ" for s in res_5a["suggestions"])
        assert res_5a["suggestions"][0]["self_term"] == "anh"
        assert res_5a["suggestions"][0]["listener_term"] == "em"

        an30 = create_character(conn, book_id, {"name": "An", "gender": "male", "age": 30})
        binh30 = create_character(conn, book_id, {"name": "Bình", "gender": "male", "age": 30})
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": an30["id"],
                "to_character_id": binh30["id"],
                "bond_role": "Bạn thân nối khố",
            },
        )
        res_5b = suggest_address_terms(conn, book_id, an30["id"], binh30["id"])
        assert any(s["self_term"] == "tớ" and s["listener_term"] == "cậu" for s in res_5b["suggestions"])

        # (6) Không bond_role ở cả hai chiều: biết tuổi -> age_fallback; thiếu tuổi -> rỗng
        khai = create_character(conn, book_id, {"name": "Khải", "gender": "male", "age": 31})
        no_age = create_character(conn, book_id, {"name": "Khách lạ", "gender": "male"})
        res_6a = suggest_address_terms(conn, book_id, khai["id"], thinh["id"])
        assert res_6a["age_fallback"] is True
        assert res_6a["suggestions"][0]["self_term"] == "cháu"
        assert res_6a["suggestions"][0]["listener_term"] == "bác"
        res_6b = suggest_address_terms(conn, book_id, khai["id"], no_age["id"])
        assert res_6b["suggestions"] == []
        assert res_6b["age_fallback"] is False

        # (7) Mẹ 45 -> con 18: XH1-002; mẹ 25 -> con 20: không gợi ý mẹ-con (generation_min_gap = 15)
        mom45 = create_character(conn, book_id, {"name": "Cô Lan", "gender": "female", "age": 45})
        dau18 = create_character(conn, book_id, {"name": "Vy", "gender": "female", "age": 18})
        create_relation(
            conn,
            book_id,
            {"from_character_id": mom45["id"], "to_character_id": dau18["id"], "bond_role": "Mẹ — con gái út"},
        )
        res_7a = suggest_address_terms(conn, book_id, mom45["id"], dau18["id"])
        assert res_7a["suggestions"][0]["code"] == "XH1-002"
        assert res_7a["suggestions"][0]["self_term"] == "mẹ"
        assert res_7a["suggestions"][0]["listener_term"] == "con"

        mom25 = create_character(conn, book_id, {"name": "Hoa", "gender": "female", "age": 25})
        dau20 = create_character(conn, book_id, {"name": "Cúc", "gender": "female", "age": 20})
        create_relation(
            conn,
            book_id,
            {"from_character_id": mom25["id"], "to_character_id": dau20["id"], "bond_role": "Mẹ — con gái út"},
        )
        res_7b = suggest_address_terms(conn, book_id, mom25["id"], dau20["id"])
        assert all(s["code"] != "XH1-002" for s in res_7b["suggestions"])

        # (8) Y tá 45 -> bệnh nhân nam 63: tôi - chú
        yen = create_character(conn, book_id, {"name": "Cô Yến", "gender": "female", "age": 45})
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": yen["id"],
                "to_character_id": thinh["id"],
                "bond_role": "Điều dưỡng trưởng phụ trách — bệnh nhân lớn tuổi",
            },
        )
        res_8 = suggest_address_terms(conn, book_id, yen["id"], thinh["id"])
        assert res_8["suggestions"][0]["self_term"] == "tôi"
        assert res_8["suggestions"][0]["listener_term"] == "chú"

        # (9) Biến thể lọc giới: con -> bố (nam) không có "mẹ", "u" trong biến thể gọi
        bo = create_character(conn, book_id, {"name": "Ông Nam", "gender": "male", "age": 50})
        con = create_character(conn, book_id, {"name": "Minh", "gender": "male", "age": 20})
        create_relation(
            conn,
            book_id,
            {"from_character_id": con["id"], "to_character_id": bo["id"], "bond_role": "Con trai — bố ruột"},
        )
        res_9 = suggest_address_terms(conn, book_id, con["id"], bo["id"])
        assert res_9["suggestions"][0]["code"] == "XH1-001"
        assert res_9["suggestions"][0]["listener_term"] == "bố"
        assert "mẹ" not in res_9["suggestions"][0]["listener_term_variants"]
        assert "u" not in res_9["suggestions"][0]["listener_term_variants"]
        assert "cha" in res_9["suggestions"][0]["listener_term_variants"]

        # Cải tiến cổ trang XH4: chênh 3 tuổi rơi age_fallback không ra "lão phu - tiểu hữu"; chênh >= 15 mới ra
        b_ancient = create_book(conn, "Cổ trang Hoa")["id"]
        update_setting_profile(
            conn,
            b_ancient,
            {
                "cultural_sphere": "east_asian_sinosphere",
                "temporal_era": "pre_modern",
                "world_rule_mode": "mundane_realistic",
            },
        )
        y25 = create_character(conn, b_ancient, {"name": "Tiểu Lâm", "gender": "male", "age": 25})
        o28 = create_character(conn, b_ancient, {"name": "Lý công tử", "gender": "male", "age": 28})
        elder55 = create_character(conn, b_ancient, {"name": "Trần lão", "gender": "male", "age": 55})
        res_anc_near = suggest_address_terms(conn, b_ancient, o28["id"], y25["id"])
        assert res_anc_near["age_fallback"] is True
        assert all(s["code"] not in ("XH4-027", "XH4-028") for s in res_anc_near["suggestions"])
        assert res_anc_near["suggestions"][0]["code"] == "XH4-026"
        res_anc_gen = suggest_address_terms(conn, b_ancient, y25["id"], elder55["id"])
        assert res_anc_gen["age_fallback"] is True
        assert any(s["code"] == "XH4-027" for s in res_anc_gen["suggestions"])
    finally:
        conn.close()


def test_ui_address_suggestions_static_and_node_dom():
    """Tiêu chí 13 & 14: kiểm tĩnh chữ hiển thị, trần 400, an toàn DOM và hành vi Node DOM.

    Hộp đặt xưng hô trên thẻ nhân vật: test_address_suggestion_fills_every_box_and_asks_for_the_bond."""
    repo_root = Path(__file__).resolve().parent.parent
    chars_js = (repo_root / "web" / "js" / "characters.js").read_text(encoding="utf-8")
    addr_js = (repo_root / "web" / "js" / "address_terms.js").read_text(encoding="utf-8")
    outline_js = (repo_root / "web" / "js" / "outline_review.js").read_text(encoding="utf-8")
    findings_js = (repo_root / "web" / "js" / "findings.js").read_text(encoding="utf-8")
    app_css = (repo_root / "web" / "css" / "app.css").read_text(encoding="utf-8")

    # 1. Đường API và chữ hiển thị đã duyệt
    for fname, content in (
        ("characters.js", chars_js),
        ("address_terms.js", addr_js),
        ("outline_review.js", outline_js),
        ("findings.js", findings_js),
    ):
        if fname != "characters.js":
            assert "/address_suggestions" in content, f"{fname} thiếu đường API address_suggestions"
        for forbidden_dom in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
            assert forbidden_dom not in content, f"{fname} không được dùng {forbidden_dom}"
        assert "XH1-" not in content, f"{fname} không được chứa mã dòng bảng"
        for axis_name in ("vn_indigenous", "east_asian_sinosphere", "western_euro_american"):
            if fname != "world.js":
                assert axis_name not in content, f"{fname} không được chứa tên trục {axis_name}"

    for required in (
        "Gợi ý cách xưng hô",
        "Chỉ dùng khi thật hợp",
        "Hoặc xưng:",
        "Hoặc gọi:",
        'Muốn có gợi ý, hãy ghi "Quan hệ và vai vế" cho hai người ở thẻ đôi.',
        "Chưa rõ quan hệ của hai người nên gợi ý theo tuổi.",
        "cách gọi bạn tự ghi",
        "Cách xưng bạn tự ghi, gọi",
        "Dòng này không có sẵn từ, bạn tự ghi cách xưng và gọi",
    ):
        assert required in chars_js, f"characters.js thiếu chuỗi đã duyệt: {required!r}"
    assert "(tự điền)" not in chars_js

    assert "Cách xưng gọi này nên tránh giữa " in findings_js
    assert "address_suggestions" in outline_js
    assert " (theo tuổi)" in outline_js
    assert '_cfield(box,"xh_note",term?.usage_note,true,400)' in addr_js
    assert "address-suggestion-box" in app_css

    # 2. Chạy Node.js kiểm DOM thực tế cho chỗ 3
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Không tìm thấy node để kiểm DOM")

    sample_suggest = {
        "suggestions": [
            {
                "code": "XH1-049",
                "speaker_label": "nhân viên",
                "listener_label": "cấp trên",
                "condition": "hoàn cảnh thường ngày/riêng tư (thường ngày, riêng tư)",
                "self_term": "em",
                "listener_term": "anh",
                "other_self_terms": ["tôi"],
                "other_listener_terms": ["chị", "chức danh"],
                "self_term_variants": ["cháu"],
                "listener_term_variants": ["sếp", "anh"],
                "usage_note": "Lúc dùng: Giao tiếp công sở. Lúc tránh: Họp trang trọng.",
                "level": "restrained",
            }
        ],
        "missing_bond_role": False,
        "in_reference": False,
        "avoid_matches": [
            {
                "code": "XH1-003",
                "speaker_label": "con",
                "listener_label": "bố / mẹ",
                "condition": "—",
                "avoid_when": "Sai quan hệ ruột thịt.",
            }
        ],
    }

    node_script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

function makeClassList(el) {
  const tokens = new Set((el._className || "").split(/\s+/).filter(Boolean));
  return {
    add(...items) { for (const x of items) for (const t of String(x).split(/\s+/)) if (t) tokens.add(t); el._className = Array.from(tokens).join(" "); },
    remove(...items) { for (const x of items) tokens.delete(x); el._className = Array.from(tokens).join(" "); },
    contains(x) { return tokens.has(x); },
    toggle(x, force) {
      if (force === undefined) { if (tokens.has(x)) tokens.delete(x); else tokens.add(x); }
      else if (force) tokens.add(x); else tokens.delete(x);
      el._className = Array.from(tokens).join(" ");
    },
  };
}
function createEl(tag) {
  const el = {
    tagName: String(tag).toUpperCase(),
    attrs: {},
    children: [],
    listeners: {},
    value: "",
    textContent: "",
    disabled: false,
    _className: "",
    dataset: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] ?? null; },
    appendChild(c) {
      if (c && c._isFragment) { for (const fc of c.children) this.appendChild(fc); }
      else {
        this.children.push(c);
        if (this.tagName === "SELECT" && c && c.tagName === "OPTION") {
          if (c.selected || this.value === "") this.value = c.value;
        }
      }
      return c;
    },
    replaceChildren(...nodes) {
      this.children = [];
      if (this.tagName === "SELECT") this.value = "";
      for (const n of nodes) this.appendChild(n);
    },
    addEventListener(evt, fn) { if (!this.listeners[evt]) this.listeners[evt] = []; this.listeners[evt].push(fn); },
    click() { for (const fn of (this.listeners.click || [])) fn({ target: this, preventDefault() {} }); },
    focus() {},
    querySelector() { return null; },
  };
  Object.defineProperty(el, "className", {
    get() { return el._className; },
    set(v) { el._className = String(v || ""); el.classList = makeClassList(el); },
  });
  Object.defineProperty(el, "options", {
    get() { return this.children.filter((c) => c && c.tagName === "OPTION"); },
  });
  el.classList = makeClassList(el);
  return el;
}
function walkText(node) {
  if (!node) return "";
  let out = node.textContent || "";
  for (const c of (node.children || [])) out += "\n" + walkText(c);
  return out;
}
function findAll(node, pred, out = []) {
  if (!node) return out;
  if (pred(node)) out.push(node);
  for (const c of (node.children || [])) findAll(c, pred, out);
  return out;
}

const sampleSuggest = JSON.parse(process.env.SAMPLE_SUGGEST);
let mode = "with_suggestions";
const proposalsPayload = [
  {
    id: 55,
    book_id: 1,
    kind: "address_new",
    status: "pending",
    character_id: 1,
    character_name: "Vy",
    listener_name: "Lan",
    payload_json: { listener_character_id: 2, self_term: "tôi", listener_term: "bạn", quote: "Tôi nói với bạn." },
  },
];

const ctx = {
  console,
  setTimeout,
  clearTimeout,
  encodeURIComponent,
  window: { location: { hash: "#/chapters/10/findings" } },
  document: {
    createElement: createEl, addEventListener() {}, removeEventListener() {},
    createElementNS: (_ns, tag) => createEl(tag),
    createTextNode: (t) => ({ tagName: "#TEXT", textContent: String(t), children: [] }),
    createDocumentFragment: () => ({ _isFragment: true, children: [], appendChild(c) { this.children.push(c); return c; } }),
  },
  _WORLD_TRASH_ICON_PATHS: [],
  _WORLD_EDIT_ICON_PATHS: [],
  _createWorldSvgIcon: () => createEl("svg"),
  _uiRenderPageHead: () => createEl("div"),
  _uiRenderNextBar: () => createEl("div"),
  _uiRenderAskAi: () => createEl("button"),
  _uiKeepFocus: (_root, redraw) => redraw(),
  setBeforeLeaveGuard: () => {},
  _uiCreateInfoButton: () => createEl("button"),
  _uiCreateIcon: () => createEl("span"),
  _uiRenderEmpty: () => createEl("div"),
  _uiSelectNext: () => null,
  _uiSyncScrim: () => {},
  _closeMobileDrawers: () => {},
  _saveCurrentBookId: () => {},
  _setRailMode: () => {},
  _uiGetRouteToken: () => 0,
  openModal: () => {},
  closeModal: () => {},
  showToast: () => {},
  navigateTo: () => {},
  updateTopbar: () => {},
  renderCharactersSubsection: undefined,
  callApi: async (url) => {
    if (url.includes("/api/auth/status")) return { logged_in: true };
    if (url.includes("/address_suggestions")) {
      if (mode === "with_suggestions") return sampleSuggest;
      if (mode === "in_reference_true") return { suggestions: sampleSuggest.suggestions, missing_bond_role: false, in_reference: true, avoid_matches: [] };
    }
    if (url.includes("/characters")) return [{ id: 1, name: "Vy", deleted: 0 }, { id: 2, name: "Lan", deleted: 0 }];
    if (url.includes("/address_terms")) return [];
    if (url.includes("/chapters/10/findings")) return [];
    if (url.includes("/chapters/10/refine_view")) return { current_chapter_version: { id: 1, content: "Tôi nói với bạn.", paragraphs: [] }, previous_chapter_version: null, diff: null };
    if (url.includes("/chapters/10/proposals")) return proposalsPayload;
    if (url.includes("/chapters/10/ledger_changes")) return [];
    if (url.includes("/chapters/10/update_state")) return { review: "", gate_results: [], created_at: "" };
    if (url.includes("/chapters/10")) return { id: 10, book_id: 1, number: 1, title: "Chương 1", current_chapter_version_id: 1 };
    if (url.includes("/books/1/overview")) return { book: { id: 1, title: "Sách" }, chapters: [{ id: 10, number: 1, title: "Chương 1", has_text: true }] };
    if (url.includes("/plot_thread_health")) return { dormant: [], warnings: [] };
    if (url.includes("/foreshadow_health")) return { items: [], warnings: [], auto_dropped: [] };
    if (url.includes("/character_card_schema")) return { proposals: {}, relation: {} };
    return {};
  },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.env.UI_TEXT_JS, "utf8"), ctx);
vm.runInContext(fs.readFileSync(process.env.CHARS_JS, "utf8"), ctx);
vm.runInContext(fs.readFileSync(process.env.ADDR_JS, "utf8"), ctx);
vm.runInContext(fs.readFileSync(process.env.FINDINGS_JS, "utf8"), ctx);

(async () => {
  // Chỗ 3: findings.js address_new khi in_reference=false -> hiện avoid_matches + gợi ý + Dùng mở ô sửa và điền 2 ô
  mode = "with_suggestions";
  const fRoot = createEl("div");
  await ctx.renderFindingsScreen(fRoot, 10);
  const pendingTab = findAll(fRoot, (el) => el.tagName === "BUTTON" && walkText(el).includes("Chờ duyệt"))[0];
  assert(pendingTab);
  pendingTab.click();
  await new Promise((r) => setTimeout(r, 20));
  const fText = walkText(fRoot);
  assert(fText.includes("Cách xưng gọi này nên tránh giữa con và bố / mẹ: Sai quan hệ ruột thịt."));
  assert(fText.includes("Gợi ý cách xưng hô"));
  const fUseBtn = findAll(fRoot, (el) => el.tagName === "BUTTON" && walkText(el).trim() === "Dùng")[0];
  assert(fUseBtn);
  fUseBtn.click();
  await new Promise((r) => setTimeout(r, 10));
  const fSelf = findAll(fRoot, (el) => el.id === "pe-55-self_term")[0];
  const fList = findAll(fRoot, (el) => el.id === "pe-55-listener_term")[0];
  assert.strictEqual(fSelf.value, "em");
  assert.strictEqual(fList.value, "anh");

  // Chỗ 3: in_reference=true -> không hiện khối gợi ý hay cảnh báo tránh
  mode = "in_reference_true";
  const fRoot2 = createEl("div");
  await ctx.renderFindingsScreen(fRoot2, 10);
  const pendingTab2 = findAll(fRoot2, (el) => el.tagName === "BUTTON" && walkText(el).includes("Chờ duyệt"))[0];
  assert(pendingTab2);
  pendingTab2.click();
  await new Promise((r) => setTimeout(r, 20));
  const fText2 = walkText(fRoot2);
  assert(!fText2.includes("Gợi ý cách xưng hô"));
  assert(!fText2.includes("Cách xưng gọi này nên tránh"));

  // Phần B (mục 2.3): age_fallback=true (có & không có missing_bond_role) và 3 chuỗi thay "(tự điền)"
  const fbBoxWithMissing = ctx._buildAddressSuggestionBox({
    data: {
      age_fallback: true,
      missing_bond_role: true,
      suggestions: [
        {
          code: "XH1-058",
          speaker_label: "người trẻ",
          listener_label: "người lạ lớn tuổi",
          condition: "—",
          self_term: "cháu",
          listener_term: "",
          other_self_terms: [],
          other_listener_terms: [],
          self_term_variants: [],
          listener_term_variants: [],
          usage_note: "",
          level: "natural",
        },
        {
          code: "XH1-059",
          speaker_label: "người lạ lớn tuổi",
          listener_label: "người trẻ",
          condition: "—",
          self_term: "",
          listener_term: "cháu",
          other_self_terms: [],
          other_listener_terms: [],
          self_term_variants: [],
          listener_term_variants: [],
          usage_note: "",
          level: "natural",
        },
        {
          code: "XH3-012",
          speaker_label: "nhân viên",
          listener_label: "cấp trên",
          condition: "—",
          self_term: "",
          listener_term: "",
          other_self_terms: [],
          other_listener_terms: ["[Họ] tổng"],
          self_term_variants: [],
          listener_term_variants: [],
          usage_note: "",
          level: "restrained",
        },
      ],
    },
    onUse: () => {},
  });
  const fbMissingText = walkText(fbBoxWithMissing);
  assert(fbMissingText.includes("Chưa rõ quan hệ của hai người nên gợi ý theo tuổi."));
  assert(fbMissingText.includes('Muốn có gợi ý, hãy ghi "Quan hệ và vai vế" cho hai người ở thẻ đôi.'));
  assert(fbMissingText.includes('Xưng "cháu", cách gọi bạn tự ghi'));
  assert(fbMissingText.includes('Cách xưng bạn tự ghi, gọi "cháu"'));
  assert(fbMissingText.includes("Dòng này không có sẵn từ, bạn tự ghi cách xưng và gọi"));
  assert(!fbMissingText.includes("(tự điền)"));

  const fbBoxKnownBond = ctx._buildAddressSuggestionBox({
    data: {
      age_fallback: true,
      missing_bond_role: false,
      suggestions: [sampleSuggest.suggestions[0]],
    },
    onUse: () => {},
  });
  const fbKnownText = walkText(fbBoxKnownBond);
  assert(fbKnownText.includes("Chưa rõ quan hệ của hai người nên gợi ý theo tuổi."));
  assert(!fbKnownText.includes('Muốn có gợi ý, hãy ghi "Quan hệ và vai vế"'));
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
"""

    node_env = {
        "SAMPLE_SUGGEST": json.dumps(sample_suggest, ensure_ascii=False),
        "UI_TEXT_JS": str(repo_root / "web" / "js" / "ui_text.js"),
        "CHARS_JS": str(repo_root / "web" / "js" / "characters.js"),
        "ADDR_JS": str(repo_root / "web" / "js" / "address_terms.js"),
        "FINDINGS_JS": str(repo_root / "web" / "js" / "findings.js"),
    }
    if "SystemRoot" in os.environ:
        node_env["SystemRoot"] = os.environ["SystemRoot"]
    proc = subprocess.run(
        [node_bin, "-e", node_script],
        env=node_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, f"Node UI check failed:\n{proc.stderr}\n{proc.stdout}"

