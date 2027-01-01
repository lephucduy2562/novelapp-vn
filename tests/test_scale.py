"""Kiểm thử quy mô trên sách giả 200 chương tất định (GD7-NV16a)."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import time

import pytest

from experiments.fake_book import _main, build_fake_book, measure_fake_book


_SKIP_TABLES: frozenset[str] = frozenset(
    {
        "sqlite_sequence",
        "memory_fts",
        "memory_fts_data",
        "memory_fts_idx",
        "memory_fts_docsize",
        "memory_fts_config",
    }
)
_TIMESTAMP_COLS: frozenset[str] = frozenset(
    {
        "created_at",
        "updated_at",
        "approved_at",
        "promoted_from_extra_at",
    }
)


def _dump_db_snapshot(db_path: Path) -> dict[str, list[tuple[object, ...]]]:
    conn = sqlite3.connect(str(db_path))
    try:
        tables = [
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name ASC"
            ).fetchall()
            if str(r[0]) not in _SKIP_TABLES
        ]
        snapshot: dict[str, list[tuple[object, ...]]] = {}
        for tbl in tables:
            cols_info = conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()
            kept_cols = [
                str(col[1])
                for col in cols_info
                if str(col[1]) not in _TIMESTAMP_COLS
            ]
            cols_sql = ", ".join(f'"{c}"' for c in kept_cols)
            rows = conn.execute(f'SELECT {cols_sql} FROM "{tbl}"').fetchall()
            snapshot[tbl] = [tuple(r) for r in rows]
        return snapshot
    finally:
        conn.close()


def test_scale_200_chapters_metrics_and_determinism(tmp_path: Path) -> None:
    """Sinh sách giả 200 chương, đo quy mô và kiểm tất định giữa hai lần sinh."""
    db_a = tmp_path / "fake_a.db"
    db_b = tmp_path / "fake_b.db"

    book_id_a = build_fake_book(db_a, chapters=200, seed=7)
    metrics = measure_fake_book(db_a, book_id_a)

    # 1. Đúng số chương, hồi (14), arc (3), sự kiện (1.600)
    assert metrics["chapter_count"] == 200
    assert metrics["planned_chapter_number"] == 201
    assert metrics["act_count"] == 14
    assert metrics["arc_count"] == 3
    assert metrics["story_event_total"] == 1600
    assert metrics["character_counts"]["main"] == 8
    assert metrics["character_counts"]["support"] == 40
    assert metrics["character_counts"]["extra"] == 40
    assert 150 <= metrics["open_state_rows_at_100"] <= 260

    # 2. Số sự kiện active ở chương 200 không quá 2 lần ở chương 100
    milestones = metrics["event_status_milestones"]
    assert set(milestones.keys()) == {50, 100, 150, 200}
    assert milestones[50]["total"] == 400
    assert milestones[100]["total"] == 800
    assert milestones[150]["total"] == 1200
    assert milestones[200]["total"] == 1600
    assert milestones[100]["active"] > 0
    assert milestones[200]["retired"] > 0
    assert milestones[200]["digested"] > 0
    assert milestones[200]["active"] <= 2 * milestones[100]["active"]

    # 3. Gom ứng viên chương 201 dưới 5 giây và không vượt trần
    cand = metrics["candidates_benchmark"]
    assert cand["max_seconds"] < 5.0
    assert cand["over_budget"] is False
    assert cand["chars"] <= cand["budget_chars"]

    # 4. Không vai nào vượt trần mã ở chương 201 / chương 200 / hồi
    roles = metrics["roles"]
    assert set(roles.keys()) == {
        "outline",
        "brief",
        "draft",
        "summarize",
        "update_state",
        "plan_unit",
        "consolidate",
    }
    for role_name, info in roles.items():
        assert info.get("error") is None, f"Vai {role_name} lỗi: {info.get('error')}"
        assert info["total_chars"] > 0
        assert info["over_budget"] is False, (
            f"Vai {role_name} vượt trần: {info['total_chars']} > {info['budget_chars']}"
        )

    # 5. Hai lần sinh cùng hạt giống cho cùng dữ liệu (trừ cột thời điểm)
    book_id_b = build_fake_book(db_b, chapters=200, seed=7)
    assert book_id_b == book_id_a
    assert _dump_db_snapshot(db_a) == _dump_db_snapshot(db_b)


def test_scale_milestone_matches_prefix_book(tmp_path: Path) -> None:
    """Số liệu tại mốc 100 của sách 200 chương khớp với sách sinh tới 100 chương cùng seed."""
    db_100 = tmp_path / "fake_100.db"
    db_200 = tmp_path / "fake_200.db"

    book_100 = build_fake_book(db_100, chapters=100, seed=7)
    book_200 = build_fake_book(db_200, chapters=200, seed=7)

    m_100 = measure_fake_book(db_100, book_100)
    m_200 = measure_fake_book(db_200, book_200)

    assert m_200["event_status_milestones"][100] == m_100["event_status_milestones"][100]


def test_fake_book_rejects_existing_and_data_paths(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Từ chối đường dẫn đã có file hoặc nằm trong data/."""
    existing = tmp_path / "already_there.db"
    existing.write_text("occupied", encoding="utf-8")

    with pytest.raises(ValueError):
        build_fake_book(existing, chapters=10, seed=7)

    repo_root = Path(__file__).resolve().parent.parent
    data_target = repo_root / "data" / "should_not_create_fake.db"
    with pytest.raises(ValueError):
        build_fake_book(data_target, chapters=10, seed=7)
    assert not data_target.exists()

    rc_existing = _main(["--database", str(existing), "--chapters", "10", "--seed", "7"])
    assert rc_existing == 1
    rc_data = _main(["--database", "data/should_not_create_fake.db", "--chapters", "10", "--seed", "7"])
    assert rc_data == 1
    captured = capsys.readouterr()
    assert "Lỗi:" in captured.err


def test_scale_cli_creates_book_under_budget_time(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Lệnh CLI sinh và in bảng số đo thành công với đường dẫn hợp lệ trong tmp_path."""
    cli_db = tmp_path / "cli_fake.db"
    t0 = time.perf_counter()
    rc = _main(["--database", str(cli_db), "--chapters", "30", "--seed", "11"])
    elapsed = time.perf_counter() - t0
    assert rc == 0
    assert cli_db.is_file()
    assert elapsed < 30.0
    out = capsys.readouterr().out
    assert "BẢNG SỐ ĐO QUY MÔ" in out
    assert "gather_candidates" in out
