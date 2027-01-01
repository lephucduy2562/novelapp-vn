"""Kiểm thử X2 cho GD8b-NV08a: Chạy mã JS thật của khu Thế giới trên JSON thật từ máy chủ thử."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from app.main import create_app
from app.storage import create_chapter, open_database, save_chapter_content
from app.world.ledger_change import _insert_ledger_change_in_tx

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SAMPLE_PW = "Mat-khau-ui-8b8a!"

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
    this.style = { setProperty() {} };
    this.listeners = {};
    this.classList = new FakeClassList(this);
    this.isConnected = true;
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this._value = '';
    this.type = '';
    this.htmlFor = '';
    this.title = '';
  }
  get value() {
    if (this.tagName === 'SELECT' && !this._value) {
      const sel = this.options.find(o => o.selected);
      if (sel) return sel.value;
      if (this.options[0]) return this.options[0].value;
    }
    return this._value;
  }
  set value(v) {
    this._value = String(v == null ? '' : v);
    if (this.tagName === 'SELECT') {
      for (const o of this.options) o.selected = (o.value === this._value);
    }
  }
  get options() { return this.querySelectorAll('option'); }
  get selectedIndex() {
    const opts = this.options;
    const idx = opts.findIndex(o => o.selected || o.value === this._value);
    return idx >= 0 ? idx : 0;
  }
  get id() { return this._attrs.id || ''; }
  set id(v) { this._attrs.id = String(v); }
  get className() { return this._attrs.class || ''; }
  set className(v) { this.classList._syncFromAttr(v); this._attrs.class = Array.from(this.classList._set).join(' '); }
  get textContent() {
    if (this.tagName === 'TEXTAREA' || this.tagName === 'INPUT') return this._value;
    return this.childNodes.map(c => c.textContent).join('');
  }
  set textContent(v) {
    this.childNodes = [];
    if (v !== '' && v !== null && v !== undefined) this.appendChild(new FakeNode(3, String(v)));
  }
  get children() { return this.childNodes.filter(c => c.nodeType === 1); }
  get firstChild() { return this.childNodes[0] || null; }
  appendChild(child) {
    if (!child) return child;
    if (child.parentNode) {
      const idx = child.parentNode.childNodes.indexOf(child);
      if (idx >= 0) child.parentNode.childNodes.splice(idx, 1);
    }
    child.parentNode = this;
    this.childNodes.push(child);
    return child;
  }
  removeChild(child) {
    const idx = this.childNodes.indexOf(child);
    if (idx >= 0) { this.childNodes.splice(idx, 1); child.parentNode = null; }
    return child;
  }
  replaceChildren(...nodes) {
    this.childNodes = [];
    for (const n of nodes) {
      if (typeof n === 'string') this.appendChild(new FakeNode(3, n));
      else if (n) this.appendChild(n);
    }
  }
  setAttribute(k, v) {
    const s = String(v);
    this._attrs[k] = s;
    if (k === 'class') this.classList._syncFromAttr(s);
    if (k === 'id') this._attrs.id = s;
    if (k === 'for') this.htmlFor = s;
    if (k.startsWith('data-')) {
      const dk = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      this.dataset[dk] = s;
    }
  }
  getAttribute(k) {
    if (k === 'class') return this._attrs.class || '';
    if (k.startsWith('data-')) {
      const dk = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      if (Object.prototype.hasOwnProperty.call(this.dataset, dk)) return this.dataset[dk];
    }
    return Object.prototype.hasOwnProperty.call(this._attrs, k) ? this._attrs[k] : null;
  }
  removeAttribute(k) { delete this._attrs[k]; }
  hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this._attrs, k); }
  addEventListener(type, fn) {
    if (!this.listeners[type]) this.listeners[type] = [];
    this.listeners[type].push(fn);
  }
  removeEventListener(type, fn) {
    if (!this.listeners[type]) return;
    this.listeners[type] = this.listeners[type].filter(f => f !== fn);
  }
  dispatchEvent(ev) {
    const e = Object.assign({ target: this, currentTarget: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() {}, stopImmediatePropagation() {} }, ev);
    for (const fn of (this.listeners[e.type] || []).slice()) fn(e);
    return !e.defaultPrevented;
  }
  click() {
    this.dispatchEvent({ type: 'click' });
    if (this.tagName === 'BUTTON' && this.type === 'submit') {
      let cur = this.parentNode;
      while (cur) {
        if (cur.tagName === 'FORM') { cur.dispatchEvent({ type: 'submit' }); break; }
        cur = cur.parentNode;
      }
    }
  }
  focus() { doc.activeElement = this; this.dispatchEvent({ type: 'focus' }); }
  contains(node) {
    let cur = node;
    while (cur) { if (cur === this) return true; cur = cur.parentNode; }
    return false;
  }
  closest(sel) {
    let cur = this;
    while (cur && cur.nodeType === 1) { if (matchSelector(cur, sel)) return cur; cur = cur.parentNode; }
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => {
      for (const c of n.childNodes) {
        if (c.nodeType === 1) {
          if (matchSelector(c, sel)) out.push(c);
          walk(c);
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
const appRoot = new FakeElement('main');
appRoot.id = 'app-root';
const mbar = new FakeElement('div'); mbar.id = 'mbar';
const mbarTitle = new FakeElement('span'); mbarTitle.id = 'mbar-title'; mbar.appendChild(mbarTitle);
const nav = new FakeElement('nav'); nav.id = 'app-nav';
const shell = new FakeElement('div'); shell.id = 'app-shell';
const toastBox = new FakeElement('div'); toastBox.id = 'toast-container';
body.appendChild(shell);
body.appendChild(mbar);
body.appendChild(nav);
body.appendChild(appRoot);
body.appendChild(toastBox);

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

const loc = { hash: '#/world/setting_profile', search: '', pathname: '/', origin: 'http://test' };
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
  'web/js/lore_entries.js',
  'web/js/world_history.js',
  'web/js/plot_ledger.js',
]) {
  vm.runInContext(fs.readFileSync(path.join(REPO, rel), 'utf8'), vmCtx, { filename: rel });
}

ctxObj.showToast = (msg, opts) => { toasts.push({ msg, opts }); };
ctxObj.renderCharactersSubsection = async () => { ctxObj.lastSub = 'characters'; };
ctxObj.renderStoryEventsSubsection = async () => { ctxObj.lastSub = 'story_events'; };
ctxObj.renderPlotLedgerSubsection = async () => { ctxObj.lastSub = 'plot_ledger'; };

let apiMockHandler = null;
ctxObj.callApi = async (url, opts = {}) => {
  apiCalls.push({ url, method: opts.method || 'GET', body: opts.body || null });
  if (apiMockHandler) return apiMockHandler(url, opts);
  return [];
};

(async () => {
  // 1. Đường dẫn và tên màn updateTopbar cho 4 khu
  assert.strictEqual(ctxObj._isKnownRoute('#/world/lore_entries/12'), true);
  assert.strictEqual(ctxObj._isKnownRoute('#/world/lore_entries/trash'), true);
  assert.strictEqual(ctxObj._isKnownRoute('#/world/edit_history'), true);

  const books = [{ id: DATA.bookId, title: 'Sách thử thế giới', deleted: 0 }];
  apiMockHandler = (url) => {
    if (url === '/api/books') return books;
    if (url.includes('/setting_profile')) return DATA.profile;
    if (url.includes('/fixed_facts')) return DATA.facts;
    if (url.includes('/characters')) return DATA.characters;
    if (url.includes('/lore_entries')) return DATA.loreEntries;
    if (url.includes('/edit_history')) return DATA.editHistory;
    if (url.includes('/overview')) return DATA.overview;
    return [];
  };

  for (const [sub, expectedTitle] of [
    ['characters', 'Nhân vật'],
    ['address_terms', 'Nhân vật'],
    ['setting_profile', 'Thế giới'],
    ['lore_entries', 'Thế giới'],
    ['edit_history', 'Thế giới'],
    ['plot_ledger', 'Cốt truyện'],
    ['story_events', 'Biên niên'],
  ]) {
    await ctxObj.renderWorldScreen(appRoot, sub);
    assert.strictEqual(mbarTitle.textContent, expectedTitle, `Sai topbar cho ${sub}: ${mbarTitle.textContent}`);
  }

  // 2. Bối cảnh: xem, sửa, các báo lỗi 5.2.2 & 5.2.3, chuyển ngày 3/8/1971 -> 1971-08-03
  await ctxObj.renderWorldScreen(appRoot, 'setting_profile');
  assert.ok(appRoot.textContent.includes('3/8/1971'), 'Phải hiện ngày d/m/yyyy');
  assert.ok(appRoot.textContent.includes('năm Thiên Bảo thứ {n}'), 'Phải hiện cách ghi năm');
  assert.ok(appRoot.textContent.includes('13 điều'), 'Phải hiện số điều');
  assert.ok(appRoot.textContent.includes('Danh sách có 13 điều.'), 'Quá 12 điều phải cảnh báo cn_long');

  // Nút menu khóa ở đầu và cuối
  const menuBtns = appRoot.querySelectorAll('button[data-act="cn-menu"]');
  assert.strictEqual(menuBtns.length, 13);
  menuBtns[0].click();
  let menu = doc.getElementById('ui-menu');
  assert.ok(menu.textContent.includes('Đang ở đầu danh sách.'), 'Mục đầu phải khóa Đưa lên');
  menuBtns[menuBtns.length - 1].click();
  menu = doc.getElementById('ui-menu');
  assert.ok(menu.textContent.includes('Đang ở cuối danh sách.'), 'Mục cuối phải khóa Đưa xuống');

  // Ô thêm trống
  const cnAddBtn = appRoot.querySelector('button[data-act="cn-add"]');
  cnAddBtn.click();
  assert.ok(appRoot.textContent.includes('Gõ một câu trước khi thêm.'), 'Ô thêm trống phải báo cn_add_empty');

  // 12 điều chưa báo cn_long
  const facts12 = DATA.facts.filter(f => f.deleted === 0).slice(0, 12);
  const card12 = ctxObj._buildFixedFactsCard(DATA.bookId, facts12);
  assert.ok(!card12.textContent.includes('Danh sách có 12 điều.'), '12 điều chưa được báo cn_long');

  // Mở sửa hồ sơ bối cảnh & kiểm báo lỗi tại ô
  appRoot.querySelector('button[data-act="pf-edit"]').click();
  const pickAnswer = (field, value, checked = true) => {
    const input = appRoot.querySelector(`#pf-${field}-${value}`);
    input.checked = checked; input.dispatchEvent({ type: 'change' });
  };
  const povSel = appRoot.querySelector('#pf-pov');
  const calSel = appRoot.querySelector('#pf-cal');
  const dayIn = appRoot.querySelector('#pf-day');
  const yearIn = appRoot.querySelector('#pf-year');
  const tplIn = appRoot.querySelector('#pf-year-t');

  // Trung Hoa + Cận đại rồi đổi sang Việt Nam: ô Cận đại biến mất, câu thời về chưa chọn và app báo
  pickAnswer('cultural_sphere', 'east_asian_sinosphere');
  pickAnswer('temporal_era', 'early_modern_transitional');
  assert.strictEqual(appRoot.querySelector('#pf-temporal_era').querySelector('.q-a').textContent, 'Cận đại');
  pickAnswer('cultural_sphere', 'vn_indigenous');
  assert.strictEqual(appRoot.querySelector('#pf-temporal_era-early_modern_transitional'), null);
  assert.strictEqual(appRoot.querySelector('#pf-temporal_era').querySelector('.q-a').textContent, 'Chưa chọn');
  assert.ok(appRoot.textContent.includes('Truyện Việt Nam không chọn được Cận đại, nên'));
  assert.ok(appRoot.textContent.includes('Từ khoảng năm 1990 đến hiện tại.'));

  // VN + Thời xưa -> pf_vn_fictional, câu báo ở trên tự hết
  pickAnswer('temporal_era', 'pre_modern');
  assert.ok(!appRoot.textContent.includes('Truyện Việt Nam không chọn được Cận đại, nên'));
  assert.ok(appRoot.textContent.includes('Việt Nam xưa hư cấu.'));

  // Điều đặc biệt: chọn nhiều, "Không có" bỏ các ô khác, câu nhắc theo điều đã chọn
  const elementsAnswer = () => appRoot.querySelector('#pf-story_elements').querySelector('.q-a').textContent;
  const isOn = (value) => appRoot.querySelector(`#pf-story_elements-${value}`).checked;
  pickAnswer('story_elements', 'multi_world');
  pickAnswer('story_elements', 'transmigration');
  assert.strictEqual(elementsAnswer(), 'Xuyên không, Đi qua nhiều thế giới');
  assert.ok(appRoot.textContent.includes('Ba câu trên chọn theo thế giới gốc, nơi truyện bắt đầu.'));
  assert.ok(!appRoot.textContent.includes('Ba câu trên chọn theo nơi nhân vật tới sống.'));
  pickAnswer('story_elements', 'multi_world', false);
  assert.ok(appRoot.textContent.includes('Ba câu trên chọn theo nơi nhân vật tới sống.'));
  pickAnswer('story_elements', 'none');
  assert.strictEqual(elementsAnswer(), 'Không có');
  assert.ok(isOn('none') && !isOn('transmigration'));
  assert.ok(!appRoot.textContent.includes('Ba câu trên chọn theo'));
  pickAnswer('story_elements', 'system');
  assert.ok(isOn('system') && !isOn('none'));
  pickAnswer('story_elements', 'system', false);
  assert.strictEqual(elementsAnswer(), 'Chưa chọn');
  assert.strictEqual(appRoot.querySelector('#pf-story_elements-unknown'), null, 'Trang Bối cảnh không có ô để AI gợi ý');

  // Mỗi lúc chỉ mở một câu hỏi
  const heads = ['cultural_sphere', 'temporal_era'].map((f) => appRoot.querySelector(`#pf-${f}`));
  heads[0].click(); heads[1].click();
  assert.deepStrictEqual(heads.map((b) => b.getAttribute('aria-expanded')), ['false', 'true']);

  // Ngôi thứ hai -> pf_narr_unused
  povSel.value = 'second_person'; povSel.dispatchEvent({ type: 'change' });
  assert.ok(appRoot.textContent.includes('Ngôi thứ hai không dùng người kể.'));

  // Đổi sang Không lịch khi đang có dữ liệu -> pf_no_calendar_clears
  calSel.value = 'none'; calSel.dispatchEvent({ type: 'change' });
  assert.ok(appRoot.textContent.includes('Chọn "Không lịch" thì khi lưu, app bỏ ngày mở đầu và năm tự đặt.'));

  // Dương lịch: kiểm pf_day1_need, pf_day1_invalid, pf_year_need_both, pf_year_invalid, pf_year_tpl_invalid
  calSel.value = 'solar'; calSel.dispatchEvent({ type: 'change' });
  const pfForm = appRoot.querySelector('form.fb-edit');
  dayIn.value = ''; dayIn.dispatchEvent({ type: 'input' }); pfForm.dispatchEvent({ type: 'submit' });
  assert.ok(appRoot.textContent.includes('Dương lịch cần ngày mở đầu.'));
  dayIn.value = '31/2/2020'; dayIn.dispatchEvent({ type: 'input' }); pfForm.dispatchEvent({ type: 'submit' });
  assert.ok(appRoot.textContent.includes('Ngày mở đầu chưa đúng.'));
  dayIn.value = '3/8/1971'; dayIn.dispatchEvent({ type: 'input' });
  yearIn.value = '3'; yearIn.dispatchEvent({ type: 'input' });
  tplIn.value = ''; tplIn.dispatchEvent({ type: 'input' }); pfForm.dispatchEvent({ type: 'submit' });
  assert.ok(appRoot.textContent.includes('Năm tự đặt cần cả số năm và cách ghi năm.'));
  tplIn.value = 'năm {n}'; tplIn.dispatchEvent({ type: 'input' });
  yearIn.value = 'abc'; yearIn.dispatchEvent({ type: 'input' }); pfForm.dispatchEvent({ type: 'submit' });
  assert.ok(appRoot.textContent.includes('Năm tự đặt phải là một số nguyên'));
  yearIn.value = '3'; yearIn.dispatchEvent({ type: 'input' });
  tplIn.value = 'không có chỗ điền'; tplIn.dispatchEvent({ type: 'input' }); pfForm.dispatchEvent({ type: 'submit' });
  assert.ok(appRoot.textContent.includes('Cách ghi năm cần đúng một chỗ {n}'));

  // Gửi đúng 3/8/1971 -> 1971-08-03
  tplIn.value = 'năm Thiên Bảo thứ {n}'; tplIn.dispatchEvent({ type: 'input' });
  pickAnswer('story_elements', 'rebirth');
  apiCalls.length = 0;
  let capturedPut = null;
  apiMockHandler = (url, opts) => {
    if (opts.method === 'PUT' && url.includes('/setting_profile')) { capturedPut = opts.body; return Object.assign({}, DATA.profile, opts.body); }
    return [];
  };
  pfForm.dispatchEvent({ type: 'submit' });
  await new Promise(r => setTimeout(r, 10));
  assert.ok(capturedPut && capturedPut.calendar_start_date === '1971-08-03', 'Phải gửi ngày ISO 1971-08-03');
  assert.deepStrictEqual([...capturedPut.story_elements], ['rebirth']);

  // Kiểm pf_narr_none khi sách chưa có nhân vật
  const emptyCharCard = ctxObj._buildSettingProfileCard(DATA.bookId, DATA.profile, []);
  emptyCharCard.querySelector('button[data-act="pf-edit"]').click();
  assert.ok(emptyCharCard.textContent.includes('Sách chưa có nhân vật để chọn.'));

  // Kiểm đủ số nút "i" ở Bối cảnh
  const uiText = vm.runInContext('UI_TEXT', vmCtx);
  for (const k of ['pf_page','pf_culture','pf_era','pf_law','pf_elements','pf_pov','pf_narr','pf_cal','pf_day1','pf_year','pf_year_tpl','cn_page','lr_page','lr_title','lr_content','lr_parent','lr_tpl','lr_ai','lr_secret','hs_page']) {
    assert.ok(uiText.info[k], `Thiếu khóa info ${k}`);
  }

  // 3. Sổ thiết lập: 4 số đếm, tìm "ben do" -> "Bến Đò", khuôn chèn cuối, công tắc lỗi hoàn lại, mục cha điền sẵn, Biên niên, Thùng rác
  apiMockHandler = (url) => {
    if (url === '/api/books') return books;
    if (url.includes('/lore_entries')) return DATA.loreEntries;
    if (url.includes('/overview')) return DATA.overview;
    return [];
  };
  await ctxObj.renderWorldScreen(appRoot, 'lore_entries', String(DATA.chronicleEntryId));
  assert.ok(appRoot.textContent.includes('Biên niên thêm sau chương 1'), 'Phải hiện khung Biên niên');

  // Số đếm nằm ở các bộ lọc (không tính mục nhóm vào chưa có nội dung)
  const statNums = appRoot.querySelectorAll('[data-act="lore-filter"] small').map(b => Number(b.textContent));
  assert.strictEqual(statNums[0], DATA.activeLoreCount);
  assert.strictEqual(statNums[4], DATA.emptyLeafLoreCount);

  // Tìm không dấu "ben do" -> "Bến Đò", giữ mục cha "Địa danh"
  const qIn = appRoot.querySelector('#lr-q');
  qIn.value = 'ben do';
  qIn.dispatchEvent({ type: 'input' });
  const treeText = appRoot.querySelector('.tree').textContent;
  assert.ok(treeText.includes('Bến Đò') && treeText.includes('Địa danh'), 'Phải tìm ra Bến Đò và giữ mục cha Địa danh');
  qIn.value = ''; qIn.dispatchEvent({ type: 'input' });

  // Công tắc lưu lỗi hoàn lại chỗ cũ
  const swEl = appRoot.querySelector('.flags button[role="switch"]');
  const beforeChecked = swEl.getAttribute('aria-checked');
  apiMockHandler = (url, opts) => {
    if (opts.method === 'PUT') throw { code: 'er_unknown', detail: 'Lỗi giả lập' };
    if (url === '/api/books') return books;
    if (url.includes('/lore_entries')) return DATA.loreEntries;
    if (url.includes('/overview')) return DATA.overview;
    return [];
  };
  swEl.click();
  await new Promise(r => setTimeout(r, 15));
  assert.strictEqual(swEl.getAttribute('aria-checked'), beforeChecked, 'Công tắc lưu lỗi phải hoàn về chỗ cũ');

  // Kiểm mục cha điền sẵn đúng 3 trường hợp:
  // (a) từ mục thường -> cha của mục đó
  const benDoEntry = DATA.loreEntries.find(e => e.title === 'Bến Đò');
  const diaDanhEntry = DATA.loreEntries.find(e => e.title === 'Địa danh');
  await ctxObj.renderWorldScreen(appRoot, 'lore_entries', String(benDoEntry.id));
  appRoot.querySelector('button[data-act="lore-new"]').click();
  await new Promise(r => setTimeout(r, 15));
  assert.strictEqual(appRoot.querySelector('#lr-p').value, String(diaDanhEntry.id), 'Thêm từ mục thường phải điền sẵn cha của nó');

  // (b) từ mục nhóm -> chính mục nhóm đó
  await ctxObj.renderWorldScreen(appRoot, 'lore_entries', String(diaDanhEntry.id));
  appRoot.querySelector('button[data-act="lore-new"]').click();
  await new Promise(r => setTimeout(r, 15));
  assert.strictEqual(appRoot.querySelector('#lr-p').value, String(diaDanhEntry.id), 'Thêm từ mục nhóm phải điền sẵn chính nó');

  // (c) từ menu "Thêm mục con" -> mục đang mở
  await ctxObj.renderWorldScreen(appRoot, 'lore_entries', String(benDoEntry.id));
  appRoot.querySelector('button[data-act="lore-menu"]').click();
  const addChildMenuItem = doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.includes('Thêm mục con'));
  assert.ok(addChildMenuItem, 'Menu phải có mục Thêm mục con');
  addChildMenuItem.click();
  await new Promise(r => setTimeout(r, 15));
  assert.strictEqual(appRoot.querySelector('#lr-p').value, String(benDoEntry.id), 'Thêm mục con phải điền sẵn mục đang mở');

  // Thêm mục mới + khuôn chèn cuối không mất chữ
  apiMockHandler = (url) => {
    if (url === '/api/books') return books;
    if (url.includes('/lore_entries')) return DATA.loreEntries;
    if (url.includes('/overview')) return DATA.overview;
    return [];
  };
  appRoot.querySelector('button[data-act="lore-new"]').click();
  await new Promise(r => setTimeout(r, 15));
  const contentTa = appRoot.querySelector('#lr-c');
  contentTa.value = 'Dòng cũ'; contentTa.dispatchEvent({ type: 'input' });
  const noiChonBtn = appRoot.querySelectorAll('button[data-act="lore-tpl"]').find(b => b.dataset.k === 'Nơi chốn');
  assert.ok(noiChonBtn, 'Phải có nút khuôn Nơi chốn');
  noiChonBtn.click();
  assert.ok(contentTa.value.startsWith('Dòng cũ\nỞ đâu'), 'Khuôn phải chèn cuối và giữ chữ cũ');

  // Thùng rác: 1 dòng cho 1 nhánh, khóa Lấy lại khi mục cha ở thùng rác
  await ctxObj.renderWorldScreen(appRoot, 'lore_entries', 'trash');
  assert.ok(appRoot.textContent.includes('kèm 1 mục con'), 'Thùng rác phải ghi kèm mục con');
  const lockedTrashBtn = appRoot.querySelectorAll('button[aria-disabled="true"]').find(b => b.textContent.includes('Lấy lại'));
  assert.ok(lockedTrashBtn, 'Mục có cha ở thùng rác phải khóa nút Lấy lại');
  assert.ok(appRoot.textContent.includes('cũng đang ở thùng rác.'), 'Phải hiện lý do lr_restore_parent_first');

  // Mục ở thùng rác -> mở Thùng rác
  await ctxObj.renderWorldScreen(appRoot, 'lore_entries', String(DATA.trashedRootLoreId));
  assert.ok(appRoot.textContent.includes('Thùng rác của Sổ thiết lập'));

  // Mục không tồn tại -> mở mục đầu tiên
  await ctxObj.renderWorldScreen(appRoot, 'lore_entries', '999999');
  assert.ok(!appRoot.textContent.includes('Thùng rác của Sổ thiết lập'));

  // 4b. Không mất chữ đang gõ ở Điều luôn đúng (sửa sau kiểm lần 1, lỗi 3 và 4)
  const tick = () => new Promise(r => setTimeout(r, 15));
  const pickMenu = (label) => {
    const item = doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.includes(label));
    assert.ok(item, `Menu phải có mục ${label}`);
    item.click();
  };
  const realConfirm = ctxObj._uiConfirm;
  let asked = [];
  let confirmAnswer = false;
  ctxObj._uiConfirm = async (o) => { asked.push(o.title); return confirmAnswer; };
  let leaveGuard = null;
  const realSetGuard = ctxObj.setBeforeLeaveGuard;
  ctxObj.setBeforeLeaveGuard = (fn) => { leaveGuard = fn; realSetGuard(fn); };

  let liveFacts = JSON.parse(JSON.stringify(DATA.facts));
  let factPostDone = null;
  apiMockHandler = (url, opts) => {
    const method = opts.method || 'GET';
    if (url === '/api/books') return books;
    if (url.includes('/setting_profile')) return DATA.profile;
    if (url.includes('/characters')) return DATA.characters;
    if (method === 'POST' && url.endsWith('/fixed_facts')) {
      if (factPostDone) factPostDone();
      const position = liveFacts.filter(f => f.deleted === 0).length + 1;
      const f = { id: 9000 + position, content: opts.body.content, position, author_only: 0, deleted: 0 };
      liveFacts = liveFacts.concat([f]);
      return f;
    }
    if (url.includes('/fixed_facts')) return JSON.parse(JSON.stringify(liveFacts));
    return [];
  };
  const factMenu = (i) => appRoot.querySelectorAll('button[data-act="cn-menu"]')[i].click();
  const type = (sel, text) => {
    const el = appRoot.querySelector(sel);
    el.value = text;
    el.dispatchEvent({ type: 'input' });
  };

  await ctxObj.renderWorldScreen(appRoot, 'setting_profile');
  assert.strictEqual(await leaveGuard(), true, 'Chưa gõ gì thì rời màn không hỏi');
  assert.strictEqual(asked.length, 0);
  factMenu(0); pickMenu('Sửa'); await tick();
  // Mở để sửa mà chưa đổi chữ thì chuyển sang điều khác không hỏi (menu của điều đang sửa bị ẩn nên chỉ số 0 là điều 2)
  factMenu(0); pickMenu('Sửa'); await tick();
  assert.strictEqual(asked.length, 0, 'Chưa đổi chữ thì không hỏi');
  assert.ok(appRoot.textContent.includes('Sửa điều số 2'));
  type('#cn-e', 'CHỮ DỞ ĐIỀU HAI');
  confirmAnswer = false;
  factMenu(0); pickMenu('Sửa'); await tick();
  assert.deepStrictEqual(asked, ['Đang sửa điều số 2']);
  assert.strictEqual(appRoot.querySelector('#cn-e').value, 'CHỮ DỞ ĐIỀU HAI', 'Chọn Ở lại thì chữ còn nguyên');
  assert.ok(appRoot.textContent.includes('Sửa điều số 2'));
  // Việc với điều khác không làm mất chữ đang sửa
  for (const label of ['Đưa xuống', 'Bỏ vào thùng rác']) {
    factMenu(3); pickMenu(label); await tick();
    assert.strictEqual(appRoot.querySelector('#cn-e').value, 'CHỮ DỞ ĐIỀU HAI', `${label} điều khác không được mất chữ`);
  }
  confirmAnswer = true;
  factMenu(0); pickMenu('Sửa'); await tick();
  assert.strictEqual(asked.length, 2);
  assert.ok(appRoot.textContent.includes('Sửa điều số 1'), 'Chọn bỏ thì mở điều kia');
  assert.strictEqual(appRoot.querySelector('#cn-e').value, liveFacts.find(f => f.position === 1 && f.deleted === 0).content);
  appRoot.querySelector('button[data-act="cn-cancel"]').click();

  asked = []; confirmAnswer = false;
  type('#cn-add', 'Câu đang gõ dở');
  appRoot.querySelector('button[data-act="cn-trash"]').click();
  assert.strictEqual(appRoot.querySelector('#cn-add').value, 'Câu đang gõ dở', 'Mở Thùng rác không được mất chữ ở ô thêm');
  factMenu(2); pickMenu('Đưa xuống'); await tick();
  assert.strictEqual(appRoot.querySelector('#cn-add').value, 'Câu đang gõ dở', 'Đưa xuống không được mất chữ ở ô thêm');
  assert.strictEqual(await leaveGuard(), false, 'Ô thêm còn chữ thì rời màn phải hỏi');
  assert.deepStrictEqual(asked, ['Đang sửa một điều mới']);
  // Chữ gõ tiếp trong lúc chờ thêm không bị xóa; thêm xong thì ô trống và không hỏi nữa
  factPostDone = () => type('#cn-add', 'Câu gõ tiếp');
  appRoot.querySelector('button[data-act="cn-add"]').click(); await tick();
  assert.strictEqual(appRoot.querySelector('#cn-add').value, 'Câu gõ tiếp');
  factPostDone = null;
  appRoot.querySelector('button[data-act="cn-add"]').click(); await tick();
  assert.strictEqual(appRoot.querySelector('#cn-add').value, '');
  assert.deepStrictEqual(liveFacts.slice(-2).map(f => f.content), ['Câu đang gõ dở', 'Câu gõ tiếp']);
  asked = [];
  assert.strictEqual(await leaveGuard(), true);
  assert.strictEqual(asked.length, 0);

  // 4c. Hoàn tác trên câu báo của Sổ thiết lập (lỗi 5)
  let liveLore = JSON.parse(JSON.stringify(DATA.loreEntries));
  apiMockHandler = (url, opts) => {
    const method = opts.method || 'GET';
    const one = /^\/api\/lore_entries\/(\d+)(\/undelete)?$/.exec(url);
    if (one && (method === 'DELETE' || one[2])) {
      liveLore.find(e => e.id === Number(one[1])).deleted = method === 'DELETE' ? 1 : 0;
      return null;
    }
    if (url === '/api/books') return books;
    if (url.includes('/lore_entries')) return JSON.parse(JSON.stringify(liveLore));
    if (url.includes('/edit_history')) return DATA.editHistory;
    if (url.includes('/overview')) return DATA.overview;
    return [];
  };
  const trashBenDo = async () => {
    loc.hash = `#/world/lore_entries/${benDoEntry.id}`;
    await ctxObj.renderWorldScreen(appRoot, 'lore_entries', String(benDoEntry.id));
    appRoot.querySelector('button[data-act="lore-menu"]').click();
    pickMenu('Bỏ vào thùng rác');
    await tick();
    assert.ok(!appRoot.querySelector('.tree').textContent.includes('Bến Đò'));
    return toasts[toasts.length - 1].opts.onUndo;
  };
  // (a) đã sang Lịch sử sửa: lấy lại mục, không đổi đường dẫn, không vẽ lên màn đang mở
  let undo = await trashBenDo();
  loc.hash = '#/world/edit_history';
  await ctxObj.renderWorldScreen(appRoot, 'edit_history');
  const historyScreen = appRoot.children[0];
  await undo();
  assert.strictEqual(liveLore.find(e => e.id === benDoEntry.id).deleted, 0, 'Hoàn tác phải lấy lại mục');
  assert.strictEqual(loc.hash, '#/world/edit_history', 'Hoàn tác không được đổi đường dẫn của màn khác');
  assert.strictEqual(appRoot.children[0], historyScreen);
  // (a2) rời màn rồi mở lại Sổ thiết lập: cây của màn đang mở có lại mục
  undo = await trashBenDo();
  loc.hash = '#/world/lore_entries/trash';
  await ctxObj.renderWorldScreen(appRoot, 'lore_entries', 'trash');
  await undo();
  assert.ok(appRoot.querySelector('.tree').textContent.includes('Bến Đò'));
  assert.strictEqual(loc.hash, '#/world/lore_entries/trash');
  // (b) đang gõ dở mục mới: cây cập nhật, biểu mẫu giữ nguyên
  undo = await trashBenDo();
  appRoot.querySelector('button[data-act="lore-new"]').click(); await tick();
  type('#lr-t', 'Mục gõ dở');
  type('#lr-c', 'Nội dung gõ dở');
  await undo();
  assert.ok(appRoot.querySelector('.tree').textContent.includes('Bến Đò'), 'Cây phải có lại mục');
  assert.strictEqual(appRoot.querySelector('#lr-t').value, 'Mục gõ dở');
  assert.strictEqual(appRoot.querySelector('#lr-c').value, 'Nội dung gõ dở');
  // (c) không gõ dở gì: mở lại mục như trước
  undo = await trashBenDo();
  await undo();
  assert.strictEqual(appRoot.querySelector('.det-h h2').textContent, 'Bến Đò');
  assert.strictEqual(loc.hash, `#/world/lore_entries/${benDoEntry.id}`);
  ctxObj._uiConfirm = realConfirm;
  ctxObj.setBeforeLeaveGuard = realSetGuard;

  // 4. Lịch sử sửa: tên, tóm tắt, nguồn, 2 ngày khác năm, 3 trạng thái nút Khôi phục, XSS <b> thành chữ
  apiMockHandler = (url) => {
    if (url === '/api/books') return books;
    if (url.includes('/edit_history')) return DATA.editHistory;
    if (url.includes('/overview')) return DATA.overview;
    return [];
  };
  await ctxObj.renderWorldScreen(appRoot, 'edit_history');
  assert.ok(appRoot.textContent.includes('Khôi phục bản '), 'Phải có nguồn Khôi phục bản {date}');
  assert.ok(appRoot.textContent.includes('Lấy lại từ thùng rác'));
  assert.ok(appRoot.textContent.includes('Bỏ vào thùng rác'));
  assert.ok(appRoot.textContent.includes('Thêm mới'));

  // Kiểm 2 ngày khác năm (tạo dữ liệu ảo 1 năm trước)
  const lastYearLabel = ctxObj._worldFormatDayHeadingVi('2025-05-10T10:00:00Z', new Date('2026-12-22T06:00:00Z'));
  assert.ok(lastYearLabel.includes('2025'), `Khác năm phải ghi năm: ${lastYearLabel}`);

  // Mở từng dòng xem trước và sau -> nội dung có <b> hiện thành chữ nguyên văn (không tạo thẻ <b> trong .hs-two)
  const openBtns = appRoot.querySelectorAll('.hs-day .srow-h');
  assert.ok(openBtns.length >= 3);
  let sawOk = false, sawTrashed = false, sawSame = false, sawEscapedB = false;
  for (const btn of openBtns) {
    btn.click();
    const drw = btn.parentNode;
    const cmp = drw.querySelector('.hs-two');
    assert.strictEqual(cmp.querySelectorAll('b').length, 0, 'Không được tạo thẻ <b> từ nội dung người dùng');
    if (cmp.textContent.includes('<b>chữ đậm</b>')) sawEscapedB = true;
    const rBtn = drw.querySelector('button[data-act="hs-restore"]');
    if (rBtn) {
      if (rBtn.getAttribute('aria-disabled') === 'true') {
        if (drw.textContent.includes('Mục này đang ở thùng rác.')) sawTrashed = true;
        if (drw.textContent.includes('Bản trước này giống bản đang dùng.')) sawSame = true;
      } else {
        sawOk = true;
      }
    }
  }
  assert.ok(sawEscapedB, '<b>chữ đậm</b> phải hiện thành chữ nguyên văn trong dòng đang mở');
  assert.ok(sawOk && sawTrashed && sawSame, `Thiếu trạng thái nút Khôi phục: ok=${sawOk}, trashed=${sawTrashed}, same=${sawSame}`);

  // 5. Kiểm mọi luật UI_TEXT.next.world, next.lore, next.world_history (so cả câu đã điền biến)
  assert.strictEqual(
    ctxObj._uiSelectNext('world', { editing: { what: 'sửa hồ sơ bối cảnh' } }).text,
    'Bạn đang sửa hồ sơ bối cảnh. Lưu xong, AI dùng bản mới từ lần gọi sau; bản trước vào Lịch sử sửa.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('world', { profile_unset: { fields: 'Con người và nếp sống, Thời' } }).text,
    'Hồ sơ bối cảnh còn chưa chọn: Con người và nếp sống, Thời. Chọn đủ để AI biết người trong truyện xưng hô và dùng từ thế nào.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('world', { narrator_missing: { pov: 'Ngôi thứ nhất' } }).text,
    'Truyện kể ở Ngôi thứ nhất nhưng chưa có người kể. Chọn người kể để AI biết truyện bám theo ai.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('world', { canon_long: { k: 13 } }).text,
    'Danh sách "Điều luôn đúng" có 13 điều. Chuyển những điều chỉ cần ở vài chương sang Sổ thiết lập để AI nhớ chắc những điều còn lại.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('world', { canon_empty: true }).text,
    'Chưa có điều luôn đúng nào. Ghi vài điều AI không được viết trái suốt truyện, ví dụ tuổi, quan hệ họ hàng, chỗ ở của các nhân vật chính.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('world', {}).text,
    'Bối cảnh đã đủ để viết. Không có việc gì cần làm ở màn này.'
  );

  assert.strictEqual(
    ctxObj._uiSelectNext('lore', { editing: { what: 'sửa mục Bến Đò' } }).text,
    'Bạn đang sửa mục Bến Đò. Lưu xong, mục có hiệu lực từ lần gọi AI sau.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('lore', { trash_view: { k: 2 } }).text,
    'Thùng rác có 2 mục. Không có việc gì cần làm; lấy lại khi cần.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('lore', { empty: true }).text,
    'Sổ thiết lập còn trống. Ghi những điều AI cần biết về nơi chốn, nếp sống, đồ vật của truyện; mỗi điều một mục.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('lore', { ai_no_content: { title: 'Thuyền' } }).text,
    'Mục "Thuyền" đang gửi cho AI nhưng chưa có nội dung, nên AI chỉ biết cái tên. Viết vài câu cho mục này.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('lore', { chronicle_new: { k: 1, n: 8 } }).text,
    'Biên niên vừa thêm 1 nơi chốn mới sau chương 8. Xem lại, viết thêm nội dung để AI dùng được khi một cảnh diễn ra ở nơi ấy.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('lore', {}, { a: 3 }).text,
    'Sổ thiết lập không có việc gì cần làm. 3 mục đang gửi cho AI ở mọi chương.'
  );

  assert.strictEqual(
    ctxObj._uiSelectNext('world_history', { empty: true }).text,
    'Chưa có lần sửa nào. Mỗi lần bạn sửa thế giới, app giữ bản trước và bản sau ở đây.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('world_history', {}).text,
    'Mỗi lần sửa thế giới đều có bản trước và bản sau. Khôi phục một bản cũ cũng là một lần sửa, nên luôn quay lại được.'
  );

  // 6. Kiểm định dạng 5.4.2 của Lịch sử sửa
  assert.strictEqual(
    ctxObj._whFormatCalendarObject({
      calendar_kind: 'solar',
      calendar_start_date: '1971-08-03',
      custom_year_start: 3,
      custom_year_template: 'năm Thiên Bảo thứ {n}',
    }),
    'Dương lịch · 3/8/1971 · năm Thiên Bảo thứ 3'
  );
  assert.strictEqual(
    ctxObj._whGetRowTitle({
      target_table: 'setting_profile',
      field: 'calendar_kind',
      before: { calendar_kind: 'solar', calendar_start_date: '1971-08-01', custom_year_start: 3, custom_year_template: 'năm {n}' },
      after: { calendar_kind: 'solar', calendar_start_date: '1971-08-03', custom_year_start: 3, custom_year_template: 'năm {n}' },
    }),
    'Ngày mở đầu'
  );
  assert.strictEqual(
    ctxObj._whGetRowTitle({
      target_table: 'setting_profile',
      field: 'calendar_kind',
      before: { calendar_kind: 'none', calendar_start_date: null, custom_year_start: null, custom_year_template: null },
      after: { calendar_kind: 'solar', calendar_start_date: '1971-08-03', custom_year_start: null, custom_year_template: null },
    }),
    'Lịch'
  );
  assert.strictEqual(
    ctxObj._whGetSummaryText({
      target_table: 'lore_entry',
      field: 'always_include',
      action: 'update',
      before: 0,
      after: 1,
    }),
    'Luôn đưa vào AI: Tắt → Bật'
  );
  assert.strictEqual(
    ctxObj._whGetSummaryText({
      target_table: 'lore_entry',
      field: 'parent_id',
      action: 'update',
      before: null,
      after: 99,
      before_title: null,
      after_title: null,
    }),
    'Mục cha: (Gốc) → mục đã xóa hẳn'
  );

  // 7. Quét chữ và kiểm bộ thành phần 8b.1 (_uiScanDisplayText + _uiAuditKitDom) trên cả 3 màn
  const scanScreens = [
    ['setting_profile_view', async () => {
      apiMockHandler = (url) => {
        if (url === '/api/books') return books;
        if (url.includes('/setting_profile')) return DATA.profile;
        if (url.includes('/fixed_facts')) return DATA.facts;
        if (url.includes('/characters')) return DATA.characters;
        return [];
      };
      await ctxObj.renderWorldScreen(appRoot, 'setting_profile');
    }],
    ['setting_profile_edit', async () => {
      appRoot.querySelector('button[data-act="pf-edit"]').click();
    }],
    ['lore_entries_view', async () => {
      apiMockHandler = (url) => {
        if (url === '/api/books') return books;
        if (url.includes('/lore_entries')) return DATA.loreEntries;
        if (url.includes('/overview')) return DATA.overview;
        return [];
      };
      await ctxObj.renderWorldScreen(appRoot, 'lore_entries', String(DATA.chronicleEntryId));
    }],
    ['lore_entries_new', async () => {
      appRoot.querySelector('button[data-act="lore-new"]').click();
      await new Promise(r => setTimeout(r, 15));
    }],
    ['edit_history', async () => {
      apiMockHandler = (url) => {
        if (url === '/api/books') return books;
        if (url.includes('/edit_history')) return DATA.editHistory;
        if (url.includes('/overview')) return DATA.overview;
        return [];
      };
      await ctxObj.renderWorldScreen(appRoot, 'edit_history');
    }],
  ];
  for (const [label, fn] of scanScreens) {
    await fn();
    const scanRes = ctxObj._uiScanDisplayText(appRoot);
    assert.strictEqual(scanRes.ok, true, `Quét chữ 8b.1 lỗi ở ${label}: ${JSON.stringify(scanRes.issues)}`);
    const audit = ctxObj._uiAuditKitDom(appRoot);
    assert.strictEqual(audit.fieldsMissingInfo, 0, `Ô thiếu nút i ở ${label}: ${JSON.stringify(audit.missingInfoFields)}`);
    assert.strictEqual(audit.infoButtonsMissingKey, 0, `Nút i thiếu khóa ở ${label}: ${JSON.stringify(audit.missingInfoKeys)}`);
    assert.strictEqual(audit.lockedButtonsMissingReason, 0, `Nút khóa thiếu lý do ở ${label}: ${JSON.stringify(audit.missingLockReasons)}`);
    assert.strictEqual(audit.nestedButtons, 0, `Có nút lồng nút ở ${label}`);
  }

  // 8. Mục 5.0.2 & 5.0.3 của 8b.8b: Hoàn tác Điều luôn đúng + 4 ca sửa dở / mạng chậm
  // (5.0.2a) Bỏ điều luôn đúng -> rời màn -> quay lại -> gõ dở ô thêm -> bấm Hoàn tác -> danh sách cập nhật, chữ dở còn nguyên
  {
    const factsStore = DATA.facts.map(f => Object.assign({}, f));
    const targetFact = factsStore.find(f => f.deleted === 0);
    toasts.length = 0;
    apiMockHandler = (url, opts) => {
      if (url === '/api/books') return books;
      if (url.includes('/setting_profile')) return DATA.profile;
      if (url.includes('/characters')) return DATA.characters;
      if (url.includes('/lore_entries')) return DATA.loreEntries;
      if (url.includes('/overview')) return DATA.overview;
      if (url.includes(`/api/fixed_facts/${targetFact.id}/undelete`) && opts.method === 'POST') {
        targetFact.deleted = 0;
        return {};
      }
      if (url.includes(`/api/fixed_facts/${targetFact.id}`) && opts.method === 'DELETE') {
        targetFact.deleted = 1;
        return {};
      }
      if (url.includes('/fixed_facts')) return factsStore.map(f => Object.assign({}, f));
      return [];
    };
    loc.hash = '#/world/setting_profile';
    await ctxObj.renderWorldScreen(appRoot, 'setting_profile');
    const menuBtn = appRoot.querySelector(`button[data-act="cn-menu"][data-fact-id="${targetFact.id}"]`);
    assert.ok(menuBtn, 'Phải có nút menu cho điều luôn đúng');
    menuBtn.click();
    const trashItem = doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.includes('Bỏ vào thùng rác'));
    assert.ok(trashItem, 'Phải có mục Bỏ vào thùng rác');
    trashItem.click();
    await new Promise(r => setTimeout(r, 20));
    const undoToast = toasts.find(t => t.opts && typeof t.opts.onUndo === 'function');
    assert.ok(undoToast, 'Phải có toast Hoàn tác sau khi bỏ điều luôn đúng');

    // Rời màn sang lore_entries rồi quay lại setting_profile
    loc.hash = '#/world/lore_entries';
    await ctxObj.renderWorldScreen(appRoot, 'lore_entries');
    loc.hash = '#/world/setting_profile';
    await ctxObj.renderWorldScreen(appRoot, 'setting_profile');
    const addIn = appRoot.querySelector('#cn-add');
    addIn.value = 'Điều đang gõ dở';
    addIn.dispatchEvent({ type: 'input' });
    assert.ok(!appRoot.querySelector(`button[data-act="cn-menu"][data-fact-id="${targetFact.id}"]`), 'Điều đã bỏ chưa hiện lại trước Hoàn tác');

    await undoToast.opts.onUndo();
    await new Promise(r => setTimeout(r, 20));
    assert.ok(appRoot.querySelector(`button[data-act="cn-menu"][data-fact-id="${targetFact.id}"]`), 'Hoàn tác phải tải lại danh sách khi đang ở Bối cảnh');
    assert.strictEqual(appRoot.querySelector('#cn-add').value, 'Điều đang gõ dở', 'Chữ đang gõ dở ở ô thêm phải còn nguyên');

    // (5.0.2b) Bỏ điều -> rời sang lore_entries -> bấm Hoàn tác -> đường dẫn và màn không đổi
    toasts.length = 0;
    const menuBtn2 = appRoot.querySelector(`button[data-act="cn-menu"][data-fact-id="${targetFact.id}"]`);
    menuBtn2.click();
    doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.includes('Bỏ vào thùng rác')).click();
    await new Promise(r => setTimeout(r, 20));
    const undoToast2 = toasts.find(t => t.opts && typeof t.opts.onUndo === 'function');
    loc.hash = '#/world/lore_entries';
    await ctxObj.renderWorldScreen(appRoot, 'lore_entries');
    const loreBefore = appRoot.textContent;
    await undoToast2.opts.onUndo();
    await new Promise(r => setTimeout(r, 20));
    assert.strictEqual(loc.hash, '#/world/lore_entries', 'Hoàn tác ở màn khác không được đổi đường dẫn');
    assert.strictEqual(appRoot.textContent, loreBefore, 'Hoàn tác ở màn khác không được đổi nội dung màn');
  }

  // (5.0.3a) Đang sửa một điều mà mới chỉ gạt công tắc Bí mật, rồi mở điều khác thì vẫn hỏi
  {
    const factsStore = DATA.facts.filter(f => f.deleted === 0).slice(0, 3).map(f => Object.assign({}, f));
    const confirmCalls = [];
    const origConfirm = ctxObj._uiConfirm;
    ctxObj._uiConfirm = async (opts) => { confirmCalls.push(opts); return false; };
    apiMockHandler = (url) => {
      if (url === '/api/books') return books;
      if (url.includes('/setting_profile')) return DATA.profile;
      if (url.includes('/characters')) return DATA.characters;
      if (url.includes('/fixed_facts')) return factsStore;
      return [];
    };
    await ctxObj.renderWorldScreen(appRoot, 'setting_profile');
    appRoot.querySelector(`button[data-act="cn-menu"][data-fact-id="${factsStore[0].id}"]`).click();
    doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.trim() === 'Sửa').click();
    const secretSw = appRoot.querySelector('.fb-edit button[role="switch"]');
    assert.ok(secretSw, 'Phải có công tắc Bí mật trong biểu mẫu sửa điều');
    secretSw.click();
    appRoot.querySelector(`button[data-act="cn-menu"][data-fact-id="${factsStore[1].id}"]`).click();
    doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.trim() === 'Sửa').click();
    await new Promise(r => setTimeout(r, 10));
    ctxObj._uiConfirm = origConfirm;
    assert.ok(confirmCalls.length >= 1, 'Ca 5.0.3a: Gạt công tắc Bí mật rồi mở điều khác phải hỏi xác nhận');
  }

  // (5.0.3b) Lưu chậm một điều trong lúc mở sửa điều khác -> biểu mẫu và chữ của điều kia còn nguyên
  {
    const factsStore = DATA.facts.filter(f => f.deleted === 0).slice(0, 3).map(f => Object.assign({}, f));
    let resolvePut = null;
    const origConfirm = ctxObj._uiConfirm;
    ctxObj._uiConfirm = async () => true;
    apiMockHandler = (url, opts) => {
      if (url === '/api/books') return books;
      if (url.includes('/setting_profile')) return DATA.profile;
      if (url.includes('/characters')) return DATA.characters;
      if (url.includes(`/api/fixed_facts/${factsStore[0].id}`) && opts.method === 'PUT') {
        return new Promise((resolve) => { resolvePut = () => resolve(Object.assign({}, factsStore[0], opts.body)); });
      }
      if (url.includes('/fixed_facts')) return factsStore.map(f => Object.assign({}, f));
      return [];
    };
    await ctxObj.renderWorldScreen(appRoot, 'setting_profile');
    appRoot.querySelector(`button[data-act="cn-menu"][data-fact-id="${factsStore[0].id}"]`).click();
    doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.trim() === 'Sửa').click();
    const ta1 = appRoot.querySelector('#cn-e');
    ta1.value = 'Điều 1 sửa chậm';
    ta1.dispatchEvent({ type: 'input' });
    appRoot.querySelector('button[data-act="cn-save"]').click();
    await new Promise(r => setTimeout(r, 5));
    assert.ok(typeof resolvePut === 'function', 'PUT điều 1 phải đang chờ');

    // Trong lúc chờ lưu điều 1, mở sửa điều 2 và gõ chữ mới
    appRoot.querySelector(`button[data-act="cn-menu"][data-fact-id="${factsStore[1].id}"]`).click();
    doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.trim() === 'Sửa').click();
    await new Promise(r => setTimeout(r, 5));
    const ta2 = appRoot.querySelector('#cn-e');
    ta2.value = 'Chữ đang gõ ở điều 2';
    ta2.dispatchEvent({ type: 'input' });

    resolvePut();
    await new Promise(r => setTimeout(r, 25));
    ctxObj._uiConfirm = origConfirm;
    const taAfter = appRoot.querySelector('#cn-e');
    assert.ok(taAfter, 'Ca 5.0.3b: Biểu mẫu sửa điều 2 phải còn mở sau khi lưu chậm điều 1 xong');
    assert.strictEqual(taAfter.value, 'Chữ đang gõ ở điều 2', 'Ca 5.0.3b: Chữ đang gõ trong điều 2 phải còn nguyên');
  }

  // (5.0.3c) Thêm mục thiết lập khi mạng chậm rồi rời màn -> đường dẫn không bị kéo về mục mới
  {
    let resolvePost = null;
    apiMockHandler = (url, opts) => {
      if (url === '/api/books') return books;
      if (url.includes('/setting_profile')) return DATA.profile;
      if (url.includes('/characters')) return DATA.characters;
      if (url.includes('/overview')) return DATA.overview;
      if (url.includes('/lore_entries') && opts.method === 'POST') {
        return new Promise((resolve) => {
          resolvePost = () => resolve({ id: 9876, book_id: DATA.bookId, parent_id: null, title: 'Mục chậm', content: 'abc', always_include: 0, author_only: 0, deleted: 0, deleted_with_parent: 0 });
        });
      }
      if (url.includes('/lore_entries')) return DATA.loreEntries;
      return [];
    };
    loc.hash = '#/world/lore_entries';
    await ctxObj.renderWorldScreen(appRoot, 'lore_entries');
    appRoot.querySelector('button[data-act="lore-new"]').click();
    await new Promise(r => setTimeout(r, 10));
    const titleIn = appRoot.querySelector('#lr-t');
    titleIn.value = 'Mục chậm';
    titleIn.dispatchEvent({ type: 'input' });
    const lrForm = appRoot.querySelector('form.fb-edit');
    lrForm.dispatchEvent({ type: 'submit' });
    await new Promise(r => setTimeout(r, 5));
    assert.ok(typeof resolvePost === 'function', 'POST mục thiết lập phải đang chờ');

    loc.hash = '#/world/setting_profile';
    await ctxObj.renderWorldScreen(appRoot, 'setting_profile');
    resolvePost();
    await new Promise(r => setTimeout(r, 25));
    assert.strictEqual(loc.hash, '#/world/setting_profile', 'Ca 5.0.3c: Không được kéo đường dẫn về mục thiết lập mới khi đã rời màn');
  }

  // (5.0.3d) Bỏ mục thiết lập khi mạng chậm rồi rời màn -> đường dẫn không đổi
  {
    let resolveDel = null;
    apiMockHandler = (url, opts) => {
      if (url === '/api/books') return books;
      if (url.includes('/setting_profile')) return DATA.profile;
      if (url.includes('/characters')) return DATA.characters;
      if (url.includes('/overview')) return DATA.overview;
      if (url.includes(`/api/lore_entries/${DATA.chronicleEntryId}`) && opts.method === 'DELETE') {
        return new Promise((resolve) => { resolveDel = () => resolve({}); });
      }
      if (url.includes('/lore_entries')) return DATA.loreEntries;
      return [];
    };
    loc.hash = `#/world/lore_entries/${DATA.chronicleEntryId}`;
    await ctxObj.renderWorldScreen(appRoot, 'lore_entries', String(DATA.chronicleEntryId));
    appRoot.querySelector('button[data-act="lore-menu"]').click();
    doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.includes('Bỏ vào thùng rác')).click();
    await new Promise(r => setTimeout(r, 5));
    assert.ok(typeof resolveDel === 'function', 'DELETE mục thiết lập phải đang chờ');

    loc.hash = '#/world/setting_profile';
    await ctxObj.renderWorldScreen(appRoot, 'setting_profile');
    resolveDel();
    await new Promise(r => setTimeout(r, 25));
    assert.strictEqual(loc.hash, '#/world/setting_profile', 'Ca 5.0.3d: Không được đổi đường dẫn khi đã rời màn lúc đang xóa mục thiết lập');
  }

  console.log('OK_X2');
})().catch(err => { console.error(err); process.exit(1); });
"""


