"""Kiểm thử bộ máy kiểm văn, lệnh CLI và phát hiện chương cụt."""

import json
from pathlib import Path
import subprocess
import sys
import unicodedata

import pytest

from app.style_check import (
    RuleError,
    check_chapter_address,
    check_chapter_version,
    check_text,
    compute_finding_rates,
    count_words,
    is_truncated,
    load_rules,
    normalize_text,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_syllable_boundary_and_exceptions(tmp_path: Path):
    """Kiểm tra ranh giới âm tiết và ngoại lệ với luật phrase."""
    toml_content = """
[[rule]]
id = "TMP001"
severity = "block"
kind = "phrase"
pattern = "buồn"
exceptions = ["buồn cười"]
advice = "Thử nghiệm ngoại lệ buồn cười."
bad_example = "Cô buồn lắm."
good_example = "Chuyện buồn cười thật."

[[rule]]
id = "TMP002"
severity = "block"
kind = "phrase"
pattern = "an"
advice = "Thử nghiệm ranh giới âm tiết an."
bad_example = "Ở đây an toàn."
good_example = "Anh ngồi bên bàn."
"""
    (tmp_path / "rules.toml").write_text(toml_content, encoding="utf-8")
    rules = load_rules(tmp_path)

    report_1 = check_text("Cô buồn lắm.", None, rules)
    assert [f.rule_id for f in report_1.findings] == ["TMP001"]

    report_2 = check_text("Chuyện buồn cười thật.", None, rules)
    assert report_2.findings == []

    report_3 = check_text("Anh ngồi bên bàn.", None, rules)
    assert report_3.findings == []

    report_4 = check_text("Ở đây an toàn.", None, rules)
    assert [f.rule_id for f in report_4.findings] == ["TMP002"]


def test_tone_mark_variants_matching(tmp_path: Path):
    """Kiểm tra bắt chéo hai kiểu đặt dấu thanh oa/oe/uy."""
    toml_content = """
[[rule]]
id = "TMP_HOA"
severity = "block"
kind = "phrase"
pattern = "hòa"
advice = "Kiểm tra dấu hòa/hoà."
bad_example = "Hai bên giảng hoà."
good_example = "Hai bên vui vẻ."

[[rule]]
id = "TMP_THUY"
severity = "block"
kind = "phrase"
pattern = "thuỷ"
advice = "Kiểm tra dấu thuỷ/thủy."
bad_example = "Nước thủy triều lên."
good_example = "Nước sông dâng lên."
"""
    (tmp_path / "rules.toml").write_text(toml_content, encoding="utf-8")
    rules = load_rules(tmp_path)

    report_hoa = check_text("Hai bên giảng hoà.", None, rules)
    assert [f.rule_id for f in report_hoa.findings] == ["TMP_HOA"]

    report_thuy = check_text("Nước thủy triều lên.", None, rules)
    assert [f.rule_id for f in report_thuy.findings] == ["TMP_THUY"]


def test_normalize_text_length_and_values():
    """Kiểm tra normalize_text giữ nguyên độ dài và chuẩn hóa đúng kiểu dấu."""
    samples = [
        "Hòa bình và tòa nhà",
        "HÒA BÌNH TRÊN TOÀN CẦU",
        "Sức khỏe dẻo dai",
        "Tùy ý thích của bạn",
        "Đại Úy chỉ huy",
    ]
    for s in samples:
        nfc_s = unicodedata.normalize("NFC", s)
        norm_s = normalize_text(s)
        assert len(norm_s) == len(nfc_s)

    assert normalize_text("hòa") == "hoà"
    assert normalize_text("quý") == "quý"


def test_finding_location_and_offsets():
    """Kiểm tra số dòng, start_offset, end_offset và excerpt với bộ 47 luật thật."""
    rules = load_rules()
    text = "Dòng thứ nhất bình thường.\nDòng thứ hai tiếp nối.\nHắn hít một ngụm khí lạnh rồi lùi lại."
    nfc = unicodedata.normalize("NFC", text)

    report = check_text(text, None, rules)
    conv001_findings = [f for f in report.findings if f.rule_id == "CONV001"]
    assert len(conv001_findings) == 1

    finding = conv001_findings[0]
    assert finding.line == 3
    assert nfc[finding.start_offset : finding.end_offset] == "hít một ngụm khí lạnh"
    assert "hít một ngụm khí lạnh" in finding.excerpt


def test_rule_error_missing_advice(tmp_path: Path):
    """Kiểm tra RuleError khi thiếu trường bắt buộc advice."""
    toml_content = """
[[rule]]
id = "ERR001"
severity = "block"
kind = "phrase"
pattern = "abc"
bad_example = "abc"
good_example = "def"
"""
    (tmp_path / "rules.toml").write_text(toml_content, encoding="utf-8")
    with pytest.raises(RuleError) as exc_info:
        load_rules(tmp_path)
    assert "ERR001" in str(exc_info.value)


def test_rule_error_unknown_key(tmp_path: Path):
    """Kiểm tra RuleError khi luật có khóa lạ."""
    toml_content = """
[[rule]]
id = "ERR002"
severity = "block"
kind = "phrase"
pattern = "abc"
advice = "Lời khuyên."
bad_example = "abc"
good_example = "def"
extra_field = "unknown"
"""
    (tmp_path / "rules.toml").write_text(toml_content, encoding="utf-8")
    with pytest.raises(RuleError) as exc_info:
        load_rules(tmp_path)
    assert "ERR002" in str(exc_info.value)


def test_rule_error_duplicate_id_across_files(tmp_path: Path):
    """Kiểm tra RuleError khi trùng mã luật ở hai file TOML khác nhau."""
    toml_content = """
[[rule]]
id = "ERR003"
severity = "block"
kind = "phrase"
pattern = "abc"
advice = "Lời khuyên."
bad_example = "abc"
good_example = "def"
"""
    (tmp_path / "a.toml").write_text(toml_content, encoding="utf-8")
    (tmp_path / "b.toml").write_text(toml_content, encoding="utf-8")
    with pytest.raises(RuleError) as exc_info:
        load_rules(tmp_path)
    assert "ERR003" in str(exc_info.value)


def test_rule_error_invalid_severity(tmp_path: Path):
    """Kiểm tra RuleError khi severity = 'suggest'."""
    toml_content = """
[[rule]]
id = "ERR004"
severity = "suggest"
kind = "phrase"
pattern = "abc"
advice = "Lời khuyên."
bad_example = "abc"
good_example = "def"
"""
    (tmp_path / "rules.toml").write_text(toml_content, encoding="utf-8")
    with pytest.raises(RuleError) as exc_info:
        load_rules(tmp_path)
    assert "ERR004" in str(exc_info.value)


def test_rule_error_removed_kind_regex(tmp_path: Path):
    """Kiểm tra RuleError khi dùng kind đã bỏ 'regex'."""
    toml_content = """
[[rule]]
id = "ERR005"
severity = "block"
kind = "regex"
pattern = "abc"
advice = "Lời khuyên."
bad_example = "abc"
good_example = "def"
"""
    (tmp_path / "rules.toml").write_text(toml_content, encoding="utf-8")
    with pytest.raises(RuleError) as exc_info:
        load_rules(tmp_path)
    assert "ERR005" in str(exc_info.value)


def test_rule_error_invalid_applies_when_key(tmp_path: Path):
    """Kiểm tra RuleError khi applies_when chứa khóa lạ."""
    toml_content = """
[[rule]]
id = "ERR006"
severity = "block"
kind = "phrase"
pattern = "abc"
applies_when = { era = ["x"] }
advice = "Lời khuyên."
bad_example = "abc"
good_example = "def"
"""
    (tmp_path / "rules.toml").write_text(toml_content, encoding="utf-8")
    with pytest.raises(RuleError) as exc_info:
        load_rules(tmp_path)
    assert "ERR006" in str(exc_info.value)


def test_rule_error_removed_kind_document(tmp_path: Path):
    """Kiểm tra RuleError khi dùng kind đã bỏ 'document'."""
    toml_content = """
[[rule]]
id = "ERR007"
severity = "observe"
kind = "document"
pattern = "abc"
advice = "Lời khuyên."
bad_example = "abc"
good_example = "def"
"""
    (tmp_path / "rules.toml").write_text(toml_content, encoding="utf-8")
    with pytest.raises(RuleError) as exc_info:
        load_rules(tmp_path)
    assert "ERR007" in str(exc_info.value)


def test_block_rate_per_1000_words(tmp_path: Path):
    """Kiểm tra tính tỉ lệ block_per_1000 trên văn bản đúng 200 từ."""
    toml_content = """
[[rule]]
id = "RATE001"
severity = "block"
kind = "phrase"
pattern = "từ_vi_phạm"
advice = "Bỏ từ vi phạm."
bad_example = "từ_vi_phạm"
good_example = "từ_hợp_lệ"
"""
    (tmp_path / "rules.toml").write_text(toml_content, encoding="utf-8")
    rules = load_rules(tmp_path)

    words_list = ["từ_vi_phạm"] + ["bình"] * 199
    text = " ".join(words_list)
    assert count_words(text) == 200

    report = check_text(text, None, rules)
    assert report.words == 200
    assert len(report.findings) == 1
    assert report.block_per_1000 == 5.0


def test_count_words():
    """Kiểm tra đếm từ với dấu gạch ngang và chuỗi rỗng."""
    assert count_words("Anh ấy — đi rồi!") == 4
    assert count_words("") == 0


def test_is_truncated_within_threshold():
    """Kiểm tra is_truncated trả về False khi đủ số từ (>= 70%) và kết thúc bằng dấu chấm."""
    text_100_dot = " ".join(["từ"] * 100) + "."
    assert is_truncated(text_100_dot, target_words=120) is False


def test_is_truncated_below_threshold():
    """Kiểm tra is_truncated trả về True khi số từ dưới 70% mục tiêu."""
    text_60_dot = " ".join(["từ"] * 60) + "."
    assert is_truncated(text_60_dot, target_words=100) is True


def test_is_truncated_missing_ending_punctuation():
    """Kiểm tra is_truncated trả về True khi cuối văn bản không có dấu kết câu."""
    text_100_no_punct = " ".join(["từ"] * 100)
    assert is_truncated(text_100_no_punct, target_words=100) is True


def test_is_truncated_endings_quote_ellipsis_dash():
    """Kiểm tra is_truncated với các dấu kết thúc: ngoặc kép sau chấm, dấu ba chấm, gạch ngang."""
    text_100_quote = " ".join(["từ"] * 100) + ".”"
    assert is_truncated(text_100_quote, target_words=100) is False

    text_100_ellipsis = " ".join(["từ"] * 100) + "…"
    assert is_truncated(text_100_ellipsis, target_words=100) is False

    text_100_dash = " ".join(["từ"] * 100) + "—"
    assert is_truncated(text_100_dash, target_words=100) is True


def test_is_truncated_invalid_target_words():
    """Kiểm tra is_truncated ném ValueError khi target_words <= 0."""
    text_100_dot = " ".join(["từ"] * 100) + "."
    with pytest.raises(ValueError):
        is_truncated(text_100_dot, target_words=0)


def test_cli_text_output(tmp_path: Path):
    """Kiểm tra chạy CLI xuất báo cáo văn bản khi có vi phạm CONV001."""
    sample_file = tmp_path / "sample.md"
    sample_file.write_text("Hắn hít một ngụm khí lạnh.", encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "-m", "app.style_check", str(sample_file)],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    stdout = proc.stdout.decode("utf-8")
    assert proc.returncode == 0
    assert "CONV001" in stdout


def test_cli_json_output(tmp_path: Path):
    """Kiểm tra chạy CLI với cờ --json trả về JSON hợp lệ đủ 4 khóa."""
    sample_file = tmp_path / "sample.md"
    sample_file.write_text("Hắn hít một ngụm khí lạnh.", encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "-m", "app.style_check", str(sample_file), "--json"],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    stdout = proc.stdout.decode("utf-8")
    assert proc.returncode == 0
    data = json.loads(stdout)
    assert set(data.keys()) == {"words", "block_per_1000", "observe_per_1000", "findings"}


def test_cli_invalid_world_rule_mode(tmp_path: Path):
    """Kiểm tra chạy CLI với --world_rule_mode không hợp lệ trả về mã thoát 2."""
    sample_file = tmp_path / "sample.md"
    sample_file.write_text("Một câu bình thường.", encoding="utf-8")

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.style_check",
            str(sample_file),
            "--world_rule_mode",
            "abc",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    assert proc.returncode == 2


def test_cli_missing_file(tmp_path: Path):
    """Kiểm tra chạy CLI với file không tồn tại trả về mã thoát 1."""
    missing_file = tmp_path / "non_existent.md"

    proc = subprocess.run(
        [sys.executable, "-m", "app.style_check", str(missing_file)],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    assert proc.returncode == 1


def _seed_address_book(tmp_path: Path):
    from app.storage.database import open_database
    from app.storage.library import create_book, create_chapter
    from app.world.character import create_character

    conn = open_database(tmp_path / "style_addr.db")
    book = create_book(conn, "Sách kiểm văn")
    ch = create_chapter(conn, book["id"], "Chương 1", number=1)
    an = create_character(conn, book["id"], {"name": "An", "tier": "main"})
    binh = create_character(conn, book["id"], {"name": "Bình", "tier": "main"})
    cuong = create_character(conn, book["id"], {"name": "Cường", "tier": "support"})
    return conn, book, ch, an, binh, cuong


def test_address_check_classmates_wrong_vocative_and_safe_compounds(tmp_path: Path):
    """5.5: Hai bạn học xưng tớ/cậu gọi 'Bác ơi' bị bắt ADDR001; 'cô đơn', 'con đường', 'lông mày', 'tôi luyện' sạch."""
    from app.storage.library import save_chapter_content
    from app.world.address_term import create_address_term
    from app.world.chapter_context import update_chapter_context

    conn, book, ch, an, binh, _ = _seed_address_book(tmp_path)
    try:
        create_address_term(
            conn,
            book["id"],
            {
                "speaker_character_id": an["id"],
                "listener_character_id": binh["id"],
                "self_term": "tớ",
                "listener_term": "cậu",
            },
        )
        create_address_term(
            conn,
            book["id"],
            {
                "speaker_character_id": binh["id"],
                "listener_character_id": an["id"],
                "self_term": "tớ",
                "listener_term": "cậu",
            },
        )
        update_chapter_context(conn, ch["id"], {"present_character_ids": [an["id"], binh["id"]]})

        bad_text = (
            "An bước vào lớp học yên tĩnh rồi ngồi xuống cạnh bàn.\n\n"
            "“Bác ơi, chép xong bài chưa thế?”\n\n"
            "“Tớ mới làm xong phần đầu thôi, cậu chờ một lát nhé.”"
        )
        ver_bad = save_chapter_content(conn, ch["id"], bad_text)
        addr_bad = check_chapter_address(conn, ch["id"], ver_bad["id"], bad_text)
        assert len(addr_bad) == 1
        assert addr_bad[0].rule_id == "ADDR001"
        assert addr_bad[0].source == "address"
        assert addr_bad[0].severity == "observe"
        assert addr_bad[0].error_code is None
        assert "Bác" in bad_text[addr_bad[0].start_offset : addr_bad[0].end_offset]

        safe_text = (
            "Bình nhìn ra ngoài cửa sổ lớp học vắng lặng.\n\n"
            "“Tớ thấy con đường kia cô đơn quá, phải tôi luyện mới vững được.”\n\n"
            "“Cậu ơi, đừng nhíu lông mày nữa, chào cậu rồi tớ đi đây.”"
        )
        ver_safe = save_chapter_content(conn, ch["id"], safe_text)
        assert check_chapter_address(conn, ch["id"], ver_safe["id"], safe_text) == []
    finally:
        conn.close()


def test_address_check_by_story_day_and_flashback_scene(tmp_path: Path):
    """5.5: Đổi xưng hô theo ngày truyện và cảnh hồi tưởng ngày cũ dùng đúng hàng hiệu lực của từng cảnh."""
    import json
    from app.storage.library import save_chapter_content, update_chapter_story_days
    from app.world.address_term import change_address_term, create_address_term

    conn, book, ch, an, binh, _ = _seed_address_book(tmp_path)
    try:
        term = create_address_term(
            conn,
            book["id"],
            {
                "speaker_character_id": an["id"],
                "listener_character_id": binh["id"],
                "self_term": "tôi",
                "listener_term": "anh",
                "valid_from_day": 1,
            },
        )
        change_address_term(
            conn,
            term["id"],
            {
                "valid_from_day": 10,
                "self_term": "em",
                "listener_term": "anh",
                "change_reason": "Thân hơn",
            },
        )
        update_chapter_story_days(conn, ch["id"], 12, 12)

        text = (
            "Cảnh hiện tại ở quán cà phê bên góc phố.\n\n"
            "“Tôi đã nói với anh hôm qua rồi.”\n\n"
            "***\n\n"
            "Cảnh hồi tưởng năm năm trước ở ga tàu.\n\n"
            "“Tôi không đi cùng anh đâu.”"
        )
        ver = save_chapter_content(conn, ch["id"], text)
        present_json = json.dumps(
            [
                {"character_id": an["id"], "mode": "active"},
                {"character_id": binh["id"], "mode": "active"},
            ]
        )
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, story_day, day_certainty, is_flashback, time_of_day, location, present_json, summary, hanging, created_at) "
            "VALUES (?, ?, 1, 12, 'exact', 0, 'morning', 'Quán', ?, 'Hiện tại', '', '2026-12-01T00:00:00Z')",
            (ch["id"], ver["id"], present_json),
        )
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, story_day, day_certainty, is_flashback, time_of_day, location, present_json, summary, hanging, created_at) "
            "VALUES (?, ?, 2, 5, 'exact', 1, 'morning', 'Ga tàu', ?, 'Hồi tưởng', '', '2026-12-01T00:00:00Z')",
            (ch["id"], ver["id"], present_json),
        )
        conn.commit()

        hits = check_chapter_address(conn, ch["id"], ver["id"], text)
        # Cảnh 1 (ngày 12): chỉ em/anh hợp lệ -> "Tôi" bị bắt. Cảnh 2 (ngày 5): tôi/anh hợp lệ -> sạch.
        assert len(hits) == 1
        assert hits[0].line == 3
        assert text[hits[0].start_offset : hits[0].end_offset] == "Tôi"
    finally:
        conn.close()


