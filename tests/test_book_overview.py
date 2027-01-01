"""Kiểm thử X1: API GET /api/books/{book_id}/overview (chỉ đọc, 7 nhãn, hồi, đếm việc, việc nền)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.books import _build_book_overview
from app.main import create_app
from app.storage import (
    create_book,
    create_chapter,
    create_finding,
    delete_book,
    open_database,
    save_chapter_content,
    update_finding_status,
)
from app.world import (
    create_character,
    create_plot_unit,
    open_plot_unit,
    set_chapter_plot_unit,
)


def _setup_authed_client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    db_path = tmp_path / "overview_test.db"
    cfg_path = tmp_path / "config.toml"
    app = create_app(database_path=db_path, config_path=cfg_path)
    client = TestClient(app, raise_server_exceptions=False)
    res = client.post("/api/auth/setup", json={"password": "matkhau_hop_le_123"})
    assert res.status_code == 204
    return client, db_path, cfg_path


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_overview_read_only_and_404_and_deleted_book(tmp_path: Path) -> None:
    """Kiểm 404 có code, sách ở thùng rác trả 200 như GET /api/books/{id}, và API hoàn toàn chỉ đọc."""
    client, db_path, _cfg = _setup_authed_client(tmp_path)

    r_missing = client.get("/api/books/999999/overview")
    assert r_missing.status_code == 404
    assert r_missing.json()["code"] == "er_not_found"

    conn = open_database(db_path)
    try:
        book = create_book(conn, title="Sách thử nghiệm", description="Mô tả ngắn")
        book_id = int(book["id"])
        ch = create_chapter(conn, book_id, "Chương mở đầu", number=1)
        save_chapter_content(conn, int(ch["id"]), "Một đoạn chữ tiếng Việt đủ dài.", source="manual")

        changes_before = conn.total_changes
        overview_direct = _build_book_overview(conn, book_id)
        changes_after = conn.total_changes
        assert changes_after == changes_before
        assert overview_direct["book"]["id"] == book_id
    finally:
        conn.close()

    # So mã băm file DB trước và sau khi gọi HTTP GET /api/books/{id}/overview
    hash_before = _file_sha256(db_path)
    r_ok = client.get(f"/api/books/{book_id}/overview")
    assert r_ok.status_code == 200
    hash_after = _file_sha256(db_path)
    assert hash_after == hash_before

    # Sách trong thùng rác: giữ hành vi như GET /api/books/{book_id}
    conn = open_database(db_path)
    try:
        delete_book(conn, book_id)
    finally:
        conn.close()

    r_book = client.get(f"/api/books/{book_id}")
    r_ov_deleted = client.get(f"/api/books/{book_id}/overview")
    assert r_ov_deleted.status_code == r_book.status_code == 200
    assert r_ov_deleted.json()["book"]["deleted"] == 1


def test_overview_seven_chapter_labels_and_priority_order(tmp_path: Path) -> None:
    """Kiểm đủ 7 nhãn chương và luật ưu tiên khi nhiều điều kiện cùng đúng."""
    client, db_path, _cfg = _setup_authed_client(tmp_path)
    conn = open_database(db_path)
    try:
        book = create_book(conn, title="Bảy nhãn")
        book_id = int(book["id"])

        # Tạo 7 chương theo thứ tự tăng dần
        chapters = [
            create_chapter(conn, book_id, f"Chương {idx}", number=idx)
            for idx in range(1, 8)
        ]

        # Ch 1: done (ai_draft, không việc)
        save_chapter_content(conn, int(chapters[0]["id"]), "Chữ AI viết ở chương một.", source="ai_draft")

        # Ch 2: hand (manual, không việc)
        save_chapter_content(conn, int(chapters[1]["id"]), "Chữ tác giả tự viết ở chương hai.", source="manual")

        # Ch 3: issue (manual + 1 phát hiện mở -> issue thắng hand và done)
        v3 = save_chapter_content(conn, int(chapters[2]["id"]), "Chữ chương ba có phát hiện.", source="manual")
        create_finding(
            conn,
            int(v3["id"]),
            {
                "source": "refine",
                "severity": "observe",
                "advice": "Kiểm lặp từ.",
                "excerpt": "Chữ chương ba",
            },
        )

        # Ch 4: lỗi còn chạy tiếp được trước khi chương 5 có chữ, sau đó xét phát hiện.
        v4 = save_chapter_content(conn, int(chapters[3]["id"]), "Chữ chương bốn có lỗi.", source="manual")
        create_finding(
            conn,
            int(v4["id"]),
            {
                "source": "refine",
                "severity": "block",
                "advice": "Lỗi cần sửa.",
                "excerpt": "Chữ chương bốn",
            },
        )
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'Hướng 4', 'error', 'refining', 'Đã dừng theo yêu cầu.', '2026-12-18T10:00:00+07:00')",
            (int(chapters[3]["id"]),),
        )

        conn.commit()
        before = client.get(f"/api/books/{book_id}/overview").json()
        assert before["chapters"][3]["status_label"] == "err"

        # Ch 5: wait (awaiting_outline_approval + manual + 1 phát hiện mở -> wait thắng issue và hand)
        v5 = save_chapter_content(conn, int(chapters[4]["id"]), "Chữ chương năm chờ duyệt.", source="manual")
        create_finding(
            conn,
            int(v5["id"]),
            {
                "source": "refine",
                "severity": "observe",
                "advice": "Nên xem.",
                "excerpt": "Chữ chương năm",
            },
        )
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'Hướng 5', 'awaiting_outline_approval', NULL, '', '2026-12-18T10:01:00+07:00')",
            (int(chapters[4]["id"]),),
        )

        # Ch 6: run (drafting + manual + 1 phát hiện mở -> run thắng issue và hand)
        v6 = save_chapter_content(conn, int(chapters[5]["id"]), "Chữ chương sáu đang chạy.", source="manual")
        create_finding(
            conn,
            int(v6["id"]),
            {
                "source": "refine",
                "severity": "observe",
                "advice": "Nên xem.",
                "excerpt": "Chữ chương sáu",
            },
        )
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'Hướng 6', 'drafting', NULL, '', '2026-12-18T10:02:00+07:00')",
            (int(chapters[5]["id"]),),
        )

        # Giữ đủ bảy nhãn ngay cả khi chương 4 bị khóa.
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'Hướng 7', 'error', 'drafting', 'Lỗi nháp.', '2026-12-18T10:03:00+07:00')",
            (int(chapters[6]["id"]),),
        )
        create_chapter(conn, book_id, "Chương 8", number=8)
        conn.commit()
    finally:
        conn.close()

    res = client.get(f"/api/books/{book_id}/overview")
    assert res.status_code == 200
    data = res.json()

    labels_by_num = {ch["number"]: ch["status_label"] for ch in data["chapters"]}
    assert labels_by_num == {
        1: "done",
        2: "hand",
        3: "issue",
        4: "issue",
        5: "wait",
        6: "run",
        7: "err",
        8: "todo",
    }

    # Kiểm tra luật khóa xóa và viết lại
    by_num = {ch["number"]: ch for ch in data["chapters"]}
    assert by_num[1]["delete_allowed"] is False
    assert by_num[1]["delete_lock_code"] == "ch_delete_locked"
    assert by_num[1]["rewrite_allowed"] is False
    assert by_num[1]["rewrite_lock_code"] == "run_middle_locked"

    assert by_num[6]["delete_allowed"] is False
    assert by_num[6]["delete_lock_code"] == "ch_delete_run_active"
    assert by_num[6]["rewrite_allowed"] is False
    assert by_num[6]["rewrite_lock_code"] == "run_already"

    assert by_num[7]["delete_allowed"] is True
    assert by_num[7]["rewrite_allowed"] is False


def test_overview_counts_superseded_and_act_grouping(tmp_path: Path) -> None:
    """Kiểm đếm Kiểm tra/Nhân vật (lọc bản superseded), nhóm theo hồi có/không dự kiến, và sách không có hồi."""
    client, db_path, _cfg = _setup_authed_client(tmp_path)
    conn = open_database(db_path)
    try:
        # Sách 1: có hồi
        book = create_book(conn, title="Sách có hồi")
        book_id = int(book["id"])

        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Phần một"})
        act1 = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": int(arc["id"]), "title": "Khởi đầu"},
        )
        open_plot_unit(conn, int(act1["id"]))
        act2 = create_plot_unit(
            conn,
            book_id,
            {
                "level": "act",
                "parent_id": int(arc["id"]),
                "title": "Cao trào",
                "planned_chapters": 3,
            },
        )
        act3 = create_plot_unit(
            conn,
            book_id,
            {
                "level": "act",
                "parent_id": int(arc["id"]),
                "title": "Kết",
                "planned_chapters": None,
            },
        )

        ch1 = create_chapter(conn, book_id, "Chương một", number=1)
        set_chapter_plot_unit(conn, int(ch1["id"]), int(act1["id"]))
        v1 = save_chapter_content(conn, int(ch1["id"]), "Một hai ba bốn.", source="ai_draft")

        ch2 = create_chapter(conn, book_id, "Chương hai", number=2)
        set_chapter_plot_unit(conn, int(ch2["id"]), int(act2["id"]))
        v2 = save_chapter_content(conn, int(ch2["id"]), "Năm sáu bảy.", source="ai_draft")

        # Đóng hồi 1 sau khi có chương đã viết để kích thích gợi ý gộp hồi
        conn.execute("UPDATE plot_unit SET status = 'closed' WHERE id = ?", (int(act1["id"]),))

        char_a = create_character(conn, book_id, {"name": "An"})
        char_b = create_character(conn, book_id, {"name": "Bình"})

        # 2 phát hiện mở + 1 phát hiện đã xử lý
        create_finding(conn, int(v1["id"]), {"source": "refine", "severity": "observe", "advice": "Xem 1"})
        create_finding(conn, int(v2["id"]), {"source": "refine", "severity": "block", "advice": "Sửa 2"})
        f_done = create_finding(conn, int(v2["id"]), {"source": "refine", "severity": "suggest", "advice": "Đã xong"})
        update_finding_status(conn, int(f_done["id"]), "resolved")

        # 2 đề xuất cùng chủ thể cho char_a (field='now') -> bản ở chương 1 bị superseded, chỉ đếm 1!
        payload_core = json.dumps({"field": "now", "new": "Mệt"})
        conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'core_change', ?, ?, 'pending', '2026-12-18T10:00:00Z')",
            (book_id, int(v1["id"]), int(char_a["id"]), payload_core),
        )
        conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'core_change', ?, ?, 'pending', '2026-12-18T10:05:00Z')",
            (book_id, int(v2["id"]), int(char_a["id"]), payload_core),
        )
        # 1 đề xuất cho char_b
        conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'core_change', ?, ?, 'pending', '2026-12-18T10:06:00Z')",
            (book_id, int(v2["id"]), int(char_b["id"]), json.dumps({"field": "personality", "new": "Bình tĩnh"})),
        )
        # 1 đề xuất không gắn nhân vật (thread_close)
        conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'thread_close', NULL, ?, 'pending', '2026-12-18T10:07:00Z')",
            (book_id, int(v2["id"]), json.dumps({"plot_thread_id": 1})),
        )
        # 1 đề xuất đã nhận không được đếm
        conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'core_change', ?, ?, 'accepted', '2026-12-18T10:08:00Z')",
            (book_id, int(v1["id"]), int(char_b["id"]), json.dumps({"field": "goal", "new": "Đi"})),
        )
        conn.commit()

        # Sách 2: không có plot_unit nào
        book2 = create_book(conn, title="Sách không hồi")
        book2_id = int(book2["id"])
        conn.execute(
            "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chưa có hồi', 0)",
            (book2_id,),
        )
        conn.commit()
    finally:
        conn.close()

    res = client.get(f"/api/books/{book_id}/overview")
    assert res.status_code == 200
    data = res.json()

    # 2 open findings + 3 active non-superseded pending proposals = 5
    assert data["open_finding_count"] == 2
    assert data["pending_proposal_count"] == 3
    assert data["check_work_count"] == 5
    # 2 đề xuất gắn nhân vật (1 cho An sau lọc superseded, 1 cho Bình)
    assert data["character_proposal_count"] == 2

    assert data["has_acts"] is True
    assert len(data["plot_units"]) == 3
    pu1, pu2, pu3 = data["plot_units"]
    assert pu1["id"] == int(act1["id"])
    assert pu1["planned_chapter_numbers"] == []
    assert pu2["id"] == int(act2["id"])
    # Hồi 2 có 1 chương thật (ch2) và dự kiến 3 -> sinh thêm 2 số chương dự kiến [3, 4]
    assert pu2["planned_chapter_numbers"] == [3, 4]
    assert pu3["id"] == int(act3["id"])
    # Hồi 3 không có planned_chapters -> không sinh dòng dự kiến
    assert pu3["planned_chapter_numbers"] == []

    # Kiểm tra tổng số chữ đếm từ bản đang dùng (4 + 3 = 7)
    assert data["progress_counts"]["written_chapter_count"] == 2
    assert data["progress_counts"]["word_count"] == 7

    # Sách 2 không có hồi
    res2 = client.get(f"/api/books/{book2_id}/overview")
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["has_acts"] is False
    assert data2["plot_units"] == []
    assert len(data2["chapters"]) == 1


def test_overview_background_runs_and_waiting_items_order(tmp_path: Path) -> None:
    """Kiểm Máy đang làm cho Biên niên, Cập nhật sổ truyện, xong, lỗi và thứ tự Việc chờ bạn."""
    client, db_path, _cfg = _setup_authed_client(tmp_path)
    conn = open_database(db_path)
    try:
        book = create_book(conn, title="Việc nền")
        book_id = int(book["id"])

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        ch4 = create_chapter(conn, book_id, "Chương 4", number=4)
        ch5 = create_chapter(conn, book_id, "Chương 5", number=5)

        v1 = save_chapter_content(conn, int(ch1["id"]), "Chữ 1.", source="ai_draft")
        v2 = save_chapter_content(conn, int(ch2["id"]), "Chữ 2.", source="ai_draft")
        v3 = save_chapter_content(conn, int(ch3["id"]), "Chữ 3.", source="ai_draft")
        v4 = save_chapter_content(conn, int(ch4["id"]), "Chữ 4.", source="manual")

        # Đánh dấu ch4 cần lưu lại biên niên
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (int(v1["id"]), int(ch4["id"])),
        )

        # ch1: done
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'D1', 'done', NULL, '', '2026-12-18T08:00:00+07:00')",
            (int(ch1["id"]),),
        )
        # ch2: đang chạy summarizing
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'D2', 'summarizing', NULL, '', '2026-12-18T09:00:00+07:00')",
            (int(ch2["id"]),),
        )
        # ch4: lỗi ở updating_state (chương có chữ mới nhất)
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'D3', 'error', 'updating_state', 'AI trả về rỗng.', '2026-12-18T09:30:00+07:00')",
            (int(ch4["id"]),),
        )
        # ch5: lỗi ở drafting (không phải việc nền sau khi có chữ -> không lên Máy đang làm)
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'D5', 'error', 'drafting', 'Lỗi nháp.', '2026-12-18T09:45:00+07:00')",
            (int(ch5["id"]),),
        )
        # Thêm phát hiện suggest trên v2 và block trên v3
        create_finding(conn, int(v2["id"]), {"source": "refine", "severity": "suggest", "advice": "Gợi ý"})
        create_finding(conn, int(v3["id"]), {"source": "refine", "severity": "block", "advice": "Chặn"})
        conn.commit()
    finally:
        conn.close()

    res = client.get(f"/api/books/{book_id}/overview")
    assert res.status_code == 200
    data = res.json()

    bg = data["background_runs"]
    bg_states = {(item["chapter_number"], item["state"], item["status"]) for item in bg}
    assert (2, "running", "summarizing") in bg_states
    assert (4, "failed", "error") in bg_states
    assert (1, "done", "done") in bg_states
    # Lỗi ở drafting không nằm trong background_runs
    assert all(item["chapter_number"] != 5 for item in bg)

    # Kiểm tra thứ tự mức của waiting_items: không giảm từ block -> observe -> suggest
    rank = {"block": 0, "observe": 1, "suggest": 2}
    levels = [rank[item["level"]] for item in data["waiting_items"]]
    assert levels == sorted(levels)
    kinds = {item["kind"] for item in data["waiting_items"]}
    assert "run_error" in kinds
    assert "chapter_needs_resave" in kinds
    assert "chapter_findings" in kinds
    assert "act_without_cast" in kinds
