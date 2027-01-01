"""Bộ kiểm thử GĐ5 5.8 — Phần B (B1–B7): chế độ vá (refine_unit = patch)."""

from __future__ import annotations

import json
from pathlib import Path
import random
import re
from typing import Any
import unicodedata

from fastapi.testclient import TestClient
import httpx

from app.ai_gateway import AIGatewayError
from app.config import save_config
from app.main import create_app
from app.pipeline import (
    apply_refine_patches,
    approve_outline,
    build_refine_input,
    create_writing_run,
    load_prompt_file,
    parse_refine_patch_output,
    resume_writing_run,
    run_refine,
)
from app.pipeline.refine_patch import _REFINE_PATCH_RETRY_PROMPT, _REFINE_PATCH_TASK_PROMPT
from app.preset import VALID_REFINE_UNITS, get_effective_preset, update_preset
from app.repetition_check import get_chapter_stat
from app.storage import (
    create_book,
    create_chapter,
    create_style_avoid_pair,
    get_chapter,
    get_chapter_version,
    list_chapter_versions,
    list_findings,
    open_database,
    save_chapter_content,
)
from tests.design_doc_helpers import read_design_doc
from tests.test_refine import (
    _TEST_AI_CONFIG,
    _build_clean_chapter,
    _make_role_transport,
    _make_sample_outline,
    _seed_book_with_chapter,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_auth_client(tmp_path: Path, db_name: str = "patch_ui.db"):
    db_path = tmp_path / db_name
    cfg_path = tmp_path / f"{db_name}.toml"
    save_config(_TEST_AI_CONFIG, cfg_path)
    app = create_app(db_path, config_path=cfg_path)
    return db_path, app, TestClient(app)


def test_b1_prompt_v1_verbatim_and_preset_unit(tmp_path: Path):
    """Tiêu chí 13 (B1): refine_patch.md v1, câu nhiệm vụ và gọi lại khớp nguyên văn 08 §5b; preset patch & mặc định chapter."""
    text, ver = load_prompt_file("refine_patch.md")
    assert ver == 1

    changelog = (_REPO_ROOT / "app" / "pipeline" / "prompts" / "CHANGELOG.md").read_text(
        encoding="utf-8"
    )
    assert "refine_patch.md · phiên bản 1" in changelog

    assert "patch" in VALID_REFINE_UNITS
    conn = open_database(tmp_path / "preset_default.db")
    try:
        eff = get_effective_preset(conn)
        assert eff["refine_unit"] == "chapter"
    finally:
        conn.close()

    ref08_lines = read_design_doc("08_LOI_DAN_CAC_VAI.md").splitlines()
    ref08_lines = ref08_lines[next(i for i, line in enumerate(ref08_lines) if line.startswith("## 5. ")) :]
    expected_prompt = unicodedata.normalize("NFC", "\n".join(ref08_lines[77:120]))
    expected_task = unicodedata.normalize("NFC", "\n".join(ref08_lines[125:127]))
    expected_retry = unicodedata.normalize("NFC", ref08_lines[132])
    assert text == expected_prompt
    assert _REFINE_PATCH_TASK_PROMPT == expected_task
    assert _REFINE_PATCH_RETRY_PROMPT == expected_retry


def test_patch_apply_valid_preserves_untouched_characters_verbatim():
    """Tiêu chí 11 (B4): chữ ngoài miếng vá (kể cả khoảng trắng kép, dấu *** và đoạn khác) giữ nguyên từng ký tự, không có [n] ."""
    draft = (
        "Đoạn một giữ nguyên   từng dấu cách và dấu phẩy, không hề đụng.\n\n"
        "***\n\n"
        "Đoạn hai có một chỗ sáo rỗng, ánh mắt sắc lạnh nhìn ra sân.\n\n"
        "Đoạn ba cũng giữ nguyên 100% — từng ký tự."
    )
    marked = {
        "M-1": {"id": "M-1", "label": "[ưu tiên sửa]", "remind_only": False, "para": 2}
    }
    res = apply_refine_patches(
        draft,
        [
            {
                "para": 2,
                "find": "ánh mắt sắc lạnh nhìn ra sân",
                "replace": "cô liếc vội ra ngoài hiên",
                "fixes": ["M-1"],
                "why": "Đổi cụm tả sáo.",
            }
        ],
        marked,
    )
    assert res["patches_applied"] == 1
    assert res["patches_rejected"] == []
    expected = (
        "Đoạn một giữ nguyên   từng dấu cách và dấu phẩy, không hề đụng.\n\n"
        "***\n\n"
        "Đoạn hai có một chỗ sáo rỗng, cô liếc vội ra ngoài hiên.\n\n"
        "Đoạn ba cũng giữ nguyên 100% — từng ký tự."
    )
    assert res["patched_text"] == expected
    assert not re.search(r"^\[\d+\]\s", res["patched_text"], flags=re.M)


def test_patch_reject_rp1_to_rp7_individually_and_unknown_mark():
    """Tiêu chí 11 & B3: đủ 7 lý do bỏ RP1–RP7 từng ca một; miếng hợp lệ đi cùng vẫn áp; mã M-<n> lạ không làm hỏng."""
    draft = (
        "Đoạn một có chữ lặp, nhìn ra ngõ nhỏ và nhìn ra ngõ nhỏ hai lần.\n\n"
        "Đoạn hai có câu cần sửa ngay lập tức."
    )
    marked = {
        "M-1": {"id": "M-1", "label": "[ưu tiên sửa]", "remind_only": False, "para": 1},
        "M-2": {"id": "M-2", "label": "[chỉ nhắc]", "remind_only": True, "para": 2},
    }
    valid_other = {
        "para": 2,
        "find": "ngay lập tức",
        "replace": "ngay khi vừa thấy bóng người",
        "fixes": ["M-1"],
        "why": "Tránh trạng từ sáo.",
    }

    # RP1: không thấy find
    r1 = apply_refine_patches(
        draft,
        [{"para": 1, "find": "cụm không tồn tại", "replace": "khác", "fixes": ["M-1"], "why": "w"}, valid_other],
        marked,
    )
    assert r1["patches_rejected"] == [{"index": 0, "code": "RP1"}]
    assert r1["patches_applied"] == 1

    # RP2: thấy hơn một lần
    r2 = apply_refine_patches(
        draft,
        [{"para": 1, "find": "nhìn ra ngõ nhỏ", "replace": "ngó ra ngõ", "fixes": ["M-1"], "why": "w"}, valid_other],
        marked,
    )
    assert r2["patches_rejected"] == [{"index": 0, "code": "RP2"}]
    assert r2["patches_applied"] == 1

    # RP3: chồng vùng miếng đứng trước
    r3 = apply_refine_patches(
        draft,
        [
            {"para": 2, "find": "câu cần sửa ngay lập tức", "replace": "câu mới gọn hơn", "fixes": ["M-1"], "why": "w"},
            {"para": 2, "find": "ngay lập tức", "replace": "liền", "fixes": ["so-tay"], "why": "chồng"},
        ],
        marked,
    )
    assert r3["patches_rejected"] == [{"index": 1, "code": "RP3"}]
    assert r3["patches_applied"] == 1
    assert "câu mới gọn hơn." in r3["patched_text"]

    # RP4: replace giống hệt find
    r4 = apply_refine_patches(
        draft,
        [{"para": 2, "find": "ngay lập tức", "replace": "ngay lập tức", "fixes": ["M-1"], "why": "w"}],
        marked,
    )
    assert r4["patches_rejected"] == [{"index": 0, "code": "RP4"}]
    assert r4["patches_applied"] == 0

    # RP5: không có đoạn số para (0 và 99)
    r5 = apply_refine_patches(
        draft,
        [{"para": 99, "find": "Đoạn hai", "replace": "Đoạn ba", "fixes": ["M-1"], "why": "w"}, valid_other],
        marked,
    )
    assert r5["patches_rejected"] == [{"index": 0, "code": "RP5"}]
    assert r5["patches_applied"] == 1

    # RP6: chỉ chạm dòng [chỉ nhắc]
    r6 = apply_refine_patches(
        draft,
        [{"para": 2, "find": "có câu cần sửa", "replace": "cần xem lại câu", "fixes": ["M-2"], "why": "w"}, valid_other],
        marked,
    )
    assert r6["patches_rejected"] == [{"index": 0, "code": "RP6"}]
    assert r6["patches_applied"] == 1

    # RP7: replace chứa dòng trống
    r7 = apply_refine_patches(
        draft,
        [{"para": 2, "find": "có câu cần sửa", "replace": "câu một\n\ncâu hai", "fixes": ["M-1"], "why": "w"}, valid_other],
        marked,
    )
    assert r7["patches_rejected"] == [{"index": 0, "code": "RP7"}]
    assert r7["patches_applied"] == 1

    # Mã M-999 lạ không làm hỏng parse JSON và không làm hỏng miếng vá
    raw_unknown = json.dumps(
        {
            "patches": [
                {
                    "para": 2,
                    "find": "ngay lập tức",
                    "replace": "vội vã",
                    "fixes": ["M-999"],
                    "why": "Sửa chỗ sáo.",
                }
            ],
            "no_change": ["M-888"],
            "notes": [],
        },
        ensure_ascii=False,
    )
    parsed = parse_refine_patch_output(raw_unknown)
    assert parsed["ok"] is True
    r_unk = apply_refine_patches(draft, parsed["patches"], marked)
    assert r_unk["patches_applied"] == 1
    assert "vội vã" in r_unk["patched_text"]


def test_patch_nfc_nfd_and_collapsed_whitespace_matching():
    """Tiêu chí 11: lệch NFD/NFC và khoảng trắng liền nhau vẫn khớp find và thay vào bản gốc."""
    nfd_part = unicodedata.normalize("NFD", "ánh   mắt   sắc   lạnh")
    draft = f"Phần đầu giữ nguyên   khoảng trắng. Lan liếc qua rồi {nfd_part} nhìn bàn."
    res = apply_refine_patches(
        draft,
        [
            {
                "para": 1,
                "find": "ánh mắt sắc lạnh",
                "replace": "ánh nhìn dè chừng",
                "fixes": ["so-tay"],
                "why": "Sửa chữ sáo.",
            }
        ],
        {},
    )
    assert res["patches_applied"] == 1
    assert res["patched_text"] == "Phần đầu giữ nguyên   khoảng trắng. Lan liếc qua rồi ánh nhìn dè chừng nhìn bàn."


def test_patch_empty_replace_deletes_span_and_drops_empty_paragraph():
    """Tiêu chí 11: replace rỗng xóa đúng chỗ; đoạn thành rỗng sau khi áp thì bị bỏ gọn."""
    draft = (
        "Đoạn một giữ nguyên.\n\n"
        "Đoạn hai sẽ bị xóa sạch hoàn toàn.\n\n"
        "Đoạn ba còn nguyên chữ đầu, còn khúc giảng giải thừa này thì bỏ đi."
    )
    res = apply_refine_patches(
        draft,
        [
            {
                "para": 2,
                "find": "Đoạn hai sẽ bị xóa sạch hoàn toàn.",
                "replace": "",
                "fixes": ["logic-lon"],
                "why": "Bỏ đoạn thừa trái dàn ý.",
            },
            {
                "para": 3,
                "find": ", còn khúc giảng giải thừa này thì bỏ đi",
                "replace": "",
                "fixes": ["so-tay"],
                "why": "Bỏ lời giải thích thừa.",
            },
        ],
        {},
    )
    assert res["patches_applied"] == 2
    assert res["patched_text"] == "Đoạn một giữ nguyên.\n\nĐoạn ba còn nguyên chữ đầu."


def test_patch_replace_full_paragraph_and_reverse_order_multi_paragraph():
    """Tiêu chí 11: một miếng thay trọn một đoạn; hai miếng ở hai đoạn khác nhau áp từ cuối lên không lệch."""
    draft = (
        "Đoạn một viết nhầm hành động Lan trói tay mà vẫn giơ kiếm lên.\n\n"
        "Đoạn hai giữ nguyên giữa hai đoạn.\n\n"
        "Đoạn ba nói câu dài dòng cần đổi gọn."
    )
    res = apply_refine_patches(
        draft,
        [
            {
                "para": 1,
                "find": "Đoạn một viết nhầm hành động Lan trói tay mà vẫn giơ kiếm lên.",
                "replace": "Lan cựa cổ tay thử dây thừng, nhận ra nút buộc vẫn chặt.",
                "fixes": ["logic-lon"],
                "why": "Bản nháp viết trói tay mà vung kiếm; đổi thành thử dây thừng.",
            },
            {
                "para": 3,
                "find": "nói câu dài dòng cần đổi gọn",
                "replace": "khép cửa sổ trước cơn mưa",
                "fixes": ["so-tay"],
                "why": "Viết gọn.",
            },
        ],
        {},
    )
    assert res["patches_applied"] == 2
    assert res["patched_text"] == (
        "Lan cựa cổ tay thử dây thừng, nhận ra nút buộc vẫn chặt.\n\n"
        "Đoạn hai giữ nguyên giữa hai đoạn.\n\n"
        "Đoạn ba khép cửa sổ trước cơn mưa."
    )


def test_patch_e2e_packet_numbering_marks_avoid_pairs_and_packet_log(tmp_path: Path):
    """Tiêu chí 12 (B2): gói vá có số đoạn [n], dòng *** không đánh số, mã M-<n>, khối cặp trước sổ tay và nhật ký gói."""
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "patch_pkt.db")
    try:
        update_preset(conn, book["id"], {"refine_unit": "patch", "brief_enabled": False})
        create_style_avoid_pair(
            conn,
            book["id"],
            {"avoid_text": "hít một hơi thật sâu", "prefer_text": "nín lặng nửa nhịp", "note": ""},
        )
        draft_text = (
            _build_clean_chapter()
            + "\n\nHơn thế nữa, Lan thấy chiếc ấm có vết nứt mờ bên quai."
        )
        save_chapter_content(conn, chap["id"], draft_text, source="ai_draft")

        pack = build_refine_input(conn, chap["id"], rng=random.Random(3))
        groups = [b["group"] for b in pack["blocks"]]
        assert groups[groups.index("style_avoid_pairs") + 1] == "style_handbook"

        draft_blk = next(b["text"] for b in pack["blocks"] if b["group"] == "draft_text")
        assert "[1] Sáng sớm, Lan mở hai cánh cửa gỗ" in draft_blk
        assert "[2] “Hôm nay khách tới sớm quá nhỉ,”" in draft_blk
        assert "\n***\n" in draft_blk
        assert "[6] *** " not in draft_blk and "[5] ***" not in draft_blk

        findings_blk = next(b["text"] for b in pack["blocks"] if b["group"] == "machine_findings")
        nhip_marks = [
            m_id
            for m_id, meta in pack["marked_items"].items()
            if meta.get("rule_id") == "NHIP_009_BLOCK"
        ]
        assert len(nhip_marks) == 1
        target_mark_id = nhip_marks[0]
        assert f"{target_mark_id} [" in findings_blk
        assert "Hơn thế nữa, Lan thấy chiếc ấm có vết nứt mờ bên quai." in findings_blk
        assert pack["marked_items"]

        # Chạy vá thật qua cổng giả -> kiểm writing_step.packet_log_json & prompt_version
        # _build_clean_chapter có 6 đoạn đánh số [1]..[6] (+ *** không đánh số) -> đoạn thêm ở cuối là [7]
        patch_reply = json.dumps(
            {
                "patches": [
                    {
                        "para": 7,
                        "find": "Hơn thế nữa, Lan thấy chiếc ấm",
                        "replace": "Lan liếc thấy chiếc ấm",
                        "fixes": [target_mark_id],
                        "why": "Bỏ từ nối nghị luận.",
                    }
                ],
                "no_change": [],
                "notes": [],
            },
            ensure_ascii=False,
        )
        transport, _ = _make_role_transport(
            outline_obj=_make_sample_outline(f"C-{lan['id']}"),
            draft_text=draft_text,
            refine_replies=[{"text": patch_reply, "finish_reason": "stop"}],
        )
        res = run_refine(conn, chap["id"], config=_TEST_AI_CONFIG, transport=transport)
        assert res["refined"] is True
        step_row = conn.execute(
            "SELECT prompt_version, packet_log_json FROM writing_step WHERE chapter_id = ? AND role = 'refine' ORDER BY id DESC LIMIT 1",
            (chap["id"],),
        ).fetchone()
        assert json.loads(step_row["prompt_version"])["refine_patch.md"] == 1
        assert json.loads(step_row["packet_log_json"])["role"] == "refine"
    finally:
        conn.close()


