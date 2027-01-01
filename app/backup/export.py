"""Xuất chương hoặc toàn bộ sách ra định dạng TXT hoặc Markdown (MD)."""

import re
import sqlite3
import unicodedata

from app import storage
from app.style_check import split_text_parts

_VALID_EXPORT_FORMATS = ("txt", "md")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _slugify_book_title(title: str, book_id: int) -> str:
    nfd_text = unicodedata.normalize("NFD", title)
    no_marks = "".join(ch for ch in nfd_text if unicodedata.category(ch) != "Mn")
    replaced_d = no_marks.replace("đ", "d").replace("Đ", "d").lower()
    slug = _NON_ALNUM_RE.sub("_", replaced_d).strip("_")
    if len(slug) > 60:
        slug = slug[:60].rstrip("_")
    if not slug:
        return f"sach_{book_id}"
    return slug


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _get_current_chapter_content(connection: sqlite3.Connection, chapter: dict) -> str:
    ver_id = chapter.get("current_chapter_version_id")
    if ver_id is None:
        return ""
    ver = storage.get_chapter_version(connection, int(ver_id))
    if ver is None or not ver.get("content"):
        return ""
    return _normalize_newlines(str(ver["content"]))


def _format_single_chapter_block(number: int, title: str, content: str, heading_prefix: str = "") -> str:
    header = f"{heading_prefix}Chương {number}: {title}"
    return f"{header}\n\n{content}"


def _format_txt_content(content: str) -> str:
    """Dựng lại chữ xuất TXT từ split_text_parts: bỏ dấu quy ước nhưng giữ nguyên […] và khoảng ngoài phần."""
    if not content:
        return ""
    parts = split_text_parts(content)
    if not parts:
        return content
    chunks: list[str] = []
    cursor = 0
    for part in parts:
        start = int(part["start_offset"])
        end = int(part["end_offset"])
        if start > cursor:
            chunks.append(content[cursor:start])
        if part["text_part"] == "system_text":
            chunks.append(content[start:end])
        else:
            chunks.append(str(part["text"]))
        cursor = end
    if cursor < len(content):
        chunks.append(content[cursor:])
    return "".join(chunks)


def export_chapter(
    connection: sqlite3.Connection,
    chapter_id: int,
    export_format: str,
) -> tuple[str, str]:
    """Xuất một chương ra định dạng txt hoặc md, trả về (tên_file, nội_dung)."""
    if export_format not in _VALID_EXPORT_FORMATS:
        raise ValueError(f"Định dạng xuất không hợp lệ: '{export_format}' (chỉ hỗ trợ 'txt' hoặc 'md').")

    chapter = storage.get_chapter(connection, chapter_id)
    if chapter is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book = storage.get_book(connection, int(chapter["book_id"]))
    if book is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách chứa chương id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    book_slug = _slugify_book_title(str(book["title"]), int(book["id"]))
    number = int(chapter["number"])
    filename = f"{book_slug}_chuong_{number}.{export_format}"

    content = _get_current_chapter_content(connection, chapter)
    if export_format == "txt":
        content = _format_txt_content(content)
    prefix = "# " if export_format == "md" else ""
    block = _format_single_chapter_block(number, str(chapter["title"]), content, heading_prefix=prefix)
    final_text = block.rstrip("\n") + "\n"
    return filename, final_text


def export_book(
    connection: sqlite3.Connection,
    book_id: int,
    export_format: str,
) -> tuple[str, str]:
    """Xuất toàn bộ sách (bỏ chương đã xóa mềm, theo thứ tự number) ra txt hoặc md."""
    if export_format not in _VALID_EXPORT_FORMATS:
        raise ValueError(f"Định dạng xuất không hợp lệ: '{export_format}' (chỉ hỗ trợ 'txt' hoặc 'md').")

    book = storage.get_book(connection, book_id)
    if book is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    book_title = str(book["title"])
    book_slug = _slugify_book_title(book_title, int(book["id"]))
    filename = f"{book_slug}.{export_format}"

    chapters = storage.list_chapters(connection, book_id=book_id, include_deleted=False)

    book_header = f"# {book_title}" if export_format == "md" else book_title
    chap_prefix = "## " if export_format == "md" else ""

    parts: list[str] = [book_header]
    for chap in chapters:
        content = _get_current_chapter_content(connection, chap)
        if export_format == "txt":
            content = _format_txt_content(content)
        block = _format_single_chapter_block(
            int(chap["number"]),
            str(chap["title"]),
            content,
            heading_prefix=chap_prefix,
        ).rstrip("\n")
        parts.append(block)

    final_text = "\n\n".join(parts).rstrip("\n") + "\n"
    return filename, final_text
