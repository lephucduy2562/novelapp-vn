"""Kiểm thử GD6-NV07: gom ứng viên ký ức (đường a–g, k), FTS5, xếp hạng và trần candidate_caps."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import time
from typing import Any
import unicodedata

import pytest

from app.context_pack import gather_candidates
from app.preset import DEFAULT_PRESET, get_effective_preset, update_preset
from app.storage import (
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    close_character_goal,
    close_relation,
    close_state_row,
    create_address_term,
    create_character,
    create_character_goal,
    create_character_pair,
    create_event_link,
    create_relation,
    create_state_row,
    create_story_event,
    rebuild_memory_fts,
)


def _setup_book(tmp_path: Path, db_name: str = "cand.db") -> dict[str, Any]:
    conn = open_database(tmp_path / db_name)
    book = create_book(conn, "Sách ứng viên")
    book_id = int(book["id"])
    lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
    minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})
    hoa = create_character(conn, book_id, {"name": "Hoa", "tier": "support"})
    tu = create_character(conn, book_id, {"name": "Ông Tư", "tier": "extra"})
    return {
        "conn": conn,
        "book_id": book_id,
        "lan": lan,
        "minh": minh,
        "hoa": hoa,
        "tu": tu,
    }


def _make_outline(
    scenes: list[dict[str, Any]],
    *,
    gap_days: int = 0,
    recall_queries: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "chapter_goal": "Mục tiêu chương.",
        "time_plan": {"gap_days": gap_days, "certainty": "exact", "note": ""},
        "scenes": scenes,
        "ends_on": {"kind": "lắng", "text": "Kết."},
        "recall_queries": recall_queries or [],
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
    location: str = "Bến đò",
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
        "purpose": "Mục đích cảnh.",
        "beats": [],
    }


def _insert_scene_and_event(
    conn: sqlite3.Connection,
    *,
    book_id: int,
    chapter_id: int,
    chapter_version_id: int,
    scene_index: int = 1,
    location: str = "",
    story_day: int | None = 1,
    day_certainty: str = "exact",
    time_of_day: str | None = "morning",
    content: str,
    character_ids: list[int],
    importance: int = 2,
    pinned: int = 0,
) -> int:
    existing_scene = conn.execute(
        "SELECT id FROM scene WHERE chapter_id = ? AND chapter_version_id = ? AND scene_index = ?",
        (chapter_id, chapter_version_id, scene_index),
    ).fetchone()
    if existing_scene is None:
        conn.execute(
            "INSERT INTO scene ("
            "chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
            "is_flashback, time_of_day, location, pov_character_id, present_json, "
            "summary, hanging, created_at"
            ") VALUES (?, ?, ?, ?, ?, 0, ?, ?, NULL, '[]', '', '', '2026-11-17T00:00:00Z')",
            (chapter_id, chapter_version_id, scene_index, story_day, day_certainty, time_of_day, location),
        )
    cur = conn.execute(
        "INSERT INTO story_event ("
        "book_id, chapter_id, story_day, day_certainty, time_of_day, "
        "content, character_ids, importance, deleted, "
        "scene_index, kind, quote, chapter_version_id, importance_source, pinned"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 'action', 'trích', ?, 'derived', ?)",
        (
            book_id,
            chapter_id,
            story_day,
            day_certainty,
            time_of_day,
            content,
            json.dumps(character_ids),
            importance,
            scene_index,
            chapter_version_id,
            pinned,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def test_p7_a_narrative_axis_excludes_future_and_keeps_null(tmp_path: Path) -> None:
    """(a) Dữ liệu chương >= N (khi viết lại ch3 dù đã có ch5) bị loại; ch2 và hàng NULL vẫn vào."""
    env = _setup_book(tmp_path, "p7_a.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        ch4_del = create_chapter(conn, book_id, "Chương 4 bị xóa", number=4)
        ch5 = create_chapter(conn, book_id, "Chương 5", number=5)

        update_chapter_story_days(conn, ch1["id"], 1, 2)
        update_chapter_story_days(conn, ch2["id"], 3, 4)

        v2 = save_chapter_content(conn, ch2["id"], "Nội dung chương 2")
        v2_old = save_chapter_content(conn, ch2["id"], "Nội dung chương 2 cũ")
        v3 = save_chapter_content(conn, ch3["id"], "Nội dung chương 3")
        v4 = save_chapter_content(conn, ch4_del["id"], "Nội dung chương 4")
        v5 = save_chapter_content(conn, ch5["id"], "Nội dung chương 5")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v2["id"], ch2["id"]),
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v3["id"], ch3["id"]),
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v4["id"], ch4_del["id"]),
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v5["id"], ch5["id"]),
        )
        conn.execute(
            "UPDATE chapter SET deleted = 1 WHERE id = ?",
            (ch4_del["id"],),
        )
        conn.commit()

        ev_ch2 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch2["id"],
            chapter_version_id=v2["id"],
            story_day=4,
            content="Lan gặp Minh ở ch2",
            character_ids=[lan_id, minh_id],
        )
        ev_ch2_old_ver = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch2["id"],
            chapter_version_id=v2_old["id"],
            story_day=4,
            content="Sự kiện phiên bản cũ ch2",
            character_ids=[lan_id, minh_id],
        )
        ev_ch3 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch3["id"],
            chapter_version_id=v3["id"],
            story_day=5,
            content="Sự kiện chính ch3 đang viết lại",
            character_ids=[lan_id, minh_id],
        )
        ev_ch4_del = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch4_del["id"],
            chapter_version_id=v4["id"],
            story_day=5,
            content="Sự kiện chương đã xóa",
            character_ids=[lan_id, minh_id],
        )
        ev_ch5 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch5["id"],
            chapter_version_id=v5["id"],
            story_day=5,
            content="Sự kiện tương lai ch5",
            character_ids=[lan_id, minh_id],
        )
        ev_null_chap = create_story_event(
            conn,
            book_id,
            {
                "story_day": 1,
                "content": "Sự kiện tác giả đặt trước chương 1",
                "character_ids": [lan_id, minh_id],
            },
        )["id"]

        sr_ch2 = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "mood",
                "value": "Lo lắng ở ch2",
                "from_chapter_number": 2,
            },
        )["id"]
        sr_null = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "habit",
                "value": "Thói quen có sẵn",
                "from_chapter_number": None,
            },
        )["id"]
        sr_ch5 = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "body",
                "value": "Bị thương ở ch5",
                "from_chapter_number": 5,
            },
        )["id"]

        create_character_pair(
            conn,
            book_id,
            {"first_character_id": lan_id, "second_character_id": minh_id},
        )
        rel_ch2 = create_relation(
            conn,
            book_id,
            {
                "from_character_id": lan_id,
                "to_character_id": minh_id,
                "note": "Quen từ ch2",
                "from_chapter_number": 2,
            },
        )["id"]
        rel_null = create_relation(
            conn,
            book_id,
            {
                "from_character_id": minh_id,
                "to_character_id": lan_id,
                "note": "Quen từ trước",
                "from_chapter_number": None,
            },
        )["id"]
        rel_ch5 = create_relation(
            conn,
            book_id,
            {
                "from_character_id": lan_id,
                "to_character_id": minh_id,
                "note": "Cãi nhau ở ch5",
                "from_chapter_number": 5,
            },
        )["id"]

        g_ch2 = create_character_goal(
            conn, lan_id, {"content": "Mục tiêu ch2", "opened_chapter_number": 2}
        )["id"]
        g_null = create_character_goal(
            conn, lan_id, {"content": "Mục tiêu tay không số chương"}
        )["id"]
        g_ch5 = create_character_goal(
            conn, lan_id, {"content": "Mục tiêu ch5", "opened_chapter_number": 5}
        )["id"]

        outline = _make_outline(
            [
                _make_scene(
                    1,
                    day_offset=1,
                    pov=f"C-{lan_id}",
                    present=[f"C-{lan_id}", f"C-{minh_id}"],
                )
            ],
            gap_days=1,
            recall_queries=["tương lai", "phiên bản cũ", "Quen"],
        )
        res = gather_candidates(conn, ch3["id"], outline, get_effective_preset(conn, book_id))
        text = res["text"]

        assert f"E-{ev_ch2}" in res["used_ids"]
        assert f"E-{ev_null_chap}" in res["used_ids"]
        assert f"E-{ev_ch2_old_ver}" not in res["used_ids"]
        assert f"E-{ev_ch3}" not in res["used_ids"]
        assert f"E-{ev_ch4_del}" not in res["used_ids"]
        assert f"E-{ev_ch5}" not in res["used_ids"]

        assert f"S-{sr_ch2}" in res["used_ids"]
        assert f"S-{sr_null}" in res["used_ids"]
        assert f"S-{sr_ch5}" not in res["used_ids"]

        assert "Quen từ ch2" in text
        assert "Quen từ trước" in text
        assert "Cãi nhau ở ch5" not in text

        assert f"G-{g_ch2}" in res["used_ids"]
        assert f"G-{g_null}" in res["used_ids"]
        assert f"G-{g_ch5}" not in res["used_ids"]
        assert rel_ch2 != rel_null != rel_ch5
    finally:
        conn.close()


def test_p7_b_flashback_sees_old_closed_state_and_filters_future_events(tmp_path: Path) -> None:
    """(b) Cảnh hồi tưởng ngày 10 thấy trạng thái cũ (5-20) và bỏ sự kiện ngày 25; cảnh thường ngày 30 ngược lại."""
    env = _setup_book(tmp_path, "p7_b.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]

        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        update_chapter_story_days(conn, ch3["id"], 20, 28)
        v3 = save_chapter_content(conn, ch3["id"], "Chương 3")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v3["id"], ch3["id"]),
        )
        conn.commit()
        ch4 = create_chapter(conn, book_id, "Chương 4", number=4)

        sr_old = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "location",
                "value": "Làng cũ",
                "valid_from_day": 5,
                "from_chapter_number": 1,
            },
        )
        close_state_row(conn, sr_old["id"], to_chapter_number=3, valid_to_day=20)
        sr_new = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "location",
                "value": "Phố mới",
                "valid_from_day": 20,
                "from_chapter_number": 3,
            },
        )

        ev_day25 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch3["id"],
            chapter_version_id=v3["id"],
            story_day=25,
            content="Việc ngày 25 ở ch3",
            character_ids=[lan_id, minh_id],
        )

        preset = get_effective_preset(conn, book_id)

        # Chỉ có cảnh hồi tưởng ngày 10 -> thấy sr_old, không thấy sr_new, không thấy ev_day25
        outline_fb = _make_outline(
            [
                _make_scene(
                    1,
                    flashback_day=10,
                    pov=f"C-{lan_id}",
                    present=[f"C-{lan_id}", f"C-{minh_id}"],
                )
            ]
        )
        res_fb = gather_candidates(conn, ch4["id"], outline_fb, preset)
        assert f"S-{sr_old['id']}" in res_fb["used_ids"]
        assert f"S-{sr_new['id']}" not in res_fb["used_ids"]
        assert f"E-{ev_day25}" not in res_fb["used_ids"]
        assert "Mốc tính ngày" not in res_fb["text"]

        # Chỉ có cảnh thường ngày 30 -> thấy sr_new và ev_day25, không thấy sr_old
        outline_norm = _make_outline(
            [
                _make_scene(
                    1,
                    day_offset=0,
                    pov=f"C-{lan_id}",
                    present=[f"C-{lan_id}", f"C-{minh_id}"],
                )
            ],
            gap_days=2,  # 28 + 2 = 30
        )
        res_norm = gather_candidates(conn, ch4["id"], outline_norm, preset)
        assert f"S-{sr_new['id']}" in res_norm["used_ids"]
        assert f"S-{sr_old['id']}" not in res_norm["used_ids"]
        assert f"E-{ev_day25}" in res_norm["used_ids"]
        assert "Mốc tính ngày: ngày 30 (cảnh đầu chương này)" in res_norm["text"]
    finally:
        conn.close()


def test_p7_c_each_path_positive_and_negative_cases(tmp_path: Path) -> None:
    """(c) Mỗi đường a, b, c, d, e, f, g, k đều có ca vào và ca không vào."""
    env = _setup_book(tmp_path, "p7_c.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]
        hoa_id = env["hoa"]["id"]
        tu_id = env["tu"]["id"]

        # Tạo 3 chương trước để kiểm đường c với recent_chapters=1
        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        update_chapter_story_days(conn, ch1["id"], 1, 2)
        update_chapter_story_days(conn, ch2["id"], 10, 10)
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

        # Đường a: Lan có mặt -> vào; Hoa vắng mặt -> không vào
        sr_lan = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "mood",
                "value": "Lan bình tĩnh",
                "from_chapter_number": 1,
            },
        )["id"]
        sr_hoa_absent = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": hoa_id,
                "attr_key": "mood",
                "value": "Hoa vắng mặt",
                "from_chapter_number": 1,
            },
        )["id"]

        # Đường b: Lan <-> Minh (có thẻ đôi và cùng cảnh 1) -> vào; Lan -> Tu (không có thẻ đôi & khác cảnh) -> không vào b; xưng hô không in ở b
        create_character_pair(
            conn,
            book_id,
            {"first_character_id": lan_id, "second_character_id": minh_id},
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": lan_id,
                "to_character_id": minh_id,
                "note": "Tin cậy",
                "from_chapter_number": 1,
            },
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": minh_id,
                "to_character_id": lan_id,
                "note": "Dè chừng",
                "from_chapter_number": 1,
            },
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": lan_id,
                "to_character_id": tu_id,
                "note": "Không cùng cảnh nào",
                "from_chapter_number": 1,
            },
        )
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": lan_id,
                "listener_character_id": minh_id,
                "self_term": "em",
                "listener_term": "anh",
            },
        )

        # Đường c (recent_chapters=1): ev_ch2 vào c, ev_ch1 không vào c
        ev_ch2 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch2["id"],
            chapter_version_id=v2["id"],
            location="Chợ huyện",
            story_day=10,
            content="Minh gặp ông Tư ở chợ",
            character_ids=[minh_id, tu_id],
        )
        # Đường d: ev_d_pos (ch1, 2 người cùng cảnh 1 là Lan & Minh) vào d; ev_d_neg (1 người có mặt là Lan & Hoa vắng) không vào d
        ev_d_pos = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="Sân đình",
            story_day=2,
            content="Lan và Minh bàn bạc",
            character_ids=[lan_id, minh_id],
        )
        ev_d_neg = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="Sân đình",
            story_day=2,
            content="Lan gặp Hoa vắng mặt",
            character_ids=[lan_id, hoa_id],
        )

        # Đường e: mục tiêu mở của Lan gắn ev_e_pos -> vào e; mục tiêu của Hoa (vắng) gắn ev_e_absent -> không vào e; mục tiêu đã đóng của Lan gắn ev_e_closed -> không vào e
        g_lan = create_character_goal(
            conn, lan_id, {"content": "Tìm chìa khóa", "opened_chapter_number": 1}
        )["id"]
        g_hoa = create_character_goal(
            conn, hoa_id, {"content": "Mục tiêu người vắng", "opened_chapter_number": 1}
        )["id"]
        g_lan_closed = create_character_goal(
            conn, lan_id, {"content": "Mục tiêu đã xong", "opened_chapter_number": 1}
        )["id"]
        close_character_goal(conn, g_lan_closed, "achieved", closed_chapter_number=2)

        ev_e_pos = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="Rừng trúc",
            story_day=2,
            content="Lan tìm thấy dấu vết chìa khóa",
            character_ids=[lan_id],
        )
        ev_e_absent_goal = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="Rừng trúc",
            story_day=2,
            content="Hoa giấu hộp gỗ",
            character_ids=[hoa_id],
        )
        ev_e_closed_goal = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="Rừng trúc",
            story_day=2,
            content="Mục tiêu cũ đã hoàn tất",
            character_ids=[lan_id],
        )
        create_event_link(
            conn, {"story_event_id": ev_e_pos, "target_table": "character_goal", "target_id": g_lan}
        )
        create_event_link(
            conn, {"story_event_id": ev_e_absent_goal, "target_table": "character_goal", "target_id": g_hoa}
        )
        create_event_link(
            conn, {"story_event_id": ev_e_closed_goal, "target_table": "character_goal", "target_id": g_lan_closed}
        )

        # Đường f: cùng nơi "Bến đò" (khác hoa thường, thừa dấu cách) -> vào f; nơi khác -> không vào f
        ev_f_pos = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            scene_index=2,
            location="  bến   ĐÒ ",
            story_day=2,
            content="Chiếc thuyền cập bến đò",
            character_ids=[tu_id],
        )

        # Đường g: recall_queries tìm ra ev_g_pos, không tìm ra sự kiện không khớp
        ev_g_pos = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            scene_index=3,
            location="Ngõ nhỏ",
            story_day=1,
            content="Ngọn đèn bão tắt giữa ngõ",
            character_ids=[hoa_id],
        )

        # Đường k (chương 3 ngày D = 11 -> [9, 11]):
        # ev_k_pos: ngày 9, trong cảnh 1 [Lan, Minh], Lan tham gia và Minh vắng -> vào k (dù knowledge_tracking_enabled=False)
        # ev_k_all_present: ngày 10, cả Lan và Minh đều tham gia (cảnh 1) -> không vào k (và nếu ở cảnh 2 chỉ có Tu thì Tu vắng -> chọn ngày D=11 cảnh 1 có Lan, Minh)
        # ev_k_too_old: ngày 8 (D - 3) -> không vào k
        ev_k_pos = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="Cổng làng",
            story_day=9,
            content="Lan nhận mật thư ở cổng",
            character_ids=[lan_id],
        )
        ev_k_all_present = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="Cổng làng",
            story_day=10,
            content="Lan và Minh cùng tới cổng",
            character_ids=[lan_id, minh_id],
        )
        ev_k_too_old = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="Cổng làng",
            story_day=8,
            content="Lan đi ngang cổng hôm D-3",
            character_ids=[lan_id],
        )

        update_preset(
            conn,
            book_id,
            {
                "knowledge_tracking_enabled": False,
                "candidate_caps": {"recent_chapters": 1},
            },
        )
        preset = get_effective_preset(conn, book_id)

        outline = _make_outline(
            [
                _make_scene(
                    1,
                    day_offset=0,
                    location="Bến đò",
                    pov=f"C-{lan_id}",
                    present=[f"C-{lan_id}", f"C-{minh_id}"],
                ),
                _make_scene(
                    2,
                    day_offset=0,
                    flashback_day=5,  # hồi tưởng ngày 5 có Ông Tư để tránh ảnh hưởng [9,11] của cảnh 1 với Ông Tư
                    location="Miếu cổ",
                    pov=f"C-{tu_id}",
                    present=[f"C-{tu_id}"],
                ),
            ],
            gap_days=1,  # ch2 end=10 + 1 -> D = 11 cho cảnh 1
            recall_queries=["đèn bão"],
        )

        res = gather_candidates(conn, ch3["id"], outline, preset)
        by_path = res["lines_by_path"]

        # a
        assert any(f"[S-{sr_lan}]" in l for l in by_path["a"])
        assert not any(f"[S-{sr_hoa_absent}]" in l for l in by_path["a"])
        # b
        assert any(l == "- Lan → Minh: Tin cậy" for l in by_path["b"])
        assert any(l == "- Minh → Lan: Dè chừng" for l in by_path["b"])
        assert not any("Ông Tư" in l for l in by_path["b"])
        assert "xưng" not in "\n".join(by_path["b"])
        # c
        assert any(f"[E-{ev_ch2}]" in l for l in by_path["c"])
        assert not any(f"[E-{ev_d_pos}]" in l for l in by_path["c"])
        # d
        assert any(f"[E-{ev_d_pos}]" in l for l in by_path["d"])
        assert not any(f"[E-{ev_d_neg}]" in l for l in by_path["d"])
        # e
        assert any(f"[E-{ev_e_pos}]" in l for l in by_path["e"])
        assert not any(f"[E-{ev_e_absent_goal}]" in l for l in by_path["e"])
        assert not any(f"[E-{ev_e_closed_goal}]" in l for l in by_path["e"])
        # f
        assert any(f"[E-{ev_f_pos}]" in l for l in by_path["f"])
        assert not any(f"[E-{ev_g_pos}]" in l for l in by_path["f"])
        # g
        assert any(f"[E-{ev_g_pos}]" in l for l in by_path["g"])
        # k
        assert any(f"[E-{ev_k_pos}]" in l and "— vắng mặt: Minh" in l for l in by_path["k"])
        assert not any(f"[E-{ev_k_all_present}]" in l for l in by_path["k"])
        assert not any(f"[E-{ev_k_too_old}]" in l for l in by_path["k"])
    finally:
        conn.close()


def test_p7_d_per_path_caps_priority_order_and_dedup_before_cap(tmp_path: Path) -> None:
    """(d) Trần từng đường: đường a đúng thứ tự body/location/possession/mood; đường d giữ điểm cao nhất và khử trùng trước khi cắt."""
    env = _setup_book(tmp_path, "p7_d.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        update_chapter_story_days(conn, ch1["id"], 1, 5)
        update_chapter_story_days(conn, ch2["id"], 6, 10)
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

        # Đường a: mood (ch2), location (ch1), body (ch1), role (ch2), habit (ch1, last_used=2)
        s_mood = create_state_row(
            conn, book_id, {"subject_character_id": lan_id, "attr_key": "mood", "value": "Vui", "from_chapter_number": 2}
        )["id"]
        s_loc = create_state_row(
            conn, book_id, {"subject_character_id": lan_id, "attr_key": "location", "value": "Nhà", "from_chapter_number": 1}
        )["id"]
        s_body = create_state_row(
            conn, book_id, {"subject_character_id": lan_id, "attr_key": "body", "value": "Khỏe", "from_chapter_number": 1}
        )["id"]
        s_role = create_state_row(
            conn, book_id, {"subject_character_id": lan_id, "attr_key": "role", "value": "Thủ quỹ", "from_chapter_number": 2}
        )["id"]
        s_habit = create_state_row(
            conn, book_id, {"subject_character_id": lan_id, "attr_key": "habit", "value": "Dậy sớm", "from_chapter_number": 1, "last_used_chapter_number": 2}
        )["id"]

        # Đường d: ev_in_c ở ch2 (thuộc c), ev_d_high (pinned=1, imp=3), ev_d_low (pinned=0, imp=1)
        ev_in_c = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch2["id"],
            chapter_version_id=v2["id"],
            story_day=10,
            content="Sự kiện đã ở c",
            character_ids=[lan_id, minh_id],
            importance=3,
            pinned=1,
        )
        ev_d_low = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=2,
            content="Chuyện cũ điểm thấp",
            character_ids=[lan_id, minh_id],
            importance=1,
            pinned=0,
        )
        ev_d_high = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=4,
            content="Chuyện cũ điểm cao",
            character_ids=[lan_id, minh_id],
            importance=3,
            pinned=1,
        )

        update_preset(
            conn,
            book_id,
            {
                "candidate_caps": {
                    "state_rows_per_person": 3,
                    "recent_chapters": 1,
                    "shared_past": 1,
                }
            },
        )
        outline = _make_outline(
            [_make_scene(1, pov=f"C-{lan_id}", present=[f"C-{lan_id}", f"C-{minh_id}"])],
            gap_days=1,
        )
        res = gather_candidates(conn, ch3["id"], outline, get_effective_preset(conn, book_id))
        lines_a = res["lines_by_path"]["a"]
        assert len(lines_a) == 3
        assert lines_a[0].startswith(f"- [S-{s_body}]")
        assert lines_a[1].startswith(f"- [S-{s_loc}]")
        assert lines_a[2].startswith(f"- [S-{s_mood}]")
        assert s_role != s_habit

        # Đường c chứa ev_in_c; đường d khử trùng trước khi áp trần shared_past=1 nên vẫn giữ ev_d_high
        assert [l.split("]")[0] for l in res["lines_by_path"]["c"]] == [f"- [E-{ev_in_c}"]
        assert [l.split("]")[0] for l in res["lines_by_path"]["d"]] == [f"- [E-{ev_d_high}"]
        assert not any(f"[E-{ev_d_low}]" in l for l in res["lines_by_path"]["d"])
    finally:
        conn.close()


def test_p7_e_total_chars_trimming_order_and_over_budget(tmp_path: Path) -> None:
    """(e) Vượt total_chars: cắt f trước, rồi g (bỏ luôn Câu hỏi khi hết mục), rồi d; còn vượt giữ a,b,c,e,k và over_budget=True."""
    env = _setup_book(tmp_path, "p7_e.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]
        tu_id = env["tu"]["id"]

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        update_chapter_story_days(conn, ch1["id"], 1, 5)
        update_chapter_story_days(conn, ch2["id"], 6, 8)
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

        create_state_row(
            conn,
            book_id,
            {"subject_character_id": lan_id, "attr_key": "body", "value": "Khỏe mạnh", "from_chapter_number": 1},
        )
        create_character_pair(
            conn,
            book_id,
            {"first_character_id": lan_id, "second_character_id": minh_id},
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": lan_id,
                "to_character_id": minh_id,
                "note": "Tin cậy",
                "from_chapter_number": 1,
            },
        )
        g_lan = create_character_goal(
            conn, lan_id, {"content": "Giữ bí mật", "opened_chapter_number": 1}
        )["id"]

        ev_c = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch2["id"],
            chapter_version_id=v2["id"],
            location="Chợ",
            story_day=8,
            content="Sự kiện vừa xảy ra ở ch2",
            character_ids=[lan_id],
        )
        ev_e = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="Chợ",
            story_day=2,
            content="Sự kiện gắn mục tiêu",
            character_ids=[tu_id],
        )
        create_event_link(
            conn, {"story_event_id": ev_e, "target_table": "character_goal", "target_id": g_lan}
        )
        ev_d = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="Chợ",
            story_day=3,
            content="Chuyện chung quá khứ rất dài để thử cắt tổng ký tự " + ("x" * 60),
            character_ids=[lan_id, minh_id],
        )
        ev_f = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            scene_index=2,
            location="Bến đò",
            story_day=4,
            content="Chuyện ở cùng nơi Bến đò rất dài " + ("y" * 60),
            character_ids=[tu_id],
        )
        ev_g = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="Chợ",
            story_day=5,
            content="Từ khóa đặc biệt chiếc trâm ngọc " + ("z" * 60),
            character_ids=[tu_id],
        )

        outline = _make_outline(
            [
                _make_scene(
                    1,
                    location="Bến đò",
                    pov=f"C-{lan_id}",
                    present=[f"C-{lan_id}", f"C-{minh_id}"],
                )
            ],
            gap_days=1,
            recall_queries=["trâm ngọc"],
        )

        base_preset = get_effective_preset(conn, book_id)
        base_preset["candidate_caps"]["recent_chapters"] = 1
        full = gather_candidates(conn, ch3["id"], outline, base_preset)
        assert full["over_budget"] is False
        assert len(full["lines_by_path"]["f"]) == 1
        assert len(full["lines_by_path"]["g"]) == 1
        assert len(full["lines_by_path"]["d"]) == 1

        # 1) Cắt vừa đủ để bỏ f nhưng giữ g và d
        len_without_f = len(full["text"]) - len("\n### Từng xảy ra ở nơi này\n" + full["lines_by_path"]["f"][0])
        p_cut_f = json.loads(json.dumps(base_preset))
        p_cut_f["candidate_caps"]["total_chars"] = len_without_f
        res_cut_f = gather_candidates(conn, ch3["id"], outline, p_cut_f)
        assert res_cut_f["over_budget"] is False
        assert res_cut_f["lines_by_path"]["f"] == []
        assert len(res_cut_f["lines_by_path"]["g"]) == 1
        assert len(res_cut_f["lines_by_path"]["d"]) == 1

        # 2) Cắt tiếp g -> mất luôn dòng Câu hỏi và tiêu đề đường g, vẫn còn d
        p_cut_fg = json.loads(json.dumps(base_preset))
        p_cut_fg["candidate_caps"]["total_chars"] = len_without_f - 20
        res_cut_fg = gather_candidates(conn, ch3["id"], outline, p_cut_fg)
        assert res_cut_fg["over_budget"] is False
        assert res_cut_fg["lines_by_path"]["f"] == []
        assert res_cut_fg["lines_by_path"]["g"] == []
        assert "Câu hỏi:" not in res_cut_fg["text"]
        assert "### Tìm theo điều dàn ý muốn nhớ" not in res_cut_fg["text"]
        assert len(res_cut_fg["lines_by_path"]["d"]) == 1

        # 3) Cắt thật nhỏ -> bỏ hết f, g, d; giữ nguyên a, b, c, e, k; over_budget = True
        p_tiny = json.loads(json.dumps(base_preset))
        p_tiny["candidate_caps"]["total_chars"] = 50
        res_tiny = gather_candidates(conn, ch3["id"], outline, p_tiny)
        assert res_tiny["over_budget"] is True
        assert res_tiny["lines_by_path"]["f"] == []
        assert res_tiny["lines_by_path"]["g"] == []
        assert res_tiny["lines_by_path"]["d"] == []
        assert len(res_tiny["lines_by_path"]["a"]) == 2
        assert len(res_tiny["lines_by_path"]["b"]) == 3
        assert "- Lan → Minh: Tin cậy" in res_tiny["lines_by_path"]["b"]
        assert len(res_tiny["lines_by_path"]["c"]) == 1
        assert len(res_tiny["lines_by_path"]["e"]) == 1
        assert len(res_tiny["lines_by_path"]["k"]) == 1  # ev_c ở ngày 8 thuộc [7, 9] chỉ có Lan tham gia, Minh vắng
        assert f"E-{ev_c}" in res_tiny["used_ids"]
        assert f"E-{ev_e}" in res_tiny["used_ids"]
        assert f"E-{ev_d}" not in res_tiny["used_ids"]
        assert f"E-{ev_f}" not in res_tiny["used_ids"]
        assert f"E-{ev_g}" not in res_tiny["used_ids"]
    finally:
        conn.close()


def test_p7_f_fts5_diacritics_or_and_filtering(tmp_path: Path) -> None:
    """(f) FTS có dấu giữ nguyên dấu; nối OR; lọc kết quả chương sau; lấy đủ per_recall_query sau lọc."""
    env = _setup_book(tmp_path, "p7_f.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        ch4 = create_chapter(conn, book_id, "Chương 4", number=4)
        v1 = save_chapter_content(conn, ch1["id"], "ch1")
        save_chapter_content(conn, ch2["id"], "ch2")
        v4 = save_chapter_content(conn, ch4["id"], "ch4")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v4["id"], ch4["id"]),
        )
        conn.commit()

        # Tạo nhiều sự kiện tương lai khớp "cổ chân" để kiểm chứng truy vấn FTS không cắt sớm bằng LIMIT
        for idx in range(5):
            _insert_scene_and_event(
                conn,
                book_id=book_id,
                chapter_id=ch4["id"],
                chapter_version_id=v4["id"],
                story_day=15,
                content=f"Lan đau cổ chân lần {idx}",
                character_ids=[lan_id],
            )
        ev_past = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=2,
            content="Lan trẹo cổ chân bên bậc đá",
            character_ids=[lan_id],
        )
        ev_future = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch4["id"],
            chapter_version_id=v4["id"],
            story_day=15,
            content="Lan lại đau cổ chân ở chương 4",
            character_ids=[lan_id],
        )
        sr_past = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "body",
                "value": "Đau bả vai trái",
                "from_chapter_number": 1,
                "valid_from_day": 2,
            },
        )["id"]

        # Cho Minh vào cảnh thay vì Lan để sr_past không bị đường a lấy trước, và recent_chapters=1 để ch1 không nằm ở đường c
        minh_id = env["minh"]["id"]
        update_preset(
            conn,
            book_id,
            {"candidate_caps": {"recent_chapters": 1, "per_recall_query": 2}},
        )
        preset = get_effective_preset(conn, book_id)

        res_accent = gather_candidates(
            conn,
            ch3["id"],
            _make_outline(
                [_make_scene(1, pov=f"C-{minh_id}", present=[f"C-{minh_id}"])],
                recall_queries=["cổ chân", "bả vai đồng hồ", "???"],
            ),
            preset,
        )
        lines_g = res_accent["lines_by_path"]["g"]
        assert any(f"[E-{ev_past}]" in l for l in lines_g)
        assert not any(f"[E-{ev_future}]" in l for l in lines_g)
        assert any(
            l == f"- [S-{sr_past}] Lan: Sức khỏe, thương tích: Đau bả vai trái (từ ngày 2)"
            for l in lines_g
        )
        assert "Câu hỏi: ???" not in res_accent["text"]

        # Không dấu "co chan" không khớp "cổ chân"
        res_no_accent = gather_candidates(
            conn,
            ch3["id"],
            _make_outline(
                [_make_scene(1, pov=f"C-{minh_id}", present=[f"C-{minh_id}"])],
                recall_queries=["co chan"],
            ),
            preset,
        )
        assert res_no_accent["lines_by_path"]["g"] == []
        assert ch2["id"] > 0
    finally:
        conn.close()


def test_p7_g_formatting_dedup_and_used_ids(tmp_path: Path) -> None:
    """(g) Đúng từng chữ khuôn sự kiện, không rõ ngày, bỏ đường trống, khử trùng c/e/d/f/g và used_ids."""
    env = _setup_book(tmp_path, "p7_g.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        update_chapter_story_days(conn, ch1["id"], 1, 5)
        v1 = save_chapter_content(conn, ch1["id"], "ch1")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.commit()

        # Sự kiện ngày 2 (mốc 5 -> ba hôm trước), buổi tối, tại bếp nhà Lan, nội dung có chữ E-999 để kiểm tra used_ids không bắt nhầm
        ev_full = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            location="bếp nhà Lan",
            story_day=2,
            time_of_day="evening",
            content="Lan thấy Minh đốt thư (nhắc E-999)",
            character_ids=[lan_id, minh_id],
        )
        ev_unknown_ch1 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            scene_index=2,
            location="",
            story_day=None,
            day_certainty="unknown",
            time_of_day=None,
            content="Ký ức mơ hồ không rõ buổi",
            character_ids=[],
        )
        ev_unknown_null = create_story_event(
            conn,
            book_id,
            {
                "story_day": None,
                "day_certainty": "unknown",
                "content": "Lời nguyền từ thuở trước",
                "character_ids": [lan_id],
            },
        )["id"]

        # Gắn thêm mục tiêu cho ev_full để kiểm tra ưu tiên c -> e -> d -> f -> g (ev_full đã ở c nên không lặp ở e/d/f/g)
        g_lan = create_character_goal(
            conn, lan_id, {"content": "Điều tra bức thư", "opened_chapter_number": 1}
        )["id"]
        create_event_link(
            conn, {"story_event_id": ev_full, "target_table": "character_goal", "target_id": g_lan}
        )
        cur_sr = conn.execute(
            "INSERT INTO state_row ("
            "book_id, subject_character_id, attr_key, value, valid_from_day, "
            "from_chapter_number, pinned, source, created_at"
            ") VALUES (?, ?, 'unknown_custom_attr', 'Đang giữ chìa', NULL, 1, 0, 'manual', '2026-11-17T00:00:00Z')",
            (book_id, lan_id),
        )
        conn.commit()
        sr_lan = int(cur_sr.lastrowid)

        outline = _make_outline(
            [
                _make_scene(
                    1,
                    day_offset=0,
                    location="bếp nhà Lan",
                    pov=f"C-{lan_id}",
                    present=[f"C-{lan_id}", f"C-{minh_id}"],
                )
            ],
            gap_days=0,  # start_day = 5
            recall_queries=["đốt thư", "Lời nguyền"],
        )
        res = gather_candidates(conn, ch2["id"], outline, get_effective_preset(conn, book_id))
        by_path = res["lines_by_path"]

        assert list(by_path.keys()) == ["a", "b", "c", "d", "e", "f", "g", "h", "i", "k", "l"]
        assert by_path["b"] == []
        assert "### Từng cặp: quan hệ" not in res["text"]
        assert "### Gắn với mục tiêu đang theo" not in res["text"]
        assert "### Chuyện cũ có chung người có mặt" not in res["text"]
        assert "### Từng xảy ra ở nơi này" not in res["text"]
        assert "Câu hỏi: đốt thư" not in res["text"]
        assert "Câu hỏi: Lời nguyền" in res["text"]

        expected_full = (
            f"- [E-{ev_full}] ba hôm trước (ngày 2), buổi tối, tại bếp nhà Lan — "
            f"Lan thấy Minh đốt thư (nhắc E-999) — có mặt: Lan, Minh"
        )
        expected_uch1 = f"- [E-{ev_unknown_ch1}] không rõ ngày (chương 1) — Ký ức mơ hồ không rõ buổi"
        expected_unull = f"- [E-{ev_unknown_null}] không rõ ngày — Lời nguyền từ thuở trước — có mặt: Lan"
        assert expected_full in by_path["c"]
        assert expected_uch1 in by_path["c"]
        assert expected_unull in by_path["g"]
        # Mỗi sự kiện chỉ in đúng 1 lần qua c/e/d/f/g
        all_cedfg = by_path["c"] + by_path["e"] + by_path["d"] + by_path["f"] + by_path["g"]
        assert sum(1 for l in all_cedfg if l.startswith(f"- [E-{ev_full}]")) == 1

        # Kiểm khuôn đường a không có valid_from_day và attr_key lạ in nguyên khóa
        assert f"- [S-{sr_lan}] unknown_custom_attr: Đang giữ chìa" in by_path["a"]
        assert f"- [G-{g_lan}] Mục tiêu đang theo: Điều tra bức thư" in by_path["a"]

        # used_ids xếp E -> G -> S rồi số tăng, không nhầm E-999
        assert "E-999" not in res["used_ids"]
        expected_ids = sorted(
            [f"E-{ev_full}", f"E-{ev_unknown_ch1}", f"E-{ev_unknown_null}", f"G-{g_lan}", f"S-{sr_lan}"],
            key=lambda x: (x.split("-")[0], int(x.split("-")[1])),
        )
        assert res["used_ids"] == expected_ids

        # Đường trống hết -> text = ""
        ch_empty = create_chapter(conn, book_id, "Chương trống", number=1)
        book2 = create_book(conn, "Sách trống")
        ch_empty2 = create_chapter(conn, book2["id"], "Chương 1", number=1)
        res_empty = gather_candidates(
            conn,
            ch_empty2["id"],
            _make_outline([_make_scene(1, pov="C-999", present=[])]),
            get_effective_preset(conn, book2["id"]),
        )
        assert res_empty["text"] == ""
        assert res_empty["used_ids"] == []
        assert res_empty["over_budget"] is False
        assert all(v == [] for v in res_empty["lines_by_path"].values())
        assert ch_empty["id"] > 0
    finally:
        conn.close()


def test_p7_h_preset_defaults_partial_caps_and_validation(tmp_path: Path) -> None:
    """(h) DEFAULT_PRESET['candidate_caps'] đúng P1; thiếu khóa con tự điền; từ chối sai kiểu/khóa lạ/ngoài khoảng."""
    assert DEFAULT_PRESET["candidate_caps"] == {
        "total_chars": 230000,
        "state_rows_per_person": 60,
        "recent_chapters": 9,
        "shared_past": 120,
        "per_linked_item": 90,
        "same_place": 60,
        "per_recall_query": 45,
        "recent_absence": 90,
    }
    env = _setup_book(tmp_path, "p7_h.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        lan_id = env["lan"]["id"]
        sr = create_state_row(
            conn, book_id, {"subject_character_id": lan_id, "attr_key": "mood", "value": "Bình tĩnh"}
        )["id"]

        # Truyền preset thiếu khóa con vào gather_candidates -> tự lấy mặc định P1
        partial_preset = {"candidate_caps": {"recent_chapters": 2}}
        res = gather_candidates(
            conn,
            ch1["id"],
            _make_outline([_make_scene(1, pov=f"C-{lan_id}", present=[f"C-{lan_id}"])]),
            partial_preset,
        )
        assert f"S-{sr}" in res["used_ids"]

        # Kiểm lỗi qua update_preset
        for bad in (
            [],
            {"bad_key": 10},
            {"total_chars": True},
            {"shared_past": False},
            {"total_chars": 999},
            {"total_chars": 1000001},
            {"recent_chapters": 0},
            {"recent_absence": 10001},
        ):
            with pytest.raises(ValueError):
                update_preset(conn, book_id, {"candidate_caps": bad})
    finally:
        conn.close()


def test_p7_i_scale_300_chapters_under_2_seconds(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """(i) 300 chương giả (2400 sự kiện, 6 nhân vật, trạng thái, quan hệ, mục tiêu, event_link, scene) chạy < 2 giây và vừa trần."""
    conn = open_database(tmp_path / "p7_300.db")
    try:
        book_id = int(create_book(conn, "Trường thiên 300 chương")["id"])
        char_ids = [
            int(create_character(conn, book_id, {"name": f"Nhân vật {i}", "tier": "main" if i <= 2 else "support"})["id"])
            for i in range(1, 7)
        ]

        now_iso = "2026-11-17T00:00:00Z"
        # Tạo 300 chương + phiên bản
        chap_rows = [
            (book_id, num, f"Chương {num}", num * 2 - 1, num * 2, 0)
            for num in range(1, 301)
        ]
        conn.executemany(
            "INSERT INTO chapter (book_id, number, title, story_day_start, story_day_end, deleted) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            chap_rows,
        )
        ch_ids = [
            int(row[0])
            for row in conn.execute(
                "SELECT id FROM chapter WHERE book_id = ? ORDER BY number ASC",
                (book_id,),
            ).fetchall()
        ]
        ver_rows = [
            (cid, f"Nội dung chương {idx}", f"sha_{idx}", "manual", now_iso)
            for idx, cid in enumerate(ch_ids, start=1)
        ]
        conn.executemany(
            "INSERT INTO chapter_version (chapter_id, content, sha256, source, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ver_rows,
        )
        ver_by_chap = {
            int(row[1]): int(row[0])
            for row in conn.execute(
                "SELECT cv.id, cv.chapter_id FROM chapter_version cv "
                "JOIN chapter c ON c.id = cv.chapter_id WHERE c.book_id = ?",
                (book_id,),
            ).fetchall()
        }
        conn.executemany(
            "UPDATE chapter SET current_chapter_version_id = ?, summarized_chapter_version_id = ? WHERE id = ?",
            [(ver_by_chap[cid], ver_by_chap[cid], cid) for cid in ch_ids],
        )

        # Tạo 2 cảnh mỗi chương và 8 sự kiện mỗi chương
        locations = ["Bến đò", "Quán trà", "Phủ huyện", "Rừng trúc"]
        scene_rows = []
        event_rows = []
        for ch_num, cid in enumerate(ch_ids, start=1):
            vid = ver_by_chap[cid]
            day1 = ch_num * 2 - 1
            day2 = ch_num * 2
            for s_idx in (1, 2):
                s_day = day1 if s_idx == 1 else day2
                loc = locations[(ch_num + s_idx) % len(locations)]
                scene_rows.append(
                    (cid, vid, s_idx, s_day, "exact", 0, "morning", loc, char_ids[0], "[]", "", "", now_iso)
                )
            for e_i in range(8):
                s_idx = 1 if e_i < 4 else 2
                s_day = day1 if s_idx == 1 else day2
                p1 = char_ids[e_i % 6]
                p2 = char_ids[(e_i + 1) % 6]
                keyword = "tín vật cổ" if (ch_num % 15 == 0 and e_i == 0) else (
                    "bức mật thư" if (ch_num % 20 == 0 and e_i == 1) else "hẹn ước cũ"
                )
                event_rows.append(
                    (
                        book_id,
                        cid,
                        s_day,
                        "exact",
                        "evening" if e_i % 2 else "morning",
                        f"Sự kiện thứ {e_i + 1} chương {ch_num} về {keyword}",
                        json.dumps([p1, p2]),
                        (e_i % 3) + 1,
                        0,
                        s_idx,
                        "action",
                        "trích",
                        vid,
                        "derived",
                        1 if e_i == 7 else 0,
                    )
                )
        conn.executemany(
            "INSERT INTO scene ("
            "chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
            "is_flashback, time_of_day, location, pov_character_id, present_json, "
            "summary, hanging, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            scene_rows,
        )
        conn.executemany(
            "INSERT INTO story_event ("
            "book_id, chapter_id, story_day, day_certainty, time_of_day, content, "
            "character_ids, importance, deleted, scene_index, kind, quote, "
            "chapter_version_id, importance_source, pinned"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            event_rows,
        )

        # Trạng thái, quan hệ, mục tiêu, event_link
        attrs = ["body", "location", "possession", "mood", "role", "habit"]
        state_rows = [
            (
                book_id,
                cid_char,
                attrs[k % len(attrs)],
                f"Trạng thái {k} của nhân vật {cid_char}",
                10,
                None,
                1,
                None,
                None,
                0,
                250,
                "ai",
                now_iso,
            )
            for cid_char in char_ids
            for k in range(8)
        ]
        conn.executemany(
            "INSERT INTO state_row ("
            "book_id, subject_character_id, attr_key, value, valid_from_day, valid_to_day, "
            "from_chapter_number, to_chapter_number, from_story_event_id, pinned, "
            "last_used_chapter_number, source, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            state_rows,
        )
        rel_rows = [
            (book_id, c_from, c_to, f"Quan hệ {c_from}->{c_to}", 1, None, 1, None, None, "ai", now_iso)
            for c_from in char_ids
            for c_to in char_ids
            if c_from != c_to
        ]
        conn.executemany(
            "INSERT INTO relation ("
            "book_id, from_character_id, to_character_id, note, "
            "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
            "from_story_event_id, source, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rel_rows,
        )
        goal_rows = [
            (cid_char, f"Mục tiêu nhân vật {cid_char}", "active", 10, None, None, None, "ai", now_iso)
            for cid_char in char_ids[:4]
        ]
        conn.executemany(
            "INSERT INTO character_goal ("
            "character_id, content, status, opened_chapter_number, closed_chapter_number, "
            "plot_thread_id, from_story_event_id, source, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            goal_rows,
        )
        goal_ids = [
            int(r[0])
            for r in conn.execute("SELECT id FROM character_goal ORDER BY id ASC").fetchall()
        ]
        ev_sample_ids = [
            int(r[0])
            for r in conn.execute(
                "SELECT id FROM story_event WHERE book_id = ? AND (id % 25 = 0)",
                (book_id,),
            ).fetchall()
        ]
        link_rows = [
            (ev_id, "character_goal", goal_ids[idx % len(goal_ids)], None)
            for idx, ev_id in enumerate(ev_sample_ids)
        ]
        conn.executemany(
            "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id) "
            "VALUES (?, ?, ?, ?)",
            link_rows,
        )
        conn.commit()
        rebuild_memory_fts(conn, book_id)

        ch301 = create_chapter(conn, book_id, "Chương 301", number=301)
        p_refs = [f"C-{cid}" for cid in char_ids[:4]]
        outline_301 = _make_outline(
            [
                _make_scene(1, day_offset=0, location="Bến đò", pov=p_refs[0], present=p_refs),
                _make_scene(2, day_offset=0, location="Quán trà", pov=p_refs[0], present=p_refs[:3]),
                _make_scene(3, day_offset=1, location="Phủ huyện", pov=p_refs[0], present=p_refs[1:]),
            ],
            gap_days=1,
            recall_queries=["tín vật cổ", "bức mật thư", "hẹn ước cũ"],
        )
        preset = get_effective_preset(conn, book_id)

        t0 = time.perf_counter()
        res = gather_candidates(conn, ch301["id"], outline_301, preset)
        elapsed_s = time.perf_counter() - t0

        assert len(res["text"]) <= preset["candidate_caps"]["total_chars"]
        assert res["over_budget"] is False
        assert elapsed_s < 2.0, f"gather_candidates mất {elapsed_s:.3f}s (>= 2s)"
        with capsys.disabled():
            print(f"\n[300-chapter benchmark] elapsed={elapsed_s:.4f}s, len={len(res['text'])}")
    finally:
        conn.close()


def test_p7_extra_section10_edge_cases(tmp_path: Path) -> None:
    """Các chi tiết bổ sung ở mục 10: đường c không cảnh, c xếp tăng dần, g khử trùng state_row/nhiều câu, k hợp vắng mặt, ngày sau mốc."""
    env = _setup_book(tmp_path, "p7_extra.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]
        hoa_id = env["hoa"]["id"]

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        update_chapter_story_days(conn, ch1["id"], 1, 4)
        update_chapter_story_days(conn, ch2["id"], 5, 8)
        v1 = save_chapter_content(conn, ch1["id"], "ch1")
        save_chapter_content(conn, ch2["id"], "ch2")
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

        ev_c2_s2 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch2["id"],
            chapter_version_id=v2["id"],
            scene_index=2,
            story_day=8,
            content="Cảnh 2 ch2 (nhiều cảnh k: Lan dự)",
            character_ids=[lan_id],
        )
        ev_c1 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            scene_index=1,
            story_day=2,
            content="Cảnh 1 ch1",
            character_ids=[hoa_id],
        )
        ev_c2_s1 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch2["id"],
            chapter_version_id=v2["id"],
            scene_index=1,
            story_day=6,
            content="Cảnh 1 ch2",
            character_ids=[hoa_id],
        )

        tu_id = env["tu"]["id"]
        # state_row đã có ở đường a (Lan) -> không lặp ở đường g; state_row của Ông Tư (vắng) chỉ ở g dưới câu đầu
        sr_lan = create_state_row(
            conn,
            book_id,
            {"subject_character_id": lan_id, "attr_key": "possession", "value": "Chiếc hộp sơn mài", "from_chapter_number": 1},
        )["id"]
        sr_tu = create_state_row(
            conn,
            book_id,
            {"subject_character_id": tu_id, "attr_key": "possession", "value": "Chiếc hộp bạc", "from_chapter_number": 1},
        )["id"]
        sr_tu_2 = create_state_row(
            conn,
            book_id,
            {"subject_character_id": tu_id, "attr_key": "mood", "value": "Trầm tư bên hiên", "from_chapter_number": 1},
        )["id"]

        # Dàn ý không có cảnh -> đường c vẫn chạy (không lọc ngày), các đường khác rỗng
        preset = get_effective_preset(conn, book_id)
        res_no_scenes = gather_candidates(conn, ch3["id"], _make_outline([], recall_queries=["hộp"]), preset)
        assert [l.split("]")[0] for l in res_no_scenes["lines_by_path"]["c"]] == [
            f"- [E-{ev_c1}",
            f"- [E-{ev_c2_s1}",
            f"- [E-{ev_c2_s2}",
        ]
        for k_other in ("a", "b", "d", "e", "f", "g", "k"):
            assert res_no_scenes["lines_by_path"][k_other] == []

        # Dàn ý 2 cảnh: cảnh 1 mốc ngày 9 [Lan, Minh]; cảnh 2 ngày 10 [Lan, Hoa]
        # -> ev_c2_s2 (ngày 8) ở cảnh 1 vắng Minh, ở cảnh 2 vắng Hoa -> k hợp vắng mặt: Minh, Hoa theo thứ tự đường a
        ev_day10 = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            scene_index=2,
            story_day=10,
            content="Sự kiện ngày 10 sau mốc 9",
            character_ids=[tu_id],
        )
        preset["candidate_caps"]["recent_chapters"] = 1
        res_multi = gather_candidates(
            conn,
            ch3["id"],
            _make_outline(
                [
                    _make_scene(1, day_offset=0, pov=f"C-{lan_id}", present=[f"C-{lan_id}", f"C-{minh_id}"]),
                    _make_scene(2, day_offset=1, pov=f"C-{lan_id}", present=[f"C-{lan_id}", f"C-{hoa_id}"]),
                ],
                gap_days=1,  # ch2 end=8 -> start_day=9 -> mốc=9, cảnh 2 D=10
                recall_queries=["sơn mài", "Chiếc hộp", "bạc", "ngày 10 sau mốc", "Trầm tư"],
            ),
            preset,
        )
        # sr_lan đã ở a nên câu "sơn mài" rỗng -> bỏ Câu hỏi: sơn mài; sr_tu vào câu "Chiếc hộp" nên câu "bạc" rỗng -> bỏ
        assert "Câu hỏi: sơn mài" not in res_multi["text"]
        assert "Câu hỏi: Chiếc hộp" in res_multi["text"]
        assert "Câu hỏi: bạc" not in res_multi["text"]
        assert "Câu hỏi: Trầm tư" in res_multi["text"]
        assert sum(1 for l in res_multi["lines_by_path"]["g"] if f"[S-{sr_tu}]" in l) == 1
        assert not any(f"[S-{sr_lan}]" in l for l in res_multi["lines_by_path"]["g"])
        # lines_by_path chỉ chứa dòng mục bắt đầu bằng "- "
        assert all(l.startswith("- [") for l in res_multi["lines_by_path"]["a"])
        assert all(l.startswith("- [") for l in res_multi["lines_by_path"]["g"])
        # ngày 10 sau mốc 9 -> bỏ nhãn tương đối, giữ "ngày 10"
        assert any(f"- [E-{ev_day10}] ngày 10," in l for l in res_multi["lines_by_path"]["g"])
        # k hợp vắng mặt theo thứ tự đường a (Minh trước Hoa); ev_c2_s2 đã có ở c nên k dùng dạng ngắn
        k_lines = [l for l in res_multi["lines_by_path"]["k"] if f"[E-{ev_c2_s2}]" in l]
        assert len(k_lines) == 1
        assert k_lines[0] == f"- [E-{ev_c2_s2}] vắng mặt: Minh, Hoa"

        # Cắt đường g từ dưới lên: câu "Trầm tư" cuối cùng bị bỏ trước rồi mới tới "ngày 10 sau mốc"
        p_cut_last_g = json.loads(json.dumps(preset))
        p_cut_last_g["candidate_caps"]["total_chars"] = len(res_multi["text"]) - 10
        res_cut_last_g = gather_candidates(
            conn,
            ch3["id"],
            _make_outline(
                [
                    _make_scene(1, day_offset=0, pov=f"C-{lan_id}", present=[f"C-{lan_id}", f"C-{minh_id}"]),
                    _make_scene(2, day_offset=1, pov=f"C-{lan_id}", present=[f"C-{lan_id}", f"C-{hoa_id}"]),
                ],
                gap_days=1,
                recall_queries=["sơn mài", "Chiếc hộp", "bạc", "ngày 10 sau mốc", "Trầm tư"],
            ),
            p_cut_last_g,
        )
        assert not any(f"[S-{sr_tu_2}]" in l for l in res_cut_last_g["lines_by_path"]["g"])
        assert "Câu hỏi: Trầm tư" not in res_cut_last_g["text"]
        assert "Câu hỏi: Chiếc hộp" in res_cut_last_g["text"]
    finally:
        conn.close()


def test_p7_extra_scoring_status_and_path_a_goal_sort(tmp_path: Path) -> None:
    """(mục 10) Lọc story_event.status != 'active' (GĐ7 7.12); điểm gắn mục tiêu toàn sách; thứ tự mục tiêu và state_row đường a."""
    env = _setup_book(tmp_path, "p7_extra2.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]
        hoa_id = env["hoa"]["id"]

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        update_chapter_story_days(conn, ch1["id"], 1, 2)
        update_chapter_story_days(conn, ch2["id"], 3, 4)
        v1 = save_chapter_content(conn, ch1["id"], "ch1")
        save_chapter_content(conn, ch2["id"], "ch2")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.commit()

        # Điểm gắn mục tiêu toàn sách trên đường d; sự kiện trạng thái digested/retired bị lọc khỏi bản giao (GĐ7 7.12)
        ev_low = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=2,
            importance=2,
            content="Sự kiện bình thường",
            character_ids=[lan_id, minh_id],
        )
        ev_goal = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=2,
            importance=2,
            content="Sự kiện gắn mục tiêu",
            character_ids=[lan_id, minh_id],
        )
        ev_digested = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=2,
            importance=2,
            content="Sự kiện đã vào tóm tắt",
            character_ids=[lan_id, minh_id],
        )
        ev_retired = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=2,
            importance=2,
            content="Sự kiện tạm quên",
            character_ids=[lan_id, minh_id],
        )
        conn.execute("UPDATE story_event SET status = 'digested' WHERE id = ?", (ev_digested,))
        conn.execute("UPDATE story_event SET status = 'retired' WHERE id = ?", (ev_retired,))
        conn.commit()

        # Gắn ev_goal vào mục tiêu mở của người vắng (Hoa) -> ev_goal được +1 điểm ở đường d và thắng ev_low!
        g_hoa = create_character_goal(
            conn, hoa_id, {"content": "Mục tiêu Hoa", "opened_chapter_number": 1}
        )["id"]
        create_event_link(
            conn, {"story_event_id": ev_goal, "target_table": "character_goal", "target_id": g_hoa}
        )

        # Kiểm tra xếp mục tiêu đường a: opened_chapter_number lớn hơn trước (trống sau), rồi id tăng
        g_null = create_character_goal(conn, lan_id, {"content": "Mục tiêu tay"})["id"]
        g_c1 = create_character_goal(
            conn, lan_id, {"content": "Mục tiêu ch1", "opened_chapter_number": 1}
        )["id"]
        g_c2_a = create_character_goal(
            conn, lan_id, {"content": "Mục tiêu ch2 A", "opened_chapter_number": 2}
        )["id"]
        g_c2_b = create_character_goal(
            conn, lan_id, {"content": "Mục tiêu ch2 B", "opened_chapter_number": 2}
        )["id"]

        preset = get_effective_preset(conn, book_id)
        preset["candidate_caps"]["recent_chapters"] = 1
        res = gather_candidates(
            conn,
            ch3["id"],
            _make_outline(
                [_make_scene(1, pov=f"C-{lan_id}", present=[f"C-{lan_id}", f"C-{minh_id}"])],
                gap_days=1,
            ),
            preset,
        )
        assert [l.split("]")[0] for l in res["lines_by_path"]["d"]] == [
            f"- [E-{ev_goal}",
            f"- [E-{ev_low}",
        ]
        all_lines = "\n".join(
            line for path_lines in res["lines_by_path"].values() for line in path_lines
        )
        assert f"[E-{ev_digested}]" not in all_lines
        assert f"[E-{ev_retired}]" not in all_lines
        assert [l.split("]")[0] for l in res["lines_by_path"]["a"]] == [
            f"- [G-{g_c2_a}",
            f"- [G-{g_c2_b}",
            f"- [G-{g_c1}",
            f"- [G-{g_null}",
        ]
        assert ch2["id"] > 0
    finally:
        conn.close()


def test_p8_3_candidates_single_caps_source_and_eight_mutants(tmp_path: Path) -> None:
    """P3 (6.8a): không còn _DEFAULT_CANDIDATE_CAPS riêng và 8 test chống đột biến sống."""
    import app.context_pack.candidates as cand_mod

    assert not hasattr(cand_mod, "_DEFAULT_CANDIDATE_CAPS")

    # --- Đột biến (1)-(3): viết lại chương N (N=3) ---
    env = _setup_book(tmp_path, "p8_3_mutants_123.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        ch4 = create_chapter(conn, book_id, "Chương 4", number=4)
        update_chapter_story_days(conn, ch1["id"], 1, 2)
        update_chapter_story_days(conn, ch2["id"], 3, 4)

        # (1) Hàng state_row do bản cũ của chính chương 3 ghi (from_chapter_number = 3) -> bị loại
        sr_from_ch3 = create_state_row(
            conn,
            book_id,
            {"subject_character_id": lan_id, "attr_key": "mood", "value": "Ghi ở chương 3 cũ", "from_chapter_number": 3},
        )["id"]
        # (2) Hàng state_row và relation bị chương 4 đóng (to_chapter_number = 4 > 3) -> vẫn hiệu lực ở chương 3
        sr_closed_ch4 = create_state_row(
            conn,
            book_id,
            {"subject_character_id": lan_id, "attr_key": "body", "value": "Đau tay mở tới ch4", "from_chapter_number": 1},
        )["id"]
        close_state_row(conn, sr_closed_ch4, to_chapter_number=4, valid_to_day=10)

        create_character_pair(
            conn,
            book_id,
            {"first_character_id": lan_id, "second_character_id": minh_id},
        )
        rel_closed_ch4 = create_relation(
            conn,
            book_id,
            {
                "from_character_id": lan_id,
                "to_character_id": minh_id,
                "bond_role": "Bạn cũ",
                "note": "Thân ở ch3",
                "from_chapter_number": 1,
            },
        )["id"]
        close_relation(conn, rel_closed_ch4, to_chapter_number=4, valid_to_day=10)

        # (3) Mục tiêu đóng ở chương 4 (closed_chapter_number = 4 > 3) -> vẫn mở ở chương 3
        g_closed_ch4 = create_character_goal(
            conn, lan_id, {"content": "Mục tiêu đóng ở chương 4", "opened_chapter_number": 1}
        )["id"]
        close_character_goal(conn, g_closed_ch4, "achieved", closed_chapter_number=4)

        res_123 = gather_candidates(
            conn,
            ch3["id"],
            _make_outline([_make_scene(1, pov=f"C-{lan_id}", present=[f"C-{lan_id}", f"C-{minh_id}"])], gap_days=1),
            get_effective_preset(conn, book_id),
        )
        assert f"S-{sr_from_ch3}" not in res_123["used_ids"]
        assert f"S-{sr_closed_ch4}" in res_123["used_ids"]
        assert f"G-{g_closed_ch4}" in res_123["used_ids"]
        assert "- Lan → Minh [Bạn cũ]: Thân ở ch3" in res_123["lines_by_path"]["b"]
        assert ch1["id"] > 0 and ch2["id"] > 0 and ch4["id"] > 0
    finally:
        conn.close()

    # --- Đột biến (4)-(7): 4 phần điểm (cái thắng có id NHỎ hơn, shared_past = 1) ---
    for mutant_kind in ("pinned", "recency", "importance", "goal_link"):
        env_sc = _setup_book(tmp_path, f"p8_3_score_{mutant_kind}.db")
        c: sqlite3.Connection = env_sc["conn"]
        try:
            b_id = env_sc["book_id"]
            l_id = env_sc["lan"]["id"]
            m_id = env_sc["minh"]["id"]
            c1 = create_chapter(c, b_id, "Chương 1", number=1)
            c2 = create_chapter(c, b_id, "Chương 2", number=2)
            c3 = create_chapter(c, b_id, "Chương 3", number=3)
            update_chapter_story_days(c, c1["id"], 1, 5)
            update_chapter_story_days(c, c2["id"], 6, 8)
            v1 = save_chapter_content(c, c1["id"], "ch1")
            save_chapter_content(c, c2["id"], "ch2")
            c.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (v1["id"], c1["id"]))
            c.commit()

            # Tạo winner TRƯỚC (id nhỏ hơn), loser SAU (id lớn hơn)
            if mutant_kind == "pinned":
                ev_win = _insert_scene_and_event(
                    c, book_id=b_id, chapter_id=c1["id"], chapter_version_id=v1["id"],
                    story_day=2, importance=2, pinned=1, content="Thắng pinned", character_ids=[l_id, m_id],
                )
                ev_lose = _insert_scene_and_event(
                    c, book_id=b_id, chapter_id=c1["id"], chapter_version_id=v1["id"],
                    story_day=2, importance=2, pinned=0, content="Thua không pin", character_ids=[l_id, m_id],
                )
            elif mutant_kind == "recency":
                ev_win = _insert_scene_and_event(
                    c, book_id=b_id, chapter_id=c1["id"], chapter_version_id=v1["id"],
                    story_day=5, importance=2, pinned=0, content="Thắng ngày gần", character_ids=[l_id, m_id],
                )
                ev_lose = _insert_scene_and_event(
                    c, book_id=b_id, chapter_id=c1["id"], chapter_version_id=v1["id"],
                    story_day=1, importance=2, pinned=0, content="Thua ngày xa", character_ids=[l_id, m_id],
                )
            elif mutant_kind == "importance":
                ev_win = _insert_scene_and_event(
                    c, book_id=b_id, chapter_id=c1["id"], chapter_version_id=v1["id"],
                    story_day=2, importance=3, pinned=0, content="Thắng quan trọng cao", character_ids=[l_id, m_id],
                )
                ev_lose = _insert_scene_and_event(
                    c, book_id=b_id, chapter_id=c1["id"], chapter_version_id=v1["id"],
                    story_day=2, importance=1, pinned=0, content="Thua quan trọng thấp", character_ids=[l_id, m_id],
                )
            else:
                ev_win = _insert_scene_and_event(
                    c, book_id=b_id, chapter_id=c1["id"], chapter_version_id=v1["id"],
                    story_day=2, importance=2, pinned=0, content="Thắng gắn mục tiêu", character_ids=[l_id, m_id],
                )
                ev_lose = _insert_scene_and_event(
                    c, book_id=b_id, chapter_id=c1["id"], chapter_version_id=v1["id"],
                    story_day=2, importance=2, pinned=0, content="Thua không gắn mục tiêu", character_ids=[l_id, m_id],
                )
                g_open = create_character_goal(
                    c, env_sc["hoa"]["id"], {"content": "Mục tiêu mở", "opened_chapter_number": 1}
                )["id"]
                create_event_link(
                    c, {"story_event_id": ev_win, "target_table": "character_goal", "target_id": g_open}
                )

            assert ev_win < ev_lose
            preset_sc = get_effective_preset(c, b_id)
            preset_sc["candidate_caps"]["recent_chapters"] = 1
            preset_sc["candidate_caps"]["shared_past"] = 1
            res_sc = gather_candidates(
                c,
                c3["id"],
                _make_outline([_make_scene(1, pov=f"C-{l_id}", present=[f"C-{l_id}", f"C-{m_id}"])], gap_days=1),
                preset_sc,
            )
            assert [line.split("]")[0] for line in res_sc["lines_by_path"]["d"]] == [f"- [E-{ev_win}"]
            assert c2["id"] > 0
        finally:
            c.close()

    # --- Đột biến (8): trần per_recall_query = 2 khi có 3 kết quả khớp ---
    env_g = _setup_book(tmp_path, "p8_3_recall_cap.db")
    cg: sqlite3.Connection = env_g["conn"]
    try:
        b_id = env_g["book_id"]
        l_id = env_g["lan"]["id"]
        c1 = create_chapter(cg, b_id, "Chương 1", number=1)
        c2 = create_chapter(cg, b_id, "Chương 2", number=2)
        c3 = create_chapter(cg, b_id, "Chương 3", number=3)
        v1 = save_chapter_content(cg, c1["id"], "ch1")
        save_chapter_content(cg, c2["id"], "ch2")
        cg.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (v1["id"], c1["id"]))
        cg.commit()
        for idx in range(3):
            _insert_scene_and_event(
                cg, book_id=b_id, chapter_id=c1["id"], chapter_version_id=v1["id"],
                story_day=1, content=f"Đèn lồng đỏ lần {idx}", character_ids=[],
            )
        preset_g = get_effective_preset(cg, b_id)
        preset_g["candidate_caps"]["recent_chapters"] = 1
        preset_g["candidate_caps"]["per_recall_query"] = 2
        res_g = gather_candidates(
            cg,
            c3["id"],
            _make_outline([_make_scene(1, pov=f"C-{l_id}", present=[f"C-{l_id}"])], recall_queries=["đèn lồng"]),
            preset_g,
        )
        assert len(res_g["lines_by_path"]["g"]) == 2
        assert c2["id"] > 0
    finally:
        cg.close()


def test_p8_3_candidates_path_k_short_full_cutoff_and_items_by_id(tmp_path: Path) -> None:
    """P3 (6.8a): đường k dạng ngắn/đầy đủ (chuyển dạng khi f bị cắt) và kiểm khóa items_by_id."""
    env = _setup_book(tmp_path, "p8_3_k_items.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]
        hoa_id = env["hoa"]["id"]

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        update_chapter_story_days(conn, ch1["id"], 1, 5)
        update_chapter_story_days(conn, ch2["id"], 6, 8)
        v1 = save_chapter_content(conn, ch1["id"], "ch1")
        v2 = save_chapter_content(conn, ch2["id"], "ch2")
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (v1["id"], ch1["id"]))
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?", (v2["id"], ch2["id"]))
        conn.commit()

        # ev_c_and_k: ở ch2 (thuộc c) và Minh vắng -> k in dạng ngắn
        ev_c_and_k = _insert_scene_and_event(
            conn, book_id=book_id, chapter_id=ch2["id"], chapter_version_id=v2["id"],
            location="Chợ", story_day=8, content="Lan gặp người lạ ở chợ", character_ids=[lan_id],
        )
        # ev_f_and_k: ở ch1 cùng nơi Bến đò (thuộc f) và Minh vắng -> bình thường k in ngắn; khi f bị cắt sẽ chuyển dạng đầy đủ
        ev_f_and_k = _insert_scene_and_event(
            conn, book_id=book_id, chapter_id=ch1["id"], chapter_version_id=v1["id"],
            scene_index=2, location="Bến đò", story_day=7, content="Lan lấy gói đồ ở bến " + ("x" * 60),
            character_ids=[lan_id],
        )
        # ev_k_only: ở ch1 khác nơi, không khớp query -> chỉ có ở k -> dạng đầy đủ
        ev_k_only = _insert_scene_and_event(
            conn, book_id=book_id, chapter_id=ch1["id"], chapter_version_id=v1["id"],
            scene_index=3, location="Rừng trúc", story_day=7, content="Lan đánh rơi quạt ở rừng",
            character_ids=[lan_id],
        )
        # Sự kiện không gắn chương (chapter_id=None, story_day=2 ngoài [D-2, D]) + character_ids có phần tử lạ trong DB
        ev_null_chap = create_story_event(
            conn, book_id, {"story_day": 2, "content": "Tin đồn trâm cũ", "character_ids": [hoa_id]}
        )["id"]
        conn.execute(
            'UPDATE story_event SET character_ids = ? WHERE id = ?',
            (json.dumps([hoa_id, "bad", True, lan_id]), ev_null_chap),
        )
        conn.commit()

        sr_id = create_state_row(
            conn, book_id, {"subject_character_id": lan_id, "attr_key": "body", "value": "Khỏe", "from_chapter_number": 1}
        )["id"]
        g_id = create_character_goal(
            conn, lan_id, {"content": "Tìm chủ trâm", "opened_chapter_number": 1}
        )["id"]

        outline = _make_outline(
            [
                _make_scene(1, day_offset=0, flashback_day=5, location="Nơi khác", pov=f"C-{lan_id}", present=[f"C-{lan_id}"]),
                _make_scene(2, day_offset=0, location="Bến đò", pov=f"C-{lan_id}", present=[f"C-{lan_id}", f"C-{minh_id}"]),
            ],
            gap_days=1,
            recall_queries=["Tin đồn trâm cũ"],
        )
        preset = get_effective_preset(conn, book_id)
        preset["candidate_caps"]["recent_chapters"] = 1

        res_full = gather_candidates(conn, ch3["id"], outline, preset)
        assert set(res_full.keys()) == {"text", "lines_by_path", "used_ids", "over_budget", "items_by_id"}
        assert set(res_full["items_by_id"].keys()) == set(res_full["used_ids"])

        k_map_full = {
            int(line.split("]")[0].split("E-")[1]): line
            for line in res_full["lines_by_path"]["k"]
        }
        assert k_map_full[ev_c_and_k] == f"- [E-{ev_c_and_k}] vắng mặt: Minh"
        assert k_map_full[ev_f_and_k] == f"- [E-{ev_f_and_k}] vắng mặt: Minh"
        assert " — vắng mặt: Minh" in k_map_full[ev_k_only]

        # Kiểm tra items_by_id cho E-, S-, G-
        e_null_item = res_full["items_by_id"][f"E-{ev_null_chap}"]
        assert e_null_item == {
            "id": ev_null_chap,
            "score": e_null_item["score"],
            "character_ids": [hoa_id, lan_id],
            "hidden_witness_ids": [],
            "story_day": 2,
            "chapter_number": None,
            "content": "Tin đồn trâm cũ",
            "absent_character_ids": [],
        }
        assert isinstance(e_null_item["score"], float)
        assert res_full["items_by_id"][f"E-{ev_k_only}"]["absent_character_ids"] == [minh_id]
        assert res_full["items_by_id"][f"E-{ev_k_only}"]["chapter_number"] == 1
        assert res_full["items_by_id"][f"E-{ev_c_and_k}"]["absent_character_ids"] == [minh_id]
        assert res_full["items_by_id"][f"E-{ev_c_and_k}"]["chapter_number"] == 2
        assert res_full["items_by_id"][f"S-{sr_id}"] == {
            "id": sr_id,
            "character_id": lan_id,
            "attr_key": "body",
            "value": "Khỏe",
        }
        assert res_full["items_by_id"][f"G-{g_id}"] == {
            "id": g_id,
            "character_id": lan_id,
            "content": "Tìm chủ trâm",
        }

        # Cắt trần để f bị bỏ -> dòng k của ev_f_and_k tự chuyển sang dạng đầy đủ và đo tổng chữ trên chữ thật
        preset_cut = json.loads(json.dumps(preset))
        preset_cut["candidate_caps"]["total_chars"] = len(res_full["text"]) - 20
        res_cut = gather_candidates(conn, ch3["id"], outline, preset_cut)
        assert res_cut["lines_by_path"]["f"] == []
        k_map_cut = {
            int(line.split("]")[0].split("E-")[1]): line
            for line in res_cut["lines_by_path"]["k"]
        }
        assert res_cut["over_budget"] is False
        assert len(res_cut["text"]) <= preset_cut["candidate_caps"]["total_chars"]
        assert " — vắng mặt: Minh" in k_map_cut[ev_f_and_k]
        assert k_map_cut[ev_c_and_k] == f"- [E-{ev_c_and_k}] vắng mặt: Minh"

        # Đường c khi outline không có cảnh nào -> score = ev_base_score, không lỗi chia 0
        res_empty_scenes = gather_candidates(
            conn,
            ch3["id"],
            _make_outline([], gap_days=1),
            preset,
        )
        assert f"E-{ev_c_and_k}" in res_empty_scenes["items_by_id"]
        assert res_empty_scenes["items_by_id"][f"E-{ev_c_and_k}"]["score"] == pytest.approx(2.0 / 3.0)
        assert res_empty_scenes["items_by_id"][f"E-{ev_c_and_k}"]["absent_character_ids"] == []
    finally:
        conn.close()


def test_path_g_phrase_matching_precision_ranking_and_safety(tmp_path: Path) -> None:
    """GD7-NV16c: đường g khớp cụm liền nhau, giữ tìm đơn âm tiết, xếp nhiều cụm trước, lọc tên người và an toàn FTS5."""
    env = _setup_book(tmp_path, "gd7_nv16c_phrase.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]

        han_id = create_character(conn, book_id, {"name": "Ngọc Hân", "tier": "support"})["id"]

        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        update_chapter_story_days(conn, ch1["id"], 1, 4)
        update_chapter_story_days(conn, ch2["id"], 5, 8)
        v1 = save_chapter_content(conn, ch1["id"], "ch1")
        save_chapter_content(conn, ch2["id"], "ch2")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.commit()

        # Sự kiện cho phép kiểm cụm hai âm tiết ("chiếc ô"), trùng 1 chữ và hai chữ không liền nhau
        ev_exact = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=1,
            content="Minh cầm chiếc ô xanh đứng dưới mái hiên",
            character_ids=[minh_id],
        )
        ev_one_word = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=1,
            content="Minh mở chiếc hộp bạc trên bàn",
            character_ids=[minh_id],
        )
        ev_non_adjacent = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=1,
            content="Một chiếc áo xanh và cây ô gãy nằm góc sân",
            character_ids=[minh_id],
        )

        # Sự kiện cho câu hỏi lời thường nhiều cụm và xử lý tên người nhiều âm tiết
        ev_more_phrases = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=2,
            content="Ngọc Hân cất chiếc hộp gỗ cũ dưới gầm giường phòng khách",
            character_ids=[han_id],
        )
        ev_fewer_phrases = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=3,
            content="Ngọc Hân nhìn chiếc hộp gỗ rồi khẽ thở dài",
            character_ids=[han_id],
        )
        ev_name_only = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=4,
            content="Ngọc Hân ngồi đọc sách một mình tới tối",
            character_ids=[han_id],
        )

        update_preset(
            conn,
            book_id,
            {"candidate_caps": {"recent_chapters": 1, "per_recall_query": 5}},
        )
        preset = get_effective_preset(conn, book_id)
        sc_list = [_make_scene(1, pov=f"C-{lan_id}", present=[f"C-{lan_id}"])]

        # 1) Cụm 2 âm tiết: chỉ trả ev_exact, không trả ev_one_word hay ev_non_adjacent
        res_two = gather_candidates(
            conn, ch3["id"], _make_outline(sc_list, recall_queries=["chiếc ô"]), preset
        )
        g_two = res_two["lines_by_path"]["g"]
        assert any(f"[E-{ev_exact}]" in l for l in g_two)
        assert not any(f"[E-{ev_one_word}]" in l for l in g_two)
        assert not any(f"[E-{ev_non_adjacent}]" in l for l in g_two)

        # 2) Câu hỏi một âm tiết ("hộp") vẫn tìm được như cũ
        res_one = gather_candidates(
            conn, ch3["id"], _make_outline(sc_list, recall_queries=["hộp"]), preset
        )
        g_one = res_one["lines_by_path"]["g"]
        assert any(f"[E-{ev_one_word}]" in l for l in g_one)
        assert any(f"[E-{ev_more_phrases}]" in l for l in g_one)

        # 3) Câu hỏi lời thường: khớp cụm + sự kiện nhiều cụm hơn xếp trước + không kéo tên người riêng lẻ
        res_nl = gather_candidates(
            conn,
            ch3["id"],
            _make_outline(
                sc_list,
                recall_queries=["Lần Ngọc Hân cất chiếc hộp gỗ dưới gầm giường"],
            ),
            preset,
        )
        g_nl = res_nl["lines_by_path"]["g"]
        idx_more = next(i for i, l in enumerate(g_nl) if f"[E-{ev_more_phrases}]" in l)
        idx_fewer = next(i for i, l in enumerate(g_nl) if f"[E-{ev_fewer_phrases}]" in l)
        idx_one_bi = next(i for i, l in enumerate(g_nl) if f"[E-{ev_one_word}]" in l)
        assert idx_more < idx_fewer < idx_one_bi
        assert not any(f"[E-{ev_name_only}]" in l for l in g_nl)

        # 4) Ký tự đặc biệt FTS5 (", *, -, :, () không lỗi
        res_special = gather_candidates(
            conn,
            ch3["id"],
            _make_outline(
                sc_list,
                recall_queries=['"chiếc ô"* - : (', 'cẩn"thận* - : (', '"" *** :--- ()'],
            ),
            preset,
        )
        assert any(f"[E-{ev_exact}]" in l for l in res_special["lines_by_path"]["g"])
        assert not any(f"[E-{ev_one_word}]" in l for l in res_special["lines_by_path"]["g"])

        # 5) Có dấu và không dấu không lẫn nhau
        res_no_diac = gather_candidates(
            conn, ch3["id"], _make_outline(sc_list, recall_queries=["chiec o"]), preset
        )
        assert res_no_diac["lines_by_path"]["g"] == []
    finally:
        conn.close()


def test_path_g_name_plus_single_word_and_bm25_override(tmp_path: Path) -> None:
    """GD7-NV16c sửa lần 1: câu tên+từ đơn không kéo sự kiện chỉ có tên; test xếp hạng ngược chiều BM25."""
    env = _setup_book(tmp_path, "gd7_nv16c_s1.db")
    conn: sqlite3.Connection = env["conn"]
    try:
        book_id = env["book_id"]
        lan_id = env["lan"]["id"]
        minh_id = env["minh"]["id"]

        han_id = create_character(conn, book_id, {"name": "Ngọc Hân", "tier": "support"})["id"]
        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        ch2 = create_chapter(conn, book_id, "Chương 2", number=2)
        ch3 = create_chapter(conn, book_id, "Chương 3", number=3)
        update_chapter_story_days(conn, ch1["id"], 1, 4)
        update_chapter_story_days(conn, ch2["id"], 5, 8)
        v1 = save_chapter_content(conn, ch1["id"], "ch1")
        save_chapter_content(conn, ch2["id"], "ch2")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (v1["id"], ch1["id"]),
        )
        conn.commit()

        # Điểm 1: câu có tên nhân vật kèm 1 chữ nội dung ("ô Ngọc Hân", "Ngọc Hân ngã")
        ev_both = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=1,
            content="Ngọc Hân cầm ô đứng ngoài sân",
            character_ids=[han_id],
        )
        ev_word_only = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=1,
            content="Minh nhặt chiếc ô rơi bên bậc cửa",
            character_ids=[minh_id],
        )
        ev_name_only = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=1,
            content="Ngọc Hân ngồi đọc sách một mình tới khuya",
            character_ids=[han_id],
        )

        # Thêm vài sự kiện nền để BM25 có IDF chuẩn, rồi dựng cặp đảo ngược BM25 (Điểm 2)
        for idx in range(6):
            _insert_scene_and_event(
                conn,
                book_id=book_id,
                chapter_id=ch1["id"],
                chapter_version_id=v1["id"],
                story_day=2,
                content=f"Buổi sinh hoạt bình thường lần {idx} tại phòng học",
                character_ids=[minh_id],
            )

        ev_short_repeat = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=3,
            content="Chiếc hộp gỗ chiếc hộp gỗ chiếc hộp gỗ",
            character_ids=[minh_id],
        )
        ev_long_two_phrases = _insert_scene_and_event(
            conn,
            book_id=book_id,
            chapter_id=ch1["id"],
            chapter_version_id=v1["id"],
            story_day=3,
            content=(
                "Chiều muộn trời nổi gió lớn ngoài hàng hiên cũ, Minh nhẹ tay đẩy "
                "chiếc hộp gỗ vào sâu trong góc tối rồi giấu kỹ dưới gầm giường cho khỏi ai thấy"
            ),
            character_ids=[minh_id],
        )

        update_preset(
            conn,
            book_id,
            {"candidate_caps": {"recent_chapters": 1, "per_recall_query": 5}},
        )
        preset = get_effective_preset(conn, book_id)
        sc_list = [_make_scene(1, pov=f"C-{lan_id}", present=[f"C-{lan_id}"])]

        # 1a) "ô Ngọc Hân": trả ev_both và ev_word_only (ev_both xếp trước), tuyệt đối không kéo ev_name_only
        res_name_word = gather_candidates(
            conn, ch3["id"], _make_outline(sc_list, recall_queries=["ô Ngọc Hân"]), preset
        )
        g_nw = res_name_word["lines_by_path"]["g"]
        assert any(f"[E-{ev_both}]" in l for l in g_nw)
        assert any(f"[E-{ev_word_only}]" in l for l in g_nw)
        assert not any(f"[E-{ev_name_only}]" in l for l in g_nw)
        assert next(i for i, l in enumerate(g_nw) if f"[E-{ev_both}]" in l) < next(
            i for i, l in enumerate(g_nw) if f"[E-{ev_word_only}]" in l
        )

        # 1b) "Ngọc Hân ngã": không sự kiện nào có "ngã" -> rỗng, không kéo ev_both/ev_name_only
        res_missing_word = gather_candidates(
            conn, ch3["id"], _make_outline(sc_list, recall_queries=["Ngọc Hân ngã"]), preset
        )
        assert res_missing_word["lines_by_path"]["g"] == []

        # 1c) Câu chỉ có tên ("Ngọc Hân") giữ như hiện nay: vẫn trả các sự kiện của Ngọc Hân
        res_only_name = gather_candidates(
            conn, ch3["id"], _make_outline(sc_list, recall_queries=["Ngọc Hân"]), preset
        )
        g_on = res_only_name["lines_by_path"]["g"]
        assert any(f"[E-{ev_both}]" in l for l in g_on)
        assert any(f"[E-{ev_name_only}]" in l for l in g_on)

        # 2) Xác nhận BM25 thô tự nó xếp ev_short_repeat trước ev_long_two_phrases,
        # còn đường g mới phải xếp ev_long_two_phrases (nhiều cụm khác nhau hơn) trước ev_short_repeat
        raw_bm25_ids = [
            int(r[0])
            for r in conn.execute(
                "SELECT CAST(target_id AS INTEGER) FROM memory_fts "
                "WHERE target_table = 'story_event' AND memory_fts MATCH ? "
                "ORDER BY bm25(memory_fts) ASC, rowid ASC",
                ('"chiếc hộp" OR "hộp gỗ" OR "dưới gầm" OR "gầm giường"',),
            ).fetchall()
        ]
        assert raw_bm25_ids.index(ev_short_repeat) < raw_bm25_ids.index(ev_long_two_phrases)

        res_rank = gather_candidates(
            conn,
            ch3["id"],
            _make_outline(
                sc_list,
                recall_queries=["Lần cất chiếc hộp gỗ dưới gầm giường"],
            ),
            preset,
        )
        g_rank = res_rank["lines_by_path"]["g"]
        idx_long = next(i for i, l in enumerate(g_rank) if f"[E-{ev_long_two_phrases}]" in l)
        idx_short = next(i for i, l in enumerate(g_rank) if f"[E-{ev_short_repeat}]" in l)
        assert idx_long < idx_short
    finally:
        conn.close()
