"""Kiểm thử X3: bộ thành phần dùng chung 5.1, hộp thoại 5.4, tĩnh, quét màu và tương phản §3.2."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from fastapi.testclient import TestClient

from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
APP_DIR = REPO_ROOT / "app"


def _run_node(script: str) -> dict:
    env = {"PATH": os.environ.get("PATH", "")}
    if "SystemRoot" in os.environ:
        env["SystemRoot"] = os.environ["SystemRoot"]
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"Node lỗi ({proc.returncode}):\n{proc.stderr}"
    return json.loads(proc.stdout.strip())


def test_no_native_confirm_or_alert_and_no_app_link_to_kit() -> None:
    """Không còn gọi window.confirm/window.alert gốc trong web/js và không có đường từ web/ hay app/ tới ui_kit."""
    native_call_re = re.compile(r"(?<!['\"])\b(?:window\.)?(?:confirm|alert)\s*\(")
    offenders: list[str] = []
    for js_file in sorted((WEB_DIR / "js").glob("*.js")):
        for idx, line in enumerate(js_file.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("//") or stripped.startswith("*"):
                continue
            if native_call_re.search(line):
                offenders.append(f"{js_file.name}:{idx}: {stripped}")
    assert offenders == [], f"Vẫn còn confirm/alert gốc trong web/js: {offenders}"

    # Không có đường dẫn từ app/ hay web/ tới tests/ui_kit.html hoặc ui_kit.js
    kit_refs: list[str] = []
    for base in (APP_DIR, WEB_DIR):
        for f in base.rglob("*"):
            if f.is_file() and f.suffix in (".py", ".html", ".js", ".css"):
                txt = f.read_text(encoding="utf-8", errors="ignore")
                if "ui_kit.html" in txt or "ui_kit.js" in txt:
                    kit_refs.append(str(f.relative_to(REPO_ROOT)))
    assert kit_refs == [], f"Phát hiện liên kết từ app/web tới trang kiểm: {kit_refs}"


def test_index_html_assets_have_version_and_serve_200(tmp_path: Path) -> None:
    """Mọi tệp CSS/JS trong web/index.html đều có ?v=... và tải trả HTTP 200."""
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    css_hrefs = re.findall(r'<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"', html)
    js_srcs = re.findall(r'<script[^>]+src="([^"]+)"', html)
    all_assets = css_hrefs + js_srcs
    assert len(all_assets) >= 15

    missing_ver = [u for u in all_assets if "?v=" not in u]
    assert missing_ver == [], f"Tài nguyên thiếu ?v=... trong web/index.html: {missing_ver}"

    app = create_app(database_path=tmp_path / "assets.db", config_path=tmp_path / "cfg.toml")
    client = TestClient(app)
    for asset in all_assets:
        path_only = "/" + asset.split("?", 1)[0].lstrip("/")
        res = client.get(path_only)
        assert res.status_code == 200, f"Tài nguyên {path_only} trả {res.status_code}"


def test_index_html_versions_follow_file_content() -> None:
    """Số ?v= là 8 ký tự đầu mã băm của file, nên sửa file mà quên đổi số thì test này hỏng.

    Trình duyệt giữ file cũ khi ?v= không đổi, nên quên đổi số là người dùng gặp màn trống sau khi cập nhật.
    Giới hạn: chỉ xét CSS và JS mà web/index.html gọi thẳng; phông chữ gọi từ tokens.css không có ?v=.
    """
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assets = re.findall(r'(?:href|src)="((?:css|js)/[^"?]+)\?v=([^"]*)"', html)
    assert len(assets) >= 15
    wrong = []
    for name, version in assets:
        # Bỏ ký tự CR để máy lấy mã về với kiểu xuống dòng khác vẫn ra cùng số
        want = hashlib.sha256((WEB_DIR / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:8]
        if version != want:
            wrong.append(f"{name}?v={want} (đang là {version})")
    assert wrong == [], "Sửa số ?v= trong web/index.html thành:\n" + "\n".join(wrong)


def test_no_hardcoded_colors_outside_tokens_and_decor() -> None:
    """Quét mã màu hex và rgb/rgba trên web/css và web/js: không có ngoài tokens.css và decor.css.

    Hai file vẽ tranh Non nước bằng canvas được giữ màu mực và vàng của tranh (DESIGN.md §12).
    """
    painting_files = ("landscape_props.js", "landscape_still.js")
    color_re = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\s*\(")
    violations: list[str] = []

    for css_file in sorted((WEB_DIR / "css").glob("*.css")):
        if css_file.name in ("tokens.css", "decor.css"):
            continue
        for idx, line in enumerate(css_file.read_text(encoding="utf-8").splitlines(), 1):
            if color_re.search(line):
                violations.append(f"web/css/{css_file.name}:{idx}: {line.strip()}")

    for js_file in sorted((WEB_DIR / "js").glob("*.js")):
        if js_file.name in painting_files:
            continue
        for idx, line in enumerate(js_file.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("//") or stripped.startswith("*"):
                continue
            # Ngoại lệ duy nhất: câu hướng dẫn mẫu '#8a3b2c' của khóa color_hex_invalid trong ui_text.js
            if js_file.name == "ui_text.js" and "color_hex_invalid:" in line:
                continue
            if color_re.search(line):
                violations.append(f"web/js/{js_file.name}:{idx}: {stripped}")

    assert violations == [], f"Phát hiện mã màu cứng ngoài tokens.css/decor.css: {violations}"


def _parse_hex_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rel_luminance(rgb: tuple[int, int, int]) -> float:
    def _chan(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


def _contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _rel_luminance(_parse_hex_rgb(fg_hex))
    l2 = _rel_luminance(_parse_hex_rgb(bg_hex))
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def test_wcag_contrast_pairs_section_3_2() -> None:
    """Đo và in độ tương phản WCAG §3.2 từ web/css/tokens.css; chữ dùng thực tế >= 4,5:1."""
    css = (WEB_DIR / "css" / "tokens.css").read_text(encoding="utf-8")
    light_block = css[css.index(':root, [data-theme="light"]') : css.index('[data-theme="dark"]')]
    dark_block = css[css.index('[data-theme="dark"]') :]

    def _extract_vars(block: str) -> dict[str, str]:
        found = dict(re.findall(r"(--[a-zA-Z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\s*;", block))
        for name, target in re.findall(r"(--rail[a-z0-9-]*)\s*:\s*var\((--[a-z0-9-]+)\)\s*;", block):
            found[name] = found[target]
        return found

    light = _extract_vars(light_block)
    dark = _extract_vars(dark_block)

    pairs_light = [
        ("ink", "paper"),
        ("ink", "card"),
        ("ink-2", "paper"),
        ("ink-2", "card"),
        ("ink-3", "paper"),
        ("ink-3", "card"),
        ("accent-text", "paper"),
        ("accent-text", "card"),
        ("on-accent", "accent"),
        ("on-seal", "seal"),
        ("danger", "paper"),
        ("danger", "card"),
        ("ok", "paper"),
        ("ok", "card"),
        ("mark-block", "paper"),
        ("mark-observe", "paper"),
        ("mark-observe", "card"),
        ("rail-ink", "rail"),
        ("rail-ink-2", "rail"),
    ]
    pairs_dark = [
        ("ink", "paper"),
        ("ink", "card"),
        ("ink-2", "paper"),
        ("ink-2", "card"),
        ("ink-3", "paper"),
        ("ink-3", "card"),
        ("accent-text", "paper"),
        ("accent-text", "card"),
        ("on-accent", "accent"),
        ("on-seal", "seal"),
        ("danger", "paper"),
        ("danger", "card"),
        ("ok", "paper"),
        ("ok", "card"),
        ("mark-block", "paper"),
        ("mark-observe", "paper"),
        ("mark-observe", "card"),
        ("mark-observe", "paper-2"),
        ("rail-ink", "rail"),
        ("rail-ink-2", "rail"),
    ]

    print("\n[X3] WCAG 2.1 contrast ratios (Giấy dó / light):")
    for fg, bg in pairs_light:
        ratio = _contrast_ratio(light[f"--{fg}"], light[f"--{bg}"])
        print(f"  light --{fg} ({light[f'--{fg}']}) on --{bg} ({light[f'--{bg}']}): {ratio:.2f}:1")
        assert ratio >= 4.5, f"Giấy dó --{fg} trên --{bg} dưới 4,5:1 ({ratio:.2f}:1)"

    # Kiểm riêng cặp cần tránh Giấy dó --mark-observe trên --paper-2 (< 4.5) và chắc app.css đặt mức .observe trên --card
    avoided_ratio = _contrast_ratio(light["--mark-observe"], light["--paper-2"])
    print(f"  [tránh] light --mark-observe on --paper-2: {avoided_ratio:.2f}:1 (dùng nền --card thay vì --paper-2)")
    app_css = (WEB_DIR / "css" / "app.css").read_text(encoding="utf-8")
    assert ".lvl.observe" in app_css and "var(--card)" in app_css

    print("[X3] WCAG 2.1 contrast ratios (Sơn mài / dark):")
    for fg, bg in pairs_dark:
        ratio = _contrast_ratio(dark[f"--{fg}"], dark[f"--{bg}"])
        print(f"  dark  --{fg} ({dark[f'--{fg}']}) on --{bg} ({dark[f'--{bg}']}): {ratio:.2f}:1")
        assert ratio >= 4.5, f"Sơn mài --{fg} trên --{bg} dưới 4,5:1 ({ratio:.2f}:1)"


def test_kit_behaviors_ime_lock_proposals_save_and_async_confirm_guard() -> None:
    """Kiểm hành vi 5.1 & 5.4: khóa chuột/phím, bộ gõ isComposing, giữ chữ, 4 trạng thái lưu, hộp hỏi hủy/nhận, async leave guard."""
    res = _run_node(
        """
        const fs = require('fs'), vm = require('vm');
        class El {
          constructor(tag) {
            this.nodeType = 1;
            this.tagName = tag.toUpperCase();
            this.childNodes = [];
            this.parentElement = null;
            this.attributes = {};
            this.dataset = {};
            this.listeners = {};
            this.style = { setProperty: () => {} };
            this.value = '';
            this.disabled = false;
            this._cls = new Set();
            this.classList = {
              add: (...a) => a.forEach(x => x && this._cls.add(x)),
              remove: (...a) => a.forEach(x => this._cls.delete(x)),
              toggle: (x, f) => {
                const on = f === undefined ? !this._cls.has(x) : Boolean(f);
                if (on) this._cls.add(x); else this._cls.delete(x);
                return on;
              },
              contains: (x) => this._cls.has(x),
            };
          }
          get className() { return [...this._cls].join(' '); }
          set className(v) { this._cls = new Set(String(v || '').split(/\\s+/).filter(Boolean)); }
          get id() { return this.attributes.id || ''; }
          set id(v) { this.attributes.id = String(v); }
          get children() { return this.childNodes.filter(c => c.nodeType === 1); }
          get textContent() { return this.childNodes.map(c => c.nodeType === 3 ? c.nodeValue : c.textContent).join(''); }
          set textContent(v) { this.childNodes = []; if (v !== null && v !== undefined && String(v) !== '') this.childNodes.push({ nodeType: 3, nodeValue: String(v) }); }
          appendChild(c) { c.parentElement = this; c.ownerDocument = this.ownerDocument; this.childNodes.push(c); return c; }
          append(...xs) { xs.forEach(x => typeof x === 'string' ? this.childNodes.push({ nodeType: 3, nodeValue: x }) : x && this.appendChild(x)); }
          replaceChildren(...xs) { this.childNodes = []; this.append(...xs); }
          setAttribute(k, v) { this.attributes[k] = String(v); }
          getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
          hasAttribute(k) { return k in this.attributes; }
          removeAttribute(k) { delete this.attributes[k]; }
          addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
          dispatch(ev, payload) {
            let stoppedImmediate = false;
            const e = Object.assign({
              type: ev,
              target: this,
              defaultPrevented: false,
              preventDefault() { this.defaultPrevented = true; },
              stopPropagation() {},
              stopImmediatePropagation() { stoppedImmediate = true; },
            }, payload || {});
            for (const fn of (this.listeners[ev] || [])) {
              fn(e);
              if (stoppedImmediate) break;
            }
            return e;
          }
          focus() { this.ownerDocument.activeElement = this; }
          blur() {}
          select() {}
          contains(node) {
            if (!node) return false;
            let cur = node;
            while (cur) {
              if (cur === this) return true;
              cur = cur.parentElement;
            }
            return false;
          }
          closest(sel) {
            let cur = this;
            while (cur) {
              if (sel.startsWith('.') ? cur.classList.contains(sel.slice(1)) : cur.tagName.toLowerCase() === sel.toLowerCase()) return cur;
              cur = cur.parentElement;
            }
            return null;
          }
          getBoundingClientRect() { return { left: 10, right: 120, top: 10, bottom: 44, width: 110, height: 34 }; }
          querySelectorAll(sel) {
            const out = [];
            const walk = (n) => {
              for (const c of n.childNodes) {
                if (c.nodeType === 1) {
                  if (sel.startsWith('#') ? c.id === sel.slice(1) : sel.startsWith('.') ? c.classList.contains(sel.slice(1)) : c.tagName.toLowerCase() === sel.toLowerCase()) out.push(c);
                  walk(c);
                }
              }
            };
            walk(this);
            return out;
          }
          querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
        }

        const docListeners = {};
        const doc = {
          documentElement: new El('html'),
          body: new El('body'),
          activeElement: null,
          createElement(t) { const e = new El(t); e.ownerDocument = doc; return e; },
          createElementNS(_ns, t) { const e = new El(t); e.ownerDocument = doc; return e; },
          createTextNode(s) { return { nodeType: 3, nodeValue: String(s) }; },
          getElementById(id) { return doc.body.querySelector('#' + id); },
          querySelector(s) { return doc.body.querySelector(s); },
          querySelectorAll(s) { return doc.body.querySelectorAll(s); },
          contains(node) { return Boolean(node && (node === doc.body || doc.body.contains(node))); },
          addEventListener(ev, fn) { (docListeners[ev] = docListeners[ev] || []).push(fn); },
          removeEventListener(ev, fn) { if (docListeners[ev]) docListeners[ev] = docListeners[ev].filter(f => f !== fn); },
          dispatch(ev, payload) {
            const e = Object.assign({ type: ev, preventDefault() {}, stopPropagation() {} }, payload || {});
            for (const fn of [...(docListeners[ev] || [])]) fn(e);
          },
        };
        doc.body.ownerDocument = doc;

        const pop = doc.createElement('div'); pop.id = 'ui-pop';
        const menu = doc.createElement('div'); menu.id = 'ui-menu';
        const scrim = doc.createElement('div'); scrim.id = 'ui-scrim';
        const dialog = doc.createElement('div'); dialog.id = 'ui-dialog';
        const drawer = doc.createElement('aside'); drawer.id = 'ui-drawer';
        const toast = doc.createElement('div'); toast.id = 'toast-container';
        const modal = doc.createElement('div'); modal.id = 'modal-root';
        // Trang thật (index.html) để hộp thoại ẩn sẵn; đang mở thì _uiConfirm xếp chồng lên trên (8b.8c)
        dialog.hidden = true;
        doc.body.append(pop, menu, scrim, dialog, drawer, toast, modal);

        const win = {
          innerWidth: 1360, innerHeight: 820,
          location: { hash: '#/books/1/chapters/1/edit' },
          addEventListener() {}, removeEventListener() {},
          matchMedia: () => ({ matches: false }),
        };
        const storage = {};
        const ctx = {
          document: doc, window: win,
          localStorage: { getItem: (k) => (k in storage ? storage[k] : null), setItem: (k, v) => { storage[k] = String(v); } },
          requestAnimationFrame: (fn) => fn(),
          setTimeout, clearTimeout, console, Date, Math, JSON, Object, Array, Set, Map, RegExp, String, Number, Boolean, Error, Promise,
          encodeURIComponent, decodeURIComponent,
        };
        ctx.globalThis = ctx;

        const vmCtx = vm.createContext(ctx);
        vm.runInContext(fs.readFileSync('web/js/ui_text.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/api.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/app.js', 'utf8'), vmCtx);
        ctx._uiBindGlobalUiEvents();

        (async () => {
          // 1. Nút khóa: nhấn chuột / Enter / Space KHÔNG chạy onClick, chỉ nhắc lý do
          let lockedCalled = 0;
          const lockedBtn = doc.createElement('button');
          lockedBtn.textContent = 'Sửa văn';
          const lockedWhy = doc.createElement('span');
          ctx._uiBindLockedButton(lockedBtn, lockedWhy, 'Chương sau đã có chữ.');
          lockedBtn.addEventListener('click', (ev) => {
            if (!ev.defaultPrevented) lockedCalled++;
          });
          lockedBtn.dispatch('click');
          lockedBtn.dispatch('keydown', { key: 'Enter' });
          lockedBtn.dispatch('keydown', { key: ' ' });

          // 2. Sửa thay chỗ xem + bộ gõ isComposing + giữ xuống dòng + giữ chữ khi vẽ lại
          let savedValue = null;
          const draftMap = {};
          const inlineBox = ctx._uiRenderInlineEditable({
            key: 'note_demo',
            label: 'Tiểu sử',
            value: 'Dòng 1\\nDòng 2',
            draftStore: draftMap,
            onSave: (v) => { savedValue = v; },
          });
          inlineBox.querySelector('button').dispatch('click'); // bấm Sửa
          const ta = inlineBox.querySelector('textarea');
          ta.value = 'Dòng 1\\nDòng mới';
          ta.dispatch('input');
          ta.dispatch('keydown', { key: 'Escape', isComposing: true }); // đang gõ dấu -> KHÔNG thoát
          const stillEditingAfterImeEsc = Boolean(inlineBox.querySelector('textarea'));
          // Vẽ lại với cùng draftStore phải giữ chữ đang gõ
          const inlineRebuilt = ctx._uiRenderInlineEditable({
            key: 'note_demo',
            label: 'Tiểu sử',
            value: 'Dòng 1\\nDòng 2',
            draftStore: draftMap,
            onSave: (v) => { savedValue = v; },
          });
          const keptDraftText = inlineRebuilt.querySelector('textarea') ? inlineRebuilt.querySelector('textarea').value : '';
          const inlineSaveBtn = inlineRebuilt.querySelectorAll('button').find(b => b.textContent.trim() === 'Lưu');
          inlineSaveBtn.dispatch('click'); // Lưu

          // 4. 4 trạng thái lưu (lỗi giữ dấu nhưng không còn bóng + có Lưu lại)
          const saveEl = ctx._uiRenderSaveMark({ state: 'unsaved' });
          ctx._uiUpdateSaveMark(saveEl, { state: 'saved', timeText: '10:30' });
          const savedHasMark = Boolean(saveEl.querySelector('.save-mark'));
          let retryFired = 0;
          ctx._uiUpdateSaveMark(saveEl, { state: 'error', onRetry: () => { retryFired++; } });
          const errorHasMark = Boolean(saveEl.querySelector('.save-mark'));
          const retryBtn = saveEl.querySelector('button');
          if (retryBtn) retryBtn.dispatch('click');

          // 5. Hộp hỏi 5.4: hủy bằng Esc -> false; nhận -> true đúng 1 lần
          const pCancel = ctx._uiConfirm({ title: 'Rời trang?', confirmLabel: 'Đi', cancelLabel: 'Ở lại' });
          doc.dispatch('keydown', { key: 'Escape' });
          const cancelResult = await pCancel;

          const pOk = ctx._uiConfirm({ title: 'Xóa sách?', confirmLabel: 'Bỏ vào thùng rác', cancelLabel: 'Thôi', danger: true });
          const confirmBtn = dialog.querySelectorAll('button').find(b => b.textContent.includes('Bỏ vào thùng rác'));
          confirmBtn.dispatch('click');
          confirmBtn.dispatch('click'); // bấm lần 2 không trả thêm
          const okResult = await pOk;

          // 6. Kiểm _beforeLeaveGuard async không bị coi Promise là true
          let guardInvoked = 0;
          ctx.setBeforeLeaveGuard(async () => {
            guardInvoked++;
            const p = ctx._uiConfirm({ title: 'Còn chữ chưa lưu?', confirmLabel: 'Rời', cancelLabel: 'Ở lại' });
            doc.dispatch('keydown', { key: 'Escape' });
            return await p;
          });
          vm.runInContext("_currentHash = '#/books/1/chapters/1/edit';", vmCtx);
          win.location.hash = '#/shelf';
          await ctx.handleRouteChange();
          const hashAfterCancel = win.location.hash;

          console.log(JSON.stringify({
            lockedCalled,
            stillEditingAfterImeEsc,
            keptDraftText,
            savedValue,
            savedHasMark,
            errorHasMark,
            retryFired,
            cancelResult,
            okResult,
            guardInvoked,
            hashAfterCancel,
          }));
        })();
        """
    )
    assert res["lockedCalled"] == 0
    assert res["stillEditingAfterImeEsc"] is True
    assert res["keptDraftText"] == "Dòng 1\nDòng mới"
    assert res["savedValue"] == "Dòng 1\nDòng mới"
    assert res["savedHasMark"] is True
    assert res["errorHasMark"] is True
    assert res["retryFired"] == 1
    assert res["cancelResult"] is False
    assert res["okResult"] is True
    assert res["guardInvoked"] == 1
    assert res["hashAfterCancel"] == "#/books/1/chapters/1/edit"


def test_note_18_editor_context_pack_muted_and_messages() -> None:
    """Kiểm ghi chú 18 tại web/js/editor.js: dùng --ink-3 (.context-pack-status-muted), w_pack_cut và w_pack_dropped."""
    editor_src = (WEB_DIR / "js" / "editor.js").read_text(encoding="utf-8")
    assert "w_pack_cut" in editor_src
    assert "w_pack_dropped" in editor_src
    assert "context-pack-status-muted" in editor_src
    assert "context-pack-status-warn form-hint-danger" not in editor_src
    app_css = (WEB_DIR / "css" / "app.css").read_text(encoding="utf-8")
    assert ".context-pack-status-muted" in app_css
    assert "var(--ink-3)" in app_css


def test_regressions_10_2_dialogs_tabs_and_escape() -> None:
    """Hồi quy 10.2.1, 10.2.6(a-d): duyệt dàn ý chưa lưu, đếm chương xóa sách, hộp 409 đúng 3 nút, Esc lớp lồng nhau và giữ tiêu điểm tab."""
    res = _run_node(
        r"""
        const fs = require('fs'), vm = require('vm');
        class El {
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
            this.value = '';
            this.checked = false;
            this.offsetParent = {};
            this.scrollHeight = 90;
            this.clientHeight = 60;
            this.isConnected = true;
            this.classList = {
              _s: new Set(),
              add(...cs) { cs.forEach(c => c && this._s.add(c)); },
              remove(...cs) { cs.forEach(c => this._s.delete(c)); },
              toggle(c, f) { const on = f === undefined ? !this._s.has(c) : Boolean(f); on ? this._s.add(c) : this._s.delete(c); return on; },
              contains(c) { return this._s.has(c); },
            };
          }
          get className() { return [...this.classList._s].join(' '); }
          set className(v) { this.classList._s = new Set(String(v || '').split(/\s+/).filter(Boolean)); }
          get type() { return this.attributes.type || ''; }
          set type(v) { this.setAttribute('type', v); }
          get children() { return this.childNodes.filter(c => c.nodeType === 1); }
          get textContent() { return this.childNodes.map(c => c.nodeType === 3 ? c.nodeValue : c.textContent).join(''); }
          set textContent(v) { this.childNodes = []; if (v !== '' && v !== null && v !== undefined) this.appendChild(doc.createTextNode(String(v))); }
          appendChild(c) { c.parentElement = this; this.childNodes.push(c); return c; }
          append(...cs) { cs.forEach(c => this.appendChild(c)); }
          replaceChildren(...cs) { this.childNodes = []; cs.forEach(c => this.appendChild(c)); }
          setAttribute(k, v) { this.attributes[k] = String(v); if (k === 'id') this.id = String(v); }
          getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
          hasAttribute(k) { return k in this.attributes; }
          removeAttribute(k) { delete this.attributes[k]; }
          addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
          removeEventListener() {}
          focus() { doc.activeElement = this; }
          click() { this.dispatch('click'); }
          dispatch(ev, extra = {}) {
            const evt = Object.assign({
              type: ev,
              target: this,
              defaultPrevented: false,
              _stopped: false,
              preventDefault() { this.defaultPrevented = true; },
              stopPropagation() { this._stopped = true; },
              stopImmediatePropagation() { this._stopped = true; },
            }, extra);
            for (const fn of (this.listeners[ev] || [])) {
              fn(evt);
              if (evt._stopped) break;
            }
            return evt;
          }
          contains(other) {
            let cur = other;
            while (cur) { if (cur === this) return true; cur = cur.parentElement; }
            return false;
          }
          matches(sel) {
            return sel.split(',').some(p => _matchSimple(this, p.trim()));
          }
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
          getBoundingClientRect() { return { left: 10, right: 120, top: 10, bottom: 44, width: 110, height: 34 }; }
        }
        function _matchSimple(el, sel) {
          let rest = sel;
          const tagM = rest.match(/^[a-zA-Z0-9_-]+/);
          if (tagM) { if (el.tagName.toLowerCase() !== tagM[0].toLowerCase()) return false; rest = rest.slice(tagM[0].length); }
          const attrRe = /\[([a-zA-Z0-9_-]+)(?:=["']([^"']*)["'])?\]/g;
          let am;
          while ((am = attrRe.exec(rest)) !== null) {
            if (!el.hasAttribute(am[1])) return false;
            if (am[2] !== undefined && el.getAttribute(am[1]) !== am[2]) return false;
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
          const toks = sel.trim().split(/\s+/);
          if (!_matchSimple(el, toks[toks.length - 1])) return false;
          let cur = el.parentElement;
          let i = toks.length - 2;
          while (cur && i >= 0) { if (_matchSimple(cur, toks[i])) i--; cur = cur.parentElement; }
          return i < 0;
        }

        const docListeners = {};
        const winListeners = {};
        const doc = {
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
          removeEventListener() {},
          dispatchKey(ev, extra) {
            const evt = Object.assign({
              key: extra.key || '',
              target: extra.target || doc.activeElement || doc.body,
              defaultPrevented: false,
              _stopped: false,
              preventDefault() { this.defaultPrevented = true; },
              stopPropagation() { this._stopped = true; },
              stopImmediatePropagation() { this._stopped = true; },
            }, extra);
            for (const fn of (docListeners[ev] || [])) {
              fn(evt);
              if (evt._stopped) return evt;
            }
            for (const fn of (winListeners[ev] || [])) {
              fn(evt);
              if (evt._stopped) return evt;
            }
            return evt;
          },
        };
        const kitToolbar = new El('div'); kitToolbar.id = 'kit-toolbar';
        const kitRoot = new El('main'); kitRoot.id = 'kit-screen'; kitRoot.className = 'screen';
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
        const toast = new El('div'); toast.id = 'toast'; toast.hidden = true;
        const apiErrHost = new El('div'); apiErrHost.id = 'ui-api-error'; apiErrHost.hidden = true;
        doc.body.append(kitToolbar, kitRoot, appRoot, apiErrHost, dialog, drawer, pop, menu, scrim, modal, toast);

        const win = {
          document: doc,
          innerWidth: 1360,
          innerHeight: 820,
          location: { hash: '#/shelf', search: '', pathname: '/', reload() {} },
          history: { replaceState() {} },
          addEventListener(ev, fn) { (winListeners[ev] = winListeners[ev] || []).push(fn); },
          removeEventListener() {},
          matchMedia: () => ({ matches: false }),
        };

        const ctx = {
          document: doc,
          window: win,
          URLSearchParams, AbortController,
          localStorage: { getItem: () => null, setItem() {} },
          requestAnimationFrame: (fn) => fn(),
          setTimeout: (fn) => { return 1; },
          clearTimeout() {},
          console, Date, Math, JSON, Object, Array, Set, Map, RegExp, String, Number, Boolean, Error, Promise,
          encodeURIComponent, decodeURIComponent, parseInt, isNaN,
          formatDateTimeVi: () => '18/12 10:00',
          formatTimeVi: () => '10:00',
          updateTopbar() {},
          navigateTo(h) { win.location.hash = h; },
        };
        ctx.globalThis = ctx;
        const vmCtx = vm.createContext(ctx);
        vm.runInContext(fs.readFileSync('web/js/ui_text.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/api.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/app.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/outline_review.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/start.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/book_setup.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/shelf.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/reader.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('tests/ui_kit.js', 'utf8'), vmCtx);
        for (const fn of (winListeners['DOMContentLoaded'] || [])) fn();

        const tick = () => new Promise(r => setImmediate(r));

        (async () => {
          // === 10.2.1: Duyệt dàn ý khi chương có chữ chưa lưu & còn lỗi dàn ý ===
          let approvePostCount = 0;
          let outlineDirty = true;
          ctx.isEditorDirty = () => outlineDirty;
          ctx.callApi = async (url, opts = {}) => {
            if (url.includes('/approve_outline') && opts.method === 'POST') {
              approvePostCount += 1;
              return { ok: true };
            }
            return [];
          };
          const olContainer = new El('div');
          olContainer._latestChapter = { id: 5, number: 3, book_id: 1, title: 'Ch3' };
          appRoot.appendChild(olContainer);
          ctx._renderOutlineStateB(
            olContainer,
            5,
            null,
            { id: 42, chapter_number: 3, status: 'awaiting_outline_approval' },
            { scenes: [], proposals: {}, time_plan: {} },
            [{ message: 'Cảnh 1 thiếu mục tiêu' }],
            [],
            [],
            [],
            1,
            {}
          );
          const approveBtn = olContainer.querySelectorAll('button').find(b => b.textContent.trim() === 'Duyệt và viết');
          // Bấm lần 1 -> mở hộp chưa lưu hiện Chương 3 -> bấm Thôi -> không gửi POST
          approveBtn.click();
          await tick();
          const unsavedDlgTitle = (dialog.querySelector('#ui-dlg-t') || {}).textContent || '';
          const cancelUnsaved = dialog.querySelectorAll('button').find(b => b.textContent.trim() === 'Thôi');
          cancelUnsaved.click();
          await tick();
          const postsAfterCancelUnsaved = approvePostCount;

          // Bấm lần 2 -> bấm Vẫn viết -> mở hộp thứ 2 (còn lỗi) -> bấm Quay lại sửa (ol_approve_back) -> vẫn 0 POST
          approveBtn.click();
          await tick();
          dialog.querySelectorAll('button').find(b => b.textContent.trim() === 'Vẫn viết').click();
          await tick();
          const secondDlgTitle = (dialog.querySelector('#ui-dlg-t') || {}).textContent || '';
          dialog.querySelectorAll('button').find(b => b.textContent.trim() === 'Quay lại sửa').click();
          await tick();
          const postsAfterCancelSecond = approvePostCount;

          // Bấm lần 3 -> Vẫn viết -> Vẫn duyệt và viết -> gửi đúng 1 POST
          approveBtn.click();
          await tick();
          dialog.querySelectorAll('button').find(b => b.textContent.trim() === 'Vẫn viết').click();
          await tick();
          dialog.querySelectorAll('button').find(b => b.textContent.trim() === 'Vẫn duyệt và viết').click();
          await tick();
          const postsAfterConfirmBoth = approvePostCount;

          // === 10.2.6(a): Bỏ sách vào thùng rác hiện đúng số chương có chữ từ GET /api/shelf ===
          let deleteBookCalls = 0;
          async function checkShelfDeleteBody(writtenCount) {
            const shelfBox = new El('div');
            ctx.callApi = async (url, opts = {}) => {
              if (url === '/api/auth/status') return { logged_in: true };
              if (url === '/api/shelf') {
                return {
                  books: [{
                    id: 7,
                    title: 'Truyện Thử',
                    description: '',
                    created_at: '2026-12-18T10:00:00Z',
                    last_edited_at: '2026-12-18T10:00:00Z',
                    written_chapter_count: writtenCount,
                    planned_total_chapters: 2,
                    current_act_number: null,
                    current_act_title: null,
                    next_chapter_id: null,
                    next_chapter_number: 1,
                    previous_resave_chapter: null,
                    waiting_item: null,
                  }],
                  trashed_books: [],
                };
              }
              if (url === '/api/books/7' && opts.method === 'DELETE') {
                deleteBookCalls += 1;
                return null;
              }
              return [];
            };
            await ctx.renderShelfScreen(shelfBox);
            const moreBtn = shelfBox.querySelectorAll('button').find(b => b.getAttribute('aria-label') === 'Việc với sách Truyện Thử');
            moreBtn.click();
            await tick();
            const trashItem = menu.querySelectorAll('button').find(b => b.textContent.includes('Bỏ vào thùng rác'));
            trashItem.click();
            await tick();
            await tick();
            const bodyTxt = dialog.textContent;
            dialog.querySelectorAll('button').find(b => b.textContent.trim() === 'Thôi').click();
            await tick();
            return bodyTxt;
          }
          const shelfOneSavedOneEmpty = await checkShelfDeleteBody(1);
          const shelfTrulyEmpty = await checkShelfDeleteBody(0);

          // === 10.2.6(b): Hộp 409 PREVIOUS_CHAPTER_NEEDS_RESAVE có đúng 3 nút (chỉ 1 Thôi) ===
          const stateABox = new El('div');
          appRoot.appendChild(stateABox);
          ctx.callApi = async (url, opts = {}) => {
            if (url.includes('/reset_preview')) return { notable: false };
            if (url === '/api/writing_runs' && opts.method === 'POST') {
              const e = new Error('resave');
              e.status = 409;
              e.code = 'PREVIOUS_CHAPTER_NEEDS_RESAVE';
              e.data = {
                code: 'PREVIOUS_CHAPTER_NEEDS_RESAVE',
                previous_chapter_id: 10,
                previous_chapter_number: 1,
                chapter_number: 2,
              };
              throw e;
            }
            return [];
          };
          ctx._renderOutlineStateA(stateABox, 11, null, 1, { id: 11, number: 2, middle_locked: false });
          stateABox.querySelector('textarea').value = 'Viết tiếp cảnh ở xưởng gỗ';
          stateABox.querySelectorAll('button').find(b => b.textContent.trim() === 'Lập dàn ý').click();
          await tick();
          await tick();
          const choice409Labels = dialog.querySelectorAll('button').map(b => b.textContent.trim());
          dialog.querySelectorAll('button').find(b => b.textContent.trim() === 'Thôi').click();
          await tick();

          // === 10.2.6(c): Esc chỉ đóng hộp thoại lớp trên, không đóng ngăn lịch sử phía dưới, trả tiêu điểm nút mở ===
          let historyDrawerOpen = true;
          const restoreTrigger = new El('button');
          restoreTrigger.textContent = 'Khôi phục bản này';
          appRoot.appendChild(restoreTrigger);
          win.addEventListener('keydown', (ev) => {
            if (ev.key === 'Escape' && !ev.defaultPrevented && historyDrawerOpen) {
              historyDrawerOpen = false;
            }
          });
          const pNested = ctx._uiConfirm({
            title: 'Khôi phục bản cũ?',
            body: 'Bản này sẽ thay bản hiện tại.',
            confirmLabel: 'Khôi phục bản này',
            cancelLabel: 'Thôi',
            trigger: restoreTrigger,
          });
          doc.dispatchKey('keydown', { key: 'Escape' });
          const nestedRes = await pNested;
          const historyStillOpenAfterFirstEsc = historyDrawerOpen;
          const focusReturnedToTrigger = doc.activeElement === restoreTrigger;
          doc.dispatchKey('keydown', { key: 'Escape' });
          const historyClosedAfterSecondEsc = !historyDrawerOpen;

          // === 10.2.6(d): Mũi tên phải trên thẻ Lúc này chọn Hồ sơ và giữ tiêu điểm trên Hồ sơ ===
          const firstTab = kitRoot.querySelector('.tabs .tab[role="tab"]');
          firstTab.focus();
          doc.dispatchKey('keydown', { key: 'ArrowRight', target: firstTab });
          const activeTabAfterArrow = doc.activeElement ? doc.activeElement.textContent.trim() : '';
          const activeTabSelected = doc.activeElement ? doc.activeElement.getAttribute('aria-selected') : '';
          const activeTabStillInDom = doc.activeElement ? kitRoot.contains(doc.activeElement) : false;

          console.log(JSON.stringify({
            unsavedDlgTitle,
            postsAfterCancelUnsaved,
            secondDlgTitle,
            postsAfterCancelSecond,
            postsAfterConfirmBoth,
            shelfOneSavedOneEmpty,
            shelfTrulyEmpty,
            deleteBookCalls,
            choice409Labels,
            nestedRes,
            historyStillOpenAfterFirstEsc,
            focusReturnedToTrigger,
            historyClosedAfterSecondEsc,
            activeTabAfterArrow,
            activeTabSelected,
            activeTabStillInDom,
          }));
        })();
        """
    )
    # 10.2.1
    assert "Chương 3" in res["unsavedDlgTitle"]
    assert res["postsAfterCancelUnsaved"] == 0
    assert "chỗ chưa sửa" in res["secondDlgTitle"].lower()
    assert res["postsAfterCancelSecond"] == 0
    assert res["postsAfterConfirmBoth"] == 1
    # 10.2.6(a)
    assert "1 chương có chữ" in res["shelfOneSavedOneEmpty"]
    assert "0 chương có chữ" in res["shelfTrulyEmpty"]
    assert res["deleteBookCalls"] == 0
    # 10.2.6(b)
    assert len(res["choice409Labels"]) == 3
    assert res["choice409Labels"].count("Thôi") == 1
    # 10.2.6(c)
    assert res["nestedRes"] is False
    assert res["historyStillOpenAfterFirstEsc"] is True
    assert res["focusReturnedToTrigger"] is True
    assert res["historyClosedAfterSecondEsc"] is True
    # 10.2.6(d)
    assert res["activeTabAfterArrow"] == "Hồ sơ"
    assert res["activeTabSelected"] == "true"
    assert res["activeTabStillInDom"] is True


_REVIEW2_DOM_PREAMBLE = r"""
        const fs = require('fs'), vm = require('vm');
        class El {
          constructor(tag) {
            this.tagName = tag.toUpperCase();
            this.nodeType = 1;
            this.id = '';
            this.attributes = {};
            this.type = '';
            this.childNodes = [];
            this.parentElement = null;
            this.listeners = {};
            this.style = { setProperty() {} };
            this.dataset = {};
            this.hidden = false;
            this.disabled = false;
            this.value = '';
            this.checked = false;
            this.offsetParent = {};
            this.scrollHeight = 90;
            this.clientHeight = 60;
            this.isConnected = true;
            this.classList = {
              _s: new Set(),
              add(...cs) { cs.forEach(c => c && this._s.add(c)); },
              remove(...cs) { cs.forEach(c => this._s.delete(c)); },
              toggle(c, f) { const on = f === undefined ? !this._s.has(c) : Boolean(f); on ? this._s.add(c) : this._s.delete(c); return on; },
              contains(c) { return this._s.has(c); },
            };
          }
          get className() { return [...this.classList._s].join(' '); }
          set className(v) { this.classList._s = new Set(String(v || '').split(/\s+/).filter(Boolean)); }
          get type() { return this.attributes.type || ''; }
          set type(v) { this.setAttribute('type', v); }
          get children() { return this.childNodes.filter(c => c.nodeType === 1); }
          get textContent() { return this.childNodes.map(c => c.nodeType === 3 ? c.nodeValue : c.textContent).join(''); }
          set textContent(v) { this.childNodes = []; if (v !== '' && v !== null && v !== undefined) this.appendChild(doc.createTextNode(String(v))); }
          appendChild(c) { c.parentElement = this; this.childNodes.push(c); return c; }
          append(...cs) { cs.forEach(c => this.appendChild(c)); }
          replaceChildren(...cs) { this.childNodes = []; cs.forEach(c => this.appendChild(c)); }
          setAttribute(k, v) { this.attributes[k] = String(v); if (k === 'id') this.id = String(v); }
          getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
          hasAttribute(k) { return k in this.attributes; }
          removeAttribute(k) { delete this.attributes[k]; }
          addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
          removeEventListener() {}
          focus() { doc.activeElement = this; this.dispatch('focus'); this.dispatch('focusin'); }
          click() { if (this.disabled) return; this.dispatch('mousedown'); this.dispatch('click'); }
          dispatch(ev, extra = {}) {
            const evt = Object.assign({
              type: ev,
              target: this,
              defaultPrevented: false,
              _stopped: false,
              preventDefault() { this.defaultPrevented = true; },
              stopPropagation() { this._stopped = true; },
              stopImmediatePropagation() { this._stopped = true; },
            }, extra);
            let cur = this;
            while (cur) {
              for (const fn of (cur.listeners[ev] || [])) {
                fn(evt);
                if (evt._stopped) return evt;
              }
              cur = cur.parentElement;
            }
            return evt;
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
          getBoundingClientRect() { return { left: 10, right: 120, top: 10, bottom: 44, width: 110, height: 34 }; }
        }
        function _matchSimple(el, sel) {
          let rest = sel;
          const tagM = rest.match(/^[a-zA-Z0-9_-]+/);
          if (tagM) { if (el.tagName.toLowerCase() !== tagM[0].toLowerCase()) return false; rest = rest.slice(tagM[0].length); }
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
          while ((cm = clsRe.exec(rest)) !== null) { if (!el.classList.contains(cm[1])) return false; }
          return true;
        }
        function _matchComplex(el, sel) {
          const toks = sel.trim().split(/\s+/);
          if (!_matchSimple(el, toks[toks.length - 1])) return false;
          let cur = el.parentElement;
          let i = toks.length - 2;
          while (cur && i >= 0) { if (_matchSimple(cur, toks[i])) i--; cur = cur.parentElement; }
          return i < 0;
        }
        const docListeners = {};
        const winListeners = {};
        const doc = {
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
          removeEventListener() {},
        };
        const apiErrHost = new El('div'); apiErrHost.id = 'ui-api-error'; apiErrHost.hidden = true;
        const kitToolbar = new El('div'); kitToolbar.id = 'kit-toolbar';
        const kitRoot = new El('main'); kitRoot.id = 'kit-screen'; kitRoot.className = 'screen';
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
        const toast = new El('div'); toast.id = 'toast'; toast.hidden = true;
        doc.body.append(apiErrHost, kitToolbar, kitRoot, appRoot, dialog, drawer, pop, menu, scrim, modal, toast);
        const win = {
          document: doc,
          innerWidth: 1360,
          innerHeight: 820,
          location: { hash: '#/shelf', search: '', pathname: '/', reload() {} },
          history: { replaceState() {} },
          addEventListener(ev, fn) { (winListeners[ev] = winListeners[ev] || []).push(fn); },
          removeEventListener() {},
          matchMedia: () => ({ matches: false }),
        };
        const ctx = {
          document: doc,
          window: win,
          URLSearchParams,
          localStorage: { getItem: () => null, setItem() {} },
          requestAnimationFrame: (fn) => fn(),
          setTimeout: () => 1,
          clearTimeout() {},
          console, Date, Math, JSON, Object, Array, Set, Map, RegExp, String, Number, Boolean, Error, Promise,
          encodeURIComponent, decodeURIComponent, parseInt, isNaN,
          formatDateTimeVi: () => '18/12 10:00',
          formatTimeVi: () => '10:00',
          updateTopbar() {},
          navigateTo(h) { win.location.hash = h; },
        };
        ctx.globalThis = ctx;
        const vmCtx = vm.createContext(ctx);
"""


def test_review2_shelf_written_chapter_count_real_db_and_errors(tmp_path: Path) -> None:
    """Hồi quy 12.1 nhóm 1 (cập nhật 8b.9c): Tủ sách lấy written_chapter_count trực tiếp từ GET /api/shelf (DB thật), không gọi lịch sử phiên bản khi mở hộp bỏ vào thùng rác."""
    db_path = tmp_path / "shelf_written_count.db"
    app = create_app(database_path=db_path, config_path=tmp_path / "cfg.toml")
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "MatKhauThu123!"}).status_code == 204

    book1 = client.post("/api/books", json={"title": "Sách 1", "description": ""}).json()
    ch1 = client.post(f"/api/books/{book1['id']}/chapters", json={"title": "Chương 1"}).json()

    def _shelf_snapshot_for_book(bid: int) -> dict:
        shelf = client.get("/api/shelf").json()
        target = [b for b in shelf["books"] if b["id"] == bid]
        return {"books": target, "trashed_books": []}

    snapshots: list[dict] = []
    # Lần 1: chương chưa lưu
    snapshots.append(_shelf_snapshot_for_book(book1["id"]))
    # Lần 2-5: rỗng, khoảng trắng + xuống dòng, Có chữ, rỗng
    for content_val in ("", "  \n\t  \n ", "Có chữ", ""):
        sv = client.post(f"/api/chapters/{ch1['id']}/chapter_versions", json={"content": content_val})
        assert sv.status_code == 201
        snapshots.append(_shelf_snapshot_for_book(book1["id"]))

    # Sách 2: 1 chương 2 bản có chữ, 1 chương chưa lưu, 1 chương đã xóa có chữ -> tổng phải là 1
    book2 = client.post("/api/books", json={"title": "Sách 2", "description": ""}).json()
    b2_c1 = client.post(f"/api/books/{book2['id']}/chapters", json={"title": "C1"}).json()
    assert client.post(f"/api/chapters/{b2_c1['id']}/chapter_versions", json={"content": "Bản đầu"}).status_code == 201
    assert client.post(f"/api/chapters/{b2_c1['id']}/chapter_versions", json={"content": "Bản hai"}).status_code == 201
    client.post(f"/api/books/{book2['id']}/chapters", json={"title": "C2"})
    b2_c3 = client.post(f"/api/books/{book2['id']}/chapters", json={"title": "C3"}).json()
    assert client.post(f"/api/chapters/{b2_c3['id']}/chapter_versions", json={"content": "Chữ bị xóa"}).status_code == 201
    assert client.delete(f"/api/chapters/{b2_c3['id']}").status_code == 204
    b2_snap = _shelf_snapshot_for_book(book2["id"])

    payload_json = json.dumps({"s1": snapshots, "s2": b2_snap}, ensure_ascii=False)
    res = _run_node(
        _REVIEW2_DOM_PREAMBLE
        + f"""
        const snapData = {payload_json};
        vm.runInContext(fs.readFileSync('web/js/ui_text.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/api.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/app.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/start.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/book_setup.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/shelf.js', 'utf8'), vmCtx);
        const tick = () => new Promise(r => setImmediate(r));

        async function runCase(snap, confirmDelete) {{
          const calls = [];
          const bookTitle = snap.books[0].title;
          ctx.callApi = async (url, opts = {{}}) => {{
            calls.push(`${{(opts && opts.method) || 'GET'}} ${{url}}`);
            if (url === '/api/auth/status') return {{ logged_in: true }};
            if (url === '/api/shelf') return snap;
            if (opts.method === 'DELETE') return {{ deleted: 1 }};
            return [];
          }};
          const box = new El('div');
          await ctx.renderShelfScreen(box);
          const moreBtn = box.querySelectorAll('button').find(b => b.getAttribute('aria-label') === `Việc với sách ${{bookTitle}}`);
          moreBtn.click();
          await tick();
          const trashItem = menu.querySelectorAll('button').find(b => b.textContent.includes('Bỏ vào thùng rác'));
          trashItem.click();
          for (let i = 0; i < 6; i += 1) await tick();
          const bodyTxt = dialog.textContent;
          const btnLabel = confirmDelete ? 'Bỏ vào thùng rác' : 'Thôi';
          dialog.querySelectorAll('button').find(b => b.textContent.trim() === btnLabel).click();
          for (let i = 0; i < 4; i += 1) await tick();
          return {{ bodyTxt, calls }};
        }}

        (async () => {{
          const seqCounts = [];
          let seqDeletes = 0;
          for (const snap of snapData.s1) {{
            const out = await runCase(snap, false);
            const m = out.bodyTxt.match(/(\\d+) chương có chữ/);
            seqCounts.push(m ? Number(m[1]) : null);
            seqDeletes += out.calls.filter(c => c.startsWith('DELETE ')).length;
          }}
          const s2Cancel = await runCase(snapData.s2, false);
          const s2Confirm = await runCase(snapData.s2, true);

          console.log(JSON.stringify({{
            seqCounts,
            seqDeletes,
            s2Body: s2Cancel.bodyTxt,
            s2HistoryCalls: s2Cancel.calls.filter(c => /\\/chapter_versions/.test(c)).length,
            s2CancelDeletes: s2Cancel.calls.filter(c => c.startsWith('DELETE ')).length,
            s2ConfirmDeletes: s2Confirm.calls.filter(c => c.startsWith('DELETE ')),
          }}));
        }})();
        """
    )
    assert res["seqCounts"] == [0, 0, 0, 1, 0]
    assert res["seqDeletes"] == 0
    assert "1 chương có chữ" in res["s2Body"]
    assert res["s2HistoryCalls"] == 0, "Không được tải lịch sử phiên bản khi mở hộp bỏ vào thùng rác!"
    assert res["s2CancelDeletes"] == 0
    assert len(res["s2ConfirmDeletes"]) == 1


def test_review2_single_visible_primary_with_two_editors() -> None:
    """Hồi quy 12.1 nhóm 3: Chỉ có đúng 1 .btn-primary nhìn thấy khi hai ô sửa tại chỗ cùng đang mở, theo cả hai thứ tự."""
    res = _run_node(
        _REVIEW2_DOM_PREAMBLE
        + r"""
        vm.runInContext(fs.readFileSync('web/js/ui_text.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/api.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/app.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('tests/ui_kit.js', 'utf8'), vmCtx);
        for (const fn of (winListeners['DOMContentLoaded'] || [])) fn();

        function isVisiblePrimary(btn) {
          let cur = btn;
          while (cur) {
            if (cur.hidden) return false;
            if (cur.classList && cur.classList.contains('hidden')) return false;
            cur = cur.parentElement;
          }
          return true;
        }
        function visiblePrimaries() {
          return kitRoot.querySelectorAll('.btn-primary')
            .filter(isVisiblePrimary)
            .map(b => (second.contains(b) ? 'Ô hai: ' : '') + b.textContent.trim());
        }
        const second = ctx._uiRenderInlineEditable({ key: 'second', label: 'Ghi chú', value: 'Cũ', draftStore: {}, onSave() {} });
        kitRoot.appendChild(second);
        const pressSecond = text => second.querySelectorAll('button').find(b => b.textContent.trim() === text).click();

        const steps = {};
        steps.initial = visiblePrimaries();

        // Thứ tự A: Chuyện cũ trước, ô hai sau
        kitRoot.querySelector('.fb').querySelectorAll('button').find(b => b.textContent.includes('Sửa')).click();
        const taInline1 = kitRoot.querySelector('.fb textarea');
        taInline1.value = 'Dòng A1\nDòng A2';
        taInline1.dispatch('input');
        steps.a1_inlineOpen = visiblePrimaries();

        pressSecond('Sửa');
        const taSecond = second.querySelector('textarea');
        taSecond.value = 'Dòng B1\nDòng B2';
        taSecond.dispatch('input');
        steps.a2_secondOpen = visiblePrimaries();
        steps.a2_inlineTextKept = kitRoot.querySelector('.fb .fb-edit textarea').value;

        // Đưa con trỏ qua lại giữa hai ô: nút chính theo ô đang gõ, chữ hai bên còn nguyên
        kitRoot.querySelector('.fb .fb-edit textarea').focus();
        steps.a3_backToInline = visiblePrimaries();
        second.querySelector('textarea').focus();
        steps.a4_backToSecond = visiblePrimaries();
        steps.a4_texts = [kitRoot.querySelector('.fb .fb-edit textarea').value, second.querySelector('textarea').value];

        // Hủy Chuyện cũ thì ô hai vẫn đang sửa; hủy nốt ô hai thì nút chính về Việc tiếp theo
        kitRoot.querySelector('.fb .fb-edit').querySelectorAll('button').find(b => b.textContent.trim() === 'Thôi').click();
        steps.a5_afterInlineCancel = visiblePrimaries();
        pressSecond('Thôi');
        steps.a6_afterSecondCancel = visiblePrimaries();

        // Thứ tự B: ô hai trước, Chuyện cũ sau, hủy ô hai rồi Lưu Chuyện cũ
        pressSecond('Sửa');
        steps.b1_secondOpen = visiblePrimaries();
        kitRoot.querySelector('.fb').querySelectorAll('button').find(b => b.textContent.includes('Sửa')).click();
        steps.b2_inlineOpen = visiblePrimaries();
        pressSecond('Thôi');
        steps.b3_afterSecondCancel = visiblePrimaries();
        kitRoot.querySelector('.fb .fb-edit').querySelectorAll('button').find(b => b.textContent.trim() === 'Lưu').click();
        steps.b4_afterInlineSave = visiblePrimaries();

        // Kiểm trả trạng thái Yên lặng ở Việc tiếp theo -> 0 nút chính
        kitRoot.querySelectorAll('.seg button').find(b => b.textContent.trim() === 'Yên lặng').click();
        steps.b5_calm = visiblePrimaries();

        console.log(JSON.stringify(steps));
        """
    )
    assert res["initial"] == ["Xem 3 đề xuất"]
    assert res["a1_inlineOpen"] == ["Lưu"]
    assert res["a2_secondOpen"] == ["Ô hai: Lưu"]
    assert res["a2_inlineTextKept"] == "Dòng A1\nDòng A2"
    assert res["a3_backToInline"] == ["Lưu"]
    assert res["a4_backToSecond"] == ["Ô hai: Lưu"]
    assert res["a4_texts"] == ["Dòng A1\nDòng A2", "Dòng B1\nDòng B2"]
    assert res["a5_afterInlineCancel"] == ["Ô hai: Lưu"]
    assert res["a6_afterSecondCancel"] == ["Xem 3 đề xuất"]
    assert res["b1_secondOpen"] == ["Ô hai: Lưu"]
    assert res["b2_inlineOpen"] == ["Lưu"]
    assert res["b3_afterSecondCancel"] == ["Lưu"]
    assert res["b4_afterInlineSave"] == ["Xem 3 đề xuất"]
    assert res["b5_calm"] == []


def test_review2_locked_buttons_world_plot_threads_lore_entries() -> None:
    """Hồi quy 12.1 nhóm 4: Nút khóa Lên/Xuống (world, plot_threads) và Thêm mục con tầng 5 (lore_entries) phải có lý do bên cạnh qua aria-describedby, chặn chuột/Enter/Space không gửi lệnh hoặc mở ô thêm."""
    res = _run_node(
        _REVIEW2_DOM_PREAMBLE
        + r"""
        const apiCalls = [];
        vm.runInContext(fs.readFileSync('web/js/ui_text.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/api.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/app.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/world.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/plot_ledger.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/plot_threads.js', 'utf8'), vmCtx);
        vm.runInContext(fs.readFileSync('web/js/lore_entries.js', 'utf8'), vmCtx);

        ctx.callApi = async (url, opts = {}) => {
          const method = (opts && opts.method) || 'GET';
          apiCalls.push({ method, url, body: opts.body || null });
          if (url === '/api/books/1/plot_threads?include_deleted=true') {
            return [
              { id: 1, title: 'Tuyến 1', level: 'main', status: 'active', stakes: 'high', position: 1, parent_id: null, deleted: 0, deleted_with_parent: 0 },
              { id: 2, title: 'Tuyến 2', level: 'sub', status: 'active', stakes: 'mid', position: 2, parent_id: null, deleted: 0, deleted_with_parent: 0 },
              { id: 3, title: 'Tuyến 3', level: 'sub', status: 'active', stakes: 'low', position: 3, parent_id: null, deleted: 0, deleted_with_parent: 0 },
            ];
          }
          if (url === '/api/books/1/plot_thread_health') return null;
          if (url === '/api/books/1/lore_entries?include_deleted=true') {
            return [
              { id: 1, title: 'Tầng 1', content: '', parent_id: null, always_include: 0, author_only: 0, deleted: 0, deleted_with_parent: 0 },
              { id: 2, title: 'Tầng 2', content: '', parent_id: 1, always_include: 0, author_only: 0, deleted: 0, deleted_with_parent: 0 },
              { id: 3, title: 'Tầng 3', content: '', parent_id: 2, always_include: 0, author_only: 0, deleted: 0, deleted_with_parent: 0 },
              { id: 4, title: 'Tầng 4', content: '', parent_id: 3, always_include: 0, author_only: 0, deleted: 0, deleted_with_parent: 0 },
              { id: 5, title: 'Tầng 5', content: '', parent_id: 4, always_include: 0, author_only: 0, deleted: 0, deleted_with_parent: 0 },
            ];
          }
          return [];
        };
        ctx._createFormField = ({ id, labelText }) => {
          const field = new El('div'); field.className = 'form-field';
          const lbl = new El('label'); lbl.className = 'form-label'; lbl.htmlFor = id; lbl.textContent = labelText;
          field.appendChild(lbl);
          return { field, label: lbl };
        };
        ctx._populateSelect = () => {};

        function lockedInfo(btn, name) {
          if (!btn) throw new Error('Missing button: ' + name);
          const ariaDisabled = btn.getAttribute('aria-disabled');
          const nativeDisabled = Boolean(btn.disabled);
          const descId = btn.getAttribute('aria-describedby');
          const descEl = descId ? doc.getElementById(descId) : null;
          const wrap = btn.closest('.locked');
          const whyInWrap = wrap ? wrap.querySelector('.locked-why') : null;
          return {
            ariaDisabled,
            nativeDisabled,
            hasLockedWrap: Boolean(wrap),
            descMatchesWrap: Boolean(descEl && whyInWrap && descEl === whyInWrap),
            reason: descEl ? descEl.textContent.trim() : '',
          };
        }
        function exerciseBlocked(btn) {
          btn.click();
          btn.dispatch('keydown', { key: 'Enter' });
          btn.dispatch('keydown', { key: ' ' });
        }

        (async () => {
          // 1. world.js — Điều luôn đúng (8b.8a: menu 4 việc): 1 mục và 3 mục (đầu, giữa, cuối)
          function openFactMenu(container, idx) {
            const btns = container.querySelectorAll('button').filter(b => b.dataset && b.dataset.act === 'cn-menu');
            btns[idx].click();
            return doc.getElementById('ui-menu');
          }
          function findMenuBtn(menuEl, label) {
            return menuEl.querySelectorAll('button').find(b => b.textContent.includes(label));
          }
          function menuLockedInfo(btn, name) {
            if (!btn) throw new Error('Missing menu button: ' + name);
            const why = btn.querySelector('.m-why');
            const descId = btn.getAttribute('aria-describedby');
            const descEl = descId ? doc.getElementById(descId) : null;
            return {
              ariaDisabled: btn.getAttribute('aria-disabled'),
              nativeDisabled: Boolean(btn.disabled),
              hasLockedWrap: Boolean(why),
              descMatchesWrap: Boolean(descEl && why && descEl === why),
              reason: why ? why.textContent.trim() : '',
            };
          }
          const singleCard = ctx._buildFixedFactsCard(1, [
            { id: 101, position: 1, content: 'Một điều', deleted: 0, author_only: 0 },
          ]);
          appRoot.appendChild(singleCard);
          let menu = openFactMenu(singleCard, 0);
          const sUp = findMenuBtn(menu, 'Đưa lên');
          const sDown = findMenuBtn(menu, 'Đưa xuống');
          const sUpInfo = menuLockedInfo(sUp, 'sUp');
          const sDownInfo = menuLockedInfo(sDown, 'sDown');
          const beforeSingle = apiCalls.length;
          exerciseBlocked(sUp);
          exerciseBlocked(sDown);
          const singleCallsAfterBlocked = apiCalls.length - beforeSingle;

          const multiCard = ctx._buildFixedFactsCard(1, [
            { id: 201, position: 1, content: 'Đầu', deleted: 0, author_only: 0 },
            { id: 202, position: 2, content: 'Giữa', deleted: 0, author_only: 0 },
            { id: 203, position: 3, content: 'Cuối', deleted: 0, author_only: 0 },
          ]);
          appRoot.appendChild(multiCard);
          menu = openFactMenu(multiCard, 0);
          const wFirstUp = findMenuBtn(menu, 'Đưa lên');
          const wFirstDown = findMenuBtn(menu, 'Đưa xuống');
          const wFirstUpInfo = menuLockedInfo(wFirstUp, 'wFirstUp');
          const wFirstDownDisabled = wFirstDown.getAttribute('aria-disabled');
          const beforeWBlocked = apiCalls.length;
          exerciseBlocked(wFirstUp);
          wFirstDown.click();

          menu = openFactMenu(multiCard, 1);
          const wMidUp = findMenuBtn(menu, 'Đưa lên');
          const wMidDown = findMenuBtn(menu, 'Đưa xuống');
          const wMidUpDisabled = wMidUp.getAttribute('aria-disabled');
          const wMidDownDisabled = wMidDown.getAttribute('aria-disabled');
          wMidUp.click();

          menu = openFactMenu(multiCard, 2);
          const wLastUp = findMenuBtn(menu, 'Đưa lên');
          const wLastDown = findMenuBtn(menu, 'Đưa xuống');
          const wLastUpDisabled = wLastUp.getAttribute('aria-disabled');
          const wLastDownInfo = menuLockedInfo(wLastDown, 'wLastDown');
          exerciseBlocked(wLastDown);
          const wBlockedCalls = apiCalls.length - beforeWBlocked - 2;
          const wAllowedPuts = apiCalls.filter(c => c.method === 'PUT' && c.url.includes('/fixed_facts/')).length;

          // 2. plot_threads.js — 3 tuyến cùng cha (đầu, giữa, cuối; 8b.8b: Đưa lên/Đưa xuống trong menu)
          apiCalls.length = 0;
          const ptBox = new El('div');
          appRoot.appendChild(ptBox);
          await ctx.renderPlotThreadsSubsection(ptBox, { id: 1, title: 'S1' });
          const ptItems = ptBox.querySelectorAll('.srow');
          ptItems.forEach(it => it.querySelector('.srow-h').click());
          function openPtMenu(idx) {
            const btn = ptItems[idx].querySelectorAll('button').find(b => b.dataset && b.dataset.act === 'th-menu');
            btn.click();
            return doc.getElementById('ui-menu');
          }
          menu = openPtMenu(0);
          const ptUp0 = findMenuBtn(menu, 'Đưa lên');
          const ptDown0 = findMenuBtn(menu, 'Đưa xuống');
          const ptFirstUpInfo = menuLockedInfo(ptUp0, 'ptUp0');
          const ptFirstDownDisabled = ptDown0.getAttribute('aria-disabled');
          const ptBlockedBefore = apiCalls.length;
          exerciseBlocked(ptUp0);
          ptDown0.click();
          menu = openPtMenu(1);
          const ptUp1 = findMenuBtn(menu, 'Đưa lên');
          const ptDown1 = findMenuBtn(menu, 'Đưa xuống');
          const ptMidUpDisabled = ptUp1.getAttribute('aria-disabled');
          const ptMidDownDisabled = ptDown1.getAttribute('aria-disabled');
          menu = openPtMenu(2);
          const ptUp2 = findMenuBtn(menu, 'Đưa lên');
          const ptDown2 = findMenuBtn(menu, 'Đưa xuống');
          const ptLastUpDisabled = ptUp2.getAttribute('aria-disabled');
          const ptLastDownInfo = menuLockedInfo(ptDown2, 'ptDown2');
          const ptBlockedBefore2 = apiCalls.length;
          exerciseBlocked(ptDown2);
          const ptBlockedCalls = (apiCalls.length - ptBlockedBefore - 1) + (apiCalls.length - ptBlockedBefore2);
          const ptAllowedPuts = apiCalls.filter(c => c.method === 'PUT' && c.url.includes('/plot_threads/')).length;

          // 3. lore_entries.js — cây 5 tầng (8b.8a: chọn mục ở cây -> mở menu chi tiết): tầng 5 khóa Thêm mục con kèm lý do, tầng 4 mở form thêm đúng 1 lần
          apiCalls.length = 0;
          const loreBox = new El('div');
          appRoot.appendChild(loreBox);
          await ctx.renderLoreEntriesScreen(loreBox, { id: 1, title: 'S1' }, null, () => false);
          // Mở hết các nhánh 1..4 để chọn tầng 5 (lưu ý lore_entries.js đã mở sẵn id=1)
          const findPick = (id) => loreBox.querySelectorAll('button').find(b => b.dataset && b.dataset.act === 'lore-pick' && b.dataset.id === String(id));
          await ctx.renderLoreEntriesScreen(loreBox, { id: 1, title: 'S1' }, '5', () => false);
          let lMenuBtn = loreBox.querySelectorAll('button').find(b => b.dataset && b.dataset.act === 'lore-menu');
          lMenuBtn.click();
          const depth5Btn = doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.includes('Thêm mục con'));
          const depth5Info = menuLockedInfo(depth5Btn, 'depth5Btn');
          const formsBeforeBlocked = loreBox.querySelectorAll('form').length;
          exerciseBlocked(depth5Btn);
          const formsAfterBlocked = loreBox.querySelectorAll('form').length;

          const pick4 = findPick(4);
          pick4.click();
          await Promise.resolve();
          await Promise.resolve();
          lMenuBtn = loreBox.querySelectorAll('button').find(b => b.dataset && b.dataset.act === 'lore-menu');
          lMenuBtn.click();
          const depth4Btn = doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.includes('Thêm mục con'));
          depth4Btn.click();
          await Promise.resolve();
          await Promise.resolve();
          const formsAfterAllowed = loreBox.querySelectorAll('form').length;

          console.log(JSON.stringify({
            worldSingle: { up: sUpInfo, down: sDownInfo, calls: singleCallsAfterBlocked },
            worldMulti: {
              firstUp: wFirstUpInfo,
              firstDownDisabled: wFirstDownDisabled,
              midUpDisabled: wMidUpDisabled,
              midDownDisabled: wMidDownDisabled,
              lastUpDisabled: wLastUpDisabled,
              lastDown: wLastDownInfo,
              blockedCalls: wBlockedCalls,
              allowedPuts: wAllowedPuts,
            },
            plotThreads: {
              firstUp: ptFirstUpInfo,
              firstDownDisabled: ptFirstDownDisabled,
              midUpDisabled: ptMidUpDisabled,
              midDownDisabled: ptMidDownDisabled,
              lastUpDisabled: ptLastUpDisabled,
              lastDown: ptLastDownInfo,
              blockedCalls: ptBlockedCalls,
              allowedPuts: ptAllowedPuts,
            },
            loreEntries: {
              depth4AriaDisabled: depth4Btn.getAttribute('aria-disabled'),
              depth5: depth5Info,
              formsBeforeBlocked,
              formsAfterBlocked,
              formsAfterAllowed,
            },
          }));
        })();
        """
    )
    # 1. world.js
    for key in ("up", "down"):
        info = res["worldSingle"][key]
        assert info["ariaDisabled"] == "true" and info["nativeDisabled"] is False
        assert info["hasLockedWrap"] and info["descMatchesWrap"] and len(info["reason"]) > 0
    assert res["worldSingle"]["calls"] == 0
    assert res["worldMulti"]["firstUp"]["ariaDisabled"] == "true"
    assert res["worldMulti"]["firstUp"]["descMatchesWrap"] is True
    assert res["worldMulti"]["firstDownDisabled"] is None
    assert res["worldMulti"]["midUpDisabled"] is None and res["worldMulti"]["midDownDisabled"] is None
    assert res["worldMulti"]["lastUpDisabled"] is None
    assert res["worldMulti"]["lastDown"]["ariaDisabled"] == "true"
    assert res["worldMulti"]["lastDown"]["descMatchesWrap"] is True
    assert res["worldMulti"]["blockedCalls"] == 0
    assert res["worldMulti"]["allowedPuts"] == 2
    # 2. plot_threads.js
    assert res["plotThreads"]["firstUp"]["ariaDisabled"] == "true"
    assert res["plotThreads"]["firstUp"]["descMatchesWrap"] is True
    assert res["plotThreads"]["firstDownDisabled"] is None
    assert res["plotThreads"]["midUpDisabled"] is None and res["plotThreads"]["midDownDisabled"] is None
    assert res["plotThreads"]["lastUpDisabled"] is None
    assert res["plotThreads"]["lastDown"]["ariaDisabled"] == "true"
    assert res["plotThreads"]["lastDown"]["descMatchesWrap"] is True
    assert res["plotThreads"]["blockedCalls"] == 0
    assert res["plotThreads"]["allowedPuts"] == 1
    # 3. lore_entries.js
    assert res["loreEntries"]["depth4AriaDisabled"] is None
    assert res["loreEntries"]["depth5"]["ariaDisabled"] == "true"
    assert res["loreEntries"]["depth5"]["nativeDisabled"] is False
    assert res["loreEntries"]["depth5"]["hasLockedWrap"] is True
    assert res["loreEntries"]["depth5"]["descMatchesWrap"] is True
    assert "tầng" in res["loreEntries"]["depth5"]["reason"].lower()
    assert res["loreEntries"]["formsBeforeBlocked"] == 0
    assert res["loreEntries"]["formsAfterBlocked"] == 0
    assert res["loreEntries"]["formsAfterAllowed"] == 1
