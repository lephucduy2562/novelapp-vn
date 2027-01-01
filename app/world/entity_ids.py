"""Bỏ mã định danh (C-<id>, E-<id>, S-<id>, G-<id>, T-<id>, D-<id>, F-<id>, L-<id>) khỏi chữ hiển thị cho tác giả."""

from __future__ import annotations

import re
import unicodedata

_CHAR_TOKEN_RE = re.compile(r"\bC-([1-9][0-9]*)\b")
_OTHER_ENTITY_ID_RE = re.compile(r"\b[ESGTL]-[0-9]+\b")
_OTHER_ENTITY_ID_WITH_DF_RE = re.compile(r"\b[ESGTDFL]-[0-9]+\b")
_EMPTY_BRACKETS_RE = re.compile(r"\([ \t]*\)|\[[ \t]*\]")
_MULTI_SPACE_RE = re.compile(r"[ \t]+")
_SPACE_BEFORE_PUNCT_RE = re.compile(r" +([,.;:!?\)])")
_WORD_CHAR_RE = re.compile(r"\w")
_CONNECTOR_WORDS_PATTERN = r"(?:đến|tới|và|hoặc)"


def _pick_sentinels(text: str) -> tuple[str, str]:
    """Chọn hai ký tự đánh dấu tạm khác nhau không xuất hiện trong văn bản."""
    chosen: list[str] = []
    for code in (0, 0xE000, 0xE001, 0xE002, 0xE003):
        ch = chr(code)
        if ch not in text:
            chosen.append(ch)
            if len(chosen) == 2:
                return chosen[0], chosen[1]
    code = 0xE004
    while len(chosen) < 2:
        ch = chr(code)
        if ch not in text and ch not in chosen:
            chosen.append(ch)
        code += 1
    return chosen[0], chosen[1]


def _clean_stripped_punctuation(text: str, sentinel: str, bracket_sentinel: str) -> str:
    """Chỉ dọn ngoặc rỗng, dấu câu và từ nối mồ côi nằm sát chỗ vừa bỏ mã."""
    esc = re.escape(sentinel)
    besc = re.escape(bracket_sentinel)
    any_s = rf"(?:{esc}|{besc})"

    merge_code_run_re = re.compile(
        rf"{esc}(?:[ \t,;\-–]|\b{_CONNECTOR_WORDS_PATTERN}\b)+{esc}",
        re.IGNORECASE,
    )
    merge_bracket_left_re = re.compile(rf"{besc}[ \t]*[,;][ \t]*{any_s}")
    merge_bracket_right_re = re.compile(rf"{any_s}[ \t]*[,;][ \t]*{besc}")

    junk_atom = rf"(?:{any_s}|[ \t,;\-–]|\b{_CONNECTOR_WORDS_PATTERN}\b)"
    junk_paren_re = re.compile(
        rf"\((?={junk_atom}*{any_s}){junk_atom}*\)|\[(?={junk_atom}*{any_s}){junk_atom}*\]",
        re.IGNORECASE,
    )

    lead_start_s_re = re.compile(
        rf"^[ \t]*{esc}[ \t]*(?:[,;\-–]+[ \t]*|\b{_CONNECTOR_WORDS_PATTERN}\b(?=[ \t,;]|$)[ \t]*)+",
        re.IGNORECASE,
    )
    lead_open_s_re = re.compile(
        rf"([\(\[:][ \t]*){esc}[ \t]*(?:[,;\-–]+[ \t]*|\b{_CONNECTOR_WORDS_PATTERN}\b(?=[ \t,;]|$)[ \t]*)+",
        re.IGNORECASE,
    )
    lead_start_b_re = re.compile(rf"^[ \t]*{besc}[ \t]*[,;\-–]+[ \t]*")
    lead_open_b_re = re.compile(rf"([\(\[:][ \t]*){besc}[ \t]*[,;\-–]+[ \t]*")

    trail_s_re = re.compile(
        rf"(?:[ \t]*[,;\-–]+|(?:[ \t]+|[ \t]*[,;][ \t]*)\b{_CONNECTOR_WORDS_PATTERN}\b)[ \t]*{esc}(?=[ \t]*(?:$|[\)\]\.;!?]))",
        re.IGNORECASE,
    )
    trail_b_re = re.compile(
        rf"[ \t]*[,;\-–]+[ \t]*{besc}(?=[ \t]*(?:$|[\)\]\.;!?]))"
    )

    mid_dup_punct_re = re.compile(rf"([,;])[ \t]*{any_s}[ \t]*[,;]")

    result = text
    while True:
        prev = result
        result = merge_code_run_re.sub(sentinel, result)
        result = merge_bracket_left_re.sub(bracket_sentinel, result)
        result = merge_bracket_right_re.sub(bracket_sentinel, result)
        result = junk_paren_re.sub(bracket_sentinel, result)
        result = lead_start_s_re.sub(sentinel, result)
        result = lead_open_s_re.sub(rf"\1{sentinel}", result)
        result = lead_start_b_re.sub(bracket_sentinel, result)
        result = lead_open_b_re.sub(rf"\1{bracket_sentinel}", result)
        result = trail_s_re.sub(sentinel, result)
        result = trail_b_re.sub(bracket_sentinel, result)
        result = mid_dup_punct_re.sub(rf"\1{bracket_sentinel}", result)
        if result == prev:
            break

    collapse_sentinels_re = re.compile(rf"(?:{esc}|{besc})(?:[ \t]*(?:{esc}|{besc}))*")
    space_after_open_s_re = re.compile(rf"([\(\[])[ \t]*{besc}[ \t]*")
    space_before_punct_s_re = re.compile(rf"[ \t]*{besc}[ \t]*([,.;:!?\)\]])")
    edge_start_s_re = re.compile(rf"^[ \t]*{besc}[ \t]*")
    edge_end_s_re = re.compile(rf"[ \t]*{besc}[ \t]*$")
    double_space_s_re = re.compile(rf"[ \t]+{besc}[ \t]+")

    result = collapse_sentinels_re.sub(bracket_sentinel, result)
    result = space_after_open_s_re.sub(r"\1", result)
    result = space_before_punct_s_re.sub(r"\1", result)
    result = edge_start_s_re.sub("", result)
    result = edge_end_s_re.sub("", result)
    result = double_space_s_re.sub(" ", result)
    return result.replace(bracket_sentinel, "")


