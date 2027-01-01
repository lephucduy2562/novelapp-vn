"""Kiểm thử sổ nhân vật GĐ6-NV01: nâng cấp DB v15, core_json, FTS5, 7 bảng mới, biên niên và gói ngữ cảnh."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any
import unicodedata

import httpx
import pytest

from app.context_pack import build_context_pack
from app.pipeline.brief_fallback import build_fallback_brief
from app.pipeline.summarize import apply_summary, run_summarize
from app.storage.database import apply_migrations, open_database
from app.storage.library import (
    create_book,
    create_chapter,
    list_chapters,
    save_chapter_content,
)
from app.world import (
    close_character_goal,
    close_relation,
    close_state_row,
    create_character,
    create_character_core_version,
    create_character_goal,
    create_event_link,
    create_ledger_change,
    create_relation,
    create_state_row,
    create_story_event,
    delete_story_event,
    get_character_core_version,
    get_character_goal,
    get_event_link,
    get_ledger_change,
    get_relation,
    get_state_row,
    list_character_core_versions,
    list_character_goals,
    list_characters,
    list_event_links,
    list_ledger_changes,
    list_relations,
    list_state_rows,
    list_story_events,
    purge_story_event,
    rebuild_memory_fts,
    search_memory,
    undelete_story_event,
    update_chapter_context,
    update_character,
    update_setting_profile,
    update_story_event,
)

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 10,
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
            "api_key": "sk-mock-secret",
            "models": ["model-chinh"],
        }
    ],
    "model": [
        {
            "name": "model-chinh",
            "provider": "mock",
            "id": "mock-model-id",
            "max_output_tokens": 4096,
        }
    ],
}

_SAMPLE_TEXT = (
    "Ngọc bước qua hiên gỗ cũ trong tiếng mưa rào buổi tối. "
    "Cô đặt chiếc hộp sơn mài lên bàn và mở tờ giấy gấp tư. "
    "Minh đứng bên cửa sổ khép hờ rồi nói khẽ rằng chuyến tàu đêm nay đã hoãn."
)


def _make_mock_transport(replies: list[dict[str, Any]]) -> httpx.MockTransport:
    queue = list(replies)

    def _handler(request: httpx.Request) -> httpx.Response:
        if not queue:
            raise httpx.ConnectError("Hết câu trả lời mẫu.", request=request)
        item = queue.pop(0)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": item["content"]},
                        "finish_reason": item.get("finish_reason", "stop"),
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 80},
            },
        )

    return httpx.MockTransport(_handler)


def _seed_v14_database(db_path: Path, mig_temp_dir: Path) -> int:
    storage_dir = Path(__file__).resolve().parent.parent / "app" / "storage"
    mig_temp_dir.mkdir(parents=True, exist_ok=True)
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) < 15:
            (mig_temp_dir / mig.name).write_text(
                mig.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

    raw_conn = sqlite3.connect(str(db_path))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript((storage_dir / "schema.sql").read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    ver = apply_migrations(raw_conn, mig_temp_dir)
    assert ver == 14

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v14', 'Thử nâng cấp', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 0)"
    )
    book_id = int(cur_book.lastrowid)

    raw_conn.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, personality, speech_style, signature_gestures, "
        "regional_voice, goal, notes, deleted"
        ") VALUES (?, 'Lan', '[]', 'Chính', 'Bình tĩnh', 'Nói ngắn', 'Mân mê vòng tay', "
        "'standard', 'Tìm mảnh ghép', 'Ghi chú cũ', 0)",
        (book_id,),
    )
    raw_conn.execute(
        "INSERT INTO story_event (book_id, story_day, day_certainty, content, character_ids, importance, deleted) "
        "VALUES (?, 1, 'exact', 'Lan cho vòng bạc ở chợ Đông', '[]', 2, 0)",
        (book_id,),
    )
    raw_conn.execute(
        "INSERT INTO story_event (book_id, story_day, day_certainty, content, character_ids, importance, deleted) "
        "VALUES (?, 2, 'exact', 'Minh giấu tờ khế đất dưới rương', '[]', 3, 0)",
        (book_id,),
    )
    raw_conn.execute(
        "INSERT INTO story_event (book_id, story_day, day_certainty, content, character_ids, importance, deleted) "
        "VALUES (?, 3, 'exact', 'Sự kiện đã xóa mềm không vào FTS', '[]', 1, 1)",
        (book_id,),
    )
    raw_conn.commit()
    raw_conn.close()
    return book_id


# ---------------------------------------------------------------------------
# P5.1 — Nâng cấp DB từ phiên bản 14 lên 15
# ---------------------------------------------------------------------------


def test_p5_1_upgrade_v14_to_v15_drops_old_columns_and_sets_defaults(tmp_path: Path) -> None:
    """Nâng cấp DB v14 lên v15: bỏ 4 cột cũ, thêm cột mới, mặc định đúng, search_memory thấy sự kiện cũ."""
    db_path = tmp_path / "upgrade_v14.db"
    book_id = _seed_v14_database(db_path, tmp_path / "migs_v14")

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56

        char_cols = [r[1] for r in conn.execute("PRAGMA table_info(character)").fetchall()]
        for dropped in ("personality", "speech_style", "signature_gestures", "goal"):
            assert dropped not in char_cols
        for added in ("tier", "core_json", "last_seen_chapter_number"):
            assert added in char_cols

        chars = list_characters(conn, book_id)
        assert len(chars) == 1
        assert chars[0]["name"] == "Lan"
        assert chars[0]["tier"] == "support"
        assert chars[0]["core_json"] == {}
        assert chars[0]["last_seen_chapter_number"] is None

        events = list_story_events(conn, book_id)
        assert len(events) == 2
        for ev in events:
            assert ev["importance_source"] == "derived"
            assert ev["status"] == "active"
            assert ev["pinned"] == 0
            assert ev["last_used_chapter_number"] is None

        hits_one = search_memory(conn, book_id, "vòng bạc")
        hits_two = search_memory(conn, book_id, "khế đất")
        assert len(hits_one) == 1 and "Lan cho vòng bạc" in hits_one[0]["content"]
        assert len(hits_two) == 1 and "khế đất" in hits_two[0]["content"]
    finally:
        conn.close()


def test_p5_1_upgrade_v14_excludes_soft_deleted_events_from_memory_fts(tmp_path: Path) -> None:
    """Nâng cấp v14 → v15 không nạp sự kiện deleted=1 vào memory_fts."""
    db_path = tmp_path / "upgrade_v14_del.db"
    book_id = _seed_v14_database(db_path, tmp_path / "migs_v14")

    conn = open_database(db_path)
    try:
        assert search_memory(conn, book_id, "không vào FTS") == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P5.2 — character.core_json và tier
# ---------------------------------------------------------------------------


def test_p5_2_core_json_rejects_unknown_and_old_column_keys(tmp_path: Path) -> None:
    """Gửi khóa lạ trong core_json hoặc gửi 4 cột cũ trực tiếp đều bị từ chối."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        with pytest.raises(ValueError):
            create_character(conn, book_id, {"name": "Lan", "core_json": {"khoa_khong_hop_le": "abc"}})

        for old_col in ("personality", "speech_style", "signature_gestures", "goal"):
            with pytest.raises(ValueError, match="Trường không hợp lệ"):
                create_character(conn, book_id, {"name": "Lan", old_col: "giá trị"})

        ch = create_character(conn, book_id, {"name": "Lan"})
        with pytest.raises(ValueError, match="Trường không hợp lệ"):
            update_character(conn, ch["id"], {"personality": "hiền"})
    finally:
        conn.close()


