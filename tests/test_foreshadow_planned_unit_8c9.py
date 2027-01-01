"""Kiểm thử 8c.9 phần 3: danh sách mạch ngầm trả thêm planned_plot_unit_id, chỉ để đọc, không lọt vào gói gửi AI."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app import storage, world
from app.context_pack.builder import build_context_pack
from app.main import create_app
from app.pipeline.consolidate import build_consolidate_prompt
from app.pipeline.plan_unit import build_plan_unit_prompt
from app.pipeline.update_state import build_update_state_prompt
from app.preset.preset import get_effective_preset

FIELD = "planned_plot_unit_id"


@pytest.fixture()
def debt_book(tmp_path: Path):
    client = TestClient(create_app(database_path=tmp_path / "debt.db", config_path=tmp_path / "cfg.toml"))
    assert client.post("/api/auth/setup", json={"password": "MatKhauThu123!"}).status_code == 204
    conn = storage.open_database(tmp_path / "debt.db")
    book_id = storage.create_book(conn, "Sách thử")["id"]
    first = storage.create_chapter(conn, book_id, "Chương 1")["id"]
    arc, act = (u["id"] for u in world.list_plot_units(conn, book_id))
    version = storage.save_chapter_content(conn, first, "Lan tới bến.")
    conn.execute("UPDATE chapter SET summary = 'Lan tới bến.', summarized_chapter_version_id = ? WHERE id = ?", (version["id"], first))
    later = world.create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc, "title": "Sau"})["id"]
    debts = {}
    for name, planned, status in [("mở", later, "open"), ("đã giải", later, "resolved"), ("đã bỏ", later, "dropped"), ("rác", later, "open"), ("chưa gắn", None, "open")]:
        made = world.create_foreshadow(conn, book_id, {"label": name, "content": f"Chuyện {name}", "weight": "major", "status": "open"})
        conn.execute("UPDATE foreshadow SET planned_plot_unit_id = ?, status = ? WHERE id = ?", (planned, status, made["id"]))
        debts[name] = made["id"]
    conn.commit()
    assert client.delete(f"/api/foreshadows/{debts['rác']}").status_code == 204
    yield client, conn, book_id, {"first": first, "arc": arc, "act": act, "later": later}, debts
    conn.close()


def _prompts(conn: sqlite3.Connection, book_id: int, ids: dict[str, int]) -> dict[str, str]:
    preset = get_effective_preset(conn, book_id)
    return {
        "plan_arc": build_plan_unit_prompt(conn, ids["arc"], preset),
        "plan_act": build_plan_unit_prompt(conn, ids["later"], preset),
        "update_state": build_update_state_prompt(conn, ids["first"], preset),
        "outline": json.dumps(build_context_pack(conn, ids["first"], "outline"), ensure_ascii=False, sort_keys=True),
    }


def test_list_returns_planned_unit_for_every_state(debt_book) -> None:
    client, _, book_id, ids, debts = debt_book
    got = {f["id"]: f[FIELD] for f in client.get(f"/api/books/{book_id}/foreshadows?include_deleted=true").json()}
    assert got == {fid: (None if name == "chưa gắn" else ids["later"]) for name, fid in debts.items()}
    plain = client.get(f"/api/books/{book_id}/foreshadows").json()
    assert debts["rác"] not in {f["id"] for f in plain}
    assert all(FIELD in f for f in plain)


def test_field_is_read_only(debt_book) -> None:
    client, conn, book_id, ids, debts = debt_book
    rows = "SELECT * FROM foreshadow ORDER BY id"
    before = [tuple(r) for r in conn.execute(rows)]
    assert client.put(f"/api/foreshadows/{debts['mở']}", json={FIELD: ids["act"]}).status_code == 400
    body = {"label": "Mới", "content": "Mới", FIELD: ids["act"]}
    assert client.post(f"/api/books/{book_id}/foreshadows", json=body).status_code == 400
    assert [tuple(r) for r in conn.execute(rows)] == before


def test_field_never_reaches_ai_prompts(debt_book) -> None:
    client, conn, book_id, ids, _ = debt_book
    before = _prompts(conn, book_id, ids)
    assert "Chuyện mở" in "".join(before.values())
    client.get(f"/api/books/{book_id}/foreshadows?include_deleted=true")
    assert _prompts(conn, book_id, ids) == before
    assert not [name for name, text in before.items() if FIELD in text]
    # Các gói gửi AI đọc mạch ngầm qua hàm này, nên trường mới không được nằm ở đây.
    assert all(FIELD not in f for f in world.list_foreshadows(conn, book_id, include_deleted=True))
    conn.execute("UPDATE plot_unit SET status = 'closed' WHERE id = ?", (ids["act"],))
    conn.commit()
    assert FIELD not in build_consolidate_prompt(conn, ids["act"], get_effective_preset(conn, book_id))
