"""Bộ kiểm thử GD7-NVF4: brief bản 6, draft bản 4, khuôn 08 §3.1, tâm thế hai tầng, lối lùi."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
from typing import Any
import unicodedata

import httpx
import pytest

from app.context_pack import DEFAULT_CONTEXT_BUDGET_CHARS
from app.pipeline import (
    approve_outline,
    build_brief_prompt,
    build_draft_prompt,
    build_fallback_brief,
    check_brief,
    create_writing_run,
    format_card_field_placeholders,
    get_chapter_plan,
    get_writing_step,
    list_writing_steps,
    load_prompt_file,
    render_brief_text,
    run_brief,
)
from app.pipeline.brief import _count_brief_text_chars
from app.preset import get_effective_preset, update_preset
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    character_card as character_card_module,
    create_address_term,
    create_character,
    create_character_goal,
    create_character_pair,
    create_relation,
    create_state_row,
    update_setting_profile,
)
from tests.beats_helpers import make_beat, make_beats_plan
from tests.design_doc_helpers import read_design_doc

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REAL_TOML_PATH = _REPO_ROOT / "app" / "world" / "character_card.toml"
_ALL_ID_RE = re.compile(r"\b[CESGTDF]-[0-9]+\b")

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 5,
        "stream_gap_timeout_s": 5,
        "retry_count": 0,
    },
    "defaults": {
        "chat_model": "model-chinh",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "mock",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-f4",
        }
    ],
    "model": [
        {"name": "model-chinh", "provider": "mock", "max_output_tokens": 65536},
    ],
}


def _make_queued_transport(responses: list[dict[str, Any]]):
    recorded: list[dict[str, Any]] = []
    queue = list(responses)

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise AssertionError("Hết câu trả lời trong hàng đợi MockTransport.")
        spec = queue.pop(0)
        content = str(spec.get("content", ""))
        if body.get("stream"):
            chunk = json.dumps(
                {
                    "choices": [{"delta": {"content": content}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 20},
                },
                ensure_ascii=False,
            )
            return httpx.Response(
                200,
                content=f"data: {chunk}\n\ndata: [DONE]\n\n".encode("utf-8"),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _extract_design_fence(section_prefix: str, next_prefix: str) -> str:
    ref_lines = read_design_doc("08_LOI_DAN_CAC_VAI.md").splitlines()
    start_sec = next(i for i, line in enumerate(ref_lines) if line.startswith(section_prefix))
    end_sec = next(
        i for i in range(start_sec + 1, len(ref_lines)) if ref_lines[i].startswith(next_prefix)
    )
    fence_open = next(i for i in range(start_sec, end_sec) if ref_lines[i].strip() == "```")
    fence_close = next(
        i for i in range(fence_open + 1, end_sec) if ref_lines[i].strip() == "```"
    )
    return unicodedata.normalize("NFC", "\n".join(ref_lines[fence_open + 1 : fence_close]))


def _make_outline(
    scenes: list[dict[str, Any]],
    *,
    gap_days: int = 1,
) -> dict[str, Any]:
    return {
        "chapter_goal": "Kiểm thử bản giao bản 6.",
        "time_plan": {"gap_days": gap_days, "certainty": "exact", "note": ""},
        "scenes": scenes,
        "ends_on": {"kind": "lửng", "text": "Ánh đèn hắt qua khe cửa."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _make_scene(
    scene_index: int = 1,
    *,
    day_offset: int = 0,
    flashback_day: int | None = None,
    time_of_day: str = "morning",
    location: str = "Phòng khách",
    pov: str = "C-1",
    present: list[str] | None = None,
    beats: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "scene_index": scene_index,
        "day_offset": day_offset,
        "flashback_day": flashback_day,
        "time_of_day": time_of_day,
        "location": location,
        "pov": pov,
        "present": present if present is not None else [pov],
        "purpose": "Trao đổi.",
        "beats": beats if beats is not None else [],
    }


def _seed_plan(conn: sqlite3.Connection, chapter_id: int, outline: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
        "VALUES (?, ?, '2026-11-29T00:00:00Z', '2026-11-29T00:00:00Z')",
        (chapter_id, json.dumps(outline, ensure_ascii=False)),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Tiêu chí 3: Lời dặn nguyên văn + sạch "Nét trong cảnh" / trait_in_scene
# ---------------------------------------------------------------------------


def test_f4_1_prompts_verbatim_and_no_legacy_strings_in_app() -> None:
    """brief.md v8 = 08 §2, draft.md v5 = 08 §3, sạch Nét trong cảnh và trait_in_scene trong app/."""
    brief_text, brief_ver = load_prompt_file("brief.md")
    draft_text, draft_ver = load_prompt_file("draft.md")

    assert brief_ver == 9
    assert draft_ver == 7

    filled_brief = format_card_field_placeholders(brief_text)
    assert "{" + "cac_mang_luon_gui}" not in filled_brief
    assert "{" + "cac_mang_diem_nhin}" not in filled_brief
    assert '"Thông tin cơ bản" và "Vốn sống và cách thể hiện"' in filled_brief
    assert '"Tính nết và điều theo đuổi"' in filled_brief
    assert '"Ngoại hình"' in filled_brief
    assert '"Chuyện cũ"' in filled_brief

    filled_draft = format_card_field_placeholders(draft_text)
    assert '"Thông tin cơ bản"' in filled_draft

    app_dir = _REPO_ROOT / "app"
    for path in app_dir.rglob("*"):
        if not path.is_file() or path.suffix not in (".py", ".md", ".toml"):
            continue
        if path.name == "CHANGELOG.md":
            continue
        content = path.read_text(encoding="utf-8")
        assert "Nét trong cảnh" not in content, f"Còn 'Nét trong cảnh' ở {path}"
        assert "trait_in_scene" not in content, f"Còn 'trait_in_scene' ở {path}"

    assert brief_text == _extract_design_fence("## 2. ", "## 3. ")
    assert draft_text == _extract_design_fence("## 3. ", "## 4. ")


# ---------------------------------------------------------------------------
# Tiêu chí 4: Gói đầu vào brief bản 6
# ---------------------------------------------------------------------------


def test_f4_2_brief_prompt_five_fields_now_text_state_header_pairs_no_lens_stats(
    tmp_path: Path,
) -> None:
    """Gói brief có Ngôi kể, 5 mảng đúng thứ tự, Con người lúc này, mới hơn hồ sơ, Thẻ đôi, không Thống kê ống kính."""
    conn = open_database(tmp_path / "f4_2.db")
    try:
        book_id = int(create_book(conn, "Sách gói F4")["id"])
        an = create_character(
            conn,
            book_id,
            {
                "name": "An",
                "tier": "main",
                "core_json": {
                    "identity": "Biên tập viên 27 tuổi",
                    "knowledge_voice": "Nói rành mạch, quen sửa bản in",
                    "inner_nature": "Sợ mất bản thảo gốc của thầy",
                    "appearance": "Cao gầy, đeo kính gọng tròn",
                    "backstory": "Từng mất tập bản thảo đầu tay",
                },
            },
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "support",
                "core_json": {
                    "identity": "Thợ in nhà in cũ",
                    "knowledge_voice": "Giọng ồm, ít nói",
                    "inner_nature": "Giữ nghề của gia đình",
                    "appearance": "Bàn tay dính mực",
                    "backstory": "Làm thợ in mười năm",
                },
            },
        )
        ong = create_character(
            conn,
            book_id,
            {
                "name": "Ông Tư",
                "tier": "extra",
                "core_json": {"snapshot": "Bác giữ xe đầu hẻm, tay cầm chùm chìa khóa"},
            },
        )
        conn.execute(
            "UPDATE character SET now_text = ? WHERE id = ?",
            ("Đang cạn tiền trả tiền nhà xưởng.", an["id"]),
        )
        conn.commit()
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        create_state_row(
            conn, book_id, {"subject_character_id": an["id"], "attr_key": "mood", "value": "Bồn chồn"}
        )
        create_character_goal(conn, an["id"], {"content": "Lấy lại xấp bản in"})
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": an["id"],
                "second_character_id": binh["id"],
                "shared_history": "Cùng in ba cuốn sách ở xưởng cũ.",
            },
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": an["id"],
                "to_character_id": binh["id"],
                "bond_role": "Đồng nghiệp cũ",
                "note": "Tin tay nghề nhưng ngại hỏi tiền công.",
            },
        )

        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{an['id']}",
                    present=[f"C-{an['id']}", f"C-{binh['id']}", f"C-{ong['id']}"],
                )
            ]
        )
        _seed_plan(conn, int(ch1["id"]), outline)
        prompt = build_brief_prompt(conn, int(ch1["id"]), get_effective_preset(conn, book_id))

        assert "## Ngôi kể\n" in prompt
        assert "## Thẻ nhân vật có mặt" not in prompt
        assert prompt.index("## Ngôi kể\n") < prompt.index("## Hồ sơ nhân vật có mặt\n")
        assert "## Thẻ đôi các cặp có mặt\n" in prompt
        assert "Thống kê ống kính" not in prompt

        an_block = prompt.split(f"### An [C-{an['id']}] — Chính\n", 1)[1].split("\n\n", 1)[0]
        expected_labels = [
            "Thông tin cơ bản: Biên tập viên 27 tuổi",
            "Vốn sống và cách thể hiện: Nói rành mạch",
            "Tính nết và điều theo đuổi: Sợ mất bản thảo gốc",
            "Ngoại hình: Cao gầy, đeo kính gọng tròn",
            "Chuyện cũ: Từng mất tập bản thảo đầu tay",
            "Xuất hiện: lần đầu xuất hiện",
            "Con người lúc này: Đang cạn tiền trả tiền nhà xưởng.",
            "Tình trạng hiện tại (mới hơn hồ sơ, trái nhau thì theo phần này):",
        ]
        pos_list = [an_block.index(lbl) for lbl in expected_labels]
        assert pos_list == sorted(pos_list)
        assert "mới hơn thẻ" not in prompt

        ong_block = prompt.split(f"### Ông Tư [C-{ong['id']}] — Thoáng qua\n", 1)[1].split("\n\n", 1)[0]
        assert ong_block == "Hộp ba ý: Bác giữ xe đầu hẻm, tay cầm chùm chìa khóa"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Tiêu chí 5 + Mục 9 câu 2a: Thứ tự cắt và dừng sau bậc 3
# ---------------------------------------------------------------------------


def test_f4_3_card_trimming_order_and_stop_after_stage3(tmp_path: Path) -> None:
    """Cắt 3 bậc: backstory support -> backstory main -> appearance đã tả gần đây; hết bậc 3 vẫn vượt thì dừng."""
    conn = open_database(tmp_path / "f4_3.db")
    try:
        book_id = int(create_book(conn, "Sách cắt bậc F4")["id"])
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        ch3 = create_chapter(conn, book_id, "Ch 3", number=3)
        ch10 = create_chapter(conn, book_id, "Ch 10", number=10)
        del ch1, ch2, ch3

        c_first = create_character(
            conn,
            book_id,
            {
                "name": "Lần Đầu",
                "tier": "main",
                "core_json": {
                    "identity": "ID Lần Đầu",
                    "knowledge_voice": "Vốn sống Lần Đầu",
                    "inner_nature": "Nội tâm Lần Đầu giữ nguyên " + ("k" * 600),
                    "appearance": "Dáng lần đầu giữ nguyên",
                    "backstory": "m" * 500,
                },
            },
        )
        c_recent = create_character(
            conn,
            book_id,
            {
                "name": "Gần Đây",
                "tier": "main",
                "core_json": {
                    "identity": "ID Gần Đây",
                    "knowledge_voice": "Vốn sống Gần Đây",
                    "inner_nature": "Nội tâm Gần Đây giữ nguyên",
                    "appearance": "A" * 600,
                    "backstory": "n" * 400,
                },
            },
        )
        c_absent = create_character(
            conn,
            book_id,
            {
                "name": "Vắng Lâu",
                "tier": "support",
                "core_json": {
                    "identity": "ID Vắng Lâu",
                    "appearance": "Dáng vắng lâu giữ nguyên",
                    "backstory": "s" * 500,
                },
            },
        )
        c_changed = create_character(
            conn,
            book_id,
            {
                "name": "Đổi Diện Mạo",
                "tier": "support",
                "core_json": {
                    "identity": "ID Đổi Diện Mạo",
                    "appearance": "Dáng đổi diện mạo giữ nguyên",
                    "backstory": "r" * 400,
                },
            },
        )

        # Đặt last_seen cho từng loại Xuất hiện với looks_absent_chapters = 5 tại Ch 10
        conn.execute("UPDATE character SET last_seen_chapter_number = NULL WHERE id = ?", (c_first["id"],))
        conn.execute("UPDATE character SET last_seen_chapter_number = 9 WHERE id = ?", (c_recent["id"],))
        conn.execute("UPDATE character SET last_seen_chapter_number = 2 WHERE id = ?", (c_absent["id"],))
        conn.execute("UPDATE character SET last_seen_chapter_number = 8 WHERE id = ?", (c_changed["id"],))
        conn.commit()
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": c_changed["id"],
                "attr_key": "appearance",
                "value": "Quấn khăn mới",
                "from_chapter_number": 9,
            },
        )
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": c_first["id"],
                "second_character_id": c_recent["id"],
                "shared_history": "Thẻ đôi không bị cắt.",
            },
        )
        update_setting_profile(conn, book_id, {"pov_character_id": c_first["id"]})

        present_all = [
            f"C-{c_first['id']}",
            f"C-{c_recent['id']}",
            f"C-{c_absent['id']}",
            f"C-{c_changed['id']}",
        ]
        outline = _make_outline([_make_scene(1, pov=f"C-{c_first['id']}", present=present_all)])
        _seed_plan(conn, int(ch10["id"]), outline)

        def _block4_of(prompt_txt: str) -> str:
            return prompt_txt.split("## Hồ sơ nhân vật có mặt\n", 1)[1].split(
                "\n\n## Thẻ đôi các cặp có mặt", 1
            )[0]

        # Ca âm: trần lớn -> không cắt gì
        update_preset(
            conn, book_id, {"looks_absent_chapters": 5, "brief_card_chars": 50000}
        )
        b_full = _block4_of(
            build_brief_prompt(conn, int(ch10["id"]), get_effective_preset(conn, book_id))
        )
        assert "s" * 100 in b_full
        assert "m" * 100 in b_full
        assert "A" * 100 in b_full

        # Tính cỡ sau từng bậc bằng cách thử giới hạn chặt hơn từng mức một chút
        # Bậc 1: chỉ vừa mất backstory support (s + r = 900)
        b1_limit = len(b_full) - 10
        update_preset(
            conn, book_id, {"looks_absent_chapters": 5, "brief_card_chars": b1_limit}
        )
        p_s1 = build_brief_prompt(conn, int(ch10["id"]), get_effective_preset(conn, book_id))
        b_s1 = _block4_of(p_s1)
        assert "s" * 100 not in b_s1 and "r" * 100 not in b_s1
        assert "m" * 100 in b_s1 and "n" * 100 in b_s1  # main backstory còn
        assert "A" * 100 in b_s1

        # Bậc 2: cắt luôn backstory main (m + n), còn appearance của Gần Đây
        b2_limit = len(b_s1) - 10
        update_preset(
            conn, book_id, {"looks_absent_chapters": 5, "brief_card_chars": b2_limit}
        )
        p_s2 = build_brief_prompt(conn, int(ch10["id"]), get_effective_preset(conn, book_id))
        b_s2 = _block4_of(p_s2)
        assert "m" * 100 not in b_s2 and "n" * 100 not in b_s2
        assert "A" * 100 in b_s2
        assert "Nội tâm Lần Đầu giữ nguyên" in b_s2

        # Bậc 3: cắt appearance của người 'đã tả gần đây'; giữ nguyên 3 loại kia, mảng 1-3 và thẻ đôi
        b3_limit = len(b_s2) - 10
        update_preset(
            conn, book_id, {"looks_absent_chapters": 5, "brief_card_chars": b3_limit}
        )
        p_s3 = build_brief_prompt(conn, int(ch10["id"]), get_effective_preset(conn, book_id))
        b_s3 = _block4_of(p_s3)
        assert "A" * 100 not in b_s3
        assert "Dáng lần đầu giữ nguyên" in b_s3
        assert "Dáng vắng lâu giữ nguyên" in b_s3
        assert "Dáng đổi diện mạo giữ nguyên" in b_s3
        assert "Nội tâm Lần Đầu giữ nguyên" in b_s3
        assert "Nội tâm Gần Đây giữ nguyên" in b_s3
        assert "Thẻ đôi không bị cắt." in p_s3

        # Hết bậc 3 mà brief_card_chars còn nhỏ hơn nữa -> dừng cắt, giữ nguyên và vẫn gửi
        update_preset(
            conn,
            book_id,
            {
                "looks_absent_chapters": 5,
                "brief_card_chars": 1000,
                "context_budget_chars": {"brief": 2000},
            },
        )
        p_still_over = build_brief_prompt(
            conn, int(ch10["id"]), get_effective_preset(conn, book_id)
        )
        assert _block4_of(p_still_over) == b_s3
        assert len(_block4_of(p_still_over)) > 1000

        ai_reply = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Phòng",
                    "pov": {"character": f"C-{c_first['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        {"character": f"C-{c_first['id']}", "presence": "main", "now": "ổn"},
                        {"character": f"C-{c_recent['id']}", "presence": "main", "outward": "gật đầu"},
                        {"character": f"C-{c_absent['id']}", "presence": "passing", "who": "người quen"},
                        {"character": f"C-{c_changed['id']}", "presence": "passing", "who": "khách"},
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [],
                }
            ],
            "used_ids": [],
        }
        transport, _ = _make_queued_transport([{"content": json.dumps(ai_reply, ensure_ascii=False)}])
        run_brief(conn, int(ch10["id"]), config=_TEST_AI_CONFIG, transport=transport)
        step = list_writing_steps(conn, chapter_id=int(ch10["id"]))[0]
        assert step["gate_results_json"][0]["over_budget"] is True
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Tiêu chí 6 + Mục 9 câu 3: check_brief B3 & _repair_brief
# ---------------------------------------------------------------------------


def test_f4_4_check_brief_b3_and_repair_brief(tmp_path: Path) -> None:
    """check_brief bắt thiếu người, thiếu/sai presence, main non-POV thiếu outward dưới mã B3; _repair_brief sửa presence."""
    candidates = {"used_ids": []}
    present_map = {1: [1, 2, 3]}
    outline = _make_outline([_make_scene(1, pov="C-1", present=["C-1", "C-2", "C-3"])])

    valid_brief = {
        "frame": {"now": "Sáng", "continues_from": ""},
        "scenes": [
            {
                "scene_index": 1,
                "setting": "Nhà",
                "pov": {"character": "C-1", "preoccupied_with": ""},
                "people": [
                    {"character": "C-1", "presence": "main", "outward": ""},
                    {"character": "C-2", "presence": "main", "outward": "bình tĩnh"},
                    {"character": "C-3", "presence": "passing"},
                ],
                "beats_plan": [],
            }
        ],
        "used_ids": [],
    }
    # Ca âm: POV main không outward, passing không outward -> đạt
    assert check_brief(valid_brief, candidates, present_map, outline=outline) == []

    # Ca dương 1: thiếu người có mặt
    b_missing_person = json.loads(json.dumps(valid_brief))
    b_missing_person["scenes"][0]["people"] = b_missing_person["scenes"][0]["people"][:2]
    e1 = check_brief(b_missing_person, candidates, present_map, outline=outline)
    assert [e["code"] for e in e1] == ["B3"] and "C-3" in e1[0]["message"]

    # Ca dương 2a: thiếu presence
    b_no_pres = json.loads(json.dumps(valid_brief))
    del b_no_pres["scenes"][0]["people"][1]["presence"]
    e2a = check_brief(b_no_pres, candidates, present_map, outline=outline)
    assert [e["code"] for e in e2a] == ["B3"] and "C-2" in e2a[0]["message"]

    # Ca dương 2b: sai giá trị presence
    b_bad_pres = json.loads(json.dumps(valid_brief))
    b_bad_pres["scenes"][0]["people"][2]["presence"] = "extra"
    e2b = check_brief(b_bad_pres, candidates, present_map, outline=outline)
    assert [e["code"] for e in e2b] == ["B3"] and "C-3" in e2b[0]["message"]

    # Ca dương 3: main non-POV thiếu outward hoặc chỉ khoảng trắng (kiểm cả khi không truyền outline và khi truyền outline)
    b_no_outward = json.loads(json.dumps(valid_brief))
    b_no_outward["scenes"][0]["people"][1]["outward"] = "   "
    del b_no_outward["scenes"][0]["pov"]
    e3_with_outline = check_brief(b_no_outward, candidates, present_map, outline=outline)
    assert [e["code"] for e in e3_with_outline] == ["B3"] and "C-2" in e3_with_outline[0]["message"]

    b_no_outward_2 = json.loads(json.dumps(valid_brief))
    b_no_outward_2["scenes"][0]["people"][1].pop("outward", None)
    e3_from_brief = check_brief(b_no_outward_2, candidates, present_map)
    assert [e["code"] for e in e3_from_brief] == ["B3"] and "C-2" in e3_from_brief[0]["message"]

    # _repair_brief gán presence='main' khi thiếu, giữ outward trống, không gọi lại AI và ghi B3
    conn = open_database(tmp_path / "f4_4.db")
    try:
        book_id = int(create_book(conn, "Sách B3 repair")["id"])
        c1 = int(create_character(conn, book_id, {"name": "Lan", "tier": "main"})["id"])
        c2 = int(create_character(conn, book_id, {"name": "Minh", "tier": "main"})["id"])
        ch1 = int(create_chapter(conn, book_id, "Ch 1", number=1)["id"])
        ol = _make_outline([_make_scene(1, pov=f"C-{c1}", present=[f"C-{c1}", f"C-{c2}"])])
        _seed_plan(conn, ch1, ol)

        bad_ai = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân",
                    "pov": {"character": f"C-{c1}", "preoccupied_with": ""},
                    "people": [
                        {"character": f"C-{c1}"},  # thiếu presence
                        {"character": f"C-{c2}", "presence": "main"},  # thiếu outward
                    ],
                    "beats_plan": [],
                }
            ],
            "used_ids": [],
        }
        transport, recorded = _make_queued_transport([{"content": json.dumps(bad_ai, ensure_ascii=False)}])
        repaired = run_brief(conn, ch1, config=_TEST_AI_CONFIG, transport=transport)
        assert len(recorded) == 1  # không gọi lại AI
        assert repaired["scenes"][0]["people"][0]["presence"] == "main"
        assert "outward" not in repaired["scenes"][0]["people"][1]
        gate_errs = list_writing_steps(conn, chapter_id=ch1)[0]["gate_results_json"][0]["errors"]
        assert len(gate_errs) == 2 and all(e["code"] == "B3" for e in gate_errs)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Tiêu chí 7 + Mục 9 câu 4a: Chữ gửi vai viết, Quan hệ main+main, không ID, TOML động
# ---------------------------------------------------------------------------


def test_f4_5_render_draft_text_presence_filters_relations_and_dynamic_toml(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Chữ gửi draft lọc đúng theo presence & send_mode, Quan hệ chỉ cặp main+main, không id, đổi TOML tự đổi."""
    conn = open_database(tmp_path / "f4_5.db")
    try:
        book_id = int(create_book(conn, "Sách vai viết F4")["id"])
        an = create_character(
            conn,
            book_id,
            {
                "name": "An",
                "tier": "main",
                "core_json": {
                    "identity": "An, thư lại phủ",
                    "knowledge_voice": "An nói gọn gàng, rành luật lệ",
                    "inner_nature": "Nội tâm An: giấu nỗi lo mất ấn triện",
                    "appearance": "Chân dung An trọn vẹn không được lộ nếu looks trống",
                    "backstory": "Chuyện cũ An ở bến đò không lộ nếu past trống",
                },
            },
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "main",
                "core_json": {
                    "identity": "Bình, lính gác cổng",
                    "knowledge_voice": "Bình rành đường phố, hay nói lóng",
                    "inner_nature": "NỘI TÂM BÌNH BÍ MẬT KHÔNG ĐƯỢC LỘ",
                    "appearance": "Chân dung Bình không lộ tự động",
                    "backstory": "CHUYỆN CŨ BÌNH KHÔNG LỘ NẾU PAST TRỐNG",
                },
            },
        )
        chi = create_character(
            conn,
            book_id,
            {
                "name": "Chi",
                "tier": "support",
                "core_json": {
                    "identity": "HỒ SƠ GỐC CHI KHÔNG GỬI KHI PASSING",
                    "knowledge_voice": "VỐN SỐNG CHI KHÔNG GỬI KHI PASSING",
                    "inner_nature": "NỘI TÂM CHI KHÔNG GỬI KHI PASSING",
                    "appearance": "Chi cao ráo",
                    "backstory": "Quá khứ Chi",
                },
            },
        )
        ong = create_character(
            conn,
            book_id,
            {
                "name": "Ông Ba",
                "tier": "extra",
                "core_json": {"snapshot": "Ông Ba bán nước đầu cổng, quạt nan cũ"},
            },
        )
        dung = create_character(
            conn,
            book_id,
            {
                "name": "Dũng",
                "tier": "main",
                "core_json": {"identity": "Dũng vắng mặt"},
            },
        )
        conn.execute(
            "UPDATE character SET now_text = ? WHERE id = ?",
            ("An đang kiệt sức sau hai đêm thức trắng.", an["id"]),
        )
        conn.execute(
            "UPDATE character SET now_text = ? WHERE id = ?",
            ("CON NGƯỜI LÚC NÀY BÌNH KHÔNG ĐƯỢC GỬI", binh["id"]),
        )
        conn.commit()

        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        create_state_row(
            conn,
            book_id,
            {"subject_character_id": an["id"], "attr_key": "body", "value": "Đau cổ tay"},
        )
        create_state_row(
            conn,
            book_id,
            {"subject_character_id": an["id"], "attr_key": "mood", "value": "Căng như dây đàn"},
        )
        create_character_goal(conn, an["id"], {"content": "MỤC TIÊU KHÔNG VÀO DÒNG TÌNH TRẠNG HIỆN TẠI"})

        # Cặp An-Bình (main+main), An-Chi (main+passing -> không vào Quan hệ), An-Dũng (vắng -> không vào)
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": an["id"],
                "listener_character_id": binh["id"],
                "self_term": "tôi",
                "listener_term": "anh",
            },
        )
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": an["id"],
                "second_character_id": binh["id"],
                "shared_history": f"Từng trực đêm cùng C-{binh['id']} ở cổng Bắc.",
            },
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": an["id"],
                "to_character_id": binh["id"],
                "bond_role": "Bạn cũ",
                "note": "Ngờ vực từ vụ mất kho.",
            },
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": binh["id"],
                "to_character_id": an["id"],
                "bond_role": "",
                "note": "Giữ khoảng cách.",
            },
        )
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": an["id"],
                "second_character_id": chi["id"],
                "shared_history": "CẶP MAIN-PASSING KHÔNG ĐƯỢC IN Ở QUAN HỆ",
            },
        )
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": an["id"],
                "second_character_id": dung["id"],
                "shared_history": "CẶP VẮNG KHÔNG ĐƯỢC IN Ở QUAN HỆ",
            },
        )

        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{an['id']}",
                    present=[f"C-{an['id']}", f"C-{binh['id']}", f"C-{chi['id']}", f"C-{ong['id']}"],
                    beats=[make_beat("Bắt đầu cảnh.", actors=[f"C-{an['id']}"])],
                )
            ]
        )
        _seed_plan(conn, int(ch1["id"]), outline)

        ai_brief = {
            "frame": {"now": "Sáng sớm", "continues_from": f"Sau vụ E-3 ở T-2"},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": f"Cổng Bắc (D-9, F-4)",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": "vết mực"},
                    "background": "",
                    "people": [
                        {
                            "character": f"C-{an['id']}",
                            "presence": "main",
                            "who": "",
                            "looks": "",  # trống -> appearance không lộ
                            "past": "",   # trống -> backstory không lộ
                            "now": "tay cầm đèn",
                            "wants": {"what": "hỏi giấy trực", "from": f"C-{binh['id']}", "how": "hỏi thẳng", "stance": "việc riêng"},
                            "pressure": "áy náy vì nghi oan bạn, nói dịu quá mức nhưng không tự nói ra",
                            "voice": "trầm hơn thường ngày",
                            "outward": "",
                            "grasp": "chỉ nhớ lờ mờ tên thuốc nổ",
                            "knows": "khóa cổng hỏng",
                            "not_knows": "không biết chuyện cảnh sau",
                            "misbelief": "",
                            "may_guess": "",
                        },
                        {
                            "character": f"C-{binh['id']}",
                            "presence": "main",
                            "who": "",
                            "looks": "(lần đầu xuất hiện) Bình đứng tựa cột, vai hơi lệch.",
                            "past": "Từng bị khiển trách khi mất chìa khóa kho năm ngoái.",
                            "now": "mắt đỏ hoe",
                            "wants": {"what": "đánh trống lảng", "from": f"C-{an['id']}", "how": "cười trừ", "stance": "cưỡng lại"},
                            "pressure": "",
                            "voice": "",
                            "outward": "gõ nhịp ngón tay lên chuôi đèn, cố lái sang chuyện đổi ca",
                            "grasp": "",
                            "knows": "",
                            "not_knows": "chưa biết An đã kiểm sổ trực",
                            "misbelief": "tin sổ trực còn nguyên",
                            "may_guess": "đoán An đang vội vì thân quen",
                        },
                        {
                            "character": f"C-{chi['id']}",
                            "presence": "passing",
                            "who": "Người đưa tin trạm dịch.",
                            "looks": "",
                            "past": "",
                            "now": "áo còn dính bụi",
                            "wants": {"what": "giao phong thư", "from": f"C-{an['id']}", "how": "đưa nhanh", "stance": "việc riêng"},
                            "pressure": "",
                            "voice": "nói vội vã",
                            "outward": "",
                            "grasp": "",
                            "knows": "",
                            "not_knows": "",
                            "misbelief": "",
                            "may_guess": "",
                        },
                        {
                            "character": f"C-{ong['id']}",
                            "presence": "passing",
                            "who": "Không in Là ai cho extra",
                            "looks": "",
                            "past": "",
                            "now": "ngồi quạt bếp",
                            "wants": {"what": "", "from": "", "how": "", "stance": ""},
                            "pressure": "",
                            "voice": "",
                            "outward": "",
                            "grasp": "",
                            "knows": "",
                            "not_knows": "",
                            "misbelief": "",
                            "may_guess": "",
                        },
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "vết mực trên cổ tay",
                    "physical": "An cầm đèn, Bình tựa cột",
                    "beats_plan": [{"beat": 1, "how": "An hỏi thẳng giấy trực.", "basis": "Tính nết An."}],
                }
            ],
            "used_ids": [],
        }

        transport, recorded = _make_queued_transport(
            [
                {"content": json.dumps(ai_brief, ensure_ascii=False)},
                {"content": "Bản nháp thử F4."},
            ]
        )
        run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=transport)
        preset = get_effective_preset(conn, book_id)
        draft_prompt = build_draft_prompt(conn, int(ch1["id"]), outline, preset)
        plan = get_chapter_plan(conn, int(ch1["id"]))
        assert plan is not None
        brief_text = plan["brief_text"]

        # Không chứa bất kỳ ID nào (kể cả D-, F-)
        assert _ALL_ID_RE.search(brief_text) is None
        assert _ALL_ID_RE.search(draft_prompt) is None

        # An (POV, main)
        assert "  Thông tin cơ bản: An, thư lại phủ" in brief_text
        assert "  Vốn sống và cách thể hiện: An nói gọn gàng, rành luật lệ" in brief_text
        assert "  Tính nết và điều theo đuổi: Nội tâm An: giấu nỗi lo mất ấn triện" in brief_text
        assert "  Con người lúc này: An đang kiệt sức sau hai đêm thức trắng." in brief_text
        assert "  Tình trạng hiện tại: Sức khỏe, thương tích: Đau cổ tay; Tâm trạng: Căng như dây đàn" in brief_text
        assert "MỤC TIÊU KHÔNG VÀO DÒNG TÌNH TRẠNG HIỆN TẠI" not in brief_text
        assert "Chân dung An trọn vẹn" not in brief_text
        assert "Chuyện cũ An ở bến đò" not in brief_text
        assert "  Điều đè nặng: áy náy vì nghi oan bạn" in brief_text
        assert "  Tầm hiểu biết ở cảnh này: chỉ nhớ lờ mờ tên thuốc nổ" in brief_text

        # Bình (main, non-POV)
        assert "  Thông tin cơ bản: Bình, lính gác cổng" in brief_text
        assert "  Vốn sống và cách thể hiện: Bình rành đường phố, hay nói lóng" in brief_text
        assert "NỘI TÂM BÌNH BÍ MẬT" not in brief_text
        assert "CON NGƯỜI LÚC NÀY BÌNH KHÔNG ĐƯỢC GỬI" not in brief_text
        assert "  Lộ ra bên ngoài: gõ nhịp ngón tay lên chuôi đèn" in brief_text
        assert "  Ngoại hình: (lần đầu xuất hiện) Bình đứng tựa cột" in brief_text
        assert "  Chuyện cũ liên quan: Từng bị khiển trách" in brief_text
        assert "CHUYỆN CŨ BÌNH KHÔNG LỘ" not in brief_text

        # Chi (passing, support)
        assert "- Chi (ghé qua)" in brief_text
        assert "  Là ai: Người đưa tin trạm dịch." in brief_text
        assert "HỒ SƠ GỐC CHI" not in brief_text
        assert "VỐN SỐNG CHI" not in brief_text
        assert "NỘI TÂM CHI" not in brief_text

        # Ông Ba (extra, passing)
        assert "- Ông Ba (ghé qua)" in brief_text
        assert "  Hộp ba ý: Ông Ba bán nước đầu cổng, quạt nan cũ" in brief_text
        assert "Không in Là ai cho extra" not in brief_text

        # Quan hệ nằm ngay sau Xưng hô, trước người có mặt; chỉ có An-Bình (main+main)
        idx_xh = brief_text.index("Xưng hô:")
        idx_qh = brief_text.index("Quan hệ:")
        idx_ncm = brief_text.index("Người có mặt:")
        assert idx_xh < idx_qh < idx_ncm
        qh_block = brief_text[idx_qh:idx_ncm]
        assert "  - An và Bình: Từng trực đêm cùng Bình ở cổng Bắc." in qh_block
        assert "    An với Bình: Bạn cũ — Ngờ vực từ vụ mất kho." in qh_block
        assert "    Bình với An: Giữ khoảng cách." in qh_block
        assert "CẶP MAIN-PASSING" not in brief_text
        assert "CẶP VẮNG" not in brief_text

        # Bản giao cũ thiếu presence và có trait_in_scene không làm sập render_brief_text
        legacy_brief = {
            "frame": {"now": "Tối", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân",
                    "pov": {"character": f"C-{an['id']}"},
                    "people": [
                        {"character": f"C-{an['id']}", "now": "mệt", "trait_in_scene": "nét cũ"},
                        {"character": f"C-{binh['id']}", "now": "vội"},
                    ],
                }
            ],
        }
        legacy_text = render_brief_text(legacy_brief, conn, int(ch1["id"]), outline)
        assert "Nét trong cảnh" not in legacy_text
        assert "  Thông tin cơ bản: Bình, lính gác cổng" in legacy_text

        # Đổi send_mode và chữ hiển thị trong character_card.toml thử -> chữ gửi draft đổi theo
        custom_toml = tmp_path / "character_card_f4.toml"
        toml_text = _REAL_TOML_PATH.read_text(encoding="utf-8")
        toml_text = toml_text.replace('label = "Thông tin cơ bản"', 'label = "Lai lịch cốt lõi"', 1)
        toml_text = toml_text.replace(
            'key = "backstory"\nlabel = "Chuyện cũ"\n',
            'key = "backstory"\nlabel = "Tiền sử riêng"\n',
            1,
        )
        # Đổi send_mode của backstory thành "always" -> phải xuất hiện cho Bình (main non-POV)
        toml_text = toml_text.replace(
            'key = "backstory"\nlabel = "Tiền sử riêng"\nhint = ',
            'key = "backstory"\nlabel = "Tiền sử riêng"\nhint = ',
        )
        parts = toml_text.split('key = "backstory"')
        parts[1] = parts[1].replace('send_mode = "select"', 'send_mode = "always"', 1)
        custom_toml.write_text('key = "backstory"'.join(parts), encoding="utf-8")

        monkeypatch.setattr(character_card_module, "_DEFAULT_SCHEMA_PATH", custom_toml)
        character_card_module._clear_character_card_schema_cache()

        t_dyn, _ = _make_queued_transport([{"content": json.dumps(ai_brief, ensure_ascii=False)}])
        run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=t_dyn)
        dyn_draft = build_draft_prompt(conn, int(ch1["id"]), outline, preset)
        assert "Lai lịch cốt lõi: An, thư lại phủ" in dyn_draft
        assert "Tiền sử riêng: CHUYỆN CŨ BÌNH KHÔNG LỘ NẾU PAST TRỐNG" in dyn_draft
        assert '(mỗi phần mang tên riêng, như "Lai lịch cốt lõi")' in dyn_draft
    finally:
        character_card_module._clear_character_card_schema_cache()
        conn.close()


