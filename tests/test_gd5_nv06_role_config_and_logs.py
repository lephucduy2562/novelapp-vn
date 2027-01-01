"""Bộ kiểm thử GĐ5 5.6: cấu hình từng vai, model dự phòng, sổ gọi AI, tổng token và nhật ký file."""

from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import threading
import time
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.ai_gateway import (
    AIGatewayError,
    call_chat,
    cleanup_old_call_logs,
    start_call_log_session,
)
from app.config import ConfigError, load_config, save_config, set_chat_provider
from app.main import create_app
from app.pipeline import (
    approve_outline,
    call_role,
    call_role_json,
    create_writing_run,
    get_chapter_token_usage,
    get_writing_run,
    list_writing_steps,
    resume_writing_run,
    run_refine_step,
)
from app.pipeline.brief import _compute_b5_warnings
from app.pipeline.refine import _compute_refine_warnings
from app.preset import DEFAULT_PRESET, get_effective_preset, update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    get_chapter,
    list_chapter_versions,
    open_database,
    save_chapter_content,
)
from app.world import create_character
from tests.beats_helpers import make_beat

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_config(
    *,
    primary_max_output_tokens: int = 16384,
    fallback_max_output_tokens: int = 16384,
    retry_count: int = 1,
    first_token_timeout_s: float = 5.0,
    stream_gap_timeout_s: float = 2.0,
    defaults_fallback_model: str = "",
    ai_call_log_enabled: bool = True,
) -> dict[str, Any]:
    return {
        "connection": {
            "first_token_timeout_s": first_token_timeout_s,
            "stream_gap_timeout_s": stream_gap_timeout_s,
            "retry_count": retry_count,
        },
        "defaults": {
            "chat_model": "model-chinh",
            "fallback_model": defaults_fallback_model,
            "embedding_model": "",
        },
        "logging": {
            "ai_call_log_enabled": ai_call_log_enabled,
        },
        "provider": [
            {
                "name": "mock",
                "kind": "openai_compatible",
                "base_url": "https://mock.local/v1",
                "api_key": "sk-test-nv06",
            }
        ],
        "model": [
            {
                "name": "model-chinh",
                "provider": "mock",
                "max_output_tokens": primary_max_output_tokens,
            },
            {
                "name": "model-du-phong",
                "provider": "mock",
                "max_output_tokens": fallback_max_output_tokens,
            },
            {
                "name": "model-nho",
                "provider": "mock",
                "max_output_tokens": 4096,
            },
        ],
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


class _DelayedChunkStream(httpx.SyncByteStream):
    """Stream SSE giả có trễ giữa các mảnh và tùy chọn cắt kết nối sau mảnh đầu."""

    def __init__(
        self,
        items: list[tuple[float, dict[str, Any]]],
        *,
        fail_after: Exception | None = None,
    ) -> None:
        self._items = items
        self._fail_after = fail_after

    def __iter__(self):
        for delay_s, obj in self._items:
            if delay_s > 0:
                time.sleep(delay_s)
            yield f"data: {json.dumps(obj, ensure_ascii=False)}\n\n".encode("utf-8")
        if self._fail_after is not None:
            raise self._fail_after
        yield b"data: [DONE]\n\n"


def _make_queued_transport(
    specs: list[dict[str, Any]],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    recorded: list[dict[str, Any]] = []
    queue = list(specs)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        spec = queue.pop(0) if queue else {"content": "OK"}
        if "exception" in spec:
            raise spec["exception"]
        if "stream_obj" in spec:
            return httpx.Response(
                int(spec.get("status", 200)),
                headers={"content-type": "text/event-stream"},
                stream=spec["stream_obj"],
            )
        status = int(spec.get("status", 200))
        if status != 200:
            headers = spec.get("headers") or {}
            return httpx.Response(status, text=str(spec.get("text", "Error")), headers=headers)
        if body.get("stream"):
            parts = spec.get("parts")
            if parts is None:
                parts = [str(spec.get("content", ""))]
            raw = _sse_bytes(
                parts,
                finish_reason=str(spec.get("finish_reason", "stop")),
                usage=spec.get("usage"),
            )
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=raw,
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": str(spec.get("content", ""))},
                        "finish_reason": str(spec.get("finish_reason", "stop")),
                    }
                ],
                "usage": spec.get("usage") or {},
            },
        )

    return httpx.MockTransport(handler), recorded


def _seed_book_and_chapter(
    tmp_path: Path,
    *,
    db_name: str = "nv06.db",
) -> tuple[sqlite3.Connection, int, int, int]:
    conn = open_database(tmp_path / db_name)
    book = create_book(conn, "Truyện thử NV06")
    char = create_character(conn, book["id"], {"name": "Minh", "tier": "main"})
    ch = create_chapter(conn, book["id"], "Chương mở", number=1)
    return conn, int(book["id"]), int(ch["id"]), int(char["id"])


def _valid_outline(char_id: int) -> dict[str, Any]:
    return {
        "chapter_goal": "Minh đi lấy tài liệu ở thư viện.",
        "time_plan": {"gap_days": 1, "certainty": "exact", "note": ""},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Thư viện",
                "pov": f"C-{char_id}",
                "present": [f"C-{char_id}"],
                "purpose": "Lấy tài liệu.",
                "beats": [
                    make_beat(
                        "Minh bước vào thư viện yên tĩnh.",
                        actors=[f"C-{char_id}"],
                        because="Minh nhớ mã kệ.",
                    ),
                    make_beat(
                        "Minh leo thang tìm trên ngăn cao.",
                        actors=[f"C-{char_id}"],
                        because="Tài liệu cất ở kệ trên.",
                    ),
                ],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Phòng đọc",
                "pov": f"C-{char_id}",
                "present": [f"C-{char_id}"],
                "purpose": "Kiểm tra hồ sơ.",
                "beats": [
                    make_beat(
                        "Minh mở tập hồ sơ trên bàn gỗ.",
                        actors=[f"C-{char_id}"],
                        because="Xem đủ trang chưa.",
                    ),
                    make_beat(
                        "Minh cất tập hồ sơ vào cặp.",
                        actors=[f"C-{char_id}"],
                        because="Chuẩn bị rời thư viện.",
                    ),
                ],
            },
        ],
        "ends_on": {"kind": "lửng nhẹ", "text": "Minh cất tập hồ sơ vào cặp."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _valid_summarize(char_id: int, quote_text: str) -> dict[str, Any]:
    return {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Thư viện",
                "time_of_day": "morning",
                "time_expr": {
                    "text": "buổi sáng",
                    "anchor": "previous_chapter",
                    "offset_days": 1,
                    "certainty": "exact",
                },
                "present": [{"character": f"C-{char_id}", "mode": "active"}],
                "summary": "Minh lấy hồ sơ ở thư viện.",
            },
            {
                "scene_index": 2,
                "location": "Phòng đọc",
                "time_of_day": "afternoon",
                "time_expr": {
                    "text": "buổi chiều",
                    "anchor": "previous_scene",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": [{"character": f"C-{char_id}", "mode": "active"}],
                "summary": "Minh kiểm tra lại hồ sơ.",
            },
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Minh tìm thấy hồ sơ.",
                "participants": [f"C-{char_id}"],
                "kind": "action",
                "quote": quote_text,
            }
        ],
        "chapter_summary": "Minh tìm được hồ sơ trong thư viện.",
        "one_line": "Minh lấy hồ sơ.",
        "new_names": [],
        "ends_at": {"location": "Phòng đọc", "hanging": "Minh chuẩn bị rời đi."},
    }


