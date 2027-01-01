"""Kiểm thử X2 phía trình duyệt (Node VM) cho GD8b-NV02: an toàn bấm và lưu."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

REPO_ROOT = Path(__file__).resolve().parent.parent

_HARNESS_JS = r"""
const fs = require('fs');
const vm = require('vm');
const { webcrypto } = require('crypto');

function createHarness(options = {}) {
  const docListeners = {};
  const winListeners = {};
  const storageMap = new Map(Object.entries(options.initialStorage || {}));
  const sessionMap = new Map(Object.entries(options.initialSession || {}));
  let timerIdSeq = 0;
  const pendingTimers = new Map();

  class El {
    getBoundingClientRect() { return { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 }; }
    constructor(tag) {
      this.tagName = tag.toUpperCase();
      this.nodeType = 1;
      this.id = '';
      this.attributes = {};
      this.childNodes = [];
      this.parentElement = null;
      this.listeners = {};
      this.style = { setProperty() {} };
      this.dataset = {};
      this.hidden = false;
      this.disabled = false;
      this.open = false;
      this.checked = false;
      this.selected = false;
      this.value = '';
      this.autocomplete = '';
      this.placeholder = '';
      this.htmlFor = '';
      this.href = '';
      this.rows = 0;
      this.maxLength = 0;
      this.selectionStart = 0;
      this.selectionEnd = 0;
      this.scrollTop = 0;
      this.scrollLeft = 0;
      this.scrollHeight = 100;
      this.isConnected = true;
      this.classList = {
        _s: new Set(),
        add(...cs) { cs.forEach(c => c && this._s.add(c)); },
        remove(...cs) { cs.forEach(c => this._s.delete(c)); },
        toggle(c, f) {
          const on = f === undefined ? !this._s.has(c) : Boolean(f);
          on ? this._s.add(c) : this._s.delete(c);
          return on;
        },
        contains(c) { return this._s.has(c); },
      };
    }
    get className() { return [...this.classList._s].join(' '); }
    set className(v) { this.classList._s = new Set(String(v || '').split(/\s+/).filter(Boolean)); }
    get type() { return this.attributes.type || ''; }
    set type(v) { this.setAttribute('type', v); }
    get children() { return this.childNodes.filter(c => c.nodeType === 1); }
    get options() { return this.children.filter(c => c.tagName === 'OPTION'); }
    get selectedOptions() { return this.options.filter(o => o.selected); }
    get selectedIndex() {
      const opts = this.options;
      const idx = opts.findIndex(o => o.selected || o.value === this.value);
      return idx >= 0 ? idx : (opts.length ? 0 : -1);
    }
    get textContent() {
      return this.childNodes.map(c => c.nodeType === 3 ? c.nodeValue : c.textContent).join('');
    }
    set textContent(v) {
      this.childNodes = [];
      if (v !== '' && v !== null && v !== undefined) {
        this.appendChild(doc.createTextNode(String(v)));
      }
    }
    get innerHTML() { return this.textContent; }
    set innerHTML(v) { this.textContent = v; }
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
    insertBefore(c, ref) {
      if (!ref) return this.appendChild(c);
      const idx = this.childNodes.indexOf(ref);
      c.parentElement = this;
      if (idx >= 0) this.childNodes.splice(idx, 0, c);
      else this.childNodes.push(c);
      return c;
    }
    remove() {
      if (!this.parentElement) return;
      const idx = this.parentElement.childNodes.indexOf(this);
      if (idx >= 0) this.parentElement.childNodes.splice(idx, 1);
      this.parentElement = null;
    }
    append(...cs) { cs.forEach(c => this.appendChild(c)); }
    replaceChildren(...cs) {
      this.childNodes = [];
      cs.forEach(c => this.appendChild(c));
    }
    setAttribute(k, v) {
      this.attributes[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k === 'for') this.htmlFor = String(v);
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_m, g) => g.toUpperCase());
        this.dataset[camel] = String(v);
      }
    }
    getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
    hasAttribute(k) { return k in this.attributes; }
    removeAttribute(k) { delete this.attributes[k]; }
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
    removeEventListener(ev, fn) {
      if (!this.listeners[ev]) return;
      this.listeners[ev] = this.listeners[ev].filter(f => f !== fn);
    }
    focus() { doc.activeElement = this; }
    scrollIntoView() {}
    click() {
      if (this.disabled) return;
      this.dispatch('click');
      if (this.tagName === 'BUTTON' && (!this.type || this.type === 'submit')) {
        const form = this.closest('form');
        if (form) form.dispatch('submit');
      }
    }
    dispatch(ev, extra = {}) {
      const evt = Object.assign({
        type: ev,
        target: this,
        currentTarget: this,
        bubbles: true,
        defaultPrevented: false,
        _stopped: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() { this._stopped = true; },
        stopImmediatePropagation() { this._stopped = true; },
      }, extra);
      let node = this;
      while (node && !evt._stopped) {
        evt.currentTarget = node;
        for (const fn of [...(node.listeners[ev] || [])]) {
          fn(evt);
          if (evt._stopped) break;
        }
        node = node.parentElement;
      }
      return evt;
    }
    dispatchEvent(evt) {
      const evType = evt && evt.type ? evt.type : 'event';
      return this.dispatch(evType, evt || {});
    }
    contains(other) {
      let cur = other;
      while (cur) { if (cur === this) return true; cur = cur.parentElement; }
      return false;
    }
    matches(sel) { return sel.split(',').some(p => _matchSimple(this, p.trim())); }
    closest(sel) {
      let cur = this;
      while (cur) { if (cur.matches && cur.matches(sel)) return cur; cur = cur.parentElement; }
      return null;
    }
    querySelectorAll(sel) {
      const parts = sel.split(',').map(s => s.trim()).filter(Boolean);
      const out = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) {
            if (parts.some(p => _matchComplex(c, p))) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  }

  function _matchSimple(el, sel) {
    let rest = sel;
    const tagM = rest.match(/^[a-zA-Z0-9_-]+/);
    if (tagM) {
      if (el.tagName.toLowerCase() !== tagM[0].toLowerCase()) return false;
      rest = rest.slice(tagM[0].length);
    }
    const attrRe = /\[([a-zA-Z0-9_-]+)(?:=["']([^"']*)["'])?\]/g;
    let am;
    while ((am = attrRe.exec(rest)) !== null) {
      if (!el.hasAttribute(am[1])) return false;
      if (am[2] !== undefined && el.getAttribute(am[1]) !== am[2]) return false;
    }
    rest = rest.replace(attrRe, '');
    const idM = rest.match(/#([a-zA-Z0-9_-]+)/);
    if (idM && el.id !== idM[1]) return false;
    rest = rest.replace(/#[a-zA-Z0-9_-]+/g, '');
    const clsRe = /\.([a-zA-Z0-9_-]+)/g;
    let cm;
    while ((cm = clsRe.exec(rest)) !== null) {
      if (!el.classList.contains(cm[1])) return false;
    }
    return true;
  }

  function _matchComplex(el, sel) {
    const toks = sel.trim().split(/\s+/);
    if (!_matchSimple(el, toks[toks.length - 1])) return false;
    let cur = el.parentElement;
    let i = toks.length - 2;
    while (cur && i >= 0) {
      if (_matchSimple(cur, toks[i])) i--;
      cur = cur.parentElement;
    }
    return i < 0;
  }

  const doc = {
    hidden: false,
    documentElement: new El('html'),
    body: new El('body'),
    activeElement: null,
    createElement: (t) => new El(t),
    createElementNS: (_ns, t) => new El(t),
    createTextNode: (v) => ({ nodeType: 3, nodeValue: String(v), parentElement: null }),
    getElementById: (id) => doc.body.querySelector('#' + id),
    querySelector: (s) => doc.body.querySelector(s),
    querySelectorAll: (s) => doc.body.querySelectorAll(s),
    contains: (el) => doc.body.contains(el),
    addEventListener(ev, fn) { (docListeners[ev] = docListeners[ev] || []).push(fn); },
    removeEventListener(ev, fn) {
      if (!docListeners[ev]) return;
      docListeners[ev] = docListeners[ev].filter(f => f !== fn);
    },
    dispatchEvent(evt) {
      const evType = evt && evt.type ? evt.type : 'event';
      for (const fn of [...(docListeners[evType] || [])]) fn(evt);
    },
  };

  const apiErrHost = new El('div'); apiErrHost.id = 'ui-api-error'; apiErrHost.hidden = true;
  const appRoot = new El('main'); appRoot.id = 'app-root';
  const dialog = new El('div'); dialog.id = 'ui-dialog'; dialog.hidden = true;
  const drawer = new El('aside'); drawer.id = 'ui-drawer'; drawer.hidden = true;
  const pop = new El('div'); pop.id = 'ui-pop'; pop.hidden = true;
  const popT = new El('span'); popT.id = 'ui-pop-t';
  const popB = new El('div'); popB.id = 'ui-pop-b';
  pop.append(popT, popB);
  const menu = new El('div'); menu.id = 'ui-menu'; menu.hidden = true;
  const scrim = new El('div'); scrim.id = 'ui-scrim'; scrim.hidden = true;
  const modal = new El('div'); modal.id = 'modal-root'; modal.className = 'hidden';
  const modalPanel = new El('div'); modalPanel.id = 'modal-panel';
  modal.appendChild(modalPanel);
  const toast = new El('div'); toast.id = 'toast'; toast.hidden = true;
  doc.body.append(apiErrHost, appRoot, dialog, drawer, pop, menu, scrim, modal, toast);

  const localStorageObj = {
    getItem: (k) => (storageMap.has(String(k)) ? storageMap.get(String(k)) : null),
    setItem: (k, v) => { storageMap.set(String(k), String(v)); },
    removeItem: (k) => { storageMap.delete(String(k)); },
  };
  const sessionStorageObj = {
    getItem: (k) => (sessionMap.has(String(k)) ? sessionMap.get(String(k)) : null),
    setItem: (k, v) => { sessionMap.set(String(k), String(v)); },
    removeItem: (k) => { sessionMap.delete(String(k)); },
  };

  let fetchHandler = async () => ({
    ok: true,
    status: 200,
    headers: { get: () => 'application/json' },
    json: async () => ({}),
  });

  const win = {
    document: doc,
    innerWidth: 1360,
    innerHeight: 820,
    location: { hash: options.initialHash || '#/shelf', search: '', pathname: '/', reload() {} },
    history: { replaceState() {} },
    localStorage: localStorageObj,
    sessionStorage: sessionStorageObj,
    crypto: webcrypto,
    addEventListener(ev, fn) { (winListeners[ev] = winListeners[ev] || []).push(fn); },
    removeEventListener(ev, fn) {
      if (!winListeners[ev]) return;
      winListeners[ev] = winListeners[ev].filter(f => f !== fn);
    },
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
  };
  if ('Notification' in options) {
    win.Notification = options.Notification;
  }

  const fakeSetTimeout = (fn, ms = 0) => {
    const id = ++timerIdSeq;
    pendingTimers.set(id, { fn, ms: Number(ms) || 0 });
    return id;
  };
  const fakeClearTimeout = (id) => { pendingTimers.delete(id); };

  const ctx = {
    document: doc,
    window: win,
    URLSearchParams,
    AbortController,
    TextEncoder,
    Uint32Array,
    crypto: webcrypto,
    localStorage: localStorageObj,
    sessionStorage: sessionStorageObj,
    fetch: (url, opts) => fetchHandler(url, opts),
    requestAnimationFrame: (fn) => fn(),
    setTimeout: fakeSetTimeout,
    clearTimeout: fakeClearTimeout,
    console, Date, Math, JSON, Object, Array, Set, Map, RegExp, String, Number, Boolean, Error, Promise,
    encodeURIComponent, decodeURIComponent, parseInt, parseFloat, isNaN,
    formatDateTimeVi: () => '18/12 10:00',
    formatTimeVi: () => '10:00',
    updateTopbar() {},
    navigateTo(h) { win.location.hash = h; },
    _createFormField({ id, labelText }) {
      const field = new El('div'); field.className = 'form-field';
      const lbl = new El('label'); lbl.className = 'form-label'; lbl.htmlFor = id; lbl.textContent = labelText;
      field.appendChild(lbl);
      return { field, label: lbl };
    },
    _populateSelect() {},
    Event: function(type) { this.type = type; },
  };
  if ('Notification' in options) {
    ctx.Notification = options.Notification;
  }
  ctx.globalThis = ctx;

  const vmCtx = vm.createContext(ctx);
  for (const file of (options.files || ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js'])) {
    vm.runInContext(fs.readFileSync(file, 'utf8'), vmCtx);
  }

  const tick = async (n = 4) => {
    for (let i = 0; i < n; i++) await new Promise(r => setImmediate(r));
  };
  const flushTimers = (maxMs = Infinity) => {
    const entries = [...pendingTimers.entries()].filter(([, t]) => t.ms <= maxMs);
    for (const [id, t] of entries) {
      pendingTimers.delete(id);
      t.fn();
    }
    return entries.length;
  };
  const jsonRes = (status, obj) => ({
    ok: status >= 200 && status < 300,
    status,
    headers: { get: () => 'application/json' },
    json: async () => obj,
  });
  const isVisible = (el) => Boolean(el && !el.hidden && !el.classList.contains('hidden'));
  const findButtonsByText = (root, text) =>
    root.querySelectorAll('button').filter(b => b.textContent.trim() === text);

  return {
    ctx,
    doc,
    win,
    appRoot,
    dialog,
    drawer,
    modal,
    toast,
    apiErrHost,
    storageMap,
    sessionMap,
    pendingTimers,
    tick,
    flushTimers,
    jsonRes,
    isVisible,
    findButtonsByText,
    setFetch(fn) { fetchHandler = fn; },
    El,
  };
}
"""


def _run_ui_case(script_body: str) -> dict:
    full_js = (
        _HARNESS_JS
        + "\n(async () => {\n"
        + script_body
        + "\n})().catch(err => { console.error(err && err.stack ? err.stack : err); process.exit(1); });"
    )
    env = {"PATH": os.environ.get("PATH", "")}
    if "SystemRoot" in os.environ:
        env["SystemRoot"] = os.environ["SystemRoot"]
    proc = subprocess.run(
        ["node", "-e", full_js],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"Node lỗi ({proc.returncode}):\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
    return json.loads(proc.stdout.strip())


def test_ui_double_click_create_book_request_key_and_outline() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/world.js', 'web/js/new_book.js', 'web/js/writing_runs.js', 'web/js/outline_review.js'],
        });
        const bookPosts = [];
        let releaseBookPost;
        let failBookOnce = true;
        const wrPosts = [];
        let releaseWrPost;

        h.setFetch(async (url, opts = {}) => {
          if (url === '/api/books' && opts.method === 'POST') {
            bookPosts.push(JSON.parse(opts.body));
            await new Promise(r => { releaseBookPost = r; });
            if (failBookOnce) {
              failBookOnce = false;
              throw new TypeError('network down');
            }
            return h.jsonRes(201, { id: 10, title: 'Sách mới' });
          }
          if (url === '/api/writing_runs' && opts.method === 'POST') {
            wrPosts.push(JSON.parse(opts.body));
            await new Promise(r => { releaseWrPost = r; });
            return h.jsonRes(200, { id: 50, chapter_id: 1, status: 'awaiting_outline_approval', steps: [] });
          }
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          if (url === '/api/chapters/1/reset_preview') return h.jsonRes(200, { notable: false, undo: [], keep: [] });
          if (url.startsWith('/api/chapters/1/')) return h.jsonRes(200, { notable: false });
          if (url === '/api/chapters/1') return h.jsonRes(200, { id: 1, book_id: 1, number: 1, title: 'C1', current_chapter_version_id: null });
          if (url === '/api/shelf') return h.jsonRes(200, { books: [], trashed_books: [] });
          if (url.startsWith('/api/presets')) return h.jsonRes(200, { effective: { chapter_length_words: 3000, plot_density: 'balanced', style_note: '' }, config_json: {} });
          if (url === '/api/books/1') return h.jsonRes(200, { id: 1, title: 'S1', deleted: 0 });
          return h.jsonRes(200, {});
        });

        await h.ctx.renderNewBookScreen(h.appRoot);
        const titleInp = h.appRoot.querySelector('#wz-name');
        titleInp.value = 'Truyện thử';
        titleInp.dispatch('input');
        h.findButtonsByText(h.appRoot, 'Tạo ngay, phần còn lại để mặc định')[0].click();
        await h.tick();
        const createBtn = h.findButtonsByText(h.appRoot, 'Tạo sách')[0];
        createBtn.click();
        createBtn.click();
        await h.tick();
        const afterDoubleClickCount = bookPosts.length;
        releaseBookPost();
        await h.tick(6);
        // Thử lại sau lỗi mạng -> dùng lại cùng request_key
        const retryBtn = h.findButtonsByText(h.appRoot, 'Tạo sách')[0];
        retryBtn.click();
        await h.tick();
        releaseBookPost();
        await h.tick(6);

        // Bấm đôi Tạo dàn ý trong outline_review.js
        const outlineBox = new h.El('div');
        h.appRoot.appendChild(outlineBox);
        await h.ctx.renderOutlineReview(outlineBox, 1, null);
        const dirTa = outlineBox.querySelector('textarea');
        dirTa.value = 'Hướng viết thử';
        const startBtns = h.findButtonsByText(outlineBox, 'Lập dàn ý');
        startBtns[0].click();
        startBtns[0].click();
        await h.tick(6);
        const wrDoubleClickCount = wrPosts.length;
        if (releaseWrPost) releaseWrPost();
        await h.tick(6);

        console.log(JSON.stringify({
          afterDoubleClickCount,
          bookPostTotalAfterRetry: bookPosts.length,
          sameRequestKeyOnRetry: Boolean(bookPosts[0] && bookPosts[1] && bookPosts[0].request_key && bookPosts[0].request_key === bookPosts[1].request_key),
          wrDoubleClickCount,
        }));
        """
    )
    assert res["afterDoubleClickCount"] == 1
    assert res["bookPostTotalAfterRetry"] == 2
    assert res["sameRequestKeyOnRetry"] is True
    assert res["wrDoubleClickCount"] == 1


def test_ui_d339_stale_response_and_book_change_cleanup() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/world.js', 'web/js/start.js', 'web/js/book_setup.js', 'web/js/shelf.js'],
        });
        let cleanupCount = 0;
        h.ctx._uiRegisterBookChangeCleanup(() => { cleanupCount += 1; });
        h.ctx.setCurrentBookId(1);
        const afterSame = cleanupCount;
        h.ctx.setCurrentBookId(2);
        const afterChange = cleanupCount;

        let resolveBooksFirst;
        let callNum = 0;
        h.setFetch(async (url) => {
          if (url === '/api/shelf') {
            callNum += 1;
            if (callNum === 1) {
              return new Promise(r => { resolveBooksFirst = () => r(h.jsonRes(200, { books: [{ id: 1, title: 'Sách cũ muộn', created_at: '2026-01-01T00:00:00Z', last_edited_at: '2026-01-01T00:00:00Z', written_chapter_count: 0, planned_total_chapters: 0, next_chapter_number: 1, waiting_item: null }], trashed_books: [] })); });
            }
            return h.jsonRes(200, { books: [{ id: 2, title: 'Sách mới nhất', created_at: '2026-01-02T00:00:00Z', last_edited_at: '2026-01-02T00:00:00Z', written_chapter_count: 0, planned_total_chapters: 0, next_chapter_number: 1, waiting_item: null }], trashed_books: [] });
          }
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          return h.jsonRes(200, {});
        });

        const p1 = h.ctx.renderShelfScreen(h.appRoot);
        const p2 = h.ctx.renderShelfScreen(h.appRoot);
        await p2;
        await h.tick();
        resolveBooksFirst();
        await p1;
        await h.tick();

        console.log(JSON.stringify({
          afterSame,
          afterChange,
          hasNewBook: h.appRoot.textContent.includes('Sách mới nhất'),
          hasStaleBook: h.appRoot.textContent.includes('Sách cũ muộn'),
        }));
        """
    )
    assert res["afterSame"] == 1
    assert res["afterChange"] == 2
    assert res["hasNewBook"] is True
    assert res["hasStaleBook"] is False


def test_ui_editor_sf_conflict_three_buttons_diff_and_resolve() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/world.js', 'web/js/writing_runs.js', 'web/js/outline_review.js', 'web/js/editor.js'],
        });
        let serverVersionId = 10;
        let serverContent = 'Bản cũ ban đầu';
        let forceNextConflictId = 11;
        const posts = [];
        const restores = [];

        h.setFetch(async (url, opts = {}) => {
          if (url === '/api/chapters/1') {
            return h.jsonRes(200, {
              id: 1, book_id: 2, number: 1, title: 'Mở đầu',
              current_chapter_version_id: serverVersionId,
              deleted: 0,
            });
          }
          if (url === '/api/books/2') return h.jsonRes(200, { id: 2, title: 'Sách', deleted: 0 });
          if (url === '/api/chapters/1/chapter_versions' && (!opts.method || opts.method === 'GET')) {
            return h.jsonRes(200, [{ id: serverVersionId, content: serverContent, source: 'manual', created_at: '2026-01-01' }]);
          }
          if (url.startsWith('/api/chapters/1/chapter_versions/') && !url.endsWith('/restore') && (!opts.method || opts.method === 'GET')) {
            return h.jsonRes(200, { id: serverVersionId, content: serverContent, source: 'manual', created_at: '2026-01-01' });
          }
          if (url === '/api/chapters/1/chapter_versions' && opts.method === 'POST') {
            const body = JSON.parse(opts.body);
            posts.push(body);
            if (forceNextConflictId && body.base_chapter_version_id !== forceNextConflictId) {
              serverVersionId = forceNextConflictId;
              serverContent = 'Bản từ tab kia';
              return h.jsonRes(409, { code: 'sf_conflict', detail: 'Đụng bản', current_chapter_version_id: forceNextConflictId });
            }
            forceNextConflictId = null;
            serverVersionId += 1;
            serverContent = body.content;
            return h.jsonRes(201, { id: serverVersionId, content: serverContent, source: 'manual' });
          }
          if (url.endsWith('/restore') && opts.method === 'POST') {
            restores.push(url);
            return h.jsonRes(200, { id: 11, content: 'Bản từ tab kia' });
          }
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          return h.jsonRes(200, []);
        });

        await h.ctx.renderEditorScreen(h.appRoot, 1);
        const ta = h.ctx._editorState.textarea;
        ta.value = 'Chữ tác giả đang viết';
        ta.dispatchEvent({ type: 'input' });
        const saveBtn = h.findButtonsByText(h.appRoot, 'Lưu')[0];
        saveBtn.click();
        await h.tick(8);

        const conflictVisible = h.appRoot.querySelectorAll('.editor-safety-banners button').length >= 3;
        const textPreserved = ta.value === 'Chữ tác giả đang viết';
        const diffBtn = h.findButtonsByText(h.appRoot, 'So hai bản')[0];
        const keepMineBtn = h.findButtonsByText(h.appRoot, 'Giữ bản của tôi')[0];
        const useSavedBtn = h.findButtonsByText(h.appRoot, 'Dùng bản vừa lưu')[0];

        diffBtn.click();
        await h.tick();
        const drawerOpen = h.isVisible(h.drawer);

        // Thử Dùng bản vừa lưu -> lưu bản tác giả trước rồi mới restore bản 11
        useSavedBtn.click();
        await h.tick(8);
        const savedAuthorFirst = posts.some(p => p.base_chapter_version_id === 11 && p.content === 'Chữ tác giả đang viết');
        const restoredServer = restores.includes('/api/chapters/1/chapter_versions/11/restore');

        // Thử lại xung đột để kiểm tra nút Giữ bản của tôi
        forceNextConflictId = 15;
        ta.value = 'Bản tác giả lần hai';
        saveBtn.click();
        await h.tick(8);
        const keepMineBtn2 = h.findButtonsByText(h.appRoot, 'Giữ bản của tôi')[0];
        let keepBaseId = null;
        if (keepMineBtn2) {
          keepMineBtn2.click();
          await h.tick(8);
          keepBaseId = posts[posts.length - 1].base_chapter_version_id;
        }

        console.log(JSON.stringify({
          conflictVisible,
          textPreserved,
          hasAllThreeButtons: Boolean(diffBtn && keepMineBtn && useSavedBtn),
          drawerOpen,
          savedAuthorFirst,
          restoredServer,
          keepBaseId,
        }));
        """
    )
    assert res["conflictVisible"] is True
    assert res["textPreserved"] is True
    assert res["hasAllThreeButtons"] is True
    assert res["drawerOpen"] is True
    assert res["savedAuthorFirst"] is True
    assert res["restoredServer"] is True
    assert res["keepBaseId"] is not None


