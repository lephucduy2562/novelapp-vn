"""Bộ kiểm thử GĐ5 5.3: vai sửa văn cả chương (refine), bốn chốt C1-C4 và API sửa văn."""

from __future__ import annotations

import json
from pathlib import Path
import random
import re
import unicodedata

from fastapi.testclient import TestClient
import httpx
import pytest

from app.ai_gateway import AIGatewayError
from app.config import save_config
from app.main import create_app
from app.pipeline import (
    REFINE_MAX_WORD_RATIO,
    REFINE_MIN_OUTPUT_TOKENS,
    REFINE_MIN_PARAGRAPH_RATIO,
    REFINE_MIN_WORD_RATIO,
    REFINE_SHORT_MIN_CONTENT_RATIO,
    REFINE_SHORT_MIN_WORD_RATIO,
    VALID_WRITING_RUN_STATUSES,
    approve_outline,
    build_refine_input,
    build_refine_prompt,
    check_refine_gates,
    create_writing_run,
    list_role_prompts,
    load_prompt_file,
    recover_writing_runs,
    resume_writing_run,
    run_refine,
    run_refine_step,
    split_refine_output,
    stop_writing_run,
)
from app.pipeline.refine import (
    _HANDBOOK_EXAMPLES,
    _REFINE_RETRY_PROMPT,
    _REFINE_TASK_PROMPT,
    _format_findings_block,
)
from app.pipeline.writing_run import WritingRunStateError
from app.preset import AVAILABLE_SWITCHES, get_effective_preset, update_preset
from app.repetition_check import get_chapter_stat
from app.storage import (
    create_book,
    create_chapter,
    create_finding,
    get_chapter,
    get_chapter_version,
    list_chapter_versions,
    list_findings,
    open_database,
    save_chapter_content,
    update_finding_status,
)
from app.style_check import check_chapter_version
from app.world import (
    create_character,
    create_lore_entry,
    list_state_rows,
    list_story_events,
    update_setting_profile,
)
from tests.beats_helpers import make_beat
from tests.design_doc_helpers import read_design_doc

_REPO_ROOT = Path(__file__).resolve().parent.parent

_TEST_AI_CONFIG = {
    "connection": {
        "first_token_timeout_s": 10,
        "stream_gap_timeout_s": 10,
        "retry_count": 0,
    },
    "defaults": {
        "chat_model": "gpt-test-16k",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "mock-openai",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-test-1234",
        }
    ],
    "model": [
        {
            "name": "gpt-test-16k",
            "provider": "mock-openai",
            "max_output_tokens": 16000,
        },
        {
            "name": "gpt-test-8k",
            "provider": "mock-openai",
            "max_output_tokens": 8192,
        },
    ],
}


def _detect_role_from_prompt(prompt_text: str) -> str:
    if "Bạn là người lập dàn ý" in prompt_text:
        return "outline"
    if "Bạn là trợ lý của tác giả." in prompt_text:
        return "brief"
    if "Bạn là người viết tiểu thuyết" in prompt_text:
        return "draft"
    if "Bạn nhận một chương truyện vừa viết xong" in prompt_text:
        return "refine"
    if "Bạn là người ghi biên niên" in prompt_text:
        return "summarize"
    if "Bạn là người giữ sổ" in prompt_text:
        return "update_state"
    raise AssertionError(f"Không nhận diện được vai từ prompt: {prompt_text[:100]!r}")


def _make_sample_outline(char_ref: str) -> dict:
    return {
        "chapter_goal": "Lan mở cửa quán và nói chuyện với khách quen.",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": "Ngày mở đầu"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Quán Trà Cũ",
                "pov": char_ref,
                "present": [char_ref],
                "purpose": "Bắt đầu ngày mới ở quán.",
                "beats": [
                    make_beat(
                        "Lan dọn bàn gỗ và pha ấm trà sớm trong lúc chờ người tới.",
                        actors=[char_ref],
                        because="Quán sắp mở cửa.",
                    )
                ],
            }
        ],
        "ends_on": {"kind": "dở dang", "text": "Tiếng chuông cửa vang lên."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _build_clean_chapter(char_name: str = "Lan", place_name: str = "Quán Trà Cũ") -> str:
    return (
        f"Sáng sớm, {char_name} mở hai cánh cửa gỗ của {place_name} cho nắng tràn qua bậc thềm. "
        f"Cô đặt ấm đất lên bếp than, chờ nước sôi lục bục rồi mới rót ra chén sứ.\n\n"
        f"“Hôm nay khách tới sớm quá nhỉ,” {char_name} lẩm bẩm khi nghe tiếng dép lẹp kẹp ngoài ngõ. "
        f"Trên bàn còn đúng 2 tờ giấy biên nhận cũ và 15 đồng bạc lẻ xếp gọn bên lọ hoa.\n\n"
        f"*{char_name} nghĩ thầm lát nữa phải kiểm lại hũ chè trước trưa.*\n\n"
        "> Nhắn giúp bà Hai: chiều nay lấy hàng ở bến đò lúc 4 giờ.\n\n"
        "[Điểm dừng giữa cảnh]\n\n"
        "***\n\n"
        f"Giữa sân {place_name}, chiếc ghế tre cũ khẽ cọt kẹt khi {char_name} ngồi xuống hong nắng. "
        "“Cứ để ấm trà ở đây cho nóng,” cô nói với sang hiên nhà bên cạnh."
    )


def _make_role_transport(
    *,
    outline_obj: dict,
    draft_text: str,
    refine_replies: list[dict] | None = None,
    summary_text_builder=None,
) -> tuple[httpx.MockTransport, list[dict]]:
    calls: list[dict] = []
    refine_queue = list(refine_replies or [{"text": draft_text, "finish_reason": "stop"}])

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        messages = body.get("messages") or []
        first_prompt = str(messages[0].get("content") or "") if messages else ""
        role = _detect_role_from_prompt(first_prompt)
        calls.append({"role": role, "messages": messages, "body": body})

        finish_reason = "stop"
        if role == "outline":
            content = json.dumps(outline_obj, ensure_ascii=False)
        elif role == "brief":
            content = json.dumps({}, ensure_ascii=False)
        elif role == "draft":
            content = draft_text
        elif role == "refine":
            if not refine_queue:
                raise AssertionError("Hết câu trả lời cho vai refine.")
            item = refine_queue.pop(0)
            content = str(item["text"])
            finish_reason = str(item.get("finish_reason", "stop"))
        elif role == "summarize":
            if summary_text_builder is not None:
                content = summary_text_builder(first_prompt)
            else:
                char_match = re.search(r"\bC-\d+\b", first_prompt)
                cref = char_match.group(0) if char_match else "C-1"
                content = json.dumps(
                    {
                        "scenes": [
                            {
                                "scene_index": 1,
                                "location": "Quán Trà Cũ",
                                "time_of_day": "morning",
                                "time_expr": {
                                    "text": "sáng sớm",
                                    "anchor": "previous_scene",
                                    "offset_days": 0,
                                    "certainty": "exact",
                                },
                                "present": [{"character": cref, "mode": "active"}],
                                "summary": "Lan mở quán và pha trà buổi sáng.",
                            }
                        ],
                        "events": [
                            {
                                "scene_index": 1,
                                "content": "Lan dọn quán buổi sáng.",
                                "participants": [cref],
                                "kind": "action",
                                "quote": "Cô đặt ấm đất lên bếp than",
                            }
                        ],
                        "chapter_summary": "Lan mở cửa quán trà buổi sáng và chuẩn bị đón khách.",
                        "one_line": "Lan mở quán buổi sáng.",
                        "new_names": [],
                        "ends_at": {"location": "Quán Trà Cũ", "hanging": "Chờ khách vào."},
                    },
                    ensure_ascii=False,
                )
        else:
            content = json.dumps(
                {
                    "review": "Ổn.",
                    "state_changes": [],
                    "relation_changes": [],
                    "goal_changes": [],
                },
                ensure_ascii=False,
            )

        if body.get("stream"):
            chunk_json = json.dumps(
                {
                    "choices": [{"delta": {"content": content}, "finish_reason": finish_reason}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 50},
                },
                ensure_ascii=False,
            )
            return httpx.Response(
                200,
                content=f"data: {chunk_json}\n\ndata: [DONE]\n\n".encode("utf-8"),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": content}, "finish_reason": finish_reason}
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            },
        )

    return httpx.MockTransport(_handler), calls


