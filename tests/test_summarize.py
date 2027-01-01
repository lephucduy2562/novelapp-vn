"""Bộ kiểm thử cho vai summarize, bảng scene, lọc phiên bản còn hiệu lực và nối biên niên."""

import copy
import json
from pathlib import Path
from typing import Any
import unicodedata

import httpx
import pytest

from app.context_pack import build_context_pack
from app.pipeline import (
    apply_summary,
    approve_outline,
    build_brief_prompt,
    build_draft_prompt,
    build_fallback_brief,
    build_summarize_prompt,
    build_update_state_prompt,
    check_summary,
    create_writing_run,
    get_chapter_plan,
    get_writing_run,
    get_writing_step,
    list_writing_steps,
    load_prompt_file,
    resume_writing_run,
    run_summarize,
)
from app.preset import get_effective_preset, update_preset
from app.storage import (
    create_book,
    create_chapter,
    list_chapters,
    open_database,
    purge_book,
    purge_chapter,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    create_character,
    create_lore_entry,
    create_plot_thread,
    create_story_event,
    list_characters,
    list_lore_entries,
    list_story_events,
    update_setting_profile,
)
from tests.beats_helpers import make_beat, make_beats_plan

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
            "models": ["model-chinh"],
        }
    ],
    "model": [
        {
            "name": "model-chinh",
            "provider": "mock",
            "id": "mock-model-id",
            "max_output_tokens": 4096,
        }
    ],
}

_SAMPLE_TEXT = (
    "Ngọc bước qua hiên gỗ cũ trong tiếng mưa rào buổi tối. "
    "Cô đặt chiếc hộp sơn mài lên bàn và mở tờ giấy gấp tư. "
    "Minh đứng bên cửa sổ khép hờ rồi nói khẽ rằng chuyến tàu đêm nay đã hoãn. "
    "Ngọc gật đầu cất lá thư vào tay áo trước khi bóng người xuất hiện ngoài ngõ."
)


def _make_chapter_summary_text(base: str = "Ngọc xem lại bức thư mật dưới ánh đèn dầu và bàn với Minh.") -> str:
    text = (base + " ") * 9
    return text.strip()[:480]


def _make_valid_summary(
    char_ref: str,
    other_ref: str | None = None,
    *,
    quote_one: str = "Ngọc bước qua hiên gỗ cũ trong tiếng mưa rào buổi tối.",
    quote_two: str = "Cô đặt chiếc hộp sơn mài lên bàn và mở tờ giấy gấp tư.",
    location: str = "Gian nhà giữa",
    hanging: str = "Bóng người đứng đợi ngoài ngõ dưới mưa.",
    one_line: str = "Ngọc đọc thư mật ở nhà giữa cùng Minh rồi cất vội.",
    time_of_day: str = "evening",
    anchor: str = "previous_scene",
    offset_days: int = 0,
    certainty: str = "exact",
) -> dict[str, Any]:
    present = [{"character": char_ref, "mode": "active"}]
    participants_two = [char_ref]
    if other_ref:
        present.append({"character": other_ref, "mode": "silent"})
        participants_two.append(other_ref)

    return {
        "scenes": [
            {
                "scene_index": 1,
                "location": location,
                "time_of_day": time_of_day,
                "time_expr": {
                    "text": "buổi tối",
                    "anchor": anchor,
                    "offset_days": offset_days,
                    "certainty": certainty,
                },
                "present": present,
                "summary": "Ngọc vào nhà đọc thư mật cùng Minh giữa trời mưa.",
            }
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Ngọc bước vào hiên gỗ trong cơn mưa tối.",
                "participants": [char_ref],
                "kind": "action",
                "quote": quote_one,
            },
            {
                "scene_index": 1,
                "content": "Ngọc mở chiếc hộp sơn mài và đọc tờ giấy gấp tư.",
                "participants": participants_two,
                "kind": "reveal",
                "quote": quote_two,
            },
        ],
        "chapter_summary": _make_chapter_summary_text(),
        "one_line": one_line,
        "new_names": [],
        "ends_at": {
            "location": location,
            "hanging": hanging,
        },
    }


