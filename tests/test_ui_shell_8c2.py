"""Khung chung GĐ8c, 8c.2: thanh bên, cách đếm việc, đổi nền và dải tranh đầu màn."""

from __future__ import annotations

import json
import os
import re
import subprocess

import pytest

from tests.test_landscape import REPO_ROOT, WEB_DIR, _run
from tests.test_ui_layout_8b3 import _run_node

_REPO = json.dumps(str(REPO_ROOT))


def _rail(hash_: str, width: int = 1360, storage: dict | None = None, book: int | None = 5) -> dict:
    return _run_node(
        f"""
        const h = createHarness({{ repoRoot: {_REPO}, hash: {json.dumps(hash_)}, innerWidth: {width},
          initialStorage: {json.dumps(storage or {})} }});
        if ({json.dumps(book)}) h.ctx._writeCurrentBookId({json.dumps(book)});
        h.ctx.updateTopbar({{ visible: true, title: 'Thử' }});
        const get = id => h.doc.getElementById(id);
        console.log(JSON.stringify({{
          mini: get('app-shell').getAttribute('data-rail') === 'mini', canChoose: !get('btn-rail-mini').hidden,
          label: get('rail-mini-t').textContent, inBook: !get('nav-book').hidden }}));
        """
    )


@pytest.mark.parametrize(
    ("hash_", "width", "storage", "mini", "can_choose"),
    [
        ("#/books/5", 1360, {}, False, True),
        ("#/world/characters", 1360, {"novelapp_rail": "mini"}, True, True),
        ("#/chapters/9/edit", 1360, {}, True, True),
        ("#/chapters/9/edit/finding/3", 1360, {"novelapp_rail": "full"}, True, True),
        ("#/chapters/9/read", 1360, {"novelapp_rail_writing": "full"}, False, True),
        ("#/books/5", 1179, {"novelapp_rail": "full"}, True, False),
        ("#/books/5", 1180, {}, False, True),
        ("#/shelf", 1360, {"novelapp_rail": "full"}, True, False),
        ("#/tools", 1360, {}, True, False),
        ("#/shelf", 700, {}, False, False),
    ],
)
def test_rail_width_follows_place_window_and_saved_choice(hash_, width, storage, mini, can_choose) -> None:
    out = _rail(hash_, width, storage)
    assert (out["mini"], out["canChoose"]) == (mini, can_choose)
    assert out["label"] == ("Mở rộng" if mini else "Thu gọn")


def test_each_waiting_item_is_counted_once() -> None:
    """Đề xuất về nhân vật đã nằm trong số của Kiểm tra: Nhân vật chỉ có chấm, thanh trên không cộng lần nữa."""
    out = _run_node(
        f"""
        const h = createHarness({{ repoRoot: {_REPO}, hash: '#/books/5' }});
        const show = (char, check) => {{
          h.ctx._updateRailBadgesFromOverview({{ book: {{ id: 5, title: 'Sách' }}, character_proposal_count: char, check_work_count: check }});
          return ['nav-badge-char', 'nav-badge-check', 'mbar-count'].map(id => {{ const e = h.doc.getElementById(id); return e.hidden ? null : e.textContent; }});
        }};
        console.log(JSON.stringify({{ both: show(2, 5), none: show(0, 0), onlyCheck: show(0, 3) }}));
        """
    )
    assert out["both"] == [" 2 đề xuất chờ xem", "5 việc cần xem", "5 việc cần xem"]
    assert out["none"] == [None, None, None]
    assert out["onlyCheck"] == [None, "3 việc cần xem", "3 việc cần xem"]


def test_character_area_refreshes_the_rail_every_time_it_is_drawn() -> None:
    """Bỏ hay lấy lại nhân vật đều dựng lại khu Nhân vật, nên số ở thanh bên đổi theo ngay."""
    source = (WEB_DIR / "js" / "character_presence.js").read_text(encoding="utf-8")
    area = source[source.index("async function _characterArea(") :]
    assert area.index("_refreshBookRailOverview(bookId,overview);") < area.index("container.replaceChildren(screen)")


