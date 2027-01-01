"""Kiểm thử GD7-NV02b (P2–P6): người extra ở gói outline, đổi id/nối trùng tên, cảnh báo K1/K13."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sqlite3
from typing import Any

import httpx

from app.context_pack import build_context_pack
from app.pipeline import (
    approve_outline,
    check_outline,
    create_writing_run,
    get_chapter_plan,
    get_writing_step,
    list_writing_steps,
)
from app.pipeline.outline import check_outline_warnings, normalize_outline_characters
from app.storage import (
    create_book,
    create_chapter,
    open_database,
)
from app.world import create_character, list_characters, update_setting_profile
from tests.beats_helpers import make_beat

_REPO_ROOT = Path(__file__).resolve().parent.parent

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


def _make_queued_transport(
    replies: list[str],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queue = list(replies)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        recorded.append(json.loads(request.content.decode("utf-8")))
        if not queue:
            return httpx.Response(500, json={"error": "Hết câu trả lời trong hàng đợi MockTransport"})
        content = queue.pop(0)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 80},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _make_beat(
    char_ref: str,
    *,
    kind: str = "plot",
    actors: list[str] | None = None,
    debt_actions: list[dict[str, Any]] | None = None,
    reveals: list[dict[str, Any]] | None = None,
    relies_on: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return make_beat(
        "Hai người trao đổi ngắn trước hiên nhà.",
        kind=kind,
        actors=list(actors) if actors is not None else [char_ref],
        because="Cần kiểm chứng thông tin cũ.",
        debt_actions=list(debt_actions) if debt_actions is not None else [],
        reveals=list(reveals) if reveals is not None else [],
        relies_on=list(relies_on) if relies_on is not None else [],
    )


def _make_outline(
    pov_ref: str,
    present: list[str],
    *,
    beats_s1: list[dict[str, Any]] | None = None,
    beats_s2: list[dict[str, Any]] | None = None,
    new_characters: list[Any] | None = None,
) -> dict[str, Any]:
    b1 = beats_s1 if beats_s1 is not None else [_make_beat(pov_ref), _make_beat(pov_ref)]
    b2 = beats_s2 if beats_s2 is not None else [_make_beat(pov_ref), _make_beat(pov_ref)]
    return {
        "chapter_goal": "Làm rõ dấu vết ở đầu ngõ.",
        "time_plan": {"gap_days": 1, "certainty": "exact", "note": "Sáng hôm sau"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Quán nước đầu ngõ",
                "pov": pov_ref,
                "present": list(present),
                "purpose": "Dò hỏi tin cũ.",
                "beats": b1,
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Nhà kho cũ",
                "pov": pov_ref,
                "present": list(present),
                "purpose": "Đối chiếu sổ cũ.",
                "beats": b2,
            },
        ],
        "ends_on": {"kind": "cliffhanger", "text": "Cánh cửa kho hé mở khi bước chân tới gần."},
        "recall_queries": [],
        "proposals": {
            "new_characters": list(new_characters) if new_characters is not None else [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _setup_twenty_chapters_book(tmp_path: Path, db_name: str = "extra_pack.db") -> dict[str, Any]:
    conn = open_database(tmp_path / db_name)
    book_id = int(create_book(conn, "Truyện có người phụ thoáng qua")["id"])
    lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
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
    chapters: list[dict[str, Any]] = []
    for num in range(1, 21):
        chapters.append(create_chapter(conn, book_id, f"Chương {num}", number=num))
    return {"conn": conn, "book_id": book_id, "lan": lan, "ch20": chapters[-1]}


def test_a_outline_pack_includes_eligible_extra_characters(tmp_path: Path) -> None:
    """(a) Gói outline có khối ## Người khác đã có trong truyện đúng lọc, thứ tự và không in thẻ."""
    env = _setup_twenty_chapters_book(tmp_path, "extra_a.db")
    conn: sqlite3.Connection = env["conn"]
    book_id: int = env["book_id"]
    ch20_id = int(env["ch20"]["id"])
    try:
        # Không có extra nào đủ điều kiện -> gói không có khối mới
        pack_no_extra = build_context_pack(conn, ch20_id, "outline", budget_chars=50000)
        assert "Người khác đã có trong truyện" not in pack_no_extra["text"]

        bac_liem = create_character(
            conn,
            book_id,
            {
                "name": "Bác Liêm",
                "tier": "extra",
                "aliases": ["Liêm già"],
                "core_json": {"snapshot": "Bán nước"},
            },
        )
        ba_beo = create_character(
            conn,
            book_id,
            {"name": "Bà Béo", "tier": "extra", "core_json": {"snapshot": "Bán bún"}},
        )
        extra_old = create_character(
            conn,
            book_id,
            {"name": "Ông Cũ", "tier": "extra", "core_json": {"snapshot": "Gác cổng"}},
        )
        extra_unseen = create_character(
            conn,
            book_id,
            {"name": "Cô Chưa Gặp", "tier": "extra", "core_json": {"snapshot": "Thợ may"}},
        )

        conn.execute(
            "UPDATE character SET last_seen_chapter_number = 19 WHERE id = ?",
            (bac_liem["id"],),
        )
        conn.execute(
            "UPDATE character SET last_seen_chapter_number = 5 WHERE id = ?",
            (ba_beo["id"],),
        )
        conn.execute(
            "UPDATE character SET last_seen_chapter_number = 4 WHERE id = ?",
            (extra_old["id"],),
        )
        conn.execute(
            "UPDATE character SET last_seen_chapter_number = NULL WHERE id = ?",
            (extra_unseen["id"],),
        )
        conn.commit()

        pack = build_context_pack(conn, ch20_id, "outline", budget_chars=50000)
        text = pack["text"]

        assert "## Nhân vật\n" in text
        assert "## Người khác đã có trong truyện\n" in text
        extra_section = text.split("## Người khác đã có trong truyện\n", 1)[1].split("\n\n## ", 1)[0]
        expected_liem = f"- C-{bac_liem['id']} Bác Liêm (tên khác: Liêm già)"
        expected_beo = f"- C-{ba_beo['id']} Bà Béo"
        assert extra_section.splitlines() == [expected_liem, expected_beo]
        assert "Bán nước" not in text
        assert "Ông Cũ" not in text
        assert "Cô Chưa Gặp" not in text
        assert text.index("## Nhân vật") < text.index("## Người khác đã có trong truyện")
    finally:
        conn.close()


