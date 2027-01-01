"""Bộ kiểm thử cho vai update_state (P1–P8): normalize_quote, ghép đầu vào, U1–U3, áp sổ, hoàn tác, chạy lại, API và UI."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
from typing import Any
import unicodedata

from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import save_config
from app.main import create_app
from app.pipeline import (
    apply_summary,
    apply_update_state,
    approve_outline,
    build_update_state_prompt,
    check_summary,
    check_update_state,
    create_writing_run,
    get_writing_step,
    list_writing_steps,
    load_prompt_file,
    normalize_quote,
    render_brief_text,
    resume_writing_run,
    run_summarize,
    run_update_state,
    undo_chapter_version_changes,
    undo_ledger_change,
)
from app.pipeline.update_state import _build_ledger_change_subject_labels
from app.world import strip_entity_ids
from app.preset import get_effective_preset, update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    list_findings,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    accept_proposal,
    address_terms_at,
    change_address_term,
    create_address_term,
    create_character,
    create_character_goal,
    create_ledger_change,
    create_plot_thread,
    create_relation,
    create_state_row,
    dismiss_proposal,
    list_character_core_versions,
    list_character_goals,
    list_event_links,
    list_ledger_changes,
    list_proposals,
    list_relations,
    list_state_rows,
    update_setting_profile,
)
from tests.beats_helpers import make_beat
from tests.design_doc_helpers import read_design_doc

_REPO_ROOT = Path(__file__).resolve().parent.parent

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 10,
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
            "api_key": "sk-mock-secret",
        }
    ],
    "model": [
        {"name": "model-chinh", "provider": "mock", "max_output_tokens": 4096},
    ],
}

def _load_design_update_state_v3_body() -> str:
    """Đọc nguyên văn khối lời dặn update_state bản 3 từ 08_LOI_DAN_CAC_VAI.md §7."""
    design_text = read_design_doc("08_LOI_DAN_CAC_VAI.md")
    sec_start = design_text.index("## 7. `update_state`")
    lines = design_text[sec_start:].splitlines()
    fences = [i for i, line in enumerate(lines) if line.strip() == "```"]
    assert len(fences) >= 2
    return unicodedata.normalize("NFC", "\n".join(lines[fences[0] + 1 : fences[1]]))


def _make_queued_transport(
    replies: list[dict[str, Any]],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queue = list(replies)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise httpx.ConnectError(
                "Hết câu trả lời trong hàng đợi MockTransport.", request=request
            )
        item = queue.pop(0)
        if item.get("status", 200) != 200:
            return httpx.Response(item["status"], text=item.get("text", "Error"))
        if body.get("stream"):
            chunk_json = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": item["content"]},
                            "finish_reason": item.get("finish_reason", "stop"),
                        }
                    ],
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
                    {
                        "message": {"content": item["content"]},
                        "finish_reason": item.get("finish_reason", "stop"),
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _seed_book_with_summarized_ch1(tmp_path: Path, db_name: str = "us_test.db") -> dict[str, Any]:
    conn = open_database(tmp_path / db_name)
    book = create_book(conn, "Tiểu thuyết cập nhật sổ")
    ngoc = create_character(conn, book["id"], {"name": "Ngọc", "tier": "main"})
    minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
    tho = create_character(conn, book["id"], {"name": "Ông Thợ", "tier": "extra"})
    update_setting_profile(conn, book["id"], {"pov_character_id": ngoc["id"]})

    ch1 = create_chapter(conn, book["id"], "Đêm mưa")
    content1 = (
        '— "Anh đi đâu vậy?" Ngọc hỏi dưới hiên gỗ.\n'
        "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.\n"
        "Ông Thợ gật đầu chào từ bên đường rồi quay vào nhà.\n"
        "Ngọc quyết định đi tìm lại cuốn sổ cũ trước khi trời sáng."
    )
    ver1 = save_chapter_content(conn, ch1["id"], content1)
    summary1 = {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Bến đò",
                "time_of_day": "evening",
                "time_expr": {
                    "text": "buổi tối",
                    "anchor": "previous_scene",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": [
                    {"character": f"C-{ngoc['id']}", "mode": "active"},
                    {"character": f"C-{minh['id']}", "mode": "active"},
                    {"character": f"C-{tho['id']}", "mode": "silent"},
                ],
                "summary": "Ngọc hỏi Minh rồi Minh ra bến đò, Ông Thợ đứng nhìn.",
            }
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Minh cầm chiếc đèn dầu rời quán trà ra bến đò.",
                "participants": [f"C-{ngoc['id']}", f"C-{minh['id']}"],
                "kind": "action",
                "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
            },
            {
                "scene_index": 1,
                "content": "Ngọc quyết định tìm lại cuốn sổ cũ.",
                "participants": [f"C-{ngoc['id']}"],
                "kind": "decision",
                "quote": "Ngọc quyết định đi tìm lại cuốn sổ cũ trước khi trời sáng.",
            },
        ],
        "chapter_summary": ("Ngọc và Minh gặp nhau dưới hiên gỗ buổi tối trước khi Minh cầm đèn dầu ra bến đò. " * 6).strip(),
        "one_line": "Minh ra bến đò, Ngọc quyết định tìm cuốn sổ cũ.",
        "new_names": [],
        "ends_at": {"location": "Bến đò", "hanging": "Ngọc chuẩn bị lên đường."},
    }
    apply_summary(conn, ch1["id"], ver1["id"], summary1)
    return {
        "conn": conn,
        "book_id": book["id"],
        "ngoc": ngoc,
        "minh": minh,
        "tho": tho,
        "ch1": ch1,
        "ver1": ver1,
        "content1": content1,
    }


def test_a_normalize_quote_and_summarize_s2():
    """(a) normalize_quote xử lý ngoặc cong, gạch đầu thoại, dấu câu hai đầu, giữ nháy đơn '; summarize S2 dùng luật mới."""
    chapter_text = (
        '- "Anh có thấy bức thư không?" Ngọc hỏi.\n'
        "— Chưa thấy… cô ơi!\n"
        "Lan nhìn tấm biển 'Quán Cũ' rồi bước vào."
    )
    norm_chap = normalize_quote(chapter_text)
    assert "'Quán Cũ'" in norm_chap
    assert normalize_quote("“Anh có thấy bức thư không?”") in norm_chap
    assert normalize_quote("«— Chưa thấy… cô ơi!»") in norm_chap
    assert normalize_quote("「Chưa thấy… cô ơi」") in norm_chap
    assert normalize_quote("  (Anh có thấy bức thư không?)  ") in norm_chap
    assert normalize_quote("...") == ""
    assert normalize_quote("Câu hoàn toàn bịa đặt") not in norm_chap
    assert normalize_quote("Lan nhìn tấm biển Quán Cũ") not in norm_chap
    # Gạch giữa câu không bị xóa
    assert normalize_quote("Hà Nội - Hải Phòng") == "Hà Nội - Hải Phòng"

    # summarize dùng luật mới: chương có ngoặc thẳng, câu trích ngoặc cong -> không lỗi S2
    sum_text = ("Ngọc hỏi về bức thư trong quán cũ dưới mưa buổi tối. " * 9).strip()[:450]
    summary = {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Quán cũ",
                "time_of_day": "evening",
                "time_expr": {
                    "text": "buổi tối",
                    "anchor": "previous_scene",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": [{"character": "C-1", "mode": "active"}],
                "summary": "Ngọc hỏi về bức thư.",
            }
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Ngọc hỏi về bức thư.",
                "participants": ["C-1"],
                "kind": "talk",
                "quote": "“Anh có thấy bức thư không?” Ngọc hỏi.",
            },
            {
                "scene_index": 1,
                "content": "Người kia đáp chưa thấy.",
                "participants": ["C-1"],
                "kind": "talk",
                "quote": "“— Chưa thấy… cô ơi!”",
            },
        ],
        "chapter_summary": sum_text,
        "one_line": "Ngọc hỏi thăm bức thư.",
        "new_names": [],
        "ends_at": {"location": "Quán cũ", "hanging": "Chưa tìm thấy thư."},
    }
    errors = check_summary(summary, chapter_text, ["C-1"])
    assert [e for e in errors if e["code"] == "S2"] == []


