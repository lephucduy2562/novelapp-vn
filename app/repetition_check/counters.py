"""Ba bộ đếm lặp qua nhiều chương (01 §4.6, 07 §10): cụm lặp, hình ảnh so sánh và ống kính."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
import re
from typing import Any
import unicodedata

from app.style_check.checker import (
    _REPEAT_STOPWORDS,
    _build_part_slices,
    _collect_proper_noun_tokens,
    _compile_phrase_pattern,
    _exception_spans_for_slice,
    _is_in_exceptions,
    _is_stopword_at,
    normalize_text,
)

LENS_GROUPS: dict[str, tuple[str, ...]] = {
    "eyes": (
        "mắt",
        "ánh mắt",
        "đôi mắt",
        "ánh nhìn",
        "cái nhìn",
        "liếc",
        "nhìn chằm chằm",
        "đồng tử",
        "mí mắt",
        "hàng mi",
    ),
    "hands": (
        "bàn tay",
        "ngón tay",
        "nắm tay",
        "lòng bàn tay",
        "móng tay",
        "siết",
        "nắm chặt",
    ),
    "mouth_smile": (
        "môi",
        "khóe môi",
        "khóe miệng",
        "nụ cười",
        "mỉm cười",
        "nhếch mép",
        "cười khẩy",
    ),
    "breath": (
        "hơi thở",
        "thở dài",
        "thở hắt",
        "hít",
        "nín thở",
        "thở phào",
    ),
    "voice": (
        "giọng",
        "giọng nói",
        "thì thầm",
        "gằn",
        "nghẹn giọng",
        "cất giọng",
    ),
    "heart": (
        "tim",
        "trái tim",
        "nhịp tim",
        "lồng ngực",
    ),
    "silence": (
        "im lặng",
        "yên lặng",
        "lặng im",
        "khoảng lặng",
        "tĩnh lặng",
    ),
}

_LENS_EXCEPTIONS: tuple[str, ...] = (
    "ra mắt",
    "mắt xích",
    "mắt cá",
    "môi trường",
    "môi giới",
    "hít đất",
)

SIMILE_MOTIFS: tuple[str, ...] = (
    "sóng ngầm",
    "cơn bão",
    "giông tố",
    "gốc rễ",
    "cội nguồn",
    "chiếc lồng",
    "sợi dây",
    "vực thẳm",
    "bóng tối",
    "ngọn lửa",
)

_SIMILE_MARKERS: tuple[tuple[str, ...], ...] = (
    ("chẳng", "khác", "gì"),
    ("giống", "như"),
    ("tựa", "như"),
    ("như",),
    ("tựa",),
)

_SIMILE_LEADING_PARTICLES: frozenset[str] = frozenset({"một", "những", "cái", "con"})

_SIMILE_COMMON_EXCEPTIONS: tuple[str, ...] = (
    "như thế",
    "như vậy",
    "như thường",
    "như cũ",
    "hình như",
    "dường như",
    "như ý",
    "như trước",
)

# Các cụm miễn "như" liên từ và "tựa" động từ theo 07 §10 (ngoài các cụm ở trên)
_SIMILE_GRAMMAR_EXCEPTIONS: tuple[str, ...] = (
    "như đã",
    "như mọi",
    "cũng như",
    "tựa vào",
    "tựa lưng",
    "tựa đầu",
    "tựa cửa",
)

_COMPILED_LENS_PATTERNS: dict[str, re.Pattern] = {
    group_key: re.compile(
        r"(?<![^\W\d_])(?:"
        + "|".join(
            re.escape(normalize_text(term).lower())
            for term in sorted(terms, key=lambda s: (-len(s.split()), -len(s)))
        )
        + r")(?![^\W\d_])",
        re.IGNORECASE,
    )
    for group_key, terms in LENS_GROUPS.items()
}

_COMPILED_LENS_EXCEPTIONS: list[re.Pattern] = [
    _compile_phrase_pattern(normalize_text(exc).lower()) for exc in _LENS_EXCEPTIONS
]

_SIMILE_MOTIF_TUPLES: list[tuple[str, tuple[str, ...]]] = [
    (
        normalize_text(motif).lower(),
        tuple(normalize_text(motif).lower().split()),
    )
    for motif in sorted(SIMILE_MOTIFS, key=lambda m: (-len(m.split()), m))
]

_CACHED_SIMILE_EXCEPTIONS: list[re.Pattern] | None = None


def _get_simile_exception_patterns() -> list[re.Pattern]:
    global _CACHED_SIMILE_EXCEPTIONS
    if _CACHED_SIMILE_EXCEPTIONS is not None:
        return _CACHED_SIMILE_EXCEPTIONS
    _CACHED_SIMILE_EXCEPTIONS = [
        _compile_phrase_pattern(normalize_text(exc).lower())
        for exc in (*_SIMILE_COMMON_EXCEPTIONS, *_SIMILE_GRAMMAR_EXCEPTIONS)
    ]
    return _CACHED_SIMILE_EXCEPTIONS


def _narration_slices(text: str) -> tuple[str, list[Any]]:
    if not text or not text.strip():
        return ("", [])
    nfc = unicodedata.normalize("NFC", text)
    match_copy = normalize_text(text)
    if len(match_copy) != len(nfc):
        match_copy = nfc
    all_slices = _build_part_slices(nfc, match_copy)
    return (nfc, [sl for sl in all_slices if sl.text_part == "narration"])


def count_repeated_phrases(text: str) -> dict[str, int]:
    """Đếm cụm 3–6 âm tiết trong lời kể (K), bỏ tên riêng, hư từ và từ xưng hô."""
    nfc, narr_slices = _narration_slices(text)
    if not narr_slices:
        return {}

    proper_nouns = _collect_proper_noun_tokens(narr_slices)
    ngram_occs: dict[tuple[str, ...], list[tuple[int, int]]] = defaultdict(list)

    for sl in narr_slices:
        for sent in sl.sentences:
            toks = sent.tokens
            t_len = len(toks)
            stop_flags = [_is_stopword_at(toks, j, nfc) for j in range(t_len)]
            content_flags = [
                (not stop_flags[j])
                and (toks[j].norm not in proper_nouns)
                and (not toks[j].norm.isdigit())
                and any(ch.isalpha() for ch in toks[j].norm)
                for j in range(t_len)
            ]
            for n_len in (6, 5, 4, 3):
                for idx in range(t_len - n_len + 1):
                    if stop_flags[idx] or stop_flags[idx + n_len - 1]:
                        continue
                    window_toks = toks[idx : idx + n_len]
                    norms = tuple(t.norm for t in window_toks)
                    if any(n in proper_nouns or n.isdigit() for n in norms):
                        continue
                    content_cnt = sum(
                        1 for k in range(idx, idx + n_len) if content_flags[k]
                    )
                    if content_cnt < 2:
                        continue
                    span_s = window_toks[0].start
                    span_e = window_toks[-1].end
                    inner_text = sl.masked[span_s - sl.start : span_e - sl.start]
                    if any(p in inner_text for p in (",", ";", ":", "—", "–", "(", ")")):
                        continue
                    ngram_occs[norms].append((span_s, span_e))

    counts: dict[str, int] = {}
    for norms, occs in ngram_occs.items():
        occs.sort()
        non_overlapping: list[tuple[int, int]] = []
        for s, e in occs:
            if not non_overlapping or s >= non_overlapping[-1][1]:
                non_overlapping.append((s, e))
        if non_overlapping:
            counts[" ".join(norms)] = len(non_overlapping)
    return counts


def _find_motif_in_tokens(after_tokens: Sequence[Any]) -> tuple[str, int] | None:
    """Tìm mô-típ xuất hiện trong phần tối đa 4 âm tiết sau chữ so sánh; trả (tên mô-típ, end_offset)."""
    if not after_tokens:
        return None
    norms = tuple(t.norm for t in after_tokens)
    t_len = len(norms)
    for start in range(t_len):
        for motif_name, motif_toks in _SIMILE_MOTIF_TUPLES:
            m_len = len(motif_toks)
            if start + m_len <= t_len and norms[start : start + m_len] == motif_toks:
                return (motif_name, after_tokens[start + m_len - 1].end)
    return None


def extract_simile_occurrences(text: str) -> list[tuple[str, int, int]]:
    """Trích các lần xuất hiện hình ảnh so sánh và mô-típ (tên, start_offset, end_offset) trong K."""
    nfc, narr_slices = _narration_slices(text)
    if not narr_slices:
        return []

    exc_patterns = _get_simile_exception_patterns()
    occurrences: list[tuple[str, int, int]] = []

    for sl in narr_slices:
        exc_spans = _exception_spans_for_slice(sl.masked, sl.start, exc_patterns)
        for sent in sl.sentences:
            toks = sent.tokens
            t_len = len(toks)
            idx = 0
            while idx < t_len:
                matched_marker_len = 0
                for marker in _SIMILE_MARKERS:
                    m_len = len(marker)
                    if idx + m_len > t_len:
                        continue
                    if tuple(toks[idx + k].norm for k in range(m_len)) != marker:
                        continue
                    contiguous = True
                    for k in range(m_len - 1):
                        if not nfc[toks[idx + k].end : toks[idx + k + 1].start].isspace():
                            contiguous = False
                            break
                    if contiguous:
                        matched_marker_len = m_len
                        break

                if matched_marker_len == 0:
                    idx += 1
                    continue

                marker_start = toks[idx].start
                marker_end = toks[idx + matched_marker_len - 1].end
                if _is_in_exceptions(marker_start, marker_end, exc_spans):
                    idx += 1
                    continue

                after_tokens = []
                prev_tok = toks[idx + matched_marker_len - 1]
                for step in range(4):
                    pos = idx + matched_marker_len + step
                    if pos >= t_len:
                        break
                    cand = toks[pos]
                    if not nfc[prev_tok.end : cand.start].isspace():
                        break
                    if not any(ch.isalpha() for ch in cand.norm):
                        break
                    after_tokens.append(cand)
                    prev_tok = cand

                # Mô-típ chỉ tính khi nằm trong tối đa 4 âm tiết sau chữ so sánh, không đếm đôi
                motif_hit = _find_motif_in_tokens(after_tokens)
                if motif_hit is not None:
                    motif_name, motif_end = motif_hit
                    occurrences.append((motif_name, marker_start, motif_end))
                    idx += matched_marker_len
                    continue

                strip_idx = 0
                while (
                    strip_idx < len(after_tokens)
                    and after_tokens[strip_idx].norm in _SIMILE_LEADING_PARTICLES
                ):
                    strip_idx += 1
                remaining = after_tokens[strip_idx:]
                if not remaining:
                    idx += matched_marker_len
                    continue

                if (
                    len(remaining) >= 2
                    and remaining[1].norm in _REPEAT_STOPWORDS
                    and remaining[0].norm not in _REPEAT_STOPWORDS
                ):
                    img_tokens = remaining[:1]
                else:
                    img_tokens = remaining[:2]

                image_name = " ".join(t.norm for t in img_tokens)
                occurrences.append((image_name, marker_start, img_tokens[-1].end))
                idx += matched_marker_len

    occurrences.sort(key=lambda item: (item[1], item[2], item[0]))
    return occurrences


def count_simile_images(text: str) -> dict[str, int]:
    """Đếm số lần từng hình ảnh so sánh và mô-típ xuất hiện trong lời kể (K)."""
    counts: dict[str, int] = defaultdict(int)
    for image_name, _, _ in extract_simile_occurrences(text):
        counts[image_name] += 1
    return dict(counts)


def count_lens_mentions(text: str) -> dict[str, int]:
    """Đếm số lần nhắc từng nhóm ống kính trong lời kể (K), áp dụng danh sách miễn."""
    counts: dict[str, int] = {group_key: 0 for group_key in LENS_GROUPS}
    _, narr_slices = _narration_slices(text)
    if not narr_slices:
        return counts

    for sl in narr_slices:
        exc_spans = _exception_spans_for_slice(
            sl.masked, sl.start, _COMPILED_LENS_EXCEPTIONS
        )
        for group_key, pattern in _COMPILED_LENS_PATTERNS.items():
            for match in pattern.finditer(sl.masked):
                abs_s = sl.start + match.start()
                abs_e = sl.start + match.end()
                if not _is_in_exceptions(abs_s, abs_e, exc_spans):
                    counts[group_key] += 1
    return counts


def _is_contiguous_subphrase(sub_tokens: tuple[str, ...], full_tokens: tuple[str, ...]) -> bool:
    sub_len = len(sub_tokens)
    full_len = len(full_tokens)
    if sub_len >= full_len:
        return False
    for start in range(full_len - sub_len + 1):
        if full_tokens[start : start + sub_len] == sub_tokens:
            return True
    return False


def aggregate_repeated_phrases(
    chapter_phrase_counts: Sequence[dict[str, int]],
    *,
    min_chapters: int = 3,
    max_items: int = 20,
) -> list[dict[str, Any]]:
    """Gộp cụm lặp qua cửa sổ nhiều chương, lọc >= min_chapters và giữ tối đa max_items."""
    chapter_presence: dict[str, int] = defaultdict(int)
    total_counts: dict[str, int] = defaultdict(int)

    for ch_counts in chapter_phrase_counts:
        if not ch_counts:
            continue
        for phrase, cnt in ch_counts.items():
            if int(cnt) > 0:
                chapter_presence[phrase] += 1
                total_counts[phrase] += int(cnt)

    qualifying: list[tuple[str, tuple[str, ...], int, int]] = []
    for phrase, ch_cnt in chapter_presence.items():
        if ch_cnt >= min_chapters:
            tokens = tuple(phrase.split())
            qualifying.append((phrase, tokens, ch_cnt, total_counts[phrase]))

    # Bỏ cụm ngắn bị bao trọn trong cụm dài có số chương và tổng lần >= cụm ngắn
    qualifying.sort(key=lambda item: (-len(item[1]), -item[3], -item[2], item[0]))
    kept: list[tuple[str, tuple[str, ...], int, int]] = []
    for phrase, tokens, ch_cnt, tot_cnt in qualifying:
        subsumed = any(
            _is_contiguous_subphrase(tokens, longer_tokens)
            and ch_cnt <= longer_ch_cnt
            and tot_cnt <= longer_tot_cnt
            for _, longer_tokens, longer_ch_cnt, longer_tot_cnt in kept
        )
        if not subsumed:
            kept.append((phrase, tokens, ch_cnt, tot_cnt))

    kept.sort(key=lambda item: (-item[3], -item[2], -len(item[1]), item[0]))
    return [
        {
            "phrase": phrase,
            "count": tot_cnt,
            "chapter_count": ch_cnt,
        }
        for phrase, _, ch_cnt, tot_cnt in kept[:max_items]
    ]


def aggregate_simile_images(
    window5_counts: Sequence[dict[str, int]],
    window30_counts: Sequence[dict[str, int]],
    *,
    threshold_5: int = 4,
    threshold_30: int = 10,
) -> dict[str, dict[str, int]]:
    """Gộp hình ảnh so sánh qua cửa sổ 5 và 30 chương, trả các hình ảnh đạt ngưỡng."""
    c5: dict[str, int] = defaultdict(int)
    ch5: dict[str, int] = defaultdict(int)
    for item in window5_counts:
        if not item:
            continue
        for img, cnt in item.items():
            val = int(cnt)
            if val > 0:
                c5[img] += val
                ch5[img] += 1

    c30: dict[str, int] = defaultdict(int)
    ch30: dict[str, int] = defaultdict(int)
    for item in window30_counts:
        if not item:
            continue
        for img, cnt in item.items():
            val = int(cnt)
            if val > 0:
                c30[img] += val
                ch30[img] += 1

    all_images = set(c5.keys()) | set(c30.keys())
    over_threshold: dict[str, dict[str, int]] = {}
    for img in sorted(all_images):
        cnt5 = c5.get(img, 0)
        cnt30 = c30.get(img, 0)
        if cnt5 >= threshold_5 or cnt30 >= threshold_30:
            over_threshold[img] = {
                "count_5": cnt5,
                "chapter_count_5": ch5.get(img, 0),
                "count_30": cnt30,
                "chapter_count_30": ch30.get(img, 0),
            }
    return over_threshold


def aggregate_lens_counts(chapter_lens_counts: Sequence[dict[str, int]]) -> dict[str, int]:
    """Cộng tổng số lần nhắc từng nhóm ống kính qua các chương trong cửa sổ."""
    totals: dict[str, int] = {group_key: 0 for group_key in LENS_GROUPS}
    for item in chapter_lens_counts:
        if not item:
            continue
        for group_key in LENS_GROUPS:
            totals[group_key] += int(item.get(group_key, 0))
    return totals
