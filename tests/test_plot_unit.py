"""Bộ kiểm thử cho arc, hồi (plot_unit), dòng vị trí và nhắc độ dài hồi (GD7-NV03)."""

import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import httpx
import pytest

from app.context_pack import build_context_pack
from app.main import create_app
from app.pipeline import (
    approve_outline,
    create_writing_run,
    list_writing_steps,
)
from app.preset import update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    delete_book,
    open_database,
    purge_book,
    save_chapter_content,
)
from app.world import (
    VALID_PLOT_UNIT_LEVELS,
    VALID_PLOT_UNIT_STATUSES,
    close_plot_unit,
    create_character,
    create_plot_unit,
    get_chapter_plot_unit_id,
    get_current_act,
    list_plot_units,
    reopen_plot_unit,
    set_chapter_plot_unit,
    update_plot_unit,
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


def _create_v26_database(
    tmp_path: Path, db_name: str = "v26.db"
) -> sqlite3.Connection:
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    real_mig_dir = storage_dir / "migrations"
    v26_migs_dir = tmp_path / "migs_v26"
    v26_migs_dir.mkdir(exist_ok=True)
    for mig in sorted(real_mig_dir.glob("*.sql")):
        ver = int(mig.name.split("_", 1)[0])
        if ver <= 26:
            (v26_migs_dir / mig.name).write_text(
                mig.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

    db_path = tmp_path / db_name
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, v26_migs_dir) == 26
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


def _make_clean_outline(
    char_ref: str,
    *,
    closes_act: bool = False,
) -> dict[str, object]:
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
        "present": [char_ref],
        "purpose": "Giữ nhịp đời thường nhẹ nhàng.",
        "beats": [dict(life_beat) for _ in range(4)],
    }
    scene_2 = {
        "scene_index": 2,
        "day_offset": 0,
        "flashback_day": None,
        "time_of_day": "afternoon",
        "location": "Sân nhỏ",
        "pov": char_ref,
        "present": [char_ref],
        "purpose": "Khép lại buổi chiều yên ả.",
        "beats": [dict(life_beat) for _ in range(4)],
    }
    return {
        "chapter_goal": "Lan có một ngày bình yên ở nhà trọ.",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": "Nối tiếp ngay"},
        "scenes": [scene_1, scene_2],
        "ends_on": {"kind": "hình ảnh", "text": "Nắng chiều tắt dần ngoài hiên."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": closes_act,
        },
    }


def _make_auth_client(tmp_path: Path) -> TestClient:
    client = TestClient(
        create_app(
            tmp_path / "api_plot_unit.db",
            config_path=tmp_path / "config.toml",
        )
    )
    res = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert res.status_code == 204
    return client


