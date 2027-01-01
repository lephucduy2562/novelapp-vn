"""Bộ kiểm thử cho tuyến truyện mở rộng, ngủ quên, cảnh báo số tuyến và báo cáo đóng arc (GD7-NV04)."""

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
    open_database,
)
from app.world import (
    VALID_PLOT_THREAD_LEVELS,
    VALID_PLOT_THREAD_STAKES,
    build_arc_close_report,
    create_character,
    create_plot_thread,
    create_plot_unit,
    get_chapter_plot_unit_id,
    get_plot_thread_health,
    list_plot_threads,
    list_plot_units,
    record_plot_thread_progress,
    set_chapter_plot_unit,
    update_plot_thread,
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


def _create_v27_database(
    tmp_path: Path, db_name: str = "v27.db"
) -> sqlite3.Connection:
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    real_mig_dir = storage_dir / "migrations"
    v27_migs_dir = tmp_path / "migs_v27"
    v27_migs_dir.mkdir(exist_ok=True)
    for mig in sorted(real_mig_dir.glob("*.sql")):
        ver = int(mig.name.split("_", 1)[0])
        if ver <= 27:
            (v27_migs_dir / mig.name).write_text(
                mig.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

    db_path = tmp_path / db_name
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, v27_migs_dir) == 27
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
    threads: list[str] | None = None,
) -> dict[str, object]:
    beat_list_threads = list(threads) if threads else []
    beat_base = make_beat(
        "Lan đi qua cổng làng kiểm tra dấu vết.",
        actors=[char_ref],
        kind="plot" if beat_list_threads else "life",
        because="Cần xác minh manh mối mới." if beat_list_threads else "",
        threads=beat_list_threads,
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
        "present": [char_ref],
        "purpose": "Mở cảnh buổi sáng.",
        "beats": [beat_base, dict(life_beat), dict(life_beat), dict(life_beat)],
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
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _make_auth_client(tmp_path: Path) -> TestClient:
    app = create_app(
        database_path=tmp_path / "api_tuyen.db",
        config_path=tmp_path / "config.toml",
    )
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    return client


def test_a_migration_028_from_v27(tmp_path: Path) -> None:
    """a) Nâng cấp 028 từ DB bản 027: giữ tuyến cũ, điền mặc định, user_version=28, integrity_check ok."""
    assert VALID_PLOT_THREAD_LEVELS == frozenset({"main", "sub"})
    assert VALID_PLOT_THREAD_STAKES == frozenset({"low", "medium", "high"})

    raw = _create_v27_database(tmp_path)
    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách cũ 027', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    raw.execute(
        "INSERT INTO plot_thread "
        "(book_id, parent_id, title, content, status, position, deleted, deleted_with_parent) "
        "VALUES (?, NULL, ?, ?, ?, 1, 0, 0)",
        (book["id"], "Tuyến cũ", "Nội dung cũ", "active"),
    )
    raw.commit()
    raw.close()

    conn = open_database(tmp_path / "v27.db")
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        threads = list_plot_threads(conn, book["id"])
        assert len(threads) == 1
        t = threads[0]
        assert t["title"] == "Tuyến cũ"
        assert t["content"] == "Nội dung cũ"
        assert t["status"] == "active"
        assert t["level"] == "sub"
        assert t["stakes"] == "medium"
        assert t["question"] == ""
        assert t["opened_chapter_number"] is None
        assert t["closed_chapter_number"] is None
        assert t["last_progress_chapter_number"] is None
    finally:
        conn.close()