# ---------------------------------------------------------------------------
# Mục 9 câu 1: Khử lặp nhiều cảnh trong chương + hồi tưởng đổi ngày
# ---------------------------------------------------------------------------


def test_f4_6_multi_scene_deduplication_and_flashback_diff(tmp_path: Path) -> None:
    """Mảng nguyên văn chỉ in 1 lần ở cảnh đầu đủ điều kiện; cảnh sau nâng passing->main / đổi POV mới in tiếp."""
    conn = open_database(tmp_path / "f4_6.db")
    try:
        book_id = int(create_book(conn, "Sách khử lặp nhiều cảnh")["id"])
        an = create_character(
            conn,
            book_id,
            {
                "name": "An",
                "tier": "main",
                "core_json": {
                    "identity": "HỒ SƠ AN IDENTITY",
                    "knowledge_voice": "VỐN SỐNG AN",
                    "inner_nature": "NỘI TÂM AN POV",
                },
            },
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "main",
                "core_json": {
                    "identity": "HỒ SƠ BÌNH IDENTITY",
                    "knowledge_voice": "VỐN SỐNG BÌNH",
                    "inner_nature": "NỘI TÂM BÌNH POV",
                },
            },
        )
        chi = create_character(
            conn,
            book_id,
            {
                "name": "Chi",
                "tier": "support",
                "core_json": {
                    "identity": "HỒ SƠ CHI IDENTITY",
                    "knowledge_voice": "VỐN SỐNG CHI",
                    "inner_nature": "NỘI TÂM CHI",
                },
            },
        )
        conn.execute("UPDATE character SET now_text = ? WHERE id = ?", ("NOW TEXT AN", an["id"]))
        conn.execute("UPDATE character SET now_text = ? WHERE id = ?", ("NOW TEXT BÌNH", binh["id"]))
        conn.commit()
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )

        # Hàng trạng thái và quan hệ đổi theo ngày truyện (ngày 2 vs ngày 10)
        create_state_row(
            conn,
            book_id,
            {"subject_character_id": an["id"], "attr_key": "mood", "value": "Bình yên ngày 2", "valid_from_day": 1, "valid_to_day": 5},
        )
        create_state_row(
            conn,
            book_id,
            {"subject_character_id": an["id"], "attr_key": "mood", "value": "Căng thẳng ngày 10", "valid_from_day": 6},
        )
        create_state_row(
            conn,
            book_id,
            {"subject_character_id": binh["id"], "attr_key": "mood", "value": "Tỉnh táo hồi tưởng", "valid_from_day": 1},
        )
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": an["id"],
                "second_character_id": binh["id"],
                "shared_history": "Quen từ nhỏ.",
            },
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": an["id"],
                "to_character_id": binh["id"],
                "bond_role": "Bạn",
                "note": "Thân thiết ngày 2",
                "valid_from_day": 1,
                "valid_to_day": 5,
            },
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": an["id"],
                "to_character_id": binh["id"],
                "bond_role": "Bạn",
                "note": "Rạn nứt ngày 10",
                "valid_from_day": 6,
            },
        )

        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        save_chapter_content(conn, int(ch1["id"]), "Nội dung chương 1.")
        update_chapter_story_days(conn, int(ch1["id"]), 9, 9)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)

        outline = _make_outline(
            [
                _make_scene(1, day_offset=0, pov=f"C-{an['id']}", present=[f"C-{an['id']}", f"C-{binh['id']}", f"C-{chi['id']}"]),
                _make_scene(2, day_offset=0, pov=f"C-{an['id']}", present=[f"C-{an['id']}", f"C-{binh['id']}", f"C-{chi['id']}"]),
                _make_scene(3, flashback_day=2, pov=f"C-{binh['id']}", present=[f"C-{binh['id']}", f"C-{an['id']}"]),
            ],
            gap_days=1,
        )
        ai_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân",
                    "pov": {"character": f"C-{an['id']}"},
                    "people": [
                        {"character": f"C-{an['id']}", "presence": "main", "now": "s1"},
                        {"character": f"C-{binh['id']}", "presence": "main", "outward": "im"},
                        {"character": f"C-{chi['id']}", "presence": "passing", "who": "người đưa thư"},
                    ],
                },
                {
                    "scene_index": 2,
                    "setting": "Phòng",
                    "pov": {"character": f"C-{an['id']}"},
                    "people": [
                        {"character": f"C-{an['id']}", "presence": "main", "now": "s2"},
                        {"character": f"C-{binh['id']}", "presence": "main", "outward": "gật"},
                        {"character": f"C-{chi['id']}", "presence": "main", "outward": "đứng chờ"},
                    ],
                },
                {
                    "scene_index": 3,
                    "setting": "Hồi tưởng sân cũ",
                    "pov": {"character": f"C-{binh['id']}"},
                    "people": [
                        {"character": f"C-{binh['id']}", "presence": "main", "now": "s3"},
                        {"character": f"C-{an['id']}", "presence": "main", "outward": "cười"},
                    ],
                },
            ],
        }
        rendered = render_brief_text(ai_brief, conn, int(ch2["id"]), outline)
        sec1 = rendered.split("CẢNH 1 — ", 1)[1].split("\n\nCẢNH 2 — ", 1)[0]
        sec2 = rendered.split("CẢNH 2 — ", 1)[1].split("\n\nCẢNH 3 — ", 1)[0]
        sec3 = rendered.split("CẢNH 3 — ", 1)[1]

        # Cảnh 1: An có always+pov_only+now_text+Tình trạng(ngày 10); Bình có always; Chi ghé qua chưa có always; Quan hệ ngày 10
        assert "HỒ SƠ AN IDENTITY" in sec1 and "NỘI TÂM AN POV" in sec1 and "NOW TEXT AN" in sec1
        assert "Căng thẳng ngày 10" in sec1
        assert "HỒ SƠ BÌNH IDENTITY" in sec1 and "NỘI TÂM BÌNH POV" not in sec1
        assert "HỒ SƠ CHI IDENTITY" not in sec1 and "Là ai: người đưa thư" in sec1
        assert "Quan hệ:" in sec1 and "Rạn nứt ngày 10" in sec1

        # Cảnh 2: An và Bình cùng ngày không chép lặp hồ sơ và Quan hệ; Chi từ passing -> main nên cảnh 2 mới in always của Chi
        assert "HỒ SƠ AN IDENTITY" not in sec2 and "NỘI TÂM AN POV" not in sec2
        assert "NOW TEXT AN" not in sec2 and "Căng thẳng ngày 10" not in sec2
        assert "HỒ SƠ BÌNH IDENTITY" not in sec2
        assert "Quan hệ:" not in sec2
        assert "HỒ SƠ CHI IDENTITY" in sec2 and "VỐN SỐNG CHI" in sec2

        # Cảnh 3 (hồi tưởng ngày 2, POV đổi sang Bình):
        # Bình đã in always ở Cảnh 1 nên không lặp; cảnh 3 in thêm pov_only + Con người lúc này + Tình trạng của Bình;
        # Quan hệ (An-Bình) ở ngày 2 khác ngày 10 nên in lại!
        assert "HỒ SƠ BÌNH IDENTITY" not in sec3
        assert "NỘI TÂM BÌNH POV" in sec3
        assert "NOW TEXT BÌNH" in sec3
        assert "Tình trạng hiện tại: Tâm trạng: Tỉnh táo hồi tưởng" in sec3
        assert "HỒ SƠ AN IDENTITY" not in sec3
        assert "Quan hệ:" in sec3 and "Thân thiết ngày 2" in sec3
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Tiêu chí 8: Trần bản giao brief_text_chars không tính và không cắt hồ sơ nguyên văn
# ---------------------------------------------------------------------------


