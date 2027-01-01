"""Bộ kiểm thử GĐ5 5.11 — Sửa sau Điểm dừng 5 lần 2 (việc 1–6)."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
import tomllib
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

import app.ai_gateway.call_log
from app.config import save_config
from app.main import create_app
from app.pipeline import (
    approve_outline,
    check_refine_gates,
    create_writing_run,
    run_refine_step,
)
from app.pipeline.draft import _DRAFT_CONTINUE_PROMPT, _DRAFT_INCOMPLETE_ENDING_MESSAGE
from app.preset import update_preset
from app.repetition_check import get_overused_items
from app.repetition_check.checker import collect_book_story_name_terms
from app.storage import (
    MIDDLE_CHAPTER_NO_LEDGER_UPDATE_NOTICE,
    apply_migrations,
    create_book,
    create_chapter,
    get_chapter,
    list_chapter_versions,
    open_database,
    save_chapter_content,
)
from app.style_check import check_chapter_version, check_text
from app.style_check.truncation import has_incomplete_story_ending
from app.world import (
    create_character,
    create_lore_entry,
    create_story_event,
    update_chapter_context,
    update_setting_profile,
)
from app.world.chapter_context import get_chapter_context
from app.world.setting_profile import get_setting_profile
from tests.test_draft import (
    _TEST_AI_CONFIG as _DRAFT_AI_CONFIG,
    _approve_with_transport,
    _make_queued_sse_transport,
    _make_sample_outline as _make_draft_outline,
    _seed_book_and_two_chapters,
)
from tests.test_refine import (
    _TEST_AI_CONFIG,
    _build_clean_chapter,
    _make_role_transport,
    _make_sample_outline,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Ca 2 (Việc 1): Chốt C4 đếm bản nháp và bản sửa cùng một cách
# ---------------------------------------------------------------------------


def test_ca02_c4_counts_draft_and_refined_with_same_filter_and_patch_mode(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "v1_c4.db")
    try:
        book = create_book(conn, "Truyện C4 đồng nhất")
        book_id = int(book["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch1_id = int(ch1["id"])

        # Biên niên chứa cụm "mặt bàn gỗ" (không phải tên người/nơi -> NHIP-005 vẫn bắt ở cả hai bản)
        create_story_event(
            conn,
            book_id,
            {
                "story_day": 1,
                "day_certainty": "exact",
                "content": "Lan đặt chén trà lên mặt bàn gỗ rồi mở cửa sổ.",
                "character_ids": [int(lan["id"])],
            },
        )

        base_clean = _build_clean_chapter()
        draft_text = (
            base_clean
            + "\n\nLan nhìn mặt bàn gỗ một lúc. Cô lau mặt bàn gỗ sạch sẽ rồi ngồi cạnh mặt bàn gỗ chờ khách."
        )
        # Bản sửa giữ nguyên 3 lần "mặt bàn gỗ" -> cùng số lỗi với bản nháp -> C4 phải qua
        refined_same_errors = (
            base_clean
            + "\n\nLan nhìn mặt bàn gỗ một lúc. Cô lau mặt bàn gỗ tỉ mỉ rồi ngồi cạnh mặt bàn gỗ chờ khách."
        )
        ver_draft = save_chapter_content(conn, ch1_id, draft_text)
        check_chapter_version(conn, int(ver_draft["id"]))

        # Giả lập phát hiện đã lưu lệch đi để chứng minh C4 không đọc bảng finding cũ
        conn.execute("DELETE FROM finding WHERE chapter_version_id = ?", (int(ver_draft["id"]),))
        conn.commit()

        gate_pass = check_refine_gates(
            conn,
            ch1_id,
            draft_text,
            refined_same_errors,
            reference_cv_id=int(ver_draft["id"]),
        )
        assert gate_pass["gates"]["C4"]["passed"] is True
        assert gate_pass["gates"]["C4"]["draft_observe"] == gate_pass["gates"]["C4"]["new_observe"]
        assert gate_pass["gates"]["C4"]["draft_block"] == gate_pass["gates"]["C4"]["new_block"]

        # Ca âm: bản sửa thêm lỗi thật (tăng observe/block) -> C4 trượt
        refined_worse = (
            refined_same_errors
            + "\n\nCô thấy ánh đèn vàng hắt lên nền gạch. Ánh đèn vàng rọi qua khung cửa. Dưới ánh đèn vàng, mọi thứ im ắng."
        )
        gate_fail = check_refine_gates(
            conn,
            ch1_id,
            draft_text,
            refined_worse,
            reference_cv_id=int(ver_draft["id"]),
        )
        assert gate_fail["gates"]["C4"]["passed"] is False
        assert any(e["code"] == "RF4" for e in gate_fail["errors"])

        # Chế độ patch: bản nháp có cụm lặp trùng biên niên, miếng vá sửa đoạn sạch -> hai bản đếm cùng bộ lọc -> qua C4 & C5
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch2_id = int(ch2["id"])
        patch_draft = (
            base_clean
            + "\n\nCô nhìn mặt bàn gỗ một lúc. Cô lau mặt bàn gỗ sạch sẽ rồi ngồi cạnh mặt bàn gỗ chờ khách."
        )
        ver2 = save_chapter_content(conn, ch2_id, patch_draft)
        update_preset(conn, book_id, {"refine_unit": "patch", "auto_refine": True})
        patch_reply = json.dumps(
            {
                "patches": [
                    {
                        "para": 1,
                        "find": "chờ nước sôi lục bục rồi mới rót ra chén sứ",
                        "replace": "chờ nước sôi sùng sục rồi mới rót ra tách sứ",
                        "fixes": ["logic-vun"],
                        "why": "Đổi chữ nhẹ cho gọn.",
                    }
                ],
                "no_change": [],
                "notes": [],
            },
            ensure_ascii=False,
        )
        t_patch, _ = _make_role_transport(
            outline_obj=_make_sample_outline(f"C-{lan['id']}"),
            draft_text=patch_draft,
            refine_replies=[{"text": patch_reply, "finish_reason": "stop"}],
        )
        res_patch = run_refine_step(
            conn,
            ch2_id,
            base_chapter_version_id=int(ver2["id"]),
            force_refine=True,
            config=_TEST_AI_CONFIG,
            transport=t_patch,
        )
        assert res_patch["refined"] is True
        assert res_patch["result"] == "passed"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ca 3 (Việc 2): Chốt C2 nhận địa danh bỏ chữ chỉ loại nơi
# ---------------------------------------------------------------------------


def test_ca03_c2_accepts_place_without_type_prefix_in_both_directions(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "v2_c2.db")
    try:
        book = create_book(conn, "Truyện C2 địa danh")
        book_id = int(book["id"])
        create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        create_lore_entry(conn, book_id, {"title": "Phố Hàng Buồm", "content": "Phố cổ."})
        create_lore_entry(conn, book_id, {"title": "Chợ Đồng Xuân", "content": "Chợ lớn."})
        create_lore_entry(conn, book_id, {"title": "Hồ Gươm", "content": "Hồ trung tâm."})
        ch = create_chapter(conn, book_id, "Chương 1", number=1)
        ch_id = int(ch["id"])

        base = _build_clean_chapter(place_name="Phố Hàng Buồm")
        # 1. Nháp có "Phố Hàng Buồm", bản sửa chỉ có "Hàng Buồm" -> không báo mất
        refined_short = base.replace("Phố Hàng Buồm", "Hàng Buồm")
        g1 = check_refine_gates(conn, ch_id, base, refined_short)
        assert g1["gates"]["C2"]["passed"] is True, g1["gates"]["C2"]

        # 2. Nháp có "Hàng Buồm", bản sửa có "Phố Hàng Buồm" -> không báo thêm
        g2 = check_refine_gates(conn, ch_id, refined_short, base)
        assert g2["gates"]["C2"]["passed"] is True, g2["gates"]["C2"]

        # 3. Bản sửa bỏ hẳn địa danh -> vẫn báo mất
        refined_dropped = base.replace("Phố Hàng Buồm", "con phố nhỏ")
        g3 = check_refine_gates(conn, ch_id, base, refined_dropped)
        assert g3["gates"]["C2"]["passed"] is False
        assert "Phố Hàng Buồm" in g3["gates"]["C2"]["missing_names"]

        # 4. Bản sửa thêm một địa danh khác trong sổ -> vẫn báo thêm
        refined_added = base + "\n\nChiều muộn, cô đi ngang qua Chợ Đồng Xuân rồi mới về."
        g4 = check_refine_gates(conn, ch_id, base, refined_added)
        assert g4["gates"]["C2"]["passed"] is False
        assert "Chợ Đồng Xuân" in g4["gates"]["C2"]["unexpected_names"]

        # 5. Ca bảo vệ 1 âm tiết: "Hồ Gươm" chỉ còn "Gươm" -> vẫn báo mất
        draft_hg = _build_clean_chapter(place_name="Hồ Gươm")
        refined_guom = draft_hg.replace("Hồ Gươm", "Gươm")
        g5 = check_refine_gates(conn, ch_id, draft_hg, refined_guom)
        assert g5["gates"]["C2"]["passed"] is False
        assert "Hồ Gươm" in g5["gates"]["C2"]["missing_names"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ca 4 (Việc 3): Luật NHIP-005 chỉ lọc theo 5 nguồn tên; Đã dùng nhiều giữ lọc rộng
# ---------------------------------------------------------------------------


def test_ca04_nhip005_filters_only_five_name_sources_while_overused_keeps_broad(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "v3_nhip005.db")
    try:
        book = create_book(conn, "Truyện NHIP-005")
        book_id = int(book["id"])

        # Năm nguồn tên: character_name, character_alias, lore_entry, scene_location, chapter_context_location
        lan = create_character(
            conn,
            book_id,
            {"name": "Trần Minh Quân", "aliases": ["Cậu Ba Xóm Chùa"], "tier": "main"},
        )
        create_lore_entry(
            conn,
            book_id,
            {"title": "Xưởng Dệt Kim Cũ", "content": "Nơi họp."},
        )

        # Tạo 3 chương trước đều có "ngăn kéo khóa đồng" để kiểm khối "Đã dùng nhiều"
        for num in (1, 2, 3):
            prev_ch = create_chapter(conn, book_id, f"Chương {num}", number=num)
            prev_ver = save_chapter_content(
                conn,
                int(prev_ch["id"]),
                f"Buổi sáng, người gác kho mở ngăn kéo khóa đồng lần {num} ở ga tàu.",
            )
            if num == 1:
                conn.execute(
                    "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
                    (int(prev_ver["id"]), int(prev_ch["id"])),
                )
                conn.execute(
                    "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, location, present_json, summary, hanging, created_at) "
                    "VALUES (?, ?, 1, 'Bến Đò Sông Đáy', '[]', 'Tóm tắt', '', '2026-12-16T00:00:00Z')",
                    (int(prev_ch["id"]), int(prev_ver["id"])),
                )
        conn.commit()

        # Nguồn từ biên niên (story_event) và tình trạng (state_row) -> NHIP-005 PHẢI BÁO
        ev = create_story_event(
            conn,
            book_id,
            {
                "story_day": 2,
                "day_certainty": "exact",
                "content": "Cả nhóm ngồi quanh chiếc bàn đá xanh ngoài sân gạch.",
                "character_ids": [int(lan["id"])],
            },
        )
        conn.execute(
            "INSERT INTO state_row (book_id, subject_character_id, attr_key, value, from_story_event_id, created_at) "
            "VALUES (?, ?, 'item', 'đèn bão cũ', ?, '2026-12-16T00:00:00Z')",
            (book_id, int(lan["id"]), int(ev["id"])),
        )
        conn.commit()

        ch4 = create_chapter(conn, book_id, "Chương 4", number=4)
        ch4_id = int(ch4["id"])
        update_chapter_context(conn, ch4_id, {"location": "Ga Hàng Cỏ"})

        outline_obj = {
            "chapter_goal": "Mở ngăn kéo khóa đồng.",
            "scenes": [{"scene_index": 1, "location": "Ga Hàng Cỏ", "purpose": "Kiểm ngăn kéo khóa đồng"}],
        }
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, brief_text, approved_at, created_at) "
            "VALUES (?, ?, NULL, NULL, '2026-12-16T00:00:00Z', '2026-12-16T00:00:00Z')",
            (ch4_id, json.dumps(outline_obj, ensure_ascii=False)),
        )
        conn.commit()

        # 1) Cụm chỉ có trong dàn ý ("ngăn kéo khóa đồng"): KHÔNG vào Đã dùng nhiều, NHƯNG NHIP-005 báo
        overused = [it["phrase"] for it in get_overused_items(conn, ch4_id)]
        assert not any("ngăn kéo khóa đồng" in p for p in overused)

        def _nhip_texts(text: str) -> list[str]:
            terms = collect_book_story_name_terms(conn, book_id)
            sp = get_setting_profile(conn, book_id)
            ctx = get_chapter_context(conn, ch4_id)
            rep = check_text(
                text,
                setting_profile=sp,
                story_layer=str(ctx.get("story_layer") or "main"),
                story_terms=terms,
            )
            return [
                f.advice + " " + text[f.start_offset or 0 : f.end_offset or 0]
                for f in rep.findings
                if f.error_code == "NHIP-005"
            ]

        outline_repeat_text = (
            "Cô mở cái ngăn kéo khóa đồng lấy chìa khóa. "
            "Lát sau cô lại kéo cái ngăn kéo khóa đồng ra lần nữa. "
            "Cuối giờ cô đóng chặt cái ngăn kéo khóa đồng lại."
        )
        assert any("ngăn kéo khóa đồng" in t.lower() for t in _nhip_texts(outline_repeat_text))

        # 2) Năm nguồn tên: mỗi nguồn lặp 3 lần -> NHIP-005 KHÔNG báo
        name_cases = [
            "Trần Minh Quân mở cửa. Trần Minh Quân bước vào. Trần Minh Quân ngồi xuống ghế.",
            "Cậu Ba Xóm Chùa cười nhạt. Cậu Ba Xóm Chùa gọi trà. Cậu Ba Xóm Chùa nhìn ra ngõ.",
            "Họ tới Xưởng Dệt Kim Cũ từ sớm. Trong Xưởng Dệt Kim Cũ máy im lìm. Ngoài Xưởng Dệt Kim Cũ gió thổi mạnh.",
            "Chiều xuống trên Bến Đò Sông Đáy. Khách chờ ở Bến Đò Sông Đáy rất đông. Gió từ Bến Đò Sông Đáy thổi vào lạnh buốt.",
            "Đoàn tàu rời Ga Hàng Cỏ lúc rạng đông. Trước cổng Ga Hàng Cỏ đèn vẫn sáng. Người khuân vác ở Ga Hàng Cỏ vội vã.",
        ]
        for sample in name_cases:
            assert _nhip_texts(sample) == [], f"Lẽ ra phải miễn tên gọi cho: {sample}"

        # 3) Cụm chỉ có trong biên niên hay tình trạng -> NHIP-005 BÁO
        ledger_event_text = (
            "Họ ngồi bên cái bàn đá xanh rêu chờ tin. "
            "Cốc trà trên cái bàn đá xanh rêu nguội ngắt. "
            "Ánh nắng chiếu xuống cái bàn đá xanh rêu chói mắt."
        )
        assert any("bàn đá xanh" in t.lower() for t in _nhip_texts(ledger_event_text))

        ledger_state_text = (
            "Anh cầm cây đèn bão cũ kỹ đi ra hiên. "
            "Ánh sáng từ cây đèn bão cũ kỹ hắt lên vách. "
            "Anh treo cây đèn bão cũ kỹ lên móc sắt."
        )
        assert any("đèn bão cũ" in t.lower() for t in _nhip_texts(ledger_state_text))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ca 5 (Việc 4): Bản nháp dừng giữa câu
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("empty_reason", ["", None])
def test_ca05_draft_incomplete_ending_empty_reason_continues_once_and_joins(
    tmp_path: Path, empty_reason: str | None
) -> None:
    env = _seed_book_and_two_chapters(tmp_path, f"v4_empty_{repr(empty_reason)}.db")
    conn = env["conn"]
    try:
        ch2_id = int(env["chapter_two"]["id"])
        outline = _make_draft_outline(f"C-{env['char_lan']['id']}", f"C-{env['char_khoa']['id']}", f"T-{env['thread_main']['id']}")
        part_one = "Sáng hôm ấy Lan mở cửa bước ra hiên và quay sang nhìn"
        part_two = " Khoa đang đứng dưới gốc cây bàng ngoài cổng."
        transport, recorded = _make_queued_sse_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": part_one, "finish_reason": empty_reason},
                {"content": part_two, "finish_reason": "stop"},
            ]
        )
        res = _approve_with_transport(conn, ch2_id, outline, transport)
        # Sau draft qua được (chỉ dừng ở summarize do mock hết câu trả lời hoặc lỗi JSON summarize)
        assert res["failed_status"] == "summarizing"
        assert len(recorded) == 4  # outline + draft1 + draft_continue + summarize
        cont_msg = recorded[2]["messages"][1]["content"]
        assert part_one in cont_msg
        assert _DRAFT_CONTINUE_PROMPT in cont_msg
        saved = conn.execute(
            "SELECT content FROM chapter_version WHERE id = ?",
            (int(res["draft_chapter_version_id"]),),
        ).fetchone()
        assert saved is not None
        assert saved["content"] == part_one + part_two
    finally:
        conn.close()


def test_ca05_draft_incomplete_ending_still_cut_stops_before_refine(tmp_path: Path) -> None:
    env = _seed_book_and_two_chapters(tmp_path, "v4_still_cut.db")
    conn = env["conn"]
    try:
        ch2_id = int(env["chapter_two"]["id"])
        update_preset(conn, int(env["book_id"]), {"brief_enabled": False, "auto_refine": True})
        outline = _make_draft_outline(f"C-{env['char_lan']['id']}", f"C-{env['char_khoa']['id']}", f"T-{env['thread_main']['id']}")
        part_one = "Sáng hôm ấy Lan mở cửa bước ra hiên và quay sang nhìn"
        part_two = " Khoa đang đứng im lặng chờ trước cổng nhà"

        roles_called: list[str] = []
        responses = [
            {"content": json.dumps(outline, ensure_ascii=False)},
            {"content": part_one, "finish_reason": ""},
            {"content": part_two, "finish_reason": "stop"},
        ]

        def _handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.read().decode("utf-8"))
            sys_prompt = str((body.get("messages") or [{}])[0].get("content") or "")
            if "lập dàn ý" in sys_prompt:
                roles_called.append("outline")
            elif "viết tiểu thuyết" in sys_prompt:
                roles_called.append("draft")
            elif "nhận một chương truyện" in sys_prompt:
                roles_called.append("refine")
            spec = responses.pop(0)
            if body.get("stream"):
                payload = json.dumps(
                    {
                        "choices": [{"delta": {"content": spec["content"]}, "finish_reason": spec.get("finish_reason", "stop")}],
                        "usage": {"prompt_tokens": 20, "completion_tokens": 10},
                    },
                    ensure_ascii=False,
                )
                return httpx.Response(200, content=f"data: {payload}\n\ndata: [DONE]\n\n".encode("utf-8"))
            return httpx.Response(
                200,
                json={"choices": [{"message": {"role": "assistant", "content": spec["content"]}, "finish_reason": "stop"}]},
            )

        dummy_t, _ = _make_queued_sse_transport([{"content": "{}"}])
        run = create_writing_run(conn, ch2_id, "Thử cụt", config=_DRAFT_AI_CONFIG, transport=dummy_t)
        conn.execute("UPDATE writing_run SET status = 'awaiting_outline_approval' WHERE id = ?", (int(run["id"]),))
        conn.commit()
        responses.pop(0)  # bỏ outline đã giả lập
        done = approve_outline(conn, int(run["id"]), outline=outline, config=_DRAFT_AI_CONFIG, transport=httpx.MockTransport(_handler))

        assert roles_called == ["draft", "draft"]  # Không gọi refine
        assert done["status"] == "error"
        assert done["failed_status"] == "drafting"
        assert done["error"] == _DRAFT_INCOMPLETE_ENDING_MESSAGE
        assert done["draft_chapter_version_id"] is not None
        draft_steps = conn.execute(
            "SELECT gate_results_json FROM writing_step WHERE writing_run_id = ? AND role = 'draft' ORDER BY id DESC LIMIT 1",
            (int(run["id"]),),
        ).fetchone()
        gates = json.loads(draft_steps["gate_results_json"])
        assert gates[0]["length_flag"] == "truncated"
    finally:
        conn.close()


def test_ca05_draft_stop_incomplete_and_complete_empty_and_strange_reason(tmp_path: Path) -> None:
    # (c) finish_reason = 'stop' mà dừng giữa câu -> KHÔNG viết tiếp, dừng trước refine với câu chốt
    env_c = _seed_book_and_two_chapters(tmp_path, "v4_stop_cut.db")
    conn = env_c["conn"]
    try:
        ch2_id = int(env_c["chapter_two"]["id"])
        outline = _make_draft_outline(f"C-{env_c['char_lan']['id']}", f"C-{env_c['char_khoa']['id']}", f"T-{env_c['thread_main']['id']}")
        t_c, rec_c = _make_queued_sse_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": "Lan bước ra sân rồi quay lại nhìn", "finish_reason": "stop"},
            ]
        )
        res_c = _approve_with_transport(conn, ch2_id, outline, t_c)
        assert len(rec_c) == 2  # outline + 1 draft (không viết tiếp)
        assert res_c["status"] == "error"
        assert res_c["failed_status"] == "drafting"
        assert res_c["error"] == _DRAFT_INCOMPLETE_ENDING_MESSAGE
        assert res_c["draft_chapter_version_id"] is not None
    finally:
        conn.close()

    # (d) Trọn câu mà finish_reason rỗng -> KHÔNG viết tiếp, đi tiếp
    env_d = _seed_book_and_two_chapters(tmp_path, "v4_ok_empty.db")
    conn = env_d["conn"]
    try:
        ch2_id = int(env_d["chapter_two"]["id"])
        outline = _make_draft_outline(f"C-{env_d['char_lan']['id']}", f"C-{env_d['char_khoa']['id']}", f"T-{env_d['thread_main']['id']}")
        t_d, rec_d = _make_queued_sse_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": "Lan bước ra sân rồi khép cổng lại.", "finish_reason": ""},
            ]
        )
        res_d = _approve_with_transport(conn, ch2_id, outline, t_d)
        assert len(rec_d) == 3  # outline + 1 draft + summarize (không viết tiếp)
        assert res_d["failed_status"] == "summarizing"
    finally:
        conn.close()

    # (e) Giá trị lạ ("content_filter") mà dừng giữa câu -> gọi viết tiếp 1 lần
    env_e = _seed_book_and_two_chapters(tmp_path, "v4_strange.db")
    conn = env_e["conn"]
    try:
        ch2_id = int(env_e["chapter_two"]["id"])
        outline = _make_draft_outline(f"C-{env_e['char_lan']['id']}", f"C-{env_e['char_khoa']['id']}", f"T-{env_e['thread_main']['id']}")
        t_e, rec_e = _make_queued_sse_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": "Khoa mở cánh cửa gỗ và nhìn thấy", "finish_reason": "content_filter"},
                {"content": " bức thư cũ nằm trên bàn.", "finish_reason": "stop"},
            ]
        )
        res_e = _approve_with_transport(conn, ch2_id, outline, t_e)
        assert len(rec_e) == 4  # outline + draft1 + draft_continue + summarize
        assert res_e["failed_status"] == "summarizing"
    finally:
        conn.close()


def test_ca05_incomplete_ending_matches_hong005_rule_cases() -> None:
    broken_toml = _REPO_ROOT / "app" / "style_check" / "rules" / "broken.toml"
    data = tomllib.loads(broken_toml.read_text(encoding="utf-8"))
    hong005 = next(r for r in data["rule"] if r["id"] == "HONG_005")
    samples = [
        *hong005["positive_cases"],
        *hong005["negative_cases"],
        "Lan bước ra hiên và dừng lại\n\n***",
        "Lan bước ra hiên rồi khép cửa.\n\n***",
    ]
    for sample in samples:
        rep = check_text(sample)
        hong_hit = any(f.rule_id == "HONG_005" for f in rep.findings)
        assert has_incomplete_story_ending(sample) is hong_hit, f"Lệch phép với HONG_005 ở: {sample!r}"


# ---------------------------------------------------------------------------
# Ca 6 (Việc 5): Hai lọt lưới (5a sổ gọi AI + 5b âm tiết Việt không dấu)
# ---------------------------------------------------------------------------


def test_ca06_5a_monkeypatch_undo_does_not_leak_real_log_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    real_repo_logs = (_REPO_ROOT / "data" / "logs").resolve()
    monkeypatch.undo()
    resolved_dir = app.ai_gateway.call_log._default_log_dir().resolve()
    assert resolved_dir != real_repo_logs


# ---------------------------------------------------------------------------
# Ca 7 & Ca 8 (Việc 6): Bỏ cờ maybe_stale, câu báo chương giữa & nâng cấp 49 -> 50
# ---------------------------------------------------------------------------


def test_ca07_middle_chapter_ledger_notice_api_and_static_js(tmp_path: Path) -> None:
    db_path = tmp_path / "v6_notice.db"
    cfg_path = tmp_path / "cfg.toml"
    save_config(_TEST_AI_CONFIG, cfg_path)
    app_inst = create_app(db_path, config_path=cfg_path)
    client = TestClient(app_inst)
    try:
        assert client.post("/api/auth/setup", json={"password": "MatKhauTest!123"}).status_code == 204
        book = client.post("/api/books", json={"title": "Truyện câu báo"}).json()
        book_id = int(book["id"])
        ch1 = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 1"}).json()
        ch2 = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 2"}).json()

        # Chương 1 lưu bản đầu khi chương 2 chưa có chữ -> chưa phải chương giữa
        r1 = client.post(
            f"/api/chapters/{ch1['id']}/chapter_versions",
            json={"content": "Bản đầu chương một."},
        )
        assert r1.status_code == 201
        v1_id = int(r1.json()["id"])
        assert r1.json()["ledger_notice"] == ""

        # Chương 2 có chữ -> chương 2 là mới nhất (không báo), chương 1 thành chương giữa (có báo)
        r2 = client.post(
            f"/api/chapters/{ch2['id']}/chapter_versions",
            json={"content": "Bản đầu chương hai."},
        )
        assert r2.status_code == 201
        v2_id = int(r2.json()["id"])
        assert r2.json()["ledger_notice"] == ""

        r1_mid = client.post(
            f"/api/chapters/{ch1['id']}/chapter_versions",
            json={"content": "Bản sửa tay chương một."},
        )
        assert r1_mid.status_code == 201
        assert r1_mid.json()["ledger_notice"] == MIDDLE_CHAPTER_NO_LEDGER_UPDATE_NOTICE

        r1_res = client.post(
            f"/api/chapters/{ch1['id']}/chapter_versions/{v1_id}/restore"
        )
        assert r1_res.status_code == 201
        assert r1_res.json()["ledger_notice"] == MIDDLE_CHAPTER_NO_LEDGER_UPDATE_NOTICE

        # Chương mới nhất khôi phục -> không có câu báo
        r2_res = client.post(
            f"/api/chapters/{ch2['id']}/chapter_versions/{v2_id}/restore"
        )
        assert r2_res.status_code == 201
        assert r2_res.json()["ledger_notice"] == ""
    finally:
        client.close()

    editor_js = (_REPO_ROOT / "web" / "js" / "editor.js").read_text(encoding="utf-8")
    assert "w_ver_restored" in editor_js
    assert "w_middle_notice" in editor_js
    assert "w_saved_middle" in editor_js
    assert "restoredVer.ledger_notice" in editor_js
    assert "if (savedVer.ledger_notice) {" in editor_js
    assert "showToast(savedVer.ledger_notice);" in editor_js


def test_ca08_upgrade_49_to_50_drops_maybe_stale_preserves_rows_and_fk(tmp_path: Path) -> None:
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    migs_049 = tmp_path / "migs_049"
    migs_049.mkdir()
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 49:
            (migs_049 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v049.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_049) == 49

    raw.execute(
        "INSERT INTO book (id, title, created_at, updated_at) "
        "VALUES (1, 'Sách 049', '2026-12-16T00:00:00Z', '2026-12-16T00:00:00Z')"
    )
    raw.execute("INSERT INTO character (id, book_id, name, tier, core_json) VALUES (10, 1, 'Lan', 'main', '{}')")
    raw.execute("INSERT INTO chapter (id, book_id, number, title) VALUES (1, 1, 1, 'Chương 1')")
    raw.execute(
        "INSERT INTO chapter (id, book_id, number, title, maybe_stale_from_chapter_id) "
        "VALUES (2, 1, 2, 'Chương 2', 1)"
    )
    raw.execute(
        "INSERT INTO chapter_version (id, chapter_id, content, sha256, source, created_at) "
        "VALUES (1, 1, 'Lan mở cửa.', 'abc', 'manual', '2026-12-16T00:00:00Z')"
    )
    raw.execute(
        "INSERT INTO chapter_version (id, chapter_id, content, sha256, source, created_at) "
        "VALUES (2, 2, 'Lan bước ra ngõ.', 'def', 'manual', '2026-12-16T00:00:00Z')"
    )
    raw.execute("UPDATE chapter SET current_chapter_version_id = 1, summarized_chapter_version_id = 1 WHERE id = 1")
    raw.execute("UPDATE chapter SET current_chapter_version_id = 2 WHERE id = 2")
    raw.commit()

    all_tables = [
        str(r[0])
        for r in raw.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "AND name NOT LIKE '%_fts%' ORDER BY name"
        ).fetchall()
    ]
    counts_before = {
        tbl: int(raw.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
        for tbl in all_tables
    }
    raw.close()

    conn = open_database(db_path)
    try:
        assert int(conn.execute("PRAGMA user_version").fetchone()[0]) == 56
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(chapter)").fetchall()}
        assert "maybe_stale_from_chapter_id" not in cols
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert [tuple(r) for r in conn.execute("PRAGMA integrity_check").fetchall()] == [("ok",)]
        counts_after = {
            tbl: int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            for tbl in all_tables
        }
        assert counts_after == counts_before
        ch2_loaded = get_chapter(conn, 2)
        assert ch2_loaded is not None
        assert "maybe_stale_from_chapter_id" not in ch2_loaded
        assert ch2_loaded["title"] == "Chương 2"
        assert len(list_chapter_versions(conn, 2)) == 1
    finally:
        conn.close()
