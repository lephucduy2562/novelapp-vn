"""Kiểm thử 8c.9 phần 3: khung đề xuất của AI, số chương dự kiến, đóng, mở lại, gộp hồi và arc.

Dùng lại DOM giả và dữ liệu của test_ui_plot_8b8b, chỉ thay các ca kiểm ở cuối.
Gói gửi trong plot_ai_payloads_8c9.json được ghi từ mã ở ad91b60, trước khi sửa phần này.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_ui_plot_8b8b as base

_SETUP = r"""
  Object.getPrototypeOf(appRoot).insertBefore ??= function (node, before) {
    this.appendChild(node);
    this.childNodes.splice(this.childNodes.indexOf(before), 0, this.childNodes.pop());
    return node;
  };
  const clone = x => JSON.parse(JSON.stringify(x));
  const debt = DATA.foreshadows[0].id;
  const actSug = (over = {}) => ({
    task: 'split_act', created_at: 'lần 1', invalid_item_count: 0,
    stages: { stages: ['Chặng 1 (1 chương): Nước rút', 'Chặng 2 (2 chương): Dựng lại nhà'], turn_stage: 2, state: 'pending' },
    cast: { focus: [DATA.characters[0].id], may_appear: [], absent: [], state: 'pending' },
    hidden_threads: [
      { debt, label: '', content: '', action: 'resolve', category: 'foreshadow', state: 'pending' },
      { debt: null, label: 'Con dấu', content: 'Con dấu bị tráo', action: 'plant', category: 'secret', state: 'pending' },
    ],
    no_longer_fits: [{ debt, reason: 'Không hợp', state: 'pending' }],
    act_revise: [{ field: 'end_state', value: 'Kết mới', reason: 'Rõ hơn', source: 'Hồi 2', state: 'pending' },
      { field: 'turn', value: 'Ngoặt mới', reason: 'Mạnh hơn', source: '', state: 'pending' }],
    ...over,
  });
  const arcSug = (over = {}) => ({
    task: 'split_arc', created_at: 'lần 1', invalid_item_count: 0,
    acts: [
      { state: 'pending', title: 'Mưa', planned_chapters: 4, purpose: 'Giữ đê', end_state: 'Vỡ đê', turn: 'Mất dấu',
        stages: ['Chặng 1 (4 chương): Lên đê'], cast: { focus: [], may_appear: [], absent: [] },
        hidden_threads: [{ debt: null, label: 'Lá thư', content: 'Lá thư giấu kín', state: 'pending' }] },
      { state: 'accepted', title: 'Nắng', planned_chapters: null, stages: [],
        hidden_threads: [{ debt, label: '', content: '', state: 'pending' }, { debt: null, label: 'Cái nón', content: 'Nón rách', state: 'pending' }] },
    ],
    close_in_this_arc: { threads: [], debts: [debt] }, ...over,
  });
  const nth = (label, n = 0) => {
    const b = appRoot.querySelectorAll('button').filter(x => x.textContent.trim() === label)[n];
    assert.ok(b, label + ' ' + n);
    return b;
  };
  const press = async b => { b.click(); await pause(); };
  const okPopup = async c => { await c.popup().actions.at(-1).onClick(); await pause(); };
  const fieldsBy = label => {
    let box = nth(label).parentNode;
    while (!box.querySelector('textarea')) box = box.parentNode;
    return [...box.querySelectorAll('input'), ...box.querySelectorAll('textarea')];
  };
  const put = (el, value) => { el.value = value; el.dispatchEvent({ type: 'input' }); };
  const onlyAct = () => { sugByUnit = { [planned]: actSug() }; };
  const onlyArc = c => { sugByUnit = { [c.act.parent_id]: arcSug() }; };
  const menuOf = async (c, unitId, label) => {
    const more = appRoot.querySelector('#act-more-' + unitId) || find('#arc-more-' + unitId);
    more.click();
    const item = c.menu.find(m => m.label.startsWith(label));
    assert.ok(item, label);
    assert.ok(!item.disabledReason, item.disabledReason);
    item.onSelect();
    await pause();
  };
  const setUnit = (unitId, over) => { unitsState = unitsState.map(u => u.id === unitId ? { ...u, ...over } : u); };
  const down = () => { const e = new Error('Máy chủ lỗi'); e.resolved = true; throw e; };
  const net = () => { const e = new TypeError('Failed to fetch'); e.resolved = true; throw e; };
  const lone = (actId, over) => {
    const parent = unitsState.find(u => u.id === actId).parent_id;
    unitsState = unitsState.filter(u => u.id === actId || u.id === parent);
    if (over) setUnit(actId, over);
    return parent;
  };
