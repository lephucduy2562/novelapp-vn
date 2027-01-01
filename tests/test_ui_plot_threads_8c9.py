"""Kiểm thử 8c.9 phần 4: danh sách, dải vạch, gói gửi và chữ đang gõ ở Tuyến truyện.

Dùng lại DOM giả và dữ liệu của test_ui_plot_8b8b, chỉ thay các ca kiểm ở cuối.
Gói gửi trong plot_thread_payloads_8c9.json được ghi từ mã ở 0cb9486, trước khi sửa phần này.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_ui_plot_8b8b as base

_SETUP = r"""
  const clone = x => JSON.parse(JSON.stringify(x));
  const blank = clone(DATA.plotThreads[0]);
  const thread = (tid, over = {}) => ({ ...blank, id: tid, title: 'Tuyến ' + tid, parent_id: null, position: 1,
    status: 'active', level: 'sub', stakes: 'medium', question: '', content: '', source: 'user', deleted: 0,
    deleted_with_parent: 0, opened_chapter_number: null, closed_chapter_number: null,
    last_progress_chapter_number: null, progress_chapter_numbers: [], ...over });
  const line = tid => find('#pt-' + tid);
  const put = type;
  const press = async target => { target.click(); await pause(); };
  const act = (tid, label) => press(button(label, line(tid)));
  const okConfirm = c => { c.discard = true; };
  const menuOf = async (c, tid, label) => {
    line(tid).querySelectorAll('button').find(b => b.dataset.act === 'th-menu').click();
    const item = c.menu.find(m => m.label.startsWith(label));
    assert.ok(item, label);
    assert.ok(!item.disabledReason, item.disabledReason);
    item.onSelect();
    await pause();
  };
  const set = (...items) => { threadsState = items; healthState = { ...clone(DATA.threadHealth), overdue: [], dormant: [], warnings: [] }; };
  const tree = () => set(
    thread(701, { level: 'main', question: 'Ai giữ đê?', content: 'Kể chuyện giữ đê.', opened_chapter_number: 2, closed_chapter_number: 9, position: 1 }),
    thread(702, { parent_id: 701, position: 1 }), thread(703, { parent_id: 701, position: 2, status: 'planned' }),
    thread(704, { position: 2 }), thread(705, { position: 3, status: 'done' }), thread(706, { position: 4, status: 'dropped' }),
    thread(707, { position: 0, deleted: 1 }), thread(708, { position: 0, parent_id: 707, deleted: 1, deleted_with_parent: 1 }));
  const down = () => { const e = new Error('Máy chủ lỗi'); e.resolved = true; throw e; };
  const net = () => { const e = new TypeError('Failed to fetch'); e.resolved = true; throw e; };
