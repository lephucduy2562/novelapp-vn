"""Bộ kiểm thử GD7-NV06: sự thật theo dõi, ai biết gì, đường gom i, danh sách chưa biết và lối lùi."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.context_pack import gather_candidates
from app.main import create_app
from app.pipeline import (
    build_brief_prompt,
    build_fallback_brief,
    render_brief_text,
    run_brief,
)
from app.pipeline.brief import build_unknown_list
from app.preset import get_effective_preset, update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    delete_book,
    open_database,
    purge_book,
)
from app.world import (
    VALID_KNOWLEDGE_HOWS,
    VALID_KNOWLEDGE_SOURCES,
    VALID_KNOWLEDGE_STATUSES,
    VALID_KNOWLEDGE_VIAS,
    create_character,
    create_foreshadow,
    create_story_event,
    create_story_fact,
    delete_character,
    delete_story_fact,
    get_knowledge_map,
    list_character_knowledge,
    list_foreshadows,
    list_story_facts,
    purge_character,
    purge_story_fact,
    remove_character_knowledge,
    set_character_knowledge,
    undelete_story_fact,
    update_foreshadow,
    update_story_fact,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent

_TEST_AI_CONFIG: dict[str, Any] = {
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
            "api_key": "sk-mock-sf",
        }
    ],
    "model": [
        {"name": "model-chinh", "provider": "mock", "max_output_tokens": 65536},
    ],
}


def _make_queued_transport(responses: list[dict[str, Any]]):
    recorded: list[dict[str, Any]] = []
    queue = list(responses)

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise AssertionError("Hết câu trả lời trong hàng đợi MockTransport.")
        spec = queue.pop(0)
        content = str(spec.get("content", ""))
        if body.get("stream"):
            chunk = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 30},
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
                "usage": {"prompt_tokens": 50, "completion_tokens": 30},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _seed_approved_plan(
    conn: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
) -> None:
    now = "2026-11-19T12:00:00Z"
    conn.execute(
        "INSERT OR REPLACE INTO chapter_plan "
        "(chapter_id, outline_json, approved_at, created_at) VALUES (?, ?, ?, ?)",
        (chapter_id, json.dumps(outline, ensure_ascii=False), now, now),
    )
    conn.commit()


def _make_scene(
    scene_index: int,
    *,
    pov: str,
    present: list[str],
    beats: list[dict[str, Any]] | None = None,
    location: str = "Nhà",
    time_of_day: str = "morning",
    day_offset: int = 0,
) -> dict[str, Any]:
    return {
        "scene_index": scene_index,
        "location": location,
        "time_of_day": time_of_day,
        "day_offset": day_offset,
        "flashback_day": None,
        "pov": pov,
        "present": present,
        "goal": "Thử nghiệm",
        "beats": beats if beats is not None else [],
        "hanging": "",
    }


def _make_outline(scenes: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "scenes": scenes,
        "ends_on": {"kind": "cliffhanger", "text": "Cảnh khép."},
        "recall_queries": [],
    }


# ---------------------------------------------------------------------------
# a) Nâng cấp 030
# ---------------------------------------------------------------------------


def test_a_migration_030_from_029(tmp_path: Path) -> None:
    """a) DB bản 029 có một nợ -> mở lên 30: đủ bảng mới, story_fact_id trống, integrity ok."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_path = storage_dir / "schema.sql"
    real_mig_dir = storage_dir / "migrations"
    mig_029_dir = tmp_path / "migs_029"
    mig_029_dir.mkdir()
    for mig_path in sorted(real_mig_dir.glob("*.sql")):
        if int(mig_path.name.split("_", 1)[0]) < 30:
            (mig_029_dir / mig_path.name).write_text(
                mig_path.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

    db_file = tmp_path / "v29_old.db"
    raw = sqlite3.connect(str(db_file))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_path.read_text(encoding="utf-8"))
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, mig_029_dir) == 29

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách 029', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    raw.execute(
        "INSERT INTO foreshadow (book_id, content) VALUES (?, 'Nợ cũ từ 029')",
        (book["id"],),
    )
    raw.commit()
    raw.close()

    conn = open_database(db_file)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert {"story_fact", "character_knowledge"}.issubset(tables)

        debts = list_foreshadows(conn, book["id"])
        assert len(debts) == 1
        assert debts[0]["content"] == "Nợ cũ từ 029"
        assert debts[0]["story_fact_id"] is None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# b) Sự thật theo dõi & nối nợ truyện
# ---------------------------------------------------------------------------


