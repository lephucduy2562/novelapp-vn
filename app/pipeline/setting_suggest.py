"""Vai setting_suggest: gợi ý thế giới theo hướng truyện đã chọn (GĐ8d 8d.3)."""

import json
import sqlite3
from typing import Any

import httpx

from app.pipeline.book_setup_run import (
    BookSetupRun,
    _build_author_note_blocks,
    build_setup_input_blocks,
    call_setup_role,
    clean_text,
    save_unless_stopped,
)
from app.world import (
    VALID_CULTURAL_SPHERES,
    VALID_POWER_MODES,
    VALID_SETTING_GROUPS,
    VALID_SETTING_SOURCES,
    VALID_STORY_ELEMENTS,
    VALID_TEMPORAL_ERAS,
    VALID_WORLD_RULE_MODES,
    get_book_setup,
    save_world_suggestion,
)
from app.world.book_setup import _compute_world_basis, _read_direction

_MAX_FIXED_FACTS = 6
_MAX_FACT_LENGTH = 500
_MAX_TITLE_LENGTH = 200
_MAX_OUTPUT_TOKENS = 32000
_CHOICE_VALUES = {
    "cultural_sphere": VALID_CULTURAL_SPHERES,
    "temporal_era": VALID_TEMPORAL_ERAS,
    "world_rule_mode": VALID_WORLD_RULE_MODES,
}
_GENDER_WORDS = {"male": "nam", "female": "nữ", "other": "khác"}
_POWER_MODE_WORDS = {
    "none": "không ai có gì khác người thường",
    "soft": "có, nhưng không xếp bậc",
    "ranked": "có thang bậc rõ ràng",
}


