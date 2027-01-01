"""Bộ kiểm thử đơn vị gói ngữ cảnh (app/context_pack)."""

from pathlib import Path
import re
import sqlite3
from typing import Any

import pytest

from app.context_pack import (
    ContextBudgetError,
    DEFAULT_CONTEXT_BUDGET_CHARS,
    VALID_CONTEXT_PACK_ROLES,
    build_context_pack,
)
import app.context_pack.builder as builder_module
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    change_address_term,
    create_address_term,
    create_calendar_mark,
    create_character,
    create_fixed_fact,
    create_foreshadow,
    create_lore_entry,
    create_story_event,
    delete_character,
    delete_fixed_fact,
    delete_story_event,
    update_chapter_context,
    update_setting_profile,
)

_EXPECTED_SAMPLE_DRAFT_TEXT = """## Bối cảnh
- Văn hóa: Việt Nam
- Thời đại: Thời nay
- Luật thế giới: Như đời thật
- Chương 3: Cãi nhau
- Ngày truyện: ngày 15, Tết
- Nơi chốn: bếp nhà bá Hiền
- Không khí: Riêng tư

## Ngôi kể
Ngôi thứ ba, theo một nhân vật: Ngọc

## Sự thật cố định (không được làm trái)
- Ngọc 24 tuổi, là cháu ruột của bác Hùng.
- Bá Hiền là vợ bác Hùng.

## Nhân vật có mặt
- Ngọc (tên khác: Bé Ngọc): Giới tính: Nữ; Tuổi: 24; Vốn sống và cách thể hiện: nói nhanh
- Bá Hiền: Giới tính: Nữ
- Khoa: Giới tính: Nam

## Xưng hô
- Ngọc ↔ Bá Hiền: Ngọc xưng cháu, gọi bá | Bá Hiền xưng bá, gọi cháu (khác: con)
  Ghi chú (Bá Hiền → Ngọc): gọi con khi dỗ dành
- Khoa → Ngọc: Khoa xưng em, gọi chị

## Sổ thiết lập
- Làng Đông: làng ven sông, có chợ phiên mùng 5

## Sự kiện gần
- hôm qua (ngày 14), buổi tối: Cả nhà ăn cơm, Khoa làm đổ canh. [Khoa]
- khoảng ngày 2: Ngọc gặp lại Khoa. [Ngọc, Khoa]
- không rõ ngày (chương 1): Bá Hiền giấu chuyện bán đất. [Bá Hiền]

## Tóm tắt chương gần
- Chương 2 (Bữa cơm): Cả nhà ăn cơm tối.
- Chương 1 (Về quê): Ngọc về quê ăn Tết.

## Đoạn cuối chương 2
Bá Hiền dọn mâm. Khoa lau tay vào áo."""


