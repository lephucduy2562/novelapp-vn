"""Lệnh nạp một file JSON truyện mẫu vào cơ sở dữ liệu NovelApp-VN."""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any
import unicodedata

from app.pipeline import (
    apply_summary,
    check_summary,
    derive_after_save,
    normalize_quote,
)
from app.storage import (
    create_book,
    create_chapter,
    delete_book,
    open_database,
    purge_book,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    VALID_CALENDAR_KINDS,
    VALID_CULTURAL_SPHERES,
    VALID_DAY_CERTAINTIES,
    VALID_FORESHADOW_EVENT_ACTIONS,
    VALID_FORESHADOW_KINDS,
    VALID_FORESHADOW_STATUSES,
    VALID_FORESHADOW_WEIGHTS,
    VALID_GENDERS,
    VALID_GENERATIONS,
    VALID_KNOWLEDGE_HOWS,
    VALID_KNOWLEDGE_STATUSES,
    VALID_KNOWLEDGE_VIAS,
    VALID_NARRATIVE_POVS,
    VALID_PAYOFF_MODES,
    VALID_PLANT_MODES,
    VALID_PLOT_THREAD_LEVELS,
    VALID_PLOT_THREAD_STAKES,
    VALID_PLOT_THREAD_STATUSES,
    VALID_PLOT_UNIT_LEVELS,
    VALID_PLOT_UNIT_STATUSES,
    VALID_PRESENCE_MODES,
    VALID_STORY_EVENT_KINDS,
    VALID_TEMPORAL_ERAS,
    VALID_TIMES_OF_DAY,
    VALID_WORLD_RULE_MODES,
    close_character_goal,
    close_plot_unit,
    create_address_term,
    create_calendar_mark,
    create_character,
    create_character_goal,
    create_character_pair,
    create_event_link,
    create_fixed_fact,
    create_foreshadow,
    create_foreshadow_event,
    create_lore_entry,
    create_plot_thread,
    create_plot_unit,
    create_relation,
    create_state_row,
    create_story_event,
    create_story_fact,
    is_parallel_scene,
    open_plot_unit,
    refresh_story_event_status,
    set_character_knowledge,
    set_chapter_plot_unit,
    update_foreshadow,
    update_plot_thread,
    update_setting_profile,
    update_story_event,
)
from app.world.character_card import load_character_card_schema

_VALID_GOAL_STATUSES: frozenset[str] = frozenset(
    {"active", "achieved", "failed", "abandoned"}
)
_VALID_EVENT_LINK_TABLES: frozenset[str] = frozenset(
    {"character_goal", "plot_thread", "foreshadow", "story_fact"}
)

_ALLOWED_TOP_KEYS: frozenset[str] = frozenset(
    {
        "format_version",
        "calendar_note",
        "book",
        "setting_profile",
        "fixed_fact",
        "calendar_mark",
        "character",
        "lore_entry",
        "plot_unit",
        "plot_thread",
        "story_fact",
        "foreshadow",
        "foreshadow_event",
        "story_event",
        "character_knowledge",
        "event_link",
        "chapter",
        "state_row",
        "relation",
        "character_pair",
        "character_goal",
        "address_term",
    }
)
_ALLOWED_BOOK_KEYS: frozenset[str] = frozenset({"title", "description"})
_ALLOWED_SETTING_PROFILE_KEYS: frozenset[str] = frozenset(
    {
        "cultural_sphere",
        "temporal_era",
        "world_rule_mode",
        "narrative_pov",
        "pov_character",
        "calendar_kind",
        "calendar_start_date",
        "custom_year_start",
        "custom_year_template",
    }
)
_ALLOWED_FIXED_FACT_KEYS: frozenset[str] = frozenset({"content", "author_only"})
_ALLOWED_CALENDAR_MARK_KEYS: frozenset[str] = frozenset({"story_day", "label"})
_ALLOWED_CHARACTER_KEYS: frozenset[str] = frozenset(
    {
        "name",
        "aliases",
        "gender",
        "age",
        "generation",
        "tier",
        "core_json",
        "dialogue_color_slot",
        "now_text",
        "notes",
    }
)
_ALLOWED_LORE_ENTRY_KEYS: frozenset[str] = frozenset(
    {"title", "content", "parent_title", "always_include", "author_only"}
)
_ALLOWED_PLOT_UNIT_KEYS: frozenset[str] = frozenset(
    {
        "level",
        "title",
        "parent_title",
        "purpose",
        "start_state",
        "end_state",
        "turn",
        "planned_chapters",
        "stage_notes",
        "status",
        "summary",
        "consolidated",
        "cast",
    }
)
_ALLOWED_CAST_KEYS: frozenset[str] = frozenset({"focus", "may_appear", "absent"})
_ALLOWED_PLOT_THREAD_KEYS: frozenset[str] = frozenset(
    {
        "key",
        "title",
        "content",
        "status",
        "question",
        "level",
        "stakes",
        "opened_chapter_number",
        "closed_chapter_number",
        "last_progress_chapter_number",
    }
)
_ALLOWED_STORY_FACT_KEYS: frozenset[str] = frozenset(
    {
        "key",
        "label",
        "content",
        "is_secret",
        "author_only",
        "common_knowledge",
        "reader_knows_from_chapter_number",
        "parallel_reader_reveal",
    }
)
_ALLOWED_FORESHADOW_KEYS: frozenset[str] = frozenset(
    {
        "key",
        "label",
        "content",
        "kind",
        "weight",
        "long_running",
        "status",
        "payoff_plan",
        "holder_character",
        "planted_chapter_number",
        "resolved_chapter_number",
        "earliest_chapter_number",
        "after_plot_unit_title",
        "due_by_chapter_number",
        "story_fact_key",
        "key_terms",
        "remind_every",
        "nurture_min_plants",
        "nurture_min_chapters",
    }
)
_ALLOWED_FORESHADOW_EVENT_KEYS: frozenset[str] = frozenset(
    {"foreshadow_key", "chapter_number", "action", "quote", "plant_mode", "payoff_mode"}
)
_ALLOWED_TOP_STORY_EVENT_KEYS: frozenset[str] = frozenset(
    {
        "key",
        "story_day",
        "day_certainty",
        "time_of_day",
        "content",
        "participants",
        "hidden_witnesses",
        "importance",
        "pinned",
        "offstage",
        "foreshadow_key",
        "story_fact_key",
    }
)
_ALLOWED_CHARACTER_KNOWLEDGE_KEYS: frozenset[str] = frozenset(
    {
        "character",
        "story_fact_key",
        "status",
        "belief_text",
        "how",
        "via",
        "since_day",
        "source_story_event_key",
        "told_by_character",
    }
)
_ALLOWED_EVENT_LINK_KEYS: frozenset[str] = frozenset(
    {"story_event_key", "target_table", "target_key", "action"}
)
_ALLOWED_CHAPTER_KEYS: frozenset[str] = frozenset(
    {
        "number",
        "title",
        "plot_unit_title",
        "chapter_summary",
        "one_line",
        "hanging",
        "scene",
        "speaker",
    }
)
_ALLOWED_SCENE_KEYS: frozenset[str] = frozenset(
    {
        "text",
        "story_day",
        "is_flashback",
        "time_of_day",
        "location",
        "pov_character",
        "present",
        "summary",
        "story_event",
        "hard_fact",
    }
)
_ALLOWED_HARD_FACT_KEYS: frozenset[str] = frozenset({"kind", "content", "quote"})
_ALLOWED_PRESENT_KEYS: frozenset[str] = frozenset({"character", "mode"})
_ALLOWED_STORY_EVENT_KEYS: frozenset[str] = frozenset(
    {
        "key",
        "content",
        "participants",
        "remote_participants",
        "hidden_witnesses",
        "kind",
        "quote",
        "importance",
        "pinned",
    }
)
_ALLOWED_STATE_ROW_KEYS: frozenset[str] = frozenset(
    {
        "subject_character",
        "attr_key",
        "value",
        "quote",
        "valid_from_day",
        "valid_to_day",
        "from_chapter_number",
        "to_chapter_number",
        "pinned",
    }
)
_ALLOWED_RELATION_KEYS: frozenset[str] = frozenset(
    {
        "from_character",
        "to_character",
        "bond_role",
        "note",
        "valid_from_day",
        "valid_to_day",
        "from_chapter_number",
        "to_chapter_number",
    }
)
_ALLOWED_CHARACTER_PAIR_KEYS: frozenset[str] = frozenset(
    {
        "first_character",
        "second_character",
        "shared_history",
    }
)
_ALLOWED_CHARACTER_GOAL_KEYS: frozenset[str] = frozenset(
    {
        "character",
        "content",
        "status",
        "opened_chapter_number",
        "closed_chapter_number",
    }
)
_ALLOWED_ADDRESS_TERM_KEYS: frozenset[str] = frozenset(
    {
        "speaker_character",
        "listener_character",
        "self_term",
        "listener_term",
        "valid_from_day",
        "valid_to_day",
        "from_chapter_number",
        "to_chapter_number",
        "change_reason",
        "self_term_variants",
        "listener_term_variants",
        "usage_note",
    }
)


