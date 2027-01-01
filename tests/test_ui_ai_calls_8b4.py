"""Kiểm thử X2 phía trình duyệt (Node VM) cho GD8b-NV04: Xem lần gọi AI."""

from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import subprocess

import httpx

from app.storage import create_book, create_chapter, open_database, save_chapter_content
from app.world import create_character
from tests.test_ai_calls_view import _make_auth_client
from tests.test_api import _make_api_sample_outline
from tests.test_book_overview import _setup_authed_client

REPO_ROOT = Path(__file__).resolve().parent.parent

_HARNESS_JS = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');

function createHarness(options = {}) {
  const repoRoot = options.repoRoot;
  const storageMap = new Map(Object.entries(options.initialStorage || {}));
  const docListeners = {};
  const winListeners = {};
  const byId = new Map();
  const toasts = [];
  const navigated = [];
  const eventSources = [];

  class ClassList {
    constructor() { this._s = new Set(); }
    add(...cs) { cs.forEach(c => c && this._s.add(c)); }
    remove(...cs) { cs.forEach(c => this._s.delete(c)); }
    toggle(c, f) {
      const on = f === undefined ? !this._s.has(c) : Boolean(f);
      on ? this._s.add(c) : this._s.delete(c);
      return on;
    }
    contains(c) { return this._s.has(c); }
    toString() { return [...this._s].join(' '); }
  }

  class El {
    constructor(tag, id = '') {
      this.tagName = String(tag || 'DIV').toUpperCase();
      this.nodeType = 1;
      this._id = '';
      this.attributes = {};
      this.childNodes = [];
      this.parentElement = null;
      this.listeners = {};
      this.dataset = {};
      this.hidden = false;
      this.disabled = false;
      this.checked = false;
      this.selected = false;
      this.value = '';
      this.placeholder = '';
      this.htmlFor = '';
      this.href = '';
      this.isConnected = true;
      this.scrollTop = 0;
      this.scrollHeight = 500;
      this.clientHeight = 200;
      this.style = { setProperty() {}, removeProperty() {} };
      this.classList = new ClassList();
      if (id) this.id = id;
    }
    get id() { return this._id; }
    set id(v) {
      if (this._id && byId.get(this._id) === this) byId.delete(this._id);
      this._id = String(v || '');
      if (this._id) byId.set(this._id, this);
    }
    get parentNode() { return this.parentElement; }
    get className() { return this.classList.toString(); }
    set className(v) {
      this.classList._s = new Set(String(v || '').split(/\s+/).filter(Boolean));
    }
    get type() { return this.attributes.type || ''; }
    set type(v) { this.setAttribute('type', v); }
    get children() { return this.childNodes.filter(c => c.nodeType === 1); }
    get options() { return this.children.filter(c => c.tagName === 'OPTION'); }
    get textContent() {
      return this.childNodes.map(c => c.nodeType === 3 ? c.nodeValue : c.textContent).join('');
    }
    set textContent(v) {
      this.childNodes = [];
      if (v !== '' && v !== null && v !== undefined) {
        this.childNodes.push({ nodeType: 3, nodeValue: String(v), parentElement: this });
      }
    }
    appendChild(c) {
      if (c && typeof c === 'object') {
        c.parentElement = this;
        this.childNodes.push(c);
        if (this.tagName === 'SELECT' && c.tagName === 'OPTION' && (c.selected || this.childNodes.length === 1)) {
          if (!this.value || c.selected) this.value = String(c.value);
        }
      }
      return c;
    }
    replaceChildren(...nodes) {
      this.childNodes = [];
      for (const n of nodes) this.appendChild(n);
    }
    append(...nodes) {
      for (const n of nodes) this.appendChild(typeof n === 'object' ? n : { nodeType: 3, nodeValue: String(n) });
    }
    removeChild(c) {
      const idx = this.childNodes.indexOf(c);
      if (idx >= 0) this.childNodes.splice(idx, 1);
      return c;
    }
    remove() {
      if (this.parentElement) this.parentElement.removeChild(this);
    }
    setAttribute(k, v) {
      this.attributes[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k === 'value') this.value = String(v);
      if (k === 'hidden') this.hidden = true;
      if (k === 'class') this.className = String(v);
      if (k === 'href') this.href = String(v);
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = String(v);
      }
    }
    getAttribute(k) {
      if (k === 'id') return this._id || null;
      if (k === 'class') return this.className || null;
      if (k === 'href') return this.href || null;
      return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null;
    }
    removeAttribute(k) {
      delete this.attributes[k];
      if (k === 'hidden') this.hidden = false;
    }
    hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k); }
    addEventListener(ev, fn) {
      (this.listeners[ev] = this.listeners[ev] || []).push(fn);
    }
    removeEventListener(ev, fn) {
      if (!this.listeners[ev]) return;
      this.listeners[ev] = this.listeners[ev].filter(f => f !== fn);
    }
    dispatchEvent(ev) {
      const type = typeof ev === 'string' ? ev : ev.type;
      const e = typeof ev === 'string' ? { type, target: this, preventDefault() {}, stopPropagation() {} } : ev;
      if (!e.target) e.target = this;
      for (const fn of (this.listeners[type] || []).slice()) fn(e);
    }
    click() {
      if (this.disabled) return;
      this.dispatchEvent({ type: 'click', target: this, preventDefault() {}, stopPropagation() {} });
    }
    focus() { doc.activeElement = this; }
    blur() {}
    scrollIntoView() {}
    closest(sel) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (matches(cur, sel)) return cur;
        cur = cur.parentElement;
      }
      return null;
    }
    contains(target) {
      let cur = target;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentElement;
      }
      return false;
    }
    getBoundingClientRect() { return { top: 40, left: 40, right: 200, bottom: 80, width: 160, height: 40 }; }
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.children || []) {
          if (matches(c, sel)) out.push(c);
          walk(c);
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  }

  function matches(el, sel) {
    if (!el || el.nodeType !== 1) return false;
    return String(sel).split(',').some(group => {
      const parts = group.trim().split(/\s+/).filter(Boolean);
      if (!parts.length) return false;
      const last = parts[parts.length - 1];
      if (!matchesSimple(el, last)) return false;
      let cur = el.parentElement;
      for (let i = parts.length - 2; i >= 0; i--) {
        while (cur && !matchesSimple(cur, parts[i])) cur = cur.parentElement;
        if (!cur) return false;
        cur = cur.parentElement;
      }
      return true;
    });
  }

  function matchesSimple(el, s) {
    const attrRe = /\[([^\]=~^$*]+)(?:="([^"]*)")?\]/g;
    let m;
    let rest = s;
    while ((m = attrRe.exec(s)) !== null) {
      const val = el.getAttribute(m[1]);
      if (m[2] !== undefined ? val !== m[2] : val === null) return false;
      rest = rest.replace(m[0], '');
    }
    const idRe = /#([A-Za-z0-9_-]+)/g;
    while ((m = idRe.exec(rest)) !== null) {
      if (el.id !== m[1]) return false;
      rest = rest.replace(m[0], '');
    }
    const clsRe = /\.([A-Za-z0-9_-]+)/g;
    while ((m = clsRe.exec(rest)) !== null) {
      if (!el.classList.contains(m[1])) return false;
      rest = rest.replace(m[0], '');
    }
    if (rest && rest !== '*') {
      if (el.tagName !== rest.toUpperCase()) return false;
    }
    return true;
  }

  function isVisible(el) {
    let cur = el;
    while (cur && cur.nodeType === 1) {
      if (cur.hidden) return false;
      if (cur.classList && cur.classList.contains('hidden')) return false;
      cur = cur.parentElement;
    }
    return true;
  }

  const root = new El('div', 'app-root');
  const body = new El('body');
  const docEl = new El('html');
  const doc = {
    body,
    documentElement: docEl,
    hidden: false,
    activeElement: body,
    createElement: (t) => new El(t),
    createElementNS: (_ns, t) => new El(t),
    createTextNode: (v) => {
      const n = { nodeType: 3, _v: String(v), parentElement: null };
      Object.defineProperty(n, 'nodeValue', { get() { return this._v; }, set(x) { this._v = String(x); } });
      Object.defineProperty(n, 'textContent', { get() { return this._v; }, set(x) { this._v = String(x); } });
      return n;
    },
    getElementById: (id) => byId.get(id) || null,
    querySelector: (sel) => body.querySelector(sel),
    querySelectorAll: (sel) => body.querySelectorAll(sel),
    contains: (target) => body.contains(target),
    addEventListener: (ev, fn) => { (docListeners[ev] = docListeners[ev] || []).push(fn); },
    removeEventListener: (ev, fn) => {
      if (docListeners[ev]) docListeners[ev] = docListeners[ev].filter(f => f !== fn);
    },
  };
  body.appendChild(root);
  const pageHeader = new El('div', 'page-header');
  pageHeader.appendChild(new El('button', 'btn-back'));
  pageHeader.appendChild(new El('h1', 'page-title'));
  body.appendChild(pageHeader);
  ['ui-scrim', 'ui-dialog', 'ui-drawer', 'ui-popover', 'ui-menu', 'toast', 'app-nav', 'narrow-note', 'modal-root'].forEach(id => {
    const node = new El('div', id);
    if (id.startsWith('ui-') || id === 'toast' || id === 'narrow-note') node.hidden = true;
    body.appendChild(node);
  });

  class FakeEventSource {
    constructor(url) {
      this.url = url;
      this.listeners = {};
      this.onmessage = null;
      this.onerror = null;
      this.closed = false;
      eventSources.push(this);
    }
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
    emit(ev, dataObj) {
      if (this.closed) return;
      const e = { data: JSON.stringify(dataObj || {}) };
      if (ev === 'message') {
        if (typeof this.onmessage === 'function') this.onmessage(e);
      } else {
        for (const fn of (this.listeners[ev] || [])) fn(e);
      }
    }
    close() { this.closed = true; }
  }

  const win = {
    innerWidth: 1360,
    innerHeight: 820,
    location: { hash: '#/books/1/writing_steps', pathname: '/' },
    localStorage: {
      getItem: (k) => storageMap.has(k) ? storageMap.get(k) : null,
      setItem: (k, v) => storageMap.set(k, String(v)),
      removeItem: (k) => storageMap.delete(k),
    },
    addEventListener: (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); },
    removeEventListener: (ev, fn) => {
      if (winListeners[ev]) winListeners[ev] = winListeners[ev].filter(f => f !== fn);
    },
    confirm: () => true,
    alert: () => {},
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    getComputedStyle: () => ({}),
    setTimeout, clearTimeout, setInterval, clearInterval,
    document: doc,
    EventSource: FakeEventSource,
  };

  const sandbox = {
    window: win,
    document: doc,
    localStorage: win.localStorage,
    navigator: { clipboard: { writeText: async () => {} } },
    EventSource: FakeEventSource,
    HTMLElement: El,
    Node: El,
    URL, URLSearchParams,
    console,
    setTimeout, clearTimeout, setInterval, clearInterval,
    Promise, Date, Math, JSON, Object, Array, String, Number, Boolean, RegExp, Map, Set, Error,
    encodeURIComponent, decodeURIComponent, parseInt, parseFloat, isNaN,
    fetch: async (url, opts) => {
      const r = await (options.onFetch ? options.onFetch(url, opts) : { ok: true, status: 200, json: async () => ({}) });
      const status = r.status !== undefined ? r.status : 200;
      const ok = r.ok !== undefined ? r.ok : (status >= 200 && status < 300);
      return {
        ok, status,
        headers: { get: () => 'application/json' },
        json: r.json || (async () => r.body),
        text: r.text || (async () => JSON.stringify(r.body)),
      };
    },
  };
  win.window = win;
  sandbox.globalThis = sandbox;
  const ctx = vm.createContext(sandbox);

  for (const rel of ['ui_text.js', 'api.js', 'world.js', 'app.js', 'shelf.js', 'book.js', 'writing_runs.js', 'writing_steps.js', 'writing_live.js', 'outline_review.js', 'findings.js', 'editor.js']) {
    const full = path.join(repoRoot, 'web', 'js', rel);
    vm.runInContext(fs.readFileSync(full, 'utf8'), ctx, { filename: rel });
  }
  ctx._uiTextRef = vm.runInContext('UI_TEXT', ctx);
  ctx._editorStepWordsRef = vm.runInContext('_EDITOR_STEP_WORDS', ctx);
  ctx.showToast = (msg, opts) => { toasts.push({ msg: String(msg && msg.title ? msg.title : msg), opts }); };
  ctx.navigateTo = (h) => { navigated.push(h); win.location.hash = h; };
  return { ctx, doc, win, root, toasts, navigated, eventSources, isVisible, winListeners };
}
"""


def _run_node(script: str, payload: object) -> dict:
    full = _HARNESS_JS + "\n(async () => {\nconst data = " + json.dumps(payload, ensure_ascii=False) + ";\n" + script + "\n})().catch(e => { console.error(e); process.exit(1); });"
    proc = subprocess.run(["node", "-"], input=full, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert proc.returncode == 0, f"Node lỗi:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _get_json(client, path: str):
    r = client.get(path)
    assert r.status_code == 200, f"GET {path} -> {r.status_code}: {r.text}"
    return r.json()


def _editor_responses(client, chapter_id: int) -> dict:
    """Thu phản hồi thật theo đường dẫn mà trang viết yêu cầu."""
    chapter = f"/api/chapters/{chapter_id}"
    book = f"/api/books/{_get_json(client, chapter)['book_id']}"
    paths = [
        chapter, book, f"{book}/chapters", f"{book}/overview", f"{book}/token_usage",
        f"{book}/characters", f"{book}/characters?include_deleted=true",
        f"{book}/style_avoid_pairs", f"{book}/plot_threads",
        f"{chapter}/chapter_context", f"{chapter}/chapter_plan",
        f"{chapter}/chapter_versions", f"{chapter}/writing_runs",
        f"{chapter}/findings?status=open", f"{chapter}/proposals",
        "/api/writing_runs", f"/api/writing_steps?chapter_id={chapter_id}",
        f"/api/writing_steps?book_id={book.rsplit('/', 1)[1]}",
    ]
    responses = {path: _get_json(client, path) for path in paths}
    for version in responses[f"{chapter}/chapter_versions"]:
        path = f"{chapter}/chapter_versions/{version['id']}"
        responses[path] = _get_json(client, path)
    for step in responses[f"/api/writing_steps?chapter_id={chapter_id}"]:
        path = f"/api/writing_steps/{step['id']}"
        responses[path] = _get_json(client, path)
    return responses


def test_ai_calls_screen_and_detail_and_cost_and_overview_card(tmp_path: Path) -> None:
    """X2: màn Lần gọi AI (3 next.ai, lọc, nhãn Kết thúc, chưa biết, chỉ xem), ngăn chi tiết, Chi phí cả sách, thẻ Tổng quan."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        b = create_book(conn, title="Bến đò mùa lũ")
        ch1 = create_chapter(conn, b["id"], "Nước lên")
        ch2 = create_chapter(conn, b["id"], "Lên đê")
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'd1', 'done', NULL, '', '2026-12-18T10:00:00+07:00')",
            (ch1["id"],),
        )
        r1 = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'd2', 'error', 'drafting', 'Lỗi mạng', '2026-12-19T10:00:00+07:00')",
            (ch2["id"],),
        )
        r2 = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        # Chương 1 có dàn ý đạt và bước sửa văn dùng bản lùi.
        conn.execute(
            "INSERT INTO writing_step (book_id, writing_run_id, chapter_id, role, model, input_json, output_text, input_tokens, output_tokens, reasoning_tokens, cached_input_tokens, elapsed_ms, first_token_ms, max_output_tokens_sent, max_output_tokens_source, attempt_index, error, error_kind, prompt_version, switches_json, gate_results_json, packet_log_json, created_at) "
            "VALUES (?, ?, ?, 'outline', 'm-test', ?, '{\"ok\":1}', 1000, 200, 50, 100, 5000, 800, 8000, 'role', 1, '', NULL, '{\"outline.md\":7}', '{}', '[{\"gate\":\"outline\",\"result\":\"passed\",\"errors\":[]}]', ?, '2026-12-18T10:01:00+07:00')",
            (
                b["id"], r1, ch1["id"],
                json.dumps({"messages": [{"role": "user", "content": "Đầu vào thử"}], "params": {"temperature": 0.7, "max_tokens": 8000, "reasoning_effort": "medium"}}),
                json.dumps({"blocks": [{"group": "fixed_facts", "label": "Sự thật cố định", "chars": 120, "status": "sent", "droppable": False}, {"group": "lore_entries", "label": "Sổ thiết lập", "chars": 200, "status": "trimmed", "droppable": True, "reason": "vượt trần"}], "dropped_items": [{"group": "lore_entries"}]}),
            ),
        )
        conn.execute(
            "INSERT INTO writing_step (book_id, writing_run_id, chapter_id, role, model, input_json, output_text, input_tokens, output_tokens, elapsed_ms, attempt_index, error, error_kind, prompt_version, switches_json, gate_results_json, created_at) "
            "VALUES (?, ?, ?, 'refine', 'm-test', '{}', 'bản nháp', NULL, NULL, 3000, 1, '', NULL, '{}', '{}', '[{\"gate\":\"refine\",\"result\":\"fell_back\",\"errors\":[]}]', '2026-12-18T10:03:00+07:00')",
            (b["id"], r1, ch1["id"]),
        )
        # Ch2: 2 lần thử draft (lần 1 truncated_output lỗi, lần 2 đạt; 1 lần rate_limited để kiểm next.ai)
        conn.execute(
            "INSERT INTO writing_step (book_id, writing_run_id, chapter_id, role, model, input_json, output_text, input_tokens, output_tokens, elapsed_ms, attempt_index, error, error_kind, prompt_version, switches_json, gate_results_json, created_at) "
            "VALUES (?, ?, ?, 'draft', 'm-test', '{}', 'cắt', 500, 100, 2000, 1, 'Cắt', 'truncated_output', '{}', '{}', '[]', '2026-12-19T10:01:00+07:00')",
            (b["id"], r2, ch2["id"]),
        )
        s_retry1 = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.execute(
            "INSERT INTO writing_step (book_id, writing_run_id, chapter_id, role, model, input_json, output_text, input_tokens, output_tokens, elapsed_ms, attempt_index, error, error_kind, prompt_version, switches_json, gate_results_json, created_at) "
            "VALUES (?, ?, ?, 'draft', 'm-test', '{}', 'đạt', 600, 400, 4000, 2, '', NULL, '{}', '{}', '[]', '2026-12-19T10:02:00+07:00')",
            (b["id"], r2, ch2["id"]),
        )
        s_retry2 = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.execute(
            "INSERT INTO writing_step (book_id, writing_run_id, chapter_id, role, model, input_json, output_text, input_tokens, output_tokens, elapsed_ms, attempt_index, error, error_kind, prompt_version, switches_json, gate_results_json, created_at) "
            "VALUES (?, ?, ?, 'draft', 'm-test', '{}', '', NULL, NULL, 1000, 3, 'Lỗi 429', 'rate_limited', '{}', '{}', '[]', '2026-12-19T10:03:00+07:00')",
            (b["id"], r2, ch2["id"]),
        )
        conn.commit()

    ov = _get_json(client, f"/api/books/{b['id']}/overview")
    usage = _get_json(client, f"/api/books/{b['id']}/token_usage")
    steps_ch1 = _get_json(client, f"/api/writing_steps?chapter_id={ch1['id']}")
    steps_ch2 = _get_json(client, f"/api/writing_steps?chapter_id={ch2['id']}")
    detail_outline = _get_json(client, f"/api/writing_steps/{steps_ch1[-1]['id']}")
    detail_retry1 = _get_json(client, f"/api/writing_steps/{s_retry1}")
    detail_retry2 = _get_json(client, f"/api/writing_steps/{s_retry2}")
    snapshots = {}
    for status in ("done", "drafting", "refining"):
        with closing(open_database(db_path)) as conn:
            conn.execute(
                "UPDATE writing_run SET status = ?, failed_status = NULL, error = '' WHERE id = ?",
                (status, r2),
            )
            conn.commit()
        snapshots[status] = _get_json(client, f"/api/books/{b['id']}/overview")
    payload = {
        "snapshots": snapshots,
        "bookId": b["id"], "ch1Id": ch1["id"], "ch2Id": ch2["id"],
        "ov": ov, "usage": usage,
        "stepsCh1": steps_ch1, "stepsCh2": steps_ch2,
        "details": {
            str(detail_outline["id"]): detail_outline,
            str(s_retry1): detail_retry1,
            str(s_retry2): detail_retry2,
        },
        "sRetry1": s_retry1, "sRetry2": s_retry2,
    }
    out = _run_node(
        """
        const h = createHarness({
          repoRoot: """ + json.dumps(str(REPO_ROOT)) + """,
          onFetch: async (url) => {
            if (url.includes('/overview')) return { body: data.ov };
            if (url.includes('/token_usage')) return { body: data.usage };
            if (url.includes('/writing_steps?book_id=')) return { body: [...data.stepsCh2, ...data.stepsCh1] };
            const dm = url.match(/\\/api\\/writing_steps\\/(\\d+)$/);
            if (dm && data.details[dm[1]]) return { body: data.details[dm[1]] };
            return { body: [] };
          },
        });
        await h.ctx.renderBookAiCallsScreen(h.root, data.bookId, null);
        // Mở thêm chương 1
        const ch1Btn = h.root.querySelectorAll('.ai-run-h').find(b => b.textContent.includes('Viết chương 1'));
        ch1Btn.click();
        await new Promise(r => setTimeout(r, 20));
        const fullTxt = h.root.textContent;
        const buttons = h.root.querySelectorAll('button').map(b => b.textContent.trim());
        const badActionBtns = buttons.filter(t => ['Chạy tiếp', 'Dừng', 'Viết chương', 'Đổi model'].includes(t));
        const infoKeys = h.root.querySelectorAll('[data-info]').map(el => el.getAttribute('data-info'));
        const invalidInfos = infoKeys.filter(k => !h.ctx._uiTextRef.info[k]);

        // Lọc Chỉ lần có lỗi
        const runNames = () => h.root.querySelectorAll('.ai-run').map(el => el.textContent).join(' ');
        const filterErrors = (on) => {
          const box = h.doc.getElementById('ai-only-errors');
          box.checked = on;
          box.dispatchEvent('change');
        };
        filterErrors(true);
        const errOnlyTxt = runNames();

        // Trở về Tất cả rồi lọc theo chương 1
        filterErrors(false);
        const chSel = h.root.querySelector('select');
        chSel.value = String(data.ch1Id);
        chSel.dispatchEvent('change');
        const filterCh1Txt = runNames();
        chSel.value = '';
        chSel.dispatchEvent('change');

        // Thẻ con Chi phí cả sách
        const costTab = h.root.querySelectorAll('.tab').find(b => b.textContent === 'Chi phí cả sách');
        costTab.click();
        const total = h.root.querySelector('.ai-total').textContent;
        const tables = h.root.querySelectorAll('.tbl').filter(h.isVisible).map(table =>
          table.querySelectorAll('tbody tr').map(tr => tr.children.map(td => td.textContent)));
        const costTxt = h.root.textContent;

        // Ngăn chi tiết lần gọi có packet_log_json
        await h.ctx.openAiCallDetailDrawer(data.details[Object.keys(data.details)[0]].id, null, data.stepsCh1);
        const drwOutlineTxt = h.doc.getElementById('ui-drawer').textContent;
        const drawer = h.doc.getElementById('ui-drawer');
        const labels = drawer.querySelectorAll('dt').map(el => el.textContent);
        const folds = drawer.querySelectorAll('.srow-h .srow-t').map(el => el.textContent);
        const foot = drawer.querySelector('.ai-note').textContent;

        // Ngăn chi tiết lần gọi không có packet_log_json + chuỗi thử lại (>= 2 lần)
        await h.ctx.openAiCallDetailDrawer(data.sRetry1, null, data.stepsCh2);
        const drwRetryTxt = h.doc.getElementById('ui-drawer').textContent;
        const retryLinks = h.doc.getElementById('ui-drawer').querySelectorAll('.chain button');
        retryLinks[1].click();
        await new Promise(r => setTimeout(r, 20));
        const switchedTitle = h.doc.getElementById('ui-drw-t').textContent;

        // Thẻ Tổng quan: có số, thiếu token
        await h.ctx.renderBookScreen(h.root, data.bookId);
        const ovCardTxt = h.root.querySelector('.ov-side').textContent;
        const ovInfos = h.root.querySelectorAll('[data-info]').map(el => el.getAttribute('data-info'));
        const invalidOvInfos = ovInfos.filter(k => !h.ctx._uiTextRef.info[k]);

        // 3 điều next.ai
        const nextRunErr = h.ctx._pickAiNextState(data.ov, data.usage,
          data.stepsCh2.find(step => step.error_kind === 'rate_limited'));
        const nextRunDraft = h.ctx._pickAiNextState(data.snapshots.drafting, data.usage, null);
        const nextRunRefine = h.ctx._pickAiNextState(data.snapshots.refining, data.usage, null);
        const nextNothing = h.ctx._pickAiNextState(data.snapshots.done, data.usage, null);

        console.log(JSON.stringify({
          fullTxt, badActionBtns, infoKeys, invalidInfos, errOnlyTxt, filterCh1Txt,
          total, costTxt, drwOutlineTxt, drwRetryTxt, switchedTitle,
          tables, labels, folds, foot,
          ovCardTxt, ovInfos, invalidOvInfos,
          nextErrRule: nextRunErr.rule.id, nextErrReason: nextRunErr.rule.text,
          nextDraftBtn: nextRunDraft.rule.button, nextRefineBtn: nextRunRefine.rule.button,
          nextNothingRule: nextNothing.rule.id,
        }));
        """,
        payload,
    )
    assert out["badActionBtns"] == []
    assert out["invalidInfos"] == []
    assert "ai_page" in out["infoKeys"] and "ai_tokens" in out["infoKeys"]
    assert "ov_cost" in out["ovInfos"] and out["invalidOvInfos"] == []
    assert "Báo lùi" in out["fullTxt"]
    assert "Gọi lại, rồi đạt" in out["fullTxt"]
    assert "Đạt" in out["fullTxt"]
    assert "chưa biết" in out["fullTxt"]
    assert "chương 1" not in out["errOnlyTxt"]
    assert "chương 2" in out["errOnlyTxt"]
    assert "chương 1" in out["filterCh1Txt"] and "chương 2" not in out["filterCh1Txt"]
    assert out["total"].startswith(
        "Cả sách đã gọi AI 5 lần, gửi đi 2,1 nghìn token, nhận về 700 token, mất 15 giây. "
        "Trong đó 50 token là suy nghĩ, 100 token lấy từ bộ đệm."
    )
    roles, chapters = out["tables"]
    assert ["Lập dàn ý", "1", "1.000", "200", "50", "5 giây", ""] in roles
    assert ["2 · Lên đê", "3", "1.100", "500", "7 giây", ""] in chapters
    assert out["labels"] == [
        "Bắt đầu", "Chờ chữ đầu", "Tổng thời gian", "Model",
        "Trần đầu ra đã gửi", "Token gửi đi", "Token nhận về", "Trong đó suy nghĩ", "Lấy từ bộ đệm",
        "Lý do kết thúc",
    ]
    assert out["folds"] == [
        "Đầu vào đã gửi", "Câu trả lời của AI", "Tham số", "Phiên bản lời dặn", "Công tắc", "Cửa kiểm",
    ]
    assert out["foot"] == (
        "Trang này chỉ để xem. Muốn chạy tiếp hay đổi model thì làm ở trang viết và Thiết lập."
    )
    assert "lần gọi không ghi được số token" in out["costTxt"]
    assert "Theo bước" in out["costTxt"] and "Theo chương" in out["costTxt"]
    assert "Bắt buộc" in out["drwOutlineTxt"]
    assert "Bị cắt bớt" in out["drwOutlineTxt"]
    assert "Các lần thử của bước này" in out["drwRetryTxt"]
    assert "Gói gửi đi: đã chọn" not in out["drwRetryTxt"]
    assert f"#{s_retry2}" in out["switchedTitle"]
    assert "AI đã dùng cho sách" in out["ovCardTxt"]
    assert "5 lần gọi, gửi đi 2,1 nghìn token, nhận về 700 token." in out["ovCardTxt"]
    assert "lần gọi không ghi được số token" in out["ovCardTxt"]
    assert out["nextErrRule"] == "run_error" and "quá số lần gọi" in out["nextErrReason"]
    assert out["nextDraftBtn"] == "Xem chữ đang hiện"
    assert not out["nextRefineBtn"]
    assert out["nextNothingRule"] == "nothing"


