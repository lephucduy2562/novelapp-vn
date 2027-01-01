"""Test GD5-NV10 Nhóm C: khớp tên dùng chung (C1), quét tên mới (C2), quét ô thẻ rỗng nghĩa (C3), lọc tên truyện NHIP-005 & Đã dùng nhiều (C4)."""

from __future__ import annotations

import json
from pathlib import Path
import unicodedata

from app.pipeline.card_suggest import _attach_runtime_checks
from app.pipeline.summarize import apply_summary
from app.repetition_check.checker import get_overused_items
from app.storage import (
    create_book,
    create_chapter,
    list_findings,
    open_database,
    save_chapter_content,
)
from app.style_check.checker import check_chapter_version
from app.world import (
    create_character,
    list_proposals,
    load_character_card_schema,
)
from app.world.card_quality import load_generic_card_phrases, scan_generic_card_phrases
from app.world.name_match import (
    extract_vietnamese_onset,
    match_character_name,
    scan_new_character_name,
)


# =============================================================================
# C1 — Hàm khớp tên dùng chung
# =============================================================================


def test_c1_match_character_name_three_outcomes_and_diacritics() -> None:
    chars = [
        {"id": 1, "name": "Minh", "aliases": ["Cậu Minh", "A Bảo"], "deleted": 0},
        {"id": 2, "name": "Mình", "aliases": ["A Bảo"], "deleted": 0},
        {"id": 3, "name": "Ngọc Anh", "aliases": ["Bé Ngọc"], "deleted": 0},
    ]

    # Khớp một người (tên chính, tên gọi khác, NFC vs NFD, khác hoa thường)
    r1 = match_character_name("minh", chars)
    assert r1.status == "matched" and r1.character_id == 1 and r1.matched_ids == (1,)

    r2 = match_character_name(unicodedata.normalize("NFD", "Mình"), chars)
    assert r2.status == "matched" and r2.character_id == 2 and r2.matched_ids == (2,)
    assert r1.character_id != r2.character_id  # "Minh" khác "Mình"

    r_alias = match_character_name("  bé   ngọc ", chars)
    assert r_alias.status == "matched" and r_alias.character_id == 3

    # Không khớp
    r_none = match_character_name("Tuấn", chars)
    assert r_none.status == "not_found" and r_none.character_id is None and r_none.matched_ids == ()

    # Mơ hồ (khớp nhiều người -> không chọn bừa)
    r_amb = match_character_name("A Bảo", chars)
    assert r_amb.status == "ambiguous" and r_amb.character_id is None and r_amb.matched_ids == (1, 2)


# =============================================================================
# C2 — Bộ quét tên người mới
# =============================================================================


