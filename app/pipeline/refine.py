"""Vai sửa văn cả chương (refine): dựng gói đầu vào, bốn chốt kiểm, gọi lại và chạy riêng."""

from __future__ import annotations

import json
import logging
import random
import re
import sqlite3
from typing import Any
import unicodedata

import httpx

from app.ai_gateway import AIGatewayError
from app.context_pack import (
    ContextBlock,
    DEFAULT_CONTEXT_BUDGET_CHARS,
    ROLE_PACKET_SPECS,
    RolePacket,
    assemble_role_packet,
    build_world_blocks_for_role,
)
from app.context_pack.builder import _register_role_builder_groups
from app.pipeline.brief import _find_model_info
from app.pipeline.brief_fallback import _load_active_char_map
from app.pipeline.draft import (
    _build_brief_block,
    _build_outline_block,
    _build_pov_block,
    _build_style_note_block,
    _sanitize_draft_preset,
)
from app.pipeline.outline import get_chapter_plan
from app.pipeline.refine_patch import (
    _REFINE_PATCH_RETRY_PROMPT,
    _REFINE_PATCH_TASK_PROMPT,
    _build_nfc_para_spans,
    _build_patch_note_findings,
    _find_para_for_offset,
    _number_draft_paragraphs,
    _strip_refine_note_prefix,
    apply_refine_patches,
    parse_refine_patch_output,
)
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.pipeline.writing_step import (
    _call_role_with_diagnostics,
    _classify_json_outcome_error_kind,
    _finalize_step_outcome,
    _resolve_role_call_settings,
    _update_gate_results,
)
from app.preset import get_effective_preset, get_style_check_options, is_switch_on
from app.repetition_check.chapter_stat import record_chapter_stat

logger = logging.getLogger(__name__)
from app.repetition_check.checker import (
    BS_03_SIMILE_REPEAT,
    CAM_005_CROSS_CHAPTER,
    SOUND_EFFECT_REPEAT,
    _scan_chapter_repetition_findings,
    check_chapter_repetition,
    collect_book_story_name_terms,
    get_overused_items,
)
from app.storage import (
    get_book,
    get_chapter,
    get_chapter_version,
    list_style_avoid_pairs,
    replace_findings,
    save_chapter_content,
)
from app.style_check import (
    check_chapter_address,
    check_chapter_version,
    check_text,
    compute_finding_rates,
    count_words,
    normalize_text,
    resolve_rule,
    split_chapter_scenes,
    split_text_parts,
)
from app.style_check.checker import _build_part_slices, extract_sentence_for_offset
from app.style_check.text_parts import _find_bold_pairs, _find_thought_ranges, _star_runs
from app.world import (
    get_chapter_context,
    get_setting_profile,
    list_lore_entries,
    strip_entity_ids,
)
from app.world.character import list_characters

# Ngưỡng bốn chốt chặn C1-C4 và trần token đầu ra (01_VAN_PHONG.md §5.3-5.4)
REFINE_MIN_WORD_RATIO = 0.85
# Q274: bản sửa được ngắn tới 70% khi còn đủ 95% số đoạn và 95% số lời thoại.
# Lời thoại gạch đầu dòng bị xếp là lời kể nên không đếm được; bản nháp có kiểu ấy thì giữ mức 85%.
REFINE_SHORT_MIN_WORD_RATIO = 0.70
REFINE_SHORT_MIN_CONTENT_RATIO = 0.95
REFINE_MAX_WORD_RATIO = 1.20
REFINE_MIN_PARAGRAPH_RATIO = 0.70
REFINE_MAX_DIALOGUE_DELTA_RATIO = 0.20
REFINE_MIN_DIALOGUE_TOLERANCE = 1
REFINE_MAX_THOUGHT_DELTA_RATIO = 0.20
REFINE_MIN_THOUGHT_TOLERANCE = 1
_DASH_DIALOGUE_RE = re.compile(r"^[^\S\n]*(?:[–—]|-\s)[^\S\n]*\w", re.MULTILINE)
# Danh sách "Chỗ máy đã đánh dấu" khi viết lại cả chương: luật đếm dày chỉ dẫn vài câu làm mẫu
_FINDING_SAMPLE_SIZE = 6
_FINDING_SPAN_MAX_CHARS = 70
_FINDING_SENTENCE_MAX_CHARS = 260
# Hai luật đếm chữ: gộp một dòng, ghi từng chữ và số lần, không dẫn câu
_WORD_TALLY_RULE_IDS = frozenset({"CHU_QUEN_TAY", "TINH_TU_KEO"})
REFINE_MIN_OUTPUT_TOKENS = 32000

_REFINE_TASK_PROMPT = (
    "Viết lại toàn bộ chương, đủ từ đoạn đầu tới đoạn cuối, đúng thứ tự. Trả về nội dung chương đã sửa.\n"
    "Sau chương, nếu có chữa lỗi lô-gíc hoặc thấy lỗi chưa chữa được, thêm một dòng chỉ có ===GHI CHÚ=== rồi liệt kê, mỗi dòng một việc, mở đầu bằng [đã sửa - vụn], [đã sửa - lớn] hoặc [chưa sửa]; với lỗi lớn ghi rõ: sai ở đâu, bản nháp viết gì, bạn đã đổi thành gì. Không có thì không thêm gì."
)
_REFINE_RETRY_PROMPT = (
    "Bản sửa trước của bạn không dùng được vì: {ly_do_truot_chot}. Lần này tránh đúng lỗi đó."
)

# Kho ví dụ sổ tay văn phong chép nguyên văn từ 07_BANG_LUAT_MAY.md §9
_HANDBOOK_EXAMPLES: dict[str, tuple[str, ...]] = {
    "vi_du_loi_ke": (
        '"Sự im lặng bao trùm căn bếp." → "Không ai nói gì. Ấm nước trên bếp bắt đầu reo."',
        '"Việc bà cụ đến khiến cả nhà bối rối." → "Bà cụ đến. Mẹ vội lau tay vào tạp dề, bố gập tờ báo lại."',
        '"Anh ấy đóng cửa lại một cách mạnh mẽ." → "Anh đóng sập cửa."',
    ),
    "vi_du_thoai": (
        '"“Tôi nghĩ rằng chúng ta nên rời khỏi đây ngay lập tức,” anh nói bằng giọng dứt khoát." → "“Đi thôi.” Anh với cái áo trên ghế. “Nhanh.”"',
        '"“Mẹ rất lo lắng cho con, con biết không?”" → "“Ăn chưa?” Mẹ không nhìn nó. “Cơm phần trong chạn đấy.”"',
        '"“Em xin lỗi vì đã không nói với anh sớm hơn.” Lời xin lỗi của cô khiến anh mềm lòng." → "“Em định nói từ hôm kia.” Cô vặn vặn cái quai túi. Anh kéo ghế cho cô ngồi."',
    ),
    "vi_du_cam_xuc": (
        '"Một nỗi buồn khó tả dâng lên trong lòng Hạnh." → "Hạnh gấp cái áo của bố lần thứ ba, rồi lại giở ra."',
        '"Tuấn cảm thấy vô cùng tức giận." → "Tuấn đặt cái cốc xuống. Nước sánh ra bàn, nó không lau."',
        '"Lòng bà ngổn ngang trăm mối." → "Bà nhặt rau mà bỏ nhầm cả lá sâu vào rổ."',
    ),
    "vi_du_dich": (
        '"Bức thư được viết bởi một người lạ." → "Bức thư do một người lạ viết."',
        '"Dưới sự chỉ dẫn của ông Tư, bọn trẻ tiến hành dọn kho." → "Ông Tư chỉ đâu, bọn trẻ dọn đấy."',
        '"Cô không khỏi ngạc nhiên trước sự thay đổi của căn nhà." → "Căn nhà khác quá. Cô đứng ở cổng một lúc mới dám vào."',
    ),
    "vi_du_khuon": (
        '"Thứ anh sợ không phải là cái chết, mà là sự lãng quên." → "Anh sợ nhất là sau này không ai còn nhắc tên mình."',
        '"Tại sao ư? Vì cô chưa bao giờ tin ai." → "Cô chưa tin ai bao giờ."',
        '"Căn phòng cũ kỹ, lạnh lẽo và trống trải." → "Căn phòng còn mỗi cái giường sắt, nệm đã cuốn lại."',
    ),
    "vi_du_than_the": (
        '"Tim cô đập thình thịch, hơi thở gấp gáp, mặt cắt không còn giọt máu." → "Cô đếm lại xấp tiền. Vẫn thiếu. Cô đếm lần nữa."',
        '"Trực giác mách bảo anh có điều gì đó không ổn." → "Cửa khép hờ. Sáng nay anh đã khóa."',
        '"Hắn hít một hơi thật sâu rồi bước vào." → "Hắn chùi tay vào quần, rồi gõ cửa."',
    ),
}

_HANDBOOK_PLACEHOLDER_KEYS: tuple[str, ...] = (
    "vi_du_loi_ke",
    "vi_du_thoai",
    "vi_du_dich",
    "vi_du_cam_xuc",
    "vi_du_khuon",
    "vi_du_than_the",
)

_COMMON_HONORIFICS: frozenset[str] = frozenset(
    {
        "ông",
        "bà",
        "anh",
        "chị",
        "cô",
        "chú",
        "bác",
        "cụ",
        "thằng",
        "con",
        "lão",
        "em",
        "thầy",
        "dì",
        "cậu",
        "mợ",
    }
)
_SINGLE_WORD_PRONOUN_ALIASES: frozenset[str] = frozenset(
    {
        "anh",
        "em",
        "ông",
        "bà",
        "cô",
        "chú",
        "bác",
        "chị",
        "cụ",
        "con",
        "nó",
        "hắn",
        "tôi",
    }
)
PLACE_TYPE_PREFIXES: tuple[str, ...] = (
    "thành phố",
    "thị trấn",
    "thị xã",
    "khu phố",
    "cửa khẩu",
    "bến xe",
    "bến tàu",
    "bến đò",
    "bãi biển",
    "phố",
    "đường",
    "ngõ",
    "hẻm",
    "ngách",
    "phường",
    "quận",
    "huyện",
    "làng",
    "xã",
    "thôn",
    "ấp",
    "xóm",
    "chợ",
    "sông",
    "hồ",
    "núi",
    "đồi",
    "đảo",
    "cầu",
    "bến",
    "cảng",
    "khu",
    "tỉnh",
    "vịnh",
    "đầm",
    "đèo",
    "suối",
    "rừng",
    "vườn",
    "cổng",
    "chùa",
    "đền",
    "đình",
    "miếu",
    "quán",
    "tiệm",
)
_NUMBER_TOKEN_RE = re.compile(r"\d+(?:[.,]\d+)*")
_NOTE_BULLET_PREFIX_RE = re.compile(r"^[-*•]\s+")
_REFINE_NOTE_SPECS: tuple[tuple[str, str, str], ...] = (
    ("[đã sửa - vụn]", "suggest", "REFINE_NOTE_MINOR"),
    ("[đã sửa - lớn]", "observe", "REFINE_NOTE_MAJOR"),
    ("[chưa sửa]", "block", "REFINE_NOTE_UNFIXED"),
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _resolve_refine_budget(preset: dict[str, Any]) -> int:
    budget_map = preset.get("context_budget_chars")
    if isinstance(budget_map, dict) and "refine" in budget_map:
        return int(budget_map["refine"])
    return int(DEFAULT_CONTEXT_BUDGET_CHARS["refine"])


def _select_handbook_examples(
    chosen_examples: dict[str, str] | None = None,
    rng: random.Random | None = None,
) -> dict[str, str]:
    if isinstance(chosen_examples, dict):
        result: dict[str, str] = {}
        for key in _HANDBOOK_PLACEHOLDER_KEYS:
            val = chosen_examples.get(key, "")
            result[key] = _to_nfc(str(val)).strip() if isinstance(val, str) else ""
        return result

    picker = rng if rng is not None else random.Random()
    selected: dict[str, str] = {}
    for key in _HANDBOOK_PLACEHOLDER_KEYS:
        pool = _HANDBOOK_EXAMPLES.get(key, ())
        selected[key] = _to_nfc(picker.choice(pool)) if pool else ""
    return selected


def _render_style_handbook(
    handbook_template: str,
    chosen_examples: dict[str, str],
) -> str:
    rendered = _to_nfc(handbook_template)
    for key in _HANDBOOK_PLACEHOLDER_KEYS:
        placeholder = "{" + key + "}"
        example = chosen_examples.get(key, "").strip()
        replacement = f"Ví dụ: {example}" if example else ""
        rendered = rendered.replace(placeholder, replacement)

    cleaned_lines = [line.rstrip() for line in rendered.replace("\r\n", "\n").splitlines()]
    collapsed_lines: list[str] = []
    for line in cleaned_lines:
        if not line and collapsed_lines and not collapsed_lines[-1]:
            continue
        collapsed_lines.append(line)
    return _to_nfc("\n".join(collapsed_lines).strip())


def _fix_hint_for_finding(finding: dict[str, Any]) -> str:
    source = str(finding.get("source") or "")
    rule_id = str(finding.get("rule_id") or "")
    advice = _to_nfc(str(finding.get("advice") or "")).strip()

    if source == "rule" and rule_id:
        rule_obj = resolve_rule(rule_id)
        if rule_obj is not None and rule_obj.fix_hint.strip():
            return _to_nfc(rule_obj.fix_hint).strip()
        return advice or "Sửa câu chữ cho tự nhiên, đúng văn phong tiếng Việt."

    if source == "address" or rule_id == "ADDR001":
        if advice.startswith("Cách gọi"):
            return "Đổi cách gọi cho khớp quan hệ và bảng xưng hô của cặp đang thoại."
        return "Đổi từ xưng hô cho khớp quan hệ và bảng xưng hô của cặp đang thoại."

    if rule_id == CAM_005_CROSS_CHAPTER:
        return "Bỏ cử chỉ nếu câu trước hoặc lời nói đã cho thấy tâm trạng."
    if rule_id == SOUND_EFFECT_REPEAT:
        return "Bớt hoặc đổi cách tả âm thanh để không lặp quá 2 lần mỗi chương."
    if rule_id == BS_03_SIMILE_REPEAT:
        return "Đổi sang hình ảnh mới gắn với đời sống nhân vật hoặc tả thẳng."
    return advice or "Sửa lại chỗ này cho tự nhiên hơn."


def _extract_sentence_for_offset(
    nfc: str,
    slices: list[Any],
    start_offset: int | None,
    end_offset: int | None,
    fallback_excerpt: str,
) -> str:
    if start_offset is None:
        return _to_nfc(fallback_excerpt).strip() or "Cả chương"
    return extract_sentence_for_offset(
        nfc,
        start_offset,
        end_offset,
        slices=slices,
        fallback_excerpt=fallback_excerpt,
    )


def _load_or_scan_draft_findings(
    connection: sqlite3.Connection,
    chapter: dict[str, Any],
    chapter_version_id: int,
    draft_content: str,
) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT id, source, rule_id, error_code, severity, start_offset, end_offset, "
        "excerpt, advice, status "
        "FROM finding "
        "WHERE chapter_version_id = ? "
        "AND (source IN ('rule', 'repetition') OR (source = 'address' AND rule_id = 'ADDR001')) "
        "ORDER BY COALESCE(start_offset, 1000000000) ASC, "
        "COALESCE(end_offset, 1000000000) ASC, id ASC",
        (chapter_version_id,),
    ).fetchall()

    book_id = int(chapter["book_id"])
    eff_preset = get_effective_preset(connection, book_id)
    style_options = get_style_check_options(eff_preset)

    if rows:
        items: list[dict[str, Any]] = []
        for row in rows:
            if str(row["status"]) == "dismissed":
                continue
            # Luật tắt sau lần quét này: phát hiện cũ còn ở trang Kiểm tra, nhưng không gửi đi sửa.
            if row["rule_id"] in style_options["disabled_rule_ids"]:
                continue
            items.append(
                {
                    "source": str(row["source"]),
                    "rule_id": row["rule_id"],
                    "error_code": row["error_code"],
                    "severity": str(row["severity"]),
                    "start_offset": row["start_offset"],
                    "end_offset": row["end_offset"],
                    "excerpt": str(row["excerpt"] or ""),
                    "advice": str(row["advice"] or ""),
                }
            )
        return items

    # Khi dựng gói trực tiếp trên bản chưa từng chạy quét (read-only), tự quét trong bộ nhớ
    chapter_id = int(chapter["id"])
    chapter_number = int(chapter["number"])
    summarized_cv_id = (
        int(chapter["summarized_chapter_version_id"])
        if chapter.get("summarized_chapter_version_id") is not None
        else None
    )
    profile = get_setting_profile(connection, book_id)
    chapter_ctx = get_chapter_context(connection, chapter_id)
    story_layer = str(chapter_ctx.get("story_layer") or "main")
    target_words = int(eff_preset.get("chapter_length_words", 3000))

    rule_report = check_text(
        draft_content,
        setting_profile=profile,
        story_layer=story_layer,
        target_words=target_words,
        **style_options,
    )
    addr_findings = check_chapter_address(
        connection, chapter_id, chapter_version_id, draft_content
    )
    _, rep_findings = _scan_chapter_repetition_findings(
        connection,
        chapter_id=chapter_id,
        book_id=book_id,
        chapter_number=chapter_number,
        summarized_cv_id=summarized_cv_id,
        content=draft_content,
        reference_cv_id=chapter_version_id,
    )
    combined = [*rule_report.findings, *addr_findings, *rep_findings]
    combined.sort(
        key=lambda f: (
            f.start_offset if f.start_offset is not None else 10**9,
            f.end_offset if f.end_offset is not None else 10**9,
            f.rule_id,
        )
    )
    return [f.to_dict() for f in combined]