def test_a_migration_027_from_v26_and_fresh_db(tmp_path: Path) -> None:
    """a) Nâng cấp 027 từ DB bản 026: sách có chương (kể cả thùng rác) tự có Arc 1/Hồi 1; sách trống không có; DB mới đủ bảng/cột."""
    assert VALID_PLOT_UNIT_LEVELS == frozenset({"arc", "act"})
    assert VALID_PLOT_UNIT_STATUSES == frozenset({"planned", "active", "closed"})

    raw = _create_v26_database(tmp_path)
    cur_ba = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách A có chương', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book_a = {"id": int(cur_ba.lastrowid)}
    cur_bb = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách B không chương', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book_b = {"id": int(cur_bb.lastrowid)}
    cur_c1 = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương 1', 0)",
        (book_a["id"],),
    )
    ch1 = {"id": int(cur_c1.lastrowid)}
    cur_c2 = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 2, 'Chương 2', 0)",
        (book_a["id"],),
    )
    ch2 = {"id": int(cur_c2.lastrowid)}
    cur_c3 = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 3, 'Chương 3 trong thùng rác', 0)",
        (book_a["id"],),
    )
    ch3 = {"id": int(cur_c3.lastrowid)}
    raw.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch3["id"],))
    raw.commit()
    raw.close()

    conn = open_database(tmp_path / "v26.db")
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        units_a = list_plot_units(conn, book_a["id"])
        assert len(units_a) == 2
        arc_a, act_a = units_a[0], units_a[1]
        assert arc_a["level"] == "arc"
        assert arc_a["parent_id"] is None
        assert arc_a["title"] == ""
        assert arc_a["status"] == "active"
        assert arc_a["display_title"] == "Arc 1"
        assert arc_a["chapter_count"] == 2

        assert act_a["level"] == "act"
        assert act_a["parent_id"] == arc_a["id"]
        assert act_a["title"] == ""
        assert act_a["status"] == "active"
        assert act_a["display_title"] == "Hồi 1"
        assert act_a["chapter_count"] == 2

        for cid in (ch1["id"], ch2["id"], ch3["id"]):
            assert get_chapter_plot_unit_id(conn, cid) == act_a["id"]

        assert list_plot_units(conn, book_b["id"]) == []
    finally:
        conn.close()

    fresh_conn = open_database(tmp_path / "fresh.db")
    try:
        assert fresh_conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        tables = {
            row[0]
            for row in fresh_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "plot_unit" in tables
        chap_cols = {
            row[1]
            for row in fresh_conn.execute("PRAGMA table_info(chapter)").fetchall()
        }
        assert "plot_unit_id" in chap_cols
    finally:
        fresh_conn.close()


def test_b_create_chapter_auto_creates_and_assigns_act_and_purge_book(
    tmp_path: Path,
) -> None:
    """b) Chương mới tự tạo Arc 1/Hồi 1; dict chương không có plot_unit_id; purge_book xóa plot_unit của sách bị xóa."""
    conn = open_database(tmp_path / "b.db")
    try:
        book1 = create_book(conn, "Sách 1")
        book2 = create_book(conn, "Sách 2")
        assert list_plot_units(conn, book1["id"]) == []

        ch1 = create_chapter(conn, book1["id"], "Mở đầu")
        assert "plot_unit_id" not in ch1
        units1 = list_plot_units(conn, book1["id"])
        assert len(units1) == 2
        assert units1[0]["display_title"] == "Arc 1"
        assert units1[1]["display_title"] == "Hồi 1"
        assert get_chapter_plot_unit_id(conn, ch1["id"]) == units1[1]["id"]

        ch2 = create_chapter(conn, book1["id"], "Tiếp nối")
        assert "plot_unit_id" not in ch2
        assert get_chapter_plot_unit_id(conn, ch2["id"]) == units1[1]["id"]
        assert len(list_plot_units(conn, book1["id"])) == 2

        create_chapter(conn, book2["id"], "Chương sách 2")
        delete_book(conn, book1["id"])
        purge_book(conn, book1["id"])

        cnt_b1 = conn.execute(
            "SELECT COUNT(*) FROM plot_unit WHERE book_id = ?",
            (book1["id"],),
        ).fetchone()[0]
        assert cnt_b1 == 0
        assert len(list_plot_units(conn, book2["id"])) == 2
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_c_new_chapter_after_closing_act_and_arc(tmp_path: Path) -> None:
    """c) Luật chương mới khi hồi/arc đã đóng: vào hồi/arc planned có sẵn, hoặc tự tạo mới."""
    conn = open_database(tmp_path / "c.db")
    try:
        # Nhánh 1: Có hồi planned H2 trong arc -> chương mới vào H2, H2 thành active
        b1 = create_book(conn, "Nhánh 1")
        c1 = create_chapter(conn, b1["id"], "C1")
        act1_id = get_chapter_plot_unit_id(conn, c1["id"])
        assert act1_id is not None
        arc1_id = list_plot_units(conn, b1["id"])[0]["id"]
        h2 = create_plot_unit(
            conn, b1["id"], {"level": "act", "parent_id": arc1_id, "title": "Hồi kế"}
        )
        assert h2["status"] == "planned"
        close_plot_unit(conn, act1_id)

        c2 = create_chapter(conn, b1["id"], "C2")
        assert get_chapter_plot_unit_id(conn, c2["id"]) == h2["id"]
        assert get_current_act(conn, b1["id"])["id"] == h2["id"]
        assert get_current_act(conn, b1["id"])["status"] == "active"

        # Nhánh 2: Đóng hồi, không có hồi planned -> tự tạo Hồi 2 active trong arc đang viết
        b2 = create_book(conn, "Nhánh 2")
        b2_c1 = create_chapter(conn, b2["id"], "C1")
        close_plot_unit(conn, get_chapter_plot_unit_id(conn, b2_c1["id"]))
        b2_c2 = create_chapter(conn, b2["id"], "C2")
        b2_units = list_plot_units(conn, b2["id"])
        assert len(b2_units) == 3
        new_h2 = b2_units[2]
        assert new_h2["display_title"] == "Hồi 2"
        assert new_h2["status"] == "active"
        assert get_chapter_plot_unit_id(conn, b2_c2["id"]) == new_h2["id"]

        # Nhánh 3: Arc đã đóng và có arc planned -> arc đó thành active, vào hồi planned đầu
        b3 = create_book(conn, "Nhánh 3")
        b3_c1 = create_chapter(conn, b3["id"], "C1")
        b3_act1 = get_chapter_plot_unit_id(conn, b3_c1["id"])
        b3_arc1 = list_plot_units(conn, b3["id"])[0]["id"]
        close_plot_unit(conn, b3_act1)
        close_plot_unit(conn, b3_arc1)
        arc2 = create_plot_unit(conn, b3["id"], {"level": "arc"})
        arc2_h1 = create_plot_unit(
            conn, b3["id"], {"level": "act", "parent_id": arc2["id"]}
        )
        b3_c2 = create_chapter(conn, b3["id"], "C2")
        assert get_chapter_plot_unit_id(conn, b3_c2["id"]) == arc2_h1["id"]
        b3_map = {u["id"]: u for u in list_plot_units(conn, b3["id"])}
        assert b3_map[arc2["id"]]["status"] == "active"
        assert b3_map[arc2_h1["id"]]["status"] == "active"

        # Nhánh 4: Arc đã đóng, không có arc planned -> tạo Arc 2 / Hồi 1
        b4 = create_book(conn, "Nhánh 4")
        b4_c1 = create_chapter(conn, b4["id"], "C1")
        b4_act1 = get_chapter_plot_unit_id(conn, b4_c1["id"])
        b4_arc1 = list_plot_units(conn, b4["id"])[0]["id"]
        close_plot_unit(conn, b4_act1)
        close_plot_unit(conn, b4_arc1)
        b4_c2 = create_chapter(conn, b4["id"], "C2")
        b4_units = list_plot_units(conn, b4["id"])
        assert len(b4_units) == 4
        assert b4_units[2]["level"] == "arc"
        assert b4_units[2]["display_title"] == "Arc 2"
        assert b4_units[2]["status"] == "active"
        assert b4_units[3]["level"] == "act"
        assert b4_units[3]["parent_id"] == b4_units[2]["id"]
        assert b4_units[3]["display_title"] == "Hồi 2"
        assert b4_units[3]["status"] == "active"
        assert get_chapter_plot_unit_id(conn, b4_c2["id"]) == b4_units[3]["id"]
    finally:
        conn.close()


def test_d_length_reminder_and_close_suggested(tmp_path: Path) -> None:
    """d) Nhắc độ dài hồi (15, 20, 25; hoặc planned_chapters=12 -> 12, 17; bỏ qua thùng rác/đã đóng) và close_suggested của arc."""
    conn = open_database(tmp_path / "d.db")
    try:
        book = create_book(conn, "Sách dài")
        chapters = [create_chapter(conn, book["id"], f"C{i}") for i in range(1, 15)]
        units = list_plot_units(conn, book["id"])
        arc_id, act_id = units[0]["id"], units[1]["id"]
        assert units[1]["chapter_count"] == 14
        assert units[1]["length_reminder"] is False
        assert units[1]["close_suggested"] is False
        assert units[0]["close_suggested"] is False

        chapters.append(create_chapter(conn, book["id"], "C15"))
        assert list_plot_units(conn, book["id"])[1]["length_reminder"] is True

        chapters.append(create_chapter(conn, book["id"], "C16"))
        assert list_plot_units(conn, book["id"])[1]["length_reminder"] is False

        for i in range(17, 20):
            chapters.append(create_chapter(conn, book["id"], f"C{i}"))
        assert list_plot_units(conn, book["id"])[1]["length_reminder"] is False

        chapters.append(create_chapter(conn, book["id"], "C20"))
        assert list_plot_units(conn, book["id"])[1]["length_reminder"] is True

        for i in range(21, 26):
            chapters.append(create_chapter(conn, book["id"], f"C{i}"))
        assert list_plot_units(conn, book["id"])[1]["length_reminder"] is True

        # Chương cũ đánh dấu deleted=1 không được đếm
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (chapters[-1]["id"],))
        conn.commit()
        act_after_del = list_plot_units(conn, book["id"])[1]
        assert act_after_del["chapter_count"] == 24
        assert act_after_del["length_reminder"] is False

        # Đóng hồi 1 -> length_reminder = False dù nhiều chương; arc close_suggested = True
        close_plot_unit(conn, act_id)
        units_closed = list_plot_units(conn, book["id"])
        assert units_closed[1]["length_reminder"] is False
        assert units_closed[1]["close_suggested"] is False
        assert units_closed[0]["close_suggested"] is True

        # Hồi có planned_chapters = 12 -> 11 False, 12 True, 13 False, 17 True
        book2 = create_book(conn, "Sách 12")
        create_chapter(conn, book2["id"], "C1")
        act2_id = list_plot_units(conn, book2["id"])[1]["id"]
        update_plot_unit(conn, act2_id, {"planned_chapters": 12})
        for i in range(2, 12):
            create_chapter(conn, book2["id"], f"C{i}")
        assert list_plot_units(conn, book2["id"])[1]["length_reminder"] is False

        create_chapter(conn, book2["id"], "C12")
        assert list_plot_units(conn, book2["id"])[1]["length_reminder"] is True

        create_chapter(conn, book2["id"], "C13")
        assert list_plot_units(conn, book2["id"])[1]["length_reminder"] is False

        for i in range(14, 18):
            create_chapter(conn, book2["id"], f"C{i}")
        assert list_plot_units(conn, book2["id"])[1]["length_reminder"] is True

        # Đóng hồi 1 nhưng arc còn hồi planned -> close_suggested = False
        arc2_id = list_plot_units(conn, book2["id"])[0]["id"]
        create_plot_unit(conn, book2["id"], {"level": "act", "parent_id": arc2_id})
        close_plot_unit(conn, act2_id)
        assert list_plot_units(conn, book2["id"])[0]["close_suggested"] is False
    finally:
        conn.close()