def test_b_outline_pack_drops_extra_before_support_and_counts_dropped(tmp_path: Path) -> None:
    """(b) Thiếu ngân sách bỏ dòng extra cuối trước support và tính đúng dropped_items."""
    env = _setup_twenty_chapters_book(tmp_path, "extra_b.db")
    conn: sqlite3.Connection = env["conn"]
    book_id: int = env["book_id"]
    ch20_id = int(env["ch20"]["id"])
    try:
        sup = create_character(
            conn,
            book_id,
            {"name": "Hùng Phụ", "tier": "support", "core_json": {"identity": "Thư ký"}},
        )
        bac_liem = create_character(
            conn,
            book_id,
            {"name": "Bác Liêm", "tier": "extra", "aliases": ["Liêm già"]},
        )
        ba_beo = create_character(conn, book_id, {"name": "Bà Béo", "tier": "extra"})
        conn.execute("UPDATE character SET last_seen_chapter_number = 19 WHERE id = ?", (sup["id"],))
        conn.execute("UPDATE character SET last_seen_chapter_number = 18 WHERE id = ?", (bac_liem["id"],))
        conn.execute("UPDATE character SET last_seen_chapter_number = 10 WHERE id = ?", (ba_beo["id"],))
        conn.commit()

        full_pack = build_context_pack(conn, ch20_id, "outline", budget_chars=50000)
        assert f"- C-{sup['id']} Hùng Phụ" in full_pack["text"]
        assert f"- C-{bac_liem['id']} Bác Liêm (tên khác: Liêm già)" in full_pack["text"]
        assert f"- C-{ba_beo['id']} Bà Béo" in full_pack["text"]

        # Cắt vừa đúng dưới chiều dài đầy đủ 1 ký tự -> bỏ đúng 1 dòng cuối (Bà Béo)
        tight_budget = len(full_pack["text"]) - 1
        trimmed_pack = build_context_pack(conn, ch20_id, "outline", budget_chars=tight_budget)
        assert f"- C-{ba_beo['id']} Bà Béo" not in trimmed_pack["text"]
        assert f"- C-{bac_liem['id']} Bác Liêm (tên khác: Liêm già)" in trimmed_pack["text"]
        assert f"- C-{sup['id']} Hùng Phụ" in trimmed_pack["text"]

        char_sec = [s for s in trimmed_pack["sections"] if s["section"] == "characters"][0]
        assert char_sec["truncated"] is True
        assert char_sec["dropped_items"] == 1
    finally:
        conn.close()


