"""Bộ kiểm thử cho người nói từng câu thoại: đánh số thoại, S5, dialogue_speaker, API và migration 023."""

import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.main import create_app
from app.pipeline import (
    apply_summary,
    build_summarize_prompt,
    check_summary,
    list_writing_steps,
    load_prompt_file,
    run_summarize,
)
from app.pipeline.summarize import _number_dialogues, _strip_dialogue_marks
from app.preset import get_effective_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    get_chapter_version,
    open_database,
    purge_chapter,
    save_chapter_content,
)
from app.style_check import split_text_parts
from app.world import (
    create_character,
    delete_character,
    list_characters,
    list_dialogue_speakers,
    list_story_events,
    purge_character,
    set_dialogue_speaker,
)

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 10,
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
            "api_key": "sk-mock-secret",
            "models": ["model-chinh"],
        }
    ],
    "model": [
        {
            "name": "model-chinh",
            "provider": "mock",
            "id": "mock-model-id",
            "max_output_tokens": 4096,
        }
    ],
}

_SAMPLE_CHAPTER_10 = (
    "Lan bước vào hiên nhà dưới ánh đèn dầu. "
    "Lan nói: “Đi thôi, trời sắp mưa rồi.” Rồi quay đi.\n"
    'Minh đáp: "Chờ chút, tôi lấy áo tơi đã."\n'
    "Lan nhìn ra ngoài sân:\n"
    "“Cơn gió này mạnh lắm.\n"
    "“Nếu đi trễ thì đò cuối sẽ nhổ neo mất.”\n"
    'Minh khẽ thở dài: "Vậy để tôi khóa cửa trước."\n'
    "*Liệu có kịp chuyến đò đêm nay không đây?*\n"
    "***\n"
    "Ngoài bến đò, ông lái đang thu dây neo.\n"
    "“Hai cô cậu đi sang bên kia sông à?”\n"
    'Lan gật đầu: "Vâng, bác cho chúng cháu qua với."\n'
    "“Lên nhanh kẻo nước dâng.”\n"
    'Minh bước xuống mạn thuyền: "Cảm ơn bác nhiều."\n'
    "“Ngồi vững vào nhé.”"
)


def _make_chapter_summary_text() -> str:
    base = "Lan và Minh thu xếp rời nhà trong cơn mưa đêm rồi kịp xuống đò qua sông nhờ ông lái chờ."
    return ((base + " ") * 6).strip()[:460]


def _make_summary_payload(
    char_lan: str,
    char_minh: str,
    *,
    speakers: list[Any] | Any = None,
    include_speakers: bool = True,
    quote_one: str = "Lan bước vào hiên nhà dưới ánh đèn dầu.",
    quote_two: str = "Lan nói: “Đi thôi, trời sắp mưa rồi.” Rồi quay đi.",
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Hiên nhà",
                "time_of_day": "evening",
                "time_expr": {
                    "text": "đêm",
                    "anchor": "previous_scene",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": [
                    {"character": char_lan, "mode": "active"},
                    {"character": char_minh, "mode": "active"},
                ],
                "summary": "Lan giục Minh ra bến đò trước khi mưa lớn.",
            },
            {
                "scene_index": 2,
                "location": "Bến đò",
                "time_of_day": "night",
                "time_expr": {
                    "text": "",
                    "anchor": "previous_scene",
                    "offset_days": 0,
                    "certainty": "exact",
                },
                "present": [
                    {"character": char_lan, "mode": "active"},
                    {"character": char_minh, "mode": "active"},
                ],
                "summary": "Hai người xuống đò qua sông.",
            },
        ],
        "events": [
            {
                "scene_index": 1,
                "content": "Lan giục Minh rời nhà sớm trước cơn mưa.",
                "participants": [char_lan, char_minh],
                "kind": "talk",
                "quote": quote_one,
            },
            {
                "scene_index": 1,
                "content": "Lan nhắc chuyện chuyến đò cuối.",
                "participants": [char_lan, char_minh],
                "kind": "talk",
                "quote": quote_two,
            },
            {
                "scene_index": 2,
                "content": "Minh bước xuống thuyền và cảm ơn ông lái đò.",
                "participants": [char_minh],
                "kind": "action",
                "quote": 'Minh bước xuống mạn thuyền: "Cảm ơn bác nhiều."',
            },
            {
                "scene_index": 2,
                "content": "Ông lái đò dặn hai người ngồi vững.",
                "participants": [char_lan, char_minh],
                "kind": "talk",
                "quote": "“Ngồi vững vào nhé.”",
            },
        ],
        "chapter_summary": _make_chapter_summary_text(),
        "one_line": "Lan và Minh ra bến đò kịp chuyến cuối trong đêm mưa.",
        "new_names": [],
        "ends_at": {
            "location": "Bến đò",
            "hanging": "Con đò bắt đầu rời bến giữa màn mưa.",
        },
    }
    if include_speakers:
        payload["speakers"] = speakers if speakers is not None else []
    return payload


