"""Kiểm thử X1 cho GD8b-NV08b: Đọc chặng, dấu 'Cần xem lại', giữ như cũ, tuyến truyện và tính bất biến gói AI."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import unicodedata

from fastapi.testclient import TestClient
import pytest

from app.context_pack.builder import build_context_pack
from app.main import create_app
from app.pipeline.plan_unit import build_plan_unit_packet
from app.preset import get_effective_preset
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.storage.database import apply_migrations
from app.world import (
    create_plot_thread,
    create_plot_unit,
    get_plot_thread_health,
    list_plot_units,
    open_plot_unit,
    set_chapter_plot_unit,
    update_plot_thread,
    update_plot_unit,
)
from app.world import plan_review

_SAMPLE_PW = "Mat-khau-8b8b-test!"


def _make_client(tmp_path: Path, name: str = "x1.db") -> tuple[TestClient, Path]:
    db_path = tmp_path / name
    app = create_app(database_path=db_path)
    client = TestClient(app)
    res = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert res.status_code in (200, 201, 204)
    return client, db_path


def _create_awaiting_outline(
    conn: sqlite3.Connection,
    chapter_id: int,
    direction: str = "Viết tiếp",
) -> tuple[int, int]:
    """Tạo một lượt viết ở awaiting_outline_approval kèm một writing_step vai outline."""
    cur_run = conn.execute(
        "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
        "VALUES (?, ?, 'awaiting_outline_approval', '2026-12-22T10:00:00Z')",
        (chapter_id, direction),
    )
    writing_run_id = int(cur_run.lastrowid)
    cur_step = conn.execute(
        "INSERT INTO writing_step (writing_run_id, role, input_json, gate_results_json, created_at) "
        "VALUES (?, 'outline', '{}', ?, '2026-12-22T10:00:01Z')",
        (
            writing_run_id,
            json.dumps(
                [{"gate": "outline", "result": "pass", "errors": [], "normalized_outline": {"scenes": []}}],
                ensure_ascii=False,
            ),
        ),
    )
    step_id = int(cur_step.lastrowid)
    conn.commit()
    return writing_run_id, step_id


def test_parse_stage_line_variants() -> None:
    """Đọc số chương ở đầu dòng chặng: đủ dạng hợp lệ, biên, NFD, dòng trống và ngoặc giữa câu."""
    p1 = plan_review._parse_stage_line("Chặng 1 (3 chương): Mưa đầu nguồn")
    assert p1["chapter_count"] == 3 and p1["title"] == "Mưa đầu nguồn"

    p2 = plan_review._parse_stage_line("(2 chương) Lên đê")
    assert p2["chapter_count"] == 2 and p2["title"] == "Lên đê"

    p3 = plan_review._parse_stage_line("Chặng 2 (Chương 5–8): Nước lớn")
    assert p3["chapter_count"] == 4 and p3["title"] == "Nước lớn"

    p3_ascii = plan_review._parse_stage_line("Chặng 2 (Chương 5-8): Nước lớn")
    assert p3_ascii["chapter_count"] == 4

    p4 = plan_review._parse_stage_line("Chặng 3 (Chương 9): Quyết định")
    assert p4["chapter_count"] == 1 and p4["title"] == "Quyết định"

    # Khuôn AI thật đã trả (23/12/2026)
    p_both = plan_review._parse_stage_line("Chặng 2 (chương 3–5, 3 chương): Lật kèo")
    assert (p_both["chapter_count"], p_both["title"]) == (3, "Lật kèo")
    for header in ("(3 chương, chương 3–5):", "(chương 3 đến 5):", "(chương 3–5; 3 chương):", "(3 chương)."):
        p_more = plan_review._parse_stage_line(f"Chặng 2 {header} Lật kèo")
        assert (p_more["chapter_count"], p_more["title"]) == (3, "Lật kèo"), header

    p_no_num = plan_review._parse_stage_line("Chặng 4: Sau lũ")
    assert p_no_num["chapter_count"] is None and p_no_num["title"] == "Sau lũ"

    p_zero = plan_review._parse_stage_line("Chặng 1 (0 chương): Sai số")
    assert p_zero["chapter_count"] is None and p_zero["title"] == "Chặng 1 (0 chương): Sai số"

    p_mid_paren = plan_review._parse_stage_line("Gặp lại ở bến (2 chương trước đã nhắc)")
    assert p_mid_paren["chapter_count"] is None

    nfd = unicodedata.normalize("NFD", "Chặng 1 (3 chương): Đường về")
    p_nfd = plan_review._parse_stage_line(nfd)
    assert p_nfd["chapter_count"] == 3
    assert unicodedata.is_normalized("NFC", p_nfd["line"])
    assert unicodedata.is_normalized("NFC", p_nfd["title"])

    lines = plan_review._split_stage_lines("\n  Chặng 1 (1 chương): A \n\n  \nChặng 2 (2 chương): B\n")
    assert lines == ["Chặng 1 (1 chương): A", "Chặng 2 (2 chương): B"]


# Dòng chặng, số chương, tên chặng. Bản Python và bản JavaScript phải ra cùng kết quả.
_STAGE_LINE_CASES: list[tuple[str, int | None, str]] = [
    ("Chặng 1 (3 chương): Mưa đầu nguồn", 3, "Mưa đầu nguồn"),
    ("(2 chương) Lên đê", 2, "Lên đê"),
    ("Chặng 2 (Chương 5–8): Nước lớn", 4, "Nước lớn"),
    ("Chặng 2 (Chương 5-8): Nước lớn", 4, "Nước lớn"),
    ("Chặng 3 (Chương 9): Quyết định", 1, "Quyết định"),
    ("Chặng 2 (chương 3–5, 3 chương): Lật kèo", 3, "Lật kèo"),
    ("Chặng 2 (3 chương, chương 3–5): Lật kèo", 3, "Lật kèo"),
    ("Chặng 2 (chương 3 đến 5): Lật kèo", 3, "Lật kèo"),
    ("Chặng 2 (chương 3–5; 3 chương): Lật kèo", 3, "Lật kèo"),
    ("Chặng 2 (3 chương). Lật kèo", 3, "Lật kèo"),
    ("Chặng 4: Sau lũ", None, "Sau lũ"),
    ("Chặng 1 (0 chương): Sai số", None, "Chặng 1 (0 chương): Sai số"),
    (unicodedata.normalize("NFD", "Chặng 1 (3 chương): Đường về"), 3, "Đường về"),
    # Khuôn AI thật đã trả ở sách khác: "ch" viết tắt
    ("Chặng 1 (3 chương, ch1–3): Khốn khó — lần đầu", 3, "Khốn khó — lần đầu"),
    ("Chặng 4 (3 chương, ch10–12): Dư chấn", 3, "Dư chấn"),
    ("Chặng 2 (ch5–6): Luật lạ", 2, "Luật lạ"),
    ("Chặng 2 (ch. 5–6, 2 chương): Luật lạ", 2, "Luật lạ"),
    # Khuôn AI thật đã trả (24/12/2026): số chương đứng đầu dòng, không có ngoặc
    ("3 chương — Đời sống cuối khóa chật vật và cú gạt tên cuối cùng: Quân chạy đôn chạy đáo nộp hồ sơ.", 3,
     "Đời sống cuối khóa chật vật và cú gạt tên cuối cùng: Quân chạy đôn chạy đáo nộp hồ sơ."),
    ("2 chương — Cơ hội mở ra và màn tiếp cận bất thành: Giữa đêm túng quẫn, Quân nhận một lời hẹn.", 2,
     "Cơ hội mở ra và màn tiếp cận bất thành: Giữa đêm túng quẫn, Quân nhận một lời hẹn."),
    ("3 chương — Bày cớ hợp tác để hợp thức hoá khoản chi: Quân thuê trọn xưởng in mẫu cho Thảo.", 3,
     "Bày cớ hợp tác để hợp thức hoá khoản chi: Quân thuê trọn xưởng in mẫu cho Thảo."),
    ("2 chương — Buổi chấm điểm và cú lật ngược thế cờ: Mô hình của Thảo đối lập với đồ án của Dũng.", 2,
     "Buổi chấm điểm và cú lật ngược thế cờ: Mô hình của Thảo đối lập với đồ án của Dũng."),
    ("2 chương — Dư âm sau buổi bảo vệ và ánh nhìn khác trước: Thảo chủ động giữ liên lạc.", 2,
     "Dư âm sau buổi bảo vệ và ánh nhìn khác trước: Thảo chủ động giữ liên lạc."),
    ("3 chương – Mở đầu", 3, "Mở đầu"),
    ("3 chương - Mở đầu", 3, "Mở đầu"),
    ("3 chương: Mở đầu", 3, "Mở đầu"),
    ("3 Chương. Mở đầu", 3, "Mở đầu"),
    ("Chặng 1: 3 chương — Mở đầu", 3, "Mở đầu"),
    ("Chặng 1 — 3 chương: Mở đầu", 3, "Mở đầu"),
    ("Chặng 12. 10 chương: — Mở đầu", 10, "Mở đầu"),
    ("0 chương — Sai số", None, "0 chương — Sai số"),
    # Sau ngoặc là dấu gạch: tên chặng không sót dấu
    ("(3 chương) — Mở đầu", 3, "Mở đầu"),
    ("Chặng 1 (3 chương) – Mở đầu", 3, "Mở đầu"),
    ("Chặng 1 (Chương 1–3) - Mở đầu", 3, "Mở đầu"),
    ("Chặng 1 (3 chương): — Mở đầu", 3, "Mở đầu"),
    # Câu thường, không phải số chương của chặng
    ("3 chương cuối của mùa thi: cả lớp thức trắng", None, "3 chương cuối của mùa thi: cả lớp thức trắng"),
    ("Chặng 2: 3 chương cuối của mùa thi — cả lớp thức trắng", None, "3 chương cuối của mùa thi — cả lớp thức trắng"),
    ("Gặp lại ở bến (2 chương trước đã nhắc)", None, "Gặp lại ở bến (2 chương trước đã nhắc)"),
    ("(2 chương trước đã nhắc) Gặp lại ở bến", None, "(2 chương trước đã nhắc) Gặp lại ở bến"),
    ("Viết nốt 3 chương — rồi nghỉ", None, "Viết nốt 3 chương — rồi nghỉ"),
    ("Chặng 13 chương — thiếu dấu", None, "Chặng 13 chương — thiếu dấu"),
    ("", None, ""),
]


def test_stage_line_cases_in_python() -> None:
    """Mọi kiểu ghi số chương của chặng, kể cả kiểu không có ngoặc và các câu dễ hiểu nhầm."""
    for raw, count, title in _STAGE_LINE_CASES:
        parsed = plan_review._parse_stage_line(raw)
        assert (parsed["chapter_count"], parsed["title"]) == (count, title), raw


def test_stage_line_cases_match_in_javascript() -> None:
    """Bản JavaScript đọc cùng bảng ca và ra đúng như bản Python."""
    node_bin = shutil.which("node")
    assert node_bin, "Cần Node.js để chạy _puParseStageLine"
    js = (Path(__file__).resolve().parents[1] / "web" / "js" / "plot_units.js").read_text(encoding="utf-8")
    parts = re.findall(r"^const _STAGE_\w+_RE_JS =.*?;$", js, re.M | re.S)
    for name in ("_puNfcTrim", "_puParseStageLine"):
        parts.append(re.search(rf"^function {name}\(.*?^}}$", js, re.M | re.S).group(0))
    lines = [case[0] for case in _STAGE_LINE_CASES]
    script = "\n".join(parts) + (
        "\nconst lines = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
        "\nconsole.log(JSON.stringify(lines.map(_puParseStageLine)));"
    )
    done = subprocess.run(
        [node_bin, "-e", script], input=json.dumps(lines), capture_output=True, text=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [plan_review._parse_stage_line(line) for line in lines]


def test_stage_ranges_and_all_five_states_via_api(tmp_path: Path) -> None:
    """Khoảng chương nối tiếp (hồi 2 bắt đầu chương 5), đủ 5 state, chặng thiếu số kéo unknown."""
    client, db_path = _make_client(tmp_path, "stages.db")
    bid = client.post("/api/books", json={"title": "Sách chặng"}).json()["id"]
    arc = client.post(f"/api/books/{bid}/plot_units", json={"level": "arc", "title": "Arc 1"}).json()
    act1 = client.post(
        f"/api/books/{bid}/plot_units",
        json={"level": "act", "parent_id": arc["id"], "title": "Hồi 1", "planned_chapters": 4},
    ).json()
    act2 = client.post(
        f"/api/books/{bid}/plot_units",
        json={
            "level": "act",
            "parent_id": arc["id"],
            "title": "Hồi 2",
            "planned_chapters": 6,
            "stage_notes": "\n".join([
                "Chặng 1 (Chương 1–2): Mở hồi",
                "Chặng 2 (1 chương): Chờ duyệt",
                "Chặng 3 (1 chương): Chưa tới",
                "Chặng 4: Không ghi số",
                "Chặng 5 (2 chương): Bị kéo unknown",
            ]),
        },
    ).json()
    act_planned_empty = client.post(
        f"/api/books/{bid}/plot_units",
        json={
            "level": "act",
            "parent_id": arc["id"],
            "title": "Hồi 3",
            "stage_notes": "Chặng 1 (2 chương): Chưa có số chương",
        },
    ).json()

    conn = open_database(db_path)
    try:
        # Hồi 1 có chương 1..4 đã viết (đóng hồi 1)
        open_plot_unit(conn, act1["id"])
        for num in (1, 2, 3, 4):
            ch = create_chapter(conn, book_id=bid, number=num, title=f"C{num}")
            set_chapter_plot_unit(conn, ch["id"], act1["id"])
            save_chapter_content(conn, ch["id"], f"Chính văn {num}.")
        client.post(f"/api/plot_units/{act1['id']}/close")

        # Mở hồi 2: chương 5, 6 đã viết; chương 7 đã xóa; chương 8 chờ duyệt dàn ý
        open_plot_unit(conn, act2["id"])
        ch5 = create_chapter(conn, book_id=bid, number=5, title="C5")
        ch6 = create_chapter(conn, book_id=bid, number=6, title="C6")
        ch7_del = create_chapter(conn, book_id=bid, number=7, title="C7 xóa")
        ch8 = create_chapter(conn, book_id=bid, number=8, title="C8")
        for c in (ch5, ch6, ch7_del, ch8):
            set_chapter_plot_unit(conn, c["id"], act2["id"])
        save_chapter_content(conn, ch5["id"], "Chính văn 5.")
        save_chapter_content(conn, ch6["id"], "Chính văn 6.")
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch7_del["id"],))
        conn.commit()
        _create_awaiting_outline(conn, ch8["id"])
    finally:
        conn.close()

    units = client.get(f"/api/books/{bid}/plot_units").json()
    by_id = {u["id"]: u for u in units}
    assert "act_number" not in by_id[arc["id"]]
    assert by_id[act1["id"]]["act_number"] == 1
    assert by_id[act2["id"]]["act_number"] == 2
    assert by_id[act_planned_empty["id"]]["act_number"] == 3

    st2 = by_id[act2["id"]]["stage_items"]
    assert [(s["from_chapter_number"], s["to_chapter_number"], s["state"]) for s in st2] == [
        (5, 6, "done"),
        (8, 8, "waiting"),
        (9, 9, "upcoming"),
        (None, None, "unknown"),
        (None, None, "unknown"),
    ]
    assert by_id[act2["id"]]["awaiting_outline"] == {
        "chapter_id": ch8["id"],
        "chapter_number": 8,
        "needs_review": False,
    }

    # Khi chương 8 không chờ duyệt dàn ý nữa thì chương 8 là current
    conn = open_database(db_path)
    try:
        conn.execute("UPDATE writing_run SET status = 'failed' WHERE chapter_id = ?", (ch8["id"],))
        conn.commit()
    finally:
        conn.close()
    units_cur = {u["id"]: u for u in client.get(f"/api/books/{bid}/plot_units").json()}
    assert units_cur[act2["id"]]["stage_items"][1]["state"] == "current"

    # Hồi Dự định chưa có số chương: khoảng trống, state=upcoming
    st3 = by_id[act_planned_empty["id"]]["stage_items"]
    assert st3 == [
        {
            "line": "Chặng 1 (2 chương): Chưa có số chương",
            "title": "Chưa có số chương",
            "chapter_count": 2,
            "from_chapter_number": None,
            "to_chapter_number": None,
            "state": "upcoming",
            "needs_review": False,
        }
    ]

    # Tổng chặng dài hơn và ngắn hơn số chương dự kiến
    upd_long = client.put(
        f"/api/plot_units/{act2['id']}",
        json={
            "planned_chapters": 4,
            "stage_notes": "Chặng 1 (2 chương): X\nChặng 2 (4 chương): Dài hơn",
        },
    ).json()
    assert upd_long["stage_items"][1]["from_chapter_number"] == 8
    assert upd_long["stage_items"][1]["to_chapter_number"] == 11

    upd_short = client.put(
        f"/api/plot_units/{act2['id']}",
        json={
            "planned_chapters": 6,
            "stage_notes": "Chặng 1 (2 chương): Ngắn hơn",
        },
    ).json()
    assert len(upd_short["stage_items"]) == 1
    assert upd_short["stage_items"][0]["from_chapter_number"] == 5
    assert upd_short["stage_items"][0]["to_chapter_number"] == 6


def test_plan_review_mark_expire_keep_and_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Đánh dấu, không đánh dấu nhầm, sửa 2 lần hợp fields, act_revise, hết hiệu lực, keep 200/409/404/400, rollback."""
    client, db_path = _make_client(tmp_path, "review.db")
    bid = client.post("/api/books", json={"title": "Sách review"}).json()["id"]
    arc = client.post(f"/api/books/{bid}/plot_units", json={"level": "arc", "title": "Arc"}).json()
    act = client.post(
        f"/api/books/{bid}/plot_units",
        json={
            "level": "act",
            "parent_id": arc["id"],
            "title": "Hồi 1",
            "purpose": "M1",
            "start_state": "S1",
            "end_state": "E1",
            "turn": "T1",
            "planned_chapters": 4,
            "stage_notes": "Chặng 1 (1 chương): Đã viết\nChặng 2 (1 chương): Chờ duyệt\nChặng 3 (1 chương): Chưa viết",
        },
    ).json()

    conn = open_database(db_path)
    try:
        open_plot_unit(conn, act["id"])
        ch1 = create_chapter(conn, book_id=bid, number=1, title="C1")
        ch2 = create_chapter(conn, book_id=bid, number=2, title="C2")
        set_chapter_plot_unit(conn, ch1["id"], act["id"])
        set_chapter_plot_unit(conn, ch2["id"], act["id"])
        save_chapter_content(conn, ch1["id"], "Chính văn 1.")
        writing_run_id, step_id = _create_awaiting_outline(conn, ch2["id"])
    finally:
        conn.close()

    # Không đánh dấu khi chỉ đổi khoảng trắng, Tên, số chương, chặng, vai, hoặc arc
    assert client.put(f"/api/plot_units/{arc['id']}", json={"purpose": "Arc đổi"}).status_code == 200
    r = client.put(
        f"/api/plot_units/{act['id']}",
        json={"purpose": "  M1  ", "title": "Hồi 1 mới", "planned_chapters": 5, "cast_json": {"focus": [], "may_appear": [], "absent": []}},
    ).json()
    assert r["review_fields"] == []
    assert all(not s["needs_review"] for s in r["stage_items"])

    r_stage_only = client.put(
        f"/api/plot_units/{act['id']}",
        json={"stage_notes": "Chặng 1 (1 chương): Đã viết\nChặng 2 (1 chương): Chờ duyệt\nChặng 3 (1 chương): Chưa viết"},
    ).json()
    assert r_stage_only["review_fields"] == []

    # Đổi start_state cũng đánh dấu; sau đó bỏ dấu để kiểm tiếp các cột còn lại
    r_start = client.put(f"/api/plot_units/{act['id']}", json={"start_state": "S2"}).json()
    assert r_start["review_fields"] == ["start_state"]
    assert r_start["awaiting_outline"]["needs_review"] is True
    for st_item in r_start["stage_items"]:
        if st_item["needs_review"]:
            client.post(f"/api/plot_units/{act['id']}/plan_review/keep", json={"kind": "stage", "line": st_item["line"]})
    client.post(f"/api/plot_units/{act['id']}/plan_review/keep", json={"kind": "outline"})

    # Đổi Kết + sửa chặng 3 cùng lần lưu -> chặng 1 done không đánh dấu, chặng 3 vừa sửa không đánh dấu
    r = client.put(
        f"/api/plot_units/{act['id']}",
        json={
            "end_state": "E2",
            "stage_notes": "Chặng 1 (1 chương): Đã viết\nChặng 2 (1 chương): Chờ duyệt\nChặng 3 (1 chương): Đã sửa cùng lúc",
        },
    ).json()
    assert r["review_fields"] == ["end_state"]
    assert [s["needs_review"] for s in r["stage_items"]] == [False, True, False]
    assert r["awaiting_outline"]["needs_review"] is True

    # Đổi thêm Điểm ngoặt -> hợp fields có cả end_state và turn
    r2 = client.put(f"/api/plot_units/{act['id']}", json={"turn": "T2"}).json()
    assert r2["review_fields"] == ["end_state", "turn"]
    assert [s["needs_review"] for s in r2["stage_items"]] == [False, True, True]

    # Sửa dòng chặng 3 -> chặng 3 tự hết dấu khi đọc
    r3 = client.put(
        f"/api/plot_units/{act['id']}",
        json={
            "stage_notes": "Chặng 1 (1 chương): Đã viết\nChặng 2 (1 chương): Chờ duyệt\nChặng 3 (1 chương): Viết lại",
        },
    ).json()
    assert [s["needs_review"] for s in r3["stage_items"]] == [False, True, False]

    # Giữ như cũ: sai thân -> 400; không có hồi -> 404; bỏ dấu chặng 2 -> 200; bấm lại -> 409
    assert client.post(f"/api/plot_units/{act['id']}/plan_review/keep", json={"kind": "bad"}).status_code == 400
    assert client.post(f"/api/plot_units/99999/plan_review/keep", json={"kind": "outline"}).status_code == 404
    k1 = client.post(
        f"/api/plot_units/{act['id']}/plan_review/keep",
        json={"kind": "stage", "line": "Chặng 2 (1 chương): Chờ duyệt"},
    )
    assert k1.status_code == 200
    assert [s["needs_review"] for s in k1.json()["stage_items"]] == [False, False, False]
    assert k1.json()["awaiting_outline"]["needs_review"] is True
    assert k1.json()["review_fields"] == ["end_state", "turn"]

    k1_again = client.post(
        f"/api/plot_units/{act['id']}/plan_review/keep",
        json={"kind": "stage", "line": "Chặng 2 (1 chương): Chờ duyệt"},
    )
    assert k1_again.status_code == 409 and k1_again.json()["code"] == "er_stale_page"

    # Bỏ dấu cuối cùng (outline) -> cột plan_review_json về NULL
    k2 = client.post(f"/api/plot_units/{act['id']}/plan_review/keep", json={"kind": "outline"})
    assert k2.status_code == 200 and k2.json()["review_fields"] == []
    conn = open_database(db_path)
    try:
        raw_col = conn.execute("SELECT plan_review_json FROM plot_unit WHERE id = ?", (act["id"],)).fetchone()[0]
        assert raw_col is None
    finally:
        conn.close()

    # Nhận Đề xuất sửa hồi qua API -> có đánh dấu
    conn = open_database(db_path)
    try:
        sug = {
            "task": "split_act",
            "created_at": "2026-12-22T10:00:00Z",
            "invalid_item_count": 0,
            "stages": {"stages": [], "turn_stage": None, "state": "dismissed"},
            "cast": {"focus": [], "may_appear": [], "absent": [], "state": "dismissed"},
            "hidden_threads": [],
            "no_longer_fits": [],
            "act_revise": [
                {"field": "purpose", "value": "Mục đích từ AI", "reason": "Lý do", "source": "Nguồn", "state": "pending"}
            ],
        }
        conn.execute(
            "UPDATE plot_unit SET last_plan_suggestion_json = ? WHERE id = ?",
            (json.dumps(sug, ensure_ascii=False), act["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    acc = client.post(
        f"/api/plot_units/{act['id']}/plan_suggestion/accept",
        json={"item": {"kind": "act_revise", "index": 0}, "value": {}},
    )
    assert acc.status_code == 200
    after_ai = next(u for u in client.get(f"/api/books/{bid}/plot_units").json() if u["id"] == act["id"])
    assert after_ai["review_fields"] == ["purpose"]
    assert after_ai["awaiting_outline"]["needs_review"] is True

    # Hết hiệu lực: lập lại dàn ý (writing_step_id mới) -> outline hết dấu
    conn = open_database(db_path)
    try:
        conn.execute(
            "INSERT INTO writing_step (writing_run_id, role, input_json, gate_results_json, created_at) "
            "VALUES (?, 'outline', '{}', '[]', '2026-12-22T10:05:00Z')",
            (writing_run_id,),
        )
        conn.commit()
    finally:
        conn.close()
    after_reoutline = next(u for u in client.get(f"/api/books/{bid}/plot_units").json() if u["id"] == act["id"])
    assert after_reoutline["awaiting_outline"]["needs_review"] is False
    assert step_id > 0

    # Hết hiệu lực: duyệt dàn ý (status chuyển sang briefing) -> không còn awaiting_outline
    conn = open_database(db_path)
    try:
        new_step_id = conn.execute(
            "SELECT id FROM writing_step WHERE writing_run_id = ? AND role = 'outline' ORDER BY id DESC LIMIT 1",
            (writing_run_id,),
        ).fetchone()[0]
        conn.execute(
            "UPDATE plot_unit SET plan_review_json = ? WHERE id = ?",
            (json.dumps({"fields": ["purpose"], "stages": [], "outline": {"chapter_id": ch2["id"], "writing_step_id": int(new_step_id)}}), act["id"]),
        )
        conn.execute("UPDATE writing_run SET status = 'briefing' WHERE id = ?", (writing_run_id,))
        conn.commit()
    finally:
        conn.close()
    after_approve = next(u for u in client.get(f"/api/books/{bid}/plot_units").json() if u["id"] == act["id"])
    assert after_approve["awaiting_outline"] is None
    assert after_approve["review_fields"] == []

    # Hết hiệu lực: viết xong chương 2 -> chặng 2 thành done, hết dấu
    conn = open_database(db_path)
    try:
        conn.execute("UPDATE writing_run SET status = 'done' WHERE id = ?", (writing_run_id,))
        save_chapter_content(conn, ch2["id"], "Chính văn 2.")
        conn.commit()
    finally:
        conn.close()
    after_done = next(u for u in client.get(f"/api/books/{bid}/plot_units").json() if u["id"] == act["id"])
    assert after_done["stage_items"][1]["state"] == "done"
    assert after_done["stage_items"][1]["needs_review"] is False

    # Đổi kế hoạch khi hai chặng đã viết xong, chỉ chặng cuối còn cần xem lại.
    marked = client.put(f"/api/plot_units/{act['id']}", json={"purpose": "Trước khi đóng hồi"}).json()
    assert marked["review_fields"] == ["purpose"]
    assert [s["needs_review"] for s in marked["stage_items"]] == [False, False, True]
    conn = open_database(db_path)
    try:
        raw_review = conn.execute("SELECT plan_review_json FROM plot_unit WHERE id = ?", (act["id"],)).fetchone()[0]
        assert json.loads(raw_review)["stages"] == [marked["stage_items"][2]["line"]]
    finally:
        conn.close()
    assert client.post(f"/api/plot_units/{act['id']}/close").status_code == 200
    closed_unit = next(u for u in client.get(f"/api/books/{bid}/plot_units").json() if u["id"] == act["id"])
    assert closed_unit["review_fields"] == []
    assert not any(item["needs_review"] for item in closed_unit["stage_items"])
    closed_upd = client.put(f"/api/plot_units/{act['id']}", json={"purpose": "Đổi sau đóng"}).json()
    assert closed_upd["review_fields"] == []

    # Giao dịch: làm hỏng bước đánh dấu -> kế hoạch hồi cũng không đổi
    act2 = client.post(
        f"/api/books/{bid}/plot_units",
        json={"level": "act", "parent_id": arc["id"], "title": "Hồi rollback", "purpose": "Gốc"},
    ).json()

    def _boom(*args, **kwargs):
        raise RuntimeError("Lỗi đánh dấu")

    conn = open_database(db_path)
    try:
        with monkeypatch.context() as m:
            m.setattr(plan_review, "_update_plan_review_in_tx", _boom)
            with pytest.raises(RuntimeError):
                update_plot_unit(conn, act2["id"], {"purpose": "Không được lưu"})
        assert not conn.in_transaction
        row = conn.execute("SELECT purpose FROM plot_unit WHERE id = ?", (act2["id"],)).fetchone()
        assert row[0] == "Gốc"
    finally:
        conn.close()


def test_plot_threads_progress_and_overdue_boundaries(tmp_path: Path) -> None:
    """progress_chapter_numbers (nhắc 2 lần, chương xóa, JSON hỏng, update_state) và overdue ranh giới."""
    client, db_path = _make_client(tmp_path, "threads.db")
    bid = client.post("/api/books", json={"title": "Sách tuyến"}).json()["id"]

    conn = open_database(db_path)
    try:
        t1 = create_plot_thread(conn, bid, {"title": "Tuyến chính quá hạn", "level": "main", "status": "active"})
        t2 = create_plot_thread(conn, bid, {"title": "Tuyến phụ quá hạn", "level": "sub", "status": "active"})
        t3 = create_plot_thread(conn, bid, {"title": "Tuyến đúng hạn", "level": "main", "status": "active"})
        t_done = create_plot_thread(conn, bid, {"title": "Tuyến xong", "level": "main", "status": "done"})
        t_drop = create_plot_thread(conn, bid, {"title": "Tuyến gác", "level": "main", "status": "dropped"})

        update_plot_thread(conn, t1["id"], {"closed_chapter_number": 8})
        update_plot_thread(conn, t2["id"], {"closed_chapter_number": 6})
        update_plot_thread(conn, t3["id"], {"closed_chapter_number": 9})
        update_plot_thread(conn, t_done["id"], {"closed_chapter_number": 2})
        update_plot_thread(conn, t_drop["id"], {"closed_chapter_number": 2})

        # Chương 1..7 đã viết: t1 (đóng 8) chưa quá; next = 8
        for n in range(1, 8):
            ch = create_chapter(conn, book_id=bid, number=n, title=f"C{n}")
            save_chapter_content(conn, ch["id"], f"Chữ {n}.")
            if n == 2:
                outline_obj = {
                    "scenes": [
                        {"beats": [{"threads": [f"T-{t1['id']}", f"T-{t1['id']}"]}]},
                        {"beats": [{"threads": [f"T-{t1['id']}"]}]},
                    ]
                }
                conn.execute(
                    "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
                    "VALUES (?, ?, '2026-12-22T10:00:00Z', '2026-12-22T10:00:00Z')",
                    (ch["id"], json.dumps(outline_obj, ensure_ascii=False)),
                )
                conn.commit()
            elif n == 4:
                # JSON hỏng
                conn.execute(
                    "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
                    "VALUES (?, '{hỏng', '2026-12-22T10:00:00Z', '2026-12-22T10:00:00Z')",
                    (ch["id"],),
                )
                conn.commit()
        # Chương 5 đã xóa nhưng có dàn ý nhắc t1 -> phải bỏ qua
        ch_del = create_chapter(conn, book_id=bid, number=99, title="Đã xóa")
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-22T10:00:00Z', '2026-12-22T10:00:00Z')",
            (
                ch_del["id"],
                json.dumps({"scenes": [{"beats": [{"threads": [f"T-{t1['id']}"]}]}]}, ensure_ascii=False),
            ),
        )
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch_del["id"],))
        # update_state ghi last_progress_chapter_number = 6 cho t1
        conn.execute("UPDATE plot_thread SET last_progress_chapter_number = 6 WHERE id = ?", (t1["id"],))
        conn.commit()

        h7 = get_plot_thread_health(conn, bid)
        assert h7["next_chapter_number"] == 8
        assert [o["plot_thread_id"] for o in h7["overdue"]] == [t2["id"]]

        # Viết xong chương 8: next = 9 -> t1 quá 1 chương (đứng trước t2 vì level=main)
        ch8 = create_chapter(conn, book_id=bid, number=8, title="C8")
        save_chapter_content(conn, ch8["id"], "Chữ 8.")
        h8 = get_plot_thread_health(conn, bid)
        assert h8["next_chapter_number"] == 9
        assert [(o["plot_thread_id"], o["overdue_chapters"]) for o in h8["overdue"]] == [
            (t1["id"], 1),
            (t2["id"], 3),
        ]
    finally:
        conn.close()

    threads_api = {t["id"]: t for t in client.get(f"/api/books/{bid}/plot_threads").json()}
    assert threads_api[t1["id"]]["progress_chapter_numbers"] == [2, 6]
    conn = open_database(db_path)
    try:
        conn.execute("UPDATE chapter SET deleted = 1 WHERE number = 6 AND book_id = ?", (bid,))
        conn.commit()
    finally:
        conn.close()
    threads_api = {t["id"]: t for t in client.get(f"/api/books/{bid}/plot_threads").json()}
    assert threads_api[t1["id"]]["progress_chapter_numbers"] == [2]


