"""Kiểm thử GD7-NV02: người biết lén (hidden_witness_ids), bỏ ngôi toàn tri, lời dặn bản mới."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.context_pack import build_context_pack, gather_candidates
from app.pipeline import (
    build_fallback_brief,
    check_summary,
    load_prompt_file,
    run_summarize,
)
from app.preset import get_effective_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    create_character,
    create_story_event,
    delete_character,
    get_setting_profile,
    list_characters,
    list_story_events,
    purge_character,
    update_setting_profile,
)
from tests.beats_helpers import make_beat

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SAMPLE_PW = "MatKhauThu123!"

_MOCK_CONFIG: dict[str, Any] = {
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

_CHAPTER_TEXT = (
    "Bắc hạ giọng nói với Chi và Hải rằng tờ khế ước đã cất dưới nền gạch. "
    "Ngoài hiên, Tân nép sau cột gỗ nghe trọn từng lời mà ba người trong nhà không hay biết. "
    "Hải gật đầu đóng cửa lại rồi hẹn sáng mai gặp lại."
)

_QUOTE_E = "Bắc hạ giọng nói với Chi và Hải rằng tờ khế ước đã cất dưới nền gạch."
_QUOTE_OTHER = "Hải gật đầu đóng cửa lại rồi hẹn sáng mai gặp lại."


def _make_chapter_summary() -> str:
    base = "Bắc bàn chuyện tờ khế ước với Chi và Hải trong gian nhà kín trong khi Tân đứng ngoài hiên nghe lỏm. "
    return (base * 6).strip()[:460]


def _make_mock_transport(payload_dict: dict[str, Any]) -> httpx.MockTransport:
    content = json.dumps(payload_dict, ensure_ascii=False)

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 80},
            },
        )

    return httpx.MockTransport(_handler)


def _setup_four_chars_book(tmp_path: Path, db_name: str) -> dict[str, Any]:
    conn = open_database(tmp_path / db_name)
    book = create_book(conn, "Truyện thử người biết lén")
    book_id = int(book["id"])
    bac = int(create_character(conn, book_id, {"name": "Bắc"})["id"])
    chi = int(create_character(conn, book_id, {"name": "Chi"})["id"])
    hai = int(create_character(conn, book_id, {"name": "Hải"})["id"])
    tan = int(create_character(conn, book_id, {"name": "Tân"})["id"])
    ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
    ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
    ver1 = save_chapter_content(conn, int(ch1["id"]), _CHAPTER_TEXT)
    update_chapter_story_days(conn, int(ch1["id"]), 5, 5)
    conn.execute(
        "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
        (int(ver1["id"]), int(ch1["id"])),
    )
    conn.commit()
    return {
        "conn": conn,
        "book_id": book_id,
        "bac": bac,
        "chi": chi,
        "hai": hai,
        "tan": tan,
        "ch1_id": int(ch1["id"]),
        "ch2_id": int(ch2["id"]),
        "ver1_id": int(ver1["id"]),
    }


def _insert_event_row(
    conn: sqlite3.Connection,
    *,
    book_id: int,
    chapter_id: int,
    chapter_version_id: int,
    story_day: int,
    content: str,
    character_ids: list[int],
    hidden_witness_ids: list[int],
    scene_index: int = 1,
    importance: int = 2,
    location: str = "Gian nhà giữa",
) -> int:
    exists_sc = conn.execute(
        "SELECT id FROM scene WHERE chapter_id = ? AND chapter_version_id = ? AND scene_index = ?",
        (chapter_id, chapter_version_id, scene_index),
    ).fetchone()
    if exists_sc is None:
        conn.execute(
            "INSERT INTO scene ("
            "chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
            "time_of_day, location, present_json, summary, hanging, created_at"
            ") VALUES (?, ?, ?, ?, 'exact', 'evening', ?, '[]', 'Tóm cảnh', '', '2026-11-19T00:00:00Z')",
            (chapter_id, chapter_version_id, scene_index, story_day, location),
        )
    cur = conn.execute(
        "INSERT INTO story_event ("
        "book_id, chapter_id, story_day, day_certainty, time_of_day, "
        "content, character_ids, hidden_witness_ids, importance, deleted, "
        "scene_index, kind, quote, chapter_version_id, importance_source, pinned"
        ") VALUES (?, ?, ?, 'exact', 'evening', ?, ?, ?, ?, 0, ?, 'talk', ?, ?, 'derived', 0)",
        (
            book_id,
            chapter_id,
            story_day,
            content,
            json.dumps(character_ids),
            json.dumps(hidden_witness_ids),
            importance,
            scene_index,
            content,
            chapter_version_id,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def _make_outline_for_scene(
    *,
    pov_id: int,
    present_ids: list[int],
    gap_days: int = 1,
    location: str = "Bến đò",
    recall_queries: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "chapter_goal": "Kiểm tra người biết lén",
        "time_plan": {"gap_days": gap_days, "certainty": "exact", "note": ""},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": location,
                "pov": f"C-{pov_id}",
                "present": [f"C-{cid}" for cid in present_ids],
                "purpose": "Gặp mặt",
                "beats": [
                    make_beat(
                        "Hải gặp Tân ở bến đò.",
                        actors=[f"C-{cid}" for cid in present_ids],
                    )
                ],
            }
        ],
        "ends_on": {"kind": "cliffhanger", "text": "Còn tiếp."},
        "recall_queries": recall_queries or [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _make_summary_payload(
    *,
    bac_ref: str,
    chi_ref: str,
    hai_ref: str,
    events: list[dict[str, Any]],
    new_names: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Gian nhà giữa",
                "time_of_day": "evening",
                "time_expr": {
                    "text": "",
                    "anchor": "previous_chapter",
                    "offset_days": 0,
                    "certainty": "unknown",
                },
                "present": [
                    {"character": bac_ref, "mode": "active"},
                    {"character": chi_ref, "mode": "active"},
                    {"character": hai_ref, "mode": "active"},
                ],
                "summary": "Bắc bàn chuyện tờ khế ước với Chi và Hải.",
            }
        ],
        "events": events,
        "chapter_summary": _make_chapter_summary(),
        "one_line": "Bắc nói chỗ cất tờ khế ước với Chi và Hải.",
        "new_names": new_names or [],
        "ends_at": {"location": "Gian nhà giữa", "hanging": "Hẹn sáng mai gặp lại."},
        "speakers": [],
    }


# ---------------------------------------------------------------------------
# (a) Nâng cấp 026 từ DB bản 025 và DB tạo mới từ đầu
# ---------------------------------------------------------------------------


def test_a_migration_026_from_v25_and_fresh_db(tmp_path: Path) -> None:
    """(a) DB bản 025 lên 026: đổi third_omniscient -> third_limited, giữ first_person, thêm hidden_witness_ids."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    real_mig_dir = storage_dir / "migrations"
    v25_migs_dir = tmp_path / "migs_v25"
    v25_migs_dir.mkdir()
    for mig in sorted(real_mig_dir.glob("*.sql")):
        ver = int(mig.name.split("_", 1)[0])
        if ver <= 25:
            (v25_migs_dir / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v25.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, v25_migs_dir) == 25

    cur_b1 = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách toàn tri cũ', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book1 = {"id": int(cur_b1.lastrowid)}
    cur_b2 = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách ngôi nhất', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book2 = {"id": int(cur_b2.lastrowid)}
    raw.execute(
        "INSERT INTO setting_profile (book_id, narrative_pov) VALUES (?, 'third_omniscient')",
        (book1["id"],),
    )
    raw.execute(
        "INSERT INTO setting_profile (book_id, narrative_pov) VALUES (?, 'first_person')",
        (book2["id"],),
    )
    raw.execute(
        "INSERT INTO story_event (book_id, story_day, day_certainty, content, character_ids) "
        "VALUES (?, 1, 'exact', 'Sự kiện có sẵn trước 026', '[]')",
        (book1["id"],),
    )
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

        prof1 = get_setting_profile(conn, book1["id"])
        prof2 = get_setting_profile(conn, book2["id"])
        assert prof1["narrative_pov"] == "third_limited"
        assert prof2["narrative_pov"] == "first_person"

        raw_ev = conn.execute(
            "SELECT hidden_witness_ids FROM story_event WHERE book_id = ?",
            (book1["id"],),
        ).fetchone()
        assert raw_ev["hidden_witness_ids"] == "[]"

        listed = list_story_events(conn, book1["id"])
        assert len(listed) == 1
        assert listed[0]["hidden_witness_ids"] == []
    finally:
        conn.close()

    # DB mới tạo từ đầu cũng có cột hidden_witness_ids và user_version == 28
    fresh_conn = open_database(tmp_path / "fresh.db")
    try:
        assert fresh_conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        cols = {
            row[1]
            for row in fresh_conn.execute("PRAGMA table_info(story_event)").fetchall()
        }
        assert "hidden_witness_ids" in cols
        fresh_book = create_book(fresh_conn, "Sách mới")
        ev = create_story_event(
            fresh_conn,
            fresh_book["id"],
            {"content": "Tạo bằng tay", "story_day": 1},
        )
        assert ev["hidden_witness_ids"] == []
    finally:
        fresh_conn.close()