def test_rail_groups_and_theme_button_in_index() -> None:
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    book = html[html.index('id="nav-book"') : html.index('id="nav-global"')]
    groups = [re.findall(r'data-nav-key="(\w+)"', part) for part in book.split("<ul ")[1:]]
    assert groups == [
        ["overview", "write", "findings"],
        ["characters", "world", "plot_ledger", "story_events"],
        ["ai_calls", "presets_book", "settings_book"],
    ]
    assert 'id="btn-rail-theme"' in html


def test_theme_turn_flips_the_page_halfway_and_only_once() -> None:
    r = _run(
        """
        V.show(); const p = painters[0]; let flips = 0;
        const flip = () => { flips++; setRoot('theme', 'dark'); };
        V.turnTheme('dark', flip); run(.5); const early = flips; run(.8); const later = flips; run(2);
        const settled = [p.axisAngle, p.darkness, V.isPlaying('theme')];
        /* bấm bỏ qua giữa chừng: tới đích ngay, không quay thêm vòng nữa */
        V.turnTheme('light', () => setRoot('theme', 'light')); run(.3); fire('pointerdown'); fire('click');
        const skipped = [root.dataset.theme, p.axisAngle, p.darkness, V.isPlaying('theme')];
        console.log(JSON.stringify({early, later, flips, settled, skipped}));
        """
    )
    assert (r["early"], r["later"], r["flips"]) == (0, 1, 1)
    assert r["settled"] == [1, 1, False]
    assert r["skipped"] == ["light", 0, 0, False]


def test_water_rests_unless_pointer_is_on_the_picture() -> None:
    r = _run(
        """
        V.show({ restAfter: 1, wakesOn: e => e.clientY < 200 }); run(6);
        const count = y => { const n = V.drawCount(); fire('pointermove', { clientX: 5, clientY: y }); run(.5); return V.drawCount() - n; };
        console.log(JSON.stringify({ paper: count(500), picture: count(100) }));
        """
    )
    assert r["paper"] == 0
    assert r["picture"] > 5


STRIP = r"""
const fs = require('fs'), vm = require('vm');
let shown = 0, ripples = 0;
const calls = [];
const state = { books: [], camera: {}, coveredPart: 0, drum: {}, aspect: 1.5, setBooks(b) { this.books = b; }, addRipple() { ripples++; } };
const V = {
  show() { shown = 1; }, hide() { shown = 0; }, state: () => state, wake() {}, requestDraw() { calls.push('draw'); },
  frameSize: () => ({ aspect: 1.5, height: 800, horizon: .4, gap: .6, mountainHeight: .4 }), isPlaying: () => false,
  mix: (a, b, t) => a + (b - a) * t, easeInOut: t => t, clamp01: t => Math.max(0, Math.min(1, t)),
  takeView: () => ({ horizon: state.camera.horizon }), blendViews(from, to, t) { calls.push(['blend', from.horizon, to.horizon, t]); },
  playTransition(name, s, step, done) { calls.push(name); step(.1); calls.push(['look', container.style.opacity, page.head.style.transform]); step(.9); step(1); done?.(); },
};
class El {
  constructor(top, bottom, classes = []) { this.box = { top, bottom, right: 1200 }; this.classList = { contains: c => classes.includes(c) }; this.dataset = {}; this.offsetParent = {}; this.isConnected = true; this.props = {}; this.style = { setProperty: (k, v) => this.props[k] = v }; }
  getBoundingClientRect() { return { ...this.box, top: this.box.top - win.scrollY, bottom: this.box.bottom - win.scrollY }; }
  closest() { return null; }
  querySelector() { return page.head; }
  querySelectorAll(selector) { return [selector === '.page-head' ? page.head : page.next].filter(Boolean); }
}
const page = { head: null, next: null }, listeners = {};
const area = new El(0, 3000), container = new El(0, 3000), other = new El(0, 0);
other.offsetParent = null;
const root = { dataset: { theme: 'light' }, style: { setProperty() {} } };
const win = {
  innerWidth: 1200, innerHeight: 800, scrollY: 0, location: { hash: '#/books/5' },
  LandscapeProps: { propImageUrl: () => 'x', PROPS: new Proxy({}, { get: () => ({ ratio: 1 }) }) },
  LandscapePainter: { EYE_DISTANCE: 1.4 },
  LandscapeMountain: { layoutBookPeaks: () => ({ peaks: [], aspect: 1.5 }), findSummit: () => ({ top: .8, topX: .75 }) },
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  addEventListener: (t, f) => listeners[t] = f,
};
/* máy quay thật nằm cùng file; ở đây dùng máy quay giả */
Object.defineProperty(win, 'LandscapeView', { get: () => V, set() {} });
const doc = { documentElement: root, createRange: () => ({ selectNodeContents() {}, getBoundingClientRect: () => ({ right: 300 }) }), fonts: { addEventListener() {} }, addEventListener: (t, f) => listeners[t] = f, getElementById: id => ({ 'content-area': area, 'app-root': container })[id] || other };
const context = vm.createContext({ window: win, document: doc, ResizeObserver: class { observe() {} unobserve() {} }, MutationObserver: class { observe() {} },
  requestAnimationFrame: () => 1, cancelAnimationFrame() {}, setTimeout() {}, _getActiveNavKeyFromHash: hash => hash === '#/tools' ? 'tools' : 'overview', JSON });
vm.runInContext(fs.readFileSync('web/js/landscape_view.js', 'utf8'), context);
listeners.DOMContentLoaded();
const S = win.LandscapeStrip;
const strip = () => area.dataset.strip;
"""


