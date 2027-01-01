"""Kiểm thử cho vai thiết kế nhân vật (card_suggest bản 3) và [defaults.role_models]."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import re
from typing import Any
import unicodedata

from fastapi.testclient import TestClient
import httpx
import pytest

from app.ai_gateway import AIGatewayError
from app.config import ConfigError, load_config, save_config
from app.context_pack import build_context_pack
from app.main import create_app
from app.pipeline import (
    accept_card_suggest_routed,
    build_card_suggest_prompt,
    call_role,
    check_card_suggest,
    get_last_card_suggestion,
    suggest_character_card,
)
from app.pipeline.role_prompt import load_prompt_file
from app.preset import get_effective_preset, update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.world import (
    character_card as character_card_module,
    create_character,
    create_character_pair,
    create_lore_entry,
    create_plot_unit,
    create_story_event,
    delete_character,
    get_character_pair,
    list_character_core_versions,
    list_character_goals,
    list_foreshadows,
    list_state_rows,
    list_story_facts,
    load_character_card_schema,
    update_chapter_context,
    update_character,
    update_setting_profile,
)
from tests.design_doc_helpers import read_design_doc

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_config(
    *,
    chat_model: str = "model-mac-dinh",
    role_models: dict[str, str] | None = None,
) -> dict[str, Any]:
    models = [
        {"name": "model-mac-dinh", "provider": "mock", "max_output_tokens": 4096},
        {"name": "model-the", "provider": "mock", "max_output_tokens": 4096},
        {"name": "model-preset", "provider": "mock", "max_output_tokens": 4096},
    ]
    defaults: dict[str, Any] = {
        "chat_model": chat_model,
        "fallback_model": "",
        "embedding_model": "",
    }
    if role_models is not None:
        defaults["role_models"] = dict(role_models)
    return {
        "connection": {
            "first_token_timeout_s": 10,
            "stream_gap_timeout_s": 5,
            "retry_count": 0,
        },
        "defaults": defaults,
        "provider": [
            {
                "name": "mock",
                "kind": "openai_compatible",
                "base_url": "https://mock.local/v1",
                "api_key": "sk-mock-secret",
            }
        ],
        "model": models,
    }


def _make_queued_transport(
    replies: list[dict[str, Any]],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queue = list(replies)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise httpx.ConnectError(
                "Hết câu trả lời trong hàng đợi MockTransport.", request=request
            )
        item = queue.pop(0)
        status_code = int(item.get("status_code", 200))
        if status_code != 200:
            return httpx.Response(status_code, json={"error": {"message": "Lỗi giả lập"}})
        return httpx.Response(
            200,
            json={
                "model": item.get("model", body.get("model", "model-mac-dinh")),
                "choices": [
                    {
                        "message": {"content": item["content"]},
                        "finish_reason": item.get("finish_reason", "stop"),
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 90},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _sample_ai_card_payload(
    *,
    fields_override: dict[str, Any] | None = None,
    routed: list[dict[str, Any]] | None = None,
    filtered: list[dict[str, Any]] | None = None,
    similar_to: list[dict[str, Any]] | None = None,
    thin: dict[str, Any] | None = None,
    extra_option_count: int = 3,
) -> dict[str, Any]:
    schema = load_character_card_schema()
    base_fields = {
        str(f["key"]): f"Nội dung hướng 1 cho {f['key']}." for f in schema["fields"]
    }
    if fields_override:
        base_fields.update(fields_override)

    options: list[dict[str, Any]] = []
    for idx in range(extra_option_count):
        if idx == 0:
            fields_copy = dict(base_fields)
        else:
            fields_copy = {
                str(f["key"]): f"Hướng {idx + 1} khác biệt cho {f['key']}."
                for f in schema["fields"]
            }
        options.append(
            {
                "summary": f"Tóm tắt hướng {idx + 1}.",
                "fields": fields_copy,
            }
        )

    return {
        "routed": list(routed) if routed is not None else [],
        "filtered": list(filtered) if filtered is not None else [],
        "similar_to": list(similar_to) if similar_to is not None else [],
        "options": options,
        "thin": (
            dict(thin)
            if thin is not None
            else {"identity": "Khung mỏng tối giản."}
        ),
    }


def _extract_section(text: str, heading: str) -> str:
    pattern = rf"(?ms)^{re.escape(heading)}\n(.*?)(?=^## |\Z)"
    match = re.search(pattern, text)
    assert match is not None, f"Không tìm thấy khối '{heading}'"
    return f"{heading}\n{match.group(1).strip()}"


def test_card_suggest_e_retry_once_and_logs_two_writing_steps(tmp_path: Path):
    """(e) Sai khuôn lần 1, đúng lần 2 -> 2 hàng writing_step role card_suggest, writing_run_id NULL."""
    conn = open_database(tmp_path / "test.db")
    try:
        book = create_book(conn, "Truyện retry")
        ch = create_character(conn, book["id"], {"name": "An", "tier": "main"})

        bad_first = {
            "routed": [],
            "filtered": [],
            "similar_to": [],
            "options": [{"summary": "Chỉ 1 hướng", "fields": {"identity": "A"}}],
            "thin": {},
        }
        good_second = _sample_ai_card_payload()

        transport, recorded = _make_queued_transport(
            [
                {"content": json.dumps(bad_first, ensure_ascii=False)},
                {"content": json.dumps(good_second, ensure_ascii=False)},
            ]
        )
        res = suggest_character_card(
            conn,
            ch["id"],
            current_fields={},
            config=_make_config(),
            transport=transport,
        )
        assert len(res["options"]) == 3
        assert "identity" in res["options"][0]["fields"]
        assert len(recorded) == 2

        rows = conn.execute(
            "SELECT writing_run_id, role, gate_results_json, prompt_version "
            "FROM writing_step ORDER BY id ASC"
        ).fetchall()
        assert len(rows) == 2
        assert rows[0]["writing_run_id"] is None
        assert rows[1]["writing_run_id"] is None
        assert rows[0]["role"] == "card_suggest"
        assert rows[1]["role"] == "card_suggest"

        g1 = json.loads(rows[0]["gate_results_json"])
        g2 = json.loads(rows[1]["gate_results_json"])
        assert g1[0]["result"] == "retried"
        assert all(err["code"] == "C1" for err in g1[0]["errors"])
        assert g2[0]["result"] == "retried"

        pv = json.loads(rows[0]["prompt_version"])
        assert pv["card_suggest.md"] == 3
        assert pv["character_card.toml"] == 5
        assert "situation_tags.toml" not in pv
    finally:
        conn.close()


def test_card_suggest_f_fell_back_twice_raises_and_leaves_db_untouched(tmp_path: Path):
    """(f) Sai khuôn hai lần -> ValueError, không đổi bảng character."""
    conn = open_database(tmp_path / "test.db")
    try:
        book = create_book(conn, "Truyện fell back")
        ch = create_character(
            conn,
            book["id"],
            {"name": "Hải", "tier": "main", "core_json": {"identity": "Thợ rèn"}},
        )
        before_char = conn.execute("SELECT * FROM character WHERE id = ?", (ch["id"],)).fetchone()

        transport, _ = _make_queued_transport(
            [
                {"content": "không phải json"},
                {"content": json.dumps({"options": []}, ensure_ascii=False)},
            ]
        )
        with pytest.raises(
            ValueError,
            match="AI trả kết quả thiết kế sai khuôn hai lần, chưa ghi gì. Thử lại sau.",
        ):
            suggest_character_card(
                conn, ch["id"], current_fields={}, config=_make_config(), transport=transport
            )

        after_char = conn.execute("SELECT * FROM character WHERE id = ?", (ch["id"],)).fetchone()
        assert dict(after_char) == dict(before_char)
    finally:
        conn.close()


def test_card_suggest_g_input_validation_errors(tmp_path: Path):
    """(g) extra -> ValueError; khóa lạ -> ValueError; không có -> LookupError; thùng rác -> ValueError."""
    conn = open_database(tmp_path / "test.db")
    try:
        book = create_book(conn, "Truyện lỗi đầu vào")
        extra_ch = create_character(conn, book["id"], {"name": "Khách", "tier": "extra"})
        main_ch = create_character(conn, book["id"], {"name": "Chính", "tier": "main"})
        trashed_ch = create_character(conn, book["id"], {"name": "Đã xóa", "tier": "support"})
        delete_character(conn, trashed_ch["id"])

        with pytest.raises(LookupError):
            suggest_character_card(conn, 999999, current_fields={}, config=_make_config())

        with pytest.raises(
            ValueError,
            match="Chỉ thiết kế hồ sơ cho nhân vật Chính hoặc Phụ.",
        ):
            suggest_character_card(conn, extra_ch["id"], current_fields={}, config=_make_config())

        with pytest.raises(ValueError, match="thùng rác"):
            suggest_character_card(conn, trashed_ch["id"], current_fields={}, config=_make_config())

        with pytest.raises(ValueError, match="Khóa hồ sơ không hợp lệ"):
            suggest_character_card(
                conn, main_ch["id"], current_fields={"khoa_la": "abc"}, config=_make_config()
            )
    finally:
        conn.close()


def test_card_suggest_h_model_selection_priority_and_config_validation(tmp_path: Path):
    """(h) Thứ tự chọn model: preset role_models -> [defaults.role_models] -> chat_model; kiểm lỗi config."""
    cfg = _make_config(role_models={"card_suggest": "model-the"})
    cfg_path = tmp_path / "cfg.toml"
    save_config(cfg, cfg_path)
    loaded = load_config(cfg_path)
    assert loaded["defaults"]["role_models"] == {"card_suggest": "model-the"}

    bad_role_path = tmp_path / "bad_role.toml"
    bad_role_path.write_text(
        '[connection]\nfirst_token_timeout_s = 10\nstream_gap_timeout_s = 5\nretry_count = 0\n'
        '[defaults]\nchat_model = "model-mac-dinh"\n'
        '[defaults.role_models]\nvai_khong_ton_tai = "model-mac-dinh"\n'
        '[[provider]]\nname = "mock"\nkind = "openai_compatible"\nbase_url = "https://mock.local/v1"\napi_key = "k"\n'
        '[[model]]\nname = "model-mac-dinh"\nprovider = "mock"\nmax_output_tokens = 4096\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="Vai không hợp lệ"):
        load_config(bad_role_path)

    bad_model_path = tmp_path / "bad_model.toml"
    bad_model_path.write_text(
        '[connection]\nfirst_token_timeout_s = 10\nstream_gap_timeout_s = 5\nretry_count = 0\n'
        '[defaults]\nchat_model = "model-mac-dinh"\n'
        '[defaults.role_models]\ncard_suggest = "model-khong-co"\n'
        '[[provider]]\nname = "mock"\nkind = "openai_compatible"\nbase_url = "https://mock.local/v1"\napi_key = "k"\n'
        '[[model]]\nname = "model-mac-dinh"\nprovider = "mock"\nmax_output_tokens = 4096\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="defaults.role_models.card_suggest"):
        load_config(bad_model_path)

    conn = open_database(tmp_path / "model_priority.db")
    try:
        book = create_book(conn, "Truyện model")
        ch = create_character(conn, book["id"], {"name": "Cầm", "tier": "support"})
        payload_str = json.dumps(_sample_ai_card_payload(), ensure_ascii=False)

        t1, _ = _make_queued_transport([{"content": payload_str}])
        suggest_character_card(conn, ch["id"], current_fields={}, config=_make_config(), transport=t1)
        m1 = conn.execute("SELECT model FROM writing_step ORDER BY id DESC LIMIT 1").fetchone()[0]
        assert m1 == "model-mac-dinh"

        t2, _ = _make_queued_transport([{"content": payload_str}])
        suggest_character_card(conn, ch["id"], current_fields={}, config=cfg, transport=t2)
        m2 = conn.execute("SELECT model FROM writing_step ORDER BY id DESC LIMIT 1").fetchone()[0]
        assert m2 == "model-the"

        update_preset(conn, book["id"], {"role_models": {"card_suggest": "model-preset"}})
        t3, _ = _make_queued_transport([{"content": payload_str}])
        suggest_character_card(conn, ch["id"], current_fields={}, config=cfg, transport=t3)
        m3 = conn.execute("SELECT model FROM writing_step ORDER BY id DESC LIMIT 1").fetchone()[0]
        assert m3 == "model-preset"

        update_preset(conn, book["id"], {})
        t4, _ = _make_queued_transport([{"status_code": 500, "content": ""}])
        with pytest.raises(AIGatewayError):
            call_role(
                conn,
                "card_suggest",
                "Thử lỗi",
                get_effective_preset(conn, book["id"]),
                config=cfg,
                transport=t4,
            )
        m4 = conn.execute(
            "SELECT model, error FROM writing_step ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert m4["model"] == "model-the"
        assert m4["error"] != ""
    finally:
        conn.close()


def test_card_suggest_i_api_endpoint_via_test_client(tmp_path: Path):
    """(i) POST /api/characters/{character_id}/card_suggest qua TestClient: 200, 400, 404, 409, 502."""
    db_path = tmp_path / "api.db"
    cfg_path = tmp_path / "config.toml"
    app = create_app(db_path, config_path=cfg_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204

    book_res = client.post("/api/books", json={"title": "Sách API"})
    assert book_res.status_code == 201
    book_id = book_res.json()["id"]

    ch_main = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Ngọc", "tier": "main"},
    ).json()
    ch_extra = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Lính gác", "tier": "extra"},
    ).json()

    r_no_cfg = client.post(
        f"/api/characters/{ch_main['id']}/card_suggest",
        json={"current_fields": {}},
    )
    assert r_no_cfg.status_code == 409

    save_config(_make_config(role_models={"card_suggest": "model-the"}), cfg_path)

    r_404 = client.post("/api/characters/999999/card_suggest", json={"current_fields": {}})
    assert r_404.status_code == 404

    r_extra = client.post(
        f"/api/characters/{ch_extra['id']}/card_suggest",
        json={"current_fields": {}},
    )
    assert r_extra.status_code == 400
    assert "Chỉ thiết kế hồ sơ cho nhân vật Chính hoặc Phụ." in r_extra.json()["detail"]

    r_bad_notes = client.post(
        f"/api/characters/{ch_main['id']}/card_suggest",
        json={"current_fields": {"khoa_la": "chữ"}},
    )
    assert r_bad_notes.status_code == 400
    r_legacy_notes = client.post(
        f"/api/characters/{ch_main['id']}/card_suggest",
        json={"notes": {"identity": "khóa cũ phải bị từ chối"}},
    )
    assert r_legacy_notes.status_code == 400
    assert "notes" in r_legacy_notes.json()["detail"]
    assert (
        client.post(
            f"/api/characters/{ch_main['id']}/card_suggest",
            json={"current_fields": {"gender": "invalid_gender"}},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/characters/{ch_main['id']}/card_suggest",
            json={"current_fields": {"age": -1}},
        ).status_code
        == 400
    )

    payload = _sample_ai_card_payload()
    t_ok, rec_ok = _make_queued_transport([{"content": json.dumps(payload, ensure_ascii=False)}])
    app.state.ai_transport = t_ok

    r_ok = client.post(
        f"/api/characters/{ch_main['id']}/card_suggest",
        json={
            "current_fields": {
                "name": "Ngọc Lan",
                "gender": "female",
                "age": 22,
                "identity": "Thợ mộc",
            },
            "author_text": "Ngọc Lan thích gỗ thông và hay ngủ muộn.",
        },
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert set(body.keys()) == {
        "routed",
        "filtered",
        "similar_to",
        "options",
        "thin",
        "created_at",
        "checks",
    }
    assert len(body["options"]) == 3
    assert body["options"][0]["fields"]["identity"] == "Nội dung hướng 1 cho identity."
    assert "Ngọc Lan thích gỗ thông và hay ngủ muộn." in rec_ok[0]["messages"][1]["content"]

    # Hỗ trợ đổi tier tạm trên màn (extra -> support chưa bấm Lưu)
    t_upgrade, _ = _make_queued_transport([{"content": json.dumps(payload, ensure_ascii=False)}])
    app.state.ai_transport = t_upgrade
    r_upgrade = client.post(
        f"/api/characters/{ch_extra['id']}/card_suggest",
        json={"current_fields": {"tier": "support"}, "author_text": "Tạm nâng hạng"},
    )
    assert r_upgrade.status_code == 200

    t_fail, _ = _make_queued_transport(
        [{"content": "{"}, {"content": "[]"}]
    )
    app.state.ai_transport = t_fail
    r_502 = client.post(
        f"/api/characters/{ch_main['id']}/card_suggest",
        json={"current_fields": {}},
    )
    assert r_502.status_code == 502
    assert (
        r_502.json()["detail"]
        == "AI trả kết quả thiết kế sai khuôn hai lần, chưa ghi gì. Thử lại sau."
    )


def test_card_suggest_p2_last_suggestion_persist_overwrite_preserve_and_get(
    tmp_path: Path,
):
    """(d) Lưu last_card_suggestion_json kèm created_at, ghi đè khi thành công, giữ bản cũ khi hỏng, GET trả bản/null/404."""
    db_path = tmp_path / "p2.db"
    cfg_path = tmp_path / "config.toml"
    app = create_app(db_path, config_path=cfg_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
    save_config(_make_config(), cfg_path)

    book_id = client.post("/api/books", json={"title": "Sách P2"}).json()["id"]
    ch = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Sơn", "tier": "main"},
    ).json()

    r_empty = client.get(f"/api/characters/{ch['id']}/card_suggest")
    assert r_empty.status_code == 200
    assert r_empty.json() is None
    assert client.get("/api/characters/999999/card_suggest").status_code == 404

    payload1 = _sample_ai_card_payload(fields_override={"identity": "Đề xuất lần 1"})
    t1, _ = _make_queued_transport([{"content": json.dumps(payload1, ensure_ascii=False)}])
    app.state.ai_transport = t1
    r1 = client.post(f"/api/characters/{ch['id']}/card_suggest", json={"current_fields": {}})
    assert r1.status_code == 200

    g1 = client.get(f"/api/characters/{ch['id']}/card_suggest")
    assert g1.status_code == 200
    saved1 = g1.json()
    assert isinstance(saved1, dict)
    assert saved1["options"][0]["fields"]["identity"] == "Đề xuất lần 1"
    assert isinstance(saved1["created_at"], str) and saved1["created_at"]

    payload2 = _sample_ai_card_payload(fields_override={"identity": "Đề xuất lần 2"})
    t2, _ = _make_queued_transport([{"content": json.dumps(payload2, ensure_ascii=False)}])
    app.state.ai_transport = t2
    r2 = client.post(f"/api/characters/{ch['id']}/card_suggest", json={"current_fields": {}})
    assert r2.status_code == 200

    saved2 = client.get(f"/api/characters/{ch['id']}/card_suggest").json()
    assert saved2["options"][0]["fields"]["identity"] == "Đề xuất lần 2"

    t3, _ = _make_queued_transport([{"content": "{"}, {"content": "[]"}])
    app.state.ai_transport = t3
    r3 = client.post(f"/api/characters/{ch['id']}/card_suggest", json={"current_fields": {}})
    assert r3.status_code == 502

    after_fail = client.get(f"/api/characters/{ch['id']}/card_suggest").json()
    assert after_fail == saved2


def test_card_suggest_p2_migration_017_on_v16_database(tmp_path: Path):
    """(i) Migration 017 trên DB bản 16 có sẵn dữ liệu nhân vật."""
    import sqlite3

    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    real_mig_dir = storage_dir / "migrations"
    v16_migs_dir = tmp_path / "migs_v16"
    v16_migs_dir.mkdir()
    for mig in sorted(real_mig_dir.glob("*.sql")):
        ver = int(mig.name.split("_", 1)[0])
        if ver <= 16:
            (v16_migs_dir / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v16.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, v16_migs_dir) == 16

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v16', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_ch = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Lâm', '[]', '', 'standard', '', 0, 'main', ?)",
        (book["id"], json.dumps({"identity": "Thủ thư"}, ensure_ascii=False)),
    )
    ch = {"id": int(cur_ch.lastrowid)}
    raw.commit()
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        cols = {
            row[1] for row in conn.execute("PRAGMA table_info(character)").fetchall()
        }
        assert "last_card_suggestion_json" in cols
        row = conn.execute(
            "SELECT name, core_json, last_card_suggestion_json FROM character WHERE id = ?",
            (ch["id"],),
        ).fetchone()
        assert row["name"] == "Lâm"
        assert json.loads(row["core_json"]) == {"identity": "Thủ thư"}
        assert row["last_card_suggestion_json"] is None
    finally:
        conn.close()


def test_card_suggest_p3_core_version_same_day_limit_two_and_keeps_other_days(
    tmp_path: Path,
):
    """(e) Lưu cùng một ô 5 lần cùng ngày truyện -> còn 2 hàng ngày đó; ngày trước còn nguyên."""
    conn = open_database(tmp_path / "p3_core.db")
    try:
        book_id = create_book(conn, "Sách P3 core")["id"]
        ch1 = create_chapter(conn, book_id, "Chương 1")
        update_chapter_story_days(conn, ch1["id"], 1, 5)
        char = create_character(
            conn,
            book_id,
            {"name": "Nam", "tier": "main", "core_json": {"identity": "Ngày 5 bản 1"}},
        )

        # Sang ngày 8 rồi lưu 5 lần liên tiếp cho ô identity
        ch2 = create_chapter(conn, book_id, "Chương 2")
        update_chapter_story_days(conn, ch2["id"], 6, 8)
        for i in range(1, 6):
            update_character(
                conn,
                char["id"],
                {"core_json": {"identity": f"Ngày 8 bản {i}"}},
            )

        versions = list_character_core_versions(conn, char["id"], field="identity")
        day5_rows = [v for v in versions if v["valid_from_day"] == 5]
        day8_rows = [v for v in versions if v["valid_from_day"] == 8]
        assert [v["value"] for v in day5_rows] == ["Ngày 5 bản 1"]
        assert [v["value"] for v in day8_rows] == ["Ngày 8 bản 4", "Ngày 8 bản 5"]
    finally:
        conn.close()


def test_card_suggest_p4_core_undo_same_day_cross_day_and_first_field_removal(
    tmp_path: Path,
):
    """(g) core_undo đổi qua lại 2 bản gần nhất cùng ngày, không xóa lịch sử; khác ngày -> 409; ô lần đầu có chữ -> ghi hàng '' và bỏ khóa."""
    db_path = tmp_path / "p4_undo.db"
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204

    book_id = client.post("/api/books", json={"title": "Sách P4"}).json()["id"]
    conn = open_database(db_path)
    try:
        ch1 = create_chapter(conn, book_id, "Chương 1")
        update_chapter_story_days(conn, ch1["id"], 1, 5)
    finally:
        conn.close()

    char = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Khải", "tier": "main", "core_json": {"identity": "Thợ rèn cũ"}},
    ).json()

    # Lần 2 trong ngày 5: sửa identity + lần đầu thêm inner_nature
    res_put = client.put(
        f"/api/characters/{char['id']}",
        json={"core_json": {"identity": "Thợ rèn mới", "inner_nature": "Mở xưởng riêng"}},
    )
    assert res_put.status_code == 200

    # Gọi core_undo lần 1 -> trả identity về "Thợ rèn cũ", bỏ inner_nature khỏi core_json (ghi hàng '')
    res_undo1 = client.post(f"/api/characters/{char['id']}/core_undo")
    assert res_undo1.status_code == 200
    assert res_undo1.json()["core_json"] == {"identity": "Thợ rèn cũ"}

    conn = open_database(db_path)
    try:
        vers_after1 = list_character_core_versions(conn, char["id"])
        id_rows_after1 = [v for v in vers_after1 if v["field"] == "identity"]
        inner_rows_after1 = [v for v in vers_after1 if v["field"] == "inner_nature"]
        assert len(id_rows_after1) <= 2
        assert [v["value"] for v in inner_rows_after1] == ["Mở xưởng riêng", ""]
    finally:
        conn.close()

    # Gọi core_undo lần 2 -> đổi lại bản vừa rồi (chữ quay lại)
    res_undo2 = client.post(f"/api/characters/{char['id']}/core_undo")
    assert res_undo2.status_code == 200
    assert res_undo2.json()["core_json"] == {
        "identity": "Thợ rèn mới",
        "inner_nature": "Mở xưởng riêng",
    }

    # Gọi core_undo lần 3 -> quay lại bản trước một lần nữa
    res_undo3 = client.post(f"/api/characters/{char['id']}/core_undo")
    assert res_undo3.status_code == 200
    assert res_undo3.json()["core_json"] == {"identity": "Thợ rèn cũ"}

    conn = open_database(db_path)
    try:
        # Sang ngày 8: lần lưu chỉ có ở ngày 5 -> 409; nhân vật lạ -> 404
        ch2 = create_chapter(conn, book_id, "Chương 2")
        update_chapter_story_days(conn, ch2["id"], 6, 8)
    finally:
        conn.close()

    res_409 = client.post(f"/api/characters/{char['id']}/core_undo")
    assert res_409.status_code == 409
    assert res_409.json()["detail"] == "Không còn bản trước để trả về."
    assert client.post("/api/characters/999999/core_undo").status_code == 404

    # Thẻ vẫn giữ nguyên bản sau lần undo 3
    chars = client.get(f"/api/books/{book_id}/characters").json()
    assert chars[0]["core_json"] == {"identity": "Thợ rèn cũ"}


def test_card_suggest_core_undo_toggle_five_saves_and_preserve_other_days(
    tmp_path: Path,
):
    """Mục 10 (a)-(d): lưu v1..v5 cùng ngày đổi qua lại v4<->v5<=2 hàng; ngày khác còn nguyên; lần đầu<->rỗng."""
    db_path = tmp_path / "undo_toggle.db"
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204

    book_id = client.post("/api/books", json={"title": "Sách Mục 10"}).json()["id"]
    conn = open_database(db_path)
    try:
        ch1 = create_chapter(conn, book_id, "Chương 1")
        update_chapter_story_days(conn, ch1["id"], 1, 3)
    finally:
        conn.close()

    # Ngày 3: lưu v0
    char = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Nam", "tier": "main", "core_json": {"identity": "v0"}},
    ).json()

    conn = open_database(db_path)
    try:
        ch2 = create_chapter(conn, book_id, "Chương 2")
        update_chapter_story_days(conn, ch2["id"], 4, 5)
    finally:
        conn.close()

    # Ngày 5: lưu identity v1..v5 (5 lần cùng ngày)
    for idx in range(1, 6):
        res = client.put(
            f"/api/characters/{char['id']}",
            json={"core_json": {"identity": f"v{idx}"}},
        )
        assert res.status_code == 200

    # Undo 1 -> v4, undo 2 -> v5, undo 3 -> v4; mỗi ngày 5 tối đa 2 hàng; ngày 3 vẫn còn nguyên v0
    for expected in ("v4", "v5", "v4"):
        res_u = client.post(f"/api/characters/{char['id']}/core_undo")
        assert res_u.status_code == 200
        assert res_u.json()["core_json"] == {"identity": expected}
        conn = open_database(db_path)
        try:
            id_rows = list_character_core_versions(conn, char["id"], field="identity")
        finally:
            conn.close()
        day3 = [r for r in id_rows if r["valid_from_day"] == 3]
        day5 = [r for r in id_rows if r["valid_from_day"] == 5]
        assert [r["value"] for r in day3] == ["v0"]
        assert len(day5) <= 2

    # (b) Ô lần đầu có chữ ở ngày 5 -> undo -> '' và bỏ khóa; undo nữa -> quay lại
    assert (
        client.put(
            f"/api/characters/{char['id']}",
            json={"core_json": {"knowledge_voice": "Nói chậm"}},
        ).status_code
        == 200
    )
    res_b1 = client.post(f"/api/characters/{char['id']}/core_undo")
    assert res_b1.status_code == 200
    assert res_b1.json()["core_json"] == {"identity": "v4"}

    conn = open_database(db_path)
    try:
        kv_rows = list_character_core_versions(conn, char["id"], field="knowledge_voice")
    finally:
        conn.close()
    assert [r["value"] for r in kv_rows] == ["Nói chậm", ""]

    res_b2 = client.post(f"/api/characters/{char['id']}/core_undo")
    assert res_b2.status_code == 200
    assert res_b2.json()["core_json"] == {"identity": "v4", "knowledge_voice": "Nói chậm"}

    # (c) Sang ngày 9 -> 409, hàng ngày 3 & ngày 5 còn nguyên
    conn = open_database(db_path)
    try:
        ch3 = create_chapter(conn, book_id, "Chương 3")
        update_chapter_story_days(conn, ch3["id"], 6, 9)
        before_all = list_character_core_versions(conn, char["id"])
    finally:
        conn.close()

    res_c = client.post(f"/api/characters/{char['id']}/core_undo")
    assert res_c.status_code == 409
    assert res_c.json()["detail"] == "Không còn bản trước để trả về."

    conn = open_database(db_path)
    try:
        after_all = list_character_core_versions(conn, char["id"])
    finally:
        conn.close()
    assert after_all == before_all


def test_card_schema_hints_no_vi_du_and_context_pack_no_generation(
    tmp_path: Path,
) -> None:
    """(h) Đọc character_card.toml -> 5 hint không chứa 'Ví dụ'; context pack không có 'Thế hệ:'."""
    schema = load_character_card_schema()
    assert len(schema["fields"]) == 5
    for field_def in schema["fields"]:
        assert "Ghi gì:" in field_def["hint"]
        assert "Không ghi:" in field_def["hint"]
        assert "Ví dụ" not in field_def["hint"]

    db_path = tmp_path / "novel_h.db"
    conn = open_database(db_path)
    try:
        apply_migrations(conn)
        book = create_book(conn, "Truyện H")
        char = create_character(
            conn,
            book["id"],
            {
                "name": "Minh",
                "gender": "male",
                "age": 22,
                "generation": "young_adult",
            },
        )
        ch = create_chapter(conn, book["id"], "Chương 1")
        update_setting_profile(
            conn,
            book["id"],
            {"pov_character_id": char["id"]},
        )
        update_chapter_context(
            conn,
            ch["id"],
            {"present_character_ids": [char["id"]]},
        )
        pack = build_context_pack(
            conn,
            ch["id"],
            "draft",
            budget_chars=50000,
        )
        assert "Minh" in pack["text"]
        assert "Tuổi: 22" in pack["text"]
        assert "Thế hệ" not in pack["text"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# GD7-NVF3: Lời dặn bản 3 nguyên văn, 8 khối đầu vào, kiểm khuôn, ẩn chữ tác giả,
# kiểm trần + từ chỉ vai, nhận theo lô routed, bản 2 cũ & UI hộp thoại
# ---------------------------------------------------------------------------


def test_f3_c3_card_suggest_prompt_v3_exact_verbatim():
    """Tiêu chí 3: card_suggest.md bản 3 trùng nguyên văn khối ``` ở reference/bo_nao/08_LOI_DAN_CAC_VAI.md §10."""
    content, version = load_prompt_file("card_suggest.md")
    assert version == 3
    assert "{so_quy_tac}" not in content

    doc_text = read_design_doc("08_LOI_DAN_CAC_VAI.md")
    sec10 = doc_text.split("## 10. `card_suggest`", 1)[1]
    match = re.search(r"```\n(.*?)\n```", sec10, flags=re.S)
    assert match is not None
    expected_body = unicodedata.normalize("NFC", match.group(1)).strip()
    assert content == expected_body


def test_f3_c4_prompt_assembly_order_dynamic_toml_cast_progress_memory_and_authored(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    """Tiêu chí 4: đủ thứ tự 8 khối, đọc động character_card.toml, Dàn nhân vật, Mạch truyện, memory_fts và Tác giả viết."""
    conn = open_database(tmp_path / "f3_prompt.db")
    try:
        book = create_book(conn, "Sách F3 prompt")
        book_id = int(book["id"])
        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
            },
        )

        # Ca đầu truyện: chưa chương, chưa sổ thiết lập, chưa nhân vật khác, chưa viết gì
        target_ch = create_character(
            conn,
            book_id,
            {"name": "Vân", "aliases": ["Cô Vân"], "tier": "main", "gender": "female"},
        )
        start_prompt = build_card_suggest_prompt(conn, int(target_ch["id"]))
        assert "## Câu dặn bối cảnh" in start_prompt
        assert "## Sổ thiết lập" not in start_prompt
        assert "## Dàn nhân vật đã có" not in start_prompt
        assert "## Mạch truyện tới nay" not in start_prompt
        assert "## Các đoạn đã viết có nhắc tới Vân" not in start_prompt
        assert "## Tác giả viết về Vân\n(chưa ghi gì)" in start_prompt
        # Ca màn gửi tên/giới tính/tuổi/hạng nhưng chưa có mảng chữ và không có author_text -> vẫn phải có dòng (chưa ghi gì)
        meta_only_prompt = build_card_suggest_prompt(
            conn,
            int(target_ch["id"]),
            current_fields={"name": "Vân", "gender": "female", "age": 29, "tier": "main"},
            author_text="",
        )
        meta_only_block = _extract_section(meta_only_prompt, "## Tác giả viết về Vân")
        assert "- Tên: Vân" in meta_only_block
        assert "- Giới tính: Nữ" in meta_only_block
        assert "- Tuổi: 29" in meta_only_block
        assert meta_only_block.endswith("\n(chưa ghi gì)")
        with_field_only_prompt = build_card_suggest_prompt(
            conn,
            int(target_ch["id"]),
            current_fields={"name": "Vân", "tier": "main", "identity": "Thợ đồng hồ"},
            author_text="",
        )
        assert "(chưa ghi gì)" not in _extract_section(with_field_only_prompt, "## Tác giả viết về Vân")
        # Nữ hạng main lấy trần appearance female = 2500
        assert "appearance — Ngoại hình (tối đa 2500 ký tự):" in start_prompt

        # Thêm sổ thiết lập (gồm cả mục author_only và always_include=0)
        create_lore_entry(
            conn,
            book_id,
            {
                "title": "Hiệu sách Bờ Hồ",
                "content": "Tiệm hai tầng mái ngói.",
                "always_include": 0,
                "author_only": 1,
            },
        )
        # Thêm dàn nhân vật: 1 main khác, 1 support khác, 1 extra, 1 đã xóa
        other_main = create_character(
            conn,
            book_id,
            {
                "name": "Minh",
                "tier": "main",
                "core_json": {
                    "identity": "Bác sĩ",
                    "appearance": "Cao gầy, mắt sáng.",
                    "knowledge_voice": "Nói chậm, hay giải thích cặn kẽ.",
                    "inner_nature": "Sợ lặp lại sai lầm năm xưa.",
                },
            },
        )
        assert other_main["id"] > 0
        create_character(
            conn,
            book_id,
            {
                "name": "Tú",
                "tier": "support",
                "core_json": {"appearance": "Áo khoác sờn vai."},
            },
        )
        create_character(
            conn,
            book_id,
            {"name": "Khách qua đường", "tier": "extra", "core_json": {"snapshot": "Chỉ ghé mua báo."}},
        )
        deleted_sup = create_character(
            conn,
            book_id,
            {"name": "Người Đã Xóa", "tier": "support", "core_json": {"appearance": "Không được hiện."}},
        )
        delete_character(conn, int(deleted_sup["id"]))

        # Chương 1 + Mạch truyện tới nay + đoạn nhớ nhắc tên/bí danh
        arc = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc mở"})
        conn.execute("UPDATE plot_unit SET summary_so_far = ? WHERE id = ?", ("Hai nhà đối đầu âm thầm.", arc["id"]))
        chap = create_chapter(conn, book_id, "Chương 1")
        save_chapter_content(conn, int(chap["id"]), "Trang một có Vân.", source="manual")
        conn.execute("UPDATE chapter SET one_line = ? WHERE id = ?", ("Vân mở cửa tiệm giữa cơn mưa.", chap["id"]))
        conn.commit()
        create_story_event(
            conn,
            book_id,
            {
                "chapter_id": int(chap["id"]),
                "story_day": 1,
                "content": f"C-{target_ch['id']} Vân đưa cho C-{other_main['id']} Minh chiếc chìa đồng.",
                "character_ids": [int(target_ch["id"]), int(other_main["id"])],
            },
        )
        create_story_event(
            conn,
            book_id,
            {
                "chapter_id": int(chap["id"]),
                "story_day": 2,
                "content": "Cô Vân lặng lẽ đốt bức thư cũ.",
                "character_ids": [int(target_ch["id"])],
            },
        )

        # Ca dùng cấu hình character_card.toml thử: đổi nhãn & trần
        custom_toml = tmp_path / "custom_card.toml"
        raw_toml = (_REPO_ROOT / "app" / "world" / "character_card.toml").read_text(encoding="utf-8")
        edited_toml = (
            raw_toml.replace('label = "Ngoại hình"', 'label = "Dáng vẻ thử nghiệm"', 1)
            .replace("max_chars_female = { main = 2500, support = 2000 }", "max_chars_female = { main = 1234, support = 900 }", 1)
        )
        custom_toml.write_text(edited_toml, encoding="utf-8")
        monkeypatch.setattr(character_card_module, "_DEFAULT_SCHEMA_PATH", custom_toml)
        character_card_module._clear_character_card_schema_cache()

        full_prompt = build_card_suggest_prompt(
            conn,
            int(target_ch["id"]),
            current_fields={"name": "Vân", "gender": "female", "age": 29},
            author_text="Vân thích sửa đồng hồ bỏ túi.",
        )

        markers = [
            "Bạn là người thiết kế nhân vật",
            "## Câu dặn bối cảnh",
            "## Sổ thiết lập",
            "## Mạch truyện tới nay",
            "## Các phần của hồ sơ",
            "## Dàn nhân vật đã có",
            "## Các đoạn đã viết có nhắc tới Vân",
            "## Tác giả viết về Vân",
        ]
        positions = [full_prompt.index(m) for m in markers]
        assert positions == sorted(positions)

        assert "Hiệu sách Bờ Hồ: Tiệm hai tầng mái ngói." in _extract_section(full_prompt, "## Sổ thiết lập")

        parts_block = _extract_section(full_prompt, "## Các phần của hồ sơ")
        assert "appearance — Dáng vẻ thử nghiệm (tối đa 1234 ký tự):" in parts_block
        assert "+ Ghi gì:" in parts_block and "+ Không ghi:" in parts_block

        cast_block = _extract_section(full_prompt, "## Dàn nhân vật đã có")
        assert f"C-{other_main['id']} — Minh" in cast_block
        assert "Cao gầy, mắt sáng." in cast_block
        assert "Nói chậm, hay giải thích cặn kẽ." in cast_block
        assert "Sợ lặp lại sai lầm năm xưa." in cast_block
        assert "Dáng vẻ thử nghiệm: Áo khoác sờn vai." in cast_block
        assert f"C-{target_ch['id']}" not in cast_block
        assert "Khách qua đường" not in cast_block
        assert "Người Đã Xóa" not in cast_block

        progress_block = _extract_section(full_prompt, "## Mạch truyện tới nay")
        assert "Vân mở cửa tiệm giữa cơn mưa." in progress_block
        assert "Hai nhà đối đầu âm thầm." in progress_block

        mem_block = _extract_section(full_prompt, "## Các đoạn đã viết có nhắc tới Vân")
        assert "Vân đưa cho Minh chiếc chìa đồng." in mem_block
        assert "Cô Vân lặng lẽ đốt bức thư cũ." in mem_block
        assert f"C-{target_ch['id']}" not in mem_block

        authored_block = _extract_section(full_prompt, "## Tác giả viết về Vân")
        assert "Vân thích sửa đồng hồ bỏ túi." in authored_block
    finally:
        character_card_module._clear_character_card_schema_cache()
        conn.close()


def test_f3_c5_validation_unknown_keys_logged_and_invalid_bond_becomes_note(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
):
    """Tiêu chí 5: đủ 5 khóa, options != 3 là C1, khóa lạ bị bỏ và ghi nhật ký, bond lạ thành ghi chú."""
    errs_not_3 = check_card_suggest(
        {
            "routed": [],
            "filtered": [],
            "similar_to": [],
            "options": [{"summary": "1", "fields": {}}, {"summary": "2", "fields": {}}],
            "thin": {},
        },
        {"identity"},
    )
    assert any(e["code"] == "C1" for e in errs_not_3)

    errs_bad_action = check_card_suggest(
        {
            "routed": [],
            "filtered": [{"original": "a", "action": "tự chế", "reason": "r"}],
            "similar_to": [],
            "options": [
                {"summary": "1", "fields": {}},
                {"summary": "2", "fields": {}},
                {"summary": "3", "fields": {}},
            ],
            "thin": {},
        },
        {"identity"},
    )
    assert any(e["code"] == "C1" for e in errs_bad_action)

    conn = open_database(tmp_path / "f3_validate.db")
    try:
        book = create_book(conn, "Sách kiểm")
        target = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        friend = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})

        raw_ai = {
            "routed": [
                {"kind": "bond", "with": f"C-{friend['id']}", "text": "Quen Minh từ nhỏ."},
                {"kind": "bond", "with": "C-999999", "text": "Từng học cùng ông Bảy."},
                {"kind": "bond", "with": f"C-{target['id']}", "text": "Tự trỏ chính mình."},
                {"kind": "state", "text": "Đang sốt nhẹ."},
            ],
            "filtered": [
                {"original": "hay cắn môi", "action": "đổi thành nét tính nết", "reason": "tránh lặp cử chỉ"}
            ],
            "similar_to": [
                {"character": f"C-{friend['id']}", "how": "cùng ít nói"},
                {"character": "Nhân vật tên tự do", "how": "giống nghề"},
            ],
            "options": [
                {"summary": "H1", "fields": {"identity": "Thợ gốm.", "khoa_la_1": "phải bỏ"}},
                {"summary": "H2", "fields": {"identity": "Người đưa thư."}},
                {"summary": "H3", "fields": {"identity": "Thủ thư."}},
            ],
            "thin": {"identity": "Khung.", "khoa_la_thin": "cũng bỏ"},
        }
        transport, _ = _make_queued_transport([{"content": json.dumps(raw_ai, ensure_ascii=False)}])

        with caplog.at_level(logging.WARNING, logger="app.pipeline.card_suggest"):
            res = suggest_character_card(
                conn,
                int(target["id"]),
                current_fields={},
                config=_make_config(),
                transport=transport,
            )

        assert "khoa_la_1" not in res["options"][0]["fields"]
        assert "khoa_la_thin" not in res["thin"]
        assert "khoa_la_1" in caplog.text and "khoa_la_thin" in caplog.text

        step_row = conn.execute("SELECT gate_results_json FROM writing_step ORDER BY id DESC LIMIT 1").fetchone()
        gates = json.loads(step_row["gate_results_json"])
        warn_msgs = [w["message"] for w in gates[0]["warnings"]]
        assert all(w["code"] == "unknown_field" for w in gates[0]["warnings"])
        assert any("khoa_la_1" in m for m in warn_msgs)
        assert any("khoa_la_thin" in m for m in warn_msgs)

        routed_checks = res["checks"]["routed"]
        assert routed_checks[0]["valid_bond"] is True and routed_checks[0]["selectable"] is True
        assert routed_checks[0]["other_character_name"] == "Minh"
        assert routed_checks[1]["valid_bond"] is False and routed_checks[1]["selectable"] is False
        assert routed_checks[2]["valid_bond"] is False and routed_checks[2]["selectable"] is False
        assert routed_checks[3]["selectable"] is True

        sim_checks = res["checks"]["similar_to"]
        assert sim_checks[0]["character_name"] == "Minh"
        assert sim_checks[1]["character_name"] == "Nhân vật tên tự do"

        got = get_last_card_suggestion(conn, int(target["id"]))
        assert got is not None
        assert got["routed"] == res["routed"]
        assert got["checks"] == res["checks"]
    finally:
        conn.close()


def _scan_db_for_marker(conn: Any, marker: str) -> list[tuple[str, str]]:
    hits: list[tuple[str, str]] = []
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    ]
    for tbl in tables:
        if tbl.startswith("memory_fts_"):
            continue
        rows = conn.execute(f"SELECT * FROM \"{tbl}\"").fetchall()
        for row in rows:
            row_dict = dict(row) if hasattr(row, "keys") else {str(i): v for i, v in enumerate(row)}
            for col_name, val in row_dict.items():
                if val is not None and marker in str(val):
                    hits.append((tbl, str(col_name)))
    return hits


def test_f3_c6_author_text_redacted_in_all_db_tables_and_writing_step_paths(tmp_path: Path):
    """Tiêu chí 6: chữ tác giả dán không còn ở bất kỳ bảng DB nào (gồm retry và lỗi AI), writing_step giữ chỗ kèm số ký tự."""
    secret_marker = "DAU_BI_MAT_TAC_GIA_KHONG_DUOC_LUU_XYZ"
    author_text = f"Đoạn phác bí mật của tác giả chứa {secret_marker} dài vừa đủ."

    conn = open_database(tmp_path / "f3_privacy.db")
    try:
        book = create_book(conn, "Sách bảo mật")
        ch = create_character(conn, book["id"], {"name": "Tùng", "tier": "main"})

        bad_first = {"options": []}
        good_second = _sample_ai_card_payload(
            filtered=[
                {
                    "original": f"trích từ {secret_marker}",
                    "action": "bỏ",
                    "reason": "chi tiết vụn",
                }
            ]
        )
        t_retry, rec_retry = _make_queued_transport(
            [
                {"content": json.dumps(bad_first, ensure_ascii=False)},
                {"content": json.dumps(good_second, ensure_ascii=False)},
            ]
        )
        suggest_character_card(
            conn,
            int(ch["id"]),
            current_fields={"name": "Tùng", "identity": "Thủ thư"},
            author_text=author_text,
            config=_make_config(),
            transport=t_retry,
        )
        # AI thật phải nhận đủ nguyên văn author_text ở cả 2 lần gửi
        assert secret_marker in rec_retry[0]["messages"][1]["content"]
        assert secret_marker in rec_retry[1]["messages"][1]["content"]

        # Cả 2 bước writing_step phải chứa dòng giữ chỗ kèm số ký tự và KHÔNG chứa marker
        expected_chars = str(len(unicodedata.normalize("NFC", author_text).strip()))
        steps = conn.execute("SELECT input_json, output_text FROM writing_step ORDER BY id ASC").fetchall()
        assert len(steps) == 2
        for st in steps:
            assert secret_marker not in st["input_json"]
            assert f"(Chữ tác giả gõ hoặc dán, không lưu trong nhật ký: {expected_chars} ký tự)" in st["input_json"]
            assert "Thủ thư" in st["input_json"]

        # Ca lỗi AI 500 -> hàng writing_step ghi lỗi cũng không được lưu marker
        t_err, _ = _make_queued_transport([{"status_code": 500, "content": ""}])
        with pytest.raises(AIGatewayError):
            suggest_character_card(
                conn,
                int(ch["id"]),
                current_fields={},
                author_text=author_text,
                config=_make_config(),
                transport=t_err,
            )
        err_step = conn.execute("SELECT input_json FROM writing_step ORDER BY id DESC LIMIT 1").fetchone()
        assert secret_marker not in err_step["input_json"]
        assert f"{expected_chars} ký tự)" in err_step["input_json"]

        # Quét toàn bộ DB: marker chỉ được phép xuất hiện trong character.last_card_suggestion_json / output_text do AI giả trả về filtered[].original
        hits = _scan_db_for_marker(conn, secret_marker)
        allowed_ai_echo = {
            ("character", "last_card_suggestion_json"),
            ("writing_step", "output_text"),
        }
        assert set(hits).issubset(allowed_ai_echo)
        assert not any(col == "input_json" for _, col in hits)
    finally:
        conn.close()


def test_f3_c7_c8_over_cap_and_role_word_checks_plus_toml_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    """Tiêu chí 7 & 8: báo vượt trần (không cắt), báo từ chỉ vai lặp >= ngưỡng + ca âm + đọc động character_card.toml."""
    conn = open_database(tmp_path / "f3_checks.db")
    try:
        book = create_book(conn, "Sách kiểm mã")
        male_ch = create_character(conn, book["id"], {"name": "Nam", "tier": "support", "gender": "male"})

        long_app = "A" * 450  # vượt trần nam support = 400
        # 3 lần "người chị" -> >= 3 (báo); 2 lần "người anh" -> < 3 (không báo);
        # "thân nhân" chứa "ân nhân" -> không khớp ranh giới từ (không báo);
        # 3 lần "người bề trên" -> chỉ báo "người bề trên", KHÔNG đếm đôi "bề trên".
        role_prose = (
            "Từ nhỏ, người chị gánh hết việc nhà. Mỗi khi có khách, người chị lại ra trước. "
            "Cả xóm quen gọi cô là người chị cả, cạnh người anh lớn và người anh út. "
            "Họ sống cùng thân nhân và thân nhân gần xa. "
            "Trước người bề trên thì giữ lễ, sau lưng người bề trên vẫn im lặng, kính người bề trên."
        )
        ok_under_cap = "Ngắn gọn dưới trần."

        payload = _sample_ai_card_payload(
            fields_override={
                "identity": role_prose,
                "appearance": long_app,
                "knowledge_voice": ok_under_cap,
                "inner_nature": ok_under_cap,
                "backstory": ok_under_cap,
            },
            thin={"identity": "Khung mỏng sạch."},
        )
        transport, _ = _make_queued_transport([{"content": json.dumps(payload, ensure_ascii=False)}])
        res = suggest_character_card(
            conn,
            int(male_ch["id"]),
            current_fields={},
            config=_make_config(),
            transport=transport,
        )

        # Vượt trần: báo đúng mảng (khóa card_warnings) và KHÔNG tự cắt chữ
        assert res["options"][0]["fields"]["appearance"] == long_app
        assert "over_cap" not in res["checks"]["options"][0]
        assert "over_cap" not in res["checks"]["thin"]
        assert res["checks"]["options"][0]["card_warnings"] == [
            {"field": "appearance", "label": "Ngoại hình", "chars": 450, "cap": 400}
        ]
        # Dưới trần: không báo
        assert res["checks"]["thin"]["card_warnings"] == []

        # Từ chỉ vai: chỉ báo "người chị" (3) và "người bề trên" (3)
        rw_list = res["checks"]["options"][0]["role_words"]
        assert rw_list == [
            {"word": "người chị", "count": 3},
            {"word": "người bề trên", "count": 3},
        ]
        assert res["checks"]["thin"]["role_words"] == []

        # Thử đổi danh sách và ngưỡng trong character_card.toml -> kết quả đổi theo
        custom_toml = tmp_path / "custom_rw.toml"
        raw_toml = (_REPO_ROOT / "app" / "world" / "character_card.toml").read_text(encoding="utf-8")
        edited_toml = raw_toml.replace("role_word_threshold = 3", "role_word_threshold = 2", 1).replace(
            '"người ngoài cuộc",',
            '"người ngoài cuộc",\n  "thân nhân",',
            1,
        )
        custom_toml.write_text(edited_toml, encoding="utf-8")
        monkeypatch.setattr(character_card_module, "_DEFAULT_SCHEMA_PATH", custom_toml)
        character_card_module._clear_character_card_schema_cache()

        reread = get_last_card_suggestion(conn, int(male_ch["id"]))
        assert reread is not None
        assert reread["checks"]["options"][0]["role_words"] == [
            {"word": "người chị", "count": 3},
            {"word": "người anh", "count": 2},
            {"word": "người bề trên", "count": 3},
            {"word": "thân nhân", "count": 2},
        ]
    finally:
        character_card_module._clear_character_card_schema_cache()
        conn.close()


def test_f3_c10_c12_accept_routed_batch_existing_bond_rollback_and_v2_legacy(tmp_path: Path):
    """Tiêu chí 10 & 12: nhận 5 loại routed theo lô, nối cặp bond đã có, hoàn tác khi lỗi, và bản v2 cũ không sập."""
    db_path = tmp_path / "f3_routed.db"
    cfg_path = tmp_path / "config.toml"
    app = create_app(db_path, config_path=cfg_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204

    book_id = client.post("/api/books", json={"title": "Sách Routed"}).json()["id"]
    lan = client.post(f"/api/books/{book_id}/characters", json={"name": "Lan", "tier": "main"}).json()
    minh = client.post(f"/api/books/{book_id}/characters", json={"name": "Minh", "tier": "main"}).json()
    ha = client.post(f"/api/books/{book_id}/characters", json={"name": "Hà", "tier": "support"}).json()

    conn = open_database(db_path)
    try:
        # Tiêu chí 12: last_card_suggestion_json khuôn bản 2 cũ trong DB không làm sập GET
        old_v2_json = json.dumps({"fields": {"identity": "Thủ thư cũ"}, "created_at": "2026-11-16T00:00:00Z"})
        conn.execute("UPDATE character SET last_card_suggestion_json = ? WHERE id = ?", (old_v2_json, lan["id"]))
        conn.commit()
    finally:
        conn.close()

    r_old = client.get(f"/api/characters/{lan['id']}/card_suggest")
    assert r_old.status_code == 200
    assert r_old.json() is None

    conn = open_database(db_path)
    try:
        chap = create_chapter(conn, book_id, "Chương 1")
        update_chapter_story_days(conn, int(chap["id"]), 5, 6)
        # Cặp Lan - Hà ĐÃ CÓ thẻ đôi từ trước
        existing_pair = create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": int(lan["id"]),
                "second_character_id": int(ha["id"]),
                "shared_history": "Học chung lớp vẽ.",
                "first_to_second": {"bond_role": "Bạn cũ", "note": "Thân thiện"},
            },
        )
    finally:
        conn.close()

    # Tạo bản thiết kế v3 đã lưu qua POST /card_suggest để kiểm nhớ trạng thái accepted và chống nhận trùng
    save_config(_make_config(), cfg_path)
    long_fact = "Bức thư niêm phong sáp đỏ bị giấu dưới đáy hòm gỗ lim từ mười năm trước. Chưa ai biết người ký tên thật sự là ai."
    routed_items = [
        {"kind": "state", "text": "Đang mỏi gối nhẹ"},
        {"kind": "goal", "text": "Chuộc lại tiệm đồng hồ"},
        {"kind": "fact", "text": long_fact},
        {"kind": "foreshadow", "text": "Chiếc hộp thiếc gỉ không có chìa"},
        {"kind": "bond", "with": f"C-{minh['id']}", "text": "Cùng chạy lũ năm 12 tuổi."},
        {"kind": "bond", "with": str(ha["id"]), "text": "Sau đó cùng thuê xưởng gốm."},
        {"kind": "goal", "text": "Mục tiêu này phải bị hoàn tác"},
        {"kind": "bond", "with": f"C-{minh['id']}", "text": "x" * 4990},
    ]
    t_suggest, _ = _make_queued_transport(
        [{"content": json.dumps(_sample_ai_card_payload(routed=routed_items), ensure_ascii=False)}]
    )
    app.state.ai_transport = t_suggest
    r_suggest = client.post(
        f"/api/characters/{lan['id']}/card_suggest",
        json={"current_fields": {}},
    )
    assert r_suggest.status_code == 200
    assert [item["accepted"] for item in r_suggest.json()["routed"]] == [False] * 8

    # Nhận 6 mục đầu theo vị trí (mục 0 có sửa chữ trực tiếp); mục 6, 7 bỏ lại chưa nhận
    r_accept = client.post(
        f"/api/characters/{lan['id']}/card_suggest/accept_routed",
        json={
            "items": [
                {"index": 0, "text": "Đang trật cổ tay phải"},
                {"index": 1, "text": "Chuộc lại tiệm đồng hồ"},
                {"index": 2, "text": long_fact},
                {"index": 3, "text": "Chiếc hộp thiếc gỉ không có chìa"},
                {"index": 4, "text": "Cùng chạy lũ năm 12 tuổi."},
                {"index": 5, "text": "Sau đó cùng thuê xưởng gốm."},
            ]
        },
    )
    assert r_accept.status_code == 200
    assert r_accept.json()["created_count"] == 6

    # Kiểm GET /card_suggest nhớ mục 0..5 đã nhận (kèm chữ đã sửa ở mục 0), mục 6..7 vẫn chưa nhận
    r_after_get = client.get(f"/api/characters/{lan['id']}/card_suggest")
    assert r_after_get.status_code == 200
    saved_after = r_after_get.json()
    assert [item["accepted"] for item in saved_after["routed"]] == [True] * 6 + [False, False]
    assert saved_after["routed"][0]["text"] == "Đang trật cổ tay phải"

    # Gửi lại cùng các mục đã nhận -> created_count == 0, không tạo hàng trùng
    r_dup = client.post(
        f"/api/characters/{lan['id']}/card_suggest/accept_routed",
        json={
            "items": [
                {"index": 0, "text": "Đang trật cổ tay phải"},
                {"index": 1, "text": "Chuộc lại tiệm đồng hồ"},
                {"index": 2, "text": long_fact},
            ]
        },
    )
    assert r_dup.status_code == 200
    assert r_dup.json() == {"created_count": 0, "items": []}

    conn = open_database(db_path)
    try:
        states = list_state_rows(conn, book_id, subject_character_id=int(lan["id"]))
        assert len(states) == 1
        assert states[0]["attr_key"] == "other"
        assert states[0]["value"] == "Đang trật cổ tay phải"
        assert states[0]["valid_from_day"] == 6
        assert states[0]["from_chapter_number"] == 1
        assert states[0]["source"] == "ai_suggested"

        goals = list_character_goals(conn, int(lan["id"]))
        assert len(goals) == 1
        assert goals[0]["content"] == "Chuộc lại tiệm đồng hồ"
        assert goals[0]["status"] == "active"
        assert goals[0]["opened_chapter_number"] == 1
        assert goals[0]["source"] == "ai_suggested"

        facts = list_story_facts(conn, book_id)
        assert len(facts) == 1
        assert facts[0]["content"] == long_fact
        assert facts[0]["is_secret"] == 1
        assert len(facts[0]["label"]) <= 80 and facts[0]["label"]
        assert facts[0]["knowledge"] == []  # Không tự gán character_knowledge

        debts = list_foreshadows(conn, book_id)
        assert len(debts) == 1
        assert debts[0]["content"] == "Chiếc hộp thiếc gỉ không có chìa"
        assert debts[0]["label"] == ""
        assert debts[0]["kind"] == "setup"
        assert debts[0]["weight"] == "minor"
        assert debts[0]["status"] == "open"
        assert debts[0]["holder_character_id"] == lan["id"]
        assert debts[0]["source"] == "ai"

        min_m, max_m = min(lan["id"], minh["id"]), max(lan["id"], minh["id"])
        pair_minh = conn.execute(
            "SELECT id, source, shared_history FROM character_pair WHERE book_id = ? AND first_character_id = ? AND second_character_id = ?",
            (book_id, min_m, max_m),
        ).fetchone()
        assert pair_minh is not None
        assert pair_minh["source"] == "ai_suggested"
        assert pair_minh["shared_history"] == "Cùng chạy lũ năm 12 tuổi."

        reloaded_ha = get_character_pair(conn, int(existing_pair["id"]))
        assert reloaded_ha is not None
        assert reloaded_ha["source"] == "manual"  # Giữ nguyên nguồn & quan hệ cũ
        assert reloaded_ha["first_to_second"]["bond_role"] == "Bạn cũ"
        assert reloaded_ha["shared_history"] == "Học chung lớp vẽ.\n\nSau đó cùng thuê xưởng gốm."

        # Kiểm hoàn tác trọn giao dịch khi có một mục bond nối vượt trần 5.000 ký tự (cả goal và cờ accepted đều hoàn tác)
        before_goal_count = len(list_character_goals(conn, int(lan["id"])))
        with pytest.raises(ValueError, match="5000"):
            accept_card_suggest_routed(
                conn,
                int(lan["id"]),
                [
                    {"index": 6, "text": "Mục tiêu này phải bị hoàn tác"},
                    {"index": 7, "text": "x" * 4990},
                ],
            )
        after_goal_count = len(list_character_goals(conn, int(lan["id"])))
        assert after_goal_count == before_goal_count
        after_rollback_get = get_last_card_suggestion(conn, int(lan["id"]))
        assert after_rollback_get is not None
        assert after_rollback_get["routed"][6]["accepted"] is False

        # Gửi trùng cùng một index 6 trong cùng một lượt -> chỉ tạo 1 hàng duy nhất
        dup_in_batch = accept_card_suggest_routed(
            conn,
            int(lan["id"]),
            [
                {"index": 6, "text": "Mục tiêu 6 duy nhất"},
                {"index": 6, "text": "Mục tiêu 6 duy nhất"},
            ],
        )
        assert dup_in_batch["created_count"] == 1
        assert len(list_character_goals(conn, int(lan["id"]))) == before_goal_count + 1
    finally:
        conn.close()


def test_f3_c9_c11_ui_static_and_node_dom_contract():
    """Tiêu chí 9 & 11: kiểm tĩnh CSS/JS của phần Thiết kế nhân vật.

    Phần chạy thật trên thẻ nhân vật: test_design_shows_every_note_and_locks_taken_items (test_ui_character_ai_8c8.py),
    test_design_routed_items_keep_text_and_send_same_body, test_design_fills_fields_without_saving."""
    chars_js = (_REPO_ROOT / "web" / "js" / "characters.js").read_text(encoding="utf-8")
    app_js = (_REPO_ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    app_css = (_REPO_ROOT / "web" / "css" / "app.css").read_text(encoding="utf-8")

    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
        assert forbidden not in chars_js
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", chars_js)
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
        assert forbidden not in app_js
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", app_js)
    assert "modalPanel.style." not in app_js

    assert "Đề xuất thẻ" not in chars_js
    assert "Xem lại đề xuất gần nhất" not in chars_js
    assert not re.search(r"\bover_cap\b", chars_js)
    assert "/card_suggest/accept_routed" in chars_js
    assert ".modal-panel.modal-panel-wide" in app_css and "max-width: 960px;" in app_css