# ---------------------------------------------------------------------------
# (b) summarize: tách hidden_witnesses, bỏ trùng, bỏ người đã tham gia, S3, tên mới
# ---------------------------------------------------------------------------


def test_b1_summarize_saves_hidden_witnesses_dedups_excludes_participants_and_optional(
    tmp_path: Path,
) -> None:
    """(b1) run_summarize lưu hidden_witness_ids (bỏ trùng, bỏ người đã có trong participants); thiếu khóa -> []."""
    env = _setup_four_chars_book(tmp_path, "sum_b1.db")
    conn = env["conn"]
    try:
        bac, chi, hai, tan = env["bac"], env["chi"], env["hai"], env["tan"]
        payload = _make_summary_payload(
            bac_ref=f"C-{bac}",
            chi_ref=f"C-{chi}",
            hai_ref=f"C-{hai}",
            events=[
                {
                    "scene_index": 1,
                    "content": "Bắc nói tờ khế ước cất dưới nền gạch.",
                    "participants": [f"C-{bac}", f"C-{chi}", f"C-{hai}"],
                    "hidden_witnesses": [f"C-{tan}", f"C-{hai}", f"C-{tan}"],
                    "kind": "talk",
                    "quote": _QUOTE_E,
                },
                {
                    "scene_index": 1,
                    "content": "Hải đóng cửa hẹn sáng mai gặp lại.",
                    "participants": [f"C-{hai}"],
                    "kind": "action",
                    "quote": _QUOTE_OTHER,
                },
            ],
        )
        res = run_summarize(
            conn,
            env["ch1_id"],
            config=_MOCK_CONFIG,
            transport=_make_mock_transport(payload),
        )
        assert res["events"] == 2
        evs = list_story_events(conn, env["book_id"])
        by_content = {e["content"]: e for e in evs}
        ev_e = by_content["Bắc nói tờ khế ước cất dưới nền gạch."]
        ev_other = by_content["Hải đóng cửa hẹn sáng mai gặp lại."]

        assert ev_e["character_ids"] == [bac, chi, hai]
        assert ev_e["hidden_witness_ids"] == [tan]
        assert ev_other["character_ids"] == [hai]
        assert ev_other["hidden_witness_ids"] == []
    finally:
        conn.close()


