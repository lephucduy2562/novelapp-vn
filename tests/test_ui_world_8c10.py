"""Kiểm thử 8c.10 phần 1: khung thẻ Thế giới, hồ sơ bối cảnh và điều luôn đúng.

Dùng lại DOM giả của test_ui_world_8b8a.
Gói gửi trong world_setting_payloads_8c10.json được ghi từ mã ở 8af0e3c, trước khi sửa phần này.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

from tests import test_ui_world_8b8a as base

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PAYLOADS = Path(__file__).with_name("world_setting_payloads_8c10.json")

_PROFILE = {
    "cultural_sphere": "east_asian_sinosphere", "temporal_era": "early_modern_transitional", "world_rule_mode": "martial_arts",
    "story_elements": ["rebirth"], "narrative_pov": "third_limited", "pov_character_id": 5, "calendar_kind": "solar",
    "calendar_start_date": "1971-08-03", "custom_year_start": 3, "custom_year_template": "năm Thiên Bảo thứ {n}",
}

_SETUP = r"""
// Như trình duyệt: nút đã gỡ khỏi trang thì không còn cha, nên con trỏ ở đó coi như đã rơi.
const replaceOld = FakeElement.prototype.replaceChildren;
FakeElement.prototype.replaceChildren = function (...nodes) { for (const n of this.childNodes) n.parentNode = null; replaceOld.apply(this, nodes); };
(async () => {
  const failures = [], clone = x => JSON.parse(JSON.stringify(x));
  let facts, profile, writes, writeReply, failGet, characters, nextId, wentTo, guard;
  const settle = async () => { for (let i = 0; i < 12; i++) await new Promise(r => setImmediate(r)); };
  const makeFacts = n => Array.from({ length: n }, (_, i) => ({ id: 100 + i, position: i + 1, content: `Điều ${i + 1}`, author_only: 0, deleted: 0 }));
  const live = () => facts.filter(f => !f.deleted);
  const number = () => live().sort((a, b) => a.position - b.position).forEach((f, i) => { f.position = i + 1; });
  // Máy chủ giả giữ trạng thái như máy chủ thật: thứ tự liền nhau, lấy lại thì về cuối
  const serve = (url, method, body) => {
    if (url.endsWith('/setting_profile')) { profile = { ...profile, ...body }; return clone(profile); }
    if (url.endsWith('/fixed_facts')) { const f = { id: nextId++, position: live().length + 1, deleted: 0, ...body }; facts.push(f); return clone(f); }
    const f = facts.find(x => url.includes(`/fixed_facts/${x.id}`));
    if (url.endsWith('/purge')) facts = facts.filter(x => x !== f);
    else if (url.endsWith('/undelete')) { f.position = live().length + 1; f.deleted = 0; }
    else if (method === 'DELETE') { f.deleted = 1; f.deleted_at = '2026-12-20T10:00:00Z'; }
    else if (body.position) { const o = live().find(x => x.position === body.position); [f.position, o.position] = [o.position, f.position]; }
    else Object.assign(f, body);
    number(); facts.sort((a, b) => a.position - b.position); return clone(f || {});
  };
  apiMockHandler = async (url, opts) => {
    const method = opts.method || 'GET';
    if (method !== 'GET') {
      writes.push(clone({ url, method, body: opts.body ?? null })); await writeReply(url, method);
      return serve(url, method, opts.body);
    }
    if (failGet && url.includes(failGet)) throw new Error('Tải hỏng');
    if (url === '/api/books') return [{ id: 1, title: 'Sách thử', deleted: 0 }];
    if (url.includes('/setting_profile')) return clone(profile);
    if (url.includes('/fixed_facts')) return clone(facts);
    if (url.includes('/characters')) return clone(characters);
    return [];
  };
  ctxObj.navigateTo = h => { wentTo = h; };
  const realGuard = ctxObj.setBeforeLeaveGuard;
  ctxObj.setBeforeLeaveGuard = fn => { guard = fn; realGuard(fn); };
  let answer = true, asked = [];
  ctxObj._uiConfirm = async o => { asked.push(clone([o.title, o.body])); return answer; };
  const reset = () => {
    facts = makeFacts(3); profile = clone(DATA.profile); writes = []; writeReply = () => {}; failGet = ''; nextId = 900; wentTo = ''; answer = true; asked = [];
    characters = [{ id: 5, name: 'Hạnh', deleted: 0 }, { id: 6, name: 'Thành', deleted: 0 }, { id: 7, name: 'Lụa', deleted: 1 }];
    toasts.length = 0; vm.runInContext('_uiCloseMenu(); _fixedFactTrashExpanded = false', vmCtx); doc.activeElement = null;
  };
  const render = async (tab = 'setting_profile') => { await ctxObj.renderWorldScreen(appRoot, tab); await settle(); };
  const check = async (name, run) => { try { reset(); await run(); } catch (e) { failures.push(name + ' ' + (e && e.stack || e)); } };
  const find = (sel, root = appRoot) => { const el = root.querySelector(sel); assert.ok(el, 'Không thấy ' + sel); return el; };
  const press = async sel => { const b = typeof sel === 'string' ? find(sel) : sel; b.focus(); b.click(); await settle(); };
  const button = (text, root = appRoot) => { const b = root.querySelectorAll('button').find(x => x.textContent.trim() === text); assert.ok(b, 'Không thấy nút ' + text); return b; };
  const type = (sel, v) => { const el = find(sel); el.focus(); el.value = v; el.dispatchEvent({ type: 'input' }); };
  const choose = (sel, v) => { const el = find(sel); el.value = v; el.dispatchEvent({ type: 'change' }); };
  const pick = (id, on = true) => { const el = find('#pf-' + id); el.checked = on; el.dispatchEvent({ type: 'change' }); };
  const act = a => press(`button[data-act="${a}"]`);
  const viaMenu = async (id, text) => {
    await press(`button[data-fact-id="${id}"]`);
    await press(doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.trim().startsWith(text)));
  };
  const said = () => toasts.at(-1)?.msg;
  const has = text => appRoot.textContent.includes(text);
"""

# Chạy được cả trên mã cũ lẫn mã mới: chỉ dùng mã ô, mã nút và menu có ở cả hai bản.
_PAYLOAD_CASES = r"""
  const recorded = {};
  const scenario = (name, run) => check('gói ' + name, async () => {
    await run(); recorded[name] = clone(writes);
    if (DATA.payloads) assert.deepStrictEqual(recorded[name], DATA.payloads[name], name);
  });
  const editProfile = async () => { await render(); await act('pf-edit'); };
  await scenario('profile_untouched', async () => { await editProfile(); await act('pf-save'); });
  await scenario('profile_empty', async () => { profile = { narrative_pov: null, calendar_kind: null }; await editProfile(); await act('pf-save'); });
  await scenario('profile_vn_drops_era', async () => { await editProfile(); pick('cultural_sphere-vn_indigenous'); await act('pf-save'); });
  await scenario('profile_all', async () => {
    await editProfile(); pick('cultural_sphere-vn_indigenous'); pick('temporal_era-pre_modern'); pick('world_rule_mode-ghost_occult'); pick('story_elements-system'); pick('story_elements-rebirth', false);
    choose('#pf-pov', 'first_person'); choose('#pf-narr', '6'); type('#pf-day', ' 29/2/2024 '); type('#pf-year', ' -5 '); type('#pf-year-t', ' đời thứ {n} '); await act('pf-save');
  });
  await scenario('profile_no_elements', async () => { await editProfile(); pick('story_elements-none'); await act('pf-save'); });
  await scenario('profile_second_person', async () => { await editProfile(); choose('#pf-pov', 'second_person'); await act('pf-save'); });
  await scenario('profile_no_calendar', async () => { await editProfile(); choose('#pf-cal', 'none'); await act('pf-save'); });
  await scenario('profile_no_custom_year', async () => { await editProfile(); type('#pf-year', ''); type('#pf-year-t', ''); choose('#pf-narr', ''); await act('pf-save'); });
  await scenario('profile_bad', async () => {
    await editProfile();
    for (const [day, year, tpl] of [['', '', ''], ['31/2/2020', '', ''], ['1/1/2020', '3', ''], ['1/1/2020', '', 'năm {n}'], ['1/1/2020', '1.5', 'năm {n}'], ['1/1/2020', '3', 'năm'], ['1/1/2020', '3', '{n}{n}'], ['1/1/2020', '3', '{n}' + 'x'.repeat(58)]]) {
      type('#pf-day', day); type('#pf-year', year); type('#pf-year-t', tpl); await act('pf-save');
    }
  });
  await scenario('fact_add', async () => { await render(); type('#cn-add', '  Câu <b>mới</b> '); await act('cn-add'); });
  await scenario('fact_add_bad', async () => { await render(); await act('cn-add'); type('#cn-add', 'x'.repeat(501)); await act('cn-add'); });
  await scenario('fact_edit', async () => { await render(); await viaMenu(101, 'Sửa'); type('#cn-e', ' Một\nHai '); await act('cn-save'); });
  await scenario('fact_secret', async () => { await render(); await viaMenu(101, 'Sửa'); await press('.canon .ui-switch'); await act('cn-save'); });
  await scenario('fact_unsecret', async () => { facts[0].author_only = 1; await render(); await viaMenu(100, 'Sửa'); await press('.canon .ui-switch'); await act('cn-save'); });
  await scenario('fact_edit_bad', async () => { await render(); await viaMenu(101, 'Sửa'); type('#cn-e', '  '); await act('cn-save'); type('#cn-e', 'x'.repeat(501)); await act('cn-save'); });
  await scenario('fact_move', async () => { await render(); await viaMenu(101, 'Đưa lên'); await viaMenu(101, 'Đưa xuống'); await viaMenu(100, 'Đưa lên'); await viaMenu(102, 'Đưa xuống'); });
  await scenario('fact_trash_undo', async () => { await render(); await viaMenu(101, 'Bỏ vào'); await toasts.at(-1).opts.onUndo(); });
  await scenario('fact_restore', async () => { facts[1].deleted = 1; await render(); await act('cn-trash'); await press(button('Lấy lại')); });
  await scenario('fact_purge', async () => { facts[1].deleted = 1; await render(); await act('cn-trash'); answer = false; await press(button('Xóa hẳn…')); answer = true; await press(button('Xóa hẳn…')); });
"""

_CHECKS = r"""
  const recorded = {};
  const fail500 = () => { const e = new Error('Hỏng'); e.status = 500; throw e; };
  const editing = () => appRoot.querySelector('#cn-e');
  const nextText = () => find('.w-next-slot').textContent;
  let release; const hold = () => { writeReply = () => new Promise(r => { release = r; }); };

  await check('ba thẻ chung một khung, nút thêm ở cuối hàng thẻ', async () => {
    for (const [tab, label] of [['setting_profile', 'Bối cảnh'], ['lore_entries', 'Sổ thiết lập'], ['edit_history', 'Lịch sử sửa']]) {
      await render(tab); const tabs = find('.pl-bar').querySelectorAll('.tab');
      assert.deepStrictEqual(tabs.map(t => t.textContent), ['Bối cảnh', 'Sổ thiết lập', 'Lịch sử sửa']);
      assert.deepStrictEqual(tabs.filter(t => t.getAttribute('aria-current') === 'page').map(t => t.textContent), [label]);
      assert.strictEqual(find('.pl-bar-acts').textContent.includes('Thêm mục'), tab === 'lore_entries');
      for (const t of tabs.filter(t => t.textContent !== label)) { wentTo = ''; await press(t); assert.strictEqual(wentTo, '#/world/' + t.dataset.worldTab); }
    }
  });

  await check('hồ sơ đọc như bảng, bấm Sửa mới có ô', async () => {
    await render(); const names = appRoot.querySelectorAll('dt').map(d => d.textContent.slice(0, -1));
    assert.deepStrictEqual(names, ['Con người và nếp sống', 'Thời', 'Sức mạnh khác thường', 'Điều đặc biệt', 'Ngôi kể', 'Người kể', 'Lịch', 'Ngày mở đầu', 'Năm tự đặt', 'Cách ghi năm']);
    assert.strictEqual(appRoot.querySelectorAll('dt').filter(d => d.querySelector('.i-btn')).length, 10);
    assert.ok(!appRoot.querySelector('#pf-pov')); await act('pf-edit');
    for (const id of ['pov', 'narr', 'cal', 'day', 'year', 'year-t', 'cultural_sphere', 'temporal_era', 'world_rule_mode', 'story_elements']) find('#pf-' + id);
    assert.ok(!appRoot.querySelector('#pf-edit') && nextText().includes('Bạn đang sửa hồ sơ bối cảnh')); assert.strictEqual(doc.activeElement.id, 'pf-cultural_sphere');
    await act('pf-cancel'); assert.strictEqual(doc.activeElement.id, 'pf-edit');
  });

  await check('người kể ở thùng rác, ngôi thứ hai, không lịch', async () => {
    profile.pov_character_id = 7; await render(); assert.ok(has('Lụa (đang ở thùng rác)') && nextText().includes('chưa có người kể'));
    Object.assign(profile, { narrative_pov: 'second_person', calendar_kind: 'none' }); await render();
    assert.ok(has('Ngôi thứ hai không dùng người kể.') && !has('Ngày mở đầu') && !has('Cách ghi năm')); assert.ok(nextText().includes('Bối cảnh đã đủ'));
  });

  await check('Việc tiếp theo mở đúng câu, đúng ô', async () => {
    profile.temporal_era = null; await render(); assert.ok(nextText().includes('còn chưa chọn: Thời.')); await press(button('Sửa hồ sơ'));
    assert.strictEqual(find('#pf-temporal_era').getAttribute('aria-expanded'), 'true'); assert.strictEqual(doc.activeElement.id, 'pf-temporal_era');
    reset(); facts = []; await render(); assert.ok(has('Ghi những điều AI không được viết trái')); await press(button('Thêm điều đầu tiên')); assert.strictEqual(doc.activeElement.id, 'cn-add');
    reset(); facts = makeFacts(13); facts[0].author_only = 1; facts[0].content = 'x'.repeat(400); await render();
    assert.ok(has('Danh sách có 13 điều.') && has('13 điều · khoảng 76 ký tự'), find('.w-sec-count').textContent); await press(button('Mở Sổ thiết lập', find('.w-next-slot'))); assert.strictEqual(wentTo, '#/world/lore_entries');
  });

  await check('hồ sơ: lỗi 500 giữ chữ, bấm hai lần ghi một lần', async () => {
    await render(); await act('pf-edit'); type('#pf-day', '4/8/1971'); writeReply = fail500; await act('pf-save');
    assert.strictEqual(find('#pf-day').value, '4/8/1971'); assert.ok(find('.msg.err') && !find('[data-act="pf-save"]').disabled); assert.strictEqual(guard && await (async () => { answer = false; return guard(); })(), false);
    hold(); const b = find('[data-act="pf-save"]'); b.click(); b.click(); await settle(); assert.strictEqual(writes.length, 2);
    type('#pf-day', '5/8/1971'); release(); await settle(); assert.strictEqual(find('#pf-day').value, '5/8/1971', 'Chữ gõ lúc đang lưu còn nguyên'); assert.strictEqual(profile.calendar_start_date, '1971-08-04');
    writeReply = () => {}; await act('pf-save'); assert.ok(!appRoot.querySelector('#pf-day') && has('5/8/1971')); assert.strictEqual(doc.activeElement.id, 'pf-edit'); assert.strictEqual(await guard(), true);
  });

  await check('bấm vào câu để sửa tại chỗ', async () => {
    facts[1].author_only = 1; await render(); const t = find('#cn-t-101'); assert.notStrictEqual(t.tagName, 'BUTTON'); assert.ok(t.textContent.includes('Bí mật'));
    await press(t); assert.strictEqual(editing().value, 'Điều 2'); assert.strictEqual(doc.activeElement, editing()); assert.ok(nextText().includes('Bạn đang sửa điều số 2'));
    assert.strictEqual(find('.canon .ui-switch').getAttribute('aria-checked'), 'true'); type('#cn-e', 'Mới'); await act('cn-save');
    assert.ok(!editing()); assert.strictEqual(find('#cn-t-101').textContent, 'Mới Bí mật'); assert.strictEqual(doc.activeElement.id, 'cn-t-101'); assert.strictEqual(said(), 'Đã lưu điều số 2. Bản trước nằm ở Lịch sử sửa.');
    await press('#cn-t-100'); await act('cn-cancel'); assert.strictEqual(doc.activeElement.id, 'cn-t-100');
  });

  await check('sửa điều: lỗi 500, tải lại hỏng, gõ tiếp lúc đang lưu', async () => {
    await render(); await press('#cn-t-100'); type('#cn-e', 'Chữ dở'); writeReply = fail500; await act('cn-save');
    assert.strictEqual(editing().value, 'Chữ dở'); assert.ok(find('#cn-e-slot').textContent && !find('[data-act="cn-save"]').disabled);
    hold(); const b = find('[data-act="cn-save"]'); b.click(); b.click(); await settle(); assert.strictEqual(writes.length, 2); type('#cn-e', 'Chữ dở, gõ tiếp'); release(); await settle();
    assert.strictEqual(editing().value, 'Chữ dở, gõ tiếp'); assert.strictEqual(doc.activeElement, editing(), 'Con trỏ ở lại trong ô'); assert.strictEqual(facts[0].content, 'Chữ dở');
    writeReply = () => {}; failGet = '/fixed_facts'; await act('cn-save'); assert.ok(!editing() && has('Chữ dở, gõ tiếp') && has('Chưa tải được bản mới của danh sách.'));
    failGet = ''; await press(button('Tải lại')); assert.ok(!has('Chưa tải được bản mới'));
  });

  await check('đổi điều đang sửa dở thì hỏi', async () => {
    await render(); await press('#cn-t-100'); type('#cn-e', 'Dở'); answer = false; await press('#cn-t-101'); assert.strictEqual(editing().value, 'Dở'); assert.strictEqual(asked[0][0], 'Đang sửa điều số 1');
    answer = true; await press('#cn-t-101'); assert.strictEqual(editing().value, 'Điều 2');
  });

  await check('thêm: bấm hai lần khi danh sách vừa vẽ lại, lỗi 500, tải lại hỏng', async () => {
    await render(); type('#cn-add', 'Mới'); hold(); find('[data-act="cn-add"]').click(); await settle(); const go = release;
    writeReply = () => {}; await viaMenu(100, 'Đưa xuống'); assert.ok(find('[data-act="cn-add"]').disabled, 'Vẽ lại rồi vẫn khóa'); find('form').dispatchEvent({ type: 'submit' }); await settle();
    assert.strictEqual(writes.filter(w => w.method === 'POST').length, 1); go(); await settle(); assert.ok(!find('[data-act="cn-add"]').disabled); assert.strictEqual(find('#cn-add').value, ''); assert.ok(has('Mới'));
    type('#cn-add', 'Nữa'); writeReply = fail500; await act('cn-add'); assert.strictEqual(find('#cn-add').value, 'Nữa'); assert.ok(find('#cn-add-slot').textContent); await viaMenu(101, 'Đưa lên'); assert.strictEqual(find('#cn-add').value, 'Nữa');
    writeReply = () => {}; failGet = '/fixed_facts'; await act('cn-add'); assert.strictEqual(find('#cn-add').value, '', 'Đã ghi thì ô trống, bấm lại không ghi lần hai'); await act('cn-add'); assert.strictEqual(facts.filter(f => f.content === 'Nữa').length, 1);
  });

  await check('chuyển chỗ, bỏ, lấy lại, xóa hẳn: con trỏ không rơi', async () => {
    const at = () => { assert.ok(appRoot.contains(doc.activeElement)); return doc.activeElement.id; };
    await render(); assert.ok(!appRoot.querySelector('#cn-trash-h'), 'Thùng rác trống thì không có nhóm gập');
    await viaMenu(100, 'Đưa xuống'); assert.strictEqual(at(), 'cn-m-100'); assert.deepStrictEqual(live().map(f => f.id), [101, 100, 102]);
    await viaMenu(100, 'Bỏ vào'); assert.strictEqual(at(), 'cn-t-102'); assert.ok(has('Thùng rác (1)') && !find('.srow').classList.contains('is-open'));
    await toasts.at(-1).opts.onUndo(); assert.strictEqual(said(), 'Đã lấy lại. Điều này về cuối danh sách, là điều số 3.'); assert.ok(find('#cn-t-100'));
    await viaMenu(100, 'Bỏ vào'); await act('cn-trash'); assert.ok(has('Bỏ ngày 20/12')); await press('#cn-r-100'); assert.strictEqual(at(), 'cn-t-100');
    await viaMenu(100, 'Bỏ vào'); await viaMenu(101, 'Bỏ vào'); assert.ok(find('.srow').classList.contains('is-open'), 'Nhóm đang mở thì vẫn mở');
    answer = false; await press('#cn-p-100'); assert.strictEqual(asked.length, 1); assert.ok(find('#cn-p-100')); answer = true; await press('#cn-p-100'); assert.ok(!facts.some(f => f.id === 100)); assert.strictEqual(at(), 'cn-trash-h');
    await press('#cn-p-101'); assert.strictEqual(at(), 'cn-add'); await viaMenu(102, 'Bỏ vào'); assert.strictEqual(at(), 'cn-add'); assert.ok(has('Chưa có điều luôn đúng nào.'));
  });

  await check('việc khác xong lúc đang gõ: chữ, con trỏ và lời lỗi còn nguyên', async () => {
    await render(); await press('#cn-t-100'); type('#cn-e', ''); await act('cn-save'); assert.ok(has('Điều luôn đúng không được để trống.'));
    hold(); await viaMenu(102, 'Đưa lên'); type('#cn-add', 'Đang gõ'); release(); await settle();
    assert.strictEqual(doc.activeElement.id, 'cn-add'); assert.strictEqual(find('#cn-add').value, 'Đang gõ'); assert.strictEqual(editing().value, ''); assert.ok(has('Điều luôn đúng không được để trống.'));
  });
"""

_END = r"""
  if (DATA.record) fs.writeFileSync(DATA.record, JSON.stringify(recorded, null, 1));
  assert.ok(!failures.length, failures.join('\n\n'));
})().catch((err) => { console.error(err); process.exit(1); });
"""


def _run(cases: str, tmp_path: Path, **more: object) -> None:
    data = {"repoRoot": str(_REPO_ROOT), "profile": _PROFILE, **more}
    start = base._NODE_SCRIPT.split("(async () => {")[0].replace("__DATA__", json.dumps(data, ensure_ascii=False))
    script = tmp_path / "run_8c10.js"
    script.write_text(start + _SETUP + cases + _END, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(script)], cwd=_REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60
    )
    assert proc.returncode == 0, f"Node lỗi:\n{proc.stdout}\n{proc.stderr}"


def test_setting_payloads_match_old_app(tmp_path: Path) -> None:
    """Mọi thao tác ghi ở Bối cảnh gửi đúng gói như trước 8c.10."""
    _run(_PAYLOAD_CASES, tmp_path, payloads=json.loads(_PAYLOADS.read_text(encoding="utf-8")))


def test_world_shell_profile_and_facts(tmp_path: Path) -> None:
    """Khung thẻ, bảng tóm tắt, sửa tại chỗ, lỗi mạng, bấm hai lần và con trỏ."""
    _run(_CHECKS, tmp_path)
