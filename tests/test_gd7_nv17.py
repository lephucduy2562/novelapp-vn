"""Bộ kiểm thử cho GD7-NV17: 6 điểm sửa sau ba chương thật của Điểm dừng 7."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

import httpx
import pytest

from app.context_pack import build_context_pack
from app.context_pack.candidates import _resolve_scene_days
from app.pipeline import (
    build_brief_prompt,
    build_draft_prompt,
    build_fallback_brief,
    build_summarize_prompt,
    check_outline,
    create_writing_run,
    list_writing_steps,
    render_brief_text,
    render_outline_text,
)
from app.pipeline.outline import check_outline_warnings
from app.preset import get_effective_preset
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    add_weekdays_to_dates,
    close_plot_unit,
    create_character,
    create_character_goal,
    create_plot_unit,
    create_state_row,
    set_chapter_plot_unit,
    strip_entity_ids,
    update_setting_profile,
)
from tests.beats_helpers import make_beat
from tests.test_public_names import _scan_repo_public_names

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 10,
        "stream_gap_timeout_s": 5,
        "retry_count": 0,
    },
    "defaults": {
        "chat_model": "m-chinh",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "mock",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-only",
        }
    ],
    "model": [
        {"name": "m-chinh", "provider": "mock", "max_output_tokens": 4096},
    ],
}


def _make_queued_transport(responses: list[dict[str, Any]]):
    recorded: list[dict[str, Any]] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise AssertionError("Hết câu trả lời trong hàng đợi MockTransport.")
        spec = queue.pop(0)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": spec["content"]},
                        "finish_reason": spec.get("finish_reason", "stop"),
                    }
                ],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10},
            },
        )

    return httpx.MockTransport(handler), recorded


def _seed_summarized_chapter(
    conn: sqlite3.Connection,
    book_id: int,
    chapter_id: int,
    *,
    content: str,
    story_day_start: int,
    story_day_end: int,
    pov_cid: int,
    present_cids: list[int],
    location: str,
    hanging: str,
) -> int:
    ver = save_chapter_content(conn, chapter_id, content)
    ver_id = int(ver["id"])
    present_json = json.dumps(
        [{"character_id": cid, "mode": "active"} for cid in present_cids],
        ensure_ascii=False,
    )
    conn.execute(
        "INSERT INTO scene ("
        "chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
        "is_flashback, time_of_day, location, pov_character_id, present_json, summary, hanging, created_at"
        ") VALUES (?, ?, 1, ?, 'exact', 0, 'morning', ?, ?, ?, 'Tóm tắt cảnh.', ?, '2026-12-01T08:00:00Z')",
        (chapter_id, ver_id, story_day_end, location, pov_cid, present_json, hanging),
    )
    conn.execute(
        "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
        (ver_id, chapter_id),
    )
    update_chapter_story_days(conn, chapter_id, story_day_start, story_day_end)
    conn.commit()
    return ver_id


def _make_simple_outline(
    pov_ref: str,
    present_refs: list[str],
    *,
    gap_days: int = 2,
    location: str = "Sân nhà",
    because_val: Any = "Vì hẹn trước.",
    beat_kind: str = "plot",
    beat_mode: str = "open",
) -> dict[str, Any]:
    beat_one = make_beat(
        "Mở đầu cuộc gặp.",
        kind=beat_kind,
        mode=beat_mode,
        actors=present_refs,
        because=because_val,
    )
    beat_two = make_beat(
        "Trao đổi việc nhà.",
        kind="life",
        mode="open",
        actors=present_refs,
        because="Muốn hỏi thăm nhau.",
    )
    return {
        "chapter_goal": "Nối mạch chương mới.",
        "time_plan": {"gap_days": gap_days, "certainty": "exact", "note": ""},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": location,
                "pov": pov_ref,
                "present": present_refs,
                "purpose": "Tiếp tục câu chuyện.",
                "beats": [beat_one, beat_two],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Hiên sau",
                "pov": pov_ref,
                "present": present_refs,
                "purpose": "Khép buổi chiều.",
                "beats": [
                    make_beat("Thu dọn đồ đạc.", kind="life", mode="open", actors=present_refs),
                    make_beat("Khép ngày.", kind="character", mode="open", actors=present_refs),
                ],
            },
        ],
        "ends_on": {"kind": "hình ảnh", "text": "Nắng tắt sau rặng tre."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _insert_approved_plan(
    conn: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
) -> None:
    conn.execute(
        "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
        "VALUES (?, ?, '2026-12-01T08:00:00Z', '2026-12-01T08:00:00Z')",
        (chapter_id, json.dumps(outline, ensure_ascii=False)),
    )
    conn.commit()


# --- 5.1: Chương trước = chương gần nhất phía trước có nội dung ---


def test_5_1_skip_empty_chapter_across_all_call_sites(tmp_path: Path) -> None:
    """5.1 dương: chương 3 rỗng (hoặc chỉ có khoảng trắng) thì chương 4 lấy chương 2 ở cả 7 chỗ."""
    conn = open_database(tmp_path / "p51.db")
    try:
        book_id = int(create_book(conn, "Sách 5.1")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        lan_id = int(lan["id"])
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": lan_id}
        )

        ch1 = create_chapter(conn, book_id, "Chương một", number=1)
        _seed_summarized_chapter(
            conn,
            book_id,
            int(ch1["id"]),
            content="Nội dung chương một rất cũ.",
            story_day_start=1,
            story_day_end=2,
            pov_cid=lan_id,
            present_cids=[lan_id],
            location="Bến đò",
            hanging="Chờ thuyền.",
        )

        ch2 = create_chapter(conn, book_id, "Chương hai", number=2)
        _seed_summarized_chapter(
            conn,
            book_id,
            int(ch2["id"]),
            content="Nội dung chương hai là bản gần nhất có chữ.",
            story_day_start=5,
            story_day_end=7,
            pov_cid=lan_id,
            present_cids=[lan_id],
            location="Quán trà",
            hanging="Cầm lá thư chưa mở.",
        )

        ch3 = create_chapter(conn, book_id, "Chương ba rỗng", number=3)
        ch4 = create_chapter(conn, book_id, "Chương bốn", number=4)
        save_chapter_content(conn, int(ch4["id"]), "Chữ nháp chương bốn.")

        outline_ch4 = _make_simple_outline(f"C-{lan_id}", [f"C-{lan_id}"], gap_days=3)
        _insert_approved_plan(conn, int(ch4["id"]), outline_ch4)
        preset = get_effective_preset(conn, book_id)

        def _assert_uses_ch2() -> None:
            draft_prompt = build_draft_prompt(conn, int(ch4["id"]), outline_ch4, preset)
            assert "CHƯƠNG TRƯỚC\nNội dung chương hai là bản gần nhất có chữ." in draft_prompt
            assert "Nội dung chương một rất cũ." not in draft_prompt

            brief_prompt = build_brief_prompt(conn, int(ch4["id"]), preset)
            assert "## CHƯƠNG TRƯỚC\nCẢNH 1\nNội dung chương hai là bản gần nhất có chữ." in brief_prompt

            days = _resolve_scene_days(conn, book_id, 4, outline_ch4)
            assert days[0] == (False, 10)  # ngày cuối ch2 (7) + gap_days (3)

            outline_pack = build_context_pack(conn, int(ch4["id"]), "outline")
            assert "- Chương trước kết thúc ở: ngày 7" in outline_pack["text"]
            assert "- Nơi cuối chương trước: Quán trà" in outline_pack["text"]
            assert "- Việc đang dở: Cầm lá thư chưa mở." in outline_pack["text"]

            draft_pack = build_context_pack(
                conn,
                int(ch4["id"]),
                "draft",
                outline={"text": "Dàn ý", "speaking_pairs": []},
            )
            assert "## Đoạn cuối chương 2\nNội dung chương hai là bản gần nhất có chữ." in draft_pack["text"]

            fb_brief = build_fallback_brief(conn, int(ch4["id"]), outline_ch4)
            assert fb_brief["frame"]["continues_from"] == "Cầm lá thư chưa mở."

            sum_prompt = build_summarize_prompt(conn, int(ch4["id"]), preset)
            assert "- Ngày truyện: ngày 7" in sum_prompt
            assert "- Nơi: Quán trà" in sum_prompt
            assert "- Việc đang dở: Cầm lá thư chưa mở." in sum_prompt

        # Ca 1: chương 3 chưa có current_chapter_version_id
        _assert_uses_ch2()

        # Ca 2: chương 3 có bản nhưng content chỉ có khoảng trắng -> vẫn coi như rỗng
        save_chapter_content(conn, int(ch3["id"]), "   \n\t  ")
        _assert_uses_ch2()
    finally:
        conn.close()


def test_5_1_negative_nonempty_ch3_and_unsummarized_ch2_no_backtrack(tmp_path: Path) -> None:
    """5.1 âm: chương 3 có nội dung thì dùng chương 3; chương 2 có chữ nhưng chưa ghi biên niên thì bỏ khối, không lùi về chương 1."""
    conn = open_database(tmp_path / "p51_neg.db")
    try:
        book_id = int(create_book(conn, "Sách 5.1 âm")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        lan_id = int(lan["id"])
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": lan_id}
        )

        ch1 = create_chapter(conn, book_id, "Chương một", number=1)
        _seed_summarized_chapter(
            conn,
            book_id,
            int(ch1["id"]),
            content="Nội dung chương một.",
            story_day_start=1,
            story_day_end=2,
            pov_cid=lan_id,
            present_cids=[lan_id],
            location="Nhà",
            hanging="Ngủ.",
        )

        # Chương 2 có chữ nhưng CHƯA ghi biên niên
        ch2 = create_chapter(conn, book_id, "Chương hai chưa biên niên", number=2)
        save_chapter_content(conn, int(ch2["id"]), "Nội dung chương hai chưa lưu biên niên.")

        ch3 = create_chapter(conn, book_id, "Chương ba rỗng", number=3)
        ch4 = create_chapter(conn, book_id, "Chương bốn", number=4)

        outline_ch4 = _make_simple_outline(f"C-{lan_id}", [f"C-{lan_id}"], gap_days=2)
        _insert_approved_plan(conn, int(ch4["id"]), outline_ch4)
        preset = get_effective_preset(conn, book_id)

        # Chương 3 rỗng -> tìm được chương 2; chương 2 chưa ghi biên niên -> bỏ khối CHƯƠNG TRƯỚC, không lùi về chương 1
        draft_prompt_no_block = build_draft_prompt(conn, int(ch4["id"]), outline_ch4, preset)
        assert "CHƯƠNG TRƯỚC\n" not in draft_prompt_no_block
        assert "Nội dung chương một." not in draft_prompt_no_block

        # Nếu chương 3 có nội dung và đã ghi biên niên -> dùng chương 3 như cũ
        _seed_summarized_chapter(
            conn,
            book_id,
            int(ch3["id"]),
            content="Nội dung chương ba đầy đủ.",
            story_day_start=8,
            story_day_end=9,
            pov_cid=lan_id,
            present_cids=[lan_id],
            location="Chợ",
            hanging="Mua gạo.",
        )
        draft_prompt_ch3 = build_draft_prompt(conn, int(ch4["id"]), outline_ch4, preset)
        assert "CHƯƠNG TRƯỚC\nNội dung chương ba đầy đủ." in draft_prompt_ch3
        assert _resolve_scene_days(conn, book_id, 4, outline_ch4)[0] == (False, 11)
    finally:
        conn.close()


# --- 5.2: Dọn dấu câu vụn sau khi bỏ mã id ---


@pytest.mark.parametrize(
    ("raw_input", "expected"),
    [
        ("gõ bàn (15/10, E-32), mượn ô", "gõ bàn (15/10), mượn ô"),
        ("dặn đi chậm (28/10, E-67, E-68), và", "dặn đi chậm (28/10), và"),
        ("ở hiệu sách (E-7, E-29) và", "ở hiệu sách và"),
        ("rời đi khi trời còn tối (E-150 đến E-153).", "rời đi khi trời còn tối."),
        ("cả bốn người (E-15, E-19, E-21, E-27).", "cả bốn người."),
        ("(nhịp gõ bàn, các dấu hiệu E-32, E-67, E-70)", "(nhịp gõ bàn, các dấu hiệu)"),
        ("(Lan giữ hẹn G-5)", "(Lan giữ hẹn)"),
    ],
)
def test_5_2_strip_entity_ids_punctuation_examples(raw_input: str, expected: str) -> None:
    """5.2 dương: đủ bảy ví dụ ở bảng 5.2."""
    assert strip_entity_ids(raw_input, {1: "Lan"}) == expected


def test_5_2_negative_no_removed_ids_unchanged() -> None:
    """5.2 âm: chuỗi không có mã đi ra như cũ; '(15/10)' và '(,)' không có mã được giữ nguyên."""
    assert strip_entity_ids("(15/10)", {1: "Lan"}) == "(15/10)"
    assert strip_entity_ids("chữ thường (,) giữ nguyên", {1: "Lan"}) == "chữ thường (,) giữ nguyên"
    assert strip_entity_ids("C-1 gặp lại (15/10)", {1: "Lan"}) == "Lan gặp lại (15/10)"


@pytest.mark.parametrize(
    ("raw_input", "expected"),
    [
        ("trời lạnh (-5 độ) hôm E-3", "trời lạnh (-5 độ) hôm"),
        ("Biết: E-3, E-5.", "Biết:."),
        ("(-5 độ) và (Lan –) gặp E-3", "(-5 độ) và (Lan –) gặp"),
        ("Gặp E-1, E-2 và E-3 ở chợ.", "Gặp ở chợ."),
        ("E-1, E-2 ở chợ.", "ở chợ."),
        ("E-1, ở chợ.", "ở chợ."),
        ("Ở chợ; E-1, E-2.", "Ở chợ."),
        ("Ở chợ, E-1, E-2", "Ở chợ"),
        ("Chuyện A, E-1, E-2, chuyện B.", "Chuyện A, chuyện B."),
        ("Chữ thật (,) gặp E-3.", "Chữ thật (,) gặp."),
        ("Tôi muốn đến (E-150 đến E-153).", "Tôi muốn đến."),
    ],
)
def test_5_2_local_cleanup_preserves_real_text_and_outside_parens(
    raw_input: str, expected: str
) -> None:
    """5.2 sửa lần 1: không dọn tràn ra chữ thật và dọn cả cụm mã đứng ngoài ngoặc."""
    assert strip_entity_ids(raw_input, {1: "Lan"}) == expected


# --- 5.3: Sách dương lịch — ngày kèm thứ ---


def test_5_3_add_weekdays_to_dates_positive_and_negative() -> None:
    """5.3 dương & âm trên hàm add_weekdays_to_dates."""
    # Ngày 1 = 2026-10-01 (thứ Năm) -> ngày 31 = 2026-10-31 (thứ Bảy)
    solar_profile = {"calendar_kind": "solar", "calendar_start_date": "2026-10-01"}
    ref_day = 31

    assert add_weekdays_to_dates("Trưa 25/10", ref_day, solar_profile) == "Trưa Chủ nhật 25/10"
    assert add_weekdays_to_dates("ngày 9/10", ref_day, solar_profile) == "thứ Sáu ngày 9/10"
    assert add_weekdays_to_dates("thứ Bảy 25/10", ref_day, solar_profile) == "Chủ nhật 25/10"
    assert add_weekdays_to_dates("thứ Bảy (31/10/2026)", ref_day, solar_profile) == "thứ Bảy (31/10/2026)"
    assert add_weekdays_to_dates("(thứ Sáu, 30/10)", ref_day, solar_profile) == "(thứ Sáu, 30/10)"
    assert (
        add_weekdays_to_dates("(8/10, 15/10, 28/10)", ref_day, solar_profile)
        == "(thứ Năm 8/10, thứ Năm 15/10, thứ Tư 28/10)"
    )

    # Tham chiếu cuối tháng Mười Hai (28/12/2026 = ngày 89) -> 3/1 lấy năm sau (2027-01-03 = Chủ nhật)
    assert add_weekdays_to_dates("ngày 3/1", 89, solar_profile) == "Chủ nhật ngày 3/1"

    # Ca âm: không phải ngày và sách không dương lịch không đổi
    for unchanged in ("10/2023", "1/2 cốc", "tỉ số 3/5", "31/2"):
        assert add_weekdays_to_dates(unchanged, ref_day, solar_profile) == unchanged
    none_profile = {"calendar_kind": "none"}
    assert add_weekdays_to_dates("Trưa 25/10", ref_day, none_profile) == "Trưa 25/10"

    # Sách có năm tự đặt chỉ xử lý ngày không năm
    custom_profile = {
        "calendar_kind": "solar",
        "calendar_start_date": "2026-10-01",
        "custom_year_start": 5,
        "custom_year_template": "năm Nguyên Phong thứ {n}",
    }
    assert (
        add_weekdays_to_dates("hôm 18/10 và 31/10/2026", ref_day, custom_profile)
        == "hôm Chủ nhật 18/10 và 31/10/2026"
    )


def test_5_3_render_brief_text_and_draft_outline_weekdays(tmp_path: Path) -> None:
    """5.3 tích hợp: render_brief_text (background, không sửa mảng hồ sơ) và dàn ý gửi vai viết."""
    conn = open_database(tmp_path / "p53.db")
    try:
        book_id = int(create_book(conn, "Sách dương lịch")["id"])
        # Ngày 1 = 2026-10-01; ngày 31 = 2026-10-31 (thứ Bảy)
        update_setting_profile(
            conn,
            book_id,
            {
                "calendar_kind": "solar",
                "calendar_start_date": "2026-10-01",
                "narrative_pov": "third_limited",
            },
        )
        lan = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {
                    "identity": "Sinh nhật ngày 12/5 ở quê.",
                    "knowledge_voice": "Nói ngắn gọn.",
                    "inner_nature": "Kín đáo.",
                },
            },
        )
        lan_id = int(lan["id"])
        update_setting_profile(
            conn,
            book_id,
            {
                "calendar_kind": "solar",
                "calendar_start_date": "2026-10-01",
                "narrative_pov": "third_limited",
                "pov_character_id": lan_id,
            },
        )
        ch1 = create_chapter(conn, book_id, "Chương một", number=1)
        _seed_summarized_chapter(
            conn,
            book_id,
            int(ch1["id"]),
            content="Nội dung chương một.",
            story_day_start=30,
            story_day_end=30,
            pov_cid=lan_id,
            present_cids=[lan_id],
            location="Nhà",
            hanging="Nghỉ ngơi.",
        )
        ch2 = create_chapter(conn, book_id, "Chương hai", number=2)
        outline = _make_simple_outline(
            f"C-{lan_id}",
            [f"C-{lan_id}"],
            gap_days=1,
            location="Sân nhà hôm 18/10",
            because_val="Hẹn từ ngày 9/10.",
        )
        ai_brief = {
            "frame": {"now": "Sáng ngày 31/10", "continues_from": "Chuyện từ 25/10 chưa dứt"},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân nhà",
                    "pov": {"character": f"C-{lan_id}", "preoccupied_with": "chuyện 25/10"},
                    "background": "Việc xảy ra hôm 18/10.",
                    "people": [
                        {
                            "character": f"C-{lan_id}",
                            "presence": "main",
                            "now": "Vội từ sáng",
                            "wants": {"what": "hỏi lại", "from": "", "how": "", "stance": "việc riêng"},
                            "knows": "đã hẹn từ hôm 18/10",
                        }
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                },
                {
                    "scene_index": 2,
                    "setting": "Hiên sau",
                    "pov": {"character": f"C-{lan_id}", "preoccupied_with": ""},
                    "background": "",
                    "people": [{"character": f"C-{lan_id}", "presence": "main", "now": "Lắng"}],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                },
            ],
        }
        _insert_approved_plan(conn, int(ch2["id"]), outline)
        conn.execute(
            "UPDATE chapter_plan SET brief_json = ?, brief_text = ? WHERE chapter_id = ?",
            (
                json.dumps(ai_brief, ensure_ascii=False),
                render_brief_text(ai_brief, conn, int(ch2["id"]), outline),
                int(ch2["id"]),
            ),
        )
        conn.commit()

        rendered = render_brief_text(ai_brief, conn, int(ch2["id"]), outline)
        assert "Chuyện cũ cần nắm: Việc xảy ra hôm Chủ nhật 18/10." in rendered
        assert "Sinh nhật ngày 12/5 ở quê." in rendered
        assert "Sáu ngày 12/5" not in rendered

        preset = get_effective_preset(conn, book_id)
        draft_prompt = build_draft_prompt(conn, int(ch2["id"]), outline, preset)
        assert "hôm Chủ nhật 18/10" in draft_prompt
        assert "thứ Sáu ngày 9/10" in draft_prompt
    finally:
        conn.close()


# --- 5.4: Mốc ghi cho "Con người lúc này" và "Tình trạng hiện tại" ---


def test_5_4_milestones_for_now_text_and_current_state(tmp_path: Path) -> None:
    """5.4 dương: mốc Gộp hồi (bỏ qua chương rỗng cuối hồi), trạng thái, mục tiêu ở render_brief_text và build_brief_prompt."""
    conn = open_database(tmp_path / "p54.db")
    try:
        book_id = int(create_book(conn, "Sách 5.4")["id"])
        # Ngày 1 = 2026-10-15 (thứ Năm)
        # -> Ngày 17 = 2026-10-31 (thứ Bảy), Ngày 19 = 2026-11-02 (thứ Hai)
        update_setting_profile(
            conn,
            book_id,
            {"calendar_kind": "solar", "calendar_start_date": "2026-10-15"},
        )
        lan = create_character(
            conn,
            book_id,
            {"name": "Lan", "tier": "main", "core_json": {"identity": "Nhân vật chính."}},
        )
        lan_id = int(lan["id"])
        update_setting_profile(
            conn,
            book_id,
            {
                "calendar_kind": "solar",
                "calendar_start_date": "2026-10-15",
                "narrative_pov": "third_limited",
                "pov_character_id": lan_id,
            },
        )
        conn.execute(
            "UPDATE character SET now_text = ? WHERE id = ?",
            ("Lan đã bớt dè chừng.", lan_id),
        )

        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act1 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi 1"})
        act2 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi 2"})

        ch1 = create_chapter(conn, book_id, "Chương 17", number=17)
        set_chapter_plot_unit(conn, int(ch1["id"]), int(act1["id"]))
        _seed_summarized_chapter(
            conn,
            book_id,
            int(ch1["id"]),
            content="Nội dung chương 17.",
            story_day_start=17,
            story_day_end=17,
            pov_cid=lan_id,
            present_cids=[lan_id],
            location="Sân",
            hanging="",
        )

        ch2 = create_chapter(conn, book_id, "Chương 18", number=18)
        set_chapter_plot_unit(conn, int(ch2["id"]), int(act1["id"]))
        _seed_summarized_chapter(
            conn,
            book_id,
            int(ch2["id"]),
            content="Nội dung chương 18 cuối hồi có chữ.",
            story_day_start=18,
            story_day_end=19,
            pov_cid=lan_id,
            present_cids=[lan_id],
            location="Sân",
            hanging="",
        )

        # Chương rỗng ở cuối Hồi 1 -> phải bị bỏ qua khi tính mốc
        ch_empty = create_chapter(conn, book_id, "Chương 19 rỗng", number=19)
        set_chapter_plot_unit(conn, int(ch_empty["id"]), int(act1["id"]))

        close_plot_unit(conn, int(act1["id"]))
        conn.execute(
            "INSERT INTO consolidation ("
            "book_id, plot_unit_id, level, before_json, after_json, input_json, undone, created_at"
            ") VALUES (?, ?, 'act', '{}', ?, '{}', 0, '2026-12-01T08:00:00Z')",
            (
                book_id,
                int(act1["id"]),
                json.dumps({"character": {str(lan_id): "Lan đã bớt dè chừng."}}, ensure_ascii=False),
            ),
        )

        # Trạng thái ghi ở chương 17 (ngày 17 = thứ Bảy 31/10/2026) và một trạng thái thiếu ngày
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "mood",
                "value": "Nhẹ nhõm",
                "from_chapter_number": 17,
                "valid_from_day": 17,
            },
        )
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "role",
                "value": "Người giữ sổ",
                "from_chapter_number": 17,
            },
        )
        # Mục tiêu mở ở chương 17 (ngày đầu chương 17 = 17 = thứ Bảy 31/10/2026)
        create_character_goal(
            conn,
            lan_id,
            {"content": "Tìm bản gốc hợp đồng", "opened_chapter_number": 17},
        )

        ch20 = create_chapter(conn, book_id, "Chương 20", number=20)
        set_chapter_plot_unit(conn, int(ch20["id"]), int(act2["id"]))
        outline = _make_simple_outline(f"C-{lan_id}", [f"C-{lan_id}"], gap_days=1)
        _insert_approved_plan(conn, int(ch20["id"]), outline)
        conn.commit()

        preset = get_effective_preset(conn, book_id)
        brief_prompt = build_brief_prompt(conn, int(ch20["id"]), preset)
        assert "Con người lúc này (đúc kết sau chương 18, thứ Hai 2/11/2026): Lan đã bớt dè chừng." in brief_prompt
        assert "Nhẹ nhõm (ghi ở chương 17, thứ Bảy 31/10/2026)" in brief_prompt
        assert "Người giữ sổ (ghi ở chương 17)" in brief_prompt
        assert "Mục tiêu đang theo: Tìm bản gốc hợp đồng (ghi ở chương 17, thứ Bảy 31/10/2026)" in brief_prompt

        fb_brief = build_fallback_brief(conn, int(ch20["id"]), outline)
        rendered = render_brief_text(fb_brief, conn, int(ch20["id"]), outline)
        assert "Con người lúc này (đúc kết sau chương 18, thứ Hai 2/11/2026): Lan đã bớt dè chừng." in rendered
        assert "Nhẹ nhõm (ghi ở chương 17, thứ Bảy 31/10/2026)" in rendered
        assert "Người giữ sổ (ghi ở chương 17)" in rendered
    finally:
        conn.close()


def test_5_4_negative_undone_manual_now_and_non_solar_book(tmp_path: Path) -> None:
    """5.4 âm: now_text không qua Gộp hồi hoặc consolidation bị undone không có mốc; sách thường in 'ngày N'."""
    conn = open_database(tmp_path / "p54_neg.db")
    try:
        book_id = int(create_book(conn, "Sách 5.4 âm")["id"])
        update_setting_profile(conn, book_id, {"calendar_kind": "none"})
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "main"})
        lan_id = int(lan["id"])
        minh_id = int(minh["id"])
        update_setting_profile(
            conn,
            book_id,
            {"calendar_kind": "none", "narrative_pov": "third_limited", "pov_character_id": lan_id},
        )
        conn.execute(
            "UPDATE character SET now_text = ? WHERE id = ?",
            ("Lan tự ghi sẵn.", lan_id),
        )
        conn.execute(
            "UPDATE character SET now_text = ? WHERE id = ?",
            ("Minh từng gộp hồi nhưng bị hoàn tác.", minh_id),
        )

        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act1 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi 1"})
        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        set_chapter_plot_unit(conn, int(ch1["id"]), int(act1["id"]))
        _seed_summarized_chapter(
            conn,
            book_id,
            int(ch1["id"]),
            content="Nội dung chương 1.",
            story_day_start=4,
            story_day_end=5,
            pov_cid=lan_id,
            present_cids=[lan_id, minh_id],
            location="Bến",
            hanging="",
        )
        # Lần Gộp hồi đã hoàn tác (undone = 1) -> không được dùng làm mốc
        conn.execute(
            "INSERT INTO consolidation ("
            "book_id, plot_unit_id, level, before_json, after_json, input_json, undone, created_at"
            ") VALUES (?, ?, 'act', '{}', ?, '{}', 1, '2026-12-01T08:00:00Z')",
            (
                book_id,
                int(act1["id"]),
                json.dumps({"character": {str(minh_id): "Minh gộp cũ"}}, ensure_ascii=False),
            ),
        )

        # Hàng trạng thái có ngày nhưng thiếu from_chapter_number -> không mốc; có cả hai -> in 'ngày 5'
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "mood",
                "value": "Bình tĩnh",
                "valid_from_day": 5,
            },
        )
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "location",
                "value": "Ở bến",
                "from_chapter_number": 1,
                "valid_from_day": 5,
            },
        )

        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        outline = _make_simple_outline(f"C-{lan_id}", [f"C-{lan_id}", f"C-{minh_id}"], gap_days=1)
        _insert_approved_plan(conn, int(ch2["id"]), outline)
        conn.commit()

        preset = get_effective_preset(conn, book_id)
        brief_prompt = build_brief_prompt(conn, int(ch2["id"]), preset)
        assert "Con người lúc này: Lan tự ghi sẵn." in brief_prompt
        assert "Con người lúc này: Minh từng gộp hồi nhưng bị hoàn tác." in brief_prompt
        assert "đúc kết sau" not in brief_prompt
        assert "Tâm trạng: Bình tĩnh\n" in brief_prompt or "Bình tĩnh\n" in brief_prompt
        assert "Ở bến (ghi ở chương 1, ngày 5)" in brief_prompt
    finally:
        conn.close()


# --- 5.5: K5 không chặn because rỗng hoặc dạng danh sách ---


def test_5_5_because_null_and_list_accepted_and_normalized(tmp_path: Path) -> None:
    """5.5 dương: because: null ở nhịp life không gây K5, chỉ gọi AI 1 lần; list chuỗi được nối khi lưu và in."""
    conn = open_database(tmp_path / "p55.db")
    try:
        book_id = int(create_book(conn, "Sách 5.5")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        lan_id = int(lan["id"])
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": lan_id}
        )
        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)

        outline_payload = _make_simple_outline(
            f"C-{lan_id}",
            [f"C-{lan_id}"],
            beat_kind="life",
            because_val=None,
        )
        outline_payload["scenes"][0]["beats"][1]["because"] = ["Trời sắp mưa", "", "Cần về sớm"]

        transport, recorded = _make_queued_transport(
            [{"content": json.dumps(outline_payload, ensure_ascii=False)}]
        )
        run = create_writing_run(
            conn,
            int(ch1["id"]),
            direction="Viết nhịp nhẹ nhàng.",
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert run["status"] == "awaiting_outline_approval"
        assert len(recorded) == 1

        steps = list_writing_steps(conn, book_id=book_id, chapter_id=int(ch1["id"]))
        assert len(steps) == 1
        gate_results = steps[0]["gate_results_json"]
        assert gate_results[0]["result"] == "passed"
        assert gate_results[0]["errors"] == []

        saved_outline = gate_results[0]["normalized_outline"]
        assert "because" not in saved_outline["scenes"][0]["beats"][0]
        assert saved_outline["scenes"][0]["beats"][1]["because"] == "Trời sắp mưa; Cần về sớm"

        rendered_outline = render_outline_text(saved_outline, 1)
        assert "Vì: Trời sắp mưa; Cần về sớm" in rendered_outline

        # K6 vẫn đếm nhịp plot thiếu because (khi because: null)
        plot_null_outline = _make_simple_outline(
            f"C-{lan_id}", [f"C-{lan_id}"], beat_kind="plot", because_val=None
        )
        warnings = check_outline_warnings(plot_null_outline, "balanced")
        assert any(w["code"] == "K6" for w in warnings)
    finally:
        conn.close()


@pytest.mark.parametrize("bad_because", [5, {"a": 1}, ["a", 3]])
def test_5_5_negative_invalid_because_triggers_k5(bad_because: Any) -> None:
    """5.5 âm: because sai kiểu (số, dict, list có phần tử không phải chuỗi) vẫn ra K5."""
    outline = _make_simple_outline("C-1", ["C-1"], because_val=bad_because)
    errs = check_outline(outline, {"C-1"})
    assert any(err["code"] == "K5" and "because" in err["message"] for err in errs)


# --- 5.6: Test tên công khai bỏ qua experiments/seed_private/ ---


def test_5_6_public_names_scan_skips_seed_private(tmp_path: Path) -> None:
    """5.6: _scan_repo_public_names bỏ qua experiments/seed_private/."""
    repo_root = Path(__file__).resolve().parent.parent
    (tmp_path / "NAMING.md").write_text(
        (repo_root / "NAMING.md").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "naming_banned.txt").write_text(
        (repo_root / "tests" / "naming_banned.txt").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (tmp_path / "experiments" / "seed_private").mkdir(parents=True)
    (tmp_path / "experiments" / "seed_private" / "ten_file_rieng_khong_cong_khai.py").write_text(
        "def ham_rieng_khong_co_trong_naming():\n    pass\n",
        encoding="utf-8",
    )

    problems = _scan_repo_public_names(tmp_path)
    assert problems == []
