"""Kiểm thử GD7-NV13: cảnh song song (P1–P7), outline bản 5, brief bản 5."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sqlite3
import unicodedata
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.context_pack import DEFAULT_CONTEXT_BUDGET_CHARS, build_context_pack
from app.context_pack.candidates import gather_candidates
from app.preset import DEFAULT_PRESET, get_effective_preset, update_preset
from app.pipeline import (
    build_brief_prompt,
    build_draft_prompt,
    build_fallback_brief,
    check_outline,
    create_writing_run,
    list_writing_steps,
    render_brief_text,
    render_outline_text,
    run_brief,
)
from app.pipeline.brief import _check_brief_shape
from app.pipeline.draft import _run_drafting_step
from app.pipeline.outline import (
    _check_outline_ledger,
    _outline_ledger_warnings,
    _outline_shape_errors,
)
from app.pipeline.summarize import apply_summary
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    get_chapter,
    get_chapter_version,
    open_database,
    purge_chapter,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    close_character_goal,
    create_character,
    create_character_goal,
    create_foreshadow,
    create_plot_thread,
    find_backward_story_days,
    get_setting_profile,
    is_parallel_scene,
    last_parallel_chapter_number,
    set_character_knowledge,
    update_foreshadow,
    update_plot_thread,
    update_setting_profile,
)
from app.world.story_fact import create_story_fact
from tests.beats_helpers import make_beat, make_beats_plan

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
        body = json.loads(request.content.decode("utf-8"))
        recorded.append(body)
        if not queue:
            return httpx.Response(500, json={"error": "Hết phản hồi giả."})
        content = queue.pop(0)
        if body.get("stream"):
            chunk_payload = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 90},
                },
                ensure_ascii=False,
            )
            sse_body = f"data: {chunk_payload}\n\ndata: [DONE]\n\n"
            return httpx.Response(200, content=sse_body.encode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 90},
            },
        )

    return httpx.MockTransport(_handler), recorded


# ---------------------------------------------------------------------------
# P1 — Dữ liệu và thiết lập
# ---------------------------------------------------------------------------


def test_p1_migration_038_to_040_preserves_data_and_defaults(tmp_path: Path) -> None:
    """P1: Nâng cấp DB bản 38 qua 39 lên 40 giữ dữ liệu cũ và gỡ 3 cột công tắc/dòng đổi góc nhìn."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    migs_v38 = tmp_path / "migs_v38"
    migs_v38.mkdir()
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 38:
            (migs_v38 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v38.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v38) == 38

    book_id = int(
        raw.execute(
            "INSERT INTO book (title, description, created_at, updated_at, deleted) "
            "VALUES ('Sách v38', 'Mô tả', '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z', 0)"
        ).lastrowid
    )
    char_id = int(
        raw.execute(
            "INSERT INTO character (book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json) "
            "VALUES (?, 'Hiền', '[]', '', 'standard', '', 0, 'main', '{}')",
            (book_id,),
        ).lastrowid
    )
    chap_id = int(
        raw.execute(
            "INSERT INTO chapter (book_id, number, title, summary, deleted) "
            "VALUES (?, 1, 'Chương 1', '', 0)",
            (book_id,),
        ).lastrowid
    )
    raw.execute(
        "INSERT INTO setting_profile (book_id, cultural_sphere, temporal_era, world_rule_mode, narrative_pov, pov_character_id) "
        "VALUES (?, 'vn_indigenous', 'contemporary_modern', 'mundane_realistic', 'third_limited', ?)",
        (book_id, char_id),
    )
    writing_run_id = int(
        raw.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'Định hướng cũ', 'done', NULL, '', '2026-11-24T00:00:00Z')",
            (chap_id,),
        ).lastrowid
    )
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        prof = get_setting_profile(conn, book_id)
        assert prof["pov_character_id"] == char_id
        sp_cols = [
            row["name"]
            for row in conn.execute("PRAGMA table_info(setting_profile)").fetchall()
        ]
        assert sp_cols == [
            "book_id",
            "cultural_sphere",
            "temporal_era",
            "world_rule_mode",
            "story_elements",
            "narrative_pov",
            "pov_character_id",
            "calendar_kind",
            "calendar_start_date",
            "custom_year_start",
            "custom_year_template",
        ]

        wr_cols = [
            row["name"]
            for row in conn.execute("PRAGMA table_info(writing_run)").fetchall()
        ]
        assert wr_cols == [
            "id",
            "chapter_id",
            "direction",
            "status",
            "failed_status",
            "error",
            "draft_chapter_version_id",
            "created_at",
        ]
        run_row = conn.execute(
            "SELECT direction FROM writing_run WHERE id = ?",
            (writing_run_id,),
        ).fetchone()
        assert run_row["direction"] == "Định hướng cũ"
    finally:
        conn.close()


def test_p1_is_parallel_scene_four_cases() -> None:
    """P1: is_parallel_scene đủ 4 ca với cả id số và chuỗi C-<id>."""
    # 1. main trống -> False
    assert is_parallel_scene(None, 2, [2]) is False
    assert is_parallel_scene("", "C-2", ["C-2"]) is False
    # 2. pov == main -> False
    assert is_parallel_scene(1, 1, [1, 2]) is False
    assert is_parallel_scene(1, "C-1", ["C-2"]) is False
    # 3. pov != main nhưng main có trong present -> False
    assert is_parallel_scene(1, 2, [1, 2]) is False
    assert is_parallel_scene(1, "C-2", ["C-1", "C-2"]) is False
    # 4. pov != main và main vắng trong present -> True
    assert is_parallel_scene(1, 2, [2, 3]) is True
    assert is_parallel_scene(1, "C-2", ["C-2"]) is True
    assert is_parallel_scene(1, "Bác Liêm mới", ["Bác Liêm mới"]) is True


def test_p1_last_parallel_chapter_number(tmp_path: Path) -> None:
    """P1: last_parallel_chapter_number chỉ tính chương < before_number, chưa xóa, đã ghi biên niên."""
    conn = open_database(tmp_path / "last_par.db")
    try:
        book_id = create_book(conn, "Truyện lịch sử song song")["id"]
        hien_id = create_character(conn, book_id, {"name": "Hiền", "tier": "main"})["id"]
        liem_id = create_character(conn, book_id, {"name": "Bác Liêm", "tier": "support"})["id"]

        # Chưa chọn main -> None
        assert last_parallel_chapter_number(conn, book_id, 10) is None

        update_setting_profile(
            conn,
            book_id,
            {"pov_character_id": hien_id},
        )

        # Chưa có chương nào -> None
        assert last_parallel_chapter_number(conn, book_id, 10) is None

        def _insert_chapter_with_scene(
            num: int,
            pov_cid: int,
            present_cids: list[int],
            *,
            summarized: bool = True,
            deleted: bool = False,
        ) -> int:
            ch_id = create_chapter(conn, book_id, f"Chương {num}", number=num)["id"]
            ver_id = save_chapter_content(conn, ch_id, f"Nội dung chương {num}")["id"]
            present_json = json.dumps(
                [{"character_id": cid, "mode": "active"} for cid in present_cids]
            )
            conn.execute(
                "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, story_day, "
                "day_certainty, is_flashback, time_of_day, location, pov_character_id, present_json, "
                "summary, hanging, created_at) "
                "VALUES (?, ?, 1, ?, 'exact', 0, 'morning', 'Nhà', ?, ?, 'Tóm tắt', '', '2026-11-24T00:00:00Z')",
                (ch_id, ver_id, num, pov_cid, present_json),
            )
            if summarized:
                conn.execute(
                    "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
                    (ver_id, ch_id),
                )
            if deleted:
                conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch_id,))
            conn.commit()
            return ch_id

        # Chương 2: cảnh thường (Hiền)
        _insert_chapter_with_scene(2, hien_id, [hien_id, liem_id])
        assert last_parallel_chapter_number(conn, book_id, 5) is None

        # Chương 3: cảnh song song đã ghi biên niên
        _insert_chapter_with_scene(3, liem_id, [liem_id])
        # Chương 4: có scene song song nhưng CHƯA ghi biên niên -> bỏ qua
        _insert_chapter_with_scene(4, liem_id, [liem_id], summarized=False)
        # Chương 5: có scene song song, đã ghi biên niên nhưng ĐÃ XÓA (deleted=1) -> bỏ qua
        _insert_chapter_with_scene(5, liem_id, [liem_id], summarized=True, deleted=True)
        # Chương 6: cảnh song song tại chương 6 (nếu before_number=6 thì không tính chương 6)
        _insert_chapter_with_scene(6, liem_id, [liem_id])
        # Chương 7: cảnh song song bị xóa hẳn qua purge_chapter -> bỏ qua
        ch7_id = _insert_chapter_with_scene(7, liem_id, [liem_id])
        purge_chapter(conn, ch7_id)

        assert last_parallel_chapter_number(conn, book_id, 6) == 3
        assert last_parallel_chapter_number(conn, book_id, 7) == 6
        assert last_parallel_chapter_number(conn, book_id, 8) == 6
        assert last_parallel_chapter_number(conn, book_id, 3) is None
    finally:
        conn.close()