def test_b1_story_fact_crud_and_validation_errors(tmp_path: Path) -> None:
    """b1) Tạo/sửa/thùng rác sự thật theo dõi và kiểm tra mọi chữ lỗi P1 bước 2."""
    conn = open_database(tmp_path / "b1_fact.db")
    try:
        book = create_book(conn, "Sách sự thật")
        b_id = int(book["id"])

        sf = create_story_fact(
            conn,
            b_id,
            {
                "label": "  Bức thư nặc danh  ",
                "content": "  Minh là người gửi thư đe dọa.  ",
            },
        )
        assert sf["label"] == "Bức thư nặc danh"
        assert sf["content"] == "Minh là người gửi thư đe dọa."
        assert sf["is_secret"] == 1
        assert sf["author_only"] == 0
        assert sf["common_knowledge"] == 0
        assert sf["parallel_reader_reveal"] == 0
        assert sf["reader_knows_from_chapter_number"] is None
        assert sf["knowledge"] == []

        sf_upd = update_story_fact(
            conn,
            sf["id"],
            {
                "is_secret": False,
                "author_only": True,
                "parallel_reader_reveal": 1,
            },
        )
        assert sf_upd["is_secret"] == 0
        assert sf_upd["author_only"] == 1
        assert sf_upd["parallel_reader_reveal"] == 1

        with pytest.raises(ValueError, match="Trường không hợp lệ trong sự thật: 'key_terms'."):
            create_story_fact(conn, b_id, {"label": "A", "content": "B", "key_terms": ["x"]})
        with pytest.raises(
            ValueError,
            match="Trường không hợp lệ trong sự thật: 'reader_knows_from_chapter_number'.",
        ):
            update_story_fact(conn, sf["id"], {"reader_knows_from_chapter_number": 2})

        for bad_label in (None, "", "   ", 123, "x" * 201):
            with pytest.raises(
                ValueError,
                match=r"Tên gọi của sự thật không được để trống \(tối đa 200 ký tự\)\.",
            ):
                create_story_fact(conn, b_id, {"label": bad_label, "content": "Nội dung"})

        for bad_content in (None, "", "   ", ["a"], "y" * 4001):
            with pytest.raises(
                ValueError,
                match=r"Nội dung sự thật không được để trống \(tối đa 4000 ký tự\)\.",
            ):
                create_story_fact(conn, b_id, {"label": "Nhãn", "content": bad_content})

        for bad_flag in ("true", 2, -1, None):
            with pytest.raises(ValueError, match="Cờ 'is_secret' phải là true hoặc false."):
                create_story_fact(
                    conn,
                    b_id,
                    {"label": "Nhãn", "content": "Nội dung", "is_secret": bad_flag},
                )

        with pytest.raises(LookupError, match="Không tìm thấy sự thật có id=9999."):
            update_story_fact(conn, 9999, {"label": "Mới"})

        with pytest.raises(
            ValueError, match="Chỉ xóa hẳn được sự thật đang ở thùng rác."
        ):
            purge_story_fact(conn, sf["id"])

        delete_story_fact(conn, sf["id"])
        assert list_story_facts(conn, b_id) == []
        assert len(list_story_facts(conn, b_id, include_deleted=True)) == 1
        with pytest.raises(LookupError, match=f"Không tìm thấy sự thật có id={sf['id']}."):
            update_story_fact(conn, sf["id"], {"label": "Sửa trong thùng rác"})

        undelete_story_fact(conn, sf["id"])
        assert len(list_story_facts(conn, b_id)) == 1
    finally:
        conn.close()


def test_b2_story_fact_foreshadow_link_and_cascades(tmp_path: Path) -> None:
    """b2) Nối foreshadow.story_fact_id và xóa hẳn sự thật/nhân vật/sách kéo theo."""
    conn = open_database(tmp_path / "b2_cascade.db")
    try:
        book = create_book(conn, "Sách kéo theo")
        other_book = create_book(conn, "Sách khác")
        b_id = int(book["id"])
        lan = create_character(conn, b_id, {"name": "Lan"})
        minh = create_character(conn, b_id, {"name": "Minh"})

        sf = create_story_fact(
            conn, b_id, {"label": "Bức thư", "content": "Minh gửi thư nặc danh."}
        )
        set_character_knowledge(conn, sf["id"], lan["id"], {"status": "knows"})
        set_character_knowledge(conn, sf["id"], minh["id"], {"status": "suspects"})
        fs = create_foreshadow(
            conn, b_id, {"content": "Nợ bức thư", "story_fact_id": sf["id"]}
        )
        assert fs["story_fact_id"] == sf["id"]

        sf_other = create_story_fact(
            conn, other_book["id"], {"label": "Khác", "content": "Sách khác"}
        )
        with pytest.raises(
            ValueError,
            match=f"Không tìm thấy sự thật có id={sf_other['id']} trong sách này.",
        ):
            update_foreshadow(conn, fs["id"], {"story_fact_id": sf_other["id"]})

        delete_story_fact(conn, sf["id"])
        purge_story_fact(conn, sf["id"])
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM character_knowledge WHERE story_fact_id = ?",
                (sf["id"],),
            ).fetchone()[0]
            == 0
        )
        assert list_foreshadows(conn, b_id)[0]["story_fact_id"] is None

        sf2 = create_story_fact(
            conn, b_id, {"label": "Mật mã", "content": "Mở bằng ngày sinh."}
        )
        set_character_knowledge(conn, sf2["id"], lan["id"], {"status": "knows"})
        set_character_knowledge(conn, sf2["id"], minh["id"], {"status": "suspects"})
        delete_character(conn, lan["id"])
        purge_character(conn, lan["id"])
        rem = list_character_knowledge(conn, sf2["id"])
        assert [r["character_id"] for r in rem] == [minh["id"]]

        delete_book(conn, b_id)
        purge_book(conn, b_id)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# c) Ai biết gì
# ---------------------------------------------------------------------------


def test_c1_character_knowledge_upsert_and_map(tmp_path: Path) -> None:
    """c1) Đặt knows rồi đặt lại suspects giữ created_at, xóa hàng và get_knowledge_map."""
    conn = open_database(tmp_path / "c1_know.db")
    try:
        assert VALID_KNOWLEDGE_STATUSES == frozenset({"knows", "suspects", "believes_false"})
        assert VALID_KNOWLEDGE_HOWS == frozenset({"witnessed", "told", "inferred", "lied_to"})
        assert VALID_KNOWLEDGE_VIAS == frozenset(
            {"in_person", "message", "overheard", "rumor", "trace"}
        )
        assert VALID_KNOWLEDGE_SOURCES == frozenset({"author", "ai"})

        book = create_book(conn, "Sách ai biết")
        b_id = int(book["id"])
        lan = create_character(conn, b_id, {"name": "Lan"})
        minh = create_character(conn, b_id, {"name": "Minh"})
        ev = create_story_event(
            conn, b_id, {"story_day": -3, "content": "Kể chuyện ngoài hiên"}
        )
        sf1 = create_story_fact(conn, b_id, {"label": "Chìa khóa", "content": "Giấu dưới đá"})
        sf_del = create_story_fact(conn, b_id, {"label": "Di chúc", "content": "Đã bị đốt"})
        delete_story_fact(conn, sf_del["id"])

        row1 = set_character_knowledge(
            conn,
            sf1["id"],
            lan["id"],
            {
                "status": "knows",
                "how": "told",
                "via": "in_person",
                "since_day": -3,
                "source_story_event_id": ev["id"],
                "told_by_character_id": minh["id"],
            },
        )
        assert row1["character_name"] == "Lan"
        assert row1["source"] == "author"
        assert row1["since_day"] == -3

        row2 = set_character_knowledge(conn, sf1["id"], lan["id"], {"status": "suspects"})
        assert len(list_character_knowledge(conn, sf1["id"])) == 1
        assert row2["created_at"] == row1["created_at"]
        assert row2["how"] is None
        assert row2["via"] is None
        assert row2["since_day"] is None
        assert row2["source_story_event_id"] is None
        assert row2["told_by_character_id"] is None
        assert row2["belief_text"] == ""

        assert get_knowledge_map(conn, b_id) == {sf1["id"]: {lan["id"]: "suspects"}}

        remove_character_knowledge(conn, sf1["id"], lan["id"])
        assert list_character_knowledge(conn, sf1["id"]) == []
        assert get_knowledge_map(conn, b_id) == {sf1["id"]: {}}
    finally:
        conn.close()


