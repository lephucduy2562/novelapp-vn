"""Gọi một vai AI, ghi nhật ký kỹ thuật (writing_step) và cửa kiểm JSON gọi lại một lần."""

from datetime import datetime, timedelta, timezone
import json
import logging
import re
import sqlite3
import threading
import time
from typing import Any, Callable

import httpx

from app.ai_gateway import (
    AIGatewayError,
    AIGatewayStoppedError,
    ChatResult,
    call_chat,
    write_call_log_entry,
)
from app.ai_gateway.client import (
    _estimate_input_tokens,
    _find_model_info,
    _require_model_max_output_tokens,
)
from app.config import load_config
from app.preset import (
    DEFAULT_PRESET,
    VALID_REASONING_EFFORTS,
    VALID_WRITING_STEP_ROLES,
    is_switch_on,
)

logger = logging.getLogger(__name__)

_DEFAULT_RETRY_PROMPT = (
    "Kết quả vừa rồi có lỗi sau. Sửa đúng các chỗ này, "
    "giữ nguyên phần còn lại, trả lại trọn JSON:"
)
_MAX_LIST_WRITING_STEPS = 500
_BOOLEAN_SWITCH_NAMES = (
    "auto_refine",
    "brief_enabled",
    "lexicon_reduplicative_enabled",
    "lexicon_idiom_enabled",
    "knowledge_tracking_enabled",
    "update_state_enabled",
)
_FENCE_OPEN_RE = re.compile(r"```(?:json)?", re.IGNORECASE)
_ROLE_USAGE_ORDER: tuple[str, ...] = (
    "outline",
    "brief",
    "draft",
    "refine",
    "summarize",
    "update_state",
    "plan_unit",
    "consolidate",
    "card_suggest",
    "story_questions",
    "story_directions",
    "setting_suggest",
    "hint_select",
    "quick_chat",
)


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _resolve_role_call_settings(
    role: str,
    preset: dict[str, Any],
    config: dict[str, Any] | None,
    *,
    model_override: str | None = None,
) -> tuple[str | None, dict[str, Any] | None, int | None, str | None]:
    """Tính model hiệu lực, params gửi AI và trần đầu ra cùng nguồn ('role' / 'model')."""
    selected_model: str | None = None
    if isinstance(model_override, str) and model_override.strip():
        selected_model = model_override.strip()
    else:
        role_models = preset.get("role_models")
        raw_preset_model = role_models.get(role) if isinstance(role_models, dict) else None
        if isinstance(raw_preset_model, str) and raw_preset_model.strip():
            selected_model = raw_preset_model.strip()

        defaults = config.get("defaults") if isinstance(config, dict) else None
        if selected_model is None and isinstance(defaults, dict):
            default_role_models = defaults.get("role_models")
            if isinstance(default_role_models, dict):
                raw_default_model = default_role_models.get(role)
                if isinstance(raw_default_model, str) and raw_default_model.strip():
                    selected_model = raw_default_model.strip()

    defaults = config.get("defaults") if isinstance(config, dict) else None
    default_chat_model = (
        defaults.get("chat_model") if isinstance(defaults, dict) else None
    )
    effective_model = selected_model or (
        default_chat_model.strip()
        if isinstance(default_chat_model, str) and default_chat_model.strip()
        else None
    )

    model_max: int | None = None
    if isinstance(config, dict) and effective_model:
        try:
            model_info, _ = _find_model_info(effective_model, config)
        except AIGatewayError:
            model_info = None
        if model_info is not None:
            model_max = _require_model_max_output_tokens(effective_model, model_info)

    role_caps = preset.get("role_max_output_tokens")
    raw_role_cap = role_caps.get(role) if isinstance(role_caps, dict) else None
    role_cap = (
        int(raw_role_cap)
        if not isinstance(raw_role_cap, bool) and isinstance(raw_role_cap, int) and raw_role_cap > 0
        else None
    )

    max_output_tokens_sent: int | None = None
    max_output_tokens_source: str | None = None
    if role_cap is not None:
        if model_max is not None and role_cap > model_max:
            max_output_tokens_sent = model_max
            max_output_tokens_source = "model"
        else:
            max_output_tokens_sent = role_cap
            max_output_tokens_source = "role"
    elif model_max is not None:
        max_output_tokens_sent = model_max
        max_output_tokens_source = "model"

    params: dict[str, Any] = {}
    if max_output_tokens_sent is not None and max_output_tokens_source == "role":
        params["max_tokens"] = max_output_tokens_sent

    role_temps = preset.get("role_temperatures")
    raw_temp = role_temps.get(role) if isinstance(role_temps, dict) else None
    if raw_temp is not None and not isinstance(raw_temp, bool) and isinstance(raw_temp, (int, float)):
        params["temperature"] = float(raw_temp)

    role_efforts = preset.get("role_reasoning_efforts")
    raw_effort = role_efforts.get(role) if isinstance(role_efforts, dict) else None
    if isinstance(raw_effort, str) and raw_effort in VALID_REASONING_EFFORTS:
        params["reasoning_effort"] = raw_effort

    return selected_model, (params or None), max_output_tokens_sent, max_output_tokens_source


