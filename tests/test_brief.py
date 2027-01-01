"""Bộ kiểm thử GĐ6-NV08a: mã chọn nét, bản giao lối lùi đầy đủ và render_brief_text."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
from typing import Any

import httpx
import pytest

from app.context_pack import gather_candidates
from app.pipeline import (
    approve_outline,
    build_brief_prompt,
    build_draft_prompt,
    build_fallback_brief,
    check_brief,
    create_writing_run,
    get_chapter_plan,
    get_writing_step,
    list_writing_steps,
    render_brief_text,
    resume_writing_run,
    run_brief,
)
from app.preset import (
    DEFAULT_PRESET,
    get_effective_preset,
    get_preset,
    is_switch_on,
    update_preset,
)
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    create_address_term,
    create_character,
    create_character_goal,
    create_plot_thread,
    create_state_row,
    delete_character,
    update_setting_profile,
)
from tests.beats_helpers import make_beat, make_beats_plan


def _setup_brief_db(tmp_path: Path, name: str = "brief.db") -> tuple[sqlite3.Connection, int, int]:
    conn = open_database(tmp_path / name)
    book_id = int(create_book(conn, "Sách bản giao")["id"])
    lan_id = int(create_character(conn, book_id, {"name": "Lan", "tier": "main"})["id"])
    return conn, book_id, lan_id


def _make_outline(
    scenes: list[dict[str, Any]],
    *,
    gap_days: int = 1,
) -> dict[str, Any]:
    return {
        "chapter_goal": "Mục tiêu thử.",
        "time_plan": {"gap_days": gap_days, "certainty": "exact", "note": ""},
        "scenes": scenes,
        "ends_on": {"kind": "lắng", "text": "Kết."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _make_scene(
    scene_index: int = 1,
    *,
    day_offset: int = 0,
    flashback_day: int | None = None,
    time_of_day: str = "morning",
    location: str = "Nhà cũ",
    pov: str = "C-1",
    present: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "scene_index": scene_index,
        "day_offset": day_offset,
        "flashback_day": flashback_day,
        "time_of_day": time_of_day,
        "location": location,
        "pov": pov,
        "present": present if present is not None else [pov],
        "purpose": "Cảnh thử.",
        "beats": [],
    }


def _insert_ev(
    conn: sqlite3.Connection,
    *,
    book_id: int,
    chapter_id: int | None,
    chapter_version_id: int | None,
    story_day: int | None,
    content: str,
    character_ids: list[int],
    importance: int = 2,
    pinned: int = 0,
) -> int:
    cur = conn.execute(
        "INSERT INTO story_event ("
        "book_id, chapter_id, story_day, day_certainty, time_of_day, "
        "content, character_ids, importance, deleted, "
        "scene_index, kind, quote, chapter_version_id, importance_source, pinned"
        ") VALUES (?, ?, ?, ?, 'morning', ?, ?, ?, 0, 1, 'action', 'trích', ?, 'derived', ?)",
        (
            book_id,
            chapter_id,
            story_day,
            "unknown" if story_day is None else "exact",
            content,
            json.dumps(character_ids),
            importance,
            chapter_version_id,
            pinned,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def test_p9_c_fallback_now_wants_trait_and_corrupt_core(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P9.c: now lọc đúng 3 attr_key; wants ưu tiên goal rồi câu đầu inner_nature; voice lấy knowledge_voice; core_json hỏng -> {}."""
    conn = open_database(tmp_path / "p9_c.db")
    try:
        book_id = int(create_book(conn, "Sách c")["id"])
        c_lan = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {
                    "inner_nature": "Lõi dài hạn Lan",
                    "knowledge_voice": "gọn ghẽ",
                },
            },
        )
        c_minh = create_character(
            conn,
            book_id,
            {
                "name": "Minh",
                "tier": "main",
                "core_json": {
                    "inner_nature": "Lõi dài hạn Minh. Cẩn trọng từng bước",
                },
            },
        )
        c_hong = create_character(conn, book_id, {"name": "Hồng", "tier": "support"})

        import app.pipeline.brief_fallback as bf_mod

        orig_list_characters = bf_mod.list_characters

        def _list_chars_with_corrupt(connection: sqlite3.Connection, b_id: int, include_deleted: bool = False):
            rows = orig_list_characters(connection, b_id, include_deleted=include_deleted)
            for row in rows:
                if int(row["id"]) == int(c_hong["id"]):
                    row["core_json"] = "{bad-json"
            return rows

        monkeypatch.setattr(bf_mod, "list_characters", _list_chars_with_corrupt)

        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        update_chapter_story_days(conn, ch1["id"], 1, 5)

        # Trạng thái của Lan: body, possession, mood phải vào đúng thứ tự; location, role KHÔNG vào now
        create_state_row(conn, book_id, {"subject_character_id": c_lan["id"], "attr_key": "location", "value": "Quán trà", "from_chapter_number": 1})
        create_state_row(conn, book_id, {"subject_character_id": c_lan["id"], "attr_key": "mood", "value": "Căng thẳng", "from_chapter_number": 1})
        create_state_row(conn, book_id, {"subject_character_id": c_lan["id"], "attr_key": "possession", "value": "Chìa khóa", "from_chapter_number": 1})
        create_state_row(conn, book_id, {"subject_character_id": c_lan["id"], "attr_key": "body", "value": "Đau vai", "from_chapter_number": 1})
        create_state_row(conn, book_id, {"subject_character_id": c_lan["id"], "attr_key": "role", "value": "Thủ quỹ", "from_chapter_number": 1})

        # Mục tiêu cho Lan (mở ở ch1); Minh và Hồng không có mục tiêu
        create_character_goal(conn, c_lan["id"], {"content": "Lấy lại sổ", "opened_chapter_number": 1})

        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{c_lan['id']}",
                    present=[f"C-{c_lan['id']}", f"C-{c_minh['id']}", f"C-{c_hong['id']}", "C-999", f"C-{c_minh['id']}"],
                )
            ]
        )
        changes_before = conn.total_changes
        brief = build_fallback_brief(conn, ch2["id"], outline)
        assert conn.total_changes == changes_before

        people = brief["scenes"][0]["people"]
        assert [p["character"] for p in people] == [f"C-{c_lan['id']}", f"C-{c_minh['id']}", f"C-{c_hong['id']}"]

        p_lan, p_minh, p_hong = people
        assert p_lan["presence"] == "main"
        assert p_lan["now"] == (
            "Sức khỏe, thương tích: Đau vai; Vật mang theo, sở hữu: Chìa khóa; Tâm trạng: Căng thẳng"
        )
        assert "Quán trà" not in p_lan["now"] and "Thủ quỹ" not in p_lan["now"]
        assert p_lan["wants"] == {"what": "Lấy lại sổ", "from": "", "how": "", "stance": ""}
        assert p_lan["voice"] == ""
        assert p_lan["outward"] == ""
        assert p_lan["pressure"] == ""
        assert p_lan["grasp"] == ""
        assert p_lan["past"] == ""
        assert p_lan["who"] == ""
        assert "trait_in_scene" not in p_lan
        assert p_lan["knows"] == "" and p_lan["may_guess"] == "" and p_lan["misbelief"] == ""

        # Ca âm: Minh không có state -> now=""; không goal -> wants.what="" (không chép câu đầu inner_nature)
        assert p_minh["now"] == ""
        assert p_minh["wants"]["what"] == ""
        assert p_minh["voice"] == ""
        assert "trait_in_scene" not in p_minh

        # Ca hỏng core_json -> {}
        assert p_hong["wants"]["what"] == "" and p_hong["voice"] == ""
        assert "trait_in_scene" not in p_hong
        assert ch1["id"] > 0
    finally:
        conn.close()


def test_p9_d_fallback_looks_rules_and_appearance(tmp_path: Path) -> None:
    """P9.d: ngoại hình theo điểm nhìn, lần đầu, vắng >= threshold, fallback appearance, và hàng appearance."""
    conn = open_database(tmp_path / "p9_d.db")
    try:
        book_id = int(create_book(conn, "Sách d")["id"])
        update_preset(conn, book_id, {"looks_absent_chapters": 5})

        c_pov = create_character(
            conn,
            book_id,
            {"name": "Lan", "tier": "main", "core_json": {"appearance": "Gọn gàng"}},
        )
        c_first = create_character(
            conn,
            book_id,
            {"name": "Khải", "tier": "main", "core_json": {"appearance": "Cao gầy. Sẹo cằm"}},
        )
        c_absent_ok = create_character(
            conn,
            book_id,
            {"name": "Minh", "tier": "main", "core_json": {"appearance": "Kính gọng đen. Vạm vỡ"}},
        )
        c_absent_less = create_character(
            conn,
            book_id,
            {"name": "Hoa", "tier": "main", "core_json": {"appearance": "Dáng nhỏ"}},
        )
        c_changed = create_character(
            conn,
            book_id,
            {"name": "Tư", "tier": "main", "core_json": {"appearance": "Lưng còng"}},
        )
        c_changed_only_app = create_character(
            conn,
            book_id,
            {"name": "Bảy", "tier": "main", "core_json": {}},
        )
        c_first_with_app = create_character(
            conn,
            book_id,
            {"name": "Tám", "tier": "main", "core_json": {"appearance": "Mắt sắc"}},
        )

        # Chương N = 10: threshold = 5 -> vắng M = 10 - L - 1 >= 5 <=> L <= 4
        for _ in range(10):
            create_chapter(conn, book_id, "Ch")
        ch10 = [c for c in conn.execute("SELECT id, number FROM chapter WHERE book_id = ? ORDER BY number", (book_id,)).fetchall()][-1]

        conn.execute("UPDATE character SET last_seen_chapter_number = NULL WHERE id = ?", (c_pov["id"],))
        conn.execute("UPDATE character SET last_seen_chapter_number = NULL WHERE id = ?", (c_first["id"],))
        conn.execute("UPDATE character SET last_seen_chapter_number = 4 WHERE id = ?", (c_absent_ok["id"],))  # M = 5 == 5 -> có
        conn.execute("UPDATE character SET last_seen_chapter_number = 5 WHERE id = ?", (c_absent_less["id"],))  # M = 4 < 5 -> không
        conn.execute("UPDATE character SET last_seen_chapter_number = 8 WHERE id = ?", (c_changed["id"],))  # M = 1
        conn.execute("UPDATE character SET last_seen_chapter_number = 8 WHERE id = ?", (c_changed_only_app["id"],))
        conn.execute("UPDATE character SET last_seen_chapter_number = NULL WHERE id = ?", (c_first_with_app["id"],))
        conn.commit()

        # Hàng appearance cho c_changed (sau L=8, lấy id lớn nhất), c_changed_only_app, c_first_with_app
        create_state_row(conn, book_id, {"subject_character_id": c_changed["id"], "attr_key": "appearance", "value": "Cũ hơn", "from_chapter_number": 9})
        create_state_row(conn, book_id, {"subject_character_id": c_changed["id"], "attr_key": "appearance", "value": "Đeo khăn tang", "from_chapter_number": 9})
        create_state_row(conn, book_id, {"subject_character_id": c_changed_only_app["id"], "attr_key": "appearance", "value": "Băng kín đầu", "from_chapter_number": 9})
        create_state_row(conn, book_id, {"subject_character_id": c_first_with_app["id"], "attr_key": "appearance", "value": "Áo mưa rách", "from_chapter_number": 3})

        present_all = [
            f"C-{c_pov['id']}",
            f"C-{c_first['id']}",
            f"C-{c_absent_ok['id']}",
            f"C-{c_absent_less['id']}",
            f"C-{c_changed['id']}",
            f"C-{c_changed_only_app['id']}",
            f"C-{c_first_with_app['id']}",
        ]
        brief = build_fallback_brief(
            conn,
            int(ch10["id"]),
            _make_outline([_make_scene(1, pov=f"C-{c_pov['id']}", present=present_all)]),
        )
        by_ref = {p["character"]: p["looks"] for p in brief["scenes"][0]["people"]}

        assert by_ref[f"C-{c_pov['id']}"] == ""
        assert by_ref[f"C-{c_first['id']}"] == "(lần đầu xuất hiện) Cao gầy."
        assert by_ref[f"C-{c_absent_ok['id']}"] == "(vắng 5 chương) Kính gọng đen."
        assert by_ref[f"C-{c_absent_less['id']}"] == ""
        assert by_ref[f"C-{c_changed['id']}"] == "(diện mạo vừa đổi) Lưng còng; diện mạo hiện tại: Đeo khăn tang"
        assert by_ref[f"C-{c_changed_only_app['id']}"] == "(diện mạo vừa đổi) diện mạo hiện tại: Băng kín đầu"
        assert by_ref[f"C-{c_first_with_app['id']}"] == "(lần đầu xuất hiện) Mắt sắc; diện mạo hiện tại: Áo mưa rách"
    finally:
        conn.close()