def test_b2_summarize_shape_error_when_hidden_witnesses_not_list_of_str(
    tmp_path: Path,
) -> None:
    """(b2) hidden_witnesses sai kiểu ('Tân') -> lỗi khuôn đúng chữ P3."""
    env = _setup_four_chars_book(tmp_path, "sum_b2.db")
    conn = env["conn"]
    try:
        bac, chi, hai = env["bac"], env["chi"], env["hai"]
        payload = _make_summary_payload(
            bac_ref=f"C-{bac}",
            chi_ref=f"C-{chi}",
            hai_ref=f"C-{hai}",
            events=[
                {
                    "scene_index": 1,
                    "content": "Bắc nói tờ khế ước cất dưới nền gạch.",
                    "participants": [f"C-{bac}"],
                    "hidden_witnesses": "Tân",
                    "kind": "talk",
                    "quote": _QUOTE_E,
                }
            ],
        )
        errs = check_summary(
            payload,
            _CHAPTER_TEXT,
            {f"C-{bac}", f"C-{chi}", f"C-{hai}", f"C-{env['tan']}"},
        )
        assert any(
            e["code"] == "S1"
            and e["message"]
            == "Biên niên sai khuôn: 'events[1].hidden_witnesses' phải là danh sách chuỗi."
            for e in errs
        )
    finally:
        conn.close()


