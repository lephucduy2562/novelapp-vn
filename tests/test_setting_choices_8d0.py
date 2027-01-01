"""Kiểm thử 8d.0: bốn câu bối cảnh, nâng cấp giá trị cũ, câu dặn, luật kiểm văn và xưng hô (Q253)."""

from __future__ import annotations

import itertools
import json
import shutil
import sqlite3
from pathlib import Path

import pytest

import app.world.address_reference as address_reference
from app.context_pack.builder import build_setting_clauses
from app.pipeline.plan_unit import _PLOT_DENSITY_OUTLINE_LINES
from app.storage import create_book, open_database
from app.storage.database import apply_migrations
from app.style_check.checker import check_text, load_rules
from app.world import get_setting_profile, update_setting_profile
from app.world.setting_profile import (
    VALID_CULTURAL_SPHERES,
    VALID_STORY_ELEMENTS,
    VALID_TEMPORAL_ERAS,
    VALID_WORLD_RULE_MODES,
)

MIGRATIONS = Path(__file__).resolve().parent.parent / "app" / "storage" / "migrations"
REMOVED_VALUES = (
    "ancient_mythic",
    "medieval_imperial",
    "futuristic_post_apoc",
    "dual_reality_system_transmigration",
)
ERA_UPGRADE = {
    "ancient_mythic": "pre_modern",
    "medieval_imperial": "pre_modern",
    "futuristic_post_apoc": "futuristic",
    "early_modern_transitional": "early_modern_transitional",
    "contemporary_modern": "contemporary_modern",
    None: None,
}
LAW_UPGRADE = {
    "dual_reality_system_transmigration": None,
    "mundane_realistic": "mundane_realistic",
    "cultivation_qi_alchemy": "cultivation_qi_alchemy",
    "magic_supernatural_esoteric": "magic_supernatural_esoteric",
    None: None,
}


def _profile(**changes) -> dict:
    return {
        "cultural_sphere": "east_asian_sinosphere",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
        "story_elements": None,
        **changes,
    }


def _severity(text: str, rule_id: str, **changes) -> str | None:
    found = [
        f
        for f in check_text(text, setting_profile=_profile(**changes)).findings
        if f.rule_id == rule_id
    ]
    return found[0].severity if found else None


def test_migration_055_converts_every_old_value_and_keeps_the_rest(tmp_path: Path):
    """Mọi cặp giá trị cũ chuyển đúng bảng; trường khác, số dòng và lịch sử sửa còn nguyên."""
    old = tmp_path / "migrations_054"
    old.mkdir()
    for path in MIGRATIONS.glob("*.sql"):
        if int(path.name[:3]) <= 54:
            shutil.copy(path, old)
    db = tmp_path / "old.db"
    raw = sqlite3.connect(db)
    raw.execute("PRAGMA foreign_keys = ON")
    raw.executescript((MIGRATIONS.parent / "schema.sql").read_text(encoding="utf-8"))
    assert apply_migrations(raw, old) == 54

    pairs = list(itertools.product(ERA_UPGRADE, LAW_UPGRADE))
    for book_id, (era, law) in enumerate(pairs, start=1):
        raw.execute(
            "INSERT INTO book (id, title, created_at, updated_at) VALUES (?, 'thử', '2026', '2026')",
            (book_id,),
        )
        raw.execute(
            "INSERT INTO setting_profile (book_id, cultural_sphere, temporal_era, world_rule_mode, "
            "narrative_pov, calendar_kind, calendar_start_date, custom_year_start, custom_year_template) "
            "VALUES (?, 'east_asian_sinosphere', ?, ?, 'first_person', 'solar', '1971-08-03', 3, 'năm {n}')",
            (book_id, era, law),
        )
        for field, value in (("temporal_era", era), ("world_rule_mode", law)):
            raw.execute(
                "INSERT INTO author_edit (book_id, target_table, target_id, field, action, "
                "before_json, after_json, created_at) VALUES (?, 'setting_profile', ?, ?, 'update', ?, ?, '2026')",
                (book_id, book_id, field, json.dumps(value), json.dumps(value)),
            )
    # Chữ trùng giá trị cũ nhưng thuộc mục khác thì không được đụng tới.
    raw.execute(
        "INSERT INTO author_edit (book_id, target_table, target_id, field, action, before_json, after_json, created_at) "
        "VALUES (1, 'lore_entry', 1, 'title', 'update', '\"ancient_mythic\"', '\"x\"', '2026')"
    )
    raw.commit()
    raw.close()

    conn = open_database(db)
    try:
        for book_id, (era, law) in enumerate(pairs, start=1):
            prof = get_setting_profile(conn, book_id)
            assert prof["temporal_era"] == ERA_UPGRADE[era]
            assert prof["world_rule_mode"] == LAW_UPGRADE[law]
            assert prof["story_elements"] is None
            assert prof["narrative_pov"] == "first_person"
            assert prof["calendar_start_date"] == "1971-08-03"
            assert (prof["custom_year_start"], prof["custom_year_template"]) == (3, "năm {n}")
            history = {
                row["field"]: (json.loads(row["before_json"]), json.loads(row["after_json"]))
                for row in conn.execute(
                    "SELECT * FROM author_edit WHERE book_id = ? AND target_table = 'setting_profile'",
                    (book_id,),
                )
            }
            assert history["temporal_era"] == (ERA_UPGRADE[era],) * 2
            assert history["world_rule_mode"] == (LAW_UPGRADE[law],) * 2
        lore = conn.execute("SELECT before_json FROM author_edit WHERE target_table = 'lore_entry'")
        assert lore.fetchone()[0] == '"ancient_mythic"'
        assert conn.execute("SELECT COUNT(*) FROM setting_profile").fetchone()[0] == len(pairs)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE setting_profile SET temporal_era = 'ancient_mythic' WHERE book_id = 1")
    finally:
        conn.close()


