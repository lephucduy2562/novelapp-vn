"""Kiểm thử bảng finding, phát hiện T1 trong summarize, API findings, trang Kiểm tra và current_fields."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
from typing import Any
import unicodedata

from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import save_config
from app.main import create_app
from app.pipeline import summarize as summarize_mod
from app.pipeline.summarize import apply_summary
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    create_finding,
    delete_book,
    list_findings,
    open_database,
    purge_book,
    purge_chapter,
    replace_findings,
    save_chapter_content,
    update_finding_status,
)
from app.world import create_character

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_ai_config() -> dict[str, Any]:
    return {
        "connection": {
            "first_token_timeout_s": 10,
            "stream_gap_timeout_s": 5,
            "retry_count": 0,
        },
        "defaults": {
            "chat_model": "model-chuan",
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
            {"name": "model-chuan", "provider": "mock", "max_output_tokens": 4096},
        ],
    }


def _make_card_suggest_transport(
    payload: dict[str, Any],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        recorded.append(json.loads(request.read().decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "model": "model-chuan",
                "choices": [
                    {
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _seed_approved_plan(
    conn: sqlite3.Connection,
    chapter_id: int,
    *,
    gap_days: int = 0,
    certainty: str = "exact",
    scenes: list[dict[str, Any]],
) -> None:
    outline = {
        "chapter_goal": "Kiểm tra đối chiếu ngày truyện",
        "time_plan": {"gap_days": gap_days, "certainty": certainty, "note": ""},
        "scenes": scenes,
        "ends_on": {"kind": "lửng", "text": "Cửa khép lại."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }
    conn.execute(
        "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
        "VALUES (?, ?, '2026-11-16T08:00:00Z', '2026-11-16T08:00:00Z') "
        "ON CONFLICT(chapter_id) DO UPDATE SET "
        "outline_json = excluded.outline_json, approved_at = excluded.approved_at",
        (chapter_id, json.dumps(outline, ensure_ascii=False)),
    )
    conn.commit()


def _make_plan_scene(
    scene_index: int,
    day_offset: int,
    *,
    flashback_day: int | None = None,
    time_of_day: str = "morning",
    pov: str = "C-1",
) -> dict[str, Any]:
    return {
        "scene_index": scene_index,
        "day_offset": day_offset,
        "flashback_day": flashback_day,
        "time_of_day": time_of_day,
        "location": "Nhà gỗ",
        "pov": pov,
        "present": [pov],
        "purpose": "Mục đích cảnh",
        "beats": [
            {
                "text": "Nhịp 1",
                "actors": [pov],
                "because": "",
                "turn": "Mở cảnh",
                "threads": [],
                "debt_actions": [],
                "reveals": [],
                "relies_on": [],
            }
        ],
    }


def _make_summary_payload(
    char_ref: str,
    scenes: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "scenes": scenes,
        "events": [],
        "chapter_summary": "Tóm tắt chương thử nghiệm.",
        "one_line": "Một dòng tóm tắt.",
        "new_names": [],
        "ends_at": {"location": "Nhà gỗ", "hanging": "Chưa biết chuyện gì tiếp theo."},
    }


def _make_summary_scene(
    scene_index: int,
    char_ref: str,
    *,
    text: str,
    anchor: str = "previous_scene",
    offset_days: int = 0,
    certainty: str = "exact",
    time_of_day: str = "morning",
) -> dict[str, Any]:
    return {
        "scene_index": scene_index,
        "location": "Nhà gỗ",
        "time_of_day": time_of_day,
        "time_expr": {
            "text": text,
            "anchor": anchor,
            "offset_days": offset_days,
            "certainty": certainty,
        },
        "present": [{"character": char_ref, "mode": "active"}],
        "summary": f"Tóm tắt cảnh {scene_index}.",
    }


def test_finding_a_migration_018_from_v17_and_check_constraints(tmp_path: Path):
    """(a) DB bản 17 có dữ liệu nâng lên bản mới nhất có bảng finding đủ 11 cột; CHECK severity/status hoạt động."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    real_mig_dir = storage_dir / "migrations"
    migs_v17 = tmp_path / "migs_v17"
    migs_v17.mkdir()
    for mig in sorted(real_mig_dir.glob("*.sql")):
        ver = int(mig.name.split("_", 1)[0])
        if ver <= 17:
            (migs_v17 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v17.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v17) == 17

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v17', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_chap = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương v17', 0)",
        (book["id"],),
    )
    chap = {"id": int(cur_chap.lastrowid)}
    raw.commit()
    ver = save_chapter_content(raw, chap["id"], "Nội dung chương ở v17.")
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        cols = [row[1] for row in conn.execute("PRAGMA table_info(finding)").fetchall()]
        assert cols == [
            "id",
            "chapter_version_id",
            "source",
            "rule_id",
            "severity",
            "start_offset",
            "end_offset",
            "excerpt",
            "advice",
            "status",
            "error_code",
        ]
        reloaded_ver = conn.execute(
            "SELECT content FROM chapter_version WHERE id = ?",
            (ver["id"],),
        ).fetchone()
        assert reloaded_ver is not None
        assert reloaded_ver["content"] == "Nội dung chương ở v17."

        # source không CHECK (cho phép giá trị tương lai như 'state'), nhưng severity/status có CHECK
        conn.execute(
            "INSERT INTO finding (chapter_version_id, source, severity, status) "
            "VALUES (?, 'state', 'observe', 'open')",
            (ver["id"],),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO finding (chapter_version_id, source, severity, status) "
                "VALUES (?, 'rule', 'critical', 'open')",
                (ver["id"],),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO finding (chapter_version_id, source, severity, status) "
                "VALUES (?, 'rule', 'block', 'closed')",
                (ver["id"],),
            )
    finally:
        conn.close()


