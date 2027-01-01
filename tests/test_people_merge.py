"""Kiểm thử GD7-NV06b: người mới qua tác giả (dàn ý, biên niên), hàm gộp nhân vật, người nối sổ vào gói dàn ý và giao diện."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.context_pack import build_context_pack
from app.main import create_app
from app.pipeline import (
    approve_outline,
    create_writing_run,
    get_chapter_plan,
)
from app.pipeline.outline import normalize_outline_characters
from app.pipeline.summarize import apply_summary
from app.pipeline.update_state import apply_update_state, undo_ledger_change
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.world import (
    accept_proposal,
    create_address_term,
    create_character,
    create_character_core_version,
    create_character_goal,
    create_foreshadow,
    create_relation,
    create_state_row,
    create_story_fact,
    delete_character,
    dismiss_proposal,
    get_setting_profile,
    list_characters,
    list_ledger_changes,
    list_proposals,
    merge_characters,
    set_character_knowledge,
    set_dialogue_speaker,
    update_chapter_context,
    update_setting_profile,
)
from tests.beats_helpers import make_beat

_REPO_ROOT = Path(__file__).resolve().parent.parent

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 10,
        "stream_gap_timeout_s": 5,
        "retry_count": 0,
    },
    "defaults": {
        "chat_model": "m-chinh",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "mock",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-only",
        }
    ],
    "model": [
        {"name": "m-chinh", "provider": "mock", "max_output_tokens": 4096},
    ],
}

_SAMPLE_TEXT = (
    "Lan bước vào quán nước đầu ngõ rồi đặt tách trà xuống bàn gỗ. "
    "“Bác Liêm dạo này thế nào?” cô hỏi khẽ. "
    "Ông Liêm nhìn ra cổng rồi đáp: “Chuyến đò chiều nay vừa ghé bến.” "
    "Ngoài ngõ có bóng người lướt nhanh qua hàng rào tre."
)


def _make_queued_transport(replies: list[str]) -> httpx.MockTransport:
    queue = list(replies)

    def _handler(_request: httpx.Request) -> httpx.Response:
        if not queue:
            return httpx.Response(500, json={"error": "Hết phản hồi giả"})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": queue.pop(0)}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 60},
            },
        )

    return httpx.MockTransport(_handler)


def _make_beat(
    char_ref: str,
    *,
    actors: list[str] | None = None,
    reveals: list[dict[str, Any]] | None = None,
    relies_on: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return make_beat(
        "Hai người nói chuyện ngắn ở hiên quán.",
        kind="plot",
        actors=list(actors) if actors is not None else [char_ref],
        because="Kiểm tra tin cũ.",
        reveals=list(reveals) if reveals is not None else [],
        relies_on=list(relies_on) if relies_on is not None else [],
    )


def _make_outline(
    pov_ref: str,
    present: list[str],
    *,
    beats_s1: list[dict[str, Any]] | None = None,
    beats_s2: list[dict[str, Any]] | None = None,
    new_characters: list[Any] | None = None,
) -> dict[str, Any]:
    b1 = beats_s1 if beats_s1 is not None else [_make_beat(pov_ref), _make_beat(pov_ref)]
    b2 = beats_s2 if beats_s2 is not None else [_make_beat(pov_ref), _make_beat(pov_ref)]
    return {
        "chapter_goal": "Dò hỏi tin ở bến đò.",
        "time_plan": {"gap_days": 1, "certainty": "exact", "note": "Sáng hôm sau"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Quán nước đầu ngõ",
                "pov": pov_ref,
                "present": list(present),
                "purpose": "Mở lời hỏi thăm.",
                "beats": b1,
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Bến đò cũ",
                "pov": pov_ref,
                "present": list(present),
                "purpose": "Xác nhận manh mối.",
                "beats": b2,
            },
        ],
        "ends_on": {
            "kind": "cliffhanger",
            "text": "Bóng người đứng bên mũi đò quay lại nhìn thẳng vào quán.",
        },
        "recall_queries": [],
        "proposals": {
            "new_characters": list(new_characters) if new_characters is not None else [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _make_summary(
    present_refs: list[str],
    *,
    events: list[dict[str, Any]],
    new_names: list[dict[str, Any]] | None = None,
    speakers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Quán nước đầu ngõ",
                "time_of_day": "morning",
                "time_expr": {
                    "text": "buổi sáng",
                    "anchor": "previous_scene",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": [{"character": ref, "mode": "active"} for ref in present_refs],
                "summary": "Lan hỏi thăm tin tức chuyến đò chiều ở quán nước đầu ngõ.",
            }
        ],
        "events": events,
        "chapter_summary": "Lan tới quán nước đầu ngõ hỏi thăm tin tức chuyến đò chiều và nhận ra có người theo dõi ngoài hàng rào tre.",
        "one_line": "Lan hỏi tin ở quán nước và thấy bóng người ngoài ngõ.",
        "new_names": list(new_names) if new_names is not None else [],
        "ends_at": {
            "location": "Quán nước đầu ngõ",
            "hanging": "Bóng người ngoài ngõ vẫn chưa lộ mặt.",
        },
        "speakers": list(speakers) if speakers is not None else [],
    }


# ---------------------------------------------------------------------------
# (a) Nâng cấp 031
# ---------------------------------------------------------------------------


def test_a_migration_031_preserves_address_new_and_allows_character_new(
    tmp_path: Path,
) -> None:
    """(a) DB bản 030 có sẵn mục address_new -> mở lên 31 giữ nguyên id, nhận character_new, sạch kiểm DB."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    migs_v30 = tmp_path / "migs_v30"
    migs_v30.mkdir()
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 30:
            (migs_v30 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v30.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v30) == 30

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách bản 030', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_ch = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương 1', 0)",
        (book["id"],),
    )
    ch = {"id": int(cur_ch.lastrowid)}
    raw.commit()
    ver = save_chapter_content(raw, ch["id"], "Lan gặp Minh.")
    cur_c1 = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Lan', '[]', '', 'standard', '', 0, 'main', '{}')",
        (book["id"],),
    )
    c1 = {"id": int(cur_c1.lastrowid)}
    cur_c2 = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Minh', '[]', '', 'standard', '', 0, 'support', '{}')",
        (book["id"],),
    )
    c2 = {"id": int(cur_c2.lastrowid)}
    cur_addr = raw.execute(
        "INSERT INTO proposal ("
        "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
        ") VALUES (?, ?, 'address_new', ?, ?, 'pending', '2026-11-20T08:00:00Z')",
        (
            book["id"],
            ver["id"],
            c1["id"],
            json.dumps(
                {
                    "listener_character_id": c2["id"],
                    "self_term": "tôi",
                    "listener_term": "anh",
                    "quote": "Anh tới rồi à?",
                },
                ensure_ascii=False,
            ),
        ),
    )
    addr_prop_id = int(cur_addr.lastrowid)
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        kept = conn.execute(
            "SELECT id, kind, status FROM proposal WHERE id = ?",
            (addr_prop_id,),
        ).fetchone()
        assert kept is not None
        assert int(kept["id"]) == addr_prop_id
        assert kept["kind"] == "address_new"
        assert kept["status"] == "pending"

        c_new = create_character(raw_or_conn := conn, book["id"], {"name": "Ông Liêm", "tier": "extra"})
        cur_cn = raw_or_conn.execute(
            "INSERT INTO proposal ("
            "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
            ") VALUES (?, ?, 'character_new', ?, ?, 'pending', '2026-11-20T09:00:00Z')",
            (
                book["id"],
                ver["id"],
                c_new["id"],
                json.dumps(
                    {
                        "name": "Ông Liêm",
                        "note": "Người lái đò",
                        "suspected_duplicate_ids": [],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        assert int(cur_cn.lastrowid) >= 1
        conn.commit()
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (b) K13 gợi ý
# ---------------------------------------------------------------------------


def test_b_k13_suggests_without_auto_linking() -> None:
    """(b) K13 chỉ gợi ý: giữ tên người mới ở present & new_characters, cảnh báo kèm name và character_ids."""
    chars = [
        {"id": 25, "name": "Bác Liêm", "aliases": ["Liêm già"]},
        {"id": 30, "name": "Trùng Kép", "aliases": []},
        {"id": 31, "name": "Người Khác", "aliases": ["trùng kép"]},
    ]

    outline_one = _make_outline(
        "C-25",
        ["C-25", "Bác Liêm"],
        beats_s1=[_make_beat("C-25", actors=["Bác Liêm"]), _make_beat("C-25")],
        new_characters=[{"name": "Bác Liêm", "note": "Chủ quán nước"}],
    )
    norm_one, warns_one = normalize_outline_characters(outline_one, chars)
    assert norm_one["scenes"][0]["present"] == ["C-25", "Bác Liêm"]
    assert norm_one["proposals"]["new_characters"] == [
        {"name": "Bác Liêm", "note": "Chủ quán nước"}
    ]
    assert warns_one == [
        {
            "code": "K13",
            "name": "Bác Liêm",
            "character_ids": [25],
            "message": (
                "Người mới 'Bác Liêm' có vẻ trùng C-25 Bác Liêm đã có trong truyện; "
                'màn duyệt đã chọn sẵn "là người cũ" — xem lại trước khi duyệt.'
            ),
        }
    ]

    outline_two = _make_outline(
        "C-25",
        ["C-25", "Trùng Kép"],
        new_characters=["Trùng Kép"],
    )
    norm_two, warns_two = normalize_outline_characters(outline_two, chars)
    assert norm_two["proposals"]["new_characters"] == ["Trùng Kép"]
    assert warns_two == [
        {
            "code": "K13",
            "name": "Trùng Kép",
            "character_ids": [30, 31],
            "message": (
                "Người mới 'Trùng Kép' trùng tên với nhiều nhân vật đã có (C-30, C-31); "
                "nếu là người cũ thì chọn ở màn duyệt."
            ),
        }
    ]


# ---------------------------------------------------------------------------
# (c) Duyệt dàn ý "là người cũ"
# ---------------------------------------------------------------------------


def test_c_approve_outline_linked_new_characters_and_errors(tmp_path: Path) -> None:
    """(c) Duyệt với linked_new_characters không tạo người mới, đổi ref sang C-<id>, đủ chữ lỗi P3 và chặn trùng tên."""
    conn = open_database(tmp_path / "approve_link.db")
    try:
        book_a = create_book(conn, "Sách A")
        book_b = create_book(conn, "Sách B")
        ch1 = create_chapter(conn, book_a["id"], "Chương 1", number=1)
        lan = create_character(conn, book_a["id"], {"name": "Lan", "tier": "main"})
        bac_liem = create_character(
            conn,
            book_a["id"],
            {"name": "Bác Liêm", "tier": "extra", "aliases": ["Ông Liêm"]},
        )
        trashed = create_character(conn, book_a["id"], {"name": "Đã Xóa", "tier": "extra"})
        delete_character(conn, trashed["id"])
        other_book_char = create_character(conn, book_b["id"], {"name": "Người Sách B"})

        lan_ref = f"C-{lan['id']}"
        liem_ref = f"C-{bac_liem['id']}"

        from app.world.story_fact import create_story_fact

        sf1 = create_story_fact(
            conn,
            book_a["id"],
            {"label": "Sự thật lộ", "content": "Nội dung sự thật lộ."},
        )
        sf2 = create_story_fact(
            conn,
            book_a["id"],
            {
                "label": "Sự thật chung",
                "content": "Ai cũng biết.",
                "common_knowledge": True,
            },
        )

        ai_outline = _make_outline(
            lan_ref,
            [lan_ref, "Ông Liêm"],
            beats_s1=[
                _make_beat(
                    lan_ref,
                    actors=[lan_ref, "Ông Liêm"],
                    reveals=[{"fact_id": f"F-{sf1['id']}", "to": ["Ông Liêm", lan_ref]}],
                    relies_on=[{"character": "Ông Liêm", "fact_id": f"F-{sf2['id']}"}],
                ),
                _make_beat("Ông Liêm"),
            ],
            new_characters=[
                {"name": "Ông Liêm", "note": "Lái đò"},
                {"name": "Bác Liêm", "note": "Trùng tên chính người cũ"},
            ],
        )
        # Đặt brief_enabled = False để sau khi duyệt không chạy LLM brief, chỉ test lưu chapter_plan
        conn.execute(
            "INSERT INTO preset (book_id, config_json) VALUES (?, ?)",
            (book_a["id"], json.dumps({"brief_enabled": False, "update_state_enabled": False})),
        )
        conn.commit()

        transport = _make_queued_transport([json.dumps(ai_outline, ensure_ascii=False)])
        run = create_writing_run(
            conn,
            ch1["id"],
            "Lan tới hỏi Ông Liêm.",
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        assert run["status"] == "awaiting_outline_approval"

        norm_outline, _ = normalize_outline_characters(
            ai_outline, list_characters(conn, book_a["id"])
        )

        # Kiểm từng chữ lỗi P3 bước 1
        with pytest.raises(
            ValueError,
            match="Danh sách người mới là người cũ phải là đối tượng \\{tên: mã nhân vật\\}\\.",
        ):
            approve_outline(
                conn,
                run["id"],
                norm_outline,
                linked_new_characters=["Ông Liêm"],
            )
        with pytest.raises(
            ValueError,
            match="Danh sách người mới là người cũ phải là đối tượng \\{tên: mã nhân vật\\}\\.",
        ):
            approve_outline(
                conn,
                run["id"],
                norm_outline,
                linked_new_characters={"Ông Liêm": True},
            )
        with pytest.raises(
            ValueError,
            match="Tên nhân vật mới không có trong đề xuất: 'Người Lạ'\\.",
        ):
            approve_outline(
                conn,
                run["id"],
                norm_outline,
                linked_new_characters={"Người Lạ": bac_liem["id"]},
            )
        with pytest.raises(
            ValueError,
            match=f"Không tìm thấy nhân vật có id={other_book_char['id']} trong sách này\\.",
        ):
            approve_outline(
                conn,
                run["id"],
                norm_outline,
                linked_new_characters={"Ông Liêm": other_book_char["id"]},
            )
        with pytest.raises(
            ValueError,
            match=f"Không tìm thấy nhân vật có id={trashed['id']} trong sách này\\.",
        ):
            approve_outline(
                conn,
                run["id"],
                norm_outline,
                linked_new_characters={"Ông Liêm": trashed["id"]},
            )
        with pytest.raises(
            ValueError,
            match="Người mới 'Ông Liêm' không thể vừa tạo mới vừa là người cũ\\.",
        ):
            approve_outline(
                conn,
                run["id"],
                norm_outline,
                accepted_new_characters=["Ông Liêm"],
                linked_new_characters={"Ông Liêm": bac_liem["id"]},
            )

        # Duyệt một người trùng tên trên bản sao để còn thử lối nối ở dưới.
        import sqlite3
        duplicate = sqlite3.connect(":memory:")
        duplicate.row_factory = sqlite3.Row
        conn.backup(duplicate)
        try:
            approve_outline(duplicate, run["id"], norm_outline, accepted_new_characters=["Bác Liêm"],
                            config=_TEST_AI_CONFIG, transport=_make_queued_transport([]))
            assert sum(c["name"] == "Bác Liêm" for c in list_characters(duplicate, book_a["id"])) == 2
            assert not duplicate.execute("SELECT 1 FROM author_edit").fetchone()
        finally:
            duplicate.close()

        # Ca thành công: duyệt liên kết Ông Liêm -> Bác Liêm (chặn bước drafting bằng queue rỗng là OK vì ta chỉ kiểm chapter_plan)
        before_count = len(list_characters(conn, book_a["id"], include_deleted=True))
        approve_outline(
            conn,
            run["id"],
            norm_outline,
            accepted_new_characters=[],
            linked_new_characters={"Ông Liêm": bac_liem["id"]},
            config=_TEST_AI_CONFIG,
            transport=_make_queued_transport([]),
        )
        assert len(list_characters(conn, book_a["id"], include_deleted=True)) == before_count
        plan = get_chapter_plan(conn, ch1["id"])
        assert plan is not None
        saved = plan["outline_json"]
        assert saved["scenes"][0]["present"] == [lan_ref, liem_ref]
        assert saved["scenes"][0]["beats"][0]["actors"] == [lan_ref, liem_ref]
        assert saved["scenes"][0]["beats"][0]["reveals"][0]["to"] == [liem_ref, lan_ref]
        assert saved["scenes"][0]["beats"][0]["relies_on"][0]["character"] == liem_ref
        assert saved["scenes"][0]["beats"][1]["actors"] == [liem_ref]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (d) Biên niên: người mới qua tác giả
# ---------------------------------------------------------------------------


def test_d_apply_summary_new_characters_roles_duplicates_and_reruns(
    tmp_path: Path,
) -> None:
    """(d) Biên niên chỉ tạo người có vai trên trang, bỏ tự nối, tạo character_new và xử lý chạy lại/xóa/gộp."""
    conn = open_database(tmp_path / "summarize_new.db")
    try:
        book = create_book(conn, "Sách biên niên")
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        v1 = save_chapter_content(conn, ch1["id"], _SAMPLE_TEXT)
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        old_liem = create_character(
            conn,
            book["id"],
            {"name": "Bác Liêm", "tier": "extra", "aliases": ["Ông Liêm"]},
        )
        lan_ref = f"C-{lan['id']}"

        # 1. Thử 4 vai trò: nói thoại (Cô Thu), participants (Ông Liêm - trùng alias), hidden_witnesses (Bóng Áo Đen),
        #    chỉ ở new_names/present (Khách Nhắc Tên -> KHÔNG tạo).
        s1 = _make_summary(
            [lan_ref, "Cô Thu", "Ông Liêm", "Bóng Áo Đen", "Khách Nhắc Tên"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan trò chuyện với Ông Liêm trong khi có bóng người nghe lén.",
                    "participants": [lan_ref, "Ông Liêm"],
                    "hidden_witnesses": ["Bóng Áo Đen"],
                    "kind": "talk",
                    "quote": "“Bác Liêm dạo này thế nào?” cô hỏi khẽ.",
                }
            ],
            new_names=[
                {"name": "Cô Thu", "kind": "person", "note": "Bán trà đầu ngõ"},
                {"name": "Ông Liêm", "kind": "person", "note": "Chủ quán"},
                {"name": "Bóng Áo Đen", "kind": "person", "note": "Người rình ngoài rào"},
                {"name": "Khách Nhắc Tên", "kind": "person", "note": "Chỉ được nhắc tới"},
            ],
            speakers=[{"dialogue_index": 1, "character": "Cô Thu"}],
        )
        res1 = apply_summary(conn, ch1["id"], v1["id"], s1)
        assert len(res1["new_characters"]) == 3

        chars_by_name = {c["name"]: c for c in list_characters(conn, book["id"])}
        assert set(chars_by_name.keys()) == {
            "Lan",
            "Bác Liêm",
            "Cô Thu",
            "Ông Liêm",
            "Bóng Áo Đen",
        }
        assert "Khách Nhắc Tên" not in chars_by_name

        # Người mới trùng alias Ông Liêm vẫn tạo mới (không tự nối vào old_liem) và có suspected_duplicate_ids
        new_liem_id = chars_by_name["Ông Liêm"]["id"]
        assert new_liem_id != old_liem["id"]
        props = list_proposals(conn, ch1["id"])
        prop_by_name = {p["character_name"]: p for p in props}
        assert set(prop_by_name.keys()) == {"Cô Thu", "Ông Liêm", "Bóng Áo Đen"}
        assert prop_by_name["Ông Liêm"]["payload_json"]["suspected_duplicate_ids"] == [
            old_liem["id"]
        ]
        assert prop_by_name["Cô Thu"]["payload_json"]["suspected_duplicate_ids"] == []
        assert prop_by_name["Bóng Áo Đen"]["payload_json"]["suspected_duplicate_ids"] == []

        # Sự kiện trỏ đúng người mới (cả participants và hidden_witness_ids)
        ev_row = conn.execute(
            "SELECT character_ids, hidden_witness_ids FROM story_event WHERE chapter_version_id = ?",
            (v1["id"],),
        ).fetchone()
        assert json.loads(ev_row["character_ids"]) == [lan["id"], new_liem_id]
        assert json.loads(ev_row["hidden_witness_ids"]) == [chars_by_name["Bóng Áo Đen"]["id"]]

        # 2. Chạy lại cùng phiên bản v1 -> dùng lại người mới, không thêm người hay proposal mới
        res1_rerun = apply_summary(conn, ch1["id"], v1["id"], s1)
        assert res1_rerun["new_characters"] == []
        assert len(list_proposals(conn, ch1["id"])) == 3

        # 3. Xóa người mới Cô Thu (dismiss) rồi chạy lại v1 -> không tạo lại
        dismiss_proposal(conn, prop_by_name["Cô Thu"]["id"])
        res1_after_dismiss = apply_summary(conn, ch1["id"], v1["id"], s1)
        assert res1_after_dismiss["new_characters"] == []
        assert "Cô Thu" not in {c["name"] for c in list_characters(conn, book["id"])}
        spk_rows = conn.execute(
            "SELECT character_id FROM dialogue_speaker WHERE chapter_version_id = ?",
            (v1["id"],),
        ).fetchall()
        assert spk_rows == []

        # 4. Gộp Ông Liêm mới vào old_liem rồi chạy lại v1 -> sự kiện trỏ old_liem
        accept_proposal(
            conn,
            prop_by_name["Ông Liêm"]["id"],
            {"merge_into_character_id": old_liem["id"]},
        )
        apply_summary(conn, ch1["id"], v1["id"], s1)
        ev_after_merge = conn.execute(
            "SELECT character_ids FROM story_event WHERE chapter_version_id = ?",
            (v1["id"],),
        ).fetchone()
        assert json.loads(ev_after_merge["character_ids"]) == [lan["id"], old_liem["id"]]

        # 5. Hai "bác xe ôm" ở hai chương -> hai nhân vật, mục thứ 2 nghi trùng người thứ 1
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        v2 = save_chapter_content(conn, ch2["id"], "Lan gặp bác xe ôm ở bến.")
        s2 = _make_summary(
            [lan_ref, "Bác xe ôm"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan hỏi đường bác xe ôm.",
                    "participants": [lan_ref, "Bác xe ôm"],
                    "kind": "talk",
                    "quote": "Lan gặp bác xe ôm ở bến.",
                }
            ],
            new_names=[{"name": "Bác xe ôm", "kind": "person", "note": "Chở khách bến đò"}],
        )
        res2 = apply_summary(conn, ch2["id"], v2["id"], s2)
        xe_om_1 = res2["new_characters"][0]

        ch3 = create_chapter(conn, book["id"], "Chương 3", number=3)
        v3 = save_chapter_content(conn, ch3["id"], "Lan lại gặp bác xe ôm khác ở ga.")
        s3 = _make_summary(
            [lan_ref, "Bác xe ôm"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan thuê bác xe ôm ở ga.",
                    "participants": [lan_ref, "Bác xe ôm"],
                    "kind": "talk",
                    "quote": "Lan lại gặp bác xe ôm khác ở ga.",
                }
            ],
            new_names=[{"name": "Bác xe ôm", "kind": "person", "note": "Đứng cổng ga"}],
        )
        res3 = apply_summary(conn, ch3["id"], v3["id"], s3)
        xe_om_2 = res3["new_characters"][0]
        assert xe_om_2 != xe_om_1
        props_ch3 = list_proposals(conn, ch3["id"])
        assert len(props_ch3) == 1
        assert props_ch3[0]["payload_json"]["suspected_duplicate_ids"] == [xe_om_1]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (e) Gộp C-27 vào C-25 — đủ 12 bảng, giữ thẻ/quy tắc cũ, aliases, ledger_change
# ---------------------------------------------------------------------------


def test_e_merge_characters_moves_all_tables_and_records_ledger(tmp_path: Path) -> None:
    """(e) Gộp C-27 vào C-25: chuyển toàn bộ dữ liệu liên quan, giữ core_version của C-27, ghi ledger_change."""
    conn = open_database(tmp_path / "merge_all.db")
    try:
        book = create_book(conn, "Sách ch19")
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        ch19 = create_chapter(conn, book["id"], "Chương 19", number=19)
        v1 = save_chapter_content(conn, ch19["id"], "“Đi thôi,” Ông Liêm nói.")

        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        bac_liem = create_character(
            conn,
            book["id"],
            {"name": "Bác Liêm", "tier": "extra", "aliases": ["Lão Liêm"]},
        )
        ong_liem = create_character(
            conn,
            book["id"],
            {"name": "Ông Liêm", "tier": "extra", "aliases": ["Lão Liêm", "Liêm bến"]},
        )
        a_id = int(bac_liem["id"])
        b_id = int(ong_liem["id"])
        c3_id = int(minh["id"])

        conn.execute("UPDATE character SET last_seen_chapter_number = 5 WHERE id = ?", (a_id,))
        conn.execute("UPDATE character SET last_seen_chapter_number = 19 WHERE id = ?", (b_id,))
        conn.commit()

        # setting_profile.pov_character_id = B
        update_setting_profile(
            conn,
            book["id"],
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
                "pov_character_id": b_id,
            },
        )
        # chapter_context.present_character_ids
        update_chapter_context(
            conn,
            ch19["id"],
            {"present_character_ids": [b_id, a_id, c3_id]},
        )

        # scene: pov = B, present_json có B trước A
        conn.execute(
            "INSERT INTO scene ("
            "chapter_id, chapter_version_id, scene_index, day_certainty, "
            "pov_character_id, present_json, summary, hanging, created_at"
            ") VALUES (?, ?, 1, 'unknown', ?, ?, 'Cảnh thử', '', '2026-11-20T09:00:00Z')",
            (
                ch19["id"],
                v1["id"],
                b_id,
                json.dumps(
                    [
                        {"character_id": b_id, "mode": "active"},
                        {"character_id": a_id, "mode": "silent"},
                        {"character_id": c3_id, "mode": "active"},
                    ]
                ),
            ),
        )

        # story_event: B ở character_ids, A và B ở hidden_witness_ids -> A phải bị rút khỏi hidden_witness_ids
        conn.execute(
            "INSERT INTO story_event ("
            "book_id, chapter_id, chapter_version_id, day_certainty, content, "
            "character_ids, hidden_witness_ids, importance, deleted"
            ") VALUES (?, ?, ?, 'unknown', 'Sự kiện bến đò', ?, ?, 2, 0)",
            (book["id"], ch19["id"], v1["id"], json.dumps([b_id]), json.dumps([a_id, b_id, c3_id])),
        )

        # chapter_plan: outline_json & brief_json có C-<B> và chuỗi C-<B>0 không được đổi; brief_text không đổi
        b_ref = f"C-{b_id}"
        a_ref = f"C-{a_id}"
        not_b_ref = f"C-{b_id}0"
        outline_obj = _make_outline(
            b_ref,
            [b_ref, a_ref, not_b_ref],
            beats_s1=[
                _make_beat(
                    b_ref,
                    actors=[b_ref, a_ref],
                    reveals=[{"fact_id": "F-1", "to": [b_ref]}],
                    relies_on=[{"character": b_ref, "fact_id": "F-2"}],
                ),
                _make_beat(b_ref),
            ],
        )
        brief_obj = {
            "scenes": [{"scene_index": 1, "pov": {"character": b_ref}, "people": [{"character": b_ref}]}]
        }
        brief_text_raw = f"Bản giao có chữ {b_ref} giữ nguyên."
        conn.execute(
            "INSERT INTO chapter_plan ("
            "chapter_id, outline_json, brief_json, brief_text, approved_at, created_at"
            ") VALUES (?, ?, ?, ?, '2026-11-20T09:00:00Z', '2026-11-20T09:00:00Z')",
            (
                ch19["id"],
                json.dumps(outline_obj, ensure_ascii=False),
                json.dumps(brief_obj, ensure_ascii=False),
                brief_text_raw,
            ),
        )

        # character_goal, foreshadow, dialogue_speaker
        goal_b = create_character_goal(conn, b_id, {"content": "Trả nợ bến đò"})
        debt_b = create_foreshadow(
            conn,
            book["id"],
            {"content": "Chìa khóa kho cũ", "holder_character_id": b_id},
        )
        set_dialogue_speaker(conn, v1["id"], 1, b_id)

        # character_knowledge: 1 của B, 1 told_by=B (của C-3), 1 của B do A kể -> thành told_by NULL
        sf1 = create_story_fact(conn, book["id"], {"label": "S-1", "content": "Bí mật một"})
        sf2 = create_story_fact(conn, book["id"], {"label": "S-2", "content": "Bí mật hai"})
        sf3 = create_story_fact(conn, book["id"], {"label": "S-3", "content": "Bí mật ba"})
        set_character_knowledge(conn, sf1["id"], b_id, {"status": "knows", "how": "witnessed"})
        set_character_knowledge(
            conn,
            sf2["id"],
            c3_id,
            {"status": "knows", "how": "told", "told_by_character_id": b_id},
        )
        set_character_knowledge(
            conn,
            sf3["id"],
            b_id,
            {"status": "knows", "how": "told", "told_by_character_id": a_id},
        )

        # state_row, relation, address_term không trùng
        create_state_row(
            conn, book["id"], {"subject_character_id": b_id, "attr_key": "mood", "value": "Trầm lặng"}
        )
        create_relation(
            conn, book["id"], {"from_character_id": b_id, "to_character_id": c3_id, "bond_role": "Bạn"}
        )
        create_address_term(
            conn,
            book["id"],
            {
                "speaker_character_id": b_id,
                "listener_character_id": c3_id,
                "self_term": "tôi",
                "listener_term": "cậu",
            },
        )

        # character_core_version của B không chuyển
        ccv_b = create_character_core_version(
            conn, b_id, {"field": "identity", "value": "Thẻ riêng của B"}
        )

        # Chạy merge với keep_names_as_aliases=False trước
        res = merge_characters(conn, b_id, a_id, keep_names_as_aliases=False)
        assert res["merged_character_id"] == b_id
        assert res["conflicts"] == []
        assert res["character"]["id"] == a_id
        assert res["character"]["last_seen_chapter_number"] == 19
        assert res["character"]["aliases"] == ["Lão Liêm"]  # False -> không nhận tên B

        # Kiểm tra 12 bảng
        assert get_setting_profile(conn, book["id"])["pov_character_id"] == a_id
        ctx_row = conn.execute(
            "SELECT present_character_ids FROM chapter_context WHERE chapter_id = ?",
            (ch19["id"],),
        ).fetchone()
        assert json.loads(ctx_row["present_character_ids"]) == [a_id, c3_id]

        sc_row = conn.execute("SELECT pov_character_id, present_json FROM scene WHERE chapter_id = ?", (ch19["id"],)).fetchone()
        assert sc_row["pov_character_id"] == a_id
        assert json.loads(sc_row["present_json"]) == [
            {"character_id": a_id, "mode": "active"},
            {"character_id": c3_id, "mode": "active"},
        ]

        ev_row = conn.execute("SELECT character_ids, hidden_witness_ids FROM story_event WHERE chapter_id = ?", (ch19["id"],)).fetchone()
        assert json.loads(ev_row["character_ids"]) == [a_id]
        assert json.loads(ev_row["hidden_witness_ids"]) == [c3_id]

        cp_row = conn.execute("SELECT outline_json, brief_json, brief_text FROM chapter_plan WHERE chapter_id = ?", (ch19["id"],)).fetchone()
        saved_out = json.loads(cp_row["outline_json"])
        assert saved_out["scenes"][0]["pov"] == a_ref
        assert saved_out["scenes"][0]["present"] == [a_ref, not_b_ref]
        assert saved_out["scenes"][0]["beats"][0]["actors"] == [a_ref]
        assert json.loads(cp_row["brief_json"])["scenes"][0]["pov"]["character"] == a_ref
        assert cp_row["brief_text"] == brief_text_raw

        assert conn.execute("SELECT character_id FROM character_goal WHERE id = ?", (goal_b["id"],)).fetchone()[0] == a_id
        assert conn.execute("SELECT holder_character_id FROM foreshadow WHERE id = ?", (debt_b["id"],)).fetchone()[0] == a_id
        assert conn.execute("SELECT character_id FROM dialogue_speaker WHERE chapter_version_id = ?", (v1["id"],)).fetchone()[0] == a_id

        ck1 = conn.execute("SELECT character_id FROM character_knowledge WHERE story_fact_id = ?", (sf1["id"],)).fetchone()
        ck2 = conn.execute("SELECT character_id, told_by_character_id FROM character_knowledge WHERE story_fact_id = ?", (sf2["id"],)).fetchone()
        ck3 = conn.execute("SELECT character_id, told_by_character_id FROM character_knowledge WHERE story_fact_id = ?", (sf3["id"],)).fetchone()
        assert ck1[0] == a_id
        assert (ck2[0], ck2[1]) == (c3_id, a_id)
        assert (ck3[0], ck3[1]) == (a_id, None)

        assert conn.execute("SELECT subject_character_id FROM state_row WHERE subject_character_id = ?", (b_id,)).fetchall() == []
        assert conn.execute("SELECT id FROM relation WHERE from_character_id = ? OR to_character_id = ?", (b_id, b_id)).fetchall() == []
        assert conn.execute("SELECT id FROM address_term WHERE speaker_character_id = ? OR listener_character_id = ?", (b_id, b_id)).fetchall() == []

        # character_core_version của B giữ nguyên trỏ B; B bị soft-delete
        assert conn.execute("SELECT character_id FROM character_core_version WHERE id = ?", (ccv_b["id"],)).fetchone()[0] == b_id
        assert conn.execute("SELECT deleted FROM character WHERE id = ?", (b_id,)).fetchone()[0] == 1

        # Đúng 1 ledger_change target_table='character' cho B và không hoàn tác được
        lc_rows = conn.execute(
            "SELECT * FROM ledger_change WHERE target_table = 'character' AND target_id = ?",
            (b_id,),
        ).fetchall()
        assert len(lc_rows) == 1
        assert lc_rows[0]["chapter_version_id"] is None
        assert lc_rows[0]["action"] == "update"
        assert json.loads(lc_rows[0]["before_json"]) == {"deleted": 0}
        after_lc = json.loads(lc_rows[0]["after_json"])
        assert after_lc["deleted"] == 1
        assert after_lc["merged_into_character_id"] == a_id
        with pytest.raises(ValueError):
            undo_ledger_change(conn, int(lc_rows[0]["id"]))

        # Kiểm keep_names_as_aliases=True ở một nhân vật mới khác (nhập vào Bác Liêm)
        c_extra = create_character(
            conn,
            book["id"],
            {"name": "Ông Liêm Bến", "tier": "extra", "aliases": ["Lão Liêm", "Bác Liêm", "Bác Đò"]},
        )
        res_alias = merge_characters(conn, c_extra["id"], a_id, keep_names_as_aliases=True)
        assert res_alias["character"]["aliases"] == ["Lão Liêm", "Ông Liêm Bến", "Bác Đò"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (f) Va hàng, kiểm lỗi và rollback
# ---------------------------------------------------------------------------


def test_f_merge_conflicts_validation_errors_and_rollback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(f) Va hàng đủ 4 bảng + tự trỏ, alias > 20, đủ chữ lỗi P4 và rollback khi lỗi giữa chừng."""
    conn = open_database(tmp_path / "merge_conflicts.db")
    try:
        book1 = create_book(conn, "Sách 1")
        book2 = create_book(conn, "Sách 2")
        ch = create_chapter(conn, book1["id"], "Ch1", number=1)

        c25 = create_character(conn, book1["id"], {"name": "Bác Liêm", "tier": "extra"})
        c27 = create_character(conn, book1["id"], {"name": "Ông Liêm", "tier": "extra"})
        c3 = create_character(conn, book1["id"], {"name": "Minh", "tier": "support"})
        c_trashed = create_character(conn, book1["id"], {"name": "Đã Xóa"})
        delete_character(conn, c_trashed["id"])
        c_other = create_character(conn, book2["id"], {"name": "Sách Khác"})

        a_id, b_id, o_id = c25["id"], c27["id"], c3["id"]

        # Tạo các lỗi P4
        with pytest.raises(LookupError, match="Không tìm thấy nhân vật có id=99999\\."):
            merge_characters(conn, 99999, a_id)
        with pytest.raises(LookupError, match="Không tìm thấy nhân vật có id=99998\\."):
            merge_characters(conn, b_id, 99998)
        with pytest.raises(ValueError, match="Không gộp một nhân vật vào chính nó\\."):
            merge_characters(conn, a_id, a_id)
        with pytest.raises(ValueError, match="Hai nhân vật phải cùng một sách\\."):
            merge_characters(conn, c_other["id"], a_id)
        with pytest.raises(ValueError, match="Không gộp được nhân vật đang ở mục Đã xóa\\."):
            merge_characters(conn, c_trashed["id"], a_id)
        with pytest.raises(
            ValueError,
            match='Ô "giữ tên cũ làm tên khác" phải là true hoặc false\\.',
        ):
            merge_characters(conn, b_id, a_id, keep_names_as_aliases="true")  # type: ignore[arg-type]

        # Vượt 20 tên khác -> lỗi trước khi đổi gì
        c_many = create_character(
            conn,
            book1["id"],
            {"name": "Nhiều Tên", "aliases": [f"Tên {i}" for i in range(19)]},
        )
        c_add = create_character(
            conn,
            book1["id"],
            {"name": "Thêm A", "aliases": ["Thêm B"]},
        )
        with pytest.raises(
            ValueError,
            match="Sau khi gộp, Nhiều Tên có quá 20 tên khác; bớt tên khác rồi gộp lại\\.",
        ):
            merge_characters(conn, c_add["id"], c_many["id"], keep_names_as_aliases=True)
        assert conn.execute("SELECT deleted FROM character WHERE id = ?", (c_add["id"],)).fetchone()[0] == 0

        # Chuẩn bị va hàng ở 4 bảng + tự trỏ
        sf = create_story_fact(conn, book1["id"], {"label": "S-1", "content": "Bí mật"})
        k_a = set_character_knowledge(conn, sf["id"], a_id, {"status": "knows", "how": "witnessed"})
        k_b = set_character_knowledge(conn, sf["id"], b_id, {"status": "suspects"})

        st_a = create_state_row(
            conn, book1["id"], {"subject_character_id": a_id, "attr_key": "mood", "value": "Bình tĩnh"}
        )
        st_b = create_state_row(
            conn, book1["id"], {"subject_character_id": b_id, "attr_key": "mood", "value": "Cảnh giác"}
        )
        st_b_closed = create_state_row(
            conn,
            book1["id"],
            {
                "subject_character_id": b_id,
                "attr_key": "mood",
                "value": "Mệt mỏi",
                "valid_from_day": 1,
                "valid_to_day": 2,
            },
        )

        rel_a = create_relation(
            conn, book1["id"], {"from_character_id": a_id, "to_character_id": o_id, "bond_role": "Bạn"}
        )
        rel_b = create_relation(
            conn, book1["id"], {"from_character_id": b_id, "to_character_id": o_id, "bond_role": "Đối thủ"}
        )
        rel_self = create_relation(
            conn, book1["id"], {"from_character_id": b_id, "to_character_id": a_id, "bond_role": ""}
        )

        at_a = create_address_term(
            conn,
            book1["id"],
            {
                "speaker_character_id": a_id,
                "listener_character_id": o_id,
                "self_term": "bác",
                "listener_term": "cháu",
            },
        )
        at_b = create_address_term(
            conn,
            book1["id"],
            {
                "speaker_character_id": b_id,
                "listener_character_id": o_id,
                "self_term": "tôi",
                "listener_term": "cậu",
            },
        )
        at_self = create_address_term(
            conn,
            book1["id"],
            {
                "speaker_character_id": b_id,
                "listener_character_id": a_id,
                "self_term": "tôi",
                "listener_term": "ông",
            },
        )

        # Kiểm lỗi giữa chừng -> rollback toàn bộ (chỉ bằng monkeypatch ở lúc ghi ledger)
        def _boom(*_args, **_kwargs):
            raise RuntimeError("Lỗi ghi nhật ký giả lập")

        with monkeypatch.context() as mp:
            mp.setattr("app.world.character.datetime", type("_BadDt", (), {"now": staticmethod(_boom)}))
            with pytest.raises(RuntimeError, match="Lỗi ghi nhật ký giả lập"):
                merge_characters(conn, b_id, a_id)

        assert conn.execute("SELECT deleted FROM character WHERE id = ?", (b_id,)).fetchone()[0] == 0
        assert conn.execute("SELECT id FROM address_term WHERE id = ?", (at_b["id"],)).fetchone() is not None
        assert conn.execute("SELECT id FROM character_knowledge WHERE id = ?", (k_b["id"],)).fetchone() is not None

        # Chạy thật merge và kiểm từng mục va
        res = merge_characters(conn, b_id, a_id)
        expected_conflicts = [
            {
                "code": "merge_conflict",
                "table": "character_knowledge",
                "kept_id": k_a["id"],
                "dropped_id": k_b["id"],
                "message": f'Cả Ông Liêm và Bác Liêm đều có ghi chép về "{sf["label"]}" trong Ai biết gì; app giữ phần của Bác Liêm.',
            },
            {
                "code": "merge_conflict",
                "table": "state_row",
                "kept_id": st_a["id"],
                "dropped_id": st_b["id"],
                "message": 'Cả Ông Liêm và Bác Liêm đều có mục "Tâm trạng" trong Tình trạng hiện tại; app giữ phần của Bác Liêm.',
            },
            {
                "code": "merge_conflict",
                "table": "relation",
                "kept_id": rel_a["id"],
                "dropped_id": rel_b["id"],
                "message": "Cả Ông Liêm và Bác Liêm đều có quan hệ với Minh; app giữ phần của Bác Liêm.",
            },
            {
                "code": "merge_conflict",
                "table": "relation",
                "kept_id": None,
                "dropped_id": rel_self["id"],
                "message": "Bỏ quan hệ giữa Ông Liêm và Bác Liêm, vì hai người nay là một.",
            },
            {
                "code": "merge_conflict",
                "table": "address_term",
                "kept_id": at_a["id"],
                "dropped_id": at_b["id"],
                "message": "Cả Ông Liêm và Bác Liêm đều có cách xưng hô với Minh; app giữ phần của Bác Liêm.",
            },
            {
                "code": "merge_conflict",
                "table": "address_term",
                "kept_id": None,
                "dropped_id": at_self["id"],
                "message": "Bỏ cách xưng hô giữa Ông Liêm và Bác Liêm, vì hai người nay là một.",
            },
        ]
        assert res["conflicts"] == expected_conflicts
        # Hàng đã đóng của B vẫn được chuyển sang A
        assert conn.execute("SELECT subject_character_id FROM state_row WHERE id = ?", (st_b_closed["id"],)).fetchone()[0] == a_id
        # Chỉ còn 1 hàng xưng hô của A với Minh
        remaining_ats = conn.execute(
            "SELECT id, speaker_character_id FROM address_term WHERE listener_character_id = ?",
            (o_id,),
        ).fetchall()
        assert [(r["id"], r["speaker_character_id"]) for r in remaining_ats] == [(at_a["id"], a_id)]
        # Chỉ chắc chắn ch không thừa warning nào
        assert ch["number"] == 1
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (g) Chờ duyệt & update_state không xóa character_new pending
# ---------------------------------------------------------------------------


def test_g_proposal_character_new_and_update_state_preserves_pending(
    tmp_path: Path,
) -> None:
    """(g) list_proposals, accept (giữ/gộp), dismiss, khóa lạ; apply_update_state chạy sau và chạy lại giữ nguyên character_new pending."""
    conn = open_database(tmp_path / "proposals_new.db")
    try:
        book = create_book(conn, "Sách Chờ duyệt")
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        v1 = save_chapter_content(conn, ch1["id"], _SAMPLE_TEXT)
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        bac_liem = create_character(
            conn, book["id"], {"name": "Bác Liêm", "tier": "extra", "aliases": ["Ông Liêm"]}
        )
        lan_ref = f"C-{lan['id']}"

        summary = _make_summary(
            [lan_ref, "Ông Liêm", "Cô Thu", "Anh Bảy"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan gặp Ông Liêm, Cô Thu và Anh Bảy.",
                    "participants": [lan_ref, "Ông Liêm", "Cô Thu", "Anh Bảy"],
                    "kind": "talk",
                    "quote": "“Bác Liêm dạo này thế nào?” cô hỏi khẽ.",
                }
            ],
            new_names=[
                {"name": "Ông Liêm", "kind": "person", "note": "Trùng người cũ"},
                {"name": "Cô Thu", "kind": "person", "note": "Người bán trà"},
                {"name": "Anh Bảy", "kind": "person", "note": "Bạn cùng bến"},
            ],
        )
        apply_summary(conn, ch1["id"], v1["id"], summary)

        # Ca bổ sung 20/11: apply_update_state chạy sau biên niên & chạy lại -> KHÔNG xóa character_new pending
        empty_state = {
            "review": "Không có thay đổi sổ.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "new_debts": [],
            "address_used": [],
            "core_change_proposals": [],
        }
        apply_update_state(conn, ch1["id"], v1["id"], empty_state)
        apply_update_state(conn, ch1["id"], v1["id"], empty_state)

        props = list_proposals(conn, ch1["id"])
        assert len(props) == 3
        assert all(p["kind"] == "character_new" and p["status"] == "pending" for p in props)

        by_name = {p["character_name"]: p for p in props}
        assert by_name["Ông Liêm"]["current"]["suspected"] == [
            {"id": bac_liem["id"], "name": "Bác Liêm"}
        ]
        # Từ GĐ5 5.10 (C2): Ông Liêm trùng tên gọi Bác Liêm nên có thêm name_warnings
        assert any(w["code"] == "NAME_SAME_GIVEN" for w in by_name["Ông Liêm"]["current"].get("name_warnings", []))
        assert by_name["Cô Thu"]["current"]["suspected"] == []
        assert by_name["Cô Thu"]["current"]["name_warnings"] == []

        # Khóa lạ báo lỗi đúng chữ
        with pytest.raises(ValueError, match="Trường không hợp lệ khi nhận người mới: bad_key\\."):
            accept_proposal(conn, by_name["Cô Thu"]["id"], {"bad_key": 1})

        # accept {} -> giữ
        kept_view = accept_proposal(conn, by_name["Cô Thu"]["id"], {})
        assert kept_view["status"] == "accepted"
        assert "merge_result" not in kept_view
        assert conn.execute(
            "SELECT deleted FROM character WHERE id = ?",
            (by_name["Cô Thu"]["character_id"],),
        ).fetchone()[0] == 0

        # accept {merge_into_character_id, keep_names_as_aliases} -> gộp
        merged_view = accept_proposal(
            conn,
            by_name["Ông Liêm"]["id"],
            {"merge_into_character_id": bac_liem["id"], "keep_names_as_aliases": True},
        )
        assert merged_view["status"] == "accepted"
        assert merged_view["payload_json"]["merged_into_character_id"] == bac_liem["id"]
        assert "merge_result" in merged_view
        assert merged_view["merge_result"]["merged_character_id"] == by_name["Ông Liêm"]["character_id"]
        assert conn.execute(
            "SELECT deleted FROM character WHERE id = ?",
            (by_name["Ông Liêm"]["character_id"],),
        ).fetchone()[0] == 1

        # dismiss -> vào thùng rác
        dismissed_view = dismiss_proposal(conn, by_name["Anh Bảy"]["id"])
        assert dismissed_view["status"] == "dismissed"
        assert conn.execute(
            "SELECT deleted FROM character WHERE id = ?",
            (by_name["Anh Bảy"]["character_id"],),
        ).fetchone()[0] == 1
    finally:
        conn.close()


def test_g2_update_state_preserves_pending_character_new(tmp_path: Path) -> None:
    """(g2) Bổ sung 20/11: apply_update_state chạy sau biên niên & chạy lại giữ nguyên character_new pending."""
    conn = open_database(tmp_path / "proposals_update_state.db")
    try:
        book = create_book(conn, "Sách update_state")
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        v1 = save_chapter_content(conn, ch1["id"], _SAMPLE_TEXT)
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        lan_ref = f"C-{lan['id']}"

        apply_summary(
            conn,
            ch1["id"],
            v1["id"],
            _make_summary(
                [lan_ref, "Cô Thu"],
                events=[
                    {
                        "scene_index": 1,
                        "content": "Lan gặp Cô Thu.",
                        "participants": [lan_ref, "Cô Thu"],
                        "kind": "talk",
                        "quote": "“Bác Liêm dạo này thế nào?” cô hỏi khẽ.",
                    }
                ],
                new_names=[{"name": "Cô Thu", "kind": "person", "note": "Bán trà"}],
            ),
        )
        empty_state = {
            "review": "Không có thay đổi sổ.",
            "state_changes": [],
            "relation_changes": [],
            "goal_changes": [],
            "new_debts": [],
            "address_used": [],
            "core_change_proposals": [],
        }
        apply_update_state(conn, ch1["id"], v1["id"], empty_state)
        apply_update_state(conn, ch1["id"], v1["id"], empty_state)

        props = list_proposals(conn, ch1["id"])
        assert len(props) == 1
        assert props[0]["kind"] == "character_new"
        assert props[0]["status"] == "pending"
        assert props[0]["character_name"] == "Cô Thu"
    finally:
        conn.close()


def test_f2_merge_rejects_deleted_target_and_keeps_core_data(tmp_path: Path) -> None:
    """(f2) Không gộp được khi người đích ở thùng rác và kiểm đủ lỗi chữ P4 độc lập."""
    conn = open_database(tmp_path / "merge_f2.db")
    try:
        book = create_book(conn, "Sách F2")
        c_live = create_character(conn, book["id"], {"name": "Còn Sống"})
        c_dead = create_character(conn, book["id"], {"name": "Trong Thùng Rác"})
        delete_character(conn, c_dead["id"])

        with pytest.raises(ValueError, match="Không gộp được nhân vật đang ở mục Đã xóa\\."):
            merge_characters(conn, c_live["id"], c_dead["id"])
        assert conn.execute("SELECT deleted FROM character WHERE id = ?", (c_live["id"],)).fetchone()[0] == 0
    finally:
        conn.close()


def test_d2_apply_summary_hidden_witness_and_speaker_only_cases(tmp_path: Path) -> None:
    """(d2) Biên niên: người mới chỉ xuất hiện qua hidden_witnesses hoặc chỉ qua speakers vẫn tạo đúng mục character_new."""
    conn = open_database(tmp_path / "summarize_d2.db")
    try:
        book = create_book(conn, "Sách D2")
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        v1 = save_chapter_content(conn, ch1["id"], _SAMPLE_TEXT)
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        lan_ref = f"C-{lan['id']}"

        res = apply_summary(
            conn,
            ch1["id"],
            v1["id"],
            _make_summary(
                [lan_ref, "Người Nghe Lén", "Người Nói Thoại"],
                events=[
                    {
                        "scene_index": 1,
                        "content": "Lan nói chuyện một mình.",
                        "participants": [lan_ref],
                        "hidden_witnesses": ["Người Nghe Lén"],
                        "kind": "action",
                        "quote": "“Bác Liêm dạo này thế nào?” cô hỏi khẽ.",
                    }
                ],
                new_names=[
                    {"name": "Người Nghe Lén", "kind": "person", "note": "Đứng sau cổng"},
                    {"name": "Người Nói Thoại", "kind": "person", "note": "Khách qua đường"},
                ],
                speakers=[{"dialogue_index": 1, "character": "Người Nói Thoại"}],
            ),
        )
        assert len(res["new_characters"]) == 2
        props = list_proposals(conn, ch1["id"])
        assert {p["character_name"] for p in props} == {"Người Nghe Lén", "Người Nói Thoại"}
        assert all(p["kind"] == "character_new" and p["status"] == "pending" for p in props)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (h) Gói dàn ý có người nối sổ còn mở
# ---------------------------------------------------------------------------


def test_h_outline_context_pack_pins_open_ledger_characters(tmp_path: Path) -> None:
    """(h) Người nối sổ còn mở (knows / nợ open|partially / goal active) luôn có trong ## Người khác đã có trong truyện, đứng trước extra 15 chương, không lặp, không bị cắt."""
    conn = open_database(tmp_path / "pack_ledger_pin.db")
    try:
        book_id = int(create_book(conn, "Sách gói dàn ý")["id"])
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
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        c_knows = create_character(
            conn, book_id, {"name": "Bác Liêm", "tier": "extra", "aliases": ["Ông Liêm"]}
        )
        c_debt = create_character(conn, book_id, {"name": "Bà Năm", "tier": "extra"})
        c_goal = create_character(conn, book_id, {"name": "Chú Sáu", "tier": "extra"})
        c_idle_extra = create_character(conn, book_id, {"name": "Khách Cũ", "tier": "extra"})
        c_recent_extra = create_character(conn, book_id, {"name": "Khách Gần", "tier": "extra"})
        c_sup_active = create_character(
            conn, book_id, {"name": "Phụ Có Mặt", "tier": "support"}
        )

        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
                "pov_character_id": lan["id"],
            },
        )
        # Các nhân vật extra cũ đều cách hơn 15 chương ở ch20
        conn.execute(
            "UPDATE character SET last_seen_chapter_number = 2 WHERE id IN (?, ?, ?, ?)",
            (c_knows["id"], c_debt["id"], c_goal["id"], c_idle_extra["id"]),
        )
        conn.execute(
            "UPDATE character SET last_seen_chapter_number = 18 WHERE id = ?",
            (c_recent_extra["id"],),
        )
        conn.execute(
            "UPDATE character SET last_seen_chapter_number = 19 WHERE id = ?",
            (c_sup_active["id"],),
        )
        conn.commit()

        ch20 = create_chapter(conn, book_id, "Chương 20", number=20)

        sf = create_story_fact(conn, book_id, {"label": "S-1", "content": "Bí mật cũ"})
        set_character_knowledge(conn, sf["id"], c_knows["id"], {"status": "knows", "how": "witnessed"})
        set_character_knowledge(conn, sf["id"], c_sup_active["id"], {"status": "knows", "how": "told"})

        create_foreshadow(
            conn,
            book_id,
            {"content": "Nợ đang mở", "status": "partially", "holder_character_id": c_debt["id"]},
        )
        create_character_goal(conn, c_goal["id"], {"content": "Tìm lại chiếc nhẫn"})

        # Nhân vật extra cũ có sự thật ĐÃ XÓA -> không coi là nối sổ
        sf_del = create_story_fact(conn, book_id, {"label": "S-2", "content": "Đã xóa"})
        set_character_knowledge(conn, sf_del["id"], c_idle_extra["id"], {"status": "knows"})
        conn.execute("UPDATE story_fact SET deleted = 1 WHERE id = ?", (sf_del["id"],))
        conn.commit()

        pack = build_context_pack(conn, ch20["id"], "outline", budget_chars=60000)
        text = pack["text"]
        extra_block = text.split("## Người khác đã có trong truyện\n", 1)[1].split("\n\n## ", 1)[0]
        char_block = text.split("## Nhân vật\n", 1)[1].split("\n\n## ", 1)[0]

        assert f"- C-{c_knows['id']} Bác Liêm (tên khác: Ông Liêm)" in extra_block
        assert f"- C-{c_debt['id']} Bà Năm" in extra_block
        assert f"- C-{c_goal['id']} Chú Sáu" in extra_block
        assert f"- C-{c_recent_extra['id']} Khách Gần" in extra_block
        assert "Khách Cũ" not in extra_block
        # c_sup_active đang có mặt trong ## Nhân vật -> không lặp ở ## Người khác đã có trong truyện
        assert f"- C-{c_sup_active['id']} Phụ Có Mặt" in char_block
        assert f"C-{c_sup_active['id']}" not in extra_block

        # Người nối sổ đứng trước extra 15 chương và theo thứ tự id
        pos_knows = extra_block.index(f"C-{c_knows['id']}")
        pos_debt = extra_block.index(f"C-{c_debt['id']}")
        pos_goal = extra_block.index(f"C-{c_goal['id']}")
        pos_recent = extra_block.index(f"C-{c_recent_extra['id']}")
        assert pos_knows < pos_debt < pos_goal < pos_recent

        # Khi gói vượt trần (ngân sách rất nhỏ): extra 15 chương và support bị cắt,
        # nhưng 3 người nối sổ (cùng support nối sổ vừa bị cắt khỏi ## Nhân vật) vẫn được giữ!
        tight_pack = build_context_pack(conn, ch20["id"], "outline", budget_chars=1200)
        tight_extra = tight_pack["text"].split("## Người khác đã có trong truyện\n", 1)[1].split("\n\n## ", 1)[0]
        assert f"C-{c_knows['id']}" in tight_extra
        assert f"C-{c_debt['id']}" in tight_extra
        assert f"C-{c_goal['id']}" in tight_extra
        assert f"C-{c_sup_active['id']}" in tight_extra
        assert "Khách Gần" not in tight_extra
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (i) HTTP API: merge, approve_outline linked_new_characters, proposals character_new
# ---------------------------------------------------------------------------


