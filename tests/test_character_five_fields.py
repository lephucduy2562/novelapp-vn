"""Bộ kiểm thử GD7-NVF1: hồ sơ nhân vật năm mảng, hộp ba ý, khai một chỗ và gỡ quy tắc/nhãn."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from fastapi.testclient import TestClient
import pytest

import app.world.character_card as character_card_module
from app.context_pack import build_context_pack
from app.main import create_app
from app.pipeline import (
    build_brief_prompt,
    build_plan_unit_prompt,
    load_prompt_file,
)
from app.pipeline.role_prompt import format_card_field_placeholders
from app.preset import DEFAULT_PRESET, get_effective_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.world import (
    create_character,
    create_character_goal,
    create_foreshadow,
    create_plot_thread,
    create_plot_unit,
    create_state_row,
    create_story_fact,
    list_character_core_versions,
    list_characters,
    list_ledger_changes,
    list_proposals,
    load_character_card_schema,
    update_character,
    update_plot_unit,
    update_setting_profile,
)
from experiments.seed_book import _seed_book_with_stats
from tests.design_doc_helpers import read_design_doc

_REPO_ROOT = Path(__file__).resolve().parent.parent
_STORAGE_DIR = _REPO_ROOT / "app" / "storage"
_REAL_TOML_PATH = _REPO_ROOT / "app" / "world" / "character_card.toml"

_REMOVED_24_CARD_KEYS = (
    "long_goal",
    "values",
    "worldview",
    "fear",
    "pride",
    "thinking",
    "tactics",
    "under_pressure",
    "limits",
    "speech",
    "strengths",
    "weaknesses",
    "surprise_skill",
    "flaws",
    "blind_spots",
    "self_vs_actual",
    "look_build",
    "look_face",
    "look_hair",
    "look_eyes",
    "look_marks",
    "look_dress",
    "look_voice",
    "look_impression",
)


@pytest.fixture(autouse=True)
def _reset_schema_cache():
    character_card_module._clear_character_card_schema_cache()
    yield
    character_card_module._clear_character_card_schema_cache()


def _extract_design_prompt_frame(section_heading: str) -> str:
    text = read_design_doc("08_LOI_DAN_CAC_VAI.md")
    pattern = re.compile(
        rf"^{re.escape(section_heading)}\s.*?^```\n(.*?)^```",
        flags=re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(text)
    assert match is not None, f"Không tìm thấy khung lời dặn trong mục '{section_heading}'."
    return unicodedata.normalize("NFC", match.group(1).strip("\n"))


# ---------------------------------------------------------------------------
# Tiêu chí 3: Lời dặn outline v7, plan_unit v3 và gỡ situation_tags.toml
# ---------------------------------------------------------------------------


def test_c3_prompts_verbatim_and_situation_tags_removed() -> None:
    outline_body, outline_ver = load_prompt_file("outline.md")
    assert outline_ver == 8

    plan_unit_body, plan_unit_ver = load_prompt_file("plan_unit.md")
    assert plan_unit_ver == 3

    assert not (_REPO_ROOT / "app" / "pipeline" / "prompts" / "situation_tags.toml").exists()
    assert not (_REPO_ROOT / "app" / "world" / "choice_rule.py").exists()

    assert outline_body == _extract_design_prompt_frame("## 1.")
    assert plan_unit_body == _extract_design_prompt_frame("## 9.")


# ---------------------------------------------------------------------------
# Tiêu chí 4: Không còn choice_rule, situation_tag, custom_situation_tags, 24 khóa cũ
# ---------------------------------------------------------------------------


def test_c4_no_legacy_card_or_rule_or_tag_identifiers_remain() -> None:
    exempt_prompt_files = {
        _REPO_ROOT / "app" / "pipeline" / "prompts" / "card_suggest.md",
        _REPO_ROOT / "app" / "pipeline" / "prompts" / "update_state.md",
        _REPO_ROOT / "app" / "pipeline" / "prompts" / "CHANGELOG.md",
    }
    this_file = Path(__file__).resolve()
    migrations_dir = (_STORAGE_DIR / "migrations").resolve()

    legacy_tokens_re = re.compile(r"choice_rule|situation_tag|custom_situation_tags")
    quoted_old_key_re = re.compile(
        r"""['"](?:""" + "|".join(_REMOVED_24_CARD_KEYS) + r""")['"]\s*:"""
    )

    offenses: list[str] = []
    scan_roots = [
        _REPO_ROOT / "app",
        _REPO_ROOT / "web",
        _REPO_ROOT / "tests",
        _REPO_ROOT / "experiments" / "seed",
        _REPO_ROOT / "experiments" / "seed_book.py",
    ]
    allowed_suffixes = {".py", ".js", ".html", ".css", ".toml", ".sql", ".json"}

    files_to_scan: list[Path] = []
    for target in scan_roots:
        if target.is_file():
            files_to_scan.append(target)
        elif target.is_dir():
            for child in target.rglob("*"):
                if child.is_file() and child.suffix in allowed_suffixes:
                    if "__pycache__" in child.parts:
                        continue
                    files_to_scan.append(child)

    for file_path in sorted(files_to_scan):
        resolved = file_path.resolve()
        if resolved in exempt_prompt_files or resolved == this_file:
            continue
        if migrations_dir in resolved.parents:
            continue

        rel = file_path.relative_to(_REPO_ROOT).as_posix()
        lines = file_path.read_text(encoding="utf-8").splitlines()
        in_legacy_db_setup = False
        in_forbidden_block = False
        for idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if stripped.startswith("def "):
                in_legacy_db_setup = "migration" in stripped or "_seed_v" in stripped
                in_forbidden_block = False
            if "for forbidden in (" in line:
                in_forbidden_block = True

            is_test_file = rel.startswith("tests/")
            is_negative_or_exempt_test_line = is_test_file and (
                in_legacy_db_setup
                or in_forbidden_block
                or "not in " in line
                or "not re.search" in line
                or "disallowed" in line
                or "removed" in line
                or "forbidden" in line
                or stripped.startswith(("#", '"""', "assert "))
                or "test_c4_" in line
            )

            if in_forbidden_block and stripped.startswith("):"):
                in_forbidden_block = False

            if legacy_tokens_re.search(line) and not is_negative_or_exempt_test_line:
                offenses.append(f"{rel}:{idx} chứa từ khóa đã gỡ: {stripped}")

            if quoted_old_key_re.search(line) and not is_negative_or_exempt_test_line:
                if file_path not in exempt_prompt_files:
                    offenses.append(f"{rel}:{idx} dùng khóa hồ sơ cũ: {stripped}")

    assert offenses == [], "Phát hiện từ khóa cũ còn sót:\n" + "\n".join(offenses[:20])


