"""Bộ kiểm thử GĐ5 5.5: nhận chữ từng phần, lọc suy nghĩ, cổng cắt/quá giờ, thử lại, dừng, đếm lần gọi, một cổng và cửa sổ ngữ cảnh."""

from __future__ import annotations

import ast
import copy
import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.ai_gateway import AIGatewayError, AIGatewayStoppedError, call_chat
from app.config import ConfigError, load_config
from app.main import create_app
from app.pipeline import (
    approve_outline,
    consolidate_plot_unit,
    create_writing_run,
    get_chapter_plan,
    get_writing_run,
    list_writing_steps,
    resume_writing_run,
    run_brief,
    run_refine_step,
    run_summarize,
    run_update_state,
    stop_writing_run,
    suggest_character_card,
    suggest_plot_unit_plan,
)
from app.pipeline import refine as refine_module
from app.pipeline.writing_run import _run_outline_step
from app.pipeline.draft import _run_drafting_step
from app.preset import DEFAULT_PRESET, update_preset
from app.storage import (
    create_book,
    create_chapter,
    list_chapter_versions,
    open_database,
    save_chapter_content,
)
from app.world import (
    close_plot_unit,
    create_character,
    create_plot_unit,
    create_state_row,
    list_state_rows,
    load_character_card_schema,
    set_chapter_plot_unit,
)
from tests.beats_helpers import make_beat

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_config(
    *,
    retry_count: int = 1,
    fallback_model: str = "",
    first_token_timeout_s: float = 5.0,
    stream_gap_timeout_s: float = 2.0,
    context_window_tokens: int | None = None,
    fallback_window_tokens: int | None = None,
    max_output_tokens: int = 512,
) -> dict[str, Any]:
    primary_entry: dict[str, Any] = {
        "name": "model-chinh",
        "provider": "mock",
        "max_output_tokens": max_output_tokens,
    }
    if context_window_tokens is not None:
        primary_entry["context_window_tokens"] = context_window_tokens

    fallback_entry: dict[str, Any] = {
        "name": "model-du-phong",
        "provider": "mock",
        "max_output_tokens": max_output_tokens,
    }
    if fallback_window_tokens is not None:
        fallback_entry["context_window_tokens"] = fallback_window_tokens

    return {
        "connection": {
            "first_token_timeout_s": first_token_timeout_s,
            "stream_gap_timeout_s": stream_gap_timeout_s,
            "retry_count": retry_count,
        },
        "defaults": {
            "chat_model": "model-chinh",
            "fallback_model": fallback_model,
            "embedding_model": "",
        },
        "provider": [
            {
                "name": "mock",
                "kind": "openai_compatible",
                "base_url": "https://mock.local/v1",
                "api_key": "sk-test-nv05",
            }
        ],
        "model": [primary_entry, fallback_entry],
    }


def _sse_bytes(
    parts: list[str],
    *,
    finish_reason: str = "stop",
    usage: dict[str, Any] | None = None,
) -> bytes:
    lines: list[str] = []
    if not parts:
        payload: dict[str, Any] = {
            "choices": [{"delta": {"content": ""}, "finish_reason": finish_reason}],
        }
        if usage is not None:
            payload["usage"] = usage
        lines.append(f"data: {json.dumps(payload, ensure_ascii=False)}\n\n")
    else:
        for idx, part in enumerate(parts):
            is_last = idx == len(parts) - 1
            payload = {
                "choices": [
                    {
                        "delta": {"content": part},
                        "finish_reason": finish_reason if is_last else None,
                    }
                ],
            }
            if is_last and usage is not None:
                payload["usage"] = usage
            lines.append(f"data: {json.dumps(payload, ensure_ascii=False)}\n\n")
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


def _split_chunks(text: str, size: int = 17) -> list[str]:
    if not text:
        return [""]
    return [text[i : i + size] for i in range(0, len(text), size)]


class _SlowDisconnectStream(httpx.SyncByteStream):
    """Stream SSE giả phát từng mảnh có trễ và tùy chọn đứt kết nối hoặc treo."""

    def __init__(
        self,
        parts: list[tuple[float, str]],
        *,
        finish_reason: str = "stop",
        fail_after: bool = False,
        fail_before: Exception | None = None,
        trailing_sleep_s: float = 0.0,
    ) -> None:
        self._parts = parts
        self._finish_reason = finish_reason
        self._fail_after = fail_after
        self._fail_before = fail_before
        self._trailing_sleep_s = trailing_sleep_s
        self._closed = False

    def close(self) -> None:
        self._closed = True

    def __iter__(self):
        if self._fail_before is not None:
            raise self._fail_before
        for idx, (delay_s, text) in enumerate(self._parts):
            if self._closed:
                return
            if delay_s > 0:
                deadline = time.perf_counter() + delay_s
                while not self._closed and time.perf_counter() < deadline:
                    time.sleep(min(0.02, max(0.0, deadline - time.perf_counter())))
            if self._closed:
                return
            is_last = (idx == len(self._parts) - 1) and not self._fail_after and self._trailing_sleep_s <= 0
            payload = {
                "choices": [
                    {
                        "delta": {"content": text},
                        "finish_reason": self._finish_reason if is_last else None,
                    }
                ]
            }
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
        if self._trailing_sleep_s > 0:
            deadline = time.perf_counter() + self._trailing_sleep_s
            while not self._closed and time.perf_counter() < deadline:
                time.sleep(min(0.02, max(0.0, deadline - time.perf_counter())))
            if self._closed:
                return
        if self._fail_after:
            raise httpx.ReadError("Đứt kết nối giữa chừng")
        yield b"data: [DONE]\n\n"


def _make_queued_transport(responses: list[dict[str, Any]]):
    recorded: list[dict[str, Any]] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise AssertionError("Hết câu trả lời trong hàng đợi MockTransport.")
        spec = queue.pop(0)
        if "raise" in spec:
            exc = spec["raise"]
            if callable(exc):
                raise exc(request)
            raise exc
        status = int(spec.get("status", 200))
        headers = dict(spec.get("headers") or {})
        if status != 200:
            return httpx.Response(status, text=spec.get("text", f"HTTP {status}"), headers=headers)
        if "stream_obj" in spec:
            return httpx.Response(200, stream=spec["stream_obj"], headers={"content-type": "text/event-stream", **headers})
        usage = spec.get("usage", {"prompt_tokens": 50, "completion_tokens": 25})
        if not body.get("stream"):
            text_val = "".join(spec["parts"]) if spec.get("parts") is not None else str(spec.get("content", ""))
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": text_val},
                            "finish_reason": str(spec.get("finish_reason", "stop")),
                        }
                    ],
                    "usage": usage,
                },
                headers=headers,
            )
        parts = spec.get("parts")
        if parts is None:
            parts = [str(spec.get("content", ""))]
        content_bytes = _sse_bytes(
            list(parts),
            finish_reason=str(spec.get("finish_reason", "stop")),
            usage=usage,
        )
        return httpx.Response(
            200,
            content=content_bytes,
            headers={"content-type": "text/event-stream", **headers},
        )

    return httpx.MockTransport(handler), recorded


def _sample_outline(char_ref: str, *, closes_act: bool = False) -> dict[str, Any]:
    return {
        "chapter_goal": "Lan kiểm tra bến tàu tìm manh mối.",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": "Ngay hôm sau"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Bến đò cũ",
                "pov": char_ref,
                "present": [char_ref],
                "purpose": "Lan tới bến đò tìm chiếc hòm.",
                "beats": [
                    make_beat(
                        "Lan tới bến đò nhìn quanh tìm dấu vết",
                        actors=[char_ref],
                        because="Muốn biết ai vừa rời bến",
                    ),
                    make_beat(
                        "Lan nhặt được chiếc chìa đồng dưới bậc đá",
                        actors=[char_ref],
                        because="Thấy ánh kim lóe lên dưới rêu",
                    ),
                ],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Nhà trọ ven sông",
                "pov": char_ref,
                "present": [char_ref],
                "purpose": "Lan kiểm tra lại manh mối.",
                "beats": [
                    make_beat(
                        "Lan lau sạch chiếc chìa đồng trên bàn gỗ",
                        actors=[char_ref],
                        because="Xem ký hiệu khắc trên chuôi chìa",
                    ),
                    make_beat(
                        "Lan giấu chiếc chìa vào ngăn bí mật",
                        actors=[char_ref],
                        because="Phòng người khác lục tìm",
                    ),
                ],
            },
        ],
        "ends_on": {"kind": "quyết định", "text": "Lan giữ chìa đồng chờ tối kiểm tra kho."},
        "recall_queries": ["Chiếc chìa đồng là của ai?"],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": closes_act,
        },
    }