def test_finding_b_create_finding_and_validation_errors(tmp_path: Path):
    """(b) create_finding ghi đủ 10 cột, status='open'; các đầu vào sai đều báo ValueError."""
    conn = open_database(tmp_path / "b.db")
    try:
        book = create_book(conn, "Sách B")
        chap = create_chapter(conn, book["id"], "Chương 1")
        ver = save_chapter_content(conn, chap["id"], "Sáng hôm sau trời mưa.")

        created = create_finding(
            conn,
            ver["id"],
            {
                "source": "rule",
                "rule_id": "R1",
                "severity": "block",
                "start_offset": 0,
                "end_offset": 12,
                "excerpt": "Sáng hôm sau",
                "advice": "Kiểm tra lại câu này.",
            },
        )
        assert set(created.keys()) == {
            "id",
            "chapter_version_id",
            "source",
            "rule_id",
            "error_code",
            "severity",
            "start_offset",
            "end_offset",
            "excerpt",
            "advice",
            "status",
        }
        assert created["chapter_version_id"] == ver["id"]
        assert created["status"] == "open"
        assert created["rule_id"] == "R1"
        assert created["start_offset"] == 0
        assert created["end_offset"] == 12

        # Phiên bản không có -> ValueError
        with pytest.raises(ValueError):
            create_finding(
                conn,
                999999,
                {"source": "rule", "severity": "block"},
            )

        # source lạ -> ValueError
        with pytest.raises(ValueError):
            create_finding(
                conn,
                ver["id"],
                {"source": "unknown_source", "severity": "block"},
            )

        # severity lạ -> ValueError
        with pytest.raises(ValueError):
            create_finding(
                conn,
                ver["id"],
                {"source": "rule", "severity": "high"},
            )

        # vị trí âm -> ValueError
        with pytest.raises(ValueError):
            create_finding(
                conn,
                ver["id"],
                {"source": "rule", "severity": "observe", "start_offset": -1},
            )
        with pytest.raises(ValueError):
            create_finding(
                conn,
                ver["id"],
                {"source": "rule", "severity": "observe", "end_offset": -2},
            )

        # end_offset < start_offset -> ValueError
        with pytest.raises(ValueError):
            create_finding(
                conn,
                ver["id"],
                {
                    "source": "rule",
                    "severity": "observe",
                    "start_offset": 10,
                    "end_offset": 5,
                },
            )

        # không nhận status
        with pytest.raises(ValueError):
            create_finding(
                conn,
                ver["id"],
                {"source": "rule", "severity": "observe", "status": "resolved"},
            )
    finally:
        conn.close()


