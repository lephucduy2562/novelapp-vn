"""Bộ kiểm thử nâng cấp vai dàn ý bản 2 (GĐ6-NV02c)."""

import json
from pathlib import Path
import sqlite3
import unicodedata

import httpx
import pytest

from app.context_pack import (
    DEFAULT_CONTEXT_BUDGET_CHARS,
    ContextBudgetError,
    build_context_pack,
)
from app.pipeline import (
    check_outline,
    create_writing_run,
    list_writing_steps,
    load_prompt_file,
)
from app.pipeline.outline import (
    _OUTLINE_RETRY_PROMPT,
    check_outline_warnings,
)
from app.preset import (
    DEFAULT_PRESET,
    get_effective_preset,
    update_preset,
)
from app.preset.preset import VALID_PLOT_DENSITIES
from tests.beats_helpers import make_beat
from tests.design_doc_helpers import read_design_doc
from app.storage import (
    apply_migrations,
    create_book,
    create_chapter,
    open_database,
)
from app.world import create_character, create_fixed_fact, create_lore_entry
from app.world.character_card import load_character_card_schema

_REPO_ROOT = Path(__file__).resolve().parent.parent

_TEST_AI_CONFIG: dict[str, object] = {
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


def _seed_book_and_chapter(tmp_path: Path) -> tuple[sqlite3.Connection, int, int, int]:
    db_path = tmp_path / "outline_v2.db"
    conn = open_database(db_path)
    apply_migrations(conn)
    book = create_book(conn, "Sách dàn ý v2", description="Mô tả")
    book_id = int(book["id"])
    ch1 = create_chapter(conn, book_id, "Chương 1")
    ch2 = create_chapter(conn, book_id, "Chương 2")
    char = create_character(conn, book_id, {"name": "Lan"})
    return conn, book_id, int(ch2["id"]), int(char["id"])


def _make_beat(
    char_ref: str,
    *,
    kind: str | None = "plot",
    because: str | None = "Vì cần tìm rõ.",
    turn: str | None = None,
) -> dict[str, object]:
    beat = make_beat(
        "Lan hỏi thăm tin tức ở đầu ngõ.",
        kind=kind,
        actors=[char_ref],
    )
    if because is not None:
        beat["because"] = because
    else:
        beat.pop("because", None)
    return beat


def _make_outline(
    char_ref: str,
    beats_per_scene: list[list[dict[str, object]]],
) -> dict[str, object]:
    scenes = []
    for idx, beats in enumerate(beats_per_scene, start=1):
        scenes.append(
            {
                "scene_index": idx,
                "day_offset": idx - 1,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Nhà trọ",
                "pov": char_ref,
                "present": [char_ref],
                "purpose": "Giữ nhịp chương rõ ràng.",
                "beats": beats,
            }
        )
    return {
        "chapter_goal": "Sau chương này Lan hiểu thêm về ngõ nhỏ.",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": "Nối tiếp ngay"},
        "scenes": scenes,
        "ends_on": {"kind": "hình ảnh", "text": "Ánh nắng chiều hắt qua khung cửa."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def _make_queued_transport(responses: list[str]) -> tuple[httpx.MockTransport, list[dict[str, object]]]:
    recorded: list[dict[str, object]] = []
    queue = list(responses)

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        recorded.append(body)
        content = queue.pop(0) if queue else responses[-1]
        if body.get("stream"):
            sse_chunk = json.dumps(
                {
                    "choices": [{"delta": {"content": content}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 10},
                },
                ensure_ascii=False,
            )
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=f"data: {sse_chunk}\n\ndata: [DONE]\n\n",
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}]},
        )

    return httpx.MockTransport(_handler), recorded