def test_p9_e_fallback_not_knows_limited_and_omni(tmp_path: Path) -> None:
    """P9.e: not_knows của lối lùi luôn để rỗng cho mọi người có mặt (quyết định 17/11)."""
    conn = open_database(tmp_path / "p9_e.db")
    try:
        book_id = int(create_book(conn, "Sách e")["id"])
        lan = create_character(conn, book_id, {"name": "Lan"})["id"]
        minh = create_character(conn, book_id, {"name": "Minh"})["id"]
        hoa = create_character(conn, book_id, {"name": "Hoa"})["id"]

        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        update_chapter_story_days(conn, ch1["id"], 1, 5)
        v1 = save_chapter_content(conn, ch1["id"], "ch1")
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (v1["id"], ch1["id"]))
        conn.commit()

        # ev_pov_knows: Lan (pov) tham gia, Minh vắng -> Minh có dòng chưa biết (chỉ chứa tên bỏ mã C-)
        _insert_ev(
            conn, book_id=book_id, chapter_id=ch1["id"], chapter_version_id=v1["id"],
            story_day=5, content=f"C-{lan} giấu chìa khóa của C-{hoa}", character_ids=[lan], importance=3,
        )
        # ev_pov_absent: chỉ Hoa tham gia (cả Lan và Minh vắng, Hoa có mặt ở cảnh 1 nên đường k bắt được!)
        # -> third_limited: Lan không biết nên Minh KHÔNG có dòng này
        _insert_ev(
            conn, book_id=book_id, chapter_id=ch1["id"], chapter_version_id=v1["id"],
            story_day=4, content="Hoa đốt mảnh giấy", character_ids=[hoa], importance=2,
        )

        outline = _make_outline(
            [
                _make_scene(1, pov=f"C-{lan}", present=[f"C-{lan}", f"C-{minh}", f"C-{hoa}"]),
                _make_scene(2, pov=f"C-{minh}", present=[f"C-{minh}"]),
                _make_scene(3, pov=f"C-{lan}", present=[f"C-{lan}"]),
            ],
            gap_days=1,
        )
        brief_lim = build_fallback_brief(conn, ch2["id"], outline)
        s1_lim = {p["character"]: p["not_knows"] for p in brief_lim["scenes"][0]["people"]}
        assert s1_lim == {f"C-{lan}": [], f"C-{minh}": [], f"C-{hoa}": []}
    finally:
        conn.close()


def test_p9_f_fallback_callbacks_background_and_tracking_ids(tmp_path: Path) -> None:
    """P9.f: callbacks <= 3 không lặp giữa cảnh, loại khi thiếu pov/ít người; background <= 10 xếp theo ngày; used_ids."""
    conn = open_database(tmp_path / "p9_f.db")
    try:
        book_id = int(create_book(conn, "Sách f")["id"])
        lan = create_character(conn, book_id, {"name": "Lan"})["id"]
        minh = create_character(conn, book_id, {"name": "Minh"})["id"]
        hoa = create_character(conn, book_id, {"name": "Hoa"})["id"]

        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        ch3 = create_chapter(conn, book_id, "Ch 3", number=3)
        update_chapter_story_days(conn, ch1["id"], 1, 5)
        update_chapter_story_days(conn, ch2["id"], 6, 10)
        v1 = save_chapter_content(conn, ch1["id"], "ch1")
        v2 = save_chapter_content(conn, ch2["id"], "ch2")
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (v1["id"], ch1["id"]))
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (v2["id"], ch2["id"]))
        conn.commit()

        # 5 sự kiện đường d (ở ch1, >= 2 người): 4 cái có Lan + Minh, 1 cái chỉ Minh + Hoa (không có Lan -> bị loại)
        d_eids = []
        for idx in range(4):
            d_eids.append(
                _insert_ev(
                    conn, book_id=book_id, chapter_id=ch1["id"], chapter_version_id=v1["id"],
                    story_day=idx + 1, content=f"Chuyện chung {idx}", character_ids=[lan, minh], importance=3,
                )
            )
        ev_no_pov = _insert_ev(
            conn, book_id=book_id, chapter_id=ch1["id"], chapter_version_id=v1["id"],
            story_day=5, content="Chuyện Minh và Hoa không có Lan", character_ids=[minh, hoa], importance=3, pinned=1,
        )

        # Thêm nhiều sự kiện có Lan để vượt 10 cho background (gồm sự kiện không rõ ngày và sự kiện null chapter)
        _insert_ev(
            conn, book_id=book_id, chapter_id=None, chapter_version_id=None,
            story_day=None, content="Gốc xa không ngày", character_ids=[lan, minh], importance=3, pinned=1,
        )
        for day_i in range(8):
            _insert_ev(
                conn, book_id=book_id, chapter_id=ch2["id"], chapter_version_id=v2["id"],
                story_day=6 + (day_i % 4), content=f"Việc gần {day_i}", character_ids=[lan], importance=3, pinned=1,
            )

        update_preset(conn, book_id, {"candidate_caps": {"recent_chapters": 1}})
        outline = _make_outline(
            [
                _make_scene(1, pov=f"C-{lan}", present=[f"C-{lan}", f"C-{minh}"]),
                _make_scene(2, pov=f"C-{lan}", present=[f"C-{lan}", f"C-{minh}", f"C-{hoa}"]),
            ],
            gap_days=1,
        )
        brief = build_fallback_brief(conn, ch3["id"], outline)

        cb1 = brief["scenes"][0]["callbacks"]
        cb2 = brief["scenes"][1]["callbacks"]
        assert len(cb1) == 3
        assert len(cb2) == 2  # còn 1 sự kiện của ch1 + Gốc xa không ngày (vì E-6 cũng ở d)
        cb1_ids = [c["id"] for c in cb1]
        cb2_ids = [c["id"] for c in cb2]
        assert not (set(cb1_ids) & set(cb2_ids))
        assert f"E-{ev_no_pov}" not in cb1_ids + cb2_ids
        assert brief["used_ids"] == cb1_ids + cb2_ids

        # background <= 10, không có việc không có Lan, và sự kiện không rõ ngày đứng cuối
        bg1 = brief["scenes"][0]["background"]
        bg_parts = [p.strip() for p in bg1.split("; ") if p.strip()]
        assert len(bg_parts) == 10
        assert "Chuyện Minh và Hoa không có Lan" not in bg1
        assert bg_parts[-1] == "Gốc xa không ngày (có mặt: Lan, Minh)"

        # Ca âm khi pov không hợp lệ (C-999) ở truyện limited -> callbacks=[], background=""
        outline_bad_pov = _make_outline(
            [_make_scene(1, pov="C-999", present=[f"C-{lan}", f"C-{minh}"])]
        )
        brief_bad_pov = build_fallback_brief(conn, ch3["id"], outline_bad_pov)
        assert brief_bad_pov["scenes"][0]["callbacks"] == []
        assert brief_bad_pov["scenes"][0]["background"] == ""
        assert brief_bad_pov["used_ids"] == []
    finally:
        conn.close()


def test_p9_g_render_brief_text_exact_order_and_strip_ids(tmp_path: Path) -> None:
    """P9.g: render_brief_text đúng thứ tự dòng P7, bỏ dòng rỗng, sửa 'C-3 Bắc' -> 'Bắc', không còn mã id."""
    conn = open_database(tmp_path / "p9_g.db")
    try:
        book_id = int(create_book(conn, "Sách g")["id"])
        lan = create_character(conn, book_id, {"name": "Lan"})["id"]
        minh = create_character(conn, book_id, {"name": "Minh"})["id"]
        bac = create_character(conn, book_id, {"name": "Bắc"})["id"]

        create_address_term(
            conn,
            book_id,
            {"speaker_character_id": lan, "listener_character_id": minh, "self_term": "tôi", "listener_term": "anh"},
        )
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)

        hand_brief = {
            "frame": {
                "now": f"buổi sáng, ngày 1 cùng C-{bac} Bắc",
                "continues_from": f"mảnh giấy E-9 của C-{minh}",
            },
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": f"Quán cũ của C-{bac} Bắc (T-4)",
                    "pov": {"character": f"C-{lan}", "preoccupied_with": "khoản nợ S-2"},
                    "background": f"C-{lan} và C-{bac} Bắc từng gặp ở E-1",
                    "people": [
                        {
                            "character": f"C-{lan}",
                            "presence": "main",
                            "looks": "(lần đầu xuất hiện) gầy",
                            "past": f"từng gặp C-{minh} ở E-2",
                            "now": "mệt G-3",
                            "wants": {
                                "what": "hỏi chuyện",
                                "from": f"C-{minh}",
                                "how": "nói khéo",
                                "stance": "có điều kiện",
                            },
                            "pressure": "sợ mất sổ",
                            "voice": "nói ngắn",
                            "grasp": "không rành sổ sách",
                            "knows": f"C-{minh} giữ tiền",
                            "not_knows": [f"C-{lan} chưa biết việc C-{bac} Bắc", "chưa mở két"],
                            "misbelief": f"tin C-{minh} đi vắng",
                            "may_guess": "đoán có người báo tin",
                        },
                        {
                            "character": f"C-{minh}",
                            "presence": "main",
                            "looks": "",
                            "now": "",
                            "wants": {"what": "", "from": "", "how": "", "stance": ""},
                            "voice": "trầm",
                            "outward": "lảng tránh khi bị hỏi",
                            "knows": "",
                            "not_knows": [],
                            "misbelief": "",
                            "may_guess": "",
                        },
                    ],
                    "callbacks": [{"id": "E-7", "how": f"nhắc lại lời C-{bac} Bắc ở S-4"}],
                    "must": ["không lộ mật khẩu T-1"],
                    "lens": "bàn tay nắm mép bàn",
                    "physical": "Lan ngồi ghế gỗ, cầm chén trà",
                }
            ],
            "used_ids": ["E-7"],
        }

        rendered = render_brief_text(hand_brief, conn, ch1["id"])
        expected = "\n".join(
            [
                "BẢN GIAO",
                "Bây giờ: buổi sáng, ngày 1 cùng Bắc",
                "Nối từ: mảnh giấy của Minh",
                "",
                "CẢNH 1 — Quán cũ của Bắc",
                "Điểm nhìn: Lan — đang bận tâm: khoản nợ",
                "Xưng hô:",
                "  - Lan → Minh: Lan xưng tôi, gọi anh",
                "Chuyện cũ cần nắm: Lan và Bắc từng gặp ở",
                "Người có mặt:",
                "- Lan",
                "  Ngoại hình: (lần đầu xuất hiện) gầy",
                "  Chuyện cũ liên quan: từng gặp Minh ở",
                "  Lúc này: mệt",
                "  Muốn: hỏi chuyện — từ Minh — bằng cách: nói khéo — thái độ: có điều kiện",
                "  Điều đè nặng: sợ mất sổ",
                "  Giọng: nói ngắn",
                "  Tầm hiểu biết ở cảnh này: không rành sổ sách",
                "  Biết: Minh giữ tiền",
                "  Chưa biết: Lan chưa biết việc Bắc; chưa mở két",
                "  Tin sai: tin Minh đi vắng",
                "  Được đoán: đoán có người báo tin",
                "- Minh",
                "  Giọng: trầm",
                "  Lộ ra bên ngoài: lảng tránh khi bị hỏi",
                "Chi tiết cũ nên chạm:",
                "  - nhắc lại lời Bắc ở",
                "Buộc:",
                "  - không lộ mật khẩu",
                "Ống kính: bàn tay nắm mép bàn",
                "Trạng thái vật lý: Lan ngồi ghế gỗ, cầm chén trà",
            ]
        )
        assert rendered == expected
        assert "Bắc Bắc" not in rendered
        assert "E-7" not in rendered
        assert re.search(r"\b[CESGT]-[0-9]+\b", rendered) is None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P8 — Ba test còn lại của 6.8a