def _seed_book_with_chapter(tmp_path: Path, name: str = "db.sqlite"):
    db_path = tmp_path / name
    conn = open_database(db_path)
    book = create_book(conn, "Truyện thử sửa văn")
    lan = create_character(
        conn,
        book["id"],
        {
            "name": "Lan",
            "tier": "main",
            "core_json": {
                "identity": "Chủ quán trà 24 tuổi.",
                "knowledge_voice": "Ăn nói mộc mạc, rành pha chế trà truyền thống.",
            },
        },
    )
    create_lore_entry(conn, book["id"], {"title": "Quán Trà Cũ", "content": "Quán đầu ngõ."})
    chap = create_chapter(conn, book["id"], "Chương mở")
    return db_path, conn, book, lan, chap


def test_refine_prompts_handbook_changelog_and_switches():
    """Tiêu chí 5.12 & 5.8 A8/A10: nguyên văn refine.md v4, style_handbook.md v4, kho 18 ví dụ, CHANGELOG, công tắc."""
    refine_text, refine_ver = load_prompt_file("refine.md")
    assert refine_ver == 4

    hb_text, hb_ver = load_prompt_file("style_handbook.md")
    assert hb_ver == 4

    all_pairs = [p for pairs in _HANDBOOK_EXAMPLES.values() for p in pairs]
    assert len(all_pairs) == 18

    changelog_text = (_REPO_ROOT / "app" / "pipeline" / "prompts" / "CHANGELOG.md").read_text(
        encoding="utf-8"
    )
    assert "refine.md · phiên bản 4" in changelog_text
    assert "refine_patch.md · phiên bản 1" in changelog_text
    assert "style_handbook.md · phiên bản 4" in changelog_text
    assert "refine" in list_role_prompts()
    assert "auto_refine" in AVAILABLE_SWITCHES
    assert "refining" in VALID_WRITING_RUN_STATUSES

    presets_js = (_REPO_ROOT / "web" / "js" / "presets.js").read_text(encoding="utf-8")
    # 8b.9a (5.5.2): màn Cách viết chỉ hiện 3 công tắc đã nối + chọn Cách sửa văn (chapter / patch)
    assert '"auto_refine"' in presets_js
    assert '"brief_enabled"' in presets_js
    assert '"update_state_enabled"' in presets_js
    assert '"refine_unit"' in presets_js

    # So nguyên văn với bản thiết kế, để cuối vì máy khác có thể không có bản ấy
    ref08_lines = read_design_doc("08_LOI_DAN_CAC_VAI.md").splitlines()
    ref08_lines = ref08_lines[next(i for i, line in enumerate(ref08_lines) if line.startswith("## 5. ")) :]
    expected_refine = unicodedata.normalize("NFC", "\n".join(ref08_lines[19:51]))
    expected_task = unicodedata.normalize("NFC", "\n".join(ref08_lines[56:58]))
    expected_retry = unicodedata.normalize("NFC", ref08_lines[63])
    assert refine_text == expected_refine
    assert _REFINE_TASK_PROMPT == expected_task
    assert _REFINE_RETRY_PROMPT == expected_retry

    ref06_lines = read_design_doc("06_SO_TAY_VAN_PHONG.md").splitlines()
    expected_hb = unicodedata.normalize("NFC", "\n".join(ref06_lines[53:146]))
    assert hb_text == expected_hb

    # Kiểm tra 18 cặp ví dụ trong 07_BANG_LUAT_MAY.md §9
    ref07_text = read_design_doc("07_BANG_LUAT_MAY.md")
    for pair in all_pairs:
        assert pair in ref07_text


def test_refine_pass_first_attempt_and_sql_logs(tmp_path: Path):
    """Tiêu chí 5.2: đạt chốt ngay lần đầu, summarize nhận bản mới, 2 hàng chapter_stat, SQL nhật ký."""
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "pass1.db")
    try:
        update_preset(conn, book["id"], {"brief_enabled": False})
        char_ref = f"C-{lan['id']}"
        outline_obj = _make_sample_outline(char_ref)
        draft_text = (
            _build_clean_chapter()
            + "\n\nHơn thế nữa, Lan thấy chiếc ấm có vết nứt mờ bên quai."
        )
        refined_text = _build_clean_chapter().replace(
            "chờ nước sôi lục bục rồi mới rót ra chén sứ.",
            "đợi nước sôi lục bục mới rót chén sứ.",
        ) + "\n\nLan liếc chiếc ấm có vết nứt mờ bên quai."

        transport, calls = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[{"text": refined_text, "finish_reason": "stop"}],
        )
        run = create_writing_run(
            conn, chap["id"], "Mở quán sáng", config=_TEST_AI_CONFIG, transport=transport
        )
        done = approve_outline(
            conn, run["id"], outline_obj, config=_TEST_AI_CONFIG, transport=transport
        )
        assert done["status"] == "done"

        ch_after = get_chapter(conn, chap["id"])
        assert ch_after is not None
        draft_cv_id = done["draft_chapter_version_id"]
        refine_cv_id = ch_after["current_chapter_version_id"]
        assert draft_cv_id is not None and refine_cv_id != draft_cv_id

        draft_ver = get_chapter_version(conn, draft_cv_id)
        refine_ver = get_chapter_version(conn, refine_cv_id)
        assert draft_ver is not None and draft_ver["source"] == "ai_draft"
        assert refine_ver is not None and refine_ver["source"] == "ai_refine"
        assert refine_ver["content"] == unicodedata.normalize("NFC", refined_text)

        # summarize nhận chữ bản ai_refine, không nhận chữ bản nháp
        summarize_calls = [c for c in calls if c["role"] == "summarize"]
        assert len(summarize_calls) == 1
        sum_prompt = summarize_calls[0]["messages"][1]["content"]
        assert "đợi nước sôi lục bục mới rót chén sứ." in sum_prompt
        assert "Hơn thế nữa" not in sum_prompt

        # chapter_stat có 2 hàng (nháp và cuối)
        draft_stat = get_chapter_stat(conn, draft_cv_id)
        refine_stat = get_chapter_stat(conn, refine_cv_id)
        assert draft_stat is not None and refine_stat is not None
        assert draft_stat["block_per_1000"] > refine_stat["block_per_1000"]

        # Đọc nhật ký bằng SQL trên writing_step
        row = conn.execute(
            "SELECT "
            "json_extract(prompt_version, '$.\"refine.md\"') AS pv_refine, "
            "json_extract(prompt_version, '$.\"style_handbook.md\"') AS pv_hb, "
            "json_extract(switches_json, '$.auto_refine') AS sw_auto, "
            "json_extract(gate_results_json, '$[0].result') AS gate_result, "
            "json_extract(gate_results_json, '$[0].gates.C1.passed') AS c1_pass, "
            "json_extract(gate_results_json, '$[0].gates.C2.passed') AS c2_pass, "
            "json_extract(gate_results_json, '$[0].gates.C3.passed') AS c3_pass, "
            "json_extract(gate_results_json, '$[0].gates.C4.passed') AS c4_pass, "
            "json_extract(gate_results_json, '$[0].draft_rates.block_per_1000') AS d_blk, "
            "json_extract(gate_results_json, '$[0].final_rates.block_per_1000') AS f_blk, "
            "json_extract(gate_results_json, '$[0].handbook_examples.vi_du_loi_ke') AS ex_lk "
            "FROM writing_step WHERE writing_run_id = ? AND role = 'refine'",
            (run["id"],),
        ).fetchone()
        assert row is not None
        assert row["pv_refine"] == 4
        assert row["pv_hb"] == 4
        assert row["sw_auto"] == 1
        assert row["gate_result"] == "passed"
        assert (row["c1_pass"], row["c2_pass"], row["c3_pass"], row["c4_pass"]) == (1, 1, 1, 1)
        assert float(row["d_blk"]) == draft_stat["block_per_1000"]
        assert float(row["f_blk"]) == refine_stat["block_per_1000"]
        assert str(row["ex_lk"]) in _HANDBOOK_EXAMPLES["vi_du_loi_ke"]
    finally:
        conn.close()