def _sample_brief(char_ref: str) -> dict[str, Any]:
    return {
        "frame": {"now": "Sáng sớm", "continues_from": ""},
        "scenes": [
            {
                "scene_index": 1,
                "setting": "Bến đò cũ phủ sương mỏng.",
                "pov": {"character": char_ref, "preoccupied_with": "chiếc chìa đồng"},
                "background": "Bến vắng người qua lại.",
                "people": [
                    {"character": char_ref, "presence": "main", "now": "thận trọng"},
                ],
                "callbacks": [],
                "must": [],
                "beats_plan": [
                    {"beat": 1, "how": "Lan quan sát bậc đá ướt.", "basis": "Tính cách cẩn trọng."},
                    {"beat": 2, "how": "Lan nhặt chiếc chìa đồng.", "basis": "Chú ý chi tiết nhỏ."},
                ],
            },
            {
                "scene_index": 2,
                "setting": "Phòng trọ buổi chiều.",
                "pov": {"character": char_ref, "preoccupied_with": "ký hiệu trên chìa"},
                "background": "Yên tĩnh.",
                "people": [
                    {"character": char_ref, "presence": "main", "now": "tập trung"},
                ],
                "callbacks": [],
                "must": [],
                "beats_plan": [
                    {"beat": 1, "how": "Lan lau sạch chìa đồng.", "basis": "Cẩn thận."},
                    {"beat": 2, "how": "Lan cất chìa vào ngăn bí mật.", "basis": "Giữ kín manh mối."},
                ],
            },
        ],
        "used_ids": [],
    }


_SAMPLE_CHAPTER_TEXT = (
    "Sương sớm phủ kín mặt sông trước bến đò cũ.\n\n"
    "Lan bước chậm xuống từng bậc đá ẩm ướt và cúi nhìn kẽ rêu xanh.\n\n"
    "Dưới mép nước, một chiếc chìa đồng nhỏ nằm lẫn giữa đám sỏi xám.\n\n"
    "Lan nhặt chiếc chìa lên, lau khô lớp bùn mỏng rồi cất kỹ vào túi áo."
)


def _sample_refined_text() -> str:
    return (
        "Sương sớm phủ trắng mặt sông trước bến đò cũ.\n\n"
        "Lan bước chậm xuống từng bậc đá ẩm ướt rồi cúi nhìn kẽ rêu xanh.\n\n"
        "Dưới mép nước, một chiếc chìa đồng nhỏ nằm lẫn giữa đám sỏi xám.\n\n"
        "Lan nhặt chiếc chìa lên, lau sạch lớp bùn mỏng rồi cất kỹ vào túi áo.\n\n"
        "===GHI CHÚ===\n"
        "(không)"
    )


def _sample_summary(char_ref: str) -> dict[str, Any]:
    return {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Bến đò cũ",
                "time_of_day": "morning",
                "time_expr": {
                    "text": "buổi sáng",
                    "anchor": "previous_chapter",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": [{"character": char_ref, "mode": "active"}],
                "summary": "Lan tìm thấy chiếc chìa đồng ở bến đò cũ.",
            }
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Lan nhặt được chiếc chìa đồng ở bến đò cũ.",
                "participants": [char_ref],
                "kind": "action",
                "quote": "Lan nhặt chiếc chìa lên, lau khô lớp bùn mỏng rồi cất kỹ vào túi áo.",
            }
        ],
        "chapter_summary": "Lan ra bến đò cũ và nhặt được chiếc chìa đồng.",
        "one_line": "Lan nhặt chiếc chìa đồng ở bến đò.",
        "new_names": [],
        "ends_at": {"location": "Bến đò cũ", "hanging": "Chiếc chìa mở ổ khóa nào?"},
    }


def _sample_update_state(char_ref: str) -> dict[str, Any]:
    return {
        "review": "Lan vừa có thêm manh mối chiếc chìa đồng.",
        "state_changes": [
            {
                "character": char_ref,
                "attr": "mood",
                "value": "cảnh giác nhưng quyết tâm",
            }
        ],
        "relation_changes": [],
        "goal_changes": [],
    }


def _sample_card_suggest() -> dict[str, Any]:
    schema = load_character_card_schema()
    base_fields = {str(f["key"]): f"Mô tả {f['key']}." for f in schema["fields"]}
    return {
        "routed": [],
        "filtered": [],
        "similar_to": [],
        "options": [
            {"summary": "Hướng 1", "fields": dict(base_fields)},
            {"summary": "Hướng 2", "fields": {k: f"Khác 2 {k}." for k in base_fields}},
            {"summary": "Hướng 3", "fields": {k: f"Khác 3 {k}." for k in base_fields}},
        ],
        "thin": {"identity": "Khung mỏng."},
    }


def _sample_plan_unit() -> dict[str, Any]:
    return {
        "stages": ["Tới bến đò", "Nhặt chìa đồng", "Mở hòm thư"],
        "turn_stage": 2,
        "cast": {"focus": [], "may_appear": [], "absent": []},
        "hidden_threads": [],
    }


def _sample_consolidate(char_ref: str) -> dict[str, Any]:
    return {
        "act_summary": "Lan tới bến đò cũ và tìm ra chiếc chìa đồng.",
        "character_now": [
            {"character": char_ref, "text": "Đang giữ chiếc chìa đồng mới nhặt."},
        ],
        "ledger_mismatch": [],
        "arc_so_far": "Lan đã có manh mối đầu tiên tại thị trấn.",
    }


def _seed_base(tmp_path: Path, name: str = "nv05.db") -> tuple[sqlite3.Connection, int, int, int, int, int]:
    conn = open_database(tmp_path / name)
    book = create_book(conn, "Truyện thử 5.5")
    book_id = int(book["id"])
    lan = create_character(
        conn,
        book_id,
        {"name": "Lan", "tier": "main", "core_json": {"identity": "Thám tử trẻ"}},
    )
    arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
    act = create_plot_unit(
        conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Hồi 1"}
    )
    conn.execute("UPDATE plot_unit SET status = 'active' WHERE id = ?", (act["id"],))
    conn.commit()
    ch = create_chapter(conn, book_id, "Chương 1")
    set_chapter_plot_unit(conn, int(ch["id"]), int(act["id"]))
    return conn, book_id, int(lan["id"]), int(arc["id"]), int(act["id"]), int(ch["id"])


# ---------------------------------------------------------------------------
# 5.2: Mọi vai đều nhận từng phần (stream=True) và cho kết quả giống hệt 1 mảnh
# ---------------------------------------------------------------------------


