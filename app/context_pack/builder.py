"""Dựng gói ngữ cảnh có ngân sách ký tự cho từng chương và từng vai AI."""

from dataclasses import dataclass, field
import json
import re
import sqlite3
import tomllib
from typing import Any
import unicodedata

from app.context_pack.scene_lore_entries import _build_lore_index_lines, _list_scene_lore_entries
from app.world.character_card import _snapshot_prompt_label
from app.storage import get_book, get_chapter, get_chapter_version, list_chapters
from app.storage.library import _get_last_valid_scene
from app.world import (
    address_terms_at,
    calendar_day_label,
    format_story_date,
    format_story_day,
    get_chapter_context,
    get_plot_thread_health,
    get_setting_profile,
    last_parallel_chapter_number,
    list_calendar_marks,
    list_character_goals,
    list_character_pairs,
    list_characters,
    list_fixed_facts,
    list_lore_entries,
    list_plot_threads,
    list_recent_character_scene_traces,
    list_state_rows,
    list_story_events,
    load_character_card_schema,
    relative_day_label,
    story_day_to_date,
)

# Mặc định cho v1.0
DEFAULT_CONTEXT_BUDGET_CHARS: dict[str, int] = {
    "outline": 110000,
    "brief": 366000,
    "draft": 90000,
    "refine": 110000,
    "summarize": 30000,
    "update_state": 132000,
    "plan_unit": 170000,
    "consolidate": 120000,
}
_MAX_STORY_EVENTS = 30
_MAX_CHAPTER_SUMMARIES = 3
_PREVIOUS_CHAPTER_TAIL_CHARS = 1500

VALID_CONTEXT_PACK_ROLES: frozenset[str] = frozenset({"outline", "draft"})

_ALLOWED_OUTLINE_KEYS: frozenset[str] = frozenset(
    {"text", "speaking_pairs"}
)
_REQUIRED_OUTLINE_KEYS: tuple[str, ...] = ("text", "speaking_pairs")

_CULTURAL_SPHERE_LABELS: dict[str, str] = {
    "vn_indigenous": "Việt Nam",
    "east_asian_sinosphere": "Trung Hoa",
    "western_euro_american": "Phương Tây",
    "global_multicultural": "Nhiều nước cùng có mặt",
    "fictional_neutral": "Không giống nước nào",
}

_TEMPORAL_ERA_LABELS: dict[str, str] = {
    "pre_modern": "Thời xưa",
    "early_modern_transitional": "Cận đại",
    "contemporary_modern": "Thời nay",
    "futuristic": "Tương lai",
    "apocalypse": "Tận thế",
}

_WORLD_RULE_MODE_LABELS: dict[str, str] = {
    "mundane_realistic": "Như đời thật",
    "martial_arts": "Võ công",
    "cultivation_qi_alchemy": "Tu tiên",
    "magic_supernatural_esoteric": "Phép thuật, dị năng",
    "ghost_occult": "Ma quỷ, tâm linh",
}

_STORY_ELEMENT_LABELS: dict[str, str] = {
    "transmigration": "Xuyên không",
    "rebirth": "Trọng sinh",
    "system": "Hệ thống",
    "game_world": "Vào trong trò chơi",
    "multi_world": "Đi qua nhiều thế giới",
}

_NARRATIVE_POV_LABELS: dict[str, str] = {
    "first_person": "Ngôi thứ nhất",
    "second_person": "Ngôi thứ hai",
    "third_limited": "Ngôi thứ ba, theo một nhân vật",
}

_CHAPTER_TONE_LABELS: dict[str, str] = {
    "private": "Riêng tư",
    "formal": "Trang trọng",
}

_STORY_LAYER_LABELS: dict[str, str] = {
    "main": "Truyện chính",
    "nested_story": "Truyện lồng",
    "filming": "Đóng phim",
    "game": "Trò chơi nhập vai",
    "dream_or_flashback": "Giấc mơ, hồi tưởng",
}

_CHARACTER_GENDER_LABELS: dict[str, str] = {
    "male": "Nam",
    "female": "Nữ",
    "other": "Khác",
}

_CHARACTER_GENERATION_LABELS: dict[str, str] = {
    "child": "Trẻ em",
    "teen": "Thiếu niên",
    "young_adult": "Thanh niên",
    "middle_aged": "Trung niên",
    "elderly": "Người già",
}

_TIME_OF_DAY_LABELS: dict[str, str] = {
    "morning": "buổi sáng",
    "noon": "buổi trưa",
    "afternoon": "buổi chiều",
    "evening": "buổi tối",
    "night": "ban đêm",
}

_TIME_OF_DAY_RANK: dict[str | None, int] = {
    "night": 5,
    "evening": 4,
    "afternoon": 3,
    "noon": 2,
    "morning": 1,
    None: 0,
}

_PLOT_DENSITY_OUTLINE_LINES: dict[str, str] = {
    "slice_of_life": (
        "Mật độ cốt truyện: Đời thường — khoảng 60–80% số nhịp là đời thường hoặc nhân vật; "
        "chương được phép không có nhịp cốt truyện."
    ),
    "balanced": (
        "Mật độ cốt truyện: Cân bằng — khoảng 30–50% số nhịp là đời thường hoặc nhân vật; "
        "không quá 2 chương liền không có nhịp cốt truyện."
    ),
    "driven": (
        "Mật độ cốt truyện: Dồn dập — nhiều nhất 20% số nhịp là đời thường hoặc nhân vật; "
        "chương nào cũng có nhịp cốt truyện."
    ),
}


class ContextBudgetError(ValueError):
    """Lỗi khi phần bắt buộc của gói ngữ cảnh vượt quá ngân sách ký tự."""

    def __init__(
        self,
        required_chars: int,
        budget_chars: int,
        fixed_fact_chars: int,
    ) -> None:
        self.required_chars = required_chars
        self.budget_chars = budget_chars
        self.fixed_fact_chars = fixed_fact_chars
        self._error_code = "er_ctx_budget"
        self._error_params = {
            "k": required_chars,
            "budget": budget_chars,
            "f": fixed_fact_chars,
        }
        super().__init__(
            f"Phần bắt buộc của gói ngữ cảnh dài {required_chars} ký tự, "
            f"vượt ngân sách {budget_chars} ký tự. "
            f"Sự thật cố định chiếm {fixed_fact_chars} ký tự — "
            f"hãy rút gọn danh sách sự thật cố định."
        )


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _load_prompt_toml(file_name: str) -> dict[str, Any]:
    from app.pipeline.role_prompt import load_prompt_file

    content, _ = load_prompt_file(file_name)
    data = tomllib.loads(content)
    return data if isinstance(data, dict) else {}


def build_setting_clauses(setting_profile: dict[str, Any] | None) -> str:
    """Ghép câu dặn bối cảnh từ hồ sơ bối cảnh theo bảng mệnh đề trong setting_clauses.toml."""
    if not isinstance(setting_profile, dict):
        return ""
    data = _load_prompt_toml("setting_clauses.toml")
    clauses: list[str] = []

    for axis in ("cultural_sphere", "temporal_era", "world_rule_mode"):
        clause = data[axis].get(setting_profile.get(axis))
        if clause:
            clauses.append(clause)

    # Đứng trước phần điều đặc biệt để không bao giờ bị cắt khi khối vượt trần.
    for item in data["combined"]:
        if all(setting_profile.get(key) in allowed for key, allowed in item["when"].items()):
            clauses.append(item["text"])

    chosen = setting_profile.get("story_elements") or []
    clauses.extend(text for key, text in data["story_elements"].items() if key in chosen)

    return _to_nfc(" ".join(clauses))


def _validate_outline(
    outline: Any,
    role: str,
    active_char_ids: set[int],
) -> dict[str, Any] | None:
    if outline is None:
        return None
    if role == "outline":
        raise ValueError("Bước dàn ý chưa có dàn ý để đưa vào.")
    if not isinstance(outline, dict):
        raise ValueError("Dàn ý không hợp lệ.")

    for key in outline:
        if key not in _ALLOWED_OUTLINE_KEYS:
            raise ValueError(f"Trường không hợp lệ trong dàn ý: '{key}'.")
    for req_key in _REQUIRED_OUTLINE_KEYS:
        if req_key not in outline:
            raise ValueError(f"Dàn ý thiếu trường: '{req_key}'.")

    raw_text = outline["text"]
    if not isinstance(raw_text, str):
        raise ValueError("Nội dung dàn ý không được để trống.")
    norm_text = _to_nfc(raw_text).strip()
    if not norm_text:
        raise ValueError("Nội dung dàn ý không được để trống.")

    raw_pairs = outline["speaking_pairs"]
    if not isinstance(raw_pairs, list):
        raise ValueError(f"Cặp nhân vật không hợp lệ trong dàn ý: '{raw_pairs}'.")

    normalized_pairs: list[tuple[int, int]] = []
    seen_pairs: set[tuple[int, int]] = set()
    for pair in raw_pairs:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(f"Cặp nhân vật không hợp lệ trong dàn ý: '{pair}'.")
        first_id, second_id = pair[0], pair[1]
        if (
            isinstance(first_id, bool)
            or not isinstance(first_id, int)
            or isinstance(second_id, bool)
            or not isinstance(second_id, int)
            or first_id == second_id
            or first_id not in active_char_ids
            or second_id not in active_char_ids
        ):
            raise ValueError(f"Cặp nhân vật không hợp lệ trong dàn ý: '{pair}'.")
        canon_pair = (min(first_id, second_id), max(first_id, second_id))
        if canon_pair not in seen_pairs:
            seen_pairs.add(canon_pair)
            normalized_pairs.append(canon_pair)

    return {
        "text": norm_text,
        "speaking_pairs": sorted(normalized_pairs),
    }


def _format_chapter_day_line(
    story_day_start: int | None,
    story_day_end: int | None,
    marks_by_day: dict[int, str],
    profile: dict[str, Any] | None = None,
) -> str:
    if story_day_start is None:
        return "chưa rõ"
    is_solar = isinstance(profile, dict) and profile.get("calendar_kind") == "solar"
    if is_solar:
        if story_day_end is not None and story_day_end != story_day_start:
            start_date_text = format_story_date(story_day_start, profile)
            end_date_text = format_story_date(story_day_end, profile)
            if start_date_text and end_date_text:
                base = (
                    f"{start_date_text} – {end_date_text} "
                    f"(ngày truyện {story_day_start}–{story_day_end})"
                )
            else:
                base = f"ngày truyện {story_day_start}–{story_day_end}"
        else:
            base = format_story_day(story_day_start, profile)
    elif story_day_end is not None and story_day_end != story_day_start:
        base = f"ngày {story_day_start}–{story_day_end}"
    else:
        base = f"ngày {story_day_start}"
    if story_day_start in marks_by_day:
        return f"{base}, {marks_by_day[story_day_start]}"
    return base


def _build_setting_profile_lines(
    profile: dict[str, Any],
    chapter: dict[str, Any],
    chapter_ctx: dict[str, Any],
    marks_by_day: dict[int, str],
) -> list[str]:
    cultural_val = profile.get("cultural_sphere")
    cultural_label = (
        _CULTURAL_SPHERE_LABELS[cultural_val]
        if cultural_val in _CULTURAL_SPHERE_LABELS
        else "chưa rõ"
    )
    era_val = profile.get("temporal_era")
    era_label = (
        _TEMPORAL_ERA_LABELS[era_val]
        if era_val in _TEMPORAL_ERA_LABELS
        else "chưa rõ"
    )
    rule_val = profile.get("world_rule_mode")
    rule_label = (
        _WORLD_RULE_MODE_LABELS[rule_val]
        if rule_val in _WORLD_RULE_MODE_LABELS
        else "chưa rõ"
    )

    day_str = _format_chapter_day_line(
        chapter.get("story_day_start"),
        chapter.get("story_day_end"),
        marks_by_day,
        profile,
    )

    lines = [
        f"- Văn hóa: {cultural_label}",
        f"- Thời đại: {era_label}",
        f"- Luật thế giới: {rule_label}",
    ]
    story_elements = profile.get("story_elements")
    if story_elements:
        lines.append(
            "- Điều đặc biệt: " + "; ".join(_STORY_ELEMENT_LABELS[e] for e in story_elements)
        )
    lines += [
        f"- Chương {chapter['number']}: {chapter['title']}",
        f"- Ngày truyện: {day_str}",
    ]

    location = chapter_ctx.get("location") or ""
    if location:
        lines.append(f"- Nơi chốn: {location}")

    tone = chapter_ctx.get("tone")
    if tone is not None and tone in _CHAPTER_TONE_LABELS:
        lines.append(f"- Không khí: {_CHAPTER_TONE_LABELS[tone]}")

    story_layer = chapter_ctx.get("story_layer")
    if (
        story_layer is not None
        and story_layer != "main"
        and story_layer in _STORY_LAYER_LABELS
    ):
        lines.append(f"- Tầng truyện: {_STORY_LAYER_LABELS[story_layer]}")

    return lines


def _build_narrative_pov_lines(
    profile: dict[str, Any],
    char_by_id: dict[int, dict[str, Any]],
    *,
    include_char_id: bool = False,
) -> list[str]:
    pov = str(profile.get("narrative_pov") or "third_limited")
    pov_label = _NARRATIVE_POV_LABELS[pov]
    pov_char_id = profile.get("pov_character_id")
    if (
        pov in ("first_person", "third_limited")
        and pov_char_id is not None
        and int(pov_char_id) in char_by_id
    ):
        cid = int(pov_char_id)
        name = char_by_id[cid]["name"]
        label_name = f"C-{cid} {name}" if include_char_id else name
        return [f"{pov_label}: {label_name}"]
    return [pov_label]


def _first_sentence(text: str) -> str:
    """Trích câu đầu tiên của một đoạn chữ (giữ dấu kết câu nếu có)."""
    cleaned = unicodedata.normalize("NFC", text).strip()
    if not cleaned:
        return ""
    first_line = next((line.strip() for line in cleaned.splitlines() if line.strip()), "")
    if not first_line:
        return ""
    match = re.search(r"[.!?…]", first_line)
    if match is None:
        return first_line
    return first_line[: match.end()].strip()


def _format_character_line(
    char: dict[str, Any],
    *,
    include_char_id: bool = False,
) -> str:
    header = f"- C-{char['id']} {char['name']}" if include_char_id else f"- {char['name']}"
    aliases = char.get("aliases") or []
    if aliases:
        header += f" (tên khác: {', '.join(aliases)})"

    details: list[str] = []
    gender = char.get("gender")
    if gender is not None and gender in _CHARACTER_GENDER_LABELS:
        details.append(f"Giới tính: {_CHARACTER_GENDER_LABELS[gender]}")

    age = char.get("age")
    if age is not None:
        details.append(f"Tuổi: {age}")

    raw_core = char.get("core_json")
    if isinstance(raw_core, str):
        try:
            core: dict[str, Any] = json.loads(raw_core)
        except json.JSONDecodeError:
            core = {}
    elif isinstance(raw_core, dict):
        core = raw_core
    else:
        core = {}

    schema = load_character_card_schema()
    tier = str(char.get("tier") or "support")
    if tier == "extra":
        snap_val = core.get("snapshot")
        if isinstance(snap_val, str) and snap_val.strip():
            snap_label = _snapshot_prompt_label(schema)
            details.append(f"{snap_label}: {_to_nfc(snap_val).strip()}")
    else:
        for field in schema["fields"]:
            if field.get("send_mode") != "always" or tier not in field["tiers"]:
                continue
            core_val = core.get(field["key"])
            if isinstance(core_val, str) and core_val.strip():
                details.append(f"{field['label']}: {_to_nfc(core_val).strip()}")

    if details:
        return f"{header}: {'; '.join(details)}"
    return header


def _is_outline_character_eligible(char: dict[str, Any], chapter_number: int) -> bool:
    tier = str(char.get("tier") or "support")
    if tier == "main":
        return True
    if tier == "support":
        last_seen = char.get("last_seen_chapter_number")
        if last_seen is None:
            return True
        return int(last_seen) >= chapter_number - 15
    return False