def test_e_close_and_reopen_rules(tmp_path: Path) -> None:
    """e) Kiểm tra quy tắc đóng và mở lại arc/hồi cùng thông báo lỗi chính xác."""
    conn = open_database(tmp_path / "e.db")
    try:
        book = create_book(conn, "Sách đóng mở")
        create_chapter(conn, book["id"], "C1")
        arc1, act1 = list_plot_units(conn, book["id"])
        act_planned = create_plot_unit(
            conn, book["id"], {"level": "act", "parent_id": arc1["id"]}
        )

        with pytest.raises(ValueError) as exc_plan:
            close_plot_unit(conn, act_planned["id"])
        assert str(exc_plan.value) == "Chỉ đóng được arc hoặc hồi đang viết."

        with pytest.raises(ValueError) as exc_arc_open:
            close_plot_unit(conn, arc1["id"])
        assert str(exc_arc_open.value) == "Arc còn hồi chưa đóng: đóng hồi trước."

        close_plot_unit(conn, act1["id"])
        # Mở lại act1 thành công khi chưa có hồi active khác
        reopened_act1 = reopen_plot_unit(conn, act1["id"])
        assert reopened_act1["status"] == "active"

        # Đóng act1 rồi mở act_planned bằng cách tạo chương -> không mở lại act1 được nữa
        close_plot_unit(conn, act1["id"])
        create_chapter(conn, book["id"], "C2")
        with pytest.raises(ValueError) as exc_reopen_act:
            reopen_plot_unit(conn, act1["id"])
        assert (
            str(exc_reopen_act.value)
            == "Đang có hồi khác đang viết; không mở lại được."
        )

        # Đóng act_planned và arc1 -> mở lại arc1 thành công; tạo arc2 -> không mở lại arc1 được
        close_plot_unit(conn, act_planned["id"])
        close_plot_unit(conn, arc1["id"])
        assert reopen_plot_unit(conn, arc1["id"])["status"] == "active"
        close_plot_unit(conn, arc1["id"])
        create_chapter(conn, book["id"], "C3")
        with pytest.raises(ValueError) as exc_reopen_arc:
            reopen_plot_unit(conn, arc1["id"])
        assert (
            str(exc_reopen_arc.value)
            == "Đang có arc khác đang viết; không mở lại được."
        )
    finally:
        conn.close()