def _strip(script: str) -> dict:
    proc = subprocess.run(
        ["node", "-e", STRIP + script], cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8",
        env=os.environ.copy(), check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip())


def test_strip_stands_on_the_real_place_of_the_text_and_scrolls_with_the_page() -> None:
    r = _strip(
        """
        page.head = new El(0, 130); page.next = new El(130, 210);
        S.setVisible(true);
        const top = { strip: strip(), h: area.props['--strip-h'], horizon: state.camera.horizon, covered: state.coveredPart, shown };
        win.scrollY = 100; listeners.scroll(); const mid = { horizon: state.camera.horizon, covered: state.coveredPart };
        win.scrollY = 2000; listeners.scroll(); const n = calls.length; win.scrollY = 2100; listeners.scroll();
        console.log(JSON.stringify({ top, mid, gone: state.coveredPart, extra: calls.length - n }));
        """
    )
    assert r["top"]["strip"] == "on"
    assert r["top"]["h"] == "210px"
    assert r["top"]["shown"] == 1
    assert r["top"]["horizon"] == pytest.approx(1 - 130 / 800)
    assert r["top"]["covered"] == pytest.approx(1 - 230 / 800)
    assert r["mid"]["horizon"] == pytest.approx(1 - 130 / 800 + 100 / 800)
    assert r["mid"]["covered"] == pytest.approx(1 - 130 / 800)
    assert r["gone"] == 1
    assert r["extra"] == 0


def test_strip_waits_while_loading_and_leaves_login_and_focus_mode() -> None:
    r = _strip(
        """
        page.head = new El(0, 130); page.next = new El(130, 200); S.setVisible(true);
        page.head = page.next = null; S.sync(); const loading = [strip(), area.props['--strip-h'], shown];
        page.head = new El(0, 130); S.sync(); const bare = [strip(), area.props['--strip-h']];
        page.head.offsetParent = null; S.sync(); const focus = [strip(), shown];
        page.head.offsetParent = {}; S.sync(); S.setVisible(false); const login = [strip(), shown];
        console.log(JSON.stringify({ loading, bare, focus, login }));
        """
    )
    assert r["loading"] == ["waiting", "200px", 1]
    assert r["bare"] == ["bare", "164px"]
    assert r["focus"] == ["off", 0]
    assert r["login"] == ["off", 0]


