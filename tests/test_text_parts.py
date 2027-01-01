"""Kiểm thử tách bảy phần văn bản (GD4-NV02c) — không dùng TestClient."""

from pathlib import Path
import sqlite3
import unicodedata

import pytest

from app import backup
from app import storage
from app.style_check import split_chapter_scenes, split_text_parts
from app.style_check.text_parts import (
    split_chapter_scenes as split_scenes_direct,
    split_text_parts as split_direct,
)

EXPECTED_KEYS = {
    "paragraph_index",
    "text_part",
    "text",
    "dialogue_index",
    "emphasis_spans",
    "start_offset",
    "end_offset",
}


def test_t00_export_from_package() -> None:
    assert split_text_parts is split_direct


def test_t01_narration_positive_cases() -> None:
    s1 = "Buổi chiều gió thổi nhẹ qua mái hiên cũ kỹ."
    s2 = "Cậu nhìn ra ngoài sân nhưng chẳng thấy ai ở đó cả."
    parts = split_text_parts(f"{s1}\n\n{s2}")
    assert len(parts) == 2
    assert parts[0]["text_part"] == "narration"
    assert parts[0]["text"] == s1
    assert parts[0]["paragraph_index"] == 1
    assert parts[1]["text_part"] == "narration"
    assert parts[1]["text"] == s2
    assert parts[1]["paragraph_index"] == 2


def test_t02_dialogue_positive_curly_and_straight_quotes() -> None:
    text = '“Hôm nay trời mát thật đấy.”\n"Chúng ta đi dạo một vòng nhé."'
    parts = split_text_parts(text)
    assert [(p["text_part"], p["text"], p["dialogue_index"], p["paragraph_index"]) for p in parts] == [
        ("dialogue", "“Hôm nay trời mát thật đấy.”", 1, 1),
        ("dialogue", '"Chúng ta đi dạo một vòng nhé."', 2, 2),
    ]


def test_t03_thought_positive_cases() -> None:
    parts = split_text_parts("*Liệu anh ấy có còn nhớ buổi hẹn không?*\n*Chắc chắn là không đâu.*")
    assert [(p["text_part"], p["text"], p["dialogue_index"]) for p in parts] == [
        ("thought", "Liệu anh ấy có còn nhớ buổi hẹn không?", None),
        ("thought", "Chắc chắn là không đâu.", None),
    ]


def test_t04_sound_effect_positive_cases() -> None:
    p1 = split_text_parts("Rầm!")[0]
    p2 = split_text_parts("Tí tách…")[0]
    p3 = split_text_parts("Cửa gỗ két lên.")[0]
    assert p1["text_part"] == "sound_effect" and p1["text"] == "Rầm!"
    assert p2["text_part"] == "sound_effect" and p2["text"] == "Tí tách…"
    assert p3["text_part"] == "sound_effect" and p3["text"] == "Cửa gỗ két lên."


def test_t05_written_text_positive_single_and_multiline() -> None:
    p1 = split_text_parts("> Mảnh giấy chỉ ghi hai chữ ngắn gọn.")
    p2 = split_text_parts("> Mai 5h.\n> Đừng muộn.")
    assert len(p1) == 1 and p1[0]["text_part"] == "written_text"
    assert p1[0]["text"] == "Mảnh giấy chỉ ghi hai chữ ngắn gọn."
    assert len(p2) == 1 and p2[0]["text_part"] == "written_text"
    assert p2[0]["paragraph_index"] == 1
    assert p2[0]["text"] == "Mai 5h.\nĐừng muộn."


def test_t06_system_text_positive_cases() -> None:
    p1 = split_text_parts("[Nhiệm vụ mới: tìm cuốn sổ.]")[0]
    p2 = split_text_parts("[  Cấp độ 2 · Mở khóa kỹ năng  ]")[0]
    assert p1["text_part"] == "system_text" and p1["text"] == "Nhiệm vụ mới: tìm cuốn sổ."
    assert p2["text_part"] == "system_text" and p2["text"] == "Cấp độ 2 · Mở khóa kỹ năng"