def _build_switches_snapshot(preset: dict[str, Any]) -> dict[str, Any]:
    snapshot: dict[str, Any] = {
        sw: is_switch_on(preset, sw) for sw in _BOOLEAN_SWITCH_NAMES
    }
    snapshot["refine_unit"] = preset.get("refine_unit", DEFAULT_PRESET["refine_unit"])
    return snapshot


def _insert_writing_step(
    connection: sqlite3.Connection,
    writing_run_id: int | None,
    role: str,
    model: str,
    input_json: str,
    output_text: str,
    input_tokens: int | None,
    output_tokens: int | None,
    cached_input_tokens: int | None,
    reasoning_tokens: int | None,
    finish_reason: str | None,
    elapsed_ms: int,
    error: str,
    prompt_version_json: str,
    switches_json: str,
    chapter_id: int | None = None,
    attempt_index: int | None = None,
    first_token_ms: int | None = None,
    max_output_tokens_sent: int | None = None,
    max_output_tokens_source: str | None = None,
    error_kind: str | None = None,
    packet_log_json: str | None = None,
    book_id: int | None = None,
) -> int:
    cur = connection.execute(
        "INSERT INTO writing_step ("
        "writing_run_id, role, model, input_json, output_text, "
        "input_tokens, output_tokens, cached_input_tokens, reasoning_tokens, "
        "finish_reason, elapsed_ms, error, prompt_version, switches_json, "
        "gate_results_json, created_at, chapter_id, "
        "attempt_index, first_token_ms, max_output_tokens_sent, "
        "max_output_tokens_source, error_kind, packet_log_json, book_id"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            writing_run_id,
            role,
            model,
            input_json,
            output_text,
            input_tokens,
            output_tokens,
            cached_input_tokens,
            reasoning_tokens,
            finish_reason,
            elapsed_ms,
            error,
            prompt_version_json,
            switches_json,
            _now_iso(),
            chapter_id,
            attempt_index,
            first_token_ms,
            max_output_tokens_sent,
            max_output_tokens_source,
            error_kind,
            packet_log_json,
            book_id,
        ),
    )
    connection.commit()
    return int(cur.lastrowid)


def _update_step_error_kind(
    connection: sqlite3.Connection,
    writing_step_id: int | None,
    error_kind: str | None,
) -> None:
    if writing_step_id is None:
        return
    try:
        connection.execute(
            "UPDATE writing_step SET error_kind = ? WHERE id = ?",
            (error_kind, writing_step_id),
        )
        connection.commit()
    except Exception as exc:
        if connection.in_transaction:
            try:
                connection.rollback()
            except Exception:
                pass
        logger.warning("Không cập nhật được error_kind cho writing_step #%s: %s", writing_step_id, exc)


def _finalize_step_outcome(
    connection: sqlite3.Connection,
    writing_step_id: int | None,
    error_kind: str | None,
    log_record: dict[str, Any] | None,
    config: dict[str, Any] | None,
) -> None:
    if writing_step_id is not None and error_kind is not None:
        _update_step_error_kind(connection, writing_step_id, error_kind)
    if log_record is not None:
        log_record["error_kind"] = error_kind
        write_call_log_entry(log_record, config=config)


