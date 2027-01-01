"""Bộ kiểm thử đơn vị cho app/world (hồ sơ bối cảnh, sự thật cố định, bối cảnh chương)."""

from pathlib import Path
import unicodedata

import pytest

from app.storage import (
    create_book,
    create_chapter,
    delete_book,
    open_database,
    purge_book,
    purge_chapter,
    update_chapter_story_days,
)
import app.world
from app.world import (
    VALID_ADDRESS_TERM_SOURCES,
    VALID_CULTURAL_SPHERES,
    VALID_FORESHADOW_STATUSES,
    VALID_GENDERS,
    VALID_GENERATIONS,
    VALID_NARRATIVE_POVS,
    VALID_PLOT_THREAD_STATUSES,
    VALID_REGIONAL_VOICES,
    VALID_STORY_LAYERS,
    VALID_TEMPORAL_ERAS,
    VALID_TONES,
    VALID_WORLD_RULE_MODES,
    VALID_DAY_CERTAINTIES,
    VALID_TIMES_OF_DAY,
    address_terms_at,
    change_address_term,
    create_address_term,
    create_calendar_mark,
    create_character,
    create_fixed_fact,
    create_foreshadow,
    create_lore_entry,
    create_plot_thread,
    create_story_event,
    delete_character,
    delete_fixed_fact,
    delete_foreshadow,
    delete_lore_entry,
    delete_plot_thread,
    delete_story_event,
    find_backward_story_days,
    get_chapter_context,
    get_character_usage,
    get_setting_profile,
    list_address_terms,
    list_calendar_marks,
    list_characters,
    list_fixed_facts,
    list_foreshadows,
    list_lore_entries,
    list_plot_threads,
    list_story_events,
    purge_address_term,
    purge_calendar_mark,
    purge_character,
    purge_fixed_fact,
    purge_foreshadow,
    purge_lore_entry,
    purge_plot_thread,
    purge_story_event,
    relative_day_label,
    undelete_character,
    undelete_fixed_fact,
    undelete_foreshadow,
    undelete_lore_entry,
    undelete_plot_thread,
    undelete_story_event,
    update_address_term,
    update_calendar_mark,
    update_chapter_context,
    update_character,
    update_fixed_fact,
    update_foreshadow,
    update_lore_entry,
    update_plot_thread,
    update_setting_profile,
    update_story_event,
)


def test_world_valid_frozensets_types_and_contents():
    """Các hằng VALID_* đều là frozenset chứa đúng giá trị của quy ước."""
    assert isinstance(VALID_CULTURAL_SPHERES, frozenset)
    assert len(VALID_CULTURAL_SPHERES) == 5
    assert isinstance(VALID_TEMPORAL_ERAS, frozenset)
    assert len(VALID_TEMPORAL_ERAS) == 5
    assert isinstance(VALID_WORLD_RULE_MODES, frozenset)
    assert len(VALID_WORLD_RULE_MODES) == 5
    assert not hasattr(app.world, "VALID_DEFAULT_REGISTERS")
    assert not hasattr(app.world, "VALID_VN_PERIODS")
    assert isinstance(VALID_NARRATIVE_POVS, frozenset)
    assert len(VALID_NARRATIVE_POVS) == 3
    assert isinstance(VALID_TONES, frozenset)
    assert VALID_TONES == frozenset({"private", "formal"})
    assert isinstance(VALID_STORY_LAYERS, frozenset)
    assert len(VALID_STORY_LAYERS) == 5


def test_setting_profile_default_without_writing(tmp_path: Path):
    """5.2.1: Chưa có hàng trả mặc định, không ghi vào bảng setting_profile."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách thử bối cảnh mặc định")
    book_id = book["id"]

    default_prof = get_setting_profile(conn, book_id)
    assert default_prof == {
        "book_id": book_id,
        "cultural_sphere": None,
        "temporal_era": None,
        "world_rule_mode": None,
        "story_elements": None,
        "narrative_pov": "third_limited",
        "pov_character_id": None,
        "calendar_kind": "none",
        "calendar_start_date": None,
        "custom_year_start": None,
        "custom_year_template": None,
    }
    row_count = conn.execute(
        "SELECT COUNT(*) FROM setting_profile WHERE book_id = ?",
        (book_id,),
    ).fetchone()[0]
    assert row_count == 0
    conn.close()


def test_setting_profile_update_readback_and_trashed_book(tmp_path: Path):
    """5.2.2 & 5.2.5: Ghi đè hồ sơ rồi đọc lại đúng; sách trong thùng rác vẫn đọc/ghi được."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách thử ghi hồ sơ")
    book_id = book["id"]

    updated = update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
            "narrative_pov": "first_person",
        },
    )
    assert updated == {
        "book_id": book_id,
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
        "story_elements": None,
        "narrative_pov": "first_person",
        "pov_character_id": None,
        "calendar_kind": "none",
        "calendar_start_date": None,
        "custom_year_start": None,
        "custom_year_template": None,
    }
    assert get_setting_profile(conn, book_id) == updated

    delete_book(conn, book_id)
    reset_prof = update_setting_profile(conn, book_id, {})
    assert reset_prof["cultural_sphere"] is None
    assert reset_prof["narrative_pov"] == "third_limited"
    assert get_setting_profile(conn, book_id) == reset_prof
    conn.close()


def test_setting_profile_invalid_enum_values_report_vietnamese_field_names(tmp_path: Path):
    """5.2.3: Mỗi trường liệt kê nhận giá trị sai -> ValueError nêu tên trường bằng chữ Việt."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Sách kiểm lỗi liệt kê")["id"]

    invalid_cases = [
        ({"cultural_sphere": "viet_nam"}, "Nếp sống"),
        ({"temporal_era": "co_dai"}, "Thời của truyện"),
        ({"world_rule_mode": "tu_tien"}, "Sức mạnh khác thường"),
        ({"narrative_pov": "ngoi_1"}, "Ngôi kể"),
        ({"narrative_pov": None}, "Ngôi kể"),
    ]
    for bad_profile, expected_label in invalid_cases:
        with pytest.raises(ValueError) as exc_info:
            update_setting_profile(conn, book_id, bad_profile)
        assert expected_label in str(exc_info.value)
    conn.close()


def test_setting_profile_vn_temporal_era_rules_and_legacy_readback(tmp_path: Path):
    """5.2.4: Văn hóa Việt Nam chỉ đi với Hiện đại, Tương lai hoặc Phong kiến; Cổ đại/Cận đại bị từ chối; hồ sơ cũ đọc được."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Sách kiểm luật thời đại Việt Nam")["id"]

    expected_msg = (
        "Truyện ở Việt Nam không chọn được thời Cận đại. "
        "Hãy chọn thời khác, hoặc chọn nếp sống Trung Hoa."
    )

    with pytest.raises(ValueError) as exc_early:
        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "early_modern_transitional",
            },
        )
    assert str(exc_early.value) == expected_msg

    for era in ("pre_modern", "contemporary_modern", "futuristic", "apocalypse", None):
        saved = update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": era,
            },
        )
        assert saved["cultural_sphere"] == "vn_indigenous"
        assert saved["temporal_era"] == era

    for era in ("pre_modern", "early_modern_transitional"):
        saved = update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "east_asian_sinosphere",
                "temporal_era": era,
            },
        )
        assert saved["cultural_sphere"] == "east_asian_sinosphere"
        assert saved["temporal_era"] == era

    conn.execute(
        "UPDATE setting_profile SET cultural_sphere = 'vn_indigenous', temporal_era = 'early_modern_transitional' WHERE book_id = ?",
        (book_id,),
    )
    conn.commit()

    legacy_prof = get_setting_profile(conn, book_id)
    assert legacy_prof["cultural_sphere"] == "vn_indigenous"
    assert legacy_prof["temporal_era"] == "early_modern_transitional"

    legacy_payload = {k: v for k, v in legacy_prof.items() if k != "book_id"}
    with pytest.raises(ValueError) as exc_legacy_update:
        update_setting_profile(conn, book_id, legacy_payload)
    assert str(exc_legacy_update.value) == expected_msg
    conn.close()


def test_setting_profile_unknown_key_pov_character_and_missing_book(tmp_path: Path):
    """5.2.2: Khóa lạ -> ValueError; pov_character_id khác None -> ValueError; sách không có -> LookupError."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Sách kiểm khóa lạ")["id"]

    with pytest.raises(LookupError):
        get_setting_profile(conn, 9999)
    with pytest.raises(LookupError):
        update_setting_profile(conn, 9999, {})

    with pytest.raises(ValueError):
        update_setting_profile(conn, book_id, {"unknown_field": "abc"})

    with pytest.raises(
        ValueError,
        match=r"^Trường không hợp lệ trong hồ sơ bối cảnh: 'default_register'\.$",
    ):
        update_setting_profile(conn, book_id, {"default_register": "standard"})

    with pytest.raises(
        ValueError,
        match=r"^Trường không hợp lệ trong hồ sơ bối cảnh: 'vn_period'\.$",
    ):
        update_setting_profile(conn, book_id, {"vn_period": "since_2015"})

    with pytest.raises(ValueError) as exc_pov:
        update_setting_profile(conn, book_id, {"pov_character_id": 1})
    assert str(exc_pov.value) == "Nhân vật điểm nhìn không hợp lệ: '1'."

    prof = update_setting_profile(conn, book_id, {"pov_character_id": None})
    assert prof["pov_character_id"] is None
    conn.close()


def test_fixed_fact_create_and_reorder_up_and_down(tmp_path: Path):
    """5.3.2 & 5.3.3: Tạo 3 mục vị trí 1, 2, 3; chuẩn hóa NFC; chuyển mục 3 lên 1 và chuyển mục 1 xuống 3."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Sách thứ tự sự thật")["id"]

    raw_nfd = unicodedata.normalize("NFD", "  Linh 24 tuổi, là em họ của Nam.  ")
    f1 = create_fixed_fact(conn, book_id, raw_nfd)
    f2 = create_fixed_fact(conn, book_id, "Nhà bà Hiền ở ngõ nhỏ phố Hàng Đào.")
    f3 = create_fixed_fact(conn, book_id, "Khoa không biết bơi từ nhỏ.")

    assert f1["content"] == unicodedata.normalize("NFC", "Linh 24 tuổi, là em họ của Nam.")
    assert [f1["position"], f2["position"], f3["position"]] == [1, 2, 3]

    # Chuyển mục 3 lên vị trí 1 -> thứ tự mới: f3 (1), f1 (2), f2 (3)
    moved_up = update_fixed_fact(conn, f3["id"], position=1)
    assert moved_up["position"] == 1
    after_up = list_fixed_facts(conn, book_id)
    assert [item["id"] for item in after_up] == [f3["id"], f1["id"], f2["id"]]
    assert [item["position"] for item in after_up] == [1, 2, 3]

    # Chuyển mục đầu (f3, đang vị trí 1) xuống vị trí 3 -> thứ tự về lại: f1 (1), f2 (2), f3 (3)
    moved_down = update_fixed_fact(conn, f3["id"], position=3)
    assert moved_down["position"] == 3
    after_down = list_fixed_facts(conn, book_id)
    assert [item["id"] for item in after_down] == [f1["id"], f2["id"], f3["id"]]
    assert [item["position"] for item in after_down] == [1, 2, 3]
    conn.close()


def test_fixed_fact_soft_delete_undelete_to_end_and_purge(tmp_path: Path):
    """5.3.4–5.3.6: Xóa mềm mục giữa dồn vị trí 1..2; lấy lại về cuối (vị trí 3); xóa hẳn mất khỏi include_deleted=True."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Sách thùng rác sự thật")["id"]

    f1 = create_fixed_fact(conn, book_id, "Sự thật 1")
    f2 = create_fixed_fact(conn, book_id, "Sự thật 2")
    f3 = create_fixed_fact(conn, book_id, "Sự thật 3")

    # Xóa mềm mục giữa (f2) -> còn f1 (1), f3 (2)
    del_res = delete_fixed_fact(conn, f2["id"])
    assert del_res["deleted"] == 1
    # Gọi xóa mềm lần nữa khi đã ở thùng rác -> không lỗi, giữ nguyên
    assert delete_fixed_fact(conn, f2["id"])["deleted"] == 1

    active_after_del = list_fixed_facts(conn, book_id)
    assert [item["id"] for item in active_after_del] == [f1["id"], f3["id"]]
    assert [item["position"] for item in active_after_del] == [1, 2]

    all_with_del = list_fixed_facts(conn, book_id, include_deleted=True)
    assert [item["id"] for item in all_with_del] == [f1["id"], f3["id"], f2["id"]]
    assert all_with_del[2]["deleted"] == 1

    # Lấy lại f2 -> về cuối danh sách (vị trí 3)
    undel_res = undelete_fixed_fact(conn, f2["id"])
    assert undel_res["deleted"] == 0
    assert undel_res["position"] == 3
    # Gọi lấy lại lần nữa khi đang hoạt động -> không đổi gì
    assert undelete_fixed_fact(conn, f2["id"])["position"] == 3

    active_after_undel = list_fixed_facts(conn, book_id)
    assert [item["id"] for item in active_after_undel] == [f1["id"], f3["id"], f2["id"]]
    assert [item["position"] for item in active_after_undel] == [1, 2, 3]

    # Xóa lại rồi xóa hẳn
    delete_fixed_fact(conn, f2["id"])
    purge_fixed_fact(conn, f2["id"])
    remaining_all = list_fixed_facts(conn, book_id, include_deleted=True)
    assert [item["id"] for item in remaining_all] == [f1["id"], f3["id"]]
    conn.close()


def test_fixed_fact_validation_and_error_cases(tmp_path: Path):
    """5.3: Rỗng / >500 ký tự -> ValueError; xóa hẳn mục chưa xóa -> ValueError; đổi vị trí mục đã xóa -> ValueError; không có -> LookupError."""
    conn = open_database(tmp_path / "novelapp.db")
    book_id = create_book(conn, "Sách kiểm lỗi sự thật")["id"]

    with pytest.raises(LookupError):
        list_fixed_facts(conn, 9999)
    with pytest.raises(LookupError):
        create_fixed_fact(conn, 9999, "Nội dung")

    with pytest.raises(ValueError) as exc_empty:
        create_fixed_fact(conn, book_id, "   \n\t  ")
    assert str(exc_empty.value) == "Sự thật cố định không được để trống."

    with pytest.raises(ValueError) as exc_long:
        create_fixed_fact(conn, book_id, "a" * 501)
    assert str(exc_long.value) == "Sự thật cố định tối đa 500 ký tự."

    fact = create_fixed_fact(conn, book_id, "a" * 500)
    assert len(fact["content"]) == 500

    with pytest.raises(ValueError) as exc_purge:
        purge_fixed_fact(conn, fact["id"])
    assert str(exc_purge.value) == "Chỉ xóa hẳn được sự thật cố định đang ở thùng rác."

    with pytest.raises(ValueError):
        update_fixed_fact(conn, fact["id"], position=0)
    with pytest.raises(ValueError):
        update_fixed_fact(conn, fact["id"], position=2)

    delete_fixed_fact(conn, fact["id"])
    edited_deleted = update_fixed_fact(conn, fact["id"], content="Nội dung sửa trong thùng rác")
    assert edited_deleted["content"] == "Nội dung sửa trong thùng rác"

    with pytest.raises(ValueError) as exc_pos_del:
        update_fixed_fact(conn, fact["id"], position=1)
    assert str(exc_pos_del.value) == "Lấy lại sự thật cố định trước khi đổi thứ tự."

    for fn in (
        lambda: update_fixed_fact(conn, 9999, content="Thử"),
        lambda: delete_fixed_fact(conn, 9999),
        lambda: undelete_fixed_fact(conn, 9999),
        lambda: purge_fixed_fact(conn, 9999),
    ):
        with pytest.raises(LookupError):
            fn()
    conn.close()


def test_chapter_context_default_and_update_readback(tmp_path: Path):
    """5.4.1 & 5.4.2: Mặc định khi chưa có hàng; ghi và đọc lại đúng, chuẩn hóa NFC."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách bối cảnh chương")
    chap = create_chapter(conn, book["id"], "Chương 1")
    chap_id = chap["id"]

    default_ctx = get_chapter_context(conn, chap_id)
    assert default_ctx == {
        "chapter_id": chap_id,
        "location": "",
        "present_character_ids": [],
        "tone": None,
        "story_layer": "main",
    }

    nfd_loc = unicodedata.normalize("NFD", "  Quán trà đầu ngõ Hàng Đào  ")
    updated = update_chapter_context(
        conn,
        chap_id,
        {
            "location": nfd_loc,
            "present_character_ids": [],
            "tone": "private",
            "story_layer": "dream_or_flashback",
        },
    )
    assert updated == {
        "chapter_id": chap_id,
        "location": unicodedata.normalize("NFC", "Quán trà đầu ngõ Hàng Đào"),
        "present_character_ids": [],
        "tone": "private",
        "story_layer": "dream_or_flashback",
    }
    assert get_chapter_context(conn, chap_id) == updated
    conn.close()


def test_chapter_context_validation_errors(tmp_path: Path):
    """5.4.2: location > 200, tone/story_layer sai, khóa lạ, present_character_ids khác rỗng -> ValueError; chương lạ -> LookupError."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách kiểm lỗi bối cảnh chương")
    chap_id = create_chapter(conn, book["id"], "Chương 1")["id"]

    with pytest.raises(LookupError):
        get_chapter_context(conn, 9999)
    with pytest.raises(LookupError):
        update_chapter_context(conn, 9999, {})

    with pytest.raises(ValueError):
        update_chapter_context(conn, chap_id, {"location": "x" * 201})
    with pytest.raises(ValueError):
        update_chapter_context(conn, chap_id, {"tone": "public"})
    with pytest.raises(ValueError):
        update_chapter_context(conn, chap_id, {"story_layer": "other_layer"})
    with pytest.raises(ValueError):
        update_chapter_context(conn, chap_id, {"extra_key": 123})

    with pytest.raises(ValueError) as exc_chars:
        update_chapter_context(conn, chap_id, {"present_character_ids": [1]})
    assert str(exc_chars.value) == "Nhân vật có mặt không hợp lệ: '1'."
    conn.close()


def test_purge_book_and_purge_chapter_clean_up_world_tables(tmp_path: Path):
    """5.5.2 & 5.5.4: Xóa hẳn sách có hồ sơ + 2 sự thật (1 chưa xóa, 1 đã xóa) + bối cảnh chương; xóa hẳn chương có bối cảnh."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách xóa hẳn toàn bộ")
    c1 = create_chapter(conn, book["id"], "Chương 1")
    c2 = create_chapter(conn, book["id"], "Chương 2")

    update_setting_profile(
        conn,
        book["id"],
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    f_active = create_fixed_fact(conn, book["id"], "Sự thật đang dùng")
    f_trashed = create_fixed_fact(conn, book["id"], "Sự thật trong thùng rác")
    delete_fixed_fact(conn, f_trashed["id"])
    assert f_active["id"] != f_trashed["id"]

    update_chapter_context(conn, c1["id"], {"location": "Phố cổ", "tone": "private"})
    update_chapter_context(conn, c2["id"], {"location": "Bến sông", "tone": "formal"})

    purge_chapter(conn, c1["id"])
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM chapter_context WHERE chapter_id = ?",
            (c1["id"],),
        ).fetchone()[0]
        == 0
    )
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM chapter_context WHERE chapter_id = ?",
            (c2["id"],),
        ).fetchone()[0]
        == 1
    )

    delete_book(conn, book["id"])
    purge_book(conn, book["id"])

    assert (
        conn.execute(
            "SELECT COUNT(*) FROM setting_profile WHERE book_id = ?",
            (book["id"],),
        ).fetchone()[0]
        == 0
    )
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM fixed_fact WHERE book_id = ?",
            (book["id"],),
        ).fetchone()[0]
        == 0
    )
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM chapter_context WHERE chapter_id = ?",
            (c2["id"],),
        ).fetchone()[0]
        == 0
    )
    conn.close()


def test_character_constants_valid_frozensets():
    """Hằng frozenset giá trị hợp lệ của nhân vật đúng theo quy ước."""
    assert isinstance(VALID_GENDERS, frozenset)
    assert VALID_GENDERS == frozenset({"male", "female", "other"})

    assert isinstance(VALID_GENERATIONS, frozenset)
    assert VALID_GENERATIONS == frozenset(
        {"child", "teen", "young_adult", "middle_aged", "elderly"}
    )

    assert isinstance(VALID_REGIONAL_VOICES, frozenset)
    assert VALID_REGIONAL_VOICES == frozenset({"standard"})