def test_patch_e2e_all_rejected_or_empty_patches_and_no_change_is_noop(tmp_path: Path):
    """Tiêu chí 12 (B4): mọi miếng hỏng hoặc patches rỗng -> giữ nháp, patches_applied=0, không phát hiện, không gọi lại; no_change vào nhật ký."""
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "patch_noop.db")
    try:
        update_preset(conn, book["id"], {"refine_unit": "patch", "brief_enabled": False})
        draft_text = _build_clean_chapter()
        draft_ver = save_chapter_content(conn, chap["id"], draft_text, source="ai_draft")

        reply = json.dumps(
            {
                "patches": [
                    {
                        "para": 999,
                        "find": "chữ không tồn tại",
                        "replace": "chữ khác",
                        "fixes": ["so-tay"],
                        "why": "Thử miếng hỏng.",
                    }
                ],
                "no_change": ["M-1"],
                "notes": [],
            },
            ensure_ascii=False,
        )
        transport, calls = _make_role_transport(
            outline_obj=_make_sample_outline(f"C-{lan['id']}"),
            draft_text=draft_text,
            refine_replies=[{"text": reply, "finish_reason": "stop"}],
        )
        res = run_refine(conn, chap["id"], config=_TEST_AI_CONFIG, transport=transport)
        assert res["refined"] is False
        assert res["result"] == "passed"
        assert res["chapter_version_id"] == draft_ver["id"]
        assert len([c for c in calls if c["role"] == "refine"]) == 1
        assert [v["source"] for v in list_chapter_versions(conn, chap["id"])] == ["ai_draft"]
        assert [f for f in list_findings(conn, chap["id"]) if f["source"] == "refine"] == []

        step_row = conn.execute(
            "SELECT gate_results_json FROM writing_step WHERE chapter_id = ? AND role = 'refine' ORDER BY id DESC LIMIT 1",
            (chap["id"],),
        ).fetchone()
        g0 = json.loads(step_row["gate_results_json"])[0]
        assert g0["refine_unit"] == "patch"
        assert g0["patches_applied"] == 0
        assert g0["patches_rejected"] == [{"index": 0, "code": "RP5"}]
        assert g0["no_change"] == ["M-1"]
    finally:
        conn.close()