def test_c2_scan_new_character_name_all_three_rules_and_proposal_ui(tmp_path: Path) -> None:
    # Kiểm tách âm đầu 2, 3 chữ cái
    assert extract_vietnamese_onset("Nghĩa") == "ngh"
    assert extract_vietnamese_onset("Ngọc") == "ng"
    assert extract_vietnamese_onset("Nhung") == "nh"
    assert extract_vietnamese_onset("Thanh") == "th"
    assert extract_vietnamese_onset("Trinh") == "tr"
    assert extract_vietnamese_onset("Đức") == "đ"
    assert extract_vietnamese_onset("Dũng") == "d"

    existing = [
        {"id": 1, "name": "Nguyễn Thị Mai", "deleted": 0},
        {"id": 2, "name": "Trần Văn Nam", "deleted": 0},
        {"id": 3, "name": "Lê Thị Ngọc", "deleted": 0},
    ]

    # 1. Trùng họ và tên đệm (tên >= 3 chữ) -> bắt; khác đệm -> không bắt
    w_sm = scan_new_character_name("Nguyễn Thị Hoa", existing)
    assert any(
        w["code"] == "NAME_SAME_SURNAME_MIDDLE"
        and w["message"] == "Tên này trùng họ và tên đệm với Nguyễn Thị Mai."
        for w in w_sm
    )
    w_diff_mid = scan_new_character_name("Nguyễn Văn Hoa", existing)
    assert not any(w["code"] == "NAME_SAME_SURNAME_MIDDLE" for w in w_diff_mid)

    # 2. Trùng tên gọi (chữ cuối) -> bắt; "Mãi" khác "Mai" -> không bắt
    w_given = scan_new_character_name("Phạm Thu Mai", existing)
    assert any(
        w["code"] == "NAME_SAME_GIVEN"
        and w["message"] == "Tên này trùng tên gọi với Nguyễn Thị Mai."
        for w in w_given
    )
    w_diff_tone = scan_new_character_name("Phạm Thu Mãi", existing)
    assert not any(w["code"] == "NAME_SAME_GIVEN" for w in w_diff_tone)

    # 3. Quá nửa cùng âm đầu (dàn sau thêm >= 4 người):
    # existing_onset có 2 người âm 'th' + 1 người âm 'l'; thêm người thứ 4 âm 'th' -> 3/4 > 50% -> bắt!
    existing_onset = [
        {"id": 1, "name": "Lê Thành", "deleted": 0},
        {"id": 2, "name": "Trần Thảo", "deleted": 0},
        {"id": 3, "name": "Đỗ Lan", "deleted": 0},
    ]
    w_onset = scan_new_character_name("Phạm Thu", existing_onset)
    assert any(
        w["code"] == "NAME_ONSET_MAJORITY"
        and w["message"] == 'Quá nửa số người trong truyện có tên bắt đầu bằng âm "th".'
        for w in w_onset
    )
    # Ca âm: đúng một nửa (2/4) -> không bắt; dàn nhỏ (< 4) -> không bắt
    w_half = scan_new_character_name("Phạm Linh", existing_onset)
    assert not any(w["code"] == "NAME_ONSET_MAJORITY" for w in w_half)
    w_small = scan_new_character_name("Phạm Thu", existing_onset[:2])
    assert not any(w["code"] == "NAME_ONSET_MAJORITY" for w in w_small)

    # Tích hợp vào proposal character_new khi summarize tạo người mới
    conn = open_database(tmp_path / "c2.db")
    try:
        book = create_book(conn, "Truyện C2")
        lan = create_character(conn, book["id"], {"name": "Nguyễn Thị Lan", "tier": "main"})
        ch = create_chapter(conn, book["id"], "Chương 1", number=1)
        ver = save_chapter_content(conn, ch["id"], "Nguyễn Thị Hoa bước tới chào Nguyễn Thị Lan.")
        apply_summary(
            conn,
            ch["id"],
            ver["id"],
            {
                "scenes": [
                    {
                        "scene_index": 1,
                        "location": "Sân",
                        "time_of_day": "morning",
                        "time_expr": {"text": "", "anchor": "previous_scene", "offset_days": 0, "certainty": "unknown"},
                        "present": [
                            {"character": f"C-{lan['id']}", "mode": "active"},
                            {"character": "Nguyễn Thị Hoa", "mode": "active"},
                        ],
                        "summary": "Hoa chào Lan.",
                    }
                ],
                "events": [
                    {
                        "scene_index": 1,
                        "content": "Nguyễn Thị Hoa chào Lan.",
                        "participants": [f"C-{lan['id']}", "Nguyễn Thị Hoa"],
                        "hidden_witnesses": [],
                        "kind": "talk",
                        "quote": "Nguyễn Thị Hoa bước tới chào Nguyễn Thị Lan.",
                    }
                ],
                "chapter_summary": ("Nguyễn Thị Hoa bước tới sân nhà chào Nguyễn Thị Lan trong buổi sáng nắng nhẹ rồi hai người trò chuyện một lúc. " * 4).strip(),
                "one_line": "Hoa gặp Lan.",
                "new_names": [{"name": "Nguyễn Thị Hoa", "kind": "person", "note": "Hàng xóm mới."}],
                "ends_at": {"location": "Sân", "hanging": "Đang nói chuyện."},
            },
        )
        props = [p for p in list_proposals(conn, ch["id"]) if p["kind"] == "character_new"]
        assert len(props) == 1
        nws = props[0]["current"]["name_warnings"]
        assert any(w["message"] == "Tên này trùng họ và tên đệm với Nguyễn Thị Lan." for w in nws)
    finally:
        conn.close()

    # Kiểm tĩnh JS findings.js hiện name_warnings
    repo_root = Path(__file__).resolve().parent.parent
    findings_js = (repo_root / "web" / "js" / "findings.js").read_text(encoding="utf-8")
    assert "item.current.name_warnings" in findings_js


# =============================================================================
# C3 — Quét ô thẻ rỗng nghĩa (file dữ liệu + card_suggest + JS tĩnh)
# =============================================================================


def test_c3_generic_card_phrases_scanner_and_card_suggest(tmp_path: Path) -> None:
    phrases = load_generic_card_phrases()
    assert list(phrases) == ["rất xinh", "khí chất", "cuốn hút", "đầy mâu thuẫn", "phức tạp"]

    # Ca dương: bắt "khí chất" (kể cả NFD và viết hoa) đúng câu chốt
    hits = scan_generic_card_phrases(unicodedata.normalize("NFD", "Cô ấy có Khí Chất rất riêng."))
    assert len(hits) == 1
    assert hits[0]["code"] == "CARD_GENERIC_PHRASE"
    assert hits[0]["message"] == 'Ô này còn chung chung ("khí chất"), nên viết rõ hơn.'

    # Ca âm: câu cụ thể bình thường -> không bắt
    assert scan_generic_card_phrases("Giọng nói trầm, đi đứng chậm rãi, hay đeo đồng hồ dây da cũ.") == []

    # Tích hợp trong _attach_runtime_checks của card_suggest (cả C3 và B7)
    conn = open_database(tmp_path / "c3.db")
    try:
        book = create_book(conn, "Truyện C3")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        schema = load_character_card_schema()
        payload = {
            "routed": [],
            "filtered": [],
            "similar_to": [],
            "options": [
                {
                    "summary": "Hướng 1",
                    "fields": {
                        "identity": "Thợ may trẻ có khí chất điềm đạm.",
                        "appearance": "Mặc áo sơ mi trắng 你好.",
                    },
                }
            ],
            "thin": {"identity": "Thợ may phố cũ."},
        }
        enriched = _attach_runtime_checks(conn, book["id"], lan["id"], payload, schema, "main", None)
        opt_fw = enriched["checks"]["options"][0]["field_warnings"]
        assert any(w["message"] == 'Ô này còn chung chung ("khí chất"), nên viết rõ hơn.' for w in opt_fw["identity"])
        assert any(w["message"] == "Ô này có chữ không phải tiếng Việt: 你好." for w in opt_fw["appearance"])
        assert enriched["checks"]["thin"]["field_warnings"] == {}
    finally:
        conn.close()