def test_pack_three_texts_interrupted_and_chron_error(tmp_path: Path) -> None:
    """X2: Ngăn AI sẽ nhận gì, 3 chỗ chữ 5.7, last_activity_at, lỗi Lưu lại biên niên."""
    def _reject_request(request):
        return httpx.Response(400, json={"error": {"message": "Yêu cầu không hợp lệ"}})

    client, db_path, _ = _make_auth_client(tmp_path, httpx.MockTransport(_reject_request))
    with closing(open_database(db_path)) as conn:
        b = create_book(conn, title="Sách thử")
        ch = create_chapter(conn, b["id"], "Chương 1")
        char = create_character(conn, b["id"], {"name": "Lan", "tier": "main"})
        save_chapter_content(conn, ch["id"], "Lan nhìn ra sông.", source="manual")
        conn.commit()
    brief_url = f"/api/chapters/{ch['id']}/context_pack?role=brief"
    missing = client.get(brief_url)
    assert missing.status_code == 409
    with closing(open_database(db_path)) as conn:
        outline = _make_api_sample_outline(f"C-{char['id']}", "")
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, brief_text, approved_at, created_at) "
            "VALUES (?, ?, '{\"scenes\":[],\"used_ids\":[]}', 'Bản giao chương 1.', '2026-12-19T09:00:00+07:00', '2026-12-19T09:00:00+07:00')",
            (ch["id"], json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()
    responses = _editor_responses(client, ch["id"])
    draft_url = f"/api/chapters/{ch['id']}/context_pack?role=draft"
    responses[draft_url] = _get_json(client, draft_url)
    responses[brief_url] = _get_json(client, brief_url)
    with closing(open_database(db_path)) as conn:
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'Viết', 'error', 'drafting', 'Ngắt luồng', '2026-12-19T10:00:00+07:00')",
            (ch["id"],),
        )
        conn.commit()
    failure = client.post(f"/api/chapters/{ch['id']}/summarize")
    assert failure.status_code == 502, failure.text

    out = _run_node(
        """
        let missingOutline = false;
        const h = createHarness({
          repoRoot: """ + json.dumps(str(REPO_ROOT)) + """,
          onFetch: async (url) => {
            if (url.endsWith('/summarize')) return data.failure;
            if (missingOutline && url === data.briefUrl) return data.missing;
            return { body: data.responses[url] };
          },
        });

        // 1. Thẻ Tổng quan trống
        await h.ctx.renderBookScreen(h.root, 1);
        const ovEmptyTxt = h.root.querySelector('.ov-side').textContent;

        // 2. Ba chỗ chữ 5.7
        const rAfterHere = h.ctx._evaluateEditorNextRule({
          currentChapterId: 1, currentChapterNumber: 1,
          activeBookRun: { chapter_id: 1, chapter_number: 1, status: 'updating_state' },
        });
        const rOtherNoCheck = h.ctx._evaluateEditorNextRule({
          currentChapterId: 1, currentChapterNumber: 1, bookWorkCount: 0,
          activeBookRun: { chapter_id: 2, chapter_number: 2, status: 'drafting' },
        });
        const rOtherBoth = h.ctx._evaluateEditorNextRule({
          currentChapterId: 1, currentChapterNumber: 1, bookWorkCount: 0,
          activeBookRun: { chapter_id: 2, chapter_number: 2, status: 'refining' },
        });
        const rOtherWithWork = h.ctx._evaluateEditorNextRule({
          currentChapterId: 1, currentChapterNumber: 1, bookWorkCount: 3,
          activeBookRun: { chapter_id: 2, chapter_number: 2, status: 'refining' },
        });
        const afterDraft = ['refining', 'summarizing'].map(status => [
          h.ctx._evaluateEditorNextRule({
            currentChapterId: 1, currentChapterNumber: 1,
            activeBookRun: { chapter_id: 1, chapter_number: 1, status },
          }).rule.text,
          h.ctx._uiGetMessage('sf_run_editing', {
            step: h.ctx._editorStepWordsRef[status], n: 1,
          }).title,
        ]);
        const rHereOutline = h.ctx._evaluateEditorNextRule({
          currentChapterId: 1, currentChapterNumber: 1,
          activeBookRun: { chapter_id: 1, chapter_number: 1, status: 'outlining' },
        });
        const rHereDraft = h.ctx._evaluateEditorNextRule({
          currentChapterId: 1, currentChapterNumber: 1,
          activeBookRun: { chapter_id: 1, chapter_number: 1, status: 'drafting' },
        });

        // 2b. sf_run_editing chữ thường + khối Lượt ở chương khác chỉ thuộc sách hiện tại và bỏ lỗi chương giữa
        const sfEditingMsg = h.ctx._uiGetMessage('sf_run_editing', { step: h.ctx._editorStepWordsRef.updating_state, n: 1 });
        const runBoxHost = h.doc.createElement('div');
        h.ctx._setWritingRunChapterContext({
          bookId: 1,
          chapterNumber: 1,
          middleLockedChapterIds: new Set([3]),
        });
        h.ctx._renderWritingRunsDom(runBoxHost, 1, 1, [
          { id: 10, book_id: 1, chapter_id: 2, chapter_number: 2, chapter_title: 'C2 cùng sách', status: 'drafting' },
          { id: 11, book_id: 1, chapter_id: 3, chapter_number: 3, chapter_title: 'C3 giữa lỗi', status: 'error', failed_status: 'drafting' },
          { id: 12, book_id: 2, chapter_id: 99, chapter_number: 1, chapter_title: 'Sách khác', status: 'drafting' },
        ]);
        const otherRunsTxt = runBoxHost.textContent;

        // 3. Hộp việc gián đoạn dùng last_activity_at
        h.ctx._openInterruptedRunsDialog(
          [{ id: 5, book_id: 1, chapter_id: 1, chapter_number: 1, failed_status: 'drafting', created_at: '2026-12-19T01:00:00+07:00', last_activity_at: '2026-12-19T09:42:00+07:00' }],
          [{ id: 1, title: 'T' }],
          () => {}
        );
        const gdTxt = h.doc.getElementById('ui-dialog').textContent;
        h.ctx._uiCloseDialog(false, true);

        const drawer = h.doc.getElementById('ui-drawer');
        // 4. Ngăn AI sẽ nhận gì (sạch, chưa lưu -> w_pack_dirty, thiếu dàn ý -> w_pack_need_outline) & lỗi nút Lưu lại biên niên
        await h.ctx.renderEditorScreen(h.root, 1);
        const packBtn = h.root.querySelectorAll('button').find(b => b.textContent === 'Xem AI sẽ nhận gì');
        packBtn.click();
        await new Promise(r => setTimeout(r, 30));
        const packTxt = h.doc.getElementById('ui-drawer').textContent;
        const packInfos = h.doc.getElementById('ui-drawer').querySelectorAll('[data-info]').map(el => el.getAttribute('data-info'));
        const invalidPackInfos = packInfos.filter(k => !h.ctx._uiTextRef.info[k]);
        // Đánh dấu chưa lưu rồi mở lại ngăn -> hiện w_pack_dirty (dùng tờ giấy chia đoạn 8b.6)
        const ta = h.ctx._editorState ? h.ctx._editorState.textarea : h.root.querySelector('textarea');
        if (ta) {
          ta.value = 'Lan nhìn ra sông có thêm chữ mới.';
          ta.dispatchEvent({ type: 'input' });
        }
        packBtn.click();
        await new Promise(r => setTimeout(r, 30));
        const packDirtyTxt = h.doc.getElementById('ui-drawer').textContent;
        // Chuyển sang Chuẩn bị cảnh (409 thiếu dàn ý)
        h.doc.getElementById('ui-drawer').querySelectorAll('.seg button')[1].click();
        await new Promise(r => setTimeout(r, 30));
        const briefTxt = drawer.textContent;
        missingOutline = true;
        drawer.querySelectorAll('.seg button')[2].click();
        await new Promise(r => setTimeout(r, 30));
        h.doc.getElementById('ui-drawer').querySelectorAll('.seg button')[1].click();
        await new Promise(r => setTimeout(r, 30));
        const packNeedOutlineTxt = h.doc.getElementById('ui-drawer').textContent;

        // Bấm Lưu lại biên niên (xác nhận hộp chưa lưu) -> lỗi AI -> w_chron_failed, không có 'Chạy tiếp'
        const chronBtn = h.root.querySelectorAll('button').find(b => b.textContent === 'Lưu lại biên niên');
        chronBtn.click();
        await new Promise(r => setTimeout(r, 20));
        const confirmBtn = h.doc.getElementById('ui-dialog').querySelector('.btn-primary');
        if (confirmBtn) confirmBtn.click();
        await new Promise(r => setTimeout(r, 40));
        const chronErrTxt = h.root.querySelector('.editor-chron-error-host').textContent;

        console.log(JSON.stringify({
          ovEmptyTxt, afterDraft, briefTxt,
          rOtherWithWork: rOtherWithWork.rule.text,
          rAfterHere: rAfterHere.rule.text,
          rOtherNoCheck: rOtherNoCheck.rule.text,
          rOtherBoth: rOtherBoth.rule.text,
          rHereOutlineBtn: rHereOutline.rule.button,
          rHereDraftBtn: rHereDraft.rule.button,
          sfEditingTitle: sfEditingMsg.title,
          otherRunsTxt,
          gdTxt,
          packTxt, packDirtyTxt, packInfos, invalidPackInfos, packNeedOutlineTxt, chronErrTxt,
        }));
        """,
        {
            "responses": responses, "briefUrl": brief_url,
            "missing": {"status": missing.status_code, "body": missing.json()},
            "failure": {"status": failure.status_code, "body": failure.json()},
        },
    )
    assert "Chưa gọi AI lần nào cho sách này." in out["ovEmptyTxt"]
    assert "cập nhật sổ truyện" in out["rAfterHere"]
    assert "cập nhật sổ truyện" in out["sfEditingTitle"]
    for messages, action in zip(out["afterDraft"], ("sửa văn", "ghi biên niên"), strict=True):
        assert all(action in message for message in messages)
    assert out["rOtherWithWork"] == out["rOtherBoth"]
    assert "C2 cùng sách" in out["otherRunsTxt"]
    assert "C3 giữa lỗi" not in out["otherRunsTxt"]
    assert "Sách khác" not in out["otherRunsTxt"]
    assert out["rOtherNoCheck"] == "AI đang viết chương 2. Trong lúc chờ, bạn sửa chương 1."
    assert out["rOtherBoth"] == "Lượt viết chương 2 đang ở bước Sửa văn. Trong lúc chờ, bạn vẫn đọc và sửa được các chương khác."
    assert not out["rHereOutlineBtn"]
    assert out["rHereDraftBtn"] == "Xem chữ đang hiện"
    assert "09:42" in out["gdTxt"]
    assert all(section["label"] in out["briefTxt"] for section in responses[brief_url]["sections"])
    assert out["invalidPackInfos"] == []
    assert all(k in out["packInfos"] for k in ("ed_pack", "ed_pack_step", "ed_pack_cap"))
    assert "Bắt buộc" in out["packTxt"]
    assert "Chương có thay đổi chưa lưu" in out["packDirtyTxt"]
    assert "Chương chưa có dàn ý được duyệt." in out["packNeedOutlineTxt"]
    assert "Chưa ghi được biên niên." in out["chronErrTxt"]
    assert "Chạy tiếp" not in out["chronErrTxt"]


