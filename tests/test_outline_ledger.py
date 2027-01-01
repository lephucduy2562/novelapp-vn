"""Kiểm thử GD7-NV07: gói outline đầy đủ 11 mục, K1/K3/K4/K7, lược đồ 032, áp đề xuất và màn duyệt."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import sqlite3
from typing import Any

import httpx
import pytest

from app.context_pack import build_context_pack
from app.pipeline import (
    approve_outline,
    check_outline,
    create_writing_run,
    get_chapter_plan,
    get_writing_step,
    list_writing_steps,
    run_brief,
)
from app.pipeline.outline import (
    _check_outline_ledger,
    _outline_ledger_warnings,
    _parse_proposed_threads,
    check_outline_warnings,
)
from app.pipeline.writing_run import _run_briefing_step
from app.preset import update_preset
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    open_database,
    save_chapter_content,
)
from app.world import (
    create_character,
    create_plot_thread,
    create_plot_unit,
    create_state_row,
    create_story_event,
    list_plot_threads,
    set_chapter_plot_unit,
    update_plot_unit,
)
from app.world.character_knowledge import set_character_knowledge
from app.world.foreshadow import create_foreshadow, list_foreshadows
from app.world.foreshadow_event import create_foreshadow_event
from app.world.story_fact import create_story_fact, list_story_facts
from tests.beats_helpers import make_beat, make_beats_plan

_REPO_ROOT = Path(__file__).resolve().parent.parent

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 10,
        "stream_gap_timeout_s": 5,
        "retry_count": 0,
    },
    "defaults": {
        "chat_model": "m-chinh",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "mock",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-only",
        }
    ],
    "model": [
        {"name": "m-chinh", "provider": "mock", "max_output_tokens": 4096},
    ],
}


def _make_queued_transport(
    replies: list[str],
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    queue = list(replies)
    recorded: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        recorded.append(json.loads(request.content.decode("utf-8")))
        if not queue:
            return httpx.Response(500, json={"error": "Hết phản hồi giả."})
        content = queue.pop(0)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 90},
            },
        )

    return httpx.MockTransport(_handler), recorded


def _make_outline(
    pov_ref: str,
    present_refs: list[str],
    *,
    beats_s1: list[dict[str, Any]] | None = None,
    beats_s2: list[dict[str, Any]] | None = None,
    day_offset_s1: int = 0,
    day_offset_s2: int = 0,
    flashback_s1: int | None = None,
    new_characters: list[Any] | None = None,
    new_threads: list[Any] | None = None,
    new_debts: list[Any] | None = None,
    new_facts: list[Any] | None = None,
    closes_act: bool = False,
    gap_days: int = 0,
) -> dict[str, Any]:
    s1_beats = (
        beats_s1
        if beats_s1 is not None
        else [
            make_beat("Lan mở cửa bước vào nhà.", actors=[pov_ref]),
            make_beat("Lan đặt chiếc chìa khóa lên bàn.", actors=[pov_ref], kind="life"),
        ]
    )
    s2_beats = (
        beats_s2
        if beats_s2 is not None
        else [
            make_beat("Lan nhìn ra ngoài sân.", actors=[pov_ref]),
            make_beat("Tiếng gió lùa qua mái hiên.", actors=[pov_ref], kind="character"),
        ]
    )
    return {
        "chapter_goal": "Kiểm tra nối sổ cốt truyện vào dàn ý.",
        "time_plan": {"gap_days": gap_days, "certainty": "exact", "note": "Liền mạch"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": day_offset_s1,
                "flashback_day": flashback_s1,
                "time_of_day": "morning",
                "location": "Nhà cũ",
                "pov": pov_ref,
                "present": list(present_refs),
                "purpose": "Mở cảnh một",
                "beats": s1_beats,
            },
            {
                "scene_index": 2,
                "day_offset": day_offset_s2,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Sân sau",
                "pov": pov_ref,
                "present": list(present_refs),
                "purpose": "Mở cảnh hai",
                "beats": s2_beats,
            },
        ],
        "ends_on": {"kind": "việc dở", "text": "Bàn tay Lan dừng lại trên phong thư."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [] if new_characters is None else list(new_characters),
            "new_threads": [] if new_threads is None else list(new_threads),
            "new_debts": [] if new_debts is None else list(new_debts),
            "new_facts": [] if new_facts is None else list(new_facts),
            "closes_act": closes_act,
        },
    }


def _create_v31_database(tmp_path: Path, db_name: str = "v31.db") -> sqlite3.Connection:
    migs_src = _REPO_ROOT / "app" / "storage" / "migrations"
    v31_migs = tmp_path / f"migs_v31_{db_name}"
    v31_migs.mkdir(parents=True, exist_ok=True)
    for sql_file in sorted(migs_src.glob("*.sql")):
        ver = int(sql_file.name.split("_", 1)[0])
        if ver <= 31:
            shutil.copy2(sql_file, v31_migs / sql_file.name)

    db_path = tmp_path / db_name
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    schema_sql = (_REPO_ROOT / "app" / "storage" / "schema.sql").read_text(encoding="utf-8")
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, v31_migs) == 31
    return raw


def test_a_outline_context_pack_11_sections_and_ledger(tmp_path: Path) -> None:
    """a) Gói outline đủ 11 mục theo P1, P2, P3: arc/hồi, nợ 3 ô + stale, sự thật 3 mức, thẻ main đủ hàng, one_line theo hồi."""
    conn = open_database(tmp_path / "pack_full.db")
    try:
        book_id = int(create_book(conn, "Truyện dài thử gói")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})
        tu = create_character(conn, book_id, {"name": "Tư", "tier": "support"})
        lan_id, minh_id, tu_id = int(lan["id"]), int(minh["id"]), int(tu["id"])

        # Arc 1 đã đóng, có summary; Arc 2 đang mở có summary_so_far
        arc1 = create_plot_unit(conn, book_id, {"level": "arc", "title": "Mùa mưa"})
        act1 = create_plot_unit(
            conn, book_id, {"level": "act", "parent_id": arc1["id"], "title": "Đêm bến đò"}
        )
        conn.execute(
            "UPDATE plot_unit SET status = 'closed', summary = ? WHERE id = ?",
            ("Lan rời bến đò lên tỉnh.", act1["id"]),
        )
        conn.execute(
            "UPDATE plot_unit SET status = 'closed', summary = ? WHERE id = ?",
            ("Khép lại chuỗi ngày ở làng ven sông.", arc1["id"]),
        )
        arc2 = create_plot_unit(conn, book_id, {"level": "arc", "title": "Phố thị"})
        conn.execute(
            "UPDATE plot_unit SET status = 'active', summary_so_far = ? WHERE id = ?",
            ("Lan bắt đầu lần theo manh mối cũ.", arc2["id"]),
        )
        act2 = create_plot_unit(
            conn, book_id, {"level": "act", "parent_id": arc2["id"], "title": "Khu trọ mới"}
        )
        conn.commit()

        # Chương 1 ở hồi 1 (one_line không được lọt vào gói của chương ở hồi 2)
        ch1 = create_chapter(conn, book_id, "Chương một")
        set_chapter_plot_unit(conn, int(ch1["id"]), int(act1["id"]))
        conn.execute(
            "UPDATE chapter SET one_line = ?, summary = ? WHERE id = ?",
            ("Dòng tóm tắt hồi 1 không lọt.", "", ch1["id"]),
        )
        # Chương 2..5 ở hồi 2; ch2 có one_line, ch3..5 có summary (3 chương gần)
        ch2 = create_chapter(conn, book_id, "Chương hai")
        set_chapter_plot_unit(conn, int(ch2["id"]), int(act2["id"]))
        save_chapter_content(
            conn,
            int(ch2["id"]),
            "Lan chạm vào nắp hộp đồng. Lan hứa cuối tuần trả đủ tiền trọ. Góc thư dính vết mực đỏ.",
        )
        conn.execute(
            "UPDATE chapter SET one_line = ?, summary = ? WHERE id = ?",
            ("Lan thuê căn phòng góc hẻm.", "", ch2["id"]),
        )
        for idx in range(3, 6):
            ch_s = create_chapter(conn, book_id, f"Chương {idx}")
            set_chapter_plot_unit(conn, int(ch_s["id"]), int(act2["id"]))
            conn.execute(
                "UPDATE chapter SET summary = ? WHERE id = ?",
                (f"Tóm tắt chương {idx}.", ch_s["id"]),
            )
        ch_cur = create_chapter(conn, book_id, "Chương sáu")
        set_chapter_plot_unit(conn, int(ch_cur["id"]), int(act2["id"]))
        conn.commit()

        # Tuyến chính ngủ quên (> 8 chương mặc định balanced)
        pt_main = create_plot_thread(
            conn, book_id, {"title": "Tìm người mất tích", "level": "main", "status": "active"}
        )
        conn.execute(
            "UPDATE plot_thread SET opened_chapter_number = 1, last_progress_chapter_number = 1 WHERE id = ?",
            (pt_main["id"],),
        )
        conn.commit()

        # Nhân vật main có hàng trạng thái body (không chỉ mood/preoccupation)
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "body",
                "value": "Đau cổ tay phải",
                "from_chapter_number": 4,
            },
        )
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": lan_id,
                "attr_key": "mood",
                "value": "Cảnh giác",
                "from_chapter_number": 5,
            },
        )

        # Nợ truyện đủ 3 ô + 1 mục stale + việc ngoài trang
        fs_locked = create_foreshadow(
            conn,
            book_id,
            {
                "label": "Chiếc hộp khóa đồng",
                "content": "Nội dung bí mật hộp đồng không được lộ ở locked.",
                "payoff_plan": "Lời giải hộp đồng cũng không được in.",
                "kind": "setup",
                "weight": "major",
            },
        )
        create_foreshadow_event(
            conn,
            int(fs_locked["id"]),
            {
                "chapter_id": int(ch2["id"]),
                "action": "hint",
                "quote": "Lan chạm vào nắp hộp đồng.",
                "plant_mode": "passing_detail",
            },
        )
        # Đặt due + stale + consequence + offstage
        fs_due = create_foreshadow(
            conn,
            book_id,
            {
                "label": "Lời hứa trả tiền trọ",
                "content": "Lan hẹn cuối tuần phải trả đủ tiền nhà.",
                "payoff_plan": "Bà chủ đòi trực tiếp trước cửa.",
                "kind": "consequence",
                "weight": "minor",
                "holder_character_id": lan_id,
                "due_by_chapter_number": 7,
                "remind_every": 1,
                "nurture_min_plants": 1,
                "nurture_min_chapters": 1,
            },
        )
        create_foreshadow_event(
            conn,
            int(fs_due["id"]),
            {
                "chapter_id": int(ch2["id"]),
                "action": "plant",
                "quote": "Lan hứa cuối tuần trả đủ tiền trọ.",
                "plant_mode": "third_party",
            },
        )
        # eligible
        fs_elig = create_foreshadow(
            conn,
            book_id,
            {
                "label": "Vết mực đỏ trên thư",
                "content": "Phong thư có dấu mực đỏ giống hiệu thuốc.",
                "kind": "question",
                "weight": "minor",
                "nurture_min_plants": 1,
                "nurture_min_chapters": 1,
            },
        )
        create_foreshadow_event(
            conn,
            int(fs_elig["id"]),
            {
                "chapter_id": int(ch2["id"]),
                "action": "plant",
                "quote": "Góc thư dính vết mực đỏ.",
                "plant_mode": "unexplained_effect",
            },
        )
        # Sự kiện ngoài trang gắn vào fs_due
        create_story_event(
            conn,
            book_id,
            {
                "content": "Chủ nhà ghi sổ nợ gấp đôi tiền lãi.",
                "story_day": 5,
                "offstage": True,
                "foreshadow_id": int(fs_due["id"]),
            },
        )

        # Sự thật theo dõi đủ 3 mức biết + cờ
        sf1 = create_story_fact(
            conn,
            book_id,
            {
                "label": "Chủ nhà là người cũ",
                "content": "Bà chủ từng quen cha Lan.",
                "author_only": True,
            },
        )
        set_character_knowledge(conn, int(sf1["id"]), lan_id, {"status": "knows"})
        set_character_knowledge(conn, int(sf1["id"]), minh_id, {"status": "suspects"})
        set_character_knowledge(
            conn,
            int(sf1["id"]),
            tu_id,
            {"status": "believes_false", "belief_text": "tưởng là người lạ"},
        )
        sf2 = create_story_fact(
            conn,
            book_id,
            {"label": "Mưa bão sắp về", "content": "Đài báo bão tối nay.", "common_knowledge": True},
        )

        # Chương 6 chưa kiểm rest_chapters=4 cho tuyến, chỉnh sang chương 12 để kích hoạt ngủ quên
        conn.execute("UPDATE chapter SET number = 12 WHERE id = ?", (ch_cur["id"],))
        conn.commit()

        pack = build_context_pack(conn, int(ch_cur["id"]), "outline", budget_chars=60000)
        text = pack["text"]

        # P1.1 & P1.2
        assert "## Tóm tắt arc trước\n- Arc 1: Mùa mưa: Khép lại chuỗi ngày ở làng ven sông." in text
        assert (
            "## Arc đang viết và hồi vừa đóng\n"
            "- Arc đang viết tới nay: Lan bắt đầu lần theo manh mối cũ.\n"
            "- Hồi vừa đóng gần nhất (Đêm bến đò): Lan rời bến đò lên tỉnh."
        ) in text

        # P1.3: ô locked ẩn content & payoff_plan; due & stale đủ chữ; gieo 1/3; ngoài trang; cuối khối
        assert f"- D-{fs_locked['id']} Chiếc hộp khóa đồng (cài cắm, chính): chưa được giải." in text
        assert "Nội dung bí mật hộp đồng không được lộ ở locked." not in text
        assert "Lời giải hộp đồng cũng không được in." not in text
        assert (
            f"- D-{fs_due['id']} Lời hứa trả tiền trọ (hậu quả, phụ): "
            "Lan hẹn cuối tuần phải trả đủ tiền nhà. — nên giải hoặc đẩy tới. — nên nhắc."
        ) in text
        assert "  Lời giải dự kiến: Bà chủ đòi trực tiếp trước cửa." in text
        assert f"  Người mang: C-{lan_id} Lan." in text
        assert "  Việc ngoài trang: Chủ nhà ghi sổ nợ gấp đôi tiền lãi. (ngày 5)." in text
        assert "  Đã gieo 1/3 lần, lần gần nhất chương 2, bằng cách passing_detail." in text
        assert "  Cách đã dùng gần đây: passing_detail." in text
        assert "Hai cách gieo gần nhất của hồi này:" in text
        assert "Cách gieo (ghi vào mode khi hint, mention): parallel_scene" in text
        assert "Cách giải (ghi vào mode khi partial, payoff): recontext" in text

        # Thứ tự trong khối Nợ truyện: due/stale trước eligible trước locked
        pos_due = text.index(f"- D-{fs_due['id']} ")
        pos_elig = text.index(f"- D-{fs_elig['id']} ")
        pos_locked = text.index(f"- D-{fs_locked['id']} ")
        assert pos_due < pos_elig < pos_locked

        # P1.4: sự thật theo dõi
        assert (
            f"- F-{sf1['id']} Chủ nhà là người cũ: Bà chủ từng quen cha Lan. (chỉ tác giả biết)\n"
            f"  Ai biết: C-{lan_id} Lan (biết); C-{minh_id} Minh (đang ngờ); "
            f"C-{tu_id} Tư (tin sai: tưởng là người lạ)"
        ) in text
        assert f"- F-{sf2['id']} Mưa bão sắp về: Đài báo bão tối nay. (ai cũng biết)\n  Ai biết: chưa ai." in text

        # P2.1: tuyến ngủ main
        assert (
            f"- Tuyến T-{pt_main['id']} Tìm người mất tích đã 10 chương chưa được đẩy: "
            "cần được đẩy ở chương này (ít nhất một nhịp cốt truyện cho nó)."
        ) in text

        # P2.2: thẻ main có cả hàng body
        assert "  Sức khỏe, thương tích: Đau cổ tay phải" in text
        assert "  Tâm trạng: Cảnh giác" in text

        # P2.3: chapter_one_lines chỉ chứa chương thuộc hồi 2
        assert "- Chương 2: Lan thuê căn phòng góc hẻm." in text
        assert "Dòng tóm tắt hồi 1 không lọt." not in text

        # P3.1: thứ tự đủ 19 sections (không có direction khi trống nhưng sections vẫn có 19 mục)
        sec_names = [s["section"] for s in pack["sections"]]
        assert sec_names == [
            "plot_density",
            "setting_clauses",
            "fixed_facts",
            "narrative_pov",
            "lore_entries",
            "lore_index",
            "previous_arc_summary",
            "plot_position",
            "current_arc_summary",
            "chapter_one_lines",
            "chapter_summaries",
            "plot_threads",
            "foreshadows",
            "characters",
            "main_pair_attitudes",
            "story_facts",
            "now",
            "parallel_scene",
            "direction",
        ]
        markers = [
            "## Mật độ cốt truyện",
            "## Ngôi kể",
            "## Tóm tắt arc trước",
            "## Vị trí trong truyện",
            "## Arc đang viết và hồi vừa đóng",
            "## Các chương trước (một dòng)",
            "## Tóm tắt chương gần",
            "## Tuyến truyện đang mở",
            "## Nợ truyện",
            "## Nhân vật",
            "## Sự thật theo dõi",
            "## Bây giờ",
        ]
        positions = [text.index(m) for m in markers]
        assert positions == sorted(positions)
    finally:
        conn.close()


def test_b_outline_context_pack_cut_order_and_large_book_budget(tmp_path: Path) -> None:
    """b) Thứ tự cắt: arc trước -> nhân vật phụ -> hồi vừa đóng; foreshadows không cắt; sách >=40ch, >=30 nợ, >=20 sự thật ở 60k."""
    conn = open_database(tmp_path / "cut_order.db")
    try:
        book_id = int(create_book(conn, "Sách kiểm cắt")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        sup = create_character(
            conn,
            book_id,
            {"name": "Minh phụ", "tier": "support", "core_json": {"identity": "X" * 120}},
        )
        arc1 = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 1"})
        act1 = create_plot_unit(
            conn, book_id, {"level": "act", "parent_id": arc1["id"], "title": "Hồi 1"}
        )
        conn.execute(
            "UPDATE plot_unit SET status = 'closed', summary = ? WHERE id = ?",
            ("S" * 120, act1["id"]),
        )
        conn.execute(
            "UPDATE plot_unit SET status = 'closed', summary = ? WHERE id = ?",
            ("A" * 140, arc1["id"]),
        )
        conn.commit()

        arc2 = create_plot_unit(conn, book_id, {"level": "arc", "title": "Arc 2"})
        act2 = create_plot_unit(
            conn, book_id, {"level": "act", "parent_id": arc2["id"], "title": "Hồi 2"}
        )
        ch1 = create_chapter(conn, book_id, "C1")
        set_chapter_plot_unit(conn, int(ch1["id"]), int(act2["id"]))
        ch2 = create_chapter(conn, book_id, "C2")
        set_chapter_plot_unit(conn, int(ch2["id"]), int(act2["id"]))

        fs = create_foreshadow(
            conn,
            book_id,
            {"label": "Nợ không thể cắt", "content": "Nội dung nợ.", "kind": "setup"},
        )

        full = build_context_pack(conn, int(ch2["id"]), "outline", budget_chars=60000)
        full_secs = {s["section"]: s for s in full["sections"]}
        assert full_secs["previous_arc_summary"]["chars"] > 0
        assert full_secs["current_arc_summary"]["chars"] > 0

        # Bước 1: cắt previous_arc_summary trước nhân vật phụ
        b1 = full["total_chars"] - 10
        p1 = build_context_pack(conn, int(ch2["id"]), "outline", budget_chars=b1)
        s1 = {s["section"]: s for s in p1["sections"]}
        assert s1["previous_arc_summary"]["chars"] == 0
        assert s1["previous_arc_summary"]["truncated"] is True
        assert s1["characters"]["truncated"] is False
        assert f"C-{sup['id']}" in p1["text"]

        # Bước 2: cắt nhân vật phụ trước dòng Hồi vừa đóng
        b2 = p1["total_chars"] - 10
        p2 = build_context_pack(conn, int(ch2["id"]), "outline", budget_chars=b2)
        s2 = {s["section"]: s for s in p2["sections"]}
        assert s2["characters"]["truncated"] is True
        assert f"C-{sup['id']}" not in p2["text"]
        assert "Hồi vừa đóng gần nhất" in p2["text"]
        assert s2["current_arc_summary"]["truncated"] is False

        # Bước 3: cắt dòng Hồi vừa đóng khi nhân vật phụ đã cắt hết; foreshadows vẫn không bao giờ bị cắt
        b3 = p2["total_chars"] - 10
        p3 = build_context_pack(conn, int(ch2["id"]), "outline", budget_chars=b3)
        s3 = {s["section"]: s for s in p3["sections"]}
        assert s3["current_arc_summary"]["truncated"] is True
        assert "Hồi vừa đóng gần nhất" not in p3["text"]
        assert f"D-{fs['id']}" in p3["text"]
        assert s3["foreshadows"]["truncated"] is False

        p_tiny = build_context_pack(conn, int(ch2["id"]), "outline", budget_chars=1)
        assert p_tiny["over_budget"] is True
        assert f"D-{fs['id']}" in p_tiny["text"]

        # Sách dữ liệu lớn: >= 40 chương, >= 30 nợ, >= 20 sự thật ở ngân sách 60.000
        conn_big = open_database(tmp_path / "big_book.db")
        try:
            b_id = int(create_book(conn_big, "Sách lớn")["id"])
            c_main = create_character(conn_big, b_id, {"name": "Nhân", "tier": "main"})
            big_arc = create_plot_unit(conn_big, b_id, {"level": "arc", "title": "Arc lớn"})
            big_act = create_plot_unit(
                conn_big, b_id, {"level": "act", "parent_id": big_arc["id"], "title": "Hồi lớn"}
            )
            for i in range(1, 43):
                ch_i = create_chapter(conn_big, b_id, f"Chương {i}")
                set_chapter_plot_unit(conn_big, int(ch_i["id"]), int(big_act["id"]))
                if i < 42:
                    conn_big.execute(
                        "UPDATE chapter SET one_line = ?, summary = ? WHERE id = ?",
                        (f"Một dòng chương {i} " + ("x" * 120), f"Tóm tắt chương {i} " + ("y" * 200), ch_i["id"]),
                    )
            conn_big.commit()
            for j in range(1, 32):
                create_foreshadow(
                    conn_big,
                    b_id,
                    {"label": f"Nợ {j}", "content": f"Chi tiết nợ thứ {j} " + ("z" * 120)},
                )
            for k in range(1, 22):
                sf_k = create_story_fact(
                    conn_big,
                    b_id,
                    {"label": f"Sự thật {k}", "content": f"Nội dung sự thật {k} " + ("w" * 120)},
                )
                set_character_knowledge(
                    conn_big,
                    int(sf_k["id"]),
                    int(c_main["id"]),
                    {"status": "knows"},
                )

            last_ch_id = int(
                conn_big.execute(
                    "SELECT id FROM chapter WHERE book_id = ? ORDER BY number DESC LIMIT 1",
                    (b_id,),
                ).fetchone()[0]
            )
            big_pack = build_context_pack(conn_big, last_ch_id, "outline", budget_chars=60000)
            assert big_pack["total_chars"] <= 60000 or big_pack["over_budget"] is True
        finally:
            conn_big.close()
    finally:
        conn.close()


def test_c_k1_debts_and_facts_validation() -> None:
    """c) K1 cho nợ/sự thật, nhãn new_facts qua, nhãn ngoài new_facts chặn, trùng nhãn lỗi khuôn K5, bỏ cảnh báo tạm K1."""
    known = {"C-1", "D-1", "F-1"}  # D-2 resolved không nằm trong known

    bad_debt = _make_outline(
        "C-1",
        ["C-1"],
        beats_s1=[
            make_beat("C-1 nhắc nợ đã đóng.", actors=["C-1"], debt_actions=[{"debt_id": "D-2", "action": "hint"}]),
            make_beat("C-1 nghỉ.", actors=["C-1"], kind="life"),
        ],
    )
    errs_debt = check_outline(bad_debt, known)
    assert errs_debt == [
        {"code": "K1", "message": "Cảnh 1, nhịp 1: nợ truyện 'D-2' không có hoặc đã đóng."}
    ]

    bad_fact = _make_outline(
        "C-1",
        ["C-1"],
        beats_s1=[
            make_beat("C-1 chốt việc.", actors=["C-1"], mode="fixed", outcome="Xong.", reveals=[{"fact_id": "F-99", "to": ["C-1"]}]),
            make_beat("C-1 nghỉ.", actors=["C-1"], kind="life"),
        ],
    )
    errs_fact = check_outline(bad_fact, known)
    assert errs_fact == [
        {
            "code": "K1",
            "message": "Cảnh 1, nhịp 1: sự thật 'F-99' không có thật, cũng không phải nhãn đã khai ở proposals.new_facts.",
        }
    ]

    # Nhãn trùng trong proposals.new_facts -> lỗi khuôn K5
    ok_new_fact = _make_outline(
        "C-1",
        ["C-1"],
        beats_s1=[
            make_beat("C-1 mở thư.", actors=["C-1"], reveals=[{"fact_id": "Lá thư mật", "to": ["C-1"]}]),
            make_beat("C-1 đọc tiếp.", actors=["C-1"], kind="life"),
        ],
        new_facts=[{"label": "Lá thư mật", "content": "Nội dung bức thư."}],
    )
    assert check_outline(ok_new_fact, known) == []

    bad_label_missing = _make_outline(
        "C-1",
        ["C-1"],
        beats_s1=[
            make_beat("C-1 mở thư.", actors=["C-1"], reveals=[{"fact_id": "Nhãn không khai", "to": ["C-1"]}]),
            make_beat("C-1 đọc tiếp.", actors=["C-1"], kind="life"),
        ],
        new_facts=[{"label": "Lá thư mật", "content": "Nội dung bức thư."}],
    )
    assert any(
        e["code"] == "K1" and "sự thật 'Nhãn không khai'" in e["message"]
        for e in check_outline(bad_label_missing, known)
    )

    dup_fact = _make_outline(
        "C-1",
        ["C-1"],
        new_facts=[
            {"label": "Lá thư mật", "content": "A"},
            {"label": "lá thư mật", "content": "B"},
        ],
    )
    errs_dup = check_outline(dup_fact, known)
    assert any(
        e["code"] == "K5" and "nhãn sự thật mới 'lá thư mật' bị trùng." in e["message"]
        for e in errs_dup
    )

    warns = check_outline_warnings(ok_new_fact)
    assert all("chưa có nợ truyện" not in w["message"] for w in warns)


def test_d_k3_blocking_retry_and_mode_warnings(tmp_path: Path) -> None:
    """d) K3: payoff nợ locked chặn + gọi lại 1 lần; payoff eligible qua; hint locked qua; mode thiếu/sai cảnh báo."""
    conn = open_database(tmp_path / "k3.db")
    try:
        book_id = int(create_book(conn, "Sách K3")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        lan_ref = f"C-{lan['id']}"
        ch1 = create_chapter(conn, book_id, "C1")
        save_chapter_content(
            conn,
            int(ch1["id"]),
            "Lan thấy cán dao bạc. Lan nhặt chìa đồng.",
        )
        ch2 = create_chapter(conn, book_id, "C2")

        fs_locked = create_foreshadow(
            conn,
            book_id,
            {
                "label": "Con dao bạc",
                "content": "Con dao cất dưới đáy rương.",
                "weight": "major",
                "nurture_min_plants": 3,
                "nurture_min_chapters": 5,
            },
        )
        create_foreshadow_event(
            conn,
            int(fs_locked["id"]),
            {"chapter_id": int(ch1["id"]), "action": "plant", "quote": "Lan thấy cán dao bạc."},
        )

        fs_elig = create_foreshadow(
            conn,
            book_id,
            {
                "label": "Chìa khóa đồng",
                "content": "Chìa mở hòm thư.",
                "weight": "minor",
                "nurture_min_plants": 1,
                "nurture_min_chapters": 1,
            },
        )
        create_foreshadow_event(
            conn,
            int(fs_elig["id"]),
            {"chapter_id": int(ch1["id"]), "action": "plant", "quote": "Lan nhặt chìa đồng."},
        )

        # Lần 1: payoff trên nợ locked -> K3 chặn; lần 2: hint hợp lệ với mode đúng
        bad_payoff = _make_outline(
            lan_ref,
            [lan_ref],
            beats_s1=[
                make_beat(
                    "Lan rút dao bạc giải mã.",
                    actors=[lan_ref],
                    debt_actions=[{"debt_id": f"D-{fs_locked['id']}", "action": "payoff", "mode": "evidence"}],
                ),
                make_beat("Lan đóng rương.", actors=[lan_ref], kind="life"),
            ],
        )
        good_retry = _make_outline(
            lan_ref,
            [lan_ref],
            beats_s1=[
                make_beat(
                    "Lan thoáng thấy cán dao bạc.",
                    actors=[lan_ref],
                    debt_actions=[{"debt_id": f"D-{fs_locked['id']}", "action": "hint", "mode": "passing_detail"}],
                ),
                make_beat(
                    "Lan dùng chìa khóa đồng mở hòm.",
                    actors=[lan_ref],
                    debt_actions=[{"debt_id": f"D-{fs_elig['id']}", "action": "payoff", "mode": "evidence"}],
                ),
            ],
        )
        transport, recorded = _make_queued_transport(
            [json.dumps(bad_payoff, ensure_ascii=False), json.dumps(good_retry, ensure_ascii=False)]
        )
        run = create_writing_run(
            conn, int(ch2["id"]), "Tiếp tục điều tra.", config=_TEST_AI_CONFIG, transport=transport
        )
        assert run["status"] == "awaiting_outline_approval"
        assert len(recorded) == 2
        retry_prompt = recorded[1]["messages"][-1]["content"]
        assert (
            f'Cảnh 1, nhịp 1: nợ truyện D-{fs_locked["id"]} "Con dao bạc" chưa được giải '
            "(chưa tới cổng hoặc chưa nuôi đủ), chỉ được hint hoặc mention."
        ) in retry_prompt

        # Ca âm trực tiếp hàm _check_outline_ledger
        assert _check_outline_ledger(conn, int(ch2["id"]), good_retry) == []

        # Cảnh báo K3 khi thiếu mode hoặc sai mode
        bad_modes = _make_outline(
            lan_ref,
            [lan_ref],
            beats_s1=[
                make_beat(
                    "Lan nhắc nhẹ.",
                    actors=[lan_ref],
                    debt_actions=[{"debt_id": f"D-{fs_locked['id']}", "action": "hint"}],
                ),
                make_beat(
                    "Lan gợi sai cách.",
                    actors=[lan_ref],
                    debt_actions=[{"debt_id": f"D-{fs_locked['id']}", "action": "mention", "mode": "sai_cach"}],
                ),
            ],
            beats_s2=[
                make_beat(
                    "Lan giải thiếu mode.",
                    actors=[lan_ref],
                    debt_actions=[{"debt_id": f"D-{fs_elig['id']}", "action": "payoff"}],
                ),
                make_beat(
                    "Lan giải sai mode.",
                    actors=[lan_ref],
                    debt_actions=[{"debt_id": f"D-{fs_elig['id']}", "action": "partial", "mode": "khong_co"}],
                ),
            ],
        )
        warns = _outline_ledger_warnings(conn, int(ch2["id"]), bad_modes)
        warn_msgs = [w["message"] for w in warns if w["code"] == "K3"]
        assert f"Cảnh 1, nhịp 1: chưa ghi cách gieo (mode) cho nợ truyện D-{fs_locked['id']}." in warn_msgs
        assert f"Cảnh 1, nhịp 2: cách gieo 'sai_cach' của nợ truyện D-{fs_locked['id']} không có trong danh sách." in warn_msgs
        assert f"Cảnh 2, nhịp 1: chưa ghi cách giải (mode) cho nợ truyện D-{fs_elig['id']}." in warn_msgs
        assert f"Cảnh 2, nhịp 2: cách giải 'khong_co' của nợ truyện D-{fs_elig['id']} không có trong danh sách." in warn_msgs
    finally:
        conn.close()


def test_e_k4_knowledge_rules(tmp_path: Path) -> None:
    """e) K4: chưa biết -> chặn; believes_false -> qua; since_day sau ngày cảnh -> chặn; nhịp trước reveals -> qua; sau reveals -> chặn; common_knowledge -> qua."""
    conn = open_database(tmp_path / "k4.db")
    try:
        book_id = int(create_book(conn, "Sách K4")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})
        lan_ref, minh_ref = f"C-{lan['id']}", f"C-{minh['id']}"

        ch1 = create_chapter(conn, book_id, "C1")
        conn.execute("UPDATE chapter SET story_day_start = 5, story_day_end = 5 WHERE id = ?", (ch1["id"],))
        ch2 = create_chapter(conn, book_id, "C2")
        conn.commit()  # day_offset=0 -> scene_day = 5

        sf_secret = create_story_fact(
            conn, book_id, {"label": "Mật mã két", "content": "Mật mã là 4820."}
        )
        sf_future = create_story_fact(
            conn, book_id, {"label": "Chủ mới tới", "content": "Ông Ba mua lại tiệm."}
        )
        sf_common = create_story_fact(
            conn, book_id, {"label": "Đình làng cháy", "content": "Đêm qua đình làng cháy.", "common_knowledge": True}
        )
        # Minh tin sai sf_secret -> qua; Lan biết sf_future từ ngày 10 (> ngày cảnh 5) -> chặn
        set_character_knowledge(
            conn,
            int(sf_secret["id"]),
            int(minh["id"]),
            {"status": "believes_false", "belief_text": "tưởng là 0000"},
        )
        set_character_knowledge(
            conn,
            int(sf_future["id"]),
            int(lan["id"]),
            {"status": "knows", "since_day": 10},
        )

        # 1) Lan không có hàng ai biết sf_secret -> chặn; Minh believes_false -> qua; common_knowledge -> qua
        o1 = _make_outline(
            lan_ref,
            [lan_ref, minh_ref],
            beats_s1=[
                make_beat("Lan mở két.", actors=[lan_ref], relies_on=[{"character": lan_ref, "fact_id": f"F-{sf_secret['id']}"}]),
                make_beat("Minh thử mã.", actors=[minh_ref], relies_on=[{"character": minh_ref, "fact_id": f"F-{sf_secret['id']}"}]),
            ],
            beats_s2=[
                make_beat("Lan nhắc cháy đình.", actors=[lan_ref], relies_on=[{"character": lan_ref, "fact_id": f"F-{sf_common['id']}"}]),
                make_beat("Lan về.", actors=[lan_ref], kind="life"),
            ],
        )
        errs1 = _check_outline_ledger(conn, int(ch2["id"]), o1)
        assert len(errs1) == 1
        assert errs1[0]["code"] == "K4"
        assert (
            f'Cảnh 1, nhịp 1: {lan_ref} dựa vào sự thật F-{sf_secret["id"]} "Mật mã két" mà chưa biết'
        ) in errs1[0]["message"]

        # 2) since_day (10) > scene_day (5) -> chặn
        o2 = _make_outline(
            lan_ref,
            [lan_ref],
            beats_s1=[
                make_beat("Lan nhắc chủ mới.", actors=[lan_ref], relies_on=[{"character": lan_ref, "fact_id": f"F-{sf_future['id']}"}]),
                make_beat("Lan đi tiếp.", actors=[lan_ref], kind="life"),
            ],
        )
        errs2 = _check_outline_ledger(conn, int(ch2["id"]), o2)
        assert len(errs2) == 1 and errs2[0]["code"] == "K4"

        # 3) Nhịp trước reveals cho Lan -> nhịp sau relies_on qua; nhịp TRƯỚC reveals mà relies_on -> chặn
        o3_ok = _make_outline(
            lan_ref,
            [lan_ref],
            beats_s1=[
                make_beat("Lan đọc mật mã.", actors=[lan_ref], reveals=[{"fact_id": f"F-{sf_secret['id']}", "to": [lan_ref]}]),
                make_beat("Lan bấm mã két.", actors=[lan_ref], relies_on=[{"character": lan_ref, "fact_id": f"F-{sf_secret['id']}"}]),
            ],
        )
        assert _check_outline_ledger(conn, int(ch2["id"]), o3_ok) == []

        o3_bad = _make_outline(
            lan_ref,
            [lan_ref],
            beats_s1=[
                make_beat("Lan bấm trước khi lộ.", actors=[lan_ref], relies_on=[{"character": lan_ref, "fact_id": f"F-{sf_secret['id']}"}]),
                make_beat("Sau đó mới thấy giấy.", actors=[lan_ref], reveals=[{"fact_id": f"F-{sf_secret['id']}", "to": [lan_ref]}]),
            ],
        )
        errs3 = _check_outline_ledger(conn, int(ch2["id"]), o3_bad)
        assert len(errs3) == 1 and errs3[0]["code"] == "K4"
    finally:
        conn.close()


def test_f_k7_warning_and_brief_must_injection(tmp_path: Path) -> None:
    """f) K7: hậu quả due/stale có mặt không chạm -> cảnh báo + tiêm must ở brief (cả AI và lối lùi); mention hoặc vắng mặt -> không."""
    conn = open_database(tmp_path / "k7.db")
    try:
        book_id = int(create_book(conn, "Sách K7")["id"])
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "support"})
        lan_ref, minh_ref = f"C-{lan['id']}", f"C-{minh['id']}"

        ch1 = create_chapter(conn, book_id, "C1")
        save_chapter_content(
            conn,
            int(ch1["id"]),
            "Lan hứa nộp phạt cuối tuần. Minh ghi sổ nợ tiền tiệm.",
        )
        ch2 = create_chapter(conn, book_id, "C2")
        ch3 = create_chapter(conn, book_id, "C3")

        fs_due = create_foreshadow(
            conn,
            book_id,
            {
                "label": "Án phạt nộp phạt",
                "content": "Lan phải nộp phạt cuối tuần.",
                "kind": "consequence",
                "weight": "minor",
                "holder_character_id": int(lan["id"]),
                "due_by_chapter_number": 4,
                "nurture_min_plants": 1,
                "nurture_min_chapters": 1,
            },
        )
        create_foreshadow_event(
            conn,
            int(fs_due["id"]),
            {"chapter_id": int(ch1["id"]), "action": "plant", "quote": "Lan hứa nộp phạt cuối tuần."},
        )
        fs_absent = create_foreshadow(
            conn,
            book_id,
            {
                "label": "Nợ của Minh",
                "content": "Minh đang nợ tiền tiệm.",
                "kind": "consequence",
                "weight": "minor",
                "holder_character_id": int(minh["id"]),
                "due_by_chapter_number": 4,
                "nurture_min_plants": 1,
                "nurture_min_chapters": 1,
            },
        )
        create_foreshadow_event(
            conn,
            int(fs_absent["id"]),
            {"chapter_id": int(ch1["id"]), "action": "plant", "quote": "Minh ghi sổ nợ tiền tiệm."},
        )

        # Cảnh 1 chỉ có Minh (chưa có Lan), cảnh 2 có Lan -> scene_index = 2 cho Lan; fs_absent không có Minh ở o_absent
        outline_untouched = _make_outline(lan_ref, [lan_ref])
        outline_untouched["scenes"][0]["pov"] = lan_ref
        outline_untouched["scenes"][0]["present"] = [lan_ref]  # Lan ở cảnh 1
        warns = _outline_ledger_warnings(conn, int(ch2["id"]), outline_untouched)
        assert warns == [
            {
                "code": "K7",
                "message": (
                    f'Hậu quả "Án phạt nộp phạt" của Lan (D-{fs_due["id"]}) '
                    "đã tới hạn hoặc lâu chưa nhắc mà không nhịp nào chạm; app sẽ dặn bản giao cho thấy nó."
                ),
            }
        ]
        # fs_absent của Minh không có Minh ở present -> không cảnh báo cho Minh
        assert all(f"D-{fs_absent['id']}" not in w["message"] for w in warns)

        # Có nhịp mention nó -> không cảnh báo K7
        outline_touched = _make_outline(
            lan_ref,
            [lan_ref],
            beats_s1=[
                make_beat(
                    "Lan lo chuyện nộp phạt.",
                    actors=[lan_ref],
                    debt_actions=[{"debt_id": f"D-{fs_due['id']}", "action": "mention", "mode": "passing_detail"}],
                ),
                make_beat("Lan mở sổ.", actors=[lan_ref], kind="life"),
            ],
        )
        assert _outline_ledger_warnings(conn, int(ch2["id"]), outline_touched) == []

        # Dàn ý để Lan xuất hiện lần đầu ở cảnh 2
        outline_sc2 = _make_outline(lan_ref, [lan_ref])
        outline_sc2["scenes"][0]["pov"] = minh_ref
        outline_sc2["scenes"][0]["present"] = [minh_ref]
        outline_sc2["scenes"][0]["beats"] = [
            make_beat("Minh ngồi một mình.", actors=[minh_ref]),
            make_beat("Minh pha trà.", actors=[minh_ref], kind="life"),
        ]
        outline_sc2["scenes"][1]["pov"] = lan_ref
        outline_sc2["scenes"][1]["present"] = [lan_ref]

        expected_must = "Cho thấy Lan vẫn đang chịu hậu quả: Án phạt nộp phạt."

        # 1) Lối lùi brief
        update_preset(conn, book_id, {"brief_enabled": False})
        cur_run = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, '', 'briefing', '2026-11-20T10:00:00+07:00')",
            (ch2["id"],),
        )
        run_fb_id = int(cur_run.lastrowid)
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-20T10:00:00+07:00', '2026-11-20T10:00:00+07:00')",
            (ch2["id"], json.dumps(outline_sc2, ensure_ascii=False)),
        )
        conn.commit()
        run_fb = {"id": run_fb_id, "chapter_id": int(ch2["id"]), "book_id": book_id}
        _run_briefing_step(conn, run_fb, outline_sc2, _TEST_AI_CONFIG, None)
        plan_fb = get_chapter_plan(conn, int(ch2["id"]))
        assert plan_fb is not None and plan_fb["brief_json"] is not None
        assert plan_fb["brief_json"]["scenes"][0]["must"] == [
            "Cho thấy Minh vẫn đang chịu hậu quả: Nợ của Minh."
        ]
        assert plan_fb["brief_json"]["scenes"][1]["must"].count(expected_must) == 1
        assert expected_must in (plan_fb["brief_text"] or "")

        # 2) AI brief (bật brief_enabled)
        update_preset(conn, book_id, {"brief_enabled": True})
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-20T10:00:00+07:00', '2026-11-20T10:00:00+07:00')",
            (ch3["id"], json.dumps(outline_sc2, ensure_ascii=False)),
        )
        conn.commit()
        ai_brief = {
            "frame": {"now": "Sáng", "continues_from": ""},
            "scenes": [
                {
                    "scene_index": 1,
                    "setting": "Phòng khách",
                    "pov": {"character": minh_ref, "preoccupied_with": ""},
                    "background": "",
                    "people": [{"character": minh_ref, "now": "lặng lẽ"}],
                    "callbacks": [],
                    "must": [],
                    "lens": "vừa",
                    "physical": "",
                    "beats_plan": make_beats_plan(2),
                },
                {
                    "scene_index": 2,
                    "setting": "Sân sau",
                    "pov": {"character": lan_ref, "preoccupied_with": ""},
                    "background": "",
                    "people": [{"character": lan_ref, "now": "căng thẳng"}],
                    "callbacks": [],
                    "must": [expected_must],  # đã có sẵn -> không nhân đôi
                    "lens": "cận",
                    "physical": "",
                    "beats_plan": make_beats_plan(2),
                },
            ],
            "additions": [],
            "notes_for_next_outline": [],
            "used_ids": [],
        }
        t_brief, _ = _make_queued_transport([json.dumps(ai_brief, ensure_ascii=False)])
        run_brief(conn, int(ch3["id"]), config=_TEST_AI_CONFIG, transport=t_brief)
        plan_ai = get_chapter_plan(conn, int(ch3["id"]))
        assert plan_ai is not None and plan_ai["brief_json"] is not None
        assert plan_ai["brief_json"]["scenes"][1]["must"].count(expected_must) == 1
    finally:
        conn.close()


def test_g_approve_outline_applies_threads_debts_facts_and_rollbacks(tmp_path: Path) -> None:
    """g) Duyệt áp tuyến/nợ/sự thật mới, đổi F-{id}, bỏ mục trỏ sự thật không nhận, lỗi tên/giao dịch lùi, đọc new_threads dạng chuỗi."""
    conn = open_database(tmp_path / "approve_proposals.db")
    try:
        book_id = int(create_book(conn, "Sách duyệt đề xuất")["id"])
        update_preset(conn, book_id, {"brief_enabled": False})
        lan = create_character(conn, book_id, {"name": "Lan", "tier": "main"})
        lan_ref = f"C-{lan['id']}"
        ch1 = create_chapter(conn, book_id, "Ch 1")
        ch2 = create_chapter(conn, book_id, "Ch 2")
        sf_old = create_story_fact(
            conn, book_id, {"label": "Chuyện cũ", "content": "Đã biết từ trước."}
        )
        sf_old_ref = f"F-{sf_old['id']}"

        # Kiểm hàm đọc dễ dãi với chuỗi trong new_threads
        assert _parse_proposed_threads(["Tuyến chuỗi đơn"]) == [
            {"title": "Tuyến chuỗi đơn", "question": "", "level": "sub", "stakes": "medium"}
        ]

        outline_obj = _make_outline(
            lan_ref,
            [lan_ref],
            beats_s1=[
                make_beat(
                    "Lan phát hiện sự thật mới.",
                    actors=[lan_ref],
                    reveals=[
                        {"fact_id": "Mảnh giấy cháy", "to": [lan_ref]},
                        {"fact_id": "Tin đồn bị bỏ", "to": [lan_ref]},
                        {"fact_id": sf_old_ref, "to": [lan_ref]},
                    ],
                ),
                make_beat(
                    "Lan dựa vào cả hai.",
                    actors=[lan_ref],
                    relies_on=[
                        {"character": lan_ref, "fact_id": "Mảnh giấy cháy"},
                        {"character": lan_ref, "fact_id": "Tin đồn bị bỏ"},
                        {"character": lan_ref, "fact_id": sf_old_ref},
                    ],
                ),
            ],
            new_threads=[
                "Tuyến phụ dạng chuỗi",
                {"title": "Tuyến chính bị từ chối", "question": "Ai đứng sau?", "level": "main", "stakes": "high"},
            ],
            new_debts=[
                {
                    "label": "Án nợ Lan",
                    "content": "Lan phải tìm bằng chứng.",
                    "kind": "consequence",
                    "weight": "major",
                    "long_running": True,
                    "holder": lan_ref,
                }
            ],
            new_facts=[
                {"label": "Mảnh giấy cháy", "content": "Trên giấy có chữ ký ông Ba."},
                {"label": "Tin đồn bị bỏ", "content": "Không nhận sự thật này."},
            ],
        )

        # Tạo run ở awaiting_outline_approval (dừng ở bước brief/draft nhanh bằng fallback + mock draft)
        cur_run = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, '', 'awaiting_outline_approval', '2026-11-20T10:00:00+07:00')",
            (ch2["id"],),
        )
        writing_run_id = int(cur_run.lastrowid)
        conn.commit()

        # Tên không có trong đề xuất -> lỗi đúng chữ
        with pytest.raises(ValueError, match="Đề xuất không có trong dàn ý: 'Không tồn tại'."):
            approve_outline(
                conn,
                writing_run_id,
                outline_obj,
                accepted_new_threads=["Không tồn tại"],
            )

        # Lỗi giữa chừng (nhận tuyến hợp lệ + nhận sự thật có nhãn > 200 ký tự) -> rollback toàn bộ
        bad_outline = _make_outline(
            lan_ref,
            [lan_ref],
            new_threads=["Tuyến hợp lệ trước lỗi"],
            new_facts=[{"label": "X" * 201, "content": "Nội dung"}],
        )
        with pytest.raises(ValueError):
            approve_outline(
                conn,
                writing_run_id,
                bad_outline,
                accepted_new_threads=["Tuyến hợp lệ trước lỗi"],
                accepted_new_facts=["X" * 201],
            )
        assert list_plot_threads(conn, book_id) == []
        assert list_story_facts(conn, book_id) == [sf_old]

        # Duyệt thật: cung cấp transport giả cho draft + summarize + update_state (hoặc chỉ kiểm đến đoạn lưu)
        t_after, _ = _make_queued_transport(
            [
                "Lan bước vào phòng cũ và nhìn thấy mảnh giấy cháy nằm dưới chân bàn. " * 20,
                json.dumps(
                    {
                        "one_line": "Lan nhặt mảnh giấy cháy.",
                        "summary": "Lan tìm thấy mảnh giấy cháy có chữ ký ông Ba.",
                        "events": [],
                    },
                    ensure_ascii=False,
                ),
            ]
        )
        approve_outline(
            conn,
            writing_run_id,
            outline_obj,
            accepted_new_threads=["Tuyến phụ dạng chuỗi"],
            accepted_new_debts=["Án nợ Lan"],
            accepted_new_facts=["Mảnh giấy cháy"],
            config=_TEST_AI_CONFIG,
            transport=t_after,
        )

        threads = list_plot_threads(conn, book_id)
        assert len(threads) == 1
        assert threads[0]["title"] == "Tuyến phụ dạng chuỗi"
        assert threads[0]["source"] == "ai"
        assert threads[0]["status"] == "active"
        assert threads[0]["level"] == "sub"
        assert threads[0]["opened_chapter_number"] == int(ch2["number"])

        debts = list_foreshadows(conn, book_id)
        assert len(debts) == 1
        assert debts[0]["label"] == "Án nợ Lan"
        assert debts[0]["content"] == "Lan phải tìm bằng chứng."
        assert debts[0]["source"] == "ai"
        assert debts[0]["kind"] == "consequence"
        assert debts[0]["weight"] == "major"
        assert debts[0]["long_running"] == 1
        assert debts[0]["holder_character_id"] == int(lan["id"])

        facts = list_story_facts(conn, book_id)
        assert len(facts) == 2
        new_fact = next(f for f in facts if f["label"] == "Mảnh giấy cháy")
        new_f_ref = f"F-{new_fact['id']}"

        plan = get_chapter_plan(conn, int(ch2["id"]))
        assert plan is not None
        s1_b1, s1_b2 = plan["outline_json"]["scenes"][0]["beats"][:2]
        assert s1_b1["reveals"] == [
            {"fact_id": new_f_ref, "to": [lan_ref]},
            {"fact_id": sf_old_ref, "to": [lan_ref]},
        ]
        assert s1_b2["relies_on"] == [
            {"character": lan_ref, "fact_id": new_f_ref},
            {"character": lan_ref, "fact_id": sf_old_ref},
        ]
    finally:
        conn.close()


def test_h_migration_032_plot_thread_source(tmp_path: Path) -> None:
    """h) DB bản 031 mở lên bản 32; plot_thread.source mặc định 'author'."""
    raw = _create_v31_database(tmp_path, "migrate_032.db")
    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách 031', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    raw.execute(
        "INSERT INTO plot_thread "
        "(book_id, parent_id, title, content, status, position, deleted, deleted_with_parent) "
        "VALUES (?, NULL, ?, ?, 'active', 1, 0, 0)",
        (book["id"], "Tuyến có sẵn", "Nội dung"),
    )
    raw.commit()
    raw.close()

    conn = open_database(tmp_path / "migrate_032.db")
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        threads = list_plot_threads(conn, int(book["id"]))
        assert len(threads) == 1
        assert threads[0]["source"] == "author"
    finally:
        conn.close()


def test_i_outline_review_js_proposals_static_checks() -> None:
    """i) Kiểm tĩnh outline_review.js: đủ nhãn, 3 khóa nhận đề xuất, cảnh báo trần/lộ, không DOM/style cấm."""
    js_text = (_REPO_ROOT / "web" / "js" / "outline_review.js").read_text(encoding="utf-8")
    for expected in (
        "Mở tuyến này",
        "Nhận chi tiết này",
        "Nhận sự thật này",
        "accepted_new_threads",
        "accepted_new_debts",
        "accepted_new_facts",
        "ol_debt_cap",
        "ol_fact_off",
        "ol_prop_invalid",
    ):
        assert expected in js_text

    assert "chưa áp dụng ở bản này" not in js_text
    assert not re.search(r"\b(innerHTML|outerHTML|insertAdjacentHTML)\b", js_text)
    assert ".style." not in js_text
