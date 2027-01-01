"""Kiểm thử phía máy chủ cho GD8b-NV04 (X1): migration 051, book_id, token_usage, sections, last_activity_at, SSE."""

from __future__ import annotations

import asyncio
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any

from fastapi.testclient import TestClient
import httpx

from app import storage
from app.auth import create_login_session
from app.config import save_config
from app.main import create_app
from app.pipeline.card_suggest import suggest_character_card
from app.pipeline.consolidate import consolidate_plot_unit
from app.pipeline.draft import (
    _stream_append,
    _stream_finish,
    _stream_reset,
    _stream_set_stage,
)
from app.pipeline.plan_unit import suggest_plot_unit_plan
from app.pipeline.writing_run import approve_outline, create_writing_run
from app.storage.database import apply_migrations, open_database
from app.storage.library import (
    create_book,
    create_chapter,
    save_chapter_content,
)
from app.world.character import create_character
from app.world.plot_unit import close_plot_unit, create_plot_unit, open_plot_unit
from tests.test_api import _make_api_sample_outline


def _make_config(path: Path) -> dict[str, Any]:
    cfg = {
        "connection": {
            "first_token_timeout_s": 30,
            "stream_gap_timeout_s": 30,
            "retry_count": 0,
        },
        "defaults": {
            "chat_model": "fake-model",
            "embedding_model": "",
        },
        "provider": [
            {
                "name": "fake",
                "kind": "openai_compatible",
                "base_url": "http://fake.local/v1",
                "api_key": "fake-key",
            }
        ],
        "model": [
            {
                "name": "fake-model",
                "provider": "fake",
                "model_id": "fake-model",
                "max_output_tokens": 16000,
                "context_window_tokens": 128000,
            }
        ],
    }
    save_config(cfg, path)
    return cfg


def _make_auth_client(tmp_path: Path, transport: httpx.BaseTransport | None = None) -> tuple[TestClient, Path, Path]:
    db_path = tmp_path / "test_x1.db"
    cfg_path = tmp_path / "config.toml"
    _make_config(cfg_path)
    app = create_app(db_path, config_path=cfg_path)
    app.state.ai_transport = transport
    client = TestClient(app)
    client.post("/api/auth/setup", json={"password": "mat-khau-thu-123"})
    return client, db_path, cfg_path


def _sse_json_response(content: str, in_tok: int = 100, out_tok: int = 50) -> httpx.Response:
    chunks = [
        f"data: {json.dumps({'choices': [{'delta': {'content': content}, 'finish_reason': None}]}, ensure_ascii=False)}\n\n",
        f"data: {json.dumps({'choices': [{'delta': {}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': in_tok, 'completion_tokens': out_tok}}, ensure_ascii=False)}\n\n",
        "data: [DONE]\n\n",
    ]
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content="".join(chunks).encode("utf-8"),
    )


def _sample_outline(char_id_str: str) -> dict[str, Any]:
    return _make_api_sample_outline(char_id_str, "")