def test_p1_preset_parallel_scene_limits(tmp_path: Path) -> None:
    """P1: parallel_scene_limits mặc định, gộp theo sách và chặn ngoài khoảng."""
    conn = open_database(tmp_path / "preset_par.db")
    try:
        book_id = create_book(conn, "Sách preset song song")["id"]
        assert DEFAULT_PRESET["parallel_scene_limits"] == {
            "max_per_chapter": 1,
            "min_gap_chapters": 5,
        }
        eff = get_effective_preset(conn, book_id)
        assert eff["parallel_scene_limits"] == {
            "max_per_chapter": 1,
            "min_gap_chapters": 5,
        }

        update_preset(
            conn,
            book_id,
            {"parallel_scene_limits": {"max_per_chapter": 3, "min_gap_chapters": 2}},
        )
        assert get_effective_preset(conn, book_id)["parallel_scene_limits"] == {
            "max_per_chapter": 3,
            "min_gap_chapters": 2,
        }

        for bad_limits in (
            "invalid",
            {"unknown_key": 1},
            {"max_per_chapter": 0},
            {"max_per_chapter": 4},
            {"max_per_chapter": True},
            {"min_gap_chapters": 0},
            {"min_gap_chapters": 101},
        ):
            with pytest.raises(ValueError):
                update_preset(conn, book_id, {"parallel_scene_limits": bad_limits})
    finally:
        conn.close()


def test_p1_summarize_excludes_parallel_scene_from_chapter_days(tmp_path: Path) -> None:
    """P1: Ngày đầu/cuối chương bỏ qua cảnh song song để cảnh song song sớm hơn không sinh ngày lùi."""
    conn = open_database(tmp_path / "sum_par.db")
    try:
        book_id = create_book(conn, "Truyện biên niên song song")["id"]
        hien_id = create_character(conn, book_id, {"name": "Hiền", "tier": "main"})["id"]
        liem_id = create_character(conn, book_id, {"name": "Bác Liêm", "tier": "support"})["id"]
        update_setting_profile(
            conn,
            book_id,
            {"pov_character_id": hien_id},
        )

        # Chương 1: kết thúc ngày 16
        ch1_id = create_chapter(conn, book_id, "Chương 1", number=1)["id"]
        v1_id = save_chapter_content(conn, ch1_id, "Hiền đi làm.")["id"]
        update_chapter_story_days(conn, ch1_id, 15, 16)
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1_id, ch1_id),
        )
        conn.commit()

        # Chương 2: cảnh 1 (mạch chính, day_offset=2 -> ngày 18), cảnh 2 (song song, day_offset=0 -> ngày 14 < ngày 16!)
        ch2_id = create_chapter(conn, book_id, "Chương 2", number=2)["id"]
        v2_id = save_chapter_content(
            conn,
            ch2_id,
            "Hiền mở cửa văn phòng.\n\n***\n\nBác Liêm đốt bức thư cũ.",
        )["id"]
        outline_ch2 = {
            "chapter_goal": "Hiền vào làm, Bác Liêm đốt thư.",
            "time_plan": {"gap_days": 0, "certainty": "exact", "note": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 2,
                    "flashback_day": None,
                    "time_of_day": "morning",
                    "location": "Văn phòng",
                    "pov": f"C-{hien_id}",
                    "present": [f"C-{hien_id}"],
                    "anchor": None,
                    "purpose": "Mạch chính",
                    "beats": [make_beat("Hiền mở cửa.", kind="life", actors=[f"C-{hien_id}"])],
                },
                {
                    "scene_index": 2,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "night",
                    "location": "Nhà Bác Liêm",
                    "pov": f"C-{liem_id}",
                    "present": [f"C-{liem_id}"],
                    "anchor": {"kind": "thread", "id": "T-1"},
                    "purpose": "Cảnh song song xảy ra sớm hơn",
                    "beats": [make_beat("Bác Liêm đốt thư.", kind="plot", actors=[f"C-{liem_id}"])],
                },
            ],
            "ends_on": {"kind": "hình ảnh", "text": "Tro giấy bay lên."},
            "recall_queries": [],
            "proposals": {"new_characters": [], "new_threads": [], "new_debts": [], "new_facts": [], "closes_act": False},
        }
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')",
            (ch2_id, json.dumps(outline_ch2, ensure_ascii=False)),
        )
        conn.commit()

        summary_ch2 = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Văn phòng",
                    "time_of_day": "morning",
                    "time_expr": {"text": "hai ngày sau", "anchor": "previous_chapter", "offset_days": 2, "certainty": "exact"},
                    "present": [{"character": f"C-{hien_id}", "mode": "active"}],
                    "summary": "Hiền mở cửa.",
                },
                {
                    "scene_index": 2,
                    "location": "Nhà Bác Liêm",
                    "time_of_day": "night",
                    "time_expr": {"text": "đêm hôm trước", "anchor": "previous_chapter", "offset_days": 0, "certainty": "exact"},
                    "present": [{"character": f"C-{liem_id}", "mode": "active"}],
                    "summary": "Bác Liêm đốt thư.",
                },
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Hiền mở cửa văn phòng.",
                    "participants": [f"C-{hien_id}"],
                    "kind": "action",
                    "quote": "Hiền mở cửa văn phòng.",
                }
            ],
            "chapter_summary": "Hiền tới văn phòng, Bác Liêm hủy thư.",
            "one_line": "Hiền tới văn phòng.",
            "new_names": [],
            "ends_at": {"location": "Nhà Bác Liêm", "hanging": "Tro giấy còn ấm"},
        }
        apply_summary(conn, ch2_id, v2_id, summary_ch2)

        ch2_after = get_chapter(conn, ch2_id)
        assert ch2_after is not None
        assert ch2_after["story_day_start"] == 18
        assert ch2_after["story_day_end"] == 18
        assert find_backward_story_days(conn, book_id) == []

        # Chương 3: nếu mọi cảnh đều là cảnh song song thì không ghi story_day_start/end từ cảnh song song
        ch3_id = create_chapter(conn, book_id, "Chương 3", number=3)["id"]
        v3_id = save_chapter_content(conn, ch3_id, "Bác Liêm ra ga.")["id"]
        summary_ch3 = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Nhà ga",
                    "time_of_day": "morning",
                    "time_expr": {"text": "sáng hôm sau", "anchor": "previous_chapter", "offset_days": 1, "certainty": "exact"},
                    "present": [{"character": f"C-{liem_id}", "mode": "active"}],
                    "summary": "Bác Liêm ra ga.",
                }
            ],
            "events": [],
            "chapter_summary": "Bác Liêm đi ga.",
            "one_line": "Bác Liêm ra ga.",
            "new_names": [],
            "ends_at": {"location": "Nhà ga", "hanging": "Tàu sắp chạy"},
        }
        # Xóa plan để đi nhánh time_expr, nhưng trong summary scene 1 không có pov_character_id -> thêm plan chỉ có cảnh song song
        outline_ch3 = copy.deepcopy(outline_ch2)
        outline_ch3["scenes"] = [copy.deepcopy(outline_ch2["scenes"][1])]
        outline_ch3["scenes"][0]["scene_index"] = 1
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')",
            (ch3_id, json.dumps(outline_ch3, ensure_ascii=False)),
        )
        conn.commit()
        apply_summary(conn, ch3_id, v3_id, summary_ch3)
        ch3_after = get_chapter(conn, ch3_id)
        assert ch3_after is not None
        assert ch3_after["story_day_start"] is None
        assert ch3_after["story_day_end"] is None
        assert ch3_after["summarized_chapter_version_id"] == v3_id
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P2 — Gói outline
# ---------------------------------------------------------------------------


def _make_auth_client(tmp_path: Path, name: str = "api_par.db") -> TestClient:
    db_path = tmp_path / name
    cfg_path = tmp_path / f"{name}.toml"
    app = create_app(database_path=db_path, config_path=cfg_path)
    app.state.ai_transport = httpx.MockTransport(
        lambda request: httpx.Response(500, json={"error": "No mock needed"})
    )
    client = TestClient(app)
    res_setup = client.post("/api/auth/setup", json={"password": "mat-khau-thu-123"})
    assert res_setup.status_code == 204
    return client


