"""Bộ kiểm thử giao diện tĩnh và hợp đồng render cho Sổ cốt truyện (4 thẻ), Dòng thời gian và ô đóng hồi ở màn duyệt dàn ý."""

import json
from pathlib import Path
import re
import shutil
import subprocess

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PLOT_LEDGER_JS = _REPO_ROOT / "web" / "js" / "plot_ledger.js"
_PLOT_UNITS_JS = _REPO_ROOT / "web" / "js" / "plot_units.js"
_PLOT_THREADS_JS = _REPO_ROOT / "web" / "js" / "plot_threads.js"
_FORESHADOWS_JS = _REPO_ROOT / "web" / "js" / "foreshadows.js"
_STORY_FACTS_JS = _REPO_ROOT / "web" / "js" / "story_facts.js"
_STORY_EVENTS_JS = _REPO_ROOT / "web" / "js" / "story_events.js"
_WORLD_JS = _REPO_ROOT / "web" / "js" / "world.js"
_INDEX_HTML = _REPO_ROOT / "web" / "index.html"
_OUTLINE_REVIEW_JS = _REPO_ROOT / "web" / "js" / "outline_review.js"


def _assert_dom_and_color_safety(name: str, js_text: str, allow_tree_style: bool = False) -> None:
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
        assert forbidden not in js_text, f"{name} không được dùng {forbidden}"
    if allow_tree_style:
        assert js_text.count(".style.") == 1, f"{name} chỉ được dùng đúng 1 .style. cho --tree-level"
        assert 'style.setProperty("--tree-level"' in js_text
    else:
        assert ".style." not in js_text, f"{name} không được dùng .style."
    assert "textContent" in js_text
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", js_text), f"{name} chứa mã màu hex"
    assert not re.search(r"\brgba?\s*\(", js_text, flags=re.I), f"{name} chứa rgb/rgba"


def test_plot_units_js_labels_and_api_paths() -> None:
    """Kiểm tra plot_units.js có hàm renderPlotUnitsSubsection, đủ nhãn trang mẫu và đủ API mở/xóa/đóng/gộp/AI."""
    js_text = _PLOT_UNITS_JS.read_text(encoding="utf-8")

    assert re.search(r"function\s+renderPlotUnitsSubsection\s*\(", js_text)

    required_labels = (
        "Arc và hồi",
        "Đang viết",
        "Dự định",
        "Đã đóng",
        "Toàn truyện tới nay",
        "chương",
        "Sửa",
        "Mở viết hồi này",
        "Mở viết arc này",
        "Xóa hồi",
        "Xóa arc",
        "Đóng hồi",
        "Đóng arc",
        "Mở lại",
        "Gộp hồi",
        "Gộp arc",
        "Thêm arc",
        "Thêm hồi",
        "Tên",
        "Mục đích",
        "Mở đầu ở tình thế",
        "Kết ở tình thế",
        "Điểm ngoặt",
        "Số chương dự kiến",
        "Các chặng",
        "AI chia hồi",
        "AI chia chặng",
        "Đề xuất của AI",
        "Danh sách vai",
        "Không còn hợp",
        "Bỏ mục này",
        "Giữ lại",
        "Đề xuất sửa hồi",
        "Nhận hồi này",
        "invalid_item_count",
        "Cần gộp lại",
    )
    for label in required_labels:
        assert label in js_text, f"plot_units.js thiếu nhãn: {label!r}"

    assert "character_arcs" not in js_text
    assert "Kế hoạch đổi" not in js_text

    assert re.search(r"/api/books/\$\{[^}]+\}/plot_units", js_text)
    assert 'method: "POST"' in js_text
    assert re.search(r"/api/plot_units/\$\{[^}]+\}`", js_text)
    assert 'method: "PUT"' in js_text
    assert re.search(r"/api/plot_units/\$\{[^}]+\}/open", js_text)
    assert re.search(r"/api/plot_units/\$\{[^}]+\}/purge", js_text)
    assert re.search(r"/api/plot_units/\$\{[^}]+\}/close", js_text)
    assert re.search(r"/api/plot_units/\$\{[^}]+\}/reopen", js_text)
    assert re.search(r"/api/plot_units/\$\{[^}]+\}/consolidate", js_text)
    assert re.search(r"/api/plot_units/\$\{[^}]+\}/plan_suggestion", js_text)


def test_plot_units_js_dom_and_css_safety() -> None:
    """Kiểm tra plot_units.js dùng textContent, không DOM/style cấm và không mã màu cứng."""
    js_text = _PLOT_UNITS_JS.read_text(encoding="utf-8")
    _assert_dom_and_color_safety("plot_units.js", js_text)