def test_t07_outside_story_positive_scene_break_and_heading() -> None:
    parts = split_text_parts("## Hồi hai: Đêm mưa\n\n***")
    assert [(p["text_part"], p["text"], p["paragraph_index"]) for p in parts] == [
        ("outside_story", "Hồi hai: Đêm mưa", 1),
        ("outside_story", "***", 2),
    ]


def test_t08_thought_inline_surrounded_by_narration() -> None:
    text = "Cô nghĩ *mình sai rồi* rồi quay đi."
    parts = split_text_parts(text)
    assert [(p["text_part"], p["text"], p["paragraph_index"]) for p in parts] == [
        ("narration", "Cô nghĩ ", 1),
        ("thought", "mình sai rồi", 1),
        ("narration", " rồi quay đi.", 1),
    ]


def test_t09_bold_emphasis_not_thought_and_spans_valid() -> None:
    p1 = split_text_parts("**không**")[0]
    assert p1["text_part"] == "narration"
    assert p1["text"] == "không"
    assert p1["emphasis_spans"] == [[0, 5]]

    p2 = split_text_parts("Anh **không** đi nữa đâu.")[0]
    assert p2["text_part"] == "narration"
    assert p2["text"] == "Anh không đi nữa đâu."
    assert p2["emphasis_spans"] == [[4, 9]]
    assert p2["text"][4:9] == "không"


def test_t10_midline_brackets_not_system_text() -> None:
    parts = split_text_parts("Cô nói [nhỏ] với nó ở cuối hành lang.")
    assert len(parts) == 1
    assert parts[0]["text_part"] == "narration"
    assert parts[0]["text"] == "Cô nói [nhỏ] với nó ở cuối hành lang."


def test_t11_unclosed_dialogue_across_paragraphs() -> None:
    text = "“Đoạn thoại thứ nhất kéo dài tới cuối dòng\n“Đoạn thoại thứ hai cũng nói tiếp luôn.”"
    parts = split_text_parts(text)
    assert [(p["paragraph_index"], p["text_part"], p["text"], p["dialogue_index"]) for p in parts] == [
        (1, "dialogue", "“Đoạn thoại thứ nhất kéo dài tới cuối dòng", 1),
        (2, "dialogue", "“Đoạn thoại thứ hai cũng nói tiếp luôn.”", 2),
    ]


def test_t12_two_dialogues_and_narration_offsets() -> None:
    text = "“Ừ.” Khoa nói. “Đi thôi.”"
    parts = split_text_parts(text)
    assert len(parts) == 3
    assert parts[0]["text_part"] == "dialogue"
    assert parts[0]["text"] == "“Ừ.”"
    assert parts[0]["dialogue_index"] == 1
    assert (parts[0]["start_offset"], parts[0]["end_offset"]) == (0, 4)

    assert parts[1]["text_part"] == "narration"
    assert parts[1]["text"] == " Khoa nói. "
    assert parts[1]["dialogue_index"] is None
    assert (parts[1]["start_offset"], parts[1]["end_offset"]) == (4, 15)

    assert parts[2]["text_part"] == "dialogue"
    assert parts[2]["text"] == "“Đi thôi.”"
    assert parts[2]["dialogue_index"] == 2
    assert (parts[2]["start_offset"], parts[2]["end_offset"]) == (15, len(text))


def test_t13_straight_quotes_two_dialogues_and_narration() -> None:
    text = '"Ê" Tôi gọi với lại "Từ từ đã"'
    parts = split_text_parts(text)
    assert [(p["text_part"], p["text"], p["dialogue_index"]) for p in parts] == [
        ("dialogue", '"Ê"', 1),
        ("narration", " Tôi gọi với lại ", None),
        ("dialogue", '"Từ từ đã"', 2),
    ]


def test_t14_single_word_dialogue() -> None:
    parts = split_text_parts('"Này."')
    assert len(parts) == 1
    assert parts[0]["text_part"] == "dialogue"
    assert parts[0]["text"] == '"Này."'
    assert parts[0]["dialogue_index"] == 1


def test_t15_single_quotes_stay_narration_not_counted() -> None:
    text = "Người ta vẫn gọi nơi này là ‘Mắt Bão’ và 'Mắt Bão' suốt nhiều năm."
    parts = split_text_parts(text)
    assert len(parts) == 1
    assert parts[0]["text_part"] == "narration"
    assert parts[0]["dialogue_index"] is None
    assert parts[0]["text"] == text


