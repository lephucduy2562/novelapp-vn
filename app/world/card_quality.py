"""Quét ô thẻ nhân vật rỗng nghĩa / chung chung (C3)."""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
import re
import tomllib
import unicodedata


_DEFAULT_PHRASES_PATH = Path(__file__).resolve().parent / "generic_card_phrases.toml"
_SYLLABLE_RE = re.compile(r"[^\W_]+", re.UNICODE)


@lru_cache(maxsize=4)
def load_generic_card_phrases(path: Path | None = None) -> tuple[str, ...]:
    """Đọc danh sách cụm chữ chung chung từ file dữ liệu TOML."""
    target = _DEFAULT_PHRASES_PATH if path is None else path
    raw_bytes = target.read_bytes()
    data = tomllib.loads(raw_bytes.decode("utf-8"))
    raw_phrases = data.get("phrases")
    if not isinstance(raw_phrases, list):
        return ()
    result: list[str] = []
    for item in raw_phrases:
        if isinstance(item, str):
            cleaned = unicodedata.normalize("NFC", item).strip()
            if cleaned:
                result.append(cleaned)
    return tuple(result)


def scan_generic_card_phrases(
    text: str,
    phrases: Sequence[str] | None = None,
) -> list[dict[str, str]]:
    """Tìm các cụm chữ chung chung trong một ô thẻ (NFC, không bỏ dấu, theo ranh giới âm tiết)."""
    if not isinstance(text, str) or not text.strip():
        return []
    nfc_text = unicodedata.normalize("NFC", text)
    folded_text = nfc_text.casefold()
    phrase_list = load_generic_card_phrases() if phrases is None else phrases

    warnings: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw_phrase in phrase_list:
        if not isinstance(raw_phrase, str):
            continue
        phrase_nfc = unicodedata.normalize("NFC", raw_phrase).strip()
        if not phrase_nfc:
            continue
        phrase_cf = phrase_nfc.casefold()
        if phrase_cf in seen:
            continue
        syls = _SYLLABLE_RE.findall(phrase_cf)
        if not syls:
            continue
        pattern = re.compile(
            r"(?<![^\W_])" + r"\s+".join(re.escape(w) for w in syls) + r"(?![^\W_])",
            flags=re.UNICODE,
        )
        if pattern.search(folded_text):
            seen.add(phrase_cf)
            warnings.append(
                {
                    "code": "CARD_GENERIC_PHRASE",
                    "phrase": phrase_nfc,
                    "message": f'Ô này còn chung chung ("{phrase_nfc}"), nên viết rõ hơn.',
                }
            )
    return warnings