def _make_sample_book(tmp_path: Path) -> tuple[sqlite3.Connection, dict[str, Any]]:
    """Dựng bộ dữ liệu mẫu 'Nhà bá Hiền' theo đúng mô tả ở mục 5 bước 6."""
    conn = open_database(tmp_path / "sample_context_pack.db")
    book = create_book(conn, "Nhà bá Hiền")
    book_id = int(book["id"])

    # Ghi hồ sơ trước khi tạo nhân vật để mở giọng vùng southern
    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
            "narrative_pov": "third_limited",
        },
    )

    # Tạo 4 nhân vật theo thứ tự id 1, 2, 3, 4
    c_ngoc = create_character(
        conn,
        book_id,
        {
            "name": "Ngọc",
            "aliases": ["Bé Ngọc"],
            "gender": "female",
            "age": 24,
            "generation": "young_adult",
            "core_json": {"knowledge_voice": "nói nhanh"},
            "notes": "bí mật: định bỏ việc",
        },
    )
    c_ba_hien = create_character(
        conn,
        book_id,
        {
            "name": "Bá Hiền",
            "gender": "female",
            "generation": "middle_aged",
        },
    )
    c_khoa = create_character(
        conn,
        book_id,
        {
            "name": "Khoa",
            "gender": "male",
            "generation": "teen",
        },
    )
    c_lan = create_character(
        conn,
        book_id,
        {
            "name": "Lan",
        },
    )
    assert [c_ngoc["id"], c_ba_hien["id"], c_khoa["id"], c_lan["id"]] == [1, 2, 3, 4]

    # Ghi lại hồ sơ với pov_character_id = Ngọc
    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
            "narrative_pov": "third_limited",
            "pov_character_id": c_ngoc["id"],
        },
    )

    # Sự thật cố định
    create_fixed_fact(conn, book_id, "Ngọc 24 tuổi, là cháu ruột của bác Hùng.")
    create_fixed_fact(conn, book_id, "Bá Hiền là vợ bác Hùng.")
    f3 = create_fixed_fact(conn, book_id, "Sự thật thứ ba đã xóa.")
    delete_fixed_fact(conn, int(f3["id"]))

    # Chương 1, 2, 3
    ch1 = create_chapter(conn, book_id, "Về quê")
    update_chapter_story_days(conn, int(ch1["id"]), 1, 2)
    conn.execute(
        "UPDATE chapter SET summary = ? WHERE id = ?",
        ("Ngọc về quê ăn Tết.", int(ch1["id"])),
    )

    ch2 = create_chapter(conn, book_id, "Bữa cơm")
    update_chapter_story_days(conn, int(ch2["id"]), 14, None)
    conn.execute(
        "UPDATE chapter SET summary = ? WHERE id = ?",
        ("Cả nhà ăn cơm tối.", int(ch2["id"])),
    )
    conn.commit()
    save_chapter_content(
        conn,
        int(ch2["id"]),
        "Bá Hiền dọn mâm. Khoa lau tay vào áo.",
    )

    ch3 = create_chapter(conn, book_id, "Cãi nhau")
    update_chapter_story_days(conn, int(ch3["id"]), 15, 15)
    update_chapter_context(
        conn,
        int(ch3["id"]),
        {
            "location": "bếp nhà bá Hiền",
            "present_character_ids": [1, 2, 3, 4],
            "tone": "private",
        },
    )

    # Xóa mềm Lan sau khi đã lưu bối cảnh chương 3
    delete_character(conn, int(c_lan["id"]))

    # Mốc lịch
    create_calendar_mark(conn, book_id, {"story_day": 15, "label": "Tết"})

    # Xưng hô
    at_ngoc_bh = create_address_term(
        conn,
        book_id,
        {
            "speaker_character_id": 1,
            "listener_character_id": 2,
            "self_term": "cháu",
            "listener_term": "bá",
        },
    )
    create_address_term(
        conn,
        book_id,
        {
            "speaker_character_id": 2,
            "listener_character_id": 1,
            "self_term": "bá",
            "listener_term": "cháu",
            "listener_term_variants": ["con"],
            "usage_note": "gọi con khi dỗ dành",
        },
    )
    create_address_term(
        conn,
        book_id,
        {
            "speaker_character_id": 3,
            "listener_character_id": 1,
            "self_term": "em",
            "listener_term": "chị",
        },
    )

    # Sự kiện
    create_story_event(
        conn,
        book_id,
        {
            "chapter_id": int(ch2["id"]),
            "story_day": 14,
            "day_certainty": "exact",
            "time_of_day": "evening",
            "content": "Cả nhà ăn cơm, Khoa làm đổ canh.",
            "character_ids": [3],
        },
    )
    create_story_event(
        conn,
        book_id,
        {
            "chapter_id": int(ch1["id"]),
            "story_day": 2,
            "day_certainty": "approximate",
            "content": "Ngọc gặp lại Khoa.",
            "character_ids": [1, 3],
        },
    )
    create_story_event(
        conn,
        book_id,
        {
            "chapter_id": int(ch1["id"]),
            "story_day": None,
            "day_certainty": "unknown",
            "content": "Bá Hiền giấu chuyện bán đất.",
            "character_ids": [2],
        },
    )
    create_story_event(
        conn,
        book_id,
        {
            "chapter_id": int(ch3["id"]),
            "story_day": 15,
            "day_certainty": "exact",
            "content": "Ngọc cãi bá.",
            "character_ids": [1, 2],
        },
    )
    e5 = create_story_event(
        conn,
        book_id,
        {
            "story_day": 13,
            "day_certainty": "exact",
            "content": "Sự kiện đã xóa.",
        },
    )
    delete_story_event(conn, int(e5["id"]))

    # Sổ thiết lập
    create_lore_entry(
        conn,
        book_id,
        {
            "title": "Làng Đông",
            "content": "làng ven sông, có chợ phiên mùng 5",
            "always_include": True,
        },
    )
    create_lore_entry(
        conn,
        book_id,
        {
            "title": "Chợ huyện",
            "content": "không luôn đưa vào",
            "always_include": False,
        },
    )

    # Phục bút
    create_foreshadow(
        conn,
        book_id,
        {
            "content": "Mảnh đất sau nhà",
            "status": "open",
            "long_running": True,
            "planted_chapter_number": 1,
        },
    )
    create_foreshadow(
        conn,
        book_id,
        {
            "content": "Chiếc chìa khóa đồng",
            "status": "open",
            "long_running": False,
            "planted_chapter_number": 1,
        },
    )

    info = {
        "book_id": book_id,
        "ch1_id": int(ch1["id"]),
        "ch2_id": int(ch2["id"]),
        "ch3_id": int(ch3["id"]),
        "at_ngoc_bh_id": int(at_ngoc_bh["id"]),
    }
    return conn, info


def test_context_pack_sample_draft_and_outline_exact_text(tmp_path: Path) -> None:
    """Gói mẫu draft và outline khớp từng ký tự với đáp án thiết kế."""
    conn, info = _make_sample_book(tmp_path)
    try:
        res_draft = build_context_pack(
            conn,
            info["ch3_id"],
            "draft",
            budget_chars=100000,
        )
        assert res_draft["role"] == "draft"
        assert res_draft["budget_chars"] == 100000
        assert res_draft["text"] == _EXPECTED_SAMPLE_DRAFT_TEXT
        assert "## Phục bút cần nhớ" not in res_draft["text"]
        assert res_draft["total_chars"] == len(_EXPECTED_SAMPLE_DRAFT_TEXT)

        res_outline = build_context_pack(
            conn,
            info["ch3_id"],
            "outline",
            budget_chars=100000,
        )
        assert res_outline["role"] == "outline"
        outline_sec_names = [s["section"] for s in res_outline["sections"]]
        assert outline_sec_names == [
            "plot_density",
            "setting_clauses",
            "fixed_facts",
            "narrative_pov",
            "lore_entries",
            "lore_index",
            "previous_arc_summary",
            "plot_position",
            "current_arc_summary",
            "chapter_one_lines",
            "chapter_summaries",
            "plot_threads",
            "foreshadows",
            "characters",
            "main_pair_attitudes",
            "story_facts",
            "now",
            "parallel_scene",
            "direction",
        ]
        assert "## Câu dặn bối cảnh" in res_outline["text"]
        assert "## Ngôi kể\nNgôi thứ ba, theo một nhân vật: C-1 Ngọc" in res_outline["text"]
        assert "- C-1 Ngọc (tên khác: Bé Ngọc):" in res_outline["text"]
        assert "## Bây giờ\n- Chương này: chương 3 — Cãi nhau\n- Chương trước kết thúc ở: ngày 14" in res_outline["text"]
        assert "## Xưng hô" not in res_outline["text"]
        assert "## Sự kiện gần" not in res_outline["text"]
        assert "## Phục bút cần nhớ" not in res_outline["text"]
        assert "## Đoạn cuối chương" not in res_outline["text"]
    finally:
        conn.close()


