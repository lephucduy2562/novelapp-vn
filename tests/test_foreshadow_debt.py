"""Bộ kiểm thử cho nợ truyện và mạch ngầm: cột mới, lần chạm, cổng bốn ô, luật nuôi, trần, việc ngoài trang, cảnh báo (GD7-NV05)."""

import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from fastapi.testclient import TestClient
import httpx
import pytest

from app.context_pack import build_context_pack, gather_candidates
from app.main import create_app
from app.pipeline import (
    approve_outline,
    create_writing_run,
    list_writing_steps,
)
from app.pipeline.brief_fallback import build_fallback_brief
from app.preset import DEFAULT_PRESET, update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    open_database,
    purge_chapter,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    VALID_FORESHADOW_EVENT_ACTIONS,
    VALID_FORESHADOW_EVENT_SOURCES,
    VALID_FORESHADOW_KINDS,
    VALID_FORESHADOW_SOURCES,
    VALID_FORESHADOW_STATUSES,
    VALID_FORESHADOW_WEIGHTS,
    VALID_PAYOFF_MODES,
    VALID_PLANT_MODES,
    auto_drop_stale_debts,
    build_arc_close_report,
    check_debt_cap,
    close_plot_unit,
    create_character,
    create_foreshadow,
    create_foreshadow_event,
    create_plot_unit,
    create_story_event,
    delete_character,
    delete_foreshadow,
    get_act_debt_progress,
    get_chapter_plot_unit_id,
    get_foreshadow_health,
    list_event_links,
    list_foreshadow_events,
    list_foreshadows,
    list_plot_units,
    list_story_events,
    purge_foreshadow,
    purge_foreshadow_event,
    record_foreshadow_touches,
    set_chapter_plot_unit,
    update_foreshadow,
    update_plot_unit,
    update_setting_profile,
    update_story_event,
)
from tests.beats_helpers import make_beat

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SAMPLE_PW = "Mật-khẩu-thử-123"

_TEST_AI_CONFIG: dict[str, object] = {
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


def _create_v28_database(
    tmp_path: Path, db_name: str = "v28.db"
) -> sqlite3.Connection:
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    real_mig_dir = storage_dir / "migrations"
    v28_migs_dir = tmp_path / "migs_v28"
    v28_migs_dir.mkdir(exist_ok=True)
    for mig in sorted(real_mig_dir.glob("*.sql")):
        ver = int(mig.name.split("_", 1)[0])
        if ver <= 28:
            (v28_migs_dir / mig.name).write_text(
                mig.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

    db_path = tmp_path / db_name
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, v28_migs_dir) == 28
    return raw


def _make_queued_transport(
    responses: list[str | tuple[int, str]],
) -> tuple[httpx.MockTransport, list[dict[str, object]]]:
    recorded: list[dict[str, object]] = []
    queue = list(responses)

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        item = queue.pop(0) if queue else responses[-1]
        if isinstance(item, tuple):
            status_code, content = item
            return httpx.Response(status_code, json={"error": {"message": content}})
        content = item
        if body.get("stream"):
            sse_chunk = json.dumps(
                {
                    "choices": [
                        {"delta": {"content": content}, "finish_reason": "stop"}
                    ],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 10},
                },
                ensure_ascii=False,
            )
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=f"data: {sse_chunk}\n\ndata: [DONE]\n\n",
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": content}, "finish_reason": "stop"}
                ]
            },
        )

    return httpx.MockTransport(_handler), recorded


def _make_outline(
    char_ref: str,
    *,
    debt_actions: list[object] | None = None,
    new_debts: list[object] | None = None,
    present_extra: list[str] | None = None,
) -> dict[str, object]:
    actions_list = list(debt_actions) if debt_actions is not None else []
    present_list = [char_ref] + (list(present_extra) if present_extra else [])
    beat_main = make_beat(
        "Lan đi qua cổng làng kiểm tra dấu vết.",
        actors=[char_ref],
        kind="plot" if actions_list else "life",
        because="Cần lần theo đầu mối cũ." if actions_list else "",
        debt_actions=actions_list,
    )
    life_beat = make_beat(
        "Lan pha ấm trà nóng đặt xuống bàn gỗ.",
        actors=[char_ref],
        kind="life",
    )
    scene_1 = {
        "scene_index": 1,
        "day_offset": 0,
        "flashback_day": None,
        "time_of_day": "morning",
        "location": "Nhà trọ",
        "pov": char_ref,
        "present": present_list,
        "purpose": "Mở cảnh buổi sáng.",
        "beats": [beat_main, dict(life_beat), dict(life_beat), dict(life_beat)],
    }
    scene_2 = {
        "scene_index": 2,
        "day_offset": 0,
        "flashback_day": None,
        "time_of_day": "afternoon",
        "location": "Sân nhỏ",
        "pov": char_ref,
        "present": [char_ref],
        "purpose": "Khép cảnh buổi chiều.",
        "beats": [dict(life_beat) for _ in range(4)],
    }
    return {
        "chapter_goal": "Lan tiếp tục điều tra trong ngày bình lặng.",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": "Nối tiếp ngay"},
        "scenes": [scene_1, scene_2],
        "ends_on": {
            "kind": "hình ảnh",
            "text": "Ánh đèn lồng tắt dần ngoài ngõ nhỏ.",
        },
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": list(new_debts) if new_debts is not None else [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _make_auth_client(tmp_path: Path) -> TestClient:
    app = create_app(
        database_path=tmp_path / "api_no_truyen.db",
        config_path=tmp_path / "config.toml",
    )
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    return client


def _plant_manual_with_quote(
    conn: sqlite3.Connection,
    foreshadow_id: int,
    chapter_id: int,
    quote: str = "Chi tiết gieo trong chương.",
    action: str = "plant",
) -> dict[str, object]:
    return create_foreshadow_event(
        conn,
        foreshadow_id,
        {
            "chapter_id": chapter_id,
            "action": action,
            "quote": quote,
        },
    )


def test_a_migration_029_from_v28(tmp_path: Path) -> None:
    """a) Nâng cấp 029 từ DB bản 028: chuyển trạng thái, giữ dữ liệu, cột mới mặc định, có foreshadow_event và offstage."""
    assert VALID_FORESHADOW_STATUSES == frozenset({"open", "partially", "resolved", "dropped"})
    assert VALID_FORESHADOW_KINDS == frozenset({"setup", "question", "consequence"})
    assert VALID_FORESHADOW_WEIGHTS == frozenset({"major", "minor"})
    assert VALID_FORESHADOW_SOURCES == frozenset({"author", "ai"})
    assert VALID_FORESHADOW_EVENT_ACTIONS == frozenset(
        {"plant", "hint", "mention", "partial", "payoff", "drop"}
    )
    assert VALID_FORESHADOW_EVENT_SOURCES == frozenset({"author", "outline", "ai", "code"})
    assert len(VALID_PLANT_MODES) == 6
    assert len(VALID_PAYOFF_MODES) == 6

    raw = _create_v28_database(tmp_path)
    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách 028', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    raw.execute(
        "INSERT INTO foreshadow "
        "(id, book_id, content, status, planted_chapter_number, resolved_chapter_number, use_in_next_chapter, deleted) "
        "VALUES (10, ?, 'Gieo cũ', 'planted', 2, NULL, 1, 0)",
        (book["id"],),
    )
    raw.execute(
        "INSERT INTO foreshadow "
        "(id, book_id, content, status, planted_chapter_number, resolved_chapter_number, use_in_next_chapter, deleted) "
        "VALUES (11, ?, 'Gợi cũ', 'hinted', 4, NULL, 0, 0)",
        (book["id"],),
    )
    raw.execute(
        "INSERT INTO foreshadow "
        "(id, book_id, content, status, planted_chapter_number, resolved_chapter_number, use_in_next_chapter, deleted) "
        "VALUES (12, ?, 'Đã giải trong thùng rác', 'resolved', 1, 5, 0, 1)",
        (book["id"],),
    )
    raw.execute(
        "INSERT INTO story_event (book_id, story_day, day_certainty, content, character_ids) "
        "VALUES (?, 1, 'exact', 'Sự kiện cũ 028', '[]')",
        (book["id"],),
    )
    raw.commit()
    raw.close()

    conn = open_database(tmp_path / "v28.db")
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "foreshadow_event" in tables

        fs_cols = [r[1] for r in conn.execute("PRAGMA table_info(foreshadow)").fetchall()]
        assert "use_in_next_chapter" not in fs_cols
        assert fs_cols == [
            "id",
            "book_id",
            "content",
            "status",
            "planted_chapter_number",
            "resolved_chapter_number",
            "kind",
            "label",
            "weight",
            "holder_character_id",
            "payoff_plan",
            "key_terms",
            "earliest_chapter_number",
            "after_plot_unit_id",
            "due_by_chapter_number",
            "remind_every",
            "long_running",
            "nurture_min_plants",
            "nurture_min_chapters",
            "source",
            "deleted",
            "story_fact_id",
            "outline_chapter_id",
            "planned_plot_unit_id",
        ]

        all_fs = list_foreshadows(conn, book["id"], include_deleted=True)
        assert [f["id"] for f in all_fs] == [10, 11, 12]
        assert [f["status"] for f in all_fs] == ["open", "open", "resolved"]
        assert [f["deleted"] for f in all_fs] == [0, 0, 1]
        assert all_fs[0]["content"] == "Gieo cũ"
        assert all_fs[0]["planted_chapter_number"] == 2
        assert all_fs[2]["resolved_chapter_number"] == 5
        for f in all_fs:
            assert f["kind"] == "setup"
            assert f["weight"] == "minor"
            assert f["key_terms"] == []
            assert f["source"] == "author"
            assert f["long_running"] == 0

        events = list_story_events(conn, book["id"])
        assert len(events) == 1
        assert events[0]["offstage"] == 0
    finally:
        conn.close()