def test_patch_e2e_c5_rf6_new_block_code_retries_once_then_falls_back_auto_and_manual(tmp_path: Path):
    """Tiêu chí 5 & 12 (B5, A4): sinh mã block mới trượt C5 (RF6) -> gọi lại 1 lần kèm câu §5b, vẫn trượt giữ nháp (cả lượt viết lẫn API)."""
    # 1) Đường lượt viết tự động
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "c5_auto.db")
    try:
        update_preset(conn, book["id"], {"refine_unit": "patch", "brief_enabled": False})
        char_ref = f"C-{lan['id']}"
        outline_obj = _make_sample_outline(char_ref)
        # Bản nháp có 1 lỗi block DAU-004 ("!!"), vá bỏ "!!" nhưng lại chèn "Hơn thế nữa, " (NHIP-009 mới!)
        # => new_block == draft_block == 1 (qua C4) nhưng sinh mã block mới (trượt C5 với RF6).
        draft_text = _build_clean_chapter() + "\n\nNgoài ngõ tiếng chuông cửa reo vang!!"
        # C5 & RF6 (lưu ý _build_clean_chapter có 6 đoạn đánh số [1]..[6] -> đoạn cuối là [7];
        # dùng câu vá sạch "ngoài ngõ" không lặp từ "chuông cửa" của đoạn trước để không kích hoạt NHIP_005)
        bad_patch = json.dumps(
            {
                "patches": [
                    {
                        "para": 7,
                        "find": "Ngoài ngõ tiếng chuông cửa reo vang!!",
                        "replace": "Hơn thế nữa, ngoài ngõ có tiếng chân bước.",
                        "fixes": ["so-tay"],
                        "why": "Thay dấu chấm than bằng từ nối nghị luận.",
                    }
                ],
                "no_change": [],
                "notes": [],
            },
            ensure_ascii=False,
        )
        transport, calls = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[
                {"text": bad_patch, "finish_reason": "stop"},
                {"text": bad_patch, "finish_reason": "stop"},
            ],
        )
        run = create_writing_run(
            conn, chap["id"], "Thử C5 tự động", config=_TEST_AI_CONFIG, transport=transport
        )
        done = approve_outline(
            conn, run["id"], outline_obj, config=_TEST_AI_CONFIG, transport=transport
        )
        assert done["status"] == "done"

        ref_calls = [c for c in calls if c["role"] == "refine"]
        assert len(ref_calls) == 2
        retry_msg = ref_calls[1]["messages"][1]["content"]
        assert "Bản vá trước của bạn không dùng được vì:" in retry_msg
        assert retry_msg.index("Bản vá trước của bạn không dùng được vì:") < retry_msg.index(_REFINE_PATCH_TASK_PROMPT)
        assert [v["source"] for v in list_chapter_versions(conn, chap["id"])] == ["ai_draft"]
        assert any(f["rule_id"] == "REFINE_UNRESOLVED" for f in list_findings(conn, chap["id"]))

        steps = conn.execute(
            "SELECT gate_results_json FROM writing_step WHERE writing_run_id = ? AND role = 'refine' ORDER BY id ASC",
            (run["id"],),
        ).fetchall()
        g1 = json.loads(steps[0]["gate_results_json"])[0]
        g2 = json.loads(steps[1]["gate_results_json"])[0]
        assert any(e["code"] == "RF6" for e in g1["errors"])
        assert g1["gates"]["C5"]["passed"] is False
        assert "NHIP-009" in g1["gates"]["C5"]["new_block_codes"]
        assert g2["result"] == "fell_back"
        assert any(e["code"] == "RF6" for e in g2["errors"])
    finally:
        conn.close()

    # 2) Đường tác giả bấm POST /api/chapters/{id}/refine ở chế độ vá
    db_path2, app, client = _make_auth_client(tmp_path, "c5_manual.db")
    with client:
        assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
        b2 = client.post("/api/books", json={"title": "Sách Bấm Tay Vá"}).json()
        lan2 = client.post(
            f"/api/books/{b2['id']}/characters", json={"name": "Lan", "tier": "main"}
        ).json()
        client.put(
            "/api/presets",
            params={"book_id": b2["id"]},
            json={"config_json": {"refine_unit": "patch"}},
        )
        c2 = client.post(f"/api/books/{b2['id']}/chapters", json={"title": "Chương 1"}).json()
        draft_text2 = _build_clean_chapter() + "\n\nNgoài ngõ tiếng chuông cửa reo vang!!"
        v2 = client.post(
            f"/api/chapters/{c2['id']}/chapter_versions", json={"content": draft_text2}
        ).json()
        app.state.ai_transport, calls2 = _make_role_transport(
            outline_obj=_make_sample_outline(f"C-{lan2['id']}"),
            draft_text=draft_text2,
            refine_replies=[
                {"text": bad_patch, "finish_reason": "stop"},
                {"text": bad_patch, "finish_reason": "stop"},
            ],
        )
        res_post = client.post(f"/api/chapters/{c2['id']}/refine")
        assert res_post.status_code == 200
        assert res_post.json()["refined"] is False
        assert res_post.json()["chapter_version_id"] == v2["id"]
        assert len([c for c in calls2 if c["role"] == "refine"]) == 2