def test_b_create_update_validation(tmp_path: Path) -> None:
    """b) Tạo/sửa các trường mới và kiểm chữ lỗi tiếng Việt chính xác."""
    conn = open_database(tmp_path / "b.db")
    try:
        book = create_book(conn, "Sách kiểm tạo/sửa")
        pt = create_plot_thread(
            conn,
            book["id"],
            {
                "title": "Bí mật bến đò",
                "level": "main",
                "stakes": "high",
                "question": "  Ai đã châm lửa đốt thuyền?  ",
            },
        )
        assert pt["level"] == "main"
        assert pt["stakes"] == "high"
        assert pt["question"] == "Ai đã châm lửa đốt thuyền?"

        with pytest.raises(ValueError, match=r"^Mức tuyến phải là 'main' hoặc 'sub'\.$"):
            create_plot_thread(conn, book["id"], {"title": "X", "level": "chinh"})

        with pytest.raises(
            ValueError, match=r"^Độ nặng phải là 'low', 'medium' hoặc 'high'\.$"
        ):
            create_plot_thread(conn, book["id"], {"title": "X", "stakes": "x"})

        with pytest.raises(
            ValueError,
            match=r"^Câu hỏi của tuyến phải là chuỗi, tối đa 1000 ký tự\.$",
        ):
            create_plot_thread(
                conn, book["id"], {"title": "X", "question": "a" * 1001}
            )

        with pytest.raises(
            ValueError,
            match=r"^Câu hỏi của tuyến phải là chuỗi, tối đa 1000 ký tự\.$",
        ):
            update_plot_thread(conn, pt["id"], {"question": 123})

        for bad_num in (0, -1, True, False, "3"):
            with pytest.raises(
                ValueError,
                match=r"^Số chương phải là số nguyên từ 1 trở lên hoặc để trống\.$",
            ):
                update_plot_thread(conn, pt["id"], {"opened_chapter_number": bad_num})

        with pytest.raises(
            ValueError,
            match=r"Trường không hợp lệ trong tuyến truyện: 'last_progress_chapter_number'\.",
        ):
            update_plot_thread(
                conn, pt["id"], {"last_progress_chapter_number": 5}
            )
    finally:
        conn.close()


def test_c_auto_opened_closed_chapter_by_status(tmp_path: Path) -> None:
    """c) Tự ghi/xóa opened_chapter_number và closed_chapter_number khi đổi trạng thái."""
    conn = open_database(tmp_path / "c.db")
    try:
        empty_book = create_book(conn, "Sách trống")
        t_empty = create_plot_thread(conn, empty_book["id"], {"title": "Tuyến trống"})
        t_empty = update_plot_thread(conn, t_empty["id"], {"status": "active"})
        assert t_empty["opened_chapter_number"] is None
        t_empty = update_plot_thread(conn, t_empty["id"], {"status": "done"})
        assert t_empty["closed_chapter_number"] is None

        book = create_book(conn, "Sách 7 chương")
        for i in range(1, 8):
            create_chapter(conn, book["id"], f"Chương {i}")

        t1 = create_plot_thread(conn, book["id"], {"title": "Tuyến 1"})
        t1 = update_plot_thread(conn, t1["id"], {"status": "done"})
        assert t1["closed_chapter_number"] == 7

        t1 = update_plot_thread(conn, t1["id"], {"status": "active"})
        assert t1["closed_chapter_number"] is None
        assert t1["opened_chapter_number"] == 7

        t2 = create_plot_thread(conn, book["id"], {"title": "Tuyến 2"})
        t2 = update_plot_thread(
            conn,
            t2["id"],
            {"status": "done", "closed_chapter_number": 5},
        )
        assert t2["closed_chapter_number"] == 5

        t2 = update_plot_thread(conn, t2["id"], {"status": "planned"})
        assert t2["closed_chapter_number"] is None
    finally:
        conn.close()