def _make_sample_outline(
    char_ref: str,
    other_ref: str,
    thread_ref: str = "",
    *,
    gap_days: int = 0,
    two_scenes: bool = False,
) -> dict[str, Any]:
    scenes = [
        {
            "scene_index": 1,
            "day_offset": 0,
            "flashback_day": None,
            "time_of_day": "evening",
            "location": "Gian nhà giữa",
            "pov": char_ref,
            "present": [char_ref, other_ref],
            "purpose": "Đọc thư mật",
            "beats": [
                make_beat(
                    "Ngọc bước vào nhà đặt hộp lên bàn",
                    because="Tránh ướt mưa",
                    actors=[char_ref],
                    threads=[thread_ref] if thread_ref else [],
                ),
                make_beat(
                    "Minh báo tin chuyến tàu bị hoãn",
                    because="Sợ lỡ hẹn",
                    actors=[other_ref],
                ),
            ],
        },
        {
            "scene_index": 2,
            "day_offset": 1 if two_scenes else 0,
            "flashback_day": 2 if two_scenes else None,
            "time_of_day": "morning" if two_scenes else "night",
            "location": "Bến đò cũ",
            "pov": char_ref,
            "present": [char_ref],
            "purpose": "Nhớ lại buổi chia tay ngày trước" if two_scenes else "Cất thư giữ bí mật",
            "beats": [
                make_beat(
                    "Ngọc nhớ lại lời dặn ở bến đò",
                    because="Thấy nét chữ quen",
                    actors=[char_ref],
                ),
                make_beat(
                    "Gấp tờ thư vào túi áo",
                    because="Nghe tiếng chân ngoài ngõ",
                    actors=[char_ref],
                ),
            ],
        },
    ]
    return {
        "chapter_goal": "Ngọc nhận tin tàu hoãn và giấu bức thư.",
        "time_plan": {"gap_days": gap_days, "certainty": "exact", "note": "Buổi tối"},
        "scenes": scenes,
        "ends_on": {"kind": "lơ lửng", "text": "Bóng người ngoài ngõ dừng bước."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _make_queued_transport(
    replies: list[dict[str, Any]],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queue = list(replies)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise httpx.ConnectError("Hết câu trả lời trong hàng đợi MockTransport.", request=request)
        item = queue.pop(0)
        if body.get("stream"):
            chunk_json = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": item["content"]},
                            "finish_reason": item.get("finish_reason", "stop"),
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 80},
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
                "usage": {"prompt_tokens": 100, "completion_tokens": 80},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _seed_book(tmp_path: Path, name: str = "sum_test.db") -> dict[str, Any]:
    conn = open_database(tmp_path / name)
    book = create_book(conn, "Tiểu thuyết biên niên")
    ngoc = create_character(
        conn,
        book["id"],
        {"name": "Ngọc", "aliases": ["Bé Ngọc"], "tier": "main"},
    )
    minh = create_character(conn, book["id"], {"name": "Minh"})
    update_setting_profile(conn, book["id"], {"pov_character_id": ngoc["id"]})
    ch1 = create_chapter(conn, book["id"], "Đêm mưa")
    ch2 = create_chapter(conn, book["id"], "Sáng hôm sau")
    return {
        "conn": conn,
        "book_id": book["id"],
        "ngoc": ngoc,
        "minh": minh,
        "ch1": ch1,
        "ch2": ch2,
    }


def test_prompt_summarize_md_version_and_empty_chapter_errors(tmp_path: Path):
    """Kiểm lời dặn summarize.md bản 5 và lỗi khi thiếu chương hoặc chương chưa có nội dung."""
    prompt_body, ver = load_prompt_file("summarize.md")
    assert ver == 6
    assert '"scenes"' in prompt_body
    assert unicodedata.is_normalized("NFC", prompt_body)

    env = _seed_book(tmp_path, "empty_err.db")
    conn = env["conn"]
    try:
        preset = get_effective_preset(conn, env["book_id"])
        with pytest.raises(LookupError):
            build_summarize_prompt(conn, 99999, preset)
        with pytest.raises(ValueError, match="Chương chưa có nội dung để ghi biên niên."):
            build_summarize_prompt(conn, env["ch1"]["id"], preset)
    finally:
        conn.close()


def test_u1_summarize_prompt_order_pov_first_and_prev_chapter(tmp_path: Path):
    """U1: Đúng thứ tự khối, nhân vật POV đầu danh sách, ch1 đầu tiên, ch2 có ngày/nơi/việc dở của ch1."""
    env = _seed_book(tmp_path, "u1.db")
    conn = env["conn"]
    try:
        # Tạo thêm nhân vật có id nhỏ hơn POV để chắc POV vẫn đứng đầu
        an = create_character(conn, env["book_id"], {"name": "An"})
        # Ép id POV > id Minh trong ví dụ: Minh (id=2) làm POV
        update_setting_profile(conn, env["book_id"], {"pov_character_id": env["minh"]["id"]})
        update_preset(
            conn,
            env["book_id"],
            {
                "extra_role_prompts": {"summarize": "Dặn thêm biên niên."},
                "custom_notes": "Ghi chú chung.",
            },
        )
        preset = get_effective_preset(conn, env["book_id"])

        v1 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        save_chapter_content(conn, env["ch2"]["id"], "Minh rời nhà từ sớm.")

        p1 = build_summarize_prompt(conn, env["ch1"]["id"], preset)
        idx_base = p1.index("Bạn là người ghi biên niên")
        idx_extra = p1.index("Dặn thêm biên niên.")
        idx_notes = p1.index("Ghi chú chung.")
        idx_chars = p1.index("## Nhân vật đã có\n")
        idx_prev = p1.index("## Chương trước kết thúc\n")
        idx_chap = p1.index("## Chương 1: Đêm mưa\n")
        assert idx_base < idx_extra < idx_notes < idx_chars < idx_prev < idx_chap

        char_lines = p1[idx_chars:idx_prev].strip().splitlines()[1:]
        assert char_lines[0].startswith(f"- C-{env['minh']['id']} Minh")
        assert any(f"- C-{env['ngoc']['id']} Ngọc (tên gọi khác: Bé Ngọc)" == l for l in char_lines)
        assert any(f"- C-{an['id']} An" == l for l in char_lines)
        assert "- Đây là chương đầu tiên." in p1[idx_prev:idx_chap]

        # Áp biên niên cho ch1 để ch2 đọc được ngày, nơi, việc dở
        summary1 = _make_valid_summary(
            f"C-{env['ngoc']['id']}",
            f"C-{env['minh']['id']}",
            location="Quán trà đầu ngõ",
            hanging="Lá thư chưa kịp mở.",
            offset_days=3,
        )
        apply_summary(conn, env["ch1"]["id"], v1["id"], summary1)

        p2 = build_summarize_prompt(conn, env["ch2"]["id"], preset)
        assert "## Chương trước kết thúc\n- Ngày truyện: ngày 4\n- Nơi: Quán trà đầu ngõ\n- Việc đang dở: Lá thư chưa kịp mở." in p2
    finally:
        conn.close()


def test_u2_over_budget_keeps_full_chars_and_chapter_text(tmp_path: Path):
    """U2 (GD4-NV02e P1): Vượt trần vẫn giữ đủ mọi nhân vật đã có và trọn chương, ghi over_budget=True."""
    env = _seed_book(tmp_path, "u2.db")
    conn = env["conn"]
    try:
        # Thêm nhiều nhân vật phụ có nhiều tên gọi khác dài (mỗi tên <= 100 ký tự)
        for i in range(1, 8):
            create_character(
                conn,
                env["book_id"],
                {
                    "name": f"Nhân vật phụ {i}",
                    "aliases": [
                        f"Biệt danh nhân vật phụ rất dài để kiểm tra cắt ngân sách số {i}-{j}"
                        for j in range(1, 7)
                    ],
                },
            )
        save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        update_preset(conn, env["book_id"], {"context_budget_chars": {"summarize": 1500}})
        preset = get_effective_preset(conn, env["book_id"])

        prompt = build_summarize_prompt(conn, env["ch1"]["id"], preset)
        assert _SAMPLE_TEXT in prompt
        assert f"- C-{env['ngoc']['id']} Ngọc" in prompt
        assert f"- C-{env['minh']['id']} Minh" in prompt
        for i in range(1, 8):
            assert f"Nhân vật phụ {i}" in prompt
        assert len(prompt) > 1500

        summary = _make_valid_summary(f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}")
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(summary, ensure_ascii=False)}]
        )
        res = run_summarize(
            conn, env["ch1"]["id"], config=_TEST_AI_CONFIG, transport=transport
        )
        assert res["over_budget"] is True
        steps = [s for s in list_writing_steps(conn) if s["role"] == "summarize"]
        assert steps[0]["gate_results_json"][0]["over_budget"] is True
    finally:
        conn.close()


def test_u3_s1_or_bad_json_once_retries_and_succeeds(tmp_path: Path):
    """U3: JSON hỏng hoặc sai khuôn S1 lần 1, đúng lần 2 -> gọi 2 lần, result='retried', ghi sổ."""
    env = _seed_book(tmp_path, "u3.db")
    conn = env["conn"]
    try:
        save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        valid = _make_valid_summary(f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}")
        transport, recorded = _make_queued_transport(
            [
                {"content": "{không phải json"},
                {"content": json.dumps(valid, ensure_ascii=False)},
            ]
        )
        res = run_summarize(
            conn, env["ch1"]["id"], config=_TEST_AI_CONFIG, transport=transport
        )
        assert len(recorded) == 2
        assert res["scenes"] == 1
        assert res["events"] == 2
        steps = [s for s in list_writing_steps(conn) if s["role"] == "summarize"]
        assert steps[0]["gate_results_json"][0]["result"] == "retried"
    finally:
        conn.close()


def test_u4_s1_twice_raises_exact_error_and_no_db_mutation(tmp_path: Path):
    """U4: S1 cả hai lần -> báo đúng lỗi, sổ không đổi."""
    env = _seed_book(tmp_path, "u4.db")
    conn = env["conn"]
    try:
        save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        bad = _make_valid_summary(f"C-{env['ngoc']['id']}")
        del bad["ends_at"]
        transport, recorded = _make_queued_transport(
            [
                {"content": json.dumps(bad, ensure_ascii=False)},
                {"content": json.dumps(bad, ensure_ascii=False)},
            ]
        )
        with pytest.raises(
            ValueError,
            match=r"^AI chưa trả được biên niên đúng khuôn sau hai lần\. Bấm Chạy tiếp để thử lại\.$",
        ):
            run_summarize(
                conn, env["ch1"]["id"], config=_TEST_AI_CONFIG, transport=transport
            )
        assert len(recorded) == 2
        assert conn.execute("SELECT COUNT(*) FROM scene").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM story_event").fetchone()[0] == 0
    finally:
        conn.close()


def test_u5_check_summary_valid_clean_passes_zero_errors():
    """U5 dương: biên niên hợp lệ toàn phần cho 0 lỗi."""
    summary = _make_valid_summary("C-1", "C-2")
    assert check_summary(summary, _SAMPLE_TEXT, {"C-1", "C-2"}) == []


def test_u5_check_summary_s1_missing_keys_and_empty_scenes():
    """U5 (S1): thiếu trường gốc hoặc scenes rỗng trả mã S1."""
    errs = check_summary({"scenes": []}, _SAMPLE_TEXT, {"C-1"})
    codes = {e["code"] for e in errs}
    assert codes == {"S1"}
    assert any("'scenes' không được rỗng" in e["message"] for e in errs)


def test_u5_check_summary_s1_duplicate_scene_index_and_bad_anchor_mode_kind():
    """U5 (S1): trùng scene_index, anchor sai, mode sai, kind sai, event trỏ scene lạ."""
    s = _make_valid_summary("C-1", "C-2")
    s["scenes"].append(copy.deepcopy(s["scenes"][0]))
    s["scenes"][0]["time_expr"]["anchor"] = "tomorrow"
    s["scenes"][0]["present"][0]["mode"] = "whisper"
    s["events"][0]["kind"] = "fight"
    s["events"][0]["scene_index"] = 99
    errs = check_summary(s, _SAMPLE_TEXT, {"C-1", "C-2"})
    assert {e["code"] for e in errs} == {"S1"}
    assert len(errs) >= 5


