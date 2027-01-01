"""Bộ kiểm thử cho công cụ chạy lô không giao diện (experiments/run_batch.py)."""

import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib
from typing import Any

import httpx
import pytest

from app.pipeline import (
    get_chapter_plan,
    get_writing_step,
    list_writing_runs,
    list_writing_steps,
)
from app.preset import get_effective_preset
from app.storage import list_books, list_chapters, open_database
from app.world import (
    get_setting_profile,
    list_address_terms,
    list_characters,
    list_fixed_facts,
)
import experiments.run_batch as run_batch_mod
from experiments.run_batch import main, run_batch
from tests.beats_helpers import make_beat, make_beats_plan

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BATCH_SCENARIO_PATH = _REPO_ROOT / "experiments" / "scenarios" / "batch" / "batch_01_family.toml"
_DEV_01_SCENARIO_PATH = _REPO_ROOT / "experiments" / "scenarios" / "dev" / "dev_01_family_meal.toml"
_EXPECTED_CSV_COLUMNS = [
    "chapter_number",
    "writing_run_id",
    "words",
    "length_flag",
    "retried_steps",
    "fell_back_steps",
    "input_tokens",
    "output_tokens",
    "elapsed_ms",
]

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
        {
            "name": "model-chinh",
            "provider": "mock",
            "max_output_tokens": 4096,
        }
    ],
}

_QUOTE_ONE = "Ngọc ngồi xuống chiếu ăn cơm cùng mọi người dưới ánh đèn gian giữa."
_QUOTE_TWO = "Khoa gãi đầu rồi nói thật chuyện mình đã nghỉ việc ở ngân hàng."