def test_outline_v2_prompt_verbatim_and_retry_unchanged():
    """a) outline.md bản 6 chép nguyên văn khung đầu tiên mục ## 1 của reference/bo_nao/08_LOI_DAN_CAC_VAI.md và giữ nguyên lời nhắc thử lại."""
    outline_text, outline_ver = load_prompt_file("outline.md")
    assert outline_ver == 8
    assert '"kind": "plot|life|character"' in outline_text
    assert '"mode": "open|fixed"' in outline_text
    assert _OUTLINE_RETRY_PROMPT == (
        "Dàn ý vừa rồi có lỗi sau. Sửa đúng các chỗ này, giữ nguyên phần còn lại, trả lại trọn JSON:"
    )

    ref_lines = read_design_doc("08_LOI_DAN_CAC_VAI.md").splitlines()
    start_sec = next(i for i, line in enumerate(ref_lines) if line.startswith("## 1. "))
    end_sec = next(i for i in range(start_sec + 1, len(ref_lines)) if ref_lines[i].startswith("## 2. "))
    fence_open = next(i for i in range(start_sec, end_sec) if ref_lines[i].strip() == "```")
    fence_close = next(i for i in range(fence_open + 1, end_sec) if ref_lines[i].strip() == "```")
    expected = "\n".join(ref_lines[fence_open + 1 : fence_close])
    assert outline_text == unicodedata.normalize("NFC", expected)


def test_plot_density_preset_validation_and_defaults(tmp_path: Path):
    """b) plot_density hợp lệ (3 mức), mặc định balanced, từ chối giá trị lạ."""
    assert VALID_PLOT_DENSITIES == frozenset({"slice_of_life", "balanced", "driven"})
    assert DEFAULT_PRESET["plot_density"] == "balanced"
    assert DEFAULT_CONTEXT_BUDGET_CHARS["outline"] == 110000

    conn, book_id, _, _ = _seed_book_and_chapter(tmp_path)
    try:
        assert get_effective_preset(conn, book_id)["plot_density"] == "balanced"

        for value in VALID_PLOT_DENSITIES:
            res = update_preset(conn, book_id, {"plot_density": value})
            assert res["effective_preset"]["plot_density"] == value

        update_preset(conn, None, {"plot_density": "slice_of_life"})
        assert get_effective_preset(conn, None)["plot_density"] == "slice_of_life"

        for bad in ("fast", "", 123, None):
            with pytest.raises(ValueError):
                update_preset(conn, book_id, {"plot_density": bad})
    finally:
        conn.close()


def test_outline_context_pack_plot_density_and_over_budget(tmp_path: Path):
    """c-d) Mật độ cốt truyện theo sách, over_budget không chặn outline."""
    conn, book_id, ch2_id, _ = _seed_book_and_chapter(tmp_path)
    try:
        update_preset(
            conn,
            book_id,
            {
                "plot_density": "driven",
            },
        )
        create_lore_entry(conn, book_id, {"title": "Ngõ vắng", "content": "Một con ngõ lát gạch cũ kỹ."})

        pack = build_context_pack(conn, ch2_id, "outline", direction="Đẩy nhanh")
        assert pack["budget_chars"] == 110000
        assert pack["over_budget"] is False
        names = [s["section"] for s in pack["sections"]]
        assert names[0] == "plot_density"
        assert (
            "## Mật độ cốt truyện\n"
            "Mật độ cốt truyện: Dồn dập — nhiều nhất 20% số nhịp là đời thường hoặc nhân vật; "
            "chương nào cũng có nhịp cốt truyện."
        ) in pack["text"]

        # Đổi mật độ sang slice_of_life -> text đổi tương ứng
        update_preset(conn, book_id, {"plot_density": "slice_of_life"})
        pack_sol = build_context_pack(conn, ch2_id, "outline")
        assert (
            "## Mật độ cốt truyện\n"
            "Mật độ cốt truyện: Đời thường — khoảng 60–80% số nhịp là đời thường hoặc nhân vật; "
            "chương được phép không có nhịp cốt truyện."
        ) in pack_sol["text"]

        # Ngân sách quá nhỏ -> role='outline' KHÔNG ném ContextBudgetError mà trả over_budget=True
        pack_small = build_context_pack(conn, ch2_id, "outline", budget_chars=100)
        assert pack_small["over_budget"] is True
        assert "## Mật độ cốt truyện" in pack_small["text"]

        # Ngược lại, role='draft' VẪN ném ContextBudgetError khi phần bắt buộc vượt ngân sách
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-16T00:00:00+07:00', '2026-11-16T00:00:00+07:00')",
            (ch2_id, json.dumps(_make_outline("C-1", [[_make_beat("C-1")]] * 2))),
        )
        conn.commit()
        long_fact = "Sự thật cố định rất dài. " * 20
        for _ in range(30):
            create_fixed_fact(conn, book_id, long_fact)
        with pytest.raises(ContextBudgetError):
            build_context_pack(conn, ch2_id, "draft", budget_chars=5000)
    finally:
        conn.close()