def test_b_prompt_verbatim_block_order_ids_and_over_budget(tmp_path: Path):
    """(b) update_state.md bản 4 nguyên văn; build_update_state_prompt đúng 13 khối (có Hồ sơ nhân vật có mặt), có S-/G-, bỏ extra khỏi mục tiêu, over_budget."""
    raw = (_REPO_ROOT / "app" / "pipeline" / "prompts" / "update_state.md").read_text(
        encoding="utf-8"
    )
    assert raw.startswith("version: 5\n\n")
    body, ver = load_prompt_file("update_state.md")
    assert ver == 5

    env = _seed_book_with_summarized_ch1(tmp_path, "b_prompt.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]
        tho_id = env["tho"]["id"]

        # Chưa có biên niên trên chương mới -> ValueError đúng chữ
        ch_empty = create_chapter(conn, book_id, "Chương trống")
        preset = get_effective_preset(conn, book_id)
        with pytest.raises(
            ValueError, match="Chương chưa có biên niên; hãy lưu lại biên niên trước."
        ):
            build_update_state_prompt(conn, ch_empty["id"], preset)

        # Tạo sổ hiện tại và dàn ý đã duyệt có debt_actions & reveals
        sr1 = create_state_row(
            conn,
            book_id,
            {"subject_character_id": minh_id, "attr_key": "location", "value": "Quán trà"},
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": ngoc_id,
                "to_character_id": minh_id,
                "bond_role": "Bạn bè",
                "note": "Tin cậy",
            },
        )
        g_main = create_character_goal(
            conn, ngoc_id, {"content": "Tìm người giữ chìa khóa"}
        )
        # Đặt sẵn 1 mục tiêu cho nhân vật extra trong DB -> không được xuất hiện ở khối mục tiêu
        conn.execute(
            "INSERT INTO character_goal (character_id, content, status, source, created_at) "
            "VALUES (?, 'Mục tiêu extra ẩn', 'active', 'manual', '2026-11-16T00:00:00Z')",
            (tho_id,),
        )
        # Dàn ý đã duyệt
        plan_outline = {
            "chapter_goal": "Đi bến đò",
            "time_plan": {"gap_days": 0, "certainty": "exact", "note": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "evening",
                    "location": "Bến đò",
                    "pov": f"C-{ngoc_id}",
                    "present": [f"C-{ngoc_id}", f"C-{minh_id}"],
                    "purpose": "Hỏi chuyện",
                    "beats": [
                        make_beat(
                            "Hỏi thăm",
                            actors=[f"C-{ngoc_id}"],
                            debt_actions=[{"debt_id": "D-1", "action": "hint"}],
                            reveals=[{"fact_id": "F-2", "to": [f"C-{ngoc_id}"]}],
                        )
                    ],
                }
            ],
            "ends_on": {"kind": "lửng", "text": "Ra bến"},
            "recall_queries": [],
            "proposals": {
                "new_characters": [],
                "new_threads": [],
                "new_debts": [],
                "new_facts": [],
                "closes_act": False,
            },
        }
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-16T00:00:00Z', '2026-11-16T00:00:00Z')",
            (ch1_id, json.dumps(plan_outline, ensure_ascii=False)),
        )
        conn.commit()

        prompt = build_update_state_prompt(conn, ch1_id, preset)
        expected_headers = [
            "## Tuyến của arc",
            "## Nợ truyện",
            "## Sự thật theo dõi",
            "## Người có mặt",
            "## Hồ sơ nhân vật có mặt",
            "## Tình trạng hiện tại",
            "## Quan hệ",
            "## Mục tiêu đang theo đuổi",
            "## Xưng hô hiện hành",
            "## Đề xuất xưng hô của bản giao",
            "## Dàn ý đã duyệt: nợ và tiết lộ",
            "## Biên niên vừa rút",
            "## Chương 1: Đêm mưa",
        ]
        positions = [prompt.index(h) for h in expected_headers]
        assert positions == sorted(positions)

        assert f"- C-{ngoc_id} Ngọc (hạng: Chính)" in prompt
        assert f"- C-{minh_id} Minh (hạng: Phụ)" in prompt
        assert f"- C-{tho_id} Ông Thợ (hạng: Thoáng qua)" in prompt
        assert f"- S-{sr1['id']} · C-{minh_id} Minh · location: Quán trà" in prompt
        assert f"- C-{ngoc_id} → C-{minh_id} [Bạn bè]: Tin cậy" in prompt
        assert f"- G-{g_main['id']} · C-{ngoc_id} Ngọc: Tìm người giữ chìa khóa" in prompt
        assert "Mục tiêu extra ẩn" not in prompt
        assert "## Tuyến của arc\n(chưa có)" in prompt
        assert "## Nợ truyện\n(chưa có)" in prompt
        assert "## Sự thật theo dõi\n(chưa có)" in prompt
        assert "## Xưng hô hiện hành\n(chưa có)" in prompt
        assert "## Đề xuất xưng hô của bản giao\n(chưa có)" in prompt
        assert 'debt_actions: [{"debt_id": "D-1", "action": "hint"}]' in prompt
        assert f'reveals: [{{"fact_id": "F-2", "to": ["C-{ngoc_id}"]}}]' in prompt
        assert "- [0] Minh cầm chiếc đèn dầu rời quán trà ra bến đò. (ngày 1)" in prompt
        assert "- [1] Ngọc quyết định tìm lại cuốn sổ cũ. (ngày 1)" in prompt

        # Hạ trần context_budget_chars.update_state xuống 1000 -> vẫn gửi trọn, ghi over_budget
        update_preset(conn, book_id, {"context_budget_chars": {"update_state": 1000}})
        valid_reply = {
            "review": "Không đổi.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
        }
        transport, recorded = _make_queued_transport(
            [{"content": json.dumps(valid_reply, ensure_ascii=False)}]
        )
        res = run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=transport)
        assert res["over_budget"] is True
        assert len(recorded[0]["messages"][1]["content"]) > 1000
        steps = list_writing_steps(conn, chapter_id=ch1_id)
        assert steps[0]["gate_results_json"][0]["over_budget"] is True
    finally:
        conn.close()

    assert body == _load_design_update_state_v3_body()


def test_c_u1_retry_and_double_failure(tmp_path: Path):
    """(c) U1: sai khuôn lần 1, đúng lần 2 -> áp; sai cả 2 -> ValueError và sổ không đổi."""
    env = _seed_book_with_summarized_ch1(tmp_path, "c_u1.db")
    conn = env["conn"]
    try:
        ch1_id = env["ch1"]["id"]
        ngoc_id = env["ngoc"]["id"]

        good_reply = {
            "review": "Ngọc có mục tiêu mới.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [
                {
                    "character": f"C-{ngoc_id}",
                    "goal_id": None,
                    "status": "new",
                    "text": "Tìm cuốn sổ cũ",
                    "event_ref": 1,
                    "quote": "Ngọc quyết định đi tìm lại cuốn sổ cũ trước khi trời sáng.",
                }
            ],
        }
        t_retry, rec_retry = _make_queued_transport(
            [
                {"content": '{"review": "Thiếu danh sách"}'},
                {"content": json.dumps(good_reply, ensure_ascii=False)},
            ]
        )
        res = run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=t_retry)
        assert len(rec_retry) == 2
        assert res["applied"]["goals"] == 1
        assert len(list_character_goals(conn, ngoc_id)) == 1

        # Kiểm tra khóa tùy chọn sai kiểu -> U1
        u1_opt = check_update_state(
            {
                "review": "ok",
                "state_changes": [],
                "relation_changes": [],
                "goal_changes": [],
                "knowledge": "khong-phai-list",
            },
            env["content1"],
            [],
        )
        assert [e["code"] for e in u1_opt] == ["U1"]

        # Hỏng cả hai lần -> tạo phiên bản mới chưa có mốc lưu, ném ValueError, sổ vẫn giữ y trạng thái cũ (1 mục tiêu)
        ver1_new = save_chapter_content(conn, ch1_id, env["content1"] + "\nNgọc bước ra hiên.")
        apply_summary(
            conn,
            ch1_id,
            ver1_new["id"],
            {
                "scenes": [
                    {
                        "scene_index": 1,
                        "location": "Quán trà",
                        "time_of_day": "evening",
                        "time_expr": {"text": "", "anchor": "previous_chapter", "offset_days": 0, "certainty": "unknown"},
                        "present": [{"character": f"C-{ngoc_id}", "mode": "active"}],
                        "summary": "Ngọc bước ra hiên.",
                    }
                ],
                "events": [
                    {
                        "scene_index": 1,
                        "content": "Ngọc bước ra hiên.",
                        "participants": [f"C-{ngoc_id}"],
                        "kind": "action",
                        "quote": "Ngọc bước ra hiên.",
                    }
                ],
                "chapter_summary": ("Ngọc bước ra hiên trong đêm muộn rồi nhìn ra đầu ngõ quán trà cũ. " * 6).strip(),
                "one_line": "Ngọc bước ra hiên.",
                "new_names": [],
                "ends_at": {"location": "Quán trà", "hanging": "Đêm khuya."},
            },
        )
        t_fail, rec_fail = _make_queued_transport(
            [{"content": "not-json"}, {"content": '{"review": 123}'}]
        )
        with pytest.raises(
            ValueError,
            match="AI chưa trả được bản cập nhật sổ đúng khuôn sau hai lần.",
        ):
            run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=t_fail)
        assert len(rec_fail) == 2
        assert len(list_character_goals(conn, ngoc_id)) == 1
    finally:
        conn.close()