def test_u5_check_summary_s2_quote_positive_and_negative():
    """U5 (S2): câu trích khớp -> sạch; câu trích bịa -> S2."""
    valid = _make_valid_summary("C-1", "C-2")
    assert check_summary(valid, _SAMPLE_TEXT, {"C-1", "C-2"}) == []

    bad = _make_valid_summary("C-1", "C-2", quote_one="Câu văn không hề tồn tại trong chương.")
    errs = check_summary(bad, _SAMPLE_TEXT, {"C-1", "C-2"})
    assert [e["code"] for e in errs] == ["S2"]


def test_u5_check_summary_s3_known_or_new_person_vs_unknown_or_place():
    """U5 (S3): người trong new_names kind=person hợp lệ; C-999 hay tên kiểu place -> S3."""
    good = _make_valid_summary("C-1", "Cô Hoa")
    good["new_names"] = [{"name": "Cô Hoa", "kind": "person", "note": "Hàng xóm"}]
    assert check_summary(good, _SAMPLE_TEXT, {"C-1"}) == []

    bad = _make_valid_summary("C-999", "Chợ Huyện")
    bad["new_names"] = [{"name": "Chợ Huyện", "kind": "place", "note": "Nơi chốn"}]
    errs = check_summary(bad, _SAMPLE_TEXT, {"C-1"})
    assert {e["code"] for e in errs} == {"S3"}
    assert len(errs) == 5
    msgs = "\n".join(e["message"] for e in errs)
    assert "C-999" in msgs and "Chợ Huyện" in msgs


def test_u5_check_summary_s4_lengths_and_event_count_boundaries():
    """U5 (S4): chapter_summary 399/601 ký tự, one_line 121, scene.summary 201, event.content 161, 1 hoặc 6 sự kiện."""
    bad = _make_valid_summary("C-1", "C-2")
    bad["events"] = bad["events"][:1]
    bad["events"][0]["content"] = "a" * 161
    bad["scenes"][0]["summary"] = "b" * 201
    bad["chapter_summary"] = "c" * 399
    bad["one_line"] = "d" * 121
    errs = check_summary(bad, _SAMPLE_TEXT, {"C-1", "C-2"})
    assert {e["code"] for e in errs} == {"S4"}
    assert len(errs) == 5

    # Dương tại biên đúng (content 160, scene summary 200, chapter_summary 400 và 600, one_line 120)
    edge = _make_valid_summary("C-1", "C-2")
    edge["events"][0]["content"] = "a" * 160
    edge["scenes"][0]["summary"] = "b" * 200
    edge["chapter_summary"] = "c" * 400
    edge["one_line"] = "d" * 120
    assert check_summary(edge, _SAMPLE_TEXT, {"C-1", "C-2"}) == []


def test_u5_check_summary_never_raises_on_weird_inputs():
    """U5: check_summary không ném ngoại lệ với đầu vào lạ."""
    for weird in (None, [], 123, "chuỗi", {"scenes": None, "events": None}):
        errs = check_summary(weird, None, None)
        assert isinstance(errs, list) and errs and errs[0]["code"] == "S1"


def test_u6_fabricated_quote_dropped_and_recorded_s2(tmp_path: Path):
    """U6: câu trích bịa bị bỏ khi áp sổ, dropped_events=1, S2 ghi trong gate_results_json."""
    env = _seed_book(tmp_path, "u6.db")
    conn = env["conn"]
    try:
        save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        summary = _make_valid_summary(
            f"C-{env['ngoc']['id']}",
            f"C-{env['minh']['id']}",
            quote_one="Câu trích bịa đặt hoàn toàn không có.",
        )
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(summary, ensure_ascii=False)}]
        )
        res = run_summarize(
            conn, env["ch1"]["id"], config=_TEST_AI_CONFIG, transport=transport
        )
        assert res["events"] == 1
        assert res["dropped_events"] == 1

        events = list_story_events(conn, env["book_id"])
        assert len(events) == 1
        assert events[0]["quote"] == "Cô đặt chiếc hộp sơn mài lên bàn và mở tờ giấy gấp tư."

        steps = [s for s in list_writing_steps(conn) if s["role"] == "summarize"]
        gate_errs = steps[0]["gate_results_json"][0]["errors"]
        assert any(e["code"] == "S2" for e in gate_errs)
    finally:
        conn.close()


def test_u7_quote_whitespace_newline_and_nfd_matches(tmp_path: Path):
    """U7: câu trích xuống dòng, dư dấu cách và NFD vẫn khớp với chương."""
    env = _seed_book(tmp_path, "u7.db")
    conn = env["conn"]
    try:
        text = "Ngọc   bước qua\nhiên gỗ cũ   trong tiếng mưa rào buổi tối. Cô mỉm cười."
        ver = save_chapter_content(conn, env["ch1"]["id"], text)
        nfd_quote = unicodedata.normalize(
            "NFD", "Ngọc bước qua   hiên gỗ cũ trong tiếng mưa rào buổi tối."
        )
        assert check_summary(
            _make_valid_summary(f"C-{env['ngoc']['id']}", quote_one=nfd_quote, quote_two="Cô mỉm cười."),
            text,
            {f"C-{env['ngoc']['id']}"},
        ) == []

        summary = _make_valid_summary(
            f"C-{env['ngoc']['id']}", quote_one=nfd_quote, quote_two="Cô mỉm cười."
        )
        res = apply_summary(conn, env["ch1"]["id"], ver["id"], summary)
        assert res["events"] == 2
        assert res["dropped_events"] == 0
        evs = list_story_events(conn, env["book_id"])
        assert all(unicodedata.is_normalized("NFC", ev["quote"]) for ev in evs)
    finally:
        conn.close()