@pytest.mark.parametrize(
    "gate_case,bad_builder,expected_code,expected_reason_substr",
    [
        (
            "C1",
            lambda clean: "Sáng sớm, Lan mở cửa Quán Trà Cũ đón 2 người và 15 đồng rồi dọn hàng.",
            "RF1",
            "85%",
        ),
        (
            "C2",
            lambda clean: clean.replace("15 đồng", "hai mươi đồng"),
            "RF2",
            "15",
        ),
        (
            "C3",
            lambda clean: clean.replace("\n***\n", "\n---\n"),
            "RF3",
            "***",
        ),
        (
            "C4",
            lambda clean: clean + "\n\nHơn thế nữa, cô quên khóa cổng sau trước khi vào bếp.",
            "RF4",
            "lỗi ưu tiên sửa",
        ),
    ],
)
def test_refine_retry_once_on_each_gate_c1_to_c4(
    tmp_path: Path,
    gate_case: str,
    bad_builder,
    expected_code: str,
    expected_reason_substr: str,
):
    """Tiêu chí 5.3: trượt từng chốt C1, C2, C3, C4 một lần rồi đạt ở lần gọi lại."""
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, f"retry_{gate_case}.db")
    try:
        update_preset(conn, book["id"], {"brief_enabled": False})
        char_ref = f"C-{lan['id']}"
        outline_obj = _make_sample_outline(char_ref)
        draft_text = _build_clean_chapter()
        bad_text = bad_builder(draft_text)

        transport, calls = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[
                {"text": bad_text, "finish_reason": "stop"},
                {"text": draft_text, "finish_reason": "stop"},
            ],
        )
        run = create_writing_run(
            conn, chap["id"], "Thử chốt", config=_TEST_AI_CONFIG, transport=transport
        )
        done = approve_outline(
            conn, run["id"], outline_obj, config=_TEST_AI_CONFIG, transport=transport
        )
        assert done["status"] == "done"

        refine_calls = [c for c in calls if c["role"] == "refine"]
        assert len(refine_calls) == 2

        prompt2 = refine_calls[1]["messages"][1]["content"]
        assert "Bản sửa trước của bạn không dùng được vì:" in prompt2
        assert expected_reason_substr in prompt2
        retry_pos = prompt2.index("Bản sửa trước của bạn không dùng được vì:")
        task_pos = prompt2.index(_REFINE_TASK_PROMPT)
        assert retry_pos < task_pos

        # Không còn bản ai_refine nào của lần hỏng
        versions = list_chapter_versions(conn, chap["id"])
        ai_refine_vers = [v for v in versions if v["source"] == "ai_refine"]
        assert len(ai_refine_vers) == 1

        steps = conn.execute(
            "SELECT gate_results_json FROM writing_step "
            "WHERE writing_run_id = ? AND role = 'refine' ORDER BY id ASC",
            (run["id"],),
        ).fetchall()
        assert len(steps) == 2
        g1 = json.loads(steps[0]["gate_results_json"])[0]
        g2 = json.loads(steps[1]["gate_results_json"])[0]
        assert g1["result"] == "retried"
        assert any(err["code"] == expected_code for err in g1["errors"])
        assert g2["result"] == "retried"
        assert g2["errors"] == []
        # Cùng 6 cặp ví dụ ở cả hai lần gọi
        assert g1["handbook_examples"] == g2["handbook_examples"]
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("kept_words", "drop_paragraph", "drop_dialogue", "passes"),
    [
        (15, False, False, True),
        (14, False, False, True),
        (13, False, False, False),
        (15, True, False, False),
        (15, False, True, False),
        (20, True, False, True),
        # Đủ 72% số chữ, chỉ thiếu đoạn (18/20)
        (16, True, False, False),
    ],
)
def test_refine_c1_allows_seventy_percent_only_when_content_is_kept(
    tmp_path: Path, kept_words: int, drop_paragraph: bool, drop_dialogue: bool, passes: bool
) -> None:
    """Q274: dưới 85% chỉ đạt khi còn từ 70% số chữ, đủ 95% số đoạn và 95% số lời thoại."""
    _, conn, _book, _lan, chap = _seed_book_with_chapter(tmp_path, "short.db")
    try:
        def _chapter(words: int, paragraphs: int, dialogues: int) -> str:
            told = ["mưa " * (words - 1) + "rơi."] * (paragraphs - dialogues)
            said = ["“" + "đi " * (words - 1) + "thôi.”"] * dialogues
            return "\n\n".join(told + said)

        draft = _chapter(20, 20, 10)
        paragraphs = 18 if drop_paragraph else 20
        refined = _chapter(kept_words, paragraphs, 9 if drop_dialogue else 10)
        gate = check_refine_gates(conn, chap["id"], draft, refined)["gates"]["C1"]
        assert gate["passed"] is passes, gate
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("dash", "kept_words", "passes"),
    [
        # Bản nháp không có lời thoại nào: đủ đoạn thì được ngắn tới 70%
        ("", 15, True),
        ("", 13, False),
        # Lời thoại gạch đầu dòng không đếm được nên giữ mức 85%
        ("— ", 15, False),
        ("—", 15, False),
        ("- ", 15, False),
        ("— ", 17, True),
    ],
)
def test_refine_c1_without_quoted_dialogue(
    tmp_path: Path, dash: str, kept_words: int, passes: bool
) -> None:
    """Q274: bản nháp chỉ có lời kể vẫn được ngắn tới 70%; có thoại gạch đầu dòng thì không."""
    _, conn, _book, _lan, chap = _seed_book_with_chapter(tmp_path, "dash.db")
    try:
        def _chapter(words: int, mark: str) -> str:
            line = "mưa " * (words - 1) + "rơi."
            return "\n\n".join([line] * 10 + [mark + line] * 10)

        draft = _chapter(20, dash)
        gate = check_refine_gates(conn, chap["id"], draft, _chapter(kept_words, ""))["gates"]["C1"]
        assert gate["passed"] is passes, gate
    finally:
        conn.close()