def test_c2_character_knowledge_validation_errors(tmp_path: Path) -> None:
    """c2) Kiểm tra đủ mọi chữ lỗi P2 của character_knowledge."""
    conn = open_database(tmp_path / "c2_err.db")
    try:
        book = create_book(conn, "Sách lỗi ai biết")
        other_book = create_book(conn, "Sách kia")
        b_id = int(book["id"])
        lan = create_character(conn, b_id, {"name": "Lan"})
        minh = create_character(conn, b_id, {"name": "Minh"})
        stranger = create_character(conn, other_book["id"], {"name": "Người lạ"})
        ev_other = create_story_event(
            conn, other_book["id"], {"story_day": 1, "content": "Sự kiện sách kia"}
        )
        sf1 = create_story_fact(conn, b_id, {"label": "Chìa khóa", "content": "Giấu dưới đá"})
        sf2 = create_story_fact(conn, b_id, {"label": "Bản di chúc", "content": "Đã bị đốt"})
        delete_story_fact(conn, sf2["id"])

        with pytest.raises(ValueError, match="Trường không hợp lệ trong hàng ai biết: 'extra'."):
            set_character_knowledge(conn, sf1["id"], lan["id"], {"status": "knows", "extra": 1})
        with pytest.raises(
            ValueError,
            match="Mức biết phải là 'knows', 'suspects' hoặc 'believes_false'.",
        ):
            set_character_knowledge(conn, sf1["id"], lan["id"], {"status": "unknown"})
        with pytest.raises(
            ValueError,
            match="Điều người đó tin phải là chuỗi, tối đa 1000 ký tự.",
        ):
            set_character_knowledge(
                conn,
                sf1["id"],
                lan["id"],
                {"status": "believes_false", "belief_text": "b" * 1001},
            )
        with pytest.raises(
            ValueError, match='Mức "tin sai" cần ghi điều người đó tin.'
        ):
            set_character_knowledge(
                conn, sf1["id"], lan["id"], {"status": "believes_false", "belief_text": "   "}
            )
        with pytest.raises(
            ValueError,
            match="Cách biết phải là 'witnessed', 'told', 'inferred' hoặc 'lied_to'.",
        ):
            set_character_knowledge(
                conn, sf1["id"], lan["id"], {"status": "knows", "how": "magic"}
            )
        with pytest.raises(
            ValueError,
            match="Đường biết phải là 'in_person', 'message', 'overheard', 'rumor' hoặc 'trace'.",
        ):
            set_character_knowledge(
                conn, sf1["id"], lan["id"], {"status": "knows", "via": "telepathy"}
            )
        for bad_day in (True, "3", 1.5):
            with pytest.raises(
                ValueError, match="Ngày truyện phải là số nguyên hoặc để trống."
            ):
                set_character_knowledge(
                    conn, sf1["id"], lan["id"], {"status": "knows", "since_day": bad_day}
                )
        with pytest.raises(
            ValueError,
            match=f"Không tìm thấy sự kiện có id={ev_other['id']} trong sách này.",
        ):
            set_character_knowledge(
                conn,
                sf1["id"],
                lan["id"],
                {"status": "knows", "source_story_event_id": ev_other["id"]},
            )
        with pytest.raises(
            ValueError, match="Người kể phải là một nhân vật khác trong sách này."
        ):
            set_character_knowledge(
                conn,
                sf1["id"],
                lan["id"],
                {"status": "knows", "told_by_character_id": lan["id"]},
            )
        with pytest.raises(
            ValueError, match="Người kể phải là một nhân vật khác trong sách này."
        ):
            set_character_knowledge(
                conn,
                sf1["id"],
                lan["id"],
                {"status": "knows", "told_by_character_id": stranger["id"]},
            )
        with pytest.raises(
            ValueError,
            match=f"Không tìm thấy nhân vật có id={stranger['id']} trong sách này.",
        ):
            set_character_knowledge(conn, sf1["id"], stranger["id"], {"status": "knows"})
        with pytest.raises(
            LookupError, match=f"Không tìm thấy sự thật có id={sf2['id']}."
        ):
            set_character_knowledge(conn, sf2["id"], lan["id"], {"status": "knows"})
        with pytest.raises(LookupError, match="Không tìm thấy sự thật có id=88888."):
            list_character_knowledge(conn, 88888)
        with pytest.raises(
            LookupError, match="Nhân vật này chưa có hàng ai biết cho sự thật này."
        ):
            remove_character_knowledge(conn, sf1["id"], minh["id"])
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# d) Đường gom i
# ---------------------------------------------------------------------------


