"""Khớp tên nhân vật dùng chung (C1) và bộ quét cảnh báo tên nhân vật mới (C2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
import re
from typing import Any
import unicodedata


_NAME_TOKEN_RE = re.compile(r"[^\W\d_]+", re.UNICODE)

# Phụ âm đầu tiếng Việt nhiều chữ cái (kiểm dài trước, ngắn sau)
_MULTI_CHAR_ONSETS: tuple[str, ...] = (
    "ngh",
    "ng",
    "nh",
    "ch",
    "tr",
    "th",
    "kh",
    "ph",
    "gi",
    "qu",
    "gh",
)

# Bỏ dấu thanh trên nguyên âm đầu để gom âm đầu (ví dụ "Ánh" và "An" cùng âm "a"), vẫn giữ nguyên phân biệt a/ă/â, e/ê, o/ô/ơ, u/ư
_VOWEL_TONE_STRIP_MAP: dict[str, str] = {
    "à": "a", "á": "a", "ả": "a", "ã": "a", "ạ": "a",
    "ằ": "ă", "ắ": "ă", "ẳ": "ă", "ẵ": "ă", "ặ": "ă",
    "ầ": "â", "ấ": "â", "ẩ": "â", "ẫ": "â", "ậ": "â",
    "è": "e", "é": "e", "ẻ": "e", "ẽ": "e", "ẹ": "e",
    "ề": "ê", "ế": "ê", "ể": "ê", "ễ": "ê", "ệ": "ê",
    "ì": "i", "í": "i", "ỉ": "i", "ĩ": "i", "ị": "i",
    "ò": "o", "ó": "o", "ỏ": "o", "õ": "o", "ọ": "o",
    "ồ": "ô", "ố": "ô", "ổ": "ô", "ỗ": "ô", "ộ": "ô",
    "ờ": "ơ", "ớ": "ơ", "ở": "ơ", "ỡ": "ơ", "ợ": "ơ",
    "ù": "u", "ú": "u", "ủ": "u", "ũ": "u", "ụ": "u",
    "ừ": "ư", "ứ": "ư", "ử": "ư", "ữ": "ư", "ự": "ư",
    "ỳ": "y", "ý": "y", "ỷ": "y", "ỹ": "y", "ỵ": "y",
}

DEFAULT_ONSET_MIN_CAST = 4


@dataclass(frozen=True)
class NameMatchResult:
    """Kết quả khớp tên nhân vật: matched (đúng một người), not_found hoặc ambiguous (nhiều người)."""

    status: str
    character_id: int | None
    matched_ids: tuple[int, ...] = ()


def normalize_character_name_key(text: str) -> str:
    """Chuẩn hóa tên nhân vật để so sánh: NFC, gộp khoảng trắng, không phân biệt hoa thường, giữ nguyên dấu."""
    if not isinstance(text, str):
        return ""
    nfc = unicodedata.normalize("NFC", text)
    compact = " ".join(nfc.split())
    return compact.casefold()


def _extract_aliases(raw_aliases: Any) -> list[str]:
    if isinstance(raw_aliases, str) and raw_aliases.strip():
        try:
            parsed = json.loads(raw_aliases)
        except json.JSONDecodeError:
            parsed = []
        if isinstance(parsed, list):
            return [a for a in parsed if isinstance(a, str) and a.strip()]
        return []
    if isinstance(raw_aliases, (list, tuple)):
        return [a for a in raw_aliases if isinstance(a, str) and a.strip()]
    return []


def match_character_name(
    query: str,
    characters: Sequence[Mapping[str, Any]],
) -> NameMatchResult:
    """So chuỗi tên với danh sách nhân vật (tên chính và tên gọi khác) sau NFC, không bỏ dấu."""
    query_key = normalize_character_name_key(query)
    if not query_key:
        return NameMatchResult(status="not_found", character_id=None, matched_ids=())

    matched_set: set[int] = set()
    for ch in characters:
        if not isinstance(ch, Mapping):
            continue
        raw_cid = ch.get("id")
        if raw_cid is None or isinstance(raw_cid, bool):
            continue
        try:
            cid = int(raw_cid)
        except (TypeError, ValueError):
            continue
        if ch.get("deleted") not in (None, 0, False):
            continue

        candidates: list[str] = []
        raw_name = ch.get("name")
        if isinstance(raw_name, str) and raw_name.strip():
            candidates.append(raw_name)
        candidates.extend(_extract_aliases(ch.get("aliases")))

        for cand in candidates:
            if normalize_character_name_key(cand) == query_key:
                matched_set.add(cid)
                break

    if not matched_set:
        return NameMatchResult(status="not_found", character_id=None, matched_ids=())

    sorted_ids = tuple(sorted(matched_set))
    if len(sorted_ids) == 1:
        return NameMatchResult(
            status="matched",
            character_id=sorted_ids[0],
            matched_ids=sorted_ids,
        )
    return NameMatchResult(
        status="ambiguous",
        character_id=None,
        matched_ids=sorted_ids,
    )


def _split_name_syllables(name: str) -> list[str]:
    nfc = unicodedata.normalize("NFC", name).strip()
    if not nfc:
        return []
    return _NAME_TOKEN_RE.findall(nfc)


def extract_vietnamese_onset(word: str) -> str:
    """Tách âm đầu tiếng Việt của một âm tiết (xét cụm 3, 2 chữ cái trước rồi 1 chữ cái)."""
    nfc = unicodedata.normalize("NFC", word).strip().casefold()
    tokens = _NAME_TOKEN_RE.findall(nfc)
    if not tokens:
        return ""
    syl = tokens[0]
    for onset in _MULTI_CHAR_ONSETS:
        if syl.startswith(onset):
            return onset
    first_ch = syl[0]
    return _VOWEL_TONE_STRIP_MAP.get(first_ch, first_ch)


def scan_new_character_name(
    new_name: str,
    existing_characters: Sequence[Mapping[str, Any]],
    *,
    exclude_character_id: int | None = None,
    min_cast_for_onset: int = DEFAULT_ONSET_MIN_CAST,
) -> list[dict[str, str]]:
    """Quét tên nhân vật mới so với dàn đã có (chỉ báo, không chặn): trùng họ+đệm, trùng tên gọi, quá nửa cùng âm đầu."""
    new_nfc = unicodedata.normalize("NFC", new_name).strip() if isinstance(new_name, str) else ""
    new_syls = _split_name_syllables(new_nfc)
    if not new_syls:
        return []

    new_syls_cf = [s.casefold() for s in new_syls]
    new_given_cf = new_syls_cf[-1]
    new_prefix_cf = tuple(new_syls_cf[:-1]) if len(new_syls_cf) >= 3 else None
    new_onset = extract_vietnamese_onset(new_syls[-1])

    warnings: list[dict[str, str]] = []
    seen_same_surname_middle: set[str] = set()
    seen_same_given: set[str] = set()
    existing_onsets: list[str] = []

    for ch in existing_characters:
        if not isinstance(ch, Mapping):
            continue
        raw_cid = ch.get("id")
        if exclude_character_id is not None and raw_cid is not None and not isinstance(raw_cid, bool):
            try:
                if int(raw_cid) == int(exclude_character_id):
                    continue
            except (TypeError, ValueError):
                pass
        if ch.get("deleted") not in (None, 0, False):
            continue

        raw_old_name = ch.get("name")
        if not isinstance(raw_old_name, str):
            continue
        old_name = unicodedata.normalize("NFC", raw_old_name).strip()
        old_syls = _split_name_syllables(old_name)
        if not old_syls:
            continue

        old_syls_cf = [s.casefold() for s in old_syls]
        old_given_cf = old_syls_cf[-1]
        old_onset = extract_vietnamese_onset(old_syls[-1])
        if old_onset:
            existing_onsets.append(old_onset)

        if new_prefix_cf is not None and len(old_syls_cf) >= 3:
            if tuple(old_syls_cf[:-1]) == new_prefix_cf and old_name not in seen_same_surname_middle:
                seen_same_surname_middle.add(old_name)
                warnings.append(
                    {
                        "code": "NAME_SAME_SURNAME_MIDDLE",
                        "message": f"Tên này trùng họ và tên đệm với {old_name}.",
                    }
                )

        if old_given_cf == new_given_cf and old_name not in seen_same_given:
            seen_same_given.add(old_name)
            warnings.append(
                {
                    "code": "NAME_SAME_GIVEN",
                    "message": f"Tên này trùng tên gọi với {old_name}.",
                }
            )

    if new_onset:
        total_cast = len(existing_onsets) + 1
        if total_cast >= min_cast_for_onset:
            same_onset_count = sum(1 for o in existing_onsets if o == new_onset) + 1
            if same_onset_count * 2 > total_cast:
                warnings.append(
                    {
                        "code": "NAME_ONSET_MAJORITY",
                        "message": f'Quá nửa số người trong truyện có tên bắt đầu bằng âm "{new_onset}".',
                    }
                )

    return warnings