def test_refine_c2_and_c3_edge_cases(tmp_path: Path):
    """Kiểm biên C2 (số có chấm/phẩy, số chữ, nhân vật mới, hoa/thường) và C3 (dung sai tối thiểu 1)."""
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "edge.db")
    try:
        create_character(
            conn,
            book["id"],
            {"name": "Minh Anh", "aliases": ["Anh"], "tier": "support"},
        )
        create_character(
            conn,
            book["id"],
            {"name": "Ông Thịnh", "aliases": ["thịnh"], "tier": "support"},
        )

        # (a) Số chữ & số có dấu chấm/phẩy & hoa thường danh xưng đầu: phải ĐẠT
        draft_a = (
            "Sáng sớm, Lan ngồi ở Quán Trà Cũ đếm 1.000 tờ giấy và 3,5 lạng chè cùng Ông Thịnh.\n"
            "“Cẩn thận nhé,” ông nói.\n"
            "“Dạ.” Lan đáp lời. Hai người lặng lẽ uống một chén trà.\n"
            "*Cô hơi mệt.*\n"
            "*Lát nữa còn dọn kho.*"
        )
        new_a = (
            "Sáng sớm, Lan ngồi ở quán Trà Cũ kiểm lại 1.000 tờ giấy và 3,5 lạng chè cùng ông Thịnh.\n"
            "“Cẩn thận đấy nhé,” ông bảo.\n"
            "“Dạ.” Lan đáp. Họ lặng lẽ nhấp chén trà nóng.\n"
            "*Cô thấy hơi mệt.*\n"
            "*Lát nữa còn dọn kho sau.*\n"
            "*Không sao cả.*"
        )
        res_a = check_refine_gates(conn, chap["id"], draft_a, new_a)
        assert res_a["passed"] is True, res_a["errors"]

        # (b) "Anh" đầu câu không kích hoạt nhầm nhân vật "Minh Anh"
        new_b = (
            "Sáng sớm, Lan ngồi ở Quán Trà Cũ kiểm lại 1.000 tờ giấy và 3,5 lạng chè cùng Ông Thịnh.\n"
            "Anh đi qua ngõ nhỏ nhưng không ghé vào. “Cẩn thận nhé,” ông nói.\n"
            "“Dạ.” Lan đáp.\n"
            "*Cô hơi mệt.*\n"
            "*Lát nữa dọn kho.*"
        )
        res_b = check_refine_gates(conn, chap["id"], draft_a, new_b)
        assert res_b["gates"]["C2"]["passed"] is True, res_b["gates"]["C2"]

        # (c) Đưa nhân vật vắng mặt ở bản nháp ("Minh Anh") vào bản mới -> trượt C2
        new_c = new_a.replace("Họ lặng lẽ", "Lan và Minh Anh lặng lẽ")
        res_c = check_refine_gates(conn, chap["id"], draft_a, new_c)
        assert res_c["gates"]["C2"]["passed"] is False
        assert "Minh Anh" in res_c["gates"]["C2"]["unexpected_names"]

        # (d) Bản nháp không có *…* mà bản mới tự thêm -> trượt C3; dấu * lẻ -> trượt C3
        draft_no_thought = "Sáng sớm, Lan mở Quán Trà Cũ cùng Ông Thịnh.\n“Mời vào.” Lan nói."
        new_add_thought = (
            "Sáng sớm, Lan mở Quán Trà Cũ cùng Ông Thịnh.\n“Mời vào.” Lan nói.\n*Cô nghĩ thầm.*"
        )
        res_d1 = check_refine_gates(conn, chap["id"], draft_no_thought, new_add_thought)
        assert res_d1["gates"]["C3"]["passed"] is False

        new_broken_star = (
            "Sáng sớm, Lan mở Quán Trà Cũ cùng Ông Thịnh.\n“Mời vào.” Lan nói.\n*Cô nghĩ dở."
        )
        res_d2 = check_refine_gates(conn, chap["id"], draft_no_thought, new_broken_star)
        assert res_d2["gates"]["C3"]["passed"] is False
    finally:
        conn.close()


def test_refine_c3_preserves_valid_draft_unbalanced_lines_and_blocks_new_ones(tmp_path: Path):
    """Vòng sửa 1 (a): bản sửa giống hệt bản nháp qua 4 chốt dù nháp có thoại 2 đoạn, dấu \" lẻ, * lẻ; thêm dòng lệch mới trượt C3."""
    _, conn, _, _, chap = _seed_book_with_chapter(tmp_path, "c3_unbal.db")
    try:
        # 1. Thoại kéo dài hai đoạn
        draft_multi = (
            "Sáng sớm, Lan mở cửa Quán Trà Cũ đón khách.\n\n"
            "“Hôm nay tôi kể hết chuyện cũ ở bến đò,\n\n"
            "rồi sáng mai tính tiếp chuyện dọn kho.”"
        )
        res_multi = check_refine_gates(conn, chap["id"], draft_multi, draft_multi)
        assert res_multi["passed"] is True, res_multi["errors"]

        # 2. Dấu inch lẻ trên dòng (chữ không đổi nguyên bản)
        draft_inch = (
            "Sáng sớm, Lan mở cửa Quán Trà Cũ.\n\n"
            'Người khách cao 5\'6" bước qua bậc thềm rồi ngồi xuống ghế gỗ.'
        )
        res_inch = check_refine_gates(conn, chap["id"], draft_inch, draft_inch)
        assert res_inch["passed"] is True, res_inch["errors"]

        # 3. Dấu * lẻ trên dòng
        draft_star = (
            "Sáng sớm, Lan mở cửa Quán Trà Cũ.\n\n"
            "Trên bảng gỗ còn ghi phép tính 2 * 3 chưa kịp xóa."
        )
        res_star = check_refine_gates(conn, chap["id"], draft_star, draft_star)
        assert res_star["passed"] is True, res_star["errors"]

        # 4. Cả ba trường hợp trong cùng một bản nháp và bản sửa giữ nguyên -> qua đủ 4 chốt
        draft_all = (
            "Sáng sớm, Lan mở cửa Quán Trà Cũ đón khách quen.\n\n"
            "“Hôm nay tôi kể hết chuyện cũ ở bến đò,\n\n"
            "rồi sáng mai tính tiếp chuyện dọn kho.”\n\n"
            'Người khách cao 5\'6" bước qua bậc thềm, nhìn phép tính 2 * 3 trên bảng gỗ.'
        )
        res_all = check_refine_gates(conn, chap["id"], draft_all, draft_all)
        assert res_all["passed"] is True, res_all["errors"]

        # 5. Bản mới thêm một dòng ngoặc lệch mà bản nháp không có -> trượt C3 ở từng loại
        res_add_curly = check_refine_gates(
            conn,
            chap["id"],
            draft_multi,
            draft_multi + "\n\n“Câu mới thêm bị thiếu ngoặc đóng.",
        )
        assert res_add_curly["gates"]["C3"]["passed"] is False

        res_add_inch = check_refine_gates(
            conn,
            chap["id"],
            draft_inch,
            draft_inch + '\n\nThêm một dấu " lệch ở cuối dòng mới.',
        )
        assert res_add_inch["gates"]["C3"]["passed"] is False

        res_add_star = check_refine_gates(
            conn,
            chap["id"],
            draft_star,
            draft_star + "\n\n*Ý nghĩ mới thêm bị thiếu dấu sao.",
        )
        assert res_add_star["gates"]["C3"]["passed"] is False
    finally:
        conn.close()


