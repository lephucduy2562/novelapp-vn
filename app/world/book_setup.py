"""Nơi thiết lập sách (book_setup): giữ phần tác giả đang làm dở trước khi viết chương đầu."""

from collections.abc import Callable
from datetime import datetime
import hashlib
import json
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import create_book, get_book, update_book
from app.world.opening_draft import (
    accept_opening_plan,
    apply_opening_changes,
    build_arc_purpose,
    build_opening_draft,
    build_opening_plan,
    forget_plan_suggestion,
    has_other_arc,
    read_opening_draft,
    write_opening_units,
)
from app.world.plot_unit import create_plot_unit
from app.world.setting_draft import (
    accept_world_draft,
    apply_world_changes,
    build_world_draft,
    read_world_draft,
    replace_power_items,
    save_setting_choice,
)
from app.world.setting_profile import (
    VALID_CULTURAL_SPHERES,
    VALID_TEMPORAL_ERAS,
    VALID_WORLD_RULE_MODES,
    _validate_nullable_enum,
    _validate_story_elements,
    get_setting_profile,
    update_setting_profile,
)
from app.world.setup_people import (
    accept_people_draft,
    apply_pair_change,
    apply_people_changes,
    build_people_draft,
    read_people_draft,
    rebuild_people_draft,
)
from app.world.setup_writing import read_setup_writing, save_setup_writing

VALID_SETUP_STATUSES: frozenset[str] = frozenset({"preparing", "ready"})

# Đúng thứ tự sáu phần trên màn Thiết lập sách.
VALID_BOOK_SETUP_STEPS: tuple[str, ...] = (
    "idea",
    "direction",
    "world",
    "character",
    "writing",
    "opening",
)

_UNNAMED_BOOK_TITLE = "Sách chưa đặt tên"
_CHOICE_KEYS = ("cultural_sphere", "temporal_era", "world_rule_mode", "story_elements")
_EDITABLE_KEYS = frozenset(
    {
        "current_step",
        "setting_choice_json",
        "author_text",
        "question_answers",
        "chosen_direction",
        "author_note",
        "title",
        "keep_step",
        "world",
        "people",
        "character_pair",
        "renew_people",
        "writing",
        "opening",
        "renew_opening",
    }
)

# Hai lượt hỏi cho một ý tưởng; tác giả sửa ý tưởng rồi đi tiếp thì đếm lại.
MAX_QUESTION_ROUNDS = 2
_DIRECTION_REF_KEYS = frozenset({"round_index", "direction_index", "round_count"})
_AI_PICK = "ai"
_AI_PICK_ANSWER = "(Tác giả để bạn chọn giúp.)"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _validate_setting_choice(value: Any) -> dict[str, Any]:
    """Kiểm bốn câu bối cảnh; câu để "Chưa biết" là None."""
    if not isinstance(value, dict) or any(key not in _CHOICE_KEYS for key in value):
        raise ValueError("Bốn câu bối cảnh không hợp lệ.")
    choice = {
        "cultural_sphere": _validate_nullable_enum(
            value.get("cultural_sphere"), VALID_CULTURAL_SPHERES, "Nếp sống"
        ),
        "temporal_era": _validate_nullable_enum(
            value.get("temporal_era"), VALID_TEMPORAL_ERAS, "Thời của truyện"
        ),
        "world_rule_mode": _validate_nullable_enum(
            value.get("world_rule_mode"), VALID_WORLD_RULE_MODES, "Sức mạnh khác thường"
        ),
        "story_elements": _validate_story_elements(value.get("story_elements")),
    }
    if (
        choice["cultural_sphere"] == "vn_indigenous"
        and choice["temporal_era"] == "early_modern_transitional"
    ):
        raise _tag_error(
            ValueError("Truyện ở Việt Nam không chọn được thời Cận đại."),
            "pf_era_mismatch",
        )
    return choice