def test_outline_shape_optional_because_turn_kind_and_mode():
    """e) because, turn, kind, mode tùy chọn; kind lạ bị K5 nêu rõ cảnh, nhịp, giá trị sai."""
    char_ref = "C-1"
    known = {char_ref}

    # Bỏ because, turn, kind hoàn toàn -> vẫn hợp lệ khuôn + K1/K2/K5
    plain_beats = [
        _make_beat(char_ref, kind=None, because=None, turn=None),
        _make_beat(char_ref, kind=None, because="", turn=""),
    ]
    outline = _make_outline(char_ref, [plain_beats, plain_beats, plain_beats, plain_beats])
    assert check_outline(outline, known) == []

    # kind hợp lệ ('plot', 'life', 'character') và mode hợp lệ
    valid_beats = [
        {**_make_beat(char_ref, kind="plot", because="", turn=""), "debt_actions": []},
        _make_beat(char_ref, kind="life", because=None, turn="Thân hơn."),
        _make_beat(char_ref, kind="character", because=None, turn="Lộ tính thẳng."),
    ]
    outline_kinds = _make_outline(char_ref, [valid_beats, valid_beats, valid_beats])
    assert check_outline(outline_kinds, known) == []

    # kind sai giá trị -> K5 chỉ rõ cảnh, nhịp và giá trị sai
    bad_kind = _make_outline(
        char_ref,
        [
            [_make_beat(char_ref, kind="life"), _make_beat(char_ref, kind="action")],
            [_make_beat(char_ref, kind="plot"), _make_beat(char_ref, kind="plot")],
            [_make_beat(char_ref, kind="plot"), _make_beat(char_ref, kind="plot")],
            [_make_beat(char_ref, kind="plot"), _make_beat(char_ref, kind="plot")],
        ],
    )
    errs = check_outline(bad_kind, known)
    assert len(errs) == 1
    assert errs[0]["code"] == "K5"
    assert "cảnh 1" in errs[0]["message"].casefold()
    assert "nhịp 2" in errs[0]["message"].casefold()
    assert "'action'" in errs[0]["message"]

    # mode không phải chuỗi -> K5
    bad_mode = _make_outline(
        char_ref,
        [
            [
                {**_make_beat(char_ref), "debt_actions": [{"debt_id": "D-1", "action": "hint", "mode": 99}]},
                _make_beat(char_ref),
            ],
            [_make_beat(char_ref), _make_beat(char_ref)],
            [_make_beat(char_ref), _make_beat(char_ref)],
            [_make_beat(char_ref), _make_beat(char_ref)],
        ],
    )
    mode_errs = check_outline(bad_mode, known | {"D-1"})
    assert len(mode_errs) == 1
    assert mode_errs[0]["code"] == "K5"