def test_f_create_and_update_validation(tmp_path: Path) -> None:
    """f) Tạo/sửa plot_unit: lỗi parent_id, planned_chapters, trường cấm, độ dài chữ."""
    conn = open_database(tmp_path / "f.db")
    try:
        book1 = create_book(conn, "Sách 1")
        book2 = create_book(conn, "Sách 2")
        create_chapter(conn, book1["id"], "C1")
        arc1, act1 = list_plot_units(conn, book1["id"])
        arc2_closed = create_plot_unit(conn, book2["id"], {"level": "arc"})
        create_chapter(conn, book2["id"], "C1 b2")
        b2_units = list_plot_units(conn, book2["id"])
        b2_arc_active = b2_units[1]  # arc thứ nhất là id nhỏ hơn hoặc kiểm tra theo level
        b2_arc_act = next(u for u in b2_units if u["level"] == "act")
        b2_arc_parent = next(
            u for u in b2_units if u["id"] == b2_arc_act["parent_id"]
        )
        close_plot_unit(conn, b2_arc_act["id"])
        close_plot_unit(conn, b2_arc_parent["id"])

        for bad_act_payload in (
            {"level": "act"},
            {"level": "act", "parent_id": act1["id"]},
            {"level": "act", "parent_id": arc2_closed["id"]},
            {"level": "act", "parent_id": b2_arc_parent["id"]},
        ):
            with pytest.raises(ValueError) as exc_parent:
                create_plot_unit(conn, book1["id"], bad_act_payload)
            assert (
                str(exc_parent.value)
                == "Hồi phải nằm trong một arc chưa đóng của sách này."
            )

        # Đóng arc1 của book1 rồi thử thêm hồi vào arc1 đã đóng
        close_plot_unit(conn, act1["id"])
        close_plot_unit(conn, arc1["id"])
        with pytest.raises(ValueError) as exc_closed_arc:
            create_plot_unit(
                conn, book1["id"], {"level": "act", "parent_id": arc1["id"]}
            )
        assert (
            str(exc_closed_arc.value)
            == "Hồi phải nằm trong một arc chưa đóng của sách này."
        )

        # planned_chapters sai kiểu / <= 0
        arc_ok = create_plot_unit(conn, book1["id"], {"level": "arc"})
        for bad_planned in (0, -3, True, "5"):
            with pytest.raises(ValueError):
                create_plot_unit(
                    conn,
                    book1["id"],
                    {
                        "level": "act",
                        "parent_id": arc_ok["id"],
                        "planned_chapters": bad_planned,
                    },
                )

        # update_plot_unit chặn status, level, parent_id
        for forbidden_key, val in (
            ("status", "active"),
            ("level", "act"),
            ("parent_id", None),
        ):
            with pytest.raises(ValueError) as exc_key:
                update_plot_unit(conn, arc_ok["id"], {forbidden_key: val})
            assert str(exc_key.value) == f"Trường không hợp lệ: '{forbidden_key}'."

        # Chữ quá dài
        with pytest.raises(ValueError):
            update_plot_unit(conn, arc_ok["id"], {"title": "a" * 201})
        with pytest.raises(ValueError):
            update_plot_unit(conn, arc_ok["id"], {"purpose": "a" * 2001})
        with pytest.raises(ValueError):
            update_plot_unit(conn, arc_ok["id"], {"stage_notes": "a" * 3001})

        # Sửa được cả khi closed
        updated_closed = update_plot_unit(
            conn,
            act1["id"],
            {"title": "  Hồi mở đầu  ", "planned_chapters": 10},
        )
        assert updated_closed["title"] == "Hồi mở đầu"
        assert updated_closed["planned_chapters"] == 10
        del b2_arc_active
    finally:
        conn.close()