def _list_dicts(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _is_fact(text: str) -> bool:
    return 0 < len(text) <= _MAX_FACT_LENGTH


def check_setting_suggest(
    data: dict[str, Any], choice: dict[str, Any], power_mode: str | None = None
) -> list[dict[str, Any]]:
    """Kiểm khuôn gợi ý thế giới; câu tác giả đã chọn thì lấy theo tác giả nên không cần xét."""
    errors = []
    if not clean_text(data.get("summary")):
        errors.append({"code": "summary", "message": 'Thiếu "summary".'})
    picked = {}
    for key, valid in _CHOICE_VALUES.items():
        picked[key] = choice[key] or clean_text(data.get(key))
        if picked[key] not in valid:
            errors.append(
                {"code": key, "message": f'"{key}" phải là một trong: {", ".join(sorted(valid))}.'}
            )
    if (picked["cultural_sphere"], picked["temporal_era"]) == (
        "vn_indigenous",
        "early_modern_transitional",
    ):
        errors.append(
            {
                "code": "era",
                "message": "Truyện ở Việt Nam không dùng early_modern_transitional, hãy chọn thời khác.",
            }
        )
    power = data.get("power_system")
    power = power if isinstance(power, dict) else {}
    if clean_text(power.get("mode")) not in VALID_POWER_MODES:
        errors.append({"code": "mode", "message": '"power_system.mode" phải là none, soft hoặc ranked.'})
    elif power_mode and clean_text(power["mode"]) != power_mode:
        errors.append(
            {"code": "mode", "message": f'Tác giả đã chọn mức "{power_mode}", không được đổi.'}
        )
    if not clean_text(power.get("reason")) or not _is_fact(clean_text(power.get("fact"))):
        errors.append(
            {
                "code": "power",
                "message": '"power_system" phải có đủ "reason" và "fact" (một câu ngắn).',
            }
        )
    facts, entries = _list_dicts(data.get("fixed_facts")), _list_dicts(data.get("entries"))
    if not all(_is_fact(clean_text(fact.get("content"))) for fact in facts):
        errors.append(
            {
                "code": "fixed_facts",
                "message": f'Mỗi mục trong "fixed_facts" phải có "content" dưới {_MAX_FACT_LENGTH} ký tự.',
            }
        )
    if not entries or not all(
        0 < len(clean_text(entry.get("title"))) <= _MAX_TITLE_LENGTH
        and clean_text(entry.get("content"))
        for entry in entries
    ):
        errors.append(
            {
                "code": "entries",
                "message": '"entries" phải có ít nhất một mục, mục nào cũng đủ "title" và "content".',
            }
        )
    return errors


def _clean_setting_suggestion(data: dict[str, Any]) -> dict[str, Any]:
    power = data["power_system"]
    entries = _list_dicts(data["entries"])
    raw = [
        *({**f, "group": "fact"} for f in _list_dicts(data.get("fixed_facts"))[:_MAX_FIXED_FACTS]),
        *(e for e in entries if clean_text(power["mode"]) != "none" or e.get("group") != "power"),
    ]
    # Truyện có mục nhớ lại từ nguyên tác thì mục quên ghi nguồn cũng phải kiểm lại cho chắc.
    unlabelled = "memory" if any(item.get("source") == "memory" for item in raw) else "ai"
    items = []
    for item in raw:
        source = clean_text(item.get("source")) or unlabelled
        group = item.get("group")
        items.append(
            {
                "group": group if group in ("fact", *VALID_SETTING_GROUPS) else "other",
                "title": clean_text(item.get("title")),
                "content": clean_text(item["content"]),
                "source": source if source in VALID_SETTING_SOURCES else "ai",
            }
        )
    elements = data.get("story_elements")
    return {
        "summary": clean_text(data["summary"]),
        **{key: clean_text(data.get(key)) for key in _CHOICE_VALUES},
        "story_elements": [
            value for value in VALID_STORY_ELEMENTS if value in elements
        ]
        if isinstance(elements, list)
        else [],
        "power": {key: clean_text(power[key]) for key in ("mode", "reason", "fact")},
        "items": items,
    }


def _build_setting_blocks(setup: dict[str, Any], power_mode: str | None) -> list[str]:
    direction = _read_direction(setup)
    people = [
        {
            **{key: value for key, value in person.items() if key != "later"},
            "gender": _GENDER_WORDS[person["gender"]],
        }
        for person in direction["people"]
    ]
    blocks = [
        *build_setup_input_blocks(setup),
        "## Hướng truyện tác giả đã chọn\n"
        + json.dumps({**direction, "people": people}, ensure_ascii=False, indent=1),
        *_build_author_note_blocks(setup),
    ]
    if power_mode:
        blocks.append(
            "## Mức sức mạnh tác giả đã chọn\n"
            f'"mode" là "{power_mode}": {_POWER_MODE_WORDS[power_mode]}.'
        )
    return blocks


def suggest_setting(
    connection: sqlite3.Connection,
    book_id: int,
    run: BookSetupRun,
    config: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Nhờ AI dựng thế giới rồi ghi vào nơi thiết lập; power_only thì chỉ thay phần sức mạnh."""
    setup = get_book_setup(connection, book_id)
    if setup["chosen_direction_json"] is None:
        raise ValueError("Chọn một hướng truyện trước khi dựng thế giới.")
    draft = setup["world_draft"]
    # Mức sức mạnh tác giả đã tự chọn thì lần gợi ý sau phải theo.
    is_author_mode = draft and (run.power_only or draft["power"]["is_author_choice"])
    power_mode = draft["power"]["mode"] if is_author_mode else None
    # Gợi ý riêng phần sức mạnh thì bối cảnh giữ nguyên bản đang có, không xét lại.
    choice = draft if draft and run.power_only else setup["setting_choice_json"]
    data = call_setup_role(
        connection,
        book_id,
        run,
        _build_setting_blocks(setup, power_mode),
        lambda answer: check_setting_suggest(answer, choice, power_mode),
        config=config,
        transport=transport,
        max_output_tokens=_MAX_OUTPUT_TOKENS,
    )
    return save_unless_stopped(
        run,
        lambda: save_world_suggestion(
            connection,
            book_id,
            _clean_setting_suggestion(data),
            _compute_world_basis(setup),
            power_only=run.power_only,
        ),
    )
