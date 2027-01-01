"""Kiểm thử strip_entity_ids (P3/P6 a-f), content_display API (k) và giao diện bỏ mã / nút Kiểm tra (l, m)."""

from __future__ import annotations

from pathlib import Path
import re
import unicodedata

from fastapi.testclient import TestClient

from app.main import create_app
from app.storage import open_database
from app.world import list_story_events, strip_entity_ids

_REPO_ROOT = Path(__file__).resolve().parent.parent


def test_p6_a_char_id_followed_by_matching_name_not_duplicated() -> None:
    """(a) C-<id> đứng ngay trước tên đúng thì bỏ mã, không lặp tên."""
    names = {1: "Bắc", 2: "Vân Chi"}
    assert (
        strip_entity_ids("C-1 Bắc và C-2 Vân Chi gặp nhau.", names)
        == "Bắc và Vân Chi gặp nhau."
    )


def test_p6_b_standalone_char_id_replaced_and_empty_parens_removed() -> None:
    """(b) C-<id> đứng một mình đổi thành tên; ngoặc rỗng còn lại bị bỏ."""
    names = {1: "Bắc"}
    assert strip_entity_ids("C-1 đi trước", names) == "Bắc đi trước"
    assert strip_entity_ids("Lan (C-9) đi trước", names) == "Lan đi trước"
    assert strip_entity_ids("Lan ( C-9 ) đi trước", names) == "Lan đi trước"


def test_p6_c_unknown_char_id_removed_without_extra_space() -> None:
    """(c) C-<id> không có trong từ điển thì bỏ mã, dọn khoảng trắng trước dấu câu."""
    names = {1: "Bắc"}
    assert strip_entity_ids("C-9 Lan đến", names) == "Lan đến"
    assert strip_entity_ids("Gặp C-9.", names) == "Gặp."


def test_p6_d_other_entity_ids_and_brackets_punctuation_cleaned() -> None:
    """(d) Xóa E-, S-, G-, T-, bỏ ngoặc rỗng []/(), dọn khoảng trắng trước dấu câu."""
    res = strip_entity_ids("Nhắc lại E-12, S-3 và G-4 [T-7].", {1: "Bắc"})
    assert res == "Nhắc lại."
    for token in ("E-12", "S-3", "G-4", "T-7", "[]", " ,", " ."):
        assert token not in res


def test_p6_e_negative_cases_and_word_boundary() -> None:
    """(e) Không đổi ABC-1, C-0, c-1 Bắc; tên sau mã phải kết thúc ở ranh giới từ."""
    names = {1: "Bắc"}
    assert strip_entity_ids("ABC-1", names) == "ABC-1"
    assert strip_entity_ids("C-0", names) == "C-0"
    assert strip_entity_ids("c-1 Bắc", names) == "c-1 Bắc"
    assert strip_entity_ids("C-1 Bắca", names) == "Bắc Bắca"
    assert strip_entity_ids("C-1 bắc", names) == "Bắc bắc"


def test_p6_f_nfd_to_nfc_none_empty_and_newlines_preserved() -> None:
    """(f) Chuẩn hóa NFD -> NFC, None/rỗng -> '', giữ nguyên xuống dòng."""
    assert strip_entity_ids(None, {1: "Bắc"}) == ""
    assert strip_entity_ids("", {1: "Bắc"}) == ""

    nfd_text = unicodedata.normalize("NFD", "C-1 Bắc\n\nC-2 Vân Chi nhắc E-5.")
    nfd_names = {
        1: unicodedata.normalize("NFD", "Bắc"),
        2: unicodedata.normalize("NFD", "Vân Chi"),
    }
    res = strip_entity_ids(nfd_text, nfd_names)
    assert res == "Bắc\n\nVân Chi nhắc."
    assert unicodedata.is_normalized("NFC", res)


