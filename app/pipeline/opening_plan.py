"""Nhờ AI chia hồi một thành các chặng ở nơi thiết lập sách: dùng lại plan_unit (GĐ8d 8d.4)."""

from collections.abc import Callable
import sqlite3
from typing import Any

import httpx

from app.pipeline.book_setup_run import BookSetupRun, save_unless_stopped
from app.pipeline.plan_unit import _build_hidden_thread_payoff_lines, suggest_plot_unit_plan
from app.world import get_book_setup
from app.world.book_setup import prepare_opening, save_opening_plan


def suggest_opening_plan(
    connection: sqlite3.Connection,
    book_id: int,
    run: BookSetupRun,
    config: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Ghi hồi một vào mục Cốt truyện rồi nhờ AI chia chặng; kết quả chờ tác giả ở nơi thiết lập."""
    act_id, basis = prepare_opening(connection, book_id)

    def save(write: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        def store() -> dict[str, Any]:
            suggestion = write()
            payoff_plans = [
                "\n".join(_build_hidden_thread_payoff_lines(item))
                for item in suggestion["hidden_threads"]
            ]
            save_opening_plan(connection, book_id, suggestion, payoff_plans, basis)
            return suggestion

        return save_unless_stopped(run, store)

    suggest_plot_unit_plan(
        connection, act_id, config, transport, stop_event=run.stop_event, save=save
    )
    return get_book_setup(connection, book_id)
