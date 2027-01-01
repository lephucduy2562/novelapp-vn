"""Ngôi kể tới được bước viết, bước sửa văn; bản giao có 'pov' sai kiểu không làm hỏng lượt chạy."""

from pathlib import Path
from typing import Any

import pytest

from app.pipeline import build_draft_packet, build_refine_packet, render_brief_text
from app.pipeline.brief import _check_brief_shape
from app.preset import get_effective_preset
from app.storage import save_chapter_content
from app.world import update_setting_profile
from tests.beats_helpers import make_beats_plan
from tests.test_gd5_nv07_context_packet import _make_sample_outline, _seed_multichapter_book


@pytest.mark.parametrize(
    ("narrative_pov", "expected"),
    [
        ("first_person", "## Ngôi kể\nNgôi thứ nhất: Lan"),
        ("second_person", "## Ngôi kể\nNgôi thứ hai"),
        ("third_limited", "## Ngôi kể\nNgôi thứ ba, theo một nhân vật: Lan"),
    ],
)
def test_narrative_pov_reaches_draft_and_refine(
    tmp_path: Path, narrative_pov: str, expected: str
) -> None:
    env = _seed_multichapter_book(tmp_path)
    conn = env["conn"]
    try:
        update_setting_profile(
            conn,
            env["book_id"],
            {"narrative_pov": narrative_pov, "pov_character_id": int(env["lan"]["id"])},
        )
        chapter_id = int(env["ch3"]["id"])
        save_chapter_content(conn, chapter_id, "Lan khép cửa tiệm rồi ngồi xuống bậc thềm.")
        preset = get_effective_preset(conn, env["book_id"])
        outline = _make_sample_outline(f"C-{env['lan']['id']}", f"C-{env['minh']['id']}")

        for packet in (
            build_draft_packet(conn, chapter_id, outline, preset),
            build_refine_packet(conn, chapter_id, preset),
        ):
            blocks = [b.content for b in packet.blocks if b.group == "pov_directive"]
            assert blocks == [expected]
            assert packet.text.count("## Ngôi kể") == 1
    finally:
        conn.close()


def _brief_with_pov(pov: Any) -> dict[str, Any]:
    return {
        "frame": {"now": "Sáng sớm", "continues_from": ""},
        "scenes": [
            {
                "scene_index": 1,
                "setting": "Phòng sách",
                "pov": pov,
                "people": [{"character": "C-1"}],
                "beats_plan": make_beats_plan(2),
            }
        ],
        "ends_on": None,
        "used_ids": [],
    }


def test_brief_pov_as_plain_string_is_kept_as_character(tmp_path: Path) -> None:
    env = _seed_multichapter_book(tmp_path)
    conn = env["conn"]
    try:
        brief = _brief_with_pov(f"C-{env['lan']['id']}")
        assert _check_brief_shape(brief, [1]) == []
        text = render_brief_text(brief, connection=conn, chapter_id=int(env["ch3"]["id"]))
        assert "Điểm nhìn: Lan" in text
    finally:
        conn.close()


@pytest.mark.parametrize(
    "unreadable_pov", ["Lan", {"character": "Lan"}, "người lạ", "C-9999", None, {}]
)
def test_brief_pov_not_a_known_id_falls_back_to_outline(tmp_path: Path, unreadable_pov: Any) -> None:
    env = _seed_multichapter_book(tmp_path)
    conn = env["conn"]
    try:
        outline = _make_sample_outline(f"C-{env['lan']['id']}", f"C-{env['minh']['id']}")
        brief = _brief_with_pov(unreadable_pov)
        assert _check_brief_shape(brief, [1]) == []
        text = render_brief_text(
            brief, connection=conn, chapter_id=int(env["ch3"]["id"]), outline=outline
        )
        assert "Điểm nhìn: Lan" in text
    finally:
        conn.close()


@pytest.mark.parametrize("bad_pov", [["C-1"], 1])
def test_brief_pov_of_other_type_is_shape_error(bad_pov: Any) -> None:
    assert _check_brief_shape(_brief_with_pov(bad_pov), [1]) == [
        {"code": "json", "message": "Cảnh 1: khóa 'pov' phải là đối tượng."}
    ]


@pytest.mark.parametrize("empty_pov", [None, {}])
def test_brief_empty_pov_is_still_accepted(empty_pov: Any) -> None:
    assert _check_brief_shape(_brief_with_pov(empty_pov), [1]) == []
