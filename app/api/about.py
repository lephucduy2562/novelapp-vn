"""Router API giới thiệu ứng dụng (/api/about)."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from app import APP_VERSION

router = APIRouter()

_NOTICE_PATH = Path(__file__).resolve().parent.parent.parent / "NOTICE.md"


@router.get("/api/about")
def about() -> dict[str, Any]:
    """Trả về phiên bản ứng dụng và nội dung NOTICE.md."""
    try:
        notice_text = _NOTICE_PATH.read_text(encoding="utf-8")
    except OSError:
        notice_text = ""
    return {
        "app_version": APP_VERSION,
        "notice_text": notice_text,
    }