def _format_overused_block(
    overused_items: list[dict[str, Any]],
    names_by_char_id: dict[int, str],
) -> str:
    if not overused_items:
        return ""
    lines = ["## Đã dùng nhiều ở các chương trước"]
    for item in overused_items:
        phrase = strip_entity_ids(
            str(item.get("phrase") or ""),
            names_by_char_id,
            strip_debt_fact_ids=True,
        ).strip()
        if not phrase:
            continue
        count_val = int(item.get("count") or 0)
        ch_count = int(item.get("chapter_count") or 0)
        win_ch = int(item.get("window_chapters") or 5)
        kind = str(item.get("kind") or "phrase")
        if kind == "simile":
            lines.append(
                f'- Hình ảnh so sánh "{phrase}" ({count_val} lần trong {ch_count}/{win_ch} chương trước)'
            )
        else:
            lines.append(
                f'- Cụm "{phrase}" ({count_val} lần trong {ch_count}/{win_ch} chương trước)'
            )
    return "\n".join(lines) if len(lines) > 1 else ""


def _extract_matched_span(
    nfc: str,
    start_offset: int | None,
    end_offset: int | None,
) -> str:
    if start_offset is None or end_offset is None:
        return ""
    s_off = max(0, min(len(nfc), int(start_offset)))
    e_off = max(0, min(len(nfc), int(end_offset)))
    if e_off <= s_off:
        return ""
    raw_span = _to_nfc(nfc[s_off:e_off]).strip()
    return re.sub(r"\s+", " ", raw_span)


def _classify_finding_authority(finding: dict[str, Any]) -> tuple[str, bool]:
    """Xác định nhãn ([ưu tiên sửa], [chỉ nhắc], hoặc '') và cờ chỉ nhắc theo 07_BANG_LUAT_MAY.md §1."""
    severity = str(finding.get("severity") or "observe")
    source = str(finding.get("source") or "")
    rule_id = str(finding.get("rule_id") or "")
    error_code = str(finding.get("error_code") or "")

    if severity == "block":
        return "[ưu tiên sửa] ", False
    if rule_id == "HONG_006" or error_code == "HONG-006":
        return "[chỉ nhắc] ", True
    if source in ("repetition", "address") or rule_id in (
        "ADDR001",
        CAM_005_CROSS_CHAPTER,
        BS_03_SIMILE_REPEAT,
        SOUND_EFFECT_REPEAT,
    ):
        return "[chỉ nhắc] ", True
    if source == "rule" and rule_id:
        rule_obj = resolve_rule(rule_id)
        if rule_obj is not None and (
            rule_obj.kind in ("density", "position") or bool(rule_obj.world_mismatch)
        ):
            return "[chỉ nhắc] ", True
    return "", False


def _is_density_finding(finding: dict[str, Any]) -> bool:
    if str(finding.get("source") or "") != "rule":
        return False
    rule_obj = resolve_rule(str(finding.get("rule_id") or ""))
    return rule_obj is not None and rule_obj.kind == "density"


def _group_meta_for_finding(finding: dict[str, Any]) -> tuple[str, str, str]:
    """Trả (group_key, problem_description, fix_hint) dùng một lần cho cả nhóm luật."""
    source = str(finding.get("source") or "")
    rule_id = str(finding.get("rule_id") or "")
    advice = _to_nfc(str(finding.get("advice") or "")).strip() or "Lỗi cần xem lại"
    fix_hint = _fix_hint_for_finding(finding)

    if source == "rule" and rule_id:
        rule_obj = resolve_rule(rule_id)
        if rule_obj is not None:
            problem = _to_nfc(rule_obj.advice).strip() or advice
            return f"rule:{rule_obj.id}", problem, fix_hint
        return f"rule:{rule_id}", advice, fix_hint

    if source == "address" or rule_id == "ADDR001":
        if advice.startswith("Cách gọi"):
            problem = (
                "Cách gọi trong lời thoại chưa nằm trong bảng xưng hô của những người có mặt."
                if "«" in advice
                else advice
            )
            return "address:call", problem, fix_hint
        problem = (
            "Từ xưng hô trong lời thoại chưa nằm trong bảng xưng hô của những người có mặt."
            if "«" in advice
            else advice
        )
        return "address:pronoun", problem, fix_hint

    if rule_id == CAM_005_CROSS_CHAPTER:
        problem = (
            "Cử chỉ lặp lại dày so với hai chương liền trước."
            if "«" in advice
            else advice
        )
        return f"rep:{CAM_005_CROSS_CHAPTER}", problem, fix_hint
    if rule_id == BS_03_SIMILE_REPEAT:
        problem = (
            "Hình ảnh so sánh lặp lại quá ngưỡng qua nhiều chương."
            if "«" in advice
            else advice
        )
        return f"rep:{BS_03_SIMILE_REPEAT}", problem, fix_hint
    if rule_id == SOUND_EFFECT_REPEAT:
        problem = (
            "Tiếng động lặp quá 2 lần trong cùng một chương."
            if "«" in advice
            else advice
        )
        return f"rep:{SOUND_EFFECT_REPEAT}", problem, fix_hint

    return f"{source}:{rule_id or advice}", advice, fix_hint


