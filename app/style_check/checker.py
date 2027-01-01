"""Bộ máy kiểm tra văn phong tiếng Việt theo các tập luật TOML (GĐ5 5.1)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
import re
import sqlite3
import tomllib
from typing import Any
import unicodedata

from app.style_check.text_parts import (
    _find_bold_pairs,
    split_text_parts,
)

_WORD_RE = re.compile(r"\S*[^\W_]\S*")
_SYLLABLE_RE = re.compile(r"[^\W_]+", re.UNICODE)
_SENTENCE_SPLIT_RE = re.compile(r"(?:[!?]+|…+|\.{2,}|(?<!\d)\.(?!\d)|\r?\n)")
_DASH_PARAGRAPH_RE = re.compile(r"[^\S\n]*(?:[–—]|-\s)")
_VALID_TEXT_PARTS: frozenset[str] = frozenset(
    {
        "narration",
        "dialogue",
        "thought",
        "sound_effect",
        "written_text",
        "system_text",
        "outside_story",
    }
)

_VALID_RULE_KINDS: frozenset[str] = frozenset(
    {"phrase", "pattern", "cooccur", "density", "repeat", "position"}
)

_ALLOWED_RULE_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "title",
        "aliases",
        "error_code",
        "severity",
        "kind",
        "text_parts",
        "pattern",
        "phrases",
        "patterns",
        "anchors",
        "companions",
        "window",
        "check_type",
        "threshold",
        "threshold_unit",
        "count_scope",
        "sentence_start_only",
        "punctuation_mode",
        "applies_when",
        "downgrade_when",
        "world_mismatch",
        "exceptions",
        "advice",
        "fix_hint",
        "bad_example",
        "good_example",
        "positive_cases",
        "negative_cases",
    }
)

_REQUIRED_RULE_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "severity",
        "kind",
        "advice",
        "bad_example",
        "good_example",
    }
)

_ALLOWED_APPLIES_WHEN_KEYS: frozenset[str] = frozenset(
    {
        "cultural_sphere",
        "temporal_era",
        "world_rule_mode",
        "narrative_pov",
        "exclude_world_rule_mode",
        "exclude_story_elements",
    }
)

_ALLOWED_DOWNGRADE_WHEN_KEYS: frozenset[str] = frozenset({"world_rule_mode", "story_elements"})

_VI_NUMBER_WORDS: frozenset[str] = frozenset(
    {
        "không",
        "linh",
        "lẻ",
        "một",
        "mốt",
        "hai",
        "nhì",
        "ba",
        "bốn",
        "tư",
        "năm",
        "lăm",
        "sáu",
        "bảy",
        "bẩy",
        "tám",
        "chín",
        "mười",
        "mươi",
        "rưỡi",
        "chục",
        "trăm",
        "nghìn",
        "ngàn",
        "vạn",
        "triệu",
        "tỷ",
        "tỉ",
        "nửa",
    }
)

_BS11_PRONOUNS: frozenset[str] = frozenset(
    {
        "tôi",
        "ta",
        "mình",
        "tao",
        "tớ",
        "anh",
        "chị",
        "em",
        "nó",
        "hắn",
        "y",
        "nàng",
        "chàng",
        "gã",
        "cô",
        "cậu",
        "ông",
        "bà",
        "bác",
        "chú",
        "thím",
        "cô",
        "dì",
        "thầy",
        "con",
        "cháu",
        "họ",
        "chúng tôi",
        "chúng ta",
        "bọn họ",
        "người",
        "nàng ta",
        "hắn ta",
        "anh ta",
        "cô ta",
        "anh ấy",
        "cô ấy",
    }
)

_REPEAT_STOPWORDS: frozenset[str] = frozenset(
    {
        "và",
        "hay",
        "hoặc",
        "nhưng",
        "mà",
        "thì",
        "là",
        "của",
        "ở",
        "tại",
        "trong",
        "ngoài",
        "trên",
        "dưới",
        "trước",
        "sau",
        "giữa",
        "với",
        "cùng",
        "cho",
        "đến",
        "tới",
        "từ",
        "về",
        "qua",
        "sang",
        "ra",
        "vào",
        "lên",
        "xuống",
        "đi",
        "lại",
        "đã",
        "đang",
        "sẽ",
        "vừa",
        "mới",
        "từng",
        "vẫn",
        "còn",
        "cứ",
        "đều",
        "cũng",
        "chỉ",
        "rất",
        "quá",
        "lắm",
        "hơi",
        "thật",
        "không",
        "chẳng",
        "chả",
        "chưa",
        "đừng",
        "chớ",
        "có",
        "được",
        "bị",
        "phải",
        "nên",
        "cần",
        "muốn",
        "như",
        "bằng",
        "hơn",
        "nhất",
        "cái",
        "chiếc",
        "con",
        "người",
        "câu",
        "lời",
        "tiếng",
        "sự",
        "việc",
        "điều",
        "thứ",
        "nỗi",
        "niềm",
        "cơn",
        "một",
        "hai",
        "ba",
        "bốn",
        "năm",
        "sáu",
        "bảy",
        "tám",
        "chín",
        "mười",
        "vài",
        "mấy",
        "nhiều",
        "ít",
        "mọi",
        "mỗi",
        "các",
        "những",
        "tất",
        "cả",
        "này",
        "kia",
        "ấy",
        "đó",
        "nọ",
        "đây",
        "đấy",
        "đâu",
        "nào",
        "sao",
        "gì",
        "ai",
        "thế",
        "vậy",
        "rồi",
        "xong",
        "nữa",
        "thêm",
        "thôi",
        "nhé",
        "nhỉ",
        "ạ",
        "ơi",
        "ừ",
        "à",
        "ờ",
        "vâng",
        "dạ",
        "khi",
        "lúc",
        "nếu",
        "vì",
        "bởi",
        "tuy",
        "dù",
        "để",
        "rằng",
        "làm",
        "thấy",
        "nhìn",
        "nghe",
        "nói",
        "hỏi",
        "đáp",
        "bảo",
        "nghĩ",
        "biết",
        "tôi",
        "tao",
        "tớ",
        "mình",
        "ta",
        "mày",
        "mi",
        "ngươi",
        "hắn",
        "y",
        "gã",
        "anh",
        "chị",
        "em",
        "cô",
        "chú",
        "bác",
        "dì",
        "cậu",
        "mợ",
        "thím",
        "ông",
        "bà",
        "cụ",
        "bố",
        "mẹ",
        "má",
        "cháu",
        "thầy",
        "bạn",
        "nàng",
        "chàng",
        "họ",
        "chúng",
        "bọn",
        "nó",
        "lão",
        "nhau",
    }
)

# Bản đồ gộp hai kiểu đặt dấu thanh cho oa, oe, uy
_TONES_O = {
    "ò": ("o", 0),
    "ó": ("o", 1),
    "ỏ": ("o", 2),
    "õ": ("o", 3),
    "ọ": ("o", 4),
    "Ò": ("O", 0),
    "Ó": ("O", 1),
    "Ỏ": ("O", 2),
    "Õ": ("O", 3),
    "Ọ": ("O", 4),
}

_TONES_U = {
    "ù": ("u", 0),
    "ú": ("u", 1),
    "ủ": ("u", 2),
    "ũ": ("u", 3),
    "ụ": ("u", 4),
    "Ù": ("U", 0),
    "Ú": ("U", 1),
    "Ủ": ("U", 2),
    "Ũ": ("U", 3),
    "Ụ": ("U", 4),
}

_ACCENTED_SECOND = {
    "a": ("à", "á", "ả", "ã", "ạ"),
    "A": ("À", "Á", "Ả", "Ã", "Ạ"),
    "e": ("è", "é", "ẻ", "ẽ", "ẹ"),
    "E": ("È", "É", "Ẻ", "Ẽ", "Ẹ"),
    "y": ("ỳ", "ý", "ỷ", "ỹ", "ỵ"),
    "Y": ("Ỳ", "Ý", "Ỷ", "Ỹ", "Ỵ"),
}

_ACCENT_SHIFT_MAP: dict[str, str] = {}
for _c1, (_base1, _idx) in _TONES_O.items():
    for _c2 in ("a", "A", "e", "E"):
        _ACCENT_SHIFT_MAP[_c1 + _c2] = _base1 + _ACCENTED_SECOND[_c2][_idx]

for _c1, (_base1, _idx) in _TONES_U.items():
    for _c2 in ("y", "Y"):
        _ACCENT_SHIFT_MAP[_c1 + _c2] = _base1 + _ACCENTED_SECOND[_c2][_idx]

_ACCENT_SHIFT_RE = re.compile("|".join(re.escape(k) for k in _ACCENT_SHIFT_MAP.keys()))


def count_words(text: str) -> int:
    """Đếm số từ trong văn bản theo regex cụm chứa ít nhất một ký tự chữ hoặc số."""
    return len(_WORD_RE.findall(text))


def normalize_text(text: str) -> str:
    """Chuẩn hóa văn bản sang NFC và gộp hai kiểu đặt dấu thanh trong oa, oe, uy."""
    nfc = unicodedata.normalize("NFC", text)
    shifted = _ACCENT_SHIFT_RE.sub(lambda m: _ACCENT_SHIFT_MAP[m.group(0)], nfc)
    return unicodedata.normalize("NFC", shifted)


def _compile_phrase_pattern(phrase: str) -> re.Pattern:
    norm = normalize_text(phrase).strip()
    if not norm:
        from app.api import _tag_error

        raise _tag_error(ValueError("Cụm từ không được rỗng."), "er_app_file_broken")
    # Tách theo khoảng trắng, giữ các dấu nối như ki-lô-mét thành chuỗi âm tiết nối bởi -
    parts: list[str] = []
    for raw_word in norm.split():
        if "-" in raw_word and not raw_word.startswith("-") and not raw_word.endswith("-"):
            sub_parts = [re.escape(sp) for sp in raw_word.split("-") if sp]
            parts.append(r"-".join(sub_parts))
        else:
            parts.append(re.escape(raw_word))
    body = r"\s+".join(parts)
    wrapped = rf"(?<![^\W\d_])(?:{body})(?![^\W\d_])"
    return re.compile(wrapped, re.IGNORECASE | re.MULTILINE)


class RuleError(Exception):
    """Lỗi định dạng hoặc logic trong file luật TOML."""

    _error_code = "er_app_file_broken"


@dataclass(frozen=True)
class _Token:
    norm: str
    orig: str
    start: int
    end: int


@dataclass
class _Sentence:
    start: int
    end: int
    end_punct: str
    tokens: list[_Token]


@dataclass
class _PartSlice:
    text_part: str
    start: int
    end: int
    paragraph_index: int
    dialogue_index: int | None
    masked: str
    sentences: list[_Sentence]


@dataclass
class _LiteralElem:
    variants: tuple[tuple[str, ...], ...]


@dataclass
class _GapElem:
    min_n: int
    max_n: int


@dataclass
class _NumElem:
    allow_one: bool = True


@dataclass
class _SubjectElem:
    pass


_PatternSeq = list[_LiteralElem | _GapElem | _NumElem | _SubjectElem]


@dataclass
class Rule:
    """Đại diện cho một luật kiểm văn phong."""

    id: str
    severity: str
    kind: str
    advice: str
    bad_example: str
    good_example: str
    title: str = ""
    rule_group: str = ""
    error_code: str = "V0"
    aliases: list[str] = field(default_factory=list)
    text_parts: list[str] | None = None
    pattern: str = ""
    phrases: list[str] = field(default_factory=list)
    patterns: list[str] = field(default_factory=list)
    anchors: list[str] = field(default_factory=list)
    companions: list[str] = field(default_factory=list)
    window: int = 0
    check_type: str = ""
    threshold: int | float | None = None
    threshold_unit: str = ""
    count_scope: str = "group"
    sentence_start_only: bool = False
    punctuation_mode: bool = False
    applies_when: dict[str, list[str]] = field(default_factory=dict)
    downgrade_when: dict[str, list[str]] = field(default_factory=dict)
    world_mismatch: bool = False
    exceptions: list[str] = field(default_factory=list)
    fix_hint: str = ""
    positive_cases: list[str] = field(default_factory=list)
    negative_cases: list[str] = field(default_factory=list)
    _compiled_phrases: list[tuple[str, re.Pattern]] = field(default_factory=list, repr=False)
    _compiled_patterns: list[_PatternSeq] = field(default_factory=list, repr=False)
    _compiled_anchors: list[tuple[str, _PatternSeq]] = field(default_factory=list, repr=False)
    _compiled_companions: list[tuple[str, _PatternSeq]] = field(default_factory=list, repr=False)
    _compiled_exceptions: list[re.Pattern] = field(default_factory=list, repr=False)


@dataclass
class Finding:
    """Một phát hiện vi phạm luật trong văn bản."""

    rule_id: str
    severity: str
    source: str
    start_offset: int | None
    end_offset: int | None
    line: int
    excerpt: str
    advice: str
    error_code: str | None = None
    fix_hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "error_code": self.error_code,
            "severity": self.severity,
            "source": self.source,
            "start_offset": self.start_offset,
            "end_offset": self.end_offset,
            "line": self.line,
            "excerpt": self.excerpt,
            "advice": self.advice,
            "fix_hint": self.fix_hint if self.fix_hint else self.advice,
        }


@dataclass
class StyleReport:
    """Báo cáo tổng hợp kết quả kiểm văn."""

    words: int
    block_per_1000: float
    observe_per_1000: float
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "words": self.words,
            "block_per_1000": self.block_per_1000,
            "observe_per_1000": self.observe_per_1000,
            "findings": [f.to_dict() for f in self.findings],
        }


def compute_finding_rates(
    findings: list[Finding] | list[dict[str, Any]],
    words: int,
) -> tuple[float, float]:
    """Tính số phát hiện block và observe trên 1.000 chữ."""
    if words <= 0:
        return (0.0, 0.0)
    block_count = 0
    observe_count = 0
    for f in findings:
        sev = f["severity"] if isinstance(f, dict) else f.severity
        if sev == "block":
            block_count += 1
        elif sev == "observe":
            observe_count += 1
    return (
        round(block_count / words * 1000.0, 2),
        round(observe_count / words * 1000.0, 2),
    )


def _split_pattern_tokens(expr: str) -> list[str]:
    """Tách biểu thức khuôn theo khoảng trắng nhưng giữ nguyên khối {...} và <...>."""
    tokens: list[str] = []
    buf: list[str] = []
    brace_depth = 0
    angle_depth = 0
    for ch in expr.strip():
        if ch == "{":
            brace_depth += 1
            buf.append(ch)
        elif ch == "}":
            brace_depth = max(0, brace_depth - 1)
            buf.append(ch)
        elif ch in ("<", "⟨"):
            angle_depth += 1
            buf.append(ch)
        elif ch in (">", "⟩"):
            angle_depth = max(0, angle_depth - 1)
            buf.append(ch)
        elif ch.isspace() and brace_depth == 0 and angle_depth == 0:
            if buf:
                tokens.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
    if buf:
        tokens.append("".join(buf))
    return tokens


def _compile_pattern_spec(spec: str) -> _PatternSeq:
    """Biên dịch một khuôn âm tiết dạng '{a | b} <1..4> từ' thành danh sách phần tử."""
    norm_spec = normalize_text(spec).strip()
    if not norm_spec:
        raise ValueError("Khuôn mẫu không được rỗng.")
    raw_tokens = _split_pattern_tokens(norm_spec)
    seq: _PatternSeq = []
    for raw in raw_tokens:
        if raw.startswith("{") and raw.endswith("}"):
            inner = raw[1:-1]
            sep = "|" if "|" in inner else ","
            raw_opts = [opt.strip() for opt in inner.split(sep)]
            variants: list[tuple[str, ...]] = []
            for opt in raw_opts:
                words = tuple(m.group(0).lower() for m in _SYLLABLE_RE.finditer(opt))
                if words or opt == "":
                    variants.append(words)
            if not variants:
                raise ValueError(f"Khối lựa chọn rỗng: {raw}")
            variants.sort(key=lambda v: -len(v))
            seq.append(_LiteralElem(tuple(variants)))
        elif (raw.startswith("<") and raw.endswith(">")) or (
            raw.startswith("⟨") and raw.endswith("⟩")
        ):
            inner = raw[1:-1].strip().lower()
            if inner in ("num", "số"):
                seq.append(_NumElem(allow_one=True))
            elif inner == "num_no_one":
                seq.append(_NumElem(allow_one=False))
            elif inner in ("subject", "chủ_ngữ"):
                seq.append(_SubjectElem())
            else:
                m_gap = re.fullmatch(r"(\d+)\s*(?:\.\.|-|–)\s*(\d+)", inner)
                if not m_gap:
                    raise ValueError(f"Khoảng trống khuôn không hợp lệ: {raw}")
                min_n = int(m_gap.group(1))
                max_n = int(m_gap.group(2))
                if max_n < min_n:
                    raise ValueError(f"Khoảng trống max < min: {raw}")
                seq.append(_GapElem(min_n, max_n))
        else:
            words = tuple(m.group(0).lower() for m in _SYLLABLE_RE.finditer(raw))
            if not words:
                raise ValueError(f"Thành phần khuôn không hợp lệ: {raw}")
            for w in words:
                seq.append(_LiteralElem(((w,),)))
    return seq


def _validate_str_list(
    value: Any,
    file_name: str,
    rule_id: str,
    field_name: str,
) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise RuleError(
            f"File '{file_name}', luật '{rule_id}': '{field_name}' phải là danh sách chuỗi."
        )
    return list(value)


def _validate_profile_condition(
    item: dict[str, Any],
    field_name: str,
    allowed_keys: frozenset[str],
    file_name: str,
    rule_id: str,
) -> dict[str, list[str]]:
    condition = item.get(field_name, {})
    if not isinstance(condition, dict):
        raise RuleError(
            f"File '{file_name}', luật '{rule_id}': {field_name} phải là bảng từ điển."
        )
    for key, values in condition.items():
        if key not in allowed_keys:
            raise RuleError(
                f"File '{file_name}', luật '{rule_id}': {field_name} chứa khóa không hợp lệ '{key}'."
            )
        if not isinstance(values, list) or not all(isinstance(x, str) for x in values):
            raise RuleError(
                f"File '{file_name}', luật '{rule_id}': giá trị của '{key}' trong {field_name} phải là danh sách chuỗi."
            )
    return condition


def load_rules(rules_dir: Path | str | None = None) -> list[Rule]:
    """Đọc mọi file luật TOML trong thư mục và trả về danh sách Rule."""
    if rules_dir is None:
        rules_path = Path(__file__).resolve().parent / "rules"
    else:
        rules_path = Path(rules_dir)

    toml_files = sorted(rules_path.glob("*.toml"), key=lambda p: p.name)
    rules: list[Rule] = []
    seen_ids: set[str] = set()

    for file_path in toml_files:
        file_name = file_path.name
        try:
            content = file_path.read_text(encoding="utf-8")
            data = tomllib.loads(content)
        except Exception as exc:
            raise RuleError(f"File '{file_name}': lỗi đọc file TOML: {exc}") from exc

        rule_list = data.get("rule", [])
        for item in rule_list:
            rule_id = item.get("id", "<chưa có id>")

            missing = _REQUIRED_RULE_KEYS - item.keys()
            if missing:
                raise RuleError(
                    f"File '{file_name}', luật '{rule_id}': thiếu trường bắt buộc {sorted(missing)}."
                )

            unknown = set(item.keys()) - _ALLOWED_RULE_KEYS
            if unknown:
                raise RuleError(
                    f"File '{file_name}', luật '{rule_id}': có khóa lạ {sorted(unknown)}."
                )

            if not isinstance(rule_id, str) or not rule_id.strip():
                raise RuleError(f"File '{file_name}': id luật không hợp lệ.")
            if rule_id in seen_ids:
                raise RuleError(
                    f"File '{file_name}', luật '{rule_id}': mã luật bị trùng lặp."
                )
            seen_ids.add(rule_id)

            severity = item["severity"]
            if severity not in ("block", "observe"):
                raise RuleError(
                    f"File '{file_name}', luật '{rule_id}': severity không hợp lệ '{severity}'."
                )

            kind = item["kind"]
            if kind not in _VALID_RULE_KINDS:
                raise RuleError(
                    f"File '{file_name}', luật '{rule_id}': kind không hợp lệ '{kind}'."
                )

            error_code = item.get("error_code", "V0")
            if not isinstance(error_code, str) or not error_code.strip():
                raise RuleError(
                    f"File '{file_name}', luật '{rule_id}': error_code phải là chuỗi khác rỗng."
                )

            title = item.get("title", "")
            if not isinstance(title, str):
                raise RuleError(f"File '{file_name}', luật '{rule_id}': title phải là chuỗi.")

            aliases = _validate_str_list(item.get("aliases", []), file_name, rule_id, "aliases")

            raw_text_parts = item.get("text_parts")
            text_parts: list[str] | None = None
            if raw_text_parts is not None:
                text_parts = _validate_str_list(raw_text_parts, file_name, rule_id, "text_parts")
                for tp in text_parts:
                    if tp not in _VALID_TEXT_PARTS:
                        raise RuleError(
                            f"File '{file_name}', luật '{rule_id}': text_part không hợp lệ '{tp}'."
                        )

            applies_when = _validate_profile_condition(
                item, "applies_when", _ALLOWED_APPLIES_WHEN_KEYS, file_name, rule_id
            )
            downgrade_when = _validate_profile_condition(
                item, "downgrade_when", _ALLOWED_DOWNGRADE_WHEN_KEYS, file_name, rule_id
            )

            exceptions = _validate_str_list(
                item.get("exceptions", []), file_name, rule_id, "exceptions"
            )
            positive_cases = _validate_str_list(
                item.get("positive_cases", []), file_name, rule_id, "positive_cases"
            )
            negative_cases = _validate_str_list(
                item.get("negative_cases", []), file_name, rule_id, "negative_cases"
            )

            pattern = item.get("pattern", "")
            if not isinstance(pattern, str):
                raise RuleError(f"File '{file_name}', luật '{rule_id}': pattern phải là chuỗi.")

            phrases = _validate_str_list(item.get("phrases", []), file_name, rule_id, "phrases")
            if not phrases and kind in ("phrase", "density", "position") and pattern.strip():
                phrases = [pattern]

            patterns = _validate_str_list(item.get("patterns", []), file_name, rule_id, "patterns")
            if not patterns and kind == "pattern" and pattern.strip():
                patterns = [pattern]

            anchors = _validate_str_list(item.get("anchors", []), file_name, rule_id, "anchors")
            companions = _validate_str_list(
                item.get("companions", []), file_name, rule_id, "companions"
            )

            window = item.get("window", 0)
            if isinstance(window, bool) or not isinstance(window, int) or window < 0:
                raise RuleError(
                    f"File '{file_name}', luật '{rule_id}': window phải là số nguyên không âm."
                )

            check_type = item.get("check_type", "")
            if not isinstance(check_type, str):
                raise RuleError(
                    f"File '{file_name}', luật '{rule_id}': check_type phải là chuỗi."
                )

            threshold = item.get("threshold")
            if threshold is not None:
                if (
                    isinstance(threshold, bool)
                    or not isinstance(threshold, (int, float))
                    or threshold < 0
                ):
                    raise RuleError(
                        f"File '{file_name}', luật '{rule_id}': threshold không hợp lệ."
                    )

            threshold_unit = item.get("threshold_unit", "")
            if not threshold_unit:
                threshold_unit = "per_1000_words" if kind == "density" else "per_chapter"
            if threshold_unit not in ("per_chapter", "per_1000_words"):
                raise RuleError(
                    f"File '{file_name}', luật '{rule_id}': threshold_unit không hợp lệ '{threshold_unit}'."
                )

            count_scope = item.get("count_scope", "group")
            if count_scope not in ("group", "per_phrase"):
                raise RuleError(
                    f"File '{file_name}', luật '{rule_id}': count_scope không hợp lệ '{count_scope}'."
                )

            sentence_start_only = bool(item.get("sentence_start_only", False))
            punctuation_mode = bool(item.get("punctuation_mode", False))
            world_mismatch = bool(item.get("world_mismatch", False))
            fix_hint = item.get("fix_hint", "")
            if not isinstance(fix_hint, str):
                raise RuleError(f"File '{file_name}', luật '{rule_id}': fix_hint phải là chuỗi.")

            if kind == "density" and threshold is None:
                raise RuleError(
                    f"File '{file_name}', luật '{rule_id}': luật density thiếu threshold."
                )

            compiled_phrases: list[tuple[str, re.Pattern]] = []
            compiled_patterns: list[_PatternSeq] = []
            compiled_anchors: list[tuple[str, _PatternSeq]] = []
            compiled_companions: list[tuple[str, _PatternSeq]] = []
            compiled_exceptions: list[re.Pattern] = []

            if phrases and not punctuation_mode:
                # Sắp cụm dài trước để khử chồng lấp sạch sẽ
                sorted_phrases = sorted(
                    phrases,
                    key=lambda s: (-len(normalize_text(s).split()), -len(s)),
                )
                for ph in sorted_phrases:
                    try:
                        compiled_phrases.append((normalize_text(ph).strip().lower(), _compile_phrase_pattern(ph)))
                    except Exception as exc:
                        raise RuleError(
                            f"File '{file_name}', luật '{rule_id}': cụm '{ph}' không hợp lệ: {exc}"
                        ) from exc

            if patterns:
                for pat in patterns:
                    try:
                        compiled_patterns.append(_compile_pattern_spec(pat))
                    except Exception as exc:
                        raise RuleError(
                            f"File '{file_name}', luật '{rule_id}': khuôn '{pat}' không hợp lệ: {exc}"
                        ) from exc

            if kind == "cooccur":
                if not anchors or not companions or window <= 0:
                    raise RuleError(
                        f"File '{file_name}', luật '{rule_id}': luật cooccur cần anchors, companions và window > 0."
                    )
                for anc in anchors:
                    try:
                        compiled_anchors.append((normalize_text(anc).strip().lower(), _compile_pattern_spec(anc)))
                    except Exception as exc:
                        raise RuleError(
                            f"File '{file_name}', luật '{rule_id}': anchor '{anc}' không hợp lệ: {exc}"
                        ) from exc
                for comp in companions:
                    try:
                        compiled_companions.append((normalize_text(comp).strip().lower(), _compile_pattern_spec(comp)))
                    except Exception as exc:
                        raise RuleError(
                            f"File '{file_name}', luật '{rule_id}': companion '{comp}' không hợp lệ: {exc}"
                        ) from exc

            for exc_str in exceptions:
                try:
                    compiled_exceptions.append(_compile_phrase_pattern(exc_str))
                except Exception as exc:
                    raise RuleError(
                        f"File '{file_name}', luật '{rule_id}': ngoại lệ '{exc_str}' không hợp lệ: {exc}"
                    ) from exc

            rules.append(
                Rule(
                    id=rule_id,
                    severity=severity,
                    kind=kind,
                    advice=item["advice"],
                    bad_example=item["bad_example"],
                    good_example=item["good_example"],
                    title=title.strip(),
                    rule_group=file_path.stem,
                    error_code=error_code.strip(),
                    aliases=aliases,
                    text_parts=text_parts,
                    pattern=pattern,
                    phrases=phrases,
                    patterns=patterns,
                    anchors=anchors,
                    companions=companions,
                    window=window,
                    check_type=check_type,
                    threshold=threshold,
                    threshold_unit=threshold_unit,
                    count_scope=count_scope,
                    sentence_start_only=sentence_start_only,
                    punctuation_mode=punctuation_mode,
                    applies_when=applies_when,
                    downgrade_when=downgrade_when,
                    world_mismatch=world_mismatch,
                    exceptions=exceptions,
                    fix_hint=fix_hint,
                    positive_cases=positive_cases,
                    negative_cases=negative_cases,
                    _compiled_phrases=compiled_phrases,
                    _compiled_patterns=compiled_patterns,
                    _compiled_anchors=compiled_anchors,
                    _compiled_companions=compiled_companions,
                    _compiled_exceptions=compiled_exceptions,
                )
            )

    return rules


_DEFAULT_RULES: list[Rule] | None = None


def _get_default_rules() -> list[Rule]:
    global _DEFAULT_RULES
    if _DEFAULT_RULES is None:
        _DEFAULT_RULES = load_rules()
    return _DEFAULT_RULES


def resolve_rule(rule_id: str, rules: list[Rule] | None = None) -> Rule | None:
    """Tra luật theo id chính hoặc bí danh v0 (aliases)."""
    active_rules = rules if rules is not None else _get_default_rules()
    for rule in active_rules:
        if rule.id == rule_id:
            return rule
    for rule in active_rules:
        if rule_id in rule.aliases:
            return rule
    return None


def _find_sentence_span_for_offset(
    nfc: str,
    slices: list[_PartSlice],
    start_offset: int,
    end_offset: int | None,
) -> tuple[int, int] | None:
    if not nfc:
        return None
    s_off = max(0, min(len(nfc), int(start_offset)))
    e_off = max(s_off, min(len(nfc), int(end_offset) if end_offset is not None else s_off))

    for sl in slices:
        for sent in sl.sentences:
            if sent.start <= s_off < sent.end or (s_off <= sent.start < e_off):
                raw_sent = nfc[sent.start : sent.end]
                if raw_sent.strip():
                    left_trim = len(raw_sent) - len(raw_sent.lstrip())
                    right_trim = len(raw_sent) - len(raw_sent.rstrip())
                    return sent.start + left_trim, sent.end - right_trim

    for sl in slices:
        if sl.start <= s_off < sl.end and sl.sentences:
            best = min(
                sl.sentences,
                key=lambda sent: 0
                if sent.start <= s_off <= sent.end
                else min(abs(s_off - sent.start), abs(s_off - sent.end)),
            )
            raw_sent = nfc[best.start : best.end]
            if raw_sent.strip():
                left_trim = len(raw_sent) - len(raw_sent.lstrip())
                right_trim = len(raw_sent) - len(raw_sent.rstrip())
                return best.start + left_trim, best.end - right_trim

    line_start = nfc.rfind("\n", 0, s_off)
    line_start = 0 if line_start == -1 else line_start + 1
    line_end = nfc.find("\n", e_off)
    line_end = len(nfc) if line_end == -1 else line_end
    raw_line = nfc[line_start:line_end]
    if raw_line.strip():
        left_trim = len(raw_line) - len(raw_line.lstrip())
        right_trim = len(raw_line) - len(raw_line.rstrip())
        return line_start + left_trim, line_end - right_trim
    return None


def extract_sentence_for_offset(
    text: str,
    start_offset: int | None,
    end_offset: int | None = None,
    *,
    slices: list[_PartSlice] | None = None,
    fallback_excerpt: str = "",
) -> str:
    """Trích trọn câu (đã chuẩn hóa NFC) chứa khoảng [start_offset, end_offset]."""
    nfc = unicodedata.normalize("NFC", text or "")
    if start_offset is None:
        return unicodedata.normalize("NFC", fallback_excerpt or "").strip()

    use_slices = slices
    if use_slices is None:
        use_slices = _build_part_slices(nfc, normalize_text(nfc))

    span = _find_sentence_span_for_offset(nfc, use_slices, start_offset, end_offset)
    if span is not None:
        return unicodedata.normalize("NFC", nfc[span[0] : span[1]])

    s_off = max(0, min(len(nfc), int(start_offset)))
    e_off = max(s_off, min(len(nfc), int(end_offset) if end_offset is not None else s_off))
    return unicodedata.normalize("NFC", fallback_excerpt or "").strip() or nfc[s_off:e_off].strip()


def _extract_excerpt(nfc: str, start_offset: int, end_offset: int) -> str:
    line_start = nfc.rfind("\n", 0, start_offset)
    line_start = 0 if line_start == -1 else line_start + 1

    line_end = nfc.find("\n", end_offset)
    line_end = len(nfc) if line_end == -1 else line_end

    trimmed_line_end = line_end
    if trimmed_line_end > line_start and nfc[trimmed_line_end - 1] == "\r":
        trimmed_line_end -= 1

    left_bound = max(line_start, start_offset - 30)
    right_bound = min(trimmed_line_end, end_offset + 30)

    prefix = "…" if left_bound > line_start else ""
    suffix = "…" if right_bound < trimmed_line_end else ""

    return prefix + nfc[left_bound:right_bound] + suffix


def _mask_bold_in_chars(chars: list[str], raw_seg: str, offset: int) -> None:
    for o_start, o_end, c_start, c_end in _find_bold_pairs(raw_seg):
        for idx in range(offset + o_start, offset + o_end):
            if 0 <= idx < len(chars):
                chars[idx] = " "
        for idx in range(offset + c_start, offset + c_end):
            if 0 <= idx < len(chars):
                chars[idx] = " "


def _tokenize_sentences(masked: str, part_start: int) -> list[_Sentence]:
    """Tách lát cắt phần văn bản thành các câu kèm danh sách token âm tiết và offset tuyệt đối."""
    sentences: list[_Sentence] = []
    n = len(masked)
    cursor = 0

    def _emit(seg_start: int, seg_end: int, punct: str) -> None:
        seg = masked[seg_start:seg_end]
        tokens = [
            _Token(
                norm=m.group(0).lower(),
                orig=m.group(0),
                start=part_start + seg_start + m.start(),
                end=part_start + seg_start + m.end(),
            )
            for m in _SYLLABLE_RE.finditer(seg)
        ]
        if tokens:
            first_char_rel = tokens[0].start - part_start
            sentences.append(
                _Sentence(
                    start=part_start + first_char_rel,
                    end=part_start + seg_end,
                    end_punct=punct,
                    tokens=tokens,
                )
            )

    for m in _SENTENCE_SPLIT_RE.finditer(masked):
        punct = m.group(0)
        end_pos = m.end()
        if punct == "\n" or punct == "\r\n":
            _emit(cursor, m.start(), "\n")
            cursor = end_pos
        else:
            # Nuốt dấu đóng ngoặc ngay sau dấu kết câu
            while end_pos < n and masked[end_pos] in ('"', "”", "’", "'", ")", "»"):
                end_pos += 1
            _emit(cursor, end_pos, punct)
            cursor = end_pos
    if cursor < n:
        _emit(cursor, n, "")
    return sentences


def _build_part_slices(nfc: str, match_copy: str) -> list[_PartSlice]:
    """Dựng các lát cắt phần văn bản từ split_text_parts nhưng giữ nguyên vị trí ký tự trong nfc."""
    raw_parts = split_text_parts(nfc)
    slices: list[_PartSlice] = []
    for p in raw_parts:
        s = int(p["start_offset"])
        e = int(p["end_offset"])
        tp = str(p["text_part"])
        raw_slice = match_copy[s:e]
        chars = list(raw_slice)
        n = len(chars)

        if tp == "thought":
            if n >= 2 and chars[0] == "*" and chars[-1] == "*":
                chars[0] = " "
                chars[-1] = " "
                _mask_bold_in_chars(chars, raw_slice[1:-1], 1)
        elif tp == "dialogue":
            if n >= 1 and chars[0] in ("“", '"'):
                chars[0] = " "
            if n >= 2 and chars[-1] in ("”", '"'):
                chars[-1] = " "
            _mask_bold_in_chars(chars, raw_slice, 0)
        elif tp == "narration":
            _mask_bold_in_chars(chars, raw_slice, 0)
        elif tp == "written_text":
            pos = 0
            for line in raw_slice.split("\n"):
                stripped_left = len(line) - len(line.lstrip())
                if pos + stripped_left < n and chars[pos + stripped_left] == ">":
                    chars[pos + stripped_left] = " "
                pos += len(line) + 1
        elif tp == "system_text":
            if n >= 2 and chars[0] == "[" and chars[-1] == "]":
                chars[0] = " "
                chars[-1] = " "

        masked = "".join(chars)
        sentences = _tokenize_sentences(masked, s)
        slices.append(
            _PartSlice(
                text_part=tp,
                start=s,
                end=e,
                paragraph_index=int(p["paragraph_index"]),
                dialogue_index=p["dialogue_index"],
                masked=masked,
                sentences=sentences,
            )
        )
    return slices


def _exception_spans_for_slice(
    masked: str,
    part_start: int,
    compiled_exceptions: list[re.Pattern],
) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for exc_re in compiled_exceptions:
        for em in exc_re.finditer(masked):
            spans.append((part_start + em.start(), part_start + em.end()))
    return spans


def _is_in_exceptions(
    start_offset: int,
    end_offset: int,
    exc_spans: list[tuple[int, int]],
) -> bool:
    for e_start, e_end in exc_spans:
        if start_offset < e_end and end_offset > e_start:
            return True
    return False


def _match_number_span(
    tokens: list[_Token],
    idx: int,
    *,
    allow_one: bool = True,
) -> list[int]:
    """Trả các chỉ số kết thúc (exclusive) khớp con số bắt đầu tại idx."""
    n = len(tokens)
    if idx >= n:
        return []
    first = tokens[idx].norm
    if re.fullmatch(r"\d+(?:[.,/]\d+)*", first):
        return [idx + 1]
    if first not in _VI_NUMBER_WORDS:
        return []
    if not allow_one and first in ("một", "không", "linh", "lẻ"):
        return []
    # Chuỗi số từ tiếng Việt liên tiếp (tối đa 5 âm tiết), không lấy đuôi "một/nửa" rời sau nếu vô nghĩa
    ends: list[int] = [idx + 1]
    j = idx + 1
    while j < n and j - idx < 5 and tokens[j].norm in _VI_NUMBER_WORDS:
        j += 1
        ends.append(j)
    # Ưu tiên chuỗi dài hơn trước
    ends.reverse()
    return ends


def _match_subject_span(tokens: list[_Token], idx: int) -> list[int]:
    """Khớp tên riêng viết hoa hoặc đại từ ở vị trí mở đầu BS-11."""
    n = len(tokens)
    if idx >= n:
        return []
    results: list[int] = []
    # Đại từ 2 âm tiết trước
    if idx + 1 < n and f"{tokens[idx].norm} {tokens[idx + 1].norm}" in _BS11_PRONOUNS:
        results.append(idx + 2)
    if tokens[idx].norm in _BS11_PRONOUNS:
        results.append(idx + 1)
    # Tên riêng viết hoa (1 đến 3 âm tiết liên tiếp viết hoa chữ cái đầu)
    if tokens[idx].orig and tokens[idx].orig[0].isupper():
        j = idx + 1
        while j < n and j - idx < 3 and tokens[j].orig and tokens[j].orig[0].isupper():
            j += 1
        for end_i in range(j, idx, -1):
            if end_i not in results:
                results.append(end_i)
    return results


def _match_pattern_at(
    seq: _PatternSeq,
    seq_idx: int,
    tokens: list[_Token],
    tok_idx: int,
) -> int | None:
    """Khớp đệ quy AST khuôn trên danh sách token của một câu, trả về end_tok_idx hoặc None."""
    if seq_idx == len(seq):
        return tok_idx
    elem = seq[seq_idx]
    n_tok = len(tokens)

    if isinstance(elem, _LiteralElem):
        for words in elem.variants:
            w_len = len(words)
            if tok_idx + w_len <= n_tok:
                if all(tokens[tok_idx + k].norm == words[k] for k in range(w_len)):
                    res = _match_pattern_at(seq, seq_idx + 1, tokens, tok_idx + w_len)
                    if res is not None:
                        return res
        return None

    if isinstance(elem, _GapElem):
        max_end = min(n_tok, tok_idx + elem.max_n)
        for k in range(elem.min_n, elem.max_n + 1):
            next_idx = tok_idx + k
            if next_idx > max_end:
                break
            res = _match_pattern_at(seq, seq_idx + 1, tokens, next_idx)
            if res is not None:
                return res
        return None

    if isinstance(elem, _NumElem):
        for next_idx in _match_number_span(tokens, tok_idx, allow_one=elem.allow_one):
            res = _match_pattern_at(seq, seq_idx + 1, tokens, next_idx)
            if res is not None:
                return res
        return None

    if isinstance(elem, _SubjectElem):
        for next_idx in _match_subject_span(tokens, tok_idx):
            res = _match_pattern_at(seq, seq_idx + 1, tokens, next_idx)
            if res is not None:
                return res
        return None

    return None


def _find_pattern_spans_in_sentence(
    seq: _PatternSeq,
    tokens: list[_Token],
) -> list[tuple[int, int, int, int]]:
    """Tìm mọi lần khớp không chồng lấp của khuôn trong một câu.
    Trả list (tok_start_idx, tok_end_idx, abs_char_start, abs_char_end).
    """
    hits: list[tuple[int, int, int, int]] = []
    i = 0
    n = len(tokens)
    while i < n:
        end_idx = _match_pattern_at(seq, 0, tokens, i)
        if end_idx is not None and end_idx > i:
            hits.append((i, end_idx, tokens[i].start, tokens[end_idx - 1].end))
            i = end_idx
        else:
            i += 1
    return hits


def _make_finding(
    nfc: str,
    rule: Rule,
    severity: str,
    start_offset: int,
    end_offset: int,
    *,
    excerpt: str | None = None,
    advice: str | None = None,
) -> Finding:
    line = nfc.count("\n", 0, start_offset) + 1
    return Finding(
        rule_id=rule.id,
        error_code=rule.error_code,
        severity=severity,
        source="rule",
        start_offset=start_offset,
        end_offset=end_offset,
        line=line,
        excerpt=excerpt if excerpt is not None else _extract_excerpt(nfc, start_offset, end_offset),
        advice=advice if advice is not None else rule.advice,
        fix_hint=rule.fix_hint or rule.advice,
    )


def _rule_applies_to_profile(
    rule: Rule,
    setting_profile: dict[str, Any] | None,
    story_layer: str,
) -> tuple[bool, str]:
    """Kiểm luật có áp dụng cho bối cảnh hiện tại không và trả về severity hiệu lực."""
    if rule.world_mismatch and story_layer != "main":
        return (False, rule.severity)

    if rule.applies_when:
        if setting_profile is None:
            return (False, rule.severity)
        for aw_key, aw_vals in rule.applies_when.items():
            if aw_key == "exclude_world_rule_mode":
                cur_val = setting_profile.get("world_rule_mode")
                if cur_val in aw_vals:
                    return (False, rule.severity)
            elif aw_key == "exclude_story_elements":
                if set(setting_profile.get("story_elements") or []) & set(aw_vals):
                    return (False, rule.severity)
            else:
                if aw_key not in setting_profile or setting_profile[aw_key] not in aw_vals:
                    return (False, rule.severity)

    effective_severity = rule.severity
    if rule.downgrade_when and setting_profile is not None and effective_severity == "block":
        if setting_profile.get("world_rule_mode") in rule.downgrade_when.get(
            "world_rule_mode", []
        ) or set(setting_profile.get("story_elements") or []) & set(
            rule.downgrade_when.get("story_elements", [])
        ):
            effective_severity = "observe"

    return (True, effective_severity)


def _matching_slices(rule: Rule, slices: list[_PartSlice]) -> list[_PartSlice]:
    if rule.text_parts is None:
        return slices
    allowed = set(rule.text_parts)
    return [sl for sl in slices if sl.text_part in allowed]


def _compute_region_words(nfc: str, matched_slices: list[_PartSlice]) -> int:
    return sum(count_words(nfc[sl.start : sl.end]) for sl in matched_slices)


def _collect_punctuation_matches(
    sl: _PartSlice,
    phrases: list[str],
) -> list[tuple[str, int, int]]:
    hits: list[tuple[str, int, int]] = []
    masked = sl.masked
    patterns_by_key: list[tuple[str, re.Pattern]] = []
    for ph in phrases:
        if ph == "!!":
            patterns_by_key.append((ph, re.compile(r"(?<![!?])!{2,}(?![!?])")))
        elif ph == "??":
            patterns_by_key.append((ph, re.compile(r"(?<![!?])\?{2,}(?![!?])")))
        elif ph in ("……", "..."):
            patterns_by_key.append((ph, re.compile(r"……+|\.{4,}")))
        elif ph == "?!":
            patterns_by_key.append((ph, re.compile(r"\?!+")))
        elif ph == "!?":
            patterns_by_key.append((ph, re.compile(r"!\?+")))
    for key, pat in patterns_by_key:
        for m in pat.finditer(masked):
            hits.append((key, sl.start + m.start(), sl.start + m.end()))
    hits.sort(key=lambda h: (h[1], -(h[2] - h[1])))
    deduped: list[tuple[str, int, int]] = []
    last_end = -1
    for item in hits:
        if item[1] >= last_end:
            deduped.append(item)
            last_end = item[2]
    return deduped


def _run_phrase_rule(
    nfc: str,
    rule: Rule,
    effective_severity: str,
    matched_slices: list[_PartSlice],
) -> list[Finding]:
    raw_hits: list[tuple[str, int, int]] = []

    if rule.punctuation_mode:
        for sl in matched_slices:
            raw_hits.extend(_collect_punctuation_matches(sl, rule.phrases))
    else:
        for sl in matched_slices:
            exc_spans = _exception_spans_for_slice(sl.masked, sl.start, rule._compiled_exceptions)
            slice_hits: list[tuple[str, int, int]] = []
            for key, cre in rule._compiled_phrases:
                for m in cre.finditer(sl.masked):
                    abs_s = sl.start + m.start()
                    abs_e = sl.start + m.end()
                    if _is_in_exceptions(abs_s, abs_e, exc_spans):
                        continue
                    if rule.sentence_start_only:
                        # Đoạn mở bằng gạch đầu dòng là lời thoại, không phải lời kể
                        if _DASH_PARAGRAPH_RE.match(nfc, nfc.rfind("\n", 0, abs_s) + 1):
                            continue
                        # Cụm phải mở đầu một câu trong lát cắt
                        is_sent_start = False
                        for sent in sl.sentences:
                            if sent.tokens and sent.tokens[0].start == abs_s:
                                is_sent_start = True
                                break
                        if not is_sent_start:
                            continue
                    slice_hits.append((key, abs_s, abs_e))

            # Khử chồng lấp trong cùng lát cắt (đã compile dài trước)
            accepted: list[tuple[str, int, int]] = []
            for cand in slice_hits:
                c_s, c_e = cand[1], cand[2]
                if any(a_s < c_e and c_s < a_e for _, a_s, a_e in accepted):
                    continue
                accepted.append(cand)
            raw_hits.extend(accepted)

    if not raw_hits:
        return []

    raw_hits.sort(key=lambda h: (h[1], h[2]))

    if effective_severity == "block" or rule.threshold is None:
        return [_make_finding(nfc, rule, effective_severity, s, e) for _, s, e in raw_hits]

    threshold = float(rule.threshold)
    if rule.count_scope == "per_phrase":
        by_key: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for key, s, e in raw_hits:
            by_key[key].append((s, e))
        selected: list[tuple[int, int]] = []
        for spans in by_key.values():
            if len(spans) > threshold:
                selected.extend(spans)
        selected.sort()
        return [_make_finding(nfc, rule, effective_severity, s, e) for s, e in selected]

    if rule.threshold_unit == "per_1000_words":
        region_words = _compute_region_words(nfc, matched_slices)
        if region_words <= 0 or (len(raw_hits) / region_words * 1000.0) <= threshold:
            return []
        return [_make_finding(nfc, rule, effective_severity, s, e) for _, s, e in raw_hits]

    if len(raw_hits) > threshold:
        return [_make_finding(nfc, rule, effective_severity, s, e) for _, s, e in raw_hits]
    return []


def _run_pattern_rule(
    nfc: str,
    rule: Rule,
    effective_severity: str,
    matched_slices: list[_PartSlice],
    all_slices: list[_PartSlice],
) -> list[Finding]:
    raw_hits: list[tuple[int, int]] = []
    check_type = rule.check_type

    if check_type == "foreign_exclamation":
        target_words = {"oanh", "bang", "phanh"}
        for sl in matched_slices:
            exc_spans = _exception_spans_for_slice(sl.masked, sl.start, rule._compiled_exceptions)
            if sl.text_part == "sound_effect":
                if sl.sentences and sl.sentences[0].tokens:
                    first_tok = sl.sentences[0].tokens[0]
                    if first_tok.norm in target_words and not _is_in_exceptions(
                        first_tok.start, first_tok.end, exc_spans
                    ):
                        raw_hits.append((first_tok.start, sl.end))
            else:
                for sent in sl.sentences:
                    if not sent.tokens:
                        continue
                    t0 = sent.tokens[0]
                    if t0.norm not in target_words:
                        continue
                    rel_after = t0.end - sl.start
                    rest = sl.masked[rel_after : sent.end - sl.start].lstrip()
                    if rest.startswith(("!", "…", ".", "...")):
                        if not _is_in_exceptions(t0.start, t0.end, exc_spans):
                            raw_hits.append((t0.start, t0.end))

    elif check_type == "sentence_start_chi_thay":
        skip_after = {"toàn", "mỗi", "có"}
        for sl in matched_slices:
            exc_spans = _exception_spans_for_slice(sl.masked, sl.start, rule._compiled_exceptions)
            for sent in sl.sentences:
                if len(sent.tokens) >= 2 and sent.tokens[0].norm == "chỉ" and sent.tokens[1].norm == "thấy":
                    if len(sent.tokens) >= 3 and sent.tokens[2].norm in skip_after:
                        continue
                    abs_s = sent.tokens[0].start
                    abs_e = sent.tokens[1].end
                    if not _is_in_exceptions(abs_s, abs_e, exc_spans):
                        raw_hits.append((abs_s, abs_e))

    elif check_type == "ai_self_reference":
        any_part_re = re.compile(
            r"(?<![^\W_])(?:"
            r"là\s+một\s+mô\s+hình\s+ngôn\s+ngữ|"
            r"mô\s+hình\s+ngôn\s+ngữ\s+lớn|"
            r"với\s+tư\s+cách\s+là\s+(?:một\s+)?(?:ai|trợ\s+lý)|"
            r"là\s+(?:một\s+)?trợ\s+lý\s+(?:ảo|ai)|"
            r"(?:dưới|sau)\s+đây\s+là\s+(?:chương|bản\s+(?:sửa|viết\s+lại|nháp))|"
            r"đây\s+là\s+bản\s+(?:sửa|viết\s+lại)\s+của\s+chương|"
            r"theo\s+(?:lời\s+dặn\s+ở\s+trên|dàn\s+ý\s+và\s+bản\s+giao|sổ\s+tay\s+văn\s+phong)|"
            r"tôi\s+không\s+thể\s+tiếp\s+tục\s+viết|"
            r"as\s+an\s+ai(?:\s+language\s+model)?"
            r")(?![^\W_])",
            re.IGNORECASE | re.UNICODE,
        )
        narration_only_re = re.compile(
            r"(?<![^\W_])(?:"
            r"theo\s+yêu\s+cầu\s+của\s+bạn|"
            r"như\s+bạn\s+đã\s+yêu\s+cầu|"
            r"hy\s+vọng\s+(?:chương|đoạn)\s+này\s+làm\s+bạn\s+hài\s+lòng|"
            r"nếu\s+bạn\s+muốn\s+tôi\s+(?:chỉnh\s+)?sửa"
            r")(?![^\W_])",
            re.IGNORECASE | re.UNICODE,
        )
        for sl in matched_slices:
            exc_spans = _exception_spans_for_slice(sl.masked, sl.start, rule._compiled_exceptions)
            patterns_to_run = [any_part_re]
            if sl.text_part == "narration":
                patterns_to_run.append(narration_only_re)
            for pat in patterns_to_run:
                for m in pat.finditer(sl.masked):
                    abs_s = sl.start + m.start()
                    abs_e = sl.start + m.end()
                    if not _is_in_exceptions(abs_s, abs_e, exc_spans):
                        raw_hits.append((abs_s, abs_e))

    elif check_type == "placeholder_marker":
        todo_re = re.compile(r"(?<![^\W_])(?:TODO|FIXME|TBD|PLACEHOLDER)(?![^\W_])")
        bracket_placeholder_re = re.compile(
            r"\[(?![0-9]+\])(?!(?:\.\.\.|…)\])(?=[^\[\]\n]*[A-Za-zÀ-ỹ])[^\[\]\n]{1,60}\]"
        )
        brace_placeholder_re = re.compile(
            r"\{(?=[^\{\}\n]*[A-Za-zÀ-ỹ_])[^\{\}\n]{1,50}\}"
        )
        angle_placeholder_re = re.compile(
            r"<[A-Za-zÀ-ỹ_][^<>\s\n][^<>\n]{0,49}>"
        )
        for sl in matched_slices:
            exc_spans = _exception_spans_for_slice(sl.masked, sl.start, rule._compiled_exceptions)
            for pat in (todo_re, bracket_placeholder_re, brace_placeholder_re, angle_placeholder_re):
                for m in pat.finditer(sl.masked):
                    abs_s = sl.start + m.start()
                    abs_e = sl.start + m.end()
                    if not _is_in_exceptions(abs_s, abs_e, exc_spans):
                        raw_hits.append((abs_s, abs_e))

    elif check_type == "leaked_technical_token":
        tech_re = re.compile(
            r"(?:"
            r"⟦\d+⟧|"
            r"(?<![^\W_])M-[1-9]\d*(?![^\W_])|"
            r"\[[1-9]\d*\]|"
            r"(?<![^\W_])(?:SAO|CAM|KHUON|NHIP|THOAI|NGKE|DICH|CONV|BOI|DAU|HONG)-\d{3}(?![^\W_])|"
            r"(?<![^\W_])(?:BS|RG)-\d{2}(?![^\W_])|"
            r"(?<![^\W_])(?:ADDR001|CAM_005_CROSS_CHAPTER|BS_03_SIMILE_REPEAT|SOUND_EFFECT_REPEAT|REFINE_UNRESOLVED|REFINE_NOTE_(?:MINOR|MAJOR|UNFIXED|OTHER))(?![^\W_])|"
            r"===GHI CHÚ===|"
            r'"(?:patches|no_change|notes|fixes|scene_index|beats_plan|story_day|present_character_ids|fix_hint|error_code)"\s*:|'
            r"(?<![^\W_])(?:scene_index|beats_plan|no_change|fix_hint|error_code|chapter_version_id|pov_character_id|present_character_ids|chapter_length_words|refine_unit)(?![^\W_])"
            r")",
            re.UNICODE,
        )
        for sl in matched_slices:
            exc_spans = _exception_spans_for_slice(sl.masked, sl.start, rule._compiled_exceptions)
            for m in tech_re.finditer(sl.masked):
                abs_s = sl.start + m.start()
                abs_e = sl.start + m.end()
                if not _is_in_exceptions(abs_s, abs_e, exc_spans):
                    raw_hits.append((abs_s, abs_e))

    else:
        for sl in matched_slices:
            exc_spans = _exception_spans_for_slice(sl.masked, sl.start, rule._compiled_exceptions)
            for sent in sl.sentences:
                sent_hits: list[tuple[int, int]] = []
                for seq in rule._compiled_patterns:
                    for _, _, abs_s, abs_e in _find_pattern_spans_in_sentence(seq, sent.tokens):
                        if _is_in_exceptions(abs_s, abs_e, exc_spans):
                            continue
                        if not any(hs < abs_e and abs_s < he for hs, he in sent_hits):
                            sent_hits.append((abs_s, abs_e))
                raw_hits.extend(sent_hits)

    if not raw_hits:
        return []

    raw_hits.sort()
    # Khử chồng lấp toàn cục
    deduped: list[tuple[int, int]] = []
    for s, e in raw_hits:
        if not deduped or s >= deduped[-1][1]:
            deduped.append((s, e))

    if effective_severity == "block" or rule.threshold is None:
        return [_make_finding(nfc, rule, effective_severity, s, e) for s, e in deduped]

    if len(deduped) > float(rule.threshold):
        return [_make_finding(nfc, rule, effective_severity, s, e) for s, e in deduped]
    return []


def _find_cooccur_matches_in_slices(
    nfc: str,
    rule: Rule,
    matched_slices: list[_PartSlice],
) -> list[tuple[int, int, str, str]]:
    """Tìm các cặp (anchor, companion) trong phạm vi window âm tiết; trả (start, end, anchor_key, companion_key)."""
    hits: list[tuple[int, int, str, str]] = []
    # Miễn chung cho mỏ neo "môi" theo 07 §4
    global_env_re = _compile_phrase_pattern("môi trường")
    global_broker_re = _compile_phrase_pattern("môi giới")

    for sl in matched_slices:
        exc_spans = _exception_spans_for_slice(sl.masked, sl.start, rule._compiled_exceptions)
        moi_exc_spans = [
            (sl.start + em.start(), sl.start + em.end())
            for em in (*global_env_re.finditer(sl.masked), *global_broker_re.finditer(sl.masked))
        ]
        all_exc = exc_spans + moi_exc_spans

        for sent in sl.sentences:
            raw_anchors: list[tuple[str, int, int, int, int]] = []
            for a_key, a_seq in rule._compiled_anchors:
                for ts, te, cs, ce in _find_pattern_spans_in_sentence(a_seq, sent.tokens):
                    if _is_in_exceptions(cs, ce, all_exc):
                        continue
                    raw_anchors.append((a_key, ts, te, cs, ce))

            if not raw_anchors:
                continue

            anchor_hits: list[tuple[str, int, int, int, int]] = []
            for cand in sorted(raw_anchors, key=lambda x: (-(x[2] - x[1]), x[1])):
                if any(a_ts < cand[2] and cand[1] < a_te for _, a_ts, a_te, _, _ in anchor_hits):
                    continue
                anchor_hits.append(cand)
            anchor_hits.sort(key=lambda x: x[1])

            raw_comps: list[tuple[str, int, int, int, int]] = []
            for c_key, c_seq in rule._compiled_companions:
                for ts, te, cs, ce in _find_pattern_spans_in_sentence(c_seq, sent.tokens):
                    if _is_in_exceptions(cs, ce, exc_spans):
                        continue
                    raw_comps.append((c_key, ts, te, cs, ce))

            if not raw_comps:
                continue

            comp_hits: list[tuple[str, int, int, int, int]] = []
            for cand in sorted(raw_comps, key=lambda x: (-(x[2] - x[1]), x[1])):
                if any(c_ts < cand[2] and cand[1] < c_te for _, c_ts, c_te, _, _ in comp_hits):
                    continue
                comp_hits.append(cand)
            comp_hits.sort(key=lambda x: x[1])

            pairs: list[tuple[int, int, int, int, int, int]] = []
            for ai, (_, a_ts, a_te, a_cs, a_ce) in enumerate(anchor_hits):
                for ci, (_, c_ts, c_te, c_cs, c_ce) in enumerate(comp_hits):
                    if c_te <= a_ts:
                        gap = a_ts - c_te
                        between = nfc[c_ce:a_cs]
                    elif a_te <= c_ts:
                        gap = c_ts - a_te
                        between = nfc[a_ce:c_cs]
                    else:
                        continue
                    if gap <= rule.window:
                        cross_punct = 1 if any(ch in ",;:" for ch in between) else 0
                        pairs.append((cross_punct, gap, min(a_ts, c_ts), max(a_te, c_te), ai, ci))

            pairs.sort()
            used_a: set[int] = set()
            used_c: set[int] = set()
            for _, _, _, _, ai, ci in pairs:
                if ai in used_a or ci in used_c:
                    continue
                used_a.add(ai)
                used_c.add(ci)
                a_item = anchor_hits[ai]
                c_item = comp_hits[ci]
                span_s = min(a_item[3], c_item[3])
                span_e = max(a_item[4], c_item[4])
                hits.append((span_s, span_e, a_item[0], c_item[0]))

    hits.sort(key=lambda h: (h[0], h[1]))
    deduped: list[tuple[int, int, str, str]] = []
    for item in hits:
        if not deduped or item[0] >= deduped[-1][1]:
            deduped.append(item)
    return deduped


def _run_cooccur_rule(
    nfc: str,
    rule: Rule,
    effective_severity: str,
    matched_slices: list[_PartSlice],
) -> list[Finding]:
    hits = _find_cooccur_matches_in_slices(nfc, rule, matched_slices)
    if not hits:
        return []
    if effective_severity == "block" or rule.threshold is None or len(hits) > float(rule.threshold):
        return [_make_finding(nfc, rule, effective_severity, s, e) for s, e, _, _ in hits]
    return []


def _run_density_rule(
    nfc: str,
    rule: Rule,
    effective_severity: str,
    matched_slices: list[_PartSlice],
) -> list[Finding]:
    region_words = _compute_region_words(nfc, matched_slices)
    if region_words <= 0:
        return []

    threshold = float(rule.threshold or 0)
    check_type = rule.check_type

    if check_type == "nominalization":
        head_words = {"sự", "việc"}
        hits: list[tuple[int, int]] = []
        for sl in matched_slices:
            exc_spans = _exception_spans_for_slice(sl.masked, sl.start, rule._compiled_exceptions)
            for sent in sl.sentences:
                toks = sent.tokens
                i = 0
                while i + 1 < len(toks):
                    t0 = toks[i]
                    t1 = toks[i + 1]
                    matched_pair = False
                    if t0.norm in head_words and any(ch.isalpha() for ch in t1.norm):
                        if nfc[t0.end : t1.start].isspace():
                            cand_s, cand_e = t0.start, t1.end
                            matched_pair = True
                    elif (
                        i + 2 < len(toks)
                        and t0.norm == "quá"
                        and t1.norm == "trình"
                        and any(ch.isalpha() for ch in toks[i + 2].norm)
                    ):
                        if (
                            nfc[t0.end : t1.start].isspace()
                            and nfc[t1.end : toks[i + 2].start].isspace()
                        ):
                            cand_s, cand_e = t0.start, toks[i + 2].end
                            matched_pair = True
                    if matched_pair:
                        if not _is_in_exceptions(cand_s, cand_e, exc_spans):
                            hits.append((cand_s, cand_e))
                            i += 3 if t0.norm == "quá" else 2
                            continue
                    i += 1
        if len(hits) / region_words * 1000.0 > threshold:
            return [_make_finding(nfc, rule, effective_severity, s, e) for s, e in hits]
        return []

    if check_type == "phrase_density":
        return _run_phrase_rule(nfc, rule, effective_severity, matched_slices)

    if check_type == "long_sentence":
        long_sents: list[tuple[int, int]] = []
        for sl in matched_slices:
            for sent in sl.sentences:
                if count_words(nfc[sent.start : sent.end]) > 45:
                    long_sents.append((sent.start, sent.end))
        if len(long_sents) > threshold:
            return [_make_finding(nfc, rule, effective_severity, s, e) for s, e in long_sents]
        return []

    return []


def _collect_proper_noun_tokens(matched_slices: list[_PartSlice]) -> set[str]:
    """Thu thập âm tiết tên riêng (viết hoa giữa câu hoặc chuỗi >= 2 âm tiết viết hoa ở đầu câu)."""
    proper: set[str] = set()
    for sl in matched_slices:
        for sent in sl.sentences:
            toks = sent.tokens
            if not toks:
                continue
            for idx, tok in enumerate(toks):
                if idx > 0 and tok.orig and tok.orig[0].isupper():
                    proper.add(tok.norm)
            if len(toks) >= 2 and toks[0].orig and toks[0].orig[0].isupper() and toks[1].orig and toks[1].orig[0].isupper():
                proper.add(toks[0].norm)
    return proper


def _is_stopword_at(tokens: list[_Token], idx: int, nfc: str) -> bool:
    """Kiểm token tại idx có phải hư từ/xưng hô; giữ 'có thể', 'không thể' là hư từ."""
    norm = tokens[idx].norm
    if norm in _REPEAT_STOPWORDS:
        return True
    if norm == "thể" and idx > 0 and tokens[idx - 1].norm in ("có", "không"):
        if nfc[tokens[idx - 1].end : tokens[idx].start].isspace():
            return True
    return False


def _run_repeat_rule(
    nfc: str,
    rule: Rule,
    effective_severity: str,
    matched_slices: list[_PartSlice],
    all_rules: list[Rule],
    *,
    story_terms: list[tuple[str, str]] | None = None,
) -> list[Finding]:
    check_type = rule.check_type

    if check_type == "verbatim_long_repeat":
        min_syls = max(1, int(rule.threshold or 30))
        seed_len = min(8, min_syls)
        matched_set = set(id(sl) for sl in matched_slices)

        # Gom các đoạn K/T/N liên tiếp (ngắt khi gặp phần khác như system_text hoặc *** xen giữa)
        groups: list[list[_Token]] = []
        current_tokens: list[_Token] = []
        for sl in matched_slices:
            if id(sl) not in matched_set:
                continue
            for sent in sl.sentences:
                current_tokens.extend(sent.tokens)

        # Tách lại theo ranh giới của câu truyện nếu có system_text / *** xen giữa từ all_slices không nằm ở đây:
        # Lưu ý matched_slices chỉ có K, T, N; để ngắt khi có phần ngoài K/T/N xen giữa, kiểm qua vị trí token.
        # Dùng luôn logic đơn giản: nếu khoảng cách giữa 2 token liên tiếp chỉ chứa ký tự thuộc các câu K/T/N hoặc khoảng trắng/ngoặc thì nối tiếp.
        if current_tokens:
            groups.append(current_tokens)

        hits: list[tuple[int, int]] = []
        for toks in groups:
            n_toks = len(toks)
            if n_toks < min_syls * 2:
                continue
            norms = [t.norm for t in toks]
            seed_positions: dict[tuple[str, ...], list[int]] = defaultdict(list)
            for idx in range(n_toks - seed_len + 1):
                seed_positions[tuple(norms[idx : idx + seed_len])].append(idx)

            i = 0
            while i <= n_toks - min_syls:
                key = tuple(norms[i : i + seed_len])
                cands = seed_positions.get(key)
                if not cands:
                    i += 1
                    continue
                best_len = 0
                for prev_i in cands:
                    if prev_i >= i:
                        break
                    if prev_i + seed_len > i:
                        continue
                    cur_len = seed_len
                    while (
                        prev_i + cur_len < i
                        and i + cur_len < n_toks
                        and norms[prev_i + cur_len] == norms[i + cur_len]
                    ):
                        cur_len += 1
                    if cur_len >= min_syls and cur_len > best_len:
                        best_len = cur_len
                if best_len >= min_syls:
                    hits.append((toks[i].start, toks[i + best_len - 1].end))
                    i += best_len
                else:
                    i += 1

        return [_make_finding(nfc, rule, effective_severity, s, e) for s, e in hits]

    return []


def _check_opening_time_in_sentence(nfc: str, sent: _Sentence) -> tuple[int, int] | None:
    """Kiểm câu đầu chương mở bằng mốc thời gian + dấu phẩy hoặc cả câu là mốc thời gian."""
    toks = sent.tokens
    if not toks:
        return None

    time_prefixes = [
        ("rạng", "sáng"),
        ("nửa", "đêm"),
        ("sáng", "hôm", "sau"),
        ("sáng", "hôm", "đó"),
        ("sáng", "hôm", "ấy"),
        ("sáng", "hôm", "qua"),
        ("trưa", "hôm", "sau"),
        ("trưa", "hôm", "đó"),
        ("chiều", "hôm", "sau"),
        ("chiều", "hôm", "đó"),
        ("tối", "hôm", "sau"),
        ("tối", "hôm", "đó"),
        ("đêm", "hôm", "sau"),
        ("đêm", "hôm", "đó"),
        ("ngày", "hôm", "sau"),
        ("ngày", "hôm", "đó"),
        ("ngày", "hôm", "ấy"),
        ("ngày", "hôm", "qua"),
        ("sáng", "mai"),
        ("chiều", "mai"),
        ("tối", "mai"),
        ("hôm", "sau"),
        ("hôm", "đó"),
        ("hôm", "ấy"),
        ("hôm", "qua"),
        ("hôm", "nay"),
        ("sáng", "nay"),
        ("trưa", "nay"),
        ("chiều", "nay"),
        ("tối", "nay"),
        ("đêm", "nay"),
        ("đêm", "qua"),
        ("tuần", "sau"),
        ("tuần", "trước"),
        ("tháng", "sau"),
        ("tháng", "trước"),
        ("năm", "sau"),
        ("năm", "ngoái"),
    ]
    time_units = {"giờ", "phút", "khắc", "canh", "ngày", "hôm", "đêm", "tuần", "tháng", "năm"}
    time_tails = {"sáng", "trưa", "chiều", "tối", "đêm", "khuya", "rưỡi", "kém", "hơn", "sau", "trước"}

    matched_end_tok: int | None = None
    for seq_words in time_prefixes:
        wlen = len(seq_words)
        if len(toks) >= wlen and all(toks[k].norm == seq_words[k] for k in range(wlen)):
            matched_end_tok = wlen
            break

    if matched_end_tok is None:
        num_ends = _match_number_span(toks, 0)
        for ne in num_ends:
            if ne < len(toks) and toks[ne].norm in time_units:
                end_t = ne + 1
                if end_t < len(toks) and toks[end_t].norm in time_tails:
                    end_t += 1
                    if end_t < len(toks) and toks[end_t].norm in time_tails:
                        end_t += 1
                matched_end_tok = end_t
                break

    if matched_end_tok is None:
        return None

    # Trường hợp 1: Cả câu đầu chỉ gồm mốc thời gian đó
    if matched_end_tok == len(toks):
        return (sent.start, sent.end)

    # Trường hợp 2: Ngay sau mốc thời gian là dấu phẩy ','
    between = nfc[toks[matched_end_tok - 1].end : toks[matched_end_tok].start]
    if "," in between:
        return (sent.start, toks[matched_end_tok - 1].end)

    return None


def _run_position_rule(
    nfc: str,
    rule: Rule,
    effective_severity: str,
    matched_slices: list[_PartSlice],
    all_slices: list[_PartSlice],
    *,
    words: int = 0,
    target_words: int | None = None,
) -> list[Finding]:
    check_type = rule.check_type

    if check_type == "chapter_opening_time":
        story_slices = [sl for sl in all_slices if sl.text_part != "outside_story"]
        if not story_slices:
            return []
        first_sl = story_slices[0]
        # Bỏ qua dòng đầu nếu là tiêu đề chương kiểu "Chương 01: ..." không có dấu câu kết thúc
        if (
            first_sl.text_part == "narration"
            and len(story_slices) > 1
            and first_sl.sentences
            and first_sl.sentences[0].tokens
            and first_sl.sentences[0].tokens[0].norm == "chương"
            and first_sl.sentences[0].end_punct in ("\n", "")
        ):
            story_slices = story_slices[1:]
            if not story_slices:
                return []
            first_sl = story_slices[0]
        if first_sl not in matched_slices or not first_sl.sentences:
            return []
        first_sent = first_sl.sentences[0]
        # Nếu dòng đầu trong cùng slice là tiêu đề "Chương 01: ...\n<câu mở>" thì lấy câu kế
        if (
            first_sent.tokens
            and first_sent.tokens[0].norm == "chương"
            and first_sent.end_punct == "\n"
            and len(first_sl.sentences) > 1
        ):
            first_sent = first_sl.sentences[1]
        hit = _check_opening_time_in_sentence(nfc, first_sent)
        if hit is not None:
            return [_make_finding(nfc, rule, effective_severity, hit[0], hit[1])]
        return []

    if check_type == "chapter_incomplete_ending":
        from app.style_check.truncation import has_incomplete_story_ending

        if not has_incomplete_story_ending(nfc, allowed_text_parts=rule.text_parts):
            return []
        story_slices = [sl for sl in all_slices if sl.text_part != "outside_story"]
        last_sl = story_slices[-1]
        if last_sl.sentences:
            last_sent = last_sl.sentences[-1]
            return [
                _make_finding(
                    nfc,
                    rule,
                    effective_severity,
                    last_sent.start,
                    last_sent.end,
                )
            ]
        return [
            _make_finding(
                nfc,
                rule,
                effective_severity,
                last_sl.start,
                last_sl.end,
            )
        ]

    if check_type == "chapter_below_target_words":
        from app.style_check.truncation import _is_below_target_words

        eff_target = (
            int(target_words)
            if (target_words is not None and int(target_words) > 0)
            else int(rule.threshold or 3000)
        )
        if words <= 0 or not _is_below_target_words(nfc, eff_target):
            return []
        if not matched_slices:
            return []
        first_sl = matched_slices[0]
        if first_sl.sentences:
            s_off = first_sl.sentences[0].start
            e_off = first_sl.sentences[0].end
        else:
            s_off = first_sl.start
            e_off = first_sl.end
        min_words = int(0.7 * eff_target)
        advice = (
            f"Chương ngắn ({words} chữ, dưới 70% độ dài đích {eff_target} chữ; "
            f"cần ít nhất {min_words} chữ)."
        )
        return [
            _make_finding(
                nfc,
                rule,
                effective_severity,
                s_off,
                e_off,
                advice=advice,
            )
        ]

    return []


_SEVERITY_RANK: dict[str, int] = {"block": 2, "observe": 1}


def _dedupe_findings_by_error_code_and_span(findings: list[Finding]) -> list[Finding]:
    """Khi nhiều luật cùng mã lỗi báo đúng một vị trí, chỉ giữ một phát hiện (ưu tiên mức cao hơn)."""
    result: list[Finding] = []
    index_by_key: dict[tuple[Any, ...], int] = {}

    for finding in findings:
        code = finding.error_code
        if not code:
            result.append(finding)
            continue
        if finding.start_offset is not None and finding.end_offset is not None:
            key: tuple[Any, ...] = (code, finding.start_offset, finding.end_offset)
        else:
            key = (code, None, None, finding.excerpt)

        existing_idx = index_by_key.get(key)
        if existing_idx is None:
            index_by_key[key] = len(result)
            result.append(finding)
            continue

        existing = result[existing_idx]
        if _SEVERITY_RANK.get(finding.severity, 0) > _SEVERITY_RANK.get(existing.severity, 0):
            result[existing_idx] = finding

    return result


def check_text(
    text: str,
    setting_profile: dict[str, Any] | None = None,
    rules: list[Rule] | None = None,
    *,
    story_layer: str = "main",
    disabled_rule_ids: set[str] | list[str] | tuple[str, ...] | None = None,
    target_words: int | None = None,
    story_terms: list[tuple[str, str]] | None = None,
) -> StyleReport:
    """Quét văn bản theo danh sách luật và trả về báo cáo phát hiện."""
    # Nạp trong hàm vì special_checks dùng lại các hàm tách câu, ghép khuôn của file này.
    from app.style_check.special_checks import SPECIAL_CHECKS, run_special_rule

    active_rules = rules if rules is not None else _get_default_rules()
    disabled_set = set(disabled_rule_ids) if disabled_rule_ids else set()

    nfc = unicodedata.normalize("NFC", text)
    match_copy = normalize_text(text)
    assert len(match_copy) == len(nfc), "Độ dài match_copy phải bằng nfc."

    words = count_words(nfc)
    if words == 0:
        return StyleReport(words=0, block_per_1000=0.0, observe_per_1000=0.0, findings=[])

    all_slices = _build_part_slices(nfc, match_copy)
    findings: list[Finding] = []

    for rule in active_rules:
        if disabled_set and (
            rule.id in disabled_set
            or rule.error_code in disabled_set
            or any(al in disabled_set for al in rule.aliases)
        ):
            continue

        applies, effective_severity = _rule_applies_to_profile(rule, setting_profile, story_layer)
        if not applies:
            continue

        matched_slices = _matching_slices(rule, all_slices)
        if not matched_slices:
            continue

        if rule.check_type in SPECIAL_CHECKS:
            findings.extend(
                run_special_rule(
                    nfc,
                    rule,
                    effective_severity,
                    matched_slices,
                    all_slices,
                    story_terms=story_terms,
                )
            )
        elif rule.kind == "phrase":
            findings.extend(_run_phrase_rule(nfc, rule, effective_severity, matched_slices))
        elif rule.kind == "pattern":
            findings.extend(_run_pattern_rule(nfc, rule, effective_severity, matched_slices, all_slices))
        elif rule.kind == "cooccur":
            findings.extend(_run_cooccur_rule(nfc, rule, effective_severity, matched_slices))
        elif rule.kind == "density":
            findings.extend(
                _run_density_rule(nfc, rule, effective_severity, matched_slices)
            )
        elif rule.kind == "repeat":
            findings.extend(
                _run_repeat_rule(
                    nfc,
                    rule,
                    effective_severity,
                    matched_slices,
                    active_rules,
                    story_terms=story_terms,
                )
            )
        elif rule.kind == "position":
            findings.extend(
                _run_position_rule(
                    nfc,
                    rule,
                    effective_severity,
                    matched_slices,
                    all_slices,
                    words=words,
                    target_words=target_words,
                )
            )

    findings = _dedupe_findings_by_error_code_and_span(findings)
    findings.sort(
        key=lambda f: (
            f.start_offset if f.start_offset is not None else -1,
            f.rule_id,
        )
    )
    block_rate, observe_rate = compute_finding_rates(findings, words)
    return StyleReport(
        words=words,
        block_per_1000=block_rate,
        observe_per_1000=observe_rate,
        findings=findings,
    )


def _finding_to_storage_dict(f: Finding) -> dict[str, Any]:
    return {
        "source": f.source,
        "rule_id": f.rule_id,
        "error_code": f.error_code,
        "severity": f.severity,
        "start_offset": f.start_offset,
        "end_offset": f.end_offset,
        "excerpt": f.excerpt,
        "advice": f.advice,
    }


def check_chapter_version(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    *,
    rules: list[Rule] | None = None,
    disabled_rule_ids: set[str] | list[str] | tuple[str, ...] | None = None,
    target_words: int | None = None,
    story_terms: list[tuple[str, str]] | None = None,
) -> StyleReport:
    """Chạy trọn bộ máy kiểm văn và kiểm xưng hô mức cảnh trên một chapter_version và lưu finding."""
    from app.preset import get_effective_preset, get_style_check_options
    from app.repetition_check.checker import collect_book_story_name_terms
    from app.storage.finding import replace_findings
    from app.style_check.address_check import check_chapter_address
    from app.world.chapter_context import get_chapter_context
    from app.world.setting_profile import get_setting_profile

    if isinstance(chapter_version_id, bool) or not isinstance(chapter_version_id, int):
        raise ValueError(f"Mã phiên bản chương không hợp lệ: '{chapter_version_id}'.")

    row = connection.execute(
        "SELECT cv.id, cv.chapter_id, cv.content, c.book_id "
        "FROM chapter_version cv "
        "JOIN chapter c ON c.id = cv.chapter_id "
        "WHERE cv.id = ?",
        (chapter_version_id,),
    ).fetchone()
    if row is None:
        from app.api import _tag_error

        raise _tag_error(
            ValueError(f"Không tìm thấy phiên bản chương có id={chapter_version_id}."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )

    chapter_id = int(row[1])
    content = str(row[2] or "")
    book_id = int(row[3])

    setting_profile = get_setting_profile(connection, book_id)
    chapter_ctx = get_chapter_context(connection, chapter_id)
    story_layer = str(chapter_ctx.get("story_layer") or "main")
    eff_preset = get_effective_preset(connection, book_id)
    if target_words is None:
        target_words = int(eff_preset.get("chapter_length_words", 3000))
    style_options = get_style_check_options(eff_preset)
    if disabled_rule_ids is None:
        disabled_rule_ids = style_options["disabled_rule_ids"]

    if story_terms is None:
        story_terms = collect_book_story_name_terms(connection, book_id)
    text_report = check_text(
        content,
        setting_profile=setting_profile,
        rules=rules,
        story_layer=story_layer,
        disabled_rule_ids=disabled_rule_ids,
        target_words=target_words,
        story_terms=story_terms,
    )
    addr_findings = check_chapter_address(connection, chapter_id, chapter_version_id, content)

    all_findings = sorted(
        [*text_report.findings, *addr_findings],
        key=lambda f: (
            f.start_offset if f.start_offset is not None else -1,
            f.rule_id,
        ),
    )
    block_rate, observe_rate = compute_finding_rates(all_findings, text_report.words)

    rule_dicts = [_finding_to_storage_dict(f) for f in text_report.findings]
    addr_dicts = [_finding_to_storage_dict(f) for f in addr_findings]

    in_tx = connection.in_transaction
    try:
        replace_findings(
            connection,
            chapter_version_id,
            "rule",
            rule_dicts,
            preserve_statuses=True,
        )
        replace_findings(
            connection,
            chapter_version_id,
            "address",
            addr_dicts,
            rule_id="ADDR001",
            preserve_statuses=True,
        )
        if not in_tx:
            connection.commit()
    except Exception:
        if not in_tx and connection.in_transaction:
            connection.rollback()
        raise

    return StyleReport(
        words=text_report.words,
        block_per_1000=block_rate,
        observe_per_1000=observe_rate,
        findings=all_findings,
    )
