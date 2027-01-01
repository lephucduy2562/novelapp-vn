"""Kiểm tra lặp qua nhiều chương (CAM-005 liên chương, tiếng động lặp, BS-03) và danh sách Đã dùng nhiều."""

from __future__ import annotations

from collections import defaultdict
import json
import re
import sqlite3
from typing import Any
import unicodedata

from app.repetition_check.chapter_stat import get_chapter_stat
from app.repetition_check.counters import (
    aggregate_repeated_phrases,
    aggregate_simile_images,
    count_lens_mentions,
    count_repeated_phrases,
    count_simile_images,
    extract_simile_occurrences,
)
from app.storage.finding import replace_findings
from app.style_check.address_check import _split_scene_spans
from app.style_check.checker import (
    Finding,
    StyleReport,
    _build_part_slices,
    _compile_phrase_pattern,
    _extract_excerpt,
    _find_cooccur_matches_in_slices,
    _get_default_rules,
    compute_finding_rates,
    count_words,
    normalize_text,
)
from app.style_check.text_parts import split_chapter_scenes, split_text_parts

CAM_005_CROSS_CHAPTER = "CAM_005_CROSS_CHAPTER"
SOUND_EFFECT_REPEAT = "SOUND_EFFECT_REPEAT"
BS_03_SIMILE_REPEAT = "BS_03_SIMILE_REPEAT"

_TRAILING_SOUND_PUNCT = "!.…?…;:,"

# Cử chỉ một cụm, chỉ xét khi lặp qua nhiều chương; trong một chương đã có luật NHIN_DAU đếm chung
_GESTURE_PHRASES: tuple[str, ...] = (
    "nhíu mày",
    "cau mày",
    "chau mày",
    "nhướng mày",
    "nghiến răng",
    "nuốt khan",
    "thở hắt ra",
    "thở dài không thành tiếng",
    "khoanh tay trước ngực",
    "nhún vai",
)


def _normalize_gesture_token(text: str) -> str:
    from app.pipeline.summarize import normalize_quote

    return normalize_quote(normalize_text(text)).lower()


def _normalize_sound_key(text: str) -> str:
    norm = re.sub(r"\s+", " ", normalize_text(text).strip())
    return norm.rstrip(_TRAILING_SOUND_PUNCT).strip().lower()


def _fetch_previous_active_chapters(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int,
    limit: int,
) -> list[dict[str, Any]]:
    """Lấy tối đa `limit` chương chưa xóa có nội dung ở bản hiện hành liền trước `chapter_number`."""
    if limit <= 0:
        return []
    rows = connection.execute(
        "SELECT c.id AS chapter_id, c.number AS chapter_number, "
        "c.current_chapter_version_id AS chapter_version_id, "
        "cv.content AS content "
        "FROM chapter c "
        "JOIN chapter_version cv ON cv.id = c.current_chapter_version_id "
        "WHERE c.book_id = ? AND c.deleted = 0 AND c.number < ? "
        "ORDER BY c.number DESC, c.id DESC",
        (book_id, chapter_number),
    ).fetchall()

    selected: list[dict[str, Any]] = []
    for row in rows:
        content = row[3]
        if not isinstance(content, str) or not content.strip():
            continue
        selected.append(
            {
                "chapter_id": int(row[0]),
                "chapter_number": int(row[1]),
                "chapter_version_id": int(row[2]),
                "content": content,
            }
        )
        if len(selected) >= limit:
            break
    return selected


def _count_active_chapters_in_book(
    connection: sqlite3.Connection,
    book_id: int,
) -> int:
    rows = connection.execute(
        "SELECT cv.content "
        "FROM chapter c "
        "JOIN chapter_version cv ON cv.id = c.current_chapter_version_id "
        "WHERE c.book_id = ? AND c.deleted = 0",
        (book_id,),
    ).fetchall()
    return sum(1 for r in rows if isinstance(r[0], str) and r[0].strip())