def _parse_sse_events(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    cur_event = "message"
    data_lines: list[str] = []
    for line in raw.splitlines():
        if line.startswith("event:"):
            cur_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data_lines.append(line.split(":", 1)[1].strip())
        elif line == "":
            if data_lines:
                joined = "\n".join(data_lines)
                try:
                    payload = json.loads(joined)
                except Exception:
                    payload = {"raw": joined}
                events.append((cur_event, payload))
            cur_event = "message"
            data_lines = []
    return events


def test_migration_051_backfills_book_id_and_integrity(tmp_path: Path) -> None:
    """Migration 051 chạy trên DB lược đồ 050, điền book_id đúng và để NULL khi không lần ra sách."""
    db_path = tmp_path / "mig50.db"
    mig_dir = Path("app/storage/migrations")
    tmp_mig = tmp_path / "migs_50"
    tmp_mig.mkdir()
    for sql_file in sorted(mig_dir.glob("*.sql")):
        if int(sql_file.name.split("_", 1)[0]) <= 50:
            (tmp_mig / sql_file.name).write_text(
                sql_file.read_text(encoding="utf-8"), encoding="utf-8"
            )

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    schema_sql = Path("app/storage/schema.sql").read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    conn.execute("PRAGMA foreign_keys = ON")
    apply_migrations(conn, migrations_dir=tmp_mig)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 50

    # Lược đồ 50 chưa có cột mà create_book, create_chapter đọc nên ghi thẳng.
    book_id = conn.execute(
        "INSERT INTO book (title, created_at, updated_at) VALUES ('Sách Một', '2026', '2026')"
    ).lastrowid
    chapter_id = conn.execute(
        "INSERT INTO chapter (book_id, number, title) VALUES (?, 1, 'Chương 1')", (book_id,)
    ).lastrowid
    conn.execute(
        "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
        "VALUES (?, 'định hướng', 'done', '2026-12-01T10:00:00+07:00')",
        (chapter_id,),
    )
    writing_run_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])

    # Dòng 1: thuộc lượt viết -> lần qua writing_run -> chapter -> book_id
    conn.execute(
        "INSERT INTO writing_step (writing_run_id, role, model, input_json, output_text, elapsed_ms, error, prompt_version, switches_json, gate_results_json, created_at) "
        "VALUES (?, 'outline', 'm', '{}', '{}', 100, '', '{}', '{}', '[]', '2026-12-01T10:01:00+07:00')",
        (writing_run_id,),
    )
    s_run = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])

    # Dòng 2: không có lượt viết, có chapter_id -> lần qua chapter -> book_id
    conn.execute(
        "INSERT INTO writing_step (writing_run_id, chapter_id, role, model, input_json, output_text, elapsed_ms, error, prompt_version, switches_json, gate_results_json, created_at) "
        "VALUES (NULL, ?, 'summarize', 'm', '{}', '{}', 120, '', '{}', '{}', '[]', '2026-12-01T10:02:00+07:00')",
        (chapter_id,),
    )
    s_chap = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])

    # Dòng 3: không lượt, không chương -> giữ NULL
    conn.execute(
        "INSERT INTO writing_step (writing_run_id, chapter_id, role, model, input_json, output_text, elapsed_ms, error, prompt_version, switches_json, gate_results_json, created_at) "
        "VALUES (NULL, NULL, 'card_suggest', 'm', '{}', '{}', 90, '', '{}', '{}', '[]', '2026-12-01T10:03:00+07:00')"
    )
    s_orphan = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    conn.commit()

    # Áp migration 051
    apply_migrations(conn, migrations_dir=mig_dir)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 56
    assert conn.execute("SELECT book_id FROM writing_step WHERE id = ?", (s_run,)).fetchone()[0] == book_id
    assert conn.execute("SELECT book_id FROM writing_step WHERE id = ?", (s_chap,)).fetchone()[0] == book_id
    assert conn.execute("SELECT book_id FROM writing_step WHERE id = ?", (s_orphan,)).fetchone()[0] is None
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