def test_sun_touches_its_reflection_only_when_nothing_is_left_to_do() -> None:
    r = _strip(
        """
        page.head = new El(0, 130); page.next = new El(130, 200); S.setVisible(true); const waiting = state.discY;
        page.next = new El(130, 200, ['calm']); page.next.dataset.ruleId = 'editing'; S.sync(); const editing = state.discY;
        page.next = new El(130, 200, ['calm']); page.next.dataset.ruleId = 'nothing'; S.sync();
        console.log(JSON.stringify({ waiting, editing, done: state.discY, radius: state.discRadius, ripples, moved: calls.includes('strip_sun') }));
        """
    )
    assert r["waiting"] == r["editing"] > r["radius"] * 3
    assert r["done"] == pytest.approx(r["radius"] + 0.002)
    assert r["ripples"] == 1
    assert r["moved"] is True


def test_every_page_builder_puts_tabs_below_the_next_line() -> None:
    """Thứ tự trời, nước, giấy: thẻ và tab nằm trong tờ giấy, sau dòng Việc tiếp theo."""
    js = WEB_DIR / "js"
    world = (js / "world.js").read_text(encoding="utf-8")
    assert world.index("screen.appendChild(nextSlot);") < world.index("screen.appendChild(bar);")
    presets = (js / "presets.js").read_text(encoding="utf-8")
    assert presets.index("screen.appendChild(nextSlot);") < presets.index("screen.appendChild(subnavSlot);")
    people = (js / "character_presence.js").read_text(encoding="utf-8")
    assert '_cc(head,next,_ce("div","ed-top",bar),body)' in people


def test_screen_change_plays_on_the_picture_and_leaves_no_trace() -> None:
    r = _strip(
        """
        page.head = new El(0, 130); page.next = new El(130, 200); S.setVisible(true);
        const start = calls.includes('screen');
        page.next = new El(130, 220); S.sync(); const same = calls.includes('screen');
        win.location.hash = '#/world'; page.head = new El(0, 180); page.next = new El(180, 260); S.sync();
        const change = calls.filter(c => Array.isArray(c)), left = [container.style.opacity, page.head.style.transform];
        S.setVisible(false); calls.length = 0; S.setVisible(true);
        console.log(JSON.stringify({ start, same, change, left, arrive: calls.filter(c => Array.isArray(c)), end: [container.style.opacity, page.head.style.transform] }));
        """
    )
    assert (r["start"], r["same"]) == (False, False)
    first, look, _, last = r["change"]
    assert first[1:3] == [pytest.approx(1 - 130 / 800), pytest.approx(1 - 180 / 800)]
    assert 0.15 < look[1] < 1
    assert not look[2]
    assert last[3] == 1
    assert r["left"] == ["", ""]
    # từ đăng nhập vào: không có tranh cũ để đi từ đó, tờ giấy trượt lên
    assert [c[0] for c in r["arrive"]] == ["look"]
    assert "translateY" in r["arrive"][0][2]
    assert r["end"] == ["", ""]


def test_each_screen_stands_at_its_own_corner_of_the_bay_and_gives_way_to_words() -> None:
    r = _strip(
        """
        const count = () => state.corner.length;
        win.location.hash = '#/tools'; page.head = new El(0, 130); page.next = new El(130, 200); page.next.box.right = 500; S.setVisible(true);
        const roomy = state.corner.map(q => q.name);
        page.next.box.right = 1190; S.sync(); const crowded = count();
        page.next.box.right = 500; S.sync(); const back = count();
        win.location.hash = '#/books/5'; S.sync(); const elsewhere = count();
        /* mở thẳng một màn dùng cả bức tranh: lớp vẽ chưa khởi động thì vẫn nhường được */
        V.state = () => null; S.yield();
        console.log(JSON.stringify({ roomy, crowded, back, elsewhere }));
        """
    )
    assert r == {"roomy": ["raft", "float_house", "float_house"], "crowded": 0, "back": 3, "elsewhere": 0}


def _app(script: str) -> dict:
    return _run_node(f"const h = createHarness({{ repoRoot: {_REPO} }}); const ctx = h.ctx, doc = h.doc;\n{script}")