def test_p5_2_tier_disallowed_core_keys_rejected(tmp_path: Path) -> None:
    """extra chỉ nhận snapshot; main/support nhận 5 mảng và từ chối snapshot lẫn khóa cũ."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        for bad_extra_key in ("identity", "knowledge_voice", "inner_nature", "appearance", "backstory"):
            with pytest.raises(ValueError, match="extra"):
                create_character(
                    conn,
                    book_id,
                    {"name": f"Khách_{bad_extra_key}", "tier": "extra", "core_json": {bad_extra_key: "v"}},
                )

        c_sup = create_character(
            conn,
            book_id,
            {"name": "Minh", "tier": "support", "core_json": {"inner_nature": "sợ tối"}},
        )
        assert c_sup["core_json"] == {"inner_nature": "sợ tối"}

        for tier in ("main", "support"):
            for disallowed in ("snapshot", "attitude_to_main", "competence", "long_goal", "speech", "look_build"):
                with pytest.raises(ValueError, match=disallowed):
                    create_character(
                        conn,
                        book_id,
                        {
                            "name": f"NV_{tier}_{disallowed}",
                            "tier": tier,
                            "core_json": {disallowed: "giá trị thử"},
                        },
                    )
    finally:
        conn.close()


def test_p5_2_tier_caps_exact_and_overflow_error_includes_counts(tmp_path: Path) -> None:
    """Đúng trần mỗi ô thì không cảnh báo; vượt 1 ký tự vẫn lưu được và trả card_warnings kèm field, chars, cap."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]

        # extra: snapshot trần 400
        c_ext = create_character(
            conn,
            book_id,
            {"name": "Extra", "tier": "extra", "core_json": {"snapshot": "a" * 400}},
        )
        assert len(c_ext["core_json"]["snapshot"]) == 400
        assert c_ext["card_warnings"] == []
        over_ext = update_character(conn, c_ext["id"], {"core_json": {"snapshot": "a" * 401}})
        assert len(over_ext["core_json"]["snapshot"]) == 401
        assert over_ext["card_warnings"] == [{"field": "snapshot", "chars": 401, "cap": 400}]

        # support: identity trần 1000, knowledge_voice trần 1500
        c_sup = create_character(
            conn,
            book_id,
            {
                "name": "Support",
                "tier": "support",
                "core_json": {"identity": "b" * 1000, "knowledge_voice": "c" * 1500},
            },
        )
        assert len(c_sup["core_json"]["knowledge_voice"]) == 1500
        assert c_sup["card_warnings"] == []
        over_sup = update_character(conn, c_sup["id"], {"core_json": {"knowledge_voice": "c" * 1501}})
        assert len(over_sup["core_json"]["knowledge_voice"]) == 1501
        assert over_sup["card_warnings"] == [{"field": "knowledge_voice", "chars": 1501, "cap": 1500}]

        # main: identity trần 1500, inner_nature trần 3000
        c_main = create_character(
            conn,
            book_id,
            {
                "name": "Main",
                "tier": "main",
                "core_json": {"identity": "d" * 1500, "inner_nature": "e" * 3000},
            },
        )
        assert len(c_main["core_json"]["inner_nature"]) == 3000
        assert c_main["card_warnings"] == []
        over_main = update_character(conn, c_main["id"], {"core_json": {"inner_nature": "e" * 3001}})
        assert len(over_main["core_json"]["inner_nature"]) == 3001
        assert over_main["card_warnings"] == [{"field": "inner_nature", "chars": 3001, "cap": 3000}]
    finally:
        conn.close()