def _load_chapter_counts(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    content: str,
) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    """Đọc số đếm từ chapter_stat nếu có; chưa có thì đếm thẳng từ chữ."""
    stat = get_chapter_stat(connection, chapter_version_id)
    if stat is not None:
        phrases = stat.get("repeated_phrases_json")
        similes = stat.get("simile_images_json")
        lenses = stat.get("lens_counts_json")
        if (
            isinstance(phrases, dict)
            and isinstance(similes, dict)
            and isinstance(lenses, dict)
        ):
            return (phrases, similes, lenses)
    return (
        count_repeated_phrases(content),
        count_simile_images(content),
        count_lens_mentions(content),
    )


def _detect_flashback_spans(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int,
    summarized_cv_id: int | None,
    nfc: str,
) -> list[tuple[int, int]]:
    """Xác định khoảng ký tự các cảnh hồi tưởng chắc chắn; không chắc thì trả rỗng."""
    scene_spans = _split_scene_spans(nfc)
    if not scene_spans:
        return []
    text_scenes = split_chapter_scenes(nfc)
    if len(scene_spans) != len(text_scenes):
        return []

    scene_count = len(scene_spans)

    # Tầng 1: bảng scene của phiên bản hiện tại hoặc phiên bản đã ghi biên niên
    db_rows = connection.execute(
        "SELECT is_flashback FROM scene "
        "WHERE chapter_id = ? AND chapter_version_id = ? "
        "ORDER BY scene_index ASC, id ASC",
        (chapter_id, chapter_version_id),
    ).fetchall()
    if not db_rows and summarized_cv_id is not None:
        db_rows = connection.execute(
            "SELECT is_flashback FROM scene "
            "WHERE chapter_id = ? AND (chapter_version_id IS NULL OR chapter_version_id = ?) "
            "ORDER BY scene_index ASC, id ASC",
            (chapter_id, summarized_cv_id),
        ).fetchall()
    elif not db_rows:
        db_rows = connection.execute(
            "SELECT is_flashback FROM scene "
            "WHERE chapter_id = ? AND chapter_version_id IS NULL "
            "ORDER BY scene_index ASC, id ASC",
            (chapter_id,),
        ).fetchall()

    if db_rows and len(db_rows) == scene_count:
        return [
            scene_spans[idx]
            for idx, row in enumerate(db_rows)
            if int(row[0]) != 0
        ]

    # Tầng 2: dàn ý đã duyệt (chapter_plan)
    from app.pipeline.outline import get_chapter_plan

    plan = get_chapter_plan(connection, chapter_id)
    if plan is not None and isinstance(plan.get("outline_json"), dict):
        plan_scenes = plan["outline_json"].get("scenes")
        if isinstance(plan_scenes, list) and len(plan_scenes) == scene_count:
            return [
                scene_spans[idx]
                for idx, sc in enumerate(plan_scenes)
                if isinstance(sc, dict) and sc.get("flashback_day") is not None
            ]

    return []


def _extract_cam002_gestures(
    text: str,
) -> list[tuple[tuple[str, ...], str, int, int]]:
    """Trích các cụm cử chỉ CAM-002 (§2 và §4) trong lời kể (K)."""
    if not text or not text.strip():
        return []

    nfc = unicodedata.normalize("NFC", text)
    match_copy = normalize_text(text)
    if len(match_copy) != len(nfc):
        match_copy = nfc
    all_slices = _build_part_slices(nfc, match_copy)
    narr_slices = [sl for sl in all_slices if sl.text_part == "narration"]
    if not narr_slices:
        return []

    grouped_spans: dict[tuple[str, ...], list[tuple[int, int]]] = defaultdict(list)

    for phrase in _GESTURE_PHRASES:
        norm_phrase = normalize_text(phrase).lower()
        cre = _compile_phrase_pattern(norm_phrase)
        for sl in narr_slices:
            for match in cre.finditer(sl.masked):
                grouped_spans[("phrase", _normalize_gesture_token(norm_phrase))].append(
                    (sl.start + match.start(), sl.start + match.end())
                )

    for rule in _get_default_rules():
        if rule.error_code == "CAM-002":
            for abs_s, abs_e, a_key, c_key in _find_cooccur_matches_in_slices(
                nfc, rule, narr_slices
            ):
                canon = (
                    "cooccur",
                    _normalize_gesture_token(a_key),
                    _normalize_gesture_token(c_key),
                )
                grouped_spans[canon].append((abs_s, abs_e))

    results: list[tuple[tuple[str, ...], str, int, int]] = []
    for canon_key, spans in grouped_spans.items():
        spans.sort()
        last_end = -1
        for abs_s, abs_e in spans:
            if abs_s >= last_end:
                results.append((canon_key, nfc[abs_s:abs_e], abs_s, abs_e))
                last_end = abs_e

    results.sort(key=lambda item: (item[2], item[3], item[0]))
    return results