def test_character_create_minimal_and_full_and_nfc_normalization(tmp_path: Path):
    """Tạo với chỉ name hoặc đủ trường; chuẩn hóa NFC và cắt khoảng trắng."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách thử nhân vật")

    # Chỉ có name
    c_min = create_character(conn, book["id"], {"name": "Nguyễn Văn A"})
    assert len(c_min) == 21
    assert c_min["now_text"] == ""
    assert c_min["card_warnings"] == []
    assert c_min["book_id"] == book["id"]
    assert c_min["name"] == "Nguyễn Văn A"
    assert c_min["aliases"] == []
    assert c_min["gender"] is None
    assert c_min["age"] is None
    assert c_min["generation"] is None
    assert c_min["role"] == ""
    assert c_min["tier"] == "support"
    assert c_min["core_json"] == {}
    assert c_min["last_seen_chapter_number"] is None
    assert c_min["regional_voice"] == "standard"
    assert c_min["notes"] == ""
    assert c_min["deleted"] == 0

    # Đầy đủ trường với thời đại hiện đại để chọn giọng Nam
    update_setting_profile(
        conn,
        book["id"],
        {"temporal_era": "contemporary_modern"},
    )

    # Dùng chuỗi NFD và khoảng trắng đầu cuối (không gửi role; regional_voice chỉ nhận standard)
    name_nfd = unicodedata.normalize("NFD", "  Trần Thị B  ")
    alias_1_nfd = unicodedata.normalize("NFD", "  Bé B  ")
    alias_2_nfd = unicodedata.normalize("NFD", "  Bé Hai  ")
    id_nfd = unicodedata.normalize("NFD", "  Hiền lành, chăm chỉ  ")
    kv_nfd = unicodedata.normalize("NFD", "  Giọng nhỏ nhẹ  ")
    inner_nfd = unicodedata.normalize("NFD", "  Tìm lại gia đình  ")
    notes_nfd = unicodedata.normalize("NFD", "  Ghi chú chi tiết  ")

    c_full = create_character(
        conn,
        book["id"],
        {
            "name": name_nfd,
            "aliases": [alias_1_nfd, alias_2_nfd],
            "gender": "female",
            "age": 25,
            "generation": "young_adult",
            "tier": "support",
            "core_json": {
                "identity": id_nfd,
                "knowledge_voice": kv_nfd,
                "inner_nature": inner_nfd,
            },
            "regional_voice": "standard",
            "notes": notes_nfd,
        },
    )

    assert c_full["name"] == unicodedata.normalize("NFC", "Trần Thị B")
    assert c_full["aliases"] == [
        unicodedata.normalize("NFC", "Bé B"),
        unicodedata.normalize("NFC", "Bé Hai"),
    ]
    assert c_full["gender"] == "female"
    assert c_full["age"] == 25
    assert c_full["generation"] == "young_adult"
    assert c_full["role"] == ""
    assert c_full["tier"] == "support"
    assert c_full["core_json"] == {
        "identity": unicodedata.normalize("NFC", "Hiền lành, chăm chỉ"),
        "knowledge_voice": unicodedata.normalize("NFC", "Giọng nhỏ nhẹ"),
        "inner_nature": unicodedata.normalize("NFC", "Tìm lại gia đình"),
    }
    assert c_full["regional_voice"] == "standard"
    assert c_full["notes"] == unicodedata.normalize("NFC", "Ghi chú chi tiết")
    assert c_full["deleted"] == 0

    reloaded = list_characters(conn, book["id"])
    assert len(reloaded) == 2
    assert reloaded[1]["name"] == unicodedata.normalize("NFC", "Trần Thị B")
    conn.close()


def test_character_validation_error_messages(tmp_path: Path):
    """Mọi thông báo lỗi dữ liệu đều đúng từng chữ theo quy định."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách kiểm tra lỗi")
    b_id = book["id"]

    # Không phải dict
    with pytest.raises(ValueError, match=r"^Dữ liệu nhân vật không hợp lệ\.$"):
        create_character(conn, b_id, "không phải dict")  # type: ignore

    # Khóa lạ
    for bad_key in ("id", "book_id", "deleted", "extra_field"):
        with pytest.raises(
            ValueError,
            match=rf"^Trường không hợp lệ trong nhân vật: '{bad_key}'\.$",
        ):
            create_character(conn, b_id, {"name": "Linh", bad_key: 1})

    c_for_update = create_character(conn, b_id, {"name": "Nhân vật thử sửa"})
    with pytest.raises(
        ValueError,
        match=r"^Trường không hợp lệ trong nhân vật: 'deleted'\.$",
    ):
        update_character(conn, c_for_update["id"], {"deleted": 0})

    # Tên nhân vật không được để trống (thiếu, không phải chuỗi, rỗng sau cắt)
    with pytest.raises(ValueError, match=r"^Tên nhân vật không được để trống\.$"):
        create_character(conn, b_id, {})
    with pytest.raises(ValueError, match=r"^Tên nhân vật không được để trống\.$"):
        create_character(conn, b_id, {"name": 123})
    with pytest.raises(ValueError, match=r"^Tên nhân vật không được để trống\.$"):
        create_character(conn, b_id, {"name": ""})
    with pytest.raises(ValueError, match=r"^Tên nhân vật không được để trống\.$"):
        create_character(conn, b_id, {"name": "   "})

    # Tên nhân vật tối đa 100 ký tự
    with pytest.raises(ValueError, match=r"^Tên nhân vật tối đa 100 ký tự\.$"):
        create_character(conn, b_id, {"name": "a" * 101})

    # Tên gọi khác không hợp lệ
    with pytest.raises(ValueError, match=r"^Tên gọi khác không hợp lệ\.$"):
        create_character(conn, b_id, {"name": "Linh", "aliases": "Linh"})
    with pytest.raises(ValueError, match=r"^Tên gọi khác không hợp lệ\.$"):
        create_character(conn, b_id, {"name": "Linh", "aliases": [123]})
    with pytest.raises(ValueError, match=r"^Tên gọi khác không hợp lệ\.$"):
        create_character(conn, b_id, {"name": "Linh", "aliases": [""]})
    with pytest.raises(ValueError, match=r"^Tên gọi khác không hợp lệ\.$"):
        create_character(conn, b_id, {"name": "Linh", "aliases": ["   "]})

    # Tối đa 20 tên gọi khác
    with pytest.raises(ValueError, match=r"^Tối đa 20 tên gọi khác\.$"):
        create_character(
            conn,
            b_id,
            {"name": "Linh", "aliases": [f"Alias_{i}" for i in range(21)]},
        )

    # Mỗi tên gọi khác tối đa 100 ký tự
    with pytest.raises(ValueError, match=r"^Mỗi tên gọi khác tối đa 100 ký tự\.$"):
        create_character(conn, b_id, {"name": "Linh", "aliases": ["b" * 101]})

    # Tên gọi khác bị trùng nhau hoặc trùng tên (kể cả khác hoa thường)
    with pytest.raises(ValueError, match=r"^Tên gọi khác bị trùng: 'linh'\.$"):
        create_character(conn, b_id, {"name": "Linh", "aliases": ["linh"]})
    with pytest.raises(ValueError, match=r"^Tên gọi khác bị trùng: 'bé linh'\.$"):
        create_character(
            conn,
            b_id,
            {"name": "Linh", "aliases": ["Bé Linh", "bé linh"]},
        )

    # Giới tính không hợp lệ
    with pytest.raises(ValueError, match=r"^Giới tính không hợp lệ: 'unknown'\.$"):
        create_character(conn, b_id, {"name": "Linh", "gender": "unknown"})

    # Tuổi không hợp lệ (bool không tính là số, số âm, chuỗi số, > 10000)
    with pytest.raises(ValueError, match=r"^Tuổi không hợp lệ: 'True'\.$"):
        create_character(conn, b_id, {"name": "Linh", "age": True})
    with pytest.raises(ValueError, match=r"^Tuổi không hợp lệ: 'False'\.$"):
        create_character(conn, b_id, {"name": "Linh", "age": False})
    with pytest.raises(ValueError, match=r"^Tuổi không hợp lệ: '-1'\.$"):
        create_character(conn, b_id, {"name": "Linh", "age": -1})
    with pytest.raises(ValueError, match=r"^Tuổi không hợp lệ: '20'\.$"):
        create_character(conn, b_id, {"name": "Linh", "age": "20"})
    with pytest.raises(ValueError, match=r"^Tuổi không hợp lệ: '10001'\.$"):
        create_character(conn, b_id, {"name": "Linh", "age": 10001})

    # Thế hệ không hợp lệ
    with pytest.raises(ValueError, match=r"^Thế hệ không hợp lệ: 'ancient'\.$"):
        create_character(conn, b_id, {"name": "Linh", "generation": "ancient"})

    # Giá trị regional_voice không hợp lệ (kể cả None, northern, southern, central)
    with pytest.raises(ValueError, match=r"^Giá trị regional_voice không hợp lệ: 'None'\.$"):
        create_character(conn, b_id, {"name": "Linh", "regional_voice": None})
    with pytest.raises(ValueError, match=r"^Giá trị regional_voice không hợp lệ: 'northern'\.$"):
        create_character(conn, b_id, {"name": "Linh", "regional_voice": "northern"})
    with pytest.raises(ValueError, match=r"^Trường không hợp lệ trong nhân vật: 'role'\.$"):
        create_character(conn, b_id, {"name": "Linh", "role": "Vai phụ"})

    # Chuỗi tự do sai kiểu hoặc quá dài
    free_specs = [
        ("notes", "Ghi chú", 5000),
    ]
    for key, label, max_len in free_specs:
        with pytest.raises(ValueError, match=rf"^{label} tối đa {max_len} ký tự\.$"):
            create_character(conn, b_id, {"name": "Linh", key: 12345})
        with pytest.raises(ValueError, match=rf"^{label} tối đa {max_len} ký tự\.$"):
            create_character(conn, b_id, {"name": "Linh", key: "x" * (max_len + 1)})

    conn.close()


def test_character_regional_voice_temporal_era_lock(tmp_path: Path):
    """Chỉ cho phép regional_voice='standard' bất kể thời đại sách."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách thử regional_voice")
    b_id = book["id"]

    # 1. Chưa có hồ sơ + southern -> lỗi
    with pytest.raises(
        ValueError,
        match=r"^Giá trị regional_voice không hợp lệ: 'southern'\.$",
    ):
        create_character(conn, b_id, {"name": "Nam", "regional_voice": "southern"})

    # 2. Hồ sơ pre_modern + central -> lỗi
    update_setting_profile(conn, b_id, {"temporal_era": "pre_modern"})
    with pytest.raises(
        ValueError,
        match=r"^Giá trị regional_voice không hợp lệ: 'central'\.$",
    ):
        create_character(conn, b_id, {"name": "Nam", "regional_voice": "central"})

    # 3. Hồ sơ contemporary_modern + southern -> vẫn bị từ chối; chỉ nhận 'standard'
    update_setting_profile(conn, b_id, {"temporal_era": "contemporary_modern"})
    with pytest.raises(
        ValueError,
        match=r"^Giá trị regional_voice không hợp lệ: 'southern'\.$",
    ):
        create_character(conn, b_id, {"name": "Nam", "regional_voice": "southern"})

    c = create_character(conn, b_id, {"name": "Nam", "regional_voice": "standard"})
    assert c["regional_voice"] == "standard"

    # 4. Sửa sang central -> lỗi; sửa notes hoặc giữ standard -> được
    with pytest.raises(
        ValueError,
        match=r"^Giá trị regional_voice không hợp lệ: 'central'\.$",
    ):
        update_character(conn, c["id"], {"regional_voice": "central"})

    c_std = update_character(conn, c["id"], {"regional_voice": "standard", "notes": "Ghi chú mới"})
    assert c_std["regional_voice"] == "standard"
    assert c_std["notes"] == "Ghi chú mới"

    conn.close()


def test_character_duplicate_name_rules(tmp_path: Path):
    """Trùng tên: không phân biệt hoa thường/khoảng trắng; thùng rác; lấy lại."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách kiểm tra trùng tên")
    b_id = book["id"]

    # Tạo người mới cùng tên vẫn được, giữ nguyên luật khi đổi tên và lấy lại.
    c1 = create_character(conn, b_id, {"name": "Linh"})
    other = create_character(conn, b_id, {"name": "  linh  "})
    assert other["id"] != c1["id"] and other["name"] == "linh"
    delete_character(conn, other["id"])

    # Xóa "Linh" rồi tạo "Linh" mới -> được
    delete_character(conn, c1["id"])
    c2 = create_character(conn, b_id, {"name": "Linh"})
    assert c2["id"] != c1["id"]

    # Lấy lại "Linh" cũ -> lỗi trùng tên
    with pytest.raises(ValueError, match=r"^Đã có nhân vật tên 'Linh' trong sách này\.$"):
        undelete_character(conn, c1["id"])

    # Đổi tên nhân vật thành chính tên nó -> được
    c2_same = update_character(conn, c2["id"], {"name": "Linh"})
    assert c2_same["name"] == "Linh"

    # Sửa tên trùng nhân vật khác chưa xóa -> lỗi
    c3 = create_character(conn, b_id, {"name": "Mai"})
    with pytest.raises(ValueError, match=r"^Đã có nhân vật tên 'linh' trong sách này\.$"):
        update_character(conn, c3["id"], {"name": "  linh  "})

    conn.close()


def test_character_partial_update(tmp_path: Path):
    """Sửa từng phần: chỉ gửi khóa cần sửa; dict rỗng; sửa nhân vật ở thùng rác."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách thử cập nhật")
    c = create_character(
        conn,
        book["id"],
        {"name": "Hoàng", "notes": "Tiêu sư", "core_json": {"inner_nature": "Kiếm tiền"}},
    )

    # Chỉ gửi core_json -> các trường khác giữ nguyên
    u1 = update_character(conn, c["id"], {"core_json": {"inner_nature": "Bảo vệ gia đình"}})
    assert u1["core_json"] == {"inner_nature": "Bảo vệ gia đình"}
    assert u1["name"] == "Hoàng"
    assert u1["notes"] == "Tiêu sư"

    # Dict rỗng -> không đổi
    u2 = update_character(conn, c["id"], {})
    assert u2 == u1

    # Đưa vào thùng rác rồi vẫn sửa được
    delete_character(conn, c["id"])
    u3 = update_character(conn, c["id"], {"notes": "Ghi chú khi đang ở thùng rác"})
    assert u3["notes"] == "Ghi chú khi đang ở thùng rác"
    assert u3["deleted"] == 1

    conn.close()


def test_character_trash_lifecycle(tmp_path: Path):
    """Vòng đời thùng rác: xóa mềm, danh sách include_deleted, lấy lại, xóa hẳn."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách thử thùng rác")
    b_id = book["id"]

    c1 = create_character(conn, b_id, {"name": "Nhân vật 1"})
    c2 = create_character(conn, b_id, {"name": "Nhân vật 2"})

    # Xóa c1 -> mất khỏi danh sách mặc định, có trong include_deleted=True (c2 trước c1)
    delete_character(conn, c1["id"])
    active_list = list_characters(conn, b_id)
    assert len(active_list) == 1
    assert active_list[0]["id"] == c2["id"]

    all_list = list_characters(conn, b_id, include_deleted=True)
    assert len(all_list) == 2
    assert all_list[0]["id"] == c2["id"] and all_list[0]["deleted"] == 0
    assert all_list[1]["id"] == c1["id"] and all_list[1]["deleted"] == 1

    # Xóa lần 2 không lỗi
    del2 = delete_character(conn, c1["id"])
    assert del2["deleted"] == 1

    # Lấy lại c1 -> deleted == 0
    undel = undelete_character(conn, c1["id"])
    assert undel["deleted"] == 0
    assert len(list_characters(conn, b_id)) == 2

    # Lấy lại lần 2 không lỗi
    undel2 = undelete_character(conn, c1["id"])
    assert undel2["deleted"] == 0

    # Xóa hẳn nhân vật chưa xóa -> lỗi
    with pytest.raises(
        ValueError,
        match=r"^Chỉ xóa hẳn được nhân vật đang ở thùng rác\.$",
    ):
        purge_character(conn, c1["id"])

    # Xóa mềm rồi xóa hẳn -> mất hẳn
    delete_character(conn, c1["id"])
    purge_character(conn, c1["id"])
    assert len(list_characters(conn, b_id, include_deleted=True)) == 1

    conn.close()


def test_character_lookup_errors(tmp_path: Path):
    """LookupError ở cả 6 hàm khi book_id hoặc character_id không tồn tại."""
    conn = open_database(tmp_path / "novelapp.db")

    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        list_characters(conn, 9999)

    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        create_character(conn, 9999, {"name": "Linh"})

    with pytest.raises(LookupError, match=r"^Không tìm thấy nhân vật có id=9999\.$"):
        update_character(conn, 9999, {"name": "Linh"})

    with pytest.raises(LookupError, match=r"^Không tìm thấy nhân vật có id=9999\.$"):
        delete_character(conn, 9999)

    with pytest.raises(LookupError, match=r"^Không tìm thấy nhân vật có id=9999\.$"):
        undelete_character(conn, 9999)

    with pytest.raises(LookupError, match=r"^Không tìm thấy nhân vật có id=9999\.$"):
        purge_character(conn, 9999)

    conn.close()


def test_character_book_in_trash_can_manage_characters(tmp_path: Path):
    """Sách đang ở thùng rác vẫn thêm/sửa nhân vật được."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách chuẩn bị vào thùng rác")
    b_id = book["id"]

    delete_book(conn, b_id)
    c = create_character(conn, b_id, {"name": "Nhân vật trong sách đã xóa mềm"})
    assert c["name"] == "Nhân vật trong sách đã xóa mềm"

    updated = update_character(conn, c["id"], {"notes": "Vai phụ"})
    assert updated["notes"] == "Vai phụ"

    conn.close()


def test_character_purge_book_removes_all_characters(tmp_path: Path):
    """Xóa hẳn sách có 2 nhân vật (1 chưa xóa, 1 ở thùng rác) -> dọn sạch bảng character."""
    conn = open_database(tmp_path / "novelapp.db")
    b1 = create_book(conn, "Sách sẽ xóa hẳn")
    b2 = create_book(conn, "Sách giữ lại")

    c1_active = create_character(conn, b1["id"], {"name": "NV 1 active"})
    c1_trash = create_character(conn, b1["id"], {"name": "NV 1 trash"})
    delete_character(conn, c1_trash["id"])

    c2_keep = create_character(conn, b2["id"], {"name": "NV 2 giữ"})

    delete_book(conn, b1["id"])
    purge_book(conn, b1["id"])

    assert (
        conn.execute(
            "SELECT COUNT(*) FROM character WHERE book_id = ?",
            (b1["id"],),
        ).fetchone()[0]
        == 0
    )
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM character WHERE book_id = ?",
            (b2["id"],),
        ).fetchone()[0]
        == 1
    )
    conn.close()


def test_foreshadow_constants_and_crud_nfc(tmp_path: Path):
    """Phục bút: hằng VALID_FORESHADOW_STATUSES, tạo tối thiểu/đủ khóa, NFC, sửa từng phần, sách thùng rác."""
    assert isinstance(VALID_FORESHADOW_STATUSES, frozenset)
    assert VALID_FORESHADOW_STATUSES == frozenset(
        {"open", "partially", "resolved", "dropped"}
    )

    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách thử phục bút")
    b_id = book["id"]

    # Tạo chỉ khóa bắt buộc
    f_min = create_foreshadow(conn, b_id, {"content": "Chiếc chìa khóa đồng dưới giếng."})
    assert set(f_min.keys()) == {
        "id",
        "book_id",
        "content",
        "status",
        "planted_chapter_number",
        "resolved_chapter_number",
        "kind",
        "label",
        "weight",
        "holder_character_id",
        "payoff_plan",
        "key_terms",
        "earliest_chapter_number",
        "after_plot_unit_id",
        "due_by_chapter_number",
        "remind_every",
        "long_running",
        "nurture_min_plants",
        "nurture_min_chapters",
        "story_fact_id",
        "source",
        "deleted",
    }
    assert f_min["book_id"] == b_id
    assert f_min["content"] == "Chiếc chìa khóa đồng dưới giếng."
    assert f_min["status"] == "open"
    assert f_min["planted_chapter_number"] is None
    assert f_min["resolved_chapter_number"] is None
    assert f_min["long_running"] == 0
    assert f_min["deleted"] == 0

    # Tạo đủ khóa với NFD + khoảng trắng và long_running=True
    nfd_content = unicodedata.normalize("NFD", "  Vết sẹo hình trăng khuyết trên vai phải.  ")
    f_full = create_foreshadow(
        conn,
        b_id,
        {
            "content": nfd_content,
            "status": "partially",
            "planted_chapter_number": 2,
            "resolved_chapter_number": 5,
            "long_running": True,
        },
    )
    assert f_full["content"] == unicodedata.normalize(
        "NFC", "Vết sẹo hình trăng khuyết trên vai phải."
    )
    assert f_full["status"] == "partially"
    assert f_full["planted_chapter_number"] == 2
    assert f_full["resolved_chapter_number"] == 5
    assert f_full["long_running"] == 1
    assert isinstance(f_full["long_running"], int)

    # Sửa từng phần & dict rỗng không đổi
    u1 = update_foreshadow(
        conn,
        f_full["id"],
        {"status": "resolved", "long_running": False},
    )
    assert u1["status"] == "resolved"
    assert u1["long_running"] == 0
    assert u1["planted_chapter_number"] == 2
    assert u1["resolved_chapter_number"] == 5
    assert update_foreshadow(conn, f_full["id"], {}) == u1

    # Mục ở thùng rác vẫn sửa được nội dung; sách ở thùng rác vẫn ghi được
    delete_foreshadow(conn, f_min["id"])
    u_trash = update_foreshadow(conn, f_min["id"], {"content": "Chìa khóa đồng đã sửa"})
    assert u_trash["content"] == "Chìa khóa đồng đã sửa"
    assert u_trash["deleted"] == 1

    # Danh sách mặc định và include_deleted
    active_items = list_foreshadows(conn, b_id)
    assert [x["id"] for x in active_items] == [f_full["id"]]
    all_items = list_foreshadows(conn, b_id, include_deleted=True)
    assert [x["id"] for x in all_items] == [f_full["id"], f_min["id"]]

    delete_book(conn, b_id)
    f_in_trashed_book = create_foreshadow(conn, b_id, {"content": "Phục bút khi sách đã xóa"})
    assert f_in_trashed_book["content"] == "Phục bút khi sách đã xóa"
    conn.close()


def test_foreshadow_trash_and_lookup_errors(tmp_path: Path):
    """Phục bút: xóa mềm, lấy lại, xóa hẳn và LookupError ở cả 6 hàm."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách vòng đời phục bút")
    b_id = book["id"]

    f1 = create_foreshadow(conn, b_id, {"content": "Phục bút 1"})

    # Xóa hẳn khi chưa ở thùng rác -> lỗi
    with pytest.raises(
        ValueError,
        match=r"^Chỉ xóa hẳn được phục bút đang ở thùng rác\.$",
    ):
        purge_foreshadow(conn, f1["id"])

    # Xóa mềm 2 lần, lấy lại 2 lần, xóa lại rồi xóa hẳn
    assert delete_foreshadow(conn, f1["id"])["deleted"] == 1
    assert delete_foreshadow(conn, f1["id"])["deleted"] == 1
    assert undelete_foreshadow(conn, f1["id"])["deleted"] == 0
    assert undelete_foreshadow(conn, f1["id"])["deleted"] == 0

    delete_foreshadow(conn, f1["id"])
    purge_foreshadow(conn, f1["id"])
    assert list_foreshadows(conn, b_id, include_deleted=True) == []

    # LookupError cả 6 hàm
    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        list_foreshadows(conn, 9999)
    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        create_foreshadow(conn, 9999, {"content": "Thử"})
    with pytest.raises(LookupError, match=r"^Không tìm thấy phục bút có id=9999\.$"):
        update_foreshadow(conn, 9999, {"content": "Thử"})
    with pytest.raises(LookupError, match=r"^Không tìm thấy phục bút có id=9999\.$"):
        delete_foreshadow(conn, 9999)
    with pytest.raises(LookupError, match=r"^Không tìm thấy phục bút có id=9999\.$"):
        undelete_foreshadow(conn, 9999)
    with pytest.raises(LookupError, match=r"^Không tìm thấy phục bút có id=9999\.$"):
        purge_foreshadow(conn, 9999)
    conn.close()


