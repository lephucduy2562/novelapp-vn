"""Nạp lời dặn có số phiên bản và ghép lời dặn cho từng vai trong quy trình viết."""

from pathlib import Path
import re
from typing import Any
import unicodedata

from app.preset import VALID_WRITING_STEP_ROLES
from app.world.character_card import load_character_card_schema

_PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
_MD_VERSION_RE = re.compile(r"version: ([1-9][0-9]*)")
_TOML_VERSION_RE = re.compile(r"version = ([1-9][0-9]*)")
_FIELD_NAME_PLACEHOLDER_RE = re.compile(r"\{ten_mang:([^}]*)\}")


def _join_quoted_labels(labels: list[str]) -> str:
    quoted = [f'"{label}"' for label in labels]
    if not quoted:
        return ""
    if len(quoted) == 1:
        return quoted[0]
    if len(quoted) == 2:
        return f"{quoted[0]} và {quoted[1]}"
    return f"{', '.join(quoted[:-1])} và {quoted[-1]}"


def format_card_field_placeholders(
    text: str,
    schema: dict[str, Any] | None = None,
) -> str:
    """Điền {ten_mang:<khóa>}, {cac_mang_luon_gui} và {cac_mang_diem_nhin} theo character_card.toml."""
    from app.api import _tag_error

    if not isinstance(text, str):
        raise _tag_error(ValueError("Nội dung lời dặn phải là chuỗi."), "er_app_file_broken")
    resolved_schema = schema if schema is not None else load_character_card_schema()
    fields = resolved_schema.get("fields") or []
    fields_by_key = {str(field["key"]): field for field in fields}

    def _replace_field_name(match: re.Match[str]) -> str:
        field_key = unicodedata.normalize("NFC", match.group(1)).strip()
        field_meta = fields_by_key.get(field_key)
        if field_meta is None:
            raise _tag_error(
                ValueError(
                    f"Khóa mảng hồ sơ không tồn tại trong cấu hình: '{field_key}'."
                ),
                "er_app_file_broken",
            )
        return str(field_meta["label"])

    result = _FIELD_NAME_PLACEHOLDER_RE.sub(_replace_field_name, text)
    if "{cac_mang_luon_gui}" in result:
        always_labels = [
            str(field["label"])
            for field in fields
            if field.get("send_mode") == "always"
        ]
        result = result.replace("{cac_mang_luon_gui}", _join_quoted_labels(always_labels))
    if "{cac_mang_diem_nhin}" in result:
        pov_labels = [
            str(field["label"])
            for field in fields
            if field.get("send_mode") == "pov_only"
        ]
        result = result.replace("{cac_mang_diem_nhin}", _join_quoted_labels(pov_labels))
    return unicodedata.normalize("NFC", result)


def load_prompt_file(file_name: str) -> tuple[str, int]:
    """Đọc một file lời dặn (.md hoặc .toml) từ thư mục lời dặn, trả về (nội_dung, số_phiên_bản)."""
    from app.api import _tag_error

    if (
        not isinstance(file_name, str)
        or not file_name
        or "/" in file_name
        or "\\" in file_name
        or file_name.startswith(".")
        or not (file_name.endswith(".md") or file_name.endswith(".toml"))
    ):
        raise _tag_error(ValueError(f"Tên file lời dặn không hợp lệ: '{file_name}'."), "er_app_file_broken")

    file_path = _PROMPTS_DIR / file_name
    if not file_path.is_file():
        raise _tag_error(ValueError(f"Không tìm thấy file lời dặn: '{file_name}'."), "er_app_file_broken")

    raw_text = file_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not raw_text:
        raise _tag_error(
            ValueError(f"Dòng đầu file lời dặn '{file_name}' phải ghi số phiên bản."),
            "er_app_file_broken",
        )

    parts = raw_text.split("\n", 1)
    first_line = parts[0]
    body = parts[1] if len(parts) > 1 else ""

    pattern = _MD_VERSION_RE if file_name.endswith(".md") else _TOML_VERSION_RE
    match = pattern.fullmatch(first_line)
    if match is None:
        raise _tag_error(
            ValueError(f"Dòng đầu file lời dặn '{file_name}' phải ghi số phiên bản."),
            "er_app_file_broken",
        )

    version = int(match.group(1))
    content = unicodedata.normalize("NFC", body.lstrip("\n").rstrip())
    return content, version


def build_role_prompt(
    role: str,
    blocks: list[str],
    preset: dict[str, Any],
) -> str:
    """Ghép danh sách khối lời dặn theo thứ tự, chèn lời dặn bổ sung và ghi chú tùy chỉnh sau khối đầu."""
    if not isinstance(role, str) or role not in VALID_WRITING_STEP_ROLES:
        raise ValueError(f"Vai không hợp lệ: '{role}'.")

    if (
        not isinstance(blocks, list)
        or len(blocks) == 0
        or any(not isinstance(block, str) for block in blocks)
    ):
        from app.api import _tag_error

        raise _tag_error(ValueError("Danh sách khối lời dặn không hợp lệ."), "er_app_file_broken")

    head_block = blocks[0]
    if (
        "{ten_mang:" in head_block
        or "{cac_mang_luon_gui}" in head_block
        or "{cac_mang_diem_nhin}" in head_block
    ):
        head_block = format_card_field_placeholders(head_block)

    extra_prompts = preset.get("extra_role_prompts")
    extra_role = extra_prompts.get(role, "") if isinstance(extra_prompts, dict) else ""
    custom_notes = preset.get("custom_notes", "")

    ordered_blocks: list[str] = [head_block]
    if isinstance(extra_role, str):
        ordered_blocks.append(extra_role)
    if isinstance(custom_notes, str):
        ordered_blocks.append(custom_notes)
    ordered_blocks.extend(blocks[1:])

    cleaned = [block.strip() for block in ordered_blocks if block.strip()]
    return unicodedata.normalize("NFC", "\n\n".join(cleaned))


def list_role_prompts() -> dict[str, dict[str, Any]]:
    """Liệt kê các lời dặn vai (<vai>.md) hiện có trong thư mục lời dặn theo thứ tự tên vai."""
    prompts_dir = _PROMPTS_DIR
    result: dict[str, dict[str, Any]] = {}
    for role in sorted(VALID_WRITING_STEP_ROLES):
        file_name = f"{role}.md"
        if (prompts_dir / file_name).is_file():
            content, version = load_prompt_file(file_name)
            result[role] = {"text": content, "version": version}
    return result
