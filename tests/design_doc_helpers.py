"""Đọc bản thiết kế nội bộ (thư mục `reference/`, không nằm trong Git) cho các phép so nguyên văn."""

from pathlib import Path

import pytest

_REFERENCE_DIR = Path(__file__).resolve().parent.parent / "reference"


def read_design_doc(file_name: str, *, folder: str = "bo_nao") -> str:
    """Trả chữ của bản thiết kế; máy không có bản ấy thì bỏ qua ca test đang chạy.

    Gọi sau khi đã kiểm xong mọi phần không cần bản thiết kế, để các phần đó luôn được chạy.
    """
    doc_path = _REFERENCE_DIR / folder / file_name
    if not doc_path.is_file():
        pytest.skip(
            f"Không có bản thiết kế nội bộ {file_name}: bỏ qua phép so nguyên văn, "
            "các phép kiểm khác của ca này đã đạt."
        )
    return doc_path.read_text(encoding="utf-8")