def test_p2_outline_context_pack_parallel_block_states_facts_goals_and_preview(
    tmp_path: Path,
) -> None:
    """P2: Khối Cảnh song song bản 6, vị trí, không cắt, G-<id> ở mục tiêu, sự thật đọc trước, API preview."""
    conn = open_database(tmp_path / "pack_par.db")
    try:
        book_id = create_book(conn, "Truyện gói outline song song")["id"]
        hien_id = create_character(conn, book_id, {"name": "Hiền", "tier": "main"})["id"]
        liem_id = create_character(conn, book_id, {"name": "Bác Liêm", "tier": "support"})["id"]
        g_hien = create_character_goal(
            conn, hien_id, {"content": "Tìm ra người đứng sau"}
        )
        create_story_fact(
            conn,
            book_id,
            {
                "label": "Di chúc giả",
                "content": "Bác Liêm tự viết lại di chúc.",
                "parallel_reader_reveal": 1,
            },
        )
        create_story_fact(
            conn,
            book_id,
            {
                "label": "Bí mật giấu kín",
                "content": "Chìa khóa nằm dưới hòn non bộ.",
                "parallel_reader_reveal": 0,
            },
        )

        ch1_id = create_chapter(conn, book_id, "Chương 1", number=1)["id"]
        ch4_id = create_chapter(conn, book_id, "Chương 4", number=4)["id"]

        # Trạng thái 1: chưa chọn người điểm nhìn chính
        p1 = build_context_pack(conn, ch4_id, "outline", direction="Điểm 1")
        assert (
            "## Cảnh song song\n"
            "- Người điểm nhìn chính: (chưa chọn) — không mở cảnh song song."
        ) in p1["text"]
        assert (
            p1["text"].index("## Bây giờ")
            < p1["text"].index("## Cảnh song song")
            < p1["text"].index("## Định hướng của tác giả")
        )
        assert f"  Mục tiêu đang theo (G-{g_hien['id']}): Tìm ra người đứng sau" in p1["text"]
        assert "Di chúc giả: Bác Liêm tự viết lại di chúc. (cho người đọc biết trước)" in p1["text"]
        assert "Bí mật giấu kín: Chìa khóa nằm dưới hòn non bộ. (cho người đọc biết trước)" not in p1["text"]

        # Trạng thái 2: đã chọn người điểm nhìn chính, chưa có chương nào có cảnh song song
        update_setting_profile(
            conn, book_id, {"pov_character_id": hien_id}
        )
        p2 = build_context_pack(conn, ch4_id, "outline", direction="Điểm 2")
        assert (
            "## Cảnh song song\n"
            f"- Người điểm nhìn chính: C-{hien_id} Hiền\n"
            "- Chưa có chương nào có cảnh song song."
        ) in p2["text"]

        # Ghi chương 1 có cảnh song song đã biên niên -> chương 4 ghi cách đây 3 chương; không bị cắt khi ngân sách thấp
        v1_id = save_chapter_content(conn, ch1_id, "Bác Liêm mở két.")["id"]
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, story_day, "
            "day_certainty, is_flashback, time_of_day, location, pov_character_id, present_json, "
            "summary, hanging, created_at) "
            "VALUES (?, ?, 1, 1, 'exact', 0, 'night', 'Phòng riêng', ?, ?, 'Bác Liêm mở két.', '', '2026-11-24T00:00:00Z')",
            (ch1_id, v1_id, liem_id, json.dumps([{"character_id": liem_id, "mode": "active"}])),
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1_id, ch1_id),
        )
        conn.commit()

        p3 = build_context_pack(
            conn,
            ch4_id,
            "outline",
            budget_chars=50,
            direction="Điểm 3",
        )
        assert (
            "## Cảnh song song\n"
            f"- Người điểm nhìn chính: C-{hien_id} Hiền\n"
            "- Chương gần nhất có cảnh song song: chương 1 (cách đây 3 chương)."
        ) in p3["text"]
        par_sec = next(s for s in p3["sections"] if s["section"] == "parallel_scene")
        assert par_sec["required"] is True
        assert par_sec["truncated"] is False
        assert par_sec["dropped_items"] == 0
    finally:
        conn.close()

    # Xem AI sẽ nhận gì (GET /api/chapters/{id}/context_pack?role=outline) có mục parallel_scene
    client = _make_auth_client(tmp_path, "api_preview_p2.db")
    try:
        b_res = client.post("/api/books", json={"title": "Sách xem trước"}).json()
        c_res = client.post(
            f"/api/books/{b_res['id']}/chapters", json={"title": "Chương 1"}
        ).json()
        res_pack = client.get(f"/api/chapters/{c_res['id']}/context_pack?role=outline")
        assert res_pack.status_code == 200
        sec_names = [s["section"] for s in res_pack.json()["sections"]]
        assert "parallel_scene" in sec_names
        assert sec_names.index("now") < sec_names.index("parallel_scene") < sec_names.index("direction")
    finally:
        client.close()


# ---------------------------------------------------------------------------
# P3 — Khuôn dàn ý (Hướng B), K10, K11
# ---------------------------------------------------------------------------


def _make_base_outline_2_scenes(
    main_ref: str,
    other_ref: str,
    *,
    anchor: Any = None,
    include_anchor_key: bool = True,
    parallel_beats: list[dict[str, Any]] | None = None,
    day_offset_1: int = 0,
    day_offset_2: int = 0,
    parallel_first: bool = False,
) -> dict[str, Any]:
    s_main = {
        "scene_index": 2 if parallel_first else 1,
        "day_offset": day_offset_1,
        "flashback_day": None,
        "time_of_day": "morning",
        "location": "Nhà Hiền",
        "pov": main_ref,
        "present": [main_ref],
        "anchor": None,
        "purpose": "Cảnh mạch chính",
        "beats": [
            make_beat("Hiền uống trà sáng.", kind="life", actors=[main_ref]),
            make_beat("Hiền kiểm tra hòm thư.", kind="life", actors=[main_ref]),
        ],
    }
    s_par: dict[str, Any] = {
        "scene_index": 1 if parallel_first else 2,
        "day_offset": day_offset_2,
        "flashback_day": None,
        "time_of_day": "night",
        "location": "Phòng Bác Liêm",
        "pov": other_ref,
        "present": [other_ref],
        "purpose": "Cảnh song song",
        "beats": parallel_beats
        if parallel_beats is not None
        else [
            make_beat("Bác Liêm mở ngăn kéo.", kind="plot", actors=[other_ref]),
            make_beat("Bác Liêm cất chiếc chìa đồng.", kind="character", actors=[other_ref]),
        ],
    }
    if include_anchor_key:
        s_par["anchor"] = anchor
    scenes = [s_par, s_main] if parallel_first else [s_main, s_par]
    return {
        "chapter_goal": "Mục tiêu chương thử",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": ""},
        "scenes": scenes,
        "ends_on": {"kind": "hình ảnh", "text": "Đèn bàn phụt tắt."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _seed_k10_env(tmp_path: Path, db_name: str = "k10.db") -> dict[str, Any]:
    conn = open_database(tmp_path / db_name)
    book_id = create_book(conn, "Sách K10")["id"]
    hien_id = create_character(
        conn, book_id, {"name": "Hiền", "aliases": ["Cô Hiền", "Bé Na"], "tier": "main"}
    )["id"]
    liem_id = create_character(conn, book_id, {"name": "Bác Liêm", "tier": "support"})["id"]
    lan_id = create_character(conn, book_id, {"name": "Lan", "tier": "support"})["id"]
    update_setting_profile(
        conn, book_id, {"pov_character_id": hien_id}
    )

    debt_open = create_foreshadow(
        conn, book_id, {"kind": "question", "label": "Chiếc hộp gỗ", "content": "Hộp khóa kín"}
    )
    debt_closed = create_foreshadow(
        conn, book_id, {"kind": "question", "label": "Nợ đã giải", "content": "Đã xong"}
    )
    update_foreshadow(conn, debt_closed["id"], {"status": "resolved"})

    thread_open = create_plot_thread(
        conn, book_id, {"title": "Điều tra di chúc", "content": "Lần theo chữ ký"}
    )
    thread_closed = create_plot_thread(
        conn, book_id, {"title": "Tuyến đã đóng", "content": "Xong rồi"}
    )
    update_plot_thread(conn, thread_closed["id"], {"status": "done"})

    goal_liem_open = create_character_goal(conn, liem_id, {"content": "Đổi bản di chúc"})
    goal_lan_open = create_character_goal(conn, lan_id, {"content": "Tìm chỗ trọ"})
    goal_liem_closed = create_character_goal(conn, liem_id, {"content": "Mục tiêu đã xong"})
    close_character_goal(conn, goal_liem_closed["id"], status="achieved")

    fact_reveal = create_story_fact(
        conn,
        book_id,
        {
            "label": "Bản sao thứ hai",
            "content": "Bác Liêm giữ một bản sao.",
            "parallel_reader_reveal": 1,
        },
    )
    fact_hidden = create_story_fact(
        conn,
        book_id,
        {
            "label": "Bí mật giấu người đọc",
            "content": "Ai là chủ mưu.",
            "parallel_reader_reveal": 0,
        },
    )

    ch1_id = create_chapter(conn, book_id, "Chương 1", number=1)["id"]
    ch2_id = create_chapter(conn, book_id, "Chương 2", number=2)["id"]
    ch7_id = create_chapter(conn, book_id, "Chương 7", number=7)["id"]
    return {
        "conn": conn,
        "book_id": book_id,
        "hien_id": hien_id,
        "hien_ref": f"C-{hien_id}",
        "liem_id": liem_id,
        "liem_ref": f"C-{liem_id}",
        "lan_id": lan_id,
        "lan_ref": f"C-{lan_id}",
        "debt_open_ref": f"D-{debt_open['id']}",
        "debt_closed_ref": f"D-{debt_closed['id']}",
        "thread_open_ref": f"T-{thread_open['id']}",
        "thread_closed_ref": f"T-{thread_closed['id']}",
        "goal_liem_open_ref": f"G-{goal_liem_open['id']}",
        "goal_lan_open_ref": f"G-{goal_lan_open['id']}",
        "goal_liem_closed_ref": f"G-{goal_liem_closed['id']}",
        "fact_reveal_ref": f"F-{fact_reveal['id']}",
        "fact_hidden_ref": f"F-{fact_hidden['id']}",
        "ch1_id": ch1_id,
        "ch2_id": ch2_id,
        "ch7_id": ch7_id,
    }


def test_p3_outline_shape_anchor_direction_b(tmp_path: Path) -> None:
    """P3 (Hướng B): Cảnh thường thiếu anchor qua khuôn; cảnh song song thiếu anchor bị K10 chặn; anchor sai khuôn bị K5."""
    env = _seed_k10_env(tmp_path, "shape_anchor.db")
    conn = env["conn"]
    try:
        known = {
            env["hien_ref"],
            env["liem_ref"],
            env["thread_open_ref"],
        }

        # Cảnh thường thiếu khóa anchor -> qua khuôn
        normal_no_anchor = _make_base_outline_2_scenes(env["hien_ref"], env["hien_ref"])
        normal_no_anchor["scenes"][0].pop("anchor", None)
        normal_no_anchor["scenes"][1].pop("anchor", None)
        assert _outline_shape_errors(normal_no_anchor) == []
        assert check_outline(normal_no_anchor, known) == []

        # Cảnh song song thiếu khóa anchor -> qua khuôn nhưng K10 chặn như anchor null
        par_no_anchor = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            include_anchor_key=False,
        )
        assert _outline_shape_errors(par_no_anchor) == []
        k10_errs = _check_outline_ledger(conn, env["ch2_id"], par_no_anchor)
        assert any(e["code"] == "K10" and "thiếu mục neo" in e["message"] for e in k10_errs)

        # anchor sai khuôn: kiểu sai, kind lạ, id rỗng, thiếu kind/id, khóa thừa
        for bad_anchor in (
            "T-1",
            123,
            [],
            {},
            {"kind": "invalid", "id": "T-1"},
            {"kind": "thread"},
            {"kind": "thread", "id": ""},
            {"kind": "thread", "id": 1},
            {"kind": "thread", "id": "T-1", "extra": 1},
        ):
            bad_out = _make_base_outline_2_scenes(
                env["hien_ref"],
                env["liem_ref"],
                anchor=bad_anchor,
            )
            errs = _outline_shape_errors(bad_out)
            assert errs and errs[0]["code"] == "K5"
    finally:
        conn.close()


def test_p3_k10_main_present_and_normal_scene_with_anchor(tmp_path: Path) -> None:
    """P3: K10 chặn main có mặt, anchor ở cảnh thường; chưa chọn pov chính thì không K10/K11."""
    env = _seed_k10_env(tmp_path, "k10_main_present.db")
    conn = env["conn"]
    try:
        out_par = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=[
                make_beat("Bác Liêm xử lý giấy.", kind="plot", mode="fixed", actors=[env["liem_ref"]], threads=[env["thread_open_ref"]]),
                make_beat("Bác Liêm uống nước.", kind="life", actors=[env["liem_ref"]]),
            ],
        )
        assert _check_outline_ledger(conn, env["ch2_id"], out_par) == []

        # 1. main có mặt trong present -> K10
        out_present = copy.deepcopy(out_par)
        out_present["scenes"][1]["present"] = [env["liem_ref"], env["hien_ref"]]
        errs_pres = _check_outline_ledger(conn, env["ch2_id"], out_present)
        assert any(e["code"] == "K10" and "có mặt" in e["message"] for e in errs_pres)

        # 2. Cảnh thường có anchor khác null -> K10
        out_norm_anchor = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["hien_ref"],
        )
        out_norm_anchor["scenes"][0]["anchor"] = {"kind": "thread", "id": env["thread_open_ref"]}
        errs_norm = _check_outline_ledger(conn, env["ch2_id"], out_norm_anchor)
        assert any(
            e["code"] == "K10" and "anchor chỉ dùng cho cảnh song song" in e["message"]
            for e in errs_norm
        )

        # 3. Sách chưa chọn pov_character_id -> không K10, không K11
        update_setting_profile(
            conn, env["book_id"], {"pov_character_id": None}
        )
        assert _check_outline_ledger(conn, env["ch2_id"], out_present) == []
        assert _outline_ledger_warnings(conn, env["ch2_id"], out_present) == []
    finally:
        conn.close()


