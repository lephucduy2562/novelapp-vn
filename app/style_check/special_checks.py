"""Các phép dò không gói được bằng cụm từ hay khuôn chữ trong file luật (07_BANG_LUAT_MAY.md).

Mỗi hàm nhận (nfc, rule, matched_slices, all_slices, story_terms) và trả danh sách (start, end) đã sắp theo vị trí,
không chồng nhau. Việc so ngưỡng do `run_special_rule` lo chung.
"""

from __future__ import annotations

from collections import defaultdict
import re
from typing import Callable

from app.style_check.checker import (
    Finding,
    Rule,
    _collect_proper_noun_tokens,
    _compile_pattern_spec,
    _compute_region_words,
    _find_cooccur_matches_in_slices,
    _find_pattern_spans_in_sentence,
    _make_finding,
    _match_pattern_at,
    _PartSlice,
)

Span = tuple[int, int]
StoryTerms = list[tuple[str, str]] | None


def _words(expr: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![^\W_])(?:{expr})(?![^\W_])", re.IGNORECASE)


def _merge(spans: list[Span]) -> list[Span]:
    merged: list[Span] = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _search(
    slices: list[_PartSlice],
    pattern: re.Pattern[str],
    skip: re.Pattern[str] | None = None,
) -> list[Span]:
    return [
        (sl.start + m.start(), sl.start + m.end())
        for sl in slices
        for m in pattern.finditer(sl.masked)
        if not (skip and skip.match(sl.masked, m.start()))
    ]


# ------------------------------------------------------------------ Chữ

_HAN_RE = _words("hẳn")
_HAN_SKIP_PREVIOUS = frozenset({"bỏ", "chưa", "chẳng", "chắc"})
_HAN_SKIP_NEXT = frozenset({"là", "hoi", "đã", "sẽ", "phải", "đang", "cũng"})

_INTENSIFIED_ADJECTIVE_RE = _words(
    "(?:đỏ|trắng|đen|xanh|vàng|tím|xám|nâu|nóng|lạnh|mát|ấm|ướt|khô|nặng|nhẹ|sắc|cứng|mềm|trơn|thơm|ngọt|béo|"
    "đắng|chua|dài|ngắn|cao|sâu|mỏng|dày|tối|sáng|im|nhọn|bóng|giòn|đặc|căng|chật|kín|sạch|vắng|gầy) "
    "(?:ngắt|bệch|toát|buốt|cóng|rượi|lịm|sũng|đẫm|nhẹp|khốc|khỏng|trịch|trĩu|bẫng|tênh|lẻm|hoắt|quắc|ngắc|đờ|"
    "nhũn|oặt|phức|lừng|nức|ngát|xịt|ngoét|rực|chót|ngầu|sẫm|kịt|ngòm|sầm|om|mịt|bưng|loáng|choang|bong|lưỡng|"
    "tắp|phắc|ắng|lìm|bặt|tanh|teo|hoe|ối|au|lòm|lựng|ngoẵng|thượt|vút|hoắm|tang|cộp|cứng|rụm|tan|ngậy|quánh|"
    "rang|mít|ran|rẫy|hổi|sực|cong)"
)

# Chữ quen tay của model đang dùng, kèm số lần trong chương thì mới báo. Đổi model viết thì lập lại danh sách này.
_HABIT_WORDS: tuple[tuple[re.Pattern[str], int], ...] = tuple(
    (_words(expr), minimum)
    for expr, minimum in (
        ("gọn(?! gàng| ghẽ)", 3),
        ("nhịp(?! nhàng| tim| cầu)", 3),
        ("xoay(?! xở)", 3),
        ("nghiêng", 3),
        ("hắt(?! hơi| hủi| hiu)", 3),
        ("chạm(?! khắc| trổ)", 3),
        ("lướt", 3),
        ("cứng(?! cáp| cỏi| đầu)", 3),
        ("rụt(?! rè)", 3),
        (
            "(?:khoảng|mảng|dải) (?:sân|trống|không gian|hở|tối|sáng|đất|nền|hiên|tường|nước|hành lang|râm|"
            "nắng|lặng|im)",
            3,
        ),
        ("vệt", 2),
        ("phắt", 2),
        ("hạ (?:thấp )?giọng", 2),
        ("vang lên", 2),
        ("đúng lúc|ngay lúc (?:ấy|đó)|vừa lúc", 2),
        ("(?:đến|tới) mức", 2),
        (r"(?:không|chẳng|chả)(?: \w+){0,3} lấy (?:một|nửa)", 2),
    )
)