def test_d1_candidates_path_i_triggers_and_format(tmp_path: Path) -> None:
    """d1) Đường i theo (a) reveals, (b) character_knowledge, (c) nợ; ca âm và items_by_id."""
    conn = open_database(tmp_path / "d1_path_i.db")
    try:
        book = create_book(conn, "Sách đường i")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        lan = create_character(conn, b_id, {"name": "Lan"})
        minh = create_character(conn, b_id, {"name": "Minh"})
        hung = create_character(conn, b_id, {"name": "Hùng"})

        f_rev = create_story_fact(
            conn, b_id, {"label": "Kẻ chủ mưu", "content": "Ông Tư thuê người", "author_only": True}
        )
        f_know = create_story_fact(
            conn, b_id, {"label": "Vết máu", "content": "Máu trên tay áo Minh"}
        )
        set_character_knowledge(
            conn, f_know["id"], lan["id"], {"status": "knows", "how": "witnessed", "since_day": 2}
        )
        set_character_knowledge(
            conn, f_know["id"], minh["id"], {"status": "believes_false", "belief_text": "Là vết sơn đỏ"}
        )
        set_character_knowledge(conn, f_know["id"], hung["id"], {"status": "suspects"})

        f_debt = create_story_fact(
            conn, b_id, {"label": "Chiếc trâm", "content": "Trâm của mẹ Lan"}
        )
        debt = create_foreshadow(
            conn, b_id, {"content": "Nợ chiếc trâm", "story_fact_id": f_debt["id"]}
        )

        # Ca âm: không dính cảnh, và common_knowledge=1
        create_story_fact(
            conn, b_id, {"label": "Chuyện xa xôi", "content": "Không ai trong cảnh biết"}
        )
        f_common = create_story_fact(
            conn,
            b_id,
            {"label": "Mùa lũ", "content": "Năm nào cũng ngập", "common_knowledge": True},
        )
        set_character_knowledge(conn, f_common["id"], lan["id"], {"status": "knows"})

        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{lan['id']}",
                    present=[f"C-{lan['id']}", f"C-{minh['id']}"],
                    beats=[
                        {
                            "reveals": [{"fact_id": f"F-{f_rev['id']}"}, {"fact_id": "F-99999"}],
                            "relies_on": [],
                            "debt_actions": [],
                        }
                    ],
                ),
                _make_scene(
                    2,
                    pov=f"C-{hung['id']}",
                    present=[f"C-{hung['id']}"],
                    beats=[
                        {
                            "reveals": [],
                            "relies_on": [],
                            "debt_actions": [{"debt_id": f"D-{debt['id']}", "action": "mention"}],
                        }
                    ],
                ),
            ]
        )

        preset = get_effective_preset(conn, b_id)
        res = gather_candidates(conn, ch["id"], outline, preset)
        lines_i = res["lines_by_path"]["i"]
        assert len(lines_i) == 3
        assert (
            lines_i[0]
            == f"- [F-{f_rev['id']}] Kẻ chủ mưu (chỉ tác giả): Ông Tư thuê người — cảnh 1 — Lan: không biết; Minh: không biết"
        )
        assert (
            lines_i[1]
            == f'- [F-{f_know["id"]}] Vết máu: Máu trên tay áo Minh — cảnh 1, 2 — Lan: biết (tận mắt, từ ngày 2); Minh: tin sai: "Là vết sơn đỏ"; Hùng: ngờ'
        )
        assert (
            lines_i[2]
            == f"- [F-{f_debt['id']}] Chiếc trâm: Trâm của mẹ Lan — cảnh 2 — Hùng: không biết"
        )
        assert "### Bảng ai biết gì" in res["text"]
        assert res["items_by_id"][f"F-{f_know['id']}"] == {
            "id": f_know["id"],
            "label": "Vết máu",
            "content": "Máu trên tay áo Minh",
            "scene_indices": [1, 2],
        }
    finally:
        conn.close()