def test_d_e_f_g_h_i_rules_and_apply(tmp_path: Path):
    """(d–i) U2 câu trích bịa; set location & skipped_same; add/remove possession & U3; quan hệ extra/support; mục tiêu + event_link; bỏ qua knowledge, áp address_used và core_change_proposals."""
    env = _seed_book_with_summarized_ch1(tmp_path, "defghi.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]
        tho_id = env["tho"]["id"]

        # Trạng thái ban đầu do AI quản lý trước khi áp chương 1 (GD5-NV10 A5 bảo vệ hàng source='manual')
        sr_loc_old = create_state_row(
            conn,
            book_id,
            {"subject_character_id": minh_id, "attr_key": "location", "value": "Quán trà", "source": "ai"},
        )
        sr_mood_same = create_state_row(
            conn,
            book_id,
            {"subject_character_id": ngoc_id, "attr_key": "mood", "value": "Bình tĩnh", "source": "ai"},
        )
        sr_poss_minh = create_state_row(
            conn,
            book_id,
            {"subject_character_id": minh_id, "attr_key": "possession", "value": "Đèn dầu", "source": "ai"},
        )
        sr_poss_ngoc = create_state_row(
            conn,
            book_id,
            {"subject_character_id": ngoc_id, "attr_key": "possession", "value": "Chìa khóa", "source": "ai"},
        )
        rel_old = create_relation(
            conn,
            book_id,
            {
                "from_character_id": ngoc_id,
                "to_character_id": minh_id,
                "bond_role": "Quen biết",
                "note": "Bình thường",
                "source": "ai",
            },
        )
        goal_old = create_character_goal(
            conn, minh_id, {"content": "Gặp Ngọc ở quán trà", "source": "ai"}
        )

        payload = {
            "review": "Cập nhật sau chương 1.",
            "state_changes": [
                # (e) set location đổi Quán trà -> Bến đò
                {
                    "subject": f"C-{minh_id}",
                    "attr_key": "location",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Bến đò",
                    "event_ref": 0,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                },
                # (e) set cùng giá trị (NFD + khoảng trắng) -> skipped_same
                {
                    "subject": f"C-{ngoc_id}",
                    "attr_key": "mood",
                    "op": "set",
                    "row_id": None,
                    "new_value": "  " + unicodedata.normalize("NFD", "Bình tĩnh") + "  ",
                    "event_ref": 0,
                    "quote": "Anh đi đâu vậy? Ngọc hỏi dưới hiên gỗ.",
                },
                # (d) U2: câu trích bịa -> bị bỏ
                {
                    "subject": f"C-{ngoc_id}",
                    "attr_key": "location",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Chợ huyện",
                    "event_ref": 0,
                    "quote": "Câu này hoàn toàn không có trong chương.",
                },
                # (f) add possession + remove possession hợp lệ
                {
                    "subject": f"C-{ngoc_id}",
                    "attr_key": "possession",
                    "op": "add",
                    "row_id": None,
                    "new_value": "Áo mưa cũ",
                    "event_ref": 0,
                    "quote": "Ngọc hỏi dưới hiên gỗ.",
                },
                {
                    "subject": f"C-{minh_id}",
                    "attr_key": "possession",
                    "op": "remove",
                    "row_id": f"S-{sr_poss_minh['id']}",
                    "new_value": "",
                    "event_ref": 0,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                },
                # (f) remove sai người (của Ngọc nhưng ghi subject Minh) -> U3
                {
                    "subject": f"C-{minh_id}",
                    "attr_key": "possession",
                    "op": "remove",
                    "row_id": f"S-{sr_poss_ngoc['id']}",
                    "new_value": "",
                    "event_ref": 0,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                },
                # (f) remove id không tồn tại -> U3
                {
                    "subject": f"C-{minh_id}",
                    "attr_key": "possession",
                    "op": "remove",
                    "row_id": "S-99999",
                    "new_value": "",
                    "event_ref": 0,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                },
            ],
            "relation_changes": [
                # (g) support <-> main hợp lệ -> đóng cũ, mở mới
                {
                    "from": f"C-{ngoc_id}",
                    "to": f"C-{minh_id}",
                    "temperature": 1,
                    "note": "Lo cho Minh",
                    "event_ref": 0,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                },
                # (g) extra có quan hệ -> U3
                {
                    "from": f"C-{tho_id}",
                    "to": f"C-{ngoc_id}",
                    "temperature": 1,
                    "note": "Quý mến",
                    "event_ref": 0,
                    "quote": "Ông Thợ gật đầu chào từ bên đường rồi quay vào nhà.",
                },
            ],
            "goal_changes": [
                # (h) new + event_ref hợp lệ -> tạo goal + event_link
                {
                    "character": f"C-{ngoc_id}",
                    "goal_id": None,
                    "status": "new",
                    "text": "Tìm cuốn sổ cũ",
                    "event_ref": 1,
                    "quote": "Ngọc quyết định đi tìm lại cuốn sổ cũ trước khi trời sáng.",
                },
                # (h) achieved với G-<id> hợp lệ và event_ref ngoài khoảng -> vẫn đóng, không event_link
                {
                    "character": f"C-{minh_id}",
                    "goal_id": f"G-{goal_old['id']}",
                    "status": "achieved",
                    "text": "",
                    "event_ref": 99,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                },
                # (g) extra có mục tiêu -> U3
                {
                    "character": f"C-{tho_id}",
                    "goal_id": None,
                    "status": "new",
                    "text": "Ngủ sớm",
                    "event_ref": 0,
                    "quote": "Ông Thợ gật đầu chào từ bên đường rồi quay vào nhà.",
                },
            ],
            # (i) khối khác không làm sập; sau GD7-NV08 mã kiểm knowledge nên F-1 chưa tồn tại bị bắt U3
            "knowledge": [
                {
                    "character": f"C-{ngoc_id}",
                    "fact_id": "F-1",
                    "status": "knows",
                    "how": "witnessed",
                    "told_by": None,
                    "via": "in_person",
                    "belief_text": None,
                    "event_ref": 0,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                }
            ],
            "address_used": [
                {
                    "speaker": f"C-{ngoc_id}",
                    "listener": f"C-{minh_id}",
                    "self_term": "em",
                    "listener_term": "anh",
                    "quote": "Anh đi đâu vậy?",
                }
            ],
            "core_change_proposals": [
                {
                    "character": f"C-{ngoc_id}",
                    "field": "identity",
                    "from": "cũ",
                    "to": "mới",
                    "reason": "thay đổi",
                    "event_refs": [0],
                }
            ],
        }

        transport, _ = _make_queued_transport(
            [{"content": json.dumps(payload, ensure_ascii=False)}]
        )
        res = run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=transport)
        assert res["applied"] == {"state_rows": 3, "relations": 1, "goals": 2}
        assert res["skipped_same"] == 1

        dropped_codes = [d["code"] for d in res["dropped"]]
        assert dropped_codes.count("U2") == 1
        assert dropped_codes.count("U3") == 5

        # gate_results_json lưu đủ U2/U3
        step_errors = list_writing_steps(conn, chapter_id=ch1_id)[0]["gate_results_json"][0]["errors"]
        assert step_errors == res["dropped"]

        # Kiểm tra state_row: location Minh đóng cũ mở mới, mood Ngọc còn nguyên chưa đóng, Áo mưa cũ thêm, Đèn dầu đóng
        all_states = list_state_rows(conn, book_id, open_only=False)
        minh_locs = [s for s in all_states if s["subject_character_id"] == minh_id and s["attr_key"] == "location"]
        assert len(minh_locs) == 2
        assert minh_locs[0]["id"] == sr_loc_old["id"] and minh_locs[0]["to_chapter_number"] == 1
        assert minh_locs[1]["value"] == "Bến đò" and minh_locs[1]["to_chapter_number"] is None and minh_locs[1]["source"] == "ai"

        open_ngoc = list_state_rows(conn, book_id, subject_character_id=ngoc_id, open_only=True)
        assert [s["value"] for s in open_ngoc] == ["Bình tĩnh", "Chìa khóa", "Áo mưa cũ"]
        assert sr_mood_same["id"] in {s["id"] for s in open_ngoc}

        # Quan hệ: rel_old đóng, quan hệ mới chép bond_role
        all_rels = list_relations(conn, book_id, open_only=False)
        assert len(all_rels) == 2
        assert all_rels[0]["id"] == rel_old["id"] and all_rels[0]["to_chapter_number"] == 1
        assert all_rels[1]["bond_role"] == "Quen biết" and all_rels[1]["note"] == "Lo cho Minh"

        # Mục tiêu + event_link
        ngoc_goals = list_character_goals(conn, ngoc_id)
        assert len(ngoc_goals) == 1
        assert ngoc_goals[0]["content"] == "Tìm cuốn sổ cũ"
        assert ngoc_goals[0]["opened_chapter_number"] == 1
        minh_goals = list_character_goals(conn, minh_id)
        assert minh_goals[0]["status"] == "achieved"
        assert minh_goals[0]["closed_chapter_number"] == 1

        links = list_event_links(conn, target_table="character_goal")
        assert len(links) == 1
        assert links[0]["target_id"] == ngoc_goals[0]["id"]
        assert links[0]["chapter_version_id"] == ver1_id

        # Nhật ký đổi sổ: cặp đóng-mở phải có close ngay trước insert; address_used chưa có hàng không ghi ledger_change
        changes = list_ledger_changes(conn, chapter_version_id=ver1_id)
        assert [(c["target_table"], c["action"]) for c in changes] == [
            ("state_row", "close"),
            ("state_row", "insert"),
            ("state_row", "insert"),
            ("state_row", "close"),
            ("relation", "close"),
            ("relation", "insert"),
            ("character_goal", "insert"),
            ("character_goal", "close"),
        ]
        assert changes[0]["before_json"] is not None and changes[0]["after_json"] is not None
        assert changes[1]["before_json"] is None and changes[1]["after_json"] is not None
        assert address_terms_at(conn, book_id) == []
        props = list_proposals(conn, ch1_id)
        assert [(p["kind"], p["character_id"]) for p in props] == [
            ("address_new", ngoc_id),
            ("core_change", ngoc_id),
        ]
    finally:
        conn.close()


def test_j_undo_single_pair_duplicate_and_changed_later(tmp_path: Path):
    """(j) Hoàn tác insert đơn, cặp đóng-mở, từ chối lần 2, từ chối khi đã đổi tiếp ở chương sau."""
    env = _seed_book_with_summarized_ch1(tmp_path, "j_undo.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]

        sr_loc = create_state_row(
            conn,
            book_id,
            {"subject_character_id": minh_id, "attr_key": "location", "value": "Quán trà", "source": "ai"},
        )
        data1 = {
            "review": "Đổi chỗ và thêm mục tiêu.",
            "state_changes": [
                {
                    "subject": f"C-{minh_id}",
                    "attr_key": "location",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Bến đò",
                    "event_ref": 0,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                }
            ],
            "relation_changes": [],
            "goal_changes": [
                {
                    "character": f"C-{ngoc_id}",
                    "goal_id": None,
                    "status": "new",
                    "text": "Tìm cuốn sổ cũ",
                    "event_ref": 1,
                    "quote": "Ngọc quyết định đi tìm lại cuốn sổ cũ trước khi trời sáng.",
                }
            ],
        }
        apply_update_state(conn, ch1_id, ver1_id, data1)
        changes = list_ledger_changes(conn, chapter_version_id=ver1_id)
        close_loc_lc, insert_loc_lc, insert_goal_lc = changes[0], changes[1], changes[2]

        # 1. Hoàn tác insert mục tiêu đơn -> xóa mục tiêu + event_link
        res_goal = undo_ledger_change(conn, insert_goal_lc["id"])
        assert res_goal["undone_ids"] == [insert_goal_lc["id"]]
        assert list_character_goals(conn, ngoc_id) == []
        assert list_event_links(conn, target_table="character_goal") == []

        # Hoàn tác lần 2 -> ValueError("Dòng này đã hoàn tác.")
        with pytest.raises(ValueError, match="Dòng này đã hoàn tác."):
            undo_ledger_change(conn, insert_goal_lc["id"])

        # 2. Hoàn tác cặp đóng-mở qua dòng close (hoặc insert) -> hoàn tác cả 2, mở lại Quán trà, xóa Bến đò
        res_pair = undo_ledger_change(conn, close_loc_lc["id"])
        assert set(res_pair["undone_ids"]) == {close_loc_lc["id"], insert_loc_lc["id"]}
        states_after = list_state_rows(conn, book_id, open_only=False)
        assert len(states_after) == 1
        assert states_after[0]["id"] == sr_loc["id"]
        assert states_after[0]["to_chapter_number"] is None
        assert states_after[0]["valid_to_day"] is None
        assert all(c["undone"] == 1 for c in list_ledger_changes(conn, chapter_version_id=ver1_id))

        # 3. Chương sau đổi tiếp lên hàng mới mở ở chương 1 -> từ chối hoàn tác chương 1
        apply_update_state(
            conn,
            ch1_id,
            ver1_id,
            {
                "review": "Lại ra bến đò.",
                "state_changes": [
                    {
                        "subject": f"C-{minh_id}",
                        "attr_key": "location",
                        "op": "set",
                        "row_id": None,
                        "new_value": "Bến đò",
                        "event_ref": 0,
                        "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                    }
                ],
                "relation_changes": [],
                "goal_changes": [],
            },
        )
        ch2 = create_chapter(conn, book_id, "Sáng hôm sau")
        ver2 = save_chapter_content(conn, ch2["id"], "Minh đi tiếp sang làng bên.")
        apply_update_state(
            conn,
            ch2["id"],
            ver2["id"],
            {
                "review": "Sang làng bên.",
                "state_changes": [
                    {
                        "subject": f"C-{minh_id}",
                        "attr_key": "location",
                        "op": "set",
                        "row_id": None,
                        "new_value": "Làng bên",
                        "event_ref": None,
                        "quote": "Minh đi tiếp sang làng bên.",
                    }
                ],
                "relation_changes": [],
                "goal_changes": [],
            },
        )
        latest_v1_insert = [
            c for c in list_ledger_changes(conn, chapter_version_id=ver1_id)
            if c["undone"] == 0 and c["action"] == "insert"
        ][0]
        with pytest.raises(
            ValueError,
            match="Sổ đã đổi tiếp ở chương sau, không hoàn tác được dòng này.",
        ):
            undo_ledger_change(conn, latest_v1_insert["id"])
        # Sổ không đổi
        open_locs = [
            s["value"]
            for s in list_state_rows(conn, book_id, subject_character_id=minh_id, open_only=True)
            if s["attr_key"] == "location"
        ]
        assert open_locs == ["Làng bên"]
    finally:
        conn.close()


def test_k_rerun_same_chapter_twice_no_duplicates_and_undo_skipped(tmp_path: Path):
    """(k) Chạy lại 2 lần cùng đầu ra AI -> sổ y như sau lần 1, nhật ký cũ undone=1; có dòng đổi tiếp thì ghi undo_skipped."""
    env = _seed_book_with_summarized_ch1(tmp_path, "k_rerun.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]

        create_state_row(
            conn,
            book_id,
            {"subject_character_id": minh_id, "attr_key": "location", "value": "Quán trà", "source": "ai"},
        )
        sr_poss = create_state_row(
            conn,
            book_id,
            {"subject_character_id": minh_id, "attr_key": "possession", "value": "Đèn dầu", "source": "ai"},
        )
        create_relation(
            conn,
            book_id,
            {"from_character_id": ngoc_id, "to_character_id": minh_id, "bond_role": "Đồng hành", "note": "", "source": "ai"},
        )
        ai_out = {
            "review": "Đổi đủ loại.",
            "state_changes": [
                {
                    "subject": f"C-{minh_id}",
                    "attr_key": "location",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Bến đò",
                    "event_ref": 0,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                },
                {
                    "subject": f"C-{minh_id}",
                    "attr_key": "possession",
                    "op": "remove",
                    "row_id": f"S-{sr_poss['id']}",
                    "new_value": "",
                    "event_ref": 0,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                },
            ],
            "relation_changes": [
                {
                    "from": f"C-{ngoc_id}",
                    "to": f"C-{minh_id}",
                    "temperature": 1,
                    "note": "Thân thiết",
                    "event_ref": 0,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                }
            ],
            "goal_changes": [
                {
                    "character": f"C-{ngoc_id}",
                    "goal_id": None,
                    "status": "new",
                    "text": "Tìm cuốn sổ cũ",
                    "event_ref": 1,
                    "quote": "Ngọc quyết định đi tìm lại cuốn sổ cũ trước khi trời sáng.",
                }
            ],
        }
        t, _ = _make_queued_transport(
            [
                {"content": json.dumps(ai_out, ensure_ascii=False)},
                {"content": json.dumps(ai_out, ensure_ascii=False)},
            ]
        )
        run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=t)
        snap1 = {
            "states": [(s["attr_key"], s["value"], s["to_chapter_number"]) for s in list_state_rows(conn, book_id, open_only=False)],
            "rels": [(r["bond_role"], r["note"], r["to_chapter_number"]) for r in list_relations(conn, book_id, open_only=False)],
            "goals": [(g["content"], g["status"]) for g in list_character_goals(conn, ngoc_id)],
            "links": len(list_event_links(conn, target_table="character_goal")),
        }

        # Lần 2 chạy lại cùng đầu ra AI
        run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=t)
        snap2 = {
            "states": [(s["attr_key"], s["value"], s["to_chapter_number"]) for s in list_state_rows(conn, book_id, open_only=False)],
            "rels": [(r["bond_role"], r["note"], r["to_chapter_number"]) for r in list_relations(conn, book_id, open_only=False)],
            "goals": [(g["content"], g["status"]) for g in list_character_goals(conn, ngoc_id)],
            "links": len(list_event_links(conn, target_table="character_goal")),
        }
        assert snap2 == snap1

        all_changes = list_ledger_changes(conn, chapter_version_id=ver1_id)
        first_batch = [c for c in all_changes if c["undone"] == 1]
        second_batch = [c for c in all_changes if c["undone"] == 0]
        assert len(first_batch) == 6
        assert len(second_batch) == 6

        # Đổi tiếp ở chương 2 lên Bến đò -> chạy lại chương 1 ghi undo_skipped > 0
        ch2 = create_chapter(conn, book_id, "Chương 2")
        ver2 = save_chapter_content(conn, ch2["id"], "Minh đi tới chợ.")
        apply_update_state(
            conn,
            ch2["id"],
            ver2["id"],
            {
                "review": "Tới chợ.",
                "state_changes": [
                    {
                        "subject": f"C-{minh_id}",
                        "attr_key": "location",
                        "op": "set",
                        "row_id": None,
                        "new_value": "Chợ",
                        "event_ref": None,
                        "quote": "Minh đi tới chợ.",
                    }
                ],
                "relation_changes": [],
                "goal_changes": [],
            },
        )
        t3, _ = _make_queued_transport(
            [{"content": json.dumps({"review": "Rerun", "state_changes": [], "relation_changes": [], "goal_changes": []}, ensure_ascii=False)}]
        )
        run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=t3)
        latest_step = list_writing_steps(conn, chapter_id=ch1_id)[0]
        assert latest_step["gate_results_json"][0]["undo_skipped"] > 0
    finally:
        conn.close()


