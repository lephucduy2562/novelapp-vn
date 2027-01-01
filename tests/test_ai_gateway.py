"""Kiểm thử cho module Cổng AI (app/ai_gateway/) dùng httpx.MockTransport."""

import copy
import json
import time
from typing import Any
import httpx
import pytest

from app.ai_gateway import (
    AIGatewayError,
    ChatResult,
    call_chat,
    call_embedding,
    check_connection,
)

BASE_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 10,
        "stream_gap_timeout_s": 5,
        "retry_count": 1,
    },
    "defaults": {
        "chat_model": "model-chinh",
        "fallback_model": "model-du-phong",
        "embedding_model": "model-emb",
    },
    "provider": [
        {
            "name": "gemini",
            "kind": "openai_compatible",
            "base_url": "https://api.example.com",
            "api_key": "khoa-gia-123",
        }
    ],
    "model": [
        {
            "name": "model-chinh",
            "provider": "gemini",
            "max_output_tokens": 4096,
        },
        {
            "name": "model-du-phong",
            "provider": "gemini",
            "max_output_tokens": 4096,
        },
        {
            "name": "model-emb",
            "provider": "gemini",
            "max_output_tokens": 2048,
        },
    ],
}


def test_03_call_chat_non_stream():
    """Test 3: Gọi không stream -> đúng text, số token, finish_reason."""
    def handler(request: httpx.Request) -> httpx.Response:
        data = {
            "id": "chatcmpl-03",
            "model": "model-chinh",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "Xin chào thế giới!"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 15,
                "completion_tokens": 7,
            },
        }
        return httpx.Response(200, json=data)

    transport = httpx.MockTransport(handler)
    messages = [{"role": "user", "content": "Xin chào"}]

    result = call_chat(messages, stream=False, config=BASE_CONFIG, transport=transport)

    assert isinstance(result, ChatResult)
    assert result.text == "Xin chào thế giới!"
    assert result.model == "model-chinh"
    assert result.input_tokens == 15
    assert result.output_tokens == 7
    assert result.finish_reason == "stop"
    assert result.truncated is False
    assert result.elapsed_ms > 0


