"""Bộ kiểm thử GD7-NVF5: dấu vết hành xử, hiểu biết đời thường, thẻ đôi mới, Con người lúc này, nâng hạng và màn hình."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import shutil
from typing import Any
import unicodedata

from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import save_config
from app.context_pack import build_context_pack, gather_candidates
from app.main import create_app
from app.pipeline import (
    apply_summary,
    apply_update_state,
    build_consolidate_prompt,
    build_draft_prompt,
    build_fallback_brief,
    build_summarize_prompt,
    build_update_state_prompt,
    check_summary,
    check_update_state,
    consolidate_plot_unit,
    load_prompt_file,
    preview_chapter_reset,
    render_brief_text,
    reset_chapter_ledger,
    run_summarize,
    run_update_state,
)
from app.preset import get_effective_preset, update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    list_findings,
    open_database,
    purge_chapter,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    VALID_PROPOSAL_KINDS,
    accept_proposal,
    close_plot_unit,
    create_character,
    create_character_pair,
    create_relation,
    create_state_row,
    create_plot_unit,
    dismiss_proposal,
    list_character_core_versions,
    list_character_knowledge,
    list_character_pairs,
    list_character_scene_traces,
    list_characters,
    list_ledger_changes,
    list_proposals,
    list_recent_character_scene_traces,
    list_relations,
    list_state_rows,
    load_character_card_schema,
    merge_characters,
    open_plot_unit,
    set_chapter_plot_unit,
    update_character,
    update_setting_profile,
)
from app.world.character import _get_character as get_character
from app.world.character_card import _clear_character_card_schema_cache
from tests.beats_helpers import make_beat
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
            "api_key": "sk-mock-secret",
        }
    ],
    "model": [
        {"name": "model-chinh", "provider": "mock", "max_output_tokens": 4096},
    ],
}


def _make_queued_transport(
    replies: list[Any],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queue = list(replies)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise httpx.ConnectError("Hết câu trả lời giả.", request=request)
        nxt = queue.pop(0)
        if isinstance(nxt, str):
            content = nxt
        elif isinstance(nxt, dict) and "content" in nxt and len(nxt) == 1:
            content = str(nxt["content"])
        else:
            content = json.dumps(nxt, ensure_ascii=False)
        return httpx.Response(
            200,
            json={
                "model": "model-chinh",
                "choices": [
                    {
                        "message": {"content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 80, "total_tokens": 180},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _make_auth_client(
    tmp_path: Path,
    db_name: str = "app_f5.db",
    transport: httpx.MockTransport | None = None,
) -> tuple[TestClient, Path]:
    db_path = tmp_path / db_name
    cfg_path = tmp_path / f"cfg_{db_name}.toml"
    save_config(_TEST_AI_CONFIG, cfg_path)
    app = create_app(database_path=db_path, config_path=cfg_path)
    if transport is not None:
        app.state.ai_transport = transport
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "mat-khau-f5-123"}).status_code in (200, 204)
    assert client.post("/api/auth/login", json={"password": "mat-khau-f5-123"}).status_code in (200, 204)
    return client, db_path


def _extract_design_fence(heading_marker: str, fence_index: int = 0) -> str:
    design_text = read_design_doc("08_LOI_DAN_CAC_VAI.md")
    idx = design_text.index(heading_marker)
    lines = design_text[idx:].splitlines()
    fences = [i for i, line in enumerate(lines) if line.strip() == "```"]
    start = fences[fence_index * 2]
    end = fences[fence_index * 2 + 1]
    return unicodedata.normalize("NFC", "\n".join(lines[start + 1 : end]))


def _make_outline(
    scene_chars: list[str],
    pov: str,
    location: str = "Sân đình",
    gap_days: int = 1,
) -> dict[str, Any]:
    return {
        "chapter_goal": "Kiểm tra nối tiếp cảnh",
        "time_plan": {"gap_days": gap_days, "certainty": "exact", "note": ""},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": location,
                "pov": pov,
                "present": scene_chars,
                "purpose": "Gặp nhau bàn việc",
                "beats": [make_beat("Bắt đầu câu chuyện", actors=[pov])],
            }
        ],
        "ends_on": {"kind": "lửng", "text": "Chưa rõ kết cục."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _make_summary_payload(
    location: str,
    present_entries: list[dict[str, Any]],
    events: list[dict[str, Any]],
    traces: list[dict[str, str]] | None = None,
    summary_text: str = "Chương ghi lại buổi gặp gỡ ngắn gọn và rõ ràng giữa các nhân vật tại sân đình trong buổi sáng hôm ấy.",
) -> dict[str, Any]:
    long_sum = (summary_text + " ") * 4
    payload: dict[str, Any] = {
        "scenes": [
            {
                "scene_index": 1,
                "location": location,
                "time_of_day": "morning",
                "time_expr": {
                    "text": "sáng hôm sau",
                    "anchor": "previous_chapter",
                    "offset_days": 1,
                    "certainty": "exact",
                },
                "present": present_entries,
                "summary": "Buổi gặp ở " + location,
            }
        ],
        "events": events,
        "chapter_summary": long_sum[:450].strip(),
        "one_line": "Gặp nhau tại " + location,
        "new_names": [],
        "ends_at": {"location": location, "hanging": "Câu chuyện còn dở."},
    }
    if traces is not None:
        payload["character_traces"] = traces
    return payload


# ---------------------------------------------------------------------------
# 1. Nâng cấp DB 042 -> 043 & dữ liệu cũ không làm sập mã
# ---------------------------------------------------------------------------


def test_01_migration_042_to_043_schema_and_legacy_data_safe(tmp_path: Path) -> None:
    """Nâng cấp v42 -> v43 tạo đúng bảng/cột/CHECK và giữ nguyên dữ liệu cũ."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    migs_v42 = tmp_path / "migs_v42"
    migs_v42.mkdir()
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 42:
            shutil.copy2(mig, migs_v42 / mig.name)

    db_path = tmp_path / "legacy_v42.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript((storage_dir / "schema.sql").read_text(encoding="utf-8"))
    raw.execute("PRAGMA foreign_keys = ON;")
    ver = apply_migrations(raw, migs_v42)
    assert ver == 42

    # Tạo dữ liệu v42 mẫu (character, chapter, version, state_row, proposal, ledger_change)
    raw.execute("INSERT INTO book (id, title, created_at, updated_at) VALUES (1, 'Truyện cũ', '2026-11-28T00:00:00Z', '2026-11-28T00:00:00Z')")
    raw.execute(
        "INSERT INTO character (id, book_id, name, tier, core_json) VALUES (10, 1, 'Lan', 'main', '{\"identity\": \"Thợ gốm\"}')"
    )
    raw.execute(
        "INSERT INTO chapter (id, book_id, number, title) VALUES (1, 1, 1, 'Mở đầu')"
    )
    raw.execute(
        "INSERT INTO chapter_version (id, chapter_id, content, sha256, source, created_at) "
        "VALUES (1, 1, 'Lan ngồi bên bàn xoay.', 'abc', 'manual', '2026-11-28T00:00:00Z')"
    )
    raw.execute(
        "UPDATE chapter SET current_chapter_version_id = 1, summarized_chapter_version_id = 1 WHERE id = 1"
    )
    raw.execute(
        "INSERT INTO state_row (id, book_id, subject_character_id, attr_key, value, created_at) "
        "VALUES (5, 1, 10, 'mood', 'Bình thản', '2026-11-28T00:00:00Z')"
    )
    raw.execute(
        "INSERT INTO proposal (id, book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
        "VALUES (2, 1, 1, 'core_change', 10, '{\"field\":\"identity\",\"from\":\"A\",\"to\":\"B\",\"change_reason\":\"R\",\"evidence_story_event_ids\":[]}', 'pending', '2026-11-28T00:00:00Z')"
    )
    raw.execute(
        "INSERT INTO ledger_change (id, chapter_version_id, target_table, target_id, action, origin, created_at) "
        "VALUES (3, 1, 'state_row', 5, 'insert', 'ledger', '2026-11-28T00:00:00Z')"
    )
    raw.commit()
    raw.close()

    # Nâng cấp bằng open_database lên v43
    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        trace_cols = [r[1] for r in conn.execute("PRAGMA table_info(character_scene_trace)").fetchall()]
        assert trace_cols == [
            "id",
            "book_id",
            "character_id",
            "chapter_id",
            "chapter_version_id",
            "content",
            "created_at",
        ]

        sr_cols = [r[1] for r in conn.execute("PRAGMA table_info(state_row)").fetchall()]
        assert "quote" in sr_cols
        old_sr = conn.execute("SELECT value, quote FROM state_row WHERE id = 5").fetchone()
        assert old_sr["value"] == "Bình thản"
        assert old_sr["quote"] == ""

        char_cols = [r[1] for r in conn.execute("PRAGMA table_info(character)").fetchall()]
        assert "promoted_from_extra_at" in char_cols
        old_char = get_character(conn, 10)
        assert old_char is not None
        assert conn.execute("SELECT promoted_from_extra_at FROM character WHERE id = 10").fetchone()[0] is None

        # Dữ liệu proposal cũ & mới hợp lệ
        old_prop = list_proposals(conn, 1)
        assert len(old_prop) == 1
        assert old_prop[0]["kind"] == "core_change"

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, created_at) "
                "VALUES (1, 1, 'bad_kind', 10, '2026-11-29T00:00:00Z')"
            )
        conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, created_at) "
            "VALUES (1, 1, 'bond_new', 10, '{}', '2026-11-29T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, created_at) "
            "VALUES (1, 1, 'core_draft', 10, '{}', '2026-11-29T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, origin, created_at) "
            "VALUES (1, 'character_pair', 99, 'insert', 'proposal', '2026-11-29T00:00:00Z')"
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Nguyên văn bốn file lời dặn (summarize v4, update_state v3, consolidate v2)
# ---------------------------------------------------------------------------


def test_02_prompts_match_design_verbatim() -> None:
    """Bốn lời dặn vừa nâng bản trùng nguyên văn với 08_LOI_DAN_CAC_VAI.md §6–§8."""
    sum_body, sum_ver = load_prompt_file("summarize.md")
    assert sum_ver == 6

    us_body, us_ver = load_prompt_file("update_state.md")
    assert us_ver == 5

    cons_body, cons_ver = load_prompt_file("consolidate.md")
    assert cons_ver == 2

    arc_body, arc_ver = load_prompt_file("consolidate_arc.md")
    assert arc_ver == 2

    assert sum_body == _extract_design_fence("## 6. `summarize`")
    assert us_body == _extract_design_fence("## 7. `update_state`")
    assert cons_body == _extract_design_fence("## 8. `consolidate`", fence_index=0)
    assert arc_body == _extract_design_fence("## 8. `consolidate`", fence_index=1)


# ---------------------------------------------------------------------------
# 3. Dấu vết hành xử: summarize -> character_scene_trace -> brief(l) / outline / không draft
# ---------------------------------------------------------------------------


