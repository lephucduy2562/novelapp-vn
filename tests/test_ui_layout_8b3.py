"""Kiểm thử X2 phía trình duyệt (Node VM) cho GD8b-NV03: khung màn và trang viết."""

from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from app.pipeline import writing_run
from app.storage import create_book, create_chapter, create_finding, open_database, save_chapter_content
from app.world import create_character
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
  const fetchCalls = [];
  const toasts = [];
  const navigated = [];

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
      this.rows = 0;
      this.maxLength = 0;
      this.isConnected = true;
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
    after(...nodes) {
      const list = this.parentElement.childNodes;
      for (const n of nodes) n.parentElement = this.parentElement;
      list.splice(list.indexOf(this) + 1, 0, ...nodes);
    }
    replaceWith(n) {
      const list = this.parentElement.childNodes;
      n.parentElement = this.parentElement;
      list.splice(list.indexOf(this), 1, n);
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
      else if (k === 'class') this.className = String(v);
      else if (k === 'for') this.htmlFor = String(v);
      else if (k === 'href') this.href = String(v);
      else if (k === 'hidden') this.hidden = true;
      else if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = String(v);
      }
    }
    getAttribute(k) {
      if (k === 'id') return this._id || null;
      if (k === 'class') return this.className || null;
      if (k === 'for') return this.htmlFor || null;
      if (k === 'href') return this.href || null;
      return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null;
    }
    removeAttribute(k) {
      delete this.attributes[k];
      if (k === 'hidden') this.hidden = false;
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        delete this.dataset[camel];
      }
    }
    addEventListener(type, fn) {
      if (!this.listeners[type]) this.listeners[type] = [];
      this.listeners[type].push(fn);
    }
    removeEventListener(type, fn) {
      if (!this.listeners[type]) return;
      this.listeners[type] = this.listeners[type].filter(x => x !== fn);
    }
    dispatchEvent(ev) {
      const e = Object.assign({
        target: this,
        currentTarget: this,
        defaultPrevented: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() {},
        stopImmediatePropagation() { this._stopped = true; },
      }, ev || {});
      const list = (this.listeners[e.type] || []).slice();
      for (const fn of list) {
        fn.call(this, e);
        if (e._stopped) break;
      }
      if (this.parentElement && (e.bubbles !== false) && !e._stopped) {
        this.parentElement.dispatchEvent(Object.assign(e, { currentTarget: this.parentElement }));
      }
      return e;
    }
    click() {
      if (this.disabled) return;
      this.dispatchEvent({ type: 'click', bubbles: true });
    }
    focus() { doc.activeElement = this; }
    blur() { if (doc.activeElement === this) doc.activeElement = doc.body; }
    contains(node) {
      if (node === this) return true;
      for (const c of this.childNodes) {
        if (c && c.nodeType === 1 && c.contains(node)) return true;
      }
      return false;
    }
    matches(sel) {
      return _matchesSimple(this, sel);
    }
    closest(sel) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (_matchesAny(cur, sel)) return cur;
        cur = cur.parentElement;
      }
      return null;
    }
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c && c.nodeType === 1) {
            if (_matchesAny(c, sel)) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) {
      return this.querySelectorAll(sel)[0] || null;
    }
    getBoundingClientRect() {
      return { left: 10, top: 10, right: 110, bottom: 40, width: 100, height: 30 };
    }
  }

  function _matchesSimple(el, sel) {
    let s = String(sel || '').trim();
    if (!s) return false;
    // attr selectors
    const attrs = [];
    s = s.replace(/\[([^\]=]+)(?:=['"]?([^'"\]]*)['"]?)?\]/g, (_, k, v) => {
      attrs.push([k.trim(), v]);
      return '';
    });
    for (const [k, v] of attrs) {
      if (v === undefined) {
        if (el.getAttribute(k) === null) return false;
      } else {
        if (el.getAttribute(k) !== v) return false;
      }
    }
    let classes = [];
    s = s.replace(/\.([A-Za-z0-9_-]+)/g, (_, c) => { classes.push(c); return ''; });
    for (const c of classes) if (!el.classList.contains(c)) return false;
    let ids = [];
    s = s.replace(/#([A-Za-z0-9_-]+)/g, (_, i) => { ids.push(i); return ''; });
    for (const i of ids) if (el.id !== i) return false;
    s = s.trim();
    if (s && s !== '*' && el.tagName !== s.toUpperCase()) return false;
    return true;
  }

  function _matchesAny(el, sel) {
    return String(sel || '').split(',').some(part => {
      const tokens = part.trim().split(/\s+/).filter(Boolean);
      if (tokens.length === 0) return false;
      if (!_matchesSimple(el, tokens[tokens.length - 1])) return false;
      let cur = el.parentElement;
      for (let i = tokens.length - 2; i >= 0; i -= 1) {
        while (cur && cur.nodeType === 1 && !_matchesSimple(cur, tokens[i])) {
          cur = cur.parentElement;
        }
        if (!cur || cur.nodeType !== 1) return false;
        cur = cur.parentElement;
      }
      return true;
    });
  }

  const body = new El('body');
  const head = new El('head');
  const html = new El('html');
  html.appendChild(head);
  html.appendChild(body);

  // Build minimal DOM from index.html structure
  const styleEl = new El('style', 'writing-pane-widths-style');
  head.appendChild(styleEl);

  const shell = new El('div', 'app-shell');
  shell.className = 'app-shell';
  const nav = new El('nav', 'app-nav');
  nav.className = 'app-nav rail hidden';
  const navBook = new El('div', 'nav-book');
  const btnToShelf = new El('button', 'btn-rail-to-shelf');
  const bookChip = new El('div', 'nav-book-chip');
  const bookTitle = new El('div', 'nav-book-title');
  const bookStage = new El('div', 'nav-book-stage');
  bookChip.appendChild(bookTitle); bookChip.appendChild(bookStage);
  const badgeChar = new El('span', 'nav-badge-char'); badgeChar.className = 'count'; badgeChar.hidden = true;
  const badgeCheck = new El('span', 'nav-badge-check'); badgeCheck.className = 'count'; badgeCheck.hidden = true;
  navBook.appendChild(btnToShelf);
  navBook.appendChild(bookChip);
  for (const k of ['overview', 'write', 'characters', 'world', 'plot_ledger', 'story_events', 'findings', 'ai_calls', 'presets_book', 'settings_book']) {
    const b = new El('button');
    b.className = 'nav-item';
    b.setAttribute('data-nav-key', k);
    if (k === 'characters') b.appendChild(badgeChar);
    if (k === 'findings') b.appendChild(badgeCheck);
    navBook.appendChild(b);
  }
  nav.appendChild(navBook);

  const navGlobal = new El('div', 'nav-global');
  navGlobal.hidden = true;
  for (const k of ['shelf', 'tools', 'presets_global', 'settings_global']) {
    const b = new El('button');
    b.className = 'nav-item';
    b.setAttribute('data-nav-key', k);
    navGlobal.appendChild(b);
  }
  const reopenSep = new El('div', 'nav-reopen-sep'); reopenSep.hidden = true;
  const reopenBtn = new El('button', 'btn-nav-reopen'); reopenBtn.className = 'nav-item'; reopenBtn.setAttribute('data-nav-key', 'reopen_book'); reopenBtn.hidden = true;
  const reopenLbl = new El('span', 'nav-reopen-label'); reopenBtn.appendChild(reopenLbl);
  const logoutBtn = new El('button', 'btn-logout');
  navGlobal.appendChild(reopenSep); navGlobal.appendChild(reopenBtn); navGlobal.appendChild(logoutBtn);
  nav.appendChild(navGlobal);

  const railMiniBtn = new El('button', 'btn-rail-mini');
  const railMiniT = new El('span', 'rail-mini-t'); railMiniBtn.appendChild(railMiniT);
  nav.appendChild(railMiniBtn);
  shell.appendChild(nav);

  const contentArea = new El('div', 'content-area');
  const mbar = new El('div', 'mbar'); mbar.className = 'mbar hidden';
  const openRailBtn = new El('button', 'btn-open-rail');
  const mbarTitle = new El('span', 'mbar-title');
  const mbarCount = new El('span', 'mbar-count'); mbarCount.hidden = true;
  mbar.appendChild(openRailBtn); mbar.appendChild(mbarTitle); mbar.appendChild(mbarCount);
  const narrowNote = new El('div', 'narrow-note'); narrowNote.hidden = true;
  const narrowText = new El('span', 'narrow-note-text');
  const narrowOk = new El('button', 'btn-narrow-ok');
  narrowNote.appendChild(narrowText); narrowNote.appendChild(narrowOk);
  const pageHeader = new El('div', 'page-header'); pageHeader.className = 'page-header hidden';
  const pageTitle = new El('h1', 'page-title');
  const btnBack = new El('button', 'btn-back');
  pageHeader.appendChild(btnBack); pageHeader.appendChild(pageTitle);
  const apiErr = new El('div', 'ui-api-error'); apiErr.hidden = true;
  const appRoot = new El('main', 'app-root'); appRoot.className = 'main-container';
  contentArea.appendChild(mbar);
  contentArea.appendChild(narrowNote);
  contentArea.appendChild(pageHeader);
  contentArea.appendChild(apiErr);
  contentArea.appendChild(appRoot);
  shell.appendChild(contentArea);
  body.appendChild(shell);

  const modalRoot = new El('div', 'modal-root'); modalRoot.className = 'modal-backdrop hidden';
  const modalPanel = new El('div', 'modal-panel');
  modalRoot.appendChild(modalPanel);
  body.appendChild(modalRoot);
  const pop = new El('div', 'ui-pop'); pop.hidden = true;
  pop.appendChild(new El('span', 'ui-pop-t')); pop.appendChild(new El('div', 'ui-pop-b'));
  const menu = new El('div', 'ui-menu'); menu.hidden = true;
  const scrim = new El('div', 'ui-scrim'); scrim.hidden = true;
  const dialog = new El('div', 'ui-dialog'); dialog.hidden = true;
  const drawer = new El('aside', 'ui-drawer'); drawer.hidden = true;
  const toast = new El('div', 'toast'); toast.className = 'toast hidden';
  body.appendChild(pop); body.appendChild(menu); body.appendChild(scrim);
  body.appendChild(dialog); body.appendChild(drawer); body.appendChild(toast);

  const doc = {
    documentElement: html,
    head,
    body,
    hidden: false,
    activeElement: body,
    createElement: (tag) => new El(tag),
    createElementNS: (_ns, tag) => new El(tag),
    createTextNode: (t) => ({ nodeType: 3, nodeValue: String(t), parentElement: null }),
    getElementById: (id) => byId.get(id) || null,
    querySelectorAll: (sel) => html.querySelectorAll(sel),
    querySelector: (sel) => html.querySelector(sel),
    contains: (node) => html.contains(node),
    addEventListener: (type, fn) => {
      if (!docListeners[type]) docListeners[type] = [];
      docListeners[type].push(fn);
    },
    removeEventListener: (type, fn) => {
      if (!docListeners[type]) return;
      docListeners[type] = docListeners[type].filter(x => x !== fn);
    },
    dispatchEvent: (ev) => {
      const e = Object.assign({
        target: doc.body,
        defaultPrevented: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() {},
        stopImmediatePropagation() { this._stopped = true; },
      }, ev || {});
      for (const fn of (docListeners[e.type] || []).slice()) {
        fn(e);
        if (e._stopped) break;
      }
      return e;
    },
  };

  const localStorage = {
    getItem: (k) => storageMap.has(String(k)) ? storageMap.get(String(k)) : null,
    setItem: (k, v) => { storageMap.set(String(k), String(v)); },
    removeItem: (k) => { storageMap.delete(String(k)); },
  };

  const win = {
    document: doc,
    localStorage,
    innerWidth: options.innerWidth || 1360,
    innerHeight: 820,
    scrollX: 0,
    scrollY: 0,
    location: { hash: options.hash || '#/shelf', reload() {} },
    history: { replaceState() {} },
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    getComputedStyle: () => ({ position: 'static' }),
    addEventListener: (type, fn) => {
      if (!winListeners[type]) winListeners[type] = [];
      winListeners[type].push(fn);
    },
    removeEventListener: (type, fn) => {
      if (!winListeners[type]) return;
      winListeners[type] = winListeners[type].filter(x => x !== fn);
    },
    dispatchEvent: (ev) => {
      const e = Object.assign({
        defaultPrevented: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() {},
        stopImmediatePropagation() { this._stopped = true; },
      }, ev || {});
      for (const fn of (winListeners[e.type] || []).slice()) {
        fn(e);
        if (e._stopped) break;
      }
      return e;
    },
    fetch: async (url, opts) => {
      fetchCalls.push({ url, method: (opts && opts.method) || 'GET', body: opts && opts.body });
      const raw = options.onFetch
        ? await options.onFetch(url, opts || {})
        : { ok: true, status: 200, json: async () => [] };
      const hdrs = raw && raw.headers ? raw.headers : { get: (k) => String(k || '').toLowerCase() === 'content-type' ? 'application/json' : null };
      const txtFn = raw && raw.text ? raw.text : async () => JSON.stringify(raw && raw.json ? await raw.json() : null);
      return Object.assign({ ok: true, status: 200, headers: hdrs, text: txtFn }, raw);
    },
    setTimeout: () => 1,
    clearTimeout: () => {},
    console,
    Date,
    Math,
    JSON,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Set,
    Map,
    RegExp,
    Promise,
    Error,
    parseInt,
    parseFloat,
    encodeURIComponent,
    decodeURIComponent,
    Uint32Array,
    Int32Array,
    Uint8Array,
    DataView,
    MutationObserver: class { observe() {} disconnect() {} },
    EventSource: class { close() {} addEventListener() {} },
  };
  win.window = win;
  win.self = win;

  const ctx = vm.createContext(win);
  ctx.WORLD_CHAPTER_TONE_OPTIONS = [{ value: 'tense', label: 'Căng thẳng' }];
  ctx.WORLD_STORY_LAYER_OPTIONS = [{ value: 'main', label: 'Mạch chính' }];
  ctx.renderLoginScreen = async () => {};
  ctx.renderShelfScreen = async () => { navigated.push('#/shelf'); };
  ctx.renderWorldScreen = async (_r, sec) => { navigated.push('#/world/' + sec); };
  ctx.renderPresetsScreen = async () => {};
  ctx.renderToolsScreen = async () => {};
  ctx.renderSettingsScreen = async () => {};
  ctx.renderReaderScreen = async () => {};
  ctx.renderFindingsScreen = async () => {};
  ctx.renderOutlineReview = () => {};

  const files = [
    'web/js/ui_text.js',
    'web/js/api.js',
    'web/js/book.js',
    'web/js/writing_runs.js',
    'web/js/editor.js',
    'web/js/app.js',
  ];
  for (const rel of files) {
    const code = fs.readFileSync(path.join(repoRoot, rel), 'utf8');
    vm.runInContext(code, ctx, { filename: rel });
  }
  ctx.UI_TEXT = vm.runInContext('UI_TEXT', ctx);
  const origShowToast = ctx.showToast;
  ctx.showToast = (msg, isErr) => {
    toasts.push({ msg: String(msg || ''), isErr: Boolean(isErr) });
    if (typeof origShowToast === 'function') origShowToast(msg, isErr);
  };
  ctx._uiBindGlobalUiEvents();
  win.dispatchEvent({ type: 'DOMContentLoaded' });
  return { ctx, doc, win, storageMap, fetchCalls, toasts, navigated };
}