class _SeedError(ValueError):
    """Lỗi kiểm tra dữ liệu mẫu trước khi ghi vào cơ sở dữ liệu."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        super().__init__("\n".join(self.errors))


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _norm_name_cf(name: str) -> str:
    return _to_nfc(name).strip().casefold()


def _is_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _check_unknown_keys(
    obj: dict[str, Any],
    allowed: frozenset[str],
    prefix: str,
    errors: list[str],
) -> None:
    for key in obj:
        if key not in allowed:
            place = f"{prefix}.{key}" if prefix else str(key)
            errors.append(f"{place}: khóa lạ không được phép.")


def _check_optional_positive_int(
    value: Any,
    path: str,
    errors: list[str],
) -> int | None:
    if value is None:
        return None
    if not _is_int(value) or value < 1:
        errors.append(f"{path}: phải là số nguyên >= 1 hoặc null.")
        return None
    return int(value)


def _check_optional_int(
    value: Any,
    path: str,
    errors: list[str],
) -> int | None:
    if value is None:
        return None
    if not _is_int(value):
        errors.append(f"{path}: phải là số nguyên hoặc null.")
        return None
    return int(value)


def _check_flag_01(value: Any, path: str, errors: list[str]) -> int | None:
    if not _is_int(value) or value not in (0, 1):
        errors.append(f"{path}: chỉ nhận giá trị 0 hoặc 1.")
        return None
    return int(value)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _summary_sha256(summary: str | None) -> str:
    return hashlib.sha256(_to_nfc(str(summary or "")).encode("utf-8")).hexdigest()


def _is_blocking_s4_error(
    chap: dict[str, Any],
    err_message: str,
) -> bool:
    """Giữ chặn S4 khi < 400 ký tự chapter_summary hoặc < 2 sự kiện/cảnh; ngưỡng trên chỉ cảnh báo."""
    if "ít hơn" in err_message or "nên có 2–5 sự kiện" in err_message:
        for sc in chap.get("scene") or []:
            if isinstance(sc, dict) and isinstance(sc.get("story_event"), list) and len(sc["story_event"]) < 2:
                return True
        return False
    if "chapter_summary dài" in err_message:
        cs = chap.get("chapter_summary")
        if isinstance(cs, str) and len(_to_nfc(cs).strip()) < 400:
            return True
        return False
    return False


def _intervals_overlap(
    from_1: int | None,
    to_1: int | None,
    from_2: int | None,
    to_2: int | None,
) -> bool:
    cond_1 = from_1 is None or to_2 is None or from_1 < to_2
    cond_2 = from_2 is None or to_1 is None or from_2 < to_1
    return cond_1 and cond_2


def _has_scene_break_line(text: str) -> bool:
    return any(line.rstrip("\r").strip() == "***" for line in text.split("\n"))


def _validate_character_list(
    raw_characters: Any,
    schema: dict[str, Any],
    errors: list[str],
) -> dict[str, str]:
    char_temp_by_cf: dict[str, str] = {}
    if raw_characters is None:
        errors.append("character: thiếu danh sách nhân vật (cần ít nhất 1 nhân vật).")
        return char_temp_by_cf
    if not isinstance(raw_characters, list) or len(raw_characters) < 1:
        errors.append("character: phải là danh sách có ít nhất 1 nhân vật.")
        return char_temp_by_cf

    tiers_spec = schema["tiers"]
    field_keys_by_tier = {
        tier_key: {
            f["key"] for f in schema["fields"] if tier_key in f["tiers"]
        }
        for tier_key in ("main", "support")
    }
    field_keys_by_tier["extra"] = {"snapshot"}
    all_core_fields = {f["key"] for f in schema["fields"]} | {"snapshot"}
    used_color_slots: dict[int, int] = {}
    colored_count = 0

    for idx, raw_ch in enumerate(raw_characters):
        prefix = f"character[{idx}]"
        if not isinstance(raw_ch, dict):
            errors.append(f"{prefix}: phải là đối tượng JSON.")
            continue
        _check_unknown_keys(raw_ch, _ALLOWED_CHARACTER_KEYS, prefix, errors)

        raw_name = raw_ch.get("name")
        if not isinstance(raw_name, str) or not _to_nfc(raw_name).strip():
            errors.append(f"{prefix}.name: bắt buộc là chuỗi không rỗng.")
            norm_name = ""
            cf_name = ""
        else:
            norm_name = _to_nfc(raw_name).strip()
            if len(norm_name) > 100:
                errors.append(f"{prefix}.name: tối đa 100 ký tự.")
            cf_name = norm_name.casefold()
            if cf_name in char_temp_by_cf:
                errors.append(f"{prefix}.name: tên nhân vật '{norm_name}' bị trùng.")
            else:
                char_temp_by_cf[cf_name] = f"C-{idx + 1}"

        if "aliases" in raw_ch and raw_ch["aliases"] is not None:
            raw_aliases = raw_ch["aliases"]
            if not isinstance(raw_aliases, list):
                errors.append(f"{prefix}.aliases: phải là danh sách chuỗi.")
            else:
                if len(raw_aliases) > 20:
                    errors.append(f"{prefix}.aliases: tối đa 20 tên gọi khác.")
                seen_alias_cf: set[str] = {cf_name} if cf_name else set()
                for a_idx, raw_alias in enumerate(raw_aliases):
                    if not isinstance(raw_alias, str) or not _to_nfc(raw_alias).strip():
                        errors.append(
                            f"{prefix}.aliases[{a_idx}]: phải là chuỗi không rỗng."
                        )
                        continue
                    norm_alias = _to_nfc(raw_alias).strip()
                    if len(norm_alias) > 100:
                        errors.append(
                            f"{prefix}.aliases[{a_idx}]: tối đa 100 ký tự."
                        )
                    alias_cf = norm_alias.casefold()
                    if alias_cf in seen_alias_cf:
                        errors.append(
                            f"{prefix}.aliases[{a_idx}]: bị trùng tên '{norm_alias}'."
                        )
                    else:
                        seen_alias_cf.add(alias_cf)

        if "gender" in raw_ch and raw_ch["gender"] is not None:
            gender = raw_ch["gender"]
            if not isinstance(gender, str) or gender not in VALID_GENDERS:
                errors.append(f"{prefix}.gender: giá trị không hợp lệ '{gender}'.")

        if "age" in raw_ch and raw_ch["age"] is not None:
            age = raw_ch["age"]
            if not _is_int(age) or age < 0 or age > 10000:
                errors.append(f"{prefix}.age: phải là số nguyên từ 0 đến 10000.")

        if "generation" in raw_ch and raw_ch["generation"] is not None:
            gen = raw_ch["generation"]
            if not isinstance(gen, str) or gen not in VALID_GENERATIONS:
                errors.append(f"{prefix}.generation: giá trị không hợp lệ '{gen}'.")

        effective_tier = "support"
        if "tier" in raw_ch and raw_ch["tier"] is not None:
            raw_tier = raw_ch["tier"]
            if not isinstance(raw_tier, str):
                errors.append(f"{prefix}.tier: phải là chuỗi.")
                effective_tier = ""
            else:
                norm_tier = _to_nfc(raw_tier).strip()
                if norm_tier not in tiers_spec:
                    errors.append(f"{prefix}.tier: hạng không hợp lệ '{norm_tier}'.")
                    effective_tier = ""
                else:
                    effective_tier = norm_tier

        if "core_json" in raw_ch and raw_ch["core_json"] is not None:
            core_json = raw_ch["core_json"]
            if not isinstance(core_json, dict):
                errors.append(f"{prefix}.core_json: phải là đối tượng JSON.")
            else:
                allowed_tier_fields = field_keys_by_tier.get(effective_tier, set())
                for c_key, c_val in core_json.items():
                    if not isinstance(c_key, str):
                        errors.append(f"{prefix}.core_json: khóa phải là chuỗi.")
                        continue
                    norm_ck = _to_nfc(c_key).strip()
                    if norm_ck not in all_core_fields:
                        errors.append(
                            f"{prefix}.core_json.{norm_ck}: khóa lạ không thuộc thẻ nhân vật."
                        )
                    elif effective_tier in tiers_spec and norm_ck not in allowed_tier_fields:
                        errors.append(
                            f"{prefix}.core_json.{norm_ck}: khóa không được phép cho hạng '{effective_tier}'."
                        )
                    if not isinstance(c_val, str):
                        errors.append(
                            f"{prefix}.core_json.{norm_ck}: giá trị phải là chuỗi."
                        )

        if "dialogue_color_slot" in raw_ch and raw_ch["dialogue_color_slot"] is not None:
            slot = raw_ch["dialogue_color_slot"]
            if not _is_int(slot) or slot < 1 or slot > 8:
                errors.append(
                    f"{prefix}.dialogue_color_slot: phải là số nguyên từ 1 đến 8."
                )
            else:
                colored_count += 1
                if colored_count > 8:
                    errors.append(
                        f"{prefix}.dialogue_color_slot: sách chỉ được tối đa 8 nhân vật có màu lời thoại."
                    )
                if slot in used_color_slots:
                    errors.append(
                        f"{prefix}.dialogue_color_slot: ô màu {slot} trùng với character[{used_color_slots[slot]}]."
                    )
                else:
                    used_color_slots[slot] = idx

        if "now_text" in raw_ch and raw_ch["now_text"] is not None:
            now_val = raw_ch["now_text"]
            if not isinstance(now_val, str) or len(_to_nfc(now_val).strip()) > 800:
                errors.append(f"{prefix}.now_text: phải là chuỗi tối đa 800 ký tự.")

        if "notes" in raw_ch and raw_ch["notes"] is not None:
            if not isinstance(raw_ch["notes"], str):
                errors.append(f"{prefix}.notes: phải là chuỗi.")

    return char_temp_by_cf


def _validate_setting_profile(
    raw_sp: Any,
    char_temp_by_cf: dict[str, str],
    errors: list[str],
) -> None:
    if raw_sp is None:
        return
    if not isinstance(raw_sp, dict):
        errors.append("setting_profile: phải là đối tượng JSON.")
        return
    _check_unknown_keys(raw_sp, _ALLOWED_SETTING_PROFILE_KEYS, "setting_profile", errors)

    cultural_sphere = raw_sp.get("cultural_sphere")
    if cultural_sphere is not None and (
        not isinstance(cultural_sphere, str)
        or cultural_sphere not in VALID_CULTURAL_SPHERES
    ):
        errors.append(
            f"setting_profile.cultural_sphere: giá trị không hợp lệ '{cultural_sphere}'."
        )

    temporal_era = raw_sp.get("temporal_era")
    if temporal_era is not None and (
        not isinstance(temporal_era, str) or temporal_era not in VALID_TEMPORAL_ERAS
    ):
        errors.append(
            f"setting_profile.temporal_era: giá trị không hợp lệ '{temporal_era}'."
        )

    if cultural_sphere == "vn_indigenous" and temporal_era in {
        "ancient_mythic",
        "early_modern_transitional",
    }:
        errors.append(
            "setting_profile: văn hóa Việt Nam không đi với thời đại cổ đại hay cận đại."
        )

    world_rule_mode = raw_sp.get("world_rule_mode")
    if world_rule_mode is not None and (
        not isinstance(world_rule_mode, str)
        or world_rule_mode not in VALID_WORLD_RULE_MODES
    ):
        errors.append(
            f"setting_profile.world_rule_mode: giá trị không hợp lệ '{world_rule_mode}'."
        )

    if "narrative_pov" in raw_sp:
        pov_mode = raw_sp["narrative_pov"]
        if not isinstance(pov_mode, str) or pov_mode not in VALID_NARRATIVE_POVS:
            errors.append(
                f"setting_profile.narrative_pov: giá trị không hợp lệ '{pov_mode}'."
            )

    if "pov_character" in raw_sp and raw_sp["pov_character"] is not None:
        pov_char = raw_sp["pov_character"]
        if not isinstance(pov_char, str) or _norm_name_cf(pov_char) not in char_temp_by_cf:
            errors.append(
                f"setting_profile.pov_character: không thấy nhân vật '{pov_char}'."
            )

    cal_kind = raw_sp.get("calendar_kind", "none")
    if not isinstance(cal_kind, str) or cal_kind not in VALID_CALENDAR_KINDS:
        errors.append(
            f"setting_profile.calendar_kind: giá trị không hợp lệ '{cal_kind}'."
        )
    elif cal_kind == "solar":
        cal_start = raw_sp.get("calendar_start_date")
        if not isinstance(cal_start, str):
            errors.append(
                "setting_profile.calendar_start_date: bắt buộc dạng YYYY-MM-DD khi calendar_kind = 'solar'."
            )
        else:
            try:
                parsed_d = date.fromisoformat(cal_start)
                if parsed_d.year < 1 or parsed_d.year > 9999 or len(cal_start) != 10:
                    raise ValueError("year range")
            except ValueError:
                errors.append(
                    f"setting_profile.calendar_start_date: ngày không hợp lệ '{cal_start}'."
                )
        ys = raw_sp.get("custom_year_start")
        yt = raw_sp.get("custom_year_template")
        if (ys is None) != (yt is None):
            errors.append(
                "setting_profile: custom_year_start và custom_year_template phải cùng có hoặc cùng null."
            )
        elif ys is not None:
            if not _is_int(ys):
                errors.append("setting_profile.custom_year_start: phải là số nguyên.")
            if not isinstance(yt, str) or yt.count("{n}") != 1 or len(_to_nfc(yt).strip()) > 60:
                errors.append(
                    "setting_profile.custom_year_template: phải chứa đúng một '{n}', tối đa 60 ký tự."
                )


def _validate_fixed_facts_and_marks(data: dict[str, Any], errors: list[str]) -> None:
    for section, allowed in (
        ("fixed_fact", _ALLOWED_FIXED_FACT_KEYS),
        ("calendar_mark", _ALLOWED_CALENDAR_MARK_KEYS),
    ):
        rows = data.get(section)
        if rows is None:
            continue
        if not isinstance(rows, list):
            errors.append(f"{section}: phải là danh sách.")
            continue
        seen_days: set[int] = set()
        for idx, item in enumerate(rows):
            prefix = f"{section}[{idx}]"
            if not isinstance(item, dict):
                errors.append(f"{prefix}: phải là đối tượng JSON.")
                continue
            _check_unknown_keys(item, allowed, prefix, errors)
            text_key = "content" if section == "fixed_fact" else "label"
            text = item.get(text_key)
            if not isinstance(text, str) or not _to_nfc(text).strip():
                errors.append(f"{prefix}.{text_key}: bắt buộc là chuỗi không rỗng.")
            if section == "fixed_fact":
                if item.get("author_only") is not None:
                    _check_flag_01(item["author_only"], f"{prefix}.author_only", errors)
                continue
            day = item.get("story_day")
            if not _is_int(day):
                errors.append(f"{prefix}.story_day: bắt buộc là số nguyên.")
            elif day in seen_days:
                errors.append(f"{prefix}.story_day: trùng ngày {day}.")
            else:
                seen_days.add(day)


def _build_speakers_and_hard_facts(
    chap: dict[str, Any],
    char_ref_by_cf: dict[str, str],
) -> dict[str, Any]:
    """Đổi `speaker` (tên người nói theo thứ tự câu thoại, null = chưa rõ) và `hard_fact` sang khuôn biên niên."""
    return {
        "speakers": [
            {"dialogue_index": d_idx, "character": char_ref_by_cf.get(_norm_name_cf(name), name)}
            for d_idx, name in enumerate(chap.get("speaker") or [], start=1)
            if name is not None
        ],
        "hard_facts": [
            {
                "scene_index": s_idx,
                "kind": fact.get("kind"),
                "text": fact.get("content"),
                "quote": fact.get("quote"),
            }
            for s_idx, sc in enumerate(chap["scene"], start=1)
            for fact in sc.get("hard_fact") or []
        ],
    }


def _build_temp_summary_for_validation(
    chap: dict[str, Any],
    char_temp_by_cf: dict[str, str],
) -> tuple[dict[str, Any], str] | None:
    scenes = chap.get("scene")
    if not isinstance(scenes, list) or not scenes:
        return None
    if not isinstance(chap.get("chapter_summary"), str):
        return None
    if not isinstance(chap.get("one_line"), str):
        return None
    if not isinstance(chap.get("hanging"), str):
        return None

    sum_scenes: list[dict[str, Any]] = []
    sum_events: list[dict[str, Any]] = []
    scene_texts: list[str] = []
    speakers = chap.get("speaker") or []
    if not isinstance(speakers, list) or any(
        name is not None and not isinstance(name, str) for name in speakers
    ):
        return None

    for s_idx, sc in enumerate(scenes, start=1):
        if not isinstance(sc, dict):
            return None
        for req_s in ("text", "location", "time_of_day", "summary"):
            if not isinstance(sc.get(req_s), str):
                return None
        hard_facts = sc.get("hard_fact") or []
        if not isinstance(hard_facts, list) or any(not isinstance(x, dict) for x in hard_facts):
            return None
        present = sc.get("present")
        events = sc.get("story_event")
        if not isinstance(present, list) or not isinstance(events, list):
            return None
        if not _is_int(sc.get("story_day")):
            return None

        scene_texts.append(sc["text"])
        sum_present: list[dict[str, str]] = []
        for p_item in present:
            if not isinstance(p_item, dict):
                return None
            p_char = p_item.get("character")
            p_mode = p_item.get("mode")
            if not isinstance(p_char, str) or not isinstance(p_mode, str):
                return None
            mapped = char_temp_by_cf.get(_norm_name_cf(p_char), p_char)
            sum_present.append({"character": mapped, "mode": p_mode})

        sum_scenes.append(
            {
                "scene_index": s_idx,
                "location": sc["location"],
                "time_of_day": sc["time_of_day"],
                "time_expr": {
                    "text": f"Ngày {sc['story_day']}",
                    "anchor": "previous_scene",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": sum_present,
                "summary": sc["summary"],
            }
        )

        for ev in events:
            if not isinstance(ev, dict):
                return None
            for req_e in ("content", "kind", "quote"):
                if not isinstance(ev.get(req_e), str):
                    return None
            parts = ev.get("participants")
            if not isinstance(parts, list) or any(not isinstance(x, str) for x in parts):
                return None
            remote_parts = ev.get("remote_participants") or []
            if not isinstance(remote_parts, list) or any(not isinstance(x, str) for x in remote_parts):
                return None
            all_parts = [*parts, *remote_parts]
            sum_events.append(
                {
                    "scene_index": s_idx,
                    "content": ev["content"],
                    "participants": [
                        char_temp_by_cf.get(_norm_name_cf(x), x) for x in all_parts
                    ],
                    "kind": ev["kind"],
                    "quote": ev["quote"],
                }
            )

    summary_dict = {
        "scenes": sum_scenes,
        "events": sum_events,
        "chapter_summary": chap["chapter_summary"],
        "one_line": chap["one_line"],
        "new_names": [],
        "ends_at": {
            "location": scenes[-1]["location"],
            "hanging": chap["hanging"],
        },
        **_build_speakers_and_hard_facts(chap, char_temp_by_cf),
    }
    return summary_dict, "\n\n***\n\n".join(scene_texts)


def _validate_chapters(
    raw_chapters: Any,
    char_temp_by_cf: dict[str, str],
    pov_char_cf: str | None,
    act_titles_cf: set[str],
    seen_event_keys: set[str],
    errors: list[str],
    summary_warnings: list[str],
) -> None:
    if raw_chapters is None:
        errors.append("chapter: thiếu danh sách chương (cần ít nhất 1 chương).")
        return
    if not isinstance(raw_chapters, list) or len(raw_chapters) < 1:
        errors.append("chapter: phải là danh sách có ít nhất 1 chương.")
        return

    known_temp_ids = list(char_temp_by_cf.values())
    timeline_entries: list[tuple[int, int, str, int, int, bool]] = []

    for c_idx, raw_chap in enumerate(raw_chapters):
        c_prefix = f"chapter[{c_idx}]"
        if not isinstance(raw_chap, dict):
            errors.append(f"{c_prefix}: phải là đối tượng JSON.")
            continue
        _check_unknown_keys(raw_chap, _ALLOWED_CHAPTER_KEYS, c_prefix, errors)

        chap_num = raw_chap.get("number")
        expected_num = c_idx + 1
        if not _is_int(chap_num) or chap_num != expected_num:
            errors.append(
                f"{c_prefix}.number: phải bắt đầu từ 1 và tăng liên tiếp (đang chờ {expected_num})."
            )

        chap_title = raw_chap.get("title")
        if not isinstance(chap_title, str) or not _to_nfc(chap_title).strip():
            errors.append(f"{c_prefix}.title: bắt buộc là chuỗi không rỗng.")

        if "plot_unit_title" in raw_chap and raw_chap["plot_unit_title"] is not None:
            pu_title = raw_chap["plot_unit_title"]
            if not isinstance(pu_title, str) or _norm_name_cf(pu_title) not in act_titles_cf:
                errors.append(
                    f"{c_prefix}.plot_unit_title: không thấy hồi '{pu_title}' trong plot_unit."
                )

        for req_str in ("chapter_summary", "one_line", "hanging"):
            if req_str not in raw_chap or not isinstance(raw_chap[req_str], str):
                errors.append(f"{c_prefix}.{req_str}: bắt buộc là chuỗi.")

        raw_speakers = raw_chap.get("speaker")
        if raw_speakers is not None and (
            not isinstance(raw_speakers, list)
            or any(name is not None and not isinstance(name, str) for name in raw_speakers)
        ):
            errors.append(f"{c_prefix}.speaker: phải là danh sách tên nhân vật hoặc null.")

        raw_scenes = raw_chap.get("scene")
        if not isinstance(raw_scenes, list) or len(raw_scenes) < 1:
            errors.append(f"{c_prefix}.scene: phải là danh sách có ít nhất 1 cảnh.")
            continue

        chap_has_quote_error = False
        chap_has_missing_char_error = False

        for s_idx, raw_sc in enumerate(raw_scenes):
            s_prefix = f"{c_prefix}.scene[{s_idx}]"
            if not isinstance(raw_sc, dict):
                errors.append(f"{s_prefix}: phải là đối tượng JSON.")
                continue
            _check_unknown_keys(raw_sc, _ALLOWED_SCENE_KEYS, s_prefix, errors)

            sc_text = raw_sc.get("text")
            norm_sc_text_quote = ""
            if not isinstance(sc_text, str) or not _to_nfc(sc_text).strip():
                errors.append(f"{s_prefix}.text: bắt buộc là chuỗi không rỗng.")
            else:
                if _has_scene_break_line(sc_text):
                    errors.append(
                        f"{s_prefix}.text: không được chứa dòng chỉ có '***'."
                    )
                norm_sc_text_quote = normalize_quote(sc_text)

            sc_day = raw_sc.get("story_day")
            if not _is_int(sc_day) or sc_day < 1:
                errors.append(f"{s_prefix}.story_day: phải là số nguyên >= 1.")
                sc_day_val = None
            else:
                sc_day_val = int(sc_day)

            sc_fb_val = _check_flag_01(
                raw_sc.get("is_flashback"), f"{s_prefix}.is_flashback", errors
            )

            tod = raw_sc.get("time_of_day")
            if not isinstance(tod, str) or tod not in VALID_TIMES_OF_DAY:
                errors.append(
                    f"{s_prefix}.time_of_day: giá trị không hợp lệ '{tod}'."
                )

            if "location" not in raw_sc or not isinstance(raw_sc["location"], str):
                errors.append(f"{s_prefix}.location: bắt buộc là chuỗi.")

            if "summary" not in raw_sc or not isinstance(raw_sc["summary"], str):
                errors.append(f"{s_prefix}.summary: bắt buộc là chuỗi.")

            raw_hard_facts = raw_sc.get("hard_fact")
            if raw_hard_facts is not None and not isinstance(raw_hard_facts, list):
                errors.append(f"{s_prefix}.hard_fact: phải là danh sách.")
            else:
                for h_idx, raw_hf in enumerate(raw_hard_facts or []):
                    h_prefix = f"{s_prefix}.hard_fact[{h_idx}]"
                    if not isinstance(raw_hf, dict):
                        errors.append(f"{h_prefix}: phải là đối tượng JSON.")
                        continue
                    _check_unknown_keys(raw_hf, _ALLOWED_HARD_FACT_KEYS, h_prefix, errors)

            present_cfs: set[str] = set()
            raw_present = raw_sc.get("present")
            present_valid_list = False
            if not isinstance(raw_present, list) or len(raw_present) < 1:
                errors.append(
                    f"{s_prefix}.present: phải là danh sách có ít nhất 1 người."
                )
            else:
                present_valid_list = True
                for p_idx, raw_p in enumerate(raw_present):
                    p_prefix = f"{s_prefix}.present[{p_idx}]"
                    if not isinstance(raw_p, dict):
                        errors.append(f"{p_prefix}: phải là đối tượng JSON.")
                        continue
                    _check_unknown_keys(raw_p, _ALLOWED_PRESENT_KEYS, p_prefix, errors)

                    p_char = raw_p.get("character")
                    if not isinstance(p_char, str) or not _to_nfc(p_char).strip():
                        errors.append(
                            f"{p_prefix}.character: bắt buộc là tên nhân vật."
                        )
                    else:
                        p_cf = _norm_name_cf(p_char)
                        if p_cf not in char_temp_by_cf:
                            errors.append(
                                f"{p_prefix}.character: không thấy nhân vật '{p_char}'."
                            )
                            chap_has_missing_char_error = True
                        else:
                            present_cfs.add(p_cf)

                    p_mode = raw_p.get("mode")
                    if not isinstance(p_mode, str) or p_mode not in VALID_PRESENCE_MODES:
                        errors.append(
                            f"{p_prefix}.mode: phải là active, silent hoặc overheard (đang có '{p_mode}')."
                        )

            pov_cf: str | None = None
            if "pov_character" in raw_sc and raw_sc["pov_character"] is not None:
                sc_pov = raw_sc["pov_character"]
                if not isinstance(sc_pov, str) or not _to_nfc(sc_pov).strip():
                    errors.append(
                        f"{s_prefix}.pov_character: phải là tên nhân vật hoặc null."
                    )
                else:
                    pov_cf = _norm_name_cf(sc_pov)
                    if pov_cf not in char_temp_by_cf:
                        errors.append(
                            f"{s_prefix}.pov_character: không thấy nhân vật '{sc_pov}'."
                        )
                    elif present_valid_list and pov_cf not in present_cfs:
                        errors.append(
                            f"{s_prefix}.pov_character: '{sc_pov}' phải có trong present của cảnh."
                        )

            is_parallel = bool(
                pov_char_cf
                and pov_cf
                and pov_cf != pov_char_cf
                and pov_char_cf not in present_cfs
            )
            if sc_day_val is not None and sc_fb_val is not None:
                sort_chap = int(chap_num) if _is_int(chap_num) else expected_num
                timeline_entries.append(
                    (sort_chap, s_idx, s_prefix, sc_day_val, sc_fb_val, is_parallel)
                )

            raw_events = raw_sc.get("story_event")
            if not isinstance(raw_events, list):
                errors.append(
                    f"{s_prefix}.story_event: bắt buộc là danh sách (2–5 sự kiện)."
                )
            else:
                if len(raw_events) == 0:
                    errors.append(
                        f"{s_prefix}.story_event: không được rỗng (cần 2–5 sự kiện)."
                    )
                for e_idx, raw_ev in enumerate(raw_events):
                    e_prefix = f"{s_prefix}.story_event[{e_idx}]"
                    if not isinstance(raw_ev, dict):
                        errors.append(f"{e_prefix}: phải là đối tượng JSON.")
                        continue
                    _check_unknown_keys(
                        raw_ev, _ALLOWED_STORY_EVENT_KEYS, e_prefix, errors
                    )

                    if "key" in raw_ev and raw_ev["key"] is not None:
                        ev_key = raw_ev["key"]
                        if not isinstance(ev_key, str) or not _to_nfc(ev_key).strip():
                            errors.append(f"{e_prefix}.key: phải là chuỗi không rỗng.")
                        else:
                            norm_key = _to_nfc(ev_key).strip()
                            if norm_key in seen_event_keys:
                                errors.append(f"{e_prefix}.key: trùng khóa '{norm_key}'.")
                            else:
                                seen_event_keys.add(norm_key)

                    ev_content = raw_ev.get("content")
                    if not isinstance(ev_content, str) or not _to_nfc(ev_content).strip():
                        errors.append(
                            f"{e_prefix}.content: bắt buộc là chuỗi không rỗng."
                        )

                    part_cfs: set[str] = set()
                    raw_parts = raw_ev.get("participants")
                    if not isinstance(raw_parts, list):
                        errors.append(
                            f"{e_prefix}.participants: bắt buộc là danh sách tên nhân vật."
                        )
                    else:
                        for pt_idx, raw_pt in enumerate(raw_parts):
                            if not isinstance(raw_pt, str) or not _to_nfc(raw_pt).strip():
                                errors.append(
                                    f"{e_prefix}.participants[{pt_idx}]: phải là chuỗi tên nhân vật."
                                )
                                continue
                            pt_cf = _norm_name_cf(raw_pt)
                            if pt_cf not in char_temp_by_cf:
                                errors.append(
                                    f"{e_prefix}.participants[{pt_idx}]: không thấy nhân vật '{raw_pt}'."
                                )
                                chap_has_missing_char_error = True
                            elif present_valid_list and pt_cf not in present_cfs:
                                errors.append(
                                    f"{e_prefix}.participants[{pt_idx}]: '{raw_pt}' không có trong present của cảnh."
                                )
                            else:
                                part_cfs.add(pt_cf)

                    if "remote_participants" in raw_ev and raw_ev["remote_participants"] is not None:
                        raw_remote = raw_ev["remote_participants"]
                        if not isinstance(raw_remote, list):
                            errors.append(
                                f"{e_prefix}.remote_participants: phải là danh sách tên nhân vật."
                            )
                        else:
                            for r_idx, raw_r in enumerate(raw_remote):
                                if not isinstance(raw_r, str) or not _to_nfc(raw_r).strip():
                                    errors.append(
                                        f"{e_prefix}.remote_participants[{r_idx}]: phải là chuỗi tên nhân vật."
                                    )
                                    continue
                                r_cf = _norm_name_cf(raw_r)
                                if r_cf not in char_temp_by_cf:
                                    errors.append(
                                        f"{e_prefix}.remote_participants[{r_idx}]: không thấy nhân vật '{raw_r}'."
                                    )
                                    chap_has_missing_char_error = True
                                elif r_cf in part_cfs:
                                    errors.append(
                                        f"{e_prefix}.remote_participants[{r_idx}]: '{raw_r}' trùng với participants."
                                    )
                                else:
                                    part_cfs.add(r_cf)

                    if "hidden_witnesses" in raw_ev and raw_ev["hidden_witnesses"] is not None:
                        raw_hw = raw_ev["hidden_witnesses"]
                        if not isinstance(raw_hw, list):
                            errors.append(
                                f"{e_prefix}.hidden_witnesses: phải là danh sách tên nhân vật."
                            )
                        else:
                            for h_idx, raw_h in enumerate(raw_hw):
                                if not isinstance(raw_h, str) or not _to_nfc(raw_h).strip():
                                    errors.append(
                                        f"{e_prefix}.hidden_witnesses[{h_idx}]: phải là chuỗi tên nhân vật."
                                    )
                                    continue
                                h_cf = _norm_name_cf(raw_h)
                                if h_cf not in char_temp_by_cf:
                                    errors.append(
                                        f"{e_prefix}.hidden_witnesses[{h_idx}]: không thấy nhân vật '{raw_h}'."
                                    )
                                    chap_has_missing_char_error = True
                                elif h_cf in part_cfs:
                                    errors.append(
                                        f"{e_prefix}.hidden_witnesses[{h_idx}]: '{raw_h}' không được trùng với người tham gia."
                                    )

                    ev_kind = raw_ev.get("kind")
                    if not isinstance(ev_kind, str) or ev_kind not in VALID_STORY_EVENT_KINDS:
                        errors.append(
                            f"{e_prefix}.kind: giá trị không hợp lệ '{ev_kind}'."
                        )

                    ev_quote = raw_ev.get("quote")
                    if not isinstance(ev_quote, str) or not _to_nfc(ev_quote).strip():
                        errors.append(
                            f"{e_prefix}.quote: bắt buộc là chuỗi không rỗng."
                        )
                        chap_has_quote_error = True
                    elif norm_sc_text_quote:
                        norm_q = normalize_quote(ev_quote)
                        if not norm_q or norm_q not in norm_sc_text_quote:
                            errors.append(
                                f"{e_prefix}.quote: không thấy trong chữ của cảnh."
                            )
                            chap_has_quote_error = True

                    if "importance" in raw_ev and raw_ev["importance"] is not None:
                        imp = raw_ev["importance"]
                        if not _is_int(imp) or imp not in (1, 2, 3):
                            errors.append(
                                f"{e_prefix}.importance: phải là 1, 2 hoặc 3."
                            )

                    if "pinned" in raw_ev and raw_ev["pinned"] is not None:
                        _check_flag_01(raw_ev["pinned"], f"{e_prefix}.pinned", errors)

        built = _build_temp_summary_for_validation(raw_chap, char_temp_by_cf)
        if built is not None:
            summary_dict, body_text = built
            sum_errs = check_summary(summary_dict, body_text, known_temp_ids)
            for err in sum_errs:
                code = err.get("code")
                if code == "S2" and chap_has_quote_error:
                    continue
                if code == "S3" and chap_has_missing_char_error:
                    continue
                if code == "S4" and not _is_blocking_s4_error(raw_chap, err["message"]):
                    summary_warnings.append(f"{c_prefix}: {err['message']}")
                    continue
                errors.append(f"{c_prefix}: {err['message']}")

    timeline_entries.sort(key=lambda item: (item[0], item[1]))
    last_regular_day: int | None = None
    for _, _, s_prefix, sc_day_val, sc_fb_val, is_parallel in timeline_entries:
        if sc_fb_val == 0 and not is_parallel:
            if last_regular_day is not None and sc_day_val < last_regular_day:
                errors.append(
                    f"{s_prefix}.story_day: ngày cảnh thường ({sc_day_val}) giảm so với cảnh trước ({last_regular_day})."
                )
            last_regular_day = sc_day_val
        elif sc_fb_val == 1:
            if last_regular_day is not None and sc_day_val >= last_regular_day:
                errors.append(
                    f"{s_prefix}.story_day: ngày cảnh hồi tưởng ({sc_day_val}) phải nhỏ hơn ngày cảnh thường gần nhất ({last_regular_day})."
                )


def _validate_ledger_sections(
    data: dict[str, Any],
    char_temp_by_cf: dict[str, str],
    schema: dict[str, Any],
    errors: list[str],
) -> None:
    valid_attrs = set(schema["state"]["attrs"].keys())

    # state_row
    if "state_row" in data and data["state_row"] is not None:
        rows = data["state_row"]
        if not isinstance(rows, list):
            errors.append("state_row: phải là danh sách.")
        else:
            for idx, item in enumerate(rows):
                prefix = f"state_row[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_STATE_ROW_KEYS, prefix, errors)

                subj = item.get("subject_character")
                if not isinstance(subj, str) or _norm_name_cf(subj) not in char_temp_by_cf:
                    errors.append(
                        f"{prefix}.subject_character: không thấy nhân vật '{subj}'."
                    )

                attr_key = item.get("attr_key")
                if not isinstance(attr_key, str) or _to_nfc(attr_key).strip() not in valid_attrs:
                    errors.append(
                        f"{prefix}.attr_key: loại trạng thái không hợp lệ '{attr_key}'."
                    )

                val = item.get("value")
                if not isinstance(val, str) or not _to_nfc(val).strip():
                    errors.append(f"{prefix}.value: bắt buộc là chuỗi không rỗng.")

                _check_optional_int(
                    item.get("valid_from_day"), f"{prefix}.valid_from_day", errors
                )
                _check_optional_int(
                    item.get("valid_to_day"), f"{prefix}.valid_to_day", errors
                )
                if "quote" in item and item["quote"] is not None and not isinstance(item["quote"], str):
                    errors.append(f"{prefix}.quote: phải là chuỗi.")
                _check_optional_positive_int(
                    item.get("from_chapter_number"),
                    f"{prefix}.from_chapter_number",
                    errors,
                )
                _check_optional_positive_int(
                    item.get("to_chapter_number"),
                    f"{prefix}.to_chapter_number",
                    errors,
                )
                if "pinned" in item and item["pinned"] is not None:
                    _check_flag_01(item["pinned"], f"{prefix}.pinned", errors)

    # relation
    if "relation" in data and data["relation"] is not None:
        rows = data["relation"]
        if not isinstance(rows, list):
            errors.append("relation: phải là danh sách.")
        else:
            for idx, item in enumerate(rows):
                prefix = f"relation[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_RELATION_KEYS, prefix, errors)

                from_ch = item.get("from_character")
                to_ch = item.get("to_character")
                from_ok = isinstance(from_ch, str) and _norm_name_cf(from_ch) in char_temp_by_cf
                to_ok = isinstance(to_ch, str) and _norm_name_cf(to_ch) in char_temp_by_cf
                if not from_ok:
                    errors.append(
                        f"{prefix}.from_character: không thấy nhân vật '{from_ch}'."
                    )
                if not to_ok:
                    errors.append(
                        f"{prefix}.to_character: không thấy nhân vật '{to_ch}'."
                    )
                if from_ok and to_ok and _norm_name_cf(from_ch) == _norm_name_cf(to_ch):
                    errors.append(
                        f"{prefix}: from_character và to_character phải là hai nhân vật khác nhau."
                    )

                if "bond_role" in item and item["bond_role"] is not None and not isinstance(item["bond_role"], str):
                    errors.append(f"{prefix}.bond_role: phải là chuỗi.")

                if "note" in item and item["note"] is not None and not isinstance(item["note"], str):
                    errors.append(f"{prefix}.note: phải là chuỗi.")

                _check_optional_int(
                    item.get("valid_from_day"), f"{prefix}.valid_from_day", errors
                )
                _check_optional_int(
                    item.get("valid_to_day"), f"{prefix}.valid_to_day", errors
                )
                if "quote" in item and item["quote"] is not None and not isinstance(item["quote"], str):
                    errors.append(f"{prefix}.quote: phải là chuỗi.")
                _check_optional_positive_int(
                    item.get("from_chapter_number"),
                    f"{prefix}.from_chapter_number",
                    errors,
                )
                _check_optional_positive_int(
                    item.get("to_chapter_number"),
                    f"{prefix}.to_chapter_number",
                    errors,
                )

    # character_pair
    if "character_pair" in data and data["character_pair"] is not None:
        rows = data["character_pair"]
        if not isinstance(rows, list):
            errors.append("character_pair: phải là danh sách.")
        else:
            seen_pair_keys: set[tuple[str, str]] = set()
            for idx, item in enumerate(rows):
                prefix = f"character_pair[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_CHARACTER_PAIR_KEYS, prefix, errors)

                first_name = item.get("first_character")
                second_name = item.get("second_character")
                first_ok = isinstance(first_name, str) and _norm_name_cf(first_name) in char_temp_by_cf
                second_ok = isinstance(second_name, str) and _norm_name_cf(second_name) in char_temp_by_cf
                if not first_ok:
                    errors.append(f"{prefix}.first_character: không thấy nhân vật '{first_name}'.")
                if not second_ok:
                    errors.append(f"{prefix}.second_character: không thấy nhân vật '{second_name}'.")
                if first_ok and second_ok:
                    cf1 = _norm_name_cf(first_name)
                    cf2 = _norm_name_cf(second_name)
                    if cf1 == cf2:
                        errors.append(f"{prefix}: hai nhân vật trong thẻ đôi phải khác nhau.")
                    else:
                        canon_key = (min(cf1, cf2), max(cf1, cf2))
                        if canon_key in seen_pair_keys:
                            errors.append(f"{prefix}: trùng cặp thẻ đôi '{first_name} — {second_name}'.")
                        else:
                            seen_pair_keys.add(canon_key)
                if "shared_history" in item and item["shared_history"] is not None and not isinstance(item["shared_history"], str):
                    errors.append(f"{prefix}.shared_history: phải là chuỗi.")

    # character_goal
    if "character_goal" in data and data["character_goal"] is not None:
        rows = data["character_goal"]
        if not isinstance(rows, list):
            errors.append("character_goal: phải là danh sách.")
        else:
            for idx, item in enumerate(rows):
                prefix = f"character_goal[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_CHARACTER_GOAL_KEYS, prefix, errors)

                ch_name = item.get("character")
                if not isinstance(ch_name, str) or _norm_name_cf(ch_name) not in char_temp_by_cf:
                    errors.append(
                        f"{prefix}.character: không thấy nhân vật '{ch_name}'."
                    )

                content = item.get("content")
                if not isinstance(content, str) or not _to_nfc(content).strip():
                    errors.append(f"{prefix}.content: bắt buộc là chuỗi không rỗng.")

                if "status" in item and item["status"] is not None:
                    status = item["status"]
                    if not isinstance(status, str) or _to_nfc(status).strip() not in _VALID_GOAL_STATUSES:
                        errors.append(
                            f"{prefix}.status: trạng thái không hợp lệ '{status}'."
                        )

                _check_optional_positive_int(
                    item.get("opened_chapter_number"),
                    f"{prefix}.opened_chapter_number",
                    errors,
                )
                _check_optional_positive_int(
                    item.get("closed_chapter_number"),
                    f"{prefix}.closed_chapter_number",
                    errors,
                )

    # address_term
    if "address_term" in data and data["address_term"] is not None:
        rows = data["address_term"]
        if not isinstance(rows, list):
            errors.append("address_term: phải là danh sách.")
        else:
            seen_intervals: dict[tuple[str, str], list[tuple[int | None, int | None]]] = {}
            for idx, item in enumerate(rows):
                prefix = f"address_term[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_ADDRESS_TERM_KEYS, prefix, errors)

                sp_name = item.get("speaker_character")
                ls_name = item.get("listener_character")
                sp_ok = isinstance(sp_name, str) and _norm_name_cf(sp_name) in char_temp_by_cf
                ls_ok = isinstance(ls_name, str) and _norm_name_cf(ls_name) in char_temp_by_cf
                if not sp_ok:
                    errors.append(
                        f"{prefix}.speaker_character: không thấy nhân vật '{sp_name}'."
                    )
                if not ls_ok:
                    errors.append(
                        f"{prefix}.listener_character: không thấy nhân vật '{ls_name}'."
                    )
                if sp_ok and ls_ok and _norm_name_cf(sp_name) == _norm_name_cf(ls_name):
                    errors.append(
                        f"{prefix}: người nói và người nghe phải là hai nhân vật khác nhau."
                    )

                self_term = item.get("self_term")
                norm_self = ""
                if not isinstance(self_term, str) or not _to_nfc(self_term).strip():
                    errors.append(f"{prefix}.self_term: bắt buộc là chuỗi không rỗng.")
                else:
                    norm_self = _to_nfc(self_term).strip()
                    if len(norm_self) > 30:
                        errors.append(f"{prefix}.self_term: tối đa 30 ký tự.")

                listener_term = item.get("listener_term")
                norm_listener = ""
                if not isinstance(listener_term, str) or not _to_nfc(listener_term).strip():
                    errors.append(
                        f"{prefix}.listener_term: bắt buộc là chuỗi không rỗng."
                    )
                else:
                    norm_listener = _to_nfc(listener_term).strip()
                    if len(norm_listener) > 30:
                        errors.append(f"{prefix}.listener_term: tối đa 30 ký tự.")

                v_from = _check_optional_int(
                    item.get("valid_from_day"), f"{prefix}.valid_from_day", errors
                )
                v_to = _check_optional_int(
                    item.get("valid_to_day"), f"{prefix}.valid_to_day", errors
                )
                if v_from is not None and v_to is not None and v_to <= v_from:
                    errors.append(
                        f"{prefix}.valid_to_day: ngày kết thúc phải sau ngày bắt đầu."
                    )

                if sp_ok and ls_ok:
                    pair_key = (_norm_name_cf(sp_name), _norm_name_cf(ls_name))
                    existing_list = seen_intervals.setdefault(pair_key, [])
                    if any(
                        _intervals_overlap(v_from, v_to, o_from, o_to)
                        for o_from, o_to in existing_list
                    ):
                        errors.append(
                            f"{prefix}: trùng khoảng ngày với hàng xưng hô cùng cặp và cùng chiều."
                        )
                    else:
                        existing_list.append((v_from, v_to))

                _check_optional_positive_int(
                    item.get("from_chapter_number"),
                    f"{prefix}.from_chapter_number",
                    errors,
                )
                _check_optional_positive_int(
                    item.get("to_chapter_number"),
                    f"{prefix}.to_chapter_number",
                    errors,
                )

                if "change_reason" in item and item["change_reason"] is not None:
                    cr = item["change_reason"]
                    if not isinstance(cr, str) or len(_to_nfc(cr).strip()) > 200:
                        errors.append(
                            f"{prefix}.change_reason: phải là chuỗi tối đa 200 ký tự."
                        )

                if "usage_note" in item and item["usage_note"] is not None:
                    un = item["usage_note"]
                    if not isinstance(un, str) or len(_to_nfc(un).strip()) > 400:
                        errors.append(
                            f"{prefix}.usage_note: phải là chuỗi tối đa 400 ký tự."
                        )

                for var_key, base_norm in (
                    ("self_term_variants", norm_self),
                    ("listener_term_variants", norm_listener),
                ):
                    if var_key in item and item[var_key] is not None:
                        variants = item[var_key]
                        if not isinstance(variants, list):
                            errors.append(f"{prefix}.{var_key}: phải là danh sách.")
                            continue
                        if len(variants) > 10:
                            errors.append(f"{prefix}.{var_key}: tối đa 10 cách khác.")
                        seen_var_cf: set[str] = (
                            {base_norm.casefold()} if base_norm else set()
                        )
                        for v_idx, v_item in enumerate(variants):
                            if not isinstance(v_item, str) or not _to_nfc(v_item).strip():
                                errors.append(
                                    f"{prefix}.{var_key}[{v_idx}]: phải là chuỗi không rỗng."
                                )
                                continue
                            norm_v = _to_nfc(v_item).strip()
                            if len(norm_v) > 30:
                                errors.append(
                                    f"{prefix}.{var_key}[{v_idx}]: tối đa 30 ký tự."
                                )
                            v_cf = norm_v.casefold()
                            if v_cf in seen_var_cf:
                                errors.append(
                                    f"{prefix}.{var_key}[{v_idx}]: bị trùng '{norm_v}'."
                                )
                            else:
                                seen_var_cf.add(v_cf)


def _validate_gd7_sections(
    data: dict[str, Any],
    char_temp_by_cf: dict[str, str],
    seen_event_keys: set[str],
    errors: list[str],
) -> tuple[set[str], set[str], set[str], set[str]]:
    """Kiểm tra các mục GĐ7 tùy chọn và trả về tập khóa/tiêu đề hợp lệ để đối chiếu chéo."""
    act_titles_cf: set[str] = set()
    arc_titles_cf: set[str] = set()
    thread_keys: set[str] = set()
    fact_keys: set[str] = set()
    debt_keys: set[str] = set()

    # lore_entry
    if "lore_entry" in data and data["lore_entry"] is not None:
        rows = data["lore_entry"]
        if not isinstance(rows, list):
            errors.append("lore_entry: phải là danh sách.")
        else:
            seen_lore_cf: set[str] = set()
            for idx, item in enumerate(rows):
                prefix = f"lore_entry[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_LORE_ENTRY_KEYS, prefix, errors)
                title = item.get("title")
                if not isinstance(title, str) or not _to_nfc(title).strip():
                    errors.append(f"{prefix}.title: bắt buộc là chuỗi không rỗng.")
                else:
                    seen_lore_cf.add(_norm_name_cf(title))
                content = item.get("content")
                if not isinstance(content, str):
                    errors.append(f"{prefix}.content: bắt buộc là chuỗi.")
                if "parent_title" in item and item["parent_title"] is not None:
                    pt = item["parent_title"]
                    if not isinstance(pt, str) or _norm_name_cf(pt) not in seen_lore_cf:
                        errors.append(
                            f"{prefix}.parent_title: phải là tiêu đề mục cha đã khai trước đó."
                        )
                if "always_include" in item and item["always_include"] is not None:
                    _check_flag_01(item["always_include"], f"{prefix}.always_include", errors)
                if "author_only" in item and item["author_only"] is not None:
                    _check_flag_01(item["author_only"], f"{prefix}.author_only", errors)

    # plot_unit
    if "plot_unit" in data and data["plot_unit"] is not None:
        rows = data["plot_unit"]
        if not isinstance(rows, list):
            errors.append("plot_unit: phải là danh sách.")
        else:
            for idx, item in enumerate(rows):
                prefix = f"plot_unit[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_PLOT_UNIT_KEYS, prefix, errors)
                lvl = item.get("level")
                if not isinstance(lvl, str) or lvl not in VALID_PLOT_UNIT_LEVELS:
                    errors.append(f"{prefix}.level: phải là 'arc' hoặc 'act'.")
                title = item.get("title")
                if not isinstance(title, str) or not _to_nfc(title).strip():
                    errors.append(f"{prefix}.title: bắt buộc là chuỗi không rỗng.")
                else:
                    t_cf = _norm_name_cf(title)
                    if lvl == "arc":
                        arc_titles_cf.add(t_cf)
                    elif lvl == "act":
                        act_titles_cf.add(t_cf)
                if "parent_title" in item and item["parent_title"] is not None:
                    pt = item["parent_title"]
                    if not isinstance(pt, str) or _norm_name_cf(pt) not in arc_titles_cf:
                        errors.append(
                            f"{prefix}.parent_title: phải là tiêu đề arc đã khai trước đó."
                        )
                if "status" in item and item["status"] is not None:
                    st = item["status"]
                    if not isinstance(st, str) or st not in VALID_PLOT_UNIT_STATUSES:
                        errors.append(f"{prefix}.status: giá trị không hợp lệ '{st}'.")
                if "planned_chapters" in item and item["planned_chapters"] is not None:
                    _check_optional_positive_int(
                        item["planned_chapters"], f"{prefix}.planned_chapters", errors
                    )
                if "consolidated" in item and item["consolidated"] is not None:
                    _check_flag_01(item["consolidated"], f"{prefix}.consolidated", errors)
                if "cast" in item and item["cast"] is not None:
                    cast = item["cast"]
                    if lvl != "act" or not isinstance(cast, dict) or set(cast) != _ALLOWED_CAST_KEYS:
                        errors.append(
                            f"{prefix}.cast: chỉ đặt ở hồi, đủ ba khóa focus, may_appear, absent."
                        )
                    else:
                        for role_key, names in cast.items():
                            if not isinstance(names, list) or any(
                                not isinstance(name, str) or _norm_name_cf(name) not in char_temp_by_cf
                                for name in names
                            ):
                                errors.append(
                                    f"{prefix}.cast.{role_key}: phải là danh sách tên nhân vật đã khai."
                                )

    # plot_thread
    if "plot_thread" in data and data["plot_thread"] is not None:
        rows = data["plot_thread"]
        if not isinstance(rows, list):
            errors.append("plot_thread: phải là danh sách.")
        else:
            for idx, item in enumerate(rows):
                prefix = f"plot_thread[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_PLOT_THREAD_KEYS, prefix, errors)
                key = item.get("key")
                if key is not None:
                    if not isinstance(key, str) or not _to_nfc(key).strip():
                        errors.append(f"{prefix}.key: phải là chuỗi không rỗng.")
                    else:
                        thread_keys.add(_to_nfc(key).strip())
                title = item.get("title")
                if not isinstance(title, str) or not _to_nfc(title).strip():
                    errors.append(f"{prefix}.title: bắt buộc là chuỗi không rỗng.")
                if "status" in item and item["status"] is not None:
                    if item["status"] not in VALID_PLOT_THREAD_STATUSES:
                        errors.append(f"{prefix}.status: giá trị không hợp lệ.")
                if "level" in item and item["level"] is not None:
                    if item["level"] not in VALID_PLOT_THREAD_LEVELS:
                        errors.append(f"{prefix}.level: giá trị không hợp lệ.")
                if "stakes" in item and item["stakes"] is not None:
                    if item["stakes"] not in VALID_PLOT_THREAD_STAKES:
                        errors.append(f"{prefix}.stakes: giá trị không hợp lệ.")
                for ch_k in (
                    "opened_chapter_number",
                    "closed_chapter_number",
                    "last_progress_chapter_number",
                ):
                    if ch_k in item:
                        _check_optional_positive_int(item.get(ch_k), f"{prefix}.{ch_k}", errors)

    # story_fact
    if "story_fact" in data and data["story_fact"] is not None:
        rows = data["story_fact"]
        if not isinstance(rows, list):
            errors.append("story_fact: phải là danh sách.")
        else:
            for idx, item in enumerate(rows):
                prefix = f"story_fact[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_STORY_FACT_KEYS, prefix, errors)
                key = item.get("key")
                if not isinstance(key, str) or not _to_nfc(key).strip():
                    errors.append(f"{prefix}.key: bắt buộc là chuỗi không rỗng.")
                else:
                    fact_keys.add(_to_nfc(key).strip())
                for s_k in ("label", "content"):
                    if not isinstance(item.get(s_k), str) or not _to_nfc(item[s_k]).strip():
                        errors.append(f"{prefix}.{s_k}: bắt buộc là chuỗi không rỗng.")
                for f_k in ("is_secret", "author_only", "common_knowledge", "parallel_reader_reveal"):
                    if f_k in item and item[f_k] is not None:
                        _check_flag_01(item[f_k], f"{prefix}.{f_k}", errors)
                if "reader_knows_from_chapter_number" in item:
                    _check_optional_positive_int(
                        item.get("reader_knows_from_chapter_number"),
                        f"{prefix}.reader_knows_from_chapter_number",
                        errors,
                    )

    # foreshadow
    if "foreshadow" in data and data["foreshadow"] is not None:
        rows = data["foreshadow"]
        if not isinstance(rows, list):
            errors.append("foreshadow: phải là danh sách.")
        else:
            for idx, item in enumerate(rows):
                prefix = f"foreshadow[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_FORESHADOW_KEYS, prefix, errors)
                key = item.get("key")
                if key is not None:
                    if not isinstance(key, str) or not _to_nfc(key).strip():
                        errors.append(f"{prefix}.key: phải là chuỗi không rỗng.")
                    else:
                        debt_keys.add(_to_nfc(key).strip())
                if not isinstance(item.get("content"), str) or not _to_nfc(item["content"]).strip():
                    errors.append(f"{prefix}.content: bắt buộc là chuỗi không rỗng.")
                if "kind" in item and item["kind"] not in VALID_FORESHADOW_KINDS:
                    errors.append(f"{prefix}.kind: giá trị không hợp lệ.")
                if "weight" in item and item["weight"] not in VALID_FORESHADOW_WEIGHTS:
                    errors.append(f"{prefix}.weight: giá trị không hợp lệ.")
                if "status" in item and item["status"] not in VALID_FORESHADOW_STATUSES:
                    errors.append(f"{prefix}.status: giá trị không hợp lệ.")
                if "long_running" in item and item["long_running"] is not None:
                    _check_flag_01(item["long_running"], f"{prefix}.long_running", errors)
                if "holder_character" in item and item["holder_character"] is not None:
                    hc = item["holder_character"]
                    if not isinstance(hc, str) or _norm_name_cf(hc) not in char_temp_by_cf:
                        errors.append(f"{prefix}.holder_character: không thấy nhân vật '{hc}'.")
                if "story_fact_key" in item and item["story_fact_key"] is not None:
                    sfk = item["story_fact_key"]
                    if not isinstance(sfk, str) or _to_nfc(sfk).strip() not in fact_keys:
                        errors.append(f"{prefix}.story_fact_key: không thấy sự thật '{sfk}'.")
                if "after_plot_unit_title" in item and item["after_plot_unit_title"] is not None:
                    ap = item["after_plot_unit_title"]
                    if not isinstance(ap, str) or _norm_name_cf(ap) not in (act_titles_cf | arc_titles_cf):
                        errors.append(f"{prefix}.after_plot_unit_title: không thấy plot_unit '{ap}'.")
                for ch_k in (
                    "planted_chapter_number",
                    "resolved_chapter_number",
                    "earliest_chapter_number",
                    "due_by_chapter_number",
                    "remind_every",
                    "nurture_min_plants",
                    "nurture_min_chapters",
                ):
                    if ch_k in item:
                        _check_optional_positive_int(item.get(ch_k), f"{prefix}.{ch_k}", errors)

    # foreshadow_event
    if "foreshadow_event" in data and data["foreshadow_event"] is not None:
        rows = data["foreshadow_event"]
        if not isinstance(rows, list):
            errors.append("foreshadow_event: phải là danh sách.")
        else:
            for idx, item in enumerate(rows):
                prefix = f"foreshadow_event[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_FORESHADOW_EVENT_KEYS, prefix, errors)
                fk = item.get("foreshadow_key")
                if not isinstance(fk, str) or _to_nfc(fk).strip() not in debt_keys:
                    errors.append(f"{prefix}.foreshadow_key: không thấy nợ '{fk}'.")
                _check_optional_positive_int(item.get("chapter_number"), f"{prefix}.chapter_number", errors)
                if item.get("chapter_number") is None:
                    errors.append(f"{prefix}.chapter_number: bắt buộc là số nguyên >= 1.")
                act = item.get("action")
                if not isinstance(act, str) or act not in VALID_FORESHADOW_EVENT_ACTIONS:
                    errors.append(f"{prefix}.action: giá trị không hợp lệ '{act}'.")
                if "plant_mode" in item and item["plant_mode"] is not None:
                    if item["plant_mode"] not in VALID_PLANT_MODES:
                        errors.append(f"{prefix}.plant_mode: giá trị không hợp lệ.")
                if "payoff_mode" in item and item["payoff_mode"] is not None:
                    if item["payoff_mode"] not in VALID_PAYOFF_MODES:
                        errors.append(f"{prefix}.payoff_mode: giá trị không hợp lệ.")

    # top-level story_event
    if "story_event" in data and data["story_event"] is not None:
        rows = data["story_event"]
        if not isinstance(rows, list):
            errors.append("story_event: phải là danh sách.")
        else:
            for idx, item in enumerate(rows):
                prefix = f"story_event[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_TOP_STORY_EVENT_KEYS, prefix, errors)
                key = item.get("key")
                if key is not None:
                    if not isinstance(key, str) or not _to_nfc(key).strip():
                        errors.append(f"{prefix}.key: phải là chuỗi không rỗng.")
                    else:
                        nk = _to_nfc(key).strip()
                        if nk in seen_event_keys:
                            errors.append(f"{prefix}.key: trùng khóa '{nk}'.")
                        else:
                            seen_event_keys.add(nk)
                ev_content = item.get("content")
                if not isinstance(ev_content, str) or not _to_nfc(ev_content).strip():
                    errors.append(f"{prefix}.content: bắt buộc là chuỗi không rỗng.")
                elif len(_to_nfc(ev_content).strip()) > 3000:
                    errors.append(f"{prefix}.content: tối đa 3000 ký tự.")
                s_day = _check_optional_int(item.get("story_day"), f"{prefix}.story_day", errors)
                cert = item.get("day_certainty")
                if cert is not None:
                    if not isinstance(cert, str) or cert not in VALID_DAY_CERTAINTIES:
                        errors.append(f"{prefix}.day_certainty: giá trị không hợp lệ '{cert}'.")
                    elif (cert == "unknown") != (s_day is None):
                        errors.append(f"{prefix}: day_certainty='unknown' phải đi cùng story_day=null.")
                tod = item.get("time_of_day")
                if tod is not None and (not isinstance(tod, str) or tod not in VALID_TIMES_OF_DAY):
                    errors.append(f"{prefix}.time_of_day: giá trị không hợp lệ '{tod}'.")
                part_cfs: set[str] = set()
                for pt_idx, pt in enumerate(item.get("participants") or []):
                    if not isinstance(pt, str) or _norm_name_cf(pt) not in char_temp_by_cf:
                        errors.append(f"{prefix}.participants[{pt_idx}]: không thấy nhân vật '{pt}'.")
                    else:
                        part_cfs.add(_norm_name_cf(pt))
                for h_idx, hw in enumerate(item.get("hidden_witnesses") or []):
                    if not isinstance(hw, str) or _norm_name_cf(hw) not in char_temp_by_cf:
                        errors.append(f"{prefix}.hidden_witnesses[{h_idx}]: không thấy nhân vật '{hw}'.")
                    elif _norm_name_cf(hw) in part_cfs:
                        errors.append(f"{prefix}.hidden_witnesses[{h_idx}]: '{hw}' trùng participants.")
                if "importance" in item and item["importance"] is not None:
                    imp = item["importance"]
                    if not _is_int(imp) or imp not in (1, 2, 3):
                        errors.append(f"{prefix}.importance: phải là 1, 2 hoặc 3.")
                if "pinned" in item and item["pinned"] is not None:
                    _check_flag_01(item["pinned"], f"{prefix}.pinned", errors)
                offstage = 0
                if "offstage" in item and item["offstage"] is not None:
                    off_v = _check_flag_01(item["offstage"], f"{prefix}.offstage", errors)
                    offstage = off_v if off_v is not None else 0
                if offstage == 1:
                    fk = item.get("foreshadow_key")
                    sfk = item.get("story_fact_key")
                    if (fk is None) == (sfk is None):
                        errors.append(f"{prefix}: sự kiện ngoài trang phải gắn đúng một foreshadow_key hoặc story_fact_key.")
                    elif fk is not None and (not isinstance(fk, str) or _to_nfc(fk).strip() not in debt_keys):
                        errors.append(f"{prefix}.foreshadow_key: không thấy nợ '{fk}'.")
                    elif sfk is not None and (not isinstance(sfk, str) or _to_nfc(sfk).strip() not in fact_keys):
                        errors.append(f"{prefix}.story_fact_key: không thấy sự thật '{sfk}'.")

    return act_titles_cf, thread_keys, fact_keys, debt_keys


def _validate_gd7_cross_refs(
    data: dict[str, Any],
    char_temp_by_cf: dict[str, str],
    seen_event_keys: set[str],
    thread_keys: set[str],
    fact_keys: set[str],
    debt_keys: set[str],
    errors: list[str],
) -> None:
    if "character_knowledge" in data and data["character_knowledge"] is not None:
        rows = data["character_knowledge"]
        if not isinstance(rows, list):
            errors.append("character_knowledge: phải là danh sách.")
        else:
            for idx, item in enumerate(rows):
                prefix = f"character_knowledge[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_CHARACTER_KNOWLEDGE_KEYS, prefix, errors)
                ch = item.get("character")
                if not isinstance(ch, str) or _norm_name_cf(ch) not in char_temp_by_cf:
                    errors.append(f"{prefix}.character: không thấy nhân vật '{ch}'.")
                sfk = item.get("story_fact_key")
                if not isinstance(sfk, str) or _to_nfc(sfk).strip() not in fact_keys:
                    errors.append(f"{prefix}.story_fact_key: không thấy sự thật '{sfk}'.")
                st = item.get("status")
                if not isinstance(st, str) or st not in VALID_KNOWLEDGE_STATUSES:
                    errors.append(f"{prefix}.status: giá trị không hợp lệ '{st}'.")
                if st == "believes_false":
                    bt = item.get("belief_text")
                    if not isinstance(bt, str) or not _to_nfc(bt).strip():
                        errors.append(f"{prefix}.belief_text: bắt buộc khi status='believes_false'.")
                if "how" in item and item["how"] is not None and item["how"] not in VALID_KNOWLEDGE_HOWS:
                    errors.append(f"{prefix}.how: giá trị không hợp lệ.")
                if "via" in item and item["via"] is not None and item["via"] not in VALID_KNOWLEDGE_VIAS:
                    errors.append(f"{prefix}.via: giá trị không hợp lệ.")
                if "since_day" in item:
                    _check_optional_int(item.get("since_day"), f"{prefix}.since_day", errors)
                if "source_story_event_key" in item and item["source_story_event_key"] is not None:
                    sk = item["source_story_event_key"]
                    if not isinstance(sk, str) or _to_nfc(sk).strip() not in seen_event_keys:
                        errors.append(f"{prefix}.source_story_event_key: không thấy sự kiện '{sk}'.")
                if "told_by_character" in item and item["told_by_character"] is not None:
                    tc = item["told_by_character"]
                    if not isinstance(tc, str) or _norm_name_cf(tc) not in char_temp_by_cf:
                        errors.append(f"{prefix}.told_by_character: không thấy nhân vật '{tc}'.")

    if "event_link" in data and data["event_link"] is not None:
        rows = data["event_link"]
        if not isinstance(rows, list):
            errors.append("event_link: phải là danh sách.")
        else:
            for idx, item in enumerate(rows):
                prefix = f"event_link[{idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{prefix}: phải là đối tượng JSON.")
                    continue
                _check_unknown_keys(item, _ALLOWED_EVENT_LINK_KEYS, prefix, errors)
                ek = item.get("story_event_key")
                if not isinstance(ek, str) or _to_nfc(ek).strip() not in seen_event_keys:
                    errors.append(f"{prefix}.story_event_key: không thấy sự kiện '{ek}'.")
                tt = item.get("target_table")
                if not isinstance(tt, str) or tt not in _VALID_EVENT_LINK_TABLES:
                    errors.append(f"{prefix}.target_table: giá trị không hợp lệ '{tt}'.")
                else:
                    tk = item.get("target_key")
                    if not isinstance(tk, str) or not _to_nfc(tk).strip():
                        errors.append(f"{prefix}.target_key: bắt buộc là chuỗi không rỗng.")
                    else:
                        nk = _to_nfc(tk).strip()
                        if tt == "plot_thread" and nk not in thread_keys:
                            errors.append(f"{prefix}.target_key: không thấy tuyến '{nk}'.")
                        elif tt == "foreshadow" and nk not in debt_keys:
                            errors.append(f"{prefix}.target_key: không thấy nợ '{nk}'.")
                        elif tt == "story_fact" and nk not in fact_keys:
                            errors.append(f"{prefix}.target_key: không thấy sự thật '{nk}'.")


def _validate_seed(data: Any) -> tuple[list[str], list[str]]:
    """Kiểm tra toàn bộ luật khuôn JSON trước khi mở DB; trả (lỗi chặn, cảnh báo tóm tắt)."""
    errors: list[str] = []
    summary_warnings: list[str] = []
    if not isinstance(data, dict):
        return ["Dữ liệu gốc phải là đối tượng JSON."], summary_warnings

    _check_unknown_keys(data, _ALLOWED_TOP_KEYS, "", errors)

    fmt_ver = data.get("format_version")
    if not _is_int(fmt_ver) or fmt_ver != 1:
        errors.append("format_version: bắt buộc bằng 1.")

    if "calendar_note" in data and data["calendar_note"] is not None:
        if not isinstance(data["calendar_note"], str):
            errors.append("calendar_note: phải là chuỗi.")

    raw_book = data.get("book")
    if not isinstance(raw_book, dict):
        errors.append("book: bắt buộc là đối tượng JSON.")
    else:
        _check_unknown_keys(raw_book, _ALLOWED_BOOK_KEYS, "book", errors)
        title = raw_book.get("title")
        if not isinstance(title, str) or not _to_nfc(title).strip():
            errors.append("book.title: bắt buộc là chuỗi không rỗng.")
        if "description" in raw_book and raw_book["description"] is not None:
            if not isinstance(raw_book["description"], str):
                errors.append("book.description: phải là chuỗi.")

    schema = load_character_card_schema()
    char_temp_by_cf = _validate_character_list(data.get("character"), schema, errors)
    _validate_setting_profile(data.get("setting_profile"), char_temp_by_cf, errors)
    _validate_fixed_facts_and_marks(data, errors)

    raw_sp = data.get("setting_profile")
    pov_char_cf = (
        _norm_name_cf(raw_sp["pov_character"])
        if isinstance(raw_sp, dict) and isinstance(raw_sp.get("pov_character"), str)
        else None
    )
    seen_event_keys: set[str] = set()
    act_titles_cf, thread_keys, fact_keys, debt_keys = _validate_gd7_sections(
        data, char_temp_by_cf, seen_event_keys, errors
    )
    _validate_chapters(
        data.get("chapter"),
        char_temp_by_cf,
        pov_char_cf,
        act_titles_cf,
        seen_event_keys,
        errors,
        summary_warnings,
    )
    _validate_gd7_cross_refs(
        data,
        char_temp_by_cf,
        seen_event_keys,
        thread_keys,
        fact_keys,
        debt_keys,
        errors,
    )
    _validate_ledger_sections(data, char_temp_by_cf, schema, errors)
    return errors, summary_warnings


def _load_seed_json(data_path: Path | str) -> Any:
    path = Path(data_path)
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as err:
        raise _SeedError([f"Không đọc được file JSON '{path}': {err}"]) from err
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError as err:
        raise _SeedError(
            [
                f"File '{path}' không phải JSON hợp lệ "
                f"(dòng {err.lineno}, cột {err.colno}): {err.msg}"
            ]
        ) from err


def _seed_book_with_stats(
    data_path: Path | str,
    database_path: Path | str | None = None,
) -> tuple[int, dict[str, Any]]:
    data = _load_seed_json(data_path)
    errors, summary_warnings = _validate_seed(data)
    if errors:
        raise _SeedError(errors)

    connection: sqlite3.Connection = open_database(database_path)
    book_id: int | None = None
    try:
        book_info = data["book"]
        book = create_book(
            connection,
            title=book_info["title"],
            description=book_info.get("description") or "",
        )
        book_id = int(book["id"])

        char_id_by_cf: dict[str, int] = {}
        char_ids_in_order: list[int] = []
        card_warnings: list[tuple[str, dict[str, Any]]] = []

        # Bước 3: tạo nhân vật
        for raw_ch in data["character"]:
            char_payload: dict[str, Any] = {"name": raw_ch["name"]}
            for field_key in (
                "aliases",
                "gender",
                "age",
                "generation",
                "tier",
                "core_json",
                "dialogue_color_slot",
                "notes",
            ):
                if field_key in raw_ch and raw_ch[field_key] is not None:
                    char_payload[field_key] = raw_ch[field_key]
            created_char = create_character(connection, book_id, char_payload)
            cid = int(created_char["id"])
            if raw_ch.get("now_text") is not None:
                now_val = _to_nfc(raw_ch["now_text"]).strip()
                connection.execute(
                    "UPDATE character SET now_text = ? WHERE id = ?",
                    (now_val, cid),
                )
                connection.commit()
            char_id_by_cf[_norm_name_cf(raw_ch["name"])] = cid
            char_ids_in_order.append(cid)
            for warning in created_char.get("card_warnings") or []:
                card_warnings.append((created_char["name"], warning))

        def _resolve_cid(name: str) -> int:
            return char_id_by_cf[_norm_name_cf(name)]

        # Bước 4: hồ sơ bối cảnh
        raw_sp = data.get("setting_profile") or {}
        main_pov_cid: int | None = (
            _resolve_cid(raw_sp["pov_character"])
            if raw_sp.get("pov_character") is not None
            else None
        )
        sp_payload: dict[str, Any] = {
            "cultural_sphere": raw_sp.get("cultural_sphere"),
            "temporal_era": raw_sp.get("temporal_era"),
            "world_rule_mode": raw_sp.get("world_rule_mode"),
            "narrative_pov": raw_sp.get("narrative_pov", "third_limited"),
            "pov_character_id": main_pov_cid,
        }
        if raw_sp.get("calendar_kind") is not None:
            sp_payload["calendar_kind"] = raw_sp["calendar_kind"]
        if raw_sp.get("calendar_start_date") is not None:
            sp_payload["calendar_start_date"] = raw_sp["calendar_start_date"]
        if raw_sp.get("custom_year_start") is not None:
            sp_payload["custom_year_start"] = raw_sp["custom_year_start"]
        if raw_sp.get("custom_year_template") is not None:
            sp_payload["custom_year_template"] = raw_sp["custom_year_template"]
        update_setting_profile(connection, book_id, sp_payload)

        for raw_fact in data.get("fixed_fact") or []:
            create_fixed_fact(
                connection, book_id, raw_fact["content"], int(raw_fact.get("author_only") or 0)
            )
        for raw_mark in data.get("calendar_mark") or []:
            create_calendar_mark(connection, book_id, raw_mark)

        # Bước 4b: sổ thiết lập (lore_entry)
        raw_lores = list(data.get("lore_entry") or [])
        lore_id_by_cf: dict[str, int] = {}
        pending_lores = list(raw_lores)
        while pending_lores:
            progressed = False
            next_pending: list[dict[str, Any]] = []
            for raw_lore in pending_lores:
                parent_title = raw_lore.get("parent_title")
                if parent_title is not None and _norm_name_cf(parent_title) not in lore_id_by_cf:
                    next_pending.append(raw_lore)
                    continue
                lore_payload: dict[str, Any] = {
                    "title": raw_lore["title"],
                    "content": raw_lore["content"],
                }
                if parent_title is not None:
                    lore_payload["parent_id"] = lore_id_by_cf[_norm_name_cf(parent_title)]
                if "always_include" in raw_lore and raw_lore["always_include"] is not None:
                    lore_payload["always_include"] = int(raw_lore["always_include"])
                if "author_only" in raw_lore and raw_lore["author_only"] is not None:
                    lore_payload["author_only"] = int(raw_lore["author_only"])
                created_lore = create_lore_entry(connection, book_id, lore_payload)
                lore_id_by_cf[_norm_name_cf(raw_lore["title"])] = int(created_lore["id"])
                progressed = True
            if not progressed:
                raise RuntimeError("Không thể phân giải thứ tự cha-con của lore_entry.")
            pending_lores = next_pending

        # Bước 4c: đơn vị cốt truyện (plot_unit)
        raw_units = list(data.get("plot_unit") or [])
        unit_id_by_cf: dict[str, int] = {}
        raw_unit_by_cf: dict[str, dict[str, Any]] = {}
        unit_children_by_parent_cf: dict[str, list[str]] = {}
        arc_cfs_in_order: list[str] = []

        for level_name in ("arc", "act", "beat"):
            for raw_pu in raw_units:
                if raw_pu.get("level") != level_name:
                    continue
                title_cf = _norm_name_cf(raw_pu["title"])
                raw_unit_by_cf[title_cf] = raw_pu
                pu_payload: dict[str, Any] = {
                    "level": level_name,
                    "title": raw_pu["title"],
                }
                if raw_pu.get("parent_title") is not None:
                    p_cf = _norm_name_cf(raw_pu["parent_title"])
                    pu_payload["parent_id"] = unit_id_by_cf[p_cf]
                    unit_children_by_parent_cf.setdefault(p_cf, []).append(title_cf)
                for field_key in ("purpose", "start_state", "end_state", "turn", "planned_chapters", "stage_notes"):
                    if field_key in raw_pu and raw_pu[field_key] is not None:
                        pu_payload[field_key] = raw_pu[field_key]
                if raw_pu.get("cast") is not None:
                    pu_payload["cast_json"] = {
                        role_key: [_resolve_cid(name) for name in names]
                        for role_key, names in raw_pu["cast"].items()
                    }
                created_pu = create_plot_unit(connection, book_id, pu_payload)
                unit_id_by_cf[title_cf] = int(created_pu["id"])
                if level_name == "arc":
                    arc_cfs_in_order.append(title_cf)

        consolidated_acts: list[tuple[str, int]] = []
        ordered_arc_cfs = [
            cf for cf in arc_cfs_in_order if (raw_unit_by_cf[cf].get("status") or "planned") == "closed"
        ] + [
            cf for cf in arc_cfs_in_order if (raw_unit_by_cf[cf].get("status") or "planned") == "active"
        ]
        for arc_cf in ordered_arc_cfs:
            arc_id = unit_id_by_cf[arc_cf]
            arc_item = raw_unit_by_cf[arc_cf]
            arc_status = arc_item.get("status") or "planned"
            open_plot_unit(connection, arc_id)
            child_act_cfs = [
                c_cf
                for c_cf in unit_children_by_parent_cf.get(arc_cf, [])
                if raw_unit_by_cf[c_cf].get("level") == "act"
            ]
            closed_acts = [c_cf for c_cf in child_act_cfs if (raw_unit_by_cf[c_cf].get("status") or "planned") == "closed"]
            active_acts = [c_cf for c_cf in child_act_cfs if (raw_unit_by_cf[c_cf].get("status") or "planned") == "active"]
            for act_cf in closed_acts:
                act_id = unit_id_by_cf[act_cf]
                act_item = raw_unit_by_cf[act_cf]
                open_plot_unit(connection, act_id)
                if act_item.get("summary") is not None:
                    connection.execute(
                        "UPDATE plot_unit SET summary = ? WHERE id = ?",
                        (_to_nfc(act_item["summary"]).strip(), act_id),
                    )
                    connection.commit()
                close_plot_unit(connection, act_id)
                if int(act_item.get("consolidated") or 0) == 1:
                    consolidated_acts.append((act_cf, act_id))
            for act_cf in active_acts:
                act_id = unit_id_by_cf[act_cf]
                act_item = raw_unit_by_cf[act_cf]
                open_plot_unit(connection, act_id)
                if act_item.get("summary") is not None:
                    connection.execute(
                        "UPDATE plot_unit SET summary = ? WHERE id = ?",
                        (_to_nfc(act_item["summary"]).strip(), act_id),
                    )
                    connection.commit()
            if arc_item.get("summary") is not None:
                connection.execute(
                    "UPDATE plot_unit SET summary = ? WHERE id = ?",
                    (_to_nfc(arc_item["summary"]).strip(), arc_id),
                )
                connection.commit()
            if arc_status == "closed":
                close_plot_unit(connection, arc_id)

        known_char_refs = [f"C-{cid}" for cid in char_ids_in_order]
        char_ref_by_cf = {cf: f"C-{cid}" for cf, cid in char_id_by_cf.items()}
        total_scenes = 0
        total_events = 0
        chapter_id_by_num: dict[int, int] = {}
        chapters_in_unit_cf: dict[str, list[dict[str, Any]]] = {}
        event_id_by_key: dict[str, int] = {}

        # Bước 5–7: từng chương theo thứ tự số
        chapters_sorted = sorted(data["chapter"], key=lambda ch: int(ch["number"]))
        for raw_chap in chapters_sorted:
            chap_num = int(raw_chap["number"])
            chap = create_chapter(
                connection,
                book_id,
                title=raw_chap["title"],
                number=chap_num,
            )
            chapter_id = int(chap["id"])
            chapter_id_by_num[chap_num] = chapter_id

            if raw_chap.get("plot_unit_title") is not None:
                unit_cf = _norm_name_cf(raw_chap["plot_unit_title"])
                set_chapter_plot_unit(connection, chapter_id, unit_id_by_cf[unit_cf])

            scenes = raw_chap["scene"]
            body = "\n\n***\n\n".join(sc["text"] for sc in scenes)
            ver = save_chapter_content(connection, chapter_id, body, source="manual")
            chapter_version_id = int(ver["id"])

            sum_scenes: list[dict[str, Any]] = []
            sum_events: list[dict[str, Any]] = []
            file_events_flat: list[tuple[int, dict[str, Any]]] = []

            for sc_idx, sc in enumerate(scenes, start=1):
                sum_scenes.append(
                    {
                        "scene_index": sc_idx,
                        "location": sc["location"],
                        "time_of_day": sc["time_of_day"],
                        "time_expr": {
                            "text": f"Ngày {sc['story_day']}",
                            "anchor": "previous_scene",
                            "offset_days": 0,
                            "certainty": "exact",
                        },
                        "present": [
                            {
                                "character": f"C-{_resolve_cid(p['character'])}",
                                "mode": p["mode"],
                            }
                            for p in sc["present"]
                        ],
                        "summary": sc["summary"],
                    }
                )
                for ev in sc["story_event"]:
                    sum_events.append(
                        {
                            "scene_index": sc_idx,
                            "content": ev["content"],
                            "participants": [
                                f"C-{_resolve_cid(name)}" for name in ev["participants"]
                            ],
                            "kind": ev["kind"],
                            "quote": ev["quote"],
                        }
                    )
                    file_events_flat.append((sc_idx, ev))

            summary_dict = {
                "scenes": sum_scenes,
                "events": sum_events,
                "chapter_summary": raw_chap["chapter_summary"],
                "one_line": raw_chap["one_line"],
                "new_names": [],
                "ends_at": {
                    "location": scenes[-1]["location"],
                    "hanging": raw_chap["hanging"],
                },
                **_build_speakers_and_hard_facts(raw_chap, char_ref_by_cf),
            }

            if raw_chap.get("plot_unit_title") is not None:
                unit_cf = _norm_name_cf(raw_chap["plot_unit_title"])
                chapters_in_unit_cf.setdefault(unit_cf, []).append(
                    {
                        "chapter_id": chapter_id,
                        "summarized_chapter_version_id": chapter_version_id,
                        "summary_sha256": _summary_sha256(summary_dict),
                    }
                )

            sum_errors = [
                err
                for err in check_summary(summary_dict, ver["content"], known_char_refs)
                if str(err.get("code", "")) != "S4"
                or _is_blocking_s4_error(raw_chap, str(err.get("message", "")))
            ]
            if sum_errors:
                raise _SeedError(
                    [
                        f"chapter[{chap_num - 1}]: {err['message']}"
                        for err in sum_errors
                    ]
                )

            apply_summary(connection, chapter_id, chapter_version_id, summary_dict)

            # Bước 6: cập nhật ngày, hồi tưởng, điểm nhìn và buổi cho scene và story_event
            non_flashback_days: list[int] = []
            for sc_idx, sc in enumerate(scenes, start=1):
                sc_day = int(sc["story_day"])
                sc_fb = int(sc["is_flashback"])
                sc_tod = sc["time_of_day"]
                pov_cid = (
                    _resolve_cid(sc["pov_character"])
                    if sc.get("pov_character") is not None
                    else None
                )
                present_cids = [_resolve_cid(p["character"]) for p in sc["present"]]
                sc_is_parallel = is_parallel_scene(main_pov_cid, pov_cid, present_cids)
                connection.execute(
                    "UPDATE scene SET "
                    "story_day = ?, day_certainty = 'exact', is_flashback = ?, "
                    "pov_character_id = ?, time_of_day = ? "
                    "WHERE chapter_id = ? AND chapter_version_id = ? AND scene_index = ?",
                    (
                        sc_day,
                        sc_fb,
                        pov_cid,
                        sc_tod,
                        chapter_id,
                        chapter_version_id,
                        sc_idx,
                    ),
                )
                connection.execute(
                    "UPDATE story_event SET "
                    "story_day = ?, day_certainty = 'exact', time_of_day = ? "
                    "WHERE chapter_id = ? AND chapter_version_id = ? AND scene_index = ?",
                    (
                        sc_day,
                        sc_tod,
                        chapter_id,
                        chapter_version_id,
                        sc_idx,
                    ),
                )
                if sc_fb == 0 and not sc_is_parallel:
                    non_flashback_days.append(sc_day)
            connection.commit()

            if non_flashback_days:
                update_chapter_story_days(
                    connection,
                    chapter_id,
                    min(non_flashback_days),
                    max(non_flashback_days),
                )
            else:
                update_chapter_story_days(connection, chapter_id, None, None)

            # Bước 7: suy diễn độ quan trọng rồi áp importance/pinned/remote/hidden theo file
            derive_after_save(connection, chapter_id)

            db_events = connection.execute(
                "SELECT id, scene_index, quote FROM story_event "
                "WHERE chapter_id = ? AND chapter_version_id = ? AND deleted = 0 "
                "AND hard_fact_kind IS NULL "
                "ORDER BY scene_index ASC, id ASC",
                (chapter_id, chapter_version_id),
            ).fetchall()

            if len(db_events) != len(file_events_flat):
                raise RuntimeError(
                    f"Chương {chap_num}: số sự kiện trong DB ({len(db_events)}) "
                    f"không khớp với file ({len(file_events_flat)})."
                )

            for db_row, (sc_idx, ev) in zip(db_events, file_events_flat):
                db_ev_id = int(db_row["id"])
                if int(db_row["scene_index"]) != sc_idx or normalize_quote(
                    str(db_row["quote"])
                ) != normalize_quote(ev["quote"]):
                    raise RuntimeError(
                        f"Chương {chap_num}, cảnh {sc_idx}: không khớp sự kiện khi cập nhật thuộc tính."
                    )
                if ev.get("key") is not None:
                    event_id_by_key[_to_nfc(ev["key"]).strip()] = db_ev_id
                patch: dict[str, Any] = {}
                if ev.get("remote_participants"):
                    combined_cids: list[int] = []
                    for cname in list(ev["participants"]) + list(ev["remote_participants"]):
                        cid_val = _resolve_cid(cname)
                        if cid_val not in combined_cids:
                            combined_cids.append(cid_val)
                    patch["character_ids"] = combined_cids
                if ev.get("hidden_witnesses"):
                    patch["hidden_witness_ids"] = [
                        _resolve_cid(hname) for hname in ev["hidden_witnesses"]
                    ]
                if "importance" in ev and ev["importance"] is not None:
                    patch["importance"] = int(ev["importance"])
                if "pinned" in ev and ev["pinned"] is not None:
                    patch["pinned"] = int(ev["pinned"])
                if patch:
                    update_story_event(connection, db_ev_id, patch)

            total_scenes += len(scenes)
            total_events += len(file_events_flat)

        # Khi mọi hồi trong file đã đóng, tạo chương làm app tự mở một hồi trống: bỏ hồi đó
        if raw_units:
            connection.execute(
                "DELETE FROM plot_unit WHERE book_id = ? AND level = 'act' AND title = '' "
                "AND id NOT IN (SELECT plot_unit_id FROM chapter WHERE plot_unit_id IS NOT NULL)",
                (book_id,),
            )
            connection.commit()

        # Gộp hồi cho các hồi đã đóng và đánh dấu consolidated
        for act_cf, act_id in consolidated_acts:
            input_payload = {"chapters": chapters_in_unit_cf.get(act_cf, [])}
            connection.execute(
                "INSERT INTO consolidation ("
                "book_id, plot_unit_id, level, before_json, after_json, "
                "input_json, undone, created_at"
                ") VALUES (?, ?, 'act', '{}', '{}', ?, 0, ?)",
                (
                    book_id,
                    act_id,
                    json.dumps(input_payload, ensure_ascii=False),
                    _utc_now_iso(),
                ),
            )
            connection.commit()

        # Bước 8: state_row, relation, character_pair, character_goal, address_term
        state_rows = data.get("state_row") or []
        for item in state_rows:
            payload: dict[str, Any] = {
                "subject_character_id": _resolve_cid(item["subject_character"]),
                "attr_key": item["attr_key"],
                "value": item["value"],
                "source": "manual",
            }
            for opt_key in (
                "quote",
                "valid_from_day",
                "valid_to_day",
                "from_chapter_number",
                "to_chapter_number",
                "pinned",
            ):
                if opt_key in item and item[opt_key] is not None:
                    payload[opt_key] = item[opt_key]
            create_state_row(connection, book_id, payload)

        relations = data.get("relation") or []
        for item in relations:
            payload = {
                "from_character_id": _resolve_cid(item["from_character"]),
                "to_character_id": _resolve_cid(item["to_character"]),
                "source": "manual",
            }
            for opt_key in (
                "bond_role",
                "note",
                "valid_from_day",
                "valid_to_day",
                "from_chapter_number",
                "to_chapter_number",
            ):
                if opt_key in item and item[opt_key] is not None:
                    payload[opt_key] = item[opt_key]
            create_relation(connection, book_id, payload)

        character_pairs = data.get("character_pair") or []
        for item in character_pairs:
            pair_payload: dict[str, Any] = {
                "first_character_id": _resolve_cid(item["first_character"]),
                "second_character_id": _resolve_cid(item["second_character"]),
            }
            if item.get("shared_history") is not None:
                pair_payload["shared_history"] = item["shared_history"]
            create_character_pair(connection, book_id, pair_payload)

        goals = data.get("character_goal") or []
        goal_id_by_key: dict[str, int] = {}
        for item in goals:
            cid = _resolve_cid(item["character"])
            goal_payload: dict[str, Any] = {
                "content": item["content"],
                "status": "active",
                "source": "manual",
            }
            if item.get("opened_chapter_number") is not None:
                goal_payload["opened_chapter_number"] = item["opened_chapter_number"]
            created_goal = create_character_goal(connection, cid, goal_payload)
            if item.get("key") is not None:
                goal_id_by_key[_to_nfc(item["key"]).strip()] = int(created_goal["id"])

            goal_status = _to_nfc(item.get("status") or "active").strip()
            if goal_status != "active":
                close_character_goal(
                    connection,
                    int(created_goal["id"]),
                    status=goal_status,
                    closed_chapter_number=item.get("closed_chapter_number"),
                )

        address_terms = data.get("address_term") or []
        for item in address_terms:
            payload = {
                "speaker_character_id": _resolve_cid(item["speaker_character"]),
                "listener_character_id": _resolve_cid(item["listener_character"]),
                "self_term": item["self_term"],
                "listener_term": item["listener_term"],
                "source": "manual",
            }
            for opt_key in (
                "valid_from_day",
                "valid_to_day",
                "from_chapter_number",
                "to_chapter_number",
                "change_reason",
                "self_term_variants",
                "listener_term_variants",
                "usage_note",
            ):
                if opt_key in item and item[opt_key] is not None:
                    payload[opt_key] = item[opt_key]
            create_address_term(connection, book_id, payload)

        # Bước 8b: tuyến truyện, sự thật, nợ truyện, sự kiện kho/ngoài trang, biết gì, liên kết
        raw_threads = list(data.get("plot_thread") or [])
        thread_id_by_key: dict[str, int] = {}
        for item in raw_threads:
            pt_create: dict[str, Any] = {
                "title": item["title"],
                "content": item["content"],
                "status": item.get("status") or "planned",
                "question": item["question"],
                "level": item.get("level") or "subplot",
                "stakes": item.get("stakes") or "",
            }
            created_pt = create_plot_thread(connection, book_id, pt_create)
            pt_id = int(created_pt["id"])
            thread_id_by_key[_to_nfc(item["key"]).strip()] = pt_id
            pt_patch: dict[str, Any] = {}
            if item.get("opened_chapter_number") is not None:
                pt_patch["opened_chapter_number"] = int(item["opened_chapter_number"])
            if item.get("closed_chapter_number") is not None:
                pt_patch["closed_chapter_number"] = int(item["closed_chapter_number"])
            if pt_patch:
                update_plot_thread(connection, pt_id, pt_patch)
            if item.get("last_progress_chapter_number") is not None:
                connection.execute(
                    "UPDATE plot_thread SET last_progress_chapter_number = ? WHERE id = ?",
                    (int(item["last_progress_chapter_number"]), pt_id),
                )
                connection.commit()

        raw_facts = list(data.get("story_fact") or [])
        fact_id_by_key: dict[str, int] = {}
        for item in raw_facts:
            sf_payload: dict[str, Any] = {
                "label": item["label"],
                "content": item["content"],
            }
            for flag_key in ("is_secret", "author_only", "common_knowledge", "parallel_reader_reveal"):
                if flag_key in item and item[flag_key] is not None:
                    sf_payload[flag_key] = int(item[flag_key])
            created_sf = create_story_fact(connection, book_id, sf_payload)
            sf_id = int(created_sf["id"])
            fact_id_by_key[_to_nfc(item["key"]).strip()] = sf_id
            if item.get("reader_knows_from_chapter_number") is not None:
                connection.execute(
                    "UPDATE story_fact SET reader_knows_from_chapter_number = ? WHERE id = ?",
                    (int(item["reader_knows_from_chapter_number"]), sf_id),
                )
                connection.commit()

        raw_debts = list(data.get("foreshadow") or [])
        debt_id_by_key: dict[str, int] = {}
        debt_target_status: dict[str, str] = {}
        for item in raw_debts:
            fs_payload: dict[str, Any] = {
                "content": item["content"],
                "status": item.get("status") or "open",
            }
            for copy_key in (
                "planted_chapter_number",
                "resolved_chapter_number",
                "kind",
                "label",
                "weight",
                "payoff_plan",
                "key_terms",
                "earliest_chapter_number",
                "due_by_chapter_number",
                "long_running",
                "remind_every",
                "nurture_min_plants",
                "nurture_min_chapters",
            ):
                if copy_key in item and item[copy_key] is not None:
                    fs_payload[copy_key] = item[copy_key]
            if item.get("holder_character") is not None:
                fs_payload["holder_character_id"] = _resolve_cid(item["holder_character"])
            if item.get("after_plot_unit_title") is not None:
                fs_payload["after_plot_unit_id"] = unit_id_by_cf[
                    _norm_name_cf(item["after_plot_unit_title"])
                ]
            if item.get("story_fact_key") is not None:
                fs_payload["story_fact_id"] = fact_id_by_key[
                    _to_nfc(item["story_fact_key"]).strip()
                ]
            created_fs = create_foreshadow(connection, book_id, fs_payload)
            fs_id = int(created_fs["id"])
            fs_key = _to_nfc(item["key"]).strip()
            debt_id_by_key[fs_key] = fs_id
            debt_target_status[fs_key] = str(fs_payload["status"])

        raw_fs_events = list(data.get("foreshadow_event") or [])
        for item in raw_fs_events:
            fs_key = _to_nfc(item["foreshadow_key"]).strip()
            fe_payload: dict[str, Any] = {
                "chapter_id": chapter_id_by_num[int(item["chapter_number"])],
                "action": item["action"],
                "quote": item.get("quote") or "",
            }
            if item.get("plant_mode") is not None:
                fe_payload["plant_mode"] = item["plant_mode"]
            if item.get("payoff_mode") is not None:
                fe_payload["payoff_mode"] = item["payoff_mode"]
            create_foreshadow_event(connection, debt_id_by_key[fs_key], fe_payload)

        for fs_key, fs_id in debt_id_by_key.items():
            wanted_status = debt_target_status[fs_key]
            row_fs = connection.execute(
                "SELECT status FROM foreshadow WHERE id = ?",
                (fs_id,),
            ).fetchone()
            if row_fs is not None and str(row_fs["status"]) != wanted_status:
                update_foreshadow(connection, fs_id, {"status": wanted_status})

        raw_top_events = list(data.get("story_event") or [])
        for item in raw_top_events:
            is_offstage = bool(int(item.get("offstage") or 0))
            ev_payload: dict[str, Any] = {
                "content": item["content"],
                "day_certainty": item.get("day_certainty") or "unknown",
                "time_of_day": item.get("time_of_day"),
                "character_ids": [_resolve_cid(c) for c in (item.get("participants") or [])],
                "hidden_witness_ids": [_resolve_cid(h) for h in (item.get("hidden_witnesses") or [])],
                "importance": int(item["importance"]) if item.get("importance") is not None else 2,
                "offstage": is_offstage,
            }
            if item.get("story_day") is not None:
                ev_payload["story_day"] = int(item["story_day"])
            if item.get("foreshadow_key") is not None:
                ev_payload["foreshadow_id"] = debt_id_by_key[
                    _to_nfc(item["foreshadow_key"]).strip()
                ]
            if item.get("story_fact_key") is not None:
                ev_payload["story_fact_id"] = fact_id_by_key[
                    _to_nfc(item["story_fact_key"]).strip()
                ]
            created_top_ev = create_story_event(connection, book_id, ev_payload)
            top_ev_id = int(created_top_ev["id"])
            if item.get("key") is not None:
                event_id_by_key[_to_nfc(item["key"]).strip()] = top_ev_id
            if item.get("pinned") is not None and int(item["pinned"]) == 1:
                update_story_event(connection, top_ev_id, {"pinned": 1})
            total_events += 1

        raw_knowledge = list(data.get("character_knowledge") or [])
        for item in raw_knowledge:
            ck_payload: dict[str, Any] = {
                "status": item["status"],
            }
            for opt_key in ("belief_text", "how", "via", "since_day"):
                if opt_key in item and item[opt_key] is not None:
                    ck_payload[opt_key] = item[opt_key]
            if item.get("source_story_event_key") is not None:
                ck_payload["source_story_event_id"] = event_id_by_key[
                    _to_nfc(item["source_story_event_key"]).strip()
                ]
            if item.get("told_by_character") is not None:
                ck_payload["told_by_character_id"] = _resolve_cid(item["told_by_character"])
            set_character_knowledge(
                connection,
                fact_id_by_key[_to_nfc(item["story_fact_key"]).strip()],
                _resolve_cid(item["character"]),
                ck_payload,
            )

        raw_links = list(data.get("event_link") or [])
        target_maps = {
            "character_goal": goal_id_by_key,
            "plot_thread": thread_id_by_key,
            "foreshadow": debt_id_by_key,
            "story_fact": fact_id_by_key,
        }
        for item in raw_links:
            se_id = event_id_by_key[_to_nfc(item["story_event_key"]).strip()]
            ttable = item["target_table"]
            tid = target_maps[ttable][_to_nfc(item["target_key"]).strip()]
            existing_link = connection.execute(
                "SELECT id FROM event_link "
                "WHERE story_event_id = ? AND target_table = ? AND target_id = ?",
                (se_id, ttable, tid),
            ).fetchone()
            if existing_link is not None:
                continue
            link_payload: dict[str, Any] = {
                "target_table": ttable,
                "target_id": tid,
            }
            if item.get("action") is not None:
                link_payload["action"] = item["action"]
            create_event_link(connection, se_id, link_payload)

        # Tính lại độ quan trọng sau khi đã có đủ liên kết sự kiện
        for chapter_id in chapter_id_by_num.values():
            derive_after_save(connection, chapter_id)

        refresh_story_event_status(connection, book_id)
        connection.commit()

        stats = {
            "title": book["title"],
            "characters": len(char_ids_in_order),
            "lore_entries": len(raw_lores),
            "plot_units": len(raw_units),
            "chapters": len(chapters_sorted),
            "scenes": total_scenes,
            "story_events": total_events,
            "state_rows": len(state_rows),
            "relations": len(relations),
            "character_pairs": len(character_pairs),
            "character_goals": len(goals),
            "address_terms": len(address_terms),
            "plot_threads": len(raw_threads),
            "story_facts": len(raw_facts),
            "foreshadows": len(raw_debts),
            "foreshadow_events": len(raw_fs_events),
            "character_knowledge": len(raw_knowledge),
            "event_links": len(raw_links),
            "card_warnings": card_warnings,
            "summary_warnings": summary_warnings,
        }
        return book_id, stats
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        if book_id is not None:
            try:
                delete_book(connection, book_id)
                purge_book(connection, book_id)
            except Exception:
                pass
        raise
    finally:
        connection.close()


def seed_book(
    data_path: Path | str,
    database_path: Path | str | None = None,
) -> int:
    """Đọc file JSON truyện mẫu, kiểm hợp lệ và tạo sách mới trong DB; trả về book_id."""
    book_id, _ = _seed_book_with_stats(data_path, database_path=database_path)
    return book_id


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m experiments.seed_book",
        description="Nạp một file JSON truyện mẫu vào cơ sở dữ liệu NovelApp-VN.",
    )
    parser.add_argument(
        "file",
        help="Đường dẫn tới file JSON mô tả truyện mẫu.",
    )
    parser.add_argument(
        "--database",
        default=None,
        help="Đường dẫn file SQLite (bỏ trống = DB mặc định của app).",
    )
    return parser


def _main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = _build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 1

    try:
        book_id, stats = _seed_book_with_stats(args.file, database_path=args.database)
    except _SeedError as err:
        for line in err.errors:
            print(line, file=sys.stderr)
        return 1
    except Exception as err:
        print(f"Lỗi khi nạp dữ liệu mẫu: {err}", file=sys.stderr)
        return 1

    print(f"Đã tạo sách {book_id}: {stats['title']}")
    print(
        f"Nhân vật: {stats['characters']}, Chương: {stats['chapters']}, "
        f"Cảnh: {stats['scenes']}, Sự kiện: {stats['story_events']}, "
        f"Hàng trạng thái: {stats['state_rows']}, Quan hệ: {stats['relations']}, "
        f"Mục tiêu: {stats['character_goals']}, Xưng hô: {stats['address_terms']}"
    )
    if (
        stats["lore_entries"]
        or stats["plot_units"]
        or stats["plot_threads"]
        or stats["story_facts"]
        or stats["foreshadows"]
    ):
        print(
            f"GĐ7 — Thiết lập: {stats['lore_entries']}, Đơn vị cốt truyện: {stats['plot_units']}, "
            f"Tuyến: {stats['plot_threads']}, Sự thật: {stats['story_facts']}, "
            f"Nợ: {stats['foreshadows']}, Lần chạm nợ: {stats['foreshadow_events']}, "
            f"Ai biết gì: {stats['character_knowledge']}, Liên kết: {stats['event_links']}"
        )
    for char_name, warning in stats["card_warnings"]:
        print(
            f"Cảnh báo thẻ ({char_name}): phần {warning['field']} "
            f"{warning['chars']}/{warning['cap']} ký tự"
        )
    for warn in stats.get("summary_warnings") or []:
        print(f"Cảnh báo S4: {warn}")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
