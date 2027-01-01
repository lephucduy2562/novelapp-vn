"""Bộ kiểm thử GĐ5 5.8 — Phần A (A1–A10): sửa văn phần chắc, luật hỏng hẳn, cặp tránh, lọc lặp, lưu bản tay và UI."""

from __future__ import annotations

import inspect
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
from typing import Any
import unicodedata

from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import save_config
from app.context_pack import DRAFT_FORBIDDEN_BLOCK_GROUPS, ROLE_PACKET_SPECS
from app.main import create_app
from app.pipeline import (
    approve_outline,
    build_draft_packet,
    build_refine_input,
    check_outline,
    create_writing_run,
    load_prompt_file,
    split_refine_output,
)
from app.pipeline.refine import (
    _build_findings_block_and_marks,
    _classify_finding_authority,
    _extract_matched_span,
    _extract_sentence_for_offset,
    _fix_hint_for_finding,
    _format_findings_block,
    _group_meta_for_finding,
)
from app.preset import get_effective_preset, update_preset
from app.repetition_check import get_chapter_stat, get_overused_items, record_chapter_stat
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    delete_book,
    list_findings,
    open_database,
    purge_book,
    save_chapter_content,
)
from app.style_check import check_chapter_version, check_text, normalize_text
from app.style_check.checker import _build_part_slices, _run_density_rule
from app.world import (
    create_character,
    create_lore_entry,
    create_state_row,
    create_story_event,
    update_setting_profile,
)
from tests.beats_helpers import make_beat
from tests.design_doc_helpers import read_design_doc
from tests.test_refine import (
    _TEST_AI_CONFIG,
    _build_clean_chapter,
    _make_role_transport,
    _make_sample_outline,
    _seed_book_with_chapter,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_auth_client(tmp_path: Path, db_name: str = "gd5_nv08_a.db"):
    db_path = tmp_path / db_name
    cfg_path = tmp_path / f"{db_name}.toml"
    save_config(_TEST_AI_CONFIG, cfg_path)
    app = create_app(db_path, config_path=cfg_path)
    return db_path, app, TestClient(app)


def _setup_auth(client: TestClient) -> None:
    res = client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"})
    assert res.status_code == 204


def test_a1_findings_grouped_by_rule_authority_labels_and_shorter():
    """Tiêu chí 2 (A1): gom theo luật một lần giải thích, không mất cặp (luật, câu), đúng nhãn quyền tự sửa, ngắn hơn cũ."""
    sample = (
        "Hơn thế nữa, Lan thấy chiếc ấm có vết nứt mờ bên quai. "
        "Hơn thế nữa, cô quên mang theo chiếc khăn vải vào kho. "
        "Trong căn bếp chật hẹp, tiếng chổi quét sân cứ lặp đi lặp lại hoài từ sáng. "
        "Tất cả mọi sự thay đổi, sự im lặng, sự mệt mỏi, sự chần chừ và sự e ngại kéo dài cả buổi sáng. "
        "Bức thư được viết bởi người lạ."
    )
    n_idx_1 = sample.index("Hơn thế nữa")
    n_idx_2 = sample.index("Hơn thế nữa", n_idx_1 + 1)
    b_idx = sample.index("Được".lower()) if False else sample.index("được viết bởi")
    s_idx_1 = sample.index("sự thay đổi")
    s_idx_2 = sample.index("sự im lặng")
    rep_idx = sample.index("tiếng chổi")

    findings = [
        # block (NHIP_009_BLOCK) -> [ưu tiên sửa]
        {
            "source": "rule",
            "rule_id": "NHIP_009_BLOCK",
            "error_code": "NHIP-009",
            "severity": "block",
            "start_offset": n_idx_1,
            "end_offset": n_idx_1 + len("Hơn thế nữa"),
            "excerpt": "Hơn thế nữa",
            "advice": "Mở câu bằng từ nối kiểu văn nghị luận trong lời kể.",
        },
        {
            "source": "rule",
            "rule_id": "NHIP_009_BLOCK",
            "error_code": "NHIP-009",
            "severity": "block",
            "start_offset": n_idx_2,
            "end_offset": n_idx_2 + len("Hơn thế nữa"),
            "excerpt": "Hơn thế nữa",
            "advice": "Mở câu bằng từ nối kiểu văn nghị luận trong lời kể.",
        },
        # phrase/pattern observe (DICH_001) -> tự sửa, KHÔNG nhãn
        {
            "source": "rule",
            "rule_id": "DICH_001",
            "error_code": "DICH-001",
            "severity": "observe",
            "start_offset": b_idx,
            "end_offset": b_idx + len("được viết bởi"),
            "excerpt": "được viết bởi",
            "advice": "Cấu trúc bị động rập khuôn kiểu dịch \"được/bị … bởi\".",
        },
        # density observe (DICH_003) -> [chỉ nhắc]
        {
            "source": "rule",
            "rule_id": "DICH_003",
            "error_code": "DICH-003",
            "severity": "observe",
            "start_offset": s_idx_1,
            "end_offset": s_idx_1 + len("sự thay đổi"),
            "excerpt": "sự thay đổi",
            "advice": "Danh từ trừu tượng kiểu \"sự + động từ\", \"việc + động từ\" dày.",
        },
        {
            "source": "rule",
            "rule_id": "DICH_003",
            "error_code": "DICH-003",
            "severity": "observe",
            "start_offset": s_idx_2,
            "end_offset": s_idx_2 + len("sự im lặng"),
            "excerpt": "sự im lặng",
            "advice": "Danh từ trừu tượng kiểu \"sự + động từ\", \"việc + động từ\" dày.",
        },
        # repetition observe -> [chỉ nhắc]
        {
            "source": "repetition",
            "rule_id": "SOUND_EFFECT_REPEAT",
            "error_code": "V0",
            "severity": "observe",
            "start_offset": rep_idx,
            "end_offset": rep_idx + len("tiếng chổi"),
            "excerpt": "tiếng chổi",
            "advice": "Tiếng động lặp quá nhiều trong chương.",
        },
        # address observe -> [chỉ nhắc]
        {
            "source": "address",
            "rule_id": "ADDR001",
            "error_code": "ADDR001",
            "severity": "observe",
            "start_offset": None,
            "end_offset": None,
            "excerpt": "Bác ơi, con về.",
            "advice": "Cách gọi «Bác» chưa khớp bảng xưng hô của những người có mặt.",
        },
        # world_mismatch hạ xuống observe -> [chỉ nhắc]
        {
            "source": "rule",
            "rule_id": "BOI_ANCIENT_SCI_001",
            "error_code": "BOI-001",
            "severity": "observe",
            "start_offset": None,
            "end_offset": None,
            "excerpt": "Áp lực tâm lý nặng nề.",
            "advice": "Từ khoa học, tâm lý học và đơn vị đo hiện đại lọt vào bối cảnh xưa.",
        },
        # HONG-006 ngoại lệ position observe -> [chỉ nhắc]
        {
            "source": "rule",
            "rule_id": "HONG_006",
            "error_code": "HONG-006",
            "severity": "observe",
            "start_offset": None,
            "end_offset": None,
            "excerpt": "Chương mới dài khoảng 120 chữ (dưới 70% mức 3.000 chữ đặt trước).",
            "advice": "Chương ngắn bất thường (dưới 70% độ dài đặt trước).",
        },
    ]

    # Dựng khối kiểu cũ (mỗi câu lặp lại vấn đề và hướng sửa) để đo độ dài và tập cặp (luật, câu)
    nfc = unicodedata.normalize("NFC", sample)
    slices = _build_part_slices(nfc, normalize_text(sample))
    old_lines = ["## Chỗ máy đã đánh dấu"]
    expected_pairs: set[tuple[str, str]] = set()
    for item in findings:
        g_key, _, _ = _group_meta_for_finding(item)
        sentence = _extract_sentence_for_offset(
            nfc, slices, item["start_offset"], item["end_offset"], item["excerpt"]
        )
        expected_pairs.add((g_key, sentence))
        span = _extract_matched_span(nfc, item["start_offset"], item["end_offset"])
        detail = f"«{span}»: {item['advice']}" if span else item["advice"]
        pref = "[ưu tiên sửa] " if item["severity"] == "block" else ""
        old_lines.append(f'- {pref}"{sentence}" → {detail} → {_fix_hint_for_finding(item)}')
    old_block = "\n".join(old_lines)

    new_block = _format_findings_block(sample, findings)
    assert len(new_block) < len(old_block)

    rule_headers = [ln for ln in new_block.splitlines() if ln.startswith("- ")]
    child_lines = [ln for ln in new_block.splitlines() if ln.startswith("  - ")]
    # 7 nhóm luật riêng biệt, mỗi luật chỉ nêu giải thích 1 lần
    assert len(rule_headers) == 7
    assert rule_headers[0].startswith("- [ưu tiên sửa] Từ nối kiểu bài luận ở đầu câu.")
    assert any(ln.startswith("- [chỉ nhắc] ") and "tiếng động" in ln.lower() for ln in rule_headers)
    assert any(ln.startswith("- [chỉ nhắc] ") and "sự" in ln.lower() for ln in rule_headers)
    assert any(ln.startswith("- [chỉ nhắc] Cách gọi trong lời thoại") for ln in rule_headers)
    assert any(ln.startswith("- [chỉ nhắc] Từ khoa học") for ln in rule_headers)
    assert any(ln.startswith("- [chỉ nhắc] Chương ngắn hơn 70% độ dài đích.") for ln in rule_headers)
    assert any(ln.startswith('- Bị động có "bởi", lối dịch') for ln in rule_headers)
    assert not any(ln.startswith('- [chỉ nhắc] Bị động có "bởi"') for ln in rule_headers)

    # Mọi cặp (luật, câu) trong khối cũ đều có mặt trong khối mới, không mất câu nào
    for _, sent in expected_pairs:
        assert any(f'"{sent}"' in child for child in child_lines), f"Thiếu câu {sent!r}"


def test_a2_broken_rules_hong_001_to_006_and_auto_refine_off(tmp_path: Path):
    """Tiêu chí 3 (A2): 6 luật hỏng hẳn HONG-001..006, miễn system_text & lời thoại, chạy trên draft cả khi tắt auto_refine."""
    valid_words = " ".join(["sáng"] * 65) + "."

    # 1. Miễn system_text […], miễn lời thoại "theo yêu cầu của bạn", vẫn bắt lời AI tự xưng
    dialogue_ok = (
        "[Hệ thống: Nhiệm vụ chính tuyến đã mở khóa.]\n\n"
        "“Tôi đã sắp xếp lại bàn ghế theo yêu cầu của bạn từ sáng sớm rồi.” "
        + valid_words
    )
    rep_ok = check_text(dialogue_ok, target_words=100)
    ok_codes = {f.error_code for f in rep_ok.findings}
    assert "HONG-001" not in ok_codes
    assert "HONG-002" not in ok_codes
    assert "HONG-003" not in ok_codes

    # 2. Bắt HONG-001, HONG-002, HONG-003
    rep_1 = check_text("Là một mô hình ngôn ngữ AI, tôi sẽ viết tiếp phần này.", target_words=10)
    assert any(f.error_code == "HONG-001" and f.severity == "block" for f in rep_1.findings)

    rep_2 = check_text("Lan bước vào sân rồi nhìn [TODO: bổ sung tả cảnh ở đây].", target_words=10)
    assert any(f.error_code == "HONG-002" and f.severity == "block" for f in rep_2.findings)

    rep_3 = check_text("Sáng sớm ⟦1⟧ M-4 ===GHI CHÚ=== hiện thẳng giữa đoạn văn.", target_words=10)
    assert any(f.error_code == "HONG-003" and f.severity == "block" for f in rep_3.findings)

    # 3. Bắt HONG-004: lặp >= 30 âm tiết liền (khác hoa/thường, NFD/NFC, khoảng trắng đúp)
    long_unit = (
        "Người đàn ông mặc áo nâu cũ đứng lặng bên bức tường gạch rêu xanh "
        "chờ trời tạnh mưa rồi mới cất bước về phía bến đò cuối xóm nhỏ"
    )
    long_unit_nfd = unicodedata.normalize("NFD", long_unit.upper().replace(" ", "  "))
    rep_4 = check_text(f"{long_unit}. Một lát sau, {long_unit_nfd}.", target_words=50)
    assert any(f.error_code == "HONG-004" and f.severity == "block" for f in rep_4.findings)

    # 4. HONG-005 (dừng giữa câu, block) và HONG-006 (ngắn < 70%, observe)
    rep_5 = check_text("Lan đẩy cánh cổng gỗ rồi bước", target_words=10)
    assert any(f.error_code == "HONG-005" and f.severity == "block" for f in rep_5.findings)

    short_complete = "Lan đẩy cánh cổng gỗ rồi bước vào trong hiên nhà."
    rep_6 = check_text(short_complete, target_words=3000)
    assert any(f.error_code == "HONG-006" and f.severity == "observe" for f in rep_6.findings)
    assert "HONG-005" not in {f.error_code for f in rep_6.findings}

    # 5. Chạy lượt viết với auto_refine tắt -> bản nháp vẫn chạy bộ luật và lưu HONG-* + chapter_stat
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "hong_auto_off.db")
    try:
        update_preset(conn, book["id"], {"auto_refine": False, "brief_enabled": False})
        char_ref = f"C-{lan['id']}"
        outline_obj = _make_sample_outline(char_ref)
        draft_broken = (
            _build_clean_chapter()
            + "\n\nCô bước tới [tên quán] và chưa kịp ngồi xuống\n\nLan nhìn ấm trà đặt trên bàn nhưng chưa kịp rót."
        )
        transport, _ = _make_role_transport(outline_obj=outline_obj, draft_text=draft_broken)
        run = create_writing_run(
            conn, chap["id"], "Kiểm khi auto_refine tắt", config=_TEST_AI_CONFIG, transport=transport
        )
        done = approve_outline(
            conn, run["id"], outline_obj, config=_TEST_AI_CONFIG, transport=transport
        )
        assert done["status"] == "done"

        saved_codes = {f["error_code"] for f in list_findings(conn, chap["id"])}
        assert {"HONG-002", "HONG-006"} <= saved_codes
        assert get_chapter_stat(conn, done["draft_chapter_version_id"]) is not None

        # HONG-005 khi lưu bản tay dừng giữa câu vẫn được check_chapter_version lưu vào bảng finding
        manual_ver = save_chapter_content(
            conn, chap["id"], "Lan nhìn ấm trà đặt trên bàn nhưng chưa kịp rót", source="manual"
        )
        check_chapter_version(conn, manual_ver["id"])
        manual_codes = {f["error_code"] for f in list_findings(conn, chap["id"])}
        assert "HONG-005" in manual_codes
    finally:
        conn.close()


