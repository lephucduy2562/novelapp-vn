"""Kiểm thử X2 cho GD8b-NV06: Chạy mã JS thật trên JSON từ máy chủ thử bằng Node."""

from __future__ import annotations

import json
from pathlib import Path
import random
import re
import subprocess
import unicodedata

from fastapi.testclient import TestClient

from app.main import create_app
from app.storage import create_book, create_chapter, open_database, save_chapter_content
from app.storage.finding import create_finding
from app.style_check.chapter_diff import _build_utf16_mapper, _split_paragraphs_with_utf16
from app.world import create_character
from app.world.plot_thread import create_plot_thread
from app.world.story_fact import create_story_fact
from tests.test_api import _make_api_sample_outline

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SAMPLE_PW = "Mat-khau-ui-8b6!"

_NODE_HARNESS = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const REPO_ROOT = __DATA__.repoRoot;

class FakeClassList {
  constructor(el) { this.el = el; this._set = new Set(); }
  _syncFromAttr(val) {
    this._set = new Set(String(val || '').split(/\s+/).filter(Boolean));
  }
  _syncToAttr() {
    this.el._attrs.class = Array.from(this._set).join(' ');
  }
  add(...names) { for (const n of names) if (n) this._set.add(n); this._syncToAttr(); }
  remove(...names) { for (const n of names) this._set.delete(n); this._syncToAttr(); }
  toggle(n, force) {
    if (force === undefined) {
      if (this._set.has(n)) { this._set.delete(n); this._syncToAttr(); return false; }
      this._set.add(n); this._syncToAttr(); return true;
    }
    if (force) this._set.add(n); else this._set.delete(n);
    this._syncToAttr();
    return Boolean(force);
  }
  contains(n) { return this._set.has(n); }
}

function matchSimple(el, sel) {
  if (!el || el.nodeType !== 1) return false;
  sel = sel.trim();
  if (!sel) return false;
  let tag = null;
  let rest = sel;
  const tagM = /^[a-zA-Z0-9_-]+/.exec(rest);
  if (tagM) { tag = tagM[0].toUpperCase(); rest = rest.slice(tagM[0].length); }
  if (tag && el.tagName !== tag) return false;
  while (rest.length > 0) {
    if (rest[0] === '.') {
      const m = /^\.([a-zA-Z0-9_-]+)/.exec(rest);
      if (!m) break;
      if (!el.classList.contains(m[1])) return false;
      rest = rest.slice(m[0].length);
    } else if (rest[0] === '#') {
      const m = /^#([a-zA-Z0-9_-]+)/.exec(rest);
      if (!m) break;
      if (el.id !== m[1]) return false;
      rest = rest.slice(m[0].length);
    } else if (rest[0] === '[') {
      const m = /^\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]/.exec(rest);
      if (!m) break;
      const av = el.getAttribute(m[1]);
      if (m[2] !== undefined) { if (av !== m[2]) return false; }
      else { if (av === null || av === undefined) return false; }
      rest = rest.slice(m[0].length);
    } else if (rest.startsWith(':not(')) {
      const end = rest.indexOf(')');
      if (end < 0) break;
      const inner = rest.slice(5, end);
      if (matchSimple(el, inner)) return false;
      rest = rest.slice(end + 1);
    } else {
      break;
    }
  }
  return true;
}

function matchSelector(el, selector) {
  return selector.split(',').some(part => {
    const tokens = part.trim().split(/\s+/).filter(Boolean);
    if (tokens.length === 0) return false;
    if (!matchSimple(el, tokens[tokens.length - 1])) return false;
    let cur = el.parentNode;
    for (let i = tokens.length - 2; i >= 0; i -= 1) {
      let found = false;
      while (cur && cur.nodeType === 1) {
        if (matchSimple(cur, tokens[i])) { found = true; cur = cur.parentNode; break; }
        cur = cur.parentNode;
      }
      if (!found) return false;
    }
    return true;
  });
}

class FakeNode {
  constructor(nodeType, val) {
    this.nodeType = nodeType;
    this._text = val || '';
    this.parentNode = null;
    this.childNodes = [];
  }
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v == null ? '' : v); }
  get nodeValue() { return this._text; }
  set nodeValue(v) { this._text = String(v == null ? '' : v); }
  get nextSibling() {
    if (!this.parentNode) return null;
    const i = this.parentNode.childNodes.indexOf(this);
    return i >= 0 && i + 1 < this.parentNode.childNodes.length ? this.parentNode.childNodes[i + 1] : null;
  }
  get previousSibling() {
    if (!this.parentNode) return null;
    const i = this.parentNode.childNodes.indexOf(this);
    return i > 0 ? this.parentNode.childNodes[i - 1] : null;
  }
  remove() {
    if (this.parentNode) {
      const idx = this.parentNode.childNodes.indexOf(this);
      if (idx >= 0) this.parentNode.childNodes.splice(idx, 1);
      this.parentNode = null;
    }
  }
}