def test_context_pack_sample_sections_structure_and_char_invariant(
    tmp_path: Path,
) -> None:
    """Kiểm 12 phần tử sections của gói mẫu draft, thứ tự bước 4 và đẳng thức ký tự."""
    conn, info = _make_sample_book(tmp_path)
    try:
        res = build_context_pack(
            conn,
            info["ch3_id"],
            "draft",
            budget_chars=100000,
        )
        sections = res["sections"]
        assert len(sections) == 11
        expected_order = [
            "setting_profile",
            "narrative_pov",
            "fixed_facts",
            "address_terms",
            "outline",
            "address_term_variants",
            "characters",
            "story_events",
            "chapter_summaries",
            "previous_chapter_tail",
            "lore_entries",
        ]
        assert [s["section"] for s in sections] == expected_order

        for s in sections[:5]:
            assert s["required"] is True
        for s in sections[5:]:
            assert s["required"] is False
        for s in sections:
            assert s["truncated"] is False
            assert s["dropped_items"] == 0

        sec_by_name = {s["section"]: s for s in sections}
        expected_fixed_block = (
            "## Sự thật cố định (không được làm trái)\n"
            "- Ngọc 24 tuổi, là cháu ruột của bác Hùng.\n"
            "- Bá Hiền là vợ bác Hùng."
        )
        assert sec_by_name["fixed_facts"]["chars"] == len(expected_fixed_block)
        assert sec_by_name["address_term_variants"]["chars"] > 0
        assert sec_by_name["outline"]["chars"] == 0

        num_blocks = len(res["text"].split("\n\n"))
        assert (
            sum(s["chars"] for s in sections) + 2 * (num_blocks - 1)
            == res["total_chars"]
        )
    finally:
        conn.close()


def test_context_pack_budget_exact_required_and_under_required_error(
    tmp_path: Path,
) -> None:
    """Ngân sách bằng đúng required_chars thì giữ trọn phần bắt buộc; thiếu 1 ký tự thì báo ContextBudgetError."""
    conn, info = _make_sample_book(tmp_path)
    try:
        full_pack = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=100000
        )
        sec_map = {s["section"]: s for s in full_pack["sections"]}
        req_blocks = [
            sec_map["setting_profile"]["chars"],
            sec_map["narrative_pov"]["chars"],
            sec_map["fixed_facts"]["chars"],
            sec_map["address_terms"]["chars"],
        ]
        required_chars = sum(req_blocks) + 2 * (len(req_blocks) - 1)
        fixed_fact_chars = sec_map["fixed_facts"]["chars"]

        exact_pack = build_context_pack(
            conn,
            info["ch3_id"],
            "draft",
            budget_chars=required_chars,
        )
        assert exact_pack["total_chars"] == required_chars
        assert exact_pack["total_chars"] <= exact_pack["budget_chars"]
        for s in exact_pack["sections"]:
            if s["required"]:
                assert s["truncated"] is False
                assert s["dropped_items"] == 0
            else:
                assert s["truncated"] is True
                assert s["dropped_items"] >= 1
                assert s["chars"] == 0

        expected_msg = (
            f"Phần bắt buộc của gói ngữ cảnh dài {required_chars} ký tự, "
            f"vượt ngân sách {required_chars - 1} ký tự. "
            f"Sự thật cố định chiếm {fixed_fact_chars} ký tự — "
            f"hãy rút gọn danh sách sự thật cố định."
        )
        with pytest.raises(
            ContextBudgetError,
            match=f"^{re.escape(expected_msg)}$",
        ) as exc_info:
            build_context_pack(
                conn,
                info["ch3_id"],
                "draft",
                budget_chars=required_chars - 1,
            )
        err = exc_info.value
        assert err.required_chars == required_chars
        assert err.budget_chars == required_chars - 1
        assert err.fixed_fact_chars == fixed_fact_chars
    finally:
        conn.close()


def test_context_pack_budget_partial_events_drops_subsequent_sections(
    tmp_path: Path,
) -> None:
    """Ngân sách vừa đủ cho cách khác + ghi chú + nhân vật + 1 sự kiện -> cắt sự kiện, bỏ hết phần sau."""
    conn, info = _make_sample_book(tmp_path)
    try:
        full_pack = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=100000
        )
        sec_map = {s["section"]: s for s in full_pack["sections"]}
        req_chars = (
            sec_map["setting_profile"]["chars"]
            + sec_map["narrative_pov"]["chars"]
            + sec_map["fixed_facts"]["chars"]
            + sec_map["address_terms"]["chars"]
            + 2 * 3
        )
        variant_chars = sec_map["address_term_variants"]["chars"]
        char_block_chars = sec_map["characters"]["chars"]
        one_event_block = (
            "## Sự kiện gần\n"
            "- hôm qua (ngày 14), buổi tối: Cả nhà ăn cơm, Khoa làm đổ canh. [Khoa]"
        )
        budget = (
            req_chars
            + variant_chars
            + (char_block_chars + 2)
            + (len(one_event_block) + 2)
        )

        pack = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=budget
        )
        assert pack["total_chars"] == budget
        assert pack["total_chars"] <= pack["budget_chars"]

        p_sec = {s["section"]: s for s in pack["sections"]}
        assert p_sec["address_term_variants"]["truncated"] is False
        assert p_sec["characters"]["truncated"] is False
        assert p_sec["story_events"]["truncated"] is True
        assert p_sec["story_events"]["dropped_items"] == 2
        assert p_sec["story_events"]["chars"] == len(one_event_block)

        for dropped_sec, expected_dropped in (
            ("chapter_summaries", 2),
            ("previous_chapter_tail", 1),
            ("lore_entries", 1),
        ):
            assert p_sec[dropped_sec]["chars"] == 0
            assert p_sec[dropped_sec]["truncated"] is True
            assert p_sec[dropped_sec]["dropped_items"] == expected_dropped
    finally:
        conn.close()


