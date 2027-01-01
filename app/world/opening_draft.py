"""Kế hoạch mở đầu ở nơi thiết lập sách: arc và hồi một lấy từ hướng đã chọn, kèm các chặng AI chia (GĐ8d 8d.4)."""

import re
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.world.character import list_characters
from app.world.foreshadow import create_foreshadow
from app.world.plan_review import _parse_stage_line
from app.world.plot_unit import (
    _TEXT_FIELD_SPECS,
    _get_raw_plot_unit,
    _validate_text_field,
    create_plot_unit,
    update_plot_unit,
)

_CAST_KEYS = ("focus", "may_appear", "absent")
_DEFAULT_OPENING_CHAPTERS = 12
_MAX_OPENING_CHAPTERS = 60
_MAX_STAGE_CHAPTERS = 20
# Tác giả chọn trong số AI đưa; mấy mục đầu tích sẵn để không phải bấm từng mục.
_PICKED_THREADS = 3
_MAX_THREAD_LABEL = 200
_MAX_THREAD_TEXT = 2000
_SENTENCE_END_RE = re.compile(r"[.!?…]+[\"”’)\]]*(?=\s|$)|\n")


def cut_at_sentence(text: str, limit: int) -> str:
    """Cắt chữ dài ở cuối câu gần nhất; câu ấy nằm ở nửa đầu thì cắt ở khoảng trắng, để khỏi mất quá nhiều."""
    text = unicodedata.normalize("NFC", text).strip()
    if len(text) <= limit:
        return text
    head = text[:limit]
    # Dấu chấm nằm đúng chỗ cắt chỉ là hết câu khi sau nó là khoảng trắng.
    ends = [m.end() for m in _SENTENCE_END_RE.finditer(text) if m.end() <= limit]
    if ends and ends[-1] * 2 >= limit:
        return head[: ends[-1]].rstrip()
    return (head.rsplit(None, 1)[0] if re.search(r"\s", head) else head).rstrip()


def build_arc_purpose(setup: dict[str, Any], answers: list[dict[str, str]]) -> dict[str, Any]:
    """Mục đích của arc lấy từ điều sách đang có (THIET_KE_DOT_MOT.md mục 4.1)."""
    direction = setup["chosen_direction_json"]
    if direction:
        note = setup["author_note"].strip()
        source = "direction"
        # Chữ của tác giả đứng đầu, vì đoạn dài quá trần thì bị cắt từ cuối lên.
        author_part = f"Tác giả dặn, đúng hơn mọi điều ghi bên dưới: {note}" if note else ""
        parts = [author_part, direction["premise"], direction["engine"]]
    else:
        source = "idea"
        author_part = "\n".join(
            [
                setup["author_text"].strip(),
                *(f"Hỏi: {item['question']}\nTrả lời: {item['answer']}" for item in answers),
            ]
        )
        parts = [author_part]
    full = unicodedata.normalize("NFC", "\n".join(part for part in parts if part)).strip()
    author_part = unicodedata.normalize("NFC", author_part).strip()
    limit = _TEXT_FIELD_SPECS["purpose"][1]
    is_cut = len(author_part) > limit
    text = cut_at_sentence(full, limit)
    return {
        "source": source if full else None,
        # Lời tác giả vừa khít trần mà không có dấu chấm cuối thì cắt ở cuối câu sẽ mất câu cuối.
        "text": text if is_cut or len(text) >= len(author_part) else author_part,
        "is_cut": is_cut,
    }


def build_opening_draft(direction: dict[str, Any]) -> dict[str, Any]:
    """Phần đầu truyện theo hướng đã chọn, chưa chia chặng."""
    return {
        "arc_id": None,
        "act_id": None,
        "purpose": cut_at_sentence(direction["first_act"], _TEXT_FIELD_SPECS["purpose"][1]),
        "end_state": cut_at_sentence(
            direction["first_act_end"], _TEXT_FIELD_SPECS["end_state"][1]
        ),
        "planned_chapters": _DEFAULT_OPENING_CHAPTERS,
        "plan": None,
    }


def build_opening_plan(
    suggestion: dict[str, Any], payoff_plans: list[str], planned_chapters: int
) -> dict[str, Any]:
    """Đổi đề xuất của plan_unit sang bản tác giả sửa được trên màn."""
    lines = [_parse_stage_line(" ".join(line.split())) for line in suggestion["stages"]["stages"]]
    counts = [line["chapter_count"] for line in lines]
    unknown = counts.count(None)
    if unknown:
        # AI không ghi số chương thì chia đều phần còn lại.
        share = (planned_chapters - sum(n or 0 for n in counts)) // unknown
        counts = [n or max(1, share) for n in counts]
    return {
        "created_at": suggestion["created_at"],
        "stages": [
            {
                "text": line["title"],
                "chapter_count": min(count, _MAX_STAGE_CHAPTERS),
                "is_turn": index == suggestion["stages"]["turn_stage"],
            }
            for index, (line, count) in enumerate(zip(lines, counts), start=1)
        ],
        "cast": {key: suggestion["cast"][key] for key in _CAST_KEYS},
        "hidden_threads": [
            {
                "id": index,
                "label": cut_at_sentence(item["label"], _MAX_THREAD_LABEL),
                "content": cut_at_sentence(item["content"], _MAX_THREAD_TEXT),
                "category": item["category"],
                "payoff_plan": cut_at_sentence(payoff_plans[index], _MAX_THREAD_TEXT),
                "is_picked": index < _PICKED_THREADS,
            }
            for index, item in enumerate(suggestion["hidden_threads"])
            if item["content"]
        ],
    }