def test_ui_presets_set_conflict_table_and_actions() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/presets.js'],
        });
        const baseCfg = {
          chapter_length_words: 3000,
          auto_refine: true,
          brief_enabled: true,
          refine_unit: 'chapter',
          plot_density: 'balanced',
          style_note: '',
          custom_notes: '',
          role_models: {},
          role_temperatures: {},
          role_max_output_tokens: {},
          role_reasoning_efforts: {},
          role_fallback_models: {},
        };
        const serverNewCfg = { ...baseCfg, chapter_length_words: 4200 };
        const puts = [];
        let conflictOnce = true;

        h.setFetch(async (url, opts = {}) => {
          if (url === '/api/auth/status') return h.jsonRes(200, { logged_in: true });
          if (url === '/api/books') return h.jsonRes(200, []);
          if (url === '/api/providers') return h.jsonRes(200, { models: [], roles: {} });
          if (url.startsWith('/api/presets') && (!opts.method || opts.method === 'GET')) {
            return h.jsonRes(200, { scope: 'global', config_json: baseCfg });
          }
          if (url === '/api/presets' && opts.method === 'PUT') {
            const body = JSON.parse(opts.body);
            puts.push(body);
            if (conflictOnce) {
              conflictOnce = false;
              return h.jsonRes(409, {
                code: 'set_conflict',
                detail: 'Xung đột thiết lập',
                params: { scope: 'chung', time: '12:01' },
                config_json: serverNewCfg,
              });
            }
            return h.jsonRes(200, { scope: 'global', config_json: body.config_json });
          }
          return h.jsonRes(200, {});
        });

        await h.ctx.renderPresetsScreen(h.appRoot);
        const inputs = h.appRoot.querySelectorAll('input');
        const wordInp = inputs.find(i => i.value === '3000');
        wordInp.value = '3500';
        wordInp.dispatch('input');
        const saveBtn = h.findButtonsByText(h.appRoot, 'Lưu')[0];
        saveBtn.click();
        await h.tick(8);

        const hasTable = Boolean(h.appRoot.querySelector('.conf'));
        const saveChoiceBtn = h.findButtonsByText(h.appRoot, 'Lưu theo lựa chọn')[0];
        const useServerBtn = h.findButtonsByText(h.appRoot, 'Bỏ của tôi, dùng bản kia')[0];

        saveChoiceBtn.click();
        await h.tick(8);
        const secondPutBaseWord = puts[1] && puts[1].base_config_json && puts[1].base_config_json.chapter_length_words;

        // Gây xung đột lại để bấm "Bỏ của tôi, dùng bản kia"
        conflictOnce = true;
        wordInp.value = '3600';
        wordInp.dispatch('input');
        saveBtn.click();
        await h.tick(8);
        const useServerBtn2 = h.findButtonsByText(h.appRoot, 'Bỏ của tôi, dùng bản kia')[0];
        useServerBtn2.click();
        await h.tick(8);

        console.log(JSON.stringify({
          hasTable,
          hasBothButtons: Boolean(saveChoiceBtn && useServerBtn),
          secondPutBaseWord,
          conflictClearedAfterUseServer: !h.appRoot.querySelector('.conf'),
        }));
        """
    )
    assert res["hasTable"] is True
    assert res["hasBothButtons"] is True
    assert res["secondPutBaseWord"] == 4200
    assert res["conflictClearedAfterUseServer"] is True


def test_ui_editor_draft_recovery_older_drop_and_d725_cross_tab() -> None:
    res = _run_ui_case(
        r"""
        const draftObj = {
          content: 'Chữ nháp chưa lưu từ lần trước',
          base_chapter_version_id: 9,
          saved_at: '2026-01-01T00:00:00.000Z',
          draft_token: 'tab-a-tok',
        };
        const h = createHarness({
          initialStorage: { 'novelapp_chapter_draft_1': JSON.stringify(draftObj) },
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/world.js', 'web/js/writing_runs.js', 'web/js/outline_review.js', 'web/js/editor.js'],
        });
        h.setFetch(async (url, opts = {}) => {
          if (url === '/api/chapters/1') {
            return h.jsonRes(200, {
              id: 1, book_id: 2, number: 1, title: 'C1',
              current_chapter_version_id: 10, deleted: 0,
            });
          }
          if (url === '/api/books/2') return h.jsonRes(200, { id: 2, title: 'Sách', deleted: 0 });
          if (url === '/api/chapters/1/chapter_versions' && opts.method === 'POST') {
            return h.jsonRes(201, { id: 11, content: JSON.parse(opts.body).content, source: 'manual' });
          }
          if (url.startsWith('/api/chapters/1/chapter_versions/') && (!opts.method || opts.method === 'GET')) {
            return h.jsonRes(200, { id: 10, content: 'Bản máy chủ mới hơn', source: 'manual', created_at: '2026-01-01' });
          }
          if (url === '/api/chapters/1/chapter_versions') {
            return h.jsonRes(200, [{ id: 10, content: 'Bản máy chủ mới hơn', source: 'manual', created_at: '2026-01-01' }]);
          }
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          return h.jsonRes(200, []);
        });

        await h.ctx.renderEditorScreen(h.appRoot, 1);
        const bannerText = h.appRoot.querySelector('.editor-safety-banners').textContent;
        const hasDiffOnOlder = h.findButtonsByText(h.appRoot, 'Xem khác gì').length > 0;
        const restoreBtn = h.findButtonsByText(h.appRoot, 'Dùng lại chữ chưa lưu')[0];
        const dropBtn = h.findButtonsByText(h.appRoot, 'Bỏ bản nháp')[0];

        restoreBtn.click();
        await h.tick();
        const ta = h.ctx._editorState.textarea;
        const restoredText = ta.value;

        // Sửa chữ để ghi bản nháp cục bộ theo token mới, sau đó mô phỏng tab khác ghi đè token khác (D725)
        ta.value = 'Chữ vừa sửa mới';
        ta.dispatchEvent({ type: 'input' });
        h.flushTimers(2000);
        const savedDraftRaw = h.storageMap.get('novelapp_chapter_draft_1');

        // Tab B ghi bản nháp với token khác -> khi Tab A lưu, D725 KHÔNG được xóa bản nháp của Tab B
        const tabBDraft = JSON.stringify({
          content: 'Bản nháp mới hơn từ Tab B',
          base_chapter_version_id: 10,
          saved_at: '2026-01-02T00:00:00.000Z',
          draft_token: 'tab-b-newer-token',
        });
        h.storageMap.set('novelapp_chapter_draft_1', tabBDraft);
        h.findButtonsByText(h.appRoot, 'Lưu')[0].click();
        await h.tick(8);
        const d725KeptTabB = h.storageMap.get('novelapp_chapter_draft_1') === tabBDraft;

        // Kiểm tra nút Bỏ bản nháp khi nạp lại màn với draft tồn tại
        await h.ctx.renderEditorScreen(h.appRoot, 1);
        const dropBtn2 = h.findButtonsByText(h.appRoot, 'Bỏ bản nháp')[0];
        dropBtn2.click();
        await h.tick();
        const draftDropped = !h.storageMap.has('novelapp_chapter_draft_1');

        console.log(JSON.stringify({
          hasOlderNotice: bannerText.includes('Bản nháp này cũ hơn bản đã lưu'),
          hasDiffOnOlder,
          hasDropBtn: Boolean(dropBtn),
          restoredText,
          wroteDebounceDraft: Boolean(savedDraftRaw),
          d725KeptTabB,
          draftDropped,
        }));
        """
    )
    assert res["hasOlderNotice"] is True
    assert res["hasDiffOnOlder"] is True
    assert res["hasDropBtn"] is True
    assert res["restoredText"] == "Chữ nháp chưa lưu từ lần trước"
    assert res["wroteDebounceDraft"] is True
    assert res["d725KeptTabB"] is True
    assert res["draftDropped"] is True


def test_ui_editor_three_button_leave_dialog() -> None:
    res = _run_ui_case(
        r"""
        let guardFn = null;
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/world.js', 'web/js/writing_runs.js', 'web/js/outline_review.js', 'web/js/editor.js'],
        });
        h.ctx.setBeforeLeaveGuard = (fn) => { guardFn = fn; };
        let saveCalls = 0;
        h.setFetch(async (url, opts = {}) => {
          if (url === '/api/chapters/1') {
            return h.jsonRes(200, { id: 1, book_id: 2, number: 1, title: 'C1', current_chapter_version_id: 10, deleted: 0 });
          }
          if (url === '/api/books/2') return h.jsonRes(200, { id: 2, title: 'Sách', deleted: 0 });
          if (url === '/api/chapters/1/chapter_versions' && opts.method === 'POST') {
            saveCalls += 1;
            return h.jsonRes(201, { id: 11, content: JSON.parse(opts.body).content, source: 'manual' });
          }
          if (url.startsWith('/api/chapters/1/chapter_versions/') && (!opts.method || opts.method === 'GET')) {
            return h.jsonRes(200, { id: 10, content: 'Gốc', source: 'manual', created_at: '2026-01-01' });
          }
          if (url === '/api/chapters/1/chapter_versions') return h.jsonRes(200, [{ id: 10, content: 'Gốc', source: 'manual', created_at: '2026-01-01' }]);
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          return h.jsonRes(200, []);
        });

        await h.ctx.renderEditorScreen(h.appRoot, 1);
        const ta = h.ctx._editorState.textarea;
        ta.value = 'Gốc đã sửa chưa lưu';
        ta.dispatchEvent({ type: 'input' });

        const pGuard1 = guardFn('#/shelf');
        await h.tick();
        const dlgVisible = h.isVisible(h.dialog);
        const btnLabels = h.dialog.querySelectorAll('button').map(b => b.textContent.trim());
        const stayFocused = h.doc.activeElement && h.doc.activeElement.textContent.trim() === 'Ở lại';

        // Bấm Đi mà không lưu -> resolve true, không POST
        h.findButtonsByText(h.dialog, 'Đi mà không lưu')[0].click();
        const leaveWithoutSave = await pGuard1;

        // Mở lại và bấm Lưu rồi đi -> POST lưu rồi mới resolve true
        const pGuard2 = guardFn('#/shelf');
        await h.tick();
        h.findButtonsByText(h.dialog, 'Lưu rồi đi')[0].click();
        const leaveAfterSave = await pGuard2;

        console.log(JSON.stringify({
          dlgVisible,
          btnLabels,
          stayFocused,
          leaveWithoutSave,
          leaveAfterSave,
          saveCalls,
        }));
        """
    )
    assert res["dlgVisible"] is True
    assert res["btnLabels"] == ["Ở lại", "Đi mà không lưu", "Lưu rồi đi"]
    assert res["stayFocused"] is True
    assert res["leaveWithoutSave"] is True
    assert res["leaveAfterSave"] is True
    assert res["saveCalls"] == 1


def test_ui_shelf_interrupted_runs_dialog_and_later_suppress() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/start.js', 'web/js/book_setup.js', 'web/js/shelf.js'],
        });
        h.setFetch(async (url) => {
          if (url === '/api/shelf') return h.jsonRes(200, { books: [{ id: 1, title: 'Sách 1', created_at: '2026-01-01T00:00:00Z', last_edited_at: '2026-01-01T00:00:00Z', written_chapter_count: 0, planned_total_chapters: 0, next_chapter_number: 1, waiting_item: null }], trashed_books: [] });
          if (url.startsWith('/api/writing_runs')) {
            return h.jsonRes(200, [
              { id: 101, book_id: 1, chapter_id: 5, chapter_number: 2, status: 'error', interrupted_at_startup: true, failed_status: 'drafting', created_at: '2026-01-01T10:00:00Z' },
              { id: 102, book_id: 1, chapter_id: 6, chapter_number: 3, status: 'error', interrupted_at_startup: true, failed_status: 'updating_state', created_at: '2026-01-01T10:00:00Z' },
              { id: 103, book_id: 1, chapter_id: 7, chapter_number: 4, status: 'error', interrupted_at_startup: true, failed_status: 'outlining', created_at: '2026-01-01T10:00:00Z' },
            ]);
          }
          return h.jsonRes(200, {});
        });

        await h.ctx.renderShelfScreen(h.appRoot);
        await h.tick();
        const dlgOpen = h.isVisible(h.dialog);
        const dlgText = h.dialog.textContent;
        const laterBtn = h.findButtonsByText(h.dialog, 'Để sau')[0];
        laterBtn.click();
        await h.tick();
        const dlgClosed = !h.isVisible(h.dialog);
        const savedDismiss = h.sessionMap.get('novelapp_interrupted_dismissed');

        // Tải lại Tủ sách khi đã bấm Để sau -> không bật lại hộp
        await h.ctx.renderShelfScreen(h.appRoot);
        await h.tick();
        const dlgReopened = h.isVisible(h.dialog);

        console.log(JSON.stringify({
          dlgOpen,
          hasDraftingRow: dlgText.includes('Dừng ở bước Viết chương'),
          hasUpdateRow: dlgText.includes('Dừng ở bước Cập nhật sổ truyện'),
          hasOutlineRow: dlgText.includes('Dừng ở bước Lập dàn ý'),
          dlgClosed,
          savedDismiss,
          dlgReopened,
        }));
        """
    )
    assert res["dlgOpen"] is True
    assert res["hasDraftingRow"] is True
    assert res["hasUpdateRow"] is True
    assert res["hasOutlineRow"] is True
    assert res["dlgClosed"] is True
    assert res["savedDismiss"] == "1"
    assert res["dlgReopened"] is False