def test_d2_candidates_path_i_switch_off_and_no_truncation(tmp_path: Path) -> None:
    """d2) Công tắc tắt -> đường i rỗng; vượt trần total_chars -> cắt đường d, giữ nguyên đường i."""
    conn = open_database(tmp_path / "d2_path_i.db")
    try:
        book = create_book(conn, "Sách cắt trần đường i")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        lan = create_character(conn, b_id, {"name": "Lan"})
        minh = create_character(conn, b_id, {"name": "Minh"})

        sf = create_story_fact(
            conn, b_id, {"label": "Hồ sơ mật", "content": "Nội dung dài " + ("X" * 1100)}
        )
        set_character_knowledge(conn, sf["id"], lan["id"], {"status": "knows"})

        for i in range(15):
            create_story_event(
                conn,
                b_id,
                {
                    "story_day": 1,
                    "content": f"Chuyện chung dài số {i}: " + ("A" * 120),
                    "character_ids": [lan["id"], minh["id"]],
                },
            )

        outline = _make_outline(
            [
                _make_scene(
                    1,
                    pov=f"C-{lan['id']}",
                    present=[f"C-{lan['id']}", f"C-{minh['id']}"],
                )
            ]
        )

        preset = get_effective_preset(conn, b_id)
        res_off = gather_candidates(
            conn, ch["id"], outline, {**preset, "knowledge_tracking_enabled": False}
        )
        assert res_off["lines_by_path"]["i"] == []
        assert "### Bảng ai biết gì" not in res_off["text"]

        res_full = gather_candidates(conn, ch["id"], outline, preset)
        expected_i = list(res_full["lines_by_path"]["i"])
        assert len(expected_i) == 1
        assert len(res_full["lines_by_path"]["d"]) > 0

        update_preset(conn, b_id, {"candidate_caps": {"total_chars": 1000}})
        res_over = gather_candidates(
            conn, ch["id"], outline, get_effective_preset(conn, b_id)
        )
        assert res_over["over_budget"] is True
        assert len(res_over["lines_by_path"]["d"]) < len(res_full["lines_by_path"]["d"])
        assert res_over["lines_by_path"]["i"] == expected_i
        assert "### Bảng ai biết gì" in res_over["text"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# e) Danh sách chưa biết
# ---------------------------------------------------------------------------


def test_e1_build_unknown_list_facts_reveals_and_hiders(tmp_path: Path) -> None:
    """e1) POV chưa biết/knows/suspects/believes_false, author_only, reveals, hiders, common_knowledge."""
    conn = open_database(tmp_path / "e1_unknown.db")
    try:
        book = create_book(conn, "Sách chưa biết e1")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        lan = create_character(conn, b_id, {"name": "Lan"})
        minh = create_character(conn, b_id, {"name": "Minh"})

        f_unknown = create_story_fact(
            conn, b_id, {"label": "Kho báu", "content": "Dưới giếng", "is_secret": True}
        )
        set_character_knowledge(conn, f_unknown["id"], minh["id"], {"status": "knows"})

        f_known = create_story_fact(
            conn, b_id, {"label": "Đã biết", "content": "Lan biết rồi"}
        )
        set_character_knowledge(conn, f_known["id"], lan["id"], {"status": "knows"})

        f_suspect = create_story_fact(
            conn, b_id, {"label": "Mối nghi", "content": "Minh là em ruột", "is_secret": False}
        )
        set_character_knowledge(conn, f_suspect["id"], lan["id"], {"status": "suspects"})
        set_character_knowledge(conn, f_suspect["id"], minh["id"], {"status": "knows"})

        f_false = create_story_fact(
            conn, b_id, {"label": "Lầm tưởng", "content": "Thư giả"}
        )
        set_character_knowledge(
            conn,
            f_false["id"],
            lan["id"],
            {"status": "believes_false", "belief_text": "Thư thật"},
        )

        f_author = create_story_fact(
            conn, b_id, {"label": "Ý định tác giả", "content": "Sẽ phản bội", "author_only": True}
        )
        set_character_knowledge(conn, f_author["id"], lan["id"], {"status": "knows"})

        f_reveal_sc2 = create_story_fact(
            conn, b_id, {"label": "Lộ ở cảnh 2", "content": "Có chìa dự phòng"}
        )

        f_common = create_story_fact(
            conn, b_id, {"label": "Phổ thông", "content": "Ai cũng biết", "common_knowledge": True}
        )

        outline = _make_outline(
            [
                _make_scene(1, pov=f"C-{lan['id']}", present=[f"C-{lan['id']}", f"C-{minh['id']}"]),
                _make_scene(
                    2,
                    pov=f"C-{lan['id']}",
                    present=[f"C-{lan['id']}"],
                    beats=[{"reveals": [{"fact_id": f"F-{f_reveal_sc2['id']}"}], "relies_on": [], "debt_actions": []}],
                ),
                _make_scene(3, pov=f"C-{lan['id']}", present=[f"C-{lan['id']}"]),
            ]
        )

        res = build_unknown_list(conn, ch["id"], outline)
        assert set(res.keys()) == {1, 2, 3}
        sc1_facts = {it["id"]: it for it in res[1] if it["kind"] == "fact"}
        sc2_facts = {it["id"]: it for it in res[2] if it["kind"] == "fact"}
        sc3_facts = {it["id"]: it for it in res[3] if it["kind"] == "fact"}

        assert f_known["id"] not in sc1_facts
        assert f_common["id"] not in sc1_facts
        assert sc1_facts[f_unknown["id"]]["hiders"] == ["Minh"]
        assert sc1_facts[f_suspect["id"]]["hiders"] == []
        assert f_false["id"] in sc1_facts
        assert f_author["id"] in sc1_facts
        assert f_reveal_sc2["id"] in sc1_facts
        assert f_reveal_sc2["id"] not in sc2_facts
        assert f_reveal_sc2["id"] not in sc3_facts
    finally:
        conn.close()


def test_e2_build_unknown_list_debts_and_switch_off(tmp_path: Path) -> None:
    """e2) Nợ chưa payoff có ở mọi cảnh; có payoff không có; công tắc tắt giữ author_only và nợ."""
    conn = open_database(tmp_path / "e2_unknown.db")
    try:
        book = create_book(conn, "Sách chưa biết e2")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        lan = create_character(conn, b_id, {"name": "Lan"})

        create_story_fact(
            conn, b_id, {"label": "Bí mật thường", "content": "Lan chưa biết"}
        )
        f_author = create_story_fact(
            conn, b_id, {"label": "Chỉ tác giả", "content": "Khóa bí mật", "author_only": True}
        )
        d_open = create_foreshadow(conn, b_id, {"content": "Nợ chưa giải", "label": "Chiếc hộp"})
        d_paid = create_foreshadow(conn, b_id, {"content": "Nợ đã giải", "label": "Chén vỡ"})

        outline = _make_outline(
            [
                _make_scene(1, pov=f"C-{lan['id']}", present=[f"C-{lan['id']}"]),
                _make_scene(
                    2,
                    pov=f"C-{lan['id']}",
                    present=[f"C-{lan['id']}"],
                    beats=[
                        {
                            "reveals": [],
                            "relies_on": [],
                            "debt_actions": [{"debt_id": f"D-{d_paid['id']}", "action": "payoff"}],
                        }
                    ],
                ),
            ]
        )

        res = build_unknown_list(conn, ch["id"], outline)
        for sc_idx in (1, 2):
            debts_in_sc = [it for it in res[sc_idx] if it["kind"] == "debt"]
            assert debts_in_sc == [{"kind": "debt", "id": d_open["id"], "label": "Chiếc hộp", "hiders": []}]

        update_preset(conn, b_id, {"knowledge_tracking_enabled": False})
        res_off = build_unknown_list(conn, ch["id"], outline)
        assert res_off[1] == [
            {"kind": "fact", "id": f_author["id"], "label": "Chỉ tác giả", "hiders": []},
            {"kind": "debt", "id": d_open["id"], "label": "Chiếc hộp", "hiders": []},
        ]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# f) Khối 7 đầu vào brief và run_brief không gọi lại
# ---------------------------------------------------------------------------


def test_f1_brief_prompt_block5_and_block7(tmp_path: Path) -> None:
    """f1) build_brief_prompt: (chưa có) khi rỗng, khối 5 & 7 đúng chữ từng loại, nợ 1 dòng cả chương."""
    conn = open_database(tmp_path / "f1_brief.db")
    try:
        book = create_book(conn, "Sách brief f1")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        lan = create_character(conn, b_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, b_id, {"name": "Minh", "tier": "support"})

        outline = _make_outline(
            [
                _make_scene(1, pov=f"C-{lan['id']}", present=[f"C-{lan['id']}", f"C-{minh['id']}"]),
                _make_scene(2, pov=f"C-{lan['id']}", present=[f"C-{lan['id']}"]),
            ]
        )
        _seed_approved_plan(conn, ch["id"], outline)

        prompt_empty = build_brief_prompt(conn, ch["id"], get_effective_preset(conn, b_id))
        assert "### Bảng ai biết gì\n(chưa có)" in prompt_empty
        assert "## Danh sách cấm lộ ở chương này\n(chưa có)" in prompt_empty

        f_sec = create_story_fact(
            conn, b_id, {"label": "Chuyện bức thư", "content": "Minh viết thư nặc danh"}
        )
        set_character_knowledge(conn, f_sec["id"], minh["id"], {"status": "knows"})
        create_story_fact(
            conn, b_id, {"label": "Cú ngoặt cuối", "content": "Sẽ mất trí nhớ", "author_only": True}
        )
        create_foreshadow(conn, b_id, {"content": "Nợ dài", "label": "Vết sẹo"})

        prompt = build_brief_prompt(conn, ch["id"], get_effective_preset(conn, b_id))
        assert "### Bảng ai biết gì\n(chưa có)" not in prompt
        assert "### Bảng ai biết gì\n- [F-" in prompt
        expected_block7 = (
            "## Danh sách cấm lộ ở chương này\n"
            '- Cảnh 1: người điểm nhìn chưa biết sự thật "Chuyện bức thư" — không đưa nội dung của nó vào phần gửi vai viết. Minh đang giấu: chỉ ghi tên gọi ở dòng của người giấu.\n'
            '- Cảnh 1: sự thật "Cú ngoặt cuối" chỉ tác giả biết — không đưa vào phần gửi vai viết.\n'
            '- Cảnh 2: người điểm nhìn chưa biết sự thật "Chuyện bức thư" — không đưa nội dung của nó vào phần gửi vai viết.\n'
            '- Cảnh 2: sự thật "Cú ngoặt cuối" chỉ tác giả biết — không đưa vào phần gửi vai viết.\n'
            '- Cả chương: nợ truyện "Vết sẹo" chưa được giải ở chương này — không đưa lời giải vào phần gửi vai viết.'
        )
        assert expected_block7 in prompt
    finally:
        conn.close()


def test_f2_run_brief_mock_sends_block7_no_retry(tmp_path: Path) -> None:
    """f2) run_brief gửi khối 7 cho AI giả và không gọi lại khi bản giao nhắc tên gọi bí mật."""
    conn = open_database(tmp_path / "f2_run_brief.db")
    try:
        book = create_book(conn, "Sách brief f2")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        lan = create_character(conn, b_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, b_id, {"name": "Minh", "tier": "support"})

        outline = _make_outline(
            [
                _make_scene(1, pov=f"C-{lan['id']}", present=[f"C-{lan['id']}", f"C-{minh['id']}"]),
            ]
        )
        _seed_approved_plan(conn, ch["id"], outline)

        f_sec = create_story_fact(
            conn, b_id, {"label": "Chuyện bức thư", "content": "Minh viết thư nặc danh"}
        )
        set_character_knowledge(conn, f_sec["id"], minh["id"], {"status": "knows"})

        ai_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Nhà",
                    "pov": {"character": f"C-{lan['id']}", "preoccupied_with": ""},
                    "background": "",
                    "people": [
                        {"character": f"C-{lan['id']}", "now": "bình tĩnh"},
                        {
                            "character": f"C-{minh['id']}",
                            "now": "căng thẳng",
                            "knows": "đang giấu chuyện Chuyện bức thư",
                        },
                    ],
                    "callbacks": [],
                    "must": [],
                    "lens": "",
                    "physical": "",
                    "beats_plan": [],
                }
            ],
            "used_ids": [],
        }
        transport, recorded = _make_queued_transport(
            [{"content": json.dumps(ai_brief, ensure_ascii=False)}]
        )
        saved = run_brief(conn, ch["id"], config=_TEST_AI_CONFIG, transport=transport)
        assert len(recorded) == 1
        assert recorded[0]["messages"][0]["role"] == "system"
        sent_text = recorded[0]["messages"][1]["content"]
        assert "Minh đang giấu: chỉ ghi tên gọi ở dòng của người giấu." in sent_text
        assert saved["scenes"][0]["people"][1]["knows"] == "đang giấu chuyện Chuyện bức thư"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# h) Lối lùi dùng bảng ai biết
