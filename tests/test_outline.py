"""Bộ kiểm thử cho vai outline: lời dặn, mệnh đề bối cảnh, kiểm dàn ý K1/K2/K5, gói outline, chapter_plan và duyệt dàn ý."""

import copy
import json
from pathlib import Path
import random
import tomllib
from typing import Any
import unicodedata

import httpx
import pytest

from app.context_pack import ContextBudgetError, DEFAULT_CONTEXT_BUDGET_CHARS, build_context_pack
from app.context_pack.builder import build_setting_clauses
from app.pipeline import (
    WritingRunStateError,
    approve_outline,
    build_outline_input,
    check_outline,
    create_writing_run,
    get_chapter_plan,
    get_writing_run,
    get_writing_step,
    list_writing_steps,
    load_prompt_file,
    render_outline_text,
    resume_writing_run,
)
from app.pipeline.outline import _OUTLINE_RETRY_PROMPT, check_outline_warnings
from app.preset import get_effective_preset, update_preset
from app.storage import (
    create_book,
    create_chapter,
    delete_book,
    open_database,
    purge_book,
    purge_chapter,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    VALID_STORY_ELEMENTS,
    close_character_goal,
    close_state_row,
    create_address_term,
    create_calendar_mark,
    create_character,
    create_character_goal,
    create_fixed_fact,
    create_lore_entry,
    create_plot_thread,
    create_state_row,
    delete_character,
    get_setting_profile,
    list_characters,
    update_chapter_context,
    update_setting_profile,
)
from tests.beats_helpers import make_beat
from tests.design_doc_helpers import read_design_doc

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
        if body.get("stream"):
            sse_chunk = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": spec["content"]},
                            "finish_reason": spec.get("finish_reason", "stop"),
                        }
                    ],
                    "usage": spec.get(
                        "usage", {"prompt_tokens": 20, "completion_tokens": 10}
                    ),
                },
                ensure_ascii=False,
            )
            sse_body = f"data: {sse_chunk}\n\ndata: [DONE]\n\n"
            return httpx.Response(200, content=sse_body.encode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": spec["content"]},
                        "finish_reason": spec.get("finish_reason", "stop"),
                    }
                ],
                "usage": spec.get("usage", {"prompt_tokens": 20, "completion_tokens": 10}),
            },
        )

    return httpx.MockTransport(handler), recorded


def _make_outline_2x4(
    char_ref: str = "C-1",
    other_ref: str = "C-2",
    thread_ref: str = "T-1",
) -> dict[str, Any]:
    """Dựng dàn ý mẫu chuẩn 2 cảnh x 4 nhịp (8 nhịp) đúng khuôn và đúng các luật."""

    def _beat(setup: str, because: str, turn: str, actors: list[str]) -> dict[str, Any]:
        return make_beat(
            setup,
            because=because,
            outcome=(turn or "Kết quả được chốt rõ.") if thread_ref else None,
            actors=actors,
            threads=[thread_ref] if thread_ref else [],
        )

    return {
        "chapter_goal": "Lan tìm ra manh mối bức thư bị giấu.",
        "time_plan": {"gap_days": 1, "certainty": "exact", "note": "Sáng hôm sau"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Gian bếp",
                "pov": char_ref,
                "present": [char_ref, other_ref],
                "purpose": "Mở đầu bằng cuộc dò hỏi kín.",
                "beats": [
                    _beat("Lan đặt chén trà lên bàn.", "", "Khoa tránh ánh mắt", [char_ref]),
                    _beat("Khoa nhắc chuyện hôm qua.", "vì sợ lộ", "Lan hỏi thẳng", [other_ref]),
                    _beat("Lan đưa mảnh giấy xé dở.", "vì muốn ép Khoa nhận", "Khoa đổi sắc mặt", [char_ref, other_ref]),
                    _beat("Khoa thú nhận đã gửi thư.", "vì hết đường chối", "Lan quyết lên huyện", [other_ref, char_ref]),
                ],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Bến đò",
                "pov": char_ref,
                "present": [char_ref, other_ref],
                "purpose": "Chặn người đưa thư trước giờ tàu chạy.",
                "beats": [
                    _beat("Hai người chạy ra bến đò.", "vì sắp lỡ chuyến", "Thấy thuyền sắp rời bến", [char_ref, other_ref]),
                    _beat("Lan gọi người lái đò đợi lại.", "vì không còn chuyến khác", "Lái đò chịu ghé", [char_ref]),
                    _beat("Khoa đưa tiền chuộc lại phong bì.", "vì muốn chuộc lỗi", "Lấy được phong bì", [other_ref]),
                    _beat("Lan mở thư thấy dấu triện lạ.", "vì cần biết ai đứng sau", "Mở ra nút thắt mới", [char_ref]),
                ],
            },
        ],
        "ends_on": {"kind": "hình ảnh", "text": "Dấu triện đỏ nhòe nước mưa trên tay Lan."},
        "recall_queries": ["Ai giữ con dấu đó trước đây?"],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _seed_rich_book(tmp_path: Path):
    conn = open_database(tmp_path / "outline_rich.db")
    book = create_book(conn, "Sách thử dàn ý")
    book_id = int(book["id"])

    c1 = create_character(
        conn, book_id, {"name": "Lan", "tier": "main", "notes": "nhạy bén"}
    )
    c2 = create_character(conn, book_id, {"name": "Khoa"})
    c3_del = create_character(conn, book_id, {"name": "Người đã xóa"})
    delete_character(conn, int(c3_del["id"]))

    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "pre_modern",
            "world_rule_mode": "mundane_realistic",
            "narrative_pov": "third_limited",
            "pov_character_id": int(c1["id"]),
        },
    )

    t1 = create_plot_thread(
        conn,
        book_id,
        {"title": "Bức thư mật", "content": "Tìm tác giả bức thư", "status": "active"},
    )
    t2 = create_plot_thread(
        conn,
        book_id,
        {"title": "Chuyến đi huyện", "status": "planned"},
    )
    create_plot_thread(
        conn,
        book_id,
        {"title": "Tuyến đã xong", "status": "done"},
    )

    ch1 = create_chapter(conn, book_id, "Mưa đầu mùa")
    update_chapter_story_days(conn, int(ch1["id"]), 4, 5)
    conn.execute("UPDATE chapter SET summary = ? WHERE id = ?", ("Lan nhặt được mảnh thư.", int(ch1["id"])))
    conn.commit()
    create_calendar_mark(conn, book_id, {"story_day": 5, "label": "tiết Thanh Minh"})

    ch2 = create_chapter(conn, book_id, "Dấu triện lạ")
    update_chapter_context(
        conn,
        int(ch2["id"]),
        {"location": "Gian bếp", "present_character_ids": [int(c1["id"]), int(c2["id"])]},
    )

    create_fixed_fact(conn, book_id, "Triều đại trong truyện là hư cấu hoàn toàn.")
    create_lore_entry(
        conn,
        book_id,
        {"title": "Ấn tín cũ", "content": "Triện son khắc hoa sen", "always_include": True},
    )

    return conn, {
        "book_id": book_id,
        "c1_id": int(c1["id"]),
        "c2_id": int(c2["id"]),
        "c3_del_id": int(c3_del["id"]),
        "t1_id": int(t1["id"]),
        "t2_id": int(t2["id"]),
        "ch1_id": int(ch1["id"]),
        "ch2_id": int(ch2["id"]),
    }


def test_outline_prompts_and_toml_data_verbatim():
    """Mục 1: Lời dặn outline bản 8, setting_clauses.toml (5+5+5 trục, bảng ghép và 5 điều đặc biệt)."""
    outline_text, outline_ver = load_prompt_file("outline.md")
    assert outline_ver == 8
    assert outline_text.startswith("Bạn là người lập dàn ý cho chương tiếp theo của một tiểu thuyết dài đang viết dở.")
    assert outline_text.endswith("}")

    clauses_raw, clauses_ver = load_prompt_file("setting_clauses.toml")
    assert clauses_ver == 2
    clauses = tomllib.loads(clauses_raw)
    assert len(clauses["cultural_sphere"]) == 5
    assert len(clauses["temporal_era"]) == 5
    assert len(clauses["world_rule_mode"]) == 5
    assert list(clauses["story_elements"]) == list(VALID_STORY_ELEMENTS)
    assert len(clauses["combined"]) == 4
    assert "setting_clauses" not in clauses