def _make_queued_transport(
    replies: list[dict[str, Any]],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queue = list(replies)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        if not queue:
            raise httpx.ConnectError("Hết câu trả lời giả.", request=request)
        item = queue.pop(0)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": item["content"]},
                        "finish_reason": item.get("finish_reason", "stop"),
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 80},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _seed_book(tmp_path: Path, db_name: str = "speaker_test.db") -> dict[str, Any]:
    conn = open_database(tmp_path / db_name)
    book = create_book(conn, "Truyện thử người nói")
    lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
    minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
    ch = create_chapter(conn, book["id"], "Đêm ra bến đò")
    ver = save_chapter_content(conn, ch["id"], _SAMPLE_CHAPTER_10)
    return {
        "conn": conn,
        "book": book,
        "lan": lan,
        "minh": minh,
        "chapter": ch,
        "version": ver,
    }


def _make_auth_client(tmp_path: Path) -> TestClient:
    client = TestClient(
        create_app(
            tmp_path / "novelapp.db",
            config_path=tmp_path / "config.toml",
        )
    )
    res = client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"})
    assert res.status_code == 204
    return client


def test_a_number_dialogues_and_summarize_prompt_keeps_db_clean(tmp_path: Path):
    """(a) _number_dialogues đặt đúng 10 số ⟦1⟧…⟦10⟧ ngay trước ngoặc mở, DB không đổi."""
    parts = split_text_parts(_SAMPLE_CHAPTER_10)
    dialogues = [p for p in parts if p["text_part"] == "dialogue"]
    assert len(dialogues) == 10

    numbered = _number_dialogues(_SAMPLE_CHAPTER_10)
    for idx in range(1, 11):
        marker = f"⟦{idx}⟧"
        assert marker in numbered
        pos = numbered.index(marker)
        assert numbered[pos + len(marker)] in ("“", '"')
    assert "⟦11⟧" not in numbered
    assert "⟦1⟧*Liệu" not in numbered
    assert "*Liệu có kịp chuyến đò đêm nay không đây?*" in numbered
    assert "\n***\n" in numbered
    assert _strip_dialogue_marks(numbered) == _SAMPLE_CHAPTER_10

    env = _seed_book(tmp_path, "case_a.db")
    conn = env["conn"]
    try:
        preset = get_effective_preset(conn, env["book"]["id"])
        prompt = build_summarize_prompt(conn, env["chapter"]["id"], preset)
        assert "Lan nói: ⟦1⟧“Đi thôi, trời sắp mưa rồi.”" in prompt
        assert 'Minh bước xuống mạn thuyền: ⟦9⟧"Cảm ơn bác nhiều."' in prompt
        assert "⟦10⟧“Ngồi vững vào nhé.”" in prompt

        stored_ver = get_chapter_version(conn, env["version"]["id"])
        assert stored_ver is not None
        assert stored_ver["content"] == _SAMPLE_CHAPTER_10
        assert "⟦1⟧" not in stored_ver["content"]
    finally:
        conn.close()


def test_b_summarize_prompt_version_2_has_speakers_and_marker():
    """(b) load_prompt_file('summarize.md') trả phiên bản 5, có 'speakers' và ⟦12⟧."""
    body, ver = load_prompt_file("summarize.md")
    assert ver == 6
    assert '"speakers"' in body
    assert "⟦12⟧" in body


def test_c_run_summarize_saves_10_ai_dialogue_speakers(tmp_path: Path):
    """(c) run_summarize với 10 người nói đúng lưu đủ 10 hàng source='ai'."""
    env = _seed_book(tmp_path, "case_c.db")
    conn = env["conn"]
    try:
        lan_ref = f"C-{env['lan']['id']}"
        minh_ref = f"C-{env['minh']['id']}"
        speakers_in = [
            {"dialogue_index": 1, "character": lan_ref},
            {"dialogue_index": 2, "character": minh_ref},
            {"dialogue_index": 3, "character": lan_ref},
            {"dialogue_index": 4, "character": lan_ref},
            {"dialogue_index": 5, "character": minh_ref},
            {"dialogue_index": 6, "character": minh_ref},
            {"dialogue_index": 7, "character": lan_ref},
            {"dialogue_index": 8, "character": lan_ref},
            {"dialogue_index": 9, "character": minh_ref},
            {"dialogue_index": 10, "character": minh_ref},
        ]
        summary = _make_summary_payload(lan_ref, minh_ref, speakers=speakers_in)
        transport, recorded = _make_queued_transport(
            [{"content": json.dumps(summary, ensure_ascii=False)}]
        )
        res = run_summarize(
            conn, env["chapter"]["id"], config=_TEST_AI_CONFIG, transport=transport
        )
        assert len(recorded) == 1
        assert res["speaker_count"] == 10

        rows = list_dialogue_speakers(conn, env["version"]["id"])
        assert len(rows) == 10
        assert [r["dialogue_index"] for r in rows] == list(range(1, 11))
        assert all(r["source"] == "ai" for r in rows)
        expected_ids = [
            env["lan"]["id"],
            env["minh"]["id"],
            env["lan"]["id"],
            env["lan"]["id"],
            env["minh"]["id"],
            env["minh"]["id"],
            env["lan"]["id"],
            env["lan"]["id"],
            env["minh"]["id"],
            env["minh"]["id"],
        ]
        assert [r["character_id"] for r in rows] == expected_ids
    finally:
        conn.close()