def test_d_record_plot_thread_progress(tmp_path: Path) -> None:
    """d) Ghi tiến độ tuyến gọi thẳng và qua lượt viết cổng AI giả tới done; bỏ qua tuyến done/sách khác/id lạ/lượt lỗi."""
    conn = open_database(tmp_path / "d.db")
    try:
        book = create_book(conn, "Sách tiến độ")
        other_book = create_book(conn, "Sách khác")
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

        ta = create_plot_thread(conn, book["id"], {"title": "Tuyến A", "status": "planned"})
        tb = create_plot_thread(conn, book["id"], {"title": "Tuyến B", "status": "active"})
        tc = create_plot_thread(conn, book["id"], {"title": "Tuyến C", "status": "done"})
        t_other = create_plot_thread(
            conn, other_book["id"], {"title": "Tuyến sách khác", "status": "planned"}
        )

        # Đặt last_progress = 12 cho T-b qua SQL để kiểm tra lấy max(12, 10) = 12
        conn.execute(
            "UPDATE plot_thread SET last_progress_chapter_number = 12 WHERE id = ?",
            (tb["id"],),
        )
        conn.commit()

        chapters = [create_chapter(conn, book["id"], f"C{i}") for i in range(1, 11)]
        ch10 = chapters[9]
        outline_obj = _make_outline(
            char_ref,
            threads=[
                f"T-{ta['id']}",
                f"T-{tb['id']}",
                f"T-{tc['id']}",
                f"T-{t_other['id']}",
                "T-999999",
            ],
        )
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-19T00:00:00Z', '2026-11-19T00:00:00Z')",
            (ch10["id"], json.dumps(outline_obj, ensure_ascii=False)),
        )
        conn.commit()

        record_plot_thread_progress(conn, ch10["id"])

        by_id = {pt["id"]: pt for pt in list_plot_threads(conn, book["id"])}
        assert by_id[ta["id"]]["status"] == "active"
        assert by_id[ta["id"]]["last_progress_chapter_number"] == 10
        assert by_id[ta["id"]]["opened_chapter_number"] == 10
        assert by_id[tb["id"]]["last_progress_chapter_number"] == 12
        assert by_id[tc["id"]]["last_progress_chapter_number"] is None
        assert list_plot_threads(conn, other_book["id"])[0]["status"] == "planned"

        # Kiểm qua lượt viết cổng AI giả tới done và error
        td = create_plot_thread(conn, book["id"], {"title": "Tuyến D", "status": "planned"})
        te = create_plot_thread(conn, book["id"], {"title": "Tuyến E", "status": "planned"})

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
                    "summary": "Lan kiểm tra cổng làng.",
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
            "chapter_summary": ("Lan bắt đầu lần theo manh mối ở cổng làng vào buổi sáng sớm. " * 5).strip(),
            "one_line": "Lan kiểm tra cổng làng.",
            "new_names": [],
            "ends_at": {"location": "Nhà trọ", "hanging": "Chờ trưa."},
        }

        ch11 = create_chapter(conn, book["id"], "C11")
        outline_d = _make_outline(char_ref, threads=[f"T-{td['id']}"])
        t_ok, _ = _make_queued_transport(
            [
                json.dumps(outline_d, ensure_ascii=False),
                draft_txt,
                json.dumps(sum_payload, ensure_ascii=False),
            ]
        )
        run_ok = create_writing_run(
            conn, ch11["id"], "Đẩy tuyến D", config=_TEST_AI_CONFIG, transport=t_ok
        )
        done_run = approve_outline(
            conn, run_ok["id"], outline_d, config=_TEST_AI_CONFIG, transport=t_ok
        )
        assert done_run["status"] == "done"

        by_id_after = {pt["id"]: pt for pt in list_plot_threads(conn, book["id"])}
        assert by_id_after[td["id"]]["status"] == "active"
        assert by_id_after[td["id"]]["last_progress_chapter_number"] == 11
        assert by_id_after[td["id"]]["opened_chapter_number"] == 11

        ch12 = create_chapter(conn, book["id"], "C12")
        outline_e = _make_outline(char_ref, threads=[f"T-{te['id']}"])
        t_err, _ = _make_queued_transport(
            [
                json.dumps(outline_e, ensure_ascii=False),
                (500, "Lỗi giả lập"),
            ]
        )
        run_err = create_writing_run(
            conn, ch12["id"], "Lỗi bước viết", config=_TEST_AI_CONFIG, transport=t_err
        )
        err_run = approve_outline(
            conn, run_err["id"], outline_e, config=_TEST_AI_CONFIG, transport=t_err
        )
        assert err_run["status"] == "error"

        by_id_err = {pt["id"]: pt for pt in list_plot_threads(conn, book["id"])}
        assert by_id_err[te["id"]]["status"] == "planned"
        assert by_id_err[te["id"]]["last_progress_chapter_number"] is None
    finally:
        conn.close()