def test_b3_summarize_s3_unknown_hidden_witness_dropped_event_kept(
    tmp_path: Path,
) -> None:
    """(b3) Mục lạ 'C-9999' trong hidden_witnesses -> S3 đúng chữ P3; khi chạy thật bỏ người lạ, vẫn lưu sự kiện."""
    env = _setup_four_chars_book(tmp_path, "sum_b3.db")
    conn = env["conn"]
    try:
        bac, chi, hai, tan = env["bac"], env["chi"], env["hai"], env["tan"]
        payload = _make_summary_payload(
            bac_ref=f"C-{bac}",
            chi_ref=f"C-{chi}",
            hai_ref=f"C-{hai}",
            events=[
                {
                    "scene_index": 1,
                    "content": "Bắc nói tờ khế ước cất dưới nền gạch.",
                    "participants": [f"C-{bac}", f"C-{chi}", f"C-{hai}"],
                    "hidden_witnesses": ["C-9999", f"C-{tan}"],
                    "kind": "talk",
                    "quote": _QUOTE_E,
                }
            ],
        )
        errs = check_summary(
            payload,
            _CHAPTER_TEXT,
            {f"C-{bac}", f"C-{chi}", f"C-{hai}", f"C-{tan}"},
        )
        assert any(
            e["code"] == "S3"
            and e["message"]
            == "Sự kiện 1: 'C-9999' trong hidden_witnesses không phải nhân vật đã có hay tên mới kiểu person."
            for e in errs
        )

        res = run_summarize(
            conn,
            env["ch1_id"],
            config=_MOCK_CONFIG,
            transport=_make_mock_transport(payload),
        )
        assert res["events"] == 1
        evs = list_story_events(conn, env["book_id"])
        assert len(evs) == 1
        assert evs[0]["hidden_witness_ids"] == [tan]
    finally:
        conn.close()


def test_b4_summarize_new_person_in_hidden_witnesses_creates_character(
    tmp_path: Path,
) -> None:
    """(b4) Tên mới kiểu person trong hidden_witnesses -> tạo nhân vật mới, id lưu vào hidden_witness_ids."""
    env = _setup_four_chars_book(tmp_path, "sum_b4.db")
    conn = env["conn"]
    try:
        bac, chi, hai = env["bac"], env["chi"], env["hai"]
        payload = _make_summary_payload(
            bac_ref=f"C-{bac}",
            chi_ref=f"C-{chi}",
            hai_ref=f"C-{hai}",
            events=[
                {
                    "scene_index": 1,
                    "content": "Bắc nói tờ khế ước cất dưới nền gạch.",
                    "participants": [f"C-{bac}", f"C-{chi}", f"C-{hai}"],
                    "hidden_witnesses": ["Lâm"],
                    "kind": "talk",
                    "quote": _QUOTE_E,
                }
            ],
            new_names=[
                {"name": "Lâm", "kind": "person", "note": "Người đứng sau cánh cửa gỗ"}
            ],
        )
        res = run_summarize(
            conn,
            env["ch1_id"],
            config=_MOCK_CONFIG,
            transport=_make_mock_transport(payload),
        )
        assert len(res["new_characters"]) == 1
        chars = {c["name"]: int(c["id"]) for c in list_characters(conn, env["book_id"])}
        assert "Lâm" in chars
        lam_id = chars["Lâm"]
        evs = list_story_events(conn, env["book_id"])
        assert len(evs) == 1
        assert evs[0]["hidden_witness_ids"] == [lam_id]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (c) Dòng sự kiện cho AI thấy hết: khối ứng viên (candidates) và gói outline