globalThis.createHarness = createHarness;
"""


def _run_node(script: str, data: dict | None = None) -> dict:
    env = os.environ.copy()
    full_script = _HARNESS_JS + "\nconst data = JSON.parse(fs.readFileSync(0, 'utf8'));" + "\n(async () => {\n" + script + "\n})().catch(e => { console.error(e); process.exit(1); });"
    proc = subprocess.run(
        ["node", "-e", full_script],
        input=json.dumps(data or {}),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=str(REPO_ROOT),
        timeout=30,
    )
    assert proc.returncode == 0, f"Node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
    return json.loads(lines[-1])


def _get_json(client: TestClient, url: str):
    response = client.get(url)
    assert response.status_code == 200, url
    return response.json()


def _insert_run(conn, chapter_id, status, failed_status=None):
    return conn.execute(
        "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
        "VALUES (?, 'Hướng thử', ?, ?, ?, '2026-12-18T08:00:00Z')",
        (chapter_id, status, failed_status, "Lỗi thử" if status == "error" else ""),
    ).lastrowid


def _set_fallback(conn):
    conn.execute(
        "INSERT INTO preset (book_id, config_json) VALUES (1, ?)",
        (json.dumps({"role_fallback_models": {"draft": "model-thu", "summarize": "model-thu"}}),),
    )


def test_overview_next_rules_and_priority(tmp_path: Path) -> None:
    """Đủ 7 luật next.overview và đúng thứ tự ưu tiên."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    cases = {}
    with closing(open_database(db_path)) as conn:
        def capture(key):
            conn.commit()
            cases[key] = _get_json(client, "/api/books/1/overview")

        create_book(conn, title="Sách thử")
        capture("no_chapter")
        create_chapter(conn, 1, "Mở đầu")
        version = save_chapter_content(conn, 1, "Đầu chương.", source="manual")
        capture("act_without_cast")
        char = create_character(conn, 1, {"name": "An"})
        cast = {"focus": [char["id"]], "may_appear": [], "absent": []}
        conn.execute("UPDATE plot_unit SET cast_json = ? WHERE level = 'act'", (json.dumps(cast),))
        capture("write_next")
        conn.execute("UPDATE plot_unit SET cast_json = NULL WHERE level = 'act'")
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ?", (version["id"],))
        save_chapter_content(conn, 1, "Đã sửa đầu chương.", source="manual")
        capture("last_needs_resave")
        for key, status in [("run_error", "error"), ("outline_waiting", "awaiting_outline_approval"),
                            ("run_running", "drafting")]:
            _insert_run(conn, 1, status, "drafting" if status == "error" else None)
            capture(key)

    out = _run_node(
        f"""
        const h = createHarness({{ repoRoot: {json.dumps(str(REPO_ROOT))} }});
        const ev = h.ctx._evaluateOverviewNextRule;
        console.log(JSON.stringify(Object.fromEntries(
          Object.entries(data).map(([key, value]) => [key, ev(value).ruleId])
        )));
        """, cases
    )
    for key in (
        "no_chapter",
        "run_error",
        "outline_waiting",
        "run_running",
        "last_needs_resave",
        "act_without_cast",
        "write_next",
    ):
        assert out[key] == key, f"Luật overview {key} trả sai: {out[key]}"


