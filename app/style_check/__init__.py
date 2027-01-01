"""Đơn vị kiểm tra văn phong tiếng Việt (style_check)."""

from app.style_check.address_check import check_chapter_address
from app.style_check.checker import (
    Finding,
    Rule,
    RuleError,
    StyleReport,
    check_chapter_version,
    check_text,
    compute_finding_rates,
    count_words,
    extract_sentence_for_offset,
    load_rules,
    normalize_text,
    resolve_rule,
)
from app.style_check.text_parts import split_chapter_scenes, split_text_parts
from app.style_check.truncation import is_truncated
from app.style_check.chapter_diff import (
    compute_chapter_diff,
    enrich_findings_for_view,
    get_chapter_refine_view,
)

__all__ = [
    "load_rules",
    "resolve_rule",
    "check_text",
    "check_chapter_address",
    "check_chapter_version",
    "compute_finding_rates",
    "extract_sentence_for_offset",
    "compute_chapter_diff",
    "enrich_findings_for_view",
    "get_chapter_refine_view",
    "normalize_text",
    "count_words",
    "is_truncated",
    "split_chapter_scenes",
    "split_text_parts",
    "Rule",
    "Finding",
    "StyleReport",
    "RuleError",
]