def test_g_set_chapter_plot_unit(tmp_path: Path) -> None:
    """g) Gắn chương vào hồi: chặn arc hoặc hồi sách khác; chuyển hồi cập nhật chapter_count."""
    conn = open_database(tmp_path / "g.db")
    try:
        b1 = create_book(conn, "Sách 1")
        b2 = create_book(conn, "Sách 2")
        c1 = create_chapter(conn, b1["id"], "C1")
        create_chapter(conn, b2["id"], "C1 b2")
        arc1, act1 = list_plot_units(conn, b1["id"])
        act2 = create_plot_unit(
            conn, b1["id"], {"level": "act", "parent_id": arc1["id"]}
        )
        b2_act = next(
            u for u in list_plot_units(conn, b2["id"]) if u["level"] == "act"
        )

        with pytest.raises(ValueError) as exc_arc:
            set_chapter_plot_unit(conn, c1["id"], arc1["id"])
        assert str(exc_arc.value) == "Chương chỉ gắn được vào một hồi của sách này."

        with pytest.raises(ValueError) as exc_other_book:
            set_chapter_plot_unit(conn, c1["id"], b2_act["id"])
        assert (
            str(exc_other_book.value)
            == "Chương chỉ gắn được vào một hồi của sách này."
        )

        set_chapter_plot_unit(conn, c1["id"], act2["id"])
        assert get_chapter_plot_unit_id(conn, c1["id"]) == act2["id"]
        counts = {u["id"]: u["chapter_count"] for u in list_plot_units(conn, b1["id"])}
        assert counts[act1["id"]] == 0
        assert counts[act2["id"]] == 1
    finally:
        conn.close()


