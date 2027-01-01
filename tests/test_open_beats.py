"""Bộ kiểm thử GD7-NV06c: khuôn nhịp mở / nhịp chốt, outline/brief bản 4, K14, bỏ K9, render_outline_text và màn duyệt."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any
import unicodedata

import httpx
import pytest

from app.pipeline import (
    approve_outline,
    build_draft_prompt,
    check_outline,
    create_writing_run,
    get_chapter_plan,
    list_writing_steps,
    load_prompt_file,
    render_outline_text,
    run_brief,
)
from app.pipeline.brief import _check_brief_shape
from app.pipeline.outline import check_outline_warnings
from app.preset import get_effective_preset, update_preset
from app.storage import create_book, create_chapter, open_database
from app.world import create_character, create_plot_thread, update_setting_profile
from tests.beats_helpers import make_beat, make_beats_plan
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
            "api_key": "sk-mock-open-beats",
        }
    ],
    "model": [
        {"name": "model-chinh", "provider": "mock", "max_output_tokens": 4096},
    ],
}


def _make_queued_transport(responses: list[dict[str, Any]]):
    queue = list(responses)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            return httpx.Response(500, text="Hết phản hồi giả")
        item = queue.pop(0)
        status = int(item.get("status", 200))
        if status != 200:
            return httpx.Response(status, text=str(item.get("text", "Error")))
        content = str(item.get("content", ""))
        if body.get("stream"):
            chunk = json.dumps(
                {
                    "choices": [{"delta": {"content": content}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 10},
                },
                ensure_ascii=False,
            )
            return httpx.Response(
                200, content=f"data: {chunk}\n\ndata: [DONE]\n\n".encode("utf-8")
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 20},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _seed_book(tmp_path: Path, db_name: str = "open_beats.db") -> dict[str, Any]:
    conn = open_database(tmp_path / db_name)
    book_id = int(create_book(conn, "Sách nhịp mở") ["id"])
    lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
    minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})
    thread = create_plot_thread(conn, book_id, {"title": "Bí mật bến đò", "status": "active"})
    update_setting_profile(
        conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": int(lan["id"])}
    )
    ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
    return {
        "conn": conn,
        "book_id": book_id,
        "ch1_id": int(ch1["id"]),
        "lan_id": int(lan["id"]),
        "minh_id": int(minh["id"]),
        "thread_id": int(thread["id"]),
        "lan_ref": f"C-{lan['id']}",
        "minh_ref": f"C-{minh['id']}",
        "thread_ref": f"T-{thread['id']}",
    }


def _make_sample_outline(
    lan_ref: str = "C-1",
    minh_ref: str = "C-2",
    thread_ref: str = "T-1",
) -> dict[str, Any]:
    return {
        "chapter_goal": "Lan quyết định bước lên thuyền kiểm tra rương hàng.",
        "time_plan": {"gap_days": 1, "certainty": "exact", "note": "Sáng sớm"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Bến đò",
                "pov": lan_ref,
                "present": [lan_ref, minh_ref],
                "purpose": "Dò hỏi người lái đò.",
                "beats": [
                    make_beat(
                        "Lan ngồi xuống chiếc ghế gỗ cạnh bến.",
                        mode="open",
                        kind="life",
                        wants=[{"who": lan_ref, "want": "chờ bớt mưa"}],
                        aim="giữ không khí đời thường đầu cảnh",
                        actors=[lan_ref],
                    ),
                    make_beat(
                        "Minh đặt chiếc hộp gỗ lên bàn.",
                        mode="fixed",
                        kind="plot",
                        outcome="Lan mở được nắp hộp và thấy dấu triện.",
                        because="Minh giữ chìa khóa",
                        actors=[minh_ref, lan_ref],
                        threads=[thread_ref] if thread_ref else [],
                    ),
                ],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Kho hàng",
                "pov": lan_ref,
                "present": [lan_ref, minh_ref],
                "purpose": "Xác nhận sổ sách.",
                "beats": [
                    make_beat(
                        "Hai người đi dọc dãy thùng gỗ.",
                        mode="open",
                        kind="character",
                        aim="lộ sự dè dặt giữa hai người",
                        actors=[lan_ref, minh_ref],
                    ),
                    make_beat(
                        "Lan kiểm lại cuốn sổ giao nhận.",
                        mode="open",
                        kind="plot",
                        because="thấy số trang bị xé",
                        actors=[lan_ref],
                    ),
                ],
            },
        ],
        "ends_on": {"kind": "hình ảnh", "text": "Ánh đèn dầu hắt lên mặt nước sông."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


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


# ---------------------------------------------------------------------------
# a) Lời dặn
# ---------------------------------------------------------------------------


def test_a_prompts_v5_verbatim_and_outline_call_logs_v5(tmp_path: Path) -> None:
    """a) outline.md v8 = khung §1; brief.md v8 = khung §2; lời gọi outline có mode open|fixed và prompt_version 8."""
    outline_text, outline_ver = load_prompt_file("outline.md")
    brief_text, brief_ver = load_prompt_file("brief.md")

    assert outline_ver == 8
    assert brief_ver == 9

    env = _seed_book(tmp_path, "a_prompt.db")
    conn = env["conn"]
    try:
        outline = _make_sample_outline(env["lan_ref"], env["minh_ref"], env["thread_ref"])
        transport, recorded = _make_queued_transport(
            [{"content": json.dumps(outline, ensure_ascii=False)}]
        )
        run = create_writing_run(
            conn,
            env["ch1_id"],
            "Đi bến đò buổi sáng.",
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert run["status"] == "awaiting_outline_approval"
        assert len(recorded) == 1
        assert '"mode": "open|fixed"' in recorded[0]["messages"][0]["content"]

        step = [
            s
            for s in list_writing_steps(conn, chapter_id=env["ch1_id"])
            if s["writing_run_id"] == run["id"]
        ][0]
        assert step["prompt_version"]["outline.md"] == 8
    finally:
        conn.close()

    assert outline_text == _extract_design_fence("## 1. ", "## 2. ")
    assert brief_text == _extract_design_fence("## 2. ", "## 3. ")


# ---------------------------------------------------------------------------
# b) Khuôn nhịp mới
# ---------------------------------------------------------------------------


def test_b_outline_shape_open_fixed_wants_aim_outcome_and_retry(tmp_path: Path) -> None:
    """b) Khuôn nhịp mới: đúng qua; thiếu mode gọi lại; sai mode/khuôn cũ/kiểu sai bị K5; thiếu tùy chọn qua."""
    valid = _make_sample_outline()
    known = {"C-1", "C-2", "T-1"}
    assert check_outline(valid, known) == []

    # Thiếu các khóa tùy chọn wants, aim, outcome ở nhịp mở -> vẫn qua
    minimal_open = copy.deepcopy(valid)
    beat_open = minimal_open["scenes"][0]["beats"][0]
    for opt in ("wants", "aim", "outcome", "because"):
        beat_open.pop(opt, None)
    assert check_outline(minimal_open, known) == []

    # mode sai giá trị -> lỗi đúng chữ P2
    bad_mode = copy.deepcopy(valid)
    bad_mode["scenes"][0]["beats"][0]["mode"] = "half"
    assert check_outline(bad_mode, known) == [
        {
            "code": "K5",
            "message": "Cảnh 1, nhịp 1: dạng nhịp 'half' không hợp lệ (chỉ nhận open, fixed).",
        }
    ]

    # Nhịp khuôn cũ (text, không setup, không mode) -> lỗi khuôn K5
    old_beat_outline = copy.deepcopy(valid)
    old_beat_outline["scenes"][0]["beats"][0] = {
        "text": "Lan ngồi xuống ghế.",
        "turn": "Mưa bắt đầu tạnh.",
        "actors": ["C-1"],
        "threads": [],
        "debt_actions": [],
        "reveals": [],
        "relies_on": [],
    }
    old_errs = check_outline(old_beat_outline, known)
    assert len(old_errs) >= 2
    assert all(e["code"] == "K5" for e in old_errs)
    assert any("beats[1].mode" in e["message"] for e in old_errs)
    assert any("beats[1].setup" in e["message"] for e in old_errs)

    # wants / outcome / aim sai kiểu -> lỗi K5
    bad_opt = copy.deepcopy(valid)
    bad_opt["scenes"][0]["beats"][0]["wants"] = [{"who": "C-1"}]
    bad_opt["scenes"][0]["beats"][0]["outcome"] = 123
    bad_opt["scenes"][0]["beats"][0]["aim"] = ["list"]
    opt_errs = check_outline(bad_opt, known)
    assert len(opt_errs) == 3
    assert all(e["code"] == "K5" for e in opt_errs)

    # Thiếu mode ở lần gọi 1 -> lỗi K5, gọi lại 1 lần và qua ở lần 2
    env = _seed_book(tmp_path, "b_retry.db")
    conn = env["conn"]
    try:
        good_outline = _make_sample_outline(env["lan_ref"], env["minh_ref"], env["thread_ref"])
        missing_mode = copy.deepcopy(good_outline)
        missing_mode["scenes"][0]["beats"][0].pop("mode")
        transport, recorded = _make_queued_transport(
            [
                {"content": json.dumps(missing_mode, ensure_ascii=False)},
                {"content": json.dumps(good_outline, ensure_ascii=False)},
            ]
        )
        run = create_writing_run(
            conn,
            env["ch1_id"],
            "Kiểm tra gọi lại thiếu mode",
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert run["status"] == "awaiting_outline_approval"
        assert len(recorded) == 2
        assert "beats[1].mode" in recorded[1]["messages"][-1]["content"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# c) K14 và bỏ K9
# ---------------------------------------------------------------------------


def test_c_k14_rules_and_no_k9_warnings() -> None:
    """c) K14 chặn 5 vi phạm nhịp mở/chốt; cho hint/mention ở nhịp mở; không còn mã K9."""
    known = {"C-1", "C-2", "T-1", "D-1", "D-2", "F-1"}

    # Nhịp mở có outcome khác rỗng -> K14
    open_with_outcome = _make_sample_outline()
    open_with_outcome["scenes"][0]["beats"][0]["outcome"] = "Lan bỗng bỏ đi."
    assert check_outline(open_with_outcome, known) == [
        {
            "code": "K14",
            "message": (
                "Cảnh 1, nhịp 1 là nhịp mở mà có kết quả (outcome); "
                "nhịp mở để outcome null, hoặc đổi thành nhịp chốt."
            ),
        }
    ]

    # Nhịp chốt thiếu outcome hoặc rỗng -> K14
    fixed_no_outcome = _make_sample_outline()
    fixed_no_outcome["scenes"][0]["beats"][1]["outcome"] = "   "
    assert check_outline(fixed_no_outcome, known) == [
        {
            "code": "K14",
            "message": "Cảnh 1, nhịp 2 là nhịp chốt mà chưa ghi kết quả (outcome).",
        }
    ]

    # reveals ở nhịp mở -> K14
    open_reveals = _make_sample_outline()
    open_reveals["scenes"][0]["beats"][0]["reveals"] = [
        {"fact_id": "F-1", "to": ["C-1"]}
    ]
    assert check_outline(open_reveals, known) == [
        {
            "code": "K14",
            "message": "Cảnh 1, nhịp 1 là nhịp mở mà có reveals; việc này chỉ ở nhịp chốt.",
        }
    ]

    # partial / payoff ở nhịp mở -> đúng 1 lỗi giải nợ
    open_payoff = _make_sample_outline()
    open_payoff["scenes"][0]["beats"][0]["debt_actions"] = [
        {"debt_id": "D-1", "action": "partial"},
        {"debt_id": "D-2", "action": "payoff"},
    ]
    assert check_outline(open_payoff, known) == [
        {
            "code": "K14",
            "message": "Cảnh 1, nhịp 1 là nhịp mở mà có giải nợ; việc này chỉ ở nhịp chốt.",
        }
    ]

    # threads ở nhịp mở -> K14
    open_threads = _make_sample_outline()
    open_threads["scenes"][0]["beats"][0]["threads"] = ["T-1"]
    assert check_outline(open_threads, known) == [
        {
            "code": "K14",
            "message": "Cảnh 1, nhịp 1 là nhịp mở mà có đẩy tuyến; việc này chỉ ở nhịp chốt.",
        }
    ]

    # Ca âm: hint / mention ở nhịp mở -> hợp lệ
    open_hint_mention = _make_sample_outline()
    open_hint_mention["scenes"][0]["beats"][0]["debt_actions"] = [
        {"debt_id": "D-1", "action": "hint"},
        {"debt_id": "D-2", "action": "mention"},
    ]
    assert check_outline(open_hint_mention, known) == []

    # Không còn mã K9 trong check_outline_warnings dù life/character không có turn hay aim
    no_aim_outline = _make_sample_outline()
    for sc in no_aim_outline["scenes"]:
        for bt in sc["beats"]:
            bt.pop("aim", None)
    warns = check_outline_warnings(no_aim_outline, "balanced")
    assert all(w["code"] != "K9" for w in warns)


# ---------------------------------------------------------------------------
# d) Duyệt dàn ý
# ---------------------------------------------------------------------------


def test_d_approve_outline_accepts_valid_and_rejects_k14(tmp_path: Path) -> None:
    """d) approve_outline nhận dàn ý hợp lệ; từ chối dàn ý có K14 đúng chữ lỗi đầu tiên."""
    env = _seed_book(tmp_path, "d_approve.db")
    conn = env["conn"]
    try:
        update_preset(
            conn,
            env["book_id"],
            {"brief_enabled": False, "auto_refine": False, "update_state_enabled": False},
        )
        outline = _make_sample_outline(env["lan_ref"], env["minh_ref"], env["thread_ref"])
        valid_summary = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Bến đò",
                    "time_of_day": "morning",
                    "time_expr": {
                        "text": "sáng",
                        "anchor": "previous_chapter",
                        "offset_days": 0,
                        "certainty": "exact",
                    },
                    "present": [
                        {"character": env["lan_ref"], "mode": "active"},
                        {"character": env["minh_ref"], "mode": "active"},
                    ],
                    "summary": "Lan và Minh mở hộp ở bến đò.",
                }
            ],
            "events": [],
            "chapter_summary": ("Lan và Minh kiểm tra hộp gỗ ở bến đò rồi sang kho đối chiếu sổ sách. " * 4).strip(),
            "one_line": "Lan mở hộp gỗ ở bến đò.",
            "new_names": [],
            "ends_at": {"location": "Kho hàng", "hanging": "Ánh đèn dầu hắt lên mặt nước."},
        }
        transport, _ = _make_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": "Lan ngồi bên bến đò chờ mưa ngớt rồi cùng Minh xem hộp."},
                {"content": json.dumps(valid_summary, ensure_ascii=False)},
            ]
        )
        run = create_writing_run(
            conn, env["ch1_id"], "Duyệt thử", config=_TEST_AI_CONFIG, transport=transport
        )
        assert run["status"] == "awaiting_outline_approval"

        bad_k14 = copy.deepcopy(outline)
        bad_k14["scenes"][0]["beats"][0]["outcome"] = "Kết quả sai ở nhịp mở"
        with pytest.raises(
            ValueError,
            match=(
                r"^Cảnh 1, nhịp 1 là nhịp mở mà có kết quả \(outcome\); "
                r"nhịp mở để outcome null, hoặc đổi thành nhịp chốt\.$"
            ),
        ):
            approve_outline(
                conn,
                run["id"],
                bad_k14,
                config=_TEST_AI_CONFIG,
                transport=transport,
            )

        approved = approve_outline(
            conn,
            run["id"],
            outline,
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert approved["status"] == "done"
        plan = get_chapter_plan(conn, env["ch1_id"])
        assert plan is not None
        assert plan["outline_json"] == outline
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# e) beats_plan và ends_on của brief
# ---------------------------------------------------------------------------


def test_e_brief_beats_plan_and_ends_on_validation_and_retry(tmp_path: Path) -> None:
    """e) Kiểm beats_plan, ends_on của brief; thiếu nhịp mở gọi lại; thiếu nhịp chốt hợp lệ."""
    outline = _make_sample_outline()
    valid_brief = {
        "frame": {"now": "Sáng sớm", "continues_from": ""},
        "scenes": [
            {
                "scene_index": 1,
                "setting": "Bến đò",
                "people": [{"character": "C-1"}, {"character": "C-2"}],
                "beats_plan": [
                    {"beat": 1, "how": "Lan gọi trà nóng và ngắm mưa rơi.", "basis": "Dựa vào thẻ của Lan."},
                    {"beat": 2, "how": "Minh rút chìa khóa mở nắp hộp.", "basis": "Dựa vào kết quả chốt."},
                ],
            },
            {
                "scene_index": 2,
                "setting": "Kho hàng",
                "people": [{"character": "C-1"}, {"character": "C-2"}],
                "beats_plan": make_beats_plan(2),
            },
        ],
        "ends_on": None,
        "used_ids": [],
    }
    assert _check_brief_shape(valid_brief, [1, 2], outline) == []

    # Ca âm: nhịp chốt (cảnh 1 nhịp 2) thiếu mục ở beats_plan vẫn qua
    missing_fixed = copy.deepcopy(valid_brief)
    missing_fixed["scenes"][0]["beats_plan"] = [
        {"beat": 1, "how": "Lan gọi trà nóng và ngắm mưa rơi.", "basis": "Dựa vào thẻ của Lan."}
    ]
    assert _check_brief_shape(missing_fixed, [1, 2], outline) == []

    # Thiếu beats_plan
    no_bp = copy.deepcopy(valid_brief)
    no_bp["scenes"][0].pop("beats_plan")
    assert _check_brief_shape(no_bp, [1, 2], outline) == [
        {
            "code": "json",
            "message": "Cảnh 1: thiếu 'beats_plan' (danh sách diễn biến từng nhịp).",
        }
    ]

    # beat ngoài khoảng và how rỗng
    out_of_range = copy.deepcopy(valid_brief)
    out_of_range["scenes"][0]["beats_plan"] = [
        {"beat": 1, "how": "Hợp lệ", "basis": "Dựa vào thẻ."},
        {"beat": 5, "how": "Ngoài khoảng", "basis": "Dựa vào thẻ."},
    ]
    errs_range = _check_brief_shape(out_of_range, [1, 2], outline)
    assert {
        "code": "json",
        "message": (
            "Cảnh 1, beats_plan[2]: cần 'beat' là số thứ tự nhịp trong cảnh "
            "và 'how' là chuỗi khác rỗng."
        ),
    } in errs_range

    empty_how = copy.deepcopy(valid_brief)
    empty_how["scenes"][0]["beats_plan"][0]["how"] = "   "
    errs_empty = _check_brief_shape(empty_how, [1, 2], outline)
    assert {
        "code": "json",
        "message": (
            "Cảnh 1, beats_plan[1]: cần 'beat' là số thứ tự nhịp trong cảnh "
            "và 'how' là chuỗi khác rỗng."
        ),
    } in errs_empty
    assert {
        "code": "json",
        "message": "Cảnh 1: nhịp mở 1 chưa có diễn biến ở 'beats_plan'.",
    } in errs_empty

    # Trùng beat
    dup_beat = copy.deepcopy(valid_brief)
    dup_beat["scenes"][0]["beats_plan"] = [
        {"beat": 1, "how": "Diễn biến một.", "basis": "Dựa vào thẻ."},
        {"beat": 1, "how": "Lặp lại.", "basis": "Dựa vào thẻ."},
    ]
    assert _check_brief_shape(dup_beat, [1, 2], outline) == [
        {"code": "json", "message": "Cảnh 1: nhịp 1 bị ghi hai lần ở 'beats_plan'."}
    ]

    # ends_on sai kiểu (số / list) -> lỗi; chuỗi thì qua
    bad_end = copy.deepcopy(valid_brief)
    bad_end["ends_on"] = 42
    assert _check_brief_shape(bad_end, [1, 2], outline) == [
        {
            "code": "json",
            "message": "Khóa 'ends_on' của bản giao phải là chuỗi hoặc null.",
        }
    ]
    str_end = copy.deepcopy(valid_brief)
    str_end["ends_on"] = "Bóng thuyền khuất dần sau màn sương."
    assert _check_brief_shape(str_end, [1, 2], outline) == []

    # run_brief: lần 1 thiếu how của nhịp mở cảnh 2 -> lỗi khuôn, gọi lại 1 lần -> lần 2 đạt
    env = _seed_book(tmp_path, "e_brief_retry.db")
    conn = env["conn"]
    try:
        o_db = _make_sample_outline(env["lan_ref"], env["minh_ref"], env["thread_ref"])
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-20T00:00:00+07:00', '2026-11-20T00:00:00+07:00')",
            (env["ch1_id"], json.dumps(o_db, ensure_ascii=False)),
        )
        conn.commit()

        good_b = {
            "frame": {"now": "Sáng sớm", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Bến đò",
                    "people": [{"character": env["lan_ref"]}, {"character": env["minh_ref"]}],
                    "beats_plan": make_beats_plan(2),
                },
                {
                    "scene_index": 2,
                    "setting": "Kho hàng",
                    "people": [{"character": env["lan_ref"]}, {"character": env["minh_ref"]}],
                    "beats_plan": make_beats_plan(2),
                },
            ],
            "ends_on": None,
            "used_ids": [],
        }
        bad_b = copy.deepcopy(good_b)
        bad_b["scenes"][1]["beats_plan"] = [{"beat": 1, "how": "Chỉ có nhịp 1", "basis": "Dựa vào thẻ."}]

        transport, recorded = _make_queued_transport(
            [
                {"content": json.dumps(bad_b, ensure_ascii=False)},
                {"content": json.dumps(good_b, ensure_ascii=False)},
            ]
        )
        saved = run_brief(
            conn, env["ch1_id"], config=_TEST_AI_CONFIG, transport=transport
        )
        assert len(recorded) == 2
        assert len(saved["scenes"][1]["beats_plan"]) == 2
        assert "Cảnh 2: nhịp mở 2 chưa có diễn biến ở 'beats_plan'." in recorded[1]["messages"][-1]["content"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# f) Khuôn chữ gửi vai viết
# ---------------------------------------------------------------------------


def test_f_render_outline_text_with_brief_fallback_and_legacy_safe(tmp_path: Path) -> None:
    """f) render_outline_text & build_draft_prompt: diễn biến/kết quả/lối lùi/ends_on; không lộ mở/chốt/wants; dàn ý cũ không sập."""
    env = _seed_book(tmp_path, "f_render.db")
    conn = env["conn"]
    try:
        outline = _make_sample_outline(env["lan_ref"], env["minh_ref"], env["thread_ref"])
        outline["scenes"][0]["beats"][1]["outcome"] = "Lan lật nắp hộp và thấy dấu triện."
        outline["scenes"][0]["beats"][0]["wants"] = [
            {"who": env["lan_ref"], "want": "TỪ_KHÓA_WANTS_KHÔNG_ĐƯỢC_LỘ"}
        ]
        brief = {
            "scenes": [
                {
                    "scene_index": 1,
                    "beats_plan": [
                        {"beat": 1, "how": "Lan nhấp trà, ngắm mưa lất phất.", "basis": "Dựa vào thẻ."},
                        {"beat": 2, "how": "Minh vặn khóa bằng chìa đồng.", "basis": "Dựa vào thẻ."},
                    ],
                },
                {
                    "scene_index": 2,
                    "beats_plan": [
                        {"beat": 1, "how": "Hai người đi chậm qua dãy thùng.", "basis": "Dựa vào thẻ."},
                        {"beat": 2, "how": "Lan lật từng trang sổ cũ.", "basis": "Dựa vào thẻ."},
                    ],
                },
            ],
            "ends_on": "Cơn mưa nặng hạt dần ngoài mái hiên.",
        }

        rendered = render_outline_text(outline, 5, brief=brief)
        lines = rendered.splitlines()
        assert lines[2] == (
            "  Nhịp 1 (đời thường): Lan ngồi xuống chiếc ghế gỗ cạnh bến. "
            "Diễn biến: Lan nhấp trà, ngắm mưa lất phất."
        )
        assert lines[3] == (
            "  Nhịp 2 (cốt truyện): Minh đặt chiếc hộp gỗ lên bàn. "
            "Kết quả: Lan lật nắp hộp và thấy dấu triện. "
            "Diễn biến: Minh vặn khóa bằng chìa đồng. "
            "Vì: Minh giữ chìa khóa"
        )
        assert lines[-1] == "Kết chương: hình ảnh — Cơn mưa nặng hạt dần ngoài mái hiên."
        assert "TỪ_KHÓA_WANTS_KHÔNG_ĐƯỢC_LỘ" not in rendered
        assert "mở" not in rendered.lower()
        assert "chốt" not in rendered.lower()
        assert "wants" not in rendered.lower()
        assert "Để: giữ không khí đời thường đầu cảnh" not in rendered

        # Không có brief (lối lùi): in Để: {aim}, giữ ends_on của dàn ý
        rendered_fb = render_outline_text(outline, 5)
        fb_lines = rendered_fb.splitlines()
        assert fb_lines[2] == (
            "  Nhịp 1 (đời thường): Lan ngồi xuống chiếc ghế gỗ cạnh bến. "
            "Để: giữ không khí đời thường đầu cảnh"
        )
        assert fb_lines[-1] == "Kết chương: hình ảnh — Ánh đèn dầu hắt lên mặt nước sông."

        # Kiểm trong build_draft_prompt
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, brief_text, approved_at, created_at) "
            "VALUES (?, ?, ?, ?, '2026-11-20T00:00:00+07:00', '2026-11-20T00:00:00+07:00')",
            (
                env["ch1_id"],
                json.dumps(outline, ensure_ascii=False),
                json.dumps(brief, ensure_ascii=False),
                "Bản giao đã duyệt.",
            ),
        )
        conn.commit()
        draft_prompt = build_draft_prompt(
            conn, env["ch1_id"], outline, get_effective_preset(conn, env["book_id"])
        )
        outline_block = draft_prompt.split("DÀN Ý CHƯƠNG 1\n", 1)[1].split("\n\nViết chương 1", 1)[0]
        assert "Diễn biến: Lan nhấp trà, ngắm mưa lất phất." in outline_block
        assert "Kết chương: hình ảnh — Cơn mưa nặng hạt dần ngoài mái hiên." in outline_block
        assert "TỪ_KHÓA_WANTS_KHÔNG_ĐƯỢC_LỘ" not in outline_block
        assert "mở" not in outline_block.lower()
        assert "chốt" not in outline_block.lower()
        assert "wants" not in outline_block.lower()

        # Dàn ý khuôn cũ (thiếu setup) không làm render_outline_text sập
        legacy_outline = {
            "scenes": [
                {
                    "scene_index": 1,
                    "time_of_day": "morning",
                    "location": "Sân cũ",
                    "purpose": "Mở cảnh",
                    "beats": [{"text": "Nhịp khuôn cũ", "because": "vì cũ", "turn": "rẽ cũ"}],
                }
            ],
            "ends_on": {"kind": "lửng", "text": "Hết cũ."},
        }
        legacy_rendered = render_outline_text(legacy_outline, 2)
        assert "DÀN Ý CHƯƠNG 2" in legacy_rendered
        assert "Nhịp 1 (cốt truyện):" in legacy_rendered
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# g) Kiểm tĩnh màn duyệt
# ---------------------------------------------------------------------------


def test_g_outline_review_js_open_beats_static() -> None:
    """g) Kiểm tĩnh web/js/outline_review.js cho khuôn nhịp mở / nhịp chốt và an toàn DOM."""
    js_text = (_REPO_ROOT / "web" / "js" / "outline_review.js").read_text(
        encoding="utf-8"
    )
    for required in (
        "Tình huống",
        "Kết quả (để trống là nhịp mở)",
        "ol_beat_open_line",
        "Muốn",
        "ol_beat_needs_result",
        '"fixed"',
        '"open"',
    ):
        assert required in js_text, f"outline_review.js thiếu chuỗi bắt buộc: {required!r}"

    assert "Rẽ:" not in js_text
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
        assert forbidden not in js_text, f"outline_review.js không được dùng {forbidden}"