_PAUSE_RE = re.compile(
    r"(?<![^\W_])(?:"
    r"(?:khựng|dừng|ngừng|sững|lặng|im|chững|đứng|chờ|đợi|chần chừ|ngập ngừng)(?:\s+\w+){0,3}?\s+"
    r"(?:một|vài|mấy|đúng|nửa)\s+(?:thoáng|giây|nhịp|tích tắc)"
    r"|khựng"
    r"|(?:một|vài|mấy|đúng|nửa)\s+(?:thoáng|giây|tích tắc)"
    r")(?![^\W_])(?!\s+đồng hồ)",
    re.IGNORECASE,
)


def _find_han(_nfc: str, _rule: Rule, slices: list[_PartSlice], _all: list[_PartSlice], _terms: StoryTerms) -> list[Span]:
    """Chữ "hẳn" chỉ mức; trừ "bỏ hẳn", "chưa hẳn" và chữ "hẳn" mang nghĩa phỏng đoán."""
    spans: list[Span] = []
    for sl in slices:
        for m in _HAN_RE.finditer(sl.masked):
            before = sl.masked[: m.start()].rstrip(" ")
            if not before or before[-1] in '.!?…,;:—–“”"\n':
                continue
            previous = (re.findall(r"\w+", before[-40:]) or [""])[-1].lower()
            following = sl.masked[m.end() : m.end() + 12].lower().split()
            if previous in _HAN_SKIP_PREVIOUS:
                continue
            if following and re.sub(r"\W", "", following[0]) in _HAN_SKIP_NEXT:
                continue
            spans.append((sl.start + m.start(), sl.start + m.end()))
    return spans


def _find_habit_words(_nfc: str, _rule: Rule, slices: list[_PartSlice], _all: list[_PartSlice], _terms: StoryTerms) -> list[Span]:
    """Đếm riêng từng nhóm chữ; nhóm nào đủ số lần trong chương thì báo mọi chỗ của nhóm ấy."""
    spans: list[Span] = []
    for pattern, minimum in _HABIT_WORDS:
        group = _search(slices, pattern)
        if len(group) >= minimum:
            spans.extend(group)
    return _merge(spans)


# ------------------------------------------------------------------ Vế câu