def test_build_setting_clauses_variants_and_negatives():
    """Mục 2: build_setting_clauses ghép đúng thứ tự, bỏ trục trống, mệnh đề riêng đúng cặp."""
    vn_medieval = build_setting_clauses(
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "pre_modern",
            "world_rule_mode": "mundane_realistic",
        }
    )
    parts = vn_medieval.split(". ")
    assert vn_medieval.startswith("Người trong truyện sống theo nếp Việt Nam.")
    assert "Truyện diễn ra thời xưa." in vn_medieval
    assert "Thế giới vận hành như đời thật, không có phép màu." in vn_medieval
    assert "Đây là Việt Nam xưa hư cấu:" in vn_medieval
    assert "Q98" not in vn_medieval
    assert "Q114" not in vn_medieval
    assert parts[-1].endswith("có thật.")

    ea_ancient = build_setting_clauses(
        {
            "cultural_sphere": "east_asian_sinosphere",
            "temporal_era": "pre_modern",
            "world_rule_mode": None,
        }
    )
    assert "Được dùng xưng hô Hán Việt quen thuộc của truyện cổ trang" in ea_ancient

    western_modern = build_setting_clauses(
        {
            "cultural_sphere": "western_euro_american",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        }
    )
    assert "Hán Việt" not in western_modern
    assert "Việt Nam xưa" not in western_modern

    partial = build_setting_clauses(
        {
            "cultural_sphere": None,
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "unknown_value",
        }
    )
    assert partial == (
        "Truyện diễn ra thời nay. Người ta đi lại, làm việc và nói năng như đời thường hiện đại. "
        "Nếu phần thiết lập ghi rõ năm nào thì đồ vật, giá cả và cách liên lạc phải đúng với năm ấy."
    )
    assert build_setting_clauses({}) == ""


def test_check_outline_k5_shape_counts_tags_prose_limit_and_fuzz():
    """Mục 4: Kiểm K5 khuôn, số cảnh, số nhịp, nhãn hoàn cảnh, 2500 ký tự và ≥ 2000 JSON ngẫu nhiên."""
    known = {"C-1", "C-2", "T-1"}
    base = _make_outline_2x4()
    assert check_outline(base, known) == []

    # Khóa thừa -> qua
    with_extra = copy.deepcopy(base)
    with_extra["extra_note"] = 123
    with_extra["scenes"][0]["extra_scene"] = True
    assert check_outline(with_extra, known) == []

    # 2 và 4 cảnh qua; 1 và 5 cảnh bị chặn
    o_1s = copy.deepcopy(base)
    o_1s["scenes"] = o_1s["scenes"][:1]
    assert check_outline(o_1s, known) == [
        {"code": "K5", "message": "Chương phải có 2–4 cảnh, đang có 1."}
    ]

    o_4s = copy.deepcopy(base)
    s3 = copy.deepcopy(base["scenes"][0])
    s3["scene_index"] = 3
    s4 = copy.deepcopy(base["scenes"][1])
    s4["scene_index"] = 4
    o_4s["scenes"].extend([s3, s4])
    assert check_outline(o_4s, known) == []

    o_5s = copy.deepcopy(o_4s)
    s5 = copy.deepcopy(base["scenes"][0])
    s5["scene_index"] = 5
    o_5s["scenes"].append(s5)
    assert check_outline(o_5s, known) == [
        {"code": "K5", "message": "Chương phải có 2–4 cảnh, đang có 5."}
    ]

    # Nhịp: 2 và 5 qua; 1 và 6 bị chặn
    o_1b = copy.deepcopy(base)
    o_1b["scenes"][0]["beats"] = o_1b["scenes"][0]["beats"][:1]
    assert check_outline(o_1b, known) == [
        {"code": "K5", "message": "Cảnh 1 phải có 2–5 nhịp, đang có 1."}
    ]
    o_5b = copy.deepcopy(base)
    o_5b["scenes"][0]["beats"].append(copy.deepcopy(o_5b["scenes"][0]["beats"][-1]))
    assert check_outline(o_5b, known) == []
    o_6b = copy.deepcopy(o_5b)
    o_6b["scenes"][0]["beats"].append(copy.deepcopy(o_5b["scenes"][0]["beats"][-1]))
    assert check_outline(o_6b, known) == [
        {"code": "K5", "message": "Cảnh 1 phải có 2–5 nhịp, đang có 6."}
    ]

    # Phần chữ 2501, 5001 và 20000 đều qua (không còn lỗi K5 độ dài)
    o_long = _make_outline_2x4()
    for sc in o_long["scenes"]:
        sc["location"] = ""
        sc["purpose"] = ""
        for bt in sc["beats"]:
            bt["setup"] = ""
            bt["because"] = ""
            bt["threads"] = []
            bt["mode"] = "open"
            bt["outcome"] = None
    o_long["time_plan"]["note"] = ""
    o_long["ends_on"] = {"kind": "", "text": ""}
    o_long["recall_queries"] = []
    for length in (2501, 5001, 20000):
        o_len = copy.deepcopy(o_long)
        o_len["chapter_goal"] = "a" * length
        assert check_outline(o_len, known) == []

    # Lỗi khuôn
    no_tp = copy.deepcopy(base)
    del no_tp["time_plan"]
    assert check_outline(no_tp, known) == [
        {"code": "K5", "message": "Dàn ý sai khuôn: thiếu trường 'time_plan'."}
    ]

    bool_gap = copy.deepcopy(base)
    bool_gap["time_plan"]["gap_days"] = True
    assert check_outline(bool_gap, known) == [
        {"code": "K5", "message": "Dàn ý sai khuôn: 'time_plan.gap_days' phải là số nguyên từ 0."}
    ]

    zero_fb = copy.deepcopy(base)
    zero_fb["scenes"][0]["flashback_day"] = 0
    assert check_outline(zero_fb, known) == []

    bad_fb = copy.deepcopy(base)
    bad_fb["scenes"][0]["flashback_day"] = 1.5
    assert check_outline(bad_fb, known) == [
        {
            "code": "K5",
            "message": "Dàn ý sai khuôn: 'scenes[1].flashback_day' phải là số nguyên hoặc null.",
        }
    ]

    bad_tod = copy.deepcopy(base)
    bad_tod["scenes"][0]["time_of_day"] = "dawn"
    assert check_outline(bad_tod, known) == [
        {
            "code": "K5",
            "message": "Dàn ý sai khuôn: 'scenes[1].time_of_day' phải là một buổi: morning, noon, afternoon, evening, night.",
        }
    ]

    dup_nc = copy.deepcopy(base)
    dup_nc["proposals"]["new_characters"] = ["Bà Ba", {"name": "bà ba"}]
    assert check_outline(dup_nc, known) == [
        {"code": "K5", "message": "Dàn ý sai khuôn: tên nhân vật mới 'bà ba' bị trùng."}
    ]

    # Fuzz >= 2000 giá trị JSON ngẫu nhiên -> không bao giờ ném lỗi
    rng = random.Random(42026)
    keys_pool = [
        "chapter_goal",
        "time_plan",
        "gap_days",
        "certainty",
        "note",
        "scenes",
        "scene_index",
        "day_offset",
        "flashback_day",
        "time_of_day",
        "location",
        "pov",
        "present",
        "purpose",
        "beats",
        "mode",
        "setup",
        "wants",
        "who",
        "want",
        "outcome",
        "aim",
        "actors",
        "because",
        "threads",
        "debt_actions",
        "reveals",
        "relies_on",
        "ends_on",
        "kind",
        "recall_queries",
        "proposals",
        "new_characters",
        "new_threads",
        "new_debts",
        "new_facts",
        "closes_act",
        "name",
        "to",
        "character",
    ]

    def _rand_val(depth: int) -> Any:
        kind = rng.randint(0, 7 if depth < 3 else 5)
        if kind == 0:
            return None
        if kind == 1:
            return rng.choice([True, False])
        if kind == 2:
            return rng.choice([-1, 0, 1, 5])
        if kind == 3:
            return rng.choice([1.5, -0.5])
        if kind == 4:
            return rng.choice(["", "C-1", "dawn", "exact", "  ", "Lan"])
        if kind == 5:
            return [_rand_val(depth + 1) for _ in range(rng.randint(0, 3))]
        return {
            rng.choice(keys_pool): _rand_val(depth + 1)
            for _ in range(rng.randint(0, 5))
        }

    for i in range(2100):
        if i < 500:
            candidate = copy.deepcopy(base)
            # Đột biến ngẫu nhiên vào một nhánh bên trong khuôn dàn ý
            target = candidate["scenes"][rng.randint(0, 1)]
            k = rng.choice(list(target.keys()))
            target[k] = _rand_val(1)
        else:
            candidate = _rand_val(0)
        res = check_outline(candidate, known)
        assert isinstance(res, list)
        assert all(isinstance(err, dict) and "code" in err and "message" in err for err in res)