_RIVER = """
ctx.LandscapeProps = { propImageUrl: name => name };
const river = (stops, steps) => { let water; ctx._uiDrawRiver({ querySelector: () => null, offsetParent: {}, offsetHeight: stops.length * 40,
  classList: { contains: c => steps && c === 'steps' }, getBoundingClientRect: () => ({ top: 100 }), prepend: w => water = w,
  children: stops.map((stop, i) => ({ dataset: stop ? { stop } : {}, getBoundingClientRect: () => ({ top: 100 + i * 40, height: 40 }) })) });
  if (!water) return null;
  const parts = [...water.children[0].children], line = cls => (parts.find(p => p.getAttribute('class') === cls).getAttribute('d').match(/[MC]/g) || []).length;
  return { passed: line('river-passed'), ahead: line('river-ahead'), stops: parts.filter(p => p.getAttribute('class').startsWith('river-stop')).length,
    pictures: water.children.slice(1).map(i => i.src), hidden: water.getAttribute('aria-hidden') }; };
"""


def test_river_runs_solid_until_the_place_you_stand() -> None:
    r = _app(
        _RIVER
        + """
        console.log(JSON.stringify({
          waiting: river(['done', 'wait', 'todo', 'todo'], true), working: river(['done', 'done', 'now', 'todo'], true),
          failed: river(['done', 'done', null, 'todo'], true), finished: river(['done', 'done'], true),
          contents: river(['done', 'now', 'done', 'todo'], false), empty: river([], true) }));
        """
    )
    assert r["waiting"] == {"passed": 1, "ahead": 4, "stops": 3, "pictures": ["lantern"], "hidden": "true"}
    assert r["working"] == {"passed": 3, "ahead": 2, "stops": 3, "pictures": ["boat"], "hidden": "true"}
    assert (r["failed"]["passed"], r["failed"]["stops"], r["failed"]["pictures"]) == (2, 3, [])
    assert (r["finished"]["passed"], r["finished"]["ahead"]) == (2, 1)
    # mục lục là khúc giữa dòng: có thêm khúc chảy vào ở đầu và khúc chảy tiếp ở cuối
    assert (r["contents"]["passed"], r["contents"]["ahead"], r["contents"]["pictures"]) == (4, 3, ["boat"])
    assert r["empty"] is None


def test_one_row_open_at_a_time_only_where_the_list_asks_for_it() -> None:
    r = _app(
        """
        const make = keep => { const list = doc.createElement('div'), log = [];
          const rows = [0, 1].map(i => { const row = ctx._uiRenderCollapsible({ title: 'Dòng ' + i, open: i === 0, onToggle: open => log.push([i, open]) }); list.appendChild(row); return row; });
          if (keep) ctx._uiKeepOneOpen(list);
          const head = rows[1].querySelector('.srow-h');
          // khung thử không truyền sự kiện lên khối chứa, nên gọi hộ: lượt đi xuống trước, lượt đi lên sau
          const [before, after] = (list.listeners && list.listeners.click) || [];
          if (before) before({ target: head });
          head.click();
          if (after) after({ target: head });
          return { open: rows.map(x => x.classList.contains('is-open')), aria: rows.map(x => x.querySelector('.srow-h').getAttribute('aria-expanded')), log }; };
        console.log(JSON.stringify({ free: make(false), one: make(true) }));
        """
    )
    assert r["free"]["open"] == [True, True]
    assert r["one"]["open"] == [False, True]
    assert r["one"]["aria"] == ["false", "true"]
    assert r["one"]["log"] == [[1, True], [0, False]]


def test_collapsible_rows_keep_the_arrow_in_the_last_column() -> None:
    """Nơi nào đặt lại cột của dòng gập cũng phải chừa cột cuối cho mũi tên, không thì tên bị ép vào 16px."""
    css = (WEB_DIR / "css" / "app.css").read_text(encoding="utf-8")
    rules = re.findall(r"([^{}]*\.srow-h) \{([^{}]*)\}", css)
    columns = [(sel.strip(), re.search(r"grid-template-columns: ([^;]+);", body)) for sel, body in rules]
    columns = [(sel, found.group(1)) for sel, found in columns if found]
    assert len(columns) >= 9
    assert [sel for sel, value in columns if not value.endswith(" 16px")] == []