def test_context_pack_budget_missing_one_char_for_address_variants(
    tmp_path: Path,
) -> None:
    """Ngân sách thiếu 1 ký tự cho cách khác + ghi chú -> giữ nguyên bản chính xưng hô, bỏ biến thể và mọi phần sau."""
    conn, info = _make_sample_book(tmp_path)
    try:
        full_pack = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=100000
        )
        sec_map = {s["section"]: s for s in full_pack["sections"]}
        req_chars = (
            sec_map["setting_profile"]["chars"]
            + sec_map["narrative_pov"]["chars"]
            + sec_map["fixed_facts"]["chars"]
            + sec_map["address_terms"]["chars"]
            + 2 * 3
        )
        variant_chars = sec_map["address_term_variants"]["chars"]
        budget = req_chars + variant_chars - 1

        pack = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=budget
        )
        assert pack["total_chars"] == req_chars
        assert pack["total_chars"] <= pack["budget_chars"]
        assert (
            "- Ngọc ↔ Bá Hiền: Ngọc xưng cháu, gọi bá | Bá Hiền xưng bá, gọi cháu\n"
            "- Khoa → Ngọc: Khoa xưng em, gọi chị"
        ) in pack["text"]
        assert "(khác: con)" not in pack["text"]
        assert "Ghi chú" not in pack["text"]

        p_sec = {s["section"]: s for s in pack["sections"]}
        assert p_sec["address_term_variants"]["chars"] == 0
        assert p_sec["address_term_variants"]["truncated"] is True
        assert p_sec["address_term_variants"]["dropped_items"] == 1
        assert p_sec["characters"]["truncated"] is True
        assert p_sec["characters"]["dropped_items"] == 3
    finally:
        conn.close()


def test_context_pack_outline_filtering_and_extra_speaking_character(
    tmp_path: Path,
) -> None:
    """Có outline: lọc cặp xưng hô theo dàn ý, thêm khối Dàn ý đã duyệt và nhân vật nói chưa có mặt."""
    conn, info = _make_sample_book(tmp_path)
    try:
        outline_input = {
            "text": "  Ngọc cãi bá.  ",
            "speaking_pairs": [[2, 1], [1, 2]],
        }
        pack = build_context_pack(
            conn,
            info["ch3_id"],
            "draft",
            outline=outline_input,
            budget_chars=100000,
        )
        assert "- Khoa → Ngọc" not in pack["text"]
        assert (
            "## Xưng hô\n"
            "- Ngọc ↔ Bá Hiền: Ngọc xưng cháu, gọi bá | Bá Hiền xưng bá, gọi cháu (khác: con)\n"
            "  Ghi chú (Bá Hiền → Ngọc): gọi con khi dỗ dành"
        ) in pack["text"]
        assert pack["text"].endswith("\n\n## Dàn ý đã duyệt\nNgọc cãi bá.")

        # Bỏ Khoa (id=3) khỏi present_character_ids nhưng cho Khoa nói với Ngọc trong speaking_pairs
        update_chapter_context(
            conn,
            info["ch3_id"],
            {
                "location": "bếp nhà bá Hiền",
                "present_character_ids": [2, 1],
                "tone": "private",
            },
        )
        pack2 = build_context_pack(
            conn,
            info["ch3_id"],
            "draft",
            outline={
                "text": "Khoa hỏi chị Ngọc.",
                "speaking_pairs": [[3, 1]],
            },
            budget_chars=100000,
        )
        expected_char_block = (
            "## Nhân vật có mặt\n"
            "- Bá Hiền: Giới tính: Nữ\n"
            "- Ngọc (tên khác: Bé Ngọc): Giới tính: Nữ; Tuổi: 24; Vốn sống và cách thể hiện: nói nhanh\n"
            "- Khoa: Giới tính: Nam"
        )
        assert expected_char_block in pack2["text"]
    finally:
        conn.close()


def test_context_pack_validation_role_chapter_and_budget_errors(
    tmp_path: Path,
) -> None:
    """Kiểm lỗi bước 1 cho role, chapter_id (kể cả chương ở thùng rác vẫn xem được) và budget_chars."""
    conn, info = _make_sample_book(tmp_path)
    try:
        for bad_role in ("critic", "", None, 123):
            with pytest.raises(
                ValueError,
                match=f"^{re.escape(f'Vai không hợp lệ: {chr(39)}{bad_role}{chr(39)}.')}$",
            ):
                build_context_pack(conn, info["ch3_id"], bad_role)  # type: ignore[arg-type]

        with pytest.raises(
            LookupError,
            match=r"^Không tìm thấy chương có id=9999\.$",
        ):
            build_context_pack(conn, 9999, "draft")

        for bad_budget in (0, -10, True, False, "18000"):
            with pytest.raises(
                ValueError,
                match=f"^{re.escape(f'Ngân sách gói ngữ cảnh không hợp lệ: {chr(39)}{bad_budget}{chr(39)}.')}$",
            ):
                build_context_pack(
                    conn,
                    info["ch3_id"],
                    "draft",
                    budget_chars=bad_budget,  # type: ignore[arg-type]
                )

        # Chương đang có deleted=1 vẫn dựng được gói ngữ cảnh
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (info["ch3_id"],))
        conn.commit()
        trashed_pack = build_context_pack(conn, info["ch3_id"], "outline")
        assert "## Bây giờ" in trashed_pack["text"]
    finally:
        conn.close()