# ---------------------------------------------------------------------------


def test_p8_2_fallback_callbacks_excludes_single_present_participant_even_if_pov(
    tmp_path: Path,
) -> None:
    """P8.2: Sự kiện đường d nhưng trong cảnh chỉ có 1 người có mặt tham gia (kể cả là POV) -> không vào callbacks."""
    conn = open_database(tmp_path / "p8_2.db")
    try:
        book_id = int(create_book(conn, "Sách P8.2")["id"])
        lan = int(create_character(conn, book_id, {"name": "Lan"})["id"])
        minh = int(create_character(conn, book_id, {"name": "Minh"})["id"])
        vang = int(create_character(conn, book_id, {"name": "Vắng"})["id"])

        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        ch3 = create_chapter(conn, book_id, "Ch 3", number=3)
        update_chapter_story_days(conn, ch1["id"], 1, 2)
        update_chapter_story_days(conn, ch2["id"], 3, 4)
        v1 = save_chapter_content(conn, ch1["id"], "ch1")
        v2 = save_chapter_content(conn, ch2["id"], "ch2")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v2["id"], ch2["id"]),
        )
        conn.commit()

        # Chỉ có Lan (POV) có mặt ở cảnh, Vắng không có mặt -> hiện diện ∩ tham gia = {Lan} (1 người) -> loại
        ev_single = _insert_ev(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=2,
            content="Lan và Vắng từng nói chuyện riêng",
            character_ids=[lan, vang],
            importance=3,
            pinned=1,
        )
        # Cả Lan và Minh có mặt ở cảnh -> được vào callbacks
        ev_two = _insert_ev(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=2,
            content="Lan và Minh bàn kế hoạch",
            character_ids=[lan, minh],
            importance=3,
            pinned=1,
        )

        update_preset(conn, book_id, {"candidate_caps": {"recent_chapters": 1}})
        outline = _make_outline(
            [_make_scene(1, pov=f"C-{lan}", present=[f"C-{lan}", f"C-{minh}"])]
        )
        brief = build_fallback_brief(conn, ch3["id"], outline)
        cb_ids = [cb["id"] for cb in brief["scenes"][0]["callbacks"]]
        assert f"E-{ev_single}" not in cb_ids
        assert cb_ids == [f"E-{ev_two}"]
    finally:
        conn.close()


def test_p8_3_fallback_appearance_from_chapter_boundary(tmp_path: Path) -> None:
    """P8.3: appearance có from_chapter_number <= last_seen -> không vừa đổi; > last_seen -> có."""
    conn = open_database(tmp_path / "p8_3.db")
    try:
        book_id = int(create_book(conn, "Sách P8.3")["id"])
        pov = int(create_character(conn, book_id, {"name": "Lan"})["id"])
        ch_eq = int(
            create_character(
                conn, book_id, {"name": "Bằng", "core_json": {"appearance": "Cao"}}
            )["id"]
        )
        ch_lt = int(
            create_character(
                conn, book_id, {"name": "Nhỏ", "core_json": {"appearance": "Gầy"}}
            )["id"]
        )
        ch_gt = int(
            create_character(
                conn, book_id, {"name": "Mới", "core_json": {"appearance": "Rắn rỏi"}}
            )["id"]
        )

        chapters = [create_chapter(conn, book_id, f"Ch {i}") for i in range(1, 11)]
        ch10_id = int(chapters[-1]["id"])
        update_preset(conn, book_id, {"looks_absent_chapters": 10})

        for cid in (ch_eq, ch_lt, ch_gt):
            conn.execute(
                "UPDATE character SET last_seen_chapter_number = 6 WHERE id = ?",
                (cid,),
            )
        conn.commit()

        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": ch_eq,
                "attr_key": "appearance",
                "value": "Áo nâu",
                "from_chapter_number": 6,
            },
        )
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": ch_lt,
                "attr_key": "appearance",
                "value": "Tóc búi",
                "from_chapter_number": 5,
            },
        )
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": ch_gt,
                "attr_key": "appearance",
                "value": "Khăn rằn",
                "from_chapter_number": 7,
            },
        )

        brief = build_fallback_brief(
            conn,
            ch10_id,
            _make_outline(
                [
                    _make_scene(
                        1,
                        pov=f"C-{pov}",
                        present=[f"C-{pov}", f"C-{ch_eq}", f"C-{ch_lt}", f"C-{ch_gt}"],
                    )
                ]
            ),
        )
        by_ref = {p["character"]: p["looks"] for p in brief["scenes"][0]["people"]}
        assert by_ref[f"C-{ch_eq}"] == ""
        assert by_ref[f"C-{ch_lt}"] == ""
        assert (
            by_ref[f"C-{ch_gt}"]
            == "(diện mạo vừa đổi) Rắn rỏi; diện mạo hiện tại: Khăn rằn"
        )
    finally:
        conn.close()


def test_p8_4_candidates_path_k_short_line_when_in_path_g_only(tmp_path: Path) -> None:
    """P8.4: Sự kiện chỉ ở đường g (không ở c, e, d, f) -> đường k in dạng ngắn."""
    conn = open_database(tmp_path / "p8_4.db")
    try:
        book_id = int(create_book(conn, "Sách P8.4")["id"])
        lan = int(create_character(conn, book_id, {"name": "Lan"})["id"])
        minh = int(create_character(conn, book_id, {"name": "Minh"})["id"])

        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        ch3 = create_chapter(conn, book_id, "Ch 3", number=3)
        update_chapter_story_days(conn, ch1["id"], 7, 8)
        update_chapter_story_days(conn, ch2["id"], 8, 8)
        v1 = save_chapter_content(conn, ch1["id"], "ch1")
        v2 = save_chapter_content(conn, ch2["id"], "ch2")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v2["id"], ch2["id"]),
        )
        conn.commit()
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, location, story_day, day_certainty, time_of_day, created_at) "
            "VALUES (?, ?, 1, 'Chợ huyện', 8, 'exact', 'morning', '2026-11-17T10:00:00+07:00')",
            (ch1["id"], v1["id"]),
        )
        conn.commit()

        # Chỉ 1 người tham gia (loại khỏi d), ở Ch 1 trong khi recent_chapters=1 lấy Ch 2 (loại khỏi c),
        # khác địa điểm với cảnh (loại khỏi f), không gắn goal (loại khỏi e), nhưng khớp recall_queries -> vào g!
        ev_g = _insert_ev(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=8,
            content="Minh nhặt chiếc trâm đồng dưới gốc đa",
            character_ids=[minh],
            importance=2,
            pinned=0,
        )

        update_preset(conn, book_id, {"candidate_caps": {"recent_chapters": 1}})
        outline = _make_outline(
            [
                _make_scene(
                    1,
                    location="Nhà cũ",
                    pov=f"C-{lan}",
                    present=[f"C-{lan}", f"C-{minh}"],
                )
            ],
            gap_days=1,
        )
        outline["recall_queries"] = ["chiếc trâm đồng"]

        cand = gather_candidates(
            conn, ch3["id"], outline, get_effective_preset(conn, book_id)
        )
        for path_key in ("c", "d", "e", "f"):
            assert not any(f"[E-{ev_g}]" in ln for ln in cand["lines_by_path"][path_key])
        assert any(f"[E-{ev_g}]" in ln for ln in cand["lines_by_path"]["g"])
        assert cand["lines_by_path"]["k"] == [f"- [E-{ev_g}] vắng mặt: Lan"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P9 — Các ca mới cho build_brief_prompt, check_brief, run_brief, bước briefing, preset
# ---------------------------------------------------------------------------


_BRIEF_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 5,
        "stream_gap_timeout_s": 5,
        "retry_count": 0,
    },
    "defaults": {
        "chat_model": "model-chinh",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "mock",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-brief",
        }
    ],
    "model": [
        {"name": "model-chinh", "provider": "mock", "max_output_tokens": 65536},
        {"name": "model-nho", "provider": "mock", "max_output_tokens": 8192},
    ],
}


