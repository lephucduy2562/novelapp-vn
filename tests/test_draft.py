"""Bộ kiểm thử toàn diện cho vai draft, bản giao tối thiểu, stream và author_only (GD4-NV02b)."""

import asyncio
import json
from pathlib import Path
import re
import sqlite3
import threading
import time
from types import SimpleNamespace
from typing import Any

from fastapi import HTTPException
import httpx
import pytest

from app.api import pipeline as pipeline_api
from app.api import world as world_api
from app.context_pack import DEFAULT_CONTEXT_BUDGET_CHARS, build_context_pack
from app.main import create_app
from app.pipeline import (
    LONG_CHAPTER_WORDS,
    SHORT_CHAPTER_WORDS,
    approve_outline,
    build_draft_prompt,
    build_fallback_brief,
    build_outline_input,
    check_chapter_length,
    create_writing_run,
    get_chapter_plan,
    get_writing_run,
    get_writing_step,
    list_writing_steps,
    load_prompt_file,
    render_brief_text,
    resume_writing_run,
)
from app.pipeline.draft import (
    _DRAFT_CONTINUE_PROMPT,
    _DRAFT_TASK_PROMPT,
    _SYSTEM_NOTICE_LINE,
    _run_drafting_step,
    _stream_append,
    _stream_finish,
    _stream_reset,
)
from app.pipeline.outline import _run_outline_step
from app.preset import get_preset, update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    get_book,
    list_chapter_versions,
    open_database,
    save_chapter_content,
)
from app.world import (
    create_address_term,
    create_character,
    create_fixed_fact,
    create_lore_entry,
    create_plot_thread,
    delete_character,
    update_chapter_context,
    update_fixed_fact,
    update_lore_entry,
    update_setting_profile,
)
from tests.beats_helpers import make_beat
from tests.design_doc_helpers import read_design_doc

_ENTITY_ID_PATTERN = re.compile(r"\b[CTE]-\d+\b")
_ALL_ENTITY_ID_PATTERN = re.compile(r"\b[CESGT]-[0-9]+\b")

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 5,
        "stream_gap_timeout_s": 5,
        "retry_count": 0,
    },
    "defaults": {
        "chat_model": "model-chinh",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "mock",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-draft",
        }
    ],
    "model": [
        {"name": "model-chinh", "provider": "mock", "max_output_tokens": 4096},
    ],
}


def _make_sample_outline(
    pov_ref: str = "C-1",
    other_ref: str = "C-2",
    thread_ref: str = "T-1",
    gap_days: int = 1,
    extra_present: list[str] | None = None,
) -> dict[str, Any]:
    """Tạo dàn ý chuẩn 2 cảnh x 4 nhịp hợp lệ cho kiểm thử."""
    present_chars = [pov_ref, other_ref] + (extra_present or [])

    def _beat(setup: str, because: str, turn: str, actors: list[str]) -> dict[str, Any]:
        return make_beat(
            setup,
            because=because,
            outcome=(turn or "Kết quả được chốt rõ.") if thread_ref else None,
            actors=actors,
            threads=[thread_ref] if thread_ref else [],
        )

    return {
        "chapter_goal": f"{pov_ref} đối chất để lấy lại mảnh thư từ {other_ref}.",
        "time_plan": {"gap_days": gap_days, "certainty": "exact", "note": "Sáng sớm"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": f"Phòng trà cạnh cửa sổ ({thread_ref})",
                "pov": pov_ref,
                "present": present_chars,
                "purpose": "Dò hỏi khéo về mảnh thư.",
                "beats": [
                    _beat(f"{pov_ref} đặt chén trà.", "", f"{other_ref} chột dạ", [pov_ref]),
                    _beat(f"{other_ref} chối quanh.", "vì sợ lộ", f"{pov_ref} hỏi gắt", [other_ref]),
                    _beat(f"{pov_ref} đưa phong bì rách.", "vì muốn ép nhận", f"{other_ref} lùi bước", [pov_ref, other_ref]),
                    _beat(f"{other_ref} khai tên người giữ.", "vì hết đường chối", f"{pov_ref} đứng dậy", [other_ref, pov_ref]),
                ],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Bến sông cũ",
                "pov": pov_ref,
                "present": [pov_ref, other_ref],
                "purpose": "Chặn đường lấy lại giấy tờ.",
                "beats": [
                    _beat(f"{pov_ref} chạy ra bến.", "vì sắp lỡ đò", "Thấy bóng thuyền", [pov_ref]),
                    _beat(f"{other_ref} gọi người chèo.", "vì muốn giữ hẹn", "Đò ghé sát bờ", [other_ref]),
                    _beat("Trao đổi phong bì niêm phong.", "vì cần bằng chứng", f"{pov_ref} mở niêm", [pov_ref, other_ref]),
                    _beat(f"{pov_ref} đọc dòng ký tên.", "vì sắp tối trời", "Chốt cảnh cuối", [pov_ref]),
                ],
            },
        ],
        "ends_on": {"kind": "câu hỏi", "text": f"Ai đã ký dưới dòng chữ cho {pov_ref}?"},
        "recall_queries": ["Bức thư cũ ở chương trước đâu?"],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _seed_book_and_two_chapters(tmp_path: Path, db_name: str = "draft_test.db") -> dict[str, Any]:
    """Khởi tạo DB với 1 sách, 2 nhân vật, 1 tuyến truyện, 2 chương."""
    db_file = tmp_path / db_name
    conn = open_database(db_file)
    book = create_book(conn, "Tiểu thuyết thử")
    book_id = int(book["id"])

    char_lan = create_character(
        conn,
        book_id,
        {
            "name": "Lan",
            "core_json": {
                "inner_nature": "Tìm lại bức thư thất lạc",
                "knowledge_voice": "ngắn gọn, dứt khoát",
            },
        },
    )
    char_khoa = create_character(
        conn,
        book_id,
        {
            "name": "Khoa",
            "core_json": {
                "inner_nature": "Giữ bí mật gia đình",
                "knowledge_voice": "ấp úng, hay né",
            },
        },
    )
    thread_main = create_plot_thread(
        conn,
        book_id,
        {"title": "Bức thư mật", "content": "Truy tìm người đứng sau", "status": "active"},
    )

    ch1 = create_chapter(conn, book_id, "Chương mở")
    save_chapter_content(conn, int(ch1["id"]), "Lan đứng trước hiên nhà chờ trời sáng hẳn.", source="manual")
    ch2 = create_chapter(conn, book_id, "Chương đối chất")

    update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
            "narrative_pov": "third_limited",
            "pov_character_id": int(char_lan["id"]),
        },
    )

    return {
        "db_file": db_file,
        "conn": conn,
        "book_id": book_id,
        "char_lan": char_lan,
        "char_khoa": char_khoa,
        "thread_main": thread_main,
        "chapter_one": ch1,
        "chapter_two": ch2,
    }


def _make_queued_sse_transport(responses: list[dict[str, Any]]):
    """Tạo MockTransport hỗ trợ cả non-stream (outline) và SSE stream (draft)."""
    recorded: list[dict[str, Any]] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise AssertionError("Hết câu trả lời trong hàng đợi MockTransport.")
        spec = queue.pop(0)
        if spec.get("raise_after_chunks"):
            partial_chunks = list(spec["raise_after_chunks"])

            class _DisconnectStream(httpx.SyncByteStream):
                def __iter__(self):
                    for chunk_text in partial_chunks:
                        payload = {
                            "choices": [{"delta": {"content": chunk_text}, "finish_reason": None}]
                        }
                        yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
                    raise httpx.ReadError("Ngắt kết nối giữa chừng")

            return httpx.Response(200, stream=_DisconnectStream())

        if body.get("stream"):
            chunk_payload = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": spec["content"]},
                            "finish_reason": spec.get("finish_reason", "stop"),
                        }
                    ],
                    "usage": spec.get("usage", {"prompt_tokens": 30, "completion_tokens": 20}),
                },
                ensure_ascii=False,
            )
            sse_body = f"data: {chunk_payload}\n\ndata: [DONE]\n\n"
            return httpx.Response(200, content=sse_body.encode("utf-8"))

        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": spec["content"]},
                        "finish_reason": spec.get("finish_reason", "stop"),
                    }
                ],
                "usage": spec.get("usage", {"prompt_tokens": 30, "completion_tokens": 20}),
            },
        )

    return httpx.MockTransport(handler), recorded


# ---------------------------------------------------------------------------
# P8.1 — Nguyên văn lời dặn và hằng số trong repo
# ---------------------------------------------------------------------------