def test_foreshadow_validation_error_messages(tmp_path: Path):
    """Phục bút: kiểm tra từng dòng thông báo lỗi dữ liệu đúng từng chữ."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách lỗi phục bút")["id"]

    with pytest.raises(ValueError, match=r"^Dữ liệu phục bút không hợp lệ\.$"):
        create_foreshadow(conn, b_id, "không phải dict")  # type: ignore

    f_existing = create_foreshadow(
        conn,
        b_id,
        {"content": "Gốc", "planted_chapter_number": 3, "resolved_chapter_number": 6},
    )
    with pytest.raises(ValueError, match=r"^Dữ liệu phục bút không hợp lệ\.$"):
        update_foreshadow(conn, f_existing["id"], ["list"])  # type: ignore

    for bad_key in ("id", "book_id", "deleted", "extra"):
        with pytest.raises(
            ValueError,
            match=rf"^Trường không hợp lệ trong phục bút: '{bad_key}'\.$",
        ):
            create_foreshadow(conn, b_id, {"content": "Thử", bad_key: 1})
        with pytest.raises(
            ValueError,
            match=rf"^Trường không hợp lệ trong phục bút: '{bad_key}'\.$",
        ):
            update_foreshadow(conn, f_existing["id"], {bad_key: 1})

    # content rỗng / thiếu / sai kiểu / > 2000
    for bad_payload in ({}, {"content": None}, {"content": 123}, {"content": "   "}):
        with pytest.raises(
            ValueError,
            match=r"^Nội dung phục bút không được để trống\.$",
        ):
            create_foreshadow(conn, b_id, bad_payload)
    with pytest.raises(
        ValueError,
        match=r"^Nội dung phục bút tối đa 2000 ký tự\.$",
    ):
        create_foreshadow(conn, b_id, {"content": "a" * 2001})

    # status sai
    for bad_status in ("active", None, 123):
        with pytest.raises(
            ValueError,
            match=rf"^Trạng thái không hợp lệ: '{bad_status}'\.$",
        ):
            create_foreshadow(conn, b_id, {"content": "Thử", "status": bad_status})

    # planted_chapter_number và resolved_chapter_number sai
    for bad_chap in (0, -2, True, False, "3"):
        with pytest.raises(
            ValueError,
            match=rf"^Chương gieo không hợp lệ: '{bad_chap}'\.$",
        ):
            create_foreshadow(
                conn,
                b_id,
                {"content": "Thử", "planted_chapter_number": bad_chap},
            )
        with pytest.raises(
            ValueError,
            match=rf"^Chương giải không hợp lệ: '{bad_chap}'\.$",
        ):
            create_foreshadow(
                conn,
                b_id,
                {"content": "Thử", "resolved_chapter_number": bad_chap},
            )

    # chương giải < chương gieo (khi tạo, khi sửa chương giải, khi sửa chương gieo)
    with pytest.raises(
        ValueError,
        match=r"^Chương giải phải từ chương gieo trở về sau\.$",
    ):
        create_foreshadow(
            conn,
            b_id,
            {
                "content": "Thử",
                "planted_chapter_number": 5,
                "resolved_chapter_number": 4,
            },
        )
    with pytest.raises(
        ValueError,
        match=r"^Chương giải phải từ chương gieo trở về sau\.$",
    ):
        update_foreshadow(conn, f_existing["id"], {"resolved_chapter_number": 2})
    with pytest.raises(
        ValueError,
        match=r"^Chương giải phải từ chương gieo trở về sau\.$",
    ):
        update_foreshadow(conn, f_existing["id"], {"planted_chapter_number": 7})

    # use_in_next_chapter bị từ chối là khóa lạ; long_running sai báo đúng chữ
    with pytest.raises(
        ValueError,
        match=r"^Trường không hợp lệ trong phục bút: 'use_in_next_chapter'\.$",
    ):
        create_foreshadow(conn, b_id, {"content": "Thử", "use_in_next_chapter": True})
    for bad_flag in (2, -1, "1", None):
        with pytest.raises(
            ValueError,
            match=r"^Cờ chạy qua nhiều hồi phải là true hoặc false\.$",
        ):
            create_foreshadow(
                conn,
                b_id,
                {"content": "Thử", "long_running": bad_flag},
            )
    conn.close()


def test_lore_entry_crud_nfc_and_casefold_sorting(tmp_path: Path):
    """Sổ thiết lập: tạo tối thiểu/đủ khóa, NFC, sửa từng phần, sách thùng rác và xếp theo title.casefold()."""
    conn = open_database(tmp_path / "novelapp.db")
    book = create_book(conn, "Sách sổ thiết lập")
    b_id = book["id"]

    # Tạo tối thiểu
    e_min = create_lore_entry(conn, b_id, {"title": "Nam thành"})
    assert set(e_min.keys()) == {
        "id",
        "book_id",
        "parent_id",
        "title",
        "content",
        "always_include",
        "author_only",
        "deleted",
        "deleted_with_parent",
    }
    assert e_min == {
        "id": e_min["id"],
        "book_id": b_id,
        "parent_id": None,
        "title": "Nam thành",
        "content": "",
        "always_include": 0,
        "author_only": 0,
        "deleted": 0,
        "deleted_with_parent": 0,
    }

    # Tạo đủ khóa với NFD + khoảng trắng
    e_full = create_lore_entry(
        conn,
        b_id,
        {
            "parent_id": e_min["id"],
            "title": unicodedata.normalize("NFD", "  bắc môn quan  "),
            "content": unicodedata.normalize("NFD", "  Cửa ải phía bắc kinh thành.  "),
            "always_include": True,
        },
    )
    assert e_full["parent_id"] == e_min["id"]
    assert e_full["title"] == unicodedata.normalize("NFC", "bắc môn quan")
    assert e_full["content"] == unicodedata.normalize(
        "NFC", "Cửa ải phía bắc kinh thành."
    )
    assert e_full["always_include"] == 1

    # Thêm các mục để kiểm thứ tự casefold ("bắc" trước "Bắc" theo id nếu cùng casefold, "Nam" trước "Đông" theo mã Unicode casefold)
    e_bac_upper = create_lore_entry(conn, b_id, {"title": "Bắc môn quan"})
    e_dong = create_lore_entry(conn, b_id, {"title": "Đông hải"})

    active_list = list_lore_entries(conn, b_id)
    assert [x["id"] for x in active_list] == [
        e_full["id"],
        e_bac_upper["id"],
        e_min["id"],
        e_dong["id"],
    ]

    # Sửa từng phần, dict rỗng, gửi cùng parent_id hiện tại
    u1 = update_lore_entry(
        conn,
        e_full["id"],
        {"content": "Đã sửa nội dung", "always_include": False},
    )
    assert u1["content"] == "Đã sửa nội dung"
    assert u1["always_include"] == 0
    assert update_lore_entry(conn, e_full["id"], {}) == u1
    assert (
        update_lore_entry(conn, e_full["id"], {"parent_id": e_min["id"]})
        == u1
    )

    # Xóa mềm e_dong -> vẫn sửa được nội dung; include_deleted xếp chưa xóa trước rồi đã xóa theo id
    delete_lore_entry(conn, e_dong["id"])
    u_trash = update_lore_entry(
        conn, e_dong["id"], {"content": "Nội dung sửa trong thùng rác"}
    )
    assert u_trash["content"] == "Nội dung sửa trong thùng rác"
    assert u_trash["deleted"] == 1

    all_list = list_lore_entries(conn, b_id, include_deleted=True)
    assert [x["id"] for x in all_list] == [
        e_full["id"],
        e_bac_upper["id"],
        e_min["id"],
        e_dong["id"],
    ]

    # Sách ở thùng rác vẫn ghi được
    delete_book(conn, b_id)
    e_trashed_book = create_lore_entry(conn, b_id, {"title": "Mục trong sách đã xóa"})
    assert e_trashed_book["title"] == "Mục trong sách đã xóa"
    conn.close()


def test_lore_entry_validation_and_lookup_errors(tmp_path: Path):
    """Sổ thiết lập: kiểm tra LookupError cả 6 hàm và thông báo lỗi dữ liệu."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách lỗi sổ thiết lập")["id"]

    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        list_lore_entries(conn, 9999)
    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        create_lore_entry(conn, 9999, {"title": "Thử"})
    with pytest.raises(
        LookupError, match=r"^Không tìm thấy mục sổ thiết lập có id=9999\.$"
    ):
        update_lore_entry(conn, 9999, {"title": "Thử"})
    with pytest.raises(
        LookupError, match=r"^Không tìm thấy mục sổ thiết lập có id=9999\.$"
    ):
        delete_lore_entry(conn, 9999)
    with pytest.raises(
        LookupError, match=r"^Không tìm thấy mục sổ thiết lập có id=9999\.$"
    ):
        undelete_lore_entry(conn, 9999)
    with pytest.raises(
        LookupError, match=r"^Không tìm thấy mục sổ thiết lập có id=9999\.$"
    ):
        purge_lore_entry(conn, 9999)

    e1 = create_lore_entry(conn, b_id, {"title": "Mục gốc"})

    with pytest.raises(ValueError, match=r"^Dữ liệu sổ thiết lập không hợp lệ\.$"):
        create_lore_entry(conn, b_id, "sai kiểu")  # type: ignore
    with pytest.raises(ValueError, match=r"^Dữ liệu sổ thiết lập không hợp lệ\.$"):
        update_lore_entry(conn, e1["id"], 123)  # type: ignore

    for bad_key in ("id", "book_id", "deleted", "deleted_with_parent", "position", "extra"):
        with pytest.raises(
            ValueError,
            match=rf"^Trường không hợp lệ trong sổ thiết lập: '{bad_key}'\.$",
        ):
            create_lore_entry(conn, b_id, {"title": "Thử", bad_key: 1})
        with pytest.raises(
            ValueError,
            match=rf"^Trường không hợp lệ trong sổ thiết lập: '{bad_key}'\.$",
        ):
            update_lore_entry(conn, e1["id"], {bad_key: 1})

    for bad_title in ({}, {"title": None}, {"title": 123}, {"title": "   "}):
        with pytest.raises(ValueError, match=r"^Tiêu đề không được để trống\.$"):
            create_lore_entry(conn, b_id, bad_title)
    with pytest.raises(ValueError, match=r"^Tiêu đề tối đa 200 ký tự\.$"):
        create_lore_entry(conn, b_id, {"title": "a" * 201})

    for bad_content in (None, 123, "a" * 10001):
        with pytest.raises(ValueError, match=r"^Nội dung tối đa 10000 ký tự\.$"):
            create_lore_entry(
                conn, b_id, {"title": "Thử", "content": bad_content}
            )

    for bad_flag in (2, -1, "1", None):
        with pytest.raises(
            ValueError,
            match=rf"^Luôn đưa vào AI không hợp lệ: '{bad_flag}'\.$",
        ):
            create_lore_entry(
                conn, b_id, {"title": "Thử", "always_include": bad_flag}
            )
    conn.close()


_TREE_OPS = {
    "lore_entry": (
        create_lore_entry,
        update_lore_entry,
        delete_lore_entry,
        undelete_lore_entry,
        purge_lore_entry,
        list_lore_entries,
    ),
    "plot_thread": (
        create_plot_thread,
        update_plot_thread,
        delete_plot_thread,
        undelete_plot_thread,
        purge_plot_thread,
        list_plot_threads,
    ),
}


@pytest.mark.parametrize("kind", ["lore_entry", "plot_thread"])
def test_lore_entry_tree_parent_validation_and_max_depth(tmp_path: Path, kind: str):
    """Luật cây (đặt cha, chống vòng lặp, giới hạn 5 tầng kể cả nhánh có con ở thùng rác)."""
    create_fn, update_fn, delete_fn, _, _, _ = _TREE_OPS[kind]
    conn = open_database(tmp_path / "novelapp.db")
    b1_id = create_book(conn, "Sách 1")["id"]
    b2_id = create_book(conn, "Sách 2")["id"]

    other_book_node = create_fn(conn, b2_id, {"title": "Mục sách khác"})
    trashed_node = create_fn(conn, b1_id, {"title": "Mục đã xóa"})
    delete_fn(conn, trashed_node["id"])

    # Cha sai kiểu, không có, khác sách, đã xóa
    for bad_parent in ("1", True, 9999, other_book_node["id"], trashed_node["id"]):
        with pytest.raises(
            ValueError,
            match=rf"^Mục cha không hợp lệ: '{bad_parent}'\.$",
        ):
            create_fn(conn, b1_id, {"title": "Mục mới", "parent_id": bad_parent})

    # Tạo đủ 5 tầng (n1 -> n2 -> n3 -> n4 -> n5)
    n1 = create_fn(conn, b1_id, {"title": "Tầng 1"})
    n2 = create_fn(conn, b1_id, {"title": "Tầng 2", "parent_id": n1["id"]})
    n3 = create_fn(conn, b1_id, {"title": "Tầng 3", "parent_id": n2["id"]})
    n4 = create_fn(conn, b1_id, {"title": "Tầng 4", "parent_id": n3["id"]})
    n5 = create_fn(conn, b1_id, {"title": "Tầng 5", "parent_id": n4["id"]})
    assert n5["parent_id"] == n4["id"]

    # Đổi parent_id của mục đang ở thùng rác -> lỗi
    with pytest.raises(
        ValueError,
        match=r"^Lấy lại mục này trước khi đổi mục cha\.$",
    ):
        update_fn(conn, trashed_node["id"], {"parent_id": n1["id"]})

    # Tạo tầng 6 bị chặn
    with pytest.raises(ValueError, match=r"^Cây tối đa 5 tầng\.$"):
        create_fn(conn, b1_id, {"title": "Tầng 6", "parent_id": n5["id"]})

    # Trỏ chính nó, trỏ con (1 tầng), trỏ cháu (vòng 2 tầng)
    for cycle_target in (n1["id"], n2["id"], n3["id"], n5["id"]):
        with pytest.raises(
            ValueError,
            match=r"^Không chọn được mục cha là chính mục này hoặc mục con của nó\.$",
        ):
            update_fn(conn, n1["id"], {"parent_id": cycle_target})

    # Nhánh cao 2 (branch_root -> branch_child) chuyển vào dưới mục ở tầng 4 (n4) bị chặn
    branch_root = create_fn(conn, b1_id, {"title": "Gốc nhánh cao 2"})
    branch_child = create_fn(
        conn, b1_id, {"title": "Con nhánh cao 2", "parent_id": branch_root["id"]}
    )
    with pytest.raises(ValueError, match=r"^Cây tối đa 5 tầng\.$"):
        update_fn(conn, branch_root["id"], {"parent_id": n4["id"]})

    # Con của nhánh đang ở thùng rác vẫn tính chiều cao (và vẫn bị bắt là con cháu nếu trỏ vào)
    delete_fn(conn, branch_child["id"])
    with pytest.raises(
        ValueError,
        match=r"^Không chọn được mục cha là chính mục này hoặc mục con của nó\.$",
    ):
        update_fn(conn, branch_root["id"], {"parent_id": branch_child["id"]})
    with pytest.raises(ValueError, match=r"^Cây tối đa 5 tầng\.$"):
        update_fn(conn, branch_root["id"], {"parent_id": n4["id"]})

    # Chuyển nhánh cao 2 vào dưới mục ở tầng 3 (n3) -> hợp lệ (3 + 2 = 5)
    moved = update_fn(conn, branch_root["id"], {"parent_id": n3["id"]})
    assert moved["parent_id"] == n3["id"]
    conn.close()


@pytest.mark.parametrize("kind", ["lore_entry", "plot_thread"])
def test_lore_entry_tree_delete_undelete_and_nested_trash(
    tmp_path: Path, kind: str
):
    """Luật cây: xóa cả nhánh, lấy lại nhánh, xóa lồng nhiều lớp và chặn lấy lại khi cha ở thùng rác."""
    create_fn, _, delete_fn, undelete_fn, _, list_fn = _TREE_OPS[kind]
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách xóa nhánh")["id"]

    # Gốc A có con B, C; B có con D
    node_a = create_fn(conn, b_id, {"title": "A"})
    node_b = create_fn(conn, b_id, {"title": "B", "parent_id": node_a["id"]})
    node_c = create_fn(conn, b_id, {"title": "C", "parent_id": node_a["id"]})
    node_d = create_fn(conn, b_id, {"title": "D", "parent_id": node_b["id"]})

    # 1. Xóa A: cả 4 vào thùng rác, A cờ 0, B/C/D cờ 1
    del_a = delete_fn(conn, node_a["id"])
    assert del_a["deleted"] == 1 and del_a["deleted_with_parent"] == 0
    assert list_fn(conn, b_id) == []

    by_id = {x["id"]: x for x in list_fn(conn, b_id, include_deleted=True)}
    assert by_id[node_a["id"]]["deleted"] == 1
    assert by_id[node_a["id"]]["deleted_with_parent"] == 0
    for cid in (node_b["id"], node_c["id"], node_d["id"]):
        assert by_id[cid]["deleted"] == 1
        assert by_id[cid]["deleted_with_parent"] == 1

    # Lấy lại C khi A đang ở thùng rác -> lỗi
    with pytest.raises(ValueError, match=r"^Lấy lại mục cha trước\.$"):
        undelete_fn(conn, node_c["id"])

    # Lấy lại A -> cả 4 về, cờ đều 0
    undel_a = undelete_fn(conn, node_a["id"])
    assert undel_a["deleted"] == 0 and undel_a["deleted_with_parent"] == 0
    by_id_after = {x["id"]: x for x in list_fn(conn, b_id, include_deleted=True)}
    for cid in (node_a["id"], node_b["id"], node_c["id"], node_d["id"]):
        assert by_id_after[cid]["deleted"] == 0
        assert by_id_after[cid]["deleted_with_parent"] == 0

    # 2. Xóa lồng: xóa riêng B (B cờ 0, D cờ 1), rồi xóa A (A cờ 0, C cờ 1; B, D giữ nguyên)
    delete_fn(conn, node_b["id"])
    by_id_b = {x["id"]: x for x in list_fn(conn, b_id, include_deleted=True)}
    assert by_id_b[node_b["id"]]["deleted"] == 1
    assert by_id_b[node_b["id"]]["deleted_with_parent"] == 0
    assert by_id_b[node_d["id"]]["deleted"] == 1
    assert by_id_b[node_d["id"]]["deleted_with_parent"] == 1

    delete_fn(conn, node_a["id"])
    by_id_nested = {x["id"]: x for x in list_fn(conn, b_id, include_deleted=True)}
    assert by_id_nested[node_a["id"]]["deleted_with_parent"] == 0
    assert by_id_nested[node_c["id"]]["deleted_with_parent"] == 1
    assert by_id_nested[node_b["id"]]["deleted_with_parent"] == 0
    assert by_id_nested[node_d["id"]]["deleted_with_parent"] == 1

    # Lấy lại A -> A và C về; B và D vẫn ở thùng rác
    undelete_fn(conn, node_a["id"])
    active_ids = {x["id"] for x in list_fn(conn, b_id)}
    assert active_ids == {node_a["id"], node_c["id"]}
    by_id_partial = {x["id"]: x for x in list_fn(conn, b_id, include_deleted=True)}
    assert by_id_partial[node_b["id"]]["deleted"] == 1
    assert by_id_partial[node_b["id"]]["deleted_with_parent"] == 0
    assert by_id_partial[node_d["id"]]["deleted"] == 1
    assert by_id_partial[node_d["id"]]["deleted_with_parent"] == 1

    # Lấy lại B -> B và D cùng về
    undelete_fn(conn, node_b["id"])
    assert {x["id"] for x in list_fn(conn, b_id)} == {
        node_a["id"],
        node_b["id"],
        node_c["id"],
        node_d["id"],
    }
    conn.close()


