"""Bộ kiểm thử đơn vị cho quy trình viết (app/pipeline/): lời dặn, gọi vai, cửa kiểm JSON và lượt viết."""

import copy
import json
from pathlib import Path
from typing import Any
import unicodedata

import httpx
import pytest

from app.ai_gateway import AIGatewayError
from app.main import create_app
from app.pipeline import (
    VALID_WRITING_RUN_STATUSES,
    WritingRunStateError,
    approve_outline,
    build_role_prompt,
    call_role,
    call_role_json,
    create_writing_run,
    get_writing_run,
    get_writing_step,
    list_role_prompts,
    list_unfinished_writing_runs,
    list_writing_runs,
    list_writing_steps,
    load_prompt_file,
    recover_writing_runs,
    resume_writing_run,
    stop_writing_run,
)
from app.pipeline import writing_run as writing_run_module
from app.preset import DEFAULT_PRESET
from app.storage import (
    create_book,
    create_chapter,
    delete_book,
    open_database,
    purge_book,
    purge_chapter,
)
from tests.beats_helpers import make_beat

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
        {"name": "m-phu", "provider": "mock", "max_output_tokens": 4096},
    ],
}


def _make_queued_transport(responses: list[dict[str, Any]]):
    """Tạo MockTransport trả lời theo hàng đợi và ghi lại từng yêu cầu đã gửi."""
    recorded: list[dict[str, Any]] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise AssertionError("Hết câu trả lời trong hàng đợi MockTransport.")
        spec = queue.pop(0)
        status = spec.get("status", 200)
        if status != 200:
            return httpx.Response(status, text=spec.get("text", "Server Error"))
        payload: dict[str, Any] = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": spec.get("content", ""),
                    },
                    "finish_reason": spec.get("finish_reason", "stop"),
                }
            ],
        }
        if "usage" in spec:
            payload["usage"] = spec["usage"]
        return httpx.Response(200, json=payload)

    return httpx.MockTransport(handler), recorded


def _make_sample_outline(marker: str = "Mẫu") -> dict[str, Any]:
    """Dựng dàn ý hợp lệ đúng khuôn (2 cảnh x 2 nhịp) dùng cho test lượt viết."""
    return {
        "chapter_goal": f"Đẩy truyện tiến tới ({marker}).",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": "Nối tiếp ngay"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Sân nhà",
                "pov": "C-1",
                "present": ["C-1"],
                "purpose": "Mở đầu xung đột.",
                "beats": [
                    make_beat("Nhân vật phát hiện tờ giấy lạ.", actors=["C-1"]),
                    make_beat(
                        "Nhân vật quyết định đi hỏi rõ.",
                        actors=["C-1"],
                        because="vì thấy chữ viết quen",
                    ),
                ],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Chợ làng",
                "pov": "C-1",
                "present": ["C-1"],
                "purpose": "Tìm manh mối.",
                "beats": [
                    make_beat(
                        "Nhân vật tới sạp hàng.",
                        actors=["C-1"],
                        because="vì nghe tin người quen hay qua đó",
                    ),
                    make_beat(
                        "Nhân vật quay về chuẩn bị đi xa.",
                        actors=["C-1"],
                        because="vì không đợi được",
                    ),
                ],
            },
        ],
        "ends_on": {"kind": "quyết định", "text": "Lên đường ngay sáng mai."},
        "recall_queries": ["Ai đã viết tờ giấy?"],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _seed_sample_books(tmp_path: Path):
    conn = open_database(tmp_path / "pipeline_test.db")
    b1 = create_book(conn, "Truyện mẫu 1")
    b1_c1 = create_chapter(conn, b1["id"], "Chương 1")
    b1_c2 = create_chapter(conn, b1["id"], "Chương 2")
    b2 = create_book(conn, "Truyện mẫu 2")
    b2_c1 = create_chapter(conn, b2["id"], "Chương 1 sách 2")
    return conn, b1, b1_c1, b1_c2, b2, b2_c1


def test_pipeline_prompt_real_dir_only_changelog_and_empty_list():
    prompts_dir = Path(__file__).resolve().parent.parent / "app" / "pipeline" / "prompts"
    files = sorted(p.name for p in prompts_dir.iterdir())
    assert files == [
        "CHANGELOG.md",
        "brief.md",
        "card_suggest.md",
        "consolidate.md",
        "consolidate_arc.md",
        "draft.md",
        "outline.md",
        "plan_unit.md",
        "refine.md",
        "refine_patch.md",
        "setting_clauses.toml",
        "setting_suggest.md",
        "story_directions.md",
        "story_questions.md",
        "style_core.md",
        "style_handbook.md",
        "summarize.md",
        "summary_phrases.toml",
        "update_state.md",
    ]
    prompts = list_role_prompts()
    assert list(prompts.keys()) == [
        "brief",
        "card_suggest",
        "consolidate",
        "draft",
        "outline",
        "plan_unit",
        "refine",
        "setting_suggest",
        "story_directions",
        "story_questions",
        "summarize",
        "update_state",
    ]
    assert prompts["brief"]["version"] == 9
    assert prompts["card_suggest"]["version"] == 3
    assert prompts["consolidate"]["version"] == 2
    assert prompts["draft"]["version"] == 7
    assert prompts["outline"]["version"] == 8
    assert prompts["plan_unit"]["version"] == 3
    assert prompts["refine"]["version"] == 4
    assert prompts["setting_suggest"]["version"] == 10
    assert prompts["story_directions"]["version"] == 6
    assert prompts["story_questions"]["version"] == 4
    assert prompts["summarize"]["version"] == 6
    assert prompts["update_state"]["version"] == 5