def test_04_call_chat_stream_joins_chunks_and_callback():
    """Test 4: Gọi stream -> ghép đúng chữ; on_chunk được gọi đúng số lần."""
    def handler(request: httpx.Request) -> httpx.Response:
        content = (
            'data: {"choices":[{"delta":{"content":"Chào "},"finish_reason":null}]}\n\n'
            'data: {"choices":[{"delta":{"content":"bạn "},"finish_reason":null}]}\n\n'
            'data: {"choices":[{"delta":{"content":"nhé!"},"finish_reason":"stop"}],'
            '"usage":{"prompt_tokens":10,"completion_tokens":6}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=content.encode("utf-8"))

    transport = httpx.MockTransport(handler)
    messages = [{"role": "user", "content": "Chào"}]
    received_chunks: list[str] = []

    result = call_chat(
        messages,
        stream=True,
        on_chunk=received_chunks.append,
        config=BASE_CONFIG,
        transport=transport,
    )

    assert result.text == "Chào bạn nhé!"
    assert received_chunks == ["Chào ", "bạn ", "nhé!"]
    assert len(received_chunks) == 3
    assert result.input_tokens == 10
    assert result.output_tokens == 6
    assert result.finish_reason == "stop"
    assert result.truncated is False


def test_05_finish_reason_length_sets_truncated():
    """Test 5: finish_reason = 'length' -> truncated = True (thử cả stream và không stream)."""
    # 1. Thử không stream
    def handler_non_stream(request: httpx.Request) -> httpx.Response:
        data = {
            "choices": [
                {
                    "message": {"role": "assistant", "content": "Câu này bị cắt vì..."},
                    "finish_reason": "length",
                }
            ]
        }
        return httpx.Response(200, json=data)

    transport_ns = httpx.MockTransport(handler_non_stream)
    result_non_stream = call_chat([{"role": "user", "content": "Viết dài"}], stream=False, config=BASE_CONFIG, transport=transport_ns)
    assert result_non_stream.finish_reason == "length"
    assert result_non_stream.truncated is True

    # 2. Thử có stream
    def handler_stream(request: httpx.Request) -> httpx.Response:
        content = (
            'data: {"choices":[{"delta":{"content":"Đang viết dở..."},"finish_reason":"length"}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=content.encode("utf-8"))

    transport_str = httpx.MockTransport(handler_stream)
    result_stream = call_chat([{"role": "user", "content": "Viết dài"}], stream=True, config=BASE_CONFIG, transport=transport_str)
    assert result_stream.finish_reason == "length"
    assert result_stream.truncated is True


def test_06_timeout_then_success_retries_once(monkeypatch: pytest.MonkeyPatch):
    """Test 6 (GD5-NV05): Lỗi đường truyền lần 1 thử lại đúng 1 lần; quá giờ chữ đầu KHÔNG thử lại."""
    monkeypatch.setattr("app.ai_gateway.client._RETRY_BACKOFF_S", 0.01)
    call_counter = 0

    def handler_connect(request: httpx.Request) -> httpx.Response:
        nonlocal call_counter
        call_counter += 1
        if call_counter == 1:
            raise httpx.ConnectError("Lỗi kết nối giả lập lần 1", request=request)
        data = {
            "choices": [
                {
                    "message": {"role": "assistant", "content": "Thành công lần 2"},
                    "finish_reason": "stop",
                }
            ]
        }
        return httpx.Response(200, json=data)

    transport = httpx.MockTransport(handler_connect)
    result = call_chat([{"role": "user", "content": "Test lỗi đường truyền"}], config=BASE_CONFIG, transport=transport)

    assert call_counter == 2
    assert result.text == "Thành công lần 2"

    timeout_calls = 0

    def handler_timeout(request: httpx.Request) -> httpx.Response:
        nonlocal timeout_calls
        timeout_calls += 1
        raise httpx.ReadTimeout("Timeout giả lập lần 1", request=request)

    with pytest.raises(AIGatewayError) as exc_info:
        call_chat([{"role": "user", "content": "Test timeout"}], config=BASE_CONFIG, transport=httpx.MockTransport(handler_timeout))

    assert timeout_calls == 1
    assert "chưa gọi lại; bấm Chạy tiếp để thử lại" in str(exc_info.value)


def test_07_timeout_twice_without_fallback_raises_vietnamese_error():
    """Test 7 (GD5-NV05): Quá giờ chữ đầu -> không thử lại (1 yêu cầu), AIGatewayError tiếng Việt đủ ý."""
    call_counter = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_counter
        call_counter += 1
        raise httpx.ReadTimeout("Timeout giả lập")

    config_without_fallback = dict(BASE_CONFIG)
    config_without_fallback["defaults"] = dict(BASE_CONFIG["defaults"])
    config_without_fallback["defaults"]["fallback_model"] = ""

    transport = httpx.MockTransport(handler)
    with pytest.raises(AIGatewayError) as exc_info:
        call_chat([{"role": "user", "content": "Test"}], config=config_without_fallback, transport=transport)

    assert call_counter == 1
    error_message = str(exc_info.value)
    assert "Chờ AI trả lời quá lâu" in error_message
    assert "10 giây" in error_message
    assert "đã nhận 0 ký tự" in error_message
    assert "chưa gọi lại; bấm Chạy tiếp để thử lại" in error_message


def test_08_primary_fails_uses_fallback():
    """Test 8 (GD5-NV06): Model chính lỗi 500 dù cấu hình có defaults.fallback_model -> chỉ thử lại model chính, không tự chuyển."""
    called_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        model_name = body.get("model")
        called_models.append(model_name)
        return httpx.Response(500, text="Internal Server Error")

    transport = httpx.MockTransport(handler)
    with pytest.raises(AIGatewayError):
        call_chat([{"role": "user", "content": "Test"}], config=BASE_CONFIG, transport=transport)

    # Model chính thử 2 lần (lần đầu + 1 lần retry) và tuyệt đối không tự gọi model dự phòng
    assert called_models == ["model-chinh", "model-chinh"]


def test_09_status_401_no_retry():
    """Test 9: Mã 401 -> không thử lại (máy chủ giả chỉ nhận 1 yêu cầu), AIGatewayError."""
    request_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(401, json={"error": "Invalid API key"})

    transport = httpx.MockTransport(handler)
    with pytest.raises(AIGatewayError) as exc_info:
        call_chat([{"role": "user", "content": "Test 401"}], config=BASE_CONFIG, transport=transport)

    assert request_count == 1
    assert "Khóa API không đúng hoặc đã hết hạn" in str(exc_info.value)


def test_10_embedding_order_and_dimensions():
    """Test 10: Embedding -> đúng thứ tự, đúng số chiều."""
    def handler(request: httpx.Request) -> httpx.Response:
        data = {
            "data": [
                {"index": 1, "embedding": [0.4, 0.5, 0.6]},
                {"index": 0, "embedding": [0.1, 0.2, 0.3]},
            ]
        }
        return httpx.Response(200, json=data)

    transport = httpx.MockTransport(handler)
    result = call_embedding(["đoạn 0", "đoạn 1"], config=BASE_CONFIG, transport=transport)

    assert len(result) == 2
    assert result[0] == [0.1, 0.2, 0.3]
    assert result[1] == [0.4, 0.5, 0.6]
    assert len(result[0]) == 3
    assert len(result[1]) == 3


def test_11_error_message_hides_api_key():
    """Test 11: Khi lỗi, chuỗi thông báo lỗi không chứa 'khoa-gia-123'."""
    secret_key = "khoa-gia-123"

    def handler(request: httpx.Request) -> httpx.Response:
        # Giả lập nhà cung cấp trả về lỗi có echo header hoặc nội dung lỗi chứa khóa
        return httpx.Response(500, text=f"Lỗi hệ thống liên quan tới Bearer {secret_key}")

    custom_config = dict(BASE_CONFIG)
    custom_config["connection"] = dict(BASE_CONFIG["connection"])
    custom_config["connection"]["retry_count"] = 0
    custom_config["defaults"] = dict(BASE_CONFIG["defaults"])
    custom_config["defaults"]["fallback_model"] = ""

    transport = httpx.MockTransport(handler)
    with pytest.raises(AIGatewayError) as exc_info:
        call_chat([{"role": "user", "content": "Test an toàn"}], config=custom_config, transport=transport)

    error_message = str(exc_info.value)
    error_repr = repr(exc_info.value)

    assert secret_key not in error_message
    assert secret_key not in error_repr


def test_12_check_connection_timeout_with_fallback_calls_once():
    """5.4.1: check_connection với cấu hình có fallback_model khi máy chủ quá giờ chỉ gọi đúng 1 lần và báo (20 giây)."""
    request_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        raise httpx.ReadTimeout("Timeout giả lập khi thử kết nối")

    assert BASE_CONFIG["defaults"]["fallback_model"] == "model-du-phong"
    assert BASE_CONFIG["connection"]["retry_count"] == 1

    transport = httpx.MockTransport(handler)
    with pytest.raises(AIGatewayError) as exc_info:
        check_connection(BASE_CONFIG, transport=transport)

    assert request_count == 1
    assert "(20 giây)" in str(exc_info.value)


def test_13_usage_details_non_stream_reads_cached_and_reasoning_tokens():
    """(a) Không stream, usage có đủ prompt_tokens_details.cached_tokens và completion_tokens_details.reasoning_tokens."""
    def handler(request: httpx.Request) -> httpx.Response:
        data = {
            "choices": [
                {
                    "message": {"role": "assistant", "content": "Xong"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 120,
                "completion_tokens": 45,
                "prompt_tokens_details": {"cached_tokens": 80},
                "completion_tokens_details": {"reasoning_tokens": 15},
            },
        }
        return httpx.Response(200, json=data)

    result = call_chat(
        [{"role": "user", "content": "Kiểm tra usage"}],
        stream=False,
        config=BASE_CONFIG,
        transport=httpx.MockTransport(handler),
    )

    assert result.input_tokens == 120
    assert result.output_tokens == 45
    assert result.cached_input_tokens == 80
    assert result.reasoning_tokens == 15


def test_14_usage_details_stream_partial_details():
    """(b) Stream, usage ở đoạn cuối có prompt_tokens_details.cached_tokens, không có completion_tokens_details."""
    def handler(request: httpx.Request) -> httpx.Response:
        content = (
            'data: {"choices":[{"delta":{"content":"Một "},"finish_reason":null}]}\n\n'
            'data: {"choices":[{"delta":{"content":"hai"},"finish_reason":"stop"}],'
            '"usage":{"prompt_tokens":50,"completion_tokens":10,'
            '"prompt_tokens_details":{"cached_tokens":32}}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=content.encode("utf-8"))

    result = call_chat(
        [{"role": "user", "content": "Kiểm tra stream usage"}],
        stream=True,
        config=BASE_CONFIG,
        transport=httpx.MockTransport(handler),
    )

    assert result.text == "Một hai"
    assert result.input_tokens == 50
    assert result.output_tokens == 10
    assert result.cached_input_tokens == 32
    assert result.reasoning_tokens is None


def test_15_usage_details_missing_null_or_bool_returns_none():
    """(c) Không có usage, prompt_tokens_details=null, hoặc cached_tokens=true/reasoning_tokens=false -> cả hai None."""
    payloads = [
        {"choices": [{"message": {"content": "A"}, "finish_reason": "stop"}]},
        {
            "choices": [{"message": {"content": "B"}, "finish_reason": "stop"}],
            "usage": None,
        },
        {
            "choices": [{"message": {"content": "C"}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "prompt_tokens_details": None,
                "completion_tokens_details": "invalid",
            },
        },
        {
            "choices": [{"message": {"content": "D"}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "prompt_tokens_details": {"cached_tokens": True},
                "completion_tokens_details": {"reasoning_tokens": False},
            },
        },
    ]
    idx = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal idx
        payload = payloads[idx]
        idx += 1
        return httpx.Response(200, json=payload)

    transport = httpx.MockTransport(handler)
    for _ in payloads:
        res = call_chat(
            [{"role": "user", "content": "Test"}],
            stream=False,
            config=BASE_CONFIG,
            transport=transport,
        )
        assert res.cached_input_tokens is None
        assert res.reasoning_tokens is None


class _SlowChunkStream(httpx.SyncByteStream):
    """Stream SSE giả phát từng đoạn có độ trễ, có thể ngắt giữa chừng."""

    def __init__(
        self,
        parts: list[tuple[float, str, bool]],
        fail_after_parts: bool = False,
    ):
        self._parts = parts
        self._fail_after_parts = fail_after_parts

    def __iter__(self):
        for delay_s, text, is_last in self._parts:
            if delay_s > 0:
                time.sleep(delay_s)
            finish_reason = "stop" if is_last else None
            payload = {
                "choices": [
                    {
                        "delta": {"content": text},
                        "finish_reason": finish_reason,
                    }
                ]
            }
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
            if is_last:
                yield b"data: [DONE]\n\n"
        if self._fail_after_parts:
            raise httpx.ReadError("Đứt kết nối giữa chừng")


def test_16_stream_disconnect_midway_keeps_partial_and_does_not_retry():
    """P8.6: Đứt sau 3 đoạn -> on_chunk 3 lần, 1 HTTP, partial_text = 3 đoạn, không đổi model."""
    calls: list[str] = []
    chunks: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        calls.append(str(body.get("model", "")))
        stream = _SlowChunkStream(
            [
                (0.01, "Đoạn một. ", False),
                (0.01, "Đoạn hai. ", False),
                (0.01, "Đoạn ba.", False),
            ],
            fail_after_parts=True,
        )
        return httpx.Response(200, stream=stream)

    with pytest.raises(AIGatewayError) as exc_info:
        call_chat(
            [{"role": "user", "content": "Viết"}],
            stream=True,
            on_chunk=chunks.append,
            config=BASE_CONFIG,
            transport=httpx.MockTransport(handler),
        )

    assert len(calls) == 1
    assert calls == ["model-chinh"]
    assert chunks == ["Đoạn một. ", "Đoạn hai. ", "Đoạn ba."]
    assert exc_info.value.partial_text == "Đoạn một. Đoạn hai. Đoạn ba."


def test_17_stream_gap_timeout_raises_with_partial_text():
    """P8.6: Đoạn 2 trễ quá stream_gap_timeout_s -> báo lỗi đúng câu kèm partial_text."""
    cfg = copy.deepcopy(BASE_CONFIG)
    cfg["connection"]["first_token_timeout_s"] = 0.5
    cfg["connection"]["stream_gap_timeout_s"] = 0.15
    cfg["connection"]["retry_count"] = 1

    calls: list[str] = []
    chunks: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        calls.append(str(body.get("model", "")))
        stream = _SlowChunkStream(
            [
                (0.01, "Khúc đầu. ", False),
                (0.4, "Khúc sau tới trễ.", True),
            ]
        )
        return httpx.Response(200, stream=stream)

    with pytest.raises(AIGatewayError) as exc_info:
        call_chat(
            [{"role": "user", "content": "Viết"}],
            stream=True,
            on_chunk=chunks.append,
            config=cfg,
            transport=httpx.MockTransport(handler),
        )

    assert len(calls) == 1
    assert chunks == ["Khúc đầu. "]
    assert exc_info.value.partial_text == "Khúc đầu. "
    assert "AI ngừng gửi chữ quá 0.15 giây." in str(exc_info.value)


def test_18_stream_under_gap_limit_succeeds_and_empty_error_still_retries(monkeypatch: pytest.MonkeyPatch):
    """P8.6 (GD5-NV05/NV06): Đoạn trễ dưới hạn đọc trọn; lỗi đường truyền trước khi có chữ thử lại đúng 1 lần trên cùng model, không tự chuyển dự phòng."""
    monkeypatch.setattr("app.ai_gateway.client._RETRY_BACKOFF_S", 0.01)
    cfg = copy.deepcopy(BASE_CONFIG)
    cfg["connection"]["first_token_timeout_s"] = 0.5
    cfg["connection"]["stream_gap_timeout_s"] = 0.5
    cfg["connection"]["retry_count"] = 1

    calls: list[str] = []
    chunks: list[str] = []

    def handler_ok(request: httpx.Request) -> httpx.Response:
        stream = _SlowChunkStream(
            [
                (0.05, "Phần A ", False),
                (0.05, "Phần B", True),
            ]
        )
        return httpx.Response(200, stream=stream)

    res = call_chat(
        [{"role": "user", "content": "Viết"}],
        stream=True,
        on_chunk=chunks.append,
        config=cfg,
        transport=httpx.MockTransport(handler_ok),
    )
    assert res.text == "Phần A Phần B"
    assert chunks == ["Phần A ", "Phần B"]

    def handler_retry_no_fallback(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        calls.append(str(body.get("model", "")))
        raise httpx.ConnectError("Lỗi kết nối trước khi có chữ", request=request)

    with pytest.raises(AIGatewayError):
        call_chat(
            [{"role": "user", "content": "Viết"}],
            stream=True,
            config=cfg,
            transport=httpx.MockTransport(handler_retry_no_fallback),
        )
    assert calls == ["model-chinh", "model-chinh"]