def test_b_create_update_debt_fields_and_errors(tmp_path: Path) -> None:
    """b) Tạo/sửa nợ: đủ khóa mới, key_terms NFC/chống trùng, đủ chữ lỗi P1.3, tự điền/xóa resolved_chapter_number."""
    conn = open_database(tmp_path / "b.db")
    try:
        book = create_book(conn, "Sách B")
        other_book = create_book(conn, "Sách khác")
        b_id = book["id"]

        c_book = create_character(conn, b_id, {"name": "Minh"})
        c_deleted = create_character(conn, b_id, {"name": "Bị xóa"})
        delete_character(conn, c_deleted["id"])
        c_other = create_character(conn, other_book["id"], {"name": "Người ngoài"})

        ch1 = create_chapter(conn, b_id, "C1")
        create_chapter(conn, b_id, "C2")
        create_chapter(conn, b_id, "C3")

        units = list_plot_units(conn, b_id)
        arc_id = next(u["id"] for u in units if u["level"] == "arc")
        act_id = get_chapter_plot_unit_id(conn, ch1["id"])
        assert act_id is not None

        nfd_label = unicodedata.normalize("NFD", "  Con dao khắc chữ  ")
        nfd_term = unicodedata.normalize("NFD", "  Chìa khóa đồng  ")
        dup_term = "CHÌA KHÓA ĐỒNG"
        fs = create_foreshadow(
            conn,
            b_id,
            {
                "content": "Con dao giấu dưới đáy giếng.",
                "label": nfd_label,
                "kind": "consequence",
                "weight": "major",
                "holder_character_id": c_book["id"],
                "payoff_plan": "Tìm ra ở hội làng.",
                "key_terms": [nfd_term, dup_term, "giếng cổ"],
                "earliest_chapter_number": 3,
                "after_plot_unit_id": act_id,
                "due_by_chapter_number": 15,
                "remind_every": 10,
                "long_running": True,
                "nurture_min_plants": 2,
                "nurture_min_chapters": 5,
            },
        )
        assert fs["label"] == unicodedata.normalize("NFC", "Con dao khắc chữ")
        assert fs["kind"] == "consequence"
        assert fs["weight"] == "major"
        assert fs["holder_character_id"] == c_book["id"]
        assert fs["payoff_plan"] == "Tìm ra ở hội làng."
        assert fs["key_terms"] == [
            unicodedata.normalize("NFC", "Chìa khóa đồng"),
            "giếng cổ",
        ]
        assert fs["earliest_chapter_number"] == 3
        assert fs["after_plot_unit_id"] == act_id
        assert fs["due_by_chapter_number"] == 15
        assert fs["remind_every"] == 10
        assert fs["long_running"] == 1
        assert fs["nurture_min_plants"] == 2
        assert fs["nurture_min_chapters"] == 5
        assert fs["source"] == "author"

        # Kiểm từng chữ lỗi ở P1.3
        bad_cases: list[tuple[dict[str, object], str]] = [
            ({"kind": "mystery"}, "Loại nợ truyện phải là 'setup', 'question' hoặc 'consequence'."),
            ({"weight": "high"}, "Mức nợ truyện phải là 'major' hoặc 'minor'."),
            ({"status": "planted"}, "Trạng thái không hợp lệ: 'planted'."),
            ({"label": 123}, "Tên gọi của nợ truyện phải là chuỗi, tối đa 200 ký tự."),
            ({"label": "x" * 201}, "Tên gọi của nợ truyện phải là chuỗi, tối đa 200 ký tự."),
            ({"payoff_plan": 99}, "Lời giải dự kiến phải là chuỗi, tối đa 2000 ký tự."),
            ({"payoff_plan": "x" * 2001}, "Lời giải dự kiến phải là chuỗi, tối đa 2000 ký tự."),
            ({"key_terms": "từ khóa"}, "Từ khóa lộ lời giải phải là danh sách chuỗi khác rỗng (tối đa 20 từ, mỗi từ tối đa 50 ký tự)."),
            ({"key_terms": [f"k{i}" for i in range(21)]}, "Từ khóa lộ lời giải phải là danh sách chuỗi khác rỗng (tối đa 20 từ, mỗi từ tối đa 50 ký tự)."),
            ({"key_terms": ["  "]}, "Từ khóa lộ lời giải phải là danh sách chuỗi khác rỗng (tối đa 20 từ, mỗi từ tối đa 50 ký tự)."),
            ({"key_terms": ["x" * 51]}, "Từ khóa lộ lời giải phải là danh sách chuỗi khác rỗng (tối đa 20 từ, mỗi từ tối đa 50 ký tự)."),
            ({"earliest_chapter_number": 0}, "Số chương phải là số nguyên từ 1 trở lên hoặc để trống."),
            ({"due_by_chapter_number": True}, "Số chương phải là số nguyên từ 1 trở lên hoặc để trống."),
            ({"remind_every": 0}, "Số phải là số nguyên từ 1 trở lên hoặc để trống."),
            ({"nurture_min_plants": True}, "Số phải là số nguyên từ 1 trở lên hoặc để trống."),
            ({"nurture_min_chapters": -1}, "Số phải là số nguyên từ 1 trở lên hoặc để trống."),
            ({"long_running": 2}, "Cờ chạy qua nhiều hồi phải là true hoặc false."),
            ({"holder_character_id": c_other["id"]}, f"Không tìm thấy nhân vật có id={c_other['id']} trong sách này."),
            ({"holder_character_id": c_deleted["id"]}, f"Không tìm thấy nhân vật có id={c_deleted['id']} trong sách này."),
            ({"after_plot_unit_id": arc_id}, 'Mốc "không giải trước khi mở hồi" phải là một hồi của sách này.'),
            ({"use_in_next_chapter": True}, "Trường không hợp lệ trong phục bút: 'use_in_next_chapter'."),
            ({"source": "ai"}, "Trường không hợp lệ trong phục bút: 'source'."),
        ]
        for extra, expected_msg in bad_cases:
            payload: dict[str, object] = {"content": "Thử lỗi"}
            payload.update(extra)
            with pytest.raises(ValueError) as exc_info:
                create_foreshadow(conn, b_id, payload)
            assert str(exc_info.value) == expected_msg

        # Tự ghi & xóa resolved_chapter_number theo status
        fs2 = create_foreshadow(conn, b_id, {"content": "Nợ tự điền chương giải"})
        res1 = update_foreshadow(conn, fs2["id"], {"status": "resolved"})
        assert res1["resolved_chapter_number"] == 3
        res2 = update_foreshadow(conn, fs2["id"], {"status": "open"})
        assert res2["resolved_chapter_number"] is None
        res3 = update_foreshadow(conn, fs2["id"], {"status": "resolved"})
        assert res3["resolved_chapter_number"] == 3
        res4 = update_foreshadow(conn, fs2["id"], {"status": "partially"})
        assert res4["resolved_chapter_number"] is None
    finally:
        conn.close()