def test_refine_findings_block_includes_matched_span_handles_none_and_deduplicates():
    """Vòng sửa 1 (b): khối Chỗ máy đã đánh dấu kèm «chữ bị bắt», giữ khuôn cũ khi thiếu vị trí, gộp dòng trùng hệt."""
    sent = "Lan đặt chén trà xuống rồi nhìn đầu ngón tay và đầu ngón tay bên cửa sổ."
    chapter_text = sent + "\n\nNgoài ngõ chỉ có tiếng gió thổi nhẹ qua hàng cau."

    idx_first_finger = sent.index("đầu ngón tay")
    idx_second_finger = sent.index("đầu ngón tay", idx_first_finger + 1)
    idx_window = sent.index("bên cửa sổ")

    rep_advice = "Cụm từ 3–6 âm tiết lặp ≥ 3 lần trong cùng chương."
    dup_one = {
        "source": "repetition",
        "rule_id": "CAM_005_CROSS_CHAPTER",
        "severity": "observe",
        "start_offset": idx_first_finger,
        "end_offset": idx_first_finger + len("đầu ngón tay"),
        "excerpt": sent,
        "advice": rep_advice,
    }
    dup_two = {
        "source": "repetition",
        "rule_id": "CAM_005_CROSS_CHAPTER",
        "severity": "observe",
        "start_offset": idx_second_finger,
        "end_offset": idx_second_finger + len("đầu ngón tay"),
        "excerpt": sent,
        "advice": rep_advice,
    }
    diff_span = {
        "source": "repetition",
        "rule_id": "CAM_005_CROSS_CHAPTER",
        "severity": "observe",
        "start_offset": idx_window,
        "end_offset": idx_window + len("bên cửa sổ"),
        "excerpt": sent,
        "advice": rep_advice,
    }
    no_pos = {
        "source": "repetition",
        "rule_id": "SOUND_EFFECT_REPEAT",
        "severity": "observe",
        "start_offset": None,
        "end_offset": None,
        "excerpt": "Lộp cộp",
        "advice": "Tiếng động lặp quá nhiều trong chương.",
    }

    block = _format_findings_block(
        chapter_text,
        [dup_one, dup_two, diff_span, no_pos],
    )
    body_lines = [line for line in block.splitlines() if line.startswith("- ") or line.startswith("  - ")]
    rule_lines = [line for line in body_lines if line.startswith("- ")]
    quote_lines = [line for line in body_lines if line.startswith("  - ")]
    # Gom theo 2 luật (nhãn [chỉ nhắc] cho cả hai luật lặp qua chương), mỗi luật 1 dòng mô tả;
    # hai phát hiện cùng câu trong cùng luật được gộp thành 1 dòng liệt kê đủ hai chữ bị bắt; cộng thêm "Lộp cộp" -> tổng 2 dòng câu con.
    assert len(rule_lines) == 2
    assert rule_lines[0].startswith(f"- [chỉ nhắc] {rep_advice} → ")
    assert rule_lines[1].startswith("- [chỉ nhắc] Tiếng động lặp quá nhiều trong chương. → ")
    assert len(quote_lines) == 2
    assert quote_lines[0] == f'  - "{sent}" («đầu ngón tay», «bên cửa sổ»)'
    assert quote_lines[1] == '  - "Lộp cộp"'
    assert "«" not in quote_lines[1]


def test_refine_fails_twice_keeps_draft_and_logs_unresolved(tmp_path: Path):
    """Tiêu chí 5.4: trượt hai lần giữ bản nháp, ghi một phát hiện refine, không gọi lần ba."""
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "fail2.db")
    try:
        update_preset(conn, book["id"], {"brief_enabled": False})
        char_ref = f"C-{lan['id']}"
        outline_obj = _make_sample_outline(char_ref)
        draft_text = _build_clean_chapter()
        bad_text = "Quá ngắn, mất hết nội dung."

        transport, calls = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[
                {"text": bad_text, "finish_reason": "stop"},
                {"text": bad_text, "finish_reason": "stop"},
            ],
        )
        run = create_writing_run(
            conn, chap["id"], "Thử trượt 2 lần", config=_TEST_AI_CONFIG, transport=transport
        )
        done = approve_outline(
            conn, run["id"], outline_obj, config=_TEST_AI_CONFIG, transport=transport
        )
        assert done["status"] == "done"

        refine_calls = [c for c in calls if c["role"] == "refine"]
        assert len(refine_calls) == 2

        versions = list_chapter_versions(conn, chap["id"])
        assert [v["source"] for v in versions] == ["ai_draft"]
        ch_after = get_chapter(conn, chap["id"])
        assert ch_after is not None
        assert ch_after["current_chapter_version_id"] == done["draft_chapter_version_id"]

        refine_findings = [
            f for f in list_findings(conn, chap["id"]) if f["source"] == "refine"
        ]
        assert len(refine_findings) == 1
        assert refine_findings[0]["rule_id"] == "REFINE_UNRESOLVED"
        assert refine_findings[0]["severity"] == "observe"
        assert "Chương chưa sửa được" in refine_findings[0]["advice"]

        summarize_calls = [c for c in calls if c["role"] == "summarize"]
        assert len(summarize_calls) == 1
        assert "bên lọ hoa" in summarize_calls[0]["messages"][1]["content"]
    finally:
        conn.close()


def test_refine_finish_reason_length_triggers_retry(tmp_path: Path):
    """Tiêu chí 5.5: bị cắt (finish_reason='length') ở lần đầu tính trượt và gọi lại."""
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "truncated.db")
    try:
        update_preset(conn, book["id"], {"brief_enabled": False})
        char_ref = f"C-{lan['id']}"
        outline_obj = _make_sample_outline(char_ref)
        draft_text = _build_clean_chapter()

        transport, calls = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[
                {"text": draft_text, "finish_reason": "length"},
                {"text": draft_text, "finish_reason": "stop"},
            ],
        )
        run = create_writing_run(
            conn, chap["id"], "Thử bị cắt", config=_TEST_AI_CONFIG, transport=transport
        )
        done = approve_outline(
            conn, run["id"], outline_obj, config=_TEST_AI_CONFIG, transport=transport
        )
        assert done["status"] == "done"

        refine_calls = [c for c in calls if c["role"] == "refine"]
        assert len(refine_calls) == 2
        assert "chạm trần token đầu ra" in refine_calls[1]["messages"][1]["content"]
    finally:
        conn.close()