def test_context_pack_validation_outline_structure_and_text_errors(
    tmp_path: Path,
) -> None:
    """Kiểm lỗi bước 1 cho outline khi role='outline', không phải dict, khóa lạ, thiếu khóa, text rỗng."""
    conn, info = _make_sample_book(tmp_path)
    try:
        with pytest.raises(
            ValueError,
            match=r"^Bước dàn ý chưa có dàn ý để đưa vào\.$",
        ):
            build_context_pack(
                conn,
                info["ch3_id"],
                "outline",
                outline={"text": "A", "speaking_pairs": []},
            )

        for non_dict in ("chuỗi", [1, 2], 42):
            with pytest.raises(
                ValueError,
                match=r"^Dàn ý không hợp lệ\.$",
            ):
                build_context_pack(
                    conn,
                    info["ch3_id"],
                    "draft",
                    outline=non_dict,  # type: ignore[arg-type]
                )

        with pytest.raises(
            ValueError,
            match=r"^Trường không hợp lệ trong dàn ý: 'extra_key'\.$",
        ):
            build_context_pack(
                conn,
                info["ch3_id"],
                "draft",
                outline={
                    "text": "A",
                    "speaking_pairs": [],
                    "extra_key": 1,
                },
            )

        for missing_key in ("text", "speaking_pairs"):
            bad_outline = {
                "text": "A",
                "speaking_pairs": [],
            }
            del bad_outline[missing_key]
            with pytest.raises(
                ValueError,
                match=f"^Dàn ý thiếu trường: '{missing_key}'\\.$",
            ):
                build_context_pack(
                    conn,
                    info["ch3_id"],
                    "draft",
                    outline=bad_outline,
                )

        for bad_text in ("", "   \n\t  ", None, 123):
            with pytest.raises(
                ValueError,
                match=r"^Nội dung dàn ý không được để trống\.$",
            ):
                build_context_pack(
                    conn,
                    info["ch3_id"],
                    "draft",
                    outline={
                        "text": bad_text,
                        "speaking_pairs": [],
                    },
                )
    finally:
        conn.close()


def test_context_pack_validation_outline_speaking_pairs_errors(
    tmp_path: Path,
) -> None:
    """Kiểm lỗi bước 1 cho speaking_pairs ([1,1], [1,True], [1,2,3], nhân vật đã xóa Lan)."""
    conn, info = _make_sample_book(tmp_path)
    try:
        with pytest.raises(
            ValueError,
            match=r"^Cặp nhân vật không hợp lệ trong dàn ý: 'khong_phai_list'\.$",
        ):
            build_context_pack(
                conn,
                info["ch3_id"],
                "draft",
                outline={
                    "text": "Dàn ý",
                    "speaking_pairs": "khong_phai_list",
                },
            )

        bad_pairs: list[Any] = [
            [1, 1],
            [1, True],
            [False, 2],
            [1, 2, 3],
            [1],
            [1, 4],  # Lan (id=4) đã xóa mềm
            [1, 999],
            "1-2",
        ]
        for bad_pair in bad_pairs:
            expected = f"Cặp nhân vật không hợp lệ trong dàn ý: '{bad_pair}'."
            with pytest.raises(
                ValueError,
                match=f"^{re.escape(expected)}$",
            ):
                build_context_pack(
                    conn,
                    info["ch3_id"],
                    "draft",
                    outline={
                        "text": "Dàn ý",
                        "speaking_pairs": [bad_pair],
                    },
                )
    finally:
        conn.close()


def test_context_pack_story_day_address_term_change_and_flashback_layer(
    tmp_path: Path,
) -> None:
    """Đổi xưng hô từ ngày 10: chương 3 (ngày 15) dùng xưng hô mới; chương hồi tưởng ngày 3 dùng xưng hô cũ."""
    conn, info = _make_sample_book(tmp_path)
    try:
        change_address_term(
            conn,
            info["at_ngoc_bh_id"],
            {
                "valid_from_day": 10,
                "self_term": "con",
                "listener_term": "bá",
                "change_reason": "thân hơn",
            },
        )
        pack_ch3 = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=100000
        )
        assert (
            "- Ngọc ↔ Bá Hiền: Ngọc xưng con, gọi bá | Bá Hiền xưng bá, gọi cháu (khác: con)"
        ) in pack_ch3["text"]

        ch_flashback = create_chapter(conn, info["book_id"], "Nhớ ngày mới về")
        update_chapter_story_days(conn, int(ch_flashback["id"]), 3, 3)
        update_chapter_context(
            conn,
            int(ch_flashback["id"]),
            {
                "location": "sân nhà",
                "present_character_ids": [1, 2],
                "tone": "private",
                "story_layer": "dream_or_flashback",
            },
        )
        pack_fb = build_context_pack(
            conn, int(ch_flashback["id"]), "draft", budget_chars=100000
        )
        assert "- Tầng truyện: Giấc mơ, hồi tưởng" in pack_fb["text"]
        assert (
            "- Ngọc ↔ Bá Hiền: Ngọc xưng cháu, gọi bá | Bá Hiền xưng bá, gọi cháu (khác: con)"
        ) in pack_fb["text"]
    finally:
        conn.close()


def test_context_pack_chapter_without_story_day(tmp_path: Path) -> None:
    """Chương chưa có ngày: Ngày truyện là 'chưa rõ', sự kiện không có nhãn tương đối, chỉ lấy từ chương trước."""
    conn, info = _make_sample_book(tmp_path)
    try:
        # Thêm sự kiện không gắn chương ở ngày 10 (sẽ không vào gói khi D=None)
        create_story_event(
            conn,
            info["book_id"],
            {
                "story_day": 10,
                "day_certainty": "exact",
                "content": "Sự kiện rời không gắn chương.",
            },
        )
        update_chapter_story_days(conn, info["ch3_id"], None, None)

        pack = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=100000
        )
        assert "- Ngày truyện: chưa rõ" in pack["text"]
        expected_events_block = (
            "## Sự kiện gần\n"
            "- ngày 14, buổi tối: Cả nhà ăn cơm, Khoa làm đổ canh. [Khoa]\n"
            "- khoảng ngày 2: Ngọc gặp lại Khoa. [Ngọc, Khoa]\n"
            "- không rõ ngày (chương 1): Bá Hiền giấu chuyện bán đất. [Bá Hiền]"
        )
        assert expected_events_block in pack["text"]
        assert "hôm qua" not in pack["text"]
        assert "Sự kiện rời không gắn chương." not in pack["text"]
    finally:
        conn.close()