def _check_cam005_cross_chapter(
    connection: sqlite3.Connection,
    chapter_id: int,
    chapter_version_id: int,
    summarized_cv_id: int | None,
    nfc: str,
    prev_two_chapters: list[dict[str, Any]],
) -> list[Finding]:
    if not prev_two_chapters:
        return []

    flashback_spans = _detect_flashback_spans(
        connection, chapter_id, chapter_version_id, summarized_cv_id, nfc
    )

    curr_gestures: list[tuple[tuple[str, ...], str, int, int]] = []
    for canon_key, display, abs_s, abs_e in _extract_cam002_gestures(nfc):
        in_flashback = any(
            fb_s <= abs_s and abs_e <= fb_e for fb_s, fb_e in flashback_spans
        )
        if not in_flashback:
            curr_gestures.append((canon_key, display, abs_s, abs_e))

    if not curr_gestures:
        return []

    prev_key_chapters: dict[tuple[str, ...], set[int]] = defaultdict(set)
    for ch in prev_two_chapters[:2]:
        ch_num = int(ch["chapter_number"])
        for canon_key, _, _, _ in _extract_cam002_gestures(ch["content"]):
            prev_key_chapters[canon_key].add(ch_num)

    curr_keys = {item[0] for item in curr_gestures}
    shared_keys = {k for k in curr_keys if k in prev_key_chapters}
    if len(shared_keys) <= 2:
        return []

    findings: list[Finding] = []
    for canon_key, display, abs_s, abs_e in curr_gestures:
        if canon_key not in shared_keys:
            continue
        old_chapters = sorted(prev_key_chapters[canon_key])
        old_label = ", ".join(str(num) for num in old_chapters)
        findings.append(
            Finding(
                rule_id=CAM_005_CROSS_CHAPTER,
                error_code="CAM-005",
                severity="observe",
                source="repetition",
                start_offset=abs_s,
                end_offset=abs_e,
                line=nfc.count("\n", 0, abs_s) + 1,
                excerpt=_extract_excerpt(nfc, abs_s, abs_e),
                advice=f"Cụm cử chỉ «{display}» lặp lại từ chương {old_label}.",
                fix_hint="Bỏ cử chỉ nếu câu trước hoặc lời nói đã cho thấy tâm trạng.",
            )
        )
    return findings


def _check_sound_effect_repeat(nfc: str) -> list[Finding]:
    parts = split_text_parts(nfc)
    grouped: dict[str, list[tuple[str, int, int]]] = defaultdict(list)

    for part in parts:
        if part.get("text_part") != "sound_effect":
            continue
        raw_text = str(part.get("text") or "")
        key = _normalize_sound_key(raw_text)
        if not key:
            continue
        grouped[key].append(
            (raw_text.strip(), int(part["start_offset"]), int(part["end_offset"]))
        )

    findings: list[Finding] = []
    for occs in grouped.values():
        if len(occs) <= 2:
            continue
        total = len(occs)
        for display, abs_s, abs_e in occs:
            findings.append(
                Finding(
                    rule_id=SOUND_EFFECT_REPEAT,
                    error_code="V0",
                    severity="observe",
                    source="repetition",
                    start_offset=abs_s,
                    end_offset=abs_e,
                    line=nfc.count("\n", 0, abs_s) + 1,
                    excerpt=_extract_excerpt(nfc, abs_s, abs_e),
                    advice=f"Tiếng động «{display}» lặp {total} lần trong chương (quá 2 lần).",
                    fix_hint="Bớt hoặc đổi cách tả âm thanh để không lặp quá 2 lần mỗi chương.",
                )
            )
    return findings