def test_world_js_and_index_html_wire_plot_units() -> None:
    """Kiểm tra world.js gộp 4 mục thành Cốt truyện (plot_ledger) và index.html nạp đủ script theo đúng thứ tự."""
    world_text = _WORLD_JS.read_text(encoding="utf-8")
    assert 'id: "plot_ledger"' in world_text
    assert 'title || (isTimeline ? "Biên niên" : isPlot ? "Cốt truyện" : "Thế giới")' in world_text
    assert "_buildWorldAreaShell" in world_text
    assert "_PLOT_AREA_TABS" in world_text
    assert "renderPlotLedgerSubsection(" in world_text
    assert "_LEGACY_PLOT_LEDGER_TABS" in world_text

    html_text = _INDEX_HTML.read_text(encoding="utf-8")
    for script_name in (
        "js/plot_units.js",
        "js/plot_threads.js",
        "js/foreshadows.js",
        "js/story_facts.js",
        "js/plot_ledger.js",
        "js/story_events.js",
    ):
        assert script_name in html_text, f"index.html thiếu {script_name}"
    assert html_text.index("js/story_facts.js") < html_text.index("js/plot_ledger.js")


def test_plot_ledger_js_tabs_and_clean_ids() -> None:
    """Kiểm tra plot_ledger.js có 4 thẻ chọn, createCharacterMultiPicker, cleanPlotDisplayText và an toàn DOM."""
    js_text = _PLOT_LEDGER_JS.read_text(encoding="utf-8")
    assert re.search(r"function\s+renderPlotLedgerSubsection\s*\(", js_text)
    assert re.search(r"function\s+cleanPlotDisplayText\s*\(", js_text)
    assert re.search(r"function\s+createCharacterMultiPicker\s*\(", js_text)
    for tab_label in ("Arc và hồi", "Tuyến truyện", "Mạch ngầm", "Ai biết gì"):
        assert tab_label in js_text
    assert "findings-tab" not in js_text
    assert "findings-tabs" not in js_text
    assert 'lbl.setAttribute("for", selectId)' in js_text
    assert "onJumpToFact" in js_text
    assert "initialExpandedFactId" in js_text
    _assert_dom_and_color_safety("plot_ledger.js", js_text)


def test_plot_threads_and_foreshadows_js_ledger_ui() -> None:
    """Kiểm tra nhãn trang mẫu 1b, đường API, chọn từng người và an toàn DOM của Tuyến truyện & Mạch ngầm."""
    threads_text = _PLOT_THREADS_JS.read_text(encoding="utf-8")
    assert re.search(r"function\s+renderPlotThreadsSubsection\s*\(", threads_text)
    for label in (
        "Tuyến truyện",
        "Thêm tuyến",
        "Tuyến con",
        "Cần để ý",
        "Đang tiến bình thường",
        "th_group_done",
        "Đánh dấu đã xong",
        "Mở lại",
        "Bỏ vào thùng rác",
        "Lấy lại",
        "Xóa hẳn",
        "th_overdue",
        "th_dormant",
    ):
        assert label in threads_text, f"plot_threads.js thiếu nhãn: {label!r}"
    assert re.search(r"/api/books/\$\{[^}]+\}/plot_threads", threads_text)
    assert re.search(r"/api/books/\$\{[^}]+\}/plot_thread_health", threads_text)
    _assert_dom_and_color_safety("plot_threads.js", threads_text, allow_tree_style=True)

    fs_text = _FORESHADOWS_JS.read_text(encoding="utf-8")
    assert re.search(r"function\s+renderForeshadowsSubsection\s*\(", fs_text)
    for label in (
        "Mạch ngầm",
        "Tất cả",
        "Phục bút",
        "Bí mật",
        "Hiểu lầm",
        "Câu hỏi và hậu quả",
        "Cần để ý ngay",
        "Đang ủ và theo dõi",
        "mn_group_done",
        "Thêm mục",
        "Ghi một lần chạm",
        "Mở ở Ai biết gì",
        "mn_auto_dropped",
        "mn_overdue",
        "mn_due_soon",
        "Lần chạm trên trang",
        "Việc ngoài trang",
        "Bạn đặt và trên trang",
        "Sự kiện song song",
        "Nối với sự thật",
        "Dời hạn giải…",
    ):
        assert label in fs_text, f"foreshadows.js thiếu nhãn: {label!r}"
    assert "Từ khóa lộ lời giải" not in fs_text
    assert "Nơi diễn ra" not in fs_text
    assert re.search(r"/api/books/\$\{[^}]+\}/story_events", fs_text)
    assert re.search(r"/api/books/\$\{[^}]+\}/foreshadow_health", fs_text)
    _assert_dom_and_color_safety("foreshadows.js", fs_text)