def test_refine_notes_split_and_excluded_from_chapter_stat_rates(tmp_path: Path):
    """Tiêu chí 5.6: tách ===GHI CHÚ=== với 3 nhãn + 1 dòng không nhãn, không cộng vào số/1000 chữ."""
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "notes.db")
    try:
        draft_text = _build_clean_chapter()
        save_chapter_content(conn, chap["id"], draft_text, source="ai_draft")

        raw_with_notes = (
            draft_text
            + "\n\n===GHI CHÚ===\n"
            + "- [đã sửa - vụn] Đổi ấm nước đặt trên bàn sang bếp than cho khớp đoạn trước.\n"
            + "[đã sửa - lớn] Sai ở đoạn hai: bản nháp viết Lan cầm khóa cổng, đã đổi thành mở chốt gỗ.\n"
            + "[chưa sửa] Lan vẫn nhắc chuyện lá thư mà chưa thấy cảnh nhận thư.\n"
            + "Cần xem lại ánh sáng buổi sáng trong cảnh một."
        )
        clean_text, parsed_notes = split_refine_output(raw_with_notes)
        assert "===GHI CHÚ===" not in clean_text
        assert len(parsed_notes) == 4
        assert [n["severity"] for n in parsed_notes] == ["suggest", "observe", "block", "observe"]
        assert parsed_notes[3]["advice"] == "Cần xem lại ánh sáng buổi sáng trong cảnh một."

        outline_obj = _make_sample_outline(f"C-{lan['id']}")
        transport, _ = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[{"text": raw_with_notes, "finish_reason": "stop"}],
        )
        res = run_refine(conn, chap["id"], config=_TEST_AI_CONFIG, transport=transport)
        assert res["refined"] is True
        assert res["note_findings_count"] == 4

        saved_ver = get_chapter_version(conn, res["chapter_version_id"])
        assert saved_ver is not None and "===GHI CHÚ===" not in saved_ver["content"]

        refine_findings = [
            f for f in list_findings(conn, chap["id"]) if f["source"] == "refine"
        ]
        assert len(refine_findings) == 4
        assert {f["severity"] for f in refine_findings} == {"suggest", "observe", "block"}

        stat = get_chapter_stat(conn, res["chapter_version_id"])
        assert stat is not None
        assert stat["block_per_1000"] == 0.0
    finally:
        conn.close()


def test_refine_input_packet_order_findings_dismissed_overused_and_handwritten(tmp_path: Path):
    """Tiêu chí 5.7: thứ tự gói đầu vào, bỏ Gợi ý, câu chứa lỗi, bỏ dismissed, rỗng overused, chương gõ tay, vượt trần."""
    _, conn, book, lan, _ = _seed_book_with_chapter(tmp_path, "packet.db")
    try:
        # Tạo 3 chương trước có lặp cụm để kích hoạt get_overused_items
        for idx in (1, 2, 3):
            prev_ch = create_chapter(conn, book["id"], f"Chương {idx}", number=idx)
            prev_text = (
                "Lan nhìn ra ngoài sân rồi bước chậm qua thềm nhà cũ.\n"
                "Lan nhìn ra ngoài sân thêm một lượt nữa trước khi đóng cửa."
            )
            prev_ver = save_chapter_content(conn, prev_ch["id"], prev_text, source="ai_draft")
            from app.repetition_check import record_chapter_stat

            record_chapter_stat(conn, prev_ver["id"])

        chap4 = create_chapter(conn, book["id"], "Chương 4", number=4)
        draft_text = (
            "Lan đi chợ sớm mua bó rau. Hơn thế nữa, Lan lại quay về tay không.\n"
            "Sau đó anh ấy cảm thấy rất buồn khi ngồi trước hiên.\n"
            "Mặt cắt không còn giọt máu, cô im lặng."
        )
        ver4 = save_chapter_content(conn, chap4["id"], draft_text, source="ai_draft")

        # Lưu finding thật vào DB và dismiss một mục
        check_chapter_version(conn, ver4["id"])
        all_f = list_findings(conn, chap4["id"])
        assert len(all_f) >= 2
        # Chọn một phát hiện dismiss (ví dụ "anh ấy" hoặc mục bất kỳ không phải block đầu)
        non_block = [f for f in all_f if f["severity"] != "block"]
        assert non_block
        update_finding_status(conn, non_block[0]["id"], "dismissed")
        dismissed_advice = non_block[0]["advice"]

        # Tạo chapter_plan, setting_profile và preset có lời dặn bổ sung
        update_setting_profile(
            conn,
            book["id"],
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
            },
        )
        outline_obj = _make_sample_outline(f"C-{lan['id']}")
        update_preset(
            conn,
            book["id"],
            {
                "style_note": "Văn phong mộc mạc đồng bằng.",
                "extra_role_prompts": {"refine": "Chú ý giữ khẩu khí mộc mạc của nhân vật."},
            },
        )
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-03T10:00:00Z', '2026-12-03T10:00:00Z')",
            (chap4["id"], json.dumps(outline_obj, ensure_ascii=False)),
        )
        conn.commit()

        pack = build_refine_input(
            conn, chap4["id"], rng=random.Random(42)
        )
        block_names = [b["name"] for b in pack["blocks"]]
        assert block_names == [
            "role_prompt",
            "pov_directive",
            "setting_clauses",
            "style_note",
            "style_handbook",
            "outline",
            "brief",
            "overused_items",
            "draft_text",
            "task",
            "findings",
        ]
        prompt_text = pack["text"]
        assert "Chú ý giữ khẩu khí mộc mạc của nhân vật." in prompt_text
        assert "Vốn sống và cách thể hiện" in prompt_text  # từ khóa knowledge_voice trong BẢN GIAO
        assert "Gợi ý ngữ liệu" not in prompt_text
        assert "GỢI Ý TỪ LÁY" not in prompt_text
        assert "{vi_du_" not in prompt_text
        assert "DÀN Ý CHƯƠNG 4" in prompt_text
        assert "BẢN GIAO" in prompt_text
        assert "Đã dùng nhiều ở các chương trước" in prompt_text
        assert "Chỗ máy đã đánh dấu" in prompt_text
        assert "[ưu tiên sửa]" in prompt_text
        assert dismissed_advice not in prompt_text
        # Câu trích của NHIP_009 ("Hơn thế nữa...") là trọn câu chứa lỗi, không dính câu trước ("Lan đi chợ sớm mua bó rau.")
        findings_block = next(b["text"] for b in pack["blocks"] if b["name"] == "findings")
        assert '"Hơn thế nữa, Lan lại quay về tay không."' in findings_block
        assert "Lan đi chợ sớm mua bó rau. Hơn thế nữa" not in findings_block

        # Thử chương gõ tay (chưa có dàn ý, bản giao, chưa có chương trước để overused rỗng)
        book2 = create_book(conn, "Sách gõ tay")
        hand_chap = create_chapter(conn, book2["id"], "Chương gõ tay")
        hand_text = "Sáng sớm Lan bước ra hiên ngắm hàng cau. Cơn gió nhẹ thổi qua mái ngói."
        save_chapter_content(conn, hand_chap["id"], hand_text, source="manual")

        hand_pack = build_refine_input(conn, hand_chap["id"])
        hand_names = [b["name"] for b in hand_pack["blocks"]]
        assert "outline" not in hand_names
        assert "brief" not in hand_names
        assert "overused_items" not in hand_names
        assert hand_pack["missing_outline"] is True
        assert hand_pack["missing_brief"] is True

        # Sửa văn trên chương gõ tay vẫn chạy và ghi missing_outline/missing_brief vào nhật ký
        transport, _ = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=hand_text,
            refine_replies=[{"text": hand_text, "finish_reason": "stop"}],
        )
        res = run_refine(conn, hand_chap["id"], config=_TEST_AI_CONFIG, transport=transport)
        assert res["refined"] is True
        step_row = conn.execute(
            "SELECT gate_results_json FROM writing_step WHERE chapter_id = ? AND role = 'refine' ORDER BY id DESC LIMIT 1",
            (hand_chap["id"],),
        ).fetchone()
        assert step_row is not None
        g0 = json.loads(step_row["gate_results_json"])[0]
        assert g0["missing_outline"] is True
        assert g0["missing_brief"] is True

        # Vượt trần ngân sách -> over_budget = True
        update_preset(conn, book2["id"], {"context_budget_chars": {"refine": 1000}})
        eff_over = get_effective_preset(conn, book2["id"])
        over_pack = build_refine_input(
            conn, hand_chap["id"], eff_over, rng=random.Random(9)
        )
        assert over_pack["over_budget"] is True
        assert (
            build_refine_prompt(
                conn, hand_chap["id"], eff_over, rng=random.Random(9)
            )
            == over_pack["text"]
        )
    finally:
        conn.close()