def test_finding_c_update_status_and_list_order_and_filter(tmp_path: Path):
    """(c) update_finding_status qua lại open/resolved/dismissed; list_findings lọc và xếp đúng mức."""
    conn = open_database(tmp_path / "c.db")
    try:
        book = create_book(conn, "Sách C")
        chap = create_chapter(conn, book["id"], "Chương 1")
        ver = save_chapter_content(conn, chap["id"], "Nội dung")

        f_suggest = create_finding(
            conn,
            ver["id"],
            {"source": "brief", "rule_id": None, "severity": "suggest", "advice": "Gợi ý 1"},
        )
        f_observe_1 = create_finding(
            conn,
            ver["id"],
            {"source": "timeline", "rule_id": "T1", "severity": "observe", "advice": "Nên xem 1"},
        )
        f_block = create_finding(
            conn,
            ver["id"],
            {"source": "rule", "rule_id": "R1", "severity": "block", "advice": "Phải sửa 1"},
        )
        f_observe_2 = create_finding(
            conn,
            ver["id"],
            {"source": "address", "rule_id": None, "severity": "observe", "advice": "Nên xem 2"},
        )

        all_items = list_findings(conn, chap["id"])
        assert [item["id"] for item in all_items] == [
            f_block["id"],
            f_observe_1["id"],
            f_observe_2["id"],
            f_suggest["id"],
        ]

        res1 = update_finding_status(conn, f_observe_1["id"], "resolved")
        assert res1["status"] == "resolved"
        res2 = update_finding_status(conn, f_suggest["id"], "dismissed")
        assert res2["status"] == "dismissed"

        assert [i["id"] for i in list_findings(conn, chap["id"], status="open")] == [
            f_block["id"],
            f_observe_2["id"],
        ]
        assert [i["id"] for i in list_findings(conn, chap["id"], status="resolved")] == [
            f_observe_1["id"]
        ]
        assert [i["id"] for i in list_findings(conn, chap["id"], status="dismissed")] == [
            f_suggest["id"]
        ]

        # Mở lại
        reopened = update_finding_status(conn, f_observe_1["id"], "open")
        assert reopened["status"] == "open"
        assert [i["id"] for i in list_findings(conn, chap["id"], status="open")] == [
            f_block["id"],
            f_observe_1["id"],
            f_observe_2["id"],
        ]

        # Lỗi status lạ / id không có -> ValueError
        with pytest.raises(ValueError):
            update_finding_status(conn, f_block["id"], "archived")
        with pytest.raises(ValueError):
            update_finding_status(conn, 999999, "resolved")
        with pytest.raises(ValueError):
            list_findings(conn, chap["id"], status="invalid")
    finally:
        conn.close()


def test_finding_d_current_version_only_and_keeps_old_version_rows(tmp_path: Path):
    """(d) list_findings chỉ trả phiên bản hiện hành; bản cũ vẫn giữ trong DB; chưa có bản -> []."""
    conn = open_database(tmp_path / "d.db")
    try:
        book = create_book(conn, "Sách D")
        chap_empty = create_chapter(conn, book["id"], "Chương trống")
        assert list_findings(conn, chap_empty["id"]) == []

        chap = create_chapter(conn, book["id"], "Chương 1")
        v1 = save_chapter_content(conn, chap["id"], "Bản 1")
        f_v1 = create_finding(
            conn, v1["id"], {"source": "rule", "severity": "block", "advice": "Ở bản 1"}
        )

        v2 = save_chapter_content(conn, chap["id"], "Bản 2")
        assert list_findings(conn, chap["id"]) == []

        f_v2 = create_finding(
            conn, v2["id"], {"source": "rule", "severity": "observe", "advice": "Ở bản 2"}
        )
        assert [item["id"] for item in list_findings(conn, chap["id"])] == [f_v2["id"]]

        # Hàng bản cũ vẫn nằm nguyên trong DB
        old_row = conn.execute(
            "SELECT id, chapter_version_id FROM finding WHERE id = ?",
            (f_v1["id"],),
        ).fetchone()
        assert old_row is not None
        assert old_row["chapter_version_id"] == v1["id"]

        # Chương không có hoặc đã xóa mềm -> ValueError
        with pytest.raises(ValueError):
            list_findings(conn, 999999)
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (chap["id"],))
        conn.commit()
        with pytest.raises(ValueError):
            list_findings(conn, chap["id"])
    finally:
        conn.close()


