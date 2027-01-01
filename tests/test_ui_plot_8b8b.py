"""Kiểm thử X2 cho GD8b-NV08b: Chạy mã JS thật của khu Cốt truyện trên JSON thật từ máy chủ thử."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from app.main import create_app
from app.storage import create_chapter, open_database, save_chapter_content
from app.world import open_plot_unit, set_chapter_plot_unit

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SAMPLE_PW = "Mat-khau-ui-8b8b!"

_NODE_SCRIPT = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const DATA = __DATA__;
const REPO = DATA.repoRoot;

class FakeClassList {
  constructor(el) { this.el = el; this._set = new Set(); }
  _syncFromAttr(val) { this._set = new Set(String(val || '').split(/\s+/).filter(Boolean)); }
  _syncToAttr() { this.el._attrs.class = Array.from(this._set).join(' '); }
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
  let rest = sel;
  const tagM = /^[a-zA-Z0-9_-]+/.exec(rest);
  if (tagM) {
    if (el.tagName !== tagM[0].toUpperCase()) return false;
    rest = rest.slice(tagM[0].length);
  }
  while (rest.length > 0) {
    if (rest[0] === '.') {
      const m = /^\.([a-zA-Z0-9_-]+)/.exec(rest);
      if (!m || !el.classList.contains(m[1])) return false;
      rest = rest.slice(m[0].length);
    } else if (rest[0] === '#') {
      const m = /^#([a-zA-Z0-9_-]+)/.exec(rest);
      if (!m || el.id !== m[1]) return false;
      rest = rest.slice(m[0].length);
    } else if (rest[0] === '[') {
      const m = /^\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]/.exec(rest);
      if (!m) return false;
      const av = el.getAttribute(m[1]);
      if (m[2] !== undefined ? av !== m[2] : (av === null || av === undefined)) return false;
      rest = rest.slice(m[0].length);
    } else {
      break;
    }
  }
  return true;
}

function matchSelector(el, selector) {
  return String(selector).split(',').some(part => {
    const tokens = part.trim().split(/\s+/).filter(Boolean);
    if (!tokens.length || !matchSimple(el, tokens[tokens.length - 1])) return false;
    let cur = el.parentNode;
    for (let i = tokens.length - 2; i >= 0; i -= 1) {
      let ok = false;
      while (cur && cur.nodeType === 1) {
        if (matchSimple(cur, tokens[i])) { ok = true; cur = cur.parentNode; break; }
        cur = cur.parentNode;
      }
      if (!ok) return false;
    }
    return true;
  });
}

class FakeNode {
  constructor(nodeType, text) {
    this.nodeType = nodeType;
    this._text = text || '';
    this.parentNode = null;
    this.childNodes = [];
  }
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v == null ? '' : v); }
  get nodeValue() { return this._text; }
  set nodeValue(v) { this._text = String(v == null ? '' : v); }
}

class FakeElement extends FakeNode {
  constructor(tag) {
    super(1, '');
    this.tagName = String(tag).toUpperCase();
    this._attrs = {};
    this.dataset = {};
    this.style = { setProperty(k, v) { this[k] = v; } };
    this.listeners = {};
    this.classList = new FakeClassList(this);
    this.isConnected = true;
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this._value = '';
    this.options = [];
  }
  get id() { return this._attrs.id || ''; }
  set id(v) { this._attrs.id = String(v); }
  get className() { return this._attrs.class || ''; }
  set className(v) { this._attrs.class = String(v || ''); this.classList._syncFromAttr(v); }
  get type() { return this._attrs.type || ''; }
  set type(v) { this._attrs.type = String(v); }
  get value() { return this._value; }
  set value(v) { this._value = v == null ? '' : String(v); }
  get children() { return this.childNodes.filter(c => c.nodeType === 1); }
  get childElementCount() { return this.children.length; }
  get textContent() {
    if (this.tagName === 'OPTION') return this.childNodes.map(c => c.textContent).join('');
    return this.childNodes.map(c => c.textContent).join('');
  }
  set textContent(v) {
    this.childNodes = [];
    if (v !== null && v !== undefined && String(v) !== '') {
      const t = new FakeNode(3, String(v));
      t.parentNode = this;
      this.childNodes.push(t);
    }
  }
  setAttribute(k, v) {
    this._attrs[k] = String(v);
    if (k === 'class') this.classList._syncFromAttr(v);
    if (k === 'id') this._attrs.id = String(v);
    if (k === 'hidden') this.hidden = true;
    if (k === 'value') this._value = String(v);
    if (k.startsWith('data-')) {
      const key = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      this.dataset[key] = String(v);
    }
  }
  getAttribute(k) {
    if (k === 'class') return this._attrs.class || null;
    return Object.prototype.hasOwnProperty.call(this._attrs, k) ? this._attrs[k] : null;
  }
  hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this._attrs, k); }
  removeAttribute(k) { delete this._attrs[k]; if (k === 'hidden') this.hidden = false; }
  appendChild(ch) {
    if (!ch) return ch;
    ch.parentNode = this;
    this.childNodes.push(ch);
    if (this.tagName === 'SELECT' && ch.tagName === 'OPTION') {
      this.options.push(ch);
      if (this.options.length === 1 && !this._value) this._value = ch._value;
      if (ch.selected) this._value = ch._value;
    }
    return ch;
  }
  append(...items) { for (const it of items) this.appendChild(typeof it === 'string' ? new FakeNode(3, it) : it); }
  replaceChildren(...items) {
    this.childNodes = [];
    if (this.tagName === 'SELECT') this.options = [];
    this.append(...items);
  }
  remove() {
    if (!this.parentNode) return;
    const idx = this.parentNode.childNodes.indexOf(this);
    if (idx >= 0) this.parentNode.childNodes.splice(idx, 1);
    this.parentNode = null;
  }
  addEventListener(type, fn) {
    if (!this.listeners[type]) this.listeners[type] = [];
    this.listeners[type].push(fn);
  }
  removeEventListener(type, fn) {
    if (!this.listeners[type]) return;
    this.listeners[type] = this.listeners[type].filter(f => f !== fn);
  }
  dispatchEvent(ev) {
    const e = Object.assign({ target: this, preventDefault() {}, stopPropagation() {} }, ev);
    const list = this.listeners[e.type] || [];
    for (const fn of list) fn.call(this, e);
  }
  click() {
    if (this.disabled) return;
    this.dispatchEvent({ type: 'click' });
    if (this.type === 'submit' && this.closest && this.closest('form')) {
      this.closest('form').dispatchEvent({ type: 'submit' });
    }
  }
  focus() { doc.activeElement = this; }
  blur() {}
  scrollIntoView() {}
  closest(sel) {
    let cur = this;
    while (cur && cur.nodeType === 1) {
      if (matchSelector(cur, sel)) return cur;
      cur = cur.parentNode;
    }
    return null;
  }
  matches(sel) { return matchSelector(this, sel); }
  contains(other) {
    let cur = other;
    while (cur) { if (cur === this) return true; cur = cur.parentNode; }
    return false;
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (node) => {
      for (const ch of node.childNodes || []) {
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
  getBoundingClientRect() { return { left: 10, top: 10, right: 100, bottom: 40, width: 90, height: 30 }; }
}

const body = new FakeElement('body');
const appRoot = new FakeElement('main'); appRoot.id = 'app-root';
const mbar = new FakeElement('div'); mbar.id = 'mbar';
const mbarTitle = new FakeElement('span'); mbarTitle.id = 'mbar-title'; mbar.appendChild(mbarTitle);
const nav = new FakeElement('nav'); nav.id = 'app-nav';
const shell = new FakeElement('div'); shell.id = 'app-shell';
const dialog = new FakeElement('div'); dialog.id = 'ui-dialog'; dialog.hidden = true;
const menu = new FakeElement('div'); menu.id = 'ui-menu'; menu.hidden = true;
const scrim = new FakeElement('div'); scrim.id = 'ui-scrim'; scrim.hidden = true;
const toast = new FakeElement('div'); toast.id = 'toast'; toast.hidden = true;
body.append(shell, mbar, nav, appRoot, dialog, menu, scrim, toast);

const doc = {
  body,
  activeElement: null,
  documentElement: { getAttribute: () => 'light', setAttribute: () => {} },
  createElement: (tag) => new FakeElement(tag),
  createElementNS: (_ns, tag) => new FakeElement(tag),
  createTextNode: (t) => new FakeNode(3, String(t)),
  getElementById: (id) => body.querySelector('#' + id),
  querySelector: (sel) => body.querySelector(sel),
  querySelectorAll: (sel) => body.querySelectorAll(sel),
  contains: (el) => body.contains(el),
  addEventListener: () => {},
  removeEventListener: () => {},
};

const lsMap = new Map();
const localStorage = {
  getItem: (k) => lsMap.has(k) ? lsMap.get(k) : null,
  setItem: (k, v) => lsMap.set(k, String(v)),
  removeItem: (k) => lsMap.delete(k),
};
const loc = { hash: '#/world/plot_units', search: '', pathname: '/', origin: 'http://test' };
const toasts = [];
const apiCalls = [];

const ctxObj = {
  console, setTimeout, clearTimeout, Date, Math, JSON, Number, String, Boolean, Array, Object, Set, Map, RegExp, Error, Promise,
  parseInt, parseFloat, isNaN, encodeURIComponent, decodeURIComponent,
  document: doc,
  localStorage,
  location: loc,
  navigator: { userAgent: 'node' },
  Event: function(t) { this.type = t; },
  KeyboardEvent: function(t, o) { Object.assign(this, { type: t }, o); },
  HTMLElement: FakeElement,
  Node: FakeNode,
};
ctxObj.window = ctxObj;
ctxObj.window.location = loc;
ctxObj.window.addEventListener = () => {};
ctxObj.window.removeEventListener = () => {};
ctxObj.window.matchMedia = () => ({ matches: false, addEventListener: () => {} });
ctxObj.window.getComputedStyle = () => ({});
ctxObj.history = { replaceState: () => {}, pushState: () => {} };

const vmCtx = vm.createContext(ctxObj);
for (const rel of [
  'web/js/ui_text.js',
  'web/js/api.js',
  'web/js/app.js',
  'web/js/world.js',
  'web/js/plot_ledger.js',
  'web/js/plot_units.js',
  'web/js/plot_threads.js',
]) {
  vm.runInContext(fs.readFileSync(path.join(REPO, rel), 'utf8'), vmCtx, { filename: rel });
}

ctxObj.showToast = (msg, opts) => { toasts.push({ msg, opts }); };

let lastJumpFactId = null;
let capturedForeshadowJump = null;
ctxObj.renderForeshadowsSubsection = async (el, _book, opts) => {
  capturedForeshadowJump = opts && opts.onJumpToFact;
  el.textContent = 'FORESHADOW_VIEW';
};
ctxObj.renderStoryFactsSubsection = async (el, _book, opts) => {
  lastJumpFactId = opts && opts.initialExpandedFactId;
  el.textContent = `FACT_VIEW_${lastJumpFactId || 'none'}`;
};
ctxObj.renderStoryEventsSubsection = async (el) => { el.textContent = 'EVENTS_VIEW'; };

let apiMock = null;
ctxObj.callApi = async (url, opts = {}) => {
  apiCalls.push({ url, method: opts.method || 'GET', body: opts.body || null });
  if (apiMock) return apiMock(url, opts);
  return [];
};

(async () => {
  const books = [{ id: DATA.bookId, title: DATA.bookTitle, deleted: 0 }];
  let unitsState = DATA.plotUnits.map(u => JSON.parse(JSON.stringify(u)));
  let threadsState = DATA.plotThreads.map(t => JSON.parse(JSON.stringify(t)));
  let healthState = JSON.parse(JSON.stringify(DATA.threadHealth));
  let sugByUnit = Object.assign({}, DATA.suggestions);

  apiMock = (url, opts) => {
    if (url === '/api/books') return books;
    if (url === `/api/books/${DATA.bookId}`) return { id: DATA.bookId, title: DATA.bookTitle, summary_so_far: 'Toàn truyện tóm tắt.' };
    if (url.includes('/plot_units/') && url.endsWith('/plan_suggestion') && (!opts.method || opts.method === 'GET')) {
      const id = Number(url.split('/')[3]);
      return sugByUnit[id] || null;
    }
    if (url.includes('/plan_review/keep')) return DATA.afterKeep;
    if (url.includes('/plot_units')) return unitsState;
    if (url.includes('/overview')) return DATA.overview;
    if (url.includes('/characters')) return DATA.characters;
    if (url.includes('/plot_thread_health')) return healthState;
    if (url.includes('/plot_threads')) return threadsState;
    if (url.includes('/foreshadows')) return DATA.foreshadows;
    if (url.includes('/close_report')) return { open_threads: [], opened_in_arc: 1, closed_in_arc: 1, open_major_debts: [] };
    return [];
  };

  // 1. Khung: 5 đường dẫn mở đúng thẻ con + thanh bên sáng đúng + nhảy Mạch ngầm -> Ai biết gì
  for (const h of ['#/world/plot_ledger', '#/world/plot_units', '#/world/plot_threads', '#/world/foreshadows', '#/world/story_facts']) {
    assert.strictEqual(ctxObj._getActiveNavKeyFromHash(h), 'plot_ledger', `Nav key sai ở ${h}`);
  }
  await ctxObj.renderWorldScreen(appRoot, 'foreshadows');
  assert.ok(appRoot.textContent.includes('FORESHADOW_VIEW'));
  assert.strictEqual(appRoot.querySelector('.next'), null, 'Mạch ngầm không có Việc tiếp theo');
  assert.ok(typeof capturedForeshadowJump === 'function');
  capturedForeshadowJump(42);
  assert.strictEqual(loc.hash, '#/world/story_facts');
  await ctxObj.renderWorldScreen(appRoot, 'story_facts');
  assert.ok(appRoot.textContent.includes('FACT_VIEW_42'), 'Ai biết gì phải mở đúng sự thật 42');
  assert.strictEqual(appRoot.querySelector('.next'), null, 'Ai biết gì không có Việc tiếp theo');

  // 2. Arc và hồi: thứ tự arc, nhóm đã đóng, act_number toàn sách, nội dung có <b> hiện chữ thường
  await ctxObj.renderWorldScreen(appRoot, 'plot_units');
  assert.ok(appRoot.textContent.includes(`Hồi ${DATA.secondArcFirstActNumber}`), 'act_number phải đếm trong cả sách');
  assert.ok(appRoot.textContent.includes('Arc đã đóng (1)'), 'Arc đã đóng phải gập chung');
  assert.ok(appRoot.textContent.includes('<b>chữ đậm</b>'), 'Nội dung có <b> phải hiện thành chữ nguyên văn');
  assert.ok(appRoot.textContent.includes('dàn ý chờ duyệt') || appRoot.textContent.includes('đã viết'), 'Chặng có dòng nhỏ trạng thái');
  assert.ok(appRoot.querySelector('[data-info="ah_sofar"]'), 'Tóm tắt tới nay phải có nút i ah_sofar');

  // Quét chữ + kiểm bộ thành phần 8b.1 trên Arc và hồi
  let scan = ctxObj._uiScanDisplayText(appRoot);
  assert.strictEqual(scan.ok, true, `Quét chữ Arc và hồi lỗi: ${JSON.stringify(scan.issues)}`);
  let audit = ctxObj._uiAuditKitDom(appRoot);
  assert.strictEqual(audit.fieldsMissingInfo, 0, `Ô thiếu nút i (arc): ${JSON.stringify(audit.missingInfoFields)}`);
  assert.strictEqual(audit.infoButtonsMissingKey, 0, `Nút i thiếu khóa (arc): ${JSON.stringify(audit.missingInfoKeys)}`);
  assert.strictEqual(audit.lockedButtonsMissingReason, 0, `Nút khóa thiếu lý do (arc): ${JSON.stringify(audit.missingLockReasons)}`);
  assert.strictEqual(audit.nestedButtons, 0, 'Không có nút lồng nút ở Arc và hồi');

  // 3. Hộp tác động khi sửa Kết ở tình thế: so hai danh sách với server trả về
  const activeAct = unitsState.find(u => u.id === DATA.activeActId);
  const actSpanMap = ctxObj._puBuildArcSpanMap(unitsState, DATA.overview).actSpanMap;
  const predicted = ctxObj._puPredictImpact(
    activeAct,
    Object.assign({}, activeAct, { end_state: 'Kết mới đổi hoàn toàn' }),
    actSpanMap.get(activeAct.id)
  );
  const predStages = predicted.impactedStages.map(s => s.line).sort();
  const serverStages = DATA.serverMarkedStages.slice().sort();
  assert.strictEqual(JSON.stringify(predStages), JSON.stringify(serverStages), `Danh sách chặng dự đoán phải trùng khớp 100% máy chủ: pred=${JSON.stringify(predStages)} server=${JSON.stringify(serverStages)}`);
  assert.strictEqual(Boolean(predicted.impactedOutline), DATA.serverMarkedOutline, 'Dàn ý chờ duyệt phải trùng khớp máy chủ');

  // 4. Kiểm hộp đổi số chương (kể cả sách 300 chương -> tối đa 12 dòng)
  const bigAct = Object.assign({}, activeAct, { planned_chapters: 300 });
  const bigSpan = {
    lo: 1,
    hi: 300,
    allRealNums: Array.from({ length: 300 }, (_, i) => i + 1),
    writtenNums: Array.from({ length: 290 }, (_, i) => i + 1),
  };
  ctxObj._puOpenCountDialog({ act: bigAct, parentArc: null, spanInfo: bigSpan, triggerBtn: null, onSaved: () => {} });
  assert.ok(dialog.querySelector('[data-info="ah_sync"]'), 'Hộp đổi số chương phải có nút i ah_sync');
  const countIn = doc.getElementById('ah-count-input');
  countIn.value = '305';
  countIn.dispatchEvent({ type: 'input' });
  assert.strictEqual(dialog.querySelectorAll('tbody tr').length, 12, 'Bảng đổi số chương 300 chương chỉ kê tối đa 12 dòng');
  countIn.value = '0';
  countIn.dispatchEvent({ type: 'input' });
  assert.ok(dialog.textContent.includes('Số chương dự kiến phải là số nguyên từ 1 trở lên'), 'Số 0 phải báo ah_count_invalid');
  assert.strictEqual(dialog.querySelector('.dlg-f .btn-primary').disabled, true, 'Số sai phải khóa nút');
  countIn.value = '200';
  countIn.dispatchEvent({ type: 'input' });
  assert.ok(dialog.textContent.includes('Hồi đã có 300 chương'), 'Số nhỏ hơn phải báo ah_count_below_written');
  countIn.value = '';
  countIn.dispatchEvent({ type: 'input' });
  assert.ok(dialog.querySelector('.dlg-f .btn-primary').textContent.includes('Bỏ số dự kiến'), 'Để trống phải đổi nhãn nút');
  ctxObj._uiCloseDialog(false, false);

  // 5. Nhận cả ba phần khi mục thứ 2 lỗi: dừng ở mục lỗi đầu tiên và báo lỗi
  {
    const errAct = unitsState.find(u => u.id === DATA.plannedActId);
    const prevMock = apiMock;
    let calls = [];
    toasts.length = 0;
    apiMock = (url, opts) => {
      if (url.includes('/plan_suggestion/accept')) {
        calls.push(opts.body.item.kind);
        if (opts.body.item.kind === 'cast') {
          const e = new Error('Lỗi vai');
          e.code = 'vh_cast_stale';
          throw e;
        }
        return { ok: true };
      }
      return prevMock(url, opts);
    };
    const sugCard = ctxObj._puBuildSplitActSuggestionCard({
      act: errAct,
      suggestion: sugByUnit[errAct.id],
      charById: new Map(DATA.characters.map(c => [c.id, c])),
      debtById: new Map(DATA.foreshadows.map(d => [d.id, d])),
      openRows: new Set(),
      editState: { key: null, draft: null },
      onStateChange: () => {},
      onReload: async () => {},
      onAcceptItem: (uid, item, value) => ctxObj.callApi(`/api/plot_units/${uid}/plan_suggestion/accept`, { method: 'POST', body: { item, value } }),
      onDismissItem: async () => ({}),
    });
    assert.ok(sugCard, 'Phải dựng được thẻ đề xuất 5 phần');
    assert.ok(!sugCard.textContent.includes(`C-${DATA.characters[0].id}`), 'Đề xuất AI không được lộ mã C-<id>');
    assert.ok(sugCard.textContent.includes('Thành'), 'Đề xuất AI phải đổi C-<id> sang tên nhân vật');
    sugCard.querySelectorAll('button').find(b => b.textContent.trim() === 'Nhận cả ba phần').click();
    await new Promise(r => setTimeout(r, 20));
    assert.deepStrictEqual(calls, ['stages', 'cast'], 'Nhận cả ba phần phải dừng đúng ở mục thứ 2 bị lỗi');
    assert.ok(toasts.length >= 1, 'Phải báo lỗi mục thứ 2');

    // Nhận cả ba phần khi hồi đã có chặng phải mở hộp xác nhận thay chặng trước khi gọi API
    calls = [];
    const withStagesAct = Object.assign({}, errAct, { stage_notes: 'Chặng 1 (1 chương): Cũ' });
    const sugCardReplace = ctxObj._puBuildSplitActSuggestionCard({
      act: withStagesAct,
      suggestion: sugByUnit[errAct.id],
      charById: new Map(DATA.characters.map(c => [c.id, c])),
      threadById: new Map(),
      debtById: new Map(DATA.foreshadows.map(d => [d.id, d])),
      openRows: new Set(),
      editState: { key: null, draft: null },
      onStateChange: () => {},
      onReload: async () => {},
      onAcceptItem: (uid, item, value) => ctxObj.callApi(`/api/plot_units/${uid}/plan_suggestion/accept`, { method: 'POST', body: { item, value } }),
      onDismissItem: async () => ({}),
    });
    sugCardReplace.querySelectorAll('button').find(b => b.textContent.trim() === 'Nhận cả ba phần').click();
    await new Promise(r => setTimeout(r, 10));
    assert.strictEqual(calls.length, 0, 'Chưa xác nhận thay chặng thì chưa được gọi accept');
    assert.ok(dialog.textContent.includes('Thay các chặng đang có?'), 'Phải hỏi xác nhận thay chặng');
    dialog.querySelectorAll('button').find(b => b.textContent === 'Thôi').click();
    assert.strictEqual(calls.length, 0);
    apiMock = prevMock;
  }

  // 6. Tuyến truyện: 3 nhóm, tuyến vừa quá hạn vừa đứng yên chỉ hiện 1 lần với 2 nhãn, dải vạch, gộp khoảng > 12 chương
  await ctxObj.renderWorldScreen(appRoot, 'plot_threads');
  assert.ok(appRoot.textContent.includes('Cần để ý ('), 'Phải có nhóm Cần để ý');
  assert.ok(appRoot.textContent.includes('Đang tiến bình thường ('), 'Phải có nhóm Đang tiến bình thường');
  assert.ok(appRoot.textContent.includes('Đã xong, tạm gác, thùng rác ('), 'Phải có nhóm gập cuối');
  const bothRow = appRoot.querySelector(`#pt-${DATA.bothThreadId}`);
  assert.ok(bothRow, 'Tuyến vừa quá hạn vừa đứng yên phải hiện');
  assert.strictEqual(appRoot.querySelectorAll(`#pt-${DATA.bothThreadId}`).length, 1, 'Chỉ hiện đúng 1 lần');
  assert.ok(bothRow.textContent.includes('quá chương đóng'), 'Phải có nhãn quá chương đóng');
  assert.ok(bothRow.textContent.includes('chương chưa tiến'), 'Phải có nhãn đứng yên');
  assert.ok(bothRow.querySelectorAll('svg.strip').length >= 1, 'Phải có dải vạch SVG');
  assert.strictEqual(ctxObj._ptFormatChapterList([1,2,3,4,5,6,7,8,9,10,11,12,15]), '1–12, 15');

  // Quét chữ + kiểm bộ thành phần 8b.1 trên Tuyến truyện
  scan = ctxObj._uiScanDisplayText(appRoot);
  assert.strictEqual(scan.ok, true, `Quét chữ Tuyến truyện lỗi: ${JSON.stringify(scan.issues)}`);
  audit = ctxObj._uiAuditKitDom(appRoot);
  assert.strictEqual(audit.fieldsMissingInfo, 0, `Ô thiếu nút i (threads): ${JSON.stringify(audit.missingInfoFields)}`);
  assert.strictEqual(audit.infoButtonsMissingKey, 0, `Nút i thiếu khóa (threads): ${JSON.stringify(audit.missingInfoKeys)}`);
  assert.strictEqual(audit.lockedButtonsMissingReason, 0, `Nút khóa thiếu lý do (threads): ${JSON.stringify(audit.missingLockReasons)}`);
  assert.strictEqual(audit.nestedButtons, 0, 'Không có nút lồng nút ở Tuyến truyện');

  // Kiểm liên kết Tuyến cha khi cha ở nhóm khác (Tuyến con trong Đang tiến bình thường trỏ về Tuyến cả hai trong Cần để ý)
  const childRow = appRoot.querySelector(`#pt-${DATA.childOfBothId}`);
  assert.ok(childRow, 'Phải có tuyến con của tuyến quá hạn');
  const jumpParentBtn = childRow.querySelectorAll('dl.kv button.link').find(b => b.textContent.includes('Tuyến cả hai'));
  assert.ok(jumpParentBtn, 'Tuyến cha ở nhóm khác phải là nút nhảy');
  jumpParentBtn.click();
  assert.strictEqual(appRoot.querySelector(`#pt-${DATA.bothThreadId}`).classList.contains('is-open'), true, 'Bấm Tuyến cha phải mở dòng cha');

  // Kiểm biểu mẫu thêm tuyến báo lỗi tại ô
  appRoot.querySelector('button').click();
  // Click nút "Thêm tuyến" ở đầu màn
  const addThreadBtn = appRoot.querySelectorAll('.pl-bar-acts button').find(b => b.textContent.includes('Thêm tuyến'));
  addThreadBtn.click();
  await new Promise(r => setTimeout(r, 10));
  const ptForm = appRoot.querySelector('form.pt-form');
  assert.ok(ptForm, 'Phải mở biểu mẫu thêm tuyến');
  const ptTitleIn = ptForm.querySelector('#pt-add-t');
  const ptOpenIn = ptForm.querySelector('#pt-add-o');
  ptTitleIn.value = ''; ptTitleIn.dispatchEvent({ type: 'input' });
  ptOpenIn.value = '0'; ptOpenIn.dispatchEvent({ type: 'input' });
  ptForm.dispatchEvent({ type: 'submit' });
  assert.ok(appRoot.textContent.includes('Tiêu đề không được để trống.'));
  assert.ok(appRoot.textContent.includes('Chương mở và chương đóng phải là số nguyên từ 1 trở lên'));

  // 7. Rời màn khi sửa dở phải hỏi xác nhận
  let confirmCalled = 0;
  const origConfirm = ctxObj._uiConfirm;
  ctxObj._uiConfirm = async () => { confirmCalled += 1; return false; };
  ptForm.querySelector('#pt-add-t').value = 'Đang gõ dở';
  ptForm.querySelector('#pt-add-t').dispatchEvent({ type: 'input' });
  const origSetGuard = ctxObj.setBeforeLeaveGuard;
  const origNav = ctxObj.navigateTo;
  let capturedGuard = null;
  let guardResult = null;
  ctxObj.setBeforeLeaveGuard = (fn) => { capturedGuard = fn; origSetGuard(fn); };
  await ctxObj.renderWorldScreen(appRoot, 'plot_threads');
  const addBtn2 = appRoot.querySelectorAll('.pl-bar-acts button').find(b => b.textContent.includes('Thêm tuyến'));
  addBtn2.click();
  await new Promise(r => setTimeout(r, 10));
  const f2 = appRoot.querySelector('form.pt-form');
  f2.querySelector('#pt-add-t').value = 'Đang gõ dở';
  f2.querySelector('#pt-add-t').dispatchEvent({ type: 'input' });
  ctxObj.navigateTo = async () => {
    guardResult = capturedGuard ? await capturedGuard() : true;
  };
  appRoot.querySelector('button.tab').click();
  await new Promise(r => setTimeout(r, 15));
  ctxObj.navigateTo = origNav;
  ctxObj.setBeforeLeaveGuard = origSetGuard;
  ctxObj._uiConfirm = origConfirm;
  assert.ok(confirmCalled >= 1 && guardResult === false, 'Rời thẻ con khi đang sửa dở tuyến phải hỏi xác nhận');

  // 8. Kiểm ĐỦ 10 điều kiện UI_TEXT.next.arc và 7 điều kiện UI_TEXT.next.threads (so cả câu đã điền biến)
  assert.strictEqual(
    ctxObj._uiSelectNext('arc', { editing: { n: 2 } }).text,
    'Bạn đang sửa kế hoạch hồi 2. Lưu xong, app đánh dấu những chỗ dựa trên phần cũ để bạn xem lại.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('arc', { needs_review: { list: 'Chặng 4 và dàn ý chương 9', n: 2, field: 'kết ở tình thế', first: 'dàn ý chương 9' } }).text,
    'Chặng 4 và dàn ý chương 9 cần xem lại vì kế hoạch hồi 2 vừa đổi phần kết ở tình thế.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('arc', { proposal: { unit: 'hồi 3' } }).text,
    'AI đã đề xuất cho hồi 3. Xem từng phần rồi nhận hoặc bỏ qua.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('arc', { cons_redo: { n: 1 } }).text,
    'Hồi 1 cần gộp lại: tóm tắt một chương trong hồi đã đổi sau lần gộp, nên các chương sau đang đọc bản tóm tắt cũ.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('arc', { cons_none: { n: 1 } }).text,
    'Hồi 1 đã đóng mà chưa gộp. Gộp để AI tóm lại hồi cho các chương sau đọc.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('arc', { plan_missing: { n: 3, what: 'các chặng và danh sách vai', c: 10 } }).text,
    'Hồi 3 chưa có các chặng và danh sách vai. Lập trước khi viết chương 10.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('arc', { close_suggested: { n: 2, reason: 'đã giải 2 trong 2 mạch ngầm chính' } }).text,
    'Hồi 2 đã giải 2 trong 2 mạch ngầm chính. Xem lại, rồi đóng hồi nếu việc của hồi đã xong.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('arc', { arc_close: { n: 1 } }).text,
    'Mọi hồi của arc 1 đã đóng. Đóng arc rồi gộp arc để AI tóm lại cả arc.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('arc', { empty: true }).text,
    'Chưa có arc hay hồi nào. Viết chương đầu thì app tự tạo arc 1 và hồi 1; muốn định hướng trước thì thêm một arc.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('arc', { nothing: { n: 2 } }).text,
    'Hồi 2 đang viết theo kế hoạch. Không có việc gì cần làm.'
  );

  assert.strictEqual(
    ctxObj._uiSelectNext('threads', { editing: { title: 'Món nợ' } }).text,
    'Bạn đang sửa tuyến "Món nợ". Lưu xong, bước Lập dàn ý nhận bản mới từ chương sau.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('threads', { overdue: { title: 'Món nợ', c: 7, next: 9 } }).text,
    'Tuyến "Món nợ" định khép ở chương 7 mà vẫn đang viết. Cho tuyến khép ở chương 9, dời chương đóng, hoặc đánh dấu đã xong.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('threads', { dormant_main: { title: 'Tuyến chính', k: 9, next: 12 } }).text,
    'Tuyến chính "Tuyến chính" đã 9 chương chưa tiến. Bước Lập dàn ý sẽ được dặn đẩy tuyến này ở chương 12; muốn để yên thì tạm gác.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('threads', { count: { k: 4, level: 'chính', cap: 3 } }).text,
    'Đang có 4 tuyến chính đang viết, nhiều hơn mức nên có (3). Cân nhắc gộp hay khép bớt một tuyến.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('threads', { dormant_sub: { title: 'Tuyến phụ', k: 41 } }).text,
    'Tuyến phụ "Tuyến phụ" đã 41 chương chưa tiến. Cho tuyến tiến, hoặc tạm gác nếu chưa cần.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('threads', { empty: true }).text,
    'Chưa có tuyến truyện nào. Thêm tuyến khi muốn AI giữ một mạch chuyện qua nhiều chương.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('threads', { nothing: true }).text,
    'Các tuyến đang tiến bình thường. Không có việc gì cần làm.'
  );

  // Mỗi ca có dữ liệu riêng. Điều khiển đúng thời điểm trả lời của máy chủ.
  const readApi = apiMock;
  const pause = () => new Promise(resolve => setTimeout(resolve, 5));
  const deferred = () => {
    let resolve;
    const promise = new Promise(done => { resolve = done; });
    return { promise, resolve };
  };
  const find = (selector, root = appRoot) => {
    const node = root.querySelector(selector);
    assert.ok(node, selector);
    return node;
  };
  const button = (label, root = appRoot) => {
    const node = root.querySelectorAll('button').find(b => b.textContent.trim() === label);
    assert.ok(node, label);
    return node;
  };
  const type = (selector, value) => {
    const input = find(selector);
    input.focus();
    input.value = value;
    input.dispatchEvent({ type: 'input' });
    return input;
  };
  const submit = form => form.dispatchEvent({ type: 'submit' });
  const id = DATA.activeActId;
  const planned = DATA.plannedActId;
  const row = () => find('#act-' + id);
  const editAct = async () => {
    button('Sửa kế hoạch hồi', row()).click();
    await pause();
  };
  const add = async label => {
    button(label, find('.pl-bar-acts')).click();
    await pause();
  };
  const failures = [];
  const check = async (name, run) => {
    unitsState = structuredClone(DATA.plotUnits);
    threadsState = structuredClone(DATA.plotThreads);
    sugByUnit = structuredClone(DATA.suggestions);
    const overview = structuredClone(DATA.overview);
    const act = unitsState.find(u => u.id === id);
    const span = overview.plot_units.find(u => u.id === id);
    const writes = [];
    let guard, question, popup, stale = false;
    const config = {
      act, span, overview, writes,
      leave: () => guard(),
      question: () => question,
      popup: () => popup,
      stale: () => { stale = true; },
    };
    ctxObj.setBeforeLeaveGuard = fn => { guard = fn; };
    ctxObj._uiConfirm = async opts => { question = opts; return !!config.discard; };
    ctxObj._uiOpenDialog = opts => { popup = opts; };
    ctxObj._uiCloseDialog = () => {};
    ctxObj._uiOpenMenu = (_, items) => { config.menu = items; };
    apiMock = async (url, opts) => {
      if (opts.method && opts.method !== 'GET') {
        writes.push({ url, ...opts });
        return config.write ? config.write(url, opts) : act;
      }
      if (config.fail && url.includes(config.fail)) throw new Error('Lỗi tải');
      if (config.wait && url.includes(config.wait)) await config.gate.promise;
      if (url.endsWith('/overview')) return overview;
      if (url.endsWith('/close_report')) return { open_threads: [{ title: config.report || 'Cũ' }] };
      return readApi(url, opts);
    };
    const options = { isStaleLoad: () => stale };
    config.units = () => ctxObj.renderPlotUnitsSubsection(appRoot, books[0], options);
    config.threads = () => ctxObj.renderPlotThreadsSubsection(appRoot, books[0], options);
    try {
      await run(config);
    } catch (err) {
      failures.push(name + ' ' + err.stack);
    }
  };

  await check('act_guard', async c => {
    await c.units();
    await editAct();
    type('#ah-end-' + id, 'Kết khác');
    assert.strictEqual(await c.leave(), false);
    assert.ok(c.question().title.includes('kế hoạch hồi 2'));
  });
  await check('impact', async c => {
    await c.units();
    await editAct();
    type('#ah-end-' + id, 'Kết khác');
    submit(find('form.pu-edit-box'));
    assert.strictEqual(c.popup()?.title, 'Lưu kế hoạch hồi 2?');
    assert.strictEqual(c.writes.length, 0);
  });
  await check('slow_act', async c => {
    const gate = deferred();
    c.write = () => gate.promise;
    c.discard = true;
    await c.units();
    await editAct();
    type('#ah-name-' + id, 'Hồi đổi tên');
    submit(find('form.pu-edit-box'));
    await add('Thêm arc');
    type('#pu-add-title', 'Giữ bản nháp');
    gate.resolve(c.act);
    await pause();
    assert.strictEqual(find('#pu-add-title').value, 'Giữ bản nháp');
  });
  for (const label of ['Thêm arc', 'Thêm hồi']) {
    await check('pending_' + label, async c => {
      await c.units();
      await add(label);
      const input = type('#pu-add-title', 'Chỉ tạo một lần');
      const gate = deferred();
      c.write = (_url, opts) => opts.method === 'POST' ? gate.promise : c.act;
      submit(input.closest('form'));
      try {
        button('Đổi số chương…', row()).click();
        const count = find('input', c.popup().bodyNode);
        count.value = '6';
        count.dispatchEvent({ type: 'input' });
        await c.popup().actions.at(-1).onClick();
        const next = find('#pu-add-title');
        assert.notStrictEqual(next, input);
        submit(next.closest('form'));
        assert.strictEqual(c.writes.filter(w => w.method === 'POST').length, 1);
        assert.ok(next.disabled);
      } finally {
        gate.resolve(c.act);
        await pause();
      }
    });
  }
  await check('slow_thread', async c => {
    const gate = deferred();
    c.write = () => gate.promise;
    c.discard = true;
    await c.threads();
    const edit = async tid => {
      const line = find('#pt-' + tid);
      if (!line.querySelector('button.btn-sm')) find('.srow-h', line).click();
      button('Sửa', line).click();
      await pause();
    };
    await edit(DATA.bothThreadId);
    type('#pt-e-' + DATA.bothThreadId + '-t', 'Đổi tuyến');
    submit(find('form.pt-form'));
    await edit(DATA.childOfBothId);
    const selector = '#pt-e-' + DATA.childOfBothId + '-q';
    type(selector, 'Đi đâu?');
    gate.resolve({});
    await pause();
    assert.strictEqual(find(selector).value, 'Đi đâu?');
    assert.strictEqual(doc.activeElement.id, find(selector).id);
  });
  await check('proposal_guard', async c => {
    await c.units();
    button('Sửa rồi nhận', find('#prop-' + planned)).click();
    await pause();
    assert.strictEqual(await c.leave(), true);
    type('#sug-' + planned + '-stages-ctrl', 'Chặng khác');
    assert.strictEqual(await c.leave(), false);
    assert.ok(c.question().title.includes('đề xuất của AI'));
    await add('Thêm arc');
    assert.strictEqual(find('#sug-' + planned + '-stages-ctrl').value, 'Chặng khác');
  });
  for (const mode of ['dirty', 'return', 'stay']) {
    await check('ai_' + mode, async c => {
      const gate = deferred();
      c.write = () => gate.promise;
      await c.units();
      button('AI chia chặng', row()).click();
      if (mode === 'return') await c.units();
      let field;
      if (mode === 'dirty') {
        await add('Thêm arc');
        field = type('#pu-add-title', 'Đang viết');
      }
      sugByUnit[id] = DATA.suggestions[planned];
      gate.resolve(sugByUnit[id]);
      await pause();
      if (field) assert.strictEqual(find('#pu-add-title') === field, true);
      else {
        assert.ok(find('#prop-' + id).textContent.includes('AI đề xuất cho hồi'));
        assert.ok(row().textContent.includes('Xem đề xuất'));
        assert.strictEqual(button('AI chia chặng', row()).disabled, false);
      }
    });
  }
  await check('retry_thread', async c => {
    c.write = (_, opts) => {
      if (opts.method === 'POST') return { id: 91 };
      if (c.writes.length === 2) throw new Error('Lỗi lưu');
      return { id: 91 };
    };
    await c.threads();
    await add('Thêm tuyến');
    type('#pt-add-t', 'Mưa');
    type('#pt-add-o', '4');
    submit(find('form.pt-form'));
    await pause();
    assert.strictEqual(c.writes[1]?.body.opened_chapter_number, 4);
    assert.strictEqual(find('#pt-add-t').value, 'Mưa');
    type('#pt-add-t', 'Mưa lớn');
    submit(find('form.pt-form'));
    await pause();
    assert.deepStrictEqual(c.writes.map(w => w.method), ['POST', 'PUT', 'PUT']);
    assert.strictEqual(c.writes[2].url, '/api/plot_threads/91');
    assert.strictEqual(c.writes[2].body.title, 'Mưa lớn');
    assert.strictEqual(c.writes[2].body.opened_chapter_number, 4);
  });
  await check('cancel_created_thread', async c => {
    c.discard = true;
    c.write = (_, opts) => {
      if (opts.method === 'PUT') throw new Error('Lỗi lưu');
      return { id: 91 };
    };
    await c.threads();
    await add('Thêm tuyến');
    type('#pt-add-t', 'Mưa');
    type('#pt-add-o', '4');
    submit(find('form.pt-form'));
    await pause();
    threadsState = [...threadsState, { ...threadsState[0], id: 91, title: 'Mưa', parent_id: null, status: 'active', deleted: 0 }];
    button('Thôi', find('form.pt-form')).click();
    await pause();
    assert.ok(!appRoot.querySelector('#pt-add-t'));
    assert.ok(find('#pt-91'), 'Tuyến đã tạo phải hiện sau khi bấm Thôi');
  });
  await check('next_no_active', async c => {
    unitsState = unitsState
      .filter(u => u.id === id || u.id === c.act.parent_id)
      .map(u => u.id === id ? { ...u, status: 'closed', consolidation_state: 'ok' } : { ...u, close_suggested: false });
    await c.units();
    assert.ok(find('.next').textContent.includes('Chưa có hồi nào đang viết.'));
    assert.ok(!find('.next').textContent.includes('đang viết theo kế hoạch'));
  });
  await check('count_outside', async c => {
    Object.assign(c.act, { planned_chapters: 1 });
    await c.units();
    button('Đổi số chương…', row()).click();
    const rows = find('tbody', c.popup().bodyNode).children;
    assert.ok(rows.length > 1, 'Dữ liệu phải có chương ngoài dự kiến');
    assert.ok(rows[0].textContent.includes('Giữ trong dự kiến'));
    assert.ok(rows.at(-1).textContent.includes('—'));
  });
  await check('reopen', async c => {
    await c.threads();
    button('Mở lại').click();
    await pause();
    assert.strictEqual(c.writes[0].body.status, 'active');
  });
  await check('undo_thread', async c => {
    await c.threads();
    button('Đánh dấu đã xong', find('#pt-' + DATA.bothThreadId)).click();
    await pause();
    const undo = toasts.at(-1).opts.onUndo;
    await c.threads();
    threadsState[0].title = 'Sau hoàn tác';
    await undo();
    assert.ok(appRoot.textContent.includes('Sau hoàn tác'));
  });
  await check('undo_count', async c => {
    await c.units();
    button('Đổi số chương…', row()).click();
    const popup = c.popup();
    const input = find('input', popup.bodyNode);
    input.value = '6';
    input.dispatchEvent({ type: 'input' });
    await popup.actions.at(-1).onClick();
    const undo = toasts.at(-1).opts.onUndo;
    await c.units();
    c.act.title = 'Sau hoàn tác';
    await undo();
    assert.ok(row().textContent.includes('Sau hoàn tác'));
  });
  for (const [screen, paths] of [['units', ['/plot_units', '/overview', '/characters', '/plot_threads', '/foreshadows']],
                                  ['threads', ['/plot_thread_health', '/plot_threads', '/overview']]]) {
    for (const path of paths) {
      await check('first_load_' + screen + path, async c => {
        c.fail = path;
        await c[screen]();
        assert.ok(appRoot.textContent.includes('Chưa tải được ' + (screen === 'units' ? 'arc và hồi.' : 'tuyến truyện.')));
        assert.ok(!appRoot.textContent.includes('Đang hiện bản'));
        assert.ok(!appRoot.querySelector('.next'));
        c.fail = null;
        button('Tải lại').click();
        await pause();
        assert.ok(appRoot.querySelector('.next'));
      });
    }
    await check('stale_' + screen, async c => {
      await c[screen]();
      const gate = deferred();
      c.wait = '/overview';
      c.gate = gate;
      const first = find('.next');
      if (screen === 'units') {
        button('Đóng hồi…', row()).click();
        c.popup().actions.at(-1).onClick();
      } else button('Mở lại').click();
      await pause();
      assert.strictEqual(c.writes.length, 1);
      c.stale();
      gate.resolve();
      await pause();
      assert.ok(first === find('.next'));
    });
  }
  await check('close_unwritten', async c => {
    c.act.awaiting_outline = null;
    c.act.stage_items[0].state = 'current';
    await c.units();
    button('Đóng hồi…', row()).click();
    assert.strictEqual(c.popup().title, 'Đóng hồi 2 khi chương 4 chưa viết?');
    await c.popup().actions.at(-1).onClick();
    assert.strictEqual(toasts.at(-1).msg, 'Đã đóng hồi 2. Chương mới sẽ thuộc hồi 3.');
    assert.strictEqual(toasts.at(-1).opts.undoLabel, 'Gộp hồi');
  });
  await check('close_planned_only', async c => {
    c.span.chapters.forEach(ch => { ch.has_text = true; });
    c.span.planned_chapter_numbers = [13, 14];
    await c.units();
    button('Đóng hồi…', row()).click();
    assert.strictEqual(c.popup().title, 'Đóng hồi 2?');
  });
  for (const mode of ['real', 'planned', 'active_empty', 'planned_empty']) {
    await check('missing_' + mode, async c => {
      unitsState = unitsState.filter(u => u.id === id || u.id === c.act.parent_id);
      if (mode !== 'real') c.span.chapters.forEach(ch => { ch.has_text = true; });
      if (mode === 'planned') c.span.planned_chapter_numbers = [13, 14];
      if (mode.endsWith('_empty')) c.span.planned_chapter_numbers = [];
      if (mode === 'planned_empty') {
        c.act.status = 'planned';
        c.span.chapters = [];
      }
      await c.units();
      const number = mode === 'real' ? 4 : mode === 'planned' ? c.span.planned_chapter_numbers[0] : 13;
      const expected = 'Hồi 2 chưa có danh sách vai.' +
        (mode === 'planned_empty' ? '' : ' Lập trước khi viết chương ' + number + '.');
      assert.strictEqual(find('.next-text').textContent, expected);
      assert.ok(row().textContent.includes('Hồi 2 chưa có danh sách vai.'));
      if (mode !== 'planned_empty') assert.ok(row().textContent.includes('Lập trước khi viết chương ' + number + ','));
      if (mode === 'planned_empty') assert.ok(!row().textContent.includes('Lập trước khi viết chương'));
    });
  }
  await check('outline_label', async c => {
    c.act.review_fields = ['end_state'];
    c.act.awaiting_outline.needs_review = true;
    await c.units();
    assert.ok(find('.next-text').textContent.startsWith('Dàn ý chương 4'));
  });
  await check('clean_stages', async c => {
    const raw = 'Chặng 1 (1 chương): C-' + DATA.characters[0].id + ' tới';
    sugByUnit[planned].stages.stages = [raw];
    c.act.stage_items[0].title = raw;
    await c.units();
    assert.ok(!/C-\d+/.test(appRoot.textContent));
    button('Sửa rồi nhận', find('#prop-' + planned)).click();
    await pause();
    assert.ok(find('#sug-' + planned + '-stages-ctrl').value.includes(DATA.characters[0].name));
    button('Nhận bản đã sửa').click();
    await pause();
    assert.strictEqual(c.writes[0].body.value.stages, undefined);
  });
  await check('keep_raw', async c => {
    const raw = 'C-' + DATA.characters[0].id + ' tới';
    c.act.purpose = raw;
    c.act.stage_notes = 'Chặng 1 (1 chương): ' + raw;
    await c.units();
    assert.ok(!row().textContent.includes(raw));
    await editAct();
    assert.ok(find('#ah-aim-' + id).value.includes(DATA.characters[0].name));
    assert.ok(find('#ah-stage-' + id).value.includes(DATA.characters[0].name));
    type('#ah-name-' + id, 'Tên khác');
    submit(find('form.pu-edit-box'));
    await pause();
    assert.strictEqual(c.writes[0].body.purpose, raw);
    assert.strictEqual(c.writes[0].body.stage_notes, c.act.stage_notes);
  });
  for (const mode of ['count', 'proposal']) {
    await check('pending_' + mode, async c => {
      const gate = deferred();
      c.write = async () => {
        await gate.promise;
        throw Object.assign(new Error('Lỗi thử'), { code: 'er_unknown' });
      };
      await c.units();
      let input;
      if (mode === 'count') {
        button('Đổi số chương…', row()).click();
        input = find('input', c.popup().bodyNode);
        input.value = '6';
        input.dispatchEvent({ type: 'input' });
        c.popup().actions.at(-1).onClick();
      } else {
        button('Sửa rồi nhận', find('#prop-' + planned)).click();
        await pause();
        input = type('#sug-' + planned + '-stages-ctrl', 'Chặng đang nhận');
        button('Nhận bản đã sửa').click();
      }
      await pause();
      const locked = input.disabled;
      gate.resolve();
      await pause();
      assert.strictEqual(c.writes.length, 1);
      assert.ok(locked);
      assert.ok(!input.disabled);
      assert.strictEqual(input.value, mode === 'count' ? '6' : 'Chặng đang nhận');
    });
  }
  await check('proposal_ai_dirty', async c => {
    const gate = deferred();
    c.write = () => gate.promise;
    await c.units();
    button('AI chia chặng', row()).click();
    button('Sửa rồi nhận', find('#prop-' + planned)).click();
    await pause();
    const field = type('#sug-' + planned + '-stages-ctrl', 'Gõ giữa lượt AI');
    gate.resolve(DATA.suggestions[planned]);
    await pause();
    assert.ok(field === find('#sug-' + planned + '-stages-ctrl'));
    assert.strictEqual(await c.leave(), false);
  });
  await check('action_during_reload', async c => {
    await c.threads();
    c.gate = deferred();
    c.wait = '/overview';
    button('Đánh dấu đã xong', find('#pt-' + DATA.bothThreadId)).click();
    await pause();
    const undo = toasts.at(-1).opts.onUndo();
    c.gate.resolve();
    await undo;
    assert.strictEqual(c.writes.length, 2);
    assert.strictEqual(c.writes[1].body.status, 'active');
  });
  for (const mode of ['arc', 'act', 'thread']) {
    await check('expand_' + mode, async c => {
      const text = 'Đoạn văn dài qua ba dòng. '.repeat(40);
      if (mode === 'thread') {
        threadsState.find(t => t.id === DATA.bothThreadId).content = text;
        await c.threads();
      } else {
        unitsState.find(u => u.level === mode && u.status === 'closed').summary = text;
        await c.units();
      }
      const p = appRoot.querySelectorAll('.clamp').find(el => el.textContent === text.trim());
      const view = p.parentNode;
      button('Xem thêm', view).click();
      assert.ok(view.classList.contains('is-full'));
      button('Thu gọn', view).click();
      assert.ok(!view.classList.contains('is-full'));
    });
  }
  await check('first_watch', async c => {
    vm.runInContext('_ptExpandedIds.clear()', vmCtx);
    await c.threads();
    const first = find('#pt-' + DATA.bothThreadId);
    assert.ok(!first.classList.contains('is-open'), 'Bấm mới mở');
    await add('Thêm tuyến');
    assert.ok(!find('#pt-' + DATA.bothThreadId).classList.contains('is-open'));
    assert.ok(find('#pt-add-p').classList.contains('input'));
  });
  await check('arc_header', async c => {
    unitsState[0].status = 'planned';
    await c.units();
    assert.ok(find('.arc-h h2').classList.contains('pl-title'));
    await add('Thêm hồi');
    assert.ok(find('#pu-add-parent').classList.contains('input'));
  });
  await check('error_after_success', async c => {
    await c.threads();
    c.fail = '/plot_thread_health';
    button('Mở lại').click();
    await pause();
    assert.ok(appRoot.textContent.includes('Đang hiện bản lúc'));
    assert.ok(find('#pt-' + DATA.bothThreadId).textContent.includes('quá chương đóng'));
    c.fail = null;
    button('Tải lại').click();
    await pause();
    assert.ok(!appRoot.textContent.includes('Đang hiện bản lúc'));
  });
  await check('count_note', async c => {
    await c.units();
    button('Đổi số chương…', row()).click();
    const box = c.popup().bodyNode;
    const input = find('input', box);
    input.value = '1';
    input.dispatchEvent({ type: 'input' });
    assert.ok(box.textContent.includes('Bỏ khỏi dự kiến'));
    assert.ok(!box.textContent.includes('Chương này chưa có gì'));
    input.value = '9999999999999999999999';
    input.dispatchEvent({ type: 'input' });
    assert.ok(box.textContent.includes('Số chương dự kiến phải là số nguyên'));
  });
  await check('count_gap', async c => {
    c.span.chapters = c.span.chapters.slice(0, 2);
    c.span.planned_chapter_numbers = [13, 14];
    await c.units();
    button('Đổi số chương…', row()).click();
    const box = c.popup().bodyNode;
    const input = find('input', box);
    input.value = '3';
    input.dispatchEvent({ type: 'input' });
    assert.ok(box.textContent.includes('Chương 14'));
    assert.ok(box.textContent.includes('Chương này chưa có gì'));
    assert.ok(find('.tbl-wrap .pu-count-tbl', box));
  });
  await check('stage_conflict', async c => {
    Object.assign(c.act, structuredClone(DATA.afterKeep));
    await c.units();
    button('Sửa chặng', row()).click();
    await pause();
    const field = find('.pu-stage-edit input');
    type('#' + field.id, 'Chặng đang sửa');
    unitsState = unitsState.map(u => u.id === id ? {...u, stage_notes: 'Chặng mới\n' + u.stage_notes} : u);
    button('Lưu', find('.pu-stage-edit')).click();
    await pause();
    assert.strictEqual(c.writes.length, 0);
    assert.ok(row().textContent.includes('Màn này đã cũ'));
    assert.strictEqual(find('#' + field.id).value, 'Chặng đang sửa');
  });
  await check('fold_split', async c => {
    sugByUnit[c.act.parent_id] = { task: 'split_arc', acts: [{ state: 'pending', title: 'Mưa' }] };
    await c.units();
    const first = () => find('.pu-arc-prop .srow-h');
    assert.strictEqual(first().getAttribute('aria-expanded'), 'true');
    first().click();
    await add('Thêm arc');
    assert.strictEqual(first().getAttribute('aria-expanded'), 'false');
    assert.ok(!find('.next-text').textContent.includes('kế hoạch hồi .'));
  });
  await check('fold_summary', async c => {
    await c.units();
    const summary = () => find('#pu-summary-h');
    summary().click();
    await add('Thêm hồi');
    assert.strictEqual(summary().getAttribute('aria-expanded'), 'true');
    assert.strictEqual(await c.leave(), true);
  });
  await check('fresh_report', async c => {
    await c.units();
    await pause();
    assert.ok(appRoot.textContent.includes('Cũ'));
    const arc = unitsState.find(u => u.level === 'arc' && u.status === 'closed');
    arc.status = 'active';
    await c.units();
    c.report = 'Báo cáo sau đóng lại';
    arc.status = 'closed';
    await c.units();
    await pause();
    assert.ok(appRoot.textContent.includes(c.report));
  });
  await check('only_trash', async c => {
    threadsState = threadsState.filter(t => t.deleted);
    await c.threads();
    assert.ok(button('Lấy lại'));
  });
  await check('closed_parent', async c => {
    threadsState.find(t => t.id === DATA.bothThreadId).status = 'done';
    await c.threads();
    const child = find('#pt-' + DATA.childOfBothId);
    button('Tuyến cả hai', child).click();
    assert.strictEqual(doc.activeElement.id, 'pt-' + DATA.bothThreadId + '-h');
  });
  await check('thread_last', async c => {
    const t = threadsState.find(t => t.id === DATA.childOfBothId);
    t.progress_chapter_numbers = [3];
    t.last_progress_chapter_number = 99;
    await c.threads();
    assert.ok(find('#pt-' + t.id).textContent.includes('gần nhất chương 3'));
  });
  await check('focus_thread', async c => {
    await c.threads();
    button('Sửa', find('#pt-' + DATA.childOfBothId)).click();
    await pause();
    const selector = '#pt-e-' + DATA.childOfBothId + '-q';
    type(selector, 'Còn tiếp?');
    button('Đánh dấu đã xong', find('#pt-' + DATA.bothThreadId)).click();
    await pause();
    assert.strictEqual(doc.activeElement.id, selector.slice(1));
    assert.strictEqual(find(selector).value, 'Còn tiếp?');
  });
  await check('next_length', async c => {
    unitsState = unitsState.filter(u => u.id === id || u.id === c.act.parent_id);
    Object.assign(c.act, { cast_json: { focus: [1] }, length_reminder: true, close_suggested: false });
    await c.units();
    const next = find('.next');
    assert.ok(next.textContent.includes('đã đủ số chương dự kiến'));
    find('button', next).click();
    await c.popup().actions.at(-1).onClick();
    assert.strictEqual(toasts.at(-1).msg, 'Đã đóng hồi 2. Chương mới sẽ thuộc hồi mới.');
    assert.strictEqual(toasts.at(-1).opts.undoLabel, 'Gộp hồi');
  });
  for (const label of ['Mở lại', 'Lấy lại', 'Đánh dấu đã xong', 'Nhận', 'Bỏ qua', 'Nhận hồi này']) {
    await check('double_' + label, async c => {
      const gate = deferred();
      c.write = () => gate.promise;
      if (label === 'Nhận hồi này') sugByUnit[c.act.parent_id] = {
        task: 'split_arc', acts: [{ state: 'pending', title: 'Mưa' }],
      };
      if (['Nhận', 'Bỏ qua', 'Nhận hồi này'].includes(label)) await c.units();
      else await c.threads();
      const target = button(label);
      target.click();
      target.click();
      await pause();
      gate.resolve({});
      await pause();
      assert.strictEqual(c.writes.length, 1);
    });
  }
  assert.ok(!failures.length, failures.join('\n'));
  console.log('OK_X2_PLOT');
})().catch(err => { console.error(err); process.exit(1); });
"""