# ---------------------------------------------------------------------------
# Tiêu chí 5: Migration 040 -> 041 và tương thích đọc/gói dữ liệu core_json cũ
# ---------------------------------------------------------------------------


def test_c5_migration_041_from_v40_and_legacy_core_json_safe(tmp_path: Path) -> None:
    migs_v40 = tmp_path / "migs_v40"
    migs_v40.mkdir()
    for mig in sorted((_STORAGE_DIR / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 40:
            (migs_v40 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "legacy_v40.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript((_STORAGE_DIR / "schema.sql").read_text(encoding="utf-8"))
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v40) == 40

    book_id = int(
        raw.execute(
            "INSERT INTO book (title, description, created_at, updated_at, deleted) "
            "VALUES ('Sách v40', '', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 0)"
        ).lastrowid
    )
    ch_id = int(
        raw.execute(
            "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương 1', 0)",
            (book_id,),
        ).lastrowid
    )
    ver_id = int(
        raw.execute(
            "INSERT INTO chapter_version (chapter_id, content, sha256, source, created_at) "
            "VALUES (?, 'Nội dung cũ.', 'legacysha', 'manual', '2026-01-01T00:00:00Z')",
            (ch_id,),
        ).lastrowid
    )
    arc_id = int(
        raw.execute(
            "INSERT INTO plot_unit (book_id, level, title, status) "
            "VALUES (?, 'arc', 'Arc 1', 'active')",
            (book_id,),
        ).lastrowid
    )
    act_id = int(
        raw.execute(
            "INSERT INTO plot_unit (book_id, parent_id, level, title, status) "
            "VALUES (?, ?, 'act', 'Hồi 1', 'active')",
            (book_id, arc_id),
        ).lastrowid
    )
    raw.execute("UPDATE chapter SET plot_unit_id = ? WHERE id = ?", (act_id, ch_id))

    legacy_core = json.dumps(
        {
            "identity": "Thư lại trẻ",
            "backstory": "Từng mất gia đình",
            "speech": "Nói ngắn gọn",
            "long_goal": "Tìm sự thật",
            "look_build": "Cao gầy",
        },
        ensure_ascii=False,
    )
    char_main_id = int(
        raw.execute(
            "INSERT INTO character (book_id, name, aliases, tier, core_json, regional_voice, notes, deleted) "
            "VALUES (?, 'Lan', '[]', 'main', ?, 'standard', '', 0)",
            (book_id, legacy_core),
        ).lastrowid
    )
    char_extra_id = int(
        raw.execute(
            "INSERT INTO character (book_id, name, aliases, tier, core_json, regional_voice, notes, deleted) "
            "VALUES (?, 'Bác Tư', '[]', 'extra', ?, 'standard', '', 0)",
            (book_id, json.dumps({"identity": "Lái đò", "look_impression": "Áo tơi cũ"})),
        ).lastrowid
    )
    raw.execute(
        "INSERT INTO setting_profile (book_id, pov_character_id) VALUES (?, ?)",
        (book_id, char_main_id),
    )
    rule_id = int(
        raw.execute(
            "INSERT INTO choice_rule (character_id, when_tags, when_text, then_text, created_at) "
            "VALUES (?, '[\"private\"]', 'Ở riêng', 'Im lặng', '2026-01-01T00:00:00Z')",
            (char_main_id,),
        ).lastrowid
    )
    for field_name, val in (("identity", "Thư lại trẻ"), ("speech", "Nói ngắn gọn"), ("look_build", "Cao gầy")):
        raw.execute(
            "INSERT INTO character_core_version (character_id, field, value, source, confirmed, created_at) "
            "VALUES (?, ?, ?, 'manual', 1, '2026-01-01T00:00:00Z')",
            (char_main_id, field_name, val),
        )
    raw.execute(
        "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
        "VALUES (?, ?, 'choice_rule_change', ?, '{}', 'pending', '2026-01-01T00:00:00Z')",
        (book_id, ver_id, char_main_id),
    )
    raw.execute(
        "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
        "VALUES (?, ?, 'core_change', ?, '{\"field\":\"identity\"}', 'pending', '2026-01-01T00:00:00Z')",
        (book_id, ver_id, char_main_id),
    )
    raw.execute(
        "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, created_at) "
        "VALUES (?, 'choice_rule', ?, 'insert', '2026-01-01T00:00:00Z')",
        (ver_id, rule_id),
    )
    raw.execute(
        "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, created_at) "
        "VALUES (?, 'character', ?, 'update', '2026-01-01T00:00:00Z')",
        (ver_id, char_main_id),
    )
    raw.execute(
        "INSERT INTO preset (book_id, config_json) VALUES (?, ?)",
        (book_id, json.dumps({"chapter_length_words": 2800, "custom_situation_tags": [{"key": "topic_tet", "label": "Tết"}]})),
    )
    outline_obj = {
        "chapter_goal": "Mở đầu",
        "time_plan": {"gap_days": 1, "certainty": "exact", "note": ""},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Bến đò",
                "pov": f"C-{char_main_id}",
                "present": [f"C-{char_main_id}", f"C-{char_extra_id}"],
                "purpose": "Gặp gỡ",
                "beats": [],
            }
        ],
        "ends_on": {"kind": "lửng", "text": "Chờ tin"},
        "recall_queries": [],
    }
    raw.execute(
        "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
        "VALUES (?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
        (ch_id, json.dumps(outline_obj, ensure_ascii=False)),
    )
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        assert "choice_rule" not in tables

        vers = list_character_core_versions(conn, char_main_id)
        assert [v["field"] for v in vers] == ["identity"]

        props = list_proposals(conn, ch_id)
        assert [p["kind"] for p in props] == ["core_change"]

        lcs = list_ledger_changes(conn, chapter_version_id=ver_id)
        assert [lc["target_table"] for lc in lcs] == ["character"]

        eff_preset = get_effective_preset(conn, book_id)
        assert eff_preset["chapter_length_words"] == 2800

        # Đọc, hiện và đóng gói từ core_json mang khóa cũ không sập
        chars = list_characters(conn, book_id)
        assert len(chars) == 2
        got_main = next(c for c in chars if int(c["id"]) == char_main_id)
        assert got_main["core_json"]["identity"] == "Thư lại trẻ"

        out_pack = build_context_pack(conn, ch_id, "outline", budget_chars=50000)
        assert "Lan" in out_pack["text"]
        draft_pack = build_context_pack(conn, ch_id, "draft", budget_chars=50000)
        assert "Lan" in draft_pack["text"]
        brief_prompt = build_brief_prompt(conn, ch_id, eff_preset)
        assert "Lan" in brief_prompt
        pu_prompt = build_plan_unit_prompt(conn, act_id, eff_preset)
        assert "Lan" in pu_prompt
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Tiêu chí 6: Khai một chỗ (monkeypatch character_card.toml)
# ---------------------------------------------------------------------------