def test_p3_k10_anchor_kinds_and_plot_beat_changes(tmp_path: Path) -> None:
    """P3: K10 chặn neo sai/đóng và neo không có nhịp plot đổi mục neo; ca âm cả 4 loại neo đạt."""
    env = _seed_k10_env(tmp_path, "k10_anchors.db")
    conn = env["conn"]
    try:
        # A. Các ca chặn neo sai / không mở (4 loại, gồm goal của người khác và fact cờ tắt)
        bad_anchors = [
            {"kind": "debt", "id": env["debt_closed_ref"]},
            {"kind": "thread", "id": env["thread_closed_ref"]},
            {"kind": "goal", "id": env["goal_lan_open_ref"]},
            {"kind": "goal", "id": env["goal_liem_closed_ref"]},
            {"kind": "fact", "id": env["fact_hidden_ref"]},
            {"kind": "debt", "id": "D-99999"},
        ]
        for bad_a in bad_anchors:
            out = _make_base_outline_2_scenes(
                env["hien_ref"], env["liem_ref"], anchor=bad_a
            )
            errs = _check_outline_ledger(conn, env["ch2_id"], out)
            assert any(e["code"] == "K10" for e in errs), f"Kỳ vọng chặn với anchor {bad_a}"

        # B. Neo hợp lệ nhưng không có nhịp plot nào đổi mục neo (mỗi loại 1 ca, gồm nhịp life có debt_actions)
        no_plot_cases = [
            (
                {"kind": "debt", "id": env["debt_open_ref"]},
                [
                    make_beat("Nhắc nợ ở nhịp đời thường.", kind="life", actors=[env["liem_ref"]], debt_actions=[{"debt_id": env["debt_open_ref"], "action": "hint", "mode": "parallel_scene"}]),
                    make_beat("Bác Liêm uống trà.", kind="plot", actors=[env["liem_ref"]]),
                ],
            ),
            (
                {"kind": "thread", "id": env["thread_open_ref"]},
                [
                    make_beat("Bác Liêm ngồi nghĩ.", kind="plot", actors=[env["liem_ref"]], threads=[]),
                    make_beat("Nhịp nhân vật.", kind="character", actors=[env["liem_ref"]]),
                ],
            ),
            (
                {"kind": "fact", "id": env["fact_reveal_ref"]},
                [
                    make_beat("Bác Liêm không lộ sự thật nào.", kind="plot", actors=[env["liem_ref"]], reveals=[]),
                    make_beat("Nhịp đời thường.", kind="life", actors=[env["liem_ref"]]),
                ],
            ),
            (
                {"kind": "goal", "id": env["goal_liem_open_ref"]},
                [
                    make_beat("Bác Liêm chỉ ăn cơm (life).", kind="life", actors=[env["liem_ref"]]),
                    make_beat("Lan đi qua (không có pov trong actors).", kind="plot", actors=[env["lan_ref"]]),
                ],
            ),
        ]
        # Cho cảnh 2 có cả lan khi test goal không có pov trong actors
        for idx_case, (anc, beats) in enumerate(no_plot_cases):
            out = _make_base_outline_2_scenes(
                env["hien_ref"],
                env["liem_ref"],
                anchor=anc,
                parallel_beats=beats,
            )
            if idx_case == 3:
                out["scenes"][1]["present"] = [env["liem_ref"], env["lan_ref"]]
            errs = _check_outline_ledger(conn, env["ch2_id"], out)
            assert any(
                e["code"] == "K10" and "không có nhịp cốt truyện" in e["message"]
                for e in errs
            ), f"Kỳ vọng K10 không nhịp plot đổi neo ở ca {idx_case}"

        # C. Ca âm: đủ điều kiện cho cả 4 loại neo -> không có K10
        good_cases = [
            (
                {"kind": "debt", "id": env["debt_open_ref"]},
                [
                    make_beat(
                        "Bác Liêm giấu chiếc hộp gỗ.",
                        kind="plot",
                        actors=[env["liem_ref"]],
                        debt_actions=[{"debt_id": env["debt_open_ref"], "action": "hint", "mode": "parallel_scene"}],
                    ),
                    make_beat("Bác Liêm đóng cửa.", kind="life", actors=[env["liem_ref"]]),
                ],
            ),
            (
                {"kind": "thread", "id": env["thread_open_ref"]},
                [
                    make_beat(
                        "Bác Liêm sửa chữ ký trên giấy.",
                        kind="plot",
                        mode="fixed",
                        actors=[env["liem_ref"]],
                        threads=[env["thread_open_ref"]],
                    ),
                    make_beat("Bác Liêm thở dài.", kind="character", actors=[env["liem_ref"]]),
                ],
            ),
            (
                {"kind": "fact", "id": env["fact_reveal_ref"]},
                [
                    make_beat(
                        "Bác Liêm đưa bản sao cho Lan xem.",
                        kind="plot",
                        mode="fixed",
                        actors=[env["liem_ref"], env["lan_ref"]],
                        reveals=[{"fact_id": env["fact_reveal_ref"], "to": [env["lan_ref"]]}],
                    ),
                    make_beat("Lan im lặng.", kind="character", actors=[env["lan_ref"]]),
                ],
            ),
            (
                {"kind": "goal", "id": env["goal_liem_open_ref"]},
                [
                    make_beat(
                        "Bác Liêm quyết định tráo bản di chúc ngay đêm nay.",
                        kind="plot",
                        actors=[env["liem_ref"]],
                    ),
                    make_beat("Phòng tối om.", kind="life", actors=[env["liem_ref"]]),
                ],
            ),
        ]
        for idx_good, (anc, beats) in enumerate(good_cases):
            out = _make_base_outline_2_scenes(
                env["hien_ref"],
                env["liem_ref"],
                anchor=anc,
                parallel_beats=beats,
            )
            if idx_good == 2:
                out["scenes"][1]["present"] = [env["liem_ref"], env["lan_ref"]]
            errs = _check_outline_ledger(conn, env["ch2_id"], out)
            assert [e for e in errs if e["code"] == "K10"] == []
    finally:
        conn.close()