def _sha256_or_none(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _detect_role(messages: list[dict[str, Any]]) -> str:
    first_content = str(messages[0].get("content") or "") if messages else ""
    if "Bạn là người lập dàn ý" in first_content:
        return "outline"
    if "Bạn là trợ lý của tác giả." in first_content:
        return "brief"
    if "Bạn là người viết tiểu thuyết" in first_content:
        return "draft"
    if "Bạn nhận một chương truyện vừa viết xong" in first_content:
        return "refine"
    if "Bạn là người ghi biên niên" in first_content:
        return "summarize"
    if "Bạn là người giữ sổ" in first_content:
        return "update_state"
    raise AssertionError(f"Không nhận diện được vai từ prompt: {first_content[:120]!r}")


def _build_valid_brief_json(prompt_text: str) -> str:
    outline_marker = "## Dàn ý đã duyệt\n"
    raw_outline = prompt_text.split(outline_marker, 1)[1]
    outline = json.loads(raw_outline)
    note_text = str((outline.get("time_plan") or {}).get("note") or "")
    m_chap = re.search(r"(\d+)", note_text)
    chap_num = int(m_chap.group(1)) if m_chap else 1
    continues_from = (
        f"Khoản tiền thiếu cho quán cà phê ở cuối chương {chap_num - 1}."
        if "## CHƯƠNG TRƯỚC" in prompt_text and chap_num > 1
        else ""
    )
    scenes_out: list[dict[str, Any]] = []
    for sc in outline.get("scenes") or []:
        people = [
            {
                "character": str(cid),
                "looks": "",
                "now": "Bình tĩnh.",
                "wants": {
                    "what": "Hiểu rõ tình hình.",
                    "from": "",
                    "how": "Quan sát kỹ.",
                    "stance": "chủ động",
                },
                "voice": "Ngắn gọn.",
                "knows": [],
                "not_knows": [],
                "misbelief": "",
                "may_guess": [],
            }
            for cid in (sc.get("present") or [])
        ]
        scenes_out.append(
            {
                "scene_index": int(sc["scene_index"]),
                "setting": str(sc.get("location") or ""),
                "pov": {"character": str(sc.get("pov") or ""), "preoccupied_with": ""},
                "background": "",
                "people": people,
                "callbacks": [],
                "must": [],
                "lens": "",
                "physical": "",
                "beats_plan": make_beats_plan(len(sc.get("beats") or [])),
            }
        )
    return json.dumps(
        {
            "frame": {"now": "Nối tiếp.", "continues_from": continues_from},
            "scenes": scenes_out,
            "additions": [],
            "notes_for_next_outline": [],
            "used_ids": [],
        },
        ensure_ascii=False,
    )


def _extract_chapter_number(text: str) -> int:
    match = re.search(r"Chương này:\s*chương\s*(\d+)", text)
    if match:
        return int(match.group(1))
    match = re.search(r"Viết chương\s*(\d+)", text)
    if match:
        return int(match.group(1))
    match = re.search(r"Chương\s+(\d+)\b", text)
    if match:
        return int(match.group(1))
    return 1


def _build_valid_outline_json(
    prompt_text: str,
    chapter_num: int,
    *,
    only_one_scene: bool = False,
    proposed_new_characters: list[str] | None = None,
) -> str:
    char_ids = sorted(
        set(re.findall(r"\bC-\d+\b", prompt_text)),
        key=lambda cid: int(cid.split("-")[1]),
    )
    pov_id = char_ids[0] if char_ids else "C-1"
    other_id = char_ids[1] if len(char_ids) > 1 else pov_id
    present_pair = [pov_id, other_id] if other_id != pov_id else [pov_id]

    scenes = [
        {
            "scene_index": 1,
            "day_offset": 0,
            "flashback_day": None,
            "time_of_day": "noon",
            "location": "Gian nhà giữa",
            "pov": pov_id,
            "present": present_pair,
            "purpose": f"Mở đầu diễn biến chương {chapter_num}.",
            "beats": [
                make_beat(
                    "Mọi người vào bàn trò chuyện quanh chuyện gia đình.",
                    actors=[pov_id],
                    because="Đến giờ tụ họp.",
                ),
                make_beat(
                    "Hai bên trao đổi thẳng thắn về dự định sắp tới.",
                    actors=present_pair,
                    because="Cần nói rõ trước khi muộn.",
                ),
            ],
        },
    ]
    if not only_one_scene:
        scenes.append(
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Sân giếng",
                "pov": pov_id,
                "present": present_pair,
                "purpose": f"Khép chương {chapter_num} với việc còn bỏ ngỏ.",
                "beats": [
                    make_beat(
                        "Hai anh em ra sân dọn dẹp và nói chuyện riêng.",
                        actors=present_pair,
                        because="Muốn tránh mặt người lớn.",
                    ),
                    make_beat(
                        "Có tiếng gọi từ trong nhà vọng ra.",
                        actors=[pov_id],
                        because="Buổi nói chuyện bị cắt ngang.",
                    ),
                ],
            }
        )

    payload = {
        "chapter_goal": f"Đẩy câu chuyện gia đình ở chương {chapter_num}.",
        "time_plan": {
            "gap_days": 0,
            "certainty": "exact",
            "note": f"Ngày chương {chapter_num}",
        },
        "scenes": scenes,
        "ends_on": {
            "kind": "lơ lửng",
            "text": f"Chuyện còn dang dở cuối chương {chapter_num}.",
        },
        "recall_queries": [],
        "proposals": {
            "new_characters": list(proposed_new_characters or []),
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }
    return json.dumps(payload, ensure_ascii=False)


def _build_draft_text(chapter_num: int) -> str:
    return (
        f"Chương {chapter_num} mở ra trong gian nhà giữa đầy tiếng bát đũa.\n"
        f"{_QUOTE_ONE}\n\n"
        "***\n\n"
        f"{_QUOTE_TWO}\n"
        f"Ngoài sân nắng chiều nhạt dần trên hàng cau trước ngõ ở chương {chapter_num}."
    )


def _build_valid_summary_json(prompt_text: str, chapter_num: int) -> str:
    char_ids = sorted(
        set(re.findall(r"\bC-\d+\b", prompt_text)),
        key=lambda cid: int(cid.split("-")[1]),
    )
    first_id = char_ids[0] if char_ids else "C-1"
    second_id = char_ids[1] if len(char_ids) > 1 else first_id

    chapter_summary_base = (
        f"Ở chương {chapter_num}, mọi người ngồi quây quần dưới gian nhà giữa và "
        "trao đổi thẳng thắn về chuyện gia đình cùng dự định công việc sắp tới. "
    )
    chapter_summary = (chapter_summary_base * 4).strip()[:480]

    payload = {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Gian nhà giữa",
                "time_of_day": "noon",
                "time_expr": {
                    "text": "buổi trưa",
                    "anchor": "previous_scene",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": [{"character": first_id, "mode": "active"}],
                "summary": f"Mọi người họp mặt trong gian nhà giữa ở chương {chapter_num}.",
            },
            {
                "scene_index": 2,
                "location": "Sân giếng",
                "time_of_day": "afternoon",
                "time_expr": {
                    "text": "buổi chiều",
                    "anchor": "previous_scene",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": [{"character": second_id, "mode": "active"}],
                "summary": f"Ngoài sân giếng, câu chuyện riêng ở chương {chapter_num} bị bỏ ngỏ.",
            },
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Ngọc ngồi xuống chiếu ăn cơm cùng mọi người.",
                "participants": [first_id],
                "kind": "action",
                "quote": _QUOTE_ONE,
            },
            {
                "scene_index": 2,
                "content": "Khoa nói thật chuyện mình đã nghỉ việc ở ngân hàng.",
                "participants": [first_id, second_id] if second_id != first_id else [first_id],
                "kind": "reveal",
                "quote": _QUOTE_TWO,
            },
        ],
        "chapter_summary": chapter_summary,
        "one_line": f"Tóm tắt một dòng chương {chapter_num}: bữa cơm gia đình và chuyện nghỉ việc.",
        "new_names": [],
        "ends_at": {
            "location": "Sân giếng",
            "hanging": f"Khoản tiền thiếu cho quán cà phê ở cuối chương {chapter_num}.",
        },
    }
    return json.dumps(payload, ensure_ascii=False)