def _fill_cast(cast: dict[str, list[int]], live_ids: list[int]) -> dict[str, list[int]]:
    """Bỏ người không còn trong sách; người chưa được xếp thì để ở nhóm có thể ghé vào."""
    placed = {i for key in _CAST_KEYS for i in cast[key]}
    filled = {key: [i for i in cast[key] if i in live_ids] for key in _CAST_KEYS}
    filled["may_appear"] += [i for i in live_ids if i not in placed]
    return filled


def _list_live_ids(connection: sqlite3.Connection, book_id: int) -> list[int]:
    return [int(person["id"]) for person in list_characters(connection, book_id)]


def read_opening_draft(
    connection: sqlite3.Connection,
    book_id: int,
    draft: dict[str, Any] | None,
    direction: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Kế hoạch mở đầu để hiện lên màn; chưa chọn hướng truyện thì chưa có gì."""
    if direction is None:
        return None
    draft = draft or build_opening_draft(direction)
    people = list_characters(connection, book_id)
    plan = draft["plan"]
    if plan:
        plan = {**plan, "cast": _fill_cast(plan["cast"], [int(p["id"]) for p in people])}
    return {
        **{key: draft[key] for key in ("purpose", "end_state", "planned_chapters")},
        "plan": plan,
        "people": [{"id": int(p["id"]), "name": p["name"]} for p in people],
    }


def _validate_count(value: Any, maximum: int) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"Số chương phải từ 1 đến {maximum}.")
    return value


def _validate_required_text(value: Any, field: str) -> str:
    text = _validate_text_field(value, field)
    if not text:
        raise ValueError(f"{_TEXT_FIELD_SPECS[field][0]} không được để trống.")
    return text


def _format_stage_notes(stages: list[dict[str, Any]]) -> str:
    """Đúng khuôn mục Cốt truyện đọc được số chương của từng chặng."""
    return "\n".join(
        f"Chặng {number} ({stage['chapter_count']} chương): {stage['text']}"
        + (" (điểm ngoặt)" if stage["is_turn"] else "")
        for number, stage in enumerate(stages, start=1)
    )


def _apply_plan_changes(
    connection: sqlite3.Connection, book_id: int, plan: dict[str, Any], changes: Any
) -> dict[str, Any]:
    if not isinstance(changes, dict) or set(changes) != {
        "created_at",
        "stages",
        "cast",
        "hidden_threads",
    }:
        raise ValueError("Kế hoạch cần lưu không hợp lệ.")
    if changes["created_at"] != plan["created_at"]:
        raise _tag_error(ValueError("AI đã chia lại các chặng."), "bs_plan_changed")
    stages, cast, threads = changes["stages"], changes["cast"], changes["hidden_threads"]
    if (
        not isinstance(stages, list)
        or not all(
            isinstance(stage, dict)
            and set(stage) == {"text", "chapter_count", "is_turn"}
            and isinstance(stage["text"], str)
            and stage["text"].strip()
            and type(stage["is_turn"]) is bool
            for stage in stages
        )
        or sum(stage["is_turn"] for stage in stages) > 1
    ):
        raise ValueError("Danh sách chặng không hợp lệ.")
    stages = [
        {
            "text": " ".join(unicodedata.normalize("NFC", stage["text"]).split()),
            "chapter_count": _validate_count(stage["chapter_count"], _MAX_STAGE_CHAPTERS),
            "is_turn": stage["is_turn"],
        }
        for stage in stages
    ]
    # Kiểm ngay lúc sửa, để tới lúc bắt đầu viết không còn gì hỏng.
    _validate_text_field(_format_stage_notes(stages), "stage_notes")
    if (
        not isinstance(cast, dict)
        or set(cast) != set(_CAST_KEYS)
        or not all(isinstance(ids, list) and all(type(i) is int for i in ids) for ids in cast.values())
        or len({i for ids in cast.values() for i in ids}) != sum(map(len, cast.values()))
    ):
        raise ValueError("Danh sách người có mặt không hợp lệ.")
    known = {item["id"]: item for item in plan["hidden_threads"]}
    if not isinstance(threads, list) or not all(
        isinstance(item, dict)
        and set(item) == {"id", "is_picked"}
        and item["id"] in known
        and type(item["is_picked"]) is bool
        for item in threads
    ):
        raise ValueError("Những điều đang giấu cần lưu không hợp lệ.")
    picks = {item["id"]: item["is_picked"] for item in threads}
    return {
        "created_at": plan["created_at"],
        "stages": stages,
        "cast": _fill_cast(cast, _list_live_ids(connection, book_id)),
        "hidden_threads": [
            {**item, "is_picked": picks.get(item["id"], item["is_picked"])}
            for item in plan["hidden_threads"]
        ],
    }


def apply_opening_changes(
    connection: sqlite3.Connection, book_id: int, draft: dict[str, Any], changes: Any
) -> dict[str, Any]:
    """Ghi chữ tác giả sửa ở Kế hoạch mở đầu; chưa ghi gì vào mục Cốt truyện."""
    if not isinstance(changes, dict) or set(changes) - {
        "purpose",
        "end_state",
        "planned_chapters",
        "plan",
    }:
        raise ValueError("Kế hoạch mở đầu cần lưu không hợp lệ.")
    draft = dict(draft)
    for key in ("purpose", "end_state"):
        if key in changes:
            draft[key] = _validate_required_text(changes[key], key)
    if "planned_chapters" in changes:
        draft["planned_chapters"] = _validate_count(
            changes["planned_chapters"], _MAX_OPENING_CHAPTERS
        )
    if "plan" in changes:
        if draft["plan"] is None:
            raise ValueError("AI chưa chia chặng nào để sửa.")
        draft["plan"] = _apply_plan_changes(connection, book_id, draft["plan"], changes["plan"])
    return draft


def has_other_arc(
    connection: sqlite3.Connection, book_id: int, draft: dict[str, Any] | None
) -> bool:
    """Sách đã có arc không do Kế hoạch mở đầu tạo ra."""
    own_id = draft["arc_id"] if draft else None
    return (
        connection.execute(
            "SELECT 1 FROM plot_unit WHERE book_id = ? AND level = 'arc' AND id IS NOT ?",
            (book_id, own_id),
        ).fetchone()
        is not None
    )


def _write_plot_unit(
    connection: sqlite3.Connection, book_id: int, unit_id: int | None, fields: dict[str, Any], **new: Any
) -> int:
    if unit_id is not None and _get_raw_plot_unit(connection, unit_id) is not None:
        update_plot_unit(connection, unit_id, fields, _commit=False)
        return unit_id
    return int(create_plot_unit(connection, book_id, {**new, **fields}, _commit=False)["id"])


def write_opening_units(
    connection: sqlite3.Connection, book_id: int, draft: dict[str, Any], arc_purpose: str
) -> dict[str, Any]:
    """Tạo (hoặc chép lại) arc và hồi một, chưa có chặng; trả draft kèm id của hai dòng ấy."""
    arc_id = _write_plot_unit(
        connection, book_id, draft["arc_id"], {"purpose": arc_purpose}, level="arc"
    )
    act_id = _write_plot_unit(
        connection,
        book_id,
        draft["act_id"],
        {key: draft[key] for key in ("purpose", "end_state", "planned_chapters")},
        level="act",
        parent_id=arc_id,
    )
    return {**draft, "arc_id": arc_id, "act_id": act_id}


def accept_opening_plan(
    connection: sqlite3.Connection, book_id: int, draft: dict[str, Any]
) -> None:
    """Đưa các chặng, người có mặt và những điều đang giấu còn dấu tích vào hồi một."""
    plan, act_id = draft["plan"], draft["act_id"]
    update_plot_unit(
        connection,
        act_id,
        {
            "stage_notes": _format_stage_notes(plan["stages"]),
            "turn": next((stage["text"] for stage in plan["stages"] if stage["is_turn"]), ""),
            "cast_json": _fill_cast(plan["cast"], _list_live_ids(connection, book_id)),
        },
        _commit=False,
    )
    for item in plan["hidden_threads"]:
        if not item["is_picked"]:
            continue
        created = create_foreshadow(
            connection,
            book_id,
            {
                "label": item["label"],
                "content": item["content"],
                "payoff_plan": item["payoff_plan"],
                "weight": "major",
            },
            _commit=False,
        )
        connection.execute(
            "UPDATE foreshadow SET planned_plot_unit_id = ? WHERE id = ?", (act_id, created["id"])
        )
    forget_plan_suggestion(connection, act_id)


def forget_plan_suggestion(connection: sqlite3.Connection, act_id: int) -> None:
    """Đề xuất đã nhận hoặc đã cũ thì mục Cốt truyện không mời nhận lại."""
    connection.execute(
        "UPDATE plot_unit SET last_plan_suggestion_json = NULL WHERE id = ?", (act_id,)
    )