def test_finding_e_timeline_t1_positive_and_keeps_plan_days_in_scenes(tmp_path: Path):
    """(e) Ca dương T1: lệch ngày dàn ý vs chữ gợi ra -> 1 phát hiện T1, scene giữ ngày dàn ý."""
    conn = open_database(tmp_path / "e.db")
    try:
        book = create_book(conn, "Sách E")
        ch1 = create_chapter(conn, book["id"], "Chương 1")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        c_ref = f"C-{lan['id']}"

        long_time_expr = "Ba ngày nữa là hội làng"
        content = f"Cảnh 1 mở đầu yên bình. Cảnh 2: {long_time_expr}, Lan bước ra sân."
        v1 = save_chapter_content(conn, ch1["id"], content)

        _seed_approved_plan(
            conn,
            ch1["id"],
            gap_days=0,
            certainty="exact",
            scenes=[
                _make_plan_scene(1, 0, pov=c_ref),
                _make_plan_scene(2, 1, pov=c_ref),
            ],
        )

        summary = _make_summary_payload(
            c_ref,
            [
                _make_summary_scene(
                    1,
                    c_ref,
                    text="Buổi sáng đầu tiên",
                    anchor="previous_scene",
                    offset_days=0,
                    certainty="exact",
                ),
                _make_summary_scene(
                    2,
                    c_ref,
                    text=f"  {long_time_expr}  ",
                    anchor="previous_scene",
                    offset_days=0,
                    certainty="exact",
                ),
            ],
        )

        apply_summary(conn, ch1["id"], v1["id"], summary)

        # Ngày lưu ở scene vẫn theo dàn ý (1 và 2)
        scene_days = conn.execute(
            "SELECT scene_index, story_day FROM scene WHERE chapter_version_id = ? ORDER BY scene_index",
            (v1["id"],),
        ).fetchall()
        assert [(r["scene_index"], r["story_day"]) for r in scene_days] == [(1, 1), (2, 2)]

        findings = list_findings(conn, ch1["id"])
        assert len(findings) == 1
        f = findings[0]
        assert f["source"] == "timeline"
        assert f["rule_id"] == "T1"
        assert f["severity"] == "observe"
        assert f["status"] == "open"
        assert f["excerpt"] == long_time_expr
        expected_start = content.find(long_time_expr)
        assert f["start_offset"] == expected_start
        assert f["end_offset"] == expected_start + len(long_time_expr)
        assert f["advice"] == (
            "Ngày theo dàn ý khác ngày chữ trong chương gợi ra: "
            "cảnh 2: dàn ý ngày 2, chữ gợi ra ngày 1. "
            "App giữ ngày theo dàn ý; xem lại câu chỉ thời gian trong chương."
        )

        # Kiểm thêm chuỗi "cảnh liền trước" dùng ngày theo chữ (không dùng ngày dàn ý) + cắt 200 ký tự + không tìm thấy offset
        long_text_250 = "Chiều hôm đó " + ("a" * 240)
        summary_multi = _make_summary_payload(
            c_ref,
            [
                _make_summary_scene(
                    1,
                    c_ref,
                    text=unicodedata.normalize("NFD", f"  {long_text_250}  "),
                    anchor="previous_scene",
                    offset_days=2,  # chữ gợi ngày 3, dàn ý ngày 1
                    certainty="exact",
                ),
                _make_summary_scene(
                    2,
                    c_ref,
                    text="cùng buổi chiều",
                    anchor="previous_scene",
                    offset_days=0,  # dựa trên ngày theo chữ của cảnh 1 (ngày 3), dàn ý ngày 2 -> vẫn lệch!
                    certainty="exact",
                ),
            ],
        )
        apply_summary(conn, ch1["id"], v1["id"], summary_multi)
        findings_multi = list_findings(conn, ch1["id"])
        assert len(findings_multi) == 1
        fm = findings_multi[0]
        assert len(fm["excerpt"]) == 200
        assert fm["excerpt"] == unicodedata.normalize("NFC", long_text_250)[:200]
        assert fm["start_offset"] is None
        assert fm["end_offset"] is None
        assert (
            "cảnh 1: dàn ý ngày 1, chữ gợi ra ngày 3; cảnh 2: dàn ý ngày 2, chữ gợi ra ngày 3"
            in fm["advice"]
        )
    finally:
        conn.close()


def test_finding_f_timeline_t1_negative_cases(tmp_path: Path):
    """(f) Ca âm: khớp dàn ý, certainty='unknown', hoặc hồi tưởng theo dàn ý -> không ghi T1."""
    conn = open_database(tmp_path / "f.db")
    try:
        book = create_book(conn, "Sách F")
        ch1 = create_chapter(conn, book["id"], "Chương 1")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        c_ref = f"C-{lan['id']}"
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")

        _seed_approved_plan(
            conn,
            ch1["id"],
            gap_days=0,
            certainty="exact",
            scenes=[
                _make_plan_scene(1, 0, pov=c_ref),
                _make_plan_scene(2, 1, pov=c_ref),
                _make_plan_scene(3, 1, flashback_day=1, pov=c_ref),
            ],
        )

        # Cảnh 1 khớp (ngày 1); cảnh 2 unknown (bỏ qua không so); cảnh 3 hồi tưởng theo dàn ý (bỏ qua không so)
        summary = _make_summary_payload(
            c_ref,
            [
                _make_summary_scene(1, c_ref, text="Sáng hôm nay", anchor="previous_scene", offset_days=0, certainty="exact"),
                _make_summary_scene(2, c_ref, text="Không rõ ngày nào", anchor="previous_scene", offset_days=0, certainty="unknown"),
                _make_summary_scene(3, c_ref, text="Năm năm sau", anchor="previous_chapter", offset_days=10, certainty="exact"),
            ],
        )
        apply_summary(conn, ch1["id"], v1["id"], summary)
        assert list_findings(conn, ch1["id"]) == []

        # Cảnh 2 khớp hoàn toàn (offset_days=1 -> ngày 2)
        summary_match = _make_summary_payload(
            c_ref,
            [
                _make_summary_scene(1, c_ref, text="Sáng nay", anchor="previous_scene", offset_days=0, certainty="exact"),
                _make_summary_scene(2, c_ref, text="Hôm sau", anchor="previous_scene", offset_days=1, certainty="exact"),
                _make_summary_scene(3, c_ref, text="Ký ức xưa", anchor="previous_scene", offset_days=5, certainty="exact"),
            ],
        )
        apply_summary(conn, ch1["id"], v1["id"], summary_match)
        assert list_findings(conn, ch1["id"]) == []
    finally:
        conn.close()


