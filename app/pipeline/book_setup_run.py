"""Lượt gọi AI của nơi thiết lập sách: mỗi sách một lượt, chạy tiếp khi tác giả rời màn, dừng được."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
import sqlite3
import threading
from typing import Any

import httpx

from app.ai_gateway import AIGatewayStoppedError
from app.api import _extract_error_meta, _tag_error
from app.context_pack.builder import (
    _CULTURAL_SPHERE_LABELS,
    _STORY_ELEMENT_LABELS,
    _TEMPORAL_ERA_LABELS,
    _WORLD_RULE_MODE_LABELS,
)
from app.pipeline.action_lock import ACTION_BUSY_MESSAGE, ActionInProgressError
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.pipeline.writing_run import _db_identity
from app.pipeline.writing_step import call_role_json
from app.preset import get_effective_preset
from app.world import list_setup_answers


class BookSetupAIError(ValueError):
    """AI trả lời sai khuôn hoặc dở dang hai lần (API trả 502)."""


@dataclass
class BookSetupRun:
    role: str
    scenes: bool = False
    started_at: str = ""
    request_note: str = ""
    # Chỉ gợi ý lại phần sức mạnh (setting_suggest).
    power_only: bool = False
    # Người đang được viết hồ sơ (card_suggest).
    character_id: int | None = None
    stop_event: threading.Event = field(default_factory=threading.Event)

    def switch_role(self, role: str, *, scenes: bool = False) -> None:
        """Bắt đầu đếm giây lại cho vai sắp gọi."""
        self.role = role
        self.scenes = scenes
        self.started_at = datetime.now().astimezone().isoformat(timespec="milliseconds")


# Chỉ giữ trong bộ nhớ: tắt máy chủ thì lượt đang chạy mất, phần tác giả đã viết vẫn ở book_setup.
_LOCK = threading.Lock()
_RUNS: dict[tuple[str, int], BookSetupRun] = {}
_ERRORS: dict[tuple[str, int], dict[str, Any]] = {}


@contextmanager
def hold_book_setup_run(
    connection: sqlite3.Connection,
    book_id: int,
    role: str,
    *,
    request_note: str = "",
    power_only: bool = False,
    character_id: int | None = None,
) -> Iterator[BookSetupRun]:
    """Giữ chỗ một lượt AI của sách; lỗi thì nhớ lại để màn mở sau vẫn báo được."""
    key = (_db_identity(connection), book_id)
    run = BookSetupRun(
        role, request_note=request_note, power_only=power_only, character_id=character_id
    )
    run.switch_role(role)
    with _LOCK:
        if key in _RUNS:
            raise ActionInProgressError(ACTION_BUSY_MESSAGE)
        _RUNS[key] = run
        _ERRORS.pop(key, None)
    error: dict[str, Any] | None = None
    try:
        yield run
    except AIGatewayStoppedError:
        raise
    except Exception as err:
        code, params, error_kind = _extract_error_meta(err)
        error = {
            "role": run.role,
            "scenes": run.scenes,
            "request_note": run.request_note,
            "power_only": run.power_only,
            "character_id": run.character_id,
            "detail": str(getattr(err, "detail", err)),
            "code": code,
            "params": params,
            "error_kind": error_kind,
        }
        raise
    finally:
        with _LOCK:
            # Tác giả đã bấm Dừng (và có thể đã xin lượt mới) thì chỗ này không còn là của lượt cũ.
            if _RUNS.get(key) is run:
                del _RUNS[key]
                if error is not None:
                    _ERRORS[key] = error


def save_unless_stopped(run: BookSetupRun, save: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Ghi kết quả, trừ khi tác giả đã bấm Dừng trong lúc AI trả lời."""
    with _LOCK:
        if run.stop_event.is_set():
            raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")
        return save()


def stop_book_setup_run(connection: sqlite3.Connection, book_id: int) -> None:
    """Dừng lượt AI đang chạy của sách và bỏ lời báo lỗi cũ, nếu có."""
    key = (_db_identity(connection), book_id)
    with _LOCK:
        run = _RUNS.pop(key, None)
        if run is not None:
            run.stop_event.set()
        _ERRORS.pop(key, None)