def test_l_switch_off_and_writing_run_updating_state_flow(tmp_path: Path):
    """(l) Tắt công tắc -> skipped không gọi AI, lượt tới done; Bật -> summarizing -> updating_state -> done; lỗi updating_state -> resume."""
    conn = open_database(tmp_path / "l_flow.db")
    try:
        book = create_book(conn, "Sách luồng")
        ngoc = create_character(conn, book["id"], {"name": "Ngọc", "tier": "main"})
        ch1 = create_chapter(conn, book["id"], "Chương 1")

        outline = {
            "chapter_goal": "Đi bến đò.",
            "time_plan": {"gap_days": 0, "certainty": "exact", "note": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "evening",
                    "location": "Bến đò",
                    "pov": f"C-{ngoc['id']}",
                    "present": [f"C-{ngoc['id']}"],
                    "purpose": "Mở cảnh.",
                    "beats": [
                        make_beat("Ngọc ra bến đò.", actors=[f"C-{ngoc['id']}"]),
                        make_beat("Ngọc đứng đợi.", actors=[f"C-{ngoc['id']}"]),
                    ],
                },
                {
                    "scene_index": 2,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "night",
                    "location": "Nhà gỗ",
                    "pov": f"C-{ngoc['id']}",
                    "present": [f"C-{ngoc['id']}"],
                    "purpose": "Về nhà.",
                    "beats": [
                        make_beat("Ngọc về nhà.", actors=[f"C-{ngoc['id']}"]),
                        make_beat("Ngọc đóng cửa.", actors=[f"C-{ngoc['id']}"]),
                    ],
                },
            ],
            "ends_on": {"kind": "lửng", "text": "Đêm xuống."},
            "recall_queries": [],
            "proposals": {
                "new_characters": [],
                "new_threads": [],
                "new_debts": [],
                "new_facts": [],
                "closes_act": False,
            },
        }
        draft_txt = "Ngọc đi ra bến đò trong màn mưa.\nNgọc quay về nhà gỗ khóa cửa lại."
        sum_payload = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Bến đò",
                    "time_of_day": "evening",
                    "time_expr": {"text": "tối", "anchor": "previous_scene", "offset_days": 0, "certainty": "exact"},
                    "present": [{"character": f"C-{ngoc['id']}", "mode": "active"}],
                    "summary": "Ngọc ra bến đò rồi về.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc ra bến đò dưới mưa.",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "action",
                    "quote": "Ngọc đi ra bến đò trong màn mưa.",
                },
                {
                    "scene_index": 1,
                    "content": "Ngọc về nhà gỗ khóa cửa.",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "action",
                    "quote": "Ngọc quay về nhà gỗ khóa cửa lại.",
                },
            ],
            "chapter_summary": ("Ngọc ra bến đò dưới mưa rồi quay về nhà gỗ khóa cửa. " * 9).strip()[:450],
            "one_line": "Ngọc ra bến đò rồi về.",
            "new_names": [],
            "ends_at": {"location": "Nhà gỗ", "hanging": "Đêm khuya."},
        }

        # 1. Tắt công tắc -> không gọi update_state, lượt vẫn tới done
        update_preset(
            conn,
            book["id"],
            {"brief_enabled": False, "auto_refine": False, "update_state_enabled": False},
        )
        t_off, rec_off = _make_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": draft_txt},
                {"content": json.dumps(sum_payload, ensure_ascii=False)},
            ]
        )
        run1 = create_writing_run(conn, ch1["id"], "Hướng tắt", config=_TEST_AI_CONFIG, transport=t_off)
        done1 = approve_outline(conn, run1["id"], outline, config=_TEST_AI_CONFIG, transport=t_off)
        assert done1["status"] == "done"
        assert len(rec_off) == 3

        # Gọi trực tiếp run_update_state khi tắt công tắc -> skipped, không đụng transport
        t_never, rec_never = _make_queued_transport([])
        assert run_update_state(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=t_never) == {"skipped": True}
        assert rec_never == []

        # 2. Bật công tắc, lỗi ở updating_state -> error / failed_status='updating_state', resume tới done
        update_preset(
            conn,
            book["id"],
            {"brief_enabled": False, "auto_refine": False, "update_state_enabled": True},
        )
        ch2 = create_chapter(conn, book["id"], "Chương 2")
        t_err, _ = _make_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": draft_txt},
                {"content": json.dumps(sum_payload, ensure_ascii=False)},
                {"status": 500, "text": "Down"},
            ]
        )
        run2 = create_writing_run(conn, ch2["id"], "Hướng bật", config=_TEST_AI_CONFIG, transport=t_err)
        err_run = approve_outline(conn, run2["id"], outline, config=_TEST_AI_CONFIG, transport=t_err)
        assert err_run["status"] == "error"
        assert err_run["failed_status"] == "updating_state"

        good_state = {
            "review": "Ngọc về nhà.",
            "state_changes": [
                {
                    "subject": f"C-{ngoc['id']}",
                    "attr_key": "location",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Nhà gỗ",
                    "event_ref": 1,
                    "quote": "Ngọc quay về nhà gỗ khóa cửa lại.",
                }
            ],
            "relation_changes": [],
            "goal_changes": [],
        }
        t_res, _ = _make_queued_transport([{"content": json.dumps(good_state, ensure_ascii=False)}])
        done2 = resume_writing_run(conn, run2["id"], config=_TEST_AI_CONFIG, transport=t_res)
        assert done2["status"] == "done"
        assert [s["value"] for s in list_state_rows(conn, book["id"], open_only=True)] == ["Nhà gỗ"]
    finally:
        conn.close()