@pytest.mark.parametrize("kind", ["lore_entry", "plot_thread"])
def test_lore_entry_tree_purge_branch(tmp_path: Path, kind: str):
    """Luật cây: xóa hẳn mục chưa xóa -> lỗi; xóa hẳn mục con cờ 1 hoặc gốc A xóa sạch cả nhánh."""
    create_fn, _, delete_fn, _, purge_fn, list_fn = _TREE_OPS[kind]
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách xóa hẳn nhánh")["id"]

    node_a = create_fn(conn, b_id, {"title": "A"})
    node_b = create_fn(conn, b_id, {"title": "B", "parent_id": node_a["id"]})
    node_c = create_fn(conn, b_id, {"title": "C", "parent_id": node_a["id"]})
    node_d = create_fn(conn, b_id, {"title": "D", "parent_id": node_b["id"]})
    node_e = create_fn(conn, b_id, {"title": "E", "parent_id": node_c["id"]})

    with pytest.raises(
        ValueError,
        match=r"^Chỉ xóa hẳn được mục đang ở thùng rác\.$",
    ):
        purge_fn(conn, node_a["id"])

    # Xóa riêng B rồi xóa A -> C và E có deleted_with_parent=1
    delete_fn(conn, node_b["id"])
    delete_fn(conn, node_a["id"])

    # Xóa hẳn C (mục con đi cùng cha, cờ 1) -> mất C và E, còn A, B, D
    purge_fn(conn, node_c["id"])
    remaining_ids = {x["id"] for x in list_fn(conn, b_id, include_deleted=True)}
    assert remaining_ids == {node_a["id"], node_b["id"], node_d["id"]}

    # Xóa hẳn A -> mất cả A, B, D
    purge_fn(conn, node_a["id"])
    assert list_fn(conn, b_id, include_deleted=True) == []
    conn.close()


def test_plot_thread_constants_crud_and_nfc(tmp_path: Path):
    """Tuyến truyện: hằng VALID_PLOT_THREAD_STATUSES, tạo tối thiểu/đủ khóa, NFC, sửa từng phần, sách thùng rác."""
    assert isinstance(VALID_PLOT_THREAD_STATUSES, frozenset)
    assert VALID_PLOT_THREAD_STATUSES == frozenset(
        {"planned", "active", "done", "dropped"}
    )

    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách thử tuyến truyện")["id"]

    p_min = create_plot_thread(conn, b_id, {"title": "Quyển 1: Khởi đầu"})
    assert set(p_min.keys()) == {
        "id",
        "book_id",
        "parent_id",
        "title",
        "content",
        "status",
        "position",
        "deleted",
        "deleted_with_parent",
        "question",
        "level",
        "stakes",
        "opened_chapter_number",
        "closed_chapter_number",
        "last_progress_chapter_number",
        "source",
    }
    assert p_min == {
        "id": p_min["id"],
        "book_id": b_id,
        "parent_id": None,
        "title": "Quyển 1: Khởi đầu",
        "content": "",
        "status": "planned",
        "position": 1,
        "deleted": 0,
        "deleted_with_parent": 0,
        "question": "",
        "level": "sub",
        "stakes": "medium",
        "opened_chapter_number": None,
        "closed_chapter_number": None,
        "last_progress_chapter_number": None,
        "source": "author",
    }

    p_full = create_plot_thread(
        conn,
        b_id,
        {
            "parent_id": p_min["id"],
            "title": unicodedata.normalize("NFD", "  Hồi 1: Gặp gỡ  "),
            "content": unicodedata.normalize("NFD", "  Cuộc hội ngộ bên bến đò.  "),
            "status": "active",
        },
    )
    assert p_full["parent_id"] == p_min["id"]
    assert p_full["title"] == unicodedata.normalize("NFC", "Hồi 1: Gặp gỡ")
    assert p_full["content"] == unicodedata.normalize(
        "NFC", "Cuộc hội ngộ bên bến đò."
    )
    assert p_full["status"] == "active"
    assert p_full["position"] == 1

    # Sửa từng phần & dict rỗng không đổi
    u1 = update_plot_thread(
        conn,
        p_full["id"],
        {"status": "done", "content": "Đã hoàn thành hồi 1"},
    )
    assert u1["status"] == "done"
    assert u1["content"] == "Đã hoàn thành hồi 1"
    assert update_plot_thread(conn, p_full["id"], {}) == u1
    assert (
        update_plot_thread(conn, p_full["id"], {"parent_id": p_min["id"]})
        == u1
    )

    # Mục ở thùng rác vẫn sửa được nội dung/tiêu đề/status; sách ở thùng rác vẫn ghi được
    delete_plot_thread(conn, p_full["id"])
    u_trash = update_plot_thread(
        conn,
        p_full["id"],
        {"title": "Hồi 1 (nháp)", "status": "dropped"},
    )
    assert u_trash["title"] == "Hồi 1 (nháp)"
    assert u_trash["status"] == "dropped"
    assert u_trash["deleted"] == 1

    delete_book(conn, b_id)
    p_in_trashed_book = create_plot_thread(
        conn, b_id, {"title": "Quyển 2 khi sách ở thùng rác"}
    )
    assert p_in_trashed_book["position"] == 2
    conn.close()


def test_plot_thread_ordering_and_reparenting(tmp_path: Path):
    """Tuyến truyện: thứ tự tạo 1..3, đổi vị trí, chuyển cha, xóa/lấy lại và giữ liền 1..k trong mọi nhánh."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách thứ tự tuyến truyện")["id"]

    # 3 mục gốc -> 1, 2, 3
    r1 = create_plot_thread(conn, b_id, {"title": "Gốc 1"})
    r2 = create_plot_thread(conn, b_id, {"title": "Gốc 2"})
    r3 = create_plot_thread(conn, b_id, {"title": "Gốc 3"})
    assert [r1["position"], r2["position"], r3["position"]] == [1, 2, 3]

    # Chuyển 3 lên 1 -> r3 (1), r1 (2), r2 (3)
    update_plot_thread(conn, r3["id"], {"position": 1})
    roots_1 = [x for x in list_plot_threads(conn, b_id) if x["parent_id"] is None]
    assert [(x["id"], x["position"]) for x in roots_1] == [
        (r3["id"], 1),
        (r1["id"], 2),
        (r2["id"], 3),
    ]

    # Chuyển mục đầu (r3) xuống vị trí 2 (kèm gửi parent_id bằng đúng cha hiện tại) -> r1 (1), r3 (2), r2 (3)
    update_plot_thread(conn, r3["id"], {"parent_id": None, "position": 2})
    roots_2 = [x for x in list_plot_threads(conn, b_id) if x["parent_id"] is None]
    assert [(x["id"], x["position"]) for x in roots_2] == [
        (r1["id"], 1),
        (r3["id"], 2),
        (r2["id"], 3),
    ]

    # Tạo 3 con dưới r1: c1 (1), c2 (2), c3 (3) và 1 con dưới r2: d1 (1)
    c1 = create_plot_thread(conn, b_id, {"title": "Con 1", "parent_id": r1["id"]})
    c2 = create_plot_thread(conn, b_id, {"title": "Con 2", "parent_id": r1["id"]})
    c3 = create_plot_thread(conn, b_id, {"title": "Con 3", "parent_id": r1["id"]})
    d1 = create_plot_thread(conn, b_id, {"title": "Con của r2", "parent_id": r2["id"]})
    assert [c1["position"], c2["position"], c3["position"]] == [1, 2, 3]
    assert d1["position"] == 1

    # Chuyển c2 sang dưới r2 -> c2 về cuối r2 (position 2), con của r1 dồn còn c1 (1), c3 (2)
    moved_c2 = update_plot_thread(conn, c2["id"], {"parent_id": r2["id"]})
    assert moved_c2["parent_id"] == r2["id"]
    assert moved_c2["position"] == 2
    r1_children = [
        x for x in list_plot_threads(conn, b_id) if x["parent_id"] == r1["id"]
    ]
    assert [(x["id"], x["position"]) for x in r1_children] == [
        (c1["id"], 1),
        (c3["id"], 2),
    ]
    r2_children = [
        x for x in list_plot_threads(conn, b_id) if x["parent_id"] == r2["id"]
    ]
    assert [(x["id"], x["position"]) for x in r2_children] == [
        (d1["id"], 1),
        (c2["id"], 2),
    ]

    # Thêm c4 dưới r1 -> position 3; thêm cháu g1, g2, g3 dưới c1 -> 1, 2, 3
    c4 = create_plot_thread(conn, b_id, {"title": "Con 4", "parent_id": r1["id"]})
    assert c4["position"] == 3
    g1 = create_plot_thread(conn, b_id, {"title": "Cháu 1", "parent_id": c1["id"]})
    g2 = create_plot_thread(conn, b_id, {"title": "Cháu 2", "parent_id": c1["id"]})
    g3 = create_plot_thread(conn, b_id, {"title": "Cháu 3", "parent_id": c1["id"]})
    assert [g1["position"], g2["position"], g3["position"]] == [1, 2, 3]

    # Xóa mềm mục giữa c3 của r1 -> con của r1 còn c1 (1), c4 (2)
    delete_plot_thread(conn, c3["id"])
    r1_after_del = [
        x for x in list_plot_threads(conn, b_id) if x["parent_id"] == r1["id"]
    ]
    assert [(x["id"], x["position"]) for x in r1_after_del] == [
        (c1["id"], 1),
        (c4["id"], 2),
    ]

    # Xóa mềm cả nhánh r1 (đang ở vị trí 1 của gốc) -> gốc còn r3 (1), r2 (2)
    delete_plot_thread(conn, r1["id"])
    roots_after_del = [
        x for x in list_plot_threads(conn, b_id) if x["parent_id"] is None
    ]
    assert [(x["id"], x["position"]) for x in roots_after_del] == [
        (r3["id"], 1),
        (r2["id"], 2),
    ]

    # Xóa hẳn g2 (con đi cùng cha, cờ 1) khi nhánh r1 đang ở thùng rác
    purge_plot_thread(conn, g2["id"])

    # Lấy lại r1 -> r1 về cuối gốc (position 3); con của r1 là c1 (1), c4 (2); con của c1 là g1 (1), g3 (2) liền nhau; c3 vẫn ở thùng rác
    undel_r1 = undelete_plot_thread(conn, r1["id"])
    assert undel_r1["position"] == 3
    roots_after_undel = [
        x for x in list_plot_threads(conn, b_id) if x["parent_id"] is None
    ]
    assert [(x["id"], x["position"]) for x in roots_after_undel] == [
        (r3["id"], 1),
        (r2["id"], 2),
        (r1["id"], 3),
    ]
    r1_children_undel = [
        x for x in list_plot_threads(conn, b_id) if x["parent_id"] == r1["id"]
    ]
    assert [(x["id"], x["position"]) for x in r1_children_undel] == [
        (c1["id"], 1),
        (c4["id"], 2),
    ]
    c1_children_undel = [
        x for x in list_plot_threads(conn, b_id) if x["parent_id"] == c1["id"]
    ]
    assert [(x["id"], x["position"]) for x in c1_children_undel] == [
        (g1["id"], 1),
        (g3["id"], 2),
    ]

    # Lấy lại c3 -> về cuối r1 (position 3)
    undel_c3 = undelete_plot_thread(conn, c3["id"])
    assert undel_c3["position"] == 3
    conn.close()


def test_plot_thread_validation_and_lookup_errors(tmp_path: Path):
    """Tuyến truyện: kiểm tra LookupError cả 6 hàm và mọi dòng thông báo lỗi."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách lỗi tuyến truyện")["id"]

    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        list_plot_threads(conn, 9999)
    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        create_plot_thread(conn, 9999, {"title": "Thử"})
    with pytest.raises(
        LookupError, match=r"^Không tìm thấy tuyến truyện có id=9999\.$"
    ):
        update_plot_thread(conn, 9999, {"title": "Thử"})
    with pytest.raises(
        LookupError, match=r"^Không tìm thấy tuyến truyện có id=9999\.$"
    ):
        delete_plot_thread(conn, 9999)
    with pytest.raises(
        LookupError, match=r"^Không tìm thấy tuyến truyện có id=9999\.$"
    ):
        undelete_plot_thread(conn, 9999)
    with pytest.raises(
        LookupError, match=r"^Không tìm thấy tuyến truyện có id=9999\.$"
    ):
        purge_plot_thread(conn, 9999)

    p1 = create_plot_thread(conn, b_id, {"title": "Tuyến 1"})
    p2 = create_plot_thread(conn, b_id, {"title": "Tuyến 2"})

    with pytest.raises(ValueError, match=r"^Dữ liệu tuyến truyện không hợp lệ\.$"):
        create_plot_thread(conn, b_id, "sai")  # type: ignore
    with pytest.raises(ValueError, match=r"^Dữ liệu tuyến truyện không hợp lệ\.$"):
        update_plot_thread(conn, p1["id"], 123)  # type: ignore

    # Khóa lạ khi tạo (gồm cả position) và khi sửa
    for bad_create_key in (
        "id",
        "book_id",
        "deleted",
        "deleted_with_parent",
        "position",
        "extra",
    ):
        with pytest.raises(
            ValueError,
            match=rf"^Trường không hợp lệ trong tuyến truyện: '{bad_create_key}'\.$",
        ):
            create_plot_thread(conn, b_id, {"title": "Thử", bad_create_key: 1})

    for bad_update_key in ("id", "book_id", "deleted", "deleted_with_parent", "extra"):
        with pytest.raises(
            ValueError,
            match=rf"^Trường không hợp lệ trong tuyến truyện: '{bad_update_key}'\.$",
        ):
            update_plot_thread(conn, p1["id"], {bad_update_key: 1})

    for bad_title in ({}, {"title": None}, {"title": 123}, {"title": "   "}):
        with pytest.raises(ValueError, match=r"^Tiêu đề không được để trống\.$"):
            create_plot_thread(conn, b_id, bad_title)
    with pytest.raises(ValueError, match=r"^Tiêu đề tối đa 200 ký tự\.$"):
        create_plot_thread(conn, b_id, {"title": "a" * 201})

    for bad_content in (None, 123, "a" * 10001):
        with pytest.raises(ValueError, match=r"^Nội dung tối đa 10000 ký tự\.$"):
            create_plot_thread(
                conn, b_id, {"title": "Thử", "content": bad_content}
            )

    for bad_status in ("planted", None, 123):
        with pytest.raises(
            ValueError,
            match=rf"^Trạng thái không hợp lệ: '{bad_status}'\.$",
        ):
            create_plot_thread(
                conn, b_id, {"title": "Thử", "status": bad_status}
            )

    # position sai kiểu hoặc ngoài khoảng (đang có 2 mục gốc chưa xóa -> 1..2)
    for bad_pos in (0, -1, 3, True, False, "1", None):
        with pytest.raises(
            ValueError,
            match=r"^Vị trí tuyến truyện phải nằm trong khoảng 1\.\.2\.$",
        ):
            update_plot_thread(conn, p1["id"], {"position": bad_pos})

    # Gửi cùng lúc parent_id khác cha hiện tại và position -> lỗi
    with pytest.raises(
        ValueError,
        match=r"^Đổi mục cha và đổi thứ tự làm riêng từng lần\.$",
    ):
        update_plot_thread(
            conn, p2["id"], {"parent_id": p1["id"], "position": 1}
        )

    # Đổi position của mục đang ở thùng rác -> lỗi
    delete_plot_thread(conn, p2["id"])
    with pytest.raises(
        ValueError,
        match=r"^Lấy lại tuyến truyện trước khi đổi thứ tự\.$",
    ):
        update_plot_thread(conn, p2["id"], {"position": 1})
    conn.close()


@pytest.mark.parametrize("kind", ["lore_entry", "plot_thread"])
def test_lore_entry_tree_three_layer_nested_delete_undelete(
    tmp_path: Path, kind: str
):
    """Luật cây: xóa lồng 3 lớp (cháu -> con -> gốc) rồi lấy lại từng lớp từ trên xuống."""
    create_fn, _, delete_fn, undelete_fn, _, list_fn = _TREE_OPS[kind]
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách xóa lồng 3 lớp")["id"]

    # Tầng 1: A; Tầng 2: B1, B2; Tầng 3 (dưới B1): C1, C2; Tầng 4 (dưới C1): D1
    node_a = create_fn(conn, b_id, {"title": "A"})
    node_b1 = create_fn(conn, b_id, {"title": "B1", "parent_id": node_a["id"]})
    node_b2 = create_fn(conn, b_id, {"title": "B2", "parent_id": node_a["id"]})
    node_c1 = create_fn(conn, b_id, {"title": "C1", "parent_id": node_b1["id"]})
    node_c2 = create_fn(conn, b_id, {"title": "C2", "parent_id": node_b1["id"]})
    node_d1 = create_fn(conn, b_id, {"title": "D1", "parent_id": node_c1["id"]})

    # Lớp 1: xóa riêng C1 (C1 cờ 0, D1 cờ 1)
    delete_fn(conn, node_c1["id"])
    # Lớp 2: xóa riêng B1 (B1 cờ 0, C2 cờ 1; C1 và D1 giữ nguyên)
    delete_fn(conn, node_b1["id"])
    # Lớp 3: xóa riêng A (A cờ 0, B2 cờ 1; nhánh B1 giữ nguyên)
    delete_fn(conn, node_a["id"])

    # Lấy lại A -> chỉ A và B2 về; B1, C1, C2, D1 vẫn ở thùng rác
    undelete_fn(conn, node_a["id"])
    assert {x["id"] for x in list_fn(conn, b_id)} == {
        node_a["id"],
        node_b2["id"],
    }

    # Lấy lại B1 -> B1 và C2 về; C1 và D1 vẫn ở thùng rác
    undelete_fn(conn, node_b1["id"])
    assert {x["id"] for x in list_fn(conn, b_id)} == {
        node_a["id"],
        node_b2["id"],
        node_b1["id"],
        node_c2["id"],
    }

    # Lấy lại C1 -> C1 và D1 về đủ
    undelete_fn(conn, node_c1["id"])
    assert {x["id"] for x in list_fn(conn, b_id)} == {
        node_a["id"],
        node_b1["id"],
        node_b2["id"],
        node_c1["id"],
        node_c2["id"],
        node_d1["id"],
    }
    conn.close()


def test_plot_thread_list_ordering_and_contiguous_positions(tmp_path: Path):
    """Tuyến truyện: list_plot_threads xếp theo (parent_id NULL trước, position, id) và luôn liền 1..n ở mọi cha."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách danh sách tuyến truyện")["id"]

    r1 = create_plot_thread(conn, b_id, {"title": "Gốc 1"})
    r2 = create_plot_thread(conn, b_id, {"title": "Gốc 2"})
    c2_1 = create_plot_thread(
        conn, b_id, {"title": "Con 1 của Gốc 2", "parent_id": r2["id"]}
    )
    c1_1 = create_plot_thread(
        conn, b_id, {"title": "Con 1 của Gốc 1", "parent_id": r1["id"]}
    )
    c1_2 = create_plot_thread(
        conn, b_id, {"title": "Con 2 của Gốc 1", "parent_id": r1["id"]}
    )

    # Đảo thứ tự con của Gốc 1: c1_2 lên 1, c1_1 xuống 2
    update_plot_thread(conn, c1_2["id"], {"position": 1})

    # Danh sách phẳng: NULL trước (r1 pos 1, r2 pos 2), rồi parent_id=r1 (c1_2 pos 1, c1_1 pos 2), rồi parent_id=r2 (c2_1 pos 1)
    active = list_plot_threads(conn, b_id)
    assert [x["id"] for x in active] == [
        r1["id"],
        r2["id"],
        c1_2["id"],
        c1_1["id"],
        c2_1["id"],
    ]

    # Xóa mềm r2 -> c2_1 đi theo; include_deleted có chưa xóa trước rồi đã xóa theo id
    delete_plot_thread(conn, r2["id"])
    with_del = list_plot_threads(conn, b_id, include_deleted=True)
    assert [x["id"] for x in with_del] == [
        r1["id"],
        c1_2["id"],
        c1_1["id"],
        r2["id"],
        c2_1["id"],
    ]
    conn.close()


def test_foreshadow_lore_plot_purge_book_removes_all_three_tables(tmp_path: Path):
    """Xóa hẳn sách có đủ 3 bảng (có cây 3 tầng, có mục ở thùng rác) -> 0 hàng còn và foreign_key_check trống."""
    conn = open_database(tmp_path / "novelapp.db")
    b1 = create_book(conn, "Sách sẽ xóa hẳn")
    b2 = create_book(conn, "Sách giữ lại")

    # Sách 1: cây 3 tầng ở lore_entry và plot_thread (có cả mục ở thùng rác) + phục bút
    l1 = create_lore_entry(conn, b1["id"], {"title": "Tầng 1"})
    l2 = create_lore_entry(
        conn, b1["id"], {"title": "Tầng 2", "parent_id": l1["id"]}
    )
    l3 = create_lore_entry(
        conn, b1["id"], {"title": "Tầng 3", "parent_id": l2["id"]}
    )
    delete_lore_entry(conn, l2["id"])
    assert l3["id"] > 0

    p1 = create_plot_thread(conn, b1["id"], {"title": "Quyển 1"})
    p2 = create_plot_thread(
        conn, b1["id"], {"title": "Phần 1", "parent_id": p1["id"]}
    )
    p3 = create_plot_thread(
        conn, b1["id"], {"title": "Hồi 1", "parent_id": p2["id"]}
    )
    delete_plot_thread(conn, p3["id"])

    f1 = create_foreshadow(conn, b1["id"], {"content": "Phục bút đang mở"})
    f2 = create_foreshadow(conn, b1["id"], {"content": "Phục bút đã xóa"})
    delete_foreshadow(conn, f2["id"])
    assert f1["id"] != f2["id"]

    # Sách 2: mỗi bảng 1 mục để kiểm không xóa nhầm
    create_lore_entry(conn, b2["id"], {"title": "Giữ lại"})
    create_plot_thread(conn, b2["id"], {"title": "Giữ lại"})
    create_foreshadow(conn, b2["id"], {"content": "Giữ lại"})

    delete_book(conn, b1["id"])
    purge_book(conn, b1["id"])

    for table in ("lore_entry", "plot_thread", "foreshadow"):
        count_b1 = conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE book_id = ?",
            (b1["id"],),
        ).fetchone()[0]
        count_b2 = conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE book_id = ?",
            (b2["id"],),
        ).fetchone()[0]
        assert count_b1 == 0
        assert count_b2 == 1

    fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
    assert fk_errors == []
    conn.close()


def test_setting_profile_pov_character_id_selection_and_validation(tmp_path: Path):
    """Chọn điểm nhìn cùng sách; từ chối sách khác, đã xóa, không có, sai kiểu."""
    conn = open_database(tmp_path / "novelapp.db")
    b1_id = create_book(conn, "Sách 1")["id"]
    b2_id = create_book(conn, "Sách 2")["id"]

    c1 = create_character(conn, b1_id, {"name": "Ngọc"})
    c_other = create_character(conn, b2_id, {"name": "Khác sách"})
    c_trashed = create_character(conn, b1_id, {"name": "Đã xóa"})
    delete_character(conn, c_trashed["id"])

    # Lưu hợp lệ rồi đọc lại
    prof = update_setting_profile(conn, b1_id, {"pov_character_id": c1["id"]})
    assert prof["pov_character_id"] == c1["id"]
    assert get_setting_profile(conn, b1_id)["pov_character_id"] == c1["id"]

    # Gửi thiếu pov_character_id -> về None
    prof_reset = update_setting_profile(conn, b1_id, {})
    assert prof_reset["pov_character_id"] is None

    # Các giá trị không hợp lệ
    for bad_val in (c_other["id"], c_trashed["id"], 9999, "1", True, False, 1.5, -1, 0):
        with pytest.raises(ValueError) as exc_info:
            update_setting_profile(conn, b1_id, {"pov_character_id": bad_val})
        assert str(exc_info.value) == f"Nhân vật điểm nhìn không hợp lệ: '{bad_val}'."

    conn.close()


def test_setting_profile_pov_character_trash_undelete_and_purge(tmp_path: Path):
    """Điểm nhìn vào thùng rác vẫn giữ id, lưu lại cùng id được, lấy lại vẫn giữ, xóa hẳn về None."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách thử điểm nhìn thùng rác")["id"]

    c1 = create_character(conn, b_id, {"name": "Ngọc"})
    c2 = create_character(conn, b_id, {"name": "Minh"})
    delete_character(conn, c2["id"])

    update_setting_profile(conn, b_id, {"pov_character_id": c1["id"]})

    # Xóa mềm nhân vật đang là điểm nhìn -> vẫn trả id
    delete_character(conn, c1["id"])
    assert get_setting_profile(conn, b_id)["pov_character_id"] == c1["id"]

    # Lưu lại hồ sơ gửi đúng id đó -> được
    saved_same = update_setting_profile(
        conn,
        b_id,
        {
            "cultural_sphere": "vn_indigenous",
            "pov_character_id": c1["id"],
        },
    )
    assert saved_same["pov_character_id"] == c1["id"]
    assert saved_same["cultural_sphere"] == "vn_indigenous"

    # Đổi sang nhân vật khác đã xóa -> lỗi
    with pytest.raises(ValueError) as exc_other_trash:
        update_setting_profile(conn, b_id, {"pov_character_id": c2["id"]})
    assert (
        str(exc_other_trash.value)
        == f"Nhân vật điểm nhìn không hợp lệ: '{c2['id']}'."
    )

    # Lấy lại nhân vật -> vẫn là điểm nhìn
    undelete_character(conn, c1["id"])
    assert get_setting_profile(conn, b_id)["pov_character_id"] == c1["id"]

    # Xóa mềm rồi xóa hẳn -> hồ sơ về None
    delete_character(conn, c1["id"])
    purge_character(conn, c1["id"])
    assert get_setting_profile(conn, b_id)["pov_character_id"] is None
    conn.close()