def _cut_text(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _format_word_tally(entries: list[dict[str, Any]]) -> str:
    """Ghi từng chữ kèm số lần trong chương, chữ gặp nhiều đứng trước."""
    counts: dict[str, int] = {}
    for entry in entries:
        for finding in entry["findings"]:
            word = str(finding["matched_span"]).lower()
            counts[word] = counts.get(word, 0) + 1
    ordered = sorted(counts.items(), key=lambda item: -item[1])
    return ", ".join(f'"{word}"' + (f" {n} lần" if n > 1 else "") for word, n in ordered)


def _pick_samples(items: list[Any], size: int) -> list[Any]:
    """Lấy các mục rải đều từ đầu tới cuối danh sách."""
    return [items[round(j * (len(items) - 1) / (size - 1))] for j in range(size)]


def _finding_group_sort_key(g_key: str, group: dict[str, Any]) -> tuple[int, str]:
    """Luật phải sửa đứng trước, rồi các luật khác theo mã; xưng hô và lặp liên chương đứng cuối."""
    if not g_key.startswith("rule:"):
        return (2, "")
    return (0 if group["prefix"].startswith("[ưu tiên sửa]") else 1, g_key)


def _build_findings_block_and_marks(
    draft_content: str,
    findings: list[dict[str, Any]],
    *,
    patch_mode: bool = False,
) -> tuple[str, dict[str, dict[str, Any]]]:
    """Dựng khối 'Chỗ máy đã đánh dấu' gom theo luật và bản đồ M-<n> (khi patch_mode=True)."""
    if not findings:
        return "", {}
    nfc = _to_nfc(draft_content)
    match_copy = normalize_text(draft_content)
    slices = _build_part_slices(nfc, match_copy)
    para_spans = _build_nfc_para_spans(nfc) if patch_mode else []

    ordered = sorted(
        enumerate(findings),
        key=lambda pair: (
            int(pair[1]["start_offset"]) if pair[1].get("start_offset") is not None else 10**9,
            int(pair[1]["end_offset"]) if pair[1].get("end_offset") is not None else 10**9,
            pair[0],
        ),
    )

    group_order: list[str] = []
    groups: dict[str, dict[str, Any]] = {}
    for _, item in ordered:
        g_key, problem, fix_hint = _group_meta_for_finding(item)
        prefix, remind_only = _classify_finding_authority(item)
        sentence = _extract_sentence_for_offset(
            nfc,
            slices,
            item.get("start_offset"),
            item.get("end_offset"),
            str(item.get("excerpt") or ""),
        )
        matched_span = _extract_matched_span(
            nfc,
            item.get("start_offset"),
            item.get("end_offset"),
        )
        para_num = (
            _find_para_for_offset(para_spans, int(item["start_offset"]))
            if patch_mode and item.get("start_offset") is not None
            else None
        )
        dedup_key = (para_num, sentence)
        finding_meta = {
            "rule_id": str(item.get("rule_id") or ""),
            "error_code": item.get("error_code"),
            "severity": str(item.get("severity") or "observe"),
            "start_offset": item.get("start_offset"),
            "end_offset": item.get("end_offset"),
            "matched_span": matched_span,
            "excerpt": _to_nfc(str(item.get("excerpt") or "")).strip(),
        }
        span_seen_key = (
            item.get("start_offset"),
            item.get("end_offset"),
            matched_span,
        )

        grp = groups.get(g_key)
        if grp is None:
            grp = {
                "prefix": prefix,
                "remind_only": remind_only,
                "problem": problem,
                "fix_hint": fix_hint,
                "is_density": _is_density_finding(item),
                "entries_by_key": {},
                "entries": [],
            }
            groups[g_key] = grp
            group_order.append(g_key)

        existing_entry = grp["entries_by_key"].get(dedup_key)
        if existing_entry is None:
            entry = {
                "para": para_num,
                "sentence": sentence,
                "matched_spans": [matched_span] if matched_span else [],
                "seen_spans": {span_seen_key},
                "rule_id": finding_meta["rule_id"],
                "error_code": finding_meta["error_code"],
                "severity": finding_meta["severity"],
                "findings": [finding_meta],
            }
            grp["entries_by_key"][dedup_key] = entry
            grp["entries"].append(entry)
        else:
            if matched_span and matched_span not in existing_entry["matched_spans"]:
                existing_entry["matched_spans"].append(matched_span)
            if span_seen_key not in existing_entry["seen_spans"]:
                existing_entry["seen_spans"].add(span_seen_key)
                existing_entry["findings"].append(finding_meta)

    lines = ["## Chỗ máy đã đánh dấu"]
    marked_items: dict[str, dict[str, Any]] = {}
    mark_counter = 0

    if not patch_mode:
        group_order.sort(key=lambda key: _finding_group_sort_key(key, groups[key]))

    for g_key in group_order:
        grp = groups[g_key]
        entries = grp["entries"]
        extra = ""
        if not patch_mode:
            rule_id = g_key.removeprefix("rule:")
            if rule_id in _WORD_TALLY_RULE_IDS:
                extra = f" Cả chương: {_format_word_tally(entries)}."
                entries = []
            elif grp["is_density"] and len(entries) > _FINDING_SAMPLE_SIZE:
                total = sum(len(entry["findings"]) for entry in entries)
                extra = f" Cả chương {total} chỗ, nêu {_FINDING_SAMPLE_SIZE} chỗ làm mẫu."
                entries = _pick_samples(entries, _FINDING_SAMPLE_SIZE)
        lines.append(f"- {grp['prefix']}{grp['problem']}{extra} → {grp['fix_hint']}")
        for entry in entries:
            sentence = entry["sentence"]
            matched_spans = entry["matched_spans"]
            if not patch_mode:
                # Chỗ bị báo dài hơn một câu (lượt thoại dài) thì dẫn từ đầu chỗ ấy
                sentence = _cut_text(
                    max([sentence, *matched_spans], key=len), _FINDING_SENTENCE_MAX_CHARS
                )
                matched_spans = [_cut_text(sp, _FINDING_SPAN_MAX_CHARS) for sp in matched_spans]
            span_part = (
                " (" + ", ".join(f"«{sp}»" for sp in matched_spans) + ")"
                if matched_spans
                else ""
            )
            if patch_mode:
                mark_counter += 1
                m_id = f"M-{mark_counter}"
                para_num = entry["para"]
                para_part = f"[{para_num}] " if para_num is not None else ""
                lines.append(f'  - {m_id} {para_part}"{sentence}"{span_part}')
                marked_items[m_id] = {
                    "id": m_id,
                    "rule_id": entry["rule_id"],
                    "error_code": entry["error_code"],
                    "severity": entry["severity"],
                    "label": grp["prefix"].strip(),
                    "remind_only": grp["remind_only"],
                    "para": para_num,
                    "sentence": sentence,
                    "matched_span": matched_spans[0] if matched_spans else "",
                    "matched_spans": list(matched_spans),
                    "findings": list(entry["findings"]),
                }
            else:
                lines.append(f'  - "{sentence}"{span_part}')

    text = "\n".join(lines) if len(lines) > 1 else ""
    return text, marked_items


def _format_findings_block(
    draft_content: str,
    findings: list[dict[str, Any]],
    *,
    patch_mode: bool = False,
) -> str:
    block_text, _ = _build_findings_block_and_marks(
        draft_content, findings, patch_mode=patch_mode
    )
    return block_text


_STYLE_AVOID_PAIR_INTRO = (
    'Cặp tránh và dùng thay riêng của truyện này. Tác giả ghi các cặp dưới đây. '
    'Gặp chữ ở vế "Tránh" trong bản nháp thì sửa theo vế "Dùng thay" hoặc theo ghi chú. '
    'Các cặp này được ưu tiên hơn ví dụ trong sổ tay.'
)


def _build_style_avoid_pairs_block(connection: sqlite3.Connection, book_id: int) -> str:
    pairs = list_style_avoid_pairs(connection, book_id)
    if not pairs:
        return ""
    lines = [_STYLE_AVOID_PAIR_INTRO, ""]
    for pair in pairs:
        avoid = _to_nfc(str(pair.get("avoid_text") or "")).strip()
        if not avoid:
            continue
        prefer = _to_nfc(str(pair.get("prefer_text") or "")).strip()
        note = _to_nfc(str(pair.get("note") or "")).strip()
        row = f"– Tránh: {avoid}"
        if prefer:
            row += f" → Dùng thay: {prefer}"
        if note:
            row += f" (Ghi chú: {note})"
        lines.append(row)
    return "\n".join(lines) if len(lines) > 2 else ""


_REFINE_BUILDER_GROUPS: frozenset[str] = frozenset(
    {
        "role_prompt",
        "pov_directive",
        *ROLE_PACKET_SPECS["refine"]["world_groups"],
        "style_note",
        "style_avoid_pairs",
        "style_handbook",
        "chapter_outline",
        "writing_brief",
        "overused_phrases",
        "draft_text",
        "retry_prompt",
        "task_prompt",
        "machine_findings",
    }
)
_register_role_builder_groups("refine", _REFINE_BUILDER_GROUPS)


def build_refine_input(
    connection: sqlite3.Connection,
    chapter_id: int,
    preset: dict[str, Any] | None = None,
    *,
    chapter_version_id: int | None = None,
    handbook_examples: dict[str, str] | None = None,
    retry_reason: str | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Dựng trọn gói đầu vào cho vai refine (chỉ đọc, không gọi AI), trả các khối và số ký tự."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(chapter["book_id"])
    target_cv_id = (
        int(chapter_version_id)
        if chapter_version_id is not None
        else chapter.get("current_chapter_version_id")
    )
    if target_cv_id is None:
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Chương chưa có nội dung để sửa văn."),
            "kt_refine_empty",
            {"n": int(chapter["number"])},
        )

    version = get_chapter_version(connection, int(target_cv_id))
    if version is None or int(version["chapter_id"]) != int(chapter_id):
        from app.api import _tag_error

        raise _tag_error(
            ValueError(f"Không tìm thấy phiên bản hợp lệ có id={target_cv_id}."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )
    draft_content = str(version.get("content") or "")
    if not draft_content.strip():
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Chương chưa có nội dung để sửa văn."),
            "kt_refine_empty",
            {"n": int(chapter["number"])},
        )

    eff_preset = get_effective_preset(connection, book_id) if preset is None else preset
    refine_unit = str(eff_preset.get("refine_unit") or "chapter")
    is_patch_mode = refine_unit == "patch"
    profile = get_setting_profile(connection, book_id) or {}
    _, char_by_id = _load_active_char_map(connection, chapter_id)
    names_by_char_id = {cid: _to_nfc(str(c["name"])) for cid, c in char_by_id.items()}
    clean_preset = _sanitize_draft_preset(eff_preset, names_by_char_id)

    # 1. Lời dặn vai refine (+ lời dặn bổ sung preset)
    prompt_file = "refine_patch.md" if is_patch_mode else "refine.md"
    refine_md_text, _ = load_prompt_file(prompt_file)
    block_role_prompt = build_role_prompt("refine", [refine_md_text], clean_preset)

    # 2. Cặp tránh và dùng thay của sách + Sổ tay văn phong đã chèn 6 cặp ví dụ
    block_avoid_pairs = _build_style_avoid_pairs_block(connection, book_id)
    chosen_examples = _select_handbook_examples(handbook_examples, rng=rng)
    handbook_template, _ = load_prompt_file("style_handbook.md")
    block_style_handbook = _render_style_handbook(handbook_template, chosen_examples)

    # 3. Khối thế giới theo bảng khai (mặc định: Câu dặn bối cảnh)
    world_blocks = build_world_blocks_for_role(
        connection,
        "refine",
        book_id,
        profile=profile,
        names_by_char_id=names_by_char_id,
    )

    # 4. Văn phong của truyện (book)
    block_style_note = _build_style_note_block(eff_preset, names_by_char_id)

    # 5-6. Dàn ý đã duyệt & Bản giao trọn (dùng chung helper với draft.py; thiếu thì bỏ khối)
    plan = get_chapter_plan(connection, chapter_id)
    approved_outline = plan.get("outline_json") if plan is not None else None
    missing_outline = not isinstance(approved_outline, dict)
    missing_brief = False
    if not missing_outline:
        assert isinstance(approved_outline, dict)
        brief_dict, block_brief = _build_brief_block(
            connection, chapter_id, approved_outline, plan=plan
        )
        block_outline = _build_outline_block(
            connection,
            chapter,
            approved_outline,
            brief_dict,
            profile,
            names_by_char_id,
        )
    else:
        block_outline = ""
        saved_brief_text = plan.get("brief_text") if plan is not None else None
        if isinstance(saved_brief_text, str) and saved_brief_text.strip():
            block_brief = _to_nfc(saved_brief_text).strip()
        else:
            block_brief = ""
            missing_brief = True

    # 7. Đã dùng nhiều ở các chương trước (nguyên từ get_overused_items, không lọc tên)
    overused_items = get_overused_items(connection, chapter_id)
    block_overused = _format_overused_block(overused_items, names_by_char_id)

    # 8. Bản nháp (chế độ vá đánh số đoạn [n] )
    if is_patch_mode:
        block_draft = f"## Bản nháp\n{_number_draft_paragraphs(draft_content)}"
    else:
        block_draft = f"## Bản nháp\n{_to_nfc(draft_content).strip()}"

    # 9. Chỗ máy đã đánh dấu (lọc dismissed, gom theo luật, chế độ vá thêm mã M-<n> và số đoạn)
    findings = _load_or_scan_draft_findings(
        connection, chapter, int(target_cv_id), draft_content
    )
    block_findings, marked_items = _build_findings_block_and_marks(
        draft_content, findings, patch_mode=is_patch_mode
    )

    # 10. Câu gọi lại (nếu có), câu nhiệm vụ và phát hiện máy (cuối phần thay đổi)
    retry_tmpl = _REFINE_PATCH_RETRY_PROMPT if is_patch_mode else _REFINE_RETRY_PROMPT
    block_retry = (
        retry_tmpl.replace("{ly_do_truot_chot}", _to_nfc(retry_reason).strip())
        if isinstance(retry_reason, str) and retry_reason.strip()
        else ""
    )
    block_task = _REFINE_PATCH_TASK_PROMPT if is_patch_mode else _REFINE_TASK_PROMPT

    spec_meta = {item["group"]: item for item in ROLE_PACKET_SPECS["refine"]["groups"]}

    def _blk(group: str, content: str) -> ContextBlock:
        if group not in _REFINE_BUILDER_GROUPS:
            from app.api import _tag_error

            raise _tag_error(
                ValueError(f"Nhóm '{group}' chưa được khai trong _REFINE_BUILDER_GROUPS."),
                "er_app_file_broken",
            )
        m = spec_meta[group]
        return ContextBlock(
            group=group,
            stability=str(m["stability"]),
            content=content,
            droppable=bool(m["droppable"]),
            label=str(m["label"]),
        )

    pkt_blocks: list[ContextBlock] = [
        _blk("role_prompt", block_role_prompt),
        _blk("pov_directive", _build_pov_block(profile, char_by_id)),
    ]
    pkt_blocks.extend(world_blocks)
    if block_style_note.strip():
        pkt_blocks.append(_blk("style_note", block_style_note))
    if block_avoid_pairs.strip():
        pkt_blocks.append(_blk("style_avoid_pairs", block_avoid_pairs))
    if block_style_handbook.strip():
        pkt_blocks.append(_blk("style_handbook", block_style_handbook))
    if block_outline.strip():
        pkt_blocks.append(_blk("chapter_outline", block_outline))
    if block_brief.strip():
        pkt_blocks.append(_blk("writing_brief", block_brief))
    if block_overused.strip():
        pkt_blocks.append(_blk("overused_phrases", block_overused))
    if block_draft.strip():
        pkt_blocks.append(_blk("draft_text", block_draft))
    if block_retry.strip():
        pkt_blocks.append(_blk("retry_prompt", block_retry))
    if block_task.strip():
        pkt_blocks.append(_blk("task_prompt", block_task))
    if block_findings.strip():
        pkt_blocks.append(_blk("machine_findings", block_findings))

    packet = assemble_role_packet("refine", pkt_blocks)

    _group_to_legacy_name = {
        "role_prompt": "role_prompt",
        "pov_directive": "pov_directive",
        "setting_clauses": "setting_clauses",
        "style_note": "style_note",
        "style_avoid_pairs": "style_avoid_pairs",
        "style_handbook": "style_handbook",
        "chapter_outline": "outline",
        "writing_brief": "brief",
        "overused_phrases": "overused_items",
        "draft_text": "draft_text",
        "retry_prompt": "retry",
        "task_prompt": "task",
        "machine_findings": "findings",
    }
    kept_blocks: list[dict[str, Any]] = [
        {
            "name": _group_to_legacy_name[b.group],
            "group": b.group,
            "stability": b.stability,
            "chars": b.chars,
            "text": b.content,
        }
        for b in packet.blocks
        if b.status in ("sent", "trimmed") and b.content
    ]

    full_text = packet.text
    budget_chars = _resolve_refine_budget(eff_preset)
    return {
        "text": full_text,
        "messages": packet.messages,
        "packet": packet,
        "packet_log": packet.packet_log,
        "total_chars": len(full_text),
        "budget_chars": budget_chars,
        "over_budget": len(full_text) > budget_chars,
        "blocks": kept_blocks,
        "handbook_examples": chosen_examples,
        "missing_outline": missing_outline,
        "missing_brief": missing_brief,
        "chapter_version_id": int(target_cv_id),
        "refine_unit": refine_unit,
        "marked_items": marked_items,
    }


def build_refine_packet(
    connection: sqlite3.Connection,
    chapter_id: int,
    preset: dict[str, Any] | None = None,
    *,
    chapter_version_id: int | None = None,
    handbook_examples: dict[str, str] | None = None,
    retry_reason: str | None = None,
    rng: random.Random | None = None,
) -> RolePacket:
    """Ráp gói đầu vào có nhãn và nhật ký cho vai refine."""
    return build_refine_input(
        connection,
        chapter_id,
        preset,
        chapter_version_id=chapter_version_id,
        handbook_examples=handbook_examples,
        retry_reason=retry_reason,
        rng=rng,
    )["packet"]


def build_refine_prompt(
    connection: sqlite3.Connection,
    chapter_id: int,
    preset: dict[str, Any] | None = None,
    *,
    chapter_version_id: int | None = None,
    handbook_examples: dict[str, str] | None = None,
    retry_reason: str | None = None,
    rng: random.Random | None = None,
) -> str:
    """Ráp toàn bộ đầu vào cho vai refine thành một chuỗi."""
    return str(
        build_refine_input(
            connection,
            chapter_id,
            preset,
            chapter_version_id=chapter_version_id,
            handbook_examples=handbook_examples,
            retry_reason=retry_reason,
            rng=rng,
        )["text"]
    )


def split_refine_output(raw_text: str) -> tuple[str, list[dict[str, Any]]]:
    """Tách phần chương và các dòng ghi chú sau ===GHI CHÚ=== thành danh sách finding."""
    nfc = _to_nfc(raw_text).replace("\r\n", "\n")
    lines = nfc.split("\n")
    sep_idx: int | None = None
    for idx, line in enumerate(lines):
        if line.strip() == "===GHI CHÚ===":
            sep_idx = idx
            break

    if sep_idx is None:
        return nfc.strip(), []

    clean_chapter = "\n".join(lines[:sep_idx]).strip()
    note_findings: list[dict[str, Any]] = []
    for raw_note in lines[sep_idx + 1 :]:
        stripped = raw_note.strip()
        if not stripped:
            continue
        candidate = _NOTE_BULLET_PREFIX_RE.sub("", stripped, count=1).strip()
        matched_spec: tuple[str, str, str] | None = None
        for label_prefix, sev, rule_id in _REFINE_NOTE_SPECS:
            if candidate.startswith(label_prefix):
                matched_spec = (label_prefix, sev, rule_id)
                break

        if matched_spec is not None:
            _, sev, rule_id = matched_spec
            advice_text = _strip_refine_note_prefix(candidate)
        else:
            sev = "observe"
            rule_id = "REFINE_NOTE_OTHER"
            advice_text = stripped

        note_findings.append(
            {
                "source": "refine",
                "rule_id": rule_id,
                "error_code": None,
                "severity": sev,
                "start_offset": None,
                "end_offset": None,
                "excerpt": "",
                "advice": _to_nfc(advice_text),
            }
        )
    return clean_chapter, note_findings


def _count_content_paragraphs(text: str) -> int:
    parts = split_text_parts(text)
    indices = {
        int(p["paragraph_index"])
        for p in parts
        if not (p.get("text_part") == "outside_story" and p.get("text") == "***")
    }
    return len(indices)


def _is_sentence_initial_match(text: str, start_idx: int) -> bool:
    idx = start_idx - 1
    while idx >= 0 and text[idx] in (" ", "\t"):
        idx -= 1
    if idx < 0:
        return True
    return text[idx] in ("\n", ".", "!", "?", "…", "“", '"', ":", "—", "-")


def _compile_known_term_pattern(term: str) -> tuple[re.Pattern[str], bool] | None:
    norm_term = _to_nfc(term).strip()
    if not norm_term:
        return None
    words = norm_term.split()
    if not words:
        return None

    is_single_pronoun_alias = (
        len(words) == 1 and words[0].lower() in _SINGLE_WORD_PRONOUN_ALIASES
    )

    if len(words) >= 2 and words[0].lower() in _COMMON_HONORIFICS and any(
        any(ch.isupper() for ch in w) for w in words[1:]
    ):
        first_pat = re.escape(words[0])
        rest_pats = [re.escape(w) for w in words[1:]]
        pattern_src = (
            rf"(?<!\w)(?i:{first_pat})\s+"
            + r"\s+".join(rest_pats)
            + r"(?!\w)"
        )
        return re.compile(pattern_src), False

    if len(words) >= 2 and any(any(ch.isupper() for ch in w) for w in words[1:]):
        first_pat = re.escape(words[0])
        rest_pats = [re.escape(w) for w in words[1:]]
        pattern_src = (
            rf"(?<!\w)(?i:{first_pat})\s+"
            + r"\s+".join(rest_pats)
            + r"(?!\w)"
        )
        return re.compile(pattern_src), False

    has_upper = any(ch.isupper() for ch in norm_term)
    flags = 0 if has_upper else re.IGNORECASE
    escaped = r"\s+".join(re.escape(w) for w in words)
    return re.compile(rf"(?<!\w){escaped}(?!\w)", flags), is_single_pronoun_alias


def _term_appears_in_text(text: str, term: str) -> bool:
    compiled = _compile_known_term_pattern(term)
    if compiled is None:
        return False
    pattern, single_pronoun_alias = compiled
    for match in pattern.finditer(text):
        if not single_pronoun_alias:
            return True
        if match.group(0)[0].isupper() and not _is_sentence_initial_match(text, match.start()):
            return True
    return False


def _collect_known_book_entities(
    connection: sqlite3.Connection,
    book_id: int,
) -> tuple[list[tuple[str, list[str]]], list[str]]:
    characters: list[tuple[str, list[str]]] = []
    for char_row in list_characters(connection, book_id, include_deleted=False):
        main_name = _to_nfc(str(char_row.get("name") or "")).strip()
        if not main_name:
            continue
        terms = [main_name]
        for alias in char_row.get("aliases") or []:
            if isinstance(alias, str) and alias.strip():
                terms.append(_to_nfc(alias).strip())
        characters.append((main_name, terms))

    places: list[str] = []
    seen_places: set[str] = set()
    for lore_row in list_lore_entries(connection, book_id, include_deleted=False):
        title = _to_nfc(str(lore_row.get("title") or "")).strip()
        if title and title.casefold() not in seen_places:
            seen_places.add(title.casefold())
            places.append(title)

    return characters, places


def _place_title_variants(place_title: str) -> list[str]:
    norm = _to_nfc(place_title).strip()
    if not norm:
        return []
    variants = [norm]
    words = norm.split()
    low_words = [w.casefold() for w in words]
    for prefix in PLACE_TYPE_PREFIXES:
        p_words = prefix.split()
        if len(words) > len(p_words) and low_words[: len(p_words)] == p_words:
            rest_words = words[len(p_words) :]
            if len(rest_words) >= 2:
                variants.append(" ".join(rest_words))
            break
    return variants


def _place_appears_in_text(text: str, place_title: str) -> bool:
    return any(_term_appears_in_text(text, variant) for variant in _place_title_variants(place_title))


def _check_c2_names_and_numbers(
    connection: sqlite3.Connection,
    book_id: int,
    draft_nfc: str,
    new_nfc: str,
) -> tuple[list[str], list[str], list[str]]:
    characters, places = _collect_known_book_entities(connection, book_id)

    missing_names: list[str] = []
    unexpected_names: list[str] = []

    for display_name, terms in characters:
        in_draft = any(_term_appears_in_text(draft_nfc, term) for term in terms)
        in_new = any(_term_appears_in_text(new_nfc, term) for term in terms)
        if in_draft and not in_new:
            missing_names.append(display_name)
        elif not in_draft and in_new:
            unexpected_names.append(display_name)

    for place_title in places:
        in_draft = _place_appears_in_text(draft_nfc, place_title)
        in_new = _place_appears_in_text(new_nfc, place_title)
        if in_draft and not in_new:
            missing_names.append(place_title)
        elif not in_draft and in_new:
            unexpected_names.append(place_title)

    draft_numbers = set(_NUMBER_TOKEN_RE.findall(draft_nfc))
    new_numbers = set(_NUMBER_TOKEN_RE.findall(new_nfc))
    missing_numbers = sorted(draft_numbers - new_numbers)
    return missing_names, unexpected_names, missing_numbers


def _has_dash_dialogue_lines(text: str) -> bool:
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("— ", "-\u0020")):
            return True
    return False