def test_address_check_skips_uncertain_scene_and_outside_dialogue(tmp_path: Path):
    """5.5: Cảnh thiếu hàng address_term, cảnh không rõ người có mặt, và từ ngoài lời thoại đều không bắt."""
    from app.storage.library import save_chapter_content
    from app.world.address_term import create_address_term
    from app.world.chapter_context import update_chapter_context

    conn, book, ch, an, binh, cuong = _seed_address_book(tmp_path)
    try:
        # Không khai báo present_character_ids -> bỏ qua cảnh
        text = (
            "Ngoài lời kể An nghĩ về tao và mày nhưng chưa nói ra.\n\n"
            "“Mày đi đâu đấy?”\n\n"
            "An lặng lẽ nhìn con đường dài phía trước."
        )
        ver = save_chapter_content(conn, ch["id"], text)
        assert check_chapter_address(conn, ch["id"], ver["id"], text) == []

        # Có 3 người [an, binh, cuong] nhưng chỉ khai báo cặp an-binh, thiếu cặp với cuong -> bỏ qua
        create_address_term(
            conn,
            book["id"],
            {
                "speaker_character_id": an["id"],
                "listener_character_id": binh["id"],
                "self_term": "tớ",
                "listener_term": "cậu",
            },
        )
        update_chapter_context(
            conn, ch["id"], {"present_character_ids": [an["id"], binh["id"], cuong["id"]]}
        )
        assert check_chapter_address(conn, ch["id"], ver["id"], text) == []

        # Khi chỉ có an và binh nhưng câu thoại sạch, từ "tao/mày" ở lời kể và suy nghĩ không bị bắt
        update_chapter_context(conn, ch["id"], {"present_character_ids": [an["id"], binh["id"]]})
        narration_only = (
            "Trong đầu An thoảng qua chữ mày với tao nhưng cậu không nói.\n\n"
            "*Mày nghĩ gì thế nhỉ.*\n\n"
            "“Cậu ngồi xuống đây đi.”"
        )
        ver2 = save_chapter_content(conn, ch["id"], narration_only)
        assert check_chapter_address(conn, ch["id"], ver2["id"], narration_only) == []
    finally:
        conn.close()