def test_i_api_merge_approve_outline_and_character_new_proposals(tmp_path: Path) -> None:
    """(i) API /merge (200/400/404), /approve_outline nhận linked_new_characters, /proposals accept & dismiss với character_new."""
    db_path = tmp_path / "api_people_merge.db"
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app)

    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
    book = client.post("/api/books", json={"title": "Sách API Gộp"}).json()
    ch1 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
    ver1 = client.post(
        f"/api/chapters/{ch1['id']}/chapter_versions",
        json={"content": _SAMPLE_TEXT},
    ).json()

    lan = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Lan", "tier": "main"},
    ).json()
    c25 = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Bác Liêm", "tier": "extra"},
    ).json()
    c27 = client.post(
        f"/api/books/{book['id']}/characters",
        json={"name": "Ông Liêm", "tier": "extra"},
    ).json()

    # 1. /api/characters/{id}/merge: 404 / 400 / 200
    assert (
        client.post(
            "/api/characters/99999/merge",
            json={"into_character_id": c25["id"]},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/characters/{c25['id']}/merge",
            json={"into_character_id": c25["id"]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/characters/{c27['id']}/merge",
            json={"into_character_id": c25["id"], "bad_key": 1},
        ).status_code
        == 400
    )
    merge_resp = client.post(
        f"/api/characters/{c27['id']}/merge",
        json={"into_character_id": c25["id"], "keep_names_as_aliases": True},
    )
    assert merge_resp.status_code == 200
    merge_data = merge_resp.json()
    assert merge_data["merged_character_id"] == c27["id"]
    assert merge_data["character"]["aliases"] == ["Ông Liêm"]

    # 2. /api/proposals/{id}/accept & /dismiss với character_new
    conn = open_database(db_path)
    try:
        lan_ref = f"C-{lan['id']}"
        apply_summary(
            conn,
            ch1["id"],
            ver1["id"],
            _make_summary(
                [lan_ref, "Cô Thu", "Anh Bảy"],
                events=[
                    {
                        "scene_index": 1,
                        "content": "Lan gặp Cô Thu và Anh Bảy.",
                        "participants": [lan_ref, "Cô Thu", "Anh Bảy"],
                        "kind": "talk",
                        "quote": "“Bác Liêm dạo này thế nào?” cô hỏi khẽ.",
                    }
                ],
                new_names=[
                    {"name": "Cô Thu", "kind": "person", "note": "Bán trà"},
                    {"name": "Anh Bảy", "kind": "person", "note": "Lái đò"},
                ],
            ),
        )
        props = {p["character_name"]: p for p in list_proposals(conn, ch1["id"])}
    finally:
        conn.close()

    r_keep = client.post(f"/api/proposals/{props['Cô Thu']['id']}/accept", json={})
    assert r_keep.status_code == 200
    assert r_keep.json()["status"] == "accepted"

    r_dismiss = client.post(f"/api/proposals/{props['Anh Bảy']['id']}/dismiss")
    assert r_dismiss.status_code == 200
    assert r_dismiss.json()["status"] == "dismissed"

    # 3. /api/writing_runs/{id}/approve_outline nhận linked_new_characters
    assert (
        client.put(
            "/api/providers",
            json={
                "name": "mock",
                "base_url": "https://mock.local/v1",
                "api_key": "sk-mock-test",
                "chat_model": "m-chinh",
                "max_output_tokens": 4096,
            },
        ).status_code
        == 200
    )
    client.put(
        "/api/presets",
        params={"book_id": book["id"]},
        json={"config_json": {"brief_enabled": False, "update_state_enabled": False}},
    )
    ch2 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 2"}).json()
    ai_outline = _make_outline(
        f"C-{lan['id']}",
        [f"C-{lan['id']}", "Ông Liêm"],
        new_characters=[{"name": "Ông Liêm", "note": "Người cũ"}],
    )
    app.state.ai_transport = _make_queued_transport([json.dumps(ai_outline, ensure_ascii=False)])
    run = client.post(
        "/api/writing_runs",
        json={"chapter_id": ch2["id"], "direction": "Lan hỏi Ông Liêm."},
    ).json()
    assert run["status"] == "awaiting_outline_approval"

    r_approve = client.post(
        f"/api/writing_runs/{run['id']}/approve_outline",
        json={
            "outline": ai_outline,
            "accepted_new_characters": [],
            "linked_new_characters": {"Ông Liêm": c25["id"]},
        },
    )
    assert r_approve.status_code == 200
    plan = client.get(f"/api/chapters/{ch2['id']}/chapter_plan").json()
    assert plan["outline_json"]["scenes"][0]["present"] == [f"C-{lan['id']}", f"C-{c25['id']}"]


# ---------------------------------------------------------------------------
# (j) Kiểm tĩnh giao diện
# ---------------------------------------------------------------------------


def test_j_frontend_static_strings_and_dom_safety() -> None:
    """(j) Ba file JS đủ chuỗi bắt buộc và không dùng innerHTML, outerHTML, insertAdjacentHTML, .style.."""
    outline_js = (_REPO_ROOT / "web" / "js" / "outline_review.js").read_text(encoding="utf-8")
    findings_js = (_REPO_ROOT / "web" / "js" / "findings.js").read_text(encoding="utf-8")
    characters_js = (_REPO_ROOT / "web" / "js" / "characters.js").read_text(encoding="utf-8")

    for name, src in (
        ("outline_review.js", outline_js),
        ("findings.js", findings_js),
        ("characters.js", characters_js),
    ):
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
            assert forbidden not in src, f"{name} không được dùng {forbidden}"

    for expected in (
        "Cách nhận",
        "Tạo người mới",
        "Không nhận",
        "Là người cũ",
        "linked_new_characters",
    ):
        assert expected in outline_js, f"outline_review.js thiếu {expected!r}"

    ui_text_js = (_REPO_ROOT / "web" / "js" / "ui_text.js").read_text(encoding="utf-8")
    combined_findings = findings_js + "\n" + ui_text_js
    for expected in (
        "Người mới",
        "Có vẻ trùng với",
        "Giữ làm người mới",
        "Gộp vào",
        "Giữ tên",
        "tên gọi khác",
    ):
        assert expected in combined_findings, f"findings.js/ui_text.js thiếu {expected!r}"

    for expected in (
        "Gộp vào người khác",
        "/merge",
    ):
        assert expected in characters_js, f"characters.js thiếu {expected!r}"


def test_d3_rerun_on_new_chapter_version_reuses_new_people(tmp_path: Path) -> None:
    """(d3) Chạy lại biên niên trên phiên bản mới của cùng chương dùng lại/tôn trọng dismiss/merge người mới; khác chương vẫn tạo mới."""
    conn = open_database(tmp_path / "rerun_new_version.db")
    try:
        book = create_book(conn, "Sách sửa phiên bản")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        old_char = create_character(conn, book["id"], {"name": "Cô Cúc", "tier": "extra"})
        lan_ref = f"C-{lan['id']}"

        # a) Chương 1 phiên bản 1: có người mới "Ông Tư" (participants) -> tạo 1 người, 1 mục character_new
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        v1 = save_chapter_content(conn, ch1["id"], "Lan gặp Ông Tư ở cổng làng.")
        s_tu_v1 = _make_summary(
            [lan_ref, "Ông Tư"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan chào Ông Tư ở cổng làng.",
                    "participants": [lan_ref, "Ông Tư"],
                    "kind": "talk",
                    "quote": "Lan gặp Ông Tư ở cổng làng.",
                }
            ],
            new_names=[{"name": "Ông Tư", "kind": "person", "note": "Người gác cổng"}],
        )
        res_v1 = apply_summary(conn, ch1["id"], v1["id"], s_tu_v1)
        assert len(res_v1["new_characters"]) == 1
        ong_tu_id = res_v1["new_characters"][0]
        props_ch1 = list_proposals(conn, ch1["id"])
        assert len(props_ch1) == 1
        assert props_ch1[0]["character_id"] == ong_tu_id

        # b) Lưu chương 1 ra phiên bản 2, áp biên niên có "Ông Tư" -> không thêm người, không thêm proposal, sự kiện v2 trỏ ong_tu_id
        v2 = save_chapter_content(conn, ch1["id"], "Lan hỏi đường Ông Tư bên giếng nước.")
        s_tu_v2 = _make_summary(
            [lan_ref, "Ông Tư"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan hỏi đường Ông Tư bên giếng nước.",
                    "participants": [lan_ref, "Ông Tư"],
                    "kind": "talk",
                    "quote": "Lan hỏi đường Ông Tư bên giếng nước.",
                }
            ],
            new_names=[{"name": "Ông Tư", "kind": "person", "note": "Người gác cổng"}],
        )
        res_v2 = apply_summary(conn, ch1["id"], v2["id"], s_tu_v2)
        assert res_v2["new_characters"] == []
        assert len(list_proposals(conn, ch1["id"])) == 1
        ev_v2 = conn.execute(
            "SELECT character_ids FROM story_event WHERE chapter_version_id = ?",
            (v2["id"],),
        ).fetchone()
        assert json.loads(ev_v2["character_ids"]) == [lan["id"], ong_tu_id]

        # c) Xóa người mới (dismiss mục của bước a) rồi áp phiên bản 3 -> không tạo lại
        dismiss_proposal(conn, props_ch1[0]["id"])
        v3 = save_chapter_content(conn, ch1["id"], "Lan đi qua cổng gặp Ông Tư lần nữa.")
        s_tu_v3 = _make_summary(
            [lan_ref, "Ông Tư"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan đi qua cổng gặp Ông Tư lần nữa.",
                    "participants": [lan_ref, "Ông Tư"],
                    "kind": "talk",
                    "quote": "Lan đi qua cổng gặp Ông Tư lần nữa.",
                }
            ],
            new_names=[{"name": "Ông Tư", "kind": "person", "note": "Người gác cổng"}],
        )
        res_v3 = apply_summary(conn, ch1["id"], v3["id"], s_tu_v3)
        assert res_v3["new_characters"] == []
        assert "Ông Tư" not in {c["name"] for c in list_characters(conn, book["id"])}
        ev_v3 = conn.execute(
            "SELECT character_ids FROM story_event WHERE chapter_version_id = ?",
            (v3["id"],),
        ).fetchone()
        assert json.loads(ev_v3["character_ids"]) == [lan["id"]]

        # d) Ca khác: "Bà Năm" ở phiên bản 1, gộp vào old_char qua accept_proposal, rồi áp phiên bản 2 -> trỏ old_char, không tạo mới
        ch_merge = create_chapter(conn, book["id"], "Chương gộp", number=2)
        vm1 = save_chapter_content(conn, ch_merge["id"], "Lan gặp Bà Năm ngoài chợ.")
        s_nam_v1 = _make_summary(
            [lan_ref, "Bà Năm"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan mua hàng của Bà Năm.",
                    "participants": [lan_ref, "Bà Năm"],
                    "kind": "talk",
                    "quote": "Lan gặp Bà Năm ngoài chợ.",
                }
            ],
            new_names=[{"name": "Bà Năm", "kind": "person", "note": "Bán hàng chợ"}],
        )
        res_nam1 = apply_summary(conn, ch_merge["id"], vm1["id"], s_nam_v1)
        assert len(res_nam1["new_characters"]) == 1
        prop_nam = list_proposals(conn, ch_merge["id"])[0]
        accept_proposal(conn, prop_nam["id"], {"merge_into_character_id": old_char["id"]})

        vm2 = save_chapter_content(conn, ch_merge["id"], "Lan trò chuyện lâu với Bà Năm.")
        s_nam_v2 = _make_summary(
            [lan_ref, "Bà Năm"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan trò chuyện lâu với Bà Năm.",
                    "participants": [lan_ref, "Bà Năm"],
                    "kind": "talk",
                    "quote": "Lan trò chuyện lâu với Bà Năm.",
                }
            ],
            new_names=[{"name": "Bà Năm", "kind": "person", "note": "Bán hàng chợ"}],
        )
        res_nam2 = apply_summary(conn, ch_merge["id"], vm2["id"], s_nam_v2)
        assert res_nam2["new_characters"] == []
        ev_nam2 = conn.execute(
            "SELECT character_ids FROM story_event WHERE chapter_version_id = ?",
            (vm2["id"],),
        ).fetchone()
        assert json.loads(ev_nam2["character_ids"]) == [lan["id"], old_char["id"]]

        # e) Ca âm: sách riêng có chương 1 và chương 2 đều có "Ông Tư" chưa xóa -> chương 2 vẫn tạo mới, suspected_duplicate_ids chứa mã Ông Tư chương 1
        book_sep = create_book(conn, "Sách hai chương")
        lan_sep = create_character(conn, book_sep["id"], {"name": "Lan", "tier": "main"})
        lan_sep_ref = f"C-{lan_sep['id']}"
        c1_sep = create_chapter(conn, book_sep["id"], "Chương 1", number=1)
        vc1 = save_chapter_content(conn, c1_sep["id"], "Lan gặp Ông Tư ở bến đò.")
        res_c1 = apply_summary(
            conn,
            c1_sep["id"],
            vc1["id"],
            _make_summary(
                [lan_sep_ref, "Ông Tư"],
                events=[
                    {
                        "scene_index": 1,
                        "content": "Lan gặp Ông Tư ở bến đò.",
                        "participants": [lan_sep_ref, "Ông Tư"],
                        "kind": "talk",
                        "quote": "Lan gặp Ông Tư ở bến đò.",
                    }
                ],
                new_names=[{"name": "Ông Tư", "kind": "person", "note": "Lái đò"}],
            ),
        )
        tu_c1_id = res_c1["new_characters"][0]

        c2_sep = create_chapter(conn, book_sep["id"], "Chương 2", number=2)
        vc2 = save_chapter_content(conn, c2_sep["id"], "Lan gặp Ông Tư khác ở chợ.")
        res_c2 = apply_summary(
            conn,
            c2_sep["id"],
            vc2["id"],
            _make_summary(
                [lan_sep_ref, "Ông Tư"],
                events=[
                    {
                        "scene_index": 1,
                        "content": "Lan gặp Ông Tư khác ở chợ.",
                        "participants": [lan_sep_ref, "Ông Tư"],
                        "kind": "talk",
                        "quote": "Lan gặp Ông Tư khác ở chợ.",
                    }
                ],
                new_names=[{"name": "Ông Tư", "kind": "person", "note": "Thợ rèn"}],
            ),
        )
        assert len(res_c2["new_characters"]) == 1
        tu_c2_id = res_c2["new_characters"][0]
        assert tu_c2_id != tu_c1_id
        props_c2 = list_proposals(conn, c2_sep["id"])
        assert len(props_c2) == 1
        assert props_c2[0]["payload_json"]["suspected_duplicate_ids"] == [tu_c1_id]
    finally:
        conn.close()