def test_check_outline_k1_and_k2_rules():
    """Mục 5: Kiểm K1 (id thật, đã xóa, tuyến, thiếu tiền tố, tên mới, nợ/sự thật) và K2 (present)."""
    known = {"C-1", "C-2", "T-1"}  # C-3 đã xóa, T-2 done nên không nằm trong known

    # C-999 / nhân vật đã xóa / thiếu tiền tố / tuyến done bị bắt ở K1
    bad_ids = _make_outline_2x4(char_ref="C-999", other_ref="C-3", thread_ref="T-2")
    errs = check_outline(bad_ids, known)
    msgs = [e["message"] for e in errs]
    assert all(e["code"] == "K1" for e in errs)
    assert any("'C-999' ở pov không phải nhân vật có thật" in m for m in msgs)
    assert any("'C-3' ở present không phải nhân vật có thật" in m for m in msgs)
    assert any("tuyến 'T-2' không có thật." in m for m in msgs)

    # Từ GĐ5 5.10 (B4): chuỗi số trần "1" được giải thành "C-1" nếu nằm trong known;
    # còn số trần "999" không có trong known vẫn bị bắt ở K1
    bare_valid = _make_outline_2x4(char_ref="1", other_ref="C-2")
    assert check_outline(bare_valid, known) == []
    bare_unknown = _make_outline_2x4(char_ref="999", other_ref="C-2")
    errs_np = check_outline(bare_unknown, known | {"999"})
    assert any(
        e["code"] == "K1" and "'C-999' ở pov không phải nhân vật có thật" in e["message"]
        for e in errs_np
    )

    # Tên mới đã khai ở present và actors qua; chưa khai bị bắt
    with_new = _make_outline_2x4()
    with_new["proposals"]["new_characters"] = [{"name": "Bà Ba", "note": "hàng xóm"}]
    with_new["scenes"][0]["present"].append("Bà Ba")
    with_new["scenes"][0]["beats"][1]["actors"].append("Bà Ba")
    assert check_outline(with_new, known) == []

    unlisted_new = _make_outline_2x4()
    unlisted_new["scenes"][0]["present"].append("Người lạ")
    unlisted_new["scenes"][0]["beats"][0]["actors"].append("Người lạ")
    errs_un = check_outline(unlisted_new, known)
    assert any(
        e["code"] == "K1"
        and "'Người lạ' ở present không phải nhân vật có thật, cũng không phải tên đã khai ở proposals.new_characters."
        in e["message"]
        for e in errs_un
    )

    # debt_actions / reveals / relies_on dùng D-/F- không có trong known_ids bị chặn K1;
    # có trong known_ids hoặc proposals.new_facts thì qua, không còn cảnh báo tạm K1
    has_pending_fields = _make_outline_2x4()
    has_pending_fields["scenes"][0]["beats"][0]["debt_actions"] = [{"debt_id": "D-1", "action": "hint"}]
    has_pending_fields["scenes"][0]["beats"][1]["reveals"] = [{"fact_id": "F-1", "to": ["C-1"]}]
    has_pending_fields["scenes"][0]["beats"][2]["relies_on"] = [{"character": "C-2", "fact_id": "F-2"}]
    errs_pf = check_outline(has_pending_fields, known)
    assert any(e["code"] == "K1" and "nợ truyện 'D-1' không có hoặc đã đóng." in e["message"] for e in errs_pf)
    assert any(e["code"] == "K1" and "sự thật 'F-1' không có thật" in e["message"] for e in errs_pf)
    assert any(e["code"] == "K1" and "sự thật 'F-2' không có thật" in e["message"] for e in errs_pf)
    assert check_outline(has_pending_fields, known | {"D-1", "F-1", "F-2"}) == []
    assert [w for w in check_outline_warnings(has_pending_fields) if w["code"] == "K1"] == []

    # K2: actors / tên mới ngoài present bị bắt
    o_k2 = _make_outline_2x4()
    o_k2["scenes"][1]["present"] = ["C-1"]  # bỏ C-2 khỏi present của cảnh 2
    errs_k2 = check_outline(o_k2, known)
    assert any(
        e["code"] == "K2" and "Cảnh 2, nhịp 1: 'C-2' ở actors không có trong present của cảnh." == e["message"]
        for e in errs_k2
    )

    o_k2_new = _make_outline_2x4()
    o_k2_new["proposals"]["new_characters"] = ["Bà Ba"]
    o_k2_new["scenes"][0]["beats"][0]["actors"].append("Bà Ba")  # chưa có trong present
    errs_k2_new = check_outline(o_k2_new, known)
    assert errs_k2_new == [
        {
            "code": "K2",
            "message": "Cảnh 1, nhịp 1: 'Bà Ba' ở actors không có trong present của cảnh.",
        }
    ]


def test_render_outline_text_and_build_outline_input(tmp_path: Path):
    """Mục 6 & 7: render_outline_text đúng khuôn, build_outline_input và nạp vào build_context_pack(role='draft')."""
    conn, info = _seed_rich_book(tmp_path)
    try:
        c3 = create_character(conn, info["book_id"], {"name": "Minh"})
        c1_id = info["c1_id"]
        c2_id = info["c2_id"]
        c3_id = int(c3["id"])
        create_address_term(
            conn,
            info["book_id"],
            {
                "speaker_character_id": c1_id,
                "listener_character_id": c2_id,
                "self_term": "tôi",
                "listener_term": "anh",
            },
        )

        outline = _make_outline_2x4(
            char_ref=f"C-{c1_id}",
            other_ref=f"C-{c2_id}",
            thread_ref=f"T-{info['t1_id']}",
        )
        outline["proposals"]["new_characters"] = ["Bà Ba"]
        outline["scenes"][0]["flashback_day"] = 2
        outline["scenes"][0]["present"].extend([f"C-{c3_id}", "Bà Ba"])
        # Nhịp 1 cảnh 1 đã có because="", thêm 3 diễn viên + Bà Ba để kiểm 3 cặp & bỏ qua tên mới
        outline["scenes"][0]["beats"][0]["actors"] = [
            f"C-{c3_id}",
            f"C-{c1_id}",
            f"C-{c2_id}",
            "Bà Ba",
        ]

        rendered = render_outline_text(outline, 7)
        lines = rendered.splitlines()
        assert lines[0] == "DÀN Ý CHƯƠNG 7"
        assert lines[1] == "CẢNH 1 — Gian bếp, buổi sáng; hồi tưởng. Để: Mở đầu bằng cuộc dò hỏi kín."
        assert lines[2] == "  Nhịp 1 (cốt truyện): Lan đặt chén trà lên bàn. Kết quả: Khoa tránh ánh mắt"
        assert "Vì:" not in lines[2]
        assert lines[-1] == "Kết chương: hình ảnh — Dấu triện đỏ nhòe nước mưa trên tay Lan."
        assert "C-" not in rendered
        assert "T-" not in rendered

        oi = build_outline_input(outline, 7)
        assert oi["text"] == rendered
        expected_pairs = sorted(
            [
                sorted([c1_id, c2_id]),
                sorted([c1_id, c3_id]),
                sorted([c2_id, c3_id]),
            ]
        )
        assert oi["speaking_pairs"] == expected_pairs
        assert "situations" not in oi

        draft_pack = build_context_pack(conn, info["ch2_id"], "draft", outline=oi)
        assert "## Dàn ý đã duyệt" in draft_pack["text"]
        assert "Lan xưng tôi, gọi anh" in draft_pack["text"]
    finally:
        conn.close()