def test_story_facts_and_story_events_js_ledger_ui() -> None:
    """Kiểm tra Ai biết gì (nhãn mới 8b.8c, thêm/sửa, đặt về chưa biết) và Biên niên (chọn từng người, ngoài trang, 4 nhóm)."""
    facts_text = _STORY_FACTS_JS.read_text(encoding="utf-8")
    assert re.search(r"function\s+renderStoryFactsSubsection\s*\(", facts_text)
    for label in (
        "Ai biết gì",
        "Thêm sự thật",
        "ab_group_watch",
        "Đang giấu hoặc có người hiểu sai",
        "ab_group_done",
        "ab_none_know",
        "Thêm người",
        "Đặt về Chưa biết",
        "Cách biết",
        "Điều người đó tin",
        "Cho người đọc biết trước",
        "char_by_ai_tag",
    ):
        assert label in facts_text, f"story_facts.js thiếu {label!r}"
    assert "Cờ theo dõi" not in facts_text
    assert '? "Có" : "Không"' not in facts_text
    assert 'const row = document.createElement("label")' not in facts_text
    _assert_dom_and_color_safety("story_facts.js", facts_text)

    events_text = _STORY_EVENTS_JS.read_text(encoding="utf-8")
    assert re.search(r"function\s+renderStoryEventsSubsection\s*\(", events_text)
    for label in (
        "Biên niên",
        "Thêm sự kiện",
        "bn_prestory",
        "bn_group_no_act",
        "bn_group_no_chapter",
        "Nhân vật liên quan",
        "Người biết lén",
        "bn_tag_spy",
        "bn_tag_linked",
        "Việc ngoài trang",
        "Gắn với mục mạch ngầm",
        "bn_bound_title",
        "createCharacterMultiPicker(",
        "hidden_witness_ids",
        "foreshadow_id",
        "story_fact_id",
    ):
        assert label in events_text, f"story_events.js thiếu {label!r}"
    assert "Nơi diễn ra" not in events_text
    assert "editor-present-fieldset" not in events_text
    assert 'const offRow = document.createElement("label")' not in events_text
    _assert_dom_and_color_safety("story_events.js", events_text)