def test_context_pack_ten_chapters_same_day_share_relative_event_label(
    tmp_path: Path,
) -> None:
    """10 chương cùng ngày 15, sự kiện ngày 14 exact không gắn chương -> gói của từng chương đều có 'hôm qua (ngày 14)'."""
    conn = open_database(tmp_path / "ten_chapters.db")
    try:
        book = create_book(conn, "Sách 10 chương cùng ngày")
        book_id = int(book["id"])
        create_story_event(
            conn,
            book_id,
            {
                "story_day": 14,
                "day_certainty": "exact",
                "content": "Đêm trước hội làng.",
            },
        )
        chapter_ids: list[int] = []
        for idx in range(1, 11):
            ch = create_chapter(conn, book_id, f"Chương {idx}")
            update_chapter_story_days(conn, int(ch["id"]), 15, 15)
            chapter_ids.append(int(ch["id"]))

        for cid in chapter_ids:
            pack = build_context_pack(conn, cid, "draft")
            assert "- hôm qua (ngày 14): Đêm trước hội làng." in pack["text"]
    finally:
        conn.close()


def test_context_pack_max_thirty_story_events_newest_first(
    tmp_path: Path,
) -> None:
    """Khi có 35 sự kiện hợp lệ thì gói ngữ cảnh chỉ lấy đúng 30 dòng, mới nhất trước."""
    conn = open_database(tmp_path / "thirty_five_events.db")
    try:
        book = create_book(conn, "Sách 35 sự kiện")
        book_id = int(book["id"])
        for day in range(1, 36):
            create_story_event(
                conn,
                book_id,
                {
                    "story_day": day,
                    "day_certainty": "exact",
                    "content": f"Việc ngày {day}",
                },
            )
        ch = create_chapter(conn, book_id, "Chương 36")
        update_chapter_story_days(conn, int(ch["id"]), 35, 35)

        pack = build_context_pack(
            conn, int(ch["id"]), "draft", budget_chars=100000
        )
        event_block = pack["text"].split("## Sự kiện gần\n", 1)[1]
        event_lines = event_block.splitlines()
        assert len(event_lines) == 30
        assert event_lines[0].endswith(": Việc ngày 35")
        assert event_lines[-1].endswith(": Việc ngày 6")
        assert "Việc ngày 5" not in event_block
    finally:
        conn.close()


