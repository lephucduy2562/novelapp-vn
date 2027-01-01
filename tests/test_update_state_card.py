"""Bộ kiểm thử cho GD7-NV09: thẻ lõi người có mặt vào update_state, lời dặn bản 2, trần 132000, bỏ tự nhận đổi lõi."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any
import unicodedata

import httpx

from app.context_pack import DEFAULT_CONTEXT_BUDGET_CHARS
from app.pipeline import (
    apply_summary,
    build_update_state_prompt,
    derive_after_save,
    get_writing_step,
    list_writing_steps,
    load_prompt_file,
    run_update_state,
)
from app.pipeline.brief import (
    _build_card_core_parts,
    _build_present_core_cards,
    _render_block4_with_trimming,
    build_brief_prompt,
)
from app.preset import get_effective_preset, update_preset
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.world import (
    create_character,
    create_state_row,
    list_proposals,
    load_character_card_schema,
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


def _make_queued_transport(
    replies: list[dict[str, Any]],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queue = list(replies)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        reply = queue.pop(0) if queue else {"content": "{}"}
        payload = {
            "id": "mock-chat-1",
            "model": body.get("model", "model-chinh"),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": reply["content"]},
                    "finish_reason": reply.get("finish_reason", "stop"),
                }
            ],
            "usage": {
                "prompt_tokens": 120,
                "completion_tokens": 60,
                "total_tokens": 180,
            },
        }
        return httpx.Response(200, json=payload)

    return httpx.MockTransport(_handler), recorded


def _extract_section(prompt: str, heading: str) -> str:
    marker = f"\n{heading}\n"
    start = prompt.find(marker)
    if start == -1 and prompt.startswith(f"{heading}\n"):
        start = 0
        body_start = len(heading) + 1
    else:
        assert start != -1, f"Không thấy tiêu đề {heading}"
        body_start = start + len(marker)
    next_match = re.search(r"\n## [^\n]+\n", prompt[body_start:])
    end = body_start + next_match.start() if next_match else len(prompt)
    return f"{heading}\n{prompt[body_start:end]}".rstrip("\n")


def _split_char_blocks(section_text: str) -> dict[str, str]:
    blocks: dict[str, str] = {}
    parts = re.split(r"(?=^### )", section_text, flags=re.MULTILINE)
    for part in parts:
        stripped = part.strip()
        if not stripped.startswith("### "):
            continue
        first_line = stripped.splitlines()[0]
        blocks[first_line] = stripped
    return blocks


def _to_update_state_expected_block(brief_char_block: str, label_to_key: dict[str, str]) -> str:
    lines = brief_char_block.splitlines()
    out: list[str] = []
    for line in lines:
        if line.startswith(
            ("Xuất hiện:", "Con người lúc này:", "Tình trạng hiện tại (mới hơn hồ sơ")
        ):
            break
        replaced = line
        for label, key in label_to_key.items():
            prefix = f"{label}: "
            if line.startswith(prefix):
                replaced = f"{label} ({key}): {line[len(prefix):]}"
                break
        out.append(replaced)
    return "\n".join(out)


def _strip_brief_extra_parts(brief_char_block: str) -> str:
    lines = brief_char_block.splitlines()
    out: list[str] = []
    for line in lines:
        if line.startswith(
            ("Xuất hiện:", "Con người lúc này:", "Tình trạng hiện tại (mới hơn hồ sơ")
        ):
            break
        out.append(line)
    return "\n".join(out)


def _seed_three_tier_book(tmp_path: Path, db_name: str) -> dict[str, Any]:
    conn = open_database(tmp_path / db_name)
    book = create_book(conn, "Truyện hồ sơ năm mảng")
    ngoc = create_character(
        conn,
        book["id"],
        {
            "name": "Ngọc",
            "tier": "main",
            "core_json": {
                "identity": "Thư lại trẻ ở phủ huyện",
                "knowledge_voice": "Nói gọn, ít dùng tiếng lóng",
                "inner_nature": "Tìm sự thật vụ cháy kho, giữ lời hứa với người đã khuất " + ("g" * 400),
                "appearance": "Cao gầy, vai hơi khom",
                "backstory": "Từng chứng kiến vụ cháy kho lương năm mười tuổi " + ("b" * 400),
            },
        },
    )
    minh = create_character(
        conn,
        book["id"],
        {
            "name": "Minh",
            "tier": "support",
            "core_json": {
                "identity": "Người lái đò đêm ở bến cũ",
                "knowledge_voice": "Giọng trầm, rành mọi ngóc ngách sông nước",
                "inner_nature": "Giữ yên ổn cho con gái nhỏ, ưu tiên đường rút lui " + ("k" * 400),
                "appearance": "Vạm vỡ, bàn tay chai sần",
                "backstory": "Từng đi lính biên ải mười năm trước khi về chèo đò " + ("h" * 400),
            },
        },
    )
    tho = create_character(
        conn,
        book["id"],
        {
            "name": "Ông Thợ",
            "tier": "extra",
            "core_json": {
                "snapshot": "Thợ rèn già đầu xóm bến, áo vải nâu sờn, tay cầm búa",
            },
        },
    )
    update_setting_profile(conn, book["id"], {"pov_character_id": ngoc["id"]})

    create_state_row(
        conn,
        book["id"],
        {"subject_character_id": ngoc["id"], "attr_key": "mood", "value": "Cảnh giác"},
    )

    ch1 = create_chapter(conn, book["id"], "Đêm bến đò")
    content1 = (
        '— "Anh đi đâu vậy?" Ngọc hỏi dưới hiên gỗ.\n'
        "Minh cầm chiếc đèn dầu rời quán trà ra bến đò.\n"
        "Ông Thợ gật đầu chào từ bên đường rồi quay vào nhà."
    )
    ver1 = save_chapter_content(conn, ch1["id"], content1)

    outline = {
        "chapter_goal": "Hỏi thăm chuyến đò đêm",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": ""},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "evening",
                "location": "Bến đò",
                "pov": f"C-{ngoc['id']}",
                "present": [f"C-{ngoc['id']}", f"C-{minh['id']}", f"C-{tho['id']}"],
                "purpose": "Dò hỏi",
                "beats": [
                    make_beat("Hỏi chuyện chuyến đò", actors=[f"C-{ngoc['id']}", f"C-{minh['id']}"]),
                ],
            }
        ],
        "ends_on": {"kind": "lửng", "text": "Đèn dầu khuất sau sương"},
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
        "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, approved_at, created_at) "
        "VALUES (?, ?, ?, '2026-11-21T00:00:00Z', '2026-11-21T00:00:00Z')",
        (
            ch1["id"],
            json.dumps(outline, ensure_ascii=False),
            json.dumps({}, ensure_ascii=False),
        ),
    )
    conn.commit()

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
                "summary": "Ngọc hỏi Minh rồi Minh ra bến đò, Ông Thợ nhìn theo.",
            }
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Minh cầm chiếc đèn dầu rời quán trà ra bến đò.",
                "participants": [f"C-{ngoc['id']}", f"C-{minh['id']}"],
                "kind": "action",
                "quote": "Minh cầm chiếc đèn dầu rời quán trà ra bến đò.",
            }
        ],
        "chapter_summary": ("Ngọc hỏi Minh dưới hiên gỗ trước khi Minh cầm đèn dầu ra bến đò, Ông Thợ đứng nhìn. " * 6).strip(),
        "one_line": "Minh ra bến đò.",
        "new_names": [],
        "ends_at": {"location": "Bến đò", "hanging": "Đèn dầu khuất sau sương."},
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
        "outline": outline,
    }


def test_a_present_cards_match_brief_character_blocks(tmp_path: Path) -> None:
    """(a) Khối thẻ từng người trong update_state trùng từng chữ với brief sau khi bỏ Xuất hiện, Con người lúc này, Tình trạng hiện tại."""
    env = _seed_three_tier_book(tmp_path, "card_a.db")
    conn = env["conn"]
    try:
        preset = get_effective_preset(conn, env["book_id"])
        ch1_id = env["ch1"]["id"]

        brief_prompt = build_brief_prompt(conn, ch1_id, preset)
        us_prompt = build_update_state_prompt(conn, ch1_id, preset)

        brief_card_section = _extract_section(brief_prompt, "## Hồ sơ nhân vật có mặt")
        us_card_section = _extract_section(us_prompt, "## Hồ sơ nhân vật có mặt")

        brief_blocks = _split_char_blocks(brief_card_section)
        us_blocks = _split_char_blocks(us_card_section)
        assert list(us_blocks.keys()) == list(brief_blocks.keys())
        assert len(us_blocks) == 3

        # Xác nhận brief thật sự có các phần sẽ bị bỏ ở update_state, còn Ngoại hình thì cả hai đều có
        ngoc_header = next(h for h in brief_blocks if f"[C-{env['ngoc']['id']}]" in h)
        assert "Ngoại hình:" in brief_blocks[ngoc_header]
        assert "Xuất hiện:" in brief_blocks[ngoc_header]
        assert "Tình trạng hiện tại (mới hơn hồ sơ" in brief_blocks[ngoc_header]

        schema = load_character_card_schema()
        label_to_key = {
            str(f["label"]): str(f["key"]) for f in (schema.get("fields") or [])
        }
        # GĐ8b chỉ đổi nhãn giao diện. Gói AI vẫn dùng đúng chữ ban đầu.
        assert schema["snapshot"]["label"] == "Phác họa ngắn"
        label_to_key["Hộp ba ý"] = "snapshot"

        for header, us_block in us_blocks.items():
            assert us_block == _to_update_state_expected_block(
                brief_blocks[header], label_to_key
            )
    finally:
        conn.close()


def test_b_card_block_omits_stripped_parts_and_sits_between_present_and_state(tmp_path: Path) -> None:
    """(b) Khối hồ sơ nằm giữa Người có mặt và Tình trạng hiện tại, có Ngoại hình (kèm khóa) nhưng không có Xuất hiện / Tình trạng hiện tại (mới hơn hồ sơ)."""
    env = _seed_three_tier_book(tmp_path, "card_b.db")
    conn = env["conn"]
    try:
        preset = get_effective_preset(conn, env["book_id"])
        us_prompt = build_update_state_prompt(conn, env["ch1"]["id"], preset)

        pos_present = us_prompt.index("\n## Người có mặt\n")
        pos_cards = us_prompt.index("\n## Hồ sơ nhân vật có mặt\n")
        pos_state = us_prompt.index("\n## Tình trạng hiện tại\n")
        assert pos_present < pos_cards < pos_state

        card_section = _extract_section(us_prompt, "## Hồ sơ nhân vật có mặt")
        assert "Ngoại hình (appearance):" in card_section
        assert "Xuất hiện:" not in card_section
        assert "Con người lúc này:" not in card_section
        assert "Tình trạng hiện tại (mới hơn hồ sơ" not in card_section
    finally:
        conn.close()


def test_d_trimming_drops_support_unshown_fields_first_like_brief(tmp_path: Path) -> None:
    """(d) Khi brief_card_chars nhỏ, _build_present_core_cards bỏ Chuyện cũ của support trước, giữ Tính nết và Ngoại hình."""
    env = _seed_three_tier_book(tmp_path, "card_d.db")
    conn = env["conn"]
    try:
        ch1_id = env["ch1"]["id"]
        ngoc_id = env["ngoc"]["id"]
        minh_id = env["minh"]["id"]

        # Tính ngưỡng cắt bậc 1 (giữ được các mảng sau khi bỏ Chuyện cũ của support)
        preset_full = get_effective_preset(conn, env["book_id"])
        full_cards = _build_present_core_cards(conn, ch1_id, [ngoc_id, minh_id], preset_full)
        assert "Chuyện cũ: Từng đi lính biên ải" in full_cards

        # Lấy ngưỡng nằm giữa bản chưa cắt và bản đã cắt Chuyện cũ của Minh
        small_budget = len(full_cards) - 10
        update_preset(conn, env["book_id"], {"brief_card_chars": small_budget})
        preset_small = get_effective_preset(conn, env["book_id"])

        trimmed_cards = _build_present_core_cards(conn, ch1_id, [ngoc_id, minh_id], preset_small)
        blocks = _split_char_blocks(trimmed_cards)
        minh_block = next(b for h, b in blocks.items() if f"[C-{minh_id}]" in h)
        ngoc_block = next(b for h, b in blocks.items() if f"[C-{ngoc_id}]" in h)

        # Chuyện cũ của support bị cắt; Thông tin cơ bản, Vốn sống, Tính nết và Ngoại hình của support giữ nguyên
        assert "Thông tin cơ bản: Người lái đò đêm ở bến cũ" in minh_block
        assert "Vốn sống và cách thể hiện: Giọng trầm" in minh_block
        assert "Tính nết và điều theo đuổi: Giữ yên ổn cho con gái nhỏ" in minh_block
        assert "Ngoại hình: Vạm vỡ, bàn tay chai sần" in minh_block
        assert "Chuyện cũ:" not in minh_block
        # Main ở bậc 1 vẫn giữ nguyên các mảng kể cả Chuyện cũ
        assert "Chuyện cũ: Từng chứng kiến vụ cháy kho lương" in ngoc_block

        # So khớp trực tiếp với _render_block4_with_trimming của brief trên cùng đầu vào
        schema = load_character_card_schema()
        fields_send_mode = {
            str(f["key"]): str(f.get("send_mode") or "always")
            for f in (schema.get("fields") or [])
        }
        expected_entries = []
        for ch_obj in (env["ngoc"], env["minh"]):
            parts = _build_card_core_parts(ch_obj, schema)
            expected_entries.append({**parts, "tail_lines": [], "appearance_status": None})
        assert trimmed_cards == _render_block4_with_trimming(
            expected_entries, fields_send_mode, small_budget
        )
    finally:
        conn.close()


def test_e_no_present_characters_renders_placeholder(tmp_path: Path) -> None:
    """(e) Không có ai có mặt -> '## Hồ sơ nhân vật có mặt\\n(chưa có)'."""
    conn = open_database(tmp_path / "card_e.db")
    try:
        book = create_book(conn, "Truyện vắng người")
        ch1 = create_chapter(conn, book["id"], "Cảnh trống")
        ver1 = save_chapter_content(conn, ch1["id"], "Gió thổi qua bãi lau vắng lặng suốt buổi chiều.")
        apply_summary(
            conn,
            ch1["id"],
            ver1["id"],
            {
                "scenes": [
                    {
                        "scene_index": 1,
                        "location": "Bãi lau",
                        "time_of_day": "afternoon",
                        "time_expr": {
                            "text": "buổi chiều",
                            "anchor": "previous_scene",
                            "offset_days": 0,
                            "certainty": "exact",
                        },
                        "present": [],
                        "summary": "Bãi lau vắng người.",
                    }
                ],
                "events": [],
                "chapter_summary": ("Bãi lau vắng lặng suốt buổi chiều không một bóng người qua lại dưới nắng nhạt. " * 6).strip(),
                "one_line": "Bãi lau vắng người.",
                "new_names": [],
                "ends_at": {"location": "Bãi lau", "hanging": "Gió chiều chưa dứt."},
            },
        )
        preset = get_effective_preset(conn, book["id"])
        assert (
            _build_present_core_cards(conn, ch1["id"], [], preset, for_update_state=True)
            == "## Hồ sơ nhân vật có mặt\n(chưa có)"
        )

        us_prompt = build_update_state_prompt(conn, ch1["id"], preset)
        assert "## Người có mặt\n(chưa có)\n\n## Hồ sơ nhân vật có mặt\n(chưa có)\n\n## Tình trạng hiện tại" in us_prompt
    finally:
        conn.close()


def test_f_run_update_state_logs_cards_in_input_json_and_budget_132000(tmp_path: Path) -> None:
    """(f) Chạy run_update_state với AI giả: input_json nhật ký có khối hồ sơ; trần mặc định là 132000."""
    assert DEFAULT_CONTEXT_BUDGET_CHARS["update_state"] == 132000

    env = _seed_three_tier_book(tmp_path, "card_f.db")
    conn = env["conn"]
    try:
        ch1_id = env["ch1"]["id"]
        reply = {
            "review": "Không có thay đổi lớn.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "knowledge": [],
            "thread_updates": [],
            "debt_updates": [],
            "new_debts": [],
            "address_used": [],
            "core_change_proposals": [],
        }
        transport, recorded = _make_queued_transport(
            [{"content": json.dumps(reply, ensure_ascii=False)}]
        )
        res = run_update_state(conn, ch1_id, config=_TEST_AI_CONFIG, transport=transport)
        assert res["over_budget"] is False
        assert len(recorded) == 1

        steps = list_writing_steps(conn, chapter_id=ch1_id)
        us_steps = [s for s in steps if s["role"] == "update_state"]
        assert len(us_steps) == 1
        detail = get_writing_step(conn, us_steps[0]["id"])
        assert detail["input_json"]["messages"][0]["role"] == "system"
        sent_text = detail["input_json"]["messages"][1]["content"]
        assert "## Hồ sơ nhân vật có mặt" in sent_text
        assert "Thông tin cơ bản (identity): Thư lại trẻ ở phủ huyện" in sent_text
    finally:
        conn.close()


def test_g_core_change_never_auto_accepted_and_derive_drops_auto_accept_ready(tmp_path: Path) -> None:
    """(g) Đề xuất core_change đủ điều kiện cũ vẫn pending, thẻ không đổi; derive_after_save không trả auto_accept_ready."""
    env = _seed_three_tier_book(tmp_path, "card_g.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ngoc_id = env["ngoc"]["id"]
        ch1_id = env["ch1"]["id"]
        before_core = conn.execute(
            "SELECT core_json FROM character WHERE id = ?", (ngoc_id,)
        ).fetchone()[0]

        # Tạo chương 2 đã tóm tắt để có 2 sự kiện chứng ở 2 chương khác nhau
        ch2 = create_chapter(conn, book_id, "Tin dữ sáng hôm sau")
        ver2 = save_chapter_content(
            conn,
            ch2["id"],
            "Ngọc bước ra giữa sân đình nhận ấn triện trước mặt cả tổng.",
        )
        apply_summary(
            conn,
            ch2["id"],
            ver2["id"],
            {
                "scenes": [
                    {
                        "scene_index": 1,
                        "location": "Sân đình",
                        "time_of_day": "morning",
                        "time_expr": {
                            "text": "sáng hôm sau",
                            "anchor": "previous_scene",
                            "offset_days": 1,
                            "certainty": "exact",
                        },
                        "present": [{"character": f"C-{ngoc_id}", "mode": "active"}],
                        "summary": "Ngọc nhận ấn triện ở sân đình.",
                    }
                ],
                "events": [
                    {
                        "scene_index": 1,
                        "content": "Ngọc nhận ấn triện ở sân đình.",
                        "participants": [f"C-{ngoc_id}"],
                        "kind": "action",
                        "quote": "Ngọc bước ra giữa sân đình nhận ấn triện trước mặt cả tổng.",
                    }
                ],
                "chapter_summary": ("Ngọc bước ra giữa sân đình nhận ấn triện trước mặt dân tổng vào sáng sớm hôm sau. " * 5).strip(),
                "one_line": "Ngọc nhận ấn triện.",
                "new_names": [],
                "ends_at": {"location": "Sân đình", "hanging": "Dân tổng bàn tán."},
            },
        )
        ch1_ev = conn.execute(
            "SELECT id FROM story_event WHERE chapter_id = ? AND deleted = 0 ORDER BY id ASC LIMIT 1",
            (ch1_id,),
        ).fetchone()[0]
        ch2_ev = conn.execute(
            "SELECT id FROM story_event WHERE chapter_id = ? AND deleted = 0 ORDER BY id ASC LIMIT 1",
            (ch2["id"],),
        ).fetchone()[0]

        # Gắn thêm chứng ở chương 1 qua một đề xuất pending cùng field 'identity'
        conn.execute(
            "INSERT INTO proposal "
            "(book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'core_change', ?, ?, 'pending', '2026-11-21T00:00:00Z')",
            (
                book_id,
                env["ver1"]["id"],
                ngoc_id,
                json.dumps(
                    {
                        "field": "identity",
                        "from": "Thư lại trẻ ở phủ huyện",
                        "to": "Tri huyện mới nhậm chức",
                        "change_reason": "Dấu hiệu từ đêm trước",
                        "evidence_story_event_ids": [int(ch1_ev)],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()

        reply_ch2 = {
            "review": "Ngọc nhận ấn triện, đổi chức danh.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "knowledge": [],
            "thread_updates": [],
            "debt_updates": [],
            "new_debts": [],
            "address_used": [],
            "core_change_proposals": [
                {
                    "character": f"C-{ngoc_id}",
                    "field": "identity",
                    "from": "Thư lại trẻ ở phủ huyện",
                    "to": "Tri huyện mới nhậm chức",
                    "reason": "Nhận ấn triện trước tổng",
                    "event_refs": [0],
                }
            ],
        }
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(reply_ch2, ensure_ascii=False)}]
        )
        run_update_state(conn, ch2["id"], config=_TEST_AI_CONFIG, transport=transport)
        derive_res = derive_after_save(conn, ch2["id"])

        assert "auto_accept_ready" not in derive_res
        assert list(derive_res.keys()) == ["updated_events", "status_changed"]
        assert int(ch2_ev) > 0

        props_ch2 = [p for p in list_proposals(conn, ch2["id"]) if p["kind"] == "core_change"]
        assert len(props_ch2) == 1
        assert props_ch2[0]["status"] == "pending"

        after_core = conn.execute(
            "SELECT core_json FROM character WHERE id = ?", (ngoc_id,)
        ).fetchone()[0]
        assert after_core == before_core
    finally:
        conn.close()


def test_h_update_state_prompt_v2_matches_design_section_7() -> None:
    """(h) Lời dặn update_state.md bản 4 khớp nguyên văn 08_LOI_DAN_CAC_VAI.md §7."""
    body, ver = load_prompt_file("update_state.md")
    assert ver == 5

    design_text = read_design_doc("08_LOI_DAN_CAC_VAI.md")
    sec_start = design_text.index("## 7. `update_state`")
    lines = design_text[sec_start:].splitlines()
    fences = [i for i, line in enumerate(lines) if line.strip() == "```"]
    assert len(fences) >= 2
    expected_body = unicodedata.normalize(
        "NFC", "\n".join(lines[fences[0] + 1 : fences[1]])
    )
    assert body == expected_body