def test_d_s5_errors_drop_invalid_items_without_retry(tmp_path: Path):
    """(d) S5 cho số 11 bịa, người lạ, trùng số, sai kiểu speakers, và thiếu speakers không lỗi."""
    env = _seed_book(tmp_path, "case_d.db")
    conn = env["conn"]
    try:
        lan_ref = f"C-{env['lan']['id']}"
        minh_ref = f"C-{env['minh']['id']}"

        # 10 câu đúng + câu 11 bịa + người nói lạ ở câu 1 + trùng số 2 + sai khuôn
        bad_speakers = [
            {"dialogue_index": 1, "character": lan_ref},
            {"dialogue_index": 2, "character": minh_ref},
            {"dialogue_index": 3, "character": lan_ref},
            {"dialogue_index": 4, "character": lan_ref},
            {"dialogue_index": 5, "character": minh_ref},
            {"dialogue_index": 6, "character": minh_ref},
            {"dialogue_index": 7, "character": lan_ref},
            {"dialogue_index": 8, "character": lan_ref},
            {"dialogue_index": 9, "character": minh_ref},
            {"dialogue_index": 10, "character": minh_ref},
            {"dialogue_index": 11, "character": lan_ref},
            {"dialogue_index": 1, "character": "Người Lạ"},
            {"dialogue_index": 2, "character": lan_ref},
            {"dialogue_index": True, "character": lan_ref},
        ]
        summary_bad = _make_summary_payload(lan_ref, minh_ref, speakers=bad_speakers)
        transport1, recorded1 = _make_queued_transport(
            [{"content": json.dumps(summary_bad, ensure_ascii=False)}]
        )
        res1 = run_summarize(
            conn, env["chapter"]["id"], config=_TEST_AI_CONFIG, transport=transport1
        )
        # Không gọi lại vì S5
        assert len(recorded1) == 1
        assert res1["speaker_count"] == 10
        rows1 = list_dialogue_speakers(conn, env["version"]["id"])
        assert len(rows1) == 10
        # Câu 2 giữ lần đầu (Minh)
        assert rows1[1]["character_id"] == env["minh"]["id"]

        steps1 = [s for s in list_writing_steps(conn) if s["role"] == "summarize"]
        s5_errs = [e for e in steps1[0]["gate_results_json"][0]["errors"] if e["code"] == "S5"]
        assert len(s5_errs) == 4
        assert any("không có câu thoại số 11" in e["message"] for e in s5_errs)
        assert any("'Người Lạ' không phải nhân vật" in e["message"] for e in s5_errs)
        assert any("câu thoại số 2 bị ghi hai lần" in e["message"] for e in s5_errs)
        assert any("sai khuôn" in e["message"] for e in s5_errs)

        # Xóa checkpoint lần 1 để kiểm kịch bản AI trả speakers sai khuôn ở lần gọi mới (L2)
        conn.execute(
            "DELETE FROM save_checkpoint WHERE chapter_version_id = ? AND step = 'summarize'",
            (env["version"]["id"],),
        )
        conn.commit()
        # speakers là chuỗi -> 0 hàng, một S5, biên niên vẫn lưu xong
        summary_str = _make_summary_payload(lan_ref, minh_ref, speakers="Lan")
        transport2, recorded2 = _make_queued_transport(
            [{"content": json.dumps(summary_str, ensure_ascii=False)}]
        )
        res2 = run_summarize(
            conn, env["chapter"]["id"], config=_TEST_AI_CONFIG, transport=transport2
        )
        assert len(recorded2) == 1
        assert res2["speaker_count"] == 0
        assert res2["scenes"] == 2
        assert list_dialogue_speakers(conn, env["version"]["id"]) == []
        steps2 = [s for s in list_writing_steps(conn) if s["role"] == "summarize"]
        s5_str = [e for e in steps2[0]["gate_results_json"][0]["errors"] if e["code"] == "S5"]
        assert s5_str == [
            {
                "code": "S5",
                "message": "Biên niên: 'speakers' phải là danh sách (bỏ phần người nói).",
            }
        ]

        # Xóa checkpoint lần 2 để kiểm kịch bản AI thiếu khóa speakers (L2)
        conn.execute(
            "DELETE FROM save_checkpoint WHERE chapter_version_id = ? AND step = 'summarize'",
            (env["version"]["id"],),
        )
        conn.commit()
        # Thiếu khóa speakers -> không lỗi, không hàng
        summary_missing = _make_summary_payload(lan_ref, minh_ref, include_speakers=False)
        assert check_summary(summary_missing, _SAMPLE_CHAPTER_10, [lan_ref, minh_ref]) == []
        transport3, _ = _make_queued_transport(
            [{"content": json.dumps(summary_missing, ensure_ascii=False)}]
        )
        res3 = run_summarize(
            conn, env["chapter"]["id"], config=_TEST_AI_CONFIG, transport=transport3
        )
        assert res3["speaker_count"] == 0
        assert list_dialogue_speakers(conn, env["version"]["id"]) == []
    finally:
        conn.close()