def test_h_outline_plot_position_block_and_draft_isolation(
    tmp_path: Path,
) -> None:
    """h) Dòng vị trí trong gói outline: đủ chữ nguyên văn, dạng rỗng, đứng trước chapter_one_lines, không cắt, không có ở draft."""
    conn = open_database(tmp_path / "h.db")
    try:
        book = create_book(conn, "Sách vị trí")
        ch1 = create_chapter(conn, book["id"], "Chương 1")
        conn.execute(
            "UPDATE chapter SET one_line = ? WHERE id = ?",
            ("Lan rời làng lên kinh.", ch1["id"]),
        )
        conn.commit()
        for i in range(2, 7):
            create_chapter(conn, book["id"], f"Chương {i}")
        ch7 = create_chapter(conn, book["id"], "Chương 7")

        arc, act = list_plot_units(conn, book["id"])
        update_plot_unit(
            conn,
            arc["id"],
            {"title": "Khởi hành", "purpose": "Rời quê lên kinh"},
        )
        update_plot_unit(
            conn,
            act["id"],
            {
                "title": "Vượt ải",
                "purpose": "Tìm đường ra",
                "planned_chapters": 12,
                "stage_notes": "Chặng 1: Chuẩn bị\n\nChặng 2: Đối đầu",
                "turn": "Bị phục kích ở cổng",
            },
        )

        pack7 = build_context_pack(conn, ch7["id"], "outline", budget_chars=60000)
        expected_block = (
            "## Vị trí trong truyện\n"
            "- Arc 1: Khởi hành — mục đích: Rời quê lên kinh\n"
            "- Hồi 1: Vượt ải — mục đích: Tìm đường ra\n"
            "- Chương này là chương 7 trên khoảng 12 của hồi.\n"
            "- Các chặng của hồi: Chặng 1: Chuẩn bị; Chặng 2: Đối đầu\n"
            "- Điểm ngoặt của hồi: Bị phục kích ở cổng"
        )
        assert expected_block in pack7["text"]
        pos_pos = pack7["text"].index("## Vị trí trong truyện")
        one_line_pos = pack7["text"].index("## Các chương trước (một dòng)")
        assert pos_pos < one_line_pos

        # Ngân sách rất nhỏ -> khối plot_position vẫn còn nguyên
        small_pack = build_context_pack(conn, ch7["id"], "outline", budget_chars=1200)
        assert expected_block in small_pack["text"]
        sec_pos = next(
            s for s in small_pack["sections"] if s["section"] == "plot_position"
        )
        assert sec_pos["required"] is True
        assert sec_pos["truncated"] is False

        # Gói draft không có dòng vị trí
        lan = create_character(conn, book["id"], {"name": "Lan"})
        outline = _make_clean_outline(f"C-{lan['id']}")
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-19T10:00:00+07:00', '2026-11-19T10:00:00+07:00')",
            (ch7["id"], json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()
        draft_pack = build_context_pack(conn, ch7["id"], "draft", budget_chars=60000)
        assert "Vị trí trong truyện" not in draft_pack["text"]

        # Sách trống mọi ô của arc/hồi
        book_empty = create_book(conn, "Sách trống")
        empty_c1 = create_chapter(conn, book_empty["id"], "C1")
        pack_empty = build_context_pack(
            conn, empty_c1["id"], "outline", budget_chars=60000
        )
        expected_empty = (
            "## Vị trí trong truyện\n"
            "- Arc 1: (chưa đặt tên)\n"
            "- Hồi 1: (chưa đặt tên)\n"
            "- Chương này là chương 1 của hồi (chưa đặt số chương dự kiến)."
        )
        assert expected_empty in pack_empty["text"]
        assert "Các chặng của hồi" not in pack_empty["text"]
        assert "Điểm ngoặt của hồi" not in pack_empty["text"]
    finally:
        conn.close()


def test_i_close_act_when_writing_run_reaches_done(tmp_path: Path) -> None:
    """i) Đóng hồi khi lượt viết tới done nếu proposals.closes_act=true; bỏ qua nếu false, lỗi trước done, hoặc đã đóng."""
    conn = open_database(tmp_path / "i.db")
    try:
        book = create_book(conn, "Sách đóng hồi tự động")
        update_preset(
            conn,
            book["id"],
            {
                "plot_density": "slice_of_life",
                "brief_enabled": False,
                "update_state_enabled": False,
            },
        )
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        char_ref = f"C-{lan['id']}"

        draft_txt = (
            "Lan đi ra hiên nhà nhìn nắng chiều.\n"
            "Lan quay vào bếp cất ấm trà."
        )
        sum_payload = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Nhà trọ",
                    "time_of_day": "afternoon",
                    "time_expr": {
                        "text": "chiều",
                        "anchor": "previous_scene",
                        "offset_days": 0,
                        "certainty": "exact",
                    },
                    "present": [{"character": char_ref, "mode": "active"}],
                    "summary": "Lan nghỉ ngơi buổi chiều.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Lan ra hiên nhà nhìn nắng chiều.",
                    "participants": [char_ref],
                    "kind": "action",
                    "quote": "Lan đi ra hiên nhà nhìn nắng chiều.",
                },
                {
                    "scene_index": 1,
                    "content": "Lan cất ấm trà trong bếp.",
                    "participants": [char_ref],
                    "kind": "action",
                    "quote": "Lan quay vào bếp cất ấm trà.",
                },
            ],
            "chapter_summary": ("Lan dành cả buổi chiều yên tĩnh tại nhà trọ. " * 6).strip(),
            "one_line": "Lan nghỉ ngơi buổi chiều.",
            "new_names": [],
            "ends_at": {"location": "Nhà trọ", "hanging": "Chờ tối."},
        }

        # 1. closes_act=False -> done, hồi vẫn active
        ch1 = create_chapter(conn, book["id"], "C1")
        act1_id = get_chapter_plot_unit_id(conn, ch1["id"])
        outline_false = _make_clean_outline(char_ref, closes_act=False)
        t1, _ = _make_queued_transport(
            [
                json.dumps(outline_false, ensure_ascii=False),
                draft_txt,
                json.dumps(sum_payload, ensure_ascii=False),
            ]
        )
        run1 = create_writing_run(
            conn, ch1["id"], "Chưa đóng", config=_TEST_AI_CONFIG, transport=t1
        )
        done1 = approve_outline(
            conn, run1["id"], outline_false, config=_TEST_AI_CONFIG, transport=t1
        )
        assert done1["status"] == "done"
        assert get_current_act(conn, book["id"])["id"] == act1_id

        # 2. closes_act=True nhưng dừng ở error trước done -> hồi vẫn active
        ch2 = create_chapter(conn, book["id"], "C2")
        outline_true = _make_clean_outline(char_ref, closes_act=True)
        t2, _ = _make_queued_transport(
            [
                json.dumps(outline_true, ensure_ascii=False),
                (500, "Lỗi mô phỏng bước viết"),
            ]
        )
        run2 = create_writing_run(
            conn, ch2["id"], "Lỗi giữa chừng", config=_TEST_AI_CONFIG, transport=t2
        )
        err2 = approve_outline(
            conn, run2["id"], outline_true, config=_TEST_AI_CONFIG, transport=t2
        )
        assert err2["status"] == "error"
        assert get_current_act(conn, book["id"])["id"] == act1_id

        # 3. closes_act=True và chạy tới done -> hồi chuyển thành closed
        ch3 = create_chapter(conn, book["id"], "C3")
        t3, _ = _make_queued_transport(
            [
                json.dumps(outline_true, ensure_ascii=False),
                draft_txt,
                json.dumps(sum_payload, ensure_ascii=False),
            ]
        )
        run3 = create_writing_run(
            conn, ch3["id"], "Đóng hồi", config=_TEST_AI_CONFIG, transport=t3
        )
        done3 = approve_outline(
            conn, run3["id"], outline_true, config=_TEST_AI_CONFIG, transport=t3
        )
        assert done3["status"] == "done"
        act1_after = next(
            u for u in list_plot_units(conn, book["id"]) if u["id"] == act1_id
        )
        assert act1_after["status"] == "closed"

        # 4. closes_act=True khi hồi đã đóng tay trước đó -> lượt vẫn done, không lỗi
        ch4 = create_chapter(conn, book["id"], "C4")
        act2_id = get_chapter_plot_unit_id(conn, ch4["id"])
        assert act2_id != act1_id
        t4, _ = _make_queued_transport([json.dumps(outline_true, ensure_ascii=False)])
        run4 = create_writing_run(
            conn, ch4["id"], "Đóng tay trước", config=_TEST_AI_CONFIG, transport=t4
        )
        close_plot_unit(conn, act2_id)
        t4_cont, _ = _make_queued_transport(
            [draft_txt, json.dumps(sum_payload, ensure_ascii=False)]
        )
        done4 = approve_outline(
            conn, run4["id"], outline_true, config=_TEST_AI_CONFIG, transport=t4_cont
        )
        assert done4["status"] == "done"
    finally:
        conn.close()