# ---------------------------------------------------------------------------


def test_c_event_lines_show_hidden_witnesses_in_candidates_and_outline(
    tmp_path: Path,
) -> None:
    """(c) Dòng sự kiện ở candidates và gói outline in đủ người biết lén; sự kiện không có thì giữ nguyên."""
    env = _setup_four_chars_book(tmp_path, "lines_c.db")
    conn = env["conn"]
    try:
        bac, chi, hai, tan = env["bac"], env["chi"], env["hai"], env["tan"]
        _insert_event_row(
            conn,
            book_id=env["book_id"],
            chapter_id=env["ch1_id"],
            chapter_version_id=env["ver1_id"],
            story_day=5,
            content="Bắc tiết lộ chỗ giấu tờ khế ước",
            character_ids=[bac, chi, hai],
            hidden_witness_ids=[tan],
            scene_index=1,
        )
        _insert_event_row(
            conn,
            book_id=env["book_id"],
            chapter_id=env["ch1_id"],
            chapter_version_id=env["ver1_id"],
            story_day=5,
            content="Hải châm trà mời khách",
            character_ids=[hai],
            hidden_witness_ids=[],
            scene_index=1,
        )

        outline = _make_outline_for_scene(pov_id=hai, present_ids=[hai, tan], gap_days=1)
        preset = get_effective_preset(conn, env["book_id"])
        cand = gather_candidates(conn, env["ch2_id"], outline, preset)

        expected_cand_tail = (
            "Bắc tiết lộ chỗ giấu tờ khế ước"
            " — có mặt: Bắc, Chi, Hải"
            " — biết lén (người có mặt không biết): Tân"
        )
        assert expected_cand_tail in cand["text"]

        # Ca âm ở candidates: dòng sự kiện không người biết lén không có chữ "biết lén"
        tea_lines = [ln for ln in cand["text"].splitlines() if "Hải châm trà mời khách" in ln]
        assert tea_lines
        assert all("biết lén" not in ln for ln in tea_lines)

        # Khối sự kiện của build_context_pack (gọi builder._build_story_event_lines)
        pack = build_context_pack(conn, env["ch2_id"], "draft", budget_chars=100000)
        expected_builder_tail = (
            "Bắc tiết lộ chỗ giấu tờ khế ước "
            "[Bắc, Chi, Hải; biết lén (người có mặt không biết): Tân]"
        )
        assert expected_builder_tail in pack["text"]

        builder_tea_lines = [
            ln for ln in pack["text"].splitlines() if "Hải châm trà mời khách" in ln
        ]
        assert builder_tea_lines
        assert all("biết lén" not in ln for ln in builder_tea_lines)
        assert any("Hải châm trà mời khách [Hải]" in ln for ln in builder_tea_lines)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (d) Đường k (vắng mặt) và đường d (chung quá khứ)
# ---------------------------------------------------------------------------