def _make_brief_queued_transport(responses: list[dict[str, Any]]):
    recorded: list[dict[str, Any]] = []
    queue = list(responses)

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise AssertionError("Hết câu trả lời trong hàng đợi MockTransport.")
        spec = queue.pop(0)
        status = int(spec.get("status", 200))
        if status != 200:
            return httpx.Response(status, text=spec.get("text", "Server Error"))
        content = str(spec.get("content", ""))
        if body.get("stream"):
            chunk = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": content},
                            "finish_reason": spec.get("finish_reason", "stop"),
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 50},
                },
                ensure_ascii=False,
            )
            return httpx.Response(
                200,
                content=f"data: {chunk}\n\ndata: [DONE]\n\n".encode("utf-8"),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _seed_brief_outline_with_plan(
    conn: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
    direction: str = "Hướng thử",
) -> int:
    """Tạo writing_run ở awaiting_outline_approval và ghi chapter_plan đã duyệt."""
    cur = conn.execute(
        "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
        "VALUES (?, ?, 'awaiting_outline_approval', '2026-11-17T10:00:00+07:00')",
        (chapter_id, direction),
    )
    created_run_id = int(cur.lastrowid)
    conn.execute(
        "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
        "VALUES (?, ?, '2026-11-17T10:00:00+07:00', '2026-11-17T10:00:00+07:00')",
        (chapter_id, json.dumps(outline, ensure_ascii=False)),
    )
    conn.commit()
    return created_run_id


def test_p9_a_build_brief_prompt_blocks_ids_prev_chapter_extra_looks_and_rules(
    tmp_path: Path,
) -> None:
    """P9.a: 10 khối đúng thứ tự, (chưa có), giữ id, CHƯƠNG TRƯỚC trọn không lọc POV, extra 1 dòng, 4 loại Xuất hiện, quy tắc hợp qua các cảnh."""
    conn = open_database(tmp_path / "p9_a_prompt.db")
    try:
        book_id = int(create_book(conn, "Sách P9.a")["id"])
        lan = int(
            create_character(
                conn,
                book_id,
                {
                    "name": "Lan",
                    "tier": "main",
                    "core_json": {
                        "identity": "Thư ký tòa soạn",
                        "backstory": "Từng mất cha sớm",
                        "appearance": "Thon gọn",
                    },
                },
            )["id"]
        )
        minh = int(
            create_character(
                conn,
                book_id,
                {
                    "name": "Minh",
                    "tier": "support",
                    "core_json": {"identity": "Phóng viên trẻ", "appearance": "Tóc xoăn"},
                },
            )["id"]
        )
        hoa = int(
            create_character(
                conn,
                book_id,
                {"name": "Hoa", "tier": "main", "core_json": {"identity": "Chủ tiệm sách"}},
            )["id"]
        )
        tu = int(
            create_character(
                conn,
                book_id,
                {"name": "Tư", "tier": "main", "core_json": {"identity": "Thợ khóa"}},
            )["id"]
        )
        ong_ba = int(
            create_character(
                conn,
                book_id,
                {
                    "name": "Ông Ba",
                    "tier": "extra",
                    "core_json": {
                        "snapshot": "Bác bảo vệ cổng, áo bạc màu",
                    },
                },
            )["id"]
        )

        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
                "pov_character_id": lan,
            },
        )

        # Tạo 10 chương; Ch 9 là chương trước có 2 cảnh (Cảnh 2 vắng mặt Lan POV)
        ch_list = [create_chapter(conn, book_id, f"Ch {i}") for i in range(1, 11)]
        ch8 = ch_list[7]
        ch9 = ch_list[8]
        ch10 = ch_list[9]
        update_chapter_story_days(conn, int(ch8["id"]), 5, 6)
        update_chapter_story_days(conn, int(ch9["id"]), 8, 9)

        v8 = save_chapter_content(conn, int(ch8["id"]), "Ch8.")
        v9 = save_chapter_content(
            conn,
            int(ch9["id"]),
            "Lan bước vào phòng trực.\n\n***\n\nMinh đứng một mình ở sân sau đốt phong bì.",
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v8["id"], ch8["id"]),
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v9["id"], ch9["id"]),
        )
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, location, story_day, day_certainty, time_of_day, present_json, created_at) "
            "VALUES (?, ?, 1, 'Phòng trực', 9, 'exact', 'morning', ?, '2026-11-17T10:00:00+07:00')",
            (ch9["id"], v9["id"], json.dumps([lan, minh])),
        )
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, location, story_day, day_certainty, time_of_day, present_json, created_at) "
            "VALUES (?, ?, 2, 'Sân sau', 9, 'exact', 'evening', ?, '2026-11-17T10:00:00+07:00')",
            (ch9["id"], v9["id"], json.dumps([minh])),
        )

        # 4 loại Xuất hiện với looks_absent_chapters=5 tại Ch 10:
        # Lan (last_seen=9) -> đã tả gần đây; Minh (None) -> lần đầu xuất hiện;
        # Hoa (2) -> vắng 7 chương; Tư (8 + open appearance from 9) -> diện mạo vừa đổi
        conn.execute("UPDATE character SET last_seen_chapter_number = 9 WHERE id = ?", (lan,))
        conn.execute("UPDATE character SET last_seen_chapter_number = NULL WHERE id = ?", (minh,))
        conn.execute("UPDATE character SET last_seen_chapter_number = 2 WHERE id = ?", (hoa,))
        conn.execute("UPDATE character SET last_seen_chapter_number = 8 WHERE id = ?", (tu,))
        conn.commit()

        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": tu,
                "attr_key": "appearance",
                "value": "Mang băng ở tay",
                "from_chapter_number": 9,
            },
        )
        st_lan = create_state_row(
            conn,
            book_id,
            {"subject_character_id": lan, "attr_key": "mood", "value": "Căng thẳng"},
        )
        g_lan = create_character_goal(conn, lan, {"content": "Tìm bản thảo"})
        ev1 = _insert_ev(
            conn,
            book_id=book_id,
            chapter_id=int(ch9["id"]),
            chapter_version_id=int(v9["id"]),
            story_day=9,
            content=f"C-{lan} phát hiện bức thư mất dấu",
            character_ids=[lan, minh],
            importance=3,
        )

        preset = update_preset(
            conn,
            book_id,
            {
                "looks_absent_chapters": 5,
                "extra_role_prompts": {"brief": "Dặn thêm riêng vai brief"},
                "custom_notes": "Ghi chú tác giả P9a",
            },
        )["effective_preset"]

        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": lan,
                "listener_character_id": minh,
                "self_term": "chị",
                "listener_term": "em",
            },
        )

        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{lan}",
                    present=[f"C-{lan}", f"C-{minh}", f"C-{ong_ba}"],
                ),
                _make_scene(
                    2,
                    pov=f"C-{lan}",
                    present=[f"C-{hoa}", f"C-{tu}", f"C-{minh}"],
                ),
            ],
            gap_days=1,
        )
        _seed_brief_outline_with_plan(conn, int(ch10["id"]), outline)

        prompt = build_brief_prompt(conn, int(ch10["id"]), preset)

        # Kiểm thứ tự 10 khối và tiêu đề đúng chữ
        block_markers = [
            "Dặn thêm riêng vai brief",
            "Ghi chú tác giả P9a",
            f"## Ngôi kể\nNgôi thứ ba, theo một nhân vật: C-{lan} Lan",
            "## Câu dặn bối cảnh\n",
            "## Hồ sơ nhân vật có mặt\n",
            "## Ứng viên ký ức\n",
            "### Bảng ai biết gì\n(chưa có)",
            "## Nợ truyện\n(chưa có)",
            "## Danh sách cấm lộ ở chương này\n(chưa có)",
            "## Xưng hô hiện có\n",
            "## CHƯƠNG TRƯỚC\n",
            "## Dàn ý đã duyệt\n",
        ]
        positions = [prompt.index(m) for m in block_markers]
        assert positions == sorted(positions)
        assert "Thống kê ống kính" not in prompt
        assert "Tình trạng hiện tại (mới hơn hồ sơ, trái nhau thì theo phần này):" in prompt

        # Giữ nguyên id C-, E-, S-, G- (ev1 thuộc ch9 đã có trọn trong CHƯƠNG TRƯỚC nên đường k chỉ ghi mã theo người)
        assert f"[C-{lan}] — Chính" in prompt
        assert f"E-{ev1} (chương trước)" in prompt
        assert f"[E-{ev1}]" not in prompt
        assert f"[S-{st_lan['id']}]" in prompt
        assert f"[G-{g_lan['id']}]" in prompt

        # Đủ 4 loại Xuất hiện
        assert "Xuất hiện: đã tả gần đây" in prompt
        assert "Xuất hiện: lần đầu xuất hiện" in prompt
        assert "Xuất hiện: vắng 7 chương" in prompt
        assert "Xuất hiện: diện mạo vừa đổi" in prompt

        # Extra chỉ 1 dòng Hộp ba ý, không Xuất hiện
        ong_ba_section = prompt.split(f"### Ông Ba [C-{ong_ba}] — Thoáng qua\n", 1)[1].split(
            "\n\n", 1
        )[0]
        assert ong_ba_section == "Hộp ba ý: Bác bảo vệ cổng, áo bạc màu"
        assert "Xuất hiện:" not in ong_ba_section

        # CHƯƠNG TRƯỚC trọn vẹn cả 2 cảnh (kể cả CẢNH 2 không có POV Lan — đối chứng với build_draft_prompt)
        assert (
            "## CHƯƠNG TRƯỚC\n"
            "CẢNH 1\nLan bước vào phòng trực.\n\n"
            "CẢNH 2\nMinh đứng một mình ở sân sau đốt phong bì."
        ) in prompt
        draft_prompt = build_draft_prompt(conn, int(ch10["id"]), outline, preset)
        assert "Minh đứng một mình ở sân sau đốt phong bì." not in draft_prompt

        # Trường hợp rỗng ứng viên và xưng hô -> đều có "(chưa có)"
        b_empty = int(create_book(conn, "Sách rỗng P9a")["id"])
        ch_empty = int(create_chapter(conn, b_empty, "Ch 1 rỗng")["id"])
        lan_empty = int(create_character(conn, b_empty, {"name": "An", "tier": "main"})["id"])
        outline_empty = _make_outline(
            [_make_scene(1, pov=f"C-{lan_empty}", present=[f"C-{lan_empty}"])]
        )
        _seed_brief_outline_with_plan(conn, ch_empty, outline_empty)
        prompt_empty = build_brief_prompt(
            conn, ch_empty, get_effective_preset(conn, b_empty)
        )
        assert "## Ứng viên ký ức\n(chưa có)\n### Bảng ai biết gì\n(chưa có)" in prompt_empty
        assert "## Xưng hô hiện có\n(chưa có)" in prompt_empty
        assert "## CHƯƠNG TRƯỚC" not in prompt_empty
    finally:
        conn.close()