def _format_outline_extra_character_entry(char: dict[str, Any]) -> str:
    line = f"- C-{char['id']} {char['name']}"
    aliases = char.get("aliases") or []
    if aliases:
        line += f" (tên khác: {', '.join(aliases)})"
    return line


def _format_outline_character_entry(
    char: dict[str, Any],
    schema: dict[str, Any],
    state_attrs: dict[str, str],
    char_state_rows: list[dict[str, Any]],
    char_goals: list[dict[str, Any]],
    *,
    is_full_profile: bool = False,
    char_scene_traces: list[dict[str, Any]] | None = None,
) -> str:
    header = f"- C-{char['id']} {char['name']}"
    aliases = char.get("aliases") or []
    if aliases:
        header += f" (tên khác: {', '.join(aliases)})"

    details: list[str] = []
    gender = char.get("gender")
    if gender is not None and gender in _CHARACTER_GENDER_LABELS:
        details.append(f"Giới tính: {_CHARACTER_GENDER_LABELS[gender]}")

    age = char.get("age")
    if age is not None:
        details.append(f"Tuổi: {age}")

    raw_core = char.get("core_json")
    if isinstance(raw_core, str):
        try:
            core: dict[str, Any] = json.loads(raw_core)
        except json.JSONDecodeError:
            core = {}
    elif isinstance(raw_core, dict):
        core = raw_core
    else:
        core = {}

    fields = schema.get("fields") or []
    always_fields = [f for f in fields if f.get("send_mode") == "always"]
    first_field = always_fields[0] if always_fields else (fields[0] if fields else None)
    tier = str(char.get("tier") or "support")

    block_lines: list[str] = []
    if is_full_profile:
        if tier == "extra":
            snap_val = core.get("snapshot")
            if isinstance(snap_val, str) and snap_val.strip():
                snap_label = _snapshot_prompt_label(schema)
                block_lines.append(f"  {snap_label}: {_to_nfc(snap_val).strip()}")
        else:
            for fld in fields:
                if fld.get("send_mode") not in ("always", "pov_only"):
                    continue
                if tier in fld.get("tiers", ()):
                    val = core.get(fld["key"])
                    if isinstance(val, str) and val.strip():
                        block_lines.append(f"  {fld['label']}: {_to_nfc(val).strip()}")
    elif tier == "main":
        if first_field is not None:
            raw_val = core.get(first_field["key"])
            if isinstance(raw_val, str) and raw_val.strip():
                details.append(f"{first_field['label']}: {_to_nfc(raw_val).strip()}")
    else:
        if first_field is not None:
            raw_val = core.get(first_field["key"])
            if isinstance(raw_val, str) and raw_val.strip():
                sent = _first_sentence(raw_val)
                if sent:
                    details.append(f"{first_field['label']}: {sent}")

    first_line = f"{header}: {'; '.join(details)}" if details else header
    lines = [first_line, *block_lines]

    if tier == "main" or is_full_profile:
        now_text = _to_nfc(str(char.get("now_text") or "")).strip()
        if now_text:
            lines.append(f"  Sau hồi gần nhất: {now_text}")
        for attr_key in state_attrs:
            matching = [
                row for row in char_state_rows if str(row.get("attr_key")) == attr_key
            ]
            matching.sort(
                key=lambda row: (
                    1 if row.get("from_chapter_number") is None else 0,
                    -(
                        int(row["from_chapter_number"])
                        if row.get("from_chapter_number") is not None
                        else 0
                    ),
                    -int(row["id"]),
                )
            )
            attr_label = state_attrs.get(attr_key, attr_key)
            for row in matching:
                val = _to_nfc(str(row.get("value") or "")).strip()
                if val:
                    lines.append(f"  {attr_label}: {val}")

    for goal in sorted(char_goals, key=lambda g: int(g["id"])):
        content = _to_nfc(str(goal.get("content") or "")).strip()
        if content:
            lines.append(f"  Mục tiêu đang theo (G-{int(goal['id'])}): {content}")

    if (tier == "main" or is_full_profile) and char_scene_traces:
        lines.append("  Dấu vết hành xử gần đây:")
        for tr in char_scene_traces:
            tr_text = _to_nfc(str(tr.get("content") or "")).strip()
            if tr_text:
                lines.append(
                    f"    - Ch.{int(tr['chapter_number'])} "
                    f"(cách đây {int(tr['chapters_ago'])} chương): {tr_text}"
                )

    return "\n".join(lines)


def _format_address_direction(
    row: dict[str, Any],
    char_by_id: dict[int, dict[str, Any]],
) -> tuple[str, str, str | None]:
    sp_name = char_by_id[int(row["speaker_character_id"])]["name"]
    li_name = char_by_id[int(row["listener_character_id"])]["name"]
    self_term = row["self_term"]
    listener_term = row["listener_term"]

    base_half = f"{sp_name} xưng {self_term}, gọi {listener_term}"

    self_vars = row.get("self_term_variants") or []
    li_vars = row.get("listener_term_variants") or []
    self_var_part = f" (khác: {', '.join(self_vars)})" if self_vars else ""
    li_var_part = f" (khác: {', '.join(li_vars)})" if li_vars else ""
    full_half = (
        f"{sp_name} xưng {self_term}{self_var_part}, "
        f"gọi {listener_term}{li_var_part}"
    )

    usage_note = row.get("usage_note") or ""
    note_line = (
        f"  Ghi chú ({sp_name} → {li_name}): {usage_note}"
        if usage_note
        else None
    )
    return base_half, full_half, note_line