def test_p6_k_api_story_events_content_display_keeps_db_and_uses_deleted_chars(tmp_path: Path) -> None:
    """(k) GET /api/books/{book_id}/story_events trả content_display, giữ DB nguyên và giữ tên nhân vật ở thùng rác."""
    db_path = tmp_path / "p6_k.db"
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app)

    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
    book = client.post("/api/books", json={"title": "Sách P6k"}).json()
    c1 = client.post(f"/api/books/{book['id']}/characters", json={"name": "Bắc"}).json()
    c2 = client.post(f"/api/books/{book['id']}/characters", json={"name": "Vân Chi"}).json()
    assert c1["id"] == 1
    assert c2["id"] == 2

    raw_content_1 = "C-1 Bắc và C-2 Vân Chi gặp nhau."
    raw_content_2 = "C-99 Lan mang theo E-5."

    ev1 = client.post(
        f"/api/books/{book['id']}/story_events",
        json={"content": raw_content_1, "day_certainty": "unknown"},
    ).json()
    ev2 = client.post(
        f"/api/books/{book['id']}/story_events",
        json={"content": raw_content_2, "day_certainty": "unknown"},
    ).json()

    # Xóa nhân vật 2 vào thùng rác -> content_display vẫn phải giải ra Vân Chi
    assert client.delete(f"/api/characters/{c2['id']}").status_code == 204

    resp = client.get(f"/api/books/{book['id']}/story_events")
    assert resp.status_code == 200
    items = {item["id"]: item for item in resp.json()}

    assert items[ev1["id"]]["content"] == raw_content_1
    assert items[ev1["id"]]["content_display"] == "Bắc và Vân Chi gặp nhau."

    assert items[ev2["id"]]["content"] == raw_content_2
    assert "Lan" in items[ev2["id"]]["content_display"]
    assert "C-99" not in items[ev2["id"]]["content_display"]
    assert "E-5" not in items[ev2["id"]]["content_display"]

    # DB và world.list_story_events vẫn giữ nguyên content có mã
    conn = open_database(db_path)
    try:
        db_row = conn.execute(
            "SELECT content FROM story_event WHERE id = ?", (ev1["id"],)
        ).fetchone()
        assert db_row["content"] == raw_content_1
        world_items = {ev["id"]: ev for ev in list_story_events(conn, book["id"])}
        assert world_items[ev1["id"]]["content"] == raw_content_1
        assert "content_display" not in world_items[ev1["id"]]
    finally:
        conn.close()


def test_p6_l_story_events_js_uses_content_display() -> None:
    """(l) story_events.js dùng content_display ở danh sách, thùng rác, hộp xóa hẳn, form sửa và so sánh trước khi gửi."""
    js_text = (_REPO_ROOT / "web" / "js" / "story_events.js").read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
        assert forbidden not in js_text
    assert "textContent = storyEvent.content;" not in js_text
    assert "textContent = storyEvent.content\n" not in js_text
    for expected in (
        "existing.content_display ??",
        "const eventText = (ev) => ev.content_display ??",
        "const evText = ev.content_display ??",
        "text.textContent = eventText(ev);",
        "link.textContent = eventText(re);",
    ):
        assert expected in js_text
    # Mọi chỗ đọc content thô chỉ được là phần dự phòng đứng sau content_display
    for line in js_text.splitlines():
        if ".content ||" in line and not re.search(r"\bfs\.", line):
            assert "content_display ??" in line or "debt.label ||" in line, line.strip()
    assert "contentTrim !== origContentDisplay" in js_text


def test_p6_m_editor_js_check_button_badge() -> None:
    """(m) Nút Kiểm tra lấy số việc của Tổng quan (như mục lục), gắn badge và aria-label, không innerHTML."""
    js_text = (_REPO_ROOT / "web" / "js" / "editor.js").read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
        assert forbidden not in js_text
    for expected in (
        "_updateFindingsButtonUi(findingsBtn, row)",
        "row?.work_count",
        "has-work",
        "count",
        "việc cần xem",
        "textContent",
    ):
        assert expected in js_text