_BODY_TAIL_RE = re.compile(
    r",\s*(?:(?:hai |một |mấy )?tay|bàn tay|ngón tay|(?:hai |đôi )?mắt|ánh mắt|giọng|mặt|nét mặt|vẻ mặt|khuôn mặt|"
    r"gương mặt|(?:hai )?vai|lưng|miệng|môi|khóe môi|khóe miệng|đầu|(?:hai )?chân)(?![^\W_])",
    re.IGNORECASE,
)
_BODY_TAIL_SKIP_RE = re.compile(
    r",\s*(?:đầu (?:óc|tiên|đuôi|làng|ngõ|mũi)|mặt (?:trời|trăng|đất|bàn|ao|đường|nước|khác)|tay áo|"
    r"chân (?:trời|núi)|miệng giếng|lưng chừng|môi trường)(?![^\W_])",
    re.IGNORECASE,
)
_TOP_DEGREE_TAIL_RE = re.compile(
    r"(?<![^\W_])(?:hơn bao giờ hết|đến nao lòng|đến lạ (?:kỳ|lùng|thường)|"
    r"đến lạ(?=\s*[,.;:!?…—–]|\s*$))(?![^\W_])",
    re.IGNORECASE | re.MULTILINE,
)
_EXAGGERATION_RE = _words(
    "(?:đến|tới) (?:mức|nỗi|độ|trắng|nghẹt|ngạt|nghẹn|lạc|bật|tê|buốt|đau|rát|điếc|chói|nhức|ê|cứng|đỏ|tái|xanh|"
    "run|ứa|chảy|rớm|rách|khản|khô|cháy|ngộp|ngộ|nao|thắt|nín|lặng|ngẩn|ngốc|đờ|lạnh|nóng|rợn|gai|đáng|kỳ|lạ|khó|"
    "ngột|phát|tím|nhũn|mềm|gần như|không)"
)
_EXAGGERATION_BEFORE_RE = re.compile(
    r"(?<![^\W_])(?:nhắc|nói|nghĩ|bàn|ập|kéo|để ý|chú ý|quan tâm|đề cập|động|tính|"
    r"(?:không|chẳng|chưa|chả|sao mà))\s+$",
    re.IGNORECASE,
)
_EXAGGERATION_AFTER_RE = re.compile(
    r"\s+(?:này|nào|tăng|giá|lương|độ|phí|sống)(?![^\W_])", re.IGNORECASE
)
# "Đến", "tới" là động từ đi lại, hoặc chữ đứng sau thuộc một cụm khác
_EXAGGERATION_SKIP_RE = _words(
    r"(?:đến|tới) (?:độ (?:tuổi|ổn định)|tái khám|khó khăn|"
    r"phát (?:thuốc|quà|tiền|lương|cơm|cháo|gạo|phần|báo|tờ|thư|biểu|triển|hiện|động|hành)|"
    r"không(?: (?:báo|hẹn|xin|mời|gõ|đúng|phải)|(?=\s*(?:[?.,!…”\"]|$))))"
)
_FOREIGN_GLOSS_RE = re.compile(r"\([^()\n]*[fjwzFJWZ][^()\n]*\)")

_DASH_RE = re.compile(r"[–—]|(?<=\S) - (?=\S)")
_DAY_PARTS = frozenset({"sáng", "trưa", "chiều", "tối", "đêm"})


def _find_exaggeration(_nfc: str, _rule: Rule, slices: list[_PartSlice], _all: list[_PartSlice], _terms: StoryTerms) -> list[Span]:
    """Vế "đến…" chỉ hậu quả; trừ "nhắc đến mức lương", "không đến nỗi", "đến phát thuốc"."""
    return [
        (sl.start + m.start(), sl.start + m.end())
        for sl in slices
        for m in _EXAGGERATION_RE.finditer(sl.masked)
        if not _EXAGGERATION_BEFORE_RE.search(sl.masked[max(0, m.start() - 40) : m.start()])
        and not _EXAGGERATION_AFTER_RE.match(sl.masked, m.end())
        and not _EXAGGERATION_SKIP_RE.match(sl.masked, m.start())
    ]


def _find_dashes(_nfc: str, _rule: Rule, slices: list[_PartSlice], _all: list[_PartSlice], _terms: StoryTerms) -> list[Span]:
    """Gạch ngang giữa câu; trừ gạch đầu dòng, khoảng số, "sáng - chiều" và tên ghép."""
    spans: list[Span] = []
    for sl in slices:
        for m in _DASH_RE.finditer(sl.masked):
            line_start = sl.masked.rfind("\n", 0, m.start()) + 1
            if not sl.masked[line_start : m.start()].strip():
                continue
            left = re.findall(r"\w+", sl.masked[line_start : m.start()])[-1:]
            right = re.findall(r"\w+", sl.masked[m.end() : m.end() + 20])[:1]
            if left and right:
                lw, rw = left[0], right[0]
                if lw.isdigit() and rw.isdigit():
                    continue
                if lw.lower() in _DAY_PARTS and rw.lower() in _DAY_PARTS:
                    continue
                if lw[0].isupper() and rw[0].isupper():
                    continue
            spans.append((sl.start + m.start(), sl.start + m.end()))
    return spans


