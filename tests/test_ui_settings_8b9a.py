"""Kiểm thử X2 (GD8b-NV09a): giao diện Cài đặt, Ô chọn model, Công cụ, Cách viết và Vai AI."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from typing import Any
import pytest

from fastapi.testclient import TestClient

from app import main as app_main
from app import storage

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_node(script: str, payload: dict[str, Any], tmp_path: Path) -> None:
    env = {"PATH": os.environ.get("PATH", "")}
    if "SystemRoot" in os.environ:
        env["SystemRoot"] = os.environ["SystemRoot"]
    script_path = tmp_path / "harness_8b9a.js"
    script_path.write_text(script, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(script_path)],
        cwd=str(REPO_ROOT),
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"Node lỗi ({proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def _build_fixture(tmp_path: Path) -> dict[str, Any]:
    db_path = tmp_path / "x2.db"
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        "[connection]\nfirst_token_timeout_s = 120\nstream_gap_timeout_s = 60\nretry_count = 1\n\n"
        "[defaults]\nchat_model = \"gemini-2.5-flash\"\nembedding_model = \"\"\n\n"
        "[[provider]]\nname = \"gemini\"\nkind = \"openai_compatible\"\n"
        "base_url = \"https://generativelanguage.googleapis.com/v1beta/openai\"\n"
        "api_key = \"FAKE-KEY-X2-9999\"\n\n"
        "[[provider]]\nname = \"empty_prov\"\nkind = \"openai_compatible\"\n"
        "base_url = \"https://empty.example.test/v1\"\n"
        "api_key = \"FAKE-KEY-EMP-1111\"\n\n"
        "[[model]]\nname = \"gemini-2.5-flash\"\nprovider = \"gemini\"\nmax_output_tokens = 8192\n\n"
        "[[model]]\nname = \"gemini-2.5-pro\"\nprovider = \"gemini\"\nmax_output_tokens = 32768\n\n"
        "[[model]]\nname = \"unused-<b>x</b>\"\nprovider = \"gemini\"\nmax_output_tokens = 4096\n",
        encoding="utf-8",
    )
    app = app_main.create_app(database_path=db_path, config_path=cfg_path)
    client = TestClient(app)
    client.post("/api/auth/setup", json={"password": "mat-khau-thu-123"})

    b1 = client.post("/api/books", json={"title": "Sông Cái mùa cạn"}).json()
    b2 = client.post("/api/books", json={"title": "Phố cũ bên sông"}).json()
    b3 = client.post("/api/books", json={"title": "Chiều trên đồi thông"}).json()

    # Đặt riêng vai cho sách 1 để kiểm used_by và Cách viết
    client.put(
        f"/api/presets?book_id={b1['id']}",
        json={
            "config_json": {
                "style_note": "Kể chậm.",
                "refine_unit": "segment",
                "candidate_caps": {"total_chars": 210000},
                "foreshadow_limits": {"major_open_cap": 6},
                "brief_text_chars": 52000,
                "role_models": {"draft": "gemini-2.5-pro"},
            }
        },
    )

    # Tạo bản sao lưu thật qua API
    bk = client.post("/api/backups", json={"include_config": False})
    assert bk.status_code in (200, 201)

    # Ghi vài dòng writing_step để token_usage có số liệu thật
    from datetime import datetime, timezone

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = storage.open_database(db_path)
    try:
        conn.execute(
            "INSERT INTO writing_step (book_id, role, model, input_json, input_tokens, output_tokens, elapsed_ms, error, created_at) "
            "VALUES (?, 'draft', 'gemini-2.5-flash', '{}', 5000, 1200000, 1000, '', ?)",
            (b1["id"], now_iso),
        )
        conn.execute(
            "INSERT INTO writing_step (book_id, role, model, input_json, input_tokens, output_tokens, elapsed_ms, error, created_at) "
            "VALUES (?, 'draft', 'gemini-2.5-flash', '{}', 1000, 640000, 1000, 'err', ?)",
            (b2["id"], now_iso),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "book": b1,
        "books": [b1, b2, b3],
        "providers": client.get("/api/providers").json(),
        "globalPreset": client.get("/api/presets").json(),
        "bookPreset": client.get(f"/api/presets?book_id={b1['id']}").json(),
        "book2Preset": client.get(f"/api/presets?book_id={b2['id']}").json(),
        "book3Preset": client.get(f"/api/presets?book_id={b3['id']}").json(),
        "rolePrompts": client.get("/api/role_prompts").json(),
        "settingProfile": client.get(f"/api/books/{b1['id']}/setting_profile").json(),
        "backups": client.get("/api/backups").json(),
        "about": client.get("/api/about").json(),
        "tokenUsage": client.get("/api/token_usage", params={"days": 30}).json(),
    }


_NODE_HARNESS = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const DATA = JSON.parse(fs.readFileSync(0, 'utf8'));

class MiniNode {
  constructor(nodeType, tagName) {
    this.nodeType = nodeType;
    this.tagName = tagName ? tagName.toUpperCase() : '';
    this.childNodes = [];
    this.parentElement = null;
    this.ownerDocument = null;
    this.attributes = {};
    this.style = { setProperty() {} };
    this.dataset = {};
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this.readOnly = false;
    this.checked = false;
    this.value = '';
    this.tabIndex = 0;
    this.id = '';
    this.type = '';
    this._classSet = new Set();
    this.classList = {
      add: (...cs) => cs.forEach(c => c && this._classSet.add(c)),
      remove: (...cs) => cs.forEach(c => this._classSet.delete(c)),
      toggle: (c, f) => {
        const on = f === undefined ? !this._classSet.has(c) : Boolean(f);
        if (on) this._classSet.add(c); else this._classSet.delete(c);
        return on;
      },
      contains: (c) => this._classSet.has(c),
    };
  }
  get className() { return [...this._classSet].join(' '); }
  set className(v) { this._classSet = new Set(String(v || '').split(/\s+/).filter(Boolean)); }
  get isConnected() {
    let cur = this;
    while (cur) { if (cur === doc.body || cur === doc.documentElement) return true; cur = cur.parentElement; }
    return false;
  }
  get children() { return this.childNodes.filter(c => c.nodeType === 1); }
  get textContent() {
    if (this.nodeType === 3) return this.nodeValue || '';
    return this.childNodes.map(c => c.textContent).join('');
  }
  set textContent(v) {
    this.childNodes = [];
    if (v !== null && v !== undefined && String(v) !== '') {
      const t = new MiniNode(3, ''); t.nodeValue = String(v); t.parentElement = this; t.ownerDocument = this.ownerDocument;
      this.childNodes.push(t);
    }
  }
  appendChild(ch) {
    if (!ch) return ch;
    if (ch.nodeType === 11) { for (const k of [...ch.childNodes]) this.appendChild(k); return ch; }
    ch.parentElement = this; ch.ownerDocument = this.ownerDocument; this.childNodes.push(ch); return ch;
  }
  append(...ns) {
    for (const n of ns) {
      if (typeof n === 'string') { const t = new MiniNode(3, ''); t.nodeValue = n; this.appendChild(t); }
      else if (n) this.appendChild(n);
    }
  }
  replaceChildren(...ns) { this.childNodes = []; this.append(...ns); }
  setAttribute(k, v) {
    this.attributes[k] = String(v);
    if (k === 'id') this.id = String(v);
    if (k === 'class') this.className = String(v);
    if (k === 'disabled') this.disabled = true;
    if (k === 'hidden') this.hidden = true;
  }
  getAttribute(k) {
    if (k === 'id' && this.id) return this.id;
    return k in this.attributes ? this.attributes[k] : null;
  }
  hasAttribute(k) { return (k === 'id' && Boolean(this.id)) || (k in this.attributes); }
  removeAttribute(k) { delete this.attributes[k]; if (k === 'disabled') this.disabled = false; if (k === 'hidden') this.hidden = false; }
  addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
  removeEventListener(ev, fn) { if (this.listeners[ev]) this.listeners[ev] = this.listeners[ev].filter(f => f !== fn); }
  dispatchEvent(ev) {
    const e = Object.assign({ type: '', target: this, currentTarget: this, preventDefault() {}, stopPropagation() {}, stopImmediatePropagation() {} }, ev);
    for (const fn of [...(this.listeners[e.type] || [])]) fn.call(this, e);
    if (typeof this['on' + e.type] === 'function') this['on' + e.type](e);
  }
  click() {
    if (this.disabled) return;
    this.dispatchEvent({ type: 'click' });
  }
  focus() { if (this.ownerDocument) this.ownerDocument.activeElement = this; }
  setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; }
  blur() {}
  scrollIntoView() {}
  getBoundingClientRect() { return { left: 10, right: 200, top: 10, bottom: 44, width: 190, height: 34 }; }
  closest(sel) { let c = this; while (c) { if (_match(c, sel)) return c; c = c.parentElement; } return null; }
  contains(o) { let c = o; while (c) { if (c === this) return true; c = c.parentElement; } return false; }
  matches(sel) { return _match(this, sel); }
  querySelectorAll(sel) {
    const parts = sel.split(',').map(s => s.trim()).filter(Boolean);
    const out = [];
    const walk = (n) => {
      for (const ch of n.childNodes) {
        if (ch.nodeType === 1) {
          if (parts.some(p => _matchComplex(ch, p))) out.push(ch);
          walk(ch);
        }
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

function _match(el, simple) {
  if (!el || el.nodeType !== 1) return false;
  let rest = simple.trim();
  const tagM = rest.match(/^[a-zA-Z0-9_-]+/);
  if (tagM) { if (el.tagName.toLowerCase() !== tagM[0].toLowerCase()) return false; rest = rest.slice(tagM[0].length); }
  const attrRe = /\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]/g;
  let am;
  while ((am = attrRe.exec(rest)) !== null) {
    const k = am[1], v = am[2];
    if (!el.hasAttribute(k)) return false;
    if (v !== undefined && el.getAttribute(k) !== v) return false;
  }
  rest = rest.replace(attrRe, '');
  const idM = rest.match(/#([a-zA-Z0-9_-]+)/);
  if (idM && el.id !== idM[1]) return false;
  const clsRe = /\.([a-zA-Z0-9_-]+)/g;
  let cm;
  while ((cm = clsRe.exec(rest)) !== null) { if (!el.classList.contains(cm[1])) return false; }
  return true;
}
function _matchComplex(el, sel) {
  const parts = sel.trim().split(/\s+/);
  if (!_match(el, parts[parts.length - 1])) return false;
  if (parts.length === 1) return true;
  let cur = el.parentElement, idx = parts.length - 2;
  while (cur && idx >= 0) { if (_match(cur, parts[idx])) idx--; cur = cur.parentElement; }
  return idx < 0;
}

const doc = {
  documentElement: new MiniNode(1, 'html'),
  body: new MiniNode(1, 'body'),
  activeElement: null,
  hidden: false,
  createElement(tag) { const el = new MiniNode(1, tag); el.ownerDocument = doc; return el; },
  createElementNS(_ns, tag) { const el = new MiniNode(1, tag); el.ownerDocument = doc; return el; },
  createTextNode(txt) { const t = new MiniNode(3, ''); t.nodeValue = String(txt); t.ownerDocument = doc; return t; },
  createDocumentFragment() { const f = new MiniNode(11, ''); f.ownerDocument = doc; return f; },
  getElementById(id) { return doc.body.querySelector('#' + id); },
  querySelector(s) { return doc.body.querySelector(s); },
  querySelectorAll(s) { return doc.body.querySelectorAll(s); },
  contains(n) { return doc.body.contains(n) || doc.documentElement.contains(n); },
  addEventListener() {},
  removeEventListener() {},
};
doc.body.ownerDocument = doc;
doc.documentElement.ownerDocument = doc;

const appRoot = doc.createElement('main'); appRoot.id = 'app-root';
const toast = doc.createElement('div'); toast.id = 'toast';
const pop = doc.createElement('div'); pop.id = 'ui-pop';
const popT = doc.createElement('span'); popT.id = 'ui-pop-t';
const popB = doc.createElement('div'); popB.id = 'ui-pop-b';
pop.append(popT, popB);
const menu = doc.createElement('div'); menu.id = 'ui-menu'; menu.hidden = true;
const scrim = doc.createElement('div'); scrim.id = 'ui-scrim'; scrim.hidden = true;
const dialog = doc.createElement('div'); dialog.id = 'ui-dialog'; dialog.hidden = true;
const drawer = doc.createElement('aside'); drawer.id = 'ui-drawer'; drawer.hidden = true;
const modal = doc.createElement('div'); modal.id = 'modal-root'; modal.hidden = true;
const confirmDlg = doc.createElement('div'); confirmDlg.id = 'ui-confirm-dialog'; confirmDlg.hidden = true;
const confirmScrim = doc.createElement('div'); confirmScrim.id = 'ui-confirm-scrim'; confirmScrim.hidden = true;
doc.body.append(appRoot, toast, pop, menu, scrim, dialog, drawer, modal, confirmDlg, confirmScrim);

const loc = { hash: '#/settings', reload() {} };
const storageMap = new Map();
const toasts = [];
const apiCalls = [];
let customApiHandler = null;
let currentBookId = DATA.book.id;

const ctxObj = {
  document: doc,
  window: {
    innerWidth: 1360,
    innerHeight: 820,
    location: loc,
    history: { replaceState() {} },
    addEventListener() {},
    removeEventListener() {},
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
  },
  URL,
  URLSearchParams,
  localStorage: {
    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
    setItem: (k, v) => storageMap.set(k, String(v)),
    removeItem: (k) => storageMap.delete(k),
  },
  requestAnimationFrame: (fn) => fn(),
  setTimeout: () => 1,
  clearTimeout: () => {},
  setInterval: () => 1,
  clearInterval: () => {},
  console,
  Date, Math, JSON, Object, Array, Set, Map, RegExp, String, Number, Boolean, Error, Promise,
  encodeURIComponent, decodeURIComponent,
};
ctxObj.window.document = doc;
ctxObj.globalThis = ctxObj;
const vmCtx = vm.createContext(ctxObj);

for (const file of ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/settings.js', 'web/js/presets.js', 'web/js/tools.js']) {
  vm.runInContext(fs.readFileSync(file, 'utf8'), vmCtx);
}

ctxObj.showToast = (msg, isErr) => { toasts.push({ msg, isErr: Boolean(isErr) }); };
ctxObj.updateTopbar = () => {};
ctxObj.getCurrentBookId = () => currentBookId;
ctxObj.navigateTo = (h) => { loc.hash = h; };
ctxObj.callApi = async (url, opts = {}) => {
  apiCalls.push({ url, method: opts.method || 'GET', body: opts.body });
  if (customApiHandler) return customApiHandler(url, opts);
  if (url === '/api/auth/status') return { logged_in: true };
  if (url === '/api/providers') return JSON.parse(JSON.stringify(DATA.providers));
  if (url === '/api/books') return JSON.parse(JSON.stringify(DATA.books));
  if (url === '/api/presets') return JSON.parse(JSON.stringify(DATA.globalPreset));
  if (url === `/api/presets?book_id=${DATA.books[0].id}`) return JSON.parse(JSON.stringify(DATA.bookPreset));
  if (url === `/api/presets?book_id=${DATA.books[1].id}`) return JSON.parse(JSON.stringify(DATA.book2Preset));
  if (url === `/api/presets?book_id=${DATA.books[2].id}`) return JSON.parse(JSON.stringify(DATA.book3Preset));
  if (url === '/api/role_prompts') return JSON.parse(JSON.stringify(DATA.rolePrompts));
  if (url === `/api/books/${DATA.book.id}/setting_profile`) return JSON.parse(JSON.stringify(DATA.settingProfile));
  if (url === '/api/backups') return JSON.parse(JSON.stringify(DATA.backups));
  if (url === '/api/about') return JSON.parse(JSON.stringify(DATA.about));
  if (url.startsWith('/api/token_usage')) return JSON.parse(JSON.stringify(DATA.tokenUsage));
  return {};
};

const flush = () => new Promise(r => setImmediate(r));
const btnByText = (root, txt) => root.querySelectorAll('button').find(b => b.textContent.trim().includes(txt));
const activeConfirm = () => !confirmDlg.hidden ? confirmDlg : (!dialog.hidden ? dialog : null);
const makeApiErr = (status, code, detail, params, error_kind) => {
  const e = new Error(detail || code);
  e.status = status; e.code = code; e.detail = detail || code;
  e.data = { code, detail: detail || code, params: params || {}, error_kind };
  return e;
};

// Chờ một lời hứa không bao giờ xong thì Node thoát êm với mã 0; phải coi đó là hỏng.
let ranToEnd = false;
process.on('exit', () => { if (!ranToEnd) { console.error('Ca thử dừng giữa chừng.'); process.exitCode = 1; } });

(async () => {
  // === 1. CÀI ĐẶT: 6 luật next.settings ===
  const nextSettingsCheck = (state, params, expectedId, expectedSub) => {
    const r = ctxObj._uiSelectNext('settings', state, params);
    assert.strictEqual(r.id, expectedId, `next.settings sai id: ${r.id} != ${expectedId}`);
    assert.ok(r.text.includes(expectedSub), `next.settings[${expectedId}] sai câu: ${r.text}`);
  };
  nextSettingsCheck({ no_provider: true }, {}, 'no_provider', 'Chưa kết nối AI');
  nextSettingsCheck({ testing: true }, { name: 'gemini' }, 'testing', 'Đang thử kết nối với gemini');
  nextSettingsCheck({ key_rejected: true }, { name: 'gemini' }, 'key_rejected', 'Khóa API của gemini bị từ chối');
  nextSettingsCheck({ test_failed: true }, { name: 'gemini' }, 'test_failed', 'Chưa kết nối được tới gemini');
  nextSettingsCheck({ test_all_failed: true }, { model: 'm-1' }, 'test_all_failed', 'm-1 không kết nối được');
  nextSettingsCheck({ nothing: true }, {}, 'nothing', 'Kết nối AI đang chạy tốt');

  // Render Cài đặt thật với JSON từ TestClient
  await ctxObj.renderSettingsScreen(appRoot);
  // XSS: tên model có <b>x</b> hiện thành chữ nguyên văn
  assert.ok(appRoot.textContent.includes('unused-<b>x</b>'), 'Tên model chứa <b> phải hiện thành chữ');
  assert.ok(!appRoot.querySelector('b') || !appRoot.querySelectorAll('b').some(el => el.textContent === 'x'), 'Không được chèn thẻ <b>');

  // Quét hiển thị Cài đặt
  const scanSettings = ctxObj._uiScanDisplayText(appRoot);
  assert.ok(scanSettings.ok, `Quét chữ Cài đặt có lỗi: ${JSON.stringify(scanSettings.issues)}`);

  // Khóa nút Bỏ nhà cung cấp có model dùng (gemini có 3 model)
  const geminiRow = appRoot.querySelectorAll('.srow').find(r => r.textContent.includes('gemini'));
  geminiRow.querySelector('.srow-h').click();
  const rmProvBtn = btnByText(geminiRow, 'Bỏ nhà cung cấp');
  assert.strictEqual(rmProvBtn.getAttribute('aria-disabled'), 'true', 'Bỏ nhà cung cấp còn model phải khóa');
  assert.ok(geminiRow.textContent.includes('3 model đang dùng nhà cung cấp này'), 'Phải hiện lý do khóa Bỏ nhà cung cấp');

  // Khóa Bỏ model mặc định trong menu
  const flashRow = appRoot.querySelectorAll('tr').find(tr => tr.textContent.includes('gemini-2.5-flash'));
  flashRow.querySelector('[aria-haspopup="menu"]').click();
  assert.ok(menu.textContent.includes('Đây là model mặc định.'), 'Bỏ model mặc định phải có lý do khóa');
  vm.runInContext('_uiCloseMenu()', vmCtx);

  // Thử kết nối khi có ô chưa lưu -> cd_test_ok_unsaved; đổi ô trong lúc thử -> cd_test_changed; bấm Thôi -> cd_test_cancelled
  let resolveCheck = null;
  let sentCheckBody = null;
  customApiHandler = async (url, opts) => {
    if (url === '/api/providers/check_connection') {
      sentCheckBody = opts.body;
      return new Promise((r) => { resolveCheck = r; });
    }
    if (url === '/api/providers') return JSON.parse(JSON.stringify(DATA.providers));
    return {};
  };
  const keyInp = doc.body.querySelector('#cd-key-gemini');
  keyInp.value = 'FAKE-NEW-DRAFT-KEY';
  keyInp.dispatchEvent({ type: 'input' });
  btnByText(geminiRow, 'Thử kết nối').click();
  await flush();
  assert.strictEqual(sentCheckBody.api_key, 'FAKE-NEW-DRAFT-KEY', 'Thử kết nối phải gửi khóa đang gõ');
  // Đổi ô trong lúc thử -> tự hủy, cd_test_changed
  keyInp.value = 'FAKE-CHANGED-KEY';
  keyInp.dispatchEvent({ type: 'input' });
  assert.ok(geminiRow.textContent.includes('Bạn vừa đổi ô kết nối, lần thử trước đã hủy.'));
  // Phản hồi muộn của lần trước không ghi đè
  resolveCheck({ model: 'gemini-2.5-flash', elapsed_ms: 500 });
  await flush();
  assert.ok(!geminiRow.textContent.includes('trả lời sau 0,5 giây'), 'Phản hồi muộn phải bị bỏ');

  // Thử lại lần nữa rồi bấm Thôi -> cd_test_cancelled
  btnByText(geminiRow, 'Thử kết nối').click();
  await flush();
  btnByText(geminiRow.querySelector('.test-line'), 'Thôi').click();
  assert.ok(geminiRow.textContent.includes('Đã hủy lần thử.'));
  resolveCheck({ model: 'gemini-2.5-flash', elapsed_ms: 200 });
  await flush();

  // Thử thành công khi ô chưa lưu -> cd_test_ok_unsaved
  btnByText(geminiRow, 'Thử kết nối').click();
  await flush();
  resolveCheck({ model: 'gemini-2.5-flash', elapsed_ms: 1200 });
  await flush();
  assert.ok(appRoot.textContent.includes('chưa lưu; bấm Lưu'), 'Phải hiện cd_test_ok_unsaved');

  // Model mặc định đổi lỗi -> trả lại giá trị cũ
  customApiHandler = async (url, opts) => {
    if (url === '/api/models/default') throw makeApiErr(500, 'cd_config_save_failed', 'boom');
    if (url === '/api/providers') return JSON.parse(JSON.stringify(DATA.providers));
    return {};
  };
  const defSel = doc.body.querySelector('#cd-def');
  defSel.value = 'gemini-2.5-pro';
  defSel.dispatchEvent({ type: 'change' });
  await flush(); await flush();
  assert.strictEqual(defSel.value, 'gemini-2.5-flash', 'Đổi model mặc định lỗi phải hồi giá trị cũ');

  // === 2. Ô CHỌN MODEL (5.2): tự lấy, lọc, phím, không khớp, lỗi Thử lại, đổi nhà cung cấp giữa chừng ===
  let listCall = 0;
  let listResolvers = [];
  let listMode = 'ok';
  customApiHandler = async (url, opts) => {
    if (url === '/api/providers/list_models') {
      listCall++;
      if (listMode === 'fail') { listMode = 'ok'; throw makeApiErr(502, 'cd_model_list_fail', 'err', { name: opts.body.name }); }
      if (listMode === 'delay') {
        return new Promise((resolve) => listResolvers.push({ name: opts.body.name, resolve }));
      }
      return { model_names: opts.body.name === 'gemini' ? ['gemini-2.5-flash', 'gemini-alpha', 'gemini-beta'] : ['other-one'] };
    }
    if (url === '/api/providers') return JSON.parse(JSON.stringify(DATA.providers));
    return {};
  };
  btnByText(appRoot, 'Thêm model').click();
  await flush(); await flush();
  assert.strictEqual(listCall, 1, 'Mở hộp Thêm model phải tự lấy danh sách');
  const mdlInp = doc.body.querySelector('#mdl-name');
  // Lọc không phân biệt hoa thường
  mdlInp.value = 'ALPHA';
  mdlInp.dispatchEvent({ type: 'input' });
  assert.strictEqual(dialog.querySelectorAll('.combo-opt').length, 1);
  // Bàn phím: ArrowDown + Enter chọn dòng
  mdlInp.dispatchEvent({ type: 'keydown', key: 'ArrowDown' });
  mdlInp.dispatchEvent({ type: 'keydown', key: 'Enter' });
  assert.strictEqual(mdlInp.value, 'gemini-alpha');
  // Không khớp -> cd_list_no_match
  mdlInp.value = 'khong-khop-xyz';
  mdlInp.dispatchEvent({ type: 'input' });
  assert.ok(dialog.textContent.includes('Không có model nào khớp'));
  // Enter khi chưa chọn dòng nào không làm mất chữ đang gõ
  mdlInp.dispatchEvent({ type: 'keydown', key: 'Enter' });
  assert.strictEqual(mdlInp.value, 'khong-khop-xyz');

  // Lỗi rồi Thử lại
  listMode = 'fail';
  btnByText(dialog, 'Lấy danh sách model').click();
  await flush(); await flush();
  assert.ok(dialog.textContent.includes('Chưa lấy được danh sách model'));
  mdlInp.value = '';
  btnByText(dialog, 'Thử lại').click();
  await flush(); await flush();
  assert.ok(dialog.querySelectorAll('.combo-opt').length >= 1, 'Bấm Thử lại phải tải được danh sách');

  // Đổi nhà cung cấp giữa chừng -> phản hồi muộn bị bỏ
  listMode = 'delay';
  const provSel = doc.body.querySelector('#mdl-prov');
  provSel.value = 'empty_prov';
  provSel.dispatchEvent({ type: 'change' });
  provSel.value = 'gemini';
  provSel.dispatchEvent({ type: 'change' });
  assert.strictEqual(listResolvers.length, 2);
  // Phản hồi của gemini đến trước, của empty_prov đến muộn
  listResolvers[1].resolve({ model_names: ['late-good'] });
  await flush();
  listResolvers[0].resolve({ model_names: ['stale-bad'] });
  await flush();
  assert.ok(dialog.textContent.includes('late-good'));
  assert.ok(!dialog.textContent.includes('stale-bad'), 'Phản hồi muộn của nhà cung cấp trước phải bị bỏ');
  vm.runInContext('_uiCloseDialog(false)', vmCtx);
  customApiHandler = null;

  // === 3. THIẾT LẬP: Cách viết (5.5) và Vai AI (5.6) ===
  // Đủ 4 luật next.style, 7 luật next.roles, 4 luật next.tools
  assert.strictEqual(ctxObj._uiSelectNext('style', { conflict: true }, { scope: 'Thiết lập của sách' }).id, 'conflict');
  assert.strictEqual(ctxObj._uiSelectNext('style', { dirty: true }, { k: 2 }).id, 'dirty');
  assert.strictEqual(ctxObj._uiSelectNext('style', { global: true }, { b: 1 }).id, 'global');
  assert.strictEqual(ctxObj._uiSelectNext('style', { nothing: true }, {}).id, 'nothing');

  assert.strictEqual(ctxObj._uiSelectNext('roles', { conflict: true }, { scope: 'Thiết lập của sách' }).id, 'conflict');
  assert.strictEqual(ctxObj._uiSelectNext('roles', { dirty: true }, { k: 1 }).id, 'dirty');
  assert.strictEqual(ctxObj._uiSelectNext('roles', { model_gone: true }, { role: 'Viết chương', model: 'old-m' }).id, 'model_gone');
  assert.strictEqual(ctxObj._uiSelectNext('roles', { test_failed: true }, { model: 'bad-m' }).id, 'test_failed');
  assert.strictEqual(ctxObj._uiSelectNext('roles', { global: true }, {}).id, 'global');
  assert.strictEqual(ctxObj._uiSelectNext('roles', { own_roles: true }, { k: 1, roles: 'Viết chương' }).id, 'own_roles');
  assert.strictEqual(ctxObj._uiSelectNext('roles', { nothing: true }, {}).id, 'nothing');

  assert.strictEqual(ctxObj._uiSelectNext('tools', { backing_up: true }, {}).id, 'backing_up');
  assert.strictEqual(ctxObj._uiSelectNext('tools', { no_backup: true }, {}).id, 'no_backup');
  assert.strictEqual(ctxObj._uiSelectNext('tools', { backup_old: true }, { d: 10 }).id, 'backup_old');
  assert.strictEqual(ctxObj._uiSelectNext('tools', { nothing: true }, { when: 'hôm nay lúc 10:00' }).id, 'nothing');

  vm.runInContext('_presetsResetSessionState(); _setRailMode("book");', vmCtx);
  loc.hash = '#/presets/style';
  await ctxObj.renderPresetsScreen(appRoot, 'style');
  assert.ok(!appRoot.textContent.includes('Thiết lập sẵn'), 'Không còn chữ Thiết lập sẵn');
  assert.ok(!appRoot.textContent.includes('Từng đoạn (Sắp có)'), 'Không hiện Từng đoạn (Sắp có)');
  const scanStyle = ctxObj._uiScanDisplayText(appRoot);
  assert.ok(scanStyle.ok, `Quét chữ Cách viết có lỗi: ${JSON.stringify(scanStyle.issues)}`);
  // Ô theo chung / đặt riêng / trả về chung
  assert.ok(appRoot.textContent.includes('Theo Thiết lập chung'));
  assert.ok(appRoot.textContent.includes('Riêng cho sách này'));
  // Sách đang lưu refine_unit="segment" -> không nút nào ở Cách sửa văn được aria-pressed="true"
  const unitGroup = appRoot.querySelectorAll('.seg').find(g => g.getAttribute('aria-label') === 'Cách sửa văn');
  assert.ok(unitGroup && unitGroup.querySelectorAll('button').every(b => b.getAttribute('aria-pressed') === 'false'));

  // Đổi ô Văn phong -> chuyển sang Vai AI KHÔNG hỏi và giữ bản đang sửa
  const styleTa = doc.body.querySelector('#tl-style');
  styleTa.value = 'Văn phong mới giữ qua tab';
  styleTa.dispatchEvent({ type: 'input' });
  assert.ok(appRoot.textContent.includes('1 thay đổi chưa lưu.'));
  // Đổi phạm vi khi dirty -> hiện hộp hỏi
  btnByText(appRoot, 'Thiết lập chung').click();
  assert.ok(activeConfirm(), 'Đổi phạm vi khi có thay đổi chưa lưu phải hỏi');
  btnByText(activeConfirm(), 'Ở lại').click();
  await flush();

  await ctxObj.renderPresetsScreen(appRoot, 'roles');
  assert.ok(appRoot.textContent.includes('1 thay đổi chưa lưu.'), 'Đổi trang con phải giữ thay đổi chưa lưu');
  const scanRoles = ctxObj._uiScanDisplayText(appRoot);
  assert.ok(scanRoles.ok, `Quét chữ Vai AI có lỗi: ${JSON.stringify(scanRoles.issues)}`);

  // Kiểm đúng ô theo từng vai (outline có cả ngân sách & dự phòng; plan_unit có ngân sách không có dự phòng; card_suggest không có cả hai)
  assert.ok(appRoot.querySelector('#fb-outline') && appRoot.querySelector('#b-outline'));
  assert.ok(!appRoot.querySelector('#fb-plan_unit') && appRoot.querySelector('#b-plan_unit'));
  assert.ok(!appRoot.querySelector('#fb-card_suggest') && !appRoot.querySelector('#b-card_suggest'));

  // Số sai (nhiệt độ 5) + dấu phẩy hợp lệ -> mở đúng vai sai và focus ô sai
  const tDraft = doc.body.querySelector('#t-draft');
  tDraft.value = '5,5';
  tDraft.dispatchEvent({ type: 'input' });
  btnByText(appRoot.querySelector('.savebar'), 'Lưu').click();
  await flush();
  assert.ok(appRoot.querySelector('#rl-draft').classList.contains('is-open'), 'Lỗi phải mở đúng vai sai');
  assert.ok(appRoot.textContent.includes('Nhiệt độ của vai Viết chương phải là một số từ 0 đến 2.'));
  tDraft.value = '0,7';
  tDraft.dispatchEvent({ type: 'input' });

  // Lưu -> khóa không hiện (candidate_caps, foreshadow_limits, brief_text_chars, refine_unit="segment") còn nguyên
  let savedPresetBody = null;
  customApiHandler = async (url, opts) => {
    if (opts.method === 'PUT' && url.includes('/api/presets')) {
      savedPresetBody = opts.body.config_json;
      return { book_id: DATA.book.id, config_json: savedPresetBody, effective_preset: DATA.bookPreset.effective_preset };
    }
    return {};
  };
  btnByText(appRoot.querySelector('.savebar'), 'Lưu').click();
  await flush(); await flush();
  assert.strictEqual(savedPresetBody.refine_unit, 'segment', 'Lưu ô khác không đổi refine_unit=segment');
  assert.strictEqual(JSON.stringify(savedPresetBody.candidate_caps), JSON.stringify({ total_chars: 210000 }));
  assert.strictEqual(JSON.stringify(savedPresetBody.foreshadow_limits), JSON.stringify({ major_open_cap: 6 }));
  assert.strictEqual(savedPresetBody.brief_text_chars, 52000);
  assert.strictEqual(savedPresetBody.role_temperatures.draft, 0.7, 'Dấu phẩy phải đổi thành số 0.7');
  customApiHandler = null;

  // === 4. CÔNG CỤ (5.7) ===
  loc.hash = '#/tools';
  await ctxObj.renderToolsScreen(appRoot);
  const scanTools = ctxObj._uiScanDisplayText(appRoot);
  assert.ok(scanTools.ok, `Quét chữ Công cụ có lỗi: ${JSON.stringify(scanTools.issues)}`);
  assert.ok(appRoot.textContent.includes('1,2 triệu'), 'Định dạng số lớn 1,2 triệu');
  assert.ok(appRoot.textContent.includes('640 nghìn'), 'Định dạng số lớn 640 nghìn');
  const muraRow = appRoot.querySelectorAll('tr').find(tr => tr.textContent.includes('Chiều trên đồi thông'));
  assert.ok(!muraRow.querySelector('button'), 'Sách chưa gọi lần nào không có nút Mở');

  // Bấm Sao lưu hai lần chỉ gửi 1 lần và khóa nút kèm lý do
  let bkCalls = 0;
  let resolveBk = null;
  customApiHandler = async (url, opts) => {
    if (opts.method === 'POST' && url === '/api/backups') {
      bkCalls++;
      return new Promise((r) => { resolveBk = r; });
    }
    if (url === '/api/backups') return JSON.parse(JSON.stringify(DATA.backups));
    if (url === '/api/about') return JSON.parse(JSON.stringify(DATA.about));
    if (url.startsWith('/api/token_usage')) return JSON.parse(JSON.stringify(DATA.tokenUsage));
    return {};
  };
  btnByText(appRoot, 'Sao lưu ngay').click();
  const lockedBkBtn = btnByText(appRoot, 'Đang sao lưu');
  assert.strictEqual(lockedBkBtn.getAttribute('aria-disabled'), 'true');
  lockedBkBtn.click();
  assert.strictEqual(bkCalls, 1, 'Bấm hai lần chỉ gửi một yêu cầu sao lưu');
  resolveBk({ ok: true });
  await flush(); await flush();

  // Bảng lần gọi AI tải lỗi -> chỉ thẻ đó báo lỗi, các thẻ khác vẫn bình thường
  customApiHandler = async (url) => {
    if (url === '/api/backups') return JSON.parse(JSON.stringify(DATA.backups));
    if (url === '/api/about') return JSON.parse(JSON.stringify(DATA.about));
    if (url.startsWith('/api/token_usage')) throw makeApiErr(500, 'er_unknown', 'boom');
    return {};
  };
  await ctxObj.renderToolsScreen(appRoot);
  assert.ok(appRoot.textContent.includes('Chưa tải được bảng lần gọi AI.'));
  assert.ok(appRoot.textContent.includes('Sao lưu và khôi phục'));
  assert.ok(appRoot.textContent.includes('Giới thiệu'));

  // Khôi phục hộp 4 dòng
  btnByText(appRoot, 'Khôi phục…').click();
  assert.strictEqual(dialog.querySelectorAll('.dlg-list li').length, 4, 'Hộp khôi phục có đúng 4 dòng');
  vm.runInContext('_uiCloseDialog(false)', vmCtx);

  // Ngăn kéo ghi công dựng thành chữ thuần (không chèn HTML)
  DATA.about.notice_text = 'Phông <b>Be Vietnam Pro</b>';
  await ctxObj.renderToolsScreen(appRoot);
  btnByText(appRoot, 'Xem các phần mã').click();
  assert.ok(drawer.textContent.includes('<b>Be Vietnam Pro</b>'), 'notice_text phải hiện nguyên văn thành chữ');
  assert.ok(!drawer.querySelector('b'), 'notice_text không được chèn HTML');
  vm.runInContext('_uiCloseDrawer(false)', vmCtx);

  // Vai AI: model không còn trong Cài đặt vẫn hiện rl_model_gone, không tự đổi
  customApiHandler = null;
  DATA.bookPreset.config_json.role_models.outline = 'deleted-old-model';
  vm.runInContext('_presetsResetSessionState(); _setRailMode("book");', vmCtx);
  loc.hash = '#/presets/roles';
  await ctxObj.renderPresetsScreen(appRoot, 'roles');
  const outlineSel = doc.body.querySelector('#m-outline');
  assert.strictEqual(outlineSel.value, 'deleted-old-model', 'Model đã xóa không được tự đổi');
  assert.ok(outlineSel.textContent.includes('không còn trong Cài đặt'), 'Phải gắn nhãn rl_model_gone');
  assert.ok(appRoot.querySelector('.next').dataset.ruleId === 'model_gone', 'next.roles phải chọn luật model_gone');

  // Kiểm _uiAuditKitDom trên màn Công cụ và Vai AI
  const auditRoles = ctxObj._uiAuditKitDom(appRoot);
  assert.strictEqual(auditRoles.infoButtonsMissingKey, 0, `Vai AI thiếu khóa info: ${JSON.stringify(auditRoles.missingInfoKeys)}`);
  assert.strictEqual(auditRoles.nestedButtons, 0, 'Vai AI không được lồng nút');
  customApiHandler = null;
  ranToEnd = true;
})().catch((err) => { console.error(err); process.exit(1); });
"""


