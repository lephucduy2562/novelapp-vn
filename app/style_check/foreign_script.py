"""Dò chữ không phải tiếng Việt (Hán, Hàn, Nhật, hoặc nhiều từ tiếng Anh) trong trường sổ và ô thẻ (B7)."""

from __future__ import annotations

import re
import unicodedata


# Chữ Hán (CJK), Nhật (Hiragana, Katakana), Hàn (Hangul)
_CJK_JAPANESE_KOREAN_RE = re.compile(
    r"["
    r"\u3040-\u309F"  # Hiragana
    r"\u30A0-\u30FF"  # Katakana
    r"\u31F0-\u31FF"  # Katakana Phonetic Extensions
    r"\u3400-\u4DBF"  # CJK Unified Ideographs Extension A
    r"\u4E00-\u9FFF"  # CJK Unified Ideographs
    r"\uF900-\uFAFF"  # CJK Compatibility Ideographs
    r"\uAC00-\uD7AF"  # Hangul Syllables
    r"\u1100-\u11FF"  # Hangul Jamo
    r"\u3130-\u318F"  # Hangul Compatibility Jamo
    r"]+"
)

# Bỏ mã thực thể hợp lệ như C-12, E-3, S-5, D-1, T-2, F-4, G-1, M-3 trước khi đếm từ tiếng Anh
_ENTITY_ID_TOKEN_RE = re.compile(r"\b[A-Z]-[0-9]+\b")
# Từ chỉ gồm chữ cái Latin ASCII (dài >= 2 chữ cái)
_ASCII_LATIN_WORD_RE = re.compile(r"(?<![^\W\d_])[A-Za-z]{2,}(?:-[A-Za-z]+)*(?![^\W\d_])", re.UNICODE)

# Âm tiết tiếng Việt không dấu đầy đủ (bổ sung 'r' và các vần oan/oat/uya/ien/iet/iem/iep/yen/yeu/...)
_VN_PLAIN_SYLLABLE_RE = re.compile(
    r"^(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnprstvx])?"
    r"(?:uyet|uyen|uych|uynh|oang|oanh|oach|uong|uoc|ieng|uoi|uou|"
    r"oai|oay|uay|uan|uat|uech|uenh|oong|oan|oat|oac|oam|oap|oao|oau|"
    r"oen|oet|oeo|uya|uyt|uyn|uyc|uyp|ien|iet|iem|iep|iec|ieu|yen|yet|yem|yeu|"
    r"ang|anh|ach|ong|oc|ung|uc|inh|ich|eng|ech|"
    r"am|an|ap|at|ac|ai|ao|au|ay|em|en|ep|et|ec|eo|eu|im|in|ip|it|"
    r"ia|iu|om|on|op|ot|oi|oa|oe|um|un|up|ut|ua|ui|uu|uy|a|e|i|o|u|y)$"
)

# Ngưỡng từ tiếng Anh (không hợp âm tiết tiếng Việt): >= 3 từ trong cùng một trường thì báo
FOREIGN_ENGLISH_WORD_THRESHOLD = 3


def _is_non_vietnamese_english_word(word: str) -> bool:
    """Kiểm một từ ASCII có phải từ tiếng Anh / không phải âm tiết tiếng Việt không."""
    if len(word) < 2:
        return False
    # Từ viết hoa toàn bộ ngắn (TV, AI, VIP, POV, SMS) thường là viết tắt quen thuộc
    if word.isupper() and len(word) <= 4:
        return False
    low = word.lower()
    if "-" in low:
        return True
    if any(ch in low for ch in ("f", "j", "w", "z")):
        return True
    return _VN_PLAIN_SYLLABLE_RE.fullmatch(low) is None


def scan_foreign_script(
    text: str,
    *,
    english_word_threshold: int = FOREIGN_ENGLISH_WORD_THRESHOLD,
) -> list[dict[str, str]]:
    """Quét một đoạn chữ tìm ký tự Hán/Hàn/Nhật hoặc nhiều từ tiếng Anh (>= ngưỡng). Chỉ báo, không chặn."""
    if not isinstance(text, str) or not text.strip():
        return []
    nfc = unicodedata.normalize("NFC", text)
    hits: list[dict[str, str]] = []

    cjk_matches: list[str] = []
    seen_cjk: set[str] = set()
    for m in _CJK_JAPANESE_KOREAN_RE.finditer(nfc):
        seg = m.group(0)
        if seg not in seen_cjk:
            seen_cjk.add(seg)
            cjk_matches.append(seg)
    if cjk_matches:
        snippet = ", ".join(cjk_matches[:5])
        hits.append(
            {
                "code": "FOREIGN_SCRIPT",
                "kind": "cjk_hangul_kana",
                "snippet": snippet,
                "message": f"Ô này có chữ không phải tiếng Việt: {snippet}.",
            }
        )

    cleaned_for_ascii = _ENTITY_ID_TOKEN_RE.sub(" ", nfc)
    en_words: list[str] = []
    for m in _ASCII_LATIN_WORD_RE.finditer(cleaned_for_ascii):
        w = m.group(0)
        if _is_non_vietnamese_english_word(w):
            en_words.append(w)

    if len(en_words) >= english_word_threshold:
        unique_order: list[str] = []
        seen_disp: set[str] = set()
        for w in en_words:
            lw = w.lower()
            if lw not in seen_disp:
                seen_disp.add(lw)
                unique_order.append(w)
        snippet = ", ".join(unique_order[:6])
        hits.append(
            {
                "code": "FOREIGN_SCRIPT",
                "kind": "english",
                "snippet": snippet,
                "message": f"Ô này có chữ không phải tiếng Việt: {snippet}.",
            }
        )

    return hits