# ------------------------------------------------------------------ Thoại và giọng nói

_SPEECH_COMMENT = _compile_pattern_spec(
    "{mấy | những | từng | mỗi | } "
    "{câu nói | câu hỏi | câu trả lời | câu đáp | lời nói | lời đề nghị | lời} <0..6> "
    "{như | giống như | giống hệt | tựa | khiến | làm}"
)
_SPEECH_COMMENT_SKIP = frozenset({("lời", "ru"), ("lời", "hứa"), ("lời", "ca"), ("lời", "văn")})
_VOICE_SKIP_RE = re.compile(
    r"(?:.*\s)?(?:hơi thở của (?:gió|đất|biển)|giọng (?:huế|bắc|nam|quảng|nghệ))"
)
_LONG_TURN_SYLLABLES = 60


def _find_speech_comments(_nfc: str, _rule: Rule, slices: list[_PartSlice], _all: list[_PartSlice], _terms: StoryTerms) -> list[Span]:
    """Câu kể mở đầu bằng "câu nói ấy như…", "lời của anh khiến…"."""
    spans: list[Span] = []
    for sl in slices:
        for sent in sl.sentences:
            if tuple(t.norm for t in sent.tokens[:2]) in _SPEECH_COMMENT_SKIP:
                continue
            end = _match_pattern_at(_SPEECH_COMMENT, 0, sent.tokens, 0)
            if end:
                spans.append((sent.tokens[0].start, sent.tokens[end - 1].end))
    return spans


def _find_voice_descriptions(nfc: str, rule: Rule, slices: list[_PartSlice], all_slices: list[_PartSlice], _terms: StoryTerms) -> list[Span]:
    """Giọng, hơi thở đứng gần chữ tả nó, và lời dẫn thoại kèm "bằng giọng…" sát lời thoại."""
    spans = [(s, e) for s, e, _, _ in _find_cooccur_matches_in_slices(nfc, rule, slices)]

    dialogue_paragraphs = {sl.paragraph_index for sl in all_slices if sl.text_part == "dialogue"}
    allowed = {id(sl) for sl in slices}
    for idx, sl in enumerate(all_slices):
        if id(sl) not in allowed:
            continue
        next_to_dialogue = sl.paragraph_index in dialogue_paragraphs or (
            idx + 1 < len(all_slices) and all_slices[idx + 1].text_part == "dialogue"
        )
        if not next_to_dialogue:
            continue
        for sent in sl.sentences:
            for seq in rule._compiled_patterns:
                spans.extend(
                    (s, e) for _, _, s, e in _find_pattern_spans_in_sentence(seq, sent.tokens)
                )
    return _merge([(s, e) for s, e in spans if not _VOICE_SKIP_RE.match(nfc[s : e + 12].lower())])


def _find_long_turns(_nfc: str, _rule: Rule, slices: list[_PartSlice], _all: list[_PartSlice], _terms: StoryTerms) -> list[Span]:
    """Lượt thoại dài: gộp mọi lời thoại trong một đoạn văn."""
    by_paragraph: dict[int, list[_PartSlice]] = defaultdict(list)
    for sl in slices:
        by_paragraph[sl.paragraph_index].append(sl)
    return [
        (parts[0].start, parts[-1].end)
        for parts in by_paragraph.values()
        if sum(len(sent.tokens) for sl in parts for sent in sl.sentences) > _LONG_TURN_SYLLABLES
    ]


# ------------------------------------------------------------------ Lặp và kết chương

_NUMBER_WORDS = frozenset(
    "một hai ba bốn năm sáu bảy tám chín mười mươi mốt lăm trăm nghìn ngàn vạn triệu".split()
)
_CLOSING_RE = _words(
    "ngày mai|bình yên|yên bình|khởi đầu|chờ đón|đón chờ|hồi sinh|nảy mầm|khép lại|bến đỗ|hóa ra"
)


