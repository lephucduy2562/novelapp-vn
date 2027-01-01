"""Kiểm thử X2 (GD8b-NV08c): chạy JS thật của Mạch ngầm, Ai biết gì, Biên niên trên JSON từ máy chủ thử."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from app import storage
from app.main import create_app
from app.world.story_event import create_story_event

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_node(script: str, payload: dict, tmp_path: Path) -> None:
    env = {"PATH": os.environ.get("PATH", "")}
    if "SystemRoot" in os.environ:
        env["SystemRoot"] = os.environ["SystemRoot"]
    script_path = tmp_path / "harness_8b8c.js"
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


def _make_auth_client(tmp_path: Path) -> tuple[TestClient, Path]:
    db_path = tmp_path / "ui_8b8c.db"
    cfg_path = tmp_path / "config.toml"
    app = create_app(database_path=db_path, config_path=cfg_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "mat-khau-thu-nghiem-123"}).status_code == 204
    assert client.post("/api/auth/login", json={"password": "mat-khau-thu-nghiem-123"}).status_code == 204
    return client, db_path


def _add_written(client: TestClient, bid: int, title: str, content: str, unit_id: int | None = None) -> dict:
    ch = client.post(f"/api/books/{bid}/chapters", json={"title": title}).json()
    if unit_id is not None:
        client.put(f"/api/chapters/{ch['id']}/plot_unit", json={"plot_unit_id": unit_id})
    client.post(f"/api/chapters/{ch['id']}/chapter_versions", json={"content": content})
    return client.get(f"/api/books/{bid}/chapters").json()[-1]


def _build_full_fixture(tmp_path: Path) -> tuple[dict, TestClient, Path]:
    client, db_path = _make_auth_client(tmp_path)
    book = client.post("/api/books", json={"title": "Sách X2"}).json()
    bid = book["id"]
    arc1 = client.post(f"/api/books/{bid}/plot_units", json={"level": "arc", "title": "Arc một"}).json()
    act1 = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc1["id"], "title": "Mở bến"}).json()
    act2 = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc1["id"], "title": "Nước lên"}).json()
    act3 = client.post(f"/api/books/{bid}/plot_units", json={"level": "act", "parent_id": arc1["id"], "title": "Sau lũ"}).json()
    # Mở act1 đóng act1, mở act2 để act2 là đang viết, act3 là Dự định
    assert client.post(f"/api/plot_units/{act1['id']}/open").status_code == 200
    assert client.post(f"/api/plot_units/{act1['id']}/close").status_code == 200
    assert client.post(f"/api/plot_units/{act2['id']}/open").status_code == 200
    client.put(f"/api/plot_units/{act2['id']}", json={
        "stage_notes": "Chặng 1 (4 chương): Dựng bến\nChặng 2 (5 chương): Hạnh chọn đi hay ở",
    })

    thanh = client.post(f"/api/books/{bid}/characters", json={"name": "Thành", "tier": "main"}).json()
    hanh = client.post(f"/api/books/{bid}/characters", json={"name": "Hạnh", "tier": "main"}).json()
    lua = client.post(f"/api/books/{bid}/characters", json={"name": "Bà Lụa", "tier": "support"}).json()
    assert client.put(f"/api/books/{bid}/setting_profile", json={
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
        "narrative_pov": "third_limited",
        "calendar_kind": "solar",
        "calendar_start_date": "2026-01-01",
        "pov_character_id": thanh["id"],
    }).status_code == 200

    chaps = []
    for i in range(1, 9):
        u_id = act1["id"] if i <= 4 else act2["id"]
        chaps.append(_add_written(client, bid, f"C{i}", f"Đoạn văn chương {i} có cái túi vải và <b>bến đò</b>.", u_id))
    # Chưa xóa chương 9 ngay; tạo sự kiện trỏ chương 9 rồi mới xóa chương 9
    ch_del = _add_written(client, bid, "C9 xóa", "Chương đã xóa.", act2["id"])

    # Dàn ý chương 8 có ends_on
    conn = storage.open_database(db_path)
    try:
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-12-22T10:00:00Z', '2026-12-22T10:00:00Z')",
            (chaps[7]["id"], json.dumps({"scenes": [], "ends_on": {"text": "Nước lên chân đê."}}, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()

    # Sự thật đủ 3 nhóm + dòng máy ghi
    sf_secret = client.post(f"/api/books/{bid}/story_facts", json={
        "label": "Giấy gọi học", "content": "<b>Trong túi</b> có giấy gọi", "is_secret": 1,
    }).json()
    sf_unlinked = client.post(f"/api/books/{bid}/story_facts", json={
        "label": "Chìa khóa cũ", "content": "Chìa khóa giấu dưới hiên", "is_secret": 1,
    }).json()
    sf_watch = client.post(f"/api/books/{bid}/story_facts", json={
        "label": "Chuyện đò cũ", "content": "Đò cũ đóng năm ngoái", "is_secret": 0,
    }).json()
    sf_common = client.post(f"/api/books/{bid}/story_facts", json={
        "label": "Chợ phiên", "content": "Chợ họp ngày rằm", "is_secret": 0, "common_knowledge": 1,
    }).json()
    sf_trash = client.post(f"/api/books/{bid}/story_facts", json={
        "label": "Sự thật rác", "content": "Đã bỏ", "is_secret": 1,
    }).json()
    client.delete(f"/api/story_facts/{sf_trash['id']}")

    k_ai = client.put(f"/api/story_facts/{sf_secret['id']}/knowledge/{thanh['id']}", json={
        "status": "believes_false", "how": "told", "via": "in_person",
        "told_by_character_id": lua["id"], "belief_text": "Tưởng Hạnh đi buôn",
    }).json()
    conn = storage.open_database(db_path)
    try:
        conn.execute("UPDATE character_knowledge SET source = 'ai' WHERE id = ?", (k_ai["id"],))
        conn.execute(
            "INSERT INTO ledger_change (chapter_version_id, target_table, target_id, action, origin, undone, before_json, after_json, created_at) "
            "VALUES (?, 'character_knowledge', ?, 'insert', 'ledger', 0, 'null', '{}', '2026-12-22T10:00:00Z')",
            (chaps[3]["current_chapter_version_id"], k_ai["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    # Mạch ngầm: hạn 8 (quá hạn), hạn 9 (sắp tới), hạn 10 (sắp tới), hạn 11 (chưa), lâu chưa nhắc, cổng hồi 3, thùng rác
    fs_over = client.post(f"/api/books/{bid}/foreshadows", json={
        "label": "Dây neo đò", "content": "<b>Ai cắt</b> dây neo", "weight": "major", "kind": "question",
        "due_by_chapter_number": 8, "planted_chapter_number": 1, "remind_every": 2,
    }).json()
    fs_due9 = client.post(f"/api/books/{bid}/foreshadows", json={
        "label": "Hạn chín", "content": "Chi tiết hạn chín", "weight": "major", "kind": "setup",
        "due_by_chapter_number": 9, "planted_chapter_number": 2, "story_fact_id": sf_secret["id"],
        "earliest_chapter_number": 12, "after_plot_unit_id": act3["id"],
    }).json()
    client.post(f"/api/foreshadows/{fs_due9['id']}/events", json={
        "chapter_id": chaps[2]["id"], "action": "plant", "plant_mode": "passing_detail", "quote": "túi vải",
    })
    fs_due10 = client.post(f"/api/books/{bid}/foreshadows", json={
        "label": "Hạn mười", "content": "Chi tiết hạn mười", "weight": "minor", "kind": "setup",
        "due_by_chapter_number": 10, "planted_chapter_number": 4,
    }).json()
    fs_ok11 = client.post(f"/api/books/{bid}/foreshadows", json={
        "label": "Hạn mười một", "content": "Chưa tới hạn", "weight": "minor", "kind": "consequence",
        "due_by_chapter_number": 11, "planted_chapter_number": 8, "holder_character_id": hanh["id"],
    }).json()
    fs_stale = client.post(f"/api/books/{bid}/foreshadows", json={
        "label": "Lâu chưa nhắc", "content": "Cần nhắc lại", "weight": "minor", "kind": "setup",
        "planted_chapter_number": 1, "remind_every": 3,
    }).json()
    fs_trash = client.post(f"/api/books/{bid}/foreshadows", json={
        "label": "Mục rác", "content": "Trong thùng rác", "weight": "minor",
    }).json()
    client.delete(f"/api/foreshadows/{fs_trash['id']}")

    # Sự kiện đủ 4 loại chỗ + chương đã xóa + C-<id> + câu trích + <b>
    conn = storage.open_database(db_path)
    try:
        se_pre = create_story_event(conn, bid, {
            "content": "Trước khi mở truyện", "story_day": -5, "day_certainty": "exact", "chapter_id": None,
        })
        se_act1 = create_story_event(conn, bid, {
            "content": f"C-{thanh['id']} gặp <b>C-{hanh['id']}</b> ở bến.", "story_day": 1, "day_certainty": "exact",
            "chapter_id": chaps[0]["id"], "character_ids": [thanh["id"], hanh["id"]],
            "hidden_witness_ids": [lua["id"]], "importance": 3,
        })
        conn.execute("UPDATE story_event SET pinned = 1 WHERE id = ?", (se_act1["id"],))
        conn.commit()
        se_act2 = create_story_event(conn, bid, {
            "content": "Thành nhìn thấy bóng người.", "story_day": 5, "day_certainty": "exact",
            "chapter_id": chaps[5]["id"], "character_ids": [thanh["id"]], "importance": 2,
        })
        se_delch = create_story_event(conn, bid, {
            "content": "Việc ở chương đã xóa.", "story_day": 7, "day_certainty": "exact",
            "chapter_id": ch_del["id"], "importance": 1,
        })
        se_noch = create_story_event(conn, bid, {
            "content": "Việc không gắn chương ngày dương.", "story_day": 9, "day_certainty": "exact", "chapter_id": None,
        })
        se_unk = create_story_event(conn, bid, {
            "content": "Việc không rõ ngày.", "story_day": None, "day_certainty": "unknown", "chapter_id": None,
        })
        conn.execute("UPDATE story_event SET quote = 'Câu trích bí mật' WHERE id = ?", (se_act1["id"],))
        # Xóa mềm chương 9 để giữ sự kiện deleted=0 trỏ tới chương trong thùng rác (không đụng khóa ngoại)
        conn.execute("UPDATE chapter SET deleted = 1 WHERE id = ?", (ch_del["id"],))
        conn.commit()
    finally:
        conn.close()
    se_trash = client.post(f"/api/books/{bid}/story_events", json={
        "content": "Sự kiện rác", "story_day": 2, "day_certainty": "exact", "chapter_id": chaps[1]["id"],
    }).json()
    client.delete(f"/api/story_events/{se_trash['id']}")
    client.post(f"/api/books/{bid}/calendar_marks", json={"story_day": 1, "label": "Ngày mở bến"})

    # Sách thứ 2: không có hồi nào
    book2 = client.post("/api/books", json={"title": "Sách không hồi"}).json()
    b2id = book2["id"]
    b2ch = _add_written(client, b2id, "Ch1", "Nội dung.")
    client.post(f"/api/books/{b2id}/story_events", json={
        "content": "Việc sách không hồi", "story_day": 1, "day_certainty": "exact", "chapter_id": b2ch["id"],
    })

    # Dựng gói dữ liệu thật từ TestClient
    data = {
        "book": book,
        "book2": book2,
        "ids": {
            "thanh": thanh["id"], "hanh": hanh["id"], "lua": lua["id"],
            "sfSecret": sf_secret["id"], "sfUnlinked": sf_unlinked["id"], "sfWatch": sf_watch["id"], "sfCommon": sf_common["id"], "sfTrash": sf_trash["id"],
            "fsOver": fs_over["id"], "fsDue9": fs_due9["id"], "fsDue10": fs_due10["id"], "fsOk11": fs_ok11["id"],
            "fsStale": fs_stale["id"], "fsTrash": fs_trash["id"],
            "seAct1": se_act1["id"], "seAct2": se_act2["id"], "sePre": se_pre["id"],
            "seDelCh": se_delch["id"], "seNoCh": se_noch["id"], "seUnk": se_unk["id"], "seTrash": se_trash["id"],
            "ch8": chaps[7]["id"],
        },
        "apis": {
            f"/api/books/{bid}/foreshadows?include_deleted=true": client.get(f"/api/books/{bid}/foreshadows?include_deleted=true").json(),
            f"/api/books/{bid}/foreshadows": client.get(f"/api/books/{bid}/foreshadows").json(),
            f"/api/books/{bid}/foreshadow_health": client.get(f"/api/books/{bid}/foreshadow_health").json(),
            f"/api/books/{bid}/story_facts?include_deleted=true": client.get(f"/api/books/{bid}/story_facts?include_deleted=true").json(),
            f"/api/books/{bid}/story_facts": client.get(f"/api/books/{bid}/story_facts").json(),
            f"/api/books/{bid}/characters?include_deleted=true": client.get(f"/api/books/{bid}/characters?include_deleted=true").json(),
            f"/api/books/{bid}/plot_units": client.get(f"/api/books/{bid}/plot_units").json(),
            f"/api/books/{bid}/chapters": client.get(f"/api/books/{bid}/chapters").json(),
            f"/api/books/{bid}/chapters?include_deleted=true": client.get(f"/api/books/{bid}/chapters?include_deleted=true").json(),
            f"/api/books/{bid}/story_events": client.get(f"/api/books/{bid}/story_events").json(),
            f"/api/books/{bid}/story_events?include_deleted=true": client.get(f"/api/books/{bid}/story_events?include_deleted=true").json(),
            f"/api/books/{bid}/calendar_marks": client.get(f"/api/books/{bid}/calendar_marks").json(),
            f"/api/books/{bid}/backward_story_days": client.get(f"/api/books/{bid}/backward_story_days").json(),
            f"/api/books/{bid}/setting_profile": client.get(f"/api/books/{bid}/setting_profile").json(),
            f"/api/books/{bid}/overview": client.get(f"/api/books/{bid}/overview").json(),
            f"/api/presets?book_id={bid}": client.get(f"/api/presets?book_id={bid}").json(),
            f"/api/chapters/{chaps[7]['id']}/chapter_plan": client.get(f"/api/chapters/{chaps[7]['id']}/chapter_plan").json(),
            f"/api/books/{b2id}/story_events?include_deleted=true": client.get(f"/api/books/{b2id}/story_events?include_deleted=true").json(),
            f"/api/books/{b2id}/calendar_marks": [],
            f"/api/books/{b2id}/backward_story_days": [],
            f"/api/books/{b2id}/chapters?include_deleted=true": client.get(f"/api/books/{b2id}/chapters?include_deleted=true").json(),
            f"/api/books/{b2id}/characters?include_deleted=true": [],
            f"/api/books/{b2id}/plot_units": [],
            f"/api/books/{b2id}/foreshadows": [],
            f"/api/books/{b2id}/story_facts": [],
            f"/api/books/{b2id}/foreshadow_health": client.get(f"/api/books/{b2id}/foreshadow_health").json(),
            f"/api/books/{b2id}/setting_profile": client.get(f"/api/books/{b2id}/setting_profile").json(),
            f"/api/books/{b2id}/overview": client.get(f"/api/books/{b2id}/overview").json(),
            f"/api/presets?book_id={b2id}": client.get(f"/api/presets?book_id={b2id}").json(),
        },
    }
    return data, client, db_path


_NODE_HARNESS = r"""
const fs = require('fs'), vm = require('vm'), path = require('path'), assert = require('assert');
const DATA = JSON.parse(fs.readFileSync(0, 'utf8'));
const REPO = process.cwd();