def test_e_new_name_person_speaker_resolves_to_new_character_id(tmp_path: Path):
    """(e) Người nói là tên mới trong new_names (person) -> tạo nhân vật mới và trỏ đúng id."""
    env = _seed_book(tmp_path, "case_e.db")
    conn = env["conn"]
    try:
        lan_ref = f"C-{env['lan']['id']}"
        minh_ref = f"C-{env['minh']['id']}"
        summary = _make_summary_payload(
            lan_ref,
            minh_ref,
            speakers=[
                {"dialogue_index": 6, "character": "Ông Lái Đò"},
                {"dialogue_index": 8, "character": "Ông Lái Đò"},
            ],
        )
        summary["new_names"] = [
            {"name": "Ông Lái Đò", "kind": "person", "note": "Người lái đò đêm"},
        ]
        res = apply_summary(conn, env["chapter"]["id"], env["version"]["id"], summary)
        assert len(res["new_characters"]) == 1
        new_cid = res["new_characters"][0]
        assert res["speaker_count"] == 2

        rows = list_dialogue_speakers(conn, env["version"]["id"])
        assert rows == [
            {
                "chapter_version_id": env["version"]["id"],
                "dialogue_index": 6,
                "character_id": new_cid,
                "source": "ai",
            },
            {
                "chapter_version_id": env["version"]["id"],
                "dialogue_index": 8,
                "character_id": new_cid,
                "source": "ai",
            },
        ]
    finally:
        conn.close()


def test_f_quote_with_dialogue_mark_passes_s2_and_strips_on_save(tmp_path: Path):
    """(f) quote có ⟦3⟧ không bị S2 và lưu không có số; quote bịa vẫn S2."""
    env = _seed_book(tmp_path, "case_f.db")
    conn = env["conn"]
    try:
        lan_ref = f"C-{env['lan']['id']}"
        minh_ref = f"C-{env['minh']['id']}"
        marked_quote = "Lan nói: ⟦1⟧“Đi thôi, trời sắp mưa rồi.” Rồi quay đi."
        clean_quote = "Lan nói: “Đi thôi, trời sắp mưa rồi.” Rồi quay đi."
        summary = _make_summary_payload(
            lan_ref,
            minh_ref,
            quote_two=marked_quote,
        )
        assert check_summary(summary, _SAMPLE_CHAPTER_10, [lan_ref, minh_ref]) == []

        res = apply_summary(conn, env["chapter"]["id"], env["version"]["id"], summary)
        assert res["dropped_events"] == 0
        evs = list_story_events(conn, env["book"]["id"])
        quotes = [ev["quote"] for ev in evs]
        assert clean_quote in quotes
        assert all("⟦" not in q and "⟧" not in q for q in quotes)

        # Ca âm: câu trích không có trong chương dù bỏ số -> vẫn S2
        bad_summary = _make_summary_payload(
            lan_ref,
            minh_ref,
            quote_two="⟦3⟧“Câu thoại hoàn toàn không có trong chương.”",
        )
        errs = check_summary(bad_summary, _SAMPLE_CHAPTER_10, [lan_ref, minh_ref])
        assert [e["code"] for e in errs] == ["S2"]
    finally:
        conn.close()