def test_flatten_active_tree_contract_and_plot_threads_render() -> None:
    """Chặn lỗi Điểm 1: mọi chỗ dùng _flattenActiveTree phải đọc .item (không dùng .node) và renderPlotThreadsSubsection chạy thực được trên dữ liệu có tuyến."""
    world_src = _WORLD_JS.read_text(encoding="utf-8")
    push_match = re.search(
        r"function\s+_flattenActiveTree\b.*?rows\.push\(\{(.*?)\}\);",
        world_src,
        flags=re.S,
    )
    assert push_match is not None, "Không tìm thấy rows.push trong _flattenActiveTree"
    push_body = push_match.group(1)
    assert re.search(r"\bitem\s*:", push_body), "_flattenActiveTree phải trả khóa item"
    assert not re.search(r"\bnode\s*:", push_body), "_flattenActiveTree không trả khóa node"

    for js_path in (_REPO_ROOT / "web" / "js").glob("*.js"):
        txt = js_path.read_text(encoding="utf-8")
        if "_flattenActiveTree(" not in txt:
            continue
        assert ".item" in txt, f"{js_path.name} gọi _flattenActiveTree nhưng không đọc .item"
        assert not re.search(r"\b(?:row|r)\s*\.\s*node\b", txt), (
            f"{js_path.name} đọc .node từ hàng phẳng của _flattenActiveTree (phải là .item)"
        )

    node_bin = shutil.which("node")
    assert node_bin, "Cần Node.js để kiểm chạy thật renderPlotThreadsSubsection"
    node_script = r"""
const fs = require("fs");
const vm = require("vm");
const makeEl = (tag) => ({
  tagName: String(tag).toUpperCase(),
  className: "",
  textContent: "",
  children: [],
  dataset: {},
  attributes: {},
  style: { setProperty(k, v) { this[k] = v; } },
  classList: {
    add() {},
    remove() {},
    toggle() {},
    contains() { return false; },
  },
  setAttribute(k, v) { this.attributes[k] = String(v); },
  appendChild(c) { this.children.push(c); return c; },
  replaceChildren(...args) { this.children = args; },
  addEventListener() {},
  remove() {},
  querySelectorAll() { return []; },
  querySelector() { return null; },
});
const ctx = vm.createContext({
  console, Set, Map, Array, Object, Number, String, Boolean, JSON, Math, Promise,
  setTimeout: () => 0,
  document: {
    createElement: makeEl,
    createElementNS: (_ns, t) => makeEl(t),
    createTextNode: (t) => ({ nodeValue: t, textContent: t }),
  },
  window: { addEventListener() {}, removeEventListener() {} },
  _uiRenderCollapsible({ title, bodyNode }) {
    const wrap = makeEl("div");
    wrap.querySelector = makeEl;
    wrap.textContent = title;
    if (bodyNode) wrap.appendChild(bodyNode);
    return wrap;
  },
  _uiCreateInfoButton: () => makeEl("button"),
  _uiKeepOneOpen() {},
  callApi: async (url) => {
    if (url.includes("plot_thread_health")) {
      return {
        warnings: [],
        dormant: [{ plot_thread_id: 2, title: "Tuyến ngủ quên thử", rest_chapters: 6 }],
      };
    }
    if (url.includes("plot_threads")) {
      return [
        { id: 1, book_id: 1, parent_id: null, position: 1, title: "Tuyến gốc thử", content: "C1", question: "Q1", level: "main", stakes: "high", status: "active", deleted: 0, deleted_with_parent: 0 },
        { id: 2, book_id: 1, parent_id: 1, position: 1, title: "Tuyến ngủ quên thử", content: "C2", question: "Q2", level: "sub", stakes: "medium", status: "active", deleted: 0, deleted_with_parent: 0 },
        { id: 3, book_id: 1, parent_id: null, position: 2, title: "Tuyến đã xong thử", content: "C3", level: "sub", stakes: "low", status: "done", deleted: 0, deleted_with_parent: 0 },
        { id: 4, book_id: 1, parent_id: null, position: 3, title: "Tuyến đã xóa thử", content: "C4", level: "sub", stakes: "low", status: "active", deleted: 1, deleted_with_parent: 0 },
      ];
    }
    return [];
  },
  showToast() {},
  openModal() {},
  closeModal() {},
});
for (const file of ["web/js/ui_text.js", "web/js/world.js", "web/js/plot_ledger.js", "web/js/plot_threads.js"]) {
  vm.runInContext(fs.readFileSync(file, "utf8"), ctx, { filename: file });
}
const root = makeEl("div");
const collectText = (n) => (n.textContent || "") + " " + (n.children || []).map(collectText).join(" ");
ctx.renderPlotThreadsSubsection(root, { id: 1, title: "Sách thử" })
  .then(() => {
    const out = collectText(root).replace(/\s+/g, " ").trim();
    process.stdout.write(out);
  })
  .catch((err) => {
    console.error(err);
    process.exit(1);
  });
"""
    res = subprocess.run(
        [node_bin, "-e", node_script],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"renderPlotThreadsSubsection lỗi khi chạy thật: {res.stderr}"
    for expected in (
        "Cần để ý (1)",
        "Đang tiến bình thường (1)",
        "Đã xong, tạm gác, thùng rác (2)",
        "Tuyến gốc thử",
        "Tuyến ngủ quên thử",
        "Tuyến đã xong thử",
        "Tuyến đã xóa thử",
    ):
        assert expected in res.stdout, f"Thiếu {expected!r} trong kết quả render: {res.stdout}"


def test_plot_ledger_js_files_never_interpolate_raw_entity_ids() -> None:
    """Bắt M6: các màn Sổ cốt truyện và Dòng thời gian không được dựng chữ hiển thị dạng C-${id}/D-${id}/F-${id}."""
    raw_id_template_re = re.compile(r"(?:[CDFTESG])-\$\{")
    for path in (
        _PLOT_LEDGER_JS,
        _PLOT_UNITS_JS,
        _PLOT_THREADS_JS,
        _FORESHADOWS_JS,
        _STORY_FACTS_JS,
        _STORY_EVENTS_JS,
    ):
        src = path.read_text(encoding="utf-8")
        assert not raw_id_template_re.search(src), (
            f"{path.name} chứa mẫu nội suy mã nội bộ dạng X-${{...}}"
        )


def test_outline_review_js_closes_act_checkbox_and_payload() -> None:
    """Kiểm tra outline_review.js có ô tích đóng hồi, câu gợi ý, câu mới P7 và gán closes_act vào payload."""
    outline_text = _OUTLINE_REVIEW_JS.read_text(encoding="utf-8")

    assert "Đóng hồi sau chương này" in outline_text
    assert "AI đề xuất chương này là chương cuối hồi." in outline_text
    assert "Tuyến, nợ truyện, sự thật mới chưa áp dụng ở bản này." not in outline_text

    assert "Đề xuất đóng hồi" not in outline_text
    assert "và đóng hồi chưa áp dụng" not in outline_text

    assert re.search(
        r"payloadOutline\.proposals\.closes_act\s*=", outline_text
    )
    assert "propState.closesAct" in outline_text