class MiniNode {
  constructor(nodeType, tagName) {
    this.nodeType = nodeType;
    this.tagName = tagName ? tagName.toUpperCase() : '';
    this.childNodes = [];
    this.parentElement = null;
    this.attributes = {};
    this.style = { setProperty() {}, removeProperty() {} };
    this.dataset = {};
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this.value = '';
    this.checked = false;
    this._classSet = new Set();
    this.classList = {
      add: (...cs) => cs.forEach(c => c && this._classSet.add(c)),
      remove: (...cs) => cs.forEach(c => this._classSet.delete(c)),
      toggle: (c, f) => { const on = f === undefined ? !this._classSet.has(c) : Boolean(f); if (on) this._classSet.add(c); else this._classSet.delete(c); return on; },
      contains: (c) => this._classSet.has(c),
    };
  }
  get className() { return [...this._classSet].join(' '); }
  set className(v) { this._classSet = new Set(String(v || '').split(/\s+/).filter(Boolean)); }
  get id() { return this.attributes.id || ''; }
  set id(v) { this.attributes.id = String(v); }
  get children() { return this.childNodes.filter(c => c.nodeType === 1); }
  get textContent() { if (this.nodeType === 3) return this.nodeValue || ''; return this.childNodes.map(c => c.textContent).join(''); }
  set textContent(v) { this.childNodes = []; if (v !== null && v !== undefined && String(v) !== '') { const t = new MiniNode(3, ''); t.nodeValue = String(v); t.parentElement = this; this.childNodes.push(t); } }
  appendChild(c) {
    if (c.nodeType === 11) { for (const k of [...c.childNodes]) this.appendChild(k); return c; }
    if (c.parentElement) { const idx = c.parentElement.childNodes.indexOf(c); if (idx >= 0) c.parentElement.childNodes.splice(idx, 1); }
    c.parentElement = this; c.ownerDocument = this.ownerDocument; this.childNodes.push(c); return c;
  }
  append(...ns) { for (const n of ns) { if (typeof n === 'string') { const t = new MiniNode(3, ''); t.nodeValue = n; this.appendChild(t); } else if (n) this.appendChild(n); } }
  replaceChildren(...ns) { this.childNodes = []; this.append(...ns); }
  setAttribute(k, v) { this.attributes[k] = String(v); if (k.startsWith('data-')) { const ck = k.slice(5).replace(/-([a-z])/g, (_, x) => x.toUpperCase()); this.dataset[ck] = String(v); } }
  getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
  hasAttribute(k) { return k in this.attributes; }
  removeAttribute(k) { delete this.attributes[k]; }
  addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
  removeEventListener(ev, fn) { if (this.listeners[ev]) this.listeners[ev] = this.listeners[ev].filter(x => x !== fn); }
  dispatchEvent(ev) { for (const fn of (this.listeners[ev.type] || [])) fn(ev); }
  click() { if (!this.disabled) { for (const fn of (this.listeners.click || [])) fn({ type: 'click', target: this, currentTarget: this, preventDefault() {}, stopPropagation() {} }); } }
  focus() { if (this.ownerDocument) this.ownerDocument.activeElement = this; }
  blur() {}
  select() {}
  scrollIntoView() {}
  setSelectionRange() {}
  closest(sel) { let cur = this; while (cur) { if (_matches(cur, sel)) return cur; cur = cur.parentElement; } return null; }
  contains(other) { let cur = other; while (cur) { if (cur === this) return true; cur = cur.parentElement; } return false; }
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
  if (tagM) { if (el.tagName.toLowerCase() !== tagM[0].toLowerCase()) return false; rest = rest.slice(tagM[0].length); }
  const attrRe = /\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]/g;
  let am;
  while ((am = attrRe.exec(rest)) !== null) {
    const k = am[1], v = am[2];
    let actual = el.hasAttribute(k) ? el.getAttribute(k) : null;
    if (actual === null && k.startsWith('data-')) {
      const ck = k.slice(5).replace(/-([a-z])/g, (_, x) => x.toUpperCase());
      if (ck in el.dataset) actual = String(el.dataset[ck]);
    }
    if (actual === null) return false;
    if (v !== undefined && actual !== v) return false;
  }
  rest = rest.replace(attrRe, '');
  const idM = rest.match(/#([a-zA-Z0-9_-]+)/);
  if (idM && el.id !== idM[1]) return false;
  const clsRe = /\.([a-zA-Z0-9_-]+)/g;
  let cm;
  while ((cm = clsRe.exec(rest)) !== null) { if (!el.classList.contains(cm[1])) return false; }
  return true;
}
function _matchesComplex(el, sel) {
  const parts = sel.trim().split(/\s+/);
  if (!_matches(el, parts[parts.length - 1])) return false;
  if (parts.length === 1) return true;
  let cur = el.parentElement, idx = parts.length - 2;
  while (cur && idx >= 0) { if (_matches(cur, parts[idx])) idx--; cur = cur.parentElement; }
  return idx < 0;
}

const doc = {
  documentElement: new MiniNode(1, 'html'),
  body: new MiniNode(1, 'body'),
  activeElement: null,
  createElement(t) { const el = new MiniNode(1, t); el.ownerDocument = doc; return el; },
  createElementNS(_ns, t) { const el = new MiniNode(1, t); el.ownerDocument = doc; return el; },
  createTextNode(s) { const t = new MiniNode(3, ''); t.nodeValue = String(s); t.ownerDocument = doc; return t; },
  createDocumentFragment() { const f = new MiniNode(11, ''); f.ownerDocument = doc; return f; },
  getElementById(id) { return doc.body.querySelector('#' + id); },
  querySelector(s) { return doc.body.querySelector(s); },
  querySelectorAll(s) { return doc.body.querySelectorAll(s); },
  addEventListener() {},
  removeEventListener() {},
  contains(n) { return doc.body.contains(n) || doc.documentElement.contains(n); },
};
doc.body.ownerDocument = doc; doc.documentElement.ownerDocument = doc;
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
doc.body.append(appRoot, toast, pop, menu, scrim, dialog, drawer);

const loc = { hash: '#/world/foreshadows', search: '', pathname: '/' };
const ctxObj = {
  document: doc,
  window: { innerWidth: 1360, innerHeight: 820, location: loc, addEventListener() {}, removeEventListener() {}, matchMedia: () => ({ matches: false }), scrollX: 0, scrollY: 0, getComputedStyle: () => ({ position: 'fixed' }) },
  localStorage: { getItem: () => null, setItem() {} },
  requestAnimationFrame: fn => fn(),
  setTimeout: (fn) => { return 1; },
  clearTimeout() {},
  console, Date, Math, JSON, Object, Array, Set, Map, RegExp, String, Number, Boolean, Error, Promise,
  encodeURIComponent, decodeURIComponent, URLSearchParams, parseInt, isFinite,
};
ctxObj.window.document = doc;
ctxObj.globalThis = ctxObj;
const vmCtx = vm.createContext(ctxObj);
for (const rel of ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/world.js', 'web/js/plot_units.js', 'web/js/foreshadows.js', 'web/js/story_facts.js', 'web/js/story_events.js', 'web/js/plot_ledger.js']) {
  vm.runInContext(fs.readFileSync(path.join(REPO, rel), 'utf8'), vmCtx, { filename: rel });
}
const toasts = [];
const apiCalls = [];
ctxObj.showToast = (msg, opts) => { toasts.push({ msg, opts: opts || {} }); };
ctxObj.navigateTo = (h) => { loc.hash = h; };
let customApiHandler = null;
ctxObj.callApi = async (url, opts = {}) => {
  apiCalls.push({ url, method: opts.method || 'GET', body: opts.body || null });
  if (customApiHandler) return customApiHandler(url, opts);
  if (url in DATA.apis) return JSON.parse(JSON.stringify(DATA.apis[url]));
  return [];
};
const flush = () => new Promise(r => setImmediate(r));
const _clickText = (root, txt) => {
  const b = root.querySelectorAll('button').find(x => x.textContent.trim().includes(txt));
  assert.ok(b, `Không thấy nút "${txt}"`);
  b.click();
  return b;
};