def _build_address_term_entries(
    connection: sqlite3.Connection,
    book_id: int,
    story_day: int | None,
    pairs: list[tuple[int, int]],
    char_by_id: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    pair_char_ids = sorted({cid for pair in pairs for cid in pair})
    if not pair_char_ids:
        return []

    raw_rows = address_terms_at(
        connection,
        book_id,
        story_day=story_day,
        character_ids=pair_char_ids,
    )
    pairs_set = set(pairs)
    row_map: dict[tuple[int, int], dict[str, Any]] = {}
    for row in raw_rows:
        sp_id = int(row["speaker_character_id"])
        li_id = int(row["listener_character_id"])
        canon = (min(sp_id, li_id), max(sp_id, li_id))
        if canon in pairs_set:
            row_map[(sp_id, li_id)] = row

    entries: list[dict[str, Any]] = []
    for low_id, high_id in pairs:
        row_low = row_map.get((low_id, high_id))
        row_high = row_map.get((high_id, low_id))
        if row_low is None and row_high is None:
            continue

        if row_low is not None and row_high is not None:
            low_name = char_by_id[low_id]["name"]
            high_name = char_by_id[high_id]["name"]
            base_l, full_l, note_l = _format_address_direction(row_low, char_by_id)
            base_h, full_h, note_h = _format_address_direction(row_high, char_by_id)
            base_line = f"- {low_name} ↔ {high_name}: {base_l} | {base_h}"
            full_line = f"- {low_name} ↔ {high_name}: {full_l} | {full_h}"
            notes = [n for n in (note_l, note_h) if n is not None]
            full_text = "\n".join([full_line, *notes])
        else:
            single_row = row_low if row_low is not None else row_high
            assert single_row is not None
            sp_name = char_by_id[int(single_row["speaker_character_id"])]["name"]
            li_name = char_by_id[int(single_row["listener_character_id"])]["name"]
            base_s, full_s, note_s = _format_address_direction(single_row, char_by_id)
            base_line = f"- {sp_name} → {li_name}: {base_s}"
            full_line = f"- {sp_name} → {li_name}: {full_s}"
            notes = [note_s] if note_s is not None else []
            full_text = "\n".join([full_line, *notes])

        entries.append(
            {
                "base": base_line,
                "pair_line": full_line,
                "full": full_text,
                "extra_chars": len(full_text) - len(base_line),
                "use_full": False,
            }
        )
    return entries


def _build_story_event_lines(
    connection: sqlite3.Connection,
    book_id: int,
    current_chapter_id: int,
    story_day: int | None,
    active_chapter_by_id: dict[int, dict[str, Any]],
    prev_chapter_by_id: dict[int, dict[str, Any]],
    marks_by_day: dict[int, str],
    char_by_id: dict[int, dict[str, Any]],
    profile: dict[str, Any] | None = None,
) -> list[str]:
    all_events = list_story_events(connection, book_id)
    filtered_events: list[dict[str, Any]] = []
    for ev in all_events:
        if ev.get("offstage"):
            continue
        ev_chap_id = ev.get("chapter_id")
        if ev_chap_id is not None:
            ev_chap_id_int = int(ev_chap_id)
            if ev_chap_id_int == current_chapter_id:
                continue
            if ev_chap_id_int not in active_chapter_by_id:
                continue
        filtered_events.append(ev)

    if story_day is not None:
        group_1 = [
            ev
            for ev in filtered_events
            if ev.get("story_day") is not None and int(ev["story_day"]) <= story_day
        ]
        group_1.sort(
            key=lambda ev: (
                -int(ev["story_day"]),
                -_TIME_OF_DAY_RANK.get(ev.get("time_of_day"), 0),
                -int(ev["id"]),
            )
        )
        group_2 = [
            ev
            for ev in filtered_events
            if ev.get("day_certainty") == "unknown"
            and ev.get("chapter_id") is not None
            and int(ev["chapter_id"]) in prev_chapter_by_id
        ]
        group_2.sort(
            key=lambda ev: (
                -int(prev_chapter_by_id[int(ev["chapter_id"])]["number"]),
                -int(ev["id"]),
            )
        )
        chosen_events = (group_1 + group_2)[:_MAX_STORY_EVENTS]
    else:
        chosen_events = [
            ev
            for ev in filtered_events
            if ev.get("chapter_id") is not None
            and int(ev["chapter_id"]) in prev_chapter_by_id
        ]
        chosen_events.sort(
            key=lambda ev: (
                -int(prev_chapter_by_id[int(ev["chapter_id"])]["number"]),
                ev.get("story_day") is None,
                -(int(ev["story_day"]) if ev.get("story_day") is not None else 0),
                -_TIME_OF_DAY_RANK.get(ev.get("time_of_day"), 0),
                -int(ev["id"]),
            )
        )
        chosen_events = chosen_events[:_MAX_STORY_EVENTS]

    is_solar = isinstance(profile, dict) and profile.get("calendar_kind") == "solar"
    lines: list[str] = []
    for ev in chosen_events:
        ev_day = ev.get("story_day")
        certainty = ev.get("day_certainty")
        tod = ev.get("time_of_day")
        tod_part = f", {_TIME_OF_DAY_LABELS[tod]}" if tod in _TIME_OF_DAY_LABELS else ""
        if ev_day is not None:
            ev_day_int = int(ev_day)
            if is_solar:
                mark_part = (
                    f", {marks_by_day[ev_day_int]}"
                    if ev_day_int in marks_by_day
                    else ""
                )
                if certainty == "exact" and story_day is not None:
                    label = calendar_day_label(ev_day_int, story_day, profile, tod)
                    day_text = f"{label}, ngày truyện {ev_day_int}{mark_part}"
                    if (
                        story_day_to_date(ev_day_int, profile) is not None
                        and story_day_to_date(story_day, profile) is not None
                    ):
                        tod_part = ""
                elif certainty == "exact":
                    day_text = f"{format_story_day(ev_day_int, profile)}{mark_part}"
                else:
                    day_text = f"khoảng {format_story_day(ev_day_int, profile)}{mark_part}"
            else:
                n_str = (
                    f"ngày {ev_day_int}, {marks_by_day[ev_day_int]}"
                    if ev_day_int in marks_by_day
                    else f"ngày {ev_day_int}"
                )
                if certainty == "exact" and story_day is not None:
                    day_text = f"{relative_day_label(ev_day_int, story_day)} ({n_str})"
                elif certainty == "exact":
                    day_text = n_str
                else:
                    day_text = f"khoảng {n_str}"
        else:
            ev_chap_id = ev.get("chapter_id")
            if ev_chap_id is not None and int(ev_chap_id) in active_chapter_by_id:
                chap_num = active_chapter_by_id[int(ev_chap_id)]["number"]
                day_text = f"không rõ ngày (chương {chap_num})"
            else:
                day_text = "không rõ ngày"

        cids = ev.get("character_ids") or []
        char_names = [
            char_by_id[int(cid)]["name"]
            for cid in cids
            if int(cid) in char_by_id
        ]
        hwids = ev.get("hidden_witness_ids") or []
        hw_names = [
            char_by_id[int(cid)]["name"]
            for cid in hwids
            if int(cid) in char_by_id
        ]
        if char_names and hw_names:
            char_part = (
                f" [{', '.join(char_names)}; biết lén (người có mặt không biết): "
                f"{', '.join(hw_names)}]"
            )
        elif char_names:
            char_part = f" [{', '.join(char_names)}]"
        elif hw_names:
            char_part = f" [biết lén (người có mặt không biết): {', '.join(hw_names)}]"
        else:
            char_part = ""

        lines.append(f"- {day_text}{tod_part}: {ev['content']}{char_part}")

    return lines


def _format_block(title: str, lines: list[str]) -> str:
    if not lines:
        return ""
    return f"{title}\n" + "\n".join(lines)


def _build_outline_plot_position_block(
    connection: sqlite3.Connection,
    book_id: int,
    chapter: dict[str, Any],
) -> str:
    from app.world.plot_unit import get_chapter_plot_unit_id, list_plot_units

    act_id = get_chapter_plot_unit_id(connection, int(chapter["id"]))
    if act_id is None:
        return ""

    units = list_plot_units(connection, book_id)
    act = next(
        (u for u in units if int(u["id"]) == act_id and u["level"] == "act"),
        None,
    )
    if act is None:
        return ""

    arcs = [u for u in units if u["level"] == "arc"]
    parent_id = act.get("parent_id")
    arc = (
        next((u for u in arcs if int(u["id"]) == int(parent_id)), None)
        if parent_id is not None
        else None
    )

    lines: list[str] = []
    if arc is not None:
        arc_num = next(
            idx
            for idx, u in enumerate(arcs, start=1)
            if int(u["id"]) == int(arc["id"])
        )
        arc_title = _to_nfc(str(arc.get("title") or "")).strip()
        arc_name = arc_title if arc_title else "(chưa đặt tên)"
        arc_line = f"- Arc {arc_num}: {arc_name}"
        arc_purpose = _to_nfc(str(arc.get("purpose") or "")).strip()
        if arc_purpose:
            arc_line += f" — mục đích: {arc_purpose}"
        lines.append(arc_line)

    siblings = [
        u
        for u in units
        if u["level"] == "act" and u.get("parent_id") == parent_id
    ]
    act_num = next(
        idx
        for idx, u in enumerate(siblings, start=1)
        if int(u["id"]) == int(act["id"])
    )
    act_title = _to_nfc(str(act.get("title") or "")).strip()
    act_name = act_title if act_title else "(chưa đặt tên)"
    act_line = f"- Hồi {act_num}: {act_name}"
    act_purpose = _to_nfc(str(act.get("purpose") or "")).strip()
    if act_purpose:
        act_line += f" — mục đích: {act_purpose}"
    lines.append(act_line)

    cur_pos = connection.execute(
        "SELECT COUNT(*) FROM chapter "
        "WHERE plot_unit_id = ? AND deleted = 0 AND number <= ?",
        (act_id, int(chapter["number"])),
    ).fetchone()
    chap_pos = int(cur_pos[0]) if cur_pos else 0
    planned = act.get("planned_chapters")
    if planned is not None:
        lines.append(
            f"- Chương này là chương {chap_pos} trên khoảng {int(planned)} của hồi."
        )
    else:
        lines.append(
            f"- Chương này là chương {chap_pos} của hồi (chưa đặt số chương dự kiến)."
        )

    stage_raw = _to_nfc(str(act.get("stage_notes") or ""))
    stages = [line.strip() for line in stage_raw.splitlines() if line.strip()]
    if stages:
        lines.append(f"- Các chặng của hồi: {'; '.join(stages)}")

    turn_text = _to_nfc(str(act.get("turn") or "")).strip()
    if turn_text:
        lines.append(f"- Điểm ngoặt của hồi: {turn_text}")

    end_state_text = _to_nfc(str(act.get("end_state") or "")).strip()
    if end_state_text:
        lines.append(f"- Điều đổi sau hồi: {end_state_text}")

    return _format_block("## Vị trí trong truyện", lines)


_FORESHADOW_KIND_LABELS: dict[str, str] = {
    "setup": "cài cắm",
    "question": "câu hỏi",
    "consequence": "hậu quả",
}
_FORESHADOW_WEIGHT_LABELS: dict[str, str] = {
    "major": "chính",
    "minor": "phụ",
}
_PLANT_MODES_HELP_LINE = (
    "Cách gieo (ghi vào mode khi hint, mention): "
    "parallel_scene — một cảnh ngắn ở điểm nhìn khác, chỉ ngôi thứ ba; "
    "passing_detail — chi tiết lướt qua giữa một việc khác; "
    "odd_behavior — người giấu cư xử lệch đi; "
    "third_party — lời người thứ ba, tin đồn nửa vời; "
    "unexplained_effect — hậu quả chưa rõ nguyên nhân; "
    "misread — người điểm nhìn hiểu chi tiết thành chuyện khác."
)
_PAYOFF_MODES_HELP_LINE = (
    "Cách giải (ghi vào mode khi partial, payoff): "
    "recontext — nhìn lại trong vài câu; "
    "confession — có người thú nhận hoặc kể; "
    "evidence — tìm thấy vật chứng; "
    "overheard — nghe lỏm; "
    "flashback — một cảnh hồi tưởng; "
    "caught — bắt gặp tại chỗ."
)


def _build_outline_arc_blocks(
    connection: sqlite3.Connection,
    book_id: int,
    act_id: int | None,
) -> tuple[str, str, str]:
    """Dựng khối tóm tắt arc trước, dòng arc đang viết và dòng hồi vừa đóng."""
    from app.world.plot_unit import list_plot_units

    units = list_plot_units(connection, book_id)
    arcs = [u for u in units if u.get("level") == "arc"]
    cur_act = (
        next(
            (
                u
                for u in units
                if int(u["id"]) == act_id and u.get("level") == "act"
            ),
            None,
        )
        if act_id is not None
        else None
    )
    parent_id = cur_act.get("parent_id") if cur_act is not None else None
    cur_arc = (
        next((u for u in arcs if int(u["id"]) == int(parent_id)), None)
        if parent_id is not None
        else None
    )

    # 1. Tóm tắt arc trước
    if cur_arc is not None:
        cur_arc_idx = next(
            idx for idx, u in enumerate(arcs) if int(u["id"]) == int(cur_arc["id"])
        )
        candidate_arcs = arcs[:cur_arc_idx]
    else:
        candidate_arcs = arcs

    prev_arc_block = ""
    closed_prev_arcs = [
        (idx, u)
        for idx, u in enumerate(candidate_arcs, start=1)
        if u.get("status") == "closed"
        and _to_nfc(str(u.get("summary") or "")).strip()
    ]
    if closed_prev_arcs:
        arc_num, prev_arc = closed_prev_arcs[-1]
        arc_title = _to_nfc(str(prev_arc.get("title") or "")).strip()
        arc_name = arc_title if arc_title else "(chưa đặt tên)"
        arc_sum = _to_nfc(str(prev_arc.get("summary") or "")).strip()
        prev_arc_block = _format_block(
            "## Tóm tắt arc trước",
            [f"- Arc {arc_num}: {arc_name}: {arc_sum}"],
        )

    book_row = get_book(connection, book_id)
    book_so_far = (
        _to_nfc(str(book_row.get("summary_so_far") or "")).strip()
        if book_row is not None
        else ""
    )
    book_so_far_block = (
        _format_block("## Tóm tắt toàn truyện tới nay", [book_so_far])
        if book_so_far
        else ""
    )
    combined_prev_block = "\n\n".join(
        part for part in (book_so_far_block, prev_arc_block) if part
    )

    # 2. Arc đang viết và hồi vừa đóng
    arc_so_far_line = ""
    if cur_arc is not None:
        summary_so_far = _to_nfc(str(cur_arc.get("summary_so_far") or "")).strip()
        if summary_so_far:
            arc_so_far_line = f"- Arc đang viết tới nay: {summary_so_far}"

    closed_act_line = ""
    closed_acts = [
        u
        for u in units
        if u.get("level") == "act"
        and u.get("status") == "closed"
        and _to_nfc(str(u.get("summary") or "")).strip()
    ]
    if closed_acts:
        last_act = closed_acts[-1]
        act_title = _to_nfc(str(last_act.get("title") or "")).strip()
        act_name = act_title if act_title else "(chưa đặt tên)"
        act_sum = _to_nfc(str(last_act.get("summary") or "")).strip()
        closed_act_line = f"- Hồi vừa đóng gần nhất ({act_name}): {act_sum}"

    return combined_prev_block, arc_so_far_line, closed_act_line


def _build_outline_foreshadows_block(
    connection: sqlite3.Connection,
    book_id: int,
    current_num: int,
    act_id: int | None,
    char_by_id: dict[int, dict[str, Any]],
    marks_by_day: dict[int, str],
    profile: dict[str, Any],
) -> str:
    """Dựng khối Nợ truyện theo bốn ô cho gói outline."""
    from app.world.foreshadow import get_foreshadow_health, list_foreshadows

    health = get_foreshadow_health(
        connection, book_id, chapter_number=max(1, current_num)
    )
    items = list(health.get("items") or [])
    if not items:
        return ""

    fs_by_id = {int(f["id"]): f for f in list_foreshadows(connection, book_id)}

    ev_cur = connection.execute(
        "SELECT fe.id, fe.foreshadow_id, fe.chapter_id, fe.action, fe.quote, "
        "fe.plant_mode, fe.payoff_mode, c.number AS chapter_number, c.plot_unit_id "
        "FROM foreshadow_event fe "
        "JOIN foreshadow f ON f.id = fe.foreshadow_id "
        "JOIN chapter c ON c.id = fe.chapter_id "
        "WHERE f.book_id = ? AND f.deleted = 0 AND c.deleted = 0 AND c.number < ? "
        "ORDER BY c.number ASC, fe.id ASC",
        (book_id, current_num),
    )
    ev_cols = [col[0] for col in ev_cur.description]
    all_eff_events: list[dict[str, Any]] = []
    events_by_fs: dict[int, list[dict[str, Any]]] = {}
    for row in ev_cur.fetchall():
        ev = dict(row) if isinstance(row, sqlite3.Row) else dict(zip(ev_cols, row))
        all_eff_events.append(ev)
        events_by_fs.setdefault(int(ev["foreshadow_id"]), []).append(ev)

    off_cur = connection.execute(
        "SELECT el.target_id AS foreshadow_id, se.id, se.content, se.story_day "
        "FROM event_link el "
        "JOIN story_event se ON se.id = el.story_event_id "
        "WHERE se.book_id = ? AND se.deleted = 0 AND se.offstage = 1 "
        "AND el.target_table = 'foreshadow' "
        "ORDER BY se.id ASC, el.id ASC",
        (book_id,),
    )
    off_cols = [col[0] for col in off_cur.description]
    offstage_by_fs: dict[int, list[dict[str, Any]]] = {}
    for row in off_cur.fetchall():
        off_ev = dict(row) if isinstance(row, sqlite3.Row) else dict(zip(off_cols, row))
        offstage_by_fs.setdefault(int(off_ev["foreshadow_id"]), []).append(off_ev)

    def _sort_key(it: dict[str, Any]) -> tuple[int, int]:
        cell = it.get("cell")
        if cell == "due" or it.get("stale"):
            group = 0
        elif cell == "eligible":
            group = 1
        else:
            group = 2
        return (group, int(it["foreshadow_id"]))

    lines: list[str] = []
    for it in sorted(items, key=_sort_key):
        fs_id = int(it["foreshadow_id"])
        fs = fs_by_id.get(fs_id)
        if fs is None:
            continue
        cell = str(it.get("cell") or "locked")
        stale = bool(it.get("stale"))
        label = _to_nfc(str(it.get("label") or "")).strip()
        kind_label = _FORESHADOW_KIND_LABELS.get(str(fs.get("kind") or "setup"), "cài cắm")
        weight_label = _FORESHADOW_WEIGHT_LABELS.get(str(fs.get("weight") or "minor"), "phụ")

        if cell == "locked":
            main_line = f"- D-{fs_id} {label} ({kind_label}, {weight_label}): chưa được giải."
            if stale:
                main_line += " — nên nhắc."
            lines.append(main_line)
        else:
            content = _to_nfc(str(fs.get("content") or "")).strip()
            main_line = f"- D-{fs_id} {label} ({kind_label}, {weight_label}): {content}"
            if cell == "due":
                main_line += " — nên giải hoặc đẩy tới."
            if stale:
                main_line += " — nên nhắc."
            lines.append(main_line)
            payoff_plan = _to_nfc(str(fs.get("payoff_plan") or "")).strip()
            if payoff_plan:
                lines.append(f"  Lời giải dự kiến: {payoff_plan}")

        eff_events = events_by_fs.get(fs_id, [])
        counted_plants = [
            ev
            for ev in eff_events
            if ev.get("action") in ("plant", "hint")
            and str(ev.get("quote") or "") != ""
        ]
        if counted_plants:
            last_ev = counted_plants[-1]
            last_chap = int(last_ev["chapter_number"])
            p_mode = _to_nfc(str(last_ev.get("plant_mode") or "")).strip()
            plant_line = (
                f"  Đã gieo {int(it['plants'])}/{int(it['min_plants'])} lần, "
                f"lần gần nhất chương {last_chap}"
            )
            if p_mode:
                plant_line += f", bằng cách {p_mode}"
            lines.append(plant_line + ".")
        else:
            lines.append("  Chưa gieo lần nào.")

        recent_modes: list[str] = []
        for ev in reversed(eff_events):
            for mode_col in ("payoff_mode", "plant_mode"):
                raw_m = ev.get(mode_col)
                if isinstance(raw_m, str):
                    norm_m = _to_nfc(raw_m).strip()
                    if norm_m and norm_m not in recent_modes:
                        recent_modes.append(norm_m)
                        if len(recent_modes) >= 2:
                            break
            if len(recent_modes) >= 2:
                break
        if recent_modes:
            lines.append(f"  Cách đã dùng gần đây: {', '.join(recent_modes)}.")

        raw_holder_cid = fs.get("holder_character_id")
        if raw_holder_cid is not None:
            holder_cid = int(raw_holder_cid)
            if holder_cid in char_by_id:
                lines.append(
                    f"  Người mang: C-{holder_cid} {char_by_id[holder_cid]['name']}."
                )

        for off_ev in offstage_by_fs.get(fs_id, []):
            off_content = _to_nfc(str(off_ev.get("content") or "")).strip()
            raw_day_lbl = _format_chapter_day_line(
                off_ev.get("story_day"), None, marks_by_day, profile
            )
            day_lbl = (
                raw_day_lbl[len("ngày ") :]
                if raw_day_lbl.startswith("ngày ")
                else raw_day_lbl
            )
            lines.append(f"  Việc ngoài trang: {off_content} (ngày {day_lbl}).")

    act_plant_modes: list[str] = []
    act_payoff_modes: list[str] = []
    if act_id is not None:
        for ev in reversed(all_eff_events):
            if ev.get("plot_unit_id") != act_id:
                continue
            raw_pm = ev.get("plant_mode")
            if isinstance(raw_pm, str):
                pm = _to_nfc(raw_pm).strip()
                if pm and pm not in act_plant_modes and len(act_plant_modes) < 2:
                    act_plant_modes.append(pm)
            raw_pom = ev.get("payoff_mode")
            if isinstance(raw_pom, str):
                pom = _to_nfc(raw_pom).strip()
                if pom and pom not in act_payoff_modes and len(act_payoff_modes) < 2:
                    act_payoff_modes.append(pom)
            if len(act_plant_modes) >= 2 and len(act_payoff_modes) >= 2:
                break

    act_plant_str = ", ".join(act_plant_modes) if act_plant_modes else "(chưa có)"
    act_payoff_str = ", ".join(act_payoff_modes) if act_payoff_modes else "(chưa có)"
    lines.append(
        f"Hai cách gieo gần nhất của hồi này: {act_plant_str}. "
        f"Hai cách giải gần nhất của hồi này: {act_payoff_str}."
    )
    lines.append(_PLANT_MODES_HELP_LINE)
    lines.append(_PAYOFF_MODES_HELP_LINE)

    return _format_block("## Nợ truyện", lines)


def _build_outline_story_facts_block(
    connection: sqlite3.Connection,
    book_id: int,
    char_by_id: dict[int, dict[str, Any]],
) -> str:
    """Dựng khối Sự thật theo dõi kèm bảng ai biết gì cho gói outline."""
    from app.world.story_fact import list_story_facts

    facts = list_story_facts(connection, book_id, include_deleted=False)
    if not facts:
        return ""

    lines: list[str] = []
    for sf in facts:
        sf_id = int(sf["id"])
        label = _to_nfc(str(sf.get("label") or "")).strip()
        content = _to_nfc(str(sf.get("content") or "")).strip()
        main_line = f"- F-{sf_id} {label}: {content}"
        if sf.get("author_only"):
            main_line += " (chỉ tác giả biết)"
        if sf.get("common_knowledge"):
            main_line += " (ai cũng biết)"
        if sf.get("parallel_reader_reveal"):
            main_line += " (cho người đọc biết trước)"
        lines.append(main_line)

        k_parts: list[str] = []
        for k_row in sf.get("knowledge") or []:
            cid = int(k_row["character_id"])
            if cid not in char_by_id:
                continue
            cname = char_by_id[cid]["name"]
            k_status = k_row.get("status")
            if k_status == "knows":
                k_parts.append(f"C-{cid} {cname} (biết)")
            elif k_status == "suspects":
                k_parts.append(f"C-{cid} {cname} (đang ngờ)")
            elif k_status == "believes_false":
                bt = _to_nfc(str(k_row.get("belief_text") or "")).strip()
                if bt:
                    k_parts.append(f"C-{cid} {cname} (tin sai: {bt})")
                else:
                    k_parts.append(f"C-{cid} {cname} (tin sai)")

        if k_parts:
            lines.append(f"  Ai biết: {'; '.join(k_parts)}")
        else:
            lines.append("  Ai biết: chưa ai.")

    return _format_block("## Sự thật theo dõi", lines)


def _build_outline_parallel_scene_block(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int,
    profile: dict[str, Any],
    char_by_id: dict[int, dict[str, Any]],
) -> str:
    """Dựng khối Cảnh song song (không cắt) cho gói outline bản 6."""
    raw_main = profile.get("pov_character_id")
    main_id: int | None = None
    main_name = ""
    if raw_main is not None:
        cand_id = int(raw_main)
        if cand_id in char_by_id:
            main_id = cand_id
            main_name = _to_nfc(str(char_by_id[cand_id].get("name") or "")).strip()
        else:
            row = connection.execute(
                "SELECT name FROM character WHERE id = ?",
                (cand_id,),
            ).fetchone()
            if row is not None:
                main_id = cand_id
                main_name = _to_nfc(str(row[0] or "")).strip()

    if main_id is None:
        lines = [
            "- Người điểm nhìn chính: (chưa chọn) — không mở cảnh song song."
        ]
        return _format_block("## Cảnh song song", lines)

    lines = [f"- Người điểm nhìn chính: C-{main_id} {main_name}"]
    last_num = last_parallel_chapter_number(connection, book_id, chapter_number)
    if last_num is None:
        lines.append("- Chưa có chương nào có cảnh song song.")
    else:
        diff = chapter_number - int(last_num)
        lines.append(
            f"- Chương gần nhất có cảnh song song: chương {last_num} (cách đây {diff} chương)."
        )

    return _format_block("## Cảnh song song", lines)


def _build_outline_context_pack(
    connection: sqlite3.Connection,
    chapter: dict[str, Any],
    effective_budget: int,
    active_chars: list[dict[str, Any]],
    char_by_id: dict[int, dict[str, Any]],
    profile: dict[str, Any],
    chapter_ctx: dict[str, Any],
    marks_by_day: dict[int, str],
    direction: Any,
) -> dict[str, Any]:
    book_id = int(chapter["book_id"])

    # 1. plot_density
    from app.preset import get_effective_preset

    effective_preset = get_effective_preset(connection, book_id)
    plot_density = str(effective_preset.get("plot_density") or "balanced")
    density_line = _PLOT_DENSITY_OUTLINE_LINES.get(
        plot_density, _PLOT_DENSITY_OUTLINE_LINES["balanced"]
    )
    plot_density_block = _format_block("## Mật độ cốt truyện", [density_line])

    # 2. setting_clauses
    clauses_text = build_setting_clauses(profile)
    clauses_block = _format_block(
        "## Câu dặn bối cảnh", [clauses_text] if clauses_text else []
    )

    # 3. fixed_facts
    fixed_fact_lines = [
        f"- {f['content']}" for f in list_fixed_facts(connection, book_id)
    ]
    fixed_facts_block = _format_block(
        "## Sự thật cố định (không được làm trái)", fixed_fact_lines
    )
    fixed_fact_chars = len(fixed_facts_block)

    # 4. narrative_pov
    pov_lines = _build_narrative_pov_lines(
        profile, char_by_id, include_char_id=True
    )
    pov_block = _format_block("## Ngôi kể", pov_lines)

    # 5. lore_entries (cắt thứ ba, bỏ từ cuối)
    lore_lines: list[str] = []
    for lore in list_lore_entries(connection, book_id):
        if lore.get("always_include"):
            if lore.get("content"):
                lore_lines.append(f"- {lore['title']}: {lore['content']}")
            else:
                lore_lines.append(f"- {lore['title']}")

    # 5a. lore_index: mục theo cảnh, mỗi mục một dòng (cắt ngay trước lore_entries, bỏ từ cuối)
    index_lines = _build_lore_index_lines(_list_scene_lore_entries(connection, book_id))

    # 5b. plot_position & các khối arc/hồi (không cắt trừ khi vào thứ tự cắt)
    from app.world.plot_unit import get_chapter_plot_unit_id

    current_num = int(chapter["number"])
    act_id = get_chapter_plot_unit_id(connection, int(chapter["id"]))
    prev_arc_block, arc_so_far_line, closed_act_line = _build_outline_arc_blocks(
        connection, book_id, act_id
    )
    plot_position_block = _build_outline_plot_position_block(
        connection, book_id, chapter
    )

    # 6. chapter_summaries (cắt thứ năm, bỏ chương cũ nhất trước)
    active_chapters = list_chapters(connection, book_id)
    prev_chapters_desc = sorted(
        (ch for ch in active_chapters if int(ch["number"]) < current_num),
        key=lambda ch: (-int(ch["number"]), -int(ch["id"])),
    )
    summary_lines: list[str] = []
    summarized_chap_ids: set[int] = set()
    for ch in prev_chapters_desc:
        raw_sum = ch.get("summary")
        if isinstance(raw_sum, str):
            trimmed_sum = _to_nfc(raw_sum).strip()
            if trimmed_sum:
                summarized_chap_ids.add(int(ch["id"]))
                summary_lines.append(
                    f"- Chương {ch['number']} ({ch['title']}): {trimmed_sum}"
                )
                if len(summary_lines) >= _MAX_CHAPTER_SUMMARIES:
                    break

    # 6b. chapter_one_lines (cắt thứ tư, bỏ cũ nhất trước — chỉ các chương cùng hồi nếu có hồi)
    act_chap_ids: set[int] | None = None
    if act_id is not None:
        act_chap_ids = {
            int(r[0])
            for r in connection.execute(
                "SELECT id FROM chapter WHERE book_id = ? AND plot_unit_id = ? AND deleted = 0",
                (book_id, act_id),
            ).fetchall()
        }
    prev_chapters_asc = sorted(
        prev_chapters_desc,
        key=lambda ch: (int(ch["number"]), int(ch["id"])),
    )
    one_line_entries: list[str] = []
    for ch in prev_chapters_asc:
        ch_id = int(ch["id"])
        if ch_id in summarized_chap_ids:
            continue
        if act_chap_ids is not None and ch_id not in act_chap_ids:
            continue
        raw_one = ch.get("one_line")
        if isinstance(raw_one, str):
            trimmed_one = _to_nfc(raw_one).strip()
            if trimmed_one:
                one_line_entries.append(f"- Chương {ch['number']}: {trimmed_one}")

    # 7. plot_threads
    _level_labels = {"main": "chính", "sub": "phụ"}
    _stakes_labels = {"low": "thấp", "medium": "vừa", "high": "cao"}
    thread_lines: list[str] = []
    for pt in list_plot_threads(connection, book_id):
        status = pt.get("status")
        if status not in ("planned", "active"):
            continue
        status_label = "dự định" if status == "planned" else "đang chạy"
        level_label = _level_labels.get(str(pt.get("level") or "sub"), "phụ")
        stakes_label = _stakes_labels.get(str(pt.get("stakes") or "medium"), "vừa")
        line = (
            f"- T-{pt['id']} {pt['title']} "
            f"({status_label}, tuyến {level_label}, độ nặng {stakes_label})"
        )
        if pt.get("content"):
            line += f": {pt['content']}"
        if pt.get("question"):
            line += f" — câu hỏi: {pt['question']}"
        thread_lines.append(line)
    if thread_lines:
        health = get_plot_thread_health(
            connection, book_id, chapter_number=current_num
        )
        for dormant_pt in health.get("dormant", []):
            if dormant_pt.get("level") == "main":
                thread_lines.append(
                    f"- Tuyến T-{dormant_pt['plot_thread_id']} {dormant_pt['title']} "
                    f"đã {dormant_pt['rest_chapters']} chương chưa được đẩy: "
                    "cần được đẩy ở chương này (ít nhất một nhịp cốt truyện cho nó)."
                )
            else:
                thread_lines.append(
                    f"- Tuyến T-{dormant_pt['plot_thread_id']} {dormant_pt['title']} "
                    f"đã {dormant_pt['rest_chapters']} chương chưa tiến."
                )
    threads_block = _format_block("## Tuyến truyện đang mở", thread_lines)

    # 7b. foreshadows (không cắt)
    foreshadows_block = _build_outline_foreshadows_block(
        connection,
        book_id,
        current_num,
        act_id,
        char_by_id,
        marks_by_day,
        profile,
    )

    # 8. characters (cắt thứ hai, bỏ từ cuối; không bao giờ bỏ nhân vật tier = main)
    from app.context_pack.candidates import _goal_open_at_chapter, _ledger_row_effective
    from app.world.plot_unit import _parse_cast_json

    act_cast: dict[str, list[int]] | None = None
    if act_id is not None:
        cast_row = connection.execute(
            "SELECT cast_json FROM plot_unit WHERE id = ?",
            (act_id,),
        ).fetchone()
        if cast_row is not None:
            act_cast = _parse_cast_json(cast_row[0])

    raw_pov_cid = profile.get("pov_character_id")
    pov_cid = int(raw_pov_cid) if raw_pov_cid is not None else None
    pov_set = {pov_cid} if pov_cid is not None else set()

    if act_cast is not None:
        focus_cids = {int(x) for x in (act_cast.get("focus") or [])}
        raw_may_cids = {int(x) for x in (act_cast.get("may_appear") or [])}
        raw_absent_cids = {int(x) for x in (act_cast.get("absent") or [])}
        effective_may_cids = raw_may_cids - pov_set
        effective_absent_cids = raw_absent_cids - pov_set
    else:
        focus_cids = set()
        effective_may_cids = set()
        effective_absent_cids = set()

    full_profile_cids = focus_cids | pov_set

    schema = load_character_card_schema()
    state_attrs = {
        str(k): _to_nfc(str(v))
        for k, v in ((schema.get("state") or {}).get("attrs") or {}).items()
    }

    if act_cast is not None:
        eligible_chars = []
        for c in active_chars:
            cid = int(c["id"])
            if pov_cid is not None and cid == pov_cid:
                eligible_chars.append(c)
            elif cid in effective_absent_cids or cid in effective_may_cids:
                continue
            elif cid in focus_cids or _is_outline_character_eligible(c, current_num):
                eligible_chars.append(c)
    else:
        eligible_chars = [
            c
            for c in active_chars
            if (pov_cid is not None and int(c["id"]) == pov_cid)
            or _is_outline_character_eligible(c, current_num)
        ]
    eligible_by_id = {int(c["id"]): c for c in eligible_chars}

    effective_states_by_cid: dict[int, list[dict[str, Any]]] = {}
    for row in list_state_rows(connection, book_id, open_only=False):
        cid = int(row["subject_character_id"])
        if cid not in eligible_by_id:
            continue
        if row.get("attr_key") not in state_attrs:
            continue
        if _ledger_row_effective(row, current_num, None):
            effective_states_by_cid.setdefault(cid, []).append(row)

    open_goals_by_cid: dict[int, list[dict[str, Any]]] = {}
    for cid in eligible_by_id:
        open_goals = [
            g
            for g in list_character_goals(connection, cid, include_closed=True)
            if _goal_open_at_chapter(g, current_num)
        ]
        if open_goals:
            open_goals_by_cid[cid] = open_goals

    trace_eligible_cids = [
        int(c["id"])
        for c in eligible_chars
        if str(c.get("tier") or "") == "main" or int(c["id"]) in full_profile_cids
    ]
    recent_traces_by_cid = (
        list_recent_character_scene_traces(
            connection,
            book_id,
            trace_eligible_cids,
            before_chapter_number=current_num,
        )
        if trace_eligible_cids
        else {}
    )

    seen_cids: set[int] = set()
    ordered_char_entries: list[tuple[int, str, bool]] = []

    def _append_outline_char(char_obj: dict[str, Any]) -> None:
        cid = int(char_obj["id"])
        seen_cids.add(cid)
        in_full_profile = cid in full_profile_cids
        ordered_char_entries.append(
            (
                cid,
                _format_outline_character_entry(
                    char_obj,
                    schema,
                    state_attrs,
                    effective_states_by_cid.get(cid, []),
                    open_goals_by_cid.get(cid, []),
                    is_full_profile=in_full_profile,
                    char_scene_traces=recent_traces_by_cid.get(cid, []),
                ),
                char_obj.get("tier") == "main" or in_full_profile,
            )
        )

    if pov_cid is not None:
        if pov_cid in eligible_by_id:
            _append_outline_char(eligible_by_id[pov_cid])

    for raw_cid in chapter_ctx.get("present_character_ids") or []:
        cid = int(raw_cid)
        if cid in eligible_by_id and cid not in seen_cids:
            _append_outline_char(eligible_by_id[cid])

    for char in sorted(eligible_chars, key=lambda c: int(c["id"])):
        cid = int(char["id"])
        if cid not in seen_cids:
            _append_outline_char(char)

    support_cuttable_chars = sum(
        1 for _, _, is_main in ordered_char_entries if not is_main
    )
    if act_cast is not None:
        cast_handled_cids = focus_cids | effective_may_cids | effective_absent_cids
        may_appear_chars = sorted(
            (c for c in active_chars if int(c["id"]) in effective_may_cids),
            key=lambda c: int(c["id"]),
        )
        other_extra_chars = sorted(
            (
                c
                for c in active_chars
                if int(c["id"]) not in cast_handled_cids
                and int(c["id"]) not in seen_cids
                and str(c.get("tier") or "support") == "extra"
                and c.get("last_seen_chapter_number") is not None
                and int(c["last_seen_chapter_number"]) >= current_num - 15
            ),
            key=lambda c: (-int(c["last_seen_chapter_number"]), int(c["id"])),
        )
        extra_chars = may_appear_chars + other_extra_chars
    else:
        extra_chars = sorted(
            (
                c
                for c in active_chars
                if str(c.get("tier") or "support") == "extra"
                and c.get("last_seen_chapter_number") is not None
                and int(c["last_seen_chapter_number"]) >= current_num - 15
            ),
            key=lambda c: (-int(c["last_seen_chapter_number"]), int(c["id"])),
        )
    extra_char_entries = [
        (int(c["id"]), _format_outline_extra_character_entry(c)) for c in extra_chars
    ]
    total_cuttable_chars = support_cuttable_chars + len(extra_char_entries)

    active_char_by_id = {int(c["id"]): c for c in active_chars}
    open_ledger_cids: set[int] = set()
    for row in connection.execute(
        "SELECT DISTINCT ck.character_id "
        "FROM character_knowledge ck "
        "JOIN story_fact sf ON sf.id = ck.story_fact_id "
        "WHERE sf.book_id = ? AND sf.deleted = 0",
        (book_id,),
    ).fetchall():
        open_ledger_cids.add(int(row[0]))
    for row in connection.execute(
        "SELECT DISTINCT holder_character_id "
        "FROM foreshadow "
        "WHERE book_id = ? AND deleted = 0 "
        "AND status IN ('open', 'partially') "
        "AND holder_character_id IS NOT NULL",
        (book_id,),
    ).fetchall():
        open_ledger_cids.add(int(row[0]))
    for row in connection.execute(
        "SELECT DISTINCT cg.character_id "
        "FROM character_goal cg "
        "JOIN character c ON c.id = cg.character_id "
        "WHERE c.book_id = ? AND c.deleted = 0 AND cg.status = 'active'",
        (book_id,),
    ).fetchall():
        open_ledger_cids.add(int(row[0]))

    open_ledger_entries = [
        (cid, _format_outline_extra_character_entry(active_char_by_id[cid]))
        for cid in sorted(open_ledger_cids & set(active_char_by_id.keys()))
    ]

    # 9. now
    from app.pipeline.summarize import _get_previous_active_chapter

    latest_prev_content = _get_previous_active_chapter(connection, book_id, current_num)
    now_lines = [f"- Chương này: chương {chapter['number']} — {chapter['title']}"]
    if latest_prev_content is None:
        now_lines.append("- Đây là chương đầu tiên.")
    else:
        latest_prev = latest_prev_content
        prev_day = latest_prev.get("story_day_end")
        if prev_day is None:
            prev_day = latest_prev.get("story_day_start")
        if prev_day is not None:
            day_label = _format_chapter_day_line(
                int(prev_day), None, marks_by_day, profile
            )
            now_lines.append(f"- Chương trước kết thúc ở: {day_label}")
        else:
            now_lines.append("- Chương trước chưa rõ ngày truyện.")
        last_scene = _get_last_valid_scene(connection, latest_prev)
        if last_scene is not None:
            sc_loc = _to_nfc(str(last_scene.get("location") or "")).strip()
            if sc_loc:
                now_lines.append(f"- Nơi cuối chương trước: {sc_loc}")
            sc_hang = _to_nfc(str(last_scene.get("hanging") or "")).strip()
            if sc_hang:
                now_lines.append(f"- Việc đang dở: {sc_hang}")

        plan_row = connection.execute(
            "SELECT brief_json FROM chapter_plan WHERE chapter_id = ?",
            (int(latest_prev["id"]),),
        ).fetchone()
        if plan_row is not None:
            raw_brief = (
                plan_row["brief_json"]
                if isinstance(plan_row, sqlite3.Row)
                else plan_row[0]
            )
            if isinstance(raw_brief, str) and raw_brief.strip():
                try:
                    brief_obj = json.loads(raw_brief)
                except json.JSONDecodeError:
                    brief_obj = None
                if isinstance(brief_obj, dict):
                    raw_notes = brief_obj.get("notes_for_next_outline")
                    if isinstance(raw_notes, list):
                        notes = [
                            _to_nfc(n).strip()
                            for n in raw_notes
                            if isinstance(n, str) and _to_nfc(n).strip()
                        ]
                        if notes:
                            now_lines.append(
                                "Ghi chú cho dàn ý chương này (từ bản giao chương trước):"
                            )
                            for note in notes:
                                now_lines.append(f"- {note}")
    now_block = _format_block("## Bây giờ", now_lines)

    # 8b. main_pair_attitudes (thái độ hai chiều giữa các cặp nhân vật chính có thẻ đôi, không cắt)
    main_pair_lines: list[str] = []
    for pair in list_character_pairs(connection, book_id):
        if pair.get("first_character_tier") != "main" or pair.get("second_character_tier") != "main":
            continue
        name_a = _to_nfc(str(pair.get("first_character_name") or "")).strip()
        name_b = _to_nfc(str(pair.get("second_character_name") or "")).strip()
        if not name_a or not name_b:
            continue
        main_pair_lines.append(f"- {name_a} — {name_b}:")
        for dir_key, f_name, t_name in (
            ("first_to_second", name_a, name_b),
            ("second_to_first", name_b, name_a),
        ):
            d_obj = pair.get(dir_key) or {}
            b_role = _to_nfc(str(d_obj.get("bond_role") or "")).strip()
            a_note = _to_nfc(str(d_obj.get("note") or "")).strip()
            if b_role or a_note:
                role_part = f" [{b_role}]" if b_role else ""
                note_part = f": {a_note}" if a_note else ""
                main_pair_lines.append(f"  {f_name} → {t_name}{role_part}{note_part}")
            else:
                main_pair_lines.append(f"  {f_name} → {t_name}: (chưa ghi)")
    main_pair_attitudes_block = _format_block(
        "## Thái độ giữa các cặp nhân vật chính", main_pair_lines
    )

    # 8c. story_facts (không cắt)
    story_facts_block = _build_outline_story_facts_block(
        connection, book_id, char_by_id
    )

    # 9b. parallel_scene (không cắt)
    parallel_scene_block = _build_outline_parallel_scene_block(
        connection=connection,
        book_id=book_id,
        chapter_number=int(chapter["number"]),
        profile=profile,
        char_by_id=char_by_id,
    )

    # 10. direction
    norm_dir = _to_nfc(direction).strip() if isinstance(direction, str) else ""
    direction_block = _format_block(
        "## Định hướng của tác giả", [norm_dir] if norm_dir else []
    )

    has_prev_arc = bool(prev_arc_block)
    has_closed_act = bool(closed_act_line)

    def _assemble(
        keep_prev_arc: bool,
        n_cut_chars: int,
        keep_closed_act: bool,
        n_one_lines: int,
        n_summaries: int,
        n_lore: int,
        n_index: int,
    ) -> tuple[str, dict[str, str]]:
        support_kept = min(n_cut_chars, support_cuttable_chars)
        extra_kept = max(0, n_cut_chars - support_cuttable_chars)
        kept_non_main = 0
        char_lines: list[str] = []
        kept_main_support_cids: set[int] = set()
        for cid, char_line, is_main in ordered_char_entries:
            if is_main:
                char_lines.append(char_line)
                kept_main_support_cids.add(cid)
            elif kept_non_main < support_kept:
                char_lines.append(char_line)
                kept_main_support_cids.add(cid)
                kept_non_main += 1
        kept_extra_pairs = extra_char_entries[:extra_kept]
        kept_extra_cids = {cid for cid, _ in kept_extra_pairs}
        pinned_ledger_lines = [
            line
            for cid, line in open_ledger_entries
            if cid not in kept_main_support_cids and cid not in kept_extra_cids
        ]
        kept_extra_lines = pinned_ledger_lines + [line for _, line in kept_extra_pairs]
        main_support_block = _format_block("## Nhân vật", char_lines)
        extra_block = _format_block(
            "## Người khác đã có trong truyện", kept_extra_lines
        )
        characters_block = "\n\n".join(
            b for b in (main_support_block, extra_block) if b
        )
        cur_arc_lines: list[str] = []
        if arc_so_far_line:
            cur_arc_lines.append(arc_so_far_line)
        if keep_closed_act and closed_act_line:
            cur_arc_lines.append(closed_act_line)
        current_arc_block = _format_block(
            "## Arc đang viết và hồi vừa đóng", cur_arc_lines
        )
        kept_one_lines = (
            one_line_entries[len(one_line_entries) - n_one_lines :]
            if n_one_lines > 0
            else []
        )
        blocks_map = {
            "plot_density": plot_density_block,
            "setting_clauses": clauses_block,
            "fixed_facts": fixed_facts_block,
            "narrative_pov": pov_block,
            "lore_entries": _format_block("## Sổ thiết lập", lore_lines[:n_lore]),
            "lore_index": _format_block(
                "## Thông tin thế giới có thể lấy ra", index_lines[:n_index]
            ),
            "previous_arc_summary": prev_arc_block if keep_prev_arc else "",
            "plot_position": plot_position_block,
            "current_arc_summary": current_arc_block,
            "chapter_one_lines": _format_block(
                "## Các chương trước (một dòng)", kept_one_lines
            ),
            "chapter_summaries": _format_block(
                "## Tóm tắt chương gần", summary_lines[:n_summaries]
            ),
            "plot_threads": threads_block,
            "foreshadows": foreshadows_block,
            "characters": characters_block,
            "main_pair_attitudes": main_pair_attitudes_block,
            "story_facts": story_facts_block,
            "now": now_block,
            "parallel_scene": parallel_scene_block,
            "direction": direction_block,
        }
        ordered_keys = (
            "plot_density",
            "setting_clauses",
            "fixed_facts",
            "narrative_pov",
            "lore_entries",
            "lore_index",
            "previous_arc_summary",
            "plot_position",
            "current_arc_summary",
            "chapter_one_lines",
            "chapter_summaries",
            "plot_threads",
            "foreshadows",
            "characters",
            "main_pair_attitudes",
            "story_facts",
            "now",
            "parallel_scene",
            "direction",
        )
        non_empty = [blocks_map[k] for k in ordered_keys if blocks_map[k]]
        return "\n\n".join(non_empty), blocks_map

    keep_prev_arc = has_prev_arc
    n_cut_chars = total_cuttable_chars
    keep_closed_act = has_closed_act
    n_one_lines = len(one_line_entries)
    n_summaries = len(summary_lines)
    n_lore = len(lore_lines)
    n_index = len(index_lines)
    final_text, final_blocks = _assemble(
        keep_prev_arc, n_cut_chars, keep_closed_act, n_one_lines, n_summaries, n_lore, n_index
    )

    if keep_prev_arc and len(final_text) > effective_budget:
        keep_prev_arc = False
        final_text, final_blocks = _assemble(
            keep_prev_arc, n_cut_chars, keep_closed_act, n_one_lines, n_summaries, n_lore, n_index
        )

    while n_cut_chars > 0 and len(final_text) > effective_budget:
        n_cut_chars -= 1
        final_text, final_blocks = _assemble(
            keep_prev_arc, n_cut_chars, keep_closed_act, n_one_lines, n_summaries, n_lore, n_index
        )

    if keep_closed_act and len(final_text) > effective_budget:
        keep_closed_act = False
        final_text, final_blocks = _assemble(
            keep_prev_arc, n_cut_chars, keep_closed_act, n_one_lines, n_summaries, n_lore, n_index
        )

    while n_one_lines > 0 and len(final_text) > effective_budget:
        n_one_lines -= 1
        final_text, final_blocks = _assemble(
            keep_prev_arc, n_cut_chars, keep_closed_act, n_one_lines, n_summaries, n_lore, n_index
        )

    while n_summaries > 0 and len(final_text) > effective_budget:
        n_summaries -= 1
        final_text, final_blocks = _assemble(
            keep_prev_arc, n_cut_chars, keep_closed_act, n_one_lines, n_summaries, n_lore, n_index
        )

    while n_index > 0 and len(final_text) > effective_budget:
        n_index -= 1
        final_text, final_blocks = _assemble(
            keep_prev_arc, n_cut_chars, keep_closed_act, n_one_lines, n_summaries, n_lore, n_index
        )

    while n_lore > 0 and len(final_text) > effective_budget:
        n_lore -= 1
        final_text, final_blocks = _assemble(
            keep_prev_arc, n_cut_chars, keep_closed_act, n_one_lines, n_summaries, n_lore, n_index
        )

    over_budget = len(final_text) > effective_budget

    dropped_prev_arc = 1 if (has_prev_arc and not keep_prev_arc) else 0
    dropped_chars = total_cuttable_chars - n_cut_chars
    dropped_closed_act = 1 if (has_closed_act and not keep_closed_act) else 0
    dropped_one_lines = len(one_line_entries) - n_one_lines
    dropped_summaries = len(summary_lines) - n_summaries
    dropped_lore = len(lore_lines) - n_lore
    dropped_index = len(index_lines) - n_index

    raw_sections: list[dict[str, Any]] = [
        {
            "section": "plot_density",
            "chars": len(final_blocks["plot_density"]),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "setting_clauses",
            "chars": len(final_blocks["setting_clauses"]),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "fixed_facts",
            "chars": len(final_blocks["fixed_facts"]),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "narrative_pov",
            "chars": len(final_blocks["narrative_pov"]),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "lore_entries",
            "chars": len(final_blocks["lore_entries"]),
            "required": False,
            "truncated": dropped_lore > 0,
            "dropped_items": dropped_lore,
        },
        {
            "section": "lore_index",
            "chars": len(final_blocks["lore_index"]),
            "required": False,
            "truncated": dropped_index > 0,
            "dropped_items": dropped_index,
        },
        {
            "section": "previous_arc_summary",
            "chars": len(final_blocks["previous_arc_summary"]),
            "required": False,
            "truncated": dropped_prev_arc > 0,
            "dropped_items": dropped_prev_arc,
        },
        {
            "section": "plot_position",
            "chars": len(final_blocks["plot_position"]),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "current_arc_summary",
            "chars": len(final_blocks["current_arc_summary"]),
            "required": False,
            "truncated": dropped_closed_act > 0,
            "dropped_items": dropped_closed_act,
        },
        {
            "section": "chapter_one_lines",
            "chars": len(final_blocks["chapter_one_lines"]),
            "required": False,
            "truncated": dropped_one_lines > 0,
            "dropped_items": dropped_one_lines,
        },
        {
            "section": "chapter_summaries",
            "chars": len(final_blocks["chapter_summaries"]),
            "required": False,
            "truncated": dropped_summaries > 0,
            "dropped_items": dropped_summaries,
        },
        {
            "section": "plot_threads",
            "chars": len(final_blocks["plot_threads"]),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "foreshadows",
            "chars": len(final_blocks["foreshadows"]),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "characters",
            "chars": len(final_blocks["characters"]),
            "required": False,
            "truncated": dropped_chars > 0,
            "dropped_items": dropped_chars,
        },
        {
            "section": "main_pair_attitudes",
            "chars": len(final_blocks["main_pair_attitudes"]),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "story_facts",
            "chars": len(final_blocks["story_facts"]),
            "required": False,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "now",
            "chars": len(final_blocks["now"]),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "parallel_scene",
            "chars": len(final_blocks["parallel_scene"]),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "direction",
            "chars": len(final_blocks["direction"]),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
    ]

    _outline_labels = {
        "plot_density": "Mật độ cốt truyện",
        "setting_clauses": "Câu dặn bối cảnh",
        "fixed_facts": "Sự thật cố định",
        "narrative_pov": "Ngôi kể",
        "lore_entries": "Sổ thiết lập",
        "lore_index": "Thông tin thế giới có thể lấy ra",
        "previous_arc_summary": "Tóm tắt arc trước",
        "plot_position": "Vị trí trong truyện",
        "current_arc_summary": "Arc đang viết và hồi vừa đóng",
        "chapter_one_lines": "Các chương trước (một dòng)",
        "chapter_summaries": "Tóm tắt chương gần",
        "plot_threads": "Tuyến truyện đang mở",
        "foreshadows": "Phục bút cần nhớ",
        "characters": "Nhân vật",
        "main_pair_attitudes": "Thái độ cặp nhân vật chính",
        "story_facts": "Sự thật theo dõi",
        "now": "Bây giờ",
        "parallel_scene": "Cảnh song song",
        "direction": "Định hướng của tác giả",
    }
    sections: list[dict[str, Any]] = []
    for item in raw_sections:
        sec_key = str(item["section"])
        sec_text = str(final_blocks.get(sec_key) or "")
        sec_chars = int(item["chars"])
        sec_dropped = int(item["dropped_items"])
        if sec_dropped > 0 and sec_chars > 0:
            sec_status = "trimmed"
        elif sec_dropped > 0 or sec_chars == 0:
            sec_status = "dropped"
        else:
            sec_status = "sent"
        sections.append(
            {
                **item,
                "label": _outline_labels.get(sec_key, sec_key),
                "status": sec_status,
                "dropped_count": sec_dropped,
                "text": sec_text,
            }
        )

    return {
        "role": "outline",
        "text": final_text,
        "budget_chars": effective_budget,
        "total_chars": len(final_text),
        "over_budget": over_budget,
        "sections": sections,
    }


def build_context_pack(
    connection: sqlite3.Connection,
    chapter_id: int,
    role: str,
    outline: dict[str, Any] | None = None,
    budget_chars: int | None = None,
    direction: str | None = None,
) -> dict[str, Any]:
    """Dựng gói ngữ cảnh gửi cho AI cùng bảng thống kê ký tự từng phần."""
    if not isinstance(role, str) or role not in VALID_CONTEXT_PACK_ROLES:
        raise ValueError(f"Vai không hợp lệ: '{role}'.")

    if isinstance(chapter_id, bool) or not isinstance(chapter_id, int):
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    if budget_chars is None:
        effective_budget = DEFAULT_CONTEXT_BUDGET_CHARS[role]
    else:
        if isinstance(budget_chars, bool) or not isinstance(budget_chars, int) or budget_chars < 1:
            raise ValueError(f"Ngân sách gói ngữ cảnh không hợp lệ: '{budget_chars}'.")
        effective_budget = budget_chars

    book_id = int(chapter["book_id"])
    active_chars = list_characters(connection, book_id)
    char_by_id: dict[int, dict[str, Any]] = {
        int(c["id"]): c for c in active_chars
    }
    active_char_ids = set(char_by_id.keys())

    validated_outline = _validate_outline(outline, role, active_char_ids)

    profile = get_setting_profile(connection, book_id)
    chapter_ctx = get_chapter_context(connection, chapter_id)
    marks_by_day = {
        int(m["story_day"]): str(m["label"])
        for m in list_calendar_marks(connection, book_id)
    }

    if role == "outline":
        return _build_outline_context_pack(
            connection=connection,
            chapter=chapter,
            effective_budget=effective_budget,
            active_chars=active_chars,
            char_by_id=char_by_id,
            profile=profile,
            chapter_ctx=chapter_ctx,
            marks_by_day=marks_by_day,
            direction=direction,
        )

    present_ids: list[int] = []
    seen_present: set[int] = set()
    for raw_cid in chapter_ctx.get("present_character_ids") or []:
        cid = int(raw_cid)
        if cid in char_by_id and cid not in seen_present:
            seen_present.add(cid)
            present_ids.append(cid)

    if validated_outline is not None:
        pairs = list(validated_outline["speaking_pairs"])
        extra_pair_chars = sorted(
            {
                cid
                for pair in pairs
                for cid in pair
                if cid not in seen_present
            }
        )
        pack_char_ids = [*present_ids, *extra_pair_chars]
    else:
        pair_set: set[tuple[int, int]] = set()
        for idx_a, cid_a in enumerate(present_ids):
            for cid_b in present_ids[idx_a + 1 :]:
                pair_set.add((min(cid_a, cid_b), max(cid_a, cid_b)))
        pairs = sorted(pair_set)
        pack_char_ids = list(present_ids)

    story_day = chapter.get("story_day_start")

    # 1. Các phần bắt buộc
    setting_lines = _build_setting_profile_lines(
        profile, chapter, chapter_ctx, marks_by_day
    )
    setting_block = _format_block("## Bối cảnh", setting_lines)

    pov_lines = _build_narrative_pov_lines(profile, char_by_id)
    pov_block = _format_block("## Ngôi kể", pov_lines)

    fixed_fact_lines = [
        f"- {f['content']}"
        for f in list_fixed_facts(connection, book_id)
        if role != "draft" or not f.get("author_only")
    ]
    fixed_facts_block = _format_block(
        "## Sự thật cố định (không được làm trái)", fixed_fact_lines
    )

    addr_entries = _build_address_term_entries(
        connection,
        book_id,
        story_day,
        pairs,
        char_by_id,
    )
    addr_base_lines = [e["base"] for e in addr_entries]
    addr_base_block = _format_block("## Xưng hô", addr_base_lines)

    outline_block = ""
    if role == "draft" and validated_outline is not None:
        outline_block = _format_block(
            "## Dàn ý đã duyệt", [validated_outline["text"]]
        )

    required_blocks = [
        b
        for b in (
            setting_block,
            pov_block,
            fixed_facts_block,
            addr_base_block,
            outline_block,
        )
        if b
    ]
    required_text = "\n\n".join(required_blocks)
    required_chars = len(required_text)
    fixed_fact_chars = len(fixed_facts_block)

    if required_chars > effective_budget:
        raise ContextBudgetError(
            required_chars, effective_budget, fixed_fact_chars
        )

    # 2. Chuẩn bị danh sách mục của các phần ưu tiên
    char_lines = [_format_character_line(char_by_id[cid]) for cid in pack_char_ids]

    active_chapters = list_chapters(connection, book_id)
    active_chapter_by_id = {int(ch["id"]): ch for ch in active_chapters}
    current_num = int(chapter["number"])
    prev_chapters = [
        ch for ch in active_chapters if int(ch["number"]) < current_num
    ]
    prev_chapter_by_id = {int(ch["id"]): ch for ch in prev_chapters}

    event_lines = _build_story_event_lines(
        connection,
        book_id,
        chapter_id,
        story_day,
        active_chapter_by_id,
        prev_chapter_by_id,
        marks_by_day,
        char_by_id,
        profile,
    )

    prev_chapters_desc = sorted(
        prev_chapters,
        key=lambda ch: (-int(ch["number"]), -int(ch["id"])),
    )
    summary_lines: list[str] = []
    for ch in prev_chapters_desc:
        raw_sum = ch.get("summary")
        if isinstance(raw_sum, str):
            trimmed_sum = _to_nfc(raw_sum).strip()
            if trimmed_sum:
                summary_lines.append(
                    f"- Chương {ch['number']} ({ch['title']}): {trimmed_sum}"
                )
                if len(summary_lines) >= _MAX_CHAPTER_SUMMARIES:
                    break

    tail_title = "## Đoạn cuối chương trước"
    tail_lines: list[str] = []
    if role == "draft":
        from app.pipeline.summarize import _get_previous_active_chapter

        latest_prev = _get_previous_active_chapter(connection, book_id, current_num)
        if latest_prev is not None:
            tail_title = f"## Đoạn cuối chương {latest_prev['number']}"
            ver_id = latest_prev.get("current_chapter_version_id")
            if ver_id is not None:
                ver = get_chapter_version(connection, int(ver_id))
                if ver is not None and isinstance(ver.get("content"), str) and ver["content"]:
                    tail_lines = [ver["content"][-_PREVIOUS_CHAPTER_TAIL_CHARS:]]

    lore_lines: list[str] = []
    for lore in list_lore_entries(connection, book_id):
        if lore.get("always_include") and (
            role != "draft" or not lore.get("author_only")
        ):
            if lore.get("content"):
                lore_lines.append(f"- {lore['title']}: {lore['content']}")
            else:
                lore_lines.append(f"- {lore['title']}")

    # 3. Điền các phần ưu tiên theo đúng thứ tự ngân sách
    remaining = effective_budget - required_chars
    stopped = False

    # 3a. address_term_variants
    variant_entries = [e for e in addr_entries if e["extra_chars"] > 0]
    variant_chars = 0
    variant_truncated = False
    variant_dropped = 0
    if variant_entries:
        kept_variants = 0
        for entry in variant_entries:
            cost = int(entry["extra_chars"])
            if cost <= remaining:
                entry["use_full"] = True
                remaining -= cost
                variant_chars += cost
                kept_variants += 1
            else:
                break
        if kept_variants < len(variant_entries):
            variant_truncated = True
            variant_dropped = len(variant_entries) - kept_variants
            stopped = True

    priority_specs: list[tuple[str, str, list[str]]] = [
        ("characters", "## Nhân vật có mặt", char_lines),
        ("story_events", "## Sự kiện gần", event_lines),
        ("chapter_summaries", "## Tóm tắt chương gần", summary_lines),
    ]
    if role == "draft":
        priority_specs.append(("previous_chapter_tail", tail_title, tail_lines))
    priority_specs.extend(
        [
            ("lore_entries", "## Sổ thiết lập", lore_lines),
        ]
    )

    kept_blocks_by_section: dict[str, str] = {}
    priority_section_meta: list[dict[str, Any]] = [
        {
            "section": "address_term_variants",
            "chars": variant_chars,
            "required": False,
            "truncated": variant_truncated,
            "dropped_items": variant_dropped,
        }
    ]

    for sec_name, sec_title, sec_items in priority_specs:
        total_items = len(sec_items)
        if total_items == 0:
            kept_blocks_by_section[sec_name] = ""
            priority_section_meta.append(
                {
                    "section": sec_name,
                    "chars": 0,
                    "required": False,
                    "truncated": False,
                    "dropped_items": 0,
                }
            )
            continue

        if stopped:
            kept_blocks_by_section[sec_name] = ""
            priority_section_meta.append(
                {
                    "section": sec_name,
                    "chars": 0,
                    "required": False,
                    "truncated": True,
                    "dropped_items": total_items,
                }
            )
            continue

        kept_count = 0
        chosen_block = ""
        for count in range(1, total_items + 1):
            candidate_block = _format_block(sec_title, sec_items[:count])
            cost = len(candidate_block) + 2
            if cost <= remaining:
                kept_count = count
                chosen_block = candidate_block
            else:
                break

        if kept_count > 0:
            remaining -= len(chosen_block) + 2
            kept_blocks_by_section[sec_name] = chosen_block
            sec_chars = len(chosen_block)
        else:
            kept_blocks_by_section[sec_name] = ""
            sec_chars = 0

        if kept_count < total_items:
            sec_truncated = True
            sec_dropped = total_items - kept_count
            stopped = True
        else:
            sec_truncated = False
            sec_dropped = 0

        priority_section_meta.append(
            {
                "section": sec_name,
                "chars": sec_chars,
                "required": False,
                "truncated": sec_truncated,
                "dropped_items": sec_dropped,
            }
        )

    # 4. Ráp text theo thứ tự hiện ở bước 3
    addr_final_lines = [
        e["full"] if e["use_full"] else e["base"] for e in addr_entries
    ]
    addr_final_block = _format_block("## Xưng hô", addr_final_lines)

    ordered_display_blocks = [
        setting_block,
        pov_block,
        fixed_facts_block,
        kept_blocks_by_section.get("characters", ""),
        addr_final_block,
        kept_blocks_by_section.get("lore_entries", ""),
        kept_blocks_by_section.get("story_events", ""),
        kept_blocks_by_section.get("chapter_summaries", ""),
    ]
    if role == "draft":
        ordered_display_blocks.append(
            kept_blocks_by_section.get("previous_chapter_tail", "")
        )
        ordered_display_blocks.append(outline_block)

    non_empty_blocks = [b for b in ordered_display_blocks if b]
    final_text = "\n\n".join(non_empty_blocks)

    required_section_meta: list[dict[str, Any]] = [
        {
            "section": "setting_profile",
            "chars": len(setting_block),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "narrative_pov",
            "chars": len(pov_block),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "fixed_facts",
            "chars": fixed_fact_chars,
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
        {
            "section": "address_terms",
            "chars": len(addr_base_block),
            "required": True,
            "truncated": False,
            "dropped_items": 0,
        },
    ]
    if role == "draft":
        required_section_meta.append(
            {
                "section": "outline",
                "chars": len(outline_block),
                "required": True,
                "truncated": False,
                "dropped_items": 0,
            }
        )

    sections = [*required_section_meta, *priority_section_meta]

    return {
        "role": role,
        "text": final_text,
        "budget_chars": effective_budget,
        "total_chars": len(final_text),
        "sections": sections,
    }


# ==============================================================================
# Gói ngữ cảnh có nhãn, bảng khai theo vai, xếp tin nhắn & tham chiếu (GĐ5 5.7)
# ==============================================================================

VALID_BLOCK_STABILITIES: tuple[str, ...] = ("book", "chapter", "call")
VALID_BLOCK_LOG_STATUSES: tuple[str, ...] = ("sent", "trimmed", "dropped")

VALID_CONTEXT_BLOCK_GROUPS: frozenset[str] = frozenset(
    {
        "role_prompt",
        "pov_directive",
        "setting_clauses",
        "setting_profile",
        "public_fixed_facts",
        "author_only_fixed_facts",
        "lore_entries",
        "scene_lore_entries",
        "style_note",
        "style_avoid_pairs",
        "style_core",
        "style_handbook",
        "present_character_cards",
        "present_dual_cards",
        "memory_candidates",
        "knowledge_matrix",
        "open_debts",
        "forbidden_reveals",
        "address_terms",
        "previous_chapter",
        "previous_chapter_ending",
        "author_direction",
        "chapter_outline",
        "writing_brief",
        "partial_draft",
        "task_prompt",
        "draft_text",
        "retry_prompt",
        "machine_findings",
        "overused_phrases",
        "existing_characters",
        "chapter_text",
        "arc_threads",
        "story_facts",
        "present_characters",
        "present_characters_state",
        "present_dual_cards_state",
        "present_character_goals",
        "brief_address_proposals",
        "chapter_summary_events",
        "card_parts_guide",
        "story_progress",
        "existing_cast",
        "character_memory_excerpts",
        "author_character_notes",
        "setup_blocks",
        "plot_density",
        "open_threads_and_debts",
        "main_characters",
        "character_list",
        "plan_task",
        "story_summary",
        "arc_so_far",
        "author_arc_plan",
        "author_act_plan",
        "act_plan",
        "act_open_threads_and_debts",
        "act_main_characters",
        "act_changed_support_characters",
        "act_promoted_characters",
        "act_major_events",
        "act_chapter_summaries",
        "old_book_summary",
        "open_threads_and_major_debts",
        "act_summaries",
        "outline_header",
        "outline_section",
    }
)

DRAFT_FORBIDDEN_BLOCK_GROUPS: frozenset[str] = frozenset(
    {
        "memory_candidates",
        "present_character_cards",
        "present_dual_cards",
        "present_dual_cards_state",
        "story_facts",
        "knowledge_matrix",
        "forbidden_reveals",
        "open_debts",
        "open_threads_and_debts",
        "open_threads_and_major_debts",
        "act_open_threads_and_debts",
        "author_only_fixed_facts",
        "machine_findings",
        "style_handbook",
        "style_avoid_pairs",
        "overused_phrases",
    }
)

_WORLD_BLOCK_GROUP_SET: frozenset[str] = frozenset(
    {
        "setting_clauses",
        "setting_profile",
        "public_fixed_facts",
        "author_only_fixed_facts",
        "lore_entries",
    }
)


@dataclass
class ContextBlock:
    """Một khối ngữ cảnh có nhãn, mức ổn định và trạng thái nhật ký."""

    group: str
    stability: str
    content: str
    droppable: bool = False
    label: str = ""
    status: str = "sent"
    reason: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def chars(self) -> int:
        if self.status in ("sent", "trimmed"):
            return len(self.content)
        return 0


@dataclass
class RolePacket:
    """Gói đầu vào hoàn chỉnh gồm các khối có nhãn, danh sách tin nhắn và nhật ký."""

    role: str
    blocks: list[ContextBlock]
    messages: list[dict[str, str]]
    text: str
    packet_log: dict[str, Any]


def _g(
    group: str,
    stability: str,
    label: str,
    *,
    required: bool = False,
    droppable: bool = False,
) -> dict[str, Any]:
    return {
        "group": group,
        "stability": stability,
        "required": required,
        "droppable": droppable,
        "label": label,
    }


ROLE_PACKET_SPECS: dict[str, dict[str, Any]] = {
    "brief": {
        "groups": [
            _g("role_prompt", "book", "Lời dặn vai", required=True),
            _g("pov_directive", "book", "Ngôi kể"),
            _g("setting_clauses", "book", "Câu dặn bối cảnh"),
            _g("scene_lore_entries", "chapter", "Thông tin thế giới cho chương này", droppable=True),
            _g("present_character_cards", "chapter", "Hồ sơ nhân vật có mặt", droppable=True),
            _g("present_dual_cards", "chapter", "Thẻ đôi các cặp có mặt"),
            _g("memory_candidates", "chapter", "Ứng viên ký ức", droppable=True),
            _g("open_debts", "chapter", "Nợ truyện"),
            _g("forbidden_reveals", "chapter", "Danh sách cấm lộ ở chương này"),
            _g("address_terms", "chapter", "Xưng hô hiện có"),
            _g("previous_chapter", "chapter", "CHƯƠNG TRƯỚC"),
            _g("author_direction", "chapter", "Định hướng của tác giả"),
            _g("chapter_outline", "chapter", "Dàn ý đã duyệt", required=True),
        ],
        "world_groups": ("setting_clauses",),
        "trim_policy": {
            "candidate_drop_order": ["f", "g", "d"],
            "card_trim_order": ["backstory", "appearance"],
            "card_trim_tiers": ["support", "main"],
        },
    },
    "draft": {
        "groups": [
            _g("role_prompt", "book", "Lời dặn vai", required=True),
            _g("pov_directive", "book", "Ngôi kể"),
            _g("setting_clauses", "book", "Câu dặn bối cảnh"),
            _g("style_note", "book", "Văn phong của truyện"),
            _g("public_fixed_facts", "book", "Sự thật cố định"),
            _g("lore_entries", "book", "Sổ thiết lập", droppable=True),
            _g("scene_lore_entries", "chapter", "Thông tin thế giới cho chương này", droppable=True),
            _g("style_core", "chapter", "Lõi văn phong", required=True),
            _g("previous_chapter", "chapter", "CHƯƠNG TRƯỚC"),
            _g("writing_brief", "chapter", "BẢN GIAO", required=True),
            _g("chapter_outline", "chapter", "Dàn ý đã duyệt", required=True),
            _g("partial_draft", "call", "Bản nháp viết dở"),
            _g("task_prompt", "call", "Câu nhiệm vụ", required=True),
        ],
        "world_groups": ("setting_clauses", "public_fixed_facts", "lore_entries"),
        "trim_policy": {
            "trim_order": ["scene_lore_entries", "lore_entries"],
            "lore_filter": "always_include_public",
        },
    },
    "refine": {
        "groups": [
            _g("role_prompt", "book", "Lời dặn vai", required=True),
            _g("pov_directive", "book", "Ngôi kể"),
            _g("setting_clauses", "book", "Câu dặn bối cảnh"),
            _g("style_note", "book", "Văn phong của truyện"),
            _g("style_avoid_pairs", "book", "Cặp tránh và dùng thay"),
            _g("style_handbook", "chapter", "Sổ tay văn phong", required=True),
            _g("chapter_outline", "chapter", "Dàn ý đã duyệt"),
            _g("writing_brief", "chapter", "BẢN GIAO"),
            _g("overused_phrases", "chapter", "Đã dùng nhiều ở các chương trước"),
            _g("draft_text", "chapter", "Bản nháp", required=True),
            _g("retry_prompt", "call", "Lý do gọi lại"),
            _g("task_prompt", "call", "Câu nhiệm vụ", required=True),
            _g("machine_findings", "call", "Chỗ máy đã đánh dấu"),
        ],
        "world_groups": ("setting_clauses",),
        "trim_policy": {},
    },
    "summarize": {
        "groups": [
            _g("role_prompt", "book", "Lời dặn vai", required=True),
            _g("existing_characters", "chapter", "Nhân vật đã có"),
            _g("previous_chapter_ending", "chapter", "Chương trước kết thúc", required=True),
            _g("chapter_text", "chapter", "Nội dung chương", required=True),
        ],
        "world_groups": (),
        "trim_policy": {},
    },
    "update_state": {
        "groups": [
            _g("role_prompt", "book", "Lời dặn vai", required=True),
            _g("arc_threads", "chapter", "Tuyến của arc", required=True),
            _g("open_debts", "chapter", "Nợ truyện", required=True),
            _g("story_facts", "chapter", "Sự thật theo dõi", required=True),
            _g("present_characters", "chapter", "Người có mặt", required=True),
            _g("present_character_cards", "chapter", "Hồ sơ nhân vật có mặt", required=True),
            _g("present_characters_state", "chapter", "Tình trạng hiện tại", required=True),
            _g("present_dual_cards_state", "chapter", "Quan hệ", required=True),
            _g("present_character_goals", "chapter", "Mục tiêu đang theo đuổi", required=True),
            _g("address_terms", "chapter", "Xưng hô hiện hành", required=True),
            _g("brief_address_proposals", "chapter", "Đề xuất xưng hô của bản giao", required=True),
            _g("chapter_outline", "chapter", "Dàn ý đã duyệt: nợ và tiết lộ", required=True),
            _g("chapter_summary_events", "chapter", "Biên niên vừa rút", required=True),
            _g("chapter_text", "chapter", "Nội dung chương", required=True),
        ],
        "world_groups": (),
        "trim_policy": {
            "card_trim_order": ["backstory"],
            "card_trim_tiers": ["support", "main"],
        },
    },
    "card_suggest": {
        "groups": [
            _g("role_prompt", "book", "Lời dặn vai", required=True),
            _g("setting_clauses", "book", "Câu dặn bối cảnh"),
            _g("lore_entries", "chapter", "Sổ thiết lập"),
            _g("story_progress", "chapter", "Mạch truyện tới nay"),
            _g("card_parts_guide", "call", "Các phần của hồ sơ", required=True),
            _g("existing_cast", "call", "Dàn nhân vật đã có"),
            _g("character_memory_excerpts", "call", "Các đoạn đã viết có nhắc tới nhân vật", droppable=True),
            _g("author_character_notes", "call", "Tác giả viết về nhân vật", required=True),
            _g("setup_blocks", "call", "Lời tác giả lúc thiết lập sách"),
        ],
        "world_groups": ("setting_clauses", "lore_entries"),
        "trim_policy": {
            "excerpt_limit": 20,
            "excerpt_max_chars": 6000,
        },
    },
    "plan_unit": {
        "groups": [
            _g("role_prompt", "book", "Lời dặn vai", required=True),
            _g("plot_density", "book", "Mật độ cốt truyện", required=True),
            _g("setting_clauses", "book", "Câu dặn bối cảnh", droppable=True),
            _g("open_threads_and_debts", "chapter", "Tuyến và nợ truyện đang mở", required=True),
            _g("story_facts", "chapter", "Sự thật theo dõi", droppable=True),
            _g("main_characters", "chapter", "Nhân vật chính", required=True, droppable=True),
            _g("character_list", "chapter", "Danh sách nhân vật", required=True, droppable=True),
            _g("plan_task", "call", "Việc lần này", required=True),
            _g("story_summary", "call", "Tóm tắt truyện tới nay", required=True, droppable=True),
            _g("arc_so_far", "call", "Arc tới nay"),
            _g("author_arc_plan", "call", "Arc của tác giả", required=True, droppable=True),
            _g("author_act_plan", "call", "Kế hoạch của hồi", droppable=True),
        ],
        "world_groups": ("setting_clauses",),
        "trim_policy": {
            "density_and_setting_max_chars": 3000,
            "summary_and_arc_max_chars": 10000,
            "summary_drop_order": ["chapter", "act", "arc"],
            "threads_and_debts_max_chars": 15000,
            "story_facts_max_chars": 7000,
            "main_characters_max_chars": 118000,
            "character_list_max_chars": 5000,
            "character_list_drop_tiers": ["extra", "support", "main"],
            "author_plan_max_chars": 7000,
        },
    },
    "consolidate": {
        "groups": [
            _g("role_prompt", "book", "Lời dặn vai", required=True),
            _g("old_book_summary", "book", "Tóm tắt toàn truyện cũ"),
            _g("open_threads_and_major_debts", "chapter", "Tuyến và nợ truyện chính còn mở", droppable=True),
            _g("act_summaries", "call", "Tóm tắt các hồi của arc"),
            _g("act_plan", "call", "Kế hoạch của hồi"),
            _g("act_open_threads_and_debts", "call", "Tuyến và nợ truyện của hồi", droppable=True),
            _g("act_main_characters", "call", "Nhân vật chính", droppable=True),
            _g("act_changed_support_characters", "call", "Nhân vật phụ có đổi lớn trong hồi", droppable=True),
            _g("act_promoted_characters", "call", "Người vừa được nâng hạng", droppable=True),
            _g("act_major_events", "call", "Sự kiện bắt buộc", droppable=True),
            _g("arc_so_far", "call", "Arc tới nay"),
            _g("act_chapter_summaries", "call", "Tóm tắt các chương của hồi", droppable=True),
        ],
        "world_groups": (),
        "trim_policy": {
            "act_plan_and_threads_max_chars": 6000,
            "act_main_characters_max_chars": 40000,
            "act_support_characters_max_chars": 15000,
            "act_promoted_characters_max_chars": 20000,
            "act_major_events_max_chars": 15000,
            "act_chapter_summaries_max_chars": 40000,
            "arc_threads_and_debts_max_chars": 6000,
        },
    },
}

_STABILITY_RANK: dict[str, int] = {"book": 0, "chapter": 1, "call": 2}
_REGISTERED_ROLE_BUILDER_GROUPS: dict[str, frozenset[str]] = {}


def _register_role_builder_groups(role: str, groups: frozenset[str] | set[str]) -> None:
    """Đăng ký tập nhóm do hàm dựng thật của vai tạo ra và đối chiếu ngay với ROLE_PACKET_SPECS."""
    from app.api import _tag_error

    frozen = frozenset(groups)
    _REGISTERED_ROLE_BUILDER_GROUPS[role] = frozen
    if role not in ROLE_PACKET_SPECS:
        raise _tag_error(ValueError(f"Hàm dựng đăng ký vai lạ: '{role}'."), "er_app_file_broken")
    spec_groups = {item["group"] for item in ROLE_PACKET_SPECS[role]["groups"]}
    missing_in_builder = spec_groups - frozen
    extra_in_builder = frozen - spec_groups
    if missing_in_builder:
        raise _tag_error(
            ValueError(
                f"Vai '{role}' khai nhóm {sorted(missing_in_builder)} nhưng hàm dựng không tạo."
            ),
            "er_app_file_broken",
        )
    if extra_in_builder:
        raise _tag_error(
            ValueError(
                f"Vai '{role}' có hàm dựng tạo nhóm chưa khai: {sorted(extra_in_builder)}."
            ),
            "er_app_file_broken",
        )


def validate_role_packet_specs(
    specs: dict[str, dict[str, Any]] | None = None,
    forbidden_draft_groups: frozenset[str] | set[str] | None = None,
    builder_groups_by_role: dict[str, frozenset[str] | set[str]] | None = None,
) -> None:
    """Kiểm tra bảng khai nhóm khối theo vai khớp chỗ dựng và không chứa nhóm cấm của draft."""
    from app.api import _tag_error

    target_specs = ROLE_PACKET_SPECS if specs is None else specs
    forbidden_set = (
        DRAFT_FORBIDDEN_BLOCK_GROUPS
        if forbidden_draft_groups is None
        else frozenset(forbidden_draft_groups)
    )
    eff_builders = (
        _REGISTERED_ROLE_BUILDER_GROUPS
        if builder_groups_by_role is None
        else builder_groups_by_role
    )
    if not isinstance(target_specs, dict) or not target_specs:
        raise _tag_error(ValueError("Bảng khai gói theo vai không được rỗng."), "er_app_file_broken")

    for role, spec in target_specs.items():
        if not isinstance(spec, dict):
            raise ValueError(f"Cấu hình gói của vai '{role}' không hợp lệ.")
        groups = spec.get("groups")
        world_groups = tuple(spec.get("world_groups") or ())
        if not isinstance(groups, list) or not groups:
            raise _tag_error(ValueError(f"Vai '{role}' phải khai báo danh sách nhóm khối."), "er_app_file_broken")

        seen_groups: set[str] = set()
        if str(groups[0].get("group") or "") != "role_prompt":
            raise _tag_error(ValueError(f"Vai '{role}' phải đặt 'role_prompt' ở đầu."), "er_app_file_broken")

        max_user_stability = 0
        user_group_names: list[str] = []
        for idx, g_item in enumerate(groups):
            g_name = g_item.get("group")
            stability = g_item.get("stability")
            if not isinstance(g_name, str) or g_name not in VALID_CONTEXT_BLOCK_GROUPS:
                raise _tag_error(ValueError(f"Vai '{role}' có nhóm khối lạ: '{g_name}'."), "er_app_file_broken")
            if g_name in seen_groups:
                raise _tag_error(ValueError(f"Vai '{role}' khai báo trùng nhóm khối '{g_name}'."), "er_app_file_broken")
            seen_groups.add(g_name)
            if stability not in VALID_BLOCK_STABILITIES:
                raise ValueError(
                    f"Vai '{role}', nhóm '{g_name}' có mức ổn định không hợp lệ: '{stability}'."
                )
            if role == "draft" and g_name in forbidden_set:
                raise _tag_error(
                    ValueError(f"Vai 'draft' không được phép chứa nhóm cấm '{g_name}'."),
                    "er_app_file_broken",
                )
            if idx > 0:
                rank = _STABILITY_RANK[stability]
                if rank < max_user_stability:
                    raise _tag_error(
                        ValueError(
                            f"Vai '{role}' đặt khối ổn định '{g_name}' ({stability}) "
                            f"sau khối thay đổi hơn."
                        ),
                        "er_app_file_broken",
                    )
                max_user_stability = rank
                user_group_names.append(g_name)

        if role in eff_builders:
            actual_groups = set(eff_builders[role])
            missing_in_builder = seen_groups - actual_groups
            extra_in_builder = actual_groups - seen_groups
            if missing_in_builder:
                raise _tag_error(
                    ValueError(
                        f"Vai '{role}' khai nhóm {sorted(missing_in_builder)} nhưng hàm dựng không tạo."
                    ),
                    "er_app_file_broken",
                )
            if extra_in_builder:
                raise _tag_error(
                    ValueError(
                        f"Vai '{role}' có hàm dựng tạo nhóm chưa khai: {sorted(extra_in_builder)}."
                    ),
                    "er_app_file_broken",
                )

        for wg in world_groups:
            if wg not in _WORLD_BLOCK_GROUP_SET:
                raise _tag_error(ValueError(f"Vai '{role}' có khối thế giới lạ '{wg}'."), "er_app_file_broken")
            if wg not in seen_groups:
                raise _tag_error(
                    ValueError(
                        f"Vai '{role}' khai khối thế giới '{wg}' nhưng thiếu trong groups."
                    ),
                    "er_app_file_broken",
                )

        if role == "draft" and user_group_names[-1] != "task_prompt":
            raise _tag_error(ValueError("Vai 'draft' phải đặt 'task_prompt' ở cuối cùng."), "er_app_file_broken")
        if role == "refine" and user_group_names[-1] != "machine_findings":
            raise _tag_error(ValueError("Vai 'refine' phải đặt 'machine_findings' ở cuối phần thay đổi."), "er_app_file_broken")


def build_world_blocks_for_role(
    connection: sqlite3.Connection,
    role: str,
    book_id: int,
    *,
    profile: dict[str, Any] | None = None,
    names_by_char_id: dict[int, str] | None = None,
    lore_entries: list[dict[str, Any]] | None = None,
    fixed_facts: list[dict[str, Any]] | None = None,
    lore_filter: str = "all",
    chapter_id: int | None = None,
) -> list[ContextBlock]:
    """Chiếu các khối thế giới mà vai nhận từ bảng khai ROLE_PACKET_SPECS."""
    spec = ROLE_PACKET_SPECS.get(role)
    if spec is None:
        from app.api import _tag_error

        raise _tag_error(ValueError(f"Vai không có trong bảng khai gói: '{role}'."), "er_app_file_broken")

    world_groups = tuple(spec.get("world_groups") or ())
    if not world_groups:
        return []

    eff_profile = get_setting_profile(connection, book_id) if profile is None else (profile or {})
    names_map = names_by_char_id or {}
    from app.world import strip_entity_ids

    def _clean_world_text(raw: str) -> str:
        text = str(raw or "")
        if role in ("draft", "refine") and names_map:
            text = strip_entity_ids(text, names_map, strip_debt_fact_ids=True)
        return _to_nfc(text).strip()

    group_meta = {item["group"]: item for item in spec["groups"]}
    blocks: list[ContextBlock] = []

    for wg in world_groups:
        meta = group_meta[wg]
        content = ""
        if wg == "setting_clauses":
            clauses_text = _clean_world_text(build_setting_clauses(eff_profile))
            if clauses_text:
                content = f"## Câu dặn bối cảnh\n{clauses_text}"
        elif wg == "public_fixed_facts":
            raw_facts = (
                list_fixed_facts(connection, book_id) if fixed_facts is None else fixed_facts
            )
            fact_lines: list[str] = []
            for fact in raw_facts:
                if fact.get("author_only"):
                    continue
                cleaned = _clean_world_text(str(fact.get("content") or ""))
                if cleaned:
                    fact_lines.append(f"- {cleaned}")
            if fact_lines:
                content = "## Sự thật cố định (không được làm trái)\n" + "\n".join(fact_lines)
        elif wg == "author_only_fixed_facts":
            raw_facts = (
                list_fixed_facts(connection, book_id) if fixed_facts is None else fixed_facts
            )
            ao_lines = [
                f"- {_to_nfc(str(f.get('content') or '')).strip()}"
                for f in raw_facts
                if f.get("author_only") and str(f.get("content") or "").strip()
            ]
            if ao_lines:
                content = "## Sự thật cố định (chỉ tác giả biết)\n" + "\n".join(ao_lines)
        elif wg == "lore_entries":
            raw_lores = (
                list_lore_entries(connection, book_id) if lore_entries is None else lore_entries
            )
            lore_lines: list[str] = []
            if lore_filter == "tree_indented":
                by_id_l: dict[int, dict[str, Any]] = {int(e["id"]): e for e in raw_lores}

                def _depth_l(entry: dict[str, Any]) -> int:
                    depth = 0
                    cur_parent = entry.get("parent_id")
                    seen_p: set[int] = set()
                    while cur_parent is not None:
                        pid = int(cur_parent)
                        if pid in seen_p or pid not in by_id_l:
                            break
                        seen_p.add(pid)
                        depth += 1
                        cur_parent = by_id_l[pid].get("parent_id")
                    return depth

                for lore in raw_lores:
                    title = _clean_world_text(str(lore.get("title") or ""))
                    body = _clean_world_text(str(lore.get("content") or ""))
                    indent = "  " * _depth_l(lore)
                    if body:
                        lore_lines.append(f"{indent}- {title}: {body}")
                    elif title:
                        lore_lines.append(f"{indent}- {title}")
            else:
                for lore in raw_lores:
                    if lore_filter == "always_include_public":
                        if not lore.get("always_include") or lore.get("author_only"):
                            continue
                    elif lore_filter == "always_include":
                        if not lore.get("always_include"):
                            continue
                    title = _clean_world_text(str(lore.get("title") or ""))
                    body = _clean_world_text(str(lore.get("content") or ""))
                    if title and body:
                        lore_lines.append(f"- {title}: {body}")
                    elif title:
                        lore_lines.append(f"- {title}")
                    elif body:
                        lore_lines.append(f"- {body}")
            if lore_lines:
                content = "## Sổ thiết lập\n" + "\n".join(lore_lines)
        elif wg == "setting_profile" and chapter_id is not None:
            ch = get_chapter(connection, chapter_id)
            if ch is not None:
                ch_ctx = get_chapter_context(connection, chapter_id)
                marks = {
                    int(m["story_day"]): str(m["label"])
                    for m in list_calendar_marks(connection, book_id)
                }
                lines = _build_setting_profile_lines(eff_profile, ch, ch_ctx, marks)
                if lines:
                    content = "## Bối cảnh\n" + "\n".join(lines)

        if content:
            blocks.append(
                ContextBlock(
                    group=wg,
                    stability=str(meta["stability"]),
                    content=content,
                    droppable=bool(meta["droppable"]),
                    label=str(meta["label"]),
                )
            )
    return blocks


_BRACKET_ITEM_CODE_RE = re.compile(r"^(\s*-\s*)\[([ESGDF]-\d+)\]\s*(.*)$")
_BRIEF_DUAL_HEADER_RE = re.compile(r"^###\s+(.+)$")


def _extract_item_content_for_brief_ref(rest: str) -> str:
    return re.sub(r"\s+", " ", rest).strip()


def apply_cross_block_references(
    role: str,
    blocks: list[ContextBlock],
    *,
    debt_fact_links: dict[int, int] | None = None,
) -> tuple[list[ContextBlock], int]:
    """Rút gọn các mục trùng đã in ở khối đứng trước thành tham chiếu theo thứ tự cuối cùng."""
    if role in ("draft", "refine"):
        return blocks, 0

    ref_count = 0

    if role == "brief":
        seen_codes: dict[str, tuple[str, str]] = {}
        new_blocks: list[ContextBlock] = []
        for blk in blocks:
            if blk.group == "role_prompt" or blk.status == "dropped" or not blk.content.strip():
                new_blocks.append(blk)
                continue
            lines = blk.content.splitlines()
            out_lines: list[str] = []
            changed_block = False
            for ln in lines:
                m = _BRACKET_ITEM_CODE_RE.match(ln)
                if m is None:
                    out_lines.append(ln)
                    continue
                prefix, uid, rest = m.group(1), m.group(2), m.group(3)
                # Không rút gọn dòng ngắn kiểu đường k ("- [E-1] vắng mặt: ...") hoặc dòng vốn là tham chiếu
                if "(xem " in rest or rest.startswith("vắng mặt:") or rest.startswith("(cũ)") and len(rest) < 12:
                    out_lines.append(ln)
                    continue
                norm_rest = _extract_item_content_for_brief_ref(rest)
                if uid in seen_codes:
                    prev_label, prev_rest = seen_codes[uid]
                    if (
                        prev_label
                        and prev_label != blk.label
                        and norm_rest
                        and norm_rest == _extract_item_content_for_brief_ref(prev_rest)
                    ):
                        out_lines.append(f"{prefix}[{uid}] (xem {prev_label})")
                        ref_count += 1
                        changed_block = True
                        continue
                # Kiểm F-<id> trùng nội dung với D-<id> đã in ở đường h hoặc open_debts
                if uid.startswith("F-") and debt_fact_links:
                    fid = int(uid[2:])
                    # tìm D-<did> nào gắn story_fact_id == fid
                    matched_did: int | None = None
                    for did_key, link_fid in debt_fact_links.items():
                        if link_fid == fid and f"D-{did_key}" in seen_codes:
                            matched_did = did_key
                            break
                    if matched_did is not None and ": " in rest:
                        label_head, tail_after = rest.split(": ", 1)
                        # Tách phần cảnh / người biết ở cuối (" — cảnh ...") nếu có
                        if " — cảnh " in tail_after:
                            f_content, sc_suffix = tail_after.split(" — cảnh ", 1)
                            d_rest = seen_codes[f"D-{matched_did}"][1]
                            d_body = d_rest.split(": ", 1)[1] if ": " in d_rest else d_rest
                            if " — " in d_body:
                                d_body = d_body.split(" — ", 1)[1]
                            norm_f = _extract_item_content_for_brief_ref(f_content)
                            norm_d = _extract_item_content_for_brief_ref(d_body)
                            if norm_f and norm_f == norm_d:
                                out_lines.append(
                                    f"{prefix}[{uid}] {label_head}: (nội dung như D-{matched_did}) — cảnh {sc_suffix}"
                                )
                                ref_count += 1
                                changed_block = True
                                continue
                seen_codes.setdefault(uid, (blk.label or blk.group, rest))
                out_lines.append(ln)

            if changed_block:
                new_blocks.append(
                    ContextBlock(
                        group=blk.group,
                        stability=blk.stability,
                        content="\n".join(out_lines),
                        droppable=blk.droppable,
                        label=blk.label,
                        status=blk.status,
                        reason=blk.reason,
                        meta={**blk.meta, "referenced_items": ref_count},
                    )
                )
            else:
                new_blocks.append(blk)
        return new_blocks, ref_count

    if role == "update_state":
        open_debts_blk = next(
            (b for b in blocks if b.group == "open_debts" and b.status != "dropped"),
            None,
        )
        story_facts_idx = next(
            (i for i, b in enumerate(blocks) if b.group == "story_facts" and b.status != "dropped"),
            None,
        )
        if open_debts_blk is not None and story_facts_idx is not None and debt_fact_links:
            debt_content_by_fid: dict[int, tuple[int, str]] = {}
            for ln in open_debts_blk.content.splitlines():
                dm = re.match(r"^- D-(\d+)\s+[^:]+:\s+(.+)$", ln.strip())
                if dm is None:
                    continue
                did = int(dm.group(1))
                fid = debt_fact_links.get(did)
                if fid is not None:
                    debt_content_by_fid[fid] = (did, dm.group(2).strip())
            if debt_content_by_fid:
                sf_blk = blocks[story_facts_idx]
                out_sf: list[str] = []
                sf_changed = False
                for ln in sf_blk.content.splitlines():
                    fm = re.match(r"^(- F-(\d+)\s+[^:]+:\s+)(.+)$", ln)
                    if fm is not None:
                        fid = int(fm.group(2))
                        if fid in debt_content_by_fid:
                            did, d_content = debt_content_by_fid[fid]
                            tail = fm.group(3)
                            if tail == d_content or tail.startswith(f"{d_content} — "):
                                rest_tail = tail[len(d_content) :]
                                out_sf.append(f"{fm.group(1)}(nội dung như D-{did}){rest_tail}")
                                ref_count += 1
                                sf_changed = True
                                continue
                    out_sf.append(ln)
                if sf_changed:
                    blocks = list(blocks)
                    blocks[story_facts_idx] = ContextBlock(
                        group=sf_blk.group,
                        stability=sf_blk.stability,
                        content="\n".join(out_sf),
                        droppable=sf_blk.droppable,
                        label=sf_blk.label,
                        status=sf_blk.status,
                        reason=sf_blk.reason,
                        meta=dict(sf_blk.meta),
                    )
        return blocks, ref_count

    if role == "plan_unit":
        main_blk = next(
            (b for b in blocks if b.group == "main_characters" and b.status != "dropped"),
            None,
        )
        char_list_idx = next(
            (i for i, b in enumerate(blocks) if b.group == "character_list" and b.status != "dropped"),
            None,
        )
        open_td_blk = next(
            (b for b in blocks if b.group == "open_threads_and_debts" and b.status != "dropped"),
            None,
        )
        act_plan_idx = next(
            (i for i, b in enumerate(blocks) if b.group == "author_act_plan" and b.status != "dropped"),
            None,
        )
        blocks_copy = list(blocks)
        if main_blk is not None and char_list_idx is not None:
            printed_main_cids = {
                int(m.group(1))
                for m in re.finditer(r"^- C-(\d+)\b", main_blk.content, flags=re.MULTILINE)
            }
            if printed_main_cids:
                cl_blk = blocks_copy[char_list_idx]
                out_cl: list[str] = []
                cl_changed = False
                for ln in cl_blk.content.splitlines():
                    cm = re.match(r"^(- C-(\d+)\s+[^(]+\([^)]+\)):\s+.+$", ln)
                    if cm is not None and int(cm.group(2)) in printed_main_cids:
                        out_cl.append(f"{cm.group(1)} — xem Nhân vật chính")
                        ref_count += 1
                        cl_changed = True
                        continue
                    out_cl.append(ln)
                if cl_changed:
                    blocks_copy[char_list_idx] = ContextBlock(
                        group=cl_blk.group,
                        stability=cl_blk.stability,
                        content="\n".join(out_cl),
                        droppable=cl_blk.droppable,
                        label=cl_blk.label,
                        status=cl_blk.status,
                        reason=cl_blk.reason,
                        meta=dict(cl_blk.meta),
                    )
        if open_td_blk is not None and act_plan_idx is not None:
            printed_dids = {
                int(m.group(1))
                for m in re.finditer(r"^- D-(\d+)\b", open_td_blk.content, flags=re.MULTILINE)
            }
            if printed_dids:
                ap_blk = blocks_copy[act_plan_idx]
                out_ap: list[str] = []
                ap_changed = False
                for ln in ap_blk.content.splitlines():
                    dm = re.match(
                        r"^(\s*-\s*)D-(\d+)\s+(.+?)\s+—\s+(đã giải một phần|chưa gieo|đã gieo)$",
                        ln,
                    )
                    if dm is not None and int(dm.group(2)) in printed_dids:
                        did = int(dm.group(2))
                        status_suffix = dm.group(4)
                        out_ap.append(
                            f"{dm.group(1)}D-{did} (xem Tuyến và nợ truyện đang mở) — {status_suffix}"
                        )
                        ref_count += 1
                        ap_changed = True
                        continue
                    out_ap.append(ln)
                if ap_changed:
                    blocks_copy[act_plan_idx] = ContextBlock(
                        group=ap_blk.group,
                        stability=ap_blk.stability,
                        content="\n".join(out_ap),
                        droppable=ap_blk.droppable,
                        label=ap_blk.label,
                        status=ap_blk.status,
                        reason=ap_blk.reason,
                        meta=dict(ap_blk.meta),
                    )
        return blocks_copy, ref_count

    if role == "consolidate":
        blocks_copy = list(blocks)
        seen_pairs: dict[tuple[int, int], int] = {}
        current_cid: int | None = None
        for idx, blk in enumerate(blocks_copy):
            if blk.group not in ("act_main_characters", "act_changed_support_characters"):
                continue
            if blk.status == "dropped":
                continue
            out_lines_c: list[str] = []
            c_changed = False
            for ln in blk.content.splitlines():
                ch_m = re.match(r"^- C-(\d+)\b", ln)
                if ch_m is not None:
                    current_cid = int(ch_m.group(1))
                    out_lines_c.append(ln)
                    continue
                pair_m = re.match(r"^(\s*Thẻ đôi với )C-(\d+)(\s+[^:]+):\s+.+$", ln)
                if pair_m is not None and current_cid is not None:
                    other_cid = int(pair_m.group(2))
                    canon = (min(current_cid, other_cid), max(current_cid, other_cid))
                    if canon in seen_pairs:
                        first_cid = seen_pairs[canon]
                        out_lines_c.append(
                            f"{pair_m.group(1)}C-{other_cid}{pair_m.group(3)}: (xem mục C-{first_cid} ở trên)"
                        )
                        ref_count += 1
                        c_changed = True
                        continue
                    seen_pairs[canon] = current_cid
                out_lines_c.append(ln)
            if c_changed:
                blocks_copy[idx] = ContextBlock(
                    group=blk.group,
                    stability=blk.stability,
                    content="\n".join(out_lines_c),
                    droppable=blk.droppable,
                    label=blk.label,
                    status=blk.status,
                    reason=blk.reason,
                    meta=dict(blk.meta),
                )
        return blocks_copy, ref_count

    return blocks, 0


def assemble_role_packet(
    role: str,
    blocks: list[ContextBlock],
    extra_log: dict[str, Any] | None = None,
) -> RolePacket:
    """Ráp danh sách ContextBlock theo thứ tự ổn định, sinh messages và packet_log."""
    spec = ROLE_PACKET_SPECS.get(role)
    if spec is None:
        from app.api import _tag_error

        raise _tag_error(ValueError(f"Vai không có trong bảng khai gói: '{role}'."), "er_app_file_broken")

    spec_groups = spec["groups"]
    order_index = {item["group"]: idx for idx, item in enumerate(spec_groups)}
    spec_by_group = {item["group"]: item for item in spec_groups}

    blocks_by_group: dict[str, list[ContextBlock]] = {}
    for blk in blocks:
        if blk.group not in order_index:
            from app.api import _tag_error

            raise _tag_error(
                ValueError(
                    f"Khối '{blk.group}' không nằm trong bảng khai của vai '{role}'."
                ),
                "er_app_file_broken",
            )
        blocks_by_group.setdefault(blk.group, []).append(blk)

    ordered_blocks: list[ContextBlock] = []
    logged_entries: list[dict[str, Any]] = []
    dropped_items: list[dict[str, Any]] = []

    for g_spec in spec_groups:
        g_name = g_spec["group"]
        g_label = g_spec["label"]
        g_blocks = blocks_by_group.get(g_name, [])
        if not g_blocks:
            if g_spec["required"]:
                reason = "nhóm bắt buộc rỗng"
                logged_entries.append(
                    {
                        "group": g_name,
                        "label": g_label,
                        "stability": g_spec["stability"],
                        "droppable": g_spec["droppable"],
                        "chars": 0,
                        "status": "dropped",
                        "reason": reason,
                    }
                )
                dropped_items.append(
                    {"group": g_name, "label": g_label, "reason": reason}
                )
            continue

        for blk in g_blocks:
            norm_content = _to_nfc(blk.content).strip() if blk.content else ""
            effective_status = blk.status
            effective_reason = blk.reason
            if not norm_content and effective_status != "dropped":
                effective_status = "dropped"
                effective_reason = (
                    blk.reason
                    or ("nhóm bắt buộc rỗng" if g_spec["required"] else "rỗng")
                )
            norm_blk = ContextBlock(
                group=blk.group,
                stability=str(spec_by_group[blk.group]["stability"]),
                content=norm_content if effective_status in ("sent", "trimmed") else "",
                droppable=bool(blk.droppable),
                label=blk.label or g_label,
                status=effective_status,
                reason=effective_reason,
                meta=dict(blk.meta),
            )
            ordered_blocks.append(norm_blk)
            logged_entries.append(
                {
                    "group": norm_blk.group,
                    "label": norm_blk.label,
                    "stability": norm_blk.stability,
                    "droppable": norm_blk.droppable,
                    "chars": norm_blk.chars,
                    "status": norm_blk.status,
                    "reason": norm_blk.reason,
                }
            )
            if norm_blk.status == "dropped":
                dropped_items.append(
                    {
                        "group": norm_blk.group,
                        "label": norm_blk.label,
                        "reason": norm_blk.reason,
                    }
                )
            elif norm_blk.status == "trimmed" and norm_blk.meta.get("dropped_items"):
                for d_item in norm_blk.meta["dropped_items"]:
                    dropped_items.append(d_item)

    system_parts = [
        b.content
        for b in ordered_blocks
        if b.group == "role_prompt" and b.status in ("sent", "trimmed") and b.content
    ]
    user_parts = [
        b.content
        for b in ordered_blocks
        if b.group != "role_prompt" and b.status in ("sent", "trimmed") and b.content
    ]
    system_content = "\n\n".join(system_parts)
    user_content = "\n\n".join(user_parts)

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_content},
        {"role": "user", "content": user_content},
    ]
    full_text = (
        f"{system_content}\n\n{user_content}"
        if system_content and user_content
        else (system_content or user_content)
    )

    extra = dict(extra_log or {})
    packet_log: dict[str, Any] = {
        "role": role,
        "message_count": len(messages),
        "system_chars": len(system_content),
        "user_chars": len(user_content),
        "total_sent_chars": len(system_content) + len(user_content),
        "blocks": logged_entries,
        "reference_count": int(extra.pop("reference_count", 0)),
        "dropped_items": dropped_items,
    }
    packet_log.update(extra)

    return RolePacket(
        role=role,
        blocks=ordered_blocks,
        messages=messages,
        text=full_text,
        packet_log=packet_log,
    )


validate_role_packet_specs()