def test_p3_k10_count_position_day_offset_and_gap_warning(tmp_path: Path) -> None:
    """P3: Hai cảnh song song, không ở cuối, day_offset muộn hơn, khoảng cách chương (chặn vs warning khi xin)."""
    env = _seed_k10_env(tmp_path, "k10_rules.db")
    conn = env["conn"]
    try:
        good_par_beats = [
            make_beat(
                "Bác Liêm sửa giấy tờ.",
                kind="plot",
                mode="fixed",
                actors=[env["liem_ref"]],
                threads=[env["thread_open_ref"]],
            ),
            make_beat("Đèn tắt.", kind="life", actors=[env["liem_ref"]]),
        ]

        # 1. Cảnh song song không ở cuối -> chặn K10
        out_not_last = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=good_par_beats,
            parallel_first=True,
        )
        errs_pos = _check_outline_ledger(conn, env["ch2_id"], out_not_last)
        assert any(e["code"] == "K10" and "cuối chương" in e["message"] for e in errs_pos)

        # 2. Hai cảnh song song trong một chương -> chặn K10 (vượt max_per_chapter = 1)
        out_two_par = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=good_par_beats,
        )
        par_third = copy.deepcopy(out_two_par["scenes"][1])
        par_third["scene_index"] = 3
        out_two_par["scenes"].append(par_third)
        errs_two = _check_outline_ledger(conn, env["ch2_id"], out_two_par)
        assert any(e["code"] == "K10" and "vượt mức tối đa 1" in e["message"] for e in errs_two)

        # 3. day_offset muộn hơn cảnh trước -> chặn; bằng hoặc sớm hơn -> không chặn
        out_late = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=good_par_beats,
            day_offset_1=1,
            day_offset_2=2,
        )
        errs_late = _check_outline_ledger(conn, env["ch2_id"], out_late)
        assert any(e["code"] == "K10" and "muộn hơn cảnh trước" in e["message"] for e in errs_late)

        out_early = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=good_par_beats,
            day_offset_1=2,
            day_offset_2=0,
        )
        assert _check_outline_ledger(conn, env["ch2_id"], out_early) == []

        # 4. Cách chương 1 (có cảnh song song) mới 3 chương tại chương 4 -> chỉ cảnh báo K10, không chặn
        v1_id = save_chapter_content(conn, env["ch1_id"], "Bác Liêm thức đêm.")["id"]
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, story_day, "
            "day_certainty, is_flashback, time_of_day, location, pov_character_id, present_json, "
            "summary, hanging, created_at) "
            "VALUES (?, ?, 1, 1, 'exact', 0, 'night', 'Phòng', ?, ?, 'Bác Liêm.', '', '2026-11-24T00:00:00Z')",
            (env["ch1_id"], v1_id, env["liem_id"], json.dumps([{"character_id": env["liem_id"], "mode": "active"}])),
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1_id, env["ch1_id"]),
        )
        conn.commit()
        ch4_id = create_chapter(conn, env["book_id"], "Chương 4", number=4)["id"]

        out_gap = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=good_par_beats,
        )
        # Không chặn ở _check_outline_ledger, chỉ cảnh báo K10 ở _outline_ledger_warnings
        assert _check_outline_ledger(conn, ch4_id, out_gap) == []
        warns_gap = _outline_ledger_warnings(conn, ch4_id, out_gap)
        assert any(w["code"] == "K10" and "khoảng cách tối thiểu 5" in w["message"] for w in warns_gap)

        # Chương 7 (7 - 1 = 6 >= 5) -> không lỗi, không cảnh báo K10
        assert _check_outline_ledger(conn, env["ch7_id"], out_gap) == []
        warns_ch7 = _outline_ledger_warnings(conn, env["ch7_id"], out_gap)
        assert [w for w in warns_ch7 if w["code"] == "K10"] == []

        # Chạy thật qua create_writing_run: 1 lần gọi, qua ngay và lưu cảnh báo K10
        t_req, rec_req = _make_queued_transport([json.dumps(out_gap, ensure_ascii=False)])
        run_req = create_writing_run(
            conn,
            ch4_id,
            "Mở cảnh Bác Liêm",
            config=_TEST_AI_CONFIG,
            transport=t_req,
        )
        assert run_req["status"] == "awaiting_outline_approval"
        assert len(rec_req) == 1
        steps_req = [
            s for s in list_writing_steps(conn, chapter_id=ch4_id)
            if s["writing_run_id"] == run_req["id"]
        ]
        assert any(
            w.get("code") == "K10"
            for w in (steps_req[0]["gate_results_json"][0].get("warnings") or [])
        )
    finally:
        conn.close()


def test_l41_k10_closed_debt_and_disabled_fact_exact_reasons(tmp_path: Path) -> None:
    """L41: K10 neo vào nợ đã đóng hoặc sự thật cờ tắt phải trả đúng lý do của K10."""
    env = _seed_k10_env(tmp_path, "l41_reasons.db")
    conn = env["conn"]
    try:
        # 1. Neo vào nợ đã đóng (resolved)
        out_closed_debt = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "debt", "id": env["debt_closed_ref"]},
            parallel_beats=[
                make_beat(
                    "Bác Liêm kiểm tra chiếc hộp.",
                    kind="plot",
                    actors=[env["liem_ref"]],
                    debt_actions=[{"debt_id": env["debt_closed_ref"], "action": "hint", "mode": "parallel_scene"}],
                ),
            ],
        )
        errs_debt = _check_outline_ledger(conn, env["ch2_id"], out_closed_debt)
        assert any(
            e["code"] == "K10"
            and f"mục neo nợ truyện '{env['debt_closed_ref']}' không có thật hoặc không còn mở." in e["message"]
            for e in errs_debt
        )

        # 2. Neo vào sự thật chưa bật cờ parallel_reader_reveal
        out_disabled_fact = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "fact", "id": env["fact_hidden_ref"]},
            parallel_beats=[
                make_beat(
                    "Bác Liêm lộ bí mật.",
                    kind="plot",
                    mode="fixed",
                    actors=[env["liem_ref"]],
                    reveals=[{"fact_id": env["fact_hidden_ref"], "to": [env["lan_ref"]]}],
                ),
            ],
        )
        out_disabled_fact["scenes"][1]["present"] = [env["liem_ref"], env["lan_ref"]]
        errs_fact = _check_outline_ledger(conn, env["ch2_id"], out_disabled_fact)
        assert any(
            e["code"] == "K10"
            and f"mục neo sự thật '{env['fact_hidden_ref']}' không có thật hoặc chưa bật cờ cho người đọc biết trước." in e["message"]
            for e in errs_fact
        )
    finally:
        conn.close()