def test_g_manual_speaker_and_manual_null_preserved_across_rerun(tmp_path: Path):
    """(g) Sửa tay (kể cả character_id=None) được giữ khi chạy lại biên niên."""
    env = _seed_book(tmp_path, "case_g.db")
    conn = env["conn"]
    try:
        lan_ref = f"C-{env['lan']['id']}"
        minh_ref = f"C-{env['minh']['id']}"
        speakers_in = [
            {"dialogue_index": i, "character": lan_ref if i % 2 == 1 else minh_ref}
            for i in range(1, 11)
        ]
        summary = _make_summary_payload(lan_ref, minh_ref, speakers=speakers_in)

        transport1, _ = _make_queued_transport(
            [{"content": json.dumps(summary, ensure_ascii=False)}]
        )
        run_summarize(conn, env["chapter"]["id"], config=_TEST_AI_CONFIG, transport=transport1)

        # Tác giả đổi câu 4 sang Lan (ban đầu là Minh) và đặt câu 5 về None ("không rõ")
        edited_4 = set_dialogue_speaker(conn, env["version"]["id"], 4, env["lan"]["id"])
        assert edited_4["source"] == "manual"
        assert edited_4["character_id"] == env["lan"]["id"]

        edited_5 = set_dialogue_speaker(conn, env["version"]["id"], 5, None)
        assert edited_5["source"] == "manual"
        assert edited_5["character_id"] is None

        # Chạy lại biên niên với cùng trả lời AI
        transport2, _ = _make_queued_transport(
            [{"content": json.dumps(summary, ensure_ascii=False)}]
        )
        res2 = run_summarize(
            conn, env["chapter"]["id"], config=_TEST_AI_CONFIG, transport=transport2
        )
        # Chỉ 8 câu ai được ghi mới; 2 câu manual giữ nguyên
        assert res2["speaker_count"] == 8

        rows = list_dialogue_speakers(conn, env["version"]["id"])
        assert len(rows) == 10
        by_idx = {r["dialogue_index"]: r for r in rows}
        assert by_idx[4] == {
            "chapter_version_id": env["version"]["id"],
            "dialogue_index": 4,
            "character_id": env["lan"]["id"],
            "source": "manual",
        }
        assert by_idx[5] == {
            "chapter_version_id": env["version"]["id"],
            "dialogue_index": 5,
            "character_id": None,
            "source": "manual",
        }
        for idx in (1, 2, 3, 6, 7, 8, 9, 10):
            assert by_idx[idx]["source"] == "ai"
    finally:
        conn.close()


def test_h_dialogue_speakers_scoped_per_chapter_version(tmp_path: Path):
    """(h) Phiên bản 2 có hàng riêng; hàng của phiên bản 1 không bị ảnh hưởng."""
    env = _seed_book(tmp_path, "case_h.db")
    conn = env["conn"]
    try:
        v1 = env["version"]
        set_dialogue_speaker(conn, v1["id"], 1, env["lan"]["id"])

        v2_text = "Minh hỏi: “Ai ngoài cửa vậy?”\nLan đáp: “Là em đây.”"
        v2 = save_chapter_content(conn, env["chapter"]["id"], v2_text)
        set_dialogue_speaker(conn, v2["id"], 1, env["minh"]["id"])
        set_dialogue_speaker(conn, v2["id"], 2, env["lan"]["id"])

        assert list_dialogue_speakers(conn, v1["id"]) == [
            {
                "chapter_version_id": v1["id"],
                "dialogue_index": 1,
                "character_id": env["lan"]["id"],
                "source": "manual",
            }
        ]
        assert list_dialogue_speakers(conn, v2["id"]) == [
            {
                "chapter_version_id": v2["id"],
                "dialogue_index": 1,
                "character_id": env["minh"]["id"],
                "source": "manual",
            },
            {
                "chapter_version_id": v2["id"],
                "dialogue_index": 2,
                "character_id": env["lan"]["id"],
                "source": "manual",
            },
        ]
    finally:
        conn.close()


def test_i_set_dialogue_speaker_validation_errors(tmp_path: Path):
    """(i) set_dialogue_speaker báo ValueError cho số câu 0 / N+1 / nhân vật sách khác hoặc đã xóa; LookupError khi thiếu phiên bản."""
    env = _seed_book(tmp_path, "case_i.db")
    conn = env["conn"]
    try:
        other_book = create_book(conn, "Sách khác")
        other_char = create_character(conn, other_book["id"], {"name": "Khách"})
        deleted_char = create_character(conn, env["book"]["id"], {"name": "Người Đã Xóa"})
        delete_character(conn, deleted_char["id"])

        with pytest.raises(ValueError, match="Không có câu thoại số 0 trong phiên bản này."):
            set_dialogue_speaker(conn, env["version"]["id"], 0, env["lan"]["id"])

        with pytest.raises(ValueError, match="Không có câu thoại số 11 trong phiên bản này."):
            set_dialogue_speaker(conn, env["version"]["id"], 11, env["lan"]["id"])

        with pytest.raises(ValueError, match="Nhân vật không thuộc sách này."):
            set_dialogue_speaker(conn, env["version"]["id"], 1, other_char["id"])

        with pytest.raises(ValueError, match="Nhân vật không thuộc sách này."):
            set_dialogue_speaker(conn, env["version"]["id"], 1, deleted_char["id"])

        with pytest.raises(LookupError):
            set_dialogue_speaker(conn, 999999, 1, env["lan"]["id"])

        with pytest.raises(LookupError):
            list_dialogue_speakers(conn, 999999)
    finally:
        conn.close()