def test_c_normalize_merges_duplicate_new_characters_and_emits_k13() -> None:
    """(c) Nối người mới trùng tên/tên khác/casefold sang C-x; giữ người mới không trùng và ca trùng >= 2."""
    chars = [
        {"id": 25, "name": "Bác Liêm", "aliases": ["Liêm già"]},
        {"id": 26, "name": "Bà Béo", "aliases": []},
        {"id": 30, "name": "Trùng Kép", "aliases": []},
        {"id": 31, "name": "Người Khác", "aliases": ["trùng kép"]},
    ]
    known = {"C-25", "C-26", "C-30", "C-31"}

    # 1. Chuỗi "Bác Liêm" -> giữ nguyên người mới & gợi ý K13 (chỉ gợi ý, không tự nối)
    o_str = _make_outline("C-25", ["C-25", "Bác Liêm"], beats_s1=[_make_beat("C-25", actors=["Bác Liêm"]), _make_beat("C-25")], new_characters=["Bác Liêm"])
    norm_str, warns_str = normalize_outline_characters(o_str, chars)
    assert norm_str["proposals"]["new_characters"] == ["Bác Liêm"]
    assert norm_str["scenes"][0]["present"] == ["C-25", "Bác Liêm"]
    assert norm_str["scenes"][0]["beats"][0]["actors"] == ["Bác Liêm"]
    assert warns_str == [
        {
            "code": "K13",
            "name": "Bác Liêm",
            "character_ids": [25],
            "message": "Người mới 'Bác Liêm' có vẻ trùng C-25 Bác Liêm đã có trong truyện; màn duyệt đã chọn sẵn \"là người cũ\" — xem lại trước khi duyệt.",
        }
    ]
    assert [e for e in check_outline(norm_str, known) if e["code"] == "K1"] == []

    # 2. Đối tượng {"name": "Bác Liêm", "note": "..."} -> giữ người mới, gợi ý K13
    o_obj = _make_outline("C-25", ["Bác Liêm"], new_characters=[{"name": "Bác Liêm", "note": "Quán nước"}])
    norm_obj, warns_obj = normalize_outline_characters(o_obj, chars)
    assert norm_obj["proposals"]["new_characters"] == [{"name": "Bác Liêm", "note": "Quán nước"}]
    assert norm_obj["scenes"][0]["present"] == ["Bác Liêm"]
    assert len(warns_obj) == 1 and warns_obj[0]["code"] == "K13" and warns_obj[0]["character_ids"] == [25]

    # 3. Khớp casefold + khoảng trắng: " bác liêm" -> gợi ý K13 khớp C-25
    o_cf = _make_outline("C-25", [" bác liêm"], new_characters=[" bác liêm"])
    norm_cf, warns_cf = normalize_outline_characters(o_cf, chars)
    assert norm_cf["proposals"]["new_characters"] == [" bác liêm"]
    assert norm_cf["scenes"][0]["present"] == [" bác liêm"]
    assert warns_cf == [
        {
            "code": "K13",
            "name": "bác liêm",
            "character_ids": [25],
            "message": "Người mới 'bác liêm' có vẻ trùng C-25 Bác Liêm đã có trong truyện; màn duyệt đã chọn sẵn \"là người cũ\" — xem lại trước khi duyệt.",
        }
    ]

    # 4. Khớp tên khác "Liêm già" -> gợi ý K13 khớp C-25, ghi tên hiện tại Bác Liêm
    o_alias = _make_outline("C-25", ["Liêm già"], new_characters=["Liêm già"])
    norm_alias, warns_alias = normalize_outline_characters(o_alias, chars)
    assert norm_alias["proposals"]["new_characters"] == ["Liêm già"]
    assert norm_alias["scenes"][0]["present"] == ["Liêm già"]
    assert warns_alias == [
        {
            "code": "K13",
            "name": "Liêm già",
            "character_ids": [25],
            "message": "Người mới 'Liêm già' có vẻ trùng C-25 Bác Liêm đã có trong truyện; màn duyệt đã chọn sẵn \"là người cũ\" — xem lại trước khi duyệt.",
        }
    ]

    # 5. Ca âm: không trùng ("Ông Tư") -> giữ nguyên, không cảnh báo
    o_new = _make_outline("C-25", ["C-25", "Ông Tư"], new_characters=[{"name": "Ông Tư", "note": "Thợ rèn"}])
    norm_new, warns_new = normalize_outline_characters(o_new, chars)
    assert norm_new["proposals"]["new_characters"] == [{"name": "Ông Tư", "note": "Thợ rèn"}]
    assert norm_new["scenes"][0]["present"] == ["C-25", "Ông Tư"]
    assert warns_new == []

    # 6. Ca âm: trùng >= 2 nhân vật -> không nối, giữ mục, cảnh báo nêu mã tăng dần
    o_amb = _make_outline("C-25", ["C-25", "Trùng Kép"], new_characters=["Trùng Kép"])
    norm_amb, warns_amb = normalize_outline_characters(o_amb, chars)
    assert norm_amb["proposals"]["new_characters"] == ["Trùng Kép"]
    assert norm_amb["scenes"][0]["present"] == ["C-25", "Trùng Kép"]
    assert warns_amb == [
        {
            "code": "K13",
            "name": "Trùng Kép",
            "character_ids": [30, 31],
            "message": "Người mới 'Trùng Kép' trùng tên với nhiều nhân vật đã có (C-30, C-31); nếu là người cũ thì chọn ở màn duyệt.",
        }
    ]