def test_5_2_all_nine_roles_stream_multi_chunk_matches_single_chunk(tmp_path: Path) -> None:
    cfg = _make_config(retry_count=0)

    def _run_role(role: str, multi: bool) -> Any:
        conn, book_id, lan_id, _arc_id, act_id, ch_id = _seed_base(
            tmp_path, f"role_{role}_{'m' if multi else 's'}.db"
        )
        char_ref = f"C-{lan_id}"
        try:
            if role == "outline":
                payload_text = json.dumps(_sample_outline(char_ref), ensure_ascii=False)
            elif role == "brief":
                payload_text = json.dumps(_sample_brief(char_ref), ensure_ascii=False)
            elif role == "draft":
                payload_text = _SAMPLE_CHAPTER_TEXT
            elif role == "refine":
                payload_text = _sample_refined_text()
            elif role == "summarize":
                payload_text = json.dumps(_sample_summary(char_ref), ensure_ascii=False)
            elif role == "update_state":
                payload_text = json.dumps(_sample_update_state(char_ref), ensure_ascii=False)
            elif role == "card_suggest":
                payload_text = json.dumps(_sample_card_suggest(), ensure_ascii=False)
            elif role == "plan_unit":
                payload_text = json.dumps(_sample_plan_unit(), ensure_ascii=False)
            else:
                payload_text = json.dumps(_sample_consolidate(char_ref), ensure_ascii=False)

            parts = _split_chunks(payload_text, size=13) if multi else [payload_text]
            transport, recorded = _make_queued_transport([{"parts": parts}])

            if role == "outline":
                cur = conn.execute(
                    "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
                    "VALUES (?, 'Tìm manh mối', 'outlining', '2026-12-10T10:00:00+07:00')",
                    (ch_id,),
                )
                writing_run_id = int(cur.lastrowid)
                conn.commit()
                run = get_writing_run(conn, writing_run_id)
                assert run is not None
                _run_outline_step(conn, run, None, cfg, transport)
                res: Any = list_writing_steps(conn, chapter_id=ch_id)[0]["gate_results_json"]
            elif role == "brief":
                conn.execute(
                    "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
                    "VALUES (?, ?, '2026-12-10T10:00:00+07:00', '2026-12-10T10:00:00+07:00')",
                    (ch_id, json.dumps(_sample_outline(char_ref), ensure_ascii=False)),
                )
                conn.commit()
                res = run_brief(conn, ch_id, config=cfg, transport=transport)
            elif role == "draft":
                conn.execute(
                    "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
                    "VALUES (?, ?, '2026-12-10T10:00:00+07:00', '2026-12-10T10:00:00+07:00')",
                    (ch_id, json.dumps(_sample_outline(char_ref), ensure_ascii=False)),
                )
                cur = conn.execute(
                    "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
                    "VALUES (?, 'Tìm manh mối', 'drafting', '2026-12-10T10:00:00+07:00')",
                    (ch_id,),
                )
                writing_run_id = int(cur.lastrowid)
                conn.commit()
                run = get_writing_run(conn, writing_run_id)
                assert run is not None
                _run_drafting_step(conn, run, None, cfg, transport)
                res = list_chapter_versions(conn, ch_id)[0]["content"]
            elif role == "refine":
                save_chapter_content(conn, ch_id, _SAMPLE_CHAPTER_TEXT, source="ai_draft")
                res = run_refine_step(conn, ch_id, force_refine=True, config=cfg, transport=transport)["result"]
                res = (res, list_chapter_versions(conn, ch_id)[0]["content"])
            elif role == "summarize":
                save_chapter_content(conn, ch_id, _SAMPLE_CHAPTER_TEXT, source="ai_draft")
                res = run_summarize(conn, ch_id, config=cfg, transport=transport)
            elif role == "update_state":
                ver = save_chapter_content(conn, ch_id, _SAMPLE_CHAPTER_TEXT, source="ai_draft")
                from app.pipeline import apply_summary

                apply_summary(conn, ch_id, int(ver["id"]), _sample_summary(char_ref))
                res = run_update_state(conn, ch_id, config=cfg, transport=transport)
                res = (res["dropped"], [r["value"] for r in list_state_rows(conn, book_id)])
            elif role == "card_suggest":
                res = suggest_character_card(
                    conn,
                    lan_id,
                    current_fields={},
                    author_text="Thám tử trẻ hay quan sát tỉ mỉ.",
                    config=cfg,
                    transport=transport,
                )["options"]
            elif role == "plan_unit":
                res = suggest_plot_unit_plan(conn, act_id, config=cfg, transport=transport)["stages"]
            else:
                save_chapter_content(conn, ch_id, _SAMPLE_CHAPTER_TEXT, source="manual")
                close_plot_unit(conn, act_id)
                out = consolidate_plot_unit(conn, act_id, config=cfg, transport=transport)
                res = (out["summary"], out["summary_so_far"], out["character_now"])

            assert len(recorded) == 1
            assert recorded[0]["stream"] is True
            return res
        finally:
            conn.close()

    for role_name in (
        "outline",
        "brief",
        "draft",
        "refine",
        "summarize",
        "update_state",
        "card_suggest",
        "plan_unit",
        "consolidate",
    ):
        single_out = _run_role(role_name, False)
        multi_out = _run_role(role_name, True)
        assert multi_out == single_out, f"Vai {role_name} lệch kết quả giữa 1 mảnh và nhiều mảnh."


# ---------------------------------------------------------------------------
# 5.3: Lọc thẻ <think>...</think>
# ---------------------------------------------------------------------------


def test_5_3_think_filter_split_tags_middle_unclosed_case_and_on_chunk(tmp_path: Path) -> None:
    cfg = _make_config(retry_count=0)

    # 1. <think> và </think> cắt đôi giữa các mảnh, ở giữa câu trả lời, giữ nguyên <THINK> viết hoa
    received: list[str] = []
    t1, _ = _make_queued_transport(
        [
            {
                "parts": [
                    "Mở đầu <thi",
                    "nk>suy nghĩ bí mật</th",
                    "ink> giữa <think>ẩn tiếp</think> và <THINK>GIỮ</THINK> hết.",
                ]
            }
        ]
    )
    res1 = call_chat(
        [{"role": "user", "content": "Viết"}],
        stream=True,
        on_chunk=received.append,
        config=cfg,
        transport=t1,
    )
    assert res1.text == "Mở đầu  giữa  và <THINK>GIỮ</THINK> hết."
    assert "".join(received) == res1.text
    assert "suy nghĩ" not in "".join(received)
    assert "<thi" not in "".join(received)

    # 2. Thẻ mở không đóng -> toàn bộ chữ sau đó bị bỏ (xử như rỗng -> gọi lại 1 lần ở draft)
    conn, _book_id, lan_id, _arc_id, _act_id, ch_id = _seed_base(tmp_path, "think_unclosed.db")
    try:
        char_ref = f"C-{lan_id}"
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-10T10:00:00+07:00', '2026-12-10T10:00:00+07:00')",
            (ch_id, json.dumps(_sample_outline(char_ref), ensure_ascii=False)),
        )
        cur = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'Viết', 'drafting', '2026-12-10T10:00:00+07:00')",
            (ch_id,),
        )
        writing_run_id = int(cur.lastrowid)
        conn.commit()
        run = get_writing_run(conn, writing_run_id)
        assert run is not None

        t2, recorded2 = _make_queued_transport(
            [
                {"parts": ["<think>chỉ toàn suy nghĩ chưa đóng"]},
                {"parts": ["<think>ẩn trước</think>", _SAMPLE_CHAPTER_TEXT]},
            ]
        )
        _run_drafting_step(conn, run, None, cfg, t2)
        assert len(recorded2) == 2
        versions = list_chapter_versions(conn, ch_id)
        assert len(versions) == 1
        assert versions[0]["content"] == _SAMPLE_CHAPTER_TEXT
        steps = list_writing_steps(conn, chapter_id=ch_id)
        assert len(steps) == 2
        assert "ẩn trước" not in conn.execute(
            "SELECT output_text FROM writing_step ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5.4: Cổng cắt hoặc quá giờ (không gọi lại, không fallback)
# ---------------------------------------------------------------------------


def test_5_4_gateway_cut_midstream_524_and_first_token_timeout(tmp_path: Path) -> None:
    # (a) Đứt kết nối sau vài mảnh trong draft -> 1 HTTP, 1 writing_step với chữ dở & lời báo, error đúng bước, không phiên bản chương
    conn, _book_id, lan_id, _arc_id, _act_id, ch_id = _seed_base(tmp_path, "cut_mid.db")
    try:
        char_ref = f"C-{lan_id}"
        outline = _sample_outline(char_ref)
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-10T10:00:00+07:00', '2026-12-10T10:00:00+07:00')",
            (ch_id, json.dumps(outline, ensure_ascii=False)),
        )
        cur = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'Viết', 'awaiting_outline_approval', '2026-12-10T10:00:00+07:00')",
            (ch_id,),
        )
        writing_run_id = int(cur.lastrowid)
        conn.commit()
        update_preset(conn, int(get_writing_run(conn, writing_run_id)["book_id"]), {"brief_enabled": False})

        cfg = _make_config(retry_count=1, fallback_model="model-du-phong")
        cut_stream = _SlowDisconnectStream(
            [(0.01, "Đoạn đầu "), (0.01, "<think>bí mật</think>đoạn tiếp.")],
            fail_after=True,
        )
        transport, recorded = _make_queued_transport([{"stream_obj": cut_stream}])

        after = approve_outline(conn, writing_run_id, outline, config=cfg, transport=transport)
        assert len(recorded) == 1
        assert after["status"] == "error"
        assert after["failed_status"] == "drafting"
        assert list_chapter_versions(conn, ch_id) == []

        steps = list_writing_steps(conn, chapter_id=ch_id)
        assert len(steps) == 1
        row_out = conn.execute(
            "SELECT output_text, error FROM writing_step WHERE id = ?",
            (steps[0]["id"],),
        ).fetchone()
        assert row_out["output_text"] == "Đoạn đầu đoạn tiếp."
        assert "giây" in row_out["error"]
        assert "19 ký tự" in row_out["error"]
        assert "chưa gọi lại; bấm Chạy tiếp để thử lại" in row_out["error"]
        assert after["error"] == row_out["error"]
    finally:
        conn.close()

    # (b) HTTP 524 ngay khi mở kết nối -> 1 yêu cầu, không fallback dù cấu hình có fallback_model
    cfg_fb = _make_config(retry_count=1, fallback_model="model-du-phong")
    t524, rec524 = _make_queued_transport([{"status": 524, "text": "Gateway Timeout"}])
    with pytest.raises(AIGatewayError) as exc524:
        call_chat([{"role": "user", "content": "Viết"}], stream=True, config=cfg_fb, transport=t524)
    assert len(rec524) == 1
    msg524 = str(exc524.value)
    assert "524" in msg524
    assert "giây" in msg524
    assert "0 ký tự" in msg524
    assert "chưa gọi lại; bấm Chạy tiếp để thử lại" in msg524

    # (c) Hết giờ chờ chữ đầu (timeout nhỏ trong test) -> 1 yêu cầu, đủ 4 ý trong lời báo
    cfg_ft = _make_config(retry_count=1, fallback_model="model-du-phong", first_token_timeout_s=0.25)
    slow_first = _SlowDisconnectStream([(0.6, "Quá muộn")], fail_after=False)
    tft, rec_ft = _make_queued_transport([{"stream_obj": slow_first}])
    with pytest.raises(AIGatewayError) as exc_ft:
        call_chat([{"role": "user", "content": "Viết"}], stream=True, config=cfg_ft, transport=tft)
    assert len(rec_ft) == 1
    msg_ft = str(exc_ft.value)
    assert "0.25 giây" in msg_ft
    assert "giây" in msg_ft
    assert "0 ký tự" in msg_ft
    assert "chưa gọi lại; bấm Chạy tiếp để thử lại" in msg_ft