def _check_bs03_simile_repeat(
    connection: sqlite3.Connection,
    nfc: str,
    prev_chapters: list[dict[str, Any]],
) -> list[Finding]:
    occurrences = extract_simile_occurrences(nfc)
    if not occurrences:
        return []

    curr_counts: dict[str, int] = defaultdict(int)
    for image_name, _, _ in occurrences:
        curr_counts[image_name] += 1

    prev_similes: list[dict[str, int]] = []
    for ch in prev_chapters[:29]:
        _, similes, _ = _load_chapter_counts(
            connection, int(ch["chapter_version_id"]), ch["content"]
        )
        prev_similes.append(similes)

    window5 = [dict(curr_counts), *prev_similes[:4]]
    window30 = [dict(curr_counts), *prev_similes[:29]]
    flagged = aggregate_simile_images(window5, window30, threshold_5=4, threshold_30=10)
    if not flagged:
        return []

    findings: list[Finding] = []
    for image_name, abs_s, abs_e in occurrences:
        stats = flagged.get(image_name)
        if stats is None:
            continue
        c5 = stats["count_5"]
        c30 = stats["count_30"]
        if c5 >= 4 and c30 >= 10:
            advice = (
                f"Hình ảnh so sánh «{image_name}» xuất hiện {c5} lần trong 5 chương "
                f"({c30} lần trong 30 chương)."
            )
        elif c5 >= 4:
            advice = f"Hình ảnh so sánh «{image_name}» xuất hiện {c5} lần trong 5 chương gần nhất."
        else:
            advice = f"Hình ảnh so sánh «{image_name}» xuất hiện {c30} lần trong 30 chương gần nhất."

        findings.append(
            Finding(
                rule_id=BS_03_SIMILE_REPEAT,
                error_code="BS-03",
                severity="observe",
                source="repetition",
                start_offset=abs_s,
                end_offset=abs_e,
                line=nfc.count("\n", 0, abs_s) + 1,
                excerpt=_extract_excerpt(nfc, abs_s, abs_e),
                advice=advice,
                fix_hint="Đổi sang hình ảnh mới gắn với đời sống nhân vật hoặc tả thẳng.",
            )
        )
    return findings


def _finding_to_storage_dict(finding: Finding) -> dict[str, Any]:
    return {
        "source": finding.source,
        "rule_id": finding.rule_id,
        "error_code": finding.error_code,
        "severity": finding.severity,
        "start_offset": finding.start_offset,
        "end_offset": finding.end_offset,
        "excerpt": finding.excerpt,
        "advice": finding.advice,
    }


def _scan_chapter_repetition_findings(
    connection: sqlite3.Connection,
    *,
    chapter_id: int,
    book_id: int,
    chapter_number: int,
    summarized_cv_id: int | None,
    content: str,
    reference_cv_id: int | None = None,
) -> tuple[int, list[Finding]]:
    """Quét 3 luật lặp trên nội dung chương trong bộ nhớ (không ghi DB)."""
    nfc = unicodedata.normalize("NFC", content)
    words = count_words(nfc)

    if not content.strip():
        return words, []

    prev_chapters = _fetch_previous_active_chapters(
        connection, book_id, chapter_number, 29
    )
    rep_findings: list[Finding] = []
    rep_findings.extend(
        _check_cam005_cross_chapter(
            connection,
            chapter_id,
            reference_cv_id if reference_cv_id is not None else -1,
            summarized_cv_id,
            nfc,
            prev_chapters[:2],
        )
    )
    rep_findings.extend(_check_sound_effect_repeat(nfc))
    rep_findings.extend(_check_bs03_simile_repeat(connection, nfc, prev_chapters))
    rep_findings.sort(
        key=lambda f: (
            f.start_offset if f.start_offset is not None else -1,
            f.rule_id,
        )
    )
    return words, rep_findings