def test_leaving_an_unsaved_edit_asks_the_same_question_everywhere() -> None:
    r = _app(
        """
        let asked; ctx._uiConfirm = async o => { asked = o; return true; };
        const left = await ctx._uiConfirmLeave({ title: 'Rời?', body: 'Đang sửa.' });
        console.log(JSON.stringify({ left, asked }));
        """
    )
    assert r["left"] is True
    assert (r["asked"]["cancelLabel"], r["asked"]["confirmLabel"], r["asked"]["danger"]) == ("Ở lại sửa", "Bỏ và đi tiếp", True)
    # trang viết có hộp ba lựa chọn riêng vì còn giữ được bản nháp
    js = {p.name: p.read_text(encoding="utf-8") for p in (WEB_DIR / "js").glob("*.js") if p.name not in {"ui_text.js", "editor.js"}}
    assert [name for name, text in js.items() if "sf_leave_stay" in text or "sf_leave_go" in text] == []
    assert {name for name, text in js.items() if "_uiConfirmLeave({" in text} >= {"presets.js", "settings.js", "world.js"}


def test_empty_screen_has_one_picture_two_lines_and_one_button() -> None:
    r = _app(
        """
        ctx.LandscapeProps = { sketchImageUrl: (name, night) => name + night };
        const box = ctx._uiRenderEmpty({ picture: 'boat', title: 'Trống', body: 'Thêm đi', buttonLabel: 'Thêm' });
        console.log(JSON.stringify({ tags: box.children.map(c => c.tagName.toLowerCase()), src: box.children[0].src, alt: box.children[0].alt }));
        """
    )
    assert r["tags"][0] == "img"
    assert len(r["tags"]) == 4
    assert (r["src"], r["alt"]) == ("boatfalse", "")
    props = (WEB_DIR / "js" / "landscape_props.js").read_text(encoding="utf-8")
    used = set()
    for path in (WEB_DIR / "js").glob("*.js"):
        text = path.read_text(encoding="utf-8")
        used |= set(re.findall(r'picture ?[:=] ?"([a-z0-9]+)"', text))
        assert not re.search(r"_uiRenderEmpty\(\{\s*icon:", text), path.name
    assert {"mountain", "boat", "hall", "bamboo", "lantern", "moon", "sun", "lotus"} <= used
    for name in used - {"mountain", "moon", "sun"}:
        assert re.search(rf"\b{name.rstrip('0123456789')}\b", props), name


def test_ask_ai_menu_says_what_each_item_does() -> None:
    r = _app(
        """
        let opened; ctx._uiOpenMenu = (btn, items) => opened = items;
        const btn = ctx._uiRenderAskAi([{ label: 'Viết lại', hint: 'AI viết một bản khác.' }]); btn.click();
        console.log(JSON.stringify({ text: btn.textContent, popup: btn.getAttribute('aria-haspopup'), opened }));
        """
    )
    assert r["text"].startswith("Nhờ AI")
    assert r["popup"] == "menu"
    assert r["opened"][0]["hint"] == "AI viết một bản khác."


def test_save_bar_can_reach_the_bottom_of_the_window() -> None:
    """Thanh dính đáy theo hộp chứa nó; hộp chỉ cao bằng thanh thì thanh nằm tít cuối trang."""
    css = (WEB_DIR / "css" / "app.css").read_text(encoding="utf-8")
    assert re.search(r"\.savebar-slot \{\s*display: contents;", css)
    assert 'savebarSlot.className = "savebar-slot"' in (WEB_DIR / "js" / "presets.js").read_text(encoding="utf-8")


def test_failed_step_keeps_its_warning_mark_instead_of_a_stop() -> None:
    r = _app(
        """
        const box = doc.createElement('div');
        ctx._renderWritingRunsDom(box, 1, 1, [{ id: 1, book_id: 1, chapter_id: 1, chapter_number: 1, status: 'error', failed_status: 'drafting' }]);
        console.log(JSON.stringify(box.querySelector('.steps').children.map(li => [li.dataset.s, li.dataset.stop || null])));
        """
    )
    assert ["err", None] in r
    assert all(stop == state for state, stop in r if state != "err")
    assert {"done", "err", "todo"} <= {state for state, _ in r}