# ---------------------------------------------------------------------------
# 5.5: Lỗi đường truyền (503, Retry-After, ConnectError, 401)
# ---------------------------------------------------------------------------


def test_5_5_network_errors_retry_backoff_retry_after_and_401(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.ai_gateway.client._RETRY_BACKOFF_S", 0.15)
    conn, *_ = _seed_base(tmp_path, "retry_net.db")
    try:
        cfg = _make_config(retry_count=1, fallback_model="")

        # 1. 503 rồi thành công -> 2 HTTP, đo thời gian chờ >= 0.15s, 2 dòng writing_step
        t1, rec1 = _make_queued_transport(
            [
                {"status": 503, "text": "Busy"},
                {"content": "OK sau 503"},
            ]
        )
        t0 = time.perf_counter()
        from app.pipeline import call_role

        r1 = call_role(conn, "draft", "Viết", DEFAULT_PRESET, config=cfg, transport=t1)
        elapsed = time.perf_counter() - t0
        assert r1.text == "OK sau 503"
        assert len(rec1) == 2
        assert elapsed >= 0.12
        assert len(list_writing_steps(conn)) == 2

        # 2. 503 hai lần -> dừng sau 2 HTTP
        t2, rec2 = _make_queued_transport(
            [
                {"status": 503, "text": "Busy 1"},
                {"status": 503, "text": "Busy 2"},
            ]
        )
        with pytest.raises(AIGatewayError):
            call_chat([{"role": "user", "content": "Test"}], stream=True, config=cfg, transport=t2)
        assert len(rec2) == 2

        # 3. Retry-After: 120 (> 60 giây) -> không thử lại (1 HTTP)
        t3, rec3 = _make_queued_transport(
            [{"status": 429, "headers": {"Retry-After": "120"}, "text": "Slow down"}]
        )
        with pytest.raises(AIGatewayError):
            call_chat([{"role": "user", "content": "Test"}], stream=True, config=cfg, transport=t3)
        assert len(rec3) == 1

        # 4. Lỗi kết nối rồi thành công -> 2 HTTP
        t4, rec4 = _make_queued_transport(
            [
                {"raise": lambda req: httpx.ConnectError("Mất kết nối", request=req)},
                {"content": "Kết nối lại OK"},
            ]
        )
        r4 = call_chat([{"role": "user", "content": "Test"}], stream=True, config=cfg, transport=t4)
        assert len(rec4) == 2
        assert r4.text == "Kết nối lại OK"

        # 5. 401 -> 1 HTTP
        t5, rec5 = _make_queued_transport([{"status": 401, "text": "Unauthorized"}])
        with pytest.raises(AIGatewayError):
            call_chat([{"role": "user", "content": "Test"}], stream=True, config=cfg, transport=t5)
        assert len(rec5) == 1
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5.6: Rỗng hoặc bị cắt trần (mỗi vai 1 lần gọi lại, không lưu rỗng)
# ---------------------------------------------------------------------------


def test_5_6_empty_and_length_truncated_each_role_retries_once(tmp_path: Path) -> None:
    cfg = _make_config(retry_count=0)

    # 1. Draft trả rỗng cả 2 lần -> không lưu phiên bản chương rỗng
    conn_d, _b, lan_id, _arc, _act, ch_id = _seed_base(tmp_path, "draft_empty.db")
    try:
        char_ref = f"C-{lan_id}"
        conn_d.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-10T10:00:00+07:00', '2026-12-10T10:00:00+07:00')",
            (ch_id, json.dumps(_sample_outline(char_ref), ensure_ascii=False)),
        )
        cur = conn_d.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'Viết', 'drafting', '2026-12-10T10:00:00+07:00')",
            (ch_id,),
        )
        writing_run_id = int(cur.lastrowid)
        conn_d.commit()
        run = get_writing_run(conn_d, writing_run_id)
        assert run is not None

        t_empty, rec_empty = _make_queued_transport(
            [{"content": ""}, {"content": "   "}]
        )
        with pytest.raises(ValueError, match="rỗng"):
            _run_drafting_step(conn_d, run, None, cfg, t_empty)
        assert len(rec_empty) == 2
        assert list_chapter_versions(conn_d, ch_id) == []
    finally:
        conn_d.close()

    # 2. Draft finish_reason='length' -> viết tiếp đúng 1 lần như cũ
    conn_len, _b, lan_id, _arc, _act, ch_id = _seed_base(tmp_path, "draft_len.db")
    try:
        char_ref = f"C-{lan_id}"
        conn_len.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-10T10:00:00+07:00', '2026-12-10T10:00:00+07:00')",
            (ch_id, json.dumps(_sample_outline(char_ref), ensure_ascii=False)),
        )
        cur = conn_len.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'Viết', 'drafting', '2026-12-10T10:00:00+07:00')",
            (ch_id,),
        )
        writing_run_id = int(cur.lastrowid)
        conn_len.commit()
        run = get_writing_run(conn_len, writing_run_id)
        assert run is not None

        t_len, rec_len = _make_queued_transport(
            [
                {"content": "Đoạn mở đầu. ", "finish_reason": "length"},
                {"content": "Đoạn kết thúc.", "finish_reason": "stop"},
            ]
        )
        _run_drafting_step(conn_len, run, None, cfg, t_len)
        assert len(rec_len) == 2
        assert list_chapter_versions(conn_len, ch_id)[0]["content"] == "Đoạn mở đầu. Đoạn kết thúc."
    finally:
        conn_len.close()

    # 3. Các vai khác (refine + 7 vai JSON): trả rỗng -> đúng 1 lần gọi lại, không lưu kết quả rỗng
    for role in (
        "outline",
        "brief",
        "refine",
        "summarize",
        "update_state",
        "card_suggest",
        "plan_unit",
        "consolidate",
    ):
        conn_r, _book_id, lan_id, _arc_id, act_id, ch_id = _seed_base(
            tmp_path, f"empty_{role}.db"
        )
        char_ref = f"C-{lan_id}"
        try:
            t_r, rec_r = _make_queued_transport([{"content": ""}, {"content": ""}])
            if role == "outline":
                cur = conn_r.execute(
                    "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
                    "VALUES (?, 'Viết', 'outlining', '2026-12-10T10:00:00+07:00')",
                    (ch_id,),
                )
                writing_run_id = int(cur.lastrowid)
                conn_r.commit()
                with pytest.raises(ValueError):
                    _run_outline_step(conn_r, get_writing_run(conn_r, writing_run_id), None, cfg, t_r)
            elif role == "brief":
                conn_r.execute(
                    "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
                    "VALUES (?, ?, '2026-12-10T10:00:00+07:00', '2026-12-10T10:00:00+07:00')",
                    (ch_id, json.dumps(_sample_outline(char_ref), ensure_ascii=False)),
                )
                conn_r.commit()
                run_brief(conn_r, ch_id, config=cfg, transport=t_r)
                assert get_chapter_plan(conn_r, ch_id)["brief_json"] is not None
                assert get_chapter_plan(conn_r, ch_id)["brief_json"]["scenes"]
            elif role == "refine":
                save_chapter_content(conn_r, ch_id, _SAMPLE_CHAPTER_TEXT, source="ai_draft")
                res_rf = run_refine_step(conn_r, ch_id, force_refine=True, config=cfg, transport=t_r)
                assert res_rf["result"] == "fell_back"
                assert len(list_chapter_versions(conn_r, ch_id)) == 1
            elif role == "summarize":
                save_chapter_content(conn_r, ch_id, _SAMPLE_CHAPTER_TEXT, source="ai_draft")
                with pytest.raises(ValueError):
                    run_summarize(conn_r, ch_id, config=cfg, transport=t_r)
            elif role == "update_state":
                ver = save_chapter_content(conn_r, ch_id, _SAMPLE_CHAPTER_TEXT, source="ai_draft")
                from app.pipeline import apply_summary

                apply_summary(conn_r, ch_id, int(ver["id"]), _sample_summary(char_ref))
                with pytest.raises(ValueError):
                    run_update_state(conn_r, ch_id, config=cfg, transport=t_r)
            elif role == "card_suggest":
                with pytest.raises(Exception):
                    suggest_character_card(
                        conn_r, lan_id, current_fields={}, author_text="Lan.", config=cfg, transport=t_r
                    )
            elif role == "plan_unit":
                with pytest.raises(Exception):
                    suggest_plot_unit_plan(conn_r, act_id, config=cfg, transport=t_r)
            else:
                save_chapter_content(conn_r, ch_id, _SAMPLE_CHAPTER_TEXT, source="manual")
                close_plot_unit(conn_r, act_id)
                with pytest.raises(Exception):
                    consolidate_plot_unit(conn_r, act_id, config=cfg, transport=t_r)
            assert len(rec_r) == 2
        finally:
            conn_r.close()