def test_c_manual_foreshadow_events_and_cascade(tmp_path: Path) -> None:
    """c) Lần chạm ghi tay: khớp câu trích chuẩn hóa, lỗi cách/câu, tác dụng status, purge và cascade."""
    conn = open_database(tmp_path / "c.db")
    try:
        book = create_book(conn, "Sách C")
        other_book = create_book(conn, "Sách C khác")
        ch1 = create_chapter(conn, book["id"], "C1")
        ch2 = create_chapter(conn, book["id"], "C2")
        ch_other = create_chapter(conn, other_book["id"], "C khác")

        save_chapter_content(conn, ch1["id"], "— “Vết sẹo mờ” trên vai trái làm Lan khựng lại.")
        save_chapter_content(conn, ch2["id"], "Chiếc hộp gỗ cuối cùng cũng được mở ra.")

        fs = create_foreshadow(conn, book["id"], {"content": "Vết sẹo trên vai"})
        assert fs["planted_chapter_number"] is None

        # Khác dấu ngoặc, gạch đầu dòng, khoảng trắng -> nhận
        ev1 = create_foreshadow_event(
            conn,
            fs["id"],
            {
                "chapter_id": ch1["id"],
                "action": "plant",
                "quote": '  "Vết sẹo mờ" trên   vai trái  ',
                "plant_mode": "passing_detail",
            },
        )
        assert ev1["source"] == "author"
        assert ev1["chapter_number"] == 1
        assert ev1["chapter_version_id"] is not None
        assert ev1["plant_mode"] == "passing_detail"
        assert ev1["payoff_mode"] is None
        fs_after_plant = list_foreshadows(conn, book["id"])[0]
        assert fs_after_plant["planted_chapter_number"] == 1

        # Câu trích không có trong chương
        with pytest.raises(ValueError, match=r"^Câu trích không có trong chương 1\.$"):
            create_foreshadow_event(
                conn,
                fs["id"],
                {"chapter_id": ch1["id"], "action": "hint", "quote": "Câu bịa đặt"},
            )

        # plant_mode với payoff -> lỗi
        with pytest.raises(
            ValueError,
            match=r"^Cách gieo chỉ dùng cho 'plant', 'hint', 'mention'; cách giải chỉ dùng cho 'partial', 'payoff'\.$",
        ):
            create_foreshadow_event(
                conn,
                fs["id"],
                {"chapter_id": ch2["id"], "action": "payoff", "plant_mode": "misread"},
            )

        # payoff_mode với plant -> lỗi
        with pytest.raises(
            ValueError,
            match=r"^Cách gieo chỉ dùng cho 'plant', 'hint', 'mention'; cách giải chỉ dùng cho 'partial', 'payoff'\.$",
        ):
            create_foreshadow_event(
                conn,
                fs["id"],
                {"chapter_id": ch1["id"], "action": "mention", "payoff_mode": "evidence"},
            )

        # Lỗi khác: action 'drop', chapter sách khác
        with pytest.raises(ValueError):
            create_foreshadow_event(conn, fs["id"], {"chapter_id": ch1["id"], "action": "drop"})
        with pytest.raises(ValueError, match=rf"^Không tìm thấy chương có id={ch_other['id']} trong sách này\.$"):
            create_foreshadow_event(conn, fs["id"], {"chapter_id": ch_other["id"], "action": "mention"})

        # partial -> partially
        ev2 = create_foreshadow_event(
            conn, fs["id"], {"chapter_id": ch1["id"], "action": "partial", "payoff_mode": "recontext"}
        )
        assert list_foreshadows(conn, book["id"])[0]["status"] == "partially"

        # payoff -> resolved + resolved_chapter_number = 2
        ev3 = create_foreshadow_event(
            conn,
            fs["id"],
            {
                "chapter_id": ch2["id"],
                "action": "payoff",
                "quote": "Chiếc hộp gỗ cuối cùng cũng được mở ra.",
                "payoff_mode": "evidence",
            },
        )
        fs_resolved = list_foreshadows(conn, book["id"])[0]
        assert fs_resolved["status"] == "resolved"
        assert fs_resolved["resolved_chapter_number"] == 2

        # purge không đổi status của nợ
        purge_foreshadow_event(conn, ev3["id"])
        assert list_foreshadows(conn, book["id"])[0]["status"] == "resolved"
        assert [e["id"] for e in list_foreshadow_events(conn, fs["id"])] == [ev1["id"], ev2["id"]]

        # Xóa hẳn chương -> lần chạm chương 1 mất theo
        purge_chapter(conn, ch1["id"])
        assert list_foreshadow_events(conn, fs["id"]) == []

        # Xóa hẳn nợ -> lần chạm nợ mất theo
        _plant_manual_with_quote(conn, fs["id"], ch2["id"], "Chiếc hộp gỗ")
        assert len(list_foreshadow_events(conn, fs["id"])) == 1
        delete_foreshadow(conn, fs["id"])
        purge_foreshadow(conn, fs["id"])
        assert conn.execute("SELECT COUNT(*) FROM foreshadow_event").fetchone()[0] == 0
    finally:
        conn.close()


def test_d_gate_four_cells(tmp_path: Path) -> None:
    """d) Cổng bốn ô: earliest, after_plot_unit_id, due_by, quá hạn và locked thắng due."""
    conn = open_database(tmp_path / "d.db")
    try:
        book = create_book(conn, "Sách cổng")
        b_id = book["id"]
        chapters = [create_chapter(conn, b_id, f"C{i}") for i in range(1, 21)]
        save_chapter_content(conn, chapters[0]["id"], "Chi tiết gieo trong chương.")

        arc_id = next(u["id"] for u in list_plot_units(conn, b_id) if u["level"] == "arc")
        act2 = create_plot_unit(conn, b_id, {"level": "act", "parent_id": arc_id, "title": "Hồi hai"})
        assert act2["status"] == "planned"

        # 1. earliest_chapter_number = 5, đủ nuôi từ ch1
        f_early = create_foreshadow(
            conn,
            b_id,
            {
                "content": "Sẽ mở sau",
                "label": "Cổng sớm",
                "earliest_chapter_number": 5,
                "nurture_min_plants": 1,
                "nurture_min_chapters": 1,
            },
        )
        _plant_manual_with_quote(conn, f_early["id"], chapters[0]["id"])

        h4 = get_foreshadow_health(conn, b_id, chapter_number=4)
        assert h4["items"][0]["cell"] == "locked"
        h5 = get_foreshadow_health(conn, b_id, chapter_number=5)
        assert h5["items"][0]["cell"] == "eligible"

        # 2. after_plot_unit_id còn planned -> locked, active -> eligible
        update_foreshadow(conn, f_early["id"], {"after_plot_unit_id": act2["id"]})
        assert get_foreshadow_health(conn, b_id, chapter_number=10)["items"][0]["cell"] == "locked"
        conn.execute("UPDATE plot_unit SET status = 'active' WHERE id = ?", (act2["id"],))
        conn.commit()
        assert get_foreshadow_health(conn, b_id, chapter_number=10)["items"][0]["cell"] == "eligible"

        # 3. due_by = 20: 14 -> eligible, 15 -> due, 21 -> due + debt_overdue
        update_foreshadow(conn, f_early["id"], {"due_by_chapter_number": 20})
        assert get_foreshadow_health(conn, b_id, chapter_number=14)["items"][0]["cell"] == "eligible"
        assert get_foreshadow_health(conn, b_id, chapter_number=15)["items"][0]["cell"] == "due"
        h21 = get_foreshadow_health(conn, b_id, chapter_number=21)
        assert h21["items"][0]["cell"] == "due"
        overdue_warns = [w for w in h21["warnings"] if w["code"] == "debt_overdue"]
        assert len(overdue_warns) == 1
        assert overdue_warns[0]["message"] == 'Nợ truyện "Cổng sớm" đã quá hạn (nên giải trước chương 20).'

        # 4. locked thắng due (earliest = 18, due_by = 20, xét chương 16)
        update_foreshadow(conn, f_early["id"], {"earliest_chapter_number": 18})
        assert get_foreshadow_health(conn, b_id, chapter_number=16)["items"][0]["cell"] == "locked"
    finally:
        conn.close()