def test_p8_1_prompt_files_versions_and_constants():
    """draft.md nạp được version 5 (nguyên văn 08 §3), style_core.md version 2 còn {so_chu}; 3 hằng P1.3 đúng chữ."""
    draft_text, draft_ver = load_prompt_file("draft.md")
    core_text, core_ver = load_prompt_file("style_core.md")

    assert draft_ver == 7
    assert core_ver == 2
    assert "Bạn là người viết tiểu thuyết tiếng Việt." in draft_text
    assert "{so_chu}" in core_text
    assert SHORT_CHAPTER_WORDS == 2200
    assert LONG_CHAPTER_WORDS == 4000
    assert (
        _DRAFT_TASK_PROMPT
        == "Viết chương {so_chuong}, một chương giữa truyện; truyện còn tiếp sau chương này. Chỉ trả về nội dung chương."
    )
    assert (
        _DRAFT_CONTINUE_PROMPT
        == 'Chương đang viết dở ở trên. Viết tiếp ngay từ sau câu cuối, không lặp lại gì đã viết, hoàn tất các nhịp còn lại của dàn ý rồi dừng theo mục "ends_on".'
    )
    assert (
        _SYSTEM_NOTICE_LINE
        == "- Thông báo hệ thống đặt trong ngoặc vuông […] trên dòng riêng."
    )

    ref_lines = read_design_doc("08_LOI_DAN_CAC_VAI.md").splitlines()
    sec3 = next(i for i, line in enumerate(ref_lines) if line.startswith("## 3. "))
    sec4 = next(i for i in range(sec3 + 1, len(ref_lines)) if ref_lines[i].startswith("## 4. "))
    fence_open = next(i for i in range(sec3, sec4) if ref_lines[i].strip() == "```")
    fence_close = next(i for i in range(fence_open + 1, sec4) if ref_lines[i].strip() == "```")
    assert draft_text == "\n".join(ref_lines[fence_open + 1 : fence_close])


# ---------------------------------------------------------------------------
# P8.2 — Lõi văn phong: {so_chu} và dòng hệ thống đúng điều kiện, đúng vị trí
# ---------------------------------------------------------------------------


def test_p8_2_style_core_word_target_and_system_notice(tmp_path: Path):
    """{so_chu} thay đúng; dòng hệ thống chỉ xuất hiện ở world hệ thống hoặc story_layer='game'."""
    env = _seed_book_and_two_chapters(tmp_path, "p8_2.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch2_id = int(env["chapter_two"]["id"])
        outline = _make_sample_outline(
            f"C-{env['char_lan']['id']}",
            f"C-{env['char_khoa']['id']}",
            f"T-{env['thread_main']['id']}",
        )
        preset = update_preset(conn, book_id, {"chapter_length_words": 3456})["effective_preset"]

        # Ca âm tính: bối cảnh thường, story_layer thường -> KHÔNG có dòng hệ thống
        prompt_plain = build_draft_prompt(conn, ch2_id, outline, preset)
        assert "khoảng 3456 chữ" in prompt_plain
        assert "{so_chu}" not in prompt_plain
        assert _SYSTEM_NOTICE_LINE not in prompt_plain

        # Ca 1: truyện có hệ thống -> CÓ dòng hệ thống ngay sau ngắt cảnh
        update_setting_profile(
            conn,
            book_id,
            {"story_elements": ["system"]},
        )
        prompt_sys = build_draft_prompt(conn, ch2_id, outline, preset)
        lines_sys = prompt_sys.splitlines()
        idx_break = lines_sys.index("- Ngắt cảnh bằng một dòng chỉ có ***")
        assert lines_sys[idx_break + 1] == _SYSTEM_NOTICE_LINE

        # Ca 2: xuyên không nhưng không có hệ thống thì KHÔNG; thêm story_layer = 'game' -> VẪN CÓ dòng hệ thống
        update_setting_profile(conn, book_id, {"story_elements": ["transmigration"]})
        assert _SYSTEM_NOTICE_LINE not in build_draft_prompt(conn, ch2_id, outline, preset)
        update_chapter_context(conn, ch2_id, {"story_layer": "game"})
        prompt_game = build_draft_prompt(conn, ch2_id, outline, preset)
        lines_game = prompt_game.splitlines()
        idx_break_game = lines_game.index("- Ngắt cảnh bằng một dòng chỉ có ***")
        assert lines_game[idx_break_game + 1] == _SYSTEM_NOTICE_LINE
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P8.3 — Cờ author_only: hàm, API, lọc outline vs draft, migration v12 -> v13
# ---------------------------------------------------------------------------


def test_p8_3_author_only_functions_and_api_validation(tmp_path: Path):
    """Tạo/sửa/đọc author_only qua hàm và API; giá trị sai (2, '1', True) báo đúng câu lỗi."""
    env = _seed_book_and_two_chapters(tmp_path, "p8_3_crud.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]

        fact_normal = create_fixed_fact(conn, book_id, "Sự thật công khai")
        assert fact_normal["author_only"] == 0
        fact_secret = create_fixed_fact(conn, book_id, "Bí mật giấu vai viết", author_only=1)
        assert fact_secret["author_only"] == 1
        fact_flipped = update_fixed_fact(conn, int(fact_secret["id"]), author_only=0)
        assert fact_flipped["author_only"] == 0
        fact_bool = create_fixed_fact(conn, book_id, "Cờ bool", author_only=True)
        assert fact_bool["author_only"] == 1
        assert update_fixed_fact(conn, int(fact_bool["id"]), author_only=False)["author_only"] == 0

        lore_secret = create_lore_entry(
            conn,
            book_id,
            {"title": "Mục bí mật", "content": "Chỉ tác giả biết", "always_include": 1, "author_only": 1},
        )
        assert lore_secret["author_only"] == 1
        lore_flipped = update_lore_entry(conn, int(lore_secret["id"]), {"author_only": 0})
        assert lore_flipped["author_only"] == 0

        for invalid_flag in (2, "1", -1):
            with pytest.raises(ValueError, match="Cờ bí mật của tác giả không hợp lệ."):
                create_fixed_fact(conn, book_id, "Lỗi", author_only=invalid_flag)
            with pytest.raises(ValueError, match="Cờ bí mật của tác giả không hợp lệ."):
                update_fixed_fact(conn, int(fact_normal["id"]), author_only=invalid_flag)
            with pytest.raises(ValueError, match="Cờ bí mật của tác giả không hợp lệ."):
                create_lore_entry(conn, book_id, {"title": "Lỗi", "author_only": invalid_flag})
            with pytest.raises(ValueError, match="Cờ bí mật của tác giả không hợp lệ."):
                update_lore_entry(conn, int(lore_secret["id"]), {"author_only": invalid_flag})
    finally:
        conn.close()

    # Tầng API (gọi trực tiếp route handlers để tránh treo socketpair Windows sandbox trên TestClient)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(database_path=env["db_file"])))
    api_fact = world_api.create_fixed_fact(req, env["book_id"], content="API bí mật", author_only=1)
    assert api_fact["author_only"] == 1
    api_fact_updated = world_api.update_fixed_fact(
        req,
        int(api_fact["id"]),
        content=None,
        position=None,
        author_only=0,
    )
    assert api_fact_updated["author_only"] == 0

    api_lore = world_api.create_lore_entry(
        req,
        env["book_id"],
        {"title": "API lore bí mật", "content": "Ẩn", "always_include": 1, "author_only": 1},
    )
    assert api_lore["author_only"] == 1
    api_lore_updated = world_api.update_lore_entry(req, int(api_lore["id"]), {"author_only": 0})
    assert api_lore_updated["author_only"] == 0

    for bad_value in (2, "1"):
        with pytest.raises(HTTPException) as fact_err:
            world_api.create_fixed_fact(req, env["book_id"], content="Sai", author_only=bad_value)
        assert fact_err.value.status_code == 400
        assert fact_err.value.detail == "Cờ bí mật của tác giả không hợp lệ."

        with pytest.raises(HTTPException) as lore_err:
            world_api.create_lore_entry(req, env["book_id"], {"title": "Sai", "author_only": bad_value})
        assert lore_err.value.status_code == 400
        assert lore_err.value.detail == "Cờ bí mật của tác giả không hợp lệ."


def test_p8_3_author_only_filtered_in_draft_kept_in_outline(tmp_path: Path):
    """Mục bí mật CÓ trong outline (_run_outline_step & context_pack outline), KHÔNG có trong draft."""
    env = _seed_book_and_two_chapters(tmp_path, "p8_3_filter.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch2_id = int(env["chapter_two"]["id"])

        create_fixed_fact(conn, book_id, "Sự thật công khai AA", author_only=0)
        create_fixed_fact(conn, book_id, "Sự thật bí mật ZZ", author_only=1)
        create_lore_entry(
            conn,
            book_id,
            {"title": "Luật công khai", "content": "Nội dung mở BB", "always_include": 1, "author_only": 0},
        )
        create_lore_entry(
            conn,
            book_id,
            {"title": "Bí ẩn ngầm", "content": "Nội dung bí mật WW", "always_include": 1, "author_only": 1},
        )

        # Kiểm tra context pack GĐ3
        pack_outline = build_context_pack(conn, ch2_id, "outline")
        assert "Sự thật bí mật ZZ" in pack_outline["text"]
        assert "Bí ẩn ngầm" in pack_outline["text"]

        pack_draft = build_context_pack(conn, ch2_id, "draft")
        assert "Sự thật công khai AA" in pack_draft["text"]
        assert "Luật công khai" in pack_draft["text"]
        assert "Sự thật bí mật ZZ" not in pack_draft["text"]
        assert "Bí ẩn ngầm" not in pack_draft["text"]

        # Kiểm tra _run_outline_step thực sự nhận cả mục bí mật
        outline = _make_sample_outline(
            f"C-{env['char_lan']['id']}",
            f"C-{env['char_khoa']['id']}",
            f"T-{env['thread_main']['id']}",
        )
        transport, recorded = _make_queued_sse_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": json.dumps(outline, ensure_ascii=False)},
            ]
        )
        run = create_writing_run(
            conn,
            ch2_id,
            "Viết tiếp đối chất",
            config=_TEST_AI_CONFIG,
            transport=transport,
        )
        _run_outline_step(conn, run, "Viết tiếp đối chất", _TEST_AI_CONFIG, transport)
        outline_prompt_sent = recorded[0]["messages"][0]["content"]
        assert "Sự thật bí mật ZZ" in outline_prompt_sent
        assert "Bí ẩn ngầm" in outline_prompt_sent

        # Kiểm tra build_draft_prompt loại bỏ mục bí mật
        preset = update_preset(conn, book_id, {})["effective_preset"]
        draft_prompt = build_draft_prompt(conn, ch2_id, outline, preset)
        assert "Sự thật công khai AA" in draft_prompt
        assert "Luật công khai" in draft_prompt
        assert "Sự thật bí mật ZZ" not in draft_prompt
        assert "Bí ẩn ngầm" not in draft_prompt
    finally:
        conn.close()


def test_p8_3_migrate_v12_to_v13_adds_author_only_with_default_zero(tmp_path: Path):
    """Nâng cấp DB từ user_version 12 lên 13: dữ liệu cũ còn, author_only mặc định 0."""
    storage_dir = Path(__file__).resolve().parent.parent / "app" / "storage"
    schema_path = storage_dir / "schema.sql"
    real_mig_dir = storage_dir / "migrations"
    temp_mig_dir = tmp_path / "migs_v12"
    temp_mig_dir.mkdir()
    for mig_path in sorted(real_mig_dir.glob("*.sql")):
        if int(mig_path.name.split("_", 1)[0]) < 13:
            (temp_mig_dir / mig_path.name).write_text(
                mig_path.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

    db_file = tmp_path / "v12_old.db"
    raw_conn = sqlite3.connect(str(db_file))
    raw_conn.row_factory = sqlite3.Row
    raw_conn.executescript(schema_path.read_text(encoding="utf-8"))
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw_conn, temp_mig_dir) == 12

    cur_book = raw_conn.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách ở v12', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    raw_conn.execute(
        "INSERT INTO fixed_fact (book_id, content, position, deleted) "
        "VALUES (?, 'Fact trước 4.6', 1, 0)",
        (book["id"],),
    )
    raw_conn.execute(
        "INSERT INTO lore_entry (book_id, title, content, always_include, deleted, deleted_with_parent) "
        "VALUES (?, 'Lore trước 4.6', 'Chi tiết cũ', 1, 0, 0)",
        (book["id"],),
    )
    raw_conn.commit()
    raw_conn.close()

    conn = open_database(db_file)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        reloaded_book = get_book(conn, book["id"])
        assert reloaded_book is not None and reloaded_book["title"] == "Sách ở v12"

        fact_row = conn.execute(
            "SELECT content, author_only FROM fixed_fact WHERE book_id = ?",
            (book["id"],),
        ).fetchone()
        assert fact_row is not None
        assert fact_row["content"] == "Fact trước 4.6"
        assert fact_row["author_only"] == 0

        lore_row = conn.execute(
            "SELECT title, author_only FROM lore_entry WHERE book_id = ?",
            (book["id"],),
        ).fetchone()
        assert lore_row is not None
        assert lore_row["title"] == "Lore trước 4.6"
        assert lore_row["author_only"] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P8.4 — Bản giao tối thiểu (brief_fallback)