def test_d_normalize_replaces_temp_id_across_all_usages() -> None:
    """(d) Đổi id tạm ở mọi chỗ dùng, xóa khóa id và giữ K1 cho chuỗi lạ không khai."""
    chars = [{"id": 25, "name": "Bác Liêm", "aliases": []}]
    known = {"C-25", "F-1", "F-2"}

    # id tạm khớp tên người đã có -> đổi sang tên chuẩn, giữ new_characters, gợi ý K13, sạch K1 & K2
    beat_with_refs = _make_beat(
        "bac_liem",
        actors=["bac_liem"],
        reveals=[{"fact_id": "F-1", "to": ["bac_liem"]}],
        relies_on=[{"character": "bac_liem", "fact_id": "F-2"}],
    )
    o_known_id = _make_outline(
        "bac_liem",
        ["bac_liem"],
        beats_s1=[beat_with_refs, _make_beat("bac_liem")],
        new_characters=[{"name": "Bác Liêm", "id": "bac_liem", "note": "Quán nước"}],
    )
    norm_known, warns_known = normalize_outline_characters(o_known_id, chars)
    assert norm_known["proposals"]["new_characters"] == [{"name": "Bác Liêm", "note": "Quán nước"}]
    assert norm_known["scenes"][0]["pov"] == "Bác Liêm"
    assert norm_known["scenes"][0]["present"] == ["Bác Liêm"]
    assert norm_known["scenes"][0]["beats"][0]["actors"] == ["Bác Liêm"]
    assert norm_known["scenes"][0]["beats"][0]["reveals"][0]["to"] == ["Bác Liêm"]
    assert norm_known["scenes"][0]["beats"][0]["relies_on"][0]["character"] == "Bác Liêm"
    assert len(warns_known) == 1 and warns_known[0]["code"] == "K13" and warns_known[0]["character_ids"] == [25]
    assert check_outline(norm_known, known) == []

    # id tạm của người mới không trùng -> đổi sang tên chuẩn, giữ mục, xóa khóa id
    o_new_id = _make_outline(
        "C-25",
        ["C-25", "ong_tu"],
        beats_s1=[_make_beat("C-25", actors=["ong_tu"]), _make_beat("C-25")],
        new_characters=[{"name": "Ông Tư", "id": "ong_tu", "note": "Lái đò"}],
    )
    norm_new, warns_new = normalize_outline_characters(o_new_id, chars)
    assert warns_new == []
    assert norm_new["proposals"]["new_characters"] == [{"name": "Ông Tư", "note": "Lái đò"}]
    assert "id" not in norm_new["proposals"]["new_characters"][0]
    assert norm_new["scenes"][0]["present"] == ["C-25", "Ông Tư"]
    assert norm_new["scenes"][0]["beats"][0]["actors"] == ["Ông Tư"]
    assert check_outline(norm_new, known) == []

    # Ca âm: chuỗi lạ không khai -> check_outline vẫn bắt K1
    o_stranger = _make_outline("C-25", ["C-25", "nguoi_la"])
    norm_stranger, _ = normalize_outline_characters(o_stranger, chars)
    errs_stranger = check_outline(norm_stranger, known)
    assert any(e["code"] == "K1" and "'nguoi_la'" in e["message"] for e in errs_stranger)