def test_patch_e2e_invalid_json_retries_once_then_passes_saves_ai_patch_and_notes(tmp_path: Path):
    """Tiêu chí 12 (B3–B6): JSON sai khuôn gọi lại 1 lần -> đạt chốt lưu ai_patch, REFINE_NOTE_*, 2 chapter_stat và đủ khóa B5."""
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "patch_pass.db")
    try:
        update_preset(conn, book["id"], {"refine_unit": "patch", "brief_enabled": False})
        draft_text = (
            _build_clean_chapter()
            + "\n\nHơn thế nữa, Lan thấy chiếc ấm có vết nứt mờ bên quai."
        )
        draft_ver = save_chapter_content(conn, chap["id"], draft_text, source="ai_draft")

        good_patch = json.dumps(
            {
                "patches": [
                    {
                        "para": 2,
                        "find": "nghe tiếng dép lẹp kẹp ngoài ngõ",
                        "replace": "thấy bóng khách ngoài cổng",
                        "fixes": ["logic-lon"],
                        "why": "Cảnh trước đóng cửa nên đổi từ nghe tiếng dép sang thấy bóng qua khe cổng.",
                    },
                    {
                        "para": 7,
                        "find": "Hơn thế nữa, Lan thấy chiếc ấm",
                        "replace": "Lan cầm chiếc ấm",
                        "fixes": ["M-1", "logic-vun"],
                        "why": "Bỏ từ nối sáo và khớp hành động cầm ấm.",
                    },
                ],
                "no_change": ["M-2"],
                "notes": [{"kind": "chưa sửa", "text": "Cảnh sau cần nói rõ ai trả tiền."}],
            },
            ensure_ascii=False,
        )
        transport, calls = _make_role_transport(
            outline_obj=_make_sample_outline(f"C-{lan['id']}"),
            draft_text=draft_text,
            refine_replies=[
                {"text": "Đây không phải JSON hợp lệ {", "finish_reason": "stop"},
                {"text": good_patch, "finish_reason": "stop"},
            ],
        )
        res = run_refine(conn, chap["id"], config=_TEST_AI_CONFIG, transport=transport)
        assert res["refined"] is True
        assert res["result"] == "retried"
        assert len([c for c in calls if c["role"] == "refine"]) == 2

        saved_ver = get_chapter_version(conn, res["chapter_version_id"])
        assert saved_ver is not None and saved_ver["source"] == "ai_patch"
        assert "thấy bóng khách ngoài cổng" in saved_ver["content"]
        assert "Lan cầm chiếc ấm" in saved_ver["content"]
        assert not re.search(r"^\[\d+\]\s", saved_ver["content"], flags=re.M)

        assert get_chapter_stat(conn, draft_ver["id"]) is not None
        assert get_chapter_stat(conn, saved_ver["id"]) is not None

        ref_findings = {
            f["rule_id"]: f for f in list_findings(conn, chap["id"]) if f["source"] == "refine"
        }
        assert "REFINE_NOTE_MAJOR" in ref_findings
        assert "nghe tiếng dép lẹp kẹp ngoài ngõ" in ref_findings["REFINE_NOTE_MAJOR"]["advice"]
        assert "thấy bóng khách ngoài cổng" in ref_findings["REFINE_NOTE_MAJOR"]["advice"]
        assert "REFINE_NOTE_MINOR" in ref_findings
        assert ref_findings["REFINE_NOTE_UNFIXED"]["advice"] == "Cảnh sau cần nói rõ ai trả tiền."

        steps = conn.execute(
            "SELECT error_kind, gate_results_json FROM writing_step WHERE chapter_id = ? AND role = 'refine' ORDER BY id ASC",
            (chap["id"],),
        ).fetchall()
        assert steps[0]["error_kind"] == "invalid_json"
        g_final = json.loads(steps[1]["gate_results_json"])[0]
        for key in (
            "refine_unit",
            "touched_ratio",
            "net_added_ratio",
            "patches_applied",
            "patches_rejected",
            "no_change",
            "attempt",
            "gates",
            "draft_rates",
            "final_rates",
        ):
            assert key in g_final
        assert g_final["refine_unit"] == "patch"
        assert g_final["patches_applied"] == 2
        assert g_final["patches_rejected"] == []
        assert g_final["no_change"] == ["M-2"]
        assert g_final["touched_ratio"] > 0.0
    finally:
        conn.close()