def test_live_screen_only_after_click(tmp_path: Path) -> None:
    """Z1: kiểm cả lúc vào trang và khi còn chờ phản hồi duyệt dàn ý."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        book = create_book(conn, title="Bến sông")
        chapter = create_chapter(conn, book["id"], "Qua đò")
        char = create_character(conn, book["id"], {"name": "Lan", "tier": "main"})
        writing_run_id = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, error, created_at) "
            "VALUES (?, 'Viết', 'awaiting_outline_approval', '', '2026-12-19T10:00:00+07:00')",
            (chapter["id"],),
        ).lastrowid
        outline = _make_api_sample_outline(f"C-{char['id']}", "")
        _insert_step(conn, book, chapter, writing_run_id, "outline", json.dumps(outline), 1)
        conn.commit()
    waiting = _editor_responses(client, chapter["id"])
    with closing(open_database(db_path)) as conn:
        conn.execute("UPDATE writing_run SET status = 'drafting' WHERE id = ?", (writing_run_id,))
        conn.commit()
    drafting = _editor_responses(client, chapter["id"])
    run = _get_json(client, f"/api/writing_runs/{writing_run_id}")
    out = _run_node(
        """
        const check = async approve => {
          let responses = approve ? data.waiting : data.drafting;
          let finish;
          const h = createHarness({
            repoRoot: """ + json.dumps(str(REPO_ROOT)) + """,
            onFetch: async (url, opts) => {
              if (url.endsWith('/approve_outline') && opts.method === 'POST') {
                responses = data.drafting;
                return new Promise(resolve => { finish = () => resolve({ body: data.run }); });
              }
              return { body: responses[url] };
            },
          });
          h.win.location.hash = '#/chapters/' + data.chapterId + '/edit';
          const flush = () => new Promise(resolve => setImmediate(resolve));
          const button = label => h.root.querySelectorAll('button').find(b => b.textContent.trim() === label);
          const live = '#/writing_runs/' + data.run.id + '/live';
          const closed = () => !h.navigated.includes(live) && h.eventSources.length === 0;
          await h.ctx.renderEditorScreen(h.root, data.chapterId);
          await flush();
          const onEntry = closed();
          let pending = true;
          if (approve) {
            // Kích hoạt đúng nhịp làm mới sau một giây khi lệnh duyệt còn đang chờ.
            const timers = [];
            const schedule = h.ctx.setTimeout;
            h.ctx.setTimeout = (callback, delay) =>
              delay === 1000 ? timers.push(callback) : schedule(callback, delay);
            button('Duyệt và viết').click();
            await flush();
            h.ctx.setTimeout = schedule;
            if (!finish || !timers.length) throw new Error('Chưa gửi lệnh duyệt hoặc thiếu nhịp làm mới');
            for (const tick of timers) tick();
            await flush();
            pending = closed();
            finish();
            await flush();
          }
          const beforeClick = closed();
          const running = h.root.textContent.includes('Lượt viết đang chạy. Theo dõi ở ô phía trên.');
          button('Xem chữ đang hiện').click();
          await flush();
          const opened = h.navigated.at(-1) === live;
          h.ctx.stopWritingRunPolling();
          return {onEntry, pending, beforeClick, running, opened};
        };
        const cases = [await check(false), await check(true)];
        const screen = createHarness({
          repoRoot: """ + json.dumps(str(REPO_ROOT)) + """,
          onFetch: async url => ({ body: data.drafting[url] }),
        });
        await screen.ctx.renderBookAiCallsScreen(screen.root, data.run.book_id);
        const endings = screen.root.querySelectorAll('.ai-run tbody tr').map(row => row.children[2].textContent.trim());
        screen.root.isConnected = false;
        console.log(JSON.stringify({cases, endings}));
        """,
        {"chapterId": chapter["id"], "waiting": waiting, "drafting": drafting, "run": run},
    )
    assert "Đang nhận chữ" in out["endings"]
    for case in out["cases"]:
        assert case == {
            "onEntry": True, "pending": True, "beforeClick": True, "running": True,
            "opened": True,
        }


def _insert_step(conn, book, chapter, writing_run_id, role, output, minute, attempt=1, cut=False):
    """Ghi một lần gọi để đọc lại qua cả API danh sách lẫn API chi tiết."""
    return conn.execute(
        "INSERT INTO writing_step (book_id, chapter_id, writing_run_id, role, model, "
        "input_json, output_text, input_tokens, output_tokens, reasoning_tokens, "
        "cached_input_tokens, elapsed_ms, first_token_ms, finish_reason, "
        "max_output_tokens_sent, max_output_tokens_source, attempt_index, error, "
        "error_kind, prompt_version, switches_json, gate_results_json, packet_log_json, created_at) "
        "VALUES (?, ?, ?, ?, 'm-test', ?, ?, 1200, ?, 30, 80, 2000, 350, ?, "
        "8000, 'role', ?, ?, ?, ?, '{}', ?, NULL, ?)",
        (
            book["id"], chapter["id"], writing_run_id, role,
            json.dumps({"messages": [{"role": "user", "content": "Viết"}],
                        "params": {"temperature": 0.7, "max_tokens": 8000}}),
            output, 8000 if cut else 300, "length" if cut else "stop", attempt,
            "Bị cắt" if cut else "", "truncated_output" if cut else None,
            json.dumps({f"{role}.md": 1}),
            json.dumps([{"gate": "outline", "result": "passed", "errors": []}])
            if role == "outline" else "[]",
            f"2026-12-19T10:{minute:02d}:00+07:00",
        ),
    ).lastrowid


def test_ai_call_heading_order_and_retry_after_filter(tmp_path: Path) -> None:
    """Z2, Z4, Z5: cùng giờ xét id, lọc lỗi vẫn biết lần thử sau đã đạt."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        book = create_book(conn, title="Bến sông")
        chapter = create_chapter(conn, book["id"], "Qua đò")
        first = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, error, created_at) "
            "VALUES (?, 'Viết', 'done', '', '2026-12-19T10:00:00+07:00')",
            (chapter["id"],),
        ).lastrowid
        second = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, 'Viết lại', 'error', 'drafting', 'Bị cắt', '2026-12-19T10:03:00+07:00')",
            (chapter["id"],),
        ).lastrowid
        _insert_step(conn, book, chapter, first, "draft", "Đầu", 2, cut=True)
        _insert_step(conn, book, chapter, first, "draft", "Cuối", 2, attempt=2)
        # Ghi dàn ý sau hai lần viết để phân biệt thứ tự theo giờ với thứ tự theo id.
        _insert_step(conn, book, chapter, first, "outline", json.dumps(_make_api_sample_outline()), 1)
        _insert_step(conn, book, chapter, second, "draft", "Dở", 4, cut=True)
        conn.commit()
    responses = _editor_responses(client, chapter["id"])
    out = _run_node(
        """
        const h = createHarness({
          repoRoot: """ + json.dumps(str(REPO_ROOT)) + """,
          onFetch: async url => ({body: data.responses[url]}),
        });
        h.win.location.hash = '#/books/' + data.bookId + '/writing_steps';
        await h.ctx.renderBookAiCallsScreen(h.root, data.bookId);
        const hidden = h.doc.getElementById('page-header').classList.contains('hidden');
        const headings = h.doc.querySelectorAll('h1').filter(h.isVisible).map(el => el.textContent);
        const calls = () => h.root.querySelectorAll('.ai-run tbody tr');
        // Lượt đang lỗi mở sẵn; mở thêm lượt cũ
        h.root.querySelectorAll('.ai-run-h').at(-1).click();
        const rows = calls().map(row => row.children.slice(1, 3).map(td => td.textContent.trim()));
        const drawer = h.doc.getElementById('ui-drawer');
        const readBox = async row => {
          row.querySelector('button').click();
          await new Promise(resolve => setImmediate(resolve));
          const msg = drawer.querySelector('.msg');
          return [msg.classList.contains('err'), msg.textContent, drawer.textContent.includes('Chạy tiếp')];
        };
        const original = await readBox(calls()[2]);
        const onlyErrors = h.doc.getElementById('ai-only-errors');
        onlyErrors.checked = true;
        onlyErrors.dispatchEvent('change');
        const errors = calls();
        const failed = await readBox(errors[0]);
        const recovered = await readBox(errors[1]);
        console.log(JSON.stringify({hidden, headings, rows, original, recovered, failed, count: errors.length}));
        """,
        {"bookId": book["id"], "responses": responses},
    )
    assert out["hidden"] and out["headings"] == ["Lần gọi AI"]
    title = "Câu trả lời bị cắt vì chạm trần đầu ra"
    assert out["rows"] == [
        ["Viết chương", title],
        ["Lập dàn ý", "Đạt"], ["Viết chương", title], ["Viết chương", "Gọi lại, rồi đạt"],
    ]
    assert out["count"] == 2
    assert out["original"] == out["recovered"] == [
        False, "Chữ trả về bị cắt vì trần đầu ra, app gọi tiếp để viết nốt", False,
    ]
    assert out["failed"] == [
        True, title + ".Tăng trần đầu ra của vai này ở Thiết lập, rồi bấm Chạy tiếp.", True,
    ]