def test_p9_b_build_brief_prompt_card_trimming_steps(tmp_path: Path) -> None:
    """P9.b: Khối 4 > brief_card_chars (30.000) cắt 3 bậc theo 02 §6.2: backstory support -> backstory main -> appearance đã tả gần đây."""
    # Ca 1: nhiều support dài -> chỉ cắt backstory của support, giữ always + inner_nature + appearance, main còn nguyên
    conn1 = open_database(tmp_path / "p9_b_1.db")
    try:
        b1 = int(create_book(conn1, "Sách cắt 1")["id"])
        update_preset(conn1, b1, {"brief_card_chars": 30000})
        c_main = int(
            create_character(
                conn1,
                b1,
                {
                    "name": "Chính",
                    "tier": "main",
                    "core_json": {
                        "identity": "Vai chính",
                        "knowledge_voice": "Giọng chính giữ nguyên",
                        "inner_nature": "Nội tâm giữ nguyên",
                        "backstory": "Quá khứ giữ nguyên",
                        "appearance": "Dáng cao",
                    },
                },
            )["id"]
        )
        sup_ids: list[int] = []
        for idx in range(18):
            sup_ids.append(
                int(
                    create_character(
                        conn1,
                        b1,
                        {
                            "name": f"Phụ {idx}",
                            "tier": "support",
                            "core_json": {
                                "identity": f"Vai phụ còn {idx}",
                                "knowledge_voice": f"Vốn sống phụ {idx}",
                                "inner_nature": f"Nội tâm phụ giữ {idx}",
                                "backstory": "b" * 1850,
                                "appearance": "Mặt tròn",
                            },
                        },
                    )["id"]
                )
            )
        ch1 = int(create_chapter(conn1, b1, "Ch 1")["id"])
        present_1 = [f"C-{c_main}", *(f"C-{sid}" for sid in sup_ids)]
        outline = _make_outline([_make_scene(1, pov=f"C-{c_main}", present=present_1)])
        _seed_brief_outline_with_plan(conn1, ch1, outline)
        prompt1 = build_brief_prompt(conn1, ch1, get_effective_preset(conn1, b1))
        assert "b" * 100 not in prompt1
        assert "Nội tâm phụ giữ 0" in prompt1
        assert "Vai phụ còn 0" in prompt1
        assert "Vốn sống phụ 0" in prompt1
        assert "Ngoại hình: Mặt tròn" in prompt1
        assert "Nội tâm giữ nguyên" in prompt1
        assert "Quá khứ giữ nguyên" in prompt1
    finally:
        conn1.close()

    # Ca 2: nhiều main có backstory rất dài -> cắt backstory của main, giữ inner_nature + Ngoại hình
    conn2 = open_database(tmp_path / "p9_b_2.db")
    try:
        b2 = int(create_book(conn2, "Sách cắt 2")["id"])
        update_preset(conn2, b2, {"brief_card_chars": 30000})
        main_ids2: list[int] = []
        for idx in range(9):
            main_ids2.append(
                int(
                    create_character(
                        conn2,
                        b2,
                        {
                            "name": f"Chính Hai {idx}",
                            "tier": "main",
                            "core_json": {
                                "identity": f"Vai chính hai {idx}",
                                "knowledge_voice": f"Vốn sống hai {idx}",
                                "inner_nature": f"Nội tâm còn ở bước hai {idx}",
                                "backstory": "q" * 3800,
                                "appearance": "Mắt sáng",
                            },
                        },
                    )["id"]
                )
            )
        ch1 = int(create_chapter(conn2, b2, "Ch 1")["id"])
        present_2 = [f"C-{mid}" for mid in main_ids2]
        outline2 = _make_outline([_make_scene(1, pov=present_2[0], present=present_2)])
        _seed_brief_outline_with_plan(conn2, ch1, outline2)
        prompt2 = build_brief_prompt(conn2, ch1, get_effective_preset(conn2, b2))
        assert "q" * 100 not in prompt2
        assert "Chuyện cũ:" not in prompt2
        assert "Nội tâm còn ở bước hai 0" in prompt2
        assert "Ngoại hình: Mắt sáng" in prompt2
    finally:
        conn2.close()

    # Ca 3: cắt hết backstory mà vẫn vượt -> cắt appearance của người 'đã tả gần đây'; giữ lần đầu xuất hiện và inner_nature
    conn3 = open_database(tmp_path / "p9_b_3.db")
    try:
        b3 = int(create_book(conn3, "Sách cắt 3")["id"])
        update_preset(conn3, b3, {"brief_card_chars": 30000})
        ch_prev = create_chapter(conn3, b3, "Ch 1", number=1)
        ch_cur = create_chapter(conn3, b3, "Ch 2", number=2)
        del ch_prev
        main_ids3: list[int] = []
        for idx in range(9):
            cid3 = int(
                create_character(
                    conn3,
                    b3,
                    {
                        "name": f"Chính Ba {idx}",
                        "tier": "main",
                        "core_json": {
                            "identity": f"Vai chính ba {idx}",
                            "knowledge_voice": f"Vốn sống còn {idx}",
                            "inner_nature": "t" * 2000,
                            "backstory": "Quá khứ bị cắt",
                            "appearance": ("n" * 2000) if idx > 0 else "Diện mạo lần đầu giữ nguyên",
                        },
                    },
                )["id"]
            )
            if idx > 0:
                conn3.execute(
                    "UPDATE character SET last_seen_chapter_number = 1 WHERE id = ?",
                    (cid3,),
                )
            main_ids3.append(cid3)
        conn3.commit()
        present_3 = [f"C-{mid}" for mid in main_ids3]
        outline3 = _make_outline([_make_scene(1, pov=present_3[0], present=present_3)])
        _seed_brief_outline_with_plan(conn3, int(ch_cur["id"]), outline3)
        prompt3 = build_brief_prompt(conn3, int(ch_cur["id"]), get_effective_preset(conn3, b3))
        assert "Quá khứ bị cắt" not in prompt3
        assert "t" * 100 in prompt3  # inner_nature không bao giờ bị cắt
        assert "n" * 100 not in prompt3  # appearance của người 'đã tả gần đây' bị cắt
        assert "Vốn sống còn 0" in prompt3
        assert "Ngoại hình: Diện mạo lần đầu giữ nguyên" in prompt3  # lần đầu xuất hiện không bị cắt
    finally:
        conn3.close()


def test_p9_c_check_brief_rules_b1_b2_b3_b4() -> None:
    """P9.c: B2 callbacks/used_ids lạ (ca dương/âm), B3 thiếu người/presence/outward (âm/dương), B1 luôn rỗng, B4 vượt trần."""
    candidates = {"used_ids": ["E-1", "S-2"]}
    present_map = {1: [10, 20]}

    ok_brief = {
        "frame": {"now": "Sáng", "continues_from": ""},
        "scenes": [
            {
                "scene_index": 1,
                "setting": "Nhà",
                "pov": {"character": "C-10"},
                "background": "Ngắn",
                "people": [
                    {"character": "C-10", "presence": "main"},
                    {"character": "C-20", "presence": "main", "outward": "dè dặt"},
                ],
                "callbacks": [{"id": "E-1", "how": "Nhắc"}],
            }
        ],
        "used_ids": ["E-1", "S-2"],
    }
    assert check_brief(ok_brief, candidates, present_map) == []

    bad_brief = {
        "scenes": [
            {
                "scene_index": 1,
                "setting": "Nhà",
                "pov": {"character": "C-10"},
                "people": [{"character": "C-10", "presence": "main"}],
                "callbacks": [
                    {"id": "E-1", "how": "Hợp lệ"},
                    {"id": "E-999", "how": "Bịa"},
                ],
            }
        ],
        "used_ids": ["E-1", "S-888"],
    }
    errs = check_brief(bad_brief, candidates, present_map)
    codes = [e["code"] for e in errs]
    assert "B1" not in codes
    assert codes.count("B2") == 2
    assert codes.count("B3") == 1
    b2_msgs = [e["message"] for e in errs if e["code"] == "B2"]
    assert any("E-999" in m for m in b2_msgs)
    assert any("S-888" in m for m in b2_msgs)
    b3_msg = next(e["message"] for e in errs if e["code"] == "B3")
    assert "C-20" in b3_msg and "1" in b3_msg

    # B4 không tính mã C-/E-/S-/G-/T- và used_ids
    candidates_b4 = {"used_ids": ["E-1", "chữ-không-tính-trong-used_ids" * 5]}
    b4_brief = {
        "scenes": [
            {
                "scene_index": 1,
                "setting": "C-10",
                "pov": {"character": "C-10"},
                "people": [
                    {"character": "C-10", "presence": "main"},
                    {"character": "C-20", "presence": "main", "outward": "x"},
                ],
                "background": "Chữ dài",
            }
        ],
        "used_ids": ["chữ-không-tính-trong-used_ids" * 5],
    }
    assert check_brief(b4_brief, candidates_b4, present_map, max_text_chars=16) == []
    errs_b4 = check_brief(b4_brief, candidates_b4, present_map, max_text_chars=15)
    assert [e["code"] for e in errs_b4] == ["B4"]