class FakeElement extends FakeNode {
  constructor(tagName) {
    super(1, '');
    this.tagName = String(tagName).toUpperCase();
    this._attrs = {};
    this._listeners = {};
    this.classList = new FakeClassList(this);
    this.dataset = new Proxy({}, {
      get: (_t, prop) => this._attrs['data-' + String(prop).replace(/[A-Z]/g, m => '-' + m.toLowerCase())],
      set: (_t, prop, val) => { this._attrs['data-' + String(prop).replace(/[A-Z]/g, m => '-' + m.toLowerCase())] = String(val); return true; },
    });
    this._styleMap = new Map();
    this.style = {
      setProperty: (k, v) => { this._styleMap.set(k, String(v)); },
      getPropertyValue: (k) => this._styleMap.get(k) || '',
      left: '', top: '', position: '', zIndex: '',
    };
    this.value = '';
    this.checked = false;
    this.disabled = false;
    this.readOnly = false;
    this.selected = false;
    this.hidden = false;
    this.scrollTop = 0;
    this.scrollLeft = 0;
    this.offsetWidth = 200;
    this.offsetHeight = 36;
  }
  get id() { return this._attrs.id || ''; }
  set id(v) { this._attrs.id = String(v == null ? '' : v); }
  get className() { return this._attrs.class || ''; }
  set className(v) { this._attrs.class = String(v == null ? '' : v); this.classList._syncFromAttr(this._attrs.class); }
  get htmlFor() { return this._attrs.for || ''; }
  set htmlFor(v) { this._attrs.for = String(v == null ? '' : v); }
  get title() { return this._attrs.title || ''; }
  set title(v) { this._attrs.title = String(v == null ? '' : v); }
  get children() { return this.childNodes.filter(c => c.nodeType === 1); }
  get firstChild() { return this.childNodes[0] || null; }
  get options() { return this.tagName === 'SELECT' ? this.children.filter(c => c.tagName === 'OPTION') : []; }
  get isConnected() {
    let cur = this;
    while (cur) {
      if (cur._isDocRoot) return true;
      cur = cur.parentNode;
    }
    return false;
  }
  get textContent() {
    return this.childNodes.map(c => c.textContent).join('');
  }
  set textContent(v) {
    this.childNodes = [];
    const s = String(v == null ? '' : v);
    if (s) {
      const tn = new FakeNode(3, s);
      tn.parentNode = this;
      this.childNodes.push(tn);
    }
  }
  setAttribute(k, v) {
    const sk = String(k);
    const sv = String(v);
    this._attrs[sk] = sv;
    if (sk === 'class') this.classList._syncFromAttr(sv);
    if (sk === 'hidden') this.hidden = true;
    if (sk === 'disabled') this.disabled = true;
    if (sk === 'value') this.value = sv;
  }
  getAttribute(k) {
    const v = this._attrs[String(k)];
    return v === undefined ? null : v;
  }
  removeAttribute(k) {
    delete this._attrs[String(k)];
    if (k === 'hidden') this.hidden = false;
    if (k === 'disabled') this.disabled = false;
    if (k === 'class') this.classList._syncFromAttr('');
  }
  append(...nodes) { for (const n of nodes) this.appendChild(typeof n === 'string' ? new FakeNode(3, n) : n); }
  appendChild(child) {
    if (!child) return child;
    if (child.parentNode) child.remove();
    child.parentNode = this;
    this.childNodes.push(child);
    return child;
  }
  removeChild(child) {
    if (!child) return child;
    const idx = this.childNodes.indexOf(child);
    if (idx >= 0) {
      this.childNodes.splice(idx, 1);
      child.parentNode = null;
    }
    return child;
  }
  get parentElement() { return this.parentNode; }
  replaceWith(node) {
    const parent = this.parentNode;
    parent.insertBefore(node, this);
    parent.removeChild(this);
  }
  insertBefore(child, ref) {
    if (!ref) return this.appendChild(child);
    if (child.parentNode) child.remove();
    const idx = this.childNodes.indexOf(ref);
    if (idx < 0) return this.appendChild(child);
    child.parentNode = this;
    this.childNodes.splice(idx, 0, child);
    return child;
  }
  replaceChildren(...nodes) {
    for (const c of this.childNodes) c.parentNode = null;
    this.childNodes = [];
    for (const n of nodes) if (n) this.appendChild(n);
  }
  contains(other) {
    let cur = other;
    while (cur) {
      if (cur === this) return true;
      cur = cur.parentNode;
    }
    return false;
  }
  closest(sel) {
    let cur = this;
    while (cur && cur.nodeType === 1) {
      if (matchSelector(cur, sel)) return cur;
      cur = cur.parentNode;
    }
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (node) => {
      for (const ch of node.childNodes) {
        if (ch.nodeType === 1) {
          if (matchSelector(ch, sel)) out.push(ch);
          walk(ch);
        }
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  addEventListener(type, fn) {
    if (!this._listeners[type]) this._listeners[type] = [];
    this._listeners[type].push(fn);
  }
  removeEventListener(type, fn) {
    if (!this._listeners[type]) return;
    this._listeners[type] = this._listeners[type].filter(x => x !== fn);
  }
  dispatchEvent(ev) {
    const e = typeof ev === 'string' ? { type: ev } : { ...ev };
    e.target = e.target || this;
    e.preventDefault = e.preventDefault || (() => { e.defaultPrevented = true; });
    e.stopPropagation = e.stopPropagation || (() => {});
    let cur = this;
    while (cur) {
      const fns = (cur._listeners && cur._listeners[e.type]) || [];
      for (const fn of fns.slice()) fn.call(cur, e);
      cur = cur.parentNode;
    }
    return !e.defaultPrevented;
  }
  click() {
    if (this.disabled) return;
    this.dispatchEvent({ type: 'click' });
  }
  focus() { if (this._doc) this._doc.activeElement = this; }
  blur() {}
  scrollIntoView() {}
  getBoundingClientRect() { return { left: 100, top: 200, right: 300, bottom: 230, width: 200, height: 30 }; }
  setAttributeNS(_ns, k, v) { this.setAttribute(k, v); }
}

function createHarness(opts = {}) {
  const storage = new Map(Object.entries(opts.initialStorage || {}));
  const localStorage = {
    getItem: (k) => storage.has(k) ? storage.get(k) : null,
    setItem: (k, v) => storage.set(String(k), String(v)),
    removeItem: (k) => storage.delete(k),
  };
  const docRoot = new FakeElement('html');
  docRoot._isDocRoot = true;
  const body = new FakeElement('body');
  docRoot.appendChild(body);
  const appRoot = new FakeElement('main');
  appRoot.id = 'app-root';
  body.appendChild(appRoot);
  const toast = new FakeElement('div');
  toast.id = 'toast';
  toast.className = 'toast hidden';
  body.appendChild(toast);
  const floatbar = new FakeElement('div');
  floatbar.id = 'ui-floatbar';
  floatbar.className = 'floatbar';
  floatbar.hidden = true;
  body.appendChild(floatbar);
  const pop = new FakeElement('div'); pop.id = 'ui-pop'; pop.hidden = true; body.appendChild(pop);
  const menu = new FakeElement('div'); menu.id = 'ui-menu'; menu.hidden = true; body.appendChild(menu);
  const scrim = new FakeElement('div'); scrim.id = 'ui-scrim'; scrim.hidden = true; body.appendChild(scrim);
  const dialog = new FakeElement('div'); dialog.id = 'ui-dialog'; dialog.hidden = true; body.appendChild(dialog);
  const drawer = new FakeElement('aside'); drawer.id = 'ui-drawer'; drawer.hidden = true; body.appendChild(drawer);
  const appShell = new FakeElement('div'); appShell.id = 'app-shell'; body.appendChild(appShell);

  const docListeners = {};
  const winListeners = {};
  const doc = {
    documentElement: docRoot,
    body,
    activeElement: body,
    hidden: false,
    createElement: (tag) => { const el = new FakeElement(tag); el._doc = doc; return el; },
    createElementNS: (_ns, tag) => { const el = new FakeElement(tag); el._doc = doc; return el; },
    createTextNode: (t) => new FakeNode(3, t),
    getElementById: (id) => {
      const walk = (n) => {
        if (n.nodeType === 1 && n.id === id) return n;
        for (const c of n.childNodes) { const r = walk(c); if (r) return r; }
        return null;
      };
      return walk(docRoot);
    },
    querySelectorAll: (sel) => docRoot.querySelectorAll(sel),
    querySelector: (sel) => docRoot.querySelector(sel),
    contains: (other) => docRoot.contains(other),
    addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
    removeEventListener: (t, fn) => { if (docListeners[t]) docListeners[t] = docListeners[t].filter(x => x !== fn); },
    dispatchEvent: (ev) => {
      const e = typeof ev === 'string' ? { type: ev } : { ...ev };
      e.preventDefault = e.preventDefault || (() => { e.defaultPrevented = true; });
      for (const fn of (docListeners[e.type] || []).slice()) fn(e);
    },
    createRange: () => ({
      setStart() {}, setEnd() {}, collapse() {}, selectNodeContents() {},
      cloneRange() { return this; },
      toString() { return selectionState.text; },
      getBoundingClientRect() { return { left: 100, top: 200, right: 260, bottom: 224, width: 160, height: 24 }; },
    }),
  };

  const selectionState = { text: '', anchorNode: null, isCollapsed: true };
  let timers = [];
  let timerSeq = 1;
  let fakeNow = 0;

  const win = {
    document: doc,
    localStorage,
    sessionStorage: localStorage,
    innerWidth: opts.innerWidth || 1360,
    innerHeight: 820,
    scrollX: 0,
    scrollY: 0,
    location: { hash: '', href: 'http://localhost/' },
    matchMedia: () => ({ matches: Boolean(opts.forcedColors), addEventListener() {}, addListener() {} }),
    getComputedStyle: () => ({ position: 'fixed' }),
    getSelection: () => ({
      get isCollapsed() { return selectionState.isCollapsed; },
      get anchorNode() { return selectionState.anchorNode; },
      get rangeCount() { return selectionState.isCollapsed ? 0 : 1; },
      getRangeAt() {
        return {
          startContainer: selectionState.anchorNode,
          startOffset: 0,
          cloneRange() { return this; },
          selectNodeContents() {},
          setEnd() {},
          toString() { return selectionState.text; },
          getBoundingClientRect() { return { left: 100, top: 200, right: 260, bottom: 224, width: 160, height: 24 }; },
        };
      },
      toString() { return selectionState.text; },
      removeAllRanges() { selectionState.isCollapsed = true; selectionState.text = ''; },
      addRange() {},
    }),
    navigator: { clipboard: { writeText: async () => {} } },
    addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
    removeEventListener: (t, fn) => { if (winListeners[t]) winListeners[t] = winListeners[t].filter(x => x !== fn); },
    dispatchEvent: (ev) => {
      const e = typeof ev === 'string' ? { type: ev } : { ...ev };
      e.preventDefault = e.preventDefault || (() => { e.defaultPrevented = true; });
      for (const fn of (winListeners[e.type] || []).slice()) fn(e);
    },
    history: { replaceState() {}, pushState() {} },
    EventSource: function() { this.close = () => {}; },
    setTimeout: (fn, ms = 0) => {
      const id = timerSeq++;
      timers.push({ id, fn, at: fakeNow + Math.max(0, Number(ms) || 0) });
      return id;
    },
    clearTimeout: (id) => { timers = timers.filter(t => t.id !== id); },
    setInterval: () => 99999,
    clearInterval: () => {},
    requestAnimationFrame: (fn) => fn(),
    fetch: async (url, fetchOpts = {}) => {
      if (opts.onFetch) {
        const res = await opts.onFetch(url, fetchOpts);
        if (res && !res.headers) {
          res.headers = { get: (k) => String(k).toLowerCase() === 'content-type' ? 'application/json' : null };
        }
        if (res && typeof res.text !== 'function' && typeof res.json === 'function') {
          res.text = async () => JSON.stringify(await res.json());
        }
        return res;
      }
      return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => ({}), text: async () => '{}' };
    },
    confirm: () => false,
    alert: () => {},
    console,
    Date,
    Math,
    JSON,
    Object,
    Array,
    String,
    Number,
    Boolean,
    RegExp,
    Map,
    Set,
    Promise,
    Error,
    TypeError,
    URLSearchParams,
    AbortController,
    encodeURIComponent,
    decodeURIComponent,
    parseInt,
    parseFloat,
    isNaN,
    isFinite,
    setImmediate,
  };
  win.window = win;
  win.self = win;
  win.globalThis = win;
  const ctx = vm.createContext(win);
  const files = opts.files || [
    'web/js/ui_text.js',
    'web/js/api.js',
    'web/js/world.js',
    'web/js/book.js',
    'web/js/writing_runs.js',
    'web/js/findings.js',
    'web/js/outline_review.js',
    'web/js/editor.js',
    'web/js/reader.js',
    'web/js/writing_steps.js',
    'web/js/app.js',
  ];
  for (const rel of files) {
    const src = fs.readFileSync(path.join(REPO_ROOT, rel), 'utf8');
    vm.runInContext(src, ctx, { filename: rel });
  }
  ctx.UI_TEXT = vm.runInContext('typeof UI_TEXT !== "undefined" ? UI_TEXT : null', ctx);
  const toasts = [];
  const origShowToast = ctx.showToast;
  ctx.showToast = (msg, optsOrErr) => {
    toasts.push({ msg: String(msg), optsOrErr });
    if (origShowToast) origShowToast(msg, optsOrErr);
  };

  return {
    ctx, doc, win, appRoot, body, toast, floatbar, dialog, drawer, menu, storage, toasts, selectionState,
    advanceTimers: async (ms) => {
      const target = fakeNow + ms;
      while (true) {
        timers.sort((a, b) => a.at - b.at);
        const next = timers[0];
        if (!next || next.at > target) break;
        timers.shift();
        fakeNow = next.at;
        next.fn();
        await new Promise(r => setImmediate(r));
      }
      fakeNow = target;
    },
    flush: async (n = 4) => {
      for (let i = 0; i < n; i += 1) await new Promise(r => setImmediate(r));
    },
    isVisible: (el) => {
      let cur = el;
      while (cur && cur.nodeType === 1) {
        if (cur.hidden || cur.classList.contains('hidden')) return false;
        cur = cur.parentNode;
      }
      return true;
    },
    visibleText: (root) => {
      const parts = [];
      const walk = (n) => {
        if (!n) return;
        if (n.nodeType === 3) { parts.push(n._text || ''); return; }
        if (n.nodeType !== 1) return;
        if (n.hidden || n.classList.contains('hidden')) return;
        for (const c of n.childNodes) walk(c);
      };
      walk(root);
      return parts.join(' ');
    },
  };
}
"""


def _run_node(script: str, data: dict) -> dict:
    payload = f"const __DATA__ = {json.dumps(data, ensure_ascii=False)};\n{_NODE_HARNESS}\n(async () => {{\n{script}\n}})().catch(e => {{ console.error(e); process.exit(1); }});"
    proc = subprocess.run(
        ["node"],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(_REPO_ROOT),
        timeout=30,
    )
    assert proc.returncode == 0, f"Node lỗi:\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _seed_server_data(tmp_path: Path) -> dict:
    db_path = tmp_path / "ui_8b6.db"
    app = create_app(db_path, config_path=tmp_path / "config.toml")
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    conn = open_database(db_path)
    try:
        book = create_book(conn, title="Bến đò mùa lũ")
        lan = create_character(conn, book["id"], {"name": "Thành", "tier": "main", "dialogue_color_slot": 4})
        toan = create_character(conn, book["id"], {"name": "Toàn", "tier": "support", "dialogue_color_slot": 1})
        thread_item = create_plot_thread(conn, book["id"], {"title": "Mật thư trên bến"})
        fact = create_story_fact(conn, book["id"], {"label": "Người gửi thư", "content": "Toàn đã gửi thư."})
        ch1 = create_chapter(conn, book["id"], "Nước lên chân đê", number=1)
        ch2 = create_chapter(conn, book["id"], "Bến cũ đêm mưa", number=2)
        conn.execute("UPDATE chapter SET story_day_start = 10 WHERE id = ?", (ch1["id"],))
        draft_txt = (
            "Đoạn một giữ nguyên.\n"
            '"Buộc rồi u ạ," Thành đáp đều đều.\n\n'
            "Đoạn ba cũ trước khi sửa văn.\n\n\n"
            '"Anh Thành ơi!" Toàn gọi lớn đều đều.'
        )
        v1 = save_chapter_content(conn, ch1["id"], draft_txt, source="ai_draft")
        ref_txt = (
            "Đoạn một giữ nguyên.\n"
            '"Buộc rồi u ạ," Thành đáp đều đều.\n\n'
            "Đoạn ba đã được sửa văn mượt hơn.\n\n\n"
            '"Anh Thành ơi!" Toàn gọi lớn đều đều.'
        )
        v2 = save_chapter_content(conn, ch1["id"], ref_txt, source="ai_refine")
        f1 = create_finding(
            conn,
            v2["id"],
            {
                "rule_id": "R_OBS",
                "error_code": "NHIP-005",
                "source": "rule",
                "severity": "observe",
                "start_offset": 0,
                "end_offset": 8,
                "advice": "Mở đầu nên sinh động hơn.",
            },
        )
        f2 = create_finding(
            conn,
            v2["id"],
            {
                "rule_id": "R_BLK",
                "error_code": "CAM-001",
                "source": "rule",
                "severity": "block",
                "start_offset": ref_txt.index("Anh Thành"),
                "end_offset": ref_txt.index("Anh Thành") + 7,
                "advice": "Kiểm tra lại câu nối.",
            },
        )
        f3 = create_finding(conn, v2["id"], {
            "rule_id": "R_WHOLE",
            "error_code": "NHIP-004",
            "source": "rule",
            "severity": "observe",
            "start_offset": None,
            "end_offset": None,
            "advice": "Xem lại nhịp chung của chương.",
        })
        conn.execute(
            "INSERT INTO dialogue_speaker (chapter_version_id, dialogue_index, character_id, source) "
            "VALUES (?, 1, ?, 'ai')",
            (v2["id"], lan["id"]),
        )
        conn.execute(
            "INSERT INTO dialogue_speaker (chapter_version_id, dialogue_index, character_id, source) "
            "VALUES (?, 2, ?, 'ai')",
            (v2["id"], toan["id"]),
        )
        # Thêm một lượt chờ duyệt dàn ý ở chương 2 để thử cảnh báo viết lại chương 1
        r_id = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, error, created_at) "
            "VALUES (?, 'Viết chương 2', 'awaiting_outline_approval', '', '2026-12-20T09:00:00+07:00')",
            (ch2["id"],),
        ).lastrowid
        outline = _make_api_sample_outline(f"C-{lan['id']}", "")
        outline["scenes"][1]["pov"] = f"C-{toan['id']}"
        outline["scenes"][1]["present"] = [f"C-{toan['id']}"]
        outline["scenes"][1]["anchor"] = {"kind": "thread", "id": f"T-{thread_item['id']}"}
        outline["scenes"][0]["beats"][1].update({
            "mode": "fixed", "outcome": "", "reveals": [{"fact_id": f"F-{fact['id']}", "to": [f"C-{lan['id']}"]}],
        })
        outline["scenes"][1]["beats"][0].update({
            "mode": "fixed", "outcome": "", "threads": [f"T-{thread_item['id']}"],
            "actors": [f"C-{toan['id']}"],
        })
        outline["scenes"][1]["beats"][1]["actors"] = [f"C-{toan['id']}"]
        outline["proposals"] = {
            "new_characters": [{"name": "Ông Cả", "note": "Chủ nhà bãi Tân Lập"}],
            "new_threads": [{"title": "Món nợ thóc", "question": "Trả bằng gì?", "level": "side", "stakes": "medium"}],
            "new_debts": [{"label": "Đèn bão", "content": "Có khắc tên lạ.", "kind": "plant", "weight": "medium"}],
            "new_facts": [{"label": "Đêm cha mất", "content": "Bác Khiêm có mặt."}],
            "closes_act": True,
        }
        conn.execute(
            "INSERT INTO writing_step "
            "(writing_run_id, chapter_id, book_id, role, model, input_json, output_text, "
            "elapsed_ms, input_tokens, output_tokens, error, prompt_version, switches_json, gate_results_json, created_at) "
            "VALUES (?, ?, ?, 'outline', 'fake', '{}', ?, 500, 100, 50, '', '{}', '{}', ?, '2026-12-20T09:01:00+07:00')",
            (
                r_id,
                ch2["id"],
                book["id"],
                json.dumps(outline, ensure_ascii=False),
                json.dumps([{"gate": "outline", "result": "fell_back", "errors": [{"code": "K1", "message": f"Cảnh 1, nhịp 1 cần kiểm tra C-{lan['id']}"}], "warnings": [{"code": "K10", "message": "Cảnh 1 có lưu ý"}]}], ensure_ascii=False),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    def _get(url: str):
        r = client.get(url)
        assert r.status_code == 200, f"GET {url} -> {r.status_code}: {r.text}"
        return r.json()

    return {
        "repoRoot": str(_REPO_ROOT),
        "book": _get(f"/api/books/{book['id']}"),
        "chapters": _get(f"/api/books/{book['id']}/chapters"),
        "characters": _get(f"/api/books/{book['id']}/characters?include_deleted=true"),
        "threads": _get(f"/api/books/{book['id']}/plot_threads"),
        "facts": _get(f"/api/books/{book['id']}/story_facts"),
        "overview": _get(f"/api/books/{book['id']}/overview"),
        "ch1": _get(f"/api/chapters/{ch1['id']}"),
        "ch2": _get(f"/api/chapters/{ch2['id']}"),
        "ch1Context": _get(f"/api/chapters/{ch1['id']}/chapter_context"),
        "ch2Context": _get(f"/api/chapters/{ch2['id']}/chapter_context"),
        "ch1Versions": _get(f"/api/chapters/{ch1['id']}/chapter_versions"),
        "ch1V1": _get(f"/api/chapters/{ch1['id']}/chapter_versions/{v1['id']}"),
        "ch1V2": _get(f"/api/chapters/{ch1['id']}/chapter_versions/{v2['id']}"),
        "ch1Findings": _get(f"/api/chapters/{ch1['id']}/findings?status=open"),
        "ch1RefineView": _get(f"/api/chapters/{ch1['id']}/refine_view"),
        "ch1TextParts": _get(f"/api/chapters/{ch1['id']}/text_parts"),
        "ch1Speakers": _get(f"/api/chapter_versions/{v2['id']}/dialogue_speakers"),
        "ch2Runs": _get(f"/api/chapters/{ch2['id']}/writing_runs"),
        "ch2Steps": _get(f"/api/writing_steps?chapter_id={ch2['id']}"),
        "ch2StepDetail": _get(f"/api/writing_steps/{_get(f'/api/writing_steps?chapter_id={ch2['id']}')[0]['id']}"),
        "refText": ref_txt,
        "draftText": draft_txt,
        "v1Id": v1["id"],
        "v2Id": v2["id"],
        "f1Id": f1["id"],
        "f2Id": f2["id"],
        "f3Id": f3["id"],
        "lanId": lan["id"],
        "toanId": toan["id"],
    }


def test_x2_paper_roundtrip_and_diff_alignment(tmp_path: Path) -> None:
    """X2: Dựng rồi ghép tờ giấy đúng từng ký tự >= 220 chuỗi ngẫu nhiên + số đoạn khớp chapter_diff.py."""
    rng = random.Random(20261221)
    pieces = [
        "Gần sáng nước lên bậc thứ năm.",
        "— Buộc rồi u ạ!   ",
        "Đoạn có khoảng trắng cuối  \r",
        unicodedata.normalize("NFD", "Tiếng Việt dấu tổ hợp đặng"),
        "***",
        "Một câu đơn",
    ]
    samples: list[str] = [
        "",
        "\n",
        "\n\n\n",
        "\r\n",
        "Đầu\nGiữa\n\n\nCuối",
        "  — Gạch thoại đầu dòng  \r\n\r\nDòng hai  ",
        unicodedata.normalize("NFD", "Chuỗi tổ hợp á à ả ã ạ\n\nDòng thứ hai"),
    ]
    for _ in range(220):
        k = rng.randint(0, 6)
        parts = []
        for i in range(k):
            parts.append(rng.choice(pieces))
            if i < k - 1:
                parts.append(rng.choice(["\n", "\n\n", "\n\n\n", "\r\n", "\r\n\r\n"]))
        prefix = rng.choice(["", "\n", "\n\n"])
        suffix = rng.choice(["", "\n", "\n\n", "\r\n"])
        samples.append(prefix + "".join(parts) + suffix)

    py_counts = [
        len(_split_paragraphs_with_utf16(s, _build_utf16_mapper(s)))
        for s in samples
    ]
    # Bổ sung chữ thật của mọi chương trong dữ liệu mẫu mini_story.json và sample_story.json
    for seed_name in ("mini_story.json", "sample_story.json"):
        seed_path = _REPO_ROOT / "experiments" / "seed" / seed_name
        seed_obj = json.loads(seed_path.read_text(encoding="utf-8"))
        for ch in seed_obj.get("chapter", []):
            ch_txt = "\n\n".join(
                sc.get("text", "") for sc in ch.get("scene", []) if sc.get("text")
            )
            if ch_txt:
                samples.append(ch_txt)
    py_counts = [
        len(_split_paragraphs_with_utf16(s, _build_utf16_mapper(s)))
        for s in samples
    ]
    res = _run_node(
        """
        const h = createHarness();
        let mismatches = 0;
        let countMismatches = 0;
        for (let i = 0; i < __DATA__.samples.length; i += 1) {
          const s = __DATA__.samples[i];
          const doc = h.ctx._splitPaperDocument(s);
          const joined = h.ctx._joinPaperDocument(doc);
          if (joined !== s) mismatches += 1;
          const jsCount = doc.isEmptyDoc ? 0 : doc.paras.length;
          if (jsCount !== __DATA__.pyCounts[i]) countMismatches += 1;
        }
        // Dán nhiều đoạn + Enter + Backspace + Delete + không dirty khi mới mở
        const res = { mismatches, countMismatches, total: __DATA__.samples.length };
        console.log(JSON.stringify(res));
        """,
        {"repoRoot": str(_REPO_ROOT), "samples": samples, "pyCounts": py_counts},
    )
    assert res["total"] >= 220
    assert res["mismatches"] == 0
    assert res["countMismatches"] == 0


def test_x2_refine_unchanged_paragraph(tmp_path: Path) -> None:
    data = _seed_server_data(tmp_path)
    out = _run_node(
        """
        const h = createHarness();
        const view = __DATA__.ch1RefineView;
        const same = view.diff.blocks.find(b => b.kind === 'equal');
        const items = [];
        // Kiểm riêng phép so từng cặp bằng chính hai vế máy chủ trả về.
        h.ctx._appendRefineChanges(items, same);
        const text = same.left_paragraphs[0].map(seg => seg.text).join('');
        const changed = h.ctx._extractRefineChangedItems(view);
        console.log(JSON.stringify({ text, items, marked: changed.some(it => it.newText === text) }));
        """,
        data,
    )
    assert out["text"] == "Đoạn một giữ nguyên."
    assert out["items"] == []
    assert out["marked"] is False


def test_x2_editor_autosave_find_floatbar_findings_refine_versions_and_rewrite(tmp_path: Path) -> None:
    """X2: Tự lưu 20s, Tìm/thay/hoàn tác, Thanh nổi + 12 cặp, Chấm phát hiện, Vừa sửa văn, Phiên bản, Viết lại."""
    data = _seed_server_data(tmp_path)
    out = _run_node(
        """
        let saveCalls = [];
        let skipCalls = [];
        let avoidPairs = [];
        for (let i = 1; i <= 11; i += 1) {
          avoidPairs.push({ id: 100 + i, book_id: __DATA__.book.id, avoid_text: 'tránh ' + i, prefer_text: 'thay ' + i });
        }
        let nextAvoidId = 200;
        let avoidPostCalls = 0;
        let avoidDelCalls = 0;
        let delayFirstSave = false;
        let failNextSave = false;
        let resolveFirstSave = null;
        let verSeq = 900;
        let ch1MiddleMode = false;

        const h = createHarness({
          onFetch: async (url, opts = {}) => {
            const m = (opts.method || 'GET').toUpperCase();
            if (url === `/api/chapters/${__DATA__.ch1.id}`) return { ok: true, status: 200, json: async () => (ch1MiddleMode ? { ...__DATA__.ch1, middle_locked: true } : __DATA__.ch1) };
            if (url === `/api/books/${__DATA__.book.id}`) return { ok: true, status: 200, json: async () => __DATA__.book };
            if (url === `/api/books/${__DATA__.book.id}/chapters`) return { ok: true, status: 200, json: async () => __DATA__.chapters };
            if (url === `/api/books/${__DATA__.book.id}/characters?include_deleted=true`) return { ok: true, status: 200, json: async () => __DATA__.characters };
            if (url === `/api/books/${__DATA__.book.id}/overview`) return { ok: true, status: 200, json: async () => __DATA__.overview };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_context`) return { ok: true, status: 200, json: async () => __DATA__.ch1Context };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_plan`) return { ok: true, status: 200, json: async () => null };
            if (url === `/api/books/${__DATA__.book.id}/style_avoid_pairs` && m === 'GET') return { ok: true, status: 200, json: async () => avoidPairs.slice() };
            if (url === `/api/books/${__DATA__.book.id}/style_avoid_pairs` && m === 'POST') {
              avoidPostCalls += 1;
              const b = JSON.parse(opts.body);
              const created = { id: nextAvoidId++, book_id: __DATA__.book.id, ...b };
              avoidPairs.push(created);
              return { ok: true, status: 201, json: async () => created };
            }
            const delAv = /^\\/api\\/style_avoid_pairs\\/(\\d+)$/.exec(url);
            if (delAv && m === 'DELETE') {
              avoidDelCalls += 1;
              avoidPairs = avoidPairs.filter(x => x.id !== Number(delAv[1]));
              return { ok: true, status: 204, text: async () => '' };
            }
            if (url === `/api/chapters/${__DATA__.ch1.id}/findings?status=open`) return { ok: true, status: 200, json: async () => __DATA__.ch1Findings };
            if (url === `/api/chapters/${__DATA__.ch1.id}/refine_view`) return { ok: true, status: 200, json: async () => __DATA__.ch1RefineView };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_versions/${__DATA__.v2Id}`) return { ok: true, status: 200, json: async () => __DATA__.ch1V2 };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_versions/${__DATA__.v1Id}`) return { ok: true, status: 200, json: async () => __DATA__.ch1V1 };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_versions` && m === 'GET') {
              return { ok: true, status: 200, json: async () => [
                { id: __DATA__.v1Id, source: 'manual', created_at: '2026-12-20T01:00:00Z' },
                { id: 30, source: 'ai_draft', created_at: '2026-12-20T02:00:00Z' },
                { id: 40, source: 'ai_refine', created_at: '2026-12-20T03:00:00Z' },
                { id: 50, source: 'ai_patch', created_at: '2026-12-20T04:00:00Z' },
                { id: __DATA__.v2Id, source: 'restore', created_at: '2026-12-20T05:00:00Z', restored_from_chapter_version_id: 30 },
              ]};
            }
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_versions` && m === 'POST') {
              const body = JSON.parse(opts.body);
              saveCalls.push(body);
              if (failNextSave) {
                failNextSave = false;
                return { ok: false, status: 500, json: async () => ({ detail: 'Lỗi lưu thử' }) };
              }
              const resp = () => ({ ok: true, status: 201, json: async () => ({ id: verSeq++, source: 'manual', content: body.content, created_at: '2026-12-20T10:00:00Z' }) });
              if (delayFirstSave) {
                delayFirstSave = false;
                return new Promise(r => { resolveFirstSave = () => r(resp()); });
              }
              return resp();
            }
            if (url.endsWith('/restore') && m === 'POST') {
              return { ok: true, status: 201, json: async () => ({ id: verSeq++, source: 'restore', content: __DATA__.draftText, created_at: '2026-12-20T11:00:00Z' }) };
            }
            const fPut = /^\\/api\\/findings\\/(\\d+)$/.exec(url);
            if (fPut && m === 'PUT') {
              skipCalls.push({ id: Number(fPut[1]), body: JSON.parse(opts.body) });
              return { ok: true, status: 200, json: async () => ({ id: Number(fPut[1]), status: 'dismissed' }) };
            }
            if (url === `/api/chapters/${__DATA__.ch1.id}/reset_preview`) return { ok: true, status: 200, json: async () => ({ to_undo: [], to_keep: [] }) };
            if (url.startsWith('/api/writing_runs')) return { ok: true, status: 200, json: async () => [] };
            return { ok: true, status: 200, json: async () => [] };
          }
        });

        await h.ctx.renderEditorScreen(h.appRoot, __DATA__.ch1.id);
        await h.flush();

        // 1. Không dirty khi mới mở
        const initialDirty = h.ctx.isEditorDirty();
        const paraCount = h.appRoot.querySelectorAll('#paras .para').length;
        const refineNoteCount = h.appRoot.querySelectorAll('.para-bar').length;
        const saveMarkText = () => h.appRoot.querySelector('.save-t').textContent;

        // 2. Xem đoạn cũ / Trả đoạn cũ / Hoàn tác
        const viewOldBtn = h.appRoot.querySelector('.para-bar');
        viewOldBtn.click();
        const oldBoxShown = h.appRoot.querySelectorAll('.para-old').length === 1;
        const oldBoxText = h.appRoot.querySelector('.para-old').textContent;

        // 2b. Trả đoạn cũ -> tạo lưu manual -> Hoàn tác trả lại đoạn sửa văn -> trả hết báo w_refined_all_back
        saveCalls = [];
        const revertBtn = h.appRoot.querySelectorAll('.para-old button').find(b => b.textContent === 'Trả đoạn cũ');
        revertBtn.click();
        await h.flush(6);
        const revertSaveCount = saveCalls.length;
        const statusAfterRevert = saveMarkText();
        const revertHasOldText = saveCalls[0] && saveCalls[0].content.includes('Đoạn ba cũ trước khi sửa văn.');
        const revertToast = h.toasts.map(t => t.msg).join(' | ');
        const undoRevertBtn = h.toast.querySelectorAll('button').find(b => b.textContent === 'Hoàn tác');
        const hasUndoRevert = Boolean(undoRevertBtn);
        if (undoRevertBtn) {
          undoRevertBtn.click();
          await h.flush(6);
        }
        const undoRevertRestoredNew = h.ctx._editorState.textarea.value.includes('Đoạn ba đã được sửa văn mượt hơn.');

        // 2c. Enter tách đoạn, Backspace nối đoạn, Delete nối đoạn, dán nhiều đoạn tách đúng
        const beforeKeyVal = h.ctx._editorState.textarea.value;
        const firstParaEl = h.appRoot.querySelectorAll('#paras .para-p')[0];
        const origGetSel = h.win.getSelection;
        const origRangeAt = (pos, nodeOverride) => ({
          startContainer: nodeOverride || firstParaEl.firstChild || firstParaEl,
          startOffset: pos,
          endContainer: nodeOverride || firstParaEl.firstChild || firstParaEl,
          endOffset: pos,
          _preEnd: 0,
          cloneRange() { return origRangeAt(this.startOffset, this.startContainer); },
          selectNodeContents() { this._preEnd = 0; },
          setEnd(_n, off) { this._preEnd = off; },
          toString() { return 'x'.repeat(Math.max(0, this._preEnd || 0)); },
          getBoundingClientRect() { return { left: 100, top: 200, right: 260, bottom: 224, width: 160, height: 24 }; },
        });
        h.win.getSelection = () => ({ isCollapsed: true, anchorNode: firstParaEl.firstChild || firstParaEl, rangeCount: 1, getRangeAt: () => origRangeAt(5), toString: () => '', removeAllRanges() {}, addRange() {} });
        firstParaEl.dispatchEvent({ type: 'keydown', key: 'Enter', shiftKey: false });
        const afterEnterCount = h.appRoot.querySelectorAll('#paras .para').length;
        const afterEnterText = h.ctx._editorState.textarea.value;
        let secondParaEl = h.appRoot.querySelectorAll('#paras .para-p')[1];
        const shiftedAfterEnter = Boolean(h.appRoot.querySelector('#paras .para[data-para-index="4"] .pd.block'));
        const hiddenSplitDot = !h.appRoot.querySelector('#paras .pd.observe');
        let caretOffset = -1;
        const createRange = h.doc.createRange;
        h.doc.createRange = () => ({ ...createRange(), setStart(_node, offset) { caretOffset = offset; } });
        h.win.getSelection = () => ({ isCollapsed: true, anchorNode: secondParaEl.firstChild || secondParaEl, rangeCount: 1, getRangeAt: () => origRangeAt(0, secondParaEl.firstChild || secondParaEl), toString: () => '', removeAllRanges() {}, addRange() {} });
        secondParaEl.dispatchEvent({ type: 'keydown', key: 'z', ctrlKey: true });
        const undoCaret = [h.doc.activeElement.getAttribute('data-para-index'), caretOffset];
        const undoText = h.ctx._editorState.textarea.value;
        h.appRoot.querySelectorAll('#paras .para-p')[0].dispatchEvent({ type: 'keydown', key: 'z', ctrlKey: true, shiftKey: true });
        const redoCaret = [h.doc.activeElement.getAttribute('data-para-index'), caretOffset];
        const redoText = h.ctx._editorState.textarea.value;
        h.doc.createRange = createRange;
        secondParaEl = h.appRoot.querySelectorAll('#paras .para-p')[1];
        h.win.getSelection = () => ({ isCollapsed: true, anchorNode: secondParaEl.firstChild || secondParaEl, rangeCount: 1, getRangeAt: () => origRangeAt(0, secondParaEl.firstChild || secondParaEl), toString: () => '', removeAllRanges() {}, addRange() {} });
        secondParaEl.dispatchEvent({ type: 'keydown', key: 'Backspace' });
        const afterBackspaceCount = h.appRoot.querySelectorAll('#paras .para').length;
        const shiftedAfterBackspace = Boolean(h.appRoot.querySelector('#paras .para[data-para-index="3"] .pd.block'));
        // Paste 2 đoạn vào đoạn 1
        const p0After = h.appRoot.querySelectorAll('#paras .para-p')[0];
        h.win.getSelection = () => ({ isCollapsed: true, anchorNode: p0After.firstChild || p0After, rangeCount: 1, getRangeAt: () => origRangeAt(0, p0After.firstChild || p0After), toString: () => '', removeAllRanges() {}, addRange() {} });
        p0After.dispatchEvent({ type: 'paste', clipboardData: { getData: (t) => t === 'text/plain' ? 'Dán một\\n\\nDán hai' : '' } });
        const afterPasteCount = h.appRoot.querySelectorAll('#paras .para').length;
        const shiftedAfterPaste = Boolean(h.appRoot.querySelector('#paras .para[data-para-index="4"] .pd.block'));
        // Delete cuối đoạn 0 nối với đoạn 1
        const p0ForDel = h.appRoot.querySelectorAll('#paras .para-p')[0];
        const p0Len = (p0ForDel.textContent || '').length;
        h.win.getSelection = () => ({ isCollapsed: true, anchorNode: p0ForDel.firstChild || p0ForDel, rangeCount: 1, getRangeAt: () => origRangeAt(p0Len, p0ForDel.firstChild || p0ForDel), toString: () => '', removeAllRanges() {}, addRange() {} });
        p0ForDel.dispatchEvent({ type: 'keydown', key: 'Delete' });
        const afterDeleteCount = h.appRoot.querySelectorAll('#paras .para').length;
        h.win.getSelection = origGetSel;
        // Khôi phục lại chữ gốc để các ca sau sạch
        h.ctx._editorState.textarea.value = beforeKeyVal;
        h.ctx._editorState.textarea.dispatchEvent({ type: 'input' });

        // 3. Tìm và thay (cả Thay 1 lần lẫn Thay hết) + Hoàn tác
        const findBtn = h.appRoot.querySelectorAll('.ed-bar button').find(b => b.textContent.includes('Tìm'));
        findBtn.click();
        const fq = h.appRoot.querySelector('#fq');
        fq.value = 'đều đều';
        fq.dispatchEvent({ type: 'input' });
        const hitSummary = h.appRoot.querySelector('#fhits').textContent;
        const fr = h.appRoot.querySelector('#fr');
        fr.value = 'nhẹ nhàng';
        fr.dispatchEvent({ type: 'input' });
        h.appRoot.querySelectorAll('.findbar button').find(b => b.textContent === 'Thay').click();
        const afterSingleReplaceCount = (h.ctx._editorState.textarea.value.match(/nhẹ nhàng/g) || []).length;
        const undoSingleBtn = h.toast.querySelectorAll('button').find(b => b.textContent === 'Hoàn tác');
        if (undoSingleBtn) undoSingleBtn.click();
        h.appRoot.querySelectorAll('.findbar button').find(b => b.textContent === 'Thay hết').click();
        const afterReplaceHasNew = h.ctx._editorState.textarea.value.includes('nhẹ nhàng');
        const undoReplaceBtn = h.toast.querySelectorAll('button').find(b => b.textContent === 'Hoàn tác');
        if (undoReplaceBtn) undoReplaceBtn.click();
        const afterUndoHasOld = h.ctx._editorState.textarea.value.includes('đều đều');

        // 4. Tự lưu: chưa lưu ở 19,9 giây, lưu tại 20 giây; chữ trở về nguyên bản không lưu.
        h.ctx._editorState.textarea.value = __DATA__.refText;
        h.ctx._editorState.textarea.dispatchEvent({ type: 'input' });
        // Đồng bộ về trạng thái sạch
        saveCalls = [];
        await h.advanceTimers(20050);
        await h.flush();
        saveCalls = [];
        await h.advanceTimers(21000);
        const savesWhenClean = saveCalls.length;

        const ta = h.ctx._editorState.textarea;
        ta.value = __DATA__.refText + ' Thêm 1';
        ta.dispatchEvent({ type: 'input' });
        await h.advanceTimers(19900);
        const savesBefore20s = saveCalls.length;
        await h.advanceTimers(100);
        await h.flush();
        const savesAfter20s = saveCalls.length;
        const statusAfterAutosave = saveMarkText();

        // Gõ rồi xóa về đúng chữ cũ: dù hết 20 giây cũng không tạo bản lưu.
        saveCalls = [];
        ta.value = __DATA__.refText + ' tạm';
        ta.dispatchEvent({ type: 'input' });
        ta.value = __DATA__.refText + ' Thêm 1';
        ta.dispatchEvent({ type: 'input' });
        await h.advanceTimers(20100);
        await h.flush();
        const savesAfterReturnToOriginal = saveCalls.length;

        // Gõ lúc đang lưu -> không chồng lần 2 khi đang chạy, sau khi xong và chờ tự lưu thì lưu nốt
        saveCalls = [];
        delayFirstSave = true;
        ta.value = __DATA__.refText + ' Thêm A';
        ta.dispatchEvent({ type: 'input' });
        const saveBtn = h.appRoot.querySelectorAll('.ed-bar button').find(b => b.textContent === 'Lưu');
        saveBtn.click();
        await h.flush();
        const whileSavingCount = saveCalls.length;
        ta.value = __DATA__.refText + ' Thêm B';
        ta.dispatchEvent({ type: 'input' });
        await h.advanceTimers(20000);
        resolveFirstSave();
        await h.flush(6);
        const savedWithoutRetyping = saveCalls.length;
        await h.advanceTimers(20050);
        await h.flush(6);
        const followupSavedCount = saveCalls.length;
        const statusAfterManualSave = saveMarkText();
        failNextSave = true;
        const savedText = ta.value;
        ta.value += ' Lỗi thử';
        ta.dispatchEvent({ type: 'input' });
        saveBtn.click();
        await h.flush(6);
        const statusAfterFailedSave = saveMarkText();
        ta.value = savedText;
        ta.dispatchEvent({ type: 'input' });

        // 5. Thanh nổi 2 nút & Danh sách tránh: thêm, Hoàn tác thêm (DELETE), gỡ + Hoàn tác gỡ (POST), đủ 12 cặp khóa nút kèm lý do
        const firstP = h.appRoot.querySelector('p.para-p');
        h.selectionState.isCollapsed = false;
        h.selectionState.text = 'gõ cửa nhẹ';
        h.selectionState.anchorNode = firstP.firstChild || firstP;
        h.doc.dispatchEvent({ type: 'selectionchange' });
        const floatBtnLabels = h.floatbar.querySelectorAll('button').map(b => b.textContent.trim());
        h.floatbar.querySelectorAll('button')[0].click();
        await h.flush();
        const saveAvoidBtn = h.appRoot.querySelectorAll('.side-ctx-body button').find(b => b.textContent === 'Lưu vào sách');
        saveAvoidBtn.click();
        await h.flush();
        const postCountAfterAdd = avoidPostCalls;
        const lockedAt12Btn = h.appRoot.querySelectorAll('.side-ctx-body button').find(b => b.textContent === 'Lưu vào sách');
        const lockedAt12 = lockedAt12Btn && lockedAt12Btn.getAttribute('aria-disabled') === 'true';
        const lockedWhy12 = h.appRoot.querySelector('.side-ctx-body .locked-why') ? h.appRoot.querySelector('.side-ctx-body .locked-why').textContent : '';
        // Hoàn tác sau khi thêm cặp -> gọi DELETE
        const undoAddAvoidBtn = h.toast.querySelectorAll('button').find(b => b.textContent === 'Hoàn tác');
        if (undoAddAvoidBtn) { undoAddAvoidBtn.click(); await h.flush(4); }
        const undoAddDelCalls = avoidDelCalls;
        // Gỡ 1 cặp -> Hoàn tác gỡ -> gọi POST lại
        const removePairBtn = h.appRoot.querySelectorAll('.side-ctx-body button').find(b => b.textContent === 'Gỡ');
        if (removePairBtn) { removePairBtn.click(); await h.flush(4); }
        const undoRmAvoidBtn = h.toast.querySelectorAll('button').find(b => b.textContent === 'Hoàn tác');
        if (undoRmAvoidBtn) { undoRmAvoidBtn.click(); await h.flush(4); }
        const postAfterUndoRemove = avoidPostCalls;

        // 6. Chấm phát hiện: đoạn sửa chưa lưu -> mất chấm; Bỏ qua chỗ này -> PUT dismissed
        const issueDot = h.appRoot.querySelector('.pd.observe');
        const hasIssueDot = Boolean(issueDot);
        const origBeforeDirtyDot = ta.value;
        const p0Edit = h.appRoot.querySelector('#paras p.para-p[data-para-index="0"]');
        p0Edit.textContent = 'Đã sửa đoạn một!';
        p0Edit.dispatchEvent({ type: 'input' });
        const dotHiddenWhenDirty = !h.appRoot.querySelector('#paras .para[data-para-index="0"] .pd.observe');
        fq.dispatchEvent({ type: 'input' }); // Vẽ lại tờ giấy mà không bỏ trạng thái chưa lưu.
        const dotHiddenAfterRender = !h.appRoot.querySelector('#paras .para[data-para-index="0"] .pd.observe');
        ta.value = origBeforeDirtyDot;
        ta.dispatchEvent({ type: 'input' });
        const issueDot2 = h.appRoot.querySelector('.pd.observe');
        const groupLabels = Object.fromEntries(__DATA__.ch1Findings.map(f => [f.id, h.ctx._resolveFindingGroup(f).label]));
        const issueDotTitle = issueDot2.title;
        const dotCount = h.appRoot.querySelectorAll('#paras .pd').length;
        if (issueDot2) issueDot2.click();
        await h.flush();
        const issueCard = h.appRoot.querySelector('.issue-card').textContent;
        const otherRows = h.appRoot.querySelectorAll('.srow-h');
        const wholeChapterRow = otherRows.find(r => r.textContent.includes(groupLabels[__DATA__.f3Id]));
        // Cột bên ẩn .srow-x, tên nhóm phải nằm trong phần luôn hiện.
        const wholeChapterRowText = wholeChapterRow?.querySelector('.srow-t')?.textContent || '';
        const otherFindingRow = otherRows.find(r => r.textContent.includes(groupLabels[__DATA__.f2Id]));
        const otherFindingRowText = otherFindingRow?.querySelector('.srow-t')?.textContent || '';
        if (wholeChapterRow) wholeChapterRow.click();
        const wholeChapterHasGo = h.appRoot.querySelectorAll('.issue-card button').some(b => b.textContent.includes('Đến đoạn'));
        if (issueDot2) h.appRoot.querySelector('.pd.observe').click();
        const skipBtn = h.appRoot.querySelectorAll('.side-ctx-body button').find(b => b.textContent === 'Bỏ qua chỗ này');
        if (skipBtn) skipBtn.click();
        await h.flush();

        // 7. Menu ⋯: kiểm đủ nhãn phiên bản 5 nguồn, khôi phục sạch vs dirty & ghi chú 28 chương giữa
        const moreBtn = h.appRoot.querySelectorAll('button').find(b => b.getAttribute('aria-label') === 'Thêm việc với chương');
        moreBtn.click();
        await h.flush();
        const verItem = h.menu.querySelectorAll('button').find(b => b.textContent.includes('Phiên bản của chương'));
        verItem.click();
        await h.flush(6);
        const verDrawerTxt = h.drawer.textContent;
        const hasAll5Src = ['Bạn viết tay', 'AI viết', 'Sửa văn', 'Vá từng chỗ', 'Khôi phục bản'].every(s => verDrawerTxt.includes(s));
        // Bấm khôi phục bản cũ khi SẠCH
        const restoreBtn1 = h.drawer.querySelectorAll('button').find(b => b.textContent.includes('Khôi phục bản này'));
        let cleanRestoreDlg = '';
        let middleRestoreToast = '';
        if (restoreBtn1) {
          restoreBtn1.click();
          await h.flush();
          cleanRestoreDlg = h.dialog.textContent;
          const okBtn = h.dialog.querySelectorAll('button').find(b => b.textContent.includes('Khôi phục'));
          if (okBtn) okBtn.click();
          await h.flush(6);
          middleRestoreToast = h.toasts.map(t => t.msg).join(' | ');
        }
        // Bấm khôi phục khi CÓ CHỮ CHƯA LƯU
        ta.value = ta.value + ' nháp bẩn';
        ta.dispatchEvent({ type: 'input' });
        let dirtyRestoreDlg = '';
        const restoreBtn2 = h.drawer.querySelectorAll('button').find(b => b.textContent.includes('Khôi phục bản này'));
        if (restoreBtn2) {
          restoreBtn2.click();
          await h.flush();
          dirtyRestoreDlg = h.dialog.textContent;
          h.ctx._uiCloseDialog(false, true);
        }

        // Kiểm ghi chú 28: khôi phục phiên bản ở chương giữa hiện cả hai câu (w_ver_restored + w_middle_notice)
        h.ctx._uiCloseDrawer(false);
        ch1MiddleMode = true;
        h.toasts.length = 0;
        await h.ctx.renderEditorScreen(h.appRoot, __DATA__.ch1.id);
        await h.flush(6);
        const midMoreBtn = h.appRoot.querySelectorAll('button').find(b => b.getAttribute('aria-label') === 'Thêm việc với chương');
        midMoreBtn.click();
        await h.flush();
        const midVerItem = h.menu.querySelectorAll('button').find(b => b.textContent.includes('Phiên bản của chương'));
        midVerItem.click();
        await h.flush(8);
        const midVerRow = h.drawer.querySelectorAll('.ver-row').find(r => r.textContent.includes('Bạn viết tay'));
        if (midVerRow) { midVerRow.click(); await h.flush(6); }
        const midRestoreBtn = h.drawer.querySelectorAll('button').find(b => b.textContent.includes('Khôi phục bản này'));
        middleRestoreToast = 'MID_BTN=' + Boolean(midRestoreBtn) + '; ';
        if (midRestoreBtn) {
          midRestoreBtn.click();
          await h.flush(4);
          const midOkBtn = h.dialog.querySelectorAll('button').find(b => b.textContent.includes('Khôi phục'));
          if (midOkBtn) midOkBtn.click();
          await h.flush(8);
          middleRestoreToast += h.toasts.map(t => t.msg).join(' | ');
        }
        ch1MiddleMode = false;
        h.ctx._uiCloseDrawer(false);
        await h.ctx.renderEditorScreen(h.appRoot, __DATA__.ch1.id);
        await h.flush(6);

        // Đóng drawer rồi thử hộp Viết lại chương 1 (chương 2 đang chờ duyệt dàn ý -> hiện run_rewrite_next_outline)
        const moreBtn2 = h.appRoot.querySelectorAll('button').find(b => b.classList.contains('ask-ai'));
        moreBtn2.click();
        await h.flush();
        const rwItem = h.menu.querySelectorAll('button').find(b => b.textContent.includes('Viết lại chương này…'));
        rwItem.click();
        await h.flush(6);
        const rwDlgTxt = h.dialog.textContent;
        h.ctx._uiCloseDialog(false, true);

        // Kiểm book.js hộp Viết lại chương 1 cũng có câu run_rewrite_next_outline
        await h.ctx._openRewriteChapterDialog(h.appRoot, __DATA__.book.id, { id: __DATA__.ch1.id, number: 1, title: __DATA__.ch1.title });
        await h.flush(6);
        const bookRwDlgTxt = h.dialog.textContent;
        h.ctx._uiCloseDialog(false, true);

        // Kiểm khi chương 2 KHÔNG chờ duyệt dàn ý -> cả editor & book đều KHÔNG có câu run_rewrite_next_outline
        const origCh2Status = __DATA__.overview.chapters.find(c => c.id === __DATA__.ch2.id);
        const savedLabel = origCh2Status ? origCh2Status.status_label : null;
        const savedRunObj = origCh2Status ? origCh2Status.writing_run : null;
        if (origCh2Status) {
          origCh2Status.status_label = 'done';
          if (origCh2Status.writing_run) origCh2Status.writing_run = { ...origCh2Status.writing_run, status: 'done' };
        }
        await h.ctx._openRewriteChapterDialog(h.appRoot, __DATA__.book.id, { id: __DATA__.ch1.id, number: 1, title: __DATA__.ch1.title });
        await h.flush(6);
        const bookRwDlgNoWarn = h.dialog.textContent;
        h.ctx._uiCloseDialog(false, true);
        if (origCh2Status) {
          origCh2Status.status_label = savedLabel;
          origCh2Status.writing_run = savedRunObj;
        }

        // Kiểm data-info hợp lệ trên editor
        const edInfos = h.appRoot.querySelectorAll('[data-info]').map(el => el.getAttribute('data-info'));
        const invalidInfos = edInfos.filter(k => !h.ctx.UI_TEXT.info[k]);

        // Quét chữ hiện trên màn (xét cả hidden lẫn .hidden) không lộ C-<id>, mã source hay tên trường
        const visTxt = h.visibleText(h.appRoot);
        const leakedCId = /\\bC-\\d+\\b/.test(visTxt);
        const leakedRawCode = /\\b(ai_draft|ai_refine|ai_patch|start_offset|day_offset|story_day_start)\\b/.test(visTxt);

        console.log(JSON.stringify({
          initialDirty, paraCount, refineNoteCount, oldBoxShown, oldBoxText,
          revertSaveCount, revertHasOldText, revertToast, hasUndoRevert, undoRevertRestoredNew,
          afterEnterCount, afterBackspaceCount, afterPasteCount, afterDeleteCount,
          hitSummary, afterSingleReplaceCount, afterReplaceHasNew, afterUndoHasOld,
          savesWhenClean, savesAfter20s, whileSavingCount, followupSavedCount,
          savesBefore20s, savesAfterReturnToOriginal, savedWithoutRetyping,
          statusAfterRevert, statusAfterAutosave, statusAfterManualSave,
          statusAfterFailedSave,
          afterEnterText, undoCaret, undoText, redoCaret, redoText,
          shiftedAfterEnter, hiddenSplitDot, shiftedAfterBackspace, shiftedAfterPaste,
          dotHiddenAfterRender, dotCount, issueDotTitle, issueCard, groupLabels,
          wholeChapterRowText, wholeChapterHasGo, otherFindingRowText,
          floatBtnLabels, postCountAfterAdd, lockedAt12, lockedWhy12, undoAddDelCalls, postAfterUndoRemove,
          hasIssueDot, dotHiddenWhenDirty, skipCalls, hasAll5Src,
          cleanRestoreDlg, dirtyRestoreDlg, middleRestoreToast,
          rwDlgTxt, bookRwDlgTxt, bookRwDlgNoWarn,
          invalidInfos, leakedCId, leakedRawCode,
        }));
        """,
        data,
    )
    assert out["initialDirty"] is False
    assert out["paraCount"] == 4
    assert out["refineNoteCount"] == 1
    assert out["oldBoxShown"] is True
    assert "Đoạn ba cũ trước khi sửa văn." in out["oldBoxText"]
    assert out["revertSaveCount"] == 1
    assert out["revertHasOldText"] is True
    assert "Đã trả lại mọi đoạn." in out["revertToast"]
    assert out["hasUndoRevert"] is True
    assert out["undoRevertRestoredNew"] is True
    assert out["afterEnterCount"] == 5
    expected_enter = data["refText"][:5] + "\n\n" + data["refText"][5:]
    assert out["afterEnterText"] == expected_enter
    assert out["undoText"] == data["refText"]
    assert out["undoCaret"] == ["0", 5]
    assert out["redoText"] == expected_enter
    assert out["redoCaret"] == ["1", 0]
    assert out["shiftedAfterEnter"] is True
    assert out["hiddenSplitDot"] is True
    assert out["shiftedAfterBackspace"] is True
    assert out["shiftedAfterPaste"] is True
    assert out["afterBackspaceCount"] == 4
    assert out["afterPasteCount"] == 5
    assert out["afterDeleteCount"] == 4
    assert "1 trong 2 chỗ" in out["hitSummary"]
    assert out["afterSingleReplaceCount"] == 1
    assert out["afterReplaceHasNew"] is True
    assert out["afterUndoHasOld"] is True
    assert out["savesWhenClean"] == 0
    assert out["savesAfter20s"] == 1
    assert out["savesBefore20s"] == 0
    assert out["savesAfterReturnToOriginal"] == 0
    assert out["whileSavingCount"] == 1
    assert out["savedWithoutRetyping"] == 2
    assert out["followupSavedCount"] == 2
    for key in ("statusAfterRevert", "statusAfterAutosave", "statusAfterManualSave"):
        assert "Đã lưu lúc" in out[key]
    assert "Chưa lưu được" in out["statusAfterFailedSave"]
    assert out["floatBtnLabels"] == ["Thêm vào danh sách tránh", "Chép"]
    assert out["postCountAfterAdd"] == 1
    assert out["lockedAt12"] is True
    assert "12 cặp" in out["lockedWhy12"]
    assert out["undoAddDelCalls"] == 1
    assert out["postAfterUndoRemove"] == 2
    assert out["hasIssueDot"] is True
    assert out["dotHiddenWhenDirty"] is True
    assert out["dotHiddenAfterRender"] is True
    assert out["dotCount"] == 2
    group1 = out["groupLabels"][str(data["f1Id"])]
    group2 = out["groupLabels"][str(data["f2Id"])]
    group3 = out["groupLabels"][str(data["f3Id"])]
    assert group1 in out["issueDotTitle"]
    assert group1 in out["issueCard"]
    assert out["issueCard"].count("Mở đầu nên sinh động hơn.") == 1
    assert group2 in out["otherFindingRowText"]
    assert group3 in out["wholeChapterRowText"]
    assert "Đoạn" not in out["wholeChapterRowText"]
    assert out["wholeChapterHasGo"] is False
    assert out["skipCalls"] == [{"id": data["f1Id"], "body": {"status": "dismissed"}}]
    assert out["hasAll5Src"] is True
    assert "Bản này thành bản đang dùng" in out["cleanRestoreDlg"]
    assert "chưa lưu" in out["dirtyRestoreDlg"]
    assert "Đã khôi phục bản lúc" in out["middleRestoreToast"]
    assert "không phải chương mới nhất" in out["middleRestoreToast"]
    assert "Dàn ý chương 2 đang chờ bạn duyệt." in out["rwDlgTxt"]
    assert "Dàn ý chương 2 đang chờ bạn duyệt." in out["bookRwDlgTxt"]
    assert "Dàn ý chương 2 đang chờ bạn duyệt." not in out["bookRwDlgNoWarn"]
    assert out["invalidInfos"] == []
    assert out["leakedCId"] is False
    assert out["leakedRawCode"] is False


def test_x2_outline_review_and_reader(tmp_path: Path) -> None:
    """X2: Duyệt dàn ý (câu hỏi, quy đổi ngày, sửa cảnh, 5 đề xuất, lập lại 2 lệnh) & Trang đọc (3 khóa, khóa chương sau, Ai đang nói, sửa người nói)."""
    data = _seed_server_data(tmp_path)
    out = _run_node(
        """
        const apiCalls = [];
        const h = createHarness({
          initialStorage: {
            novelapp_reader_line_height: 'bogus_val',
            novelapp_reader_width: 'weird_val',
            novelapp_reader_font_size: '99',
          },
          onFetch: async (url, opts = {}) => {
            const m = (opts.method || 'GET').toUpperCase();
            apiCalls.push({ m, url });
            if (url === `/api/chapters/${__DATA__.ch2.id}`) return { ok: true, status: 200, json: async () => __DATA__.ch2 };
            if (url === `/api/chapters/${__DATA__.ch2.id}/writing_runs`) return { ok: true, status: 200, json: async () => __DATA__.ch2Runs };
            if (url === `/api/writing_steps?chapter_id=${__DATA__.ch2.id}`) return { ok: true, status: 200, json: async () => __DATA__.ch2Steps };
            if (url.startsWith('/api/writing_steps/')) return { ok: true, status: 200, json: async () => __DATA__.ch2StepDetail };
            if (url === `/api/books/${__DATA__.book.id}`) return { ok: true, status: 200, json: async () => __DATA__.book };
            if (url === `/api/books/${__DATA__.book.id}/characters`) return { ok: true, status: 200, json: async () => __DATA__.characters };
            if (url === `/api/books/${__DATA__.book.id}/plot_threads`) return { ok: true, status: 200, json: async () => __DATA__.threads };
            if (url === `/api/books/${__DATA__.book.id}/address_terms`) return { ok: true, status: 200, json: async () => [] };
            if (url === `/api/books/${__DATA__.book.id}/setting_profile`) return { ok: true, status: 200, json: async () => ({}) };
            if (url === `/api/books/${__DATA__.book.id}/foreshadows`) return { ok: true, status: 200, json: async () => [] };
            if (url === `/api/books/${__DATA__.book.id}/story_facts`) return { ok: true, status: 200, json: async () => __DATA__.facts };
            if (url.includes('/address_suggestions')) return { ok: true, status: 200, json: async () => ({ suggestions: [] }) };
            if (url.endsWith('/stop') && m === 'POST') return { ok: true, status: 200, json: async () => ({ id: __DATA__.ch2Runs[0].id, status: 'error' }) };
            if (url === '/api/writing_runs' && m === 'POST') return { ok: true, status: 200, json: async () => ({ id: 999, chapter_id: __DATA__.ch2.id, status: 'awaiting_outline_approval' }) };
            // Trang đọc
            if (url === `/api/chapters/${__DATA__.ch1.id}`) return { ok: true, status: 200, json: async () => __DATA__.ch1 };
            if (url === `/api/books/${__DATA__.book.id}/chapters`) return { ok: true, status: 200, json: async () => __DATA__.chapters };
            if (url === `/api/books/${__DATA__.book.id}/overview`) return { ok: true, status: 200, json: async () => __DATA__.overview };
            if (url === `/api/chapters/${__DATA__.ch1.id}/text_parts`) return { ok: true, status: 200, json: async () => __DATA__.ch1TextParts };
            if (url === `/api/chapter_versions/${__DATA__.v2Id}/dialogue_speakers`) return { ok: true, status: 200, json: async () => __DATA__.ch1Speakers };
            if (url.includes('/dialogue_speakers/') && m === 'PUT') return { ok: true, status: 200, json: async () => ({ dialogue_index: 1, character_id: __DATA__.toanId, source: 'manual' }) };
            return { ok: true, status: 200, json: async () => [] };
          }
        });

        // --- A. Duyệt dàn ý (chương 2 chưa có story_day_start) ---
        const olBox = h.doc.createElement('div');
        h.appRoot.appendChild(olBox);
        await h.ctx.renderOutlineReview(olBox, __DATA__.ch2.id, null);
        await h.flush(6);
        olBox.querySelector('#ol-notes-toggle').click();
        olBox.querySelectorAll('button').filter(b => b.textContent.startsWith('Xem chi tiết cảnh')).forEach(b => b.click());
        const olTxt = olBox.textContent;
        const olCrumbs = olBox.querySelector('.crumbs').textContent;
        const hasCoreQuestions =
          olTxt.includes('Chương này cần đi tới đâu?') &&
          olTxt.includes('Chương kết ở đâu?');
        const has5Props =
          olTxt.includes('Người mới:') &&
          olTxt.includes('Tuyến mới:') &&
          olTxt.includes('Chi tiết cần nhớ:') &&
          olTxt.includes('Sự thật mới:') &&
          olTxt.includes('Đóng hồi sau chương này');
        const olInfos = olBox.querySelectorAll('[data-info]').map(el => el.getAttribute('data-info'));
        const invalidOlInfos = olInfos.filter(k => !h.ctx.UI_TEXT.info[k]);
        const olVisTxt = h.visibleText(olBox);
        const olLeakCId = /\\bC-\\d+\\b/.test(olVisTxt);
        const olLeakRaw = /\\b(ai_draft|ai_refine|ai_patch|start_offset|day_offset|story_day_start)\\b/.test(olVisTxt);
        const hasIssuesSection = olBox.querySelectorAll('.ol-notes').length >= 1;
        const hasJumpBtn = olBox.querySelectorAll('.ol-notes-list button').length >= 1;
        const hasKnownPov = olTxt.includes('Điểm nhìn: Thành');
        const hasKnownCast = olTxt.includes('Có mặt: Thành');
        const issueSection = olBox.querySelector('.ol-notes');
        const hasKnownGateName = issueSection.textContent.includes('Cảnh 1, nhịp 1 cần kiểm tra Thành');
        const anchorText = olBox.querySelectorAll('dd').map(el => el.textContent);
        const hasNamedAnchor = anchorText.some(s => s.includes('Mật thư trên bến'));
        const anchorLeaksId = anchorText.some(s => /\\bT-\\d+\\b/.test(s));
        const beatIssueRows = issueSection.querySelectorAll('li');
        const revealIssue = beatIssueRows.find(el => el.textContent.includes('Cảnh 1, nhịp 2 chưa có kết quả.'));
        const threadIssue = beatIssueRows.find(el => el.textContent.includes('Cảnh 2, nhịp 1 chưa có kết quả.'));
        const hasNamedReveal = Boolean(revealIssue && revealIssue.textContent.includes('Nhịp này làm lộ sự thật "Người gửi thư", nên cần ghi kết quả.'));
        const revealTitle = revealIssue && revealIssue.querySelector('p').textContent;
        const threadTitle = threadIssue && threadIssue.querySelector('p').textContent;
        const threadHasFalseReveal = Boolean(threadIssue && threadIssue.textContent.includes('làm lộ sự thật'));

        // Sửa cảnh tại chỗ (không có story_day_start -> nhãn 'tính từ đầu chương')
        olBox.querySelector('[data-ol-edit-scene="0"]').click();
        const dayLabelNoStart = olBox.textContent.includes('tính từ đầu chương');
        const formHasQuestion = olBox.textContent.includes('Cảnh này để làm gì?');
        // Điền kết quả bắt buộc trước khi lưu, vẫn giữ lỗi cửa kiểm để thử hộp duyệt.
        olBox.querySelector('#outline-beat-outcome-0-1').value = 'Thành biết người gửi thư.';
        olBox.querySelectorAll('button').find(b => b.textContent === 'Lưu cảnh').click();
        await h.flush();
        olBox.querySelector('[data-ol-edit-scene="1"]').click();
        olBox.querySelector('#outline-beat-outcome-1-0').value = 'Toàn tìm thấy bức thư.';
        olBox.querySelectorAll('button').find(b => b.textContent === 'Lưu cảnh').click();
        await h.flush();

        // Quy đổi ngày khi CÓ story_day_start = 10
        const ch2WithStart = { ...__DATA__.ch2, story_day_start: 10 };
        const olBox2 = h.doc.createElement('div');
        h.appRoot.appendChild(olBox2);
        const origFetch = h.win.fetch;
        h.win.fetch = async (u, o) => {
          if (u === `/api/chapters/${__DATA__.ch2.id}`) {
            return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => ch2WithStart, text: async () => JSON.stringify(ch2WithStart) };
          }
          return origFetch(u, o);
        };
        await h.ctx.renderOutlineReview(olBox2, __DATA__.ch2.id, null);
        await h.flush(6);
        olBox2.querySelector('[data-ol-edit-scene="0"]').click();
        const dayInputStart = olBox2.querySelector('#outline-scene-day-0');
        const dayLabelWithStart = olBox2.textContent.includes('Ngày của truyện') || !olBox2.textContent.includes('tính từ đầu chương');
        const displayedDayWithStart = dayInputStart ? Number(dayInputStart.value) : null;
        if (dayInputStart) { dayInputStart.value = String(displayedDayWithStart + 3); }
        olBox2.querySelector('#outline-beat-outcome-0-1').value = 'Thành biết người gửi thư.';
        olBox2.querySelectorAll('button').find(b => b.textContent === 'Lưu cảnh').click();
        await h.flush();
        olBox2.querySelector('[data-ol-edit-scene="0"]').click();
        const displayedDayAfterSave = Number((olBox2.querySelector('#outline-scene-day-0') || {}).value);
        h.win.fetch = origFetch;
        olBox2.remove();

        // Bấm Duyệt và viết khi còn chỗ ưu tiên sửa -> hỏi lại (ol_approve_with_issues)
        const approveBtn = olBox.querySelectorAll('button').find(b => b.textContent.includes('Duyệt và viết'));
        let approveIssuesDlg = '';
        if (approveBtn) {
          approveBtn.click();
          await h.flush(4);
          approveIssuesDlg = h.dialog.textContent;
          h.ctx._uiCloseDialog(false, true);
        }

        // Lập lại dàn ý: gọi /stop rồi POST /api/writing_runs
        apiCalls.length = 0;
        olBox.querySelector('#ol-ask-ai').click();
        h.menu.querySelectorAll('button').find(b => b.textContent.startsWith('Lập lại dàn ý…')).click();
        await h.flush();
        const redoDir = h.dialog.querySelector('#ol-redo-direction');
        redoDir.value = 'Định hướng lập lại mới';
        h.dialog.querySelectorAll('button').find(b => b.textContent === 'Lập lại dàn ý').click();
        await h.flush(6);
        const stopIdx = apiCalls.findIndex(c => c.m === 'POST' && c.url.endsWith('/stop'));
        const createIdx = apiCalls.findIndex(c => c.m === 'POST' && c.url === '/api/writing_runs');

        // Kiểm chỗ mở thứ 3 của run_rewrite_next_outline (outline_review.js trên chương 1 đã có chữ)
        const olRwBox = h.doc.createElement('div');
        h.appRoot.appendChild(olRwBox);
        const origFetchForRw = h.win.fetch;
        h.win.fetch = async (u, o) => {
          if (u === `/api/chapters/${__DATA__.ch1.id}/writing_runs`) {
            return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => [], text: async () => '[]' };
          }
          if (u === `/api/chapters/${__DATA__.ch1.id}/reset_preview`) {
            return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => ({ to_undo: [], to_keep: [] }), text: async () => '{}' };
          }
          return origFetchForRw(u, o);
        };
        await h.ctx.renderOutlineReview(olRwBox, __DATA__.ch1.id, null);
        await h.flush(6);
        const olDirInput = olRwBox.querySelector('textarea, input');
        if (olDirInput) { olDirInput.value = 'Viết lại chương 1'; olDirInput.dispatchEvent({ type: 'input' }); }
        const olSubmit = olRwBox.querySelectorAll('button').find(b => b.textContent.includes('Lập dàn ý') || b.textContent.includes('Viết lại'));
        let olRwDlgWithWarn = '';
        if (olSubmit) {
          olSubmit.click();
          await h.flush(6);
          olRwDlgWithWarn = h.dialog.textContent;
          h.ctx._uiCloseDialog(false, true);
        }
        const ovCh2 = (__DATA__.overview.chapters || []).find(c => c.id === __DATA__.ch2.id);
        const savedOvLabel = ovCh2 ? ovCh2.status_label : null;
        const savedOvRun = ovCh2 ? ovCh2.writing_run : null;
        if (ovCh2) {
          ovCh2.status_label = 'done';
          if (ovCh2.writing_run) ovCh2.writing_run = { ...ovCh2.writing_run, status: 'done' };
        }
        let olRwDlgNoWarn = '';
        if (olSubmit) {
          olSubmit.click();
          await h.flush(6);
          olRwDlgNoWarn = h.dialog.textContent;
          h.ctx._uiCloseDialog(false, true);
        }
        if (ovCh2) {
          ovCh2.status_label = savedOvLabel;
          ovCh2.writing_run = savedOvRun;
        }
        h.win.fetch = origFetchForRw;
        olRwBox.remove();

        // Ctrl+F tại màn duyệt dàn ý phải để trình duyệt xử lý.
        const origFetchForEdit = h.win.fetch;
        h.win.fetch = async (u, o) => {
          if (u === `/api/chapters/${__DATA__.ch2.id}/chapter_context`) {
            return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => __DATA__.ch2Context, text: async () => JSON.stringify(__DATA__.ch2Context) };
          }
          if (u === '/api/writing_runs') {
            return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => __DATA__.ch2Runs, text: async () => JSON.stringify(__DATA__.ch2Runs) };
          }
          return origFetchForEdit(u, o);
        };
        await h.ctx.renderEditorScreen(h.appRoot, __DATA__.ch2.id);
        await h.flush(6);
        const outlineInEditor = h.appRoot.querySelector('.outline-screen');
        const editorShell = h.appRoot.querySelector('.w-screen');
        const outlineIsShowing = Boolean(
          outlineInEditor && !outlineInEditor.hidden && !outlineInEditor.classList.contains('hidden') &&
          editorShell && editorShell.hidden && editorShell.classList.contains('hidden')
        );
        let outlineFindPrevented = false;
        h.win.dispatchEvent({type: 'keydown', key: 'f', ctrlKey: true, preventDefault: () => { outlineFindPrevented = true; }});
        h.win.fetch = origFetchForEdit;

        // --- B. Trang đọc ---
        // Giá trị lạ phải về mặc định
        const defaultSize = h.ctx.getReaderFontSize();
        const defaultLh = h.ctx._getReaderLineHeight();
        const defaultW = h.ctx._getReaderWidth();
        h.ctx.setReaderFontSize(22);
        h.ctx._setReaderLineHeight('loose');
        h.ctx._setReaderWidth('wide');
        const storedSize = h.storage.get('novelapp_reader_font_size');
        const storedLh = h.storage.get('novelapp_reader_line_height');
        const storedW = h.storage.get('novelapp_reader_width');

        await h.ctx.renderReaderScreen(h.appRoot, __DATA__.ch1.id);
        await h.flush(6);
        const rdTxt = h.appRoot.textContent;
        const rdVisTxt = h.visibleText(h.appRoot);
        const rdInfos = h.appRoot.querySelectorAll('[data-info]').map(el => el.getAttribute('data-info'));
        const invalidRdInfos = rdInfos.filter(k => !h.ctx.UI_TEXT.info[k]);
        const rdLeakCId = /\\bC-\\d+\\b/.test(rdVisTxt);
        const rdLeakRaw = /\\b(ai_draft|ai_refine|ai_patch|start_offset|day_offset|story_day_start)\\b/.test(rdVisTxt);
        const nextLocked = h.appRoot.querySelector('.rd-next-locked button');
        const nextLockedOk = nextLocked && nextLocked.getAttribute('aria-disabled') === 'true' && rdTxt.includes('Chương 2 chưa có chữ.');

        h.appRoot.querySelector('.aa-btn').click();
        const plainBtn = h.body.querySelectorAll('button').find(b => b.textContent === 'Chữ trơn');
        plainBtn.click();
        await h.flush();
        const marginSw = h.body.querySelectorAll('[role="switch"]').find(b => b.textContent.includes('Tên bên lề'));
        const colorSw = h.body.querySelectorAll('[role="switch"]').find(b => b.textContent.includes('Màu lời thoại'));
        const plainMarginEnabled = marginSw.getAttribute('aria-disabled') !== 'true';
        const plainColorLocked = colorSw.getAttribute('aria-disabled') === 'true';
        if (marginSw.getAttribute('aria-checked') === 'true') marginSw.click();
        const marginOff = marginSw.getAttribute('aria-checked') === 'false';
        marginSw.click();
        await h.flush();
        const marginOn = marginSw.getAttribute('aria-checked') === 'true';
        const plainShowsNames = Boolean(h.appRoot.querySelector('.names-on .mg-who'));
        h.body.querySelectorAll('button').find(b => b.textContent === 'Sinh động').click();
        await h.flush();

        // Bấm Ai đang nói làm mờ lời người khác; bấm lại thì bỏ mờ
        const whoChips = h.appRoot.querySelectorAll('.who-row button');
        const whoCount = whoChips.length;
        if (whoChips[0]) whoChips[0].click();
        const dimmedCount = h.appRoot.querySelectorAll('.reader-dialogue.is-dimmed').length;
        const whoChips2 = h.appRoot.querySelectorAll('.who-row button');
        if (whoChips2[0]) whoChips2[0].click();
        const dimmedAfterSecondClick = h.appRoot.querySelectorAll('.reader-dialogue.is-dimmed').length;

        // Sửa người nói câu thoại đầu tiên
        apiCalls.length = 0;
        const firstSay = h.appRoot.querySelector('.reader-dialogue[data-dialogue-index="1"]');
        if (firstSay) firstSay.click();
        await h.flush();
        const pop = h.doc.querySelector('.reader-speaker-popover');
        const toanBtn = pop ? pop.querySelectorAll('button').find(b => b.textContent.includes('Toàn')) : null;
        if (toanBtn) toanBtn.click();
        await h.flush(6);
        const putSpCall = apiCalls.find(c => c.m === 'PUT' && c.url.includes('/dialogue_speakers/1'));
        const updatedSpeakerAttr = h.appRoot.querySelector('.reader-dialogue[data-dialogue-index="1"]').getAttribute('data-speaker-id');

        console.log(JSON.stringify({
          olCrumbs, hasCoreQuestions, has5Props, invalidOlInfos, olLeakCId, olLeakRaw,
          hasIssuesSection, hasJumpBtn, formHasQuestion,
          hasKnownPov, hasKnownCast, hasKnownGateName, hasNamedAnchor, anchorLeaksId,
          hasNamedReveal, revealTitle, threadTitle, threadHasFalseReveal,
          outlineIsShowing, outlineFindPrevented, plainMarginEnabled, plainColorLocked,
          marginOff, marginOn, plainShowsNames,
          dayLabelNoStart, dayLabelWithStart, displayedDayWithStart, displayedDayAfterSave,
          approveIssuesDlg,
          olRwDlgWithWarn, olRwDlgNoWarn,
          stopBeforeCreate: stopIdx >= 0 && createIdx > stopIdx,
          defaultSize, defaultLh, defaultW, storedSize, storedLh, storedW,
          invalidRdInfos, rdLeakCId, rdLeakRaw,
          nextLockedOk, whoCount, dimmedCount, dimmedAfterSecondClick,
          putSpOk: Boolean(putSpCall), updatedSpeakerAttr: Number(updatedSpeakerAttr),
        }));
        """,
        data,
    )
    assert out["hasCoreQuestions"] is True
    assert out["has5Props"] is True
    assert out["invalidOlInfos"] == []
    assert out["olLeakCId"] is False
    assert out["olLeakRaw"] is False
    assert out["hasIssuesSection"] is True
    assert out["hasJumpBtn"] is True
    assert out["hasKnownPov"] is True
    assert out["hasKnownCast"] is True
    assert out["hasKnownGateName"] is True
    assert out["hasNamedAnchor"] is True
    assert out["anchorLeaksId"] is False
    assert out["hasNamedReveal"] is True
    assert out["revealTitle"] == 'Cảnh 1, nhịp 2 chưa có kết quả. Nhịp này làm lộ sự thật "Người gửi thư", nên cần ghi kết quả.'
    assert out["threadTitle"] == "Cảnh 2, nhịp 1 chưa có kết quả."
    assert out["threadHasFalseReveal"] is False
    assert out["outlineIsShowing"] is True
    assert out["outlineFindPrevented"] is False
    assert out["plainMarginEnabled"] is True
    assert out["plainColorLocked"] is True
    assert out["marginOff"] is True
    assert out["marginOn"] is True
    assert out["plainShowsNames"] is True
    assert out["formHasQuestion"] is True
    assert out["dayLabelNoStart"] is True
    assert "Hồi 1" in out["olCrumbs"]
    assert out["dayLabelWithStart"] is True
    assert out["displayedDayWithStart"] == 10
    assert out["displayedDayAfterSave"] == 13
    assert "Dàn ý còn chỗ chưa sửa" in out["approveIssuesDlg"]
    assert "Dàn ý chương 2 đang chờ bạn duyệt." in out["olRwDlgWithWarn"]
    assert "Dàn ý chương 2 đang chờ bạn duyệt." not in out["olRwDlgNoWarn"]
    assert out["stopBeforeCreate"] is True
    assert out["defaultSize"] == 18
    assert out["defaultLh"] == "normal"
    assert out["defaultW"] == "medium"
    assert out["storedSize"] == "22"
    assert out["storedLh"] == "loose"
    assert out["storedW"] == "wide"
    assert out["invalidRdInfos"] == []
    assert out["rdLeakCId"] is False
    assert out["rdLeakRaw"] is False
    assert out["nextLockedOk"] is True
    assert out["whoCount"] >= 2
    assert out["dimmedCount"] >= 1
    assert out["dimmedAfterSecondClick"] == 0
    assert out["putSpOk"] is True
    assert out["updatedSpeakerAttr"] == data["toanId"]


def test_x2_narrow_side_drawer_closes_scrim_on_route_change(tmp_path: Path) -> None:
    """X2 (12.2a): Ở màn hẹp 1024 px, chuyển màn khi ngăn kéo đang mở phải đóng ngăn kéo và ẩn #ui-scrim."""
    data = _seed_server_data(tmp_path)
    out = _run_node(
        """
        const h = createHarness({
          innerWidth: 1024,
          onFetch: async (url) => {
            if (url === '/api/auth/status') return { ok: true, status: 200, json: async () => ({ has_password: true, logged_in: true }) };
            if (url === `/api/chapters/${__DATA__.ch1.id}`) return { ok: true, status: 200, json: async () => __DATA__.ch1 };
            if (url === `/api/books/${__DATA__.book.id}`) return { ok: true, status: 200, json: async () => __DATA__.book };
            if (url === `/api/books/${__DATA__.book.id}/chapters`) return { ok: true, status: 200, json: async () => __DATA__.chapters };
            if (url === `/api/books/${__DATA__.book.id}/characters?include_deleted=true`) return { ok: true, status: 200, json: async () => __DATA__.characters };
            if (url === `/api/books/${__DATA__.book.id}/overview`) return { ok: true, status: 200, json: async () => __DATA__.overview };
            if (url === `/api/books/${__DATA__.book.id}/plot_threads/health`) return { ok: true, status: 200, json: async () => [] };
            if (url === `/api/books/${__DATA__.book.id}/foreshadowings/health`) return { ok: true, status: 200, json: async () => [] };
            if (url === `/api/books/${__DATA__.book.id}/style_avoid_pairs`) return { ok: true, status: 200, json: async () => [] };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_context`) return { ok: true, status: 200, json: async () => __DATA__.ch1Context };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_plan`) return { ok: true, status: 200, json: async () => null };
            if (url === `/api/chapters/${__DATA__.ch1.id}/findings?status=open`) return { ok: true, status: 200, json: async () => __DATA__.ch1Findings };
            if (url === `/api/chapters/${__DATA__.ch1.id}/findings`) return { ok: true, status: 200, json: async () => __DATA__.ch1Findings };
            if (url === `/api/chapters/${__DATA__.ch1.id}/refine_view`) return { ok: true, status: 200, json: async () => __DATA__.ch1RefineView };
            if (url === `/api/chapters/${__DATA__.ch1.id}/update_state`) return { ok: true, status: 200, json: async () => null };
            if (url === `/api/chapters/${__DATA__.ch1.id}/proposals`) return { ok: true, status: 200, json: async () => [] };
            if (url === `/api/chapter_versions/${__DATA__.v2Id}/ledger_changes`) return { ok: true, status: 200, json: async () => [] };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_versions/${__DATA__.v2Id}`) return { ok: true, status: 200, json: async () => __DATA__.ch1V2 };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_versions/${__DATA__.v1Id}`) return { ok: true, status: 200, json: async () => __DATA__.ch1V1 };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_versions`) return { ok: true, status: 200, json: async () => __DATA__.ch1Versions };
            if (url.startsWith('/api/writing_runs')) return { ok: true, status: 200, json: async () => [] };
            return { ok: true, status: 200, json: async () => [] };
          },
        });

        let curHash = '';
        h.win.location = {
          href: 'http://localhost/',
          get hash() { return curHash; },
          set hash(v) {
            const next = String(v || '');
            if (next === curHash) return;
            curHash = next;
            h.win.dispatchEvent({ type: 'hashchange' });
          },
        };
        h.win.addEventListener('hashchange', () => { h.ctx.handleRouteChange(); });

        h.ctx.navigateTo(`#/chapters/${__DATA__.ch1.id}/edit`);
        await h.flush(12);

        const scrim = h.doc.getElementById('ui-scrim');
        const dot = h.appRoot.querySelector('#paras .para[data-para-index="0"] .pd.observe');
        const side = h.appRoot.querySelector('aside.side');
        dot.click();
        await h.flush(4);
        const sideOpenBefore = side ? side.classList.contains('is-open') : false;
        const scrimHiddenBefore = scrim ? scrim.hidden : null;

        const openCheckBtn = h.appRoot.querySelectorAll('.side-ctx-body button').find(b => b.textContent === 'Mở trang Kiểm tra');
        const hasOpenCheckBtn = Boolean(openCheckBtn);
        if (openCheckBtn) openCheckBtn.click();
        await h.flush(16);

        const hashAfter = h.win.location.hash;
        const scrimHiddenAfter = scrim ? scrim.hidden : null;
        const openDrawersAfter = h.doc.querySelectorAll('.c-list.is-open, .toc.is-open, .side.is-open, .app-nav.is-open').length;

        // Kiểm thêm chuyển màn khác khi ngăn kéo .toc đang mở (không đi qua nút của trình sửa)
        const fakeToc = h.doc.createElement('aside');
        fakeToc.className = 'toc is-open';
        h.body.appendChild(fakeToc);
        h.ctx._uiSyncScrim();
        const scrimHiddenWithToc = scrim ? scrim.hidden : null;
        h.ctx.navigateTo(`#/books/${__DATA__.book.id}`);
        await h.flush(12);
        const tocOpenAfter = fakeToc.classList.contains('is-open');
        const scrimHiddenAfterBook = scrim ? scrim.hidden : null;

        console.log(JSON.stringify({
          sideOpenBefore,
          scrimHiddenBefore,
          hasOpenCheckBtn,
          hashAfter,
          scrimHiddenAfter,
          openDrawersAfter,
          scrimHiddenWithToc,
          tocOpenAfter,
          scrimHiddenAfterBook,
        }));
        """,
        data,
    )
    assert out["sideOpenBefore"] is True
    assert out["scrimHiddenBefore"] is False
    assert out["hasOpenCheckBtn"] is True
    assert out["hashAfter"] == f"#/chapters/{data['ch1']['id']}/findings"
    assert out["scrimHiddenAfter"] is True
    assert out["openDrawersAfter"] == 0
    assert out["scrimHiddenWithToc"] is False
    assert out["tocOpenAfter"] is False
    assert out["scrimHiddenAfterBook"] is True