def test_ui_d511_reload_error_keeps_old_list_on_shelf_and_findings() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/start.js', 'web/js/book_setup.js', 'web/js/shelf.js', 'web/js/findings.js'],
        });
        let failShelf = false;
        let failFindings = false;

        h.setFetch(async (url) => {
          if (url === '/api/auth/status') return h.jsonRes(200, { logged_in: true });
          if (url === '/api/shelf' && failShelf) return h.jsonRes(500, { code: 'er_unknown', detail: 'Lỗi tải sách' });
          if (url === '/api/shelf') return h.jsonRes(200, { books: [{ id: 1, title: 'Cuốn Giữ Lại', created_at: '2026-01-01T00:00:00Z', last_edited_at: '2026-01-01T00:00:00Z', written_chapter_count: 0, planned_total_chapters: 0, next_chapter_number: 1, waiting_item: null }], trashed_books: [] });
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          if (url === '/api/chapters/1/findings' && failFindings) return h.jsonRes(500, { code: 'er_unknown', detail: 'Lỗi tải phát hiện' });
          if (url === '/api/chapters/1/findings') {
            return h.jsonRes(200, [{ id: 9, source: 'rule', rule_id: 'R1', severity: 'block', status: 'open', excerpt: 'Câu bị lặp giữ lại', advice: 'Sửa câu này' }]);
          }
          if (url === '/api/chapters/1') return h.jsonRes(200, { id: 1, book_id: 1, number: 1, title: 'C1', current_chapter_version_id: 5 });
          if (url === '/api/books/1/overview') return h.jsonRes(200, { book: { id: 1, title: 'S1' }, chapters: [{ id: 1, number: 1, title: 'C1', has_text: true }] });
          if (url.startsWith('/api/chapters/1/refine_view')) return h.jsonRes(200, { current_chapter_version: { id: 5, source: 'manual', content: 'Câu bị lặp giữ lại' }, previous_chapter_version: null, diff: null });
          if (url === '/api/character_card_schema') return h.jsonRes(200, { fields: [], tiers: {} });
          if (url.endsWith('/proposals')) return h.jsonRes(200, []);
          return h.jsonRes(200, null);
        });

        await h.ctx.renderShelfScreen(h.appRoot);
        failShelf = true;
        await h.ctx.renderShelfScreen(h.appRoot);
        const shelfKept = h.appRoot.textContent.includes('Cuốn Giữ Lại');
        const shelfBanner = h.appRoot.textContent.includes('Chưa tải được tủ sách mới nhất');

        const fBox = new h.El('div');
        h.appRoot.appendChild(fBox);
        await h.ctx.renderFindingsScreen(fBox, 1);
        failFindings = true;
        await fBox._findingsController.reloadAll();
        const findingsKept = fBox.textContent.includes('Câu bị lặp giữ lại');
        const findingsBanner = fBox.textContent.includes('Chưa tải được danh sách mới');

        console.log(JSON.stringify({ shelfKept, shelfBanner, findingsKept, findingsBanner }));
        """
    )
    assert res["shelfKept"] is True
    assert res["shelfBanner"] is True
    assert res["findingsKept"] is True
    assert res["findingsBanner"] is True


def test_ui_ai_overwrite_confirm_dialogs_and_empty_skip() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/writing_runs.js', 'web/js/outline_review.js', 'web/js/findings.js'],
        });
        let chapVersionId = 5;
        let currentRuns = [{
          id: 77, chapter_id: 1, status: 'awaiting_outline_approval', direction: '',
          outline_text: 'Dàn ý đã sửa', outline_manually_edited: true,
          outline_json: { beats: [{ beat: 1, goal: 'Cảnh 1', summary: 'Tóm tắt' }] },
          steps: [],
        }];
        let redoCalls = 0;
        let refineCalls = 0;

        h.setFetch(async (url, opts = {}) => {
          if (url === '/api/auth/status') return h.jsonRes(200, { logged_in: true });
          if (url === '/api/chapters/1') {
            return h.jsonRes(200, { id: 1, book_id: 1, number: 2, title: 'C2', current_chapter_version_id: chapVersionId });
          }
          if (url === '/api/chapters/1/writing_runs' || url.startsWith('/api/writing_runs?')) {
            return h.jsonRes(200, currentRuns);
          }
          if (url.startsWith('/api/writing_steps?')) {
            return h.jsonRes(200, [{ id: 501, writing_run_id: 77, role: 'outline', error: '' }]);
          }
          if (url === '/api/writing_steps/501') {
            return h.jsonRes(200, {
              id: 501,
              writing_run_id: 77,
              role: 'outline',
              error: '',
              output_text: JSON.stringify({
                beats: [{ beat: 1, goal: 'Cảnh 1', summary: 'Tóm tắt' }],
              }),
            });
          }
          if (url === '/api/writing_runs' && opts.method === 'POST') {
            redoCalls += 1;
            return h.jsonRes(200, { id: 78, status: 'outlining' });
          }
          if (url === '/api/chapters/1/reset_preview') return h.jsonRes(200, { notable: false, undo: [], keep: [] });
          if (url.startsWith('/api/presets')) return h.jsonRes(200, { config_json: {} });
          if (url === '/api/books/1') return h.jsonRes(200, { id: 1, title: 'S1', deleted: 0 });
          if (url === '/api/chapters/1/findings') return h.jsonRes(200, []);
          if (url === '/api/chapters/1/refine_view') {
            return h.jsonRes(200, {
              chapter_number: 2,
              current_chapter_version: { id: 5, source: 'manual', content: 'Nội dung chương đã viết' },
            });
          }
          if (url === '/api/chapters/1/refine' && opts.method === 'POST') {
            refineCalls += 1;
            return h.jsonRes(200, {
              refined: true,
              warnings: [{ code: 'kt_refine_saved_check_failed', message: 'warn' }],
            });
          }
          if (url === '/api/character_card_schema') return h.jsonRes(200, { fields: [], tiers: {} });
          if (url.endsWith('/proposals')) return h.jsonRes(200, []);
          return h.jsonRes(200, {});
        });

        // 1. State B: bấm Lập lại dàn ý -> hỏi xác nhận + cảnh báo sửa tay trước khi gọi API
        const olBox = new h.El('div');
        h.appRoot.appendChild(olBox);
        await h.ctx.renderOutlineReview(olBox, 1, null);
        const editField = olBox.querySelector('textarea, input');
        if (editField) {
          editField.value = 'Dàn ý tác giả vừa sửa tay';
          editField.dispatch('input');
        }
        h.findButtonsByText(olBox, 'Nhờ AI')[0].click();
        h.doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.startsWith('Lập lại dàn ý…')).click();
        await h.tick();
        const redoDlgOpen = h.isVisible(h.dialog);
        const redoHasManualWarn = h.dialog.textContent.includes('sửa tay');
        const redoCallsBeforeConfirm = redoCalls;
        h.findButtonsByText(h.dialog, 'Thôi')[0].click();
        await h.tick();

        // 2. State A: bấm Lập dàn ý khi chương ĐÃ có chữ -> bật hộp hỏi run_rewrite_confirm
        currentRuns = [];
        chapVersionId = 5;
        await h.ctx.renderOutlineReview(olBox, 1, null);
        olBox.querySelector('textarea').value = 'Hướng viết mới';
        h.findButtonsByText(olBox, 'Lập dàn ý')[0].click();
        await h.tick(6);
        const rewriteDlgOpen = h.isVisible(h.dialog);
        const startCallsBeforeConfirm = redoCalls;
        h.findButtonsByText(h.dialog, 'Thôi')[0].click();
        await h.tick();

        // 3. Khi chương TRỐNG (không current_chapter_version_id) -> bấm Lập dàn ý gọi API ngay không bật hộp hỏi
        chapVersionId = null;
        await h.ctx.renderOutlineReview(olBox, 1, null);
        olBox.querySelector('textarea').value = 'Hướng chương trống';
        h.findButtonsByText(olBox, 'Lập dàn ý')[0].click();
        await h.tick(6);
        const emptyStartCallsDirect = redoCalls;

        // 4. Trang Kiểm tra: bấm Sửa văn bật hộp hỏi (có sf_overwrite_manual), bấm đồng ý chạy refine và hiện warning banner kt_refine_saved_check_failed
        chapVersionId = 5;
        const finBox = new h.El('div');
        h.appRoot.appendChild(finBox);
        await h.ctx.renderFindingsScreen(finBox, 1);
        h.findButtonsByText(finBox, 'Nhờ AI')[0].click();
        h.doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.startsWith('Sửa văn lại')).click();
        await h.tick();
        const refineDlgOpen = h.isVisible(h.dialog);
        const refineHasManualWarn = h.dialog.textContent.includes('sửa tay');
        const refineCallsBeforeConfirm = refineCalls;
        h.findButtonsByText(h.dialog, 'Sửa văn')[0].click();
        await h.tick(8);
        const hasPostSaveWarnBanner = finBox.textContent.includes('chưa dò lại được chữ mới');

        console.log(JSON.stringify({
          redoDlgOpen,
          redoHasManualWarn,
          redoCallsBeforeConfirm,
          rewriteDlgOpen,
          startCallsBeforeConfirm,
          emptyStartCallsDirect,
          refineDlgOpen,
          refineHasManualWarn,
          refineCallsBeforeConfirm,
          refineCallsAfterConfirm: refineCalls,
          hasPostSaveWarnBanner,
        }));
        """
    )
    assert res["redoDlgOpen"] is True
    assert res["redoHasManualWarn"] is True
    assert res["redoCallsBeforeConfirm"] == 0
    assert res["rewriteDlgOpen"] is True
    assert res["startCallsBeforeConfirm"] == 0
    assert res["emptyStartCallsDirect"] == 1
    assert res["refineDlgOpen"] is True
    assert res["refineHasManualWarn"] is True
    assert res["refineCallsBeforeConfirm"] == 0
    assert res["refineCallsAfterConfirm"] == 1
    assert res["hasPostSaveWarnBanner"] is True