def _call_role_with_diagnostics(
    connection: sqlite3.Connection,
    role: str,
    prompt: str | list[dict[str, Any]],
    preset: dict[str, Any],
    writing_run_id: int | None = None,
    stream: bool = False,
    on_chunk: Callable[[str], None] | None = None,
    prompt_version: dict[str, int] | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    chapter_id: int | None = None,
    logged_prompt: str | list[dict[str, Any]] | None = None,
    *,
    book_id: int | None = None,
    packet_log: dict[str, Any] | None = None,
    stop_event: threading.Event | None = None,
    _attempt_counter: list[int] | None = None,
    _defer_call_log: bool = False,
) -> tuple[ChatResult, int | None, dict[str, Any] | None]:
    if not isinstance(role, str) or role not in VALID_WRITING_STEP_ROLES:
        raise ValueError(f"Vai không hợp lệ: '{role}'.")

    if isinstance(prompt, str):
        messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    elif isinstance(prompt, list):
        messages = prompt
    else:
        raise ValueError("Đầu vào gọi AI không hợp lệ.")

    if logged_prompt is None:
        logged_messages = messages
    elif isinstance(logged_prompt, str):
        logged_messages = [{"role": "user", "content": logged_prompt}]
    elif isinstance(logged_prompt, list):
        logged_messages = logged_prompt
    else:
        raise ValueError("Đầu vào nhật ký gọi AI không hợp lệ.")

    if config is None:
        config = load_config()

    model_override = None
    resolved_chapter_id = chapter_id
    resolved_book_id = book_id
    if writing_run_id is not None:
        from app.pipeline.writing_run import _get_step_model_override, _get_stop_event

        stop_event = _get_stop_event(writing_run_id)
        model_override = _get_step_model_override(writing_run_id, role)
        if resolved_chapter_id is None:
            try:
                run_row = connection.execute(
                    "SELECT chapter_id FROM writing_run WHERE id = ?",
                    (writing_run_id,),
                ).fetchone()
                if run_row is not None and run_row["chapter_id"] is not None:
                    resolved_chapter_id = int(run_row["chapter_id"])
            except Exception:
                pass
    if resolved_book_id is None and resolved_chapter_id is not None:
        try:
            chap_row = connection.execute(
                "SELECT book_id FROM chapter WHERE id = ?",
                (resolved_chapter_id,),
            ).fetchone()
            if chap_row is not None and chap_row["book_id"] is not None:
                resolved_book_id = int(chap_row["book_id"])
        except Exception:
            pass

    (
        selected_model,
        params,
        max_output_tokens_sent,
        max_output_tokens_source,
    ) = _resolve_role_call_settings(
        role, preset, config, model_override=model_override
    )

    defaults = config.get("defaults")
    default_model = defaults.get("chat_model", "") if isinstance(defaults, dict) else ""
    fallback_logged_model = selected_model or str(default_model or "")

    input_json = json.dumps(
        {"messages": logged_messages, "params": params or {}},
        ensure_ascii=False,
    )
    prompt_version_json = json.dumps(prompt_version or {}, ensure_ascii=False)
    switches_json = json.dumps(_build_switches_snapshot(preset), ensure_ascii=False)
    packet_log_json = (
        json.dumps(packet_log, ensure_ascii=False) if packet_log is not None else None
    )
    estimated_input_tokens = _estimate_input_tokens(messages)

    if _attempt_counter is not None:
        counter = _attempt_counter
    elif writing_run_id is not None:
        base_idx = 0
        try:
            idx_row = connection.execute(
                "SELECT COALESCE(MAX(attempt_index), 0), COUNT(*) FROM writing_step "
                "WHERE writing_run_id = ? AND role = ?",
                (writing_run_id, role),
            ).fetchone()
            if idx_row is not None:
                base_idx = max(int(idx_row[0] or 0), int(idx_row[1] or 0))
        except Exception:
            base_idx = 0
        counter = [base_idx]
    else:
        counter = [0]

    last_step_id: int | None = None
    attempt_recorded = False
    pending_log_record: dict[str, Any] | None = None

    def _safe_record_step(
        *,
        model_name: str,
        output_text: str,
        input_tokens: int | None,
        output_tokens: int | None,
        cached_input_tokens: int | None,
        reasoning_tokens: int | None,
        finish_reason: str | None,
        elapsed_ms: int,
        error: str,
        first_token_ms: int | None,
        error_kind: str | None,
        defer_log: bool,
    ) -> None:
        nonlocal last_step_id, attempt_recorded, pending_log_record
        attempt_recorded = True
        counter[0] += 1
        attempt_index = counter[0]

        effective_error_kind = error_kind
        if effective_error_kind is None and not error:
            if not output_text.strip():
                effective_error_kind = "empty_response"
            elif finish_reason == "length":
                effective_error_kind = "truncated_output"

        step_id: int | None = None
        try:
            step_id = _insert_writing_step(
                connection=connection,
                writing_run_id=writing_run_id,
                role=role,
                model=model_name,
                input_json=input_json,
                output_text=output_text,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cached_input_tokens=cached_input_tokens,
                reasoning_tokens=reasoning_tokens,
                finish_reason=finish_reason,
                elapsed_ms=elapsed_ms,
                error=error,
                prompt_version_json=prompt_version_json,
                switches_json=switches_json,
                chapter_id=chapter_id,
                attempt_index=attempt_index,
                first_token_ms=first_token_ms,
                max_output_tokens_sent=max_output_tokens_sent,
                max_output_tokens_source=max_output_tokens_source,
                error_kind=effective_error_kind,
                packet_log_json=packet_log_json,
                book_id=resolved_book_id,
            )
        except Exception as exc:
            if connection.in_transaction:
                try:
                    connection.rollback()
                except Exception:
                    pass
            logger.warning("Không ghi được nhật ký writing_step: %s", exc)
            step_id = None

        last_step_id = step_id
        log_record = {
            "timestamp": _now_iso(),
            "writing_step_id": step_id,
            "writing_run_id": writing_run_id,
            "chapter_id": resolved_chapter_id,
            "role": role,
            "model": model_name,
            "attempt_index": attempt_index,
            "estimated_input_tokens": estimated_input_tokens,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "reasoning_tokens": reasoning_tokens,
            "first_token_ms": first_token_ms,
            "elapsed_ms": elapsed_ms,
            "finish_reason": finish_reason,
            "error_kind": effective_error_kind,
            "max_output_tokens_sent": max_output_tokens_sent,
            "max_output_tokens_source": max_output_tokens_source,
        }
        if error or not defer_log:
            write_call_log_entry(log_record, config=config)
        else:
            pending_log_record = log_record

    def _record_attempt(attempt: dict[str, Any]) -> None:
        _safe_record_step(
            model_name=str(attempt.get("model") or fallback_logged_model),
            output_text=str(attempt.get("output_text") or ""),
            input_tokens=attempt.get("input_tokens"),
            output_tokens=attempt.get("output_tokens"),
            cached_input_tokens=attempt.get("cached_input_tokens"),
            reasoning_tokens=attempt.get("reasoning_tokens"),
            finish_reason=attempt.get("finish_reason"),
            elapsed_ms=int(attempt.get("elapsed_ms") or 0),
            error=str(attempt.get("error") or ""),
            first_token_ms=attempt.get("first_token_ms"),
            error_kind=attempt.get("error_kind"),
            defer_log=_defer_call_log,
        )

    if stop_event is not None and stop_event.is_set():
        raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")
    if writing_run_id is not None:
        run_status_row = connection.execute(
            "SELECT status, error FROM writing_run WHERE id = ?",
            (writing_run_id,),
        ).fetchone()
        if (
            run_status_row is not None
            and str(run_status_row["status"]) == "error"
            and str(run_status_row["error"] or "").strip() == "Đã dừng theo yêu cầu."
        ):
            raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")

    result = call_chat(
        messages,
        model=selected_model,
        stream=stream,
        params=params,
        on_chunk=on_chunk,
        config=config,
        transport=transport,
        stop_event=stop_event,
        on_attempt=_record_attempt,
    )

    if not attempt_recorded:
        _safe_record_step(
            model_name=result.model,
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
            defer_log=_defer_call_log,
        )
    return result, last_step_id, pending_log_record