def test_address_check_coexists_with_update_state_a1_both_directions(tmp_path: Path):
    """5.5 (4d): apply_update_state (A1) và check_chapter_version (ADDR001) không ghi đè lẫn nhau theo cả 2 chiều."""
    from app.pipeline.update_state import apply_update_state
    from app.storage.finding import list_findings
    from app.storage.library import save_chapter_content
    from app.world.address_term import create_address_term
    from app.world.chapter_context import update_chapter_context

    conn, book, ch, an, binh, _ = _seed_address_book(tmp_path)
    try:
        create_address_term(
            conn,
            book["id"],
            {
                "speaker_character_id": an["id"],
                "listener_character_id": binh["id"],
                "self_term": "tớ",
                "listener_term": "cậu",
            },
        )
        update_chapter_context(conn, ch["id"], {"present_character_ids": [an["id"], binh["id"]]})
        content = (
            "Hai đứa ngồi trên bậc thềm sau giờ tan học.\n\n"
            "“Bác ơi, chiều nay có đi học thêm không?”\n\n"
            "Bình ừ rồi thu dọn cặp sách vào túi."
        )
        ver = save_chapter_content(conn, ch["id"], content)
        update_payload = {
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "address_used": [
                {
                    "speaker": f"C-{an['id']}",
                    "listener": f"C-{binh['id']}",
                    "self_term": "cháu",
                    "listener_term": "bác",
                    "quote": "Bác ơi, chiều nay có đi học thêm không?",
                }
            ],
            "review": "",
        }

        # Chiều 1: apply_update_state tạo A1 -> check_chapter_version thêm ADDR001 mà vẫn giữ A1
        apply_update_state(conn, ch["id"], ver["id"], update_payload)
        after_u = list_findings(conn, ch["id"])
        assert [r["rule_id"] for r in after_u] == ["A1"]

        check_chapter_version(conn, ver["id"])
        after_both_1 = sorted(r["rule_id"] for r in list_findings(conn, ch["id"]))
        assert after_both_1 == ["A1", "ADDR001", "HONG_006"]

        # Chiều 2: chạy lại apply_update_state -> giữ nguyên ADDR001/HONG_006 và cập nhật A1
        apply_update_state(conn, ch["id"], ver["id"], update_payload)
        after_both_2 = sorted(r["rule_id"] for r in list_findings(conn, ch["id"]))
        assert after_both_2 == ["A1", "ADDR001", "HONG_006"]
    finally:
        conn.close()