def test_d1_path_k_hidden_witness_is_not_absent_vs_control(tmp_path: Path) -> None:
    """(d1) Đường k: Tân là người biết lén -> không vắng mặt; đối chứng không biết lén -> có Tân vắng mặt."""
    env = _setup_four_chars_book(tmp_path, "path_k.db")
    conn = env["conn"]
    try:
        bac, chi, hai, tan = env["bac"], env["chi"], env["hai"], env["tan"]
        ev_id = _insert_event_row(
            conn,
            book_id=env["book_id"],
            chapter_id=env["ch1_id"],
            chapter_version_id=env["ver1_id"],
            story_day=5,
            content="Bắc tiết lộ chỗ giấu tờ khế ước",
            character_ids=[bac, chi, hai],
            hidden_witness_ids=[tan],
        )
        # Ngày cảnh D = 6, sự kiện ngày 5 nằm trong [D-2, D] = [4, 6]
        outline = _make_outline_for_scene(pov_id=hai, present_ids=[hai, tan], gap_days=1)
        preset = get_effective_preset(conn, env["book_id"])

        cand = gather_candidates(conn, env["ch2_id"], outline, preset)
        ev_item = cand["items_by_id"][f"E-{ev_id}"]
        assert tan not in ev_item["absent_character_ids"]
        assert ev_item["hidden_witness_ids"] == [tan]
        k_lines = cand["lines_by_path"]["k"]
        assert all(f"[E-{ev_id}]" not in ln or "Tân" not in ln.split("vắng mặt:")[-1] for ln in k_lines)

        # Đối chứng: Tân không biết lén -> Tân bị coi là vắng mặt ở đường k
        conn.execute(
            "UPDATE story_event SET hidden_witness_ids = '[]' WHERE id = ?",
            (ev_id,),
        )
        conn.commit()
        cand_ctrl = gather_candidates(conn, env["ch2_id"], outline, preset)
        ev_ctrl = cand_ctrl["items_by_id"][f"E-{ev_id}"]
        assert tan in ev_ctrl["absent_character_ids"]
        assert any(
            f"[E-{ev_id}]" in ln and "vắng mặt: Tân" in ln
            for ln in cand_ctrl["lines_by_path"]["k"]
        )
    finally:
        conn.close()


def test_d2_path_d_excludes_hidden_witness_vs_participant_control(
    tmp_path: Path,
) -> None:
    """(d2) Đường d: E không vào đường d khi chỉ có Hải tham gia + Tân biết lén; đối chứng Tân tham gia -> vào đường d."""
    env = _setup_four_chars_book(tmp_path, "path_d.db")
    conn = env["conn"]
    try:
        bac, chi, hai, tan = env["bac"], env["chi"], env["hai"], env["tan"]
        # Đặt chương 1 trước 2 chương (ch3 là chương viết, recent_chapters=1) để E không bị đường c gom trước đường d
        ch3 = create_chapter(conn, env["book_id"], "Chương 3", number=3)
        ver2 = save_chapter_content(conn, env["ch2_id"], "Chương 2 không liên quan.")
        update_chapter_story_days(conn, env["ch2_id"], 6, 6)
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (int(ver2["id"]), env["ch2_id"]),
        )
        conn.commit()

        ev_id = _insert_event_row(
            conn,
            book_id=env["book_id"],
            chapter_id=env["ch1_id"],
            chapter_version_id=env["ver1_id"],
            story_day=5,
            content="Bắc tiết lộ chỗ giấu tờ khế ước",
            character_ids=[bac, chi, hai],
            hidden_witness_ids=[tan],
        )
        outline = _make_outline_for_scene(pov_id=hai, present_ids=[hai, tan], gap_days=1)
        preset = get_effective_preset(conn, env["book_id"])
        preset["candidate_caps"]["recent_chapters"] = 1

        cand = gather_candidates(conn, int(ch3["id"]), outline, preset)
        assert all(f"[E-{ev_id}]" not in ln for ln in cand["lines_by_path"]["d"])

        # Đối chứng: Tân là người tham gia công khai -> Hải & Tân >= 2 -> E vào đường d
        conn.execute(
            "UPDATE story_event SET character_ids = ?, hidden_witness_ids = '[]' WHERE id = ?",
            (json.dumps([bac, chi, hai, tan]), ev_id),
        )
        conn.commit()
        cand_ctrl = gather_candidates(conn, int(ch3["id"]), outline, preset)
        assert any(f"[E-{ev_id}]" in ln for ln in cand_ctrl["lines_by_path"]["d"])
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (e) Lối lùi (brief_fallback) theo người điểm nhìn
# ---------------------------------------------------------------------------