def test_a3_style_avoid_pair_crud_nfc_merge_cascade_and_packet_order(tmp_path: Path):
    """Tiêu chí 4 (A3): CRUD cặp tránh, 400/404, gộp NFC/NFD, xóa sách mất cặp, vị trí trong refine (2 chế độ), cấm ở draft."""
    assert "style_avoid_pairs" in DRAFT_FORBIDDEN_BLOCK_GROUPS
    db_path, _, client = _make_auth_client(tmp_path, "avoid_pair.db")
    with client:
        _setup_auth(client)
        book = client.post("/api/books", json={"title": "Sách Cặp Tránh"}).json()
        lan = client.post(
            f"/api/books/{book['id']}/characters", json={"name": "Lan", "tier": "main"}
        ).json()
        chap = client.post(
            f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}
        ).json()
        client.post(
            f"/api/chapters/{chap['id']}/chapter_versions",
            json={"content": _build_clean_chapter()},
        )

        # Kiểm gói refine khi sách chưa có cặp -> không có khối style_avoid_pairs
        conn = open_database(db_path)
        try:
            empty_pack = build_refine_input(conn, chap["id"], rng=random.Random(1))
            assert "Cặp tránh và dùng thay riêng của truyện này" not in empty_pack["text"]
            assert "style_avoid_pairs" not in [b["group"] for b in empty_pack["blocks"]]
        finally:
            conn.close()

        # Lỗi 400 khi avoid_text rỗng & 404 khi sách/cặp không tồn tại
        bad_empty = client.post(
            f"/api/books/{book['id']}/style_avoid_pairs",
            json={"avoid_text": "   ", "prefer_text": "nhẹ"},
        )
        assert bad_empty.status_code == 400
        assert "Tránh" in bad_empty.json()["detail"]
        assert client.get("/api/books/999999/style_avoid_pairs").status_code == 404
        assert client.put("/api/style_avoid_pairs/999999", json={"prefer_text": "x"}).status_code == 404
        assert client.delete("/api/style_avoid_pairs/999999").status_code == 404

        # Thêm cặp 1 (NFC) rồi thêm lại cùng avoid_text dạng NFD -> gộp giữ id cũ
        p1 = client.post(
            f"/api/books/{book['id']}/style_avoid_pairs",
            json={"avoid_text": "khẽ thở dài", "prefer_text": "", "note": "chỉ tả việc tay làm"},
        )
        assert p1.status_code == 201
        p1_id = p1.json()["id"]

        nfd_avoid = unicodedata.normalize("NFD", "khẽ thở dài")
        p1_dup = client.post(
            f"/api/books/{book['id']}/style_avoid_pairs",
            json={"avoid_text": nfd_avoid, "prefer_text": "gấp mép giấy", "note": ""},
        )
        assert p1_dup.status_code == 201
        assert p1_dup.json()["id"] == p1_id
        assert p1_dup.json()["avoid_text"] == "khẽ thở dài"
        assert p1_dup.json()["prefer_text"] == "gấp mép giấy"
        assert p1_dup.json()["note"] == "chỉ tả việc tay làm"

        # Thêm cặp 2 (trống cả prefer lẫn note), cặp 3 (chỉ có prefer)
        p2 = client.post(
            f"/api/books/{book['id']}/style_avoid_pairs",
            json={"avoid_text": "vô thức", "prefer_text": "", "note": ""},
        ).json()
        p3 = client.post(
            f"/api/books/{book['id']}/style_avoid_pairs",
            json={"avoid_text": "nhướng mày", "prefer_text": "ngước lên", "note": ""},
        ).json()
        p4 = client.post(
            f"/api/books/{book['id']}/style_avoid_pairs",
            json={"avoid_text": "ánh mắt phức tạp", "prefer_text": "im đi một nhịp", "note": "cảnh căng"},
        ).json()

        # PUT sửa cặp 2 và DELETE cặp 2 -> xóa hẳn
        upd = client.put(
            f"/api/style_avoid_pairs/{p2['id']}",
            json={"note": "bỏ hẳn"},
        )
        assert upd.status_code == 200
        assert upd.json()["note"] == "bỏ hẳn"
        assert client.delete(f"/api/style_avoid_pairs/{p2['id']}").status_code == 204
        items = client.get(f"/api/books/{book['id']}/style_avoid_pairs").json()
        assert [it["id"] for it in items] == [p1_id, p3["id"], p4["id"]]

        # Thêm lại 1 cặp chỉ có avoid_text để test đủ 3 dạng bỏ vế trống trong gói refine
        p5 = client.post(
            f"/api/books/{book['id']}/style_avoid_pairs",
            json={"avoid_text": "lạnh sống lưng", "prefer_text": "", "note": ""},
        ).json()

        # Kiểm gói refine (chapter và patch) + gói draft
        conn = open_database(db_path)
        try:
            # Cặp trong refine chế độ chapter
            pack_ch = build_refine_input(conn, chap["id"], rng=random.Random(2))
            groups_ch = [b["group"] for b in pack_ch["blocks"]]
            idx_pairs = groups_ch.index("style_avoid_pairs")
            assert groups_ch[idx_pairs + 1] == "style_handbook"
            avoid_blk = pack_ch["blocks"][idx_pairs]["text"]
            avoid_intro = avoid_blk.split("\n", 1)[0]
            assert avoid_intro.startswith("Cặp tránh và dùng thay riêng của truyện này.")
            assert (
                "– Tránh: khẽ thở dài → Dùng thay: gấp mép giấy (Ghi chú: chỉ tả việc tay làm)\n"
                "– Tránh: nhướng mày → Dùng thay: ngước lên\n"
                "– Tránh: ánh mắt phức tạp → Dùng thay: im đi một nhịp (Ghi chú: cảnh căng)\n"
                "– Tránh: lạnh sống lưng"
            ) in avoid_blk

            # Cặp trong refine chế độ patch
            update_preset(conn, book["id"], {"refine_unit": "patch"})
            pack_pt = build_refine_input(conn, chap["id"], rng=random.Random(2))
            groups_pt = [b["group"] for b in pack_pt["blocks"]]
            idx_pairs_pt = groups_pt.index("style_avoid_pairs")
            assert groups_pt[idx_pairs_pt + 1] == "style_handbook"
            assert avoid_intro in pack_pt["blocks"][idx_pairs_pt]["text"]

            # Gói draft KHÔNG bao giờ chứa cặp tránh
            outline_obj = _make_sample_outline(f"C-{lan['id']}")
            draft_pkt = build_draft_packet(conn, chap["id"], outline_obj, get_effective_preset(conn, book["id"]))
            assert "style_avoid_pairs" not in [b.group for b in draft_pkt.blocks]
            assert avoid_intro not in draft_pkt.text
            assert "gấp mép giấy" not in draft_pkt.text

            # Xóa sách (delete_book rồi purge_book) thì bảng style_avoid_pair mất sạch theo sách
            delete_book(conn, book["id"])
            purge_book(conn, book["id"])
            left = conn.execute(
                "SELECT COUNT(*) FROM style_avoid_pair WHERE book_id = ?", (book["id"],)
            ).fetchone()[0]
            assert left == 0
        finally:
            conn.close()

        ref08_lines = read_design_doc("08_LOI_DAN_CAC_VAI.md").splitlines()
        ref08_lines = ref08_lines[next(i for i, line in enumerate(ref08_lines) if line.startswith("## 5. ")) :]
        expected_intro = unicodedata.normalize("NFC", ref08_lines[14].lstrip("> ").strip())
        assert avoid_intro == expected_intro