def test_chapter_context_present_character_ids_selection_and_validation(tmp_path: Path):
    """Chọn 2 nhân vật cùng sách đúng thứ tự; từ chối id sách khác, đã xóa, không có, trùng."""
    conn = open_database(tmp_path / "novelapp.db")
    b1_id = create_book(conn, "Sách 1")["id"]
    b2_id = create_book(conn, "Sách 2")["id"]
    chap_id = create_chapter(conn, b1_id, "Chương 1")["id"]

    c1 = create_character(conn, b1_id, {"name": "Ngọc"})
    c2 = create_character(conn, b1_id, {"name": "Bá Hiền"})
    c_other = create_character(conn, b2_id, {"name": "Nhân vật sách 2"})
    c_trashed = create_character(conn, b1_id, {"name": "Nhân vật đã xóa"})
    delete_character(conn, c_trashed["id"])

    # Lưu theo thứ tự [c2, c1]
    ctx = update_chapter_context(
        conn,
        chap_id,
        {"present_character_ids": [c2["id"], c1["id"]]},
    )
    assert ctx["present_character_ids"] == [c2["id"], c1["id"]]
    assert get_chapter_context(conn, chap_id)["present_character_ids"] == [
        c2["id"],
        c1["id"],
    ]

    # Trùng -> câu lỗi cũ
    with pytest.raises(
        ValueError,
        match=r"^Danh sách nhân vật có mặt không được trùng\.$",
    ):
        update_chapter_context(
            conn,
            chap_id,
            {"present_character_ids": [c1["id"], c1["id"]]},
        )

    # Sách khác / đã xóa / không có -> lỗi đúng câu
    for bad_id in (c_other["id"], c_trashed["id"], 9999):
        with pytest.raises(ValueError) as exc_bad:
            update_chapter_context(
                conn,
                chap_id,
                {"present_character_ids": [c1["id"], bad_id]},
            )
        assert str(exc_bad.value) == f"Nhân vật có mặt không hợp lệ: '{bad_id}'."

    conn.close()


def test_chapter_context_present_character_ids_trash_and_purge_across_chapters(
    tmp_path: Path,
):
    """Xóa mềm giữ id và lưu lại được; thêm id mới đã xóa bị chặn; xóa hẳn gỡ id ở mọi chương giữ thứ tự."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách bối cảnh nhiều chương")["id"]
    ch1_id = create_chapter(conn, b_id, "Chương 1")["id"]
    ch2_id = create_chapter(conn, b_id, "Chương 2")["id"]

    c1 = create_character(conn, b_id, {"name": "Ngọc"})
    c2 = create_character(conn, b_id, {"name": "Bá Hiền"})
    c3 = create_character(conn, b_id, {"name": "Khoa"})
    c4_trash = create_character(conn, b_id, {"name": "Bác Thành"})
    delete_character(conn, c4_trash["id"])

    update_chapter_context(
        conn,
        ch1_id,
        {"present_character_ids": [c3["id"], c2["id"], c1["id"]]},
    )
    update_chapter_context(
        conn,
        ch2_id,
        {"present_character_ids": [c2["id"], c3["id"]]},
    )

    # Xóa mềm c2 -> id vẫn còn trong cả 2 chương
    delete_character(conn, c2["id"])
    assert get_chapter_context(conn, ch1_id)["present_character_ids"] == [
        c3["id"],
        c2["id"],
        c1["id"],
    ]

    # Gửi lại cùng danh sách (có c2 đang ở thùng rác) -> được
    re_saved = update_chapter_context(
        conn,
        ch1_id,
        {
            "location": "Ngõ nhỏ",
            "present_character_ids": [c3["id"], c2["id"], c1["id"]],
        },
    )
    assert re_saved["present_character_ids"] == [c3["id"], c2["id"], c1["id"]]

    # Thêm 1 id mới đã xóa (c4_trash) -> lỗi
    with pytest.raises(ValueError) as exc_new_trash:
        update_chapter_context(
            conn,
            ch1_id,
            {"present_character_ids": [c3["id"], c2["id"], c4_trash["id"]]},
        )
    assert (
        str(exc_new_trash.value)
        == f"Nhân vật có mặt không hợp lệ: '{c4_trash['id']}'."
    )

    # Xóa hẳn c2 -> biến khỏi cả ch1 và ch2, các id khác giữ đúng thứ tự
    purge_character(conn, c2["id"])
    assert get_chapter_context(conn, ch1_id)["present_character_ids"] == [
        c3["id"],
        c1["id"],
    ]
    assert get_chapter_context(conn, ch2_id)["present_character_ids"] == [
        c3["id"],
    ]
    conn.close()


def test_get_character_usage_unused_used_trashed_chapter_and_missing(tmp_path: Path):
    """get_character_usage: chưa dùng -> False, []; đang dùng -> True, [1, 3]; bỏ chương đã xóa; không có -> LookupError."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách kiểm chỗ dùng nhân vật")["id"]
    ch1 = create_chapter(conn, b_id, "Chương 1", number=1)
    ch2 = create_chapter(conn, b_id, "Chương 2", number=2)
    ch3 = create_chapter(conn, b_id, "Chương 3", number=3)

    c_unused = create_character(conn, b_id, {"name": "Chưa dùng"})
    c_main = create_character(conn, b_id, {"name": "Ngọc"})

    assert get_character_usage(conn, c_unused["id"]) == {
        "is_pov_character": False,
        "present_chapter_numbers": [],
    }

    update_setting_profile(conn, b_id, {"pov_character_id": c_main["id"]})
    update_chapter_context(conn, ch3["id"], {"present_character_ids": [c_main["id"]]})
    update_chapter_context(conn, ch1["id"], {"present_character_ids": [c_main["id"]]})
    update_chapter_context(conn, ch2["id"], {"present_character_ids": [c_main["id"]]})

    # Đánh dấu chương 2 deleted=1 -> không tính trong present_chapter_numbers
    conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch2["id"],))
    conn.commit()

    usage = get_character_usage(conn, c_main["id"])
    assert usage == {
        "is_pov_character": True,
        "present_chapter_numbers": [1, 3],
    }

    with pytest.raises(LookupError, match=r"^Không tìm thấy nhân vật có id=9999\.$"):
        get_character_usage(conn, 9999)

    conn.close()


def test_get_character_usage_trashed_character_and_chapter_number_order(
    tmp_path: Path,
):
    """get_character_usage vẫn trả đúng cho nhân vật đang ở thùng rác và xếp số chương tăng dần."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách thứ tự chương chỗ dùng")["id"]
    ch7 = create_chapter(conn, b_id, "Chương 7", number=7)
    ch2 = create_chapter(conn, b_id, "Chương 2", number=2)
    ch5 = create_chapter(conn, b_id, "Chương 5", number=5)

    c1 = create_character(conn, b_id, {"name": "Ngọc"})
    update_setting_profile(conn, b_id, {"pov_character_id": c1["id"]})
    update_chapter_context(conn, ch7["id"], {"present_character_ids": [c1["id"]]})
    update_chapter_context(conn, ch2["id"], {"present_character_ids": [c1["id"]]})
    update_chapter_context(conn, ch5["id"], {"present_character_ids": [c1["id"]]})

    delete_character(conn, c1["id"])
    assert get_character_usage(conn, c1["id"]) == {
        "is_pov_character": True,
        "present_chapter_numbers": [2, 5, 7],
    }
    conn.close()


def test_purge_character_preserves_other_books_and_chapters_context(tmp_path: Path):
    """Xóa hẳn nhân vật chỉ gỡ đúng id đó, không ảnh hưởng nhân vật khác hay sách khác."""
    conn = open_database(tmp_path / "novelapp.db")
    b1_id = create_book(conn, "Sách 1")["id"]
    b2_id = create_book(conn, "Sách 2")["id"]
    ch1_id = create_chapter(conn, b1_id, "Chương 1")["id"]
    ch_b2_id = create_chapter(conn, b2_id, "Chương sách 2")["id"]

    c1 = create_character(conn, b1_id, {"name": "Ngọc"})
    c2 = create_character(conn, b1_id, {"name": "Minh"})
    c_b2 = create_character(conn, b2_id, {"name": "Lan"})

    update_setting_profile(conn, b1_id, {"pov_character_id": c2["id"]})
    update_setting_profile(conn, b2_id, {"pov_character_id": c_b2["id"]})
    update_chapter_context(
        conn, ch1_id, {"present_character_ids": [c2["id"], c1["id"]]}
    )
    update_chapter_context(conn, ch_b2_id, {"present_character_ids": [c_b2["id"]]})

    delete_character(conn, c1["id"])
    purge_character(conn, c1["id"])

    assert get_setting_profile(conn, b1_id)["pov_character_id"] == c2["id"]
    assert get_setting_profile(conn, b2_id)["pov_character_id"] == c_b2["id"]
    assert get_chapter_context(conn, ch1_id)["present_character_ids"] == [c2["id"]]
    assert get_chapter_context(conn, ch_b2_id)["present_character_ids"] == [c_b2["id"]]
    conn.close()


def test_address_term_constants_and_defaults(tmp_path: Path):
    """Kiểm tra hằng VALID_ADDRESS_TERM_SOURCES và tạo hàng mặc định đủ 15 khóa (bỏ situation)."""
    assert isinstance(VALID_ADDRESS_TERM_SOURCES, frozenset)
    assert VALID_ADDRESS_TERM_SOURCES == frozenset({"manual", "ai_suggested"})

    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách xưng hô mặc định")["id"]
    c_chau = create_character(conn, b_id, {"name": "Ngọc"})
    c_ba = create_character(conn, b_id, {"name": "Bá Hiền"})

    row = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c_chau["id"],
            "listener_character_id": c_ba["id"],
            "self_term": "cháu",
            "listener_term": "bá",
        },
    )
    assert len(row) == 15
    assert row == {
        "id": row["id"],
        "book_id": b_id,
        "speaker_character_id": c_chau["id"],
        "listener_character_id": c_ba["id"],
        "self_term": "cháu",
        "listener_term": "bá",
        "valid_from_day": None,
        "valid_to_day": None,
        "from_chapter_number": None,
        "to_chapter_number": None,
        "change_reason": "",
        "source": "manual",
        "self_term_variants": [],
        "listener_term_variants": [],
        "usage_note": "",
    }
    conn.close()


def test_address_term_two_directions_independent(tmp_path: Path):
    """Tạo A->B (cháu/bá) và B->A (bá/cháu) độc lập; sửa một chiều không đổi chiều kia; thứ tự list_address_terms."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách xưng hô hai chiều")["id"]
    c_chau = create_character(conn, b_id, {"name": "Ngọc"})
    c_ba = create_character(conn, b_id, {"name": "Bá Hiền"})

    r_ba_to_chau = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c_ba["id"],
            "listener_character_id": c_chau["id"],
            "self_term": "bá",
            "listener_term": "cháu",
        },
    )
    r_chau_to_ba = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c_chau["id"],
            "listener_character_id": c_ba["id"],
            "self_term": "cháu",
            "listener_term": "bá",
        },
    )
    assert r_chau_to_ba["id"] != r_ba_to_chau["id"]

    # Sửa chiều cháu -> bá không ảnh hưởng chiều bá -> cháu
    updated_chau = update_address_term(
        conn,
        r_chau_to_ba["id"],
        {"self_term": "con", "change_reason": "gọi thân mật như mẹ"},
    )
    assert updated_chau["self_term"] == "con"
    assert updated_chau["listener_term"] == "bá"

    items = list_address_terms(conn, b_id)
    assert [x["id"] for x in items] == [r_chau_to_ba["id"], r_ba_to_chau["id"]]
    assert items[1]["self_term"] == "bá"
    assert items[1]["listener_term"] == "cháu"
    assert items[1]["change_reason"] == ""
    conn.close()


def test_address_term_nfc_and_partial_update(tmp_path: Path):
    """Chuẩn hóa NFD + cắt khoảng trắng cho self_term, listener_term, change_reason; biên 30/200 ký tự; sửa từng phần."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách chuẩn hóa NFC xưng hô")["id"]
    c1 = create_character(conn, b_id, {"name": "Khoa"})
    c2 = create_character(conn, b_id, {"name": "Lan"})

    nfd_self = unicodedata.normalize("NFD", "  cháu  ")
    nfd_listener = unicodedata.normalize("NFD", "\t bá \n")
    nfd_reason = unicodedata.normalize("NFD", "  Mới gặp ở quê nội  ")

    created = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": nfd_self,
            "listener_term": nfd_listener,
            "valid_from_day": 1,
            "valid_to_day": 10,
            "from_chapter_number": 1,
            "to_chapter_number": 3,
            "change_reason": nfd_reason,
            "source": "ai_suggested",
        },
    )
    assert created["self_term"] == "cháu"
    assert unicodedata.is_normalized("NFC", created["self_term"])
    assert created["listener_term"] == "bá"
    assert unicodedata.is_normalized("NFC", created["listener_term"])
    assert created["change_reason"] == "Mới gặp ở quê nội"
    assert unicodedata.is_normalized("NFC", created["change_reason"])
    assert created["source"] == "ai_suggested"

    # Dict rỗng -> không đổi
    assert update_address_term(conn, created["id"], {}) == created

    # Biên 30 ký tự và 200 ký tự hợp lệ
    term_30 = "a" * 30
    reason_200 = "b" * 200
    u_edge = update_address_term(
        conn,
        created["id"],
        {
            "self_term": term_30,
            "listener_term": term_30,
            "change_reason": reason_200,
            "from_chapter_number": None,
            "to_chapter_number": 5,
        },
    )
    assert len(u_edge["self_term"]) == 30
    assert len(u_edge["listener_term"]) == 30
    assert len(u_edge["change_reason"]) == 200
    assert u_edge["from_chapter_number"] is None
    assert u_edge["to_chapter_number"] == 5
    conn.close()


def test_address_term_validation_errors_speaker_listener_and_keys(tmp_path: Path):
    """Kiểm tra thông báo lỗi cho dict không hợp lệ, khóa lạ, người nói/người nghe sai và trùng nhau."""
    conn = open_database(tmp_path / "novelapp.db")
    b1_id = create_book(conn, "Sách 1")["id"]
    b2_id = create_book(conn, "Sách 2")["id"]

    c1 = create_character(conn, b1_id, {"name": "Ngọc"})
    c2 = create_character(conn, b1_id, {"name": "Bá Hiền"})
    c_other = create_character(conn, b2_id, {"name": "Nhân vật sách khác"})
    c_trashed = create_character(conn, b1_id, {"name": "Nhân vật đã xóa"})
    delete_character(conn, c_trashed["id"])

    row = create_address_term(
        conn,
        b1_id,
        {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "cháu",
            "listener_term": "bá",
        },
    )

    for bad_dict in (None, "chuỗi", 123, [1, 2]):
        with pytest.raises(ValueError, match=r"^Dữ liệu xưng hô không hợp lệ\.$"):
            create_address_term(conn, b1_id, bad_dict)  # type: ignore
        with pytest.raises(ValueError, match=r"^Dữ liệu xưng hô không hợp lệ\.$"):
            update_address_term(conn, row["id"], bad_dict)  # type: ignore
        with pytest.raises(ValueError, match=r"^Dữ liệu xưng hô không hợp lệ\.$"):
            change_address_term(conn, row["id"], bad_dict)  # type: ignore

    for bad_create_key in ("id", "book_id", "deleted", "extra_key"):
        with pytest.raises(
            ValueError,
            match=rf"^Trường không hợp lệ trong xưng hô: '{bad_create_key}'\.$",
        ):
            create_address_term(
                conn,
                b1_id,
                {
                    "speaker_character_id": c1["id"],
                    "listener_character_id": c2["id"],
                    "self_term": "cháu",
                    "listener_term": "bá",
                    bad_create_key: 1,
                },
            )

    for bad_update_key in (
        "id",
        "book_id",
        "speaker_character_id",
        "listener_character_id",
        "source",
        "extra_key",
    ):
        with pytest.raises(
            ValueError,
            match=rf"^Trường không hợp lệ trong xưng hô: '{bad_update_key}'\.$",
        ):
            update_address_term(conn, row["id"], {bad_update_key: 1})

    for bad_change_key in (
        "id",
        "book_id",
        "speaker_character_id",
        "listener_character_id",
        "situation",
        "valid_to_day",
        "to_chapter_number",
        "source",
    ):
        with pytest.raises(
            ValueError,
            match=rf"^Trường không hợp lệ trong xưng hô: '{bad_change_key}'\.$",
        ):
            change_address_term(conn, row["id"], {bad_change_key: 1})

    for bad_char in (None, True, False, "3", 0, -1, 9999, c_other["id"], c_trashed["id"]):
        with pytest.raises(
            ValueError,
            match=rf"^Người nói không hợp lệ: '{bad_char}'\.$",
        ):
            create_address_term(
                conn,
                b1_id,
                {
                    "speaker_character_id": bad_char,
                    "listener_character_id": c2["id"],
                    "self_term": "cháu",
                    "listener_term": "bá",
                },
            )
        with pytest.raises(
            ValueError,
            match=rf"^Người nghe không hợp lệ: '{bad_char}'\.$",
        ):
            create_address_term(
                conn,
                b1_id,
                {
                    "speaker_character_id": c1["id"],
                    "listener_character_id": bad_char,
                    "self_term": "cháu",
                    "listener_term": "bá",
                },
            )

    with pytest.raises(
        ValueError,
        match=r"^Người nói và người nghe phải là hai nhân vật khác nhau\.$",
    ):
        create_address_term(
            conn,
            b1_id,
            {
                "speaker_character_id": c1["id"],
                "listener_character_id": c1["id"],
                "self_term": "tôi",
                "listener_term": "tôi",
            },
        )
    conn.close()


def test_address_term_validation_errors_fields_and_days(tmp_path: Path):
    """Kiểm tra từng dòng thông báo lỗi cho self_term, listener_term, ngày, số chương, lý do, source."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách kiểm lỗi trường xưng hô")["id"]
    c1 = create_character(conn, b_id, {"name": "Ngọc"})
    c2 = create_character(conn, b_id, {"name": "Bá Hiền"})

    base = {
        "speaker_character_id": c1["id"],
        "listener_character_id": c2["id"],
        "self_term": "cháu",
        "listener_term": "bá",
    }

    for bad_empty in (None, 123, "", "   \t\n"):
        with pytest.raises(ValueError, match=r"^Tự xưng không được để trống\.$"):
            create_address_term(conn, b_id, {**base, "self_term": bad_empty})
        with pytest.raises(
            ValueError, match=r"^Cách gọi người kia không được để trống\.$"
        ):
            create_address_term(conn, b_id, {**base, "listener_term": bad_empty})

    with pytest.raises(ValueError, match=r"^Tự xưng tối đa 30 ký tự\.$"):
        create_address_term(conn, b_id, {**base, "self_term": "a" * 31})
    with pytest.raises(
        ValueError, match=r"^Cách gọi người kia tối đa 30 ký tự\.$"
    ):
        create_address_term(conn, b_id, {**base, "listener_term": "a" * 31})

    for bad_day in (True, False, "3", 1.5):
        with pytest.raises(
            ValueError,
            match=rf"^Ngày truyện không hợp lệ: '{bad_day}'\.$",
        ):
            create_address_term(conn, b_id, {**base, "valid_from_day": bad_day})
        with pytest.raises(
            ValueError,
            match=rf"^Ngày truyện không hợp lệ: '{bad_day}'\.$",
        ):
            create_address_term(conn, b_id, {**base, "valid_to_day": bad_day})
        with pytest.raises(
            ValueError,
            match=rf"^Ngày truyện không hợp lệ: '{bad_day}'\.$",
        ):
            address_terms_at(conn, b_id, story_day=bad_day)  # type: ignore

    # Ngày 0 và số âm được nhận
    neg_term = create_address_term(
        conn, b_id, {**base, "valid_from_day": -5, "valid_to_day": 0}
    )
    assert neg_term["valid_from_day"] == -5
    assert neg_term["valid_to_day"] == 0
    assert len(address_terms_at(conn, b_id, story_day=-5)) == 1
    assert address_terms_at(conn, b_id, story_day=0) == []
    purge_address_term(conn, neg_term["id"])

    for f_day, t_day in ((10, 10), (10, 5), (1, 1)):
        with pytest.raises(
            ValueError,
            match=r"^Ngày kết thúc phải sau ngày bắt đầu\.$",
        ):
            create_address_term(
                conn,
                b_id,
                {**base, "valid_from_day": f_day, "valid_to_day": t_day},
            )

    for bad_chap in (True, False, "3", 0, -1, 2.5):
        with pytest.raises(
            ValueError,
            match=rf"^Số chương không hợp lệ: '{bad_chap}'\.$",
        ):
            create_address_term(
                conn, b_id, {**base, "from_chapter_number": bad_chap}
            )
        with pytest.raises(
            ValueError,
            match=rf"^Số chương không hợp lệ: '{bad_chap}'\.$",
        ):
            create_address_term(
                conn, b_id, {**base, "to_chapter_number": bad_chap}
            )

    for bad_reason in (None, 123, "x" * 201):
        with pytest.raises(ValueError, match=r"^Lý do đổi tối đa 200 ký tự\.$"):
            create_address_term(
                conn, b_id, {**base, "change_reason": bad_reason}
            )

    for bad_src in (None, 123, "restore", "ai_draft"):
        with pytest.raises(
            ValueError,
            match=rf"^Nguồn xưng hô không hợp lệ: '{bad_src}'\.$",
        ):
            create_address_term(conn, b_id, {**base, "source": bad_src})

    conn.close()