def test_p5_2_core_json_rejects_non_string_value_and_non_dict(tmp_path: Path) -> None:
    """core_json sai kiểu hoặc chứa giá trị số bị từ chối."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        with pytest.raises(ValueError):
            create_character(conn, book_id, {"name": "Lan", "core_json": ["bad"]})
        with pytest.raises(ValueError):
            create_character(conn, book_id, {"name": "Lan", "core_json": {"identity": 123}})
    finally:
        conn.close()


def test_p5_2_core_json_merge_empty_removes_key_and_nfc(tmp_path: Path) -> None:
    """Lưu core_json theo kiểu gộp; chuỗi rỗng xóa khóa; chuẩn hóa NFC."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        id_nfd = unicodedata.normalize("NFD", "Cô gái bán hoa")
        c = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "support",
                "core_json": {"identity": id_nfd, "knowledge_voice": "nói khẽ"},
            },
        )
        assert c["core_json"] == {
            "identity": unicodedata.normalize("NFC", "Cô gái bán hoa"),
            "knowledge_voice": "nói khẽ",
        }

        u1 = update_character(conn, c["id"], {"core_json": {"inner_nature": "tìm em trai"}})
        assert u1["core_json"] == {
            "identity": unicodedata.normalize("NFC", "Cô gái bán hoa"),
            "knowledge_voice": "nói khẽ",
            "inner_nature": "tìm em trai",
        }

        u2 = update_character(conn, c["id"], {"core_json": {"knowledge_voice": ""}})
        assert "knowledge_voice" not in u2["core_json"]
        assert u2["core_json"] == {
            "identity": unicodedata.normalize("NFC", "Cô gái bán hoa"),
            "inner_nature": "tìm em trai",
        }
    finally:
        conn.close()


def test_p5_2_downgrade_upgrade_preserves_hidden_keys_without_cap_penalty(tmp_path: Path) -> None:
    """Đổi main → extra → main: khóa ẩn giữ nguyên trong DB và không tính vào trần hạng extra."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        c = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {"identity": "x" * 100, "inner_nature": "f" * 400},
            },
        )
        downgraded = update_character(conn, c["id"], {"tier": "extra"})
        assert downgraded["tier"] == "extra"
        assert downgraded["core_json"]["inner_nature"] == "f" * 400

        # Ở hạng extra vẫn đặt đủ 150 ký tự cho snapshot mà không bị 400 ký tự của inner_nature cản
        updated_extra = update_character(
            conn,
            c["id"],
            {"core_json": {"snapshot": "y" * 150}},
        )
        assert len(updated_extra["core_json"]["snapshot"]) == 150
        assert updated_extra["core_json"]["inner_nature"] == "f" * 400

        restored = update_character(conn, c["id"], {"tier": "main"})
        assert restored["tier"] == "main"
        assert restored["core_json"]["inner_nature"] == "f" * 400
        assert restored["core_json"]["snapshot"] == "y" * 150
    finally:
        conn.close()


def test_p5_2_tier_change_only_does_not_modify_core_json(tmp_path: Path) -> None:
    """Đổi mỗi tier không chạm vào core_json hiện có."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        c = create_character(
            conn,
            book_id,
            {
                "name": "Minh",
                "tier": "support",
                "core_json": {"identity": "thợ rèn", "knowledge_voice": "cộc lốc"},
            },
        )
        after = update_character(conn, c["id"], {"tier": "main"})
        assert after["tier"] == "main"
        assert after["core_json"] == {"identity": "thợ rèn", "knowledge_voice": "cộc lốc"}
    finally:
        conn.close()


def test_p5_2_invalid_tier_rejected(tmp_path: Path) -> None:
    """Hạng nhân vật ngoài main/support/extra bị từ chối."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        with pytest.raises(ValueError, match="Hạng nhân vật"):
            create_character(conn, book_id, {"name": "Lan", "tier": "hero"})
        c = create_character(conn, book_id, {"name": "Lan"})
        with pytest.raises(ValueError, match="Hạng nhân vật"):
            update_character(conn, c["id"], {"tier": None})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P5.3 — Tìm chữ memory_fts và đồng bộ trigger
# ---------------------------------------------------------------------------


def test_p5_3_search_diacritics_and_lowercase(tmp_path: Path) -> None:
    """Tìm có dấu thấy, không dấu không thấy, chữ thường vẫn thấy."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        ev = create_story_event(
            conn,
            book_id,
            {"content": "Lan cho vòng bạc ở cổng làng.", "day_certainty": "unknown"},
        )

        hits = search_memory(conn, book_id, "Lan cho vòng")
        assert hits == [
            {
                "target_table": "story_event",
                "target_id": ev["id"],
                "content": "Lan cho vòng bạc ở cổng làng.",
            }
        ]
        assert search_memory(conn, book_id, "Lan cho vong") == []

        lower_hits = search_memory(conn, book_id, "lan")
        assert len(lower_hits) == 1 and lower_hits[0]["target_id"] == ev["id"]

        nfd_hits = search_memory(conn, book_id, unicodedata.normalize("NFD", "cho vòng"))
        assert len(nfd_hits) == 1
    finally:
        conn.close()


def test_p5_3_search_special_punctuation_and_empty_queries(tmp_path: Path) -> None:
    """Câu tìm chứa ", -, *, ( không gây lỗi FTS5; câu rỗng trả []."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        create_story_event(
            conn,
            book_id,
            {"content": "Lan cho vòng vàng.", "day_certainty": "unknown"},
        )
        assert search_memory(conn, book_id, "") == []
        assert search_memory(conn, book_id, "   ") == []
        assert search_memory(conn, book_id, '" - * (') == []
        hits = search_memory(conn, book_id, 'Lan "cho" -vòng* (')
        assert len(hits) == 1
    finally:
        conn.close()


def test_p5_3_triggers_sync_delete_undelete_update_and_purge(tmp_path: Path) -> None:
    """Trigger FTS đồng bộ khi xóa mềm, lấy lại, sửa content và xóa hẳn."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        ev = create_story_event(
            conn,
            book_id,
            {"content": "Chìa khóa đồng bị mất", "day_certainty": "unknown"},
        )
        assert len(search_memory(conn, book_id, "chìa khóa")) == 1

        delete_story_event(conn, ev["id"])
        assert search_memory(conn, book_id, "chìa khóa") == []

        undelete_story_event(conn, ev["id"])
        assert len(search_memory(conn, book_id, "chìa khóa")) == 1

        update_story_event(conn, ev["id"], {"content": "Cuốn sổ da xuất hiện"})
        assert search_memory(conn, book_id, "chìa khóa") == []
        assert len(search_memory(conn, book_id, "sổ da")) == 1

        delete_story_event(conn, ev["id"])
        purge_story_event(conn, ev["id"])
        assert search_memory(conn, book_id, "sổ da") == []
    finally:
        conn.close()