def _valid_update_state() -> dict[str, Any]:
    return {
        "review": "Mọi thứ khớp.",
        "state_changes": [],
        "relation_changes": [],
        "bond_proposals": [],
        "goal_changes": [],
        "knowledge": [],
        "thread_updates": [],
        "debt_updates": [],
        "new_debts": [],
        "address_used": [],
        "core_change_proposals": [],
    }


def _make_auth_client(tmp_path: Path, cfg_path: Path | None = None) -> TestClient:
    db_path = tmp_path / "api_nv06.db"
    app = create_app(database_path=db_path, config_path=cfg_path)
    client = TestClient(app)
    res_setup = client.post("/api/auth/setup", json={"password": "mat-khau-test-123"})
    assert res_setup.status_code in (200, 201, 204)
    return client


# ---------------------------------------------------------------------------
# 5.2 Migration 046
# ---------------------------------------------------------------------------


def test_5_2_migration_046_upgrades_v45_and_preserves_old_rows(tmp_path: Path) -> None:
    migs_src = _REPO_ROOT / "app" / "storage" / "migrations"
    migs_45 = tmp_path / "migs_45"
    migs_45.mkdir()
    for mig in sorted(migs_src.glob("*.sql")):
        ver = int(mig.name.split("_", 1)[0])
        if ver <= 45:
            shutil.copy2(mig, migs_45 / mig.name)

    db_path = tmp_path / "upgrade_v45.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    schema_sql = (_REPO_ROOT / "app" / "storage" / "schema.sql").read_text(encoding="utf-8")
    raw.executescript(schema_sql)
    ver_before = apply_migrations(raw, migs_45)
    assert ver_before == 45

    raw.execute(
        "INSERT INTO writing_step ("
        "writing_run_id, role, model, input_json, output_text, "
        "input_tokens, output_tokens, finish_reason, elapsed_ms, error, "
        "prompt_version, switches_json, gate_results_json, created_at"
        ") VALUES (NULL, 'quick_chat', 'm-cu', '{\"messages\":[]}', 'ket qua cu', "
        "10, 5, 'stop', 120, '', '{}', '{}', '[]', '2026-12-01T00:00:00+07:00')"
    )
    raw.commit()
    raw.close()

    upgraded = open_database(db_path)
    try:
        assert upgraded.execute("PRAGMA user_version").fetchone()[0]  == 56
        cols = {
            row["name"]
            for row in upgraded.execute("PRAGMA table_info(writing_step)").fetchall()
        }
        for col in (
            "attempt_index",
            "first_token_ms",
            "max_output_tokens_sent",
            "max_output_tokens_source",
            "error_kind",
        ):
            assert col in cols

        row = upgraded.execute("SELECT * FROM writing_step").fetchone()
        assert row is not None
        assert row["role"] == "quick_chat"
        assert row["model"] == "m-cu"
        assert row["output_text"] == "ket qua cu"
        assert row["attempt_index"] is None
        assert row["first_token_ms"] is None
        assert row["max_output_tokens_sent"] is None
        assert row["max_output_tokens_source"] is None
        assert row["error_kind"] is None
    finally:
        upgraded.close()


# ---------------------------------------------------------------------------
# 5.3 Cấu hình theo vai
# ---------------------------------------------------------------------------


def test_5_3_role_params_defaults_book_override_and_validation(tmp_path: Path) -> None:
    conn, book_id, ch_id, _ = _seed_book_and_chapter(tmp_path)
    try:
        cfg = _make_config(primary_max_output_tokens=16384)
        update_preset(
            conn,
            None,
            {
                "role_temperatures": {"summarize": 0.45, "draft": 0.8},
                "role_max_output_tokens": {"summarize": 2048},
                "role_reasoning_efforts": {"summarize": "low"},
            },
            config=cfg,
        )
        # Preset sách đè riêng summarize, vẫn giữ draft của chung
        update_preset(
            conn,
            book_id,
            {
                "role_temperatures": {"summarize": 0.35},
                "role_max_output_tokens": {"summarize": 1024},
                "role_reasoning_efforts": {"summarize": "medium"},
            },
            config=cfg,
        )
        eff = get_effective_preset(conn, book_id)
        assert eff["role_temperatures"]["summarize"] == 0.35
        assert eff["role_temperatures"]["draft"] == 0.8
        assert eff["role_temperatures"]["update_state"] == 0.2

        # Gửi summarize và draft (draft dùng preset mặc định không nhiệt độ/suy nghĩ)
        t_role, rec_role = _make_queued_transport([{"content": "Tóm tắt"}, {"content": "Nháp"}])
        call_role(conn, "summarize", "P1", eff, config=cfg, transport=t_role, chapter_id=ch_id)
        call_role(conn, "draft", "P2", DEFAULT_PRESET, config=cfg, transport=t_role, chapter_id=ch_id)

        assert rec_role[0]["temperature"] == 0.35
        assert rec_role[0]["max_tokens"] == 1024
        assert rec_role[0]["reasoning_effort"] == "medium"

        assert "temperature" not in rec_role[1]
        assert "reasoning_effort" not in rec_role[1]
        assert rec_role[1]["max_tokens"] == 16384

        # Preset mặc định: summarize, update_state, consolidate gửi 0.2; draft không gửi
        t_def, rec_def = _make_queued_transport([{"content": "A"}, {"content": "B"}, {"content": "C"}, {"content": "D"}])
        for r in ("summarize", "update_state", "consolidate", "draft"):
            call_role(conn, r, f"Test {r}", DEFAULT_PRESET, config=cfg, transport=t_def, chapter_id=ch_id)
        assert rec_def[0]["temperature"] == 0.2
        assert rec_def[1]["temperature"] == 0.2
        assert rec_def[2]["temperature"] == 0.2
        assert "temperature" not in rec_def[3]

        # Trần vai > trần model -> từ chối
        with pytest.raises(ValueError, match="lớn hơn trần của model"):
            update_preset(
                conn,
                None,
                {"role_max_output_tokens": {"draft": 20000}},
                config=cfg,
            )

        # Khóa temperature chung bị từ chối như khóa lạ
        with pytest.raises(ValueError, match="Khóa không hợp lệ trong thiết lập sẵn: 'temperature'"):
            update_preset(conn, None, {"temperature": 0.5}, config=cfg)
    finally:
        conn.close()


