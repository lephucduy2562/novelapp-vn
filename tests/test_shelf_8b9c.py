"""Kiểm thử X1 cho GD8b-NV09c: API GET /api/shelf và POST /api/books nguyên tử."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import sqlite3
from typing import Any

from fastapi.testclient import TestClient

from app import storage, world
from app.main import create_app


def _setup(tmp_path: Path) -> tuple[TestClient, Path, sqlite3.Connection]:
    db_path = tmp_path / "shelf_8b9c.db"
    cfg_path = tmp_path / "cfg.toml"
    app = create_app(database_path=db_path, config_path=cfg_path)
    client = TestClient(app)
    resp = client.post("/api/auth/setup", json={"password": "MatKhauThu123!"})
    assert resp.status_code == 204
    conn = storage.open_database(db_path)
    return client, db_path, conn


def _insert_run(
    conn: sqlite3.Connection,
    chapter_id: int,
    status: str,
    created_at: str,
    failed_status: str | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
        "VALUES (?, 'd', ?, ?, '', ?)",
        (chapter_id, status, failed_status, created_at),
    )
    conn.commit()
    return int(cur.lastrowid)


def _insert_proposal(
    conn: sqlite3.Connection,
    book_id: int,
    chapter_version_id: int,
    kind: str,
    payload_json: str,
    status: str = "pending",
    character_id: int | None = None,
    created_at: str = "2026-12-23T01:00:00Z",
) -> int:
    cur = conn.execute(
        "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at),
    )
    conn.commit()
    return int(cur.lastrowid)


def test_shelf_matches_overview_for_30_random_books(tmp_path: Path) -> None:
    """Ít nhất 30 sách tạo ngẫu nhiên: mọi số liệu trên GET /api/shelf khớp tuyệt đối Tổng quan."""
    client, _db_path, conn = _setup(tmp_path)
    rng = random.Random(8930)
    try:
        for i in range(32):
            book = storage.create_book(conn, f"Sách thử {i}", f"Mô tả {i}")
            bid = book["id"]

            # Ngẫu nhiên có hồi hoặc không
            act_ids: list[int] = []
            if rng.random() < 0.7:
                arc = world.create_plot_unit(conn, bid, {"level": "arc", "title": "Arc 1"})
                for j in range(rng.randint(1, 3)):
                    act_title = "" if j == 1 and rng.random() < 0.3 else (
                        f"Hồi {j + 1} riêng" if rng.random() < 0.3 else f"Chặng {j + 1}"
                    )
                    act = world.create_plot_unit(
                        conn,
                        bid,
                        {
                            "level": "act",
                            "parent_id": arc["id"],
                            "title": act_title,
                            "planned_chapters": rng.choice([None, 2, 4, 6]),
                        },
                    )
                    act_ids.append(act["id"])
                if len(act_ids) >= 2 and rng.random() < 0.5:
                    units_map = {u["id"]: u for u in world.list_plot_units(conn, bid)}
                    first_act = units_map.get(act_ids[0])
                    if first_act and first_act.get("status") == "active":
                        world.close_plot_unit(conn, act_ids[0])
                    elif first_act and first_act.get("status") == "planned":
                        world.open_plot_unit(conn, act_ids[0])
                        world.close_plot_unit(conn, act_ids[0])
                if len(act_ids) >= 2 and rng.random() < 0.5:
                    units_map = {u["id"]: u for u in world.list_plot_units(conn, bid)}
                    second_act = units_map.get(act_ids[1])
                    if second_act and second_act.get("status") == "planned":
                        world.open_plot_unit(conn, act_ids[1])

            # Ngẫu nhiên các chương (có chữ, rỗng, chỉ khoảng trắng, chưa lưu, đã xóa)
            n_chaps = rng.randint(0, 6)
            chap_objs: list[dict[str, Any]] = []
            for k in range(n_chaps):
                ch = storage.create_chapter(conn, bid, f"Chương {k + 1}")
                if act_ids and rng.random() < 0.75:
                    conn.execute(
                        "UPDATE chapter SET plot_unit_id = ? WHERE id = ?",
                        (rng.choice(act_ids), ch["id"]),
                    )
                    conn.commit()
                mode = rng.choice(["text", "text", "empty", "ws", "none"])
                if mode == "text":
                    storage.save_chapter_content(conn, ch["id"], f"Nội dung chương {k + 1}.")
                elif mode == "empty":
                    storage.save_chapter_content(conn, ch["id"], "")
                elif mode == "ws":
                    storage.save_chapter_content(conn, ch["id"], "   \n\t \u00a0 ")
                ch = storage.get_chapter(conn, ch["id"])
                assert ch is not None
                if mode == "text" and rng.random() < 0.35:
                    conn.execute(
                        "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
                        (ch["current_chapter_version_id"], ch["id"]),
                    )
                    conn.commit()
                    if rng.random() < 0.5:
                        storage.save_chapter_content(conn, ch["id"], f"Sửa chương {k + 1}.")
                if rng.random() < 0.2:
                    conn.execute(
                        "UPDATE chapter SET ledger_undone_pending = 1 WHERE id = ?",
                        (ch["id"],),
                    )
                    conn.commit()
                if rng.random() < 0.15:
                    conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch["id"],))
                    conn.commit()
                else:
                    chap_objs.append(storage.get_chapter(conn, ch["id"]))

            # Ngẫu nhiên trạng thái lượt viết
            if chap_objs and rng.random() < 0.6:
                target_ch = rng.choice(chap_objs)
                st = rng.choice(
                    ["awaiting_outline_approval", "error", "drafting", "done"]
                )
                _insert_run(
                    conn,
                    target_ch["id"],
                    st,
                    "2026-12-23T08:00:00+07:00",
                    failed_status="drafting" if st == "error" else None,
                )

        shelf = client.get("/api/shelf").json()
        shelf_by_id = {b["id"]: b for b in shelf["books"]}
        assert len(shelf_by_id) == 32
        assert shelf["trashed_books"] == []

        for bid, sb in shelf_by_id.items():
            ov_resp = client.get(f"/api/books/{bid}/overview")
            assert ov_resp.status_code == 200
            ov = ov_resp.json()

            pc = ov["progress_counts"]
            assert sb["written_chapter_count"] == pc["written_chapter_count"], f"book {bid}"
            assert sb["planned_total_chapters"] == pc["planned_total_chapters"], f"book {bid}"
            assert sb["next_chapter_id"] == ov["next_chapter_id"], f"book {bid}"
            assert sb["next_chapter_number"] == ov["next_chapter_number"], f"book {bid}"
            assert sb["previous_resave_chapter"] == ov["previous_resave_chapter"], f"book {bid}"
            assert sb["current_act_number"] == pc["current_act_number"], f"book {bid}"

            if pc["current_act_number"] is not None:
                cur_act = next(
                    a for a in ov["plot_units"] if a["act_number"] == pc["current_act_number"]
                )
                assert sb["current_act_title"] == cur_act["display_title"], f"book {bid}"
            else:
                assert sb["current_act_title"] is None, f"book {bid}"
    finally:
        conn.close()


def test_shelf_last_edited_at_sources_and_mixed_timezones(tmp_path: Path) -> None:
    """Sách lên đầu khi sửa chương, tạo lượt viết, sửa Thế giới, hồ sơ nhân vật, cặp nhân vật — so theo thời điểm thật."""
    client, _db_path, conn = _setup(tmp_path)
    try:
        b1 = storage.create_book(conn, "B1", "")
        b2 = storage.create_book(conn, "B2", "")
        b3 = storage.create_book(conn, "B3", "")
        b4 = storage.create_book(conn, "B4", "")
        b5 = storage.create_book(conn, "B5", "")

        base_local = "2026-12-23T10:00:00+07:00"  # = 03:00:00Z
        for b in (b1, b2, b3, b4, b5):
            conn.execute(
                "UPDATE book SET created_at = ?, updated_at = ? WHERE id = ?",
                (base_local, base_local, b["id"]),
            )
        conn.commit()

        # B1: chapter_version ở 10:10+07:00 (03:10Z)
        ch1 = storage.create_chapter(conn, b1["id"], "C1")
        v1 = storage.save_chapter_content(conn, ch1["id"], "Chữ")
        conn.execute(
            "UPDATE chapter_version SET created_at = '2026-12-23T10:10:00+07:00' WHERE id = ?",
            (v1["id"],),
        )
        # B2: writing_run ở 10:20+07:00 (03:20Z)
        ch2 = storage.create_chapter(conn, b2["id"], "C1")
        _insert_run(conn, ch2["id"], "drafting", "2026-12-23T10:20:00+07:00")

        # B3: author_edit kiểu UTC Z ở 03:30:00Z (= 10:30+07:00, mới hơn 10:20+07:00!)
        # Chú ý nếu so chuỗi thì '03:30:00Z' < '10:20:00+07:00' — sai 7 tiếng!
        conn.execute(
            "INSERT INTO author_edit (book_id, target_table, target_id, field, action, before_json, after_json, created_at) "
            "VALUES (?, 'setting_profile', ?, 'temporal_era', 'update', 'null', '\"contemporary_modern\"', '2026-12-23T03:30:00Z')",
            (b3["id"], b3["id"]),
        )

        # B4: character_core_version ở 03:40:00Z (= 10:40+07:00)
        c4 = world.create_character(conn, b4["id"], {"name": "Lan", "tier": "main"})
        conn.execute(
            "INSERT INTO character_core_version (character_id, field, value, source, confirmed, created_at) "
            "VALUES (?, 'identity', 'Thợ rèn', 'manual', 1, '2026-12-23T03:40:00Z')",
            (c4["id"],),
        )

        # B5: character_pair ở 03:50:00Z (= 10:50+07:00)
        c5a = world.create_character(conn, b5["id"], {"name": "An", "tier": "main"})
        c5b = world.create_character(conn, b5["id"], {"name": "Bình", "tier": "support"})
        conn.execute(
            "INSERT INTO character_pair (book_id, first_character_id, second_character_id, updated_at) "
            "VALUES (?, ?, ?, '2026-12-23T03:50:00Z')",
            (b5["id"], min(c5a["id"], c5b["id"]), max(c5a["id"], c5b["id"])),
        )
        # Và thêm 1 writing_run cũ hơn kiểu +07:00 trong cùng sách B5 để kiểm trộn 2 kiểu giờ trong 1 sách
        ch5 = storage.create_chapter(conn, b5["id"], "C1")
        _insert_run(conn, ch5["id"], "done", "2026-12-23T09:59:00+07:00")
        conn.commit()

        # Chương đã xóa có chapter_version mới hơn cũng không được kéo B1 lên đầu
        ch1_del = storage.create_chapter(conn, b1["id"], "Đã xóa")
        v1_del = storage.save_chapter_content(conn, ch1_del["id"], "Chữ xóa")
        conn.execute(
            "UPDATE chapter_version SET created_at = '2026-12-23T23:59:00+07:00' WHERE id = ?",
            (v1_del["id"],),
        )
        conn.commit()
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch1_del["id"],))
        conn.commit()

        data = client.get("/api/shelf").json()
        order = [b["title"] for b in data["books"]]
        assert order == ["B5", "B4", "B3", "B2", "B1"]
        assert data["books"][0]["last_edited_at"] == "2026-12-23T03:50:00Z"
        assert data["books"][2]["last_edited_at"] == "2026-12-23T03:30:00Z"
        assert data["books"][4]["last_edited_at"] == "2026-12-23T10:10:00+07:00"

        # Kiểm thùng rác xếp theo updated_at mới trước
        storage.delete_book(conn, b1["id"])
        conn.execute(
            "UPDATE book SET updated_at = '2026-12-23T11:00:00+07:00' WHERE id = ?",
            (b1["id"],),
        )
        storage.delete_book(conn, b2["id"])
        conn.execute(
            "UPDATE book SET updated_at = '2026-12-23T05:00:00Z' WHERE id = ?",  # 12:00+07:00
            (b2["id"],),
        )
        conn.commit()
        data2 = client.get("/api/shelf").json()
        assert [t["title"] for t in data2["trashed_books"]] == ["B2", "B1"]
    finally:
        conn.close()


def test_shelf_waiting_item_priority_middle_locked_and_superseded(tmp_path: Path) -> None:
    """Đủ 4 kind của waiting_item, đúng thứ tự ưu tiên, bỏ qua lỗi chương giữa, bỏ đề xuất superseded."""
    client, _db_path, conn = _setup(tmp_path)
    try:
        def _book_with_chapters(title: str, count: int) -> tuple[int, list[dict[str, Any]]]:
            b = storage.create_book(conn, title, "")
            chs = []
            for idx in range(count):
                ch = storage.create_chapter(conn, b["id"], f"C{idx + 1}")
                v = storage.save_chapter_content(conn, ch["id"], f"Nội dung {idx + 1}")
                chs.append({"id": ch["id"], "number": ch["number"], "ver_id": v["id"]})
            return b["id"], chs

        # Ưu tiên: outline_waiting thắng tất cả
        b_out, chs = _book_with_chapters("Outline", 3)
        c_char = world.create_character(conn, b_out, {"name": "A", "tier": "main"})
        _insert_proposal(conn, b_out, chs[0]["ver_id"], "core_change", '{"field":"identity","value":"x"}', character_id=c_char["id"])
        _insert_run(conn, chs[1]["id"], "drafting", "2026-12-23T01:00:00Z")
        _insert_run(conn, chs[2]["id"], "error", "2026-12-23T01:00:00Z", failed_status="drafting")
        _insert_run(conn, chs[0]["id"], "awaiting_outline_approval", "2026-12-23T01:00:00Z")
        _insert_run(conn, chs[1]["id"], "awaiting_outline_approval", "2026-12-23T02:00:00Z")

        # run_error bỏ qua chương đã khóa (middle_locked), thắng run_running và proposals
        b_err_lock, chs_el = _book_with_chapters("ErrLocked", 2)
        _insert_run(conn, chs_el[0]["id"], "error", "2026-12-23T01:00:00Z", failed_status="drafting")
        _insert_run(conn, chs_el[1]["id"], "refining", "2026-12-23T01:00:00Z")

        # run_error thật ở chương mới nhất thắng run_running
        b_err, chs_e = _book_with_chapters("ErrReal", 2)
        _insert_run(conn, chs_e[0]["id"], "drafting", "2026-12-23T01:00:00Z")
        _insert_run(conn, chs_e[1]["id"], "error", "2026-12-23T01:00:00Z", failed_status="drafting")

        # proposals_waiting: loại superseded, lấy chương số lớn nhất có proposal còn hiệu lực
        b_prop, chs_p = _book_with_chapters("Props", 3)
        cp = world.create_character(conn, b_prop, {"name": "B", "tier": "main"})
        # cùng chủ thể core_change(B, identity) -> chỉ tính bản ở chương 2 (bản chương 1 superseded)
        _insert_proposal(conn, b_prop, chs_p[0]["ver_id"], "core_change", '{"field":"identity","value":"old"}', character_id=cp["id"])
        _insert_proposal(conn, b_prop, chs_p[1]["ver_id"], "core_change", '{"field":"identity","value":"new"}', character_id=cp["id"])
        # thêm 1 đề xuất khác loại ở chương 1 -> vẫn còn hiệu lực -> tổng = 2, chương lớn nhất = 2
        _insert_proposal(conn, b_prop, chs_p[0]["ver_id"], "core_change", '{"field":"fear","value":"sấm"}', character_id=cp["id"])
        # đề xuất đã accepted ở chương 3 -> không tính
        _insert_proposal(conn, b_prop, chs_p[2]["ver_id"], "core_change", '{"field":"limits","value":"y"}', status="accepted", character_id=cp["id"])

        data = client.get("/api/shelf").json()
        by_title = {b["title"]: b for b in data["books"]}

        assert by_title["Outline"]["waiting_item"] == {
            "kind": "outline_waiting",
            "chapter_id": chs[1]["id"],
            "chapter_number": 2,
            "count": None,
        }
        assert by_title["ErrLocked"]["waiting_item"] == {
            "kind": "run_running",
            "chapter_id": chs_el[1]["id"],
            "chapter_number": 2,
            "count": None,
        }
        assert by_title["ErrReal"]["waiting_item"] == {
            "kind": "run_error",
            "chapter_id": chs_e[1]["id"],
            "chapter_number": 2,
            "count": None,
        }
        assert by_title["Props"]["waiting_item"] == {
            "kind": "proposals_waiting",
            "chapter_id": chs_p[1]["id"],
            "chapter_number": 2,
            "count": 2,
        }
    finally:
        conn.close()


def test_pending_proposals_of_trashed_people_are_hidden_everywhere(tmp_path: Path) -> None:
    """Người vào thùng rác thì đề xuất đang chờ của họ ẩn ở mọi nơi, lấy lại thì hiện lại, dữ liệu không đổi."""
    client, _db_path, conn = _setup(tmp_path)
    try:
        bid = storage.create_book(conn, "Sách", "")["id"]
        ch = storage.create_chapter(conn, bid, "C1")
        ver = storage.save_chapter_content(conn, ch["id"], "Nội dung")["id"]
        a, b, c = (world.create_character(conn, bid, {"name": n, "tier": "main"})["id"] for n in ("An", "Bình", "Chi"))

        def _add(kind: str, character_id: int | None, status: str = "pending", **payload: Any) -> int:
            return _insert_proposal(conn, bid, ver, kind, json.dumps(payload), status, character_id)

        terms = {"self_term": "tôi", "listener_term": "anh"}
        of_b = {
            _add("address_new", a, listener_character_id=b, **terms),
            _add("address_new", b, listener_character_id=a, **terms),
            _add("address_change", c, listener_character_id=b, address_term_id=1, **terms),
            _add("bond_new", None, first_character_id=a, second_character_id=b),
            _add("bond_new", None, first_character_id=b, second_character_id=c),
            _add("core_change", b, field="fear", to="sấm"),
            _add("core_draft", b, plot_unit_id=1, fields={}),
        }
        of_a_c = {
            _add("address_new", a, listener_character_id=c, **terms),
            _add("bond_new", None, first_character_id=a, second_character_id=c),
        }
        always = {
            _add("character_new", b, name="Bình"),
            _add("thread_close", None, plot_thread_id=1),
            _add("address_change", a, "accepted", listener_character_id=b, address_term_id=1, **terms),
            _add("core_change", b, "dismissed", field="limits", to="y"),
        }
        rows_before = [tuple(r) for r in conn.execute("SELECT * FROM proposal ORDER BY id")]

        def _check(expected: set[int]) -> None:
            in_chapter = client.get(f"/api/chapters/{ch['id']}/proposals").json()
            assert {p["id"] for p in in_chapter} == expected
            pending = {p["id"] for p in in_chapter if p["status"] == "pending"}
            assert {p["id"] for p in client.get(f"/api/books/{bid}/proposals").json()} == pending
            overview = client.get(f"/api/books/{bid}/overview").json()
            assert (overview["pending_proposal_count"], overview["check_work_count"]) == (len(pending),) * 2
            assert sum(i["count"] for i in overview["waiting_items"] if i["kind"].endswith("_proposals")) == len(pending)
            assert overview["chapters"][0]["pending_proposal_count"] == len(pending)
            shelf = client.get("/api/shelf").json()["books"][0]
            assert shelf["waiting_item"]["count"] == len(pending)
            assert {p["id"] for p in world.list_book_proposals(conn, bid, include_superseded=True)} == expected

        _check(of_b | of_a_c | always)
        assert client.delete(f"/api/characters/{b}").status_code == 204
        _check(of_a_c | always)
        assert client.delete(f"/api/characters/{a}").status_code == 204
        _check(always)
        assert client.post(f"/api/characters/{b}/undelete").status_code == 204
        assert client.post(f"/api/characters/{a}/undelete").status_code == 204
        _check(of_b | of_a_c | always)
        assert [tuple(r) for r in conn.execute("SELECT * FROM proposal ORDER BY id")] == rows_before

        # Xóa hẳn: dòng nhắc tới người ấy ở phần nội dung vẫn còn trong dữ liệu nhưng không hiện.
        assert client.delete(f"/api/characters/{c}").status_code == 204
        assert client.post(f"/api/characters/{c}/purge").status_code == 204
        left = {p["id"] for p in client.get(f"/api/books/{bid}/proposals").json()}
        assert left & of_a_c == set()
        assert len(left & of_b) == 5
    finally:
        conn.close()


def test_shelf_sql_query_count_constant_across_chapters(tmp_path: Path) -> None:
    """Số câu SQL của GET /api/shelf không tăng theo số sách hay số chương."""
    from app.api.shelf import _build_shelf_payload

    _client, db_path, conn = _setup(tmp_path)
    try:
        def _count_queries() -> int:
            trace_conn = storage.open_database(db_path)
            queries: list[str] = []
            trace_conn.set_trace_callback(queries.append)
            try:
                _build_shelf_payload(trace_conn)
                return len(queries)
            finally:
                trace_conn.set_trace_callback(None)
                trace_conn.close()

        # Ít sách, ít chương
        b1 = storage.create_book(conn, "Nhỏ", "")
        for i in range(2):
            ch = storage.create_chapter(conn, b1["id"], f"C{i + 1}")
            storage.save_chapter_content(conn, ch["id"], "Chữ ngắn.")
        small_count = _count_queries()

        # Nhiều sách, nhiều chương
        for bi in range(4):
            b = storage.create_book(conn, f"Lớn {bi}", "")
            for ci in range(40):
                ch = storage.create_chapter(conn, b["id"], f"C{ci + 1}")
                storage.save_chapter_content(conn, ch["id"], "Chữ " * 200)
        large_count = _count_queries()

        assert small_count == large_count
    finally:
        conn.close()


def test_create_book_atomic_parts_errors_and_concurrency(tmp_path: Path) -> None:
    """POST /api/books: đủ/thiếu nguyên tử, params.part & index, author_edit trống, request_key đồng thời."""
    client, _db_path, conn = _setup(tmp_path)
    try:
        # 1. Chỉ gửi title, description như cũ
        r_simple = client.post("/api/books", json={"title": "Cơ bản", "description": "Mô tả"})
        assert r_simple.status_code == 201
        b_simple = r_simple.json()
        assert b_simple["title"] == "Cơ bản"

        # 2. Gửi đầy đủ các phần hợp lệ
        r_full = client.post(
            "/api/books",
            json={
                "title": "Đầy đủ",
                "description": "Đủ phần",
                "request_key": "rk-full-1",
                "setting_profile": {
                    "cultural_sphere": "vn_indigenous",
                    "temporal_era": "contemporary_modern",
                    "world_rule_mode": "mundane_realistic",
                    "narrative_pov": "first_person",
                    "calendar_kind": "solar",
                    "calendar_start_date": "1971-08-03",
                },
                "fixed_facts": ["Điều 1", "   ", "Điều 2"],
                "config_json": {
                    "chapter_length_words": 4200,
                    "plot_density": "driven",
                    "style_note": "Câu ngắn, rõ ràng.",
                },
            },
        )
        assert r_full.status_code == 201
        full_id = r_full.json()["id"]

        pf = client.get(f"/api/books/{full_id}/setting_profile").json()
        assert pf["cultural_sphere"] == "vn_indigenous"
        assert pf["calendar_start_date"] == "1971-08-03"

        facts = client.get(f"/api/books/{full_id}/fixed_facts").json()
        assert [f["content"] for f in facts] == ["Điều 1", "Điều 2"]
        assert all(f["author_only"] == 0 for f in facts)

        preset = client.get(f"/api/presets?book_id={full_id}").json()
        assert preset["config_json"] == {
            "chapter_length_words": 4200,
            "plot_density": "driven",
            "style_note": "Câu ngắn, rõ ràng.",
        }

        # Giá trị ban đầu không ghi vào Lịch sử sửa (author_edit)
        edit_cnt = conn.execute(
            "SELECT COUNT(*) FROM author_edit WHERE book_id = ?", (full_id,)
        ).fetchone()[0]
        assert edit_cnt == 0

        # 3. Hỏng ở từng part -> không sót cuốn nào và không giữ chỗ request_key
        before_count = len(storage.list_books(conn, include_deleted=True))

        # part = book
        r_err_book = client.post("/api/books", json={"title": "   ", "request_key": "rk-retry"})
        assert r_err_book.status_code == 400
        assert r_err_book.json()["code"] == "sh_title_need"
        assert r_err_book.json()["params"]["part"] == "book"

        # part = setting_profile
        r_err_pf = client.post(
            "/api/books",
            json={
                "title": "Hỏng PF",
                "request_key": "rk-retry",
                "setting_profile": {
                    "cultural_sphere": "vn_indigenous",
                    "temporal_era": "early_modern_transitional",
                },
            },
        )
        assert r_err_pf.status_code == 400
        assert r_err_pf.json()["code"] == "pf_era_mismatch"
        assert r_err_pf.json()["params"]["part"] == "setting_profile"

        # part = fixed_facts (dòng 2 quá 500 ký tự)
        r_err_ff = client.post(
            "/api/books",
            json={
                "title": "Hỏng FF",
                "request_key": "rk-retry",
                "fixed_facts": ["Ngắn", "x" * 501],
            },
        )
        assert r_err_ff.status_code == 400
        assert r_err_ff.json()["code"] == "cn_too_long"
        assert r_err_ff.json()["params"]["part"] == "fixed_facts"
        assert r_err_ff.json()["params"]["index"] == 2

        # part = config_json
        r_err_cfg = client.post(
            "/api/books",
            json={
                "title": "Hỏng CFG",
                "request_key": "rk-retry",
                "config_json": {"chapter_length_words": 100},
            },
        )
        assert r_err_cfg.status_code == 400
        assert r_err_cfg.json()["code"] == "set_len_range"
        assert r_err_cfg.json()["params"]["part"] == "config_json"

        # Không sót sách nào trong tủ sách lẫn thùng rác
        assert len(storage.list_books(conn, include_deleted=True)) == before_count

        # Gửi lại với cùng request_key 'rk-retry' sau khi các lần hỏng không giữ chỗ -> tạo thành công
        r_ok_retry = client.post("/api/books", json={"title": "Sách sau lỗi", "request_key": "rk-retry"})
        assert r_ok_retry.status_code == 201

        # 4. Hai lần gửi cùng lúc cùng request_key -> chỉ ra một cuốn
        def _send() -> int:
            r = client.post(
                "/api/books",
                json={"title": "Đồng thời", "request_key": "rk-concurrent"},
            )
            assert r.status_code == 201
            return int(r.json()["id"])

        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(lambda _i: _send(), range(2)))
        assert ids[0] == ids[1]
        concurrent_rows = conn.execute(
            "SELECT COUNT(*) FROM book WHERE title = 'Đồng thời'"
        ).fetchone()[0]
        assert concurrent_rows == 1
    finally:
        conn.close()


def test_shelf_two_unlocked_error_runs_picks_higher_chapter_number(tmp_path: Path) -> None:
    """10.2: Hai chương cùng dừng vì lỗi và đều chưa bị khóa -> chọn chương có số lớn hơn."""
    client, _db_path, conn = _setup(tmp_path)
    try:
        b = storage.create_book(conn, "Hai lỗi chưa khóa", "")
        c1 = storage.create_chapter(conn, b["id"], "Chương 1")
        c2 = storage.create_chapter(conn, b["id"], "Chương 2")
        # Cả hai chưa có current_chapter_version_id nên middle_locked đều False
        _insert_run(conn, c1["id"], "error", "2026-12-23T09:00:00Z", failed_status="outlining")
        _insert_run(conn, c2["id"], "error", "2026-12-23T08:00:00Z", failed_status="outlining")

        data = client.get("/api/shelf").json()
        assert data["books"][0]["waiting_item"] == {
            "kind": "run_error",
            "chapter_id": c2["id"],
            "chapter_number": 2,
            "count": None,
        }
    finally:
        conn.close()