# ---------------------------------------------------------------------------
# 5.7: Bấm dừng cắt ngay lần gọi đang chạy, không commit dở, chạy tiếp đúng bước
# ---------------------------------------------------------------------------


def test_5_7_stop_cuts_stream_within_2s_no_threads_left_and_resumes(tmp_path: Path) -> None:
    db_path = tmp_path / "stop_stream.db"
    conn, book_id, lan_id, _arc_id, _act_id, ch_id = _seed_base(tmp_path, "stop_stream.db")
    char_ref = f"C-{lan_id}"
    outline = _sample_outline(char_ref)
    cfg = _make_config(retry_count=1, fallback_model="model-du-phong", first_token_timeout_s=10.0)

    try:
        update_preset(conn, book_id, {"brief_enabled": False, "auto_refine": False})
        t_out, _ = _make_queued_transport(
            [{"content": json.dumps(outline, ensure_ascii=False)}]
        )
        run = create_writing_run(conn, ch_id, "Viết chậm", config=cfg, transport=t_out)
        writing_run_id = int(run["id"])

        first_chunk_sent = threading.Event()

        class _SlowNotifyingStream(_SlowDisconnectStream):
            def __iter__(self):
                for idx, (delay_s, text) in enumerate(self._parts):
                    if self._closed:
                        return
                    if delay_s > 0:
                        deadline = time.perf_counter() + delay_s
                        while not self._closed and time.perf_counter() < deadline:
                            time.sleep(0.02)
                    if self._closed:
                        return
                    payload = {
                        "choices": [
                            {
                                "delta": {"content": text},
                                "finish_reason": None,
                            }
                        ]
                    }
                    yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
                    if idx == 0:
                        first_chunk_sent.set()
                yield b"data: [DONE]\n\n"

        slow_stream = _SlowNotifyingStream(
            [
                (0.05, "Chữ dở <think>ẩn</think> giữ lại. "),
                (5.0, "Không bao giờ tới."),
            ]
        )
        t_draft, _ = _make_queued_transport([{"stream_obj": slow_stream}])

        stop_elapsed_box: list[float] = []

        def _stopper() -> None:
            assert first_chunk_sent.wait(timeout=2.0)
            time.sleep(0.05)
            conn2 = open_database(db_path)
            try:
                t_stop = time.perf_counter()
                stop_writing_run(conn2, writing_run_id)
                stop_elapsed_box.append(t_stop)
            finally:
                conn2.close()

        stopper_thread = threading.Thread(target=_stopper, daemon=True)
        stopper_thread.start()
        after_stop = approve_outline(conn, writing_run_id, outline, config=cfg, transport=t_draft)
        finished_at = time.perf_counter()
        stopper_thread.join(timeout=2.0)

        assert stop_elapsed_box
        assert finished_at - stop_elapsed_box[0] <= 2.0
        assert after_stop["status"] == "error"
        assert after_stop["failed_status"] == "drafting"
        assert after_stop["error"] == "Đã dừng theo yêu cầu."
        assert list_chapter_versions(conn, ch_id) == []

        steps = list_writing_steps(conn, chapter_id=ch_id)
        draft_steps = [s for s in steps if s["role"] == "draft"]
        assert len(draft_steps) == 1
        assert draft_steps[0]["error"].startswith("Đã dừng theo yêu cầu")
        draft_out = conn.execute(
            "SELECT output_text FROM writing_step WHERE id = ?",
            (draft_steps[0]["id"],),
        ).fetchone()[0]
        assert draft_out == "Chữ dở  giữ lại. "

        # 5.7(e): không còn luồng phụ của cổng AI sống
        time.sleep(0.05)
        alive_reader_threads = [
            th for th in threading.enumerate() if th.name == "ai-gateway-stream-reader" and th.is_alive()
        ]
        assert alive_reader_threads == []

        # 5.7(d): Chạy tiếp chạy lại đúng bước drafting và hoàn thành
        t_resume, _ = _make_queued_transport(
            [
                {"content": _SAMPLE_CHAPTER_TEXT},
                {"content": json.dumps(_sample_summary(char_ref), ensure_ascii=False)},
                {"content": json.dumps(_sample_update_state(char_ref), ensure_ascii=False)},
            ]
        )
        resumed = resume_writing_run(conn, writing_run_id, config=cfg, transport=t_resume)
        assert resumed["status"] == "done"
        assert len(list_chapter_versions(conn, ch_id)) == 1
    finally:
        conn.close()