def test_address_term_interval_overlap_rules(tmp_path: Path):
    """Kiểm tra luật không chồng khoảng ngày khi tạo và khi sửa (chạm đầu được, khác hoàn cảnh/chiều được)."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách khoảng ngày xưng hô")["id"]
    c1 = create_character(conn, b_id, {"name": "Minh"})
    c2 = create_character(conn, b_id, {"name": "Hà"})

    # 1. [None, None) chặn mọi khoảng khác cùng cặp, cùng chiều, cùng hoàn cảnh
    r_all = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "tôi",
            "listener_term": "cô",
        },
    )
    for f_day, t_day in ((None, None), (None, 10), (1, 10), (50, None)):
        with pytest.raises(
            ValueError,
            match=r"^Ở thời điểm này trong truyện, chiều này đã có cách xưng hô\. Muốn đổi cách gọi thì bấm Đổi xưng hô\.$",
        ):
            create_address_term(
                conn,
                b_id,
                {
                    "speaker_character_id": c1["id"],
                    "listener_character_id": c2["id"],
                    "self_term": "anh",
                    "listener_term": "em",
                    "valid_from_day": f_day,
                    "valid_to_day": t_day,
                },
            )

    # Chiều ngược (c2 -> c1) vẫn tạo được với [None, None)
    r_reverse = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c2["id"],
            "listener_character_id": c1["id"],
            "self_term": "tôi",
            "listener_term": "anh",
        },
    )
    assert r_reverse["speaker_character_id"] == c2["id"]

    # 2. Thu hẹp r_all thành [1, 40) -> thêm [40, None) chạm đầu tại 40 được
    update_address_term(
        conn, r_all["id"], {"valid_from_day": 1, "valid_to_day": 40}
    )
    r_second = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "anh",
            "listener_term": "em",
            "valid_from_day": 40,
            "valid_to_day": None,
        },
    )
    assert r_second["valid_from_day"] == 40

    # [1, 41) chồng với [40, None) -> lỗi khi tạo hoặc khi update
    err_overlap_pat = (
        r"^Ở thời điểm này trong truyện, chiều này đã có cách xưng hô\. "
        r"Muốn đổi cách gọi thì bấm Đổi xưng hô\.$"
    )
    with pytest.raises(
        ValueError,
        match=err_overlap_pat,
    ):
        update_address_term(conn, r_all["id"], {"valid_to_day": 41})

    with pytest.raises(
        ValueError,
        match=err_overlap_pat,
    ):
        create_address_term(
            conn,
            b_id,
            {
                "speaker_character_id": c1["id"],
                "listener_character_id": c2["id"],
                "self_term": "mình",
                "listener_term": "bạn",
                "valid_from_day": 1,
                "valid_to_day": 41,
            },
        )

    conn.close()


def test_address_term_change_and_history_by_story_day(tmp_path: Path):
    """Đổi xưng hô đóng hàng cũ mở hàng mới; tra cứu theo ngày 3, 54, 55, None; giữ lịch sử; nhân vật ở thùng rác vẫn đổi được."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách đổi xưng hô theo ngày")["id"]
    c_nam = create_character(conn, b_id, {"name": "Quân"})
    c_nu = create_character(conn, b_id, {"name": "Thảo"})

    # Ban đầu từ đầu truyện: xưng "anh", gọi "chị" (đồng nghiệp lớn tuổi hơn hoặc lịch sự)
    r_old = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c_nam["id"],
            "listener_character_id": c_nu["id"],
            "self_term": "anh",
            "listener_term": "chị",
            "from_chapter_number": 1,
        },
    )

    # Ngày 55 (chương 12) thành người yêu: đổi sang "anh" - "em"
    r_new = change_address_term(
        conn,
        r_old["id"],
        {
            "valid_from_day": 55,
            "self_term": "anh",
            "listener_term": "em",
            "change_reason": "thành người yêu",
            "from_chapter_number": 12,
        },
    )
    assert r_new["id"] != r_old["id"]
    assert r_new["book_id"] == b_id
    assert r_new["speaker_character_id"] == c_nam["id"]
    assert r_new["listener_character_id"] == c_nu["id"]
    assert r_new["self_term"] == "anh"
    assert r_new["listener_term"] == "em"
    assert r_new["valid_from_day"] == 55
    assert r_new["valid_to_day"] is None
    assert r_new["from_chapter_number"] == 12
    assert r_new["to_chapter_number"] is None
    assert r_new["change_reason"] == "thành người yêu"
    assert r_new["source"] == "manual"

    # Kiểm tra lịch sử trong list_address_terms: có đủ cả hàng cũ đã đóng và hàng mới đang mở
    all_rows = list_address_terms(conn, b_id)
    assert [x["id"] for x in all_rows] == [r_old["id"], r_new["id"]]
    assert all_rows[0]["valid_from_day"] is None
    assert all_rows[0]["valid_to_day"] == 55
    assert all_rows[0]["to_chapter_number"] == 12

    # Hồi tưởng về ngày 3 hoặc ngày 54 -> lấy hàng cũ; ngày 55 hoặc None -> lấy hàng mới
    at_day_3 = address_terms_at(conn, b_id, story_day=3)
    assert [x["id"] for x in at_day_3] == [r_old["id"]]
    assert at_day_3[0]["listener_term"] == "chị"

    at_day_54 = address_terms_at(conn, b_id, story_day=54)
    assert [x["id"] for x in at_day_54] == [r_old["id"]]

    at_day_55 = address_terms_at(conn, b_id, story_day=55)
    assert [x["id"] for x in at_day_55] == [r_new["id"]]
    assert at_day_55[0]["listener_term"] == "em"

    at_none = address_terms_at(conn, b_id, story_day=None)
    assert [x["id"] for x in at_none] == [r_new["id"]]

    # Đưa nhân vật vào thùng rác vẫn đổi tiếp được
    delete_character(conn, c_nu["id"])
    r_third = change_address_term(
        conn,
        r_new["id"],
        {
            "valid_from_day": 80,
            "self_term": "mình",
            "listener_term": "bà xã",
            "change_reason": "cưới nhau",
        },
    )
    assert r_third["valid_from_day"] == 80
    conn.close()


def test_address_term_change_validation_errors(tmp_path: Path):
    """Kiểm tra lỗi khi đổi xưng hô: hàng đã đóng, ngày đổi không sau ngày bắt đầu cũ, thiếu lý do."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách lỗi đổi xưng hô")["id"]
    c1 = create_character(conn, b_id, {"name": "Quân"})
    c2 = create_character(conn, b_id, {"name": "Thảo"})

    r1 = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "anh",
            "listener_term": "chị",
        },
    )

    # Thiếu hoặc rỗng lý do đổi
    for bad_reason in (None, "", "   ", 123):
        with pytest.raises(
            ValueError,
            match=r"^Cần ghi lý do đổi xưng hô\.$",
        ):
            change_address_term(
                conn,
                r1["id"],
                {
                    "valid_from_day": 10,
                    "self_term": "anh",
                    "listener_term": "em",
                    "change_reason": bad_reason,
                },
            )

    with pytest.raises(ValueError, match=r"^Lý do đổi tối đa 200 ký tự\.$"):
        change_address_term(
            conn,
            r1["id"],
            {
                "valid_from_day": 10,
                "self_term": "anh",
                "listener_term": "em",
                "change_reason": "a" * 201,
            },
        )

    for bad_day in (None, True, "10", 1.5):
        with pytest.raises(
            ValueError,
            match=rf"^Ngày truyện không hợp lệ: '{bad_day}'\.$",
        ):
            change_address_term(
                conn,
                r1["id"],
                {
                    "valid_from_day": bad_day,
                    "self_term": "anh",
                    "listener_term": "em",
                    "change_reason": "lý do",
                },
            )

    # Ngày 0 và số âm được nhận khi đổi xưng hô
    c3 = create_character(conn, b_id, {"name": "Lan"})
    for ok_day in (0, -1):
        r_tmp = create_address_term(
            conn,
            b_id,
            {
                "speaker_character_id": c1["id"],
                "listener_character_id": c3["id"],
                "self_term": "tôi",
                "listener_term": "cô",
            },
        )
        r_changed = change_address_term(
            conn,
            r_tmp["id"],
            {
                "valid_from_day": ok_day,
                "self_term": "ta",
                "listener_term": "ngươi",
                "change_reason": "lý do ngày <= 0",
            },
        )
        assert r_changed["valid_from_day"] == ok_day
        purge_address_term(conn, r_changed["id"])
        purge_address_term(conn, r_tmp["id"])

    # Đổi hợp lệ ở ngày 55 -> r1 đóng, r2 mở từ 55
    r2 = change_address_term(
        conn,
        r1["id"],
        {
            "valid_from_day": 55,
            "self_term": "anh",
            "listener_term": "em",
            "change_reason": "thành người yêu",
        },
    )

    # Đổi hàng đã đóng r1 -> lỗi
    with pytest.raises(
        ValueError,
        match=r"^Chỉ đổi được xưng hô đang dùng \(hàng chưa đóng\)\.$",
    ):
        change_address_term(
            conn,
            r1["id"],
            {
                "valid_from_day": 60,
                "self_term": "tôi",
                "listener_term": "em",
                "change_reason": "thử đổi lại",
            },
        )

    # Đổi r2 với ngày < 55 -> lỗi
    with pytest.raises(
        ValueError,
        match=r"^Ngày đổi không được trước ngày bắt đầu của xưng hô cũ\.$",
    ):
        change_address_term(
            conn,
            r2["id"],
            {
                "valid_from_day": 20,
                "self_term": "mình",
                "listener_term": "em",
                "change_reason": "ngày không hợp lệ",
            },
        )
    conn.close()


def test_address_term_purge_reopens_previous_or_keeps_closed(tmp_path: Path):
    """Xóa hẳn hàng mới vừa đổi -> hàng cũ mở lại; xóa hẳn hàng đã đóng -> không mở lại gì."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách hoàn tác đổi xưng hô")["id"]
    c1 = create_character(conn, b_id, {"name": "Quân"})
    c2 = create_character(conn, b_id, {"name": "Thảo"})

    r1 = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "anh",
            "listener_term": "chị",
            "from_chapter_number": 1,
        },
    )
    r2 = change_address_term(
        conn,
        r1["id"],
        {
            "valid_from_day": 55,
            "self_term": "anh",
            "listener_term": "em",
            "change_reason": "thành người yêu",
            "from_chapter_number": 12,
        },
    )

    # Xóa hẳn r2 (đang mở, valid_from_day=55) -> r1 tự mở lại (valid_to_day=None, to_chapter_number=None)
    purge_address_term(conn, r2["id"])
    rows_after_undo = list_address_terms(conn, b_id)
    assert len(rows_after_undo) == 1
    assert rows_after_undo[0]["id"] == r1["id"]
    assert rows_after_undo[0]["valid_to_day"] is None
    assert rows_after_undo[0]["to_chapter_number"] is None
    assert rows_after_undo[0]["from_chapter_number"] == 1

    # Đổi lại lần nữa sang r3 ở ngày 60, rồi xóa hẳn hàng đã đóng r1 -> r3 giữ nguyên, không mở lại gì
    r3 = change_address_term(
        conn,
        r1["id"],
        {
            "valid_from_day": 60,
            "self_term": "anh",
            "listener_term": "em",
            "change_reason": "thành người yêu",
            "from_chapter_number": 15,
        },
    )
    purge_address_term(conn, r1["id"])
    rows_after_purge_closed = list_address_terms(conn, b_id)
    assert len(rows_after_purge_closed) == 1
    assert rows_after_purge_closed[0]["id"] == r3["id"]
    assert rows_after_purge_closed[0]["valid_from_day"] == 60
    assert rows_after_purge_closed[0]["valid_to_day"] is None
    conn.close()


def test_address_term_at_filter_by_character_ids_and_trash(tmp_path: Path):
    """address_terms_at lọc theo character_ids (cả hai trong list) và tự bỏ hàng có nhân vật ở thùng rác."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách lọc gói ngữ cảnh xưng hô")["id"]
    c_chau = create_character(conn, b_id, {"name": "Ngọc"})
    c_ba = create_character(conn, b_id, {"name": "Bá Hiền"})
    c_ban = create_character(conn, b_id, {"name": "Khoa"})

    r_12 = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c_chau["id"],
            "listener_character_id": c_ba["id"],
            "self_term": "cháu",
            "listener_term": "bá",
        },
    )
    r_21 = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c_ba["id"],
            "listener_character_id": c_chau["id"],
            "self_term": "bá",
            "listener_term": "cháu",
        },
    )
    r_13 = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c_chau["id"],
            "listener_character_id": c_ban["id"],
            "self_term": "tớ",
            "listener_term": "cậu",
        },
    )

    # Chỉ chọn [c_chau, c_ba] -> chỉ trả r_12 và r_21, không trả r_13
    sub_rows = address_terms_at(
        conn, b_id, story_day=10, character_ids=[c_chau["id"], c_ba["id"]]
    )
    assert [x["id"] for x in sub_rows] == [r_12["id"], r_21["id"]]

    # Danh sách rỗng hoặc chỉ 1 nhân vật -> []
    assert address_terms_at(conn, b_id, story_day=10, character_ids=[]) == []
    assert (
        address_terms_at(
            conn, b_id, story_day=10, character_ids=[c_chau["id"]]
        )
        == []
    )

    # Đưa c_ba vào thùng rác -> r_12 và r_21 bị lọc bỏ khỏi address_terms_at, chỉ còn r_13
    delete_character(conn, c_ba["id"])
    active_rows = address_terms_at(conn, b_id, story_day=10)
    assert [x["id"] for x in active_rows] == [r_13["id"]]
    assert [x["id"] for x in address_terms_at(conn, b_id)] == [r_13["id"]]

    # list_address_terms (dùng cho màn quản lý) vẫn trả đủ 3 hàng; lấy lại c_ba thì address_terms_at có lại đủ 3
    assert len(list_address_terms(conn, b_id)) == 3
    undelete_character(conn, c_ba["id"])
    assert [x["id"] for x in address_terms_at(conn, b_id, story_day=10)] == [
        r_12["id"],
        r_13["id"],
        r_21["id"],
    ]
    conn.close()


def test_address_term_purge_character_and_purge_book(tmp_path: Path):
    """Xóa hẳn nhân vật gỡ mọi hàng xưng hô hai chiều của nhân vật đó; xóa hẳn sách xóa sạch address_term."""
    conn = open_database(tmp_path / "novelapp.db")
    b1_id = create_book(conn, "Sách 1")["id"]
    b2_id = create_book(conn, "Sách 2")["id"]

    c1 = create_character(conn, b1_id, {"name": "Ngọc"})
    c2 = create_character(conn, b1_id, {"name": "Bá Hiền"})
    c3 = create_character(conn, b1_id, {"name": "Khoa"})
    c_b2_a = create_character(conn, b2_id, {"name": "Minh"})
    c_b2_b = create_character(conn, b2_id, {"name": "Lan"})

    create_address_term(
        conn,
        b1_id,
        {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "cháu",
            "listener_term": "bá",
        },
    )
    create_address_term(
        conn,
        b1_id,
        {
            "speaker_character_id": c2["id"],
            "listener_character_id": c1["id"],
            "self_term": "bá",
            "listener_term": "cháu",
        },
    )
    r_keep = create_address_term(
        conn,
        b1_id,
        {
            "speaker_character_id": c1["id"],
            "listener_character_id": c3["id"],
            "self_term": "tớ",
            "listener_term": "cậu",
        },
    )
    create_address_term(
        conn,
        b2_id,
        {
            "speaker_character_id": c_b2_a["id"],
            "listener_character_id": c_b2_b["id"],
            "self_term": "anh",
            "listener_term": "em",
        },
    )

    # Xóa hẳn c2 -> 2 hàng có c2 (làm người nói và người nghe) mất, hàng c1->c3 còn
    delete_character(conn, c2["id"])
    purge_character(conn, c2["id"])
    remaining_b1 = list_address_terms(conn, b1_id)
    assert [x["id"] for x in remaining_b1] == [r_keep["id"]]
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    # Xóa hẳn sách 1 -> 0 hàng của sách 1 còn, sách 2 còn nguyên, foreign_key_check trống
    delete_book(conn, b1_id)
    purge_book(conn, b1_id)
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM address_term WHERE book_id = ?", (b1_id,)
        ).fetchone()[0]
        == 0
    )
    assert len(list_address_terms(conn, b2_id)) == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


def test_address_term_lookup_errors_all_six_functions(tmp_path: Path):
    """Kiểm tra LookupError đúng thông báo ở cả 6 hàm khi sách hoặc hàng xưng hô không tồn tại."""
    conn = open_database(tmp_path / "novelapp.db")

    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        list_address_terms(conn, 9999)
    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        create_address_term(
            conn,
            9999,
            {
                "speaker_character_id": 1,
                "listener_character_id": 2,
                "self_term": "cháu",
                "listener_term": "bá",
            },
        )
    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        address_terms_at(conn, 9999, story_day=1)

    with pytest.raises(
        LookupError, match=r"^Không tìm thấy xưng hô có id=9999\.$"
    ):
        update_address_term(conn, 9999, {"self_term": "con"})
    with pytest.raises(
        LookupError, match=r"^Không tìm thấy xưng hô có id=9999\.$"
    ):
        change_address_term(
            conn,
            9999,
            {
                "valid_from_day": 10,
                "self_term": "anh",
                "listener_term": "em",
                "change_reason": "lý do",
            },
        )
    with pytest.raises(
        LookupError, match=r"^Không tìm thấy xưng hô có id=9999\.$"
    ):
        purge_address_term(conn, 9999)

    conn.close()


def test_address_term_variants_defaults_and_roundtrip(tmp_path: Path):
    """Mặc định [], '', lưu và đọc lại dạng list, chuẩn hóa NFC và khoảng trắng."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách xưng hô biến thể")["id"]
    c1 = create_character(conn, b_id, {"name": "Cậu Khoa"})
    c2 = create_character(conn, b_id, {"name": "Cháu Tuấn"})

    # 1. Mặc định khi không truyền
    row_def = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "cậu",
            "listener_term": "cháu",
        },
    )
    assert row_def["self_term_variants"] == []
    assert row_def["listener_term_variants"] == []
    assert row_def["usage_note"] == ""

    # 2. Lưu với đầy đủ biến thể và ghi chú, có NFD và khoảng trắng
    nfd_tao = unicodedata.normalize("NFD", "tao")
    nfd_may = unicodedata.normalize("NFD", "mày")
    row_full = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c2["id"],
            "listener_character_id": c1["id"],
            "self_term": "cháu",
            "listener_term": "cậu",
            "self_term_variants": [f"  {nfd_tao}  "],
            "listener_term_variants": ["  Khoa ", f" {nfd_may} "],
            "usage_note": "  Gọi lúc giận dữ khi tranh luận.  ",
        },
    )
    assert row_full["self_term_variants"] == ["tao"]
    assert row_full["listener_term_variants"] == ["Khoa", "mày"]
    assert unicodedata.is_normalized("NFC", row_full["self_term_variants"][0])
    assert unicodedata.is_normalized("NFC", row_full["listener_term_variants"][1])
    assert row_full["usage_note"] == "Gọi lúc giận dữ khi tranh luận."

    # 3. Đọc lại qua list_address_terms và address_terms_at đều trả dạng list
    all_rows = list_address_terms(conn, b_id)
    assert len(all_rows) == 2
    for r in all_rows:
        assert isinstance(r["self_term_variants"], list)
        assert isinstance(r["listener_term_variants"], list)
        assert isinstance(r["usage_note"], str)

    at_rows = address_terms_at(conn, b_id)
    assert len(at_rows) == 2
    for r in at_rows:
        assert isinstance(r["self_term_variants"], list)
        assert isinstance(r["listener_term_variants"], list)

    conn.close()