def test_ui_settings_8b9a_all_screens(tmp_path: Path) -> None:
    """Chạy kiểm thử X2 cho Cài đặt, Ô chọn model, Cách viết, Vai AI, Công cụ."""
    data = _build_fixture(tmp_path)
    _run_node(_NODE_HARNESS, data, tmp_path)


_RECHECK_CASES = {
    "save_provider_redraw": r"""
  for (const adding of [false, true]) {
    await openSettings();
    if (adding) btnByText(appRoot, 'Thêm nhà cung cấp').click();
    const name = adding ? 'Nhà cung cấp mới' : 'gemini';
    const id = adding ? 'cd-new-url' : 'cd-url-gemini';
    const route = adding ? 'POST /api/providers' : 'PUT /api/providers/gemini';
    const d = defer();
    routes[route] = () => d.promise;
    if (adding) type($('cd-new-name'), 'new-provider');
    type($(id), 'https://draft.example.test/v1');
    btnByText(provRow(name), 'Lưu').click();
    $(id).focus();
    $(id).setSelectionRange(8, 13);
    // Đổi model mặc định dựng lại thẻ AI ngay trong lúc lưu.
    const sel = appRoot.querySelectorAll('select').find(e => e.children.some(o => o.value === 'gemini-2.5-pro'));
    routes['PUT /api/models/default'] = () => copy(DATA.providers);
    pick(sel, 'gemini-2.5-pro');
    await settle();
    eq(btnByText(provRow(name), 'Lưu').disabled, true);
    eq(doc.activeElement, $(id));
    eq($(id).selectionStart, 8); eq($(id).selectionEnd, 13);
    d.reject(makeApiErr(500, 'cd_config_save_failed', 'chi tiet luu'));
    await settle();
    eq($(id).value, 'https://draft.example.test/v1');
    eq(btnByText(provRow(name), 'Lưu').disabled, false);
    ok(provRow(name).textContent.includes('chi tiet luu'));
    routes[route] = () => copy(DATA.providers);
    const before = sent(route).length;
    btnByText(provRow(name), 'Lưu').click(); await settle();
    eq(sent(route).length, before + 1);
  }
""",
    "provider_test_changed_and_rename": r"""
  await openSettings();
  const route = 'POST /api/providers/check_connection';
  routes[route] = () => ({ model: 'gemini-2.5-flash', elapsed_ms: 1200 });
  btnByText(provRow('gemini'), 'Thử kết nối').click(); await settle();
  ok(provRow('gemini').querySelector('.srow-r').textContent.includes('Kết nối được'));
  type($('cd-name-gemini'), 'ten-moi');
  ok(provRow('gemini').querySelector('.srow-r').textContent.includes('Kết nối được'));
  type($('cd-key-gemini'), 'FAKE-CHUA-THU');
  eq(provRow('gemini').querySelector('.srow-r').textContent, '');
  ok(!provRow('gemini').textContent.includes('trả lời sau'));
  ok(!appRoot.querySelector('.next').textContent.includes('Kết nối được'));
  routes[route] = () => { throw makeApiErr(502, 'cd_test_fail', 'fake', {}, 'auth_error'); };
  btnByText(provRow('gemini'), 'Thử kết nối').click(); await settle();
  ok(provRow('gemini').querySelector('.srow-r').textContent.length > 0);
  type($('cd-url-gemini'), 'https://draft.example.test/v1');
  eq(provRow('gemini').querySelector('.srow-r').textContent, '');
  ok(!provRow('gemini').textContent.includes('fake'));
  const d = defer(); routes[route] = () => d.promise;
  btnByText(provRow('gemini'), 'Thử kết nối').click();
  type($('cd-name-gemini'), 'ten-moi-nua');
  const payload = copy(DATA.providers);
  payload.providers.find(p => p.name === 'gemini').name = 'ten-moi-nua';
  for (const m of payload.models) if (m.provider === 'gemini') m.provider = 'ten-moi-nua';
  routes['PUT /api/providers/gemini'] = () => payload;
  btnByText(provRow('gemini'), 'Lưu').click(); await settle();
  d.resolve({ model: 'gemini-2.5-flash', elapsed_ms: 1200 }); await settle();
  ok(provRow('ten-moi-nua').textContent.includes('trả lời sau 1,2 giây'));
""",
    "quick_dialog_provider_switch": r"""
  routes['PUT /api/providers'] = () => ({});
  routes['POST /api/providers/list_models'] = () => ({model_names: []});
  ctxObj.openQuickAiDialog();
  pick($('qa-prov'), 'other');
  type($('qa-name'), 'ten-thu'); type($('qa-url'), 'https://draft.example.test/v1');
  type($('qa-model'), 'model-thu'); type($('qa-key'), 'FAKE-KEY-THU');
  pick($('qa-prov'), 'gemini'); pick($('qa-prov'), 'other');
  eq($('qa-name').value, 'ten-thu'); eq($('qa-url').value, 'https://draft.example.test/v1');
  eq($('qa-model').value, 'model-thu');
""",
    "quick_dialog_edit": r"""
  routes['PUT /api/providers'] = () => ({});
  routes['POST /api/providers/list_models'] = () => ({model_names: []});
  ctxObj.openQuickAiDialog();
  pick($('qa-prov'), 'other');
  type($('qa-name'), 'ten-thu'); type($('qa-url'), 'https://draft.example.test/v1');
  type($('qa-model'), 'model-thu'); type($('qa-key'), 'FAKE-KEY-THU');
  const d = defer(); routes['POST /api/providers/check_connection'] = () => d.promise;
  btnByText(dialog, 'Thử và lưu').click(); await settle();
  type($('qa-key'), 'FAKE-MOI');
  d.resolve({model: 'model-thu', elapsed_ms: 500}); await settle();
  ok(!btnByText(dialog, 'Xong')); ok(!dialog.textContent.includes('Kết nối được'));
  eq(btnByText(dialog, 'Thử và lưu').disabled, false);
  btnByText(dialog, 'Thử và lưu').click(); await settle();
  ok(btnByText(dialog, 'Xong'));
  type($('qa-model'), 'model-moi');
  ok(btnByText(dialog, 'Thử và lưu')); ok(!btnByText(dialog, 'Xong'));
""",
    "preset_save_error_and_locked_controls": r"""
  await freshPresets('style');
  type($('tl-style'), 'văn phong sửa');
  const d = defer(); routes['PUT /api/presets'] = () => d.promise;
  barBtn('Lưu').click();
  eq(barBtn('Bỏ thay đổi').disabled, true);
  btnByText(appRoot, 'Thiết lập chung').click(); await settle();
  ok(!activeConfirm());
  eq(appRoot.querySelector('.page-title').textContent, 'Thiết lập của sách');
  d.reject(makeApiErr(500, 'set_save_failed', 'chi tiet thiet lap')); await settle();
  ok(appRoot.querySelector('.tech').textContent.includes('chi tiet thiet lap'));
  eq($('tl-style').value, 'văn phong sửa');
""",
    "preset_budget_open_roles_leave_test_all": r"""
  await freshPresets('roles');
  for (const key of ['outline', 'draft']) {
    const row = roleRow(key);
    if (!row.classList.contains('is-open')) row.querySelector('.role-go').click();
  }
  type($('b-outline'), 'sai 123');
  barBtn('Lưu').click(); await settle();
  eq($('b-outline').value, 'sai 123');
  // mỗi lúc một vai mở: ô sai nằm ở vai nào thì vai ấy mở
  eq(['outline', 'draft'].map((key) => roleRow(key).classList.contains('is-open')).join(), 'true,false');
  barBtn('Bỏ thay đổi').click(); await settle();
  const d = defer(); routes['POST /api/providers/check_connection'] = () => d.promise;
  btnByText(appRoot.querySelector('.next'), 'Thử mọi model').click(); await settle();
  const before = sent('POST /api/providers/check_connection').length;
  eq(before, 1);
  eq(await guard()('#/shelf'), true);
  loc.hash = '#/shelf'; vm.runInContext('_presetsResetSessionState()', vmCtx);
  d.resolve({ model: 'gemini-2.5-flash', elapsed_ms: 500 }); await settle();
  eq(sent('POST /api/providers/check_connection').length, before);
""",
    "backup_error_without_code": r"""
  loc.hash = '#/tools'; await ctxObj.renderToolsScreen(appRoot);
  routes['POST /api/backups'] = () => { throw makeApiErr(500, '', 'loi may chu'); };
  btnByText(appRoot, 'Sao lưu ngay').click(); await settle();
  ok(toasts.at(-1).msg.includes('Việc vừa rồi chưa xong'));
  ok(!toasts.at(-1).msg.includes('Đã tạo bản sao lưu'));
  routes['POST /api/backups'] = () => { throw makeApiErr(500, 'cc_backup_verify_failed', 'loi doc lai'); };
  btnByText(appRoot, 'Sao lưu ngay').click(); await settle();
  ok(toasts.at(-1).msg.includes('Đã tạo bản sao lưu, nhưng đọc lại thì không được'));
""",
}


@pytest.mark.parametrize("name", list(_RECHECK_CASES))
def test_ui_settings_recheck(name: str, tmp_path: Path) -> None:
    from test_ui_settings_8b9a_fix import _run_case

    _run_case(_RECHECK_CASES[name], _build_fixture(tmp_path), tmp_path)