def test_story_elements_none_empty_order_and_errors(tmp_path: Path):
    """Chưa chọn khác "Không có"; danh sách được khử trùng, xếp đúng thứ tự; giá trị lạ bị chặn."""
    conn = open_database(tmp_path / "a.db")
    try:
        book_id = create_book(conn, "Sách thử")["id"]

        def save(value):
            return update_setting_profile(conn, book_id, {"story_elements": value})["story_elements"]

        assert save(None) is None
        assert save([]) == []
        assert get_setting_profile(conn, book_id)["story_elements"] == []
        assert save(["system", "transmigration", "system"]) == ["transmigration", "system"]
        for bad in ("system", ["xuyen_khong"], [1], {"system": True}):
            with pytest.raises(ValueError):
                save(bad)
        assert get_setting_profile(conn, book_id)["story_elements"] == ["transmigration", "system"]
    finally:
        conn.close()


def test_setting_clauses_every_combination_notice_and_budget():
    """Câu dặn thông báo chỉ có khi truyện có hệ thống hoặc trò chơi; khối dài nhất vẫn dưới trần."""
    longest = 0
    for sphere, era, law in itertools.product(
        VALID_CULTURAL_SPHERES, VALID_TEMPORAL_ERAS, VALID_WORLD_RULE_MODES
    ):
        for count in range(len(VALID_STORY_ELEMENTS) + 1):
            for picked in itertools.combinations(VALID_STORY_ELEMENTS, count):
                text = build_setting_clauses(
                    _profile(
                        cultural_sphere=sphere,
                        temporal_era=era,
                        world_rule_mode=law,
                        story_elements=list(picked),
                    )
                )
                assert ("ngoặc vuông" in text) == bool({"system", "game_world"} & set(picked))
                longest = max(longest, len(text))
    density = max(len(line) for line in _PLOT_DENSITY_OUTLINE_LINES.values())
    headings = len("## Mật độ cốt truyện\n") + len("## Câu dặn bối cảnh\n") + 2
    assert longest + density + headings < 3000


def test_setting_clauses_story_elements_come_last():
    """Phần điều đặc biệt đứng cuối, sau câu dặn ghép, để khối vượt trần không cắt mất câu dặn ghép."""
    combined = 0
    for sphere, era, law in itertools.product(
        VALID_CULTURAL_SPHERES, VALID_TEMPORAL_ERAS, VALID_WORLD_RULE_MODES
    ):
        axes = {"cultural_sphere": sphere, "temporal_era": era, "world_rule_mode": law}
        singles = [build_setting_clauses({key: value}) for key, value in axes.items()]
        without = build_setting_clauses(_profile(**axes))
        combined += len(without) > len(" ".join(s for s in singles if s))
        assert build_setting_clauses(_profile(**axes, story_elements=["system"])).startswith(without + " ")
    assert combined > 0