def test_finding_g_rerun_replaces_only_timeline_keeps_other_sources(tmp_path: Path):
    """(g) Chạy lại không nhân đôi T1; lần 3 khớp thì xóa T1; nguồn 'rule' cùng phiên bản còn nguyên."""
    conn = open_database(tmp_path / "g.db")
    try:
        book = create_book(conn, "Sách G")
        ch1 = create_chapter(conn, book["id"], "Chương 1")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        c_ref = f"C-{lan['id']}"
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")

        manual_rule = create_finding(
            conn,
            v1["id"],
            {"source": "rule", "rule_id": "CONV001", "severity": "block", "advice": "Lỗi câu chữ"},
        )

        _seed_approved_plan(
            conn,
            ch1["id"],
            scenes=[_make_plan_scene(1, 0, pov=c_ref), _make_plan_scene(2, 1, pov=c_ref)],
        )

        mismatch_summary = _make_summary_payload(
            c_ref,
            [
                _make_summary_scene(1, c_ref, text="Ngày 1", anchor="previous_scene", offset_days=0),
                _make_summary_scene(2, c_ref, text="Vẫn ngày 1", anchor="previous_scene", offset_days=0),
            ],
        )
        apply_summary(conn, ch1["id"], v1["id"], mismatch_summary)
        apply_summary(conn, ch1["id"], v1["id"], mismatch_summary)

        after_two = list_findings(conn, ch1["id"])
        assert [f["source"] for f in after_two] == ["rule", "timeline"]
        assert after_two[0]["id"] == manual_rule["id"]

        # Lần 3: biên niên khớp -> xóa T1, giữ rule
        matching_summary = _make_summary_payload(
            c_ref,
            [
                _make_summary_scene(1, c_ref, text="Ngày 1", anchor="previous_scene", offset_days=0),
                _make_summary_scene(2, c_ref, text="Ngày hôm sau", anchor="previous_scene", offset_days=1),
            ],
        )
        apply_summary(conn, ch1["id"], v1["id"], matching_summary)
        after_three = list_findings(conn, ch1["id"])
        assert len(after_three) == 1
        assert after_three[0]["id"] == manual_rule["id"]
    finally:
        conn.close()


def test_finding_h_apply_summary_rollback_reverts_timeline_finding(
    tmp_path: Path, monkeypatch
):
    """(h) Ép lỗi sau khi replace_findings ghi phát hiện -> rollback cả phát hiện lẫn cảnh."""
    conn = open_database(tmp_path / "h.db")
    try:
        book = create_book(conn, "Sách H")
        ch1 = create_chapter(conn, book["id"], "Chương 1")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        c_ref = f"C-{lan['id']}"
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")

        _seed_approved_plan(
            conn,
            ch1["id"],
            scenes=[_make_plan_scene(1, 0, pov=c_ref), _make_plan_scene(2, 1, pov=c_ref)],
        )
        mismatch_summary = _make_summary_payload(
            c_ref,
            [
                _make_summary_scene(1, c_ref, text="Ngày 1", anchor="previous_scene", offset_days=0),
                _make_summary_scene(2, c_ref, text="Vẫn ngày 1", anchor="previous_scene", offset_days=0),
            ],
        )

        real_replace = summarize_mod.replace_findings

        def _fail_after_replace(*args, **kwargs):
            res = real_replace(*args, **kwargs)
            assert conn.execute("SELECT COUNT(*) FROM finding").fetchone()[0] == 1
            raise RuntimeError("Lỗi ép sau replace_findings")

        monkeypatch.setattr(summarize_mod, "replace_findings", _fail_after_replace)
        with pytest.raises(RuntimeError, match="Lỗi ép sau replace_findings"):
            apply_summary(conn, ch1["id"], v1["id"], mismatch_summary)

        assert conn.execute("SELECT COUNT(*) FROM finding").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM scene").fetchone()[0] == 0
    finally:
        conn.close()