def test_refine_auto_refine_off_then_manual_refine_api_and_resave(tmp_path: Path):
    """Tiêu chí 5.8: auto_refine tắt -> sau đó POST /refine chạy lại lưu không nhân đôi sự kiện/sổ."""
    db_path = tmp_path / "api_refine.db"
    cfg_path = tmp_path / "config.toml"
    save_config(_TEST_AI_CONFIG, cfg_path)
    app = create_app(db_path, config_path=cfg_path)

    with TestClient(app) as client:
        assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
        book = client.post("/api/books", json={"title": "Sách API sửa văn"}).json()
        lan = client.post(
            f"/api/books/{book['id']}/characters",
            json={"name": "Lan", "tier": "main"},
        ).json()
        chap = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
        client.put(
            "/api/presets",
            params={"book_id": book["id"]},
            json={"config_json": {"auto_refine": False, "brief_enabled": False}},
        )

        char_ref = f"C-{lan['id']}"
        outline_obj = _make_sample_outline(char_ref)
        draft_text = _build_clean_chapter() + "\n\nHơn thế nữa, Lan thấy chiếc cốc cũ đặt trên bàn."
        refined_text = _build_clean_chapter() + "\n\nLan thấy chiếc cốc cũ đặt trên bàn."

        # 1) Chạy lượt viết với auto_refine = False -> không gọi refine
        t1, calls1 = _make_role_transport(outline_obj=outline_obj, draft_text=draft_text)
        app.state.ai_transport = t1
        run_res = client.post(
            "/api/writing_runs",
            json={"chapter_id": chap["id"], "direction": "Viết chương 1"},
        ).json()
        done = client.post(
            f"/api/writing_runs/{run_res['id']}/approve_outline",
            json={"outline": outline_obj},
        )
        assert done.status_code == 200
        assert done.json()["status"] == "done"
        assert [c["role"] for c in calls1 if c["role"] == "refine"] == []

        conn = open_database(db_path)
        try:
            draft_cv_id = done.json()["draft_chapter_version_id"]
            assert get_chapter_stat(conn, draft_cv_id) is not None
            assert len(list_findings(conn, chap["id"])) >= 1
            events_before = list_story_events(conn, book["id"])
            assert len(events_before) == 1
        finally:
            conn.close()

        # 2) Bấm Sửa văn qua API trên chương đã qua summarize -> chỉ chạy refine, không gọi summarize/update_state (L8)
        t2, calls2 = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[{"text": refined_text, "finish_reason": "stop"}],
        )
        app.state.ai_transport = t2
        res_ref = client.post(f"/api/chapters/{chap['id']}/refine")
        assert res_ref.status_code == 200
        body_ref = res_ref.json()
        assert body_ref["refined"] is True
        assert "summarize" not in body_ref
        assert "update_state" not in body_ref
        assert [c["role"] for c in calls2] == ["refine"]

        conn = open_database(db_path)
        try:
            events_after = list_story_events(conn, book["id"])
            assert len(events_after) == 1  # Không nhân đôi sự kiện
            assert len(list_state_rows(conn, book["id"], lan["id"])) == 0
            ch_now = get_chapter(conn, chap["id"])
            assert ch_now is not None
            assert ch_now["current_chapter_version_id"] == body_ref["chapter_version_id"]
            assert ch_now["summarized_chapter_version_id"] == draft_cv_id
            assert ch_now["needs_resave"] is True
        finally:
            conn.close()

        # 3) Chương chưa summarize -> POST /refine chỉ sửa văn, không gọi summarize/update_state
        chap2 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 2"}).json()
        client.post(
            f"/api/chapters/{chap2['id']}/chapter_versions",
            json={"content": draft_text},
        )
        t3, calls3 = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[{"text": refined_text, "finish_reason": "stop"}],
        )
        app.state.ai_transport = t3
        res_ref2 = client.post(f"/api/chapters/{chap2['id']}/refine")
        assert res_ref2.status_code == 200
        assert "summarize" not in res_ref2.json()
        assert [c["role"] for c in calls3] == ["refine"]


def test_refine_rejected_when_active_run_or_middle_chapter(tmp_path: Path):
    """Tiêu chí 5.10: từ chối Sửa văn khi có lượt viết đang chạy hoặc chương giữa đã qua summarize."""
    db_path = tmp_path / "reject.db"
    cfg_path = tmp_path / "config.toml"
    save_config(_TEST_AI_CONFIG, cfg_path)
    app = create_app(db_path, config_path=cfg_path)

    with TestClient(app) as client:
        assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
        book = client.post("/api/books", json={"title": "Sách chặn"}).json()
        chap1 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
        ver1 = client.post(
            f"/api/chapters/{chap1['id']}/chapter_versions",
            json={"content": _build_clean_chapter()},
        ).json()
        chap2 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 2"}).json()
        client.post(
            f"/api/chapters/{chap2['id']}/chapter_versions",
            json={"content": _build_clean_chapter()},
        )

        # Chương 1 là chương giữa và đã qua summarize -> từ chối 409
        conn = open_database(db_path)
        try:
            conn.execute(
                "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
                (ver1["id"], chap1["id"]),
            )
            conn.commit()
            with pytest.raises(WritingRunStateError, match="Chỉ chương mới nhất"):
                run_refine(conn, chap1["id"], config=_TEST_AI_CONFIG)
        finally:
            conn.close()

        res_mid = client.post(f"/api/chapters/{chap1['id']}/refine")
        assert res_mid.status_code == 409
        assert "Chỉ chương mới nhất" in res_mid.json()["detail"]

        # Chương 2 có lượt viết đang ở refining -> từ chối 409
        conn = open_database(db_path)
        try:
            conn.execute(
                "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
                "VALUES (?, 'd', 'refining', '2026-12-03T10:00:00Z')",
                (chap2["id"],),
            )
            conn.commit()
            with pytest.raises(WritingRunStateError, match="đang có lượt viết chưa xong"):
                run_refine(conn, chap2["id"], config=_TEST_AI_CONFIG)
        finally:
            conn.close()

        res_active = client.post(f"/api/chapters/{chap2['id']}/refine")
        assert res_active.status_code == 409
        assert "đang có lượt viết chưa xong" in res_active.json()["detail"]