def test_ui_login_all_five_states() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/login.js'],
        });
        let mode = 'neterr';
        let nextLoginResp = { status: 401, body: { code: 'dn_wrong', detail: 'Sai mật khẩu' } };

        h.setFetch(async (url) => {
          if (url === '/api/auth/status') {
            if (mode === 'neterr') throw new TypeError('Failed to fetch');
            if (mode === 'first') return h.jsonRes(200, { password_set: false, logged_in: false });
            return h.jsonRes(200, { password_set: true, logged_in: false });
          }
          if (url === '/api/auth/login') {
            return h.jsonRes(nextLoginResp.status, nextLoginResp.body);
          }
          return h.jsonRes(200, {});
        });

        // 1. Trạng thái waiting (lỗi mạng lần đầu) + sau >= 20 giây hiện dn_waiting_long
        const waitBox = new h.El('div');
        h.appRoot.appendChild(waitBox);
        await h.ctx.renderLoginScreen(waitBox);
        const hasWaiting = waitBox.textContent.includes('Đang chờ app khởi động');
        await h.ctx.renderLoginScreen(waitBox, Date.now() - 21000);
        const hasWaitingLong = waitBox.textContent.includes('Đã chờ');

        // 2. Tạo mật khẩu lần đầu (dn_first)
        mode = 'first';
        const firstBox = new h.El('div');
        h.appRoot.appendChild(firstBox);
        await h.ctx.renderLoginScreen(firstBox);
        const hasFirst = Boolean(firstBox.querySelector('#login-password-new') && firstBox.querySelector('#login-password-confirm'));

        // 3. Đăng nhập (dn_login + dn_forgot)
        mode = 'login';
        const loginBox = new h.El('div');
        h.appRoot.appendChild(loginBox);
        await h.ctx.renderLoginScreen(loginBox);
        const forgotBtn = h.findButtonsByText(loginBox, 'Quên mật khẩu?')[0];
        const forgotHiddenBefore = h.doc.getElementById('lg-forgot-b').hidden;
        forgotBtn.click();
        const forgotHiddenAfter = h.doc.getElementById('lg-forgot-b').hidden;

        // 4. Sai mật khẩu (dn_wrong)
        loginBox.querySelector('#login-password').value = 'sai';
        loginBox.querySelector('button[type="submit"]').click();
        await h.tick(6);
        const hasWrongMsg = loginBox.textContent.includes('Mật khẩu chưa đúng');

        // 5. Bị khóa 429 có locked_until (dn_locked)
        const futureIso = new Date(Date.now() + 300000).toISOString();
        nextLoginResp = { status: 429, body: { code: 'dn_locked', detail: 'Tạm khóa', locked_until: futureIso } };
        loginBox.querySelector('button[type="submit"]').click();
        await h.tick(6);
        const hasLocked = Boolean(loginBox.querySelector('.locked')) && loginBox.textContent.includes('Mở lại lúc');

        console.log(JSON.stringify({
          hasWaiting,
          hasWaitingLong,
          hasFirst,
          forgotHiddenBefore,
          forgotHiddenAfter,
          hasWrongMsg,
          hasLocked,
        }));
        """
    )
    assert res["hasWaiting"] is True
    assert res["hasWaitingLong"] is True
    assert res["hasFirst"] is True
    assert res["forgotHiddenBefore"] is True
    assert res["forgotHiddenAfter"] is False
    assert res["hasWrongMsg"] is True
    assert res["hasLocked"] is True


def test_ui_settings_notify_switch_and_hidden_tab_notification() -> None:
    res = _run_ui_case(
        r"""
        // 1. Trình duyệt không hỗ trợ Notification -> công tắc về Tắt và hiện cd_notify_unsupported
        const h1 = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/settings.js'],
        });
        h1.setFetch(async (url) => url === '/api/providers' ? h1.jsonRes(200, { configured: true }) : h1.jsonRes(200, {}));
        await h1.ctx.renderSettingsScreen(h1.appRoot);
        const sw1 = h1.appRoot.querySelector('#settings-notify-switch');
        sw1.click();
        await h1.tick();
        const unsupportedChecked = sw1.getAttribute('aria-checked');
        const unsupportedPref = h1.storageMap.get('novelapp_notify_waiting');
        const unsupportedText = h1.appRoot.textContent.includes('không hiện được thông báo ra màn hình');

        // 2. Notification.permission === "denied" -> về Tắt và hiện cd_notify_denied
        const notifCalls = [];
        function MockNotification(title, opts) { notifCalls.push({ title, body: opts && opts.body }); }
        MockNotification.permission = 'denied';
        MockNotification.requestPermission = async () => MockNotification.permission;

        const h2 = createHarness({
          Notification: MockNotification,
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/settings.js'],
        });
        h2.setFetch(async (url) => url === '/api/providers' ? h2.jsonRes(200, { configured: true }) : h2.jsonRes(200, {}));
        await h2.ctx.renderSettingsScreen(h2.appRoot);
        const sw2 = h2.appRoot.querySelector('#settings-notify-switch');
        sw2.click();
        await h2.tick();
        const deniedChecked = sw2.getAttribute('aria-checked');
        const deniedText = h2.appRoot.textContent.includes('chặn thông báo');

        // 3. Cấp quyền -> bật "on" và _uiNotifyWaiting chỉ bắn khi document.hidden === true
        MockNotification.permission = 'granted';
        sw2.click();
        await h2.tick();
        const grantedPref = h2.storageMap.get('novelapp_notify_waiting');
        h2.doc.hidden = false;
        h2.ctx._uiNotifyWaiting({ id: 1, status: 'awaiting_outline_approval', chapter_number: 3 });
        const countWhileVisible = notifCalls.length;
        h2.doc.hidden = true;
        h2.ctx._uiNotifyWaiting({ id: 1, status: 'awaiting_outline_approval', chapter_number: 3 });
        const countWhileHidden = notifCalls.length;

        console.log(JSON.stringify({
          unsupportedChecked,
          unsupportedPref,
          unsupportedText,
          deniedChecked,
          deniedText,
          grantedPref,
          countWhileVisible,
          countWhileHidden,
        }));
        """
    )
    assert res["unsupportedChecked"] == "false"
    assert res["unsupportedPref"] == "off"
    assert res["unsupportedText"] is True
    assert res["deniedChecked"] == "false"
    assert res["deniedText"] is True
    assert res["grantedPref"] == "on"
    assert res["countWhileVisible"] == 0
    assert res["countWhileHidden"] == 1


def test_ui_findings_prop_stale_badge_on_changed_hash() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/character_presence.js',
                  'web/js/characters.js', 'web/js/findings.js'],
        });
        h.setFetch(async (url) => {
          if (url === '/api/auth/status') return h.jsonRes(200, { logged_in: true });
          if (url === '/api/chapters/1') return h.jsonRes(200, { id: 1, book_id: 1, number: 1, title: 'C1', current_chapter_version_id: 5 });
          if (url === '/api/books/1/overview') return h.jsonRes(200, { book: { id: 1, title: 'S1' }, chapters: [{ id: 1, number: 1, title: 'C1', has_text: true }] });
          if (url.startsWith('/api/chapters/1/refine_view')) return h.jsonRes(200, { current_chapter_version: { id: 5, source: 'manual', content: 'Nội dung' }, previous_chapter_version: null, diff: null });
          if (url === '/api/chapters/1/findings') return h.jsonRes(200, []);
          if (url === '/api/character_card_schema') {
            return h.jsonRes(200, { fields: [{ key: 'identity', label: 'Danh phận' }], tiers: {} });
          }
          if (url === '/api/books/1/character_presence') return h.jsonRes(200, {
            chapters: [{chapter_id: 1, number: 1, has_text: true}], marks: [],
          });
          if (url === '/api/chapters/1/proposals') {
            return h.jsonRes(200, [{
              id: 21,
              kind: 'core_change',
              status: 'pending',
              character_id: 3,
              character_name: 'Ngọc',
              created_at: '2026-01-01T10:00:00+00:00',
              current: { value: 'Tác giả đã sửa tay danh phận mới' },
              payload_json: {
                field: 'identity',
                from: 'Thợ rèn cũ',
                to: 'Cận vệ',
                change_reason: 'Lên chức',
                input_hash: '0000000000000000000000000000000000000000000000000000000000000000',
              },
            }]);
          }
          return h.jsonRes(200, null);
        });

        await h.ctx.renderFindingsScreen(h.appRoot, 1);
        // Chuyển sang tab Chờ duyệt
        const propTab = h.appRoot.querySelectorAll('button[role="tab"]').find(b => b.textContent.includes('Chờ duyệt'));
        propTab.click();
        await h.tick(8);
        const text = h.appRoot.textContent;
        console.log(JSON.stringify({
          hasBadge: text.includes('Dựa trên bản cũ'),
          hasStaleBanner: text.includes('Đề xuất này có thể đã cũ'),
          hasRegenerate: text.includes('Soạn lại đề xuất'),
        }));
        """
    )
    assert res["hasBadge"] is True
    assert res["hasStaleBanner"] is True
    assert res["hasRegenerate"] is True