def test_c6_single_source_of_truth_toml_monkeypatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy_path = tmp_path / "character_card_custom.toml"
    text = _REAL_TOML_PATH.read_text(encoding="utf-8")
    text = text.replace('label = "Thông tin cơ bản"', 'label = "Lai lịch căn bản"', 1)
    text = text.replace(
        "max_chars = { main = 1500, support = 1000 }",
        "max_chars = { main = 20, support = 15 }",
        1,
    )
    injected_field = (
        '\n[[fields]]\n'
        'key = "trial_trait"\n'
        'label = "Nét thử nghiệm"\n'
        'hint = "Ghi gì: Thử. Không ghi: Thừa."\n'
        'tiers = ["main", "support"]\n'
        'send_mode = "always"\n'
        'max_chars = { main = 500, support = 300 }\n\n'
    )
    text = text.replace("[snapshot]\n", injected_field + "[snapshot]\n", 1)
    copy_path.write_text(text, encoding="utf-8")

    monkeypatch.setattr(character_card_module, "_DEFAULT_SCHEMA_PATH", copy_path)
    character_card_module._clear_character_card_schema_cache()

    db_path = tmp_path / "c6.db"
    client = TestClient(create_app(db_path, config_path=tmp_path / "config.toml"))
    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204

    schema_res = client.get("/api/character_card_schema")
    assert schema_res.status_code == 200
    fields = schema_res.json()["fields"]
    assert [f["key"] for f in fields] == [
        "identity",
        "knowledge_voice",
        "inner_nature",
        "appearance",
        "backstory",
        "trial_trait",
    ]
    assert fields[0]["label"] == "Lai lịch căn bản"

    book_id = client.post("/api/books", json={"title": "Sách một chỗ"}).json()["id"]
    ch_res = client.post(f"/api/books/{book_id}/chapters", json={"title": "Ch 1"}).json()
    char_res = client.post(
        f"/api/books/{book_id}/characters",
        json={
            "name": "Lan",
            "tier": "main",
            "core_json": {
                "identity": "Quá hai mươi ký tự rồi đây này",
                "trial_trait": "Mảnh ghép thử thứ sáu",
            },
        },
    )
    assert char_res.status_code == 201
    char_data = char_res.json()
    assert char_data["card_warnings"] == [
        {"field": "identity", "chars": len("Quá hai mươi ký tự rồi đây này"), "cap": 20}
    ]

    substituted = format_card_field_placeholders("{ten_mang:identity} :: {cac_mang_luon_gui}")
    assert substituted == (
        'Lai lịch căn bản :: "Lai lịch căn bản", "Vốn sống và cách thể hiện" và "Nét thử nghiệm"'
    )

    conn = open_database(db_path)
    try:
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        update_setting_profile(conn, book_id, {"pov_character_id": int(char_data["id"])})
        out_pack = build_context_pack(conn, int(ch_res["id"]), "outline", budget_chars=50000)
        assert "Nét thử nghiệm: Mảnh ghép thử thứ sáu" in out_pack["text"]
        assert "Lai lịch căn bản: Quá hai mươi ký tự rồi đây này" in out_pack["text"]

        pu_prompt = build_plan_unit_prompt(conn, int(arc["id"]), DEFAULT_PRESET)
        assert "Nét thử nghiệm: Mảnh ghép thử thứ sáu" in pu_prompt
        assert "Lai lịch căn bản: Quá hai mươi ký tự rồi đây này" in pu_prompt
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Tiêu chí 7: Chỗ điền tên mảng ({ten_mang:<key>}, {cac_mang_luon_gui}, {cac_mang_diem_nhin})
# ---------------------------------------------------------------------------