def test_p9_d_run_brief_mock_transports_repairs_b4_b5_and_budget(tmp_path: Path) -> None:
    """P9.d: AI JSON đúng, hỏng 2 lần -> fallback, hỏng 1 lần -> retried, mã sửa B2/B3/B4 (50k->48k), B5 và over_budget."""
    conn = open_database(tmp_path / "p9_d.db")
    try:
        book_id = int(create_book(conn, "Sách P9.d")["id"])
        lan = int(create_character(conn, book_id, {"name": "Lan", "tier": "main"})["id"])
        minh = int(create_character(conn, book_id, {"name": "Minh", "tier": "support"})["id"])
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        v1 = save_chapter_content(conn, int(ch1["id"]), "ch1")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.commit()
        ev_valid = _insert_ev(
            conn,
            book_id=book_id,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(v1["id"]),
            story_day=1,
            content=f"C-{lan} và C-{minh} ký biên bản",
            character_ids=[lan, minh],
            importance=3,
            pinned=1,
        )

        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{lan}",
                    present=[f"C-{lan}", f"C-{minh}"],
                )
            ]
        )
        _seed_brief_outline_with_plan(conn, int(ch2["id"]), outline)

        # 1. JSON đúng + additions + notes_for_next_outline -> lưu chapter_plan, additions vào Buộc, notes không vào chữ
        valid_ai_brief = {
            "frame": {"now": "Buổi sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Phòng làm việc",
                    "pov": {"character": f"C-{lan}", "preoccupied_with": "bản hợp đồng"},
                    "background": "",
                    "people": [
                        {
                            "character": f"C-{lan}",
                            "now": "tỉnh táo",
                            "wants": {"what": "hỏi thẳng", "from": f"C-{minh}", "how": "", "stance": ""},
                        },
                        {"character": f"C-{minh}", "now": "dè chừng"},
                    ],
                    "callbacks": [{"id": f"E-{ev_valid}", "how": "nhắc chuyện ký biên bản"}],
                    "must": ["Mở đầu đúng nhịp"],
                    "lens": "cận mặt",
                    "physical": "",
                    "beats_plan": [],
                }
            ],
            "additions": [{"scene_index": 1, "text": "C-{0} kiểm tra dấu mộc".format(lan)}],
            "notes_for_next_outline": ["Nhắc chi tiết này ở chương sau nhưng không đưa cho vai viết"],
            "used_ids": [f"E-{ev_valid}"],
        }
        t_ok, _ = _make_brief_queued_transport(
            [{"content": json.dumps(valid_ai_brief, ensure_ascii=False)}]
        )
        saved_ok = run_brief(
            conn, int(ch2["id"]), config=_BRIEF_TEST_AI_CONFIG, transport=t_ok
        )
        plan_ok = get_chapter_plan(conn, int(ch2["id"]))
        assert plan_ok is not None
        assert plan_ok["brief_json"] == saved_ok
        assert "Buộc:\n  - Mở đầu đúng nhịp\n  - Lan kiểm tra dấu mộc" in plan_ok["brief_text"]
        assert "không đưa cho vai viết" not in plan_ok["brief_text"]
        assert re.search(r"\b[CESGT]-[0-9]+\b", plan_ok["brief_text"]) is None
        step_ok = list_writing_steps(conn, chapter_id=int(ch2["id"]))[0]
        assert step_ok["gate_results_json"][0]["result"] == "passed"
        assert step_ok["gate_results_json"][0]["warnings"] == []

        # 2. Hỏng 2 lần -> fallback, gate fell_back có lỗi khuôn
        t_fail2, _ = _make_brief_queued_transport(
            [{"content": '{"scenes": "sai"}'}, {"content": "không phải json"}]
        )
        fb_saved = run_brief(
            conn, int(ch2["id"]), config=_BRIEF_TEST_AI_CONFIG, transport=t_fail2
        )
        plan_fb = get_chapter_plan(conn, int(ch2["id"]))
        assert plan_fb is not None and plan_fb["brief_json"] == fb_saved
        step_fb = list_writing_steps(conn, chapter_id=int(ch2["id"]))[0]
        assert step_fb["gate_results_json"][0]["result"] == "fell_back"
        assert step_fb["gate_results_json"][0]["errors"]

        # 3. Sai khuôn 1 lần rồi đúng -> retried, dùng bản AI
        t_retry, _ = _make_brief_queued_transport(
            [
                {"content": '{"scenes": []}'},
                {"content": json.dumps(valid_ai_brief, ensure_ascii=False)},
            ]
        )
        saved_retry = run_brief(
            conn, int(ch2["id"]), config=_BRIEF_TEST_AI_CONFIG, transport=t_retry
        )
        assert saved_retry["scenes"][0]["setting"] == "Phòng làm việc"
        step_retry = list_writing_steps(conn, chapter_id=int(ch2["id"]))[0]
        assert step_retry["gate_results_json"][0]["result"] == "retried"

        # 4. B2 + B3 được mã sửa, B5 khi model max_output_tokens = 8192, over_budget khi trần nhỏ
        b2_b3_brief = {
            "frame": {"now": "Chiều", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân nhà",
                    "people": [{"character": f"C-{lan}", "now": "đợi"}],  # thiếu C-{minh}
                    "callbacks": [
                        {"id": f"E-{ev_valid}", "how": "hợp lệ"},
                        {"id": "E-9999", "how": "bịa"},
                    ],
                    "beats_plan": [],
                }
            ],
            "used_ids": [f"E-{ev_valid}", "S-9999"],
        }
        update_preset(
            conn,
            book_id,
            {
                "role_models": {"brief": "model-nho"},
                "context_budget_chars": {"brief": 1000},
            },
        )
        t_rep, _ = _make_brief_queued_transport(
            [{"content": json.dumps(b2_b3_brief, ensure_ascii=False)}]
        )
        repaired = run_brief(
            conn, int(ch2["id"]), config=_BRIEF_TEST_AI_CONFIG, transport=t_rep
        )
        assert [c["id"] for c in repaired["scenes"][0]["callbacks"]] == [f"E-{ev_valid}"]
        assert repaired["used_ids"] == [f"E-{ev_valid}"]
        assert {p["character"] for p in repaired["scenes"][0]["people"]} == {
            f"C-{lan}",
            f"C-{minh}",
        }
        step_rep = list_writing_steps(conn, chapter_id=int(ch2["id"]))[0]
        gate_rep = step_rep["gate_results_json"][0]
        assert {e["code"] for e in gate_rep["errors"]} == {"B2", "B3"}
        assert len(gate_rep["warnings"]) == 1 and gate_rep["warnings"][0]["code"] == "B5"
        assert "8192" in gate_rep["warnings"][0]["message"]
        assert gate_rep["over_budget"] is True

        # 5. Bản giao ~50.000 ký tự -> cắt callbacks rồi background rồi setting xuống <= 48.000, không mất people
        update_preset(conn, book_id, {"role_models": {"brief": "model-chinh"}})
        big_people_text = "p" * 47500
        big_brief = {
            "frame": {"now": "", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": " ".join(["s" * 9] * 90),  # 899 ký tự
                    "background": " ".join(["b" * 9] * 80),  # 799 ký tự
                    "people": [
                        {"character": f"C-{lan}", "now": big_people_text},
                        {"character": f"C-{minh}", "now": "m"},
                    ],
                    "callbacks": [{"id": f"E-{ev_valid}", "how": "c" * 850}],
                    "beats_plan": [],
                }
            ],
            "used_ids": [f"E-{ev_valid}"],
        }
        t_big, _ = _make_brief_queued_transport(
            [{"content": json.dumps(big_brief, ensure_ascii=False)}]
        )
        trimmed = run_brief(
            conn, int(ch2["id"]), config=_BRIEF_TEST_AI_CONFIG, transport=t_big
        )
        from app.pipeline.brief import _count_brief_text_chars

        assert _count_brief_text_chars(trimmed) <= 48000
        assert trimmed["scenes"][0]["callbacks"] == []
        assert trimmed["scenes"][0]["background"] == ""
        assert len(trimmed["scenes"][0]["setting"]) < 899
        assert trimmed["scenes"][0]["people"][0]["now"] == big_people_text
        step_big = list_writing_steps(conn, chapter_id=int(ch2["id"]))[0]
        gate_big = step_big["gate_results_json"][0]
        assert any(e["code"] == "B4" for e in gate_big["errors"])
        assert gate_big["warnings"] == []
    finally:
        conn.close()


def test_p9_e_writing_run_briefing_flow_disable_error_and_reapprove(tmp_path: Path) -> None:
    """P9.e: Luồng đầy đủ có briefing, input_json draft đúng brief_text không id, tắt brief_enabled, lỗi/resume briefing, duyệt lại xóa brief cũ."""
    conn = open_database(tmp_path / "p9_e_flow.db")
    try:
        book_id = int(create_book(conn, "Sách P9.e flow")["id"])
        lan = int(create_character(conn, book_id, {"name": "Lan", "tier": "main"})["id"])
        minh = int(create_character(conn, book_id, {"name": "Minh", "tier": "support"})["id"])
        th = create_plot_thread(conn, book_id, {"title": "Tuyến", "status": "active"})
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        update_setting_profile(
            conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": lan}
        )
        update_preset(conn, book_id, {"auto_refine": False})

        outline = {
            "chapter_goal": "Gặp mặt ở sân.",
            "time_plan": {"gap_days": 0, "certainty": "exact", "note": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "morning",
                    "location": "Sân nhà",
                    "pov": f"C-{lan}",
                    "present": [f"C-{lan}", f"C-{minh}"],
                    "purpose": "Trao đổi.",
                    "beats": [
                        make_beat("Lan hỏi chuyện.", actors=[f"C-{lan}"], threads=[f"T-{th['id']}"]),
                        make_beat("Minh trả lời.", actors=[f"C-{minh}"], threads=[f"T-{th['id']}"]),
                    ],
                },
                {
                    "scene_index": 2,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "afternoon",
                    "location": "Phòng khách",
                    "pov": f"C-{lan}",
                    "present": [f"C-{lan}", f"C-{minh}"],
                    "purpose": "Chốt lại.",
                    "beats": [
                        make_beat("Lan gật đầu.", actors=[f"C-{lan}"], threads=[f"T-{th['id']}"]),
                        make_beat("Minh ra về.", actors=[f"C-{minh}"], threads=[f"T-{th['id']}"]),
                    ],
                },
            ],
            "ends_on": {"kind": "lửng", "text": "Chờ hồi âm."},
            "recall_queries": [],
            "proposals": {
                "new_characters": [],
                "new_threads": [],
                "new_debts": [],
                "new_facts": [],
                "closes_act": False,
            },
        }
        ai_brief = {
            "frame": {"now": "Buổi sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Sân nhà đầy nắng",
                    "pov": {"character": f"C-{lan}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        {"character": f"C-{lan}", "now": "bình tĩnh"},
                        {"character": f"C-{minh}", "now": "vội vã"},
                    ],
                    "callbacks": [],
                    "must": ["Giữ đúng lời hẹn"],
                    "beats_plan": make_beats_plan(2),
                },
                {
                    "scene_index": 2,
                    "setting": "Phòng khách yên ắng",
                    "pov": {"character": f"C-{lan}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        {"character": f"C-{lan}", "now": "suy nghĩ"},
                        {"character": f"C-{minh}", "now": "im lặng"},
                    ],
                    "callbacks": [],
                    "must": [],
                    "beats_plan": make_beats_plan(2),
                },
            ],
            "used_ids": [],
        }
        sum_reply = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Sân nhà",
                    "time_of_day": "morning",
                    "time_expr": {
                        "text": "sáng",
                        "anchor": "previous_chapter",
                        "offset_days": 0,
                        "certainty": "exact",
                    },
                    "present": [
                        {"character": f"C-{lan}", "mode": "active"},
                        {"character": f"C-{minh}", "mode": "active"},
                    ],
                    "summary": "Lan hỏi chuyện Minh ở sân.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Lan và Minh nói chuyện ở sân.",
                    "participants": [f"C-{lan}", f"C-{minh}"],
                    "kind": "action",
                    "quote": "Lan hỏi Minh ở sân rồi Minh ra về.",
                }
            ],
            "chapter_summary": ("Lan hỏi chuyện Minh dưới sân nhà sáng sớm rồi hai người thống nhất kế hoạch. " * 7).strip()[:450],
            "one_line": "Lan hỏi Minh chuyện sáng.",
            "new_names": [],
            "ends_at": {"location": "Phòng khách", "hanging": "Chờ hồi âm."},
        }
        state_reply = {
            "review": "Không đổi.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
        }

        # 1. Luồng đủ 5 bước -> done; draft nhận đúng brief_text đã lưu và không có id
        t_full, _ = _make_brief_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": json.dumps(ai_brief, ensure_ascii=False)},
                {"content": "Lan hỏi Minh ở sân rồi Minh ra về."},
                {"content": json.dumps(sum_reply, ensure_ascii=False)},
                {"content": json.dumps(state_reply, ensure_ascii=False)},
            ]
        )
        run1 = create_writing_run(
            conn, int(ch1["id"]), "Hướng 1", config=_BRIEF_TEST_AI_CONFIG, transport=t_full
        )
        done1 = approve_outline(
            conn, run1["id"], outline, config=_BRIEF_TEST_AI_CONFIG, transport=t_full
        )
        assert done1["status"] == "done"

        plan1 = get_chapter_plan(conn, int(ch1["id"]))
        assert plan1 is not None and plan1["brief_text"]
        assert re.search(r"\b[CESGT]-[0-9]+\b", plan1["brief_text"]) is None

        steps1 = [
            s for s in list_writing_steps(conn, chapter_id=int(ch1["id"])) if s["writing_run_id"] == run1["id"]
        ]
        assert [s["role"] for s in reversed(steps1)] == [
            "outline",
            "brief",
            "draft",
            "summarize",
            "update_state",
        ]
        draft_step1 = get_writing_step(conn, next(s for s in steps1 if s["role"] == "draft")["id"])
        assert draft_step1["input_json"]["messages"][0]["role"] == "system"
        draft_content1 = draft_step1["input_json"]["messages"][1]["content"]
        assert plan1["brief_text"] in draft_content1
        assert re.search(r"\b[CESGT]-[0-9]+\b", draft_content1) is None

        # 2. Tắt brief_enabled + duyệt lại -> brief_json/brief_text cũ bị xóa về NULL lúc duyệt, không có bước brief, vẫn lưu bản lối lùi
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        update_preset(conn, book_id, {"brief_enabled": False, "auto_refine": False})
        t_off, rec_off = _make_brief_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": "Bản nháp dùng lối lùi."},
                {"content": json.dumps(sum_reply, ensure_ascii=False)},
                {"content": json.dumps(state_reply, ensure_ascii=False)},
            ]
        )
        run2 = create_writing_run(
            conn, int(ch2["id"]), "Hướng tắt brief", config=_BRIEF_TEST_AI_CONFIG, transport=t_off
        )
        done2 = approve_outline(
            conn, run2["id"], outline, config=_BRIEF_TEST_AI_CONFIG, transport=t_off
        )
        assert done2["status"] == "done"
        assert len(rec_off) == 4
        steps2 = [
            s for s in list_writing_steps(conn, chapter_id=int(ch2["id"])) if s["writing_run_id"] == run2["id"]
        ]
        assert not any(s["role"] == "brief" for s in steps2)
        plan2 = get_chapter_plan(conn, int(ch2["id"]))
        assert plan2 is not None and plan2["brief_text"] and "Sân nhà, buổi sáng" in plan2["brief_text"]
        draft_step2 = get_writing_step(conn, next(s for s in steps2 if s["role"] == "draft")["id"])
        assert draft_step2["input_json"]["messages"][0]["role"] == "system"
        assert plan2["brief_text"] in draft_step2["input_json"]["messages"][1]["content"]

        # 3. Lỗi ở briefing + duyệt lại dàn ý xóa brief cũ về NULL
        update_preset(conn, book_id, {"brief_enabled": True, "auto_refine": False})
        t_err, _ = _make_brief_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"status": 500, "text": "Down"},
            ]
        )
        run3 = create_writing_run(
            conn, int(ch2["id"]), "Hướng lỗi brief", config=_BRIEF_TEST_AI_CONFIG, transport=t_err
        )
        err3 = approve_outline(
            conn, run3["id"], outline, config=_BRIEF_TEST_AI_CONFIG, transport=t_err
        )
        assert err3["status"] == "error"
        assert err3["failed_status"] == "briefing"
        # Duyệt lại dàn ý mới trên ch2 đã xóa brief cũ của lần chạy trước
        cleared_plan = get_chapter_plan(conn, int(ch2["id"]))
        assert cleared_plan is not None
        assert cleared_plan["brief_json"] is None
        assert cleared_plan["brief_text"] is None

        # Chạy tiếp từ briefing -> done
        t_res, _ = _make_brief_queued_transport(
            [
                {"content": json.dumps(ai_brief, ensure_ascii=False)},
                {"content": "Lan hỏi Minh ở sân rồi Minh ra về."},
                {"content": json.dumps(sum_reply, ensure_ascii=False)},
                {"content": json.dumps(state_reply, ensure_ascii=False)},
            ]
        )
        done3 = resume_writing_run(
            conn, err3["id"], config=_BRIEF_TEST_AI_CONFIG, transport=t_res
        )
        assert done3["status"] == "done"
        assert get_chapter_plan(conn, int(ch2["id"]))["brief_text"] is not None
    finally:
        conn.close()