# ---------------------------------------------------------------------------


def test_h1_brief_fallback_knows_hiding_and_misbelief(tmp_path: Path) -> None:
    """h1) Lối lùi: điểm nhìn knows có content, người khác giấu chỉ có nhãn, tin sai của điểm nhìn."""
    conn = open_database(tmp_path / "h1_fallback.db")
    try:
        book = create_book(conn, "Sách lối lùi 1")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        lan = create_character(conn, b_id, {"name": "Lan"})
        minh = create_character(conn, b_id, {"name": "Minh"})

        f_pov_knows = create_story_fact(
            conn, b_id, {"label": "Áo khoác rách", "content": "Lan tự xé áo"}
        )
        set_character_knowledge(conn, f_pov_knows["id"], lan["id"], {"status": "knows"})

        f_hiding = create_story_fact(
            conn,
            b_id,
            {"label": "Khoản nợ ngầm", "content": "Minh nợ sòng bạc năm mươi triệu", "is_secret": True},
        )
        set_character_knowledge(conn, f_hiding["id"], minh["id"], {"status": "knows"})

        f_no_hide = create_story_fact(
            conn,
            b_id,
            {"label": "Bức ảnh cũ", "content": "Chụp ở Đà Lạt", "is_secret": False},
        )
        set_character_knowledge(conn, f_no_hide["id"], minh["id"], {"status": "knows"})

        f_misbelief = create_story_fact(
            conn, b_id, {"label": "Vụ mất trộm", "content": "Chú Bảo lấy"}
        )
        set_character_knowledge(
            conn,
            f_misbelief["id"],
            lan["id"],
            {"status": "believes_false", "belief_text": "Kẻ lạ mặt đột nhập"},
        )
        set_character_knowledge(
            conn,
            f_misbelief["id"],
            minh["id"],
            {"status": "believes_false", "belief_text": "Lan tự giấu"},
        )

        outline = _make_outline(
            [_make_scene(1, pov=f"C-{lan['id']}", present=[f"C-{lan['id']}", f"C-{minh['id']}"])]
        )
        bf = build_fallback_brief(conn, ch["id"], outline)
        txt = render_brief_text(bf, conn)

        assert "Biết: Áo khoác rách: Lan tự xé áo" in txt
        assert "Tin sai: Kẻ lạ mặt đột nhập" in txt
        assert "Lan tự giấu" not in txt
        assert "Biết: đang giấu chuyện Khoản nợ ngầm" in txt
        assert "Minh nợ sòng bạc năm mươi triệu" not in txt
        assert "Bức ảnh cũ" not in txt
        assert "Chụp ở Đà Lạt" not in txt
    finally:
        conn.close()