def test_finding_i_no_plan_or_scene_count_mismatch_clears_t1(tmp_path: Path):
    """(i) Không dàn ý đã duyệt hoặc số cảnh lệch -> không có T1 (và xóa T1 cũ nếu có)."""
    conn = open_database(tmp_path / "i.db")
    try:
        book = create_book(conn, "Sách I")
        ch1 = create_chapter(conn, book["id"], "Chương 1")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        c_ref = f"C-{lan['id']}"
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")

        # Tạo sẵn 1 phát hiện timeline cũ trên v1 để kiểm tra cũng bị dọn
        create_finding(
            conn,
            v1["id"],
            {"source": "timeline", "rule_id": "T1", "severity": "observe", "advice": "Cũ"},
        )

        # 1. Không có dàn ý đã duyệt -> tính ngày từ time_expr, không có T1
        summary_no_plan = _make_summary_payload(
            c_ref,
            [
                _make_summary_scene(1, c_ref, text="Mở đầu", anchor="previous_scene", offset_days=0),
                _make_summary_scene(2, c_ref, text="Ba hôm sau", anchor="previous_scene", offset_days=3),
            ],
        )
        apply_summary(conn, ch1["id"], v1["id"], summary_no_plan)
        assert list_findings(conn, ch1["id"]) == []
        days = conn.execute(
            "SELECT story_day FROM scene WHERE chapter_version_id = ? ORDER BY scene_index",
            (v1["id"],),
        ).fetchall()
        assert [r["story_day"] for r in days] == [1, 4]

        # 2. Có dàn ý 1 cảnh nhưng biên niên 2 cảnh (lệch số cảnh) -> không so, không T1
        _seed_approved_plan(
            conn,
            ch1["id"],
            scenes=[_make_plan_scene(1, 0, pov=c_ref)],
        )
        create_finding(
            conn,
            v1["id"],
            {"source": "timeline", "rule_id": "T1", "severity": "observe", "advice": "Cũ 2"},
        )
        apply_summary(conn, ch1["id"], v1["id"], summary_no_plan)
        assert list_findings(conn, ch1["id"]) == []
    finally:
        conn.close()


def test_finding_j_purge_chapter_and_purge_book_and_soft_delete(tmp_path: Path):
    """(j) purge_chapter và purge_book xóa hết finding; delete_chapter không xóa."""
    conn = open_database(tmp_path / "j.db")
    try:
        book1 = create_book(conn, "Sách 1")
        ch1 = create_chapter(conn, book1["id"], "Chương 1")
        ch2 = create_chapter(conn, book1["id"], "Chương 2")
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung 1")
        v2 = save_chapter_content(conn, ch2["id"], "Nội dung 2")

        create_finding(conn, v1["id"], {"source": "rule", "severity": "block", "advice": "F1"})
        create_finding(conn, v2["id"], {"source": "rule", "severity": "observe", "advice": "F2"})

        # Xóa mềm kiểu cũ (deleted = 1) không xóa finding
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch1["id"],))
        conn.commit()
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM finding WHERE chapter_version_id = ?",
                (v1["id"],),
            ).fetchone()[0]
            == 1
        )

        # purge_chapter xóa hết finding của ch1, giữ ch2
        purge_chapter(conn, ch1["id"])
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM finding WHERE chapter_version_id = ?",
                (v1["id"],),
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM finding WHERE chapter_version_id = ?",
                (v2["id"],),
            ).fetchone()[0]
            == 1
        )

        # purge_book xóa hết finding của cả sách
        delete_book(conn, book1["id"])
        purge_book(conn, book1["id"])
        assert conn.execute("SELECT COUNT(*) FROM finding").fetchone()[0] == 0
    finally:
        conn.close()