def test_a4_manual_refine_endpoint_fails_gates_twice_keeps_original(tmp_path: Path):
    """Tiêu chí 5 (A4): POST /api/chapters/{id}/refine chế độ chapter trượt chốt 2 lần -> gọi lại 1 lần, giữ bản gốc, REFINE_UNRESOLVED."""
    db_path, app, client = _make_auth_client(tmp_path, "manual_refine_fail.db")
    with client:
        _setup_auth(client)
        book = client.post("/api/books", json={"title": "Sách Bấm Tay"}).json()
        lan = client.post(
            f"/api/books/{book['id']}/characters", json={"name": "Lan", "tier": "main"}
        ).json()
        chap = client.post(
            f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}
        ).json()
        draft_text = _build_clean_chapter()
        ver_res = client.post(
            f"/api/chapters/{chap['id']}/chapter_versions",
            json={"content": draft_text},
        )
        assert ver_res.status_code == 201
        draft_ver = ver_res.json()

        transport, calls = _make_role_transport(
            outline_obj=_make_sample_outline(f"C-{lan['id']}"),
            draft_text=draft_text,
            refine_replies=[
                {"text": "Quá ngắn.", "finish_reason": "stop"},
                {"text": "Quá ngắn lần hai.", "finish_reason": "stop"},
            ],
        )
        app.state.ai_transport = transport

        ref_res = client.post(f"/api/chapters/{chap['id']}/refine")
        assert ref_res.status_code == 200
        body = ref_res.json()
        assert body["refined"] is False
        assert body["result"] == "fell_back"
        assert body["chapter_version_id"] == draft_ver["id"]
        assert len([c for c in calls if c["role"] == "refine"]) == 2

        conn = open_database(db_path)
        try:
            ref_findings = [
                f for f in list_findings(conn, chap["id"]) if f["source"] == "refine"
            ]
            assert len(ref_findings) == 1
            assert ref_findings[0]["rule_id"] == "REFINE_UNRESOLVED"
        finally:
            conn.close()