def test_h2_brief_fallback_no_hider_and_switch_off(tmp_path: Path) -> None:
    """h2) Lối lùi: không ai giấu thì không có nhãn/nội dung; tắt công tắc thì như cũ."""
    conn = open_database(tmp_path / "h2_fallback.db")
    try:
        book = create_book(conn, "Sách lối lùi 2")
        b_id = int(book["id"])
        ch = create_chapter(conn, b_id, "Chương 1")
        lan = create_character(conn, b_id, {"name": "Lan"})
        minh = create_character(conn, b_id, {"name": "Minh"})

        f_suspect = create_story_fact(
            conn,
            b_id,
            {"label": "Khoản nợ ngầm", "content": "Minh nợ sòng bạc", "is_secret": True},
        )
        set_character_knowledge(conn, f_suspect["id"], minh["id"], {"status": "suspects"})

        outline = _make_outline(
            [_make_scene(1, pov=f"C-{lan['id']}", present=[f"C-{lan['id']}", f"C-{minh['id']}"])]
        )
        bf = build_fallback_brief(conn, ch["id"], outline)
        txt = render_brief_text(bf, conn)
        assert "Khoản nợ ngầm" not in txt
        assert "Minh nợ sòng bạc" not in txt

        set_character_knowledge(conn, f_suspect["id"], lan["id"], {"status": "knows"})
        update_preset(conn, b_id, {"knowledge_tracking_enabled": False})
        bf_off = build_fallback_brief(conn, ch["id"], outline)
        for p in bf_off["scenes"][0]["people"]:
            assert p["knows"] == ""
            assert p["misbelief"] == ""
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# i) HTTP API
# ---------------------------------------------------------------------------


def test_i_story_fact_and_knowledge_api(tmp_path: Path) -> None:
    """i) Đủ mọi đường API story_facts, knowledge và foreshadow.story_fact_id."""
    app = create_app(
        database_path=tmp_path / "api_sf.db",
        config_path=tmp_path / "config.toml",
    )
    with TestClient(app) as client:
        assert client.post("/api/auth/setup", json={"password": "mat-khau-123"}).status_code == 204

        b1 = client.post("/api/books", json={"title": "Sách 1"}).json()["id"]
        b2 = client.post("/api/books", json={"title": "Sách 2"}).json()["id"]
        lan = client.post(f"/api/books/{b1}/characters", json={"name": "Lan"}).json()["id"]
        minh = client.post(f"/api/books/{b1}/characters", json={"name": "Minh"}).json()["id"]

        assert client.get("/api/books/9999/story_facts").status_code == 404
        assert (
            client.post(f"/api/books/{b1}/story_facts", json={"label": "", "content": "X"}).status_code
            == 400
        )

        r_create = client.post(
            f"/api/books/{b1}/story_facts",
            json={"label": "Chìa khóa", "content": "Dưới gốc cây", "is_secret": True},
        )
        assert r_create.status_code == 201
        sf_id = r_create.json()["id"]

        sf_b2 = client.post(
            f"/api/books/{b2}/story_facts",
            json={"label": "Sách 2", "content": "Nội dung 2"},
        ).json()["id"]

        assert len(client.get(f"/api/books/{b1}/story_facts").json()) == 1
        assert client.put(f"/api/story_facts/{sf_id}", json={"author_only": True}).status_code == 200
        assert client.put(f"/api/story_facts/{sf_id}", json={"label": ""}).status_code == 400
        assert client.put("/api/story_facts/9999", json={"label": "A"}).status_code == 404

        assert client.get(f"/api/story_facts/{sf_id}/knowledge").json() == []
        assert client.get("/api/story_facts/9999/knowledge").status_code == 404

        r_k = client.put(
            f"/api/story_facts/{sf_id}/knowledge/{lan}",
            json={"status": "knows", "how": "told", "told_by_character_id": minh, "since_day": 0},
        )
        assert r_k.status_code == 200
        assert r_k.json()["character_name"] == "Lan"
        assert len(client.get(f"/api/story_facts/{sf_id}/knowledge").json()) == 1

        assert (
            client.put(
                f"/api/story_facts/{sf_id}/knowledge/{lan}",
                json={"status": "believes_false", "belief_text": ""},
            ).status_code
            == 400
        )
        assert (
            client.put(
                f"/api/story_facts/{sf_id}/knowledge/{lan}",
                json={"status": "abc"},
            ).status_code
            == 400
        )
        assert (
            client.put(
                f"/api/story_facts/9999/knowledge/{lan}", json={"status": "knows"}
            ).status_code
            == 404
        )
        assert client.delete(f"/api/story_facts/{sf_id}/knowledge/{minh}").status_code == 404
        assert client.delete(f"/api/story_facts/{sf_id}/knowledge/{lan}").status_code == 204
        assert client.get(f"/api/story_facts/{sf_id}/knowledge").json() == []

        fs_id = client.post(
            f"/api/books/{b1}/foreshadows", json={"content": "Nợ thử"}
        ).json()["id"]
        r_fs_ok = client.put(f"/api/foreshadows/{fs_id}", json={"story_fact_id": sf_id})
        assert r_fs_ok.status_code == 200
        assert r_fs_ok.json()["story_fact_id"] == sf_id
        assert (
            client.put(f"/api/foreshadows/{fs_id}", json={"story_fact_id": sf_b2}).status_code
            == 400
        )

        assert client.post(f"/api/story_facts/{sf_id}/purge").status_code == 400
        assert client.delete(f"/api/story_facts/{sf_id}").status_code == 204
        assert client.get(f"/api/books/{b1}/story_facts").json() == []
        assert len(client.get(f"/api/books/{b1}/story_facts?include_deleted=true").json()) == 1
        assert client.post(f"/api/story_facts/{sf_id}/undelete").status_code == 204
        assert len(client.get(f"/api/books/{b1}/story_facts").json()) == 1
        assert client.delete(f"/api/story_facts/{sf_id}").status_code == 204
        assert client.post(f"/api/story_facts/{sf_id}/purge").status_code == 204
        assert client.get(f"/api/books/{b1}/story_facts?include_deleted=true").json() == []
        assert client.delete("/api/story_facts/9999").status_code == 404
        assert client.post("/api/story_facts/9999/undelete").status_code == 404
        assert client.post("/api/story_facts/9999/purge").status_code == 404