def test_e_nurture_rules_major_and_minor(tmp_path: Path) -> None:
    """e) Luật nuôi mặc định (major 3/8, minor 1/2), trích rỗng, mention, chương xóa và chương đang xét."""
    conn = open_database(tmp_path / "e.db")
    try:
        book = create_book(conn, "Sách nuôi")
        b_id = book["id"]
        chapters = [create_chapter(conn, b_id, f"C{i}") for i in range(1, 13)]
        for ch in chapters:
            save_chapter_content(conn, ch["id"], "Câu gieo mạch ngầm trên trang.")

        # Major 2 lần có trích (ch1, ch3), xét ch11 (10 chương) -> locked
        f_major = create_foreshadow(conn, b_id, {"content": "Mạch chính", "weight": "major"})
        _plant_manual_with_quote(conn, f_major["id"], chapters[0]["id"], "Câu gieo")
        _plant_manual_with_quote(conn, f_major["id"], chapters[2]["id"], "Câu gieo", action="hint")
        h11_two = get_foreshadow_health(conn, b_id, chapter_number=11)["items"][0]
        assert h11_two["plants"] == 2
        assert h11_two["cell"] == "locked"

        # Thêm lần gieo KHÔNG câu trích -> vẫn plants == 2 -> locked
        create_foreshadow_event(
            conn, f_major["id"], {"chapter_id": chapters[3]["id"], "action": "plant", "quote": ""}
        )
        # Thêm lần mention CÓ câu trích -> không đếm
        _plant_manual_with_quote(conn, f_major["id"], chapters[3]["id"], "Câu gieo", action="mention")
        assert get_foreshadow_health(conn, b_id, chapter_number=11)["items"][0]["plants"] == 2
        assert get_foreshadow_health(conn, b_id, chapter_number=11)["items"][0]["cell"] == "locked"

        # Thêm lần thứ 3 có câu trích ở ch5
        _plant_manual_with_quote(conn, f_major["id"], chapters[4]["id"], "Câu gieo")
        # Xét ch8 (8 - 1 = 7 chương) -> locked
        h8 = get_foreshadow_health(conn, b_id, chapter_number=8)["items"][0]
        assert h8["plants"] == 3
        assert h8["chapters_since_first_plant"] == 7
        assert h8["cell"] == "locked"
        # Xét ch9 (9 - 1 = 8 chương) -> eligible
        h9 = get_foreshadow_health(conn, b_id, chapter_number=9)["items"][0]
        assert h9["cell"] == "eligible"

        # Lần chạm ở chính chương đang xét (ch9) không đếm; chương xóa mềm không đếm
        f_count = create_foreshadow(conn, b_id, {"content": "Đếm chạm", "weight": "major"})
        _plant_manual_with_quote(conn, f_count["id"], chapters[0]["id"], "Câu gieo")
        _plant_manual_with_quote(conn, f_count["id"], chapters[1]["id"], "Câu gieo")
        _plant_manual_with_quote(conn, f_count["id"], chapters[8]["id"], "Câu gieo")  # ch9
        h9_cur = next(
            it for it in get_foreshadow_health(conn, b_id, chapter_number=9)["items"]
            if it["foreshadow_id"] == f_count["id"]
        )
        assert h9_cur["plants"] == 2  # không tính ch9

        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (chapters[1]["id"],))
        conn.commit()
        h10_del = next(
            it for it in get_foreshadow_health(conn, b_id, chapter_number=10)["items"]
            if it["foreshadow_id"] == f_count["id"]
        )
        # ch1 (còn) + ch2 (đã xóa -> bỏ) + ch9 (< 10 -> còn) = 2
        assert h10_del["plants"] == 2

        # Minor: 1 lần + 2 chương -> eligible; 1 lần + 1 chương -> locked
        f_minor = create_foreshadow(conn, b_id, {"content": "Nợ phụ", "weight": "minor"})
        _plant_manual_with_quote(conn, f_minor["id"], chapters[0]["id"], "Câu gieo")
        assert next(
            it for it in get_foreshadow_health(conn, b_id, chapter_number=2)["items"]
            if it["foreshadow_id"] == f_minor["id"]
        )["cell"] == "locked"
        assert next(
            it for it in get_foreshadow_health(conn, b_id, chapter_number=3)["items"]
            if it["foreshadow_id"] == f_minor["id"]
        )["cell"] == "eligible"
    finally:
        conn.close()


def test_e2_nurture_override_preset_and_offstage(tmp_path: Path) -> None:
    """e2) Ghi đè nurture_min_plants từng mục, đổi preset và việc ngoài trang không tăng plants."""
    conn = open_database(tmp_path / "e2.db")
    try:
        book = create_book(conn, "Sách e2")
        b_id = book["id"]
        chapters = [create_chapter(conn, b_id, f"C{i}") for i in range(1, 12)]
        for ch in chapters:
            save_chapter_content(conn, ch["id"], "Dấu vết nhỏ trên vách.")

        f_ov = create_foreshadow(
            conn, b_id, {"content": "Ghi đè 1 lần", "weight": "major", "nurture_min_plants": 1}
        )
        _plant_manual_with_quote(conn, f_ov["id"], chapters[0]["id"], "Dấu vết nhỏ")

        # Gắn thêm sự kiện ngoài trang vào nợ này -> plants vẫn = 1
        create_story_event(
            conn,
            b_id,
            {"content": "Sự kiện ngoài trang gắn nợ", "offstage": True, "foreshadow_id": f_ov["id"]},
        )
        it_ov = get_foreshadow_health(conn, b_id, chapter_number=9)["items"][0]
        assert it_ov["plants"] == 1
        assert it_ov["cell"] == "eligible"

        # Đổi preset nurture_min_chapters_major = 4
        update_preset(conn, b_id, {"foreshadow_limits": {"nurture_min_chapters_major": 4}})
        f_pre = create_foreshadow(conn, b_id, {"content": "Theo preset mới", "weight": "major"})
        _plant_manual_with_quote(conn, f_pre["id"], chapters[0]["id"], "Dấu vết nhỏ")
        _plant_manual_with_quote(conn, f_pre["id"], chapters[1]["id"], "Dấu vết nhỏ")
        _plant_manual_with_quote(conn, f_pre["id"], chapters[2]["id"], "Dấu vết nhỏ")
        it_pre = next(
            it for it in get_foreshadow_health(conn, b_id, chapter_number=5)["items"]
            if it["foreshadow_id"] == f_pre["id"]
        )
        assert it_pre["min_chapters"] == 4
        assert it_pre["chapters_since_first_plant"] == 4
        assert it_pre["cell"] == "eligible"
    finally:
        conn.close()


def test_f_stale_debts_and_remind_every(tmp_path: Path) -> None:
    """f) Lâu không nhắc: biên 40 vs 41 (minor 30), remind_every riêng, fallback planted_chapter_number, không mốc."""
    conn = open_database(tmp_path / "f.db")
    try:
        book = create_book(conn, "Sách nhắc")
        b_id = book["id"]
        chapters = [create_chapter(conn, b_id, f"C{i}") for i in range(1, 11)]
        ch10 = chapters[9]

        f_minor = create_foreshadow(conn, b_id, {"content": "Con dấu sáp", "label": "Con dấu"})
        create_foreshadow_event(conn, f_minor["id"], {"chapter_id": ch10["id"], "action": "mention"})

        it40 = get_foreshadow_health(conn, b_id, chapter_number=40)["items"][0]
        assert it40["rest_chapters"] == 29
        assert it40["stale"] is False

        h41 = get_foreshadow_health(conn, b_id, chapter_number=41)
        assert h41["items"][0]["rest_chapters"] == 30
        assert h41["items"][0]["stale"] is True
        stale_warns = [w for w in h41["warnings"] if w["code"] == "debt_stale"]
        assert len(stale_warns) == 1
        assert stale_warns[0]["message"] == (
            'Nợ truyện "Con dấu" đã 30 chương chưa được nhắc (nên nhắc mỗi 30 chương).'
        )

        # Ghi đè remind_every = 5
        update_foreshadow(conn, f_minor["id"], {"remind_every": 5})
        assert get_foreshadow_health(conn, b_id, chapter_number=16)["items"][0]["stale"] is True

        # Chỉ có planted_chapter_number, không foreshadow_event
        f_col = create_foreshadow(
            conn, b_id, {"content": "Cột cũ", "label": "Mốc cột", "planted_chapter_number": 10}
        )
        it_col = next(
            it for it in get_foreshadow_health(conn, b_id, chapter_number=41)["items"]
            if it["foreshadow_id"] == f_col["id"]
        )
        assert it_col["last_touch_chapter_number"] == 10
        assert it_col["stale"] is True

        # Không mốc
        f_none = create_foreshadow(conn, b_id, {"content": "Chưa gieo"})
        it_none = next(
            it for it in get_foreshadow_health(conn, b_id, chapter_number=50)["items"]
            if it["foreshadow_id"] == f_none["id"]
        )
        assert it_none["rest_chapters"] is None
        assert it_none["stale"] is False
    finally:
        conn.close()


