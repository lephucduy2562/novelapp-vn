"""Module triển khai Cổng AI hỗ trợ giao thức tương thích OpenAI."""

import copy
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import json
import math
import queue
import threading
import time
from typing import Any, Callable

import httpx

from app.config import load_config

_THINK_OPEN_TAG = "<think>"
_THINK_CLOSE_TAG = "</think>"
_GATEWAY_CUT_STATUS_CODES = frozenset({504, 520, 522, 524})
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503})
_RETRY_BACKOFF_S = 1.0
_MAX_RETRY_AFTER_S = 60.0
_STOP_POLL_INTERVAL_S = 0.2

VALID_MAX_OUTPUT_TOKENS_SOURCES: frozenset[str] = frozenset({"role", "model"})
VALID_WRITING_STEP_ERROR_KINDS: frozenset[str] = frozenset(
    {
        "gateway_cut",
        "first_token_timeout",
        "stream_gap_timeout",
        "network_error",
        "rate_limited",
        "server_error",
        "auth_error",
        "request_error",
        "stopped",
        "empty_response",
        "truncated_output",
        "invalid_json",
        "gate_failed",
    }
)


class AIGatewayError(Exception):
    """Ném ra khi gọi dịch vụ AI thất bại hoặc gặp lỗi."""

    def __init__(
        self,
        message: str = "",
        partial_text: str = "",
        *,
        error_kind: str | None = None,
        first_token_ms: int | None = None,
    ) -> None:
        super().__init__(message)
        self.partial_text = partial_text
        self.error_kind = error_kind
        self.first_token_ms = first_token_ms


class AIGatewayStoppedError(AIGatewayError):
    """Ném ra khi lượt viết bị dừng theo yêu cầu của tác giả."""

    def __init__(
        self,
        message: str = "Đã dừng theo yêu cầu.",
        partial_text: str = "",
        *,
        first_token_ms: int | None = None,
    ) -> None:
        super().__init__(
            message,
            partial_text=partial_text,
            error_kind="stopped",
            first_token_ms=first_token_ms,
        )


class _RetryableHTTPError(Exception):
    """Lỗi HTTP tạm thời có thể thử lại theo quy tắc nhóm 1.3 (b)."""

    def __init__(self, status_code: int, retry_after_s: float | None = None) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        self.retry_after_s = retry_after_s


def _make_gateway_error(
    message: str,
    partial_text: str = "",
    *,
    no_retry: bool = False,
    error_kind: str | None = None,
    first_token_ms: int | None = None,
) -> AIGatewayError:
    err = AIGatewayError(
        message,
        partial_text=partial_text,
        error_kind=error_kind,
        first_token_ms=first_token_ms,
    )
    err._no_retry = no_retry  # type: ignore[attr-defined]
    return err


class _ThinkFilter:
    """Lọc thẻ <think>...</think> từng mảnh stream, xử lý thẻ cắt đôi và thẻ mở chưa đóng."""

    def __init__(self) -> None:
        self._in_think = False
        self._pending = ""

    def _feed(self, chunk: str) -> str:
        if not chunk:
            return ""
        buf = self._pending + chunk
        self._pending = ""
        out: list[str] = []
        i = 0
        n = len(buf)
        while i < n:
            if not self._in_think:
                idx = buf.find("<", i)
                if idx == -1:
                    out.append(buf[i:])
                    break
                if idx > i:
                    out.append(buf[i:idx])
                rem = buf[idx:]
                if rem.startswith(_THINK_OPEN_TAG):
                    self._in_think = True
                    i = idx + len(_THINK_OPEN_TAG)
                elif _THINK_OPEN_TAG.startswith(rem):
                    self._pending = rem
                    break
                else:
                    out.append("<")
                    i = idx + 1
            else:
                idx = buf.find("<", i)
                if idx == -1:
                    break
                rem = buf[idx:]
                if rem.startswith(_THINK_CLOSE_TAG):
                    self._in_think = False
                    i = idx + len(_THINK_CLOSE_TAG)
                elif _THINK_CLOSE_TAG.startswith(rem):
                    self._pending = rem
                    break
                else:
                    i = idx + 1
        return "".join(out)

    def _flush(self) -> str:
        if self._in_think:
            self._pending = ""
            return ""
        tail = self._pending
        self._pending = ""
        return tail


def _filter_think_full_text(text: str) -> str:
    flt = _ThinkFilter()
    return flt._feed(text) + flt._flush()


@dataclass
class ChatResult:
    """Kết quả trả về từ cuộc gọi chat AI."""
    text: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    finish_reason: str | None
    truncated: bool
    elapsed_ms: float
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None
    first_token_ms: int | None = None


