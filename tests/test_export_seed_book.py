"""Kiểm thử lệnh lấy sách ra file truyện mẫu (experiments/export_seed_book.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.storage import open_database
from experiments.export_seed_book import _main, export_seed_book
from experiments.seed_book import _SeedError, seed_book

_MINI_STORY_PATH = (
    Path(__file__).resolve().parent.parent / "experiments" / "seed" / "mini_story.json"
)
_SENTINEL = "KHONG_DUOC_XUAT_RA"


def _extended_story() -> dict[str, Any]:
    """mini_story thêm các mục chỉ lệnh lấy ra và khuôn mở rộng mới có."""
    data = json.loads(_MINI_STORY_PATH.read_text(encoding="utf-8"))
    names = [ch["name"] for ch in data["character"]]
    data["fixed_fact"] = [
        {"content": "Truyện không có phép thuật.", "author_only": 0},
        {"content": "Chỉ người giữ kho có chìa khóa.", "author_only": 1},
    ]
    data["calendar_mark"] = [{"story_day": 0, "label": "Hôm trước"}, {"story_day": 2, "label": "Phiên chợ"}]
    data["character"][0]["notes"] = "Ghi chú của người viết."
    data["plot_unit"] = [
        {"level": "arc", "title": "Cung một", "status": "active"},
        {
            "level": "act",
            "title": "Hồi một",
            "parent_title": "Cung một",
            "status": "closed",
            "planned_chapters": 3,
            "cast": {"focus": names[:1], "may_appear": names[1:2], "absent": []},
        },
    ]
    data["plot_thread"] = []
    data["story_fact"] = [{"key": "a", "label": "Bí mật", "content": "Điều được giấu.", "is_secret": 1}]
    data["foreshadow"] = [
        {"key": "b", "label": "Dấu hỏi", "content": "Chuyện chưa rõ.", "remind_every": 2, "nurture_min_plants": 2}
    ]
    for chap in data["chapter"]:
        chap["plot_unit_title"] = "Hồi một"
    first_scene = data["chapter"][0]["scene"][0]
    first_scene["text"] += "\n\n“Ai đó?”\n\n“Tôi đây.”"
    first_event = first_scene["story_event"][0]
    first_event["key"] = "goc"
    first_scene["hard_fact"] = [
        {"kind": "number", "content": "Con số được nhắc tới.", "quote": first_event["quote"]}
    ]
    data["chapter"][0]["speaker"] = [None, names[0]]
    data["character_knowledge"] = [
        {"character": names[0], "story_fact_key": "a", "status": "knows", "source_story_event_key": "goc"}
    ]
    data["event_link"] = [
        {"story_event_key": "goc", "target_table": "story_fact", "target_key": "a", "action": "knows"}
    ]
    return data


def _seed(tmp_path: Path, data: dict[str, Any], name: str) -> tuple[int, Path]:
    story_path = tmp_path / f"{name}.json"
    story_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    db_path = tmp_path / f"{name}.db"
    return seed_book(story_path, database_path=db_path), db_path


def test_export_round_trip_keeps_story(tmp_path: Path) -> None:
    """Nạp → lấy ra → nạp lại → lấy ra cho đúng một kết quả, đủ các mục mới."""
    source = _extended_story()
    first_id, first_db = _seed(tmp_path, source, "first")
    first = export_seed_book(first_id, tmp_path / "out1.json", first_db)
    assert json.loads((tmp_path / "out1.json").read_text(encoding="utf-8")) == first

    assert first["fixed_fact"] == source["fixed_fact"]
    assert first["calendar_mark"] == source["calendar_mark"]
    assert first["character"][0]["notes"] == source["character"][0]["notes"]
    assert [(u["title"], u["status"]) for u in first["plot_unit"]] == [
        ("Cung một", "active"),
        ("Hồi một", "closed"),
    ]
    assert first["plot_unit"][1]["cast"] == source["plot_unit"][1]["cast"]
    assert first["foreshadow"][0]["remind_every"] == 2
    assert first["foreshadow"][0]["nurture_min_plants"] == 2
    assert first["chapter"][0]["speaker"] == source["chapter"][0]["speaker"]
    for out_chap, src_chap in zip(first["chapter"], source["chapter"], strict=True):
        assert [s["text"] for s in out_chap["scene"]] == [s["text"] for s in src_chap["scene"]]
    assert first["chapter"][0]["scene"][0]["hard_fact"] == source["chapter"][0]["scene"][0]["hard_fact"]

    second_id, second_db = _seed(tmp_path, first, "second")
    second = export_seed_book(second_id, tmp_path / "out2.json", second_db)
    # Khóa sự kiện đánh theo id nên so sau khi nạp cùng thứ tự vẫn phải trùng
    assert second == first


def test_export_leaves_out_ai_and_settings(tmp_path: Path) -> None:
    """Mọi cột chữ của các bảng ngoài nội dung sách được cấy dấu; file lấy ra không được có dấu đó."""
    book_id, db_path = _seed(tmp_path, _extended_story(), "book")
    conn = open_database(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("PRAGMA ignore_check_constraints = ON")
        tables = (
            "writing_run", "writing_step", "chapter_plan", "finding", "proposal", "preset", "app_setting",
            "save_checkpoint", "ledger_change", "character_scene_trace", "login_session",
        )
        for table in tables:
            columns = [
                row
                for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
                if row["name"] != "id"
            ]
            values = [
                _SENTINEL if (row["type"] or "TEXT").upper() == "TEXT" else 1 for row in columns
            ]
            conn.execute(
                f"INSERT INTO {table} ({', '.join(row['name'] for row in columns)}) "
                f"VALUES ({', '.join('?' for _ in columns)})",
                values,
            )
        conn.commit()
    finally:
        conn.close()

    before = db_path.read_bytes()
    export_seed_book(book_id, tmp_path / "out.json", db_path)
    assert _SENTINEL not in (tmp_path / "out.json").read_text(encoding="utf-8")
    assert db_path.read_bytes() == before


def test_export_errors_write_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Sách không có, hoặc dữ liệu không nạp lại được (chương chưa có tên): báo lỗi, không ghi file."""
    book_id, db_path = _seed(tmp_path, _extended_story(), "book")
    out_path = tmp_path / "out.json"
    with pytest.raises(LookupError):
        export_seed_book(999, out_path, db_path)

    conn = open_database(db_path)
    try:
        conn.execute("UPDATE chapter SET title = '' WHERE number = 2")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(_SeedError):
        export_seed_book(book_id, out_path, db_path)
    assert _main([str(book_id), str(out_path), "--database", str(db_path)]) == 1
    assert "chapter[1].title" in capsys.readouterr().err
    assert not out_path.exists()


def test_seed_rejects_bad_new_sections(tmp_path: Path) -> None:
    """Các mục mới sai khuôn bị chặn trước khi ghi."""
    data = _extended_story()
    data["fixed_fact"][0]["content"] = " "
    data["calendar_mark"][1]["story_day"] = 0
    data["plot_unit"][1]["cast"]["focus"] = ["Người lạ"]
    data["chapter"][0]["speaker"] = "sai"
    data["chapter"][1]["scene"][0]["hard_fact"] = [{"kind": "sai", "content": "x", "quote": "không có câu này"}]
    with pytest.raises(_SeedError) as caught:
        _seed(tmp_path, data, "bad")
    message = str(caught.value)
    for place in ("fixed_fact[0].content", "calendar_mark[1].story_day", "cast.focus", "chapter[0].speaker", "hard_facts[1]"):
        assert place in message
    assert not (tmp_path / "bad.db").exists()