"""

# Chạy được cả trên mã cũ lẫn mã mới, vì chỉ tìm nút theo chữ.
_PAYLOAD_CASES = r"""
  const recorded = {};
  const scenario = async (name, run) => check('payload_' + name, async c => {
    tree(); c.write = () => ({ id: 799 });
    await c.threads();
    await run(c);
    recorded[name] = clone(c.writes.map(({ url, method, body }) => ({ url, method, body })));
    if (PAYLOADS) assert.deepStrictEqual(recorded[name], PAYLOADS[name], name);
  });
  const send = async () => { submit(find('form.pt-form')); await pause(); };
  const pickIn = async label => press(button(label, find('form.pt-form')));
  const fill = async prefix => {
    put('#' + prefix + '-t', '  Tuyến <b>mới</b> '); put('#' + prefix + '-q', ' Đi đâu? '); put('#' + prefix + '-n', 'Dòng một\nDòng hai');
    await pickIn('Đang viết'); await pickIn('Chính'); await pickIn('Cao');
  };
  await scenario('add_defaults', async () => { await add('Thêm tuyến'); put('#pt-add-t', 'Chỉ có tên'); await send(); });
  await scenario('add_full', async () => { await add('Thêm tuyến'); await fill('pt-add'); put('#pt-add-o', ' 3 '); put('#pt-add-c', '12'); await send(); });
  await scenario('add_one_chapter', async () => { await add('Thêm tuyến'); put('#pt-add-t', 'A'); put('#pt-add-c', '12'); await send(); });
  await scenario('add_bad', async () => {
    await add('Thêm tuyến'); await send();
    put('#pt-add-t', 'x'.repeat(201)); await send();
    put('#pt-add-t', 'A'); put('#pt-add-o', '0'); await send();
    put('#pt-add-o', ''); put('#pt-add-c', '2.5'); await send();
    put('#pt-add-c', ''); put('#pt-add-q', 'x'.repeat(1001)); await send();
    put('#pt-add-q', ''); put('#pt-add-n', 'x'.repeat(10001)); await send();
    put('#pt-add-n', 'x'.repeat(10000)); await send();
  });
  await scenario('add_child', async () => { await act(704, 'Tuyến con'); put('#pt-add-t', 'Con'); await send(); });
  await scenario('edit_untouched', async () => { await act(701, 'Sửa'); await send(); });
  await scenario('edit_full', async () => {
    await act(701, 'Sửa'); await fill('pt-e-701'); put('#pt-e-701-o', ''); put('#pt-e-701-c', '15');
    await pickIn('Đã xong'); await send();
  });
  await scenario('edit_parent', async () => {
    await act(702, 'Sửa');
    const parent = find('#pt-e-702-p'); parent.value = '704'; parent.dispatchEvent({ type: 'change' }); await send();
  });
  await scenario('edit_to_root', async () => {
    await act(702, 'Sửa');
    const parent = find('#pt-e-702-p'); parent.value = ''; parent.dispatchEvent({ type: 'change' }); await send();
  });
  await scenario('done', async () => { await act(704, 'Đánh dấu đã xong'); await toasts.at(-1).opts.onUndo(); await pause(); });
  await scenario('done_planned', async () => { await act(703, 'Đánh dấu đã xong'); await toasts.at(-1).opts.onUndo(); await pause(); });
  await scenario('pause', async c => { await menuOf(c, 704, 'Tạm gác'); await toasts.at(-1).opts.onUndo(); await pause(); });
  await scenario('up', c => menuOf(c, 704, 'Đưa lên'));
  await scenario('down', c => menuOf(c, 702, 'Đưa xuống'));
  await scenario('trash_leaf', async c => { await menuOf(c, 704, 'Bỏ vào thùng rác'); await toasts.at(-1).opts.onUndo(); await pause(); });
  await scenario('trash_branch', async c => {
    await menuOf(c, 701, 'Bỏ vào thùng rác');
    assert.strictEqual(c.writes.length, 0, 'Từ chối thì không gửi');
    assert.ok(c.question().body.includes('2 tuyến con'), c.question().body);
    okConfirm(c); await menuOf(c, 701, 'Bỏ vào thùng rác');
  });
  await scenario('reopen_done', () => act(705, 'Mở lại'));
  await scenario('reopen_paused', () => act(706, 'Mở lại'));
  await scenario('restore', () => press(button('Lấy lại')));
  await scenario('purge', async c => {
    await press(button('Xóa hẳn')); assert.strictEqual(c.writes.length, 0);
    okConfirm(c); await press(button('Xóa hẳn'));
  });
  if (!PAYLOADS) console.log('PAYLOADS' + JSON.stringify(recorded));