def _find_repeated_names(_nfc: str, _rule: Rule, slices: list[_PartSlice], _all: list[_PartSlice], story_terms: StoryTerms) -> list[Span]:
    """Cụm năm âm tiết xuất hiện từ ba lần; trừ tên riêng, số đếm và tên gọi có trong sổ truyện."""
    from app.repetition_check.checker import find_story_term_match

    proper_nouns = _collect_proper_noun_tokens(slices)
    places: dict[tuple[str, ...], list[Span]] = defaultdict(list)
    for sl in slices:
        for sent in sl.sentences:
            for i in range(len(sent.tokens) - 4):
                window = sent.tokens[i : i + 5]
                norms = tuple(t.norm for t in window)
                if any(n in proper_nouns or n.isdigit() for n in norms):
                    continue
                if sum(n in _NUMBER_WORDS for n in norms) >= 2:
                    continue
                if re.search(r"[,;:()—–]", sl.masked[window[0].start - sl.start : window[-1].end - sl.start]):
                    continue
                places[norms].append((window[0].start, window[-1].end))

    spans: list[Span] = []
    for norms, found in places.items():
        if len(_merge(found)) < 3:
            continue
        if story_terms and find_story_term_match(" ".join(norms), story_terms) is not None:
            continue
        spans.extend(found)
    return _merge(spans)


def _find_closing_words(_nfc: str, _rule: Rule, slices: list[_PartSlice], all_slices: list[_PartSlice], _terms: StoryTerms) -> list[Span]:
    """Chữ tổng kết hoặc hẹn trước ở đoạn cuối chương."""
    last = max(sl.paragraph_index for sl in all_slices)
    return _search([sl for sl in slices if sl.paragraph_index == last], _CLOSING_RE)


def _regex_check(pattern: re.Pattern[str], skip: re.Pattern[str] | None = None) -> Callable[..., list[Span]]:
    def _run(_nfc: str, _rule: Rule, slices: list[_PartSlice], _all: list[_PartSlice], _terms: StoryTerms) -> list[Span]:
        return _search(slices, pattern, skip)

    return _run


SPECIAL_CHECKS: dict[str, Callable[..., list[Span]]] = {
    "body_part_tail": _regex_check(_BODY_TAIL_RE, _BODY_TAIL_SKIP_RE),
    "closing_words": _find_closing_words,
    "exaggeration_clause": _find_exaggeration,
    "foreign_gloss": _regex_check(_FOREIGN_GLOSS_RE),
    "habit_words": _find_habit_words,
    "han_word": _find_han,
    "intensified_adjective": _regex_check(_INTENSIFIED_ADJECTIVE_RE),
    "long_dialogue_turn": _find_long_turns,
    "mid_sentence_dash": _find_dashes,
    "pause_beat": _regex_check(_PAUSE_RE),
    "repeated_full_name": _find_repeated_names,
    "speech_comment": _find_speech_comments,
    "top_degree_tail": _regex_check(_TOP_DEGREE_TAIL_RE),
    "voice_description": _find_voice_descriptions,
}


def run_special_rule(
    nfc: str,
    rule: Rule,
    effective_severity: str,
    matched_slices: list[_PartSlice],
    all_slices: list[_PartSlice],
    *,
    story_terms: StoryTerms = None,
) -> list[Finding]:
    """Chạy phép dò theo `check_type`; quá ngưỡng thì báo mọi chỗ."""
    spans = SPECIAL_CHECKS[rule.check_type](nfc, rule, matched_slices, all_slices, story_terms)
    amount: float = len(spans)
    if rule.threshold_unit == "per_1000_words":
        amount = len(spans) / max(1, _compute_region_words(nfc, matched_slices)) * 1000.0
    if not spans or amount <= float(rule.threshold or 0):
        return []
    return [_make_finding(nfc, rule, effective_severity, s, e) for s, e in spans]