# =============================================================================
# C4 — Lọc tên gọi của truyện (sổ + dàn ý đã duyệt + bản giao) cho NHIP-005 và Đã dùng nhiều
# =============================================================================


def test_c4_story_terms_filter_from_outline_and_brief_for_nhip005_and_overused(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "c4.db")
    try:
        book = create_book(conn, "Truyện C4")
        book_id = book["id"]
        # 3 chương trước đều nhắc cả "ngăn kéo khóa đồng" (tên đồ vật chỉ có trong dàn ý ch4) và "khẽ gật đầu" (lối tả quen tay)
        prev_texts = [
            "Buổi sáng, bà cụ mở ngăn kéo khóa đồng lấy sổ sách; cậu bé đứng cạnh khẽ gật đầu.",
            "Chiều mưa, người gác kho kéo ngăn kéo khóa đồng ra xem lại; cô gái khẽ gật đầu đồng tình.",
            "Tối muộn, viên thư ký lau sạch ngăn kéo khóa đồng bên cửa sổ; vị khách khẽ gật đầu chào.",
        ]
        for num, prev_text in enumerate(prev_texts, start=1):
            ch = create_chapter(conn, book_id, f"Chương {num}", number=num)
            save_chapter_content(conn, ch["id"], prev_text)

        ch4 = create_chapter(conn, book_id, "Chương 4", number=4)
        ch4_text = (
            "Lan bước lại gần bàn, mở cái ngăn kéo khóa đồng để xem bên trong. "
            "Cô khẽ gật đầu khi thấy mảnh giấy. "
            "Lát sau Minh cúi xuống kiểm tra cái ngăn kéo khóa đồng một lần nữa. "
            "Anh khẽ gật đầu tỏ ý đồng tình. "
            "Cuối buổi, cả hai cùng khóa chặt cái ngăn kéo khóa đồng lại rồi khẽ gật đầu bước ra khỏi phòng."
        )
        ver4 = save_chapter_content(conn, ch4["id"], ch4_text)

        # Trước khi có dàn ý đã duyệt / bản giao: cả "ngăn kéo khóa đồng" (chuẩn hóa dấu thanh thành "ngăn kéo khoá đồng") lẫn "khẽ gật đầu" đều bị báo!
        overused_before = [it["phrase"] for it in get_overused_items(conn, ch4["id"])]
        assert any("ngăn kéo khoá đồng" in p or "ngăn kéo khóa đồng" in p for p in overused_before)
        assert any("khẽ gật đầu" in p for p in overused_before)

        rep_before = check_chapter_version(conn, ver4["id"])
        nhip_before = [f for f in rep_before.findings if f.error_code == "NHIP-005"]
        assert any("ngăn kéo" in (f.advice + " " + f.excerpt).lower() for f in nhip_before)

        # Thêm dàn ý đã duyệt có cụm "ngăn kéo khóa đồng" (KHÔNG có "khẽ gật đầu")
        outline_obj = {
            "chapter_goal": "Kiểm tra ngăn kéo khóa đồng.",
            "scenes": [{"scene_index": 1, "location": "Phòng làm việc", "purpose": "Mở ngăn kéo khóa đồng"}],
        }
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, brief_text, approved_at, created_at) "
            "VALUES (?, ?, NULL, NULL, '2026-12-15T10:00:00Z', '2026-12-15T10:00:00Z')",
            (ch4["id"], json.dumps(outline_obj, ensure_ascii=False)),
        )
        conn.commit()

        # Sau khi có dàn ý đã duyệt: "ngăn kéo khóa đồng" bị lọc khỏi Đã dùng nhiều, nhưng NHIP-005 VẪN báo (chỉ lọc theo 5 nguồn tên); "khẽ gật đầu" vẫn còn ở Đã dùng nhiều
        overused_after = [it["phrase"] for it in get_overused_items(conn, ch4["id"])]
        assert not any("ngăn kéo khóa đồng" in p for p in overused_after)
        assert any("khẽ gật đầu" in p for p in overused_after)

        rep_after = check_chapter_version(conn, ver4["id"])
        nhip_after = [f for f in rep_after.findings if f.error_code == "NHIP-005"]
        assert any("ngăn kéo" in (f.advice + " " + ch4_text[f.start_offset or 0 : f.end_offset or 0]).lower() for f in nhip_after)
    finally:
        conn.close()