def test_j_act_length_warning_in_outline_step(tmp_path: Path) -> None:
    """j) Bước outline thêm cảnh báo act_length đúng chữ khi length_reminder=True."""
    conn = open_database(tmp_path / "j.db")
    try:
        # Sách 1: chưa đặt planned_chapters (mốc 15)
        b1 = create_book(conn, "Sách mốc 15")
        update_preset(conn, b1["id"], {"plot_density": "slice_of_life"})
        lan1 = create_character(conn, b1["id"], {"name": "Lan"})
        outline1 = _make_clean_outline(f"C-{lan1['id']}")

        ch14 = None
        for i in range(1, 15):
            ch14 = create_chapter(conn, b1["id"], f"C{i}")
        assert ch14 is not None

        t14, _ = _make_queued_transport([json.dumps(outline1, ensure_ascii=False)])
        r14 = create_writing_run(
            conn, ch14["id"], "Ch14", config=_TEST_AI_CONFIG, transport=t14
        )
        s14 = [
            s
            for s in list_writing_steps(conn, chapter_id=ch14["id"])
            if s["writing_run_id"] == r14["id"]
        ][0]
        assert not any(
            w["code"] == "act_length" for w in s14["gate_results_json"][0]["warnings"]
        )

        ch15 = create_chapter(conn, b1["id"], "C15")
        t15, _ = _make_queued_transport([json.dumps(outline1, ensure_ascii=False)])
        r15 = create_writing_run(
            conn, ch15["id"], "Ch15", config=_TEST_AI_CONFIG, transport=t15
        )
        s15 = [
            s
            for s in list_writing_steps(conn, chapter_id=ch15["id"])
            if s["writing_run_id"] == r15["id"]
        ][0]
        w15 = [
            w
            for w in s15["gate_results_json"][0]["warnings"]
            if w["code"] == "act_length"
        ]
        assert len(w15) == 1
        assert w15[0]["message"] == (
            "Hồi này đã có 15 chương (chưa đặt số chương dự kiến, app lấy mốc 15). "
            "Việc của hồi đã xong chưa? Chưa thì cứ viết tiếp hoặc đặt số chương dự kiến ở mục Arc và hồi (trang Thế giới); "
            'xong thì tích "Đóng hồi sau chương này".'
        )

        # Sách 2: planned_chapters = 12
        b2 = create_book(conn, "Sách 12")
        update_preset(conn, b2["id"], {"plot_density": "slice_of_life"})
        lan2 = create_character(conn, b2["id"], {"name": "Mai"})
        outline2 = _make_clean_outline(f"C-{lan2['id']}")
        ch1 = create_chapter(conn, b2["id"], "C1")
        act2_id = get_chapter_plot_unit_id(conn, ch1["id"])
        update_plot_unit(conn, act2_id, {"planned_chapters": 12})
        ch12 = None
        for i in range(2, 13):
            ch12 = create_chapter(conn, b2["id"], f"C{i}")
        assert ch12 is not None

        t12, _ = _make_queued_transport([json.dumps(outline2, ensure_ascii=False)])
        r12 = create_writing_run(
            conn, ch12["id"], "Ch12", config=_TEST_AI_CONFIG, transport=t12
        )
        s12 = [
            s
            for s in list_writing_steps(conn, chapter_id=ch12["id"])
            if s["writing_run_id"] == r12["id"]
        ][0]
        w12 = [
            w
            for w in s12["gate_results_json"][0]["warnings"]
            if w["code"] == "act_length"
        ]
        assert len(w12) == 1
        assert w12[0]["message"] == (
            "Hồi này đã có 12 chương (dự kiến 12). "
            "Việc của hồi đã xong chưa? Chưa thì cứ viết tiếp hoặc tăng số chương dự kiến ở mục Arc và hồi (trang Thế giới); "
            'xong thì tích "Đóng hồi sau chương này".'
        )
    finally:
        conn.close()


