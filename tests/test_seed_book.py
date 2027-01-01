"""Kiểm thử lệnh nạp dữ liệu mẫu (experiments/seed_book.py) và mini_story.json."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

from app.context_pack import build_context_pack
from app.storage import create_book, create_chapter, open_database
from app.world import (
    create_character,
    get_setting_profile,
    list_address_terms,
    list_character_goals,
    list_characters,
    list_relations,
    list_state_rows,
    list_story_events,
)
from experiments import seed_book as seed_module
from experiments.seed_book import seed_book

_REPO_ROOT = Path(__file__).resolve().parent.parent
_MINI_STORY_PATH = _REPO_ROOT / "experiments" / "seed" / "mini_story.json"


def _load_mini_story() -> dict[str, Any]:
    return json.loads(_MINI_STORY_PATH.read_text(encoding="utf-8"))


def _write_json(path: Path, data: Any) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _count_rows(db_path: Path, table: str) -> int:
    conn = open_database(db_path)
    try:
        row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
        return int(row[0]) if row is not None else 0
    finally:
        conn.close()


def test_seed_mini_story_full_state(tmp_path: Path) -> None:
    """Nạp mini_story.json vào DB tạm và đối chiếu toàn bộ trạng thái P3."""
    db_path = tmp_path / "seed_test.db"
    data = _load_mini_story()

    book_id = seed_book(_MINI_STORY_PATH, database_path=db_path)
    assert isinstance(book_id, int)
    assert book_id >= 1

    conn = open_database(db_path)
    try:
        # Sách và hồ sơ bối cảnh
        book_row = conn.execute(
            "SELECT id, title, description, deleted FROM book WHERE id = ?",
            (book_id,),
        ).fetchone()
        assert book_row is not None
        assert book_row["title"] == data["book"]["title"]
        assert book_row["description"] == data["book"]["description"]
        assert book_row["deleted"] == 0

        chars = list_characters(conn, book_id)
        assert len(chars) == len(data["character"])
        char_by_name = {ch["name"]: ch for ch in chars}

        sp = get_setting_profile(conn, book_id)
        assert sp["cultural_sphere"] == data["setting_profile"]["cultural_sphere"]
        assert sp["temporal_era"] == data["setting_profile"]["temporal_era"]
        assert sp["world_rule_mode"] == data["setting_profile"]["world_rule_mode"]
        assert sp["narrative_pov"] == data["setting_profile"]["narrative_pov"]
        assert sp["pov_character_id"] == char_by_name[data["setting_profile"]["pov_character"]]["id"]

        # Nhân vật và hồ sơ 5 mảng / hộp ba ý
        for raw_ch in data["character"]:
            db_ch = char_by_name[raw_ch["name"]]
            assert db_ch["tier"] == raw_ch["tier"]
            assert db_ch["core_json"] == raw_ch["core_json"]
            assert db_ch["dialogue_color_slot"] == raw_ch.get("dialogue_color_slot")
            assert db_ch["last_seen_chapter_number"] == 3

        # Chương, cảnh, sự kiện và memory_fts
        db_chapters = conn.execute(
            "SELECT * FROM chapter WHERE book_id = ? AND deleted = 0 ORDER BY number ASC",
            (book_id,),
        ).fetchall()
        assert len(db_chapters) == len(data["chapter"])

        expected_day_ranges = {1: (1, 1), 2: (2, 2), 3: (4, 4)}
        all_event_ids: list[int] = []

        for chap_row, raw_chap in zip(db_chapters, data["chapter"]):
            chap_id = int(chap_row["id"])
            chap_num = int(chap_row["number"])
            assert chap_num == raw_chap["number"]
            assert chap_row["title"] == raw_chap["title"]
            assert chap_row["current_chapter_version_id"] is not None
            assert (
                chap_row["current_chapter_version_id"]
                == chap_row["summarized_chapter_version_id"]
            )
            assert chap_row["summary"] == raw_chap["chapter_summary"]
            assert chap_row["one_line"] == raw_chap["one_line"]
            exp_start, exp_end = expected_day_ranges[chap_num]
            assert chap_row["story_day_start"] == exp_start
            assert chap_row["story_day_end"] == exp_end

            ver_id = int(chap_row["current_chapter_version_id"])
            db_scenes = conn.execute(
                "SELECT * FROM scene WHERE chapter_id = ? AND chapter_version_id = ? "
                "ORDER BY scene_index ASC",
                (chap_id, ver_id),
            ).fetchall()
            assert len(db_scenes) == len(raw_chap["scene"])

            for sc_idx, (sc_row, raw_sc) in enumerate(
                zip(db_scenes, raw_chap["scene"]), start=1
            ):
                assert sc_row["scene_index"] == sc_idx
                assert sc_row["story_day"] == raw_sc["story_day"]
                assert sc_row["day_certainty"] == "exact"
                assert sc_row["is_flashback"] == raw_sc["is_flashback"]
                assert sc_row["time_of_day"] == raw_sc["time_of_day"]
                assert sc_row["location"] == raw_sc["location"]
                assert sc_row["summary"] == raw_sc["summary"]
                exp_pov_id = (
                    char_by_name[raw_sc["pov_character"]]["id"]
                    if raw_sc.get("pov_character")
                    else None
                )
                assert sc_row["pov_character_id"] == exp_pov_id
                exp_present = [
                    {
                        "character_id": char_by_name[p["character"]]["id"],
                        "mode": p["mode"],
                    }
                    for p in raw_sc["present"]
                ]
                assert json.loads(sc_row["present_json"]) == exp_present
                if sc_idx == len(raw_chap["scene"]):
                    assert sc_row["hanging"] == raw_chap["hanging"]
                else:
                    assert sc_row["hanging"] == ""

                db_events = conn.execute(
                    "SELECT * FROM story_event "
                    "WHERE chapter_id = ? AND chapter_version_id = ? AND scene_index = ? AND deleted = 0 "
                    "ORDER BY id ASC",
                    (chap_id, ver_id, sc_idx),
                ).fetchall()
                assert len(db_events) == len(raw_sc["story_event"])

                for ev_row, raw_ev in zip(db_events, raw_sc["story_event"]):
                    all_event_ids.append(int(ev_row["id"]))
                    assert ev_row["quote"] == raw_ev["quote"]
                    assert ev_row["kind"] == raw_ev["kind"]
                    assert ev_row["content"] == raw_ev["content"]
                    assert ev_row["story_day"] == raw_sc["story_day"]
                    assert ev_row["day_certainty"] == "exact"
                    assert ev_row["time_of_day"] == raw_sc["time_of_day"]
                    assert json.loads(ev_row["character_ids"]) == [
                        char_by_name[name]["id"] for name in raw_ev["participants"]
                    ]
                    if "importance" in raw_ev:
                        assert ev_row["importance"] == raw_ev["importance"]
                        assert ev_row["importance_source"] == "manual"
                    else:
                        assert ev_row["importance_source"] == "derived"
                    assert ev_row["pinned"] == raw_ev.get("pinned", 0)

        # Kiểm tra memory_fts cho toàn bộ story_event và state_row
        fts_events = {
            int(r[0])
            for r in conn.execute(
                "SELECT target_id FROM memory_fts WHERE target_table = 'story_event'"
            ).fetchall()
        }
        assert set(all_event_ids).issubset(fts_events)

        db_states = list_state_rows(conn, book_id, open_only=False)
        assert len(db_states) == len(data["state_row"])
        fts_states = {
            int(r[0])
            for r in conn.execute(
                "SELECT target_id FROM memory_fts WHERE target_table = 'state_row'"
            ).fetchall()
        }
        assert {int(s["id"]) for s in db_states}.issubset(fts_states)

        db_relations = list_relations(conn, book_id, open_only=False)
        assert len(db_relations) == len(data["relation"])

        all_goals = []
        for ch in chars:
            all_goals.extend(list_character_goals(conn, int(ch["id"])))
        assert len(all_goals) == len(data["character_goal"])
        statuses = {g["status"] for g in all_goals}
        assert statuses == {"achieved", "active"}

        db_terms = list_address_terms(conn, book_id)
        assert len(db_terms) == len(data["address_term"])

        # Tạo chương thứ 4 và kiểm tra gói ngữ cảnh cho chương kế tiếp dựng được
        ch4 = create_chapter(conn, book_id, "Chương 4: Ngày mới", number=4)
        pack = build_context_pack(conn, int(ch4["id"]), role="outline")
        assert pack["sections"]
    finally:
        conn.close()


def test_seed_twice_and_preserve_existing_book(tmp_path: Path) -> None:
    """Nạp hai lần tạo hai sách riêng và không làm thay đổi sách có sẵn."""
    db_path = tmp_path / "multi.db"
    conn = open_database(db_path)
    try:
        existing_book = create_book(conn, "Sách có sẵn", "Không được đụng vào")
        existing_id = int(existing_book["id"])
        create_character(conn, existing_id, {"name": "Nhân vật cũ", "tier": "main"})
        create_chapter(conn, existing_id, "Chương cũ", number=1)
    finally:
        conn.close()

    first_id = seed_book(_MINI_STORY_PATH, database_path=db_path)
    second_id = seed_book(_MINI_STORY_PATH, database_path=db_path)

    assert len({existing_id, first_id, second_id}) == 3

    conn = open_database(db_path)
    try:
        # Sách có sẵn không đổi
        assert len(list_characters(conn, existing_id)) == 1
        existing_chaps = conn.execute(
            "SELECT COUNT(*) FROM chapter WHERE book_id = ? AND deleted = 0",
            (existing_id,),
        ).fetchone()
        assert int(existing_chaps[0]) == 1

        # Hai sách mới có số lượng hàng giống hệt nhau
        for table in ("character", "chapter", "story_event", "state_row", "relation", "address_term"):
            cnt_1 = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE book_id = ?", (first_id,)
                ).fetchone()[0]
            )
            cnt_2 = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE book_id = ?", (second_id,)
                ).fetchone()[0]
            )
            assert cnt_1 > 0
            assert cnt_1 == cnt_2

        ev_1 = list_story_events(conn, first_id)
        ev_2 = list_story_events(conn, second_id)
        assert len(ev_1) == len(ev_2) == 14
    finally:
        conn.close()


def _mutate_quote_from_other_scene(d: dict[str, Any]) -> None:
    # Lấy quote của cảnh 2 chương 1 bỏ vào sự kiện của cảnh 1 chương 1
    d["chapter"][0]["scene"][0]["story_event"][0]["quote"] = d["chapter"][0]["scene"][1]["story_event"][0]["quote"]


def _mutate_unknown_participant(d: dict[str, Any]) -> None:
    d["chapter"][0]["scene"][0]["story_event"][0]["participants"] = ["Người Lạ"]


def _mutate_participant_not_in_present(d: dict[str, Any]) -> None:
    # Bà Lan có trong sách nhưng không có trong present của cảnh 1 chương 1
    d["chapter"][0]["scene"][0]["story_event"][0]["participants"] = ["Bà Lan"]


def _mutate_non_flashback_day_decreases(d: dict[str, Any]) -> None:
    d["chapter"][1]["scene"][0]["story_day"] = 3
    d["chapter"][1]["scene"][1]["story_day"] = 2


def _mutate_flashback_day_not_smaller(d: dict[str, Any]) -> None:
    # Cảnh thường trước đó ở chương 2 cảnh 2 là ngày 2; đặt hồi tưởng ở chương 3 cảnh 1 thành ngày 2
    d["chapter"][2]["scene"][0]["story_day"] = 2


def _mutate_scene_text_contains_stars(d: dict[str, Any]) -> None:
    d["chapter"][0]["scene"][0]["text"] += "\n***\nĐoạn thêm sau dấu ngắt."


def _mutate_unknown_key_charcter(d: dict[str, Any]) -> None:
    present_item = d["chapter"][0]["scene"][0]["present"][0]
    val = present_item.pop("character")
    present_item["charcter"] = val


def _mutate_invalid_attr_key(d: dict[str, Any]) -> None:
    d["state_row"][0]["attr_key"] = "unknown_attr"


def _mutate_invalid_event_kind(d: dict[str, Any]) -> None:
    d["chapter"][0]["scene"][0]["story_event"][0]["kind"] = "fight"


def _mutate_invalid_present_mode(d: dict[str, Any]) -> None:
    d["chapter"][0]["scene"][0]["present"][0]["mode"] = "hidden"


def _mutate_duplicate_color_slot(d: dict[str, Any]) -> None:
    d["character"][1]["dialogue_color_slot"] = 1


def _mutate_chapter_number_gap(d: dict[str, Any]) -> None:
    d["chapter"][1]["number"] = 3
    d["chapter"][2]["number"] = 4


def _mutate_extra_disallowed_core_key(d: dict[str, Any]) -> None:
    d["character"][2]["core_json"]["identity"] = "Khóa không thuộc hạng extra."


def _mutate_scene_only_one_event(d: dict[str, Any]) -> None:
    d["chapter"][0]["scene"][0]["story_event"] = [
        d["chapter"][0]["scene"][0]["story_event"][0]
    ]


def _mutate_short_chapter_summary(d: dict[str, Any]) -> None:
    d["chapter"][0]["chapter_summary"] = "Tóm tắt ngắn khoảng ba trăm ký tự. " * 8
    # Đảm bảo đúng ~270-300 ký tự (< 400)
    assert len(d["chapter"][0]["chapter_summary"]) < 400


def _mutate_character_unknown_key(d: dict[str, Any]) -> None:
    d["character"][0]["secret_note"] = "Ghi chú không được phép."


def _mutate_pov_not_in_present(d: dict[str, Any]) -> None:
    d["chapter"][0]["scene"][0]["pov_character"] = "Bà Lan"


def _mutate_wrong_format_version(d: dict[str, Any]) -> None:
    d["format_version"] = 2


@pytest.mark.parametrize(
    ("mutator", "expected_snippet"),
    [
        (_mutate_quote_from_other_scene, "chapter[0].scene[0].story_event[0].quote"),
        (_mutate_unknown_participant, "chapter[0].scene[0].story_event[0].participants"),
        (_mutate_participant_not_in_present, "present"),
        (_mutate_non_flashback_day_decreases, "chapter[1].scene[1].story_day"),
        (_mutate_flashback_day_not_smaller, "chapter[2].scene[0].story_day"),
        (_mutate_scene_text_contains_stars, "***"),
        (_mutate_unknown_key_charcter, "charcter"),
        (_mutate_invalid_attr_key, "state_row[0].attr_key"),
        (_mutate_invalid_event_kind, "chapter[0].scene[0].story_event[0].kind"),
        (_mutate_invalid_present_mode, "chapter[0].scene[0].present[0].mode"),
        (_mutate_duplicate_color_slot, "dialogue_color_slot"),
        (_mutate_chapter_number_gap, "chapter[1].number"),
        (_mutate_extra_disallowed_core_key, "character[2].core_json.identity"),
        (_mutate_scene_only_one_event, "chapter[0]"),
        (_mutate_short_chapter_summary, "chapter[0]"),
        (_mutate_character_unknown_key, "character[0].secret_note"),
        (_mutate_pov_not_in_present, "chapter[0].scene[0].pov_character"),
        (_mutate_wrong_format_version, "format_version"),
    ],
)
def test_seed_validation_errors_no_db_write(
    tmp_path: Path,
    mutator: Any,
    expected_snippet: str,
) -> None:
    """Mọi ca lỗi đều ném _SeedError (ValueError), báo đúng chỗ và không tạo sách."""
    db_path = tmp_path / "err_check.db"
    seed_book(_MINI_STORY_PATH, database_path=db_path)
    before_books = _count_rows(db_path, "book")

    bad_data = _load_mini_story()
    mutator(bad_data)
    bad_file = _write_json(tmp_path / "bad_story.json", bad_data)

    with pytest.raises(ValueError) as exc_info:
        seed_book(bad_file, database_path=db_path)

    assert isinstance(exc_info.value, seed_module._SeedError)
    assert any(expected_snippet in msg for msg in exc_info.value.errors)
    assert _count_rows(db_path, "book") == before_books


def test_seed_cli_success_and_error(tmp_path: Path) -> None:
    """Chạy CLI qua subprocess: file đúng trả mã 0; file lỗi/hỏng JSON trả mã 1."""
    db_path = tmp_path / "cli.db"
    ok_res = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.seed_book",
            str(_MINI_STORY_PATH),
            "--database",
            str(db_path),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert ok_res.returncode == 0
    assert "Đã tạo sách" in ok_res.stdout
    assert _count_rows(db_path, "book") == 1

    bad_data = _load_mini_story()
    bad_data["character"][0]["secret_note"] = "Bị cấm"
    bad_file = _write_json(tmp_path / "bad_cli.json", bad_data)
    err_res = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.seed_book",
            str(bad_file),
            "--database",
            str(db_path),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert err_res.returncode == 1
    assert "character[0].secret_note" in (err_res.stderr + err_res.stdout)
    assert _count_rows(db_path, "book") == 1

    malformed = tmp_path / "broken.json"
    malformed.write_text("{ không phải json", encoding="utf-8")
    broken_res = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.seed_book",
            str(malformed),
            "--database",
            str(db_path),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert broken_res.returncode == 1
    assert "JSON" in (broken_res.stderr + broken_res.stdout)
    assert _count_rows(db_path, "book") == 1


def test_seed_midway_failure_purges_partial_book(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nếu lỗi xảy ra giữa chừng (sau khi tạo sách), sách dở phải bị purge sạch."""
    db_path = tmp_path / "rollback.db"

    def _boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("Giả lập lỗi khi ghi quan hệ")

    monkeypatch.setattr(seed_module, "create_relation", _boom)

    with pytest.raises(RuntimeError, match="Giả lập lỗi khi ghi quan hệ"):
        seed_book(_MINI_STORY_PATH, database_path=db_path)

    for table in (
        "book",
        "character",
        "chapter",
        "scene",
        "story_event",
        "state_row",
        "relation",
        "character_goal",
        "address_term",
    ):
        assert _count_rows(db_path, table) == 0