def test_p3_k11_main_character_mentions_warning(tmp_path: Path) -> None:
    """P3: K11 cảnh báo khi quá nửa nhịp của cảnh song song nhắc main; đúng một nửa không cảnh báo."""
    env = _seed_k10_env(tmp_path, "k11.db")
    conn = env["conn"]
    try:
        # 3 nhịp, 2 nhịp nhắc main (một qua alias NFD chữ thường, một qua actors) -> 2/3 > 50% -> K11
        nfd_alias = unicodedata.normalize("NFD", "cô hiền")
        beats_over_half = [
            make_beat(
                f"Bác Liêm nhắc tới {nfd_alias} trong lúc nói chuyện.",
                kind="plot",
                mode="fixed",
                actors=[env["liem_ref"]],
                threads=[env["thread_open_ref"]],
            ),
            make_beat(
                "Một việc bất ngờ xảy ra.",
                kind="plot",
                actors=[env["liem_ref"], env["hien_ref"]],
            ),
            make_beat(
                "Bác Liêm cất chiếc chìa khóa.",
                kind="life",
                actors=[env["liem_ref"]],
            ),
        ]
        out_warn = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=beats_over_half,
        )
        warns = _outline_ledger_warnings(conn, env["ch2_id"], out_warn)
        assert any(w["code"] == "K11" and "2/3" in w["message"] for w in warns)

        # Đúng 1 nửa (2/4 nhịp, gồm 1 nhịp có chữ "nghiền ngẫm" chứa chuỗi "hiền" nhưng không khớp ranh giới tên) -> không K11
        beats_half = [
            make_beat(
                "Bác Liêm nhớ tới Hiền.",
                kind="plot",
                mode="fixed",
                actors=[env["liem_ref"]],
                threads=[env["thread_open_ref"]],
            ),
            make_beat(
                "Bác Liêm muốn tìm hiểu việc riêng.",
                kind="character",
                actors=[env["liem_ref"]],
                aim="Nhờ người theo dõi Bé Na.",
            ),
            make_beat(
                "Bác Liêm ngồi nghiền ngẫm bức ảnh cũ.",
                kind="life",
                actors=[env["liem_ref"]],
            ),
            make_beat(
                "Bác Liêm đi ngủ sớm.",
                kind="life",
                actors=[env["liem_ref"]],
            ),
        ]
        out_half = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=beats_half,
        )
        warns_half = _outline_ledger_warnings(conn, env["ch2_id"], out_half)
        assert [w for w in warns_half if w["code"] == "K11"] == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P5 — Màn và API
# ---------------------------------------------------------------------------


def test_p5_api_setting_profile_and_writing_run_no_removed_fields(tmp_path: Path) -> None:
    """P5: setting_profile và writing_run không còn các trường công tắc đã gỡ."""
    db_path = tmp_path / "api_p5.db"
    cfg_path = tmp_path / "api_p5.toml"
    app = create_app(database_path=db_path, config_path=cfg_path)
    app.state.config_path = cfg_path

    cfg_path.write_text(
        '[connection]\nfirst_token_timeout_s = 10\nstream_gap_timeout_s = 5\nretry_count = 0\n\n'
        '[defaults]\nchat_model = "m-chinh"\n\n'
        '[[provider]]\nname = "mock"\nkind = "openai_compatible"\nbase_url = "https://mock.local/v1"\napi_key = "sk-mock-only"\n\n'
        '[[model]]\nname = "m-chinh"\nprovider = "mock"\nmax_output_tokens = 4096\n',
        encoding="utf-8",
    )

    client = TestClient(app)
    try:
        assert client.post("/api/auth/setup", json={"password": "mat-khau-thu-123"}).status_code == 204
        b_id = client.post("/api/books", json={"title": "Sách P5"}).json()["id"]
        hien = client.post(f"/api/books/{b_id}/characters", json={"name": "Hiền", "tier": "main"}).json()
        ch1 = client.post(f"/api/books/{b_id}/chapters", json={"title": "Chương 1"}).json()

        res_ok = client.put(
            f"/api/books/{b_id}/setting_profile",
            json={"pov_character_id": hien["id"]},
        )
        assert res_ok.status_code == 200
        assert set(res_ok.json().keys()) == {
            "book_id",
            "cultural_sphere",
            "temporal_era",
            "world_rule_mode",
            "story_elements",
            "narrative_pov",
            "pov_character_id",
            "calendar_kind",
            "calendar_start_date",
            "custom_year_start",
            "custom_year_template",
        }

        sample_outline = _make_base_outline_2_scenes(f"C-{hien['id']}", f"C-{hien['id']}")
        app.state.ai_transport, _ = _make_queued_transport(
            [json.dumps(sample_outline, ensure_ascii=False)]
        )

        res_run1 = client.post(
            "/api/writing_runs",
            json={"chapter_id": ch1["id"], "direction": "Mạch chính bình thường"},
        )
        assert res_run1.status_code == 200
        assert set(res_run1.json().keys()) == {
            "id",
            "chapter_id",
            "direction",
            "status",
            "failed_status",
            "error",
            "draft_chapter_version_id",
            "created_at",
            "book_id",
            "chapter_number",
            "chapter_title",
            "fallback_model",
            "interrupted_at_startup",
            "last_activity_at",
        }
        assert res_run1.json()["fallback_model"] is None
        assert client.get(f"/api/writing_runs/{res_run1.json()['id']}").status_code == 200
    finally:
        client.close()


def test_p5_js_static_parallel_scene_ui() -> None:
    """P5: Kiểm tĩnh nhãn Sự kiện song song, Cho người đọc biết trước và sạch chữ cũ trong web/js/."""
    world_js = (_REPO_ROOT / "web" / "js" / "world.js").read_text(encoding="utf-8")
    assert "Chọn người điểm nhìn chính trước" not in world_js
    assert "Dòng đổi góc nhìn" not in world_js

    review_js = (_REPO_ROOT / "web" / "js" / "outline_review.js").read_text(encoding="utf-8")
    assert "Xin cảnh song song ở chương này" not in review_js
    assert "Sự kiện song song" in review_js
    assert "Neo: ${s.anchor.id}" not in review_js
    assert "anchorNameMap.get(s.anchor.id)" in review_js

    foreshadows_js = (_REPO_ROOT / "web" / "js" / "foreshadows.js").read_text(encoding="utf-8")
    assert "Sự kiện song song" in foreshadows_js

    story_facts_js = (_REPO_ROOT / "web" / "js" / "story_facts.js").read_text(encoding="utf-8")
    assert "Cho người đọc biết trước" in story_facts_js
    assert "Cho người đọc biết trước qua cảnh song song" not in story_facts_js

    for js_file in (_REPO_ROOT / "web" / "js").glob("*.js"):
        txt = js_file.read_text(encoding="utf-8")
        assert "cảnh song song" not in txt.lower(), f"{js_file.name} còn chữ 'cảnh song song'"
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
            assert forbidden not in txt, f"{js_file.name} chứa {forbidden}"

    removed_terms = (
        "parallel_scene_" + "enabled",
        "parallel_scene_" + "requested",
        "pov_switch_" + "line_template",
        "parallel_line_" + "skipped",
    )
    allowed_suffixes = {".py", ".js", ".html", ".css", ".sql", ".md", ".toml"}
    excluded_names = {
        "039_parallel_scene.sql",
        "040_drop_parallel_switches.sql",
        "naming_banned.txt",
    }
    for root_name in ("app", "web", "tests"):
        for path in (_REPO_ROOT / root_name).rglob("*"):
            if (
                not path.is_file()
                or path.suffix not in allowed_suffixes
                or path.name in excluded_names
            ):
                continue
            src = path.read_text(encoding="utf-8", errors="ignore")
            for term in removed_terms:
                assert term not in src, f"{path} vẫn còn tên đã gỡ '{term}'"


# ---------------------------------------------------------------------------
# P6 — brief bản 5 và gói brief
# ---------------------------------------------------------------------------


def test_p6_brief_shape_requires_basis_and_retries(tmp_path: Path) -> None:
    """P6: beats_plan thiếu basis -> lỗi khuôn json và run_brief gọi lại; có basis -> qua."""
    env = _seed_k10_env(tmp_path, "brief_basis.db")
    conn = env["conn"]
    try:
        outline = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=[
                make_beat(
                    "Bác Liêm sửa giấy tờ.",
                    kind="plot",
                    mode="fixed",
                    actors=[env["liem_ref"]],
                    threads=[env["thread_open_ref"]],
                ),
                make_beat("Đèn tắt.", kind="life", actors=[env["liem_ref"]]),
            ],
        )
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')",
            (env["ch2_id"], json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()

        valid_brief = {
            "frame": {"now": "Sáng sớm", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Nhà Hiền",
                    "people": [{"character": env["hien_ref"]}],
                    "beats_plan": make_beats_plan(2),
                },
                {
                    "scene_index": 2,
                    "setting": "Phòng Bác Liêm",
                    "people": [{"character": env["liem_ref"]}],
                    "beats_plan": make_beats_plan(2),
                },
            ],
            "ends_on": None,
            "used_ids": [],
        }
        assert _check_brief_shape(valid_brief, [1, 2], outline) == []

        # Thiếu basis hoặc rỗng -> lỗi khuôn json (như thiếu how)
        missing_basis = copy.deepcopy(valid_brief)
        missing_basis["scenes"][0]["beats_plan"][0].pop("basis")
        assert {
            "code": "json",
            "message": "Cảnh 1, beats_plan[1]: cần 'basis' là chuỗi khác rỗng.",
        } in _check_brief_shape(missing_basis, [1, 2], outline)

        empty_basis = copy.deepcopy(valid_brief)
        empty_basis["scenes"][1]["beats_plan"][1]["basis"] = "   "
        assert {
            "code": "json",
            "message": "Cảnh 2, beats_plan[2]: cần 'basis' là chuỗi khác rỗng.",
        } in _check_brief_shape(empty_basis, [1, 2], outline)

        # run_brief gọi lại khi thiếu basis, lần 2 đủ basis -> lưu được
        transport, recorded = _make_queued_transport(
            [
                json.dumps(missing_basis, ensure_ascii=False),
                json.dumps(valid_brief, ensure_ascii=False),
            ]
        )
        saved = run_brief(
            conn, env["ch2_id"], config=_TEST_AI_CONFIG, transport=transport
        )
        assert len(recorded) == 2
        assert "cần 'basis' là chuỗi khác rỗng." in recorded[1]["messages"][-1]["content"]
        assert saved["scenes"][0]["beats_plan"][0]["basis"]
    finally:
        conn.close()


