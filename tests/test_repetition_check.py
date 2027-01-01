"""Bộ kiểm thử GĐ5 5.2: bảng chapter_stat, ba bộ đếm qua chương, ba luật lặp và get_overused_items."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import sqlite3

from app.repetition_check import (
    BS_03_SIMILE_REPEAT,
    CAM_005_CROSS_CHAPTER,
    LENS_GROUPS,
    SIMILE_MOTIFS,
    SOUND_EFFECT_REPEAT,
    aggregate_lens_counts,
    aggregate_repeated_phrases,
    aggregate_simile_images,
    check_chapter_repetition,
    count_lens_mentions,
    count_repeated_phrases,
    count_simile_images,
    extract_simile_occurrences,
    get_chapter_stat,
    get_overused_items,
    record_chapter_stat,
)
from app.storage.database import apply_migrations, open_database
from app.storage.finding import (
    create_finding,
    list_findings,
    replace_findings,
    update_finding_status,
)
from app.storage.library import (
    create_book,
    create_chapter,
    delete_book,
    purge_book,
    purge_chapter,
    save_chapter_content,
)
from app.style_check.checker import check_chapter_version


def _make_chapter(
    conn: sqlite3.Connection,
    book_id: int,
    number: int,
    content: str,
    *,
    source: str = "manual",
) -> tuple[int, int]:
    ch = create_chapter(conn, book_id, number=number, title=f"Chương {number}")
    ver = save_chapter_content(conn, ch["id"], content, source=source)
    return int(ch["id"]), int(ver["id"])


def test_migration_045_upgrade_from_v44_and_chapter_stat_upsert(tmp_path: Path):
    """Tiêu chí 5.2: DB user_version 44 nâng lên 45, đúng 8 cột 09 §2.1, đo lại không sinh hàng thứ hai."""
    mig_src = Path(__file__).resolve().parent.parent / "app" / "storage" / "migrations"
    schema_path = Path(__file__).resolve().parent.parent / "app" / "storage" / "schema.sql"
    tmp_mig = tmp_path / "migs_44"
    tmp_mig.mkdir()
    for sql_file in sorted(mig_src.glob("*.sql")):
        if int(sql_file.name.split("_", 1)[0]) < 45:
            shutil.copy2(sql_file, tmp_mig / sql_file.name)

    db_file = tmp_path / "upgrade_v44.db"
    raw_conn = sqlite3.connect(str(db_file))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    raw_conn.executescript(schema_path.read_text(encoding="utf-8"))
    apply_migrations(raw_conn, tmp_mig)
    assert raw_conn.execute("PRAGMA user_version").fetchone()[0] == 44
    # Lược đồ 44 chưa có cột mà create_book, get_book đọc nên ghi thẳng.
    book_id = raw_conn.execute(
        "INSERT INTO book (title, created_at, updated_at) VALUES ('Truyện thử nâng cấp', '2026', '2026')"
    ).lastrowid
    ch_id = raw_conn.execute(
        "INSERT INTO chapter (book_id, number, title) VALUES (?, 1, 'Chương 1')", (book_id,)
    ).lastrowid
    ver_draft = raw_conn.execute(
        "INSERT INTO chapter_version (chapter_id, content, sha256, source, created_at) "
        "VALUES (?, 'Anh đứng lặng bên cửa sổ nhìn mưa rơi trên mái ngói cũ.', 'sha', 'ai_draft', '2026')",
        (ch_id,),
    ).lastrowid
    raw_conn.execute("UPDATE chapter SET current_chapter_version_id = ? WHERE id = ?", (ver_draft, ch_id))
    raw_conn.commit()
    raw_conn.close()

    conn = open_database(db_file)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        cols = [
            row[1]
            for row in conn.execute("PRAGMA table_info(chapter_stat)").fetchall()
        ]
        for required_col in (
            "chapter_id",
            "chapter_version_id",
            "word_count",
            "block_per_1000",
            "observe_per_1000",
            "repeated_phrases_json",
            "simile_images_json",
            "lens_counts_json",
        ):
            assert required_col in cols

        stat1 = record_chapter_stat(conn, ver_draft)
        stat2 = record_chapter_stat(
            conn,
            ver_draft,
            block_per_1000=1.25,
            observe_per_1000=3.5,
        )
        assert stat1["chapter_id"] == ch_id
        assert stat1["chapter_version_id"] == ver_draft
        assert stat2["block_per_1000"] == 1.25
        assert stat2["observe_per_1000"] == 3.5

        row_count = conn.execute(
            "SELECT COUNT(*) FROM chapter_stat WHERE chapter_version_id = ?",
            (ver_draft,),
        ).fetchone()[0]
        assert row_count == 1

        ver_refine = save_chapter_content(
            conn,
            ch_id,
            "Anh khép cửa sổ rồi đặt tách trà nóng xuống bàn gỗ.",
            source="ai_refine",
        )
        stat_refine = record_chapter_stat(conn, ver_refine["id"])
        assert stat_refine["chapter_version_id"] == ver_refine["id"]
        assert get_chapter_stat(conn, ver_draft) is not None

        total_rows = conn.execute(
            "SELECT COUNT(*) FROM chapter_stat WHERE chapter_id = ?",
            (ch_id,),
        ).fetchone()[0]
        assert total_rows == 2

        purge_chapter(conn, ch_id)
        remaining = conn.execute(
            "SELECT COUNT(*) FROM chapter_stat WHERE chapter_id = ?",
            (ch_id,),
        ).fetchone()[0]
        assert remaining == 0

        # Kiểm tra purge_book cũng dọn sạch không vướng khóa ngoại
        ch2_id, ver2_id = _make_chapter(conn, book_id, 2, "Gió thổi ngoài sân vắng.")
        record_chapter_stat(conn, ver2_id)
        delete_book(conn, book_id)
        purge_book(conn, book_id)
        assert conn.execute("SELECT COUNT(*) FROM chapter_stat").fetchone()[0] == 0
    finally:
        conn.close()


def test_repeated_phrases_window_filtering_and_cap(tmp_path: Path):
    """Tiêu chí 5.3: 3/5 vào, 2/5 không vào, bỏ tên riêng/xưng hô/hư từ/thoại, tối đa 20 mục."""
    chapters = [
        (
            "Minh Quân bước qua hành lang tối om. "
            "“Ánh đèn chớp tắt liên hồi.” Minh Quân nói. "
            "Sáng nay anh gõ nhẹ mặt bàn gỗ."
        ),
        (
            "Trần Hải bước qua hành lang tối om rồi dừng lại. "
            "“Ánh đèn chớp tắt liên hồi.” cậu bảo. "
            "Tối qua cô gõ nhẹ mặt bàn gỗ."
        ),
        (
            "Lâm Vũ bước qua hành lang tối om giữa đêm khuya. "
            "“Ánh đèn chớp tắt liên hồi.” người kia đáp."
        ),
        "Chiều buông xuống khu vườn vắng bóng người.",
        "Ngoài sân gió thổi qua hàng cau già.",
    ]
    per_ch = [count_repeated_phrases(txt) for txt in chapters]
    agg = aggregate_repeated_phrases(per_ch, min_chapters=3, max_items=20)
    phrases = {item["phrase"]: item for item in agg}

    # "bước qua hành lang tối om" xuất hiện 3/5 chương
    assert any("bước qua hành lang" in p for p in phrases)
    # "gõ nhẹ mặt bàn gỗ" chỉ 2/5 chương -> không vào
    assert not any("mặt bàn gỗ" in p for p in phrases)
    # "ánh đèn chớp tắt liên hồi" chỉ nằm trong lời thoại -> không tính
    assert not any("chớp tắt liên hồi" in p for p in phrases)
    # Tên riêng không lọt vào cụm
    assert not any(
        name in p for p in phrases for name in ("minh", "quân", "trần", "hải", "lâm", "vũ")
    )

    # Giữ tối đa 20 cụm khi > 20 cụm đạt >= 3/5
    synthetic_counts = [{f"cụm thứ {idx:02d} lặp": 2 for idx in range(28)} for _ in range(4)]
    capped = aggregate_repeated_phrases(synthetic_counts, min_chapters=3, max_items=20)
    assert len(capped) == 20


def test_simile_images_bs03_windows_exceptions_and_motifs(tmp_path: Path):
    """Tiêu chí 5.4: ngưỡng 4/5 và 10/30, miễn SAO-007, bỏ hư từ đầu, mô-típ ngọn lửa."""
    db_file = tmp_path / "bs03.db"
    conn = open_database(db_file)
    try:
        book = create_book(conn, "Truyện so sánh", "Mô tả")

        # 5 chương: 3 lần ở 3 chương trước + 1 lần ở chương 4 = 4 lần trong 5 chương
        _make_chapter(conn, book["id"], 1, "Bức thành sừng sững như một bức tường chắn ngang ngõ.")
        _make_chapter(conn, book["id"], 2, "Màn sương dày đặc như những bức tường trắng xóa.")
        _make_chapter(conn, book["id"], 3, "Bóng đêm ép xuống như một bức tường lạnh ngắt.")
        _, v4_over = _make_chapter(
            conn,
            book["id"],
            4,
            "Khói bụi bốc lên như cái bức tường trước mặt, mọi thứ vẫn như thế và hình như đã muộn.",
        )

        # Kiểm tra bỏ hư từ đầu gộp chung "bức tường" và miễn "như thế", "hình như"
        sim4 = count_simile_images(
            "Khói bụi bốc lên như cái bức tường trước mặt, mọi thứ vẫn như thế và hình như đã muộn."
        )
        assert sim4 == {"bức tường": 1}

        rep4 = check_chapter_repetition(conn, v4_over)
        bs03_4 = [f for f in rep4.findings if f.error_code == "BS-03"]
        assert len(bs03_4) == 1
        assert bs03_4[0].source == "repetition"
        assert bs03_4[0].severity == "observe"
        assert bs03_4[0].rule_id == BS_03_SIMILE_REPEAT
        assert "bức tường" in bs03_4[0].advice

        # Nếu chỉ 3 lần (chương 4 có thêm câu không phải so sánh) -> không báo
        ch5 = create_chapter(conn, book["id"], number=5, title="Chương 5")
        v5_under = save_chapter_content(
            conn,
            ch5["id"],
            "Mọi việc vẫn như thế, như vậy, hình như trời sắp sáng nhưng dường như gió chưa lặng.",
        )
        rep5 = check_chapter_repetition(conn, v5_under["id"])
        assert [f for f in rep5.findings if f.error_code == "BS-03"] == []

        # Thử ngưỡng 10 lần trong 30 chương (mỗi cửa sổ 5 chương đều <= 3) + mô-típ "ngọn lửa"
        book2 = create_book(conn, "Truyện dài 30 chương", "Mô tả")
        for num in range(1, 29):
            # Đặt 1 lần ở các chương 1, 4, 7, 10, 13, 16, 19, 22, 25 -> 9 lần trong 28 chương (mỗi 5 ch <= 2)
            if num in (1, 4, 7, 10, 13, 16, 19, 22, 25):
                txt = "Trong lồng ngực bùng lên tựa như một ngọn lửa âm ỉ mãi không tắt."
            else:
                txt = "Ngoài hiên nắng nhẹ trải dài trên sân gạch."
            _, vid = _make_chapter(conn, book2["id"], num, txt)
            if num % 2 == 0:
                record_chapter_stat(conn, vid)

        # Chương 29 có lần thứ 10 của mô-típ "ngọn lửa" (đồng thời test "như một ngọn lửa" không đếm đôi)
        assert "ngọn lửa" in SIMILE_MOTIFS
        assert count_simile_images("Ánh mắt sáng rực như một ngọn lửa giữa đêm.") == {"ngọn lửa": 1}
        _, v29 = _make_chapter(
            conn,
            book2["id"],
            29,
            "Ý chí cháy rực như một ngọn lửa giữa đêm trường.",
        )
        rep29 = check_chapter_repetition(conn, v29)
        bs03_29 = [f for f in rep29.findings if f.error_code == "BS-03"]
        assert len(bs03_29) == 1
        assert "10 lần" in bs03_29[0].advice
    finally:
        conn.close()


def test_window_skips_empty_deleted_and_uses_current_version_only(tmp_path: Path):
    """Tiêu chí 5.5: chương rỗng và chương xóa không chiếm chỗ cửa sổ; chương trước dùng bản hiện hành."""
    db_file = tmp_path / "window.db"
    conn = open_database(db_file)
    try:
        book = create_book(conn, "Truyện cửa sổ", "Mô tả")
        # Ch1..Ch3 có "như một chiếc lá", Ch4 rỗng, Ch5 bị xóa mềm, Ch6 có "như một chiếc lá"
        # -> 5 chương có nội dung liền trước Ch6 gồm Ch1, Ch2, Ch3 => tổng 4 lần trong cửa sổ 5!
        _, v1 = _make_chapter(conn, book["id"], 1, "Cánh cửa khẽ rung như một chiếc lá mùa thu.")
        # Ch1 có bản cũ khác hẳn, nhưng bản hiện hành mới có "chiếc lá"
        _ = v1
        ch2 = create_chapter(conn, book["id"], number=2, title="Chương 2")
        save_chapter_content(conn, ch2["id"], "Bản cũ có như một tảng đá lăn xuống dốc.")
        save_chapter_content(conn, ch2["id"], "Cậu đứng run rẩy như một chiếc lá trước gió.")

        # Chương có bản cũ chứa "tảng đá" 3 lần -> không được đếm ở cửa sổ vì đã đổi bản hiện hành
        _make_chapter(conn, book["id"], 3, "Tờ giấy bay vèo như một chiếc lá mỏng.")

        # Chương 4 không có nội dung (chỉ khoảng trắng)
        _make_chapter(conn, book["id"], 4, "   \n  ")
        # Chương 5 không có chapter_version
        create_chapter(conn, book["id"], number=5, title="Chương 5 rỗng")
        # Chương 6 bị đánh dấu deleted = 1
        ch_del, _ = _make_chapter(conn, book["id"], 6, "Gió thổi mạnh như một tảng đá.")
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch_del,))
        conn.commit()

        # Chương 7 là bản nháp (chưa gán current nếu ta giữ bản hiện hành khác)
        ch7 = create_chapter(conn, book["id"], number=7, title="Chương 7")
        v7_curr = save_chapter_content(conn, ch7["id"], "Ngoài sân trời quang đãng.")
        # Truyền một phiên bản nháp chưa thành hiện hành (insert thẳng để mô phỏng nháp chưa thay current)
        cur = conn.execute(
            "INSERT INTO chapter_version (chapter_id, content, sha256, source, created_at) "
            "VALUES (?, ?, 'draftsha', 'ai_draft', '2026-12-02T00:00:00Z')",
            (ch7["id"], "Bàn tay run lên như một chiếc lá khô."),
        )
        v7_draft_id = int(cur.lastrowid)
        conn.commit()
        assert v7_curr["id"] != v7_draft_id

        rep = check_chapter_repetition(conn, v7_draft_id)
        bs03 = [f for f in rep.findings if f.error_code == "BS-03"]
        assert len(bs03) == 1
        assert "chiếc lá" in bs03[0].advice
        assert "tảng đá" not in bs03[0].advice
    finally:
        conn.close()


def test_cam005_cross_chapter_dialogue_and_flashback_exemptions(tmp_path: Path):
    """Tiêu chí 5.6: >2 cụm trong 2 chương liền trước báo; chương thứ 3, lời thoại, hồi tưởng chắc chắn miễn."""
    db_file = tmp_path / "cam005.db"
    conn = open_database(db_file)
    try:
        book = create_book(conn, "Truyện cử chỉ", "Mô tả")
        # Chương 1 (cách 3 so với Ch4): chỉ có "nhún vai"
        _make_chapter(conn, book["id"], 1, "Cậu nhún vai rồi bước thẳng ra sân.")
        # Chương 2 (cách 2 so với Ch4): có "nhíu mày", "bàn tay siết chặt" (cooccur)
        _make_chapter(conn, book["id"], 2, "Ông nhíu mày nhìn trang giấy, bàn tay siết chặt lại.")
        # Chương 3 (liền trước Ch4): có "mím môi" (cooccur) và "nghiến răng"
        _make_chapter(conn, book["id"], 3, "Cô mím chặt môi không nói, cậu nghiến răng chịu đựng.")

        # Chương 4: có 3 cụm trùng với Ch2/Ch3 ("nhíu mày", "bàn tay siết chặt", "mím môi") -> báo CAM-005
        # Cụm "nhún vai" chỉ có ở Ch1 (cách 3 chương) -> không tính vàoshared_keys
        # Cụm "nghiến răng" chỉ nằm trong thoại -> không tính
        ch4_text = (
            "Anh nhíu mày nhìn lá thư. Bàn tay anh siết chặt bên hông. "
            "Cô mím môi quay đi, lát sau anh lại nhíu mày. "
            "Cậu nhún vai mặc kệ. "
            "“Đừng nghiến răng thế.” cô bảo."
        )
        ch4_id, v4_id = _make_chapter(conn, book["id"], 4, ch4_text)
        rep4 = check_chapter_repetition(conn, v4_id)
        cam5 = [f for f in rep4.findings if f.error_code == "CAM-005"]
        # 2 lần "nhíu mày" + 1 lần "bàn tay siết chặt" + 1 lần "mím môi" = 4 chỗ
        assert len(cam5) == 4
        assert all(f.rule_id == CAM_005_CROSS_CHAPTER and f.source == "repetition" for f in cam5)
        matched_spans = [ch4_text[f.start_offset : f.end_offset].lower() for f in cam5]
        assert not any("nhún vai" in sp or "nghiến răng" in sp for sp in matched_spans)
        assert not any("nhún vai" in f.advice or "nghiến răng" in f.advice for f in cam5)
        assert any("chương 2" in f.advice for f in cam5)
        assert any("chương 3" in f.advice for f in cam5)

        # Chỉ 2 cụm trùng (không có "mím môi" trong K) -> không báo CAM-005
        v4_two = save_chapter_content(
            conn,
            ch4_id,
            "Anh nhíu mày nhìn lá thư. Bàn tay anh siết chặt. “Cô mím môi thế làm gì.” cậu nói.",
        )
        rep4_two = check_chapter_repetition(conn, v4_two["id"])
        assert [f for f in rep4_two.findings if f.error_code == "CAM-005"] == []

        # Hồi tưởng xác định từ dàn ý (chapter_plan.outline_json): cảnh 2 là hồi tưởng -> cụm ở cảnh 2 miễn
        text_two_scenes = (
            "Anh nhíu mày nhìn lá thư. Bàn tay siết chặt lại.\n"
            "***\n"
            "Cô mím môi ngồi bên hiên cũ nhớ lại chuyện xưa."
        )
        v4_fb = save_chapter_content(conn, ch4_id, text_two_scenes)
        outline_data = {
            "scenes": [
                {"flashback_day": None},
                {"flashback_day": 1},
            ]
        }
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-02T00:00:00Z', '2026-12-02T00:00:00Z')",
            (ch4_id, json.dumps(outline_data)),
        )
        conn.commit()
        rep_fb_outline = check_chapter_repetition(conn, v4_fb["id"])
        assert [f for f in rep_fb_outline.findings if f.error_code == "CAM-005"] == []

        # Nếu số cảnh dàn ý lệch (3 cảnh vs 2 cảnh trên trang) -> không xác định chắc -> không miễn -> báo
        conn.execute(
            "UPDATE chapter_plan SET outline_json = ? WHERE chapter_id = ?",
            (json.dumps({"scenes": [{"flashback_day": None}, {"flashback_day": 1}, {"flashback_day": None}]}), ch4_id),
        )
        conn.commit()
        rep_mismatch = check_chapter_repetition(conn, v4_fb["id"])
        assert len([f for f in rep_mismatch.findings if f.error_code == "CAM-005"]) == 3

        # Hồi tưởng xác định từ bảng scene (tầng 1): ưu tiên hơn dàn ý lệch -> miễn lại
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, story_day, day_certainty, is_flashback, created_at) "
            "VALUES (?, ?, 1, 5, 'exact', 0, '2026-12-02T00:00:00Z'), "
            "(?, ?, 2, 1, 'exact', 1, '2026-12-02T00:00:00Z')",
            (ch4_id, v4_fb["id"], ch4_id, v4_fb["id"]),
        )
        conn.commit()
        rep_fb_scene = check_chapter_repetition(conn, v4_fb["id"])
        assert [f for f in rep_fb_scene.findings if f.error_code == "CAM-005"] == []
    finally:
        conn.close()


def test_sound_effect_repeat_normalization_and_threshold(tmp_path: Path):
    """Tiêu chí 5.7: 3 lần báo V0, 2 lần không báo; 'Cạch.', 'cạch!', 'CẠCH…' gộp là một."""
    db_file = tmp_path / "sound.db"
    conn = open_database(db_file)
    try:
        book = create_book(conn, "Truyện tiếng động", "Mô tả")
        _, v_two = _make_chapter(
            conn,
            book["id"],
            1,
            "Cạch.\n\nAnh mở cửa bước vào.\n\ncạch!\n\n“Ai đấy?” cô hỏi.",
        )
        rep_two = check_chapter_repetition(conn, v_two)
        assert [f for f in rep_two.findings if f.rule_id == SOUND_EFFECT_REPEAT] == []

        _, v_three = _make_chapter(
            conn,
            book["id"],
            2,
            "Cạch.\n\nAnh mở cửa.\n\ncạch!\n\nCánh cổng khép lại.\n\nCẠCH…",
        )
        rep_three = check_chapter_repetition(conn, v_three)
        sound_hits = [f for f in rep_three.findings if f.rule_id == SOUND_EFFECT_REPEAT]
        assert len(sound_hits) == 3
        assert all(
            f.source == "repetition" and f.severity == "observe" and f.error_code == "V0"
            for f in sound_hits
        )
    finally:
        conn.close()


def test_lens_counter_groups_exceptions_dialogue_and_no_findings(tmp_path: Path):
    """Tiêu chí 5.8: đếm đúng 7 nhóm, miễn từ ghép, bỏ thoại, không sinh finding."""
    sample = (
        "Ánh mắt cậu dừng trên đôi mắt cô gái. "
        "Lòng bàn tay anh nắm chặt, ngón tay gõ nhẹ. "
        "Khóe môi cô hơi cong rồi mỉm cười nhẹ nhàng. "
        "Anh thở dài rồi nín thở chờ đợi. "
        "Giọng nói trầm thấp vang lên khi cô thì thầm. "
        "Trái tim đập nhanh trong lồng ngực. "
        "Khoảng lặng kéo dài trong yên lặng. "
        "Họ bàn chuyện ra mắt, tìm mắt xích, chữa mắt cá, giữ môi trường, làm môi giới, tập hít đất. "
        "“Đôi mắt và bàn tay và nụ cười và hơi thở và giọng nói và trái tim và im lặng!” anh nói."
    )
    counts = count_lens_mentions(sample)
    assert set(counts.keys()) == set(LENS_GROUPS.keys())
    assert counts == {
        "eyes": 2,
        "hands": 3,
        "mouth_smile": 2,
        "breath": 2,
        "voice": 2,
        "heart": 2,
        "silence": 2,
    }

    agg = aggregate_lens_counts([counts, counts])
    assert agg["eyes"] == 4
    assert agg["hands"] == 6

    db_file = tmp_path / "lens.db"
    conn = open_database(db_file)
    try:
        book = create_book(conn, "Truyện ống kính", "Mô tả")
        _, vid = _make_chapter(conn, book["id"], 1, sample)
        stat = record_chapter_stat(conn, vid)
        assert stat["lens_counts_json"] == counts
        rep = check_chapter_repetition(conn, vid)
        assert rep.findings == []
    finally:
        conn.close()


def test_finding_persistence_preserves_dismissed_and_other_sources(tmp_path: Path):
    """Tiêu chí 5.9: chạy lại không nhân đôi, giữ dismissed, giữ nguyên rule và address (ADDR001, A1)."""
    db_file = tmp_path / "findings.db"
    conn = open_database(db_file)
    try:
        book = create_book(conn, "Truyện phát hiện", "Mô tả")
        _, v1 = _make_chapter(
            conn,
            book["id"],
            1,
            "Cạch.\n\nAnh cảm thấy vô cùng bình thường.\n\nCạch!\n\nCạch…",
        )
        # Có sẵn phát hiện rule và address (ADDR001 và A1)
        check_chapter_version(conn, v1)
        create_finding(
            conn,
            v1,
            {
                "source": "address",
                "rule_id": "A1",
                "error_code": None,
                "severity": "observe",
                "start_offset": None,
                "end_offset": None,
                "excerpt": "Anh - em",
                "advice": "Lệch xưng hô A1.",
            },
        )
        replace_findings(
            conn,
            v1,
            "address",
            [
                {
                    "source": "address",
                    "rule_id": "ADDR001",
                    "error_code": None,
                    "severity": "observe",
                    "start_offset": 0,
                    "end_offset": 3,
                    "excerpt": "Cạch",
                    "advice": "Xưng hô cảnh.",
                }
            ],
            rule_id="ADDR001",
        )
        conn.commit()

        rep1 = check_chapter_repetition(conn, v1)
        assert len(rep1.findings) == 3

        ch1_id = conn.execute(
            "SELECT chapter_id FROM chapter_version WHERE id = ?", (v1,)
        ).fetchone()[0]
        rep_rows = [
            f for f in list_findings(conn, int(ch1_id)) if f["source"] == "repetition"
        ]
        assert len(rep_rows) == 3
        update_finding_status(conn, int(rep_rows[0]["id"]), "dismissed")

        # Chạy lại lần 2
        rep2 = check_chapter_repetition(conn, v1)
        assert len(rep2.findings) == 3

        all_after = list_findings(conn, int(ch1_id))
        rep_after = [f for f in all_after if f["source"] == "repetition"]
        assert len(rep_after) == 3
        dismissed_ids = {f["id"] for f in rep_after if f["status"] == "dismissed"}
        assert len(dismissed_ids) == 1

        addr_rules = {f["rule_id"] for f in all_after if f["source"] == "address"}
        assert {"A1", "ADDR001"}.issubset(addr_rules)
        assert any(f["source"] == "rule" for f in all_after)
        assert rep2.observe_per_1000 > 0
    finally:
        conn.close()


def test_get_overused_items_short_books_ordering_and_exclusions(tmp_path: Path):
    """Tiêu chí 5.10: sách < 3 chương có nội dung trả rỗng; tối đa 20; xếp đúng; không gồm ch N/ống kính/CAM-005."""
    db_file = tmp_path / "overused.db"
    conn = open_database(db_file)
    try:
        book_short = create_book(conn, "Truyện ngắn", "Mô tả")
        ch_a, _ = _make_chapter(
            conn,
            book_short["id"],
            1,
            "Gió thổi như một bức tường. Lại như một bức tường. Rồi như một bức tường.",
        )
        ch_b, _ = _make_chapter(
            conn,
            book_short["id"],
            2,
            "Cũng như một bức tường đứng sừng sững. Ngoài sân có ánh mắt và bàn tay.",
        )
        assert get_overused_items(conn, ch_a) == []
        assert get_overused_items(conn, ch_b) == []

        # Sách đủ 4 chương có nội dung
        book = create_book(conn, "Truyện đủ chương", "Mô tả")
        # Ch1..Ch3: cụm "bước qua hành lang" (tổng 4 lần, 3 chương), hình ảnh "tia chớp" (4 lần, 3 chương)
        # Cả hai đều count = 4 -> simile ("tia chớp") phải xếp trước phrase ("bước qua hành lang")
        # Thêm nhiều câu ánh mắt/bàn tay (ống kính) và nhíu mày (CAM-005) -> không được lọt vào danh sách
        _make_chapter(
            conn,
            book["id"],
            1,
            (
                "Anh nhíu mày bước qua hành lang sáng sớm. Ánh mắt và bàn tay đặt trên bàn. "
                "Lưỡi kiếm lóe lên như một tia chớp rồi biến mất, nhanh như một tia chớp."
            ),
        )
        _make_chapter(
            conn,
            book["id"],
            2,
            (
                "Cô nhíu mày bước qua hành lang vắng. Đôi chân bước qua hành lang lần nữa. "
                "Ánh đèn vụt qua như một tia chớp giữa màn mưa."
            ),
        )
        _make_chapter(
            conn,
            book["id"],
            3,
            (
                "Họ nhíu mày bước qua hành lang chiều tà. "
                "Bước chân lao tới như một tia chớp làm gió rít lên."
            ),
        )
        # Chương 4 có hình ảnh mới "ngôi sao" lặp nhiều lần ngay trong chính chương 4 -> KHÔNG được tính vào danh sách của Ch4!
        ch4_id, _ = _make_chapter(
            conn,
            book["id"],
            4,
            " ".join(["Đèn sáng như một ngôi sao."] * 6),
        )

        items = get_overused_items(conn, ch4_id, limit=20)
        assert len(items) <= 20
        assert len(items) >= 2
        phrases_only = [it["phrase"] for it in items]
        assert "ngôi sao" not in phrases_only
        assert "nhíu mày" not in phrases_only
        assert "ánh mắt" not in phrases_only
        assert "bàn tay" not in phrases_only

        # Kiểm tra xếp hạng: count giảm dần, bằng nhau simile trước phrase
        tia_chop_idx = phrases_only.index("tia chớp")
        lang_idx = phrases_only.index("bước qua hành lang")
        assert items[tia_chop_idx]["kind"] == "simile"
        assert items[lang_idx]["kind"] == "phrase"
        assert items[tia_chop_idx]["count"] == items[lang_idx]["count"] == 4
        assert tia_chop_idx < lang_idx

        # Kiểm tra tính nhất quán giữa đọc chapter_stat và đếm thẳng từ chữ
        for num in (1, 2, 3):
            ver_row = conn.execute(
                "SELECT current_chapter_version_id FROM chapter WHERE book_id = ? AND number = ?",
                (book["id"], num),
            ).fetchone()
            record_chapter_stat(conn, int(ver_row[0]))
        items_from_stat = get_overused_items(conn, ch4_id, limit=20)
        assert items_from_stat == items
    finally:
        conn.close()


def test_motif_only_counted_after_simile_marker():
    """Sửa lần 1 (điểm 1): mô-típ chỉ tính khi nằm trong tối đa 4 âm tiết sau chữ so sánh, không đếm đôi."""
    # Ca dương: "như một sợi dây" và "như chìm vào bóng tối"
    pos_text = "Cảm giác căng ra như một sợi dây, đầu óc như chìm vào bóng tối."
    assert count_simile_images(pos_text) == {"sợi dây": 1, "bóng tối": 1}
    assert len(extract_simile_occurrences(pos_text)) == 2

    # Ca âm: nghĩa đen ngoài chữ so sánh hoặc vượt quá 4 âm tiết sau chữ so sánh
    neg_text = (
        "Cậu tháo sợi dây chun buộc hộp rồi nằm trong bóng tối ngăn kéo. "
        "Anh nhớ lại cảnh tượng như một buổi chiều mùa thu năm ấy khi bóng tối ập tới."
    )
    counts = count_simile_images(neg_text)
    assert "sợi dây" not in counts
    assert "bóng tối" not in counts


def test_simile_conjunction_and_verb_exceptions():
    """Sửa lần 1 (điểm 2): miễn 'như' liên từ và 'tựa' động từ theo 07 §10; giữ 'tựa như' và 'như' so sánh."""
    neg_text = (
        "Như đã nói ở trên, mọi thứ vẫn như mọi khi. "
        "Cô làm việc như thường lệ và như trước đây. "
        "Cũng như anh, cậu chỉ đứng tựa vào tường, tựa lưng vào vách, "
        "tựa đầu lên tay rồi tựa cửa nhìn ra ngoài."
    )
    assert count_simile_images(neg_text) == {}

    pos_text = "Ánh mắt rực sáng tựa như ngọn lửa, dáng đứng vững như bức tường."
    assert count_simile_images(pos_text) == {"ngọn lửa": 1, "bức tường": 1}


def test_the_compound_vs_modal_phrase_repetition():
    """Sửa lần 1 (điểm 3): 'khu tập thể' giữ đủ chữ; 'có thể'/'không thể' vẫn là hư từ."""
    from app.style_check.checker import check_text

    chapters = [
        "Sáng nào ông cũng đi qua cổng khu tập thể cũ. Anh có thể đi làm, việc đó không thể hoãn.",
        "Chiều đến, xe dừng trước cổng khu tập thể vắng. Cô có thể về sớm nhưng không thể quên.",
        "Đêm xuống ở cổng khu tập thể yên ắng. Họ có thể nói chuyện nhưng không thể ồn ào.",
        "Trời đổ mưa ngoài phố. Có thể hôm nay nghỉ, không thể đi xa.",
        "Nắng lên trên mái ngói. Mọi chuyện đều có thể đổi khác, không thể đoán trước.",
    ]
    per_ch = [count_repeated_phrases(txt) for txt in chapters]
    agg = aggregate_repeated_phrases(per_ch, min_chapters=3, max_items=20)
    phrases = [item["phrase"] for item in agg]

    assert "cổng khu tập thể" in phrases
    assert "cổng khu tập" not in phrases
    assert not any("có thể" in p or "không thể" in p for p in phrases)

    # Trong một chương: không bắt 'có thể', bắt tên món đồ nhắc đủ năm chữ từ ba lần
    style_text = (
        "Anh có thể đi bộ. Cô có thể đọc sách. Cậu có thể nghỉ ngơi. Họ có thể quay lại. "
        "Sáng nay anh qua khu tập thể xập xệ. Trưa anh ghé khu tập thể xập xệ. Tối anh về khu tập thể xập xệ."
    )
    rep = check_text(style_text)
    nhip5_excerpts = [
        style_text[f.start_offset : f.end_offset].lower()
        for f in rep.findings
        if f.error_code == "NHIP-005" and f.start_offset is not None and f.end_offset is not None
    ]
    assert not any("có thể" in ex for ex in nhip5_excerpts)
    assert any("khu tập thể" in ex for ex in nhip5_excerpts)