def test_e_brief_fallback_background_and_callbacks_for_participant_vs_hidden_witness(
    tmp_path: Path,
) -> None:
    """(e) Lối lùi: điểm nhìn Hải không thấy Tân; điểm nhìn Tân thấy đuôi nghe lỏm, không vào callbacks."""
    env = _setup_four_chars_book(tmp_path, "fallback_e.db")
    conn = env["conn"]
    try:
        bac, chi, hai, tan = env["bac"], env["chi"], env["hai"], env["tan"]
        # Thêm nhân vật thứ 5 bị xóa mềm để kiểm tra trường hợp sự kiện không còn người tham gia nào trong sách
        khach = int(create_character(conn, env["book_id"], {"name": "Khách Lạ"})["id"])
        # Thêm người biết lén thứ hai để xác nhận cảnh điểm nhìn Tân chỉ ghi tên Tân
        an = int(create_character(conn, env["book_id"], {"name": "An"})["id"])

        ev_id = _insert_event_row(
            conn,
            book_id=env["book_id"],
            chapter_id=env["ch1_id"],
            chapter_version_id=env["ver1_id"],
            story_day=5,
            content="Bắc tiết lộ chỗ giấu tờ khế ước.",
            character_ids=[bac, chi, hai],
            hidden_witness_ids=[tan, an],
        )
        _insert_event_row(
            conn,
            book_id=env["book_id"],
            chapter_id=env["ch1_id"],
            chapter_version_id=env["ver1_id"],
            story_day=5,
            content="Chiếc rương sắt mở khóa trong bóng tối.",
            character_ids=[khach],
            hidden_witness_ids=[tan],
        )
        delete_character(conn, khach)

        # Cảnh điểm nhìn Hải: thấy E nhưng KHÔNG có chữ Tân trong phần của E
        outline_hai = _make_outline_for_scene(pov_id=hai, present_ids=[hai, tan], gap_days=1)
        fb_hai = build_fallback_brief(conn, env["ch2_id"], outline_hai)
        bg_hai = fb_hai["scenes"][0]["background"]
        assert "Bắc tiết lộ chỗ giấu tờ khế ước (có mặt: Bắc, Chi, Hải)" in bg_hai
        e_segment_hai = [
            seg for seg in bg_hai.split("; ") if "Bắc tiết lộ chỗ giấu tờ khế ước" in seg
        ]
        assert len(e_segment_hai) == 1
        assert "Tân" not in e_segment_hai[0]
        assert "An" not in e_segment_hai[0]

        # Cảnh điểm nhìn Tân: background có E với đúng đuôi nghe lỏm (chỉ tên Tân, không có An);
        # sự kiện không còn người tham gia trong sách -> đuôi "(Tân nghe lỏm, họ không biết)";
        # callbacks của Tân không chứa E
        outline_tan = _make_outline_for_scene(pov_id=tan, present_ids=[hai, tan], gap_days=1)
        fb_tan = build_fallback_brief(conn, env["ch2_id"], outline_tan)
        bg_tan = fb_tan["scenes"][0]["background"]
        assert (
            "Bắc tiết lộ chỗ giấu tờ khế ước (có mặt: Bắc, Chi, Hải; Tân nghe lỏm, họ không biết)"
            in bg_tan
        )
        assert (
            "Chiếc rương sắt mở khóa trong bóng tối (Tân nghe lỏm, họ không biết)"
            in bg_tan
        )
        assert "An nghe lỏm" not in bg_tan
        assert all(cb["id"] != f"E-{ev_id}" for cb in fb_tan["scenes"][0]["callbacks"])
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (f) Bỏ ngôi toàn tri: hàm world, API 400, và giao diện world.js
# ---------------------------------------------------------------------------