def test_u8_approved_outline_story_day_and_flashback_excluded(tmp_path: Path):
    """U8: có dàn ý duyệt (gap_days=2, day_offset 0 và flashback_day) -> cảnh thường đúng ngày, hồi tưởng is_flashback=1."""
    env = _seed_book(tmp_path, "u8.db")
    conn = env["conn"]
    try:
        # Ch1 kết thúc ngày 5
        save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        update_chapter_story_days(conn, env["ch1"]["id"], 5, 5)
        v2 = save_chapter_content(conn, env["ch2"]["id"], _SAMPLE_TEXT)

        outline = _make_sample_outline(
            f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}", gap_days=2, two_scenes=True
        )
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-15T10:00:00+07:00', '2026-11-15T10:00:00+07:00')",
            (env["ch2"]["id"], json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()

        summary = _make_valid_summary(f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}")
        summary["scenes"].append(
            {
                "scene_index": 2,
                "location": "Bến đò cũ",
                "time_of_day": "morning",
                "time_expr": {
                    "text": "hai hôm trước",
                    "anchor": "previous_scene",
                    "offset_days": -5,
                    "certainty": "exact",
                },
                "present": [{"character": f"C-{env['ngoc']['id']}", "mode": "active"}],
                "summary": "Nhớ lại bến đò cũ.",
            }
        )
        apply_summary(conn, env["ch2"]["id"], v2["id"], summary)

        scene_rows = conn.execute(
            "SELECT scene_index, story_day, is_flashback, pov_character_id "
            "FROM scene WHERE chapter_id = ? ORDER BY scene_index ASC",
            (env["ch2"]["id"],),
        ).fetchall()
        assert len(scene_rows) == 2
        assert (scene_rows[0]["story_day"], scene_rows[0]["is_flashback"]) == (7, 0)
        assert scene_rows[0]["pov_character_id"] == env["ngoc"]["id"]
        assert (scene_rows[1]["story_day"], scene_rows[1]["is_flashback"]) == (2, 1)

        reloaded_ch2 = list_chapters(conn, env["book_id"])[1]
        assert (reloaded_ch2["story_day_start"], reloaded_ch2["story_day_end"]) == (7, 7)
    finally:
        conn.close()


def test_u9_manual_unknown_day_null_and_outline_has_no_hom_qua(tmp_path: Path):
    """U9: chương viết tay AI trả certainty='unknown' -> story_day NULL, gói outline sau không có 'hôm qua'."""
    env = _seed_book(tmp_path, "u9.db")
    conn = env["conn"]
    try:
        v1 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        summary = _make_valid_summary(
            f"C-{env['ngoc']['id']}", certainty="unknown", location="Rừng trúc", hanging="Đi tìm lối ra."
        )
        apply_summary(conn, env["ch1"]["id"], v1["id"], summary)

        sc_row = conn.execute(
            "SELECT story_day, day_certainty FROM scene WHERE chapter_id = ?",
            (env["ch1"]["id"],),
        ).fetchone()
        assert sc_row["story_day"] is None
        assert sc_row["day_certainty"] == "unknown"

        pack2 = build_context_pack(conn, env["ch2"]["id"], "outline")
        assert "hôm qua" not in pack2["text"].casefold()
        assert "- Chương trước chưa rõ ngày truyện." in pack2["text"]
        assert "- Nơi cuối chương trước: Rừng trúc" in pack2["text"]
        assert "- Việc đang dở: Đi tìm lối ra." in pack2["text"]
    finally:
        conn.close()


def test_u10_manual_previous_scene_offset_days_three(tmp_path: Path):
    """U10: chương viết tay, cảnh 2 neo previous_scene + offset_days 3 -> ngày = cảnh trước + 3."""
    env = _seed_book(tmp_path, "u10.db")
    conn = env["conn"]
    try:
        v1 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        summary = _make_valid_summary(f"C-{env['ngoc']['id']}", offset_days=0)
        summary["scenes"].append(
            {
                "scene_index": 2,
                "location": "Chợ huyện",
                "time_of_day": "morning",
                "time_expr": {
                    "text": "ba ngày sau",
                    "anchor": "previous_scene",
                    "offset_days": 3,
                    "certainty": "exact",
                },
                "present": [{"character": f"C-{env['ngoc']['id']}", "mode": "active"}],
                "summary": "Ba ngày sau lên chợ huyện.",
            }
        )
        apply_summary(conn, env["ch1"]["id"], v1["id"], summary)

        days = [
            (r["scene_index"], r["story_day"])
            for r in conn.execute(
                "SELECT scene_index, story_day FROM scene WHERE chapter_id = ? ORDER BY scene_index",
                (env["ch1"]["id"],),
            ).fetchall()
        ]
        assert days == [(1, 1), (2, 4)]
        ch1_after = list_chapters(conn, env["book_id"])[0]
        assert (ch1_after["story_day_start"], ch1_after["story_day_end"]) == (1, 4)
    finally:
        conn.close()


def test_u10b_manual_anchors_event_id_prev_chapter_and_approximate_propagation(tmp_path: Path):
    """Kiểm neo previous_chapter, E-<id> và lan truyền độ chắc approximate."""
    env = _seed_book(tmp_path, "u10b.db")
    conn = env["conn"]
    try:
        base_ev = create_story_event(
            conn,
            env["book_id"],
            {"story_day": 10, "day_certainty": "approximate", "content": "Hội chợ đầu thu"},
        )
        save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        update_chapter_story_days(conn, env["ch1"]["id"], 5, 5)
        v2 = save_chapter_content(conn, env["ch2"]["id"], _SAMPLE_TEXT)

        summary = _make_valid_summary(
            f"C-{env['ngoc']['id']}", anchor="previous_chapter", offset_days=2, certainty="exact"
        )
        summary["scenes"].append(
            {
                "scene_index": 2,
                "location": "Đền cổ",
                "time_of_day": "afternoon",
                "time_expr": {
                    "text": "hai hôm sau hội chợ",
                    "anchor": f"E-{base_ev['id']}",
                    "offset_days": 2,
                    "certainty": "exact",
                },
                "present": [{"character": f"C-{env['ngoc']['id']}", "mode": "active"}],
                "summary": "Ghé đền cổ.",
            }
        )
        apply_summary(conn, env["ch2"]["id"], v2["id"], summary)

        rows = conn.execute(
            "SELECT scene_index, story_day, day_certainty FROM scene WHERE chapter_id = ? ORDER BY scene_index",
            (env["ch2"]["id"],),
        ).fetchall()
        assert (rows[0]["story_day"], rows[0]["day_certainty"]) == (7, "exact")
        # E-<id> có approximate -> dù AI nói exact vẫn lan truyền approximate
        assert (rows[1]["story_day"], rows[1]["day_certainty"]) == (12, "approximate")
    finally:
        conn.close()


def test_u10c_time_of_day_vietnamese_and_unknown_to_null(tmp_path: Path):
    """time_of_day tiếng Việt ('buổi tối') chuẩn hóa thành 'evening'; chữ lạ -> NULL."""
    env = _seed_book(tmp_path, "u10c.db")
    conn = env["conn"]
    try:
        v1 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        s1 = _make_valid_summary(f"C-{env['ngoc']['id']}", time_of_day="buổi tối")
        apply_summary(conn, env["ch1"]["id"], v1["id"], s1)
        assert (
            conn.execute("SELECT time_of_day FROM scene WHERE chapter_id = ?", (env["ch1"]["id"],)).fetchone()[0]
            == "evening"
        )

        v2 = save_chapter_content(conn, env["ch2"]["id"], _SAMPLE_TEXT)
        s2 = _make_valid_summary(f"C-{env['ngoc']['id']}", time_of_day="lúc giao mùa")
        apply_summary(conn, env["ch2"]["id"], v2["id"], s2)
        assert (
            conn.execute("SELECT time_of_day FROM scene WHERE chapter_id = ?", (env["ch2"]["id"],)).fetchone()[0]
            is None
        )
    finally:
        conn.close()


def test_u11_scene_count_mismatch_uses_manual_time_expr(tmp_path: Path):
    """U11: số cảnh summarize khác số cảnh dàn ý duyệt -> tính ngày theo time_expr viết tay."""
    env = _seed_book(tmp_path, "u11.db")
    conn = env["conn"]
    try:
        save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        update_chapter_story_days(conn, env["ch1"]["id"], 5, 5)
        v2 = save_chapter_content(conn, env["ch2"]["id"], _SAMPLE_TEXT)
        # Dàn ý có 2 cảnh, gap_days=10; summarize chỉ có 1 cảnh -> dùng time_expr (+1 ngày)
        outline = _make_sample_outline(
            f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}", gap_days=10, two_scenes=True
        )
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-15T10:00:00+07:00', '2026-11-15T10:00:00+07:00')",
            (env["ch2"]["id"], json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()

        summary = _make_valid_summary(f"C-{env['ngoc']['id']}", offset_days=1)
        apply_summary(conn, env["ch2"]["id"], v2["id"], summary)
        sc = conn.execute(
            "SELECT story_day, pov_character_id FROM scene WHERE chapter_id = ?",
            (env["ch2"]["id"],),
        ).fetchone()
        assert sc["story_day"] == 6
        assert sc["pov_character_id"] is None
    finally:
        conn.close()


def test_u12_rerun_same_version_no_duplicates(tmp_path: Path):
    """U12: chạy lại trên cùng phiên bản -> không nhân đôi scene hay story_event."""
    env = _seed_book(tmp_path, "u12.db")
    conn = env["conn"]
    try:
        v1 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        s1 = _make_valid_summary(f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}")
        apply_summary(conn, env["ch1"]["id"], v1["id"], s1)

        s2 = _make_valid_summary(
            f"C-{env['ngoc']['id']}",
            f"C-{env['minh']['id']}",
            one_line="Ngọc cất thư lần hai.",
        )
        apply_summary(conn, env["ch1"]["id"], v1["id"], s2)

        assert conn.execute("SELECT COUNT(*) FROM scene WHERE chapter_id = ?", (env["ch1"]["id"],)).fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM story_event WHERE chapter_id = ?", (env["ch1"]["id"],)).fetchone()[0] == 2
        ch1_after = list_chapters(conn, env["book_id"])[0]
        assert ch1_after["one_line"] == "Ngọc cất thư lần hai."
        assert ch1_after["needs_resave"] is False
    finally:
        conn.close()


def test_u13_edit_chapter_sets_needs_resave_and_rerun_filters_old_version(tmp_path: Path):
    """U13: lưu bản mới -> needs_resave=True; ghi biên niên lại -> bản cũ còn trong DB nhưng bị lọc khỏi list_story_events; needs_resave=False."""
    env = _seed_book(tmp_path, "u13.db")
    conn = env["conn"]
    try:
        v1 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        apply_summary(
            conn,
            env["ch1"]["id"],
            v1["id"],
            _make_valid_summary(f"C-{env['ngoc']['id']}", one_line="Tóm tắt bản 1."),
        )

        # Sửa chương thành bản mới
        v2 = save_chapter_content(
            conn,
            env["ch1"]["id"],
            "Ngọc đốt lá thư bên bếp lò rồi bước ra sân trống.",
        )
        ch1_mid = list_chapters(conn, env["book_id"])[0]
        assert ch1_mid["needs_resave"] is True
        # Trước khi ghi lại bản mới, bản v1 vẫn đang còn hiệu lực trong list_story_events
        assert len(list_story_events(conn, env["book_id"])) == 2

        apply_summary(
            conn,
            env["ch1"]["id"],
            v2["id"],
            _make_valid_summary(
                f"C-{env['ngoc']['id']}",
                quote_one="Ngọc đốt lá thư bên bếp lò rồi bước ra sân trống.",
                quote_two="Ngọc đốt lá thư bên bếp lò",
                one_line="Ngọc đốt lá thư rồi ra sân.",
            ),
        )

        total_in_db = conn.execute(
            "SELECT COUNT(*) FROM story_event WHERE chapter_id = ?",
            (env["ch1"]["id"],),
        ).fetchone()[0]
        assert total_in_db == 4

        active_events = list_story_events(conn, env["book_id"])
        assert len(active_events) == 2
        assert all(ev["chapter_version_id"] == v2["id"] for ev in active_events)

        ch1_end = list_chapters(conn, env["book_id"])[0]
        assert ch1_end["needs_resave"] is False
        assert ch1_end["one_line"] == "Ngọc đốt lá thư rồi ra sân."
    finally:
        conn.close()


def test_u14_manual_story_events_persist_across_reruns(tmp_path: Path):
    """U14: sự kiện tác giả tự thêm (chapter_version_id IS NULL) còn sau mọi lần chạy lại."""
    env = _seed_book(tmp_path, "u14.db")
    conn = env["conn"]
    try:
        manual_ev = create_story_event(
            conn,
            env["book_id"],
            {
                "chapter_id": env["ch1"]["id"],
                "story_day": 1,
                "content": "Sự kiện tác giả tự ghi trước.",
            },
        )
        v1 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        apply_summary(conn, env["ch1"]["id"], v1["id"], _make_valid_summary(f"C-{env['ngoc']['id']}"))

        v2 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT + " Gió thổi mạnh.")
        apply_summary(conn, env["ch1"]["id"], v2["id"], _make_valid_summary(f"C-{env['ngoc']['id']}"))

        ids = [ev["id"] for ev in list_story_events(conn, env["book_id"])]
        assert manual_ev["id"] in ids
        assert len(ids) == 3
    finally:
        conn.close()


