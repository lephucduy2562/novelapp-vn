"""Kiểm thử X1: bảng chữ T3 (web/js/ui_text.js), bộ chọn Việc tiếp theo và lệnh quét chữ."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess

REPO_ROOT = Path(__file__).resolve().parent.parent
UI_TEXT_JS = REPO_ROOT / "web" / "js" / "ui_text.js"
UI_KIT_HTML = REPO_ROOT / "tests" / "ui_kit.html"
UI_KIT_JS = REPO_ROOT / "tests" / "ui_kit.js"
WEB_JS_DIR = REPO_ROOT / "web" / "js"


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
    assert proc.returncode == 0, f"Node lỗi ({proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return json.loads(proc.stdout.strip())


def test_ui_text_counts_and_no_duplicate_keys() -> None:
    """Đếm đủ 3 phần T3 (275 info, 1.258 messages, 28 nhóm / 164 luật next) và không khóa trùng."""
    src = UI_TEXT_JS.read_text(encoding="utf-8")

    # Kiểm khóa trùng theo nguồn gốc trước khi JS ghi đè
    info_block = src[src.index("info: {") : src.index("messages: {")]
    messages_block = src[src.index("messages: {") : src.index("next: {")]
    next_block = src[src.index("next: {") : src.index("/* =====")]

    info_keys = re.findall(r"^\s{4}([a-zA-Z0-9_]+)\s*:", info_block, re.MULTILINE)
    msg_keys = re.findall(r"^\s{4}([a-zA-Z0-9_]+)\s*:", messages_block, re.MULTILINE)
    next_groups = re.findall(r"^\s{4}([a-zA-Z0-9_]+)\s*:\s*\[", next_block, re.MULTILINE)

    assert len(info_keys) == len(set(info_keys)), "Có khóa trùng trong UI_TEXT.info"
    assert len(msg_keys) == len(set(msg_keys)), "Có khóa trùng trong UI_TEXT.messages"
    assert len(next_groups) == len(set(next_groups)), "Có nhóm trùng trong UI_TEXT.next"

    data = _run_node(
        """
        const fs = require('fs'), vm = require('vm');
        const ctx = {};
        vm.runInNewContext(fs.readFileSync('web/js/ui_text.js', 'utf8') + '; globalThis.__T = UI_TEXT;', ctx);
        const t = ctx.__T;
        const nextRules = Object.values(t.next).reduce((a, b) => a + b.length, 0);
        console.log(JSON.stringify({
          info: Object.keys(t.info).length,
          messages: Object.keys(t.messages).length,
          nextGroups: Object.keys(t.next).length,
          nextRules
        }));
        """
    )
    print(
        f"\n[X1] T3 counts: info={data['info']}, messages={data['messages']}, "
        f"next_groups={data['nextGroups']}, next_rules={data['nextRules']}"
    )
    assert data["info"] == 294
    assert data["messages"] == 1684
    assert data["nextGroups"] == 29
    assert data["nextRules"] == 207


def test_ui_format_and_next_selector_and_save_button_switch() -> None:
    """Kiểm _uiFormatText (giữ 0, không lộ biến) và _uiSelectNext (luật đầu tiên đúng, calm, không eval when, nút Lưu)."""
    result = _run_node(
        """
        const fs = require('fs'), vm = require('vm');
        const ctx = {};
        vm.runInNewContext(fs.readFileSync('web/js/ui_text.js', 'utf8') + `
          globalThis.__exports = {
            UI_TEXT, _uiFormatText, _uiGetInfo, _uiGetMessage, _uiSelectNext
          };
        `, ctx);
        const { _uiFormatText, _uiGetMessage, _uiSelectNext } = ctx.__exports;

        // 1. Giữ số 0, thay biến an toàn
        const zeroText = _uiFormatText('Sách có {w} chương và {k} mục.', { w: 0, k: 0 });
        const tplYear = _uiGetMessage('pf_year_tpl_invalid').title;

        // 2. Luật đầu tiên đúng + không eval when (gắn chữ độc hại trong state không ảnh hưởng)
        let evalCalled = false;
        globalThis.eval = () => { evalCalled = true; };
        const firstHit = _uiSelectNext('shelf', {
          load_error: false,
          no_books: false,
          book_waiting: true,
          recent_book: true,
        }, { title: 'Sách thử', wait: 'dàn ý chương 2 chờ duyệt', action: 'Duyệt dàn ý' });
        const calmHit = _uiSelectNext('shelf', {
          trash_view: true,
        }, { k: 2 });
        const noBtnOnCalm = !calmHit.button;

        console.log(JSON.stringify({
          zeroText,
          tplYear,
          evalCalled,
          firstHit,
          calmHit,
          noBtnOnCalm
        }));
        """
    )
    assert result["zeroText"] == "Sách có 0 chương và 0 mục."
    assert "{n}" in result["tplYear"]
    assert result["evalCalled"] is False
    assert result["firstHit"]["id"] == "book_waiting"
    assert result["firstHit"]["button"] == "Duyệt dàn ý"
    assert result["calmHit"]["id"] == "trash_view"
    assert result["calmHit"]["calm"] is True
    assert result["noBtnOnCalm"] is True


def test_ui_scan_kit_and_old_screens_and_negative_cases() -> None:
    """Quét chữ hiển thị + đếm ô thiếu i / nút khóa thiếu lý do trên trang kiểm mới; kiểm các ca âm bắt đủ."""
    result = _run_node(
        """
        const fs = require('fs'), vm = require('vm');
        // Tạo mini-DOM gọn để dựng trọn tests/ui_kit.js và quét thật
        class MiniNode {
          constructor(nodeType, tagName) {
            this.nodeType = nodeType;
            this.tagName = tagName ? tagName.toUpperCase() : '';
            this.childNodes = [];
            this.parentElement = null;
            this.attributes = {};
            this.style = { setProperty: () => {} };
            this.dataset = {};
            this.listeners = {};
            this._classSet = new Set();
            this.classList = {
              add: (...cs) => cs.forEach(c => c && this._classSet.add(c)),
              remove: (...cs) => cs.forEach(c => this._classSet.delete(c)),
              toggle: (c, f) => {
                const on = f === undefined ? !this._classSet.has(c) : Boolean(f);
                if (on) this._classSet.add(c); else this._classSet.delete(c);
                return on;
              },
              contains: (c) => this._classSet.has(c)
            };
          }
          get className() { return [...this._classSet].join(' '); }
          set className(v) {
            this._classSet = new Set(String(v || '').split(/\\s+/).filter(Boolean));
          }
          get id() { return this.attributes.id || ''; }
          set id(v) { this.attributes.id = String(v); }
          get children() { return this.childNodes.filter(c => c.nodeType === 1); }
          get textContent() {
            if (this.nodeType === 3) return this.nodeValue || '';
            return this.childNodes.map(c => c.textContent).join('');
          }
          set textContent(v) {
            this.childNodes = [];
            if (v !== null && v !== undefined && String(v) !== '') {
              const t = new MiniNode(3, '');
              t.nodeValue = String(v);
              t.parentElement = this;
              this.childNodes.push(t);
            }
          }
          appendChild(child) {
            if (child.nodeType === 11) {
              for (const k of [...child.childNodes]) this.appendChild(k);
              return child;
            }
            child.parentElement = this;
            child.ownerDocument = this.ownerDocument;
            this.childNodes.push(child);
            return child;
          }
          append(...nodes) {
            for (const n of nodes) {
              if (typeof n === 'string') {
                const t = new MiniNode(3, '');
                t.nodeValue = n;
                this.appendChild(t);
              } else if (n) this.appendChild(n);
            }
          }
          replaceChildren(...nodes) {
            this.childNodes = [];
            this.append(...nodes);
          }
          setAttribute(k, v) { this.attributes[k] = String(v); }
          getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
          hasAttribute(k) { return k in this.attributes; }
          removeAttribute(k) { delete this.attributes[k]; }
          addEventListener(ev, fn) {
            if (!this.listeners[ev]) this.listeners[ev] = [];
            this.listeners[ev].push(fn);
          }
          removeEventListener() {}
          focus() { this.ownerDocument.activeElement = this; }
          blur() {}
          select() {}
          closest(sel) {
            let cur = this;
            while (cur) {
              if (_matches(cur, sel)) return cur;
              cur = cur.parentElement;
            }
            return null;
          }
          contains(other) {
            let cur = other;
            while (cur) {
              if (cur === this) return true;
              cur = cur.parentElement;
            }
            return false;
          }
          matches(sel) { return _matches(this, sel); }
          querySelectorAll(sel) {
            const parts = sel.split(',').map(s => s.trim()).filter(Boolean);
            const out = [];
            const walk = (n) => {
              for (const ch of n.childNodes) {
                if (ch.nodeType === 1) {
                  if (parts.some(p => _matchesComplex(ch, p))) out.push(ch);
                  walk(ch);
                }
              }
            };
            walk(this);
            return out;
          }
          querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
          getBoundingClientRect() { return { left: 10, right: 120, top: 10, bottom: 44, width: 110, height: 34 }; }
        }
        function _matches(el, simple) {
          if (!el || el.nodeType !== 1) return false;
          let rest = simple.trim();
          const tagM = rest.match(/^[a-zA-Z0-9_-]+/);
          if (tagM) {
            if (el.tagName.toLowerCase() !== tagM[0].toLowerCase()) return false;
            rest = rest.slice(tagM[0].length);
          }
          const attrRe = /\\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\\]/g;
          let am;
          while ((am = attrRe.exec(rest)) !== null) {
            const k = am[1], v = am[2];
            if (!el.hasAttribute(k)) return false;
            if (v !== undefined && el.getAttribute(k) !== v) return false;
          }
          rest = rest.replace(attrRe, '');
          const idM = rest.match(/#([a-zA-Z0-9_-]+)/);
          if (idM && el.id !== idM[1]) return false;
          const clsRe = /\\.([a-zA-Z0-9_-]+)/g;
          let cm;
          while ((cm = clsRe.exec(rest)) !== null) {
            if (!el.classList.contains(cm[1])) return false;
          }
          return true;
        }
        function _matchesComplex(el, sel) {
          const parts = sel.trim().split(/\\s+/);
          if (!_matches(el, parts[parts.length - 1])) return false;
          if (parts.length === 1) return true;
          let cur = el.parentElement;
          let idx = parts.length - 2;
          while (cur && idx >= 0) {
            if (_matches(cur, parts[idx])) idx--;
            cur = cur.parentElement;
          }
          return idx < 0;
        }

        const doc = {
          documentElement: new MiniNode(1, 'html'),
          body: new MiniNode(1, 'body'),
          activeElement: null,
          createElement(tag) { const el = new MiniNode(1, tag); el.ownerDocument = doc; return el; },
          createElementNS(_ns, tag) { const el = new MiniNode(1, tag); el.ownerDocument = doc; return el; },
          createTextNode(txt) { const t = new MiniNode(3, ''); t.nodeValue = String(txt); t.ownerDocument = doc; return t; },
          createDocumentFragment() { const f = new MiniNode(11, ''); f.ownerDocument = doc; return f; },
          getElementById(id) { return doc.body.querySelector('#' + id); },
          querySelector(s) { return doc.body.querySelector(s); },
          querySelectorAll(s) { return doc.body.querySelectorAll(s); },
          addEventListener() {},
          removeEventListener() {},
        };
        doc.body.ownerDocument = doc;
        doc.documentElement.ownerDocument = doc;

        const kitToolbar = doc.createElement('div');
        kitToolbar.id = 'kit-toolbar';
        const kitRoot = doc.createElement('main');
        kitRoot.id = 'kit-screen';
        kitRoot.className = 'screen';
        const toast = doc.createElement('div');
        toast.id = 'toast';
        const pop = doc.createElement('div'); pop.id = 'ui-pop';
        const popT = doc.createElement('span'); popT.id = 'ui-pop-t';
        const popB = doc.createElement('div'); popB.id = 'ui-pop-b';
        pop.append(popT, popB);
        const menu = doc.createElement('div'); menu.id = 'ui-menu';
        const scrim = doc.createElement('div'); scrim.id = 'ui-scrim';
        const dialog = doc.createElement('div'); dialog.id = 'ui-dialog';
        const drawer = doc.createElement('aside'); drawer.id = 'ui-drawer';
        const modal = doc.createElement('div'); modal.id = 'modal-root';
        doc.body.append(kitToolbar, kitRoot, toast, pop, menu, scrim, dialog, drawer, modal);

        const winListeners = {};
        const storage = {};
        const ctx = {
          document: doc,
          window: {
            innerWidth: 1360,
            innerHeight: 820,
            location: { hash: '', search: '', pathname: '/tests/ui_kit.html' },
            history: { replaceState() {} },
            addEventListener(ev, fn) { (winListeners[ev] = winListeners[ev] || []).push(fn); },
            removeEventListener() {},
            matchMedia: () => ({ matches: false }),
          },
          URLSearchParams,
          localStorage: {
            getItem: (k) => (k in storage ? storage[k] : null),
            setItem: (k, v) => { storage[k] = String(v); },
          },
          requestAnimationFrame: (fn) => fn(),
          setTimeout: (fn) => { return 1; },
          clearTimeout: () => {},
          console,
          Date, Math, JSON, Object, Array, Set, Map, RegExp, String, Number, Boolean, Error, Promise,
          encodeURIComponent, decodeURIComponent,
        };
        ctx.window.document = doc;
        ctx.globalThis = ctx;

        vm.runInNewContext(fs.readFileSync('web/js/ui_text.js', 'utf8'), ctx);
        vm.runInNewContext(fs.readFileSync('web/js/api.js', 'utf8'), ctx);
        vm.runInNewContext(fs.readFileSync('web/js/app.js', 'utf8'), ctx);
        vm.runInNewContext(fs.readFileSync('tests/ui_kit.js', 'utf8'), ctx);
        for (const fn of (winListeners['DOMContentLoaded'] || [])) fn();

        // Kiểm chuyển nút chính khi sửa thay chỗ xem và trạng thái Việc tiếp theo trên cây DOM thực sự dựng
        const nextTextInitial = (kitRoot.querySelector('.next .next-text') || {}).textContent || '';
        const nextBtnBeforeEdit = kitRoot.querySelector('.next .btn-primary');
        const primaryCountBeforeEdit = kitRoot.querySelectorAll('.btn-primary').length;
        const inlineEditBtn = kitRoot.querySelectorAll('.fb button').find(b => b.textContent.includes('Sửa'));
        if (!nextBtnBeforeEdit) throw new Error('Không tìm thấy .next .btn-primary trước khi sửa');
        if (!inlineEditBtn) throw new Error('Không tìm thấy nút Sửa trong .fb');

        inlineEditBtn.listeners.click.forEach(fn => fn({ preventDefault() {}, stopPropagation() {} }));
        const hasSaveBtnDuringEdit = Boolean(kitRoot.querySelector('.fb .fb-edit .btn-primary'));
        const nextPrimaryDuringEdit = Boolean(kitRoot.querySelector('.next .btn-primary'));
        const primaryCountDuringEdit = kitRoot.querySelectorAll('.btn-primary').length;
        const screenEditingClass = kitRoot.classList.contains('is-editing');

        const cancelBtn = kitRoot.querySelectorAll('.fb .fb-edit button').find(b => b.textContent.trim() === 'Thôi');
        if (!cancelBtn) throw new Error('Không tìm thấy nút Thôi trong .fb .fb-edit');
        cancelBtn.listeners.click.forEach(fn => fn({ preventDefault() {}, stopPropagation() {} }));
        const hasPrimaryAfterCancel = Boolean(kitRoot.querySelector('.next .btn-primary'));
        const primaryCountAfterCancel = kitRoot.querySelectorAll('.btn-primary').length;
        const screenEditingAfterCancel = kitRoot.classList.contains('is-editing');

        // Kiểm chuyển Tình huống thử: Đang sửa & Yên lặng (char_card) và không có nút i s_prop nhầm
        const segBtns = kitRoot.querySelectorAll('.seg button');
        const editingSegBtn = segBtns.find(b => b.textContent.trim() === 'Đang sửa');
        const calmSegBtn = segBtns.find(b => b.textContent.trim() === 'Yên lặng');
        const workSegBtn = segBtns.find(b => b.textContent.trim() === 'Có việc chính');
        if (!editingSegBtn || !calmSegBtn || !workSegBtn) {
          throw new Error('Không tìm thấy đủ 3 nút Tình huống thử');
        }
        editingSegBtn.listeners.click.forEach(fn => fn({ preventDefault() {}, stopPropagation() {} }));
        const nextTextEditing = (kitRoot.querySelector('.next .next-text') || {}).textContent || '';
        const nextBtnEditing = kitRoot.querySelector('.next button');
        const nextCalmEditing = Boolean(kitRoot.querySelector('.next.calm'));

        calmSegBtn.listeners.click.forEach(fn => fn({ preventDefault() {}, stopPropagation() {} }));
        const nextTextCalm = (kitRoot.querySelector('.next .next-text') || {}).textContent || '';
        const nextBtnCalm = kitRoot.querySelector('.next button');
        const nextCalmClass = Boolean(kitRoot.querySelector('.next.calm'));

        // Trả lại Có việc chính trước khi audit
        workSegBtn.listeners.click.forEach(fn => fn({ preventDefault() {}, stopPropagation() {} }));
        const nextCardHasWrongSProp = Boolean(
          kitRoot.querySelectorAll('.card').find(c => c.textContent.includes('Tình huống thử'))
            ?.querySelector('[data-info="s_prop"]')
        );

        const scanKit = ctx._uiScanDisplayText(kitRoot);
        const auditKit = ctx._uiAuditKitDom(kitRoot);

        // Ca âm 1: cố tình bỏ 1 khóa info đang dùng
        const badBox = doc.createElement('div');
        const badBtn = doc.createElement('button');
        badBtn.className = 'i-btn';
        badBtn.setAttribute('data-info', 'khong_ton_tai_info_xyz');
        badBox.appendChild(badBtn);
        const badAuditMissingInfo = ctx._uiAuditKitDom(badBox);

        // Ca âm 2: chèn C-123, tên trường, vai tiếng Anh, lời thiết kế
        const negC = ctx._uiScanDisplayText('Nhân vật C-123 đi tới bến.');
        const negField = ctx._uiScanDisplayText('Thiếu core_json hoặc plot_unit_id.');
        const negRole = ctx._uiScanDisplayText('Bước draft chưa xong.');
        const negDesign = ctx._uiScanDisplayText('Ghi chú thiết kế: Trang mẫu theo D541.');
        const negPlaceholder = ctx._uiScanDisplayText('Chưa điền {name} ở đây.');

        // Quét phần cũ ngoài phạm vi (web/js/*.js trừ ui_text.js) để báo cáo riêng
        const oldFiles = fs.readdirSync('web/js').filter(f => f.endsWith('.js') && f !== 'ui_text.js');
        let oldStringIssues = 0;
        const oldByFile = {};
        for (const f of oldFiles) {
          const content = fs.readFileSync('web/js/' + f, 'utf8');
          const quoted = content.match(/"([^"\\\\]{4,})"|'([^'\\\\]{4,})'/g) || [];
          let cnt = 0;
          for (const q of quoted) {
            const inner = q.slice(1, -1);
            if (/[àáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵđ]/i.test(inner)) {
              const r = ctx._uiScanDisplayText(inner);
              cnt += r.issues.length;
            }
          }
          if (cnt > 0) {
            oldByFile[f] = cnt;
            oldStringIssues += cnt;
          }
        }

        console.log(JSON.stringify({
          nextFlow: {
            nextTextInitial,
            primaryCountBeforeEdit,
            hasSaveBtnDuringEdit,
            nextPrimaryDuringEdit,
            primaryCountDuringEdit,
            screenEditingClass,
            hasPrimaryAfterCancel,
            primaryCountAfterCancel,
            screenEditingAfterCancel,
            nextTextEditing,
            nextBtnEditing: Boolean(nextBtnEditing),
            nextCalmEditing,
            nextTextCalm,
            nextBtnCalm: Boolean(nextBtnCalm),
            nextCalmClass,
            nextCardHasWrongSProp,
          },
          scanKit,
          auditKit,
          badAuditMissingInfo,
          negatives: {
            entity: negC.issues.map(i => i.rule),
            field: negField.issues.map(i => i.rule),
            role: negRole.issues.map(i => i.rule),
            design: negDesign.issues.map(i => i.rule),
            placeholder: negPlaceholder.issues.map(i => i.rule),
          },
          oldScreensOutsideScope: { total: oldStringIssues, byFile: oldByFile },
        }));
        """
    )
    audit = result["auditKit"]
    print(
        f"\n[X1] Kit DOM audit: fields={audit['fieldsTotal']}, "
        f"fields_missing_info={audit['fieldsMissingInfo']}, "
        f"info_buttons={audit['infoButtonsTotal']}, "
        f"info_missing_key={audit['infoButtonsMissingKey']}, "
        f"locked_buttons={audit['lockedButtonsTotal']}, "
        f"locked_missing_reason={audit['lockedButtonsMissingReason']}, "
        f"nested_buttons={audit['nestedButtons']}"
    )
    print(f"[X1] Kit display text scan issues: {len(result['scanKit']['issues'])}")
    print(f"[X1] Old screens outside 8b.1 scope scan: {result['oldScreensOutsideScope']}")

    assert result["scanKit"]["ok"] is True, f"Trang kiểm còn chữ lọt: {result['scanKit']['issues']}"
    assert audit["fieldsTotal"] >= 5
    assert audit["fieldsMissingInfo"] == 0, f"Ô thiếu nút i: {audit['missingInfoFields']}"
    assert audit["infoButtonsMissingKey"] == 0, f"Nút i thiếu khóa: {audit['missingInfoKeys']}"
    assert audit["lockedButtonsMissingReason"] == 0, f"Nút khóa thiếu lý do: {audit['missingLockReasons']}"
    assert audit["nestedButtons"] == 0

    # Ca âm bắt buộc bị bắt
    assert result["badAuditMissingInfo"]["infoButtonsMissingKey"] == 1
    assert "entity_code" in result["negatives"]["entity"]
    assert "internal_field" in result["negatives"]["field"]
    assert "english_role" in result["negatives"]["role"]
    assert "design_note" in result["negatives"]["design"]
    assert "unfilled_placeholder" in result["negatives"]["placeholder"]

    # Hồi quy 10.2.3: dòng Việc tiếp theo char_card có đủ câu, chỉ 1 nút chính khi cần, ưu tiên Lưu lúc sửa và trả lại sau đó
    nf = result["nextFlow"]
    assert "AI đề xuất đổi thẻ của Minh ở 3 chỗ" in nf["nextTextInitial"]
    assert nf["primaryCountBeforeEdit"] == 1
    assert nf["hasSaveBtnDuringEdit"] is True
    assert nf["nextPrimaryDuringEdit"] is False
    assert nf["primaryCountDuringEdit"] == 1
    assert nf["screenEditingClass"] is True
    assert nf["hasPrimaryAfterCancel"] is True
    assert nf["primaryCountAfterCancel"] == 1
    assert nf["screenEditingAfterCancel"] is False
    assert "Bạn đang sửa mục Chuyện cũ" in nf["nextTextEditing"]
    assert nf["nextBtnEditing"] is False
    assert nf["nextCalmEditing"] is True
    assert "Thẻ nhân vật không còn việc chờ." in nf["nextTextCalm"]
    assert nf["nextBtnCalm"] is False
    assert nf["nextCalmClass"] is True
    assert nf["nextCardHasWrongSProp"] is False