def test_overview_and_ai_packets_unchanged_with_plan_review(tmp_path: Path) -> None:
    """overview có 3 hồi đúng planned_chapter_numbers; gói outline & plan_unit giống từng ký tự khi có/không có dấu."""
    client, db_path = _make_client(tmp_path, "invariant.db")
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách bất biến")
        bid = book["id"]
        arc = create_plot_unit(conn, bid, {"level": "arc", "title": "Arc 1"})
        a1 = create_plot_unit(conn, bid, {"level": "act", "parent_id": arc["id"], "title": "H1", "planned_chapters": 2})
        a2 = create_plot_unit(conn, bid, {"level": "act", "parent_id": arc["id"], "title": "H2", "planned_chapters": 3, "purpose": "P1", "stage_notes": "Chặng 1 (2 chương): S1"})
        create_plot_unit(conn, bid, {"level": "act", "parent_id": arc["id"], "title": "H3", "planned_chapters": 2})
        open_plot_unit(conn, a1["id"])
        ch1 = create_chapter(conn, book_id=bid, number=1, title="C1")
        ch2 = create_chapter(conn, book_id=bid, number=2, title="C2")
        set_chapter_plot_unit(conn, ch1["id"], a1["id"])
        set_chapter_plot_unit(conn, ch2["id"], a1["id"])
        save_chapter_content(conn, ch1["id"], "Chữ 1.")
        save_chapter_content(conn, ch2["id"], "Chữ 2.")
        ch3 = create_chapter(conn, book_id=bid, number=3, title="C3")
        set_chapter_plot_unit(conn, ch3["id"], a2["id"])

        # list_plot_units không lộ plan_review_json
        for u in list_plot_units(conn, bid):
            assert "plan_review_json" not in u

        preset = get_effective_preset(conn, bid)
        outline_before = build_context_pack(conn, ch3["id"], "outline", direction="Viết tiếp")
        plan_before = build_plan_unit_packet(conn, a2["id"], preset)

        # Gắn dấu plan_review_json thủ công (không đổi nội dung các cột kế hoạch)
        conn.execute(
            "UPDATE plot_unit SET plan_review_json = ? WHERE id = ?",
            (json.dumps({"fields": ["purpose"], "stages": ["Chặng 1 (2 chương): S1"], "outline": None}), a2["id"]),
        )
        conn.commit()

        outline_after = build_context_pack(conn, ch3["id"], "outline", direction="Viết tiếp")
        plan_after = build_plan_unit_packet(conn, a2["id"], preset)
        assert outline_before["text"] == outline_after["text"]
        assert plan_before == plan_after
    finally:
        conn.close()

    ov = client.get(f"/api/books/{bid}/overview").json()
    assert len(ov["plot_units"]) == 3
    assert [u["planned_chapter_numbers"] for u in ov["plot_units"]] == [[], [4, 5], [6, 7]]


def test_migration_054_clean_integrity(tmp_path: Path) -> None:
    """Migration 054 mở được DB sạch và integrity_check + foreign_key_check đều đạt."""
    db_path = tmp_path / "mig54.db"
    conn = open_database(db_path)
    try:
        apply_migrations(conn)
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(plot_unit)").fetchall()}
        assert "plan_review_json" in cols
        assert [tuple(r) for r in conn.execute("PRAGMA integrity_check").fetchall()] == [("ok",)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()