def test_outline_context_pack_sections_trimming_and_draft_isolation(tmp_path: Path):
    """Mục 8: Gói outline đủ 10 section, C-/T-, định hướng cuối, cắt đúng thứ tự và ContextBudgetError; draft không có C-/T-."""
    conn, info = _seed_rich_book(tmp_path)
    try:
        save_chapter_content(conn, info["ch1_id"], "Nội dung chương 1.")
        save_chapter_content(conn, info["ch2_id"], "Nội dung chương 2.")
        ch3 = create_chapter(conn, info["book_id"], "Đêm sương")
        conn.execute("UPDATE chapter SET summary = ? WHERE id = ?", ("Tóm tắt chương 2 dài vừa.", info["ch2_id"]))
        ch0 = create_chapter(conn, info["book_id"], "Chương 0")
        conn.execute("UPDATE chapter SET number = 0, summary = ? WHERE id = ?", ("Tóm tắt cũ nhất chương 0.", ch0["id"]))
        conn.commit()

        # Thêm thêm nhân vật phụ để kiểm thứ tự và cắt
        extra_chars = [
            create_character(conn, info["book_id"], {"name": f"Nhân vật phụ {i}", "notes": "n", "core_json": {"identity": "X" * 80}})
            for i in range(1, 5)
        ]
        # Thêm sổ thiết lập thứ 2 (always_include)
        create_lore_entry(
            conn,
            info["book_id"],
            {"title": "Luật lệ bến đò", "content": "Y" * 120, "always_include": True},
        )
        # Bối cảnh ch3 có mặt extra_chars[0] -> đứng sau POV (Lan), trước Khoa/nhân vật khác
        update_chapter_context(
            conn,
            int(ch3["id"]),
            {"present_character_ids": [int(extra_chars[0]["id"])]},
        )

        # Chương đầu tiên (ch0 ở number=0) -> Đây là chương đầu tiên
        pack_first = build_context_pack(conn, int(ch0["id"]), "outline")
        assert "- Đây là chương đầu tiên." in pack_first["text"]

        # Chương 2 sau chương 1 (có ngày 4-5 + mốc lịch ở 5 -> kết thúc ở ngày 5, tiết Thanh Minh)
        pack_ch2 = build_context_pack(conn, info["ch2_id"], "outline")
        assert "- Chương trước kết thúc ở: ngày 5, tiết Thanh Minh" in pack_ch2["text"]

        # Chương 3 sau chương 2 (chương 2 chưa rõ ngày truyện)
        nfd_dir = unicodedata.normalize("NFD", "  Đẩy câu chuyện lên huyện.  ")
        full = build_context_pack(conn, int(ch3["id"]), "outline", direction=nfd_dir)
        assert [s["section"] for s in full["sections"]] == [
            "plot_density",
            "setting_clauses",
            "fixed_facts",
            "narrative_pov",
            "lore_entries",
            "lore_index",
            "previous_arc_summary",
            "plot_position",
            "current_arc_summary",
            "chapter_one_lines",
            "chapter_summaries",
            "plot_threads",
            "foreshadows",
            "characters",
            "main_pair_attitudes",
            "story_facts",
            "now",
            "parallel_scene",
            "direction",
        ]
        assert full["sections"][-1]["chars"] > 0
        assert full["text"].endswith("## Định hướng của tác giả\nĐẩy câu chuyện lên huyện.")
        assert "## Chương trước chưa rõ ngày truyện." not in full["text"]
        assert "- Chương trước chưa rõ ngày truyện." in full["text"]
        assert "## Xưng hô" not in full["text"]
        assert "## Sự kiện gần" not in full["text"]
        assert "## Phục bút cần nhớ" not in full["text"]
        assert f"- T-{info['t1_id']} Bức thư mật (đang chạy, tuyến phụ, độ nặng vừa): Tìm tác giả bức thư" in full["text"]
        assert f"- T-{info['t2_id']} Chuyến đi huyện (dự định, tuyến phụ, độ nặng vừa)" in full["text"]
        assert "Tuyến đã xong" not in full["text"]

        # Kiểm thứ tự nhân vật: POV (Lan) -> có mặt (extra_chars[0]) -> còn lại theo id tăng
        char_block = full["text"].split("## Nhân vật\n", 1)[1].split("\n\n", 1)[0].splitlines()
        assert char_block[0].startswith(f"- C-{info['c1_id']} Lan")
        assert char_block[1].startswith(f"- C-{extra_chars[0]['id']} Nhân vật phụ 1")

        # Vai draft không có chuỗi C- hay T-
        draft_pack = build_context_pack(conn, int(ch3["id"]), "draft")
        assert "C-" not in draft_pack["text"]
        assert "T-" not in draft_pack["text"]

        # Giảm ngân sách từng bước -> cắt nhân vật từ cuối (trừ POV), rồi tóm tắt cũ nhất, rồi sổ thiết lập
        full_d = build_context_pack(conn, int(ch3["id"]), "outline", direction="d")
        char_block_d = full_d["text"].split("## Nhân vật\n", 1)[1].split("\n\n", 1)[0].splitlines()
        b_drop_chars_only = full_d["total_chars"] - len(char_block_d[-1])
        p_chars = build_context_pack(conn, int(ch3["id"]), "outline", budget_chars=b_drop_chars_only, direction="d")
        assert len(p_chars["text"]) <= b_drop_chars_only
        sec_c = {s["section"]: s for s in p_chars["sections"]}
        assert sec_c["characters"]["truncated"] is True
        assert sec_c["characters"]["dropped_items"] >= 1
        assert f"C-{info['c1_id']} Lan" in p_chars["text"]  # POV không bao giờ bị bỏ

        # Ngân sách bỏ hết nhân vật phụ (giữ POV) và cắt tóm tắt cũ nhất (Chương 0) trước Chương 2
        dropped_chars_len = sum(len(line) + 1 for line in char_block_d[1:])
        p_sum = build_context_pack(
            conn,
            int(ch3["id"]),
            "outline",
            budget_chars=full_d["total_chars"] - dropped_chars_len - 5,
            direction="d",
        )
        sec_s = {s["section"]: s for s in p_sum["sections"]}
        assert sec_s["characters"]["truncated"] is True
        assert f"C-{info['c1_id']} Lan" in p_sum["text"]
        assert "Chương 2 (Dấu triện lạ)" in p_sum["text"]
        assert "Chương 0" not in p_sum["text"]
        assert sec_s["chapter_summaries"]["dropped_items"] >= 1
        assert sec_s["lore_entries"]["truncated"] is False

        # Ngân sách nhỏ hơn nữa -> vai outline không ném ContextBudgetError mà báo over_budget=True, bỏ hết tóm tắt, rồi mới cắt bớt sổ thiết lập
        p_min = build_context_pack(conn, int(ch3["id"]), "outline", budget_chars=1, direction="d")
        assert p_min["over_budget"] is True
        req_chars = p_min["total_chars"]
        p_lore = build_context_pack(
            conn,
            int(ch3["id"]),
            "outline",
            budget_chars=req_chars + 60,
            direction="d",
        )
        sec_l = {s["section"]: s for s in p_lore["sections"]}
        assert sec_l["chapter_summaries"]["chars"] == 0
        assert sec_l["chapter_summaries"]["truncated"] is True
        assert sec_l["lore_entries"]["truncated"] is True
        assert sec_l["lore_entries"]["dropped_items"] >= 1
    finally:
        conn.close()