def test_patch_e2e_resume_after_saved_ai_patch_and_refine_view_human_labels(
    tmp_path: Path, monkeypatch
):
    """Tiêu chí 12 (B6, B7): Chạy tiếp sau ai_patch không gọi AI lại; refine_view + findings.js dịch lời người RF1–RF6 & RP1–RP7."""
    # 1) Resume sau khi đã lưu ai_patch -> không gọi AI lại
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "resume_patch.db")
    try:
        update_preset(conn, book["id"], {"refine_unit": "patch", "brief_enabled": False})
        outline_obj = _make_sample_outline(f"C-{lan['id']}")
        draft_text = (
            _build_clean_chapter()
            + "\n\nHơn thế nữa, Lan thấy chiếc ấm có vết nứt mờ bên quai."
        )
        good_patch = json.dumps(
            {
                "patches": [
                    {
                        "para": 7,
                        "find": "Hơn thế nữa, Lan thấy chiếc ấm",
                        "replace": "Lan thấy chiếc ấm",
                        "fixes": ["M-4"],
                        "why": "Bỏ từ nối nghị luận.",
                    }
                ],
                "no_change": [],
                "notes": [{"kind": "chưa sửa", "text": "Cần kiểm lại tiền quầy."}],
            },
            ensure_ascii=False,
        )
        t_run, calls_run = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[{"text": good_patch, "finish_reason": "stop"}],
        )
        import app.pipeline.refine as refine_mod

        orig_finalize = refine_mod._finalize_refine_win
        crash_once = True

        def fail_after_finalize(*args, **kwargs):
            nonlocal crash_once
            out = orig_finalize(*args, **kwargs)
            if crash_once:
                crash_once = False
                raise AIGatewayError("Mất kết nối giả sau khi lưu ai_patch")
            return out

        monkeypatch.setattr("app.pipeline.refine._finalize_refine_win", fail_after_finalize)
        run = create_writing_run(
            conn, chap["id"], "Thử resume vá", config=_TEST_AI_CONFIG, transport=t_run
        )
        err_run = approve_outline(
            conn, run["id"], outline_obj, config=_TEST_AI_CONFIG, transport=t_run
        )
        assert err_run["status"] == "error"
        assert err_run["failed_status"] == "refining"
        assert len([c for c in calls_run if c["role"] == "refine"]) == 1

        monkeypatch.setattr("app.pipeline.refine._finalize_refine_win", orig_finalize)
        done = resume_writing_run(
            conn, run["id"], config=_TEST_AI_CONFIG, transport=t_run
        )
        assert done["status"] == "done"
        assert len([c for c in calls_run if c["role"] == "refine"]) == 1
        patch_vers = [v for v in list_chapter_versions(conn, chap["id"]) if v["source"] == "ai_patch"]
        assert len(patch_vers) == 1
        assert [f for f in list_findings(conn, chap["id"]) if f["source"] == "refine"]
    finally:
        conn.close()

    # 2) HTTP refine_view sau ai_patch + kiểm tĩnh lời người trong findings.js
    _, app, client = _make_auth_client(tmp_path, "view_patch.db")
    with client:
        assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
        b = client.post("/api/books", json={"title": "Sách View Vá"}).json()
        l2 = client.post(
            f"/api/books/{b['id']}/characters", json={"name": "Lan", "tier": "main"}
        ).json()
        client.put(
            "/api/presets",
            params={"book_id": b["id"]},
            json={"config_json": {"refine_unit": "patch"}},
        )
        ch = client.post(f"/api/books/{b['id']}/chapters", json={"title": "Chương 1"}).json()
        draft = _build_clean_chapter() + "\n\nHơn thế nữa, Lan thấy chiếc ấm có vết nứt mờ bên quai."
        client.post(f"/api/chapters/{ch['id']}/chapter_versions", json={"content": draft})
        reply_mix = json.dumps(
            {
                "patches": [
                    {
                        "para": 7,
                        "find": "Hơn thế nữa, Lan thấy chiếc ấm",
                        "replace": "Lan thấy chiếc ấm",
                        "fixes": ["M-4"],
                        "why": "Bỏ từ nối.",
                    },
                    {
                        "para": 99,
                        "find": "x",
                        "replace": "y",
                        "fixes": ["so-tay"],
                        "why": "hỏng RP5.",
                    },
                ],
                "no_change": [],
                "notes": [],
            },
            ensure_ascii=False,
        )
        app.state.ai_transport, _ = _make_role_transport(
            outline_obj=_make_sample_outline(f"C-{l2['id']}"),
            draft_text=draft,
            refine_replies=[{"text": reply_mix, "finish_reason": "stop"}],
        )
        assert client.post(f"/api/chapters/{ch['id']}/refine").status_code == 200
        rv = client.get(f"/api/chapters/{ch['id']}/refine_view").json()
        assert rv["has_ai_refine_version"] is True
        assert rv["current_chapter_version"]["source"] == "ai_patch"
        assert rv["diff"] is not None and rv["diff"]["has_changes"] is True
        assert rv["last_refine"]["refine_unit"] == "patch"
        assert rv["last_refine"]["patches_applied"] == 1
        assert rv["last_refine"]["patches_rejected"] == [{"index": 1, "code": "RP5"}]

    findings_js = (_REPO_ROOT / "web" / "js" / "findings.js").read_text(encoding="utf-8")
    for code in ("RF1:", "RF2:", "RF3:", "RF4:", "RF5:", "RF6:", "RP1:", "RP2:", "RP3:", "RP4:", "RP5:", "RP6:", "RP7:"):
        assert code in findings_js
    assert "_formatPatchSummaryLine" in findings_js
    assert "_humanizeRefineReasonText" in findings_js