def test_context_pack_single_source_constants_monkeypatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Đổi 3 hằng nội bộ ở builder.py bằng monkeypatch đủ để đổi giới hạn sự kiện, tóm tắt và đoạn cuối chương."""
    conn, info = _make_sample_book(tmp_path)
    try:
        monkeypatch.setattr(builder_module, "_MAX_STORY_EVENTS", 2)
        monkeypatch.setattr(builder_module, "_MAX_CHAPTER_SUMMARIES", 1)
        monkeypatch.setattr(builder_module, "_PREVIOUS_CHAPTER_TAIL_CHARS", 10)

        pack = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=100000
        )
        assert (
            "## Sự kiện gần\n"
            "- hôm qua (ngày 14), buổi tối: Cả nhà ăn cơm, Khoa làm đổ canh. [Khoa]\n"
            "- khoảng ngày 2: Ngọc gặp lại Khoa. [Ngọc, Khoa]\n\n"
            "## Tóm tắt chương gần\n"
            "- Chương 2 (Bữa cơm): Cả nhà ăn cơm tối.\n\n"
            "## Đoạn cuối chương 2\n"
            "ay vào áo."
        ) in pack["text"]
        assert "Bá Hiền giấu chuyện bán đất." not in pack["text"]
        assert "- Chương 1 (Về quê):" not in pack["text"]
    finally:
        conn.close()


def test_context_pack_trashed_chapter_events_and_deleted_characters_excluded(
    tmp_path: Path,
) -> None:
    """Sự kiện gắn chương ở thùng rác không vào gói; nhân vật đã xóa không vào [...] và không hiện ở ngôi kể."""
    conn, info = _make_sample_book(tmp_path)
    try:
        # Đánh dấu chương 2 deleted=1 -> sự kiện e1 gắn chương 2 không còn trong gói
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (info["ch2_id"],))
        conn.commit()
        # Xóa mềm Ngọc (id=1, đang là pov_character_id) và Khoa (id=3)
        delete_character(conn, 1)
        delete_character(conn, 3)

        pack = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=100000
        )
        assert "## Ngôi kể\nNgôi thứ ba, theo một nhân vật\n\n" in pack["text"]
        assert "Cả nhà ăn cơm, Khoa làm đổ canh." not in pack["text"]
        # Sự kiện e2 có character_ids=[1, 3] đều đã xóa -> không còn [...]
        assert "- khoảng ngày 2: Ngọc gặp lại Khoa.\n" in pack["text"]
    finally:
        conn.close()


def test_context_pack_setting_profile_defaults_and_formal_tone_public_address(
    tmp_path: Path,
) -> None:
    """Sách chưa chọn bối cảnh -> in 'chưa rõ'; ngày chương nhiều ngày -> 'ngày 1–3'; tone formal -> lấy xưng hô public."""
    conn = open_database(tmp_path / "defaults_formal.db")
    try:
        book = create_book(conn, "Sách mặc định")
        book_id = int(book["id"])
        c1 = create_character(conn, book_id, {"name": "An"})
        c2 = create_character(conn, book_id, {"name": "Bình"})
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": c1["id"],
                "listener_character_id": c2["id"],
                "self_term": "tôi",
                "listener_term": "đồng chí",
            },
        )
        ch = create_chapter(conn, book_id, "Họp mặt")
        update_chapter_story_days(conn, int(ch["id"]), 1, 3)
        update_chapter_context(
            conn,
            int(ch["id"]),
            {
                "present_character_ids": [c1["id"], c2["id"]],
                "tone": "formal",
            },
        )

        pack = build_context_pack(conn, int(ch["id"]), "draft")
        assert (
            "## Bối cảnh\n"
            "- Văn hóa: chưa rõ\n"
            "- Thời đại: chưa rõ\n"
            "- Luật thế giới: chưa rõ\n"
            "- Chương 1: Họp mặt\n"
            "- Ngày truyện: ngày 1–3\n"
            "- Không khí: Trang trọng"
        ) in pack["text"]
        assert (
            "## Xưng hô\n"
            "- An → Bình: An xưng tôi, gọi đồng chí"
        ) in pack["text"]
    finally:
        conn.close()


def _extract_js_options_map(js_path: Path, const_name: str) -> dict[str, str]:
    text = js_path.read_text(encoding="utf-8")
    block_match = re.search(
        rf"const\s+{re.escape(const_name)}\s*=\s*\[(.*?)\];",
        text,
        flags=re.S,
    )
    assert block_match is not None, f"Không tìm thấy {const_name} trong {js_path}"
    body = block_match.group(1)
    pairs = re.findall(
        r'\{\s*value:\s*"([^"]*)"\s*,\s*label:\s*"([^"]*)"\s*(?:,\s*note(?:Vn)?:\s*"[^"]*"\s*)*,?\s*\}',
        body,
        flags=re.S,
    )
    assert len(pairs) > 0, f"Không đọc được phần tử nào của {const_name}"
    return {val: lbl for val, lbl in pairs if val != ""}


def test_context_pack_ui_vietnamese_labels_match_js_constants() -> None:
    """Bảng chữ tiếng Việt nội bộ trong builder.py khớp hoàn toàn với các mảng hằng ở web/js/*.js."""
    repo_root = Path(__file__).resolve().parent.parent
    world_js = repo_root / "web" / "js" / "world.js"
    presence_js = (repo_root / "web" / "js" / "character_presence.js").read_text(encoding="utf-8")

    checks = [
        (
            world_js,
            "WORLD_CULTURAL_SPHERE_OPTIONS",
            builder_module._CULTURAL_SPHERE_LABELS,
        ),
        (
            world_js,
            "WORLD_TEMPORAL_ERA_OPTIONS",
            builder_module._TEMPORAL_ERA_LABELS,
        ),
        (
            world_js,
            "WORLD_RULE_MODE_OPTIONS",
            builder_module._WORLD_RULE_MODE_LABELS,
        ),
        (
            world_js,
            "WORLD_STORY_ELEMENT_OPTIONS",
            builder_module._STORY_ELEMENT_LABELS,
        ),
        (
            world_js,
            "WORLD_NARRATIVE_POV_OPTIONS",
            builder_module._NARRATIVE_POV_LABELS,
        ),
        (
            world_js,
            "WORLD_CHAPTER_TONE_OPTIONS",
            builder_module._CHAPTER_TONE_LABELS,
        ),
        (
            world_js,
            "WORLD_STORY_LAYER_OPTIONS",
            builder_module._STORY_LAYER_LABELS,
        ),
    ]
    for js_file, const_name, py_dict in checks:
        js_map = _extract_js_options_map(js_file, const_name)
        assert py_dict == js_map, f"Lệch bảng nhãn {const_name}"
    genders = re.search(r"const _charGenders = \{(.*?)\};", presence_js)
    assert genders is not None, "Không tìm thấy _charGenders trong character_presence.js"
    assert dict(re.findall(r'(\w+):"([^"]+)"', genders.group(1))) == builder_module._CHARACTER_GENDER_LABELS

    assert DEFAULT_CONTEXT_BUDGET_CHARS == {
        "outline": 110000,
        "brief": 366000,
        "draft": 90000,
        "refine": 110000,
        "summarize": 30000,
        "update_state": 132000,
        "plan_unit": 170000,
        "consolidate": 120000,
    }
    assert VALID_CONTEXT_PACK_ROLES == frozenset({"outline", "draft"})


def test_context_pack_truncate_story_events_drops_remaining_sections_even_with_room(
    tmp_path: Path,
) -> None:
    """Cắt ở sự kiện (do e6 dài 300 ký tự) thì bỏ hết các phần ưu tiên sau kể cả khi còn đủ chỗ cho tóm tắt chương 2."""
    conn, info = _make_sample_book(tmp_path)
    try:
        # Thêm sự kiện e6 ngày 13 exact (không gắn chương) dài 300 ký tự, đứng ngay sau e1 (ngày 14)
        create_story_event(
            conn,
            info["book_id"],
            {
                "story_day": 13,
                "day_certainty": "exact",
                "content": "S" * 300,
            },
        )

        # Lấy required_chars từ ContextBudgetError khi gọi với budget_chars=1
        with pytest.raises(ContextBudgetError) as exc_info:
            build_context_pack(
                conn, info["ch3_id"], "draft", budget_chars=1
            )
        required_chars = exc_info.value.required_chars

        # Đo độ dài các khối từ kết quả với ngân sách lớn
        full_pack = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=100000
        )
        sec_map = {s["section"]: s for s in full_pack["sections"]}
        variant_chars = sec_map["address_term_variants"]["chars"]
        char_chars = sec_map["characters"]["chars"]

        events_section_text = full_pack["text"].split(
            "## Sự kiện gần\n", 1
        )[1].split("\n\n", 1)[0]
        e1_line = events_section_text.splitlines()[0]
        e6_line = events_section_text.splitlines()[1]
        one_event_block = f"## Sự kiện gần\n{e1_line}"

        summaries_section_text = full_pack["text"].split(
            "## Tóm tắt chương gần\n", 1
        )[1].split("\n\n", 1)[0]
        ch2_summary_line = summaries_section_text.splitlines()[0]
        one_summary_block = f"## Tóm tắt chương gần\n{ch2_summary_line}"

        # Cách tính ngân sách:
        # required_chars + chars(address_term_variants) + (chars(characters) + 2)
        # + (len("## Sự kiện gần\n{dòng e1}") + 2) + (len("## Tóm tắt chương gần\n{dòng chương 2}") + 2).
        # Sau khi giữ e1, chỗ còn lại bằng đúng (len(one_summary_block) + 2): không đủ cho e6 (300 ký tự)
        # nhưng vừa đủ cho khối Tóm tắt chương gần với 1 mục chương 2 nếu mã lỡ điền tiếp sau chỗ cắt.
        assert len(one_summary_block) + 2 < len(e6_line) + 1
        budget_chars = (
            required_chars
            + variant_chars
            + char_chars
            + 2
            + len(one_event_block)
            + 2
            + len(one_summary_block)
            + 2
        )

        pack = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=budget_chars
        )
        p_sec = {s["section"]: s for s in pack["sections"]}

        assert p_sec["story_events"]["truncated"] is True
        assert p_sec["story_events"]["dropped_items"] == 3
        assert p_sec["story_events"]["chars"] == len(one_event_block)

        for sec_name in (
            "chapter_summaries",
            "previous_chapter_tail",
            "lore_entries",
        ):
            assert p_sec[sec_name]["truncated"] is True
            assert p_sec[sec_name]["chars"] == 0

        assert "## Tóm tắt chương gần" not in pack["text"]
    finally:
        conn.close()


def test_context_pack_truncate_address_variants_drops_characters_even_with_room(
    tmp_path: Path,
) -> None:
    """Cắt ở cách khác + ghi chú xưng hô (thiếu 1 ký tự) thì bỏ luôn Nhân vật có mặt dù chỗ còn lại vẫn đủ."""
    conn = open_database(tmp_path / "truncate_variants_room.db")
    try:
        book = create_book(conn, "Sách thử cắt biến thể")
        book_id = int(book["id"])
        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
            },
        )
        c_an = create_character(conn, book_id, {"name": "An"})
        c_binh = create_character(conn, book_id, {"name": "Bình"})

        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": int(c_an["id"]),
                "listener_character_id": int(c_binh["id"]),
                "self_term": "tớ",
                "listener_term": "cậu",
                "self_term_variants": ["mình"],
                "usage_note": "g" * 80,
            },
        )
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": int(c_binh["id"]),
                "listener_character_id": int(c_an["id"]),
                "self_term": "tớ",
                "listener_term": "cậu",
            },
        )

        ch = create_chapter(conn, book_id, "Chương 1")
        ch_id = int(ch["id"])
        update_chapter_context(
            conn,
            ch_id,
            {
                "location": "",
                "present_character_ids": [int(c_an["id"]), int(c_binh["id"])],
                "tone": None,
            },
        )

        # Lấy required_chars từ ContextBudgetError khi gọi với budget_chars=1
        with pytest.raises(ContextBudgetError) as exc_info:
            build_context_pack(conn, ch_id, "draft", budget_chars=1)
        required_chars = exc_info.value.required_chars

        full_pack = build_context_pack(
            conn, ch_id, "draft", budget_chars=100000
        )
        sec_map = {s["section"]: s for s in full_pack["sections"]}
        variant_chars = sec_map["address_term_variants"]["chars"]

        # Cách tính ngân sách: thiếu 1 ký tự cho cách khác + ghi chú, nhưng phần dư (variant_chars - 1)
        # vẫn lớn hơn độ dài khối "## Nhân vật có mặt\n- An\n- Bình" + 2.
        budget_chars = required_chars + variant_chars - 1
        expected_char_block = "## Nhân vật có mặt\n- An\n- Bình"
        assert budget_chars - required_chars >= len(expected_char_block) + 2

        pack = build_context_pack(
            conn, ch_id, "draft", budget_chars=budget_chars
        )
        p_sec = {s["section"]: s for s in pack["sections"]}

        assert p_sec["address_term_variants"]["truncated"] is True
        assert p_sec["address_term_variants"]["dropped_items"] == 1
        assert p_sec["characters"]["truncated"] is True
        assert p_sec["characters"]["chars"] == 0
        assert "(khác: mình)" not in pack["text"]
        assert "## Nhân vật có mặt" not in pack["text"]
        assert "An xưng tớ, gọi cậu" in pack["text"]
    finally:
        conn.close()


def test_context_pack_preserves_present_character_ids_order(
    tmp_path: Path,
) -> None:
    """Khối Nhân vật có mặt giữ đúng thứ tự present_character_ids [Khoa, Ngọc, Bá Hiền] thay vì sắp tăng dần theo id."""
    conn, info = _make_sample_book(tmp_path)
    try:
        update_chapter_context(
            conn,
            info["ch3_id"],
            {
                "location": "bếp nhà bá Hiền",
                "present_character_ids": [3, 1, 2],
                "tone": "private",
            },
        )
        pack = build_context_pack(
            conn, info["ch3_id"], "draft", budget_chars=100000
        )
        expected_block = (
            "## Nhân vật có mặt\n"
            "- Khoa: Giới tính: Nam\n"
            "- Ngọc (tên khác: Bé Ngọc): Giới tính: Nữ; Tuổi: 24; Vốn sống và cách thể hiện: nói nhanh\n"
            "- Bá Hiền: Giới tính: Nữ"
        )
        assert expected_block in pack["text"]
    finally:
        conn.close()


def test_context_pack_story_event_time_of_day_labels_match_js() -> None:
    """STORY_EVENT_TIME_OF_DAY_OPTIONS trong web/js/story_events.js khớp _TIME_OF_DAY_LABELS của builder.py."""
    repo_root = Path(__file__).resolve().parent.parent
    story_events_js = repo_root / "web" / "js" / "story_events.js"
    js_map = _extract_js_options_map(
        story_events_js, "STORY_EVENT_TIME_OF_DAY_OPTIONS"
    )
    assert js_map == builder_module._TIME_OF_DAY_LABELS