def test_a5_overused_items_filters_story_ledger_terms_keeps_style_and_similes(tmp_path: Path):
    """Tiêu chí 6 (A5): lọc tên nơi, biên niên (gồm NFD & C-<id>), tình trạng khỏi Đã dùng nhiều; giữ lối tả & hình ảnh so sánh; giữ nguyên chapter_stat."""
    db_path = tmp_path / "overused_filter.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách Lọc Lặp")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        create_lore_entry(
            conn,
            book["id"],
            {"title": "Khu Tập Thể Cũ", "content": "Khu tập thể xây từ xưa."},
        )
        create_state_row(
            conn,
            book["id"],
            {
                "subject_character_id": lan["id"],
                "attr_key": "possession",
                "value": unicodedata.normalize("NFD", "áo bông xám"),
            },
        )
        create_story_event(
            conn,
            book["id"],
            {
                "content": f"C-{lan['id']} cầm hộp phấn trắng đi ra đầu ngõ.",
                "character_ids": [lan["id"]],
            },
        )

        # Tạo 3 chương trước lặp đều 4 cụm (khác câu chữ bao quanh ở mỗi chương) + hình ảnh so sánh
        prev_bodies = [
            (
                "Sáng sớm, hàng cây dọc khu tập thể cũ rì rào gió bấc. "
                "Mai mặc tấm áo bông xám trước hiên gạch lạnh. "
                "Ông Thân mở ngăn kéo tìm hộp phấn trắng dưới gầm tủ. "
                "Nghe nhắc tên mình, Minh khẽ gật đầu đáp lời bạn. "
                "Khói bếp tan nhanh như sương khói trên mặt hồ mùa thu."
            ),
            (
                "Chiều muộn, con ngõ dẫn tới khu tập thể cũ vắng tanh bóng người. "
                "Bà Tư phơi lại mẫu áo bông xám trên sào tre đầu sân. "
                "Đứa nhỏ cất gọn hộp phấn trắng vào túi vải nâu cũ kỹ. "
                "Đọc xong bức thư, Tâm khẽ gật đầu rồi gấp mép giấy. "
                "Hương trà tỏa nhẹ như sương khói chiều mưa."
            ),
            (
                "Đêm xuống, dãy nhà trong khu tập thể cũ lên đèn vàng vọt. "
                "Tùng gấp ngay ngắn cái áo bông xám bên góc giường gỗ. "
                "Cô giáo xếp thêm hộp phấn trắng lên bục giảng bụi bặm. "
                "Thấy người quen bước vào, Hùng khẽ gật đầu chào từ xa."
            ),
        ]
        prev_cv_ids: list[int] = []
        for idx, body_text in enumerate(prev_bodies, start=1):
            ch = create_chapter(conn, book["id"], f"Chương {idx}", number=idx)
            cv = save_chapter_content(conn, ch["id"], body_text, source="ai_draft")
            prev_cv_ids.append(cv["id"])
            record_chapter_stat(conn, cv["id"])

        chap4 = create_chapter(conn, book["id"], "Chương 4", number=4)
        save_chapter_content(conn, chap4["id"], _build_clean_chapter(), source="ai_draft")

        unfiltered = get_overused_items(conn, chap4["id"], filter_story_terms=False)
        filtered = get_overused_items(conn, chap4["id"], filter_story_terms=True)
        unfiltered_phrases = {it["phrase"] for it in unfiltered}
        filtered_phrases = {it["phrase"] for it in filtered}

        assert {"khu tập thể cũ", "áo bông xám", "hộp phấn trắng", "khẽ gật đầu"} <= unfiltered_phrases
        assert "khu tập thể cũ" not in filtered_phrases
        assert "áo bông xám" not in filtered_phrases
        assert "hộp phấn trắng" not in filtered_phrases
        assert "khẽ gật đầu" in filtered_phrases

        # Kiểm hình ảnh so sánh giữ nguyên cả khi tên của nó có mặt trong biên niên
        create_story_event(
            conn,
            book["id"],
            {"content": "Đám sương mù dày như sương khói phủ kín mặt hồ.", "character_ids": [lan["id"]]},
        )
        # Thêm 2 chương lặp simile vượt ngưỡng 4 lần trong 5 chương trước
        for idx in (5, 6):
            ch = create_chapter(conn, book["id"], f"Chương {idx}", number=idx)
            cv = save_chapter_content(
                conn,
                ch["id"],
                "Mặt sông mờ như sương khói. Rặng cây xa cũng nhòe như sương khói. "
                "Đèn lồng hắt sáng như sương khói bảng lảng.",
                source="ai_draft",
            )
            record_chapter_stat(conn, cv["id"])
        chap7 = create_chapter(conn, book["id"], "Chương 7", number=7)
        save_chapter_content(conn, chap7["id"], _build_clean_chapter(), source="ai_draft")
        filtered_7 = get_overused_items(conn, chap7["id"], filter_story_terms=True)
        assert any(it["kind"] == "simile" for it in filtered_7)

        # Bộ đếm chapter_stat vẫn lưu nguyên đầy đủ cụm
        st1 = get_chapter_stat(conn, prev_cv_ids[0])
        assert st1 is not None and "khu tập thể cũ" in st1["repeated_phrases_json"]
    finally:
        conn.close()