def test_p5_3_state_row_sync_and_book_isolation(tmp_path: Path) -> None:
    """state_row.value tìm được trong FTS và sách khác không lẫn kết quả."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        b1 = create_book(conn, "Sách 1")["id"]
        b2 = create_book(conn, "Sách 2")["id"]
        c1 = create_character(conn, b1, {"name": "Lan"})["id"]
        c2 = create_character(conn, b2, {"name": "Bình"})["id"]

        sr1 = create_state_row(
            conn,
            b1,
            {"subject_character_id": c1, "attr_key": "possession", "value": "giữ con dao găm"},
        )
        create_state_row(
            conn,
            b2,
            {"subject_character_id": c2, "attr_key": "possession", "value": "giữ con dao găm khác"},
        )
        create_story_event(
            conn,
            b2,
            {"content": "Dao găm nằm trên bàn sách hai", "day_certainty": "unknown"},
        )

        hits_b1 = search_memory(conn, b1, "dao găm")
        assert hits_b1 == [
            {
                "target_table": "state_row",
                "target_id": sr1["id"],
                "content": "giữ con dao găm",
            }
        ]
    finally:
        conn.close()


def test_p5_3_rebuild_memory_fts_single_and_all(tmp_path: Path) -> None:
    """Xóa sạch memory_fts rồi gọi rebuild_memory_fts dựng lại đúng kết quả."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        b1 = create_book(conn, "Sách 1")["id"]
        b2 = create_book(conn, "Sách 2")["id"]
        c1 = create_character(conn, b1, {"name": "Lan"})["id"]
        ev_del = create_story_event(
            conn,
            b1,
            {"content": "Bí mật đã xóa", "day_certainty": "unknown"},
        )
        delete_story_event(conn, ev_del["id"])
        create_story_event(
            conn,
            b1,
            {"content": "Tấm bản đồ cũ", "day_certainty": "unknown"},
        )
        create_state_row(
            conn,
            b1,
            {"subject_character_id": c1, "attr_key": "location", "value": "bến đò cũ"},
        )
        create_story_event(
            conn,
            b2,
            {"content": "Ngọn đèn cũ", "day_certainty": "unknown"},
        )

        conn.execute("DELETE FROM memory_fts")
        conn.commit()
        assert search_memory(conn, b1, "cũ") == []
        assert search_memory(conn, b2, "cũ") == []

        rebuild_memory_fts(conn, book_id=b1)
        assert len(search_memory(conn, b1, "cũ")) == 2
        assert search_memory(conn, b1, "đã xóa") == []
        assert search_memory(conn, b2, "cũ") == []

        rebuild_memory_fts(conn)
        assert len(search_memory(conn, b1, "cũ")) == 2
        assert len(search_memory(conn, b2, "cũ")) == 1
    finally:
        conn.close()


def test_p5_3_search_respects_limit_and_relevance(tmp_path: Path) -> None:
    """search_memory tôn trọng tham số limit và xếp theo độ khớp."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        create_story_event(
            conn,
            book_id,
            {
                "content": "Lá thư nằm giữa rất nhiều giấy tờ cũ kỹ chẳng mấy liên quan đến chuyện hôm nay",
                "day_certainty": "unknown",
            },
        )
        ev_best = create_story_event(
            conn,
            book_id,
            {"content": "Lá thư viết về lá thư khác", "day_certainty": "unknown"},
        )
        hits = search_memory(conn, book_id, "lá thư", limit=1)
        assert len(hits) == 1
        assert hits[0]["target_id"] == ev_best["id"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P5.4 — Các bảng sổ nhân vật
# ---------------------------------------------------------------------------


def test_p5_4_state_row_crud_close_and_open_filter(tmp_path: Path) -> None:
    """state_row: tạo, lấy, liệt kê mở/đóng, đóng bằng to_chapter_number."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        c1 = create_character(conn, book_id, {"name": "Lan"})["id"]
        c2 = create_character(conn, book_id, {"name": "Minh"})["id"]

        s1 = create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": c1,
                "attr_key": "location",
                "value": "Ở bến phà",
                "from_chapter_number": 1,
                "pinned": 1,
            },
        )
        s2 = create_state_row(
            conn,
            book_id,
            {"subject_character_id": c2, "attr_key": "mood", "value": "Lo âu"},
        )
        assert get_state_row(conn, s1["id"]) == s1
        assert [r["id"] for r in list_state_rows(conn, book_id, subject_character_id=c1)] == [s1["id"]]

        closed = close_state_row(conn, s1["id"], to_chapter_number=3, valid_to_day=5)
        assert closed["to_chapter_number"] == 3 and closed["valid_to_day"] == 5

        assert [r["id"] for r in list_state_rows(conn, book_id, open_only=True)] == [s2["id"]]
        assert len(list_state_rows(conn, book_id, open_only=False)) == 2
    finally:
        conn.close()