def test_5_7_b_c_stop_after_ai_before_commit_blocks_refine_and_update_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "stop_commit.db"
    conn, book_id, lan_id, _arc_id, _act_id, ch_id = _seed_base(tmp_path, "stop_commit.db")
    char_ref = f"C-{lan_id}"
    outline = _sample_outline(char_ref)
    cfg = _make_config(retry_count=0)

    try:
        # (b) Dừng sau khi refine AI trả xong nhưng trước khi bước lưu (bọc check_refine_gates)
        update_preset(conn, book_id, {"brief_enabled": False, "auto_refine": True})
        t_setup, _ = _make_queued_transport(
            [{"content": json.dumps(outline, ensure_ascii=False)}]
        )
        run = create_writing_run(conn, ch_id, "Thử chặn refine", config=cfg, transport=t_setup)
        writing_run_id = int(run["id"])

        orig_check_refine_gates = refine_module.check_refine_gates

        def _wrapped_check_gates(*args, **kwargs):
            conn2 = open_database(db_path)
            try:
                stop_writing_run(conn2, writing_run_id)
            finally:
                conn2.close()
            return orig_check_refine_gates(*args, **kwargs)

        monkeypatch.setattr(refine_module, "check_refine_gates", _wrapped_check_gates)
        t_b, _ = _make_queued_transport(
            [
                {"content": _SAMPLE_CHAPTER_TEXT},
                {"content": _sample_refined_text()},
            ]
        )
        stopped_b = approve_outline(conn, writing_run_id, outline, config=cfg, transport=t_b)
        assert stopped_b["status"] == "error"
        assert stopped_b["failed_status"] == "refining"
        versions_b = list_chapter_versions(conn, ch_id)
        assert len(versions_b) == 1
        assert versions_b[0]["source"] == "ai_draft"

        # (c) Dừng sau khi update_state AI trả xong nhưng trước khi commit sổ
        monkeypatch.setattr(refine_module, "check_refine_gates", orig_check_refine_gates)
        from app.pipeline import update_state as update_state_module

        orig_apply_us = update_state_module._apply_update_state_in_tx

        def _wrapped_apply_us(*args, **kwargs):
            res = orig_apply_us(*args, **kwargs)
            stop_errs: list[BaseException] = []
            stop_started = threading.Event()

            def _do_stop() -> None:
                conn2 = open_database(db_path)
                try:
                    stop_started.set()
                    stop_writing_run(conn2, writing_run_id)
                except BaseException as exc:
                    stop_errs.append(exc)
                finally:
                    conn2.close()

            th = threading.Thread(target=_do_stop, daemon=True)
            th.start()
            assert stop_started.wait(timeout=1.0)
            # Đợi luồng dừng kịp gọi _signal_stop_event rồi trả về để giao dịch chính rollback và nhả khóa
            from app.pipeline.writing_run import _get_stop_event

            ev = _get_stop_event(writing_run_id)
            assert ev is not None
            assert ev.wait(timeout=1.0)
            kwargs_holder.append((th, stop_errs))
            return res

        kwargs_holder: list[tuple[threading.Thread, list[BaseException]]] = []
        monkeypatch.setattr(update_state_module, "_apply_update_state_in_tx", _wrapped_apply_us)
        t_c, _ = _make_queued_transport(
            [
                {"content": _sample_refined_text()},
                {"content": json.dumps(_sample_summary(char_ref), ensure_ascii=False)},
                {"content": json.dumps(_sample_update_state(char_ref), ensure_ascii=False)},
            ]
        )
        resume_writing_run(conn, writing_run_id, config=cfg, transport=t_c)
        assert len(kwargs_holder) == 1
        th, stop_errs = kwargs_holder[0]
        th.join(timeout=2.0)
        assert stop_errs == []
        assert not th.is_alive()
        stopped_c = get_writing_run(conn, writing_run_id)
        assert stopped_c is not None
        assert stopped_c["status"] == "error"
        assert stopped_c["failed_status"] == "updating_state"
        assert list_state_rows(conn, book_id) == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5.8: Đếm số lần gọi thật theo từng vai trên GET /api/writing_runs/{id}
# ---------------------------------------------------------------------------