def _make_role_transport(
    *,
    fail_outline_once_on_chapter: int | None = None,
    fail_outline_k5_always_on_chapter: int | None = None,
    fail_summarize_always_on_chapter: int | None = None,
    proposed_new_characters: list[str] | None = None,
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []
    outline_failed_chapters: set[int] = set()

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        messages = body.get("messages") or []
        role = _detect_role(messages)
        first_prompt = "\n\n".join(str(m.get("content") or "") for m in messages)
        chapter_num = _extract_chapter_number(first_prompt)
        calls.append({"role": role, "chapter_num": chapter_num, "body": body})

        if role == "outline":
            if (
                fail_outline_once_on_chapter == chapter_num
                and chapter_num not in outline_failed_chapters
            ):
                outline_failed_chapters.add(chapter_num)
                content = "{json hong o lan dau"
            elif fail_outline_k5_always_on_chapter == chapter_num:
                content = _build_valid_outline_json(
                    first_prompt,
                    chapter_num,
                    only_one_scene=True,
                    proposed_new_characters=proposed_new_characters,
                )
            else:
                content = _build_valid_outline_json(
                    first_prompt,
                    chapter_num,
                    proposed_new_characters=proposed_new_characters,
                )
        elif role == "brief":
            content = _build_valid_brief_json(first_prompt)
        elif role == "draft":
            content = _build_draft_text(chapter_num)
        elif role == "refine":
            content = _build_draft_text(chapter_num)
        elif role == "update_state":
            content = json.dumps(
                {
                    "review": "Không có thay đổi.",
                    "state_changes": [],
                    "relation_changes": [],
                    "goal_changes": [],
                },
                ensure_ascii=False,
            )
        else:
            if fail_summarize_always_on_chapter == chapter_num:
                content = '{"scenes": "sai_khuon"}'
            else:
                content = _build_valid_summary_json(first_prompt, chapter_num)

        if body.get("stream"):
            chunk_json = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 60},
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
                        "message": {"content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 60},
            },
        )

    return httpx.MockTransport(_handler), calls