def test_p9_f_draft_updates_last_used_for_e_s(tmp_path: Path) -> None:
    """P9.f (GD6-NV08b): Lưu chương cập nhật last_used_chapter_number cho E-, S- trong used_ids = N; mã khác giữ nguyên."""
    conn = open_database(tmp_path / "p9_f_last_used.db")
    try:
        book_id = int(create_book(conn, "Sách P9.f last_used")["id"])
        lan = int(create_character(conn, book_id, {"name": "Lan", "tier": "main"})["id"])
        minh = int(create_character(conn, book_id, {"name": "Minh", "tier": "main"})["id"])
        th = create_plot_thread(conn, book_id, {"title": "Tuyến", "status": "active"})

        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        v1 = save_chapter_content(conn, int(ch1["id"]), "ch1")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.commit()

        ev_used = _insert_ev(
            conn,
            book_id=book_id,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(v1["id"]),
            story_day=1,
            content="Lan gặp Minh",
            character_ids=[lan, minh],
            importance=3,
            pinned=1,
        )
        ev_unused = _insert_ev(
            conn,
            book_id=book_id,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(v1["id"]),
            story_day=1,
            content="Minh đi vắng",
            character_ids=[minh],
            importance=2,
            pinned=1,
        )
        st_used = create_state_row(
            conn, book_id, {"subject_character_id": lan, "attr_key": "mood", "value": "Lo lắng"}
        )
        st_unused = create_state_row(
            conn, book_id, {"subject_character_id": minh, "attr_key": "mood", "value": "Vui"}
        )

        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{lan}",
                    present=[f"C-{lan}", f"C-{minh}"],
                ),
                _make_scene(
                    2,
                    pov=f"C-{lan}",
                    present=[f"C-{lan}", f"C-{minh}"],
                ),
            ]
        )
        outline["scenes"][0]["beats"] = [
            make_beat("Nhịp 1.", actors=[f"C-{lan}"], threads=[f"T-{th['id']}"]),
            make_beat("Nhịp 2.", actors=[f"C-{minh}"], threads=[f"T-{th['id']}"]),
        ]
        outline["scenes"][1]["beats"] = [
            make_beat("Nhịp 1.", actors=[f"C-{lan}"], threads=[f"T-{th['id']}"]),
            make_beat("Nhịp 2.", actors=[f"C-{minh}"], threads=[f"T-{th['id']}"]),
        ]
        outline["ends_on"] = {"kind": "lửng", "text": "Hết."}
        outline["recall_queries"] = []
        outline["proposals"] = {"new_characters": [], "new_threads": [], "new_debts": [], "new_facts": [], "closes_act": False}

        ai_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Phòng",
                    "people": [{"character": f"C-{lan}"}, {"character": f"C-{minh}"}],
                    "callbacks": [{"id": f"E-{ev_used}", "how": "nhắc"}],
                    "beats_plan": make_beats_plan(2),
                },
                {
                    "scene_index": 2,
                    "setting": "Sân",
                    "people": [{"character": f"C-{lan}"}, {"character": f"C-{minh}"}],
                    "beats_plan": make_beats_plan(2),
                },
            ],
            "used_ids": [f"E-{ev_used}", f"S-{st_used['id']}"],
        }

        update_preset(conn, book_id, {"auto_refine": False})
        t_q, _ = _make_brief_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": json.dumps(ai_brief, ensure_ascii=False)},
                {"content": "Bản nháp chương hai."},
                {"status": 500, "text": "Stop at summarizing"},
            ]
        )
        run = create_writing_run(
            conn, int(ch2["id"]), "Hướng ch2", config=_BRIEF_TEST_AI_CONFIG, transport=t_q
        )
        after = approve_outline(
            conn, run["id"], outline, config=_BRIEF_TEST_AI_CONFIG, transport=t_q
        )
        assert after["failed_status"] == "summarizing"

        assert conn.execute("SELECT last_used_chapter_number FROM story_event WHERE id = ?", (ev_used,)).fetchone()[0] == 2
        assert conn.execute("SELECT last_used_chapter_number FROM story_event WHERE id = ?", (ev_unused,)).fetchone()[0] is None
        assert conn.execute("SELECT last_used_chapter_number FROM state_row WHERE id = ?", (st_used["id"],)).fetchone()[0] == 2
        assert conn.execute("SELECT last_used_chapter_number FROM state_row WHERE id = ?", (st_unused["id"],)).fetchone()[0] is None
    finally:
        conn.close()


def test_p9_i_preset_brief_settings_and_switches(tmp_path: Path) -> None:
    """P9.i: brief_text_chars mặc định 48000, khoảng 1000..200000, cấm bool; context_budget_chars.brief 366000; is_switch_on brief_enabled."""
    assert DEFAULT_PRESET["brief_text_chars"] == 48000
    assert DEFAULT_PRESET["context_budget_chars"]["brief"] == 366000
    assert is_switch_on(DEFAULT_PRESET, "brief_enabled") is True

    conn = open_database(tmp_path / "p9_i_preset.db")
    try:
        book_id = int(create_book(conn, "Sách preset brief")["id"])
        for bad_val in (999, 200001, True, False, "48000"):
            with pytest.raises(ValueError):
                update_preset(conn, book_id, {"brief_text_chars": bad_val})

        updated = update_preset(
            conn, book_id, {"brief_text_chars": 1000, "brief_enabled": False}
        )
        eff = updated["effective_preset"]
        assert eff["brief_text_chars"] == 1000
        assert is_switch_on(eff, "brief_enabled") is False

        eff_max = update_preset(
            conn, book_id, {"brief_text_chars": 200000, "brief_enabled": True}
        )["effective_preset"]
        assert eff_max["brief_text_chars"] == 200000
        assert is_switch_on(eff_max, "brief_enabled") is True
    finally:
        conn.close()


def test_68b_run_brief_valid_json_wrong_shape_falls_back(tmp_path: Path) -> None:
    """6.8b (1): AI trả JSON đúng cú pháp nhưng sai khuôn (thiếu scene_index) cả 2 lần -> brief_json lối lùi, gate fell_back."""
    conn, book_id, lan = _setup_brief_db(tmp_path, "68b_wrong_shape.db")
    try:
        ch = create_chapter(conn, book_id, "Chương 1")
        outline = _make_outline(
            [
                _make_scene(1, pov=f"C-{lan}", present=[f"C-{lan}"]),
                _make_scene(2, pov=f"C-{lan}", present=[f"C-{lan}"]),
            ]
        )
        writing_run_id = _seed_brief_outline_with_plan(conn, int(ch["id"]), outline)

        # Đúng cú pháp JSON nhưng thiếu scene_index=2
        bad_shape = json.dumps(
            {
                "frame": {"now": "Sáng", "continues_from": ""},
                "scenes": [{"scene_index": 1, "setting": "Nhà cũ", "people": [{"character": f"C-{lan}"}]}],
            },
            ensure_ascii=False,
        )
        t, recorded = _make_brief_queued_transport(
            [{"content": bad_shape}, {"content": bad_shape}]
        )
        res_brief = run_brief(
            conn,
            int(ch["id"]),
            writing_run_id=writing_run_id,
            config=_BRIEF_TEST_AI_CONFIG,
            transport=t,
        )
        assert len(recorded) == 2
        expected_fb = build_fallback_brief(conn, int(ch["id"]), outline)
        assert res_brief == expected_fb

        plan = get_chapter_plan(conn, int(ch["id"]))
        assert plan is not None
        assert plan["brief_json"] == expected_fb

        steps = [
            s
            for s in list_writing_steps(conn, chapter_id=int(ch["id"]))
            if s["writing_run_id"] == writing_run_id
        ]
        brief_step = get_writing_step(conn, steps[0]["id"])
        assert brief_step is not None
        assert brief_step["gate_results_json"][0]["result"] == "fell_back"
    finally:
        conn.close()


