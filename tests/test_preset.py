"""Bộ kiểm thử đơn vị cho app/preset/ (preset chung, theo sách, gộp và bảy công tắc)."""

import re
import unicodedata

import pytest

from app.context_pack import DEFAULT_CONTEXT_BUDGET_CHARS
from app.preset import (
    AVAILABLE_SWITCHES,
    DEFAULT_PRESET,
    VALID_REFINE_UNITS,
    VALID_WRITING_STEP_ROLES,
    get_effective_preset,
    get_preset,
    is_switch_on,
    update_preset,
)
from app.storage import create_book, delete_book, open_database, purge_book


def _open_mem_db(tmp_path):
    return open_database(tmp_path / "preset_test.db")


def test_preset_default_when_empty(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        effective = get_effective_preset(conn)
        assert effective == DEFAULT_PRESET
        assert len(effective) == 29
        assert effective["role_temperatures"] == {
            "summarize": 0.2,
            "update_state": 0.2,
            "consolidate": 0.2,
        }
        assert effective["looks_absent_chapters"] == 10
        assert effective["event_retire_after_chapters"] == 20
        assert effective["brief_text_chars"] == 48000
        assert effective["brief_card_chars"] == 90000
        assert effective["auto_refine"] is True
        assert effective["refine_unit"] == "chapter"
        assert effective["plot_density"] == "balanced"
        assert effective["candidate_caps"] == {
            "total_chars": 230000,
            "state_rows_per_person": 60,
            "recent_chapters": 9,
            "shared_past": 120,
            "per_linked_item": 90,
            "same_place": 60,
            "per_recall_query": 45,
            "recent_absence": 90,
        }

        res = get_preset(conn)
        assert res["book_id"] is None
        assert res["config_json"] == {}
        assert res["effective_preset"] == DEFAULT_PRESET
    finally:
        conn.close()


def test_preset_book_overrides_global_exact_example(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        b1 = create_book(conn, "Sách 1")
        b2 = create_book(conn, "Sách 2")
        update_preset(
            conn,
            None,
            {
                "chapter_length_words": 2500,
                "brief_enabled": False,
                "role_models": {"outline": "flash"},
                "context_budget_chars": {"draft": 20000},
            },
        )
        update_preset(
            conn,
            b1["id"],
            {
                "style_note": "Gần lời nói thường.",
                "refine_unit": "segment",
                "role_models": {"draft": "pro"},
            },
        )

        eff1 = get_effective_preset(conn, b1["id"])
        assert eff1 == {
            "chapter_length_words": 2500,
            "style_note": "Gần lời nói thường.",
            "auto_refine": True,
            "brief_enabled": False,
            "refine_unit": "segment",
            "lexicon_reduplicative_enabled": True,
            "lexicon_idiom_enabled": True,
            "knowledge_tracking_enabled": True,
            "update_state_enabled": True,
            "extra_role_prompts": {},
            "custom_notes": "",
            "role_models": {"outline": "flash", "draft": "pro"},
            "context_budget_chars": {
                "outline": 110000,
                "brief": 366000,
                "draft": 20000,
                "refine": 110000,
                "summarize": 30000,
                "update_state": 132000,
                "plan_unit": 170000,
                "consolidate": 120000,
            },
            "candidate_caps": dict(DEFAULT_PRESET["candidate_caps"]),
            "plot_thread_limits": dict(DEFAULT_PRESET["plot_thread_limits"]),
            "foreshadow_limits": dict(DEFAULT_PRESET["foreshadow_limits"]),
            "parallel_scene_limits": dict(DEFAULT_PRESET["parallel_scene_limits"]),
            "looks_absent_chapters": 10,
            "event_retire_after_chapters": 20,
            "brief_text_chars": 48000,
            "brief_card_chars": 90000,
            "plot_density": "balanced",
            "recall_min_match_score": 0.20,
            "recall_chapter_decay": 0.02,
            "rule_switches": {},
            "role_temperatures": {"summarize": 0.2, "update_state": 0.2, "consolidate": 0.2},
            "role_max_output_tokens": {},
            "role_reasoning_efforts": {},
            "role_fallback_models": {},
        }

        eff_global = get_effective_preset(conn)
        assert eff_global["style_note"] == ""
        assert eff_global["refine_unit"] == "chapter"
        assert eff_global["role_models"] == {"outline": "flash"}

        eff2 = get_effective_preset(conn, b2["id"])
        assert eff2 == eff_global
    finally:
        conn.close()


def test_preset_role_table_merge_context_budget(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        b1 = create_book(conn, "Sách 1")
        update_preset(conn, None, {"context_budget_chars": {"draft": 22000}})
        update_preset(conn, b1["id"], {"context_budget_chars": {"outline": 30000}})

        eff = get_effective_preset(conn, b1["id"])
        assert eff["context_budget_chars"] == {
            "outline": 30000,
            "brief": 366000,
            "draft": 22000,
            "refine": 110000,
            "summarize": 30000,
            "update_state": 132000,
            "plan_unit": 170000,
            "consolidate": 120000,
        }
    finally:
        conn.close()


def test_preset_book_removes_override_key_reverts_to_global(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        b1 = create_book(conn, "Sách 1")
        update_preset(conn, None, {"chapter_length_words": 4000})
        update_preset(
            conn,
            b1["id"],
            {"chapter_length_words": 6000, "style_note": "Ngắn gọn"},
        )
        assert get_effective_preset(conn, b1["id"])["chapter_length_words"] == 6000

        update_preset(conn, b1["id"], {"style_note": "Ngắn gọn"})
        eff = get_effective_preset(conn, b1["id"])
        assert eff["chapter_length_words"] == 4000
        assert eff["style_note"] == "Ngắn gọn"
    finally:
        conn.close()


def test_preset_extra_role_prompts_empty_string_overrides_global(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        b1 = create_book(conn, "Sách 1")
        update_preset(
            conn,
            None,
            {"extra_role_prompts": {"draft": "Viết chậm rãi.", "outline": "Rõ ý."}},
        )
        update_preset(conn, b1["id"], {"extra_role_prompts": {"draft": ""}})

        eff = get_effective_preset(conn, b1["id"])
        assert eff["extra_role_prompts"] == {"draft": "", "outline": "Rõ ý."}
    finally:
        conn.close()


def test_preset_global_single_row_after_multiple_updates(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        update_preset(conn, None, {"chapter_length_words": 2000})
        update_preset(conn, None, {"chapter_length_words": 2500})
        update_preset(conn, None, {"chapter_length_words": 3500})

        count = conn.execute(
            "SELECT COUNT(*) FROM preset WHERE book_id IS NULL"
        ).fetchone()[0]
        assert count == 1
        assert get_effective_preset(conn)["chapter_length_words"] == 3500
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("payload", "expected_msg"),
    [
        ("not-a-dict", "Thiết lập sẵn không hợp lệ."),
        ([1, 2], "Thiết lập sẵn không hợp lệ."),
        ({"critic_enabled": False}, "Khóa không hợp lệ trong thiết lập sẵn: 'critic_enabled'."),
        ({"unknown_key": 1}, "Khóa không hợp lệ trong thiết lập sẵn: 'unknown_key'."),
        (
            {"chapter_length_words": True},
            "Độ dài chương phải là số nguyên từ 500 đến 20000 từ.",
        ),
        (
            {"chapter_length_words": 499},
            "Độ dài chương phải là số nguyên từ 500 đến 20000 từ.",
        ),
        (
            {"chapter_length_words": 20001},
            "Độ dài chương phải là số nguyên từ 500 đến 20000 từ.",
        ),
        ({"style_note": 123}, "Mô tả văn phong phải là chữ, tối đa 1000 ký tự."),
        ({"style_note": "a" * 1001}, "Mô tả văn phong phải là chữ, tối đa 1000 ký tự."),
        ({"brief_enabled": 1}, "Giá trị bật/tắt không hợp lệ: 'brief_enabled'."),
        (
            {"update_state_enabled": "true"},
            "Giá trị bật/tắt không hợp lệ: 'update_state_enabled'.",
        ),
        ({"refine_unit": "Chapter"}, "Cách sửa văn không hợp lệ: 'Chapter'."),
        ({"refine_unit": " chapter"}, "Cách sửa văn không hợp lệ: ' chapter'."),
        ({"refine_unit": "paragraph"}, "Cách sửa văn không hợp lệ: 'paragraph'."),
        ({"refine_unit": None}, "Cách sửa văn không hợp lệ: 'None'."),
        ({"extra_role_prompts": "abc"}, "Lời dặn bổ sung phải là bảng theo vai."),
        ({"role_models": ["flash"]}, "Model cho từng vai phải là bảng theo vai."),
        ({"context_budget_chars": 10000}, "Ngân sách gói ngữ cảnh phải là bảng theo vai."),
        ({"extra_role_prompts": {"one_pass": "x"}}, "Vai không hợp lệ: 'one_pass'."),
        ({"extra_role_prompts": {"critic": "x"}}, "Vai không hợp lệ: 'critic'."),
        ({"extra_role_prompts": {"abc": "x"}}, "Vai không hợp lệ: 'abc'."),
        ({"role_models": {"critic": "flash"}}, "Vai không hợp lệ: 'critic'."),
        ({"context_budget_chars": {"critic": 20000}}, "Vai không hợp lệ: 'critic'."),
        (
            {"extra_role_prompts": {"draft": 123}},
            "Lời dặn bổ sung cho vai 'draft' phải là chữ, tối đa 4000 ký tự.",
        ),
        (
            {"extra_role_prompts": {"draft": "a" * 4001}},
            "Lời dặn bổ sung cho vai 'draft' phải là chữ, tối đa 4000 ký tự.",
        ),
        ({"custom_notes": 999}, "Ghi chú tùy chỉnh phải là chữ, tối đa 4000 ký tự."),
        ({"custom_notes": "b" * 4001}, "Ghi chú tùy chỉnh phải là chữ, tối đa 4000 ký tự."),
        ({"role_models": {"draft": "  "}}, "Tên model cho vai 'draft' không hợp lệ."),
        ({"role_models": {"draft": 123}}, "Tên model cho vai 'draft' không hợp lệ."),
        ({"role_models": {"draft": "m" * 201}}, "Tên model cho vai 'draft' không hợp lệ."),
        (
            {"context_budget_chars": {"draft": 999}},
            "Ngân sách gói ngữ cảnh không hợp lệ: '999'.",
        ),
        (
            {"context_budget_chars": {"draft": True}},
            "Ngân sách gói ngữ cảnh không hợp lệ: 'True'.",
        ),
        (
            {"context_budget_chars": {"draft": 500001}},
            "Ngân sách gói ngữ cảnh không hợp lệ: '500001'.",
        ),
        (
            {"role_temperatures": {"draft": True}},
            "Nhiệt độ phải là số từ 0 đến 2, hoặc để trống.",
        ),
        (
            {"role_temperatures": {"draft": -0.1}},
            "Nhiệt độ phải là số từ 0 đến 2, hoặc để trống.",
        ),
        (
            {"role_temperatures": {"draft": 2.5}},
            "Nhiệt độ phải là số từ 0 đến 2, hoặc để trống.",
        ),
        (
            {"role_temperatures": {"draft": "1.0"}},
            "Nhiệt độ phải là số từ 0 đến 2, hoặc để trống.",
        ),
        (
            {"temperature": 0.5},
            "Khóa không hợp lệ trong thiết lập sẵn: 'temperature'.",
        ),
    ],
)
def test_preset_validation_errors_and_no_db_mutation(tmp_path, payload, expected_msg):
    conn = _open_mem_db(tmp_path)
    try:
        update_preset(conn, None, {"chapter_length_words": 2800})
        before = get_preset(conn)

        with pytest.raises(ValueError, match=f"^{re.escape(expected_msg)}$"):
            update_preset(conn, None, payload)

        after = get_preset(conn)
        assert after == before
    finally:
        conn.close()


def test_preset_positive_boundaries(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        update_preset(
            conn,
            None,
            {
                "chapter_length_words": 500,
                "role_temperatures": {"draft": 0},
                "context_budget_chars": {"draft": 1000},
                "style_note": "x" * 1000,
                "refine_unit": "segment",
            },
        )
        eff1 = get_effective_preset(conn)
        assert eff1["chapter_length_words"] == 500
        assert eff1["role_temperatures"]["draft"] == 0.0
        assert isinstance(eff1["role_temperatures"]["draft"], float)
        assert eff1["context_budget_chars"]["draft"] == 1000
        assert len(eff1["style_note"]) == 1000
        assert eff1["refine_unit"] == "segment"

        update_preset(
            conn,
            None,
            {
                "chapter_length_words": 20000,
                "role_temperatures": {"draft": 2},
                "context_budget_chars": {"draft": 500000},
            },
        )
        eff2 = get_effective_preset(conn)
        assert eff2["chapter_length_words"] == 20000
        assert eff2["role_temperatures"]["draft"] == 2.0
        assert eff2["context_budget_chars"]["draft"] == 500000
    finally:
        conn.close()


def test_preset_temperature_int_to_float_and_none(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        res1 = update_preset(conn, None, {"role_temperatures": {"draft": 1}})
        assert res1["config_json"]["role_temperatures"]["draft"] == 1.0
        assert isinstance(res1["config_json"]["role_temperatures"]["draft"], float)
        assert res1["effective_preset"]["role_temperatures"]["draft"] == 1.0

        res2 = update_preset(conn, None, {"role_temperatures": {"draft": None}})
        assert res2["config_json"]["role_temperatures"]["draft"] is None
        assert res2["effective_preset"]["role_temperatures"]["draft"] is None
    finally:
        conn.close()


def test_preset_text_trimmed_and_nfc_normalized(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        nfd_text = unicodedata.normalize("NFD", "  Văn phong Tiếng Việt  ")
        nfc_expected = "Văn phong Tiếng Việt"
        res = update_preset(
            conn,
            None,
            {
                "style_note": nfd_text,
                "custom_notes": nfd_text,
                "extra_role_prompts": {"draft": nfd_text},
                "role_models": {"draft": "  gemini-pro  "},
            },
        )
        cfg = res["config_json"]
        assert cfg["style_note"] == nfc_expected
        assert unicodedata.is_normalized("NFC", cfg["style_note"])
        assert cfg["custom_notes"] == nfc_expected
        assert cfg["extra_role_prompts"]["draft"] == nfc_expected
        assert cfg["role_models"]["draft"] == "gemini-pro"
    finally:
        conn.close()


def test_preset_returns_deep_copy(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        update_preset(conn, None, {"role_models": {"draft": "flash"}})
        eff = get_effective_preset(conn)
        eff["role_models"]["x"] = "y"
        eff["context_budget_chars"]["draft"] = 1

        eff_again = get_effective_preset(conn)
        assert "x" not in eff_again["role_models"]
        assert eff_again["context_budget_chars"]["draft"] == DEFAULT_CONTEXT_BUDGET_CHARS["draft"]
        assert DEFAULT_PRESET["context_budget_chars"] == DEFAULT_CONTEXT_BUDGET_CHARS
    finally:
        conn.close()


def test_preset_is_switch_on_empty_available_switches(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        assert AVAILABLE_SWITCHES == frozenset(
            {"auto_refine", "brief_enabled", "update_state_enabled"}
        )
        preset_all_on = get_effective_preset(conn)
        unavailable_switches = [
            "lexicon_reduplicative_enabled",
            "lexicon_idiom_enabled",
            "knowledge_tracking_enabled",
        ]
        for sw in unavailable_switches:
            preset_all_on[sw] = True
            assert is_switch_on(preset_all_on, sw) is False
        assert is_switch_on(preset_all_on, "auto_refine") is True
        preset_all_on["auto_refine"] = False
        assert is_switch_on(preset_all_on, "auto_refine") is False
        assert is_switch_on(preset_all_on, "brief_enabled") is True
        preset_all_on["brief_enabled"] = False
        assert is_switch_on(preset_all_on, "brief_enabled") is False
        assert is_switch_on(preset_all_on, "update_state_enabled") is True
    finally:
        conn.close()


def test_preset_is_switch_on_with_monkeypatched_available(tmp_path, monkeypatch):
    conn = _open_mem_db(tmp_path)
    try:
        preset_all_on = get_effective_preset(conn)
        monkeypatch.setattr(
            "app.preset.preset.AVAILABLE_SWITCHES",
            frozenset({"brief_enabled"}),
        )
        assert is_switch_on(preset_all_on, "brief_enabled") is True
        preset_all_on["brief_enabled"] = False
        assert is_switch_on(preset_all_on, "brief_enabled") is False
        assert is_switch_on(preset_all_on, "auto_refine") is False
    finally:
        conn.close()


def test_preset_is_switch_on_invalid_switch_raises(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        preset_all_on = get_effective_preset(conn)
        for invalid_sw in ("refine_unit", "critic_enabled", "abc"):
            with pytest.raises(
                ValueError,
                match=f"^Công tắc không hợp lệ: '{invalid_sw}'\\.$",
            ):
                is_switch_on(preset_all_on, invalid_sw)
    finally:
        conn.close()


def test_preset_book_not_found_raises_lookup_error(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        for fn in (get_preset, get_effective_preset):
            with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
                fn(conn, 9999)
        with pytest.raises(LookupError, match=r"^Không tìm thấy sách có id=9999\.$"):
            update_preset(conn, 9999, {})
    finally:
        conn.close()


def test_preset_invalid_book_id_raises_value_error(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        with pytest.raises(ValueError, match=r"^Mã sách không hợp lệ: 'True'\.$"):
            get_preset(conn, True)
    finally:
        conn.close()


def test_preset_trashed_book_can_be_updated(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        b1 = create_book(conn, "Sách thùng rác")
        delete_book(conn, b1["id"])
        res = update_preset(conn, b1["id"], {"chapter_length_words": 1500})
        assert res["effective_preset"]["chapter_length_words"] == 1500
    finally:
        conn.close()


def test_preset_purge_book_removes_book_preset_keeps_global(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        b1 = create_book(conn, "Sách xóa hẳn")
        update_preset(conn, None, {"chapter_length_words": 2600})
        update_preset(conn, b1["id"], {"chapter_length_words": 4500})

        delete_book(conn, b1["id"])
        purge_book(conn, b1["id"])

        book_rows = conn.execute(
            "SELECT COUNT(*) FROM preset WHERE book_id = ?",
            (b1["id"],),
        ).fetchone()[0]
        global_rows = conn.execute(
            "SELECT COUNT(*) FROM preset WHERE book_id IS NULL"
        ).fetchone()[0]
        assert book_rows == 0
        assert global_rows == 1
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_preset_constants_sets():
    assert VALID_WRITING_STEP_ROLES == frozenset(
        {
            "outline",
            "brief",
            "draft",
            "hint_select",
            "refine",
            "summarize",
            "update_state",
            "consolidate",
            "plan_unit",
            "quick_chat",
            "card_suggest",
            "story_questions",
            "story_directions",
            "setting_suggest",
        }
    )
    assert VALID_REFINE_UNITS == frozenset({"chapter", "segment", "patch"})


def test_preset_candidate_caps_merge_and_validation(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        b1 = create_book(conn, "Sách candidate_caps")
        update_preset(conn, None, {"candidate_caps": {"recent_chapters": 5}})
        update_preset(conn, b1["id"], {"candidate_caps": {"total_chars": 150000}})

        eff = get_effective_preset(conn, b1["id"])
        assert eff["candidate_caps"] == {
            "total_chars": 150000,
            "state_rows_per_person": 60,
            "recent_chapters": 5,
            "shared_past": 120,
            "per_linked_item": 90,
            "same_place": 60,
            "per_recall_query": 45,
            "recent_absence": 90,
        }

        # Đảm bảo bản trả về là deep copy
        eff["candidate_caps"]["total_chars"] = 1234
        assert get_effective_preset(conn, b1["id"])["candidate_caps"]["total_chars"] == 150000

        # Biên hợp lệ
        update_preset(
            conn,
            b1["id"],
            {"candidate_caps": {"total_chars": 1000, "shared_past": 1}},
        )
        update_preset(
            conn,
            b1["id"],
            {"candidate_caps": {"total_chars": 1000000, "shared_past": 10000}},
        )

        # Ca lỗi: sai kiểu, khóa lạ, bool, ngoài khoảng
        invalid_payloads = [
            "not-a-dict",
            {"unknown_cap": 10},
            {"total_chars": True},
            {"shared_past": False},
            {"total_chars": 999},
            {"total_chars": 1000001},
            {"state_rows_per_person": 0},
            {"recent_chapters": 10001},
            {"per_recall_query": "5"},
        ]
        for bad_caps in invalid_payloads:
            with pytest.raises(ValueError):
                update_preset(conn, b1["id"], {"candidate_caps": bad_caps})
    finally:
        conn.close()


def test_preset_looks_absent_chapters_validation(tmp_path):
    conn = _open_mem_db(tmp_path)
    try:
        assert DEFAULT_PRESET["looks_absent_chapters"] == 10
        assert get_effective_preset(conn)["looks_absent_chapters"] == 10

        b1 = create_book(conn, "Sách vắng mặt")
        for valid_val in (1, 15, 1000):
            res = update_preset(conn, b1["id"], {"looks_absent_chapters": valid_val})
            assert res["effective_preset"]["looks_absent_chapters"] == valid_val

        for invalid_val in (True, False, 0, -1, 1001, "10", 10.5, None):
            with pytest.raises(ValueError):
                update_preset(conn, b1["id"], {"looks_absent_chapters": invalid_val})
    finally:
        conn.close()


def test_preset_brief_card_chars_and_brief_budget(tmp_path):
    """GD6-NV09b: brief_card_chars mặc định 90000, khoảng 1000..500000; DEFAULT_CONTEXT_BUDGET_CHARS['brief'] == 366000."""
    assert DEFAULT_PRESET["brief_card_chars"] == 90000
    assert DEFAULT_CONTEXT_BUDGET_CHARS["brief"] == 366000

    conn = _open_mem_db(tmp_path)
    try:
        b1 = create_book(conn, "Sách trần thẻ brief")
        expected_err = "Trần phần thẻ nhân vật của bản giao phải là số nguyên từ 1000 đến 500000."
        for bad_val in (999, 500001, True, False, "90000", 90000.5):
            with pytest.raises(ValueError, match=re.escape(expected_err)):
                update_preset(conn, b1["id"], {"brief_card_chars": bad_val})

        eff_min = update_preset(conn, b1["id"], {"brief_card_chars": 1000})["effective_preset"]
        assert eff_min["brief_card_chars"] == 1000

        eff_max = update_preset(conn, b1["id"], {"brief_card_chars": 500000})["effective_preset"]
        assert eff_max["brief_card_chars"] == 500000
    finally:
        conn.close()