def test_gd7_15b_keep_df_for_author_and_strip_df_for_ai(tmp_path: Path) -> None:
    """7.15b Phần A.1: tác giả giữ nguyên F-16, D-3; gửi AI (draft, brief_fallback, card_suggest) vẫn xóa D-, F-."""
    from app.pipeline.brief_fallback import render_brief_text
    from app.pipeline.card_suggest import build_card_suggest_prompt
    from app.pipeline.draft import build_draft_prompt
    from app.preset import get_effective_preset

    # 1. Đơn vị strip_entity_ids
    names = {1: "Bắc"}
    assert strip_entity_ids("C-1 lái F-16 về khu D-3 [E-5].", names) == "Bắc lái F-16 về khu D-3."
    assert (
        strip_entity_ids("C-1 giữ D-12 và theo F-3 [E-5].", names, strip_debt_fact_ids=True)
        == "Bắc giữ và theo."
    )

    # 2. DB + API content_display vs AI prompts
    db_path = tmp_path / "p15b_df.db"
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
    book = client.post("/api/books", json={"title": "Sách 15b"}).json()
    b_id = book["id"]
    c1 = client.post(f"/api/books/{b_id}/characters", json={"name": "Bắc", "tier": "main"}).json()
    ev = client.post(
        f"/api/books/{b_id}/story_events",
        json={"content": "C-1 Bắc thấy F-16 đáp xuống D-3 gần E-9.", "day_certainty": "unknown"},
    ).json()

    # API trang biên niên giữ F-16 và D-3, đổi C-1 -> Bắc, xóa E-9
    listed = client.get(f"/api/books/{b_id}/story_events").json()
    item = next(x for x in listed if x["id"] == ev["id"])
    assert item["content_display"] == "Bắc thấy F-16 đáp xuống D-3 gần."

    conn = open_database(db_path)
    try:
        from app.storage import create_chapter, save_chapter_content
        from app.world import create_fixed_fact, create_lore_entry

        create_fixed_fact(conn, b_id, "C-1 giữ sổ D-4 và mở khóa F-7.")
        create_lore_entry(conn, b_id, {"title": "Kho D-8 của C-1", "content": "Có máy bay F-16 thật.", "always_include": True})
        ch = create_chapter(conn, b_id, "Chương 1", number=1)
        ver = save_chapter_content(conn, ch["id"], "Bắc ghi lại.", source="manual")
        # Đánh dấu sự kiện thuộc phiên bản đã tóm tắt để FTS card_suggest đọc được
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (ver["id"], ch["id"]),
        )
        conn.execute(
            "UPDATE story_event SET chapter_id = ?, chapter_version_id = ? WHERE id = ?",
            (ch["id"], ver["id"], ev["id"]),
        )
        conn.commit()

        from app.world import rebuild_memory_fts
        rebuild_memory_fts(conn, b_id)

        # brief_fallback: xóa D- và F-, giữ C-1 -> Bắc
        brief_text = render_brief_text(
            {
                "frame": {"now": "C-1 theo dấu D-12 và F-9.", "continues_from": ""},
                "scenes": [],
                "callbacks": [],
                "must": "",
                "lens": "",
                "physical": "",
            },
            connection=conn,
            chapter_id=ch["id"],
        )
        assert "Bắc theo dấu." in brief_text
        assert "D-12" not in brief_text
        assert "F-9" not in brief_text

        # draft: xóa D- và F- trong fixed_facts & lore title, giữ C-1 -> Bắc
        preset = get_effective_preset(conn, b_id)
        outline = {
            "chapter_goal": "C-1 kiểm tra F-16 ở D-3",
            "time_plan": {"gap_days": 0, "certainty": "exact", "note": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "morning",
                    "location": "Sân bay",
                    "pov": f"C-{c1['id']}",
                    "present": [f"C-{c1['id']}"],
                    "purpose": "Khảo sát",
                    "beats": [
                        {
                            "kind": "plot",
                            "mode": "fixed",
                            "setup": "C-1 nhìn về kho D-5.",
                            "wants": [{"who": f"C-{c1['id']}", "want": "Tìm hiểu F-2"}],
                            "outcome": "Xác nhận",
                            "aim": None,
                            "actors": [f"C-{c1['id']}"],
                            "because": "",
                            "threads": [],
                            "debt_actions": [],
                            "reveals": [],
                            "relies_on": [],
                        }
                    ],
                }
            ],
            "ends_on": {"kind": "lửng", "text": "Hết cảnh."},
            "recall_queries": [],
            "proposals": {},
        }
        draft_prompt = build_draft_prompt(conn, ch["id"], outline, preset)
        assert "Bắc giữ sổ và mở khóa." in draft_prompt
        assert "D-4" not in draft_prompt
        assert "F-7" not in draft_prompt
        assert "Kho của Bắc:" in draft_prompt
        assert "D-8" not in draft_prompt

        # card_suggest: khối đoạn đã viết có nhắc tới xóa cả F-16 và D-3 (vì coi F-/D- là mã)
        cs_prompt = build_card_suggest_prompt(conn, c1["id"], preset=preset)
        excerpts_section = cs_prompt.split("## Các đoạn đã viết có nhắc tới", 1)[1].split("\n\n## ", 1)[0]
        assert "Bắc thấy đáp xuống gần." in excerpts_section
        assert "F-16" not in excerpts_section
        assert "D-3" not in excerpts_section
    finally:
        conn.close()