def test_e_normalize_dedupes_present_actors_and_reveals_to() -> None:
    """(e) Bỏ trùng giữ lần đầu trong present, actors và reveals[].to sau khi thay."""
    chars = [{"id": 25, "name": "Bác Liêm", "aliases": []}]
    o = _make_outline(
        "C-25",
        ["C-25", "Ông Tư", "ong_tu", "C-25"],
        beats_s1=[
            _make_beat(
                "C-25",
                actors=["C-25", "Ông Tư", "ong_tu"],
                reveals=[{"fact_id": "F-1", "to": ["C-25", "ong_tu", "Ông Tư", "C-25"]}],
            ),
            _make_beat("C-25"),
        ],
        new_characters=[{"name": "Ông Tư", "id": "ong_tu"}],
    )
    norm, _ = normalize_outline_characters(o, chars)
    assert norm["scenes"][0]["present"] == ["C-25", "Ông Tư"]
    assert norm["scenes"][0]["beats"][0]["actors"] == ["C-25", "Ông Tư"]
    assert norm["scenes"][0]["beats"][0]["reveals"][0]["to"] == ["C-25", "Ông Tư"]


def test_f_normalize_is_pure_and_safe_on_bad_shape() -> None:
    """(f) Không sửa dict đầu vào và trả (bản sao, []) khi dàn ý sai khuôn."""
    chars = [{"id": 25, "name": "Bác Liêm", "aliases": []}]

    bad_outline: dict[str, Any] = {"chapter_goal": "Thiếu scenes"}
    bad_before = copy.deepcopy(bad_outline)
    bad_copy, bad_warns = normalize_outline_characters(bad_outline, chars)
    assert bad_copy == bad_before
    assert bad_copy is not bad_outline
    assert bad_outline == bad_before
    assert bad_warns == []

    valid_outline = _make_outline(
        "C-25",
        ["bac_liem"],
        new_characters=[{"name": "Bác Liêm", "id": "bac_liem"}],
    )
    valid_before = copy.deepcopy(valid_outline)
    _norm, _warns = normalize_outline_characters(valid_outline, chars)
    assert valid_outline == valid_before


def test_g_pending_reveals_is_warning_k1_not_error_and_keeps_k2() -> None:
    """(g) reveals trỏ F-1 không có thật bị chặn K1; có trong known thì qua, không cảnh báo tạm K1; K2 vẫn giữ."""
    known = {"C-25"}
    o_ok = _make_outline(
        "C-25",
        ["C-25"],
        beats_s1=[
            _make_beat("C-25", reveals=[{"fact_id": "F-1", "to": ["C-25"]}]),
            _make_beat("C-25", kind="life"),
        ],
    )
    errs_missing = check_outline(o_ok, known)
    assert any(e["code"] == "K1" and "'F-1'" in e["message"] for e in errs_missing)
    assert check_outline(o_ok, known | {"F-1"}) == []
    assert check_outline_warnings(o_ok) == []

    # Ca âm: reveals.to có người ngoài present -> vẫn lỗi K2
    o_bad_k2 = _make_outline(
        "C-25",
        ["C-25"],
        beats_s1=[
            _make_beat("C-25", reveals=[{"fact_id": "F-1", "to": ["C-99"]}]),
            _make_beat("C-25"),
        ],
    )
    errs_k2 = check_outline(o_bad_k2, known | {"F-1"})
    assert any(e["code"] == "K2" and "'C-99' ở reveals.to" in e["message"] for e in errs_k2)