def test_j_api_dialogue_speakers_get_and_put(tmp_path: Path):
    """(j) API GET 200 đúng thứ tự, PUT 200 ghi manual, 400 số câu/thân sai, 404 phiên bản lạ."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách API"}).json()["id"]
    lan_id = client.post(f"/api/books/{book_id}/characters", json={"name": "Lan"}).json()["id"]
    minh_id = client.post(f"/api/books/{book_id}/characters", json={"name": "Minh"}).json()["id"]
    ch_id = client.post(f"/api/books/{book_id}/chapters", json={"title": "Ch1"}).json()["id"]
    ver_id = client.post(
        f"/api/chapters/{ch_id}/chapter_versions",
        json={"content": 'Lan nói: “Chào.”\nMinh đáp: "Chào."'},
    ).json()["id"]

    res_empty = client.get(f"/api/chapter_versions/{ver_id}/dialogue_speakers")
    assert res_empty.status_code == 200
    assert res_empty.json() == []

    res_put_2 = client.put(
        f"/api/chapter_versions/{ver_id}/dialogue_speakers/2",
        json={"character_id": minh_id},
    )
    assert res_put_2.status_code == 200
    assert res_put_2.json() == {
        "chapter_version_id": ver_id,
        "dialogue_index": 2,
        "character_id": minh_id,
        "source": "manual",
    }

    res_put_1 = client.put(
        f"/api/chapter_versions/{ver_id}/dialogue_speakers/1",
        json={"character_id": lan_id},
    )
    assert res_put_1.status_code == 200

    res_get = client.get(f"/api/chapter_versions/{ver_id}/dialogue_speakers")
    assert res_get.status_code == 200
    assert [item["dialogue_index"] for item in res_get.json()] == [1, 2]

    res_put_null = client.put(
        f"/api/chapter_versions/{ver_id}/dialogue_speakers/1",
        json={"character_id": None},
    )
    assert res_put_null.status_code == 200
    assert res_put_null.json()["character_id"] is None
    assert res_put_null.json()["source"] == "manual"

    # Lỗi 400 / 404
    assert client.get("/api/chapter_versions/999999/dialogue_speakers").status_code == 404
    assert (
        client.put(
            "/api/chapter_versions/999999/dialogue_speakers/1",
            json={"character_id": lan_id},
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/api/chapter_versions/{ver_id}/dialogue_speakers/3",
            json={"character_id": lan_id},
        ).status_code
        == 400
    )
    assert (
        client.put(
            f"/api/chapter_versions/{ver_id}/dialogue_speakers/1",
            json={"character_id": "a"},
        ).status_code
        == 400
    )
    assert (
        client.put(
            f"/api/chapter_versions/{ver_id}/dialogue_speakers/1",
            json={},
        ).status_code
        == 400
    )
    assert (
        client.put(
            f"/api/chapter_versions/{ver_id}/dialogue_speakers/1",
            json={"character_id": lan_id, "extra": 1},
        ).status_code
        == 400
    )
    assert (
        client.put(
            f"/api/chapter_versions/{ver_id}/dialogue_speakers/1",
            json={"character_id": True},
        ).status_code
        == 400
    )


def test_k_cascade_delete_on_purge_chapter_and_purge_character(tmp_path: Path):
    """(k) Xóa hẳn chương mất mọi hàng của các phiên bản chương đó; xóa hẳn nhân vật chỉ mất hàng trỏ người đó."""
    env = _seed_book(tmp_path, "case_k.db")
    conn = env["conn"]
    try:
        v1 = env["version"]
        v2 = save_chapter_content(conn, env["chapter"]["id"], 'Lan nói: “A.”\nMinh nói: “B.”')
        set_dialogue_speaker(conn, v1["id"], 1, env["lan"]["id"])
        set_dialogue_speaker(conn, v1["id"], 2, env["minh"]["id"])
        set_dialogue_speaker(conn, v2["id"], 1, env["lan"]["id"])
        set_dialogue_speaker(conn, v2["id"], 2, env["minh"]["id"])

        # Xóa hẳn Minh -> hàng trỏ Minh mất, hàng trỏ Lan còn
        delete_character(conn, env["minh"]["id"])
        purge_character(conn, env["minh"]["id"])
        assert [r["character_id"] for r in list_dialogue_speakers(conn, v1["id"])] == [env["lan"]["id"]]
        assert [r["character_id"] for r in list_dialogue_speakers(conn, v2["id"])] == [env["lan"]["id"]]

        # Xóa hẳn chương -> mọi hàng của các phiên bản chương đó mất
        purge_chapter(conn, env["chapter"]["id"])
        assert conn.execute("SELECT COUNT(*) FROM dialogue_speaker").fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_l_migration_v22_to_v23_creates_dialogue_speaker_table(tmp_path: Path):
    """(l) DB đang ở user_version 22 mở lên 24 không lỗi, có bảng dialogue_speaker và đúng ràng buộc."""
    migs_v22 = tmp_path / "migs_v22"
    migs_v22.mkdir()
    src_migs = Path(__file__).resolve().parent.parent / "app" / "storage" / "migrations"
    for mig in sorted(src_migs.glob("*.sql")):
        ver_num = int(mig.name.split("_", 1)[0])
        if ver_num <= 22:
            (migs_v22 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v22.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys = ON;")
    schema_sql = (
        Path(__file__).resolve().parent.parent / "app" / "storage" / "schema.sql"
    ).read_text(encoding="utf-8")
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_v22) == 22
    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v22', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_lan = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Lan', '[]', '', 'standard', '', 0, 'support', '{}')",
        (book["id"],),
    )
    lan = {"id": int(cur_lan.lastrowid)}
    cur_ch = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Ch1', 0)",
        (book["id"],),
    )
    ch = {"id": int(cur_ch.lastrowid)}
    raw.commit()
    ver = save_chapter_content(raw, ch["id"], "Lan nói: “Chào.”")
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        cols = [r[1] for r in conn.execute("PRAGMA table_info(dialogue_speaker)").fetchall()]
        assert cols == ["chapter_version_id", "dialogue_index", "character_id", "source"]

        # Ràng buộc CHECK: character_id NULL với source='ai' phải bị chặn
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO dialogue_speaker (chapter_version_id, dialogue_index, character_id, source) "
                "VALUES (?, 1, NULL, 'ai')",
                (ver["id"],),
            )

        # Với manual và character_id hợp lệ thì lưu được
        row = set_dialogue_speaker(conn, ver["id"], 1, lan["id"])
        assert row["source"] == "manual"
        assert [c["id"] for c in list_characters(conn, book["id"])] == [lan["id"]]
    finally:
        conn.close()


def test_m_export_unchanged_after_speaker_and_color_changes(tmp_path: Path):
    """(m) Xuất TXT và MD giống từng byte trước và sau khi gắn người nói; TXT không có mã màu hay ⟦."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách xuất màu"}).json()["id"]
    lan_id = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Lan", "dialogue_color_slot": 1},
    ).json()["id"]
    minh_id = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Minh", "dialogue_color_hue": 210},
    ).json()["id"]
    ch_id = client.post(
        f"/api/books/{book_id}/chapters",
        json={"title": "Chương một"},
    ).json()["id"]
    content = 'Lan nói: “Chào buổi sáng.”\nMinh đáp: "Hôm nay trời đẹp."\n“Đi thôi!”'
    ver_id = client.post(
        f"/api/chapters/{ch_id}/chapter_versions",
        json={"content": content},
    ).json()["id"]

    txt_before = client.get(f"/api/chapters/{ch_id}/export?export_format=txt")
    md_before = client.get(f"/api/chapters/{ch_id}/export?export_format=md")
    assert txt_before.status_code == 200
    assert md_before.status_code == 200

    assert client.put(
        f"/api/chapter_versions/{ver_id}/dialogue_speakers/1",
        json={"character_id": lan_id},
    ).status_code == 200
    assert client.put(
        f"/api/chapter_versions/{ver_id}/dialogue_speakers/2",
        json={"character_id": minh_id},
    ).status_code == 200
    assert client.put(
        f"/api/chapter_versions/{ver_id}/dialogue_speakers/3",
        json={"character_id": None},
    ).status_code == 200

    txt_after = client.get(f"/api/chapters/{ch_id}/export?export_format=txt")
    md_after = client.get(f"/api/chapters/{ch_id}/export?export_format=md")
    assert txt_after.status_code == 200
    assert md_after.status_code == 200
    assert txt_after.content == txt_before.content
    assert md_after.content == md_before.content

    txt_text = txt_after.content.decode("utf-8")
    assert re.search(r"#[0-9a-fA-F]{3,8}\b", txt_text) is None
    assert "⟦" not in txt_text