def test_pipeline_prompt_load_md_and_toml_nfc(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("app.pipeline.role_prompt._PROMPTS_DIR", tmp_path)

    nfd_body = unicodedata.normalize("NFD", "Viết tiếng Việt tự nhiên.")
    nfc_body = unicodedata.normalize("NFC", "Viết tiếng Việt tự nhiên.")
    (tmp_path / "outline.md").write_text(
        f"version: 3\n\n{nfd_body}   \n\n",
        encoding="utf-8",
    )
    (tmp_path / "clauses.toml").write_text(
        "version = 12\n\n[clause]\ntext = \"Mẫu\"\n",
        encoding="utf-8",
    )

    md_text, md_ver = load_prompt_file("outline.md")
    assert md_ver == 3
    assert md_text == nfc_body
    assert unicodedata.is_normalized("NFC", md_text)

    toml_text, toml_ver = load_prompt_file("clauses.toml")
    assert toml_ver == 12
    assert toml_text == '[clause]\ntext = "Mẫu"'


@pytest.mark.parametrize(
    ("file_name", "content"),
    [
        ("bad1.md", "version:3\nNội dung"),
        ("bad2.md", "version: 0\nNội dung"),
        ("bad3.md", "Version: 1\nNội dung"),
        ("bad4.md", " version: 1\nNội dung"),
        ("bad5.md", "version: 1 x\nNội dung"),
        ("bad6.md", "version: 1x\nNội dung"),
        ("empty.md", ""),
        ("bad_toml.toml", "version = 0\n"),
        ("bad_toml2.toml", "version = 1 x\n"),
    ],
)
def test_pipeline_prompt_invalid_version_header(
    tmp_path: Path,
    monkeypatch,
    file_name: str,
    content: str,
):
    monkeypatch.setattr("app.pipeline.role_prompt._PROMPTS_DIR", tmp_path)
    (tmp_path / file_name).write_text(content, encoding="utf-8")

    with pytest.raises(ValueError) as exc_info:
        load_prompt_file(file_name)
    assert str(exc_info.value) == f"Dòng đầu file lời dặn '{file_name}' phải ghi số phiên bản."


@pytest.mark.parametrize("bad_name", ["../x.md", "a/b.md", "a\\b.md", ".md", "x.txt", ""])
def test_pipeline_prompt_invalid_filename(tmp_path: Path, monkeypatch, bad_name: str):
    monkeypatch.setattr("app.pipeline.role_prompt._PROMPTS_DIR", tmp_path)
    with pytest.raises(ValueError) as exc_info:
        load_prompt_file(bad_name)
    assert str(exc_info.value) == f"Tên file lời dặn không hợp lệ: '{bad_name}'."


def test_pipeline_prompt_missing_file_and_reload_new_version(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("app.pipeline.role_prompt._PROMPTS_DIR", tmp_path)

    with pytest.raises(ValueError) as exc_info:
        load_prompt_file("missing.md")
    assert str(exc_info.value) == "Không tìm thấy file lời dặn: 'missing.md'."

    target = tmp_path / "draft.md"
    target.write_text("version: 1\nBản đầu.", encoding="utf-8")
    assert load_prompt_file("draft.md") == ("Bản đầu.", 1)

    target.write_text("version: 2\nBản mới.", encoding="utf-8")
    assert load_prompt_file("draft.md") == ("Bản mới.", 2)


def test_pipeline_prompt_build_role_prompt_example_and_braces():
    preset = dict(DEFAULT_PRESET)
    preset["extra_role_prompts"] = {"outline": "  Thêm A  "}
    preset["custom_notes"] = unicodedata.normalize("NFD", "  Ghi chú B  ")

    blocks = ["Gốc", "", "Dữ liệu 1", "Nhiệm vụ"]
    out_outline = build_role_prompt("outline", blocks, preset)
    assert out_outline == "Gốc\n\nThêm A\n\nGhi chú B\n\nDữ liệu 1\n\nNhiệm vụ"
    assert unicodedata.is_normalized("NFC", out_outline)

    out_draft = build_role_prompt("draft", blocks, preset)
    assert out_draft == "Gốc\n\nGhi chú B\n\nDữ liệu 1\n\nNhiệm vụ"

    out_braces = build_role_prompt("draft", ["Gốc", "Dữ liệu {x} và {y}"], DEFAULT_PRESET)
    assert out_braces == "Gốc\n\nDữ liệu {x} và {y}"


def test_pipeline_prompt_build_role_prompt_errors():
    with pytest.raises(ValueError) as exc_role:
        build_role_prompt("critic", ["Gốc"], DEFAULT_PRESET)
    assert str(exc_role.value) == "Vai không hợp lệ: 'critic'."

    for bad_blocks in ("không phải list", [], ["hợp lệ", 123]):
        with pytest.raises(ValueError) as exc_blocks:
            build_role_prompt("outline", bad_blocks, DEFAULT_PRESET)  # type: ignore[arg-type]
        assert str(exc_blocks.value) == "Danh sách khối lời dặn không hợp lệ."


def test_pipeline_prompt_list_role_prompts_filters_only_valid_roles(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("app.pipeline.role_prompt._PROMPTS_DIR", tmp_path)
    (tmp_path / "outline.md").write_text("version: 2\nLập dàn ý.", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text("# Nhật ký\n", encoding="utf-8")
    (tmp_path / "abc.md").write_text("version: 1\nKhông phải vai.", encoding="utf-8")
    (tmp_path / "setting_clauses.toml").write_text("version = 1\na = 1\n", encoding="utf-8")

    listed = list_role_prompts()
    assert listed == {"outline": {"text": "Lập dàn ý.", "version": 2}}


def test_pipeline_step_call_role_logs_tokens_switches_and_prompt_version(tmp_path: Path):
    conn, *_ = _seed_sample_books(tmp_path)
    try:
        transport, recorded = _make_queued_transport(
            [
                {
                    "content": "Nội dung trả về",
                    "usage": {
                        "prompt_tokens": 100,
                        "completion_tokens": 40,
                        "prompt_tokens_details": {"cached_tokens": 60},
                        "completion_tokens_details": {"reasoning_tokens": 12},
                    },
                }
            ]
        )
        preset = copy.deepcopy(DEFAULT_PRESET)
        preset["refine_unit"] = "segment"
        result = call_role(
            conn,
            "outline",
            "Hãy lập dàn ý",
            preset,
            prompt_version={"outline.md": 3},
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert result.text == "Nội dung trả về"
        assert len(recorded) == 1

        steps = list_writing_steps(conn)
        assert len(steps) == 1
        s = steps[0]
        assert "input_json" not in s
        assert "output_text" not in s
        assert s["role"] == "outline"
        assert s["model"] == "m-chinh"
        assert s["input_tokens"] == 100
        assert s["output_tokens"] == 40
        assert s["cached_input_tokens"] == 60
        assert s["reasoning_tokens"] == 12
        assert isinstance(s["elapsed_ms"], int)
        assert s["error"] == ""
        assert s["prompt_version"] == {"outline.md": 3}
        assert s["switches_json"] == {
            "auto_refine": True,
            "brief_enabled": True,
            "lexicon_reduplicative_enabled": False,
            "lexicon_idiom_enabled": False,
            "knowledge_tracking_enabled": False,
            "update_state_enabled": True,
            "refine_unit": "segment",
        }
        assert s["gate_results_json"] == []

        detail = get_writing_step(conn, s["id"])
        assert detail["input_json"] == {
            "messages": [{"role": "user", "content": "Hãy lập dàn ý"}],
            "params": {},
        }
        assert detail["output_text"] == "Nội dung trả về"
    finally:
        conn.close()


def test_pipeline_step_switches_snapshot_respects_available_switches(tmp_path: Path, monkeypatch):
    conn, *_ = _seed_sample_books(tmp_path)
    try:
        monkeypatch.setattr("app.preset.preset.AVAILABLE_SWITCHES", frozenset({"brief_enabled"}))
        transport, _ = _make_queued_transport([{"content": "OK"}])
        preset = copy.deepcopy(DEFAULT_PRESET)
        call_role(
            conn,
            "draft",
            "Viết",
            preset,
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        step = list_writing_steps(conn)[0]
        assert step["prompt_version"] == {}
        assert step["switches_json"]["brief_enabled"] is True
        assert step["switches_json"]["auto_refine"] is False
        assert step["switches_json"]["refine_unit"] == "chapter"
    finally:
        conn.close()


def test_pipeline_step_role_models_and_temperature_params(tmp_path: Path):
    conn, *_ = _seed_sample_books(tmp_path)
    try:
        transport, recorded = _make_queued_transport([{"content": "A"}, {"content": "B"}])
        preset = copy.deepcopy(DEFAULT_PRESET)
        preset["role_models"] = {"draft": "m-phu"}
        preset["role_temperatures"] = {"draft": 0.7}

        call_role(conn, "draft", "Prompt 1", preset, config=_TEST_AI_CONFIG, transport=transport)
        call_role(conn, "outline", "Prompt 2", preset, config=_TEST_AI_CONFIG, transport=transport)

        assert recorded[0]["model"] == "m-phu"
        assert recorded[0]["temperature"] == 0.7
        assert recorded[1]["model"] == "m-chinh"
        assert "temperature" not in recorded[1]
    finally:
        conn.close()


def test_pipeline_step_call_role_error_logged_and_reraised(tmp_path: Path):
    conn, *_ = _seed_sample_books(tmp_path)
    try:
        transport, _ = _make_queued_transport([{"status": 500, "text": "Boom"}])
        with pytest.raises(AIGatewayError):
            call_role(
                conn,
                "outline",
                "Thử lỗi 500",
                DEFAULT_PRESET,
                config=_TEST_AI_CONFIG,
                transport=transport,
            )
        steps = list_writing_steps(conn)
        assert len(steps) == 1
        assert steps[0]["model"] == "m-chinh"
        assert steps[0]["error"] != ""
        assert steps[0]["input_tokens"] is None
        detail = get_writing_step(conn, steps[0]["id"])
        assert detail["output_text"] == ""
    finally:
        conn.close()


def test_pipeline_step_list_filters_order_and_lookup_error(tmp_path: Path):
    conn, b1, b1_c1, b1_c2, b2, b2_c1 = _seed_sample_books(tmp_path)
    try:
        cur1 = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'd1', 'outlining', '2026-11-13T10:00:00+07:00')",
            (b1_c1["id"],),
        )
        run1_id = int(cur1.lastrowid)
        cur2 = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'd2', 'outlining', '2026-11-13T10:01:00+07:00')",
            (b2_c1["id"],),
        )
        run2_id = int(cur2.lastrowid)
        conn.commit()

        transport, _ = _make_queued_transport(
            [{"content": "1"}, {"content": "2"}, {"content": "3"}]
        )
        call_role(conn, "quick_chat", "Ngoài lượt", DEFAULT_PRESET, config=_TEST_AI_CONFIG, transport=transport)
        call_role(conn, "outline", "Lượt 1", DEFAULT_PRESET, writing_run_id=run1_id, config=_TEST_AI_CONFIG, transport=transport)
        call_role(conn, "outline", "Lượt 2", DEFAULT_PRESET, writing_run_id=run2_id, config=_TEST_AI_CONFIG, transport=transport)

        all_steps = list_writing_steps(conn)
        assert [s["id"] for s in all_steps] == [3, 2, 1]
        assert all_steps[2]["book_id"] is None
        assert all_steps[2]["chapter_id"] is None
        assert all_steps[1]["book_id"] == b1["id"]
        assert all_steps[1]["chapter_number"] == b1_c1["number"]
        assert all_steps[1]["chapter_title"] == b1_c1["title"]

        assert [s["id"] for s in list_writing_steps(conn, book_id=b1["id"])] == [2]
        assert [s["id"] for s in list_writing_steps(conn, chapter_id=b2_c1["id"])] == [3]
        assert list_writing_steps(conn, book_id=b1["id"], chapter_id=b2_c1["id"]) == []
        assert list_writing_steps(conn, chapter_id=b1_c2["id"]) == []

        with pytest.raises(LookupError) as exc_info:
            get_writing_step(conn, 9999)
        assert str(exc_info.value) == "Không tìm thấy bước chạy có id=9999."
    finally:
        conn.close()


def test_pipeline_step_call_role_json_passed_and_fenced(tmp_path: Path):
    conn, *_ = _seed_sample_books(tmp_path)
    try:
        transport, recorded = _make_queued_transport(
            [{"content": '```json\n{"goal": "xong"}\n```'}]
        )
        res = call_role_json(
            conn,
            "outline",
            "Trả JSON",
            DEFAULT_PRESET,
            check=lambda d: [],
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert len(recorded) == 1
        assert res == {"data": {"goal": "xong"}, "result": "passed", "errors": []}
        step = list_writing_steps(conn)[0]
        assert step["gate_results_json"] == [
            {"gate": "outline", "result": "passed", "errors": []}
        ]
    finally:
        conn.close()


def test_pipeline_step_call_role_json_retried_on_bad_json_and_check_errors(tmp_path: Path):
    conn, *_ = _seed_sample_books(tmp_path)
    try:
        # Ca 1: JSON hỏng lần 1, đúng lần 2
        transport1, recorded1 = _make_queued_transport(
            [{"content": "Không phải JSON"}, {"content": '{"ok": true}'}]
        )
        res1 = call_role_json(
            conn,
            "outline",
            "Lập dàn ý",
            DEFAULT_PRESET,
            check=lambda d: [],
            config=_TEST_AI_CONFIG,
            transport=transport1,
        )
        assert len(recorded1) == 2
        assert res1 == {"data": {"ok": True}, "result": "retried", "errors": []}
        msgs_retry = recorded1[1]["messages"]
        assert len(msgs_retry) == 3
        assert msgs_retry[0] == {"role": "user", "content": "Lập dàn ý"}
        assert msgs_retry[1] == {"role": "assistant", "content": "Không phải JSON"}
        assert msgs_retry[2]["role"] == "user"
        assert msgs_retry[2]["content"].startswith(
            "Kết quả vừa rồi có lỗi sau. Sửa đúng các chỗ này, giữ nguyên phần còn lại, trả lại trọn JSON:\n"
            "- Kết quả không phải một khối JSON hợp lệ."
        )

        steps1 = list_writing_steps(conn)
        assert steps1[1]["gate_results_json"] == [
            {
                "gate": "outline",
                "result": "retried",
                "errors": [
                    {"code": "json", "message": "Kết quả không phải một khối JSON hợp lệ."}
                ],
            }
        ]
        assert steps1[0]["gate_results_json"] == [
            {"gate": "outline", "result": "retried", "errors": []}
        ]

        # Ca 2: JSON hợp lệ nhưng check() báo lỗi, kèm retry_prompt riêng
        transport2, recorded2 = _make_queued_transport(
            [{"content": '{"a": 1}'}, {"content": '{"a": 2}'}]
        )

        def check_fn(data: dict[str, Any]) -> list[dict[str, str]]:
            if data.get("a") != 2:
                return [{"code": "K1", "message": "Thiếu a=2"}]
            return []

        res2 = call_role_json(
            conn,
            "summarize",
            "Tóm tắt",
            DEFAULT_PRESET,
            check=check_fn,
            retry_prompt="Hãy sửa ngay:",
            config=_TEST_AI_CONFIG,
            transport=transport2,
        )
        assert len(recorded2) == 2
        assert res2 == {"data": {"a": 2}, "result": "retried", "errors": []}
        assert recorded2[1]["messages"][2]["content"] == "Hãy sửa ngay:\n- Thiếu a=2"
    finally:
        conn.close()


def test_pipeline_step_call_role_json_list_and_fell_back(tmp_path: Path):
    conn, *_ = _seed_sample_books(tmp_path)
    try:
        transport, recorded = _make_queued_transport(
            [{"content": "[1, 2, 3]"}, {"content": '{"x": 0}'}]
        )
        res = call_role_json(
            conn,
            "outline",
            "Trả object",
            DEFAULT_PRESET,
            check=lambda d: [{"code": "K2", "message": "Sai trường x"}],
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert len(recorded) == 2
        assert res == {
            "data": {"x": 0},
            "result": "fell_back",
            "errors": [{"code": "K2", "message": "Sai trường x"}],
        }
        steps = list_writing_steps(conn)
        assert steps[1]["gate_results_json"] == [
            {
                "gate": "outline",
                "result": "retried",
                "errors": [
                    {"code": "json", "message": "Kết quả JSON phải là một đối tượng."}
                ],
            }
        ]
        assert steps[0]["gate_results_json"] == [
            {
                "gate": "outline",
                "result": "fell_back",
                "errors": [{"code": "K2", "message": "Sai trường x"}],
            }
        ]
    finally:
        conn.close()


def test_pipeline_run_full_flow_with_fake_handlers(tmp_path: Path, monkeypatch):
    conn, b1, b1_c1, *_ = _seed_sample_books(tmp_path)
    try:
        calls: list[tuple[str, Any, bool]] = []

        def fake_outline(c, run, outline, cfg, transport):
            calls.append(("outlining", outline, c.in_transaction))
            assert run["status"] == "outlining"

        def fake_brief(c, run, outline, cfg, transport):
            calls.append(("briefing", outline, c.in_transaction))
            assert run["status"] == "briefing"

        def fake_draft(c, run, outline, cfg, transport):
            calls.append(("drafting", outline, c.in_transaction))
            assert run["status"] == "drafting"

        def fake_refine(c, run, outline, cfg, transport):
            calls.append(("refining", outline, c.in_transaction))
            assert run["status"] == "refining"

        def fake_summarize(c, run, outline, cfg, transport):
            calls.append(("summarizing", outline, c.in_transaction))
            assert run["status"] == "summarizing"

        def fake_update_state(c, run, outline, cfg, transport):
            calls.append(("updating_state", outline, c.in_transaction))
            assert run["status"] == "updating_state"

        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "outlining", fake_outline)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "briefing", fake_brief)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "drafting", fake_draft)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "refining", fake_refine)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "summarizing", fake_summarize)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "updating_state", fake_update_state)

        assert VALID_WRITING_RUN_STATUSES == frozenset(
            {
                "outlining",
                "awaiting_outline_approval",
                "briefing",
                "drafting",
                "refining",
                "summarizing",
                "updating_state",
                "done",
                "error",
            }
        )

        run1 = create_writing_run(conn, b1_c1["id"], "Viết cảnh mở đầu")
        assert run1["status"] == "awaiting_outline_approval"
        assert run1["failed_status"] is None
        assert run1["error"] == ""
        assert run1["draft_chapter_version_id"] is None
        assert run1["book_id"] == b1["id"]
        assert run1["chapter_number"] == b1_c1["number"]
        assert run1["chapter_title"] == b1_c1["title"]

        sample_outline = _make_sample_outline("1")
        run2 = approve_outline(conn, run1["id"], sample_outline)
        assert run2["status"] == "done"
        assert calls == [
            ("outlining", None, False),
            ("briefing", None, False),
            ("drafting", sample_outline, False),
            ("refining", None, False),
            ("summarizing", None, False),
            ("updating_state", None, False),
        ]
    finally:
        conn.close()