def test_h_outline_step_normalizes_stores_normalized_outline_and_approves(tmp_path: Path) -> None:
    """(h) Bước outline gọi AI 1 lần, lưu normalized_outline + warnings K13/K1, giữ output_text gốc, duyệt không thêm người."""
    conn = open_database(tmp_path / "outline_step_refs.db")
    try:
        book_id = int(create_book(conn, "Sách thử nối tên")["id"])
        create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch2_id = int(ch2["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        bac_liem = create_character(
            conn,
            book_id,
            {"name": "Bác Liêm", "tier": "extra", "aliases": ["Liêm già"]},
        )
        lan_ref = f"C-{lan['id']}"
        liem_ref = f"C-{bac_liem['id']}"
        char_count_before = len(list_characters(conn, book_id))

        from app.world.story_fact import create_story_fact

        sf = create_story_fact(
            conn,
            book_id,
            {"label": "Sự thật thử", "content": "Nội dung sự thật thử."},
        )
        sf_ref = f"F-{sf['id']}"

        ai_outline = _make_outline(
            lan_ref,
            [lan_ref, "bac_liem"],
            beats_s1=[
                _make_beat(
                    lan_ref,
                    actors=[lan_ref, "bac_liem"],
                    reveals=[{"fact_id": sf_ref, "to": [lan_ref]}],
                ),
                _make_beat(lan_ref),
            ],
            new_characters=[{"name": "Bác Liêm", "id": "bac_liem", "note": "Bán nước"}],
        )
        ai_raw_text = json.dumps(ai_outline, ensure_ascii=False)
        transport, recorded = _make_queued_transport([ai_raw_text])

        run = create_writing_run(
            conn,
            ch2_id,
            "Cho Lan hỏi thăm Bác Liêm.",
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert run["status"] == "awaiting_outline_approval"
        assert len(recorded) == 1

        steps = [
            s
            for s in list_writing_steps(conn, chapter_id=ch2_id)
            if s["writing_run_id"] == run["id"] and s["role"] == "outline"
        ]
        assert len(steps) == 1
        step = get_writing_step(conn, int(steps[0]["id"]))
        assert step is not None
        assert "bac_liem" in (step["output_text"] or "")

        gate0 = step["gate_results_json"][0]
        assert gate0["result"] == "passed"
        warn_codes = [w["code"] for w in gate0["warnings"]]
        assert "K13" in warn_codes

        normalized_outline = gate0["normalized_outline"]
        assert normalized_outline["scenes"][0]["present"] == [lan_ref, "Bác Liêm"]
        assert normalized_outline["proposals"]["new_characters"] == [
            {"name": "Bác Liêm", "note": "Bán nước"}
        ]

        approve_outline(
            conn,
            int(run["id"]),
            normalized_outline,
            accepted_new_characters=[],
            linked_new_characters={"Bác Liêm": int(bac_liem["id"])},
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        plan = get_chapter_plan(conn, ch2_id)
        assert plan is not None
        assert plan["outline_json"]["scenes"][0]["present"] == [lan_ref, liem_ref]
        assert len(list_characters(conn, book_id)) == char_count_before
    finally:
        conn.close()


def test_i_outline_review_js_prefers_normalized_outline_with_fallback() -> None:
    """(i) Màn duyệt ưu tiên normalized_outline và giữ lời gọi _parseOutlineStepOutput cho lượt cũ."""
    js_text = (_REPO_ROOT / "web" / "js" / "outline_review.js").read_text(encoding="utf-8")
    assert "normalized_outline" in js_text
    assert "_parseOutlineStepOutput(" in js_text
