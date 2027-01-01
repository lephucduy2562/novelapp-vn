"""Cổng kết nối AI tương thích OpenAI."""

from app.ai_gateway.call_log import (
    cleanup_old_call_logs,
    is_call_log_enabled,
    start_call_log_session,
    write_call_log_entry,
)
from app.ai_gateway.client import (
    AIGatewayError,
    AIGatewayStoppedError,
    ChatResult,
    VALID_MAX_OUTPUT_TOKENS_SOURCES,
    VALID_WRITING_STEP_ERROR_KINDS,
    call_chat,
    call_embedding,
    check_connection,
    list_models,
)

__all__ = [
    "AIGatewayError",
    "AIGatewayStoppedError",
    "ChatResult",
    "VALID_MAX_OUTPUT_TOKENS_SOURCES",
    "VALID_WRITING_STEP_ERROR_KINDS",
    "call_chat",
    "call_embedding",
    "check_connection",
    "cleanup_old_call_logs",
    "is_call_log_enabled",
    "list_models",
    "start_call_log_session",
    "write_call_log_entry",
]