def test_finding_k_l_api_endpoints_and_current_fields_fallback(tmp_path: Path):
    """(k, l) API GET/PUT findings (401/200/400/404) và POST card_suggest current_fields / fallback notes."""
    db_path = tmp_path / "api_finding.db"
    cfg_path = tmp_path / "config.toml"
    app = create_app(db_path, config_path=cfg_path)
    client = TestClient(app)

    # Chưa đăng nhập -> 401
    assert client.get("/api/chapters/1/findings").status_code == 401
    assert client.put("/api/findings/1", json={"status": "resolved"}).status_code == 401

    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204

    book = client.post("/api/books", json={"title": "Sách API"}).json()
    chap = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
    ver = client.post(
        f"/api/chapters/{chap['id']}/chapter_versions",
        json={"content": "Đoạn văn có lỗi.\nĐoạn hai."},
    ).json()

    conn = open_database(db_path)
    try:
        from app.storage import replace_findings

        for _src in ("rule", "address", "repetition"):
            replace_findings(conn, ver["id"], _src, [])
        conn.commit()
        f1 = create_finding(
            conn,
            ver["id"],
            {
                "source": "timeline",
                "rule_id": "T1",
                "severity": "observe",
                "excerpt": "Đoạn văn có lỗi.",
                "advice": "Xem lại câu này.",
            },
        )
        f2 = create_finding(
            conn,
            ver["id"],
            {
                "source": "rule",
                "rule_id": "R1",
                "severity": "block",
                "advice": "Phải sửa ngay.",
            },
        )
    finally:
        conn.close()

    # GET tất cả -> đúng thứ tự block trước, observe sau
    r_list = client.get(f"/api/chapters/{chap['id']}/findings")
    assert r_list.status_code == 200
    items = r_list.json()
    assert [x["id"] for x in items] == [f2["id"], f1["id"]]

    # PUT đổi trạng thái
    r_put = client.put(f"/api/findings/{f1['id']}", json={"status": "resolved"})
    assert r_put.status_code == 200
    assert r_put.json()["status"] == "resolved"

    # GET lọc status
    r_open = client.get(f"/api/chapters/{chap['id']}/findings?status=open")
    assert r_open.status_code == 200
    assert [x["id"] for x in r_open.json()] == [f2["id"]]

    r_res = client.get(f"/api/chapters/{chap['id']}/findings?status=resolved")
    assert r_res.status_code == 200
    assert [x["id"] for x in r_res.json()] == [f1["id"]]

    # Mở lại -> open
    r_reopen = client.put(f"/api/findings/{f1['id']}", json={"status": "open"})
    assert r_reopen.status_code == 200
    assert r_reopen.json()["status"] == "open"

    # 400 status sai & 404 không có
    assert client.get(f"/api/chapters/{chap['id']}/findings?status=sai").status_code == 400
    assert client.get("/api/chapters/999999/findings").status_code == 404
    assert client.put(f"/api/findings/{f1['id']}", json={"status": "sai"}).status_code == 400
    assert client.put(f"/api/findings/{f1['id']}", json={}).status_code == 400
    assert client.put("/api/findings/999999", json={"status": "resolved"}).status_code == 404

    # Chương xóa mềm -> 404
    assert client.delete(f"/api/chapters/{chap['id']}").status_code == 204
    assert client.get(f"/api/chapters/{chap['id']}/findings").status_code == 404

    # (l) current_fields hợp lệ vs khóa cũ notes bị từ chối với 400
    save_config(_make_ai_config(), cfg_path)
    ch = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Minh", "tier": "main"},
    ).json()

    ai_reply = {
        "routed": [],
        "filtered": [],
        "similar_to": [],
        "options": [
            {"summary": "Hướng 1", "fields": {"identity": "Thợ rèn làng bên"}},
            {"summary": "Hướng 2", "fields": {"identity": "Thợ rèn ẩn danh"}},
            {"summary": "Hướng 3", "fields": {"identity": "Thợ rèn giữ sổ"}},
        ],
        "thin": {"identity": "Thợ rèn"},
    }
    t1, rec1 = _make_card_suggest_transport(ai_reply)
    app.state.ai_transport = t1
    r_cf = client.post(
        f"/api/characters/{ch['id']}/card_suggest",
        json={"current_fields": {"inner_nature": "Tìm lại thanh kiếm cũ"}},
    )
    assert r_cf.status_code == 200
    assert r_cf.json()["options"][0]["fields"]["identity"] == "Thợ rèn làng bên"
    assert rec1[0]["messages"][0]["role"] == "system"
    assert "Tìm lại thanh kiếm cũ" in rec1[0]["messages"][1]["content"]

    t2, rec2 = _make_card_suggest_transport(ai_reply)
    app.state.ai_transport = t2
    r_old_notes = client.post(
        f"/api/characters/{ch['id']}/card_suggest",
        json={"notes": {"inner_nature": "Khóa cũ không còn dùng"}},
    )
    assert r_old_notes.status_code == 400
    assert "notes" in r_old_notes.json()["detail"]
    assert len(rec2) == 0