def _count_unbalanced_curly_quote_lines(text: str) -> int:
    count = 0
    for line in text.splitlines():
        balance = 0
        unbalanced = False
        for ch in line:
            if ch == "“":
                balance += 1
            elif ch == "”":
                balance -= 1
                if balance < 0:
                    unbalanced = True
                    break
        if unbalanced or balance != 0:
            count += 1
    return count


def _count_unbalanced_straight_quote_lines(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.count('"') % 2 != 0)


def _check_quote_balance_and_style(
    draft_nfc: str,
    new_nfc: str,
) -> list[str]:
    issues: list[str] = []

    draft_has_curly = "“" in draft_nfc or "”" in draft_nfc
    draft_has_straight = '"' in draft_nfc
    new_has_curly = "“" in new_nfc or "”" in new_nfc
    new_has_straight = '"' in new_nfc

    if draft_has_curly and not draft_has_straight and new_has_straight:
        issues.append('đổi dấu ngoặc kép từ “…” sang "..."')
    if draft_has_straight and not draft_has_curly and new_has_curly:
        issues.append('đổi dấu ngoặc kép từ "..." sang “…”')

    if (
        (draft_has_curly or draft_has_straight)
        and not _has_dash_dialogue_lines(draft_nfc)
        and _has_dash_dialogue_lines(new_nfc)
    ):
        issues.append("đổi lời thoại sang gạch đầu dòng")

    if (
        _count_unbalanced_curly_quote_lines(new_nfc)
        > _count_unbalanced_curly_quote_lines(draft_nfc)
    ):
        issues.append("ngoặc kép “…” không đóng mở cân xứng")

    if (
        _count_unbalanced_straight_quote_lines(new_nfc)
        > _count_unbalanced_straight_quote_lines(draft_nfc)
    ):
        issues.append('dấu ngoặc kép "..." thiếu đóng hoặc mở')

    return issues


def _count_unbalanced_thought_lines(text: str) -> int:
    count = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped == "***":
            continue
        if "*" not in line:
            continue
        bold_pairs = _find_bold_pairs(line)
        if bold_pairs:
            chars = list(line)
            for open_start, _, _, close_end in bold_pairs:
                for idx in range(open_start, close_end):
                    chars[idx] = "x"
            masked = "".join(chars)
        else:
            masked = line

        runs = _star_runs(masked)
        if (
            any(r_end - r_start != 1 for r_start, r_end in runs)
            or len(runs) % 2 != 0
            or len(_find_thought_ranges(line)) * 2 != len(runs)
        ):
            count += 1
    return count


def _has_unbalanced_thoughts(text: str) -> bool:
    return _count_unbalanced_thought_lines(text) > 0


def _has_unclosed_system_line(text: str) -> bool:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and not stripped.endswith("]"):
            return True
    return False


def _scan_all_style_findings_in_memory(
    connection: sqlite3.Connection,
    chapter: dict[str, Any],
    content: str,
    *,
    reference_cv_id: int | None = None,
    story_terms: list[tuple[str, str]] | None = None,
) -> tuple[list[Any], int]:
    book_id = int(chapter["book_id"])
    chapter_id = int(chapter["id"])
    chapter_number = int(chapter["number"])
    summarized_cv_id = (
        int(chapter["summarized_chapter_version_id"])
        if chapter.get("summarized_chapter_version_id") is not None
        else None
    )
    profile = get_setting_profile(connection, book_id)
    chapter_ctx = get_chapter_context(connection, chapter_id)
    story_layer = str(chapter_ctx.get("story_layer") or "main")
    eff_preset = get_effective_preset(connection, book_id)
    target_words = int(eff_preset.get("chapter_length_words", 3000))
    resolved_story_terms = (
        collect_book_story_name_terms(connection, book_id)
        if story_terms is None
        else story_terms
    )

    rule_report = check_text(
        content,
        setting_profile=profile,
        story_layer=story_layer,
        target_words=target_words,
        story_terms=resolved_story_terms,
        **get_style_check_options(eff_preset),
    )
    addr_findings = check_chapter_address(
        connection,
        chapter_id,
        reference_cv_id if reference_cv_id is not None else -1,
        content,
    )
    _, rep_findings = _scan_chapter_repetition_findings(
        connection,
        chapter_id=chapter_id,
        book_id=book_id,
        chapter_number=chapter_number,
        summarized_cv_id=summarized_cv_id,
        content=content,
        reference_cv_id=reference_cv_id,
    )
    combined = [*rule_report.findings, *addr_findings, *rep_findings]
    return combined, rule_report.words


def _block_code_key_for_finding(item: Any) -> str:
    if isinstance(item, dict):
        code = str(item.get("error_code") or "").strip()
        rule_id = str(item.get("rule_id") or "").strip()
    else:
        code = str(getattr(item, "error_code", "") or "").strip()
        rule_id = str(getattr(item, "rule_id", "") or "").strip()
    if code and code != "V0":
        return code
    return rule_id or "UNKNOWN"


def _count_errors_in_memory(
    connection: sqlite3.Connection,
    chapter: dict[str, Any],
    content: str,
    *,
    reference_cv_id: int | None = None,
    story_terms: list[tuple[str, str]] | None = None,
) -> tuple[int, int, float, float, int]:
    combined, words = _scan_all_style_findings_in_memory(
        connection,
        chapter,
        content,
        reference_cv_id=reference_cv_id,
        story_terms=story_terms,
    )
    block_cnt = sum(1 for f in combined if f.severity == "block")
    observe_cnt = sum(1 for f in combined if f.severity == "observe")
    block_rate, observe_rate = compute_finding_rates(combined, words)
    return block_cnt, observe_cnt, block_rate, observe_rate, words