def test_u15_new_names_creates_and_deduplicates_with_aliases(tmp_path: Path):
    """U15: new_names tạo nhân vật & sổ thiết lập mới, không trùng tên/alias/khác hoa thường."""
    env = _seed_book(tmp_path, "u15.db")
    conn = env["conn"]
    try:
        create_lore_entry(conn, env["book_id"], {"title": "Quán Trà Cũ", "content": "Đã có"})
        v1 = save_chapter_content(
            conn,
            env["ch1"]["id"],
            _SAMPLE_TEXT + " Ông Tư bước vào từ Đền Thạch.",
        )
        s = _make_valid_summary(
            f"C-{env['ngoc']['id']}",
            "Ông Tư",
            quote_two="Ông Tư bước vào từ Đền Thạch.",
        )
        s["new_names"] = [
            {"name": "Ông Tư", "kind": "person", "note": "Người gác cổng"},
            {"name": unicodedata.normalize("NFD", "bé ngọc"), "kind": "person", "note": "Trùng alias"},
            {"name": "Đền Thạch", "kind": "place", "note": "Ngôi đền trên đồi"},
            {"name": "quán trà cũ", "kind": "place", "note": "Trùng tên đã có"},
        ]
        res = apply_summary(conn, env["ch1"]["id"], v1["id"], s)
        assert len(res["new_characters"]) == 1
        assert len(res["new_lore_entries"]) == 1

        chars = list_characters(conn, env["book_id"])
        assert [c["name"] for c in chars] == ["Ngọc", "Minh", "Ông Tư"]
        lores = list_lore_entries(conn, env["book_id"])
        assert {l["title"] for l in lores} == {"Quán Trà Cũ", "Đền Thạch"}

        # Sự kiện tham chiếu "Ông Tư" đã được phân giải sang id của Ông Tư mới tạo
        ong_tu_id = res["new_characters"][0]
        evs = list_story_events(conn, env["book_id"])
        assert any(ong_tu_id in ev["character_ids"] for ev in evs)
    finally:
        conn.close()


def test_u15b_apply_summary_rolls_back_atomically_on_failure(tmp_path: Path, monkeypatch):
    """Nếu gặp lỗi giữa chừng khi áp sổ -> rollback toàn bộ tên mới, cảnh, sự kiện."""
    env = _seed_book(tmp_path, "u15b.db")
    conn = env["conn"]
    try:
        v1 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        s = _make_valid_summary(f"C-{env['ngoc']['id']}")
        s["new_names"] = [{"name": "Nhân vật rollback", "kind": "person", "note": "Thử"}]

        monkeypatch.setattr(
            "app.pipeline.summarize._to_nfc",
            lambda txt: (_ for _ in ()).throw(RuntimeError("Lỗi giả lập")) if txt == s["chapter_summary"] else unicodedata.normalize("NFC", txt),
        )
        with pytest.raises(RuntimeError, match="Lỗi giả lập"):
            apply_summary(conn, env["ch1"]["id"], v1["id"], s)

        assert [c["name"] for c in list_characters(conn, env["book_id"])] == ["Ngọc", "Minh"]
        assert conn.execute("SELECT COUNT(*) FROM scene").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM story_event").fetchone()[0] == 0
    finally:
        conn.close()