def test_g_planted_late_and_open_at_arc_close(tmp_path: Path) -> None:
    """g) Cài quá sát hạn (<5 chương) và arc đã đóng còn nợ chính gieo trong khoảng chương của arc."""
    conn = open_database(tmp_path / "g.db")
    try:
        book = create_book(conn, "Sách G")
        b_id = book["id"]
        chapters = [create_chapter(conn, b_id, f"C{i}") for i in range(1, 17)]
        act1_id = get_chapter_plot_unit_id(conn, chapters[0]["id"])
        assert act1_id is not None
        arc1_id = next(u["id"] for u in list_plot_units(conn, b_id) if u["level"] == "arc")

        arc2 = create_plot_unit(conn, b_id, {"level": "arc", "title": "Arc hai"})
        act2 = create_plot_unit(conn, b_id, {"level": "act", "parent_id": arc2["id"], "title": "Hồi hai"})
        conn.execute("UPDATE plot_unit SET status = 'active' WHERE id = ?", (act2["id"],))
        conn.commit()
        for ch in chapters[10:]:
            set_chapter_plot_unit(conn, ch["id"], act2["id"])

        # Đóng hồi 1 (c1..c10) và đóng Arc 1
        close_plot_unit(conn, act1_id)
        close_plot_unit(conn, arc1_id)

        # Nợ gieo ch4 (trong arc 1) và nợ gieo ch16 (hạn 20 -> sát hạn < 5)
        create_foreshadow(
            conn,
            b_id,
            {
                "content": "Bí mật hầm đá",
                "label": "Hầm đá",
                "weight": "major",
                "planted_chapter_number": 4,
            },
        )
        create_foreshadow(
            conn,
            b_id,
            {
                "content": "Sát hạn",
                "label": "Nợ sát hạn",
                "weight": "major",
                "planted_chapter_number": 16,
                "due_by_chapter_number": 20,
            },
        )
        # Ca âm sát hạn (15 -> 20 là đúng 5)
        create_foreshadow(
            conn,
            b_id,
            {
                "content": "Đủ 5 chương",
                "label": "Đủ hạn",
                "weight": "major",
                "planted_chapter_number": 15,
                "due_by_chapter_number": 20,
            },
        )

        h = get_foreshadow_health(conn, b_id, chapter_number=17)
        late_msgs = [w["message"] for w in h["warnings"] if w["code"] == "debt_planted_late"]
        assert late_msgs == [
            'Nợ truyện chính "Nợ sát hạn" gieo ở chương 16 mà hạn là chương 20 — dưới 5 chương, người đọc khó kịp nhớ.'
        ]
        arc_msgs = [w["message"] for w in h["warnings"] if w["code"] == "debt_open_at_arc_close"]
        assert arc_msgs == [
            "Arc 1 đã đóng nhưng còn 1 mạch ngầm chính chưa giải: Hầm đá."
        ]
    finally:
        conn.close()


def test_h_debt_caps_and_outline_warning(tmp_path: Path) -> None:
    """h) Trần mạch ngầm chính (5), chạy dài (2), đề xuất thiếu weight, và cảnh báo ở bước outline."""
    conn = open_database(tmp_path / "h.db")
    try:
        book = create_book(conn, "Sách trần")
        b_id = book["id"]
        update_preset(
            conn,
            b_id,
            {
                "plot_density": "slice_of_life",
                "brief_enabled": False,
                "update_state_enabled": False,
            },
        )
        lan = create_character(conn, b_id, {"name": "Lan", "tier": "main"})
        char_ref = f"C-{lan['id']}"

        # 4 nợ major long_running=0
        majors = [
            create_foreshadow(conn, b_id, {"content": f"Chính {i}", "weight": "major"})
            for i in range(1, 5)
        ]
        # 4 mở + 1 đề xuất major -> []
        assert check_debt_cap(conn, b_id, {"new_debts": [{"label": "Thứ năm", "weight": "major"}]}) == []

        # 4 mở + 2 đề xuất major -> chỉ giữ mục thứ hai
        warns_two = check_debt_cap(
            conn,
            b_id,
            {
                "new_debts": [
                    {"label": "Nợ năm", "weight": "major"},
                    {"label": "Nợ sáu", "weight": "major"},
                    {"content": "Đề xuất không ghi weight"},
                ]
            },
        )
        assert warns_two == [
            {
                "code": "debt_cap",
                "message": (
                    "Hồi này đã đủ 5 mạch ngầm chính; đề xuất nợ chính mới bị giữ lại: "
                    "Nợ sáu. Tác giả vẫn tự thêm được ở mục Phục bút."
                ),
            }
        ]

        # Thêm nợ major thứ 5 + 1 nợ major long_running=1 (không tính vào trần 5)
        create_foreshadow(conn, b_id, {"content": "Chính 5", "weight": "major"})
        create_foreshadow(conn, b_id, {"content": "Dài 1", "weight": "major", "long_running": True})
        assert len(majors) == 4
        assert check_debt_cap(conn, b_id, {"new_debts": [{"label": "Thứ sáu", "weight": "major"}]}) == [
            {
                "code": "debt_cap",
                "message": (
                    "Hồi này đã đủ 5 mạch ngầm chính; đề xuất nợ chính mới bị giữ lại: "
                    "Thứ sáu. Tác giả vẫn tự thêm được ở mục Phục bút."
                ),
            }
        ]

        # Đủ 2 long_running + bước outline nhận debt_cap
        create_foreshadow(conn, b_id, {"content": "Dài 2", "weight": "minor", "long_running": True})
        ch1 = create_chapter(conn, b_id, "C1")
        outline_obj = _make_outline(
            char_ref,
            new_debts=[
                {"label": "Đề xuất chính", "weight": "major"},
                {"label": "Đề xuất dài", "long_running": True},
            ],
        )
        transport, _ = _make_queued_transport([json.dumps(outline_obj, ensure_ascii=False)])
        run = create_writing_run(
            conn, ch1["id"], "Đặt dàn ý vượt trần", config=_TEST_AI_CONFIG, transport=transport
        )
        assert run["status"] == "awaiting_outline_approval"
        steps = list_writing_steps(conn, chapter_id=ch1["id"])
        outline_step = next(s for s in steps if s["role"] == "outline")
        gates = outline_step["gate_results_json"]
        warn_msgs = [w["message"] for w in gates[0]["warnings"] if w["code"] == "debt_cap"]
        assert len(warn_msgs) == 2
        assert "Đề xuất chính" in warn_msgs[0]
        assert warn_msgs[1] == (
            "Truyện đã có 2 mạch ngầm chạy qua nhiều hồi; đề xuất mới bị giữ lại: Đề xuất dài."
        )
    finally:
        conn.close()


def test_i_act_debt_progress_and_close_suggestion(tmp_path: Path) -> None:
    """i) Gợi ý đóng hồi khi >= 80% mạch ngầm chính của hồi đã giải, loại trừ dropped/long_running/hồi khác, cảnh báo outline."""
    conn = open_database(tmp_path / "i.db")
    try:
        book = create_book(conn, "Sách đóng hồi")
        b_id = book["id"]
        update_preset(
            conn,
            b_id,
            {"plot_density": "slice_of_life", "brief_enabled": False, "update_state_enabled": False},
        )
        lan = create_character(conn, b_id, {"name": "Lan", "tier": "main"})
        char_ref = f"C-{lan['id']}"

        ch1 = create_chapter(conn, b_id, "C1")
        act1_id = get_chapter_plot_unit_id(conn, ch1["id"])
        assert act1_id is not None
        arc1_id = next(u["id"] for u in list_plot_units(conn, b_id) if u["level"] == "arc")
        act2 = create_plot_unit(conn, b_id, {"level": "act", "parent_id": arc1_id, "title": "Hồi hai"})
        conn.execute("UPDATE plot_unit SET status = 'active' WHERE id = ?", (act2["id"],))
        conn.commit()
        ch2 = create_chapter(conn, b_id, "C2")
        set_chapter_plot_unit(conn, ch2["id"], act2["id"])

        # Hồi 2 chưa có nợ chính -> close_suggested = False
        units_empty = {u["id"]: u for u in list_plot_units(conn, b_id)}
        assert units_empty[act2["id"]]["close_suggested"] is False
        assert units_empty[arc1_id]["major_debt_total"] == 0
        assert units_empty[arc1_id]["major_debt_resolved"] == 0

        # 5 nợ chính gieo chương 1 (thuộc hồi 1), cộng 1 dropped, 1 long_running, 1 ở hồi 2 (chương 2)
        debts_act1 = [
            create_foreshadow(
                conn,
                b_id,
                {"content": f"Chính hồi 1 #{i}", "weight": "major", "planted_chapter_number": 1},
            )
            for i in range(5)
        ]
        create_foreshadow(
            conn,
            b_id,
            {"content": "Chính bị bỏ", "weight": "major", "status": "dropped", "planted_chapter_number": 1},
        )
        create_foreshadow(
            conn,
            b_id,
            {"content": "Chạy dài", "weight": "major", "long_running": True, "planted_chapter_number": 1},
        )
        create_foreshadow(
            conn,
            b_id,
            {"content": "Hồi 2", "weight": "major", "planted_chapter_number": 2},
        )

        # 3/5 đã giải -> 60% -> close_suggested = False
        for d in debts_act1[:3]:
            update_foreshadow(conn, d["id"], {"status": "resolved", "resolved_chapter_number": 1})
        u_three = {u["id"]: u for u in list_plot_units(conn, b_id)}
        assert u_three[act1_id]["major_debt_total"] == 5
        assert u_three[act1_id]["major_debt_resolved"] == 3
        assert u_three[act1_id]["close_suggested"] is False

        # 4/5 đã giải -> 80% -> close_suggested = True
        update_foreshadow(conn, debts_act1[3]["id"], {"status": "resolved", "resolved_chapter_number": 1})
        u_four = {u["id"]: u for u in list_plot_units(conn, b_id)}
        assert u_four[act1_id]["major_debt_resolved"] == 4
        assert u_four[act1_id]["close_suggested"] is True

        # Lỗi khi gọi get_act_debt_progress với arc
        with pytest.raises(ValueError, match=r"^Tiến độ mạch ngầm chỉ tính cho hồi\.$"):
            get_act_debt_progress(conn, arc1_id)

        # Bước outline của chương thuộc hồi 1 có act_debts_resolved
        ch1b = create_chapter(conn, b_id, "C1b")
        set_chapter_plot_unit(conn, ch1b["id"], act1_id)
        outline_obj = _make_outline(char_ref)
        transport, _ = _make_queued_transport([json.dumps(outline_obj, ensure_ascii=False)])
        run = create_writing_run(
            conn, ch1b["id"], "Kiểm đóng hồi", config=_TEST_AI_CONFIG, transport=transport
        )
        assert run["status"] == "awaiting_outline_approval"
        steps = list_writing_steps(conn, chapter_id=ch1b["id"])
        outline_step = next(s for s in steps if s["role"] == "outline")
        gates = outline_step["gate_results_json"]
        act_warns = [w for w in gates[0]["warnings"] if w["code"] == "act_debts_resolved"]
        assert act_warns == [
            {
                "code": "act_debts_resolved",
                "message": (
                    'Đã giải 4/5 mạch ngầm chính của hồi này. '
                    'Nếu việc của hồi đã xong, tích "Đóng hồi sau chương này".'
                ),
            }
        ]
    finally:
        conn.close()


