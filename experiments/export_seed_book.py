"""Lệnh lấy một cuốn sách trong cơ sở dữ liệu ra file JSON truyện mẫu, nạp lại được bằng seed_book.

Chỉ đọc các bảng nội dung sách nêu tên ở đây. Lời gửi AI, lần gọi AI, dàn ý, bản nháp, mục soát văn,
đề nghị, lời dặn trong preset và mọi cài đặt của app không được đọc tới.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any

from experiments.seed_book import _ensure_utf8_stdio, _SeedError, _validate_seed

_SCENE_SEPARATOR = "\n\n***\n\n"


def _pick(row: sqlite3.Row, *keys: str) -> dict[str, Any]:
    """Lấy các cột có giá trị, bỏ cột trống."""
    return {key: row[key] for key in keys if row[key] is not None and row[key] != ""}


def _pick_list(row: sqlite3.Row, *keys: str) -> dict[str, list[Any]]:
    """Lấy các cột JSON dạng danh sách, bỏ danh sách rỗng."""
    parsed = {key: json.loads(row[key] or "[]") for key in keys}
    return {key: value for key, value in parsed.items() if value}


def _build_seed(connection: sqlite3.Connection, book_id: int) -> dict[str, Any]:
    def rows(sql: str, *params: Any) -> list[sqlite3.Row]:
        return connection.execute(sql, params or (book_id,)).fetchall()

    book_rows = rows("SELECT title, description FROM book WHERE id = ? AND deleted = 0")
    if not book_rows:
        raise LookupError(f"Không tìm thấy sách có id={book_id}.")

    characters = rows("SELECT * FROM character WHERE book_id = ? AND deleted = 0 ORDER BY id")
    name_by_id = {row["id"]: row["name"] for row in characters}
    names = name_by_id.__getitem__

    def people(raw_ids: str | None) -> list[str]:
        return [name_by_id[cid] for cid in json.loads(raw_ids or "[]") if cid in name_by_id]

    data: dict[str, Any] = {"format_version": 1, "book": _pick(book_rows[0], "title", "description")}

    for row in rows("SELECT * FROM setting_profile WHERE book_id = ?"):
        data["setting_profile"] = _pick(
            row,
            "cultural_sphere",
            "temporal_era",
            "world_rule_mode",
            "narrative_pov",
            "calendar_kind",
            "calendar_start_date",
            "custom_year_start",
            "custom_year_template",
        )
        if row["pov_character_id"] in name_by_id:
            data["setting_profile"]["pov_character"] = names(row["pov_character_id"])

    data["fixed_fact"] = [
        _pick(row, "content", "author_only")
        for row in rows("SELECT * FROM fixed_fact WHERE book_id = ? AND deleted = 0 ORDER BY position")
    ]
    data["calendar_mark"] = [
        _pick(row, "story_day", "label")
        for row in rows("SELECT * FROM calendar_mark WHERE book_id = ? ORDER BY story_day")
    ]
    data["character"] = [
        {
            **_pick(row, "name", "gender", "age", "generation", "tier", "dialogue_color_slot", "now_text", "notes"),
            **_pick_list(row, "aliases"),
            "core_json": json.loads(row["core_json"] or "{}"),
        }
        for row in characters
    ]

    lores = rows("SELECT * FROM lore_entry WHERE book_id = ? AND deleted = 0 ORDER BY parent_id IS NOT NULL, id")
    lore_title = {row["id"]: row["title"] for row in lores}
    data["lore_entry"] = [
        {
            **_pick(row, "title", "content", "always_include", "author_only"),
            **({"parent_title": lore_title[row["parent_id"]]} if row["parent_id"] in lore_title else {}),
        }
        for row in lores
    ]

    units = rows("SELECT * FROM plot_unit WHERE book_id = ? ORDER BY parent_id IS NOT NULL, id")
    unit_title = {row["id"]: row["title"] for row in units}
    data["plot_unit"] = []
    for row in units:
        unit = _pick(
            row,
            "level",
            "title",
            "purpose",
            "start_state",
            "end_state",
            "turn",
            "planned_chapters",
            "stage_notes",
            "status",
            "summary",
        )
        if row["parent_id"] is not None:
            unit["parent_title"] = unit_title[row["parent_id"]]
        if row["cast_json"]:
            unit["cast"] = {
                role: people(json.dumps(ids)) for role, ids in json.loads(row["cast_json"]).items()
            }
        data["plot_unit"].append(unit)

    data["plot_thread"] = [
        {
            "key": f"thread_{row['id']}",
            "content": row["content"],
            "question": row["question"],
            **_pick(
                row,
                "title",
                "status",
                "level",
                "stakes",
                "opened_chapter_number",
                "closed_chapter_number",
                "last_progress_chapter_number",
            ),
        }
        for row in rows("SELECT * FROM plot_thread WHERE book_id = ? AND deleted = 0 ORDER BY position, id")
    ]
    data["story_fact"] = [
        {
            "key": f"fact_{row['id']}",
            **_pick(
                row,
                "label",
                "content",
                "is_secret",
                "author_only",
                "common_knowledge",
                "reader_knows_from_chapter_number",
                "parallel_reader_reveal",
            ),
        }
        for row in rows("SELECT * FROM story_fact WHERE book_id = ? AND deleted = 0 ORDER BY id")
    ]

    data["foreshadow"] = []
    for row in rows("SELECT * FROM foreshadow WHERE book_id = ? AND deleted = 0 ORDER BY id"):
        debt = {
            "key": f"foreshadow_{row['id']}",
            **_pick(
                row,
                "label",
                "content",
                "kind",
                "weight",
                "long_running",
                "status",
                "payoff_plan",
                "planted_chapter_number",
                "resolved_chapter_number",
                "earliest_chapter_number",
                "due_by_chapter_number",
                "remind_every",
                "nurture_min_plants",
                "nurture_min_chapters",
            ),
            **_pick_list(row, "key_terms"),
        }
        if row["holder_character_id"] in name_by_id:
            debt["holder_character"] = names(row["holder_character_id"])
        if row["story_fact_id"] is not None:
            debt["story_fact_key"] = f"fact_{row['story_fact_id']}"
        if row["after_plot_unit_id"] is not None:
            debt["after_plot_unit_title"] = unit_title[row["after_plot_unit_id"]]
        data["foreshadow"].append(debt)
    data["foreshadow_event"] = [
        {
            "foreshadow_key": f"foreshadow_{row['foreshadow_id']}",
            **_pick(row, "chapter_number", "action", "quote", "plant_mode", "payoff_mode"),
        }
        for row in rows(
            "SELECT fe.*, ch.number AS chapter_number FROM foreshadow_event fe "
            "JOIN foreshadow f ON f.id = fe.foreshadow_id AND f.deleted = 0 "
            "JOIN chapter ch ON ch.id = fe.chapter_id AND ch.deleted = 0 "
            "WHERE f.book_id = ? ORDER BY ch.number, fe.id"
        )
    ]

    links = rows(
        "SELECT el.* FROM event_link el JOIN story_event se ON se.id = el.story_event_id "
        "WHERE se.book_id = ? AND se.deleted = 0 "
        "AND el.target_table IN ('plot_thread', 'foreshadow', 'story_fact') ORDER BY el.id"
    )
    key_prefix = {"plot_thread": "thread", "foreshadow": "foreshadow", "story_fact": "fact"}
    data["event_link"] = []
    for row in links:
        link = {
            "story_event_key": f"event_{row['story_event_id']}",
            "target_table": row["target_table"],
            "target_key": f"{key_prefix[row['target_table']]}_{row['target_id']}",
            **_pick(row, "action"),
        }
        if link not in data["event_link"]:
            data["event_link"].append(link)

    data["character_knowledge"] = []
    for row in rows(
        "SELECT ck.* FROM character_knowledge ck "
        "JOIN story_fact sf ON sf.id = ck.story_fact_id AND sf.deleted = 0 "
        "WHERE sf.book_id = ? ORDER BY ck.id"
    ):
        if row["character_id"] not in name_by_id:
            continue
        item = {
            "character": names(row["character_id"]),
            "story_fact_key": f"fact_{row['story_fact_id']}",
            **_pick(row, "status", "belief_text", "how", "via", "since_day"),
        }
        if row["source_story_event_id"] is not None:
            item["source_story_event_key"] = f"event_{row['source_story_event_id']}"
        if row["told_by_character_id"] in name_by_id:
            item["told_by_character"] = names(row["told_by_character_id"])
        data["character_knowledge"].append(item)

    used_keys = {item["story_event_key"] for item in data["event_link"]} | {
        item["source_story_event_key"]
        for item in data["character_knowledge"]
        if "source_story_event_key" in item
    }

    def event_base(row: sqlite3.Row) -> dict[str, Any]:
        event = {"content": row["content"]}
        if f"event_{row['id']}" in used_keys:
            event["key"] = f"event_{row['id']}"
        if people(row["hidden_witness_ids"]):
            event["hidden_witnesses"] = people(row["hidden_witness_ids"])
        if row["importance_source"] == "manual":
            event["importance"] = row["importance"]
        if row["pinned"]:
            event["pinned"] = 1
        return event

    data["story_event"] = []
    for row in rows("SELECT * FROM story_event WHERE book_id = ? AND chapter_id IS NULL AND deleted = 0 ORDER BY id"):
        event = {
            **event_base(row),
            **_pick(row, "story_day", "day_certainty", "time_of_day", "offstage"),
            "participants": people(row["character_ids"]),
        }
        if row["offstage"]:
            own_link = next(link for link in links if link["story_event_id"] == row["id"])
            event[f"{own_link['target_table']}_key"] = (
                f"{key_prefix[own_link['target_table']]}_{own_link['target_id']}"
            )
        data["story_event"].append(event)

    data["chapter"] = []
    for chap in rows(
        "SELECT ch.*, cv.content AS body FROM chapter ch "
        "JOIN chapter_version cv ON cv.id = ch.current_chapter_version_id "
        "WHERE ch.book_id = ? AND ch.deleted = 0 ORDER BY ch.number"
    ):
        chapter_version_id = chap["current_chapter_version_id"]
        scene_rows = rows("SELECT * FROM scene WHERE chapter_version_id = ? ORDER BY scene_index", chapter_version_id)
        texts = chap["body"].split(_SCENE_SEPARATOR)
        if len(scene_rows) != len(texts):
            raise _SeedError(
                [f"Chương {chap['number']}: có {len(texts)} đoạn chữ nhưng {len(scene_rows)} cảnh trong sổ."]
            )
        speakers = {
            row["dialogue_index"]: name_by_id.get(row["character_id"])
            for row in rows("SELECT * FROM dialogue_speaker WHERE chapter_version_id = ?", chapter_version_id)
        }
        scenes = []
        for scene, text in zip(scene_rows, texts):
            if scene["day_certainty"] != "exact":
                raise _SeedError(
                    [f"Chương {chap['number']}, cảnh {scene['scene_index']}: ngày truyện chưa chắc chắn."]
                )
            present = [
                {"character": names(item["character_id"]), "mode": item["mode"]}
                for item in json.loads(scene["present_json"] or "[]")
                if item.get("character_id") in name_by_id
            ]
            present_names = {item["character"] for item in present}
            events = []
            hard_facts = []
            for row in rows(
                "SELECT * FROM story_event WHERE chapter_version_id = ? AND scene_index = ? "
                "AND deleted = 0 ORDER BY id",
                chapter_version_id,
                scene["scene_index"],
            ):
                if row["hard_fact_kind"] is not None:
                    hard_facts.append(
                        {"kind": row["hard_fact_kind"], "content": row["content"], "quote": row["quote"]}
                    )
                    continue
                involved = people(row["character_ids"])
                event = {
                    **event_base(row),
                    "kind": row["kind"],
                    "participants": [name for name in involved if name in present_names],
                    "quote": row["quote"],
                }
                remote = [name for name in involved if name not in present_names]
                if remote:
                    event["remote_participants"] = remote
                events.append(event)
            scenes.append(
                {
                    "story_day": scene["story_day"],
                    "is_flashback": scene["is_flashback"],
                    "time_of_day": scene["time_of_day"],
                    "location": scene["location"],
                    "pov_character": name_by_id.get(scene["pov_character_id"]),
                    "present": present,
                    "summary": scene["summary"],
                    "text": text,
                    "story_event": events,
                    **({"hard_fact": hard_facts} if hard_facts else {}),
                }
            )
        chapter = {
            "number": chap["number"],
            "title": chap["title"],
            "chapter_summary": chap["summary"],
            "one_line": chap["one_line"],
            "hanging": scene_rows[-1]["hanging"] or "",
            "scene": scenes,
        }
        if chap["plot_unit_id"] is not None:
            chapter["plot_unit_title"] = unit_title[chap["plot_unit_id"]]
        if speakers:
            chapter["speaker"] = [speakers.get(idx) for idx in range(1, max(speakers) + 1)]
        data["chapter"].append(chapter)

    data["state_row"] = [
        {
            "subject_character": names(row["subject_character_id"]),
            **_pick(
                row,
                "attr_key",
                "value",
                "quote",
                "valid_from_day",
                "valid_to_day",
                "from_chapter_number",
                "to_chapter_number",
                "pinned",
            ),
        }
        for row in rows("SELECT * FROM state_row WHERE book_id = ? ORDER BY id")
        if row["subject_character_id"] in name_by_id
    ]
    data["relation"] = [
        {
            "from_character": names(row["from_character_id"]),
            "to_character": names(row["to_character_id"]),
            **_pick(
                row,
                "bond_role",
                "note",
                "valid_from_day",
                "valid_to_day",
                "from_chapter_number",
                "to_chapter_number",
            ),
        }
        for row in rows("SELECT * FROM relation WHERE book_id = ? ORDER BY id")
        if row["from_character_id"] in name_by_id and row["to_character_id"] in name_by_id
    ]
    data["character_pair"] = [
        {
            "first_character": names(row["first_character_id"]),
            "second_character": names(row["second_character_id"]),
            **_pick(row, "shared_history"),
        }
        for row in rows("SELECT * FROM character_pair WHERE book_id = ? ORDER BY id")
        if row["first_character_id"] in name_by_id and row["second_character_id"] in name_by_id
    ]
    data["character_goal"] = [
        {
            "character": names(row["character_id"]),
            **_pick(row, "content", "status", "opened_chapter_number", "closed_chapter_number"),
        }
        for row in rows(
            "SELECT g.* FROM character_goal g JOIN character c ON c.id = g.character_id "
            "WHERE c.book_id = ? AND c.deleted = 0 ORDER BY g.id"
        )
    ]
    data["address_term"] = [
        {
            "speaker_character": names(row["speaker_character_id"]),
            "listener_character": names(row["listener_character_id"]),
            "self_term": row["self_term"],
            "listener_term": row["listener_term"],
            **_pick(
                row,
                "valid_from_day",
                "valid_to_day",
                "from_chapter_number",
                "to_chapter_number",
                "change_reason",
                "usage_note",
            ),
            **_pick_list(row, "self_term_variants", "listener_term_variants"),
        }
        for row in rows("SELECT * FROM address_term WHERE book_id = ? ORDER BY id")
        if row["speaker_character_id"] in name_by_id and row["listener_character_id"] in name_by_id
    ]
    return {key: value for key, value in data.items() if value != []}


def export_seed_book(book_id: int, output_path: Path | str, database_path: Path | str) -> dict[str, Any]:
    """Lấy sách ra file JSON truyện mẫu; chỉ ghi file khi dữ liệu nạp lại được. Không sửa cơ sở dữ liệu."""
    connection = sqlite3.connect(f"{Path(database_path).resolve().as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        data = _build_seed(connection, book_id)
    finally:
        connection.close()
    errors, _ = _validate_seed(data)
    if errors:
        raise _SeedError(errors)
    Path(output_path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return data


def _main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="python -m experiments.export_seed_book",
        description="Lấy một cuốn sách ra file JSON truyện mẫu (chỉ nội dung sách).",
    )
    parser.add_argument("book_id", type=int, help="Id của sách.")
    parser.add_argument("file", help="Đường dẫn file JSON sẽ ghi.")
    parser.add_argument("--database", required=True, help="Đường dẫn file SQLite chứa sách.")
    args = parser.parse_args(argv)
    try:
        data = export_seed_book(args.book_id, args.file, args.database)
    except _SeedError as err:
        for line in err.errors:
            print(line, file=sys.stderr)
        return 1
    except (LookupError, sqlite3.Error) as err:
        print(f"Lỗi khi lấy sách ra: {err}", file=sys.stderr)
        return 1
    print(f"Đã lấy sách ra {args.file}: {data['book']['title']}, {len(data['chapter'])} chương.")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
