"""Bộ kiểm thử GD7-NV16d (Q199): brief gọt câu lộ bí mật khỏi phần hồ sơ luôn gửi."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any
import unicodedata

import httpx

from app.pipeline import (
    approve_outline,
    build_draft_prompt,
    build_fallback_brief,
    check_brief,
    create_writing_run,
    get_chapter_plan,
    get_writing_step,
    list_writing_steps,
    render_brief_text,
    run_brief,
)
from app.preset import get_effective_preset, update_preset
from app.storage import create_book, create_chapter, open_database
from app.world import (
    create_character,
    create_character_pair,
    create_relation,
    create_state_row,
    update_setting_profile,
)
from tests.beats_helpers import make_beat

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
            "api_key": "sk-mock-q199",
        }
    ],
    "model": [
        {"name": "model-chinh", "provider": "mock", "max_output_tokens": 65536},
    ],
}


def _make_queued_transport(responses: list[dict[str, Any]]):
    recorded: list[dict[str, Any]] = []
    queue = list(responses)

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise AssertionError("Hết câu trả lời trong hàng đợi MockTransport.")
        spec = queue.pop(0)
        content = str(spec.get("content", ""))
        if body.get("stream"):
            chunk = json.dumps(
                {
                    "choices": [{"delta": {"content": content}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 40, "completion_tokens": 20},
                },
                ensure_ascii=False,
            )
            return httpx.Response(
                200,
                content=f"data: {chunk}\n\ndata: [DONE]\n\n".encode("utf-8"),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 40, "completion_tokens": 20},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _make_outline(scenes: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "chapter_goal": "Kiểm thử gọt câu lộ bí mật Q199.",
        "time_plan": {"gap_days": 1, "certainty": "exact", "note": ""},
        "scenes": scenes,
        "ends_on": {"kind": "lửng", "text": "Cơn gió lùa qua hiên nhà."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _make_scene(
    scene_index: int,
    *,
    pov: str,
    present: list[str],
    beats: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "scene_index": scene_index,
        "day_offset": 0,
        "flashback_day": None,
        "time_of_day": "morning",
        "location": "Sân gạch",
        "pov": pov,
        "present": present,
        "purpose": "Đối thoại.",
        "beats": beats if beats is not None else [],
    }


def _seed_plan(conn: sqlite3.Connection, chapter_id: int, outline: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
        "VALUES (?, ?, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
        (chapter_id, json.dumps(outline, ensure_ascii=False)),
    )
    conn.commit()


def _make_person_entry(
    char_ref: str,
    *,
    presence: str = "main",
    outward: str = "",
    withheld: list[str] | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "character": char_ref,
        "presence": presence,
        "who": "",
        "looks": "",
        "past": "",
        "now": "tay cầm chén trà",
        "wants": {"what": "hỏi thăm", "from": "", "how": "nói nhỏ", "stance": "việc riêng"},
        "pressure": "",
        "voice": "",
        "outward": outward,
        "grasp": "",
        "knows": "",
        "not_knows": "",
        "misbelief": "",
        "may_guess": "",
    }
    if withheld is not None:
        entry["withheld"] = withheld
    return entry


def test_q199_1_main_field1_withheld_order_cleanup_and_empty_field(
    tmp_path: Path,
) -> None:
    """Ý 1: Gọt 1 câu ở mảng 1 người tương tác chính giữ đúng thứ tự câu còn lại, nới khoảng trắng/dấu chấm, bỏ nhãn khi mảng trống."""
    conn = open_database(tmp_path / "q199_1.db")
    try:
        book_id = int(create_book(conn, "Sách Q199 ý 1")["id"])
        an = create_character(
            conn,
            book_id,
            {
                "name": "An",
                "tier": "main",
                "core_json": {
                    "identity": "An làm kế toán ở xưởng.",
                    "knowledge_voice": "An nói chậm và rõ.",
                },
            },
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "main",
                "core_json": {
                    "identity": (
                        "Bình làm thợ mộc ở phố Nam. "
                        "Bình là con út của ông chủ kho bị đốt năm ngoái. "
                        "Bình thuận tay trái."
                    ),
                    "knowledge_voice": (
                        "Bình rành gỗ lim và mộng ghép. "
                        "Bình ít nói trước người lạ."
                    ),
                },
            },
        )
        chi = create_character(
            conn,
            book_id,
            {
                "name": "Chi",
                "tier": "support",
                "core_json": {
                    "identity": "Chi là người đưa thư bí mật.",
                    "knowledge_voice": "Chi thuộc đường hẻm cũ.",
                },
            },
        )
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{an['id']}",
                    present=[f"C-{an['id']}", f"C-{binh['id']}", f"C-{chi['id']}"],
                )
            ]
        )
        _seed_plan(conn, int(ch1["id"]), outline)

        # Kiểm biến thể NFD + khoảng trắng kép + thiếu dấu chấm cuối
        nfd_no_dot = unicodedata.normalize(
            "NFD", "Bình   là con út của ông chủ kho bị đốt năm ngoái"
        )
        ai_brief = {
            "frame": {"now": "Sáng sớm", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân gạch",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(f"C-{an['id']}"),
                        _make_person_entry(
                            f"C-{binh['id']}",
                            outward="giữ nét mặt điềm nhiên",
                            withheld=[nfd_no_dot],
                        ),
                        _make_person_entry(
                            f"C-{chi['id']}",
                            outward="nhìn ra cổng",
                            withheld=["Chi là người đưa thư bí mật."],
                        ),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [],
                }
            ],
            "used_ids": [],
        }
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(ai_brief, ensure_ascii=False)}]
        )
        run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=transport)

        preset = get_effective_preset(conn, book_id)
        draft_prompt = build_draft_prompt(conn, int(ch1["id"]), outline, preset)
        plan = get_chapter_plan(conn, int(ch1["id"]))
        assert plan is not None
        brief_text = plan["brief_text"]

        assert "ông chủ kho bị đốt năm ngoái" not in draft_prompt
        assert "ông chủ kho bị đốt năm ngoái" not in brief_text
        assert "  Thông tin cơ bản: Bình làm thợ mộc ở phố Nam. Bình thuận tay trái." in brief_text
        assert "  " not in "Bình làm thợ mộc ở phố Nam. Bình thuận tay trái."
        assert "\n\n\n" not in brief_text

        pos_f1 = draft_prompt.index("Bình làm thợ mộc ở phố Nam. Bình thuận tay trái.")
        pos_f2 = draft_prompt.index(
            "Vốn sống và cách thể hiện: Bình rành gỗ lim và mộng ghép. Bình ít nói trước người lạ."
        )
        assert pos_f1 < pos_f2

        # Chi bị gọt sạch mảng 1 -> bỏ hẳn dòng nhãn Thông tin cơ bản, vẫn giữ mảng 2
        chi_section = brief_text.split("- Chi\n", 1)[1]
        assert "Thông tin cơ bản:" not in chi_section
        assert "  Vốn sống và cách thể hiện: Chi thuộc đường hẻm cũ." in chi_section
    finally:
        conn.close()


def test_q199_2_dual_card_withheld_by_either_person_and_duplicate_removal(
    tmp_path: Path,
) -> None:
    """Ý 2: Câu thẻ đôi gọt dưới tên một trong hai người bị bỏ khỏi thẻ đôi; câu lặp mảng 1 + thẻ đôi bỏ ở cả hai; gọt hết thẻ đôi thì bỏ Quan hệ."""
    conn = open_database(tmp_path / "q199_2.db")
    try:
        book_id = int(create_book(conn, "Sách Q199 ý 2")["id"])
        an = create_character(
            conn,
            book_id,
            {
                "name": "An",
                "tier": "main",
                "core_json": {
                    "identity": "An làm ở hiệu thuốc. An từng nhận mật thư đêm rằm ở bến đò."
                },
            },
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "main",
                "core_json": {"identity": "Bình coi kho gạo."},
            },
        )
        chi = create_character(
            conn,
            book_id,
            {
                "name": "Chi",
                "tier": "support",
                "core_json": {"identity": "Chi bán trà."},
            },
        )
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": an["id"],
                "second_character_id": binh["id"],
                "shared_history": (
                    "Cùng học tiểu học ở huyện. "
                    "An từng nhận mật thư đêm rằm ở bến đò."
                ),
            },
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": binh["id"],
                "to_character_id": an["id"],
                "bond_role": "Bạn cũ",
                "note": "Giữ bí mật chiếc chìa khóa đồng. Vẫn chào hỏi bình thường.",
            },
        )
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": an["id"],
                "second_character_id": chi["id"],
                "shared_history": "Quen khi giao mật lệnh năm trước.",
            },
        )

        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{an['id']}",
                    present=[f"C-{an['id']}", f"C-{binh['id']}", f"C-{chi['id']}"],
                )
            ]
        )
        _seed_plan(conn, int(ch1["id"]), outline)

        ai_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân gạch",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(
                            f"C-{an['id']}",
                            withheld=[
                                "An từng nhận mật thư đêm rằm ở bến đò.",
                                "Giữ bí mật chiếc chìa khóa đồng.",
                            ],
                        ),
                        _make_person_entry(
                            f"C-{binh['id']}",
                            outward="đứng khoanh tay",
                        ),
                        _make_person_entry(
                            f"C-{chi['id']}",
                            outward="ngồi rót trà",
                            withheld=["Quen khi giao mật lệnh năm trước."],
                        ),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [],
                }
            ],
            "used_ids": [],
        }
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(ai_brief, ensure_ascii=False)}]
        )
        run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=transport)
        draft_prompt = build_draft_prompt(
            conn, int(ch1["id"]), outline, get_effective_preset(conn, book_id)
        )

        assert "mật thư đêm rằm ở bến đò" not in draft_prompt
        assert "chiếc chìa khóa đồng" not in draft_prompt
        assert "giao mật lệnh năm trước" not in draft_prompt
        assert "An làm ở hiệu thuốc." in draft_prompt
        assert "An và Bình: Cùng học tiểu học ở huyện." in draft_prompt
        assert "Bình với An: Bạn cũ — Vẫn chào hỏi bình thường." in draft_prompt
        assert "An và Chi" not in draft_prompt
    finally:
        conn.close()


def test_q199_3_multi_scene_withheld_in_scene2_absent_everywhere(
    tmp_path: Path,
) -> None:
    """Ý 3: Người có mặt ở cả cảnh 1 và cảnh 2, câu chỉ gọt ở cảnh 2 không được lọt qua bản in ở cảnh 1."""
    conn = open_database(tmp_path / "q199_3.db")
    try:
        book_id = int(create_book(conn, "Sách Q199 ý 3")["id"])
        an = create_character(
            conn, book_id, {"name": "An", "tier": "main", "core_json": {"identity": "An ở quán."}}
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "main",
                "core_json": {
                    "identity": "Bình bán vải. Bình giấu gia phả dưới đáy hòm gỗ.",
                    "knowledge_voice": "Bình nói giọng trầm.",
                },
            },
        )
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [
                _make_scene(1, pov=f"C-{an['id']}", present=[f"C-{an['id']}", f"C-{binh['id']}"]),
                _make_scene(2, pov=f"C-{an['id']}", present=[f"C-{an['id']}", f"C-{binh['id']}"]),
            ]
        )
        _seed_plan(conn, int(ch1["id"]), outline)

        ai_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Quán nước",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(f"C-{an['id']}"),
                        _make_person_entry(f"C-{binh['id']}", outward="nhìn quanh"),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [],
                },
                {
                    "scene_index": 2,
                    "setting": "Trong kho",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(f"C-{an['id']}"),
                        _make_person_entry(
                            f"C-{binh['id']}",
                            outward="đứng chắn trước hòm gỗ",
                            withheld=["Bình giấu gia phả dưới đáy hòm gỗ."],
                        ),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [],
                },
            ],
            "used_ids": [],
        }
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(ai_brief, ensure_ascii=False)}]
        )
        run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=transport)
        draft_prompt = build_draft_prompt(
            conn, int(ch1["id"]), outline, get_effective_preset(conn, book_id)
        )

        assert "gia phả dưới đáy hòm gỗ" not in draft_prompt
        assert "Bình bán vải." in draft_prompt
        assert "Bình nói giọng trầm." in draft_prompt
    finally:
        conn.close()


def test_q199_4_other_character_sentence_is_b6_error_and_repaired(
    tmp_path: Path,
) -> None:
    """Ý 4: Câu chỉ có trong hồ sơ người B nhưng đặt trong withheld của người A là lỗi B6, đi đường sửa B2–B4/B6."""
    conn = open_database(tmp_path / "q199_4.db")
    try:
        book_id = int(create_book(conn, "Sách Q199 ý 4")["id"])
        an = create_character(
            conn, book_id, {"name": "An", "tier": "main", "core_json": {"identity": "An ở bến."}}
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "main",
                "core_json": {"identity": "Bình từng mất chiếc nhẫn bạc của mẹ."},
            },
        )
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [_make_scene(1, pov=f"C-{an['id']}", present=[f"C-{an['id']}", f"C-{binh['id']}"])]
        )
        _seed_plan(conn, int(ch1["id"]), outline)

        bad_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(
                            f"C-{an['id']}",
                            withheld=["Bình từng mất chiếc nhẫn bạc của mẹ."],
                        ),
                        _make_person_entry(f"C-{binh['id']}", outward="nhìn đi chỗ khác"),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [],
                }
            ],
            "used_ids": [],
        }

        errs = check_brief(
            bad_brief,
            {"used_ids": []},
            {1: [int(an["id"]), int(binh["id"])]},
            outline=outline,
            connection=conn,
            chapter_id=int(ch1["id"]),
        )
        assert [e["code"] for e in errs] == ["B6"]
        assert f"C-{an['id']}" in errs[0]["message"]

        transport, recorded = _make_queued_transport(
            [{"content": json.dumps(bad_brief, ensure_ascii=False)}]
        )
        repaired = run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=transport)
        assert len(recorded) == 1
        assert repaired["scenes"][0]["people"][0]["withheld"] == []
        gate_errs = list_writing_steps(conn, chapter_id=int(ch1["id"]))[0][
            "gate_results_json"
        ][0]["errors"]
        assert [e["code"] for e in gate_errs] == ["B6"]
        plan = get_chapter_plan(conn, int(ch1["id"]))
        assert plan is not None
        assert "Bình từng mất chiếc nhẫn bạc của mẹ." in plan["brief_text"]
    finally:
        conn.close()


def test_q199_5_nonexistent_wrong_wording_select_field_and_bad_shape(
    tmp_path: Path,
) -> None:
    """Ý 5: Câu không có nguyên văn (bịa, khác chữ, nằm ở mảng chọn gửi) bị bắt B6; sai kiểu withheld bị bắt lỗi json."""
    conn = open_database(tmp_path / "q199_5.db")
    try:
        book_id = int(create_book(conn, "Sách Q199 ý 5")["id"])
        an = create_character(
            conn,
            book_id,
            {
                "name": "An",
                "tier": "main",
                "core_json": {
                    "identity": "An giữ sổ sách của hội.",
                    "backstory": "An từng bỏ trốn khỏi trại lính.",
                },
            },
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "main",
                "core_json": {
                    "identity": "Bình là thợ rèn ở cổng Đông.",
                    "inner_nature": "Bình luôn sợ bị lộ tên thật.",
                },
            },
        )
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [_make_scene(1, pov=f"C-{an['id']}", present=[f"C-{an['id']}", f"C-{binh['id']}"])]
        )
        _seed_plan(conn, int(ch1["id"]), outline)

        # Bịa câu + sai chữ + lấy từ mảng select (backstory) + lấy từ inner_nature của non-POV -> đều B6
        bad_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(
                            f"C-{an['id']}",
                            withheld=[
                                "Câu hoàn toàn bịa không có trong hồ sơ.",
                                "An giữ sổ sách của phường.",
                                "An từng bỏ trốn khỏi trại lính.",
                            ],
                        ),
                        _make_person_entry(
                            f"C-{binh['id']}",
                            outward="đặt búa xuống",
                            withheld=["Bình luôn sợ bị lộ tên thật."],
                        ),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [],
                }
            ],
            "used_ids": [],
        }
        errs = check_brief(
            bad_brief,
            {"used_ids": []},
            {1: [int(an["id"]), int(binh["id"])]},
            outline=outline,
            connection=conn,
            chapter_id=int(ch1["id"]),
        )
        assert len(errs) == 4
        assert all(e["code"] == "B6" for e in errs)

        # Sai khuôn JSON (withheld là chuỗi thay vì danh sách chuỗi) -> retry rồi fell_back
        bad_shape = json.loads(json.dumps(bad_brief))
        bad_shape["scenes"][0]["people"][0]["withheld"] = "không phải danh sách"
        bad_shape["scenes"][0]["people"][1]["withheld"] = []
        transport, recorded = _make_queued_transport(
            [
                {"content": json.dumps(bad_shape, ensure_ascii=False)},
                {"content": json.dumps(bad_shape, ensure_ascii=False)},
            ]
        )
        run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=transport)
        assert len(recorded) == 2
        steps = list_writing_steps(conn, chapter_id=int(ch1["id"]))
        assert steps[0]["gate_results_json"][0]["result"] == "fell_back"
        assert steps[0]["gate_results_json"][0]["errors"][0]["code"] == "json"
    finally:
        conn.close()


def test_q199_6_missing_or_empty_withheld_identical_to_baseline(
    tmp_path: Path,
) -> None:
    """Ý 6: withheld thiếu hoặc rỗng cho ra bản văn và prompt vai viết giống hệt nhau."""
    conn = open_database(tmp_path / "q199_6.db")
    try:
        book_id = int(create_book(conn, "Sách Q199 ý 6")["id"])
        an = create_character(
            conn,
            book_id,
            {
                "name": "An",
                "tier": "main",
                "core_json": {
                    "identity": "An làm giáo viên.",
                    "knowledge_voice": "An nói nhẹ nhàng.",
                    "inner_nature": "An giữ nếp sống ngay thẳng.",
                },
            },
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "main",
                "core_json": {
                    "identity": "Bình bán sách cũ.",
                    "knowledge_voice": "Bình nhớ tên sách rất nhanh.",
                },
            },
        )
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": an["id"],
                "second_character_id": binh["id"],
                "shared_history": "Quen từ hồi học đại học.",
            },
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{an['id']}",
                    present=[f"C-{an['id']}", f"C-{binh['id']}"],
                    beats=[make_beat("Trao đổi sách.", actors=[f"C-{an['id']}"])],
                )
            ]
        )
        _seed_plan(conn, int(ch1["id"]), outline)
        preset = get_effective_preset(conn, book_id)

        brief_missing = {
            "frame": {"now": "Chiều", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Hiệu sách",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(f"C-{an['id']}"),
                        _make_person_entry(f"C-{binh['id']}", outward="lau kệ sách"),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [{"beat": 1, "how": "An chọn sách.", "basis": "Hồ sơ An."}],
                }
            ],
            "used_ids": [],
        }
        brief_empty = json.loads(json.dumps(brief_missing))
        for p in brief_empty["scenes"][0]["people"]:
            p["withheld"] = []

        txt_missing = render_brief_text(brief_missing, conn, int(ch1["id"]), outline)
        txt_empty = render_brief_text(brief_empty, conn, int(ch1["id"]), outline)
        assert txt_missing == txt_empty

        conn.execute(
            "UPDATE chapter_plan SET brief_json = ?, brief_text = ? WHERE chapter_id = ?",
            (json.dumps(brief_missing, ensure_ascii=False), txt_missing, int(ch1["id"])),
        )
        conn.commit()
        prompt_missing = build_draft_prompt(conn, int(ch1["id"]), outline, preset)

        conn.execute(
            "UPDATE chapter_plan SET brief_json = ?, brief_text = ? WHERE chapter_id = ?",
            (json.dumps(brief_empty, ensure_ascii=False), txt_empty, int(ch1["id"])),
        )
        conn.commit()
        prompt_empty = build_draft_prompt(conn, int(ch1["id"]), outline, preset)
        assert prompt_missing == prompt_empty
    finally:
        conn.close()


def test_q199_7_fallback_sends_full_always_sent_after_brief_withheld(
    tmp_path: Path,
) -> None:
    """Ý 7: Lối lùi (tắt brief hoặc brief lỗi 2 lần) không có withheld; phần luôn gửi đi trọn kể cả câu từng gọt."""
    conn = open_database(tmp_path / "q199_7.db")
    try:
        book_id = int(create_book(conn, "Sách Q199 ý 7")["id"])
        an = create_character(
            conn, book_id, {"name": "An", "tier": "main", "core_json": {"identity": "An ở nhà."}}
        )
        secret_sentence = "Bình chính là nhân chứng duy nhất của vụ án năm xưa."
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "main",
                "core_json": {"identity": f"Bình làm nghề lái đò. {secret_sentence}"},
            },
        )
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{an['id']}",
                    present=[f"C-{an['id']}", f"C-{binh['id']}"],
                    beats=[
                        make_beat("An hỏi chuyện qua sông.", actors=[f"C-{an['id']}"]),
                        make_beat("Bình trả lời ngắn gọn.", actors=[f"C-{binh['id']}"]),
                    ],
                ),
                _make_scene(
                    2,
                    pov=f"C-{an['id']}",
                    present=[f"C-{an['id']}", f"C-{binh['id']}"],
                    beats=[
                        make_beat("An bước lên bờ.", actors=[f"C-{an['id']}"]),
                        make_beat("Bình buộc dây thuyền.", actors=[f"C-{binh['id']}"]),
                    ],
                ),
            ]
        )
        _seed_plan(conn, int(ch1["id"]), outline)

        # Trước tiên chạy brief có withheld -> câu bí mật bị bỏ
        ai_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Bến đò",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(f"C-{an['id']}"),
                        _make_person_entry(
                            f"C-{binh['id']}",
                            outward="chèo đò lặng lẽ",
                            withheld=[secret_sentence],
                        ),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [
                        {"beat": 1, "how": "An lên đò.", "basis": "Hồ sơ An."},
                        {"beat": 2, "how": "Bình đáp gọn.", "basis": "Hồ sơ Bình."},
                    ],
                },
                {
                    "scene_index": 2,
                    "setting": "Bờ bên kia",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(f"C-{an['id']}"),
                        _make_person_entry(f"C-{binh['id']}", outward="buộc dây thuyền"),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [
                        {"beat": 1, "how": "An lên bờ.", "basis": "Hồ sơ An."},
                        {"beat": 2, "how": "Bình gật đầu.", "basis": "Hồ sơ Bình."},
                    ],
                },
            ],
            "used_ids": [],
        }
        t_ok, _ = _make_queued_transport([{"content": json.dumps(ai_brief, ensure_ascii=False)}])
        run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=t_ok)
        assert secret_sentence not in get_chapter_plan(conn, int(ch1["id"]))["brief_text"]

        # Ca 1: brief lỗi 2 lần -> rơi về lối lùi gửi trọn phần luôn gửi
        t_fail2, _ = _make_queued_transport([{"content": "lỗi 1"}, {"content": "lỗi 2"}])
        fb_dict = run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=t_fail2)
        assert all("withheld" not in p for p in fb_dict["scenes"][0]["people"])
        assert secret_sentence in get_chapter_plan(conn, int(ch1["id"]))["brief_text"]

        # Chạy lại brief có withheld để xác nhận trạng thái bị gọt trước khi tắt brief_enabled
        t_ok_again, _ = _make_queued_transport([{"content": json.dumps(ai_brief, ensure_ascii=False)}])
        run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=t_ok_again)
        assert secret_sentence not in get_chapter_plan(conn, int(ch1["id"]))["brief_text"]

        # Ca 2: tắt brief_enabled -> chạy approve_outline -> draft nhận trọn câu từng gọt
        update_preset(conn, book_id, {"brief_enabled": False, "auto_refine": False, "update_state_enabled": False})
        t_off, _ = _make_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": "Bản nháp lối lùi."},
                {
                    "content": json.dumps(
                        {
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
                                    "present": [{"character": f"C-{an['id']}", "mode": "active"}],
                                    "summary": "An lên đò hỏi Bình chuyện qua sông.",
                                },
                                {
                                    "scene_index": 2,
                                    "location": "Bờ bên kia",
                                    "time_of_day": "morning",
                                    "time_expr": {
                                        "text": "sáng",
                                        "anchor": "previous_scene",
                                        "offset_days": 0,
                                        "certainty": "exact",
                                    },
                                    "present": [{"character": f"C-{an['id']}", "mode": "active"}],
                                    "summary": "An bước lên bờ và Bình buộc dây thuyền.",
                                },
                            ],
                            "events": [],
                            "chapter_summary": (
                                "An ra bến đò gặp Bình hỏi chuyện qua sông vào buổi sáng sớm rồi bước lên bờ. " * 6
                            ).strip(),
                            "one_line": "An gặp Bình ở bến đò.",
                            "new_names": [],
                            "ends_at": {"location": "Bờ bên kia", "hanging": "Thuyền rời bến."},
                        },
                        ensure_ascii=False,
                    )
                },
            ]
        )
        r_off = create_writing_run(
            conn, int(ch1["id"]), "Chạy lối lùi", config=_TEST_AI_CONFIG, transport=t_off
        )
        done = approve_outline(conn, r_off["id"], outline, config=_TEST_AI_CONFIG, transport=t_off)
        assert done["status"] == "done"
        draft_step = next(
            s for s in list_writing_steps(conn, chapter_id=int(ch1["id"])) if s["role"] == "draft"
        )
        draft_msgs = get_writing_step(conn, draft_step["id"])["input_json"]["messages"]
        assert draft_msgs[0]["role"] == "system"
        draft_sent = draft_msgs[1]["content"]
        assert secret_sentence in draft_sent
        assert build_fallback_brief(conn, int(ch1["id"]), outline) == fb_dict
    finally:
        conn.close()


def test_q199_8_extra_snapshot_and_pov_inner_nature_now_text_state(
    tmp_path: Path,
) -> None:
    """Ý 8: Gọt được câu ở hộp ba ý (extra) và ở mảng 3, Con người lúc này, Tình trạng hiện tại của người điểm nhìn."""
    conn = open_database(tmp_path / "q199_8.db")
    try:
        book_id = int(create_book(conn, "Sách Q199 ý 8")["id"])
        an = create_character(
            conn,
            book_id,
            {
                "name": "An",
                "tier": "main",
                "core_json": {
                    "identity": "An là thanh tra trẻ.",
                    "inner_nature": (
                        "An hay tự trách khi chậm chân. "
                        "An thật ra là em cùng cha với nghi phạm. "
                        "An giữ nguyên tắc không nói dối người thân."
                    ),
                },
            },
        )
        conn.execute(
            "UPDATE character SET now_text = ? WHERE id = ?",
            (
                "An đang mệt sau chuyến tàu đêm. "
                "An vừa nhận mật tin kẻ chủ mưu đã trốn ra cảng. "
                "An cần tìm nơi nghỉ.",
                an["id"],
            ),
        )
        conn.commit()
        create_state_row(
            conn, book_id, {"subject_character_id": an["id"], "attr_key": "body", "value": "Trầy đầu gối"}
        )
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": an["id"],
                "attr_key": "possession",
                "value": "Mang theo mảnh giấy ghi mật mã két sắt.",
            },
        )
        ong = create_character(
            conn,
            book_id,
            {
                "name": "Ông Tư",
                "tier": "extra",
                "core_json": {
                    "snapshot": "Ông Tư gác cổng đêm, tay cầm đèn pin. Ông Tư từng thấy hung thủ leo rào."
                },
            },
        )
        ba = create_character(
            conn,
            book_id,
            {
                "name": "Bà Hai",
                "tier": "extra",
                "core_json": {"snapshot": "Bà Hai đang cất giữ con dao gây án."},
            },
        )
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{an['id']}",
                    present=[f"C-{an['id']}", f"C-{ong['id']}", f"C-{ba['id']}"],
                )
            ]
        )
        _seed_plan(conn, int(ch1["id"]), outline)

        ai_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân ga",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(
                            f"C-{an['id']}",
                            withheld=[
                                "An thật ra là em cùng cha với nghi phạm.",
                                "An vừa nhận mật tin kẻ chủ mưu đã trốn ra cảng.",
                                "Mang theo mảnh giấy ghi mật mã két sắt.",
                            ],
                        ),
                        _make_person_entry(
                            f"C-{ong['id']}",
                            presence="passing",
                            withheld=["Ông Tư từng thấy hung thủ leo rào."],
                        ),
                        _make_person_entry(
                            f"C-{ba['id']}",
                            presence="passing",
                            withheld=["Bà Hai đang cất giữ con dao gây án."],
                        ),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [],
                }
            ],
            "used_ids": [],
        }
        transport, _ = _make_queued_transport(
            [{"content": json.dumps(ai_brief, ensure_ascii=False)}]
        )
        run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=transport)
        draft_prompt = build_draft_prompt(
            conn, int(ch1["id"]), outline, get_effective_preset(conn, book_id)
        )
        brief_text = get_chapter_plan(conn, int(ch1["id"]))["brief_text"]

        assert "em cùng cha với nghi phạm" not in draft_prompt
        assert "kẻ chủ mưu đã trốn ra cảng" not in draft_prompt
        assert "mật mã két sắt" not in draft_prompt
        assert "hung thủ leo rào" not in draft_prompt
        assert "con dao gây án" not in draft_prompt

        assert (
            "  Tính nết và điều theo đuổi: An hay tự trách khi chậm chân. "
            "An giữ nguyên tắc không nói dối người thân."
        ) in brief_text
        assert (
            "  Con người lúc này: An đang mệt sau chuyến tàu đêm. An cần tìm nơi nghỉ."
        ) in brief_text
        assert "  Tình trạng hiện tại: Sức khỏe, thương tích: Trầy đầu gối\n" in brief_text
        assert "Vật mang theo, sở hữu:" not in brief_text
        assert "  Hộp ba ý: Ông Tư gác cổng đêm, tay cầm đèn pin." in brief_text
        ba_section = brief_text.split("- Bà Hai (ghé qua)\n", 1)[1]
        assert "Hộp ba ý:" not in ba_section
    finally:
        conn.close()


def test_q199_9_closing_quote_and_bracket_sentence_endings(tmp_path: Path) -> None:
    """Sửa lần 1 — Điểm 1: Câu kết bằng dấu đóng ngoặc (", ”, ', ’, », ), ]) ở đầu/giữa đoạn, cuối dòng, cuối chữ đều gọt được và qua B6."""
    from app.pipeline.brief import _compile_withheld_patterns, _remove_withheld_from_text

    assert (
        _remove_withheld_from_text(
            'Nàng nói: "Đi thôi." Rồi im.',
            _compile_withheld_patterns(['Nàng nói: "Đi thôi."']),
        )
        == "Rồi im."
    )
    assert (
        _remove_withheld_from_text(
            "Dòng 1.\nNàng nói: “Đi thôi.”\nDòng 3.",
            _compile_withheld_patterns(["Nàng nói: “Đi thôi.”"]),
        )
        == "Dòng 1.\nDòng 3."
    )
    assert (
        _remove_withheld_from_text(
            "Nàng ngồi xuống. Nàng nói: 'Đi thôi.'",
            _compile_withheld_patterns(["Nàng nói: 'Đi thôi.'"]),
        )
        == "Nàng ngồi xuống."
    )
    for open_ch, close_ch in (("’", "’"), ("«", "»"), ("(", ")"), ("[", "]")):
        open_tok = "‘" if open_ch == "’" else open_ch
        text = f"Đầu đoạn. Nàng ghi: {open_tok}Mật hiệu.{close_ch} Cuối đoạn."
        w = f"Nàng ghi: {open_tok}Mật hiệu.{close_ch}"
        assert (
            _remove_withheld_from_text(text, _compile_withheld_patterns([w]))
            == "Đầu đoạn. Cuối đoạn."
        )

    conn = open_database(tmp_path / "q199_9.db")
    try:
        book_id = int(create_book(conn, "Sách Q199 đóng ngoặc")["id"])
        an = create_character(
            conn,
            book_id,
            {"name": "An", "tier": "main", "core_json": {"identity": "An ở hiên."}},
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "main",
                "core_json": {
                    "identity": 'Nàng nói: "Đi thôi." Rồi nàng giấu con dao.\nNàng thở dài: “Xong rồi.”',
                    "knowledge_voice": "Bình nói khẽ. Bình nhắc: (Đừng quay lại.) Rồi bước đi.",
                },
            },
        )
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [_make_scene(1, pov=f"C-{an['id']}", present=[f"C-{an['id']}", f"C-{binh['id']}"])]
        )
        _seed_plan(conn, int(ch1["id"]), outline)

        withheld_list = [
            'Nàng nói: "Đi thôi."',
            "Nàng thở dài: “Xong rồi.”",
            "Bình nhắc: (Đừng quay lại.)",
        ]
        ai_brief = {
            "frame": {"now": "Tối", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Hiên nhà",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(f"C-{an['id']}"),
                        _make_person_entry(
                            f"C-{binh['id']}",
                            outward="nhìn ra ngõ",
                            withheld=withheld_list,
                        ),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [],
                }
            ],
            "used_ids": [],
        }

        errs = check_brief(
            ai_brief,
            {"used_ids": []},
            {1: [int(an["id"]), int(binh["id"])]},
            outline=outline,
            connection=conn,
            chapter_id=int(ch1["id"]),
        )
        assert errs == []

        transport, _ = _make_queued_transport(
            [{"content": json.dumps(ai_brief, ensure_ascii=False)}]
        )
        repaired = run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=transport)
        assert repaired["scenes"][0]["people"][1]["withheld"] == withheld_list

        draft_prompt = build_draft_prompt(
            conn, int(ch1["id"]), outline, get_effective_preset(conn, book_id)
        )
        brief_text = get_chapter_plan(conn, int(ch1["id"]))["brief_text"]
        assert "Đi thôi" not in draft_prompt
        assert "Xong rồi" not in draft_prompt
        assert "Đừng quay lại" not in draft_prompt
        assert "Rồi nàng giấu con dao." in brief_text
        assert "Bình nói khẽ. Rồi bước đi." in brief_text
    finally:
        conn.close()