def test_ui_diff_paragraphs_lcs_alignment_and_counts() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js'],
        });
        const base26 = Array.from({ length: 26 }, (_, i) => `Đoạn gốc số ${i + 1}.`);
        const leftText = ['Đoạn chèn ở đầu.', ...base26].join('\n\n');
        const rightText = [...base26, 'Đoạn chèn ở cuối.'].join('\n\n');

        const diffCountTwoEnds = h.ctx._uiCountChangedParagraphs(leftText, rightText);
        const drawerNode = h.ctx._uiBuildDiffDrawerContent({
          leftLabel: 'Thẻ 1',
          rightLabel: 'Thẻ 2',
          leftText,
          rightText,
        });
        const cmpCount = drawerNode.querySelectorAll('.cmp').length;
        const drawerText = drawerNode.textContent;

        const midLeft = base26.join('\n\n');
        const midRightArr = base26.slice();
        midRightArr[12] = 'Đoạn gốc số 13 đã sửa một chữ.';
        const midDiffCount = h.ctx._uiCountChangedParagraphs(midLeft, midRightArr.join('\n\n'));

        console.log(JSON.stringify({
          diffCountTwoEnds,
          cmpCount,
          drawerText,
          midDiffCount,
        }));
        """
    )
    assert res["diffCountTwoEnds"] == 2
    assert res["cmpCount"] == 2
    assert "Đoạn 2–27 giống nhau" in res["drawerText"]
    assert res["midDiffCount"] == 1


def test_ui_editor_draft_mirror_left_marks_and_clear_on_actions() -> None:
    res = _run_ui_case(
        r"""
        const serverText = 'Đoạn một giữ nguyên.\n\nĐoạn hai gốc.\n\nĐoạn ba giữ nguyên.\n\nĐoạn bốn gốc.';
        const draftText = 'Đoạn một giữ nguyên.\n\nĐoạn hai sửa trong nháp.\n\nĐoạn ba giữ nguyên.\n\nĐoạn bốn sửa trong nháp.';
        function setupEditor() {
          const h = createHarness({
            initialStorage: {
              novelapp_chapter_draft_1: JSON.stringify({
                content: draftText,
                base_chapter_version_id: 10,
                saved_at: '2026-12-18T10:15:00+07:00',
                draft_token: 'tok-draft-1',
              }),
            },
            files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/world.js', 'web/js/writing_runs.js', 'web/js/outline_review.js', 'web/js/editor.js'],
          });
          h.setFetch(async (url) => {
            if (url === '/api/chapters/1') {
              return h.jsonRes(200, {
                id: 1, book_id: 1, number: 8, title: 'Tám', content: serverText,
                current_chapter_version_id: 10, updated_at: '2026-12-18T10:00:00+07:00',
              });
            }
            if (url === '/api/chapters/1/chapter_versions') {
              return h.jsonRes(200, [{ id: 10, content: serverText, source: 'manual', created_at: '2026-12-18T10:00:00+07:00' }]);
            }
            if (url.startsWith('/api/chapters/1/chapter_versions/')) {
              return h.jsonRes(200, { id: 10, content: serverText, source: 'manual', created_at: '2026-12-18T10:00:00+07:00' });
            }
            if (url === '/api/books/1') return h.jsonRes(200, { id: 1, title: 'Truyện' });
            if (url === '/api/books/1/chapters') return h.jsonRes(200, []);
            if (url === '/api/chapters/1/findings?status=open') return h.jsonRes(200, []);
            if (url === '/api/chapters/1/proposals') return h.jsonRes(200, []);
            if (url === '/api/chapters/1/chapter_context') return h.jsonRes(200, { chapter_id: 1, summary: '' });
            if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
            return h.jsonRes(200, []);
          });
          return h;
        }

        const hUse = setupEditor();
        await hUse.ctx.renderEditorScreen(hUse.appRoot, 1);
        const wrap = hUse.appRoot.querySelector('.editor-textarea-wrap');
        const ta = hUse.ctx._editorState.textarea;
        const mirror = hUse.appRoot.querySelector('.editor-draft-mirror');
        const initHasClass = wrap.classList.contains('has-draft-marks');
        const initHidden = mirror.hidden;
        const chgParas = hUse.appRoot.querySelectorAll('.para.is-chg').map(el => el.getAttribute('data-para-index'));

        ta.scrollTop = 180;
        ta.dispatchEvent({ type: 'scroll' });
        const syncedScrollTop = mirror.scrollTop;

        const useBtn = hUse.appRoot.querySelectorAll('button').find(b => b.textContent.includes('Dùng lại chữ chưa lưu'));
        useBtn.click();
        const afterUseHidden = mirror.hidden;
        const afterUseHasClass = wrap.classList.contains('has-draft-marks');

        const hDrop = setupEditor();
        await hDrop.ctx.renderEditorScreen(hDrop.appRoot, 1);
        const mirrorDrop = hDrop.appRoot.querySelector('.editor-draft-mirror');
        const wrapDrop = hDrop.appRoot.querySelector('.editor-textarea-wrap');
        const dropBtn = hDrop.appRoot.querySelectorAll('button').find(b => b.textContent.includes('Bỏ bản nháp'));
        dropBtn.click();
        const afterDropHidden = mirrorDrop.hidden;
        const afterDropHasClass = wrapDrop.classList.contains('has-draft-marks');

        console.log(JSON.stringify({
          initHasClass,
          initHidden,
          chgParas,
          syncedScrollTop,
          afterUseHidden,
          afterUseHasClass,
          afterDropHidden,
          afterDropHasClass,
        }));
        """
    )
    assert res["initHasClass"] is True
    assert res["initHidden"] is False
    assert res["chgParas"] == ["1", "3"]
    assert res["syncedScrollTop"] == 180
    assert res["afterUseHidden"] is True
    assert res["afterUseHasClass"] is False
    assert res["afterDropHidden"] is True
    assert res["afterDropHasClass"] is False


def test_ui_editor_leave_dialog_includes_chapter_number() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/world.js', 'web/js/writing_runs.js', 'web/js/outline_review.js', 'web/js/editor.js'],
        });
        h.setFetch(async (url) => {
          if (url === '/api/chapters/1') {
            return h.jsonRes(200, {
              id: 1, book_id: 1, number: 8, title: 'Tám', content: 'Chữ cũ.',
              current_chapter_version_id: 10, updated_at: '2026-12-18T10:00:00+07:00',
            });
          }
          if (url === '/api/chapters/1/chapter_versions') {
            return h.jsonRes(200, [{ id: 10, content: 'Chữ cũ.', source: 'manual', created_at: '2026-12-18T10:00:00+07:00' }]);
          }
          if (url.startsWith('/api/chapters/1/chapter_versions/')) {
            return h.jsonRes(200, { id: 10, content: 'Chữ cũ.', source: 'manual', created_at: '2026-12-18T10:00:00+07:00' });
          }
          if (url === '/api/books/1') return h.jsonRes(200, { id: 1, title: 'Truyện' });
          if (url === '/api/books/1/chapters') return h.jsonRes(200, []);
          if (url === '/api/chapters/1/findings?status=open') return h.jsonRes(200, []);
          if (url === '/api/chapters/1/proposals') return h.jsonRes(200, []);
          if (url === '/api/chapters/1/chapter_context') return h.jsonRes(200, { chapter_id: 1, summary: '' });
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          return h.jsonRes(200, []);
        });

        let capturedGuard = null;
        h.ctx.setBeforeLeaveGuard = (fn) => { capturedGuard = fn; };
        await h.ctx.renderEditorScreen(h.appRoot, 1);

        const ta = h.ctx._editorState.textarea;
        ta.value = 'Chữ mới chưa lưu.';
        ta.dispatchEvent({ type: 'input' });

        const dialogTexts = [];
        h.ctx._uiOpenDialog = (opts) => {
          dialogTexts.push(opts.title, opts.body);
          const stay = opts.actions.find(a => a.label === 'Ở lại');
          if (stay) stay.onClick();
        };
        await capturedGuard();

        console.log(JSON.stringify({
          title: dialogTexts[0] || '',
          body: dialogTexts[1] || '',
        }));
        """
    )
    assert "chương 8" in res["title"]
    assert "mở lại chương 8 sẽ thấy" in res["body"]
    assert "{n}" not in res["body"]
    assert "chương  sẽ" not in res["body"]


