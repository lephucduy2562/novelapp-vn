"""Kiểm thử 8c.10 phần 3: Lịch sử sửa (gom theo ngày, bộ lọc, mở từng dòng, khôi phục).

Dùng lại DOM giả của test_ui_world_8b8a và các hàm thao tác của test_ui_world_8c10.
"""

from __future__ import annotations

from pathlib import Path

from tests import test_ui_world_8c10 as world_ui

_SETUP = r"""
  let rows, chapters;
  const today = new Date(), at = (days, hour) => { const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() - days, hour, 5); return d.toISOString(); };
  const row = (id, target_table, field, before, after, more = {}) => ({ id, target_table, target_id: id, field, action: field ? 'update' : 'create', before, after, created_at: at(0, 9), restored_from_id: null,
    restored_from_created_at: null, target_title: null, target_position: null, before_title: null, after_title: null, restore_state: field ? 'ok' : null, ...more });
  apiMockHandler = async (url, opts) => {
    const method = opts.method || 'GET';
    if (method !== 'GET') {
      writes.push(clone({ url, method, body: opts.body ?? null })); await writeReply(url, method);
      const old = rows.find(r => r.id === opts.body.id); old.restore_state = 'same';
      rows.unshift({ ...clone(old), id: nextId++, action: 'restore', before: old.after, after: old.before, restored_from_created_at: old.created_at, created_at: at(0, 10), restore_state: 'ok' });
      return { target_table: old.target_table, target_id: old.target_id, field: old.field };
    }
    if (failGet && url.includes(failGet)) throw new Error('Tải hỏng');
    if (url === '/api/books') return [{ id: 1, title: 'Sách thử', deleted: 0 }];
    if (url.includes('/edit_history')) return clone(rows);
    if (url.includes('/overview')) return { chapters, acts: [{ chapters }] };
    return [];
  };
  const historyCheck = (name, run) => check(name, async () => {
    chapters = [{ id: 80, number: 8, has_text: true, title: 'Chương' }]; if (doc.getElementById('ui-dialog')) ctxObj._uiCloseDialog(false, false);
    rows = [
      row(9, 'lore_entry', 'content', 'Làng chài ven sông.', 'Làng chài ven biển, bốn chục nóc nhà.', { target_title: 'Làng Vạn' }),
      row(8, 'lore_entry', 'parent_id', -4, 2, { target_title: 'Kho thóc', after_title: 'Phe cũ', restore_state: 'trashed' }),
      row(7, 'lore_entry', null, null, { title: 'Chợ', content: '<b>Chợ</b> phiên' }, { target_title: 'Chợ', created_at: at(1, 21) }),
      row(6, 'fixed_fact', 'author_only', 0, 1, { target_title: 'Điều ba', target_position: 3, created_at: at(1, 20) }),
      row(5, 'fixed_fact', null, { content: 'Câu đã bỏ' }, null, { action: 'delete', target_title: 'Câu đã bỏ', created_at: at(1, 19) }),
      row(4, 'setting_profile', 'narrative_pov', 'first_person', 'third_limited', { created_at: at(400, 8), restore_state: 'same' }),
      row(3, 'setting_profile', 'pov_character_id', 5, null, { created_at: at(400, 7) }),
      row(2, 'setting_profile', 'calendar_kind', { calendar_kind: 'none' }, { calendar_kind: 'solar', calendar_start_date: '1971-08-03' }, { created_at: at(400, 6) }),
    ];
    await run();
  });
  const open = () => render('edit_history');
  const head = id => find(`#hs-${id}-h`);
  const dialog = () => doc.getElementById('ui-dialog');
  const confirm = () => button('Khôi phục', dialog());
  const restore = async id => { const old = appRoot.querySelectorAll('button[data-act="hs-open"]')[rows.findIndex(r => r.id === id)];
    if (old) { await press(old); await press(find('button[data-act="hs-restore"]', doc.getElementById('ui-drawer'))); } else { if (!appRoot.querySelector('#hs-r-' + id)) await press(head(id)); await press('#hs-r-' + id); } };
"""

