"""Vai story_directions: đưa ba hướng truyện để tác giả chọn một (GĐ8d 8d.2)."""

from datetime import datetime
import sqlite3
from typing import Any

import httpx

from app.pipeline.book_setup_run import (
    BookSetupRun,
    build_setup_input_blocks,
    call_setup_role,
    clean_text,
    save_unless_stopped,
)
from app.world import add_direction_round, get_book_setup
from app.world.book_setup import _compute_direction_basis

_DIRECTION_COUNT = 3
_MIN_PEOPLE = 2
_MAX_PEOPLE = 5
# Ba hướng dùng 13 tới 17 nghìn token kể cả phần suy nghĩ; trần thấp hơn thì bị cắt giữa chừng.
_MAX_OUTPUT_TOKENS = 32000
_TEXT_KEYS = ("title", "premise", "engine", "opening", "first_act", "first_act_end", "differs")
_GENDERS = {"nam": "male", "nữ": "female", "khác": "other"}


def check_story_directions(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Kiểm khuôn ba hướng truyện."""
    directions = data.get("directions")
    if not isinstance(directions, list) or len(directions) < _DIRECTION_COUNT:
        return [{"code": "directions", "message": 'Phải có đủ ba hướng trong "directions".'}]
    errors = []
    for index, direction in enumerate(directions[:_DIRECTION_COUNT], start=1):
        if not isinstance(direction, dict):
            errors.append({"code": "direction", "message": f"Hướng {index} phải là một đối tượng."})
            continue
        missing = [key for key in _TEXT_KEYS if not clean_text(direction.get(key))]
        if missing:
            errors.append({"code": "text", "message": f"Hướng {index} còn thiếu: {', '.join(missing)}."})
        people = direction.get("people")
        people = people[:_MAX_PEOPLE] if isinstance(people, list) else []
        if len(people) < _MIN_PEOPLE or not all(
            isinstance(person, dict)
            and clean_text(person.get("name"))
            and clean_text(person.get("gender")).lower() in _GENDERS
            and person.get("role") in ("main", "support")
            for person in people
        ):
            errors.append(
                {
                    "code": "people",
                    "message": f"Hướng {index}: people phải có hai đến năm người, mỗi người đủ name, "
                    "gender (nam, nữ hoặc khác), role (main hoặc support).",
                }
            )
        elif not any(person["role"] == "main" for person in people):
            errors.append({"code": "main", "message": f"Hướng {index} chưa có nhân vật chính."})
    return errors


def _clean_person(person: dict[str, Any]) -> dict[str, Any]:
    age = person.get("age")
    return {
        "name": clean_text(person["name"]),
        "gender": _GENDERS[clean_text(person["gender"]).lower()],
        # Sổ nhân vật nhận tuổi tới 10.000; quá mức ấy thì để trống, không để hỏng cả lượt nhận người.
        "age": age if type(age) is int and 0 < age <= 10000 else None,
        "role": person["role"],
        "relation_to_main": clean_text(person.get("relation_to_main")),
        "main_to_person": clean_text(person.get("main_to_person")),
        "about": clean_text(person.get("about")),
        # Chuyện dự định về sau chỉ để tác giả đọc khi chọn hướng, không chép đi đâu.
        "later": clean_text(person.get("later")),
    }


def _clean_list(value: Any) -> list[str]:
    return [text for text in map(clean_text, value if isinstance(value, list) else []) if text]


def _clean_direction(direction: dict[str, Any]) -> dict[str, Any]:
    return {
        **{key: clean_text(direction[key]) for key in _TEXT_KEYS},
        "people": [_clean_person(person) for person in direction["people"][:_MAX_PEOPLE]],
        "ai_decided": _clean_list(direction.get("ai_decided")),
        "to_check": _clean_list(direction.get("to_check")),
    }


def _build_previous_blocks(setup: dict[str, Any], request_note: str) -> list[str]:
    previous = [d for r in setup["direction_rounds_json"] for d in r["directions"]]
    if not previous:
        return []
    blocks = [
        "## Các hướng đã đưa lần trước\n"
        "Tác giả đã đọc các hướng này và xin ba hướng khác, nên đừng đưa lại.\n"
        + "\n".join(
            f"- {d['title']}: {d['premise']} Nguồn chuyện lâu dài: {d['engine']}" for d in previous
        )
    ]
    if request_note:
        blocks.append("## Tác giả muốn ba hướng mới khác đi thế nào\n" + request_note)
    return blocks


def suggest_story_directions(
    connection: sqlite3.Connection,
    book_id: int,
    run: BookSetupRun,
    config: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Xin ba hướng truyện rồi ghi vào nơi thiết lập, giữ nguyên các lần trước."""
    setup = get_book_setup(connection, book_id)
    data = call_setup_role(
        connection,
        book_id,
        run,
        [*build_setup_input_blocks(setup), *_build_previous_blocks(setup, run.request_note)],
        check_story_directions,
        config=config,
        transport=transport,
        max_output_tokens=_MAX_OUTPUT_TOKENS,
    )
    direction_round = {
        "request_note": run.request_note,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "directions": [_clean_direction(d) for d in data["directions"][:_DIRECTION_COUNT]],
    }
    return save_unless_stopped(
        run,
        lambda: add_direction_round(
            connection, book_id, direction_round, _compute_direction_basis(setup)
        ),
    )