def test_p5_4_state_row_validation_rejects_bad_attr_key_and_wrong_book(tmp_path: Path) -> None:
    """state_row từ chối attr_key lạ, value rỗng, và nhân vật khác sách."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        b1 = create_book(conn, "Sách 1")["id"]
        b2 = create_book(conn, "Sách 2")["id"]
        c_b1 = create_character(conn, b1, {"name": "Lan"})["id"]
        c_b2 = create_character(conn, b2, {"name": "Minh"})["id"]

        with pytest.raises(ValueError, match="Loại trạng thái"):
            create_state_row(conn, b1, {"subject_character_id": c_b1, "attr_key": "attr_khong_hop_le", "value": "abc"})
        with pytest.raises(ValueError):
            create_state_row(conn, b1, {"subject_character_id": c_b1, "attr_key": "mood", "value": ""})
        with pytest.raises(ValueError, match="không thuộc sách"):
            create_state_row(conn, b1, {"subject_character_id": c_b2, "attr_key": "mood", "value": "Vui"})
    finally:
        conn.close()


def test_p5_4_relation_crud_and_close(tmp_path: Path) -> None:
    """relation: tạo, lấy, liệt kê mở/đóng, đóng bằng close_relation."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        c1 = create_character(conn, book_id, {"name": "Lan"})["id"]
        c2 = create_character(conn, book_id, {"name": "Minh"})["id"]

        rel = create_relation(
            conn,
            book_id,
            {
                "from_character_id": c1,
                "to_character_id": c2,
                "bond_role": "Đối thủ",
                "note": "Cảnh giác vì chuyện cũ",
                "from_chapter_number": 1,
            },
        )
        assert get_relation(conn, rel["id"]) == rel
        assert [r["id"] for r in list_relations(conn, book_id, from_character_id=c1)] == [rel["id"]]

        closed = close_relation(conn, rel["id"], to_chapter_number=4, valid_to_day=9)
        assert closed["to_chapter_number"] == 4 and closed["valid_to_day"] == 9
        assert list_relations(conn, book_id, open_only=True) == []
        assert len(list_relations(conn, book_id, open_only=False)) == 1
    finally:
        conn.close()


def test_p5_4_relation_validation_self_and_cross_book(tmp_path: Path) -> None:
    """relation từ chối tự quan hệ với mình và khác sách."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        b1 = create_book(conn, "Sách 1")["id"]
        b2 = create_book(conn, "Sách 2")["id"]
        c1 = create_character(conn, b1, {"name": "Lan"})["id"]
        c_other = create_character(conn, b2, {"name": "Khác"})["id"]

        with pytest.raises(ValueError, match="khác nhau"):
            create_relation(
                conn,
                b1,
                {"from_character_id": c1, "to_character_id": c1, "bond_role": "Bạn"},
            )
        with pytest.raises(ValueError, match="không thuộc sách"):
            create_relation(
                conn,
                b1,
                {"from_character_id": c1, "to_character_id": c_other, "bond_role": ""},
            )
    finally:
        conn.close()


def test_p5_4_character_goal_crud_and_close_validation(tmp_path: Path) -> None:
    """character_goal: tạo mặc định active, đóng bằng achieved/failed/abandoned, từ chối đóng với active."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        cid = create_character(conn, book_id, {"name": "Lan"})["id"]

        g = create_character_goal(
            conn,
            cid,
            {"content": "Đoạt lại hộp sơn mài", "opened_chapter_number": 1},
        )
        assert g["status"] == "active"
        assert get_character_goal(conn, g["id"]) == g
        assert len(list_character_goals(conn, cid)) == 1

        with pytest.raises(ValueError):
            close_character_goal(conn, g["id"], "active", 2)

        closed = close_character_goal(conn, g["id"], "achieved", 3)
        assert closed["status"] == "achieved" and closed["closed_chapter_number"] == 3
        assert list_character_goals(conn, cid, status="active") == []
        assert len(list_character_goals(conn, cid, status="achieved")) == 1
    finally:
        conn.close()


def test_p5_4_character_core_version_crud_and_validation(tmp_path: Path) -> None:
    """character_core_version: tạo, lấy, liệt kê; kiểm field và từ chối confirmed=0."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        cid = create_character(conn, book_id, {"name": "Lan"})["id"]
        ev = create_story_event(
            conn,
            book_id,
            {"content": "Lan mất niềm tin", "day_certainty": "unknown"},
        )

        ver = create_character_core_version(
            conn,
            cid,
            {
                "field": "inner_nature",
                "value": "Không còn tin người giàu",
                "change_reason": "Sau vụ cháy kho",
                "evidence_story_event_ids": [ev["id"]],
                "source": "ai_suggested",
            },
        )
        assert ver["confirmed"] == 1
        assert get_character_core_version(conn, ver["id"]) == ver
        assert ver["evidence_story_event_ids"] == [ev["id"]]
        assert len(list_character_core_versions(conn, cid, field="inner_nature")) == 1

        with pytest.raises(ValueError):
            create_character_core_version(
                conn,
                cid,
                {"field": "personality", "value": "sai khóa"},
            )
        with pytest.raises(ValueError):
            create_character_core_version(
                conn,
                cid,
                {"field": "knowledge_voice", "value": "Ít nói", "confirmed": 0},
            )
        with pytest.raises(ValueError):
            create_character_core_version(
                conn,
                cid,
                {"field": "knowledge_voice", "value": "Ít nói", "confirmed": 2},
            )
    finally:
        conn.close()


def test_p5_4_ledger_change_crud_and_validation(tmp_path: Path) -> None:
    """ledger_change: tạo, lấy, liệt kê; từ chối action lạ và JSON hỏng."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        ch = create_chapter(conn, book_id, "C1")
        cv = save_chapter_content(conn, ch["id"], "Nội dung chương 1.")

        lc = create_ledger_change(
            conn,
            {
                "chapter_version_id": cv["id"],
                "target_table": "state_row",
                "target_id": 1,
                "action": "insert",
                "before_json": None,
                "after_json": '{"value": "Ở trọ"}',
            },
        )
        assert get_ledger_change(conn, lc["id"]) == lc
        assert len(list_ledger_changes(conn, chapter_version_id=cv["id"])) == 1

        with pytest.raises(ValueError):
            create_ledger_change(
                conn,
                {"target_table": "state_row", "target_id": 1, "action": "delete"},
            )
        with pytest.raises(ValueError):
            create_ledger_change(
                conn,
                {
                    "target_table": "state_row",
                    "target_id": 1,
                    "action": "update",
                    "before_json": "{khong phai json",
                },
            )
    finally:
        conn.close()