def test_check_outline_warnings_k6_threshold():
    """f) K6 cảnh báo khi hơn 30% nhịp cốt truyện thiếu because."""
    char_ref = "C-1"

    # 10 nhịp plot, 3 thiếu because (30%) -> KHÔNG cảnh báo K6
    beats_30 = [_make_beat(char_ref, kind="plot", because="")] * 3 + [
        _make_beat(char_ref, kind="plot", because="Vì có manh mối.")
    ] * 7
    outline_30 = _make_outline(char_ref, [beats_30[:5], beats_30[5:]])
    assert [w for w in check_outline_warnings(outline_30, "driven") if w["code"] == "K6"] == []

    # 10 nhịp plot, 4 thiếu because (40% > 30%) -> cảnh báo K6
    beats_40 = [_make_beat(char_ref, kind="plot", because="")] * 4 + [
        _make_beat(char_ref, kind="plot", because="Vì có manh mối.")
    ] * 6
    outline_40 = _make_outline(char_ref, [beats_40[:5], beats_40[5:]])
    w_40 = [w for w in check_outline_warnings(outline_40, "driven") if w["code"] == "K6"]
    assert len(w_40) == 1
    assert "4/10" in w_40[0]["message"]

    # Nhịp life/character thiếu because không kích K6; nhịp thiếu kind được tính là plot
    beats_mixed = [_make_beat(char_ref, kind="life", because="")] * 5 + [
        _make_beat(char_ref, kind=None, because="   "),
        _make_beat(char_ref, kind=None, because="Vì cần hỏi."),
    ]
    outline_mixed = _make_outline(char_ref, [beats_mixed])
    w_mixed = [w for w in check_outline_warnings(outline_mixed, "slice_of_life") if w["code"] == "K6"]
    assert len(w_mixed) == 1
    assert "1/2" in w_mixed[0]["message"]


def test_check_outline_warnings_k8_boundaries_all_densities():
    """g) K8 kiểm tra đúng biên trên/dưới cho cả 3 mức mật độ cốt truyện."""
    char_ref = "C-1"

    def _ratio_outline(non_plot_count: int, total: int = 100) -> dict[str, object]:
        beats = [_make_beat(char_ref, kind="life", because=None, turn="Gần hơn.")] * non_plot_count + [
            _make_beat(char_ref, kind="plot", because="Vì.", turn="Khác.")
        ] * (total - non_plot_count)
        return _make_outline(char_ref, [beats])

    # slice_of_life: khoảng 60-80%, cảnh báo ngoài [40, 100]
    assert [w for w in check_outline_warnings(_ratio_outline(39), "slice_of_life") if w["code"] == "K8"]
    assert [w for w in check_outline_warnings(_ratio_outline(40), "slice_of_life") if w["code"] == "K8"] == []
    assert [w for w in check_outline_warnings(_ratio_outline(100), "slice_of_life") if w["code"] == "K8"] == []

    # balanced: khoảng 30-50%, cảnh báo ngoài [10, 70]
    assert [w for w in check_outline_warnings(_ratio_outline(9), "balanced") if w["code"] == "K8"]
    assert [w for w in check_outline_warnings(_ratio_outline(10), "balanced") if w["code"] == "K8"] == []
    assert [w for w in check_outline_warnings(_ratio_outline(70), "balanced") if w["code"] == "K8"] == []
    assert [w for w in check_outline_warnings(_ratio_outline(71), "balanced") if w["code"] == "K8"]

    # driven: khoảng 0-20%, cảnh báo ngoài [0, 40]
    assert [w for w in check_outline_warnings(_ratio_outline(0), "driven") if w["code"] == "K8"] == []
    assert [w for w in check_outline_warnings(_ratio_outline(40), "driven") if w["code"] == "K8"] == []
    assert [w for w in check_outline_warnings(_ratio_outline(41), "driven") if w["code"] == "K8"]

    assert check_outline_warnings({}, "balanced") == []