def test_u16_full_pipeline_ch1_and_ch2_passes_location_hanging_no_events_in_prompts(tmp_path: Path):
    """U16: Lượt viết đủ 4 bước ch1 rồi ch2 -> done; outline ch2 có tóm tắt/nơi/việc dở ch1; draft ch2 có 'Nối từ:'; không có khối sự kiện."""
    env = _seed_book(tmp_path, "u16.db")
    conn = env["conn"]
    try:
        update_preset(conn, env["book_id"], {"brief_enabled": False, "auto_refine": False})
        th = create_plot_thread(conn, env["book_id"], {"title": "Bức thư mật", "status": "active"})
        outline1 = _make_sample_outline(f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}", f"T-{th['id']}")
        draft1 = _SAMPLE_TEXT
        sum1 = _make_valid_summary(
            f"C-{env['ngoc']['id']}",
            f"C-{env['minh']['id']}",
            location="Hiên nhà gỗ cũ",
            hanging="Bóng người bí ẩn ngoài ngõ chưa lên tiếng.",
            one_line="Ngọc đọc thư dưới hiên mưa thì thấy bóng người ngoài ngõ.",
        )

        outline2 = _make_sample_outline(f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}", f"T-{th['id']}")
        draft2 = "Ngọc mở cửa ngõ nhìn ra màn mưa nhưng bóng người đã biến mất. Minh vội đốt tờ giấy."
        sum2 = _make_valid_summary(
            f"C-{env['ngoc']['id']}",
            f"C-{env['minh']['id']}",
            quote_one="Ngọc mở cửa ngõ nhìn ra màn mưa nhưng bóng người đã biến mất.",
            quote_two="Minh vội đốt tờ giấy.",
            location="Ngoài ngõ",
            hanging="Tro giấy còn ấm trên tay Minh.",
            one_line="Ngọc ra ngõ không kịp gặp ai, Minh đốt tờ thư.",
        )

        empty_state_reply = json.dumps(
            {
                "review": "Không có thay đổi.",
                "state_changes": [],
                "relation_changes": [],
                "goal_changes": [],
            },
            ensure_ascii=False,
        )
        t1, _ = _make_queued_transport(
            [
                {"content": json.dumps(outline1, ensure_ascii=False)},
                {"content": draft1},
                {"content": json.dumps(sum1, ensure_ascii=False)},
                {"content": empty_state_reply},
            ]
        )
        run1 = create_writing_run(conn, env["ch1"]["id"], "Viết ch1", config=_TEST_AI_CONFIG, transport=t1)
        assert run1["status"] == "awaiting_outline_approval"
        done1 = approve_outline(conn, run1["id"], outline1, config=_TEST_AI_CONFIG, transport=t1)
        assert done1["status"] == "done"

        t2, _ = _make_queued_transport(
            [
                {"content": json.dumps(outline2, ensure_ascii=False)},
                {"content": draft2},
                {"content": json.dumps(sum2, ensure_ascii=False)},
                {"content": empty_state_reply},
            ]
        )
        run2 = create_writing_run(conn, env["ch2"]["id"], "Viết ch2", config=_TEST_AI_CONFIG, transport=t2)
        done2 = approve_outline(conn, run2["id"], outline2, config=_TEST_AI_CONFIG, transport=t2)
        assert done2["status"] == "done"

        steps2 = [s for s in list_writing_steps(conn, chapter_id=env["ch2"]["id"]) if s["writing_run_id"] == run2["id"]]
        outline_step2 = get_writing_step(conn, [s for s in steps2 if s["role"] == "outline"][0]["id"])
        draft_step2 = get_writing_step(conn, [s for s in steps2 if s["role"] == "draft"][0]["id"])

        outline_prompt2 = outline_step2["input_json"]["messages"][0]["content"]
        assert "- Nơi cuối chương trước: Hiên nhà gỗ cũ" in outline_prompt2
        assert "- Việc đang dở: Bóng người bí ẩn ngoài ngõ chưa lên tiếng." in outline_prompt2
        assert "Ngọc xem lại bức thư mật" in outline_prompt2
        assert "## Sự kiện gần" not in outline_prompt2

        draft_prompt2 = draft_step2["input_json"]["messages"][1]["content"]
        assert "Nối từ: Bóng người bí ẩn ngoài ngõ chưa lên tiếng." in draft_prompt2
        assert "## Sự kiện gần" not in draft_prompt2
    finally:
        conn.close()


def test_u17_five_chapters_outline_ch6_uses_one_lines_and_trims_oldest_first(tmp_path: Path):
    """U17: 5 chương đã ghi biên niên -> ch6 nhận one_line ch1-2 và summary ch3-5; cắt one_line cũ nhất (ch1) trước."""
    env = _seed_book(tmp_path, "u17.db")
    conn = env["conn"]
    try:
        ch3 = create_chapter(conn, env["book_id"], "Chương 3")
        ch4 = create_chapter(conn, env["book_id"], "Chương 4")
        ch5 = create_chapter(conn, env["book_id"], "Chương 5")
        ch6 = create_chapter(conn, env["book_id"], "Chương 6")

        for idx, ch in enumerate((env["ch1"], env["ch2"], ch3, ch4, ch5), start=1):
            v = save_chapter_content(conn, ch["id"], _SAMPLE_TEXT)
            s = _make_valid_summary(
                f"C-{env['ngoc']['id']}",
                one_line=f"Dòng một câu chương {idx}.",
            )
            s["chapter_summary"] = f"Tóm tắt đầy đủ chương {idx}. " + ("x" * 410)
            apply_summary(conn, ch["id"], v["id"], s)

        full = build_context_pack(conn, ch6["id"], "outline", direction="Tiếp tục")
        idx_one = full["text"].index("## Các chương trước (một dòng)")
        idx_sum = full["text"].index("## Tóm tắt chương gần")
        assert idx_one < idx_sum
        one_block = full["text"][idx_one:idx_sum]
        assert "- Chương 1: Dòng một câu chương 1." in one_block
        assert "- Chương 2: Dòng một câu chương 2." in one_block
        assert "Chương 3:" not in one_block
        assert one_block.index("- Chương 1:") < one_block.index("- Chương 2:")

        sum_block = full["text"][idx_sum:]
        assert "Tóm tắt đầy đủ chương 3." in sum_block
        assert "Tóm tắt đầy đủ chương 4." in sum_block
        assert "Tóm tắt đầy đủ chương 5." in sum_block

        # Bớt ngân sách để cắt hết nhân vật phụ (Minh) và cắt dòng một câu cũ nhất (Chương 1) trước Chương 2
        char_block = full["text"].split("## Nhân vật\n", 1)[1].split("\n\n", 1)[0]
        minh_line_len = len(char_block.splitlines()[-1]) + 1
        budget_trim_ch1 = full["total_chars"] - minh_line_len - 5
        trimmed = build_context_pack(
            conn, ch6["id"], "outline", budget_chars=budget_trim_ch1, direction="Tiếp tục"
        )
        sec_map = {s["section"]: s for s in trimmed["sections"]}
        assert sec_map["characters"]["truncated"] is True
        assert sec_map["chapter_one_lines"]["truncated"] is True
        assert sec_map["chapter_one_lines"]["dropped_items"] == 1
        assert sec_map["chapter_summaries"]["truncated"] is False
        assert "- Chương 1: Dòng một câu chương 1." not in trimmed["text"]
        assert "- Chương 2: Dòng một câu chương 2." in trimmed["text"]
    finally:
        conn.close()


def test_u18_summarizing_error_keeps_ai_draft_and_resume_completes(tmp_path: Path):
    """U18: bước biên niên lỗi trong lượt -> status='error', failed_status='summarizing', bản thảo còn nguyên; Chạy tiếp tới done."""
    env = _seed_book(tmp_path, "u18.db")
    conn = env["conn"]
    try:
        update_preset(conn, env["book_id"], {"brief_enabled": False})
        outline = _make_sample_outline(f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}")
        valid_sum = _make_valid_summary(f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}")
        t_err, _ = _make_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": _SAMPLE_TEXT},
                {"content": "{}"},
                {"content": "{}"},
            ]
        )
        run = create_writing_run(conn, env["ch1"]["id"], "Hướng", config=_TEST_AI_CONFIG, transport=t_err)
        err_run = approve_outline(conn, run["id"], outline, config=_TEST_AI_CONFIG, transport=t_err)
        assert err_run["status"] == "error"
        assert err_run["failed_status"] == "summarizing"
        assert err_run["draft_chapter_version_id"] is not None

        empty_state_reply = json.dumps(
            {
                "review": "Không có thay đổi.",
                "state_changes": [],
                "relation_changes": [],
                "goal_changes": [],
            },
            ensure_ascii=False,
        )
        t_resume, _ = _make_queued_transport(
            [
                {"content": json.dumps(valid_sum, ensure_ascii=False)},
                {"content": empty_state_reply},
            ]
        )
        done_run = resume_writing_run(conn, run["id"], config=_TEST_AI_CONFIG, transport=t_resume)
        assert done_run["status"] == "done"
        assert conn.execute("SELECT COUNT(*) FROM scene WHERE chapter_id = ?", (env["ch1"]["id"],)).fetchone()[0] == 1
        assert len(list_story_events(conn, env["book_id"])) == 2
    finally:
        conn.close()