def test_m_migration_019_and_writing_step_chapter_id(tmp_path: Path):
    """(m) Migration 019 trên DB bản 18 có dữ liệu; writing_step.chapter_id ghi ở summarize và update_state."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    migs_v18 = tmp_path / "migs_v18"
    migs_v18.mkdir()
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 18:
            (migs_v18 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v18.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v18) == 18

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v18', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_ngoc = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Ngọc', '[]', '', 'standard', '', 0, 'main', '{}')",
        (book["id"],),
    )
    ngoc = {"id": int(cur_ngoc.lastrowid)}
    cur_ch1 = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương v18', 0)",
        (book["id"],),
    )
    ch1 = {"id": int(cur_ch1.lastrowid)}
    raw.commit()
    save_chapter_content(raw, ch1["id"], "Ngọc đi qua sân đá.\nNgọc nhặt chiếc khóa đồng.")
    raw.execute(
        "INSERT INTO writing_step (writing_run_id, role, model, input_json, output_text, created_at) "
        "VALUES (NULL, 'quick_chat', 'm', '{}', 'old', '2026-11-16T00:00:00Z')"
    )
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 56
        cols = {row[1] for row in conn.execute("PRAGMA table_info(writing_step)").fetchall()}
        assert "chapter_id" in cols
        old_step = conn.execute("SELECT chapter_id FROM writing_step WHERE role = 'quick_chat'").fetchone()
        assert old_step["chapter_id"] is None

        sum_reply = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Sân đá",
                    "time_of_day": "morning",
                    "time_expr": {"text": "sáng", "anchor": "previous_scene", "offset_days": 0, "certainty": "exact"},
                    "present": [{"character": f"C-{ngoc['id']}", "mode": "active"}],
                    "summary": "Ngọc nhặt khóa.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc đi qua sân đá.",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "action",
                    "quote": "Ngọc đi qua sân đá.",
                },
                {
                    "scene_index": 1,
                    "content": "Ngọc nhặt chiếc khóa đồng.",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "action",
                    "quote": "Ngọc nhặt chiếc khóa đồng.",
                },
            ],
            "chapter_summary": ("Ngọc đi qua sân đá và nhặt chiếc khóa đồng buổi sáng. " * 9).strip()[:450],
            "one_line": "Ngọc nhặt khóa đồng.",
            "new_names": [],
            "ends_at": {"location": "Sân đá", "hanging": "Cầm khóa."},
        }
        state_reply = {
            "review": "Ngọc cầm khóa đồng.",
            "state_changes": [
                {
                    "subject": f"C-{ngoc['id']}",
                    "attr_key": "possession",
                    "op": "add",
                    "row_id": None,
                    "new_value": "Khóa đồng",
                    "event_ref": 1,
                    "quote": "Ngọc nhặt chiếc khóa đồng.",
                }
            ],
            "relation_changes": [],
            "goal_changes": [],
        }
        t, _ = _make_queued_transport(
            [
                {"content": json.dumps(sum_reply, ensure_ascii=False)},
                {"content": json.dumps(state_reply, ensure_ascii=False)},
            ]
        )
        run_summarize(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=t)
        run_update_state(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=t)

        steps = list_writing_steps(conn, chapter_id=ch1["id"])
        assert [s["role"] for s in steps] == ["update_state", "summarize"]
        assert all(s["chapter_id"] == ch1["id"] for s in steps)
        assert get_writing_step(conn, steps[0]["id"])["chapter_id"] == ch1["id"]
    finally:
        conn.close()


def test_n_api_endpoints_and_ui_static_checks(tmp_path: Path):
    """(n) API summarize + update_state, GET/POST update_state, ledger_changes, undo 200/404/409, 401, 409 busy; kiểm tĩnh UI."""
    db_path = tmp_path / "api_us.db"
    cfg_path = tmp_path / "config.toml"
    save_config(_TEST_AI_CONFIG, cfg_path)
    app = create_app(db_path, config_path=cfg_path)
    client = TestClient(app)

    # Chưa đăng nhập -> 401
    assert client.post("/api/chapters/1/update_state").status_code == 401
    assert client.get("/api/chapters/1/update_state").status_code == 401
    assert client.get("/api/chapter_versions/1/ledger_changes").status_code == 401
    assert client.post("/api/ledger_changes/1/undo").status_code == 401

    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204

    book = client.post("/api/books", json={"title": "Sách API"}).json()
    ngoc = client.post(f"/api/books/{book['id']}/characters", json={"name": "Ngọc", "tier": "main"}).json()
    minh = client.post(f"/api/books/{book['id']}/characters", json={"name": "Minh", "tier": "support"}).json()
    chap = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
    ver = client.post(
        f"/api/chapters/{chap['id']}/chapter_versions",
        json={"content": "Ngọc bước vào sân.\nMinh đứng đợi bên giếng."},
    ).json()

    # Chưa có biên niên -> GET update_state null, POST update_state 400
    r_get_none = client.get(f"/api/chapters/{chap['id']}/update_state")
    assert r_get_none.status_code == 200
    assert r_get_none.json() is None
    assert client.get("/api/chapters/99999/update_state").status_code == 404
    assert client.post(f"/api/chapters/{chap['id']}/update_state").status_code == 400

    sum_reply = {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Sân",
                "time_of_day": "morning",
                "time_expr": {"text": "sáng", "anchor": "previous_scene", "offset_days": 0, "certainty": "exact"},
                "present": [
                    {"character": f"C-{ngoc['id']}", "mode": "active"},
                    {"character": f"C-{minh['id']}", "mode": "active"},
                ],
                "summary": "Ngọc gặp Minh.",
            }
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Ngọc bước vào sân.",
                "participants": [f"C-{ngoc['id']}"],
                "kind": "action",
                "quote": "Ngọc bước vào sân.",
            },
            {
                "scene_index": 1,
                "content": "Minh đứng đợi bên giếng.",
                "participants": [f"C-{minh['id']}"],
                "kind": "action",
                "quote": "Minh đứng đợi bên giếng.",
            },
        ],
        "chapter_summary": ("Ngọc bước vào sân thấy Minh đứng đợi bên giếng sáng hôm đó. " * 8).strip()[:450],
        "one_line": "Ngọc gặp Minh ở sân.",
        "new_names": [],
        "ends_at": {"location": "Sân", "hanging": "Hai người nhìn nhau."},
    }
    state_reply = {
        "review": "Dòng 1.\nDòng 2.",
        "state_changes": [
            {
                "subject": f"C-{ngoc['id']}",
                "attr_key": "location",
                "op": "set",
                "row_id": None,
                "new_value": "Sân nhà",
                "event_ref": 0,
                "quote": "Ngọc bước vào sân.",
            }
        ],
        "relation_changes": [
            {
                "from": f"C-{ngoc['id']}",
                "to": f"C-{minh['id']}",
                "temperature": 1,
                "note": "Tin tưởng",
                "event_ref": 1,
                "quote": "Minh đứng đợi bên giếng.",
            }
        ],
        "goal_changes": [
            {
                "character": f"C-{minh['id']}",
                "goal_id": None,
                "status": "new",
                "text": "Hỏi chuyện Ngọc",
                "event_ref": 1,
                "quote": "Minh đứng đợi bên giếng.",
            }
        ],
    }

    # 1. Nút biên niên chạy cả hai bước; update_state lỗi -> 502 câu đúng chữ
    t_fail_us, _ = _make_queued_transport(
        [
            {"content": json.dumps(sum_reply, ensure_ascii=False)},
            {"status": 500, "text": "Err"},
        ]
    )
    app.state.ai_transport = t_fail_us
    r_502 = client.post(f"/api/chapters/{chap['id']}/summarize")
    assert r_502.status_code == 502
    assert r_502.json()["detail"].startswith("Biên niên đã lưu; cập nhật sổ lỗi:")

    # 2. POST .../summarize thành công cả 2 bước
    t_ok, _ = _make_queued_transport(
        [
            {"content": json.dumps(sum_reply, ensure_ascii=False)},
            {"content": json.dumps(state_reply, ensure_ascii=False)},
        ]
    )
    app.state.ai_transport = t_ok
    r_sum_ok = client.post(f"/api/chapters/{chap['id']}/summarize")
    assert r_sum_ok.status_code == 200
    assert "update_state" in r_sum_ok.json()
    assert r_sum_ok.json()["update_state"]["applied"] == {"state_rows": 1, "relations": 1, "goals": 1}

    # 3. GET .../update_state & GET .../ledger_changes & POST .../undo
    r_get_us = client.get(f"/api/chapters/{chap['id']}/update_state")
    assert r_get_us.status_code == 200
    us_body = r_get_us.json()
    assert us_body["review"] == "Dòng 1.\nDòng 2."
    assert isinstance(us_body["gate_results"], list)
    assert us_body["created_at"]

    assert client.get("/api/chapter_versions/99999/ledger_changes").status_code == 404
    r_lcs = client.get(f"/api/chapter_versions/{ver['id']}/ledger_changes")
    assert r_lcs.status_code == 200
    lcs = r_lcs.json()
    assert [lc["subject_label"] for lc in lcs] == ["Ngọc", "Ngọc → Minh", "Minh"]

    assert client.post("/api/ledger_changes/99999/undo").status_code == 404
    r_undo = client.post(f"/api/ledger_changes/{lcs[0]['id']}/undo")
    assert r_undo.status_code == 200
    assert r_undo.json() == {"undone_ids": [lcs[0]["id"]]}
    assert client.post(f"/api/ledger_changes/{lcs[0]['id']}/undo").status_code == 409

    # 4. POST .../update_state chạy riêng
    t_solo, _ = _make_queued_transport([{"content": json.dumps(state_reply, ensure_ascii=False)}])
    app.state.ai_transport = t_solo
    r_solo = client.post(f"/api/chapters/{chap['id']}/update_state")
    assert r_solo.status_code == 200
    assert r_solo.json()["applied"]["state_rows"] == 1

    # 5. Có lượt đang chạy ở updating_state -> 409
    conn = open_database(db_path)
    try:
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'd', 'updating_state', '2026-11-16T00:00:00Z')",
            (chap["id"],),
        )
        conn.commit()
    finally:
        conn.close()
    assert client.post(f"/api/chapters/{chap['id']}/summarize").status_code == 409
    assert client.post(f"/api/chapters/{chap['id']}/update_state").status_code == 409

    # 6. Kiểm tra tĩnh UI (findings.js, presets.js, writing_runs.js)
    findings_js = (_REPO_ROOT / "web" / "js" / "findings.js").read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
        assert forbidden not in findings_js
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", findings_js)
    ui_text_js = (_REPO_ROOT / "web" / "js" / "ui_text.js").read_text(encoding="utf-8")
    combined_findings = findings_js + "\n" + ui_text_js
    for txt in (
        "Chương này chưa làm sổ đổi gì.",
        "Chưa cập nhật sổ cho chương này.",
        "Hoàn tác",
        "Đã hoàn tác",
    ):
        assert txt in combined_findings, f"Thiếu chuỗi {txt!r}"

    runs_js = (_REPO_ROOT / "web" / "js" / "writing_runs.js").read_text(encoding="utf-8")
    assert "Đang cập nhật sổ" in runs_js
    presets_js = (_REPO_ROOT / "web" / "js" / "presets.js").read_text(encoding="utf-8")
    assert '"update_state_enabled"' in presets_js
    assert '"update_state"' in presets_js


def test_o_brief_fallback_strips_state_and_goal_ids():
    """(o) strip_entity_ids và render_brief_text gỡ S-12, G-3 khỏi chữ."""
    cleaned = strip_entity_ids("C-1 giữ S-12 và theo G-3 ở E-4 cùng T-2", {1: "Ngọc"})
    assert cleaned == "Ngọc giữ và theo ở cùng"
    assert "S-12" not in cleaned
    assert "G-3" not in cleaned

    brief = {
        "frame": {"now": "S-12 đang ở bến đò", "continues_from": "Từ G-3"},
        "scenes": [
            {
                "scene_index": 1,
                "setting": "Sân nhà S-5",
                "pov": {"character": "C-1", "preoccupied_with": "G-3"},
                "people": [
                    {
                        "character": "C-1",
                        "now": "S-12",
                        "wants": {"what": "G-3", "from": "", "how": "", "stance": ""},
                        "voice": "",
                        "knows": "",
                        "not_knows": "",
                    }
                ],
                "callbacks": [],
                "must": "",
                "lens": "",
                "physical": "",
            }
        ],
    }
    rendered = render_brief_text(brief)
    assert "S-12" not in rendered
    assert "G-3" not in rendered
    assert "S-5" not in rendered


def test_p_rerun_close_goal_event_link_and_outline_running_status(tmp_path: Path):
    """(p) Chạy lại 3 lần đóng mục tiêu không nhân đôi event_link; hoàn tác xóa đúng link của phiên bản đó và giữ link phiên bản khác; outline_review biết updating_state."""
    env = _seed_book_with_summarized_ch1(tmp_path, "p_goal_link.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]

        # Chương 1 tạo mục tiêu kèm event_link ở phiên bản ver1
        apply_update_state(
            conn,
            ch1_id,
            ver1_id,
            {
                "review": "Mở mục tiêu ở ch1.",
                "state_changes": [],
                "relation_changes": [],
                "goal_changes": [
                    {
                        "character": f"C-{ngoc_id}",
                        "goal_id": None,
                        "status": "new",
                        "text": "Tìm cuốn sổ cũ",
                        "event_ref": 1,
                        "quote": "Ngọc quyết định đi tìm lại cuốn sổ cũ trước khi trời sáng.",
                    }
                ],
            },
        )
        goals = list_character_goals(conn, ngoc_id)
        assert len(goals) == 1
        goal_id = goals[0]["id"]
        assert len(list_event_links(conn, target_table="character_goal", target_id=goal_id)) == 1

        # Chương 2 đóng mục tiêu với event_ref: 0
        ch2 = create_chapter(conn, book_id, "Sáng hôm sau")
        ver2 = save_chapter_content(conn, ch2["id"], "Ngọc tìm thấy cuốn sổ cũ trên bàn.")
        apply_summary(
            conn,
            ch2["id"],
            ver2["id"],
            {
                "scenes": [
                    {
                        "scene_index": 1,
                        "location": "Bến đò",
                        "time_of_day": "morning",
                        "time_expr": {"text": "sáng", "anchor": "previous_chapter", "offset_days": 1, "certainty": "exact"},
                        "present": [{"character": f"C-{ngoc_id}", "mode": "active"}],
                        "summary": "Ngọc tìm thấy cuốn sổ cũ.",
                    }
                ],
                "events": [
                    {
                        "scene_index": 1,
                        "content": "Ngọc tìm thấy cuốn sổ cũ trên bàn.",
                        "participants": [f"C-{ngoc_id}"],
                        "kind": "action",
                        "quote": "Ngọc tìm thấy cuốn sổ cũ trên bàn.",
                    }
                ],
                "chapter_summary": ("Ngọc tìm thấy cuốn sổ cũ đặt ngay ngắn trên bàn gỗ buổi sáng. " * 8).strip()[:450],
                "one_line": "Ngọc tìm thấy cuốn sổ cũ.",
                "new_names": [],
                "ends_at": {"location": "Bến đò", "hanging": "Mở sổ ra đọc."},
            },
        )

        close_reply = {
            "review": "Ngọc đạt mục tiêu.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [
                {
                    "character": f"C-{ngoc_id}",
                    "goal_id": f"G-{goal_id}",
                    "status": "achieved",
                    "text": "",
                    "event_ref": 0,
                    "quote": "Ngọc tìm thấy cuốn sổ cũ trên bàn.",
                }
            ],
        }
        t, _ = _make_queued_transport(
            [{"content": json.dumps(close_reply, ensure_ascii=False)} for _ in range(3)]
        )

        # (a) Chạy lại 3 lần trên chương 2 -> luôn đúng 1 event_link của ver2 (cộng 1 của ver1)
        for _ in range(3):
            res = run_update_state(conn, ch2["id"], config=_TEST_AI_CONFIG, transport=t)
            assert res["applied"]["goals"] == 1
            all_links = list_event_links(conn, target_table="character_goal", target_id=goal_id)
            v1_links = [lk for lk in all_links if lk["chapter_version_id"] == ver1_id]
            v2_links = [lk for lk in all_links if lk["chapter_version_id"] == ver2["id"]]
            assert len(v1_links) == 1
            assert len(v2_links) == 1

        # (b) & (c) Hoàn tác dòng đóng ở ver2 -> 0 event_link của ver2, mục tiêu về active, event_link ver1 còn nguyên
        active_v2_changes = [
            lc
            for lc in list_ledger_changes(conn, chapter_version_id=ver2["id"])
            if lc["undone"] == 0
        ]
        assert len(active_v2_changes) == 1
        undo_ledger_change(conn, active_v2_changes[0]["id"])

        reopened = list_character_goals(conn, ngoc_id)[0]
        assert reopened["status"] == "active"
        assert reopened["closed_chapter_number"] is None
        remaining_links = list_event_links(conn, target_table="character_goal", target_id=goal_id)
        assert len(remaining_links) == 1
        assert remaining_links[0]["chapter_version_id"] == ver1_id
    finally:
        conn.close()

    # Lỗi 2: outline_review.js nhận diện updating_state trong _OUTLINE_RUNNING_STATUSES
    outline_review_js = (_REPO_ROOT / "web" / "js" / "outline_review.js").read_text(
        encoding="utf-8"
    )
    match = re.search(
        r"const\s+_OUTLINE_RUNNING_STATUSES\s*=\s*new\s+Set\(\[(.*?)\]\);",
        outline_review_js,
        flags=re.S,
    )
    assert match is not None
    statuses = set(re.findall(r'"([^"]+)"', match.group(1)))
    assert statuses == {
        "outlining",
        "briefing",
        "drafting",
        "summarizing",
        "updating_state",
    }


def test_q_prompt_current_address_terms_format_variants_and_filters(tmp_path: Path):
    """(g) Khối Xưng hô hiện hành hiện đúng mẫu P3 (có cách khác, AI đề xuất), lọc người vắng/đã đóng, rỗng -> (chưa có)."""
    env = _seed_book_with_summarized_ch1(tmp_path, "q_addr_prompt.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]
        preset = get_effective_preset(conn, book_id)

        # Chưa có hàng xưng hô nào -> (chưa có)
        prompt_empty = build_update_state_prompt(conn, ch1_id, preset)
        assert "## Xưng hô hiện hành\n(chưa có)" in prompt_empty

        # Thêm nhân vật vắng mặt ở chương 1
        vang = create_character(conn, book_id, {"name": "Vắng", "tier": "support"})

        # 1. Hàng manual có cách xưng/gọi khác
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": ngoc_id,
                "listener_character_id": minh_id,
                "self_term": "em",
                "listener_term": "anh",
                "self_term_variants": ["tôi", "mình"],
                "listener_term_variants": ["cậu"],
                "valid_from_day": 2,
                "source": "manual",
            },
        )
        # 2. Hàng ai_suggested
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": minh_id,
                "listener_character_id": ngoc_id,
                "self_term": "anh",
                "listener_term": "em",
                "source": "ai_suggested",
            },
        )
        # 3. Hàng đã đóng -> không xuất hiện
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": ngoc_id,
                "listener_character_id": minh_id,
                "self_term": "tôi",
                "listener_term": "ông",
                "valid_from_day": 1,
                "valid_to_day": 2,
            },
        )
        # 4. Hàng của người vắng mặt -> không xuất hiện
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": ngoc_id,
                "listener_character_id": vang["id"],
                "self_term": "cháu",
                "listener_term": "chú",
            },
        )

        prompt = build_update_state_prompt(conn, ch1_id, preset)
        section = prompt.split("## Xưng hô hiện hành\n", 1)[1].split("\n## ", 1)[0]
        expected_line_1 = (
            f'- C-{ngoc_id} Ngọc → C-{minh_id} Minh: '
            'xưng "em", gọi "anh"; cách xưng khác: "tôi", "mình"; cách gọi khác: "cậu"'
        )
        expected_line_2 = (
            f'- C-{minh_id} Minh → C-{ngoc_id} Ngọc: '
            'xưng "anh", gọi "em" (AI đề xuất)'
        )
        assert expected_line_1 in section
        assert expected_line_2 in section
        assert "ông" not in section
        assert "Vắng" not in section
    finally:
        conn.close()


def test_r_address_used_four_branches_and_u2(tmp_path: Path):
    """P6.b,c,d: nhánh a (manual & ai_suggested giữ nguyên), nhánh c (address_new, 0 hàng/0 A2/0 ledger_change, khác cách cùng cặp=1, chiều ngược riêng), nhánh d (A1 + address_change) và U2."""
    env = _seed_book_with_summarized_ch1(tmp_path, "r_addr_branches.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]
        tho_id = env["tho"]["id"]

        update_chapter_story_days(conn, ch1_id, 3, 4)

        # Cặp 1 (Ngọc -> Minh): manual có biến thể -> nhánh a
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": ngoc_id,
                "listener_character_id": minh_id,
                "self_term": "em",
                "listener_term": "anh",
                "self_term_variants": ["mình"],
                "source": "manual",
            },
        )
        # Cặp 2 (Minh -> Ngọc): ai_suggested cũ -> nhánh a, giữ nguyên ai_suggested, không ledger_change
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": minh_id,
                "listener_character_id": ngoc_id,
                "self_term": "anh",
                "listener_term": "em",
                "source": "ai_suggested",
            },
        )
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "support"})
        conn.execute(
            "UPDATE scene SET present_json = ? WHERE chapter_id = ? AND chapter_version_id = ?",
            (
                json.dumps(
                    [
                        {"character_id": ngoc_id, "mode": "active"},
                        {"character_id": minh_id, "mode": "active"},
                        {"character_id": tho_id, "mode": "silent"},
                        {"character_id": lan["id"], "mode": "active"},
                    ]
                ),
                ch1_id,
                ver1_id,
            ),
        )
        conn.commit()
        # Cặp (Lan -> Minh): đang ghi tôi/anh -> trang xưng em/anh -> nhánh d + relation_changes chiều ngược Minh -> Lan
        at_lan_minh = create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": lan["id"],
                "listener_character_id": minh_id,
                "self_term": "tôi",
                "listener_term": "anh",
                "source": "manual",
            },
        )
        # Cặp (Lan -> Ngọc): đang ghi cháu/cô -> không có relation_changes -> nhánh d chỉ A1, không proposal
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": lan["id"],
                "listener_character_id": ngoc_id,
                "self_term": "cháu",
                "listener_term": "cô",
                "source": "manual",
            },
        )

        payload = {
            "review": "Kiểm xưng hô 3 nhánh.",
            "state_changes": [],
            "relation_changes": [
                {
                    "from": f"C-{minh_id}",
                    "to": f"C-{lan['id']}",
                    "temperature": 2,
                    "note": "Gắn bó hơn",
                    "event_ref": 0,
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                }
            ],
            "goal_changes": [],
            "address_used": [
                # a: khớp manual qua variant + hoa thường
                {
                    "speaker": f"C-{ngoc_id}",
                    "listener": f"C-{minh_id}",
                    "self_term": "Mình",
                    "listener_term": "ANH",
                    "quote": "Anh đi đâu vậy?",
                },
                # a: khớp ai_suggested cũ -> giữ nguyên ai_suggested, không ledger_change
                {
                    "speaker": f"C-{minh_id}",
                    "listener": f"C-{ngoc_id}",
                    "self_term": "anh",
                    "listener_term": "em",
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                },
                # c: chưa có hàng (Ngọc -> Ông Thợ) -> proposal address_new
                {
                    "speaker": f"C-{ngoc_id}",
                    "listener": f"C-{tho_id}",
                    "self_term": " cháu ",
                    "listener_term": " ông ",
                    "quote": "Ông Thợ gật đầu chào từ bên đường rồi quay vào nhà.",
                },
                # c lặp lại cùng cặp khác cách -> vẫn giữ mục đầu tiên, không thêm mục thứ 2
                {
                    "speaker": f"C-{ngoc_id}",
                    "listener": f"C-{tho_id}",
                    "self_term": "tôi",
                    "listener_term": "bác",
                    "quote": "Ông Thợ gật đầu chào từ bên đường rồi quay vào nhà.",
                },
                # c chiều ngược (Ông Thợ -> Ngọc) -> cặp khác -> mục address_new riêng
                {
                    "speaker": f"C-{tho_id}",
                    "listener": f"C-{ngoc_id}",
                    "self_term": "ta",
                    "listener_term": "cháu",
                    "quote": "Ông Thợ gật đầu chào từ bên đường rồi quay vào nhà.",
                },
                # d + relation chiều ngược -> A1 + proposal address_change
                {
                    "speaker": f"C-{lan['id']}",
                    "listener": f"C-{minh_id}",
                    "self_term": "em",
                    "listener_term": "anh",
                    "quote": "Anh đi đâu vậy?",
                },
                # d không có relation_changes -> chỉ A1, không proposal
                {
                    "speaker": f"C-{lan['id']}",
                    "listener": f"C-{ngoc_id}",
                    "self_term": "em",
                    "listener_term": "chị",
                    "quote": "Ngọc hỏi dưới hiên gỗ.",
                },
                # U2: câu trích bịa -> bỏ
                {
                    "speaker": f"C-{minh_id}",
                    "listener": f"C-{lan['id']}",
                    "self_term": "anh",
                    "listener_term": "em",
                    "quote": "Câu trích không hề tồn tại.",
                },
            ],
        }
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(payload, ensure_ascii=False)}]
        )
        res = run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=transport)
        assert [d["code"] for d in res["dropped"]] == ["U2"]

        # Không có ledger_change nào cho address_term (không insert, không update ai_suggested)
        addr_changes = [
            lc
            for lc in list_ledger_changes(conn, chapter_version_id=ver1_id)
            if lc["target_table"] == "address_term"
        ]
        assert addr_changes == []

        # Minh -> Ngọc giữ ai_suggested; không có hàng mới cho Ngọc <-> Ông Thợ
        open_terms = {
            (r["speaker_character_id"], r["listener_character_id"]): r
            for r in address_terms_at(conn, book_id, story_day=None)
        }
        assert len(open_terms) == 4
        assert open_terms[(minh_id, ngoc_id)]["source"] == "ai_suggested"
        assert (ngoc_id, tho_id) not in open_terms
        assert (tho_id, ngoc_id) not in open_terms

        # Findings chỉ còn 2 A1 (không còn A2)
        findings = [f for f in list_findings(conn, ch1_id) if f["source"] == "address"]
        assert [f["rule_id"] for f in findings] == ["A1", "A1"]
        assert all(f["severity"] == "observe" for f in findings)

        # Proposals: 2 address_new (Ngọc->Ông Thợ giữ mục đầu, Ông Thợ->Ngọc riêng) + 1 address_change (Lan->Minh)
        props = list_proposals(conn, ch1_id)
        assert len(props) == 3
        p_new_ngoc_tho = [
            p for p in props if p["kind"] == "address_new" and p["character_id"] == ngoc_id
        ][0]
        p_new_tho_ngoc = [
            p for p in props if p["kind"] == "address_new" and p["character_id"] == tho_id
        ][0]
        p_chg_lan_minh = [
            p for p in props if p["kind"] == "address_change" and p["character_id"] == lan["id"]
        ][0]
        assert p_new_ngoc_tho["payload_json"] == {
            "listener_character_id": tho_id,
            "self_term": "cháu",
            "listener_term": "ông",
            "quote": "Ông Thợ gật đầu chào từ bên đường rồi quay vào nhà.",
        }
        assert p_new_tho_ngoc["payload_json"] == {
            "listener_character_id": ngoc_id,
            "self_term": "ta",
            "listener_term": "cháu",
            "quote": "Ông Thợ gật đầu chào từ bên đường rồi quay vào nhà.",
        }
        assert p_chg_lan_minh["payload_json"] == {
            "address_term_id": at_lan_minh["id"],
            "listener_character_id": minh_id,
            "self_term": "em",
            "listener_term": "anh",
            "change_reason": "Gắn bó hơn",
            "quote": "Anh đi đâu vậy?",
        }
    finally:
        conn.close()


def test_s_rerun_no_duplicates_and_respects_accepted_dismissed(tmp_path: Path):
    """P6.e & P5.2: Chạy lại không nhân đôi address_new/A1/U4/pending; giữ accepted; không tạo lại ô (kể cả address_new) đã dismissed; cặp khác có; kiểm tổng số mục."""
    env = _seed_book_with_summarized_ch1(tmp_path, "s_rerun_prop.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]
        tho_id = env["tho"]["id"]

        # Tạo hàng manual cho Minh -> Ngọc để sinh A1
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": minh_id,
                "listener_character_id": ngoc_id,
                "self_term": "tôi",
                "listener_term": "cô",
                "source": "manual",
            },
        )
        ai_out = {
            "review": "Lần chạy lại.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "address_used": [
                # Chưa có hàng -> address_new (không ghi address_term, không A2)
                {
                    "speaker": f"C-{ngoc_id}",
                    "listener": f"C-{minh_id}",
                    "self_term": "em",
                    "listener_term": "anh",
                    "quote": "Anh đi đâu vậy?",
                },
                # Khác bảng -> A1
                {
                    "speaker": f"C-{minh_id}",
                    "listener": f"C-{ngoc_id}",
                    "self_term": "anh",
                    "listener_term": "em",
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                },
            ],
            "core_change_proposals": [
                {
                    "character": f"C-{ngoc_id}",
                    "field": "backstory",
                    "from": "",
                    "to": "Từng bỏ quê lên phố.",
                    "reason": "Nhắc lại quá khứ",
                    "event_refs": [0],
                },
                {
                    "character": f"C-{ngoc_id}",
                    "field": "identity",
                    "from": "",
                    "to": "Người giữ sổ cũ",
                    "reason": "Nhiệm vụ mới",
                    "event_refs": [1],
                },
                {
                    "character": f"C-{minh_id}",
                    "field": "inner_nature",
                    "from": "",
                    "to": "Rời bến đò",
                    "reason": "Lên đường",
                    "event_refs": [0],
                },
            ],
        }
        t, _ = _make_queued_transport(
            [{"content": json.dumps(ai_out, ensure_ascii=False)} for _ in range(2)]
        )
        run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=t)
        assert len(address_terms_at(conn, book_id)) == 1
        assert len(list_findings(conn, ch1_id)) == 2  # A1, U4
        props_1 = list_proposals(conn, ch1_id)
        assert len(props_1) == 3  # address_new Ngọc->Minh, identity của Ngọc, inner_nature của Minh

        # Chạy lại lần 2 -> không nhân đôi
        run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=t)
        assert len(address_terms_at(conn, book_id)) == 1
        assert len(list_findings(conn, ch1_id)) == 2
        props_2 = list_proposals(conn, ch1_id)
        assert len(props_2) == 3

        # Nhận identity của Ngọc, bỏ inner_nature của Minh, bỏ address_new Ngọc -> Minh
        p_ngoc_core = [
            p for p in props_2 if p["kind"] == "core_change" and p["character_id"] == ngoc_id
        ][0]
        p_minh_core = [
            p for p in props_2 if p["kind"] == "core_change" and p["character_id"] == minh_id
        ][0]
        p_addr_new = [p for p in props_2 if p["kind"] == "address_new"][0]
        accept_proposal(conn, p_ngoc_core["id"], {"value": "Người giữ sổ"})
        dismiss_proposal(conn, p_minh_core["id"])
        dismiss_proposal(conn, p_addr_new["id"])

        # Chạy lại lần 3 kèm knowledge_voice của Ngọc và cặp address_new khác (Ngọc -> Ông Thợ)
        ai_out_3 = {
            **ai_out,
            "address_used": [
                *ai_out["address_used"],
                {
                    "speaker": f"C-{ngoc_id}",
                    "listener": f"C-{tho_id}",
                    "self_term": "cháu",
                    "listener_term": "ông",
                    "quote": "Ông Thợ gật đầu chào từ bên đường rồi quay vào nhà.",
                },
            ],
            "core_change_proposals": [
                *ai_out["core_change_proposals"],
                {
                    "character": f"C-{ngoc_id}",
                    "field": "knowledge_voice",
                    "from": "",
                    "to": "Giữ lời hứa",
                    "reason": "Quyết tâm",
                    "event_refs": [1],
                },
            ],
        }
        # Chạy lại lần 3 trên phiên bản mới (để gọi AI mới do L2 tái dùng mốc khi chữ không đổi)
        ver1_v2 = save_chapter_content(conn, ch1_id, env["content1"])
        apply_summary(
            conn,
            ch1_id,
            ver1_v2["id"],
            {
                "scenes": [
                    {
                        "scene_index": 1,
                        "location": "Quán trà",
                        "time_of_day": "evening",
                        "time_expr": {"text": "", "anchor": "previous_chapter", "offset_days": 0, "certainty": "unknown"},
                        "present": [
                            {"character": f"C-{ngoc_id}", "mode": "active"},
                            {"character": f"C-{minh_id}", "mode": "active"},
                            {"character": f"C-{tho_id}", "mode": "active"},
                        ],
                        "summary": "Ngọc, Minh và Ông Thợ ở quán trà.",
                    }
                ],
                "events": [
                    {
                        "scene_index": 1,
                        "content": "Minh cầm đèn dầu rời quán trà ra bến đò.",
                        "participants": [f"C-{minh_id}", f"C-{ngoc_id}"],
                        "kind": "action",
                        "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                    },
                    {
                        "scene_index": 1,
                        "content": "Ngọc quyết định đi tìm cuốn sổ cũ trước khi trời sáng.",
                        "participants": [f"C-{ngoc_id}", f"C-{tho_id}"],
                        "kind": "decision",
                        "quote": "Ngọc quyết định đi tìm lại cuốn sổ cũ trước khi trời sáng.",
                    },
                ],
                "chapter_summary": ("Ngọc, Minh và Ông Thợ nói chuyện ở quán trà rồi Minh rời ra bến đò trước khi trời sáng. " * 5).strip(),
                "one_line": "Minh ra bến đò, Ngọc quyết tìm sổ cũ.",
                "new_names": [],
                "ends_at": {"location": "Bến đò", "hanging": "Trời sắp sáng."},
            },
        )
        t3, _ = _make_queued_transport(
            [{"content": json.dumps(ai_out_3, ensure_ascii=False)}]
        )
        run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=t3)
        props_3 = list_proposals(conn, ch1_id)
        # P5.2: khẳng định tổng số mục (không chỉ gom theo khóa) để không lọt mục pending trùng
        assert len(props_3) == 5
        statuses_by_key = {
            (
                p["kind"],
                p["character_id"],
                p["payload_json"].get("field") or p["payload_json"].get("listener_character_id"),
            ): p["status"]
            for p in props_3
        }
        assert statuses_by_key == {
            ("core_change", ngoc_id, "identity"): "accepted",
            ("core_change", minh_id, "inner_nature"): "dismissed",
            ("address_new", ngoc_id, minh_id): "dismissed",
            ("core_change", ngoc_id, "knowledge_voice"): "pending",
            ("address_new", ngoc_id, tho_id): "pending",
        }
    finally:
        conn.close()


def test_t_undo_address_term_ledger_changes_and_subject_labels(tmp_path: Path):
    """(j) Hoàn tác address_term insert/update (dữ liệu cũ 6.5b dựng qua create_ledger_change), từ chối khi đã đổi tiếp, và nhãn subject_label."""
    env = _seed_book_with_summarized_ch1(tmp_path, "t_undo_addr.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]

        # 1. Insert address_term + dòng sổ insert -> hoàn tác -> xóa hàng
        at_ins = create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": ngoc_id,
                "listener_character_id": minh_id,
                "self_term": "em",
                "listener_term": "anh",
                "source": "ai_suggested",
                "valid_from_day": 1,
            },
        )
        lc1 = create_ledger_change(
            conn,
            {
                "chapter_version_id": ver1_id,
                "target_table": "address_term",
                "target_id": at_ins["id"],
                "action": "insert",
                "before_json": None,
                "after_json": at_ins,
            },
        )
        lcs_1 = list_ledger_changes(conn, chapter_version_id=ver1_id)
        assert len(lcs_1) == 1
        assert lcs_1[0]["target_table"] == "address_term" and lcs_1[0]["action"] == "insert"
        labeled_1 = _build_ledger_change_subject_labels(conn, lcs_1)
        assert labeled_1[0]["subject_label"] == "Xưng hô: Ngọc → Minh"

        undo_ledger_change(conn, lc1["id"])
        assert address_terms_at(conn, book_id) == []

        # 2. Tạo sẵn hàng ai_suggested từ chương 1 -> chương 2 ghi sổ update thành manual -> hoàn tác về ai_suggested
        at_sug = create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": minh_id,
                "listener_character_id": ngoc_id,
                "self_term": "anh",
                "listener_term": "em",
                "source": "ai_suggested",
                "valid_from_day": 1,
            },
        )
        ch2 = create_chapter(conn, book_id, "Chương 2")
        ver2 = save_chapter_content(conn, ch2["id"], "Anh nói với em bên cầu.")
        conn.execute(
            "UPDATE address_term SET source = 'manual' WHERE id = ?",
            (at_sug["id"],),
        )
        conn.commit()
        after_manual = {**at_sug, "source": "manual"}
        lc2 = create_ledger_change(
            conn,
            {
                "chapter_version_id": ver2["id"],
                "target_table": "address_term",
                "target_id": at_sug["id"],
                "action": "update",
                "before_json": at_sug,
                "after_json": after_manual,
            },
        )
        assert address_terms_at(conn, book_id)[0]["source"] == "manual"
        undo_ledger_change(conn, lc2["id"])
        assert address_terms_at(conn, book_id)[0]["source"] == "ai_suggested"

        # 3. Đổi thành manual lần nữa rồi tác giả đổi xưng hô (đóng hàng cũ) -> hoàn tác phải từ chối
        conn.execute(
            "UPDATE address_term SET source = 'manual' WHERE id = ?",
            (at_sug["id"],),
        )
        conn.commit()
        lc3 = create_ledger_change(
            conn,
            {
                "chapter_version_id": ver2["id"],
                "target_table": "address_term",
                "target_id": at_sug["id"],
                "action": "update",
                "before_json": at_sug,
                "after_json": after_manual,
            },
        )
        change_address_term(
            conn,
            at_sug["id"],
            {
                "valid_from_day": 5,
                "self_term": "tôi",
                "listener_term": "cô",
                "change_reason": "Giận dỗi",
            },
        )
        with pytest.raises(
            ValueError,
            match="Sổ đã đổi tiếp ở chương sau, không hoàn tác được dòng này.",
        ):
            undo_ledger_change(conn, lc3["id"])
    finally:
        conn.close()


def test_u_core_change_proposals_backstory_legacy_key_tier_and_no_core_version(tmp_path: Path):
    """(k) core_change_proposals: backstory->U4, khóa lạ từ lời dặn cũ bỏ qua êm, extra thử identity->U3, hợp lệ tạo proposal không ghi character_core_version."""
    env = _seed_book_with_summarized_ch1(tmp_path, "u_core_props.db")
    conn = env["conn"]
    try:
        ch1_id = env["ch1"]["id"]
        ver1_id = env["ver1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        tho_id = env["tho"]["id"]

        ev_rows = conn.execute(
            "SELECT id FROM story_event WHERE chapter_id = ? AND chapter_version_id = ? ORDER BY id ASC",
            (ch1_id, ver1_id),
        ).fetchall()
        ev1_id = int(ev_rows[1]["id"])

        core_vers_before = list_character_core_versions(conn, ngoc_id)
        assert core_vers_before == []

        payload = {
            "review": "Đề xuất thẻ lõi.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "core_change_proposals": [
                # backstory -> U4, không proposal
                {
                    "character": f"C-{ngoc_id}",
                    "field": "backstory",
                    "from": "cũ",
                    "to": "Quá khứ bịa thêm",
                    "reason": "Thử",
                    "event_refs": [0],
                },
                # khóa từ lời dặn cũ chưa nâng F5 -> bỏ qua êm, không lỗi U3
                {
                    "character": f"C-{ngoc_id}",
                    "field": "long_goal",
                    "from": "Giữ im lặng",
                    "to": "Hỏi thẳng sự thật",
                    "reason": "Bạo dạn hơn",
                    "event_refs": [0],
                },
                # extra thử khóa của mảng chính (identity) -> U3
                {
                    "character": f"C-{tho_id}",
                    "field": "identity",
                    "from": "",
                    "to": "Trọng chữ tín",
                    "reason": "Giúp đỡ",
                    "event_refs": [0],
                },
                # khóa hợp lệ -> core_change
                {
                    "character": f"C-{ngoc_id}",
                    "field": "identity",
                    "from": "",
                    "to": "Người tìm sổ cũ",
                    "reason": "Quyết định tìm sổ",
                    "event_refs": [1, 50],
                },
            ],
        }
        res = apply_update_state(conn, ch1_id, ver1_id, payload)
        assert [d["code"] for d in res["dropped"]] == ["U3"]
        assert list_character_core_versions(conn, ngoc_id) == []

        u4_findings = [f for f in list_findings(conn, ch1_id) if f["source"] == "state"]
        assert len(u4_findings) == 1
        assert u4_findings[0]["rule_id"] == "U4"
        assert u4_findings[0]["severity"] == "suggest"
        assert u4_findings[0]["excerpt"] == "Quá khứ bịa thêm"
        assert "mảng Chuyện cũ của Ngọc" in u4_findings[0]["advice"]

        props = list_proposals(conn, ch1_id)
        assert len(props) == 1
        p_core_ngoc = props[0]
        assert p_core_ngoc["kind"] == "core_change"
        assert p_core_ngoc["character_id"] == ngoc_id
        from app.pipeline.action_lock import compute_input_hash

        assert p_core_ngoc["payload_json"] == {
            "field": "identity",
            "from": "",
            "to": "Người tìm sổ cũ",
            "change_reason": "Quyết định tìm sổ",
            "evidence_story_event_ids": [ev1_id],
            "input_hash": compute_input_hash(""),
        }
    finally:
        conn.close()


def test_p5_4_rerun_with_empty_address_used_clears_a1_findings(tmp_path: Path):
    """P5.4: Lần chạy đầu có A1; chạy lại với address_used rỗng -> không còn phát hiện address nào của phiên bản đó."""
    env = _seed_book_with_summarized_ch1(tmp_path, "p5_4_clear_a1.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch1_id = env["ch1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]

        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": minh_id,
                "listener_character_id": ngoc_id,
                "self_term": "tôi",
                "listener_term": "cô",
                "source": "manual",
            },
        )
        out_1 = {
            "review": "Lần 1 có A1.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "address_used": [
                {
                    "speaker": f"C-{minh_id}",
                    "listener": f"C-{ngoc_id}",
                    "self_term": "anh",
                    "listener_term": "em",
                    "quote": "Minh cầm chiếc đèn dầu rời khỏi quán trà ra bến đò.",
                }
            ],
        }
        out_2 = {
            "review": "Lần 2 không có address_used.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "address_used": [],
        }
        t, _ = _make_queued_transport(
            [
                {"content": json.dumps(out_1, ensure_ascii=False)},
                {"content": json.dumps(out_2, ensure_ascii=False)},
            ]
        )
        run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=t)
        assert [f["rule_id"] for f in list_findings(conn, ch1_id) if f["source"] == "address"] == ["A1"]

        # Xóa mốc lưu để lần gọi kế tiếp gọi AI trả out_2 (L2 tái dùng mốc nếu còn mốc)
        conn.execute(
            "DELETE FROM save_checkpoint WHERE chapter_version_id = ? AND step = 'update_state'",
            (env["ver1"]["id"],),
        )
        conn.commit()
        run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=t)
        assert [f for f in list_findings(conn, ch1_id) if f["source"] == "address"] == []
    finally:
        conn.close()
