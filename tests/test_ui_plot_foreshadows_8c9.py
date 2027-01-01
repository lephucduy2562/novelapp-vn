"""Kiểm thử 8c.9 phần 5: danh sách, chấm gieo và giải, gói gửi và chữ đang gõ ở Mạch ngầm.

Dùng lại DOM giả và dữ liệu của test_ui_plot_8b8c.
Gói gửi trong plot_foreshadow_payloads_8c9.json được ghi từ mã ở fcd49a1, trước khi sửa phần này.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_ui_plot_8b8c as base

_PAYLOADS = Path(__file__).with_name("plot_foreshadow_payloads_8c9.json")

_SETUP = r"""
  const I = DATA.ids, B = `/api/books/${DATA.book.id}`, failures = [];
  const clone = x => JSON.parse(JSON.stringify(x));
  const LIST = `${B}/foreshadows?include_deleted=true`, HEALTH = `${B}/foreshadow_health`;
  let apis, writes, writeReply, failGet;
  const settle = async () => { for (let i = 0; i < 12; i++) await flush(); };
  const items = () => apis[LIST];
  const item = id => items().find(f => f.id === id);
  const health = id => apis[HEALTH].items.find(h => h.foreshadow_id === id);
  const reset = () => {
    apis = clone(DATA.apis); writes = []; writeReply = () => ({ id: 999, deleted: 0, status: 'open' }); failGet = '';
    toasts.length = 0; loc.hash = '#/world/foreshadows';
    vm.runInContext(`_uiCloseMenu(); _uiCloseDialog(false); _plotPendingWrites.clear(); _mnActiveFilter = 'all'; _mnExpandedIds = new Set();
      _mnRestExpanded = false; _mnActiveDirtyCheck = null; _mnBalanceExpanded = null`, vmCtx);
    const ask = doc.getElementById('ui-confirm-dialog'); if (ask) ask.hidden = true;
    doc.activeElement = null;
    customApiHandler = async (url, req) => {
      const method = req.method || 'GET';
      if (method !== 'GET') { writes.push(clone({ url, method, body: req.body ?? null })); return writeReply(url, req); }
      if (failGet && url.includes(failGet)) { const e = new Error('Tải hỏng'); e.resolved = true; throw e; }
      return url in apis ? clone(apis[url]) : [];
    };
  };
  const render = async (o = {}) => {
    await ctxObj.renderForeshadowsSubsection(appRoot, DATA.book, { ...o });
    await settle();
  };
  const check = async (name, run) => {
    try { reset(); await run(); } catch (e) { failures.push(name + ' ' + (e && e.stack || e)); }
  };
  const find = (sel, root = doc.body) => { const el = root.querySelector(sel); assert.ok(el, 'Không thấy ' + sel); return el; };
  const button = (text, root = appRoot) => {
    const b = root.querySelectorAll('button').find(x => x.textContent.trim() === text); assert.ok(b, 'Không thấy nút ' + text); return b;
  };
  const press = async b => { b.focus(); b.click(); await settle(); };
  const row = id => { const r = find('#mn-' + id); return r; };
  const openRest = () => {
    const g = appRoot.querySelectorAll('.srow').find(r => /Đã giải.*ã bỏ.*ùng rác \(/.test(r.querySelector('.srow-h').textContent));
    assert.ok(g, 'Không thấy nhóm cuối'); if (!g.classList.contains('is-open')) g.querySelector('.srow-h').click(); return g;
  };
  const open = id => { const r = row(id); if (!r.classList.contains('is-open')) r.querySelector('.srow-h').click(); return r; };
  const act = async (id, text) => press(button(text, open(id)));
  const viaMenu = async (id, text) => {
    const m = open(id).querySelector('[aria-haspopup="menu"]'); m.focus(); m.click();
    const it = menu.querySelectorAll('button').find(b => b.textContent.trim().startsWith(text)); assert.ok(it, text);
    it.click(); await settle();
  };
  const asking = () => { const a = doc.getElementById('ui-confirm-dialog'); return a && !a.hidden ? a : dialog; };
  const type = (sel, v) => { const el = find(sel); el.focus(); el.value = v; el.dispatchEvent({ type: 'input', target: el }); return el; };
  const choose = (sel, v) => { const el = find(sel); el.value = String(v); el.dispatchEvent({ type: 'change', target: el }); };
  const pickIn = text => button(text, dialog).click();
  const save = async text => press(button(text, dialog));
  const undo = async () => { const o = toasts.at(-1).opts; await (o.onAction || o.onUndo)(); await settle(); };
"""

# Chạy được cả trên mã cũ lẫn mã mới, vì chỉ tìm nút theo chữ.
_PAYLOAD_CASES = r"""
  const recorded = {};
  const scenario = (name, run) => check('payload_' + name, async () => {
    item(I.fsOk11).content = 'Nói về C-' + I.hanh; item(I.fsStale).status = 'resolved'; item(I.fsStale).resolved_chapter_number = 6;
    await render(); await run();
    recorded[name] = clone(writes);
    if (DATA.payloads) assert.deepStrictEqual(recorded[name], DATA.payloads[name], name);
  });
  const full = () => {
    type('#mn-dlg-label', '  Tên <b>mới</b> '); type('#mn-dlg-content', ' Dòng một\nDòng hai '); type('#mn-dlg-payoff', ' Giải thế này ');
    pickIn('Hậu quả phải thấy'); pickIn('Chính'); choose('#mn-dlg-bearer', I.hanh); choose('#mn-dlg-fact', I.sfSecret);
    dialog.querySelector('.ui-switch').click();
    const nums = { planted_chapter_number: ' 3 ', resolved_chapter_number: '7', earliest_chapter_number: '4', due_by_chapter_number: '9', remind_every: '6', nurture_min_plants: '2', nurture_min_chapters: '5' };
    for (const [k, v] of Object.entries(nums)) type('#mn-dlg-' + k, v);
    const acts = find('#mn-dlg-after-act').querySelectorAll('option'); choose('#mn-dlg-after-act', acts[1].value);
  };
  const adding = () => press(button('Thêm mục'));
  await scenario('add_min', async () => { await adding(); type('#mn-dlg-content', 'Chỉ có nội dung'); await save('Lưu mục'); });
  await scenario('add_full', async () => { await adding(); full(); await save('Lưu mục'); });
  await scenario('add_bad', async () => {
    await adding(); await save('Lưu mục');
    type('#mn-dlg-content', 'x'.repeat(2001)); await save('Lưu mục');
    type('#mn-dlg-content', 'A'); type('#mn-dlg-label', 'x'.repeat(201)); await save('Lưu mục');
    type('#mn-dlg-label', ''); type('#mn-dlg-payoff', 'x'.repeat(2001)); await save('Lưu mục');
    type('#mn-dlg-payoff', ''); type('#mn-dlg-remind_every', '0'); await save('Lưu mục');
    type('#mn-dlg-remind_every', ''); type('#mn-dlg-planted_chapter_number', '5'); type('#mn-dlg-resolved_chapter_number', '4'); await save('Lưu mục');
    assert.strictEqual(writes.length, 0); type('#mn-dlg-resolved_chapter_number', '5'); await save('Lưu mục');
  });
  await scenario('edit_untouched', async () => { await act(I.fsOk11, 'Sửa'); await save('Lưu mục'); });
  await scenario('edit_full', async () => { await act(I.fsDue9, 'Sửa'); full(); pickIn('Giải một phần'); await save('Lưu mục'); });
  await scenario('edit_cleared', async () => {
    await act(I.fsDue9, 'Sửa'); choose('#mn-dlg-fact', ''); choose('#mn-dlg-after-act', '');
    for (const k of ['planted_chapter_number', 'earliest_chapter_number', 'due_by_chapter_number']) type('#mn-dlg-' + k, ''); await save('Lưu mục');
  });
  await scenario('edit_closed', async () => { openRest(); await act(I.fsStale, 'Sửa'); type('#mn-dlg-label', 'Tên khác'); await save('Lưu mục'); });
  await scenario('resolve', () => act(I.fsDue9, 'Đánh dấu đã giải'));
  await scenario('drop_and_back', async () => { await viaMenu(I.fsDue9, 'Bỏ mục này'); await undo(); });
  await scenario('trash_and_back', async () => { await viaMenu(I.fsDue9, 'Bỏ vào thùng rác'); await undo(); });
  await scenario('closed_reopen', async () => { openRest(); await act(I.fsStale, 'Mở lại'); });
  await scenario('closed_trash_and_back', async () => { openRest(); await act(I.fsStale, 'Bỏ vào thùng rác'); await undo(); });
  await scenario('restore', async () => press(button('Lấy lại', openRest())));
  await scenario('purge', async () => { await press(button('Xóa hẳn', openRest())); await press(button('Xóa hẳn', asking())); });
  await scenario('due_set', async () => { await viaMenu(I.fsDue9, 'Dời hạn'); type('#mn-due-input', '1.5'); await save('Dời hạn'); type('#mn-due-input', ' 20 '); await save('Dời hạn'); });
  await scenario('due_clear', async () => { await viaMenu(I.fsDue9, 'Dời hạn'); type('#mn-due-input', ''); await save('Dời hạn'); });
  await scenario('touch_default', async () => { await act(I.fsDue9, 'Ghi một lần chạm'); await save('Lưu lần chạm'); });
  await scenario('touch_hint', async () => {
    await act(I.fsDue9, 'Ghi một lần chạm'); choose('#mn-tc-ch', find('#mn-tc-ch').querySelectorAll('option')[1].value);
    pickIn('Gợi'); choose('#mn-tc-mode', 'odd_behavior'); type('#mn-tc-quote', ' túi vải '); await save('Lưu lần chạm');
  });
  await scenario('touch_payoff', async () => {
    await act(I.fsDue9, 'Ghi một lần chạm'); choose('#mn-tc-mode', 'misread'); pickIn('Giải'); choose('#mn-tc-mode', 'evidence');
    type('#mn-tc-quote', 'x'.repeat(501)); await save('Lưu lần chạm'); type('#mn-tc-quote', ''); await save('Lưu lần chạm');
  });
  await scenario('touch_delete', async () => { await press(button('Xóa', find('.touch', open(I.fsDue9)))); await press(button('Xóa', asking())); });
"""

_CHECKS = r"""
  const heads = root => root.querySelectorAll('.srow-t').map(e => e.textContent);
  const dotsOf = r => { const d = find('.mn-dots', r); return [d.querySelectorAll('i').filter(i => i.className === 'o').length, d.querySelectorAll('i').filter(i => !i.className).length, d.textContent, d.getAttribute('aria-label')]; };
  const touch = (id, chapter, action, quote = 'câu') => ({ id, chapter_number: chapter, chapter_id: chapter, action, quote, source: 'author', plant_mode: null, payoff_mode: null });
  const posOf = id => { const all = appRoot.querySelectorAll('.srow'); return all.indexOf(row(id)); };
  const errorOnce = network => () => { const e = new Error('Hỏng'); e.resolved = true; if (!network) e.status = 500; throw e; };

  await check('thứ tự dòng và nhóm', async () => {
    item(I.fsStale).weight = 'major'; health(I.fsStale).due_state = 'none'; await render();
    const order = [I.fsOver, I.fsDue9, I.fsDue10, I.fsStale, I.fsOk11].map(posOf);
    assert.deepStrictEqual(order, [...order].sort((a, b) => a - b));
    assert.ok(!appRoot.querySelectorAll('.is-open').some(r => String(r.id).match(/^mn-\d/)), 'Mục phải gập sẵn');
    const rest = find('#mn-rest'); assert.ok(!rest.classList.contains('is-open'));
    assert.ok(appRoot.querySelectorAll('.srows').at(-1) === rest.parentElement);
    assert.ok(rest.contains(row(I.fsTrash)));
    assert.strictEqual(row(I.fsOver).querySelectorAll('.lvl').length, 1);
  });

  await check('chấm đúng cách đếm của app', async () => {
    item(I.fsDue9).touches = [touch(1, 2, 'plant'), touch(2, 3, 'hint'), touch(3, 3, 'hint', ''), touch(4, 4, 'mention'), touch(5, 5, 'partial', ''), touch(6, 99, 'plant')];
    item(I.fsDue10).touches = Array.from({ length: 23 }, (_, i) => touch(100 + i, 1 + i % 8, i < 20 ? 'hint' : 'partial'));
    item(I.fsStale).status = 'resolved'; item(I.fsStale).touches = [touch(7, 1, 'plant'), touch(8, 6, 'payoff', '')];
    await render();
    assert.deepStrictEqual(dotsOf(row(I.fsDue9)), [2, 1, '', 'gieo 2, giải 1']);
    assert.deepStrictEqual(dotsOf(row(I.fsDue10)), [1, 3, '×20', 'gieo 20, giải 3']);
    openRest(); assert.deepStrictEqual(dotsOf(row(I.fsStale)), [1, 1, '', 'gieo 1, giải 1']);
    assert.ok(!row(I.fsOver).querySelector('.mn-dots'));
    assert.ok(row(I.fsDue9).textContent.includes(`trong ${health(I.fsDue9).min_plants} lần`));
    assert.strictEqual(appRoot.textContent.split('Chấm đặc là lần gieo mục mới, chấm rỗng là lần giải.').length, 2);
  });

  await check('bảng cân đối theo hồi', async () => {
    apis[HEALTH].act_balance = Array.from({ length: 5 }, (_, i) => ({ act_number: i + 1, plot_unit_id: 0, planted: i ? 2 : 25, resolved: 1 }));
    await render();
    const g = find('#mn-balance'); assert.ok(!g.classList.contains('is-open'), 'Sách nhiều hồi thì gập');
    const rows = find('.gg', g).children;
    assert.deepStrictEqual(rows.map(r => r.querySelector('.gn').textContent), ['gieo 25, giải 1', ...Array(4).fill('gieo 2, giải 1')]);
    assert.strictEqual(rows[0].querySelector('.mn-dots').textContent, '×25');
  });

  await check('bộ lọc', async () => {
    item(I.fsOver).kind = 'question'; await render();
    const want = { all: 6, foreshadow: null, question: 2 };
    for (const f of ['all', 'foreshadow', 'secret', 'misunderstanding', 'question']) {
      const b = find(`[data-mn-filter="${f}"]`); await press(b);
      const now = find(`[data-mn-filter="${f}"]`);
      assert.strictEqual(now.getAttribute('aria-pressed'), 'true'); assert.ok(doc.activeElement === now);
      const shown = appRoot.querySelectorAll('.srow').filter(r => /^mn-(sf-)?\d+$/.test(r.id) && !find('#mn-rest').contains(r)).length;
      assert.strictEqual(now.querySelector('small').textContent, String(shown), f);
      if (want[f]) assert.strictEqual(shown, want[f], f);
      if (!shown) assert.ok(appRoot.textContent.includes(vm.runInContext('_mnMsg("mn_filter_empty").title', vmCtx)));
    }
  });

  await check('lời nhắc gieo muộn chỉ ở đầu, giải thích một lần', async () => {
    for (const id of [I.fsOver, I.fsDue9]) { health(id).first_plant_chapter_number = 6; item(id).weight = 'major'; }
    await render(); open(I.fsOver); open(I.fsDue9);
    assert.strictEqual(appRoot.textContent.split('cách nhau chưa tới 5 chương').length, 3);
    assert.strictEqual(appRoot.textContent.split('Người đọc khó kịp nhớ').length, 2);
    assert.ok(!row(I.fsOver).textContent.includes('cách nhau chưa tới 5 chương'));
    await press(find('#mn-late-' + I.fsDue9)); type('#mn-due-input', '40'); await save('Dời hạn');
    assert.deepStrictEqual(writes.map(w => w.url), [`/api/foreshadows/${I.fsDue9}`]);
  });

  await check('liên kết mở đúng mục ở nhóm gập và khi đang lọc', async () => {
    item(I.fsStale).status = 'dropped';
    for (const id of [I.fsOk11, I.fsStale, I.fsTrash]) {
      vm.runInContext("_mnActiveFilter = 'secret'; _mnRestExpanded = false; _mnExpandedIds.clear()", vmCtx);
      await render({ initialExpandedForeshadowId: id });
      assert.strictEqual(find('[data-mn-filter="all"]').getAttribute('aria-pressed'), 'true');
      assert.ok(row(id).contains(doc.activeElement), 'Con trỏ vào mục ' + id);
      if (id !== I.fsOk11) assert.ok(find('#mn-rest').classList.contains('is-open'));
      if (id !== I.fsTrash) assert.ok(row(id).classList.contains('is-open') && row(id).querySelector('.kv'));
    }
  });

  await check('dòng sự thật dẫn sang Ai biết gì', async () => {
    let went = null; await render({ onJumpToFact: id => { went = id; } });
    const r = appRoot.querySelectorAll('.srow').find(x => String(x.id).startsWith('mn-sf-'));
    r.querySelector('.srow-h').click(); await press(button('Mở ở Ai biết gì', r));
    assert.strictEqual('mn-sf-' + went, r.id);
    await press(find('.kv .link', open(I.fsDue9))); assert.strictEqual(went, I.sfSecret);
  });

  await check('lần chạm kèm câu, xem thêm', async () => {
    item(I.fsDue9).touches = Array.from({ length: 11 }, (_, i) => touch(50 + i, 1 + i % 8, 'hint', 'Câu ' + i)); await render();
    open(I.fsDue9); assert.strictEqual(row(I.fsDue9).querySelectorAll('.touch').length, 8);
    await press(find('#mn-touches-' + I.fsDue9));
    const t = row(I.fsDue9).querySelectorAll('.touch'); assert.strictEqual(t.length, 11); assert.ok(t[8].contains(doc.activeElement));
    await press(t[0].querySelectorAll('button').find(b => b.textContent.includes('Xem câu'))); assert.ok(t[0].textContent.includes('Câu 10'));
  });

  await check('chưa có chương viết', async () => {
    const key = Object.keys(apis).find(k => /\/chapters$/.test(k)); apis[key] = []; apis[HEALTH].chapter_number = 1; await render(); open(I.fsOk11);
    const b = find('#mn-touch-' + I.fsOk11); assert.strictEqual(b.getAttribute('aria-disabled') || String(b.disabled), 'true');
    assert.ok(row(I.fsOk11).textContent.includes(vm.runInContext('_mnMsg("sh_no_chapter").title', vmCtx))); assert.ok(!row(I.fsOk11).querySelector('#mn-done-' + I.fsOk11));
  });

  await check('cảnh báo đầu màn, app tự bỏ, việc ngoài trang, người mang ở thùng rác', async () => {
    const h = apis[HEALTH], events = `${B}/story_events`, chars = `${B}/characters?include_deleted=true`;
    h.major_open = 7; h.limits.major_open_cap = 5; h.warnings = [{ code: 'debt_open_at_arc_close', plot_unit_id: 1, foreshadow_ids: [I.fsOver, I.fsDue9] }];
    h.auto_dropped = [{ foreshadow_id: I.fsStale, chapter_number: h.chapter_number - 1 }]; item(I.fsStale).status = 'dropped';
    apis[events] = [...apis[events], { id: 901, offstage: 1, deleted: 0, foreshadow_id: I.fsOk11, story_day: -3, content: 'Giấu con dao' }, { id: 902, offstage: 1, deleted: 1, foreshadow_id: I.fsOk11, content: 'Việc đã xóa' }];
    apis[chars].find(c => c.id === I.hanh).deleted = 1;
    await render(); const top = find('.mn-warn-list').textContent;
    assert.ok(top.includes('Đang có 7 mục chính đang mở') && top.includes('Dây neo đò, Hạn chín'), top);
    const off = open(I.fsOk11).textContent; assert.ok(off.includes('Việc ngoài trang (1)') && off.includes('Ngày -3, trước khi mở truyện: Giấu con dao') && !off.includes('Việc đã xóa'), off);
    openRest(); assert.ok(open(I.fsStale).querySelector('.msg')); assert.ok(row(I.fsStale).textContent.includes('Mở lại'));
    await act(I.fsOk11, 'Sửa'); assert.ok(find('#mn-dlg-bearer').textContent.includes('(đang ở thùng rác)'));
  });

  await check('đã có danh sách mà tải lại hỏng thì giữ danh sách', async () => {
    await render(); failGet = '/foreshadows'; await act(I.fsDue9, 'Đánh dấu đã giải');
    assert.ok(row(I.fsOver)); assert.ok(!find('#mn-add-btn').hidden); assert.ok(button('Tải lại'));
  });

  await check('sách trống', async () => {
    apis[LIST] = []; for (const k of Object.keys(apis)) if (k.includes('/story_facts')) apis[k] = [];
    await render(); await press(find('.pl-pad').querySelectorAll('button').find(b => b.textContent.trim() === 'Thêm mục')); assert.ok(!dialog.hidden && dialog.querySelector('#mn-dlg-content'));
  });

  // Mọi việc ghi: bấm hai lần gửi một; ghi được mà tải lại hỏng thì màn đã đổi, không mời gửi lại
  const actions = [
    ['đã giải', () => find('#mn-done-' + I.fsDue9, open(I.fsDue9)), () => find('#mn-rest').contains(row(I.fsDue9))],
    ['bỏ mục', () => { open(I.fsDue9).querySelector('[aria-haspopup="menu"]').click(); return menu.querySelectorAll('button')[1]; }, () => find('#mn-rest').contains(row(I.fsDue9))],
    ['thùng rác', () => { open(I.fsDue9).querySelector('[aria-haspopup="menu"]').click(); return menu.querySelectorAll('button')[2]; }, () => find('#mn-restore-' + I.fsDue9)],
    ['lấy lại', () => find('#mn-restore-' + I.fsTrash, openRest()), () => !find('#mn-rest', appRoot)?.contains?.(row(I.fsTrash))],
    ['mở lại', () => { openRest(); return find('#mn-reopen-' + I.fsStale, open(I.fsStale)); }, () => !find('#mn-rest').contains(row(I.fsStale))],
  ];
  for (const [name, get, moved] of actions) {
    const setup = async () => { item(I.fsStale).status = 'dropped'; item(I.fsOk11).status = 'resolved'; await render(); };
    await check('ghi hai lần: ' + name, async () => {
      await setup(); let go; writeReply = () => new Promise(r => { go = () => r({}); });
      const b = get(); b.click(); b.click(); await settle(); go(); await settle(); assert.strictEqual(writes.length, 1);
    });
    await check('tải lại hỏng: ' + name, async () => {
      await setup(); const b = get(); failGet = '/foreshadows'; await press(b);
      assert.strictEqual(writes.length, 1); assert.ok(moved(), 'Màn phải đổi theo việc đã ghi');
      assert.ok(doc.activeElement && doc.activeElement.id && appRoot.contains(doc.activeElement), 'Con trỏ không được rơi');
    });
    for (const network of [true, false]) await check(`lỗi ${network ? 'mạng' : '500'}: ${name}`, async () => {
      await setup(); const b = get(); writeReply = errorOnce(network); await press(b);
      assert.strictEqual(writes.length, 1); writeReply = () => ({}); await press(get()); assert.strictEqual(writes.length, 2);
    });
  }

  const dialogs = [
    ['thêm mục', () => press(button('Thêm mục')), '#mn-dlg-content', 'Chữ mới', 'Lưu mục'],
    ['sửa mục', () => act(I.fsDue9, 'Sửa'), '#mn-dlg-content', 'Chữ sửa', 'Lưu mục'],
    ['lần chạm', () => act(I.fsDue9, 'Ghi một lần chạm'), '#mn-tc-quote', 'câu chép', 'Lưu lần chạm'],
    ['dời hạn', () => viaMenu(I.fsDue9, 'Dời hạn'), '#mn-due-input', '33', 'Dời hạn'],
  ];
  for (const [name, start, sel, text, label] of dialogs) {
    for (const network of [true, false]) await check(`hộp ${name}: lỗi ${network ? 'mạng' : '500'} giữ chữ`, async () => {
      await render(); await start(); type(sel, text); writeReply = errorOnce(network); await save(label);
      assert.ok(!dialog.hidden); assert.strictEqual(find(sel).value, text); assert.ok(!find(sel).disabled);
      assert.ok(!dialog.querySelectorAll('*').some(e => e.inert === true), 'Hộp phải mở khóa lại');
      writeReply = () => ({ id: 999, deleted: 0, status: 'open' }); await save(label); assert.ok(dialog.hidden); assert.strictEqual(writes.length, 2);
    });
    await check(`hộp ${name}: bấm hai lần, tải lại hỏng`, async () => {
      await render(); await start(); type(sel, text); let go; writeReply = () => new Promise(r => { go = () => r({ id: 999, deleted: 0, status: 'open' }); });
      const b = button(label, dialog); b.click(); b.click(); await settle(); assert.strictEqual(writes.length, 1);
      assert.ok(dialog.querySelectorAll('*').some(e => e.inert === true), 'Đang lưu thì khóa hộp');
      failGet = '/foreshadows'; go(); await settle(); assert.ok(dialog.hidden); assert.strictEqual(writes.length, 1);
      if (name === 'thêm mục') assert.ok(row(999).textContent.includes('Chữ mới'));
      if (name === 'sửa mục') assert.ok(row(I.fsDue9).textContent.includes('Chữ sửa'));
      if (name === 'lần chạm') assert.ok(row(I.fsDue9).textContent.includes('Lần chạm trên trang (' + (item(I.fsDue9).touches.length + 1)));
      if (name === 'dời hạn') assert.ok(row(I.fsDue9).textContent.includes('33'));
      assert.ok(appRoot.contains(doc.activeElement));
    });
    await check(`hộp ${name}: đóng, Thôi, đổi thẻ đều hỏi`, async () => {
      await render(); await start();
      for (const close of [() => ctxObj._uiRequestCloseDialog(), () => button('Thôi', dialog).click()]) {
        type(sel, text); close(); await settle(); const a = doc.getElementById('ui-confirm-dialog');
        assert.ok(a && !a.hidden, 'Phải hỏi'); a.querySelectorAll('button').find(b => !b.classList.contains('btn-danger') && !b.dataset.info && b.textContent.trim()).click(); await settle();
        assert.ok(!dialog.hidden); assert.strictEqual(find(sel).value, text);
      }
      assert.ok(vm.runInContext('_mnActiveDirtyCheck && _mnActiveDirtyCheck.isDirty()', vmCtx), 'Đổi thẻ, bấm Lùi phải biết còn chữ');
    });
  }

  await check('nâng cao gập sẵn, mở ra khi có lỗi bên trong', async () => {
    await render(); await act(I.fsDue9, 'Sửa');
    const adv = find('.mn-adv-wrap .srow', dialog); assert.ok(!adv.classList.contains('is-open'));
    type('#mn-dlg-due_by_chapter_number', '0'); await save('Lưu mục'); assert.ok(adv.classList.contains('is-open')); assert.strictEqual(writes.length, 0);
    assert.strictEqual(doc.activeElement.id, 'mn-dlg-due_by_chapter_number');
  });

  await check('lời báo mới', async () => {
    await render(); await viaMenu(I.fsDue9, 'Dời hạn'); type('#mn-due-input', ''); await save('Dời hạn');
    assert.strictEqual(toasts.at(-1).msg, 'Mục này không còn hạn giải.');
    await press(button('Xóa', find('.touch', open(I.fsDue9)))); await press(button('Xóa', asking()));
    assert.strictEqual(toasts.at(-1).msg, 'Đã xóa lần chạm.');
    row(I.fsDue9).querySelector('[aria-haspopup="menu"]').click(); assert.ok(menu.textContent.includes('Mở lại được ở nhóm cuối'));
  });

  await check('lần đầu tải hỏng thì ẩn Thêm mục, tải được thì mở đúng mục', async () => {
    failGet = '/foreshadows'; await render({ initialExpandedForeshadowId: I.fsTrash });
    assert.ok(find('#mn-add-btn').hidden); failGet = ''; await press(find('.msg button', appRoot));
    assert.ok(!find('#mn-add-btn').hidden); assert.ok(row(I.fsTrash).contains(doc.activeElement));
  });
"""

_END = r"""
  if (DATA.record) fs.writeFileSync(DATA.record, JSON.stringify(recorded));
  assert.ok(!failures.length, failures.join('\n\n'));
})().catch((err) => { console.error(err); process.exit(1); });
"""


@pytest.fixture(scope="module")
def screen_data(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Dữ liệu máy chủ thử, dùng chung cho cả file."""
    return base._build_full_fixture(tmp_path_factory.mktemp("mach_ngam"))[0]


def _run(cases: str, data: dict, tmp_path: Path) -> None:
    start = base._NODE_HARNESS.split("  // === 1. MẠCH NGẦM ===")[0]
    base._run_node(start + _SETUP + cases + _END, data, tmp_path)


def test_foreshadow_payloads_match_old_app(screen_data: dict, tmp_path: Path) -> None:
    """Mọi thao tác ghi gửi đúng gói như trước 8c.9."""
    payloads = json.loads(_PAYLOADS.read_text(encoding="utf-8"))
    _run(_PAYLOAD_CASES, {**screen_data, "payloads": payloads}, tmp_path)


def test_foreshadow_list_and_states(screen_data: dict, tmp_path: Path) -> None:
    """Thứ tự dòng, chấm, bộ lọc, bấm hai lần, lỗi và con trỏ."""
    _run("  const recorded = {};\n" + _CHECKS, screen_data, tmp_path)