def _call_role_internal(
    connection: sqlite3.Connection,
    role: str,
    prompt: str | list[dict[str, Any]],
    preset: dict[str, Any],
    writing_run_id: int | None = None,
    stream: bool = False,
    on_chunk: Callable[[str], None] | None = None,
    prompt_version: dict[str, int] | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    chapter_id: int | None = None,
    logged_prompt: str | list[dict[str, Any]] | None = None,
    *,
    book_id: int | None = None,
    packet_log: dict[str, Any] | None = None,
) -> tuple[ChatResult, int]:
    result, step_id, _ = _call_role_with_diagnostics(
        connection=connection,
        role=role,
        prompt=prompt,
        preset=preset,
        writing_run_id=writing_run_id,
        stream=stream,
        on_chunk=on_chunk,
        prompt_version=prompt_version,
        config=config,
        transport=transport,
        chapter_id=chapter_id,
        logged_prompt=logged_prompt,
        book_id=book_id,
        packet_log=packet_log,
    )
    return result, (step_id if step_id is not None else 0)


def call_role(
    connection: sqlite3.Connection,
    role: str,
    prompt: str | list[dict[str, Any]],
    preset: dict[str, Any],
    writing_run_id: int | None = None,
    stream: bool = False,
    on_chunk: Callable[[str], None] | None = None,
    prompt_version: dict[str, int] | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    chapter_id: int | None = None,
    logged_prompt: str | list[dict[str, Any]] | None = None,
    *,
    book_id: int | None = None,
    packet_log: dict[str, Any] | None = None,
) -> ChatResult:
    """Gọi một vai AI qua cổng AI và ghi một dòng nhật ký writing_step."""
    result, _ = _call_role_internal(
        connection=connection,
        role=role,
        prompt=prompt,
        preset=preset,
        writing_run_id=writing_run_id,
        stream=stream,
        on_chunk=on_chunk,
        prompt_version=prompt_version,
        config=config,
        transport=transport,
        chapter_id=chapter_id,
        logged_prompt=logged_prompt,
        book_id=book_id,
        packet_log=packet_log,
    )
    return result


def _parse_json_object(raw_text: str) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    from app.pipeline.json_normalize import repair_and_parse_json_object

    parsed, errors, _ = repair_and_parse_json_object(raw_text)
    return parsed, errors


def _update_gate_results(
    connection: sqlite3.Connection,
    writing_step_id: int | None,
    gate_results: list[dict[str, Any]],
) -> None:
    if writing_step_id is None:
        return
    try:
        connection.execute(
            "UPDATE writing_step SET gate_results_json = ? WHERE id = ?",
            (json.dumps(gate_results, ensure_ascii=False), writing_step_id),
        )
        connection.commit()
    except Exception as exc:
        if connection.in_transaction:
            try:
                connection.rollback()
            except Exception:
                pass
        logger.warning("Không cập nhật được gate_results cho writing_step #%s: %s", writing_step_id, exc)


def _classify_json_outcome_error_kind(
    res: ChatResult,
    json_parse_failed: bool,
    errors: list[dict[str, Any]],
) -> str | None:
    if not res.text.strip():
        return "empty_response"
    if res.finish_reason == "length":
        return "truncated_output"
    if json_parse_failed:
        return "invalid_json"
    if errors:
        return "gate_failed"
    return None