"""

_CHECKS = r"""
  const order = () => appRoot.querySelectorAll('.pl-row').map(r => r.id).filter(x => /^pt-\d+$/.test(x));
  const level = tid => Number(line(tid).style['--tree-level'] || 0);
  const noteOf = tid => find('.srow-x', line(tid)).textContent;
  const isOpen = tid => line(tid).classList.contains('is-open');
  const health = over => { healthState = { ...healthState, ...over }; };
  const late = tid => ({ plot_thread_id: tid, title: 'Tuyến ' + tid, level: 'sub', closed_chapter_number: 4 });
  const asleep = (tid, level = 'sub') => ({ plot_thread_id: tid, title: 'Tuyến ' + tid, level, rest_chapters: 9 });
  const marks = root => root.querySelectorAll('rect').filter(r => r.getAttribute('data-ch')).map(r => Number(r.getAttribute('data-ch')));

  // ---- Thứ tự, nhóm, cây ----
  await check('order_and_groups', async c => {
    vm.runInContext('_ptExpandedIds.clear(); _ptRestExpanded = false', vmCtx);
    set(thread(1), thread(2, { level: 'main' }), thread(3, { status: 'done', closed_chapter_number: 6 }), thread(4), thread(5, { status: 'dropped' }),
      thread(6, { status: 'planned' }), thread(7), thread(8, { deleted: 1 }), thread(9, { parent_id: 8, deleted: 1, deleted_with_parent: 1 }));
    health({ overdue: [late(7), late(4)], dormant: [asleep(4), asleep(2, 'main'), asleep(3)] });
    await c.threads();
    assert.deepStrictEqual(order(), ['pt-7', 'pt-4', 'pt-2', 'pt-1', 'pt-6', 'pt-3', 'pt-5']);
    for (const n of [1, 2, 3, 4, 5, 6, 7]) assert.ok(!isOpen(n), 'Bấm mới mở: ' + n);
    assert.ok(appRoot.textContent.includes('Cần để ý (3)') && appRoot.textContent.includes('Đang tiến bình thường (2)'));
    assert.ok(find('#pt-rest-h').textContent.includes('Đã xong, tạm gác, thùng rác (3)'));
    assert.strictEqual(find('#pt-rest-h').getAttribute('aria-expanded'), 'false');
    for (const n of [3, 5, 8]) assert.ok(find('#pt-rest').contains(line(n)), String(n));
    assert.ok(!appRoot.querySelector('#pt-9'), 'Con đi cùng cha không thành dòng riêng');
    assert.ok(noteOf(3).includes('Đã xong ở chương 6') && noteOf(5).includes('Tạm gác') && noteOf(6).includes('Dự định'));
    assert.ok(find('.srow-r', line(4)).textContent.includes('quá chương đóng 4') && find('.srow-r', line(4)).textContent.includes('9 chương chưa tiến'));
    find('.next button').click(); await pause();
    assert.ok(isOpen(7)); assert.strictEqual(doc.activeElement.id, 'pt-7-h');
  });
  await check('deep_tree', async c => {
    set(thread(1), thread(2, { parent_id: 1 }), thread(3, { parent_id: 2 }), thread(4, { parent_id: 3 }), thread(5, { parent_id: 4 }), thread(6));
    await c.threads();
    assert.deepStrictEqual(order(), ['pt-1', 'pt-2', 'pt-3', 'pt-4', 'pt-5', 'pt-6']);
    assert.deepStrictEqual([1, 2, 3, 4, 5, 6].map(level), [0, 1, 2, 3, 4, 0]);
    for (const n of [1, 2, 3, 4]) assert.ok(!button('Tuyến con', line(n)).getAttribute('aria-disabled'), 'Tầng ' + n + ' còn thêm được tuyến con');
    assert.strictEqual(button('Tuyến con', line(5)).getAttribute('aria-disabled'), 'true');
    assert.ok(line(5).textContent.includes('Cây tuyến sâu tối đa 5 tầng.'));
  });
  await check('parent_elsewhere', async c => {
    set(thread(1, { status: 'done' }), thread(2, { parent_id: 1 }), thread(3, { parent_id: 2 }), thread(4, { deleted: 1 }), thread(5, { parent_id: 4 }),
      thread(6, { parent_id: 7 }), thread(7), thread(8, { parent_id: 7, status: 'dropped' }), thread(9, { parent_id: 4, deleted: 1 }));
    health({ overdue: [late(7)] });
    await c.threads();
    assert.deepStrictEqual(order(), ['pt-7', 'pt-2', 'pt-3', 'pt-5', 'pt-6', 'pt-1', 'pt-8']);
    assert.ok(noteOf(2).includes('Tuyến cha: Tuyến 1')); assert.strictEqual(level(2), 0);
    assert.strictEqual(level(3), 1); assert.ok(!noteOf(3).includes('Tuyến cha'));
    assert.ok(noteOf(5).includes('Tuyến cha: Tuyến 4 (thùng rác)'), 'Tuyến có cha ở thùng rác vẫn phải hiện');
    assert.ok(noteOf(6).includes('Tuyến cha: Tuyến 7') && noteOf(8).includes('Tuyến cha: Tuyến 7'));
    assert.ok(line(9).textContent.includes('Tuyến cha: Tuyến 4'));
    assert.strictEqual(button('Lấy lại', line(9)).getAttribute('aria-disabled'), 'true');
    await press(button('Tuyến 1', line(2)));
    assert.strictEqual(doc.activeElement.id, 'pt-1-h');
    assert.strictEqual(find('#pt-rest-h').getAttribute('aria-expanded'), 'true');
    await press(button('Tuyến 2', line(1)));
    assert.strictEqual(doc.activeElement.id, 'pt-2-h');
    await press(button('Tuyến 4', line(5)));
    assert.ok(line(4).contains(doc.activeElement));
  });
  await check('empty', async c => {
    set(); await c.threads();
    assert.ok(appRoot.textContent.includes('Chưa có tuyến truyện nào.'));
    assert.ok(!appRoot.querySelector('.pt-legend') && !appRoot.querySelector('#pt-rest'));
  });

  // ---- Dải vạch ----
  await check('strip_marks', async c => {
    set(thread(1, { progress_chapter_numbers: [1, 3, 300] }), thread(2));
    c.overview.progress_counts = { planned_total_chapters: 300 };
    await c.threads();
    for (const root of [find('#pt-1-h'), find('.thr-strip', line(1))]) {
      assert.deepStrictEqual(marks(root), [1, 3, 300]);
      for (const bar of root.querySelectorAll('rect').filter(r => r.getAttribute('data-ch'))) {
        const x = Number(bar.getAttribute('x')), w = Number(bar.getAttribute('width'));
        assert.ok(x >= 0 && x + w <= 900.001, 'Vạch nằm trong dải');
        const at = (Number(bar.getAttribute('data-ch')) - 1) * 3 + 1;
        assert.ok(at >= x - 0.001 && at <= x + w + 1, 'Vạch đúng chỗ chương ấy');
      }
    }
    assert.ok(Number(find('.o', find('#pt-1-h')).getAttribute('width')) / 900 * 220 >= 1.3, 'Sách dài vẫn thấy vạch');
    assert.strictEqual(find('.strip', find('#pt-1-h')).getAttribute('aria-label'), 'Có ở chương 1, 3, 300.');
    assert.strictEqual(find('.strip', find('#pt-2-h')).getAttribute('aria-label'), 'Chưa có dàn ý nào nhắc tới tuyến này.');
    assert.ok(find('.pt-legend').textContent.includes('Mỗi vạch cao là một chương có dàn ý nhắc tới tuyến, hoặc là chương gần nhất mà tuyến có tiến.'));
  });
  await check('act_bar', () => {
    const cells = meta => ctxObj._ptBuildActBarTable({ writtenSet: new Set(), ...meta });
    const show = table => table.querySelectorAll('td').map(td => [td.textContent, Number(td.getAttribute('colspan'))]);
    assert.deepStrictEqual(show(cells({ total: 20, acts: [{ n: 2, from: 11, to: 15 }, { n: 1, from: 3, to: 10 }] })), [['', 2], ['Hồi 1', 8], ['Hồi 2', 5], ['', 5]]);
    assert.deepStrictEqual(show(cells({ total: 100, acts: [{ n: 7, from: 1, to: 5 }, { n: 8, from: 4, to: 100 }] })), [['7', 5], ['Hồi 8', 95]]);
    assert.strictEqual(cells({ total: 5, acts: [] }), null);
  });

  // ---- Bấm hai lần ----
  const twice = async (c, target) => {
    const gate = deferred(); c.write = () => gate.promise; c.discard = true;
    target.click(); target.click(); await pause(); gate.resolve({ id: 799 }); await pause();
    assert.strictEqual(c.writes.length, 1);
  };
  for (const [name, target] of [['done', () => button('Đánh dấu đã xong', line(704))], ['reopen', () => button('Mở lại', line(705))],
    ['restore', () => button('Lấy lại')], ['purge', () => button('Xóa hẳn')]]) {
    await check('double_' + name, async c => { tree(); await c.threads(); await twice(c, target()); });
  }
  for (const label of ['Tạm gác', 'Đưa lên', 'Bỏ vào thùng rác']) await check('double_' + label, async c => {
    tree(); await c.threads();
    line(704).querySelectorAll('button').find(b => b.dataset.act === 'th-menu').click();
    const item = c.menu.find(m => m.label === label);
    await twice(c, { click: () => item.onSelect() });
  });
  for (const mode of ['add', 'edit']) await check('double_save_' + mode, async c => {
    tree(); await c.threads();
    if (mode === 'add') { await add('Thêm tuyến'); put('#pt-add-t', 'Mưa'); } else await act(704, 'Sửa');
    const form = find('form.pt-form');
    await twice(c, { click: () => submit(form) });
    assert.ok(!appRoot.querySelector('form.pt-form'));
  });

  // ---- Lưu hỏng, rời màn ----
  for (const [name, broken] of [['500', down], ['mat_mang', net]]) for (const mode of ['add', 'edit']) {
    await check('draft_kept_' + mode + '_' + name, async c => {
      tree(); await c.threads();
      if (mode === 'add') await add('Thêm tuyến'); else await act(704, 'Sửa');
      const p = mode === 'add' ? '#pt-add' : '#pt-e-704';
      put(p + '-t', 'Gõ dở'); put(p + '-n', 'Nội dung gõ dở');
      c.write = broken;
      submit(find('form.pt-form')); await pause();
      assert.strictEqual(find(p + '-t').value, 'Gõ dở'); assert.strictEqual(find(p + '-n').value, 'Nội dung gõ dở');
      assert.strictEqual(doc.activeElement.id, (p + '-n').slice(1));
      assert.ok(!button('Lưu', find('form.pt-form')).disabled);
      assert.strictEqual(await c.leave(), false, 'Đổi thẻ hay bấm Lùi phải hỏi');
      c.write = null;
      submit(find('form.pt-form')); await pause();
      assert.strictEqual(c.writes.length, 2); assert.strictEqual(await c.leave(), true);
    });
    if (mode === 'edit') await check('action_fails_' + name, async c => {
      tree(); await c.threads(); c.write = broken;
      await act(704, 'Đánh dấu đã xong').catch(() => {});
      assert.ok(button('Đánh dấu đã xong', line(704)));
      assert.ok(!find('#pt-rest').contains(line(704)));
    });
  }
  await check('other_action_keeps_draft', async c => {
    tree(); await c.threads(); await act(701, 'Sửa');
    const field = put('#pt-e-701-n', 'Đang gõ'); field.selectionStart = field.selectionEnd = 3;
    await act(704, 'Đánh dấu đã xong');
    assert.strictEqual(find('#pt-e-701-n').value, 'Đang gõ');
    assert.strictEqual(doc.activeElement.id, 'pt-e-701-n');
  });

  // ---- Ghi được mà tải lại hỏng ----
  await check('saved_but_reload_failed', async c => {
    tree(); c.write = () => ({ id: 799 }); await c.threads(); c.fail = '/plot_thread_health'; c.discard = true;
    await add('Thêm tuyến'); put('#pt-add-t', 'Mưa'); submit(find('form.pt-form')); await pause();
    assert.ok(!appRoot.querySelector('form.pt-form'), 'Đã lưu thì hộp phải đóng');
    assert.ok(line(799).textContent.includes('Mưa'), 'Tuyến vừa tạo phải hiện');
    await act(704, 'Đánh dấu đã xong');
    assert.ok(!line(704).querySelectorAll('button').some(b => b.textContent.trim() === 'Đánh dấu đã xong'));
    await menuOf(c, 701, 'Bỏ vào thùng rác');
    assert.ok(!appRoot.querySelector('#pt-701-h') && !appRoot.querySelector('#pt-702'), 'Cả nhánh rời danh sách');
    await press(button('Lấy lại', line(701)));
    for (const n of [701, 702, 703]) assert.ok(find('#pt-' + n + '-h'));
    await press(button('Xóa hẳn', line(707)));
    assert.ok(!appRoot.querySelector('#pt-707') && !appRoot.querySelector('#pt-708'));
    await menuOf(c, 702, 'Đưa xuống');
    assert.ok(order().indexOf('pt-703') < order().indexOf('pt-702'));
    assert.strictEqual(c.writes.length, 6);
    assert.ok(appRoot.textContent.includes('Đang hiện bản lúc'));
  });

  // ---- Con trỏ ----
  await check('focus_after', async c => {
    tree(); c.write = (url, o) => { if (o.body?.status) threadsState = threadsState.map(t => t.id === 704 ? { ...t, status: o.body.status } : t); return { id: 799 }; };
    await c.threads(); await act(701, 'Tuyến con');
    assert.strictEqual(doc.activeElement.id, 'pt-add-t');
    doc.activeElement = null; // trình duyệt thật bỏ con trỏ khi ô rời khỏi trang
    button('Thôi', find('form.pt-form')).click(); await pause();
    assert.strictEqual(doc.activeElement.id, 'pt-sub-701');
    await act(704, 'Sửa'); doc.activeElement = null; submit(find('form.pt-form')); await pause();
    assert.strictEqual(doc.activeElement.id, 'pt-704-h');
  });
  // ---- Việc tiếp theo, nhãn, lỗi tại ô ----
  await check('next_line', async c => {
    const say = async (part, tid) => {
      await c.threads();
      assert.ok(find('.next').textContent.includes(part), part + ' <> ' + find('.next').textContent);
      if (tid) { await press(find('.next button')); assert.strictEqual(doc.activeElement.id, 'pt-' + tid + '-h'); }
    };
    const many = (k, level) => Array.from({ length: k }, (_, i) => thread(i + 1, { level }));
    set(thread(1), thread(2, { level: 'main' })); health({ overdue: [late(1)], dormant: [asleep(2, 'main')] }); await say('Tuyến 1', 1);
    set(thread(1), thread(2, { level: 'main' })); health({ dormant: [asleep(1), asleep(2, 'main')] }); await say('Tuyến 2', 2);
    set(...many(4, 'main')); await say('4 tuyến chính'); assert.ok(find('.pl-pad').textContent.includes('nên không quá 3'));
    set(...many(9, 'sub')); await say('9 tuyến phụ'); assert.ok(find('.pl-pad').textContent.includes('nên không quá 8'));
    set(thread(1)); health({ dormant: [asleep(1)] }); await say('Tuyến 1', 1);
    set(); await say('tuyến');
    set(thread(1)); await say('');
    await act(1, 'Sửa'); assert.ok(find('.next').textContent.includes('Tuyến 1'));
  });
  await check('labels', async c => {
    set(thread(1, { source: 'ai', level: 'main', question: '', content: 'x'.repeat(2000), opened_chapter_number: 2, closed_chapter_number: 30 }));
    await c.threads();
    assert.ok(noteOf(1).includes('Chính') && noteOf(1).includes('AI đề xuất') && noteOf(1).includes('chưa lên trang'));
    assert.ok(line(1).textContent.includes('Chưa ghi câu hỏi của tuyến.'));
    assert.ok(line(1).textContent.includes('2') && line(1).textContent.includes('30'));
    assert.ok(button('Xem thêm', line(1)));
  });
  await check('parent_choices', async c => {
    set(thread(1), thread(2, { parent_id: 1 }), thread(3, { parent_id: 2 }), thread(4, { parent_id: 3 }), thread(5, { parent_id: 4 }), thread(6), thread(7, { parent_id: 6 }), thread(8, { deleted: 1 }));
    await c.threads(); await act(6, 'Sửa');
    const values = find('#pt-e-6-p').querySelectorAll('option').map(o => String(o.value));
    assert.deepStrictEqual(values, ['', '1', '2', '3'], 'Bỏ chính nó, con cháu, tuyến ở thùng rác và chỗ làm cây quá 5 tầng');
  });
  await check('server_field_errors', async c => {
    tree(); await c.threads(); await act(704, 'Sửa');
    const form = find('form.pt-form');
    for (const [code, part] of [['er_parent_loop', 'Không chọn được tuyến cha'], ['th_depth', 'sâu tối đa 5 tầng'], ['er_trashed', 'tuyến cha'],
      ['th_title_long', 'tối đa 200'], ['th_q_long', 'tối đa 1.000'], ['th_content_long', 'tối đa 10.000'], ['th_ch_invalid', 'số nguyên từ 1']]) {
      c.write = () => { const e = new Error(code); e.code = code; e.resolved = true; throw e; };
      submit(form); await pause();
      const shown = form.querySelectorAll('.f-error').map(e => e.textContent).filter(Boolean);
      assert.ok(shown.some(x => x.toLowerCase().includes(part.toLowerCase())), code + JSON.stringify(shown));
    }
    c.discard = true;
  });
"""

_PAYLOAD_FILE = Path(__file__).with_name("plot_thread_payloads_8c9.json")


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payloads: str, checks: str) -> None:
    source = base._NODE_SCRIPT
    start = source.index("  await check('act_guard'")
    end = source.index("  assert.ok(!failures.length")
    script = source[:start] + f"  const PAYLOADS = {payloads};\n" + _SETUP + checks + source[end:]
    monkeypatch.setattr(base, "_NODE_SCRIPT", script)
    base.test_ui_plot_8b8b(tmp_path)


def test_thread_payloads_match_old_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payloads = json.loads(_PAYLOAD_FILE.read_text(encoding="utf-8"))
    _run(tmp_path, monkeypatch, json.dumps(payloads, ensure_ascii=False), _PAYLOAD_CASES)


def test_thread_list_and_states(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run(tmp_path, monkeypatch, "null", _CHECKS)
