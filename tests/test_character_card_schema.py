"""Kiểm thử một nguồn sự thật cho hồ sơ nhân vật 5 mảng (character_card.toml, API, trần theo hạng/giới tính, migration 016 và gói ngữ cảnh)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
import tomllib
from typing import Any
import unicodedata

from fastapi.testclient import TestClient
import httpx
import pytest

import app.world.character_card as character_card_module
from app.context_pack import build_context_pack
from app.main import create_app
from app.pipeline.outline import check_outline
from app.pipeline.writing_run import create_writing_run
from app.pipeline.writing_step import list_writing_steps
from app.storage.database import apply_migrations, open_database
from app.storage.library import create_book, create_chapter
from app.world import (
    VALID_REGIONAL_VOICES,
    create_character,
    create_character_core_version,
    create_state_row,
    get_character_core_version,
    list_character_core_versions,
    list_characters,
    load_character_card_schema,
    search_memory,
    update_chapter_context,
    update_character,
    update_setting_profile,
)
from tests.beats_helpers import make_beat

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REAL_TOML_PATH = _REPO_ROOT / "app" / "world" / "character_card.toml"
_NAMING_MD_PATH = _REPO_ROOT / "NAMING.md"
_STORAGE_DIR = _REPO_ROOT / "app" / "storage"
_SAMPLE_PW = "MatKhau-Test-NV02b"


@pytest.fixture(autouse=True)
def _reset_schema_cache() -> Any:
    character_card_module._clear_character_card_schema_cache()
    yield
    character_card_module._clear_character_card_schema_cache()


def _make_auth_client(tmp_path: Path) -> TestClient:
    db_path = tmp_path / "novelapp.db"
    cfg_path = tmp_path / "config.toml"
    client = TestClient(create_app(db_path, config_path=cfg_path))
    res = client.post("/api/auth/setup", json={"password": _SAMPLE_PW})
    assert res.status_code == 204
    return client


def _copy_schema_toml(tmp_path: Path) -> Path:
    dest = tmp_path / "character_card.toml"
    dest.write_text(_REAL_TOML_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    return dest


def _seed_v15_database(db_path: Path, mig_temp_dir: Path) -> sqlite3.Connection:
    mig_temp_dir.mkdir(parents=True, exist_ok=True)
    for mig in sorted((_STORAGE_DIR / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 15:
            (mig_temp_dir / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    raw_conn = sqlite3.connect(str(db_path))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript((_STORAGE_DIR / "schema.sql").read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    ver = apply_migrations(raw_conn, mig_temp_dir)
    assert ver == 15
    return raw_conn


# ---------------------------------------------------------------------------
# 31a — Tải file thật & cấu trúc đầy đủ
# ---------------------------------------------------------------------------


def test_real_schema_loads_version_and_top_level_keys() -> None:
    schema = load_character_card_schema()
    assert schema["version"] == 5
    assert schema["card_label"] == "Hồ sơ nhân vật"
    assert schema["scene_trace_limit"] == 3
    assert set(schema.keys()) == {
        "version",
        "card_label",
        "scene_trace_limit",
        "fields",
        "snapshot",
        "tiers",
        "state",
        "goal",
        "relation",
        "card_suggest",
        "proposals",
    }
    assert schema["card_suggest"]["role_word_threshold"] == 3
    assert len(schema["card_suggest"]["role_words"]) == 34
    assert list(schema["state"]["attrs"].keys()) == [
        "location",
        "body",
        "possession",
        "mood",
        "preoccupation",
        "role",
        "appearance",
        "habit",
        "skill",
        "world_knowhow",
        "other",
    ]
    assert list(schema["goal"]["status_labels"].keys()) == ["achieved", "failed", "abandoned"]
    assert set(schema["relation"].keys()) == {
        "label",
        "note",
        "shared_history_label",
        "shared_history_hint",
        "bond_role_label",
        "bond_role_hint",
        "attitude_label",
        "attitude_hint",
        "address_label",
    }


def test_real_schema_26_fields_order_hints_and_removed_keys() -> None:
    schema = load_character_card_schema()
    fields = schema["fields"]
    assert len(fields) == 5
    field_keys = [f["key"] for f in fields]
    assert field_keys == [
        "identity",
        "knowledge_voice",
        "inner_nature",
        "appearance",
        "backstory",
    ]
    for f in fields:
        assert f["label"]
        assert unicodedata.is_normalized("NFC", f["label"])
        assert f["hint"]
        assert unicodedata.is_normalized("NFC", f["hint"])
        assert f["tiers"] == ["main", "support"]
        assert f["send_mode"] in {"always", "select", "pov_only"}
        assert "Ghi gì:" in f["hint"]
        assert "Không ghi:" in f["hint"]
        assert "Ví dụ:" not in f["hint"]
        assert "**" not in f["hint"] and "`" not in f["hint"]

    assert schema["snapshot"]["label"] == "Phác họa ngắn"
    assert schema["snapshot"]["max_chars"] == 400
    assert "Ghi gì:" in schema["snapshot"]["hint"]


def test_real_schema_three_tiers_limits_and_fields() -> None:
    schema = load_character_card_schema()
    tiers = schema["tiers"]
    assert list(tiers.keys()) == ["main", "support", "extra"]
    for tier_meta in tiers.values():
        assert tier_meta["label"]
        assert unicodedata.is_normalized("NFC", tier_meta["label"])

    by_key = {f["key"]: f for f in schema["fields"]}
    assert by_key["identity"]["max_chars"] == {"main": 1500, "support": 1000}
    assert by_key["knowledge_voice"]["max_chars"] == {"main": 2500, "support": 1500}
    assert by_key["inner_nature"]["max_chars"] == {"main": 3000, "support": 1500}
    assert by_key["appearance"]["max_chars"] == {"main": 600, "support": 400}
    assert by_key["appearance"]["max_chars_female"] == {"main": 2500, "support": 2000}
    assert by_key["backstory"]["max_chars"] == {"main": 2000, "support": 1000}


# ---------------------------------------------------------------------------
# 31b — Test canh: NAMING.md
# ---------------------------------------------------------------------------


def test_guard_all_schema_keys_documented_in_naming_md() -> None:
    schema = load_character_card_schema()
    raw_naming = _NAMING_MD_PATH.read_text(encoding="utf-8")
    before_sec5 = re.split(r"^##\s+5\.", raw_naming, maxsplit=1, flags=re.MULTILINE)[0]
    backtick_tokens: set[str] = set()
    for span in re.findall(r"`([^`]+)`", before_sec5):
        for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", span):
            backtick_tokens.add(token)

    for f in schema["fields"]:
        assert f["key"] in backtick_tokens
    assert "snapshot" in backtick_tokens
    for tier_key in schema["tiers"]:
        assert tier_key in backtick_tokens
    for attr_key in schema["state"]["attrs"]:
        assert attr_key in backtick_tokens
    for status_key in schema["goal"]["status_labels"]:
        assert status_key in backtick_tokens


# ---------------------------------------------------------------------------
# 31c, 31d, 31e — Đọc bản sao, đổi nhãn qua API, thêm/bỏ khóa, bắt cấu hình sai
# ---------------------------------------------------------------------------


def test_api_character_card_schema_auth_and_payload(tmp_path: Path) -> None:
    unauth = TestClient(create_app(tmp_path / "unauth.db", config_path=tmp_path / "cfg.toml"))
    assert unauth.get("/api/character_card_schema").status_code == 401

    client = _make_auth_client(tmp_path)
    res = client.get("/api/character_card_schema")
    assert res.status_code == 200
    assert res.json() == load_character_card_schema()


def test_api_reflects_label_change_in_toml_copy_without_code_edit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy_path = _copy_schema_toml(tmp_path)
    updated_text = copy_path.read_text(encoding="utf-8").replace(
        'label = "Thông tin cơ bản"',
        'label = "Giới thiệu đổi tên"',
        1,
    )
    assert 'label = "Giới thiệu đổi tên"' in updated_text
    copy_path.write_text(updated_text, encoding="utf-8")

    monkeypatch.setattr(character_card_module, "_DEFAULT_SCHEMA_PATH", copy_path)
    character_card_module._clear_character_card_schema_cache()

    client = _make_auth_client(tmp_path)
    res = client.get("/api/character_card_schema")
    assert res.status_code == 200
    fields = res.json()["fields"]
    identity_field = next(f for f in fields if f["key"] == "identity")
    assert identity_field["label"] == "Giới thiệu đổi tên"


def test_schema_cache_uses_mtime_and_reloads_when_modified(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy_path = _copy_schema_toml(tmp_path)
    real_loads = tomllib.loads
    load_count = 0

    def _counting_loads(s: str) -> dict[str, Any]:
        nonlocal load_count
        load_count += 1
        return real_loads(s)

    monkeypatch.setattr(tomllib, "loads", _counting_loads)

    first = load_character_card_schema(copy_path)
    second = load_character_card_schema(copy_path)
    assert first == second
    assert load_count == 1

    edited = copy_path.read_text(encoding="utf-8").replace(
        'card_label = "Hồ sơ nhân vật"',
        'card_label = "Thẻ nhân vật sửa"',
        1,
    )
    copy_path.write_text(edited, encoding="utf-8")
    stat = copy_path.stat()
    os.utime(copy_path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))

    reloaded = load_character_card_schema(copy_path)
    assert load_count == 2
    assert reloaded["card_label"] == "Thẻ nhân vật sửa"


def test_dynamic_field_add_and_remove_in_toml_controls_server_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy_path = _copy_schema_toml(tmp_path)
    original_text = copy_path.read_text(encoding="utf-8")
    injected_field = (
        '\n[[fields]]\n'
        'key = "test_extra_trait"\n'
        'label = "Nét thử nghiệm"\n'
        'hint = "Ghi gì: thử"\n'
        'tiers = ["main"]\n'
        'send_mode = "always"\n'
        'max_chars = { main = 500 }\n\n'
    )
    modified_text = original_text.replace("[snapshot]\n", injected_field + "[snapshot]\n", 1)
    assert 'key = "test_extra_trait"' in modified_text
    copy_path.write_text(modified_text, encoding="utf-8")

    monkeypatch.setattr(character_card_module, "_DEFAULT_SCHEMA_PATH", copy_path)
    character_card_module._clear_character_card_schema_cache()

    conn = open_database(tmp_path / "dynamic.db")
    try:
        book_id = int(create_book(conn, "Sách động")["id"])
        created = create_character(
            conn,
            book_id,
            {"name": "An", "tier": "main", "core_json": {"test_extra_trait": "giữ lời hứa"}},
        )
        assert created["core_json"]["test_extra_trait"] == "giữ lời hứa"

        # Xóa khóa giả khỏi bản sao TOML -> máy chủ phải từ chối
        copy_path.write_text(original_text, encoding="utf-8")
        stat = copy_path.stat()
        os.utime(copy_path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
        with pytest.raises(ValueError, match="test_extra_trait"):
            create_character(
                conn,
                book_id,
                {"name": "Bình", "tier": "main", "core_json": {"test_extra_trait": "abc"}},
            )
    finally:
        conn.close()


def test_schema_validation_rejects_duplicate_field_key_and_negative_cap(tmp_path: Path) -> None:
    copy_path = _copy_schema_toml(tmp_path)
    dup = copy_path.read_text(encoding="utf-8").replace(
        'key = "backstory"',
        'key = "identity"',
        1,
    )
    copy_path.write_text(dup, encoding="utf-8")
    with pytest.raises(ValueError, match="identity"):
        load_character_card_schema(copy_path)

    copy_neg = tmp_path / "neg.toml"
    neg_text = _REAL_TOML_PATH.read_text(encoding="utf-8").replace(
        "max_chars = { main = 1500, support = 1000 }",
        "max_chars = { main = -1, support = 1000 }",
        1,
    )
    copy_neg.write_text(neg_text, encoding="utf-8")
    with pytest.raises(ValueError, match="max_chars"):
        load_character_card_schema(copy_neg)


# ---------------------------------------------------------------------------
# 31f — Trần ký tự từng mảng và hộp ba ý
# ---------------------------------------------------------------------------


def test_main_tier_core_and_look_caps_warn_only(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "caps_main.db")
    try:
        book_id = int(create_book(conn, "Sách trần main")["id"])
        ok = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "core_json": {
                    "identity": "a" * 1500,
                    "appearance": "c" * 600,
                },
            },
        )
        assert len(ok["core_json"]["identity"]) == 1500
        assert len(ok["core_json"]["appearance"]) == 600
        assert ok["card_warnings"] == []

        over_core = update_character(conn, int(ok["id"]), {"core_json": {"identity": "a" * 1501}})
        assert len(over_core["core_json"]["identity"]) == 1501
        assert over_core["card_warnings"] == [{"field": "identity", "chars": 1501, "cap": 1500}]

        over_both = update_character(conn, int(ok["id"]), {"core_json": {"appearance": "c" * 601}})
        assert len(over_both["core_json"]["appearance"]) == 601
        assert over_both["card_warnings"] == [
            {"field": "identity", "chars": 1501, "cap": 1500},
            {"field": "appearance", "chars": 601, "cap": 600},
        ]
    finally:
        conn.close()


def test_support_tier_core_and_look_caps_warn_only(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "caps_sup.db")
    try:
        book_id = int(create_book(conn, "Sách trần support")["id"])
        ok = create_character(
            conn,
            book_id,
            {
                "name": "Minh",
                "tier": "support",
                "core_json": {
                    "identity": "a" * 1000,
                    "appearance": "d" * 400,
                },
            },
        )
        assert len(ok["core_json"]["identity"]) == 1000
        assert ok["card_warnings"] == []

        over_core = update_character(conn, int(ok["id"]), {"core_json": {"identity": "a" * 1001}})
        assert len(over_core["core_json"]["identity"]) == 1001
        assert over_core["card_warnings"] == [{"field": "identity", "chars": 1001, "cap": 1000}]

        over_both = update_character(conn, int(ok["id"]), {"core_json": {"appearance": "d" * 401}})
        assert len(over_both["core_json"]["appearance"]) == 401
        assert over_both["card_warnings"] == [
            {"field": "identity", "chars": 1001, "cap": 1000},
            {"field": "appearance", "chars": 401, "cap": 400},
        ]
    finally:
        conn.close()


def test_extra_tier_core_and_look_caps_warn_only(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "caps_extra.db")
    try:
        book_id = int(create_book(conn, "Sách trần extra")["id"])
        ok = create_character(
            conn,
            book_id,
            {
                "name": "Khách",
                "tier": "extra",
                "core_json": {"snapshot": "b" * 400},
            },
        )
        assert len(ok["core_json"]["snapshot"]) == 400
        assert ok["card_warnings"] == []

        over_snap = update_character(conn, int(ok["id"]), {"core_json": {"snapshot": "b" * 401}})
        assert len(over_snap["core_json"]["snapshot"]) == 401
        assert over_snap["card_warnings"] == [{"field": "snapshot", "chars": 401, "cap": 400}]
    finally:
        conn.close()


def test_tier_downgrade_preserves_hidden_core_and_look_fields_without_cap_penalty(
    tmp_path: Path,
) -> None:
    conn = open_database(tmp_path / "downgrade.db")
    try:
        book_id = int(create_book(conn, "Sách hạ bậc")["id"])
        c = create_character(
            conn,
            book_id,
            {
                "name": "Ngọc",
                "tier": "main",
                "core_json": {"inner_nature": "s" * 500, "appearance": "m" * 300},
            },
        )
        down = update_character(conn, int(c["id"]), {"tier": "extra"})
        assert down["core_json"]["inner_nature"] == "s" * 500
        assert down["core_json"]["appearance"] == "m" * 300

        edited = update_character(
            conn,
            int(c["id"]),
            {"core_json": {"snapshot": "y" * 150}},
        )
        assert edited["core_json"]["inner_nature"] == "s" * 500
        assert edited["core_json"]["appearance"] == "m" * 300
        assert edited["card_warnings"] == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 31h — Bỏ role; regional_voice chỉ nhận standard
# ---------------------------------------------------------------------------


def test_character_rejects_role_and_non_standard_regional_voice(tmp_path: Path) -> None:
    assert VALID_REGIONAL_VOICES == frozenset({"standard"})
    conn = open_database(tmp_path / "voice_role.db")
    try:
        book_id = int(create_book(conn, "Sách bỏ role")["id"])
        update_setting_profile(conn, book_id, {"temporal_era": "contemporary_modern"})

        with pytest.raises(ValueError, match="'role'"):
            create_character(conn, book_id, {"name": "Lan", "role": "Chính"})

        for bad_voice in ("southern", "central", "northern", "", None, 123):
            with pytest.raises(ValueError, match="regional_voice"):
                create_character(conn, book_id, {"name": "Lan", "regional_voice": bad_voice})

        ok = create_character(conn, book_id, {"name": "Lan", "regional_voice": "standard"})
        assert ok["regional_voice"] == "standard"
        assert ok["role"] == ""

        with pytest.raises(ValueError, match="'role'"):
            update_character(conn, int(ok["id"]), {"role": "Phụ"})
        with pytest.raises(ValueError, match="regional_voice"):
            update_character(conn, int(ok["id"]), {"regional_voice": "southern"})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 31j — Migration 015 -> 016 -> 041: làm sạch khóa cũ, sửa regional_voice, giữ FTS
# ---------------------------------------------------------------------------


def test_migration_015_to_016_cleans_old_keys_resets_voice_and_keeps_fts(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "upgrade_015.db"
    raw_conn = _seed_v15_database(db_path, tmp_path / "migs_v15")

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v15', 'Kiểm nâng cấp 016', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 0)"
    )
    book_id = int(cur_book.lastrowid)
    old_core = json.dumps(
        {
            "identity": "Thợ rèn",
            "appearance": "Vai rộng, tay chai",
            "competence": "Rèn kiếm giỏi",
            "attitude_to_main": "Nghi ngờ từ đầu",
            "backstory": "Từng học nghề ở kinh thành",
        },
        ensure_ascii=False,
    )
    cur_char = raw_conn.execute(
        "INSERT INTO character (book_id, name, aliases, tier, core_json, regional_voice, notes, deleted) "
        "VALUES (?, 'Minh', '[]', 'main', ?, 'southern', '', 0)",
        (book_id, old_core),
    )
    char_id = int(cur_char.lastrowid)

    for old_field, val in (
        ("identity", "Thợ rèn"),
        ("appearance", "Vai rộng"),
        ("competence", "Rèn kiếm"),
        ("attitude_to_main", "Nghi ngờ"),
    ):
        raw_conn.execute(
            "INSERT INTO character_core_version ("
            "character_id, field, value, valid_from_day, change_reason, source, confirmed, created_at"
            ") VALUES (?, ?, ?, 1, 'v15', 'manual', 1, '2026-01-01T00:00:00Z')",
            (char_id, old_field, val),
        )

    # state_row.attr_key = 'appearance' PHẢI được giữ lại (khác core_json.appearance)
    raw_conn.execute(
        "INSERT INTO state_row ("
        "book_id, subject_character_id, attr_key, value, valid_from_day, from_chapter_number, pinned, source, created_at"
        ") VALUES (?, ?, 'appearance', 'Áo sờn vai', 1, 1, 1, 'manual', '2026-01-01T00:00:00Z')",
        (book_id, char_id),
    )
    raw_conn.commit()
    raw_conn.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        chars = list_characters(conn, book_id)
        assert len(chars) == 1
        assert chars[0]["regional_voice"] == "standard"
        assert chars[0]["core_json"] == {
            "identity": "Thợ rèn",
            "backstory": "Từng học nghề ở kinh thành",
        }

        core_vers = list_character_core_versions(conn, char_id)
        assert [v["field"] for v in core_vers] == ["identity"]

        # FTS5 & state_row.attr_key='appearance' còn nguyên và tìm được
        fts_hits = search_memory(conn, book_id, "Áo sờn vai")
        assert len(fts_hits) == 1 and fts_hits[0]["target_table"] == "state_row"

        # CHECK danh sách của field đã bỏ: tạo được character_core_version với field='backstory'
        ver_new = create_character_core_version(
            conn,
            char_id,
            {"field": "backstory", "value": "Chuyện cũ", "valid_from_day": 2, "source": "manual"},
        )
        assert get_character_core_version(conn, int(ver_new["id"]))["field"] == "backstory"

        # Trigger FTS vẫn chạy trên state_row mới
        create_state_row(
            conn,
            book_id,
            {"subject_character_id": char_id, "attr_key": "mood", "value": "Cảnh giác cao độ"},
        )
        assert len(search_memory(conn, book_id, "Cảnh giác")) == 1
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 31k — Gói ngữ cảnh & outline prompt_version
# ---------------------------------------------------------------------------


def test_context_pack_drops_role_and_regional_voice_and_uses_prompt_label(
    tmp_path: Path,
) -> None:
    conn = open_database(tmp_path / "ctx_pack.db")
    try:
        book_id = int(create_book(conn, "Sách gói ngữ cảnh")["id"])
        lan = create_character(
            conn,
            book_id,
            {
                "name": "Lan",
                "tier": "main",
                "regional_voice": "standard",
                "core_json": {
                    "identity": "thợ may phố cổ",
                    "knowledge_voice": "nói chậm rãi",
                    "inner_nature": "giữ tiệm may của mẹ",
                },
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
        ch = create_chapter(conn, book_id, "Chương 1")
        update_chapter_context(conn, int(ch["id"]), {"present_character_ids": [int(lan["id"])]})
        for role_name in ("outline", "draft"):
            pack = build_context_pack(conn, int(ch["id"]), role_name, budget_chars=50000)
            text = pack["text"]
            assert "Vai trò:" not in text
            assert "Giọng vùng:" not in text
            assert "Là ai:" not in text
            assert "Thông tin cơ bản: thợ may phố cổ" in text
            assert "Vốn sống và cách thể hiện: nói chậm rãi" in text
            if role_name == "outline":
                assert "Tính nết và điều theo đuổi: giữ tiệm may của mẹ" in text
            else:
                assert "Tính nết và điều theo đuổi:" not in text
    finally:
        conn.close()


def test_context_pack_reflects_modified_prompt_label_from_toml(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy_path = _copy_schema_toml(tmp_path)
    edited = copy_path.read_text(encoding="utf-8").replace(
        'label = "Thông tin cơ bản"',
        'label = "Thân thế"',
        1,
    )
    copy_path.write_text(edited, encoding="utf-8")
    monkeypatch.setattr(character_card_module, "_DEFAULT_SCHEMA_PATH", copy_path)
    character_card_module._clear_character_card_schema_cache()

    conn = open_database(tmp_path / "ctx_dyn.db")
    try:
        book_id = int(create_book(conn, "Sách động nhãn AI")["id"])
        create_character(
            conn,
            book_id,
            {"name": "Minh", "tier": "main", "core_json": {"identity": "người gác đèn"}},
        )
        ch = create_chapter(conn, book_id, "Chương 1")
        pack = build_context_pack(conn, int(ch["id"]), "outline", budget_chars=50000)
        assert "Thân thế: người gác đèn" in pack["text"]
    finally:
        conn.close()


def test_outline_step_records_character_card_toml_version_and_custom_tag_dicts(
    tmp_path: Path,
) -> None:
    conn = open_database(tmp_path / "outline_ver.db")
    try:
        book_id = int(create_book(conn, "Sách outline version")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        ch = create_chapter(conn, book_id, "Chương 1")

        def _beat(setup: str, because: str, turn: str) -> dict[str, Any]:
            return make_beat(
                setup,
                actors=[f"C-{lan['id']}"],
                because=because,
            )

        sample_outline = {
            "chapter_goal": "Lan đòi lại món nợ cũ ở chợ sớm.",
            "time_plan": {"gap_days": 1, "certainty": "exact", "note": "Buổi sáng"},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "morning",
                    "location": "Chợ sớm",
                    "pov": f"C-{lan['id']}",
                    "present": [f"C-{lan['id']}"],
                    "purpose": "Mở đầu xung đột đòi nợ.",
                    "beats": [
                        _beat("Lan mở sạp hàng buổi sớm.", "", "Thấy chủ nợ đi tới"),
                        _beat("Chủ nợ nhắc lại khoản vay cũ.", "vì cần tiền gấp", "Lan né ánh nhìn"),
                        _beat("Lan hẹn trả trước tối nay.", "vì không muốn ầm ĩ", "Chủ nợ đồng ý rời đi"),
                        _beat("Lan kiểm lại hòm tiền chỉ còn nửa.", "vì chợ vắng khách", "Quyết định hỏi mượn bác"),
                    ],
                },
                {
                    "scene_index": 2,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "afternoon",
                    "location": "Tiệm may",
                    "pov": f"C-{lan['id']}",
                    "present": [f"C-{lan['id']}"],
                    "purpose": "Lan kiểm kê sổ vải để xoay tiền trả nợ.",
                    "beats": [
                        _beat("Lan khép cửa tiệm may buổi chiều.", "", "Nhớ ra cuốn sổ nợ cũ"),
                        _beat("Cô mở ngăn kéo tìm biên lai năm ngoái.", "vì nghi chủ nợ tính nhầm", "Thấy dấu mực đỏ gạch tên"),
                        _beat("Lan ghi lại từng khoản thu chi tháng này.", "vì cần số liệu rõ ràng", "Nhẩm ra vừa đủ trả phân nửa"),
                        _beat("Cô gấp gọn mảnh giấy kẹp vào túi áo.", "vì trời sắp sẩm tối", "Chuẩn bị sang nhà bác vay thêm"),
                    ],
                },
            ],
            "ends_on": {"kind": "hình ảnh", "text": "Hòm tiền mở nắp giữa sạp vắng."},
            "recall_queries": ["Khoản nợ cũ từ đâu mà có?"],
            "proposals": {
                "new_characters": [],
                "new_threads": [],
                "new_debts": [],
                "new_facts": [],
                "closes_act": False,
            },
        }
        assert check_outline(sample_outline, {f"C-{lan['id']}"}) == []

        ai_cfg = {
            "connection": {"first_token_timeout_s": 10, "stream_gap_timeout_s": 5, "retry_count": 0},
            "defaults": {"chat_model": "m1", "fallback_model": "", "embedding_model": ""},
            "provider": [
                {
                    "name": "mock",
                    "kind": "openai_compatible",
                    "base_url": "https://mock.local/v1",
                    "api_key": "sk-test",
                    "models": ["m1"],
                }
            ],
            "model": [{"name": "m1", "provider": "mock", "id": "mock-1", "max_output_tokens": 2048}],
        }

        captured_bodies: list[dict[str, Any]] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            captured_bodies.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"content": json.dumps(sample_outline, ensure_ascii=False)},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 50},
                },
            )

        run = create_writing_run(
            conn,
            int(ch["id"]),
            "Thử ghi version",
            config=ai_cfg,
            transport=httpx.MockTransport(_handler),
        )
        steps = [s for s in list_writing_steps(conn, chapter_id=int(ch["id"])) if s["writing_run_id"] == run["id"]]
        assert len(steps) == 1
        assert steps[0]["prompt_version"]["character_card.toml"] == 5
        assert "situation_tags.toml" not in steps[0]["prompt_version"]
        assert len(captured_bodies) == 1
    finally:
        conn.close()
