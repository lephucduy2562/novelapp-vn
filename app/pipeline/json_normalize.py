"""Tự chữa JSON nhẹ (B1), chuẩn hóa liệt kê (B2), lọc khóa được phép (B3) và giải mã thực thể dùng chung (B4)."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
import json
import re
from typing import Any
import unicodedata

from app.world.name_match import match_character_name


_FENCE_OPEN_RE = re.compile(r"^```[a-zA-Z0-9_-]*$")

# Bảng đổi cách gọi lạ sang giá trị chuẩn (B2): chỉ thêm các giá trị thật đã gặp trong dữ liệu thử.
# Khảo sát gate_results_json trên diem_dung_7.db và diem_dung_5.db không gặp giá trị liệt kê nào bị báo sai.
ENUM_VALUE_ALIASES: dict[str, dict[str, str]] = {}


def _extract_balanced_json_span(text: str) -> tuple[int, int] | None:
    """Tìm cặp chỉ số (start, end) của khối JSON cân bằng đầu tiên ({...} hoặc [...]), có tính chuỗi."""
    start_idx = -1
    for idx, ch in enumerate(text):
        if ch in ("{", "["):
            start_idx = idx
            break
    if start_idx < 0:
        return None

    stack: list[str] = []
    in_string = False
    escaped = False
    for idx in range(start_idx, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
        elif ch == "{":
            stack.append("}")
        elif ch == "[":
            stack.append("]")
        elif ch in ("}", "]"):
            if not stack or stack[-1] != ch:
                return None
            stack.pop()
            if not stack:
                return start_idx, idx + 1

    # Hết chuỗi mà ngăn xếp chưa rỗng (JSON cắt dở) -> không chữa
    return None


def _strip_trailing_commas(text: str) -> tuple[str, bool]:
    """Bỏ dấu phẩy thừa ngay trước '}' hoặc ']' ngoài chuỗi JSON; không đụng dấu phẩy trong chuỗi."""
    out: list[str] = []
    in_string = False
    escaped = False
    changed = False
    length = len(text)
    idx = 0

    while idx < length:
        ch = text[idx]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            idx += 1
            continue

        if ch == '"':
            in_string = True
            out.append(ch)
            idx += 1
            continue

        if ch == ",":
            look = idx + 1
            while look < length and text[look] in (" ", "\t", "\r", "\n"):
                look += 1
            if look < length and text[look] in ("}", "]"):
                changed = True
                idx += 1
                continue

        out.append(ch)
        idx += 1

    return "".join(out), changed


def _strip_markdown_fence(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```") and stripped.endswith("```"):
        lines = stripped.splitlines()
        if (
            len(lines) >= 2
            and _FENCE_OPEN_RE.fullmatch(lines[0].strip()) is not None
            and lines[-1].strip() == "```"
        ):
            return "\n".join(lines[1:-1]).strip()
    return stripped


def repair_and_parse_json_object(
    raw_text: str,
) -> tuple[dict[str, Any] | None, list[dict[str, str]], list[dict[str, str]]]:
    """Đọc đối tượng JSON từ câu trả lời AI; thử ba cách chữa rẻ trước khi báo lỗi 'json' (không chữa JSON cắt dở)."""
    text = _strip_markdown_fence(raw_text)
    repairs: list[dict[str, str]] = []

    # Thử đọc thẳng trước khi chữa
    parsed: Any = None
    direct_ok = False
    try:
        parsed = json.loads(text)
        direct_ok = True
    except json.JSONDecodeError:
        direct_ok = False

    if not direct_ok:
        candidate = text
        span = _extract_balanced_json_span(candidate)
        if span is None:
            return (
                None,
                [{"code": "json", "message": "Kết quả không phải một khối JSON hợp lệ."}],
                [],
            )
        start_idx, end_idx = span
        leading = candidate[:start_idx].strip()
        trailing = candidate[end_idx:].strip()
        extracted = candidate[start_idx:end_idx]
        if leading or trailing:
            repairs.append(
                {
                    "code": "json_repaired",
                    "kind": "extract_json_block",
                    "message": "Đã tách khối JSON khỏi chữ thừa ở đầu hoặc cuối.",
                }
            )
        candidate = extracted

        cleaned, comma_fixed = _strip_trailing_commas(candidate)
        if comma_fixed:
            repairs.append(
                {
                    "code": "json_repaired",
                    "kind": "strip_trailing_comma",
                    "message": "Đã bỏ dấu phẩy thừa trước dấu đóng ngoặc.",
                }
            )
            candidate = cleaned

        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            return (
                None,
                [{"code": "json", "message": "Kết quả không phải một khối JSON hợp lệ."}],
                [],
            )

    if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
        parsed = parsed[0]
        repairs.append(
            {
                "code": "json_repaired",
                "kind": "unwrap_single_element_array",
                "message": "Đã bóc đối tượng JSON từ mảng một phần tử.",
            }
        )

    if not isinstance(parsed, dict):
        return (
            None,
            [{"code": "json", "message": "Kết quả JSON phải là một đối tượng."}],
            [],
        )

    return parsed, [], repairs


def _canonical_enum_token(value: str) -> str:
    nfc = unicodedata.normalize("NFC", value).strip().casefold()
    return nfc.replace("-", "_")


def normalize_enum_value(
    raw_value: Any,
    allowed: Collection[str],
    *,
    field_key: str | None = None,
    aliases: Mapping[str, str] | None = None,
) -> str | None:
    """Chuẩn hóa nhẹ giá trị liệt kê (bỏ khoảng trắng hai đầu, chữ thường, '-' -> '_') rồi so danh sách cho phép."""
    if not isinstance(raw_value, str):
        return None
    norm_token = _canonical_enum_token(raw_value)
    if not norm_token:
        return None

    allowed_map: dict[str, str] = {}
    for item in allowed:
        if isinstance(item, str):
            allowed_map[_canonical_enum_token(item)] = item

    if norm_token in allowed_map:
        return allowed_map[norm_token]

    alias_table: Mapping[str, str] = (
        aliases
        if aliases is not None
        else (ENUM_VALUE_ALIASES.get(field_key, {}) if field_key else {})
    )
    if alias_table:
        mapped = alias_table.get(norm_token)
        if mapped is not None:
            mapped_token = _canonical_enum_token(mapped)
            if mapped_token in allowed_map:
                return allowed_map[mapped_token]

    return None


def filter_allowed_keys(obj: Any, schema_node: Any) -> Any:
    """Lọc đệ quy chỉ giữ các khóa được phép theo cây lược đồ; không làm đổi đầu vào."""
    if schema_node is None:
        return obj
    if isinstance(schema_node, list):
        if not isinstance(obj, list):
            return obj
        item_schema = schema_node[0] if schema_node else None
        return [filter_allowed_keys(item, item_schema) for item in obj]
    if isinstance(schema_node, dict):
        if not isinstance(obj, dict):
            return obj
        if "*" in schema_node:
            val_schema = schema_node["*"]
            return {k: filter_allowed_keys(v, val_schema) for k, v in obj.items()}
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if k in schema_node:
                out[k] = filter_allowed_keys(v, schema_node[k])
        return out
    return obj


def _parse_prefixed_number(text: str, prefix_upper: str, allow_bare_int: bool) -> int | None:
    # 1. Dạng trực tiếp: C-12, c-12, C12, c12, C - 12, C_12
    m_direct = re.fullmatch(
        rf"{re.escape(prefix_upper)}\s*[-_]?\s*([1-9][0-9]*)",
        text,
        flags=re.IGNORECASE,
    )
    if m_direct is not None:
        return int(m_direct.group(1))

    # 2. Số trần: "12" khi chỗ đó chỉ chờ một loại id
    if allow_bare_int:
        m_bare = re.fullmatch(r"([1-9][0-9]*)", text)
        if m_bare is not None:
            return int(m_bare.group(1))

    # 3. Dạng "tên (id)" hoặc "tên [id]": Lan (C-12), Lan (c12), Lan [C-12]
    m_trailing_paren = re.fullmatch(
        rf".+?\s*[\(\[]\s*{re.escape(prefix_upper)}\s*[-_]?\s*([1-9][0-9]*)\s*[\)\]]",
        text,
        flags=re.IGNORECASE,
    )
    if m_trailing_paren is not None:
        return int(m_trailing_paren.group(1))

    # 4. Dạng "id (tên)", "id [tên]", "id - tên", "id: tên"
    m_leading_id = re.fullmatch(
        rf"{re.escape(prefix_upper)}\s*[-_]?\s*([1-9][0-9]*)\s*(?:[\(\[].+?[\)\]]|[-–—:]\s*.+)",
        text,
        flags=re.IGNORECASE,
    )
    if m_leading_id is not None:
        return int(m_leading_id.group(1))

    return None


def resolve_entity_id(
    raw_value: Any,
    prefix: str,
    *,
    allowed_ids: Collection[str] | None = None,
    allow_bare_int: bool = True,
    characters: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[str | None, str | None]:
    """Giải mã thực thể do AI trả (ví dụ C-12, c-12, C12, 12, Lan (C-12), C-12 (Lan), Lan) về dạng chuẩn PREFIX-n."""
    prefix_upper = prefix.strip().upper()
    if not prefix_upper:
        raise ValueError("Tiền tố mã thực thể không được rỗng.")

    resolved_num: int | None = None

    if isinstance(raw_value, bool) or raw_value is None:
        return None, "invalid_type"

    if isinstance(raw_value, int):
        if not allow_bare_int or raw_value < 1:
            return None, "invalid_format"
        resolved_num = raw_value
    elif isinstance(raw_value, str):
        cleaned = unicodedata.normalize("NFC", raw_value).strip()
        if not cleaned:
            return None, "empty"
        resolved_num = _parse_prefixed_number(cleaned, prefix_upper, allow_bare_int)
        if resolved_num is None and prefix_upper == "C" and characters is not None:
            name_res = match_character_name(cleaned, characters)
            if name_res.status == "matched" and name_res.character_id is not None:
                resolved_num = name_res.character_id
            elif name_res.status == "ambiguous":
                return None, "ambiguous"
            else:
                return None, "not_found"
    else:
        return None, "invalid_type"

    if resolved_num is None:
        return None, "invalid_format"

    canonical = f"{prefix_upper}-{resolved_num}"
    if allowed_ids is not None and canonical not in allowed_ids:
        return None, "not_allowed"
    return canonical, None


def resolve_entity_int_id(
    raw_value: Any,
    prefix: str,
    *,
    allowed_int_ids: Collection[int] | None = None,
    allow_bare_int: bool = True,
    characters: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[int | None, str | None]:
    """Giải mã thực thể và trả về số nguyên id."""
    prefix_upper = prefix.strip().upper()
    allowed_strs = (
        {f"{prefix_upper}-{int(i)}" for i in allowed_int_ids}
        if allowed_int_ids is not None
        else None
    )
    canonical, err = resolve_entity_id(
        raw_value,
        prefix_upper,
        allowed_ids=allowed_strs,
        allow_bare_int=allow_bare_int,
        characters=characters,
    )
    if canonical is None:
        return None, err
    return int(canonical.split("-", 1)[1]), None