def test_pipeline_run_missing_handler_goes_error_without_ai_call(tmp_path: Path, monkeypatch):
    conn, _, b1_c1, *_ = _seed_sample_books(tmp_path)
    try:
        assert set(writing_run_module._STEP_HANDLERS) == {
            "outlining",
            "briefing",
            "drafting",
            "refining",
            "summarizing",
            "updating_state",
        }
        monkeypatch.delitem(writing_run_module._STEP_HANDLERS, "outlining")
        transport, recorded = _make_queued_transport([{"content": "Không được gọi"}])
        run = create_writing_run(
            conn,
            b1_c1["id"],
            "Định hướng",
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert run["status"] == "error"
        assert run["failed_status"] == "outlining"
        assert run["error"] == "Chưa có vai cho bước 'outlining'."
        assert recorded == []
    finally:
        conn.close()


def test_pipeline_run_no_step_skipping_and_single_active_run(tmp_path: Path, monkeypatch):
    conn, _, b1_c1, b1_c2, *_ = _seed_sample_books(tmp_path)
    try:
        handler_calls: list[str] = []

        def fake_outline(c, run, outline, cfg, transport):
            handler_calls.append("outlining")

        def fake_draft(c, run, outline, cfg, transport):
            handler_calls.append("drafting")

        def fake_summarize(c, run, outline, cfg, transport):
            handler_calls.append("summarizing")

        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "outlining", fake_outline)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "briefing", lambda c, r, o, cfg, t: None)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "drafting", fake_draft)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "refining", lambda c, r, o, cfg, t: None)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "summarizing", fake_summarize)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "updating_state", lambda c, r, o, cfg, t: None)

        # Chèn thẳng một lượt ở outlining bằng SQL để test approve_outline khi đang outlining
        cur = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'd', 'outlining', '2026-11-13T10:00:00+07:00')",
            (b1_c1["id"],),
        )
        sql_outlining_id = int(cur.lastrowid)
        conn.commit()

        handler_calls.clear()
        with pytest.raises(WritingRunStateError) as exc_out:
            approve_outline(conn, sql_outlining_id, {})
        assert str(exc_out.value) == "Lượt viết không ở bước chờ duyệt dàn ý."

        # Tạo lượt thứ 2 khi lượt 1 đang dở (outlining) bị chặn
        with pytest.raises(WritingRunStateError) as exc_dup1:
            create_writing_run(conn, b1_c1["id"], "Lượt trùng")
        assert str(exc_dup1.value) == (
            f"Chương này đang có lượt viết chưa xong (lượt {sql_outlining_id}). Hãy dừng lượt đó trước."
        )

        # Dừng lượt SQL đó rồi tạo lượt hợp lệ tới awaiting_outline_approval
        stop_writing_run(conn, sql_outlining_id)
        run = create_writing_run(conn, b1_c1["id"], "Lượt chính")
        assert run["status"] == "awaiting_outline_approval"

        # Tạo lượt thứ 2 khi lượt 1 đang awaiting_outline_approval bị chặn
        with pytest.raises(WritingRunStateError) as exc_dup2:
            create_writing_run(conn, b1_c1["id"], "Lượt trùng 2")
        assert f"(lượt {run['id']})" in str(exc_dup2.value)

        # Chương khác vẫn tạo được
        other_run = create_writing_run(conn, b1_c2["id"], "Lượt chương 2")
        assert other_run["status"] == "awaiting_outline_approval"

        # Chạy tiếp khi không ở error -> lỗi
        with pytest.raises(WritingRunStateError) as exc_res:
            resume_writing_run(conn, run["id"])
        assert str(exc_res.value) == "Lượt viết không ở trạng thái lỗi nên không chạy tiếp được."

        # Duyệt xong -> done; duyệt lần 2 lỗi; dừng khi done lỗi
        done_run = approve_outline(conn, run["id"], _make_sample_outline("ok"))
        assert done_run["status"] == "done"

        calls_before_errors = len(handler_calls)
        with pytest.raises(WritingRunStateError) as exc_dup_app:
            approve_outline(conn, run["id"], _make_sample_outline("ok2"))
        assert str(exc_dup_app.value) == "Lượt viết không ở bước chờ duyệt dàn ý."

        with pytest.raises(WritingRunStateError) as exc_stop_done:
            stop_writing_run(conn, run["id"])
        assert str(exc_stop_done.value) == "Lượt viết đã kết thúc, không có gì để dừng."

        # Duyệt khi error cũng lỗi, và không gọi thêm handler nào
        stopped_other = stop_writing_run(conn, other_run["id"])
        assert stopped_other["status"] == "error"
        with pytest.raises(WritingRunStateError) as exc_app_err:
            approve_outline(conn, other_run["id"], {})
        assert str(exc_app_err.value) == "Lượt viết không ở bước chờ duyệt dàn ý."

        # Khi lượt đầu ở error thì tạo lượt mới trên chương 2 được
        new_other = create_writing_run(conn, b1_c2["id"], "Lượt mới sau lỗi")
        assert new_other["status"] == "awaiting_outline_approval"
        assert len(handler_calls) == calls_before_errors + 1  # chỉ tăng 1 cho new_other
    finally:
        conn.close()