def test_k_plot_unit_api_endpoints(tmp_path: Path) -> None:
    """k) API CRUD, đóng/mở lại và gắn chương vào hồi (400 dữ liệu sai, 404 không thấy)."""
    client = _make_auth_client(tmp_path)

    book_id = client.post("/api/books", json={"title": "Sách API"}).json()["id"]
    other_book_id = client.post("/api/books", json={"title": "Sách khác"}).json()["id"]
    ch1_id = client.post(
        f"/api/books/{book_id}/chapters", json={"title": "Chương 1"}
    ).json()["id"]
    other_ch_id = client.post(
        f"/api/books/{other_book_id}/chapters", json={"title": "Chương sách khác"}
    ).json()["id"]

    res_list = client.get(f"/api/books/{book_id}/plot_units")
    assert res_list.status_code == 200
    units = res_list.json()
    assert len(units) == 2
    for key in (
        "chapter_count",
        "display_title",
        "length_reminder",
        "close_suggested",
    ):
        assert key in units[0]
        assert key in units[1]
    arc1_id, act1_id = units[0]["id"], units[1]["id"]

    assert client.get("/api/books/99999/plot_units").status_code == 404

    # Tạo hồi planned
    res_new_act = client.post(
        f"/api/books/{book_id}/plot_units",
        json={"level": "act", "parent_id": arc1_id, "title": "Hồi hai"},
    )
    assert res_new_act.status_code == 201
    act2_id = res_new_act.json()["id"]
    assert res_new_act.json()["status"] == "planned"

    assert (
        client.post(
            f"/api/books/{book_id}/plot_units", json={"level": "act"}
        ).status_code
        == 400
    )

    # Sửa
    res_upd = client.put(
        f"/api/plot_units/{act2_id}",
        json={"purpose": "Chuyển cảnh", "planned_chapters": 10},
    )
    assert res_upd.status_code == 200
    assert res_upd.json()["purpose"] == "Chuyển cảnh"
    assert res_upd.json()["planned_chapters"] == 10
    assert (
        client.put(
            f"/api/plot_units/{act2_id}", json={"status": "active"}
        ).status_code
        == 400
    )
    assert client.put("/api/plot_units/99999", json={"title": "x"}).status_code == 404

    # Gắn chương sang hồi 2
    res_move = client.put(
        f"/api/chapters/{ch1_id}/plot_unit", json={"plot_unit_id": act2_id}
    )
    assert res_move.status_code == 200
    assert (
        client.put(
            f"/api/chapters/{ch1_id}/plot_unit", json={"plot_unit_id": arc1_id}
        ).status_code
        == 400
    )
    assert (
        client.put(
            f"/api/chapters/{other_ch_id}/plot_unit", json={"plot_unit_id": act2_id}
        ).status_code
        == 400
    )
    assert (
        client.put(
            f"/api/chapters/{ch1_id}/plot_unit", json={"plot_unit_id": 99999}
        ).status_code
        == 404
    )
    assert (
        client.put(
            "/api/chapters/99999/plot_unit", json={"plot_unit_id": act2_id}
        ).status_code
        == 404
    )

    # Đóng & mở lại
    assert (
        client.post(f"/api/plot_units/{act2_id}/close").status_code == 400
    )
    res_close = client.post(f"/api/plot_units/{act1_id}/close")
    assert res_close.status_code == 200
    assert res_close.json()["status"] == "closed"

    res_reopen = client.post(f"/api/plot_units/{act1_id}/reopen")
    assert res_reopen.status_code == 200
    assert res_reopen.json()["status"] == "active"

    assert client.post("/api/plot_units/99999/close").status_code == 404
    assert client.post("/api/plot_units/99999/reopen").status_code == 404


def test_l_open_and_purge_planned_plot_unit(tmp_path: Path) -> None:
    """l) Mở viết đơn vị dự định (open) và xóa đơn vị dự định chưa có chương (purge) qua API."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách mở/xóa unit"}).json()["id"]
    client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 1"})
    units = client.get(f"/api/books/{book_id}/plot_units").json()
    arc1_id, act1_id = units[0]["id"], units[1]["id"]

    # Đang có hồi 1 active -> không mở hồi planned mới, không xóa được hồi đang viết
    act2_id = client.post(
        f"/api/books/{book_id}/plot_units",
        json={"level": "act", "parent_id": arc1_id, "title": "Hồi dự định"},
    ).json()["id"]
    assert client.post(f"/api/plot_units/{act2_id}/open").status_code == 400
    assert client.post(f"/api/plot_units/{act1_id}/purge").status_code == 400

    # Đóng hồi 1 -> mở được hồi 2 (planned -> active), sau đó tạo hồi 3 rỗng và xóa hẳn được (204)
    assert client.post(f"/api/plot_units/{act1_id}/close").status_code == 200
    r_open = client.post(f"/api/plot_units/{act2_id}/open")
    assert r_open.status_code == 200
    assert r_open.json()["status"] == "active"

    act3_id = client.post(
        f"/api/books/{book_id}/plot_units",
        json={"level": "act", "parent_id": arc1_id, "title": "Hồi bỏ đi"},
    ).json()["id"]
    assert client.post(f"/api/plot_units/{act3_id}/purge").status_code == 204
    remaining_ids = {u["id"] for u in client.get(f"/api/books/{book_id}/plot_units").json()}
    assert act3_id not in remaining_ids

    # Đóng hồi 2 & arc 1 -> tạo arc 2 + hồi 2a đều planned -> mở viết hồi 2a tự kích hoạt arc 2
    assert client.post(f"/api/plot_units/{act2_id}/close").status_code == 200
    assert client.post(f"/api/plot_units/{arc1_id}/close").status_code == 200
    arc2_id = client.post(
        f"/api/books/{book_id}/plot_units",
        json={"level": "arc", "title": "Arc hai"},
    ).json()["id"]
    act2a_id = client.post(
        f"/api/books/{book_id}/plot_units",
        json={"level": "act", "parent_id": arc2_id, "title": "Hồi hai A"},
    ).json()["id"]
    r_open_2a = client.post(f"/api/plot_units/{act2a_id}/open")
    assert r_open_2a.status_code == 200
    assert r_open_2a.json()["status"] == "active"
    after_units = {u["id"]: u for u in client.get(f"/api/books/{book_id}/plot_units").json()}
    assert after_units[arc2_id]["status"] == "active"

    # Arc dự định chỉ có hồi dự định rỗng thì xóa được cả arc (204); 404 khi id lạ
    arc3_id = client.post(
        f"/api/books/{book_id}/plot_units",
        json={"level": "arc", "title": "Arc ba rỗng"},
    ).json()["id"]
    client.post(
        f"/api/books/{book_id}/plot_units",
        json={"level": "act", "parent_id": arc3_id, "title": "Hồi ba rỗng"},
    )
    assert client.post(f"/api/plot_units/{arc3_id}/purge").status_code == 204
    assert client.post("/api/plot_units/99999/open").status_code == 404
    assert client.post("/api/plot_units/99999/purge").status_code == 404
