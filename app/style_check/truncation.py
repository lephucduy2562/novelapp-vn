"""Kiểm tra chương truyện bị cắt cụt dở."""

import unicodedata

from app.style_check.checker import count_words
from app.style_check.text_parts import split_text_parts

_CLOSING_CHARS = " \t\r\n\"”'’»)]*_"
_SENTENCE_ENDINGS = {".", "!", "?", "…"}
_STORY_ENDING_TEXT_PARTS: frozenset[str] = frozenset({"narration", "dialogue", "thought"})


def _is_below_target_words(text: str, target_words: int) -> bool:
    """Trả về True nếu số từ thấp hơn 70% độ dài đích."""
    return count_words(text) < 0.7 * target_words


def _has_incomplete_ending(text: str) -> bool:
    """Trả về True nếu văn bản kết thúc giữa câu, thiếu dấu câu kết."""
    stripped = text.rstrip(_CLOSING_CHARS)
    if not stripped:
        return True
    return stripped[-1] not in _SENTENCE_ENDINGS


def has_incomplete_story_ending(
    text: str,
    *,
    allowed_text_parts: frozenset[str] | set[str] | tuple[str, ...] | None = None,
) -> bool:
    """Kiểm tra đoạn truyện cuối (bỏ phần ngoài truyện) có dừng giữa câu như luật HONG_005 không."""
    nfc = unicodedata.normalize("NFC", text)
    if not nfc.strip():
        return False
    raw_parts = split_text_parts(nfc)
    story_parts = [p for p in raw_parts if p["text_part"] != "outside_story"]
    if not story_parts:
        return False
    last_part = story_parts[-1]
    parts_filter = (
        _STORY_ENDING_TEXT_PARTS if allowed_text_parts is None else allowed_text_parts
    )
    if last_part["text_part"] not in parts_filter:
        return False
    return _has_incomplete_ending(nfc[: int(last_part["end_offset"])])


def is_truncated(text: str, target_words: int) -> bool:
    """Kiểm tra xem văn bản chương có bị cụt dở hay không.

    Trả về True nếu số từ thấp hơn 70% mục tiêu hoặc kết thúc chưa hoàn chỉnh.
    """
    if target_words <= 0:
        raise ValueError("Số từ mục tiêu phải lớn hơn 0.")

    if _is_below_target_words(text, target_words):
        return True

    if _has_incomplete_ending(text):
        return True

    return False