def test_ui_plot_8b8b(tmp_path: Path) -> None:
    db_path = tmp_path / "ui_8b8b.db"
    app = create_app(database_path=db_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code in (200, 201, 204)

    book = client.post("/api/books", json={"title": "Sách thử cốt truyện"}).json()
    bid = book["id"]
    c1 = client.post(f"/api/books/{bid}/characters", json={"name": "Thành", "tier": "main"}).json()
    c2 = client.post(f"/api/books/{bid}/characters", json={"name": "Hạnh", "tier": "main"}).json()

    arc1 = client.post(f"/api/books/{bid}/plot_units", json={"level": "arc", "title": "Arc một"}).json()
    a1 = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc1["id"], "title": "Trước mùa nước", "planned_chapters": 2}).json()
    arc2 = client.post(f"/api/books/{bid}/plot_units", json={"level": "arc", "title": "Arc hai"}).json()
    a2 = client.post(
        f"/api/books/{bid}/plot_units",
        json={
            "level": "act",
            "parent_id": arc2["id"],
            "title": "Lũ về",
            "purpose": "<b>chữ đậm</b>",
            "end_state": "Kết cũ",
            "planned_chapters": 4,
            "stage_notes": "Chặng 1 (1 chương): Mưa đầu nguồn\nChặng 2 (1 chương): Lên đê\nChặng 3 (1 chương): Nước lớn",
        },
    ).json()
    a3 = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc2["id"], "title": "Sau lũ", "planned_chapters": 3}).json()

    conn = open_database(db_path)
    try:
        open_plot_unit(conn, a1["id"])
        for n in (1, 2):
            ch = create_chapter(conn, book_id=bid, number=n, title=f"C{n}")
            set_chapter_plot_unit(conn, ch["id"], a1["id"])
            save_chapter_content(conn, ch["id"], f"Chính văn {n}.")
        client.post(f"/api/plot_units/{a1['id']}/close")
        client.post(f"/api/plot_units/{arc1['id']}/close")

        open_plot_unit(conn, a2["id"])
        ch3 = create_chapter(conn, book_id=bid, number=3, title="C3")
        ch4 = create_chapter(conn, book_id=bid, number=4, title="C4")
        set_chapter_plot_unit(conn, ch3["id"], a2["id"])
        set_chapter_plot_unit(conn, ch4["id"], a2["id"])
        save_chapter_content(conn, ch3["id"], "Chính văn 3.")
        cur_run = conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
            "VALUES (?, '', 'awaiting_outline_approval', '2026-12-22T10:00:00Z')",
            (ch4["id"],),
        )
        writing_run_id = int(cur_run.lastrowid)
        conn.execute(
            "INSERT INTO writing_step (writing_run_id, role, input_json, gate_results_json, created_at) "
            "VALUES (?, 'outline', '{}', '[]', '2026-12-22T10:00:01Z')",
            (writing_run_id,),
        )
        conn.commit()
    finally:
        conn.close()

    # Dựng đề xuất 5 phần cho a3 (dùng cho test Nhận cả ba phần dừng ở lỗi)
    d_open = client.post(f"/api/books/{bid}/foreshadows", json={"label": "Túi vải", "content": "Chi tiết túi", "weight": "minor"}).json()
    sug_a3 = {
        "task": "split_act",
        "created_at": "2026-12-22T10:00:00Z",
        "invalid_item_count": 0,
        "stages": {"stages": ["Chặng 1 (1 chương): Nước rút"], "turn_stage": None, "state": "pending"},
        "cast": {"focus": [c1["id"]], "may_appear": [c2["id"]], "absent": [], "state": "pending"},
        "hidden_threads": [{"debt": d_open["id"], "label": "", "content": "", "action": "resolve", "category": "foreshadow", "seed": None, "twist": None, "state": "pending"}],
        "no_longer_fits": [{"debt": d_open["id"], "reason": f"Không hợp với C-{c1['id']}", "state": "pending"}],
        "act_revise": [{"field": "end_state", "value": "Kết mới từ AI", "reason": "Rõ hơn", "source": f"Hồi 2 · C-{c1['id']}", "state": "pending"}],
    }

    # Dựng các tuyến (1 tuyến vừa quá hạn vừa đứng yên, 1 bình thường, 1 đã xong, 1 thùng rác)
    t_both = client.post(f"/api/books/{bid}/plot_threads", json={"title": "Tuyến cả hai", "level": "main", "status": "active", "question": "Đi về đâu?"}).json()
    # Mở rộng tới chương 12 để tạo dormant + overdue đồng thời
    conn = open_database(db_path)
    try:
        for n in range(5, 13):
            ch = create_chapter(conn, book_id=bid, number=n, title=f"C{n}")
            save_chapter_content(conn, ch["id"], f"Chữ {n}.")
        conn.execute("UPDATE plot_thread SET opened_chapter_number = 1, last_progress_chapter_number = 1, closed_chapter_number = 5 WHERE id = ?", (t_both["id"],))
        conn.commit()
    finally:
        conn.close()
    t_child_of_both = client.post(
        f"/api/books/{bid}/plot_threads",
        json={"title": "Tuyến con bình thường", "parent_id": t_both["id"], "level": "sub", "status": "planned"},
    ).json()
    client.post(f"/api/books/{bid}/plot_threads", json={"title": "Tuyến bình thường", "level": "sub", "status": "planned"})
    client.post(f"/api/books/{bid}/plot_threads", json={"title": "Tuyến đã xong", "level": "sub", "status": "done"})
    t_trash = client.post(f"/api/books/{bid}/plot_threads", json={"title": "Tuyến thùng rác", "level": "sub", "status": "planned"}).json()
    client.delete(f"/api/plot_threads/{t_trash['id']}")

    # Kiểm danh sách dấu máy chủ thật khi đổi end_state của a2 (để so với _puPredictImpact)
    units_before = client.get(f"/api/books/{bid}/plot_units").json()
    ov = client.get(f"/api/books/{bid}/overview").json()
    upd_a2 = client.put(f"/api/plot_units/{a2['id']}", json={"end_state": "Kết mới đổi hoàn toàn"}).json()
    server_marked_stages = [s["line"] for s in upd_a2["stage_items"] if s["needs_review"]]
    server_marked_outline = bool(upd_a2["awaiting_outline"] and upd_a2["awaiting_outline"]["needs_review"])

    data = {
        "repoRoot": str(_REPO_ROOT),
        "bookId": bid,
        "bookTitle": book["title"],
        "plotUnits": units_before,
        "overview": ov,
        "characters": client.get(f"/api/books/{bid}/characters?include_deleted=true").json(),
        "plotThreads": client.get(f"/api/books/{bid}/plot_threads?include_deleted=true").json(),
        "threadHealth": client.get(f"/api/books/{bid}/plot_thread_health").json(),
        "foreshadows": client.get(f"/api/books/{bid}/foreshadows").json(),
        "suggestions": {a3["id"]: sug_a3},
        "activeActId": a2["id"],
        "plannedActId": a3["id"],
        "secondArcFirstActNumber": 2,
        "bothThreadId": t_both["id"],
        "childOfBothId": t_child_of_both["id"],
        "serverMarkedStages": server_marked_stages,
        "serverMarkedOutline": server_marked_outline,
        "afterKeep": upd_a2,
    }

    script = _NODE_SCRIPT.replace("__DATA__", json.dumps(data, ensure_ascii=False))
    script_path = tmp_path / "run_x2_plot.js"
    script_path.write_text(script, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(script_path)],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert proc.returncode == 0, f"Node lỗi:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "OK_X2_PLOT" in proc.stdout