def test_run_outline_step_warnings_no_retry_and_over_budget_flag(tmp_path: Path):
    """i) Bước lập dàn ý ghi warnings vào gate_results_json mà không gọi lại AI; ghi over_budget khi thiếu ngân sách."""
    conn, book_id, ch2_id, char_id = _seed_book_and_chapter(tmp_path)
    try:
        char_ref = f"C-{char_id}"
        # Dàn ý hợp khuôn nhưng kích K6 (4/11 plot thiếu because), K8 (1/12 = 8% non_plot khi balanced)
        beats_s1 = [_make_beat(char_ref, kind="plot", because="")] * 4
        beats_s2 = [_make_beat(char_ref, kind="plot", because="Vì muốn hỏi.")] * 4
        beats_s3 = [
            _make_beat(char_ref, kind="life", because=None),
            _make_beat(char_ref, kind="plot", because="Vì tiếp tục."),
            _make_beat(char_ref, kind="plot", because="Vì cần xác nhận."),
            _make_beat(char_ref, kind="plot", because="Vì cần chốt."),
        ]
        outline_warn = _make_outline(char_ref, [beats_s1, beats_s2, beats_s3])
        transport1, rec1 = _make_queued_transport([json.dumps(outline_warn, ensure_ascii=False)])

        run1 = create_writing_run(conn, ch2_id, "Thử cảnh báo", config=_TEST_AI_CONFIG, transport=transport1)
        assert run1["status"] == "awaiting_outline_approval"
        assert len(rec1) == 1  # Không thử lại dù có warnings
        step1 = [s for s in list_writing_steps(conn, chapter_id=ch2_id) if s["writing_run_id"] == run1["id"]][0]
        gate1 = step1["gate_results_json"][0]
        assert gate1["result"] == "passed"
        assert gate1["errors"] == []
        codes = {w["code"] for w in gate1["warnings"]}
        assert codes == {"K6", "K8"}
        assert "over_budget" not in gate1

        # Ngân sách nhỏ + dàn ý slice_of_life sạch warnings
        conn.execute("UPDATE writing_run SET status = 'error', failed_status = 'outlining' WHERE id = ?", (run1["id"],))
        conn.commit()
        update_preset(conn, book_id, {"plot_density": "slice_of_life", "context_budget_chars": {"outline": 1200}})
        clean_scene = [_make_beat(char_ref, kind="life", because=None, turn="Thân thiết hơn.")] * 4
        clean_outline = _make_outline(char_ref, [clean_scene, clean_scene])
        transport2, rec2 = _make_queued_transport([json.dumps(clean_outline, ensure_ascii=False)])

        run2 = create_writing_run(conn, ch2_id, "Đời thường quá ngân sách", config=_TEST_AI_CONFIG, transport=transport2)
        assert run2["status"] == "awaiting_outline_approval"
        assert len(rec2) == 1
        step2 = [s for s in list_writing_steps(conn, chapter_id=ch2_id) if s["writing_run_id"] == run2["id"]][0]
        gate2 = step2["gate_results_json"][0]
        assert gate2["warnings"] == []
        assert gate2["over_budget"] is True
    finally:
        conn.close()


def test_outline_v2_ui_markers_for_plot_density_and_warnings():
    """Kiểm tra tĩnh UI có mật độ cốt truyện (cấp sách), .lvl.observe và mục Nên xem."""
    presets_js = (_REPO_ROOT / "web" / "js" / "presets.js").read_text(encoding="utf-8")
    assert "plot_density" in presets_js
    assert "Mật độ cốt truyện" in presets_js
    for key in ("slice_of_life", "balanced", "driven"):
        assert key in presets_js

    app_css = (_REPO_ROOT / "web" / "css" / "app.css").read_text(encoding="utf-8")
    assert ".lvl.observe" in app_css
    assert "var(--mark-observe)" in app_css

    outline_review_js = (_REPO_ROOT / "web" / "js" / "outline_review.js").read_text(encoding="utf-8")
    assert "warnings" in outline_review_js
    assert '"observe"' in outline_review_js
    assert "ol_lvl_observe" in outline_review_js