def test_outlining_step_happy_retry_fell_back_and_budget_error(tmp_path: Path):
    """Mục 9: Bước lập dàn ý với MockTransport (đúng, hỏng JSON, K2 retry prompt, K5 fallback, lỗi khuôn 2 lần, vượt ngân sách)."""
    conn, info = _seed_rich_book(tmp_path)
    try:
        book_id = info["book_id"]
        ch2_id = info["ch2_id"]
        valid = _make_outline_2x4(
            char_ref=f"C-{info['c1_id']}",
            other_ref=f"C-{info['c2_id']}",
            thread_ref=f"T-{info['t1_id']}",
        )
        valid_str = json.dumps(valid, ensure_ascii=False)

        update_preset(conn, book_id, {"extra_role_prompts": {"outline": "LỜI DẶN BỔ SUNG"}})

        # (a) JSON đúng ngay lần 1 -> 1 lần gọi, passed, prompt_version gồm 4 file
        t1, rec1 = _make_queued_transport([{"content": valid_str}])
        run1 = create_writing_run(conn, ch2_id, "Tìm phong bì", config=_TEST_AI_CONFIG, transport=t1)
        assert run1["status"] == "awaiting_outline_approval"
        assert len(rec1) == 1
        prompt_sent = rec1[0]["messages"][0]["content"]
        assert len(prompt_sent) <= 110000
        assert prompt_sent.startswith("Bạn là người lập dàn ý cho chương tiếp theo của một tiểu thuyết dài đang viết dở.")
        assert prompt_sent.index("LỜI DẶN BỔ SUNG") > prompt_sent.index("TRẢ VỀ JSON")
        assert prompt_sent.endswith("## Định hướng của tác giả\nTìm phong bì")
        step1 = [s for s in list_writing_steps(conn, chapter_id=ch2_id) if s["writing_run_id"] == run1["id"]][0]
        assert len(step1["gate_results_json"]) == 1
        assert step1["gate_results_json"][0]["gate"] == "outline"
        assert step1["gate_results_json"][0]["result"] == "passed"
        assert step1["gate_results_json"][0]["errors"] == []
        assert any(w["code"] == "K8" for w in step1["gate_results_json"][0]["warnings"])
        assert step1["prompt_version"] == {
            "outline.md": 8,
            "setting_clauses.toml": 2,
            "character_card.toml": 5,
        }

        # Đưa lượt 1 về error để tạo lượt mới trên cùng chương
        conn.execute("UPDATE writing_run SET status = 'error', failed_status = 'outlining' WHERE id = ?", (run1["id"],))
        conn.commit()

        # (b) Lần 1 hỏng JSON, lần 2 đúng -> 2 lần gọi
        t2, rec2 = _make_queued_transport([{"content": "{khong phai json"}, {"content": valid_str}])
        run2 = create_writing_run(conn, ch2_id, "Thử JSON", config=_TEST_AI_CONFIG, transport=t2)
        assert run2["status"] == "awaiting_outline_approval"
        assert len(rec2) == 2
        steps2 = [s for s in list_writing_steps(conn, chapter_id=ch2_id) if s["writing_run_id"] == run2["id"]]
        assert len(steps2) == 2
        # list_writing_steps trả id DESC
        assert steps2[1]["gate_results_json"][0]["result"] == "retried"
        assert steps2[1]["gate_results_json"][0]["errors"][0]["code"] == "json"
        assert steps2[0]["gate_results_json"][0]["gate"] == "outline"
        assert steps2[0]["gate_results_json"][0]["result"] == "retried"
        assert steps2[0]["gate_results_json"][0]["errors"] == []
        assert any(w["code"] == "K8" for w in steps2[0]["gate_results_json"][0]["warnings"])

        conn.execute("UPDATE writing_run SET status = 'error', failed_status = 'outlining' WHERE id = ?", (run2["id"],))
        conn.commit()

        # (c) Lần 1 lỗi K2, lần 2 đúng -> tin nhắn cuối = _OUTLINE_RETRY_PROMPT + "\n- " + câu K2
        bad_k2 = copy.deepcopy(valid)
        bad_k2["scenes"][1]["present"] = [f"C-{info['c1_id']}"]
        t3, rec3 = _make_queued_transport([{"content": json.dumps(bad_k2, ensure_ascii=False)}, {"content": valid_str}])
        run3 = create_writing_run(conn, ch2_id, "Thử K2", config=_TEST_AI_CONFIG, transport=t3)
        assert run3["status"] == "awaiting_outline_approval"
        assert len(rec3) == 2
        last_msg = rec3[1]["messages"][-1]["content"]
        assert last_msg.startswith(_OUTLINE_RETRY_PROMPT + "\n- Cảnh 2, nhịp 1: ")

        conn.execute("UPDATE writing_run SET status = 'error', failed_status = 'outlining' WHERE id = ?", (run3["id"],))
        conn.commit()

        # (d) Hai lần đều lỗi K5 số lượng (5 cảnh) -> fell_back, vẫn chờ duyệt
        five_scenes = copy.deepcopy(valid)
        for idx in (3, 4, 5):
            sc = copy.deepcopy(valid["scenes"][0])
            sc["scene_index"] = idx
            five_scenes["scenes"].append(sc)
        five_str = json.dumps(five_scenes, ensure_ascii=False)
        t4, rec4 = _make_queued_transport([{"content": five_str}, {"content": five_str}])
        run4 = create_writing_run(conn, ch2_id, "Thử K5 fallback", config=_TEST_AI_CONFIG, transport=t4)
        assert len(rec4) == 2
        assert run4["status"] == "awaiting_outline_approval"
        step4 = [s for s in list_writing_steps(conn, chapter_id=ch2_id) if s["writing_run_id"] == run4["id"]][0]
        assert step4["gate_results_json"][0]["result"] == "fell_back"

        conn.execute("UPDATE writing_run SET status = 'error', failed_status = 'outlining' WHERE id = ?", (run4["id"],))
        conn.commit()

        # (e) Hai lần sai khuôn -> error ở outlining + resume gọi lại AI
        bad_shape = {"chapter_goal": "thiếu scenes"}
        t5, rec5 = _make_queued_transport([{"content": json.dumps(bad_shape)}, {"content": json.dumps(bad_shape)}])
        run5 = create_writing_run(conn, ch2_id, "Thử hỏng khuôn", config=_TEST_AI_CONFIG, transport=t5)
        assert len(rec5) == 2
        assert run5["status"] == "error"
        assert run5["failed_status"] == "outlining"
        assert run5["error"] == "Dàn ý sai khuôn sau hai lần. Bấm Chạy tiếp để lập lại." or run5["error"] == "AI chưa trả được dàn ý đúng khuôn sau hai lần. Bấm Chạy tiếp để lập lại."
        assert run5["error"] == "AI chưa trả được dàn ý đúng khuôn sau hai lần. Bấm Chạy tiếp để lập lại."

        t5_res, rec5_res = _make_queued_transport([{"content": valid_str}])
        resumed5 = resume_writing_run(conn, run5["id"], config=_TEST_AI_CONFIG, transport=t5_res)
        assert len(rec5_res) == 1
        assert resumed5["status"] == "awaiting_outline_approval"

        conn.execute("UPDATE writing_run SET status = 'error', failed_status = 'outlining' WHERE id = ?", (run5["id"],))
        conn.commit()

        # (f) Ngân sách preset rất nhỏ -> vai outline không ném ContextBudgetError, vẫn chạy và ghi over_budget=True
        update_preset(conn, book_id, {"context_budget_chars": {"outline": 2000}})
        t6, rec6 = _make_queued_transport([{"content": valid_str}])
        run6 = create_writing_run(conn, ch2_id, "Ngân sách nhỏ", config=_TEST_AI_CONFIG, transport=t6)
        assert len(rec6) == 1
        assert run6["status"] == "awaiting_outline_approval"
        step6 = [s for s in list_writing_steps(conn, chapter_id=ch2_id) if s["writing_run_id"] == run6["id"]][0]
        assert step6["gate_results_json"][0]["over_budget"] is True
    finally:
        conn.close()