"""

# Chạy được cả trên mã cũ lẫn mã mới, vì chỉ tìm nút theo chữ.
_PAYLOAD_CASES = r"""
  const recorded = {};
  const scenario = async (name, run) => check('payload_' + name, async c => {
    await run(c);
    recorded[name] = clone(c.writes.map(({ url, method, body }) => ({ url, method, body })));
    if (PAYLOADS) assert.deepStrictEqual(recorded[name], PAYLOADS[name], name);
  });
  const actCase = (name, run) => scenario(name, async c => { onlyAct(); await c.units(); await run(c); });
  const arcCase = (name, run) => scenario(name, async c => { onlyArc(c); await c.units(); await run(c); });

  await actCase('all_three', () => press(nth('Nhận cả ba phần')));
  await actCase('stages_yes', () => press(nth('Nhận')));
  await actCase('cast_yes', () => press(nth('Nhận', 1)));
  await actCase('thread_known_yes', () => press(nth('Nhận', 2)));
  await actCase('thread_new_yes', () => press(nth('Nhận', 3)));
  await actCase('revise_yes', () => press(nth('Nhận', 5)));
  await actCase('nlf_drop', () => press(nth('Bỏ mục này')));
  await actCase('nlf_keep', () => press(nth('Giữ lại')));
  for (let n = 0; n < 6; n++) await actCase('skip_' + n, () => press(nth('Bỏ qua', n)));
  await scenario('stages_replace', async c => {
    onlyAct(); setUnit(planned, { stage_notes: 'Chặng 1 (1 chương): Cũ' });
    await c.units();
    await press(nth('Nhận'));
    assert.strictEqual(c.writes.length, 0, 'Phải hỏi trước khi thay chặng');
    await okPopup(c);
  });
  await actCase('stages_edit', async () => {
    await press(nth('Sửa rồi nhận'));
    put(fieldsBy('Nhận bản đã sửa')[0], 'Mưa\n\n  Lên đê  ');
    await press(nth('Nhận bản đã sửa'));
  });
  await actCase('stages_edit_untouched', async () => {
    await press(nth('Sửa rồi nhận'));
    await press(nth('Nhận bản đã sửa'));
  });
  await actCase('thread_edit', async () => {
    await press(nth('Sửa rồi nhận', 1));
    put(fieldsBy('Nhận bản đã sửa')[1], '  Chữ sửa ');
    await press(nth('Nhận bản đã sửa'));
  });
  await actCase('revise_edit', async () => {
    await press(nth('Sửa rồi nhận', 3));
    put(fieldsBy('Nhận bản đã sửa')[0], 'Ngoặt sửa');
    await press(nth('Nhận bản đã sửa'));
  });
  await arcCase('split_yes', () => press(nth('Nhận hồi này')));
  await arcCase('split_skip', () => press(nth('Bỏ qua')));
  await arcCase('split_edit', async () => {
    await press(nth('Sửa rồi nhận'));
    const f = fieldsBy('Nhận hồi này');
    assert.strictEqual(f.length, 6);
    put(f[0], 'Mưa lớn'); put(f[1], ''); put(f[5], 'Một\nHai');
    await press(nth('Nhận hồi này'));
  });
  await arcCase('split_edit_count', async () => {
    await press(nth('Sửa rồi nhận'));
    put(fieldsBy('Nhận hồi này')[1], '0');
    await press(nth('Nhận hồi này'));
    put(fieldsBy('Nhận hồi này')[1], ' 7 ');
    await press(nth('Nhận hồi này'));
  });
  await arcCase('split_thread_yes', () => press(nth('Nhận', 1)));
  await arcCase('split_thread_new_yes', () => press(nth('Nhận', 2)));
  await arcCase('split_thread_skip', () => press(nth('Bỏ qua', 3)));

  await scenario('count', async c => {
    await c.units();
    for (const value of ['6', '', 'abc', '0']) {
      button('Đổi số chương…', row()).click();
      put(find('input', c.popup().bodyNode), value);
      await okPopup(c);
    }
    await c.units();
    button('Đổi số chương…', row()).click();
    put(find('input', c.popup().bodyNode), '5');
    await okPopup(c);
    await toasts.at(-1).opts.onUndo(); await pause();
  });
  await scenario('close_act', async c => { await c.units(); button('Đóng hồi…', row()).click(); await okPopup(c); });
  await scenario('close_act_then_merge', async c => {
    await c.units(); button('Đóng hồi…', row()).click(); await okPopup(c);
    await toasts.at(-1).opts.onUndo(); await pause();
  });
  await scenario('close_arc', async c => {
    const parent = lone(id, { status: 'closed', consolidation_state: 'done' });
    await c.units(); await menuOf(c, parent, 'Đóng arc'); await okPopup(c);
  });
  await scenario('reopen_act', async c => { lone(id, { status: 'closed' }); await c.units(); await menuOf(c, id, 'Mở lại'); });
  await scenario('reopen_arc', async c => {
    const parent = lone(id, { status: 'closed' }); setUnit(parent, { status: 'closed' });
    await c.units(); await menuOf(c, parent, 'Mở lại');
  });
  await scenario('merge_act', async c => {
    lone(id, { status: 'closed', consolidation_state: 'none' });
    await c.units(); await press(appRoot.querySelectorAll('button').find(b => b.textContent.trim().startsWith('Gộp hồi')));
  });
  await scenario('merge_arc', async c => {
    const parent = lone(id, { status: 'closed', consolidation_state: 'done' }); setUnit(parent, { status: 'closed', consolidation_state: 'none' });
    await c.units(); await menuOf(c, parent, 'Gộp');
  });
  await scenario('ai_act', async c => { await c.units(); await press(button('AI chia chặng', row())); });
  await scenario('ai_arc', async c => { await c.units(); await menuOf(c, c.act.parent_id, 'AI chia hồi'); });
  if (!PAYLOADS) console.log('PAYLOADS' + JSON.stringify(recorded));