def test_5_3_api_rejects_role_max_output_tokens_above_model_cap(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        '[connection]\nfirst_token_timeout_s = 5\nstream_gap_timeout_s = 2\nretry_count = 1\n\n'
        '[defaults]\nchat_model = "model-chinh"\nembedding_model = ""\n\n'
        '[[provider]]\nname = "mock"\nkind = "openai_compatible"\nbase_url = "https://mock.local/v1"\napi_key = "sk-1"\n\n'
        '[[model]]\nname = "model-chinh"\nprovider = "mock"\nmax_output_tokens = 8000\n',
        encoding="utf-8",
    )
    client = _make_auth_client(tmp_path, cfg_path=cfg_path)
    res_bad = client.put(
        "/api/presets",
        json={"config_json": {"role_max_output_tokens": {"draft": 9000}}},
    )
    assert res_bad.status_code == 400
    detail = res_bad.json()["detail"]
    assert "Viết chương" in detail
    assert "9.000" in detail
    assert "8.000" in detail
    assert "draft" not in detail


# ---------------------------------------------------------------------------
# 5.4 Không còn trần số cứng
# ---------------------------------------------------------------------------


def test_5_4_no_hardcoded_max_output_tokens_and_role_warnings(tmp_path: Path) -> None:
    bad_cfg = tmp_path / "no_max_out.toml"
    bad_cfg.write_text(
        '[connection]\nfirst_token_timeout_s = 5\nstream_gap_timeout_s = 2\nretry_count = 1\n\n'
        '[defaults]\nchat_model = "m1"\nembedding_model = ""\n\n'
        '[[provider]]\nname = "p1"\nkind = "openai_compatible"\nbase_url = "https://mock.local/v1"\napi_key = "k"\n\n'
        '[[model]]\nname = "m1"\nprovider = "p1"\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="max_output_tokens"):
        load_config(bad_cfg)

    cfg = _make_config(primary_max_output_tokens=40000)
    # Trần của vai dưới ngưỡng -> kích hoạt cảnh báo RF5 / B5 dù model lớn
    preset_low_caps = copy.deepcopy(DEFAULT_PRESET)
    preset_low_caps["role_max_output_tokens"] = {"refine": 8000, "brief": 16000}
    rf_warns = _compute_refine_warnings(preset_low_caps, cfg)
    b_warns = _compute_b5_warnings(preset_low_caps, cfg)
    assert [w["code"] for w in rf_warns] == ["RF5"]
    assert "8000" in rf_warns[0]["message"]
    assert [w["code"] for w in b_warns] == ["B5"]
    assert "16000" in b_warns[0]["message"]

    # Trần của vai >= ngưỡng -> không cảnh báo
    preset_ok_caps = copy.deepcopy(DEFAULT_PRESET)
    preset_ok_caps["role_max_output_tokens"] = {"refine": 32000, "brief": 32000}
    assert _compute_refine_warnings(preset_ok_caps, cfg) == []
    assert _compute_b5_warnings(preset_ok_caps, cfg) == []


# ---------------------------------------------------------------------------
# 5.5 Model dự phòng theo vai, không tự chuyển
# ---------------------------------------------------------------------------


def test_5_5_no_auto_fallback_and_load_old_config_with_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.ai_gateway.client._RETRY_BACKOFF_S", 0.01)
    old_toml = tmp_path / "old_config.toml"
    old_toml.write_text(
        '[connection]\nfirst_token_timeout_s = 5\nstream_gap_timeout_s = 2\nretry_count = 1\n\n'
        '[defaults]\nchat_model = "m-chinh"\nfallback_model = "m-du-phong"\nembedding_model = ""\n\n'
        '[[provider]]\nname = "p1"\nkind = "openai_compatible"\nbase_url = "https://mock.local/v1"\napi_key = "k"\n\n'
        '[[model]]\nname = "m-chinh"\nprovider = "p1"\nmax_output_tokens = 12345\n',
        encoding="utf-8",
    )
    loaded = load_config(old_toml)
    assert loaded["defaults"]["fallback_model"] == "m-du-phong"

    cfg = _make_config(retry_count=1, defaults_fallback_model="model-du-phong")
    transport, recorded = _make_queued_transport(
        [
            {"exception": httpx.ConnectError("Lỗi 1")},
            {"exception": httpx.ConnectError("Lỗi 2")},
        ]
    )
    with pytest.raises(AIGatewayError):
        call_chat([{"role": "user", "content": "Xin chào"}], config=cfg, transport=transport)
    assert [r["model"] for r in recorded] == ["model-chinh", "model-chinh"]


def test_5_5_resume_with_fallback_model_for_failed_step_only_and_cap_clamp(
    tmp_path: Path,
) -> None:
    conn, book_id, ch_id, char_id = _seed_book_and_chapter(tmp_path)
    try:
        cfg = _make_config(
            primary_max_output_tokens=16000,
            fallback_max_output_tokens=4096,
            retry_count=0,
        )
        # refine có model dự phòng = model-nho (trần 4096) và trần vai = 12000 (> 4096)
        update_preset(
            conn,
            book_id,
            {
                "brief_enabled": False,
                "role_fallback_models": {"refine": "model-nho"},
                "role_max_output_tokens": {"refine": 12000},
            },
            config=cfg,
        )

        outline_json = _valid_outline(char_id)
        draft_text = (
            "Buổi sáng Minh bước vào thư viện yên tĩnh để tìm tập hồ sơ quan trọng. "
            "Cậu nhìn quanh các dãy kệ gỗ cao sát trần và bước nhẹ tới góc phòng.\n\n"
            "Sau vài phút tìm kiếm kỹ lưỡng, Minh rút tập hồ sơ màu xanh ra khỏi ngăn trên cùng."
        )
        refined_text = (
            "Buổi sáng Minh bước vào thư viện yên tĩnh để tìm tập hồ sơ quan trọng. "
            "Cậu nhìn quanh các dãy kệ gỗ cao sát trần rồi bước nhẹ tới góc phòng.\n\n"
            "Sau vài phút tìm kiếm kỹ lưỡng, Minh rút tập hồ sơ màu xanh ra khỏi ngăn trên cùng."
        )
        sum_json = _valid_summarize(char_id, "Minh rút tập hồ sơ màu xanh ra khỏi ngăn trên cùng.")
        upd_json = _valid_update_state()

        transport, recorded = _make_queued_transport(
            [
                # 1. outlining
                {"content": json.dumps(outline_json, ensure_ascii=False)},
                # 2. drafting
                {"content": draft_text},
                # 3. refining lần đầu -> 524 lỗi
                {"status": 524, "text": "Timeout"},
                # 4. resume bằng model dự phòng: refine lần 1 trượt chốt (quá ngắn)
                {"content": "Quá ngắn."},
                # 5. refine lần 2 (vẫn trong cùng bước lỗi -> vẫn model dự phòng) đạt
                {"content": refined_text},
                # 6. summarizing -> quay lại model chính
                {"content": json.dumps(sum_json, ensure_ascii=False)},
                # 7. updating_state -> quay lại model chính
                {"content": json.dumps(upd_json, ensure_ascii=False)},
            ]
        )

        run1 = create_writing_run(conn, ch_id, "Minh lấy hồ sơ", config=cfg, transport=transport)
        assert run1["status"] == "awaiting_outline_approval"

        run2 = approve_outline(conn, run1["id"], outline_json, config=cfg, transport=transport)
        assert run2["status"] == "error"
        assert run2["failed_status"] == "refining"
        assert run2["fallback_model"] == "model-nho"

        run3 = resume_writing_run(
            conn,
            run2["id"],
            config=cfg,
            transport=transport,
            use_fallback_model=True,
        )
        assert run3["status"] == "done"
        assert run3["fallback_model"] is None

        # Kiểm tra từng request model và max_tokens
        assert [r["model"] for r in recorded] == [
            "model-chinh",
            "model-chinh",
            "model-chinh",
            "model-nho",
            "model-nho",
            "model-chinh",
            "model-chinh",
        ]
        # Mục 4(c): vai refine đặt 12000 nhưng model-nho chỉ 4096 -> hạ xuống 4096
        assert recorded[3]["max_tokens"] == 4096
        assert recorded[4]["max_tokens"] == 4096

        steps = list(reversed(list_writing_steps(conn, chapter_id=ch_id)))
        refine_steps = [s for s in steps if s["role"] == "refine"]
        assert [s["model"] for s in refine_steps] == ["model-chinh", "model-nho", "model-nho"]
        assert [s["attempt_index"] for s in refine_steps] == [1, 2, 3]
        assert refine_steps[0]["max_output_tokens_sent"] == 12000
        assert refine_steps[0]["max_output_tokens_source"] == "role"
        assert refine_steps[1]["max_output_tokens_sent"] == 4096
        assert refine_steps[1]["max_output_tokens_source"] == "model"
        assert refine_steps[2]["max_output_tokens_sent"] == 4096
        assert refine_steps[2]["max_output_tokens_source"] == "model"

        # Không lưu thành cài đặt
        assert get_effective_preset(conn, book_id)["role_models"] == {}
    finally:
        conn.close()


def test_5_5_api_rejects_fallback_resume_when_role_has_no_fallback(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        '[connection]\nfirst_token_timeout_s = 5\nstream_gap_timeout_s = 2\nretry_count = 0\n\n'
        '[defaults]\nchat_model = "model-chinh"\nembedding_model = ""\n\n'
        '[[provider]]\nname = "mock"\nkind = "openai_compatible"\nbase_url = "https://mock.local/v1"\napi_key = "sk-1"\n\n'
        '[[model]]\nname = "model-chinh"\nprovider = "mock"\nmax_output_tokens = 8192\n',
        encoding="utf-8",
    )
    client = _make_auth_client(tmp_path, cfg_path=cfg_path)
    b_id = client.post("/api/books", json={"title": "Sách"}).json()["id"]
    ch_id = client.post(f"/api/books/{b_id}/chapters", json={"title": "Ch 1"}).json()["id"]

    transport, _ = _make_queued_transport([{"status": 524, "text": "Timeout"}])
    client.app.state.ai_transport = transport

    res_create = client.post(
        "/api/writing_runs",
        json={"chapter_id": ch_id, "direction": "Viết cảnh đầu"},
    )
    assert res_create.status_code == 200
    run_data = res_create.json()
    assert run_data["status"] == "error"
    assert run_data["fallback_model"] is None

    res_fb = client.post(
        f"/api/writing_runs/{run_data['id']}/resume",
        json={"use_fallback_model": True},
    )
    assert res_fb.status_code == 400
    assert "chưa cài model dự phòng" in res_fb.json()["detail"]


# ---------------------------------------------------------------------------
# 5.6 Cột chẩn đoán & toàn bộ 13 error_kind
# ---------------------------------------------------------------------------


def test_5_6_diagnostics_sequence_503_gate_failed_pass_and_first_token_ms(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.ai_gateway.client._RETRY_BACKOFF_S", 0.01)
    conn, _, ch_id, _ = _seed_book_and_chapter(tmp_path)
    try:
        cfg = _make_config(retry_count=1)
        transport, _ = _make_queued_transport(
            [
                # 1. 503 retryable
                {"status": 503, "text": "Busy"},
                # 2. JSON hợp lệ nhưng trượt cửa kiểm
                {
                    "stream_obj": _DelayedChunkStream(
                        [
                            (0.02, {"choices": [{"delta": {"content": "<think>nghi</think>"}, "finish_reason": None}]}),
                            (0.01, {"choices": [{"delta": {"content": "{\"ok\": false}"}, "finish_reason": "stop"}]}),
                        ]
                    )
                },
                # 3. Đạt
                {"content": "{\"ok\": true}"},
            ]
        )

        res = call_role_json(
            conn,
            "outline",
            "Kiểm tra chẩn đoán",
            DEFAULT_PRESET,
            check=lambda d: [] if d.get("ok") else [{"code": "K1", "message": "Chưa ok"}],
            config=cfg,
            transport=transport,
            chapter_id=ch_id,
        )
        assert res["result"] == "retried"

        steps = list(reversed(list_writing_steps(conn, chapter_id=ch_id)))
        assert len(steps) == 3
        assert [s["attempt_index"] for s in steps] == [1, 2, 3]
        assert [s["error_kind"] for s in steps] == ["server_error", "gate_failed", None]
        assert steps[0]["first_token_ms"] is None
        assert isinstance(steps[1]["first_token_ms"], int) and steps[1]["first_token_ms"] >= 0
        assert isinstance(steps[2]["first_token_ms"], int) and steps[2]["first_token_ms"] >= 0
    finally:
        conn.close()


def test_5_6_all_13_error_kinds_assigned_structurally(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.ai_gateway.client._RETRY_BACKOFF_S", 0.01)
    conn, _, ch_id, _ = _seed_book_and_chapter(tmp_path)
    try:
        cfg = _make_config(retry_count=0, first_token_timeout_s=0.15, stream_gap_timeout_s=0.15)
        seen_kinds: set[str] = set()

        def _expect_call_role_error(
            spec: dict[str, Any],
            expected_kind: str,
            *,
            stream: bool = False,
        ) -> None:
            t, _ = _make_queued_transport([spec])
            with pytest.raises(AIGatewayError):
                call_role(
                    conn,
                    "draft",
                    "Test",
                    DEFAULT_PRESET,
                    stream=stream,
                    config=cfg,
                    transport=t,
                    chapter_id=ch_id,
                )
            latest = list_writing_steps(conn, chapter_id=ch_id)[0]
            assert latest["error_kind"] == expected_kind
            seen_kinds.add(expected_kind)
            if expected_kind == "gateway_cut":
                assert latest["first_token_ms"] is None

        # 1. gateway_cut (524)
        _expect_call_role_error({"status": 524, "text": "Cut"}, "gateway_cut")
        # 2. first_token_timeout
        _expect_call_role_error({"exception": httpx.ReadTimeout("Timeout")}, "first_token_timeout")
        # 3. stream_gap_timeout
        _expect_call_role_error(
            {
                "stream_obj": _DelayedChunkStream(
                    [
                        (0.01, {"choices": [{"delta": {"content": "A"}, "finish_reason": None}]}),
                        (0.35, {"choices": [{"delta": {"content": "B"}, "finish_reason": "stop"}]}),
                    ]
                )
            },
            "stream_gap_timeout",
            stream=True,
        )
        # 4. network_error
        _expect_call_role_error({"exception": httpx.ConnectError("No net")}, "network_error")
        # 5. rate_limited
        _expect_call_role_error({"status": 429, "text": "Too many"}, "rate_limited")
        # 6. server_error
        _expect_call_role_error({"status": 502, "text": "Bad gateway"}, "server_error")
        # 7. auth_error
        _expect_call_role_error({"status": 401, "text": "Bad key"}, "auth_error")
        # 8. request_error
        _expect_call_role_error({"status": 400, "text": "Bad req"}, "request_error")
        # 9. stopped (dừng giữa chừng khi đang stream trên writing_run)
        from app.pipeline.writing_run import _clear_stop_event, _register_stop_event

        t_stop, _ = _make_queued_transport(
            [
                {
                    "stream_obj": _DelayedChunkStream(
                        [
                            (0.01, {"choices": [{"delta": {"content": "Đoạn dở "}, "finish_reason": None}]}),
                            (0.5, {"choices": [{"delta": {"content": "Phần sau"}, "finish_reason": "stop"}]}),
                        ]
                    )
                }
            ]
        )
        run_cur = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) VALUES (?, 'd', 'drafting', '2026-12-10T00:00:00+07:00')",
            (ch_id,),
        )
        stopped_writing_run_id = int(run_cur.lastrowid)
        conn.commit()
        ev_run = _register_stop_event(stopped_writing_run_id)
        stopper = threading.Timer(0.08, ev_run.set)
        try:
            stopper.start()
            with pytest.raises(AIGatewayError):
                call_role(
                    conn,
                    "draft",
                    "Stop run",
                    DEFAULT_PRESET,
                    writing_run_id=stopped_writing_run_id,
                    stream=True,
                    config=cfg,
                    transport=t_stop,
                    chapter_id=ch_id,
                )
            latest_stop = list_writing_steps(conn, chapter_id=ch_id)[0]
            assert latest_stop["error_kind"] == "stopped"
            seen_kinds.add("stopped")
        finally:
            stopper.cancel()
            _clear_stop_event(stopped_writing_run_id, ev_run)

        # 10. empty_response
        t_emp, _ = _make_queued_transport([{"content": "<think>chi nghi khong noi"}, {"content": ""}])
        call_role(conn, "draft", "Empty", DEFAULT_PRESET, config=cfg, transport=t_emp, chapter_id=ch_id)
        assert list_writing_steps(conn, chapter_id=ch_id)[0]["error_kind"] == "empty_response"
        seen_kinds.add("empty_response")

        # 11. truncated_output
        t_trunc, _ = _make_queued_transport([{"content": "Cat ngan", "finish_reason": "length"}])
        call_role(conn, "draft", "Trunc", DEFAULT_PRESET, config=cfg, transport=t_trunc, chapter_id=ch_id)
        assert list_writing_steps(conn, chapter_id=ch_id)[0]["error_kind"] == "truncated_output"
        seen_kinds.add("truncated_output")

        # 12. invalid_json & 13. gate_failed
        t_json, _ = _make_queued_transport(
            [{"content": "{not json"}, {"content": "{\"valid\": false}"}]
        )
        call_role_json(
            conn,
            "outline",
            "JSON",
            DEFAULT_PRESET,
            check=lambda d: [{"code": "K1", "message": "Sai"}] if not d.get("valid") else [],
            config=cfg,
            transport=t_json,
            chapter_id=ch_id,
        )
        last_two = list_writing_steps(conn, chapter_id=ch_id)[:2]
        assert last_two[1]["error_kind"] == "invalid_json"
        assert last_two[0]["error_kind"] == "gate_failed"
        seen_kinds.add("invalid_json")
        seen_kinds.add("gate_failed")

        assert len(seen_kinds) == 13
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5.7 Token suy nghĩ khi stream
# ---------------------------------------------------------------------------


def test_5_7_reasoning_tokens_stream_preserve_and_null_when_absent(tmp_path: Path) -> None:
    conn, _, ch_id, _ = _seed_book_and_chapter(tmp_path)
    try:
        cfg = _make_config()

        # Ca 1: mảnh cuối có completion_tokens_details.reasoning_tokens
        t1, _ = _make_queued_transport(
            [
                {
                    "parts": ["Đoạn 1 ", "đoạn 2"],
                    "usage": {
                        "prompt_tokens": 120,
                        "completion_tokens": 80,
                        "completion_tokens_details": {"reasoning_tokens": 345},
                    },
                }
            ]
        )
        call_role(conn, "draft", "P1", DEFAULT_PRESET, stream=True, config=cfg, transport=t1, chapter_id=ch_id)
        assert list_writing_steps(conn, chapter_id=ch_id)[0]["reasoning_tokens"] == 345

        # Ca 2: mảnh trước có reasoning_tokens, mảnh sau có usage nhưng thiếu details (và prompt_tokens null) -> không mất số
        stream_multi_usage = _DelayedChunkStream(
            [
                (
                    0.0,
                    {
                        "choices": [{"delta": {"content": "Một "}, "finish_reason": None}],
                        "usage": {
                            "prompt_tokens": 50,
                            "completion_tokens": 10,
                            "completion_tokens_details": {"reasoning_tokens": 210},
                        },
                    },
                ),
                (
                    0.0,
                    {
                        "choices": [{"delta": {"content": "hai"}, "finish_reason": "stop"}],
                        "usage": {
                            "prompt_tokens": 50,
                            "completion_tokens": 25,
                            "completion_tokens_details": None,
                        },
                    },
                ),
            ]
        )
        t2, _ = _make_queued_transport([{"stream_obj": stream_multi_usage}])
        call_role(conn, "draft", "P2", DEFAULT_PRESET, stream=True, config=cfg, transport=t2, chapter_id=ch_id)
        step2 = list_writing_steps(conn, chapter_id=ch_id)[0]
        assert step2["input_tokens"] == 50
        assert step2["output_tokens"] == 25
        assert step2["reasoning_tokens"] == 210

        # Ca 3: không có reasoning_tokens -> None (không phải 0)
        t3, _ = _make_queued_transport(
            [{"parts": ["Ba"], "usage": {"prompt_tokens": 30, "completion_tokens": 12}}]
        )
        call_role(conn, "draft", "P3", DEFAULT_PRESET, stream=True, config=cfg, transport=t3, chapter_id=ch_id)
        step3 = list_writing_steps(conn, chapter_id=ch_id)[0]
        assert step3["reasoning_tokens"] is None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5.8 Tổng token chương
# ---------------------------------------------------------------------------


def test_5_8_chapter_token_usage_sum_and_missing_count_api(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        '[connection]\nfirst_token_timeout_s = 5\nstream_gap_timeout_s = 2\nretry_count = 0\n\n'
        '[defaults]\nchat_model = "model-chinh"\nembedding_model = ""\n\n'
        '[[provider]]\nname = "mock"\nkind = "openai_compatible"\nbase_url = "https://mock.local/v1"\napi_key = "sk-1"\n\n'
        '[[model]]\nname = "model-chinh"\nprovider = "mock"\nmax_output_tokens = 16384\n',
        encoding="utf-8",
    )
    client = _make_auth_client(tmp_path, cfg_path=cfg_path)
    b_id = client.post("/api/books", json={"title": "Sách token"}).json()["id"]
    c_res = client.post(
        f"/api/books/{b_id}/characters", json={"name": "Lan", "tier": "main"}
    )
    char_id = c_res.json()["id"]
    ch_id = client.post(f"/api/books/{b_id}/chapters", json={"title": "Ch 1"}).json()["id"]
    client.put(
        "/api/presets",
        json={"config_json": {"brief_enabled": False, "auto_refine": False}},
    )

    outline_json = _valid_outline(char_id)
    sum_json = _valid_summarize(char_id, "Lan mở cửa bước vào phòng sáng đèn.")
    upd_json = _valid_update_state()

    transport, _ = _make_queued_transport(
        [
            {
                "content": json.dumps(outline_json, ensure_ascii=False),
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "completion_tokens_details": {"reasoning_tokens": 10}},
            },
            {
                "content": "Lan mở cửa bước vào phòng sáng đèn.",
                "usage": {"prompt_tokens": 200, "completion_tokens": 120, "prompt_tokens_details": {"cached_tokens": 40}},
            },
            {
                "content": json.dumps(sum_json, ensure_ascii=False),
                "usage": {"prompt_tokens": 150, "completion_tokens": 60},
            },
            {
                "content": json.dumps(upd_json, ensure_ascii=False),
                "usage": {"prompt_tokens": 180, "completion_tokens": 70},
            },
        ]
    )
    client.app.state.ai_transport = transport

    r1 = client.post("/api/writing_runs", json={"chapter_id": ch_id, "direction": "Lan vào phòng"}).json()
    r2 = client.post(
        f"/api/writing_runs/{r1['id']}/approve_outline",
        json={"outline": outline_json},
    ).json()
    assert r2["status"] == "done"

    usage_res = client.get(f"/api/chapters/{ch_id}/token_usage")
    assert usage_res.status_code == 200
    usage = usage_res.json()
    assert usage["total"]["call_count"] == 4
    assert usage["total"]["input_tokens"] == 100 + 200 + 150 + 180
    assert usage["total"]["output_tokens"] == 50 + 120 + 60 + 70
    assert usage["total"]["reasoning_tokens"] == 10
    assert usage["total"]["cached_input_tokens"] == 40
    assert usage["total"]["missing_token_calls"] == 0
    assert usage["total"]["missing_note"] == ""
    by_role = {item["role"]: item for item in usage["roles"]}
    assert by_role["outline"]["call_count"] == 1
    assert by_role["draft"]["call_count"] == 1
    assert by_role["summarize"]["call_count"] == 1
    assert by_role["update_state"]["call_count"] == 1
    assert by_role["summarize"]["reasoning_tokens"] is None

    # Thêm 1 lần gọi thiếu số -> báo "thiếu số ở 1 lần gọi"
    conn = open_database(tmp_path / "api_nv06.db")
    try:
        t_miss, _ = _make_queued_transport([{"status": 524, "text": "Cut"}])
        with pytest.raises(AIGatewayError):
            call_role(
                conn,
                "draft",
                "Thiếu số",
                DEFAULT_PRESET,
                config=_make_config(retry_count=0),
                transport=t_miss,
                chapter_id=ch_id,
            )
        usage2 = get_chapter_token_usage(conn, ch_id)
        assert usage2["total"]["call_count"] == 5
        assert usage2["total"]["missing_token_calls"] == 1
        assert usage2["total"]["missing_note"] == "thiếu số ở 1 lần gọi"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5.9 Nhật ký file JSONL