def test_refine_rerun_no_duplicate_and_resume_after_saved_ai_refine(tmp_path: Path, monkeypatch):
    """Tiêu chí 5.9: Sửa văn 2 lần không nhân đôi finding; lỗi sau khi lưu ai_refine rồi resume không sinh bản 2."""
    _, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "idempotent.db")
    try:
        draft_text = _build_clean_chapter()
        save_chapter_content(conn, chap["id"], draft_text, source="ai_draft")
        outline_obj = _make_sample_outline(f"C-{lan['id']}")

        # (a) Trượt 2 lần hai lượt liên tiếp -> chỉ có 1 finding REFINE_UNRESOLVED
        for _ in range(2):
            t_fail, _ = _make_role_transport(
                outline_obj=outline_obj,
                draft_text=draft_text,
                refine_replies=[
                    {"text": "Ngắn.", "finish_reason": "stop"},
                    {"text": "Ngắn.", "finish_reason": "stop"},
                ],
            )
            res_f = run_refine(conn, chap["id"], config=_TEST_AI_CONFIG, transport=t_fail)
            assert res_f["refined"] is False
            ref_findings = [f for f in list_findings(conn, chap["id"]) if f["source"] == "refine"]
            assert len(ref_findings) == 1

        # (b) Đạt 2 lần liên tiếp với ===GHI CHÚ=== -> thay bộ finding, không cộng dồn
        raw_notes = draft_text + "\n\n===GHI CHÚ===\n[đã sửa - vụn] Sửa nhỏ."
        for _ in range(2):
            t_ok, _ = _make_role_transport(
                outline_obj=outline_obj,
                draft_text=draft_text,
                refine_replies=[{"text": raw_notes, "finish_reason": "stop"}],
            )
            res_ok = run_refine(conn, chap["id"], config=_TEST_AI_CONFIG, transport=t_ok)
            assert res_ok["refined"] is True
            ref_findings = [f for f in list_findings(conn, chap["id"]) if f["source"] == "refine"]
            assert len(ref_findings) == 1

        # (c) Lượt viết lỗi giữa bước refining sau khi đã lưu ai_refine -> resume không gọi AI refine lại
        chap_b = create_chapter(conn, book["id"], "Chương resume")
        update_preset(conn, book["id"], {"brief_enabled": False})
        t_run, calls_run = _make_role_transport(
            outline_obj=outline_obj,
            draft_text=draft_text,
            refine_replies=[{"text": raw_notes, "finish_reason": "stop"}],
        )

        refine_mod = __import__("app.pipeline.refine", fromlist=["_finalize_refine_win"])
        orig_finalize_win = refine_mod._finalize_refine_win
        crash_once = True

        def crash_after_finalize(*args, **kwargs):
            nonlocal crash_once
            out = orig_finalize_win(*args, **kwargs)
            if crash_once:
                crash_once = False
                raise AIGatewayError("Lỗi tạm sau khi lưu bản sửa")
            return out

        monkeypatch.setattr("app.pipeline.refine._finalize_refine_win", crash_after_finalize)
        run_b = create_writing_run(
            conn, chap_b["id"], "Thử resume", config=_TEST_AI_CONFIG, transport=t_run
        )
        err_b = approve_outline(
            conn, run_b["id"], outline_obj, config=_TEST_AI_CONFIG, transport=t_run
        )
        assert err_b["status"] == "error"
        assert err_b["failed_status"] == "refining"
        assert len([c for c in calls_run if c["role"] == "refine"]) == 1

        monkeypatch.setattr("app.pipeline.refine._finalize_refine_win", orig_finalize_win)
        done_b = resume_writing_run(
            conn, run_b["id"], config=_TEST_AI_CONFIG, transport=t_run
        )
        assert done_b["status"] == "done"
        # Không gọi lại AI refine, không sinh bản ai_refine thứ hai
        assert len([c for c in calls_run if c["role"] == "refine"]) == 1
        ai_refine_list = [
            v for v in list_chapter_versions(conn, chap_b["id"]) if v["source"] == "ai_refine"
        ]
        assert len(ai_refine_list) == 1
    finally:
        conn.close()


def test_refine_stop_resume_and_recover_at_refining(tmp_path: Path, monkeypatch):
    """Tiêu chí 5.11: dừng, chạy tiếp và khôi phục khi máy chủ tắt ở trạng thái refining."""
    db_path, conn, book, lan, chap = _seed_book_with_chapter(tmp_path, "stop_refine.db")
    try:
        update_preset(conn, book["id"], {"brief_enabled": False})
        char_ref = f"C-{lan['id']}"
        outline_obj = _make_sample_outline(char_ref)
        draft_text = _build_clean_chapter()

        import app.pipeline.writing_run as wr_mod

        def stop_during_refine(c, r, o, cfg, transport):
            stopped = stop_writing_run(c, r["id"])
            assert stopped["status"] == "error"
            assert stopped["failed_status"] == "refining"

        orig_handler = wr_mod._STEP_HANDLERS["refining"]
        monkeypatch.setitem(wr_mod._STEP_HANDLERS, "refining", stop_during_refine)

        t1, _ = _make_role_transport(outline_obj=outline_obj, draft_text=draft_text)
        run = create_writing_run(
            conn, chap["id"], "Dừng ở sửa văn", config=_TEST_AI_CONFIG, transport=t1
        )
        paused = approve_outline(
            conn, run["id"], outline_obj, config=_TEST_AI_CONFIG, transport=t1
        )
        assert paused["status"] == "error"
        assert paused["failed_status"] == "refining"
        assert paused["error"] == "Đã dừng theo yêu cầu."

        monkeypatch.setitem(wr_mod._STEP_HANDLERS, "refining", orig_handler)
        resumed = resume_writing_run(conn, run["id"], config=_TEST_AI_CONFIG, transport=t1)
        assert resumed["status"] == "done"

        # Kiểm tra recover_writing_runs cho trạng thái refining
        chap2 = create_chapter(conn, book["id"], "Chương treo")
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'd', 'refining', '2026-12-03T10:00:00Z')",
            (chap2["id"],),
        )
        conn.commit()
        assert recover_writing_runs(conn) == 1
        rec_row = conn.execute(
            "SELECT status, failed_status FROM writing_run WHERE chapter_id = ?",
            (chap2["id"],),
        ).fetchone()
        assert rec_row["status"] == "error"
        assert rec_row["failed_status"] == "refining"
    finally:
        conn.close()


def test_refine_max_output_tokens_warning_rf5(tmp_path: Path):
    """Tiêu chí 5.13: cảnh báo max_output_tokens < 32.000 có trong nhật ký khi model 8.192."""
    _, conn, book, _, chap = _seed_book_with_chapter(tmp_path, "rf5.db")
    try:
        assert REFINE_MIN_OUTPUT_TOKENS == 32000
        assert REFINE_MIN_WORD_RATIO == 0.85
        assert REFINE_SHORT_MIN_WORD_RATIO == 0.70
        assert REFINE_SHORT_MIN_CONTENT_RATIO == 0.95
        assert REFINE_MAX_WORD_RATIO == 1.20
        assert REFINE_MIN_PARAGRAPH_RATIO == 0.70
        update_preset(conn, book["id"], {"role_models": {"refine": "gpt-test-8k"}})
        draft_text = _build_clean_chapter()
        save_chapter_content(conn, chap["id"], draft_text, source="ai_draft")

        transport, _ = _make_role_transport(
            outline_obj=_make_sample_outline("C-1"),
            draft_text=draft_text,
            refine_replies=[{"text": draft_text, "finish_reason": "stop"}],
        )
        res = run_refine_step(
            conn,
            chap["id"],
            force_refine=True,
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert any(w["code"] == "RF5" for w in res["warnings"])
        step_row = conn.execute(
            "SELECT gate_results_json FROM writing_step WHERE chapter_id = ? AND role = 'refine' ORDER BY id DESC LIMIT 1",
            (chap["id"],),
        ).fetchone()
        assert step_row is not None
        gates = json.loads(step_row["gate_results_json"])
        assert any(w["code"] == "RF5" for w in gates[0]["warnings"])
    finally:
        conn.close()
