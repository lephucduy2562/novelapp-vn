"""Hồ sơ nhân vật ở nơi thiết lập sách: dùng lại card_suggest, chọn một trong ba bản (GĐ8d 8d.3)."""

import json
import sqlite3
from typing import Any

import httpx

from app.pipeline.book_setup_run import (
    BookSetupRun,
    _build_author_note_blocks,
    build_setup_input_blocks,
    save_unless_stopped,
)
from app.pipeline.card_suggest import (
    _is_v3_card_suggestion,
    accept_card_suggest_routed,
    suggest_character_card,
)
from app.world import get_book_setup, load_character_card_schema, update_character
from app.world.book_setup import _update_in_transaction

# Hai loại này hiện ngay trên màn; các loại khác tác giả xem và nhận ở mục Nhân vật.
_SHOWN_ROUTED_KINDS = ("state", "goal")
_ROUTED_TABLES = {"state": ("state_row", "value"), "goal": ("character_goal", "content")}
CARD_PICK_THIN = "thin"
_CARD_TIME_BLOCK = """## Hồ sơ này viết cho lúc nào
Truyện chưa bắt đầu. Hãy viết hồ sơ của {name} đúng vào lúc ngay trước chương đầu, nên chỉ ghi điều đã xảy ra hoặc đang có lúc ấy. Tác giả có thể đã kể cả chuyện sẽ tới, chẳng hạn người này sẽ gặp ai, yêu ai hay có được khả năng gì. Những chuyện đó không ghi vào phần nào của hồ sơ và cũng không ghi vào "routed"; mỗi chuyện ghi một mục ở "filtered", "action" là "bỏ", "reason" là chuyện này tới sau. Việc mà {name} đã định làm nhưng tới chương đầu mới bắt đầu thì lúc này mới là dự định, nên ghi ở "routed" với loại "goal". Các phần của hồ sơ, kể cả nhịp sống thường ngày, chỉ tả cuộc sống người ấy đã thật sự có; nếp cũ vừa bỏ mà nếp mới chưa thành thì không cần tả nhịp sống. Viết thẳng về người ấy, đừng nhắc tới truyện hay chương. Điều đã có thật mà còn đang giấu thì vẫn ghi như thường. Câu giới thiệu và lời tác giả khác nhau thì theo lời tác giả."""


def _read_suggestion(connection: sqlite3.Connection, character_id: int) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT last_card_suggestion_json FROM character WHERE id = ?", (character_id,)
    ).fetchone()
    suggestion = json.loads(row[0]) if row and row[0] else None
    return suggestion if _is_v3_card_suggestion(suggestion) else None


def _find_accepted_person(setup: dict[str, Any], character_id: Any) -> dict[str, Any]:
    draft = setup["people_draft"]
    if type(character_id) is int and draft:
        for person in draft["people"]:
            if person["character_id"] == character_id:
                return person
    raise ValueError("Người này chưa được nhận vào sách.")


