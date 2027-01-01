"""Bộ kiểm thử cho GD7-NVF2: thẻ đôi quan hệ và xưng hô; bỏ độ ấm; bỏ situation."""

import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess

from fastapi.testclient import TestClient
import pytest

from app.context_pack import build_context_pack, gather_candidates
from app.main import create_app
from app.pipeline import (
    apply_update_state,
    build_brief_prompt,
    build_outline_input,
    build_update_state_prompt,
    derive_after_save,
)
from app.preset import get_effective_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    delete_book,
    open_database,
    purge_book,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    create_address_term,
    create_character,
    create_character_pair,
    create_relation,
    create_story_event,
    delete_character,
    delete_character_pair,
    get_character_pair,
    list_address_terms,
    list_character_pairs,
    list_relations,
    merge_characters,
    purge_character,
    update_character_pair,
    update_setting_profile,
)
from app.world.character_card import load_character_card_schema
from experiments.seed_book import seed_book


_REPO_ROOT = Path(__file__).resolve().parent.parent
_SAMPLE_PW = "Mat-khau-the-doi-123"


def _make_auth_client(tmp_path: Path) -> TestClient:
    app = create_app(
        database_path=tmp_path / "novelapp.db",
        config_path=tmp_path / "config.toml",
    )
    client = TestClient(app)
    res = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert res.status_code == 204
    return client


def _make_outline(
    scenes: list[dict],
    *,
    gap_days: int = 0,
) -> dict:
    return {
        "scenes": scenes,
        "ending": {"type": "image", "image": "Ánh đèn hắt qua khe cửa."},
        "gap_from_prev_days": gap_days,
        "new_marks": [],
        "proposals": {"new_characters": [], "thread_updates": []},
    }


def _make_scene(
    scene_index: int,
    *,
    pov: str,
    present: list[str],
    location: str = "Quán trà",
    is_flashback: int = 0,
    flashback_day: int | None = None,
) -> dict:
    sc: dict = {
        "scene_index": scene_index,
        "location": location,
        "time_of_day": "morning",
        "is_flashback": is_flashback,
        "pov": pov,
        "present": present,
        "goal": "Gặp gỡ nói chuyện",
        "beats": [
            {
                "kind": "plot",
                "summary": "Hai người trò chuyện trong quán",
                "actors": present,
                "because": "",
                "result": "Hiểu rõ ý nhau",
            }
        ],
    }
    if flashback_day is not None:
        sc["flashback_day"] = flashback_day
    return sc


def _setup_v41_db(tmp_path: Path) -> tuple[Path, dict[str, int]]:
    db_path = tmp_path / "legacy_v41.db"
    migs_v41 = tmp_path / "migs_v41"
    migs_v41.mkdir()
    src_migs = _REPO_ROOT / "app" / "storage" / "migrations"
    for mig in sorted(src_migs.glob("*.sql")):
        ver_num = int(mig.name.split("_", 1)[0])
        if ver_num <= 41:
            (migs_v41 / mig.name).write_text(
                mig.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys = ON;")
    schema_sql = (_REPO_ROOT / "app" / "storage" / "schema.sql").read_text(
        encoding="utf-8"
    )
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v41) == 41

    book_id = int(
        raw.execute(
            "INSERT INTO book (title, description, created_at, updated_at, deleted) "
            "VALUES ('Sách v41', '', '2026-11-28T00:00:00Z', '2026-11-28T00:00:00Z', 0)"
        ).lastrowid
    )
    lan_id = int(
        raw.execute(
            "INSERT INTO character ("
            "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
            ") VALUES (?, 'Lan', '[]', '', 'standard', '', 0, 'main', '{}')",
            (book_id,),
        ).lastrowid
    )
    minh_id = int(
        raw.execute(
            "INSERT INTO character ("
            "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
            ") VALUES (?, 'Minh', '[]', '', 'standard', '', 0, 'main', '{}')",
            (book_id,),
        ).lastrowid
    )
    chap_id = int(
        raw.execute(
            "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Ch 1', 0)",
            (book_id,),
        ).lastrowid
    )
    raw.commit()
    ver = save_chapter_content(raw, chap_id, "Nội dung chương 1 v41.")

    rel_id = int(
        raw.execute(
            "INSERT INTO relation ("
            "book_id, from_character_id, to_character_id, warmth, note, "
            "valid_from_day, from_chapter_number, source, created_at"
            ") VALUES (?, ?, ?, -2, 'Đề phòng từ trước', 1, 1, 'manual', '2026-11-28T00:00:00Z')",
            (book_id, lan_id, minh_id),
        ).lastrowid
    )
    at_default_id = int(
        raw.execute(
            "INSERT INTO address_term ("
            "book_id, speaker_character_id, listener_character_id, self_term, listener_term, "
            "situation, valid_from_day, from_chapter_number, change_reason, source, "
            "self_term_variants, listener_term_variants, usage_note"
            ") VALUES (?, ?, ?, 'em', 'anh', 'default', 1, 1, '', 'manual', '[]', '[]', '')",
            (book_id, lan_id, minh_id),
        ).lastrowid
    )
    at_angry_id = int(
        raw.execute(
            "INSERT INTO address_term ("
            "book_id, speaker_character_id, listener_character_id, self_term, listener_term, "
            "situation, valid_from_day, from_chapter_number, change_reason, source, "
            "self_term_variants, listener_term_variants, usage_note"
            ") VALUES (?, ?, ?, 'tôi', 'ông', 'angry', 1, 1, '', 'manual', '[]', '[]', '')",
            (book_id, lan_id, minh_id),
        ).lastrowid
    )
    prop_default_id = int(
        raw.execute(
            "INSERT INTO proposal ("
            "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
            ") VALUES (?, ?, 'address_new', ?, ?, 'pending', '2026-11-28T00:00:00Z')",
            (
                book_id,
                ver["id"],
                minh_id,
                json.dumps(
                    {
                        "listener_character_id": lan_id,
                        "situation": "default",
                        "self_term": "anh",
                        "listener_term": "em",
                        "quote": "Em về đi.",
                    },
                    ensure_ascii=False,
                ),
            ),
        ).lastrowid
    )
    prop_private_id = int(
        raw.execute(
            "INSERT INTO proposal ("
            "book_id, chapter_version_id, kind, character_id, payload_json, status, created_at"
            ") VALUES (?, ?, 'address_change', ?, ?, 'pending', '2026-11-28T00:00:00Z')",
            (
                book_id,
                ver["id"],
                lan_id,
                json.dumps(
                    {
                        "address_term_id": at_angry_id,
                        "listener_character_id": minh_id,
                        "situation": "private",
                        "self_term": "mình",
                        "listener_term": "cậu",
                        "quote": "Mình nói thật.",
                    },
                    ensure_ascii=False,
                ),
            ),
        ).lastrowid
    )
    raw.commit()
    raw.close()
    return db_path, {
        "book_id": book_id,
        "lan_id": lan_id,
        "minh_id": minh_id,
        "rel_id": rel_id,
        "at_default_id": at_default_id,
        "at_angry_id": at_angry_id,
        "prop_default_id": prop_default_id,
        "prop_private_id": prop_private_id,
    }