def test_03_character_scene_traces_summarize_brief_outline_and_never_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lưu dấu vết v4, lọc người vắng, đường l Cách A + trace_limit động, outline có dấu vết, draft tuyệt đối không."""
    conn = open_database(tmp_path / "traces.db")
    try:
        book_id = create_book(conn, "Truyện dấu vết")["id"]
        lan = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {
                    "identity": "Thợ gốm làng Bát",
                    "knowledge_voice": "Giọng rành rọt",
                    "inner_nature": "Kín đáo nhưng bướng bỉnh",
                    "appearance": "Áo nâu bạc màu",
                    "backstory": "Học nghề từ ông nội",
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
                    "identity": "Người đưa thư",
                    "appearance": "Mũ vải sờn",
                },
            },
        )
        te = create_character(
            conn,
            book_id,
            {
                "name": "Bà Tám",
                "tier": "extra",
                "core_json": {"snapshot": "Bán nước đầu ngõ"},
            },
        )
        lan_id, minh_id, te_id = lan["id"], minh["id"], te["id"]
        update_setting_profile(conn, book_id, {"pov_character_id": lan_id})
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act = create_plot_unit(
            conn,
            book_id,
            {
                "level": "act",
                "parent_id": arc["id"],
                "title": "Hồi 1",
                "cast_json": {"focus": [minh_id], "may_appear": [], "absent": []},
            },
        )

        # Kiểm tra không ghi cho người không có mặt + Cách A khi chỉ ghé qua không có dấu vết
        # Ch.1: Lan & Minh có mặt, Lan có dấu vết; AI trả thêm dấu vết cho Bà Tám (không có mặt -> bị bỏ)
        ch_specs = [
            ("Chương 1", "Lan gõ bàn tính ba nhịp rồi quay đi.", True, "Dấu vết Ch1 của Lan: gõ bàn tính ba nhịp, áo nâu xắn tay.", "Có mặt Ch1"),
            ("Chương 2", "Lan nhấp ngụm trà nguội, mắt nhìn ra sân.", True, "Dấu vết Ch2 của Lan: uống trà nguội, đứng nép cột hiên.", "Có mặt Ch2"),
            ("Chương 3", "Lan gấp tờ giấy làm tư, giọng hạ thấp hẳn.", True, "Dấu vết Ch3 của Lan: gấp giấy làm tư, nói giọng trầm.", "Có mặt Ch3"),
            ("Chương 4", "Lan chỉ ghé qua gật đầu chào rồi đi thẳng.", False, None, "Ghé qua không dấu vết Ch4"),
            ("Chương 5", "Lan đi ngang đầu ngõ, không dừng lại.", False, None, "Ghé qua không dấu vết Ch5"),
        ]
        versions: list[dict[str, Any]] = []
        chapters: list[dict[str, Any]] = []
        for idx, (title, ch_text, has_trace, trace_txt, _note) in enumerate(ch_specs, start=1):
            ch = create_chapter(conn, book_id, title)
            set_chapter_plot_unit(conn, ch["id"], act["id"])
            ver = save_chapter_content(conn, ch["id"], ch_text)
            chapters.append(ch)
            versions.append(ver)
            present_list = [{"character": f"C-{lan_id}", "mode": "active"}]
            if idx == 1:
                present_list.append({"character": f"C-{minh_id}", "mode": "active"})
            traces_payload: list[dict[str, str]] = []
            if has_trace and trace_txt:
                traces_payload.append({"character": f"C-{lan_id}", "text": trace_txt})
            if idx == 1:
                traces_payload.append({"character": f"C-{te_id}", "text": "Bà Tám không có mặt vẫn gửi (phải bỏ)"})

            summary_obj = _make_summary_payload(
                "Sân gạch",
                present_list,
                [
                    {
                        "scene_index": 1,
                        "content": f"Sự kiện {idx}",
                        "participants": [f"C-{lan_id}"],
                        "hidden_witnesses": [],
                        "kind": "action",
                        "quote": ch_text,
                    }
                ],
                traces=traces_payload,
            )
            errs = check_summary(summary_obj, ch_text, [f"C-{lan_id}", f"C-{minh_id}", f"C-{te_id}"])
            if idx == 1:
                assert any(e["code"] == "S3" and f"C-{te_id}" in e["message"] for e in errs)
            else:
                assert [e for e in errs if e["code"] != "S4"] == []
            apply_summary(conn, ch["id"], ver["id"], summary_obj)

        # Người không có mặt (Bà Tám ở Ch1) không được lưu vào bảng
        all_traces = list_character_scene_traces(conn, book_id)
        assert len(all_traces) == 3
        assert all(tr["character_id"] == lan_id for tr in all_traces)
        assert list_character_scene_traces(conn, book_id, character_id=te_id) == []

        # Chạy lại phiên bản mới cho Chương 1 -> thay thế, phiên bản cũ không còn trong valid_only
        ver1_new = save_chapter_content(conn, chapters[0]["id"], "Lan gõ bàn tính nhẹ hơn lần trước.")
        apply_summary(
            conn,
            chapters[0]["id"],
            ver1_new["id"],
            _make_summary_payload(
                "Sân gạch",
                [{"character": f"C-{lan_id}", "mode": "active"}, {"character": f"C-{minh_id}", "mode": "active"}],
                [
                    {
                        "scene_index": 1,
                        "content": "Lan gõ bàn tính mới",
                        "participants": [f"C-{lan_id}"],
                        "hidden_witnesses": [],
                        "kind": "action",
                        "quote": "Lan gõ bàn tính nhẹ hơn lần trước.",
                    }
                ],
                traces=[
                    {"character": f"C-{lan_id}", "text": "Dấu vết Ch1 bản mới của Lan: gõ nhẹ hơn."},
                    {"character": f"C-{minh_id}", "text": "Dấu vết Ch1 của Minh: dựng xe sát tường."},
                ],
            ),
        )
        valid_ch1_traces = list_character_scene_traces(conn, book_id, chapter_id=chapters[0]["id"], valid_only=True)
        assert len(valid_ch1_traces) == 2
        assert {tr["chapter_version_id"] for tr in valid_ch1_traces} == {ver1_new["id"]}

        # Chương 6 sắp viết: kiểm Cách A (vẫn lấy Ch3, Ch2, Ch1 mặc dù Ch4, Ch5 Lan chỉ ghé qua không có dấu vết)
        ch6 = create_chapter(conn, book_id, "Chương 6")
        set_chapter_plot_unit(conn, ch6["id"], act["id"])
        outline_6 = _make_outline([f"C-{lan_id}", f"C-{minh_id}", f"C-{te_id}"], f"C-{lan_id}", gap_days=1)
        preset = get_effective_preset(conn, book_id)
        # Đặt total_chars cực nhỏ để chắc đường l KHÔNG bị cắt
        small_preset = {
            **preset,
            "candidate_caps": {**preset["candidate_caps"], "total_chars": 80},
        }

        cand = gather_candidates(conn, ch6["id"], outline_6, small_preset)
        lines_l = cand["lines_by_path"]["l"]
        assert len(lines_l) == 4  # 3 của Lan + 1 của Minh; Bà Tám chưa có dấu vết -> không có dòng
        assert any("Ch.3 (cách đây 3 chương): Dấu vết Ch3 của Lan" in line for line in lines_l)
        assert any("Ch.2 (cách đây 4 chương): Dấu vết Ch2 của Lan" in line for line in lines_l)
        assert any("Ch.1 (cách đây 5 chương): Dấu vết Ch1 bản mới của Lan" in line for line in lines_l)
        assert any("Ch.1 (cách đây 5 chương): Dấu vết Ch1 của Minh" in line for line in lines_l)
        assert "### Dấu vết hành xử\n" + "\n".join(lines_l) in cand["text"]

        # Đổi scene_trace_limit trong character_card.toml thử -> số dấu vết đổi theo
        test_toml = tmp_path / "card_limit_1.toml"
        orig_toml = (_REPO_ROOT / "app" / "world" / "character_card.toml").read_text(encoding="utf-8")
        test_toml.write_text(orig_toml.replace("scene_trace_limit = 3", "scene_trace_limit = 1"), encoding="utf-8")
        monkeypatch.setattr("app.world.character_card._DEFAULT_SCHEMA_PATH", test_toml)
        _clear_character_card_schema_cache()
        try:
            recent_one = list_recent_character_scene_traces(conn, book_id, [lan_id], before_chapter_number=6)
            assert len(recent_one[lan_id]) == 1
            assert recent_one[lan_id][0]["chapter_number"] == 3
            cand_one = gather_candidates(conn, ch6["id"], outline_6, preset)
            lan_lines_one = [line for line in cand_one["lines_by_path"]["l"] if f"C-{lan_id} " in line]
            assert len(lan_lines_one) == 1
        finally:
            _clear_character_card_schema_cache()

        # Gói outline có Dấu vết hành xử gần đây cho nhân vật chính (Lan) và support trong focus (Minh)
        pack_outline = build_context_pack(conn, ch6["id"], role="outline")
        outline_text = pack_outline["text"]
        assert "Dấu vết hành xử gần đây:" in outline_text
        assert "cách đây 3 chương): Dấu vết Ch3 của Lan" in outline_text
        assert "cách đây 5 chương): Dấu vết Ch1 của Minh" in outline_text
        assert "Bà Tám không có mặt" not in outline_text

        # Vai viết (draft, render_brief_text, build_fallback_brief) KHÔNG BAO GIỜ nhận dấu vết
        fb_brief = build_fallback_brief(conn, ch6["id"], outline_6)
        fb_text = render_brief_text(fb_brief, conn, ch6["id"], outline_6)
        assert "Dấu vết Ch" not in fb_text
        assert "Dấu vết Ch" not in json.dumps(fb_brief, ensure_ascii=False)

        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, brief_text, approved_at, created_at) "
            "VALUES (?, ?, ?, ?, '2026-11-29T00:00:00Z', '2026-11-29T00:00:00Z')",
            (ch6["id"], json.dumps(outline_6, ensure_ascii=False), json.dumps(fb_brief, ensure_ascii=False), fb_text),
        )
        conn.commit()
        draft_prompt = build_draft_prompt(conn, ch6["id"], outline_6, preset)
        assert "Dấu vết Ch" not in draft_prompt
        assert "Dấu vết hành xử" not in draft_prompt

        # Đưa nháp lỗi S1/S3 của character_traces -> bắt đúng
        bad_traces = _make_summary_payload(
            "Sân gạch",
            [{"character": f"C-{lan_id}", "mode": "active"}],
            [],
            traces=[{"character": f"C-{te_id}", "text": "Người vắng"}],
        )
        errs_s3 = check_summary(bad_traces, "Không có gì", [f"C-{lan_id}", f"C-{te_id}"])
        assert any(e["code"] == "S3" for e in errs_s3)
    finally:
        _clear_character_card_schema_cache()
        conn.close()


# ---------------------------------------------------------------------------
# 4. update_state bản 3: Hồ sơ 5 mảng, Thẻ đôi, world_knowhow, bond_new, core_change
# ---------------------------------------------------------------------------


def test_04_update_state_v3_knowhow_bond_new_and_core_proposals(tmp_path: Path) -> None:
    """Đầu vào v3, world_knowhow + U2 + đường a không trần, bond_new + mức 3 + giao dịch + chống trùng, core_change + U4."""
    conn = open_database(tmp_path / "us_v3.db")
    try:
        book_id = create_book(conn, "Truyện update_state v3")["id"]
        lan = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {
                    "identity": "Thư ký công xưởng",
                    "knowledge_voice": "Ăn nói khúc chiết",
                    "inner_nature": "Chu toàn",
                    "appearance": "Tóc búi gọn sau gáy",
                    "backstory": "Từng học trường huyện",
                },
            },
        )
        minh = create_character(
            conn,
            book_id,
            {
                "name": "Minh",
                "tier": "main",
                "core_json": {
                    "identity": "Thợ máy trẻ",
                    "appearance": "Tay lấm dầu mỡ",
                },
            },
        )
        hoa = create_character(
            conn,
            book_id,
            {
                "name": "Hoa",
                "tier": "support",
                "core_json": {"identity": "Thủ kho"},
            },
        )
        lan_id, minh_id, hoa_id = lan["id"], minh["id"], hoa["id"]
        update_setting_profile(conn, book_id, {"pov_character_id": lan_id})

        # Lan - Minh đã có thẻ đôi từ đầu; Lan - Hoa và Minh - Hoa chưa có thẻ đôi
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": lan_id,
                "second_character_id": minh_id,
                "shared_history": "Cùng làm ở phân xưởng hai năm.",
                "first_to_second": {"bond_role": "Đồng nghiệp cũ", "note": "Khá tin cậy"},
                "second_to_first": {"bond_role": "Người dưới quyền", "note": "Còn e dè"},
            },
        )

        # Tạo 3 hàng trạng thái thường của Lan trước để thử giới hạn đường a (state_rows_per_person=2)
        for i in range(3):
            create_state_row(
                conn,
                book_id,
                {"subject_character_id": lan_id, "attr_key": "possession", "value": f"Chìa khóa số {i}"},
            )

        ch1 = create_chapter(conn, book_id, "Buổi sửa máy")
        ch1_text = (
            "Lan thừa nhận mình hoàn toàn không biết bơi dù lớn lên bên sông.\n"
            "Lan cũng tỏ ra biết cách tra dầu cho động cơ cũ rất thuần thục.\n"
            "Lan và Minh nhìn nhau một thoáng trước tủ hồ sơ.\n"
            "Lan và Hoa lần đầu bắt tay trao chìa khóa kho bên hành lang.\n"
            "Vết sẹo dài trên cổ tay Lan hằn rõ dưới ánh đèn xưởng."
        )
        ver1 = save_chapter_content(conn, ch1["id"], ch1_text)
        apply_summary(
            conn,
            ch1["id"],
            ver1["id"],
            _make_summary_payload(
                "Phân xưởng",
                [
                    {"character": f"C-{lan_id}", "mode": "active"},
                    {"character": f"C-{minh_id}", "mode": "active"},
                    {"character": f"C-{hoa_id}", "mode": "active"},
                ],
                [
                    {
                        "scene_index": 1,
                        "content": "Lan và Hoa lần đầu bắt tay trao chìa khóa kho.",
                        "participants": [f"C-{lan_id}", f"C-{hoa_id}"],
                        "hidden_witnesses": [],
                        "kind": "change",
                        "quote": "Lan và Hoa lần đầu bắt tay trao chìa khóa kho bên hành lang.",
                    },
                    {
                        "scene_index": 1,
                        "content": "Lan có vết sẹo dài ở cổ tay.",
                        "participants": [f"C-{lan_id}", f"C-{minh_id}"],
                        "hidden_witnesses": [],
                        "kind": "detail",
                        "quote": "Vết sẹo dài trên cổ tay Lan hằn rõ dưới ánh đèn xưởng.",
                    },
                ],
            ),
        )
        update_chapter_story_days(conn, ch1["id"], 2, 2)

        preset = get_effective_preset(conn, book_id)
        us_prompt = build_update_state_prompt(conn, ch1["id"], preset)

        # Kiểm đầu vào update_state bản 3
        assert "## Hồ sơ nhân vật có mặt\n" in us_prompt
        assert "Ngoại hình (appearance): Tóc búi gọn sau gáy" in us_prompt
        assert "Chuyện cũ (backstory): Từng học trường huyện" in us_prompt
        assert "Cùng làm ở phân xưởng hai năm." in us_prompt
        assert f"C-{lan_id} Lan — C-{hoa_id} Hoa: chưa có thẻ đôi" in us_prompt
        assert "temperature" not in us_prompt

        # Áp đầu ra AI gồm world_knowhow (2 hàng + 1 ca trích sai U2), relation_changes (chép bond_role),
        # bond_proposals (1 mới Lan-Hoa + 1 cặp đã có Lan-Minh phải bị bỏ), core_change (appearance + backstory U4)
        us_reply = {
            "review": "Lan lộ hai hiểu biết đời thường; Lan và Hoa mới gặp; Minh đổi thái độ.",
            "state_changes": [
                {
                    "subject": f"C-{lan_id}",
                    "attr_key": "world_knowhow",
                    "op": "add",
                    "row_id": None,
                    "new_value": "Không biết bơi dù lớn lên bên sông",
                    "event_ref": 0,
                    "quote": "Lan thừa nhận mình hoàn toàn không biết bơi dù lớn lên bên sông.",
                },
                {
                    "subject": f"C-{lan_id}",
                    "attr_key": "world_knowhow",
                    "op": "add",
                    "row_id": None,
                    "new_value": "Biết tra dầu động cơ cũ",
                    "event_ref": 0,
                    "quote": "Lan cũng tỏ ra biết cách tra dầu cho động cơ cũ rất thuần thục.",
                },
                {
                    "subject": f"C-{lan_id}",
                    "attr_key": "world_knowhow",
                    "op": "add",
                    "row_id": None,
                    "new_value": "Biết nấu ăn (câu trích bịa)",
                    "event_ref": 0,
                    "quote": "Câu trích hoàn toàn không tồn tại trong chương.",
                },
            ],
            "relation_changes": [
                {
                    "from": f"C-{lan_id}",
                    "to": f"C-{minh_id}",
                    "note": "Bớt e dè sau khi cùng sửa máy",
                    "event_ref": 1,
                    "quote": "Lan và Minh nhìn nhau một thoáng trước tủ hồ sơ.",
                }
            ],
            "bond_proposals": [
                {
                    "a": f"C-{hoa_id}",
                    "b": f"C-{lan_id}",
                    "shared_history": "Gặp nhau lần đầu bên hành lang xưởng.",
                    "a_to_b": {"bond_role": "Thủ kho giữ chìa", "note": "Thân thiện nhưng còn dè chừng."},
                    "b_to_a": {"bond_role": "Đồng nghiệp mới", "note": "Cần mượn chìa kho từ Hoa."},
                    "event_ref": 0,
                    "quote": "Lan và Hoa lần đầu bắt tay trao chìa khóa kho bên hành lang.",
                },
                {
                    "a": f"C-{lan_id}",
                    "b": f"C-{minh_id}",
                    "shared_history": "Cặp này đã có thẻ đôi từ trước.",
                    "a_to_b": {"bond_role": "Đồng nghiệp", "note": "Đã quen"},
                    "b_to_a": {"bond_role": "Đồng nghiệp", "note": "Đã quen"},
                    "event_ref": 1,
                    "quote": "Lan và Minh nhìn nhau một thoáng trước tủ hồ sơ.",
                },
            ],
            "goal_changes": [],
            "knowledge": [],
            "thread_updates": [],
            "debt_updates": [],
            "new_debts": [],
            "address_used": [],
            "core_change_proposals": [
                {
                    "character": f"C-{lan_id}",
                    "field": "appearance",
                    "from": "Tóc búi gọn sau gáy",
                    "to": "Tóc búi gọn sau gáy, cổ tay có vết sẹo dài",
                    "reason": "Sẹo mới thấy rõ",
                    "event_refs": [1],
                },
                {
                    "character": f"C-{lan_id}",
                    "field": "backstory",
                    "from": "Từng học trường huyện",
                    "to": "Bịa thêm chuyện cũ",
                    "reason": "Không hợp lệ",
                    "event_refs": [0],
                },
            ],
        }
        u_errors = check_update_state(
            us_reply,
            ch1_text,
            {
                "characters": {f"C-{lan_id}": "main", f"C-{minh_id}": "main", f"C-{hoa_id}": "support"},
                "present_characters": {f"C-{lan_id}", f"C-{minh_id}", f"C-{hoa_id}"},
                "state_rows": {},
                "active_goals": {},
            },
        )
        assert [e["code"] for e in u_errors] == ["U2"]

        # Đánh dấu hàng relation ban đầu là source='ai' để kiểm luồng AI mở hàng mới chép bond_role (từ GĐ5 5.10 A5 bảo vệ hàng source='manual')
        conn.execute("UPDATE relation SET source = 'ai' WHERE from_character_id = ? AND to_character_id = ?", (lan_id, minh_id))
        conn.commit()
        apply_res = apply_update_state(conn, ch1["id"], ver1["id"], us_reply)
        assert any(d["code"] == "U2" for d in apply_res["dropped"])
        assert any(d["code"] == "U3" and "đã có thẻ đôi" in d["message"] for d in apply_res["dropped"])

        # Kiểm world_knowhow lưu đủ 2 hàng kèm quote và không đụng character_knowledge
        knowhow_rows = [
            sr
            for sr in list_state_rows(conn, book_id, subject_character_id=lan_id, open_only=True)
            if sr["attr_key"] == "world_knowhow"
        ]
        assert len(knowhow_rows) == 2
        assert knowhow_rows[0]["quote"] == "Lan thừa nhận mình hoàn toàn không biết bơi dù lớn lên bên sông."
        assert knowhow_rows[1]["quote"] == "Lan cũng tỏ ra biết cách tra dầu cho động cơ cũ rất thuần thục."
        assert conn.execute("SELECT COUNT(*) FROM character_knowledge").fetchone()[0] == 0

        # Kiểm đường a ở chương 2 với state_rows_per_person=2: hàng thường cắt 2, world_knowhow KHÔNG bị cắt
        ch2 = create_chapter(conn, book_id, "Ngày sau")
        update_preset(conn, book_id, {"candidate_caps": {"state_rows_per_person": 2}})
        cand_ch2 = gather_candidates(
            conn,
            ch2["id"],
            _make_outline([f"C-{lan_id}"], f"C-{lan_id}", gap_days=1),
            get_effective_preset(conn, book_id),
        )
        lan_states_a = [
            s for s in cand_ch2["items_by_id"].values() if "attr_key" in s and s["character_id"] == lan_id
        ]
        assert sum(1 for s in lan_states_a if s["attr_key"] != "world_knowhow") == 2
        assert sum(1 for s in lan_states_a if s["attr_key"] == "world_knowhow") == 2

        # Kiểm relation_changes chép bond_role cũ ('Đồng nghiệp cũ')
        rel_lan_minh = [
            r
            for r in list_relations(conn, book_id, from_character_id=lan_id, to_character_id=minh_id, open_only=True)
            if r["from_character_id"] == lan_id and r["to_character_id"] == minh_id
        ]
        assert len(rel_lan_minh) == 1
        assert rel_lan_minh[0]["bond_role"] == "Đồng nghiệp cũ"
        assert rel_lan_minh[0]["note"] == "Bớt e dè sau khi cùng sửa máy"

        # Kiểm phát hiện U4 cho backstory và đề xuất core_change 'appearance'
        findings_ch1 = list_findings(conn, ch1["id"])
        assert any(f["rule_id"] == "U4" and f["source"] == "state" for f in findings_ch1)

        # Kiểm bond_new đã tạo 1 proposal cho (lan_id, hoa_id), cặp đã có KHÔNG tạo; chưa tạo character_pair
        assert len(list_character_pairs(conn, book_id)) == 1
        props = list_proposals(conn, ch1["id"])
        bond_props = [p for p in props if p["kind"] == "bond_new"]
        core_props = [p for p in props if p["kind"] == "core_change"]
        assert len(bond_props) == 1
        assert len(core_props) == 1
        assert core_props[0]["payload_json"]["field"] == "appearance"
        bp = bond_props[0]
        assert bp["payload_json"]["first_character_id"] == min(lan_id, hoa_id)
        assert bp["payload_json"]["second_character_id"] == max(lan_id, hoa_id)
        assert "story_event_id" in bp["payload_json"]

        ev0_id = bp["payload_json"]["story_event_id"]
        assert conn.execute("SELECT importance FROM story_event WHERE id = ?", (ev0_id,)).fetchone()[0] == 2

        # Bấm Nhận bond_new -> tạo character_pair (ai_suggested) + 2 relation (ai_suggested) + ledger_change + nâng mức 3
        accepted_bp = accept_proposal(
            conn,
            bp["id"],
            {
                "shared_history": "Gặp nhau lần đầu bên hành lang xưởng (đã chỉnh).",
                "first_to_second": {"bond_role": "Đồng nghiệp mới", "note": "Cần mượn chìa."},
                "second_to_first": {"bond_role": "Thủ kho giữ chìa", "note": "Thân thiện."},
            },
        )
        assert accepted_bp["status"] == "accepted"
        assert conn.execute("SELECT importance FROM story_event WHERE id = ?", (ev0_id,)).fetchone()[0] == 3

        pairs_now = list_character_pairs(conn, book_id)
        assert len(pairs_now) == 2
        new_pair = next(p for p in pairs_now if p["first_character_id"] == min(lan_id, hoa_id) and p["second_character_id"] == max(lan_id, hoa_id))
        assert new_pair["source"] == "ai_suggested"
        assert new_pair["shared_history"] == "Gặp nhau lần đầu bên hành lang xưởng (đã chỉnh)."
        assert new_pair["first_to_second"]["note"] == "Cần mượn chìa."
        assert new_pair["second_to_first"]["note"] == "Thân thiện."
        rels_lh = conn.execute(
            "SELECT source FROM relation WHERE ((from_character_id = ? AND to_character_id = ?) "
            "OR (from_character_id = ? AND to_character_id = ?)) AND to_chapter_number IS NULL",
            (lan_id, hoa_id, hoa_id, lan_id),
        ).fetchall()
        assert [r[0] for r in rels_lh] == ["ai_suggested", "ai_suggested"]

        lcs = list_ledger_changes(conn, chapter_version_id=ver1["id"])
        assert any(lc["target_table"] == "character_pair" and lc["origin"] == "proposal" and lc["action"] == "insert" for lc in lcs)

        # Ca đã có thẻ đôi trước khi bấm nhận bond_new thứ hai (thêm tay trước -> từ chối, không sinh trùng)
        create_character_pair(
            conn,
            book_id,
            {"first_character_id": minh_id, "second_character_id": hoa_id, "shared_history": "Tác giả tạo tay"},
        )
        dup_cur = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'bond_new', ?, ?, 'pending', '2026-11-29T00:00:00Z')",
            (
                book_id,
                ver1["id"],
                min(minh_id, hoa_id),
                json.dumps(
                    {
                        "first_character_id": min(minh_id, hoa_id),
                        "second_character_id": max(minh_id, hoa_id),
                        "shared_history": "Đề xuất trùng",
                        "first_to_second": {"bond_role": "A", "note": "B"},
                        "second_to_first": {"bond_role": "C", "note": "D"},
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        dup_prop_id = int(dup_cur.lastrowid)
        conn.commit()
        with pytest.raises(ValueError, match="Cặp nhân vật này đã có thẻ đôi."):
            accept_proposal(conn, dup_prop_id, {})
        assert conn.execute("SELECT status FROM proposal WHERE id = ?", (dup_prop_id,)).fetchone()[0] == "pending"
    finally:
        conn.close()


def test_05_bond_new_accept_is_atomic_on_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Nhận bond_new phải trọn một giao dịch: nếu lỗi giữa chừng thì không tạo character_pair hay relation dở."""
    conn = open_database(tmp_path / "atomic_bond.db")
    try:
        book_id = create_book(conn, "Thử giao dịch")["id"]
        a = create_character(conn, book_id, {"name": "An", "tier": "main"})
        b = create_character(conn, book_id, {"name": "Bình", "tier": "support"})
        ch1 = create_chapter(conn, book_id, "Ch1")
        ver1 = save_chapter_content(conn, ch1["id"], "An gặp Bình.")
        p_cur = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'bond_new', ?, ?, 'pending', '2026-11-29T00:00:00Z')",
            (
                book_id,
                ver1["id"],
                a["id"],
                json.dumps(
                    {
                        "first_character_id": min(a["id"], b["id"]),
                        "second_character_id": max(a["id"], b["id"]),
                        "shared_history": "Gặp ở sân",
                        "first_to_second": {"bond_role": "Bạn", "note": "Quý"},
                        "second_to_first": {"bond_role": "Bạn", "note": "Mến"},
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        prop_id = int(p_cur.lastrowid)
        conn.commit()

        from app.world import character_pair as cp_mod

        orig_sync = cp_mod._sync_direction_relation_in_tx
        calls = {"n": 0}

        def _boom_on_second(*args: Any, **kwargs: Any) -> Any:
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("Lỗi giả lập ở chiều thứ hai")
            return orig_sync(*args, **kwargs)

        monkeypatch.setattr(cp_mod, "_sync_direction_relation_in_tx", _boom_on_second)
        with pytest.raises(RuntimeError, match="chiều thứ hai"):
            accept_proposal(conn, prop_id, {})

        assert list_character_pairs(conn, book_id) == []
        assert list_relations(conn, book_id) == []
        assert conn.execute("SELECT status FROM proposal WHERE id = ?", (prop_id,)).fetchone()[0] == "pending"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. consolidate bản 2: now_text 800, promoted_from_extra_at, khối nâng hạng, core_draft, gộp arc v2
# ---------------------------------------------------------------------------


def test_06_consolidate_v2_now_800_promoted_block_and_core_draft(tmp_path: Path) -> None:
    """consolidate v2: trần now_text 800, promoted_from_extra_at, khối Người vừa được nâng hạng, core_drafts và gộp arc v2."""
    long_now_750 = "Đoạn tường thuật tâm thế khá dài. " * 22
    assert 600 < len(long_now_750) <= 800
    too_long_now_900 = "X" * 900

    transport, recorded = _make_queued_transport(
        [
            # Lần 1: Gộp hồi 1
            {
                "act_summary": "Hồi 1 khép lại với việc An tới xóm gốm và gặp Tâm.",
                "character_now": [
                    {"character": "C-1", "text": long_now_750},
                    {"character": "C-2", "text": too_long_now_900},
                ],
                "ledger_mismatch": [],
                "arc_so_far": "Hành trình mới bắt đầu tại xóm gốm.",
                "core_drafts": [
                    {
                        "character": "C-3",  # được nâng hạng -> nhận
                        "fields": {
                            "identity": "Thợ nung gốm kỳ cựu",
                            "knowledge_voice": "Nói chậm, dùng nhiều từ nghề gốm",
                            "appearance": "",  # để trống -> khi nhận giữ chữ đang có trên hồ sơ
                        },
                    },
                    {
                        "character": "C-2",  # không thuộc khối nâng hạng -> bị bỏ
                        "fields": {"identity": "Bịa cho người không nâng hạng"},
                    },
                ],
            },
            # Lần 2: Gộp lại hồi 1
            {
                "act_summary": "Hồi 1 (bản gộp lại) khép lại rõ ràng.",
                "character_now": [{"character": "C-1", "text": "Ngắn gọn hơn."}],
                "ledger_mismatch": [],
                "arc_so_far": "Hành trình mới bắt đầu.",
                "core_drafts": [
                    {
                        "character": "C-3",
                        "fields": {"identity": "Thợ nung gốm bản 2 (với Tâm là C-3 đã accepted -> không tạo lại)"},
                    },
                    {
                        "character": "C-4",
                        "fields": {"identity": "Người bán trà (được soạn mới lần 2)"},
                    },
                ],
            },
            # Lần 3: Gộp hồi 2 (để đủ điều kiện gộp arc)
            {
                "act_summary": "Hồi 2 khép lại với việc An rời xóm gốm.",
                "character_now": [{"character": "C-1", "text": "An đã rời xóm."}],
                "ledger_mismatch": [],
                "arc_so_far": "Hành trình rời xóm ra bến sông.",
            },
            # Lần 4: Gộp arc v2
            {
                "arc_summary": "Arc 1 kết thúc ở bến sông.",
                "book_so_far": "Toàn truyện khởi đầu từ xóm gốm.",
            },
        ]
    )

    conn = open_database(tmp_path / "cons_v2.db")
    try:
        book_id = create_book(conn, "Truyện gộp hồi v2")["id"]
        c1 = create_character(conn, book_id, {"name": "An", "tier": "main", "core_json": {"identity": "Khách lạ"}})
        c2 = create_character(conn, book_id, {"name": "Bình", "tier": "main", "core_json": {"identity": "Thuyền trưởng"}})
        c3 = create_character(conn, book_id, {"name": "Tâm", "tier": "extra", "core_json": {"snapshot": "Thợ nung ít nói bên lò"}})
        c4 = create_character(conn, book_id, {"name": "Cúc", "tier": "extra", "core_json": {"snapshot": "Bán trà đầu xóm"}})
        assert (c1["id"], c2["id"], c3["id"], c4["id"]) == (1, 2, 3, 4)

        # Thử cấm truyền promoted_from_extra_at từ ngoài
        with pytest.raises(ValueError, match="promoted_from_extra_at"):
            update_character(conn, c3["id"], {"promoted_from_extra_at": "2026-01-01T00:00:00Z"})

        # Nâng c3 và c4 lên support rồi thử hạ c4 về extra -> mất mốc, sau đó nâng lại c4
        def _promo_ts(char_id: int) -> str | None:
            r = conn.execute("SELECT promoted_from_extra_at FROM character WHERE id = ?", (char_id,)).fetchone()
            return str(r[0]) if r and r[0] is not None else None

        update_character(
            conn,
            c3["id"],
            {"tier": "support", "core_json": {"appearance": "Áo dính tro lò nung"}},
        )
        assert _promo_ts(c3["id"]) is not None
        update_character(conn, c4["id"], {"tier": "main"})
        assert _promo_ts(c4["id"]) is not None
        update_character(conn, c4["id"], {"tier": "extra"})
        assert _promo_ts(c4["id"]) is None
        update_character(conn, c4["id"], {"tier": "support"})
        assert _promo_ts(c4["id"]) is not None

        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act1 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi 1"})
        ch1 = create_chapter(conn, book_id, "Cập bến")
        set_chapter_plot_unit(conn, ch1["id"], act1["id"])
        text1 = '— "Lò nung tối nay đỏ lửa rồi." Tâm nói bên hiên.\nAn bước vào sân.'
        ver1 = save_chapter_content(conn, ch1["id"], text1)
        apply_summary(
            conn,
            ch1["id"],
            ver1["id"],
            _make_summary_payload(
                "Xóm gốm",
                [{"character": "C-1", "mode": "active"}, {"character": "C-3", "mode": "active"}],
                [
                    {
                        "scene_index": 1,
                        "content": "Tâm nhóm lửa lò nung.",
                        "participants": ["C-1", "C-3"],
                        "hidden_witnesses": [],
                        "kind": "action",
                        "quote": "Tâm nói bên hiên.",
                    }
                ],
            )
            | {"speakers": [{"dialogue_index": 1, "character": "C-3"}]},
        )
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": c3["id"],
                "attr_key": "world_knowhow",
                "value": "Biết nhìn màu lửa đoán nhiệt lò",
                "quote": "Lò nung tối nay đỏ lửa rồi.",
            },
        )
        create_character_pair(
            conn,
            book_id,
            {"first_character_id": 1, "second_character_id": 2, "shared_history": "Gặp nhau trên thuyền"},
        )
        close_plot_unit(conn, act1["id"])

        preset = get_effective_preset(conn, book_id)
        prompt_act1 = build_consolidate_prompt(conn, act1["id"], preset)
        assert "## Người vừa được nâng hạng" in prompt_act1
        assert "Thợ nung ít nói bên lò" in prompt_act1
        assert "Chữ đang có: Áo dính tro lò nung" in prompt_act1
        assert "Biết nhìn màu lửa đoán nhiệt lò" in prompt_act1
        assert "Lò nung tối nay đỏ lửa rồi." in prompt_act1
        assert "Gặp nhau trên thuyền" in prompt_act1

        res1 = consolidate_plot_unit(conn, act1["id"], config=_TEST_AI_CONFIG, transport=transport)
        # Kiểm character_now lưu được tới 800 ký tự
        now_c1 = next(x for x in res1["character_now"] if x["character_id"] == 1)
        now_c2 = next(x for x in res1["character_now"] if x["character_id"] == 2)
        assert now_c1["text"] == long_now_750.strip()
        assert len(now_c2["text"]) == 800 and now_c2["text"].endswith("…")
        assert get_character(conn, 1)["now_text"] == long_now_750.strip()
        assert len(get_character(conn, 2)["now_text"]) == 800

        # Kiểm proposal core_draft gắn phiên bản chương cuối hồi, bỏ người ngoài khối (C-2)
        props1 = [p for p in list_proposals(conn, ch1["id"]) if p["kind"] == "core_draft"]
        assert len(props1) == 1
        assert props1[0]["character_id"] == c3["id"]
        assert props1[0]["chapter_version_id"] == ver1["id"]
        assert props1[0]["payload_json"]["consolidation_id"] == res1["consolidation_id"]

        # Nhận core_draft cho C-3: giữ chữ đang có trên appearance, ghi core_json + character_core_version + ledger_change
        acc_cd = accept_proposal(
            conn,
            props1[0]["id"],
            {
                "fields": {
                    "identity": "Thợ nung gốm kỳ cựu",
                    "knowledge_voice": "Nói chậm, dùng nhiều từ nghề gốm",
                }
            },
        )
        assert acc_cd["status"] == "accepted"
        c3_after = get_character(conn, c3["id"])
        assert c3_after["core_json"]["identity"] == "Thợ nung gốm kỳ cựu"
        assert c3_after["core_json"]["appearance"] == "Áo dính tro lò nung"
        ccvs_c3 = list_character_core_versions(conn, c3["id"])
        assert any(v["field"] == "identity" and v["value"] == "Thợ nung gốm kỳ cựu" for v in ccvs_c3)

        # Gộp lại cùng hồi: không tạo lại cho C-3 đã accepted, tạo mới cho C-4
        res2 = consolidate_plot_unit(conn, act1["id"], config=_TEST_AI_CONFIG, transport=transport)
        assert res2["consolidation_id"] > res1["consolidation_id"]
        props2 = [p for p in list_proposals(conn, ch1["id"]) if p["kind"] == "core_draft"]
        assert {p["character_id"]: p["status"] for p in props2} == {
            c3["id"]: "accepted",
            c4["id"]: "pending",
        }

        # Đưa consolidation hồi 1 lùi về quá khứ 1 giây so với hồi 2:
        # sang hồi 2 chưa có ai nâng sau lần gộp hồi 1 -> không có khối Người vừa được nâng hạng
        conn.execute(
            "UPDATE consolidation SET created_at = '2020-01-01T00:00:00Z' WHERE id = ?",
            (res2["consolidation_id"],),
        )
        # Đặt promoted_from_extra_at của C-3, C-4 trước mốc 2020 giả lập lần gộp hồi trước
        conn.execute(
            "UPDATE character SET promoted_from_extra_at = '2019-01-01T00:00:00Z' WHERE id IN (?, ?)",
            (c3["id"], c4["id"]),
        )
        conn.commit()
        act2 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi 2"})
        open_plot_unit(conn, act2["id"])
        ch2 = create_chapter(conn, book_id, "Đoạn hai")
        set_chapter_plot_unit(conn, ch2["id"], act2["id"])
        save_chapter_content(conn, ch2["id"], "An rời xóm.")
        close_plot_unit(conn, act2["id"])
        prompt_act2 = build_consolidate_prompt(conn, act2["id"], preset)
        assert "## Người vừa được nâng hạng" not in prompt_act2
        consolidate_plot_unit(conn, act2["id"], config=_TEST_AI_CONFIG, transport=transport)

        # Kiểm Gộp arc bản 2
        close_plot_unit(conn, arc["id"])
        res_arc = consolidate_plot_unit(conn, arc["id"], config=_TEST_AI_CONFIG, transport=transport)
        assert res_arc["level"] == "arc"
        assert res_arc["book_so_far"] == "Toàn truyện khởi đầu từ xóm gốm."
        assert len(recorded) == 4
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 6. Hoàn tác (7.9c & bỏ kết quả gộp) và gộp nhân vật cho các phần mới
# ---------------------------------------------------------------------------


def test_07_undo_reset_preview_and_merge_characters_for_f5(tmp_path: Path) -> None:
    """Hoàn tác dấu vết, world_knowhow, bond_new (pending/accepted), core_draft (chương cuối & giữa hồi), và merge_characters."""
    conn = open_database(tmp_path / "undo_merge_f5.db")
    try:
        book_id = create_book(conn, "Truyện hoàn tác & gộp")["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main", "core_json": {"identity": "A"}})
        hoa = create_character(conn, book_id, {"name": "Hoa", "tier": "support", "core_json": {"identity": "B"}})
        hoa_dup = create_character(conn, book_id, {"name": "Hoa Khác", "tier": "extra", "core_json": {"snapshot": "Bản sao"}})
        c_new = create_character(conn, book_id, {"name": "Tú", "tier": "extra", "core_json": {"snapshot": "Mới"}})
        lan_id, hoa_id, dup_id, c_new_id = lan["id"], hoa["id"], hoa_dup["id"], c_new["id"]

        # Nâng c_new lên support để thử core_draft
        update_character(conn, c_new_id, {"tier": "support"})

        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc U"})
        act = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi U"})
        open_plot_unit(conn, act["id"])

        ch1 = create_chapter(conn, book_id, "Chương 1")
        ch2 = create_chapter(conn, book_id, "Chương 2")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        set_chapter_plot_unit(conn, ch2["id"], act["id"])

        t1 = "Lan biết cách sửa đồng hồ cũ. Lan và Hoa trao chiếc đồng hồ."
        v1 = save_chapter_content(conn, ch1["id"], t1)
        apply_summary(
            conn,
            ch1["id"],
            v1["id"],
            _make_summary_payload(
                "Tiệm đồng hồ",
                [{"character": f"C-{lan_id}", "mode": "active"}, {"character": f"C-{hoa_id}", "mode": "active"}, {"character": f"C-{dup_id}", "mode": "active"}],
                [{"scene_index": 1, "content": "Lan và Hoa trao đồng hồ.", "participants": [f"C-{lan_id}", f"C-{hoa_id}"], "hidden_witnesses": [], "kind": "action", "quote": "Lan và Hoa trao chiếc đồng hồ."}],
                traces=[
                    {"character": f"C-{lan_id}", "text": "Dấu vết Lan Ch1"},
                    {"character": f"C-{dup_id}", "text": "Dấu vết Hoa Khác sẽ gộp về Hoa"},
                ],
            ),
        )
        t2 = "Tú xuất hiện ở cuối hồi."
        v2 = save_chapter_content(conn, ch2["id"], t2)
        apply_summary(
            conn,
            ch2["id"],
            v2["id"],
            _make_summary_payload(
                "Bến tàu",
                [{"character": f"C-{lan_id}", "mode": "active"}, {"character": f"C-{c_new_id}", "mode": "active"}],
                [{"scene_index": 1, "content": "Tú bước lên tàu.", "participants": [f"C-{c_new_id}"], "hidden_witnesses": [], "kind": "action", "quote": "Tú xuất hiện ở cuối hồi."}],
                traces=[{"character": f"C-{lan_id}", "text": "Dấu vết Lan Ch2"}],
            ),
        )

        # Kiểm merge_characters gộp character_scene_trace và bond_new/core_draft proposal
        # Tạo thêm 1 bond_new (lan, dup) trước khi gộp dup -> hoa
        p_merge_bond = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'bond_new', ?, ?, 'pending', '2026-11-29T00:00:00Z')",
            (
                book_id,
                v1["id"],
                min(lan_id, dup_id),
                json.dumps(
                    {
                        "first_character_id": min(lan_id, dup_id),
                        "second_character_id": max(lan_id, dup_id),
                        "shared_history": "Từng gặp",
                        "first_to_second": {"bond_role": "A", "note": "B"},
                        "second_to_first": {"bond_role": "C", "note": "D"},
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        p_merge_bond_id = int(p_merge_bond.lastrowid)
        conn.commit()
        merge_res = merge_characters(conn, dup_id, hoa_id)
        assert merge_res["moved"]["character_scene_trace"] == 1
        assert list_character_scene_traces(conn, book_id, character_id=hoa_id)[0]["content"] == "Dấu vết Hoa Khác sẽ gộp về Hoa"
        merged_bp = next(p for p in list_proposals(conn, ch1["id"]) if p["id"] == p_merge_bond_id)
        assert merged_bp["payload_json"]["first_character_id"] == min(lan_id, hoa_id)
        assert merged_bp["payload_json"]["second_character_id"] == max(lan_id, hoa_id)
        # Bỏ mục pending đó để thử luồng update_state sạch trên ch1
        dismiss_proposal(conn, p_merge_bond_id)

        # Trên ch1 (lúc v1 đang là bản mới nhất nếu chưa viết ch2? Không, ch1 là middle chapter khi chạy reset_chapter_ledger trực tiếp chỉ khóa ở API/writing_run, nhưng để test clean cả API lẫn hàm ta bỏ ch2 hoặc test core_draft trước):
        # Đóng hồi U, gộp hồi -> tạo core_draft cho Tú trên ch2 (v2)
        close_plot_unit(conn, act["id"])
        t_cons, _ = _make_queued_transport(
            [
                {
                    "act_summary": "Hồi U hoàn thành.",
                    "character_now": [{"character": f"C-{lan_id}", "text": "Lan trưởng thành hơn."}],
                    "ledger_mismatch": [],
                    "arc_so_far": "Arc U tiến triển.",
                    "core_drafts": [
                        {
                            "character": f"C-{c_new_id}",
                            "fields": {
                                "identity": "Thuyền viên trẻ",
                                "appearance": "Mặc áo khoác xanh",
                            },
                        }
                    ],
                }
            ]
        )
        cons_res = consolidate_plot_unit(conn, act["id"], config=_TEST_AI_CONFIG, transport=t_cons)
        cd_prop = next(p for p in list_proposals(conn, ch2["id"]) if p["kind"] == "core_draft")
        accept_proposal(
            conn,
            cd_prop["id"],
            {"fields": {"identity": "Thuyền viên trẻ", "appearance": "Mặc áo khoác xanh"}},
        )
        # Tác giả sửa tay riêng mảng 'appearance' sau khi nhận -> hoàn tác phải giữ 'appearance' và lùi 'identity'
        update_character(conn, c_new_id, {"core_json": {"appearance": "Áo khoác sẫm tác giả tự sửa"}})
        assert get_character(conn, c_new_id)["core_json"]["identity"] == "Thuyền viên trẻ"

        # Áp update_state trên ch2 để tạo world_knowhow + bond_new rồi nhận bond_new trên ch2
        apply_update_state(
            conn,
            ch2["id"],
            v2["id"],
            {
                "review": "OK",
                "state_changes": [
                    {
                        "subject": f"C-{lan_id}",
                        "attr_key": "world_knowhow",
                        "op": "add",
                        "row_id": None,
                        "new_value": "Biết sửa đồng hồ cũ",
                        "event_ref": 0,
                        "quote": "Tú xuất hiện ở cuối hồi.",
                    }
                ],
                "relation_changes": [],
                "bond_proposals": [
                    {
                        "a": f"C-{lan_id}",
                        "b": f"C-{c_new_id}",
                        "shared_history": "Gặp ở bến tàu",
                        "a_to_b": {"bond_role": "Người quen mới", "note": "Tò mò"},
                        "b_to_a": {"bond_role": "Người lạ", "note": "Cảnh giác"},
                        "event_ref": 0,
                        "quote": "Tú xuất hiện ở cuối hồi.",
                    }
                ],
                "goal_changes": [],
            },
        )
        ch2_bp = next(p for p in list_proposals(conn, ch2["id"]) if p["kind"] == "bond_new")
        accept_proposal(conn, ch2_bp["id"], {})
        assert len(list_character_pairs(conn, book_id)) == 1

        # Kiểm preview_chapter_reset trên ch2: có mục xem trước Thẻ đôi và consolidation
        preview = preview_chapter_reset(conn, ch2["id"])
        undo_labels = [u["label"] for u in preview["undo"]]
        assert any("Thẻ đôi Lan — Tú: bỏ thẻ đôi mới nhận" in lb for lb in undo_labels)
        assert preview["notable"] is True

        # Kiểm tra thêm: xóa/đặt lại chương KHÔNG PHẢI cuối hồi vẫn hoàn tác consolidation và core_draft (pending + accepted)
        act_u2 = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi U2"})
        open_plot_unit(conn, act_u2["id"])
        ch_a = create_chapter(conn, book_id, "Chương A")
        ch_b = create_chapter(conn, book_id, "Chương B")
        set_chapter_plot_unit(conn, ch_a["id"], act_u2["id"])
        set_chapter_plot_unit(conn, ch_b["id"], act_u2["id"])
        va = save_chapter_content(conn, ch_a["id"], "Chữ A.")
        vb = save_chapter_content(conn, ch_b["id"], "Chữ B.")
        conn.execute(
            "UPDATE chapter SET summary = 'Tóm tắt A.', summarized_chapter_version_id = ? WHERE id = ?",
            (va["id"], ch_a["id"]),
        )
        conn.execute(
            "UPDATE chapter SET summary = 'Tóm tắt B.', summarized_chapter_version_id = ? WHERE id = ?",
            (vb["id"], ch_b["id"]),
        )
        # Đưa mốc consolidation trước về quá khứ so với thời điểm nâng hạng Vũ (tránh trùng giây ISO)
        conn.execute(
            "UPDATE consolidation SET created_at = '2026-11-28T00:00:00Z' WHERE id = ?",
            (cons_res["consolidation_id"],),
        )
        conn.commit()
        c_extra_2 = create_character(conn, book_id, {"name": "Vũ", "tier": "extra"})
        update_character(conn, c_extra_2["id"], {"tier": "support"})
        close_plot_unit(conn, act_u2["id"])
        t_cons2, _ = _make_queued_transport(
            [
                {
                    "act_summary": "Hồi U2 xong.",
                    "character_now": [{"character": f"C-{lan_id}", "text": "Lan ổn định."}],
                    "ledger_mismatch": [],
                    "arc_so_far": "Arc U tiếp tục.",
                    "core_drafts": [
                        {
                            "character": f"C-{c_extra_2['id']}",
                            "fields": {"identity": "Thủ thư mới"},
                        }
                    ],
                }
            ]
        )
        consolidate_plot_unit(conn, act_u2["id"], config=_TEST_AI_CONFIG, transport=t_cons2)
        pending_cd_u2 = [p for p in list_proposals(conn, ch_b["id"]) if p["kind"] == "core_draft"]
        assert len(pending_cd_u2) == 1
        # Đặt lại chương A (chương đầu hồi, không phải chương B cuối hồi chứa core_draft) -> phải xóa được pending core_draft ở chương B
        reset_a = reset_chapter_ledger(conn, ch_a["id"])
        assert reset_a["consolidations_undone"] == 1
        assert [p for p in list_proposals(conn, ch_b["id"]) if p["kind"] == "core_draft"] == []

        # Đặt lại / viết lại ch2 -> hoàn tác world_knowhow, dấu vết ch2, bond_new đã nhận và core_draft đã nhận (giữ ô sửa tay)
        reset_res = reset_chapter_ledger(conn, ch2["id"])
        assert reset_res["consolidations_undone"] >= 1
        assert list_character_pairs(conn, book_id) == []
        assert [r for r in list_state_rows(conn, book_id, subject_character_id=lan_id, open_only=True) if r["attr_key"] == "world_knowhow"] == []
        assert list_character_scene_traces(conn, book_id, chapter_id=ch2["id"], valid_only=True) == []
        assert list_proposals(conn, ch2["id"]) == []
        tu_after = get_character(conn, c_new_id)
        assert tu_after["core_json"]["identity"] == "Mới"
        assert tu_after["core_json"]["appearance"] == "Áo khoác sẫm tác giả tự sửa"

        # Xóa hẳn ch2 -> xóa dấu vết của ch2 khỏi DB, rồi reset ch1 cũng dọn dấu vết ch1
        purge_chapter(conn, ch_b["id"])
        purge_chapter(conn, ch_a["id"])
        purge_chapter(conn, ch2["id"])
        assert conn.execute("SELECT COUNT(*) FROM character_scene_trace WHERE chapter_id = ?", (ch2["id"],)).fetchone()[0] == 0
        reset_chapter_ledger(conn, ch1["id"])
        assert list_character_scene_traces(conn, book_id, chapter_id=ch1["id"]) == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 7. HTTP API & kiểm tĩnh giao diện web (schema v5, proposals, <details>, DOM an toàn)
# ---------------------------------------------------------------------------


def test_08_api_and_static_ui_contracts(tmp_path: Path) -> None:
    """API character_card_schema v5, HTTP proposals bond_new/core_draft + kiểm tĩnh JS/CSS + DOM Node."""
    client, db_path = _make_auth_client(tmp_path)

    # 1. Schema API trả đủ các khóa mục 9.4
    r_schema = client.get("/api/character_card_schema")
    assert r_schema.status_code == 200
    schema = r_schema.json()
    assert schema["version"] == 5
    assert schema["state"]["world_knowhow_section_label"] == "Hiểu biết đời thường"
    assert schema["state"]["attrs"]["world_knowhow"] == "Hiểu biết đời thường"
    assert schema["proposals"]["quote_toggle_label"] == "Xem câu làm chứng"
    assert schema["proposals"]["ledger_character_pair_label"] == "Thẻ đôi"
    assert schema["proposals"]["core_draft_from_act_note"] == "AI soạn khi gộp {plot_unit_title}"

    # 2. Tạo dữ liệu thử cho API proposals (bond_new, core_draft)
    conn = open_database(db_path)
    try:
        book_id = create_book(conn, "API UI F5")["id"]
        c1 = create_character(conn, book_id, {"name": "Lan", "tier": "main", "core_json": {"identity": "Thư lại"}})
        c2 = create_character(conn, book_id, {"name": "Minh", "tier": "support", "core_json": {"identity": "Lái đò"}})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        v1 = save_chapter_content(conn, ch1["id"], "Lan gặp Minh.")
        cur_b = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'bond_new', ?, ?, 'pending', '2026-11-29T00:00:00Z')",
            (
                book_id,
                v1["id"],
                c1["id"],
                json.dumps(
                    {
                        "first_character_id": c1["id"],
                        "second_character_id": c2["id"],
                        "shared_history": "Gặp bên sông",
                        "first_to_second": {"bond_role": "Khách", "note": "Cảnh giác"},
                        "second_to_first": {"bond_role": "Lái đò", "note": "Điềm đạm"},
                        "quote": "Lan gặp Minh.",
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        bond_prop_id = int(cur_b.lastrowid)
        cur_cd = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'core_draft', ?, ?, 'pending', '2026-11-29T00:00:00Z')",
            (
                book_id,
                v1["id"],
                c2["id"],
                json.dumps(
                    {
                        "consolidation_id": 1,
                        "plot_unit_id": 1,
                        "plot_unit_title": "Hồi 1",
                        "fields": {"knowledge_voice": "Ăn nói chất phác"},
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        cd_prop_id = int(cur_cd.lastrowid)
        conn.commit()
    finally:
        conn.close()

    r_list = client.get(f"/api/chapters/{ch1['id']}/proposals")
    assert r_list.status_code == 200
    items = r_list.json()
    assert len(items) == 2

    # Nhận bond_new qua HTTP API -> 200; thêm một bond_new trùng cặp nữa -> 400
    r_acc_b = client.post(f"/api/proposals/{bond_prop_id}/accept", json={})
    assert r_acc_b.status_code == 200
    assert r_acc_b.json()["status"] == "accepted"

    conn_dup = open_database(db_path)
    try:
        dup_cur = conn_dup.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'bond_new', ?, ?, 'pending', '2026-11-29T00:00:00Z')",
            (
                book_id,
                v1["id"],
                c1["id"],
                json.dumps(
                    {
                        "first_character_id": c1["id"],
                        "second_character_id": c2["id"],
                        "shared_history": "Trùng cặp",
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        dup_api_prop_id = int(dup_cur.lastrowid)
        conn_dup.commit()
    finally:
        conn_dup.close()
    r_dup = client.post(f"/api/proposals/{dup_api_prop_id}/accept", json={})
    assert r_dup.status_code == 400
    assert "Cặp nhân vật này đã có thẻ đôi." in r_dup.json()["detail"]

    r_acc_cd = client.post(
        f"/api/proposals/{cd_prop_id}/accept",
        json={"fields": {"knowledge_voice": "Ăn nói chất phác đã sửa"}},
    )
    assert r_acc_cd.status_code == 200
    assert r_acc_cd.json()["status"] == "accepted"

    # 3. Kiểm tĩnh CSS/JS an toàn DOM và không mã màu viết cứng
    for rel_path in (
        Path("web/js/characters.js"),
        Path("web/js/findings.js"),
        Path("web/css/app.css"),
    ):
        text = (_REPO_ROOT / rel_path).read_text(encoding="utf-8")
        assert unicodedata.is_normalized("NFC", text), f"{rel_path} không chuẩn NFC"
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(|rgba\(", text), f"Có mã màu trong {rel_path}"
        if str(rel_path).endswith(".js"):
            for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
                assert bad not in text, f"Cấm '{bad}' trong {rel_path}"

    chars_js = (_REPO_ROOT / "web/js/characters.js").read_text(encoding="utf-8")
    findings_js = (_REPO_ROOT / "web/js/findings.js").read_text(encoding="utf-8")
    assert '"world_knowhow"' in chars_js
    assert '_pdCreateEl("details"' in findings_js
    assert "pd_bond_warn" in findings_js
    assert "pd_core_draft_intro" in findings_js
    assert "pd_core_draft_open" in findings_js
    assert "ledger_character_pair_label" in findings_js

    # 4. Kiểm render JS qua Node (nếu có node) cho bond_new + core_draft
    # (Hiểu biết đời thường trên thẻ: test_knowhow_has_its_own_part_and_hides_the_quote)
    node_bin = shutil.which("node")
    if node_bin:
        node_script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

function createEl(tag) {
  const el = {
    tagName: String(tag).toUpperCase(),
    _className: "",
    children: [],
    textContent: "",
    value: "",
    checked: false,
    disabled: false,
    open: false,
    dataset: {},
    attrs: {},
    listeners: {},
    setAttribute(k, v) { this[k] = String(v); this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : (this[k] !== undefined ? String(this[k]) : null); },
    appendChild(c) {
      if (c && c._isFragment) {
        for (const ch of c.children) this.children.push(ch);
      } else {
        this.children.push(c);
      }
      return c;
    },
    replaceChildren(...nodes) {
      this.children = [];
      for (const n of nodes) this.appendChild(n);
    },
    addEventListener(evt, fn) {
      if (!this.listeners[evt]) this.listeners[evt] = [];
      this.listeners[evt].push(fn);
    },
    click() {
      for (const fn of (this.listeners.click || [])) fn({ target: this, preventDefault() {} });
    },
    querySelector() { return null; },
    classList: {
      add() {},
      remove() {},
      toggle() {},
      contains() { return false; },
    },
  };
  Object.defineProperty(el, "className", {
    get() { return el._className; },
    set(v) { el._className = String(v || ""); },
  });
  return el;
}

function walkText(node) {
  if (!node) return "";
  let out = node.textContent || "";
  for (const c of (node.children || [])) out += "\n" + walkText(c);
  return out;
}

function findAll(node, pred, out = []) {
  if (!node) return out;
  if (pred(node)) out.push(node);
  for (const c of (node.children || [])) findAll(c, pred, out);
  return out;
}

const schemaJson = JSON.parse(process.env.TEST_SCHEMA);
const postCalls = [];
const ctx = {
  console,
  setTimeout,
  clearTimeout,
  window: { location: { hash: "#/chapters/1/findings" } },
  document: {
    createElement: createEl, addEventListener() {}, removeEventListener() {},
    createElementNS: (_ns, tag) => createEl(tag),
    createTextNode: (t) => ({ tagName: "#TEXT", textContent: String(t), children: [] }),
    createDocumentFragment: () => ({ _isFragment: true, children: [], appendChild(c) { this.children.push(c); return c; } }),
  },
  _WORLD_TRASH_ICON_PATHS: [],
  _WORLD_EDIT_ICON_PATHS: [],
  _createWorldSvgIcon: () => createEl("svg"),
  _uiRenderPageHead: () => createEl("div"),
  _uiRenderNextBar: () => createEl("div"),
  _uiRenderAskAi: () => createEl("button"),
  _uiKeepFocus: (_root, redraw) => redraw(),
  setBeforeLeaveGuard: () => {},
  _uiCreateInfoButton: () => createEl("button"),
  _uiCreateIcon: () => createEl("span"),
  _uiRenderEmpty: () => createEl("div"),
  _uiSelectNext: () => null,
  _uiSyncScrim: () => {},
  _closeMobileDrawers: () => {},
  _saveCurrentBookId: () => {},
  _setRailMode: () => {},
  _uiGetRouteToken: () => 0,
  openModal: () => {},
  closeModal: () => {},
  showToast: () => {},
  navigateTo: () => {},
  updateTopbar: () => {},
  callApi: async (url, opts) => {
    if (opts && opts.method === "POST") postCalls.push(url);
    if (url.includes("/api/auth/status")) return { logged_in: true };
    if (url.includes("character_card_schema")) return schemaJson;
    if (url.includes("/chapters/1/proposals")) {
      return [
        {
          id: 10,
          kind: "bond_new",
          status: "pending",
          character_id: 1,
          character_name: "Lan",
          listener_name: "Minh",
          payload_json: {
            first_character_id: 1,
            second_character_id: 2,
            shared_history: "Gặp ở sân ga.",
            first_to_second: { bond_role: "Khách", note: "Cảnh giác" },
            second_to_first: { bond_role: "Lái đò", note: "Điềm tĩnh" },
            quote: "Hai người nhìn nhau bên sân ga.",
          },
          current: null,
        },
        {
          id: 11,
          kind: "core_draft",
          status: "pending",
          character_id: 2,
          character_name: "Minh",
          character_tier: "support",
          character_gender: "male",
          payload_json: {
            plot_unit_title: "Hồi 1",
            fields: { identity: "Người đưa đò đêm" },
          },
          current: {
            tier: "support",
            current_fields: { identity: "", appearance: "Áo vải nâu" },
            field_caps: { identity: 1000, appearance: 400 },
          },
        },
      ];
    }
    if (url.includes("/chapters/1/update_state")) return { review: "", gate_results: [], created_at: "" };
    if (url.includes("/chapters/1/findings")) return [];
    if (url.includes("/chapters/1/refine_view")) return { current_chapter_version: { id: 1, content: "Hai người nhìn nhau bên sân ga.", paragraphs: [] }, previous_chapter_version: null, diff: null };
    if (url.includes("/chapters/1/ledger_changes")) return [];
    if (url.includes("/chapters/1")) return { id: 1, book_id: 1, number: 1, title: "Chương 1", current_chapter_version_id: 1 };
    if (url.includes("/books/1/overview")) return { book: { id: 1, title: "Sách" }, chapters: [{ id: 1, number: 1, title: "Chương 1", has_text: true }] };
    if (url.includes("/books/1/characters")) return [{ id: 1, name: "Lan", tier: "main", deleted: 0 }, { id: 2, name: "Minh", tier: "support", deleted: 0 }];
    if (url.includes("/books/1/address_terms")) return [];
    if (url.includes("/books/1/plot_thread_health")) return { dormant: [], warnings: [] };
    if (url.includes("/books/1/foreshadow_health")) return { items: [], warnings: [], auto_dropped: [] };
    if (url.includes("/chapter_versions/1/ledger_changes")) return [];
    return [];
  },
};

vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.env.UI_TEXT_JS, "utf8"), ctx);
vm.runInContext(fs.readFileSync(process.env.CHARS_JS, "utf8"), ctx);
vm.runInContext(fs.readFileSync(process.env.FINDINGS_JS, "utf8"), ctx);

(async () => {
  // 2. Trang Kiểm tra (8b.7): mở thẻ Chờ duyệt -> kiểm bond_new (quote ẩn, nhắc thiếu xưng hô) & core_draft (dẫn sang thẻ nhân vật, chưa POST)
  const findingsRoot = createEl("div");
  await ctx.renderFindingsScreen(findingsRoot, 1);
  const pendingTabBtn = findAll(findingsRoot, (e) => e.tagName === "BUTTON" && walkText(e).includes("Chờ duyệt"))[0];
  assert(pendingTabBtn);
  pendingTabBtn.click();

  // Mỗi lúc chỉ mở một dòng: gom chữ của từng dòng khi mở, để dòng thẻ đôi mở sau cùng
  const openRow = (word) => {
    findAll(findingsRoot, (e) => e.className === "kt-row-h" && walkText(e).includes(word) && e.getAttribute("aria-expanded") !== "true")
      .forEach((e) => e.click());
    return walkText(findingsRoot);
  };
  const pendingText = openRow("Hồ sơ soạn sẵn") + openRow("Thẻ đôi mới");
  assert(pendingText.includes("Thẻ đôi mới") || pendingText.includes(schemaJson.proposals.bond_new_label));
  assert(pendingText.includes("Gặp ở sân ga."));
  assert(pendingText.includes("Hai người chưa có xưng hô"));
  assert(pendingText.includes("Khi gộp Hồi 1, AI soạn sẵn"));
  assert(pendingText.includes("Mở thẻ để xem và sửa"));

  // Câu làm chứng chỉ dành cho máy kiểm, không hiện cho tác giả
  assert(!pendingText.includes("làm chứng"));

  const editBtn = findAll(findingsRoot, (e) => e.tagName === "BUTTON" && walkText(e).trim() === "Sửa rồi nhận")[0];
  assert(editBtn);
  editBtn.click();
  assert.strictEqual(postCalls.length, 0);
  const textareas = findAll(findingsRoot, (e) => e.tagName === "TEXTAREA");
  assert(textareas.some((ta) => ta.value === "Gặp ở sân ga."));

  // 3. Nhãn character_pair ở Sổ đã đổi đọc từ schema
  assert.strictEqual(ctx._getLedgerTableLabel("character_pair", schemaJson), schemaJson.proposals.ledger_character_pair_label);
  const ledgerState = { cardSchema: schemaJson, storyFacts: [], characters: [] };
  const ledgerSummaryEmpty = ctx._lgDescribeEntry(
    { kind: "single", row: { target_table: "character_pair", action: "insert", after_json: "{}" } },
    ledgerState
  );
  assert.strictEqual(ledgerSummaryEmpty.after, "");
  const ledgerSummaryShared = ctx._lgDescribeEntry(
    { kind: "single", row: { target_table: "character_pair", action: "insert", after_json: JSON.stringify({ shared_history: "Quen bên sông" }) } },
    ledgerState
  );
  assert.strictEqual(ledgerSummaryShared.after, "Quen bên sông");
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
"""
        node_env = {
            "TEST_SCHEMA": json.dumps(schema, ensure_ascii=False),
            "UI_TEXT_JS": str(_REPO_ROOT / "web/js/ui_text.js"),
            "CHARS_JS": str(_REPO_ROOT / "web/js/characters.js"),
            "FINDINGS_JS": str(_REPO_ROOT / "web/js/findings.js"),
        }
        if "SystemRoot" in os.environ:
            node_env["SystemRoot"] = os.environ["SystemRoot"]
        proc = subprocess.run(
            [node_bin, "-e", node_script],
            env=node_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert proc.returncode == 0, f"Node UI check failed:\n{proc.stderr}\n{proc.stdout}"


def test_09_reset_first_chapter_removes_accepted_and_dismissed_core_draft_proposals(tmp_path: Path) -> None:
    """Bỏ kết quả gộp hồi từ chương đầu hồi phải xóa core_draft mọi trạng thái ở chương cuối hồi và giữ phần sửa tay."""
    conn = open_database(tmp_path / "reset_core_draft_all_statuses.db")
    try:
        book_id = create_book(conn, "Truyện mục 10")["id"]
        pov = create_character(conn, book_id, {"name": "Lan", "tier": "main", "core_json": {"identity": "Nhân vật chính"}})
        promo_acc = create_character(conn, book_id, {"name": "Tú", "tier": "extra", "core_json": {"snapshot": "Thợ rèn"}})
        promo_dis = create_character(conn, book_id, {"name": "Vân", "tier": "extra", "core_json": {"snapshot": "Bán vải"}})

        update_character(conn, promo_acc["id"], {"tier": "support"})
        update_character(conn, promo_dis["id"], {"tier": "support"})

        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc M10"})
        act = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi M10"})
        open_plot_unit(conn, act["id"])

        ch1 = create_chapter(conn, book_id, "Chương 1")
        ch2 = create_chapter(conn, book_id, "Chương 2")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        set_chapter_plot_unit(conn, ch2["id"], act["id"])

        ver1 = save_chapter_content(conn, ch1["id"], "Lan gặp Tú ở đầu ngõ.")
        ver2 = save_chapter_content(conn, ch2["id"], "Vân ghé qua cửa tiệm.")

        sum1_payload = _make_summary_payload(
            "Đầu ngõ",
            [{"character": f"C-{pov['id']}", "mode": "active"}, {"character": f"C-{promo_acc['id']}", "mode": "active"}],
            [{"scene_index": 1, "content": "Lan gặp Tú.", "participants": [f"C-{pov['id']}", f"C-{promo_acc['id']}"], "hidden_witnesses": [], "kind": "action", "quote": "Lan gặp Tú ở đầu ngõ."}],
        )
        sum2_payload = _make_summary_payload(
            "Cửa tiệm",
            [{"character": f"C-{pov['id']}", "mode": "active"}, {"character": f"C-{promo_dis['id']}", "mode": "active"}],
            [{"scene_index": 1, "content": "Vân ghé tiệm.", "participants": [f"C-{pov['id']}", f"C-{promo_dis['id']}"], "hidden_witnesses": [], "kind": "action", "quote": "Vân ghé qua cửa tiệm."}],
        )
        apply_summary(conn, ch1["id"], ver1["id"], sum1_payload)
        apply_summary(conn, ch2["id"], ver2["id"], sum2_payload)
        close_plot_unit(conn, act["id"])

        cons_reply = {
            "act_summary": "Hồi M10 kết thúc.",
            "character_now": [{"character": f"C-{pov['id']}", "text": "Lan ổn định."}],
            "ledger_mismatch": [],
            "arc_so_far": "Arc M10.",
            "core_drafts": [
                {
                    "character": f"C-{promo_acc['id']}",
                    "fields": {"identity": "Thợ rèn rành nghề", "appearance": "Tay lấm than"},
                },
                {
                    "character": f"C-{promo_dis['id']}",
                    "fields": {"identity": "Người bán vải lanh"},
                },
            ],
        }
        transport, _ = _make_queued_transport([cons_reply, cons_reply])
        consolidate_plot_unit(conn, act["id"], config=_TEST_AI_CONFIG, transport=transport)

        ch2_props_before = [p for p in list_proposals(conn, ch2["id"]) if p["kind"] == "core_draft"]
        assert len(ch2_props_before) == 2
        prop_acc = next(p for p in ch2_props_before if p["character_id"] == promo_acc["id"])
        prop_dis = next(p for p in ch2_props_before if p["character_id"] == promo_dis["id"])

        # Nhận 1 (sau đó sửa tay mảng appearance), bỏ qua 1
        accept_proposal(
            conn,
            prop_acc["id"],
            {"fields": {"identity": "Thợ rèn rành nghề", "appearance": "Tay lấm than"}},
        )
        update_character(conn, promo_acc["id"], {"core_json": {"appearance": "Áo nâu tác giả tự sửa"}})
        dismiss_proposal(conn, prop_dis["id"])

        # Đặt lại chương 1 (KHÔNG phải chương 2 chứa core_draft) -> bỏ lần gộp và xóa mọi core_draft thuộc lần gộp đó
        reset_res = reset_chapter_ledger(conn, ch1["id"])
        assert reset_res["consolidations_undone"] == 1

        acc_char_after = get_character(conn, promo_acc["id"])
        assert acc_char_after["core_json"]["identity"] == "Thợ rèn"
        assert acc_char_after["core_json"]["appearance"] == "Áo nâu tác giả tự sửa"

        assert [
            (p["kind"], p["status"])
            for p in list_proposals(conn, ch2["id"])
            if p["kind"] == "core_draft"
        ] == []

        # Tóm tắt lại chương 1 rồi gộp lại hồi -> chỉ có mục pending mới, không còn accepted/dismissed cũ
        apply_summary(conn, ch1["id"], ver1["id"], sum1_payload)
        consolidate_plot_unit(conn, act["id"], config=_TEST_AI_CONFIG, transport=transport)
        pairs_after_regroup = sorted(
            (p["kind"], p["status"])
            for p in list_proposals(conn, ch2["id"])
            if p["kind"] == "core_draft"
        )
        assert pairs_after_regroup == [("core_draft", "pending"), ("core_draft", "pending")]
    finally:
        conn.close()


def test_08_merge_character_scene_traces_concat_and_dedup(tmp_path: Path) -> None:
    """7.15b Phần A.5: gộp hai người cùng dấu vết ở một phiên bản chương -> nối chữ (tránh lặp nếu giống hệt)."""
    db_path = tmp_path / "f5_merge_trace.db"
    app = create_app(db_path, config_path=tmp_path / "f5_merge_trace.toml")
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
    book_id = client.post("/api/books", json={"title": "Sách A5"}).json()["id"]

    conn = open_database(db_path)
    try:
        keep_a = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        dup_b = create_character(conn, book_id, {"name": "Lan Khác", "tier": "support"})

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung 1.", source="manual")
        v2 = save_chapter_content(conn, ch2["id"], "Nội dung 2.", source="manual")
        v3 = save_chapter_content(conn, ch3["id"], "Nội dung 3.", source="manual")

        # Ch1: nội dung khác nhau -> nối "A B"
        apply_summary(
            conn,
            ch1["id"],
            v1["id"],
            _make_summary_payload(
                "Bến đò",
                [{"character": f"C-{keep_a['id']}", "mode": "active"}, {"character": f"C-{dup_b['id']}", "mode": "active"}],
                [{"scene_index": 1, "content": "Ở bến đò.", "participants": [f"C-{keep_a['id']}"], "hidden_witnesses": [], "kind": "action", "quote": "Nội dung 1."}],
                traces=[
                    {"character": f"C-{keep_a['id']}", "text": "Nói ngắn gọn, giữ khoảng cách."},
                    {"character": f"C-{dup_b['id']}", "text": "Hay nhìn xuống tay khi căng thẳng."},
                ],
            ),
        )
        # Ch2: nội dung giống hệt -> chỉ giữ 1 bản
        apply_summary(
            conn,
            ch2["id"],
            v2["id"],
            _make_summary_payload(
                "Quán trà",
                [{"character": f"C-{keep_a['id']}", "mode": "active"}, {"character": f"C-{dup_b['id']}", "mode": "active"}],
                [{"scene_index": 1, "content": "Ở quán trà.", "participants": [f"C-{keep_a['id']}"], "hidden_witnesses": [], "kind": "action", "quote": "Nội dung 2."}],
                traces=[
                    {"character": f"C-{keep_a['id']}", "text": "Cười trừ khi bị hỏi chuyện cũ."},
                    {"character": f"C-{dup_b['id']}", "text": "Cười trừ khi bị hỏi chuyện cũ."},
                ],
            ),
        )
        # Ch3: chỉ B có dấu vết -> chuyển sang A
        apply_summary(
            conn,
            ch3["id"],
            v3["id"],
            _make_summary_payload(
                "Ngõ nhỏ",
                [{"character": f"C-{dup_b['id']}", "mode": "active"}],
                [{"scene_index": 1, "content": "Ở ngõ nhỏ.", "participants": [f"C-{dup_b['id']}"], "hidden_witnesses": [], "kind": "action", "quote": "Nội dung 3."}],
                traces=[{"character": f"C-{dup_b['id']}", "text": "Bước nhanh qua dãy nhà cũ."}],
            ),
        )

        merge_res = merge_characters(conn, dup_b["id"], keep_a["id"])
        assert merge_res["moved"]["character_scene_trace"] == 1

        a_traces = list_character_scene_traces(conn, book_id, character_id=keep_a["id"])
        assert len(a_traces) == 3
        by_ch = {int(t["chapter_id"]): t["content"] for t in a_traces}
        assert by_ch[ch1["id"]] == "Nói ngắn gọn, giữ khoảng cách. Hay nhìn xuống tay khi căng thẳng."
        assert by_ch[ch2["id"]] == "Cười trừ khi bị hỏi chuyện cũ."
        assert by_ch[ch3["id"]] == "Bước nhanh qua dãy nhà cũ."
        assert list_character_scene_traces(conn, book_id, character_id=dup_b["id"]) == []
    finally:
        conn.close()