def test_e_dormant_three_densities_and_preset(tmp_path: Path) -> None:
    """e) Ngủ quên theo 3 mật độ, tuyến sub, mốc opened, trạng thái/mốc trống, đổi preset."""
    conn = open_database(tmp_path / "e.db")
    try:
        book = create_book(conn, "Sách ngủ quên")
        t_main = create_plot_thread(
            conn, book["id"], {"title": "Chính 1", "level": "main", "status": "active"}
        )
        t_sub = create_plot_thread(
            conn, book["id"], {"title": "Phụ 1", "level": "sub", "status": "active"}
        )
        t_opened_only = create_plot_thread(
            conn,
            book["id"],
            {"title": "Chỉ có opened", "level": "main", "status": "active"},
        )
        t_planned = create_plot_thread(
            conn, book["id"], {"title": "Dự định", "level": "main", "status": "planned"}
        )
        t_done = create_plot_thread(
            conn, book["id"], {"title": "Đã xong", "level": "main", "status": "done"}
        )
        t_no_anchor = create_plot_thread(
            conn, book["id"], {"title": "Không mốc", "level": "main", "status": "active"}
        )

        conn.execute(
            "UPDATE plot_thread SET last_progress_chapter_number = 10 WHERE id IN (?, ?, ?, ?)",
            (t_main["id"], t_sub["id"], t_planned["id"], t_done["id"]),
        )
        conn.execute(
            "UPDATE plot_thread SET opened_chapter_number = 10 WHERE id = ?",
            (t_opened_only["id"],),
        )
        conn.commit()

        # balanced (8): 19 -> có (rest=8), 18 -> không (rest=7)
        update_preset(conn, book["id"], {"plot_density": "balanced"})
        h19 = get_plot_thread_health(conn, book["id"], chapter_number=19)
        dormant_ids_19 = {d["plot_thread_id"] for d in h19["dormant"]}
        assert t_main["id"] in dormant_ids_19
        assert t_opened_only["id"] in dormant_ids_19
        assert t_planned["id"] not in dormant_ids_19
        assert t_done["id"] not in dormant_ids_19
        assert t_no_anchor["id"] not in dormant_ids_19
        assert t_sub["id"] not in dormant_ids_19

        h18 = get_plot_thread_health(conn, book["id"], chapter_number=18)
        assert {d["plot_thread_id"] for d in h18["dormant"]} == set()

        # slice_of_life (12): 23 -> có, 22 -> không
        update_preset(conn, book["id"], {"plot_density": "slice_of_life"})
        assert t_main["id"] in {
            d["plot_thread_id"]
            for d in get_plot_thread_health(conn, book["id"], chapter_number=23)["dormant"]
        }
        assert t_main["id"] not in {
            d["plot_thread_id"]
            for d in get_plot_thread_health(conn, book["id"], chapter_number=22)["dormant"]
        }

        # driven (4): 15 -> có, 14 -> không
        update_preset(conn, book["id"], {"plot_density": "driven"})
        assert t_main["id"] in {
            d["plot_thread_id"]
            for d in get_plot_thread_health(conn, book["id"], chapter_number=15)["dormant"]
        }
        assert t_main["id"] not in {
            d["plot_thread_id"]
            for d in get_plot_thread_health(conn, book["id"], chapter_number=14)["dormant"]
        }

        # sub (40): 51 -> có (rest=40), 50 -> không (rest=39)
        h51 = get_plot_thread_health(conn, book["id"], chapter_number=51)
        assert t_sub["id"] in {d["plot_thread_id"] for d in h51["dormant"]}
        h50 = get_plot_thread_health(conn, book["id"], chapter_number=50)
        assert t_sub["id"] not in {d["plot_thread_id"] for d in h50["dormant"]}

        # Đổi preset main_rest_balanced = 5 -> chương 16 có, 15 không
        update_preset(
            conn,
            book["id"],
            {
                "plot_density": "balanced",
                "plot_thread_limits": {"main_rest_balanced": 5},
            },
        )
        assert t_main["id"] in {
            d["plot_thread_id"]
            for d in get_plot_thread_health(conn, book["id"], chapter_number=16)["dormant"]
        }
        assert t_main["id"] not in {
            d["plot_thread_id"]
            for d in get_plot_thread_health(conn, book["id"], chapter_number=15)["dormant"]
        }
    finally:
        conn.close()