def test_character_card_schema_v3_and_rejects_warmth_labels(tmp_path: Path) -> None:
    """1. character_card.toml v5 có đủ 9 khóa [relation] đã chốt, bỏ warmth_labels và từ chối file cũ."""
    schema = load_character_card_schema()
    assert schema["version"] == 5
    rel = schema["relation"]
    assert "warmth_labels" not in rel
    assert rel == {
        "label": "Thẻ đôi quan hệ",
        "note": "Chỉ cần lập cho những cặp có dây dưa trực tiếp trong truyện. Mỗi thẻ ghi hai người nhìn nhau thế nào từ cả hai phía, kèm cách xưng hô.",
        "shared_history_label": "Điểm xuất phát và lịch sử chung",
        "shared_history_hint": "Ghi gì: Hai người quen biết hoặc bắt đầu dây dưa với nhau từ đâu, chuyện gì đã thật sự xảy ra giữa họ trước nay; nếu mới biết mặt chưa có chuyện riêng thì ghi rõ chưa có gì. Không ghi: Chuyện cũ của riêng một người, hay thái độ hiện tại của từng phía.",
        "bond_role_label": "Quan hệ và vai vế",
        "bond_role_hint": "Ghi gì: Người này là gì của người kia, ai ở thế trên hay thế dưới, ai mang ơn, nể trọng hay lệ thuộc ai về mặt nào; phần này bền, ít đổi.",
        "attitude_label": "Thái độ và khúc mắc hiện tại",
        "attitude_hint": "Ghi gì: Đứng trước người kia thì người này lộ mặt nào, thương ghét nể sợ ra sao, đang vướng mắc hay giấu nhau chuyện gì; chỉ ghi phía người này bằng hai ba câu. Không ghi: Câu gộp chung cả hai người, hay kịch bản hễ gặp chuyện gì thì phản ứng ra sao.",
        "address_label": "Xưng hô",
    }

    bad_toml = tmp_path / "bad_card.toml"
    raw_text = (_REPO_ROOT / "app" / "world" / "character_card.toml").read_text(
        encoding="utf-8"
    )
    bad_toml.write_text(
        raw_text + '\n[relation.warmth_labels]\n"0" = "Bình thường"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="warmth_labels"):
        load_character_card_schema(bad_toml)


def test_migration_041_to_042_schema_and_data_cleanup(tmp_path: Path) -> None:
    """2. Nâng cấp DB v41 lên v42: thêm character_pair, bỏ warmth và situation, dọn proposal."""
    db_path, ids = _setup_v41_db(tmp_path)
    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        rel_cols = [r[1] for r in conn.execute("PRAGMA table_info(relation)").fetchall()]
        assert "warmth" not in rel_cols
        assert "bond_role" in rel_cols

        at_cols = [r[1] for r in conn.execute("PRAGMA table_info(address_term)").fetchall()]
        assert "situation" not in at_cols

        pair_cols = [r[1] for r in conn.execute("PRAGMA table_info(character_pair)").fetchall()]
        assert pair_cols == [
            "id",
            "book_id",
            "first_character_id",
            "second_character_id",
            "shared_history",
            "source",
            "created_at",
            "updated_at",
        ]

        # CHECK first_character_id < second_character_id và CHECK source IN ('manual', 'ai_suggested')
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO character_pair "
                "(book_id, first_character_id, second_character_id, shared_history, created_at, updated_at) "
                "VALUES (?, ?, ?, '', '2026-11-28T00:00:00Z', '2026-11-28T00:00:00Z')",
                (ids["book_id"], ids["minh_id"], ids["lan_id"]),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO character_pair "
                "(book_id, first_character_id, second_character_id, shared_history, source, created_at, updated_at) "
                "VALUES (?, ?, ?, '', 'ai', '2026-11-28T00:00:00Z', '2026-11-28T00:00:00Z')",
                (ids["book_id"], ids["lan_id"], ids["minh_id"]),
            )
        conn.execute(
            "INSERT INTO character_pair "
            "(book_id, first_character_id, second_character_id, shared_history, created_at, updated_at) "
            "VALUES (?, ?, ?, '', '2026-11-28T00:00:00Z', '2026-11-28T00:00:00Z')",
            (ids["book_id"], ids["lan_id"], ids["minh_id"]),
        )
        default_src = conn.execute(
            "SELECT source FROM character_pair WHERE book_id = ?",
            (ids["book_id"],),
        ).fetchone()[0]
        assert default_src == "manual"

        rel = conn.execute(
            "SELECT bond_role, note FROM relation WHERE id = ?",
            (ids["rel_id"],),
        ).fetchone()
        assert rel is not None
        assert rel["bond_role"] == ""
        assert rel["note"] == "Đề phòng từ trước"

        at_rows = list_address_terms(conn, ids["book_id"])
        assert [r["id"] for r in at_rows] == [ids["at_default_id"]]

        prop_ok = conn.execute(
            "SELECT status, payload_json FROM proposal WHERE id = ?",
            (ids["prop_default_id"],),
        ).fetchone()
        assert prop_ok["status"] == "pending"
        assert "situation" not in json.loads(prop_ok["payload_json"])

        prop_bad = conn.execute(
            "SELECT status, payload_json FROM proposal WHERE id = ?",
            (ids["prop_private_id"],),
        ).fetchone()
        assert prop_bad["status"] == "dismissed"
        assert "situation" not in json.loads(prop_bad["payload_json"])
    finally:
        conn.close()