def test_address_term_variants_validation_errors(tmp_path: Path):
    """Mỗi dòng trong bảng lỗi kiểm đúng từng thông báo lỗi."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách kiểm lỗi biến thể")["id"]
    c1 = create_character(conn, b_id, {"name": "Người A"})
    c2 = create_character(conn, b_id, {"name": "Người B"})

    base_payload = {
        "speaker_character_id": c1["id"],
        "listener_character_id": c2["id"],
        "self_term": "tôi",
        "listener_term": "bạn",
    }

    # 1. không phải list, phần tử không phải chuỗi hoặc rỗng
    for invalid_val in ("chuỗi", 123, None, [123], [""]):
        with pytest.raises(ValueError, match=r"^Cách xưng khác không hợp lệ\.$"):
            create_address_term(
                conn, b_id, {**base_payload, "self_term_variants": invalid_val}
            )
        with pytest.raises(ValueError, match=r"^Cách gọi khác không hợp lệ\.$"):
            create_address_term(
                conn, b_id, {**base_payload, "listener_term_variants": invalid_val}
            )

    # 2. > 10 phần tử
    over_10 = [f"t{i}" for i in range(11)]
    with pytest.raises(ValueError, match=r"^Tối đa 10 cách xưng khác\.$"):
        create_address_term(
            conn, b_id, {**base_payload, "self_term_variants": over_10}
        )
    with pytest.raises(ValueError, match=r"^Tối đa 10 cách gọi khác\.$"):
        create_address_term(
            conn, b_id, {**base_payload, "listener_term_variants": over_10}
        )

    # 3. một phần tử > 30 ký tự
    long_term = "a" * 31
    with pytest.raises(ValueError, match=r"^Mỗi cách xưng khác tối đa 30 ký tự\.$"):
        create_address_term(
            conn, b_id, {**base_payload, "self_term_variants": [long_term]}
        )
    with pytest.raises(ValueError, match=r"^Mỗi cách gọi khác tối đa 30 ký tự\.$"):
        create_address_term(
            conn, b_id, {**base_payload, "listener_term_variants": [long_term]}
        )

    # 4. trùng nhau hoặc trùng cách chính (so sánh casefold)
    # trùng cách chính
    with pytest.raises(ValueError, match=r"^Cách xưng khác bị trùng: 'Tôi'\.$"):
        create_address_term(
            conn, b_id, {**base_payload, "self_term_variants": ["Tôi"]}
        )
    with pytest.raises(ValueError, match=r"^Cách gọi khác bị trùng: 'Bạn'\.$"):
        create_address_term(
            conn, b_id, {**base_payload, "listener_term_variants": ["Bạn"]}
        )

    # trùng nhau trong danh sách
    with pytest.raises(ValueError, match=r"^Cách xưng khác bị trùng: 'tao'\.$"):
        create_address_term(
            conn, b_id, {**base_payload, "self_term_variants": ["Tao", "tao"]}
        )
    with pytest.raises(ValueError, match=r"^Cách gọi khác bị trùng: 'mày'\.$"):
        create_address_term(
            conn, b_id, {**base_payload, "listener_term_variants": ["Mày", "mày"]}
        )

    # 5. usage_note sai kiểu hoặc > 400
    for invalid_note in (123, ["ghi chú"], None):
        with pytest.raises(
            ValueError, match=r"^Ghi chú cách dùng tối đa 400 ký tự\.$"
        ):
            create_address_term(
                conn, b_id, {**base_payload, "usage_note": invalid_note}
            )
    with pytest.raises(
        ValueError, match=r"^Ghi chú cách dùng tối đa 400 ký tự\.$"
    ):
        create_address_term(
            conn, b_id, {**base_payload, "usage_note": "n" * 401}
        )
    ok_400 = create_address_term(
        conn,
        b_id,
        {
            **base_payload,
            "valid_from_day": 100,
            "usage_note": "n" * 400,
        },
    )
    assert len(ok_400["usage_note"]) == 400

    conn.close()


def test_address_term_variants_update_merged_duplicates(tmp_path: Path):
    """Sửa từng phần kiểm trùng cách chính theo giá trị sau khi gộp."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách kiểm gộp update")["id"]
    c1 = create_character(conn, b_id, {"name": "Cậu"})
    c2 = create_character(conn, b_id, {"name": "Cháu"})

    row = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "self_term": "cậu",
            "listener_term": "cháu",
            "self_term_variants": ["tao"],
            "listener_term_variants": ["Khoa", "cu", "mày"],
            "usage_note": "Ghi chú ban đầu",
        },
    )

    # 1. Sửa self_term thành 'tao' trong khi 'tao' đang trong self_term_variants -> lỗi
    with pytest.raises(ValueError, match=r"^Cách xưng khác bị trùng: 'tao'\.$"):
        update_address_term(conn, row["id"], {"self_term": "tao"})

    # 2. Sửa listener_term thành 'Khoa' trong khi 'Khoa' đang trong listener_term_variants -> lỗi
    with pytest.raises(ValueError, match=r"^Cách gọi khác bị trùng: 'Khoa'\.$"):
        update_address_term(conn, row["id"], {"listener_term": "Khoa"})

    # 3. Sửa listener_term_variants chứa 'cháu' trùng listener_term hiện tại -> lỗi
    with pytest.raises(ValueError, match=r"^Cách gọi khác bị trùng: 'cháu'\.$"):
        update_address_term(
            conn, row["id"], {"listener_term_variants": ["cháu", "cu"]}
        )

    # 4. Sửa hợp lệ: cập nhật các biến thể và ghi chú
    updated = update_address_term(
        conn,
        row["id"],
        {
            "self_term_variants": ["mình"],
            "listener_term_variants": ["bé"],
            "usage_note": "Đã đổi cách dùng.",
        },
    )
    assert updated["self_term_variants"] == ["mình"]
    assert updated["listener_term_variants"] == ["bé"]
    assert updated["usage_note"] == "Đã đổi cách dùng."

    conn.close()


def test_address_term_variants_change_with_and_without_keys(tmp_path: Path):
    """Đổi xưng hô mang theo hoặc không mang theo 3 khóa mới; address_terms_at theo ngày."""
    conn = open_database(tmp_path / "novelapp.db")
    b_id = create_book(conn, "Sách kiểm đổi xưng hô")["id"]
    c1 = create_character(conn, b_id, {"name": "Cậu Khoa"})
    c2 = create_character(conn, b_id, {"name": "Cháu Tuấn"})

    # Hàng ban đầu từ ngày 1
    row_1 = create_address_term(
        conn,
        b_id,
        {
            "speaker_character_id": c1["id"],
            "listener_character_id": c2["id"],
            "valid_from_day": 1,
            "self_term": "cậu",
            "listener_term": "cháu",
            "self_term_variants": ["tao"],
            "listener_term_variants": ["Khoa", "cu", "mày"],
            "usage_note": "Gọi thân mật trong nhà.",
        },
    )

    # 1. Đổi xưng hô KHÔNG mang theo 3 khóa -> hàng mới nhận [], [], ''
    row_2 = change_address_term(
        conn,
        row_1["id"],
        {
            "valid_from_day": 20,
            "self_term": "tôi",
            "listener_term": "anh",
            "change_reason": "bất hòa sau tranh chấp",
        },
    )
    assert row_2["self_term_variants"] == []
    assert row_2["listener_term_variants"] == []
    assert row_2["usage_note"] == ""

    # Hàng cũ còn nguyên
    old_rows = list_address_terms(conn, b_id)
    assert len(old_rows) == 2
    closed_term = [r for r in old_rows if r["id"] == row_1["id"]][0]
    assert closed_term["valid_to_day"] == 20
    assert closed_term["self_term_variants"] == ["tao"]
    assert closed_term["listener_term_variants"] == ["Khoa", "cu", "mày"]
    assert closed_term["usage_note"] == "Gọi thân mật trong nhà."

    # 2. Đổi xưng hô CÓ mang theo 3 khóa mới
    row_3 = change_address_term(
        conn,
        row_2["id"],
        {
            "valid_from_day": 50,
            "self_term": "cậu",
            "listener_term": "cháu",
            "self_term_variants": ["tao"],
            "listener_term_variants": ["Khoa"],
            "usage_note": "Làm hòa nhưng bớt suồng sã.",
            "change_reason": "hai cậu cháu làm hòa",
        },
    )
    assert row_3["self_term_variants"] == ["tao"]
    assert row_3["listener_term_variants"] == ["Khoa"]
    assert row_3["usage_note"] == "Làm hòa nhưng bớt suồng sã."

    # 3. Kiểm address_terms_at theo từng mốc ngày
    terms_day10 = address_terms_at(conn, b_id, story_day=10)
    assert len(terms_day10) == 1
    assert terms_day10[0]["id"] == row_1["id"]
    assert terms_day10[0]["self_term_variants"] == ["tao"]

    terms_day30 = address_terms_at(conn, b_id, story_day=30)
    assert len(terms_day30) == 1
    assert terms_day30[0]["id"] == row_2["id"]
    assert terms_day30[0]["self_term_variants"] == []

    terms_day60 = address_terms_at(conn, b_id, story_day=60)
    assert len(terms_day60) == 1
    assert terms_day60[0]["id"] == row_3["id"]
    assert terms_day60[0]["listener_term_variants"] == ["Khoa"]

    conn.close()


def test_story_event_constants_and_creation_defaults(tmp_path: Path):
    """Kiểm tra các hằng số và giá trị mặc định khi tạo sự kiện."""
    assert VALID_DAY_CERTAINTIES == frozenset({"exact", "approximate", "unknown"})
    assert VALID_TIMES_OF_DAY == frozenset({"morning", "noon", "afternoon", "evening", "night"})

    conn = open_database(tmp_path / "test_event_def.db")
    book = create_book(conn, "Truyện tình phố núi", "Mô tả")
    b_id = book["id"]

    # 1. Có story_day -> mặc định exact
    ev1 = create_story_event(
        conn,
        b_id,
        {
            "content": "Ngọc cãi nhau với bá Hiền ở bếp",
            "story_day": 10,
        },
    )
    assert ev1["content"] == "Ngọc cãi nhau với bá Hiền ở bếp"
    assert ev1["story_day"] == 10
    assert ev1["day_certainty"] == "exact"
    assert ev1["time_of_day"] is None
    assert ev1["chapter_id"] is None
    assert ev1["character_ids"] == []
    assert ev1["importance"] == 2
    assert ev1["deleted"] == 0

    # 2. Không có story_day -> mặc định unknown
    ev2 = create_story_event(
        conn,
        b_id,
        {
            "content": "Một sự kiện không rõ thời gian",
        },
    )
    assert ev2["story_day"] is None
    assert ev2["day_certainty"] == "unknown"
    conn.close()