def test_ui_writing_runs_status_transition_rebuilds_outline_review() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/writing_runs.js', 'web/js/outline_review.js'],
        });
        let runStatus = 'outlining';
        h.setFetch(async (url) => {
          if (url === '/api/chapters/1') {
            return h.jsonRes(200, { id: 1, book_id: 1, number: 1, title: 'Mở đầu', content: '' });
          }
          if (url === '/api/writing_runs') {
            return h.jsonRes(200, [{ id: 5, chapter_id: 1, chapter_number: 1, chapter_title: 'Mở đầu', status: runStatus, direction: 'Mở' }]);
          }
          if (url === '/api/chapters/1/writing_runs') {
            return h.jsonRes(200, [{ id: 5, chapter_id: 1, chapter_number: 1, chapter_title: 'Mở đầu', status: runStatus, direction: 'Mở' }]);
          }
          if (url === '/api/writing_steps?chapter_id=1') {
            return h.jsonRes(200, [{ id: 9, writing_run_id: 5, role: 'outline', error: '' }]);
          }
          if (url === '/api/writing_steps/9') {
            return h.jsonRes(200, {
              id: 9,
              gate_results_json: [{
                result: 'pass',
                normalized_outline: {
                  opening_beat: { mode: 'action', setup: 'A', wants: 'B', outcome: 'C', aim: 'D' },
                  closing_beat: { mode: 'turn', text: 'Kết', aim: 'Mở' },
                  scenes: [{ title: 'Cảnh 1', summary: 'Gặp nhau.', pov: 'C-1', participants: ['C-1'], beats: ['Gặp'], time_of_day: 'morning', place: 'Bến đò', parallel: false }],
                },
              }],
            });
          }
          if (url === '/api/books/1/characters') return h.jsonRes(200, [{ id: 1, name: 'An', tier: 'main' }]);
          if (url === '/api/books/1/plot_threads') return h.jsonRes(200, []);
          if (url === '/api/books/1/address_terms') return h.jsonRes(200, []);
          if (url === '/api/books/1/setting_profile') return h.jsonRes(200, { pov_mode: 'third_limited' });
          if (url === '/api/books/1/foreshadows') return h.jsonRes(200, []);
          if (url === '/api/books/1/story_facts') return h.jsonRes(200, []);
          return h.jsonRes(200, []);
        });

        const runBox = h.doc.createElement('div');
        const outlineBox = h.doc.createElement('div');
        h.appRoot.appendChild(runBox);
        h.appRoot.appendChild(outlineBox);

        await h.ctx.renderOutlineReview(outlineBox, 1, runBox);
        await h.ctx.renderWritingRunBox(runBox, 1);
        await h.tick(4);
        const beforeText = outlineBox.textContent;

        runStatus = 'awaiting_outline_approval';
        h.ctx._syncWritingRunImmediate({
          id: 5, chapter_id: 1, chapter_number: 1, chapter_title: 'Mở đầu',
          status: 'awaiting_outline_approval', direction: 'Mở',
        });
        await h.tick(8);
        const afterImmediateText = outlineBox.textContent;

        console.log(JSON.stringify({
          beforeHasRunningText: beforeText.includes('Lượt viết đang chạy'),
          afterStillHasRunningText: afterImmediateText.includes('Lượt viết đang chạy'),
          afterHasApproveBtn: afterImmediateText.includes('Duyệt và viết'),
        }));
        """
    )
    assert res["beforeHasRunningText"] is True
    assert res["afterStillHasRunningText"] is False
    assert res["afterHasApproveBtn"] is True


def test_ui_outline_error_run_visibilitychange_keeps_direction_and_no_rebuild() -> None:
    res = _run_ui_case(
        r"""
        const h = createHarness({
          files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/writing_runs.js', 'web/js/outline_review.js'],
        });
        let outlineRunsFetches = 0;
        const errorRun = {
          id: 7,
          chapter_id: 1,
          chapter_number: 1,
          chapter_title: 'Mở đầu',
          status: 'error',
          failed_status: 'outlining',
          error: 'Đã dừng theo yêu cầu.',
          direction: 'Hướng cũ',
        };
        h.setFetch(async (url) => {
          if (url === '/api/chapters/1') {
            return h.jsonRes(200, { id: 1, book_id: 1, number: 1, title: 'Mở đầu', content: '' });
          }
          if (url === '/api/writing_runs') {
            return h.jsonRes(200, [errorRun]);
          }
          if (url === '/api/chapters/1/writing_runs') {
            outlineRunsFetches += 1;
            return h.jsonRes(200, [errorRun]);
          }
          return h.jsonRes(200, []);
        });

        const runBox = h.doc.createElement('div');
        const outlineBox = h.doc.createElement('div');
        h.appRoot.appendChild(runBox);
        h.appRoot.appendChild(outlineBox);

        await h.ctx.renderOutlineReview(outlineBox, 1, runBox);
        await h.ctx.renderWritingRunBox(runBox, 1);
        await h.tick(4);

        const dirBefore = outlineBox.querySelector('#outline-direction-input');
        dirBefore.value = 'Tác giả đang gõ định hướng chương 1.';
        dirBefore.dispatchEvent({ type: 'input' });

        outlineRunsFetches = 0;
        h.doc.hidden = false;
        h.doc.dispatchEvent({ type: 'visibilitychange' });
        await h.tick(8);
        h.ctx._syncWritingRunImmediate(Object.assign({}, errorRun));
        await h.tick(4);

        const dirAfterVisibility = outlineBox.querySelector('#outline-direction-input');
        const sameNodeAfterVisibility = dirAfterVisibility === dirBefore;
        const valueAfterVisibility = dirAfterVisibility ? dirAfterVisibility.value : '';
        const fetchesDuringVisibility = outlineRunsFetches;

        // Kể cả khi bảng AI buộc phải dựng lại trực tiếp ở trạng thái A, chữ đang gõ vẫn được giữ nguyên
        await h.ctx.renderOutlineReview(outlineBox, 1, runBox);
        const dirAfterForcedRebuild = outlineBox.querySelector('#outline-direction-input');
        const valueAfterForcedRebuild = dirAfterForcedRebuild ? dirAfterForcedRebuild.value : '';

        console.log(JSON.stringify({
          fetchesDuringVisibility,
          sameNodeAfterVisibility,
          valueAfterVisibility,
          valueAfterForcedRebuild,
        }));
        """
    )
    assert res["fetchesDuringVisibility"] == 0
    assert res["sameNodeAfterVisibility"] is True
    assert res["valueAfterVisibility"] == "Tác giả đang gõ định hướng chương 1."
    assert res["valueAfterForcedRebuild"] == "Tác giả đang gõ định hướng chương 1."