(async () => {
  // === 1. MẠCH NGẦM ===
  const UI_INFO = vm.runInContext('UI_TEXT.info', vmCtx);
  const checkInfoKeys = (root, where) => {
    const btns = root.querySelectorAll('[data-info]');
    for (const b of btns) {
      const k = b.getAttribute('data-info');
      const entry = UI_INFO && UI_INFO[k];
      assert.ok(entry && (Array.isArray(entry) ? (entry.length >= 2 && Boolean(entry[1])) : (typeof entry === 'string' || entry.body || entry.text || entry.title)), `Nút info thiếu lời tại ${where}: ${k}`);
    }
  };
  await ctxObj.renderForeshadowsSubsection(appRoot, DATA.book);
  const mnTxt = appRoot.textContent;
  assert.ok(mnTxt.includes('Cần để ý ngay (4)'), 'Cần để ý ngay phải gồm quá hạn(8), sắp tới(9,10), lâu chưa nhắc(1) => 4 mục');
  assert.ok(mnTxt.includes('Đang ủ và theo dõi (2)'), 'Đang ủ gồm hạn 11 và 1 sự thật chưa nối => 2 mục');
  assert.ok(mnTxt.includes('Đã giải, đã bỏ, thùng rác (1)'), 'Thùng rác có 1 mục');
  // Mục vừa quá hạn vừa lâu chưa nhắc chỉ hiện đúng 1 lần
  assert.strictEqual(appRoot.querySelectorAll(`#mn-${DATA.ids.fsOver}`).length, 1);
  // Kiểm ranh giới hạn: 8 là quá hạn, 9 và 10 sắp tới, 11 không nằm trong Cần để ý
  const overRow = appRoot.querySelector(`#mn-${DATA.ids.fsOver}`);
  assert.ok(overRow.textContent.includes('Ưu tiên sửa · quá hạn chương 8'));
  assert.ok(appRoot.querySelector(`#mn-${DATA.ids.fsDue9}`).textContent.includes('Nên xem · sắp tới hạn chương 9'));
  assert.ok(appRoot.querySelector(`#mn-${DATA.ids.fsDue10}`).textContent.includes('Nên xem · sắp tới hạn chương 10'));
  assert.ok(!appRoot.querySelector(`#mn-${DATA.ids.fsOk11}`).textContent.includes('sắp tới hạn'));
  // Mở mục fsDue9 để kiểm bảng "Bạn đặt và trên trang" đủ 6 dòng + trạng thái mặc định theo mức
  appRoot.querySelector(`#mn-${DATA.ids.fsDue9} .srow-h`).click();
  const due9Txt = appRoot.querySelector(`#mn-${DATA.ids.fsDue9}`).textContent;
  assert.ok(due9Txt.includes('Bạn đặt và trên trang'));
  assert.ok(due9Txt.includes('Trên trang, tới chương 8'));
  assert.ok(due9Txt.includes('Gieo ít nhất'));
  assert.ok(due9Txt.includes('mặc định theo mức'));
  assert.ok(due9Txt.includes('Mới gieo 1 lần'));
  assert.ok(due9Txt.includes('Nuôi ít nhất'));
  assert.ok(due9Txt.includes('Không giải trước chương 12'));
  assert.ok(due9Txt.includes('Không giải trước hồi 3'));
  assert.ok(due9Txt.includes('Còn 1 chương'));
  assert.ok(due9Txt.includes('Nhắc mỗi'));
  // Mở mục quá hạn: quá hạn + chữ <b> hiện nguyên văn + chưa gieo lần nào
  appRoot.querySelector(`#mn-${DATA.ids.fsOver} .srow-h`).click();
  const overOpenTxt = appRoot.querySelector(`#mn-${DATA.ids.fsOver}`).textContent;
  assert.ok(overOpenTxt.includes('<b>Ai cắt</b>'));
  assert.ok(overOpenTxt.includes('Quá hạn 1 chương'));
  assert.ok(overOpenTxt.includes('Chưa gieo lần nào'));
  assert.ok(overOpenTxt.includes('Bắt đầu tính từ lần gieo đầu tiên'));
  assert.ok(overOpenTxt.includes('chương chưa nhắc'), 'fsOver có planted_chapter_number=1 và stale => hiện Đã {k} chương chưa nhắc');
  // Sự thật bí mật chưa nối mạch ngầm hiện dòng riêng có nút sang Ai biết gì
  const unlinkedFactRow = appRoot.querySelectorAll('.srow').find(r => r.textContent.includes('Chìa khóa cũ'));
  assert.ok(unlinkedFactRow, 'Phải hiện dòng sự thật bí mật đứng riêng');
  unlinkedFactRow.querySelector('.srow-h').click();
  assert.ok(unlinkedFactRow.textContent.includes('Mục này là một sự thật ở màn Ai biết gì.'));
  assert.ok(unlinkedFactRow.textContent.includes('Mở ở Ai biết gì'));
  // Kiểm 5 lọc
  for (const fid of ['foreshadow', 'secret', 'misunderstanding', 'question', 'all']) {
    appRoot.querySelector(`[data-mn-filter="${fid}"]`).click();
  }
  checkInfoKeys(appRoot, 'Mạch ngầm');
  assert.strictEqual(ctxObj._uiScanDisplayText(appRoot).ok, true, 'Mạch ngầm quét chữ phải sạch');

  // Mạch ngầm: Dời hạn, Bỏ mục này, Mở lại, Bỏ vào thùng rác, Lấy lại, Xóa hẳn
  apiCalls.length = 0;
  const due10Row = appRoot.querySelector(`#mn-${DATA.ids.fsDue10}`);
  if (!due10Row.classList.contains('is-open')) due10Row.querySelector('.srow-h').click();
  due10Row.querySelector('[aria-haspopup="menu"]').click();
  _clickText(menu, 'Dời hạn giải…');
  checkInfoKeys(dialog, 'Hộp Dời hạn');
  const dueIn = dialog.querySelector('input');
  dueIn.value = '15';
  dueIn.dispatchEvent({ type: 'input' });
  _clickText(dialog, 'Dời hạn');
  await flush(); await flush();
  assert.ok(apiCalls.some(c => c.method === 'PUT' && c.url.includes(`/foreshadows/${DATA.ids.fsDue10}`) && c.body.due_by_chapter_number === 15), 'Dời hạn phải gửi PUT due_by_chapter_number=15');

  apiCalls.length = 0;
  const ok11Row = appRoot.querySelector(`#mn-${DATA.ids.fsOk11}`);
  if (!ok11Row.classList.contains('is-open')) ok11Row.querySelector('.srow-h').click();
  ok11Row.querySelector('[aria-haspopup="menu"]').click();
  _clickText(menu, 'Bỏ mục này');
  await flush(); await flush();
  assert.ok(apiCalls.some(c => c.method === 'PUT' && c.url.includes(`/foreshadows/${DATA.ids.fsOk11}`) && c.body.status === 'dropped'), 'Bỏ mục phải gửi PUT status=dropped');

  // Mở nhóm cuối để kiểm thùng rác (Lấy lại, Xóa hẳn)
  const mnTrashGroup = appRoot.querySelectorAll('.srow').find(r => r.textContent.includes('Đã giải, đã bỏ, thùng rác'));
  assert.ok(mnTrashGroup, 'Phải có nhóm cuối Mạch ngầm');
  if (!mnTrashGroup.classList.contains('is-open')) mnTrashGroup.querySelector('.srow-h').click();
  apiCalls.length = 0;
  _clickText(mnTrashGroup, 'Lấy lại');
  await flush(); await flush();
  assert.ok(apiCalls.some(c => c.method === 'POST' && c.url.includes(`/foreshadows/${DATA.ids.fsTrash}/undelete`)), 'Lấy lại phải gọi POST /undelete');

  const _activeConfirmDlg = () => {
    const cd = doc.getElementById('ui-confirm-dialog');
    if (cd && !cd.hidden) return cd;
    return dialog;
  };
  // Xóa hẳn (xác nhận trên hộp hỏi lại)
  apiCalls.length = 0;
  _clickText(mnTrashGroup, 'Xóa hẳn');
  await flush();
  const mnConfDlg = _activeConfirmDlg();
  assert.ok(mnConfDlg && !mnConfDlg.hidden, 'Phải mở hộp hỏi lại xóa hẳn');
  _clickText(mnConfDlg, 'Xóa hẳn');
  await flush(); await flush();
  assert.ok(apiCalls.some(c => c.method === 'POST' && c.url.includes(`/foreshadows/${DATA.ids.fsTrash}/purge`)), 'Xóa hẳn phải gọi POST /purge');

  // Mở lại mục đã bỏ (phải xóa resolved_chapter_number)
  const mnReopenApis = JSON.parse(JSON.stringify(DATA.apis));
  const fsResolvedMock = mnReopenApis[`/api/books/${DATA.book.id}/foreshadows?include_deleted=true`].find(x => x.id === DATA.ids.fsOk11);
  fsResolvedMock.status = 'resolved';
  fsResolvedMock.resolved_chapter_number = 8;
  customApiHandler = async (url) => (url in mnReopenApis ? JSON.parse(JSON.stringify(mnReopenApis[url])) : []);
  await ctxObj.renderForeshadowsSubsection(appRoot, DATA.book);
  const mnResRow = appRoot.querySelector(`#mn-${DATA.ids.fsOk11}`);
  mnResRow.querySelector('.srow-h').click();
  apiCalls.length = 0;
  _clickText(mnResRow, 'Mở lại');
  await flush(); await flush();
  const reopenPut = apiCalls.find(c => c.method === 'PUT' && c.url.includes(`/foreshadows/${DATA.ids.fsOk11}`));
  assert.ok(reopenPut && reopenPut.body.status === 'open' && reopenPut.body.resolved_chapter_number === null, 'Mở lại phải xóa resolved_chapter_number');
  customApiHandler = null;

  // === 2. AI BIẾT GÌ ===
  await ctxObj.renderStoryFactsSubsection(appRoot, DATA.book, { initialExpandedFactId: DATA.ids.sfSecret });
  const abTxt = appRoot.textContent;
  assert.ok(abTxt.includes('Đang giấu hoặc có người hiểu sai (2)'));
  assert.ok(abTxt.includes('Đang theo dõi (1)'));
  assert.ok(abTxt.includes('Ai cũng biết, chỉ tác giả giữ, thùng rác (2)'));
  const machineLabels = (el) => el.querySelectorAll('.machine-mark').map((m) => m.getAttribute('aria-label'));
  assert.ok(machineLabels(appRoot).includes('máy ghi sau chương 4'), 'Phải có dấu máy ghi sau chương 4');
  assert.ok(abTxt.includes('<b>Trong túi</b>'), 'Chữ <b> hiện nguyên văn');
  checkInfoKeys(appRoot, 'Ai biết gì');
  assert.strictEqual(ctxObj._uiScanDisplayText(appRoot).ok, true, 'Ai biết gì quét chữ phải sạch');

  // Sửa dòng máy ghi -> nhãn "máy ghi sau chương 4" biến mất khi máy chủ trả source='author'
  const sfAfterEditApis = JSON.parse(JSON.stringify(DATA.apis));
  const sfListAfter = sfAfterEditApis[`/api/books/${DATA.book.id}/story_facts?include_deleted=true`];
  const editedFact = sfListAfter.find(f => f.id === DATA.ids.sfSecret);
  const editedK = editedFact.knowledge.find(k => k.character_id === DATA.ids.thanh);
  customApiHandler = async (url, opts) => {
    if (opts.method === 'PUT' && url.includes(`/knowledge/${DATA.ids.thanh}`)) {
      editedK.source = 'author';
      editedK.ai_chapter_number = null;
      editedK.belief_text = opts.body.belief_text;
      return JSON.parse(JSON.stringify(editedK));
    }
    if (url in sfAfterEditApis) return JSON.parse(JSON.stringify(sfAfterEditApis[url]));
    return [];
  };
  _clickText(appRoot.querySelector(`#ab-${DATA.ids.sfSecret}`), 'Sửa');
  checkInfoKeys(dialog, 'Hộp Sửa ai biết');
  const beliefIn = dialog.querySelector('#kn-dlg-belief');
  beliefIn.value = 'Tưởng Hạnh đi thăm cô';
  beliefIn.dispatchEvent({ type: 'input' });
  apiCalls.length = 0;
  _clickText(dialog, 'Lưu');
  await flush(); await flush();
  const editKPut = apiCalls.find(c => c.method === 'PUT' && c.url.includes(`/knowledge/${DATA.ids.thanh}`));
  assert.ok(editKPut && !('via' in editKPut.body) && !('told_by_character_id' in editKPut.body) && !('source_story_event_id' in editKPut.body), 'Sửa ai biết không được gửi 3 trường máy ghi');
  assert.ok(!machineLabels(appRoot.querySelector(`#ab-${DATA.ids.sfSecret}`)).includes('máy ghi sau chương 4'), 'Sau khi tác giả sửa, nhãn máy ghi phải mất');
  customApiHandler = null;

  // Hoàn tác sau "Đặt về Chưa biết" phải gửi đủ 3 trường cũ
  await ctxObj.renderStoryFactsSubsection(appRoot, DATA.book, { initialExpandedFactId: DATA.ids.sfSecret });
  apiCalls.length = 0;
  _clickText(appRoot.querySelector(`#ab-${DATA.ids.sfSecret}`), 'Sửa');
  _clickText(dialog, 'Đặt về Chưa biết');
  await flush(); await flush();
  const delCall = apiCalls.find(c => c.method === 'DELETE' && c.url.includes(`/knowledge/${DATA.ids.thanh}`));
  assert.ok(delCall, 'Phải gọi DELETE knowledge');
  const lastToast = toasts[toasts.length - 1];
  assert.ok(lastToast && typeof lastToast.opts.onAction === 'function', 'Toast phải có Hoàn tác');
  // Kiểm luôn Hoàn tác từ màn khác (đã đổi hash)
  loc.hash = '#/world/foreshadows';
  await lastToast.opts.onAction();
  const undoPut = apiCalls.find(c => c.method === 'PUT' && c.url.includes(`/knowledge/${DATA.ids.thanh}`));
  assert.ok(undoPut && undoPut.body.via === 'in_person' && undoPut.body.told_by_character_id === DATA.ids.lua, 'Hoàn tác từ màn khác phải trả đủ via và told_by_character_id');

  // === 3. BIÊN NIÊN ===
  loc.hash = '#/world/story_events';
  await ctxObj.renderStoryEventsSubsection(appRoot, DATA.book);
  const bnTxt = appRoot.textContent;
  // Nhóm đóng thì chưa dựng nội dung
  const closedGroup = appRoot.querySelector('[data-bn-group="pre"]');
  assert.ok(closedGroup && closedGroup.querySelector('.bn-g-b').childNodes.length === 0, 'Nhóm đóng phải chưa dựng nội dung');
  // Thẻ Ranh giới đủ 3 dòng
  assert.ok(bnTxt.includes('Chương 8 kết ở: Nước lên chân đê.'));
  assert.ok(bnTxt.includes('Chặng 2 của hồi 2: Hạnh chọn đi hay ở'));
  assert.ok(bnTxt.includes('Chưa giải "Hạn chín" (không giải trước hồi 3).'));
  assert.ok(bnTxt.includes('<b>Hạnh</b>'), 'Nội dung sự kiện giữ nguyên <b>');
  // Mở mọi nhóm để đếm: tổng sự kiện hiển thị == số sự kiện chưa xóa (6)
  for (const g of appRoot.querySelectorAll('[data-bn-group]')) {
    const h = g.querySelector('.act-h'); if (h.getAttribute('aria-expanded') === 'false') h.click();
  }
  const groupKeys = appRoot.querySelectorAll('[data-bn-group]').map(g => g.dataset.bnGroup);
  assert.ok(groupKeys.includes('pre'), 'Phải có nhóm Trước khi mở truyện');
  assert.ok(groupKeys.some(k => k.startsWith('act-')), 'Phải có nhóm hồi từ overview.plot_units');
  assert.ok(groupKeys.includes('no-act'), 'Phải có nhóm Chưa thuộc hồi nào (chương đã xóa)');
  assert.ok(groupKeys.includes('no-chapter'), 'Phải có nhóm Việc không gắn chương');
  // Sự kiện trỏ chương đã xóa hiện nhãn thùng rác, không phải liên kết <a>
  const delChRow = appRoot.querySelector(`#ev-${DATA.ids.seDelCh}`);
  assert.ok(delChRow, 'Phải hiện sự kiện ở chương đã xóa');
  assert.ok(delChRow.textContent.includes('Chương 9 (đang ở thùng rác)'), 'Phải ghi Chương 9 (đang ở thùng rác)');
  assert.strictEqual(delChRow.querySelectorAll('a').length, 0, 'Chương đã xóa không được bấm liên kết');
  const activeEvs = DATA.apis[`/api/books/${DATA.book.id}/story_events?include_deleted=true`].filter(e => e.deleted === 0);
  assert.strictEqual(appRoot.querySelectorAll('.ev').length, activeEvs.length, 'Tổng số dòng sự kiện mọi nhóm phải bằng số sự kiện chưa xóa');
  // Lọc cộng nhau rồi bỏ lọc
  appRoot.querySelector('[data-bn-filter="hi"]').click();
  assert.strictEqual(appRoot.querySelectorAll('.ev').length, 1);
  appRoot.querySelector('[data-bn-filter="pin"]').click();
  assert.strictEqual(appRoot.querySelectorAll('.ev').length, 1);
  appRoot.querySelector('[data-bn-filter="all"]').click();
  checkInfoKeys(appRoot, 'Biên niên');
  // Kiểm lỗi nguồn riêng trên thẻ Ranh giới
  customApiHandler = async (url) => {
    if (url.includes('/chapter_plan')) throw new Error('boom');
    if (url in DATA.apis) return JSON.parse(JSON.stringify(DATA.apis[url]));
    return [];
  };
  await ctxObj.renderStoryEventsSubsection(appRoot, DATA.book);
  assert.ok(appRoot.textContent.includes('dàn ý chương trước'), 'Lỗi 1 nguồn chỉ báo dòng đó');
  customApiHandler = null;
  // Sách không có hồi -> nhóm Chưa thuộc hồi nào mở sẵn
  await ctxObj.renderStoryEventsSubsection(appRoot, DATA.book2);
  assert.ok(appRoot.textContent.includes('Việc sách không hồi'));
  assert.strictEqual(ctxObj._uiScanDisplayText(appRoot).ok, true, 'Biên niên quét chữ phải sạch');

  // Sửa sự kiện có C-<id> chỉ đổi mức -> KHÔNG gửi content
  await ctxObj.renderStoryEventsSubsection(appRoot, DATA.book);
  for (const g of appRoot.querySelectorAll('[data-bn-group]')) {
    const h = g.querySelector('.act-h'); if (h.getAttribute('aria-expanded') === 'false') h.click();
  }
  const evRow1 = appRoot.querySelector(`#ev-${DATA.ids.seAct1}`);
  evRow1.querySelector('.ev-h').click();
  _clickText(evRow1, 'Sửa');
  checkInfoKeys(dialog, 'Hộp Sửa sự kiện');
  _clickText(dialog, 'Phụ');
  apiCalls.length = 0;
  _clickText(dialog, 'Lưu sự kiện');
  await flush(); await flush();
  const putEv = apiCalls.find(c => c.method === 'PUT' && c.url.includes(`/story_events/${DATA.ids.seAct1}`));
  assert.ok(putEv, 'Phải gửi PUT sửa sự kiện');
  assert.strictEqual('content' in putEv.body, false, 'Không sửa ô content thì KHÔNG gửi trường content lên!');

  // === 4. VIỆC TIẾP THEO (đủ câu đã điền biến của 3 nhóm) ===
  assert.strictEqual(
    ctxObj._uiSelectNext('foreshadows', { overdue: { title: 'Dây neo', c: 8, next: 9 } }).text,
    '"Dây neo" đã quá hạn giải (nên giải trước chương 8). Giải ở chương 9, hoặc dời hạn.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('foreshadows', { due_unnurtured: { title: 'Túi', c: 9, a: 1, b: 3, next: 9 } }).text,
    '"Túi" sắp tới hạn ở chương 9 mà mới gieo 1 trong 3 lần, nên AI chưa được giải. Gieo thêm ở chương 9, hoặc dời hạn.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('foreshadows', { due_soon: { title: 'Túi', c: 10, next: 9 } }).text,
    '"Túi" sắp tới hạn ở chương 10. Xem lời giải dự kiến trước khi lập dàn ý chương 9.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('foreshadows', { stale: { title: 'Cờ', k: 6, next: 9 } }).text,
    '"Cờ" đã 6 chương chưa nhắc. Bước Lập dàn ý sẽ được dặn đưa mục này lên trang ở chương 9.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('foreshadows', { auto_dropped: { title: 'Phụ', k: 30 } }).text,
    'App vừa tự bỏ "Phụ" vì đã 30 chương không được nhắc. Mở lại nếu bạn vẫn cần.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('foreshadows', { acts_imbalance: { n: 2, a: 4, b: 1 } }).text,
    'Hồi 2 gieo 4 mục mới mà mới giải 1. Cân nhắc giải bớt một mục cũ trước khi gieo thêm.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('foreshadows', { empty: true }).text,
    'Chưa có mục mạch ngầm nào. Thêm một phục bút khi bạn cài một chi tiết định giải về sau.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('foreshadows', {}).text,
    'Các mục đang ủ đúng luật. Không có việc gì cần làm.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('knowledge', { empty: true }).text,
    'Chưa có sự thật nào được theo dõi. Ghi một sự thật khi có người giấu điều gì hay có người hiểu sai.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('knowledge', {}, { detail: '' }).text,
    'Không có việc gì cần làm.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('knowledge', {}, { detail: '2 sự thật đang được giấu. Thành đang tin sai một điều.' }).text,
    'Không có việc gì cần làm. 2 sự thật đang được giấu. Thành đang tin sai một điều.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('timeline', { backward: { c: 7, d: 11, p: 6, pd: 12 } }).text,
    'Chương 7 bắt đầu ở ngày 11, sớm hơn ngày bắt đầu của chương 6 (ngày 12). Sửa ngày của chương 7; nếu chương là hồi tưởng hay giấc mơ thì đặt tầng truyện của chương cho đúng.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('timeline', { stale: { n: 8 } }).text,
    'Chương 8 đã sửa sau lần ghi biên niên, nên biên niên chưa có những thay đổi ấy. Lưu lại biên niên của chương 8 trong trang viết.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('timeline', { empty: true }).text,
    'Biên niên còn trống. Viết xong chương đầu, bước Biên niên sẽ ghi các việc của chương vào đây.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('timeline', { long: { n: 182 } }).text,
    'Biên niên đã cập nhật tới chương 182. Các hồi đã xong được gập lại; bấm một hồi để xem.'
  );
  assert.strictEqual(
    ctxObj._uiSelectNext('timeline', {}, { n: 8 }).text,
    'Biên niên đã cập nhật tới chương 8. Không có việc gì cần làm.'
  );

  // === 5. QUY TẮC 12: chậm, bấm đúp, lỗi, rời màn, hoàn tác từ màn khác (CẢ 3 MÀN) ===
  const assertSlowDoubleLeave = async (opts) => {
    let resolveSlow = null;
    let hits = 0;
    customApiHandler = async (url, req) => {
      if (opts.match(url, req)) {
        hits++;
        return new Promise((res) => { resolveSlow = () => res(opts.response || { ok: true }); });
      }
      if (url in DATA.apis) return JSON.parse(JSON.stringify(DATA.apis[url]));
      return [];
    };
    const btn = opts.trigger();
    assert.ok(btn, `Không thấy nút thử ${opts.name}`);
    if (opts.doubleClick) btn.click();
    await flush();
    assert.strictEqual(hits, 1, `[${opts.name}] Bấm hai lần chỉ gửi 1 lần`);
    if (opts.leaveMidFlight) {
      loc.hash = '#/world/plot_units';
      appRoot.textContent = 'MÀN KHÁC';
      ctxObj._plotNotifyScreenChanged && ctxObj._plotNotifyScreenChanged('#/world/plot_units');
    }
    resolveSlow();
    await flush(); await flush(); await flush();
    if (opts.leaveMidFlight) {
      assert.strictEqual(loc.hash, '#/world/plot_units', `[${opts.name}] Rời màn khi chờ không kéo URL về`);
      assert.strictEqual(appRoot.textContent, 'MÀN KHÁC', `[${opts.name}] Rời màn khi chờ không vẽ đè màn khác`);
    }
    customApiHandler = null;
  };

  const assertErrorKeepsState = async (opts) => {
    customApiHandler = async (url, req) => {
      if (opts.match(url, req)) {
        const e = new Error('Lỗi mạng giả'); e.code = 'er_unknown'; e.resolved = true;
        if (!(req && req.silentError)) ctxObj.showToast('Lỗi mạng giả', { isError: true });
        throw e;
      }
      if (url in DATA.apis) return JSON.parse(JSON.stringify(DATA.apis[url]));
      return [];
    };
    opts.run();
    await flush(); await flush(); await flush();
    opts.check();
    customApiHandler = null;
  };

  // 5a. Mạch ngầm: lưu (Thêm mục), bỏ mục, lấy lại, xóa hẳn
  loc.hash = '#/world/foreshadows';
  await ctxObj.renderForeshadowsSubsection(appRoot, DATA.book);
  await assertSlowDoubleLeave({
    name: 'Mạch ngầm Thêm mục (rời màn)',
    match: (u, r) => r.method === 'POST' && u === `/api/books/${DATA.book.id}/foreshadows`,
    response: { id: 999, deleted: 0, status: 'open', label: 'Mới' },
    doubleClick: true, leaveMidFlight: true,
    trigger: () => {
      _clickText(appRoot, 'Thêm mục');
      const ci = dialog.querySelector('#mn-dlg-content');
      ci.value = 'Nội dung đang gõ'; ci.dispatchEvent({ type: 'input' });
      const sb = dialog.querySelectorAll('button').find(b => b.textContent.includes('Lưu mục'));
      sb.click(); return sb;
    },
  });
  loc.hash = '#/world/foreshadows';
  await ctxObj.renderForeshadowsSubsection(appRoot, DATA.book);
  await assertErrorKeepsState({
    name: 'Mạch ngầm Thêm mục (lỗi)',
    match: (u, r) => r.method === 'POST' && u === `/api/books/${DATA.book.id}/foreshadows`,
    run: () => {
      _clickText(appRoot, 'Thêm mục');
      const ci = dialog.querySelector('#mn-dlg-content');
      ci.value = 'Chữ phải còn nguyên'; ci.dispatchEvent({ type: 'input' });
      dialog.querySelectorAll('button').find(b => b.textContent.includes('Lưu mục')).click();
    },
    check: () => {
      assert.strictEqual(dialog.hidden, false, 'Mạch ngầm lỗi thì hộp thoại còn mở');
      assert.strictEqual(dialog.querySelector('#mn-dlg-content').value, 'Chữ phải còn nguyên', 'Mạch ngầm lỗi thì chữ đang gõ còn nguyên');
      vm.runInContext('_uiCloseDialog(false)', vmCtx);
    },
  });
  // Bỏ vào thùng rác Mạch ngầm (chậm + rời màn) & lỗi
  await ctxObj.renderForeshadowsSubsection(appRoot, DATA.book);
  await assertSlowDoubleLeave({
    name: 'Mạch ngầm Bỏ vào thùng rác',
    match: (u, r) => r.method === 'DELETE' && u.includes(`/foreshadows/${DATA.ids.fsDue10}`),
    doubleClick: false, leaveMidFlight: true,
    trigger: () => {
      const r10 = appRoot.querySelector(`#mn-${DATA.ids.fsDue10}`);
      if (!r10.classList.contains('is-open')) r10.querySelector('.srow-h').click();
      r10.querySelector('[aria-haspopup="menu"]').click();
      return _clickText(menu, 'Bỏ vào thùng rác');
    },
  });
  loc.hash = '#/world/foreshadows';
  await ctxObj.renderForeshadowsSubsection(appRoot, DATA.book);
  const mnG2 = appRoot.querySelectorAll('.srow').find(r => r.textContent.includes('Đã giải, đã bỏ, thùng rác'));
  if (!mnG2.classList.contains('is-open')) mnG2.querySelector('.srow-h').click();
  await assertSlowDoubleLeave({
    name: 'Mạch ngầm Lấy lại',
    match: (u, r) => r.method === 'POST' && u.includes(`/foreshadows/${DATA.ids.fsTrash}/undelete`),
    doubleClick: true, leaveMidFlight: true,
    trigger: () => { const b = _clickText(mnG2, 'Lấy lại'); return b; },
  });
  loc.hash = '#/world/foreshadows';
  await ctxObj.renderForeshadowsSubsection(appRoot, DATA.book);
  const mnG3 = appRoot.querySelectorAll('.srow').find(r => r.textContent.includes('Đã giải, đã bỏ, thùng rác'));
  if (!mnG3.classList.contains('is-open')) mnG3.querySelector('.srow-h').click();
  await assertErrorKeepsState({
    name: 'Mạch ngầm Xóa hẳn (lỗi)',
    match: (u, r) => r.method === 'POST' && u.includes(`/foreshadows/${DATA.ids.fsTrash}/purge`),
    run: () => {
      _clickText(mnG3, 'Xóa hẳn');
      _clickText(_activeConfirmDlg(), 'Xóa hẳn');
    },
    check: () => {
      assert.ok(toasts.length > 0, 'Mạch ngầm xóa hẳn lỗi phải báo toast');
    },
  });

  // 5b. Ai biết gì: lưu sự thật, lưu ai biết, thùng rác, lấy lại, xóa hẳn
  loc.hash = '#/world/story_facts';
  await ctxObj.renderStoryFactsSubsection(appRoot, DATA.book);
  await assertSlowDoubleLeave({
    name: 'Ai biết gì Thêm sự thật',
    match: (u, r) => r.method === 'POST' && u === `/api/books/${DATA.book.id}/story_facts`,
    response: { id: 998, deleted: 0, label: 'Mới' },
    doubleClick: true, leaveMidFlight: true,
    trigger: () => {
      _clickText(appRoot, 'Thêm sự thật');
      const l = dialog.querySelector('#ab-dlg-label'); l.value = 'Nhãn mới'; l.dispatchEvent({ type: 'input' });
      const c = dialog.querySelector('#ab-dlg-content'); c.value = 'Nội dung mới'; c.dispatchEvent({ type: 'input' });
      const sb = dialog.querySelectorAll('button').find(b => b.textContent.includes('Lưu'));
      sb.click(); return sb;
    },
  });
  loc.hash = '#/world/story_facts';
  await ctxObj.renderStoryFactsSubsection(appRoot, DATA.book);
  await assertErrorKeepsState({
    name: 'Ai biết gì Thêm sự thật (lỗi)',
    match: (u, r) => r.method === 'POST' && u === `/api/books/${DATA.book.id}/story_facts`,
    run: () => {
      _clickText(appRoot, 'Thêm sự thật');
      const l = dialog.querySelector('#ab-dlg-label'); l.value = 'Giữ lại nhãn'; l.dispatchEvent({ type: 'input' });
      const c = dialog.querySelector('#ab-dlg-content'); c.value = 'Giữ lại nội dung'; c.dispatchEvent({ type: 'input' });
      dialog.querySelectorAll('button').find(b => b.textContent.includes('Lưu')).click();
    },
    check: () => {
      assert.strictEqual(dialog.hidden, false, 'Ai biết gì lỗi thì hộp thoại còn mở');
      assert.strictEqual(dialog.querySelector('#ab-dlg-label').value, 'Giữ lại nhãn', 'Ai biết gì lỗi thì nhãn đang gõ còn nguyên');
      assert.strictEqual(dialog.querySelector('#ab-dlg-content').value, 'Giữ lại nội dung', 'Ai biết gì lỗi thì nội dung còn nguyên');
      vm.runInContext('_uiCloseDialog(false)', vmCtx);
    },
  });
  await ctxObj.renderStoryFactsSubsection(appRoot, DATA.book);
  const abLast = appRoot.querySelectorAll('.srow').find(r => r.textContent.includes('Ai cũng biết, chỉ tác giả giữ, thùng rác'));
  if (!abLast.classList.contains('is-open')) abLast.querySelector('.srow-h').click();
  await assertSlowDoubleLeave({
    name: 'Ai biết gì Lấy lại',
    match: (u, r) => r.method === 'POST' && u.includes(`/story_facts/${DATA.ids.sfTrash}/undelete`),
    doubleClick: true, leaveMidFlight: true,
    trigger: () => _clickText(abLast, 'Lấy lại'),
  });
  loc.hash = '#/world/story_facts';
  await ctxObj.renderStoryFactsSubsection(appRoot, DATA.book);
  const abLast2 = appRoot.querySelectorAll('.srow').find(r => r.textContent.includes('Ai cũng biết, chỉ tác giả giữ, thùng rác'));
  if (!abLast2.classList.contains('is-open')) abLast2.querySelector('.srow-h').click();
  await assertErrorKeepsState({
    name: 'Ai biết gì Xóa hẳn (lỗi)',
    match: (u, r) => r.method === 'POST' && u.includes(`/story_facts/${DATA.ids.sfTrash}/purge`),
    run: () => {
      _clickText(abLast2, 'Xóa hẳn');
      _clickText(_activeConfirmDlg(), 'Xóa hẳn');
    },
    check: () => {
      assert.ok(toasts.length > 0, 'Ai biết gì xóa hẳn lỗi phải báo toast');
    },
  });

  // 5c. Biên niên: lưu sự kiện, lưu mốc lịch, bỏ vào thùng rác, lấy lại, xóa hẳn
  loc.hash = '#/world/story_events';
  await ctxObj.renderStoryEventsSubsection(appRoot, DATA.book);
  await assertSlowDoubleLeave({
    name: 'Biên niên Thêm sự kiện',
    match: (u, r) => r.method === 'POST' && u === `/api/books/${DATA.book.id}/story_events`,
    response: { id: 997, deleted: 0, content: 'Sự kiện mới' },
    doubleClick: true, leaveMidFlight: true,
    trigger: () => {
      _clickText(appRoot, 'Thêm sự kiện');
      const ci = dialog.querySelector('#bn-dlg-content'); ci.value = 'Việc đang gõ'; ci.dispatchEvent({ type: 'input' });
      const di = dialog.querySelector('#bn-dlg-day'); if (di) { di.value = '5'; di.dispatchEvent({ type: 'input' }); }
      const sb = dialog.querySelectorAll('button').find(b => b.textContent.includes('Lưu sự kiện'));
      sb.click(); return sb;
    },
  });
  loc.hash = '#/world/story_events';
  await ctxObj.renderStoryEventsSubsection(appRoot, DATA.book);
  await assertErrorKeepsState({
    name: 'Biên niên Thêm sự kiện (lỗi)',
    match: (u, r) => r.method === 'POST' && u === `/api/books/${DATA.book.id}/story_events`,
    run: () => {
      _clickText(appRoot, 'Thêm sự kiện');
      const ci = dialog.querySelector('#bn-dlg-content'); ci.value = 'Giữ lại sự kiện'; ci.dispatchEvent({ type: 'input' });
      const di = dialog.querySelector('#bn-dlg-day'); if (di) { di.value = '5'; di.dispatchEvent({ type: 'input' }); }
      dialog.querySelectorAll('button').find(b => b.textContent.includes('Lưu sự kiện')).click();
    },
    check: () => {
      assert.strictEqual(dialog.hidden, false, 'Biên niên lỗi thì hộp thoại còn mở');
      assert.strictEqual(dialog.querySelector('#bn-dlg-content').value, 'Giữ lại sự kiện', 'Biên niên lỗi thì chữ đang gõ còn nguyên');
      vm.runInContext('_uiCloseDialog(false)', vmCtx);
    },
  });
  await ctxObj.renderStoryEventsSubsection(appRoot, DATA.book);
  const bnTrashG = appRoot.querySelectorAll('.srow').find(r => r.textContent.includes('Thùng rác'));
  assert.ok(bnTrashG, 'Biên niên phải có nhóm Thùng rác');
  if (!bnTrashG.classList.contains('is-open')) bnTrashG.querySelector('.srow-h').click();
  await assertSlowDoubleLeave({
    name: 'Biên niên Lấy lại',
    match: (u, r) => r.method === 'POST' && u.includes(`/story_events/${DATA.ids.seTrash}/undelete`),
    doubleClick: true, leaveMidFlight: true,
    trigger: () => _clickText(bnTrashG, 'Lấy lại'),
  });
  loc.hash = '#/world/story_events';
  await ctxObj.renderStoryEventsSubsection(appRoot, DATA.book);
  const bnTrashG2 = appRoot.querySelectorAll('.srow').find(r => r.textContent.includes('Thùng rác'));
  if (!bnTrashG2.classList.contains('is-open')) bnTrashG2.querySelector('.srow-h').click();
  await assertErrorKeepsState({
    name: 'Biên niên Xóa hẳn (lỗi)',
    match: (u, r) => r.method === 'POST' && u.includes(`/story_events/${DATA.ids.seTrash}/purge`),
    run: () => {
      _clickText(bnTrashG2, 'Xóa hẳn');
      _clickText(_activeConfirmDlg(), 'Xóa hẳn');
    },
    check: () => {
      assert.ok(toasts.length > 0, 'Biên niên xóa hẳn lỗi phải báo toast');
    },
  });

  // 5d. Bảng đủ các việc ghi còn lại của ba màn: mỗi việc chạy chậm + bấm hai lần + rời màn, rồi chạy lỗi
  const openRow = (row) => { if (!row.classList.contains('is-open')) row.querySelector('.srow-h').click(); return row; };
  const rowBy = (sel) => openRow(appRoot.querySelector(sel));
  const groupBy = (txt) => openRow(appRoot.querySelectorAll('.srow').find(r => r.querySelector('.srow-h').textContent.includes(txt)));
  const byMenu = (row, txt) => { row.querySelector('[aria-haspopup="menu"]').click(); return _clickText(menu, txt); };
  const typeIn = (sel, v) => { const el = doc.body.querySelector(sel); assert.ok(el, `Không thấy ô ${sel}`); el.value = v; el.dispatchEvent({ type: 'input' }); };
  const exact = (root, txt) => { const b = root.querySelectorAll('button').find(x => x.textContent.trim() === txt); assert.ok(b, `Không thấy nút "${txt}"`); b.click(); return b; };
  const confirmWith = (txt) => _clickText(_activeConfirmDlg(), txt);
  const I = DATA.ids;
  const MN = { hash: '#/world/foreshadows', render: (o) => ctxObj.renderForeshadowsSubsection(appRoot, DATA.book, { ...o }) };
  const AB = { hash: '#/world/story_facts', render: () => ctxObj.renderStoryFactsSubsection(appRoot, DATA.book) };
  const BN = { hash: '#/world/story_events', render: () => ctxObj.renderStoryEventsSubsection(appRoot, DATA.book) };
  const isReq = (method, tail) => (u, r) => r.method === method && u.endsWith(tail);
  const evRow = (id) => { for (const h of appRoot.querySelectorAll('.act-h')) if (h.getAttribute('aria-expanded') === 'false') h.click(); return appRoot.querySelector(`#ev-${id}`); };
  const evDo = (id, txt) => { const row = evRow(id), h = row.querySelector('.ev-h'); if (h.getAttribute('aria-expanded') === 'false') h.click(); return _clickText(row.querySelector('.ev-acts'), txt); };
  const touchId = DATA.apis[`/api/books/${DATA.book.id}/foreshadows?include_deleted=true`].find(f => f.id === I.fsDue9).touches[0].id;
  const markId = DATA.apis[`/api/books/${DATA.book.id}/calendar_marks`][0].id;
  const markBtn = (txt) => { const r = groupBy('Ngày truyện của các chương').querySelector('.bn-foot-row'); return _clickText(r, txt); };
  const newMark = (day, label) => { _clickText(groupBy('Ngày truyện của các chương'), 'Thêm mốc'); typeIn('#bn-mk-d', day); if (label) typeIn('#bn-mk-l', label); };
  const writes = [
    // [màn, tên, yêu cầu, thao tác trả về nút cuối, ô phải còn chữ khi lỗi và tên thứ chưa lưu được]
    [MN, 'Sửa mục', isReq('PUT', `/foreshadows/${I.fsDue9}`), () => { exact(rowBy(`#mn-${I.fsDue9}`), 'Sửa'); typeIn('#mn-dlg-content', 'Chữ đang sửa'); return _clickText(dialog, 'Lưu mục'); }, ['#mn-dlg-content', 'Chữ đang sửa', 'mục mạch ngầm']],
    [MN, 'Dời hạn', isReq('PUT', `/foreshadows/${I.fsDue9}`), () => { byMenu(rowBy(`#mn-${I.fsDue9}`), 'Dời hạn'); typeIn('#mn-due-input', '30'); return exact(dialog, 'Dời hạn'); }, ['#mn-due-input', '30', 'hạn giải']],
    [MN, 'Ghi lần chạm', isReq('POST', `/foreshadows/${I.fsDue9}/events`), () => { _clickText(rowBy(`#mn-${I.fsDue9}`), 'Ghi một lần chạm'); typeIn('#mn-tc-quote', 'cái túi vải'); return _clickText(dialog, 'Lưu lần chạm'); }, ['#mn-tc-quote', 'cái túi vải', 'lần chạm']],
    [MN, 'Xóa lần chạm', isReq('POST', `/foreshadow_events/${touchId}/purge`), () => { exact(rowBy(`#mn-${I.fsDue9}`).querySelector('.touch'), 'Xóa'); return confirmWith('Xóa'); }],
    [MN, 'Đánh dấu đã giải', isReq('PUT', `/foreshadows/${I.fsDue9}`), () => _clickText(rowBy(`#mn-${I.fsDue9}`), 'Đánh dấu đã giải')],
    [MN, 'Bỏ mục này', isReq('PUT', `/foreshadows/${I.fsDue9}`), () => byMenu(rowBy(`#mn-${I.fsDue9}`), 'Bỏ mục này')],
    [MN, 'Bỏ vào thùng rác', isReq('DELETE', `/foreshadows/${I.fsDue9}`), () => byMenu(rowBy(`#mn-${I.fsDue9}`), 'Bỏ vào thùng rác')],
    [MN, 'Lấy lại', isReq('POST', `/foreshadows/${I.fsTrash}/undelete`), () => _clickText(groupBy('Đã giải, đã bỏ, thùng rác'), 'Lấy lại')],
    [MN, 'Xóa hẳn', isReq('POST', `/foreshadows/${I.fsTrash}/purge`), () => { _clickText(groupBy('Đã giải, đã bỏ, thùng rác'), 'Xóa hẳn'); return confirmWith('Xóa hẳn'); }],
    [AB, 'Sửa sự thật', isReq('PUT', `/story_facts/${I.sfSecret}`), () => { _clickText(rowBy(`#ab-${I.sfSecret}`), 'Sửa sự thật'); typeIn('#ab-dlg-label', 'Tên đang sửa'); return _clickText(dialog, 'Lưu sự thật'); }, ['#ab-dlg-label', 'Tên đang sửa', 'sự thật']],
    [AB, 'Lưu ai biết', isReq('PUT', `/knowledge/${I.thanh}`), () => { exact(rowBy(`#ab-${I.sfSecret}`), 'Sửa'); typeIn('#kn-dlg-belief', 'Điều tin mới'); return exact(dialog, 'Lưu'); }, ['#kn-dlg-belief', 'Điều tin mới', 'mức biết']],
    [AB, 'Đặt về Chưa biết', isReq('DELETE', `/knowledge/${I.thanh}`), () => { exact(rowBy(`#ab-${I.sfSecret}`), 'Sửa'); return _clickText(dialog, 'Đặt về Chưa biết'); }, ['#kn-dlg-belief', 'Tưởng Hạnh đi buôn', 'mức biết']],
    [AB, 'Ai cũng biết', isReq('PUT', `/story_facts/${I.sfSecret}`), () => byMenu(rowBy(`#ab-${I.sfSecret}`), 'Đánh dấu ai cũng biết')],
    [AB, 'Bỏ vào thùng rác', isReq('DELETE', `/story_facts/${I.sfSecret}`), () => byMenu(rowBy(`#ab-${I.sfSecret}`), 'Bỏ vào thùng rác')],
    [AB, 'Lấy lại', isReq('POST', `/story_facts/${I.sfTrash}/undelete`), () => _clickText(groupBy('Ai cũng biết, chỉ tác giả giữ'), 'Lấy lại')],
    [AB, 'Xóa hẳn', isReq('POST', `/story_facts/${I.sfTrash}/purge`), () => { _clickText(groupBy('Ai cũng biết, chỉ tác giả giữ'), 'Xóa hẳn'); return confirmWith('Xóa hẳn'); }],
    [BN, 'Sửa sự kiện', isReq('PUT', `/story_events/${I.seAct1}`), () => { evDo(I.seAct1, 'Sửa'); typeIn('#bn-dlg-content', 'Việc đang sửa'); return _clickText(dialog, 'Lưu sự kiện'); }, ['#bn-dlg-content', 'Việc đang sửa', 'sự kiện']],
    [BN, 'Ghim', isReq('PUT', `/story_events/${I.sePre}`), () => evDo(I.sePre, 'im')],
    [BN, 'Đặt là quan trọng', isReq('PUT', `/story_events/${I.sePre}`), () => evDo(I.sePre, 'Đặt là quan trọng')],
    [BN, 'Bỏ vào thùng rác', isReq('DELETE', `/story_events/${I.sePre}`), () => evDo(I.sePre, 'Bỏ vào thùng rác')],
    [BN, 'Lấy lại', isReq('POST', `/story_events/${I.seTrash}/undelete`), () => _clickText(groupBy('Thùng rác'), 'Lấy lại')],
    [BN, 'Xóa hẳn', isReq('POST', `/story_events/${I.seTrash}/purge`), () => { _clickText(groupBy('Thùng rác'), 'Xóa hẳn'); return confirmWith('Xóa hẳn'); }],
    [BN, 'Thêm mốc', isReq('POST', '/calendar_marks'), () => { newMark('77', 'Mốc đang gõ'); return _clickText(dialog, 'Thêm mốc'); }, ['#bn-mk-l', 'Mốc đang gõ', 'mốc ngày']],
    [BN, 'Sửa mốc', isReq('PUT', `/calendar_marks/${markId}`), () => { markBtn('Sửa nhãn'); typeIn('#bn-mk-l', 'Nhãn đang sửa'); return _clickText(dialog, 'Lưu mốc'); }, ['#bn-mk-l', 'Nhãn đang sửa', 'mốc ngày']],
    [BN, 'Xóa mốc', (u, r) => r.method !== 'GET' && u.includes(`/calendar_marks/${markId}`), () => { markBtn('Xóa mốc'); return confirmWith('Xóa'); }],
  ];
  const cleanLayers = () => { vm.runInContext('_uiCloseMenu(); _uiCloseDialog(false)', vmCtx); };
  for (const [screen, name, match, trigger, keep] of writes) {
    loc.hash = screen.hash;
    await screen.render();
    await assertSlowDoubleLeave({ name, match, doubleClick: true, leaveMidFlight: true, trigger });
    cleanLayers();

    loc.hash = screen.hash;
    await screen.render();
    toasts.length = 0;
    await assertErrorKeepsState({
      name, match, run: trigger,
      check: () => {
        if (keep) assert.strictEqual(doc.body.querySelector(keep[0]).value, keep[1], `[${name}] Lỗi thì chữ còn nguyên`);
        if (keep) {
          assert.ok(doc.body.textContent.includes(`Chưa lưu được ${keep[2]}.`), `[${name}] Câu báo lỗi phải gọi đúng tên thứ chưa lưu`);
          assert.ok(doc.body.querySelectorAll('button').some(b => b.textContent.trim() === 'Lưu lại'), `[${name}] Câu báo lỗi phải có nút Lưu lại`);
        }
        assert.ok(toasts.some(t => t.opts.isError) || doc.body.querySelectorAll('.f-error, .msg, [role="alert"]').some(n => /lỗi|không lưu|chưa lưu/i.test(n.textContent)), `[${name}] Lỗi phải báo cho người dùng`);
        assert.ok(!toasts.some(t => !t.opts.isError), `[${name}] Lỗi thì không được báo đã xong`);
      },
    });
    if (keep) {
      // Bấm Lưu lại thì gửi lại đúng lệnh ấy một lần
      let resent = 0;
      customApiHandler = async (url, req) => {
        if (match(url, req)) resent++;
        return url in DATA.apis ? JSON.parse(JSON.stringify(DATA.apis[url])) : {};
      };
      doc.body.querySelectorAll('button').find(b => b.textContent.trim() === 'Lưu lại').click();
      await flush(); await flush();
      assert.strictEqual(resent, 1, `[${name}] Lưu lại phải gửi lại đúng một lần`);
      customApiHandler = null;
    }
    cleanLayers();
  }

  // Thêm sự kiện kèm ghim mà bước ghim lỗi: chỉ tạo một sự kiện, hộp đóng để không lưu trùng
  loc.hash = BN.hash;
  await BN.render();
  let created = 0;
  customApiHandler = async (url, req) => {
    if (req.method === 'POST' && url.endsWith('/story_events')) { created++; return { id: 996, deleted: 0 }; }
    if (req.method === 'PUT' && url.endsWith('/story_events/996')) { const e = new Error('Lỗi ghim giả'); e.resolved = true; throw e; }
    if (url in DATA.apis) return JSON.parse(JSON.stringify(DATA.apis[url]));
    return [];
  };
  _clickText(appRoot, 'Thêm sự kiện');
  typeIn('#bn-dlg-content', 'Việc có ghim');
  typeIn('#bn-dlg-day', '5');
  dialog.querySelectorAll('.ui-switch')[0].click();
  _clickText(dialog, 'Lưu sự kiện');
  await flush(); await flush(); await flush();
  assert.strictEqual(created, 1);
  assert.strictEqual(dialog.hidden, true, 'Đã tạo xong thì hộp phải đóng dù ghim lỗi');

  // Việc ngoài trang không tự chọn sẵn mục mạch ngầm; chưa chọn thì báo và không gửi
  _clickText(appRoot, 'Thêm sự kiện');
  typeIn('#bn-dlg-content', 'Việc ngoài trang');
  typeIn('#bn-dlg-day', '5');
  dialog.querySelectorAll('.ui-switch')[1].click();
  assert.strictEqual(dialog.querySelector('#bn-dlg-fs-link').value, '');
  _clickText(dialog, 'Lưu sự kiện');
  await flush();
  assert.strictEqual(created, 1, 'Chưa chọn mục mạch ngầm thì không gửi');
  assert.ok(dialog.textContent.includes('Việc ngoài trang cần gắn một mục mạch ngầm'));
  cleanLayers();
  customApiHandler = null;

  // 5e. Dòng Việc tiếp theo trên màn thật: chỉ bớt mục khỏi danh sách máy chủ trả, không vá trường
  const only = (suffix, pick) => {
    const apis = JSON.parse(JSON.stringify(DATA.apis));
    for (const k of Object.keys(apis)) if (k.startsWith(`/api/books/${DATA.book.id}/${suffix}`) && Array.isArray(apis[k])) apis[k] = apis[k].filter(pick);
    customApiHandler = async (url) => (url in apis ? JSON.parse(JSON.stringify(apis[url])) : []);
  };
  const nextText = async (screen) => { loc.hash = screen.hash; await screen.render(); return appRoot.textContent; };
  for (const [id, line] of [
    [I.fsOver, '"Dây neo đò" đã quá hạn giải (nên giải trước chương 8). Giải ở chương 9, hoặc dời hạn.'],
    [I.fsDue9, '"Hạn chín" sắp tới hạn ở chương 9 mà mới gieo 1 trong 3 lần, nên AI chưa được giải.'],
    [I.fsStale, '"Lâu chưa nhắc" đã 7 chương chưa nhắc. Bước Lập dàn ý sẽ được dặn đưa mục này lên trang ở chương 9.'],
    [I.fsOk11, 'Các mục đang ủ đúng luật. Không có việc gì cần làm.'],
    [-1, 'Chưa có mục mạch ngầm nào.'],
  ]) {
    only('foreshadows', f => f.id === id);
    const t = await nextText(MN);
    assert.ok(t.includes(line), `Việc tiếp theo Mạch ngầm phải có: ${line}\n--- thấy: ${t.slice(0, 400)}`);
  }
  only('story_facts', f => f.id === I.sfWatch);
  assert.ok(/Không có việc gì cần làm\.(?! \d)/.test(await nextText(AB)));
  only('story_facts', () => false);
  assert.ok((await nextText(AB)).includes('Chưa có sự thật nào được theo dõi.'));
  customApiHandler = null;
  assert.ok((await nextText(AB)).includes('Không có việc gì cần làm. 2 sự thật đang được giấu. Thành đang tin sai một điều.'));
  only('story_events', () => false);
  assert.ok((await nextText(BN)).includes('Biên niên còn trống.'));
  customApiHandler = null;

  // 5f. Từng trạng thái cột phải của bảng "Bạn đặt và trên trang"
  const baseFs = { weight: 'minor', kind: 'setup', touches: [{ chapter_number: 2, action: 'plant' }], earliest_chapter_number: 9, due_by_chapter_number: 12, after_plot_unit_id: null, remind_every: 4 };
  const checkTable = (fsPart, hPart) => ctxObj._mnBuildCheckTable(
    { ...baseFs, ...fsPart },
    { stale: false, last_touch_chapter_number: 7, rest_chapters: 1, ...hPart },
    8, 9, new Map([[50, { id: 50, act_number: 3, status: 'planned' }], [51, { id: 51, act_number: 2, status: 'open' }]]),
  ).textContent;
  assert.ok(checkTable({}, {}).includes('Đã tới lúc được giải'), 'Chương sắp viết bằng cổng thì đã được giải');
  assert.ok(checkTable({ earliest_chapter_number: 10 }, {}).includes('Chưa giải'));
  assert.ok(checkTable({ earliest_chapter_number: null, after_plot_unit_id: 50 }, {}).includes('Chưa giải'));
  assert.ok(checkTable({ earliest_chapter_number: null, after_plot_unit_id: 51 }, {}).includes('Đã tới lúc được giải'));
  assert.ok(checkTable({}, {}).includes('Còn 4 chương'));
  assert.ok(checkTable({ due_by_chapter_number: 8 }, {}).includes('Quá hạn 1 chương'));
  assert.ok(checkTable({}, {}).includes('Nhắc gần nhất ở chương 7'));
  assert.ok(checkTable({}, { stale: true, rest_chapters: 6 }).includes('Đã 6 chương chưa nhắc'));
  assert.ok(checkTable({ touches: [] }, { last_touch_chapter_number: 3 }).includes('Chưa lên trang lần nào'), 'Chưa có lần chạm thì không ghi chương nhắc');
  assert.ok(checkTable({ touches: [{ chapter_number: 2, action: 'drop' }] }, { last_touch_chapter_number: null }).includes('Chưa lên trang lần nào'), 'Chỉ có lần Bỏ thì không ghi "chương 0"');

  // 5g. Hoàn tác "Bỏ mục này" trả đúng trạng thái trước đó
  const evUrl = `/api/books/${DATA.book.id}/story_events?include_deleted=true`;
  const withApis = (change) => {
    const apis = JSON.parse(JSON.stringify(DATA.apis));
    change(apis);
    customApiHandler = async (url) => {
      if (apis[url] === 'loi') throw new Error('boom');
      return url in apis ? JSON.parse(JSON.stringify(apis[url])) : [];
    };
    return apis;
  };
  withApis((apis) => {
    for (const f of apis[`/api/books/${DATA.book.id}/foreshadows?include_deleted=true`]) if (f.id === I.fsOk11) f.status = 'partially';
  });
  loc.hash = MN.hash; await MN.render();
  const okRow = appRoot.querySelector(`#mn-${I.fsOk11}`);
  if (!okRow.classList.contains('is-open')) okRow.querySelector('.srow-h').click();
  okRow.querySelector('[aria-haspopup="menu"]').click();
  _clickText(menu, 'Bỏ mục này');
  await flush(); await flush();
  apiCalls.length = 0;
  await toasts[toasts.length - 1].opts.onAction();
  assert.strictEqual(JSON.stringify(apiCalls.find(c => c.method === 'PUT').body), '{"status":"partially"}');

  // 5h. Biên niên: plot_units lỗi vẫn chia đúng hồi, overview lỗi thì báo lỗi chứ không dồn nhầm nhóm
  const groupsOf = () => appRoot.querySelectorAll('[data-bn-group]').map(g => g.dataset.bnGroup).join();
  customApiHandler = null; loc.hash = BN.hash; await BN.render();
  const goodGroups = groupsOf();
  withApis((apis) => { apis[`/api/books/${DATA.book.id}/plot_units`] = 'loi'; });
  await BN.render();
  assert.strictEqual(groupsOf(), goodGroups);
  assert.ok(appRoot.textContent.includes('kế hoạch hồi'));
  withApis((apis) => { apis[`/api/books/${DATA.book.id}/overview`] = 'loi'; });
  await BN.render();
  assert.strictEqual(groupsOf(), '');
  assert.ok(appRoot.textContent.includes('biên niên'));

  // 5i. Bỏ sự kiện cuối cùng của người đang lọc thì bỏ lọc
  customApiHandler = null; await BN.render();
  const whoSel = appRoot.querySelector('#bn-who');
  const spyId = String(DATA.apis[evUrl].find(e => e.deleted === 0 && e.character_ids.length).character_ids[0]);
  whoSel.value = spyId; whoSel.dispatchEvent({ type: 'change' });
  const filteredRows = appRoot.querySelectorAll('.ev').length;
  const apisNoWho = withApis((apis) => {
    apis[evUrl] = apis[evUrl].filter(e => !e.character_ids.concat(e.hidden_witness_ids).map(String).includes(spyId));
  });
  await BN.render();
  assert.ok(filteredRows > 0 && apisNoWho[evUrl].some(e => e.deleted === 0));
  assert.strictEqual(vm.runInContext('_bnFilterChar', vmCtx), '', 'Phải tự bỏ lọc');

  // 5k. Không có hồi đang viết: mở nhóm có sự kiện mới nhất, kể cả khi sự kiện ấy không rõ ngày
  const closedBook = (withDay) => withApis((apis) => {
    const ov = apis[`/api/books/${DATA.book.id}/overview`];
    for (const a of ov.plot_units) a.status = 'closed';
    const [first, last] = ov.plot_units.filter(a => a.chapters.length);
    const base = apis[evUrl].find(e => e.deleted === 0);
    apis[evUrl] = [
      { ...base, id: 1, chapter_id: first.chapters[0].id, story_day: 900 },
      { ...base, id: 2, chapter_id: last.chapters[0].id, story_day: null, day_certainty: 'unknown', content_display: 'Không rõ ngày' },
      { ...base, id: 3, chapter_id: null, story_day: 5 },
    ];
    if (withDay) apis[evUrl].push({ ...base, id: 4, chapter_id: last.chapters[0].id, story_day: 3, content_display: 'Rõ ngày' });
  });
  vm.runInContext('_bnOpenGroups = new Map()', vmCtx);
  closedBook(false); await BN.render();
  const openKeys = appRoot.querySelectorAll('[data-bn-group]').filter(g => g.querySelector('.act-h').getAttribute('aria-expanded') === 'true').map(g => g.dataset.bnGroup);
  const lastAct = DATA.apis[`/api/books/${DATA.book.id}/overview`].plot_units.filter(a => a.chapters.length)[1];
  assert.deepStrictEqual(openKeys, [`act-${lastAct.id}`]);
  closedBook(true); await BN.render();
  const recent = appRoot.querySelector('.recent').textContent;
  assert.ok(recent.indexOf('Rõ ngày') >= 0 && recent.indexOf('Rõ ngày') < recent.indexOf('Không rõ ngày'), 'Cùng chương thì sự kiện rõ ngày đứng trước');

  // 5l. Mốc lịch: sửa rồi bấm Thôi thì đóng hộp, không gửi gì; mở Thêm mốc thì hai ô trống
  customApiHandler = null; await BN.render();
  markBtn('Sửa nhãn');
  const markVals = () => [doc.body.querySelector('#bn-mk-d').value, doc.body.querySelector('#bn-mk-l').value].join('|');
  assert.strictEqual(markVals(), '1|Ngày mở bến');
  apiCalls.length = 0;
  _clickText(dialog, 'Thôi'); await flush();
  assert.ok(dialog.hidden && apiCalls.length === 0);
  _clickText(groupBy('Ngày truyện của các chương'), 'Thêm mốc');
  assert.strictEqual(markVals(), '|');
  _clickText(dialog, 'Thôi'); await flush();

  // 5m. Sự thật mới thuộc nhóm gập thì nhóm và mục tự mở
  let made = null;
  customApiHandler = async (url, opts) => {
    const list = JSON.parse(JSON.stringify(DATA.apis[url] || []));
    if (opts.method === 'POST' && url.endsWith('/story_facts')) {
      made = { ...DATA.apis[`/api/books/${DATA.book.id}/story_facts?include_deleted=true`][0], ...opts.body, id: 990, deleted: 0, knowledge: [] };
      return made;
    }
    return made && url.includes('/story_facts?') ? list.concat(made) : list;
  };
  vm.runInContext('_sfRestExpanded = false', vmCtx);
  loc.hash = AB.hash; await AB.render();
  _clickText(appRoot, 'Thêm sự thật');
  typeIn('#ab-dlg-label', 'Điều cả làng biết'); typeIn('#ab-dlg-content', 'Bến cũ đã dời.');
  _clickText(dialog, 'Ai cũng biết');
  _clickText(dialog, 'Lưu sự thật');
  await flush(); await flush(); await flush();
  assert.strictEqual(made.common_knowledge, 1);
  assert.ok(appRoot.querySelector('#ab-990').classList.contains('is-open'), 'Sự thật mới phải mở sẵn trong nhóm gập');
  assert.ok(appRoot.querySelectorAll('.srow').find(r => r.textContent.includes('Ai cũng biết, chỉ tác giả giữ')).classList.contains('is-open'), 'Nhóm gập phải tự mở');

  // 5n. Mở Mạch ngầm từ hộp Thêm sự kiện: đã gõ chữ thì hỏi, chọn ở lại thì chữ còn nguyên
  withApis((apis) => {
    for (const k of Object.keys(apis)) if (/\/(foreshadows|story_facts)/.test(k)) apis[k] = [];
  });
  loc.hash = BN.hash; await BN.render();
  _clickText(appRoot, 'Thêm sự kiện');
  typeIn('#bn-dlg-content', 'Việc đang gõ dở');
  _clickText(dialog, 'Việc ngoài trang');
  const toLedger = dialog.querySelectorAll('button').find(b => b.textContent.includes('Mạch ngầm'));
  toLedger.click(); await flush();
  const askDlg = _activeConfirmDlg();
  assert.ok(askDlg !== dialog, 'Phải hỏi trước khi bỏ chữ');
  askDlg.querySelectorAll('button')[0].click(); await flush(); await flush();
  assert.strictEqual(loc.hash, BN.hash);
  assert.strictEqual(dialog.querySelector('#bn-dlg-content').value, 'Việc đang gõ dở');
  toLedger.click(); await flush();
  _activeConfirmDlg().querySelectorAll('button')[1].click(); await flush(); await flush();
  assert.strictEqual(loc.hash, '#/world/foreshadows');
  assert.strictEqual(dialog.hidden, true);
  customApiHandler = null;

  // 5o. Việc tiếp theo: xét mọi mục sắp tới hạn, đủ cả hai luật nuôi (lần gieo, số chương)
  const B = `/api/books/${DATA.book.id}`;
  const dueLine = async (h9, h10) => {
    withApis((apis) => {
      for (const k of [`${B}/foreshadows`, `${B}/foreshadows?include_deleted=true`]) {
        apis[k] = apis[k].filter(f => f.id === I.fsDue9 || (h10 && f.id === I.fsDue10));
      }
      const health = apis[`${B}/foreshadow_health`];
      Object.assign(health.items.find(h => h.foreshadow_id === I.fsDue9), h9);
      if (h10) Object.assign(health.items.find(h => h.foreshadow_id === I.fsDue10), h10);
    });
    vm.runInContext('_mnExpandedIds.clear()', vmCtx);
    return nextText(MN);
  };
  const fed = { plants: 3, min_plants: 3, chapters_since_first_plant: 8, min_chapters: 8 };
  const unfed = { ...fed, chapters_since_first_plant: 7 };
  const unplanted = { plants: 0, min_plants: 1, chapters_since_first_plant: null, min_chapters: 2 };
  const unfedLine = `"Hạn chín" nên giải trước chương 9, nhưng mới gieo được 7 chương, chưa đủ 8 chương như đã đặt nên AI chưa được giải. Dời hạn giải, hoặc giảm số ở ô "Nuôi ít nhất mấy chương".`;
  const openedByNext = (id) => { _clickText(appRoot, 'Mở mục này'); return appRoot.querySelector(`#mn-${id}`).classList.contains('is-open'); };
  for (const [h9, h10, line, opened] of [
    [unfed, unplanted, '"Hạn mười" sắp tới hạn ở chương 10 mà mới gieo 0 trong 1 lần, nên AI chưa được giải. Gieo thêm ở chương 9, hoặc dời hạn.', I.fsDue10],
    [unfed, null, unfedLine, I.fsDue9],
    [{ ...fed, plants: 0, min_plants: 0, chapters_since_first_plant: null, min_chapters: 0 }, null, '"Hạn chín" sắp tới hạn ở chương 9 mà mới gieo 0 trong 1 lần, nên AI chưa được giải.', I.fsDue9],
    [fed, { ...fed }, '"Hạn chín" sắp tới hạn ở chương 9. Xem lời giải dự kiến trước khi lập dàn ý chương 9.', I.fsDue9],
  ]) {
    const t = await dueLine(h9, h10);
    assert.ok(t.includes(line), `Việc tiếp theo phải có: ${line}\n--- thấy: ${t.slice(0, 400)}`);
    assert.ok(openedByNext(opened), `Nút phải mở đúng mục ${opened}`);
  }

  // 5p. Đang gõ mốc mới mà bấm Thôi: hỏi trước, Ở lại thì chữ còn nguyên
  customApiHandler = null; loc.hash = BN.hash; await BN.render();
  const leaveAsk = () => { const cd = doc.getElementById('ui-confirm-dialog'); return Boolean(cd && !cd.hidden); };
  newMark('20', 'Mốc gõ dở');
  _clickText(dialog, 'Thôi'); await flush();
  assert.ok(leaveAsk(), 'Đang gõ mốc mới thì phải hỏi');
  confirmWith('Ở lại'); await flush(); await flush();
  assert.strictEqual(markVals(), '20|Mốc gõ dở');
  _clickText(dialog, 'Thôi'); await flush();
  confirmWith('Bỏ và đi tiếp'); await flush(); await flush();
  assert.ok(dialog.hidden);
  markBtn('Sửa nhãn'); await flush();
  assert.strictEqual(leaveAsk(), false, 'Không có chữ chưa lưu thì không hỏi');
  assert.strictEqual(markVals(), '1|Ngày mở bến');
  _clickText(dialog, 'Thôi'); await flush();

  // 5q. Ranh giới của bảng luật, nhóm, bộ lọc và số đếm
  // Hạn còn 2 chương thì "sắp tới", còn 3 chương thì chưa
  const dueShape = (due) => ctxObj._mnBuildCheckTable(
    { ...baseFs, earliest_chapter_number: null, due_by_chapter_number: due }, { stale: false, last_touch_chapter_number: 7, rest_chapters: 1 }, 8, 9, new Map(),
  );
  assert.ok(dueShape(10).querySelector('.st-soon'), 'Còn 2 chương phải là st-soon');
  assert.ok(!dueShape(11).querySelector('.st-soon'), 'Còn 3 chương không phải st-soon');

  // Ngày 0 là trước khi mở truyện, ngày 1 là việc không gắn chương
  withApis((apis) => { const base = apis[evUrl].find(e => e.id === I.seNoCh); apis[evUrl].push({ ...base, id: 9000, story_day: 0 }, { ...base, id: 9001, story_day: 1 }); });
  await BN.render();
  const groupOf = (id) => evRow(id).closest('[data-bn-group]').dataset.bnGroup;
  assert.strictEqual(groupOf(9000), groupOf(I.sePre));
  assert.strictEqual(groupOf(9001), groupOf(I.seNoCh));
  assert.notStrictEqual(groupOf(9000), groupOf(9001));

  // Thẻ Ranh giới: cổng bằng đúng chương sắp viết (9) thì không kê, 10 thì kê
  const gateShown = async (n) => {
    withApis((apis) => { for (const k of Object.keys(apis)) if (k.startsWith(`${B}/foreshadows`)) for (const f of apis[k]) { f.after_plot_unit_id = null; f.earliest_chapter_number = f.id === I.fsDue9 ? n : null; } });
    return (await nextText(BN)).includes('Chưa giải "Hạn chín"');
  };
  assert.deepStrictEqual([await gateShown(9), await gateShown(10)], [false, true]);

  // Đang lọc mà bấm nhóm thì không đổi trạng thái mở đã nhớ
  customApiHandler = null; vm.runInContext('_bnOpenGroups = new Map()', vmCtx); await BN.render();
  const openState = () => appRoot.querySelectorAll('[data-bn-group]').map(g => `${g.dataset.bnGroup}:${g.querySelector('.act-h').getAttribute('aria-expanded')}`).join();
  const stateBefore = openState();
  appRoot.querySelector('[data-bn-filter="hi"]').click();
  for (const h of appRoot.querySelectorAll('.act-h')) h.click();
  appRoot.querySelector('[data-bn-filter="all"]').click();
  assert.strictEqual(openState(), stateBefore);

  // Lọc nhân vật khớp cả người chỉ biết lén
  const luaSel = appRoot.querySelector('#bn-who');
  luaSel.value = String(I.lua); luaSel.dispatchEvent({ type: 'change' });
  assert.ok(evRow(I.seAct1), 'Bà Lụa chỉ biết lén vẫn phải khớp');
  assert.ok(!evRow(I.seAct2), 'Sự kiện không có Bà Lụa thì không hiện');
  const luaSel2 = appRoot.querySelector('#bn-who');
  luaSel2.value = ''; luaSel2.dispatchEvent({ type: 'change' });

  // Sự thật chỉ bật "Chỉ tác giả thấy" nằm ở nhóm cuối; một người tin sai hai điều chỉ đếm một lần
  const factsUrl = `${B}/story_facts?include_deleted=true`;
  withApis((apis) => { Object.assign(apis[factsUrl].find(f => f.id === I.sfWatch), { author_only: 1, common_knowledge: 0 }); });
  loc.hash = AB.hash; await AB.render();
  const restGroup = groupBy('Ai cũng biết, chỉ tác giả giữ');
  assert.ok(restGroup.contains(appRoot.querySelector(`#ab-${I.sfWatch}`)), 'Phải nằm ở nhóm cuối');
  withApis((apis) => {
    const src = apis[factsUrl].find(f => f.id === I.sfSecret).knowledge.find(k => k.status === 'believes_false');
    apis[factsUrl].find(f => f.id === I.sfWatch).knowledge = [{ ...src, id: 9100, story_fact_id: I.sfWatch }];
  });
  assert.ok((await nextText(AB)).includes('Thành đang tin sai một điều.'));

  // Gieo nhiều hơn giải: chênh 3 thì có nhãn, chênh 2 thì không
  const imbalance = async (planted) => {
    withApis((apis) => { for (const r of apis[`${B}/foreshadow_health`].act_balance) { r.planted = planted; r.resolved = 1; } });
    return (await nextText(MN)).includes('Gieo nhiều hơn giải');
  };
  assert.deepStrictEqual([await imbalance(3), await imbalance(4)], [false, true]);

  // Chín lần chạm: hiện 8 và nút Xem thêm (1)
  withApis((apis) => {
    const f = apis[`${B}/foreshadows?include_deleted=true`].find(x => x.id === I.fsDue9);
    f.touches = Array.from({ length: 9 }, (_, i) => ({ ...f.touches[0], id: 9200 + i }));
  });
  vm.runInContext('_mnExpandedTouchMoreIds.clear()', vmCtx);
  loc.hash = MN.hash; await MN.render();
  assert.ok(rowBy(`#mn-${I.fsDue9}`).textContent.includes('Xem thêm (1)'));
  customApiHandler = null;

  // 5.0 (8b.9a): Mạch ngầm — mục sắp tới hạn đầu đủ luật nuôi, mục sau đủ lần gieo nhưng thiếu số chương -> hiện due_unfed của mục sau
  withApis((apis) => {
    const fsArr = apis[`${B}/foreshadows?include_deleted=true`];
    const fsAct = fsArr.filter(x => x.deleted === 0 && x.status === 'open');
    const dueCh = 9;
    apis[`${B}/foreshadows`] = [
      { ...fsAct[0], id: 9301, label: 'Mục đủ nuôi', content: 'Mục đủ nuôi', weight: 'major', due_by_chapter_number: dueCh, status: 'open', deleted: 0, touches: [] },
      { ...fsAct[0], id: 9302, label: 'Mục thiếu chương', content: 'Mục thiếu chương', weight: 'major', due_by_chapter_number: dueCh, status: 'open', deleted: 0, touches: [] },
    ];
    apis[`${B}/foreshadows?include_deleted=true`] = apis[`${B}/foreshadows`];
    const origHealth = apis[`${B}/foreshadow_health`];
    const baseItem = origHealth.items[0];
    apis[`${B}/foreshadow_health`] = {
      ...origHealth,
      items: [
        { ...baseItem, foreshadow_id: 9301, due_by_chapter_number: dueCh, plants: 3, min_plants: 3, chapters_since_first_plant: 10, min_chapters: 8, due_soon: true, overdue: false, stale: false },
        { ...baseItem, foreshadow_id: 9302, due_by_chapter_number: dueCh, plants: 3, min_plants: 3, chapters_since_first_plant: 3, min_chapters: 8, due_soon: true, overdue: false, stale: false },
      ],
    };
  });
  loc.hash = MN.hash; await MN.render();
  const nextMnBar = appRoot.querySelector('.next');
  assert.strictEqual(nextMnBar.dataset.ruleId, 'due_unfed', `Phải chọn due_unfed, thực tế: ${nextMnBar.dataset.ruleId}`);
  assert.ok(nextMnBar.textContent.includes('Mục thiếu chương'), `due_unfed phải nêu mục thứ hai, thực tế: ${nextMnBar.textContent}`);
  customApiHandler = null;

  // 5.0 (8b.9a): Biên niên — chỉ gõ ô ngày của mốc mới rồi bấm Thôi -> vẫn hỏi bỏ thay đổi chưa lưu
  loc.hash = BN.hash; await BN.render();
  newMark('25');
  _clickText(dialog, 'Thôi'); await flush();
  assert.ok(leaveAsk(), 'Chỉ gõ ô ngày của mốc mới rồi bấm Thôi vẫn phải hỏi');
  confirmWith('Bỏ và đi tiếp'); await flush(); await flush();

  // 5.0 (8b.9a): Biên niên — đang lưu mốc mới thì hộp khóa, bấm Thôi không đóng; lưu xong thêm mốc nữa vẫn là POST
  loc.hash = BN.hash; await BN.render();
  let resolvePostMark = null;
  let postMarkCount = 0;
  let putMarkCount = 0;
  const markListRef = JSON.parse(JSON.stringify(DATA.apis[`${B}/calendar_marks`]));
  customApiHandler = async (url, req) => {
    if (req.method === 'POST' && url.endsWith('/calendar_marks')) {
      postMarkCount++;
      const body = req.body || {};
      await new Promise((r) => { resolvePostMark = r; });
      const created = { id: 9901, story_day: body.story_day, label: body.label };
      markListRef.push(created);
      return created;
    }
    if (req.method === 'PUT' && url.includes('/calendar_marks/')) {
      putMarkCount++;
      return { ok: true };
    }
    if (url === `${B}/calendar_marks`) return JSON.parse(JSON.stringify(markListRef));
    return url in DATA.apis ? JSON.parse(JSON.stringify(DATA.apis[url])) : {};
  };
  newMark('20', 'Mốc hai mươi');
  _clickText(dialog, 'Thêm mốc');
  await flush();
  assert.strictEqual(postMarkCount, 1, 'Phải bắt đầu gửi POST thêm mốc');
  assert.strictEqual(typeof resolvePostMark, 'function', 'POST thêm mốc phải đang chờ phản hồi');
  _clickText(dialog, 'Thôi'); await flush();
  assert.ok(!dialog.hidden && !leaveAsk(), 'Đang gửi thì hộp chưa đóng');
  const doneFirst = resolvePostMark;
  resolvePostMark = null;
  doneFirst();
  await flush(); await flush(); await flush();
  assert.ok(dialog.hidden, 'Gửi xong thì hộp đóng');
  newMark('30', 'Mốc ba mươi');
  _clickText(dialog, 'Thêm mốc');
  await flush();
  if (resolvePostMark) { const doneSecond = resolvePostMark; resolvePostMark = null; doneSecond(); }
  await flush(); await flush();
  assert.strictEqual(putMarkCount, 0, 'Không được ghi đè mốc cũ bằng PUT');
  assert.strictEqual(postMarkCount, 2, 'Phải gửi POST thêm mốc ngày 30 mới');
  customApiHandler = null;
})().catch((err) => { console.error(err); process.exit(1); });
"""


def test_ui_plot_8b8c_screens_and_rules(tmp_path: Path) -> None:
    """Chạy kiểm thử X2 cho cả 3 màn Mạch ngầm, Ai biết gì, Biên niên."""
    data, client, db_path = _build_full_fixture(tmp_path)
    _run_node(_NODE_HARNESS, data, tmp_path)
    # Kiểm phía DB: PUT chỉ đổi importance không làm mất mã C-<id> gốc trong content
    se_id = data["ids"]["seAct1"]
    conn = storage.open_database(db_path)
    try:
        before_content = conn.execute("SELECT content FROM story_event WHERE id = ?", (se_id,)).fetchone()[0]
    finally:
        conn.close()
    assert f"C-{data['ids']['thanh']}" in before_content
    res = client.put(f"/api/story_events/{se_id}", json={"importance": 1})
    assert res.status_code == 200
    conn = storage.open_database(db_path)
    try:
        after_content = conn.execute("SELECT content FROM story_event WHERE id = ?", (se_id,)).fetchone()[0]
    finally:
        conn.close()
    assert after_content == before_content