def test_68b_full_run_finishes_done_when_brief_fails_twice(tmp_path: Path) -> None:
    """6.8b (3): chạy cả lượt viết khi brief hỏng hai lần -> dùng bản lối lùi, bước viết vẫn chạy, lượt về done."""
    conn, book_id, lan = _setup_brief_db(tmp_path, "68b_brief_fail_run.db")
    try:
        minh = int(create_character(conn, book_id, {"name": "Minh", "tier": "main"})["id"])
        ch = create_chapter(conn, book_id, "Chương 1")
        update_preset(conn, book_id, {"brief_enabled": True, "auto_refine": False, "update_state_enabled": False})

        outline = _make_outline(
            [
                _make_scene(1, pov=f"C-{lan}", present=[f"C-{lan}", f"C-{minh}"]),
                _make_scene(2, pov=f"C-{lan}", present=[f"C-{lan}", f"C-{minh}"]),
            ]
        )
        outline["scenes"][0]["beats"] = [
            make_beat("Nhịp 1.", actors=[f"C-{lan}"]),
            make_beat("Nhịp 2.", actors=[f"C-{minh}"]),
        ]
        outline["scenes"][1]["beats"] = [
            make_beat("Nhịp 1.", actors=[f"C-{lan}"]),
            make_beat("Nhịp 2.", actors=[f"C-{minh}"]),
        ]

        draft_text = "Lan bước vào gian nhà giữa và gặp Minh bên bàn gỗ."
        valid_summary = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Gian nhà giữa",
                    "time_of_day": "morning",
                    "time_expr": {"text": "buổi sáng", "anchor": "previous_scene", "offset_days": 0, "certainty": "exact"},
                    "present": [{"character": f"C-{lan}", "mode": "active"}, {"character": f"C-{minh}", "mode": "silent"}],
                    "summary": "Lan gặp Minh tại gian nhà giữa.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Lan gặp Minh tại gian nhà giữa.",
                    "participants": [f"C-{lan}", f"C-{minh}"],
                    "kind": "action",
                    "quote": draft_text,
                }
            ],
            "chapter_summary": ("Lan bước vào gian nhà giữa gặp Minh để trao đổi công việc buổi sáng. " * 7).strip(),
            "one_line": "Lan gặp Minh tại gian nhà giữa.",
            "new_names": [],
            "ends_at": {"location": "Gian nhà giữa", "hanging": "Cả hai nhìn nhau im lặng."},
        }

        t, _ = _make_brief_queued_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": "không phải json"},
                {"content": "vẫn hỏng json"},
                {"content": draft_text},
                {"content": json.dumps(valid_summary, ensure_ascii=False)},
            ]
        )
        run = create_writing_run(conn, int(ch["id"]), "Hướng", config=_BRIEF_TEST_AI_CONFIG, transport=t)
        done = approve_outline(conn, run["id"], outline, config=_BRIEF_TEST_AI_CONFIG, transport=t)
        assert done["status"] == "done"

        steps = [
            s
            for s in list_writing_steps(conn, chapter_id=int(ch["id"]))
            if s["writing_run_id"] == run["id"]
        ]
        roles = [s["role"] for s in steps]
        assert "brief" in roles
        assert "draft" in roles
        brief_step = get_writing_step(conn, [s for s in steps if s["role"] == "brief"][0]["id"])
        assert brief_step is not None
        assert brief_step["gate_results_json"][0]["result"] == "fell_back"
    finally:
        conn.close()


def test_68b_fallback_background_strips_trailing_punctuation_and_empty_present(tmp_path: Path) -> None:
    """6.8b (4): lối lùi bỏ dấu ., ;, , cuối sự kiện trước (có mặt: …); bỏ tên nhân vật đã xóa mềm."""
    conn, book_id, lan = _setup_brief_db(tmp_path, "68b_bg_punct.db")
    try:
        khach = int(create_character(conn, book_id, {"name": "Khách Cũ", "tier": "extra"})["id"])
        update_setting_profile(conn, book_id, {"narrative_pov": "third_limited"})
        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        update_chapter_story_days(conn, int(ch1["id"]), 1, 1)
        v1 = save_chapter_content(conn, int(ch1["id"]), "Chương 1.")
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (v1["id"], ch1["id"]))
        conn.commit()

        _insert_ev(
            conn,
            book_id=book_id,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(v1["id"]),
            story_day=1,
            content="Lan đặt chiếc khóa đồng lên bàn.",
            character_ids=[lan],
            importance=2,
        )
        _insert_ev(
            conn,
            book_id=book_id,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(v1["id"]),
            story_day=1,
            content="Ngọn đèn trước hiên tắt phụt;",
            character_ids=[lan, khach],
            importance=2,
        )
        _insert_ev(
            conn,
            book_id=book_id,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(v1["id"]),
            story_day=1,
            content="Tiếng trống canh vang lên,",
            character_ids=[lan],
            importance=2,
        )
        # Xóa mềm Khách Cũ -> tên Khách Cũ không còn hiện trong (có mặt: …)
        delete_character(conn, khach)

        outline = _make_outline(
            [_make_scene(1, pov=f"C-{lan}", present=[f"C-{lan}"])]
        )
        fb = build_fallback_brief(conn, int(ch2["id"]), outline)
        bg = fb["scenes"][0]["background"]
        assert bg.split("; ") == [
            "Lan đặt chiếc khóa đồng lên bàn (có mặt: Lan)",
            "Ngọn đèn trước hiên tắt phụt (có mặt: Lan)",
            "Tiếng trống canh vang lên (có mặt: Lan)",
        ]
    finally:
        conn.close()


def test_68b_build_brief_prompt_raises_when_no_approved_plan(tmp_path: Path) -> None:
    """6.8b (5): build_brief_prompt khi chương chưa có dàn ý -> ValueError('Chương chưa có dàn ý đã duyệt.')."""
    conn, book_id, _ = _setup_brief_db(tmp_path, "68b_no_plan.db")
    try:
        ch = create_chapter(conn, book_id, "Chương chưa duyệt")
        preset = get_effective_preset(conn, book_id)
        with pytest.raises(ValueError, match=r"^Chương chưa có dàn ý đã duyệt\.$"):
            build_brief_prompt(conn, int(ch["id"]), preset)
    finally:
        conn.close()


def test_gd6_nv09b_brief_card_chars_default_90000_and_preset_override(tmp_path: Path) -> None:
    """GD6-NV09b (c): ~89.000 không cắt với mặc định 90.000; ~95.000 cắt bước 1; đặt brief_card_chars=1000 cắt dù khối ngắn."""
    # Ca 1: ~89.000 không cắt; thêm 1 support thành ~95.000 -> cắt bước 1
    conn1 = open_database(tmp_path / "nv09b_90k.db")
    try:
        b1 = int(create_book(conn1, "Sách 90k")["id"])
        c_main = int(
            create_character(
                conn1,
                b1,
                {
                    "name": "Chính Lớn",
                    "tier": "main",
                    "core_json": {
                        "identity": "Vai chính",
                        "backstory": "m" * 78500,
                        "inner_nature": "Nội tâm giữ nguyên",
                    },
                },
            )["id"]
        )
        sup_a = int(
            create_character(
                conn1,
                b1,
                {
                    "name": "Phụ A",
                    "tier": "support",
                    "core_json": {
                        "identity": "Giới thiệu Phụ A",
                        "backstory": "a" * 5000,
                        "knowledge_voice": "Vốn sống Phụ A",
                    },
                },
            )["id"]
        )
        sup_b = int(
            create_character(
                conn1,
                b1,
                {
                    "name": "Phụ B",
                    "tier": "support",
                    "core_json": {
                        "identity": "Giới thiệu Phụ B",
                        "backstory": "b" * 5000,
                        "knowledge_voice": "Vốn sống Phụ B",
                    },
                },
            )["id"]
        )
        ch1 = int(create_chapter(conn1, b1, "Chương 1")["id"])
        outline_89 = _make_outline(
            [_make_scene(1, pov=f"C-{c_main}", present=[f"C-{c_main}", f"C-{sup_a}", f"C-{sup_b}"])]
        )
        _seed_brief_outline_with_plan(conn1, ch1, outline_89)
        prompt_89 = build_brief_prompt(conn1, ch1, get_effective_preset(conn1, b1))
        block4_89 = prompt_89.split("## Hồ sơ nhân vật có mặt\n", 1)[1].split("\n\n## Ứng viên ký ức", 1)[0]
        assert 88000 <= len(block4_89) <= 90000
        assert "a" * 100 in prompt_89
        assert "b" * 100 in prompt_89

        # Thêm Phụ C ở Chương 2 để khối thẻ vượt 90.000 (~95.000) -> cắt bước 1 (mất backstory của support, giữ main)
        sup_c = int(
            create_character(
                conn1,
                b1,
                {
                    "name": "Phụ C",
                    "tier": "support",
                    "core_json": {
                        "identity": "Giới thiệu Phụ C",
                        "backstory": "c" * 6000,
                        "knowledge_voice": "Vốn sống Phụ C",
                    },
                },
            )["id"]
        )
        ch_95 = int(create_chapter(conn1, b1, "Chương 2")["id"])
        outline_95 = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{c_main}",
                    present=[f"C-{c_main}", f"C-{sup_a}", f"C-{sup_b}", f"C-{sup_c}"],
                )
            ]
        )
        _seed_brief_outline_with_plan(conn1, ch_95, outline_95)
        prompt_95 = build_brief_prompt(conn1, ch_95, get_effective_preset(conn1, b1))
        block4_95_before_trim_check = len(block4_89) + 6000
        assert block4_95_before_trim_check > 90000
        assert "a" * 100 not in prompt_95
        assert "b" * 100 not in prompt_95
        assert "c" * 100 not in prompt_95
        assert "Thông tin cơ bản: Giới thiệu Phụ A" in prompt_95
        assert "Vốn sống và cách thể hiện: Vốn sống Phụ A" in prompt_95
        assert "Tính nết và điều theo đuổi: Nội tâm giữ nguyên" in prompt_95
        assert "m" * 100 in prompt_95
    finally:
        conn1.close()

    # Ca 2: đặt preset brief_card_chars = 1000 -> cắt dù khối ngắn (~1500 ký tự)
    conn2 = open_database(tmp_path / "nv09b_1k.db")
    try:
        b2 = int(create_book(conn2, "Sách 1k")["id"])
        update_preset(conn2, b2, {"brief_card_chars": 1000})
        c_main2 = int(
            create_character(
                conn2,
                b2,
                {
                    "name": "Chính Ngắn",
                    "tier": "main",
                    "core_json": {
                        "identity": "Vai chính",
                        "inner_nature": "Nội tâm bị cắt " + ("n" * 1000),
                        "backstory": "q" * 1200,
                    },
                },
            )["id"]
        )
        c_sup2 = int(
            create_character(
                conn2,
                b2,
                {
                    "name": "Phụ Ngắn",
                    "tier": "support",
                    "core_json": {
                        "identity": "Giới thiệu phụ",
                        "backstory": "p" * 600,
                    },
                },
            )["id"]
        )
        ch2 = int(create_chapter(conn2, b2, "Chương 1")["id"])
        outline_short = _make_outline(
            [_make_scene(1, pov=f"C-{c_main2}", present=[f"C-{c_main2}", f"C-{c_sup2}"])]
        )
        _seed_brief_outline_with_plan(conn2, ch2, outline_short)
        prompt_short = build_brief_prompt(conn2, ch2, get_effective_preset(conn2, b2))
        assert "p" * 100 not in prompt_short
        assert "q" * 100 not in prompt_short
        assert "Tính nết và điều theo đuổi: Nội tâm bị cắt" in prompt_short
        assert "Thông tin cơ bản: Giới thiệu phụ" in prompt_short
    finally:
        conn2.close()