def test_j1_record_touches_from_outline_via_writing_run(tmp_path: Path) -> None:
    """j1) Ghi lần chạm từ dàn ý qua lượt viết tới done (không trùng, không đổi status) và bỏ qua khi error."""
    conn = open_database(tmp_path / "j1.db")
    try:
        book = create_book(conn, "Sách j1")
        b_id = book["id"]
        update_preset(
            conn,
            b_id,
            {"plot_density": "slice_of_life", "brief_enabled": False, "update_state_enabled": False},
        )
        lan = create_character(conn, b_id, {"name": "Lan", "tier": "main"})
        char_ref = f"C-{lan['id']}"

        fa = create_foreshadow(conn, b_id, {"content": "Nợ A"})
        fb = create_foreshadow(
            conn,
            b_id,
            {"content": "Nợ B", "nurture_min_plants": 1, "nurture_min_chapters": 1},
        )
        ch0 = create_chapter(conn, b_id, "C0")
        save_chapter_content(conn, ch0["id"], "Lan thấy dấu vết Nợ B.")
        create_foreshadow_event(
            conn,
            fb["id"],
            {"chapter_id": ch0["id"], "action": "plant", "quote": "Lan thấy dấu vết Nợ B."},
        )
        ch1 = create_chapter(conn, b_id, "C1")

        outline_ok = _make_outline(
            char_ref,
            debt_actions=[
                {"debt_id": f"D-{fa['id']}", "action": "hint", "mode": "misread"},
                {"debt_id": f"D-{fb['id']}", "action": "payoff", "mode": "evidence"},
            ],
        )
        draft_txt = "Lan đi qua cổng làng.\nLan quay về nhà trọ."
        sum_payload = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Nhà trọ",
                    "time_of_day": "morning",
                    "time_expr": {
                        "text": "sáng",
                        "anchor": "previous_scene",
                        "offset_days": 0,
                        "certainty": "exact",
                    },
                    "present": [{"character": char_ref, "mode": "active"}],
                    "summary": "Lan đi qua cổng làng.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Lan đi qua cổng làng.",
                    "participants": [char_ref],
                    "kind": "action",
                    "quote": "Lan đi qua cổng làng.",
                }
            ],
            "chapter_summary": ("Lan bắt đầu điều tra cổng làng lúc sáng sớm. " * 6).strip(),
            "one_line": "Lan kiểm tra cổng làng.",
            "new_names": [],
            "ends_at": {"location": "Nhà trọ", "hanging": "Chờ tin mới."},
        }

        t_ok, _ = _make_queued_transport(
            [
                json.dumps(outline_ok, ensure_ascii=False),
                draft_txt,
                json.dumps(sum_payload, ensure_ascii=False),
            ]
        )
        run_ok = create_writing_run(
            conn, ch1["id"], "Viết C1", config=_TEST_AI_CONFIG, transport=t_ok
        )
        done_run = approve_outline(
            conn, run_ok["id"], outline_ok, config=_TEST_AI_CONFIG, transport=t_ok
        )
        assert done_run["status"] == "done"

        evs_a = list_foreshadow_events(conn, fa["id"])
        evs_b = [e for e in list_foreshadow_events(conn, fb["id"]) if e["chapter_id"] == ch1["id"]]
        assert len(evs_a) == 1
        assert evs_a[0]["source"] == "outline"
        assert evs_a[0]["quote"] == ""
        assert evs_a[0]["action"] == "hint"
        assert evs_a[0]["plant_mode"] == "misread"
        assert evs_a[0]["payoff_mode"] is None

        assert len(evs_b) == 1
        assert evs_b[0]["source"] == "outline"
        assert evs_b[0]["quote"] == ""
        assert evs_b[0]["action"] == "payoff"
        assert evs_b[0]["payoff_mode"] == "evidence"
        # Không tự đổi status của nợ B
        by_id = {f["id"]: f for f in list_foreshadows(conn, b_id)}
        assert by_id[fb["id"]]["status"] == "open"

        # Gọi lại record_foreshadow_touches (thêm D-999, BAD và phần tử không phải dict) -> vẫn 2 hàng, không trùng
        outline_ok["scenes"][0]["beats"][0]["debt_actions"].extend(  # type: ignore[index]
            [
                {"debt_id": "D-999", "action": "mention"},
                {"debt_id": "BAD", "action": "invalid_act"},
                "mục sai khuôn",
            ]
        )
        conn.execute(
            "UPDATE chapter_plan SET outline_json = ? WHERE chapter_id = ?",
            (json.dumps(outline_ok, ensure_ascii=False), ch1["id"]),
        )
        conn.commit()
        record_foreshadow_touches(conn, ch1["id"])
        assert len(list_foreshadow_events(conn, fa["id"])) == 1
        assert len(list_foreshadow_events(conn, fb["id"])) == 2

        # Lượt dừng ở error -> không ghi lần chạm
        fc = create_foreshadow(conn, b_id, {"content": "Nợ C"})
        ch2 = create_chapter(conn, b_id, "C2")
        outline_err = _make_outline(
            char_ref, debt_actions=[{"debt_id": f"D-{fc['id']}", "action": "mention"}]
        )
        t_err, _ = _make_queued_transport(
            [json.dumps(outline_err, ensure_ascii=False), (500, "Lỗi mô phỏng")]
        )
        run_err = create_writing_run(
            conn, ch2["id"], "Viết C2 lỗi", config=_TEST_AI_CONFIG, transport=t_err
        )
        err_res = approve_outline(
            conn, run_err["id"], outline_err, config=_TEST_AI_CONFIG, transport=t_err
        )
        assert err_res["status"] == "error"
        assert list_foreshadow_events(conn, fc["id"]) == []
    finally:
        conn.close()