def test_5_8_role_call_counts_matches_actual_requests(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.ai_gateway.client._RETRY_BACKOFF_S", 0.01)
    db_path = tmp_path / "counts_api.db"
    cfg_path = tmp_path / "config.toml"
    cfg = _make_config(retry_count=1)

    app = create_app(db_path, config_path=cfg_path)
    from app.config import save_config

    save_config(cfg, cfg_path)
    client = TestClient(app)
    try:
        assert client.post("/api/auth/setup", json={"password": "MatKhauTest!123"}).status_code == 204
        book = client.post("/api/books", json={"title": "Sách đếm"}).json()
        book_id = int(book["id"])
        lan = client.post(
            f"/api/books/{book_id}/characters",
            json={"name": "Lan", "tier": "main"},
        ).json()
        char_ref = f"C-{lan['id']}"
        outline = _sample_outline(char_ref)

        client.put(
            "/api/presets",
            json={"book_id": book_id, "config_json": {"brief_enabled": False, "auto_refine": False}},
        )
        ch = client.post(f"/api/books/{book_id}/chapters", json={"title": "Chương 1"}).json()

        # outline: 1 lần 503 thử lại + 1 lần JSON sai + 1 lần đúng = 3
        # draft: 1 lần thành công = 1
        # summarize: 1 lần đúng = 1
        # update_state: 1 lần đúng = 1
        transport, recorded = _make_queued_transport(
            [
                {"status": 503, "text": "Busy"},
                {"content": "không phải json"},
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": _SAMPLE_CHAPTER_TEXT},
                {"content": json.dumps(_sample_summary(char_ref), ensure_ascii=False)},
                {"content": json.dumps(_sample_update_state(char_ref), ensure_ascii=False)},
            ]
        )
        monkeypatch.setattr(client.app.state, "ai_transport", transport)

        run_res = client.post(
            "/api/writing_runs",
            json={"chapter_id": ch["id"], "direction": "Lập dàn ý"},
        )
        assert run_res.status_code == 200
        writing_run_id = run_res.json()["id"]

        app_res = client.post(
            f"/api/writing_runs/{writing_run_id}/approve_outline",
            json={"outline": outline},
        )
        assert app_res.status_code == 200
        assert app_res.json()["status"] == "done"

        get_res = client.get(f"/api/writing_runs/{writing_run_id}")
        assert get_res.status_code == 200
        counts = get_res.json()["role_call_counts"]
        assert counts == {
            "outline": 3,
            "draft": 1,
            "summarize": 1,
            "update_state": 1,
        }
        assert sum(counts.values()) == len(recorded) == 6
    finally:
        client.close()


# ---------------------------------------------------------------------------
# 5.9: Một cổng gọi AI (quét mã app/ và ca âm tính trên tmp_path)
# ---------------------------------------------------------------------------

_ALLOWED_CALL_CHAT_EXCEPTIONS: dict[tuple[str, str], str] = {
    ("ai_gateway/client.py", "check_connection"): (
        "Hàm thử kết nối nhanh của màn Cài đặt dùng thông số tối giản và không ghi nhật ký writing_step."
    ),
}


def _scan_single_ai_gateway(app_dir: Path) -> list[str]:
    issues: list[str] = []
    for py_path in sorted(app_dir.rglob("*.py")):
        if "__pycache__" in py_path.parts:
            continue
        rel = py_path.relative_to(app_dir).as_posix()
        source = py_path.read_text(encoding="utf-8")

        if not rel.startswith("ai_gateway/") and "chat/completions" in source:
            issues.append(f"{rel}: tự chứa đường dẫn 'chat/completions' ngoài app/ai_gateway/")

        tree = ast.parse(source, filename=str(py_path))
        parent_map: dict[ast.AST, ast.AST] = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parent_map[child] = parent

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            call_name = (
                func.id
                if isinstance(func, ast.Name)
                else (func.attr if isinstance(func, ast.Attribute) else None)
            )
            if call_name != "call_chat":
                continue
            if rel == "pipeline/writing_step.py":
                continue

            enclosing_func: str | None = None
            cur: ast.AST | None = node
            while cur is not None:
                if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    enclosing_func = cur.name
                    break
                cur = parent_map.get(cur)

            if enclosing_func is not None and (rel, enclosing_func) in _ALLOWED_CALL_CHAT_EXCEPTIONS:
                continue
            issues.append(f"{rel}:{node.lineno}: gọi call_chat ngoài app/pipeline/writing_step.py")
    return issues


def test_5_9_single_ai_gateway_scan_and_negative_cases(tmp_path: Path) -> None:
    real_issues = _scan_single_ai_gateway(_REPO_ROOT / "app")
    assert real_issues == [], f"Vi phạm một cổng gọi AI: {real_issues}"

    fake_app = tmp_path / "app"
    (fake_app / "ai_gateway").mkdir(parents=True)
    (fake_app / "pipeline").mkdir(parents=True)
    (fake_app / "api").mkdir(parents=True)
    (fake_app / "ai_gateway" / "client.py").write_text(
        'URL = "/chat/completions"\n'
        "def call_chat():\n    pass\n"
        "def check_connection():\n    return call_chat()\n",
        encoding="utf-8",
    )
    (fake_app / "pipeline" / "writing_step.py").write_text(
        "def call_role():\n    return call_chat()\n",
        encoding="utf-8",
    )
    assert _scan_single_ai_gateway(fake_app) == []

    # Thêm tạm một lời gọi call_chat ở file khác -> bộ quét phải bắt được
    (fake_app / "pipeline" / "other.py").write_text(
        "def bad():\n    return call_chat()\n",
        encoding="utf-8",
    )
    (fake_app / "api" / "bad_http.py").write_text(
        'EP = "https://x.local/v1/chat/completions"\n',
        encoding="utf-8",
    )
    detected = _scan_single_ai_gateway(fake_app)
    assert any("pipeline/other.py" in item and "call_chat" in item for item in detected)
    assert any("api/bad_http.py" in item and "chat/completions" in item for item in detected)


# ---------------------------------------------------------------------------
# 5.10: Cửa sổ ngữ cảnh (config, API lưu model, ước token, không gửi)
# ---------------------------------------------------------------------------


def test_5_10_context_window_config_api_preserve_and_preflight_block(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. config.py từ chối giá trị không phải số nguyên dương
    base_toml = (
        '[connection]\nfirst_token_timeout_s = 10\nstream_gap_timeout_s = 5\nretry_count = 1\n\n'
        '[defaults]\nchat_model = "m1"\nfallback_model = ""\nembedding_model = ""\n\n'
        '[[provider]]\nname = "p1"\nkind = "openai_compatible"\nbase_url = "https://x.local/v1"\napi_key = "k"\n\n'
        '[[model]]\nname = "m1"\nprovider = "p1"\nmax_output_tokens = 512\n'
    )
    for bad_line in (
        "context_window_tokens = 0",
        "context_window_tokens = -100",
        "context_window_tokens = 12.5",
        'context_window_tokens = "1000"',
        "context_window_tokens = true",
    ):
        cfg_file = tmp_path / "bad_cw.toml"
        cfg_file.write_text(base_toml + bad_line + "\n", encoding="utf-8")
        with pytest.raises(ConfigError, match="context_window_tokens"):
            load_config(cfg_file)

    ok_file = tmp_path / "ok_cw.toml"
    ok_file.write_text(base_toml + "context_window_tokens = 4096\n", encoding="utf-8")
    loaded_ok = load_config(ok_file)
    assert loaded_ok["model"][0]["context_window_tokens"] == 4096

    # 2. Lưu model qua API PUT /api/providers không làm mất context_window_tokens
    api_db = tmp_path / "cw_api.db"
    api_cfg = tmp_path / "cw_api.toml"
    api_cfg.write_text(base_toml + "context_window_tokens = 8192\n", encoding="utf-8")
    client = TestClient(create_app(api_db, config_path=api_cfg))
    try:
        assert client.post("/api/auth/setup", json={"password": "MatKhauTest!123"}).status_code == 204
        put_res = client.put(
            "/api/providers",
            json={
                "name": "p1",
                "base_url": "https://y.local/v1",
                "api_key": "",
                "chat_model": "m1",
                "max_output_tokens": 1024,
            },
        )
        assert put_res.status_code == 200
        reloaded = load_config(api_cfg)
        assert reloaded["model"][0]["context_window_tokens"] == 8192
    finally:
        client.close()

    # 3. Gói vượt ngưỡng -> 0 HTTP, 0 writing_step, đủ 4 ý, lượt viết dừng, gói không đổi
    conn, _book_id, _lan_id, _arc_id, _act_id, ch_id = _seed_base(tmp_path, "cw_block.db")
    try:
        cfg_small = _make_config(
            retry_count=1,
            context_window_tokens=600,
            max_output_tokens=500,
        )
        # 251 ký tự -> ceil(251 / 2.5) = 101 token + 500 = 601 > 600 (chặn!)
        cur = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, ?, 'outlining', '2026-12-10T10:00:00+07:00')",
            (ch_id, "a" * 20),
        )
        writing_run_id = int(cur.lastrowid)
        conn.commit()

        from app.pipeline.writing_run import _execute_steps

        # Chặn ở call_chat trực tiếp với đúng gói không bị cắt
        big_msg = [{"role": "user", "content": "x" * 251}]
        orig_msg = copy.deepcopy(big_msg)
        t_block, rec_block = _make_queued_transport([{"content": "Không được gửi"}])
        with pytest.raises(AIGatewayError) as exc_cw:
            call_chat(big_msg, stream=True, config=cfg_small, transport=t_block)
        assert rec_block == []
        assert big_msg == orig_msg
        err_text = str(exc_cw.value)
        assert "model-chinh" in err_text
        assert "601" in err_text
        assert "600" in err_text
        assert "lớn hơn" in err_text

        # Chặn trong lượt viết: không sinh dòng writing_step nào, lượt viết dừng đúng bước
        t_step, rec_step = _make_queued_transport([{"content": "Không được gửi"}])
        cfg_tiny = _make_config(context_window_tokens=600, max_output_tokens=500)
        _execute_steps(conn, writing_run_id, None, cfg_tiny, t_step)
        assert rec_step == []
        assert list_writing_steps(conn, chapter_id=ch_id) == []
        stopped_run = get_writing_run(conn, writing_run_id)
        assert stopped_run is not None
        assert stopped_run["status"] == "error"
        assert stopped_run["failed_status"] == "outlining"
        assert "600" in stopped_run["error"]

        # 4. Vừa đủ (ngay dưới/bằng ngưỡng: 250 ký tự -> 100 + 500 = 600 <= 600) -> gửi
        t_ok, rec_ok = _make_queued_transport([{"content": "Vừa đủ"}])
        res_ok = call_chat(
            [{"role": "user", "content": "x" * 250}],
            stream=True,
            config=cfg_small,
            transport=t_ok,
        )
        assert len(rec_ok) == 1
        assert res_ok.text == "Vừa đủ"

        # 5. Model không khai cửa sổ -> gửi dù gói rất dài
        cfg_no_cw = _make_config(context_window_tokens=None, max_output_tokens=500)
        t_no_cw, rec_no_cw = _make_queued_transport([{"content": "Không kiểm"}])
        res_no_cw = call_chat(
            [{"role": "user", "content": "x" * 20000}],
            stream=True,
            config=cfg_no_cw,
            transport=t_no_cw,
        )
        assert len(rec_no_cw) == 1
        assert res_no_cw.text == "Không kiểm"

        # 6. Model dự phòng có cửa sổ nhỏ -> kiểm riêng khi gọi model đó (không tự chuyển từ 503)
        monkeypatch.setattr("app.ai_gateway.client._RETRY_BACKOFF_S", 0.01)
        cfg_fb_small = _make_config(
            retry_count=0,
            fallback_model="model-du-phong",
            context_window_tokens=None,
            fallback_window_tokens=600,
            max_output_tokens=500,
        )
        t_fb, rec_fb = _make_queued_transport([{"status": 503, "text": "Busy"}])
        with pytest.raises(AIGatewayError):
            call_chat(
                [{"role": "user", "content": "x" * 251}],
                stream=True,
                config=cfg_fb_small,
                transport=t_fb,
            )
        assert len(rec_fb) == 1
        assert rec_fb[0]["model"] == "model-chinh"

        t_fb_direct, rec_fb_direct = _make_queued_transport([{"content": "Không gửi"}])
        with pytest.raises(AIGatewayError) as exc_fb:
            call_chat(
                [{"role": "user", "content": "x" * 251}],
                model="model-du-phong",
                stream=True,
                config=cfg_fb_small,
                transport=t_fb_direct,
            )
        assert rec_fb_direct == []
        assert "model-du-phong" in str(exc_fb.value)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Sửa lần 1: đứt sau HTTP 200 trước mảnh đầu và dừng lúc chuyển bước
# ---------------------------------------------------------------------------