def test_pipeline_run_error_preserves_progress_and_resumes_exact_step(tmp_path: Path, monkeypatch):
    conn, _, b1_c1, b1_c2, _, b2_c1 = _seed_sample_books(tmp_path)
    try:
        # (a) outlining ném AIGatewayError -> error; chạy tiếp -> awaiting_outline_approval (tổng 2 lần)
        outline_count = 0

        def fail_once_outline(c, run, outline, cfg, transport):
            nonlocal outline_count
            outline_count += 1
            if outline_count == 1:
                raise AIGatewayError("Mất mạng")

        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "outlining", fail_once_outline)
        run_a = create_writing_run(conn, b1_c1["id"], "Ca a")
        assert run_a["status"] == "error"
        assert run_a["failed_status"] == "outlining"
        assert run_a["error"] == "Mất mạng"

        resumed_a = resume_writing_run(conn, run_a["id"])
        assert resumed_a["status"] == "awaiting_outline_approval"
        assert resumed_a["failed_status"] is None
        assert resumed_a["error"] == ""
        assert outline_count == 2

        # (b) drafting ném ValueError lần đầu -> error ở drafting; chạy tiếp -> done (drafting nhận outline=None)
        counts_b = {"outlining": 0, "drafting": 0, "summarizing": 0}
        draft_outlines: list[Any] = []

        def ok_outline_b(c, run, outline, cfg, transport):
            counts_b["outlining"] += 1

        def fail_once_draft_b(c, run, outline, cfg, transport):
            counts_b["drafting"] += 1
            draft_outlines.append(outline)
            if counts_b["drafting"] == 1:
                raise ValueError("Ngân sách vượt trần")

        def ok_summarize_b(c, run, outline, cfg, transport):
            counts_b["summarizing"] += 1

        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "outlining", ok_outline_b)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "briefing", lambda c, r, o, cfg, t: None)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "drafting", fail_once_draft_b)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "refining", lambda c, r, o, cfg, t: None)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "summarizing", ok_summarize_b)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "updating_state", lambda c, r, o, cfg, t: None)

        outline_b = _make_sample_outline("plan1")
        run_b = create_writing_run(conn, b1_c2["id"], "Ca b")
        assert run_b["status"] == "awaiting_outline_approval"
        run_b = approve_outline(conn, run_b["id"], outline_b)
        assert run_b["status"] == "error"
        assert run_b["failed_status"] == "drafting"
        assert run_b["error"] == "Ngân sách vượt trần"

        run_b = resume_writing_run(conn, run_b["id"])
        assert run_b["status"] == "done"
        assert counts_b == {"outlining": 1, "drafting": 2, "summarizing": 1}
        assert draft_outlines == [outline_b, None]

        # (c) summarizing lỗi -> chạy tiếp chỉ chạy lại summarizing
        counts_c = {"outlining": 0, "drafting": 0, "summarizing": 0}

        def ok_outline_c(c, run, outline, cfg, transport):
            counts_c["outlining"] += 1

        def ok_draft_c(c, run, outline, cfg, transport):
            counts_c["drafting"] += 1

        def fail_once_summarize_c(c, run, outline, cfg, transport):
            counts_c["summarizing"] += 1
            if counts_c["summarizing"] == 1:
                raise AIGatewayError("Lỗi tóm tắt")

        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "outlining", ok_outline_c)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "briefing", lambda c, r, o, cfg, t: None)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "drafting", ok_draft_c)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "refining", lambda c, r, o, cfg, t: None)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "summarizing", fail_once_summarize_c)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "updating_state", lambda c, r, o, cfg, t: None)

        run_c = create_writing_run(conn, b2_c1["id"], "Ca c")
        run_c = approve_outline(conn, run_c["id"], _make_sample_outline("plan2"))
        assert run_c["status"] == "error"
        assert run_c["failed_status"] == "summarizing"

        run_c = resume_writing_run(conn, run_c["id"])
        assert run_c["status"] == "done"
        assert counts_c == {"outlining": 1, "drafting": 1, "summarizing": 2}

        # (d) RuntimeError -> ghi error VÀ ném lại
        def crash_outline(c, run, outline, cfg, transport):
            raise RuntimeError("Lỗi lập trình bất ngờ")

        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "outlining", crash_outline)
        with pytest.raises(RuntimeError, match="Lỗi lập trình bất ngờ"):
            create_writing_run(conn, b1_c2["id"], "Ca d")
        crashed = list_writing_runs(conn, b1_c2["id"])[0]
        assert crashed["status"] == "error"
        assert crashed["failed_status"] == "outlining"
        assert crashed["error"] == "Lỗi lập trình bất ngờ"
    finally:
        conn.close()