def test_n_text_parts_unchanged_after_speaker_and_color_changes(tmp_path: Path):
    """(n) GET /api/chapters/{id}/text_parts giống hệt trước và sau khi gắn người nói và màu."""
    client = _make_auth_client(tmp_path)
    book_id = client.post("/api/books", json={"title": "Sách tách phần"}).json()["id"]
    lan_id = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Lan"},
    ).json()["id"]
    minh_id = client.post(
        f"/api/books/{book_id}/characters",
        json={"name": "Minh"},
    ).json()["id"]
    ch_id = client.post(
        f"/api/books/{book_id}/chapters",
        json={"title": "Chương tách phần"},
    ).json()["id"]
    content = 'Lan nói: “Một.”\nMinh nói: “Hai.”\n“Ba.”'
    ver_id = client.post(
        f"/api/chapters/{ch_id}/chapter_versions",
        json={"content": content},
    ).json()["id"]

    parts_before_res = client.get(f"/api/chapters/{ch_id}/text_parts")
    assert parts_before_res.status_code == 200
    parts_before = parts_before_res.json()

    assert client.put(
        f"/api/characters/{lan_id}",
        json={"dialogue_color_slot": 2},
    ).status_code == 200
    assert client.put(
        f"/api/characters/{minh_id}",
        json={"dialogue_color_hue": 140},
    ).status_code == 200
    assert client.put(
        f"/api/chapter_versions/{ver_id}/dialogue_speakers/1",
        json={"character_id": lan_id},
    ).status_code == 200
    assert client.put(
        f"/api/chapter_versions/{ver_id}/dialogue_speakers/2",
        json={"character_id": minh_id},
    ).status_code == 200
    assert client.put(
        f"/api/chapter_versions/{ver_id}/dialogue_speakers/3",
        json={"character_id": None},
    ).status_code == 200

    parts_after_res = client.get(f"/api/chapters/{ch_id}/text_parts")
    assert parts_after_res.status_code == 200
    assert parts_after_res.json() == parts_before