def test_p6_brief_prompt_direction_parallel_note_and_budget(tmp_path: Path) -> None:
    """P6: Khối Định hướng của tác giả đúng vị trí/nguyên văn, dòng cảnh song song trước JSON dàn ý, trần 366000."""
    assert DEFAULT_CONTEXT_BUDGET_CHARS["brief"] == 366000

    env = _seed_k10_env(tmp_path, "brief_prompt.db")
    conn = env["conn"]
    try:
        # Tạo chương 1 đã biên niên để có khối CHƯƠNG TRƯỚC
        v1_id = save_chapter_content(conn, env["ch1_id"], "Hiền bước qua cổng sắt.")["id"]
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, story_day, "
            "day_certainty, is_flashback, time_of_day, location, pov_character_id, present_json, "
            "summary, hanging, created_at) "
            "VALUES (?, ?, 1, 1, 'exact', 0, 'morning', 'Cổng', ?, ?, 'Hiền qua cổng.', '', '2026-11-24T00:00:00Z')",
            (env["ch1_id"], v1_id, env["hien_id"], json.dumps([{"character_id": env["hien_id"], "mode": "active"}])),
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1_id, env["ch1_id"]),
        )

        outline = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=[
                make_beat(
                    "Bác Liêm sửa giấy.",
                    kind="plot",
                    mode="fixed",
                    actors=[env["liem_ref"]],
                    threads=[env["thread_open_ref"]],
                ),
                make_beat("Đèn tắt.", kind="life", actors=[env["liem_ref"]]),
            ],
        )
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')",
            (env["ch2_id"], json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()

        preset = get_effective_preset(conn, env["book_id"])
        raw_dir = '  Hiền nói nguyên văn: "Đừng mở ngăn tủ ấy."\n  Bác Liêm đốt giấy cuối chương.  '
        prompt_with_dir = build_brief_prompt(
            conn, env["ch2_id"], preset, direction=raw_dir
        )
        assert f"## Định hướng của tác giả\n{raw_dir.strip()}" in prompt_with_dir
        pos_prev = prompt_with_dir.index("## CHƯƠNG TRƯỚC")
        pos_dir = prompt_with_dir.index("## Định hướng của tác giả")
        pos_out = prompt_with_dir.index("## Dàn ý đã duyệt")
        assert pos_prev < pos_dir < pos_out

        expected_par_line = (
            f"Cảnh 2 là cảnh song song (điểm nhìn {env['liem_ref']} Bác Liêm; "
            f"neo: {env['thread_open_ref']} Điều tra di chúc)."
        )
        assert f"## Dàn ý đã duyệt\n{expected_par_line}\n{{" in prompt_with_dir

        # Định hướng trống / None -> bỏ khối Định hướng của tác giả
        prompt_no_dir = build_brief_prompt(conn, env["ch2_id"], preset, direction="   ")
        assert "## Định hướng của tác giả" not in prompt_no_dir

        # run_brief lấy direction từ writing_run
        wr_id = int(
            conn.execute(
                "INSERT INTO writing_run (chapter_id, direction, "
                "status, failed_status, error, created_at) "
                "VALUES (?, 'Giữ nguyên câu thoại của Hiền', 'briefing', NULL, '', '2026-11-24T00:00:00Z')",
                (env["ch2_id"],),
            ).lastrowid
        )
        conn.commit()
        valid_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {"scene_index": 1, "setting": "Nhà", "people": [{"character": env["hien_ref"]}], "beats_plan": make_beats_plan(2)},
                {"scene_index": 2, "setting": "Phòng", "people": [{"character": env["liem_ref"]}], "beats_plan": make_beats_plan(2)},
            ],
            "ends_on": None,
            "used_ids": [],
        }
        t_run, rec_run = _make_queued_transport([json.dumps(valid_brief, ensure_ascii=False)])
        run_brief(
            conn,
            env["ch2_id"],
            writing_run_id=wr_id,
            config=_TEST_AI_CONFIG,
            transport=t_run,
        )
        assert rec_run[0]["messages"][0]["role"] == "system"
        assert "## Định hướng của tác giả\nGiữ nguyên câu thoại của Hiền" in rec_run[0]["messages"][1]["content"]
    finally:
        conn.close()

    # API GET /api/chapters/{id}/context_pack?role=brief truyền direction của lượt mới nhất
    client = _make_auth_client(tmp_path, "brief_preview_p6.db")
    try:
        b_id = client.post("/api/books", json={"title": "Sách P6 API"}).json()["id"]
        c1 = client.post(f"/api/books/{b_id}/characters", json={"name": "Hiền", "tier": "main"}).json()
        ch_id = client.post(f"/api/books/{b_id}/chapters", json={"title": "Chương 1"}).json()["id"]
        c_conn = open_database(client.app.state.database_path)
        try:
            out_api = _make_base_outline_2_scenes(f"C-{c1['id']}", f"C-{c1['id']}")
            c_conn.execute(
                "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
                "VALUES (?, ?, '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')",
                (ch_id, json.dumps(out_api, ensure_ascii=False)),
            )
            c_conn.execute(
                "INSERT INTO writing_run (chapter_id, direction, "
                "status, failed_status, error, created_at) "
                "VALUES (?, 'Định hướng mới nhất P6', 'done', NULL, '', '2026-11-24T00:00:00Z')",
                (ch_id,),
            )
            c_conn.commit()
        finally:
            c_conn.close()

        res_pack = client.get(f"/api/chapters/{ch_id}/context_pack?role=brief")
        assert res_pack.status_code == 200
        assert res_pack.json()["budget_chars"] == 366000
        assert "## Định hướng của tác giả\nĐịnh hướng mới nhất P6" in res_pack.json()["text"]
    finally:
        client.close()


def test_p6_candidates_path_i_and_fallback_brief_secret_hiding(tmp_path: Path) -> None:
    """P6: Đường i có '— cho người đọc biết trước'; lối lùi ở cảnh song song ẩn content khi cờ tắt, hiện khi cờ bật."""
    env = _seed_k10_env(tmp_path, "path_i_fb.db")
    conn = env["conn"]
    try:
        # Gắn knowledge: Bác Liêm biết cả fact_reveal (cờ bật) và fact_hidden (cờ tắt); Hiền cũng biết fact_hidden
        set_character_knowledge(
            conn,
            int(env["fact_reveal_ref"].split("-")[1]),
            env["liem_id"],
            {"status": "knows", "how": "witnessed"},
        )
        set_character_knowledge(
            conn,
            int(env["fact_hidden_ref"].split("-")[1]),
            env["liem_id"],
            {"status": "knows", "how": "witnessed"},
        )
        set_character_knowledge(
            conn,
            int(env["fact_hidden_ref"].split("-")[1]),
            env["hien_id"],
            {"status": "knows", "how": "witnessed"},
        )

        outline = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "fact", "id": env["fact_reveal_ref"]},
            parallel_beats=[
                make_beat(
                    "Bác Liêm lộ bản sao cho Lan.",
                    kind="plot",
                    mode="fixed",
                    actors=[env["liem_ref"], env["lan_ref"]],
                    reveals=[{"fact_id": env["fact_reveal_ref"], "to": [env["lan_ref"]]}],
                ),
                make_beat("Bác Liêm tránh nhắc chuyện kia.", kind="character", actors=[env["liem_ref"]]),
            ],
        )
        outline["scenes"][1]["present"] = [env["liem_ref"], env["lan_ref"]]

        preset = get_effective_preset(conn, env["book_id"])
        cands = gather_candidates(conn, env["ch2_id"], outline, preset)
        lines_i = cands["lines_by_path"]["i"]
        reveal_line = next(l for l in lines_i if env["fact_reveal_ref"] in l)
        hidden_line = next(l for l in lines_i if env["fact_hidden_ref"] in l)
        assert "— cho người đọc biết trước" in reveal_line
        assert "— cho người đọc biết trước" not in hidden_line
        # Nằm ngay sau phần cảnh, trước phần người biết
        assert (
            reveal_line.index("— cảnh ")
            < reveal_line.index("— cho người đọc biết trước")
            < reveal_line.index("— Bác Liêm:")
        )

        fb = build_fallback_brief(conn, env["ch2_id"], outline)
        sc_main = fb["scenes"][0]
        sc_par = fb["scenes"][1]
        hien_knows = sc_main["people"][0]["knows"]
        liem_knows = next(p["knows"] for p in sc_par["people"] if p["character"] == env["liem_ref"])

        # Cảnh thường không đổi: vẫn có content của fact_hidden
        assert "Bí mật giấu người đọc: Ai là chủ mưu." in hien_knows
        # Cảnh song song: sự thật cờ bật có content (ca âm)
        assert "Bản sao thứ hai: Bác Liêm giữ một bản sao." in liem_knows
        # Cảnh song song: sự thật cờ tắt KHÔNG mang content, chỉ mang label
        assert "Bí mật giấu người đọc" in liem_knows
        assert "Ai là chủ mưu." not in liem_knows
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P7 — Vai viết
# ---------------------------------------------------------------------------