_SAMPLE_STORY_PATH = _REPO_ROOT / "experiments" / "seed" / "sample_story.json"


def test_seed_sample_story_full_ledger(tmp_path: Path) -> None:
    """Truyện mẫu đi kèm app (Q290): đúng số lượng, hồ sơ đúng khuôn, mọi sổ nạp đủ, không cảnh báo thẻ."""
    data = json.loads(_SAMPLE_STORY_PATH.read_text(encoding="utf-8"))
    tiers = [c["tier"] for c in data["character"]]
    assert (tiers.count("main"), tiers.count("support"), tiers.count("extra")) == (2, 5, 2)
    assert [ch["number"] for ch in data["chapter"]] == [1, 2, 3, 4, 5]
    assert [ch["title"] for ch in data["chapter"]] == [
        "Xà gỗ trống",
        "Người bán chiếu",
        "Vệt bánh xe",
        "Tờ giấy dập",
        "Ba hồi chuông",
    ]
    scenes = [s for ch in data["chapter"] for s in ch["scene"]]
    for chap in data["chapter"]:
        assert 2 <= len(chap["scene"]) <= 4, chap["number"]
    five_keys = {"identity", "knowledge_voice", "inner_nature", "appearance", "backstory"}
    for c in data["character"]:
        if c["tier"] == "extra":
            assert set(c["core_json"]) == {"snapshot"}, c["name"]
        elif c["name"] == "Người làng bên":
            # Người chỉ được nhắc tới, AI ghi khi viết: chưa có hồ sơ, chỉ có ghi chú
            assert c["core_json"] == {} and c["notes"]
        else:
            assert set(c["core_json"]) == five_keys, c["name"]
    events = [e for s in scenes for e in s["story_event"]]
    hard_facts = [f for s in scenes for f in s.get("hard_fact", [])]
    assert {e["kind"] for e in events} == {"action", "talk", "decision", "reveal", "change", "detail"}

    db_path = tmp_path / "sample.db"
    book_id, stats = seed_module._seed_book_with_stats(_SAMPLE_STORY_PATH, db_path)
    assert stats["card_warnings"] == []
    table_by_section = {
        "character": "character",
        "fixed_fact": "fixed_fact",
        "calendar_mark": "calendar_mark",
        "lore_entry": "lore_entry",
        "plot_unit": "plot_unit",
        "plot_thread": "plot_thread",
        "story_fact": "story_fact",
        "foreshadow": "foreshadow",
        "foreshadow_event": "foreshadow_event",
        "character_knowledge": "character_knowledge",
        "event_link": "event_link",
        "chapter": "chapter",
        "state_row": "state_row",
        "relation": "relation",
        "character_pair": "character_pair",
        "character_goal": "character_goal",
        "address_term": "address_term",
    }
    for section, table in table_by_section.items():
        assert data[section], section
        assert _count_rows(db_path, table) == len(data[section]), section
    assert _count_rows(db_path, "scene") == len(scenes)
    assert _count_rows(db_path, "story_event") == (
        len(events) + len(hard_facts) + len(data["story_event"])
    )
    assert _count_rows(db_path, "dialogue_speaker") == sum(
        name is not None for ch in data["chapter"] for name in ch["speaker"]
    )

    conn = open_database(db_path)
    try:
        # Kết truyện: Cẩm biết đủ bốn sự thật đầu, mọi tuyến truyện đã khép
        known = {
            row["label"]
            for row in conn.execute(
                "SELECT sf.label FROM character_knowledge ck "
                "JOIN story_fact sf ON sf.id = ck.story_fact_id "
                "JOIN character c ON c.id = ck.character_id "
                "WHERE sf.book_id = ? AND c.name = 'Cẩm' AND ck.status = 'knows'",
                (book_id,),
            )
        }
        assert {f["label"] for f in data["story_fact"][:4]} <= known
        assert {
            row["status"] for row in conn.execute("SELECT status FROM plot_thread WHERE book_id = ?", (book_id,))
        } == {"done"}
    finally:
        conn.close()