def test_p5_4_event_link_crud_and_validation(tmp_path: Path) -> None:
    """event_link: tạo, lấy, liệt kê; từ chối target_table lạ."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        ev = create_story_event(
            conn,
            book_id,
            {"content": "Sự kiện mở đầu", "day_certainty": "unknown"},
        )
        el = create_event_link(
            conn,
            ev["id"],
            {"target_table": "character_goal", "target_id": 42},
        )
        assert get_event_link(conn, el["id"]) == el
        assert len(list_event_links(conn, story_event_id=ev["id"])) == 1

        with pytest.raises(ValueError):
            create_event_link(
                conn,
                ev["id"],
                {"target_table": "state_row", "target_id": 1},
            )
    finally:
        conn.close()


def test_p5_4_lookup_errors_for_missing_ids(tmp_path: Path) -> None:
    """Đóng hoặc tạo cho id không tồn tại ném LookupError."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        with pytest.raises(LookupError):
            close_state_row(conn, 9999, 1)
        with pytest.raises(LookupError):
            close_relation(conn, 9999, 1)
        with pytest.raises(LookupError):
            close_character_goal(conn, 9999, "achieved", 1)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P5.5 — Biên niên summarize: new_names extra & last_seen_chapter_number
# ---------------------------------------------------------------------------


def test_p5_5_summarize_new_names_creates_extra_and_caps_identity(tmp_path: Path) -> None:
    """Tên mới kind=person qua biên niên tạo tier='extra', core_json.snapshot <= 400, notes giữ đủ."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách biên niên")["id"]
        ngoc = create_character(conn, book_id, {"name": "Ngọc", "tier": "main"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        save_chapter_content(conn, ch1["id"], _SAMPLE_TEXT)

        long_note = "Người lái đò già ở bến sông cũ " + ("z" * 420)
        assert len(long_note) > 400

        ai_payload = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Hiên gỗ",
                    "time_of_day": "evening",
                    "time_expr": {
                        "text": "buổi tối",
                        "anchor": "previous_chapter",
                        "offset_days": 0,
                        "certainty": "exact",
                    },
                    "present": [
                        {"character": f"C-{ngoc['id']}", "mode": "active"},
                        {"character": "Ông Tư", "mode": "silent"},
                    ],
                    "summary": "Ngọc mở hộp thư dưới mưa.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc mở tờ giấy gấp tư.",
                    "participants": [f"C-{ngoc['id']}", "Ông Tư"],
                    "kind": "action",
                    "quote": "Cô đặt chiếc hộp sơn mài lên bàn và mở tờ giấy gấp tư.",
                }
            ],
            "chapter_summary": "Ngọc kiểm tra lá thư trong đêm mưa và gặp nhân vật mới.",
            "one_line": "Ngọc mở thư mật.",
            "new_names": [
                {"name": "Ông Tư", "kind": "person", "note": long_note},
            ],
            "ends_at": {"location": "Hiên gỗ", "hanging": "Tiếng bước chân ngoài ngõ."},
        }
        transport = _make_mock_transport(
            [{"content": json.dumps(ai_payload, ensure_ascii=False)}]
        )
        res = run_summarize(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=transport)
        assert len(res["new_characters"]) == 1

        chars = {c["name"]: c for c in list_characters(conn, book_id)}
        ong_tu = chars["Ông Tư"]
        assert ong_tu["tier"] == "extra"
        assert len(ong_tu["core_json"]["snapshot"]) <= 400
        assert "identity" not in ong_tu["core_json"]
        assert ong_tu["notes"] == long_note
    finally:
        conn.close()


def test_p5_5_summarize_recalculates_last_seen_across_chapters_and_resave(tmp_path: Path) -> None:
    """Ghi 2 chương cập nhật last_seen_chapter_number; chạy lại chương 2 vắng mặt -> về 1 (hoặc None)."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        ngoc = create_character(conn, book_id, {"name": "Ngọc", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})
        khoa = create_character(conn, book_id, {"name": "Khoa", "tier": "extra"})

        ch1 = create_chapter(conn, book_id, "Chương 1")
        v1 = save_chapter_content(conn, ch1["id"], _SAMPLE_TEXT)
        ch2 = create_chapter(conn, book_id, "Chương 2")
        v2a = save_chapter_content(conn, ch2["id"], _SAMPLE_TEXT)

        sum1 = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Hiên",
                    "time_of_day": "evening",
                    "time_expr": {"text": "tối", "anchor": "previous_chapter", "offset_days": 0, "certainty": "exact"},
                    "present": [
                        {"character": f"C-{ngoc['id']}", "mode": "active"},
                        {"character": f"C-{minh['id']}", "mode": "active"},
                    ],
                    "summary": "Ngọc và Minh bàn chuyện.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc đọc thư.",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "action",
                    "quote": "Cô đặt chiếc hộp sơn mài lên bàn và mở tờ giấy gấp tư.",
                }
            ],
            "chapter_summary": "Ngọc đọc thư cùng Minh.",
            "one_line": "Mở đầu.",
            "new_names": [],
            "ends_at": {"location": "Hiên", "hanging": ""},
        }
        apply_summary(conn, ch1["id"], v1["id"], sum1)
        by_id = {c["id"]: c for c in list_characters(conn, book_id)}
        assert by_id[ngoc["id"]]["last_seen_chapter_number"] == 1
        assert by_id[minh["id"]]["last_seen_chapter_number"] == 1
        assert by_id[khoa["id"]]["last_seen_chapter_number"] is None

        sum2a = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Phòng",
                    "time_of_day": "morning",
                    "time_expr": {"text": "sáng", "anchor": "previous_chapter", "offset_days": 1, "certainty": "exact"},
                    "present": [
                        {"character": f"C-{minh['id']}", "mode": "active"},
                        {"character": f"C-{khoa['id']}", "mode": "silent"},
                    ],
                    "summary": "Minh và Khoa gặp nhau.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Tin chuyến tàu hoãn.",
                    "participants": [f"C-{minh['id']}"],
                    "kind": "talk",
                    "quote": "Minh đứng bên cửa sổ khép hờ rồi nói khẽ rằng chuyến tàu đêm nay đã hoãn.",
                }
            ],
            "chapter_summary": "Minh gặp Khoa buổi sáng.",
            "one_line": "Gặp mặt.",
            "new_names": [],
            "ends_at": {"location": "Phòng", "hanging": ""},
        }
        apply_summary(conn, ch2["id"], v2a["id"], sum2a)
        by_id = {c["id"]: c for c in list_characters(conn, book_id)}
        assert by_id[ngoc["id"]]["last_seen_chapter_number"] == 1
        assert by_id[minh["id"]]["last_seen_chapter_number"] == 2
        assert by_id[khoa["id"]]["last_seen_chapter_number"] == 2

        # Ghi phiên bản mới cho chương 2: Minh và Khoa đều vắng mặt, chỉ có Ngọc
        v2b = save_chapter_content(conn, ch2["id"], _SAMPLE_TEXT)
        sum2b = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Phòng",
                    "time_of_day": "morning",
                    "time_expr": {"text": "sáng", "anchor": "previous_chapter", "offset_days": 1, "certainty": "exact"},
                    "present": [{"character": f"C-{ngoc['id']}", "mode": "active"}],
                    "summary": "Chỉ có Ngọc ở lại.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc ở một mình.",
                    "participants": [f"C-{ngoc['id']}"],
                    "kind": "action",
                    "quote": "Ngọc bước qua hiên gỗ cũ trong tiếng mưa rào buổi tối.",
                }
            ],
            "chapter_summary": "Chỉ còn Ngọc trong chương hai.",
            "one_line": "Ở lại.",
            "new_names": [],
            "ends_at": {"location": "Phòng", "hanging": ""},
        }
        apply_summary(conn, ch2["id"], v2b["id"], sum2b)
        by_id = {c["id"]: c for c in list_characters(conn, book_id)}
        assert by_id[ngoc["id"]]["last_seen_chapter_number"] == 2
        assert by_id[minh["id"]]["last_seen_chapter_number"] == 1
        assert by_id[khoa["id"]]["last_seen_chapter_number"] is None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P5.6 — Gói ngữ cảnh và brief_fallback