def test_t16_em_dash_line_is_narration_not_dialogue() -> None:
    parts = split_text_parts("— Đi thôi.")
    assert len(parts) == 1
    assert parts[0]["text_part"] == "narration"
    assert parts[0]["dialogue_index"] is None
    assert parts[0]["text"] == "— Đi thôi."


def test_t17_straight_quote_recognized_as_dialogue() -> None:
    parts = split_text_parts('Anh hỏi lại: "Thật vậy sao?"')
    assert [(p["text_part"], p["text"], p["dialogue_index"]) for p in parts] == [
        ("narration", "Anh hỏi lại: ", None),
        ("dialogue", '"Thật vậy sao?"', 1),
    ]


@pytest.mark.parametrize(
    "line",
    [
        "Cô dừng lại *chưa kịp nghĩ hết câu chuyện",
        "Dấu ** chưa đóng vẫn còn nguyên vẹn ở đây",
        "[Thông báo chưa đóng ngoặc ở cuối câu này",
        "Chữ có dấu ” đứng lẻ không có ngoặc mở ở trước",
        "Phép tính 3 * 4 bằng 12 trong vở bài tập cũ",
    ],
)
def test_t18_broken_or_unclosed_markers_stay_narration(line: str) -> None:
    parts = split_text_parts(line)
    assert len(parts) == 1
    assert parts[0]["text_part"] == "narration"
    assert parts[0]["text"] == line
    assert parts[0]["emphasis_spans"] == []


def test_t19_two_dialogues_on_same_line_numbered_sequentially() -> None:
    parts = split_text_parts("“Một.” “Hai.”")
    assert [(p["text_part"], p["text"], p["dialogue_index"]) for p in parts] == [
        ("dialogue", "“Một.”", 1),
        ("narration", " ", None),
        ("dialogue", "“Hai.”", 2),
    ]


def test_t20_dialogue_thought_dialogue_keeps_continuous_index() -> None:
    text = "“Câu đầu.”\n*Suy nghĩ chen giữa.*\n“Câu tiếp theo.”"
    parts = split_text_parts(text)
    assert [(p["text_part"], p["dialogue_index"]) for p in parts] == [
        ("dialogue", 1),
        ("thought", None),
        ("dialogue", 2),
    ]


def test_t21_inserting_dialogue_at_start_shifts_indices_by_one() -> None:
    base = "Người gác cổng nhìn theo.\n“Ai?”\n*Khó hiểu quá.*\n“Là tôi.”"
    with_prefix = "“Mở cửa!”\n" + base
    base_indices = [p["dialogue_index"] for p in split_text_parts(base) if p["dialogue_index"] is not None]
    prefixed_indices = [
        p["dialogue_index"] for p in split_text_parts(with_prefix) if p["dialogue_index"] is not None
    ]
    assert base_indices == [1, 2]
    assert prefixed_indices == [1, 2, 3]
    assert prefixed_indices[1:] == [n + 1 for n in base_indices]


@pytest.mark.parametrize(
    "line",
    [
        "Cô bước ra khỏi phòng và đóng cửa lại.",
        "“À!”",
        "Gì thế?",
        "— Rầm!",
        "*Phập!*",
    ],
)
def test_t22_sound_effect_negative_cases(line: str) -> None:
    parts = split_text_parts(line)
    assert all(p["text_part"] != "sound_effect" for p in parts)


@pytest.mark.parametrize("line", ["* * *", "****"])
def test_t23_fake_scene_breaks_are_not_outside_story(line: str) -> None:
    parts = split_text_parts(line)
    assert all(p["text_part"] != "outside_story" for p in parts)


def test_t24_two_written_blocks_separated_by_blank_line() -> None:
    text = "> Mảnh thư một.\n\n> Mảnh thư hai."
    parts = split_text_parts(text)
    assert len(parts) == 2
    assert all(p["text_part"] == "written_text" for p in parts)
    assert [p["paragraph_index"] for p in parts] == [1, 2]
    assert [p["text"] for p in parts] == ["Mảnh thư một.", "Mảnh thư hai."]