def test_story_event_validation_errors(tmp_path: Path):
    """Kiểm tra bảng lỗi của story_event với regex đầy đủ."""
    conn = open_database(tmp_path / "test_event_val.db")
    book = create_book(conn, "Tiểu thuyết lỗi", "Mô tả")
    b_id = book["id"]
    other_book = create_book(conn, "Sách khác", "Mô tả")

    c1 = create_character(conn, b_id, {"name": "Ngọc"})
    c_other = create_character(conn, other_book["id"], {"name": "Người lạ"})
    c_del = create_character(conn, b_id, {"name": "Người cũ"})
    delete_character(conn, c_del["id"])

    chap = create_chapter(conn, b_id, "Chương 1")
    chap_other = create_chapter(conn, other_book["id"], "Chương lạ")
    chap_del = create_chapter(conn, b_id, "Chương bỏ")
    conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (chap_del["id"],))
    conn.commit()

    # dict không phải dict
    with pytest.raises(ValueError, match=r"^Dữ liệu sự kiện không hợp lệ\.$"):
        create_story_event(conn, b_id, "khong_phai_dict")  # type: ignore

    # khóa lạ
    with pytest.raises(ValueError, match=r"^Trường không hợp lệ trong sự kiện: 'la_lung'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "la_lung": 123})

    # content sai / rỗng / thiếu
    with pytest.raises(ValueError, match=r"^Nội dung sự kiện không được để trống\.$"):
        create_story_event(conn, b_id, {})
    with pytest.raises(ValueError, match=r"^Nội dung sự kiện không được để trống\.$"):
        create_story_event(conn, b_id, {"content": 123})
    with pytest.raises(ValueError, match=r"^Nội dung sự kiện không được để trống\.$"):
        create_story_event(conn, b_id, {"content": "   "})

    # content > 3000
    with pytest.raises(ValueError, match=r"^Nội dung sự kiện tối đa 3000 ký tự\.$"):
        create_story_event(conn, b_id, {"content": "a" * 3001})

    # story_day sai kiểu vẫn chặn; 0 và số âm được nhận
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: 'True'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "story_day": True})
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: '3'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "story_day": "3"})
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: '1\.5'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "story_day": 1.5})
    ev_zero = create_story_event(conn, b_id, {"content": "Ngày 0", "story_day": 0})
    assert ev_zero["story_day"] == 0
    ev_neg = create_story_event(conn, b_id, {"content": "Ngày âm", "story_day": -5})
    assert ev_neg["story_day"] == -5

    # day_certainty sai
    with pytest.raises(ValueError, match=r"^Độ chắc của ngày không hợp lệ: 'hoi_khoang'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "story_day": 1, "day_certainty": "hoi_khoang"})

    # unknown mà có ngày, hoặc exact/approximate mà không có ngày
    match_msg = r"^Sự kiện không rõ ngày thì để trống ngày truyện; có ngày truyện thì chọn \"chắc chắn\" hoặc \"khoảng\"\.$"
    with pytest.raises(ValueError, match=match_msg):
        create_story_event(conn, b_id, {"content": "Test", "story_day": 5, "day_certainty": "unknown"})
    with pytest.raises(ValueError, match=match_msg):
        create_story_event(conn, b_id, {"content": "Test", "story_day": None, "day_certainty": "exact"})
    with pytest.raises(ValueError, match=match_msg):
        create_story_event(conn, b_id, {"content": "Test", "story_day": None, "day_certainty": "approximate"})

    # time_of_day sai
    with pytest.raises(ValueError, match=r"^Buổi không hợp lệ: 'giua_dem'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "time_of_day": "giua_dem"})

    # chapter_id sai / chương sách khác / đã xóa
    with pytest.raises(ValueError, match=r"^Chương không hợp lệ: 'True'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "chapter_id": True})
    with pytest.raises(ValueError, match=r"^Chương không hợp lệ: '9999'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "chapter_id": 9999})
    with pytest.raises(ValueError, match=rf"^Chương không hợp lệ: '{chap_other['id']}'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "chapter_id": chap_other["id"]})
    with pytest.raises(ValueError, match=rf"^Chương không hợp lệ: '{chap_del['id']}'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "chapter_id": chap_del["id"]})

    # character_ids không phải list / phần tử sai / nhân vật sách khác / id mới là nhân vật đã xóa
    with pytest.raises(ValueError, match=r"^Nhân vật không hợp lệ: 'khong_phai_list'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "character_ids": "khong_phai_list"})
    with pytest.raises(ValueError, match=r"^Nhân vật không hợp lệ: 'True'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "character_ids": [True]})
    with pytest.raises(ValueError, match=r"^Nhân vật không hợp lệ: '3'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "character_ids": ["3"]})
    with pytest.raises(ValueError, match=r"^Nhân vật không hợp lệ: '0'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "character_ids": [0]})
    with pytest.raises(ValueError, match=rf"^Nhân vật không hợp lệ: '{c_other['id']}'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "character_ids": [c_other["id"]]})
    with pytest.raises(ValueError, match=rf"^Nhân vật không hợp lệ: '{c_del['id']}'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "character_ids": [c_del["id"]]})

    # character_ids trùng
    with pytest.raises(ValueError, match=rf"^Nhân vật bị lặp trong sự kiện: '{c1['id']}'\.$"):
        create_story_event(conn, b_id, {"content": "Test", "character_ids": [c1["id"], c1["id"]]})

    # importance sai
    with pytest.raises(ValueError, match=r"^Mức quan trọng phải là 1, 2 hoặc 3\.$"):
        create_story_event(conn, b_id, {"content": "Test", "importance": True})
    with pytest.raises(ValueError, match=r"^Mức quan trọng phải là 1, 2 hoặc 3\.$"):
        create_story_event(conn, b_id, {"content": "Test", "importance": 0})
    with pytest.raises(ValueError, match=r"^Mức quan trọng phải là 1, 2 hoặc 3\.$"):
        create_story_event(conn, b_id, {"content": "Test", "importance": 4})

    conn.close()


def test_story_event_content_nfc_and_trim(tmp_path: Path):
    """Kiểm tra chuẩn hóa NFC, cắt khoảng trắng và biên 3000 ký tự của nội dung sự kiện."""
    conn = open_database(tmp_path / "test_event_nfc.db")
    book = create_book(conn, "Sách thử NFC", "Mô tả")
    b_id = book["id"]

    nfd_text = unicodedata.normalize("NFD", "Hôm nay trời mưa to")
    padded = f"   {nfd_text}   \n\t"
    ev = create_story_event(conn, b_id, {"content": padded})
    assert ev["content"] == unicodedata.normalize("NFC", "Hôm nay trời mưa to")

    # Biên 3000 ký tự đạt
    text_3000 = "a" * 3000
    ev_3000 = create_story_event(conn, b_id, {"content": text_3000})
    assert len(ev_3000["content"]) == 3000

    conn.close()


def test_story_event_partial_update(tmp_path: Path):
    """Kiểm tra sửa từng phần sự kiện và ràng buộc ngày truyện - độ chắc."""
    conn = open_database(tmp_path / "test_event_update.db")
    book = create_book(conn, "Sách thử update", "Mô tả")
    b_id = book["id"]

    ev = create_story_event(conn, b_id, {"content": "Sự kiện ban đầu", "story_day": 14})
    assert ev["day_certainty"] == "exact"

    # Sửa dict rỗng -> không đổi
    ev_same = update_story_event(conn, ev["id"], {})
    assert ev_same["content"] == "Sự kiện ban đầu"

    # Sửa story_day = None mà không gửi day_certainty -> lỗi
    with pytest.raises(
        ValueError,
        match=r"^Sự kiện không rõ ngày thì để trống ngày truyện; có ngày truyện thì chọn \"chắc chắn\" hoặc \"khoảng\"\.$",
    ):
        update_story_event(conn, ev["id"], {"story_day": None})

    # Sửa kèm day_certainty = unknown -> thành công
    ev_updated = update_story_event(conn, ev["id"], {"story_day": None, "day_certainty": "unknown"})
    assert ev_updated["story_day"] is None
    assert ev_updated["day_certainty"] == "unknown"

    # Đang unknown, sửa story_day = 20 mà không gửi day_certainty -> lỗi
    with pytest.raises(
        ValueError,
        match=r"^Sự kiện không rõ ngày thì để trống ngày truyện; có ngày truyện thì chọn \"chắc chắn\" hoặc \"khoảng\"\.$",
    ):
        update_story_event(conn, ev["id"], {"story_day": 20})

    # Kèm day_certainty = approximate -> thành công
    ev_updated2 = update_story_event(conn, ev["id"], {"story_day": 20, "day_certainty": "approximate"})
    assert ev_updated2["story_day"] == 20
    assert ev_updated2["day_certainty"] == "approximate"

    conn.close()


def test_story_event_list_ordering(tmp_path: Path):
    """Kiểm tra thứ tự sắp xếp trong list_story_events: ngày None cuối, buổi None trước morning."""
    conn = open_database(tmp_path / "test_event_order.db")
    book = create_book(conn, "Sách kiểm xếp", "Mô tả")
    b_id = book["id"]

    # Tạo theo thứ tự xáo trộn
    e_none_day = create_story_event(conn, b_id, {"content": "Không rõ ngày"})
    e_d2 = create_story_event(conn, b_id, {"content": "Ngày 2 không buổi", "story_day": 2})
    e_d1_night = create_story_event(conn, b_id, {"content": "Ngày 1 đêm", "story_day": 1, "time_of_day": "night"})
    e_d1_morning = create_story_event(conn, b_id, {"content": "Ngày 1 sáng", "story_day": 1, "time_of_day": "morning"})
    e_d1_none = create_story_event(conn, b_id, {"content": "Ngày 1 không buổi", "story_day": 1})
    e_d1_noon = create_story_event(conn, b_id, {"content": "Ngày 1 trưa", "story_day": 1, "time_of_day": "noon"})
    e_d1_afternoon = create_story_event(conn, b_id, {"content": "Ngày 1 chiều", "story_day": 1, "time_of_day": "afternoon"})
    e_d1_evening = create_story_event(conn, b_id, {"content": "Ngày 1 tối", "story_day": 1, "time_of_day": "evening"})

    events = list_story_events(conn, b_id)
    ordered_ids = [e["id"] for e in events]
    expected_ids = [
        e_d1_none["id"],
        e_d1_morning["id"],
        e_d1_noon["id"],
        e_d1_afternoon["id"],
        e_d1_evening["id"],
        e_d1_night["id"],
        e_d2["id"],
        e_none_day["id"],
    ]
    assert ordered_ids == expected_ids
    conn.close()


def test_story_event_character_ids_in_trash_retention(tmp_path: Path):
    """Kiểm tra id nhân vật đã lưu giữ được khi nhân vật vào thùng rác, id mới đã xóa thì lỗi."""
    conn = open_database(tmp_path / "test_event_chars.db")
    book = create_book(conn, "Sách thử nhân vật", "Mô tả")
    b_id = book["id"]

    c1 = create_character(conn, b_id, {"name": "Ngọc"})
    c2 = create_character(conn, b_id, {"name": "Bá Hiền"})
    c3 = create_character(conn, b_id, {"name": "Khoa"})
    c4 = create_character(conn, b_id, {"name": "Tuấn"})

    ev = create_story_event(conn, b_id, {"content": "Gặp gỡ", "character_ids": [c1["id"], c2["id"]]})

    # Cho c1 vào thùng rác
    delete_character(conn, c1["id"])
    delete_character(conn, c4["id"])

    # Sửa sự kiện: giữ c1 (đã ở thùng rác), thêm c3 (chưa xóa) -> thành công
    updated = update_story_event(conn, ev["id"], {"character_ids": [c1["id"], c3["id"]]})
    assert updated["character_ids"] == [c1["id"], c3["id"]]

    # Sửa sự kiện khác: thêm c4 (mới đối với sự kiện này, nhưng đã bị xóa) -> lỗi
    with pytest.raises(ValueError, match=rf"^Nhân vật không hợp lệ: '{c4['id']}'\.$"):
        update_story_event(conn, ev["id"], {"character_ids": [c1["id"], c4["id"]]})

    conn.close()


def test_story_event_trash_lifecycle(tmp_path: Path):
    """Kiểm tra vòng đời thùng rác của sự kiện: xóa mềm, lấy lại, xóa hẳn."""
    conn = open_database(tmp_path / "test_event_trash.db")
    book = create_book(conn, "Sách kiểm thùng rác", "Mô tả")
    b_id = book["id"]

    ev = create_story_event(conn, b_id, {"content": "Sự kiện A", "story_day": 1})
    ev_id = ev["id"]

    # 1. Xóa mềm
    deleted = delete_story_event(conn, ev_id)
    assert deleted["deleted"] == 1
    # Gọi lại delete idempotent
    assert delete_story_event(conn, ev_id)["deleted"] == 1

    # Không hiện trong list mặc định, hiện khi include_deleted=True
    assert len(list_story_events(conn, b_id)) == 0
    assert len(list_story_events(conn, b_id, include_deleted=True)) == 1

    # Sửa sự kiện trong thùng rác -> được
    ev_edited = update_story_event(conn, ev_id, {"content": "Sự kiện A đã sửa trong thùng rác"})
    assert ev_edited["content"] == "Sự kiện A đã sửa trong thùng rác"

    # 2. Lấy lại
    undeleted = undelete_story_event(conn, ev_id)
    assert undeleted["deleted"] == 0
    # Gọi lại undelete idempotent
    assert undelete_story_event(conn, ev_id)["deleted"] == 0
    assert len(list_story_events(conn, b_id)) == 1

    # 3. Xóa hẳn chỉ khi deleted = 1
    with pytest.raises(ValueError, match=r"^Chỉ xóa hẳn được sự kiện đang ở thùng rác\.$"):
        purge_story_event(conn, ev_id)

    delete_story_event(conn, ev_id)
    purge_story_event(conn, ev_id)
    assert len(list_story_events(conn, b_id, include_deleted=True)) == 0

    conn.close()


def test_story_event_lookup_errors(tmp_path: Path):
    """Kiểm tra LookupError ở cả 6 hàm của story_event."""
    conn = open_database(tmp_path / "test_event_lookup.db")

    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        list_story_events(conn, 9999)

    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        create_story_event(conn, 9999, {"content": "Test"})

    with pytest.raises(LookupError, match=r"^Không tìm thấy sự kiện có id=9999\.$"):
        update_story_event(conn, 9999, {"content": "Test"})

    with pytest.raises(LookupError, match=r"^Không tìm thấy sự kiện có id=9999\.$"):
        delete_story_event(conn, 9999)

    with pytest.raises(LookupError, match=r"^Không tìm thấy sự kiện có id=9999\.$"):
        undelete_story_event(conn, 9999)

    with pytest.raises(LookupError, match=r"^Không tìm thấy sự kiện có id=9999\.$"):
        purge_story_event(conn, 9999)

    conn.close()


def test_calendar_mark_crud_and_ordering(tmp_path: Path):
    """Kiểm tra tạo, sửa, sắp xếp và xóa hẳn mốc lịch truyện."""
    conn = open_database(tmp_path / "test_cal_crud.db")
    book = create_book(conn, "Sách mốc lịch", "Mô tả")
    b_id = book["id"]

    m1 = create_calendar_mark(conn, b_id, {"story_day": 40, "label": "Tết Nguyên Đán"})
    m2 = create_calendar_mark(conn, b_id, {"story_day": 1, "label": "Khai giảng"})
    m3 = create_calendar_mark(conn, b_id, {"story_day": 15, "label": "Rằm Trung Thu"})

    marks = list_calendar_marks(conn, b_id)
    assert [m["story_day"] for m in marks] == [1, 15, 40]
    assert [m["label"] for m in marks] == ["Khai giảng", "Rằm Trung Thu", "Tết Nguyên Đán"]

    # Sửa từng phần
    updated = update_calendar_mark(conn, m2["id"], {"label": "Ngày đầu tiên đến trường"})
    assert updated["label"] == "Ngày đầu tiên đến trường"
    assert updated["story_day"] == 1

    # Sửa story_day
    updated_day = update_calendar_mark(conn, m2["id"], {"story_day": 2})
    assert updated_day["story_day"] == 2

    # Xóa hẳn
    purge_calendar_mark(conn, m2["id"])
    assert len(list_calendar_marks(conn, b_id)) == 2

    conn.close()


def test_calendar_mark_duplicates_and_validation_errors(tmp_path: Path):
    """Kiểm tra trùng ngày và các lỗi kiểm tra của mốc lịch."""
    conn = open_database(tmp_path / "test_cal_err.db")
    book = create_book(conn, "Sách lỗi mốc lịch", "Mô tả")
    b_id = book["id"]

    create_calendar_mark(conn, b_id, {"story_day": 5, "label": "Đi chợ phiên"})

    # Trùng ngày khi tạo
    with pytest.raises(ValueError, match=r"^Ngày 5 đã có mốc lịch\.$"):
        create_calendar_mark(conn, b_id, {"story_day": 5, "label": "Đi chợ khác"})

    m2 = create_calendar_mark(conn, b_id, {"story_day": 10, "label": "Lễ hội"})

    # Trùng ngày khi sửa
    with pytest.raises(ValueError, match=r"^Ngày 5 đã có mốc lịch\.$"):
        update_calendar_mark(conn, m2["id"], {"story_day": 5})

    # Sửa giữ nguyên ngày 10 -> được
    assert update_calendar_mark(conn, m2["id"], {"story_day": 10})["story_day"] == 10

    # dict không phải dict
    with pytest.raises(ValueError, match=r"^Dữ liệu mốc lịch không hợp lệ\.$"):
        create_calendar_mark(conn, b_id, "khong_phai_dict")  # type: ignore

    # Khóa lạ
    with pytest.raises(ValueError, match=r"^Trường không hợp lệ trong mốc lịch: 'bad'\.$"):
        create_calendar_mark(conn, b_id, {"story_day": 20, "label": "Tốt", "bad": 1})

    # story_day thiếu / sai kiểu vẫn chặn; 0 và số âm được nhận
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: 'None'\.$"):
        create_calendar_mark(conn, b_id, {"label": "Thiếu ngày"})
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: 'True'\.$"):
        create_calendar_mark(conn, b_id, {"story_day": True, "label": "Sai kiểu"})
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: '3'\.$"):
        create_calendar_mark(conn, b_id, {"story_day": "3", "label": "Sai kiểu"})
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: '1\.5'\.$"):
        create_calendar_mark(conn, b_id, {"story_day": 1.5, "label": "Sai kiểu"})
    cm_zero = create_calendar_mark(conn, b_id, {"story_day": 0, "label": "Số không"})
    assert cm_zero["story_day"] == 0
    cm_neg = create_calendar_mark(conn, b_id, {"story_day": -5, "label": "Số âm"})
    assert cm_neg["story_day"] == -5

    # label sai / rỗng / thiếu
    with pytest.raises(ValueError, match=r"^Nhãn mốc lịch không được để trống\.$"):
        create_calendar_mark(conn, b_id, {"story_day": 20})
    with pytest.raises(ValueError, match=r"^Nhãn mốc lịch không được để trống\.$"):
        create_calendar_mark(conn, b_id, {"story_day": 20, "label": "   "})
    with pytest.raises(ValueError, match=r"^Nhãn mốc lịch tối đa 100 ký tự\.$"):
        create_calendar_mark(conn, b_id, {"story_day": 20, "label": "x" * 101})

    # LookupError
    with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
        list_calendar_marks(conn, 9999)
    with pytest.raises(LookupError, match=r"^Không tìm thấy mốc lịch có id=9999\.$"):
        update_calendar_mark(conn, 9999, {"label": "Test"})
    with pytest.raises(LookupError, match=r"^Không tìm thấy mốc lịch có id=9999\.$"):
        purge_calendar_mark(conn, 9999)

    conn.close()


def test_relative_day_label_boundaries_and_rules():
    """Kiểm tra hàm relative_day_label với mọi mốc biên và quy tắc làm tròn."""
    f = relative_day_label
    # d = 0, 1, 2, 3, 6
    assert f(10, 10) == "hôm nay"
    assert f(9, 10) == "hôm qua"
    assert f(8, 10) == "hôm kia"
    assert f(7, 10) == "ba hôm trước"
    assert f(6, 10) == "bốn hôm trước"
    assert f(5, 10) == "năm hôm trước"
    assert f(4, 10) == "sáu hôm trước"

    # d = 7, 10
    assert f(3, 10) == "khoảng một tuần trước"
    assert f(0 + 1, 10 + 1) == "khoảng một tuần trước"  # d = 10 (11 - 1 = 10)

    # d = 11, 17
    assert f(1, 12) == "khoảng 2 tuần trước"   # d = 11
    assert f(1, 18) == "khoảng 2 tuần trước"   # d = 17

    # d = 18, 24
    assert f(1, 19) == "khoảng 3 tuần trước"   # d = 18
    assert f(1, 25) == "khoảng 3 tuần trước"   # d = 24

    # d = 25, 44
    assert f(1, 26) == "khoảng một tháng trước"  # d = 25
    assert f(1, 45) == "khoảng một tháng trước"  # d = 44

    # d = 45, 74, 75, 334
    assert f(1, 46) == "khoảng 2 tháng trước"    # d = 45
    assert f(1, 75) == "khoảng 2 tháng trước"    # d = 74
    assert f(1, 76) == "khoảng 3 tháng trước"    # d = 75
    assert f(1, 335) == "khoảng 11 tháng trước"  # d = 334

    # d = 335, 547, 548, 730
    assert f(1, 336) == "khoảng một năm trước"   # d = 335
    assert f(1, 548) == "khoảng một năm trước"   # d = 547
    assert f(1, 549) == "khoảng 2 năm trước"     # d = 548
    assert f(1, 731) == "khoảng 2 năm trước"     # d = 730


def test_relative_day_label_errors_and_ten_chapters_same_day(tmp_path: Path):
    """Kiểm tra lỗi của relative_day_label và ca 10 chương cùng một ngày."""
    f = relative_day_label

    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: 'True'\.$"):
        f(True, 10)  # type: ignore
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: '3'\.$"):
        f("3", 10)  # type: ignore
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: '1\.5'\.$"):
        f(1.5, 10)  # type: ignore
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: 'True'\.$"):
        f(10, True)  # type: ignore
    assert f(0, 10) == "khoảng một tuần trước"
    assert f(-2, 0) == "hôm kia"
    with pytest.raises(ValueError, match=r"^Ngày sự kiện không được sau ngày đang xét\.$"):
        f(10, 0)
    with pytest.raises(ValueError, match=r"^Ngày sự kiện không được sau ngày đang xét\.$"):
        f(15, 14)

    # Ca 10 chương cùng một ngày story_day_start = 15, sự kiện ngày 14
    conn = open_database(tmp_path / "test_ten_chaps.db")
    book = create_book(conn, "Truyện dài 10 chương", "Mô tả")
    b_id = book["id"]

    created_chaps = []
    for i in range(1, 11):
        chap = create_chapter(conn, b_id, f"Chương {i}")
        updated = update_chapter_story_days(conn, chap["id"], story_day_start=15, story_day_end=15)
        created_chaps.append(updated)

    for ch in created_chaps:
        assert f(14, ch["story_day_start"]) == "hôm qua"

    conn.close()


def test_backward_story_days_cases(tmp_path: Path):
    """Kiểm tra phát hiện ngày lùi theo ví dụ bước 4: mơ/hồi tưởng, chương không ngày, chương đã xóa."""
    conn = open_database(tmp_path / "test_backward.db")
    book = create_book(conn, "Sách kiểm ngày lùi", "Mô tả")
    b_id = book["id"]

    # Chương 1 ngày 3, chương 2 ngày 5, chương 3 ngày 4 (main)
    c1 = create_chapter(conn, b_id, "Chương 1")
    update_chapter_story_days(conn, c1["id"], 3, 3)

    c2 = create_chapter(conn, b_id, "Chương 2")
    update_chapter_story_days(conn, c2["id"], 5, 5)

    c3 = create_chapter(conn, b_id, "Chương 3")
    update_chapter_story_days(conn, c3["id"], 4, 4)

    backwards = find_backward_story_days(conn, b_id)
    assert len(backwards) == 1
    assert backwards[0] == {
        "chapter_id": c3["id"],
        "chapter_number": c3["number"],
        "story_day_start": 4,
        "previous_chapter_number": c2["number"],
        "previous_story_day_start": 5,
    }

    # Nếu chương 3 là dream_or_flashback -> không báo
    update_chapter_context(conn, c3["id"], {"story_layer": "dream_or_flashback"})
    assert find_backward_story_days(conn, b_id) == []

    # Thêm chương 4 ngày 6 -> so với chương 2 (ngày 5) không lùi
    c4 = create_chapter(conn, b_id, "Chương 4")
    update_chapter_story_days(conn, c4["id"], 6, 6)
    assert find_backward_story_days(conn, b_id) == []

    # Chương không có ngày bị bỏ qua
    c5 = create_chapter(conn, b_id, "Chương 5")  # story_day_start = None
    c6 = create_chapter(conn, b_id, "Chương 6")
    update_chapter_story_days(conn, c6["id"], 2, 2)  # lùi so với chương 4 (ngày 6)
    backwards2 = find_backward_story_days(conn, b_id)
    assert len(backwards2) == 1
    assert backwards2[0]["chapter_number"] == c6["number"]
    assert backwards2[0]["previous_chapter_number"] == c4["number"]

    # Chương có deleted=1 bị bỏ qua
    conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (c6["id"],))
    conn.commit()
    assert find_backward_story_days(conn, b_id) == []

    conn.close()


def test_backward_story_days_multiple_chapters_same_day_no_backward(tmp_path: Path):
    """Nhiều chương cùng một ngày thì không tính là lùi."""
    conn = open_database(tmp_path / "test_backward_same.db")
    book = create_book(conn, "Sách cùng ngày", "Mô tả")
    b_id = book["id"]

    for i in range(1, 4):
        ch = create_chapter(conn, b_id, f"Chương {i}")
        update_chapter_story_days(conn, ch["id"], 10, 10)

    assert find_backward_story_days(conn, b_id) == []
    conn.close()


def test_chapter_story_days_update_and_validation(tmp_path: Path):
    """Kiểm tra cập nhật ngày truyện của chương và bảng lỗi bước 5."""
    conn = open_database(tmp_path / "test_chap_days.db")
    book = create_book(conn, "Sách kiểm ngày chương", "Mô tả")
    b_id = book["id"]
    chap = create_chapter(conn, b_id, "Chương 1")
    ch_id = chap["id"]

    # Ghi ngày hợp lệ
    res = update_chapter_story_days(conn, ch_id, 5, 8)
    assert res["story_day_start"] == 5
    assert res["story_day_end"] == 8

    # Một ngày: start = end
    res_same = update_chapter_story_days(conn, ch_id, 7, 7)
    assert res_same["story_day_start"] == 7
    assert res_same["story_day_end"] == 7

    # Xóa về None
    res_none = update_chapter_story_days(conn, ch_id, None, None)
    assert res_none["story_day_start"] is None
    assert res_none["story_day_end"] is None

    # Sửa được chương có deleted=1 (dữ liệu cũ)
    conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch_id,))
    conn.commit()
    res_trash = update_chapter_story_days(conn, ch_id, 10, 12)
    assert res_trash["story_day_start"] == 10

    # LookupError
    with pytest.raises(LookupError, match=r"^Không tìm thấy chương có id=9999\.$"):
        update_chapter_story_days(conn, 9999, 1, 2)

    # Lỗi kiểm tra giá trị (sai kiểu vẫn chặn; 0 và số âm được nhận)
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: 'True'\.$"):
        update_chapter_story_days(conn, ch_id, True, 2)  # type: ignore
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: '1\.5'\.$"):
        update_chapter_story_days(conn, ch_id, 1.5, 2)  # type: ignore
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: 'True'\.$"):
        update_chapter_story_days(conn, ch_id, 1, True)  # type: ignore
    with pytest.raises(ValueError, match=r"^Ngày truyện không hợp lệ: '2'\.$"):
        update_chapter_story_days(conn, ch_id, 1, "2")  # type: ignore
    res_zero = update_chapter_story_days(conn, ch_id, 0, 2)
    assert res_zero["story_day_start"] == 0
    assert res_zero["story_day_end"] == 2
    res_neg = update_chapter_story_days(conn, ch_id, -5, 0)
    assert res_neg["story_day_start"] == -5
    assert res_neg["story_day_end"] == 0

    # có ngày kết thúc mà không có ngày bắt đầu
    with pytest.raises(ValueError, match=r"^Cần ghi ngày bắt đầu của chương trước ngày kết thúc\.$"):
        update_chapter_story_days(conn, ch_id, None, 5)

    # story_day_end < story_day_start
    with pytest.raises(ValueError, match=r"^Ngày kết thúc của chương không được trước ngày bắt đầu\.$"):
        update_chapter_story_days(conn, ch_id, 10, 9)

    conn.close()


def test_cascade_purge_character_chapter_and_book(tmp_path: Path):
    """Kiểm tra xóa hẳn nhân vật, chương và sách có ảnh hưởng đúng đến story_event và calendar_mark."""
    conn = open_database(tmp_path / "test_cascade.db")
    book = create_book(conn, "Sách kiểm cascade", "Mô tả")
    b_id = book["id"]

    c1 = create_character(conn, b_id, {"name": "Ngọc"})
    c2 = create_character(conn, b_id, {"name": "Hiền"})
    c1_id, c2_id = c1["id"], c2["id"]

    chap = create_chapter(conn, b_id, "Chương 1")
    chap_id = chap["id"]

    ev1 = create_story_event(
        conn,
        b_id,
        {
            "content": "Sự kiện 1",
            "chapter_id": chap_id,
            "character_ids": [c1_id, c2_id],
        },
    )
    ev2 = create_story_event(
        conn,
        b_id,
        {
            "content": "Sự kiện 2 trong thùng rác",
            "character_ids": [c1_id],
        },
    )
    delete_story_event(conn, ev2["id"])

    mark = create_calendar_mark(conn, b_id, {"story_day": 1, "label": "Ngày khai mạc"})

    # 1. Xóa hẳn c1 -> id c1 mất khỏi character_ids của cả ev1 và ev2 (kể cả sự kiện ở thùng rác)
    delete_character(conn, c1_id)
    purge_character(conn, c1_id)

    ev1_reloaded = list_story_events(conn, b_id)[0]
    assert ev1_reloaded["character_ids"] == [c2_id]

    ev2_reloaded = list_story_events(conn, b_id, include_deleted=True)
    ev2_item = [e for e in ev2_reloaded if e["id"] == ev2["id"]][0]
    assert ev2_item["character_ids"] == []

    # 2. Xóa hẳn chương -> sự kiện gắn chương cũng bị xóa hẳn
    purge_chapter(conn, chap_id)

    assert list_story_events(conn, b_id) == []
    ev2_after_chap = list_story_events(conn, b_id, include_deleted=True)
    assert [e["id"] for e in ev2_after_chap] == [ev2["id"]]

    # 3. Xóa hẳn sách có sự kiện + mốc lịch -> thành công, 0 hàng còn, foreign_key_check trống
    delete_book(conn, b_id)
    purge_book(conn, b_id)

    assert conn.execute("SELECT COUNT(*) FROM story_event").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM calendar_mark").fetchone()[0] == 0
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    conn.close()