def _validate_author_text(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Ý tưởng phải là chữ.")
    return unicodedata.normalize("NFC", value)


def _hash_basis(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _compute_idea_basis(setup: dict[str, Any]) -> str:
    return _hash_basis([setup["author_text"].strip(), setup["setting_choice_json"]])


def _format_answer(question: dict[str, Any]) -> str:
    answer = question["answer"] or {"pick": _AI_PICK, "text": ""}
    text = answer["text"].strip()
    if isinstance(answer["pick"], int):
        option = question["options"][answer["pick"]]
        picked = f"{option['label']}: {option['detail']}" if option["detail"] else option["label"]
    elif answer["pick"] == _AI_PICK or not text:
        picked = _AI_PICK_ANSWER
    else:
        picked = ""
    return " ".join(part for part in (picked, text) if part)


def list_setup_answers(setup: dict[str, Any]) -> list[dict[str, str]]:
    """Các câu AI đã hỏi kèm câu trả lời; câu chưa trả lời của ý tưởng cũ thì bỏ qua."""
    basis = _compute_idea_basis(setup)
    return [
        {"question": question["question"], "answer": _format_answer(question)}
        for question_round in setup["question_rounds_json"]
        for question in question_round["questions"]
        if question["answer"] is not None or question_round["basis"] == basis
    ]


def _compute_direction_basis(setup: dict[str, Any]) -> str:
    # Câu để AI chọn giúp không phải ý của tác giả, nên có hay không cũng không tính là đổi ý.
    said = [item for item in list_setup_answers(setup) if item["answer"] != _AI_PICK_ANSWER]
    return _hash_basis([_compute_idea_basis(setup), said])


def _read_direction(setup: dict[str, Any]) -> dict[str, Any] | None:
    chosen = setup["chosen_direction_json"]
    return chosen and {key: value for key, value in chosen.items() if key not in _DIRECTION_REF_KEYS}


def _compute_world_basis(setup: dict[str, Any]) -> str:
    return _hash_basis(
        [_read_direction(setup), setup["author_note"].strip(), setup["setting_choice_json"]]
    )


def _compute_character_basis(setup: dict[str, Any]) -> str:
    return _hash_basis(_read_direction(setup))


def _compute_opening_basis(setup: dict[str, Any]) -> str:
    return _hash_basis([_read_direction(setup), setup["author_note"].strip()])


# Phần nào dựa trên phần trước thì có một hàm tính bản của phần trước.
_STEP_BASIS: dict[str, Callable[[dict[str, Any]], str]] = {
    "direction": _compute_direction_basis,
    "world": _compute_world_basis,
    "character": _compute_character_basis,
    "opening": _compute_opening_basis,
}


def _build_arc_purpose(setup: dict[str, Any]) -> dict[str, Any]:
    # Câu để AI chọn giúp thì bỏ; tác giả viết thêm chữ vào câu ấy thì chỉ lấy chữ của tác giả.
    answers = [
        {**item, "answer": item["answer"].removeprefix(_AI_PICK_ANSWER).strip()}
        for item in list_setup_answers(setup)
    ]
    return build_arc_purpose(setup, [item for item in answers if item["answer"]])


def _validate_question_answers(value: Any, rounds: list[dict[str, Any]]) -> None:
    """Kiểm câu trả lời của lượt hỏi cuối rồi ghi thẳng vào rounds."""
    if not isinstance(value, dict) or set(value) != {"round_index", "answers"}:
        raise ValueError("Câu trả lời không hợp lệ.")
    answers = value["answers"]
    if not rounds or value["round_index"] != len(rounds) - 1:
        raise _tag_error(ValueError("AI đã hỏi lượt khác."), "bs_round_changed")
    questions = rounds[-1]["questions"]
    if not isinstance(answers, list) or len(answers) != len(questions):
        raise ValueError("Câu trả lời không hợp lệ.")
    for question, answer in zip(questions, answers):
        if answer is not None:
            if not isinstance(answer, dict) or set(answer) != {"pick", "text"}:
                raise ValueError("Câu trả lời không hợp lệ.")
            pick = answer["pick"]
            is_option = type(pick) is int and 0 <= pick < len(question["options"])
            if not (pick is None or pick == _AI_PICK or is_option):
                raise ValueError("Câu trả lời không hợp lệ.")
            answer = {"pick": pick, "text": _validate_author_text(answer["text"])}
        question["answer"] = answer


def _find_chosen_direction(value: Any, rounds: list[dict[str, Any]]) -> dict[str, Any]:
    if isinstance(value, dict) and set(value) == {"round_index", "direction_index"}:
        round_index, direction_index = value["round_index"], value["direction_index"]
        if (
            type(round_index) is int
            and type(direction_index) is int
            and 0 <= round_index < len(rounds)
            and 0 <= direction_index < len(rounds[round_index]["directions"])
        ):
            # round_count để biết sau khi chọn có xin thêm hướng mới hay không.
            return {
                **value,
                "round_count": len(rounds),
                **rounds[round_index]["directions"][direction_index],
            }
    raise ValueError("Hướng truyện đã chọn không hợp lệ.")


def _require_book(connection: sqlite3.Connection, book_id: int) -> dict[str, Any]:
    book = get_book(connection, book_id)
    if book is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )
    return book


def _require_editable_book(connection: sqlite3.Connection, book_id: int) -> dict[str, Any]:
    book = _require_book(connection, book_id)
    if book["deleted"] != 0:
        raise _tag_error(
            ValueError("Sách đang ở thùng rác."), "er_trashed", {"thing": "sách này"}
        )
    return book


def require_preparing_book(connection: sqlite3.Connection, book_id: int) -> dict[str, Any]:
    """Đọc sách, báo lỗi khi sách không có, ở thùng rác hoặc đã bắt đầu viết."""
    book = _require_editable_book(connection, book_id)
    if book["setup_status"] != "preparing":
        raise _tag_error(ValueError("Sách này đã bắt đầu viết."), "bs_already_ready")
    return book


def _decode_setup_row(row: dict[str, Any]) -> dict[str, Any]:
    setup = {
        key: json.loads(value) if key.endswith("_json") and value is not None else value
        for key, value in row.items()
    }
    # Gợi ý chưa nhận: {"world": …, "people": …}, phần nào chưa có thì không có khóa.
    setup["setting_draft_json"] = setup["setting_draft_json"] or {}
    return {
        **setup,
        "idea_basis": _compute_idea_basis(setup),
        "stale_steps": [
            step
            for step, compute in _STEP_BASIS.items()
            if step in setup["step_basis_json"] and setup["step_basis_json"][step] != compute(setup)
        ],
    }


def get_book_setup(connection: sqlite3.Connection, book_id: int) -> dict[str, Any]:
    """Đọc phần đang thiết lập của sách, kèm tên và trạng thái của sách."""
    book = _require_book(connection, book_id)
    cur = connection.execute("SELECT * FROM book_setup WHERE book_id = ?", (book_id,))
    row = cur.fetchone()
    if row is None:
        # Sách tạo bằng đường "Tự tạo sách" không có dòng book_setup.
        raise _tag_error(
            LookupError(f"Sách id={book_id} không tạo bằng nơi thiết lập."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )
    setup = _decode_setup_row(dict(zip([col[0] for col in cur.description], row)))
    world = setup["setting_draft_json"].get("world")
    arc = _build_arc_purpose(setup)
    return {
        "title": book["title"],
        "setup_status": book["setup_status"],
        "deleted": book["deleted"],
        **setup,
        "world_draft": world
        and read_world_draft(connection, world, setup["setting_choice_json"]),
        "people_draft": read_people_draft(
            connection,
            book_id,
            setup["setting_draft_json"].get("people"),
            setup["chosen_direction_json"],
        ),
        "writing": read_setup_writing(connection, book_id),
        "opening_draft": read_opening_draft(
            connection,
            book_id,
            setup["setting_draft_json"].get("opening"),
            setup["chosen_direction_json"],
        ),
        # Bắt đầu viết ngay thì arc lấy mục đích từ đâu, có phải cắt bớt không.
        "arc_source": arc["source"],
        "is_arc_purpose_cut": arc["is_cut"],
    }


def create_book_setup(
    connection: sqlite3.Connection,
    author_text: Any = "",
    setting_choice_json: Any = None,
    allow_empty: bool = False,
) -> dict[str, Any]:
    """Tạo sách tên tạm kèm dòng book_setup; allow_empty: để trống mà vẫn đi tiếp, nhờ AI đưa cảnh."""
    text = _validate_author_text(author_text)
    choice = _validate_setting_choice(setting_choice_json or {})
    if not allow_empty and not text.strip() and all(value is None for value in choice.values()):
        raise ValueError("Chưa viết và chưa chọn gì nên chưa tạo sách.")

    connection.execute("BEGIN IMMEDIATE")
    try:
        book_id = int(create_book(connection, _UNNAMED_BOOK_TITLE, _commit=False)["id"])
        connection.execute("UPDATE book SET setup_status = 'preparing' WHERE id = ?", (book_id,))
        connection.execute(
            "INSERT INTO book_setup (book_id, setting_choice_json, author_text, updated_at) "
            "VALUES (?, ?, ?, ?)",
            (book_id, json.dumps(choice, ensure_ascii=False), text, _now_iso()),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return get_book_setup(connection, book_id)


def update_book_setup(
    connection: sqlite3.Connection,
    book_id: int,
    changes: dict[str, Any],
) -> dict[str, Any]:
    """Lưu dở: chỉ ghi những trường có trong changes."""
    if not changes or any(key not in _EDITABLE_KEYS for key in changes):
        raise ValueError("Phần cần lưu không hợp lệ.")

    connection.execute("BEGIN IMMEDIATE")
    try:
        _apply_setup_changes(connection, book_id, changes)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return get_book_setup(connection, book_id)


def _apply_setup_changes(
    connection: sqlite3.Connection, book_id: int, changes: dict[str, Any]
) -> None:
    setup = get_book_setup(connection, book_id)
    book = require_preparing_book(connection, book_id)
    values: dict[str, Any] = {}
    title = book["title"]
    if "current_step" in changes:
        if changes["current_step"] not in VALID_BOOK_SETUP_STEPS:
            raise ValueError(f"Phần thiết lập không hợp lệ: '{changes['current_step']}'.")
        # Quay lại bỏ qua một phần cũ thì không kéo lùi chỗ đã tới.
        values["current_step"] = _reach_step(setup, changes["current_step"])
    if "author_text" in changes:
        values["author_text"] = _validate_author_text(changes["author_text"])
    if "setting_choice_json" in changes:
        values["setting_choice_json"] = _validate_setting_choice(changes["setting_choice_json"])
    if "question_answers" in changes:
        _validate_question_answers(changes["question_answers"], setup["question_rounds_json"])
        values["question_rounds_json"] = setup["question_rounds_json"]
    if "chosen_direction" in changes:
        chosen = _find_chosen_direction(changes["chosen_direction"], setup["direction_rounds_json"])
        previous = setup["chosen_direction_json"]
        # Tên tác giả tự đặt thì giữ, chỉ thay tên tạm và tên lấy từ hướng chọn trước đó.
        if title == _UNNAMED_BOOK_TITLE or (previous and title == previous["title"]):
            title = chosen["title"]
        values["chosen_direction_json"] = chosen
    if "author_note" in changes:
        values["author_note"] = _validate_author_text(changes["author_note"])
    if "title" in changes:
        if not isinstance(changes["title"], str):
            raise ValueError("Tên sách phải là chữ.")
        title = changes["title"]
    draft = dict(setup["setting_draft_json"])
    if "world" in changes:
        if "world" not in draft:
            raise ValueError("Chưa có gợi ý thế giới nào để sửa.")
        draft["world"] = apply_world_changes(
            connection, book_id, draft["world"], changes["world"]
        )
    if "people" in changes:
        draft["people"] = apply_people_changes(
            connection, book_id, _get_people_draft(setup), changes["people"]
        )
        setup["step_basis_json"].setdefault("character", _compute_character_basis(setup))
        values["step_basis_json"] = setup["step_basis_json"]
    if "character_pair" in changes:
        draft["people"] = apply_pair_change(
            connection, book_id, _get_people_draft(setup), changes["character_pair"]
        )
    if changes.get("renew_people"):
        if setup["chosen_direction_json"] is None:
            raise ValueError("Chưa chọn hướng truyện nào.")
        draft["people"] = rebuild_people_draft(
            connection, _get_people_draft(setup), setup["chosen_direction_json"]
        )
        setup["step_basis_json"]["character"] = _compute_character_basis(setup)
        values["step_basis_json"] = setup["step_basis_json"]
    if "writing" in changes:
        save_setup_writing(connection, book_id, changes["writing"])
    if "opening" in changes:
        draft["opening"] = apply_opening_changes(
            connection, book_id, _get_opening_draft(setup), changes["opening"]
        )
        setup["step_basis_json"].setdefault("opening", _compute_opening_basis(setup))
        values["step_basis_json"] = setup["step_basis_json"]
    if changes.get("renew_opening"):
        draft["opening"] = _renew_opening(setup)
        setup["step_basis_json"]["opening"] = _compute_opening_basis(setup)
        values["step_basis_json"] = setup["step_basis_json"]
    if draft != setup["setting_draft_json"]:
        values["setting_draft_json"] = draft
    if "setting_choice_json" in values and any(
        part.get("is_accepted") or part.get("arc_id") for part in draft.values()
    ):
        # Đã có phần vào sách thì đổi bối cảnh cũng phải vào sách, không thì màn nói một đằng sách một nẻo.
        save_setting_choice(connection, book_id, draft.get("world"), values["setting_choice_json"])
    if "keep_step" in changes:
        step = changes["keep_step"]
        if step not in setup["step_basis_json"]:
            raise ValueError("Phần cần giữ không hợp lệ.")
        values["step_basis_json"] = {
            **setup["step_basis_json"],
            step: _STEP_BASIS[step]({**setup, **values}),
        }
    _write_setup(connection, book_id, values, title=title)


def _write_setup(
    connection: sqlite3.Connection, book_id: int, values: dict[str, Any], *, title: str | None = None
) -> None:
    now = _now_iso()
    columns = "".join(f"{key} = ?, " for key in values)
    encoded = [
        json.dumps(value, ensure_ascii=False) if key.endswith("_json") else value
        for key, value in values.items()
    ]
    connection.execute(
        f"UPDATE book_setup SET {columns}updated_at = ? WHERE book_id = ?",
        (*encoded, now, book_id),
    )
    update_book(connection, book_id, title=title, _commit=False)


def _update_in_transaction(
    connection: sqlite3.Connection,
    book_id: int,
    build_values: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    connection.execute("BEGIN IMMEDIATE")
    try:
        require_preparing_book(connection, book_id)
        _write_setup(connection, book_id, build_values(get_book_setup(connection, book_id)))
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return get_book_setup(connection, book_id)


def add_question_round(
    connection: sqlite3.Connection, book_id: int, question_round: dict[str, Any]
) -> dict[str, Any]:
    """Ghi một lượt AI hỏi vào cuối danh sách; basis là bản ý tưởng mà AI đã đọc."""
    return _update_in_transaction(
        connection,
        book_id,
        lambda setup: {"question_rounds_json": [*setup["question_rounds_json"], question_round]},
    )


def add_direction_round(
    connection: sqlite3.Connection, book_id: int, direction_round: dict[str, Any], basis: str
) -> dict[str, Any]:
    """Ghi một lần AI đưa ba hướng; basis là bản ý tưởng và câu trả lời mà AI đã đọc."""
    return _update_in_transaction(
        connection,
        book_id,
        lambda setup: {
            "direction_rounds_json": [*setup["direction_rounds_json"], direction_round],
            "step_basis_json": {**setup["step_basis_json"], "direction": basis},
            "current_step": "direction" if setup["current_step"] == "idea" else setup["current_step"],
        },
    )


def _get_people_draft(setup: dict[str, Any]) -> dict[str, Any]:
    return setup["setting_draft_json"].get("people") or build_people_draft(
        setup["chosen_direction_json"]
    )


def _reach_step(setup: dict[str, Any], step: str) -> str:
    """Phần xa nhất tác giả đã tới, tính cả phần vừa mở."""
    return max(setup["current_step"], step, key=VALID_BOOK_SETUP_STEPS.index)


def save_world_suggestion(
    connection: sqlite3.Connection,
    book_id: int,
    suggestion: dict[str, Any],
    basis: str,
    *,
    power_only: bool = False,
) -> dict[str, Any]:
    """Ghi gợi ý thế giới của AI; basis là bản hướng truyện mà AI đã đọc."""

    def build(setup: dict[str, Any]) -> dict[str, Any]:
        draft = setup["setting_draft_json"]
        world = draft.get("world")
        if power_only and world:
            return {
                "setting_draft_json": {**draft, "world": replace_power_items(world, suggestion)}
            }
        return {
            "setting_draft_json": {**draft, "world": build_world_draft(suggestion, world)},
            "step_basis_json": {**setup["step_basis_json"], "world": basis},
            "current_step": _reach_step(setup, "world"),
        }

    return _update_in_transaction(connection, book_id, build)


def accept_setup_world(connection: sqlite3.Connection, book_id: int) -> dict[str, Any]:
    """Nhận phần thế giới: những mục đang tích vào sách, phần chưa nhận vẫn ở nơi thiết lập."""

    def build(setup: dict[str, Any]) -> dict[str, Any]:
        draft = setup["setting_draft_json"]
        if "world" not in draft:
            raise ValueError("Chưa có gợi ý thế giới nào để nhận.")
        world = accept_world_draft(
            connection, book_id, draft["world"], setup["setting_choice_json"]
        )
        return {
            "setting_draft_json": {**draft, "world": world},
            "current_step": _reach_step(setup, "character"),
        }

    return _update_in_transaction(connection, book_id, build)


def accept_setup_people(connection: sqlite3.Connection, book_id: int) -> dict[str, Any]:
    """Nhận những người đang tích vào sổ nhân vật, kèm quan hệ và cách gọi nhau."""

    def build(setup: dict[str, Any]) -> dict[str, Any]:
        # Bỏ qua phần Thế giới thì hồ sơ còn trống, mà xưng hô phải chọn theo bối cảnh tác giả đã chọn.
        save_setting_choice(
            connection,
            book_id,
            setup["setting_draft_json"].get("world"),
            setup["setting_choice_json"],
        )
        people = accept_people_draft(connection, book_id, _get_people_draft(setup))
        return {
            "setting_draft_json": {**setup["setting_draft_json"], "people": people},
            "step_basis_json": {
                **setup["step_basis_json"],
                "character": _compute_character_basis(setup),
            },
            "current_step": _reach_step(setup, "character"),
        }

    return _update_in_transaction(connection, book_id, build)


def _get_opening_draft(setup: dict[str, Any]) -> dict[str, Any]:
    if setup["chosen_direction_json"] is None:
        raise ValueError("Chưa chọn hướng truyện nào.")
    return setup["setting_draft_json"].get("opening") or build_opening_draft(
        setup["chosen_direction_json"]
    )


def _renew_opening(setup: dict[str, Any]) -> dict[str, Any]:
    """Lấy lại hai ô của phần đầu truyện theo hướng đang chọn, bỏ các chặng cũ."""
    draft = _get_opening_draft(setup)
    return {
        **build_opening_draft(setup["chosen_direction_json"]),
        "arc_id": draft["arc_id"],
        "act_id": draft["act_id"],
    }


def prepare_opening(connection: sqlite3.Connection, book_id: int) -> tuple[int, str]:
    """Ghi arc và hồi một để plan_unit đọc; trả id của hồi một và bản hướng truyện mà AI sắp đọc."""
    act_id = 0

    def build(setup: dict[str, Any]) -> dict[str, Any]:
        # Bỏ qua cả phần Thế giới lẫn Nhân vật thì hồ sơ còn trống, mà AI chia chặng đọc bối cảnh ở đó.
        save_setting_choice(
            connection,
            book_id,
            setup["setting_draft_json"].get("world"),
            setup["setting_choice_json"],
        )
        opening = write_opening_units(
            connection, book_id, _get_opening_draft(setup), _build_arc_purpose(setup)["text"]
        )
        nonlocal act_id
        act_id = opening["act_id"]
        return {
            "setting_draft_json": {**setup["setting_draft_json"], "opening": opening},
            "step_basis_json": {"opening": _compute_opening_basis(setup), **setup["step_basis_json"]},
            "current_step": _reach_step(setup, "opening"),
        }

    setup = _update_in_transaction(connection, book_id, build)
    return act_id, setup["step_basis_json"]["opening"]


def save_opening_plan(
    connection: sqlite3.Connection,
    book_id: int,
    suggestion: dict[str, Any],
    payoff_plans: list[str],
    basis: str,
) -> dict[str, Any]:
    """Ghi các chặng AI vừa chia vào nơi thiết lập, chờ tác giả nhận; basis là bản hướng truyện mà AI đã đọc."""

    def build(setup: dict[str, Any]) -> dict[str, Any]:
        opening = _get_opening_draft(setup)
        plan = build_opening_plan(suggestion, payoff_plans, opening["planned_chapters"])
        return {
            "setting_draft_json": {
                **setup["setting_draft_json"],
                "opening": {**opening, "plan": plan},
            },
            "step_basis_json": {**setup["step_basis_json"], "opening": basis},
        }

    return _update_in_transaction(connection, book_id, build)


def _copy_story_to_plot(
    connection: sqlite3.Connection, book_id: int, setup: dict[str, Any], accept_opening: bool
) -> None:
    """Chép điều tác giả đã viết hoặc đã chọn sang mục Cốt truyện, vì các vai viết chương không đọc book_setup."""
    arc = _build_arc_purpose(setup)
    saved = setup["setting_draft_json"].get("opening")
    if arc["source"] is None or (not accept_opening and has_other_arc(connection, book_id, saved)):
        return
    if arc["source"] == "idea":
        create_plot_unit(
            connection, book_id, {"level": "arc", "purpose": arc["text"]}, _commit=False
        )
        return
    # "Vào viết luôn" ở phần khác mà hướng truyện đã đổi thì hai ô viết theo hướng cũ không còn đúng.
    is_old = not accept_opening and "opening" in setup["stale_steps"]
    opening = write_opening_units(
        connection,
        book_id,
        _renew_opening(setup) if is_old else _get_opening_draft(setup),
        arc["text"],
    )
    if accept_opening and opening["plan"]:
        accept_opening_plan(connection, book_id, opening)
    elif opening["plan"] is None:
        forget_plan_suggestion(connection, opening["act_id"])


def finish_book_setup(
    connection: sqlite3.Connection, book_id: int, *, accept_opening: bool = False
) -> dict[str, Any]:
    """Bắt đầu viết: chép bối cảnh và cốt truyện đã chọn vào sách rồi đổi trạng thái sang ready.

    accept_opening: tác giả bấm ở phần Kế hoạch mở đầu, nên nhận đúng những gì đang hiện ở đó.
    """
    connection.execute("BEGIN IMMEDIATE")
    try:
        book = _require_editable_book(connection, book_id)
        setup = get_book_setup(connection, book_id)
        if book["setup_status"] == "preparing":
            choice = setup["setting_choice_json"]
            profile = get_setting_profile(connection, book_id)
            # Hồ sơ đã có câu nào (nhận ở phần Thế giới) thì giữ nguyên cả bốn, không trộn hai nguồn.
            if all(profile[key] is None for key in _CHOICE_KEYS) and any(
                choice[key] is not None for key in _CHOICE_KEYS
            ):
                profile.pop("book_id")
                update_setting_profile(
                    connection, book_id, {**profile, **choice}, _action=None, _commit=False
                )
            _copy_story_to_plot(connection, book_id, setup, accept_opening)
            connection.execute(
                "UPDATE book SET setup_status = 'ready', updated_at = ? WHERE id = ?",
                (_now_iso(), book_id),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return get_book_setup(connection, book_id)