def test_a6_dich_003_exempts_compound_words():
    """Tiêu chí 7 (A6): DICH-003 miễn quản sự, hôn sự."""
    # DICH-003: miễn quản sự, hôn sự; vẫn bắt câu dày "sự ..."
    dich_exempt = (
        "Trong phủ, mọi quản sự đều tất bật lo liệu hôn sự của đại công tử, "
        "từ quản sự nhà bếp tới quản sự kho vải và quản sự cổng tây đều bận việc hôn sự suốt ba ngày."
    )
    rep_dich_ok = check_text(dich_exempt, target_words=100)
    assert "DICH-003" not in {f.error_code for f in rep_dich_ok.findings}

    dich_bad = (
        "Sự thay đổi bất ngờ kéo theo sự im lặng, sự nghi ngờ, sự căng thẳng và sự mệt mỏi."
    )
    rep_dich_bad = check_text(dich_bad, target_words=100)
    assert "DICH-003" in {f.error_code for f in rep_dich_bad.findings}


def test_a7_manual_chapter_save_runs_rules_updates_stat_and_survives_check_error(
    tmp_path: Path, monkeypatch
):
    """Tiêu chí 8 (A7): lưu bản tay chạy bộ luật + chapter_stat; bản sau thay phát hiện bản cũ; bước kiểm lỗi vẫn lưu bản tay."""
    db_path, _, client = _make_auth_client(tmp_path, "manual_save.db")
    with client:
        _setup_auth(client)
        book = client.post("/api/books", json={"title": "Sách Lưu Tay"}).json()
        chap = client.post(
            f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}
        ).json()

        # Lần lưu tay 1 có lỗi Hơn thế nữa (NHIP-009)
        r1 = client.post(
            f"/api/chapters/{chap['id']}/chapter_versions",
            json={"content": "Hơn thế nữa, Lan bước ra sân chào bà hàng xóm."},
        )
        assert r1.status_code == 201
        v1 = r1.json()
        f1 = client.get(f"/api/chapters/{chap['id']}/findings").json()
        assert any(it["error_code"] == "NHIP-009" for it in f1)
        rv1 = client.get(f"/api/chapters/{chap['id']}/refine_view").json()
        assert rv1["current_stat"]["measured"] is True

        # Lần lưu tay 2 bỏ NHIP-009, mắc TODO (HONG-002) -> GET findings chỉ hiện phát hiện bản mới
        r2 = client.post(
            f"/api/chapters/{chap['id']}/chapter_versions",
            json={"content": "Lan bước ra sân [TODO: thêm chi tiết nắng sớm]."},
        )
        assert r2.status_code == 201
        v2 = r2.json()
        assert v2["id"] != v1["id"]
        f2 = client.get(f"/api/chapters/{chap['id']}/findings").json()
        codes2 = {it["error_code"] for it in f2}
        assert "HONG-002" in codes2
        assert "NHIP-009" not in codes2

        # Nếu bước kiểm lỗi -> vẫn trả 201 và lưu bản tay thành công
        def boom_check(*args, **kwargs):
            raise RuntimeError("Lỗi kiểm văn giả lập")

        monkeypatch.setattr("app.api.chapters.style_check.check_chapter_version", boom_check)
        r3 = client.post(
            f"/api/chapters/{chap['id']}/chapter_versions",
            json={"content": "Lan đặt tách trà xuống bàn gỗ và mỉm cười chào khách."},
        )
        assert r3.status_code == 201
        assert r3.json()["source"] == "manual"