# ---------------------------------------------------------------------------


def test_5_9_jsonl_call_log_contents_toggle_and_retention(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    start_call_log_session(log_dir=log_dir, enabled=True)

    conn, _, ch_id, _ = _seed_book_and_chapter(tmp_path)
    try:
        prompt_secret = "BI_MAT_LOI_NHAN_XYZ_999"
        output_secret = "BI_MAT_CAU_TRA_LOI_ABC_888"
        cfg = _make_config(ai_call_log_enabled=True)
        transport, _ = _make_queued_transport(
            [
                {
                    "content": f"Phản hồi chứa {output_secret}",
                    "usage": {"prompt_tokens": 99, "completion_tokens": 33},
                }
            ]
        )
        call_role(
            conn,
            "draft",
            f"Hãy viết cảnh với {prompt_secret}",
            DEFAULT_PRESET,
            config=cfg,
            transport=transport,
            chapter_id=ch_id,
        )

        files = list(log_dir.glob("ai_calls_*.jsonl"))
        assert len(files) == 1
        lines = files[0].read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1
        assert prompt_secret not in files[0].read_text(encoding="utf-8")
        assert output_secret not in files[0].read_text(encoding="utf-8")

        entry = json.loads(lines[0])
        assert entry["role"] == "draft"
        assert entry["model"] == "model-chinh"
        assert entry["attempt_index"] == 1
        assert entry["estimated_input_tokens"] > 0
        assert entry["input_tokens"] == 99
        assert entry["output_tokens"] == 33
        assert entry["max_output_tokens_sent"] == 16384
        assert entry["max_output_tokens_source"] == "model"

        # Tắt bằng cấu hình -> không ghi file mới
        disabled_dir = tmp_path / "logs_disabled"
        start_call_log_session(log_dir=disabled_dir, enabled=False)
        cfg_off = _make_config(ai_call_log_enabled=False)
        t_off, _ = _make_queued_transport([{"content": "OK"}])
        call_role(conn, "draft", "Test off", DEFAULT_PRESET, config=cfg_off, transport=t_off, chapter_id=ch_id)
        assert not disabled_dir.exists() or list(disabled_dir.glob("ai_calls_*.jsonl")) == []

        # Dọn file cũ hơn 14 ngày khi khởi động
        retain_dir = tmp_path / "logs_retain"
        retain_dir.mkdir()
        old_file = retain_dir / "ai_calls_20250101_000000.jsonl"
        new_file = retain_dir / "ai_calls_20261209_000000.jsonl"
        old_file.write_text("{}\n", encoding="utf-8")
        new_file.write_text("{}\n", encoding="utf-8")
        now_ts = time.time()
        os.utime(old_file, (now_ts - 15 * 86400, now_ts - 15 * 86400))
        os.utime(new_file, (now_ts - 2 * 86400, now_ts - 2 * 86400))

        removed = cleanup_old_call_logs(log_dir=retain_dir, retention_days=14, now=now_ts)
        assert removed == 1
        assert not old_file.exists()
        assert new_file.exists()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5.10 Ghi sổ hoặc ghi nhật ký file hỏng không làm hỏng chương
# ---------------------------------------------------------------------------


def test_5_10_step_insert_failure_does_not_break_draft_or_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    conn, book_id, ch_id, char_id = _seed_book_and_chapter(tmp_path)
    try:
        cfg = _make_config()
        update_preset(conn, book_id, {"brief_enabled": False, "auto_refine": False}, config=cfg)

        outline_json = _valid_outline(char_id)
        draft_text = "Minh bước qua cổng thư viện cũ kỹ dưới ánh nắng chiều."
        sum_json = _valid_summarize(char_id, draft_text)
        upd_json = _valid_update_state()

        transport, _ = _make_queued_transport(
            [
                {"content": json.dumps(outline_json, ensure_ascii=False)},
                {"content": draft_text},
                {"content": json.dumps(sum_json, ensure_ascii=False)},
                {"content": json.dumps(upd_json, ensure_ascii=False)},
            ]
        )

        run1 = create_writing_run(conn, ch_id, "Minh vào thư viện", config=cfg, transport=transport)

        def _broken_insert(*args: Any, **kwargs: Any) -> int:
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr("app.pipeline.writing_step._insert_writing_step", _broken_insert)

        with caplog.at_level(logging.WARNING, logger="app.pipeline.writing_step"):
            run2 = approve_outline(conn, run1["id"], outline_json, config=cfg, transport=transport)

        assert run2["status"] == "done"
        versions = list_chapter_versions(conn, ch_id)
        assert any(v["source"] == "ai_draft" and draft_text in v["content"] for v in versions)
        assert any("writing_step" in rec.message for rec in caplog.records)
    finally:
        conn.close()


def test_5_10_call_log_file_failure_does_not_break_draft_or_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    conn, book_id, ch_id, char_id = _seed_book_and_chapter(tmp_path)
    try:
        cfg = _make_config()
        update_preset(conn, book_id, {"brief_enabled": False, "auto_refine": False}, config=cfg)

        outline_json = _valid_outline(char_id)
        draft_text = "Minh mở trang sách đầu tiên trên bàn gỗ."
        sum_json = _valid_summarize(char_id, draft_text)
        upd_json = _valid_update_state()

        transport, _ = _make_queued_transport(
            [
                {"content": json.dumps(outline_json, ensure_ascii=False)},
                {"content": draft_text},
                {"content": json.dumps(sum_json, ensure_ascii=False)},
                {"content": json.dumps(upd_json, ensure_ascii=False)},
            ]
        )

        run1 = create_writing_run(conn, ch_id, "Minh đọc sách", config=cfg, transport=transport)

        def _broken_open(*args: Any, **kwargs: Any) -> Any:
            raise OSError("disk full")

        monkeypatch.setattr("app.ai_gateway.call_log.open", _broken_open, raising=False)

        with caplog.at_level(logging.WARNING, logger="app.ai_gateway.call_log"):
            run2 = approve_outline(conn, run1["id"], outline_json, config=cfg, transport=transport)

        assert run2["status"] == "done"
        ch = get_chapter(conn, ch_id)
        assert ch is not None and ch["current_chapter_version_id"] is not None
        assert any("nhật ký file" in rec.message for rec in caplog.records)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5.11 Giao diện (kiểm tĩnh)
# ---------------------------------------------------------------------------


def test_5_11_static_ui_role_fields_fallback_button_and_chapter_summary() -> None:
    presets_js = (_REPO_ROOT / "web" / "js" / "presets.js").read_text(encoding="utf-8")
    assert "preset-temperature" not in presets_js
    assert 'key: "temperature"' not in presets_js
    # 8b.9a (5.6): id các ô trong trang Vai AI đổi theo trang mẫu (m-, fb-, t-, o-, th-)
    for prefix in (
        "m-${rKey}",
        "fb-${rKey}",
        "t-${rKey}",
        "o-${rKey}",
        "th-${rKey}",
    ):
        assert prefix in presets_js
    for label in ("Theo model", "Tắt", "Thấp", "Vừa", "Cao"):
        assert label in presets_js
    ui_text_check = (_REPO_ROOT / "web" / "js" / "ui_text.js").read_text(encoding="utf-8")
    assert "rl_temp" in presets_js and "rl_temp:" in ui_text_check

    runs_js = (_REPO_ROOT / "web" / "js" / "writing_runs.js").read_text(encoding="utf-8")
    ui_text_js = (_REPO_ROOT / "web" / "js" / "ui_text.js").read_text(encoding="utf-8")
    assert "run_resume_fallback" in runs_js
    assert "Chạy tiếp bằng model dự phòng ({model})" in ui_text_js
    assert "currentRun.fallback_model" in runs_js
    assert "use_fallback_model: true" in runs_js

    steps_js = (_REPO_ROOT / "web" / "js" / "writing_steps.js").read_text(encoding="utf-8")
    assert "Theo chương" in steps_js
    assert "/token_usage" in steps_js
    assert "Các lần thử của bước này" in steps_js
    assert "Chờ chữ đầu" in steps_js
    assert "Trần đầu ra đã gửi" in steps_js
    assert "Lý do kết thúc" in steps_js


# ---------------------------------------------------------------------------
# Mục 10 — Sửa lần 1 (ba lỗi)
# ---------------------------------------------------------------------------


def test_10_1_static_ui_fallback_button_layout_rules() -> None:
    runs_js = (_REPO_ROOT / "web" / "js" / "writing_runs.js").read_text(encoding="utf-8")
    assert "run-fallback-btn" in runs_js
    assert "run-fb" in runs_js
    assert "pill.appendChild(fbBtn)" not in runs_js
    assert "section.appendChild(fbWrap);" in runs_js
    assert runs_js.index("section.appendChild(pill);") < runs_js.index(
        "section.appendChild(fbWrap);"
    )

    app_css = (_REPO_ROOT / "web" / "css" / "app.css").read_text(encoding="utf-8")
    fb_match = re.search(r"\.run-fallback-btn\s*\{([^}]*)\}", app_css)
    assert fb_match is not None, "Thiếu quy tắc .run-fallback-btn trong web/css/app.css"
    fb_body = fb_match.group(1)
    assert "width: 100%" in fb_body
    assert "max-width: 100%" in fb_body
    assert "white-space: normal" in fb_body
    assert "overflow-wrap: anywhere" in fb_body

    pill_match = re.search(r"\.run-pill\s*\{([^}]*)\}", app_css)
    assert pill_match is not None
    assert "flex-wrap" not in pill_match.group(1)


def test_10_2_vn_role_labels_and_number_format_in_errors(tmp_path: Path) -> None:
    from app.preset import VALID_WRITING_STEP_ROLES
    from app.preset.preset import _ROLE_LABELS

    presets_js = (_REPO_ROOT / "web" / "js" / "presets.js").read_text(encoding="utf-8")
    assert set(_ROLE_LABELS.keys()) == set(VALID_WRITING_STEP_ROLES)
    for role, label in _ROLE_LABELS.items():
        assert f'{role}: "{label}"' in presets_js

    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        '[connection]\nfirst_token_timeout_s = 5\nstream_gap_timeout_s = 2\nretry_count = 0\n\n'
        '[defaults]\nchat_model = "model-chinh"\nembedding_model = ""\n\n'
        '[[provider]]\nname = "mock"\nkind = "openai_compatible"\nbase_url = "https://mock.local/v1"\napi_key = "sk-1"\n\n'
        '[[model]]\nname = "model-chinh"\nprovider = "mock"\nmax_output_tokens = 16384\n',
        encoding="utf-8",
    )
    client = _make_auth_client(tmp_path, cfg_path=cfg_path)

    res_cap = client.put(
        "/api/presets",
        json={"config_json": {"role_max_output_tokens": {"refine": 20000}}},
    )
    assert res_cap.status_code == 400
    cap_detail = res_cap.json()["detail"]
    assert "Sửa văn" in cap_detail
    assert "20.000" in cap_detail
    assert "16.384" in cap_detail
    assert "refine" not in cap_detail

    b_id = client.post("/api/books", json={"title": "Sách lỗi 2"}).json()["id"]
    ch_id = client.post(f"/api/books/{b_id}/chapters", json={"title": "Ch 1"}).json()["id"]
    c_id = client.post(
        f"/api/books/{b_id}/characters",
        json={"name": "Minh", "tier": "main"},
    ).json()["id"]
    res_preset = client.put(
        f"/api/presets?book_id={b_id}",
        json={"config_json": {"brief_enabled": False, "auto_refine": False}},
    )
    assert res_preset.status_code == 200

    outline_json = _valid_outline(c_id)
    draft_text = (
        "Buổi sáng Minh bước vào thư viện yên tĩnh để tìm tập hồ sơ quan trọng. "
        "Cậu nhìn quanh các dãy kệ gỗ cao sát trần và bước nhẹ tới góc phòng.\n\n"
        "Sau vài phút tìm kiếm kỹ lưỡng, Minh rút tập hồ sơ màu xanh ra khỏi ngăn trên cùng."
    )
    sum_json = _valid_summarize(c_id, "Minh rút tập hồ sơ màu xanh ra khỏi ngăn trên cùng.")
    transport, _ = _make_queued_transport(
        [
            {"content": json.dumps(outline_json, ensure_ascii=False)},
            {"content": draft_text},
            {"content": json.dumps(sum_json, ensure_ascii=False)},
            {"status": 524, "text": "Timeout"},
        ]
    )
    client.app.state.ai_transport = transport

    writing_run_id = client.post(
        "/api/writing_runs",
        json={"chapter_id": ch_id, "direction": "Viết cảnh đầu"},
    ).json()["id"]
    res_app = client.post(
        f"/api/writing_runs/{writing_run_id}/approve_outline",
        json={"outline": outline_json},
    )
    assert res_app.status_code == 200
    run_err = res_app.json()
    assert run_err["status"] == "error"
    assert run_err["failed_status"] == "updating_state"

    res_fb = client.post(
        f"/api/writing_runs/{writing_run_id}/resume",
        json={"use_fallback_model": True},
    )
    assert res_fb.status_code == 400
    fb_detail = res_fb.json()["detail"]
    assert "Cập nhật" in fb_detail
    assert "update_state" not in fb_detail