SAMPLE_SEVEN_PART_CHAPTER = (
    "# Chương 1: Đêm mưa\r\n"
    "\r\n"
    "  Cô bước ra khỏi phòng và **nhanh chóng** đóng cửa lại.  \r\n"
    "\r\n"
    "“Ai ngoài đó?” cô hỏi khẽ. “Đừng trốn nữa!”\r\n"
    "\r\n"
    "Rầm!\r\n"
    "\r\n"
    "*Mình phải bình tĩnh lại mới được.*\r\n"
    "\r\n"
    "> Thư khẩn:\r\n"
    "> Gặp ở bến cũ lúc nửa đêm.\r\n"
    "\r\n"
    "[Cảnh báo: Khu vực có sương mù dày đặc.]\r\n"
    "\r\n"
    "***\r\n"
    "\r\n"
    "Ngọn đèn ngoài cổng bỗng tắt phụt đi giữa cơn gió.\r\n"
    "\r\n"
    "— Không xong rồi.\r\n"
    "\r\n"
    "Tí tách…\r\n"
    "\r\n"
    "Cô nhẩm đọc dòng chữ ‘Bến Cũ’ trên mảnh giấy rồi bước ra sân.\r\n"
    "\r\n"
    "## Phần sau\r\n"
    "\r\n"
    "Cánh cổng sắt từ từ khép lại sau lưng người khách lạ mặt.\r\n"
    "\r\n"
    "“Chào người bạn cũ.”\r\n"
    "\r\n"
    "Cô nhận ra đó chính là người đã gửi bức thư nặc danh tuần trước.\r\n"
)


def test_t25_full_chapter_offsets_paragraphs_and_seven_keys() -> None:
    parts = split_text_parts(SAMPLE_SEVEN_PART_CHAPTER)
    seen_types = {p["text_part"] for p in parts}
    assert seen_types == {
        "narration",
        "dialogue",
        "thought",
        "sound_effect",
        "written_text",
        "system_text",
        "outside_story",
    }
    assert parts[-1]["paragraph_index"] == 16

    prev_end = 0
    for part in parts:
        assert set(part.keys()) == EXPECTED_KEYS
        start = part["start_offset"]
        end = part["end_offset"]
        assert prev_end <= start < end <= len(SAMPLE_SEVEN_PART_CHAPTER)
        original_slice = SAMPLE_SEVEN_PART_CHAPTER[start:end]
        assert len(original_slice) > 0
        if part["text_part"] == "narration" and not part["emphasis_spans"]:
            assert original_slice == part["text"]
        elif part["text_part"] == "sound_effect":
            assert original_slice == part["text"]
        elif part["text_part"] == "system_text":
            assert original_slice.startswith("[") and original_slice.endswith("]")
        prev_end = end

    dialogues = [p["dialogue_index"] for p in parts if p["text_part"] == "dialogue"]
    assert dialogues == [1, 2, 3]


def test_t26_emphasis_after_astral_emoji_uses_code_point_offsets() -> None:
    text = "Tin nhắn có dấu 🔥 **rất gấp** ở cuối câu."
    parts = split_text_parts(text)
    assert len(parts) == 1
    p = parts[0]
    assert p["text"] == "Tin nhắn có dấu 🔥 rất gấp ở cuối câu."
    start, end = p["emphasis_spans"][0]
    assert list(p["text"])[start:end] == list("rất gấp")
    assert p["text"][start:end] == "rất gấp"


def test_t26b_bold_inside_thought_and_masked_star_inside_bold() -> None:
    p_thought = split_text_parts("***Không!** Cô nghĩ trong lòng lúc ấy.*")[0]
    assert p_thought["text_part"] == "thought"
    assert p_thought["text"] == "Không! Cô nghĩ trong lòng lúc ấy."
    assert p_thought["emphasis_spans"] == [[0, 6]]

    p_bold = split_text_parts("**chữ *sao* bên trong**")
    assert len(p_bold) == 1
    assert p_bold[0]["text_part"] == "narration"
    assert p_bold[0]["text"] == "chữ *sao* bên trong"
    assert p_bold[0]["emphasis_spans"] == [[0, len("chữ *sao* bên trong")]]


def test_t27_empty_and_whitespace_only_inputs() -> None:
    assert split_text_parts("") == []
    assert split_text_parts("   \n\t\r\n   ") == []