def test_a8_a9_a10_prompt_v4_subprocess_imports_and_ui_strings():
    """Tiêu chí 9, 10, 13 (A8, A9, A10): lời dặn refine v4, import không vòng trong tiến trình mới, chữ web/js và cắt tiền tố ghi chú."""
    refine_text, refine_ver = load_prompt_file("refine.md")
    assert refine_ver == 4

    # A9: Hai tiến trình con riêng nhập app.repetition_check và app.pipeline.refine đều sạch
    res_rep = subprocess.run(
        [sys.executable, "-c", "import app.repetition_check"],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_rep.returncode == 0, res_rep.stderr

    res_ref = subprocess.run(
        [sys.executable, "-c", "import app.pipeline.refine"],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_ref.returncode == 0, res_ref.stderr

    # A10: Quét chữ trên web/
    web_dir = _REPO_ROOT / "web"
    for p in web_dir.rglob("*"):
        if p.is_file() and p.suffix in (".js", ".html", ".css"):
            txt = p.read_text(encoding="utf-8")
            assert "Phải sửa" not in txt, f"Còn 'Phải sửa' trong {p}"
            assert "AI tinh chỉnh" not in txt, f"Còn 'AI tinh chỉnh' trong {p}"

    editor_js = (web_dir / "js" / "editor.js").read_text(encoding="utf-8")
    assert 'ai_refine: "Sửa văn"' in editor_js
    assert 'ai_patch: "Vá từng chỗ"' in editor_js

    presets_js = (web_dir / "js" / "presets.js").read_text(encoding="utf-8")
    # 8b.9a (5.5.2): lời giải thích chuyển vào bảng chữ ui_text.js (tl_autorefine, tl_refine_unit);
    # không hiện "Từng đoạn (Sắp có)" trên màn Cách viết.
    assert "tl_autorefine" in presets_js
    assert "tl_refine_unit" in presets_js
    assert '{ value: "chapter", label: "Viết lại cả chương" }' in presets_js
    assert '{ value: "patch", label: "Vá từng chỗ (đang thử)" }' in presets_js
    assert "Từng đoạn (Sắp có)" not in presets_js
    assert 'currentUnit === "segment" ? "" : currentUnit' in presets_js

    # A10: split_refine_output bỏ tiền tố lặp [đã sửa - vụn], [đã sửa - lớn], [chưa sửa]
    _, parsed_notes = split_refine_output(
        "Nội dung.\n\n===GHI CHÚ===\n"
        "[đã sửa - vụn] Đổi vị trí cái chén.\n"
        "[đã sửa - lớn] Sai ở đoạn đầu: sửa thành mở cửa.\n"
        "[chưa sửa] Thiếu cảnh đưa thư."
    )
    assert [n["advice"] for n in parsed_notes] == [
        "Đổi vị trí cái chén.",
        "Sai ở đoạn đầu: sửa thành mở cửa.",
        "Thiếu cảnh đưa thư.",
    ]

    # A8: refine.md v4 khớp 08_LOI_DAN_CAC_VAI.md §5
    ref08_lines = read_design_doc("08_LOI_DAN_CAC_VAI.md").splitlines()
    ref08_lines = ref08_lines[next(i for i, line in enumerate(ref08_lines) if line.startswith("## 5. ")) :]
    expected_v4 = unicodedata.normalize("NFC", "\n".join(ref08_lines[19:51]))
    assert refine_text == expected_v4


def test_a5_build_refine_input_filters_story_ledger_overused_by_default(tmp_path: Path):
    """Sửa lần 1 (điểm 2c): gói refine thật (build_refine_input) dùng mặc định filter_story_terms=True lọc sổ truyện khỏi Đã dùng nhiều."""
    db_path = tmp_path / "refine_pkt_overused.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách Gói Lọc")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        create_lore_entry(
            conn,
            book["id"],
            {"title": "Khu Tập Thể Cũ", "content": "Khu tập thể xây từ xưa."},
        )
        create_state_row(
            conn,
            book["id"],
            {
                "subject_character_id": lan["id"],
                "attr_key": "possession",
                "value": "áo bông xám",
            },
        )
        prev_bodies = [
            "Sáng sớm, hàng cây dọc khu tập thể cũ rì rào gió bấc. Mai mặc tấm áo bông xám. Minh khẽ gật đầu đáp.",
            "Chiều muộn, con ngõ dẫn tới khu tập thể cũ vắng tanh. Bà Tư phơi mẫu áo bông xám. Tâm khẽ gật đầu gấp thư.",
            "Đêm xuống, dãy nhà trong khu tập thể cũ lên đèn. Tùng gấp cái áo bông xám. Hùng khẽ gật đầu chào bạn.",
        ]
        for idx, body_text in enumerate(prev_bodies, start=1):
            ch = create_chapter(conn, book["id"], f"Chương {idx}", number=idx)
            cv = save_chapter_content(conn, ch["id"], body_text, source="ai_draft")
            record_chapter_stat(conn, cv["id"])

        chap4 = create_chapter(conn, book["id"], "Chương 4", number=4)
        save_chapter_content(conn, chap4["id"], _build_clean_chapter(), source="ai_draft")

        pack = build_refine_input(conn, chap4["id"], rng=random.Random(2))
        overused_blk = next(
            (b["text"] for b in pack["blocks"] if b["group"] == "overused_phrases"),
            "",
        )
        assert "khẽ gật đầu" in overused_blk
        assert "khu tập thể cũ" not in overused_blk
        assert "áo bông xám" not in overused_blk
    finally:
        conn.close()


def test_a1_authority_labels_repetition_cross_chapter_density_and_phrase():
    """Sửa lần 1 (điểm 2d): repetition liên chương (và bất kỳ source='repetition') mang [chỉ nhắc], density observe [chỉ nhắc], phrase observe không nhãn."""
    sample = (
        "Lan khẽ gật đầu nhìn ra ngoài cửa sổ gỗ cũ.\n\n"
        "Mặt hồ phẳng lặng như gương mùa thu năm nào.\n\n"
        "Tiếng bước chân dồn dập vang dọc hành lang dài.\n\n"
        "Sự im lặng và sự chờ đợi kéo dài cả buổi chiều.\n\n"
        "Khói bếp nghi ngút bay qua mái rạ."
    )
    findings = [
        {
            "source": "repetition",
            "rule_id": "CAM_005_CROSS_CHAPTER",
            "error_code": "CAM-005",
            "severity": "observe",
            "start_offset": sample.index("khẽ gật đầu"),
            "end_offset": sample.index("khẽ gật đầu") + len("khẽ gật đầu"),
            "excerpt": "khẽ gật đầu",
            "advice": "Lặp cử chỉ «khẽ gật đầu» qua nhiều chương.",
        },
        {
            "source": "repetition",
            "rule_id": "BS_03_SIMILE_REPEAT",
            "error_code": "BS-03",
            "severity": "observe",
            "start_offset": sample.index("như gương"),
            "end_offset": sample.index("như gương") + len("như gương"),
            "excerpt": "như gương",
            "advice": "Hình ảnh so sánh «như gương» lặp qua nhiều chương.",
        },
        {
            "source": "repetition",
            "rule_id": "CUSTOM_REP_RULE",
            "error_code": "V0",
            "severity": "observe",
            "start_offset": sample.index("Tiếng bước chân"),
            "end_offset": sample.index("Tiếng bước chân") + len("Tiếng bước chân"),
            "excerpt": "Tiếng bước chân",
            "advice": "Cụm lặp trong nguồn repetition.",
        },
        {
            "source": "rule",
            "rule_id": "DICH_003",
            "error_code": "DICH-003",
            "severity": "observe",
            "start_offset": sample.index("Sự im lặng"),
            "end_offset": sample.index("Sự im lặng") + len("Sự im lặng"),
            "excerpt": "Sự im lặng",
            "advice": "Danh từ trừu tượng.",
        },
        {
            "source": "rule",
            "rule_id": "SAO_001",
            "error_code": "SAO-001",
            "severity": "observe",
            "start_offset": sample.index("nghi ngút"),
            "end_offset": sample.index("nghi ngút") + len("nghi ngút"),
            "excerpt": "nghi ngút",
            "advice": "Cụm văn mẫu.",
        },
    ]

    assert _classify_finding_authority(findings[2]) == ("[chỉ nhắc] ", True)
    block = _format_findings_block(sample, findings)
    headers = [ln for ln in block.splitlines() if ln.startswith("- ")]
    assert len(headers) == 5
    # Luật trong chương đứng trước theo mã, lặp liên chương đứng cuối
    assert headers[0].startswith("- [chỉ nhắc] Danh hóa động từ")
    assert headers[1].startswith("- ") and not headers[1].startswith("- [chỉ nhắc] ")
    assert headers[2].startswith("- [chỉ nhắc] Cử chỉ lặp lại dày")
    assert headers[3].startswith("- [chỉ nhắc] Hình ảnh so sánh lặp lại")
    assert headers[4].startswith("- [chỉ nhắc] Cụm lặp trong nguồn repetition.")


def _scan_block(text: str, *, patch_mode: bool = False) -> str:
    findings = [f.to_dict() for f in check_text(text).findings]
    return _build_findings_block_and_marks(text, findings, patch_mode=patch_mode)[0]


def _block_group(block: str, header_part: str) -> tuple[str, list[str]]:
    """Trả dòng đầu của nhóm có chữ `header_part` và các dòng dẫn câu của nhóm ấy."""
    lines = block.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("- ") and header_part in ln)
    children: list[str] = []
    for ln in lines[start + 1 :]:
        if not ln.startswith("  - "):
            break
        children.append(ln)
    return lines[start], children