def test_q199_10_reject_mid_and_tail_sentence_fragments(tmp_path: Path) -> None:
    """Sửa lần 1 — Điểm 2: Mẩu giữa hay cuối câu không được khớp hay gọt (báo B6); trọn câu mới hợp lệ."""
    from app.pipeline.brief import _compile_withheld_patterns, _remove_withheld_from_text

    src_two = "Ở Thanh Vân nàng là đệ tử thứ sáu của Mặc Trần. Nàng thích trà."
    assert (
        _remove_withheld_from_text(
            src_two,
            _compile_withheld_patterns(["Ở Thanh Vân nàng là đệ tử thứ sáu của Mặc Trần."]),
        )
        == "Nàng thích trà."
    )
    assert (
        _remove_withheld_from_text(
            src_two,
            _compile_withheld_patterns(["Ở Thanh Vân nàng là đệ tử thứ sáu của Mặc Trần"]),
        )
        == "Nàng thích trà."
    )
    # Mẩu cuối câu hoặc mẩu giữa câu giữa hai dấu phẩy không được cắt dở
    assert (
        _remove_withheld_from_text(
            src_two,
            _compile_withheld_patterns(["nàng là đệ tử thứ sáu của Mặc Trần."]),
        )
        == src_two
    )
    src_commas = "Nàng hiền, nàng là đệ tử Mặc Trần, nàng vui."
    assert (
        _remove_withheld_from_text(
            src_commas,
            _compile_withheld_patterns(["nàng là đệ tử Mặc Trần"]),
        )
        == src_commas
    )
    src_mid_quote = 'Nàng gọi anh là "kẻ phản bội" trước mặt cả lớp.'
    assert (
        _remove_withheld_from_text(
            src_mid_quote,
            _compile_withheld_patterns(['Nàng gọi anh là "kẻ phản bội"']),
        )
        == src_mid_quote
    )

    conn = open_database(tmp_path / "q199_10.db")
    try:
        book_id = int(create_book(conn, "Sách Q199 trọn câu")["id"])
        an = create_character(
            conn,
            book_id,
            {"name": "An", "tier": "main", "core_json": {"identity": "An ở nhà."}},
        )
        binh = create_character(
            conn,
            book_id,
            {
                "name": "Bình",
                "tier": "main",
                "core_json": {
                    "identity": (
                        "Ở Thanh Vân nàng là đệ tử thứ sáu của Mặc Trần. "
                        "Nàng thích trà."
                    ),
                    "knowledge_voice": "Nàng hiền, nàng là đệ tử Mặc Trần, nàng vui.",
                },
            },
        )
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": an["id"]}
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        outline = _make_outline(
            [_make_scene(1, pov=f"C-{an['id']}", present=[f"C-{an['id']}", f"C-{binh['id']}"])]
        )
        _seed_plan(conn, int(ch1["id"]), outline)

        bad_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân",
                    "pov": {"character": f"C-{an['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        _make_person_entry(f"C-{an['id']}"),
                        _make_person_entry(
                            f"C-{binh['id']}",
                            outward="pha trà chậm rãi",
                            withheld=[
                                "nàng là đệ tử thứ sáu của Mặc Trần.",
                                "nàng là đệ tử Mặc Trần",
                                "Ở Thanh Vân nàng là đệ tử",
                            ],
                        ),
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [],
                }
            ],
            "used_ids": [],
        }

        errs = check_brief(
            bad_brief,
            {"used_ids": []},
            {1: [int(an["id"]), int(binh["id"])]},
            outline=outline,
            connection=conn,
            chapter_id=int(ch1["id"]),
        )
        assert len(errs) == 3
        assert all(e["code"] == "B6" for e in errs)

        transport, recorded = _make_queued_transport(
            [{"content": json.dumps(bad_brief, ensure_ascii=False)}]
        )
        repaired = run_brief(conn, int(ch1["id"]), config=_TEST_AI_CONFIG, transport=transport)
        assert len(recorded) == 1
        assert repaired["scenes"][0]["people"][1]["withheld"] == []
        brief_text = get_chapter_plan(conn, int(ch1["id"]))["brief_text"]
        assert "Ở Thanh Vân nàng là đệ tử thứ sáu của Mặc Trần. Nàng thích trà." in brief_text
        assert "Nàng hiền, nàng là đệ tử Mặc Trần, nàng vui." in brief_text
    finally:
        conn.close()