def test_editor_next_rules_and_priority(tmp_path: Path) -> None:
    """Đủ 13 luật next.editor và đúng thứ tự ưu tiên."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    cases = {}
    with closing(open_database(db_path)) as conn:
        def capture(key, chapter_id=2):
            conn.commit()
            cases[key] = [_get_json(client, "/api/books/1/overview"), chapter_id]

        create_book(conn, title="Sách thử")
        create_chapter(conn, 1, "Mở đầu")
        create_chapter(conn, 1, "Tiếp nối")
        save_chapter_content(conn, 1, "Mở đầu.", source="manual")
        v = save_chapter_content(conn, 2, "Tiếp nối.", source="manual")
        capture("write_next")
        capture("middle", 1)
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = 2", (v["id"],))
        v = save_chapter_content(conn, 2, "Đã sửa.", source="manual")
        create_finding(conn, v["id"], {"source": "refine", "severity": "observe", "advice": "Xem lại"})
        capture("cur_needs_resave")
        conn.execute("UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = 2", (v["id"],))
        capture("cur_has_work")
        capture("last_has_work", 1)
        _insert_run(conn, 2, "refining")
        capture("running_here_after_draft")
        _insert_run(conn, 2, "done")
        create_chapter(conn, 1, "Kết")
        _insert_run(conn, 3, "error", "drafting")
        capture("run_error")
        _insert_run(conn, 3, "awaiting_outline_approval")
        capture("outline_waiting")
        _insert_run(conn, 3, "drafting")
        capture("running_other", 1)
        capture("running_here", 3)
    out = _run_node(
        f"""
        const h = createHarness({{ repoRoot: {json.dumps(str(REPO_ROOT))} }});
        const ev = h.ctx._evaluateEditorNextRule;
        const cases = {{}};
        for (const [key, [overview, id]] of Object.entries(data)) {{
          const current = overview.chapters.find(c => c.id === id);
          const input = {{
            currentChapterId: id, currentChapterNumber: current.number,
            nextChapterNumber: overview.next_chapter_number,
            activeBookRun: h.ctx._pickBookActiveWritingRun(overview)?.run,
            latestWrittenChapter: overview.chapters.filter(c => c.has_text).pop(),
            currentWorkCount: current.work_count, bookWorkCount: overview.check_work_count,
            needsResave: current.needs_resave,
          }};
          const result = ev(input);
          cases[key] = result.ruleId;
          if (key === 'running_other') cases.count = result.params.k;
          if (key === 'run_error') {{
            cases.save_conflict = ev({{...input, saveConflict:true, hasLocalDraft:true, hasNewVersion:true}}).ruleId;
            cases.local_draft = ev({{...input, hasLocalDraft:true, hasNewVersion:true}}).ruleId;
            cases.new_version = ev({{...input, hasNewVersion:true}}).ruleId;
          }}
        }}
        console.log(JSON.stringify(cases));
        """, cases
    )
    assert out["count"] == "1"
    for key in (
        "save_conflict",
        "local_draft",
        "new_version",
        "running_here_after_draft",
        "run_error",
        "outline_waiting",
        "running_here",
        "running_other",
        "cur_needs_resave",
        "cur_has_work",
        "last_has_work",
        "middle",
        "write_next",
    ):
        assert out[key] == key, f"Luật editor {key} trả sai: {out[key]}"


def test_rail_modes_storage_badges_and_quick_chat_redirect() -> None:
    """Thanh bên 2 chế độ, khóa lưu thu gọn, badge .sr, bỏ Trò chuyện và chuyển #/quick_chat -> #/shelf."""
    index_html = (REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "quick_chat" not in index_html
    assert "Trò chuyện" not in index_html
    assert "nav-book-picker" not in index_html

    out = _run_node(
        f"""
        const h = createHarness({{ repoRoot: {json.dumps(str(REPO_ROOT))}, hash: '#/books/5' }});
        h.ctx._writeCurrentBookId(5);
        h.ctx.updateTopbar({{ visible: true, title: 'Sách thử' }});
        const bookShown = !h.doc.getElementById('nav-book').hidden && h.doc.getElementById('nav-global').hidden;
        const defaultFull = h.doc.getElementById('app-shell').getAttribute('data-rail') === null;

        h.ctx._updateRailBadgesFromOverview({{
          book: {{ id: 5, title: 'Sách thử' }},
          stage_label: 'Hồi 1',
          character_proposal_count: 2,
          check_work_count: 4,
        }});
        const charSr = h.doc.getElementById('nav-badge-char').querySelector('.sr').textContent;
        const checkSr = h.doc.getElementById('nav-badge-check').querySelector('.sr').textContent;

        h.doc.getElementById('btn-rail-to-shelf').click();
        const hashAfterShelf = h.win.location.hash;
        h.ctx.updateTopbar({{ visible: true, title: 'Tủ sách' }});
        const globalShown = h.doc.getElementById('nav-book').hidden && !h.doc.getElementById('nav-global').hidden;
        const reopenShown = !h.doc.getElementById('btn-nav-reopen').hidden;

        h.win.location.hash = '#/chapters/9/edit';
        h.ctx.updateTopbar({{ visible: true, title: 'Ch 1' }});
        const writingDefaultMini = h.doc.getElementById('app-shell').getAttribute('data-rail') === 'mini';
        h.doc.getElementById('btn-rail-mini').click();
        const savedWriting = h.storageMap.get('novelapp_rail_writing');

        await h.ctx._renderMatchedRoute(h.doc.getElementById('app-root'), '#/quick_chat');
        console.log(JSON.stringify({{
          bookShown, defaultFull, charSr, checkSr, hashAfterShelf, globalShown, reopenShown, writingDefaultMini, savedWriting,
          hashAfterQuickChat: h.win.location.hash,
          navigated: h.navigated,
        }}));
        """
    )
    assert out["bookShown"] is True
    assert out["defaultFull"] is True
    assert "đề xuất" in out["charSr"]
    assert "việc cần xem" in out["checkSr"]
    assert out["hashAfterShelf"] == "#/shelf"
    assert out["globalShown"] is True
    assert out["reopenShown"] is True
    assert out["writingDefaultMini"] is True
    assert out["savedWriting"] == "full"
    assert out["hashAfterQuickChat"] == "#/shelf"
    assert "#/shelf" in out["navigated"]


def test_gutters_focus_mode_and_narrow_note() -> None:
    """Khe kéo lưu/clamp/JSON hỏng/dblclick; Focus mode + Esc bảo vệ overlay; dải narrow_note."""
    out = _run_node(
        f"""
        const h = createHarness({{
          repoRoot: {json.dumps(str(REPO_ROOT))},
          innerWidth: 700,
          initialStorage: {{ novelapp_writing_pane_widths: '{{broken-json' }},
          onFetch: async (url) => {{
            if (url === '/api/chapters/1') return {{ ok: true, status: 200, json: async () => ({{ id: 1, book_id: 5, number: 1, title: 'Mở đầu', current_chapter_version_id: null, middle_locked: false, needs_resave: false }}) }};
            if (url === '/api/books/5') return {{ ok: true, status: 200, json: async () => ({{ id: 5, title: 'Sách thử', deleted: 0 }}) }};
            if (url.includes('/overview')) return {{ ok: true, status: 200, json: async () => ({{ book: {{ id: 5, title: 'Sách thử', deleted: 0 }}, has_acts: false, chapters: [{{ id: 1, number: 1, title: 'Mở đầu', word_count: 0, has_text: false, status_label: 'todo', work_count: 0 }}], waiting_items: [], background_runs: [], progress_counts: {{ written_chapter_count: 0, word_count: 0 }} }}) }};
            if (url.includes('/chapter_context')) return {{ ok: true, status: 200, json: async () => ({{ chapter_id: 1, location: '', present_character_ids: [], tone: null, story_layer: 'main' }}) }};
            if (url.includes('/chapter_plan')) return {{ ok: true, status: 200, json: async () => null }};
            return {{ ok: true, status: 200, json: async () => [] }};
          }},
        }});
        h.win.location.hash = '#/chapters/1/edit';
        await h.ctx.renderEditorScreen(h.doc.getElementById('app-root'), 1);

        const corruptFallback = h.doc.getElementById('writing-pane-widths-style').textContent;
        const gLeft = h.doc.getElementById('g-left');
        gLeft.dispatchEvent({{ type: 'keydown', key: 'ArrowRight' }});
        const afterRight = JSON.parse(h.storageMap.get('novelapp_writing_pane_widths'));
        for (let i = 0; i < 10; i++) gLeft.dispatchEvent({{ type: 'keydown', key: 'ArrowLeft' }});
        const afterMin = JSON.parse(h.storageMap.get('novelapp_writing_pane_widths'));
        gLeft.dispatchEvent({{ type: 'dblclick' }});
        const afterReset = JSON.parse(h.storageMap.get('novelapp_writing_pane_widths'));

        const focusBtn = h.doc.getElementById('btn-editor-focus');
        const shell = h.doc.getElementById('app-shell');
        const focusLblOff0 = focusBtn.textContent;
        focusBtn.click();
        const focusOn = shell.getAttribute('data-focus');
        const focusLblOn = focusBtn.textContent;

        // Esc khi dialog đang mở -> đóng dialog, không tắt focus
        h.doc.getElementById('ui-dialog').hidden = false;
        h.doc.dispatchEvent({{ type: 'keydown', key: 'Escape' }});
        const focusStillOn = shell.getAttribute('data-focus');

        // Esc khi không có overlay -> tắt focus
        h.doc.getElementById('ui-dialog').hidden = true;
        h.doc.dispatchEvent({{ type: 'keydown', key: 'Escape' }});
        const focusOff = shell.getAttribute('data-focus');
        const focusLblOff1 = focusBtn.textContent;
        const focusStored = [...h.storageMap.keys()].some(k => k.includes('focus'));

        const narrowInitiallyVisible = !h.doc.getElementById('narrow-note').hidden;
        h.doc.getElementById('btn-narrow-ok').click();
        const narrowDismissed = h.storageMap.get('novelapp_narrow_note_dismissed');
        h.ctx._syncNarrowNote();
        const narrowStillHidden = h.doc.getElementById('narrow-note').hidden;
        const lastChap = h.storageMap.get('novelapp_last_chapter_5');

        console.log(JSON.stringify({{
          corruptFallback, afterRight, afterMin, afterReset,
          focusOn, focusStillOn, focusOff, focusStored,
          focusLblOff0, focusLblOn, focusLblOff1,
          narrowInitiallyVisible, narrowDismissed, narrowStillHidden, lastChap,
        }}));
        """
    )
    assert "--toc-w: 236px" in out["corruptFallback"]
    assert out["afterRight"]["toc"] == 252
    assert out["afterMin"]["toc"] == 180
    assert out["afterReset"] == {"toc": 236, "side": 300}
    assert out["focusOn"] == "on"
    assert out["focusStillOn"] == "on"
    assert out["focusOff"] is None
    assert out["focusLblOff0"] == "Viết tập trung"
    assert out["focusLblOn"] == "Thoát viết tập trung"
    assert out["focusLblOff1"] == "Viết tập trung"
    assert out["focusStored"] is False
    assert out["narrowInitiallyVisible"] is True
    assert out["narrowDismissed"] == "1"
    assert out["narrowStillHidden"] is True
    assert out["lastChap"] == "1"


def test_writing_run_box_states_d554_and_fallback(tmp_path: Path, monkeypatch) -> None:
    """Ô lượt viết 7 bước, D554, số cảnh, dự phòng và app tắt giữa chừng."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    cases = {}
    with closing(open_database(db_path)) as conn:
        def capture(key):
            conn.commit()
            cases[key] = _get_json(client, "/api/writing_runs")

        create_book(conn, title="Sách thử")
        create_chapter(conn, 1, "Mở đầu")
        capture("idle")
        _insert_run(conn, 1, "awaiting_outline_approval")
        capture("wait")
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (1, ?, '2026-12-18T08:05:00Z', '2026-12-18T08:05:00Z')",
            (json.dumps({"scenes": [{} for _ in range(4)]}),),
        )
        rid = _insert_run(conn, 1, "drafting", "drafting")
        monkeypatch.setattr("app.api.books._stream_snapshot", lambda _: ("Một.\n***\nHai.", False))
        capture("drafting")
        conn.execute("UPDATE writing_run SET status = 'error', error = 'Lỗi thử' WHERE id = ?", (rid,))
        capture("error")
        _set_fallback(conn)
        capture("fallback")
        _insert_run(conn, 1, "refining")
        writing_run.recover_writing_runs(conn)
        capture("off")
    out = _run_node(
        f"""
        const h = createHarness({{ repoRoot: {json.dumps(str(REPO_ROOT))} }});
        const box = h.doc.createElement('div');
        h.doc.body.appendChild(box);
        h.ctx._setWritingRunChapterContext({{ bookId: 1, chapterNumber: 1, hasText: false, workCount: 0 }});

        h.ctx._renderWritingRunsDom(box, 1, 1, data.idle);
        const idleText = box.textContent;

        h.ctx._renderWritingRunsDom(box, 1, 1, data.wait);
        const waitStates = box.querySelectorAll('.steps li').map(li => li.getAttribute('data-s'));

        // D554: đang chạy drafting dù có failed_status cũ -> không hiện err
        h.ctx._renderWritingRunsDom(box, 1, 1, data.drafting);
        const d554States = box.querySelectorAll('.steps li').map(li => li.getAttribute('data-s'));
        const hasProgressbar = box.querySelectorAll('[role="progressbar"]').length > 0;
        const draftingText = box.textContent;

        // Lỗi không có fallback_model -> không hiện .run-fb
        h.ctx._renderWritingRunsDom(box, 1, 1, data.error);
        const noFallbackCount = box.querySelectorAll('.run-fb').length;

        // Lỗi có fallback_model -> hiện .run-fb
        h.ctx._renderWritingRunsDom(box, 1, 1, data.fallback);
        const withFallbackCount = box.querySelectorAll('.run-fb').length;

        // App tắt giữa chừng -> run_now_server_off
        h.ctx._renderWritingRunsDom(box, 1, 1, data.off);
        const serverOffText = box.textContent;

        console.log(JSON.stringify({{
          idleText, waitStates, d554States, hasProgressbar, draftingText,
          noFallbackCount, withFallbackCount, serverOffText,
        }}));
        """, cases
    )
    assert "Chưa chạy" in out["idleText"]
    assert out["waitStates"] == ["done", "wait", "todo", "todo", "todo", "todo", "todo"]
    assert out["d554States"] == ["done", "done", "done", "now", "todo", "todo", "todo"]
    assert "err" not in out["d554States"]
    assert out["hasProgressbar"] is False
    assert "cảnh 2 trong 4" in out["draftingText"]
    assert out["noFallbackCount"] == 0
    assert out["withFallbackCount"] == 1
    assert "app tắt" in out["serverOffText"]


def test_start_dialog_validation_and_check_button_has_work() -> None:
    """Hộp Viết chương: bắt rỗng, quá 2000 ký tự, run_prev_resave 2 nút và lỗi summarize; nút Kiểm tra .has-work."""
    out = _run_node(
        f"""
        let summarizeShouldFail = true;
        const h = createHarness({{
          repoRoot: {json.dumps(str(REPO_ROOT))},
          onFetch: async (url, opts) => {{
            if (url.endsWith('/summarize')) {{
              return {{ ok: false, status: 500, json: async () => ({{ detail: 'Lỗi lưu biên niên' }}) }};
            }}
            return {{ ok: true, status: 200, json: async () => ({{ id: 77 }}) }};
          }},
        }});
        const checkBtn = h.doc.createElement('button');
        h.ctx._updateFindingsButtonUi(checkBtn, {{ work_count: 3 }});
        const hasWork3 = checkBtn.classList.contains('has-work');
        const countText3 = checkBtn.querySelector('.count').textContent;
        h.ctx._updateFindingsButtonUi(checkBtn, {{ work_count: 0 }});
        const hasWork0 = checkBtn.classList.contains('has-work');

        h.ctx._openStartWritingRunDialog({{
          bookId: 1,
          chapterId: 9,
          chapterNumber: 9,
          prevResaveChapter: {{ id: 8, number: 8 }},
        }});
        const dlg = h.doc.getElementById('ui-dialog');
        const dlgBtns = dlg.querySelectorAll('.dlg-f button').map(b => b.textContent);
        const prim = dlg.querySelector('.btn-primary');
        prim.click();
        const emptyErr = h.doc.getElementById('run-start-dir-err').textContent;

        const ta = h.doc.getElementById('run-start-dir');
        ta.value = 'a'.repeat(2001);
        prim.click();
        const longErr = h.doc.getElementById('run-start-dir-err').textContent;

        ta.value = 'Định hướng hợp lệ.';
        prim.click();
        await new Promise(r => setTimeout(r, 20));
        const calledRuns = h.fetchCalls.some(c => c.url === '/api/writing_runs');
        const failedText = dlg.textContent;

        console.log(JSON.stringify({{
          hasWork3, countText3, hasWork0, dlgBtns, emptyErr, longErr, calledRuns, failedText,
        }}));
        """
    )
    assert out["hasWork3"] is True
    assert "3" in out["countText3"]
    assert out["hasWork0"] is False
    assert len(out["dlgBtns"]) == 3  # Thôi, Lập dàn ý luôn, Lưu lại chương 8 rồi lập dàn ý
    assert "Chưa có định hướng" in out["emptyErr"]
    assert "2.000" in out["longErr"]
    assert out["calledRuns"] is False
    assert "Chưa lưu lại được biên niên chương 8" in out["failedText"]


def test_overview_no_cost_card_and_info_buttons_and_middle_restore(tmp_path: Path) -> None:
    """Tổng quan không có thẻ chi phí, mọi data-info hợp lệ, fallback mục Viết, và khôi phục chương giữa (note 28)."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        for i in range(1, 6):
            create_book(conn, title=f"Sách {i}")
        for i in range(1, 4):
            create_chapter(conn, 5, f"Chương {i}")
        save_chapter_content(conn, 1, "Mở đầu.", source="manual")
        version = save_chapter_content(conn, 2, "Tiếp nối.", source="manual")
        create_finding(conn, version["id"], {"source": "refine", "severity": "observe", "advice": "Xem lại"})
        conn.commit()
    overview = _get_json(client, "/api/books/5/overview")
    token_usage = _get_json(client, "/api/books/5/token_usage")
    out = _run_node(
        f"""
        const h = createHarness({{
          repoRoot: {json.dumps(str(REPO_ROOT))},
          initialStorage: {{ novelapp_last_chapter_5: '999' }},
          onFetch: async (url) => {{
            if (url === '/api/books/5/overview') return {{ json: async () => data.overview }};
            if (url === '/api/books/5/token_usage') return {{ json: async () => data.tokenUsage }};
            if (url === '/api/chapters/1') return {{ ok: true, status: 200, json: async () => ({{ id: 1, book_id: 5, number: 1, title: 'Ch 1', current_chapter_version_id: 11, middle_locked: true, needs_resave: false }}) }};
            if (url === '/api/chapters/1/chapter_versions') return {{ ok: true, status: 200, json: async () => ([{{ id: 10, source: 'manual', created_at: '2026-01-01T10:00:00Z' }}, {{ id: 11, source: 'manual', created_at: '2026-01-01T11:00:00Z' }}]) }};
            if (url === '/api/chapters/1/chapter_versions/10') return {{ ok: true, status: 200, json: async () => ({{ id: 10, content: 'bản cũ', source: 'manual', created_at: '2026-01-01T10:00:00Z' }}) }};
            if (url === '/api/chapters/1/chapter_versions/11') return {{ ok: true, status: 200, json: async () => ({{ id: 11, content: 'bản mới', source: 'manual', created_at: '2026-01-01T11:00:00Z' }}) }};
            if (url === '/api/chapters/1/chapter_versions/10/restore') return {{ ok: true, status: 200, json: async () => ({{ id: 12, content: 'bản cũ', source: 'restore', created_at: '2026-01-01T12:00:00Z' }}) }};
            if (url === '/api/books/5') return {{ ok: true, status: 200, json: async () => ({{ id: 5, title: 'Bến đò', deleted: 0 }}) }};
            if (url.includes('/chapter_context')) return {{ ok: true, status: 200, json: async () => ({{ chapter_id: 1, location: '', present_character_ids: [], tone: null, story_layer: 'main' }}) }};
            if (url.includes('/chapter_plan')) return {{ ok: true, status: 200, json: async () => null }};
            return {{ ok: true, status: 200, json: async () => [] }};
          }},
        }});

        await h.ctx.renderBookScreen(h.doc.getElementById('app-root'), 5);
        const ovText = h.doc.getElementById('app-root').textContent;
        const ovInfos = h.doc.getElementById('app-root').querySelectorAll('[data-info]').map(el => el.getAttribute('data-info'));
        const invalidOvInfos = ovInfos.filter(k => !h.ctx.UI_TEXT.info[k]);
        const nums = h.doc.getElementById('app-root').querySelector('.nums');
        const hasLatestRunLabel = nums.querySelectorAll('b')[2].textContent === 'Chưa có' &&
          nums.querySelectorAll('span')[2].textContent === 'lượt viết nào';
        const hasPercent = ovText.includes('%');

        // Nút Viết trên dòng chương chưa viết mở hộp Viết chương
        const todoWriteBtn = h.doc.getElementById('app-root').querySelectorAll('.chrow.todo button').find(b => b.textContent === 'Viết');
        todoWriteBtn.click();
        const todoDlgOpen = !h.doc.getElementById('ui-dialog').hidden && Boolean(h.doc.getElementById('run-start-dir'));
        h.ctx._uiCloseDialog(false, true);

        // Kiểm mọi điều next.overview & next.editor đúng số nút chính (1 hoặc 0 với calm)
        const ovRulePrimCounts = h.ctx.UI_TEXT.next.overview.map(r => {{
          const bar = h.ctx._uiRenderNextBar({{ rule: h.ctx._uiSelectNext('overview', [r.id], {{ n: 1, step: 'Viết chương', next: 2, act: 1, p: 1 }}) }});
          return {{ id: r.id, calm: Boolean(r.calm), hasBtn: Boolean(r.button), prim: bar.querySelectorAll('.btn-primary').length }};
        }});
        const edRulePrimCounts = h.ctx.UI_TEXT.next.editor.map(r => {{
          const bar = h.ctx._uiRenderNextBar({{ rule: h.ctx._uiSelectNext('editor', [r.id], {{ cur: 1, n: 2, step: 'Viết chương', k: 1, next: 3 }}) }});
          return {{ id: r.id, calm: Boolean(r.calm), hasBtn: Boolean(r.button), prim: bar.querySelectorAll('.btn-primary').length }};
        }});

        // Fallback mục Viết khi last_chapter_5=999 không còn -> chọn chương có chữ mới nhất (id=2)
        await h.ctx._navigateToWriteForCurrentBook();
        const writeFallbackHash = h.win.location.hash;

        // Mở editor chương giữa (id=1) và kiểm data-info hợp lệ + restore hiện cả 2 câu (note 28)
        h.win.location.hash = '#/chapters/1/edit';
        await h.ctx.renderEditorScreen(h.doc.getElementById('app-root'), 1);
        const edInfos = h.doc.getElementById('app-root').querySelectorAll('[data-info]').map(el => el.getAttribute('data-info'));
        const invalidEdInfos = edInfos.filter(k => !h.ctx.UI_TEXT.info[k]);

        // Kiểm cả khối không bị ẩn
        const sideHtmlText = h.doc.getElementById('app-root').textContent;
        const hasSapCo = sideHtmlText.includes('Sắp có');

        // Khôi phục bản 10 trên chương giữa (mở Phiên bản từ menu ⋯ theo 8b.6)
        const moreBtn = h.doc.getElementById('app-root').querySelectorAll('button').find(b => b.getAttribute('aria-label') === 'Thêm việc với chương');
        moreBtn.click();
        await new Promise(r => setTimeout(r, 20));
        const verMenuBtn = h.doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.includes('Phiên bản của chương'));
        if (!verMenuBtn) throw new Error('missing verMenuBtn: ' + h.doc.getElementById('ui-menu').textContent);
        verMenuBtn.click();
        await new Promise(r => setTimeout(r, 40));
        const verItems = h.doc.getElementById('ui-drawer').querySelectorAll('.ver-row');
        const oldVerItem = verItems.find(el => el.dataset && el.dataset.versionId === '10') || verItems[1];
        if (!oldVerItem) throw new Error('missing oldVerItem: ' + verItems.length + ' hidden=' + h.doc.getElementById('ui-drawer').hidden + ' children=' + h.doc.getElementById('ui-drawer').children.length + ' toasts=' + JSON.stringify(h.toasts) + ' txt=' + h.doc.getElementById('ui-drawer').textContent);
        oldVerItem.click();
        await new Promise(r => setTimeout(r, 40));
        const restoreBtn = h.doc.getElementById('ui-drawer').querySelectorAll('button').find(b => b.textContent.includes('Khôi phục bản này'));
        if (!restoreBtn) throw new Error('missing restoreBtn: ' + h.doc.getElementById('ui-drawer').textContent);
        restoreBtn.click();
        await new Promise(r => setTimeout(r, 40));
        const confirmBtn = h.doc.getElementById('ui-dialog').querySelector('.btn-primary');
        if (confirmBtn) confirmBtn.click();
        await new Promise(r => setTimeout(r, 50));

        const combinedToastAndBanner = h.toasts.map(t => t.msg).join(' | ') + ' || ' + (h.doc.getElementById('app-root').querySelector('.editor-safety-banners').textContent || '');
        console.log(JSON.stringify({{
          hasCostCard: ovText.includes('AI đã dùng cho sách'),
          hasLatestRunLabel, hasPercent, todoDlgOpen, ovRulePrimCounts, edRulePrimCounts,
          ovInfos, invalidOvInfos,
          writeFallbackHash,
          edInfos, invalidEdInfos, hasSapCo,
          combinedToastAndBanner,
        }}));
        """, {"overview": overview, "tokenUsage": token_usage}
    )
    assert out["hasCostCard"] is True
    assert out["hasLatestRunLabel"] is True
    assert out["hasPercent"] is False
    assert out["todoDlgOpen"] is True
    for r in out["ovRulePrimCounts"] + out["edRulePrimCounts"]:
        expected_prim = 1 if (r["hasBtn"] and not r["calm"]) else 0
        assert r["prim"] == expected_prim, f"Luật {r['id']} sai số nút chính: {r}"
    assert set(["w_toc", "ov_todo", "ov_bg", "ov_nums"]).issubset(set(out["ovInfos"]))
    assert out["invalidOvInfos"] == []
    assert out["writeFallbackHash"] == "#/chapters/2/edit"
    assert out["invalidEdInfos"] == []
    assert out["hasSapCo"] is False
    assert "Đã khôi phục bản lúc" in out["combinedToastAndBanner"]
    assert "Chương này không phải chương mới nhất." in out["combinedToastAndBanner"]


def test_overview_work_counts_and_open_state(tmp_path: Path) -> None:
    """Mỗi chương một con số việc, cộng lại bằng số ở thanh bên; tự hỏi lại không khép phần đang mở (8c.4)."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        create_book(conn, title="Bến đò")
        for i in range(1, 18):
            create_chapter(conn, 1, f"Chương {i}")
            save_chapter_content(conn, i, "Nước lên.", source="manual")
        versions = {
            r[0]: r[1] for r in conn.execute("SELECT id, current_chapter_version_id FROM chapter").fetchall()
        }
        rows = [(2, "rule", "X", "observe"), (2, "rule", "X", "block"), (2, "refine", "REFINE_UNRESOLVED", "block"),
                (16, "rule", "X", "suggest")]
        for chapter_id, source, rule_id, severity in rows:
            conn.execute(
                "INSERT INTO finding(chapter_version_id, source, rule_id, severity) VALUES (?, ?, ?, ?)",
                (versions[chapter_id], source, rule_id, severity),
            )
        for chapter_id in (2, 3, 3):
            conn.execute(
                "INSERT INTO proposal(book_id, chapter_version_id, kind, created_at) "
                "VALUES (1, ?, 'character_new', '2026-12-24T10:00:00+07:00')",
                (versions[chapter_id],),
            )
        conn.commit()
    data = _screen_data(client)
    overview = data["/api/books/1/overview"]
    out = _run_screen(
        """
        const h = await open(data, false);
        const works = data['/api/books/1/overview'].chapters.map(c => h.ctx._ovChapterWork(c));
        const ids = () => h.root.querySelectorAll('.chrow').length;
        const cut = [ids(), h.root.querySelector('.ov-earlier').textContent];
        h.root.querySelector('.ov-earlier').click();
        h.doc.getElementById('ov_todo_findings').click();
        const full = ids();
        await h.ctx.renderBookScreen(h.root, 1, { silentPoll: true });
        console.log(JSON.stringify({
          totals: works.map(w => w.total), hash2: works[1].hash, hash3: works[2].hash, note2: works[1].text,
          cut, full, afterPoll: ids(),
          openGroup: h.doc.getElementById('ov_todo_findings').getAttribute('aria-expanded'),
          todo: h.root.querySelector('.todo-list').textContent,
        }));
        """, data
    )
    assert sum(out["totals"]) == overview["check_work_count"] == 7
    assert [out["totals"][i] for i in (1, 2, 15)] == [4, 2, 1]
    assert out["note2"] == "2 chỗ máy thấy, 1 mục chờ duyệt, sửa văn chưa đạt"
    assert out["hash2"] == "#/chapters/2/findings"
    assert out["hash3"] == "#/chapters/3/findings/pending"
    assert out["cut"] == [6, "Xem 11 chương trước của hồi này, 2 chương còn việc"]
    assert out["full"] == out["afterPoll"] == 17
    assert out["openGroup"] == "true"
    for text in ("3 chỗ máy thấy ở 2 chương", "3 mục sổ chờ duyệt ở 2 chương", "Sửa văn chưa đạt ở chương 2."):
        assert text in out["todo"]


def test_overview_picks_act_for_closing_scene(tmp_path: Path) -> None:
    """Cảnh khép hồi: lần đầu chỉ ghi, mỗi lần đóng phát một lần, mở lại rồi đóng thì phát lại (8c.4)."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        create_book(conn, title="Bến đò")
        create_chapter(conn, 1, "Chương 1")
        save_chapter_content(conn, 1, "Nước lên.", source="manual")
        conn.commit()
    out = _run_screen(
        """
        const acts = (...closed) => [1, 2, 3].map(i => ({ id: 10 + i, act_number: i, status: closed.includes(i) ? 'closed' : 'active' }));
        const h = await open(data, false);
        const key = 'novelapp_closed_acts_1';
        const saved = () => h.ctx.localStorage.getItem(key);
        const pick = (list, before) => { const r = h.ctx._ovPickClosedAct(list, before); return [r.act && r.act.act_number, r.ids]; };
        const picks = {
          first: pick(acts(1, 2), null), one: pick(acts(1), []), many: pick(acts(1, 2, 3), [11]),
          same: pick(acts(1), [11]), reopened: pick(acts(), [11]), noActs: pick(undefined, []),
        };
        const calls = [];
        const strip = { holds: [], ready: true, plays: true, setBook() {}, setVisible() {}, addsPeak: () => true };
        strip.holdAct = on => strip.holds.push(on);
        strip.closeAct = o => { if (!strip.ready) return false; calls.push([o.title, o.note]); o.onStart(strip.plays); return true; };
        h.ctx.window.LandscapeStrip = strip;
        const act = data['/api/books/1/overview'].plot_units[0];
        const steps = [];
        const visit = async status => {
          act.status = status;
          await h.ctx.renderBookScreen(h.root, 1, { silentPoll: true });
          steps.push([saved(), calls.length, strip.holds[strip.holds.length - 1]]);
        };
        await visit('active');
        await visit('closed');
        await visit('closed');
        await visit('active');
        const menu = h.doc.getElementById('ui-menu');
        menu.hidden = false;
        await visit('closed');
        menu.hidden = true;
        strip.plays = false;
        await visit('closed');
        h.ctx.localStorage.removeItem(key);
        await visit('closed');
        console.log(JSON.stringify({ picks, steps, calls, toast: h.doc.getElementById('toast').textContent }));
        """, _screen_data(client)
    )
    assert out["picks"] == {
        "first": [None, [11, 12]], "one": [1, [11]], "many": [3, [11, 12, 13]],
        "same": [None, [11]], "reopened": [None, []], "noActs": [None, []],
    }
    assert out["steps"] == [
        ["[]", 0, False],
        ["[2]", 1, True],
        ["[2]", 1, False],
        ["[]", 1, False],
        ["[]", 1, False],
        ["[2]", 2, True],
        ["[2]", 2, False],
    ]
    assert out["calls"][0] == ["Hồi 1 đã khép lại", "Bến đò có thêm một ngọn núi"]
    assert out["toast"] == "Hồi 1 đã khép lại. Bến đò có thêm một ngọn núi."


def test_toast_steps_aside_for_closing_scene(tmp_path: Path) -> None:
    """Lời báo "Đã đóng hồi" cất đi trong cảnh khép hồi, cảnh xong thì hiện lại và nút còn bấm được (8c.4)."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        create_book(conn, title="Bến đò")
        create_chapter(conn, 1, "Chương 1")
        save_chapter_content(conn, 1, "Nước lên.", source="manual")
        conn.commit()
    out = _run_screen(
        """
        const h = await open(data, false);
        let scene = null;
        h.ctx.window.LandscapeStrip = {
          setBook() {}, setVisible() {}, holdAct() {}, addsPeak: () => true,
          closeAct: o => { scene = o; o.onStart(true); return true; },
        };
        const act = data['/api/books/1/overview'].plot_units[0];
        const toast = h.doc.getElementById('toast');
        const close = async () => {
          act.status = 'active';
          await h.ctx.renderBookScreen(h.root, 1, { silentPoll: true });
          act.status = 'closed';
          await h.ctx.renderBookScreen(h.root, 1, { silentPoll: true });
        };
        let pressed = 0;
        h.ctx.showToast('Đã đóng hồi 1.', { undoLabel: 'Gộp hồi', onUndo: () => { pressed += 1; } });
        await close();
        const during = toast.hidden;
        scene.onEnd();
        const after = [toast.hidden, toast.textContent];
        toast.querySelector('button').click();
        const quiet = toast.hidden;
        await close();
        scene.onEnd();
        const stillQuiet = toast.hidden;
        h.ctx.showToast('Lời cũ');
        await close();
        h.ctx.showToast('Lời mới');
        scene.onEnd();
        console.log(JSON.stringify({ during, after, pressed, quiet, stillQuiet, last: [toast.hidden, toast.textContent] }));
        """, _screen_data(client)
    )
    assert out["during"] is True
    assert out["after"] == [False, "Đã đóng hồi 1.Gộp hồi"]
    assert out["pressed"] == 1
    assert out["quiet"] is out["stillQuiet"] is True
    assert out["last"] == [False, "Lời mới"]


def _screen_data(client: TestClient) -> dict:
    urls = [
        "/api/books/1", "/api/books/1/overview", "/api/books/1/chapters",
        "/api/chapters/1", "/api/chapters/1/chapter_context", "/api/writing_runs",
    ]
    data = {url: _get_json(client, url) for url in urls}
    version = data["/api/chapters/1"]["current_chapter_version_id"]
    if version:
        path = f"/api/chapters/1/chapter_versions/{version}"
        data[path] = _get_json(client, path)
    return data


def _run_screen(script: str, data: dict) -> dict:
    return _run_node(
        """
        const flush = () => new Promise(resolve => setImmediate(resolve));
        const open = async (responses, editor, post) => {
          const h = createHarness({
            repoRoot: process.cwd(),
            hash: editor ? '#/chapters/1/edit' : '#/books/1',
            onFetch: async (url, opts) => {
              if (opts.method === 'POST') return post(url);
              return {json: async () => responses[url] ?? []};
            },
          });
          h.root = h.doc.getElementById('app-root');
          if (editor) await h.ctx.renderEditorScreen(h.root, 1);
          else await h.ctx.renderBookScreen(h.root, 1);
          await flush();
          return h;
        };
        """ + script, data
    )


def _step_cases(tmp_path: Path, monkeypatch) -> dict:
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        create_book(conn, title="Giờ từng bước")
        create_chapter(conn, 1, "Mở đầu")
        save_chapter_content(conn, 1, "Chữ đã viết.", source="ai_draft")
        rid = _insert_run(conn, 1, "summarizing")
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (1, '{}', '2026-12-18T08:02:00Z', '2026-12-18T08:02:00Z')"
        )
        def finish(role, minute):
            conn.execute(
                "INSERT INTO writing_step (writing_run_id, role, input_json, created_at) "
                "VALUES (?, ?, '{}', ?)", (rid, role, f"2026-12-18T08:{minute:02d}:00Z")
            )

        for role, minute in [("outline", 1), ("brief", 3), ("draft", 4), ("refine", 5)]:
            finish(role, minute)
        conn.commit()
        monkeypatch.setattr(writing_run, "_now_iso", lambda: "2026-12-18T08:09:00Z")
        writing_run._record_step_started(rid, "summarizing")
        try:
            running = _screen_data(client)
        finally:
            writing_run._clear_step_started(rid)
        finish("summarize", 12)
        finish("update_state", 13)
        conn.execute("UPDATE writing_run SET status = 'done' WHERE id = ?", (rid,))
        conn.commit()
        return {"running": running, "done": _screen_data(client)}


def test_step_times_running_and_reloaded(tmp_path: Path, monkeypatch) -> None:
    """Y1. Đồng hồ theo bước, bảy mốc giờ lấy lại được sau khi xong."""
    data = _step_cases(tmp_path, monkeypatch)
    assert data["done"]["/api/writing_runs"] == []
    out = _run_screen(
        """
        Date.now = () => Date.parse('2026-12-18T08:11:07Z');
        const h = await open(data.running, true);
        const notes = h => h.root.querySelectorAll('.steps .st-x').map(el => el.textContent);
        const elapsed = h.root.querySelector('.run-pill').textContent;
        const running = notes(h);
        const expected = [1,2,3,4,5,12,13].map((minute, idx) => {
          const time = h.ctx.formatTimeVi(new Date(Date.UTC(2026,11,18,8,minute)));
          return (idx === 1 ? 'Bạn duyệt lúc ' : 'Xong lúc ') + time;
        });
        Object.assign(data.running, data.done);
        await h.ctx._fetchAndRenderWritingRuns(
          vm.runInContext('_writingRunContainer', h.ctx), 1,
          vm.runInContext('_writingRunGeneration', h.ctx)
        );
        const completed = notes(h);
        const fresh = await open(data.done, true);
        console.log(JSON.stringify({running, elapsed, expected, completed, reloaded: notes(fresh)}));
        """, data
    )
    assert "Đã chạy 2 phút 7 giây" in out["elapsed"]
    assert out["running"] == out["expected"][:5]
    assert out["completed"] == out["reloaded"] == out["expected"]


def test_background_step_elapsed(tmp_path: Path, monkeypatch) -> None:
    """Y2. Máy đang làm tính từ bước Biên niên."""
    out = _run_screen(
        """
        Date.now = () => Date.parse('2026-12-18T08:11:07Z');
        const h = await open(data.running, false);
        console.log(JSON.stringify({text: h.root.querySelector('.ov-bg-item').textContent}));
        """, _step_cases(tmp_path, monkeypatch)
    )
    assert "Ghi biên niên chương 1 đang chạy, đã 2 phút 7 giây." in out["text"]


def test_resume_next_double_click(tmp_path: Path) -> None:
    """Y3. Hai màn gửi một lệnh mỗi màn, thăm dò lại sau khi chạy tiếp."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        create_book(conn, title="Chạy tiếp")
        create_chapter(conn, 1, "Mở đầu")
        rid = _insert_run(conn, 1, "error", "drafting")
        conn.commit()
        before = _screen_data(client)
        conn.execute("UPDATE writing_run SET status = 'drafting' WHERE id = ?", (rid,))
        conn.commit()
        after = _screen_data(client)
    out = _run_screen(
        """
        const results = [];
        for (const editor of [false, true]) {
          const responses = {...data.before};
          let finish;
          const h = await open(responses, editor, () => new Promise(resolve => { finish = resolve; }));
          const btn = h.root.querySelector('.next button');
          const initial = btn.textContent;
          btn.click();
          btn.click();
          await flush();
          const posts = h.fetchCalls.filter(c => c.method === 'POST').map(c => c.url);
          const pending = btn.disabled && btn.textContent;
          Object.assign(responses, data.after);
          finish({json: async () => data.after['/api/writing_runs'][0]});
          await flush();
          results.push({initial, pending, posts, rule: h.root.querySelector('.next').dataset.ruleId,
                        running: !!h.root.querySelector('.run-pill')});
        }
        console.log(JSON.stringify(results));
        """, {"before": before, "after": after}
    )
    for result in out:
        assert result["initial"] == "Chạy tiếp"
        assert result["pending"] == "Đang chạy tiếp bước Viết chương."
        assert result["posts"] == [f"/api/writing_runs/{rid}/resume"]
    assert out[0]["rule"] == "run_running"
    assert out[1]["rule"] == "running_here" and out[1]["running"]


def test_middle_run_locked(tmp_path: Path) -> None:
    """Y4. Giữ lượt lỗi để xem, khóa cả hai lệnh và loại khỏi việc của sách."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        create_book(conn, title="Chương giữa")
        create_chapter(conn, 1, "Mở đầu")
        save_chapter_content(conn, 1, "Chữ một.", source="manual")
        _insert_run(conn, 1, "error", "summarizing")
        _set_fallback(conn)
        create_chapter(conn, 1, "Tiếp nối")
        save_chapter_content(conn, 2, "Chữ hai.", source="manual")
        conn.commit()
    data = _screen_data(client)
    overview = data["/api/books/1/overview"]
    assert overview["chapters"][0]["status_label"] == "hand"
    assert not any(item["kind"] == "run_error" for item in overview["waiting_items"])
    assert not overview["background_runs"]
    out = _run_screen(
        """
        const book = await open(data, false);
        const h = await open(data, true);
        const buttons = h.root.querySelectorAll('.run button').filter(b => b.textContent.startsWith('Chạy tiếp'));
        const locked = buttons.map(b => {
          b.click();
          const why = h.doc.getElementById(b.getAttribute('aria-describedby'));
          return [b.getAttribute('aria-disabled'), why?.textContent];
        });
        await flush();
        console.log(JSON.stringify({locked, posts: h.fetchCalls.filter(c => c.method === 'POST').length,
          rules: [book,h].map(s => s.root.querySelector('.next').dataset.ruleId)}));
        """, data
    )
    assert "run_error" not in out["rules"]
    assert out["posts"] == 0
    assert out["locked"] == [["true", "Chương sau đã có chữ, nên AI không viết lại được chương này. "
                              "Chương này vẫn sửa tay được."]] * 2


def test_start_retry_keeps_created_chapter(tmp_path: Path) -> None:
    """Y5. Thử lại ngay trong hộp khi chưa cài AI, kể cả khi số chương vừa đổi."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        create_book(conn, title="Thử lại")
    overview = _get_json(client, "/api/books/1/overview")
    path = "/api/books/1/chapters"
    # Có chương khác được tạo sau khi mở hộp.
    assert client.post(path, json={"title": "Mở đầu"}).status_code == 201
    created = client.post(path, json={"title": "Chưa đặt tên"}).json()
    failed = client.post("/api/writing_runs", json={"chapter_id": created["id"], "direction": "Thử lại"})
    assert failed.status_code == 409
    out = _run_screen(
        """
        const h = await open({'/api/books/1/overview': data.overview}, false, async url =>
          url.endsWith('/chapters') ? {json: async () => data.created}
            : {ok: false, status: 409, json: async () => data.failed});
        h.root.querySelector('.next button').click();
        const dlg = h.doc.getElementById('ui-dialog');
        h.doc.getElementById('run-start-dir').value = 'Thử lại';
        const titles = [];
        for (let i=0; i<2; i++) {
          dlg.querySelector('.btn-primary').click();
          await flush();
          titles.push(dlg.querySelector('.dlg-t').textContent);
        }
        const posts = h.fetchCalls.filter(c => c.method === 'POST');
        console.log(JSON.stringify({titles, urls: posts.map(c => c.url),
          ids: posts.slice(1).map(c => JSON.parse(c.body).chapter_id)}));
        """, {"overview": overview, "created": created, "failed": failed.json()}
    )
    assert out["urls"] == [path, "/api/writing_runs", "/api/writing_runs"]
    assert out["ids"] == [created["id"]] * 2
    assert out["titles"] == ["Viết chương 2"] * 2