# ---------------------------------------------------------------------------


def test_p5_6_context_pack_character_line_uses_core_json_labels(tmp_path: Path) -> None:
    """Dòng nhân vật dùng nhãn mới từ character_card.toml theo đúng thứ tự và send_mode."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        ch = create_chapter(conn, book_id, "Chương 1")
        lan = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {
                    "identity": "cô gái bán hàng",
                    "knowledge_voice": "nói khẽ",
                    "inner_nature": "mở tiệm riêng",
                },
            },
        )
        khoa = create_character(
            conn,
            book_id,
            {
                "name": "Khoa",
                "tier": "extra",
                "core_json": {"snapshot": "người đưa thư"},
            },
        )
        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
                "pov_character_id": int(lan["id"]),
            },
        )
        update_chapter_context(
            conn,
            int(ch["id"]),
            {"present_character_ids": [int(lan["id"]), int(khoa["id"])]},
        )
        draft_pack = build_context_pack(
            conn,
            ch["id"],
            "draft",
            budget_chars=50000,
        )
        draft_text = draft_pack["text"]
        assert (
            f"- {lan['name']}: Thông tin cơ bản: cô gái bán hàng; Vốn sống và cách thể hiện: nói khẽ"
            in draft_text
        )
        assert f"- {khoa['name']}: Hộp ba ý: người đưa thư" in draft_text
        for old_label in ("Tính cách:", "Cử chỉ riêng:", "Mục tiêu:"):
            assert old_label not in draft_text

        outline_pack = build_context_pack(
            conn,
            ch["id"],
            "outline",
            budget_chars=50000,
        )
        outline_text = outline_pack["text"]
        assert (
            f"- C-{lan['id']} Lan\n"
            "  Thông tin cơ bản: cô gái bán hàng\n"
            "  Vốn sống và cách thể hiện: nói khẽ\n"
            "  Tính nết và điều theo đuổi: mở tiệm riêng"
            in outline_text
        )
        assert f"C-{khoa['id']} Khoa" not in outline_text
    finally:
        conn.close()


def test_p5_6_outline_pack_never_cuts_main_even_if_pov_is_support(tmp_path: Path) -> None:
    """Gói outline không bao giờ cắt tier=main, nhưng cắt được nhân vật ngoài main kể cả đang làm điểm nhìn."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
            },
        )
        c_pov_sup = create_character(
            conn,
            book_id,
            {
                "name": "Nhân vật Điểm Nhìn Phụ",
                "tier": "support",
                "core_json": {"identity": "p" * 200},
            },
        )
        c_sup_cut = create_character(
            conn,
            book_id,
            {
                "name": "Nhân vật Phụ Bị Cắt",
                "tier": "support",
                "core_json": {"identity": "q" * 350},
            },
        )
        c_main = create_character(
            conn,
            book_id,
            {
                "name": "Nhân vật Chính Thực Sự",
                "tier": "main",
                "core_json": {"identity": "m" * 300},
            },
        )
        c_extra = create_character(
            conn,
            book_id,
            {
                "name": "Nhân vật Thoáng Qua",
                "tier": "extra",
                "core_json": {"snapshot": "e" * 140},
            },
        )
        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
                "pov_character_id": c_pov_sup["id"],
            },
        )
        ch = create_chapter(conn, book_id, "Chương 1")

        full = build_context_pack(conn, ch["id"], "outline", budget_chars=50000)
        assert "Nhân vật Thoáng Qua" not in full["text"]
        assert "q" * 350 in full["text"]
        assert c_sup_cut["id"] > 0
        # Đặt ngân sách nhỏ hơn bản đầy đủ 200 ký tự để cắt nhân vật phụ ngoài điểm nhìn,
        # nhưng vẫn giữ nhân vật main và người điểm nhìn chính.
        tight_budget = len(full["text"]) - 200
        trimmed = build_context_pack(conn, ch["id"], "outline", budget_chars=tight_budget)

        assert "## Nhân vật" in trimmed["text"]
        char_block = trimmed["text"].split("## Nhân vật", 1)[1].split("\n## ", 1)[0]
        assert "Nhân vật Chính Thực Sự" in char_block
        assert "Nhân vật Điểm Nhìn Phụ" in char_block
        assert "Nhân vật Thoáng Qua" not in char_block
        assert "Nhân vật Phụ Bị Cắt" not in char_block
        char_section = next(s for s in trimmed["sections"] if s["section"] == "characters")
        assert char_section["truncated"] is True
        assert char_section["dropped_items"] == 1
    finally:
        conn.close()