def test_pipeline_run_stop_awaiting_and_stop_mid_step(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "stop_test.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách dừng")
        chap = create_chapter(conn, book["id"], "Chương 1")

        outlining_calls = 0

        def fake_outline(c, run, outline, cfg, transport):
            nonlocal outlining_calls
            outlining_calls += 1

        summarize_calls = 0

        def fake_draft_calls_stop_on_second_conn(c, run, outline, cfg, transport):
            conn2 = open_database(db_path)
            try:
                stopped = stop_writing_run(conn2, run["id"])
                assert stopped["status"] == "error"
                assert stopped["failed_status"] == "drafting"
            finally:
                conn2.close()

        def fake_summarize(c, run, outline, cfg, transport):
            nonlocal summarize_calls
            summarize_calls += 1

        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "outlining", fake_outline)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "briefing", lambda c, r, o, cfg, t: None)
        monkeypatch.setitem(
            writing_run_module._STEP_HANDLERS, "drafting", fake_draft_calls_stop_on_second_conn
        )
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "refining", lambda c, r, o, cfg, t: None)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "summarizing", fake_summarize)
        monkeypatch.setitem(writing_run_module._STEP_HANDLERS, "updating_state", lambda c, r, o, cfg, t: None)

        run = create_writing_run(conn, chap["id"], "Định hướng")
        assert run["status"] == "awaiting_outline_approval"

        stopped_wait = stop_writing_run(conn, run["id"])
        assert stopped_wait["status"] == "error"
        assert stopped_wait["failed_status"] == "awaiting_outline_approval"
        assert stopped_wait["error"] == "Đã dừng theo yêu cầu."

        with pytest.raises(WritingRunStateError) as exc_stop_err:
            stop_writing_run(conn, run["id"])
        assert str(exc_stop_err.value) == "Lượt viết đã kết thúc, không có gì để dừng."

        resumed_wait = resume_writing_run(conn, run["id"])
        assert resumed_wait["status"] == "awaiting_outline_approval"
        assert outlining_calls == 1

        after_mid_stop = approve_outline(conn, run["id"], _make_sample_outline("stop"))
        assert after_mid_stop["status"] == "error"
        assert after_mid_stop["failed_status"] == "drafting"
        assert after_mid_stop["error"] == "Đã dừng theo yêu cầu."
        assert summarize_calls == 0
    finally:
        conn.close()