def test_book_level_roles_record_book_id(tmp_path: Path) -> None:
    """Ba vai Chia chặng, Gộp hồi, Đề xuất thẻ đều ghi writing_step.book_id."""
    cfg_path = tmp_path / "cfg.toml"
    cfg = _make_config(cfg_path)
    db_path = tmp_path / "roles.db"

    def _handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        sys_txt = " ".join(str(m.get("content", "")) for m in body.get("messages", []))
        if "plan_unit" in sys_txt or "chia" in sys_txt.lower() and "chặng" in sys_txt.lower():
            return _sse_json_response(
                json.dumps(
                    {
                        "milestones": [{"title": "Mốc đầu", "note": "Mở đầu"}],
                        "turning_point": "Phát hiện bí mật.",
                        "hidden_threads": [],
                        "no_longer_fits": [],
                        "act_revisions": [],
                    },
                    ensure_ascii=False,
                )
            )
        if "gộp hồi" in sys_txt.lower() or "tóm tắt hồi" in sys_txt.lower():
            return _sse_json_response(
                json.dumps(
                    {
                        "act_summary": "Hồi một kết thúc gọn gàng.",
                        "book_summary_so_far": "Hồi một đã xong.",
                        "character_now": [],
                        "core_drafts": [],
                        "ledger_notes": [],
                    },
                    ensure_ascii=False,
                )
            )
        return _sse_json_response(
            json.dumps(
                {
                    "options": [
                        {
                            "label": "Hướng một",
                            "summary": "Thẳng thắn",
                            "fields": {
                                "essence": "Trầm tĩnh.",
                                "appearance": "Áo nâu.",
                                "habits": "Nghiêng đầu.",
                                "relationships": "Quen thân.",
                                "background": "Gốc ở làng.",
                            },
                        },
                        {
                            "label": "Hướng hai",
                            "summary": "Kín đáo",
                            "fields": {
                                "essence": "Ít nói.",
                                "appearance": "Tóc búi.",
                                "habits": "Gõ ngón tay.",
                                "relationships": "Dè chừng.",
                                "background": "Mới tới.",
                            },
                        },
                        {
                            "label": "Hướng ba",
                            "summary": "Sắc sảo",
                            "fields": {
                                "essence": "Nhanh nhẹn.",
                                "appearance": "Mắt sáng.",
                                "habits": "Cười nhạt.",
                                "relationships": "Rộng rãi.",
                                "background": "Đi buôn.",
                            },
                        },
                    ],
                    "thin": {
                        "fields": {
                            "essence": "Bình dị.",
                            "appearance": "Cao gầy.",
                            "habits": "Thở nhẹ.",
                            "relationships": "Thân thiện.",
                            "background": "Người làng.",
                        }
                    },
                    "routed": [],
                },
                ensure_ascii=False,
            )
        )

    transport = httpx.MockTransport(_handler)
    with closing(open_database(db_path)) as conn:
        book = create_book(conn, title="Sách cấp sách")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        save_chapter_content(conn, int(ch["id"]), "Thành đứng ở bến đò nhìn nước.", source="manual")
        char = create_character(conn, b_id, {"name": "Thành", "tier": "main"})
        arc = create_plot_unit(conn, b_id, {"level": "arc", "title": "Arc 1", "planned_chapters": 5})
        act = create_plot_unit(conn, b_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi 1", "planned_chapters": 2})
        conn.execute("UPDATE chapter SET plot_unit_id = ? WHERE id = ?", (act["id"], ch["id"]))
        conn.commit()

        try:
            suggest_plot_unit_plan(conn, int(act["id"]), config=cfg, transport=transport)
        except Exception:
            pass
        conn.execute("UPDATE plot_unit SET status = 'closed' WHERE id = ?", (act["id"],))
        conn.commit()
        try:
            consolidate_plot_unit(conn, int(act["id"]), config=cfg, transport=transport)
        except Exception:
            pass
        try:
            suggest_character_card(
                conn,
                int(char["id"]),
                current_fields={"name": "Thành", "tier": "main"},
                author_text="Người chèo đò ít nói.",
                config=cfg,
                transport=transport,
            )
        except Exception:
            pass

        rows = conn.execute(
            "SELECT role, book_id, writing_run_id FROM writing_step ORDER BY id ASC"
        ).fetchall()
        role_to_book = {str(r["role"]): r["book_id"] for r in rows}
        assert role_to_book["plan_unit"] == b_id
        assert role_to_book["consolidate"] == b_id
        assert role_to_book["card_suggest"] == b_id


def test_book_token_usage_accuracy_isolation_and_read_only(tmp_path: Path) -> None:
    """GET /api/books/{book_id}/token_usage: tổng, theo vai, theo chương, thiếu token, lỗi, cô lập, 404, chỉ đọc."""
    client, db_path, _ = _make_auth_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        b1 = create_book(conn, title="Sách 1")
        b2 = create_book(conn, title="Sách 2")
        ch1 = create_chapter(conn, b1["id"], "Mở đầu")
        ch2 = create_chapter(conn, b1["id"], "Nước lên")
        ch_b2 = create_chapter(conn, b2["id"], "Sách khác")

        # Ch1: outline đạt (100/20/5/10, 1000ms) + draft lỗi thiếu token (NULL/NULL, 500ms)
        conn.execute(
            "INSERT INTO writing_step (book_id, chapter_id, role, model, input_json, output_text, input_tokens, output_tokens, reasoning_tokens, cached_input_tokens, elapsed_ms, error, error_kind, prompt_version, switches_json, gate_results_json, created_at) "
            "VALUES (?, ?, 'outline', 'm', '{}', '{}', 100, 20, 5, 10, 1000, '', NULL, '{}', '{}', '[]', '2026-12-10T10:00:00+07:00')",
            (b1["id"], ch1["id"]),
        )
        conn.execute(
            "INSERT INTO writing_step (book_id, chapter_id, role, model, input_json, output_text, input_tokens, output_tokens, reasoning_tokens, cached_input_tokens, elapsed_ms, error, error_kind, prompt_version, switches_json, gate_results_json, created_at) "
            "VALUES (?, ?, 'draft', 'm', '{}', '', NULL, NULL, NULL, NULL, 500, 'Quá giới hạn', 'rate_limited', '{}', '{}', '[]', '2026-12-10T10:05:00+07:00')",
            (b1["id"], ch1["id"]),
        )
        # Ch2: draft đạt (200/80/0/40, 2000ms)
        conn.execute(
            "INSERT INTO writing_step (book_id, chapter_id, role, model, input_json, output_text, input_tokens, output_tokens, reasoning_tokens, cached_input_tokens, elapsed_ms, error, error_kind, prompt_version, switches_json, gate_results_json, created_at) "
            "VALUES (?, ?, 'draft', 'm', '{}', 'chữ', 200, 80, 0, 40, 2000, '', NULL, '{}', '{}', '[]', '2026-12-11T09:00:00+07:00')",
            (b1["id"], ch2["id"]),
        )
        # Cấp sách b1: card_suggest (50/30, 300ms)
        conn.execute(
            "INSERT INTO writing_step (book_id, chapter_id, role, model, input_json, output_text, input_tokens, output_tokens, reasoning_tokens, cached_input_tokens, elapsed_ms, error, error_kind, prompt_version, switches_json, gate_results_json, created_at) "
            "VALUES (?, NULL, 'card_suggest', 'm', '{}', '{}', 50, 30, NULL, NULL, 300, '', NULL, '{}', '{}', '[]', '2026-12-12T08:00:00+07:00')",
            (b1["id"],),
        )
        # Sách 2: không được lẫn vào sách 1
        conn.execute(
            "INSERT INTO writing_step (book_id, chapter_id, role, model, input_json, output_text, input_tokens, output_tokens, reasoning_tokens, cached_input_tokens, elapsed_ms, error, error_kind, prompt_version, switches_json, gate_results_json, created_at) "
            "VALUES (?, ?, 'draft', 'm', '{}', 'khác', 9999, 9999, 9999, 9999, 99999, '', NULL, '{}', '{}', '[]', '2026-12-19T12:00:00+07:00')",
            (b2["id"], ch_b2["id"]),
        )
        conn.commit()
        before_changes = conn.execute("SELECT COUNT(*) FROM writing_step").fetchone()[0]

    r_404 = client.get("/api/books/9999/token_usage")
    assert r_404.status_code == 404
    assert r_404.json().get("code") == "er_not_found"

    r_ok = client.get(f"/api/books/{b1['id']}/token_usage")
    assert r_ok.status_code == 200
    data = r_ok.json()
    assert data["book_id"] == b1["id"]
    tot = data["total"]
    assert tot["call_count"] == 4
    assert tot["input_tokens"] == 350
    assert tot["output_tokens"] == 130
    assert tot["reasoning_tokens"] == 5
    assert tot["cached_input_tokens"] == 50
    assert tot["elapsed_ms"] == 3800
    assert tot["missing_token_calls"] == 1
    assert tot["error_call_count"] == 1
    assert data["last_call_at"] == "2026-12-12T08:00:00+07:00"

    role_map = {r["role"]: r for r in data["roles"]}
    assert role_map["draft"]["call_count"] == 2
    assert role_map["draft"]["error_call_count"] == 1
    assert role_map["draft"]["missing_token_calls"] == 1
    assert role_map["draft"]["input_tokens"] == 200
    assert role_map["card_suggest"]["call_count"] == 1

    ch_map = {c["chapter_id"]: c for c in data["chapters"]}
    assert set(ch_map.keys()) == {ch1["id"], ch2["id"]}
    assert ch_map[ch1["id"]]["error_call_count"] == 1
    assert ch_map[ch1["id"]]["last_call_at"] == "2026-12-10T10:05:00+07:00"
    assert ch_map[ch2["id"]]["call_count"] == 1

    # Không lẫn sách khác khi lọc writing_steps theo book_id
    steps_b1 = client.get(f"/api/writing_steps?book_id={b1['id']}").json()
    assert len(steps_b1) == 4
    assert all(s["book_id"] == b1["id"] for s in steps_b1)

    with closing(open_database(db_path)) as conn:
        after_changes = conn.execute("SELECT COUNT(*) FROM writing_step").fetchone()[0]
    assert after_changes == before_changes


def test_token_usage_missing_for_entire_role_and_chapter(tmp_path: Path) -> None:
    """Không có số liệu ở cả nhóm thì tổng vẫn là NULL."""
    client, db_path, _ = _make_auth_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        book = create_book(conn, title="Sách thiếu số liệu")
        chapter = create_chapter(conn, book["id"], "Bến cũ")
        for attempt in (1, 2):
            conn.execute(
                "INSERT INTO writing_step (book_id, chapter_id, role, model, input_json, "
                "output_text, input_tokens, output_tokens, reasoning_tokens, cached_input_tokens, "
                "elapsed_ms, attempt_index, error, error_kind, prompt_version, switches_json, "
                "gate_results_json, created_at) VALUES (?, ?, 'summarize', 'm', '{}', '', "
                "NULL, NULL, NULL, NULL, 500, ?, 'Quá giới hạn', 'rate_limited', '{}', "
                "'{}', '[]', '2026-12-10T10:05:00+07:00')",
                (book["id"], chapter["id"], attempt),
            )
        conn.commit()

    response = client.get(f"/api/books/{book['id']}/token_usage")
    assert response.status_code == 200
    usage = response.json()
    role, = usage["roles"]
    chapter_usage, = usage["chapters"]
    assert role["role"] == "summarize"
    assert chapter_usage["chapter_id"] == chapter["id"]
    for group in (role, chapter_usage):
        assert group["call_count"] == group["missing_token_calls"] == 2
        for key in ("input_tokens", "output_tokens", "reasoning_tokens", "cached_input_tokens"):
            assert group[key] is None


def test_context_pack_preview_sections_all_roles_and_saved_brief(tmp_path: Path) -> None:
    """Gói xem trước trả sections đủ khuôn cho 5 vai, có ca bị cắt/bỏ, dùng đúng bản giao đã lưu, chỉ đọc DB."""
    client, db_path, _ = _make_auth_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        b = create_book(conn, title="Sách gói")
        ch = create_chapter(conn, b["id"], "Chương 1")
        char = create_character(conn, b["id"], {"name": "Thành", "tier": "main"})
        c_str = f"C-{char['id']}"
        outline = _sample_outline(c_str)
        saved_brief_text = "BẢN GIAO ĐÃ LƯU ĐẶC BIỆT CHO CẢNH BẾN ĐÒ."
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, brief_text, approved_at, created_at) "
            "VALUES (?, ?, ?, ?, '2026-12-15T10:00:00+07:00', '2026-12-15T10:00:00+07:00')",
            (
                ch["id"],
                json.dumps(outline, ensure_ascii=False),
                json.dumps({"scenes": [], "used_ids": []}, ensure_ascii=False),
                saved_brief_text,
            ),
        )
        ver = save_chapter_content(conn, ch["id"], "Thành bước xuống bến đò.", source="manual")
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (ver["id"], ch["id"]))
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, location, time_of_day, present_json, created_at) "
            "VALUES (?, ?, 1, 'Bến đò', 'afternoon', ?, '2026-12-15T10:05:00+07:00')",
            (ch["id"], ver["id"], json.dumps([{"character_id": char["id"], "mode": "active"}])),
        )
        for i in range(6):
            conn.execute(
                "INSERT INTO lore_entry (book_id, title, content, always_include, deleted, deleted_with_parent) "
                "VALUES (?, ?, ?, 0, 0, 0)",
                (b["id"], f"Mục {i}", "Chi tiết sổ thiết lập dài " * 40),
            )
        conn.commit()
        total_changes_before = conn.total_changes

    for role in ("outline", "brief", "draft", "summarize", "update_state"):
        res = client.get(f"/api/chapters/{ch['id']}/context_pack?role={role}")
        assert res.status_code == 200, f"Vai {role} lỗi: {res.text}"
        pack = res.json()
        secs = pack["sections"]
        assert isinstance(secs, list) and len(secs) > 0
        for s in secs:
            assert {"label", "chars", "status", "required", "dropped_count", "text"} <= set(s.keys())
            assert s["status"] in ("sent", "trimmed", "dropped")
            assert s["chars"] == len(s["text"])
        non_empty = [s for s in secs if s["status"] in ("sent", "trimmed") and s["text"]]
        joined_len = sum(s["chars"] for s in non_empty) + 2 * max(0, len(non_empty) - 1)
        assert joined_len == pack["total_chars"]
        if role == "draft":
            brief_sec = next((s for s in secs if "bản giao" in s["label"].lower()), None)
            assert brief_sec is not None and saved_brief_text in brief_sec["text"]

    # Kiểm tra trước khi ép trần rằng gọi xem trước không đổi DB
    with closing(open_database(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM lore_entry").fetchone()[0] == 6
        assert conn.execute("SELECT COUNT(*) FROM writing_step").fetchone()[0] == 0

    # Ép trần nhỏ để có phần bị cắt/bỏ (draft lấy lore_entries có always_include = 1)
    with closing(open_database(db_path)) as conn:
        for i in range(6, 20):
            conn.execute(
                "INSERT INTO lore_entry (book_id, title, content, always_include, deleted, deleted_with_parent) "
                "VALUES (?, ?, ?, 1, 0, 0)",
                (b["id"], f"Mục {i}", "Chi tiết sổ thiết lập dài " * 80),
            )
        conn.commit()
    assert (
        client.put(
            "/api/presets",
            json={"config_json": {"context_budget_chars": {"draft": 2000, "outline": 2000}}},
        ).status_code
        == 200
    )
    draft_url = f"/api/chapters/{ch['id']}/context_pack?role=draft"
    dropped_draft = client.get(draft_url).json()
    trimmed_outline = client.get(f"/api/chapters/{ch['id']}/context_pack?role=outline").json()
    assert any(s["status"] in ("trimmed", "dropped") for s in trimmed_outline["sections"])
    dropped = next(s for s in dropped_draft["sections"] if s["label"] == "Sổ thiết lập")
    assert dropped["status"] == "dropped"
    assert dropped["dropped_count"] > 0 and dropped["text"] == ""

    # Nới trần để giữ được một số mục, nhưng không đủ cho toàn bộ sổ.
    assert client.put(
        "/api/presets", json={"config_json": {"context_budget_chars": {"draft": 15000}}}
    ).status_code == 200
    trimmed_draft = client.get(draft_url).json()
    trimmed = next(s for s in trimmed_draft["sections"] if s["label"] == "Sổ thiết lập")
    assert trimmed["status"] == "trimmed"
    assert 0 < trimmed["dropped_count"] < dropped["dropped_count"]
    assert trimmed["text"]
    with closing(open_database(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM writing_step").fetchone()[0] == 0


def test_last_activity_at_three_cases(tmp_path: Path) -> None:
    """last_activity_at đúng với 3 ca: lượt có lần gọi lỗi cuối, lượt chờ duyệt/đã duyệt, lượt mới tạo."""
    client, db_path, _ = _make_auth_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        b = create_book(conn, title="Sách giờ dừng")
        ch1 = create_chapter(conn, b["id"], "C1")
        ch2 = create_chapter(conn, b["id"], "C2")
        ch3 = create_chapter(conn, b["id"], "C3")

        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'd1', 'error', 'drafting', 'lỗi', '2026-12-10T10:00:00+07:00')",
            (ch1["id"],),
        )
        r1 = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.execute(
            "INSERT INTO writing_step (book_id, writing_run_id, chapter_id, role, model, input_json, output_text, elapsed_ms, error, error_kind, prompt_version, switches_json, gate_results_json, created_at) "
            "VALUES (?, ?, ?, 'draft', 'm', '{}', '', 1000, 'lỗi', 'stream_gap_timeout', '{}', '{}', '[]', '2026-12-10T10:45:00+07:00')",
            (b["id"], r1, ch1["id"]),
        )

        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'd2', 'error', 'drafting', 'lỗi', '2026-12-11T08:00:00+07:00')",
            (ch2["id"],),
        )
        r2 = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, '{}', '2026-12-11T09:30:00+07:00', '2026-12-11T09:00:00+07:00')",
            (ch2["id"],),
        )

        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'd3', 'outlining', '2026-12-12T14:00:00+07:00')",
            (ch3["id"],),
        )
        r3 = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.commit()

    unfinished = {r["id"]: r for r in client.get("/api/writing_runs").json()}
    assert unfinished[r1]["last_activity_at"] == "2026-12-10T10:45:00+07:00"
    assert unfinished[r2]["last_activity_at"] == "2026-12-11T09:30:00+07:00"
    assert unfinished[r3]["last_activity_at"] == "2026-12-12T14:00:00+07:00"

    assert client.get(f"/api/writing_runs/{r1}").json()["last_activity_at"] == "2026-12-10T10:45:00+07:00"
    ov = client.get(f"/api/books/{b['id']}/overview").json()
    ov_runs = {c["id"]: c["writing_run"]["last_activity_at"] for c in ov["chapters"]}
    assert ov_runs[ch1["id"]] == "2026-12-10T10:45:00+07:00"
    assert ov_runs[ch2["id"]] == "2026-12-11T09:30:00+07:00"
    assert ov_runs[ch3["id"]] == "2026-12-12T14:00:00+07:00"