def test_patch_noop_preserves_logic_notes_on_draft_first_and_retry(tmp_path: Path):
    """Sửa lần 1 (điểm 1): no_op khi patches rỗng hoặc mọi miếng bị bỏ vẫn giữ notes thành REFINE_NOTE_UNFIXED gắn bản nháp."""
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "noop_notes.db")
    try:
        update_preset(conn, book["id"], {"refine_unit": "patch", "brief_enabled": False})
        draft_text = _build_clean_chapter()
        draft_ver = save_chapter_content(conn, chap["id"], draft_text, source="ai_draft")
        outline_obj = _make_sample_outline(f"C-{lan['id']}")

        # Ca 1: Lần 1 patches rỗng kèm 1 mục notes
        empty_with_note = json.dumps(
            {
                "patches": [],
                "no_change": [],
                "notes": [{"kind": "chưa sửa", "text": "Thiếu chi tiết giờ đóng cổng."}],
            },
            ensure_ascii=False,
        )
        t1, _ = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[{"text": empty_with_note, "finish_reason": "stop"}],
        )
        res1 = run_refine(conn, chap["id"], config=_TEST_AI_CONFIG, transport=t1)
        assert res1["refined"] is False
        assert res1["result"] == "passed"
        assert res1["chapter_version_id"] == draft_ver["id"]
        assert res1["note_findings_count"] == 1
        assert len(list_chapter_versions(conn, chap["id"])) == 1
        notes1 = [
            f
            for f in list_findings(conn, chap["id"])
            if f["source"] == "refine"
        ]
        assert len(notes1) == 1
        assert notes1[0]["rule_id"] == "REFINE_NOTE_UNFIXED"
        assert notes1[0]["chapter_version_id"] == draft_ver["id"]
        assert "Thiếu chi tiết giờ đóng cổng." in notes1[0]["advice"]

        # Ca 2: Mọi miếng bị bỏ kèm 1 mục notes
        rejected_with_note = json.dumps(
            {
                "patches": [
                    {
                        "para": 999,
                        "find": "không có",
                        "replace": "khác",
                        "fixes": ["so-tay"],
                        "why": "Thử RP5.",
                    }
                ],
                "no_change": [],
                "notes": [{"kind": "chưa sửa", "text": "Nhân vật nhắc nhầm tên."}],
            },
            ensure_ascii=False,
        )
        t2, _ = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[{"text": rejected_with_note, "finish_reason": "stop"}],
        )
        res2 = run_refine(conn, chap["id"], config=_TEST_AI_CONFIG, transport=t2)
        assert res2["refined"] is False
        assert res2["result"] == "passed"
        assert res2["chapter_version_id"] == draft_ver["id"]
        assert res2["note_findings_count"] == 1
        assert len(list_chapter_versions(conn, chap["id"])) == 1
        notes2 = [f for f in list_findings(conn, chap["id"]) if f["source"] == "refine"]
        assert len(notes2) == 1
        assert notes2[0]["rule_id"] == "REFINE_NOTE_UNFIXED"
        assert notes2[0]["chapter_version_id"] == draft_ver["id"]
        assert "Nhân vật nhắc nhầm tên." in notes2[0]["advice"]

        # Ca 3: Lần 1 JSON hỏng -> gọi lại lần 2 trả patches rỗng kèm notes
        retry_note = json.dumps(
            {
                "patches": [],
                "no_change": [],
                "notes": [{"kind": "chưa sửa", "text": "Mâu thuẫn thời gian giữa hai cảnh."}],
            },
            ensure_ascii=False,
        )
        t3, calls3 = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[
                {"text": "{không phải json", "finish_reason": "stop"},
                {"text": retry_note, "finish_reason": "stop"},
            ],
        )
        res3 = run_refine(conn, chap["id"], config=_TEST_AI_CONFIG, transport=t3)
        assert len([c for c in calls3 if c["role"] == "refine"]) == 2
        assert res3["refined"] is False
        assert res3["result"] == "retried"
        assert res3["chapter_version_id"] == draft_ver["id"]
        assert res3["note_findings_count"] == 1
        notes3 = [f for f in list_findings(conn, chap["id"]) if f["source"] == "refine"]
        assert len(notes3) == 1
        assert notes3[0]["rule_id"] == "REFINE_NOTE_UNFIXED"
        assert notes3[0]["chapter_version_id"] == draft_ver["id"]
        assert "Mâu thuẫn thời gian giữa hai cảnh." in notes3[0]["advice"]
    finally:
        conn.close()