def test_world_mismatch_rules_story_layer_and_transmigration():
    """5.6: Lệch bối cảnh theo 3 trục, story_layer != main và hạ mức xuyên không."""
    medieval = {
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "pre_modern",
        "world_rule_mode": "mundane_realistic",
    }
    transmigration = {
        "cultural_sphere": "east_asian_sinosphere",
        "temporal_era": "pre_modern",
        "world_rule_mode": "mundane_realistic",
        "story_elements": ["transmigration"],
    }
    modern = {
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
    }
    western = {
        "cultural_sphere": "western_euro_american",
        "temporal_era": "pre_modern",
        "world_rule_mode": "magic_supernatural_esoteric",
    }

    # "điện thoại" trong cổ đại bị block BOI-002; ở hiện đại sạch
    phone_text = "Quan huyện rút chiếc điện thoại từ trong tay áo gấm ra nhìn."
    hits_med = [f for f in check_text(phone_text, medieval).findings if f.error_code == "BOI-002"]
    assert len(hits_med) == 1 and hits_med[0].severity == "block"
    assert [f for f in check_text(phone_text, modern).findings if f.error_code == "BOI-002"] == []

    # story_layer != main tắt mọi luật world_mismatch
    assert [
        f
        for f in check_text(phone_text, medieval, story_layer="dream").findings
        if f.error_code in ("BOI-001", "BOI-002", "CONV-004")
    ] == []

    # Xuyên không hạ temporal_era từ block -> observe
    hits_trans = [
        f for f in check_text(phone_text, transmigration).findings if f.error_code == "BOI-002"
    ]
    assert len(hits_trans) == 1 and hits_trans[0].severity == "observe"

    # "3 giây" bị bắt BOI-001 ở cổ đại, còn từ "giây" không kèm số không bị bắt
    sec_bad = "Lưỡi kiếm chỉ chạm vào cổ hắn đúng 3 giây rồi rút về."
    sec_ok = "Hắn đứng lặng trong giây lát rồi buộc lại sợi dây giày cũ."
    assert any(f.error_code == "BOI-001" for f in check_text(sec_bad, medieval).findings)
    assert not any(f.error_code == "BOI-001" for f in check_text(sec_ok, medieval).findings)

    # Từ cổ trong hiện đại đời thường -> CONV-004 block
    modern_bad = "Nhân viên phục vụ cúi đầu gọi: tại hạ xin mời cô nương dùng cà phê."
    assert any(f.error_code == "CONV-004" for f in check_text(modern_bad, modern).findings)
    assert not any(f.error_code == "CONV-004" for f in check_text(modern_bad, medieval).findings)

    # Phương Tây cổ đại dùng trượng -> BOI-003, cây đa -> BOI-004
    west_text = "Hiệp sĩ bước ba trượng qua gốc cây đa dưới ánh trăng lạnh."
    west_codes = {f.error_code for f in check_text(west_text, western).findings}
    assert "BOI-003" in west_codes
    assert "BOI-004" in west_codes

    # Đời thường hiện đại dùng từ tu tiên -> V0 (WRLD007) mức observe
    mundane_cult = "Cậu học sinh giơ tay vận linh khí trước sân trường."
    assert any(
        f.rule_id == "WRLD007" and f.error_code == "V0" and f.severity == "observe"
        for f in check_text(mundane_cult, modern).findings
    )

    # Việt Nam cổ đại đời thường dính từ tu tiên / cổ Hán -> BOI-005
    vn_cult = "Vị đạo hữu ấy vận linh khí ngay giữa sân đình cổ."
    assert any(f.error_code == "BOI-005" for f in check_text(vn_cult, medieval).findings)