def _extract_usage_int(obj: Any, key: str) -> int | None:
    if not isinstance(obj, dict):
        return None
    value = obj.get(key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _extract_usage_detail_int(
    usage: Any,
    section_key: str,
    field_key: str,
) -> int | None:
    """Đọc số nguyên (không phải bool) từ usage[section_key][field_key]; thiếu hoặc sai kiểu -> None."""
    if not isinstance(usage, dict):
        return None
    section = usage.get(section_key)
    if not isinstance(section, dict):
        return None
    value = section.get(field_key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _merge_usage_into(acc: dict[str, int | None], usage: Any) -> None:
    """Gộp thống kê token từ một đối tượng usage vào acc, không làm mất số đã nhận ở mảnh trước."""
    if not isinstance(usage, dict) or not usage:
        return

    in_val = _extract_usage_int(usage, "prompt_tokens")
    if in_val is None:
        in_val = _extract_usage_int(usage, "input_tokens")
    if in_val is not None:
        acc["input_tokens"] = in_val

    out_val = _extract_usage_int(usage, "completion_tokens")
    if out_val is None:
        out_val = _extract_usage_int(usage, "output_tokens")
    if out_val is not None:
        acc["output_tokens"] = out_val

    cached_val = _extract_usage_detail_int(usage, "prompt_tokens_details", "cached_tokens")
    if cached_val is None:
        cached_val = _extract_usage_detail_int(usage, "input_tokens_details", "cached_tokens")
    if cached_val is None:
        cached_val = _extract_usage_int(usage, "cached_tokens")
    if cached_val is not None:
        cur_cached = acc["cached_input_tokens"]
        if cur_cached is None or cur_cached <= 0 or cached_val > 0:
            acc["cached_input_tokens"] = cached_val

    reason_val = _extract_usage_detail_int(usage, "completion_tokens_details", "reasoning_tokens")
    if reason_val is None:
        reason_val = _extract_usage_detail_int(usage, "output_tokens_details", "reasoning_tokens")
    if reason_val is None:
        reason_val = _extract_usage_int(usage, "reasoning_tokens")
    if reason_val is None:
        reason_val = _extract_usage_int(usage, "thoughts_token_count")
    if reason_val is None:
        reason_val = _extract_usage_int(usage, "thinking_tokens")
    if reason_val is not None:
        cur_reason = acc["reasoning_tokens"]
        if cur_reason is None or cur_reason <= 0 or reason_val > 0:
            acc["reasoning_tokens"] = reason_val


def _require_model_max_output_tokens(model_name: str, model_info: dict[str, Any]) -> int:
    """Đọc max_output_tokens bắt buộc của model; thiếu hoặc sai thì báo lỗi rõ."""
    raw = model_info.get("max_output_tokens")
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        from app.api import _tag_error

        raise _tag_error(
            _make_gateway_error(
                f"Model '{model_name}' thiếu hoặc có 'max_output_tokens' không hợp lệ.",
                no_retry=True,
                error_kind="request_error",
            ),
            "er_model_bad_config",
            {"model": model_name},
        )
    return raw


def _find_model_info(model_name: str, config: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Tìm thông tin cấu hình của model và nhà cung cấp tương ứng.

    Trả về: (model_info, provider_info)
    """
    model_info = None
    for m in config.get("model", []):
        if m.get("name") == model_name:
            model_info = m
            break

    if not model_info:
        from app.api import _tag_error

        raise _tag_error(
            AIGatewayError(f"Không tìm thấy cấu hình cho model '{model_name}'"),
            "er_model_missing",
            {"model": model_name},
        )

    provider_name = model_info.get("provider")
    provider_info = None
    for provider in config.get("provider", []):
        if provider.get("name") == provider_name:
            provider_info = provider
            break

    if not provider_info:
        from app.api import _tag_error

        raise _tag_error(
            AIGatewayError(
                f"Không tìm thấy nhà cung cấp '{provider_name}' cho model '{model_name}'"
            ),
            "er_model_missing",
            {"model": str(provider_name or model_name)},
        )

    return model_info, provider_info


def _redact_key(text: str, api_key: str) -> str:
    """Loại bỏ khóa API khỏi văn bản lỗi nếu xuất hiện."""
    if api_key and api_key in text:
        return text.replace(api_key, "***")
    return text


def _format_timeout_seconds(seconds: float) -> str:
    """Định dạng số giây ngắn gọn cho thông báo quá hạn."""
    if seconds == int(seconds):
        return str(int(seconds))
    return f"{seconds:g}"


def _format_elapsed_seconds(seconds: float) -> str:
    """Định dạng thời gian đã chạy (giây) gọn dễ đọc."""
    return f"{max(0.0, seconds):.1f}"


def _parse_retry_after_seconds(response: httpx.Response) -> float | None:
    """Đọc header Retry-After (số giây hoặc ngày HTTP) trả về số giây chờ, hoặc None."""
    raw = response.headers.get("retry-after")
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    try:
        val = float(text)
    except ValueError:
        try:
            dt = parsedate_to_datetime(text)
            return max(0.0, dt.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError):
            return None
    if math.isnan(val) or math.isinf(val):
        return None
    return max(0.0, val)


def _estimate_input_tokens(messages: list[dict[str, Any]]) -> int:
    """Ước số token đầu vào = tổng ký tự content chia 2,5 làm tròn lên."""
    total_chars = 0
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if isinstance(content, str):
            total_chars += len(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    total_chars += len(part["text"])
    return (total_chars * 2 + 4) // 5


def _check_context_window(
    model_name: str,
    model_info: dict[str, Any],
    messages: list[dict[str, Any]],
    params: dict[str, Any] | None,
) -> None:
    """Kiểm gói gửi + max_output_tokens có vượt cửa sổ ngữ cảnh của model không."""
    raw_max_out = None
    if isinstance(params, dict):
        raw_max_out = params.get("max_tokens")
    if isinstance(raw_max_out, int) and not isinstance(raw_max_out, bool) and raw_max_out > 0:
        max_output_tokens = raw_max_out
    else:
        max_output_tokens = _require_model_max_output_tokens(model_name, model_info)

    window = model_info.get("context_window_tokens")
    if window is None or isinstance(window, bool) or not isinstance(window, int) or window <= 0:
        return

    est_input = _estimate_input_tokens(messages)
    est_total = est_input + max_output_tokens
    if est_total > window:
        from app.api import _tag_error

        raise _tag_error(
            _make_gateway_error(
                f"Gói gửi cho model '{model_name}' ước khoảng {est_total} token "
                f"(đầu vào ~{est_input}, đầu ra tối đa {max_output_tokens}), "
                f"vượt cửa sổ ngữ cảnh {window} token. "
                "Chưa gửi yêu cầu; hãy chọn model có cửa sổ ngữ cảnh lớn hơn.",
                no_retry=True,
                error_kind="request_error",
            ),
            "er_ctx_window",
            {"model": model_name, "k": est_total, "window": window},
        )


def _format_gateway_cut_message(
    reason: str,
    elapsed_s: float,
    received_chars: int,
) -> str:
    return (
        f"{reason} Đã chạy {_format_elapsed_seconds(elapsed_s)} giây, "
        f"đã nhận {received_chars} ký tự; chưa gọi lại; bấm Chạy tiếp để thử lại."
    )


def _chat_once(
    model_name: str,
    model_info: dict[str, Any],
    provider_info: dict[str, Any],
    messages: list[dict[str, Any]],
    stream: bool,
    params: dict[str, Any] | None,
    on_chunk: Callable[[str], None] | None,
    client_timeout: httpx.Timeout,
    transport: httpx.BaseTransport | None,
    first_token_timeout_s: float = 120.0,
    stream_gap_timeout_s: float = 60.0,
    stop_event: threading.Event | None = None,
) -> ChatResult:
    """Thực hiện một lượt gọi chat (stream hoặc non-stream) tới nhà cung cấp."""
    if stop_event is not None and stop_event.is_set():
        raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")

    base_url = provider_info.get("base_url", "").rstrip("/")
    url = f"{base_url}/chat/completions"
    api_key = provider_info.get("api_key", "").strip()

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    raw_param_max = params.get("max_tokens") if isinstance(params, dict) else None
    if isinstance(raw_param_max, int) and not isinstance(raw_param_max, bool) and raw_param_max > 0:
        max_tokens = raw_param_max
    else:
        max_tokens = _require_model_max_output_tokens(model_name, model_info)

    payload: dict[str, Any] = {
        "model": model_name,
        "messages": messages,
        "max_tokens": max_tokens,
        "stream": stream,
    }
    if params:
        payload.update(params)

    started_at = time.perf_counter()

    with httpx.Client(timeout=client_timeout, transport=transport) as client:
        if stream:
            item_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
            reader_stop = threading.Event()
            active_response: list[httpx.Response | None] = [None]

            def _read_stream() -> None:
                meta_fr: str | None = None
                usage_acc: dict[str, int | None] = {
                    "input_tokens": None,
                    "output_tokens": None,
                    "cached_input_tokens": None,
                    "reasoning_tokens": None,
                }
                try:
                    with client.stream("POST", url, headers=headers, json=payload) as response:
                        active_response[0] = response
                        if reader_stop.is_set():
                            return

                        status_code = response.status_code
                        if status_code in (401, 403):
                            item_queue.put(("http_auth_error", status_code))
                            return
                        if status_code in _GATEWAY_CUT_STATUS_CODES:
                            item_queue.put(("http_gateway_cut", status_code))
                            return
                        if status_code in _RETRYABLE_STATUS_CODES:
                            item_queue.put(
                                (
                                    "http_retryable",
                                    (status_code, _parse_retry_after_seconds(response)),
                                )
                            )
                            return
                        if status_code != 200:
                            error_message = _redact_key(
                                response.read().decode(errors="replace"), api_key
                            )
                            item_queue.put(("http_other_error", (status_code, error_message)))
                            return

                        item_queue.put(("response_ok", None))

                        content_type = response.headers.get("content-type", "").lower()
                        if "application/json" in content_type:
                            raw_body = response.read().decode(errors="replace")
                            item_queue.put(("json_body", json.loads(raw_body)))
                            return

                        for raw_line_item in response.iter_lines():
                            if reader_stop.is_set():
                                return
                            if not raw_line_item:
                                continue
                            line = raw_line_item.strip()
                            if not line.startswith("data:"):
                                continue
                            raw_line = line[5:].strip()
                            if raw_line == "[DONE]":
                                break
                            try:
                                line_json = json.loads(raw_line)
                            except json.JSONDecodeError:
                                continue

                            choices = line_json.get("choices", [])
                            if choices:
                                choice = choices[0]
                                delta = choice.get("delta", {})
                                chunk_text = delta.get("content")
                                if chunk_text:
                                    item_queue.put(("chunk", (chunk_text, time.perf_counter())))
                                fr = choice.get("finish_reason")
                                if fr:
                                    meta_fr = fr
                                choice_usage = choice.get("usage")
                                if choice_usage:
                                    _merge_usage_into(usage_acc, choice_usage)

                            usage = line_json.get("usage")
                            if usage:
                                _merge_usage_into(usage_acc, usage)

                        item_queue.put(
                            (
                                "done",
                                (
                                    meta_fr,
                                    usage_acc["input_tokens"],
                                    usage_acc["output_tokens"],
                                    usage_acc["cached_input_tokens"],
                                    usage_acc["reasoning_tokens"],
                                ),
                            )
                        )
                except BaseException as exc:
                    if not reader_stop.is_set():
                        item_queue.put(("error", exc))

            reader = threading.Thread(
                target=_read_stream,
                name="ai-gateway-stream-reader",
                daemon=True,
            )
            reader.start()

            think_filter = _ThinkFilter()
            visible_chunks: list[str] = []
            received_response = False
            received_any_chunk = False
            first_token_ms: int | None = None
            last_activity = started_at
            finish_reason: str | None = None
            input_tokens: int | None = None
            output_tokens: int | None = None
            cached_input_tokens: int | None = None
            reasoning_tokens: int | None = None

            try:
                while True:
                    if stop_event is not None and stop_event.is_set():
                        raise AIGatewayStoppedError(
                            "Đã dừng theo yêu cầu.",
                            partial_text="".join(visible_chunks),
                            first_token_ms=first_token_ms,
                        )

                    wait_limit = (
                        stream_gap_timeout_s
                        if received_any_chunk
                        else first_token_timeout_s
                    )
                    now = time.perf_counter()
                    remaining = wait_limit - (now - last_activity)
                    if remaining <= 0:
                        partial = "".join(visible_chunks)
                        elapsed_s = now - started_at
                        if received_any_chunk:
                            reason = (
                                f"AI ngừng gửi chữ quá "
                                f"{_format_timeout_seconds(stream_gap_timeout_s)} giây."
                            )
                            timeout_kind = "stream_gap_timeout"
                        else:
                            reason = (
                                f"Chờ AI trả lời quá lâu "
                                f"({_format_timeout_seconds(first_token_timeout_s)} giây) "
                                "chưa nhận được chữ đầu."
                            )
                            timeout_kind = "first_token_timeout"
                        raise _make_gateway_error(
                            _format_gateway_cut_message(reason, elapsed_s, len(partial)),
                            partial_text=partial,
                            no_retry=True,
                            error_kind=timeout_kind,
                            first_token_ms=first_token_ms,
                        )

                    poll_slice = min(remaining, _STOP_POLL_INTERVAL_S)
                    try:
                        kind, payload_item = item_queue.get(timeout=poll_slice)
                    except queue.Empty:
                        continue

                    if kind == "response_ok":
                        received_response = True
                    elif kind == "chunk":
                        chunk_str, chunk_ts = payload_item
                        if not received_any_chunk:
                            received_any_chunk = True
                            first_token_ms = max(0, round((chunk_ts - started_at) * 1000))
                        last_activity = time.perf_counter()
                        filtered = think_filter._feed(str(chunk_str))
                        if filtered:
                            visible_chunks.append(filtered)
                            if on_chunk:
                                on_chunk(filtered)
                    elif kind == "done":
                        tail = think_filter._flush()
                        if tail:
                            visible_chunks.append(tail)
                            if on_chunk:
                                on_chunk(tail)
                        (
                            finish_reason,
                            input_tokens,
                            output_tokens,
                            cached_input_tokens,
                            reasoning_tokens,
                        ) = payload_item
                        break
                    elif kind == "json_body":
                        line_json = payload_item
                        choices = line_json.get("choices", [])
                        if not choices:
                            raise _make_gateway_error(
                                "Nhà cung cấp không trả về lựa chọn câu trả lời (choices)",
                                no_retry=True,
                                error_kind="request_error",
                            )
                        choice = choices[0]
                        message = choice.get("message", {})
                        raw_text = str(message.get("content") or "")
                        if raw_text:
                            first_token_ms = max(
                                0, round((time.perf_counter() - started_at) * 1000)
                            )
                        filtered_full = think_filter._feed(raw_text) + think_filter._flush()
                        if filtered_full:
                            visible_chunks.append(filtered_full)
                            if on_chunk:
                                on_chunk(filtered_full)
                        finish_reason = choice.get("finish_reason")
                        usage_acc = {
                            "input_tokens": None,
                            "output_tokens": None,
                            "cached_input_tokens": None,
                            "reasoning_tokens": None,
                        }
                        _merge_usage_into(usage_acc, choice.get("usage"))
                        _merge_usage_into(usage_acc, line_json.get("usage"))
                        input_tokens = usage_acc["input_tokens"]
                        output_tokens = usage_acc["output_tokens"]
                        cached_input_tokens = usage_acc["cached_input_tokens"]
                        reasoning_tokens = usage_acc["reasoning_tokens"]
                        break
                    elif kind == "http_auth_error":
                        raise _make_gateway_error(
                            "Khóa API không đúng hoặc đã hết hạn",
                            no_retry=True,
                            error_kind="auth_error",
                        )
                    elif kind == "http_gateway_cut":
                        code = int(payload_item)
                        elapsed_s = time.perf_counter() - started_at
                        raise _make_gateway_error(
                            _format_gateway_cut_message(
                                f"Cổng AI cắt kết nối (mã {code}).", elapsed_s, 0
                            ),
                            no_retry=True,
                            error_kind="gateway_cut",
                        )
                    elif kind == "http_retryable":
                        code, retry_after_s = payload_item
                        raise _RetryableHTTPError(int(code), retry_after_s)
                    elif kind == "http_other_error":
                        code, error_message = payload_item
                        err_kind = "server_error" if 500 <= int(code) < 600 else "request_error"
                        raise _make_gateway_error(
                            f"Nhà cung cấp trả về lỗi ({code}): {error_message}",
                            no_retry=True,
                            error_kind=err_kind,
                        )
                    elif kind == "error":
                        exc = payload_item
                        partial = "".join(visible_chunks)
                        elapsed_s = time.perf_counter() - started_at
                        if received_any_chunk:
                            if isinstance(exc, AIGatewayError):
                                raise _make_gateway_error(
                                    str(exc),
                                    partial_text=partial,
                                    no_retry=True,
                                    error_kind=exc.error_kind or "gateway_cut",
                                    first_token_ms=first_token_ms,
                                ) from exc
                            if isinstance(exc, httpx.TimeoutException):
                                reason = (
                                    f"AI ngừng gửi chữ quá "
                                    f"{_format_timeout_seconds(stream_gap_timeout_s)} giây."
                                )
                                raise _make_gateway_error(
                                    _format_gateway_cut_message(reason, elapsed_s, len(partial)),
                                    partial_text=partial,
                                    no_retry=True,
                                    error_kind="stream_gap_timeout",
                                    first_token_ms=first_token_ms,
                                ) from exc
                            msg = _redact_key(str(exc), api_key)
                            raise _make_gateway_error(
                                _format_gateway_cut_message(
                                    f"Cổng AI cắt kết nối giữa chừng ({msg}).",
                                    elapsed_s,
                                    len(partial),
                                ),
                                partial_text=partial,
                                no_retry=True,
                                error_kind="gateway_cut",
                                first_token_ms=first_token_ms,
                            ) from exc

                        if received_response:
                            if isinstance(exc, AIGatewayError):
                                raise _make_gateway_error(
                                    str(exc),
                                    partial_text="",
                                    no_retry=True,
                                    error_kind=exc.error_kind or "gateway_cut",
                                ) from exc
                            if isinstance(exc, httpx.TimeoutException):
                                reason = (
                                    f"Chờ AI trả lời quá lâu "
                                    f"({_format_timeout_seconds(first_token_timeout_s)} giây) "
                                    "chưa nhận được chữ đầu."
                                )
                                raise _make_gateway_error(
                                    _format_gateway_cut_message(reason, elapsed_s, 0),
                                    partial_text="",
                                    no_retry=True,
                                    error_kind="first_token_timeout",
                                ) from exc
                            msg = _redact_key(str(exc), api_key).strip()
                            reason = (
                                f"Cổng AI cắt kết nối khi chưa nhận được chữ nào ({msg})."
                                if msg
                                else "Cổng AI cắt kết nối khi chưa nhận được chữ nào."
                            )
                            raise _make_gateway_error(
                                _format_gateway_cut_message(reason, elapsed_s, 0),
                                partial_text="",
                                no_retry=True,
                                error_kind="gateway_cut",
                            ) from exc

                        if isinstance(exc, httpx.TimeoutException):
                            reason = (
                                f"Chờ AI trả lời quá lâu "
                                f"({_format_timeout_seconds(first_token_timeout_s)} giây) "
                                "chưa nhận được chữ đầu."
                            )
                            raise _make_gateway_error(
                                _format_gateway_cut_message(reason, elapsed_s, 0),
                                no_retry=True,
                                error_kind="first_token_timeout",
                            ) from exc
                        raise exc
            finally:
                reader_stop.set()
                resp_obj = active_response[0]
                if resp_obj is not None:
                    try:
                        resp_obj.close()
                    except Exception:
                        pass
                reader.join(timeout=0.05)
                if reader.is_alive():
                    try:
                        client.close()
                    except Exception:
                        pass
                    reader.join(timeout=1.5)

            elapsed_ms = (time.perf_counter() - started_at) * 1000
            full_text = "".join(visible_chunks)
            truncated = (finish_reason == "length")
            return ChatResult(
                text=full_text,
                model=model_name,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                finish_reason=finish_reason,
                truncated=truncated,
                elapsed_ms=elapsed_ms,
                cached_input_tokens=cached_input_tokens,
                reasoning_tokens=reasoning_tokens,
                first_token_ms=first_token_ms,
            )
        else:
            if stop_event is not None:
                item_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
                reader_stop = threading.Event()
                active_response: list[httpx.Response | None] = [None]

                def _read_non_stream() -> None:
                    try:
                        with client.stream("POST", url, headers=headers, json=payload) as response:
                            active_response[0] = response
                            if reader_stop.is_set():
                                return
                            status_code = response.status_code
                            if status_code in (401, 403):
                                item_queue.put(("http_auth_error", status_code))
                                return
                            if status_code in _GATEWAY_CUT_STATUS_CODES:
                                item_queue.put(("http_gateway_cut", status_code))
                                return
                            if status_code in _RETRYABLE_STATUS_CODES:
                                item_queue.put(
                                    (
                                        "http_retryable",
                                        (status_code, _parse_retry_after_seconds(response)),
                                    )
                                )
                                return
                            if status_code != 200:
                                error_message = _redact_key(
                                    response.read().decode(errors="replace"), api_key
                                )
                                item_queue.put(("http_other_error", (status_code, error_message)))
                                return
                            raw_body_inner = response.read().decode(errors="replace")
                            item_queue.put(("body", raw_body_inner))
                    except BaseException as exc:
                        if not reader_stop.is_set():
                            item_queue.put(("error", exc))

                reader = threading.Thread(
                    target=_read_non_stream,
                    name="ai-gateway-nonstream-reader",
                    daemon=True,
                )
                reader.start()
                raw_body = ""
                try:
                    while True:
                        if stop_event.is_set():
                            raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")
                        try:
                            kind, payload_item = item_queue.get(timeout=_STOP_POLL_INTERVAL_S)
                        except queue.Empty:
                            continue
                        if kind == "http_auth_error":
                            raise _make_gateway_error(
                                "Khóa API không đúng hoặc đã hết hạn",
                                no_retry=True,
                                error_kind="auth_error",
                            )
                        if kind == "http_gateway_cut":
                            elapsed_s = time.perf_counter() - started_at
                            raise _make_gateway_error(
                                _format_gateway_cut_message(
                                    f"Cổng AI cắt kết nối (mã {payload_item}).", elapsed_s, 0
                                ),
                                no_retry=True,
                                error_kind="gateway_cut",
                            )
                        if kind == "http_retryable":
                            sc, retry_after_val = payload_item
                            raise _RetryableHTTPError(sc, retry_after_val)
                        if kind == "http_other_error":
                            sc, error_message = payload_item
                            err_kind = "server_error" if 500 <= sc < 600 else "request_error"
                            raise _make_gateway_error(
                                f"Nhà cung cấp trả về lỗi ({sc}): {error_message}",
                                no_retry=True,
                                error_kind=err_kind,
                            )
                        if kind == "body":
                            raw_body = payload_item
                            break
                        if kind == "error":
                            exc = payload_item
                            if isinstance(exc, httpx.TimeoutException):
                                elapsed_s = time.perf_counter() - started_at
                                reason = (
                                    f"Chờ AI trả lời quá lâu ({_format_timeout_seconds(first_token_timeout_s)} giây)."
                                )
                                raise _make_gateway_error(
                                    _format_gateway_cut_message(reason, elapsed_s, 0),
                                    no_retry=True,
                                    error_kind="first_token_timeout",
                                ) from exc
                            if isinstance(exc, (httpx.NetworkError, httpx.RequestError, OSError)):
                                elapsed_s = time.perf_counter() - started_at
                                msg = _redact_key(str(exc), api_key).strip()
                                reason = (
                                    f"Cổng AI cắt kết nối khi chưa nhận được chữ nào ({msg})."
                                    if msg
                                    else "Cổng AI cắt kết nối khi chưa nhận được chữ nào."
                                )
                                raise _make_gateway_error(
                                    _format_gateway_cut_message(reason, elapsed_s, 0),
                                    no_retry=True,
                                    error_kind="gateway_cut",
                                ) from exc
                            raise exc
                finally:
                    reader_stop.set()
                    resp_obj = active_response[0]
                    if resp_obj is not None:
                        try:
                            resp_obj.close()
                        except Exception:
                            pass
                    reader.join(timeout=0.05)
                    if reader.is_alive():
                        try:
                            client.close()
                        except Exception:
                            pass
                        reader.join(timeout=1.5)
            else:
                try:
                    with client.stream("POST", url, headers=headers, json=payload) as response:
                        status_code = response.status_code
                        if status_code in (401, 403):
                            raise _make_gateway_error(
                                "Khóa API không đúng hoặc đã hết hạn",
                                no_retry=True,
                                error_kind="auth_error",
                            )
                        if status_code in _GATEWAY_CUT_STATUS_CODES:
                            elapsed_s = time.perf_counter() - started_at
                            raise _make_gateway_error(
                                _format_gateway_cut_message(
                                    f"Cổng AI cắt kết nối (mã {status_code}).", elapsed_s, 0
                                ),
                                no_retry=True,
                                error_kind="gateway_cut",
                            )
                        if status_code in _RETRYABLE_STATUS_CODES:
                            raise _RetryableHTTPError(status_code, _parse_retry_after_seconds(response))
                        if status_code != 200:
                            error_message = _redact_key(
                                response.read().decode(errors="replace"), api_key
                            )
                            err_kind = "server_error" if 500 <= status_code < 600 else "request_error"
                            raise _make_gateway_error(
                                f"Nhà cung cấp trả về lỗi ({status_code}): {error_message}",
                                no_retry=True,
                                error_kind=err_kind,
                            )

                        try:
                            raw_body = response.read().decode(errors="replace")
                        except httpx.TimeoutException as exc:
                            elapsed_s = time.perf_counter() - started_at
                            reason = (
                                f"Chờ AI trả lời quá lâu ({_format_timeout_seconds(first_token_timeout_s)} giây)."
                            )
                            raise _make_gateway_error(
                                _format_gateway_cut_message(reason, elapsed_s, 0),
                                no_retry=True,
                                error_kind="first_token_timeout",
                            ) from exc
                        except (httpx.NetworkError, httpx.RequestError, OSError) as exc:
                            elapsed_s = time.perf_counter() - started_at
                            msg = _redact_key(str(exc), api_key).strip()
                            reason = (
                                f"Cổng AI cắt kết nối khi chưa nhận được chữ nào ({msg})."
                                if msg
                                else "Cổng AI cắt kết nối khi chưa nhận được chữ nào."
                            )
                            raise _make_gateway_error(
                                _format_gateway_cut_message(reason, elapsed_s, 0),
                                no_retry=True,
                                error_kind="gateway_cut",
                            ) from exc
                except httpx.TimeoutException as exc:
                    elapsed_s = time.perf_counter() - started_at
                    reason = (
                        f"Chờ AI trả lời quá lâu ({_format_timeout_seconds(first_token_timeout_s)} giây)."
                    )
                    raise _make_gateway_error(
                        _format_gateway_cut_message(reason, elapsed_s, 0),
                        no_retry=True,
                        error_kind="first_token_timeout",
                    ) from exc

            try:
                line_json = json.loads(raw_body)
            except ValueError as exc:
                safe_raw = _redact_key(raw_body, api_key)[:300]
                raise _make_gateway_error(
                    f"Phản hồi JSON không hợp lệ từ nhà cung cấp: {safe_raw}",
                    no_retry=True,
                    error_kind="invalid_json",
                ) from exc
            if not isinstance(line_json, dict):
                raise _make_gateway_error(
                    "Phản hồi JSON sai khuôn từ nhà cung cấp.",
                    no_retry=True,
                    error_kind="invalid_json",
                )
            choices = line_json.get("choices", [])
            if not choices:
                raise _make_gateway_error(
                    "Nhà cung cấp không trả về lựa chọn câu trả lời (choices)",
                    no_retry=True,
                    error_kind="request_error",
                )

            choice = choices[0]
            message = choice.get("message", {})
            raw_text = str(message.get("content") or "")
            first_token_ms = (
                max(0, round((time.perf_counter() - started_at) * 1000))
                if raw_text
                else None
            )
            text = _filter_think_full_text(raw_text)
            finish_reason = choice.get("finish_reason")
            truncated = (finish_reason == "length")

            usage_acc = {
                "input_tokens": None,
                "output_tokens": None,
                "cached_input_tokens": None,
                "reasoning_tokens": None,
            }
            _merge_usage_into(usage_acc, choice.get("usage"))
            _merge_usage_into(usage_acc, line_json.get("usage"))

            elapsed_ms = (time.perf_counter() - started_at) * 1000
            return ChatResult(
                text=text,
                model=model_name,
                input_tokens=usage_acc["input_tokens"],
                output_tokens=usage_acc["output_tokens"],
                finish_reason=finish_reason,
                truncated=truncated,
                elapsed_ms=elapsed_ms,
                cached_input_tokens=usage_acc["cached_input_tokens"],
                reasoning_tokens=usage_acc["reasoning_tokens"],
                first_token_ms=first_token_ms,
            )


def _emit_attempt(
    on_attempt: Callable[[dict[str, Any]], None] | None,
    *,
    model: str,
    output_text: str,
    input_tokens: int | None,
    output_tokens: int | None,
    cached_input_tokens: int | None,
    reasoning_tokens: int | None,
    finish_reason: str | None,
    elapsed_ms: int,
    error: str,
    first_token_ms: int | None = None,
    error_kind: str | None = None,
) -> None:
    if on_attempt is None:
        return
    on_attempt(
        {
            "model": model,
            "output_text": output_text,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cached_input_tokens": cached_input_tokens,
            "reasoning_tokens": reasoning_tokens,
            "finish_reason": finish_reason,
            "elapsed_ms": elapsed_ms,
            "error": error,
            "first_token_ms": first_token_ms,
            "error_kind": error_kind,
        }
    )


def _wait_for_retry(
    wait_s: float,
    stop_event: threading.Event | None,
) -> None:
    if wait_s <= 0:
        if stop_event is not None and stop_event.is_set():
            raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")
        return
    if stop_event is not None:
        if stop_event.wait(wait_s):
            raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")
    else:
        time.sleep(wait_s)


def call_chat(
    messages: list[dict[str, Any]],
    model: str | None = None,
    stream: bool = False,
    params: dict[str, Any] | None = None,
    on_chunk: Callable[[str], None] | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    stop_event: threading.Event | None = None,
    on_attempt: Callable[[dict[str, Any]], None] | None = None,
) -> ChatResult:
    """Gửi yêu cầu chat tới model AI tương thích OpenAI.

    Hỗ trợ stream, lọc <think>, kiểm cửa sổ, dừng giữa chừng và thử lại lỗi đường truyền.
    """
    if config is None:
        config = load_config()

    connection = config.get("connection", {})
    first_token_timeout = float(connection.get("first_token_timeout_s", 120))
    stream_gap_timeout = float(connection.get("stream_gap_timeout_s", 60))
    retry_count = max(0, int(connection.get("retry_count", 1)))

    # Cấu hình timeout: kết nối và đọc ký tự đầu dùng first_token_timeout
    client_timeout = httpx.Timeout(
        timeout=first_token_timeout,
        connect=first_token_timeout,
        read=first_token_timeout,
        write=first_token_timeout,
        pool=first_token_timeout,
    )

    defaults = config.get("defaults", {})
    primary_model = model or defaults.get("chat_model")
    if not primary_model:
        from app.api import _tag_error

        raise _tag_error(
            AIGatewayError(
                "Chưa chỉ định model chat và cấu hình không có chat_model mặc định",
                error_kind="request_error",
            ),
            "er_model_none",
        )

    last_error: Exception | None = None
    max_attempts = 1 + retry_count

    model_info, provider_info = _find_model_info(primary_model, config)
    _check_context_window(primary_model, model_info, messages, params)
    api_key = provider_info.get("api_key", "").strip()

    for attempt in range(max_attempts):
        if stop_event is not None and stop_event.is_set():
            raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")

        attempt_started = time.perf_counter()
        try:
            result = _chat_once(
                model_name=primary_model,
                model_info=model_info,
                provider_info=provider_info,
                messages=messages,
                stream=stream,
                params=params,
                on_chunk=on_chunk,
                client_timeout=client_timeout,
                transport=transport,
                first_token_timeout_s=first_token_timeout,
                stream_gap_timeout_s=stream_gap_timeout,
                stop_event=stop_event,
            )
            _emit_attempt(
                on_attempt,
                model=result.model,
                output_text=result.text,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cached_input_tokens=result.cached_input_tokens,
                reasoning_tokens=result.reasoning_tokens,
                finish_reason=result.finish_reason,
                elapsed_ms=round(result.elapsed_ms),
                error="",
                first_token_ms=result.first_token_ms,
                error_kind=None,
            )
            return result
        except AIGatewayStoppedError as e:
            _emit_attempt(
                on_attempt,
                model=primary_model,
                output_text=e.partial_text,
                input_tokens=None,
                output_tokens=None,
                cached_input_tokens=None,
                reasoning_tokens=None,
                finish_reason=None,
                elapsed_ms=round((time.perf_counter() - attempt_started) * 1000),
                error=str(e),
                first_token_ms=e.first_token_ms,
                error_kind="stopped",
            )
            raise
        except AIGatewayError as e:
            _emit_attempt(
                on_attempt,
                model=primary_model,
                output_text=e.partial_text,
                input_tokens=None,
                output_tokens=None,
                cached_input_tokens=None,
                reasoning_tokens=None,
                finish_reason=None,
                elapsed_ms=round((time.perf_counter() - attempt_started) * 1000),
                error=str(e),
                first_token_ms=e.first_token_ms,
                error_kind=e.error_kind or "request_error",
            )
            raise
        except _RetryableHTTPError as e:
            if e.status_code == 429:
                gw_err = AIGatewayError(
                    "Nhà cung cấp báo đang quá giới hạn, thử lại sau",
                    error_kind="rate_limited",
                )
                err_kind = "rate_limited"
            else:
                gw_err = AIGatewayError(
                    f"Nhà cung cấp gặp lỗi nội bộ ({e.status_code}), thử lại sau",
                    error_kind="server_error",
                )
                err_kind = "server_error"
            _emit_attempt(
                on_attempt,
                model=primary_model,
                output_text="",
                input_tokens=None,
                output_tokens=None,
                cached_input_tokens=None,
                reasoning_tokens=None,
                finish_reason=None,
                elapsed_ms=round((time.perf_counter() - attempt_started) * 1000),
                error=str(gw_err),
                first_token_ms=None,
                error_kind=err_kind,
            )
            last_error = gw_err
            if attempt < max_attempts - 1:
                if e.retry_after_s is not None and e.retry_after_s > _MAX_RETRY_AFTER_S:
                    break
                wait_s = e.retry_after_s if e.retry_after_s is not None else _RETRY_BACKOFF_S
                _wait_for_retry(wait_s, stop_event)
        except (httpx.NetworkError, httpx.RequestError):
            gw_err = AIGatewayError(
                "Không kết nối được tới nhà cung cấp",
                error_kind="network_error",
            )
            _emit_attempt(
                on_attempt,
                model=primary_model,
                output_text="",
                input_tokens=None,
                output_tokens=None,
                cached_input_tokens=None,
                reasoning_tokens=None,
                finish_reason=None,
                elapsed_ms=round((time.perf_counter() - attempt_started) * 1000),
                error=str(gw_err),
                first_token_ms=None,
                error_kind="network_error",
            )
            last_error = gw_err
            if attempt < max_attempts - 1:
                _wait_for_retry(_RETRY_BACKOFF_S, stop_event)
        except Exception as e:
            msg = _redact_key(str(e), api_key)
            gw_err = AIGatewayError(
                f"Lỗi khi gọi AI: {msg}",
                error_kind="request_error",
            )
            _emit_attempt(
                on_attempt,
                model=primary_model,
                output_text="",
                input_tokens=None,
                output_tokens=None,
                cached_input_tokens=None,
                reasoning_tokens=None,
                finish_reason=None,
                elapsed_ms=round((time.perf_counter() - attempt_started) * 1000),
                error=str(gw_err),
                first_token_ms=None,
                error_kind="request_error",
            )
            last_error = gw_err
            break

    if last_error:
        raise last_error
    raise AIGatewayError("Không nhận được phản hồi từ AI", error_kind="request_error")


def call_embedding(
    texts: list[str],
    model: str | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> list[list[float]]:
    """Gửi yêu cầu embedding tới model AI tương thích OpenAI.

    Trả về danh sách vector float theo đúng thứ tự của texts.
    """
    if not texts:
        return []

    if config is None:
        config = load_config()

    connection = config.get("connection", {})
    first_token_timeout = float(connection.get("first_token_timeout_s", 120))
    retry_count = int(connection.get("retry_count", 1))

    client_timeout = httpx.Timeout(
        timeout=first_token_timeout,
        connect=first_token_timeout,
        read=first_token_timeout,
        write=first_token_timeout,
        pool=first_token_timeout,
    )

    defaults = config.get("defaults", {})
    model_name = model or defaults.get("embedding_model")
    if not model_name:
        from app.api import _tag_error

        raise _tag_error(
            AIGatewayError(
                "Chưa chỉ định model embedding và cấu hình không có embedding_model mặc định"
            ),
            "er_model_none",
        )

    model_info, provider_info = _find_model_info(model_name, config)
    api_key = provider_info.get("api_key", "").strip()
    base_url = provider_info.get("base_url", "").rstrip("/")
    url = f"{base_url}/embeddings"

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model_name,
        "input": texts,
    }

    last_error: Exception | None = None

    for attempt in range(1 + retry_count):
        try:
            with httpx.Client(timeout=client_timeout, transport=transport) as client:
                response = client.post(url, headers=headers, json=payload)
                status_code = response.status_code
                if status_code in (401, 403):
                    raise AIGatewayError("Khóa API không đúng hoặc đã hết hạn")
                if status_code == 429:
                    raise httpx.HTTPStatusError("Quá giới hạn", request=response.request, response=response)
                if 500 <= status_code < 600:
                    raise httpx.HTTPStatusError(f"Lỗi máy chủ {status_code}", request=response.request, response=response)
                if status_code != 200:
                    error_message = _redact_key(response.text, api_key)
                    raise AIGatewayError(f"Nhà cung cấp trả về lỗi ({status_code}): {error_message}")

                line_json = response.json()
                data = line_json.get("data", [])
                if not data:
                    raise AIGatewayError("Nhà cung cấp không trả về dữ liệu embedding")

                # Đảm bảo thứ tự theo index
                sorted_data = sorted(data, key=lambda item: item.get("index", 0))
                return [item["embedding"] for item in sorted_data]
        except AIGatewayError as e:
            msg = str(e)
            if "Khóa API không đúng hoặc đã hết hạn" in msg:
                raise
            last_error = e
            break
        except httpx.TimeoutException:
            last_error = AIGatewayError(f"Chờ AI trả lời quá lâu ({int(first_token_timeout)} giây)")
        except httpx.HTTPStatusError as e:
            status_code = e.response.status_code if e.response is not None else 500
            if status_code in (401, 403):
                raise AIGatewayError("Khóa API không đúng hoặc đã hết hạn")
            elif status_code == 429:
                last_error = AIGatewayError("Nhà cung cấp báo đang quá giới hạn, thử lại sau")
            elif 500 <= status_code < 600:
                last_error = AIGatewayError(f"Nhà cung cấp gặp lỗi nội bộ ({status_code}), thử lại sau")
            else:
                msg = _redact_key(str(e), api_key)
                last_error = AIGatewayError(f"Nhà cung cấp trả về lỗi ({status_code}): {msg}")
                break
        except (httpx.NetworkError, httpx.RequestError):
            last_error = AIGatewayError("Không kết nối được tới nhà cung cấp")
        except Exception as e:
            msg = _redact_key(str(e), api_key)
            last_error = AIGatewayError(f"Lỗi khi gọi embedding: {msg}")

    if last_error:
        raise last_error
    raise AIGatewayError("Không nhận được phản hồi embedding từ AI")


def list_models(
    base_url: str,
    api_key: str,
    transport: httpx.BaseTransport | None = None,
) -> list[str]:
    """Lấy danh sách tên model từ GET {base_url}/models (20 giây, không thử lại)."""
    api_key = api_key.strip()
    url = base_url.rstrip("/") + "/models"
    headers = {
        "Authorization": f"Bearer {api_key}",
    }
    timeout = httpx.Timeout(timeout=20.0, connect=20.0, read=20.0, write=20.0, pool=20.0)
    try:
        with httpx.Client(transport=transport, timeout=timeout) as client:
            response = client.get(url, headers=headers)
    except httpx.TimeoutException as exc:
        raise _make_gateway_error(
            "Chờ nhà cung cấp gửi danh sách model quá lâu (20 giây).",
            no_retry=True,
            error_kind="first_token_timeout",
        ) from exc
    except (httpx.RequestError, httpx.InvalidURL, ValueError, OSError) as exc:
        # InvalidURL: địa chỉ hỏng; ValueError gồm lỗi khóa có ký tự ngoài ASCII.
        msg = _redact_key(str(exc), api_key).strip()
        raise _make_gateway_error(
            f"Không kết nối được tới nhà cung cấp ({msg})." if msg else "Không kết nối được tới nhà cung cấp.",
            no_retry=True,
            error_kind="network_error",
        ) from exc

    status_code = response.status_code
    if status_code in (401, 403):
        raise _make_gateway_error(
            "Khóa API không đúng hoặc đã hết hạn.",
            no_retry=True,
            error_kind="auth_error",
        )
    if status_code in _GATEWAY_CUT_STATUS_CODES:
        raise _make_gateway_error(
            f"Cổng AI cắt kết nối (mã {status_code}).",
            no_retry=True,
            error_kind="gateway_cut",
        )
    if status_code == 429:
        raise _make_gateway_error(
            "Nhà cung cấp báo đã quá số lần gọi cho phép (429).",
            no_retry=True,
            error_kind="rate_limited",
        )
    if status_code != 200:
        err_body = _redact_key(response.text, api_key)[:400]
        err_kind = "server_error" if 500 <= status_code < 600 else "request_error"
        raise _make_gateway_error(
            f"Nhà cung cấp trả về lỗi ({status_code}): {err_body}",
            no_retry=True,
            error_kind=err_kind,
        )

    try:
        payload = response.json()
    except ValueError as exc:
        safe_body = _redact_key(response.text, api_key)[:300]
        raise _make_gateway_error(
            f"Phản hồi danh sách model không phải JSON hợp lệ: {safe_body}",
            no_retry=True,
            error_kind="invalid_json",
        ) from exc

    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise _make_gateway_error(
            "Phản hồi danh sách model sai khuôn (thiếu mảng data).",
            no_retry=True,
            error_kind="invalid_json",
        )

    seen: set[str] = set()
    names: list[str] = []
    for item in payload["data"]:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if not isinstance(raw_id, str):
            continue
        cleaned = raw_id.strip()
        if cleaned.startswith("models/"):
            cleaned = cleaned[len("models/") :].strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        names.append(cleaned)

    names.sort(key=lambda s: (s.lower(), s))
    return names


def check_connection(
    config: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
    model: str | None = None,
) -> ChatResult:
    """Thử kết nối tới cổng AI với thời gian chờ rút ngắn (20 giây, không thử lại)."""
    cfg_copy = copy.deepcopy(config)
    connection = cfg_copy.setdefault("connection", {})
    connection["first_token_timeout_s"] = 20
    connection["stream_gap_timeout_s"] = 20
    connection["retry_count"] = 0

    return call_chat(
        messages=[{"role": "user", "content": "Trả lời đúng một từ: OK"}],
        model=model,
        stream=False,
        params={"max_tokens": 16},
        config=cfg_copy,
        transport=transport,
    )