def test_sse_stream_states_reconnect_reset_and_disconnect(tmp_path: Path) -> None:
    """Ba ca SSE: đủ thứ tự state từ đầu, nghe giữa chừng không thiếu chữ, reset khi gọi lại, ngắt nghe lượt vẫn xong."""
    client, db_path, _ = _make_auth_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        b = create_book(conn, title="Sách SSE")
        ch = create_chapter(conn, b["id"], "Chương 1")
        char = create_character(conn, b["id"], {"name": "Thành", "tier": "main"})
        outline = {
            **_sample_outline(f"C-{char['id']}"),
            "scenes": [
                _sample_outline(f"C-{char['id']}")["scenes"][0],
                {**_sample_outline(f"C-{char['id']}")["scenes"][0], "scene_index": 2},
            ],
        }
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-15T10:00:00+07:00', '2026-12-15T10:00:00+07:00')",
            (ch["id"], json.dumps(outline, ensure_ascii=False)),
        )
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'test sse', 'drafting', '2026-12-15T10:01:00+07:00')",
            (ch["id"],),
        )
        writing_run_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.commit()

    # Ca 1: nghe từ đầu qua đủ waiting_first -> receiving -> checking -> done
    _stream_reset(writing_run_id)

    def _producer_full() -> None:
        time.sleep(0.8)
        _stream_append(writing_run_id, "Đoạn mở đầu. ")
        time.sleep(0.5)
        _stream_append(writing_run_id, "***\nCảnh hai.")
        time.sleep(0.5)
        _stream_set_stage(writing_run_id, "checking")
        time.sleep(0.5)
        _stream_finish(writing_run_id)

    t1 = threading.Thread(target=_producer_full)
    t1.start()
    raw1 = client.get(f"/api/writing_runs/{writing_run_id}/stream").text
    t1.join(timeout=5)
    ev1 = _parse_sse_events(raw1)
    stages1 = [p["stage"] for name, p in ev1 if name == "state"]
    dedup1: list[str] = []
    for st in stages1:
        if not dedup1 or dedup1[-1] != st:
            dedup1.append(st)
    assert dedup1 == ["waiting_first", "receiving", "checking", "done"]
    text1 = "".join(p.get("text", "") for name, p in ev1 if name == "message")
    assert text1 == "Đoạn mở đầu. ***\nCảnh hai."

    # Ca 2: nghe giữa chừng -> nhận trọn phần đã có rồi phần tiếp
    _stream_reset(writing_run_id)
    _stream_append(writing_run_id, "Phần cũ. ")

    def _producer_mid() -> None:
        time.sleep(0.8)
        _stream_append(writing_run_id, "Phần mới.")
        time.sleep(0.5)
        _stream_finish(writing_run_id)

    t2 = threading.Thread(target=_producer_mid)
    t2.start()
    raw2 = client.get(f"/api/writing_runs/{writing_run_id}/stream").text
    t2.join(timeout=5)
    ev2 = _parse_sse_events(raw2)
    text2 = "".join(p.get("text", "") for name, p in ev2 if name == "message")
    assert text2 == "Phần cũ. Phần mới."

    # Ca 3: gọi lại giữa chừng -> phát reset và chữ sau đúng chữ lần gọi mới
    _stream_reset(writing_run_id)
    _stream_append(writing_run_id, "Bản hỏng.")

    def _producer_reset() -> None:
        time.sleep(0.8)
        _stream_reset(writing_run_id)
        _stream_append(writing_run_id, "Bản gọi lại đúng.")
        time.sleep(0.5)
        _stream_finish(writing_run_id)

    t3 = threading.Thread(target=_producer_reset)
    t3.start()
    raw3 = client.get(f"/api/writing_runs/{writing_run_id}/stream").text
    t3.join(timeout=5)
    ev3 = _parse_sse_events(raw3)
    assert any(name == "reset" for name, _ in ev3)
    after_reset = ""
    seen_reset = False
    for name, p in ev3:
        if name == "reset":
            seen_reset = True
            after_reset = ""
        elif seen_reset and name == "message":
            after_reset += p.get("text", "")
    assert after_reset == "Bản gọi lại đúng."

    # Ca 4: ngắt nghe giữa chừng -> lượt viết thật vẫn chạy tới xong
    cfg_path = tmp_path / "config.toml"
    cfg = _make_config(cfg_path)
    db2_path = tmp_path / "disconnect.db"

    def _slow_ai_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        sys_txt = " ".join(str(m.get("content", "")) for m in body.get("messages", []))
        if "bản giao" not in sys_txt.lower() and "lập dàn ý" in sys_txt.lower():
            return _sse_json_response(json.dumps(_sample_outline(f"C-{char_id_holder[0]}"), ensure_ascii=False))
        time.sleep(0.25)
        return _sse_json_response(
            "Thuyền nan rời bến trong buổi chiều gió nhẹ. Nước sông cuộn qua mũi đò rồi lắng xuống."
        )

    char_id_holder = [1]
    transport = httpx.MockTransport(_slow_ai_handler)
    with closing(open_database(db2_path)) as conn:
        b = create_book(conn, title="Sách ngắt nghe")
        ch = create_chapter(conn, b["id"], "Chương 1")
        char = create_character(conn, b["id"], {"name": "Thành", "tier": "main"})
        char_id_holder[0] = int(char["id"])
        run_obj = create_writing_run(conn, ch["id"], "Viết cảnh bến đò.", config=cfg, transport=transport)
        run_id_2 = int(run_obj["id"])
        conn.execute(
            "UPDATE writing_run SET status = 'awaiting_outline_approval', failed_status = NULL, error = '' WHERE id = ?",
            (run_id_2,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO preset (book_id, config_json) "
            "VALUES (?, ?)",
            (
                b["id"],
                json.dumps(
                    {
                        "brief_enabled": False,
                        "auto_refine": False,
                        "update_state_enabled": False,
                    }
                ),
            ),
        )
        conn.commit()

    def _run_approve() -> None:
        with closing(open_database(db2_path)) as c_bg:
            approve_outline(
                c_bg,
                run_id_2,
                _sample_outline(f"C-{char['id']}"),
                config=cfg,
                transport=transport,
            )

    def _run_approve_safe() -> None:
        try:
            _run_approve()
        except Exception as exc:
            worker_errors.append(exc)

    # Giả lập người nghe đóng kết nối ngay sau khi mở (tạo app trước khi chạy worker để không kích hoạt recover_writing_runs)
    app_disc = create_app(db2_path, config_path=cfg_path)
    with closing(open_database(db2_path)) as c_tok:
        session_tok = create_login_session(c_tok)
    worker_errors: list[Exception] = []
    worker = threading.Thread(target=_run_approve_safe)
    worker.start()
    time.sleep(0.05)
    disc_client = TestClient(app_disc)
    disc_client.cookies.set("novelapp_session", session_tok)
    async def _touch_and_disconnect():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_disc),
            base_url="http://testserver",
            cookies={"novelapp_session": session_tok},
        ) as ac:
            async with ac.stream("GET", f"/api/writing_runs/{run_id_2}/stream") as resp:
                assert resp.status_code == 200
                # Đóng ngay sau byte đầu
                async for _line in resp.aiter_lines():
                    break
    asyncio.run(_touch_and_disconnect())
    worker.join(timeout=10)
    assert not worker_errors, f"Lỗi worker: {worker_errors}"

    with closing(open_database(db2_path)) as c_chk:
        run_row = c_chk.execute(
            "SELECT status, error, draft_chapter_version_id FROM writing_run WHERE id = ?",
            (run_id_2,),
        ).fetchone()
        chap_row = c_chk.execute(
            "SELECT current_chapter_version_id FROM chapter WHERE id = ?",
            (ch["id"],),
        ).fetchone()
        assert chap_row["current_chapter_version_id"] is not None, f"run={dict(run_row)}"
        ver_row = c_chk.execute(
            "SELECT content FROM chapter_version WHERE id = ?",
            (chap_row["current_chapter_version_id"],),
        ).fetchone()
        assert "Thuyền nan rời bến" in str(ver_row["content"])