def test_j2_auto_drop_stale_debts(tmp_path: Path) -> None:
    """j2) Chống phình: tự bỏ nợ phụ nguồn AI sau 60 chương không nhắc; tác giả khôi phục không bỏ lại."""
    conn = open_database(tmp_path / "j2.db")
    try:
        book = create_book(conn, "Sách j2")
        b_id = book["id"]
        chapters = [create_chapter(conn, b_id, f"C{i}") for i in range(1, 102)]

        f_ai = create_foreshadow(
            conn,
            b_id,
            {"content": "Nợ phụ AI", "label": "Nợ AI", "weight": "minor", "planted_chapter_number": 10},
        )
        f_plan = create_foreshadow(
            conn,
            b_id,
            {"content": "Có lời giải", "weight": "minor", "payoff_plan": "Có kế hoạch", "planted_chapter_number": 10},
        )
        f_major = create_foreshadow(
            conn,
            b_id,
            {"content": "Nợ chính AI", "weight": "major", "planted_chapter_number": 10},
        )
        f_author = create_foreshadow(
            conn,
            b_id,
            {"content": "Nợ phụ tác giả", "weight": "minor", "planted_chapter_number": 10},
        )
        conn.execute(
            "UPDATE foreshadow SET source = 'ai' WHERE id IN (?, ?, ?)",
            (f_ai["id"], f_plan["id"], f_major["id"]),
        )
        conn.commit()
        assert len(chapters) == 101

        # 69 - 10 = 59 < 60 -> chưa bỏ
        assert auto_drop_stale_debts(conn, b_id, 69) == []

        # 70 - 10 = 60 -> bỏ đúng f_ai
        dropped = auto_drop_stale_debts(conn, b_id, 70)
        assert dropped == [f_ai["id"]]

        evs = list_foreshadow_events(conn, f_ai["id"])
        assert len(evs) == 1
        assert evs[0]["action"] == "drop"
        assert evs[0]["source"] == "code"
        assert evs[0]["chapter_number"] == 70

        health = get_foreshadow_health(conn, b_id, chapter_number=71)
        assert health["auto_dropped"] == [
            {"foreshadow_id": f_ai["id"], "label": "Nợ AI", "chapter_number": 70}
        ]

        # Tác giả khôi phục -> sau đó gọi ở chương 100 không bỏ lại
        update_foreshadow(conn, f_ai["id"], {"status": "open"})
        assert auto_drop_stale_debts(conn, b_id, 100) == []
        by_id = {f["id"]: f for f in list_foreshadows(conn, b_id)}
        assert by_id[f_ai["id"]]["status"] == "open"
        assert by_id[f_plan["id"]]["status"] == "open"
        assert by_id[f_major["id"]]["status"] == "open"
        assert by_id[f_author["id"]]["status"] == "open"
    finally:
        conn.close()


def test_k1_offstage_story_event_validation_and_link(tmp_path: Path) -> None:
    """k1) Việc ngoài trang: tạo hợp lệ kèm event_link và mọi thông báo lỗi bắt buộc."""
    conn = open_database(tmp_path / "k1.db")
    try:
        book = create_book(conn, "Sách k1")
        other_book = create_book(conn, "Sách k1 khác")
        b_id = book["id"]
        ch1 = create_chapter(conn, b_id, "C1")
        f1 = create_foreshadow(conn, b_id, {"content": "Nợ ngoài trang"})
        f_other = create_foreshadow(conn, other_book["id"], {"content": "Nợ sách khác"})

        ev = create_story_event(
            conn,
            b_id,
            {"content": "Bá Hiền bí mật trả nợ.", "offstage": True, "foreshadow_id": f1["id"]},
        )
        assert ev["offstage"] == 1
        assert ev["chapter_id"] is None
        links = list_event_links(conn, story_event_id=ev["id"])
        assert len(links) == 1
        assert links[0]["target_table"] == "foreshadow"
        assert links[0]["target_id"] == f1["id"]
        assert links[0]["chapter_version_id"] is None

        # Ca từ chối lưu không ghi hàng thừa
        before_cnt = conn.execute("SELECT COUNT(*) FROM story_event").fetchone()[0]
        with pytest.raises(ValueError, match=r"^Việc ngoài trang phải gắn một mục mạch ngầm\.$"):
            create_story_event(conn, b_id, {"content": "Thiếu nợ", "offstage": True})
        assert conn.execute("SELECT COUNT(*) FROM story_event").fetchone()[0] == before_cnt

        with pytest.raises(ValueError, match=r"^Việc ngoài trang không gắn với chương nào\.$"):
            create_story_event(
                conn,
                b_id,
                {"content": "Có chương", "offstage": True, "chapter_id": ch1["id"], "foreshadow_id": f1["id"]},
            )
        with pytest.raises(
            ValueError,
            match=rf"^Không tìm thấy mục mạch ngầm có id={f_other['id']} trong sách này\.$",
        ):
            create_story_event(
                conn,
                b_id,
                {"content": "Nợ sách khác", "offstage": True, "foreshadow_id": f_other["id"]},
            )
        with pytest.raises(
            ValueError,
            match=r"^Chỉ việc ngoài trang mới gắn mục mạch ngầm khi tạo\.$",
        ):
            create_story_event(conn, b_id, {"content": "Thường", "foreshadow_id": f1["id"]})
        with pytest.raises(ValueError, match=r"^Cờ ngoài trang phải là true hoặc false\.$"):
            create_story_event(conn, b_id, {"content": "Cờ sai", "offstage": 1, "foreshadow_id": f1["id"]})
        with pytest.raises(ValueError, match=r"^Trường không hợp lệ trong sự kiện: 'offstage'\.$"):
            update_story_event(conn, ev["id"], {"offstage": False})
    finally:
        conn.close()


def test_k2_offstage_in_candidates_draft_and_brief_fallback(tmp_path: Path) -> None:
    """k2) Việc ngoài trang có '(ngoài trang)' ở candidates, vắng mặt ở gói draft, lọc POV ở brief_fallback."""
    conn = open_database(tmp_path / "k2.db")
    try:
        book = create_book(conn, "Sách k2")
        b_id = book["id"]
        lan = create_character(conn, b_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, b_id, {"name": "Minh", "tier": "support"})
        update_setting_profile(
            conn, b_id, {"narrative_pov": "third_limited", "pov_character_id": lan["id"]}
        )

        ch1 = create_chapter(conn, b_id, "C1")
        save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")
        update_chapter_story_days(conn, ch1["id"], 5, 5)
        ch2 = create_chapter(conn, b_id, "C2")
        update_chapter_story_days(conn, ch2["id"], 6, 6)
        f1 = create_foreshadow(conn, b_id, {"content": "Vụ chuyển tiền"})

        create_story_event(
            conn,
            b_id,
            {
                "content": "Minh lén gửi tiền đi nơi khác",
                "story_day": 5,
                "character_ids": [minh["id"]],
                "offstage": True,
                "foreshadow_id": f1["id"],
            },
        )

        outline_obj = _make_outline(f"C-{lan['id']}", present_extra=[f"C-{minh['id']}"])
        cand = gather_candidates(conn, ch2["id"], outline_obj, DEFAULT_PRESET)
        assert "Minh lén gửi tiền đi nơi khác (ngoài trang)" in cand["text"]

        draft_pack = build_context_pack(conn, ch2["id"], "draft", budget_chars=100000)
        assert "Minh lén gửi tiền đi nơi khác" not in draft_pack["text"]

        # POV (Lan) không tham gia -> brief_fallback background không có việc ngoài trang 1
        brief1 = build_fallback_brief(conn, ch2["id"], outline_obj)
        assert "Minh lén gửi tiền đi nơi khác" not in brief1["scenes"][0]["background"]

        # POV tham gia việc ngoài trang 2 -> background có việc đó
        create_story_event(
            conn,
            b_id,
            {
                "content": "Lan nhận bức thư nặc danh lúc nửa đêm",
                "story_day": 5,
                "character_ids": [lan["id"], minh["id"]],
                "offstage": True,
                "foreshadow_id": f1["id"],
            },
        )
        brief2 = build_fallback_brief(conn, ch2["id"], outline_obj)
        assert "Lan nhận bức thư nặc danh lúc nửa đêm" in brief2["scenes"][0]["background"]
    finally:
        conn.close()


def test_l_arc_close_report_open_major_debts(tmp_path: Path) -> None:
    """l) Báo cáo đóng arc trả đúng open_major_debts (chỉ major open/partially theo thứ tự id)."""
    conn = open_database(tmp_path / "l.db")
    try:
        book = create_book(conn, "Sách báo cáo")
        b_id = book["id"]
        create_chapter(conn, b_id, "C1")
        arc_id = next(u["id"] for u in list_plot_units(conn, b_id) if u["level"] == "arc")

        f_open = create_foreshadow(conn, b_id, {"content": "C1", "label": "Chính mở", "weight": "major"})
        f_part = create_foreshadow(
            conn, b_id, {"content": "C2", "label": "Chính dở", "weight": "major", "status": "partially"}
        )
        create_foreshadow(
            conn, b_id, {"content": "C3", "label": "Chính xong", "weight": "major", "status": "resolved"}
        )
        create_foreshadow(conn, b_id, {"content": "C4", "label": "Phụ mở", "weight": "minor"})

        report = build_arc_close_report(conn, arc_id)
        assert report["open_major_debts"] == [
            {"foreshadow_id": f_open["id"], "label": "Chính mở"},
            {"foreshadow_id": f_part["id"], "label": "Chính dở"},
        ]
    finally:
        conn.close()