"""

_CHECKS = r"""
  const reply = mark => (url, opts) => {
    const unitId = Number(url.match(/plot_units\/(\d+)/)[1]);
    const sug = clone(sugByUnit[unitId]);
    mark(sug, opts.body.item);
    sugByUnit[unitId] = sug;
    return sug;
  };
  const pending = card => card.querySelectorAll('.pl-row').filter(r => r.dataset.pending).map(r => r.id);
  const text = sel => find(sel).textContent;

  // ---- Khung ở đầu trang ----
  await check('frame_first_and_all_units', async c => {
    sugByUnit = { [id]: actSug(), [planned]: actSug(), [c.act.parent_id]: arcSug() };
    await c.units();
    const frame = find('#pu-proposals');
    assert.strictEqual(frame.parentNode.children.indexOf(frame), 0, 'Khung phải đứng đầu trang');
    assert.strictEqual(frame.querySelectorAll('.pl-prop').length, 3);
    assert.ok(text('#prop-' + id + '-t').includes('AI đề xuất cho hồi 2'));
    assert.ok(text('#prop-' + c.act.parent_id + '-t').includes('AI đề xuất chia hồi cho arc'));
    assert.strictEqual(appRoot.querySelectorAll('.pl-prop').length, 3, 'Đề xuất chỉ nằm trong khung đầu trang');
    assert.deepStrictEqual(pending(find('#prop-' + id)).map(x => x.split('-').at(-1)), ['stages', 'cast', 'ht', 'nlf', 'rev']);
    assert.ok(text('#sug-' + id + '-ht').includes('có 1 mục mới'));
    assert.ok(text('#sug-' + id + '-ht').includes('Con dấu bị tráo'));
    for (const link of [button('Xem đề xuất', row()), find('.next button')]) {
      doc.activeElement = null;
      link.click();
      assert.ok(/^(sug|split)-/.test(doc.activeElement.id), 'Phải đưa con trỏ tới phần chưa quyết');
    }
  });
  await check('decided_parts_stay_visible', async c => {
    const s = actSug();
    s.stages.state = 'accepted'; s.cast.state = 'dismissed'; s.hidden_threads[0].state = 'accepted';
    sugByUnit = { [planned]: s };
    await c.units();
    assert.ok(text('#sug-' + planned + '-stages-h').includes('Đã nhận'));
    assert.ok(text('#sug-' + planned + '-cast-h').includes('Đã bỏ qua'));
    assert.ok(text('#sug-' + planned + '-ht-h').includes('Còn 1 mục chưa quyết'));
    assert.ok(text('#sug-' + planned + '-rev-h').includes('Chưa quyết'));
    assert.ok(!find('#sug-' + planned + '-stages').querySelectorAll('button').some(b => b.textContent === 'Nhận'));
    for (const x of [...s.hidden_threads, ...s.no_longer_fits, ...s.act_revise]) x.state = 'dismissed';
    await c.units();
    assert.ok(!appRoot.querySelector('.pl-prop'), 'Quyết hết thì khung biến mất');
  });
  await check('focus_moves_to_next_part', async c => {
    onlyAct();
    c.write = reply((sug, item) => { sug[item.kind].state = 'accepted'; });
    await c.units();
    const b = nth('Nhận'); b.focus(); await press(b);
    assert.strictEqual(doc.activeElement.id, 'sug-' + planned + '-cast-h');
  });
  await check('locked_reason_beside_button', async c => {
    onlyArc(c);
    await c.units();
    const locked = nth('Nhận');
    assert.strictEqual(locked.getAttribute('aria-disabled'), 'true');
    assert.ok(locked.parentNode.textContent.includes('Nhận hồi này trước rồi mới nhận mạch ngầm của nó.'));
    assert.ok(locked.getAttribute('aria-describedby'));
  });
  await check('all_three_stops_at_error', async c => {
    onlyAct();
    c.write = (url, opts) => { if (opts.body.item.kind === 'cast') down(); return {}; };
    await c.units();
    await press(nth('Nhận cả ba phần'));
    assert.deepStrictEqual(c.writes.map(w => w.body.item.kind), ['stages', 'cast']);
    assert.ok(!nth('Nhận cả ba phần').disabled);
  });

  // ---- Hỏng thì còn nguyên, bấm hai lần chỉ gửi một ----
  for (const [name, broken] of [['500', down], ['mat_mang', net]]) {
    await check('accept_fails_' + name, async c => {
      onlyAct(); c.write = broken;
      await c.units();
      const before = pending(find('#prop-' + planned));
      const b = nth('Nhận'); b.focus(); await press(b);
      await press(nth('Bỏ qua', 1));
      assert.strictEqual(c.writes.length, 2);
      assert.deepStrictEqual(pending(find('#prop-' + planned)), before);
      assert.ok(!nth('Nhận').disabled && doc.activeElement, 'Phải bấm lại được');
    });
    await check('edit_fails_' + name, async c => {
      onlyAct(); c.write = broken;
      await c.units();
      await press(nth('Sửa rồi nhận', 1));
      const f = fieldsBy('Nhận bản đã sửa');
      f[1].focus(); put(f[1], 'Chữ gõ dở');
      await press(nth('Nhận bản đã sửa'));
      assert.strictEqual(fieldsBy('Nhận bản đã sửa')[1].value, 'Chữ gõ dở');
      assert.ok(!fieldsBy('Nhận bản đã sửa')[1].disabled);
      assert.ok(find('#prop-' + planned).querySelector('.f-error'));
      assert.strictEqual(await c.leave(), false);
    });
    await check('unit_action_fails_' + name, async c => {
      await c.units(); c.write = broken;
      button('Đóng hồi…', row()).click(); await okPopup(c);
      assert.ok(button('Đóng hồi…', row()));
      button('Đổi số chương…', row()).click();
      const input = find('input', c.popup().bodyNode); put(input, '9'); await okPopup(c);
      assert.strictEqual(input.value, '9');
      assert.ok(!input.disabled);
      assert.strictEqual(c.writes.length, 2);
    });
  }
  const twice = async (c, act) => {
    const gate = deferred(); c.write = () => gate.promise;
    await c.units(); await act(c); await pause(); gate.resolve({}); await pause();
    assert.strictEqual(c.writes.length, 1);
  };
  const two = b => { b.click(); b.click(); };
  for (const label of ['Nhận', 'Bỏ qua', 'Bỏ mục này', 'Giữ lại']) {
    await check('double_' + label, c => { onlyAct(); return twice(c, () => two(nth(label))); });
  }
  await check('double_edit', c => { onlyAct(); return twice(c, async () => { await press(nth('Sửa rồi nhận')); two(nth('Nhận bản đã sửa')); }); });
  await check('double_ai', c => twice(c, () => two(button('AI chia chặng', row()))));
  await check('double_merge', c => { lone(id, { status: 'closed', consolidation_state: 'none' }); return twice(c, () => two(find('#act-cons-' + id))); });
  await check('double_close', c => twice(c, () => { button('Đóng hồi…', row()).click(); const ok = c.popup().actions.at(-1); ok.onClick(); ok.onClick(); }));
  await check('double_count', c => twice(c, () => { button('Đổi số chương…', row()).click(); const p = c.popup(); put(find('input', p.bodyNode), '6'); p.actions.at(-1).onClick(); p.actions.at(-1).onClick(); }));
  await check('double_all', async c => {
    onlyAct(); const gate = deferred(); c.write = () => gate.promise;
    await c.units(); two(nth('Nhận cả ba phần')); await pause();
    assert.strictEqual(c.writes.length, 1);
    gate.resolve({}); await pause();
    assert.strictEqual(c.writes.length, 4);
    assert.ok(toasts.at(-1).msg.includes('Đã nhận cả 3 phần'), toasts.at(-1).msg);
  });

  // ---- Ghi được mà tải lại hỏng ----
  await check('saved_but_reload_failed', async c => {
    onlyAct();
    c.write = () => ({});
    await c.units();
    c.fail = '/overview';
    await press(nth('Nhận'));
    assert.ok(!pending(find('#prop-' + planned)).includes('sug-' + planned + '-stages'), 'Phần đã nhận không được mời nhận lần nữa');
    await press(nth('Nhận cả ba phần'));
    assert.deepStrictEqual(c.writes.map(w => w.body.item.kind), ['stages', 'cast', 'hidden_thread', 'hidden_thread']);
    c.write = () => ({ ...c.act, status: 'closed' });
    button('Đóng hồi…', row()).click(); await okPopup(c);
    assert.ok(!row().querySelectorAll('button').some(b => b.textContent === 'Đóng hồi…'), 'Đã đóng thì không mời đóng lần nữa');
    assert.strictEqual(c.writes.length, 5);
  });

  // ---- AI chạy trong lúc đang sửa ----
  await check('other_unit_ai_keeps_draft', async c => {
    onlyAct();
    const gate = deferred(); c.write = () => gate.promise;
    await c.units();
    button('AI chia chặng', row()).click(); await pause();
    await press(nth('Sửa rồi nhận', 1));
    const f = fieldsBy('Nhận bản đã sửa')[1];
    f.focus(); put(f, 'Đang gõ dở');
    sugByUnit[id] = actSug();
    gate.resolve(sugByUnit[id]); await pause();
    assert.ok(fieldsBy('Nhận bản đã sửa')[1] === f, 'Ô đang gõ không được vẽ lại');
    assert.ok(doc.activeElement === f);
    assert.strictEqual(f.value, 'Đang gõ dở');
    assert.ok(appRoot.querySelector('#prop-' + id), 'Đề xuất mới của hồi khác vẫn hiện');
    assert.strictEqual(find('#act-ai-' + id).disabled, false);
  });
  await check('rerun_does_not_write_into_other_item', async c => {
    onlyAct();
    const gate = deferred(); c.write = () => gate.promise;
    await c.units();
    find('#act-ai-' + planned).click(); await pause();
    await press(nth('Sửa rồi nhận', 1));
    put(fieldsBy('Nhận bản đã sửa')[1], 'Chữ cho mục cũ');
    sugByUnit[planned] = actSug({ created_at: 'lần 2' });
    gate.resolve(sugByUnit[planned]); await pause();
    await press(nth('Nhận bản đã sửa'));
    assert.strictEqual(c.writes.length, 1, 'Chữ sửa cho mục cũ không được ghi vào mục mới cùng số thứ tự');
    assert.strictEqual(fieldsBy('Nhận bản đã sửa')[1].value, 'Chữ cho mục cũ');
  });
  await check('running_survives_leaving', async c => {
    const gate = deferred(); c.write = () => gate.promise;
    await c.units();
    button('AI chia chặng', row()).click(); await pause();
    for (let i = 0; i < 2; i++) {
      assert.strictEqual(find('#act-ai-' + id).disabled, true);
      assert.strictEqual(text('#act-ai-' + id), 'Đang đề xuất…');
      assert.ok(text('.next').includes('AI đang đề xuất cho hồi 2'));
      await c.units();
    }
    sugByUnit[id] = actSug(); gate.resolve(sugByUnit[id]); await pause();
    assert.strictEqual(text('#act-ai-' + id), 'AI chia chặng');
    assert.ok(appRoot.querySelector('#prop-' + id));
  });
  await check('ai_fails_keeps_old', async c => {
    onlyAct(); c.write = down;
    await c.units();
    await press(find('#act-ai-' + planned));
    assert.strictEqual(find('#act-ai-' + planned).disabled, false);
    assert.strictEqual(pending(find('#prop-' + planned)).length, 5);
  });
  await check('ai_unusable', async c => {
    const none = { task: 'split_act', created_at: 'x', invalid_item_count: 3, stages: { stages: [], state: 'pending' }, cast: { state: 'pending' }, hidden_threads: [], no_longer_fits: [], act_revise: [] };
    sugByUnit = {};
    c.write = () => { sugByUnit = { [id]: none }; return none; };
    await c.units();
    await press(find('#act-ai-' + id));
    assert.ok(toasts.at(-1).msg.includes('AI trả 3 mục không dùng được'));
    assert.ok(!appRoot.querySelector('.pl-prop'));
    sugByUnit = { [id]: actSug({ invalid_item_count: 2 }) };
    await c.units();
    assert.ok(text('#prop-' + id).includes('AI trả 2 mục không dùng được'));
  });

  // ---- Gộp ----
  await check('merge_states', async c => {
    lone(id, { status: 'closed', consolidation_state: 'redo', summary: 'Bản tóm tắt cũ' });
    const gate = deferred(); c.write = () => gate.promise;
    await c.units();
    assert.ok(text('#act-' + id + '-h').includes('Cần gộp lại'));
    find('#act-cons-' + id).click(); await pause();
    for (let i = 0; i < 2; i++) {
      assert.ok(text('#act-' + id + '-h').includes('Đang gộp…'));
      assert.ok(row().textContent.includes('Bản tóm tắt cũ vẫn dùng tới khi bản mới xong.'));
      assert.ok(row().textContent.includes('Bản tóm tắt cũ'));
      assert.strictEqual(find('#act-cons-' + id).disabled, true);
      await c.units();
    }
    gate.resolve({ summary: 'Bản mới' }); await pause();
    c.write = () => { throw Object.assign(new Error('sai khuôn'), { code: 'er_ai_shape_twice' }); };
    await press(find('#act-cons-' + id));
    assert.ok(text('#act-' + id + '-h').includes('Gộp chưa được'));
    assert.ok(row().textContent.includes('Bản tóm tắt cũ vẫn giữ.'));
    assert.strictEqual(text('#act-cons-' + id).trim(), 'Thử gộp lại');
    assert.ok(!find('#act-cons-' + id).disabled);
    setUnit(id, { consolidation_state: 'done' }); c.write = () => ({});
    await press(find('#act-cons-' + id));
    assert.ok(text('#act-' + id + '-h').includes('Đã gộp'));
  });
  await check('merge_arc_states', async c => {
    const parent = lone(id, { status: 'closed', consolidation_state: 'done' });
    setUnit(parent, { status: 'closed', consolidation_state: 'none', summary: '' });
    await c.units();
    const box = () => find('#arc-' + parent).closest('.arc').textContent;
    assert.ok(box().includes('Chưa gộp arc này.'));
    const gate = deferred(); c.write = () => gate.promise;
    await menuOf(c, parent, 'Gộp arc');
    assert.ok(box().includes('Đang gộp…'));
    setUnit(parent, { consolidation_state: 'done', summary: 'Tóm tắt arc' });
    gate.resolve({ summary: 'Tóm tắt arc' }); await pause();
    assert.ok(box().includes('Tóm tắt arc'));
    find('#arc-more-' + parent).click();
    assert.ok(c.menu.some(m => m.label === 'Gộp lại arc'));
  });

  // ---- Mạch ngầm chính, theo trường máy chủ nay đã trả ----
  await check('close_lists_open_debts', async c => {
    const keep = DATA.foreshadows;
    const one = over => ({ ...structuredClone(keep[0]), weight: 'major', planned_plot_unit_id: id, ...over });
    DATA.foreshadows = [one({ id: 801, label: 'Còn mở', status: 'open' }), one({ id: 802, label: 'Giải một phần', status: 'partially' }),
      one({ id: 803, label: 'Giải rồi', status: 'resolved' }), one({ id: 804, label: 'Bỏ rồi', status: 'dropped' })];
    try {
      await c.units();
      button('Đóng hồi…', row()).click();
      const body = c.popup().bodyNode.textContent;
      assert.ok(body.includes('Hồi còn 2 mạch ngầm chính chưa giải: "Còn mở", "Giải một phần".'), body);
      assert.strictEqual(c.popup().actions.at(-1).label, 'Vẫn đóng hồi');
      assert.ok(row().closest('.arc').textContent.includes('Mạch ngầm chính chưa giải: 2'));
    } finally { DATA.foreshadows = keep; }
  });
"""

_PAYLOAD_FILE = Path(__file__).with_name("plot_ai_payloads_8c9.json")


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payloads: str, checks: str) -> None:
    source = base._NODE_SCRIPT
    start = source.index("  await check('act_guard'")
    end = source.index("  assert.ok(!failures.length")
    script = source[:start] + f"  const PAYLOADS = {payloads};\n" + _SETUP + checks + source[end:]
    monkeypatch.setattr(base, "_NODE_SCRIPT", script)
    base.test_ui_plot_8b8b(tmp_path)


def test_plot_ai_payloads_match_old_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payloads = json.loads(_PAYLOAD_FILE.read_text(encoding="utf-8"))
    _run(tmp_path, monkeypatch, json.dumps(payloads, ensure_ascii=False), _PAYLOAD_CASES)


def test_plot_ai_frame_and_states(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run(tmp_path, monkeypatch, "null", _CHECKS)