# ---------------------------------------------------------------------------


def test_p8_4_fallback_brief_format_address_lens_and_no_ids(tmp_path: Path):
    """Khuôn đúng từng dòng, bỏ dòng rỗng, Điểm nhìn/Ống kính đúng chữ, bỏ người xóa/lạ, sạch ID."""
    env = _seed_book_and_two_chapters(tmp_path, "p8_4.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch2_id = int(env["chapter_two"]["id"])
        c1_id = int(env["char_lan"]["id"])
        c2_id = int(env["char_khoa"]["id"])
        t1_id = int(env["thread_main"]["id"])

        deleted_char = create_character(conn, book_id, {"name": "Người Đã Xóa"})
        c_del_id = int(deleted_char["id"])
        delete_character(conn, c_del_id)

        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": c1_id,
                "listener_character_id": c2_id,
                "self_term": "tôi",
                "listener_term": "anh",
            },
        )
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": c2_id,
                "listener_character_id": c1_id,
                "self_term": "anh",
                "listener_term": "cô",
            },
        )

        outline = _make_sample_outline(
            f"C-{c1_id}",
            f"C-{c2_id}",
            f"T-{t1_id}",
            extra_present=[f"C-{c_del_id}", "C-9999"],
        )
        # Bổ sung mã E- vào location để kiểm tra _clean_text lọc sạch ID
        outline["scenes"][0]["location"] = f"Phòng trà (E-12, T-{t1_id})"

        brief = build_fallback_brief(conn, ch2_id, outline)
        text = render_brief_text(brief, conn, ch2_id, outline)

        assert _ENTITY_ID_PATTERN.search(text) is None
        assert "Người Đã Xóa" not in text
        lines = text.splitlines()
        assert lines[0] == "BẢN GIAO"
        assert lines[1] == "Bây giờ: buổi sáng, cách cuối chương trước 1 ngày"
        assert any(line.startswith("CẢNH 1 — Phòng trà") and "buổi sáng" in line for line in lines)
        assert "Điểm nhìn: Lan" in lines
        assert "Xưng hô:" in lines
        assert "Người có mặt:" in lines
        assert "- Lan" in lines
        assert "  Vốn sống và cách thể hiện: ngắn gọn, dứt khoát" in lines
        assert "  Tính nết và điều theo đuổi: Tìm lại bức thư thất lạc" in lines
        assert "- Khoa" in lines
        assert "  Vốn sống và cách thể hiện: ấp úng, hay né" in lines
        assert "Giữ bí mật gia đình" not in text

        # Kiểm tra ca hồi tưởng + gap_days == 0
        outline_fb = _make_sample_outline(f"C-{c1_id}", f"C-{c2_id}", f"T-{t1_id}", gap_days=0)
        outline_fb["scenes"][0]["location"] = "Hiên cũ"
        outline_fb["scenes"][0]["flashback_day"] = 5
        brief_fb = build_fallback_brief(conn, ch2_id, outline_fb)
        text_fb = render_brief_text(brief_fb, conn, ch2_id, outline_fb)
        assert "Bây giờ: buổi sáng, nối liền cuối chương trước" in text_fb
        assert "CẢNH 1 — Hiên cũ, buổi sáng; hồi tưởng" in text_fb

        # Các trường trống phải được bỏ (không hiện nhãn rỗng)
        for empty_label in (
            "Nối từ:",
            "Là ai:",
            "Ngoại hình:",
            "Chuyện cũ liên quan:",
            "Lúc này:",
            "Muốn:",
            "Điều đè nặng:",
            "Giọng:",
            "Lộ ra bên ngoài:",
            "Tầm hiểu biết ở cảnh này:",
            "Nét trong cảnh:",
            "Biết:",
            "Chưa biết:",
            "Được đoán:",
            "Chi tiết cũ nên chạm:",
            "Buộc:",
            "Ống kính:",
            "Trạng thái vật lý:",
        ):
            assert not any(line.strip().startswith(empty_label) for line in lines)

        # Ca điền tay lens + preoccupied_with qua dict
        brief["scenes"][0]["pov"]["preoccupied_with"] = "Nỗi lo bức thư rơi vào tay kẻ lạ"
        brief["scenes"][0]["lens"] = "Tả sát từng cử động bàn tay qua mắt Lan"
        text_with_lens = render_brief_text(brief, conn, ch2_id, outline)
        assert "Điểm nhìn: Lan — đang bận tâm: Nỗi lo bức thư rơi vào tay kẻ lạ" in text_with_lens
        assert "Ống kính: Tả sát từng cử động bàn tay qua mắt Lan" in text_with_lens

        # Ca không có bảng xưng hô -> dòng "Xưng hô:" bị bỏ
        env_no_addr = _seed_book_and_two_chapters(tmp_path, "p8_4_noaddr.db")
        try:
            outline_plain = _make_sample_outline(
                f"C-{env_no_addr['char_lan']['id']}",
                f"C-{env_no_addr['char_khoa']['id']}",
                f"T-{env_no_addr['thread_main']['id']}",
            )
            brief_no_addr = build_fallback_brief(
                env_no_addr["conn"],
                int(env_no_addr["chapter_two"]["id"]),
                outline_plain,
            )
            rendered_no_addr = render_brief_text(
                brief_no_addr,
                env_no_addr["conn"],
                int(env_no_addr["chapter_two"]["id"]),
                outline_plain,
            )
            assert "Xưng hô:" not in rendered_no_addr
            assert "Điểm nhìn: Lan" in rendered_no_addr
            assert _ENTITY_ID_PATTERN.search(rendered_no_addr) is None
        finally:
            env_no_addr["conn"].close()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P8.5 — Ráp đầu vào draft: thứ tự 10 khối, khối 7, cắt ngân sách, sạch ID
