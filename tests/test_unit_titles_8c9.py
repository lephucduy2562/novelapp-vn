"""Kiểm thử GĐ8c 8c.9 phần 1: cùng một hồi, một arc thì mọi chỗ ghi cùng một số."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
import sqlite3
import subprocess
import unicodedata

from fastapi.testclient import TestClient
import pytest

from app import storage, world
from app.main import create_app
from app.pipeline.card_suggest import build_card_suggest_prompt
from app.pipeline.consolidate import build_consolidate_prompt
from app.pipeline.plan_unit import build_plan_unit_prompt
from app.pipeline.update_state import _build_ledger_change_subject_labels
from app.preset.preset import get_effective_preset
from app.world import plot_unit as plot_unit_module
from app.world.plot_unit import _format_unit_title

REPO_ROOT = Path(__file__).resolve().parent.parent

# (cấp, số thứ tự, tên đã lưu, chữ phải hiện)
CASES = [
    ("act", 2, "", "Hồi 2"),
    ("act", 2, "   ", "Hồi 2"),
    ("act", 2, "Bến cũ", "Hồi 2 · Bến cũ"),
    ("act", 2, "Hồi 1: Tấm biển phủ bụi", "Hồi 2 · Tấm biển phủ bụi"),
    ("act", 2, "Hồi 1", "Hồi 2"),
    ("act", 2, "Hồi 1:", "Hồi 2"),
    ("act", 2, "HỒI 1 – Bến cũ", "Hồi 2 · Bến cũ"),
    ("act", 2, "Hồi 1 Bến cũ", "Hồi 2 · Bến cũ"),
    ("act", 2, "Hồi 1. Bến cũ", "Hồi 2 · Bến cũ"),
    ("act", 2, "Hồi 1: ...và rồi", "Hồi 2 · ...và rồi"),
    ("act", 2, "Hồi 1...và rồi", "Hồi 2 · ...và rồi"),
    ("act", 3, "Hồi 12: Bến cũ", "Hồi 3 · Bến cũ"),
    ("act", 3, "Hồi II - Bến cũ", "Hồi 3 · Bến cũ"),
    ("act", 3, "Hồi XIV: Bến cũ", "Hồi 3 · Bến cũ"),
    ("act", 3, "Hồi hai: Bến cũ", "Hồi 3 · Bến cũ"),
    ("act", 3, "Hồi Một", "Hồi 3"),
    ("act", 2, "Hồi ba mẹ con về quê", "Hồi 2 · Hồi ba mẹ con về quê"),
    ("act", 2, "Hồi ức", "Hồi 2 · Hồi ức"),
    ("act", 2, "Hồi sinh", "Hồi 2 · Hồi sinh"),
    ("act", 2, "Hồi 1a: Bến cũ", "Hồi 2 · Hồi 1a: Bến cũ"),
    ("act", 2, "Hồi 1-2: Bến cũ", "Hồi 2 · Hồi 1-2: Bến cũ"),
    ("act", 2, "Arc 1: Bến cũ", "Hồi 2 · Arc 1: Bến cũ"),
    ("act", 2, unicodedata.normalize("NFD", "Hồi 1: Bến cũ"), "Hồi 2 · Bến cũ"),
    ("act", 2, unicodedata.normalize("NFD", "Hồi ức"), "Hồi 2 · Hồi ức"),
    ("arc", 2, "", "Arc 2"),
    ("arc", 2, "Arc 3", "Arc 2"),
    ("arc", 2, "Arc 3 - Mùa mưa", "Arc 2 · Mùa mưa"),
    ("arc", 2, "Arcadia", "Arc 2 · Arcadia"),
    ("arc", 2, "Arc X-Men: khởi đầu", "Arc 2 · Arc X-Men: khởi đầu"),
    ("arc", 2, "Hồi 1: Bến cũ", "Arc 2 · Hồi 1: Bến cũ"),
]


@pytest.mark.parametrize(("level", "number", "title", "want"), CASES)
def test_format_unit_title(level: str, number: int, title: str, want: str) -> None:
    assert _format_unit_title(level, number, title) == want


def test_browser_gives_same_titles_as_server() -> None:
    """Chạy cùng danh sách tên qua phép ghép của trình duyệt, thêm mọi cách ghép chữ đầu, số, dấu ngăn, đuôi."""
    numbers = ["1", "12", "1a", "1.5", "1-2", "I", "ii", "IV", "VIII", "xiv", "XXXIX", "V.I.P", "một", "Bốn", "MƯỜI", "mười hai", "ức", "é"]
    combos = [
        (level, 2, unicodedata.normalize(form, f"{word}{gap}{number}{sep}{tail}"))
        for level, word, gap, number, sep, tail, form in itertools.product(
            ("act", "arc"), ("Hồi", "hồi", "HỒI", "Arc", "arc"), ("", " ", "  "), numbers,
            ("", " ", ":", ": ", " - ", "-", " – ", "— ", ". ", "...", " · ", ", ", ") ", "|"),
            ("", "Bến cũ", "2 người"), ("NFC", "NFD"),
        )
    ]
    items = [case[:3] for case in CASES] + combos
    script = (
        "const fs=require('fs'),vm=require('vm');const ctx={items:JSON.parse(fs.readFileSync(0,'utf8'))};"
        "vm.runInNewContext(fs.readFileSync('web/js/ui_text.js','utf8')+"
        "';globalThis.out=items.map(a=>_uiUnitTitle(...a));',ctx);console.log(JSON.stringify(ctx.out));"
    )
    proc = subprocess.run(
        ["node", "-e", script], cwd=REPO_ROOT, input=json.dumps(items), capture_output=True, encoding="utf-8", check=True
    )
    got = json.loads(proc.stdout)
    want = [_format_unit_title(*item) for item in items]
    assert [(i, w, g) for i, w, g in zip(items, want, got, strict=True) if w != g] == []


@pytest.fixture()
def unit_book(tmp_path: Path):
    """Sách giống sách 2 thật: arc, hồi thứ hai mang tên có số khác; thêm hồi không tên và hồi chưa gắn arc."""
    db_path = tmp_path / "unit_titles.db"
    client = TestClient(create_app(database_path=db_path, config_path=tmp_path / "cfg.toml"))
    assert client.post("/api/auth/setup", json={"password": "MatKhauThu123!"}).status_code == 204
    conn = storage.open_database(db_path)
    book_id = storage.create_book(conn, "Sách thử")["id"]
    chapter = storage.create_chapter(conn, book_id, "Chương 1")
    arc1, act1 = (u["id"] for u in world.list_plot_units(conn, book_id))
    arc2 = world.create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 3"})["id"]
    act2 = world.create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc2, "title": "Hồi 1: Tấm biển"})["id"]
    act3 = world.create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc2, "title": ""})["id"]
    loose = world.create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc2, "title": "Hồi ức"})["id"]
    conn.execute("UPDATE plot_unit SET parent_id = NULL WHERE id = ?", (loose,))
    conn.execute("UPDATE plot_unit SET summary = 'Tóm tắt đã gộp.', summary_so_far = 'Arc tới nay.' WHERE id IN (?, ?)", (arc1, act1))
    conn.commit()
    ids = {"arc1": arc1, "act1": act1, "arc2": arc2, "act2": act2, "act3": act3, "loose": loose}
    yield client, conn, book_id, chapter["id"], ids
    conn.close()


WANT = {"arc1": "Arc 1", "act1": "Hồi 1", "arc2": "Arc 2", "act2": "Hồi 2 · Tấm biển", "act3": "Hồi 3", "loose": "Hồi 4 · Hồi ức"}


def test_every_api_shows_the_same_number(unit_book) -> None:
    client, conn, book_id, chapter_id, ids = unit_book
    want = {ids[key]: text for key, text in WANT.items()}

    units = client.get(f"/api/books/{book_id}/plot_units").json()
    assert {u["id"]: u["display_title"] for u in units} == want
    assert {u["id"]: u["title"] for u in units} == {
        ids["arc1"]: "", ids["act1"]: "", ids["arc2"]: "Arc 3", ids["act2"]: "Hồi 1: Tấm biển", ids["act3"]: "", ids["loose"]: "Hồi ức",
    }
    overview = client.get(f"/api/books/{book_id}/overview").json()["plot_units"]
    acts = {i: t for i, t in want.items() if t.startswith("Hồi")}
    assert {u["id"]: u["display_title"] for u in overview} == acts
    assert all(_format_unit_title("act", u["act_number"], u["title"]) == u["display_title"] for u in overview)
    assert {u["id"]: u["act_number"] for u in units if u["level"] == "act"} == {u["id"]: u["act_number"] for u in overview}

    conn.execute("UPDATE chapter SET plot_unit_id = ? WHERE id = ?", (ids["act2"], chapter_id))
    conn.commit()
    [shelf_book] = [b for b in client.get("/api/shelf").json()["books"] if b["id"] == book_id]
    assert shelf_book["current_act_title"] == "Hồi 2 · Tấm biển"

    rows = [{"target_table": "plot_unit", "target_id": ids[key], "before_json": '{"status":"active"}', "after_json": '{"status":"closed"}'}
            for key in ("act2", "act3")]
    labels = [r["subject_label"] for r in _build_ledger_change_subject_labels(conn, rows)]
    assert labels == ["Hồi 2 · Tấm biển", "Hồi 3"]


def test_core_draft_shows_current_number_and_keeps_stored_text(unit_book) -> None:
    """Đề xuất soạn trước bản này chép tên cũ của hồi; màn hiện theo số đúng, dữ liệu đã lưu còn nguyên."""
    client, conn, book_id, chapter_id, ids = unit_book
    person = world.create_character(conn, book_id, {"name": "Lan", "tier": "support"})
    version = storage.save_chapter_content(conn, chapter_id, "Lan tới bến.")
    stored = json.dumps({"fields": {}, "plot_unit_id": ids["act2"], "plot_unit_title": "Hồi 1: Tấm biển"}, ensure_ascii=False)
    conn.execute(
        "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
        "VALUES (?, ?, 'core_draft', ?, ?, 'pending', '2026-12-26T00:00:00Z')",
        (book_id, version["id"], person["id"], stored),
    )
    conn.commit()
    [item] = client.get(f"/api/chapters/{chapter_id}/proposals").json()
    assert item["payload_json"]["plot_unit_title"] == "Hồi 2 · Tấm biển"
    assert conn.execute("SELECT payload_json FROM proposal").fetchone()[0] == stored


def _all_prompts(conn: sqlite3.Connection, book_id: int, chapter_id: int, person_id: int) -> dict[str, str]:
    preset = get_effective_preset(conn, book_id)
    from app.context_pack.builder import build_context_pack

    out = {
        f"plan_unit {u['id']}": build_plan_unit_prompt(conn, u["id"], preset)
        for u in world.list_plot_units(conn, book_id) if u["status"] != "closed"
    }
    out["outline"] = json.dumps(build_context_pack(conn, chapter_id, "outline"), ensure_ascii=False)
    out["card_suggest"] = build_card_suggest_prompt(conn, person_id, preset=preset)
    return out


def test_ai_prompts_do_not_use_display_title(unit_book, monkeypatch: pytest.MonkeyPatch) -> None:
    """Đổi hẳn phép ghép tên mà mọi gói gửi AI vẫn y nguyên, tức cách hiện số không lọt vào gói nào."""
    _, conn, book_id, chapter_id, ids = unit_book
    person_id = world.create_character(conn, book_id, {"name": "Lan", "tier": "main"})["id"]
    version = storage.save_chapter_content(conn, chapter_id, "Lan tới bến.")
    conn.execute("UPDATE chapter SET summary = 'Lan tới bến.', summarized_chapter_version_id = ? WHERE id = ?", (version["id"], chapter_id))
    conn.commit()
    next_id = storage.create_chapter(conn, book_id, "Chương 2")["id"]
    conn.execute("UPDATE plot_unit SET status = 'closed' WHERE id IN (?, ?)", (ids["act1"], ids["arc1"]))
    conn.execute("UPDATE chapter SET plot_unit_id = ? WHERE id = ?", (ids["act2"], next_id))
    conn.execute(
        "INSERT INTO consolidation (book_id, plot_unit_id, level, before_json, after_json, input_json, undone, created_at) "
        "VALUES (?, ?, 'act', '{}', '{}', '{\"chapters\": []}', 0, '2026-12-26T00:00:00Z')",
        (book_id, ids["act1"]),
    )
    conn.commit()
    preset = get_effective_preset(conn, book_id)

    def collect() -> dict[str, str]:
        out = _all_prompts(conn, book_id, next_id, person_id)
        for key in ("act1", "arc1"):
            out[f"consolidate {key}"] = build_consolidate_prompt(conn, ids[key], preset)
        return out

    before = collect()
    assert "- Hồi 1: Hồi 1: Tấm biển" in before["outline"]  # gói vẫn dùng tên đã lưu và cách đánh số riêng
    monkeypatch.setattr(plot_unit_module, "_format_unit_title", lambda *_: "@@TEN_HIEN@@")
    assert world.list_plot_units(conn, book_id)[0]["display_title"] == "@@TEN_HIEN@@"
    assert collect() == before