# ---------------------------------------------------------------------------
# j) Kiểm tĩnh giao diện
# ---------------------------------------------------------------------------


def _assert_story_fact_script_tags(html_text: str) -> None:
    """Kiểm thẻ <script> thật nạp foreshadows.js < story_facts.js < plot_ledger.js, đủ defer và tham số v."""
    from html.parser import HTMLParser
    from urllib.parse import parse_qs, urlsplit

    class _ScriptTagParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.scripts: list[dict[str, str | None]] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag.lower() == "script":
                self.scripts.append({k.lower(): v for k, v in attrs})

    parser = _ScriptTagParser()
    parser.feed(html_text)
    required_paths = ("js/foreshadows.js", "js/story_facts.js", "js/plot_ledger.js")
    positions: dict[str, int] = {}

    for idx, attrs in enumerate(parser.scripts):
        src = attrs.get("src")
        if not src:
            continue
        parsed = urlsplit(src)
        path = parsed.path
        if path in required_paths:
            assert path not in positions, f"Thẻ script {path} bị nạp trùng"
            assert "defer" in attrs, f"Thẻ script {path} thiếu thuộc tính defer"
            qs = parse_qs(parsed.query)
            assert qs.get("v") and qs["v"][0].strip(), f"Thẻ script {path} thiếu tham số v không rỗng"
            positions[path] = idx

    for path in required_paths:
        assert path in positions, f"Thiếu thẻ script nạp đúng đường dẫn {path}"

    assert positions["js/foreshadows.js"] < positions["js/story_facts.js"], (
        "foreshadows.js phải đứng trước story_facts.js"
    )
    assert positions["js/story_facts.js"] < positions["js/plot_ledger.js"], (
        "story_facts.js phải đứng trước plot_ledger.js"
    )


def test_j_story_fact_ui_static_checks() -> None:
    """j) Đủ chữ UI Sổ cốt truyện Thẻ 4, gọi /story_facts và /knowledge, không innerHTML/.style., index.html nạp script."""
    world_js = (_REPO_ROOT / "web" / "js" / "world.js").read_text(encoding="utf-8")
    plot_ledger_js = (_REPO_ROOT / "web" / "js" / "plot_ledger.js").read_text(encoding="utf-8")
    story_facts_js = (_REPO_ROOT / "web" / "js" / "story_facts.js").read_text(encoding="utf-8")
    index_html = (_REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")

    assert 'id: "plot_ledger"' in world_js
    assert 'label: "Sổ cốt truyện"' in world_js
    assert "renderPlotLedgerSubsection" in world_js
    assert "renderStoryFactsSubsection(" in plot_ledger_js
    _assert_story_fact_script_tags(index_html)

    # Ca âm: phải bắt được thiếu defer, thiếu phiên bản, sai đường dẫn hoặc đảo thứ tự
    bad_html_cases = [
        '<script src="js/foreshadows.js?v=1" defer></script><script src="js/story_facts.js?v=1"></script><script src="js/plot_ledger.js?v=1" defer></script>',
        '<script src="js/foreshadows.js?v=1" defer></script><script src="js/story_facts.js" defer></script><script src="js/plot_ledger.js?v=1" defer></script>',
        '<script src="js/foreshadows.js?v=1" defer></script><script src="js/story_facts.js?v=" defer></script><script src="js/plot_ledger.js?v=1" defer></script>',
        '<script src="js/foreshadows.js?v=1" defer></script><script src="js/story_facts_old.js?v=1" defer></script><script src="js/plot_ledger.js?v=1" defer></script>',
        '<script src="js/story_facts.js?v=1" defer></script><script src="js/foreshadows.js?v=1" defer></script><script src="js/plot_ledger.js?v=1" defer></script>',
        '<script src="js/foreshadows.js?v=1" defer></script><script src="js/plot_ledger.js?v=1" defer></script><script src="js/story_facts.js?v=1" defer></script>',
    ]
    for bad_html in bad_html_cases:
        with pytest.raises(AssertionError):
            _assert_story_fact_script_tags(bad_html)

    required_tokens = [
        'label: "Tên gọi"',
        "Nội dung thật",
        "Bí mật",
        "Chỉ tác giả thấy",
        "Ai cũng biết",
        "Cho người đọc biết trước",
        "Đang giấu hoặc có người hiểu sai",
        "Ai biết",
        "Thêm người",
        "Biết tới đâu",
        "Đặt về Chưa biết",
        'label: "Biết"',
        'label: "Ngờ"',
        "Tin sai",
        "Điều người đó tin",
        "Tận mắt",
        "Được kể",
        "Tự suy ra",
        "Bị lừa",
        "/story_facts",
        "/knowledge",
    ]
    for token in required_tokens:
        assert token in story_facts_js, f"story_facts.js thiếu '{token}'"
    # 8b.8c: câu dặn không lộ nội dung, chú giải mức biết và "Chưa ai biết" nằm ở bảng chữ T3
    ui_text_js = (_REPO_ROOT / "web" / "js" / "ui_text.js").read_text(encoding="utf-8")
    for key, text in (
        ("ab_label", "viết sao cho không lộ nội dung"),
        ("kn_level", "Biết là biết đúng; Ngờ là nghi mà chưa chắc; Tin sai là tin một điều khác sự thật"),
        ("ab_none_know", "Chưa ai biết"),
    ):
        assert f'"{key}"' in story_facts_js, f"story_facts.js không dùng khóa {key}"
        entry = re.search(rf"^    {key}: (.*(?:\n      .*)?)", ui_text_js, re.M)
        assert entry and text in entry.group(1), f"ui_text.js: {key} thiếu {text!r}"

    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
        assert forbidden not in story_facts_js
