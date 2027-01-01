"""Khóa chống bấm đúp cho các thao tác gọi AI (A3) và băm/lỗi đổi đầu vào giữa chừng (A1)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import hashlib
import json
import threading
from typing import Any
import unicodedata


ACTION_BUSY_MESSAGE = "Việc này đang chạy, đợi xong rồi bấm lại."
STALE_INPUT_RUN_MESSAGE = (
    "Dữ liệu dùng cho bước này đã đổi trong lúc AI chạy, nên kết quả không được lưu. "
    "Bấm Chạy tiếp để chạy lại."
)
STALE_INPUT_REFINE_MESSAGE = (
    "Dữ liệu dùng cho bước này đã đổi trong lúc AI chạy, nên kết quả không được lưu. "
    "Bấm Sửa văn để chạy lại."
)


class ActionInProgressError(RuntimeError):
    """Ném ra khi một thao tác gọi AI cùng loại trên cùng đối tượng đang chạy."""

    _error_code = "er_busy"


class StaleInputError(ValueError):
    """Ném ra khi dữ liệu đầu vào đã gửi AI bị đổi trước khi lưu kết quả."""


_ACTIVE_ACTIONS_LOCK = threading.Lock()
_ACTIVE_ACTIONS: set[tuple[str, int]] = set()


@contextmanager
def acquire_ai_action_lock(action: str, target_id: int) -> Iterator[None]:
    """Giữ chỗ không chờ cho một thao tác AI theo (loại thao tác, mã đối tượng); nhả luôn khi xong hoặc lỗi."""
    key = (str(action), int(target_id))
    with _ACTIVE_ACTIONS_LOCK:
        if key in _ACTIVE_ACTIONS:
            raise ActionInProgressError(ACTION_BUSY_MESSAGE)
        _ACTIVE_ACTIONS.add(key)
    try:
        yield
    finally:
        with _ACTIVE_ACTIONS_LOCK:
            _ACTIVE_ACTIONS.discard(key)


def compute_input_hash(payload: Any) -> str:
    """Tính mã băm SHA-256 ổn định của gói đầu vào đã chuẩn hóa NFC."""
    if isinstance(payload, str):
        raw_bytes = unicodedata.normalize("NFC", payload).encode("utf-8")
    else:
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        raw_bytes = unicodedata.normalize("NFC", serialized).encode("utf-8")
    return hashlib.sha256(raw_bytes).hexdigest()