def test_u19_purge_chapter_with_scenes_and_two_version_events(tmp_path: Path):
    """U19: xóa hẳn chương có cảnh & sự kiện hai phiên bản -> không lỗi FK; mọi sự kiện của chương và memory_fts đều bị xóa."""
    env = _seed_book(tmp_path, "u19.db")
    conn = env["conn"]
    try:
        v1 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        apply_summary(conn, env["ch1"]["id"], v1["id"], _make_valid_summary(f"C-{env['ngoc']['id']}"))

        v2 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT + " Gió mạnh.")
        apply_summary(conn, env["ch1"]["id"], v2["id"], _make_valid_summary(f"C-{env['ngoc']['id']}"))

        assert conn.execute("SELECT COUNT(*) FROM story_event WHERE chapter_id = ?", (env["ch1"]["id"],)).fetchone()[0] == 4

        purge_chapter(conn, env["ch1"]["id"])
        assert conn.execute("SELECT COUNT(*) FROM scene").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM story_event").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM memory_fts WHERE target_table = 'story_event'").fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_u19b_purge_book_with_scenes_and_summarized_version_fk(tmp_path: Path):
    """Xóa hẳn sách có scene, story_event và summarized_chapter_version_id không vướng khóa ngoại."""
    env = _seed_book(tmp_path, "u19b.db")
    conn = env["conn"]
    try:
        v1 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        apply_summary(conn, env["ch1"]["id"], v1["id"], _make_valid_summary(f"C-{env['ngoc']['id']}"))
        conn.execute("UPDATE book SET deleted = 1 WHERE id = ?", (env["book_id"],))
        conn.commit()
        purge_book(conn, env["book_id"])
        assert conn.execute("SELECT COUNT(*) FROM scene").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM story_event").fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_u20_prompt_builders_match_real_pipeline_step_input_json(tmp_path: Path):
    """U20: build_draft_prompt và build_summarize_prompt trả đúng chuỗi input_json mà bước thật gửi."""
    env = _seed_book(tmp_path, "u20.db")
    conn = env["conn"]
    try:
        update_preset(conn, env["book_id"], {"brief_enabled": False, "auto_refine": False})
        outline = _make_sample_outline(f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}")
        valid_sum = _make_valid_summary(f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}")
        empty_state_reply = json.dumps(
            {
                "review": "Không có thay đổi.",
                "state_changes": [],
                "relation_changes": [],
                "goal_changes": [],
            },
            ensure_ascii=False,
        )
        t, _ = _make_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": _SAMPLE_TEXT},
                {"content": json.dumps(valid_sum, ensure_ascii=False)},
                {"content": empty_state_reply},
            ]
        )
        run = create_writing_run(conn, env["ch1"]["id"], "Hướng", config=_TEST_AI_CONFIG, transport=t)
        done = approve_outline(conn, run["id"], outline, config=_TEST_AI_CONFIG, transport=t)
        assert done["status"] == "done"

        steps = [s for s in list_writing_steps(conn, chapter_id=env["ch1"]["id"]) if s["writing_run_id"] == run["id"]]
        draft_step = get_writing_step(conn, [s for s in steps if s["role"] == "draft"][0]["id"])
        sum_step = get_writing_step(conn, [s for s in steps if s["role"] == "summarize"][0]["id"])

        preset = get_effective_preset(conn, env["book_id"])
        plan = get_chapter_plan(conn, env["ch1"]["id"])
        assert plan is not None
        assert build_draft_prompt(conn, env["ch1"]["id"], plan["outline_json"], preset) == "\n\n".join(
            m["content"] for m in draft_step["input_json"]["messages"]
        )
        assert build_summarize_prompt(conn, env["ch1"]["id"], preset) == "\n\n".join(
            m["content"] for m in sum_step["input_json"]["messages"]
        )
    finally:
        conn.close()


def test_u20b_brief_and_update_state_prompt_builders_match_real_step_input_json(
    tmp_path: Path,
) -> None:
    """Xem trước = đầu vào thật: build_brief_prompt và build_update_state_prompt khớp từng chữ với input_json."""
    env = _seed_book(tmp_path, "u20b.db")
    conn = env["conn"]
    try:
        update_preset(conn, env["book_id"], {"brief_enabled": True, "auto_refine": False, "update_state_enabled": True})
        ngoc_ref = f"C-{env['ngoc']['id']}"
        minh_ref = f"C-{env['minh']['id']}"
        outline = _make_sample_outline(ngoc_ref, minh_ref)
        ai_brief = {
            "frame": {"now": "Buổi tối, cách cuối chương trước 1 ngày", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Quán trà đầu ngõ, buổi sáng",
                    "people": [{"character": ngoc_ref}, {"character": minh_ref}],
                    "beats_plan": make_beats_plan(2),
                },
                {
                    "scene_index": 2,
                    "setting": "Sân chùa cũ, buổi chiều",
                    "people": [{"character": ngoc_ref}, {"character": minh_ref}],
                    "beats_plan": make_beats_plan(2),
                },
            ],
            "used_ids": [],
        }
        valid_sum = _make_valid_summary(ngoc_ref, minh_ref)
        empty_state_reply = json.dumps(
            {
                "review": "Không có thay đổi.",
                "state_changes": [],
                "relation_changes": [],
                "goal_changes": [],
            },
            ensure_ascii=False,
        )
        t, _ = _make_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": json.dumps(ai_brief, ensure_ascii=False)},
                {"status": 500, "text": "Stop before summarize"},
            ]
        )
        run = create_writing_run(conn, env["ch1"]["id"], "Hướng", config=_TEST_AI_CONFIG, transport=t)
        paused = approve_outline(conn, run["id"], outline, config=_TEST_AI_CONFIG, transport=t)
        assert paused["status"] == "error"
        assert paused["failed_status"] == "drafting"

        steps_before = [
            get_writing_step(conn, s["id"])
            for s in list_writing_steps(conn, chapter_id=env["ch1"]["id"])
            if s["writing_run_id"] == run["id"]
        ]
        brief_step = [s for s in steps_before if s and s["role"] == "brief"][0]
        preset = get_effective_preset(conn, env["book_id"])
        assert (
            build_brief_prompt(conn, env["ch1"]["id"], preset, direction="Hướng")
            == "\n\n".join(m["content"] for m in brief_step["input_json"]["messages"])
        )

        t_resume, _ = _make_queued_transport(
            [
                {"content": _SAMPLE_TEXT},
                {"content": json.dumps(valid_sum, ensure_ascii=False)},
                {"content": empty_state_reply},
            ]
        )
        done = resume_writing_run(conn, run["id"], config=_TEST_AI_CONFIG, transport=t_resume)
        assert done["status"] == "done"

        steps_after = [
            get_writing_step(conn, s["id"])
            for s in list_writing_steps(conn, chapter_id=env["ch1"]["id"])
            if s["writing_run_id"] == run["id"]
        ]
        update_step = [s for s in steps_after if s and s["role"] == "update_state"][0]
        assert (
            build_update_state_prompt(conn, env["ch1"]["id"], preset)
            == "\n\n".join(m["content"] for m in update_step["input_json"]["messages"])
        )
    finally:
        conn.close()


def test_fallback_brief_continues_from_valid_prev_hanging_or_empty(tmp_path: Path):
    """build_fallback_brief đọc hanging cảnh cuối của chương liền trước (rỗng khi chưa ghi biên niên)."""
    env = _seed_book(tmp_path, "fb.db")
    conn = env["conn"]
    try:
        outline = _make_sample_outline(f"C-{env['ngoc']['id']}", f"C-{env['minh']['id']}")
        brief_empty = build_fallback_brief(conn, env["ch2"]["id"], outline)
        assert brief_empty["frame"]["continues_from"] == ""

        v1 = save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        apply_summary(
            conn,
            env["ch1"]["id"],
            v1["id"],
            _make_valid_summary(f"C-{env['ngoc']['id']}", hanging="Tiếng gõ cửa vang lên."),
        )
        brief_with_hanging = build_fallback_brief(conn, env["ch2"]["id"], outline)
        assert brief_with_hanging["frame"]["continues_from"] == "Tiếng gõ cửa vang lên."
    finally:
        conn.close()