def test_o_reader_js_static_rules():
    """(o) Kiểm tĩnh web/js/reader.js: không innerHTML, không mã màu, đúng .style., đủ khóa và chuỗi."""
    from tests.test_theme_tokens import _find_js_literal_colors

    repo_root = Path(__file__).resolve().parent.parent
    reader_text = (repo_root / "web" / "js" / "reader.js").read_text(encoding="utf-8")

    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
        assert forbidden not in reader_text, f"reader.js không được dùng {forbidden}"

    assert _find_js_literal_colors(reader_text) == []
    assert reader_text.count(".style.") == 0

    for required in (
        "novelapp_reader_presentation",
        "novelapp_dialogue_color",
        "novelapp_speaker_margin",
        "(forced-colors: active)",
        "reader-speaker-colors",
        "/dialogue_speakers/",
    ):
        assert required in reader_text, f"reader.js thiếu '{required}'"


def test_p_app_css_reader_speaker_static_rules():
    """(p) Kiểm tĩnh web/css/app.css: is-dimmed, data-margin-name, forced-colors và không mã hex mới."""
    from tests.test_theme_tokens import (
        _find_css_literal_colors,
        _iter_css_rule_contexts,
    )

    repo_root = Path(__file__).resolve().parent.parent
    app_css = (repo_root / "web" / "css" / "app.css").read_text(encoding="utf-8")
    contexts = _iter_css_rule_contexts(app_css)

    has_dimmed_ink3 = any(
        ".reader-dialogue.is-dimmed" in sel and decls.get("color") == "var(--ink-3)"
        for _, sel, decls in contexts
    )
    assert has_dimmed_ink3, "app.css thiếu luật .reader-dialogue.is-dimmed dùng var(--ink-3)"

    has_margin_content = any(
        decls.get("content") == "attr(data-margin-name)"
        for _, _, decls in contexts
    )
    assert has_margin_content, "app.css thiếu content: attr(data-margin-name)"

    has_forced_popover = any(
        any("forced-colors: active" in ar for ar in at_rules)
        and ".reader-speaker-popover" in sel
        for at_rules, sel, _ in contexts
    )
    assert has_forced_popover, "app.css thiếu .reader-speaker-popover trong @media (forced-colors: active)"

    for _, sel, decls in contexts:
        if "reader-speaker" in sel or "margin-name" in sel:
            decl_text = "; ".join(f"{k}: {v}" for k, v in decls.items())
            assert _find_css_literal_colors(decl_text) == [], (
                f"Luật CSS '{sel}' chứa mã màu viết thẳng: {decl_text}"
            )