def test_p5_6_brief_fallback_joins_open_goals_then_long_goal(tmp_path: Path) -> None:
    """Lối lùi bản 6: wants.what chỉ nối mục tiêu đang mở (rỗng khi không có); voice trống; mảng hồ sơ nguyên văn đi qua render_brief_text."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        c1 = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {"knowledge_voice": "trầm ấm", "inner_nature": "Mục tiêu dài hạn"},
            },
        )
        c2 = create_character(
            conn,
            book_id,
            {
                "name": "Minh",
                "tier": "support",
                "core_json": {"knowledge_voice": "vội vã", "inner_nature": "Mục tiêu lõi Minh"},
            },
        )
        c3 = create_character(conn, book_id, {"name": "Khoa", "tier": "extra"})

        # C1 có mục tiêu active mở ở chương 1, chương 3, và một mục tiêu đã đóng chương 3 (viết chương 4)
        create_character_goal(
            conn,
            c1["id"],
            {"content": "Mục tiêu chương 1", "opened_chapter_number": 1},
        )
        create_character_goal(
            conn,
            c1["id"],
            {"content": "Mục tiêu chương 3", "opened_chapter_number": 3},
        )
        g_closed = create_character_goal(
            conn,
            c1["id"],
            {"content": "Mục tiêu đã xong chương 3", "opened_chapter_number": 2},
        )
        close_character_goal(conn, g_closed["id"], "achieved", 3)

        ch = create_chapter(conn, book_id, "Chương 4", number=4)
        outline = {
            "time_plan": {"gap_days": 1, "certainty": "exact", "note": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Nhà cũ",
                    "time_of_day": "morning",
                    "pov": f"C-{c1['id']}",
                    "present": [f"C-{c1['id']}", f"C-{c2['id']}", f"C-{c3['id']}"],
                    "purpose": "Gặp gỡ",
                    "beats": [],
                }
            ],
            "ends_on": {"kind": "lắng", "text": "Hết cảnh."},
        }
        brief = build_fallback_brief(conn, ch["id"], outline)
        people_by_ref = {p["character"]: p for p in brief["scenes"][0]["people"]}

        assert people_by_ref[f"C-{c1['id']}"]["voice"] == ""
        assert people_by_ref[f"C-{c1['id']}"]["wants"]["what"] == "Mục tiêu chương 3; Mục tiêu chương 1"

        assert people_by_ref[f"C-{c2['id']}"]["voice"] == ""
        assert people_by_ref[f"C-{c2['id']}"]["wants"]["what"] == ""

        assert people_by_ref[f"C-{c3['id']}"]["voice"] == ""
        assert people_by_ref[f"C-{c3['id']}"]["wants"]["what"] == ""
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Mục 10 — Trả lại lần 1: không đóng/sửa lại hàng đã đóng
# ---------------------------------------------------------------------------


def test_p10_close_already_closed_rows_rejected(tmp_path: Path) -> None:
    """Đóng lại hàng đã đóng ở 3 hàm close_* đều báo ValueError và giữ nguyên dữ liệu cũ."""
    conn = open_database(tmp_path / "ledger.db")
    try:
        book_id = create_book(conn, "Sách")["id"]
        c1 = create_character(conn, book_id, {"name": "Lan"})["id"]
        c2 = create_character(conn, book_id, {"name": "Minh"})["id"]

        sr = create_state_row(conn, book_id, {"subject_character_id": c1, "attr_key": "location", "value": "Huế"})
        close_state_row(conn, sr["id"], to_chapter_number=4, valid_to_day=12)
        with pytest.raises(ValueError, match="đã đóng"):
            close_state_row(conn, sr["id"], to_chapter_number=9, valid_to_day=99)
        sr_after = get_state_row(conn, sr["id"])
        assert sr_after is not None
        assert sr_after["to_chapter_number"] == 4
        assert sr_after["valid_to_day"] == 12

        rel = create_relation(conn, book_id, {"from_character_id": c1, "to_character_id": c2, "bond_role": "Bạn"})
        close_relation(conn, rel["id"], to_chapter_number=5, valid_to_day=15)
        with pytest.raises(ValueError, match="đã đóng"):
            close_relation(conn, rel["id"], to_chapter_number=10, valid_to_day=88)
        rel_after = get_relation(conn, rel["id"])
        assert rel_after is not None
        assert rel_after["to_chapter_number"] == 5
        assert rel_after["valid_to_day"] == 15

        cg = create_character_goal(conn, c1, {"content": "Tìm bức thư", "opened_chapter_number": 1})
        close_character_goal(conn, cg["id"], "achieved", closed_chapter_number=3)
        with pytest.raises(ValueError, match="đã đóng"):
            close_character_goal(conn, cg["id"], "failed", closed_chapter_number=9)
        cg_after = get_character_goal(conn, cg["id"])
        assert cg_after is not None
        assert cg_after["status"] == "achieved"
        assert cg_after["closed_chapter_number"] == 3
    finally:
        conn.close()