def test_f_outline_context_pack_lines(tmp_path: Path) -> None:
    """f) Dòng tuyến và dòng ngủ quên trong gói outline."""
    conn = open_database(tmp_path / "f.db")
    try:
        book = create_book(conn, "Sách gói outline")
        create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        t_main = create_plot_thread(
            conn,
            book["id"],
            {
                "title": "Án mất trộm",
                "level": "main",
                "stakes": "high",
                "question": "Ai lấy hộp ngọc?",
                "status": "active",
            },
        )
        t_sub = create_plot_thread(
            conn,
            book["id"],
            {"title": "Vườn hoa sau", "level": "sub", "stakes": "low", "status": "active"},
        )
        t_fresh = create_plot_thread(
            conn,
            book["id"],
            {"title": "Tin đồn chợ", "level": "main", "stakes": "medium", "status": "active"},
        )
        conn.execute(
            "UPDATE plot_thread SET last_progress_chapter_number = 1 WHERE id IN (?, ?)",
            (t_main["id"], t_sub["id"]),
        )
        conn.execute(
            "UPDATE plot_thread SET last_progress_chapter_number = 41 WHERE id = ?",
            (t_fresh["id"],),
        )
        conn.commit()

        ch = create_chapter(conn, book["id"], "Chương mới")
        conn.execute("UPDATE chapter SET number = 42 WHERE id = ?", (ch["id"],))
        conn.commit()

        pack = build_context_pack(conn, ch["id"], "outline")
        text = pack["text"]

        assert (
            f"- T-{t_main['id']} Án mất trộm (đang chạy, tuyến chính, độ nặng cao) — câu hỏi: Ai lấy hộp ngọc?"
            in text
        )
        assert (
            f"- Tuyến T-{t_main['id']} Án mất trộm đã 40 chương chưa được đẩy: "
            "cần được đẩy ở chương này (ít nhất một nhịp cốt truyện cho nó)."
            in text
        )
        sub_line = f"- Tuyến T-{t_sub['id']} Vườn hoa sau đã 40 chương chưa tiến."
        assert sub_line in text
        assert f"Tuyến T-{t_sub['id']} Vườn hoa sau" + " đã 40 chương chưa được đẩy" not in text
        assert f"Tuyến T-{t_fresh['id']}" not in text
    finally:
        conn.close()


def test_g_open_thread_count_warnings(tmp_path: Path) -> None:
    """g) Cảnh báo số tuyến quá ngưỡng ở get_plot_thread_health và bước outline."""
    conn = open_database(tmp_path / "g.db")
    try:
        book = create_book(conn, "Sách cảnh báo số tuyến")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        char_ref = f"C-{lan['id']}"

        # 3 main active -> không cảnh báo
        m_ids = [
            create_plot_thread(
                conn,
                book["id"],
                {"title": f"Chính {i}", "level": "main", "status": "active"},
            )["id"]
            for i in range(1, 4)
        ]
        # Thêm 1 main planned -> vẫn 3 active -> không cảnh báo
        create_plot_thread(
            conn,
            book["id"],
            {"title": "Chính dự định", "level": "main", "status": "planned"},
        )
        # 8 sub active -> không cảnh báo
        for i in range(1, 9):
            create_plot_thread(
                conn,
                book["id"],
                {"title": f"Phụ {i}", "level": "sub", "status": "active"},
            )
        assert get_plot_thread_health(conn, book["id"])["warnings"] == []

        # 4 main active & 9 sub active -> có 2 cảnh báo đúng thứ tự main trước sub
        create_plot_thread(
            conn, book["id"], {"title": "Chính 4", "level": "main", "status": "active"}
        )
        create_plot_thread(
            conn, book["id"], {"title": "Phụ 9", "level": "sub", "status": "active"}
        )
        warnings = get_plot_thread_health(conn, book["id"])["warnings"]
        assert warnings == [
            {
                "code": "thread_count",
                "message": "Đang có 4 tuyến chính đang chạy (nên không quá 3). Cân nhắc gộp hoặc khép bớt một tuyến chính.",
            },
            {
                "code": "thread_count",
                "message": "Đang có 9 tuyến phụ đang chạy (nên không quá 8). Cân nhắc khép bớt tuyến phụ đã xong việc.",
            },
        ]

        # Kiểm bước outline (cổng AI giả) gắn thread_count vào warnings
        ch = create_chapter(conn, book["id"], "Chương 1")
        outline = _make_outline(char_ref, threads=[f"T-{m_ids[0]}"])
        t_mock, _ = _make_queued_transport([json.dumps(outline, ensure_ascii=False)])
        run = create_writing_run(
            conn, ch["id"], "Dàn ý", config=_TEST_AI_CONFIG, transport=t_mock
        )
        steps = [
            s
            for s in list_writing_steps(conn, chapter_id=ch["id"])
            if s["writing_run_id"] == run["id"]
        ]
        step_warnings = steps[0]["gate_results_json"][0]["warnings"]
        tc_warnings = [w for w in step_warnings if w["code"] == "thread_count"]
        assert len(tc_warnings) == 2
    finally:
        conn.close()