@pytest.mark.parametrize(
    ("text", "rule_id", "changes", "expected"),
    [
        # Bốn ca bắt buộc của thiết kế
        ("“Tại hạ xin đi trước.”", "BOI_MODERN_ARCHAIC_001", {"story_elements": ["game_world"]}, "observe"),
        ("Nàng thấy linh khí quanh đây rất loãng.", "WRLD007", {"story_elements": ["transmigration"]}, None),
        (
            "“Sư huynh, tại hạ xin lui.”",
            "BOI_VN_ANCIENT_CHINESE_001",
            {"cultural_sphere": "vn_indigenous", "temporal_era": "pre_modern", "world_rule_mode": "martial_arts"},
            None,
        ),
        ("“Tại hạ xin đi trước.”", "BOI_MODERN_ARCHAIC_001", {}, "block"),
        # Võ công cũng hạ mức báo; truyện trò chơi thì từ tu luyện không bị báo
        ("“Tại hạ xin đi trước.”", "BOI_MODERN_ARCHAIC_001", {"world_rule_mode": "martial_arts"}, "observe"),
        ("Nàng thấy linh khí quanh đây rất loãng.", "WRLD007", {"story_elements": ["game_world"]}, None),
        # Các ca đối chứng ở cạnh
        ("Nàng thấy linh khí quanh đây rất loãng.", "WRLD007", {}, "observe"),
        (
            "“Sư huynh, tại hạ xin lui.”",
            "BOI_VN_ANCIENT_CHINESE_001",
            {"cultural_sphere": "vn_indigenous", "temporal_era": "pre_modern"},
            "block",
        ),
        (
            "Vị đạo hữu ấy đứng giữa sân đình.",
            "BOI_VN_ANCIENT_CHINESE_002",
            {"cultural_sphere": "vn_indigenous", "temporal_era": "pre_modern", "world_rule_mode": "martial_arts"},
            "block",
        ),
        (
            "Vị đạo hữu ấy đứng giữa sân đình.",
            "BOI_VN_ANCIENT_CHINESE_002",
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "pre_modern",
                "world_rule_mode": "cultivation_qi_alchemy",
            },
            None,
        ),
    ],
)
def test_world_mismatch_by_setting(text: str, rule_id: str, changes: dict, expected: str | None):
    """Mức báo của luật lệch bối cảnh theo sức mạnh và điều đặc biệt."""
    assert _severity(text, rule_id, **changes) == expected


def _address_codes(**changes) -> dict[str, int]:
    data = address_reference.load_address_reference()
    prof = _profile(**changes)
    active = [
        rule
        for rule in data["inherit_rules"]
        if address_reference._axes_match(
            prof, rule["cultural_sphere"], rule["temporal_era"], rule["world_rule_mode"]
        )
    ]
    ranks = {r["code"]: address_reference._row_context_match(prof, active, r) for r in data["rows"]}
    return {code: rank for code, rank in ranks.items() if rank is not None}


def test_address_rows_by_setting():
    """Tu tiên có xuyên không thêm lối nói của người cùng quê; tương lai Trung Hoa dùng lối thời nay trước."""
    cultivation = {"temporal_era": "pre_modern", "world_rule_mode": "cultivation_qi_alchemy"}
    plain = _address_codes(**cultivation)
    travel = _address_codes(**cultivation, story_elements=["transmigration"])
    assert any(code.startswith("XH5-") for code in plain)
    assert set(travel) - set(plain) == {"XH7e-003", "XH7e-004", "XH7e-005"}
    assert set(plain) <= set(travel)

    for era in ("futuristic", "apocalypse"):
        ranks = _address_codes(temporal_era=era)
        modern = {rank for code, rank in ranks.items() if code.startswith("XH3-")}
        common = {rank for code, rank in ranks.items() if code.startswith("XH1-")}
        assert modern and common and max(modern) < min(common)


def test_data_files_and_code_hold_no_removed_value():
    """Giá trị đã bỏ chỉ còn trong các bước nâng cấp cơ sở dữ liệu."""
    root = MIGRATIONS.parents[2]
    left = [
        f"{path.relative_to(root)}: {value}"
        for folder in ("app", "web")
        for path in (root / folder).rglob("*")
        if path.suffix in {".py", ".js", ".toml", ".json", ".md", ".html"} and MIGRATIONS not in path.parents
        for value in REMOVED_VALUES
        if value in path.read_text(encoding="utf-8")
    ]
    assert left == []

    valid = {
        "cultural_sphere": VALID_CULTURAL_SPHERES,
        "temporal_era": VALID_TEMPORAL_ERAS,
        "world_rule_mode": VALID_WORLD_RULE_MODES,
        "exclude_world_rule_mode": VALID_WORLD_RULE_MODES,
        "exclude_story_elements": set(VALID_STORY_ELEMENTS),
        "story_elements": set(VALID_STORY_ELEMENTS),
    }
    for rule in load_rules():
        for condition in (rule.applies_when or {}, rule.downgrade_when or {}):
            for key, values in condition.items():
                if key in valid:
                    assert set(values) <= set(valid[key]), (rule.id, key)