def test_finding_ui_wiring_css_safety_and_current_fields():
    """Kiểm tra tĩnh P5 & P6: findings.js, app.js, editor.js, index.html, app.css, characters.js."""
    findings_js = (_REPO_ROOT / "web" / "js" / "findings.js").read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
        assert forbidden not in findings_js
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", findings_js)
    ui_text_js = (_REPO_ROOT / "web" / "js" / "ui_text.js").read_text(encoding="utf-8")
    combined_ui = findings_js + "\n" + ui_text_js
    for expected in (
        "Ưu tiên sửa",
        "Nên xem",
        "Gợi ý",
        "Phát hiện",
        "Sổ đã đổi",
        "Chờ duyệt",
        "So hai bản",
        "Bỏ qua",
        "Mở lại",
        "Về trang viết",
        "Không còn chỗ nào cần xem",
        "Chương này chưa làm sổ đổi gì.",
        "Không còn mục nào chờ duyệt ở chương {n}.",
        "Chưa cập nhật sổ cho chương này.",
    ):
        assert expected in combined_ui, f"Thiếu chuỗi {expected!r}"

    app_js = (_REPO_ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert r"/^#\/chapters\/(\d+)\/findings(?:\/(findings|pending|ledger_changes|compare)(?:\/(\d+))?)?$/" in app_js
    assert "renderFindingsScreen" in app_js

    editor_js = (_REPO_ROOT / "web" / "js" / "editor.js").read_text(encoding="utf-8")
    assert "Kiểm tra" in editor_js
    assert "#/chapters/${chapterId}/findings" in editor_js

    from html.parser import HTMLParser
    from urllib.parse import parse_qs, urlsplit

    class _ScriptTagParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.scripts: list[dict[str, str | None]] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag.lower() == "script":
                self.scripts.append({k.lower(): v for k, v in attrs})

    index_html = (_REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
    parser = _ScriptTagParser()
    parser.feed(index_html)
    findings_scripts = [
        attrs
        for attrs in parser.scripts
        if attrs.get("src") and urlsplit(attrs["src"]).path == "js/findings.js"
    ]
    assert len(findings_scripts) == 1, f"Phải nạp đúng 1 thẻ script js/findings.js, thấy {findings_scripts}"
    findings_script = findings_scripts[0]
    assert "defer" in findings_script, "Thẻ script js/findings.js thiếu defer"
    findings_qs = parse_qs(urlsplit(findings_script["src"] or "").query)
    assert findings_qs.get("v") and findings_qs["v"][0].strip(), "Thẻ script js/findings.js thiếu tham số v không rỗng"

    app_css = (_REPO_ROOT / "web" / "css" / "app.css").read_text(encoding="utf-8")
    assert ".lvl.suggest" in app_css

    chars_js = (_REPO_ROOT / "web" / "js" / "characters.js").read_text(encoding="utf-8")
    assert "current_fields:fields" in chars_js
    assert "author_text:" in chars_js
    assert 'add(side,"notes",' in chars_js


def test_finding_migration_044_error_code_and_selective_replace(tmp_path: Path):
    """Nâng cấp DB từ v43 lên v44 giữ nguyên finding cũ, lưu error_code và replace_findings giữ A1 + trạng thái."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    real_mig_dir = storage_dir / "migrations"
    migs_v43 = tmp_path / "migs_v43"
    migs_v43.mkdir()
    for mig in sorted(real_mig_dir.glob("*.sql")):
        ver_num = int(mig.name.split("_", 1)[0])
        if ver_num <= 43:
            (migs_v43 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v43.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v43) == 43

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v43', '', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', 0)"
    )
    book_id = int(cur_book.lastrowid)
    cur_chap = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương 1', 0)",
        (book_id,),
    )
    chap_id = int(cur_chap.lastrowid)
    raw.commit()
    ver = save_chapter_content(raw, chap_id, "Nội dung chương v43.")
    raw.execute(
        "INSERT INTO finding (chapter_version_id, source, rule_id, severity, excerpt, advice, status) "
        "VALUES (?, 'rule', 'CONV001', 'block', 'lập tức', 'Đổi sang ngay lập tức', 'dismissed')",
        (ver["id"],),
    )
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        cols = [row[1] for row in conn.execute("PRAGMA table_info(finding)").fetchall()]
        assert "error_code" in cols

        rows = list_findings(conn, chap_id)
        assert len(rows) == 1
        assert rows[0]["rule_id"] == "CONV001"
        assert rows[0]["error_code"] is None
        assert rows[0]["status"] == "dismissed"

        with pytest.raises(ValueError):
            create_finding(
                conn,
                ver["id"],
                {"source": "rule", "severity": "block", "error_code": 123},
            )

        a1 = create_finding(
            conn,
            ver["id"],
            {
                "source": "address",
                "rule_id": "A1",
                "error_code": None,
                "severity": "observe",
                "excerpt": "Bác ơi",
                "advice": "Lệch xưng hô A1",
            },
        )
        addr1 = create_finding(
            conn,
            ver["id"],
            {
                "source": "address",
                "rule_id": "ADDR001",
                "error_code": None,
                "severity": "observe",
                "start_offset": 2,
                "end_offset": 8,
                "excerpt": "Tớ đi",
                "advice": "Lệch xưng hô cảnh",
            },
        )
        update_finding_status(conn, addr1["id"], "resolved")

        replaced = replace_findings(
            conn,
            ver["id"],
            "address",
            [
                {
                    "source": "address",
                    "rule_id": "ADDR001",
                    "error_code": None,
                    "severity": "observe",
                    "start_offset": 2,
                    "end_offset": 8,
                    "excerpt": "Tớ đi",
                    "advice": "Lệch xưng hô cảnh (quét lại)",
                }
            ],
            rule_id="ADDR001",
            preserve_statuses=True,
        )
        conn.commit()
        assert len(replaced) == 1
        assert replaced[0]["status"] == "resolved"
        all_rows = list_findings(conn, chap_id)
        rule_ids = {r["rule_id"]: r["status"] for r in all_rows}
        assert rule_ids["A1"] == "open"
        assert rule_ids["ADDR001"] == "resolved"
    finally:
        conn.close()
