"""Nhật ký file JSON-dòng (JSONL) cho từng lần gọi AI thật và dọn file cũ."""

from datetime import datetime
import json
import logging
from pathlib import Path
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_LOG_FILE_PREFIX = "ai_calls_"
_LOG_FILE_SUFFIX = ".jsonl"
_DEFAULT_RETENTION_DAYS = 14
_SECONDS_PER_DAY = 86400

_ALLOWED_LOG_FIELDS: tuple[str, ...] = (
    "timestamp",
    "writing_step_id",
    "writing_run_id",
    "chapter_id",
    "role",
    "model",
    "attempt_index",
    "estimated_input_tokens",
    "input_tokens",
    "output_tokens",
    "reasoning_tokens",
    "first_token_ms",
    "elapsed_ms",
    "finish_reason",
    "error_kind",
    "max_output_tokens_sent",
    "max_output_tokens_source",
)

_CALL_LOG_LOCK = threading.Lock()
_ACTIVE_LOG_FILE: Path | None = None
_ACTIVE_LOG_DIR: Path | None = None
_SESSION_ENABLED: bool = True


def _default_log_dir() -> Path:
    """Trả về thư mục mặc định lưu file nhật ký gọi AI (data/logs/)."""
    return _REPO_ROOT / "data" / "logs"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _reset_call_log_session() -> None:
    """Đưa trạng thái phiên nhật ký về mặc định (dùng trong kiểm thử)."""
    global _ACTIVE_LOG_FILE, _ACTIVE_LOG_DIR, _SESSION_ENABLED
    with _CALL_LOG_LOCK:
        _ACTIVE_LOG_FILE = None
        _ACTIVE_LOG_DIR = None
        _SESSION_ENABLED = True


def is_call_log_enabled(config: dict[str, Any] | None) -> bool:
    """Kiểm tra khóa cấu hình logging.ai_call_log_enabled (mặc định bật)."""
    if not isinstance(config, dict):
        return True
    logging_cfg = config.get("logging")
    if not isinstance(logging_cfg, dict):
        return True
    val = logging_cfg.get("ai_call_log_enabled")
    if isinstance(val, bool):
        return val
    return True


def _allocate_log_file_path(target_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = target_dir / f"{_LOG_FILE_PREFIX}{stamp}{_LOG_FILE_SUFFIX}"
    if not candidate.exists():
        return candidate
    suffix = 1
    while True:
        alt = target_dir / f"{_LOG_FILE_PREFIX}{stamp}_{suffix}{_LOG_FILE_SUFFIX}"
        if not alt.exists():
            return alt
        suffix += 1


def cleanup_old_call_logs(
    log_dir: Path | str | None = None,
    retention_days: int = _DEFAULT_RETENTION_DAYS,
    now: float | None = None,
) -> int:
    """Xóa các file nhật ký gọi AI cũ hơn retention_days ngày; trả số file đã xóa."""
    target_dir = _default_log_dir() if log_dir is None else Path(log_dir)
    if not target_dir.exists() or not target_dir.is_dir():
        return 0

    cutoff_seconds = max(0, int(retention_days)) * _SECONDS_PER_DAY
    now_ts = time.time() if now is None else float(now)
    removed = 0
    try:
        entries = list(target_dir.iterdir())
    except OSError as exc:
        logger.warning("Không đọc được thư mục nhật ký gọi AI %s: %s", target_dir, exc)
        return 0

    for entry in entries:
        if not entry.is_file():
            continue
        name = entry.name
        if not (name.startswith(_LOG_FILE_PREFIX) and name.endswith(_LOG_FILE_SUFFIX)):
            continue
        try:
            age_s = now_ts - entry.stat().st_mtime
            if age_s > cutoff_seconds:
                entry.unlink()
                removed += 1
        except OSError as exc:
            logger.warning("Không xóa được file nhật ký cũ %s: %s", entry, exc)
    return removed


def start_call_log_session(
    log_dir: Path | str | None = None,
    enabled: bool = True,
    retention_days: int = _DEFAULT_RETENTION_DAYS,
) -> Path | None:
    """Dọn file nhật ký cũ và mở file JSON-dòng mới cho phiên máy chủ nếu đang bật."""
    global _ACTIVE_LOG_FILE, _ACTIVE_LOG_DIR, _SESSION_ENABLED
    target_dir = _default_log_dir() if log_dir is None else Path(log_dir)
    try:
        cleanup_old_call_logs(target_dir, retention_days=retention_days)
    except Exception as exc:
        logger.warning("Lỗi khi dọn nhật ký gọi AI cũ: %s", exc)

    with _CALL_LOG_LOCK:
        _SESSION_ENABLED = bool(enabled)
        _ACTIVE_LOG_DIR = target_dir
        if not _SESSION_ENABLED:
            _ACTIVE_LOG_FILE = None
            return None
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            log_path = _allocate_log_file_path(target_dir)
            log_path.touch(exist_ok=True)
            _ACTIVE_LOG_FILE = log_path
            return log_path
        except Exception as exc:
            logger.warning("Không tạo được file nhật ký gọi AI mới: %s", exc)
            _ACTIVE_LOG_FILE = None
            return None


def write_call_log_entry(
    record: dict[str, Any],
    config: dict[str, Any] | None = None,
    log_dir: Path | str | None = None,
) -> Path | None:
    """Ghi một dòng JSON chẩn đoán vào file nhật ký; lỗi ghi chỉ cảnh báo, không ném."""
    if not is_call_log_enabled(config):
        return None

    target_dir = _default_log_dir() if log_dir is None else Path(log_dir)
    payload: dict[str, Any] = {
        field: record.get(field) for field in _ALLOWED_LOG_FIELDS
    }
    if not payload.get("timestamp"):
        payload["timestamp"] = _now_iso()

    with _CALL_LOG_LOCK:
        if config is None and not _SESSION_ENABLED:
            return None
        try:
            if _ACTIVE_LOG_FILE is not None and _ACTIVE_LOG_DIR == target_dir:
                log_path = _ACTIVE_LOG_FILE
            else:
                target_dir.mkdir(parents=True, exist_ok=True)
                log_path = _allocate_log_file_path(target_dir)
                globals()["_ACTIVE_LOG_FILE"] = log_path
                globals()["_ACTIVE_LOG_DIR"] = target_dir

            line = json.dumps(payload, ensure_ascii=False) + "\n"
            with open(log_path, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(line)
            return log_path
        except Exception as exc:
            logger.warning("Không ghi được nhật ký file gọi AI: %s", exc)
            return None