# ---------------------------------------------------------------------------


def test_p8_5_build_draft_prompt_order_prev_tail_trimming_and_no_ids(tmp_path: Path):
    """Đủ 10 khối đúng thứ tự; khối CHƯƠNG TRƯỚC (không phụ thuộc gap_days); cắt lore; vượt trần vẫn trả prompt; không [CESGT]-\\d+."""
    env = _seed_book_and_two_chapters(tmp_path, "p8_5.db")
    conn = env["conn"]
    try:
        book_id = env["book_id"]
        ch1 = env["chapter_one"]
        ch1_id = int(ch1["id"])
        ch2_id = int(env["chapter_two"]["id"])
        c1_id = int(env["char_lan"]["id"])
        c2_id = int(env["char_khoa"]["id"])
        t1_id = int(env["thread_main"]["id"])

        update_setting_profile(conn, book_id, {"world_rule_mode": "mundane_realistic"})
        create_fixed_fact(conn, book_id, "Sự thật bất biến ở thành phố này", author_only=0)
        create_lore_entry(
            conn,
            book_id,
            {"title": "Địa danh A", "content": "Thông tin ngắn đầu", "always_include": 1, "author_only": 0},
        )
        create_lore_entry(
            conn,
            book_id,
            {"title": "Địa danh B", "content": "Mục dài thứ hai " + ("x" * 1800), "always_include": 1, "author_only": 0},
        )

        # Ghi biên niên cho chương 1 để xuất hiện khối CHƯƠNG TRƯỚC
        ch1_ver_id = int(list_chapter_versions(conn, ch1_id)[0]["id"])
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (ch1_ver_id, ch1_id),
        )
        conn.execute(
            "INSERT INTO scene ("
            "chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
            "is_flashback, time_of_day, location, pov_character_id, present_json, "
            "summary, hanging, created_at"
            ") VALUES (?, ?, 1, 1, 'exact', 0, 'morning', 'Hiên nhà', ?, ?, 'Lan chờ sáng', '', '2026-11-17T10:00:00+07:00')",
            (ch1_id, ch1_ver_id, c1_id, json.dumps([{"character_id": c1_id, "mode": "on_stage"}])),
        )
        conn.commit()

        outline_gap0 = _make_sample_outline(f"C-{c1_id}", f"C-{c2_id}", f"T-{t1_id}", gap_days=0)
        outline_gap0["scenes"][0]["beats"][0]["setup"] = f"Lan nhìn C-{c2_id} với E-5 và T-{t1_id}."

        preset_large = update_preset(
            conn,
            book_id,
            {
                "style_note": "Văn phong gọn, giàu chi tiết",
                "context_budget_chars": {
                    "draft": 15000,
                },
            },
        )["effective_preset"]
        prompt_full = build_draft_prompt(conn, ch2_id, outline_gap0, preset_large)

        # Không chứa bất kỳ chuỗi C-xx / E-xx / S-xx / G-xx / T-xx nào
        assert _ENTITY_ID_PATTERN.search(prompt_full) is None
        assert _ALL_ENTITY_ID_PATTERN.search(prompt_full) is None
        assert "## Đoạn cuối chương" not in prompt_full
        assert len(prompt_full) <= 15000

        # Kiểm tra đúng thứ tự 10 khối mới
        # Kiểm tra đúng thứ tự 10 khối mới (nhóm book trước nhóm chapter/call)
        markers = [
            "Bạn là người viết tiểu thuyết tiếng Việt.",
            "## Câu dặn bối cảnh",
            "## Văn phong của truyện",
            "## Sự thật cố định (không được làm trái)",
            "## Sổ thiết lập",
            "CÁCH VIẾT",
            "\n\nCHƯƠNG TRƯỚC\n",
            "BẢN GIAO",
            "DÀN Ý CHƯƠNG 2",
            "Viết chương 2, một chương giữa truyện; truyện còn tiếp sau chương này. Chỉ trả về nội dung chương.",
        ]
        positions = [prompt_full.index(m) for m in markers]
        assert positions == sorted(positions)
        assert prompt_full.endswith(
            "Viết chương 2, một chương giữa truyện; truyện còn tiếp sau chương này. Chỉ trả về nội dung chương."
        )

        # gap_days == 1 vẫn giữ CHƯƠNG TRƯỚC (bỏ điều kiện gap_days == 0)
        outline_gap1 = _make_sample_outline(f"C-{c1_id}", f"C-{c2_id}", f"T-{t1_id}", gap_days=1)
        prompt_gap1 = build_draft_prompt(conn, ch2_id, outline_gap1, preset_large)
        assert "\n\nCHƯƠNG TRƯỚC\nLan đứng trước hiên nhà chờ trời sáng hẳn." in prompt_gap1
        assert "## Đoạn cuối chương" not in prompt_gap1

        # Kiểm tra cắt ngân sách: bỏ từng mục Sổ thiết lập từ cuối, CHƯƠNG TRƯỚC luôn giữ
        tight_budget = len(prompt_full) - 500
        preset_trim_lore = update_preset(
            conn,
            book_id,
            {"context_budget_chars": {**preset_large["context_budget_chars"], "draft": tight_budget}},
        )["effective_preset"]
        trimmed_1 = build_draft_prompt(conn, ch2_id, outline_gap0, preset_trim_lore)
        assert len(trimmed_1) <= tight_budget
        assert "Địa danh B" not in trimmed_1
        assert "Địa danh A" in trimmed_1
        assert "\n\nCHƯƠNG TRƯỚC\n" in trimmed_1

        # Trần rất nhỏ (100) -> bỏ hết Sổ thiết lập, giữ CHƯƠNG TRƯỚC, vẫn trả prompt dài hơn trần
        preset_too_small = {
            **preset_large,
            "context_budget_chars": {**preset_large["context_budget_chars"], "draft": 100},
        }
        prompt_over = build_draft_prompt(conn, ch2_id, outline_gap0, preset_too_small)
        assert isinstance(prompt_over, str)
        assert len(prompt_over) > 100
        assert "Địa danh A" not in prompt_over
        assert "## Sổ thiết lập" not in prompt_over
        assert "\n\nCHƯƠNG TRƯỚC\n" in prompt_over
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P8.6 + P8.7 — Bước viết trong lượt: stop, length x1, length x2, biên, lỗi đứt, resume
# ---------------------------------------------------------------------------


