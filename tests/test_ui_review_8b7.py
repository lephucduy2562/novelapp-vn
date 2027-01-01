"""Kiểm thử X2 cho GD8b-NV07: Chạy mã JS thật của trang Kiểm tra trên JSON thật từ máy chủ thử."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess

from fastapi.testclient import TestClient

from app.main import create_app
from app.storage import create_book, create_chapter, open_database, save_chapter_content
from app.storage.finding import create_finding
from app.world import create_address_term, create_character
from app.world.foreshadow import create_foreshadow
from app.world.ledger_change import _insert_ledger_change_in_tx
from app.world.plot_thread import create_plot_thread
from app.world.state_row import create_state_row

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SAMPLE_PW = "Mat-khau-ui-8b7!"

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
    this.style = {};
    this.listeners = {};
    this.classList = new FakeClassList(this);
    this.isConnected = true;
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this.value = '';
    this.type = '';
    this.htmlFor = '';
    this.title = '';
  }
  get id() { return this._attrs.id || ''; }
  set id(v) { this._attrs.id = String(v); }
  get className() { return this._attrs.class || ''; }
  set className(v) { this.classList._syncFromAttr(v); this._attrs.class = Array.from(this.classList._set).join(' '); }
  get textContent() {
    if (this.tagName === 'TEXTAREA' || this.tagName === 'INPUT') return this.value;
    return this.childNodes.map(c => c.textContent).join('');
  }
  set textContent(v) {
    this.childNodes = [];
    if (v !== '' && v !== null && v !== undefined) {
      this.appendChild(new FakeNode(3, String(v)));
    }
  }
  get innerHTML() { return ''; }
  set innerHTML(v) { this.childNodes = []; }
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
  insertBefore(child, ref) {
    if (!ref) return this.appendChild(child);
    const idx = this.childNodes.indexOf(ref);
    if (idx < 0) return this.appendChild(child);
    child.parentNode = this;
    this.childNodes.splice(idx, 0, child);
    return child;
  }
  replaceChildren(...nodes) {
    this.childNodes = [];
    for (const n of nodes) this.appendChild(n);
  }
  setAttribute(k, v) {
    this._attrs[k] = String(v);
    if (k === 'class') this.classList._syncFromAttr(v);
    if (k === 'id') this.id = v;
    if (k.startsWith('data-')) {
      const dk = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      this.dataset[dk] = String(v);
    }
  }
  getAttribute(k) {
    if (k === 'hidden') return this.hidden ? '' : null;
    if (k.startsWith('data-')) {
      const dk = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      if (Object.prototype.hasOwnProperty.call(this.dataset, dk)) return String(this.dataset[dk]);
    }
    return Object.prototype.hasOwnProperty.call(this._attrs, k) ? this._attrs[k] : null;
  }
  addEventListener(evt, fn) {
    if (!this.listeners[evt]) this.listeners[evt] = [];
    this.listeners[evt].push(fn);
  }
  click() {
    for (const fn of (this.listeners.click || [])) fn({ target: this, preventDefault() {}, stopPropagation() {} });
  }
  dispatchChange() {
    for (const fn of (this.listeners.change || [])) fn({ target: this, preventDefault() {} });
  }
  focus() {}
  scrollIntoView() {}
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
}

function isEffectivelyVisible(el) {
  let cur = el;
  while (cur && cur.nodeType === 1) {
    if (cur.hidden) return false;
    if (cur.classList && cur.classList.contains('hidden')) return false;
    if (cur.tagName === 'DETAILS' && cur.classList.contains('tech')) return false;
    cur = cur.parentNode;
  }
  return true;
}

function collectVisibleText(el) {
  if (!el) return '';
  if (el.nodeType === 3) return el.textContent;
  if (el.nodeType !== 1 || !isEffectivelyVisible(el)) return '';
  return el.childNodes.map(collectVisibleText).join(' ');
}

const body = new FakeElement('body');
const appRoot = new FakeElement('div');
appRoot.id = 'app-root';
body.appendChild(appRoot);

const toasts = [];
const apiCalls = [];
const navHistory = [];
let openDialogCfg = null;
let confirmAnswer = true;
const mockResponses = Object.assign({}, DATA.responses);

const sandbox = {
  console,
  setTimeout,
  clearTimeout,
  encodeURIComponent,
  Date,
  Math,
  Number,
  String,
  Boolean,
  Array,
  Object,
  Set,
  Map,
  RegExp,
  JSON,
  Promise,
  Error,
  document: {
    body,
    addEventListener() {},
    removeEventListener() {},
    documentElement: new FakeElement('html'),
    createElement: (t) => new FakeElement(t),
    createTextNode: (t) => new FakeNode(3, t),
    getElementById: (id) => id === 'app-root' ? appRoot : null,
    querySelector: (s) => body.querySelector(s),
    querySelectorAll: (s) => body.querySelectorAll(s),
  },
  window: {
    location: { hash: `#/chapters/${DATA.chLatestId}/findings` },
    innerWidth: 1360,
    addEventListener() {},
    removeEventListener() {},
  },
  location: { hash: `#/chapters/${DATA.chLatestId}/findings` },
  navigateTo(h) { navHistory.push(h); sandbox.window.location.hash = h; sandbox.location.hash = h; },
  _saveCurrentBookId() {},
  _setRailMode() {},
  _uiGetRouteToken: () => 1,
  _uiSyncScrim() {},
  _closeMobileDrawers() {},
  _uiCreateIcon: (sym, cls) => { const s = new FakeElement('span'); s.className = cls || 'ic'; s.dataset.icon = sym; return s; },
  _uiCreateInfoButton: (key, name) => {
    const b = new FakeElement('button');
    b.className = 'info-btn';
    b.dataset.info = key;
    b.setAttribute('aria-label', name || key);
    assert.ok(vm.runInContext('UI_TEXT.info', sandbox)[key], `Missing UI_TEXT.info.${key}`);
    return b;
  },
  _uiConfirm: async () => confirmAnswer,
  _uiOpenDialog: (cfg) => { openDialogCfg = cfg; },
  _uiCloseDialog: () => {},
  _uiRenderAskAi: () => new FakeElement('button'),
  _uiKeepFocus: (_root, redraw) => redraw(),
  setBeforeLeaveGuard: () => {},
  _uiAutoGrowTextarea() {},
  _sha256Hex: (s) => `hash:${s}`,
  formatDateTimeVi: (s) => String(s || ''),
  showToast: (msg, opt) => { toasts.push({ msg: String(msg), opt }); },
  callApi: async (url, opts) => {
    apiCalls.push({ url, method: (opts && opts.method) || 'GET', body: opts && opts.body });
    const method = (opts && opts.method) || 'GET';
    const key = `${method} ${url}`;
    if (Object.prototype.hasOwnProperty.call(mockResponses, key)) {
      const val = mockResponses[key];
      if (val && val.__throw) {
        const err = new Error(val.detail || 'err');
        err.code = val.code;
        err.params = val.params;
        err.proposal_id = val.proposal_id;
        throw err;
      }
      return val;
    }
    if (method === 'PUT' && url.startsWith('/api/findings/')) return { ok: true };
    if (method === 'POST' && url.endsWith('/undo')) return { undone_proposal_ids: DATA.batchPids, kept_proposal_ids: [] };
    if (method === 'POST' && url.endsWith('/accept')) return { status: 'accepted' };
    if (method === 'POST' && url.endsWith('/dismiss')) return { status: 'dismissed' };
    if (method === 'POST' && url.endsWith('/restore')) return { id: 999, ledger_notice: '' };
    if (method === 'POST' && url.endsWith('/chapter_versions')) return { id: 998, ledger_notice: '' };
    throw new Error(`Unexpected API call: ${key}`);
  },
  _uiRenderEmpty: ({ title }) => { const e = new FakeElement('div'); e.className = 'empty'; e.textContent = title; return e; },
  _uiBuildSketch: () => new FakeElement('img'),
  _uiRenderPageHead: (opts) => {
    const h = new FakeElement('header');
    h.className = 'page-head';
    const t = new FakeElement('h1'); t.textContent = opts.title || ''; h.appendChild(t);
    if (opts.infoKey) h.appendChild(sandbox._uiCreateInfoButton(opts.infoKey, opts.title));
    for (const a of (opts.actions || [])) h.appendChild(a);
    return h;
  },
  _uiRenderNextBar: (opts) => {
    const d = new FakeElement('div');
    d.className = 'next';
    const r = opts.rule || {};
    d.dataset.ruleId = r.id || '';
    const p = new FakeElement('p'); p.textContent = r.text || ''; d.appendChild(p);
    if (r.button) {
      const b = new FakeElement('button'); b.textContent = r.button; b.addEventListener('click', () => opts.onAction && opts.onAction(r, b)); d.appendChild(b);
    }
    return d;
  },
};

vm.createContext(sandbox);
for (const rel of [
  'web/js/ui_text.js',
  'web/js/editor.js',
  'web/js/foreshadows.js',
  'web/js/story_facts.js',
  'web/js/findings.js',
]) {
  const code = fs.readFileSync(path.join(REPO, rel), 'utf8');
  vm.runInContext(code, sandbox, { filename: rel });
}

(async () => {
  // 1. Mở trang Kiểm tra chương mới nhất ở thẻ Phát hiện
  await sandbox.renderFindingsScreen(appRoot, DATA.chLatestId, { tab: 'findings' });

  // Cột chương: thứ tự mới nhất trước, dòng phụ đúng kt_ch_*
  const chRows = appRoot.querySelectorAll('.kt-chs .kt-ch');
  assert.strictEqual(chRows.length, 2, 'Phải hiện đúng 2 chương có chữ');
  assert.ok(chRows[0].textContent.includes(`${DATA.chLatestNum}. `), 'Chương mới nhất đứng đầu');
  assert.ok(chRows[0].textContent.includes('chỗ máy thấy'), 'Dòng phụ có kt_ch_findings');
  assert.ok(chRows[1].textContent.includes('Sửa văn chưa đạt'), 'Chương cũ hiện Sửa văn chưa đạt');

  // Lọc Cần sửa lại
  const fixBtn = appRoot.querySelectorAll('.kt-chs button').find(b => b.textContent === 'Cần sửa lại');
  assert.ok(fixBtn);
  fixBtn.click();
  const filteredRows = appRoot.querySelectorAll('.kt-chs .kt-ch');
  assert.strictEqual(filteredRows.length, 1, 'Lọc Cần sửa lại chỉ giữ chương có REFINE_UNRESOLVED hoặc block');

  // Phát hiện: việc chính mức cao nhất, bỏ qua ghi chú đã sửa khỏi số đếm tab
  const fTab = appRoot.querySelector('.tabs button[data-tab="findings"]');
  assert.ok(fTab.textContent.includes('2'), 'Số đếm tab Phát hiện không tính REFINE_NOTE_MINOR/MAJOR');
  const lead = appRoot.querySelector('.kt-row.is-open');
  assert.ok(lead && lead.id === `kt-f-${DATA.leadFindingId}`, 'Dòng mở sẵn là lỗi mức observe cao nhất');
  assert.ok(lead.textContent.includes('đoạn 2'), 'Số đoạn khớp vị trí UTF-16 trên paragraphs');

  // Nút mở đoạn trong trang viết đúng đường dẫn
  const openBtn = lead.querySelectorAll('button').find(b => b.textContent.includes('Mở đoạn 2'));
  assert.ok(openBtn);
  openBtn.click();
  assert.strictEqual(navHistory[navHistory.length - 1], `#/chapters/${DATA.chLatestId}/edit/finding/${DATA.leadFindingId}`);

  // Bỏ qua gọi PUT dismissed
  const skipBtn = lead.querySelectorAll('button').find(b => b.textContent === 'Bỏ qua chỗ này');
  assert.ok(skipBtn);
  skipBtn.click();
  await new Promise(r => setTimeout(r, 20));
  assert.ok(apiCalls.some(c => c.method === 'PUT' && c.url === `/api/findings/${DATA.leadFindingId}` && c.body.status === 'dismissed'));

  // Kiểm nhóm Máy đã tự sửa chỉ có REFINE_NOTE_MINOR/MAJOR và nhóm Đã bỏ qua có dismissed + resolved
  const foldTitles = appRoot.querySelectorAll('.kt-fold summary').map(el => el.textContent);
  assert.ok(foldTitles.some(t => t.includes('Máy đã tự sửa (1)')), JSON.stringify(foldTitles));
  assert.ok(foldTitles.some(t => t.includes('Đã bỏ qua (2)')));

  // Quét chữ hiện trên màn không lộ C-<id>, mã source hay mã luật
  const visText = collectVisibleText(appRoot);
  assert.ok(!/\bC-\d+\b/.test(visText), `Lộ mã C-id: ${visText.slice(0, 200)}`);
  assert.ok(!/\bREFINE_UNRESOLVED\b|\bREFINE_NOTE_MINOR\b|\bREFINE_NOTE_MAJOR\b/.test(visText), 'Lộ mã luật refine');
  assert.ok(!/\bai_refine\b|\bchapter_version_id\b/.test(visText), 'Lộ tên trường kỹ thuật');

  // 2. Chuyển sang Chờ duyệt (không dựng lại cột chương)
  appRoot._findingsController.setTab('pending', null);
  const soloHead = appRoot.querySelectorAll('h2').find(e => e.textContent.includes('Cần bạn xem riêng'));
  assert.ok(soloHead, 'Có nhóm Cần bạn xem riêng');
  const soloItems = appRoot.querySelector('[data-panel="kt:pending"]').querySelectorAll('.kt-row-h').map(e => e.textContent);
  assert.ok(soloItems[0].includes('Chị Lan'), `Người mới trùng tên đứng đầu, thực tế: ${JSON.stringify(soloItems)}`);

  // Chọn tất cả mục nhận được một lần -> thanh Đã chọn hiện
  const selAllBtn = appRoot.querySelectorAll('button').find(b => b.textContent.includes('mục nhận được một lần'));
  assert.ok(selAllBtn);
  selAllBtn.click();
  const batchBar = appRoot.querySelector('.kt-picks');
  assert.ok(batchBar && batchBar.textContent.includes('Đã chọn'));

  // Kiểm lỗi lượt nhận: pd_batch_failed
  mockResponses[`POST /api/chapters/${DATA.chLatestId}/proposals/accept_batch`] = {
    __throw: true,
    code: 'pd_address_closed',
    proposal_id: DATA.batchPids[0],
  };
  const batchBtn = batchBar.querySelector('button.btn-primary');
  batchBtn.click();
  assert.ok(openDialogCfg && openDialogCfg.title.includes('Nhận'));
  assert.ok(Array.isArray(openDialogCfg.actions) && openDialogCfg.actions.length >= 2, 'Hộp thoại phải có nút actions');
  const confirmBatchAction = openDialogCfg.actions.find(a => a.primary);
  assert.ok(confirmBatchAction, 'Thiếu nút primary trong hộp nhận cả lượt');
  confirmBatchAction.onClick();
  await new Promise(r => setTimeout(r, 30));
  assert.ok(toasts.some(t => t.msg.includes('Chưa nhận mục nào trong lượt này.')), 'Phải báo pd_batch_failed');

  // 3. Kiểm Sửa rồi nhận thay chỗ phần so
  assert.ok(appRoot.querySelector('[data-panel="kt:pending"]').querySelector('.kt-row.is-open').textContent.includes('Đổi xưng hô'), 'Mục làm hỏng lượt nhận được mở sẵn');
  const editBtns = appRoot.querySelectorAll('button').filter(b => b.textContent === 'Sửa rồi nhận');
  assert.ok(editBtns.length >= 1);
  editBtns[0].click();
  assert.ok(appRoot.querySelector('.pd-edit-form'), 'Sửa rồi nhận thay chỗ phần so');

  // 4. Chuyển sang Sổ đã đổi & lọc theo người
  appRoot._findingsController.setTab('ledger_changes', DATA.charLanId);
  assert.strictEqual(appRoot.querySelector('#kt-lg-filter').value, String(DATA.charLanId), 'Ô lọc đứng ở người đang xem');
  const lgRule = appRoot.querySelector('.next');
  assert.strictEqual(lgRule.dataset.ruleId, 'ledger_filtered');

  // Dòng tác giả đã sửa tay không có nút Hoàn tác, thay bằng lý do
  const lockedRow = appRoot.querySelectorAll('.kt-who li').find(li => li.textContent.includes('bạn đã sửa tay mục này'));
  assert.ok(lockedRow && !lockedRow.querySelector('.kt-undo'), 'Dòng khóa nêu lý do');

  // Kiểm không lặp tiền tố loại giữa 2 cột
  const whoCells = appRoot.querySelectorAll('.kt-who h3, .kt-what b').map(e => e.textContent);
  assert.ok(whoCells.includes('Lan'));
  for (const w of whoCells) {
    assert.ok(!/^(Xưng hô|Thẻ đôi|Tuyến|Nợ):/.test(w), `Cột chủ thể lặp tiền tố: ${w}`);
  }

  // 5. Chuyển sang So hai bản & trả đoạn
  appRoot._findingsController.setTab('compare', null);
  assert.ok(appRoot.querySelector('.kt-sides'), 'Có hai bản cạnh nhau');
  const revertBtns = appRoot.querySelectorAll('.kt-cmp-one button').filter(b => b.textContent === 'Trả đoạn này');
  assert.ok(revertBtns.length >= 1, 'Có nút trả đoạn');
  revertBtns[0].click();
  await new Promise(r => setTimeout(r, 20));
  const saveCall = apiCalls.find(c => c.method === 'POST' && c.url === `/api/chapters/${DATA.chLatestId}/chapter_versions`);
  assert.ok(saveCall && saveCall.body.base_chapter_version_id, 'Trả đoạn gọi POST chapter_versions kèm base_chapter_version_id');
  assert.ok(saveCall.body.content.includes('Đoạn gốc một.'), 'Nội dung lưu có đoạn gốc đã trả');
  assert.ok(saveCall.body.content.includes('Đoạn gốc hai.'), 'Giữ nguyên đoạn ngoài nhóm');

  // Kiểm hộp Dùng lại cả bản trước gọi /restore
  const restoreBtn = appRoot.querySelectorAll('button').find(b => b.textContent.includes('Dùng lại cả bản trước'));
  assert.ok(restoreBtn);
  restoreBtn.click();
  assert.ok(openDialogCfg);
  assert.ok(Array.isArray(openDialogCfg.actions) && openDialogCfg.actions.length >= 2, 'Hộp thoại phải có nút actions');
  const confirmRestoreAction = openDialogCfg.actions.find(a => a.primary);
  assert.ok(confirmRestoreAction, 'Thiếu nút primary trong hộp dùng lại bản trước');
  confirmRestoreAction.onClick();
  await new Promise(r => setTimeout(r, 30));
  assert.ok(apiCalls.some(c => c.method === 'POST' && c.url.endsWith('/restore')));

  // 6. Kiểm luật Việc tiếp theo ở chương cũ có REFINE_UNRESOLVED (không còn chỗ máy thấy) + dấu chấm lý do RF3
  await sandbox.renderFindingsScreen(appRoot, DATA.chOlderId, { tab: 'findings' });
  const olderNext = appRoot.querySelector('.next');
  assert.strictEqual(olderNext.dataset.ruleId, 'refine_failed_older_nopos');
  assert.ok(
    olderNext.querySelector('p').textContent.includes('xem chỗ máy thấy và sửa tay.'),
    'Câu refine_failed_older_nopos sai'
  );
  const olderNextBtn = olderNext.querySelector('button');
  assert.strictEqual(olderNextBtn.textContent, 'Mở chương 1 trong trang viết');
  olderNextBtn.click();
  assert.strictEqual(navHistory[navHistory.length - 1], `#/chapters/${DATA.chOlderId}/edit`);
  assert.ok(!/đoạn\s*1\b/i.test(collectVisibleText(appRoot)), 'Không được hiện "đoạn 1" giả ở ca 2(a)');
  const olderRefineCard = appRoot.querySelector('.kt-fail');
  assert.ok(olderRefineCard);
  assert.ok(!olderRefineCard.querySelectorAll('button').some(b => b.textContent === 'Sửa lại'), 'Chương cũ không có nút Sửa lại');
  const olderFailBody = olderRefineCard.querySelector('p').textContent;
  assert.ok(olderFailBody.includes('ngắt cảnh. Chương vẫn đọc'), `Thiếu dấu chấm sau RF3: ${olderFailBody}`);
  assert.ok(!olderFailBody.includes('RF3'), `Còn lộ mã RF3: ${olderFailBody}`);

  // 6b. Chương cũ có REFINE_UNRESOLVED và 1 chỗ có vị trí ở đoạn 2 -> refine_failed_older
  await sandbox.renderFindingsScreen(appRoot, DATA.b2ChOlderWithPosId, { tab: 'findings' });
  const olderPosNext = appRoot.querySelector('.next');
  assert.strictEqual(olderPosNext.dataset.ruleId, 'refine_failed_older');
  const olderPosBtn = olderPosNext.querySelector('button');
  assert.strictEqual(olderPosBtn.textContent, 'Mở đoạn 2 trong trang viết');
  olderPosBtn.click();
  assert.strictEqual(
    navHistory[navHistory.length - 1],
    `#/chapters/${DATA.b2ChOlderWithPosId}/edit/finding/${DATA.b2OlderFindingId}`
  );
  assert.ok(!/đoạn\s*1\b/i.test(collectVisibleText(appRoot)), 'Không được hiện "đoạn 1" giả ở ca 2(b)');

  // 6c. Chương mới nhất mà việc chính không có vị trí -> findings_open_nopos
  await sandbox.renderFindingsScreen(appRoot, DATA.b2ChLatestNoPosId, { tab: 'findings' });
  const noPosNext = appRoot.querySelector('.next');
  assert.strictEqual(noPosNext.dataset.ruleId, 'findings_open_nopos');
  assert.ok(
    noPosNext.querySelector('p').textContent.includes('Chỗ cần xem trước không gắn với đoạn nào'),
    'Câu findings_open_nopos sai'
  );
  const noPosBtn = noPosNext.querySelector('button');
  assert.strictEqual(noPosBtn.textContent, 'Mở chương 2 trong trang viết');
  noPosBtn.click();
  assert.strictEqual(
    navHistory[navHistory.length - 1],
    `#/chapters/${DATA.b2ChLatestNoPosId}/edit/finding/${DATA.b2NoPosFindingId}`
  );
  assert.ok(!/đoạn\s*1\b/i.test(collectVisibleText(appRoot)), 'Không được hiện "đoạn 1" giả ở ca 2(c)');

  // 7. Kiểm mọi khóa data-info trên màn đều có lời trong UI_TEXT.info
  const infoBtns = appRoot.querySelectorAll('button[data-info]');
  assert.ok(infoBtns.length >= 3);

  // 8. Kiểm _charLedger dùng đường dẫn mới, không dùng MutationObserver
  const charsJs = fs.readFileSync(path.join(REPO, 'web/js/characters.js'), 'utf8');
  assert.ok(charsJs.includes('/findings/ledger_changes'), 'characters.js dẫn đúng đường lọc');
  assert.ok(!charsJs.includes('MutationObserver'), 'Đã bỏ MutationObserver trong _charLedger');

  // 9. Kiểm mọi khóa mục 4c có trong UI_TEXT.messages
  for (const k of [
    'kt_ch_refine_failed', 'kt_ch_findings', 'kt_ch_pending',
    'kt_resolved_row', 'pd_batch_failed',
    'lg_locked_note_later', 'lg_undo_batch_blocked',
  ]) {
    assert.ok(vm.runInContext('UI_TEXT.messages', sandbox)[k], `Missing message key ${k}`);
  }

  console.log('UI_REVIEW_8B7_OK');
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""


def test_ui_review_8b7_node(tmp_path: Path) -> None:
    db_path = tmp_path / "ui_8b7.db"
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text("", encoding="utf-8")
    app = create_app(database_path=db_path, config_path=cfg_path)
    client = TestClient(app)
    client.post("/api/auth/setup", json={"password": _SAMPLE_PW})

    conn = open_database(db_path)
    try:
        book = create_book(conn, "Bến đò mùa lũ")
        ch1 = create_chapter(conn, book["id"], "Con đò cũ", 1)
        ch2 = create_chapter(conn, book["id"], "Nước lên", 2)
        v1 = save_chapter_content(conn, ch1["id"], "Mở đầu chương một.", source="ai_draft")
        v2_draft = save_chapter_content(conn, ch2["id"], "Đoạn gốc một.\n\nĐoạn gốc hai.", source="ai_draft")
        v2_ref = save_chapter_content(conn, ch2["id"], "Đoạn sửa một.\n\nĐoạn gốc hai.", source="ai_refine")

        # Chương 1 có REFINE_UNRESOLVED đang mở với mã RF3 (không có dấu chấm cuối)
        create_finding(conn, v1["id"], {
            "source": "refine", "rule_id": "REFINE_UNRESOLVED", "severity": "block", "advice": "RF3",
        })

        # Chương 2 có 2 phát hiện mở (observe + suggest, không có block), 1 dismissed, 1 resolved, 1 REFINE_NOTE_MINOR
        f_lead = create_finding(conn, v2_ref["id"], {
            "source": "rule", "error_code": "CAM-001", "severity": "observe",
            "start_offset": len("Đoạn sửa một.\n\n"), "end_offset": len("Đoạn sửa một.\n\nĐoạn"),
            "advice": "Không nên gọi thẳng cảm xúc.", "excerpt": "Đoạn gốc hai.",
        })
        create_finding(conn, v2_ref["id"], {
            "source": "rule", "error_code": "NHIP-007", "severity": "suggest",
            "start_offset": 0, "end_offset": 5, "advice": "Câu hơi dài.", "excerpt": "Đoạn sửa một.",
        })
        f_dis = create_finding(conn, v2_ref["id"], {
            "source": "rule", "error_code": "DICH-002", "severity": "suggest", "advice": "Đã bỏ qua.",
        })
        f_res = create_finding(conn, v2_ref["id"], {
            "source": "rule", "error_code": "DICH-003", "severity": "suggest", "advice": "Đã xử lý cũ.",
        })
        create_finding(conn, v2_ref["id"], {
            "source": "refine", "rule_id": "REFINE_NOTE_MINOR", "severity": "observe", "advice": "Đã tự sửa lỗi nhỏ.",
        })
        conn.execute("UPDATE finding SET status = 'dismissed' WHERE id = ?", (f_dis["id"],))
        conn.execute("UPDATE finding SET status = 'resolved' WHERE id = ?", (f_res["id"],))

        c_lan = create_character(conn, book["id"], {"name": "Lan", "tier": "main", "core_json": {"identity": "Bán hàng"}})
        c_chi_lan = create_character(conn, book["id"], {"name": "Chị Lan", "tier": "extra"})
        c_khac = create_character(conn, book["id"], {"name": "Ông Đắc", "tier": "extra"})
        c_thanh = create_character(conn, book["id"], {"name": "Thành", "tier": "main"})

        at = create_address_term(conn, book["id"], {
            "speaker_character_id": c_lan["id"], "listener_character_id": c_thanh["id"],
            "self_term": "em", "listener_term": "anh", "valid_from_day": 1,
        })
        fs = create_foreshadow(conn, book["id"], {"content": "Nón lá", "status": "open", "planted_chapter_number": 1})
        pt = create_plot_thread(conn, book["id"], {"title": "Tìm nhà", "status": "active"})

        # Đề xuất: 2 người mới (Ông Đắc tạo trước, Chị Lan tạo sau để kiểm sort trùng tên đứng đầu)
        def add_p(kind, cid, payload):
            cur = conn.execute(
                "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'pending', '2026-12-20T10:00:00Z')",
                (book["id"], v2_ref["id"], kind, cid, json.dumps(payload, ensure_ascii=False)),
            )
            return int(cur.lastrowid)

        add_p("character_new", c_khac["id"], {"name": "Ông Đắc", "note": "Thủ kho"})
        add_p("character_new", c_chi_lan["id"], {"name": "Chị Lan", "note": "Bán nước"})
        p_addr = add_p("address_change", c_lan["id"], {
            "address_term_id": at["id"], "listener_character_id": c_thanh["id"],
            "self_term": "tôi", "listener_term": "anh", "change_reason": "Giận", "quote": "Tôi không muốn nói.",
        })
        p_debt = add_p("debt_drop", None, {"foreshadow_id": fs["id"], "content": "Nón lá"})
        p_thread = add_p("thread_close", None, {"plot_thread_id": pt["id"], "title": "Tìm nhà", "chapter_number": 2})

        # Tạo 1 dòng sổ khóa do author_edit để kiểm UI khóa sẵn
        sr = create_state_row(conn, book["id"], {
            "subject_character_id": c_lan["id"], "attr_key": "location", "value": "Chợ", "valid_from_day": 1,
        })
        _insert_ledger_change_in_tx(conn, v2_ref["id"], "character", c_lan["id"], "update",
                                    {"core_field": "identity", "value": "Cũ"},
                                    {"core_field": "identity", "value": "Bán hàng"},
                                    origin="ledger")
        conn.execute(
            "INSERT INTO author_edit (book_id, target_table, target_id, field, action, before_json, after_json, created_at) "
            "VALUES (?, 'character', ?, 'identity', 'update', '\"Bán hàng\"', '\"Sửa tay\"', '2099-01-01T00:00:00.000000Z')",
            (book["id"], c_lan["id"]),
        )
        conn.execute(
            "UPDATE character SET core_json = ? WHERE id = ?",
            (json.dumps({"identity": "Sửa tay"}, ensure_ascii=False), c_lan["id"]),
        )
        _insert_ledger_change_in_tx(conn, v2_ref["id"], "state_row", sr["id"], "insert", None, dict(sr), origin="ledger")
        conn.commit()

        # Sách 2 cho ca 2(b) và 2(c)
        book2 = create_book(conn, "Bên kia sông")
        b2_ch1 = create_chapter(conn, book2["id"], "Phần trước", 1)
        b2_ch2 = create_chapter(conn, book2["id"], "Phần mới", 2)
        b2_v1 = save_chapter_content(conn, b2_ch1["id"], "Mở đầu phần trước.\n\nPhần giữa có chỗ cần xem.", source="ai_draft")
        b2_v2 = save_chapter_content(conn, b2_ch2["id"], "Mở đầu phần mới.\n\nPhần sau không ghi số.", source="ai_draft")
        create_finding(conn, b2_v1["id"], {
            "source": "refine", "rule_id": "REFINE_UNRESOLVED", "severity": "block", "advice": "RF3",
        })
        b2_f_older = create_finding(conn, b2_v1["id"], {
            "source": "rule", "error_code": "CAM-001", "severity": "observe",
            "start_offset": len("Mở đầu phần trước.\n\n"), "end_offset": len("Mở đầu phần trước.\n\nPhần giữa"),
            "advice": "Cần sửa câu này.", "excerpt": "Phần giữa có chỗ cần xem.",
        })
        b2_f_nopos = create_finding(conn, b2_v2["id"], {
            "source": "rule", "error_code": "CAM-002", "severity": "observe",
            "start_offset": None, "end_offset": None,
            "advice": "Nhận xét chung không gắn vị trí.",
        })
        conn.commit()

        # Thu JSON thật từ TestClient
        responses = {}
        for cid in (ch1["id"], ch2["id"], b2_ch1["id"], b2_ch2["id"]):
            for path in (
                f"/api/chapters/{cid}",
                f"/api/chapters/{cid}/findings",
                f"/api/chapters/{cid}/refine_view",
                f"/api/chapters/{cid}/refine_view?since_refine=true",
                f"/api/chapters/{cid}/proposals",
                f"/api/chapters/{cid}/ledger_changes",
                f"/api/chapters/{cid}/update_state",
            ):
                responses[f"GET {path}"] = client.get(path).json()
        for path in (
            f"/api/books/{book['id']}/overview",
            f"/api/books/{book['id']}/characters",
            f"/api/books/{book['id']}/address_terms",
            f"/api/books/{book2['id']}/overview",
            f"/api/books/{book2['id']}/characters",
            f"/api/books/{book2['id']}/address_terms",
            "/api/character_card_schema",
        ):
            responses[f"GET {path}"] = client.get(path).json()

        payload = {
            "repoRoot": str(_REPO_ROOT),
            "chOlderId": ch1["id"],
            "chLatestId": ch2["id"],
            "chLatestNum": ch2["number"],
            "leadFindingId": f_lead["id"],
            "charLanId": c_lan["id"],
            "batchPids": [p_addr, p_debt, p_thread],
            "b2ChOlderWithPosId": b2_ch1["id"],
            "b2OlderFindingId": b2_f_older["id"],
            "b2ChLatestNoPosId": b2_ch2["id"],
            "b2NoPosFindingId": b2_f_nopos["id"],
            "responses": responses,
        }
    finally:
        conn.close()

    script_path = tmp_path / "run_ui_8b7.js"
    script_path.write_text(_NODE_SCRIPT.replace("__DATA__", json.dumps(payload, ensure_ascii=False)), encoding="utf-8")
    proc = subprocess.run(["node", str(script_path)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "UI_REVIEW_8B7_OK" in proc.stdout
    assert v2_draft["id"]