def test_approve_outline_chapter_plan_new_characters_and_purge(tmp_path: Path):
    """Mục 10 & 11: Duyệt, chapter_plan (ghi đè giữ created_at), nhận/bỏ nhân vật mới, rollback khi lỗi, purge."""
    conn, info = _seed_rich_book(tmp_path)
    try:
        ch2_id = info["ch2_id"]
        book_id = info["book_id"]
        update_preset(conn, book_id, {"brief_enabled": False, "auto_refine": False})
        cur_profile = {
            k: v for k, v in get_setting_profile(conn, book_id).items() if k != "book_id"
        }
        update_setting_profile(conn, book_id, {**cur_profile, "pov_character_id": None})
        assert get_chapter_plan(conn, ch2_id) is None
        with pytest.raises(LookupError):
            get_chapter_plan(conn, 9999)

        base = _make_outline_2x4(
            char_ref=f"C-{info['c1_id']}",
            other_ref=f"C-{info['c2_id']}",
            thread_ref=f"T-{info['t1_id']}",
        )
        base["proposals"]["new_characters"] = [
            {"name": unicodedata.normalize("NFD", "Bà Ba"), "note": "Chủ quán trà"},
            "Ông Tư",
        ]
        base["scenes"][0]["pov"] = "Bà Ba"
        base["scenes"][0]["present"].extend(["Bà Ba", "Ông Tư"])
        base["scenes"][0]["beats"][0]["actors"] = ["Bà Ba", "Ông Tư"]

        t, _ = _make_queued_transport(
            [
                {"content": json.dumps(base, ensure_ascii=False)},
                {"content": "Nội dung chương 2 mẫu."},
            ]
        )
        run1 = create_writing_run(conn, ch2_id, "Hướng 1", config=_TEST_AI_CONFIG, transport=t)
        assert run1["status"] == "awaiting_outline_approval"

        # Sai khuôn -> ValueError, lượt vẫn awaiting_outline_approval
        with pytest.raises(ValueError):
            approve_outline(conn, run1["id"], {"chapter_goal": "thiếu"}, config=_TEST_AI_CONFIG, transport=t)
        assert get_writing_run(conn, run1["id"])["status"] == "awaiting_outline_approval"

        # Tên nhận không có trong đề xuất -> ValueError, không đổi DB
        with pytest.raises(ValueError, match="Tên nhân vật mới không có trong đề xuất: 'Không Có'."):
            approve_outline(conn, run1["id"], base, accepted_new_characters=["Không Có"], config=_TEST_AI_CONFIG, transport=t)
        assert len(list_characters(conn, book_id)) == 2
        assert get_chapter_plan(conn, ch2_id) is None

        # Nhận cả hai người mới, kể cả người trùng tên, trên bản sao riêng.
        import sqlite3
        dup_test_outline = copy.deepcopy(base)
        dup_test_outline["proposals"]["new_characters"] = ["Bà Ba", "lan"]
        duplicate = sqlite3.connect(":memory:")
        duplicate.row_factory = sqlite3.Row
        conn.backup(duplicate)
        try:
            approve_outline(
                duplicate,
                run1["id"],
                dup_test_outline,
                accepted_new_characters=["Bà Ba", "lan"],
                config=_TEST_AI_CONFIG,
                transport=_make_queued_transport([])[0],
            )
            assert [c["name"] for c in list_characters(duplicate, book_id)] == ["Lan", "Khoa", "Bà Ba", "lan"]
            assert get_chapter_plan(duplicate, ch2_id) is not None
            assert not duplicate.execute("SELECT 1 FROM author_edit").fetchone()
        finally:
            duplicate.close()
        assert [c["name"] for c in list_characters(conn, book_id)] == ["Lan", "Khoa"]
        assert get_chapter_plan(conn, ch2_id) is None
        assert get_writing_run(conn, run1["id"])["status"] == "awaiting_outline_approval"

        # Nhận 1 trong 2 nhân vật mới ("Bà Ba", bỏ qua "Ông Tư") -> chạy qua drafting, dừng ở summarizing
        done1 = approve_outline(
            conn,
            run1["id"],
            base,
            accepted_new_characters=["Bà Ba", "Bà Ba"],
            config=_TEST_AI_CONFIG,
            transport=t,
        )
        assert done1["status"] == "error"
        assert done1["failed_status"] == "summarizing"
        assert "Hết câu trả lời trong hàng đợi MockTransport" in str(done1["error"])

        chars_after = list_characters(conn, book_id)
        assert len(chars_after) == 3
        ba_ba = [c for c in chars_after if c["name"] == "Bà Ba"][0]
        assert ba_ba["notes"] == "Chủ quán trà"

        plan1 = get_chapter_plan(conn, ch2_id)
        assert plan1 is not None
        assert isinstance(plan1["brief_json"], dict)
        assert isinstance(plan1["brief_text"], str) and plan1["brief_text"]
        ba_ref = f"C-{ba_ba['id']}"
        assert plan1["outline_json"]["scenes"][0]["pov"] == ba_ref
        assert ba_ref in plan1["outline_json"]["scenes"][0]["present"]
        assert "Ông Tư" in plan1["outline_json"]["scenes"][0]["present"]
        assert "Ông Tư" in plan1["outline_json"]["scenes"][0]["beats"][0]["actors"]
        assert unicodedata.is_normalized("NFC", plan1["outline_json"]["proposals"]["new_characters"][0]["name"])
        # build_outline_input vẫn chạy mượt và tự bỏ qua "Ông Tư"
        oi = build_outline_input(plan1["outline_json"], 2)
        assert oi["speaking_pairs"] == [[1, 2]]  # nhịp 1 có C-<ba_ba> và "Ông Tư" bị bỏ qua; các nhịp còn lại giữ [1, 2]

        # Duyệt lượt không ở awaiting_outline_approval -> WritingRunStateError kể cả dàn ý sai khuôn
        with pytest.raises(WritingRunStateError, match="Lượt viết không ở bước chờ duyệt dàn ý."):
            approve_outline(conn, run1["id"], {"x": 1}, config=_TEST_AI_CONFIG)

        # Duyệt lượt thứ hai trên cùng chương -> giữ nguyên created_at, cập nhật outline_json
        conn.execute(
            "UPDATE chapter_plan SET created_at = '2020-01-01T00:00:00+07:00' WHERE chapter_id = ?",
            (ch2_id,),
        )
        conn.commit()
        plan2_outline = _make_outline_2x4(
            char_ref=f"C-{info['c1_id']}",
            other_ref=f"C-{info['c2_id']}",
            thread_ref=f"T-{info['t1_id']}",
        )
        plan2_outline["chapter_goal"] = "Mục tiêu lượt hai."
        t2, _ = _make_queued_transport(
            [
                {"content": json.dumps(plan2_outline, ensure_ascii=False)},
                {"content": "Nội dung chương 2 lượt hai."},
            ]
        )
        run2 = create_writing_run(conn, ch2_id, "Hướng 2", config=_TEST_AI_CONFIG, transport=t2)
        approve_outline(conn, run2["id"], plan2_outline, config=_TEST_AI_CONFIG, transport=t2)

        assert conn.execute("SELECT COUNT(*) FROM chapter_plan WHERE chapter_id = ?", (ch2_id,)).fetchone()[0] == 1
        plan2 = get_chapter_plan(conn, ch2_id)
        assert plan2 is not None
        assert plan2["created_at"] == "2020-01-01T00:00:00+07:00"
        assert plan2["outline_json"]["chapter_goal"] == "Mục tiêu lượt hai."

        # Tạo chapter_plan ở ch1 rồi kiểm purge_chapter và purge_book
        t_ch1, _ = _make_queued_transport(
            [
                {"content": json.dumps(plan2_outline, ensure_ascii=False)},
                {"content": "Nội dung chương 1 mẫu."},
            ]
        )
        run_ch1 = create_writing_run(conn, info["ch1_id"], "Hướng ch1", config=_TEST_AI_CONFIG, transport=t_ch1)
        approve_outline(conn, run_ch1["id"], plan2_outline, config=_TEST_AI_CONFIG, transport=t_ch1)

        purge_chapter(conn, info["ch1_id"])
        assert conn.execute("SELECT COUNT(*) FROM chapter_plan WHERE chapter_id = ?", (info["ch1_id"],)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM chapter_plan WHERE chapter_id = ?", (ch2_id,)).fetchone()[0] == 1
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        delete_book(conn, book_id)
        purge_book(conn, book_id)
        assert conn.execute("SELECT COUNT(*) FROM chapter_plan WHERE chapter_id = ?", (ch2_id,)).fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_outline_context_pack_characters_ledger_and_prev_brief_notes(tmp_path: Path) -> None:
    """P5c & P5d: gói outline dùng sổ mới (main/support/extra, mood/preoccupation, mục tiêu, cắt trọn support) và notes_for_next_outline."""
    conn = open_database(tmp_path / "outline_ledger_notes.db")
    try:
        book_id = int(create_book(conn, "Sách P3")["id"])
        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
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
                    "identity": "Thư ký",
                    "knowledge_voice": "nói khẽ",
                    "inner_nature": "Giữ sổ sạch",
                },
            },
        )
        sup_15 = create_character(
            conn,
            book_id,
            {
                "name": "Phụ Vắng 15",
                "tier": "support",
                "core_json": {"identity": "Vắng đúng 15 chương", "knowledge_voice": "ồn ào"},
            },
        )
        sup_16 = create_character(
            conn,
            book_id,
            {
                "name": "Phụ Vắng 16",
                "tier": "support",
                "core_json": {"identity": "Vắng 16 chương"},
            },
        )
        sup_none = create_character(
            conn,
            book_id,
            {
                "name": "Phụ Mới",
                "tier": "support",
                "core_json": {"identity": "Chưa từng xuất hiện"},
            },
        )
        extra_c = create_character(
            conn,
            book_id,
            {
                "name": "Khách Thoáng Qua",
                "tier": "extra",
                "core_json": {"snapshot": "Người qua đường"},
            },
        )

        # Đặt POV là Lan, last_seen cho các nhân vật phụ tại chương N = 20
        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
                "pov_character_id": lan["id"],
            },
        )
        conn.execute("UPDATE character SET last_seen_chapter_number = 5 WHERE id = ?", (sup_15["id"],))
        conn.execute("UPDATE character SET last_seen_chapter_number = 4 WHERE id = ?", (sup_16["id"],))
        conn.execute("UPDATE character SET last_seen_chapter_number = NULL WHERE id = ?", (sup_none["id"],))
        conn.commit()

        # Tạo chương 1, 2 và chương 20
        ch1 = create_chapter(conn, book_id, "Chương một", number=1)
        save_chapter_content(conn, int(ch1["id"]), "Nội dung chương một.")
        ch2 = create_chapter(conn, book_id, "Chương hai", number=2)
        ch20 = create_chapter(conn, book_id, "Chương hai mươi", number=20)

        # Chương 1 chưa có bản giao -> không có dòng ghi chú
        pack_ch1 = build_context_pack(conn, int(ch1["id"]), "outline")
        assert "Ghi chú cho dàn ý chương này" not in pack_ch1["text"]

        # Chèn brief_json vào chapter_plan của chương 1 để kiểm chương 2
        sample_outline_ch1 = _make_outline_2x4(
            char_ref=f"C-{lan['id']}",
            other_ref=f"C-{sup_15['id']}",
        )
        notes_nfd = unicodedata.normalize("NFD", "  Giữ bí mật chìa khóa.  ")
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, approved_at, created_at) "
            "VALUES (?, ?, ?, '2026-11-17T09:00:00+07:00', '2026-11-17T09:00:00+07:00')",
            (
                int(ch1["id"]),
                json.dumps(sample_outline_ch1, ensure_ascii=False),
                json.dumps(
                    {"notes_for_next_outline": [notes_nfd, "   ", "Cho Phụ Mới nghi ngờ."]},
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()

        pack_ch2 = build_context_pack(conn, int(ch2["id"]), "outline")
        expected_note_block = (
            "Ghi chú cho dàn ý chương này (từ bản giao chương trước):\n"
            "- Giữ bí mật chìa khóa.\n"
            "- Cho Phụ Mới nghi ngờ."
        )
        assert expected_note_block in pack_ch2["text"]

        # Khi chạy lượt viết chương 2 -> input_json bước outline cũng có khối ghi chú đó
        t_ch2, _ = _make_queued_transport(
            [{"content": json.dumps(sample_outline_ch1, ensure_ascii=False)}]
        )
        run_ch2 = create_writing_run(
            conn, int(ch2["id"]), "Tiếp tục", config=_TEST_AI_CONFIG, transport=t_ch2
        )
        steps_ch2 = [
            s
            for s in list_writing_steps(conn, chapter_id=int(ch2["id"]))
            if s["writing_run_id"] == run_ch2["id"]
        ]
        step_ch2 = get_writing_step(conn, steps_ch2[0]["id"])
        assert step_ch2 is not None
        assert expected_note_block in step_ch2["input_json"]["messages"][0]["content"]

        # brief_json hỏng -> không lỗi, không có dòng ghi chú
        conn.execute(
            "UPDATE chapter_plan SET brief_json = '{hong-json' WHERE chapter_id = ?",
            (int(ch1["id"]),),
        )
        conn.commit()
        pack_ch2_bad = build_context_pack(conn, int(ch2["id"]), "outline")
        assert "Ghi chú cho dàn ý chương này" not in pack_ch2_bad["text"]

        # Kiểm mục 8 tại chương 20 (N = 20):
        # 1) mood & preoccupation của main: hợp lệ, đã đóng trước 20, mở ở >= 20, sắp xếp
        st_mood_old = create_state_row(
            conn, book_id, {"subject_character_id": lan["id"], "attr_key": "mood", "value": "Bình tĩnh", "from_chapter_number": 5}
        )
        st_mood_new = create_state_row(
            conn, book_id, {"subject_character_id": lan["id"], "attr_key": "mood", "value": "Cảnh giác", "from_chapter_number": 15}
        )
        st_mood_closed_prev = create_state_row(
            conn, book_id, {"subject_character_id": lan["id"], "attr_key": "mood", "value": "Đã đóng trước 20", "from_chapter_number": 2}
        )
        close_state_row(conn, st_mood_closed_prev["id"], to_chapter_number=19)
        st_mood_closed_future = create_state_row(
            conn, book_id, {"subject_character_id": lan["id"], "attr_key": "mood", "value": "Mở tới chương 20", "from_chapter_number": 15}
        )
        close_state_row(conn, st_mood_closed_future["id"], to_chapter_number=25)
        create_state_row(
            conn, book_id, {"subject_character_id": lan["id"], "attr_key": "mood", "value": "Mở từ chương 20", "from_chapter_number": 20}
        )
        create_state_row(
            conn, book_id, {"subject_character_id": lan["id"], "attr_key": "preoccupation", "value": "Khoản nợ xưởng", "from_chapter_number": 8}
        )
        # state_row của support KHÔNG vào gói outline
        create_state_row(
            conn, book_id, {"subject_character_id": sup_15["id"], "attr_key": "mood", "value": "Tâm trạng phụ", "from_chapter_number": 10}
        )

        # 2) mục tiêu đang mở & đã đóng
        g_lan_open = create_character_goal(conn, lan["id"], {"content": "Tìm sổ gốc", "opened_chapter_number": 5})
        g_lan_closed = create_character_goal(conn, lan["id"], {"content": "Mục tiêu đã xong", "opened_chapter_number": 3})
        close_character_goal(conn, g_lan_closed["id"], status="achieved", closed_chapter_number=19)
        create_character_goal(conn, lan["id"], {"content": "Mục tiêu mở ở chương 20", "opened_chapter_number": 20})
        g_sup_open = create_character_goal(conn, sup_none["id"], {"content": "Mục tiêu của Phụ Mới", "opened_chapter_number": 10})

        pack_ch20 = build_context_pack(conn, int(ch20["id"]), "outline", budget_chars=50000)
        char_block = pack_ch20["text"].split("## Nhân vật\n", 1)[1].split("\n\n", 1)[0]

        assert "ồn ào" not in char_block
        assert "Phụ Vắng 16" not in char_block
        assert "Khách Thoáng Qua" not in char_block
        assert f"- C-{sup_15['id']} Phụ Vắng 15" in char_block
        assert f"- C-{sup_none['id']} Phụ Mới" in char_block
        assert "Tâm trạng phụ" not in char_block

        # Thứ tự mood: from_chapter=15 (id lớn trước id nhỏ) rồi from_chapter=5
        pos_future = char_block.index("  Tâm trạng: Mở tới chương 20")
        pos_new = char_block.index("  Tâm trạng: Cảnh giác")
        pos_old = char_block.index("  Tâm trạng: Bình tĩnh")
        assert pos_future < pos_new < pos_old
        assert "Đã đóng trước 20" not in char_block
        assert "Mở từ chương 20" not in char_block
        assert "  Mối bận tâm: Khoản nợ xưởng" in char_block
        assert f"  Mục tiêu đang theo (G-{g_lan_open['id']}): Tìm sổ gốc" in char_block
        assert "Mục tiêu đã xong" not in char_block
        assert "Mục tiêu mở ở chương 20" not in char_block
        assert f"  Mục tiêu đang theo (G-{g_sup_open['id']}): Mục tiêu của Phụ Mới" in char_block

        # Cắt khi trần nhỏ: Phụ Mới bị bỏ trọn kèm dòng mục tiêu của họ khỏi ## Nhân vật,
        # nhưng vì có mục tiêu đang mở nên vẫn được giữ ở ## Người khác đã có trong truyện; Lan (main) còn.
        tight = len(pack_ch20["text"]) - 10
        trimmed = build_context_pack(conn, int(ch20["id"]), "outline", budget_chars=tight)
        trimmed_char_block = trimmed["text"].split("## Nhân vật\n", 1)[1].split("\n\n", 1)[0]
        assert f"- C-{lan['id']} Lan" in trimmed_char_block
        assert "Phụ Mới" not in trimmed_char_block
        assert "Mục tiêu của Phụ Mới" not in trimmed_char_block
        trimmed_extra_block = trimmed["text"].split("## Người khác đã có trong truyện\n", 1)[1].split("\n\n## ", 1)[0]
        assert f"- C-{sup_none['id']} Phụ Mới" in trimmed_extra_block
        sec_chars = next(s for s in trimmed["sections"] if s["section"] == "characters")
        assert sec_chars["truncated"] is True
        assert sec_chars["dropped_items"] == 1
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# GD7-NV00 — Lời dặn giữa truyện, cảnh báo K12, hai trần mới
# ---------------------------------------------------------------------------


def test_gd7_00_a_style_core_v2_verbatim():
    """a) style_core.md nạp ra bản 2, nội dung khớp 06_SO_TAY_VAN_PHONG.md dòng 19-36 (NFC), còn {so_chu}."""
    core_text, core_ver = load_prompt_file("style_core.md")
    assert core_ver == 2
    assert "{so_chu}" in core_text

    ref_lines = read_design_doc("06_SO_TAY_VAN_PHONG.md").splitlines()
    expected = unicodedata.normalize("NFC", "\n".join(ref_lines[18:36]))
    assert core_text == expected


def test_gd7_00_b_summary_phrases_toml():
    """b) summary_phrases.toml: version 1, đúng 11 cụm theo thứ tự, đều NFC, không trùng."""
    raw, ver = load_prompt_file("summary_phrases.toml")
    assert ver == 1
    parsed = tomllib.loads(raw)
    expected_phrases = [
        "từ đó",
        "kể từ hôm ấy",
        "cuối cùng thì",
        "mọi chuyện đã",
        "một chương mới",
        "khép lại",
        "hiểu ra rằng",
        "nhận ra rằng",
        "một ngày dài",
        "bình yên",
        "nhẹ nhõm",
    ]
    phrases = parsed["summary_phrases"]
    assert phrases == expected_phrases
    assert len(phrases) == 11
    assert all(p == unicodedata.normalize("NFC", p) for p in phrases)
    assert len(set(phrases)) == 11


def test_gd7_00_c_k12_single_phrase_message():
    """c) ends_on.text có cụm 'từ đó' -> đúng một K12 với chữ cảnh báo chuẩn."""
    outline = _make_outline_2x4()
    outline["ends_on"] = {
        "kind": "việc dở",
        "text": "Từ đó, hai người không nhắc lại chuyện cũ nữa.",
    }
    k12 = [w for w in check_outline_warnings(outline, "balanced") if w["code"] == "K12"]
    assert len(k12) == 1
    assert k12[0]["message"] == (
        'Kết chương có cụm kiểu tổng kết: "từ đó". '
        "Nên dừng ở một việc đang diễn ra; chương sau mở tiếp từ đó."
    )


def test_gd7_00_d_k12_negative_normal_ending():
    """d) Ca âm: kết chương bằng hành động đang diễn ra -> không có K12."""
    outline = _make_outline_2x4()
    outline["ends_on"] = {"kind": "hình ảnh", "text": "Lan đặt bát xuống, nhìn ra cửa."}
    k12 = [w for w in check_outline_warnings(outline, "balanced") if w["code"] == "K12"]
    assert k12 == []


def test_gd7_00_e_k12_negative_syllable_boundary():
    """e) Ca âm ranh giới âm tiết: 'từ đóa hồng' không khớp 'từ đó'."""
    outline = _make_outline_2x4()
    outline["ends_on"] = {
        "kind": "hình ảnh",
        "text": "Chi ngắt một cánh từ đóa hồng trên bàn.",
    }
    k12 = [w for w in check_outline_warnings(outline, "balanced") if w["code"] == "K12"]
    assert k12 == []


def test_gd7_00_f_k12_multiple_phrases_file_order():
    """f) Nhiều cụm khớp -> một K12 duy nhất, liệt kê đúng thứ tự trong file."""
    outline = _make_outline_2x4()
    outline["ends_on"] = {
        "kind": "việc dở",
        "text": "Cuối cùng thì mọi chuyện đã khép lại.",
    }
    k12 = [w for w in check_outline_warnings(outline, "balanced") if w["code"] == "K12"]
    assert len(k12) == 1
    assert k12[0]["message"] == (
        'Kết chương có cụm kiểu tổng kết: "cuối cùng thì", "mọi chuyện đã", "khép lại". '
        "Nên dừng ở một việc đang diễn ra; chương sau mở tiếp từ đó."
    )


def test_gd7_00_g_k12_nfd_and_uppercase():
    """g) Chữ NFD viết hoa vẫn khớp K12 sau chuẩn hóa."""
    outline = _make_outline_2x4()
    outline["ends_on"] = {
        "kind": "việc dở",
        "text": unicodedata.normalize("NFD", "KỂ TỪ HÔM ẤY, cô không về nữa."),
    }
    k12 = [w for w in check_outline_warnings(outline, "balanced") if w["code"] == "K12"]
    assert len(k12) == 1
    assert '"kể từ hôm ấy"' in k12[0]["message"]


def test_gd7_00_h_k12_missing_or_non_string_ends_on():
    """h) ends_on thiếu hoặc text không phải chuỗi -> không lỗi, không K12."""
    base = _make_outline_2x4()
    variants: list[dict[str, Any]] = [
        {k: v for k, v in base.items() if k != "ends_on"},
        {**base, "ends_on": None},
        {**base, "ends_on": "Từ đó"},
        {**base, "ends_on": {}},
        {**base, "ends_on": {"kind": "việc dở", "text": None}},
        {**base, "ends_on": {"kind": "việc dở", "text": 123}},
    ]
    for variant in variants:
        k12 = [w for w in check_outline_warnings(variant, "balanced") if w["code"] == "K12"]
        assert k12 == []


def test_gd7_00_i_k12_via_mock_outline_step_no_retry(tmp_path: Path):
    """i) Qua cổng AI giả: dàn ý có 'khép lại' ở ends_on.text -> ghi K12 vào gate_results_json, không gọi lại."""
    conn, info = _seed_rich_book(tmp_path)
    try:
        ch2_id = info["ch2_id"]
        valid = _make_outline_2x4(
            char_ref=f"C-{info['c1_id']}",
            other_ref=f"C-{info['c2_id']}",
            thread_ref=f"T-{info['t1_id']}",
        )
        valid["ends_on"] = {"kind": "việc dở", "text": "Mọi việc coi như đã khép lại."}
        transport, recorded = _make_queued_transport(
            [{"content": json.dumps(valid, ensure_ascii=False)}]
        )
        run = create_writing_run(
            conn, ch2_id, "Tìm phong bì", config=_TEST_AI_CONFIG, transport=transport
        )
        assert run["status"] == "awaiting_outline_approval"
        assert len(recorded) == 1
        step = [
            s
            for s in list_writing_steps(conn, chapter_id=ch2_id)
            if s["writing_run_id"] == run["id"]
        ][0]
        gate = step["gate_results_json"][0]
        assert gate["result"] == "passed"
        assert gate["errors"] == []
        k12 = [w for w in gate["warnings"] if w["code"] == "K12"]
        assert len(k12) == 1
        assert '"khép lại"' in k12[0]["message"]
    finally:
        conn.close()


def test_gd7_00_j_context_budget_defaults_and_effective_preset(tmp_path: Path):
    """j) Trần mặc định summarize=30000, update_state=132000; preset sách chưa ghi đè cho ra hai số đó."""
    assert DEFAULT_CONTEXT_BUDGET_CHARS["summarize"] == 30000
    assert DEFAULT_CONTEXT_BUDGET_CHARS["update_state"] == 132000

    conn = open_database(tmp_path / "budget_defaults.db")
    try:
        book = create_book(conn, "Sách chưa ghi đè preset")
        eff = get_effective_preset(conn, int(book["id"]))
        assert eff["context_budget_chars"]["summarize"] == 30000
        assert eff["context_budget_chars"]["update_state"] == 132000
    finally:
        conn.close()