def _approve_with_transport(
    conn: sqlite3.Connection,
    chapter_id: int,
    outline: dict[str, Any],
    transport: httpx.BaseTransport,
) -> dict[str, Any]:
    """Chạy bước outline -> approve_outline nhanh trong test."""
    chap_row = conn.execute(
        "SELECT book_id FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if chap_row is not None:
        book_id = int(chap_row["book_id"])
        existing_cfg = dict(get_preset(conn, book_id)["config_json"])
        existing_cfg["brief_enabled"] = False
        existing_cfg["auto_refine"] = False
        update_preset(conn, book_id, existing_cfg)
    dummy_t, _ = _make_queued_sse_transport([{"content": "{}"}])
    run = create_writing_run(
        conn,
        chapter_id,
        "Hướng thử nghiệm",
        config=_TEST_AI_CONFIG,
        transport=dummy_t,
    )
    run = _run_outline_step_and_wait_approval(conn, run, outline, transport)
    return approve_outline(
        conn,
        int(run["id"]),
        outline=outline,
        config=_TEST_AI_CONFIG,
        transport=transport,
    )


def _run_outline_step_and_wait_approval(
    conn: sqlite3.Connection,
    run: dict[str, Any],
    outline: dict[str, Any],
    transport: httpx.BaseTransport,
) -> dict[str, Any]:
    _run_outline_step(conn, run, str(run["direction"]), _TEST_AI_CONFIG, transport)
    connection_id = int(run["id"])
    conn.execute(
        "UPDATE writing_run SET status = 'awaiting_outline_approval' WHERE id = ?",
        (connection_id,),
    )
    conn.commit()
    reloaded = get_writing_run(conn, connection_id)
    assert reloaded is not None
    return reloaded


def test_p8_7_draft_stop_and_length_boundaries(tmp_path: Path):
    """finish_reason='stop' -> lưu ai_draft, draft_chapter_version_id, lỗi summarizing, biên 2199/2200/4000/4001."""
    assert check_chapter_length(2199) == "short"
    assert check_chapter_length(2200) is None
    assert check_chapter_length(4000) is None
    assert check_chapter_length(4001) == "long"

    for word_count, expected_flag in (
        (2199, "short"),
        (2200, None),
        (4000, None),
        (4001, "long"),
    ):
        env = _seed_book_and_two_chapters(tmp_path, f"p8_7_{word_count}.db")
        conn = env["conn"]
        try:
            ch2_id = int(env["chapter_two"]["id"])
            outline = _make_sample_outline(
                f"C-{env['char_lan']['id']}",
                f"C-{env['char_khoa']['id']}",
                f"T-{env['thread_main']['id']}",
            )
            chapter_words = " ".join(["chữ"] * word_count) + "."
            transport, recorded = _make_queued_sse_transport(
                [
                    {"content": json.dumps(outline, ensure_ascii=False)},
                    {"content": chapter_words, "finish_reason": "stop"},
                ]
            )
            after_approve = _approve_with_transport(conn, ch2_id, outline, transport)

            assert len(recorded) == 3
            assert recorded[1]["stream"] is True
            assert after_approve["status"] == "error"
            assert after_approve["failed_status"] == "summarizing"
            assert "Hết câu trả lời trong hàng đợi MockTransport" in str(
                after_approve["error"]
            )
            assert after_approve["draft_chapter_version_id"] is not None

            versions = list_chapter_versions(conn, ch2_id)
            assert versions[0]["source"] == "ai_draft"
            assert versions[0]["id"] == after_approve["draft_chapter_version_id"]

            steps = list_writing_steps(conn, chapter_id=ch2_id)
            draft_steps = [s for s in steps if s["role"] == "draft"]
            assert len(draft_steps) == 1
            gate_results = draft_steps[0]["gate_results_json"]
            assert gate_results == [
                {
                    "gate": "draft",
                    "result": "passed",
                    "errors": [],
                    "length_flag": expected_flag,
                }
            ]
        finally:
            conn.close()


def test_p8_7_draft_length_once_continues_and_twice_truncates(tmp_path: Path):
    """finish_reason='length' lần 1 -> viết tiếp đúng 1 lần; 2 lần 'length' -> truncated vẫn lưu."""
    env = _seed_book_and_two_chapters(tmp_path, "p8_7_length.db")
    conn = env["conn"]
    try:
        ch2_id = int(env["chapter_two"]["id"])
        outline = _make_sample_outline(
            f"C-{env['char_lan']['id']}",
            f"C-{env['char_khoa']['id']}",
            f"T-{env['thread_main']['id']}",
        )
        part_one = " ".join(["một"] * 1200)
        part_two = " ".join(["hai"] * 1100) + "."
        transport_once, recorded_once = _make_queued_sse_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": part_one, "finish_reason": "length"},
                {"content": part_two, "finish_reason": "stop"},
            ]
        )
        res_once = _approve_with_transport(conn, ch2_id, outline, transport_once)
        assert res_once["status"] == "error"
        assert res_once["failed_status"] == "summarizing"

        assert len(recorded_once) == 4
        assert recorded_once[2]["messages"][0]["role"] == "system"
        msg_cont = recorded_once[2]["messages"][1]["content"]
        assert "Viết chương 2. Chỉ trả về nội dung chương." not in msg_cont
        assert part_one in msg_cont
        assert msg_cont.endswith(_DRAFT_CONTINUE_PROMPT)

        saved_row = conn.execute(
            "SELECT content FROM chapter_version WHERE id = ?",
            (int(res_once["draft_chapter_version_id"]),),
        ).fetchone()
        assert saved_row is not None
        assert saved_row["content"] == part_one + part_two

        # Trường hợp 2 lần liên tiếp finish_reason == "length" -> truncated
        transport_twice, recorded_twice = _make_queued_sse_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": "Đoạn đầu dở ", "finish_reason": "length"},
                {"content": "đoạn sau vẫn cắt.", "finish_reason": "length"},
            ]
        )
        res_twice = _approve_with_transport(conn, ch2_id, outline, transport_twice)
        assert len(recorded_twice) == 3
        assert res_twice["status"] == "error"
        assert res_twice["failed_status"] == "drafting"
        assert (
            str(res_twice["error"])
            == "Chương vẫn bị cắt sau lần viết tiếp. Bản đã viết được lưu thành phiên bản AI; bấm Chạy tiếp để viết lại."
        )
        assert res_twice["draft_chapter_version_id"] is not None

        draft_steps = [
            s
            for s in list_writing_steps(conn, chapter_id=ch2_id)
            if s["writing_run_id"] == res_twice["id"] and s["role"] == "draft"
        ]
        assert len(draft_steps) == 2
        gates_last = draft_steps[0]["gate_results_json"]
        assert gates_last[0]["length_flag"] == "truncated"
    finally:
        conn.close()


def test_p8_6_p8_7_stream_error_logs_partial_text_and_resume_reads_plan(tmp_path: Path):
    """Đứt giữa chừng -> không lưu version, step ghi partial_text; Chạy tiếp đọc lại chapter_plan."""
    env = _seed_book_and_two_chapters(tmp_path, "p8_7_err.db")
    conn = env["conn"]
    try:
        ch2_id = int(env["chapter_two"]["id"])
        outline = _make_sample_outline(
            f"C-{env['char_lan']['id']}",
            f"C-{env['char_khoa']['id']}",
            f"T-{env['thread_main']['id']}",
        )
        transport_fail, _ = _make_queued_sse_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"raise_after_chunks": ["Mảnh dở A ", "Mảnh dở B"]},
            ]
        )
        failed_run = _approve_with_transport(conn, ch2_id, outline, transport_fail)
        assert failed_run["status"] == "error"
        assert failed_run["failed_status"] == "drafting"
        assert failed_run["draft_chapter_version_id"] is None
        assert list_chapter_versions(conn, ch2_id) == []

        failed_steps = [
            s
            for s in list_writing_steps(conn, chapter_id=ch2_id)
            if s["writing_run_id"] == failed_run["id"] and s["role"] == "draft"
        ]
        assert len(failed_steps) == 1
        step_detail = get_writing_step(conn, int(failed_steps[0]["id"]))
        assert step_detail["error"]
        assert step_detail["output_text"] == "Mảnh dở A Mảnh dở B"

        # Chạy tiếp sau lỗi phải đọc lại chapter_plan (kể cả khi truyền outline=None)
        assert get_chapter_plan(conn, ch2_id) is not None
        transport_resume, _ = _make_queued_sse_transport(
            [{"content": " ".join(["lại"] * 2300) + ".", "finish_reason": "stop"}]
        )
        resumed = resume_writing_run(
            conn,
            int(failed_run["id"]),
            config=_TEST_AI_CONFIG,
            transport=transport_resume,
        )
        assert resumed["failed_status"] == "summarizing"
        assert resumed["draft_chapter_version_id"] is not None
        assert len(list_chapter_versions(conn, ch2_id)) == 1

        # Chương chưa có chapter_plan -> ValueError đúng chữ
        ch3 = create_chapter(conn, env["book_id"], "Chương chưa duyệt")
        dummy_orphan_t, _ = _make_queued_sse_transport([{"content": "{}"}])
        orphan_run = create_writing_run(
            conn,
            int(ch3["id"]),
            "Chạy thẳng",
            config=_TEST_AI_CONFIG,
            transport=dummy_orphan_t,
        )
        with pytest.raises(ValueError, match="Chương chưa có dàn ý đã duyệt."):
            _run_drafting_step(conn, orphan_run, None, _TEST_AI_CONFIG, transport_resume)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P8.8 — Bộ đệm và API SSE GET /api/writing_runs/{writing_run_id}/stream
# ---------------------------------------------------------------------------