def test_pipeline_run_recover_unfinished_and_lists(tmp_path: Path, monkeypatch):
    conn, b1, b1_c1, b1_c2, b2, b2_c1 = _seed_sample_books(tmp_path)
    try:
        b1_c3 = create_chapter(conn, b1["id"], "Chương 3")
        b2_c2 = create_chapter(conn, b2["id"], "Chương 2 sách 2")

        for ch_id, st in (
            (b1_c1["id"], "outlining"),
            (b1_c2["id"], "drafting"),
            (b1_c3["id"], "summarizing"),
            (b2_c1["id"], "awaiting_outline_approval"),
        ):
            conn.execute(
                "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
                "VALUES (?, 'd', ?, '2026-11-13T10:00:00+07:00')",
                (ch_id, st),
            )
        conn.commit()

        assert recover_writing_runs(conn) == 3
        assert recover_writing_runs(conn) == 0

        for ch_id, expected_failed in (
            (b1_c1["id"], "outlining"),
            (b1_c2["id"], "drafting"),
            (b1_c3["id"], "summarizing"),
        ):
            r = list_writing_runs(conn, ch_id)[0]
            assert r["status"] == "error"
            assert r["failed_status"] == expected_failed
            assert r["error"] == "Máy chủ đã tắt khi lượt viết đang chạy."

        wait_r = list_writing_runs(conn, b2_c1["id"])[0]
        assert wait_r["status"] == "awaiting_outline_approval"
        assert wait_r["failed_status"] is None

        # Lượt chưa xong: chương A có error cũ rồi done mới -> không hiện; chương B error mới nhất -> hiện
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'd', 'done', '2026-11-13T10:05:00+07:00')",
            (b1_c1["id"],),
        )
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'd', 'error', 'outlining', 'Lỗi', '2026-11-13T10:06:00+07:00')",
            (b2_c2["id"],),
        )
        conn.commit()

        # Đánh dấu b1_c3 deleted=1, đưa sách b2 vào thùng rác -> ẩn khỏi unfinished
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (b1_c3["id"],))
        conn.commit()
        delete_book(conn, b2["id"])

        unfinished = list_unfinished_writing_runs(conn)
        assert [r["chapter_id"] for r in unfinished] == [b1_c2["id"]]

        with pytest.raises(LookupError) as exc_ch:
            list_writing_runs(conn, 9999)
        assert str(exc_ch.value) == "Không tìm thấy chương có id=9999."
        assert get_writing_run(conn, 9999) is None
    finally:
        conn.close()