def strip_entity_ids(
    text: str | None,
    names_by_character_id: dict[int, str],
    *,
    strip_debt_fact_ids: bool = False,
) -> str:
    """Đổi C-<id> sang tên nhân vật (không lặp nếu tên đã đứng ngay sau) và xóa mã E/S/G/T/L (thêm D/F khi gửi AI)."""
    if text is None:
        return ""
    raw = str(text)
    if not raw:
        return ""

    work = unicodedata.normalize("NFC", raw)
    sentinel, bracket_sentinel = _pick_sentinels(work)
    removed_any = False

    norm_names: dict[int, str] = {}
    if names_by_character_id:
        for raw_cid, raw_name in names_by_character_id.items():
            if isinstance(raw_name, str):
                nfc_name = unicodedata.normalize("NFC", raw_name)
                if nfc_name:
                    norm_names[int(raw_cid)] = nfc_name

    parts: list[str] = []
    pos = 0
    for match in _CHAR_TOKEN_RE.finditer(work):
        start, end = match.span()
        if start < pos:
            continue
        parts.append(work[pos:start])
        cid = int(match.group(1))
        name = norm_names.get(cid)
        if name is not None:
            prefix = " " + name
            if work.startswith(prefix, end):
                after_idx = end + len(prefix)
                if after_idx == len(work) or not _WORD_CHAR_RE.match(work[after_idx]):
                    # Tên đúng đã đứng ngay sau khoảng trắng: bỏ mã và khoảng trắng đó, giữ tên
                    pos = end + 1
                    continue
            parts.append(name)
        else:
            parts.append(sentinel)
            removed_any = True
        pos = end
    parts.append(work[pos:])
    result = "".join(parts)

    other_id_re = (
        _OTHER_ENTITY_ID_WITH_DF_RE if strip_debt_fact_ids else _OTHER_ENTITY_ID_RE
    )
    result, sub_count = other_id_re.subn(sentinel, result)
    if sub_count > 0:
        removed_any = True

    if removed_any:
        result = _clean_stripped_punctuation(result, sentinel, bracket_sentinel)
    else:
        result = _EMPTY_BRACKETS_RE.sub("", result)
        result = _MULTI_SPACE_RE.sub(" ", result)
        result = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", result)

    result = result.strip()
    return unicodedata.normalize("NFC", result)