def test_t27b_nfd_unicode_length_not_renormalized() -> None:
    nfd_word = unicodedata.normalize("NFD", "tiếng")
    text = f"Đoạn văn dài có chữ {nfd_word} **quan trọng** ở cuối."
    parts = split_text_parts(text)
    assert len(parts) == 1
    p = parts[0]
    s, e = p["emphasis_spans"][0]
    assert p["text"][s:e] == "quan trọng"
    assert text[p["start_offset"] : p["end_offset"]] == text


def _setup_sample_chapter_db(tmp_path: Path, content: str) -> tuple[sqlite3.Connection, int, int]:
    db_path = tmp_path / "export_test.db"
    conn = storage.open_database(db_path)
    storage.apply_migrations(conn)
    book = storage.create_book(conn, "Thử Xuất", "Mô tả")
    chapter = storage.create_chapter(conn, int(book["id"]), "Khởi đầu", number=1)
    storage.save_chapter_content(conn, int(chapter["id"]), content, source="manual")
    return conn, int(book["id"]), int(chapter["id"])


def test_t28_export_txt_strips_markers_keeps_quotes_brackets_and_breaks(tmp_path: Path) -> None:
    conn, book_id, chapter_id = _setup_sample_chapter_db(tmp_path, SAMPLE_SEVEN_PART_CHAPTER)
    try:
        filename, exported_chap = backup.export_chapter(conn, chapter_id, "txt")
        _, exported_book = backup.export_book(conn, book_id, "txt")
    finally:
        conn.close()

    assert filename.endswith(".txt")
    for output in (exported_chap, exported_book):
        assert "Chương 1: Khởi đầu" in output
        assert "**" not in output.replace("***", "")
        assert "\n> " not in output
        assert "\n# " not in output
        assert "\n## " not in output
        assert "*Mình phải" not in output
        assert "Mình phải bình tĩnh lại mới được." in output
        assert "Cô bước ra khỏi phòng và nhanh chóng đóng cửa lại." in output
        assert "“Ai ngoài đó?” cô hỏi khẽ. “Đừng trốn nữa!”" in output
        assert "‘Bến Cũ’" in output
        assert "Thư khẩn:\nGặp ở bến cũ lúc nửa đêm." in output
        assert "[Cảnh báo: Khu vực có sương mù dày đặc.]" in output
        assert "\n***\n" in output
        assert "Chương 1: Đêm mưa\n\n" in output
        assert "Phần sau\n\n" in output


def test_t29_export_md_keeps_original_markdown(tmp_path: Path) -> None:
    conn, book_id, chapter_id = _setup_sample_chapter_db(tmp_path, SAMPLE_SEVEN_PART_CHAPTER)
    try:
        filename, exported_chap = backup.export_chapter(conn, chapter_id, "md")
        _, exported_book = backup.export_book(conn, book_id, "md")
    finally:
        conn.close()

    assert filename.endswith(".md")
    expected_body = SAMPLE_SEVEN_PART_CHAPTER.replace("\r\n", "\n").rstrip("\n") + "\n"
    expected_chap = f"# Chương 1: Khởi đầu\n\n{expected_body}"
    assert exported_chap == expected_chap
    assert "# Thử Xuất\n\n" in exported_book
    assert expected_body in exported_book


def test_t30_split_chapter_scenes_positive_and_negative_cases() -> None:
    assert split_chapter_scenes is split_scenes_direct
    assert split_chapter_scenes("A\n\n***\n\nB\nC\n***\n") == ["A", "B\nC"]
    assert split_chapter_scenes("***\n\nCảnh mở đầu\n\n***\n***\nCảnh tiếp") == [
        "Cảnh mở đầu",
        "Cảnh tiếp",
    ]
    assert split_chapter_scenes("\n  \nĐoạn 1\n\nĐoạn 2\n\n  ") == ["Đoạn 1\n\nĐoạn 2"]
    assert split_chapter_scenes("") == []
    assert split_chapter_scenes("   \n\t\r\n   ") == []
    assert split_chapter_scenes("A\r\n  ***  \r\nB\r\nC") == ["A", "B\nC"]
    assert split_chapter_scenes("A\n*** chữ\nB") == ["A\n*** chữ\nB"]