def test_10_3_new_config_omits_fallback_model_and_loads_cleanly(tmp_path: Path) -> None:
    cfg_new = set_chat_provider(
        None,
        name="mock",
        base_url="https://mock.local/v1",
        api_key="sk-12345678",
        chat_model="model-chinh",
        max_output_tokens=8192,
    )
    assert "fallback_model" not in cfg_new["defaults"]
    cfg_file = tmp_path / "new_config.toml"
    save_config(cfg_new, cfg_file)
    toml_text = cfg_file.read_text(encoding="utf-8")
    assert "fallback_model" not in toml_text
    loaded = load_config(cfg_file)
    assert "fallback_model" not in loaded["defaults"]

    api_cfg_path = tmp_path / "api_new_config.toml"
    (tmp_path / "api_sub").mkdir(exist_ok=True)
    client = _make_auth_client(tmp_path / "api_sub", cfg_path=api_cfg_path)
    res_put = client.put(
        "/api/providers",
        json={
            "name": "mock",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-12345678",
            "chat_model": "model-chinh",
            "max_output_tokens": 8192,
        },
    )
    assert res_put.status_code == 200
    api_toml_text = api_cfg_path.read_text(encoding="utf-8")
    assert "fallback_model" not in api_toml_text
    api_loaded = load_config(api_cfg_path)
    assert "fallback_model" not in api_loaded["defaults"]

    # Cấu hình cũ còn fallback_model vẫn giữ nguyên và nạp không lỗi
    legacy_cfg = copy.deepcopy(api_loaded)
    legacy_cfg["defaults"]["fallback_model"] = "model-cu"
    updated_legacy = set_chat_provider(
        legacy_cfg,
        name="mock",
        base_url="https://mock.local/v1",
        api_key="",
        chat_model="model-chinh",
        max_output_tokens=16384,
    )
    assert updated_legacy["defaults"]["fallback_model"] == "model-cu"
    legacy_file = tmp_path / "legacy_config.toml"
    save_config(updated_legacy, legacy_file)
    assert load_config(legacy_file)["defaults"]["fallback_model"] == "model-cu"
