"""Router API bộ luật máy: kê luật và thử luật trên một đoạn dán (/api/style_rules)."""

from typing import Any
import unicodedata

from fastapi import APIRouter, Body, HTTPException, Request

from app import storage
from app import style_check
from app import world
from app.api import _http_error
from app.pipeline.refine import _classify_finding_authority
from app.repetition_check.checker import collect_book_story_name_terms

router = APIRouter()

_MAX_TEST_TEXT_CHARS = 20000
_CONTEXT_CHARS = 60
_MAX_MATCHED_CHARS = 240
# Hai luật chỉ có nghĩa khi có trọn một chương: chương dừng giữa câu, chương ngắn bất thường.
_WHOLE_CHAPTER_RULE_IDS = frozenset({"HONG_005", "HONG_006"})


def _refine_authority(rule: style_check.Rule) -> str:
    """Vai Sửa văn làm gì với chỗ luật này bắt: phải sửa, sửa nếu hợp, hay chỉ được nhắc."""
    label, only_note = _classify_finding_authority(
        {
            "severity": rule.severity,
            "source": "rule",
            "rule_id": rule.id,
            "error_code": rule.error_code,
        }
    )
    if only_note:
        return "note"
    return "must" if label else "may"


@router.get("/api/style_rules")
def list_style_rules() -> dict[str, Any]:
    """Kê mọi luật máy kèm tên, ví dụ và phần vai Sửa văn làm với luật đó."""
    return {
        "rules": [
            {
                "id": rule.id,
                "title": rule.title,
                "rule_group": rule.rule_group,
                "severity": rule.severity,
                "refine_authority": _refine_authority(rule),
                "bad_example": rule.bad_example,
                "good_example": rule.good_example,
                "fix_hint": rule.fix_hint or rule.advice,
            }
            for rule in style_check.load_rules()
        ],
    }


def _cut_finding_text(text: str, start: int, end: int) -> dict[str, str]:
    """Cắt chỗ bị bắt kèm ít chữ hai bên, không vượt khỏi đoạn văn chứa nó."""
    para_start = text.rfind("\n", 0, start) + 1
    para_end = text.find("\n", end)
    if para_end < 0:
        para_end = len(text)

    before_from = max(para_start, start - _CONTEXT_CHARS)
    after_to = min(para_end, end + _CONTEXT_CHARS)
    before = text[before_from:start]
    after = text[end:after_to]
    if before_from > para_start:
        before = "…" + (before.split(" ", 1)[1] if " " in before else before)
    if after_to < para_end:
        after = (after.rsplit(" ", 1)[0] if " " in after else after) + "…"

    matched = text[start:end]
    if len(matched) > _MAX_MATCHED_CHARS:
        matched = matched[:_MAX_MATCHED_CHARS].rstrip() + "…"
    return {"before_text": before, "matched_text": matched, "after_text": after}


@router.post("/api/style_rules/check")
def check_style_text(
    request: Request,
    text: str = Body("", embed=True),
    book_id: int | None = Body(None, embed=True),
    rule_switches: dict[str, bool] | None = Body(None, embed=True),
) -> dict[str, Any]:
    """Chạy bộ luật trên một đoạn dán theo đúng công tắc màn đang hiện; không ghi gì."""
    nfc = unicodedata.normalize("NFC", text)
    if len(nfc) > _MAX_TEST_TEXT_CHARS:
        raise _http_error(400, "Đoạn cần thử dài quá 20.000 ký tự.", code="lu_test_long")

    setting_profile = None
    story_terms = None
    if book_id is not None:
        connection = storage.open_database(request.app.state.database_path)
        try:
            setting_profile = world.get_setting_profile(connection, book_id)
            story_terms = collect_book_story_name_terms(connection, book_id)
        except LookupError as err:
            raise HTTPException(status_code=404, detail=str(err)) from err
        finally:
            connection.close()

    disabled = {rule_id for rule_id, is_on in (rule_switches or {}).items() if not is_on}
    report = style_check.check_text(
        nfc,
        setting_profile=setting_profile,
        disabled_rule_ids=disabled | _WHOLE_CHAPTER_RULE_IDS,
        story_terms=story_terms,
    )
    return {
        "findings": [
            {
                "rule_id": item.rule_id,
                "severity": item.severity,
                **_cut_finding_text(nfc, item.start_offset, item.end_offset),
            }
            for item in report.findings
            if item.start_offset is not None and item.end_offset is not None
        ]
    }
