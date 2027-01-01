"""Bộ kiểm thử toàn diện cho GD5-NV09 (L1–L9, L1b, L1c, migration 049)."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any
import unicodedata

from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import save_config
from app.context_pack import gather_candidates
from app.main import create_app
from app.pipeline import (
    apply_summary,
    approve_outline,
    load_prompt_file,
    run_refine,
    run_summarize,
    run_update_state,
)
from app.preset import update_preset
from app.storage import (
    SaveCheckpointMismatchError,
    apply_migrations,
    create_book,
    create_chapter,
    get_chapter,
    get_chapter_version,
    get_save_checkpoint,
    list_findings,
    open_database,
    restore_chapter_version,
    save_chapter_content,
)
from app.world import (
    accept_proposal,
    create_address_term,
    create_character,
    create_character_goal,
    create_foreshadow,
    create_plot_thread,
    create_state_row,
    create_story_fact,
    dismiss_proposal,
    find_duplicate_open_foreshadows,
    list_book_proposals,
    list_character_knowledge,
    list_foreshadows,
    list_proposals,
    list_state_rows,
    list_story_events,
    set_character_knowledge,
)
from tests.beats_helpers import make_beat
from tests.design_doc_helpers import read_design_doc

_REPO_ROOT = Path(__file__).resolve().parent.parent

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
        }
    ],
    "model": [
        {
            "name": "model-chinh",
            "provider": "mock",
            "max_output_tokens": 16000,
        }
    ],
}


def _make_role_transport(
    replies_by_role: dict[str, list[dict[str, Any]]] | None = None,
    *,
    on_call: Any = None,
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queues: dict[str, list[dict[str, Any]]] = {
        k: list(v) for k, v in (replies_by_role or {}).items()
    }
    calls: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        messages = body.get("messages") or []
        sys_txt = str(messages[0].get("content") or "") if messages else ""
        if "người giữ sổ" in sys_txt:
            role = "update_state"
        elif "người ghi biên niên" in sys_txt:
            role = "summarize"
        elif (
            "làm cho nó thành bản cuối" in sys_txt
            or "danh sách miếng vá" in sys_txt
            or "chỉ sửa những chỗ" in sys_txt
        ):
            role = "refine"
        elif "người lập dàn ý" in sys_txt:
            role = "outline"
        elif "trợ lý của tác giả" in sys_txt:
            role = "brief"
        else:
            role = "draft"

        calls.append({"role": role, "messages": messages})
        if on_call is not None:
            on_call(role, len(calls), body)

        q = queues.get(role, [])
        if not q:
            raise AssertionError(f"Mock AI không mong đợi lần gọi cho vai '{role}'.")
        reply = q.pop(0)
        text = str(reply.get("content") or "")
        finish_reason = str(reply.get("finish_reason") or "stop")
        return httpx.Response(
            200,
            json={
                "id": "mock-resp",
                "model": body.get("model", "model-chinh"),
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": text},
                        "finish_reason": finish_reason,
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 50,
                    "total_tokens": 150,
                },
            },
        )

    return httpx.MockTransport(_handler), calls


def _extract_design_fence(heading: str) -> str:
    design = read_design_doc("08_LOI_DAN_CAC_VAI.md")
    idx = design.index(heading)
    lines = design[idx:].splitlines()
    fences = [i for i, ln in enumerate(lines) if ln.strip() == "```"]
    assert len(fences) >= 2
    return unicodedata.normalize("NFC", "\n".join(lines[fences[0] + 1 : fences[1]]))


def _build_long_clean_chapter(extra_line: str = "") -> str:
    base_sentences = [
        "Lan đặt chiếc ấm sứ lên mặt bàn gỗ bên cửa sổ rồi nhìn ra con ngõ nhỏ.",
        "Minh bước vào hiên nhà, đặt túi vải xuống ghế tre và khẽ gật đầu chào.",
        "Lan rót hai chén trà nóng, hơi nước bốc lên làm mờ mép kính bàn.",
        "Minh nói: \"Sáng mai ta cần mang sổ sách qua bến đò trả ông chủ tiệm.\"",
        "Lan đáp: \"Hạn cuối là trưa thứ năm, trễ hơn sẽ mất phần tiền đặt cọc.\"",
    ]
    paras = [" ".join(base_sentences) for _ in range(12)]
    if extra_line:
        paras.append(extra_line)
    return "\n\n".join(paras)


def _sample_summary_payload(
    lan_id: int,
    minh_id: int,
    *,
    hard_facts: list[dict[str, Any]] | None = None,
    events: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "scenes": [
            {
                "scene_index": 1,
                "location": "Nhà Lan",
                "time_of_day": "morning",
                "time_expr": {
                    "text": "",
                    "anchor": "previous_chapter",
                    "offset_days": 0,
                    "certainty": "unknown",
                },
                "present": [
                    {"character": f"C-{lan_id}", "mode": "active"},
                    {"character": f"C-{minh_id}", "mode": "active"},
                ],
                "summary": "Lan và Minh bàn chuyện trả sổ sách trước hạn.",
            }
        ],
        "events": events
        if events is not None
        else [
            {
                "scene_index": 1,
                "content": "Lan hẹn Minh mang sổ sách qua bến đò trước trưa thứ năm.",
                "participants": [f"C-{lan_id}", f"C-{minh_id}"],
                "hidden_witnesses": [],
                "kind": "talk",
                "quote": "Hạn cuối là trưa thứ năm, trễ hơn sẽ mất phần tiền đặt cọc.",
            }
        ],
        "chapter_summary": (
            "Lan đón Minh trong gian nhà gỗ bên cửa sổ, rót trà nóng rồi cả hai bàn "
            "chuyện mang sổ sách qua bến đò trước hạn chót trưa thứ năm để giữ tiền cọc. "
            * 4
        ).strip(),
        "one_line": "Lan và Minh hẹn mang sổ sách qua bến đò trước trưa thứ năm.",
        "new_names": [],
        "ends_at": {"location": "Nhà Lan", "hanging": "Cả hai chuẩn bị rời nhà."},
        "speakers": [],
        "character_traces": [],
        "hard_facts": hard_facts if hard_facts is not None else [],
    }


def _sample_update_state_payload(
    *,
    state_changes: list[dict[str, Any]] | None = None,
    knowledge: list[dict[str, Any]] | None = None,
    debt_updates: list[dict[str, Any]] | None = None,
    new_debts: list[dict[str, Any]] | None = None,
    thread_updates: list[dict[str, Any]] | None = None,
    address_used: list[dict[str, Any]] | None = None,
    bond_proposals: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "review": "Kiểm tra thay đổi của chương.",
        "state_changes": state_changes or [],
        "relation_changes": [],
        "bond_proposals": bond_proposals or [],
        "goal_changes": [],
        "knowledge": knowledge or [],
        "thread_updates": thread_updates or [],
        "debt_updates": debt_updates or [],
        "new_debts": new_debts or [],
        "address_used": address_used or [],
        "core_change_proposals": [],
    }


# ---------------------------------------------------------------------------
# Ca 2: Lời dặn v5 / v4 nguyên văn
# ---------------------------------------------------------------------------


def test_ca02_prompts_v5_and_v4_match_design_verbatim() -> None:
    sum_raw = (_REPO_ROOT / "app" / "pipeline" / "prompts" / "summarize.md").read_text(
        encoding="utf-8"
    )
    us_raw = (_REPO_ROOT / "app" / "pipeline" / "prompts" / "update_state.md").read_text(
        encoding="utf-8"
    )
    assert sum_raw.startswith("version: 6\n\n")
    assert us_raw.startswith("version: 5\n\n")

    sum_body, sum_ver = load_prompt_file("summarize.md")
    us_body, us_ver = load_prompt_file("update_state.md")
    assert sum_ver == 6
    assert us_ver == 5
    assert sum_body == _extract_design_fence("## 6. `summarize`")
    assert us_body == _extract_design_fence("## 7. `update_state`")


# ---------------------------------------------------------------------------
# Ca 3: Mốc lưu L2 (tái dùng không gọi AI, mốc hỏng, lệch chữ & lệch biên niên)
# ---------------------------------------------------------------------------


def test_ca03_save_checkpoint_reuse_failed_and_mismatch(tmp_path: Path) -> None:
    db_path = tmp_path / "l2.db"
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách L2")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        ch = create_chapter(conn, book["id"], "Chương 1")
        text = _build_long_clean_chapter()
        ver = save_chapter_content(conn, ch["id"], text)

        sum_payload = _sample_summary_payload(lan["id"], minh["id"])
        us_payload = _sample_update_state_payload(
            state_changes=[
                {
                    "subject": f"C-{lan['id']}",
                    "attr_key": "location",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Nhà Lan",
                    "when": "now",
                    "event_ref": 0,
                    "quote": "Lan đặt chiếc ấm sứ lên mặt bàn gỗ bên cửa sổ rồi nhìn ra con ngõ nhỏ.",
                }
            ]
        )

        # 1) Lần 1 gọi AI -> lưu mốc applied
        t1, calls1 = _make_role_transport(
            {
                "summarize": [{"content": json.dumps(sum_payload, ensure_ascii=False)}],
                "update_state": [{"content": json.dumps(us_payload, ensure_ascii=False)}],
            }
        )
        res_s1 = run_summarize(conn, ch["id"], config=_TEST_AI_CONFIG, transport=t1)
        res_u1 = run_update_state(conn, ch["id"], config=_TEST_AI_CONFIG, transport=t1)
        assert [c["role"] for c in calls1] == ["summarize", "update_state"]
        cp_s = get_save_checkpoint(conn, ver["id"], "summarize")
        cp_u = get_save_checkpoint(conn, ver["id"], "update_state")
        assert cp_s is not None and cp_s["status"] == "applied"
        assert cp_u is not None and cp_u["status"] == "applied"

        # 2) Chạy lại khi chữ không đổi -> mock AI 0 lần gọi, kết quả khớp
        t_empty, calls_empty = _make_role_transport({})
        res_s2 = run_summarize(conn, ch["id"], config=_TEST_AI_CONFIG, transport=t_empty)
        res_u2 = run_update_state(conn, ch["id"], config=_TEST_AI_CONFIG, transport=t_empty)
        assert calls_empty == []
        assert res_s2["events"] == res_s1["events"]
        assert res_u2["applied"] == res_u1["applied"]

        # 3) Mốc hỏng (status = failed) -> gọi AI lại như thường
        conn.execute(
            "UPDATE save_checkpoint SET status = 'failed', output_json = '{}' "
            "WHERE chapter_version_id = ? AND step = 'summarize'",
            (ver["id"],),
        )
        conn.commit()
        t_retry, calls_retry = _make_role_transport(
            {"summarize": [{"content": json.dumps(sum_payload, ensure_ascii=False)}]}
        )
        run_summarize(conn, ch["id"], config=_TEST_AI_CONFIG, transport=t_retry)
        assert [c["role"] for c in calls_retry] == ["summarize"]

        # 4) Chữ chương bị sửa trong lúc chờ AI summarize -> không ghi gì, mốc text_mismatch
        ch2 = create_chapter(conn, book["id"], "Chương 2")
        ver2 = save_chapter_content(conn, ch2["id"], text)

        def _mutate_chapter_text_during_ai(role: str, _idx: int, _body: dict[str, Any]) -> None:
            if role == "summarize":
                mut_conn = open_database(db_path)
                try:
                    save_chapter_content(mut_conn, ch2["id"], text + "\n\nĐoạn mới chen vào.")
                finally:
                    mut_conn.close()

        t_mut_s, _ = _make_role_transport(
            {"summarize": [{"content": json.dumps(sum_payload, ensure_ascii=False)}]},
            on_call=_mutate_chapter_text_during_ai,
        )
        with pytest.raises(SaveCheckpointMismatchError):
            run_summarize(conn, ch2["id"], config=_TEST_AI_CONFIG, transport=t_mut_s)
        cp_s2 = get_save_checkpoint(conn, ver2["id"], "summarize")
        assert cp_s2 is not None and cp_s2["status"] == "text_mismatch"
        assert get_chapter(conn, ch2["id"])["summarized_chapter_version_id"] is None

        # 5) Biên niên đổi giữa chừng trong lúc chờ AI update_state -> không áp, mốc text_mismatch
        ch3 = create_chapter(conn, book["id"], "Chương 3")
        ver3 = save_chapter_content(conn, ch3["id"], text)
        apply_summary(conn, ch3["id"], ver3["id"], sum_payload)

        def _mutate_summary_during_ai(role: str, _idx: int, _body: dict[str, Any]) -> None:
            if role == "update_state":
                mut_conn = open_database(db_path)
                try:
                    mut_conn.execute(
                        "UPDATE story_event SET content = 'Biên niên bị đổi giữa chừng' "
                        "WHERE chapter_id = ? AND chapter_version_id = ?",
                        (ch3["id"], ver3["id"]),
                    )
                    mut_conn.commit()
                finally:
                    mut_conn.close()

        t_mut_u, _ = _make_role_transport(
            {"update_state": [{"content": json.dumps(us_payload, ensure_ascii=False)}]},
            on_call=_mutate_summary_during_ai,
        )
        with pytest.raises(SaveCheckpointMismatchError):
            run_update_state(conn, ch3["id"], config=_TEST_AI_CONFIG, transport=t_mut_u)
        cp_u3 = get_save_checkpoint(conn, ver3["id"], "update_state")
        assert cp_u3 is not None and cp_u3["status"] == "text_mismatch"
        assert [sr["value"] for sr in list_state_rows(conn, book["id"]) if sr["subject_character_id"] == lan["id"]] == ["Nhà Lan"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ca 4: Cờ nợ L3 (chapter & patch trượt chốt -> quality_debt=1, bundle proposal)
# ---------------------------------------------------------------------------


def test_ca04_quality_debt_and_bundle_proposal_accept_dismiss_mismatch(tmp_path: Path) -> None:
    db_path = tmp_path / "l3.db"
    cfg_path = tmp_path / "config.toml"
    save_config(_TEST_AI_CONFIG, cfg_path)
    app = create_app(db_path, config_path=cfg_path)

    with TestClient(app) as client:
        assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
        book = client.post("/api/books", json={"title": "Sách L3"}).json()
        lan = client.post(f"/api/books/{book['id']}/characters", json={"name": "Lan", "tier": "main"}).json()
        minh = client.post(f"/api/books/{book['id']}/characters", json={"name": "Minh", "tier": "support"}).json()
        ch1 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
        ch2 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 2"}).json()
        ch3 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 3"}).json()

        draft_text = _build_long_clean_chapter()
        ver1 = client.post(f"/api/chapters/{ch1['id']}/chapter_versions", json={"content": draft_text}).json()

        # 1) Chương 1 trượt chốt chế độ chapter -> quality_debt = 1
        t_ch_fail, _ = _make_role_transport(
            {
                "refine": [
                    {"content": "Quá ngắn."},
                    {"content": "Vẫn quá ngắn."},
                ]
            }
        )
        app.state.ai_transport = t_ch_fail
        r_fail1 = client.post(f"/api/chapters/{ch1['id']}/refine")
        assert r_fail1.status_code == 200
        assert r_fail1.json()["refined"] is False

        conn = open_database(db_path)
        try:
            assert get_chapter_version(conn, ver1["id"])["quality_debt"] == 1
        finally:
            conn.close()

        # 2) Chạy lưu sau chương trên ch1 (có quality_debt=1):
        # summarize ghi sự kiện; update_state không đổi sổ, tạo đúng 1 proposal update_state_bundle
        sum_payload = _sample_summary_payload(lan["id"], minh["id"])
        us_payload = _sample_update_state_payload(
            state_changes=[
                {
                    "subject": f"C-{lan['id']}",
                    "attr_key": "location",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Nhà Lan bên ngõ nhỏ",
                    "when": "now",
                    "event_ref": 0,
                    "quote": "Lan đặt chiếc ấm sứ lên mặt bàn gỗ bên cửa sổ rồi nhìn ra con ngõ nhỏ.",
                }
            ]
        )
        t_save, calls_save = _make_role_transport(
            {
                "summarize": [{"content": json.dumps(sum_payload, ensure_ascii=False)}],
                "update_state": [{"content": json.dumps(us_payload, ensure_ascii=False)}],
            }
        )
        app.state.ai_transport = t_save
        res_sum = client.post(f"/api/chapters/{ch1['id']}/summarize")
        assert res_sum.status_code == 200
        assert [c["role"] for c in calls_save] == ["summarize", "update_state"]
        assert res_sum.json()["update_state"]["pending_bundle"] is True

        conn = open_database(db_path)
        try:
            assert len(list_story_events(conn, book["id"])) == 1
            assert list_state_rows(conn, book["id"]) == []
            props = list_proposals(conn, ch1["id"])
            assert len(props) == 1
            assert props[0]["kind"] == "update_state_bundle"
            assert props[0]["payload_json"]["counts"]["state_changes"] == 1
            cp_u1 = get_save_checkpoint(conn, ver1["id"], "update_state")
            assert cp_u1 is not None and cp_u1["status"] == "pending_bundle"
        finally:
            conn.close()

        # 3) Nhận gói trên ch1 -> sổ đổi đúng, không gọi AI
        t_no_ai, calls_no_ai = _make_role_transport({})
        app.state.ai_transport = t_no_ai
        acc_res = client.post(f"/api/proposals/{props[0]['id']}/accept", json={})
        assert acc_res.status_code == 200
        assert calls_no_ai == []

        conn = open_database(db_path)
        try:
            srs = list_state_rows(conn, book["id"])
            assert [s["value"] for s in srs] == ["Nhà Lan bên ngõ nhỏ"]
            assert get_save_checkpoint(conn, ver1["id"], "update_state")["status"] == "applied"
        finally:
            conn.close()

        # 4) Chương 2 trượt chốt chế độ patch -> quality_debt = 1; bỏ gói -> sổ không đổi
        ver2 = client.post(f"/api/chapters/{ch2['id']}/chapter_versions", json={"content": draft_text}).json()
        client.put("/api/presets", params={"book_id": book["id"]}, json={"config_json": {"refine_unit": "patch"}})
        t_patch_fail, _ = _make_role_transport(
            {
                "refine": [
                    {"content": "not-json"},
                    {"content": "still-not-json"},
                ]
            }
        )
        app.state.ai_transport = t_patch_fail
        r_fail2 = client.post(f"/api/chapters/{ch2['id']}/refine")
        assert r_fail2.status_code == 200
        assert r_fail2.json()["refined"] is False

        conn = open_database(db_path)
        try:
            assert get_chapter_version(conn, ver2["id"])["quality_debt"] == 1
        finally:
            conn.close()

        client.put("/api/presets", params={"book_id": book["id"]}, json={"config_json": {"refine_unit": "chapter"}})
        t_save2, _ = _make_role_transport(
            {
                "summarize": [{"content": json.dumps(sum_payload, ensure_ascii=False)}],
                "update_state": [{"content": json.dumps(us_payload, ensure_ascii=False)}],
            }
        )
        app.state.ai_transport = t_save2
        res_sum2 = client.post(f"/api/chapters/{ch2['id']}/summarize")
        assert res_sum2.status_code == 200
        bundle_id2 = res_sum2.json()["update_state"]["bundle_proposal_id"]
        dis_res = client.post(f"/api/proposals/{bundle_id2}/dismiss")
        assert dis_res.status_code == 200
        assert dis_res.json()["status"] == "dismissed"

        conn = open_database(db_path)
        try:
            # Sổ vẫn chỉ có 1 state_row từ ch1
            assert len(list_state_rows(conn, book["id"])) == 1

            # 5) Tạo lại gói cho ch2 rồi sửa chữ ch2 trước khi nhận -> báo lỗi 409, không áp
            conn.execute(
                "DELETE FROM save_checkpoint WHERE chapter_version_id = ? AND step = 'update_state'",
                (ver2["id"],),
            )
            conn.commit()
        finally:
            conn.close()

        t_save2b, _ = _make_role_transport(
            {"update_state": [{"content": json.dumps(us_payload, ensure_ascii=False)}]}
        )
        app.state.ai_transport = t_save2b
        res_u2b = client.post(f"/api/chapters/{ch2['id']}/update_state")
        assert res_u2b.status_code == 200
        bundle_id2b = res_u2b.json()["bundle_proposal_id"]

        client.post(f"/api/chapters/{ch2['id']}/chapter_versions", json={"content": draft_text + "\n\nSửa chữ sau khi giữ gói."})
        acc_mismatch = client.post(f"/api/proposals/{bundle_id2b}/accept", json={})
        assert acc_mismatch.status_code == 409

        # Chương 3 lưu thẳng không trượt refine -> quality_debt == 0
        ver3 = client.post(f"/api/chapters/{ch3['id']}/chapter_versions", json={"content": draft_text}).json()
        conn = open_database(db_path)
        try:
            assert get_chapter_version(conn, ver3["id"])["quality_debt"] == 0
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Ca 5: Cờ "có thể cũ" L4
# ---------------------------------------------------------------------------
# Ca 6: Hỏi lưu trước khi lập dàn ý L5 (API + test tĩnh UI)
# ---------------------------------------------------------------------------


def _make_valid_outline(
    pov_ref: str,
    present_refs: list[str],
    *,
    gap_days: int = 0,
) -> dict[str, Any]:
    beats = [
        make_beat(
            "Lan dọn bàn gỗ và pha ấm trà sớm trong lúc mở sổ ghi chép.",
            kind="life",
            mode="open",
            aim="Giữ nhịp đời thường mở cảnh",
            actors=list(present_refs),
            because="Tiếp nối mạch truyện.",
        )
        for _ in range(4)
    ]
    return {
        "chapter_goal": "Lan tiếp tục điều tra.",
        "time_plan": {"gap_days": gap_days, "certainty": "exact", "note": "Sáng hôm sau"},
        "scenes": [
            {
                "scene_index": idx,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Nhà Lan",
                "pov": pov_ref,
                "present": list(present_refs),
                "purpose": "Mở cảnh",
                "beats": [dict(b) for b in beats],
            }
            for idx in (1, 2)
        ],
        "ends_on": {"kind": "việc dở", "text": "Lan nhíu mày trước tờ giấy."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def test_ca06_ask_resave_before_outline_api_and_static_ui(tmp_path: Path) -> None:
    db_path = tmp_path / "l5.db"
    cfg_path = tmp_path / "config.toml"
    save_config(_TEST_AI_CONFIG, cfg_path)
    app = create_app(db_path, config_path=cfg_path)

    with TestClient(app) as client:
        assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
        book = client.post("/api/books", json={"title": "Sách L5"}).json()
        lan = client.post(f"/api/books/{book['id']}/characters", json={"name": "Lan", "tier": "main"}).json()
        outline_ok = _make_valid_outline(f"C-{lan['id']}", [f"C-{lan['id']}"], gap_days=0)

        ch1 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
        ch2 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 2"}).json()

        # Chương 1 viết lượt đầu chưa cờ -> tạo lượt bình thường
        t_run1, _ = _make_role_transport({"outline": [{"content": json.dumps(outline_ok, ensure_ascii=False)}]})
        app.state.ai_transport = t_run1
        r1 = client.post("/api/writing_runs", json={"chapter_id": ch1["id"], "direction": "Mở đầu"})
        assert r1.status_code == 200
        assert r1.json()["status"] == "awaiting_outline_approval"

        # Đưa ch1 về trạng thái đã lưu, KHÔNG sửa sau đó -> ch2 tạo lượt bình thường, không có 409
        conn = open_database(db_path)
        try:
            conn.execute("UPDATE writing_run SET status = 'done' WHERE id = ?", (r1.json()["id"],))
            v1 = save_chapter_content(conn, ch1["id"], _build_long_clean_chapter())
            apply_summary(conn, ch1["id"], v1["id"], _sample_summary_payload(lan["id"], lan["id"]))
            assert get_chapter(conn, ch1["id"])["needs_resave"] is False
        finally:
            conn.close()

        t_run2_clean, _ = _make_role_transport(
            {"outline": [{"content": json.dumps(outline_ok, ensure_ascii=False)}]}
        )
        app.state.ai_transport = t_run2_clean
        r2_clean = client.post(
            "/api/writing_runs",
            json={"chapter_id": ch2["id"], "direction": "Viết chương 2 khi ch1 đã lưu sạch"},
        )
        assert r2_clean.status_code == 200
        assert r2_clean.json()["status"] == "awaiting_outline_approval"

        # Hủy lượt vừa tạo trên ch2 rồi sửa tay ch1 để bật needs_resave
        conn = open_database(db_path)
        try:
            conn.execute(
                "UPDATE writing_run SET status = 'cancelled' WHERE id = ?",
                (r2_clean.json()["id"],),
            )
            save_chapter_content(conn, ch1["id"], _build_long_clean_chapter("Lan mở lại ngăn kéo."))
            assert get_chapter(conn, ch1["id"])["needs_resave"] is True
        finally:
            conn.close()

        runs_before_block = len(client.get(f"/api/chapters/{ch2['id']}/writing_runs").json())

        # Chương 2 bấm tạo lượt -> trả 409 kèm code PREVIOUS_CHAPTER_NEEDS_RESAVE, không tạo lượt viết mới
        t_blocked, calls_blocked = _make_role_transport({})
        app.state.ai_transport = t_blocked
        r_block = client.post("/api/writing_runs", json={"chapter_id": ch2["id"], "direction": "Viết chương 2"})
        assert r_block.status_code == 409
        body_block = r_block.json()
        assert body_block["code"] == "PREVIOUS_CHAPTER_NEEDS_RESAVE"
        assert body_block["previous_chapter_id"] == ch1["id"]
        assert body_block["previous_chapter_number"] == 1
        assert body_block["chapter_number"] == 2
        assert calls_blocked == []
        assert len(client.get(f"/api/chapters/{ch2['id']}/writing_runs").json()) == runs_before_block

        # Gửi lại kèm ignore_previous_resave=True -> tạo lượt bình thường
        t_force, _ = _make_role_transport({"outline": [{"content": json.dumps(outline_ok, ensure_ascii=False)}]})
        app.state.ai_transport = t_force
        r_force = client.post(
            "/api/writing_runs",
            json={"chapter_id": ch2["id"], "direction": "Viết chương 2", "ignore_previous_resave": True},
        )
        assert r_force.status_code == 200
        assert r_force.json()["status"] == "awaiting_outline_approval"

    # Test tĩnh: hai hộp hỏi trên web/js/outline_review.js khớp nguyên văn L5
    outline_js = (_REPO_ROOT / "web" / "js" / "outline_review.js").read_text(encoding="utf-8")
    assert "Chương ${n} đã sửa sau lần lưu gần nhất, nên sổ truyện có thể chưa khớp với chữ hiện tại.\\nLưu lại chương ${n} trước rồi mới lập dàn ý chương ${m}?" in outline_js
    assert "Lập dàn ý chương ${m} luôn, không lưu lại chương ${n}?" in outline_js
    assert "ignore_previous_resave: true" in outline_js


# ---------------------------------------------------------------------------
# Ca 7: Ghi dropped_json ở mốc lưu (L6)
# ---------------------------------------------------------------------------


def test_ca07_dropped_json_recorded_in_checkpoints(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "l6_dropped.db")
    try:
        book = create_book(conn, "Sách L6")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        ch = create_chapter(conn, book["id"], "Chương 1")
        ver = save_chapter_content(conn, ch["id"], _build_long_clean_chapter())

        sum_payload = _sample_summary_payload(
            lan["id"],
            minh["id"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan hẹn Minh.",
                    "participants": [f"C-{lan['id']}"],
                    "hidden_witnesses": [],
                    "kind": "talk",
                    "quote": "Hạn cuối là trưa thứ năm, trễ hơn sẽ mất phần tiền đặt cọc.",
                },
                {
                    "scene_index": 1,
                    "content": "Câu bịa sẽ bị bỏ.",
                    "participants": [f"C-{lan['id']}"],
                    "hidden_witnesses": [],
                    "kind": "action",
                    "quote": "Câu này hoàn toàn không có trong chương.",
                },
            ],
            hard_facts=[
                {
                    "scene_index": 1,
                    "kind": "deadline",
                    "text": "Hạn chót trưa thứ năm.",
                    "quote": "Hạn cuối là trưa thứ năm, trễ hơn sẽ mất phần tiền đặt cọc.",
                },
                {
                    "scene_index": 1,
                    "kind": "bad_kind",
                    "text": "Sai loại.",
                    "quote": "Hạn cuối là trưa thứ năm, trễ hơn sẽ mất phần tiền đặt cọc.",
                },
            ],
        )
        us_payload = _sample_update_state_payload(
            state_changes=[
                {
                    "subject": "C-999999",
                    "attr_key": "mood",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Lo âu",
                    "event_ref": 0,
                    "quote": "Hạn cuối là trưa thứ năm, trễ hơn sẽ mất phần tiền đặt cọc.",
                }
            ]
        )
        t, _ = _make_role_transport(
            {
                "summarize": [{"content": json.dumps(sum_payload, ensure_ascii=False)}],
                "update_state": [{"content": json.dumps(us_payload, ensure_ascii=False)}],
            }
        )
        run_summarize(conn, ch["id"], config=_TEST_AI_CONFIG, transport=t)
        run_update_state(conn, ch["id"], config=_TEST_AI_CONFIG, transport=t)

        cp_s = get_save_checkpoint(conn, ver["id"], "summarize")
        cp_u = get_save_checkpoint(conn, ver["id"], "update_state")
        assert cp_s is not None and cp_u is not None
        dropped_s = json.loads(cp_s["dropped_json"])
        dropped_u = json.loads(cp_u["dropped_json"])
        assert {d["code"] for d in dropped_s} == {"S2", "S6"}
        assert len(dropped_u) == 1 and dropped_u[0]["code"] == "U3"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ca 8: Bộ bắt hồi quy L7 (4 loại x bắt / không bắt)
# ---------------------------------------------------------------------------


def test_ca08_regression_detection_all_four_types_positive_and_negative(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "l7.db")
    try:
        book = create_book(conn, "Sách L7")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        fact1 = create_story_fact(conn, book["id"], {"label": "Chìa khóa thật", "content": "Chìa nằm dưới giếng."})
        fact2 = create_story_fact(conn, book["id"], {"label": "Chủ tiệm là ai", "content": "Chú Ba là chủ tiệm."})

        # Chương 1: thiết lập nền
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        txt1 = _build_long_clean_chapter("Lan cầm chiếc nhẫn bạc rồi cất vào túi áo.")
        v1 = save_chapter_content(conn, ch1["id"], txt1)
        apply_summary(conn, ch1["id"], v1["id"], _sample_summary_payload(lan["id"], minh["id"]))
        set_character_knowledge(conn, lan["id"], fact1["id"], {"status": "knows", "how": "witnessed"})
        set_character_knowledge(conn, minh["id"], fact2["id"], {"status": "suspects", "how": "inferred"})
        fs_reopen = create_foreshadow(conn, book["id"], {"label": "Cánh cửa khóa", "content": "Ai khóa cửa", "status": "resolved", "planted_chapter_number": 1})
        fs_unplanted = create_foreshadow(conn, book["id"], {"label": "Bức thư mất", "content": "Thư đâu", "status": "open"})
        fs_planted = create_foreshadow(conn, book["id"], {"label": "Chữ ký lạ", "content": "Ai ký", "status": "open", "planted_chapter_number": 1})
        sr_ring = create_state_row(conn, book["id"], {"subject_character_id": lan["id"], "attr_key": "possession", "value": "chiếc nhẫn bạc", "from_chapter_number": 1})
        sr_dagger = create_state_row(conn, book["id"], {"subject_character_id": lan["id"], "attr_key": "possession", "value": "con dao găm", "from_chapter_number": 1})
        sr_lantern = create_state_row(conn, book["id"], {"subject_character_id": lan["id"], "attr_key": "possession", "value": "chiếc đèn đồng", "from_chapter_number": 1})

        # Đóng chiếc đèn đồng (bị mất ở chương 1)
        conn.execute("UPDATE state_row SET to_chapter_number = 1 WHERE id = ?", (sr_lantern["id"],))
        conn.commit()

        # Chương 2 — CA BẮT cả 4 loại hồi quy
        ch2 = create_chapter(conn, book["id"], "Chương 2 (bắt)", number=2)
        txt2 = _build_long_clean_chapter(
            "Lan cầm chiếc đèn đồng soi dưới hiên. Minh lại nhặt con dao găm lên bàn."
        )
        v2 = save_chapter_content(conn, ch2["id"], txt2)
        sum2 = _sample_summary_payload(
            lan["id"],
            minh["id"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan soi đường bằng chiếc đèn đồng và Minh nhặt con dao găm.",
                    "participants": [f"C-{lan['id']}", f"C-{minh['id']}"],
                    "hidden_witnesses": [],
                    "kind": "action",
                    "quote": "Lan cầm chiếc đèn đồng soi dưới hiên.",
                }
            ],
        )
        apply_summary(conn, ch2["id"], v2["id"], sum2)
        # Mở lại hàng possession chiếc đèn đồng cho Lan khi không có sự kiện lấy lại -> loại 3
        us2 = _sample_update_state_payload(
            state_changes=[
                {
                    "subject": f"C-{lan['id']}",
                    "attr_key": "possession",
                    "op": "add",
                    "row_id": None,
                    "new_value": "chiếc đèn đồng",
                    "event_ref": 0,
                    "quote": "Lan cầm chiếc đèn đồng soi dưới hiên.",
                },
                # Chuyển con dao găm sang Minh nhưng không đóng hàng của Lan -> loại 4
                {
                    "subject": f"C-{minh['id']}",
                    "attr_key": "possession",
                    "op": "add",
                    "row_id": None,
                    "new_value": "con dao găm",
                    "event_ref": 0,
                    "quote": "Minh lại nhặt con dao găm lên bàn.",
                },
            ],
            knowledge=[
                # Lan từ knows -> suspects -> loại 1
                {
                    "character": f"C-{lan['id']}",
                    "fact_id": f"F-{fact1['id']}",
                    "status": "suspects",
                    "how": "inferred",
                    "told_by": None,
                    "via": "trace",
                    "belief_text": None,
                    "event_ref": 0,
                    "quote": "Lan cầm chiếc đèn đồng soi dưới hiên.",
                }
            ],
            debt_updates=[
                # Giải nợ chưa từng gieo -> loại 2b
                {
                    "debt_id": f"D-{fs_unplanted['id']}",
                    "action": "payoff",
                    "event_ref": 0,
                    "quote": "Lan cầm chiếc đèn đồng soi dưới hiên.",
                },
            ],
        )
        t2, _ = _make_role_transport({"update_state": [{"content": json.dumps(us2, ensure_ascii=False)}]})
        # Ghi đè status của Lan sang 'ai' để update_state được phép cập nhật
        conn.execute("UPDATE character_knowledge SET source = 'ai' WHERE character_id = ? AND story_fact_id = ?", (lan["id"], fact1["id"]))
        conn.commit()
        run_update_state(conn, ch2["id"], config=_TEST_AI_CONFIG, transport=t2)

        # Kiểm tra chương vẫn lưu xong và bắt đủ các loại đã kích hoạt từ lượt lưu AI
        assert get_chapter(conn, ch2["id"])["summarized_chapter_version_id"] == v2["id"]
        f_codes = {f["rule_id"] for f in list_findings(conn, ch2["id"])}
        assert "REG_KNOWLEDGE_DOWNGRADE" in f_codes
        assert "REG_LOST_ITEM_REUSED" in f_codes
        assert "REG_ITEM_TRANSFER_UNCLOSED" in f_codes

        # Kiểm thêm nhánh 2a & 2b của REG_DEBT_LIFECYCLE:
        # 2a: nợ đã resolved bị mở lại
        from app.pipeline import capture_ledger_snapshot, detect_ledger_regressions

        snap_reopen = capture_ledger_snapshot(conn, book["id"])
        conn.execute("UPDATE foreshadow SET status = 'open' WHERE id = ?", (fs_reopen["id"],))
        reg_reopen = detect_ledger_regressions(
            conn,
            book["id"],
            ch2["id"],
            v2["id"],
            before_snapshot=snap_reopen,
            write_findings=False,
        )
        assert any(
            r["rule_id"] == "REG_DEBT_LIFECYCLE" and "mở" in r["advice"]
            for r in reg_reopen
        )
        conn.execute("UPDATE foreshadow SET status = 'resolved' WHERE id = ?", (fs_reopen["id"],))

        # 2b: nợ chưa từng gieo chuyển sang resolved -> ghi REG_DEBT_LIFECYCLE vào finding khi có before_snapshot
        snap_unplanted = capture_ledger_snapshot(conn, book["id"])
        conn.execute("UPDATE foreshadow SET status = 'resolved' WHERE id = ?", (fs_unplanted["id"],))
        detect_ledger_regressions(
            conn,
            book["id"],
            ch2["id"],
            v2["id"],
            before_snapshot=snap_unplanted,
            write_findings=True,
        )
        conn.commit()
        assert "REG_DEBT_LIFECYCLE" in {f["rule_id"] for f in list_findings(conn, ch2["id"])}
        conn.execute("UPDATE foreshadow SET status = 'open' WHERE id = ?", (fs_unplanted["id"],))
        # Đóng lại hàng chiếc đèn đồng của Lan ở chương 2 để chương 3 kiểm ca lấy lại hợp lệ
        conn.execute(
            "UPDATE state_row SET to_chapter_number = 2 "
            "WHERE subject_character_id = ? AND attr_key = 'possession' "
            "AND value = 'chiếc đèn đồng' AND to_chapter_number IS NULL",
            (lan["id"],),
        )
        conn.commit()

        # Chương 3 — CA KHÔNG BẮT cho cả 4 loại (hợp lệ hoàn toàn):
        # - Minh từ suspects -> knows (fact2)
        # - fs_planted (đã gieo) -> payoff
        # - Lan lấy lại chiếc đèn đồng có sự kiện "lấy lại chiếc đèn đồng"
        # - Chuyển chiếc nhẫn bạc sang Minh CÓ đóng hàng của Lan trước
        ch3 = create_chapter(conn, book["id"], "Chương 3 (không bắt)", number=3)
        txt3 = _build_long_clean_chapter(
            "Lan lấy lại chiếc đèn đồng từ dưới hiên. Lan trao chiếc nhẫn bạc cho Minh giữ hộ."
        )
        v3 = save_chapter_content(conn, ch3["id"], txt3)
        sum3 = _sample_summary_payload(
            lan["id"],
            minh["id"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan lấy lại chiếc đèn đồng và trao chiếc nhẫn bạc cho Minh.",
                    "participants": [f"C-{lan['id']}", f"C-{minh['id']}"],
                    "hidden_witnesses": [],
                    "kind": "action",
                    "quote": "Lan lấy lại chiếc đèn đồng từ dưới hiên.",
                }
            ],
        )
        apply_summary(conn, ch3["id"], v3["id"], sum3)
        conn.execute("UPDATE character_knowledge SET source = 'ai' WHERE character_id = ? AND story_fact_id = ?", (minh["id"], fact2["id"]))
        # Hàng possession của Lan do AI quản lý mới được AI đóng khi chuyển sang Minh (từ GĐ5 5.10 A5 bảo vệ hàng tác giả)
        conn.execute("UPDATE state_row SET source = 'ai' WHERE id = ?", (sr_ring["id"],))
        # Đóng con dao găm của Lan (hoặc bỏ bớt để ch3 sạch loại 4)
        conn.execute("UPDATE state_row SET to_chapter_number = 2 WHERE id = ?", (sr_dagger["id"],))
        conn.commit()
        us3 = _sample_update_state_payload(
            state_changes=[
                {
                    "subject": f"C-{lan['id']}",
                    "attr_key": "possession",
                    "op": "add",
                    "row_id": None,
                    "new_value": "chiếc đèn đồng",
                    "event_ref": 0,
                    "quote": "Lan lấy lại chiếc đèn đồng từ dưới hiên.",
                },
                {
                    "subject": f"C-{lan['id']}",
                    "attr_key": "possession",
                    "op": "remove",
                    "row_id": f"S-{sr_ring['id']}",
                    "new_value": "",
                    "event_ref": 0,
                    "quote": "Lan trao chiếc nhẫn bạc cho Minh giữ hộ.",
                },
                {
                    "subject": f"C-{minh['id']}",
                    "attr_key": "possession",
                    "op": "add",
                    "row_id": None,
                    "new_value": "chiếc nhẫn bạc",
                    "event_ref": 0,
                    "quote": "Lan trao chiếc nhẫn bạc cho Minh giữ hộ.",
                },
            ],
            knowledge=[
                {
                    "character": f"C-{minh['id']}",
                    "fact_id": f"F-{fact2['id']}",
                    "status": "knows",
                    "how": "told",
                    "told_by": f"C-{lan['id']}",
                    "via": "in_person",
                    "belief_text": None,
                    "event_ref": 0,
                    "quote": "Lan lấy lại chiếc đèn đồng từ dưới hiên.",
                }
            ],
            debt_updates=[
                {
                    "debt_id": f"D-{fs_planted['id']}",
                    "action": "payoff",
                    "event_ref": 0,
                    "quote": "Lan lấy lại chiếc đèn đồng từ dưới hiên.",
                }
            ],
        )
        t3, _ = _make_role_transport({"update_state": [{"content": json.dumps(us3, ensure_ascii=False)}]})
        run_update_state(conn, ch3["id"], config=_TEST_AI_CONFIG, transport=t3)
        f3_codes = {f["rule_id"] for f in list_findings(conn, ch3["id"])}
        assert "REG_KNOWLEDGE_DOWNGRADE" not in f3_codes
        assert "REG_DEBT_LIFECYCLE" not in f3_codes
        assert "REG_LOST_ITEM_REUSED" not in f3_codes
        assert "REG_ITEM_TRANSFER_UNCLOSED" not in f3_codes
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ca 9: Sửa văn trên chương đã lưu không tự chạy lưu lại (L8)
# ---------------------------------------------------------------------------


def test_ca09_refine_saved_chapter_no_autosave_but_writing_run_still_saves(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "l8.db")
    try:
        book = create_book(conn, "Sách L8")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        update_preset(conn, book["id"], {"brief_enabled": False})

        # 1) Chương 1 đã lưu -> run_refine chỉ gọi refine, bật needs_resave
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        txt1 = _build_long_clean_chapter()
        v1 = save_chapter_content(conn, ch1["id"], txt1)
        apply_summary(conn, ch1["id"], v1["id"], _sample_summary_payload(lan["id"], minh["id"]))

        t_ref, calls_ref = _make_role_transport({"refine": [{"content": _build_long_clean_chapter("Lan khép cửa.")}]})
        res_ref = run_refine(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=t_ref)
        assert res_ref["refined"] is True
        assert "summarize" not in res_ref
        assert "update_state" not in res_ref
        assert [c["role"] for c in calls_ref] == ["refine"]
        assert get_chapter(conn, ch1["id"])["needs_resave"] is True

        # 2) Lượt viết của chương chưa lưu (chương 2) vẫn chạy refine -> summarize -> update_state
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        outline2 = _make_valid_outline(f"C-{lan['id']}", [f"C-{lan['id']}", f"C-{minh['id']}"], gap_days=1)
        t_run, calls_run = _make_role_transport(
            {
                "outline": [{"content": json.dumps(outline2, ensure_ascii=False)}],
                "draft": [{"content": txt1}],
                "refine": [{"content": _build_long_clean_chapter("Lan nhìn ra ngõ.")}],
                "summarize": [{"content": json.dumps(_sample_summary_payload(lan["id"], minh["id"]), ensure_ascii=False)}],
                "update_state": [{"content": json.dumps(_sample_update_state_payload(), ensure_ascii=False)}],
            }
        )
        from app.pipeline import create_writing_run

        run = create_writing_run(
            conn, ch2["id"], "Viết tiếp", config=_TEST_AI_CONFIG, transport=t_run, ignore_previous_resave=True
        )
        done = approve_outline(conn, run["id"], outline2, config=_TEST_AI_CONFIG, transport=t_run)
        assert done["status"] == "done"
        assert [c["role"] for c in calls_run] == ["outline", "draft", "refine", "summarize", "update_state"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ca 10: hard_facts (L1b), when (L1c), horizon (L9a)
# ---------------------------------------------------------------------------


def test_ca10_hard_facts_when_and_question_horizon(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "l1b_l1c_l9a.db")
    try:
        book = create_book(conn, "Sách L1b L1c L9a")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        txt1 = _build_long_clean_chapter("Ngày xưa Lan từng ở xóm Chùa suốt ba năm trời.")
        save_chapter_content(conn, ch1["id"], txt1)

        sum1 = _sample_summary_payload(
            lan["id"],
            minh["id"],
            hard_facts=[
                {
                    "scene_index": 1,
                    "kind": "deadline",
                    "text": "Hạn cuối giao sổ sách là trưa thứ năm, trễ mất tiền đặt cọc.",
                    "quote": "Hạn cuối là trưa thứ năm, trễ hơn sẽ mất phần tiền đặt cọc.",
                },
                {
                    "scene_index": 1,
                    "kind": "number",
                    "text": "Lan rót đúng hai chén trà nóng.",
                    "quote": "Lan rót hai chén trà nóng, hơi nước bốc lên làm mờ mép kính bàn.",
                },
                {
                    "scene_index": 1,
                    "kind": "money",
                    "text": "Chi tiết trích sai sẽ bị bỏ.",
                    "quote": "Mười lượng bạc không hề xuất hiện trong chương.",
                },
            ],
        )
        us1 = _sample_update_state_payload(
            state_changes=[
                {
                    "subject": f"C-{lan['id']}",
                    "attr_key": "location",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Xóm Chùa",
                    "when": "past",
                    "event_ref": 0,
                    "quote": "Ngày xưa Lan từng ở xóm Chùa suốt ba năm trời.",
                },
                {
                    "subject": f"C-{minh['id']}",
                    "attr_key": "location",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Hiên nhà Lan",
                    "when": "now",
                    "event_ref": 0,
                    "quote": "Minh bước vào hiên nhà, đặt túi vải xuống ghế tre và khẽ gật đầu chào.",
                },
            ],
            new_debts=[
                {
                    "kind": "question",
                    "label": "Ai giữ sổ cái?",
                    "holder": f"C-{lan['id']}",
                    "note": "Chờ đáp ngay chương sau.",
                    "horizon": "next",
                    "event_ref": 0,
                    "quote": "Sáng mai ta cần mang sổ sách qua bến đò trả ông chủ tiệm.",
                },
                {
                    "kind": "question",
                    "label": "Ông chủ tiệm là ai?",
                    "holder": f"C-{minh['id']}",
                    "note": "Chờ vài chương.",
                    "horizon": "few",
                    "event_ref": 0,
                    "quote": "Sáng mai ta cần mang sổ sách qua bến đò trả ông chủ tiệm.",
                },
            ],
        )
        t1, _ = _make_role_transport(
            {
                "summarize": [{"content": json.dumps(sum1, ensure_ascii=False)}],
                "update_state": [{"content": json.dumps(us1, ensure_ascii=False)}],
            }
        )
        res_s = run_summarize(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=t1)
        assert res_s["hard_facts"] == 2
        assert res_s["dropped_hard_facts"] == 1
        run_update_state(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=t1)

        # Kiểm tra sự kiện hard_fact + hard_fact_kind + vào ứng viên chương sau
        evs = list_story_events(conn, book["id"])
        hf_evs = [e for e in evs if e["kind"] == "hard_fact"]
        assert len(hf_evs) == 2
        assert {e["hard_fact_kind"] for e in hf_evs} == {"deadline", "number"}

        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        outline2 = {
            "chapter_goal": "Tiếp.",
            "time_plan": {"gap_days": 1, "certainty": "exact", "note": "Hôm sau"},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "morning",
                    "location": "Hiên nhà Lan",
                    "pov": f"C-{lan['id']}",
                    "present": [f"C-{lan['id']}", f"C-{minh['id']}"],
                    "purpose": "Đi bến đò",
                    "beats": [],
                }
            ],
            "ends_on": {"kind": "tiếp", "text": "Hết."},
            "recall_queries": [],
        }
        from app.preset import get_effective_preset

        cands = gather_candidates(conn, ch2["id"], outline2, get_effective_preset(conn, book["id"]))
        for hf in hf_evs:
            assert f"E-{hf['id']}" in cands["items_by_id"]

        # Kiểm tra when=past không đổi sổ & tạo finding; when=now đổi sổ
        assert [s for s in list_state_rows(conn, book["id"]) if s["subject_character_id"] == lan["id"]] == []
        minh_sr = [s for s in list_state_rows(conn, book["id"]) if s["subject_character_id"] == minh["id"]]
        assert [s["value"] for s in minh_sr] == ["Hiên nhà Lan"]
        when_findings = [f for f in list_findings(conn, ch1["id"]) if f["rule_id"] == "STATE_NON_PRESENT_WHEN"]
        assert len(when_findings) == 1

        # Kiểm tra horizon: next -> 2, few -> 4; chạy thêm chương 2 cho long -> None và trống -> +3 (=5)
        debts1 = {d["label"]: d["due_by_chapter_number"] for d in list_foreshadows(conn, book["id"])}
        assert debts1["Ai giữ sổ cái?"] == 2
        assert debts1["Ông chủ tiệm là ai?"] == 4

        v2 = save_chapter_content(conn, ch2["id"], txt1)
        apply_summary(conn, ch2["id"], v2["id"], _sample_summary_payload(lan["id"], minh["id"]))
        us2 = _sample_update_state_payload(
            new_debts=[
                {
                    "kind": "question",
                    "label": "Bí mật bến đò năm xưa?",
                    "holder": None,
                    "note": "Để lâu.",
                    "horizon": "long",
                    "event_ref": 0,
                    "quote": "Sáng mai ta cần mang sổ sách qua bến đò trả ông chủ tiệm.",
                },
                {
                    "kind": "question",
                    "label": "Vì sao túi vải nặng?",
                    "holder": None,
                    "note": "Bỏ trống horizon.",
                    "horizon": None,
                    "event_ref": 0,
                    "quote": "Minh bước vào hiên nhà, đặt túi vải xuống ghế tre và khẽ gật đầu chào.",
                },
            ]
        )
        t2, _ = _make_role_transport({"update_state": [{"content": json.dumps(us2, ensure_ascii=False)}]})
        run_update_state(conn, ch2["id"], config=_TEST_AI_CONFIG, transport=t2)
        debts2 = {d["label"]: d["due_by_chapter_number"] for d in list_foreshadows(conn, book["id"])}
        assert debts2["Bí mật bến đò năm xưa?"] is None
        assert debts2["Vì sao túi vải nặng?"] == 5
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ca 11: Phục bút trùng (L9b — giữ dấu thanh, không tự gộp)
# ---------------------------------------------------------------------------


def test_ca11_duplicate_open_foreshadows_diacritics_sensitive_and_no_merge(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "l9b.db")
    try:
        book = create_book(conn, "Sách L9b")
        d1 = create_foreshadow(conn, book["id"], {"label": "Đám mây đen", "content": "Mây tụ"})
        d2 = create_foreshadow(conn, book["id"], {"label": unicodedata.normalize("NFD", "đám  mây đen!"), "content": "Mây kéo"})
        d3 = create_foreshadow(conn, book["id"], {"label": "Đám máy đen", "content": "Máy hỏng"})

        dups = find_duplicate_open_foreshadows(conn, book["id"])
        assert len(dups) == 1
        assert dups[0]["existing_foreshadow_id"] == d1["id"]
        assert dups[0]["foreshadow_id"] == d2["id"]
        assert all(d["foreshadow_id"] != d3["id"] for d in dups)
        # Không tự gộp: cả 3 mục vẫn còn mở riêng
        assert len(list_foreshadows(conn, book["id"])) == 3
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ca 12: Hàng chờ duyệt chỉ hiện đề xuất mới nhất của cùng chủ thể (L9c)
# ---------------------------------------------------------------------------


def test_ca12_pending_proposals_latest_only_and_keep_older(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "l9c.db")
    try:
        book = create_book(conn, "Sách L9c")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        pt = create_plot_thread(conn, book["id"], {"title": "Tuyến chính", "level": "main", "status": "active"})
        at = create_address_term(
            conn,
            book["id"],
            {
                "speaker_character_id": lan["id"],
                "listener_character_id": minh["id"],
                "self_term": "tôi",
                "listener_term": "anh",
                "source": "manual",
            },
        )
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")
        v2 = save_chapter_content(conn, ch2["id"], "Nội dung chương 2.")

        p_addr_1 = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'address_change', ?, ?, 'pending', '2026-12-14T10:00:00Z')",
            (
                book["id"],
                v1["id"],
                lan["id"],
                json.dumps(
                    {
                        "address_term_id": at["id"],
                        "listener_character_id": minh["id"],
                        "self_term": "em",
                        "listener_term": "anh",
                        "change_reason": "Thân hơn",
                        "quote": "Nội dung chương 1.",
                    },
                    ensure_ascii=False,
                ),
            ),
        ).lastrowid
        p_addr_2 = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'address_change', ?, ?, 'pending', '2026-12-14T11:00:00Z')",
            (
                book["id"],
                v2["id"],
                lan["id"],
                json.dumps(
                    {
                        "address_term_id": at["id"],
                        "listener_character_id": minh["id"],
                        "self_term": "muội",
                        "listener_term": "huynh",
                        "change_reason": "Đổi xưng",
                        "quote": "Nội dung chương 2.",
                    },
                    ensure_ascii=False,
                ),
            ),
        ).lastrowid
        p_th_1 = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'thread_close', NULL, ?, 'pending', '2026-12-14T10:00:00Z')",
            (book["id"], v1["id"], json.dumps({"plot_thread_id": pt["id"], "title": pt["title"], "note": "Xong 1", "quote": "Nội dung chương 1."})),
        ).lastrowid
        p_th_2 = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'thread_close', NULL, ?, 'pending', '2026-12-14T11:00:00Z')",
            (book["id"], v2["id"], json.dumps({"plot_thread_id": pt["id"], "title": pt["title"], "note": "Xong 2", "quote": "Nội dung chương 2."})),
        ).lastrowid
        conn.commit()

        # Danh sách bình thường chỉ hiện đề xuất mới nhất (ch2), ẩn ch1
        assert list_proposals(conn, ch1["id"]) == []
        ch2_props = list_proposals(conn, ch2["id"])
        assert {p["id"] for p in ch2_props} == {p_addr_2, p_th_2}

        book_visible = list_book_proposals(conn, book["id"], pending_only=True)
        assert {p["id"] for p in book_visible} == {p_addr_2, p_th_2}

        # Đề xuất cũ vẫn còn trong DB với status='pending' (không mất dữ liệu, không tự nhận)
        all_props = list_book_proposals(conn, book["id"], pending_only=True, include_superseded=True)
        assert len(all_props) == 4
        superseded_ids = {p["id"] for p in all_props if p.get("superseded")}
        assert superseded_ids == {p_addr_1, p_th_1}
        raw_statuses = {
            r["id"]: r["status"]
            for r in conn.execute("SELECT id, status FROM proposal WHERE book_id = ?", (book["id"],)).fetchall()
        }
        assert all(st == "pending" for st in raw_statuses.values())
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ca 13: Migration 044 -> 049 giữ nguyên dữ liệu mọi bảng con & FK sạch
# ---------------------------------------------------------------------------


def test_ca13_migration_044_to_049_preserves_all_child_tables_and_fk(tmp_path: Path) -> None:
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    migs_044 = tmp_path / "migs_044"
    migs_044.mkdir()
    for mig in sorted((storage_dir / "migrations").glob("*.sql")):
        if int(mig.name.split("_", 1)[0]) <= 44:
            (migs_044 / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v044.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, migs_044) == 44

    raw.execute("INSERT INTO book (id, title, created_at, updated_at) VALUES (1, 'Sách 044', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')")
    raw.execute("INSERT INTO character (id, book_id, name, tier, core_json) VALUES (10, 1, 'Lan', 'main', '{}')")
    raw.execute("INSERT INTO chapter (id, book_id, number, title) VALUES (1, 1, 1, 'Chương 1')")
    raw.execute("INSERT INTO chapter_version (id, chapter_id, content, sha256, source, created_at) VALUES (1, 1, 'Lan mở cửa.', 'abc', 'manual', '2026-12-01T00:00:00Z')")
    raw.execute("UPDATE chapter SET current_chapter_version_id = 1, summarized_chapter_version_id = 1 WHERE id = 1")
    raw.execute("INSERT INTO scene (id, chapter_id, chapter_version_id, scene_index, location, present_json, summary, hanging, created_at) VALUES (1, 1, 1, 1, 'Nhà', '[]', 'Tóm tắt', '', '2026-12-01T00:00:00Z')")
    raw.execute("INSERT INTO story_event (id, book_id, chapter_id, story_day, day_certainty, content, scene_index, kind, quote, chapter_version_id) VALUES (1, 1, 1, 1, 'exact', 'Lan mở cửa.', 1, 'action', 'Lan mở cửa.', 1)")
    raw.execute("INSERT INTO story_fact (id, book_id, label, content) VALUES (1, 1, 'Bí mật', 'Nội dung bí mật')")
    raw.execute("INSERT INTO character_knowledge (id, character_id, story_fact_id, status, source_story_event_id, source, created_at, updated_at) VALUES (1, 10, 1, 'knows', 1, 'author', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')")
    raw.execute("INSERT INTO state_row (id, book_id, subject_character_id, attr_key, value, from_story_event_id, created_at) VALUES (1, 1, 10, 'mood', 'Vui', 1, '2026-12-01T00:00:00Z')")
    raw.execute("INSERT INTO character_goal (id, character_id, content, status, from_story_event_id, created_at) VALUES (1, 10, 'Mục tiêu', 'active', 1, '2026-12-01T00:00:00Z')")
    raw.execute("INSERT INTO event_link (id, story_event_id, target_table, target_id, chapter_version_id) VALUES (1, 1, 'character_goal', 1, 1)")
    raw.execute("INSERT INTO finding (id, chapter_version_id, source, rule_id, severity, advice, status) VALUES (1, 1, 'rule', 'SAO-001', 'observe', 'Gợi ý', 'open')")
    raw.execute("INSERT INTO proposal (id, book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) VALUES (1, 1, 1, 'core_change', 10, '{\"field\":\"identity\"}', 'pending', '2026-12-01T00:00:00Z')")
    raw.execute("INSERT INTO ledger_change (id, chapter_version_id, target_table, target_id, action, origin, created_at) VALUES (1, 1, 'state_row', 1, 'insert', 'ledger', '2026-12-01T00:00:00Z')")
    raw.execute("INSERT INTO character_scene_trace (id, book_id, character_id, chapter_id, chapter_version_id, content, created_at) VALUES (1, 1, 10, 1, 1, 'Lan thận trọng.', '2026-12-01T00:00:00Z')")
    raw.execute("INSERT INTO dialogue_speaker (chapter_version_id, dialogue_index, character_id, source) VALUES (1, 1, 10, 'manual')")
    raw.commit()

    tables_to_check = (
        "story_event",
        "proposal",
        "chapter_version",
        "event_link",
        "state_row",
        "character_goal",
        "character_knowledge",
        "scene",
        "finding",
        "ledger_change",
        "character_scene_trace",
        "dialogue_speaker",
    )
    counts_before = {
        tbl: raw.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        for tbl in tables_to_check
    }
    raw.close()

    conn = open_database(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 56
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        counts_after = {
            tbl: conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            for tbl in tables_to_check
        }
        assert counts_after == counts_before
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Sửa lần 1: Các ca bổ sung cho điểm 1–6
# ---------------------------------------------------------------------------


def test_s1_01_superseded_proposals_stay_hidden_after_accept_and_dismiss(
    tmp_path: Path,
) -> None:
    """Điểm 1 (L9c): nhận hoặc bỏ đề xuất mới hơn thì đề xuất cũ cùng chủ thể vẫn ẩn."""
    conn = open_database(tmp_path / "s1_l9c.db")
    try:
        book = create_book(conn, "Sách S1 L9c")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        pt = create_plot_thread(
            conn, book["id"], {"title": "Tuyến chính", "level": "main", "status": "active"}
        )
        at = create_address_term(
            conn,
            book["id"],
            {
                "speaker_character_id": lan["id"],
                "listener_character_id": minh["id"],
                "self_term": "tôi",
                "listener_term": "anh",
                "source": "manual",
            },
        )
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        v1 = save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")
        v2 = save_chapter_content(conn, ch2["id"], "Nội dung chương 2.")

        p_addr_1 = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'address_change', ?, ?, 'pending', '2026-12-14T10:00:00Z')",
            (
                book["id"],
                v1["id"],
                lan["id"],
                json.dumps(
                    {
                        "address_term_id": at["id"],
                        "listener_character_id": minh["id"],
                        "self_term": "em",
                        "listener_term": "anh",
                        "change_reason": "Thân hơn",
                        "quote": "Nội dung chương 1.",
                    },
                    ensure_ascii=False,
                ),
            ),
        ).lastrowid
        p_addr_2 = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'address_change', ?, ?, 'pending', '2026-12-14T11:00:00Z')",
            (
                book["id"],
                v2["id"],
                lan["id"],
                json.dumps(
                    {
                        "address_term_id": at["id"],
                        "listener_character_id": minh["id"],
                        "self_term": "muội",
                        "listener_term": "huynh",
                        "change_reason": "Đổi xưng",
                        "quote": "Nội dung chương 2.",
                    },
                    ensure_ascii=False,
                ),
            ),
        ).lastrowid
        p_th_1 = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'thread_close', NULL, ?, 'pending', '2026-12-14T10:00:00Z')",
            (
                book["id"],
                v1["id"],
                json.dumps(
                    {
                        "plot_thread_id": pt["id"],
                        "title": pt["title"],
                        "note": "Xong 1",
                        "quote": "Nội dung chương 1.",
                    },
                    ensure_ascii=False,
                ),
            ),
        ).lastrowid
        p_th_2 = conn.execute(
            "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
            "VALUES (?, ?, 'thread_close', NULL, ?, 'pending', '2026-12-14T11:00:00Z')",
            (
                book["id"],
                v2["id"],
                json.dumps(
                    {
                        "plot_thread_id": pt["id"],
                        "title": pt["title"],
                        "note": "Xong 2",
                        "quote": "Nội dung chương 2.",
                    },
                    ensure_ascii=False,
                ),
            ),
        ).lastrowid
        conn.commit()

        # Nhận đề xuất mới nhất (address_change ở ch2) -> p_addr_1 vẫn ẩn ở cả ch1 và toàn sách
        accept_proposal(
            conn,
            p_addr_2,
            {"self_term": "muội", "listener_term": "huynh", "change_reason": "Đổi xưng"},
        )
        assert all(p["id"] != p_addr_1 for p in list_proposals(conn, ch1["id"]))
        assert all(
            p["id"] != p_addr_1
            for p in list_book_proposals(conn, book["id"], pending_only=True)
        )

        # Bỏ đề xuất mới nhất (thread_close ở ch2) -> p_th_1 vẫn ẩn ở cả ch1 và toàn sách
        dismiss_proposal(conn, p_th_2)
        assert list_proposals(conn, ch1["id"]) == []
        assert list_book_proposals(conn, book["id"], pending_only=True) == []

        # Đề xuất cũ vẫn còn trong DB với status='pending' và hiện khi include_superseded=True
        superseded_all = list_book_proposals(
            conn, book["id"], pending_only=True, include_superseded=True
        )
        assert {p["id"] for p in superseded_all} == {p_addr_1, p_th_1}
        assert all(p.get("superseded") is True for p in superseded_all)
        by_id = {p["id"]: p for p in superseded_all}
        assert by_id[p_addr_1]["superseded_by_proposal_id"] == p_addr_2
        assert by_id[p_th_1]["superseded_by_proposal_id"] == p_th_2
    finally:
        conn.close()


def test_s1_02_lost_item_mention_only_not_flagged_but_ledger_reopen_is(
    tmp_path: Path,
) -> None:
    """Điểm 2 (L7 loại 3): Lan nhìn chiếc nhẫn đã trao trên tay Minh không bị báo hồi quy."""
    conn = open_database(tmp_path / "s1_l7_item.db")
    try:
        book = create_book(conn, "Sách S1 L7 loại 3")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})

        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        v1 = save_chapter_content(
            conn, ch1["id"], _build_long_clean_chapter("Lan trao chiếc nhẫn bạc cho Minh.")
        )
        apply_summary(conn, ch1["id"], v1["id"], _sample_summary_payload(lan["id"], minh["id"]))

        # Lan đã trao chiếc nhẫn bạc cho Minh ở chương 1: hàng của Lan đóng, hàng của Minh mở
        sr_lan_ring = create_state_row(
            conn,
            book["id"],
            {
                "subject_character_id": lan["id"],
                "attr_key": "possession",
                "value": "chiếc nhẫn bạc",
                "from_chapter_number": 1,
            },
        )
        conn.execute(
            "UPDATE state_row SET to_chapter_number = 1 WHERE id = ?",
            (sr_lan_ring["id"],),
        )
        create_state_row(
            conn,
            book["id"],
            {
                "subject_character_id": minh["id"],
                "attr_key": "possession",
                "value": "chiếc nhẫn bạc",
                "from_chapter_number": 1,
            },
        )
        conn.commit()

        # Chương 2: Lan chỉ nhìn chiếc nhẫn bạc trên tay Minh (sổ không mở lại hàng của Lan)
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        v2 = save_chapter_content(
            conn,
            ch2["id"],
            _build_long_clean_chapter("Lan lặng lẽ nhìn chiếc nhẫn bạc trên tay Minh."),
        )
        sum2 = _sample_summary_payload(
            lan["id"],
            minh["id"],
            events=[
                {
                    "scene_index": 1,
                    "content": "Lan nhìn chiếc nhẫn bạc trên tay Minh rồi mỉm cười.",
                    "participants": [f"C-{lan['id']}", f"C-{minh['id']}"],
                    "hidden_witnesses": [],
                    "kind": "action",
                    "quote": "Lan lặng lẽ nhìn chiếc nhẫn bạc trên tay Minh.",
                }
            ],
        )
        apply_summary(conn, ch2["id"], v2["id"], sum2)
        t2, _ = _make_role_transport(
            {"update_state": [{"content": json.dumps(_sample_update_state_payload(), ensure_ascii=False)}]}
        )
        run_update_state(conn, ch2["id"], config=_TEST_AI_CONFIG, transport=t2)
        assert "REG_LOST_ITEM_REUSED" not in {
            f["rule_id"] for f in list_findings(conn, ch2["id"])
        }
    finally:
        conn.close()


def test_s1_03_knowledge_knows_to_believes_false_flagged(tmp_path: Path) -> None:
    """Điểm 3 (L7 loại 1): knows chuyển sang believes_false cũng báo REG_KNOWLEDGE_DOWNGRADE."""
    conn = open_database(tmp_path / "s1_l7_believes_false.db")
    try:
        book = create_book(conn, "Sách S1 L7 loại 1")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        fact = create_story_fact(
            conn, book["id"], {"label": "Kẻ trộm sổ", "content": "Ông Tư là người lấy sổ."}
        )
        set_character_knowledge(conn, lan["id"], fact["id"], {"status": "knows", "how": "witnessed"})
        conn.execute(
            "UPDATE character_knowledge SET source = 'ai' "
            "WHERE character_id = ? AND story_fact_id = ?",
            (lan["id"], fact["id"]),
        )
        conn.commit()

        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        v1 = save_chapter_content(
            conn,
            ch1["id"],
            _build_long_clean_chapter("Lan đinh ninh chú Ba mới là người lấy sổ."),
        )
        apply_summary(conn, ch1["id"], v1["id"], _sample_summary_payload(lan["id"], minh["id"]))

        us1 = _sample_update_state_payload(
            knowledge=[
                {
                    "character": f"C-{lan['id']}",
                    "fact_id": f"F-{fact['id']}",
                    "status": "believes_false",
                    "how": "inferred",
                    "told_by": None,
                    "via": "trace",
                    "belief_text": "Lan tưởng chú Ba là người lấy sổ.",
                    "event_ref": 0,
                    "quote": "Lan đinh ninh chú Ba mới là người lấy sổ.",
                }
            ]
        )
        t1, _ = _make_role_transport(
            {"update_state": [{"content": json.dumps(us1, ensure_ascii=False)}]}
        )
        run_update_state(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=t1)
        f_codes = {f["rule_id"] for f in list_findings(conn, ch1["id"])}
        assert "REG_KNOWLEDGE_DOWNGRADE" in f_codes

        # Quét cả sách (ca 14) cũng bắt nhánh knows -> believes_false
        from app.pipeline import detect_ledger_regressions

        book_regs = detect_ledger_regressions(conn, book["id"], write_findings=False)
        assert any(r["rule_id"] == "REG_KNOWLEDGE_DOWNGRADE" for r in book_regs)
    finally:
        conn.close()


def test_s1_04_update_state_disabled_does_not_write_book_regressions(
    tmp_path: Path,
) -> None:
    """Điểm 4 (L7): tắt công tắc update_state, lưu chương 3 không ghi REG_* từ chương 1."""
    conn = open_database(tmp_path / "s1_l7_switch_off.db")
    try:
        book = create_book(conn, "Sách S1 L7 công tắc tắt")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})
        fact = create_story_fact(
            conn, book["id"], {"label": "Mật khẩu tủ", "content": "Số mở tủ là 42."}
        )
        set_character_knowledge(conn, lan["id"], fact["id"], {"status": "knows", "how": "witnessed"})
        conn.execute(
            "UPDATE character_knowledge SET source = 'ai' "
            "WHERE character_id = ? AND story_fact_id = ?",
            (lan["id"], fact["id"]),
        )
        conn.commit()

        # Chương 1 ghi một lần knows -> suspects vào ledger_change
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        v1 = save_chapter_content(
            conn, ch1["id"], _build_long_clean_chapter("Lan lại ngờ vực chuyện mật khẩu tủ.")
        )
        apply_summary(conn, ch1["id"], v1["id"], _sample_summary_payload(lan["id"], minh["id"]))
        us1 = _sample_update_state_payload(
            knowledge=[
                {
                    "character": f"C-{lan['id']}",
                    "fact_id": f"F-{fact['id']}",
                    "status": "suspects",
                    "how": "inferred",
                    "told_by": None,
                    "via": "trace",
                    "belief_text": None,
                    "event_ref": 0,
                    "quote": "Lan lại ngờ vực chuyện mật khẩu tủ.",
                }
            ]
        )
        t1, _ = _make_role_transport(
            {"update_state": [{"content": json.dumps(us1, ensure_ascii=False)}]}
        )
        run_update_state(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=t1)
        assert "REG_KNOWLEDGE_DOWNGRADE" in {
            f["rule_id"] for f in list_findings(conn, ch1["id"])
        }

        # Tắt công tắc update_state, lưu chương 3 -> không có phát hiện REG_* nào trên chương 3
        update_preset(conn, book["id"], {"update_state_enabled": False})
        ch3 = create_chapter(conn, book["id"], "Chương 3", number=3)
        v3 = save_chapter_content(conn, ch3["id"], _build_long_clean_chapter("Lan đi ra bến đò."))
        apply_summary(conn, ch3["id"], v3["id"], _sample_summary_payload(lan["id"], minh["id"]))
        res_skip = run_update_state(conn, ch3["id"], config=_TEST_AI_CONFIG)
        assert res_skip == {"skipped": True}
        ch3_reg_codes = [
            f["rule_id"]
            for f in list_findings(conn, ch3["id"])
            if str(f.get("rule_id") or "").startswith("REG_")
        ]
        assert ch3_reg_codes == []

        # Quét cả sách (ca 14) không ghi finding vẫn tìm thấy hồi quy của chương 1
        from app.pipeline import detect_ledger_regressions

        book_regs = detect_ledger_regressions(conn, book["id"], write_findings=False)
        assert any(r["rule_id"] == "REG_KNOWLEDGE_DOWNGRADE" for r in book_regs)
    finally:
        conn.close()


def test_s1_05_duplicate_open_debt_only_flagged_on_creating_chapter(
    tmp_path: Path,
) -> None:
    """Điểm 5 (L9b): DUPLICATE_OPEN_DEBT chỉ báo ở chương tạo phục bút trùng, không lặp ở chương sau."""
    conn = open_database(tmp_path / "s1_l9b_new_only.db")
    try:
        book = create_book(conn, "Sách S1 L9b")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})

        # Chương 1 đã có phục bút đang mở
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        v1 = save_chapter_content(conn, ch1["id"], _build_long_clean_chapter())
        apply_summary(conn, ch1["id"], v1["id"], _sample_summary_payload(lan["id"], minh["id"]))
        create_foreshadow(
            conn,
            book["id"],
            {"label": "Đám mây đen", "content": "Mây tụ trước bão", "planted_chapter_number": 1},
        )

        # Chương 2 tạo phục bút mới trùng nhãn mục đang mở (ví dụ từ duyệt dàn ý chương 2)
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        v2 = save_chapter_content(conn, ch2["id"], _build_long_clean_chapter())
        apply_summary(conn, ch2["id"], v2["id"], _sample_summary_payload(lan["id"], minh["id"]))
        conn.execute(
            "INSERT INTO foreshadow ("
            "book_id, content, status, planted_chapter_number, kind, label, weight, "
            "source, deleted, outline_chapter_id"
            ") VALUES (?, 'Mây kéo về cuối chiều', 'open', 2, 'setup', 'đám mây đen!', 'minor', 'ai', 0, ?)",
            (book["id"], ch2["id"]),
        )
        conn.commit()
        t2, _ = _make_role_transport(
            {"update_state": [{"content": json.dumps(_sample_update_state_payload(), ensure_ascii=False)}]}
        )
        run_update_state(conn, ch2["id"], config=_TEST_AI_CONFIG, transport=t2)
        assert "DUPLICATE_OPEN_DEBT" in {
            f["rule_id"] for f in list_findings(conn, ch2["id"])
        }

        # Chương 3 lưu nhưng không tạo phục bút mới -> không có DUPLICATE_OPEN_DEBT
        ch3 = create_chapter(conn, book["id"], "Chương 3", number=3)
        v3 = save_chapter_content(conn, ch3["id"], _build_long_clean_chapter())
        apply_summary(conn, ch3["id"], v3["id"], _sample_summary_payload(lan["id"], minh["id"]))
        t3, _ = _make_role_transport(
            {"update_state": [{"content": json.dumps(_sample_update_state_payload(), ensure_ascii=False)}]}
        )
        run_update_state(conn, ch3["id"], config=_TEST_AI_CONFIG, transport=t3)
        assert "DUPLICATE_OPEN_DEBT" not in {
            f["rule_id"] for f in list_findings(conn, ch3["id"])
        }
    finally:
        conn.close()


def test_s1_06_in_transaction_text_mismatch_rollbacks_update_state_and_bundle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Điểm 6 (L2 điểm 3): đổi current_chapter_version_id ngay trong giao dịch thì rollback, không ghi gì, mốc text_mismatch."""
    import app.pipeline.update_state as us_mod

    conn = open_database(tmp_path / "s1_l2_intx.db")
    try:
        book = create_book(conn, "Sách S1 L2 in-tx")
        lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book["id"], {"name": "Minh", "tier": "support"})

        # 1) Đường run_update_state thường
        ch1 = create_chapter(conn, book["id"], "Chương 1", number=1)
        v1 = save_chapter_content(conn, ch1["id"], _build_long_clean_chapter())
        # Tạo sẵn một phiên bản phụ để trỏ current_chapter_version_id sang trong lúc áp
        v1_other_id = int(
            conn.execute(
                "INSERT INTO chapter_version (chapter_id, content, sha256, source, created_at) "
                "VALUES (?, 'Bản đổi giữa giao dịch.', 'deadbeef', 'manual', '2026-12-15T00:00:00Z')",
                (ch1["id"],),
            ).lastrowid
        )
        conn.commit()
        apply_summary(conn, ch1["id"], v1["id"], _sample_summary_payload(lan["id"], minh["id"]))

        us_payload = _sample_update_state_payload(
            state_changes=[
                {
                    "subject": f"C-{lan['id']}",
                    "attr_key": "location",
                    "op": "set",
                    "row_id": None,
                    "new_value": "Bến đò sớm",
                    "when": "now",
                    "event_ref": 0,
                    "quote": "Lan đặt chiếc ấm sứ lên mặt bàn gỗ bên cửa sổ rồi nhìn ra con ngõ nhỏ.",
                }
            ]
        )

        orig_derive = us_mod._derive_after_save_in_tx

        def _mutate_current_version_in_tx(
            c: sqlite3.Connection,
            cid: int,
            *,
            before_snapshot: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            res = orig_derive(c, cid, before_snapshot=before_snapshot)
            assert c.in_transaction
            c.execute(
                "UPDATE chapter SET current_chapter_version_id = ? WHERE id = ?",
                (v1_other_id, cid),
            )
            return res

        monkeypatch.setattr(us_mod, "_derive_after_save_in_tx", _mutate_current_version_in_tx)
        t1, _ = _make_role_transport(
            {"update_state": [{"content": json.dumps(us_payload, ensure_ascii=False)}]}
        )
        with pytest.raises(SaveCheckpointMismatchError):
            run_update_state(conn, ch1["id"], config=_TEST_AI_CONFIG, transport=t1)

        assert list_state_rows(conn, book["id"]) == []
        cp1 = get_save_checkpoint(conn, v1["id"], "update_state")
        assert cp1 is not None and cp1["status"] == "text_mismatch"

        # 2) Đường _apply_checkpoint_bundle_in_tx (accept_proposal cho chương cờ nợ)
        monkeypatch.setattr(us_mod, "_derive_after_save_in_tx", orig_derive)
        ch2 = create_chapter(conn, book["id"], "Chương 2", number=2)
        v2 = save_chapter_content(conn, ch2["id"], _build_long_clean_chapter())
        v2_other_id = int(
            conn.execute(
                "INSERT INTO chapter_version (chapter_id, content, sha256, source, created_at) "
                "VALUES (?, 'Bản đổi khi nhận gói.', 'cafebabe', 'manual', '2026-12-15T00:00:00Z')",
                (ch2["id"],),
            ).lastrowid
        )
        conn.execute("UPDATE chapter_version SET quality_debt = 1 WHERE id = ?", (v2["id"],))
        conn.commit()
        apply_summary(conn, ch2["id"], v2["id"], _sample_summary_payload(lan["id"], minh["id"]))

        t2, _ = _make_role_transport(
            {"update_state": [{"content": json.dumps(us_payload, ensure_ascii=False)}]}
        )
        res_u2 = run_update_state(conn, ch2["id"], config=_TEST_AI_CONFIG, transport=t2)
        assert res_u2["pending_bundle"] is True
        bundle_prop_id = int(res_u2["bundle_proposal_id"])

        def _mutate_bundle_version_in_tx(
            c: sqlite3.Connection,
            cid: int,
            *,
            before_snapshot: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            res = orig_derive(c, cid, before_snapshot=before_snapshot)
            assert c.in_transaction
            c.execute(
                "UPDATE chapter SET current_chapter_version_id = ? WHERE id = ?",
                (v2_other_id, cid),
            )
            return res

        monkeypatch.setattr(us_mod, "_derive_after_save_in_tx", _mutate_bundle_version_in_tx)
        with pytest.raises(SaveCheckpointMismatchError):
            accept_proposal(conn, bundle_prop_id, {})

        assert list_state_rows(conn, book["id"]) == []
        prop_status = conn.execute(
            "SELECT status FROM proposal WHERE id = ?", (bundle_prop_id,)
        ).fetchone()["status"]
        assert prop_status == "pending"
        cp2 = get_save_checkpoint(conn, v2["id"], "update_state")
        assert cp2 is not None and cp2["status"] == "text_mismatch"
    finally:
        conn.close()
