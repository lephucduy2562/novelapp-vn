"""Bộ kiểm thử GĐ5 5.7: gói và chọn ngữ cảnh — bớt trùng, khối có nhãn, xếp cho bộ đệm, nhật ký chọn bỏ."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Any
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest

from app.context_pack import (
    DEFAULT_CONTEXT_BUDGET_CHARS,
    DRAFT_FORBIDDEN_BLOCK_GROUPS,
    ROLE_PACKET_SPECS,
    ContextBlock,
    RolePacket,
    apply_cross_block_references,
    assemble_role_packet,
    build_context_pack,
    gather_candidates,
    render_brief_candidates,
    validate_role_packet_specs,
)
from app.main import create_app
from app.pipeline import (
    approve_outline,
    build_brief_packet,
    build_brief_prompt,
    build_card_suggest_packet,
    build_consolidate_packet,
    build_draft_packet,
    build_plan_unit_packet,
    build_refine_packet,
    build_summarize_packet,
    build_update_state_packet,
    call_role_json,
    consolidate_plot_unit,
    create_writing_run,
    get_writing_step,
    list_writing_steps,
    suggest_character_card,
    suggest_plot_unit_plan,
)
from app.preset import DEFAULT_PRESET, get_effective_preset, update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    list_chapter_versions,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    close_plot_unit,
    create_address_term,
    create_character,
    create_character_pair,
    create_fixed_fact,
    create_foreshadow,
    create_lore_entry,
    create_plot_thread,
    create_plot_unit,
    create_relation,
    create_state_row,
    create_story_fact,
    list_plot_units,
    set_character_knowledge,
    update_setting_profile,
)
from experiments.measure_context_packet import measure_context_packet
from tests.beats_helpers import make_beat, make_beats_plan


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
            "api_key": "sk-mock-nv07",
        }
    ],
    "model": [
        {
            "name": "model-chinh",
            "provider": "mock",
            "max_output_tokens": 65536,
            "context_window_tokens": 128000,
        }
    ],
}


def _make_queued_sse_transport(
    replies: list[dict[str, Any]],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    recorded: list[dict[str, Any]] = []
    idx = {"i": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        recorded.append(body)
        cur = idx["i"]
        idx["i"] += 1
        item = replies[cur] if cur < len(replies) else {"content": "{}"}
        status = int(item.get("status", 200))
        if status != 200:
            return httpx.Response(status, text=str(item.get("text", "err")))
        content = str(item.get("content", ""))
        finish = str(item.get("finish_reason", "stop"))
        chunk1 = {
            "choices": [{"delta": {"content": content}, "finish_reason": None}]
        }
        chunk2 = {
            "choices": [{"delta": {}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 45},
        }
        sse_body = (
            f"data: {json.dumps(chunk1, ensure_ascii=False)}\n\n"
            f"data: {json.dumps(chunk2, ensure_ascii=False)}\n\n"
            "data: [DONE]\n\n"
        )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=sse_body,
        )

    return httpx.MockTransport(_handler), recorded


def _insert_scene_and_event(
    conn: sqlite3.Connection,
    *,
    book_id: int,
    chapter_id: int,
    chapter_version_id: int,
    scene_index: int = 1,
    location: str = "Hiên nhà",
    story_day: int | None = 1,
    content: str = "Sự kiện mẫu",
    quote: str = "",
    character_ids: list[int] | None = None,
    importance: int = 2,
    pinned: int = 0,
    offstage: int = 0,
) -> int:
    cids = character_ids or []
    existing_sc = conn.execute(
        "SELECT id FROM scene WHERE chapter_version_id = ? AND scene_index = ?",
        (chapter_version_id, scene_index),
    ).fetchone()
    if existing_sc is None:
        conn.execute(
            "INSERT INTO scene ("
            "chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
            "is_flashback, time_of_day, location, pov_character_id, present_json, "
            "summary, hanging, created_at"
            ") VALUES (?, ?, ?, ?, 'exact', 0, 'morning', ?, NULL, ?, '', '', '2026-12-01T00:00:00Z')",
            (
                chapter_id,
                chapter_version_id,
                scene_index,
                story_day,
                location,
                json.dumps([{"character_id": cid, "mode": "active"} for cid in cids]),
            ),
        )
    cur = conn.execute(
        "INSERT INTO story_event (book_id, chapter_id, chapter_version_id, scene_index, kind, "
        "content, quote, story_day, importance, importance_source, status, pinned, offstage, "
        "character_ids, hidden_witness_ids, deleted) "
        "VALUES (?, ?, ?, ?, 'action', ?, ?, ?, ?, 'derived', 'active', ?, ?, ?, '[]', 0)",
        (
            book_id,
            chapter_id,
            chapter_version_id,
            scene_index,
            content,
            quote or content,
            story_day,
            importance,
            pinned,
            offstage,
            json.dumps(cids),
        ),
    )
    conn.commit()
    assert cur.lastrowid is not None
    return int(cur.lastrowid)


def _make_sample_outline(
    lan_ref: str,
    minh_ref: str,
    *,
    recall_queries: list[str] | None = None,
    debts: list[dict[str, Any]] | None = None,
    reveals: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    beat_kwargs: dict[str, Any] = {}
    if debts:
        beat_kwargs["debt_actions"] = debts
    if reveals:
        beat_kwargs["reveals"] = reveals
    return {
        "chapter_goal": "Kiểm tra gói ngữ cảnh.",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": ""},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Phòng sách",
                "pov": lan_ref,
                "present": [lan_ref, minh_ref],
                "purpose": "Gặp nhau và trao đổi",
                "beats": [
                    make_beat(
                        "Trao đổi về sự việc cũ.",
                        actors=[lan_ref, minh_ref],
                        **beat_kwargs,
                    ),
                    make_beat(
                        "Minh đặt vật chứng lên bàn.",
                        actors=[minh_ref],
                    ),
                ],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Hiên sau",
                "pov": lan_ref,
                "present": [lan_ref, minh_ref],
                "purpose": "Chốt lại.",
                "beats": [
                    make_beat("Lan gật đầu.", actors=[lan_ref]),
                    make_beat("Minh ra về.", actors=[minh_ref]),
                ],
            },
        ],
        "ends_on": {"kind": "lửng", "text": "Cánh cửa khép lại."},
        "recall_queries": recall_queries or [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _seed_multichapter_book(tmp_path: Path, name: str = "ctx_pkt.db") -> dict[str, Any]:
    db_path = tmp_path / name
    conn = open_database(db_path)
    book = create_book(conn, "Truyện thử gói ngữ cảnh")
    book_id = int(book["id"])

    lan = create_character(
        conn,
        book_id,
        {
            "name": "Lan",
            "tier": "main",
            "gender": "female",
            "age": 24,
            "core_json": {
                "identity": "Thủ thư trẻ tại phố cổ.",
                "appearance": "Mái tóc buộc cao.",
                "inner_nature": "Điềm tĩnh nhưng đa nghi.",
                "knowledge_voice": "Am hiểu sổ sách cổ.",
                "backstory": "Từng học ở Huế nhiều năm.",
            },
        },
    )
    minh = create_character(
        conn,
        book_id,
        {
            "name": "Minh",
            "tier": "support",
            "gender": "male",
            "age": 27,
            "core_json": {
                "identity": "Thợ sửa đồng hồ góc phố.",
                "appearance": "Đeo kính gọng mảnh.",
                "inner_nature": "Chậm rãi, hay giữ chuyện trong lòng.",
                "knowledge_voice": "Thạo máy cơ khí.",
                "backstory": "Lớn lên bên bến sông.",
            },
        },
    )
    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
            "narrative_pov": "third_limited",
            "pov_character_id": int(lan["id"]),
        },
    )
    create_fixed_fact(conn, book_id, "Không có phép thuật trong thành phố.", author_only=False)
    create_fixed_fact(conn, book_id, "Bí mật tác giả: chiếc khóa là giả.", author_only=True)
    create_lore_entry(
        conn,
        book_id,
        {"title": "Tiệm sách cổ", "content": "Nằm cuối ngõ trúc.", "always_include": True, "author_only": False},
    )

    ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
    ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
    ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
    update_chapter_story_days(conn, int(ch1["id"]), 1, 2)
    update_chapter_story_days(conn, int(ch2["id"]), 3, 4)
    update_chapter_story_days(conn, int(ch3["id"]), 5, 6)

    v1 = save_chapter_content(conn, int(ch1["id"]), "Lan mở cửa tiệm sách lúc sáng sớm. Ngoài ngõ vắng tanh.")
    v2 = save_chapter_content(conn, int(ch2["id"]), "Minh đặt chiếc đồng hồ cũ lên bàn gỗ trong phòng sách.")
    conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (int(v1["id"]), int(ch1["id"])))
    conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (int(v2["id"]), int(ch2["id"])))
    conn.commit()

    return {
        "db_path": db_path,
        "conn": conn,
        "book_id": book_id,
        "lan": lan,
        "minh": minh,
        "ch1": ch1,
        "ch2": ch2,
        "ch3": ch3,
        "v1": v1,
        "v2": v2,
    }


def _assert_cache_order_and_char_invariants(packet_log: dict[str, Any]) -> None:
    blocks = list(packet_log["blocks"])
    rank_map = {"book": 0, "chapter": 1, "call": 2}
    user_ranks = [
        rank_map[b["stability"]]
        for b in blocks
        if b["group"] != "role_prompt" and b["status"] in ("sent", "trimmed")
    ]
    assert user_ranks == sorted(user_ranks)

    sys_chars_list = [
        int(b["chars"])
        for b in blocks
        if b["group"] == "role_prompt" and b["status"] in ("sent", "trimmed")
    ]
    usr_chars_list = [
        int(b["chars"])
        for b in blocks
        if b["group"] != "role_prompt" and b["status"] in ("sent", "trimmed")
    ]
    expected_sys = sum(sys_chars_list) + max(0, len(sys_chars_list) - 1) * 2
    expected_usr = sum(usr_chars_list) + max(0, len(usr_chars_list) - 1) * 2
    assert packet_log["system_chars"] == expected_sys
    assert packet_log["user_chars"] == expected_usr
    assert packet_log["total_sent_chars"] == expected_sys + expected_usr


def test_01_brief_deduplication_seven_points_positive_and_negative(tmp_path: Path) -> None:
    """5.2 (1)-(7): 7 điểm bớt trùng cho brief (cả ca dương và ca âm) + không giới hạn cứng ở đường g."""
    env = _seed_multichapter_book(tmp_path, "brief_dedup.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = int(env["lan"]["id"])
        minh_id = int(env["minh"]["id"])
        ch1_id = int(env["ch1"]["id"])
        ch2_id = int(env["ch2"]["id"])
        ch3_id = int(env["ch3"]["id"])
        v1_id = int(env["v1"]["id"])
        v2_id = int(env["v2"]["id"])

        # Điểm 1 & 2: trạng thái và cặp đôi đã in trong hồ sơ nhân vật / thẻ đôi
        sr = create_state_row(
            conn,
            book_id,
            {"subject_character_id": lan_id, "attr_key": "mood", "value": "Cảnh giác", "valid_from_day": 3},
        )
        create_character_pair(conn, book_id, {"first_character_id": lan_id, "second_character_id": minh_id})
        rel = create_relation(
            conn,
            book_id,
            {
                "from_character_id": lan_id,
                "to_character_id": minh_id,
                "bond_role": "Đồng nghiệp cũ",
                "note": "Tin tưởng vừa phải",
                "valid_from_day": 1,
            },
        )

        # Điểm 5: nợ hậu quả có nhãn == nội dung và nhãn != nội dung
        d_dup_text = create_foreshadow(
            conn,
            book_id,
            {
                "kind": "consequence",
                "label": "Bong gân cổ tay trái",
                "content": "Bong gân cổ tay trái",
                "holder_character_id": lan_id,
            },
        )
        d_diff_text = create_foreshadow(
            conn,
            book_id,
            {
                "kind": "consequence",
                "label": "Mất chìa khóa",
                "content": "Không mở được tủ sắt",
                "holder_character_id": lan_id,
            },
        )

        # Điểm 6: xưng hô dạng gọn pair_line trong brief
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": lan_id,
                "listener_character_id": minh_id,
                "self_term": "tôi",
                "listener_term": "anh",
                "usage_note": "Xưng xã giao trước mặt người lạ rất dài để thử bỏ chú thích.",
                "valid_from_day": 1,
            },
        )

        # Điểm 7 vs Điểm 3: ch0 (cũ) giữ ev_noise & ev_high_ids ngoài recent_chapters=2;
        # ch1 giữ ev_ch1 (nằm trong path c); ch2 là CHƯƠNG TRƯỚC (bị bỏ khỏi đường c nhưng vẫn trong used_ids)
        ch0 = create_chapter(conn, book_id, "Chương 0", number=0)
        v0 = save_chapter_content(conn, int(ch0["id"]), "Mở đầu chương 0.")
        v0_id = int(v0["id"])
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (v0_id, int(ch0["id"])))
        conn.commit()

        ev_ch1 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=v1_id,
            story_day=1,
            content="Sự kiện chương 1 vẫn cần nhắc ở đường c.",
            character_ids=[lan_id],
        )
        ev_ch2 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch2_id,
            chapter_version_id=v2_id,
            story_day=3,
            content="Sự kiện chương 2 đã nằm ngay trong CHƯƠNG TRƯỚC.",
            character_ids=[lan_id, minh_id],
        )

        # Điểm 3: đường g lọc nhiễu < 0.15 nhưng giữ khớp cao > 50 mục (không bị cắt bởi per_recall_query cũ)
        ev_noise = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=int(ch0["id"]),
            chapter_version_id=v0_id,
            story_day=0,
            content="Buổi chiều ngoài phố có tiếng rao bánh.",
            character_ids=[],
        )
        ev_high_ids: list[int] = []
        for idx in range(55):
            eid = _insert_scene_and_event(
                conn,
                book_id=book_id,
                chapter_id=int(ch0["id"]),
                chapter_version_id=v0_id,
                story_day=0,
                content=f"Mảnh đồng hồ bạc phát sáng lạ số {idx}",
                character_ids=[],
            )
            ev_high_ids.append(eid)

        outline = _make_sample_outline(
            f"C-{lan_id}",
            f"C-{minh_id}",
            recall_queries=["mảnh đồng hồ bạc phát sáng", "tiếng bước chân dưới cầu thang gỗ cũ mục rỗng"],
        )
        # Đặt chapter_plan để build_brief_packet đọc được
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (ch3_id, json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()
        update_preset(conn, book_id, {"candidate_caps": {"recent_chapters": 2, "per_recall_query": 2}})
        preset = get_effective_preset(conn, book_id)

        pkt = build_brief_packet(conn, ch3_id, preset)
        user_msg = pkt.messages[1]["content"]

        # (1) Đường a bị lược ở khối memory_candidates khi parity khớp thẻ nhân vật
        mem_blk = next(b for b in pkt.blocks if b.group == "memory_candidates")
        assert f"S-{sr['id']}" not in mem_blk.content

        # (2) Đường b bị lược ở memory_candidates vì đã in trong present_dual_cards
        assert f"Thẻ đôi các cặp có mặt" in user_msg
        assert "### Đường b" not in mem_blk.content
        assert f"Tin tưởng vừa phải" in next(b.content for b in pkt.blocks if b.group == "present_dual_cards")

        # (3) Nhiễu < 0.15 bị bỏ, toàn bộ 55 mục khớp cao ở đường g vẫn giữ (không bị per_recall_query=2 cắt), không in "(không tìm thấy)"
        assert f"[E-{ev_noise}]" not in mem_blk.content
        assert "(không tìm thấy)" not in mem_blk.content
        kept_high = sum(1 for eid in ev_high_ids if f"[E-{eid}]" in mem_blk.content)
        assert kept_high == 55

        # (4) Dàn ý thu gọn: bỏ mảng rỗng, giữ khóa null
        outline_blk = next(b for b in pkt.blocks if b.group == "chapter_outline")
        assert '"new_characters":[]' not in outline_blk.content
        assert '"flashback_day":null' in outline_blk.content
        assert '"ends_on":' in outline_blk.content

        # (5) Đường h: nhãn == nội dung không in lặp hai lần; nhãn != nội dung giữ nguyên
        assert f"- [D-{d_dup_text['id']}] Hậu quả phải thấy của Lan: Bong gân cổ tay trái" in mem_blk.content
        assert "Bong gân cổ tay trái: Bong gân cổ tay trái" not in mem_blk.content
        assert "Bong gân cổ tay trái — Bong gân cổ tay trái" not in mem_blk.content
        assert f"- [D-{d_diff_text['id']}] Hậu quả phải thấy của Lan: Mất chìa khóa — Không mở được tủ sắt" in mem_blk.content

        # (6) Xưng hô gọn trong brief, không dính chuỗi ghi chú dài
        addr_blk = next(b for b in pkt.blocks if b.group == "address_terms")
        assert "- Lan → Minh: Lan xưng tôi, gọi anh" in addr_blk.content
        assert "Xưng xã giao trước mặt người lạ" not in addr_blk.content

        # (7) CHƯƠNG TRƯỚC loại ev_ch2 khỏi dòng đường c, giữ ev_ch1, nhưng used_ids vẫn có cả hai
        assert f"[E-{ev_ch1}]" in mem_blk.content
        assert f"[E-{ev_ch2}]" not in mem_blk.content

        # Ca âm cho điểm (1) và (7): khi gọi gather_candidates thường (for_brief=False) và không truyền prev_active_chapter
        # (1) & (2) create_state_row và create_relation: với present_character_cards / present_dual_cards
        # Đường a chỉ lược khi giá trị ở state_row trùng với mục đã in trong present_character_cards
        # (ở đây state_row in ở mục Tình trạng hiện tại trong thẻ nhân vật khi có mặt ở ch3 -> đường a lược)
        # Và nếu state_row chỉ ở một cảnh hay lệch với thẻ thì giữ.
        raw_cand = gather_candidates(conn, ch3_id, outline, preset)
        assert f"S-{sr['id']}" in raw_cand["text"]
        assert "Tin tưởng vừa phải" in raw_cand["text"]
        assert f"[E-{ev_ch2}]" in raw_cand["text"]
        # Khi present_card_sg_uids_by_cid thiếu mục đường a -> không nổ lỗi, giữ dòng thiếu trong gói và ghi lý do
        kept_a_res = render_brief_candidates(
            conn,
            ch3_id,
            outline,
            preset,
            prev_active_chapter_number=None,
            present_card_sg_uids_by_cid={lan_id: set()},
        )
        assert f"S-{sr['id']}" in kept_a_res["text"]
        assert kept_a_res["stats"]["paths_after"]["a"] >= 1
        assert kept_a_res["reason"] and f"S-{sr['id']}" in kept_a_res["reason"]
        brief_cand_no_prev = render_brief_candidates(
            conn,
            ch3_id,
            outline,
            preset,
            prev_active_chapter_number=None,
        )
        assert f"[E-{ev_ch2}]" in brief_cand_no_prev["text"]
        _assert_cache_order_and_char_invariants(pkt.packet_log)
    finally:
        conn.close()


def test_02_outline_byte_identical_and_non_brief_default_blocks(tmp_path: Path) -> None:
    """5.3: outline giữ nguyên từng byte 1 message user; mọi vai khác đều hợp lệ bảng khai ROLE_PACKET_SPECS."""
    env = _seed_multichapter_book(tmp_path, "outline_same.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        ch3_id = int(env["ch3"]["id"])
        pack = build_context_pack(conn, ch3_id, "outline", direction="Hướng outline")
        assert "sections" in pack and len(pack["sections"]) > 0
        assert pack["total_chars"] == len(pack["text"])
        non_empty_sec = [s for s in pack["sections"] if int(s["chars"]) > 0]
        assert sum(int(s["chars"]) for s in non_empty_sec) + max(0, len(non_empty_sec) - 1) * 2 == pack["total_chars"]
        lan_id = int(env["lan"]["id"])
        minh_id = int(env["minh"]["id"])
        outline_obj = _make_sample_outline(f"C-{lan_id}", f"C-{minh_id}")
        t_out, rec_out = _make_queued_sse_transport([{"content": json.dumps(outline_obj, ensure_ascii=False)}])
        run_out = create_writing_run(conn, ch3_id, "Hướng outline", config=_TEST_AI_CONFIG, transport=t_out)
        assert run_out["status"] == "awaiting_outline_approval"
        assert len(rec_out) == 1
        assert len(rec_out[0]["messages"]) == 1
        assert rec_out[0]["messages"][0]["role"] == "user"
        assert rec_out[0]["messages"][0]["content"].endswith(pack["text"])
        # outline dùng 1 message user (qua call_role_json không đổi dạng)
        assert set(ROLE_PACKET_SPECS.keys()) == {
            "brief",
            "draft",
            "refine",
            "summarize",
            "update_state",
            "card_suggest",
            "plan_unit",
            "consolidate",
        }
        validate_role_packet_specs()
    finally:
        conn.close()


def test_03_draft_forbidden_groups_guardrail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """5.4: Chốt cấm draft — validate_role_packet_specs chặn nhóm cấm và gói draft thật không chứa nhóm cấm."""
    env = _seed_multichapter_book(tmp_path, "draft_guard.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        lan_id = int(env["lan"]["id"])
        minh_id = int(env["minh"]["id"])
        ch3_id = int(env["ch3"]["id"])
        outline = _make_sample_outline(f"C-{lan_id}", f"C-{minh_id}")
        preset = get_effective_preset(conn, env["book_id"])

        pkt = build_draft_packet(conn, ch3_id, outline, preset)
        sent_groups = {b.group for b in pkt.blocks}
        assert sent_groups.isdisjoint(DRAFT_FORBIDDEN_BLOCK_GROUPS)
        # Bí mật chỉ tác giả giữ bị lọc khỏi draft
        assert "Bí mật tác giả" not in pkt.text
        # Sạch mã định danh thực thể
        assert re.search(r"\b[CESGTDF]-\d+\b", pkt.text) is None
        _assert_cache_order_and_char_invariants(pkt.packet_log)

        # Ca dương chốt kiểm lúc nạp cấu hình: nhét từng nhóm cấm vào ROLE_PACKET_SPECS['draft'] phải nổ ValueError
        orig_draft_spec = ROLE_PACKET_SPECS["draft"]
        for forbidden_group in sorted(DRAFT_FORBIDDEN_BLOCK_GROUPS):
            bad_groups = list(orig_draft_spec["groups"]) + [
                {"group": forbidden_group, "stability": "chapter", "label": "Cấm", "droppable": False, "required": False}
            ]
            bad_spec = dict(orig_draft_spec)
            bad_spec["groups"] = bad_groups
            monkeypatch.setitem(ROLE_PACKET_SPECS, "draft", bad_spec)
            with pytest.raises(ValueError, match=forbidden_group):
                validate_role_packet_specs()
    finally:
        conn.close()


def test_04_prompt_cache_ordering_cross_chapter_prefix_and_retry(tmp_path: Path) -> None:
    """5.5: Thứ tự book->chapter->call, tiền tố giống nhau giữa 2 chương cho cache, findings/task cuối, retry nối đuôi."""
    env = _seed_multichapter_book(tmp_path, "cache_order.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = int(env["lan"]["id"])
        minh_id = int(env["minh"]["id"])
        ch2_id = int(env["ch2"]["id"])
        ch3_id = int(env["ch3"]["id"])
        save_chapter_content(conn, ch3_id, "Chương 3 có bản thảo tạm.")
        preset = get_effective_preset(conn, book_id)
        outline = _make_sample_outline(f"C-{lan_id}", f"C-{minh_id}")

        # Chữ chuẩn của khối book ở user prompt cho draft/summarize giữa ch2 và ch3 phải trùng từng byte
        pkt_draft_2 = build_draft_packet(conn, ch2_id, outline, preset)
        pkt_draft_3 = build_draft_packet(conn, ch3_id, outline, preset)
        assert pkt_draft_2.messages[0] == pkt_draft_3.messages[0]
        assert pkt_draft_2.messages[0]["role"] == "system"
        assert pkt_draft_2.messages[1]["role"] == "user"
        assert pkt_draft_2.blocks[-1].group == "task_prompt"
        book_prefix_2 = "\n\n".join(b.content for b in pkt_draft_2.blocks if b.stability == "book" and b.group != "role_prompt" and b.content)
        book_prefix_3 = "\n\n".join(b.content for b in pkt_draft_3.blocks if b.stability == "book" and b.group != "role_prompt" and b.content)
        assert book_prefix_2 and book_prefix_2 == book_prefix_3
        assert pkt_draft_3.messages[1]["content"].startswith(book_prefix_3)

        # Kiểm refine đặt machine_findings cuối cùng và phần book đầu user trùng nhau giữa các chương
        refine_2 = build_refine_packet(conn, ch2_id, preset)
        refine_3 = build_refine_packet(conn, ch3_id, preset)
        assert refine_2.messages[0] == refine_3.messages[0]
        r_book_2 = "\n\n".join(b.content for b in refine_2.blocks if b.stability == "book" and b.group != "role_prompt" and b.content)
        r_book_3 = "\n\n".join(b.content for b in refine_3.blocks if b.stability == "book" and b.group != "role_prompt" and b.content)
        assert r_book_2 == r_book_3
        _assert_cache_order_and_char_invariants(refine_3.packet_log)

        sum_2 = build_summarize_packet(conn, ch2_id, preset)
        sum_3 = build_summarize_packet(conn, ch3_id, preset)
        assert sum_2.messages[0] == sum_3.messages[0]
        s_book_2 = "\n\n".join(b.content for b in sum_2.blocks if b.stability == "book" and b.group != "role_prompt" and b.content)
        s_book_3 = "\n\n".join(b.content for b in sum_3.blocks if b.stability == "book" and b.group != "role_prompt" and b.content)
        assert s_book_2 == s_book_3
        _assert_cache_order_and_char_invariants(sum_3.packet_log)

        # call_role_json khi gọi lại giữ nguyên [system, user] đầu và nối [assistant, user] sau
        transport, recorded = _make_queued_sse_transport(
            [{"content": "{"}, {"content": '{"ok": true}'}]
        )
        call_role_json(
            conn,
            "outline",
            pkt_draft_3.messages,
            preset,
            check=lambda d: ([] if d.get("ok") else [{"code": "X", "message": "thiếu ok"}]),
            retry_prompt="Hãy trả đúng JSON có khóa ok.",
            config=_TEST_AI_CONFIG,
            transport=transport,
            packet_log=pkt_draft_3.packet_log,
        )
        assert len(recorded) == 2
        assert recorded[1]["messages"][:2] == pkt_draft_3.messages
        assert recorded[1]["messages"][2] == {"role": "assistant", "content": "{"}
        assert recorded[1]["messages"][3]["role"] == "user"
        assert recorded[1]["messages"][3]["content"].startswith("Hãy trả đúng JSON có khóa ok.")
    finally:
        conn.close()


def test_05_cross_block_references_all_target_roles(tmp_path: Path) -> None:
    """5.6: Tham chiếu khối đứng trước ở brief, plan_unit, update_state, consolidate; draft/refine giữ 0."""
    env = _seed_multichapter_book(tmp_path, "cross_ref.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = int(env["lan"]["id"])
        minh_id = int(env["minh"]["id"])

        # brief
        brief_blocks = [
            ContextBlock("role_prompt", "book", "Vai bản giao", label="Lời dặn vai"),
            ContextBlock("memory_candidates", "chapter", "### Đường d\n- [E-12] Sự kiện ký ức gốc\n- [D-5] Nợ chung: Giấu lá thư", label="Ứng viên ký ức"),
            ContextBlock("open_debts", "book", "## Nợ truyện\n- [D-5] Nợ chung: Giấu lá thư\n- [E-12] Sự kiện ký ức gốc", label="Nợ truyện đang mở"),
            ContextBlock("forbidden_reveals", "chapter", "## Cấm lộ\n- [F-9] Bí mật lá thư: Giấu lá thư — cảnh 1", label="Sự thật cấm lộ"),
        ]
        # Lưu ý: brief có stability book trước chapter nhưng apply_cross_block_references quét theo thứ tự truyền vào (đã sắp xếp trước khi gọi)
        ordered_brief = [brief_blocks[0], brief_blocks[2], brief_blocks[1], brief_blocks[3]]
        out_b, ref_b = apply_cross_block_references("brief", ordered_brief, debt_fact_links={5: 9})
        assert ref_b == 3
        assert "[E-12] (xem Nợ truyện đang mở)" in out_b[2].content
        assert "[D-5] (xem Nợ truyện đang mở)" in out_b[2].content
        assert "(nội dung như D-5)" in out_b[3].content

        # plan_unit
        plan_blocks = [
            ContextBlock("role_prompt", "book", "Vai kế hoạch", label="Lời dặn vai"),
            ContextBlock("open_threads_and_debts", "book", "## Tuyến và nợ truyện đang mở\n- D-7 [major] Hộp gỗ khóa", label="Tuyến và nợ truyện đang mở"),
            ContextBlock("main_characters", "book", f"## Nhân vật chính\n- C-{lan_id} Lan (hạng: Chính)\n  Identity: Dài dòng.", label="Nhân vật chính"),
            ContextBlock("character_list", "book", f"## Danh sách nhân vật\n- C-{lan_id} Lan (Chính): Dài dòng.\n- C-{minh_id} Minh (Phụ): Thợ đồng hồ.", label="Danh sách nhân vật"),
            ContextBlock("author_act_plan", "call", "## Kế hoạch của hồi\n- D-7 Hộp gỗ khóa — chưa gieo", label="Kế hoạch của hồi"),
        ]
        out_p, ref_p = apply_cross_block_references("plan_unit", plan_blocks)
        assert ref_p == 2
        assert f"- C-{lan_id} Lan (Chính) — xem Nhân vật chính" in out_p[3].content
        assert "D-7 (xem Tuyến và nợ truyện đang mở) — chưa gieo" in out_p[4].content

        # update_state
        us_blocks = [
            ContextBlock("role_prompt", "book", "Vai sổ", label="Lời dặn vai"),
            ContextBlock("open_debts", "book", "## Nợ truyện\n- D-3 [cảnh 1] Hẹn ở bến: Nội dung chi tiết ở nợ truyện.", label="Nợ truyện"),
            ContextBlock("story_facts", "book", "## Sự thật theo dõi\n- F-8 Nhãn sự thật: Nội dung chi tiết ở nợ truyện.\n  Ai biết: Lan", label="Sự thật theo dõi"),
        ]
        out_u, ref_u = apply_cross_block_references("update_state", us_blocks, debt_fact_links={3: 8})
        assert ref_u == 1
        assert "(nội dung như D-3)" in out_u[2].content

        # consolidate
        con_blocks = [
            ContextBlock("role_prompt", "book", "Vai gộp", label="Lời dặn vai"),
            ContextBlock("act_main_characters", "book", f"## Nhân vật chính của hồi\n- C-{lan_id} Lan\n  Thẻ đôi với C-{minh_id} Minh: Bạn cũ thân thiết.", label="Nhân vật chính trong hồi"),
            ContextBlock("act_changed_support_characters", "chapter", f"## Nhân vật phụ đổi trạng thái\n- C-{minh_id} Minh\n  Thẻ đôi với C-{lan_id} Lan: Bạn cũ thân thiết.", label="Nhân vật phụ có thay đổi"),
        ]
        out_c, ref_c = apply_cross_block_references("consolidate", con_blocks)
        assert ref_c == 1
        assert f"Thẻ đôi với C-{lan_id} Lan: (xem mục C-{lan_id} ở trên)" in out_c[2].content

        # draft và refine luôn trả 0 và không đụng khối
        d_blk = ContextBlock("task_prompt", "call", "Viết chương 3.", label="Câu nhiệm vụ")
        out_d, ref_d = apply_cross_block_references("draft", [d_blk])
        out_r, ref_r = apply_cross_block_references("refine", [d_blk])
        assert (ref_d, ref_r) == (0, 0)
        assert out_d == [d_blk] and out_r == [d_blk]
        assert book_id > 0
    finally:
        conn.close()


def test_06_packet_log_persistence_api_all_roles_trim_and_empty_required(tmp_path: Path) -> None:
    """5.7: Nâng cấp 046->047, mọi vai lưu packet_log_json, API đọc được, bất biến ký tự, cắt ứng viên & nhóm rỗng."""
    # Kiểm nâng cấp đúng từ 046 lên 047
    mig_db = tmp_path / "mig_46_47.db"
    m_conn = sqlite3.connect(mig_db)
    m_conn.row_factory = sqlite3.Row
    try:
        from app.storage.database import _MIGRATION_FILE_RE

        migrations_dir = Path(__file__).resolve().parent.parent / "app" / "storage" / "migrations"
        schema_sql = (migrations_dir.parent / "schema.sql").read_text(encoding="utf-8")
        all_files = sorted(
            f for f in migrations_dir.iterdir()
            if f.is_file() and _MIGRATION_FILE_RE.match(f.name)
        )
        m_conn.executescript(schema_sql)
        m_conn.execute("PRAGMA user_version = 1")
        for f in all_files:
            ver = int(_MIGRATION_FILE_RE.match(f.name).group(1))
            if ver <= 46:
                m_conn.executescript(f.read_text(encoding="utf-8"))
                m_conn.execute(f"PRAGMA user_version = {ver}")
        m_conn.commit()
        assert m_conn.execute("PRAGMA user_version").fetchone()[0] == 46
        cols_before = {r["name"] for r in m_conn.execute("PRAGMA table_info(writing_step)").fetchall()}
        assert "packet_log_json" not in cols_before

        applied = apply_migrations(m_conn)
        assert applied == 56
        assert m_conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        cols_after = {r["name"] for r in m_conn.execute("PRAGMA table_info(writing_step)").fetchall()}
        assert "packet_log_json" in cols_after
    finally:
        m_conn.close()

    # Kiểm ghi packet_log_json cho cả lượt viết (outline -> brief -> draft -> refine -> summarize -> update_state)
    # và 3 vai ngoài lượt (card_suggest, plan_unit, consolidate) + đọc qua HTTP API
    env = _seed_multichapter_book(tmp_path, "all_roles_log.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = int(env["lan"]["id"])
        minh_id = int(env["minh"]["id"])
        ch3_id = int(env["ch3"]["id"])
        update_preset(
            conn,
            book_id,
            {"brief_enabled": True, "auto_refine": True, "update_state_enabled": True},
        )
        outline = _make_sample_outline(f"C-{lan_id}", f"C-{minh_id}")
        ai_brief = {
            "frame": {"now": "Sáng", "continues_from": "Đồng hồ trên bàn."},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Phòng sách, buổi sáng",
                    "pov": {"character": f"C-{lan_id}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        {"character": f"C-{lan_id}", "presence": "main", "now": "kiểm tra", "outward": ""},
                        {"character": f"C-{minh_id}", "presence": "main", "now": "đợi", "outward": "đặt tay lên bàn"},
                    ],
                    "callbacks": [],
                    "must": [],
                    "beats_plan": make_beats_plan(2),
                },
                {
                    "scene_index": 2,
                    "setting": "Hiên sau, buổi chiều",
                    "pov": {"character": f"C-{lan_id}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        {"character": f"C-{lan_id}", "presence": "main", "now": "suy nghĩ", "outward": ""},
                        {"character": f"C-{minh_id}", "presence": "main", "now": "im lặng", "outward": "cúi đầu chào"},
                    ],
                    "callbacks": [],
                    "must": [],
                    "beats_plan": make_beats_plan(2),
                },
            ],
            "used_ids": [],
        }
        clean_text = (
            "Lan mở sổ kiểm lại từng trang giấy trong ánh nắng sớm ngoài khung cửa. "
            "Minh đặt tay lên nắp đồng hồ rồi gật đầu tỏ ý chờ nghe câu trả lời."
        )
        sum_reply = {
            "chapter_summary": ("Lan và Minh đối chiếu chiếc đồng hồ với cuốn sổ cổ trong phòng sách rồi quyết định mở nắp kiểm tra. " * 5).strip()[:420],
            "one_line": "Hai người đối chiếu đồng hồ và sổ cổ.",
            "ends_at": {"location": "Hiên sau", "hanging": "Nắp đồng hồ bật mở."},
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Phòng sách",
                    "time_of_day": "morning",
                    "time_expr": {"text": "sáng", "anchor": "previous_chapter", "offset_days": 0, "certainty": "exact"},
                    "present": [
                        {"character": f"C-{lan_id}", "mode": "active"},
                        {"character": f"C-{minh_id}", "mode": "active"},
                    ],
                    "summary": "Lan và Minh mở nắp đồng hồ cũ.",
                },
                {
                    "scene_index": 2,
                    "location": "Hiên sau",
                    "time_of_day": "afternoon",
                    "time_expr": {"text": "chiều", "anchor": "previous_chapter", "offset_days": 0, "certainty": "exact"},
                    "present": [
                        {"character": f"C-{lan_id}", "mode": "active"},
                        {"character": f"C-{minh_id}", "mode": "active"},
                    ],
                    "summary": "Minh ra về.",
                },
            ],
            "events": [
                {
                    "scene_index": 1,
                    "kind": "action",
                    "content": "Lan và Minh mở nắp đồng hồ cũ.",
                    "quote": "Minh đặt tay lên nắp đồng hồ rồi gật đầu tỏ ý chờ nghe câu trả lời.",
                    "participants": [f"C-{lan_id}", f"C-{minh_id}"],
                }
            ],
            "dialogues": [],
            "new_names": [],
        }
        us_reply = {
            "review": "Ổn.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
        }

        transport, _ = _make_queued_sse_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": json.dumps(ai_brief, ensure_ascii=False)},
                {"content": clean_text},
                {"content": clean_text},
                {"content": json.dumps(sum_reply, ensure_ascii=False)},
                {"content": json.dumps(us_reply, ensure_ascii=False)},
            ]
        )
        run = create_writing_run(conn, ch3_id, "Viết chương 3", config=_TEST_AI_CONFIG, transport=transport)
        done = approve_outline(conn, run["id"], outline, config=_TEST_AI_CONFIG, transport=transport)
        assert done["status"] == "done"

        steps = list_writing_steps(conn, chapter_id=ch3_id)
        seen_run_roles = {s["role"] for s in steps}
        assert seen_run_roles == {"outline", "brief", "draft", "refine", "summarize", "update_state"}
        for s in steps:
            detail = get_writing_step(conn, int(s["id"]))
            assert detail is not None
            pl = detail["packet_log_json"]
            assert isinstance(pl, dict) and pl["role"] == s["role"]
            if s["role"] != "outline":
                _assert_cache_order_and_char_invariants(pl)

        # Kiểm thêm 3 vai ngoài lượt: card_suggest, plan_unit, consolidate
        units = list_plot_units(conn, book_id)
        arc = next(u for u in units if u["level"] == "arc" and u["status"] == "active")
        act = next(u for u in units if u["level"] == "act" and u["status"] == "active")

        cs_reply = {
            "routed": [],
            "filtered": [],
            "similar_to": [],
            "options": [
                {
                    "summary": f"Hướng {i}",
                    "fields": {
                        "identity": "Thợ máy.",
                        "appearance": "Cao.",
                        "inner_nature": "Chậm rãi.",
                        "knowledge_voice": "Máy.",
                        "backstory": "Quê cũ.",
                    },
                }
                for i in range(1, 4)
            ],
            "thin": {},
        }
        pu_reply = {"acts": [{"title": "Hồi mới", "purpose": "Mở", "start_state": "Yên", "end_state": "Động", "turn": "Lộ", "stages": ["Chặng 1"]}]}
        con_reply = {"act_summary": "Tổng kết hồi 1 ngắn gọn.", "arc_so_far": "Mạch arc tới nay.", "character_now": [], "ledger_mismatch": []}
        t_extra, _ = _make_queued_sse_transport(
            [
                {"content": json.dumps(cs_reply, ensure_ascii=False)},
                {"content": json.dumps(pu_reply, ensure_ascii=False)},
                {"content": json.dumps(con_reply, ensure_ascii=False)},
            ]
        )
        suggest_character_card(conn, minh_id, {"name": "Minh"}, "Ghi chú riêng", config=_TEST_AI_CONFIG, transport=t_extra)
        suggest_plot_unit_plan(conn, arc["id"], config=_TEST_AI_CONFIG, transport=t_extra)
        close_plot_unit(conn, act["id"])
        consolidate_plot_unit(conn, act["id"], config=_TEST_AI_CONFIG, transport=t_extra)

        all_step_rows = conn.execute("SELECT id, role FROM writing_step ORDER BY id ASC").fetchall()
        all_roles = {str(r["role"]) for r in all_step_rows}
        assert all_roles >= {"outline", "brief", "draft", "refine", "summarize", "update_state", "card_suggest", "plan_unit", "consolidate"}
        for r in all_step_rows:
            st_detail = get_writing_step(conn, int(r["id"]))
            assert st_detail is not None and isinstance(st_detail["packet_log_json"], dict)
            if str(r["role"]) != "outline":
                _assert_cache_order_and_char_invariants(st_detail["packet_log_json"])

        # Kiểm qua FastAPI GET /api/writing_steps/{id}
        app = create_app(database_path=env["db_path"])
        client = TestClient(app)
        setup_resp = client.post("/api/auth/setup", json={"password": "mat_khau_thu_nghiem_123"})
        assert setup_resp.status_code == 204
        one_step_id = int(all_step_rows[-1]["id"])
        resp = client.get(f"/api/writing_steps/{one_step_id}")
        assert resp.status_code == 200
        assert isinstance(resp.json()["packet_log_json"], dict)

        # Kiểm cắt ứng viên và nhóm bắt buộc rỗng trong assemble_role_packet (không chặn, có nhật ký)
        pkt_empty_req = assemble_role_packet(
            "draft",
            [
                ContextBlock("role_prompt", "book", "Vai viết.", droppable=False, label="Lời dặn vai"),
                ContextBlock("chapter_outline", "chapter", "", droppable=False, label="Dàn ý đã duyệt"),
                ContextBlock("task_prompt", "call", "Viết.", droppable=False, label="Câu nhiệm vụ"),
            ],
        )
        outline_log = next(b for b in pkt_empty_req.packet_log["blocks"] if b["group"] == "chapter_outline")
        assert outline_log["status"] == "dropped"
        assert outline_log["reason"] == "nhóm bắt buộc rỗng"

        # Kiểm render_brief_candidates với trần total_chars để sinh dropped_items & status='trimmed'
        ch1_id = int(env["ch1"]["id"])
        v1_id = int(env["v1"]["id"])
        for idx in range(10):
            _insert_scene_and_event(
                conn,
                book_id=book_id,
                chapter_id=ch1_id,
                chapter_version_id=v1_id,
                story_day=1,
                content=f"Sự kiện gặp nhau số {idx} " + ("nội dung dài " * 12),
                character_ids=[lan_id, minh_id],
            )
        update_preset(conn, book_id, {"candidate_caps": {"recent_chapters": 1, "total_chars": 1000}})
        cand_trim = render_brief_candidates(
            conn,
            ch3_id,
            outline,
            get_effective_preset(conn, book_id),
        )
        assert cand_trim["status"] == "trimmed"
        assert len(cand_trim["dropped_items"]) >= 2
    finally:
        conn.close()


def test_07_path_g_decay_pinned_zero_decay_and_low_match(tmp_path: Path) -> None:
    """5.8: Đường g suy giảm khoảng cách theo recall_chapter_decay, pinned=1 miễn giảm, =0 tắt giảm, <min vẫn bỏ."""
    env = _seed_multichapter_book(tmp_path, "decay_g.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = int(env["lan"]["id"])
        minh_id = int(env["minh"]["id"])

        chapters: dict[int, int] = {1: int(env["ch1"]["id"]), 2: int(env["ch2"]["id"]), 3: int(env["ch3"]["id"])}
        versions: dict[int, int] = {1: int(env["v1"]["id"]), 2: int(env["v2"]["id"])}
        for num in range(4, 11):
            ch = create_chapter(conn, book_id, f"Chương {num}", number=num)
            chapters[num] = int(ch["id"])
            if num < 10:
                v = save_chapter_content(conn, chapters[num], f"Nội dung chương {num}.")
                versions[num] = int(v["id"])
                conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (versions[num], chapters[num]))
        conn.commit()

        # Để test thuần đường g ở chương 10: tạo sự kiện ở ch1 (xa) và ch8 (gần) với câu chữ y hệt -> match_score y hệt
        ev_far = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=chapters[1],
            chapter_version_id=versions[1],
            story_day=2,
            content="Chiếc hộp gỗ mun khóa đồng sáng.",
            character_ids=[],
        )
        ev_near = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=chapters[8],
            chapter_version_id=versions[8],
            story_day=2,
            content="Chiếc hộp gỗ mun khóa đồng sáng.",
            character_ids=[],
        )
        ev_low_pinned = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=chapters[8],
            chapter_version_id=versions[8],
            story_day=2,
            content="Trời sắp mưa ở ngoài hiên tối.",
            character_ids=[],
            pinned=1,
        )

        update_preset(
            conn,
            book_id,
            {
                "candidate_caps": {"recent_chapters": 1},
                "recall_min_match_score": 0.15,
                "recall_chapter_decay": 0.05,
            },
        )
        outline = _make_sample_outline(
            f"C-{lan_id}",
            f"C-{minh_id}",
            recall_queries=["hộp gỗ mun khóa đồng mái ngói rêu xanh nắng sớm hiên nhà"],
        )
        res_decay = render_brief_candidates(conn, chapters[10], outline, get_effective_preset(conn, book_id))
        g_lines = res_decay["candidates"]["lines_by_path"]["g"]
        idx_near = next(i for i, ln in enumerate(g_lines) if f"[E-{ev_near}]" in ln)
        idx_far = next(i for i, ln in enumerate(g_lines) if f"[E-{ev_far}]" in ln)
        assert idx_near < idx_far
        # ev_low_pinned dù pinned=1 nhưng < 0.15 (chỉ khớp 1 chữ/cụm ngắn) -> vẫn bị bỏ!
        assert not any(f"[E-{ev_low_pinned}]" in ln for ln in g_lines)

        # Ghim ev_far (pinned=1) -> không bị suy giảm, xếp ngang match_score nên với tie-break hoặc thắng ev_near!
        # Cụ thể cho match gần hơn chút hoặc đặt story_day mới hơn cho ev_far khi pinned=1 -> ev_far thắng ev_near
        conn.execute("UPDATE story_event SET pinned = 1 WHERE id = ?", (ev_far,))
        conn.commit()
        res_pinned = render_brief_candidates(conn, chapters[10], outline, get_effective_preset(conn, book_id))
        g_pinned = res_pinned["candidates"]["lines_by_path"]["g"]
        assert g_pinned.index(next(ln for ln in g_pinned if f"[E-{ev_far}]" in ln)) < g_pinned.index(
            next(ln for ln in g_pinned if f"[E-{ev_near}]" in ln)
        )

        # Đặt recall_chapter_decay = 0.0 và bỏ pinned -> hai sự kiện không còn chênh lệch do khoảng cách chương
        conn.execute("UPDATE story_event SET pinned = 0 WHERE id = ?", (ev_far,))
        conn.commit()
        update_preset(conn, book_id, {"recall_chapter_decay": 0.0})
        res_no_decay = render_brief_candidates(conn, chapters[10], outline, get_effective_preset(conn, book_id))
        it_far = res_no_decay["candidates"]["items_by_id"][f"E-{ev_far}"]
        it_near = res_no_decay["candidates"]["items_by_id"][f"E-{ev_near}"]
        assert it_far["score"] == pytest.approx(it_near["score"])
    finally:
        conn.close()


def test_08_measure_cli_temp_copy_and_empty_intermediate_chapters(tmp_path: Path) -> None:
    """5.9 & 5.10: Lệnh đo chạy trên bản sao tạm không đổi SHA-256 gốc; chương giữa trống không đánh lừa đường c/brief/draft."""
    env = _seed_multichapter_book(tmp_path, "measure_empty.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = int(env["lan"]["id"])
        minh_id = int(env["minh"]["id"])
        ch1_id = int(env["ch1"]["id"])
        ch2_id = int(env["ch2"]["id"])
        v1_id = int(env["v1"]["id"])
        v2_id = int(env["v2"]["id"])

        # ch1 có chữ (ev_c1), ch2 có chữ (ev_c2), ch3 TRỐNG HOÀN TOÀN, viết ch4 với recent_chapters=1
        ch4 = create_chapter(conn, book_id, "Chương 4", number=4)
        ev_c1 = _insert_scene_and_event(
            conn, book_id=book_id, chapter_id=ch1_id, chapter_version_id=v1_id,
            story_day=1, content="Sự kiện ở chương 1.", character_ids=[lan_id],
        )
        ev_c2 = _insert_scene_and_event(
            conn, book_id=book_id, chapter_id=ch2_id, chapter_version_id=v2_id,
            story_day=3, content="Sự kiện ở chương 2.", character_ids=[lan_id],
        )
        outline = _make_sample_outline(f"C-{lan_id}", f"C-{minh_id}")
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (int(ch4["id"]), json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()

        update_preset(conn, book_id, {"candidate_caps": {"recent_chapters": 1}})
        preset = get_effective_preset(conn, book_id)

        # Đường c thu thập cho ch4 vẫn thấy ch2 (ch3 rỗng bị bỏ qua), không lấy ch1
        cand = gather_candidates(conn, int(ch4["id"]), outline, preset)
        assert f"[E-{ev_c2}]" in cand["text"]
        assert f"[E-{ev_c1}]" not in cand["text"]

        # Cả brief lẫn draft dùng ch2 làm CHƯƠNG TRƯỚC thay vì ch3 rỗng
        brief_pkt = build_brief_packet(conn, int(ch4["id"]), preset)
        prev_brief_blk = next(b for b in brief_pkt.blocks if b.group == "previous_chapter")
        assert "Minh đặt chiếc đồng hồ cũ lên bàn gỗ" in prev_brief_blk.content

        draft_pkt = build_draft_packet(conn, int(ch4["id"]), outline, preset)
        prev_draft_blk = next(b for b in draft_pkt.blocks if b.group == "previous_chapter")
        assert "Minh đặt chiếc đồng hồ cũ lên bàn gỗ" in prev_draft_blk.content
    finally:
        conn.close()

    # Đo bằng measure_context_packet trên db_path và kiểm SHA-256 file nguồn không đổi
    db_path: Path = env["db_path"]
    sha_before = hashlib.sha256(db_path.read_bytes()).hexdigest()
    report = measure_context_packet(db_path, chapter_number=4)
    sha_after = hashlib.sha256(db_path.read_bytes()).hexdigest()
    assert sha_before == sha_after
    assert report["chapter_number"] == 4
    assert "outline" in report["roles"]
    assert "brief" in report["roles"]
    assert "draft" in report["roles"]
    assert "plan_unit" in report["roles"] or "consolidate" in report["roles"]


def test_09_preset_validation_recall_keys(tmp_path: Path) -> None:
    """Kiểm tra ngưỡng hợp lệ và từ chối kiểu sai cho recall_min_match_score và recall_chapter_decay."""
    assert DEFAULT_PRESET["recall_min_match_score"] == pytest.approx(0.20)
    assert DEFAULT_PRESET["recall_chapter_decay"] == pytest.approx(0.02)

    conn = open_database(tmp_path / "preset_val.db")
    try:
        book_id = int(create_book(conn, "Sách preset")["id"])
        ok = update_preset(
            conn,
            book_id,
            {"recall_min_match_score": 0.0, "recall_chapter_decay": 1.0},
        )["effective_preset"]
        assert ok["recall_min_match_score"] == 0.0
        assert ok["recall_chapter_decay"] == 1.0

        for key in ("recall_min_match_score", "recall_chapter_decay"):
            for bad_val in (True, False, -0.01, 1.01, "0.2"):
                with pytest.raises(ValueError):
                    update_preset(conn, book_id, {key: bad_val})
    finally:
        conn.close()



def test_10_path_k_by_person_and_prev_chapter_not_reprinted(tmp_path: Path) -> None:
    """Sửa lần 1 (1, 7a): đường k in theo người, sự kiện chưa in in trọn 1 lần, sự kiện chương trước không in trọn."""
    env = _seed_multichapter_book(tmp_path, "path_k_prev.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = int(env["lan"]["id"])
        minh_id = int(env["minh"]["id"])
        ch1_id = int(env["ch1"]["id"])
        ch2_id = int(env["ch2"]["id"])
        ch3_id = int(env["ch3"]["id"])
        v1_id = int(env["v1"]["id"])
        v2_id = int(env["v2"]["id"])

        hoa = create_character(conn, book_id, {"name": "Hoa", "tier": "support", "core_json": {"identity": "Thợ may."}})
        bao = create_character(conn, book_id, {"name": "Bảo", "tier": "support", "core_json": {"identity": "Thợ mộc."}})
        hoa_id = int(hoa["id"])
        bao_id = int(bao["id"])

        # ch1 (day 4, ngoài recent_chapters=1, chỉ 1 người có mặt ở ch3 là Hoa + Bảo không có mặt nên không vào đường d)
        # -> vắng Lan và Minh -> phải in trọn 1 lần ngay trên các dòng theo người
        ev_unprinted = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=v1_id,
            story_day=4,
            content="Bảo và Hoa bàn chuyện đóng cửa kho sớm hơn lệ thường.",
            character_ids=[hoa_id, bao_id],
        )
        # ch2 (day 4 = CHƯƠNG TRƯỚC của ch3) có sự kiện vắng Minh và Hoa -> không in trọn ở đường k khi có CHƯƠNG TRƯỚC
        ev_prev_chap = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch2_id,
            chapter_version_id=v2_id,
            story_day=4,
            content="Lan cất chiếc chìa đồng vào ngăn tủ gỗ bên cửa sổ.",
            character_ids=[lan_id],
        )

        outline = {
            "chapter_goal": "Kiểm tra đường k.",
            "time_plan": {"gap_days": 0, "certainty": "exact", "note": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "morning",
                    "location": "Phòng sách",
                    "pov": f"C-{lan_id}",
                    "present": [f"C-{lan_id}", f"C-{minh_id}", f"C-{hoa_id}"],
                    "purpose": "Trao đổi.",
                    "beats": [make_beat("Gặp mặt.", actors=[f"C-{lan_id}", f"C-{minh_id}", f"C-{hoa_id}"])],
                }
            ],
            "ends_on": {"kind": "lửng", "text": "Dừng lại."},
            "recall_queries": [],
            "proposals": {"new_characters": [], "new_threads": [], "new_debts": [], "new_facts": [], "closes_act": False},
        }
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (ch3_id, json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()

        update_preset(conn, book_id, {"candidate_caps": {"recent_chapters": 1}})
        preset = get_effective_preset(conn, book_id)

        pkt = build_brief_packet(conn, ch3_id, preset)
        mem_blk = next(b for b in pkt.blocks if b.group == "memory_candidates")
        assert "### Việc gần đây có người vắng mặt" in mem_blk.content
        sec_k = mem_blk.content.split("### Việc gần đây có người vắng mặt\n", 1)[1].split("\n### ", 1)[0]

        # Sự kiện chưa in ở đâu (ev_unprinted) in trọn đúng 1 lần ngay trên các dòng theo người
        assert sec_k.count("Bảo và Hoa bàn chuyện đóng cửa kho sớm hơn lệ thường.") == 1
        assert sec_k.index("Bảo và Hoa bàn chuyện đóng cửa kho sớm hơn lệ thường.") < sec_k.index("- Lan vắng:")

        # Sự kiện thuộc CHƯƠNG TRƯỚC (ev_prev_chap) KHÔNG in trọn ở đường k, chỉ ghi mã kèm "(chương trước)"
        assert "Lan cất chiếc chìa đồng vào ngăn tủ gỗ bên cửa sổ." not in sec_k
        assert f"- Lan vắng: E-{ev_unprinted}" in sec_k
        assert f"- Minh vắng: E-{ev_prev_chap} (chương trước), E-{ev_unprinted}" in sec_k
        assert f"- Hoa vắng: E-{ev_prev_chap} (chương trước)" in sec_k

        # used_ids vẫn giữ mã sạch E-<id>
        cand_res = render_brief_candidates(
            conn,
            ch3_id,
            outline,
            preset,
            prev_active_chapter_number=2,
        )
        assert f"E-{ev_prev_chap}" in cand_res["candidates"]["used_ids"]
        assert f"E-{ev_unprinted}" in cand_res["candidates"]["used_ids"]

        # Ca đối chứng: khi không có CHƯƠNG TRƯỚC (prev_active_chapter_number=None) thì không gắn nhãn "(chương trước)"
        cand_no_prev = render_brief_candidates(
            conn,
            ch3_id,
            outline,
            preset,
            prev_active_chapter_number=None,
        )
        sec_k_no_prev = cand_no_prev["text"].split("### Việc gần đây có người vắng mặt\n", 1)[1].split("\n### ", 1)[0]
        assert "(chương trước)" not in sec_k_no_prev
        assert f"- Hoa vắng: E-{ev_prev_chap}" in sec_k_no_prev
    finally:
        conn.close()


def test_11_path_g_length_independent_score_and_common_location_filter(tmp_path: Path) -> None:
    """Sửa lần 1 (2, 7b): độ khớp không bị kéo xuống vì câu hỏi dài; lọc nơi chốn phổ biến; câu hỏi rỗng in 'không tìm thấy'."""
    conn = open_database(tmp_path / "path_g_len.db")
    try:
        book_id = int(create_book(conn, "Sách bịa thử đường g")["id"])
        hoa = create_character(conn, book_id, {"name": "Hòa", "tier": "main"})
        binh = create_character(conn, book_id, {"name": "Bình", "tier": "support"})
        hoa_id = int(hoa["id"])
        binh_id = int(binh["id"])

        chapters: dict[int, int] = {}
        versions: dict[int, int] = {}
        for num in range(1, 8):
            ch = create_chapter(conn, book_id, f"Chương {num}", number=num)
            chapters[num] = int(ch["id"])
            update_chapter_story_days(conn, chapters[num], num, num)
            if num < 7:
                v = save_chapter_content(conn, chapters[num], f"Văn bản giả lập chương {num}.")
                versions[num] = int(v["id"])
                conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (versions[num], chapters[num]))
        conn.commit()

        # 5 sự kiện nền & cảnh ở cùng nơi chốn "Sân gạch" để nơi chốn này lặp phổ biến khắp sách (>25% cảnh & mục)
        common_events: list[int] = []
        for idx, ch_num in enumerate((1, 2, 3, 4, 5), start=1):
            eid = _insert_scene_and_event(
                conn,
                book_id=book_id,
                chapter_id=chapters[ch_num],
                chapter_version_id=versions[ch_num],
                story_day=ch_num,
                location="Sân gạch",
                content=f"Buổi trưa tại sân gạch có đoàn khách dừng chân lần {idx}.",
                character_ids=[],
            )
            common_events.append(eid)

        # Mục trúng chủ đề 1 đồ vật trong câu hỏi dài ~20 từ (trúng >= 2 cụm nội dung có nghĩa)
        ev_topic = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=chapters[1],
            chapter_version_id=versions[1],
            story_day=1,
            location="Kho cũ",
            content="Hòa nhặt chiếc trâm ngọc bích rơi bên bậc gỗ.",
            character_ids=[],
        )
        # Mục chỉ trúng 1 cụm rời ("màu lục") + tên người có mặt -> phải bị bỏ
        ev_single_frag = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=chapters[2],
            chapter_version_id=versions[2],
            story_day=2,
            location="Kho cũ",
            content="Hòa mặc chiếc áo màu lục đi qua hành lang.",
            character_ids=[],
        )
        # Mục phục vụ câu hỏi ngắn 4-5 từ
        ev_short_q = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=chapters[3],
            chapter_version_id=versions[3],
            story_day=3,
            location="Thư phòng",
            content="Bình giấu bức thư niêm sáp dưới chồng sách.",
            character_ids=[],
        )

        long_query = (
            "Lần Hòa tìm thấy chiếc trâm ngọc bích màu lục và bức thư niêm sáp đỏ "
            "giấu sau bức bình phong ở sân gạch"
        )
        short_query = "bức thư niêm sáp"
        empty_query = "chiếc đèn lồng giấy dó treo cổng chùa cổ"

        outline = _make_sample_outline(
            f"C-{hoa_id}",
            f"C-{binh_id}",
            recall_queries=[long_query, short_query, empty_query],
        )
        update_preset(conn, book_id, {"candidate_caps": {"recent_chapters": 1}})
        preset = get_effective_preset(conn, book_id)

        res = render_brief_candidates(conn, chapters[7], outline, preset, prev_active_chapter_number=6)
        g_lines = res["candidates"]["lines_by_path"]["g"]
        g_text = "\n".join(g_lines)

        # Câu hỏi dài ~20 từ: giữ mục trúng 2+ cụm của đồ vật, bỏ mục chỉ có nơi chốn phổ biến và bỏ mục 1 cụm rời
        assert f"[E-{ev_topic}]" in g_text
        assert f"[E-{ev_single_frag}]" not in g_text
        for ceid in common_events:
            assert f"[E-{ceid}]" not in g_text

        # Câu hỏi ngắn 4-5 từ vẫn cho kết quả giữ mục đúng như trước
        assert f"[E-{ev_short_q}]" in g_text

        # Câu hỏi không còn mục nào phải in dòng câu hỏi kèm "không tìm thấy"
        assert f"Câu hỏi: {empty_query} — không tìm thấy" in res["text"]
    finally:
        conn.close()


def test_12_trim_policy_single_source_monkeypatch_all_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sửa lần 1 (3): mọi khóa trim_policy là nguồn duy nhất; đổi giá trị bằng monkeypatch làm đổi hành vi."""
    assert ROLE_PACKET_SPECS["card_suggest"]["trim_policy"]["excerpt_max_chars"] == 6000
    for role_name, spec in ROLE_PACKET_SPECS.items():
        assert "builder_groups" not in spec, f"{role_name} vẫn còn builder_groups"

    conn = open_database(tmp_path / "trim_policy.db")
    try:
        book_id = int(create_book(conn, "Sách test trim policy")["id"])
        lan = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {
                    "identity": "Thủ thư chính. " + ("I" * 120),
                    "appearance": "Tóc dài ngang vai. " + ("A" * 350),
                    "backstory": "Chuyện cũ Lan. " + ("B" * 700),
                },
            },
        )
        minh = create_character(
            conn,
            book_id,
            {
                "name": "Minh",
                "tier": "support",
                "core_json": {
                    "identity": "Thợ sửa đồng hồ. " + ("J" * 120),
                    "appearance": "Kính gọng tròn. " + ("C" * 350),
                    "backstory": "Chuyện cũ Minh. " + ("D" * 700),
                },
            },
        )
        lan_id = int(lan["id"])
        minh_id = int(minh["id"])

        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
                "pov_character_id": lan_id,
            },
        )
        create_lore_entry(conn, book_id, {"title": "Mục công khai", "content": "L" * 180, "always_include": True, "author_only": False})
        create_lore_entry(conn, book_id, {"title": "Mục thường", "content": "M" * 180, "always_include": False, "author_only": False})

        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc Một", "purpose": "P" * 150})
        act1 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi Một", "purpose": "Q" * 150})
        conn.execute("UPDATE plot_unit SET status = 'active', summary_so_far = ? WHERE id = ?", ("Arc tóm tắt " * 10, arc["id"]))
        conn.execute("UPDATE plot_unit SET status = 'active' WHERE id = ?", (act1["id"],))
        conn.commit()

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        for ch_obj, num in ((ch1, 1), (ch2, 2), (ch3, 3)):
            conn.execute("UPDATE chapter SET plot_unit_id = ? WHERE id = ?", (act1["id"], int(ch_obj["id"])))
            update_chapter_story_days(conn, int(ch_obj["id"]), num, num)
        v1 = save_chapter_content(conn, int(ch1["id"]), "Lan mở cửa tiệm.")
        v2 = save_chapter_content(conn, int(ch2["id"]), "Minh đặt hộp gỗ.")
        conn.execute(
            "UPDATE chapter SET summary = ?, one_line = ?, summarized_chapter_version_id = ? WHERE id = ?",
            ("Tóm tắt ch1 " * 15, "Một dòng ch1 " * 6, int(v1["id"]), int(ch1["id"])),
        )
        conn.execute(
            "UPDATE chapter SET summary = ?, one_line = ?, summarized_chapter_version_id = ? WHERE id = ?",
            ("Tóm tắt ch2 " * 15, "Một dòng ch2 " * 6, int(v2["id"]), int(ch2["id"])),
        )
        conn.execute("UPDATE character SET last_seen_chapter_number = 2 WHERE id IN (?, ?)", (lan_id, minh_id))
        conn.commit()

        _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(v1["id"]),
            story_day=1,
            location="Phòng sách",
            content="Minh và Lan nói chuyện bên bàn gỗ cũ " + ("E" * 500),
            character_ids=[lan_id, minh_id],
            importance=3,
        )
        _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(v1["id"]),
            story_day=1,
            location="Phòng sách",
            content="Lan đặt chiếc chìa khóa lên giá sách " + ("F" * 500),
            character_ids=[lan_id],
            importance=3,
        )
        _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=int(ch2["id"]),
            chapter_version_id=int(v2["id"]),
            story_day=2,
            location="Hiên sau",
            content="Lan và Minh lau mặt kính đồng hồ ngoài hiên " + ("G" * 500),
            character_ids=[lan_id, minh_id],
            importance=3,
        )
        create_state_row(conn, book_id, {"subject_character_id": minh_id, "attr_key": "mood", "value": "Trầm ngâm", "from_chapter_number": 2})
        create_story_fact(conn, book_id, {"label": "Sự thật 1", "content": "X" * 120})
        create_story_fact(conn, book_id, {"label": "Sự thật 2", "content": "Y" * 120})
        create_plot_thread(conn, book_id, {"title": "Tuyến 1", "content": "T" * 120, "level": "main"})
        create_foreshadow(conn, book_id, {"label": "Nợ 1", "content": "N" * 120, "weight": "major"})

        outline = _make_sample_outline(f"C-{lan_id}", f"C-{minh_id}", recall_queries=["mặt kính đồng hồ"])
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (int(ch3["id"]), json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()

        # 1) brief: candidate_drop_order, card_trim_order, card_trim_tiers
        update_preset(conn, book_id, {"candidate_caps": {"recent_chapters": 1, "total_chars": 1000}, "brief_card_chars": 1000})
        preset = get_effective_preset(conn, book_id)
        monkeypatch.setitem(ROLE_PACKET_SPECS["brief"]["trim_policy"], "candidate_drop_order", ["d", "f", "g"])
        cand_d_first = render_brief_candidates(conn, int(ch3["id"]), outline, preset)
        assert cand_d_first["dropped_items"]
        assert cand_d_first["dropped_items"][0]["path"] == "d"

        monkeypatch.setitem(ROLE_PACKET_SPECS["brief"]["trim_policy"], "card_trim_order", ["appearance", "backstory"])
        monkeypatch.setitem(ROLE_PACKET_SPECS["brief"]["trim_policy"], "card_trim_tiers", ["main", "support"])
        from app.pipeline.brief import _render_block4_with_trimming
        from app.world import load_character_card_schema
        schema = load_character_card_schema()
        send_modes = {str(f["key"]): str(f.get("send_mode") or "always") for f in schema["fields"]}
        sample_entries = [
            {
                "tier": "main",
                "header": "- [C-1] Lan",
                "core_items": [("appearance", "Ngoại hình: " + ("A" * 150)), ("backstory", "Chuyện cũ: " + ("B" * 150))],
                "tail_lines": [],
                "appearance_status": "đã tả gần đây",
            },
            {
                "tier": "support",
                "header": "- [C-2] Minh",
                "core_items": [("appearance", "Ngoại hình: " + ("C" * 150)), ("backstory", "Chuyện cũ: " + ("D" * 150))],
                "tail_lines": [],
                "appearance_status": "lần đầu xuất hiện",
            },
        ]
        trimmed_b4 = _render_block4_with_trimming(sample_entries, send_modes, 550)
        assert ("A" * 150) not in trimmed_b4 and ("B" * 150) in trimmed_b4

        # 2) draft: trim_order & lore_filter
        update_preset(conn, book_id, {"context_budget_chars": {"draft": 1000}})
        preset_draft = get_effective_preset(conn, book_id)
        monkeypatch.setitem(ROLE_PACKET_SPECS["draft"]["trim_policy"], "trim_order", [])
        pkt_draft_no_trim = build_draft_packet(conn, int(ch3["id"]), outline, preset_draft)
        assert "Mục công khai" in pkt_draft_no_trim.text
        monkeypatch.setitem(ROLE_PACKET_SPECS["draft"]["trim_policy"], "lore_filter", "all")
        pkt_draft_all_lore = build_draft_packet(conn, int(ch3["id"]), outline, preset_draft)
        assert "Mục thường" in pkt_draft_all_lore.text

        # 3) update_state: card_trim_order & card_trim_tiers
        update_preset(conn, book_id, {"brief_card_chars": 50000})
        full_cards_len = len(
            next(
                b
                for b in build_update_state_packet(conn, int(ch2["id"]), get_effective_preset(conn, book_id)).blocks
                if b.group == "present_character_cards"
            ).content
        )
        small_card_cap = max(1000, full_cards_len - 200)
        update_preset(conn, book_id, {"brief_card_chars": small_card_cap})
        preset_us = get_effective_preset(conn, book_id)
        monkeypatch.setitem(ROLE_PACKET_SPECS["update_state"]["trim_policy"], "card_trim_order", [])
        pkt_us_keep = build_update_state_packet(conn, int(ch2["id"]), preset_us)
        assert ("B" * 700) in pkt_us_keep.text and ("D" * 700) in pkt_us_keep.text
        monkeypatch.setitem(ROLE_PACKET_SPECS["update_state"]["trim_policy"], "card_trim_order", ["backstory"])
        monkeypatch.setitem(ROLE_PACKET_SPECS["update_state"]["trim_policy"], "card_trim_tiers", ["main", "support"])
        pkt_us_main_cut = build_update_state_packet(conn, int(ch2["id"]), preset_us)
        assert ("B" * 700) not in pkt_us_main_cut.text and ("D" * 700) in pkt_us_main_cut.text

        # 4) card_suggest: excerpt_limit & excerpt_max_chars
        monkeypatch.setitem(ROLE_PACKET_SPECS["card_suggest"]["trim_policy"], "excerpt_limit", 1)
        pkt_cs_lim1 = build_card_suggest_packet(conn, lan_id, preset=preset)
        ex_blk1 = next(b for b in pkt_cs_lim1.blocks if b.group == "character_memory_excerpts")
        assert len([ln for ln in ex_blk1.content.splitlines() if ln.startswith("- ")]) == 1
        monkeypatch.setitem(ROLE_PACKET_SPECS["card_suggest"]["trim_policy"], "excerpt_max_chars", 40)
        pkt_cs_max40 = build_card_suggest_packet(conn, lan_id, preset=preset)
        ex_blk40 = next(b for b in pkt_cs_max40.blocks if b.group == "character_memory_excerpts")
        assert ex_blk40.content.splitlines()[1].endswith("…") and len(ex_blk40.content.splitlines()[1]) <= 40

        # 5) plan_unit: all 9 trim_policy keys
        pu_pol = ROLE_PACKET_SPECS["plan_unit"]["trim_policy"]
        monkeypatch.setitem(pu_pol, "density_and_setting_max_chars", 40)
        monkeypatch.setitem(pu_pol, "summary_and_arc_max_chars", 80)
        monkeypatch.setitem(pu_pol, "summary_drop_order", ["arc", "act", "chapter"])
        monkeypatch.setitem(pu_pol, "threads_and_debts_max_chars", 40)
        monkeypatch.setitem(pu_pol, "story_facts_max_chars", 40)
        monkeypatch.setitem(pu_pol, "main_characters_max_chars", 40)
        monkeypatch.setitem(pu_pol, "character_list_max_chars", 80)
        monkeypatch.setitem(pu_pol, "character_list_drop_tiers", ["main", "support", "extra"])
        monkeypatch.setitem(pu_pol, "author_plan_max_chars", 80)
        pkt_pu = build_plan_unit_packet(conn, int(act1["id"]), preset)
        pu_by_g = {b.group: b for b in pkt_pu.blocks}
        assert pu_by_g["setting_clauses"].status == "trimmed"
        assert len(pu_by_g["story_summary"].content) + 2 + len(pu_by_g["arc_so_far"].content) <= 80
        assert "story_facts" not in pu_by_g
        assert "(chưa có)" in pu_by_g["open_threads_and_debts"].content
        assert "(chưa có)" in pu_by_g["main_characters"].content
        assert "Lan" not in pu_by_g["character_list"].content
        assert pu_by_g["author_arc_plan"].content.endswith("…")

        # 6) consolidate: all 7 trim_policy keys
        close_plot_unit(conn, int(act1["id"]))
        con_pol = ROLE_PACKET_SPECS["consolidate"]["trim_policy"]
        monkeypatch.setitem(con_pol, "act_plan_and_threads_max_chars", 40)
        monkeypatch.setitem(con_pol, "act_main_characters_max_chars", 40)
        monkeypatch.setitem(con_pol, "act_support_characters_max_chars", 40)
        monkeypatch.setitem(con_pol, "act_promoted_characters_max_chars", 40)
        monkeypatch.setitem(con_pol, "act_major_events_max_chars", 40)
        monkeypatch.setitem(con_pol, "act_chapter_summaries_max_chars", 80)
        pkt_con_act = build_consolidate_packet(conn, int(act1["id"]), preset)
        con_by_g = {b.group: b for b in pkt_con_act.blocks}
        assert "(chưa có)" in con_by_g["act_open_threads_and_debts"].content
        assert "(chưa có)" in con_by_g["act_main_characters"].content
        assert "(chưa có)" in con_by_g["act_changed_support_characters"].content
        assert "(chưa có)" in con_by_g["act_major_events"].content
        assert "Tóm tắt ch1" not in con_by_g["act_chapter_summaries"].content

        t_con12, _ = _make_queued_sse_transport(
            [{"content": json.dumps({"act_summary": "Tổng kết hồi.", "arc_so_far": "Arc.", "character_now": [], "ledger_mismatch": []})}]
        )
        consolidate_plot_unit(conn, int(act1["id"]), config=_TEST_AI_CONFIG, transport=t_con12)
        close_plot_unit(conn, int(arc["id"]))
        monkeypatch.setitem(con_pol, "arc_threads_and_debts_max_chars", 40)
        pkt_con_arc = build_consolidate_packet(conn, int(arc["id"]), preset)
        con_arc_g = {b.group: b for b in pkt_con_arc.blocks}
        assert "(chưa có)" in con_arc_g["open_threads_and_major_debts"].content
    finally:
        conn.close()


def test_13_path_a_mismatch_keeps_lines_and_logs_without_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sửa lần 1 (4): hàng đường a thiếu trong Tình trạng hiện tại thì giữ dòng đường a và ghi nhật ký, không ném lỗi."""
    env = _seed_multichapter_book(tmp_path, "path_a_mismatch.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = int(env["lan"]["id"])
        minh_id = int(env["minh"]["id"])
        ch3_id = int(env["ch3"]["id"])

        sr = create_state_row(
            conn,
            book_id,
            {"subject_character_id": lan_id, "attr_key": "mood", "value": "Lo lắng", "valid_from_day": 1},
        )
        outline = _make_sample_outline(f"C-{lan_id}", f"C-{minh_id}")
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (ch3_id, json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()
        preset = get_effective_preset(conn, book_id)

        # Tạo ca lệch: hồ sơ nhân vật mất dòng Tình trạng hiện tại của Lan
        import app.pipeline.brief as brief_mod

        orig_build_entry = brief_mod._build_char_card_entry

        def _entry_without_tail(*args: Any, **kwargs: Any) -> dict[str, Any]:
            res = orig_build_entry(*args, **kwargs)
            if kwargs.get("char_row", {}).get("id") == lan_id or (args and args[0].get("id") == lan_id):
                res = {**res, "tail_lines": [ln for ln in res["tail_lines"] if f"S-{sr['id']}" not in ln]}
            return res

        monkeypatch.setattr(brief_mod, "_build_char_card_entry", _entry_without_tail)

        pkt = build_brief_packet(conn, ch3_id, preset)
        mem_blk = next(b for b in pkt.blocks if b.group == "memory_candidates")
        assert "### Người có mặt: tình trạng và mục tiêu" in mem_blk.content
        assert f"[S-{sr['id']}]" in mem_blk.content
        assert "Lo lắng" in mem_blk.content

        mem_log = next(b for b in pkt.packet_log["blocks"] if b["group"] == "memory_candidates")
        assert mem_log["reason"] and f"S-{sr['id']}" in mem_log["reason"]
        stats = pkt.packet_log["brief_candidates_stats"]
        assert stats["paths_after"]["a"] == 1
        assert stats["path_a_kept_reasons"] and f"S-{sr['id']}" in stats["path_a_kept_reasons"][0]
    finally:
        conn.close()


def test_14_brief_cross_block_reference_checks_content_equality() -> None:
    """Sửa lần 1 (5): tham chiếu brief chỉ rút khi nội dung giống sau gộp khoảng trắng; khác nội dung giữ trọn hai dòng."""
    blocks = [
        ContextBlock("role_prompt", "book", "Vai bản giao", label="Lời dặn vai"),
        ContextBlock(
            "open_debts",
            "book",
            "## Nợ truyện\n- [E-12]   Sự   kiện   trùng   nội   dung\n- [E-13] Bản gốc thứ nhất\n- [D-5] Hậu quả của Lan: Nhãn A — Nội dung khớp",
            label="Nợ truyện",
        ),
        ContextBlock(
            "memory_candidates",
            "chapter",
            "### Đường d\n- [E-12] Sự kiện trùng nội dung\n- [E-13] Bản thứ hai khác hẳn nội dung",
            label="Ứng viên ký ức",
        ),
        ContextBlock(
            "forbidden_reveals",
            "chapter",
            "## Cấm lộ\n- [F-9] Bí mật khớp: Nội dung khớp — cảnh 1\n- [F-10] Bí mật khác: Nội dung không khớp — cảnh 1",
            label="Danh sách cấm lộ",
        ),
    ]
    out_blocks, ref_count = apply_cross_block_references(
        "brief", blocks, debt_fact_links={5: 9}
    )
    # Chỉ rút E-12 (trùng nội dung sau gộp khoảng trắng) và F-9 (trùng nội dung với D-5)
    assert ref_count == 2
    assert "- [E-12] (xem Nợ truyện)" in out_blocks[2].content
    assert "- [E-13] Bản thứ hai khác hẳn nội dung" in out_blocks[2].content
    assert "- [E-13] Bản gốc thứ nhất" in out_blocks[1].content
    assert "- [F-9] Bí mật khớp: (nội dung như D-5) — cảnh 1" in out_blocks[3].content
    assert "- [F-10] Bí mật khác: Nội dung không khớp — cảnh 1" in out_blocks[3].content


def test_15_builder_groups_verified_against_real_builders_and_stability_audit(tmp_path: Path) -> None:
    """Sửa lần 1 (6a, 6b): kiểm khớp hai chiều bảng khai với hàm dựng thật của 8 vai và kiểm mức ổn định book/chapter."""
    # 6a: kiểm bước validate bắt được cả thiếu nhóm đã khai lẫn thừa nhóm chưa khai
    with pytest.raises(ValueError, match="hàm dựng không tạo"):
        validate_role_packet_specs(builder_groups_by_role={"summarize": {"role_prompt", "chapter_text"}})
    with pytest.raises(ValueError, match="tạo nhóm chưa khai"):
        validate_role_packet_specs(
            builder_groups_by_role={
                "summarize": {
                    "role_prompt",
                    "existing_characters",
                    "previous_chapter_ending",
                    "chapter_text",
                    "author_direction",
                }
            }
        )

    # 6b: kiểm toàn bộ 11 khối đổi từ book -> chapter
    expected_chapter_blocks = {
        "summarize": {"existing_characters"},
        "update_state": {"arc_threads", "open_debts", "story_facts"},
        "card_suggest": {"lore_entries", "story_progress"},
        "plan_unit": {"open_threads_and_debts", "story_facts", "main_characters", "character_list"},
        "consolidate": {"open_threads_and_major_debts"},
    }
    for role_k, expected_ch_groups in expected_chapter_blocks.items():
        stab_map = {g["group"]: g["stability"] for g in ROLE_PACKET_SPECS[role_k]["groups"]}
        for g_k in expected_ch_groups:
            assert stab_map[g_k] == "chapter", f"{role_k}.{g_k} phải là chapter"

    # Dựng gói thật cho cả 8 vai (bao gồm cả nhánh tùy chọn) rồi đối chiếu tập nhóm sinh ra với ROLE_PACKET_SPECS
    env = _seed_multichapter_book(tmp_path, "builder_verify.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = int(env["lan"]["id"])
        minh_id = int(env["minh"]["id"])
        ch2_id = int(env["ch2"]["id"])
        ch3_id = int(env["ch3"]["id"])
        v2_id = int(env["v2"]["id"])

        _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch2_id,
            chapter_version_id=v2_id,
            story_day=3,
            content="Lan đặt cuốn sổ lên bàn.",
            character_ids=[lan_id],
            importance=3,
        )
        create_story_fact(conn, book_id, {"label": "Sự thật theo dõi", "content": "Chiếc khóa cũ đã hỏng."})
        create_character_pair(conn, book_id, {"first_character_id": lan_id, "second_character_id": minh_id, "shared_history": "Bạn cũ."})
        create_plot_thread(conn, book_id, {"title": "Tuyến chính", "content": "Tìm chìa khóa.", "level": "main"})
        create_foreshadow(conn, book_id, {"label": "Nợ chính", "content": "Chiếc chìa đồng.", "weight": "major"})

        # Chuẩn bị summarize + outline cho ch2 & ch3
        outline = _make_sample_outline(f"C-{lan_id}", f"C-{minh_id}")
        lore = create_lore_entry(conn, book_id, {"title": "Kho cũ", "content": "Khóa bằng chìa đồng."})
        outline["scenes"][0]["lore_ids"] = [f"L-{lore['id']}"]
        for cid_p in (ch2_id, ch3_id):
            conn.execute(
                "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, brief_text, approved_at, created_at) "
                "VALUES (?, ?, '{}', '## BẢN GIAO\nNội dung bản giao mẫu.', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
                (cid_p, json.dumps(outline, ensure_ascii=False)),
            )
        save_chapter_content(conn, ch3_id, "Hơn thế nữa, Lan bước vào phòng sách một cách chậm rãi và cầm chiếc đèn bàn.")
        conn.commit()
        update_preset(conn, book_id, {"style_note": "Viết câu ngắn, gọn và rõ ràng."})
        preset = get_effective_preset(conn, book_id)

        from app.pipeline.card_suggest import _build_card_suggest_packets
        from app.pipeline.draft import _build_draft_packet_with_brief

        actual_groups: dict[str, set[str]] = {r: set() for r in ROLE_PACKET_SPECS}

        pkt_b = build_brief_packet(conn, ch3_id, preset, direction="Định hướng thử.")
        actual_groups["brief"].update(b.group for b in pkt_b.blocks)

        pkt_d, _ = _build_draft_packet_with_brief(conn, ch3_id, outline, preset, partial_draft="Đoạn mở dở.", continue_prompt="Viết tiếp.")
        actual_groups["draft"].update(b.group for b in pkt_d.blocks)

        pkt_r = build_refine_packet(conn, ch3_id, preset, retry_reason="Thiếu chi tiết.", rng=None)
        actual_groups["refine"].update(b.group for b in pkt_r.blocks)

        pkt_s = build_summarize_packet(conn, ch2_id, preset)
        actual_groups["summarize"].update(b.group for b in pkt_s.blocks)

        pkt_u = build_update_state_packet(conn, ch2_id, preset)
        actual_groups["update_state"].update(b.group for b in pkt_u.blocks)

        units = list_plot_units(conn, book_id)
        arc = next(u for u in units if u["level"] == "arc")
        act = next(u for u in units if u["level"] == "act")
        conn.execute("UPDATE plot_unit SET summary_so_far = 'Arc tới nay.' WHERE id = ?", (arc["id"],))
        conn.execute("UPDATE chapter SET plot_unit_id = ?, summary = 'Tóm tắt ch2.' WHERE id = ?", (act["id"], ch2_id))
        conn.commit()

        # setup_blocks chỉ có khi gọi từ nơi thiết lập sách.
        pkt_cs = _build_card_suggest_packets(
            conn, lan_id, {"name": "Lan"}, "Ghi chú thêm", preset, ["## Tác giả viết\nÝ."]
        )[0]
        actual_groups["card_suggest"].update(b.group for b in pkt_cs.blocks)

        pkt_pu_arc = build_plan_unit_packet(conn, int(arc["id"]), preset)
        pkt_pu_act = build_plan_unit_packet(conn, int(act["id"]), preset)
        actual_groups["plan_unit"].update(b.group for b in pkt_pu_arc.blocks)
        actual_groups["plan_unit"].update(b.group for b in pkt_pu_act.blocks)

        # Thêm người vừa được nâng hạng để kiểm nhóm act_promoted_characters của consolidate
        promo = create_character(conn, book_id, {"name": "Khách", "tier": "support"})
        conn.execute("UPDATE character SET promoted_from_extra_at = '2026-12-01T00:00:00Z' WHERE id = ?", (int(promo["id"]),))
        conn.execute("UPDATE book SET summary_so_far = 'Truyện cũ.' WHERE id = ?", (book_id,))
        conn.commit()
        close_plot_unit(conn, int(act["id"]))
        pkt_con_act = build_consolidate_packet(conn, int(act["id"]), preset)
        actual_groups["consolidate"].update(b.group for b in pkt_con_act.blocks)
        t_con, _ = _make_queued_sse_transport(
            [{"content": json.dumps({"act_summary": "Tổng kết hồi.", "arc_so_far": "Arc.", "character_now": [], "ledger_mismatch": []})}]
        )
        consolidate_plot_unit(conn, int(act["id"]), config=_TEST_AI_CONFIG, transport=t_con)
        close_plot_unit(conn, int(arc["id"]))
        pkt_con_arc = build_consolidate_packet(conn, int(arc["id"]), preset)
        actual_groups["consolidate"].update(b.group for b in pkt_con_arc.blocks)

        for role_k, spec_k in ROLE_PACKET_SPECS.items():
            declared = {g["group"] for g in spec_k["groups"]}
            # overused_phrases và style_avoid_pairs của refine chỉ xuất hiện khi có dữ liệu tương ứng
            if role_k == "refine":
                assert declared - {"overused_phrases", "style_avoid_pairs"} <= actual_groups["refine"]
                assert actual_groups["refine"] <= declared
            else:
                assert actual_groups[role_k] == declared, f"Lệch nhóm ở vai {role_k}: {actual_groups[role_k] ^ declared}"
    finally:
        conn.close()