def test_ui_world_8b8a(tmp_path: Path) -> None:
    db_path = tmp_path / "ui_8b8a.db"
    app = create_app(database_path=db_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code in (200, 201, 204)

    book = client.post("/api/books", json={"title": "Sách thử thế giới"}).json()
    bid = book["id"]
    c1 = client.post(f"/api/books/{bid}/characters", json={"name": "Thành", "tier": "main"}).json()

    # Hồ sơ bối cảnh: dương lịch + năm tự đặt
    prof = client.put(
        f"/api/books/{bid}/setting_profile",
        json={
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
            "narrative_pov": "third_limited",
            "pov_character_id": c1["id"],
            "calendar_kind": "solar",
            "calendar_start_date": "1971-08-03",
            "custom_year_start": 3,
            "custom_year_template": "năm Thiên Bảo thứ {n}",
        },
    ).json()

    # 13 điều luôn đúng (1 bí mật, 1 điều sửa rồi khôi phục để có cả ok/same/trashed/restore)
    facts_ids = []
    for i in range(1, 14):
        f = client.post(
            f"/api/books/{bid}/fixed_facts",
            json={"content": f"Điều cố định số {i}.", "author_only": 1 if i == 7 else 0},
        ).json()
        facts_ids.append(f["id"])
    # Sửa -> về bản cũ (tạo dòng same), sửa -> bản khác (tạo dòng ok), bỏ 1 điều (tạo dòng trashed)
    client.put(f"/api/fixed_facts/{facts_ids[0]}", json={"content": "<b>chữ đậm</b>"})
    client.put(f"/api/fixed_facts/{facts_ids[0]}", json={"content": "Điều cố định số 1."})
    client.put(f"/api/fixed_facts/{facts_ids[1]}", json={"content": "Điều 2 đã sửa"})
    f_trashed = client.post(f"/api/books/{bid}/fixed_facts", json={"content": "Điều bỏ đi"}).json()
    client.put(f"/api/fixed_facts/{f_trashed['id']}", json={"content": "Điều bỏ đi sửa"})
    client.delete(f"/api/fixed_facts/{f_trashed['id']}")
    f_untrashed = client.post(f"/api/books/{bid}/fixed_facts", json={"content": "Điều lấy lại"}).json()
    client.delete(f"/api/fixed_facts/{f_untrashed['id']}")
    client.post(f"/api/fixed_facts/{f_untrashed['id']}/undelete")
    # Để đúng 13 điều đang dùng: bỏ bớt f_untrashed để còn đúng 13 điều
    client.delete(f"/api/fixed_facts/{f_untrashed['id']}")

    # Khôi phục một dòng lịch sử để có action=restore, field!=null
    hist_now = client.get(f"/api/books/{bid}/edit_history").json()
    ok_row = next(h for h in hist_now if h["restore_state"] == "ok")
    client.post(f"/api/books/{bid}/edit_history/restore", json={"id": ok_row["id"]})

    # Sổ thiết lập: mục nhóm, Bến Đò, mục AI chưa nội dung, 1 nhánh ở thùng rác (gồm 1 con riêng lẻ có cha ở thùng rác), 1 mục Biên niên
    g = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Địa danh", "content": ""}).json()
    client.post(f"/api/books/{bid}/lore_entries", json={"title": "Bến Đò", "content": "Bến cũ", "parent_id": g["id"], "always_include": 1})
    client.post(f"/api/books/{bid}/lore_entries", json={"title": "Thuyền nan", "content": "", "parent_id": g["id"], "always_include": 1})
    t_root = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Đình làng", "content": "Đình cũ", "parent_id": g["id"]}).json()
    t_child_sep = client.post(f"/api/books/{bid}/lore_entries", json={"title": "Giếng đình", "content": "Giếng đá", "parent_id": t_root["id"]}).json()
    # Xóa riêng con trước (deleted_with_parent=0) rồi xóa cha kèm 1 con khác để test cả kèm mục con lẫn khóa Lấy lại khi cha ở thùng rác
    client.delete(f"/api/lore_entries/{t_child_sep['id']}")
    client.post(f"/api/books/{bid}/lore_entries", json={"title": "Mái đình", "content": "Ngói cũ", "parent_id": t_root["id"]})
    client.delete(f"/api/lore_entries/{t_root['id']}")

    conn = open_database(db_path)
    try:
        ch = create_chapter(conn, book_id=bid, number=1, title="Mở đầu")
        cv = save_chapter_content(conn, ch["id"], "Chữ chương 1.")
        cur = conn.execute(
            "INSERT INTO lore_entry (book_id, parent_id, title, content, always_include, author_only, deleted, deleted_with_parent) "
            "VALUES (?, NULL, ?, ?, 0, 0, 0, 0)",
            (bid, "Xóm Bãi Trên", "Xóm cao"),
        )
        chron_id = int(cur.lastrowid)
        _insert_ledger_change_in_tx(
            conn, cv["id"], "lore_entry", chron_id, "insert", None,
            {"id": chron_id, "title": "Xóm Bãi Trên"}, origin="summarize",
        )
        conn.commit()
    finally:
        conn.close()

    data = {
        "repoRoot": str(_REPO_ROOT),
        "bookId": bid,
        "profile": prof,
        "facts": client.get(f"/api/books/{bid}/fixed_facts?include_deleted=true").json(),
        "characters": client.get(f"/api/books/{bid}/characters?include_deleted=true").json(),
        "loreEntries": client.get(f"/api/books/{bid}/lore_entries?include_deleted=true").json(),
        "editHistory": client.get(f"/api/books/{bid}/edit_history").json(),
        "overview": client.get(f"/api/books/{bid}/overview").json(),
        "chronicleEntryId": chron_id,
        "trashedRootLoreId": t_root["id"],
        "activeLoreCount": 4,
        "emptyLeafLoreCount": 1,
    }

    script = _NODE_SCRIPT.replace("__DATA__", json.dumps(data, ensure_ascii=False))
    script_path = tmp_path / "run_x2.js"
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
    assert "OK_X2" in proc.stdout