def test_density_rule_quotes_six_spread_samples_only_when_rewriting_whole_chapter():
    text = "\n\n".join(f"Bà nhặt chiếc nón thứ {n}." for n in range(1, 21))
    header, children = _block_group(_scan_block(text), 'Chữ "chiếc" quá dày')
    assert "Cả chương 20 chỗ, nêu 6 chỗ làm mẫu." in header
    assert len(children) == 6
    assert "thứ 1." in children[0] and "thứ 20." in children[-1]

    # Chế độ vá cần mã của từng chỗ nên vẫn nêu đủ
    header, children = _block_group(_scan_block(text, patch_mode=True), 'Chữ "chiếc" quá dày')
    assert "làm mẫu" not in header and len(children) == 20

    # Không quá sáu câu thì nêu đủ, không ghi thêm gì
    few = "\n\n".join(f"Bà nhặt chiếc nón thứ {n}." for n in range(1, 7))
    header, children = _block_group(_scan_block(few), 'Chữ "chiếc" quá dày')
    assert "Cả chương" not in header and len(children) == 6


def test_word_tally_rules_list_words_with_counts_instead_of_sentences():
    text = "Ông xoay người. Bà xoay cái quạt. Cô xoay ghế lại. Ông phắt dậy. Bà đứng phắt lên."
    header, children = _block_group(_scan_block(text), "Mấy chữ quen tay")
    assert 'Cả chương: "xoay" 3 lần, "phắt" 2 lần.' in header
    assert children == []


def test_long_dialogue_turn_is_quoted_from_its_start_and_cut():
    turn = "“" + "Chuyện này phải kể từ hồi ông nội còn sống, lúc nhà mình chưa có ruộng. " * 6 + "”"
    text = "\n\n".join(["Bà kể.", turn] * 4)
    _header, children = _block_group(_scan_block(text), "lượt thoại dài")
    assert children and all("Chuyện này phải kể từ hồi" in ln and "…" in ln for ln in children)
    assert all(len(ln) < 400 for ln in children)
    # Dẫn cả lượt thoại, không dừng ở câu đầu
    assert all("chưa có ruộng. Chuyện này" in ln for ln in children)


def test_sentence_start_rule_skips_bullet_paragraphs():
    line = "Tuy nhiên bà không đi. Tuy nhiên ông cũng thôi."
    ids = {f.rule_id for f in check_text(line).findings}
    assert "NHIP_009_OBSERVE" in ids
    bullets = "- Tuy nhiên bà không đi.\n\n- Tuy nhiên ông cũng thôi."
    assert "NHIP_009_OBSERVE" not in {f.rule_id for f in check_text(bullets).findings}

    # Gạch dài dính liền chữ cũng là lời thoại; không có gạch thì vẫn báo
    spoken = "Hơn thế nữa bà còn mang cả gạo sang."
    for text, expected in ((spoken, True), (f"— {spoken}", False), (f"—{spoken}", False), (f"–{spoken}", False)):
        assert ("NHIP_009_BLOCK" in {f.rule_id for f in check_text(text).findings}) is expected, text


def test_closing_words_rule_only_reads_last_paragraph():
    closing = "Ngày mai sẽ là một khởi đầu mới."
    plain = "Bà cài then rồi đi nằm."
    assert "KHUON_006" in {f.rule_id for f in check_text(f"{plain}\n\n{closing}").findings}
    assert "KHUON_006" not in {f.rule_id for f in check_text(f"{closing}\n\n{plain}").findings}