def test_f4_7_b4_budget_excludes_verbatim_cards_and_relations(tmp_path: Path) -> None:
    """Hồ sơ nguyên văn rất dài không tính vào brief_text_chars và không bị cắt khi B4 cắt callbacks/background/setting."""
    conn = open_database(tmp_path / "f4_7.db")
    try:
        book_id = int(create_book(conn, "Sách trần B4 F4")["id"])
        huge_id = "I" * 28000
        huge_voice = "V" * 28000
        huge_inner = "N" * 28000
        huge_pair = "Q" * 10000
        an = create_character(
            conn,
            book_id,
            {
                "name": "An",
                "tier": "main",
                "core_json": {
                    "identity": huge_id,
                    "knowledge_voice": huge_voice,
                    "inner_nature": huge_inner,
                },
            },
        )
        binh = create_character(
            conn,
            book_id,
            {"name": "Bình", "tier": "main", "core_json": {"identity": "Bình " + ("B" * 20000)}},
        )
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": an["id"],
                "second_character_id": binh["id"],
                "shared_history": huge_pair,
            },
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        conn.execute(
            "INSERT INTO story_event (book_id, chapter_id, story_day, day_certainty, time_of_day, content, character_ids, importance, deleted, scene_index, kind, quote, importance_source, pinned) "
            "VALUES (?, ?, 1, 'exact', 'morning', 'Sự kiện nền', ?, 3, 0, 1, 'action', 'trích', 'derived', 1)",
            (book_id, ch1["id"], json.dumps([an["id"], binh["id"]])),
        )
        ev_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.commit()
        update_setting_profile(conn, book_id, {"pov_character_id": an["id"]})

        ol = _make_outline([_make_scene(1, pov=f"C-{an['id']}", present=[f"C-{an['id']}", f"C-{binh['id']}"])])
        _seed_plan(conn, int(ch2["id"]), ol)

        ai_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": " ".join(["s" * 9] * 120),
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": " ".join(["b" * 9] * 120),
                    "people": [
                        {"character": f"C-{an['id']}", "presence": "main", "now": "p" * 47000},
                        {"character": f"C-{binh['id']}", "presence": "main", "outward": "im lặng"},
                    ],
                    "callbacks": [{"id": f"E-{ev_id}", "how": "c" * 1000}],
                    "beats_plan": [],
                }
            ],
            "used_ids": [f"E-{ev_id}"],
        }
        transport, _ = _make_queued_transport([{"content": json.dumps(ai_brief, ensure_ascii=False)}])
        saved = run_brief(conn, int(ch2["id"]), config=_TEST_AI_CONFIG, transport=transport)
        assert _count_brief_text_chars(saved) <= 48000
        assert saved["scenes"][0]["callbacks"] == []
        assert saved["scenes"][0]["background"] == ""

        plan = get_chapter_plan(conn, int(ch2["id"]))
        assert plan is not None and plan["brief_text"]
        assert huge_id in plan["brief_text"]
        assert huge_voice in plan["brief_text"]
        assert huge_inner in plan["brief_text"]
        assert huge_pair in plan["brief_text"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Tiêu chí 9 + Mục 9 câu 4b: Lối lùi (tắt brief_enabled & brief lỗi 2 lần)
# ---------------------------------------------------------------------------


def test_f4_8_fallback_brief_v6_rules_disabled_and_double_fail(tmp_path: Path) -> None:
    """Lối lùi: mọi người là main, inner_nature chỉ POV, looks 3 loại đầu cho non-POV, wants chỉ từ goal, đủ cặp ở Quan hệ."""
    conn = open_database(tmp_path / "f4_8.db")
    try:
        book_id = int(create_book(conn, "Sách lối lùi F4")["id"])
        an = create_character(
            conn,
            book_id,
            {
                "name": "An",
                "tier": "main",
                "core_json": {
                    "identity": "An POV",
                    "knowledge_voice": "Giọng An always",
                    "inner_nature": "Nội tâm An chỉ POV nhận",
                    "appearance": "Diện mạo An",
                },
            },
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "support",
                "core_json": {
                    "identity": "Bình non-POV",
                    "knowledge_voice": "Giọng Bình always",
                    "inner_nature": "NỘI TÂM BÌNH KHÔNG ĐƯỢC LỘ",
                    "appearance": "Câu đầu Bình. Câu hai bỏ.",
                },
            },
        )
        hoa = create_character(
            conn,
            book_id,
            {
                "name": "Hoa",
                "tier": "main",
                "core_json": {
                    "identity": "Hoa đã tả gần đây",
                    "appearance": "Ngoại hình Hoa không lặp ở lối lùi.",
                },
            },
        )
        khach = create_character(
            conn,
            book_id,
            {
                "name": "Khách",
                "tier": "extra",
                "core_json": {"snapshot": "Khách qua đường mặc áo nâu"},
            },
        )
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": an["id"],
                "second_character_id": binh["id"],
                "shared_history": "Quen ở chợ huyện.",
            },
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        del ch1
        conn.execute("UPDATE character SET last_seen_chapter_number = NULL WHERE id = ?", (binh["id"],))
        conn.execute("UPDATE character SET last_seen_chapter_number = 1 WHERE id = ?", (hoa["id"],))
        conn.commit()
        create_state_row(conn, book_id, {"subject_character_id": binh["id"], "attr_key": "mood", "value": "Vui vẻ"})
        create_character_goal(conn, an["id"], {"content": "Tìm bản thảo"})

        update_setting_profile(conn, book_id, {"pov_character_id": an["id"]})
        ol = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{an['id']}",
                    present=[f"C-{an['id']}", f"C-{binh['id']}", f"C-{hoa['id']}", f"C-{khach['id']}"],
                    beats=[
                        make_beat("An gặp mọi người.", actors=[f"C-{an['id']}"]),
                        make_beat("Bình chào hỏi.", actors=[f"C-{binh['id']}"]),
                    ],
                ),
                _make_scene(
                    2,
                    pov=f"C-{an['id']}",
                    present=[f"C-{an['id']}", f"C-{binh['id']}"],
                    beats=[
                        make_beat("An hỏi lại chuyện sổ.", actors=[f"C-{an['id']}"]),
                        make_beat("Bình gật đầu.", actors=[f"C-{binh['id']}"]),
                    ],
                ),
            ]
        )

        # Kiểm trực tiếp build_fallback_brief + render_brief_text
        fb = build_fallback_brief(conn, int(ch2["id"]), ol)
        by_cid = {p["character"]: p for p in fb["scenes"][0]["people"]}
        assert all(p["presence"] == "main" for p in fb["scenes"][0]["people"])
        for p in fb["scenes"][0]["people"]:
            for empty_k in ("voice", "outward", "pressure", "grasp", "past", "who"):
                assert p[empty_k] == ""
            assert "trait_in_scene" not in p
        assert by_cid[f"C-{an['id']}"]["wants"]["what"] == "Tìm bản thảo"
        assert by_cid[f"C-{binh['id']}"]["wants"]["what"] == ""  # không có goal -> rỗng
        assert by_cid[f"C-{binh['id']}"]["now"] == "Tâm trạng: Vui vẻ"
        assert by_cid[f"C-{binh['id']}"]["looks"] == "(lần đầu xuất hiện) Câu đầu Bình."
        assert by_cid[f"C-{hoa['id']}"]["looks"] == ""  # đã tả gần đây -> rỗng
        assert by_cid[f"C-{khach['id']}"]["looks"] == ""

        txt = render_brief_text(fb, conn, int(ch2["id"]), ol)
        assert "Nội tâm An chỉ POV nhận" in txt
        assert "NỘI TÂM BÌNH KHÔNG ĐƯỢC LỘ" not in txt
        assert "Quan hệ:\n  - An và Bình: Quen ở chợ huyện." in txt
        assert "Hộp ba ý: Khách qua đường mặc áo nâu" in txt
        assert "(ghé qua)" not in txt

        # Ca brief lỗi 2 lần (khi đã duyệt ol) -> rơi về đúng cùng lối lùi bản 6
        _seed_plan(conn, int(ch2["id"]), ol)
        update_preset(conn, book_id, {"brief_enabled": True})
        t_fail2, _ = _make_queued_transport(
            [{"content": "hỏng 1"}, {"content": "hỏng 2"}]
        )
        fb_after_fail = run_brief(conn, int(ch2["id"]), config=_TEST_AI_CONFIG, transport=t_fail2)
        assert fb_after_fail == fb

        # Ca tắt brief_enabled -> chạy approve_outline dùng lối lùi bản 6
        update_preset(conn, book_id, {"brief_enabled": False, "auto_refine": False, "update_state_enabled": False})
        t_off, _ = _make_queued_transport(
            [
                {"content": json.dumps(ol, ensure_ascii=False)},
                {"content": "Bản nháp ch2."},
                {
                    "content": json.dumps(
                        {
                            "scenes": [
                                {
                                    "scene_index": 1,
                                    "location": "Phòng khách",
                                    "time_of_day": "morning",
                                    "time_expr": {"text": "sáng", "anchor": "previous_chapter", "offset_days": 0, "certainty": "exact"},
                                    "present": [{"character": f"C-{an['id']}", "mode": "active"}],
                                    "summary": "An gặp mọi người.",
                                },
                                {
                                    "scene_index": 2,
                                    "location": "Phòng khách",
                                    "time_of_day": "morning",
                                    "time_expr": {"text": "sáng", "anchor": "previous_scene", "offset_days": 0, "certainty": "exact"},
                                    "present": [{"character": f"C-{an['id']}", "mode": "active"}],
                                    "summary": "An hỏi chuyện sổ.",
                                },
                            ],
                            "events": [],
                            "chapter_summary": ("An tìm bản thảo ở phòng khách cùng Bình, Hoa và Khách vào buổi sáng. " * 6).strip(),
                            "one_line": "An gặp mọi người.",
                            "new_names": [],
                            "ends_at": {"location": "Phòng khách", "hanging": "Chưa xong."},
                        },
                        ensure_ascii=False,
                    )
                },
            ]
        )
        r_off = create_writing_run(conn, int(ch2["id"]), "Hướng tắt", config=_TEST_AI_CONFIG, transport=t_off)
        done_off = approve_outline(conn, r_off["id"], ol, config=_TEST_AI_CONFIG, transport=t_off)
        assert done_off["status"] == "done"
        draft_step_off = next(
            s for s in list_writing_steps(conn, chapter_id=int(ch2["id"])) if s["role"] == "draft"
        )
        assert get_writing_step(conn, draft_step_off["id"])["input_json"]["messages"][0]["role"] == "system"
        sent_off = get_writing_step(conn, draft_step_off["id"])["input_json"]["messages"][1]["content"]
        assert "Nội tâm An chỉ POV nhận" in sent_off
        assert "NỘI TÂM BÌNH KHÔNG ĐƯỢC LỘ" not in sent_off
    finally:
        conn.close()