def check_refine_gates(
    connection: sqlite3.Connection,
    chapter_id: int,
    draft_text: str,
    refined_text: str,
    *,
    finish_reason: str | None = "stop",
    reference_cv_id: int | None = None,
    draft_error_counts: tuple[int, int] | None = None,
    check_c5: bool = False,
    draft_block_codes: set[str] | None = None,
    story_terms: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Chạy bốn chốt C1-C4 (kèm C5 ở chế độ vá và kiểm bị cắt) trên bản sửa đã tách ghi chú."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    book_id = int(chapter["book_id"])

    draft_nfc = _to_nfc(draft_text).replace("\r\n", "\n")
    new_nfc = _to_nfc(refined_text).replace("\r\n", "\n")

    errors: list[dict[str, str]] = []
    if "\ufffd" in new_nfc:
        from app.storage.library import ENCODING_CORRUPTION_MESSAGE

        errors.append({"code": "encoding", "message": ENCODING_CORRUPTION_MESSAGE})

    truncated = finish_reason == "length"
    if truncated:
        errors.append(
            {
                "code": "RF_TRUNCATED",
                "message": "bản sửa bị cắt giữa chừng do chạm trần token đầu ra",
            }
        )

    draft_parts = split_text_parts(draft_nfc)
    new_parts = split_text_parts(new_nfc)
    draft_dlg = sum(1 for p in draft_parts if p["text_part"] == "dialogue")
    new_dlg = sum(1 for p in new_parts if p["text_part"] == "dialogue")

    # C1: Độ dài (85%-120% số chữ, hoặc từ 70% khi còn đủ đoạn và lời thoại; số đoạn >= 70%)
    draft_words = count_words(draft_nfc)
    new_words = count_words(new_nfc)
    word_ratio = (new_words / draft_words) if draft_words > 0 else 1.0
    draft_paragraphs = _count_content_paragraphs(draft_nfc)
    new_paragraphs = _count_content_paragraphs(new_nfc)
    paragraph_ratio = (
        (new_paragraphs / draft_paragraphs) if draft_paragraphs > 0 else 1.0
    )

    dialogue_ratio = (new_dlg / draft_dlg) if draft_dlg > 0 else 1.0
    keeps_content = (
        min(paragraph_ratio, dialogue_ratio) >= REFINE_SHORT_MIN_CONTENT_RATIO - 1e-9
        and not _DASH_DIALOGUE_RE.search(draft_nfc)
    )
    min_word_ratio = REFINE_SHORT_MIN_WORD_RATIO if keeps_content else REFINE_MIN_WORD_RATIO

    c1_reasons: list[str] = []
    if draft_words > 0:
        pct_words = round(word_ratio * 100)
        if word_ratio < min_word_ratio - 1e-9:
            c1_reasons.append(
                f"bản sửa chỉ dài {pct_words}% bản nháp ({new_words}/{draft_words} chữ), "
                f"cần từ {round(min_word_ratio * 100)}% tới {round(REFINE_MAX_WORD_RATIO * 100)}%"
            )
        elif word_ratio > REFINE_MAX_WORD_RATIO + 1e-9:
            c1_reasons.append(
                f"bản sửa dài tới {pct_words}% bản nháp ({new_words}/{draft_words} chữ), "
                f"cần từ {round(min_word_ratio * 100)}% tới {round(REFINE_MAX_WORD_RATIO * 100)}%"
            )
    if draft_paragraphs > 0 and paragraph_ratio < REFINE_MIN_PARAGRAPH_RATIO - 1e-9:
        pct_para = round(paragraph_ratio * 100)
        c1_reasons.append(
            f"số đoạn chỉ còn {pct_para}% bản nháp ({new_paragraphs}/{draft_paragraphs} đoạn), "
            f"cần ít nhất {round(REFINE_MIN_PARAGRAPH_RATIO * 100)}%"
        )

    c1_passed = not c1_reasons and bool(new_nfc.strip())
    if not new_nfc.strip() and not c1_reasons:
        c1_reasons.append("bản sửa rỗng")
    if not c1_passed:
        errors.append({"code": "RF1", "message": "; ".join(c1_reasons)})

    # C2: Tên nhân vật/địa danh đã biết và con số
    missing_names, unexpected_names, missing_numbers = _check_c2_names_and_numbers(
        connection, book_id, draft_nfc, new_nfc
    )
    c2_reasons: list[str] = []
    if missing_names:
        c2_reasons.append(f"làm mất tên có trong bản nháp ({', '.join(missing_names)})")
    if unexpected_names:
        c2_reasons.append(f"tự thêm tên không có trong bản nháp ({', '.join(unexpected_names)})")
    if missing_numbers:
        c2_reasons.append(f"làm mất con số ({', '.join(missing_numbers)})")

    c2_passed = not c2_reasons
    if not c2_passed:
        errors.append({"code": "RF2", "message": "; ".join(c2_reasons)})

    # C3: Thoại và các dấu trình bày
    draft_sys = sum(1 for p in draft_parts if p["text_part"] == "system_text")
    new_sys = sum(1 for p in new_parts if p["text_part"] == "system_text")
    draft_written = sum(1 for p in draft_parts if p["text_part"] == "written_text")
    new_written = sum(1 for p in new_parts if p["text_part"] == "written_text")
    draft_thought = sum(1 for p in draft_parts if p["text_part"] == "thought")
    new_thought = sum(1 for p in new_parts if p["text_part"] == "thought")
    draft_breaks = sum(1 for line in draft_nfc.splitlines() if line.strip() == "***")
    new_breaks = sum(1 for line in new_nfc.splitlines() if line.strip() == "***")
    draft_scenes = len(split_chapter_scenes(draft_nfc))
    new_scenes = len(split_chapter_scenes(new_nfc))

    c3_reasons: list[str] = []
    c3_reasons.extend(_check_quote_balance_and_style(draft_nfc, new_nfc))

    if draft_dlg == 0:
        if new_dlg != 0:
            c3_reasons.append(f"tự thêm {new_dlg} lời thoại khi bản nháp không có thoại")
    else:
        max_dlg_delta = max(
            float(REFINE_MIN_DIALOGUE_TOLERANCE),
            draft_dlg * REFINE_MAX_DIALOGUE_DELTA_RATIO,
        )
        if new_dlg == 0 or abs(new_dlg - draft_dlg) > max_dlg_delta + 1e-9:
            c3_reasons.append(
                f"số lời thoại lệch từ {draft_dlg} thành {new_dlg} câu (chỉ được lệch tối đa 20%)"
            )

    if new_sys != draft_sys:
        c3_reasons.append(f"số khối […] đổi từ {draft_sys} thành {new_sys}")
    elif not _has_unclosed_system_line(draft_nfc) and _has_unclosed_system_line(new_nfc):
        c3_reasons.append("dấu […] bị thiếu ngoặc đóng")

    if new_written != draft_written:
        c3_reasons.append(f"số khối trích dẫn '> ' đổi từ {draft_written} thành {new_written}")

    if _count_unbalanced_thought_lines(new_nfc) > _count_unbalanced_thought_lines(
        draft_nfc
    ):
        c3_reasons.append("dấu suy nghĩ *…* không đóng mở cân xứng")
    elif draft_thought == 0 and new_thought > 0:
        c3_reasons.append(f"tự thêm {new_thought} khối suy nghĩ *…* khi bản nháp không có")
    elif draft_thought > 0:
        max_thought_delta = max(
            float(REFINE_MIN_THOUGHT_TOLERANCE),
            draft_thought * REFINE_MAX_THOUGHT_DELTA_RATIO,
        )
        if new_thought == 0 or abs(new_thought - draft_thought) > max_thought_delta + 1e-9:
            c3_reasons.append(
                f"số khối suy nghĩ *…* lệch từ {draft_thought} thành {new_thought}"
            )

    if new_breaks != draft_breaks or new_scenes != draft_scenes:
        c3_reasons.append(
            f"số cảnh/dòng ngắt '***' đổi từ {draft_scenes} ({draft_breaks} dấu '***') "
            f"thành {new_scenes} ({new_breaks} dấu '***')"
        )

    c3_passed = not c3_reasons
    if not c3_passed:
        errors.append({"code": "RF3", "message": "; ".join(c3_reasons)})

    # C4: Số block <= bản nháp và tổng block + observe không tăng (hai bản đếm cùng cách, cùng bộ lọc tên gọi)
    resolved_story_terms = (
        collect_book_story_name_terms(connection, book_id)
        if story_terms is None
        else story_terms
    )
    if draft_error_counts is None:
        draft_findings_list, _ = _scan_all_style_findings_in_memory(
            connection,
            chapter,
            draft_nfc,
            reference_cv_id=reference_cv_id,
            story_terms=resolved_story_terms,
        )
        draft_block = sum(1 for f in draft_findings_list if f.severity == "block")
        draft_observe = sum(1 for f in draft_findings_list if f.severity == "observe")
        resolved_draft_codes = (
            set(draft_block_codes)
            if draft_block_codes is not None
            else {
                _block_code_key_for_finding(f)
                for f in draft_findings_list
                if f.severity == "block"
            }
        )
    else:
        draft_block, draft_observe = draft_error_counts
        if draft_block_codes is not None:
            resolved_draft_codes = set(draft_block_codes)
        elif check_c5:
            draft_findings_list, _ = _scan_all_style_findings_in_memory(
                connection,
                chapter,
                draft_nfc,
                reference_cv_id=reference_cv_id,
                story_terms=resolved_story_terms,
            )
            resolved_draft_codes = {
                _block_code_key_for_finding(f)
                for f in draft_findings_list
                if f.severity == "block"
            }
        else:
            resolved_draft_codes = set()

    new_findings_list, _ = _scan_all_style_findings_in_memory(
        connection,
        chapter,
        new_nfc,
        reference_cv_id=reference_cv_id,
        story_terms=resolved_story_terms,
    )
    new_block = sum(1 for f in new_findings_list if f.severity == "block")
    new_observe = sum(1 for f in new_findings_list if f.severity == "observe")
    new_block_rate, new_observe_rate = compute_finding_rates(new_findings_list, new_words)

    draft_total = draft_block + draft_observe
    new_total = new_block + new_observe
    c4_reasons: list[str] = []
    if new_block > draft_block:
        c4_reasons.append(
            f"bản sửa có {new_block} lỗi ưu tiên sửa so với {draft_block} lỗi ở bản nháp"
        )
    if new_total > draft_total:
        c4_reasons.append(
            f"tổng lỗi văn phong tăng từ {draft_total} lên {new_total} lỗi"
        )

    c4_passed = not c4_reasons
    if not c4_passed:
        errors.append({"code": "RF4", "message": "; ".join(c4_reasons)})

    gates_summary: dict[str, Any] = {
        "C1": {
            "passed": c1_passed,
            "draft_words": draft_words,
            "new_words": new_words,
            "word_ratio": round(word_ratio, 4),
            "draft_paragraphs": draft_paragraphs,
            "new_paragraphs": new_paragraphs,
            "paragraph_ratio": round(paragraph_ratio, 4),
        },
        "C2": {
            "passed": c2_passed,
            "missing_names": missing_names,
            "unexpected_names": unexpected_names,
            "missing_numbers": missing_numbers,
        },
        "C3": {
            "passed": c3_passed,
            "draft_dialogues": draft_dlg,
            "new_dialogues": new_dlg,
            "draft_system_blocks": draft_sys,
            "new_system_blocks": new_sys,
            "draft_written_blocks": draft_written,
            "new_written_blocks": new_written,
            "draft_thought_blocks": draft_thought,
            "new_thought_blocks": new_thought,
            "draft_scene_breaks": draft_breaks,
            "new_scene_breaks": new_breaks,
            "draft_scenes": draft_scenes,
            "new_scenes": new_scenes,
        },
        "C4": {
            "passed": c4_passed,
            "draft_block": draft_block,
            "new_block": new_block,
            "draft_observe": draft_observe,
            "new_observe": new_observe,
        },
        "truncated": truncated,
    }
    if check_c5:
        new_block_codes = {
            _block_code_key_for_finding(f)
            for f in new_findings_list
            if f.severity == "block"
        }
        added_block_codes = sorted(new_block_codes - resolved_draft_codes)
        c5_passed = not added_block_codes
        gates_summary["C5"] = {
            "passed": c5_passed,
            "new_block_codes": added_block_codes,
        }
        if not c5_passed:
            errors.append(
                {
                    "code": "RF6",
                    "message": "bản vá làm phát sinh lỗi ưu tiên sửa mới mà bản nháp không có",
                }
            )
    return {
        "passed": not errors,
        "truncated": truncated,
        "errors": errors,
        "retry_reason": "; ".join(err["message"] for err in errors),
        "gates": gates_summary,
        "new_rates": {
            "block_per_1000": new_block_rate,
            "observe_per_1000": new_observe_rate,
            "words": new_words,
        },
    }


def _compute_refine_warnings(
    preset: dict[str, Any],
    effective_config: dict[str, Any],
    writing_run_id: int | None = None,
) -> list[dict[str, str]]:
    model_override = None
    if writing_run_id is not None:
        from app.pipeline.writing_run import _get_step_model_override

        model_override = _get_step_model_override(writing_run_id, "refine")

    try:
        _, _, max_tokens, _ = _resolve_role_call_settings(
            "refine",
            preset,
            effective_config,
            model_override=model_override,
        )
    except AIGatewayError:
        return []

    if max_tokens is None:
        return []
    if max_tokens < REFINE_MIN_OUTPUT_TOKENS:
        return [
            {
                "code": "RF5",
                "message": (
                    f"Số token ra tối đa của model vai refine là {max_tokens}, "
                    "dưới 32.000: chương dài có thể bị cắt. Nâng ở màn Cài đặt."
                ),
            }
        ]
    return []


def _build_gate_entry(
    *,
    result: str,
    attempt: int,
    errors: list[dict[str, str]],
    warnings: list[dict[str, str]],
    gates: dict[str, Any],
    draft_rates: dict[str, Any],
    final_rates: dict[str, Any] | None,
    handbook_examples: dict[str, str],
    missing_outline: bool,
    missing_brief: bool,
    over_budget: bool,
    refine_unit: str = "chapter",
    patch_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "gate": "refine",
        "refine_unit": refine_unit,
        "result": result,
        "attempt": attempt,
        "errors": errors,
        "warnings": warnings,
        "gates": gates,
        "draft_rates": draft_rates,
        "final_rates": final_rates,
        "handbook_examples": handbook_examples,
        "missing_outline": missing_outline,
        "missing_brief": missing_brief,
    }
    if refine_unit == "patch":
        meta = patch_meta or {}
        entry["touched_ratio"] = float(meta.get("touched_ratio", 0.0))
        entry["net_added_ratio"] = float(meta.get("net_added_ratio", 0.0))
        entry["patches_applied"] = int(meta.get("patches_applied", 0))
        entry["patches_rejected"] = list(meta.get("patches_rejected") or [])
        entry["no_change"] = list(meta.get("no_change") or [])
        if meta.get("repairs"):
            entry["repairs"] = list(meta["repairs"])
    if over_budget:
        entry["over_budget"] = True
    return entry


def _patch_step_final_rates(
    connection: sqlite3.Connection,
    step_id: int | None,
    final_rates: dict[str, Any],
) -> None:
    if step_id is None:
        return
    try:
        row = connection.execute(
            "SELECT gate_results_json FROM writing_step WHERE id = ?",
            (step_id,),
        ).fetchone()
    except Exception as exc:
        logger.warning("Không đọc được writing_step #%s: %s", step_id, exc)
        return
    if row is None:
        return
    try:
        items = json.loads(row[0] or "[]")
    except json.JSONDecodeError:
        return
    if isinstance(items, list) and items and isinstance(items[0], dict):
        updated = dict(items[0])
        updated["final_rates"] = final_rates
        _update_gate_results(connection, step_id, [updated])


def _resume_already_saved_refine(
    connection: sqlite3.Connection,
    chapter_id: int,
    base_cv_id: int,
    current_ver: dict[str, Any],
    writing_run_id: int,
) -> dict[str, Any]:
    refine_cv_id = int(current_ver["id"])
    check_chapter_version(connection, base_cv_id)
    from app.pipeline.writing_run import _assert_run_step_active

    _assert_run_step_active(connection, writing_run_id, "refining")
    draft_rep = check_chapter_repetition(connection, base_cv_id)
    record_chapter_stat(
        connection,
        base_cv_id,
        block_per_1000=draft_rep.block_per_1000,
        observe_per_1000=draft_rep.observe_per_1000,
    )

    last_step = connection.execute(
        "SELECT id, output_text FROM writing_step "
        "WHERE writing_run_id = ? AND role = 'refine' "
        "ORDER BY id DESC LIMIT 1",
        (writing_run_id,),
    ).fetchone()
    if last_step is not None and isinstance(last_step["output_text"], str):
        cur_source = str(current_ver.get("source") or "")
        if cur_source == "ai_patch":
            existing_notes = connection.execute(
                "SELECT 1 FROM finding WHERE chapter_version_id = ? AND source = 'refine' LIMIT 1",
                (refine_cv_id,),
            ).fetchone()
            if existing_notes is None:
                parsed_patch = parse_refine_patch_output(last_step["output_text"])
                base_ver = get_chapter_version(connection, base_cv_id)
                if parsed_patch["ok"] and base_ver is not None:
                    applied_resume = apply_refine_patches(
                        str(base_ver.get("content") or ""),
                        parsed_patch["patches"],
                        {},
                    )
                    note_findings = _build_patch_note_findings(
                        applied_resume["applied_patches"],
                        parsed_patch["notes"],
                    )
                    try:
                        replace_findings(connection, refine_cv_id, "refine", note_findings)
                        _assert_run_step_active(connection, writing_run_id, "refining")
                        connection.commit()
                    except Exception:
                        if connection.in_transaction:
                            connection.rollback()
                        raise
        else:
            _, note_findings = split_refine_output(last_step["output_text"])
            try:
                replace_findings(connection, refine_cv_id, "refine", note_findings)
                _assert_run_step_active(connection, writing_run_id, "refining")
                connection.commit()
            except Exception:
                if connection.in_transaction:
                    connection.rollback()
                raise

    _assert_run_step_active(connection, writing_run_id, "refining")
    check_chapter_version(connection, refine_cv_id)
    final_rep = check_chapter_repetition(connection, refine_cv_id)
    record_chapter_stat(
        connection,
        refine_cv_id,
        block_per_1000=final_rep.block_per_1000,
        observe_per_1000=final_rep.observe_per_1000,
    )
    final_rates = {
        "block_per_1000": final_rep.block_per_1000,
        "observe_per_1000": final_rep.observe_per_1000,
        "words": final_rep.words,
    }
    if last_step is not None:
        _patch_step_final_rates(connection, int(last_step["id"]), final_rates)

    return {
        "chapter_id": chapter_id,
        "refined": True,
        "skipped": False,
        "result": "passed",
        "draft_chapter_version_id": base_cv_id,
        "chapter_version_id": refine_cv_id,
        "draft_rates": {
            "block_per_1000": draft_rep.block_per_1000,
            "observe_per_1000": draft_rep.observe_per_1000,
            "words": draft_rep.words,
        },
        "final_rates": final_rates,
        "note_findings_count": 0,
        "warnings": [],
    }


def _assert_refine_input_fresh(
    connection: sqlite3.Connection,
    *,
    chapter_id: int,
    book_id: int,
    base_cv_id: int,
    initial_current_cv_id: int | None,
    initial_input_hash: str,
    chosen_examples: dict[str, str],
    writing_run_id: int | None,
) -> None:
    """Kiểm phiên bản hiện hành và gói đầu vào refine chưa đổi trong lúc chờ AI (A1)."""
    from app.pipeline.action_lock import (
        STALE_INPUT_REFINE_MESSAGE,
        STALE_INPUT_RUN_MESSAGE,
        StaleInputError,
        compute_input_hash,
    )

    is_run = writing_run_id is not None
    msg = STALE_INPUT_RUN_MESSAGE if is_run else STALE_INPUT_REFINE_MESSAGE

    def _stale_error() -> StaleInputError:
        from app.api import _tag_error

        if is_run:
            chap_row = get_chapter(connection, chapter_id)
            chap_num = int(chap_row["number"]) if chap_row is not None else chapter_id
            return _tag_error(
                StaleInputError(msg),
                "sf_run_stale",
                {"n": chap_num, "step": "sửa văn"},
            )
        return _tag_error(StaleInputError(msg), "kt_refine_stale")

    cur_row = connection.execute(
        "SELECT current_chapter_version_id FROM chapter WHERE id = ? AND deleted = 0",
        (chapter_id,),
    ).fetchone()
    if cur_row is None:
        raise _stale_error()
    live_cv_id = int(cur_row[0]) if cur_row[0] is not None else None
    if live_cv_id != initial_current_cv_id or live_cv_id != base_cv_id:
        raise _stale_error()

    live_preset = get_effective_preset(connection, book_id)
    live_pack = build_refine_input(
        connection,
        chapter_id,
        live_preset,
        chapter_version_id=base_cv_id,
        handbook_examples=chosen_examples,
    )
    if compute_input_hash(live_pack["messages"]) != initial_input_hash:
        raise _stale_error()


def _finalize_refine_win(
    *,
    connection: sqlite3.Connection,
    chapter_id: int,
    writing_run_id: int | None,
    base_cv_id: int,
    winning_text: str,
    version_source: str,
    winning_notes: list[dict[str, Any]],
    draft_rep: Any,
    draft_rates: dict[str, Any],
    warnings: list[dict[str, str]],
    chosen_examples: dict[str, str],
    pack1: dict[str, Any],
    final_step_id: int | None,
    step1_for_patch: int | None,
    final_result: str,
    final_attempt: int,
    final_gates: dict[str, Any],
    final_over_budget: bool,
    refine_unit: str,
    patch_meta: dict[str, Any] | None = None,
    book_id: int | None = None,
    initial_current_cv_id: int | None = None,
    initial_input_hash: str | None = None,
) -> dict[str, Any]:
    from app.pipeline.writing_run import (
        _assert_run_step_active,
        _save_chapter_content_in_tx,
    )

    try:
        connection.execute("BEGIN IMMEDIATE")
        _assert_run_step_active(connection, writing_run_id, "refining")
        if book_id is not None and initial_input_hash is not None:
            _assert_refine_input_fresh(
                connection,
                chapter_id=chapter_id,
                book_id=book_id,
                base_cv_id=base_cv_id,
                initial_current_cv_id=initial_current_cv_id,
                initial_input_hash=initial_input_hash,
                chosen_examples=chosen_examples,
                writing_run_id=writing_run_id,
            )
        refine_cv_id = _save_chapter_content_in_tx(
            connection,
            chapter_id,
            winning_text,
            source=version_source,
        )
        # Dọn phát hiện REFINE_UNRESOLVED cũ trên bản nháp nếu có
        replace_findings(connection, base_cv_id, "refine", [])
        replace_findings(connection, refine_cv_id, "refine", winning_notes)
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    final_rates = dict(draft_rates)
    out_warnings = list(warnings)
    try:
        check_chapter_version(connection, refine_cv_id)
        final_rep = check_chapter_repetition(connection, refine_cv_id)
        final_rates = {
            "block_per_1000": final_rep.block_per_1000,
            "observe_per_1000": final_rep.observe_per_1000,
            "words": final_rep.words,
        }

        record_chapter_stat(
            connection,
            base_cv_id,
            block_per_1000=draft_rep.block_per_1000,
            observe_per_1000=draft_rep.observe_per_1000,
        )
        record_chapter_stat(
            connection,
            refine_cv_id,
            block_per_1000=final_rep.block_per_1000,
            observe_per_1000=final_rep.observe_per_1000,
        )

        _update_gate_results(
            connection,
            final_step_id,
            [
                _build_gate_entry(
                    result=final_result,
                    attempt=final_attempt,
                    errors=[],
                    warnings=out_warnings,
                    gates=final_gates,
                    draft_rates=draft_rates,
                    final_rates=final_rates,
                    handbook_examples=chosen_examples,
                    missing_outline=bool(pack1["missing_outline"]),
                    missing_brief=bool(pack1["missing_brief"]),
                    over_budget=final_over_budget,
                    refine_unit=refine_unit,
                    patch_meta=patch_meta,
                )
            ],
        )
        if step1_for_patch is not None:
            _patch_step_final_rates(connection, step1_for_patch, final_rates)
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        logger.exception(
            "Đã lưu bản sửa văn chương #%s (phiên bản #%s) nhưng lỗi hậu kiểm sau lưu.",
            chapter_id,
            refine_cv_id,
        )
        out_warnings.append(
            {
                "code": "kt_refine_saved_check_failed",
                "message": "Đã lưu bản sửa văn, nhưng app chưa dò lại được chữ mới.",
            }
        )

    return {
        "chapter_id": chapter_id,
        "refined": True,
        "skipped": False,
        "result": final_result,
        "draft_chapter_version_id": base_cv_id,
        "chapter_version_id": refine_cv_id,
        "draft_rates": draft_rates,
        "final_rates": final_rates,
        "note_findings_count": len(winning_notes),
        "warnings": out_warnings,
    }


def _finalize_refine_fallback(
    *,
    connection: sqlite3.Connection,
    chapter_id: int,
    writing_run_id: int | None,
    base_cv_id: int,
    draft_rep: Any,
    draft_rates: dict[str, Any],
    warnings: list[dict[str, str]],
    chosen_examples: dict[str, str],
    pack1: dict[str, Any],
    final_step_id: int | None,
    step1_for_patch: int | None,
    final_attempt: int,
    final_errors: list[dict[str, str]],
    final_gates: dict[str, Any],
    retry_reason: str,
    final_over_budget: bool,
    refine_unit: str,
    patch_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from app.pipeline.writing_run import _assert_run_step_active

    unresolved_finding = {
        "source": "refine",
        "rule_id": "REFINE_UNRESOLVED",
        "error_code": None,
        "severity": "observe",
        "start_offset": None,
        "end_offset": None,
        "excerpt": "",
        "advice": f"Chương chưa sửa được (giữ bản nháp): {retry_reason}.",
    }
    try:
        replace_findings(connection, base_cv_id, "refine", [unresolved_finding])
        connection.execute(
            "UPDATE chapter_version SET quality_debt = 1 WHERE id = ?",
            (base_cv_id,),
        )
        _assert_run_step_active(connection, writing_run_id, "refining")
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    record_chapter_stat(
        connection,
        base_cv_id,
        block_per_1000=draft_rep.block_per_1000,
        observe_per_1000=draft_rep.observe_per_1000,
    )

    _update_gate_results(
        connection,
        final_step_id,
        [
            _build_gate_entry(
                result="fell_back",
                attempt=final_attempt,
                errors=final_errors,
                warnings=warnings,
                gates=final_gates,
                draft_rates=draft_rates,
                final_rates=draft_rates,
                handbook_examples=chosen_examples,
                missing_outline=bool(pack1["missing_outline"]),
                missing_brief=bool(pack1["missing_brief"]),
                over_budget=final_over_budget,
                refine_unit=refine_unit,
                patch_meta=patch_meta,
            )
        ],
    )
    if step1_for_patch is not None:
        _patch_step_final_rates(connection, step1_for_patch, draft_rates)

    return {
        "chapter_id": chapter_id,
        "refined": False,
        "skipped": False,
        "result": "fell_back",
        "draft_chapter_version_id": base_cv_id,
        "chapter_version_id": base_cv_id,
        "draft_rates": draft_rates,
        "final_rates": draft_rates,
        "note_findings_count": 1,
        "warnings": warnings,
    }


def _evaluate_patch_attempt(
    *,
    connection: sqlite3.Connection,
    chapter_id: int,
    base_cv_id: int,
    draft_content: str,
    draft_error_counts: tuple[int, int],
    draft_block_codes: set[str],
    res: Any,
    marked_items: dict[str, dict[str, Any]],
    story_terms: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Đọc JSON vá, áp lên bản nháp và chạy C1-C5 cho một lần gọi chế độ vá."""
    empty_meta = {
        "touched_ratio": 0.0,
        "net_added_ratio": 0.0,
        "patches_applied": 0,
        "patches_rejected": [],
        "no_change": [],
    }
    if not res.text.strip():
        errors = [{"code": "json", "message": "kết quả trả về rỗng"}]
        return {
            "kind": "failed",
            "error_kind": "empty_response",
            "errors": errors,
            "retry_reason": errors[0]["message"],
            "gates": {"truncated": False},
            "patch_meta": empty_meta,
        }
    if res.finish_reason == "length":
        errors = [
            {
                "code": "RF_TRUNCATED",
                "message": "bản vá bị cắt giữa chừng do chạm trần token đầu ra",
            }
        ]
        return {
            "kind": "failed",
            "error_kind": "truncated_output",
            "errors": errors,
            "retry_reason": errors[0]["message"],
            "gates": {"truncated": True},
            "patch_meta": empty_meta,
        }

    parsed = parse_refine_patch_output(res.text)
    if not parsed["ok"]:
        errors = list(parsed["errors"])
        error_kind = _classify_json_outcome_error_kind(res, True, errors)
        return {
            "kind": "failed",
            "error_kind": error_kind,
            "errors": errors,
            "retry_reason": "; ".join(err["message"] for err in errors),
            "gates": {"truncated": False},
            "patch_meta": empty_meta,
        }

    applied = apply_refine_patches(draft_content, parsed["patches"], marked_items)
    patch_meta = {
        "touched_ratio": applied["touched_ratio"],
        "net_added_ratio": applied["net_added_ratio"],
        "patches_applied": applied["patches_applied"],
        "patches_rejected": applied["patches_rejected"],
        "no_change": parsed["no_change"],
        "repairs": list(parsed.get("repairs") or []),
    }
    if applied["patches_applied"] == 0:
        return {
            "kind": "no_op",
            "error_kind": None,
            "errors": [],
            "retry_reason": "",
            "gates": {},
            "patch_meta": patch_meta,
            "note_findings": _build_patch_note_findings([], parsed["notes"]),
        }

    gate = check_refine_gates(
        connection,
        chapter_id,
        draft_content,
        applied["patched_text"],
        finish_reason=res.finish_reason,
        reference_cv_id=base_cv_id,
        draft_error_counts=draft_error_counts,
        check_c5=True,
        draft_block_codes=draft_block_codes,
        story_terms=story_terms,
    )
    if gate["passed"]:
        return {
            "kind": "passed",
            "error_kind": None,
            "errors": [],
            "retry_reason": "",
            "gates": gate["gates"],
            "patch_meta": patch_meta,
            "patched_text": applied["patched_text"],
            "note_findings": _build_patch_note_findings(
                applied["applied_patches"], parsed["notes"]
            ),
        }

    return {
        "kind": "failed",
        "error_kind": "gate_failed",
        "errors": list(gate["errors"]),
        "retry_reason": str(gate["retry_reason"]),
        "gates": gate["gates"],
        "patch_meta": patch_meta,
    }


def _run_patch_refine_attempts(
    *,
    connection: sqlite3.Connection,
    chapter_id: int,
    writing_run_id: int | None,
    base_cv_id: int,
    draft_content: str,
    draft_rep: Any,
    draft_rates: dict[str, Any],
    draft_error_counts: tuple[int, int],
    draft_block_codes: set[str],
    preset: dict[str, Any],
    effective_config: dict[str, Any],
    transport: httpx.BaseTransport | None,
    prompt_versions: dict[str, int],
    pack1: dict[str, Any],
    chosen_examples: dict[str, str],
    warnings: list[dict[str, str]],
    attempt_counter: list[int] | None,
    book_id: int,
    initial_current_cv_id: int | None,
    initial_input_hash: str,
    story_terms: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    from app.pipeline.writing_run import _assert_run_step_active

    res1, step1_id, log1 = _call_role_with_diagnostics(
        connection=connection,
        role="refine",
        prompt=pack1["messages"],
        preset=preset,
        writing_run_id=writing_run_id,
        stream=True,
        on_chunk=None,
        prompt_version=prompt_versions,
        config=effective_config,
        transport=transport,
        chapter_id=chapter_id,
        packet_log=pack1["packet_log"],
        _attempt_counter=attempt_counter,
        _defer_call_log=True,
    )
    eval1 = _evaluate_patch_attempt(
        connection=connection,
        chapter_id=chapter_id,
        base_cv_id=base_cv_id,
        draft_content=draft_content,
        draft_error_counts=draft_error_counts,
        draft_block_codes=draft_block_codes,
        res=res1,
        marked_items=pack1["marked_items"],
        story_terms=story_terms,
    )
    _finalize_step_outcome(connection, step1_id, eval1["error_kind"], log1, effective_config)

    if eval1["kind"] == "passed":
        return _finalize_refine_win(
            connection=connection,
            chapter_id=chapter_id,
            writing_run_id=writing_run_id,
            base_cv_id=base_cv_id,
            winning_text=eval1["patched_text"],
            version_source="ai_patch",
            winning_notes=eval1["note_findings"],
            draft_rep=draft_rep,
            draft_rates=draft_rates,
            warnings=warnings,
            chosen_examples=chosen_examples,
            pack1=pack1,
            final_step_id=step1_id,
            step1_for_patch=None,
            final_result="passed",
            final_attempt=1,
            final_gates=eval1["gates"],
            final_over_budget=bool(pack1["over_budget"]),
            refine_unit="patch",
            patch_meta=eval1["patch_meta"],
            book_id=book_id,
            initial_current_cv_id=initial_current_cv_id,
            initial_input_hash=initial_input_hash,
        )

    if eval1["kind"] == "no_op":
        no_op_notes1 = list(eval1.get("note_findings") or [])
        try:
            connection.execute("BEGIN IMMEDIATE")
            _assert_run_step_active(connection, writing_run_id, "refining")
            _assert_refine_input_fresh(
                connection,
                chapter_id=chapter_id,
                book_id=book_id,
                base_cv_id=base_cv_id,
                initial_current_cv_id=initial_current_cv_id,
                initial_input_hash=initial_input_hash,
                chosen_examples=chosen_examples,
                writing_run_id=writing_run_id,
            )
            replace_findings(connection, base_cv_id, "refine", no_op_notes1)
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        record_chapter_stat(
            connection,
            base_cv_id,
            block_per_1000=draft_rep.block_per_1000,
            observe_per_1000=draft_rep.observe_per_1000,
        )
        _update_gate_results(
            connection,
            step1_id,
            [
                _build_gate_entry(
                    result="passed",
                    attempt=1,
                    errors=[],
                    warnings=warnings,
                    gates={},
                    draft_rates=draft_rates,
                    final_rates=draft_rates,
                    handbook_examples=chosen_examples,
                    missing_outline=bool(pack1["missing_outline"]),
                    missing_brief=bool(pack1["missing_brief"]),
                    over_budget=bool(pack1["over_budget"]),
                    refine_unit="patch",
                    patch_meta=eval1["patch_meta"],
                )
            ],
        )
        return {
            "chapter_id": chapter_id,
            "refined": False,
            "skipped": False,
            "result": "passed",
            "draft_chapter_version_id": base_cv_id,
            "chapter_version_id": base_cv_id,
            "draft_rates": draft_rates,
            "final_rates": draft_rates,
            "note_findings_count": len(no_op_notes1),
            "warnings": warnings,
        }

    # Lần 1 lỗi JSON / truncated / trượt C1-C5 -> kiểm đầu vào còn mới trước khi gọi lại lần 2
    _assert_run_step_active(connection, writing_run_id, "refining")
    _assert_refine_input_fresh(
        connection,
        chapter_id=chapter_id,
        book_id=book_id,
        base_cv_id=base_cv_id,
        initial_current_cv_id=initial_current_cv_id,
        initial_input_hash=initial_input_hash,
        chosen_examples=chosen_examples,
        writing_run_id=writing_run_id,
    )
    _update_gate_results(
        connection,
        step1_id,
        [
            _build_gate_entry(
                result="retried",
                attempt=1,
                errors=eval1["errors"],
                warnings=warnings,
                gates=eval1["gates"],
                draft_rates=draft_rates,
                final_rates=None,
                handbook_examples=chosen_examples,
                missing_outline=bool(pack1["missing_outline"]),
                missing_brief=bool(pack1["missing_brief"]),
                over_budget=bool(pack1["over_budget"]),
                refine_unit="patch",
                patch_meta=eval1["patch_meta"],
            )
        ],
    )

    pack2 = build_refine_input(
        connection,
        chapter_id,
        preset,
        chapter_version_id=base_cv_id,
        handbook_examples=chosen_examples,
        retry_reason=eval1["retry_reason"],
    )
    retry_messages2 = list(pack2["messages"])
    if isinstance(res1.text, str) and res1.text.strip():
        retry_messages2.append({"role": "assistant", "content": res1.text})
        retry_messages2.append(
            {
                "role": "user",
                "content": (
                    f"Bản vá trước của bạn không dùng được vì: {eval1['retry_reason']}. "
                    "Hãy trả lại đúng một đối tượng JSON theo khuôn trên và tránh đúng lỗi đó."
                ),
            }
        )
    res2, step2_id, log2 = _call_role_with_diagnostics(
        connection=connection,
        role="refine",
        prompt=retry_messages2,
        preset=preset,
        writing_run_id=writing_run_id,
        stream=True,
        on_chunk=None,
        prompt_version=prompt_versions,
        config=effective_config,
        transport=transport,
        chapter_id=chapter_id,
        packet_log=pack2["packet_log"],
        _attempt_counter=attempt_counter,
        _defer_call_log=True,
    )
    eval2 = _evaluate_patch_attempt(
        connection=connection,
        chapter_id=chapter_id,
        base_cv_id=base_cv_id,
        draft_content=draft_content,
        draft_error_counts=draft_error_counts,
        draft_block_codes=draft_block_codes,
        res=res2,
        marked_items=pack2["marked_items"],
        story_terms=story_terms,
    )
    _finalize_step_outcome(connection, step2_id, eval2["error_kind"], log2, effective_config)

    if eval2["kind"] == "passed":
        return _finalize_refine_win(
            connection=connection,
            chapter_id=chapter_id,
            writing_run_id=writing_run_id,
            base_cv_id=base_cv_id,
            winning_text=eval2["patched_text"],
            version_source="ai_patch",
            winning_notes=eval2["note_findings"],
            draft_rep=draft_rep,
            draft_rates=draft_rates,
            warnings=warnings,
            chosen_examples=chosen_examples,
            pack1=pack1,
            final_step_id=step2_id,
            step1_for_patch=step1_id,
            final_result="retried",
            final_attempt=2,
            final_gates=eval2["gates"],
            final_over_budget=bool(pack2["over_budget"]),
            refine_unit="patch",
            patch_meta=eval2["patch_meta"],
            book_id=book_id,
            initial_current_cv_id=initial_current_cv_id,
            initial_input_hash=initial_input_hash,
        )

    if eval2["kind"] == "no_op":
        no_op_notes2 = list(eval2.get("note_findings") or [])
        try:
            connection.execute("BEGIN IMMEDIATE")
            _assert_run_step_active(connection, writing_run_id, "refining")
            _assert_refine_input_fresh(
                connection,
                chapter_id=chapter_id,
                book_id=book_id,
                base_cv_id=base_cv_id,
                initial_current_cv_id=initial_current_cv_id,
                initial_input_hash=initial_input_hash,
                chosen_examples=chosen_examples,
                writing_run_id=writing_run_id,
            )
            replace_findings(connection, base_cv_id, "refine", no_op_notes2)
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        record_chapter_stat(
            connection,
            base_cv_id,
            block_per_1000=draft_rep.block_per_1000,
            observe_per_1000=draft_rep.observe_per_1000,
        )
        _update_gate_results(
            connection,
            step2_id,
            [
                _build_gate_entry(
                    result="retried",
                    attempt=2,
                    errors=[],
                    warnings=warnings,
                    gates={},
                    draft_rates=draft_rates,
                    final_rates=draft_rates,
                    handbook_examples=chosen_examples,
                    missing_outline=bool(pack1["missing_outline"]),
                    missing_brief=bool(pack1["missing_brief"]),
                    over_budget=bool(pack2["over_budget"]),
                    refine_unit="patch",
                    patch_meta=eval2["patch_meta"],
                )
            ],
        )
        _patch_step_final_rates(connection, step1_id, draft_rates)
        return {
            "chapter_id": chapter_id,
            "refined": False,
            "skipped": False,
            "result": "retried",
            "draft_chapter_version_id": base_cv_id,
            "chapter_version_id": base_cv_id,
            "draft_rates": draft_rates,
            "final_rates": draft_rates,
            "note_findings_count": len(no_op_notes2),
            "warnings": warnings,
        }

    return _finalize_refine_fallback(
        connection=connection,
        chapter_id=chapter_id,
        writing_run_id=writing_run_id,
        base_cv_id=base_cv_id,
        draft_rep=draft_rep,
        draft_rates=draft_rates,
        warnings=warnings,
        chosen_examples=chosen_examples,
        pack1=pack1,
        final_step_id=step2_id,
        step1_for_patch=step1_id,
        final_attempt=2,
        final_errors=eval2["errors"],
        final_gates=eval2["gates"],
        retry_reason=eval2["retry_reason"],
        final_over_budget=bool(pack2["over_budget"]),
        refine_unit="patch",
        patch_meta=eval2["patch_meta"],
    )


def run_refine_step(
    connection: sqlite3.Connection,
    chapter_id: int,
    *,
    writing_run_id: int | None = None,
    base_chapter_version_id: int | None = None,
    force_refine: bool = False,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Chạy bước kiểm văn + sửa văn (nếu bật hoặc force_refine) + kiểm lại + ghi chapter_stat."""
    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    book_id = int(chapter["book_id"])

    resolved_base_id = (
        int(base_chapter_version_id)
        if base_chapter_version_id is not None
        else chapter.get("current_chapter_version_id")
    )
    if resolved_base_id is None:
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Chương chưa có nội dung để sửa văn."),
            "kt_refine_empty",
            {"n": int(chapter["number"])},
        )
    base_cv_id = int(resolved_base_id)

    # Nếu lượt viết lỗi/dừng sau khi đã lưu ai_refine hoặc ai_patch rồi bấm Chạy tiếp -> hoàn tất, không gọi AI lại
    current_cv_id = chapter.get("current_chapter_version_id")
    if (
        writing_run_id is not None
        and base_chapter_version_id is not None
        and current_cv_id is not None
        and int(current_cv_id) != base_cv_id
    ):
        current_ver = get_chapter_version(connection, int(current_cv_id))
        if current_ver is not None and current_ver.get("source") in ("ai_refine", "ai_patch"):
            return _resume_already_saved_refine(
                connection, chapter_id, base_cv_id, current_ver, int(writing_run_id)
            )

    base_ver = get_chapter_version(connection, base_cv_id)
    if base_ver is None or int(base_ver["chapter_id"]) != int(chapter_id):
        from app.api import _tag_error

        raise _tag_error(
            ValueError(f"Không tìm thấy phiên bản chương có id={base_cv_id}."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )
    draft_content = str(base_ver.get("content") or "")
    if not draft_content.strip():
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Chương chưa có nội dung để sửa văn."),
            "kt_refine_empty",
            {"n": int(chapter["number"])},
        )

    from app.pipeline.writing_run import (
        _assert_run_step_active,
        _save_chapter_content_in_tx,
    )

    # (a) Kiểm bản nháp bằng 5.1 và 5.2
    _assert_run_step_active(connection, writing_run_id, "refining")
    check_chapter_version(connection, base_cv_id)
    draft_rep = check_chapter_repetition(connection, base_cv_id)
    draft_rates = {
        "block_per_1000": draft_rep.block_per_1000,
        "observe_per_1000": draft_rep.observe_per_1000,
        "words": draft_rep.words,
    }

    preset = get_effective_preset(connection, book_id)
    if not force_refine and not is_switch_on(preset, "auto_refine"):
        _assert_run_step_active(connection, writing_run_id, "refining")
        record_chapter_stat(
            connection,
            base_cv_id,
            block_per_1000=draft_rep.block_per_1000,
            observe_per_1000=draft_rep.observe_per_1000,
        )
        return {
            "chapter_id": chapter_id,
            "refined": False,
            "skipped": True,
            "result": "skipped",
            "draft_chapter_version_id": base_cv_id,
            "chapter_version_id": base_cv_id,
            "draft_rates": draft_rates,
            "final_rates": draft_rates,
            "note_findings_count": 0,
            "warnings": [],
        }

    from app.config import load_config

    effective_config = load_config() if config is None else config
    refine_unit = str(preset.get("refine_unit") or "chapter")
    is_patch_mode = refine_unit == "patch"
    prompt_file = "refine_patch.md" if is_patch_mode else "refine.md"
    _, v_refine = load_prompt_file(prompt_file)
    _, v_handbook = load_prompt_file("style_handbook.md")
    _, v_clauses = load_prompt_file("setting_clauses.toml")
    prompt_versions = {
        prompt_file: v_refine,
        "style_handbook.md": v_handbook,
        "setting_clauses.toml": v_clauses,
    }

    from app.pipeline.action_lock import compute_input_hash

    draft_story_terms = collect_book_story_name_terms(connection, book_id)
    draft_nfc = _to_nfc(draft_content).replace("\r\n", "\n")
    draft_findings_list, _ = _scan_all_style_findings_in_memory(
        connection,
        chapter,
        draft_nfc,
        reference_cv_id=base_cv_id,
        story_terms=draft_story_terms,
    )
    draft_error_counts = (
        sum(1 for f in draft_findings_list if f.severity == "block"),
        sum(1 for f in draft_findings_list if f.severity == "observe"),
    )
    draft_block_codes = (
        {_block_code_key_for_finding(f) for f in draft_findings_list if f.severity == "block"}
        if is_patch_mode
        else None
    )
    pack1 = build_refine_input(
        connection,
        chapter_id,
        preset,
        chapter_version_id=base_cv_id,
        rng=rng,
    )
    chosen_examples: dict[str, str] = dict(pack1["handbook_examples"])
    initial_current_cv_id = int(current_cv_id) if current_cv_id is not None else base_cv_id
    initial_input_hash = compute_input_hash(pack1["messages"])

    warnings = _compute_refine_warnings(preset, effective_config, writing_run_id=writing_run_id)
    if pack1["missing_outline"]:
        warnings.append(
            {
                "code": "missing_outline",
                "message": "Chương chưa có dàn ý đã duyệt; bỏ khối DÀN Ý.",
            }
        )
    if pack1["missing_brief"]:
        warnings.append(
            {
                "code": "missing_brief",
                "message": "Chương chưa có bản giao; bỏ khối BẢN GIAO.",
            }
        )

    attempt_counter: list[int] | None = [0] if writing_run_id is None else None
    if is_patch_mode:
        return _run_patch_refine_attempts(
            connection=connection,
            chapter_id=chapter_id,
            writing_run_id=writing_run_id,
            base_cv_id=base_cv_id,
            draft_content=draft_content,
            draft_rep=draft_rep,
            draft_rates=draft_rates,
            draft_error_counts=draft_error_counts,
            draft_block_codes=draft_block_codes or set(),
            preset=preset,
            effective_config=effective_config,
            transport=transport,
            prompt_versions=prompt_versions,
            pack1=pack1,
            chosen_examples=chosen_examples,
            warnings=warnings,
            attempt_counter=attempt_counter,
            book_id=book_id,
            initial_current_cv_id=initial_current_cv_id,
            initial_input_hash=initial_input_hash,
            story_terms=draft_story_terms,
        )

    res1, step1_id, log1 = _call_role_with_diagnostics(
        connection=connection,
        role="refine",
        prompt=pack1["messages"],
        preset=preset,
        writing_run_id=writing_run_id,
        stream=True,
        on_chunk=None,
        prompt_version=prompt_versions,
        config=effective_config,
        transport=transport,
        chapter_id=chapter_id,
        packet_log=pack1["packet_log"],
        _attempt_counter=attempt_counter,
        _defer_call_log=True,
    )
    clean1, notes1 = split_refine_output(res1.text)
    gate1 = check_refine_gates(
        connection,
        chapter_id,
        draft_content,
        clean1,
        finish_reason=res1.finish_reason,
        reference_cv_id=base_cv_id,
        draft_error_counts=draft_error_counts,
        story_terms=draft_story_terms,
    )
    if not res1.text.strip():
        ek1: str | None = "empty_response"
    elif res1.finish_reason == "length":
        ek1 = "truncated_output"
    elif not gate1["passed"]:
        ek1 = "gate_failed"
    else:
        ek1 = None
    _finalize_step_outcome(connection, step1_id, ek1, log1, effective_config)

    winning_text: str | None = None
    winning_notes: list[dict[str, Any]] = []
    final_step_id = step1_id
    step1_for_patch: int | None = None
    final_result = "passed"
    final_attempt = 1
    final_gate = gate1
    final_over_budget = bool(pack1["over_budget"])

    if gate1["passed"]:
        winning_text = clean1
        winning_notes = notes1
    else:
        _assert_run_step_active(connection, writing_run_id, "refining")
        _assert_refine_input_fresh(
            connection,
            chapter_id=chapter_id,
            book_id=book_id,
            base_cv_id=base_cv_id,
            initial_current_cv_id=initial_current_cv_id,
            initial_input_hash=initial_input_hash,
            chosen_examples=chosen_examples,
            writing_run_id=writing_run_id,
        )
        _update_gate_results(
            connection,
            step1_id,
            [
                _build_gate_entry(
                    result="retried",
                    attempt=1,
                    errors=list(gate1["errors"]),
                    warnings=warnings,
                    gates=gate1["gates"],
                    draft_rates=draft_rates,
                    final_rates=None,
                    handbook_examples=chosen_examples,
                    missing_outline=bool(pack1["missing_outline"]),
                    missing_brief=bool(pack1["missing_brief"]),
                    over_budget=bool(pack1["over_budget"]),
                )
            ],
        )
        step1_for_patch = step1_id

        pack2 = build_refine_input(
            connection,
            chapter_id,
            preset,
            chapter_version_id=base_cv_id,
            handbook_examples=chosen_examples,
            retry_reason=gate1["retry_reason"],
        )
        res2, step2_id, log2 = _call_role_with_diagnostics(
            connection=connection,
            role="refine",
            prompt=pack2["messages"],
            preset=preset,
            writing_run_id=writing_run_id,
            stream=True,
            on_chunk=None,
            prompt_version=prompt_versions,
            config=effective_config,
            transport=transport,
            chapter_id=chapter_id,
            packet_log=pack2["packet_log"],
            _attempt_counter=attempt_counter,
            _defer_call_log=True,
        )
        clean2, notes2 = split_refine_output(res2.text)
        gate2 = check_refine_gates(
            connection,
            chapter_id,
            draft_content,
            clean2,
            finish_reason=res2.finish_reason,
            reference_cv_id=base_cv_id,
            draft_error_counts=draft_error_counts,
            story_terms=draft_story_terms,
        )
        if not res2.text.strip():
            ek2: str | None = "empty_response"
        elif res2.finish_reason == "length":
            ek2 = "truncated_output"
        elif not gate2["passed"]:
            ek2 = "gate_failed"
        else:
            ek2 = None
        _finalize_step_outcome(connection, step2_id, ek2, log2, effective_config)

        final_step_id = step2_id
        final_attempt = 2
        final_gate = gate2
        final_over_budget = bool(pack2["over_budget"])
        if gate2["passed"]:
            winning_text = clean2
            winning_notes = notes2
            final_result = "retried"
        else:
            final_result = "fell_back"

    if winning_text is not None:
        return _finalize_refine_win(
            connection=connection,
            chapter_id=chapter_id,
            writing_run_id=writing_run_id,
            base_cv_id=base_cv_id,
            winning_text=winning_text,
            version_source="ai_refine",
            winning_notes=winning_notes,
            draft_rep=draft_rep,
            draft_rates=draft_rates,
            warnings=warnings,
            chosen_examples=chosen_examples,
            pack1=pack1,
            final_step_id=final_step_id,
            step1_for_patch=step1_for_patch,
            final_result=final_result,
            final_attempt=final_attempt,
            final_gates=final_gate["gates"],
            final_over_budget=final_over_budget,
            refine_unit="chapter",
            book_id=book_id,
            initial_current_cv_id=initial_current_cv_id,
            initial_input_hash=initial_input_hash,
        )

    return _finalize_refine_fallback(
        connection=connection,
        chapter_id=chapter_id,
        writing_run_id=writing_run_id,
        base_cv_id=base_cv_id,
        draft_rep=draft_rep,
        draft_rates=draft_rates,
        warnings=warnings,
        chosen_examples=chosen_examples,
        pack1=pack1,
        final_step_id=final_step_id,
        step1_for_patch=step1_for_patch,
        final_attempt=final_attempt,
        final_errors=list(final_gate["errors"]),
        final_gates=final_gate["gates"],
        retry_reason=str(final_gate["retry_reason"]),
        final_over_budget=final_over_budget,
        refine_unit="chapter",
    )


def _run_refining_step(
    connection: sqlite3.Connection,
    run: dict[str, Any],
    outline: Any,
    config: dict[str, Any] | None,
    transport: httpx.BaseTransport | None,
) -> None:
    del outline
    chapter_id = int(run["chapter_id"])
    writing_run_id = int(run["id"])
    raw_draft_cv_id = run.get("draft_chapter_version_id")
    base_cv_id = int(raw_draft_cv_id) if raw_draft_cv_id is not None else None
    run_refine_step(
        connection,
        chapter_id,
        writing_run_id=writing_run_id,
        base_chapter_version_id=base_cv_id,
        force_refine=False,
        config=config,
        transport=transport,
    )


def run_refine(
    connection: sqlite3.Connection,
    chapter_id: int,
    writing_run_id: int | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    *,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Chạy riêng bước sửa văn cho bản hiện hành của một chương (không tự chạy lại hai bước lưu)."""
    from app.pipeline.writing_run import (
        _MIDDLE_CHAPTER_LOCKED_MESSAGE,
        WritingRunStateError,
        _ensure_no_other_in_progress_run,
    )
    from app.storage import is_middle_chapter

    chapter = get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book = get_book(connection, int(chapter["book_id"]))
    if int(chapter["deleted"]) != 0 or book is None or int(book["deleted"]) != 0:
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Chương đang ở thùng rác, không viết được."),
            "er_trashed",
            {"thing": "chương này"},
        )

    _ensure_no_other_in_progress_run(connection, chapter_id)

    was_summarized = chapter.get("summarized_chapter_version_id") is not None
    if was_summarized and is_middle_chapter(connection, chapter_id):
        from app.api import _tag_error

        raise _tag_error(
            WritingRunStateError(_MIDDLE_CHAPTER_LOCKED_MESSAGE),
            "kt_refine_locked",
            {"n": int(chapter["number"])},
        )

    current_cv_id = chapter.get("current_chapter_version_id")
    current_ver = (
        get_chapter_version(connection, int(current_cv_id))
        if current_cv_id is not None
        else None
    )
    if current_ver is None or not str(current_ver.get("content") or "").strip():
        from app.api import _tag_error

        raise _tag_error(
            ValueError("Chương chưa có nội dung để sửa văn."),
            "kt_refine_empty",
            {"n": int(chapter["number"])},
        )

    return run_refine_step(
        connection,
        chapter_id,
        writing_run_id=writing_run_id,
        base_chapter_version_id=int(current_cv_id),
        force_refine=True,
        config=config,
        transport=transport,
        rng=rng,
    )