def check_chapter_repetition(
    connection: sqlite3.Connection,
    chapter_version_id: int,
) -> StyleReport:
    """Chạy 3 luật lặp (CAM-005 liên chương, tiếng động, BS-03), lưu finding source='repetition' và tính lại tỷ lệ."""
    if isinstance(chapter_version_id, bool) or not isinstance(chapter_version_id, int):
        raise ValueError(f"Mã phiên bản chương không hợp lệ: '{chapter_version_id}'.")

    row = connection.execute(
        "SELECT cv.id, cv.chapter_id, cv.content, "
        "c.book_id, c.number, c.summarized_chapter_version_id "
        "FROM chapter_version cv "
        "JOIN chapter c ON c.id = cv.chapter_id "
        "WHERE cv.id = ?",
        (chapter_version_id,),
    ).fetchone()
    if row is None:
        from app.api import _tag_error

        raise _tag_error(
            ValueError(f"Không tìm thấy phiên bản chương có id={chapter_version_id}."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )

    chapter_id = int(row[1])
    content = str(row[2] or "")
    book_id = int(row[3])
    chapter_number = int(row[4])
    summarized_cv_id = int(row[5]) if row[5] is not None else None

    words, rep_findings = _scan_chapter_repetition_findings(
        connection,
        chapter_id=chapter_id,
        book_id=book_id,
        chapter_number=chapter_number,
        summarized_cv_id=summarized_cv_id,
        content=content,
        reference_cv_id=chapter_version_id,
    )

    rep_dicts = [_finding_to_storage_dict(f) for f in rep_findings]

    in_tx = connection.in_transaction
    try:
        replace_findings(
            connection,
            chapter_version_id,
            "repetition",
            rep_dicts,
            preserve_statuses=True,
        )
        if not in_tx:
            connection.commit()
    except Exception:
        if not in_tx and connection.in_transaction:
            connection.rollback()
        raise

    combined_rows = connection.execute(
        "SELECT severity FROM finding "
        "WHERE chapter_version_id = ? "
        "AND (source IN ('rule', 'repetition') OR (source = 'address' AND rule_id = 'ADDR001'))",
        (chapter_version_id,),
    ).fetchall()
    combined_items = [{"severity": str(r[0])} for r in combined_rows]
    block_rate, observe_rate = compute_finding_rates(combined_items, words)

    return StyleReport(
        words=words,
        block_per_1000=block_rate,
        observe_per_1000=observe_rate,
        findings=rep_findings,
    )


_LEDGER_SYLLABLE_RE = re.compile(r"[^\W_]+", re.UNICODE)

# Khóa kỹ thuật / mã ngắn trong outline_json và brief_json không phải văn bản tên gọi của truyện
_PLAN_SKIP_TEXT_KEYS: frozenset[str] = frozenset(
    {
        "certainty",
        "time_of_day",
        "pov",
        "present",
        "actors",
        "threads",
        "kind",
        "mode",
        "action",
        "id",
        "debt_id",
        "fact_id",
        "lore_ids",
        "who",
        "character",
        "to",
        "presence",
        "from",
        "stance",
        "used_ids",
    }
)


def _extract_plan_strings(
    node: Any,
    source_kind: str,
    names_by_char_id: dict[int, str],
    out: list[tuple[str, str]],
    *,
    parent_key: str | None = None,
) -> None:
    from app.world.entity_ids import strip_entity_ids

    if isinstance(node, str):
        if parent_key in _PLAN_SKIP_TEXT_KEYS:
            return
        txt = unicodedata.normalize("NFC", node).strip()
        if not txt:
            return
        out.append((source_kind, txt))
        stripped = strip_entity_ids(txt, names_by_char_id, strip_debt_fact_ids=True)
        if stripped and stripped != txt:
            out.append((source_kind, stripped))
    elif isinstance(node, list):
        if parent_key in _PLAN_SKIP_TEXT_KEYS:
            return
        for item in node:
            _extract_plan_strings(item, source_kind, names_by_char_id, out, parent_key=None)
    elif isinstance(node, dict):
        for k, v in node.items():
            key_str = str(k)
            if key_str in _PLAN_SKIP_TEXT_KEYS:
                continue
            _extract_plan_strings(v, source_kind, names_by_char_id, out, parent_key=key_str)


STORY_NAME_SOURCE_KINDS: frozenset[str] = frozenset(
    {
        "character_name",
        "character_alias",
        "lore_entry",
        "scene_location",
        "chapter_context_location",
    }
)


def collect_book_story_name_terms(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[tuple[str, str]]:
    """Chỉ lấy năm nguồn tên gọi (người, biệt danh, mục thế giới, nơi chốn cảnh và chương) cho NHIP-005."""
    return [
        (source_kind, text)
        for source_kind, text in _collect_book_story_ledger_texts(connection, book_id)
        if source_kind in STORY_NAME_SOURCE_KINDS
    ]


def collect_chapter_story_terms(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_id: int | None = None,
) -> list[tuple[str, str]]:
    """Thu thập chữ tên gọi của truyện từ ba nguồn: sổ truyện, dàn ý đã duyệt và bản giao của chương."""
    from app.world.entity_ids import strip_entity_ids

    texts = _collect_book_story_ledger_texts(connection, book_id)
    if chapter_id is None:
        return texts

    plan_row = connection.execute(
        "SELECT outline_json, brief_json, brief_text, approved_at "
        "FROM chapter_plan WHERE chapter_id = ?",
        (chapter_id,),
    ).fetchone()
    if plan_row is None:
        return texts

    names_by_char_id: dict[int, str] = {}
    for row in connection.execute(
        "SELECT id, name FROM character WHERE book_id = ? AND deleted = 0",
        (book_id,),
    ).fetchall():
        nm = unicodedata.normalize("NFC", str(row[1] or "")).strip()
        if nm:
            names_by_char_id[int(row[0])] = nm

    raw_outline = plan_row[0]
    approved_at = plan_row[3]
    if approved_at and isinstance(raw_outline, str) and raw_outline.strip():
        try:
            outline_obj = json.loads(raw_outline)
        except json.JSONDecodeError:
            outline_obj = None
        if outline_obj is not None:
            _extract_plan_strings(outline_obj, "approved_outline", names_by_char_id, texts)

    raw_brief_json = plan_row[1]
    raw_brief_text = plan_row[2]
    added_brief = False
    if isinstance(raw_brief_json, str) and raw_brief_json.strip():
        try:
            brief_obj = json.loads(raw_brief_json)
        except json.JSONDecodeError:
            brief_obj = None
        if brief_obj is not None:
            _extract_plan_strings(brief_obj, "chapter_brief", names_by_char_id, texts)
            added_brief = True
    if not added_brief and isinstance(raw_brief_text, str) and raw_brief_text.strip():
        bt_nfc = unicodedata.normalize("NFC", raw_brief_text).strip()
        texts.append(("chapter_brief", bt_nfc))
        stripped_bt = strip_entity_ids(bt_nfc, names_by_char_id, strip_debt_fact_ids=True)
        if stripped_bt and stripped_bt != bt_nfc:
            texts.append(("chapter_brief", stripped_bt))

    return texts


def find_story_term_match(
    phrase: str,
    story_terms: list[tuple[str, str]],
) -> tuple[str, str] | None:
    """Kiểm tra cụm có xuất hiện trong các nguồn tên gọi của truyện theo ranh giới âm tiết (NFC, không bỏ dấu)."""
    return _find_story_ledger_match(phrase, story_terms)


def _collect_book_story_ledger_texts(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[tuple[str, str]]:
    """Thu thập chữ từ sổ truyện (biên niên, tình trạng, tên/biệt danh người và nơi)."""
    from app.world.entity_ids import strip_entity_ids

    texts: list[tuple[str, str]] = []
    names_by_char_id: dict[int, str] = {}

    char_rows = connection.execute(
        "SELECT id, name, aliases FROM character WHERE book_id = ? AND deleted = 0",
        (book_id,),
    ).fetchall()
    for row in char_rows:
        cid = int(row[0])
        name_nfc = unicodedata.normalize("NFC", str(row[1] or "")).strip()
        if name_nfc:
            names_by_char_id[cid] = name_nfc
            texts.append(("character_name", name_nfc))
        raw_aliases = row[2]
        if isinstance(raw_aliases, str) and raw_aliases.strip():
            try:
                aliases_list = json.loads(raw_aliases)
            except json.JSONDecodeError:
                aliases_list = []
        elif isinstance(raw_aliases, list):
            aliases_list = raw_aliases
        else:
            aliases_list = []
        for alias in aliases_list:
            if isinstance(alias, str) and alias.strip():
                texts.append(("character_alias", unicodedata.normalize("NFC", alias).strip()))

    lore_rows = connection.execute(
        "SELECT title FROM lore_entry WHERE book_id = ? AND deleted = 0",
        (book_id,),
    ).fetchall()
    for row in lore_rows:
        title_nfc = unicodedata.normalize("NFC", str(row[0] or "")).strip()
        if title_nfc:
            texts.append(("lore_entry", title_nfc))

    scene_rows = connection.execute(
        "SELECT s.location FROM scene s "
        "JOIN chapter c ON c.id = s.chapter_id "
        "WHERE c.book_id = ? AND c.deleted = 0 "
        "AND s.chapter_version_id = c.summarized_chapter_version_id",
        (book_id,),
    ).fetchall()
    for row in scene_rows:
        loc_nfc = unicodedata.normalize("NFC", str(row[0] or "")).strip()
        if loc_nfc:
            texts.append(("scene_location", loc_nfc))

    ctx_rows = connection.execute(
        "SELECT cc.location FROM chapter_context cc "
        "JOIN chapter c ON c.id = cc.chapter_id "
        "WHERE c.book_id = ? AND c.deleted = 0",
        (book_id,),
    ).fetchall()
    for row in ctx_rows:
        loc_nfc = unicodedata.normalize("NFC", str(row[0] or "")).strip()
        if loc_nfc:
            texts.append(("chapter_context_location", loc_nfc))

    state_rows = connection.execute(
        "SELECT value FROM state_row WHERE book_id = ?",
        (book_id,),
    ).fetchall()
    for row in state_rows:
        val_nfc = unicodedata.normalize("NFC", str(row[0] or "")).strip()
        if val_nfc:
            texts.append(("state_row", val_nfc))
            stripped = strip_entity_ids(val_nfc, names_by_char_id, strip_debt_fact_ids=True)
            if stripped and stripped != val_nfc:
                texts.append(("state_row", stripped))

    event_rows = connection.execute(
        "SELECT e.content FROM story_event e "
        "LEFT JOIN chapter c ON c.id = e.chapter_id "
        "WHERE e.book_id = ? AND e.deleted = 0 "
        "AND (e.chapter_version_id IS NULL OR e.chapter_version_id = c.summarized_chapter_version_id)",
        (book_id,),
    ).fetchall()
    for row in event_rows:
        ev_nfc = unicodedata.normalize("NFC", str(row[0] or "")).strip()
        if ev_nfc:
            texts.append(("story_event", ev_nfc))
            stripped = strip_entity_ids(ev_nfc, names_by_char_id, strip_debt_fact_ids=True)
            if stripped and stripped != ev_nfc:
                texts.append(("story_event", stripped))

    return texts


def _find_story_ledger_match(
    phrase: str,
    ledger_texts: list[tuple[str, str]],
) -> tuple[str, str] | None:
    """Kiểm tra cụm có xuất hiện trong chữ sổ truyện theo ranh giới âm tiết (NFC, gộp kiểu dấu oa/oe/uy, không phân biệt hoa thường)."""
    from app.style_check.checker import normalize_text

    p_norm = normalize_text(phrase).casefold()
    syls = _LEDGER_SYLLABLE_RE.findall(p_norm)
    if not syls:
        return None
    pattern = re.compile(
        r"(?<![^\W_])" + r"\s+".join(re.escape(w) for w in syls) + r"(?![^\W_])",
        flags=re.UNICODE,
    )
    for source_kind, raw_txt in ledger_texts:
        txt_nfc = unicodedata.normalize("NFC", raw_txt).strip()
        if pattern.search(normalize_text(txt_nfc).casefold()):
            return source_kind, txt_nfc
    return None


def get_overused_items(
    connection: sqlite3.Connection,
    chapter_id: int,
    *,
    limit: int = 20,
    filter_story_terms: bool = True,
) -> list[dict[str, Any]]:
    """Trả danh sách tối đa 20 mục 'Đã dùng nhiều ở các chương trước' cho vai refine."""
    if isinstance(chapter_id, bool) or not isinstance(chapter_id, int):
        raise ValueError(f"Mã chương không hợp lệ: '{chapter_id}'.")

    chap_row = connection.execute(
        "SELECT book_id, number, deleted FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if chap_row is None or int(chap_row[2]) != 0:
        from app.api import _tag_error

        raise _tag_error(
            ValueError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(chap_row[0])
    chapter_number = int(chap_row[1])

    if limit <= 0:
        return []
    if _count_active_chapters_in_book(connection, book_id) < 3:
        return []

    prev_chapters = _fetch_previous_active_chapters(
        connection, book_id, chapter_number, 30
    )
    if not prev_chapters:
        return []

    prev_phrase_counts: list[dict[str, int]] = []
    prev_simile_counts: list[dict[str, int]] = []

    for idx, ch in enumerate(prev_chapters):
        phrases, similes, _ = _load_chapter_counts(
            connection, int(ch["chapter_version_id"]), ch["content"]
        )
        if idx < 5:
            prev_phrase_counts.append(phrases)
        prev_simile_counts.append(similes)

    repeated_phrases = aggregate_repeated_phrases(
        prev_phrase_counts, min_chapters=3, max_items=20
    )
    simile_over = aggregate_simile_images(
        prev_simile_counts[:5],
        prev_simile_counts[:30],
        threshold_5=4,
        threshold_30=10,
    )

    items: list[dict[str, Any]] = []
    simile_names: set[str] = set()
    for img, stats in simile_over.items():
        c5 = stats["count_5"]
        c30 = stats["count_30"]
        if c30 >= 10 and c30 > c5:
            count_val = c30
            ch_cnt = stats["chapter_count_30"]
            win_ch = 30
        else:
            count_val = c5
            ch_cnt = stats["chapter_count_5"]
            win_ch = 5
        simile_names.add(img)
        items.append(
            {
                "phrase": img,
                "count": count_val,
                "kind": "simile",
                "chapter_count": ch_cnt,
                "window_chapters": win_ch,
            }
        )

    for ph_item in repeated_phrases:
        ph_text = str(ph_item["phrase"])
        if ph_text in simile_names:
            continue
        items.append(
            {
                "phrase": ph_text,
                "count": int(ph_item["count"]),
                "kind": "phrase",
                "chapter_count": int(ph_item["chapter_count"]),
                "window_chapters": 5,
            }
        )

    items.sort(
        key=lambda item: (
            -int(item["count"]),
            0 if item["kind"] == "simile" else 1,
            -int(item["chapter_count"]),
            str(item["phrase"]),
        )
    )
    top_items = items[:limit]
    if not filter_story_terms or not top_items:
        return top_items

    story_terms = collect_chapter_story_terms(connection, book_id, chapter_id)
    if not story_terms:
        return top_items

    filtered: list[dict[str, Any]] = []
    for item in top_items:
        if item.get("kind") == "simile":
            filtered.append(item)
            continue
        if find_story_term_match(str(item.get("phrase") or ""), story_terms) is None:
            filtered.append(item)
    return filtered