def _read_choice(
    draft: dict[str, Any], character_id: int | None, suggestion: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Lựa chọn đã lưu; ở mục Nhân vật vừa nhờ AI viết bản khác thì coi như chưa chọn bản nào."""
    choice = draft["card_choices"].get(str(character_id))
    if choice is None or suggestion is None or choice["created_at"] == suggestion["created_at"]:
        return choice
    return {"pick": None, "rows": [{**row, "index": None} for row in choice["rows"]]}


def list_setup_cards(connection: sqlite3.Connection, setup: dict[str, Any]) -> list[dict[str, Any]]:
    """Ba bản hồ sơ gần nhất của từng người đã nhận, kèm bản tác giả đang chọn."""
    draft = setup["people_draft"]
    fields = [(field["key"], field["label"]) for field in load_character_card_schema()["fields"]]
    cards = []
    for person in draft["people"] if draft else []:
        character_id = person["character_id"]
        suggestion = _read_suggestion(connection, character_id) if character_id else None
        choice = _read_choice(draft, character_id, suggestion)
        # Hồ sơ AI viết ở mục Nhân vật không thuộc phần này.
        if suggestion is None or choice is None:
            continue
        routed = list(enumerate(suggestion["routed"]))
        cards.append(
            {
                "character_id": character_id,
                "options": [
                    {
                        "summary": option["summary"],
                        "fields": [
                            {"label": label, "text": option["fields"].get(key, "")}
                            for key, label in fields
                        ],
                    }
                    for option in suggestion["options"]
                ],
                "routed": [
                    {"index": index, "kind": item["kind"], "text": item["text"]}
                    for index, item in routed
                    if item["kind"] in _SHOWN_ROUTED_KINDS
                ],
                "other_routed_count": sum(
                    item["kind"] not in _SHOWN_ROUTED_KINDS for _index, item in routed
                ),
                "pick": choice["pick"],
                "routed_indexes": [r["index"] for r in choice["rows"] if r["index"] is not None],
            }
        )
    return cards


def suggest_setup_card(
    connection: sqlite3.Connection,
    book_id: int,
    run: BookSetupRun,
    config: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Nhờ AI viết ba bản hồ sơ cho một người đã nhận."""
    setup = get_book_setup(connection, book_id)
    character_id = run.character_id
    person = _find_accepted_person(setup, character_id)

    def save(write: Any) -> dict[str, Any]:
        return save_unless_stopped(run, write)

    suggestion = suggest_character_card(
        connection,
        character_id,
        {key: person[key] for key in ("name", "gender", "age") if person[key] is not None},
        author_text=person["about"],
        setup_blocks=[
            *build_setup_input_blocks(setup),
            *_build_author_note_blocks(setup),
            _CARD_TIME_BLOCK.replace("{name}", person["name"]),
        ],
        config=config,
        transport=transport,
        stop_event=run.stop_event,
        save=save,
    )

    def forget_pick(latest: dict[str, Any]) -> dict[str, Any]:
        draft = latest["setting_draft_json"]
        choices = draft["people"]["card_choices"]
        rows = choices.get(str(character_id), {"rows": []})["rows"]
        # Bản đã chọn lần trước vẫn nằm trong hồ sơ tới khi tác giả chọn bản mới.
        old_rows = [{**row, "index": None} for row in rows]
        choices[str(character_id)] = {
            "pick": None,
            "rows": old_rows,
            "created_at": suggestion["created_at"],
        }
        return {"setting_draft_json": draft}

    return _update_in_transaction(connection, book_id, forget_pick)


def choose_setup_card(
    connection: sqlite3.Connection,
    book_id: int,
    character_id: Any,
    pick: Any,
    routed_indexes: Any,
) -> dict[str, Any]:
    """Ghi bản hồ sơ tác giả chọn; đổi ý thì ghi lại từ đầu, không để sót phần của bản trước."""

    def build(setup: dict[str, Any]) -> dict[str, Any]:
        person = _find_accepted_person(setup, character_id)
        suggestion = _read_suggestion(connection, character_id)
        draft = setup["setting_draft_json"]
        choices = draft["people"]["card_choices"]
        previous = _read_choice(draft["people"], character_id, suggestion)
        if suggestion is None or previous is None:
            raise ValueError("Chưa có hồ sơ nào để chọn.")
        is_option = type(pick) is int and 0 <= pick < len(suggestion["options"])
        if not is_option and pick != CARD_PICK_THIN:
            raise ValueError("Bản hồ sơ cần chọn không hợp lệ.")
        shown = {
            index
            for index, item in enumerate(suggestion["routed"])
            if item["kind"] in _SHOWN_ROUTED_KINDS
        }
        if not isinstance(routed_indexes, list) or not set(routed_indexes) <= shown:
            raise ValueError("Mục tách riêng cần nhận không hợp lệ.")

        for row in previous["rows"]:
            table, column = _ROUTED_TABLES[row["kind"]]
            # Tác giả đã sửa mục này ở mục Nhân vật thì để yên.
            connection.execute(
                f"DELETE FROM {table} WHERE id = ? AND {column} = ?", (row["id"], row["text"])
            )
            if row["index"] is not None:
                suggestion["routed"][row["index"]]["accepted"] = False
        connection.execute(
            "UPDATE character SET last_card_suggestion_json = ? WHERE id = ?",
            (json.dumps(suggestion, ensure_ascii=False), character_id),
        )

        chosen = suggestion["options"][pick]["fields"] if is_option else {"identity": person["about"]}
        keys = [field["key"] for field in load_character_card_schema()["fields"]]
        update_character(
            connection,
            character_id,
            {"core_json": {key: chosen.get(key, "") for key in keys}},
            _commit=False,
        )
        rows = []
        if is_option and routed_indexes:
            accepted = accept_card_suggest_routed(
                connection,
                character_id,
                [{"index": index} for index in sorted(set(routed_indexes))],
                _commit=False,
            )
            rows = [
                {
                    "index": item["index"],
                    "kind": item["kind"],
                    "id": item["id"],
                    "text": suggestion["routed"][item["index"]]["text"],
                }
                for item in accepted["items"]
            ]
        choices[str(character_id)] = {
            "pick": pick,
            "rows": rows,
            "created_at": suggestion["created_at"],
        }
        return {"setting_draft_json": draft}

    return _update_in_transaction(connection, book_id, build)