def test_p7_render_brief_text_scene_order_parallel_header_and_no_basis(tmp_path: Path) -> None:
    """P7: render_brief_text sắp theo scene_index, tiêu đề cảnh song song đúng mẫu và không lộ basis."""
    env = _seed_k10_env(tmp_path, "p7_render.db")
    conn = env["conn"]
    try:
        outline = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=[
                make_beat(
                    "Bác Liêm mở ngăn tủ bí mật.",
                    kind="plot",
                    mode="fixed",
                    actors=[env["liem_ref"]],
                    threads=[env["thread_open_ref"]],
                ),
                make_beat("Bác Liêm đóng cửa.", kind="life", actors=[env["liem_ref"]]),
            ],
        )
        secret_basis = "CAN_CU_TUYET_MAT_KHONG_LO_CHO_DRAFT"
        brief_unordered = {
            "frame": {"now": "Buổi tối", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 2,
                    "setting": "Phòng Bác Liêm, ban đêm",
                    "pov": {"character": env["liem_ref"], "preoccupied_with": ""},
                    "background": "",
                    "people": [{"character": env["liem_ref"], "now": "Cảnh giác"}],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [
                        {"beat": 1, "how": "Bác Liêm vặn khóa đồng.", "basis": secret_basis},
                        {"beat": 2, "how": "Bác Liêm tắt đèn bàn.", "basis": secret_basis},
                    ],
                },
                {
                    "scene_index": 1,
                    "setting": "Nhà Hiền, buổi sáng",
                    "pov": {"character": env["hien_ref"], "preoccupied_with": ""},
                    "background": "",
                    "people": [{"character": env["hien_ref"], "now": "Bình tĩnh"}],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [
                        {"beat": 1, "how": "Hiền pha trà.", "basis": secret_basis},
                        {"beat": 2, "how": "Hiền mở thư.", "basis": secret_basis},
                    ],
                },
            ],
            "used_ids": [],
            "ends_on": None,
        }

        rendered = render_brief_text(
            brief_unordered, connection=conn, chapter_id=env["ch2_id"], outline=outline
        )
        assert rendered.index("CẢNH 1 — Nhà Hiền, buổi sáng") < rendered.index(
            "CẢNH 2 — Phòng Bác Liêm, ban đêm (cảnh song song: viết ngôi thứ ba, bám Bác Liêm)"
        )
        assert secret_basis not in rendered
        assert secret_basis not in render_outline_text(outline, 2, brief=brief_unordered)

        # Trường hợp không có setting ở cảnh song song
        brief_no_setting = copy.deepcopy(brief_unordered)
        brief_no_setting["scenes"][0]["setting"] = ""
        rendered_no_setting = render_brief_text(
            brief_no_setting, connection=conn, chapter_id=env["ch2_id"], outline=outline
        )
        assert "CẢNH 2 (cảnh song song: viết ngôi thứ ba, bám Bác Liêm)" in rendered_no_setting

        # build_draft_prompt dùng chapter_plan có brief_json mang basis cũng không được lộ basis
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, brief_text, approved_at, created_at) "
            "VALUES (?, ?, ?, ?, '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')",
            (
                env["ch2_id"],
                json.dumps(outline, ensure_ascii=False),
                json.dumps(brief_unordered, ensure_ascii=False),
                rendered,
            ),
        )
        conn.commit()
        preset = get_effective_preset(conn, env["book_id"])
        draft_prompt = build_draft_prompt(conn, env["ch2_id"], outline, preset)
        assert secret_basis not in draft_prompt
        assert "CẢNH 2 — Phòng Bác Liêm, ban đêm (cảnh song song: viết ngôi thứ ba, bám Bác Liêm)" in draft_prompt
    finally:
        conn.close()


def test_l42_brief_unknown_list_parallel_scene_keeps_main_revealed_fact_when_absent(
    tmp_path: Path,
) -> None:
    """L42: Sự thật lộ ở cảnh mạch chính vẫn nằm trong danh sách cấm lộ của sự kiện song song khi người điểm nhìn vắng mặt; có mặt -> không nằm."""
    from app.pipeline.brief import build_unknown_list

    env = _seed_k10_env(tmp_path, "l42_unknown.db")
    conn = env["conn"]
    try:
        fact_id = int(env["fact_hidden_ref"].split("-")[1])

        # Ca dương: Bác Liêm vắng mặt ở cảnh 1 (cảnh lộ fact_hidden cho Hiền), cảnh 2 là sự kiện song song điểm nhìn Bác Liêm -> VẪN CẤM LỘ ở cảnh 2
        outline_absent = _make_base_outline_2_scenes(
            env["hien_ref"],
            env["liem_ref"],
            anchor={"kind": "thread", "id": env["thread_open_ref"]},
            parallel_beats=[
                make_beat(
                    "Bác Liêm sửa giấy tờ.",
                    kind="plot",
                    mode="fixed",
                    actors=[env["liem_ref"]],
                    threads=[env["thread_open_ref"]],
                ),
            ],
        )
        outline_absent["scenes"][0]["beats"] = [
            make_beat(
                "Hiền đọc thấy manh mối sự thật.",
                kind="plot",
                mode="fixed",
                actors=[env["hien_ref"]],
                reveals=[{"fact_id": env["fact_hidden_ref"], "to": [env["hien_ref"]]}],
            ),
        ]
        unknown_absent = build_unknown_list(conn, env["ch2_id"], outline_absent)
        assert not any(it["id"] == fact_id for it in unknown_absent[1] if it["kind"] == "fact")
        assert any(it["id"] == fact_id for it in unknown_absent[2] if it["kind"] == "fact")

        # Ca âm: Bác Liêm có mặt ở cảnh 1 lúc sự thật lộ -> cảnh 2 KHÔNG nằm trong danh sách cấm lộ của Bác Liêm
        outline_present = copy.deepcopy(outline_absent)
        outline_present["scenes"][0]["present"] = [env["hien_ref"], env["liem_ref"]]
        unknown_present = build_unknown_list(conn, env["ch2_id"], outline_present)
        assert not any(it["id"] == fact_id for it in unknown_present[2] if it["kind"] == "fact")
    finally:
        conn.close()


def test_p7_next_chapter_previous_block_hides_parallel_scene(tmp_path: Path) -> None:
    """P7: CHƯƠNG TRƯỚC gửi vai viết ở chương sau không chứa chữ của cảnh song song chương trước."""
    env = _seed_k10_env(tmp_path, "p7_prev_chap.db")
    conn = env["conn"]
    try:
        main_marker = "Hiền bước qua hiên nhà gạch mát lạnh."
        par_marker = "Bác Liêm lặng lẽ châm lửa đốt phong bì mật."
        v1_id = save_chapter_content(
            conn, env["ch1_id"], f"{main_marker}\n\n***\n\n{par_marker}"
        )["id"]

        summary_ch1 = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Nhà Hiền",
                    "time_of_day": "morning",
                    "time_expr": {"text": "sáng sớm", "anchor": "previous_chapter", "offset_days": 0, "certainty": "exact"},
                    "present": [{"character": env["hien_ref"], "mode": "active"}],
                    "summary": "Hiền ra hiên.",
                },
                {
                    "scene_index": 2,
                    "location": "Phòng riêng",
                    "time_of_day": "night",
                    "time_expr": {"text": "đêm đó", "anchor": "previous_scene", "offset_days": 0, "certainty": "exact"},
                    "present": [{"character": env["liem_ref"], "mode": "active"}],
                    "summary": "Bác Liêm đốt thư.",
                },
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Hiền bước ra hiên.",
                    "participants": [env["hien_ref"]],
                    "kind": "action",
                    "quote": main_marker,
                }
            ],
            "chapter_summary": "Hiền ở nhà; Bác Liêm đốt thư.",
            "one_line": "Hiền ở nhà.",
            "new_names": [],
            "ends_at": {"location": "Phòng riêng", "hanging": "Tro bay lất phất"},
        }
        apply_summary(conn, env["ch1_id"], v1_id, summary_ch1)

        outline_ch2 = _make_base_outline_2_scenes(env["hien_ref"], env["hien_ref"])
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')",
            (env["ch2_id"], json.dumps(outline_ch2, ensure_ascii=False)),
        )
        conn.commit()

        preset = get_effective_preset(conn, env["book_id"])
        draft_prompt_ch2 = build_draft_prompt(conn, env["ch2_id"], outline_ch2, preset)
        assert "CHƯƠNG TRƯỚC" in draft_prompt_ch2
        assert main_marker in draft_prompt_ch2
        assert par_marker not in draft_prompt_ch2
    finally:
        conn.close()