def test_patch_apply_two_patches_same_paragraph_length_change_reverse_order():
    """Sửa lần 1 (điểm 2a): hai miếng trong cùng một đoạn, miếng trước đổi độ dài chữ vẫn không làm lệch miếng sau."""
    draft = (
        "Mở đầu đoạn một có cụm đầu tiên rất ngắn và phần giữa giữ nguyên y hệt rồi tới cụm thứ hai cần sửa ở cuối đoạn.\n\n"
        "Đoạn hai giữ nguyên từng ký tự."
    )
    marked = {
        "M-1": {"id": "M-1", "label": "[ưu tiên sửa]", "remind_only": False, "para": 1},
    }
    res = apply_refine_patches(
        draft,
        [
            {
                "para": 1,
                "find": "cụm đầu tiên rất ngắn",
                "replace": "cụm mở đầu đã được viết lại dài hơn rất nhiều chữ",
                "fixes": ["M-1"],
                "why": "Thay đổi độ dài ở đầu đoạn.",
            },
            {
                "para": 1,
                "find": "cụm thứ hai cần sửa",
                "replace": "đoạn cuối gọn",
                "fixes": ["logic-vun"],
                "why": "Sửa cụm phía sau cùng đoạn.",
            },
        ],
        marked,
    )
    assert res["patches_applied"] == 2
    assert res["patches_rejected"] == []
    expected = (
        "Mở đầu đoạn một có cụm mở đầu đã được viết lại dài hơn rất nhiều chữ "
        "và phần giữa giữ nguyên y hệt rồi tới đoạn cuối gọn ở cuối đoạn.\n\n"
        "Đoạn hai giữ nguyên từng ký tự."
    )
    assert res["patched_text"] == expected