def call_role_json(
    connection: sqlite3.Connection,
    role: str,
    prompt: str | list[dict[str, Any]],
    preset: dict[str, Any],
    check: Callable[[dict[str, Any]], list[dict[str, Any]]],
    retry_prompt: str | None = None,
    writing_run_id: int | None = None,
    prompt_version: dict[str, int] | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    chapter_id: int | None = None,
    logged_prompt: str | list[dict[str, Any]] | None = None,
    *,
    book_id: int | None = None,
    packet_log: dict[str, Any] | None = None,
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Gọi vai trả một khối JSON, chạy hàm kiểm và gọi lại tối đa một lần nếu có lỗi."""
    if isinstance(prompt, str):
        base_messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    elif isinstance(prompt, list):
        base_messages = [dict(m) for m in prompt]
    else:
        raise ValueError("Đầu vào gọi AI không hợp lệ.")

    if logged_prompt is None:
        logged_base_messages: list[dict[str, Any]] | None = None
    elif isinstance(logged_prompt, str):
        logged_base_messages = [{"role": "user", "content": logged_prompt}]
    elif isinstance(logged_prompt, list):
        logged_base_messages = [dict(m) for m in logged_prompt]
    else:
        raise ValueError("Đầu vào nhật ký gọi AI không hợp lệ.")
    if config is None:
        config = load_config()

    effective_retry_prompt = _DEFAULT_RETRY_PROMPT if retry_prompt is None else retry_prompt
    attempt_counter: list[int] | None = [0] if writing_run_id is None else None

    res1, step1_id, log1 = _call_role_with_diagnostics(
        connection=connection,
        role=role,
        prompt=base_messages,
        preset=preset,
        writing_run_id=writing_run_id,
        stream=True,
        on_chunk=None,
        prompt_version=prompt_version,
        config=config,
        transport=transport,
        chapter_id=chapter_id,
        logged_prompt=logged_base_messages,
        book_id=book_id,
        packet_log=packet_log,
        stop_event=stop_event,
        _attempt_counter=attempt_counter,
        _defer_call_log=True,
    )
    from app.pipeline.json_normalize import repair_and_parse_json_object

    data1, parse_errors1, repairs1 = repair_and_parse_json_object(res1.text)
    json_parse_failed1 = bool(parse_errors1)
    errors1 = list(parse_errors1)
    if not errors1 and data1 is not None:
        errors1 = list(check(data1))
    if res1.finish_reason == "length":
        errors1 = list(errors1) + [
            {
                "code": "truncated",
                "message": "Kết quả bị cắt giữa chừng do chạm trần token đầu ra.",
            }
        ]

    ek1 = _classify_json_outcome_error_kind(res1, json_parse_failed1, errors1)
    _finalize_step_outcome(connection, step1_id, ek1, log1, config)

    if not errors1:
        gate_entry1: dict[str, Any] = {"gate": role, "result": "passed", "errors": []}
        if repairs1:
            gate_entry1["repairs"] = repairs1
        _update_gate_results(connection, step1_id, [gate_entry1])
        return {"data": data1, "result": "passed", "errors": []}

    retry_entry1: dict[str, Any] = {"gate": role, "result": "retried", "errors": errors1}
    if repairs1:
        retry_entry1["repairs"] = repairs1
    _update_gate_results(connection, step1_id, [retry_entry1])

    if writing_run_id is not None:
        from app.pipeline.writing_run import _get_stop_event

        ev = _get_stop_event(writing_run_id)
        if ev is not None:
            if ev.is_set():
                raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")
            row = connection.execute(
                "SELECT status FROM writing_run WHERE id = ?",
                (writing_run_id,),
            ).fetchone()
            if row is not None and str(row["status"]) == "error":
                raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")

    if stop_event is not None and stop_event.is_set():
        raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")

    retry_block = (
        effective_retry_prompt
        + "\n"
        + "\n".join("- " + str(err.get("message", "")) for err in errors1)
    )
    retry_messages: list[dict[str, Any]] = [
        *base_messages,
        {"role": "assistant", "content": res1.text},
        {"role": "user", "content": retry_block},
    ]
    logged_retry_messages: list[dict[str, Any]] | None = None
    if logged_base_messages is not None:
        logged_retry_messages = [
            *logged_base_messages,
            {"role": "assistant", "content": res1.text},
            {"role": "user", "content": retry_block},
        ]

    res2, step2_id, log2 = _call_role_with_diagnostics(
        connection=connection,
        role=role,
        prompt=retry_messages,
        preset=preset,
        writing_run_id=writing_run_id,
        stream=True,
        on_chunk=None,
        prompt_version=prompt_version,
        config=config,
        transport=transport,
        chapter_id=chapter_id,
        logged_prompt=logged_retry_messages,
        book_id=book_id,
        packet_log=packet_log,
        stop_event=stop_event,
        _attempt_counter=attempt_counter,
        _defer_call_log=True,
    )
    data2, parse_errors2, repairs2 = repair_and_parse_json_object(res2.text)
    json_parse_failed2 = bool(parse_errors2)
    errors2 = list(parse_errors2)
    if not errors2 and data2 is not None:
        errors2 = list(check(data2))
    if res2.finish_reason == "length":
        errors2 = list(errors2) + [
            {
                "code": "truncated",
                "message": "Kết quả bị cắt giữa chừng do chạm trần token đầu ra.",
            }
        ]
        data2 = None

    ek2 = _classify_json_outcome_error_kind(res2, json_parse_failed2, errors2)
    _finalize_step_outcome(connection, step2_id, ek2, log2, config)

    if not errors2:
        gate_entry2: dict[str, Any] = {"gate": role, "result": "retried", "errors": []}
        if repairs2:
            gate_entry2["repairs"] = repairs2
        _update_gate_results(connection, step2_id, [gate_entry2])
        return {"data": data2, "result": "retried", "errors": []}

    fail_entry2: dict[str, Any] = {"gate": role, "result": "fell_back", "errors": errors2}
    if repairs2:
        fail_entry2["repairs"] = repairs2
    _update_gate_results(connection, step2_id, [fail_entry2])
    return {"data": data2, "result": "fell_back", "errors": errors2}


def _row_to_step_dict(row: sqlite3.Row, include_io: bool) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": row["id"],
        "writing_run_id": row["writing_run_id"],
        "role": row["role"],
        "model": row["model"],
        "input_tokens": row["input_tokens"],
        "output_tokens": row["output_tokens"],
        "cached_input_tokens": row["cached_input_tokens"],
        "reasoning_tokens": row["reasoning_tokens"],
        "finish_reason": row["finish_reason"],
        "elapsed_ms": row["elapsed_ms"],
        "error": row["error"],
        "attempt_index": row["attempt_index"],
        "first_token_ms": row["first_token_ms"],
        "max_output_tokens_sent": row["max_output_tokens_sent"],
        "max_output_tokens_source": row["max_output_tokens_source"],
        "error_kind": row["error_kind"],
        "prompt_version": json.loads(row["prompt_version"]),
        "switches_json": json.loads(row["switches_json"]),
        "gate_results_json": json.loads(row["gate_results_json"]),
        "packet_log_json": (
            json.loads(row["packet_log_json"])
            if row["packet_log_json"] is not None
            else None
        ),
        "created_at": row["created_at"],
        "book_id": row["book_id"],
        "chapter_id": row["chapter_id"],
        "chapter_number": row["chapter_number"],
        "chapter_title": row["chapter_title"],
    }
    if include_io:
        item["input_json"] = json.loads(row["input_json"])
        item["output_text"] = row["output_text"]
    return item


def list_writing_steps(
    connection: sqlite3.Connection,
    book_id: int | None = None,
    chapter_id: int | None = None,
    before_id: int | None = None,
) -> list[dict[str, Any]]:
    """Liệt kê nhật ký bước chạy (tối đa 500 dòng, mới trước), không kèm input_json và output_text.

    before_id: chỉ lấy các lần gọi có mã nhỏ hơn, để đọc tiếp phần cũ.
    """
    conditions: list[str] = []
    params: list[Any] = []
    if chapter_id is not None:
        conditions.append("COALESCE(ws.chapter_id, wr.chapter_id) = ?")
        params.append(chapter_id)
    if book_id is not None:
        conditions.append("COALESCE(ws.book_id, c.book_id) = ?")
        params.append(book_id)
    if before_id is not None:
        conditions.append("ws.id < ?")
        params.append(before_id)

    where_clause = f"WHERE {' AND '.join(conditions)} " if conditions else ""
    params.append(_MAX_LIST_WRITING_STEPS)

    rows = connection.execute(
        "SELECT ws.id, ws.writing_run_id, ws.role, ws.model, "
        "ws.input_tokens, ws.output_tokens, ws.cached_input_tokens, ws.reasoning_tokens, "
        "ws.finish_reason, ws.elapsed_ms, ws.error, "
        "ws.attempt_index, ws.first_token_ms, ws.max_output_tokens_sent, "
        "ws.max_output_tokens_source, ws.error_kind, "
        "ws.prompt_version, ws.switches_json, ws.gate_results_json, ws.packet_log_json, ws.created_at, "
        "COALESCE(ws.book_id, c.book_id) AS book_id, COALESCE(ws.chapter_id, wr.chapter_id) AS chapter_id, "
        "c.number AS chapter_number, c.title AS chapter_title "
        "FROM writing_step ws "
        "LEFT JOIN writing_run wr ON ws.writing_run_id = wr.id "
        "LEFT JOIN chapter c ON COALESCE(ws.chapter_id, wr.chapter_id) = c.id "
        f"{where_clause}"
        "ORDER BY ws.id DESC LIMIT ?",
        tuple(params),
    ).fetchall()
    return [_row_to_step_dict(row, include_io=False) for row in rows]


def get_writing_step(
    connection: sqlite3.Connection,
    writing_step_id: int,
) -> dict[str, Any]:
    """Đọc chi tiết một bước chạy kèm input_json (đã parse) và output_text."""
    row = connection.execute(
        "SELECT ws.id, ws.writing_run_id, ws.role, ws.model, "
        "ws.input_json, ws.output_text, "
        "ws.input_tokens, ws.output_tokens, ws.cached_input_tokens, ws.reasoning_tokens, "
        "ws.finish_reason, ws.elapsed_ms, ws.error, "
        "ws.attempt_index, ws.first_token_ms, ws.max_output_tokens_sent, "
        "ws.max_output_tokens_source, ws.error_kind, "
        "ws.prompt_version, ws.switches_json, ws.gate_results_json, ws.packet_log_json, ws.created_at, "
        "COALESCE(ws.book_id, c.book_id) AS book_id, COALESCE(ws.chapter_id, wr.chapter_id) AS chapter_id, "
        "c.number AS chapter_number, c.title AS chapter_title "
        "FROM writing_step ws "
        "LEFT JOIN writing_run wr ON ws.writing_run_id = wr.id "
        "LEFT JOIN chapter c ON COALESCE(ws.chapter_id, wr.chapter_id) = c.id "
        "WHERE ws.id = ?",
        (writing_step_id,),
    ).fetchone()
    if row is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy bước chạy có id={writing_step_id}."),
            "er_not_found",
            {"thing_key": "er_thing_step"},
        )
    return _row_to_step_dict(row, include_io=True)


def _sum_optional_ints(values: list[int | None]) -> int | None:
    present = [int(v) for v in values if v is not None]
    if not present:
        return None
    return sum(present)


def _pick_latest_created_at(values: list[str | None]) -> str | None:
    best_raw: str | None = None
    best_key: tuple[int, float, str] | None = None
    for val in values:
        if not val:
            continue
        raw = str(val)
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            key = (1, dt.timestamp(), raw)
        except Exception:
            key = (0, 0.0, raw)
        if best_key is None or key > best_key:
            best_key = key
            best_raw = raw
    return best_raw


def _aggregate_token_rows(rows: list[sqlite3.Row]) -> dict[str, Any]:
    missing_calls = sum(
        1
        for r in rows
        if r["input_tokens"] is None or r["output_tokens"] is None
    )
    error_calls = sum(
        1
        for r in rows
        if bool(str(r["error"] or "").strip()) or bool(str(r["error_kind"] or "").strip())
    )
    last_call_at = _pick_latest_created_at([r["created_at"] for r in rows])
    return {
        "call_count": len(rows),
        "input_tokens": _sum_optional_ints([r["input_tokens"] for r in rows]),
        "output_tokens": _sum_optional_ints([r["output_tokens"] for r in rows]),
        "reasoning_tokens": _sum_optional_ints([r["reasoning_tokens"] for r in rows]),
        "cached_input_tokens": _sum_optional_ints([r["cached_input_tokens"] for r in rows]),
        "elapsed_ms": _sum_optional_ints([r["elapsed_ms"] for r in rows]),
        "missing_token_calls": missing_calls,
        "error_call_count": error_calls,
        "last_call_at": last_call_at,
    }


def get_chapter_token_usage(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> dict[str, Any]:
    """Cộng số lần gọi thật và token theo từng vai cùng dòng tổng cho một chương."""
    chap_row = connection.execute(
        "SELECT id, number, title FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if chap_row is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    rows = connection.execute(
        "SELECT ws.role, ws.input_tokens, ws.output_tokens, "
        "ws.cached_input_tokens, ws.reasoning_tokens, ws.elapsed_ms, "
        "ws.error, ws.error_kind, ws.created_at "
        "FROM writing_step ws "
        "LEFT JOIN writing_run wr ON ws.writing_run_id = wr.id "
        "WHERE COALESCE(ws.chapter_id, wr.chapter_id) = ? "
        "ORDER BY ws.id ASC",
        (chapter_id,),
    ).fetchall()

    by_role: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        by_role.setdefault(str(row["role"]), []).append(row)

    order_index = {name: idx for idx, name in enumerate(_ROLE_USAGE_ORDER)}
    sorted_roles = sorted(
        by_role.keys(),
        key=lambda r: (order_index.get(r, len(_ROLE_USAGE_ORDER)), r),
    )

    role_items: list[dict[str, Any]] = []
    for role_name in sorted_roles:
        agg = _aggregate_token_rows(by_role[role_name])
        agg["role"] = role_name
        role_items.append(agg)

    total = _aggregate_token_rows(list(rows))
    missing_total = total["missing_token_calls"]
    total["missing_note"] = (
        f"thiếu số ở {missing_total} lần gọi" if missing_total > 0 else ""
    )

    return {
        "chapter_id": int(chap_row["id"]),
        "chapter_number": int(chap_row["number"]),
        "chapter_title": str(chap_row["title"]),
        "roles": role_items,
        "total": total,
    }


def _get_book_token_usage(
    connection: sqlite3.Connection,
    book_id: int,
) -> dict[str, Any]:
    """Cộng số lần gọi thật, token và thời gian cho cả cuốn sách (chỉ đọc)."""
    book_row = connection.execute(
        "SELECT id FROM book WHERE id = ?",
        (book_id,),
    ).fetchone()
    if book_row is None:
        from app.api import _tag_error

        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    rows = connection.execute(
        "SELECT ws.role, ws.input_tokens, ws.output_tokens, "
        "ws.cached_input_tokens, ws.reasoning_tokens, ws.elapsed_ms, "
        "ws.error, ws.error_kind, ws.created_at, "
        "COALESCE(ws.chapter_id, wr.chapter_id) AS chapter_id, "
        "c.number AS chapter_number, c.title AS chapter_title "
        "FROM writing_step ws "
        "LEFT JOIN writing_run wr ON ws.writing_run_id = wr.id "
        "LEFT JOIN chapter c ON COALESCE(ws.chapter_id, wr.chapter_id) = c.id "
        "WHERE COALESCE(ws.book_id, c.book_id) = ? "
        "ORDER BY ws.id ASC",
        (book_id,),
    ).fetchall()

    by_role: dict[str, list[sqlite3.Row]] = {}
    by_chapter: dict[int, tuple[int, str, list[sqlite3.Row]]] = {}
    for row in rows:
        by_role.setdefault(str(row["role"]), []).append(row)
        raw_cid = row["chapter_id"]
        raw_cnum = row["chapter_number"]
        if raw_cid is not None and raw_cnum is not None:
            cid = int(raw_cid)
            if cid not in by_chapter:
                by_chapter[cid] = (int(raw_cnum), str(row["chapter_title"] or ""), [])
            by_chapter[cid][2].append(row)

    order_index = {name: idx for idx, name in enumerate(_ROLE_USAGE_ORDER)}
    sorted_roles = sorted(
        by_role.keys(),
        key=lambda r: (order_index.get(r, len(_ROLE_USAGE_ORDER)), r),
    )

    role_items: list[dict[str, Any]] = []
    for role_name in sorted_roles:
        agg = _aggregate_token_rows(by_role[role_name])
        agg["role"] = role_name
        role_items.append(agg)

    chapter_items: list[dict[str, Any]] = []
    for cid, (cnum, ctitle, c_rows) in sorted(
        by_chapter.items(),
        key=lambda item: (item[1][0], item[0]),
    ):
        agg = _aggregate_token_rows(c_rows)
        chapter_items.append(
            {
                "chapter_id": cid,
                "chapter_number": cnum,
                "chapter_title": ctitle,
                **agg,
            }
        )

    total = _aggregate_token_rows(list(rows))
    return {
        "book_id": int(book_row["id"]),
        "total": total,
        "roles": role_items,
        "chapters": chapter_items,
        "last_call_at": total["last_call_at"],
    }


def _get_all_books_token_usage(
    connection: sqlite3.Connection,
    days: int = 30,
) -> dict[str, Any]:
    """Cộng số lần gọi AI và token trong N ngày gần đây cho từng sách chưa xóa."""
    if isinstance(days, bool) or not isinstance(days, int) or not (1 <= days <= 365):
        raise ValueError("Tham số days phải là số nguyên từ 1 đến 365.")

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    books = connection.execute(
        "SELECT id, title FROM book WHERE deleted = 0 ORDER BY id ASC"
    ).fetchall()

    rows = connection.execute(
        "SELECT COALESCE(ws.book_id, c.book_id) AS resolved_book_id, "
        "ws.input_tokens, ws.output_tokens, ws.cached_input_tokens, "
        "ws.reasoning_tokens, ws.elapsed_ms, ws.error, ws.error_kind, ws.created_at "
        "FROM writing_step ws "
        "LEFT JOIN writing_run wr ON ws.writing_run_id = wr.id "
        "LEFT JOIN chapter c ON COALESCE(ws.chapter_id, wr.chapter_id) = c.id "
        "WHERE COALESCE(ws.book_id, c.book_id) IS NOT NULL "
        "ORDER BY ws.id ASC"
    ).fetchall()

    by_book: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        raw_created = row["created_at"]
        if not raw_created:
            continue
        try:
            dt = datetime.fromisoformat(str(raw_created).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if dt < cutoff:
            continue
        bid = int(row["resolved_book_id"])
        by_book.setdefault(bid, []).append(row)

    items: list[dict[str, Any]] = []
    for book_row in books:
        bid = int(book_row["id"])
        title = str(book_row["title"] or "")
        book_rows = by_book.get(bid, [])
        agg = _aggregate_token_rows(book_rows)
        if not book_rows:
            agg["input_tokens"] = 0
            agg["output_tokens"] = 0
            agg["reasoning_tokens"] = 0
            agg["cached_input_tokens"] = 0
            agg["elapsed_ms"] = 0
        items.append({"book_id": bid, "title": title, **agg})

    return {"books": items}