def test_check_chapter_version_persists_preserves_statuses_and_empty(tmp_path: Path):
    """5.7 & 5.10: check_chapter_version lưu DB kèm error_code, giữ dismissed/resolved, và xử lý chương rỗng."""
    from app.storage.finding import list_findings, update_finding_status
    from app.storage.library import save_chapter_content
    from app.world.address_term import create_address_term
    from app.world.chapter_context import update_chapter_context

    conn, book, ch, an, binh, _ = _seed_address_book(tmp_path)
    try:
        # Chương rỗng 0 chữ không chia cho 0
        empty_ver = save_chapter_content(conn, ch["id"], "   \n  ")
        empty_rep = check_chapter_version(conn, empty_ver["id"])
        assert empty_rep.words == 0
        assert empty_rep.block_per_1000 == 0.0
        assert empty_rep.observe_per_1000 == 0.0
        assert empty_rep.findings == []
        assert compute_finding_rates([], 0) == (0.0, 0.0)

        create_address_term(
            conn,
            book["id"],
            {
                "speaker_character_id": an["id"],
                "listener_character_id": binh["id"],
                "self_term": "tớ",
                "listener_term": "cậu",
            },
        )
        update_chapter_context(conn, ch["id"], {"present_character_ids": [an["id"], binh["id"]]})

        # Văn bản có cả block (hít một ngụm khí lạnh), density CHU_CHIEC (chữ "chiếc" quá 5‰) và xưng hô ADDR001
        content = (
            "An hít một ngụm khí lạnh trước cảnh tượng ấy! "
            "Cậu nhìn thật kỹ từng chi tiết quanh sân trường! "
            "Lá bàng rơi đầy trên chiếc ghế đá.\n\n"
            "“Bác ơi, đi về thôi!”"
        )
        ver = save_chapter_content(conn, ch["id"], content)
        rep1 = check_chapter_version(conn, ver["id"])
        assert rep1.words > 0
        assert any(f.error_code == "CONV-001" for f in rep1.findings)
        assert any(f.rule_id == "ADDR001" and f.error_code is None for f in rep1.findings)

        saved_rows = list_findings(conn, ch["id"])
        by_rule = {r["rule_id"]: r for r in saved_rows}
        assert "CONV001" in by_rule
        assert by_rule["CONV001"]["error_code"] == "CONV-001"
        assert by_rule["ADDR001"]["error_code"] is None
        assert "CHU_CHIEC" in by_rule

        # Đánh dấu dismissed / resolved rồi chạy lại -> giữ nguyên trạng thái
        update_finding_status(conn, by_rule["CONV001"]["id"], "dismissed")
        update_finding_status(conn, by_rule["CHU_CHIEC"]["id"], "resolved")
        update_finding_status(conn, by_rule["ADDR001"]["id"], "dismissed")

        check_chapter_version(conn, ver["id"])
        reloaded = {r["rule_id"]: r for r in list_findings(conn, ch["id"])}
        assert reloaded["CONV001"]["status"] == "dismissed"
        assert reloaded["CHU_CHIEC"]["status"] == "resolved"
        assert reloaded["ADDR001"]["status"] == "dismissed"
    finally:
        conn.close()