def test_h_arc_close_report(tmp_path: Path) -> None:
    """h) Báo cáo đóng arc: khoảng chương, số mở/đóng, danh sách tuyến mở, lỗi khi gọi với hồi."""
    conn = open_database(tmp_path / "h.db")
    try:
        book = create_book(conn, "Sách báo cáo arc")
        ch1 = create_chapter(conn, book["id"], "C1")
        ch20 = create_chapter(conn, book["id"], "C20")
        conn.execute("UPDATE chapter SET number = 20 WHERE id = ?", (ch20["id"],))
        conn.commit()

        act1_id = get_chapter_plot_unit_id(conn, ch1["id"])
        assert act1_id is not None
        set_chapter_plot_unit(conn, ch20["id"], act1_id)
        arc1 = next(u for u in list_plot_units(conn, book["id"]) if u["level"] == "arc")

        # Tuyến 1: mở chương 3 (đang chạy) -> trong khoảng 1..20, mở
        t1 = create_plot_thread(
            conn, book["id"], {"title": "Mở trong arc", "level": "main", "status": "active"}
        )
        update_plot_thread(conn, t1["id"], {"opened_chapter_number": 3})

        # Tuyến 2: mở chương 25 (planned) -> ngoài khoảng, mở
        t2 = create_plot_thread(
            conn, book["id"], {"title": "Mở ngoài arc", "level": "sub", "status": "planned"}
        )
        update_plot_thread(conn, t2["id"], {"opened_chapter_number": 25})

        # Tuyến 3: đóng chương 15 (done) -> trong khoảng, không còn mở
        t3 = create_plot_thread(
            conn, book["id"], {"title": "Đóng trong arc", "level": "sub", "status": "done"}
        )
        update_plot_thread(conn, t3["id"], {"closed_chapter_number": 15})

        report = build_arc_close_report(conn, arc1["id"])
        assert report["opened_in_arc"] == 1
        assert report["closed_in_arc"] == 1
        assert report["open_threads"] == [
            {"plot_thread_id": t1["id"], "title": "Mở trong arc", "level": "main"},
            {"plot_thread_id": t2["id"], "title": "Mở ngoài arc", "level": "sub"},
        ]

        # Arc rỗng không có chương -> 0, 0
        arc2 = create_plot_unit(conn, book["id"], {"level": "arc", "title": "Arc rỗng"})
        empty_report = build_arc_close_report(conn, arc2["id"])
        assert empty_report["opened_in_arc"] == 0
        assert empty_report["closed_in_arc"] == 0

        with pytest.raises(ValueError, match=r"^Báo cáo đóng chỉ có cho arc\.$"):
            build_arc_close_report(conn, act1_id)

        with pytest.raises(LookupError):
            build_arc_close_report(conn, 99999)
    finally:
        conn.close()