def test_a1_same_sentence_multiple_matches_merged_in_one_line_and_patch_mark():
    """Sửa lần 1 (điểm 3): cùng một luật, cùng một câu (cùng đoạn) có nhiều chữ bị bắt chỉ in 1 dòng liệt kê đủ «a», «b»; 1 mã M-<n>."""
    sent1 = "Tất cả mọi sự thay đổi, sự im lặng và sự chờ đợi (lại sự thay đổi) kéo dài suốt buổi sáng."
    sent2 = "Đoạn sau cũng lặp lại sự thay đổi và sự e ngại bên thềm."
    sample = f"{sent1}\n\n{sent2}"
    s1_a = sample.index("sự thay đổi")
    s1_b = sample.index("sự im lặng")
    s1_c = sample.index("sự chờ đợi")
    s1_a_dup = sample.index("sự thay đổi", s1_a + 1)
    s2_a = sample.index("sự thay đổi", len(sent1))
    s2_b = sample.index("sự e ngại")

    findings = [
        {
            "source": "rule",
            "rule_id": "DICH_003",
            "error_code": "DICH-003",
            "severity": "observe",
            "start_offset": s1_a,
            "end_offset": s1_a + len("sự thay đổi"),
            "excerpt": "sự thay đổi",
            "advice": "Danh từ trừu tượng.",
        },
        {
            "source": "rule",
            "rule_id": "DICH_003",
            "error_code": "DICH-003",
            "severity": "observe",
            "start_offset": s1_b,
            "end_offset": s1_b + len("sự im lặng"),
            "excerpt": "sự im lặng",
            "advice": "Danh từ trừu tượng.",
        },
        {
            "source": "rule",
            "rule_id": "DICH_003",
            "error_code": "DICH-003",
            "severity": "observe",
            "start_offset": s1_c,
            "end_offset": s1_c + len("sự chờ đợi"),
            "excerpt": "sự chờ đợi",
            "advice": "Danh từ trừu tượng.",
        },
        {
            "source": "rule",
            "rule_id": "DICH_003",
            "error_code": "DICH-003",
            "severity": "observe",
            "start_offset": s1_a_dup,
            "end_offset": s1_a_dup + len("sự thay đổi"),
            "excerpt": "sự thay đổi",
            "advice": "Danh từ trừu tượng.",
        },
        {
            "source": "rule",
            "rule_id": "DICH_003",
            "error_code": "DICH-003",
            "severity": "observe",
            "start_offset": s2_a,
            "end_offset": s2_a + len("sự thay đổi"),
            "excerpt": "sự thay đổi",
            "advice": "Danh từ trừu tượng.",
        },
        {
            "source": "rule",
            "rule_id": "DICH_003",
            "error_code": "DICH-003",
            "severity": "observe",
            "start_offset": s2_b,
            "end_offset": s2_b + len("sự e ngại"),
            "excerpt": "sự e ngại",
            "advice": "Danh từ trừu tượng.",
        },
    ]

    # Trước khi gộp: tập mọi cặp (câu, chữ bị bắt)
    nfc = unicodedata.normalize("NFC", sample)
    slices = _build_part_slices(nfc, normalize_text(sample))
    expected_span_pairs = {
        (
            _extract_sentence_for_offset(nfc, slices, f["start_offset"], f["end_offset"], f["excerpt"]),
            _extract_matched_span(nfc, f["start_offset"], f["end_offset"]),
        )
        for f in findings
    }

    # Chế độ cả chương: 1 dòng cho sent1, 1 dòng cho sent2
    chapter_block = _format_findings_block(sample, findings, patch_mode=False)
    child_lines = [ln for ln in chapter_block.splitlines() if ln.startswith("  - ")]
    assert len(child_lines) == 2
    assert child_lines[0] == f'  - "{sent1}" («sự thay đổi», «sự im lặng», «sự chờ đợi»)'
    assert child_lines[1] == f'  - "{sent2}" («sự thay đổi», «sự e ngại»)'
    for sent, span in expected_span_pairs:
        assert any(f'"{sent}"' in ln and f"«{span}»" in ln for ln in child_lines)

    # Chế độ vá: mỗi dòng gộp có đúng 1 mã M-<n>, marked_items giữ đủ danh sách phát hiện gộp
    patch_block, marked_items = _build_findings_block_and_marks(sample, findings, patch_mode=True)
    patch_lines = [ln for ln in patch_block.splitlines() if ln.startswith("  - ")]
    assert len(patch_lines) == 2
    assert patch_lines[0] == f'  - M-1 [1] "{sent1}" («sự thay đổi», «sự im lặng», «sự chờ đợi»)'
    assert patch_lines[1] == f'  - M-2 [2] "{sent2}" («sự thay đổi», «sự e ngại»)'
    assert marked_items["M-1"]["matched_spans"] == ["sự thay đổi", "sự im lặng", "sự chờ đợi"]
    assert len(marked_items["M-1"]["findings"]) == 4
    assert marked_items["M-2"]["matched_spans"] == ["sự thay đổi", "sự e ngại"]
    assert len(marked_items["M-2"]["findings"]) == 2


def test_a2_density_rule_has_no_duplicate_hong_branches():
    """Sửa lần 1 (điểm 4): _run_density_rule không còn nhánh chép đôi của HONG_005/HONG_006; bộ máy vẫn bắt đủ cả hai."""
    src = inspect.getsource(_run_density_rule)
    assert "chapter_incomplete_ending" not in src
    assert "chapter_below_target_words" not in src

    rep_end = check_text("Sáng nay Lan đi chợ nhưng quên", target_words=10)
    assert any(f.rule_id == "HONG_005" for f in rep_end.findings)
    rep_short = check_text("Sáng nay Lan đi chợ rồi về.", target_words=1000)
    assert any(f.rule_id == "HONG_006" for f in rep_short.findings)


def test_migration_foreign_key_check_raises_with_filename(tmp_path: Path):
    """Sửa lần 1 (điểm 5): apply_migrations chạy PRAGMA foreign_key_check khi đã tắt FK và báo rõ tên file khi vi phạm."""
    db_path = tmp_path / "fk_broken.db"
    conn = open_database(db_path)
    try:
        cur_ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
        mig_dir = tmp_path / "migs"
        mig_dir.mkdir()
        next_ver = cur_ver + 1
        mig_name = f"{next_ver:03d}_broken_fk.sql"
        (mig_dir / mig_name).write_text(
            "INSERT INTO chapter (book_id, number, title) VALUES (999999, 1, 'Chương mồ côi');",
            encoding="utf-8",
        )
        with pytest.raises(sqlite3.IntegrityError) as exc_info:
            apply_migrations(conn, migrations_dir=mig_dir)
        assert mig_name in str(exc_info.value)
        assert int(conn.execute("PRAGMA foreign_keys").fetchone()[0]) == 1
        assert int(conn.execute("PRAGMA user_version").fetchone()[0]) == cur_ver
    finally:
        conn.close()