# Chạy được cả trên mã ở 8af0e3c lẫn mã mới.
_PAYLOAD_CASE = r"""
  await historyCheck('gói khôi phục', async () => {
    await open(); for (const id of [9, 6, 3]) { await restore(id); await press(confirm()); }
    assert.deepStrictEqual(writes, [9, 6, 3].map(id => ({ url: '/api/books/1/edit_history/restore', method: 'POST', body: { id } })));
    await restore(2); await press(button('Thôi', dialog())); assert.strictEqual(writes.length, 3);
  });
"""

_CHECKS = r"""
  const counts = () => appRoot.querySelectorAll('[data-act="hf"]').map(b => b.textContent);
  const pressed = () => appRoot.querySelectorAll('[data-act="hf"]').filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.dataset.k);
  const filter = k => press(`[data-act="hf"][data-k="${k}"]`);
  const listed = () => appRoot.querySelectorAll('.pl-row').map(r => Number(r.id.slice(3)));
  const texts = id => ['.srow-t', '.srow-x', '.srow-r'].map(s => find('#hs-' + id + ' ' + s).textContent);
  const sides = id => find('#hs-' + id + ' .hs-two').querySelectorAll('p').map(p => p.textContent);
  const isOpen = id => head(id).getAttribute('aria-expanded') === 'true';
  const fail500 = () => { const e = new Error('Hỏng'); e.status = 500; throw e; };
  let release; const hold = () => { writeReply = () => new Promise(r => { release = r; }); };

  await historyCheck('gom theo ngày, mỗi lần sửa một dòng', async () => {
    await open(); const old = new Date(at(400, 8)); assert.deepStrictEqual(appRoot.querySelectorAll('.hs-day h2').map(h => h.textContent), ['Hôm nay', 'Hôm qua', `${old.getDate()}/${old.getMonth() + 1}/${old.getFullYear()}`]);
    assert.deepStrictEqual(appRoot.querySelectorAll('.hs-day').map(d => d.querySelectorAll('.pl-row').length), [2, 3, 3]); assert.deepStrictEqual(listed(), [9, 8, 7, 6, 5, 4, 3, 2]);
    assert.deepStrictEqual(texts(9), ['Làng Vạn', '"Làng chài ven sông." → "Làng chài ven biển, bốn chục nóc nhà."', 'Bạn sửa, 09:05Sổ thiết lập']); assert.deepStrictEqual(texts(8).slice(0, 2), ['Kho thóc', 'Mục cha: mục đã xóa hẳn → Phe cũ']);
    assert.deepStrictEqual(texts(7), ['Chợ', 'Thêm mới: <b>Chợ</b> phiên', 'Thêm mới, 21:05Sổ thiết lập']); assert.deepStrictEqual(texts(6), ['Điều số 3', 'Bí mật của tác giả: Tắt → Bật', 'Bạn sửa, 20:05Điều luôn đúng']);
    assert.deepStrictEqual(texts(5), ['Câu đã bỏ', 'Bỏ: Câu đã bỏ', 'Bỏ vào thùng rác, 19:05Điều luôn đúng']); assert.deepStrictEqual(texts(3), ['Người kể', 'mục đã xóa hẳn → Chưa chọn', 'Bạn sửa, 07:05Hồ sơ bối cảnh']);
    assert.deepStrictEqual(texts(2).slice(0, 2), ['Lịch', 'Không lịch → Dương lịch · 3/8/1971']); assert.strictEqual(appRoot.querySelectorAll('.hs-two').length, 0, 'Chưa bấm thì chưa thấy hai bản');
  });

  await historyCheck('bấm mới thấy hai bản, bấm lại thì khép', async () => {
    await open(); await press(head(9)); assert.deepStrictEqual(sides(9), ['Làng chài ven sông.', 'Làng chài ven biển, bốn chục nóc nhà.']); assert.strictEqual(find('#hs-9 .d-cut').textContent, 'sông.'); assert.strictEqual(find('#hs-9 .d-add').textContent, 'biển, bốn chục nóc nhà.');
    assert.deepStrictEqual(find('#hs-9 .hs-two').querySelectorAll('small').map(s => s.textContent), ['Nội dung, trước', 'Nội dung, sau']); assert.ok(find('#hs-9').textContent.includes('Chữ bỏ có gạch ngang'));
    await press(head(7)); assert.ok(isOpen(9) && isOpen(7)); assert.deepStrictEqual(sides(7), ['Chưa có', '<b>Chợ</b> phiên']); assert.ok(!find('#hs-7').textContent.includes('gạch ngang')); assert.ok(!appRoot.querySelector('#hs-r-7'));
    await press(head(5)); assert.deepStrictEqual(sides(5), ['Câu đã bỏ', 'Đã bỏ']); await press(head(9)); assert.ok(!isOpen(9)); await press(head(9)); assert.strictEqual(find('#hs-9').querySelectorAll('.hs-two').length, 1); assert.strictEqual(doc.activeElement.id, 'hs-9-h');
  });

  await historyCheck('bộ lọc: số đếm, giữ dòng đang mở, trống', async () => {
    await open(); assert.deepStrictEqual(counts(), ['Tất cả 8', 'Hồ sơ bối cảnh 3', 'Điều luôn đúng 2', 'Sổ thiết lập 3']); await press(head(9)); await filter('fixed_fact'); assert.deepStrictEqual(listed(), [6, 5]); assert.deepStrictEqual(pressed(), ['fixed_fact']);
    assert.strictEqual(doc.activeElement.dataset.k, 'fixed_fact'); await filter('setting_profile'); assert.deepStrictEqual(listed(), [4, 3, 2]); await filter('lore_entry'); assert.deepStrictEqual(listed(), [9, 8, 7]); assert.ok(isOpen(9)); assert.strictEqual(sides(9).length, 2); await filter('all'); assert.strictEqual(listed().length, 8);
    rows = rows.filter(r => r.target_table !== 'fixed_fact'); await open(); await filter('fixed_fact'); assert.ok(has('Chưa có lần sửa nào ở phần này.')); assert.strictEqual(counts()[2], 'Điều luôn đúng 0');
  });

  await historyCheck('chưa có lần sửa nào; lời nhắc cuối trang', async () => {
    await open(); assert.ok(has('Lịch sử sửa hồ sơ của từng nhân vật')); await press(button('Mở Sổ đã đổi')); assert.strictEqual(wentTo, '#/chapters/80/findings/ledger_changes'); assert.ok(find('.w-next-slot').textContent.includes('Khôi phục một bản cũ cũng là một lần sửa'));
    rows = []; chapters = []; await open(); assert.ok(has('Chưa có lần sửa nào.') && find('.w-next-slot').textContent.includes('Chưa có lần sửa nào.')); assert.ok(find('.hs-filters').hidden); assert.ok(has('Nơi chốn do Biên niên') && !has('Mở Sổ đã đổi'));
  });

  await historyCheck('từ Sổ thiết lập sang thì lọc sẵn, chỉ lần ấy', async () => {
    ctxObj._worldOpenHistory('lore_entry'); assert.strictEqual(wentTo, '#/world/edit_history'); await open(); assert.deepStrictEqual(pressed(), ['lore_entry']); assert.deepStrictEqual(listed(), [9, 8, 7]); await open(); assert.deepStrictEqual(pressed(), ['all']);
  });

  await historyCheck('khôi phục: hỏi trước, xong thì thêm một dòng', async () => {
    await open(); await restore(9); assert.ok(dialog().textContent.includes('Khôi phục bản trước của "Làng Vạn"?') && dialog().textContent.includes('Sổ thiết lập "Làng Vạn" trở về như trước lần sửa lúc 09:05 hôm nay.') && dialog().textContent.includes('Bản đang dùng vẫn còn trong lịch sử'));
    await press(confirm()); assert.ok(dialog().hidden); assert.strictEqual(said(), 'Đã khôi phục. Lần khôi phục này cũng có trong lịch sử.'); assert.deepStrictEqual(listed().slice(0, 2), [900, 9]); assert.ok(texts(900)[2].startsWith('Khôi phục bản ')); assert.strictEqual(counts()[0], 'Tất cả 9');
    assert.ok(isOpen(9)); assert.strictEqual(doc.activeElement.id, 'hs-r-9'); assert.strictEqual(find('#hs-r-9').getAttribute('aria-disabled'), 'true'); assert.ok(find('#hs-9').textContent.includes('Bản trước này giống bản đang dùng. Không có gì để khôi phục.'));
    await press('#hs-r-9'); assert.ok(dialog().hidden); assert.strictEqual(writes.length, 1); await press(head(8)); assert.ok(find('#hs-8').textContent.includes('Mục này đang ở thùng rác. Lấy lại mục trước')); await press('#hs-r-8'); assert.strictEqual(writes.length, 1); assert.ok(dialog().hidden);
  });

  await historyCheck('khôi phục: lỗi 500, mục cha không còn, chậm mà bấm nhiều lần', async () => {
    await open(); await restore(9); writeReply = fail500; await press(confirm()); assert.ok(!dialog().hidden && find('.msg.err', dialog())); assert.ok(!confirm().disabled); assert.strictEqual(listed().length, 8);
    writeReply = () => { const e = new Error('x'); e.code = 'hs_restore_parent_gone'; e.status = 400; throw e; }; await press(confirm()); assert.strictEqual(dialog().querySelectorAll('.msg.err').length, 1); assert.ok(dialog().textContent.includes('Mục cha cũ không còn dùng được.'));
    hold(); const b = confirm(); b.click(); assert.ok(b.disabled && button('Thôi', dialog()).disabled, 'Khóa ngay từ lần bấm đầu'); await settle(); assert.strictEqual(writes.length, 3); release(); await settle(); assert.ok(dialog().hidden); assert.strictEqual(listed().length, 9);
  });

  await historyCheck('đóng hộp lúc đang gửi: không đóng nhầm hộp khác, lỗi vẫn được báo', async () => {
    await open(); await restore(9); hold(); await press(confirm()); ctxObj._uiCloseDialog(true, true); await restore(6); release(); await settle(); assert.ok(!dialog().hidden && dialog().textContent.includes('Điều số 3')); assert.strictEqual(listed().length, 9); ctxObj._uiCloseDialog(true, true);
    writeReply = async () => { await new Promise(r => { release = r; }); fail500(); }; await restore(6); await press(confirm()); ctxObj._uiCloseDialog(true, true); const n = toasts.length; release(); await settle(); assert.strictEqual(toasts.length, n + 1); assert.strictEqual(toasts.at(-1).opts, true);
  });

  await historyCheck('đã khôi phục mà tải lại hỏng', async () => {
    await open(); failGet = '/edit_history'; await restore(9); await press(confirm()); assert.ok(dialog().hidden && has('Chưa tải được bản mới của danh sách.')); assert.strictEqual(listed().length, 8); await press(button('Tải lại')); assert.ok(appRoot.contains(doc.activeElement) && doc.activeElement.textContent === 'Tải lại');
    failGet = ''; await press(button('Tải lại')); assert.ok(!has('Chưa tải được bản mới')); assert.strictEqual(listed().length, 9); assert.strictEqual(doc.activeElement.dataset.k, 'all'); assert.strictEqual(writes.length, 1);
  });
"""


def test_restore_payload_matches_old_app(tmp_path: Path) -> None:
    """Khôi phục mỗi loại gửi đúng gói như trước 8c.10; bấm Thôi thì không gửi."""
    world_ui._run(_SETUP + _PAYLOAD_CASE, tmp_path)


def test_history_rows_filters_and_restore(tmp_path: Path) -> None:
    """Gom theo ngày, bộ lọc, hai bản, khôi phục, lỗi mạng và con trỏ."""
    world_ui._run(_SETUP + _CHECKS, tmp_path)