def test_i_api_endpoints(tmp_path: Path) -> None:
    """i) API plot_thread_health, close_report và PUT /api/plot_threads/{id} với ô mới."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách API tuyến"}).json()["id"]
    client.post(f"/api/books/{book_id}/chapters", json={"title": "C1"})

    # Tạo & sửa tuyến với question, level, stakes, opened/closed_chapter_number
    res_create = client.post(
        f"/api/books/{book_id}/plot_threads",
        json={
            "title": "Tuyến chính",
            "status": "active",
            "level": "main",
            "stakes": "high",
            "question": "Mục tiêu cuối?",
        },
    )
    assert res_create.status_code == 201
    pt = res_create.json()
    assert pt["level"] == "main"
    assert pt["stakes"] == "high"
    assert pt["question"] == "Mục tiêu cuối?"

    res_upd = client.put(
        f"/api/plot_threads/{pt['id']}",
        json={
            "question": "Câu hỏi mới?",
            "level": "sub",
            "stakes": "low",
            "opened_chapter_number": 1,
            "closed_chapter_number": 5,
        },
    )
    assert res_upd.status_code == 200
    upd = res_upd.json()
    assert upd["question"] == "Câu hỏi mới?"
    assert upd["level"] == "sub"
    assert upd["stakes"] == "low"
    assert upd["opened_chapter_number"] == 1
    assert upd["closed_chapter_number"] == 5

    # plot_thread_health
    res_h1 = client.get(f"/api/books/{book_id}/plot_thread_health")
    assert res_h1.status_code == 200
    assert res_h1.json()["chapter_number"] == 1

    res_h2 = client.get(f"/api/books/{book_id}/plot_thread_health?chapter_number=50")
    assert res_h2.status_code == 200
    assert res_h2.json()["chapter_number"] == 50
    assert len(res_h2.json()["dormant"]) == 1

    assert client.get(f"/api/books/{book_id}/plot_thread_health?chapter_number=-1").status_code == 400
    assert client.get("/api/books/99999/plot_thread_health").status_code == 404

    # close_report
    units = client.get(f"/api/books/{book_id}/plot_units").json()
    arc_id = next(u["id"] for u in units if u["level"] == "arc")
    act_id = next(u["id"] for u in units if u["level"] == "act")

    res_rep = client.get(f"/api/plot_units/{arc_id}/close_report")
    assert res_rep.status_code == 200
    assert "open_threads" in res_rep.json()
    assert client.get(f"/api/plot_units/{act_id}/close_report").status_code == 400
    assert client.get("/api/plot_units/99999/close_report").status_code == 404


def test_j_ui_static_checks() -> None:
    """j) Kiểm tĩnh chữ giao diện và không dùng API DOM không an toàn ở 3 file JS."""
    plot_threads_js = (_REPO_ROOT / "web" / "js" / "plot_threads.js").read_text(
        encoding="utf-8"
    )
    findings_js = (_REPO_ROOT / "web" / "js" / "findings.js").read_text(
        encoding="utf-8"
    )
    plot_units_js = (_REPO_ROOT / "web" / "js" / "plot_units.js").read_text(
        encoding="utf-8"
    )

    for token in (
        "Câu hỏi của tuyến",
        "Mức",
        "Chính",
        "Phụ",
        "Độ nặng",
        "Thấp",
        "Vừa",
        "Cao",
        "Chương mở",
        "Chương đóng",
        "Cần để ý",
        "Đang tiến bình thường",
        "th_last",
        "th_dormant",
        "plot_thread_health",
    ):
        assert token in plot_threads_js

    assert "mạch ngầm" in plot_units_js or "tuyến" in plot_units_js
    assert "Tuyến truyện" in findings_js

    assert "close_report" in plot_units_js
    assert "ah_arc_report" in plot_units_js

    for name, src in (
        ("plot_threads.js", plot_threads_js),
        ("findings.js", findings_js),
        ("plot_units.js", plot_units_js),
    ):
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
            assert forbidden not in src, f"{name} chứa {forbidden}"
        expected_style_count = 1 if name == "plot_threads.js" else 0
        assert src.count(".style.") == expected_style_count, f"{name} thêm .style."