def test_c7_format_card_field_placeholders() -> None:
    real_text = (
        "{ten_mang:identity} | {ten_mang:appearance} | "
        "{cac_mang_luon_gui} | {cac_mang_diem_nhin}"
    )
    assert format_card_field_placeholders(real_text) == (
        'Thông tin cơ bản | Ngoại hình | '
        '"Thông tin cơ bản" và "Vốn sống và cách thể hiện" | '
        '"Tính nết và điều theo đuổi"'
    )

    schema_zero = {"fields": [{"key": "a", "label": "Mảng A", "send_mode": "select"}]}
    assert format_card_field_placeholders("{cac_mang_luon_gui}|{cac_mang_diem_nhin}", schema_zero) == "|"

    schema_one = {"fields": [{"key": "a", "label": "Một", "send_mode": "always"}]}
    assert format_card_field_placeholders("{cac_mang_luon_gui}", schema_one) == '"Một"'

    schema_two = {
        "fields": [
            {"key": "a", "label": "Một", "send_mode": "always"},
            {"key": "b", "label": "Hai", "send_mode": "always"},
        ]
    }
    assert format_card_field_placeholders("{cac_mang_luon_gui}", schema_two) == '"Một" và "Hai"'

    schema_three = {
        "fields": [
            {"key": "a", "label": "Một", "send_mode": "pov_only"},
            {"key": "b", "label": "Hai", "send_mode": "pov_only"},
            {"key": "c", "label": "Ba", "send_mode": "pov_only"},
        ]
    }
    assert format_card_field_placeholders("{cac_mang_diem_nhin}", schema_three) == '"Một", "Hai" và "Ba"'

    with pytest.raises(ValueError, match="khong_ton_tai"):
        format_card_field_placeholders("{ten_mang:khong_ton_tai}")