def test_pipeline_run_purge_chapter_and_purge_book(tmp_path: Path):
    conn, b1, b1_c1, b1_c2, b2, b2_c1 = _seed_sample_books(tmp_path)
    try:
        transport, _ = _make_queued_transport([{"content": "1"}, {"content": "2"}, {"content": "3"}])
        # Bước không gắn lượt
        call_role(conn, "quick_chat", "Hỏi", DEFAULT_PRESET, config=_TEST_AI_CONFIG, transport=transport)

        for ch_id in (b1_c1["id"], b1_c2["id"], b2_c1["id"]):
            conn.execute(
                "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
                "VALUES (?, 'd', 'done', '2026-11-13T10:00:00+07:00')",
                (ch_id,),
            )
        conn.commit()

        r1 = list_writing_runs(conn, b1_c1["id"])[0]["id"]
        r2 = list_writing_runs(conn, b1_c2["id"])[0]["id"]
        call_role(conn, "outline", "P1", DEFAULT_PRESET, writing_run_id=r1, config=_TEST_AI_CONFIG, transport=transport)
        call_role(conn, "outline", "P2", DEFAULT_PRESET, writing_run_id=r2, config=_TEST_AI_CONFIG, transport=transport)

        purge_chapter(conn, b1_c1["id"])
        assert conn.execute("SELECT COUNT(*) FROM writing_run WHERE chapter_id = ?", (b1_c1["id"],)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM writing_step WHERE writing_run_id = ?", (r1,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM writing_step WHERE writing_run_id IS NULL").fetchone()[0] == 1
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        delete_book(conn, b1["id"])
        purge_book(conn, b1["id"])
        assert conn.execute("SELECT COUNT(*) FROM writing_run WHERE chapter_id = ?", (b1_c2["id"],)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM writing_step WHERE writing_run_id = ?", (r2,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM writing_run WHERE chapter_id = ?", (b2_c1["id"],)).fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM writing_step WHERE writing_run_id IS NULL").fetchone()[0] == 1
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_pipeline_run_trashed_and_direction_validation(tmp_path: Path, monkeypatch):
    conn, b1, b1_c1, b1_c2, b2, b2_c1 = _seed_sample_books(tmp_path)
    try:
        monkeypatch.setitem(
            writing_run_module._STEP_HANDLERS,
            "outlining",
            lambda c, run, o, cfg, t: None,
        )

        # Định hướng sai
        for bad_dir in ("", "   \n\t ", 123):
            with pytest.raises(ValueError) as exc_empty:
                create_writing_run(conn, b1_c1["id"], bad_dir)  # type: ignore[arg-type]
            assert str(exc_empty.value) == "Hãy gõ định hướng cho chương."

        with pytest.raises(ValueError) as exc_long:
            create_writing_run(conn, b1_c1["id"], "a" * 2001)
        assert str(exc_long.value) == "Định hướng dài quá 2000 ký tự."

        # 2000 ký tự -> được; NFD -> NFC
        nfd_dir = unicodedata.normalize("NFD", "  Định hướng tiếng Việt  ")
        nfc_dir = unicodedata.normalize("NFC", "Định hướng tiếng Việt")
        run_nfc = create_writing_run(conn, b1_c1["id"], nfd_dir)
        assert run_nfc["direction"] == nfc_dir

        run_2000 = create_writing_run(conn, b1_c2["id"], "x" * 2000)
        assert len(run_2000["direction"]) == 2000

        # Chương / sách không tồn tại
        with pytest.raises(LookupError) as exc_no_ch:
            create_writing_run(conn, 9999, "Định hướng")
        assert str(exc_no_ch.value) == "Không tìm thấy chương có id=9999."

        with pytest.raises(LookupError) as exc_no_run:
            approve_outline(conn, 9999, {})
        assert str(exc_no_run.value) == "Không tìm thấy lượt viết có id=9999."

        # Thùng rác chương / sách khi tạo, duyệt, chạy tiếp
        run_err = stop_writing_run(conn, run_nfc["id"])
        assert run_err["status"] == "error"

        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (b1_c1["id"],))
        conn.commit()
        for fn in (
            lambda: create_writing_run(conn, b1_c1["id"], "d"),
            lambda: resume_writing_run(conn, run_err["id"]),
        ):
            with pytest.raises(ValueError) as exc_tr:
                fn()
            assert str(exc_tr.value) == "Chương đang ở thùng rác, không viết được."

        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (b1_c2["id"],))
        conn.commit()
        with pytest.raises(ValueError) as exc_tr_app:
            approve_outline(conn, run_2000["id"], {})
        assert str(exc_tr_app.value) == "Chương đang ở thùng rác, không viết được."

        delete_book(conn, b2["id"])
        with pytest.raises(ValueError) as exc_tr_book:
            create_writing_run(conn, b2_c1["id"], "d")
        assert str(exc_tr_book.value) == "Chương đang ở thùng rác, không viết được."
    finally:
        conn.close()


def test_pipeline_run_create_app_recovers_running_runs(tmp_path: Path):
    db_path = tmp_path / "app_recover.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách khôi phục create_app")
        c1 = create_chapter(conn, book["id"], "Chương 1")
        c2 = create_chapter(conn, book["id"], "Chương 2")
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'd1', 'drafting', '2026-11-13T10:00:00+07:00')",
            (c1["id"],),
        )
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'd2', 'awaiting_outline_approval', '2026-11-13T10:01:00+07:00')",
            (c2["id"],),
        )
        conn.commit()
    finally:
        conn.close()

    create_app(db_path, config_path=tmp_path / "config.toml")

    conn2 = open_database(db_path)
    try:
        r1 = list_writing_runs(conn2, c1["id"])[0]
        r2 = list_writing_runs(conn2, c2["id"])[0]
        assert r1["status"] == "error"
        assert r1["failed_status"] == "drafting"
        assert r1["error"] == "Máy chủ đã tắt khi lượt viết đang chạy."
        assert r2["status"] == "awaiting_outline_approval"
    finally:
        conn2.close()