def forget_book_setup_error(connection: sqlite3.Connection, book_id: int) -> None:
    """Tác giả đã làm tiếp việc khác thì lời báo lỗi cũ không còn cần nhắc.

    Lỗi viết hồ sơ và lỗi chia chặng hiện ngay trong thẻ ấy, nên giữ tới lần nhờ AI kế tiếp.
    """
    key = (_db_identity(connection), book_id)
    with _LOCK:
        if key in _ERRORS and _ERRORS[key]["role"] not in ("card_suggest", "plan_unit"):
            del _ERRORS[key]


def read_book_setup_ai_state(connection: sqlite3.Connection, book_id: int) -> dict[str, Any]:
    """Việc AI đang làm cho sách (ai_run) và lỗi của lần gọi gần nhất (ai_error)."""
    key = (_db_identity(connection), book_id)
    with _LOCK:
        run = _RUNS.get(key)
        return {
            "ai_run": run
            and {
                "role": run.role,
                "scenes": run.scenes,
                "power_only": run.power_only,
                "started_at": run.started_at,
                "character_id": run.character_id,
            },
            "ai_error": _ERRORS.get(key),
        }


def _label_setting_answer(labels: dict[str, str], value: str | None) -> str:
    return labels[value] if value else "chưa biết"


def build_setup_input_blocks(setup: dict[str, Any]) -> list[str]:
    """Phần tác giả đã nói: chữ ở ô ý tưởng, bốn câu bối cảnh, các câu đã trả lời."""
    choice = setup["setting_choice_json"]
    elements = choice["story_elements"]
    if elements:
        elements_text = ", ".join(_STORY_ELEMENT_LABELS[value] for value in elements)
    else:
        elements_text = "chưa biết" if elements is None else "Không có"
    blocks = [
        "## Tác giả viết\n" + (setup["author_text"].strip() or "(Tác giả chưa viết gì.)"),
        "## Bối cảnh tác giả đã chọn\n"
        f"- Nếp sống: {_label_setting_answer(_CULTURAL_SPHERE_LABELS, choice['cultural_sphere'])}\n"
        f"- Thời đại: {_label_setting_answer(_TEMPORAL_ERA_LABELS, choice['temporal_era'])}\n"
        f"- Sức mạnh: {_label_setting_answer(_WORLD_RULE_MODE_LABELS, choice['world_rule_mode'])}\n"
        f"- Điều đặc biệt: {elements_text}",
    ]
    answers = list_setup_answers(setup)
    if answers:
        blocks.append(
            "## Các câu đã hỏi và trả lời\n"
            + "\n".join(f"- Hỏi: {item['question']}\n  Trả lời: {item['answer']}" for item in answers)
        )
    return blocks


def _build_author_note_blocks(setup: dict[str, Any]) -> list[str]:
    """Lời tác giả nói thêm lúc chọn hướng; không có thì không có khối nào."""
    note = setup["author_note"].strip()
    return ["## Tác giả nói thêm khi chọn\n" + note] if note else []


def call_setup_role(
    connection: sqlite3.Connection,
    book_id: int,
    run: BookSetupRun,
    blocks: list[str],
    check: Callable[[dict[str, Any]], list[dict[str, Any]]],
    *,
    config: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
    max_output_tokens: int | None = None,
) -> dict[str, Any]:
    """Gọi một vai của nơi thiết lập, trả khối JSON đã qua hàm kiểm."""
    preset = get_effective_preset(connection, book_id)
    if max_output_tokens is not None:
        caps = preset["role_max_output_tokens"]
        preset = {
            **preset,
            "role_max_output_tokens": {**caps, run.role: caps.get(run.role) or max_output_tokens},
        }
    prompt, version = load_prompt_file(f"{run.role}.md")
    result = call_role_json(
        connection,
        run.role,
        [
            {"role": "system", "content": build_role_prompt(run.role, [prompt], preset)},
            {"role": "user", "content": "\n\n".join(blocks)},
        ],
        preset,
        check,
        prompt_version={run.role: version},
        config=config,
        transport=transport,
        book_id=book_id,
        stop_event=run.stop_event,
    )
    if result["result"] == "fell_back":
        reasons = "; ".join(str(err["message"]) for err in result["errors"])
        raise _tag_error(
            BookSetupAIError(f"{run.role}: đã gọi lại một lần mà vẫn hỏng. {reasons}"),
            "bs_ai_incomplete",
        )
    return result["data"]


def clean_text(value: Any) -> str:
    """Chữ AI trả về, đã bỏ khoảng trắng hai đầu; không phải chữ thì là rỗng."""
    return value.strip() if isinstance(value, str) else ""