def test_p2_existing_char_exact_text_name_resolves_without_s3(tmp_path: Path):
    """P2: Tên chữ trùng tên nhân vật đã có (vd 'Bắc') không sinh S3 và gắn đúng id vào cảnh & sự kiện."""
    env = _seed_book(tmp_path, "p2_exact.db")
    conn = env["conn"]
    try:
        bac = create_character(conn, env["book_id"], {"name": "Bắc", "aliases": []})
        save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        summary = _make_valid_summary("Bắc", "Ngọc")
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(summary, ensure_ascii=False)}]
        )
        run_summarize(
            conn, env["ch1"]["id"], config=_TEST_AI_CONFIG, transport=transport
        )
        steps = [s for s in list_writing_steps(conn) if s["role"] == "summarize"]
        s3_errs = [e for e in steps[0]["gate_results_json"][0]["errors"] if e["code"] == "S3"]
        assert s3_errs == []

        scene_rows = conn.execute(
            "SELECT present_json FROM scene WHERE chapter_id = ? ORDER BY scene_index",
            (env["ch1"]["id"],),
        ).fetchall()
        assert len(scene_rows) == 1
        present_ids = {p["character_id"] for p in json.loads(scene_rows[0]["present_json"])}
        assert {bac["id"], env["ngoc"]["id"]} <= present_ids

        evs = list_story_events(conn, env["book_id"])
        assert len(evs) == 2
        assert bac["id"] in evs[0]["character_ids"]
        assert {bac["id"], env["ngoc"]["id"]} <= set(evs[1]["character_ids"])
    finally:
        conn.close()


def test_p2_existing_char_alias_case_insensitive_resolves_to_id(tmp_path: Path):
    """P2: Tên gọi khác khác hoa/thường và NFD vẫn qua S3 và đổi sang đúng id."""
    env = _seed_book(tmp_path, "p2_alias.db")
    conn = env["conn"]
    try:
        save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        alias_mixed = "  " + unicodedata.normalize("NFD", "bÉ nGọC") + "  "
        summary = _make_valid_summary(alias_mixed, "  mInH  ")
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(summary, ensure_ascii=False)}]
        )
        run_summarize(
            conn, env["ch1"]["id"], config=_TEST_AI_CONFIG, transport=transport
        )
        steps = [s for s in list_writing_steps(conn) if s["role"] == "summarize"]
        assert [e for e in steps[0]["gate_results_json"][0]["errors"] if e["code"] == "S3"] == []

        scene_rows = conn.execute(
            "SELECT present_json FROM scene WHERE chapter_id = ? ORDER BY scene_index",
            (env["ch1"]["id"],),
        ).fetchall()
        present_ids = {p["character_id"] for p in json.loads(scene_rows[0]["present_json"])}
        assert {env["ngoc"]["id"], env["minh"]["id"]} <= present_ids

        evs = list_story_events(conn, env["book_id"])
        assert env["ngoc"]["id"] in evs[0]["character_ids"]
        assert {env["ngoc"]["id"], env["minh"]["id"]} <= set(evs[1]["character_ids"])
    finally:
        conn.close()


def test_p2_ambiguous_name_two_existing_chars_gives_s3_and_drops_attach(tmp_path: Path):
    """P2: Chữ trùng hai nhân vật khác nhau -> S3 ở check_summary và không gắn id nào ở apply_summary."""
    env = _seed_book(tmp_path, "p2_ambig.db")
    conn = env["conn"]
    try:
        c_lan_1 = create_character(conn, env["book_id"], {"name": "Lan", "aliases": []})
        c_lan_2 = create_character(
            conn, env["book_id"], {"name": "Hoàng Anh", "aliases": ["lan"]}
        )
        summary = _make_valid_summary("Lan", f"C-{env['ngoc']['id']}")

        direct_errs = check_summary(
            summary,
            _SAMPLE_TEXT,
            [
                f"C-{env['ngoc']['id']}",
                f"C-{c_lan_1['id']}",
                "Lan",
                f"C-{c_lan_2['id']}",
                "Hoàng Anh",
                "lan",
            ],
        )
        assert [e["code"] for e in direct_errs] == ["S3", "S3", "S3"]

        save_chapter_content(conn, env["ch1"]["id"], _SAMPLE_TEXT)
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(summary, ensure_ascii=False)}]
        )
        run_summarize(
            conn, env["ch1"]["id"], config=_TEST_AI_CONFIG, transport=transport
        )
        steps = [s for s in list_writing_steps(conn) if s["role"] == "summarize"]
        assert len([e for e in steps[0]["gate_results_json"][0]["errors"] if e["code"] == "S3"]) == 3

        scene_rows = conn.execute(
            "SELECT present_json FROM scene WHERE chapter_id = ? ORDER BY scene_index",
            (env["ch1"]["id"],),
        ).fetchall()
        present_ids = {p["character_id"] for p in json.loads(scene_rows[0]["present_json"])}
        assert c_lan_1["id"] not in present_ids
        assert c_lan_2["id"] not in present_ids
        assert env["ngoc"]["id"] in present_ids

        evs = list_story_events(conn, env["book_id"])
        for ev in evs:
            assert c_lan_1["id"] not in ev["character_ids"]
            assert c_lan_2["id"] not in ev["character_ids"]
        assert env["ngoc"]["id"] in evs[1]["character_ids"]
    finally:
        conn.close()


def test_p2_unknown_name_still_produces_s3(tmp_path: Path):
    """P2: Tên lạ không có trong nhân vật đã có hay new_names vẫn báo S3 như cũ."""
    errs = check_summary(
        _make_valid_summary("Người Lạ Không Rõ", "C-1"),
        _SAMPLE_TEXT,
        ["C-1", "Ngọc"],
    )
    assert {e["code"] for e in errs} == {"S3"}
    assert len(errs) == 3


def test_p2_bug_repro_no_pov_over_budget_ai_returns_text_names(tmp_path: Path):
    """P2 tái hiện lỗi thật: sách không có pov_character_id, vượt ngân sách, AI trả tên chữ -> đủ người, over_budget=True, không S3."""
    db_path = tmp_path / "p2_repro.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách Không POV")
        book_id = book["id"]
        ngoc = create_character(conn, book_id, {"name": "Ngọc", "aliases": ["Bé Ngọc"]})
        minh = create_character(conn, book_id, {"name": "Minh", "aliases": ["Anh Minh"]})
        extra_chars = [
            create_character(
                conn,
                book_id,
                {
                    "name": f"Nhân Vật {i}",
                    "aliases": [f"Biệt hiệu nhân vật thứ {i} dài để vượt trần {j}" for j in range(1, 5)],
                },
            )
            for i in range(1, 7)
        ]
        ch1 = create_chapter(conn, book_id, "Mở đầu")
        save_chapter_content(conn, ch1["id"], _SAMPLE_TEXT)
        update_preset(conn, book_id, {"context_budget_chars": {"summarize": 1500}})
        preset = get_effective_preset(conn, book_id)

        prompt = build_summarize_prompt(conn, ch1["id"], preset)
        assert f"- C-{ngoc['id']} Ngọc" in prompt
        assert f"- C-{minh['id']} Minh" in prompt
        for extra in extra_chars:
            assert f"- C-{extra['id']} {extra['name']}" in prompt

        last_extra = extra_chars[-1]
        summary = _make_valid_summary("Ngọc", last_extra["name"])
        summary["events"][0]["participants"] = ["Bé Ngọc", "Minh", last_extra["name"]]
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(summary, ensure_ascii=False)}]
        )
        res = run_summarize(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=transport)

        assert res["over_budget"] is True
        steps = [s for s in list_writing_steps(conn) if s["role"] == "summarize"]
        assert [e for e in steps[0]["gate_results_json"][0]["errors"] if e["code"] == "S3"] == []

        scene_rows = conn.execute(
            "SELECT present_json FROM scene WHERE chapter_id = ? ORDER BY scene_index",
            (ch1["id"],),
        ).fetchall()
        assert len(scene_rows) == 1
        present_ids = {p["character_id"] for p in json.loads(scene_rows[0]["present_json"])}
        assert {ngoc["id"], last_extra["id"]} <= present_ids

        evs = list_story_events(conn, book_id)
        assert set(evs[0]["character_ids"]) == {ngoc["id"], minh["id"], last_extra["id"]}
    finally:
        conn.close()