# ---------------------------------------------------------------------------
# Tiêu chí 8: Trần ngoại hình theo ô giới tính & hộp ba ý
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tier", "gender", "expected_cap"),
    [
        ("main", "female", 2500),
        ("main", "male", 600),
        ("main", "other", 600),
        ("main", None, 600),
        ("support", "female", 2000),
        ("support", "male", 400),
        ("support", "other", 400),
        ("support", None, 400),
    ],
)
def test_c8_appearance_gender_caps_and_warnings(
    tmp_path: Path,
    tier: str,
    gender: str | None,
    expected_cap: int,
) -> None:
    conn = open_database(tmp_path / f"cap_{tier}_{gender}.db")
    try:
        book_id = int(create_book(conn, "Sách trần ngoại hình")["id"])
        ok = create_character(
            conn,
            book_id,
            {
                "name": "Nhân vật",
                "tier": tier,
                "gender": gender,
                "core_json": {"appearance": "a" * expected_cap},
            },
        )
        assert len(ok["core_json"]["appearance"]) == expected_cap
        assert ok["card_warnings"] == []

        over = update_character(
            conn,
            int(ok["id"]),
            {"core_json": {"appearance": "a" * (expected_cap + 1)}},
        )
        assert len(over["core_json"]["appearance"]) == expected_cap + 1
        assert over["card_warnings"] == [
            {"field": "appearance", "chars": expected_cap + 1, "cap": expected_cap}
        ]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Tiêu chí 9: Gói outline (focus, pov, NULL/rỗng focus, support ngoài focus)