def test_patch_apply_find_collapses_double_space_and_newline_against_single_space():
    """Sửa lần 1 (điểm 2b): đoạn gốc chỉ có một dấu cách vẫn khớp khi find có hai dấu cách liền nhau hoặc xuống dòng."""
    draft = "Đoạn gốc viết liền mạch có một dấu cách giữa từng chữ một và giữ nguyên mọi thứ còn lại."
    res_double = apply_refine_patches(
        draft,
        [
            {
                "para": 1,
                "find": "một  dấu  cách giữa từng",
                "replace": "đúng khoảng trắng giữa các",
                "fixes": ["so-tay"],
                "why": "Hai dấu cách liền nhau trong find.",
            }
        ],
        {},
    )
    assert res_double["patches_applied"] == 1
    assert (
        res_double["patched_text"]
        == "Đoạn gốc viết liền mạch có đúng khoảng trắng giữa các chữ một và giữ nguyên mọi thứ còn lại."
    )

    res_newline = apply_refine_patches(
        draft,
        [
            {
                "para": 1,
                "find": "một\ndấu cách giữa từng",
                "replace": "khoảng trống giữa các",
                "fixes": ["so-tay"],
                "why": "Xuống dòng trong find.",
            }
        ],
        {},
    )
    assert res_newline["patches_applied"] == 1
    assert (
        res_newline["patched_text"]
        == "Đoạn gốc viết liền mạch có khoảng trống giữa các chữ một và giữ nguyên mọi thứ còn lại."
    )