def test_f_third_omniscient_rejected_in_world_api_and_removed_from_world_js(
    tmp_path: Path,
) -> None:
    """(f) third_omniscient bị từ chối ở update_setting_profile (ValueError), API PUT (400), và mất khỏi world.js."""
    conn = open_database(tmp_path / "pov_unit.db")
    try:
        book = create_book(conn, "Sách thử ngôi kể")
        with pytest.raises(ValueError, match="Ngôi kể"):
            update_setting_profile(conn, int(book["id"]), {"narrative_pov": "third_omniscient"})
    finally:
        conn.close()

    client = TestClient(create_app(tmp_path / "pov_api.db"))
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    book_id = client.post("/api/books", json={"title": "Sách thử API"}).json()["id"]
    res = client.put(
        f"/api/books/{book_id}/setting_profile",
        json={"narrative_pov": "third_omniscient"},
    )
    assert res.status_code == 400

    world_js = (_REPO_ROOT / "web" / "js" / "world.js").read_text(encoding="utf-8")
    assert "third_omniscient" not in world_js
    assert "Ngôi thứ ba, biết hết" not in world_js


# ---------------------------------------------------------------------------
# (g) Xóa hẳn nhân vật Tân -> gỡ id khỏi hidden_witness_ids
# ---------------------------------------------------------------------------


def test_g_purge_character_removes_id_from_hidden_witness_ids(tmp_path: Path) -> None:
    """(g) Xóa hẳn nhân vật Tân -> hidden_witness_ids của E thành []."""
    env = _setup_four_chars_book(tmp_path, "purge_g.db")
    conn = env["conn"]
    try:
        bac, chi, hai, tan = env["bac"], env["chi"], env["hai"], env["tan"]
        ev_id = _insert_event_row(
            conn,
            book_id=env["book_id"],
            chapter_id=env["ch1_id"],
            chapter_version_id=env["ver1_id"],
            story_day=5,
            content="Bắc tiết lộ chỗ giấu tờ khế ước",
            character_ids=[bac, chi, hai],
            hidden_witness_ids=[tan],
        )
        delete_character(conn, tan)
        purge_character(conn, tan)

        raw_row = conn.execute(
            "SELECT character_ids, hidden_witness_ids FROM story_event WHERE id = ?",
            (ev_id,),
        ).fetchone()
        assert json.loads(raw_row["character_ids"]) == [bac, chi, hai]
        assert json.loads(raw_row["hidden_witness_ids"]) == []

        evs = list_story_events(conn, env["book_id"])
        ev = next(e for e in evs if e["id"] == ev_id)
        assert ev["hidden_witness_ids"] == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (h) Lời dặn summarize.md (bản 3) và brief.md (bản 4)
# ---------------------------------------------------------------------------


def test_h_prompt_versions_and_key_wording() -> None:
    """(h) summarize.md bản 5 có hidden_witnesses; brief.md bản 8 không còn toàn tri / biết hết."""
    sum_raw = (_REPO_ROOT / "app" / "pipeline" / "prompts" / "summarize.md").read_text(
        encoding="utf-8"
    )
    assert sum_raw.splitlines()[0] == "version: 6"
    sum_body, sum_ver = load_prompt_file("summarize.md")
    assert sum_ver == 6
    assert "hidden_witnesses" in sum_body

    brief_raw = (_REPO_ROOT / "app" / "pipeline" / "prompts" / "brief.md").read_text(
        encoding="utf-8"
    )
    assert brief_raw.splitlines()[0] == "version: 9"
    brief_body, brief_ver = load_prompt_file("brief.md")
    assert brief_ver == 9
    assert "toàn tri" not in brief_body.casefold()
    assert "biết hết" not in brief_body.casefold()