def test_character_pair_crud_http_api_history_and_purge(tmp_path: Path) -> None:
    """3. CRUD và API /character_pairs: chuẩn hóa cặp, lịch sử theo ngày, giữ xưng hô khi bỏ thẻ."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Truyện thẻ đôi"}).json()["id"]
    lan = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Lan", "tier": "main"},
    ).json()
    minh = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Minh", "tier": "main"},
    ).json()
    hai = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Hải", "tier": "support"},
    ).json()

    conn = open_database(client.app.state.database_path)
    try:
        update_setting_profile(
            conn,
            book_id,
            {"narrative_pov": "third_limited", "pov_character_id": lan["id"]},
        )
        ch1 = create_chapter(conn, book_id, "Ch1", number=1)
        update_chapter_story_days(conn, ch1["id"], 1, 5)
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": lan["id"],
                "listener_character_id": minh["id"],
                "self_term": "tôi",
                "listener_term": "anh",
                "valid_from_day": 1,
            },
        )
    finally:
        conn.close()

    # Lỗi tự chọn một người
    r_self = client.post(
        f"/api/books/{book_id}/character_pairs",
        json={"first_character_id": lan["id"], "second_character_id": lan["id"]},
    )
    assert r_self.status_code == 400
    assert r_self.json()["detail"] == "Hãy chọn hai nhân vật khác nhau."

    # Truyền ID lớn trước (minh > lan) -> server tự chuẩn hóa first < second nhưng vẫn giữ đúng chiều!
    r_create = client.post(
        f"/api/books/{book_id}/character_pairs",
        json={
            "first_character_id": minh["id"],
            "second_character_id": lan["id"],
            "shared_history": "Quen từ chuyến tàu đêm mùa đông.",
            "first_to_second": {
                "bond_role": "Người giữ bí mật",
                "note": "Thấy áy náy vì chuyện cũ.",
                "valid_from_day": 1,
            },
            "second_to_first": {
                "bond_role": "Đồng nghiệp cũ",
                "note": "Chưa tin lời giải thích.",
                "valid_from_day": 1,
            },
        },
    )
    assert r_create.status_code == 201
    pair = r_create.json()
    assert pair["first_character_id"] == lan["id"]
    assert pair["second_character_id"] == minh["id"]
    assert pair["source"] == "manual"
    assert pair["shared_history"] == "Quen từ chuyến tàu đêm mùa đông."
    assert pair["first_to_second"]["bond_role"] == "Đồng nghiệp cũ"
    assert pair["first_to_second"]["note"] == "Chưa tin lời giải thích."
    assert pair["first_to_second"]["address_term"]["self_term"] == "tôi"
    assert pair["second_to_first"]["bond_role"] == "Người giữ bí mật"
    assert pair["second_to_first"]["note"] == "Thấy áy náy vì chuyện cũ."

    # Thân gửi không nhận khóa source ở F2 -> 400
    r_bad_create_source = client.post(
        f"/api/books/{book_id}/character_pairs",
        json={
            "first_character_id": lan["id"],
            "second_character_id": hai["id"],
            "source": "ai_suggested",
        },
    )
    assert r_bad_create_source.status_code == 400
    assert "source" in r_bad_create_source.json()["detail"]

    r_bad_put_source = client.put(
        f"/api/character_pairs/{pair['id']}",
        json={"source": "ai_suggested"},
    )
    assert r_bad_put_source.status_code == 400
    assert "source" in r_bad_put_source.json()["detail"]

    # Trùng cặp -> 400
    r_dup = client.post(
        f"/api/books/{book_id}/character_pairs",
        json={"first_character_id": lan["id"], "second_character_id": minh["id"]},
    )
    assert r_dup.status_code == 400
    assert r_dup.json()["detail"] == "Cặp nhân vật này đã có thẻ đôi."

    # Lọc ?character_id= và GET chi tiết đều trả source
    listed_pairs = client.get(f"/api/books/{book_id}/character_pairs?character_id={lan['id']}").json()
    assert len(listed_pairs) == 1
    assert listed_pairs[0]["source"] == "manual"
    assert client.get(f"/api/character_pairs/{pair['id']}").json()["source"] == "manual"
    assert client.get(f"/api/books/{book_id}/character_pairs?character_id={hai['id']}").json() == []

    # Sửa shared_history + đổi bond_role giữ nguyên note -> không mở hàng mới
    r_put_role = client.put(
        f"/api/character_pairs/{pair['id']}",
        json={
            "shared_history": "Cùng giữ mật khẩu kho bạc.",
            "first_to_second": {
                "bond_role": "Đồng đội cũ",
                "note": "Chưa tin lời giải thích.",
            },
        },
    )
    assert r_put_role.status_code == 200
    updated1 = r_put_role.json()
    assert updated1["source"] == "manual"
    assert updated1["shared_history"] == "Cùng giữ mật khẩu kho bạc."
    assert updated1["first_to_second"]["bond_role"] == "Đồng đội cũ"
    assert updated1["first_to_second"]["history"] == []

    # Sửa note của first_to_second từ ngày 4 -> đóng hàng cũ, mở hàng mới chép bond_role
    r_put_note = client.put(
        f"/api/character_pairs/{pair['id']}",
        json={
            "first_to_second": {
                "note": "Đã bắt đầu tin tưởng trở lại.",
                "valid_from_day": 4,
            }
        },
    )
    assert r_put_note.status_code == 200
    updated2 = r_put_note.json()
    assert updated2["first_to_second"]["bond_role"] == "Đồng đội cũ"
    assert updated2["first_to_second"]["note"] == "Đã bắt đầu tin tưởng trở lại."
    assert len(updated2["first_to_second"]["history"]) == 1
    hist0 = updated2["first_to_second"]["history"][0]
    assert hist0["note"] == "Chưa tin lời giải thích."
    assert hist0["valid_to_day"] == 4

    # Bỏ thẻ đôi chỉ xóa character_pair, giữ nguyên relation & address_term; tạo lại điền sẵn
    r_del = client.delete(f"/api/character_pairs/{pair['id']}")
    assert r_del.status_code == 204
    assert client.get(f"/api/character_pairs/{pair['id']}").status_code == 404

    conn = open_database(client.app.state.database_path)
    try:
        rels_left = list_relations(
            conn, book_id, from_character_id=lan["id"], open_only=False
        )
        assert len(rels_left) == 2
        ats_left = list_address_terms(conn, book_id)
        assert len(ats_left) == 1

        # Tạo lại không gửi note -> giữ relation đang mở; purge_character và purge_book dọn character_pair
        recreated = create_character_pair(
            conn,
            book_id,
            {"first_character_id": lan["id"], "second_character_id": minh["id"]},
        )
        assert recreated["source"] == "manual"
        assert recreated["first_to_second"]["bond_role"] == "Đồng đội cũ"
        assert recreated["first_to_second"]["note"] == "Đã bắt đầu tin tưởng trở lại."

        pair2 = create_character_pair(
            conn,
            book_id,
            {"first_character_id": lan["id"], "second_character_id": hai["id"]},
        )
        delete_character(conn, hai["id"])
        assert get_character_pair(conn, pair2["id"]) is None
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM character_pair WHERE id = ?",
                (pair2["id"],),
            ).fetchone()[0]
            == 1
        )
        purge_character(conn, hai["id"])
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM character_pair WHERE id = ?",
                (pair2["id"],),
            ).fetchone()[0]
            == 0
        )

        delete_book(conn, book_id)
        purge_book(conn, book_id)
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM character_pair WHERE book_id = ?",
                (book_id,),
            ).fetchone()[0]
            == 0
        )
    finally:
        conn.close()


def test_update_state_ignores_temperature_copies_bond_role_and_derive_drops_level3(
    tmp_path: Path,
) -> None:
    """4. update_state bỏ qua temperature, chép bond_role; derive không nâng mức 3 theo quan hệ."""
    conn = open_database(tmp_path / "us_derive.db")
    try:
        book_id = create_book(conn, "Sách state")["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "main"})
        ch1 = create_chapter(conn, book_id, "Chương 1", number=1)
        update_chapter_story_days(conn, ch1["id"], 2, 2)
        ver1 = save_chapter_content(conn, ch1["id"], "Lan nhìn Minh đầy nghi ngờ.")
        conn.execute(
            "INSERT INTO scene ("
            "chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
            "time_of_day, location, summary, pov_character_id, present_json, hanging, created_at"
            ") VALUES (?, ?, 1, 2, 'exact', 'morning', 'Quán trà', 'Gặp mặt', ?, ?, '', '2026-11-28T00:00:00Z')",
            (
                ch1["id"],
                ver1["id"],
                lan["id"],
                json.dumps(
                    [
                        {"character_id": lan["id"], "mode": "on_stage"},
                        {"character_id": minh["id"], "mode": "on_stage"},
                    ]
                ),
            ),
        )
        ev1_id = int(
            conn.execute(
                "INSERT INTO story_event ("
                "book_id, chapter_id, chapter_version_id, scene_index, story_day, "
                "day_certainty, time_of_day, kind, content, character_ids, importance, importance_source, deleted"
                ") VALUES (?, ?, ?, 1, 2, 'exact', 'morning', 'talk', ?, ?, 1, 'derived', 0)",
                (
                    book_id,
                    ch1["id"],
                    ver1["id"],
                    "Lan hỏi thẳng Minh về chìa khóa.",
                    json.dumps([lan["id"], minh["id"]]),
                ),
            ).lastrowid
        )
        ev1 = {"id": ev1_id}
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (ver1["id"], ch1["id"]),
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": lan["id"],
                "to_character_id": minh["id"],
                "bond_role": "Anh em họ",
                "note": "Bình thường",
                "valid_from_day": 1,
                "from_chapter_number": 1,
                "source": "ai",
            },
        )
        conn.commit()

        preset = get_effective_preset(conn, book_id)
        prompt = build_update_state_prompt(conn, ch1["id"], preset)
        assert "[Anh em họ]: Bình thường" in prompt

        # Đầu ra từ AI v2 có kèm temperature=-2 -> bỏ qua êm, mở hàng mới chép bond_role="Anh em họ"
        apply_update_state(
            conn,
            ch1["id"],
            ver1["id"],
            {
                "review": "",
                "state_changes": [],
                "relation_changes": [
                    {
                        "from": f"C-{lan['id']}",
                        "to": f"C-{minh['id']}",
                        "temperature": -2,
                        "note": "Nghi ngờ đã giấu sự thật",
                        "quote": "Lan nhìn Minh đầy nghi ngờ.",
                        "event_index": 0,
                    }
                ],
                "goal_changes": [],
                "address_used": [],
                "proposals": [],
            },
        )
        open_rels = list_relations(
            conn, book_id, from_character_id=lan["id"], open_only=True
        )
        assert len(open_rels) == 1
        assert open_rels[0]["bond_role"] == "Anh em họ"
        assert open_rels[0]["note"] == "Nghi ngờ đã giấu sự thật"

        # derive_after_save không nâng ev1 lên importance=3 chỉ vì relation đổi
        derive_after_save(conn, ch1["id"])
        imp = int(
            conn.execute(
                "SELECT importance FROM story_event WHERE id = ?",
                (ev1["id"],),
            ).fetchone()[0]
        )
        assert imp == 1
    finally:
        conn.close()


def test_brief_and_outline_dual_cards_and_negative_case(tmp_path: Path) -> None:
    """5. Gói brief & outline: thẻ đôi cặp có mặt không cắt, ca âm không pair, khác cảnh theo ngày, cặp chính."""
    conn = open_database(tmp_path / "packs.db")
    try:
        book_id = create_book(conn, "Sách gói")["id"]
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "main"})
        hoa = create_character(conn, book_id, {"name": "Hoa", "tier": "support"})
        vang = create_character(conn, book_id, {"name": "Vắng", "tier": "main"})

        update_setting_profile(
            conn,
            book_id,
            {"narrative_pov": "third_limited", "pov_character_id": lan["id"]},
        )
        ch1 = create_chapter(conn, book_id, "Ch1", number=1)
        save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")
        update_chapter_story_days(conn, ch1["id"], 1, 5)

        # Ca âm: Lan <-> Hoa chỉ có relation, KHÔNG có character_pair -> không vào thẻ đôi ở bất kỳ gói nào
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": lan["id"],
                "to_character_id": hoa["id"],
                "bond_role": "Hàng xóm",
                "note": "Thân thiện",
                "from_chapter_number": 1,
            },
        )
        # Cặp main-main có mặt ở ch2 (Lan - Minh) và cặp main-main vắng (Lan - Vắng)
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": lan["id"],
                "second_character_id": minh["id"],
                "shared_history": "Lớn lên cùng con ngõ nhỏ.",
                "first_to_second": {
                    "bond_role": "Bạn thuở nhỏ",
                    "note": "Tin cậy như anh em.",
                    "valid_from_day": 1,
                },
                "second_to_first": {
                    "bond_role": "Bạn thuở nhỏ",
                    "note": "Áy náy vì bỏ đi năm xưa.",
                    "valid_from_day": 1,
                },
            },
        )
        # Ngày 5+ thái độ của Lan -> Minh đổi (cảnh 1 ngày 6, cảnh 2 hồi tưởng ngày 2)
        rel_lan_minh = list_relations(
            conn, book_id, from_character_id=lan["id"], to_character_id=minh["id"], open_only=True
        )[0]
        conn.execute(
            "UPDATE relation SET valid_to_day = 5 WHERE id = ?",
            (rel_lan_minh["id"],),
        )
        create_relation(
            conn,
            book_id,
            {
                "from_character_id": lan["id"],
                "to_character_id": minh["id"],
                "bond_role": "Bạn thuở nhỏ",
                "note": "Đề phòng vì phát hiện lá thư.",
                "valid_from_day": 5,
                "from_chapter_number": 1,
            },
        )
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": lan["id"],
                "second_character_id": vang["id"],
                "shared_history": "Gặp nhau ở hội chợ.",
                "first_to_second": {
                    "bond_role": "Khách quen",
                    "note": "Quý mến sự thẳng thắn.",
                    "valid_from_day": 1,
                },
            },
        )
        ch2 = create_chapter(conn, book_id, "Ch2", number=2)
        conn.commit()

        outline = _make_outline(
            [
                _make_scene(1, pov=f"C-{lan['id']}", present=[f"C-{lan['id']}", f"C-{minh['id']}", f"C-{hoa['id']}"]),
                _make_scene(
                    2,
                    pov=f"C-{lan['id']}",
                    present=[f"C-{lan['id']}", f"C-{minh['id']}"],
                    is_flashback=1,
                    flashback_day=2,
                ),
            ],
            gap_days=1,
        )

        # Kiểm gói outline: có Lan — Minh và Lan — Vắng, không có Hoa, không có tình huống, không cắt
        oi = build_outline_input(outline, 2)
        assert "situations" not in oi
        outline_pack = build_context_pack(conn, ch2["id"], "outline", budget_chars=3000)
        assert "## Thái độ giữa các cặp nhân vật chính" in outline_pack["text"]
        pair_sec_out = outline_pack["text"].split("## Thái độ giữa các cặp nhân vật chính\n", 1)[1].split("\n## ", 1)[0]
        assert "- Lan — Minh:" in pair_sec_out
        assert "- Lan — Vắng:" in pair_sec_out
        assert "Lan → Minh [Bạn thuở nhỏ]: Đề phòng vì phát hiện lá thư." in pair_sec_out
        assert "Minh → Lan [Bạn thuở nhỏ]: Áy náy vì bỏ đi năm xưa." in pair_sec_out
        assert "Hàng xóm" not in pair_sec_out
        assert "warmth" not in pair_sec_out

        # Kiểm gather_candidates & build_brief_prompt (ngân sách thẻ/ứng viên rất nhỏ để thử không cắt thẻ đôi)
        preset = get_effective_preset(conn, book_id)
        preset["candidate_caps"]["brief_card_chars"] = 120
        preset["candidate_caps"]["total_chars"] = 50
        cands = gather_candidates(conn, ch2["id"], outline, preset)
        assert any("Đề phòng vì phát hiện lá thư." in line for line in cands["lines_by_path"]["b"])
        assert not any("Hàng xóm" in line for line in cands["lines_by_path"]["b"])
        assert not any("Vắng" in line for line in cands["lines_by_path"]["b"])

        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-28T00:00:00Z', '2026-11-28T00:00:00Z')",
            (ch2["id"], json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()
        prompt = build_brief_prompt(conn, ch2["id"], preset)
        idx_chars = prompt.index("## Hồ sơ nhân vật có mặt")
        idx_pairs = prompt.index("## Thẻ đôi các cặp có mặt")
        idx_cands = prompt.index("## Ứng viên ký ức")
        assert idx_chars < idx_pairs < idx_cands
        assert "### Từng cặp: quan hệ" not in prompt

        pair_block = prompt[idx_pairs:idx_cands]
        assert "### Lan — Minh" in pair_block
        assert "Điểm xuất phát và lịch sử chung: Lớn lên cùng con ngõ nhỏ." in pair_block
        assert "(cảnh 1)" in pair_block and "Đề phòng vì phát hiện lá thư." in pair_block
        assert "(cảnh 2)" in pair_block and "Tin cậy như anh em." in pair_block
        # Minh -> Lan giống hệt ở cả 2 cảnh nên chỉ in 1 lần không nhãn cảnh
        assert "Minh → Lan [Bạn thuở nhỏ]: Áy náy vì bỏ đi năm xưa." in pair_block
        assert "Hàng xóm" not in pair_block
        assert "Vắng" not in pair_block
        # Không lặp quan hệ vào thẻ nhân vật riêng lẻ
        char_block = prompt[idx_chars:idx_pairs]
        assert "Tin cậy như anh em." not in char_block
        assert "Áy náy vì bỏ đi năm xưa." not in char_block
    finally:
        conn.close()


def test_merge_characters_character_pair_order_self_and_conflict(tmp_path: Path) -> None:
    """6. Gộp nhân vật xử lý character_pair: giữ first < second, bỏ tự trỏ và bỏ cặp trùng."""
    conn = open_database(tmp_path / "merge_pairs.db")
    try:
        book_id = create_book(conn, "Sách gộp")["id"]
        c1 = create_character(conn, book_id, {"name": "An"})
        c2 = create_character(conn, book_id, {"name": "Bình"})
        c3 = create_character(conn, book_id, {"name": "Chi"})
        c4 = create_character(conn, book_id, {"name": "Dũng"})

        # Cặp 1: c1 - c2 (tự trỏ sau khi gộp c2 -> c1)
        p_self = create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": c1["id"],
                "second_character_id": c2["id"],
                "shared_history": "Tự trỏ",
            },
        )
        # Cặp 2: c1 - c3 và c2 - c3 (trùng với người thứ ba c3 -> giữ hàng của c1)
        p_keep = create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": c1["id"],
                "second_character_id": c3["id"],
                "shared_history": "Giữ lại của An",
            },
        )
        p_drop = create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": c2["id"],
                "second_character_id": c3["id"],
                "shared_history": "Bị bỏ của Bình",
            },
        )
        # Cặp 3: chỉ c2 - c4; khi gộp c2 vào c4? Không, gộp c4 vào c1? Muốn test đảo chiều thì gộp c4 (ID=4) vào c1 (ID=1) với cặp c2(2)-c4(4) -> thành (1, 2) ok; còn gộp c1(1) vào c4(4) với cặp c1(1)-c2(2) -> thành (2, 4)!
        p_move = create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": c2["id"],
                "second_character_id": c4["id"],
                "shared_history": "Chuyển sang An",
            },
        )
        conn.execute(
            "UPDATE character_pair SET source = 'ai_suggested' WHERE id = ?",
            (p_keep["id"],),
        )
        conn.commit()

        # Gộp c2 -> c1
        res = merge_characters(conn, c2["id"], c1["id"])
        pair_conflicts = [c for c in res["conflicts"] if c["table"] == "character_pair"]
        assert {c["dropped_id"] for c in pair_conflicts} == {p_self["id"], p_drop["id"]}
        assert any(
            c["dropped_id"] == p_self["id"] and c["kept_id"] is None
            for c in pair_conflicts
        )
        assert any(
            c["dropped_id"] == p_drop["id"] and c["kept_id"] == p_keep["id"]
            for c in pair_conflicts
        )

        remaining = list_character_pairs(conn, book_id)
        assert [p["id"] for p in remaining] == [p_keep["id"], p_move["id"]]
        kept_row = get_character_pair(conn, p_keep["id"])
        assert kept_row is not None and kept_row["source"] == "ai_suggested"
        moved_row = get_character_pair(conn, p_move["id"])
        assert moved_row is not None
        assert moved_row["source"] == "manual"
        assert moved_row["first_character_id"] < moved_row["second_character_id"]
        assert (moved_row["first_character_id"], moved_row["second_character_id"]) == (
            c1["id"],
            c4["id"],
        )

        # Thử thêm trường hợp đảo chiều: gộp c1(1) vào c4(4) khi c1 có cặp (c1, c3) -> đổi thành (c3, c4)
        delete_character_pair(conn, p_move["id"])
        res2 = merge_characters(conn, c1["id"], c4["id"])
        assert res2["character"]["id"] == c4["id"]
        assert res2["merged_character_id"] == c1["id"]
        kept_flipped = get_character_pair(conn, p_keep["id"])
        assert kept_flipped is not None
        assert kept_flipped["source"] == "ai_suggested"
        assert (kept_flipped["first_character_id"], kept_flipped["second_character_id"]) == (
            c3["id"],
            c4["id"],
        )
    finally:
        conn.close()


def test_seed_stories_and_character_pair_validation(tmp_path: Path) -> None:
    """7. Nạp mini_story.json và sample_story.json có character_pair và bond_role; từ chối JSON sai."""
    for name in ("mini_story.json", "sample_story.json"):
        seed_path = _REPO_ROOT / "experiments" / "seed" / name
        db_path = tmp_path / f"{name}.db"
        book_id = seed_book(seed_path, database_path=db_path)
        conn = open_database(db_path)
        try:
            pairs = list_character_pairs(conn, book_id)
            assert len(pairs) >= 1
            assert all(p["shared_history"] for p in pairs)
            assert all(p["source"] == "manual" for p in pairs)
            rels = list_relations(conn, book_id)
            assert any(r["bond_role"] for r in rels)
        finally:
            conn.close()

    # Lỗi tự ghép chính mình trong character_pair
    raw_mini = json.loads(
        (_REPO_ROOT / "experiments" / "seed" / "mini_story.json").read_text(
            encoding="utf-8"
        )
    )
    bad_self = json.loads(json.dumps(raw_mini))
    bad_self["character_pair"][0]["second_character"] = bad_self["character_pair"][0][
        "first_character"
    ]
    bad_self_file = tmp_path / "bad_self.json"
    bad_self_file.write_text(json.dumps(bad_self, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="khác nhau"):
        seed_book(bad_self_file, database_path=tmp_path / "bad_self.db")


def test_ui_static_safety_and_node_dom_behavior() -> None:
    """8. Kiểm tĩnh DOM an toàn và dựng thử DOM bằng Node vm cho phác họa và trang Kiểm tra.

    Thẻ đôi và xưng hô trên thẻ nhân vật: test_ui_character_relations_8c8.py."""
    characters_js = (_REPO_ROOT / "web" / "js" / "characters.js").read_text(
        encoding="utf-8"
    )
    address_terms_js = (_REPO_ROOT / "web" / "js" / "address_terms.js").read_text(
        encoding="utf-8"
    )
    findings_js = (_REPO_ROOT / "web" / "js" / "findings.js").read_text(
        encoding="utf-8"
    )

    for src in (characters_js, address_terms_js, findings_js):
        assert "innerHTML" not in src
        assert "outerHTML" not in src
        assert "insertAdjacentHTML" not in src
        assert ".style." not in src

    assert "/character_pairs" in characters_js
    assert "ADDRESS_TERM_SITUATION" not in address_terms_js

    node_bin = shutil.which("node")
    assert node_bin is not None, "Cần Node.js để kiểm thử DOM giao diện"

    card_schema = load_character_card_schema()
    script = r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

function makeClassList(el) {
  const set = new Set();
  return {
    add: (...names) => {
      for (const n of names) {
        if (!n) continue;
        for (const p of String(n).split(/\s+/)) if (p) set.add(p);
      }
      el._className = Array.from(set).join(" ");
    },
    remove: (...names) => {
      for (const n of names) set.delete(n);
      el._className = Array.from(set).join(" ");
    },
    toggle: (n, force) => {
      const has = set.has(n);
      const next = force !== undefined ? Boolean(force) : !has;
      if (next) set.add(n);
      else set.delete(n);
      el._className = Array.from(set).join(" ");
      return next;
    },
    contains: (n) => set.has(n),
  };
}

function createEl(tagName) {
  const el = {
    tagName: String(tagName || "").toUpperCase(),
    children: [],
    attrs: {},
    listeners: {},
    textContent: "",
    value: "",
    type: "",
    disabled: false,
    _className: "",
    dataset: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] ?? null; },
    appendChild(c) {
      if (c && c._isFragment) {
        for (const fc of c.children) this.children.push(fc);
      } else {
        this.children.push(c);
      }
      return c;
    },
    replaceChildren(...nodes) {
      this.children = [];
      for (const n of nodes) this.appendChild(n);
    },
    addEventListener(evt, fn) {
      if (!this.listeners[evt]) this.listeners[evt] = [];
      this.listeners[evt].push(fn);
    },
    click() {
      for (const fn of (this.listeners.click || [])) fn({ target: this, preventDefault() {} });
    },
    dispatchEvent(evt) {
      for (const fn of (this.listeners[evt.type] || [])) fn(evt);
    },
    focus() {},
  };
  Object.defineProperty(el, "className", {
    get() { return el._className; },
    set(v) {
      el._className = String(v || "");
      el.classList = makeClassList(el);
      el.classList.add(el._className);
    },
  });
  Object.defineProperty(el, "options", {
    get() { return this.children.filter((c) => c && c.tagName === "OPTION"); },
  });
  el.classList = makeClassList(el);
  return el;
}

function walkText(node) {
  if (!node) return "";
  let out = node.textContent || "";
  for (const c of (node.children || [])) out += "\n" + walkText(c);
  return out;
}

function findAll(node, pred, out = []) {
  if (!node) return out;
  if (pred(node)) out.push(node);
  for (const c of (node.children || [])) findAll(c, pred, out);
  return out;
}

const schemaJson = JSON.parse(process.env.TEST_CARD_SCHEMA);
const ctx = {
  console,
  setTimeout: () => 0,
  clearTimeout: () => {},
  document: {
    createElement: createEl,
    createElementNS: (_ns, tag) => createEl(tag),
    createTextNode: (t) => ({ tagName: "#TEXT", textContent: String(t), children: [] }),
    createDocumentFragment: () => ({ _isFragment: true, children: [], appendChild(c) { this.children.push(c); return c; } }),
  },
  _WORLD_TRASH_ICON_PATHS: [],
  _WORLD_EDIT_ICON_PATHS: [],
  _createWorldSvgIcon: () => createEl("svg"),
  openModal: () => {},
  closeModal: () => {},
  showToast: () => {},
  renderCharactersSubsection: undefined,
  callApi: async (url) => {
    if (url.includes("character_card_schema")) return schemaJson;
    return {};
  },
};

vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.env.CHARS_JS, "utf8"), ctx);
vm.runInContext(fs.readFileSync(process.env.ADDR_JS, "utf8"), ctx);
vm.runInContext(fs.readFileSync(process.env.FINDINGS_JS, "utf8"), ctx);

(async () => {
  // 7.15b Phần A.2: nhân vật extra chưa có snapshot không hiện identity cũ
  assert.strictEqual(
    ctx._buildCharacterShortDescText({ tier: "extra", core_json: { snapshot: "", identity: "Identity cũ không được hiện" } }, schemaJson),
    ""
  );
  assert.strictEqual(
    ctx._buildCharacterShortDescText({ tier: "extra", core_json: { identity: "Identity cũ không được hiện" } }, schemaJson),
    ""
  );
  assert.strictEqual(
    ctx._buildCharacterShortDescText({ tier: "extra", core_json: { snapshot: "  Người đưa thư  ", identity: "Cũ" } }, schemaJson),
    "Người đưa thư"
  );

  // 3. Trang Kiểm tra: một dòng Sổ đã đổi của relation không còn độ ấm
  const ledgerState = { cardSchema: schemaJson, storyFacts: [], characters: [] };
  const relSummaryPair = ctx._lgDescribeEntry(
    {
      kind: "pair",
      closeRow: { target_table: "relation", before_json: JSON.stringify({ note: "Thân thiết" }) },
      insertRow: { target_table: "relation", after_json: JSON.stringify({ note: "Xa cách" }) },
    },
    ledgerState
  );
  assert.strictEqual(`${relSummaryPair.before} → ${relSummaryPair.after}`, "Thân thiết → Xa cách");
  const relSummaryAdd = ctx._lgDescribeEntry(
    {
      kind: "single",
      row: { target_table: "relation", action: "insert", after_json: JSON.stringify({ note: "" }) },
    },
    ledgerState
  );
  assert.strictEqual(relSummaryAdd.after, "");
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
"""
    node_env = {
        "TEST_CARD_SCHEMA": json.dumps(card_schema, ensure_ascii=False),
        "CHARS_JS": str(_REPO_ROOT / "web" / "js" / "characters.js"),
        "ADDR_JS": str(_REPO_ROOT / "web" / "js" / "address_terms.js"),
        "FINDINGS_JS": str(_REPO_ROOT / "web" / "js" / "findings.js"),
    }
    if "SystemRoot" in os.environ:
        node_env["SystemRoot"] = os.environ["SystemRoot"]
    proc = subprocess.run(
        [node_bin, "-e", script],
        env=node_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, f"Node UI check failed:\n{proc.stderr}\n{proc.stdout}"


def test_character_pair_rejects_early_valid_from_day_and_is_atomic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """7.15b Phần A.4: valid_from_day < ngày mở hiện tại bị từ chối 4xx và lưu thẻ đôi là một giao dịch."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách A4"}).json()["id"]
    lan = client.post(f"/api/books/{book_id}/characters", json={"name": "Lan"}).json()
    minh = client.post(f"/api/books/{book_id}/characters", json={"name": "Minh"}).json()

    created = client.post(
        f"/api/books/{book_id}/character_pairs",
        json={
            "first_character_id": lan["id"],
            "second_character_id": minh["id"],
            "shared_history": "Gặp nhau ở sân ga.",
            "first_to_second": {"bond_role": "Bạn học", "note": "Thân thiết", "valid_from_day": 10},
            "second_to_first": {"bond_role": "Bạn học", "note": "Quý mến", "valid_from_day": 10},
        },
    )
    assert created.status_code == 201
    pair = created.json()

    # 1. Ca âm: valid_from_day = 9 < 10 -> lỗi 400, không đóng hàng cũ, không đổi shared_history
    early_res = client.put(
        f"/api/character_pairs/{pair['id']}",
        json={
            "shared_history": "Sẽ bị rollback",
            "first_to_second": {"bond_role": "Bạn học", "note": "Xa cách", "valid_from_day": 9},
        },
    )
    assert 400 <= early_res.status_code < 500
    after_early = client.get(f"/api/character_pairs/{pair['id']}").json()
    assert after_early["shared_history"] == "Gặp nhau ở sân ga."
    assert after_early["first_to_second"]["note"] == "Thân thiết"
    assert after_early["first_to_second"]["valid_from_day"] == 10
    assert after_early["first_to_second"]["history"] == []

    # 2. Ca dương: bằng (=10) và lớn hơn (>10) vẫn đóng cũ mở mới như hiện nay
    same_day_res = client.put(
        f"/api/character_pairs/{pair['id']}",
        json={
            "first_to_second": {"bond_role": "Bạn học", "note": "Hơi ngượng", "valid_from_day": 10},
        },
    )
    assert same_day_res.status_code == 200
    assert len(same_day_res.json()["first_to_second"]["history"]) == 1

    later_day_res = client.put(
        f"/api/character_pairs/{pair['id']}",
        json={
            "first_to_second": {"bond_role": "Bạn học", "note": "Bình thường lại", "valid_from_day": 12},
        },
    )
    assert later_day_res.status_code == 200
    assert later_day_res.json()["first_to_second"]["valid_from_day"] == 12
    assert len(later_day_res.json()["first_to_second"]["history"]) == 2

    # 3. Giao dịch nguyên tử: nếu bước ghi chiều thứ hai lỗi thì lịch sử chung và chiều thứ nhất rollback sạch
    from app.world import character_pair as cp_mod

    conn = open_database(client.app.state.database_path)
    try:
        orig_sync = cp_mod._sync_direction_relation_in_tx
        calls = {"n": 0}

        def _fail_second_sync(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("Lỗi giả lập ở chiều thứ hai")
            return orig_sync(*args, **kwargs)

        monkeypatch.setattr(cp_mod, "_sync_direction_relation_in_tx", _fail_second_sync)
        with pytest.raises(RuntimeError, match="Lỗi giả lập ở chiều thứ hai"):
            update_character_pair(
                conn,
                pair["id"],
                {
                    "shared_history": "Không được ghi khi rollback",
                    "first_to_second": {"note": "Chiều 1 sẽ rollback", "valid_from_day": 15},
                    "second_to_first": {"note": "Chiều 2 sẽ nổ", "valid_from_day": 15},
                },
            )
        reloaded = get_character_pair(conn, pair["id"])
        assert reloaded is not None
        assert reloaded["shared_history"] == "Gặp nhau ở sân ga."
        assert reloaded["first_to_second"]["note"] == "Bình thường lại"
        assert reloaded["second_to_first"]["note"] == "Quý mến"

        # create_character_pair cũng rollback trọn vẹn (không để lại character_pair hay chiều 1)
        hai = client.post(f"/api/books/{book_id}/characters", json={"name": "Hải"}).json()
        calls["n"] = 0
        with pytest.raises(RuntimeError, match="Lỗi giả lập ở chiều thứ hai"):
            create_character_pair(
                conn,
                book_id,
                {
                    "first_character_id": lan["id"],
                    "second_character_id": hai["id"],
                    "shared_history": "Sẽ bị rollback",
                    "first_to_second": {"bond_role": "Đồng nghiệp", "note": "Mở thử"},
                    "second_to_first": {"bond_role": "Đồng nghiệp", "note": "Sẽ nổ"},
                },
            )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM character_pair WHERE book_id = ? AND (first_character_id = ? OR second_character_id = ?)",
                (book_id, hai["id"], hai["id"]),
            ).fetchone()[0]
            == 0
        )
        assert list_relations(conn, book_id, from_character_id=lan["id"], to_character_id=hai["id"], open_only=False) == []
    finally:
        conn.close()

