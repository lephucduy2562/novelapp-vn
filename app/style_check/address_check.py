"""Kiểm tra xưng hô mức cảnh trong lời thoại (GĐ5 5.1, 07 §11)."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any
import unicodedata

from app.style_check.checker import (
    Finding,
    _extract_excerpt,
    normalize_text,
)
from app.style_check.text_parts import split_chapter_scenes, split_text_parts

# 19 đại từ nhân xưng thuần (07 §11 mục a), xếp dài trước để khớp ưu tiên cụm dài.
_PURE_PRONOUNS: tuple[str, ...] = (
    "chúng mày",
    "chúng tao",
    "bọn mày",
    "bọn tao",
    "bổn tọa",
    "lão phu",
    "bần đạo",
    "hạ thần",
    "vi thần",
    "tiểu nhân",
    "thuộc hạ",
    "tại hạ",
    "ngươi",
    "thiếp",
    "trẫm",
    "mày",
    "tao",
    "tôi",
    "tớ",
)

# 12 cụm cố định không phải đại từ (07 §11 mục a).
_PRONOUN_COMPOUND_EXCLUSIONS: tuple[str, ...] = (
    "lông mày",
    "mày mò",
    "mặt mày",
    "mày râu",
    "tao nhã",
    "tao đàn",
    "tao ngộ",
    "tôi luyện",
    "bề tôi",
    "tôi tớ",
    "đầy tớ",
    "con ngươi",
)

# 33 từ thân tộc / chức danh (07 §11 mục b), xếp dài trước.
_KINSHIP_TERMS: tuple[str, ...] = (
    "cô nương",
    "tiểu thư",
    "tiền bối",
    "phụ thân",
    "mẫu thân",
    "công tử",
    "điện hạ",
    "sư phụ",
    "bệ hạ",
    "huynh",
    "thầy",
    "cháu",
    "thím",
    "muội",
    "chú",
    "bác",
    "cậu",
    "anh",
    "chị",
    "ông",
    "con",
    "bạn",
    "sếp",
    "em",
    "cô",
    "dì",
    "mợ",
    "bà",
    "cụ",
    "bố",
    "mẹ",
    "đệ",
    "tỷ",
)

# Các từ ghép phổ biến không phải hô gọi khi đứng riêng hoặc trong câu thoại.
_KINSHIP_COMPOUND_EXCLUSIONS: tuple[str, ...] = (
    "cô đơn",
    "cô lập",
    "cô độc",
    "cô gái",
    "cô giáo",
    "con đường",
    "con người",
    "con cái",
    "con mắt",
    "con tim",
    "con nước",
    "con dao",
    "con mèo",
    "con chó",
    "bác sĩ",
    "bác học",
    "chú ý",
    "anh hùng",
    "anh dũng",
    "ông cha",
    "bà con",
    "thầy giáo",
    "thầy thuốc",
    "em út",
)

_PRONOUN_RE = re.compile(
    r"(?<![^\W\d_])("
    + "|".join(re.escape(normalize_text(t)) for t in _PURE_PRONOUNS)
    + r")(?![^\W\d_])",
    re.IGNORECASE,
)

_PRONOUN_EXCL_RE = re.compile(
    r"(?<![^\W\d_])("
    + "|".join(re.escape(normalize_text(t)) for t in _PRONOUN_COMPOUND_EXCLUSIONS)
    + r")(?![^\W\d_])",
    re.IGNORECASE,
)

_KINSHIP_EXCL_RE = re.compile(
    r"(?<![^\W\d_])("
    + "|".join(re.escape(normalize_text(t)) for t in _KINSHIP_COMPOUND_EXCLUSIONS)
    + r")(?![^\W\d_])",
    re.IGNORECASE,
)

_KINSHIP_GROUP = "|".join(re.escape(normalize_text(t)) for t in _KINSHIP_TERMS)

_VOCATIVE_SUFFIX_RE = re.compile(
    rf"(?<![^\W\d_])(?P<term>{_KINSHIP_GROUP})\s+(?:ơi|à|ạ)(?![^\W\d_])",
    re.IGNORECASE,
)

_VOCATIVE_PREFIX_RE = re.compile(
    rf"(?<![^\W\d_])(?:dạ\s+thưa|kính\s+thưa|thưa|bẩm|chào|cảm\s+ơn|cám\s+ơn|xin\s+lỗi|xin\s+phép)\s+"
    rf"(?P<term>{_KINSHIP_GROUP})(?![^\W\d_])",
    re.IGNORECASE,
)

_VOCATIVE_START_RE = re.compile(
    rf"^(?:\s|[“\"'—–\-*])*"
    rf"(?P<term>{_KINSHIP_GROUP})\s*,",
    re.IGNORECASE,
)

_VOCATIVE_END_RE = re.compile(
    rf",\s*(?P<term>{_KINSHIP_GROUP})"
    rf"(?=(?:[*]*\s*[.!?…]*\s*[”\"']*\s*$))",
    re.IGNORECASE,
)

_C_ID_RE = re.compile(r"^C-(\d+)$")


def _mask_spans_with_spaces(text: str, pattern: re.Pattern) -> str:
    """Thay mọi đoạn khớp pattern bằng dấu cách cùng độ dài để giữ nguyên vị trí."""
    chars = list(text)
    for m in pattern.finditer(text):
        for i in range(m.start(), m.end()):
            chars[i] = " "
    return "".join(chars)


def _split_scene_spans(nfc: str) -> list[tuple[int, int]]:
    """Tách văn bản theo dấu '***' như split_chapter_scenes và trả danh sách (start, end)."""
    if not nfc:
        return []

    spans: list[tuple[int, int]] = []
    line_ranges: list[tuple[int, int, str]] = []
    pos = 0
    for raw_line in nfc.splitlines(keepends=True):
        stripped_end = raw_line.rstrip("\r\n")
        line_ranges.append((pos, pos + len(stripped_end), stripped_end))
        pos += len(raw_line)

    current: list[tuple[int, int, str]] = []

    def _flush() -> None:
        s_idx = 0
        e_idx = len(current)
        while s_idx < e_idx and not current[s_idx][2].strip():
            s_idx += 1
        while e_idx > s_idx and not current[e_idx - 1][2].strip():
            e_idx -= 1
        if s_idx < e_idx:
            spans.append((current[s_idx][0], current[e_idx - 1][1]))

    for item in line_ranges:
        if item[2].strip() == "***":
            _flush()
            current = []
        else:
            current.append(item)
    _flush()
    return spans


def _active_character_ids(connection: sqlite3.Connection, book_id: int) -> set[int]:
    rows = connection.execute(
        "SELECT id FROM character WHERE book_id = ? AND deleted = 0",
        (book_id,),
    ).fetchall()
    return {int(r[0]) for r in rows}


def _extract_scene_metadata(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_id: int,
    chapter_number: int,
    story_day_start: int | None,
    summarized_chapter_version_id: int | None,
    chapter_version_id: int,
    scene_count: int,
) -> list[tuple[list[int], int | None] | None]:
    """Xác định (present_ids, story_day) từng cảnh; None nghĩa là không chắc chắn."""
    from app.context_pack.candidates import _resolve_scene_days
    from app.pipeline.outline import get_chapter_plan
    from app.world.chapter_context import get_chapter_context
    from app.world.setting_profile import get_setting_profile

    active_ids = _active_character_ids(connection, book_id)
    results: list[tuple[list[int], int | None] | None] = [None] * scene_count

    # Tầng 1: bảng scene của phiên bản hiện tại hoặc phiên bản đã ghi biên niên còn hiệu lực
    db_rows = connection.execute(
        "SELECT story_day, present_json FROM scene "
        "WHERE chapter_id = ? AND chapter_version_id = ? "
        "ORDER BY scene_index ASC, id ASC",
        (chapter_id, chapter_version_id),
    ).fetchall()
    if not db_rows and summarized_chapter_version_id is not None:
        db_rows = connection.execute(
            "SELECT story_day, present_json FROM scene "
            "WHERE chapter_id = ? AND (chapter_version_id IS NULL OR chapter_version_id = ?) "
            "ORDER BY scene_index ASC, id ASC",
            (chapter_id, summarized_chapter_version_id),
        ).fetchall()
    elif not db_rows:
        db_rows = connection.execute(
            "SELECT story_day, present_json FROM scene "
            "WHERE chapter_id = ? AND chapter_version_id IS NULL "
            "ORDER BY scene_index ASC, id ASC",
            (chapter_id,),
        ).fetchall()

    if len(db_rows) == scene_count and db_rows:
        for idx, row in enumerate(db_rows):
            try:
                present_items = json.loads(row[1]) if row[1] else []
            except json.JSONDecodeError:
                continue
            if not isinstance(present_items, list):
                continue
            ids: list[int] = []
            seen: set[int] = set()
            valid = True
            for item in present_items:
                if not isinstance(item, dict):
                    valid = False
                    break
                mode = item.get("mode", "active")
                if mode not in ("active", "silent"):
                    continue
                cid = item.get("character_id")
                if isinstance(cid, bool) or not isinstance(cid, int) or cid not in active_ids:
                    valid = False
                    break
                if cid not in seen:
                    seen.add(cid)
                    ids.append(cid)
            if valid and len(ids) >= 2:
                day_val = int(row[0]) if row[0] is not None else None
                results[idx] = (ids, day_val)
        return results

    # Tầng 2: dàn ý đã duyệt (chapter_plan)
    plan = get_chapter_plan(connection, chapter_id)
    if plan is not None and isinstance(plan.get("outline_json"), dict):
        outline = plan["outline_json"]
        plan_scenes = outline.get("scenes")
        if isinstance(plan_scenes, list) and len(plan_scenes) == scene_count:
            profile = get_setting_profile(connection, book_id)
            day_tuples = _resolve_scene_days(
                connection, book_id, chapter_number, outline, profile=profile
            )
            for idx, sc in enumerate(plan_scenes):
                if not isinstance(sc, dict):
                    continue
                raw_present = sc.get("present")
                if not isinstance(raw_present, list):
                    continue
                ids = []
                seen = set()
                valid = True
                for entry in raw_present:
                    if not isinstance(entry, str):
                        valid = False
                        break
                    m = _C_ID_RE.match(entry.strip())
                    if not m:
                        # Tên nhân vật mới chưa gắn C-<id> -> không đoán
                        valid = False
                        break
                    cid = int(m.group(1))
                    if cid not in active_ids:
                        valid = False
                        break
                    if cid not in seen:
                        seen.add(cid)
                        ids.append(cid)
                if valid and len(ids) >= 2:
                    certain, day_val = (
                        day_tuples[idx] if idx < len(day_tuples) else (False, None)
                    )
                    results[idx] = (ids, int(day_val) if (certain and day_val is not None) else None)
            return results

    # Tầng 3: lối lùi cho chương chỉ có 1 cảnh từ chapter_context
    if scene_count == 1:
        ctx = get_chapter_context(connection, chapter_id)
        raw_ids = ctx.get("present_character_ids") or []
        ids = []
        seen = set()
        for cid in raw_ids:
            if not isinstance(cid, bool) and isinstance(cid, int) and cid in active_ids and cid not in seen:
                seen.add(cid)
                ids.append(cid)
        if len(ids) >= 2:
            day_val = int(story_day_start) if story_day_start is not None else None
            results[0] = (ids, day_val)

    return results


def _collect_valid_terms(
    rows: list[dict[str, Any]],
    present_ids: list[int],
) -> tuple[set[str], set[str]] | None:
    """Kiểm mọi cặp trong cảnh đều có bảng xưng hô và gom tập từ hợp lệ."""
    pair_covered: set[tuple[int, int]] = set()
    valid_any: set[str] = set()
    valid_listener: set[str] = set()

    for row in rows:
        sp = int(row["speaker_character_id"])
        ls = int(row["listener_character_id"])
        pair_covered.add((min(sp, ls), max(sp, ls)))

        for key in ("self_term",):
            val = normalize_text(str(row.get(key) or "")).strip().lower()
            if val:
                valid_any.add(val)
        for val in row.get("self_term_variants") or []:
            norm = normalize_text(str(val or "")).strip().lower()
            if norm:
                valid_any.add(norm)

        ls_main = normalize_text(str(row.get("listener_term") or "")).strip().lower()
        if ls_main:
            valid_any.add(ls_main)
            valid_listener.add(ls_main)
        for val in row.get("listener_term_variants") or []:
            norm = normalize_text(str(val or "")).strip().lower()
            if norm:
                valid_any.add(norm)
                valid_listener.add(norm)

    n = len(present_ids)
    for i in range(n):
        for j in range(i + 1, n):
            a, b = present_ids[i], present_ids[j]
            if (min(a, b), max(a, b)) not in pair_covered:
                return None

    return valid_any, valid_listener


def check_chapter_address(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int,
    text: str,
) -> list[Finding]:
    """Kiểm tra từ xưng hô trong lời thoại theo cảnh của một phiên bản chương."""
    from app.world.address_term import address_terms_at

    if not text or not text.strip():
        return []

    chapter_row = connection.execute(
        "SELECT book_id, number, story_day_start, summarized_chapter_version_id "
        "FROM chapter WHERE id = ? AND deleted = 0",
        (chapter_id,),
    ).fetchone()
    if chapter_row is None:
        return []

    book_id = int(chapter_row[0])
    chapter_number = int(chapter_row[1])
    story_day_start = int(chapter_row[2]) if chapter_row[2] is not None else None
    summarized_cv_id = int(chapter_row[3]) if chapter_row[3] is not None else None

    nfc = unicodedata.normalize("NFC", text)
    scene_spans = _split_scene_spans(nfc)
    if not scene_spans:
        return []

    # Đảm bảo số cảnh khớp đúng split_chapter_scenes
    text_scenes = split_chapter_scenes(nfc)
    if len(scene_spans) != len(text_scenes):
        return []

    scene_meta = _extract_scene_metadata(
        connection,
        book_id,
        chapter_id,
        chapter_number,
        story_day_start,
        summarized_cv_id,
        chapter_version_id,
        len(scene_spans),
    )

    parts = split_text_parts(nfc)
    dialogue_parts = [p for p in parts if p["text_part"] == "dialogue"]
    if not dialogue_parts:
        return []

    findings: list[Finding] = []

    for sc_idx, (sc_start, sc_end) in enumerate(scene_spans):
        meta = scene_meta[sc_idx]
        if meta is None:
            continue
        present_ids, scene_day = meta
        rows = address_terms_at(
            connection,
            book_id,
            story_day=scene_day,
            character_ids=present_ids,
        )
        if not rows:
            continue
        terms_pair = _collect_valid_terms(rows, present_ids)
        if terms_pair is None:
            continue
        valid_any, valid_listener = terms_pair

        for part in dialogue_parts:
            p_start = int(part["start_offset"])
            p_end = int(part["end_offset"])
            if not (sc_start <= p_start and p_end <= sc_end):
                continue

            raw_dlg = nfc[p_start:p_end]
            norm_dlg = normalize_text(raw_dlg)
            if len(norm_dlg) != len(raw_dlg):
                continue

            masked_pronoun = _mask_spans_with_spaces(norm_dlg, _PRONOUN_EXCL_RE)
            masked_kinship = _mask_spans_with_spaces(norm_dlg, _KINSHIP_EXCL_RE)

            reported_spans: list[tuple[int, int]] = []

            # (a) Đại từ nhân xưng thuần
            for m in _PRONOUN_RE.finditer(masked_pronoun):
                rel_s, rel_e = m.start(1), m.end(1)
                if any(s < rel_e and rel_s < e for s, e in reported_spans):
                    continue
                term_norm = m.group(1).strip().lower()
                if term_norm in valid_any:
                    continue
                reported_spans.append((rel_s, rel_e))
                abs_s = p_start + rel_s
                abs_e = p_start + rel_e
                matched_orig = nfc[abs_s:abs_e]
                findings.append(
                    Finding(
                        rule_id="ADDR001",
                        error_code=None,
                        severity="observe",
                        source="address",
                        start_offset=abs_s,
                        end_offset=abs_e,
                        line=nfc.count("\n", 0, abs_s) + 1,
                        excerpt=_extract_excerpt(nfc, abs_s, abs_e),
                        advice=(
                            f"Từ xưng hô «{matched_orig}» trong lời thoại không khớp "
                            f"bảng xưng hô của những người có mặt trong cảnh."
                        ),
                        fix_hint="Đổi từ xưng hô cho khớp quan hệ và bảng xưng hô của cặp đang thoại",
                    )
                )

            # (b) Từ thân tộc / danh xưng trong 4 khung hô gọi
            for pat in (_VOCATIVE_SUFFIX_RE, _VOCATIVE_PREFIX_RE, _VOCATIVE_START_RE, _VOCATIVE_END_RE):
                for m in pat.finditer(masked_kinship):
                    rel_s, rel_e = m.start("term"), m.end("term")
                    if any(s < rel_e and rel_s < e for s, e in reported_spans):
                        continue
                    term_norm = m.group("term").strip().lower()
                    if term_norm in valid_listener:
                        continue
                    reported_spans.append((rel_s, rel_e))
                    abs_s = p_start + rel_s
                    abs_e = p_start + rel_e
                    matched_orig = nfc[abs_s:abs_e]
                    findings.append(
                        Finding(
                            rule_id="ADDR001",
                            error_code=None,
                            severity="observe",
                            source="address",
                            start_offset=abs_s,
                            end_offset=abs_e,
                            line=nfc.count("\n", 0, abs_s) + 1,
                            excerpt=_extract_excerpt(nfc, abs_s, abs_e),
                            advice=(
                                f"Cách gọi «{matched_orig}» trong lời thoại không khớp "
                                f"bảng xưng hô của những người có mặt trong cảnh."
                            ),
                            fix_hint="Đổi cách gọi cho khớp quan hệ và bảng xưng hô của cặp đang thoại",
                        )
                    )

    findings.sort(key=lambda f: (f.start_offset if f.start_offset is not None else -1, f.rule_id))
    return findings