def test_fix1_a_disconnect_after_200_before_first_chunk_no_retry_no_fallback(
    tmp_path: Path,
) -> None:
    cfg = _make_config(retry_count=1, fallback_model="model-du-phong")

    # 1. Gọi trực tiếp call_chat: nhận 200 text/event-stream rồi RemoteProtocolError trước mảnh đầu
    stream_cut = _SlowDisconnectStream(
        [],
        fail_before=httpx.RemoteProtocolError("Server disconnected without sending chunks"),
    )
    t_direct, rec_direct = _make_queued_transport(
        [
            {"stream_obj": stream_cut},
            {"content": "Không bao giờ được gọi"},
        ]
    )
    with pytest.raises(AIGatewayError) as exc_info:
        call_chat(
            [{"role": "user", "content": "Viết một đoạn ngắn."}],
            stream=True,
            config=cfg,
            transport=t_direct,
        )
    assert len(rec_direct) == 1
    assert rec_direct[0]["model"] == "model-chinh"
    msg = str(exc_info.value)
    assert "chưa nhận được chữ nào" in msg
    assert "Đã chạy" in msg and "giây" in msg
    assert "0 ký tự" in msg
    assert "chưa gọi lại; bấm Chạy tiếp để thử lại" in msg

    # 2. Trong một lượt viết: dừng đúng bước và chỉ có đúng 1 dòng writing_step
    conn, book_id, lan_id, _arc_id, _act_id, ch_id = _seed_base(tmp_path, "fix1_a.db")
    char_ref = f"C-{lan_id}"
    outline = _sample_outline(char_ref)
    try:
        update_preset(conn, book_id, {"brief_enabled": False, "auto_refine": False})
        t_out, _ = _make_queued_transport([{"content": json.dumps(outline, ensure_ascii=False)}])
        run = create_writing_run(conn, ch_id, "Thử đứt sau 200", config=cfg, transport=t_out)
        writing_run_id = int(run["id"])

        stream_step = _SlowDisconnectStream(
            [],
            fail_before=httpx.RemoteProtocolError("Server disconnected without sending chunks"),
        )
        t_draft, rec_draft = _make_queued_transport(
            [
                {"stream_obj": stream_step},
                {"content": "Không được gọi lại"},
            ]
        )
        res_run = approve_outline(conn, writing_run_id, outline, config=cfg, transport=t_draft)
        assert len(rec_draft) == 1
        assert res_run["status"] == "error"
        assert res_run["failed_status"] == "drafting"
        assert "chưa nhận được chữ nào" in res_run["error"]
        assert "0 ký tự" in res_run["error"]
        assert "chưa gọi lại; bấm Chạy tiếp để thử lại" in res_run["error"]

        draft_steps = [
            s for s in list_writing_steps(conn, chapter_id=ch_id) if s["role"] == "draft"
        ]
        assert len(draft_steps) == 1
    finally:
        conn.close()


def test_fix1_b_connect_error_before_response_still_retries_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.ai_gateway.client._RETRY_BACKOFF_S", 0.01)
    cfg = _make_config(retry_count=1, fallback_model="model-du-phong")
    transport, recorded = _make_queued_transport(
        [
            {"raise": httpx.ConnectError("Không kết nối được tới nhà cung cấp")},
            {"content": "Kết nối lại thành công."},
        ]
    )
    res = call_chat(
        [{"role": "user", "content": "Xin chào."}],
        stream=True,
        config=cfg,
        transport=transport,
    )
    assert len(recorded) == 2
    assert res.text == "Kết nối lại thành công."


def test_fix1_c_stop_during_step_transition_marks_actual_step_and_resumes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.pipeline import writing_run as writing_run_module

    conn, book_id, lan_id, _arc_id, _act_id, ch_id = _seed_base(tmp_path, "fix1_c.db")
    char_ref = f"C-{lan_id}"
    outline = _sample_outline(char_ref)
    cfg = _make_config(retry_count=0)

    try:
        update_preset(conn, book_id, {"brief_enabled": False, "auto_refine": False})
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-10T10:00:00+07:00', '2026-12-10T10:00:00+07:00')",
            (ch_id, json.dumps(outline, ensure_ascii=False)),
        )
        save_chapter_content(conn, ch_id, _SAMPLE_CHAPTER_TEXT, source="ai_draft")
        cur = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'Dừng lúc chuyển bước', 'summarizing', '2026-12-10T10:00:00+07:00')",
            (ch_id,),
        )
        writing_run_id = int(cur.lastrowid)
        conn.commit()

        real_get = writing_run_module.get_writing_run
        first_read = [True]

        def _stale_first_get(connection: sqlite3.Connection, target_id: int) -> dict[str, Any] | None:
            row = real_get(connection, target_id)
            if row is not None and first_read[0] and target_id == writing_run_id:
                first_read[0] = False
                stale = dict(row)
                stale["status"] = "refining"
                return stale
            return row

        with monkeypatch.context() as mp:
            mp.setattr(writing_run_module, "get_writing_run", _stale_first_get)
            stopped = stop_writing_run(conn, writing_run_id)

        assert stopped["status"] == "error"
        assert stopped["failed_status"] == "summarizing"
        assert stopped["error"] == "Đã dừng theo yêu cầu."

        t_resume, rec_resume = _make_queued_transport(
            [
                {"content": json.dumps(_sample_summary(char_ref), ensure_ascii=False)},
                {"content": json.dumps(_sample_update_state(char_ref), ensure_ascii=False)},
            ]
        )
        resumed = resume_writing_run(conn, writing_run_id, config=cfg, transport=t_resume)
        assert resumed["status"] == "done"
        assert len(rec_resume) == 2
    finally:
        conn.close()


def test_fix1_d_stop_finished_run_raises_and_leaves_no_stop_signal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.pipeline import writing_run as writing_run_module
    from app.pipeline.writing_run import (
        WritingRunStateError,
        _clear_stop_event,
        _get_stop_event,
        _register_stop_event,
    )

    conn, _book_id, _lan_id, _arc_id, _act_id, ch_id = _seed_base(tmp_path, "fix1_d.db")
    try:
        cur = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'Đã xong', 'done', '2026-12-10T10:00:00+07:00')",
            (ch_id,),
        )
        writing_run_id = int(cur.lastrowid)
        conn.commit()

        with pytest.raises(WritingRunStateError, match="đã kết thúc"):
            stop_writing_run(conn, writing_run_id)
        ev_none = _get_stop_event(writing_run_id)
        assert ev_none is None or not ev_none.is_set()

        # Trường hợp đọc cũ thấy đang chạy nhưng DB vừa kịp chuyển sang done -> phải tắt lại tín hiệu
        ev = _register_stop_event(writing_run_id)
        try:
            real_get = writing_run_module.get_writing_run

            def _stale_running_get(
                connection: sqlite3.Connection,
                target_id: int,
            ) -> dict[str, Any] | None:
                row = real_get(connection, target_id)
                if row is not None and target_id == writing_run_id:
                    stale = dict(row)
                    stale["status"] = "updating_state"
                    return stale
                return row

            with monkeypatch.context() as mp:
                mp.setattr(writing_run_module, "get_writing_run", _stale_running_get)
                with pytest.raises(WritingRunStateError, match="đã kết thúc"):
                    stop_writing_run(conn, writing_run_id)
            assert not ev.is_set()
        finally:
            _clear_stop_event(writing_run_id, expected=ev)
    finally:
        conn.close()


def test_fix1_e_execute_steps_marks_error_on_stopped_when_db_not_yet_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.pipeline import writing_run as writing_run_module
    from app.pipeline.writing_run import _execute_steps

    conn, _book_id, _lan_id, _arc_id, _act_id, ch_id = _seed_base(tmp_path, "fix1_e.db")
    cfg = _make_config(retry_count=0)
    try:
        cur = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, 'Dừng khi DB chưa ghi', 'summarizing', '2026-12-10T10:00:00+07:00')",
            (ch_id,),
        )
        writing_run_id = int(cur.lastrowid)
        conn.commit()

        def _raising_handler(*_args, **_kwargs) -> None:
            raise AIGatewayStoppedError("Đã dừng theo yêu cầu.")

        patched_handlers = dict(writing_run_module._STEP_HANDLERS)
        patched_handlers["summarizing"] = _raising_handler
        monkeypatch.setattr(writing_run_module, "_STEP_HANDLERS", patched_handlers)

        _execute_steps(conn, writing_run_id, None, cfg, None)

        after = get_writing_run(conn, writing_run_id)
        assert after is not None
        assert after["status"] == "error"
        assert after["failed_status"] == "summarizing"
        assert after["error"] == "Đã dừng theo yêu cầu."
    finally:
        conn.close()