def _read_csv_rows(csv_path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with open(csv_path, "r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames is not None
        return list(reader.fieldnames), list(reader)


def test_b1_three_chapters_csv_and_done(tmp_path: Path) -> None:
    out_dir = tmp_path / "b1_out"
    transport, _ = _make_role_transport()

    result_dir = run_batch(
        _BATCH_SCENARIO_PATH,
        chapters=3,
        out_dir=out_dir,
        config=_TEST_AI_CONFIG,
        transport=transport,
    )

    assert result_dir == out_dir
    csv_path = out_dir / "batch_metrics.csv"
    db_path = out_dir / "novelapp.db"
    assert csv_path.is_file()
    assert db_path.is_file()

    columns, rows = _read_csv_rows(csv_path)
    assert columns == _EXPECTED_CSV_COLUMNS
    assert len(rows) == 3
    assert [int(r["chapter_number"]) for r in rows] == [1, 2, 3]
    for r in rows:
        assert int(r["words"]) > 0
        assert r["length_flag"] == "short"
        assert int(r["retried_steps"]) == 0
        assert int(r["fell_back_steps"]) == 0
        assert int(r["input_tokens"]) == 720
        assert int(r["output_tokens"]) == 360
        assert int(r["elapsed_ms"]) >= 0

    conn = open_database(db_path)
    try:
        books = list_books(conn)
        assert len(books) == 1
        chapters = list_chapters(conn, int(books[0]["id"]))
        assert len(chapters) == 3
        for ch in chapters:
            runs = list_writing_runs(conn, int(ch["id"]))
            assert len(runs) == 1
            assert runs[0]["status"] == "done"
    finally:
        conn.close()


def test_b2_real_database_untouched(tmp_path: Path) -> None:
    real_db_path = _REPO_ROOT / "data" / "novelapp.db"
    db_hash_before = _sha256_or_none(real_db_path)

    out_dir = tmp_path / "b2_out"
    transport, _ = _make_role_transport()

    run_batch(
        _BATCH_SCENARIO_PATH,
        chapters=3,
        out_dir=out_dir,
        config=_TEST_AI_CONFIG,
        transport=transport,
    )

    assert _sha256_or_none(real_db_path) == db_hash_before


def test_b3_chapter_2_inputs_carry_summary_and_hanging(tmp_path: Path) -> None:
    out_dir = tmp_path / "b3_out"
    transport, _ = _make_role_transport()

    run_batch(
        _BATCH_SCENARIO_PATH,
        chapters=3,
        out_dir=out_dir,
        config=_TEST_AI_CONFIG,
        transport=transport,
    )

    conn = open_database(out_dir / "novelapp.db")
    try:
        book_id = int(list_books(conn)[0]["id"])
        chapters = list_chapters(conn, book_id)
        ch2_steps = list_writing_steps(conn, chapter_id=int(chapters[1]["id"]))

        ch2_outline_step = next(s for s in ch2_steps if s["role"] == "outline")
        ch2_outline_detail = get_writing_step(conn, int(ch2_outline_step["id"]))
        ch2_outline_prompt = str(ch2_outline_detail["input_json"]["messages"][0]["content"])
        assert "## Tóm tắt chương gần" in ch2_outline_prompt
        assert "Ở chương 1, mọi người ngồi quây quần" in ch2_outline_prompt
        assert "- Việc đang dở: Khoản tiền thiếu cho quán cà phê ở cuối chương 1." in ch2_outline_prompt

        ch2_draft_step = next(s for s in ch2_steps if s["role"] == "draft")
        ch2_draft_detail = get_writing_step(conn, int(ch2_draft_step["id"]))
        ch2_draft_prompt = str(ch2_draft_detail["input_json"]["messages"][1]["content"])
        assert "Nối từ: Khoản tiền thiếu cho quán cà phê ở cuối chương 1." in ch2_draft_prompt
    finally:
        conn.close()


def test_b4_seeded_world_and_no_traps_in_inputs(tmp_path: Path) -> None:
    out_dir = tmp_path / "b4_out"
    transport, _ = _make_role_transport()

    run_batch(
        _BATCH_SCENARIO_PATH,
        chapters=3,
        out_dir=out_dir,
        config=_TEST_AI_CONFIG,
        transport=transport,
    )

    scenario_data = tomllib.loads(_BATCH_SCENARIO_PATH.read_text(encoding="utf-8"))
    traps = [str(t) for t in scenario_data["traps"]]

    conn = open_database(out_dir / "novelapp.db")
    try:
        books = list_books(conn)
        assert len(books) == 1
        book_id = int(books[0]["id"])
        assert books[0]["title"] == "batch_01_family"
        assert books[0]["description"] == scenario_data["genre"]

        chars = list_characters(conn, book_id)
        assert [c["name"] for c in chars] == ["Ngọc", "Thành", "Hiền", "Khoa", "Lan"]
        ngoc_id = next(int(c["id"]) for c in chars if c["name"] == "Ngọc")
        profile = get_setting_profile(conn, book_id)
        assert profile["pov_character_id"] == ngoc_id

        terms = list_address_terms(conn, book_id)
        assert len(terms) == len(scenario_data["address_terms"])

        facts = list_fixed_facts(conn, book_id)
        assert [f["content"] for f in facts] == scenario_data["fixed_facts"]

        all_steps = list_writing_steps(conn, book_id=book_id)
        for st in all_steps:
            detail = get_writing_step(conn, int(st["id"]))
            raw_input = json.dumps(detail["input_json"], ensure_ascii=False)
            for trap in traps:
                assert trap not in raw_input
    finally:
        conn.close()


def test_b5_invalid_chapters_does_not_create_dir(tmp_path: Path) -> None:
    out_too_many = tmp_path / "too_many"
    transport, _ = _make_role_transport()

    with pytest.raises(ValueError, match="File sách mẫu chỉ có 5 định hướng, không đủ cho 6 chương."):
        run_batch(
            _BATCH_SCENARIO_PATH,
            chapters=6,
            out_dir=out_too_many,
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
    assert not out_too_many.exists()

    out_zero = tmp_path / "zero"
    with pytest.raises(ValueError):
        run_batch(
            _BATCH_SCENARIO_PATH,
            chapters=0,
            out_dir=out_zero,
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
    assert not out_zero.exists()


def test_b6_invalid_switches_does_not_create_dir(tmp_path: Path) -> None:
    transport, _ = _make_role_transport()

    out_unknown = tmp_path / "unknown_switch"
    with pytest.raises(ValueError, match="Công tắc không hợp lệ: 'unknown_key'."):
        run_batch(
            _BATCH_SCENARIO_PATH,
            chapters=1,
            switches="unknown_key=true",
            out_dir=out_unknown,
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
    assert not out_unknown.exists()

    out_complex = tmp_path / "complex_switch"
    with pytest.raises(ValueError, match="Công tắc không hợp lệ: 'role_models'."):
        run_batch(
            _BATCH_SCENARIO_PATH,
            chapters=1,
            switches={"role_models": {}},
            out_dir=out_complex,
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
    assert not out_complex.exists()

    out_bad_val = tmp_path / "bad_value"
    with pytest.raises(ValueError, match="Độ dài chương"):
        run_batch(
            _BATCH_SCENARIO_PATH,
            chapters=1,
            switches="chapter_length_words=100",
            out_dir=out_bad_val,
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
    assert not out_bad_val.exists()


def test_b7_switches_chapter_length_words_1500(tmp_path: Path) -> None:
    out_dir = tmp_path / "len_1500"
    transport, _ = _make_role_transport()

    run_batch(
        _BATCH_SCENARIO_PATH,
        chapters=1,
        switches="chapter_length_words=1500",
        out_dir=out_dir,
        config=_TEST_AI_CONFIG,
        transport=transport,
    )

    conn = open_database(out_dir / "novelapp.db")
    try:
        books = list_books(conn)
        book_id = int(books[0]["id"])
        preset = get_effective_preset(conn, book_id)
        assert preset["chapter_length_words"] == 1500

        steps = list_writing_steps(conn, book_id=book_id)
        draft_step = next(s for s in steps if s["role"] == "draft")
        draft_detail = get_writing_step(conn, int(draft_step["id"]))
        draft_prompt = str(draft_detail["input_json"]["messages"][1]["content"])
        assert "1500" in draft_prompt
    finally:
        conn.close()


def test_b8_chapter_2_error_preserves_chapter_1_csv(tmp_path: Path) -> None:
    out_dir = tmp_path / "err_ch2"
    transport, _ = _make_role_transport(fail_summarize_always_on_chapter=2)

    with pytest.raises(RuntimeError) as exc_info:
        run_batch(
            _BATCH_SCENARIO_PATH,
            chapters=3,
            out_dir=out_dir,
            config=_TEST_AI_CONFIG,
            transport=transport,
        )

    msg = str(exc_info.value)
    assert "Chương 2 dừng ở bước 'summarizing':" in msg
    assert f"Kết quả các chương trước ở {out_dir}." in msg

    csv_path = out_dir / "batch_metrics.csv"
    assert csv_path.is_file()
    columns, rows = _read_csv_rows(csv_path)
    assert columns == _EXPECTED_CSV_COLUMNS
    assert len(rows) == 1
    assert int(rows[0]["chapter_number"]) == 1


def test_b9_retried_steps_counted_in_csv(tmp_path: Path) -> None:
    out_dir = tmp_path / "retry_ch1"
    transport, _ = _make_role_transport(fail_outline_once_on_chapter=1)

    run_batch(
        _BATCH_SCENARIO_PATH,
        chapters=1,
        out_dir=out_dir,
        config=_TEST_AI_CONFIG,
        transport=transport,
    )

    _, rows = _read_csv_rows(out_dir / "batch_metrics.csv")
    assert len(rows) == 1
    assert int(rows[0]["retried_steps"]) >= 1
    assert int(rows[0]["fell_back_steps"]) == 0


def test_b10_existing_db_in_out_dir_raises_without_modifying(tmp_path: Path) -> None:
    out_dir = tmp_path / "existing_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    existing_db = out_dir / "novelapp.db"
    sentinel_bytes = b"not-empty-existing-db"
    existing_db.write_bytes(sentinel_bytes)

    transport, calls = _make_role_transport()
    with pytest.raises(ValueError, match="Thư mục kết quả đã có novelapp.db, chọn thư mục khác."):
        run_batch(
            _BATCH_SCENARIO_PATH,
            chapters=1,
            out_dir=out_dir,
            config=_TEST_AI_CONFIG,
            transport=transport,
        )

    assert existing_db.read_bytes() == sentinel_bytes
    assert calls == []


def test_b11_cli_main_and_subprocess_errors(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out_dir = tmp_path / "cli_ok"
    transport, _ = _make_role_transport()

    code = main(
        [
            "--scenario",
            str(_BATCH_SCENARIO_PATH),
            "--chapters",
            "3",
            "--out",
            str(out_dir),
        ],
        config=_TEST_AI_CONFIG,
        transport=transport,
    )
    captured = capsys.readouterr()
    assert code == 0
    assert f"Xong 3 chương. Kết quả: {out_dir}" in captured.out
    assert (out_dir / "batch_metrics.csv").is_file()

    err_code = main(
        [
            "--scenario",
            str(_BATCH_SCENARIO_PATH),
            "--chapters",
            "0",
            "--out",
            str(tmp_path / "cli_err"),
        ],
        config=_TEST_AI_CONFIG,
        transport=transport,
    )
    err_captured = capsys.readouterr()
    assert err_code == 1
    assert err_captured.err.strip() != ""

    sub_env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONUTF8", "PYTHONIOENCODING")
    }
    sub_env["PYTHONUTF8"] = "0"

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.run_batch",
            "--scenario",
            str(_BATCH_SCENARIO_PATH),
            "--chapters",
            "99",
            "--out",
            str(tmp_path / "sub_err"),
        ],
        cwd=str(_REPO_ROOT),
        env=sub_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 1
    assert "không đủ cho 99 chương" in proc.stderr


def test_b11_cli_success_reconfigures_cp1252_stdout_to_utf8(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    buf = io.BytesIO()
    fake_stdout = io.TextIOWrapper(buf, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", fake_stdout)

    out_dir = tmp_path / "cli_cp1252"
    transport, _ = _make_role_transport()

    code = main(
        [
            "--scenario",
            str(_BATCH_SCENARIO_PATH),
            "--chapters",
            "3",
            "--out",
            str(out_dir),
        ],
        config=_TEST_AI_CONFIG,
        transport=transport,
    )
    assert code == 0
    fake_stdout.flush()
    decoded = buf.getvalue().decode("utf-8")
    assert "Xong 3 chương" in decoded
    assert f"Xong 3 chương. Kết quả: {out_dir}" in decoded


def test_b12_dev_01_family_meal_unchanged() -> None:
    dev_hash = _sha256_or_none(_DEV_01_SCENARIO_PATH)
    assert dev_hash is not None
    dev_data = tomllib.loads(_DEV_01_SCENARIO_PATH.read_text(encoding="utf-8"))
    assert dev_data["scenario_id"] == "dev_01_family_meal"
    assert "direction" in dev_data
    assert "directions" not in dev_data


def test_default_out_dir_uses_scenario_and_timestamp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(run_batch_mod, "_DEFAULT_RESULTS_DIR", tmp_path / "default_batch")
    transport, _ = _make_role_transport()

    result_dir = run_batch(
        _BATCH_SCENARIO_PATH,
        chapters=1,
        config=_TEST_AI_CONFIG,
        transport=transport,
    )
    assert result_dir.parent == tmp_path / "default_batch"
    assert re.fullmatch(r"batch_01_family_\d{8}_\d{6}", result_dir.name) is not None
    assert (result_dir / "batch_metrics.csv").is_file()
    assert (result_dir / "novelapp.db").is_file()


def test_missing_config_raises_before_creating_out_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out_dir = tmp_path / "no_config_out"
    monkeypatch.setattr(
        "app.config._default_config_path",
        lambda: tmp_path / "nonexistent_config.toml",
    )
    with pytest.raises(Exception, match="Chưa có cấu hình khóa"):
        run_batch(
            _BATCH_SCENARIO_PATH,
            chapters=1,
            out_dir=out_dir,
            config=None,
        )
    assert not out_dir.exists()


def test_world_validation_error_stops_before_ai(tmp_path: Path) -> None:
    bad_toml = tmp_path / "bad_world.toml"
    bad_toml.write_text(
        """
scenario_id = "bad_world"
genre = "thử lỗi"
target_words = 3000
directions = ["Định hướng chương 1."]

[setting_profile]
cultural_sphere = "vn_indigenous"
temporal_era = "contemporary_modern"
world_rule_mode = "invalid_mode"
narrative_pov = "third_limited"
""",
        encoding="utf-8",
    )
    out_dir = tmp_path / "bad_world_out"
    transport, calls = _make_role_transport()

    with pytest.raises(ValueError, match="setting_profile"):
        run_batch(
            bad_toml,
            chapters=1,
            out_dir=out_dir,
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
    assert calls == []


def test_fell_back_steps_counted_in_csv(tmp_path: Path) -> None:
    out_dir = tmp_path / "fell_back_ch1"
    transport, _ = _make_role_transport(fail_outline_k5_always_on_chapter=1)

    run_batch(
        _BATCH_SCENARIO_PATH,
        chapters=1,
        out_dir=out_dir,
        config=_TEST_AI_CONFIG,
        transport=transport,
    )

    _, rows = _read_csv_rows(out_dir / "batch_metrics.csv")
    assert len(rows) == 1
    assert int(rows[0]["retried_steps"]) == 1
    assert int(rows[0]["fell_back_steps"]) == 1


def test_default_preset_uses_scenario_target_words(tmp_path: Path) -> None:
    out_dir = tmp_path / "default_target_words"
    transport, _ = _make_role_transport()

    run_batch(
        _BATCH_SCENARIO_PATH,
        chapters=1,
        out_dir=out_dir,
        config=_TEST_AI_CONFIG,
        transport=transport,
    )

    conn = open_database(out_dir / "novelapp.db")
    try:
        book_id = int(list_books(conn)[0]["id"])
        preset = get_effective_preset(conn, book_id)
        assert preset["chapter_length_words"] == 3000

        steps = list_writing_steps(conn, book_id=book_id)
        draft_step = next(s for s in steps if s["role"] == "draft")
        draft_detail = get_writing_step(conn, int(draft_step["id"]))
        draft_prompt = str(draft_detail["input_json"]["messages"][1]["content"])
        assert "3000" in draft_prompt
    finally:
        conn.close()


def test_proposed_new_character_not_accepted_on_approve(tmp_path: Path) -> None:
    out_dir = tmp_path / "proposed_char"
    transport, _ = _make_role_transport(proposed_new_characters=["Chú Ba"])

    run_batch(
        _BATCH_SCENARIO_PATH,
        chapters=1,
        out_dir=out_dir,
        config=_TEST_AI_CONFIG,
        transport=transport,
    )

    scenario_data = tomllib.loads(_BATCH_SCENARIO_PATH.read_text(encoding="utf-8"))
    conn = open_database(out_dir / "novelapp.db")
    try:
        book_id = int(list_books(conn)[0]["id"])
        chars = list_characters(conn, book_id)
        assert len(chars) == len(scenario_data["characters"])
        assert "Chú Ba" not in [c["name"] for c in chars]

        chapters = list_chapters(conn, book_id)
        plan = get_chapter_plan(conn, int(chapters[0]["id"]))
        assert plan is not None
        assert plan["outline_json"]["proposals"]["new_characters"] == ["Chú Ba"]
    finally:
        conn.close()