def test_x2_narrow_goto_paragraph_closes_drawer_before_scroll_and_caret(tmp_path: Path) -> None:
    """X2 (12.2b): Ở màn hẹp 1024 px, 'Đến đoạn N' phải đóng ngăn kéo và ẩn #ui-scrim rồi mới cuộn và đặt con trỏ."""
    data = _seed_server_data(tmp_path)
    out = _run_node(
        """
        const h = createHarness({
          innerWidth: 1024,
          onFetch: async (url) => {
            if (url === `/api/chapters/${__DATA__.ch1.id}`) return { ok: true, status: 200, json: async () => __DATA__.ch1 };
            if (url === `/api/books/${__DATA__.book.id}`) return { ok: true, status: 200, json: async () => __DATA__.book };
            if (url === `/api/books/${__DATA__.book.id}/chapters`) return { ok: true, status: 200, json: async () => __DATA__.chapters };
            if (url === `/api/books/${__DATA__.book.id}/characters?include_deleted=true`) return { ok: true, status: 200, json: async () => __DATA__.characters };
            if (url === `/api/books/${__DATA__.book.id}/overview`) return { ok: true, status: 200, json: async () => __DATA__.overview };
            if (url === `/api/books/${__DATA__.book.id}/style_avoid_pairs`) return { ok: true, status: 200, json: async () => [] };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_context`) return { ok: true, status: 200, json: async () => __DATA__.ch1Context };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_plan`) return { ok: true, status: 200, json: async () => null };
            if (url === `/api/chapters/${__DATA__.ch1.id}/findings?status=open`) return { ok: true, status: 200, json: async () => __DATA__.ch1Findings };
            if (url === `/api/chapters/${__DATA__.ch1.id}/refine_view`) return { ok: true, status: 200, json: async () => __DATA__.ch1RefineView };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_versions/${__DATA__.v2Id}`) return { ok: true, status: 200, json: async () => __DATA__.ch1V2 };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_versions/${__DATA__.v1Id}`) return { ok: true, status: 200, json: async () => __DATA__.ch1V1 };
            if (url === `/api/chapters/${__DATA__.ch1.id}/chapter_versions`) return { ok: true, status: 200, json: async () => __DATA__.ch1Versions };
            if (url.startsWith('/api/writing_runs')) return { ok: true, status: 200, json: async () => [] };
            return { ok: true, status: 200, json: async () => [] };
          },
        });

        await h.ctx.renderEditorScreen(h.appRoot, __DATA__.ch1.id);
        await h.flush(8);

        const scrim = h.doc.getElementById('ui-scrim');
        const side = h.appRoot.querySelector('aside.side');
        const dot = h.appRoot.querySelector('#paras .para[data-para-index="0"] .pd.observe');
        dot.click();
        await h.flush(4);

        const sideOpenBefore = side ? side.classList.contains('is-open') : false;
        const scrimHiddenBefore = scrim ? scrim.hidden : null;
        const pRow = h.appRoot.querySelector('#para-1');
        const targetP = h.appRoot.querySelector('#paras p.para-p[data-para-index="0"]');
        const isTargetBefore = pRow ? pRow.classList.contains('is-target') : false;

        let scrollRecord = { called: false, sideOpenAtScroll: null, scrimHiddenAtScroll: null };
        if (pRow) {
          pRow.scrollIntoView = () => {
            scrollRecord = {
              called: true,
              sideOpenAtScroll: side ? side.classList.contains('is-open') : null,
              scrimHiddenAtScroll: scrim ? scrim.hidden : null,
            };
          };
        }

        const goBtn = h.appRoot.querySelectorAll('.issue-card button').find(b => b.textContent === 'Đến đoạn 1');
        const hasGoBtn = Boolean(goBtn);
        if (goBtn) goBtn.click();
        await h.flush(2);

        console.log(JSON.stringify({
          sideOpenBefore,
          scrimHiddenBefore,
          isTargetBefore,
          hasGoBtn,
          sideOpenAfter: side ? side.classList.contains('is-open') : null,
          scrimHiddenAfter: scrim ? scrim.hidden : null,
          scrollRecord,
          isTargetAfter: pRow ? pRow.classList.contains('is-target') : false,
          activeIsTargetPara: h.doc.activeElement === targetP,
        }));
        """,
        data,
    )
    assert out["sideOpenBefore"] is True
    assert out["scrimHiddenBefore"] is False
    assert out["isTargetBefore"] is True
    assert out["hasGoBtn"] is True
    assert out["sideOpenAfter"] is False
    assert out["scrimHiddenAfter"] is True
    assert out["scrollRecord"]["called"] is True
    assert out["scrollRecord"]["sideOpenAtScroll"] is False
    assert out["scrollRecord"]["scrimHiddenAtScroll"] is True
    assert out["isTargetAfter"] is True
    assert out["activeIsTargetPara"] is True