def test_p8_8_stream_api_events_reconnect_and_404(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Chữ đẩy vào bộ đệm ra đúng thứ tự kèm event: done; kết nối giữa chừng nhận đủ chữ cũ; 404."""
    env = _seed_book_and_two_chapters(tmp_path, "p8_8.db")
    conn = env["conn"]
    try:
        ch2_id = int(env["chapter_two"]["id"])
        dummy_stream_t, _ = _make_queued_sse_transport([{"content": "{}"}])
        run = create_writing_run(
            conn,
            ch2_id,
            "Thử stream",
            config=_TEST_AI_CONFIG,
            transport=dummy_stream_t,
        )
        writing_run_id = int(run["id"])

        # Kiểm tra route GET /api/writing_runs/{writing_run_id}/stream được gắn trên FastAPI app
        app = create_app(env["db_file"])
        paths_map = app.openapi()["paths"]
        assert "/api/writing_runs/{writing_run_id}/stream" in paths_map
        assert "get" in paths_map["/api/writing_runs/{writing_run_id}/stream"]

        def _drive_coro(coro: Any) -> Any:
            try:
                while True:
                    coro.send(None)
            except StopIteration as stop:
                return stop.value

        def _collect_sse_for_run(target_run_id: int) -> list[str]:
            async def _is_disconnected() -> bool:
                return False

            fake_req = SimpleNamespace(
                app=SimpleNamespace(state=SimpleNamespace(database_path=env["db_file"])),
                is_disconnected=_is_disconnected,
            )
            resp = _drive_coro(pipeline_api.stream_writing_run(fake_req, target_run_id))
            assert resp.media_type == "text/event-stream"
            emitted: list[str] = []
            iterator = resp.body_iterator.__aiter__()
            while True:
                try:
                    chunk = _drive_coro(iterator.__anext__())
                except StopAsyncIteration:
                    break
                emitted.append(chunk if isinstance(chunk, str) else chunk.decode("utf-8"))
            return emitted

        # 1. Lượt không tồn tại -> 404
        with pytest.raises(HTTPException) as not_found_err:
            _collect_sse_for_run(999999)
        assert not_found_err.value.status_code == 404

        # 2. Lượt đang ở drafting + có sẵn chữ trước đó (giả lập kết nối lại giữa chừng)
        conn.execute(
            "UPDATE writing_run SET status = 'drafting' WHERE id = ?",
            (writing_run_id,),
        )
        conn.commit()
        _stream_reset(writing_run_id)
        _stream_append(writing_run_id, "Đoạn có trước. ")

        step_count = 0

        async def _stepped_sleep(_seconds: float) -> None:
            nonlocal step_count
            step_count += 1
            if step_count == 1:
                _stream_append(writing_run_id, "Đoạn mới 1. ")
            elif step_count == 2:
                _stream_append(writing_run_id, "Đoạn mới 2.")
                _stream_finish(writing_run_id)

        monkeypatch.setattr(asyncio, "sleep", _stepped_sleep)
        events = _collect_sse_for_run(writing_run_id)

        combined = "".join(events)
        assert 'data: {"text": "Đoạn có trước. "}' in combined
        assert 'data: {"text": "Đoạn mới 1. "}' in combined
        assert 'data: {"text": "Đoạn mới 2."}' in combined
        assert combined.endswith("event: done\ndata: {}\n\n")
        assert combined.index("Đoạn có trước.") < combined.index("Đoạn mới 1.") < combined.index("Đoạn mới 2.") < combined.index("event: done")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P8.9 — Kiểm tĩnh quy định giao diện bản thảo hiện dần & author_only
# ---------------------------------------------------------------------------


def test_p8_9_ui_strings_and_stream_calls_present():
    """Đủ câu chữ tiếng Việt và điểm gọi showDraftStream trong JS/CSS."""
    repo_root = Path(__file__).resolve().parent.parent
    editor_js = (repo_root / "web" / "js" / "editor.js").read_text(encoding="utf-8")
    outline_js = (repo_root / "web" / "js" / "outline_review.js").read_text(encoding="utf-8")
    world_js = (repo_root / "web" / "js" / "world.js").read_text(encoding="utf-8")
    lore_js = (repo_root / "web" / "js" / "lore_entries.js").read_text(encoding="utf-8")
    decor_css = (repo_root / "web" / "css" / "decor.css").read_text(encoding="utf-8")

    assert "cn_secret_switch" in world_js
    assert "Bí mật của tác giả" in lore_js
    assert '"Bí mật"' in world_js or "'Bí mật'" in world_js
    assert '"lr_filter_secret"' in lore_js
    assert (
        "Bản AI viết sẽ thành phiên bản mới; chữ chưa lưu sẽ mất."
        in outline_js
    )
    assert "showDraftStream(" not in outline_js
    assert "showDraftStream(activeChapterRun.id," in editor_js
    assert "showDraftStream(runObj.id," in editor_js
    assert "function isEditorDirty()" in editor_js
    assert "function showDraftStream(" in editor_js
    assert ".draft-caret" in decor_css


# ---------------------------------------------------------------------------
# P9.h, P9.i, P9.j — GD6-NV08a: CHƯƠNG TRƯỚC, thứ tự/loại nhịp/sạch mã, cập nhật lượt dùng
# ---------------------------------------------------------------------------


def _insert_draft_scene(
    conn: sqlite3.Connection,
    *,
    chapter_id: int,
    chapter_version_id: int,
    scene_index: int,
    present_character_ids: list[int],
    pov_character_id: int | None = None,
) -> None:
    present_payload = [
        {"character_id": int(cid), "mode": "on_stage"} for cid in present_character_ids
    ]
    conn.execute(
        "INSERT INTO scene ("
        "chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
        "is_flashback, time_of_day, location, pov_character_id, present_json, "
        "summary, hanging, created_at"
        ") VALUES (?, ?, ?, 1, 'exact', 0, 'morning', 'Phòng khách', ?, ?, 'Tóm tắt cảnh', '', '2026-11-17T10:00:00+07:00')",
        (
            chapter_id,
            chapter_version_id,
            scene_index,
            pov_character_id,
            json.dumps(present_payload),
        ),
    )
    conn.commit()


def _insert_draft_story_event(
    conn: sqlite3.Connection,
    *,
    book_id: int,
    chapter_id: int | None,
    chapter_version_id: int | None,
    content: str,
    character_ids: list[int],
    story_day: int | None = 1,
    importance: int = 3,
    pinned: int = 1,
    last_used_chapter_number: int | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO story_event ("
        "book_id, chapter_id, story_day, day_certainty, time_of_day, "
        "content, character_ids, importance, deleted, "
        "scene_index, kind, quote, chapter_version_id, importance_source, pinned, last_used_chapter_number"
        ") VALUES (?, ?, ?, ?, 'morning', ?, ?, ?, 0, 1, 'action', 'trích', ?, 'derived', ?, ?)",
        (
            book_id,
            chapter_id,
            story_day,
            "unknown" if story_day is None else "exact",
            content,
            json.dumps(character_ids),
            importance,
            chapter_version_id,
            pinned,
            last_used_chapter_number,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def test_p9_h_previous_chapter_block_all_conditions(tmp_path: Path):
    """P9.h: Đầy đủ 8 ca khối CHƯƠNG TRƯỚC theo các điều kiện P8.2."""

    def _setup_case(name: str, ch1_text: str) -> dict[str, Any]:
        db_path = tmp_path / f"p9_h_{name}.db"
        conn = open_database(db_path)
        book_id = int(create_book(conn, f"Sách {name}")["id"])
        lan = create_character(conn, book_id, {"name": "Lan"})
        khoa = create_character(conn, book_id, {"name": "Khoa"})
        thread = create_plot_thread(conn, book_id, {"title": "Tuyến", "content": "Nội dung", "status": "active"})
        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        v1 = save_chapter_content(conn, int(ch1["id"]), ch1_text, source="manual")
        update_setting_profile(
            conn,
            book_id,
            {
                "narrative_pov": "third_limited",
                "pov_character_id": int(lan["id"]),
            },
        )
        preset = update_preset(conn, book_id, {})["effective_preset"]
        outline = _make_sample_outline(f"C-{lan['id']}", f"C-{khoa['id']}", f"T-{thread['id']}")
        return {
            "conn": conn,
            "book_id": book_id,
            "lan_id": int(lan["id"]),
            "khoa_id": int(khoa["id"]),
            "ch1_id": int(ch1["id"]),
            "ch2_id": int(ch2["id"]),
            "v1_id": int(v1["id"]),
            "preset": preset,
            "outline": outline,
        }

    # Ca 1: Điểm nhìn có mặt ở mọi cảnh (3 cảnh) -> gửi trọn chương
    c1 = _setup_case("all_present", "Cảnh một Lan bước.\n\n***\n\nCảnh hai Lan hỏi.\n\n***\n\nCảnh ba Lan về.")
    try:
        c1["conn"].execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (c1["v1_id"], c1["ch1_id"]),
        )
        c1["conn"].commit()
        for sc in (1, 2, 3):
            _insert_draft_scene(
                c1["conn"],
                chapter_id=c1["ch1_id"],
                chapter_version_id=c1["v1_id"],
                scene_index=sc,
                present_character_ids=[c1["lan_id"], c1["khoa_id"]],
            )
        p1 = build_draft_prompt(c1["conn"], c1["ch2_id"], c1["outline"], c1["preset"])
        assert "CHƯƠNG TRƯỚC\nCảnh một Lan bước.\n\n***\n\nCảnh hai Lan hỏi.\n\n***\n\nCảnh ba Lan về." in p1
    finally:
        c1["conn"].close()

    # Ca 2: Điểm nhìn vắng cảnh 2 trong 3 cảnh -> chỉ giữ cảnh 1 và 3 nối bằng \n\n***\n\n, không còn chữ cảnh 2
    c2 = _setup_case(
        "absent_sc2",
        "Mở đầu cảnh một của Lan.\n\n***\n\nBí mật riêng ở cảnh hai không có điểm nhìn.\n\n***\n\nKết cảnh ba cùng C-2.",
    )
    try:
        ch1_txt_clean = c2["outline"]  # giữ nguyên cấu trúc outline
        del ch1_txt_clean
        c2["conn"].execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (c2["v1_id"], c2["ch1_id"]),
        )
        c2["conn"].commit()
        _insert_draft_scene(c2["conn"], chapter_id=c2["ch1_id"], chapter_version_id=c2["v1_id"], scene_index=1, present_character_ids=[c2["lan_id"]])
        _insert_draft_scene(c2["conn"], chapter_id=c2["ch1_id"], chapter_version_id=c2["v1_id"], scene_index=2, present_character_ids=[c2["khoa_id"]])
        _insert_draft_scene(c2["conn"], chapter_id=c2["ch1_id"], chapter_version_id=c2["v1_id"], scene_index=3, present_character_ids=[c2["lan_id"], c2["khoa_id"]])
        p2 = build_draft_prompt(c2["conn"], c2["ch2_id"], c2["outline"], c2["preset"])
        assert f"Kết cảnh ba cùng Khoa." in p2
        assert (
            "CHƯƠNG TRƯỚC\nMở đầu cảnh một của Lan.\n\n***\n\nKết cảnh ba cùng Khoa."
            in p2
        )
        assert "Bí mật riêng ở cảnh hai" not in p2
        assert _ALL_ENTITY_ID_PATTERN.search(p2) is None
    finally:
        c2["conn"].close()

    # Ca 3: Truyện một điểm nhìn (có mặt ở mọi cảnh, kể cả khi nội dung không có ***) -> trọn chương
    c3 = _setup_case("single_pov", "Đoạn đầu liền mạch.\nĐoạn sau vẫn có Lan.")
    try:
        c3["conn"].execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (c3["v1_id"], c3["ch1_id"]),
        )
        c3["conn"].commit()
        _insert_draft_scene(c3["conn"], chapter_id=c3["ch1_id"], chapter_version_id=c3["v1_id"], scene_index=1, present_character_ids=[c3["lan_id"]])
        _insert_draft_scene(c3["conn"], chapter_id=c3["ch1_id"], chapter_version_id=c3["v1_id"], scene_index=2, present_character_ids=[c3["lan_id"]])
        p3 = build_draft_prompt(c3["conn"], c3["ch2_id"], c3["outline"], c3["preset"])
        assert "CHƯƠNG TRƯỚC\nĐoạn đầu liền mạch.\nĐoạn sau vẫn có Lan." in p3
    finally:
        c3["conn"].close()

    # Ca 5: Chưa ghi biên niên (third_limited) -> không có khối CHƯƠNG TRƯỚC
    c5 = _setup_case("unsummarized", "Chữ chương một chưa tóm tắt.")
    try:
        p5 = build_draft_prompt(c5["conn"], c5["ch2_id"], c5["outline"], c5["preset"])
        assert "\n\nCHƯƠNG TRƯỚC\n" not in p5
        assert "Chữ chương một chưa tóm tắt." not in p5
    finally:
        c5["conn"].close()

    # Ca 6: Số đoạn lệch số cảnh (2 cảnh DB, Lan vắng cảnh 2, nhưng nội dung không có ***) -> không có khối
    c6 = _setup_case("segment_mismatch", "Chương chỉ có một đoạn duy nhất dù có hai cảnh.")
    try:
        c6["conn"].execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (c6["v1_id"], c6["ch1_id"]),
        )
        c6["conn"].commit()
        _insert_draft_scene(c6["conn"], chapter_id=c6["ch1_id"], chapter_version_id=c6["v1_id"], scene_index=1, present_character_ids=[c6["lan_id"]])
        _insert_draft_scene(c6["conn"], chapter_id=c6["ch1_id"], chapter_version_id=c6["v1_id"], scene_index=2, present_character_ids=[c6["khoa_id"]])
        p6 = build_draft_prompt(c6["conn"], c6["ch2_id"], c6["outline"], c6["preset"])
        assert "\n\nCHƯƠNG TRƯỚC\n" not in p6
        assert "Chương chỉ có một đoạn duy nhất" not in p6
    finally:
        c6["conn"].close()

    # Ca 7: Bản đang dùng khác bản đã ghi biên niên khi vắng một cảnh -> không có khối
    c7 = _setup_case("stale_summary", "Cảnh 1 mới.\n\n***\n\nCảnh 2 mới.")
    try:
        _insert_draft_scene(c7["conn"], chapter_id=c7["ch1_id"], chapter_version_id=c7["v1_id"], scene_index=1, present_character_ids=[c7["lan_id"]])
        _insert_draft_scene(c7["conn"], chapter_id=c7["ch1_id"], chapter_version_id=c7["v1_id"], scene_index=2, present_character_ids=[c7["khoa_id"]])
        # Lưu phiên bản mới cho ch1 nhưng vẫn giữ summarized_chapter_version_id trỏ v1_id
        save_chapter_content(c7["conn"], c7["ch1_id"], "Cảnh 1 sửa.\n\n***\n\nCảnh 2 sửa.", source="manual")
        c7["conn"].execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (c7["v1_id"], c7["ch1_id"]),
        )
        c7["conn"].commit()
        p7 = build_draft_prompt(c7["conn"], c7["ch2_id"], c7["outline"], c7["preset"])
        assert "\n\nCHƯƠNG TRƯỚC\n" not in p7
        assert "Cảnh 1 sửa." not in p7
    finally:
        c7["conn"].close()

    # Ca 8: Chương đầu sách (number=1) -> không có khối CHƯƠNG TRƯỚC
    c8 = _setup_case("first_chapter", "Không dùng")
    try:
        p8 = build_draft_prompt(c8["conn"], c8["ch1_id"], c8["outline"], c8["preset"])
        assert "\n\nCHƯƠNG TRƯỚC\n" not in p8
    finally:
        c8["conn"].close()


def test_p9_i_build_draft_prompt_order_beat_kinds_no_ids_and_small_budget(tmp_path: Path):
    """P9.i: Thứ tự 10 khối, nhãn loại nhịp, sạch mọi mã [CESGT]-\\d+, trần nhỏ bỏ lore vẫn trả prompt."""
    env = _seed_book_and_two_chapters(tmp_path, "p9_i.db")
    conn = env["conn"]
    try:
        book_id = int(env["book_id"])
        ch1_id = int(env["chapter_one"]["id"])
        ch2_id = int(env["chapter_two"]["id"])
        lan_id = int(env["char_lan"]["id"])
        khoa_id = int(env["char_khoa"]["id"])
        thread_id = int(env["thread_main"]["id"])

        # Chương 1 có nội dung chứa đủ loại mã ID và dòng trống
        v1 = save_chapter_content(
            conn,
            ch1_id,
            f"C-{lan_id} Lan gặp C-{khoa_id} tại E-3 S-4 G-6 T-{thread_id}.\n\nDòng trống được giữ nguyên.",
            source="manual",
        )
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (int(v1["id"]), ch1_id),
        )
        conn.commit()
        _insert_draft_scene(
            conn,
            chapter_id=ch1_id,
            chapter_version_id=int(v1["id"]),
            scene_index=1,
            present_character_ids=[lan_id, khoa_id],
        )

        # Sự kiện chứa mã ID trong content (vào callbacks + background)
        _insert_draft_story_event(
            conn,
            book_id=book_id,
            chapter_id=ch1_id,
            chapter_version_id=int(v1["id"]),
            content=f"C-{lan_id} Lan và C-{khoa_id} nhắc E-9 S-3 G-4 T-{thread_id}.",
            character_ids=[lan_id, khoa_id],
            importance=3,
            pinned=1,
        )

        update_setting_profile(conn, book_id, {"world_rule_mode": "mundane_realistic"})
        create_fixed_fact(conn, book_id, f"C-{lan_id} giữ bí mật S-2 T-{thread_id}", author_only=0)
        create_lore_entry(
            conn,
            book_id,
            {"title": "Địa điểm đầu", "content": "Chi tiết ngắn", "always_include": 1, "author_only": 0},
        )
        create_lore_entry(
            conn,
            book_id,
            {"title": "Địa điểm cuối", "content": f"Rất dài {'a' * 1500}", "always_include": 1, "author_only": 0},
        )

        outline = _make_sample_outline(f"C-{lan_id}", f"C-{khoa_id}", f"T-{thread_id}")
        outline["scenes"][0]["purpose"] = f"C-{lan_id} hỏi E-2 S-8 G-5 T-{thread_id}"
        outline["scenes"][0]["beats"][0]["kind"] = "life"
        outline["scenes"][0]["beats"][0]["setup"] = f"C-{khoa_id} rót trà bên E-7 S-1 G-2 T-{thread_id}"
        outline["scenes"][0]["beats"][1]["kind"] = "character"
        outline["scenes"][0]["beats"][2]["kind"] = "plot"
        outline["scenes"][0]["beats"][3].pop("kind", None)

        preset_large = update_preset(
            conn,
            book_id,
            {"style_note": "Mạch chậm.", "context_budget_chars": {"draft": 90000}},
        )["effective_preset"]
        prompt_full = build_draft_prompt(conn, ch2_id, outline, preset_large)

        # Kiểm tra đúng thứ tự 10 khối mới (nhóm book trước nhóm chapter/call)
        markers = [
            "Bạn là người viết tiểu thuyết tiếng Việt.",
            "## Câu dặn bối cảnh",
            "## Văn phong của truyện",
            "## Sự thật cố định (không được làm trái)",
            "## Sổ thiết lập",
            "CÁCH VIẾT",
            "\n\nCHƯƠNG TRƯỚC\n",
            "BẢN GIAO",
            "DÀN Ý CHƯƠNG 2",
            "Viết chương 2, một chương giữa truyện; truyện còn tiếp sau chương này. Chỉ trả về nội dung chương.",
        ]
        positions = [prompt_full.index(m) for m in markers]
        assert positions == sorted(positions)
        assert prompt_full.endswith(
            "Viết chương 2, một chương giữa truyện; truyện còn tiếp sau chương này. Chỉ trả về nội dung chương."
        )

        # Loại nhịp ở dàn ý
        assert "  Nhịp 1 (đời thường): Khoa rót trà bên" in prompt_full
        assert "  Nhịp 2 (nhân vật):" in prompt_full
        assert "  Nhịp 3 (cốt truyện):" in prompt_full
        assert "  Nhịp 4 (cốt truyện):" in prompt_full

        # Sạch mọi mã [CESGT]-<id>, không lặp tên "Lan Lan", giữ dòng trống trong CHƯƠNG TRƯỚC
        assert _ALL_ENTITY_ID_PATTERN.search(prompt_full) is None
        assert "Lan Lan" not in prompt_full
        assert "CHƯƠNG TRƯỚC\nLan gặp Khoa tại.\n\nDòng trống được giữ nguyên." in prompt_full
        assert "Lan hỏi" in prompt_full
        assert "Lan và Khoa nhắc (có mặt: Lan, Khoa)" in prompt_full

        # Trần nhỏ -> bỏ Sổ thiết lập từ cuối, vẫn trả prompt dài hơn trần
        preset_tiny = {
            **preset_large,
            "context_budget_chars": {**preset_large["context_budget_chars"], "draft": 200},
        }
        prompt_tiny = build_draft_prompt(conn, ch2_id, outline, preset_tiny)
        assert len(prompt_tiny) > 200
        assert "Địa điểm đầu" not in prompt_tiny
        assert "Địa điểm cuối" not in prompt_tiny
        assert "\n\nCHƯƠNG TRƯỚC\n" in prompt_tiny
    finally:
        conn.close()


def test_p9_j_draft_step_updates_last_used_preview_readonly_and_over_budget(tmp_path: Path):
    """P9.j: Bước draft cập nhật last_used_chapter_number, xem trước không ghi DB, input_json sạch mã, over_budget khi vượt trần."""
    # Phần 1: Đủ ngân sách -> cập nhật last_used cho quy tắc + callbacks đã chọn; giữ nguyên phần còn lại
    db_ok = tmp_path / "p9_j_ok.db"
    conn = open_database(db_ok)
    try:
        book_id = int(create_book(conn, "Sách j1")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        khoa = create_character(conn, book_id, {"name": "Khoa"})
        lan_id = int(lan["id"])
        khoa_id = int(khoa["id"])
        thread = create_plot_thread(conn, book_id, {"title": "Tuyến chính", "content": "Theo dõi", "status": "active"})
        t_id = int(thread["id"])

        ch1 = create_chapter(conn, book_id, "Ch 1", number=1)
        ch2 = create_chapter(conn, book_id, "Ch 2", number=2)
        ch3 = create_chapter(conn, book_id, "Ch 3", number=3)
        v1 = save_chapter_content(conn, int(ch1["id"]), "Lan chờ Khoa.", source="manual")
        save_chapter_content(conn, int(ch2["id"]), "Chương 2 có chữ.", source="manual")
        conn.execute(
            "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
            (int(v1["id"]), int(ch1["id"])),
        )
        conn.commit()
        _insert_draft_scene(
            conn,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(v1["id"]),
            scene_index=1,
            present_character_ids=[lan_id, khoa_id],
        )

        ev_cb = _insert_draft_story_event(
            conn,
            book_id=book_id,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(v1["id"]),
            content=f"C-{lan_id} và C-{khoa_id} từng ký giấy E-5",
            character_ids=[lan_id, khoa_id],
            importance=3,
            pinned=1,
            last_used_chapter_number=None,
        )
        ev_bg_only = _insert_draft_story_event(
            conn,
            book_id=book_id,
            chapter_id=int(ch1["id"]),
            chapter_version_id=int(v1["id"]),
            content="Việc chỉ mình Lan làm",
            character_ids=[lan_id],
            importance=3,
            pinned=1,
            last_used_chapter_number=1,
        )

        update_setting_profile(conn, book_id, {"narrative_pov": "third_limited", "pov_character_id": lan_id})
        preset = update_preset(
            conn,
            book_id,
            {
                "context_budget_chars": {"draft": 90000},
                "candidate_caps": {"recent_chapters": 1},
            },
        )["effective_preset"]
        outline = _make_sample_outline(f"C-{lan_id}", f"C-{khoa_id}", f"T-{t_id}")

        # Xem trước bằng build_draft_prompt -> KHÔNG được đổi last_used_chapter_number
        preview_prompt = build_draft_prompt(conn, int(ch3["id"]), outline, preset)
        assert _ALL_ENTITY_ID_PATTERN.search(preview_prompt) is None

        def _get_ev_used(eid: int) -> int | None:
            row = conn.execute("SELECT last_used_chapter_number FROM story_event WHERE id = ?", (eid,)).fetchone()
            return row["last_used_chapter_number"]

        assert _get_ev_used(ev_cb) is None
        assert _get_ev_used(ev_bg_only) == 1

        # Chạy bước viết với transport giả -> dừng ở summarizing sau khi đã commit bước draft
        transport, _ = _make_queued_sse_transport(
            [
                {"content": json.dumps(outline, ensure_ascii=False)},
                {"content": "Bản thảo chương ba đã hoàn tất.", "finish_reason": "stop"},
            ]
        )
        _approve_with_transport(conn, int(ch3["id"]), outline, transport)

        assert _get_ev_used(ev_cb) == 3
        assert _get_ev_used(ev_bg_only) == 1

        draft_steps = [s for s in list_writing_steps(conn, chapter_id=int(ch3["id"])) if s["role"] == "draft"]
        assert len(draft_steps) == 1
        step_detail = get_writing_step(conn, int(draft_steps[0]["id"]))
        assert step_detail is not None
        assert _ALL_ENTITY_ID_PATTERN.search(json.dumps(step_detail["input_json"], ensure_ascii=False)) is None
        gates_ok = draft_steps[0]["gate_results_json"]
        assert len(gates_ok) == 1
        assert "over_budget" not in gates_ok[0]
    finally:
        conn.close()

    # Phần 2: Trần nhỏ -> gate_results có over_budget=True
    db_over = tmp_path / "p9_j_over.db"
    conn2 = open_database(db_over)
    try:
        b2 = int(create_book(conn2, "Sách j2")["id"])
        lan2 = int(create_character(conn2, b2, {"name": "Lan"})["id"])
        khoa2 = int(create_character(conn2, b2, {"name": "Khoa"})["id"])
        t2 = int(create_plot_thread(conn2, b2, {"title": "Tuyến", "content": "Nội dung", "status": "active"})["id"])
        ch_a = create_chapter(conn2, b2, "Ch 1", number=1)
        update_setting_profile(conn2, b2, {"narrative_pov": "third_limited", "pov_character_id": lan2})
        update_preset(conn2, b2, {"context_budget_chars": {"draft": 1000}})
        outline2 = _make_sample_outline(f"C-{lan2}", f"C-{khoa2}", f"T-{t2}")
        transport2, _ = _make_queued_sse_transport(
            [
                {"content": json.dumps(outline2, ensure_ascii=False)},
                {"content": "Nội dung vượt trần.", "finish_reason": "stop"},
            ]
        )
        _approve_with_transport(conn2, int(ch_a["id"]), outline2, transport2)
        draft_steps_2 = [s for s in list_writing_steps(conn2, chapter_id=int(ch_a["id"])) if s["role"] == "draft"]
        assert len(draft_steps_2) == 1
        gates_over = draft_steps_2[0]["gate_results_json"]
        assert len(gates_over) == 1
        assert gates_over[0]["over_budget"] is True
    finally:
        conn2.close()
