"""Hàm dựng nhịp dàn ý và beats_plan khuôn bản 4 dùng chung cho các test."""

from typing import Any

_UNSET = object()


def make_beat(
    setup: str,
    *,
    mode: str | None = None,
    outcome: Any = _UNSET,
    aim: str | None = None,
    wants: list[dict[str, str]] | None = None,
    kind: str | None = None,
    actors: list[str] | None = None,
    because: str = "",
    threads: list[str] | None = None,
    debt_actions: list[dict[str, Any]] | None = None,
    reveals: list[dict[str, Any]] | None = None,
    relies_on: list[dict[str, Any]] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Dựng một nhịp chuẩn khuôn bản 4 (tự chọn fixed nếu có reveals/threads/partial/payoff)."""
    threads_val = [] if threads is None else threads
    debt_actions_val = [] if debt_actions is None else debt_actions
    reveals_val = [] if reveals is None else reveals
    relies_on_val = [] if relies_on is None else relies_on

    has_fixed_marker = (
        bool(reveals_val)
        or bool(threads_val)
        or any(
            isinstance(act, dict) and act.get("action") in ("partial", "payoff")
            for act in debt_actions_val
        )
    )
    resolved_mode = (
        mode if mode is not None else ("fixed" if has_fixed_marker else "open")
    )

    if outcome is _UNSET:
        resolved_outcome = (
            "Kết quả của nhịp được chốt rõ." if resolved_mode == "fixed" else None
        )
    else:
        resolved_outcome = outcome

    beat: dict[str, Any] = {
        "mode": resolved_mode,
        "setup": setup,
        "wants": [] if wants is None else wants,
        "outcome": resolved_outcome,
        "aim": aim,
        "actors": [] if actors is None else actors,
        "because": because,
        "threads": threads_val,
        "debt_actions": debt_actions_val,
        "reveals": reveals_val,
        "relies_on": relies_on_val,
    }
    if kind is not None:
        beat["kind"] = kind
    beat.update(extra)
    return beat


def make_beats_plan(
    count: int = 2,
    prefix: str = "Diễn biến nhịp",
) -> list[dict[str, Any]]:
    """Dựng danh sách beats_plan mẫu cho một cảnh trong bản giao giả."""
    return [
        {
            "beat": idx,
            "how": f"{prefix} {idx}.",
            "basis": f"Dựa vào thẻ nhân vật và tình huống ở nhịp {idx}.",
        }
        for idx in range(1, count + 1)
    ]