# ---------------------------------------------------------------------------


def test_c9_outline_pack_focus_pov_null_cast_and_support(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "c9_outline.db")
    try:
        book_id = int(create_book(conn, "Sách gói outline")["id"])
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act = create_plot_unit(conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi 1"})
        ch = create_chapter(conn, book_id, "Chương 1")

        c_pov = create_character(
            conn,
            book_id,
            {
                "name": "Lan POV",
                "tier": "main",
                "core_json": {
                    "identity": "Thư ký tòa soạn",
                    "knowledge_voice": "Thạo nghiệp vụ báo chí",
                    "inner_nature": "Kiên quyết tìm sự thật của Lan",
                },
            },
        )
        c_focus = create_character(
            conn,
            book_id,
            {
                "name": "Minh Focus",
                "tier": "main",
                "core_json": {
                    "identity": "Phóng viên trẻ",
                    "knowledge_voice": "Nhạy bén hiện trường",
                    "inner_nature": "Tham vọng lập công của Minh",
                },
            },
        )
        c_other_main = create_character(
            conn,
            book_id,
            {
                "name": "Hải Chính Khác",
                "tier": "main",
                "core_json": {
                    "identity": "Trưởng phòng lưu trữ",
                    "knowledge_voice": "RÀNH HỒ SƠ CŨ KHÔNG ĐƯỢC LỘ",
                    "inner_nature": "NỖI LO BÍ MẬT KHÔNG ĐƯỢC LỘ",
                },
            },
        )
        c_support = create_character(
            conn,
            book_id,
            {
                "name": "Tư Phụ",
                "aliases": ["Chú Tư"],
                "gender": "male",
                "age": 48,
                "tier": "support",
                "core_json": {
                    "identity": "Bảo vệ cổng cơ quan từ năm ngoái. CÂU THỨ HAI KHÔNG ĐƯỢC VÀO.",
                    "knowledge_voice": "Vốn sống chú Tư không vào dòng gọn",
                },
            },
        )
        sup_goal = create_character_goal(conn, int(c_support["id"]), {"content": "Trực ca đêm an toàn"})
        update_setting_profile(
            conn,
            book_id,
            {"narrative_pov": "third_limited", "pov_character_id": int(c_pov["id"])},
        )

        # Trường hợp 1: cast_json có focus = [c_focus] (POV không nằm trong focus vẫn nhận đủ 1-3; support hoạt động ngoài focus vào ## Nhân vật)
        update_plot_unit(
            conn,
            int(act["id"]),
            {
                "cast_json": {
                    "focus": [int(c_focus["id"])],
                    "may_appear": [],
                    "absent": [],
                }
            },
        )
        pack_cast = build_context_pack(conn, int(ch["id"]), "outline", budget_chars=50000)["text"]
        assert "Kiên quyết tìm sự thật của Lan" in pack_cast
        assert "Tham vọng lập công của Minh" in pack_cast
        assert "Trưởng phòng lưu trữ" in pack_cast
        assert "RÀNH HỒ SƠ CŨ KHÔNG ĐƯỢC LỘ" not in pack_cast
        assert "NỖI LO BÍ MẬT KHÔNG ĐƯỢC LỘ" not in pack_cast

        sup_line = next(line for line in pack_cast.splitlines() if f"C-{c_support['id']} Tư Phụ" in line)
        assert "Chú Tư" in sup_line
        assert "Giới tính: Nam" in sup_line
        assert "Tuổi: 48" in sup_line
        assert "Bảo vệ cổng cơ quan từ năm ngoái." in sup_line
        assert "CÂU THỨ HAI KHÔNG ĐƯỢC VÀO." not in pack_cast
        assert f"Mục tiêu đang theo (G-{sup_goal['id']}): Trực ca đêm an toàn" in pack_cast

        # Trường hợp 2: cast_json NULL -> chỉ POV nhận 1-3, các main khác chỉ nhận mảng 1
        conn.execute("UPDATE plot_unit SET cast_json = NULL WHERE id = ?", (act["id"],))
        conn.commit()
        pack_null = build_context_pack(conn, int(ch["id"]), "outline", budget_chars=50000)["text"]
        assert "Kiên quyết tìm sự thật của Lan" in pack_null
        assert "Phóng viên trẻ" in pack_null
        assert "Nhạy bén hiện trường" not in pack_null
        assert "Tham vọng lập công của Minh" not in pack_null
        assert "RÀNH HỒ SƠ CŨ KHÔNG ĐƯỢC LỘ" not in pack_null

        # Trường hợp 3: cast_json focus rỗng -> cũng chỉ POV nhận 1-3
        update_plot_unit(
            conn,
            int(act["id"]),
            {"cast_json": {"focus": [], "may_appear": [int(c_focus["id"])], "absent": []}},
        )
        pack_empty_focus = build_context_pack(conn, int(ch["id"]), "outline", budget_chars=50000)["text"]
        assert "Kiên quyết tìm sự thật của Lan" in pack_empty_focus
        assert "Tham vọng lập công của Minh" not in pack_empty_focus
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Tiêu chí 10: Gói plan_unit (mọi main đủ always + pov_only + Con người lúc này, đúng thứ tự khối)
# ---------------------------------------------------------------------------


def test_c10_plan_unit_main_characters_and_block_order(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "c10_plan_unit.db")
    try:
        book_id = int(create_book(conn, "Sách plan_unit")["id"])
        arc = create_plot_unit(
            conn,
            book_id,
            {"level": "arc", "title": "Arc 1", "purpose": "Mục đích arc", "start_state": "Khởi đầu", "end_state": "Kết thúc", "turn": "Bước ngoặt"},
        )
        act = create_plot_unit(
            conn,
            book_id,
            {"level": "act", "parent_id": arc["id"], "title": "Hồi 1", "purpose": "Mục đích hồi", "end_state": "Cuối hồi", "turn": "Nút hồi"},
        )
        ch = create_chapter(conn, book_id, "Chương 1")
        save_chapter_content(conn, int(ch["id"]), "Văn bản chương một.")
        conn.execute("UPDATE chapter SET one_line = 'Tóm tắt ch1', plot_unit_id = ? WHERE id = ?", (act["id"], ch["id"]))
        conn.execute("UPDATE plot_unit SET summary_so_far = 'Diễn tiến arc tới nay' WHERE id = ?", (arc["id"],))
        conn.commit()

        c1 = create_character(
            conn,
            book_id,
            {
                "name": "Lan Chính",
                "tier": "main",
                "core_json": {
                    "identity": "Thủ kho",
                    "knowledge_voice": "Nói chậm, nhớ số giỏi",
                    "inner_nature": "Muốn bảo vệ sổ sách",
                    "appearance": "Áo nâu bạc vai",
                    "backstory": "Từng mất cha",
                },
            },
        )
        conn.execute(
            "UPDATE character SET now_text = ? WHERE id = ?",
            ("Đang giữ chìa khóa kho cũ.", c1["id"]),
        )
        conn.commit()
        c2 = create_character(
            conn,
            book_id,
            {
                "name": "Minh Chính",
                "tier": "main",
                "core_json": {
                    "identity": "Kế toán trẻ",
                    "knowledge_voice": "Giọng dứt khoát",
                    "inner_nature": "Quyết tìm người phóng hỏa",
                },
            },
        )
        c_sup = create_character(
            conn,
            book_id,
            {"name": "Bà Tư Phụ", "tier": "support", "core_json": {"identity": "Bán trà đầu ngõ"}},
        )
        assert c_sup["id"] > 0
        create_state_row(conn, book_id, {"subject_character_id": int(c2["id"]), "attr_key": "mood", "value": "Căng thẳng"})
        g2 = create_character_goal(conn, int(c2["id"]), {"content": "Đối chiếu biên bản"})

        update_setting_profile(conn, book_id, {"temporal_era": "contemporary_modern"})
        create_plot_thread(conn, book_id, {"title": "Tuyến kho", "question": "Ai đốt?", "level": "main"})
        create_foreshadow(conn, book_id, {"label": "Nợ hộp đồng", "content": "Hộp đồng mất tích", "weight": "major"})
        create_story_fact(conn, book_id, {"label": "Chứng thư giả", "content": "Con dấu bị khắc lại"})

        prompt = build_plan_unit_prompt(conn, int(act["id"]), DEFAULT_PRESET)

        # Kiểm thứ tự các khối theo 08_LOI_DAN_CAC_VAI.md §9 (sau 5.7: nhóm book trước nhóm call)
        markers = [
            "Bạn giúp tác giả lập kế hoạch",
            "## Mật độ cốt truyện",
            "## Câu dặn bối cảnh",
            "## Tuyến và nợ truyện đang mở",
            "## Sự thật theo dõi",
            "## Nhân vật chính",
            "## Danh sách nhân vật",
            "## Việc lần này\nChia hồi thành chặng",
            "## Tóm tắt toàn truyện",
            "## Arc tới nay\nDiễn tiến arc tới nay",
            "## Arc của tác giả",
            "## Kế hoạch của hồi",
        ]
        positions = [prompt.index(m) for m in markers]
        assert positions == sorted(positions)

        main_block = prompt.split("## Nhân vật chính\n", 1)[1].split("\n\n## Danh sách nhân vật", 1)[0]
        assert f"C-{c1['id']} Lan Chính" in main_block
        assert "Thông tin cơ bản: Thủ kho" in main_block
        assert "Vốn sống và cách thể hiện: Nói chậm, nhớ số giỏi" in main_block
        assert "Tính nết và điều theo đuổi: Muốn bảo vệ sổ sách" in main_block
        assert "Con người lúc này: Đang giữ chìa khóa kho cũ." in main_block
        assert "Ngoại hình:" not in main_block
        assert "Chuyện cũ:" not in main_block

        assert f"C-{c2['id']} Minh Chính" in main_block
        assert "Quyết tìm người phóng hỏa" in main_block
        assert "Tâm trạng: Căng thẳng" in main_block
        assert f"Mục tiêu đang theo (G-{g2['id']}): Đối chiếu biên bản" in main_block
        assert "Bà Tư Phụ" not in main_block
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Tiêu chí 11: Nạp hai file mẫu không lỗi và không cảnh báo
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed_name", ["mini_story.json", "sample_story.json"])
def test_c11_seed_mini_and_sample_stories_without_warnings(tmp_path: Path, seed_name: str) -> None:
    seed_path = _REPO_ROOT / "experiments" / "seed" / seed_name
    db_path = tmp_path / f"seed_{seed_name}.db"
    book_id, stats = _seed_book_with_stats(seed_path, db_path)
    assert book_id > 0
    assert stats["characters"] > 0
    assert stats["card_warnings"] == []


# ---------------------------------------------------------------------------
# Tiêu chí 12: Kiểm tĩnh giao diện màn nhân vật web/js/characters.js
# ---------------------------------------------------------------------------


def test_c12_characters_js_static_ui_checks() -> None:
    js_text = (_REPO_ROOT / "web" / "js" / "characters.js").read_text(encoding="utf-8")

    presence_js = (_REPO_ROOT / "web" / "js" / "character_presence.js").read_text(encoding="utf-8")
    assert "/api/character_card_schema" in presence_js
    assert "_getFieldCap" in js_text
    assert "max_chars" in js_text
    assert "max_chars_female" in js_text
    assert "snapshot" in js_text

    for forbidden in (
        "/choice_rules",
        "choice_rule",
        "situation_tag",
        "custom_situation_tags",
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        ".style.",
        "Thông tin cơ bản",
        "Vốn sống và cách thể hiện",
        "Tính nết và điều theo đuổi",
        "Chuyện cũ",
        "Hộp ba ý",
    ):
        assert forbidden not in js_text, f"Không được chứa '{forbidden}' trong web/js/characters.js"

    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", js_text)