def test_m_api_foreshadow_health_events_and_offstage(tmp_path: Path) -> None:
    """m) Kiểm API foreshadow_health, events, purge, story_events ngoài trang và PUT foreshadow ô mới."""
    client = _make_auth_client(tmp_path)
    b_id = client.post("/api/books", json={"title": "Sách API nợ"}).json()["id"]
    ch1 = client.post(f"/api/books/{b_id}/chapters", json={"title": "C1"}).json()
    assert (
        client.post(
            f"/api/chapters/{ch1['id']}/chapter_versions",
            json={"content": "Trên tay hắn có vết sẹo dài."},
        ).status_code
        == 201
    )

    res_fs = client.post(
        f"/api/books/{b_id}/foreshadows",
        json={"content": "Vết sẹo trên tay", "label": "Vết sẹo", "weight": "major"},
    )
    assert res_fs.status_code == 201
    fs_id = res_fs.json()["id"]

    # PUT ô mới
    res_put = client.put(
        f"/api/foreshadows/{fs_id}",
        json={"kind": "question", "key_terms": ["sẹo", "bàn tay"], "remind_every": 7},
    )
    assert res_put.status_code == 200
    assert res_put.json()["kind"] == "question"
    assert res_put.json()["key_terms"] == ["sẹo", "bàn tay"]
    assert res_put.json()["remind_every"] == 7

    # Health
    r_h1 = client.get(f"/api/books/{b_id}/foreshadow_health")
    assert r_h1.status_code == 200
    assert r_h1.json()["chapter_number"] == 2
    r_h2 = client.get(f"/api/books/{b_id}/foreshadow_health?chapter_number=10")
    assert r_h2.status_code == 200
    assert r_h2.json()["chapter_number"] == 10
    assert client.get(f"/api/books/{b_id}/foreshadow_health?chapter_number=0").status_code == 400
    assert client.get("/api/books/99999/foreshadow_health").status_code == 404

    # Events GET / POST / purge
    r_ev_bad = client.post(
        f"/api/foreshadows/{fs_id}/events",
        json={"chapter_id": ch1["id"], "action": "plant", "quote": "Câu không tồn tại"},
    )
    assert r_ev_bad.status_code == 400
    assert client.get("/api/foreshadows/99999/events").status_code == 404
    assert client.post(
        "/api/foreshadows/99999/events", json={"chapter_id": ch1["id"], "action": "mention"}
    ).status_code == 404

    r_ev_ok = client.post(
        f"/api/foreshadows/{fs_id}/events",
        json={
            "chapter_id": ch1["id"],
            "action": "plant",
            "quote": "vết sẹo dài",
            "plant_mode": "passing_detail",
        },
    )
    assert r_ev_ok.status_code == 201
    ev_id = r_ev_ok.json()["id"]
    assert len(client.get(f"/api/foreshadows/{fs_id}/events").json()) == 1

    assert client.post(f"/api/foreshadow_events/{ev_id}/purge").status_code == 204
    assert client.post("/api/foreshadow_events/99999/purge").status_code == 404

    # story_events ngoài trang (cả foreshadow lẫn story_fact độc lập) và hidden_witness_ids
    r_off_ok = client.post(
        f"/api/books/{b_id}/story_events",
        json={"content": "Việc ngoài trang qua API", "offstage": True, "foreshadow_id": fs_id},
    )
    assert r_off_ok.status_code == 201
    assert r_off_ok.json()["offstage"] == 1
    assert r_off_ok.json()["foreshadow_id"] == fs_id
    assert r_off_ok.json()["story_fact_id"] is None
    assert (
        client.post(
            f"/api/books/{b_id}/story_events",
            json={"content": "Thiếu nợ", "offstage": True},
        ).status_code
        == 400
    )

    sf_id = client.post(
        f"/api/books/{b_id}/story_facts",
        json={"label": "Bí mật độc lập", "content": "Nội dung bí mật.", "is_secret": True},
    ).json()["id"]
    c1 = client.post(f"/api/books/{b_id}/characters", json={"name": "Hiền"}).json()["id"]
    c2 = client.post(f"/api/books/{b_id}/characters", json={"name": "Khải"}).json()["id"]

    r_off_sf = client.post(
        f"/api/books/{b_id}/story_events",
        json={
            "content": "Gặp riêng ở bến đò.",
            "story_day": -5,
            "day_certainty": "exact",
            "offstage": True,
            "story_fact_id": sf_id,
            "character_ids": [c1],
            "hidden_witness_ids": [c2],
        },
    )
    assert r_off_sf.status_code == 201
    ev_sf = r_off_sf.json()
    assert ev_sf["offstage"] == 1
    assert ev_sf["story_fact_id"] == sf_id
    assert ev_sf["foreshadow_id"] is None
    assert ev_sf["hidden_witness_ids"] == [c2]
    # Không tự đặt mức biết cho nhân vật tham gia
    assert client.get(f"/api/story_facts/{sf_id}/knowledge").json() == []

    # Truyền cả foreshadow_id lẫn story_fact_id hoặc sai sách hoặc trùng witness -> 400
    assert (
        client.post(
            f"/api/books/{b_id}/story_events",
            json={
                "content": "Gắn cả hai",
                "offstage": True,
                "foreshadow_id": fs_id,
                "story_fact_id": sf_id,
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/books/{b_id}/story_events",
            json={
                "content": "Trùng người biết lén",
                "character_ids": [c1],
                "hidden_witness_ids": [c1],
            },
        ).status_code
        == 400
    )
    r_upd_w = client.put(
        f"/api/story_events/{ev_sf['id']}",
        json={"hidden_witness_ids": []},
    )
    assert r_upd_w.status_code == 200
    assert r_upd_w.json()["hidden_witness_ids"] == []

    list_evs = {
        ev["id"]: ev
        for ev in client.get(f"/api/books/{b_id}/story_events").json()
    }
    assert list_evs[ev_sf["id"]]["story_fact_id"] == sf_id
    assert list_evs[ev_sf["id"]]["foreshadow_id"] is None


def test_n_ui_static_checks() -> None:
    """n) Kiểm tĩnh chữ tiếng Việt mới và an toàn DOM ở foreshadows.js, findings.js và plot_units.js."""
    foreshadows_js = (_REPO_ROOT / "web" / "js" / "foreshadows.js").read_text(encoding="utf-8")
    findings_js = (_REPO_ROOT / "web" / "js" / "findings.js").read_text(encoding="utf-8")
    plot_units_js = (_REPO_ROOT / "web" / "js" / "plot_units.js").read_text(encoding="utf-8")

    ui_text_js = (_REPO_ROOT / "web" / "js" / "ui_text.js").read_text(encoding="utf-8")

    for required in (
        "Đang mở",
        "Giải một phần",
        'label: "Tên gọi"',
        'label: "Phục bút"',
        "Câu hỏi mở",
        "Hậu quả phải thấy",
        "Người mang hậu quả",
        "Lời giải dự kiến",
        "Không giải trước chương",
        "Không giải trước khi mở hồi",
        "Nên giải trước chương",
        "Nhắc mỗi mấy chương",
        "Chạy qua nhiều hồi",
        "Lần chạm trên trang",
        "Ghi một lần chạm",
        "Việc ngoài trang",
        "Mở ở Ai biết gì",
        "Hiểu sai",
        "Bắt gặp",
        "foreshadow_health",
        "/events",
        "/purge",
    ):
        assert required in foreshadows_js
    # 8b.8c: các chữ này nằm ở bảng chữ T3, màn gọi theo khóa
    for key, text in (
        ("mn_name", "viết sao cho không lộ lời giải"),
        ("mn_chk_gate_wait", "Chưa giải"),
        ("mn_chk_gate_open", "Đã tới lúc được giải"),
        ("mn_due_soon", "sắp tới hạn"),
        ("mn_stale", "chương chưa nhắc"),
    ):
        assert f'"{key}"' in foreshadows_js, f"foreshadows.js không dùng khóa {key}"
        entry = re.search(rf"^    {key}: (.*(?:\n      .*)?)", ui_text_js, re.M)
        assert entry and text in entry.group(1), f"ui_text.js: {key} thiếu {text!r}"
    assert "use_in_next_chapter" not in foreshadows_js
    assert "Từ khóa lộ lời giải" not in foreshadows_js
    assert "Nơi diễn ra" not in foreshadows_js

    assert "mạch ngầm chính của hồi" in plot_units_js.lower()
    assert "mạch ngầm chính chưa giải" in plot_units_js.lower()

    for name, txt in (
        ("foreshadows.js", foreshadows_js),
        ("findings.js", findings_js),
        ("plot_units.js", plot_units_js),
    ):
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
            assert forbidden not in txt, f"{name} chứa {forbidden}"
