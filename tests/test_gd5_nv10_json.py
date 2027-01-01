"""Test GD5-NV10 Nhóm B: tự chữa JSON, chuẩn hóa liệt kê, lọc khóa, giải ID, gọi lại & đếm số lượng, so khóa lời dặn, dò chữ lạ (B1–B7)."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

import httpx
import pytest

from app.pipeline import card_suggest as card_suggest_mod
from app.pipeline import consolidate as consolidate_mod
from app.pipeline import plan_unit as plan_unit_mod
from app.pipeline import refine_patch as refine_patch_mod
from app.pipeline import summarize as summarize_mod
from app.pipeline import update_state as update_state_mod
from app.pipeline.brief import (
    BRIEF_JSON_SCHEMA,
    BRIEF_REQUIRED_TOP_KEYS,
    _check_brief_shape,
    run_brief,
)
from app.pipeline.card_suggest import (
    CARD_SUGGEST_JSON_SCHEMA,
    CARD_SUGGEST_REQUIRED_TOP_KEYS,
    check_card_suggest,
    suggest_character_card,
)
from app.pipeline.consolidate import (
    CONSOLIDATE_ACT_JSON_SCHEMA,
    CONSOLIDATE_ACT_REQUIRED_TOP_KEYS,
    CONSOLIDATE_ARC_JSON_SCHEMA,
    CONSOLIDATE_ARC_REQUIRED_TOP_KEYS,
    consolidate_plot_unit,
)
from app.pipeline.json_normalize import (
    filter_allowed_keys,
    normalize_enum_value,
    repair_and_parse_json_object,
    resolve_entity_id,
)
from app.pipeline.outline import (
    OUTLINE_JSON_SCHEMA,
    OUTLINE_REQUIRED_TOP_KEYS,
    check_outline,
)
from app.pipeline.plan_unit import (
    PLAN_UNIT_SPLIT_ACT_JSON_SCHEMA,
    PLAN_UNIT_SPLIT_ACT_REQUIRED_TOP_KEYS,
    PLAN_UNIT_SPLIT_ARC_JSON_SCHEMA,
    PLAN_UNIT_SPLIT_ARC_REQUIRED_TOP_KEYS,
    suggest_plot_unit_plan,
)
from app.pipeline.refine import run_refine
from app.pipeline.refine_patch import (
    REFINE_PATCH_JSON_SCHEMA,
    REFINE_PATCH_REQUIRED_TOP_KEYS,
    _REFINE_PATCH_TASK_PROMPT,
    parse_refine_patch_output,
)
from app.pipeline.summarize import (
    SUMMARIZE_JSON_SCHEMA,
    SUMMARIZE_REQUIRED_TOP_KEYS,
    apply_summary,
    run_summarize,
)
from app.pipeline.update_state import (
    UPDATE_STATE_JSON_SCHEMA,
    UPDATE_STATE_REQUIRED_TOP_KEYS,
    apply_update_state,
    check_update_state,
    run_update_state,
)
from app.pipeline.writing_run import approve_outline, create_writing_run
from app.pipeline.writing_step import call_role_json
from app.preset import get_effective_preset, update_preset
from app.storage import (
    create_book,
    create_chapter,
    list_findings,
    open_database,
    save_chapter_content,
)
from app.style_check.foreign_script import scan_foreign_script
from app.world import (
    close_plot_unit,
    create_character,
    create_plot_unit,
    create_story_fact,
    update_setting_profile,
)


_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 120,
        "stream_gap_timeout_s": 60,
        "retry_count": 1,
    },
    "defaults": {
        "chat_model": "test-model",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "test_provider",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-test-key",
        }
    ],
    "model": [
        {
            "name": "test-model",
            "provider": "test_provider",
            "max_output_tokens": 4096,
        }
    ],
}


def _stream_resp(content: str, finish_reason: str = "stop") -> httpx.Response:
    chunk = json.dumps(
        {
            "choices": [{"delta": {"content": content}, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 40},
        },
        ensure_ascii=False,
    )
    return httpx.Response(
        200,
        content=f"data: {chunk}\n\ndata: [DONE]\n\n".encode("utf-8"),
        headers={"content-type": "text/event-stream"},
    )


def _queued_transport(responses: list[str]) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    recorded: list[dict[str, Any]] = []
    queue = list(responses)

    def _handler(request: httpx.Request) -> httpx.Response:
        recorded.append(json.loads(request.read().decode("utf-8")))
        text = queue.pop(0) if queue else "{}"
        return _stream_resp(text)

    return httpx.MockTransport(_handler), recorded


# =============================================================================
# B1 — Tự chữa JSON bằng mã trước khi tốn lần gọi lại
# =============================================================================


def test_b1_repair_json_three_cases_and_no_repair_for_truncated(tmp_path: Path) -> None:
    # 1. Chữ thừa hai đầu + ngoặc nằm trong chuỗi không bị tính nhầm
    raw1 = 'Đây là kết quả của bạn:\n{"text": "có ngoặc } và { trong chuỗi", "ok": true}\nChúc bạn viết tốt!'
    d1, errs1, rep1 = repair_and_parse_json_object(raw1)
    assert errs1 == []
    assert d1 == {"text": "có ngoặc } và { trong chuỗi", "ok": True}
    assert any(r["code"] == "json_repaired" and r["kind"] == "extract_json_block" for r in rep1)

    # 2. Dấu phẩy thừa trước } và ] nhưng giữ nguyên dấu phẩy nằm trong chuỗi
    raw2 = '{"msg": "giữ nguyên ,} và ,]", "items": [1, 2,], "nested": {"a": 1,},}'
    d2, errs2, rep2 = repair_and_parse_json_object(raw2)
    assert errs2 == []
    assert d2 == {"msg": "giữ nguyên ,} và ,]", "items": [1, 2], "nested": {"a": 1}}
    assert any(r["code"] == "json_repaired" and r["kind"] == "strip_trailing_comma" for r in rep2)

    # 3. Mảng một phần tử là đối tượng
    raw3 = '[{"name": "Lan"}]'
    d3, errs3, rep3 = repair_and_parse_json_object(raw3)
    assert errs3 == []
    assert d3 == {"name": "Lan"}
    assert any(r["code"] == "json_repaired" and r["kind"] == "unwrap_single_element_array" for r in rep3)

    # 4. JSON bị cắt dở (hết trần) -> KHÔNG chữa, vẫn là lỗi
    raw_trunc = '{"name": "Lan", "items": [1, 2'
    d_trunc, errs_trunc, rep_trunc = repair_and_parse_json_object(raw_trunc)
    assert d_trunc is None
    assert errs_trunc and errs_trunc[0]["code"] == "json"
    assert rep_trunc == []

    # 5. Qua call_role_json: không tốn lần gọi lại và ghi dòng json_repaired vào gate_results_json
    conn = open_database(tmp_path / "b1.db")
    try:
        book = create_book(conn, "Truyện B1")
        preset = get_effective_preset(conn, book["id"])
        transport, recorded = _queued_transport([raw1])
        out = call_role_json(
            conn,
            "outline",
            "Hãy trả JSON",
            preset,
            check=lambda _d: [],
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert len(recorded) == 1
        assert out["result"] == "passed"
        step_row = conn.execute("SELECT gate_results_json FROM writing_step ORDER BY id DESC LIMIT 1").fetchone()
        gates = json.loads(step_row["gate_results_json"])
        assert any(r["code"] == "json_repaired" for r in gates[0].get("repairs", []))

        # 6. Chế độ vá refine_patch cũng dùng chung tự chữa JSON
        raw_patch = 'Dưới đây là bản vá:\n[{"patches": [], "no_change": ["m-1",], "notes": [],}]\nHết.'
        parsed_patch = parse_refine_patch_output(raw_patch)
        assert parsed_patch["ok"] is True
        assert parsed_patch["no_change"] == ["M-1"]
        assert any(r["code"] == "json_repaired" for r in parsed_patch["repairs"])
    finally:
        conn.close()


# =============================================================================
# B2 — Chuẩn hóa nhẹ khóa và giá trị liệt kê
# =============================================================================


def test_b2_normalize_enum_values_and_reject_unknown() -> None:
    allowed = {"location", "body_state", "possession"}
    assert normalize_enum_value("Location ", allowed) == "location"
    assert normalize_enum_value("LOCATION", allowed) == "location"
    assert normalize_enum_value("body-state", allowed) == "body_state"
    assert normalize_enum_value("BODY-STATE ", allowed) == "body_state"
    assert normalize_enum_value("unknown_place", allowed) is None

    # Kiểm qua check_update_state: "Location " và "SET " khớp được không tốn gọi lại; giá trị lạ vẫn là lỗi
    known = {"characters": {"C-1": "main"}, "state_rows": {}, "goals": {}, "present_characters": ["C-1"]}
    ok_data = {
        "review": "Ổn.",
        "state_changes": [
            {
                "subject": "C-1",
                "attr_key": "Location ",
                "op": "SET ",
                "row_id": None,
                "new_value": "Quán trà",
                "when": "NOW ",
                "event_ref": 0,
                "quote": "Lan tới quán trà.",
            }
        ],
        "relation_changes": [],
        "goal_changes": [],
    }
    assert check_update_state(ok_data, "Lan tới quán trà.", known) == []

    bad_data = {
        "review": "Lỗi.",
        "state_changes": [
            {
                "subject": "C-1",
                "attr_key": "weird_attr",
                "op": "set",
                "row_id": None,
                "new_value": "Quán trà",
                "when": "now",
                "event_ref": 0,
                "quote": "Lan tới quán trà.",
            }
        ],
        "relation_changes": [],
        "goal_changes": [],
    }
    bad_errs = check_update_state(bad_data, "Lan tới quán trà.", known)
    assert any("attr_key" in e["message"] for e in bad_errs)


# =============================================================================
# B3 — Chỉ nhận khóa được phép khi lưu DB; giữ nguyên save_checkpoint
# =============================================================================


def test_b3_filter_allowed_keys_on_outline_brief_and_keep_checkpoint(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "b3.db")
    try:
        book = create_book(conn, "Truyện B3")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        update_setting_profile(conn, book["id"], {"pov_character_id": lan["id"]})
        update_preset(conn, book["id"], {"plot_density": "slice_of_life", "brief_enabled": True, "auto_refine": False})
        ch = create_chapter(conn, book["id"], "Chương 1", number=1)

        from tests.test_gd5_nv10_safety import _valid_brief_dict, _valid_outline_dict

        dirty_outline = _valid_outline_dict(lan["id"], minh["id"])
        dirty_outline["extra_top_junk"] = "rác"
        dirty_outline["scenes"][0]["extra_scene_junk"] = 123
        dirty_outline["scenes"][0]["beats"][0]["extra_beat_junk"] = "bỏ đi"

        dirty_brief = _valid_brief_dict(lan["id"], minh["id"])
        dirty_brief["extra_brief_junk"] = "không được lưu"
        dirty_brief["scenes"][0]["extra_scene_junk"] = True

        # Lưu outline qua approve_outline (tạo lượt viết bằng transport giả trước)
        t_out, _ = _queued_transport([json.dumps(dirty_outline, ensure_ascii=False)])
        run = create_writing_run(conn, ch["id"], "Mở đầu", config=_TEST_AI_CONFIG, transport=t_out, ignore_previous_resave=True)
        assert run["status"] == "awaiting_outline_approval"

        # Kiểm normalized_outline trong gate_results_json đã sạch khóa lạ
        step_row = conn.execute(
            "SELECT gate_results_json FROM writing_step WHERE writing_run_id = ? AND role = 'outline' ORDER BY id DESC LIMIT 1",
            (run["id"],),
        ).fetchone()
        saved_norm = json.loads(step_row["gate_results_json"])[0]["normalized_outline"]
        assert "extra_top_junk" not in saved_norm
        assert "extra_scene_junk" not in saved_norm["scenes"][0]
        assert "extra_beat_junk" not in saved_norm["scenes"][0]["beats"][0]

        # Lưu brief qua run_brief -> chapter_plan.brief_json không còn khóa lạ
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) VALUES (?, ?, '2026-12-15T10:00:00Z', '2026-12-15T10:00:00Z')",
            (ch["id"], json.dumps(filter_allowed_keys(dirty_outline, OUTLINE_JSON_SCHEMA), ensure_ascii=False)),
        )
        conn.commit()
        t_br, _ = _queued_transport([json.dumps(dirty_brief, ensure_ascii=False)])
        run_brief(conn, ch["id"], config=_TEST_AI_CONFIG, transport=t_br)
        plan_row = conn.execute("SELECT brief_json FROM chapter_plan WHERE chapter_id = ?", (ch["id"],)).fetchone()
        saved_brief = json.loads(plan_row["brief_json"])
        assert "extra_brief_junk" not in saved_brief
        assert "extra_scene_junk" not in saved_brief["scenes"][0]

        # Kiểm save_checkpoint.output_json của summarize giữ nguyên khóa lạ không lọc
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        ver2 = save_chapter_content(conn, ch2["id"], "Lan bước vào sân gạch và chào Minh.")
        raw_sum = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Sân gạch",
                    "time_of_day": "morning",
                    "time_expr": {"text": "", "anchor": "previous_scene", "offset_days": 0, "certainty": "unknown"},
                    "present": [{"character": f"C-{lan['id']}", "mode": "active"}],
                    "summary": "Lan bước vào sân.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Lan chào Minh ở sân gạch.",
                    "participants": [f"C-{lan['id']}"],
                    "hidden_witnesses": [],
                    "kind": "talk",
                    "quote": "Lan bước vào sân gạch và chào Minh.",
                }
            ],
            "chapter_summary": ("Lan bước vào sân gạch buổi sáng sớm và cất tiếng chào Minh đang đứng gần cửa gỗ trước khi hai người bắt đầu công việc. " * 4).strip(),
            "one_line": "Lan gặp Minh ở sân gạch.",
            "new_names": [],
            "ends_at": {"location": "Sân gạch", "hanging": "Hai người trò chuyện."},
            "extra_checkpoint_key": "phải giữ nguyên",
        }
        t_sum, _ = _queued_transport([json.dumps(raw_sum, ensure_ascii=False)])
        run_summarize(conn, ch2["id"], config=_TEST_AI_CONFIG, transport=t_sum)
        from app.storage import get_save_checkpoint

        cp_row = get_save_checkpoint(conn, ver2["id"], "summarize")
        assert cp_row is not None
        assert json.loads(cp_row["output_json"])["extra_checkpoint_key"] == "phải giữ nguyên"
    finally:
        conn.close()


# =============================================================================
# B4 — Bộ giải ID dùng chung
# =============================================================================


def test_b4_resolve_entity_id_variants_ambiguous_and_not_allowed() -> None:
    chars = [
        {"id": 12, "name": "Lan", "aliases": ["Cô Lan"], "deleted": 0},
        {"id": 15, "name": "Minh", "aliases": ["Anh Ba"], "deleted": 0},
        {"id": 16, "name": "Hoàng", "aliases": ["Anh Ba"], "deleted": 0},
    ]
    allowed = {"C-12", "C-15", "C-16"}

    for raw in ("C-12", "c-12", " C-12 ", "C12", "c12", 12, "12", "Lan (C-12)", "C-12 (Lan)", "Lan", "Cô Lan"):
        resolved, err = resolve_entity_id(raw, "C", allowed_ids=allowed, allow_bare_int=True, characters=chars)
        assert resolved == "C-12", f"Thất bại với {raw!r}: {err}"
        assert err is None

    # Tên khớp hai người -> lỗi mơ hồ, không đoán
    res_amb, err_amb = resolve_entity_id("Anh Ba", "C", allowed_ids=allowed, characters=chars)
    assert res_amb is None and err_amb == "ambiguous"

    # ID giải được nhưng không nằm trong danh sách cho phép -> lỗi
    res_bad, err_bad = resolve_entity_id("C-99", "C", allowed_ids=allowed, characters=chars)
    assert res_bad is None and err_bad == "not_allowed"

    # Kiểm trên check_update_state với dạng viết lệch c-12, C12, Lan (C-12)
    known = {
        "characters": {"C-12": "main", "C-15": "support"},
        "character_list": chars[:2],
        "state_rows": {},
        "goals": {},
        "present_characters": ["C-12", "C-15"],
    }
    us_data = {
        "review": "Ổn.",
        "state_changes": [
            {"subject": "c12", "attr_key": "location", "op": "set", "row_id": None, "new_value": "Chợ", "when": "now", "event_ref": 0, "quote": "Lan đi chợ."},
        ],
        "relation_changes": [
            {"from": "Lan (C-12)", "to": "C-15 (Minh)", "note": "Thân hơn", "event_ref": 0, "quote": "Lan đi chợ."},
        ],
        "goal_changes": [],
    }
    assert check_update_state(us_data, "Lan đi chợ.", known) == []


# =============================================================================
# B5 — Gọi lại kèm ngữ cảnh gốc cho mọi vai trả JSON + đếm số lượng
# =============================================================================


def test_b5_retry_includes_original_context_for_all_json_roles(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "b5_retry.db")
    try:
        book = create_book(conn, "Truyện B5")
        preset = get_effective_preset(conn, book["id"])
        for role in ("outline", "brief", "summarize", "update_state", "card_suggest", "plan_unit", "consolidate"):
            t, recorded = _queued_transport(['{"sai": true}', '{"ok": true}'])
            call_role_json(
                conn,
                role,
                f"Ngữ cảnh gốc của vai {role}",
                preset,
                check=lambda d: [] if d.get("ok") else [{"code": "TEST", "message": "Thiếu ok"}],
                config=_TEST_AI_CONFIG,
                transport=t,
            )
            assert len(recorded) == 2
            retry_msgs = recorded[1]["messages"]
            # Phải giữ ngữ cảnh gốc (tin nhắn user đầu), câu trả lời lần trước (assistant), và lỗi (user)
            assert any(m["role"] == "user" and f"Ngữ cảnh gốc của vai {role}" in m["content"] for m in retry_msgs)
            assert any(m["role"] == "assistant" and '{"sai": true}' in m["content"] for m in retry_msgs)
            assert any(m["role"] == "user" and "Thiếu ok" in m["content"] for m in retry_msgs)
    finally:
        conn.close()


def test_b5_refine_patch_retry_includes_context_previous_reply_and_reason(tmp_path: Path) -> None:
    """Điểm 5: chế độ vá của Sửa văn gặp JSON hỏng ở lần 1 -> lần gọi lại giữ ngữ cảnh gốc, câu trả lời trước và lý do."""
    conn = open_database(tmp_path / "b5_refine_patch_retry.db")
    try:
        book = create_book(conn, "Truyện B5 Vá")
        update_preset(conn, book["id"], {"refine_unit": "patch"})
        ch = create_chapter(conn, book["id"], "Chương 1", number=1)
        draft_text = (
            "Lan ngồi dưới hiên nhà nhìn mưa rơi lất phất trên sân gạch cũ.\n\n"
            "Minh bước vào cổng, khép chiếc ô vải lại rồi đặt xuống bên thềm gỗ.\n\n"
            "Hai người im lặng nghe tiếng gió thổi qua rặng tre ngoài ngõ trước khi Lan lên tiếng hỏi."
        )
        save_chapter_content(conn, ch["id"], draft_text)

        bad_first_reply = "{day la json bi hong khong dong ngoac"
        good_second_reply = json.dumps(
            {
                "patches": [
                    {
                        "para": 1,
                        "find": "trên sân gạch cũ.",
                        "replace": "trên mặt sân gạch cũ.",
                        "fixes": ["so-tay"],
                        "why": "Cụ thể hơn.",
                    }
                ],
                "no_change": [],
                "notes": [],
            },
            ensure_ascii=False,
        )
        t, recorded = _queued_transport([bad_first_reply, good_second_reply])
        res = run_refine(conn, ch["id"], config=_TEST_AI_CONFIG, transport=t)

        assert res["refined"] is True
        assert len(recorded) == 2
        retry_msgs = recorded[1]["messages"]
        assert any(
            m["role"] == "user" and "[1] Lan ngồi dưới hiên nhà" in m["content"]
            for m in retry_msgs
        )
        assert any(
            m["role"] == "assistant" and bad_first_reply in m["content"]
            for m in retry_msgs
        )
        assert any(
            m["role"] == "user"
            and "Bản vá trước của bạn không dùng được vì:" in m["content"]
            and "JSON" in m["content"]
            for m in retry_msgs
        )
    finally:
        conn.close()


def test_b5_new_count_checks_pass_and_exceed() -> None:
    from tests.test_gd5_nv10_safety import _valid_brief_dict, _valid_outline_dict

    # 1. outline.recall_queries <= 6 đạt, > 6 trượt
    ok_outline = _valid_outline_dict(1, 2)
    ok_outline["recall_queries"] = [f"Điều {i}" for i in range(6)]
    assert check_outline(ok_outline, {"C-1", "C-2"}) == []

    bad_outline = _valid_outline_dict(1, 2)
    bad_outline["recall_queries"] = [f"Điều {i}" for i in range(7)]
    errs_out = check_outline(bad_outline, {"C-1", "C-2"})
    assert any("recall_queries" in e["message"] and "6" in e["message"] for e in errs_out)

    # 2. brief.callbacks <= 5 đạt, > 5 trượt
    outline_ref = _valid_outline_dict(1, 2)
    ok_brief = _valid_brief_dict(1, 2)
    ok_brief["scenes"][0]["callbacks"] = [{"id": f"E-{i}", "how": "nhắc"} for i in range(1, 6)]
    assert _check_brief_shape(ok_brief, [1, 2], outline_ref) == []

    bad_brief = _valid_brief_dict(1, 2)
    bad_brief["scenes"][0]["callbacks"] = [{"id": f"E-{i}", "how": "nhắc"} for i in range(1, 7)]
    errs_br = _check_brief_shape(bad_brief, [1, 2], outline_ref)
    assert any("callbacks" in e["message"] and "5" in e["message"] for e in errs_br)

    # 3. update_state.review <= 1200 ký tự đạt, > 1200 trượt
    base_us = {"review": "a" * 1200, "state_changes": [], "relation_changes": [], "goal_changes": []}
    assert check_update_state(base_us, "văn", {}) == []
    too_long_us = {"review": "a" * 1201, "state_changes": [], "relation_changes": [], "goal_changes": []}
    errs_us = check_update_state(too_long_us, "văn", {})
    assert any("review" in e["message"] and "1200" in e["message"] for e in errs_us)


# =============================================================================
# B6 — Test so khóa khuôn JSON giữa lời dặn và mã kiểm
# =============================================================================


def _extract_prompt_json_templates(prompt_text: str) -> list[dict[str, Any]]:
    """Trích các đối tượng JSON khuôn mẫu trong phần TRẢ VỀ JSON của file lời dặn."""
    idx = prompt_text.find("TRẢ VỀ JSON")
    section = prompt_text[idx:] if idx >= 0 else prompt_text
    # Chuẩn hóa chú thích ví dụ 'null hoặc {...}', '[MỤC]' không hợp lệ JSON thuần
    cleaned = re.sub(r"\bnull\s+hoặc\s+(?=\{)", "", section)
    cleaned = re.sub(r"\[MỤC\]", "[{}]", cleaned)

    templates: list[dict[str, Any]] = []
    pos = 0
    while pos < len(cleaned):
        brace = cleaned.find("{", pos)
        if brace < 0:
            break
        # Quét khối cân bằng ngoặc
        depth = 0
        in_str = False
        esc = False
        end = -1
        for i in range(brace, len(cleaned)):
            ch = cleaned[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end < 0:
            break
        snippet = cleaned[brace:end]
        try:
            obj = json.loads(snippet)
            if isinstance(obj, dict):
                templates.append(obj)
        except json.JSONDecodeError:
            pass
        pos = end
    return templates


def _collect_schema_paths(node: Any, prefix: str = "") -> set[str]:
    paths: set[str] = set()
    if isinstance(node, dict):
        if "*" in node:
            return paths
        for k, v in node.items():
            # Bỏ khóa giữ chỗ tiếng Việt trong mẫu prompt như "khóa phần"
            if k == "khóa phần":
                continue
            full = f"{prefix}.{k}" if prefix else k
            paths.add(full)
            paths |= _collect_schema_paths(v, full)
    elif isinstance(node, list) and node:
        paths |= _collect_schema_paths(node[0], f"{prefix}[]")
    return paths


def _compare_prompt_and_code_schema(
    prompt_obj: dict[str, Any],
    code_schema: dict[str, Any],
    required_top_keys: tuple[str, ...],
) -> list[str]:
    errors: list[str] = []
    prompt_paths = _collect_schema_paths(prompt_obj)
    code_paths = _collect_schema_paths(code_schema)

    unknown_in_code = sorted(prompt_paths - code_paths)
    for p in unknown_in_code:
        errors.append(f"Khóa '{p}' có trong lời dặn nhưng mã kiểm không biết.")

    prompt_top_keys = set(prompt_obj.keys())
    for req in required_top_keys:
        if req not in prompt_top_keys:
            errors.append(f"Khóa bắt buộc '{req}' trong mã kiểm nhưng lời dặn không có.")
    return errors


def test_b6_prompt_json_keys_match_validators_and_detect_drift() -> None:
    prompts_dir = Path(__file__).resolve().parent.parent / "app" / "pipeline" / "prompts"

    # 1. Các vai đơn khuôn
    single_roles = [
        ("outline.md", OUTLINE_JSON_SCHEMA, OUTLINE_REQUIRED_TOP_KEYS),
        ("brief.md", BRIEF_JSON_SCHEMA, BRIEF_REQUIRED_TOP_KEYS),
        ("summarize.md", SUMMARIZE_JSON_SCHEMA, SUMMARIZE_REQUIRED_TOP_KEYS),
        ("update_state.md", UPDATE_STATE_JSON_SCHEMA, UPDATE_STATE_REQUIRED_TOP_KEYS),
        ("card_suggest.md", CARD_SUGGEST_JSON_SCHEMA, CARD_SUGGEST_REQUIRED_TOP_KEYS),
        ("consolidate.md", CONSOLIDATE_ACT_JSON_SCHEMA, CONSOLIDATE_ACT_REQUIRED_TOP_KEYS),
        ("consolidate_arc.md", CONSOLIDATE_ARC_JSON_SCHEMA, CONSOLIDATE_ARC_REQUIRED_TOP_KEYS),
    ]
    for filename, schema, req_keys in single_roles:
        text = (prompts_dir / filename).read_text(encoding="utf-8")
        templates = _extract_prompt_json_templates(text)
        assert templates, f"Không trích được khuôn JSON từ {filename}"
        diffs = _compare_prompt_and_code_schema(templates[0], schema, req_keys)
        assert diffs == [], f"Lệch khóa ở {filename}: {diffs}"

    # 2. plan_unit.md: Việc A (split_arc), Việc B (split_act), và Mỗi MỤC (hidden_threads[])
    pu_text = (prompts_dir / "plan_unit.md").read_text(encoding="utf-8")
    pu_templates = _extract_prompt_json_templates(pu_text)
    assert len(pu_templates) == 3
    item_tpl = pu_templates[2]
    tpl_arc = json.loads(json.dumps(pu_templates[0]))
    tpl_arc["acts"][0]["hidden_threads"] = [item_tpl]
    tpl_act = json.loads(json.dumps(pu_templates[1]))
    tpl_act["hidden_threads"] = [item_tpl]
    assert _compare_prompt_and_code_schema(tpl_arc, PLAN_UNIT_SPLIT_ARC_JSON_SCHEMA, PLAN_UNIT_SPLIT_ARC_REQUIRED_TOP_KEYS) == []
    assert _compare_prompt_and_code_schema(tpl_act, PLAN_UNIT_SPLIT_ACT_JSON_SCHEMA, PLAN_UNIT_SPLIT_ACT_REQUIRED_TOP_KEYS) == []

    # 3. refine_patch: khuôn JSON nằm ở _REFINE_PATCH_TASK_PROMPT
    rp_templates = _extract_prompt_json_templates(_REFINE_PATCH_TASK_PROMPT)
    assert rp_templates
    assert _compare_prompt_and_code_schema(rp_templates[0], REFINE_PATCH_JSON_SCHEMA, REFINE_PATCH_REQUIRED_TOP_KEYS) == []

    # 4. Ca tự làm lệch: đổi tên một khóa trong bản chép lời dặn -> phải trượt!
    outline_text = (prompts_dir / "outline.md").read_text(encoding="utf-8")
    drifted_text = outline_text.replace('"recall_queries":', '"recall_questions":', 1)
    drifted_tpl = _extract_prompt_json_templates(drifted_text)[0]
    drifted_diffs = _compare_prompt_and_code_schema(drifted_tpl, OUTLINE_JSON_SCHEMA, OUTLINE_REQUIRED_TOP_KEYS)
    assert drifted_diffs, "Ca tự làm lệch khóa phải phát hiện ra sai lệch!"
    assert any("recall_questions" in d for d in drifted_diffs)
    assert any("recall_queries" in d for d in drifted_diffs)


def test_b6_validators_enforce_declared_json_schemas(monkeypatch: pytest.MonkeyPatch) -> None:
    """Điểm 4: ở 6 vai trả JSON, mã kiểm thật dùng hằng *_JSON_SCHEMA — bỏ khóa cần thiết khỏi khuôn phải làm mã kiểm báo lỗi."""
    # 1. summarize
    chapter_txt = "Lan ngồi dưới hiên nhà nhìn mưa rơi. Một lát sau Lan đứng dậy khép cửa gỗ lại."
    valid_summary = {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Hiên nhà",
                "time_of_day": "morning",
                "time_expr": {"text": "Sáng", "anchor": "previous_chapter", "offset_days": 0, "certainty": "exact"},
                "present": [{"character": "C-1", "mode": "active"}],
                "summary": "Lan ngồi dưới hiên nhà nhìn mưa rồi đứng dậy khép cửa gỗ.",
            }
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Lan ngồi dưới hiên nhà nhìn mưa rơi.",
                "participants": ["C-1"],
                "hidden_witnesses": [],
                "kind": "action",
                "quote": "Lan ngồi dưới hiên nhà nhìn mưa rơi.",
            },
            {
                "scene_index": 1,
                "content": "Lan đứng dậy khép cửa gỗ lại.",
                "participants": ["C-1"],
                "hidden_witnesses": [],
                "kind": "action",
                "quote": "Một lát sau Lan đứng dậy khép cửa gỗ lại.",
            },
        ],
        "chapter_summary": (
            "Buổi sáng trời đổ mưa nhẹ, Lan ngồi lặng lẽ dưới hiên nhà nhìn nước chảy qua mái ngói cũ. "
            "Khi gió tạt mạnh hơn, Lan đứng dậy khép cánh cửa gỗ lại để tránh ướt sàn nhà. "
        ) * 3,
        "one_line": "Lan ngồi ngắm mưa dưới hiên rồi khép cửa gỗ lại.",
        "new_names": [],
        "ends_at": {"location": "Hiên nhà", "hanging": ""},
        "speakers": [],
        "character_traces": [],
        "hard_facts": [],
    }
    assert summarize_mod.check_summary(valid_summary, chapter_txt, {"C-1"}) == []
    trimmed_sum_schema = {k: v for k, v in SUMMARIZE_JSON_SCHEMA.items() if k != "chapter_summary"}
    with monkeypatch.context() as mp:
        mp.setattr(summarize_mod, "SUMMARIZE_JSON_SCHEMA", trimmed_sum_schema)
        errs = summarize_mod.check_summary(valid_summary, chapter_txt, {"C-1"})
        assert any(e["code"] == "S1" and "chapter_summary" in e["message"] for e in errs)

    # 2. update_state
    valid_us = {
        "review": "Ổn.",
        "state_changes": [],
        "relation_changes": [],
        "goal_changes": [],
    }
    assert update_state_mod.check_update_state(valid_us, "Lan ngồi dưới hiên nhà.", {}) == []
    trimmed_us_schema = {k: v for k, v in UPDATE_STATE_JSON_SCHEMA.items() if k != "review"}
    with monkeypatch.context() as mp:
        mp.setattr(update_state_mod, "UPDATE_STATE_JSON_SCHEMA", trimmed_us_schema)
        errs = update_state_mod.check_update_state(valid_us, "Lan ngồi dưới hiên nhà.", {})
        assert any(e["code"] == "U1" and "review" in e["message"] for e in errs)

    # 3. card_suggest
    valid_cs = {
        "routed": [],
        "filtered": [],
        "similar_to": [],
        "options": [
            {"summary": "Hướng 1", "fields": {"identity": "Thợ may"}},
            {"summary": "Hướng 2", "fields": {"identity": "Thợ thêu"}},
            {"summary": "Hướng 3", "fields": {"identity": "Thợ vẽ"}},
        ],
        "thin": {},
    }
    assert card_suggest_mod.check_card_suggest(valid_cs, {"identity"}) == []
    trimmed_cs_schema = {k: v for k, v in CARD_SUGGEST_JSON_SCHEMA.items() if k != "options"}
    with monkeypatch.context() as mp:
        mp.setattr(card_suggest_mod, "CARD_SUGGEST_JSON_SCHEMA", trimmed_cs_schema)
        errs = card_suggest_mod.check_card_suggest(valid_cs, {"identity"})
        assert any(e["code"] == "C1" and "options" in e["message"] for e in errs)

    # 4. plan_unit (split_arc và split_act)
    valid_arc = {"acts": [{"title": "Hồi 1", "stages": ["Chặng 1"]}]}
    assert plan_unit_mod.check_plan_unit(valid_arc, "split_arc") == []
    trimmed_arc_schema = {k: v for k, v in PLAN_UNIT_SPLIT_ARC_JSON_SCHEMA.items() if k != "acts"}
    with monkeypatch.context() as mp:
        mp.setattr(plan_unit_mod, "PLAN_UNIT_SPLIT_ARC_JSON_SCHEMA", trimmed_arc_schema)
        errs = plan_unit_mod.check_plan_unit(valid_arc, "split_arc")
        assert any(e["code"] == "PU1" and "acts" in e["message"] for e in errs)

    valid_act = {"stages": ["Chặng mở đầu"]}
    assert plan_unit_mod.check_plan_unit(valid_act, "split_act") == []
    trimmed_act_schema = {k: v for k, v in PLAN_UNIT_SPLIT_ACT_JSON_SCHEMA.items() if k != "stages"}
    with monkeypatch.context() as mp:
        mp.setattr(plan_unit_mod, "PLAN_UNIT_SPLIT_ACT_JSON_SCHEMA", trimmed_act_schema)
        errs = plan_unit_mod.check_plan_unit(valid_act, "split_act")
        assert any(e["code"] == "PU1" and "stages" in e["message"] for e in errs)

    # 5. consolidate (act và arc)
    valid_cons_act = {
        "act_summary": "Tóm tắt hồi.",
        "character_now": [],
        "ledger_mismatch": [],
        "arc_so_far": "Đoạn đầu arc.",
    }
    assert consolidate_mod.check_consolidate(valid_cons_act, "act") == []
    trimmed_cons_act = {k: v for k, v in CONSOLIDATE_ACT_JSON_SCHEMA.items() if k != "act_summary"}
    with monkeypatch.context() as mp:
        mp.setattr(consolidate_mod, "CONSOLIDATE_ACT_JSON_SCHEMA", trimmed_cons_act)
        errs = consolidate_mod.check_consolidate(valid_cons_act, "act")
        assert any(e["code"] == "CS1" and "act_summary" in e["message"] for e in errs)

    valid_cons_arc = {"arc_summary": "Tóm tắt arc.", "book_so_far": "Toàn truyện."}
    assert consolidate_mod.check_consolidate(valid_cons_arc, "arc") == []
    trimmed_cons_arc = {k: v for k, v in CONSOLIDATE_ARC_JSON_SCHEMA.items() if k != "arc_summary"}
    with monkeypatch.context() as mp:
        mp.setattr(consolidate_mod, "CONSOLIDATE_ARC_JSON_SCHEMA", trimmed_cons_arc)
        errs = consolidate_mod.check_consolidate(valid_cons_arc, "arc")
        assert any(e["code"] == "CS1" and "arc_summary" in e["message"] for e in errs)

    # 6. refine_patch
    valid_patch_raw = json.dumps(
        {
            "patches": [
                {
                    "para": 1,
                    "find": "cũ",
                    "replace": "mới",
                    "fixes": ["so-tay"],
                    "why": "Sửa gọn.",
                }
            ],
            "no_change": [],
            "notes": [],
        },
        ensure_ascii=False,
    )
    assert refine_patch_mod.parse_refine_patch_output(valid_patch_raw)["ok"] is True
    trimmed_rp_schema = {
        **REFINE_PATCH_JSON_SCHEMA,
        "patches": [{k: v for k, v in REFINE_PATCH_JSON_SCHEMA["patches"][0].items() if k != "replace"}],
    }
    with monkeypatch.context() as mp:
        mp.setattr(refine_patch_mod, "REFINE_PATCH_JSON_SCHEMA", trimmed_rp_schema)
        res_rp = refine_patch_mod.parse_refine_patch_output(valid_patch_raw)
        assert res_rp["ok"] is False
        assert any(e["code"] == "json" for e in res_rp["errors"])


# =============================================================================
# B7 — Dò chữ lạ bằng mã
# =============================================================================


def test_b7_foreign_script_scanner_and_integration(tmp_path: Path) -> None:
    # Dương tính: Hán, Hàn, Nhật, tiếng Anh quá ngưỡng
    assert scan_foreign_script("Anh ấy nói 你好 rồi bước đi.")
    assert scan_foreign_script("Cô gái mỉm cười bảo 안녕하세요.")
    assert scan_foreign_script("Trên bảng ghi chữ こんにちは rất rõ.")
    assert scan_foreign_script("Cậu mở system update config panel để xem.")

    # Âm tính: văn Việt thuần và văn Việt có 1 từ mượn
    assert scan_foreign_script("Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.") == []
    assert scan_foreign_script("Cô ấy mở laptop lên kiểm tra sổ sách rồi tắt máy.") == []

    # Tích hợp vào summarize + update_state -> ghi finding mức observe, không chặn
    conn = open_database(tmp_path / "b7.db")
    try:
        book = create_book(conn, "Truyện B7")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        ch = create_chapter(conn, book["id"], "Chương 1", number=1)
        ver = save_chapter_content(conn, ch["id"], "Lan bước vào sân gạch buổi sáng.")
        sum_payload = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Sân gạch",
                    "time_of_day": "morning",
                    "time_expr": {"text": "", "anchor": "previous_scene", "offset_days": 0, "certainty": "unknown"},
                    "present": [{"character": f"C-{lan['id']}", "mode": "active"}],
                    "summary": "Lan chào bằng tiếng こんにちは ở sân gạch.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Lan mở cửa sân.",
                    "participants": [f"C-{lan['id']}"],
                    "hidden_witnesses": [],
                    "kind": "action",
                    "quote": "Lan bước vào sân gạch buổi sáng.",
                }
            ],
            "chapter_summary": ("Lan bước vào sân gạch buổi sáng yên tĩnh rồi kiểm tra công việc thường ngày trước khi quay vào trong nhà cất đồ đạc gọn gàng. " * 4).strip(),
            "one_line": "Lan kiểm tra sân gạch.",
            "new_names": [],
            "ends_at": {"location": "Sân gạch", "hanging": "Tiếp tục làm việc."},
        }
        apply_summary(conn, ch["id"], ver["id"], sum_payload)
        us_payload = {
            "review": "Ổn.",
            "state_changes": [
                {
                    "subject": f"C-{lan['id']}",
                    "attr_key": "mood",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Vui vẻ 你好",
                    "when": None,
                    "event_ref": 0,
                    "quote": "Lan bước vào sân gạch buổi sáng.",
                }
            ],
            "relation_changes": [],
            "goal_changes": [],
        }
        apply_update_state(conn, ch["id"], ver["id"], us_payload)
        findings = list_findings(conn, ch["id"])
        rule_ids = {f["rule_id"] for f in findings}
        assert "FOREIGN_SCRIPT_SUMMARY" in rule_ids
        assert "FOREIGN_SCRIPT_STATE" in rule_ids
        for f in findings:
            if f["rule_id"] in ("FOREIGN_SCRIPT_SUMMARY", "FOREIGN_SCRIPT_STATE"):
                assert f["severity"] == "observe"
    finally:
        conn.close()