def test_measure_style_rules_on_tmp_corpus(tmp_path: Path):
    """5.9: Công cụ đo experiments.measure_style_rules quét đúng file và tạo 2 báo cáo Markdown."""
    from experiments.measure_style_rules import measure_style_rules

    corpus = tmp_path / "corpus"
    s1 = corpus / "case_alpha"
    s2 = corpus / "case_beta"
    cham_dir = s1 / "cham"
    s1.mkdir(parents=True)
    s2.mkdir(parents=True)
    cham_dir.mkdir(parents=True)

    (s1 / "DAU_VAO.md").write_text("Hắn hít một ngụm khí lạnh.", encoding="utf-8")
    (cham_dir / "chuong_01.md").write_text("Hắn hít một ngụm khí lạnh.", encoding="utf-8")
    (s1 / "chuong_01.md").write_text(
        "Hắn hít một ngụm khí lạnh rồi rút điện thoại ra xem.", encoding="utf-8"
    )
    (s2 / "chuong_01.md").write_text(
        "Vị quan rút điện thoại ra trước mặt lính gác cổ thành.", encoding="utf-8"
    )

    prof_file = tmp_path / "profiles.toml"
    prof_file.write_text(
        "[scenarios.case_alpha]\n"
        'cultural_sphere = "vn_indigenous"\n'
        'temporal_era = "contemporary_modern"\n'
        'world_rule_mode = "mundane_realistic"\n\n'
        "[scenarios.case_beta]\n"
        'cultural_sphere = "vn_indigenous"\n'
        'temporal_era = "pre_modern"\n'
        'world_rule_mode = "mundane_realistic"\n',
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    res = measure_style_rules(corpus, out_dir, scenario_profiles_path=prof_file)
    assert res["chapter_count"] == 2
    assert res["total_block"] >= 2
    codes = {c["error_code"]: c["hit_count"] for c in res["codes"]}
    assert codes["CONV-001"] == 1
    assert codes["BOI-002"] == 1

    summary_md = (out_dir / "bang_so_ma_loi.md").read_text(encoding="utf-8")
    excerpts_md = (out_dir / "cau_bi_bat_theo_ma.md").read_text(encoding="utf-8")
    assert "`CONV-001`" in summary_md
    assert "`BOI-002`" in summary_md
    assert "case_alpha/chuong_01.md" in excerpts_md
    assert "cham/" not in excerpts_md
