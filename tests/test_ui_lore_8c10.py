"""Kiểm thử 8c.10 phần 2: Sổ thiết lập (cây mục, bốn bộ lọc, nội dung, biểu mẫu, thùng rác).

Dùng lại DOM giả của test_ui_world_8b8a và các hàm thao tác của test_ui_world_8c10.
Gói gửi trong lore_entry_payloads_8c10.json được ghi từ mã ở 8af0e3c, trước khi sửa phần này.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests import test_ui_world_8c10 as world_ui

_PAYLOADS = Path(__file__).with_name("lore_entry_payloads_8c10.json")

_SETUP = r"""
  // Cây: 1 Địa danh > 2 Làng Vạn > 3 Bến Đò > 4 Lều > 5 Bếp (tầng năm); 6 Kho thóc; 7 Bí mật; 8 Xóm mới (Biên niên, chương 8)
  const recorded = {};
  let entries, latest;
  const row = (id, parent_id, title, content = '', more = {}) => ({ id, book_id: 1, parent_id, title, content, always_include: 0, author_only: 0, deleted: 0, deleted_with_parent: 0,
    deleted_at: null, last_edited_at: null, chronicle_chapter_number: null, chronicle_chapter_id: null, ...more });
  const under = id => entries.filter(e => e.parent_id === id).flatMap(e => [e, ...under(e.id)]);
  const entry = id => entries.find(e => e.id === id);
  const serveLore = (url, method, body) => {
    if (url.endsWith('/lore_entries')) { const e = row(nextId++, null, '', '', body); entries.push(e); return clone(e); }
    const e = entry(Number(/lore_entries\/(\d+)/.exec(url)[1]));
    if (url.endsWith('/purge')) { const gone = [e, ...under(e.id)]; entries = entries.filter(x => !gone.includes(x)); }
    else if (url.endsWith('/undelete')) { e.deleted = 0; const back = id => entries.filter(x => x.parent_id === id && x.deleted_with_parent).forEach(x => { x.deleted = x.deleted_with_parent = 0; back(x.id); }); back(e.id); }
    else if (method === 'DELETE') { e.deleted = 1; e.deleted_at = '2026-12-20T10:00:00Z'; under(e.id).filter(x => !x.deleted).forEach(x => { x.deleted = x.deleted_with_parent = 1; }); }
    else Object.assign(e, body, { last_edited_at: '2026-12-20T10:00:00Z' });
    return clone(e);
  };
  apiMockHandler = async (url, opts) => {
    const method = opts.method || 'GET';
    if (method !== 'GET') { writes.push(clone({ url, method, body: opts.body ?? null })); await writeReply(url, method); return serveLore(url, method, opts.body); }
    if (failGet && url.includes(failGet)) throw new Error('Tải hỏng');
    if (url === '/api/books') return [{ id: 1, title: 'Sách thử', deleted: 0 }];
    if (url.includes('/overview')) return { chapters: [{ id: 80, number: latest, has_text: true, title: 'Chương' }], acts: [{ chapters: [{ id: 80, number: latest, has_text: true }] }] };
    if (url.includes('/lore_entries')) return clone(entries);
    return [];
  };
  const loreCheck = (name, run) => check(name, async () => {
    latest = 8; loc.hash = '#/world/lore_entries'; vm.runInContext("_LORE_OPEN_BRANCH_IDS.clear(); _loreSearchQuery = ''; if (typeof _loreFilter !== 'undefined') _loreFilter = ''", vmCtx);
    entries = [row(1, null, 'Địa danh'), row(2, 1, 'Làng Vạn', 'Làng chài ven sông.\nBốn chục nóc nhà.'), row(3, 2, 'Bến Đò', 'Ba bậc đá.', { always_include: 1 }), row(4, 3, 'Lều Bà Tư', 'Lều tranh.'), row(5, 4, 'Bếp than', 'Bếp nhỏ.'),
      row(6, null, 'Kho thóc', '', { always_include: 1 }), row(7, null, 'Bí mật của kho', 'Ba tạ thóc bị bớt.', { author_only: 1 }), row(8, 1, 'Xóm Bãi Trên', 'Xóm mới.', { chronicle_chapter_number: 8, chronicle_chapter_id: 80 }),
      row(9, null, 'Chợ cũ', 'Chợ.', { chronicle_chapter_number: 3, chronicle_chapter_id: 30 })];
    await run();
  });
  const open = async (id = null) => { loc.hash = '#/world/lore_entries' + (id === null ? '' : '/' + id); await ctxObj.renderWorldScreen(appRoot, 'lore_entries', id === null ? null : String(id)); await settle(); };
  const menu = async text => { await act('lore-menu'); await press(doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.trim().startsWith(text))); };
  const save = async () => { find('form.fb-edit').dispatchEvent({ type: 'submit' }); await settle(); };
  const parent = v => choose('#lr-p', String(v));
  const switches = () => appRoot.querySelectorAll('.flags button[role="switch"]');
"""

# Chạy được cả trên mã cũ lẫn mã mới.
_PAYLOAD_CASES = r"""
  const scenario = (name, run) => loreCheck('gói ' + name, async () => {
    await run(); recorded[name] = clone(writes);
    if (DATA.payloads) assert.deepStrictEqual(recorded[name], DATA.payloads[name], name);
  });
  await scenario('add_root', async () => { await open(6); await act('lore-new'); type('#lr-t', '  Cây <b>đa</b> '); type('#lr-c', ' Một\nHai '); await save(); });
  await scenario('add_from_group', async () => { await open(1); await act('lore-new'); type('#lr-t', 'Chợ'); await save(); });
  await scenario('add_from_child', async () => { await open(3); await act('lore-new'); type('#lr-t', 'Chợ'); await save(); });
  await scenario('add_child_flags', async () => { await open(7); await menu('Thêm mục con'); type('#lr-t', 'Chìa khóa'); await press(switches()[0]); await press(switches()[1]); await save(); });
  await scenario('add_template', async () => { await open(6); await act('lore-new'); type('#lr-t', 'Chợ'); await press(button('Nơi chốn')); await press(button('Đồ vật')); await save(); });
  await scenario('add_first', async () => { entries = []; await open(); type('#lr-t', 'Đầu tiên'); await save(); });
  await scenario('add_bad', async () => { await open(6); await act('lore-new'); await save(); type('#lr-t', 'x'.repeat(201)); await save(); type('#lr-t', 'x'); type('#lr-c', 'x'.repeat(10001)); await save(); });
  await scenario('edit_untouched', async () => { await open(3); await act('lore-edit'); await save(); });
  await scenario('edit_all', async () => { await open(3); await act('lore-edit'); type('#lr-t', ' Bến '); type('#lr-c', ''); parent(7); await press(switches()[0]); await press(switches()[1]); await save(); });
  await scenario('move_to_root', async () => { await open(4); await menu('Chuyển sang mục cha khác'); parent(''); await save(); });
  await scenario('switch_ai', async () => { await open(3); await press(switches()[0]); await press(switches()[0]); });
  await scenario('switch_secret', async () => { await open(7); await press(switches()[1]); await press(switches()[1]); });
  await scenario('trash_undo', async () => { await open(2); await menu('Bỏ vào thùng rác'); await toasts.at(-1).opts.onUndo(); });
  await scenario('trash_restore', async () => { await open(2); await menu('Bỏ vào thùng rác'); await act('lore-trash'); await press(button('Lấy lại')); });
  await scenario('trash_purge', async () => { await open(2); await menu('Bỏ vào thùng rác'); await act('lore-trash'); answer = false; await press(button('Xóa hẳn…')); answer = true; await press(button('Xóa hẳn…')); });
"""


_CHECKS = r"""
  const fail500 = () => { const e = new Error('Hỏng'); e.status = 500; throw e; };
  let release; const hold = () => { writeReply = () => new Promise(r => { release = r; }); };
  const filter = k => press(`[data-act="lore-filter"][data-k="${k}"]`);
  const counts = () => appRoot.querySelectorAll('[data-act="lore-filter"]').map(b => b.textContent);
  const listed = () => appRoot.querySelectorAll('.tn-t b').map(b => b.textContent);
  const title = () => find('.lore-det h2').textContent;
  const nextText = () => find('.w-next-slot').textContent;
  const node = id => find('#lr-n-' + id);
  const current = () => appRoot.querySelectorAll('.tn[aria-current="true"]').map(b => b.dataset.id);
  const at = () => { assert.ok(appRoot.contains(doc.activeElement), 'Con trỏ rơi'); return doc.activeElement.dataset.act || doc.activeElement.id; };
  const narrow = () => { find('[data-act="lore-list"]').offsetParent = appRoot; };
  const isOpen = () => find('#lore-list').classList.contains('is-open');

  await loreCheck('đường dẫn: mặc định, số, thùng rác, số đã bỏ, số lạ', async () => {
    await open(); assert.strictEqual(title(), 'Bí mật của kho'); await open(4); assert.strictEqual(title(), 'Lều Bà Tư'); assert.deepStrictEqual(current(), ['4']);
    await open('trash'); assert.ok(has('Thùng rác của Sổ thiết lập') && has('Thùng rác trống.')); assert.deepStrictEqual(current(), []);
    entry(6).deleted = 1; await open(6); assert.ok(has('Thùng rác của Sổ thiết lập')); assert.strictEqual(loc.hash, '#/world/lore_entries/trash'); await open(999); assert.strictEqual(title(), 'Bí mật của kho');
  });

  await loreCheck('dấu của từng mục nằm ngay trong cây', async () => {
    await open(4); assert.deepStrictEqual(listed(), ['Bí mật của kho', 'Chợ cũ', 'Địa danh', 'Làng Vạn', 'Bến Đò', 'Lều Bà Tư', 'Xóm Bãi Trên', 'Kho thóc']);
    const note = id => find('.tn-t', node(id)).querySelector('small')?.textContent.trim() || '';
    assert.deepStrictEqual([1, 3, 6, 7, 8, 9].map(note), ['', 'luôn đưa vào AI', 'luôn đưa vào AI, chưa có nội dung', 'bí mật', 'mới', '']); assert.ok(node(1).textContent.includes('5 mục con'));
    await press(node(4)); assert.ok(listed().includes('Bếp than')); await press(node(4)); assert.ok(!listed().includes('Bếp than')); assert.strictEqual(doc.activeElement.id, 'lr-n-4');
  });

  await loreCheck('bốn bộ lọc: số, danh sách, mở mục đầu tiên khớp', async () => {
    await open(2); assert.deepStrictEqual(counts(), ['Tất cả 9', 'Mới 1', 'Luôn đưa vào AI 2', 'Bí mật 1', 'Chưa có nội dung 1']);
    await filter('ai'); assert.deepStrictEqual(listed(), ['Bến Đò', 'Kho thóc']); assert.strictEqual(title(), 'Bến Đò'); assert.ok(node(3).textContent.includes('thuộc Làng Vạn')); assert.strictEqual(loc.hash, '#/world/lore_entries/3'); assert.strictEqual(doc.activeElement.dataset.k, 'ai');
    await press(node(6)); await filter('blank'); assert.strictEqual(title(), 'Kho thóc', 'Mục đang mở đã khớp thì giữ'); await filter('secret'); assert.strictEqual(title(), 'Bí mật của kho'); await filter('new'); assert.strictEqual(title(), 'Xóm Bãi Trên');
    await filter('all'); assert.strictEqual(title(), 'Xóm Bãi Trên'); assert.strictEqual(listed().length, 7, 'Trở lại cây, nhánh đã mở vẫn mở');
    await act('lore-trash'); await filter('secret'); assert.strictEqual(title(), 'Bí mật của kho');
    latest = 9; await open(2); assert.strictEqual(counts()[1], 'Mới 0'); await filter('new'); assert.strictEqual(title(), 'Làng Vạn'); assert.strictEqual(find('.tree').textContent, 'Không có mục nào khớp.');
  });

  await loreCheck('đang mở biểu mẫu thì bộ lọc không nhảy mục', async () => {
    await open(2); await act('lore-edit'); type('#lr-c', 'Dở'); await filter('secret'); assert.strictEqual(find('#lr-c').value, 'Dở'); assert.strictEqual(asked.length, 0); assert.deepStrictEqual(listed(), ['Bí mật của kho']);
    answer = false; await press(node(7)); assert.strictEqual(find('#lr-c').value, 'Dở'); assert.strictEqual(asked[0][0], 'Đang sửa mục Làng Vạn'); assert.strictEqual(await guard(), false); answer = true; await press(node(7)); assert.strictEqual(title(), 'Bí mật của kho');
  });

  await loreCheck('xử lý xong mục cuối của bộ lọc thì về cả danh sách', async () => {
    await open(7); await filter('secret'); await press(switches()[1]); assert.strictEqual(counts()[3], 'Bí mật 0'); assert.strictEqual(find('[data-k="all"]').getAttribute('aria-pressed'), 'true'); assert.strictEqual(at(), 'lr-sw-author_only');
  });

  await loreCheck('ô tìm không dấu, con trỏ không nhảy', async () => {
    await open(2); const q = find('#lr-q'); type('#lr-q', 'BEN do'); assert.deepStrictEqual(listed(), ['Bến Đò']); assert.strictEqual(find('#lr-q'), q); assert.strictEqual(doc.activeElement, q); assert.strictEqual(title(), 'Làng Vạn');
    await filter('secret'); assert.ok(find('.tree').textContent.includes('Tìm theo tiêu đề; không cần gõ dấu.')); type('#lr-q', 'kho'); assert.deepStrictEqual(listed(), ['Bí mật của kho']);
  });

  await loreCheck('màn hẹp: cây gập sau nút Các mục', async () => {
    await open(2); narrow(); const btn = find('[data-act="lore-list"]'); assert.strictEqual(btn.textContent, 'Các mục (9)'); assert.ok(!isOpen()); await press(btn); assert.ok(isOpen()); assert.strictEqual(btn.getAttribute('aria-expanded'), 'true');
    await filter('secret'); assert.ok(isOpen(), 'Chọn bộ lọc thì cây vẫn mở'); await press(node(7)); assert.ok(!isOpen()); assert.strictEqual(doc.activeElement, btn); assert.strictEqual(btn.getAttribute('aria-expanded'), 'false');
  });

  await loreCheck('nội dung: đường dẫn, mục con, khung Biên niên, liên kết', async () => {
    await open(4); assert.strictEqual(find('.det-path').textContent, 'Địa danh › Làng Vạn › Bến Đò'); assert.ok(has('Mục con (1)') && has('Bếp nhỏ.')); await press(button('Bếp than', find('.lore-kids'))); assert.strictEqual(title(), 'Bếp than'); assert.ok(at());
    await press(button('Làng Vạn', find('.det-path'))); assert.strictEqual(title(), 'Làng Vạn'); assert.ok(find('.lore-prose').textContent.includes('Bốn chục nóc nhà.')); await press(button('Xem lịch sử sửa')); assert.strictEqual(wentTo, '#/world/edit_history');
    await open(9); assert.ok(has('Biên niên thêm sau chương 3')); await press(button('Xem ở Sổ đã đổi')); assert.strictEqual(wentTo, '#/chapters/30/findings/ledger_changes'); entry(9).last_edited_at = '2026-12-20T10:00:00Z'; await open(9); assert.ok(!has('Biên niên thêm') && has('Sửa lần cuối lúc'));
    await open(1); assert.ok(has('Mục này chỉ để xếp các mục con.') && has('Mục gốc')); await open(6); assert.ok(has('chỉ nhận được cái tên')); await press(button('Viết nội dung')); assert.strictEqual(at(), 'lr-c');
  });

  await loreCheck('Việc tiếp theo', async () => {
    await open(2); assert.ok(nextText().includes('Mục "Kho thóc"')); await press(button('Mở mục này')); assert.strictEqual(title(), 'Kho thóc');
    entry(6).content = 'Có'; await open(2); await press(button('Xem mục mới')); assert.strictEqual(title(), 'Xóm Bãi Trên'); assert.strictEqual(find('[data-k="new"]').getAttribute('aria-pressed'), 'true');
    await menu('Thêm mục con'); assert.ok(nextText().includes('thêm một mục dưới Xóm Bãi Trên')); latest = 9; await open(2); assert.ok(nextText().includes('2 mục đang gửi'));
  });

  await loreCheck('sổ trống', async () => {
    entries = []; await open(); assert.ok(has('Chưa có mục nào.') && has('Mục đầu tiên') && find('.filter').hidden && find('[data-act="lore-list"]').hidden && find('[data-act="lore-trash"]').hidden); assert.ok(!appRoot.querySelector('#lr-p'));
    assert.ok(nextText().includes('Bạn đang thêm một mục mới')); type('#lr-t', 'Một'); await save(); assert.strictEqual(title(), 'Một'); assert.ok(!find('.filter').hidden);
    await menu('Bỏ vào thùng rác'); assert.strictEqual(title(), 'Mục mới'); assert.strictEqual(loc.hash, '#/world/lore_entries'); assert.ok(!find('[data-act="lore-trash"]').hidden);
  });

  await loreCheck('mục cha: bỏ chính nó, con cháu và chỗ quá năm tầng', async () => {
    const options = () => find('#lr-p').querySelectorAll('option').map(o => o.textContent.replace(/^(— )+/, ''));
    await open(2); await menu('Chuyển sang'); assert.strictEqual(at(), 'lr-p'); assert.deepStrictEqual(options(), ['(Gốc)', 'Bí mật của kho', 'Chợ cũ', 'Địa danh', 'Kho thóc']); await act('lore-cancel'); assert.strictEqual(at(), 'lore-edit');
    await open(5); await act('lore-menu'); const add = doc.getElementById('ui-menu').querySelectorAll('button')[0]; assert.strictEqual(add.getAttribute('aria-disabled'), 'true'); assert.ok(add.textContent.includes('năm tầng')); await open(5); await act('lore-new'); assert.strictEqual(find('#lr-p').value, '4');
  });

  await loreCheck('lỗi máy chủ về đúng ô, chữ còn nguyên', async () => {
    await open(3); await act('lore-edit'); type('#lr-t', 'Mới'); const reject = code => () => { const e = new Error('x'); e.code = code; throw e; };
    for (const [code, slot] of [['lr_title_long', 'lr-t'], ['lr_content_long', 'lr-c'], ['er_parent_loop', 'lr-p'], ['lr_depth', 'lr-p']]) { writeReply = reject(code); await save(); find(`#${slot}-e`); assert.strictEqual(at(), slot); }
    writeReply = fail500; await save(); assert.ok(find('.msg.err')); assert.strictEqual(find('#lr-t').value, 'Mới'); assert.ok(!find('[data-edit-save="true"]').disabled); writeReply = () => {}; await save(); assert.strictEqual(title(), 'Mới');
  });

  await loreCheck('thêm: bấm hai lần, tải lại hỏng, không ghi trùng', async () => {
    await open(6); await act('lore-new'); type('#lr-t', 'Chợ'); hold(); save(); await save(); assert.strictEqual(writes.length, 1); failGet = '/lore_entries'; release(); await settle();
    assert.strictEqual(title(), 'Chợ'); assert.ok(listed().includes('Chợ') && has('Chưa tải được bản mới') && !appRoot.querySelector('form')); assert.strictEqual(said(), 'Đã thêm mục "Chợ".'); assert.strictEqual(loc.hash, '#/world/lore_entries/900');
    failGet = ''; await press(button('Tải lại')); assert.ok(!has('Chưa tải được')); assert.ok(at());
  });

  await loreCheck('gõ tiếp lúc đang lưu', async () => {
    await open(3); await act('lore-edit'); type('#lr-c', 'Một'); hold(); await save(); type('#lr-c', 'Một hai'); const field = find('#lr-c'); release(); await settle();
    assert.strictEqual(find('#lr-c'), field); assert.strictEqual(field.value, 'Một hai'); assert.strictEqual(doc.activeElement, field); assert.strictEqual(entry(3).content, 'Một'); answer = false; assert.strictEqual(await guard(), false); writeReply = () => {}; await save(); assert.strictEqual(entry(3).content, 'Một hai'); assert.strictEqual(await guard(), true);
    await act('lore-new'); type('#lr-t', 'Chợ'); hold(); await save(); type('#lr-c', 'Thêm'); release(); await settle(); assert.strictEqual(title(), 'Sửa: Chợ'); assert.strictEqual(find('#lr-c').value, 'Thêm'); assert.strictEqual(at(), 'lr-c');
    writeReply = () => {}; await save(); assert.strictEqual(entries.filter(e => e.title === 'Chợ').length, 1); assert.strictEqual(entry(900).content, 'Thêm'); assert.strictEqual(writes.at(-1).method, 'PUT');
  });

  await loreCheck('bỏ biểu mẫu lúc đang lưu: không bị kéo về mục vừa lưu', async () => {
    await open(3); await act('lore-edit'); type('#lr-c', 'Một'); hold(); await save(); await press(node(7)); assert.strictEqual(title(), 'Bí mật của kho'); release(); await settle(); assert.strictEqual(title(), 'Bí mật của kho'); assert.strictEqual(entry(3).content, 'Một');
    await press(node(3)); await act('lore-edit'); type('#lr-c', 'Hai'); writeReply = async () => { await new Promise(r => { release = r; }); fail500(); }; await save(); await press(node(7)); release(); await settle(); assert.ok(!said().startsWith('Đã lưu'), 'Lưu hỏng thì phải báo'); assert.strictEqual(title(), 'Bí mật của kho');
  });

  await loreCheck('công tắc: chậm, lỗi, vẽ lại giữa chừng', async () => {
    await open(3); hold(); const b = switches()[0]; await press(b); b.click(); await settle(); assert.ok(switches()[0].disabled); await press(node(7)); await press(node(3)); assert.ok(switches()[0].disabled && switches()[0].getAttribute('aria-checked') === 'false', 'Mở lại vẫn khóa, vẫn hiện điều vừa chọn');
    release(); await settle(); assert.ok(!switches()[0].disabled); assert.strictEqual(entry(3).always_include, 0); writeReply = fail500; await press(switches()[0]); assert.strictEqual(switches()[0].getAttribute('aria-checked'), 'false'); assert.strictEqual(at(), 'lr-sw-always_include');
  });

  await loreCheck('bỏ cả nhánh, hoàn tác, lấy lại, xóa hẳn', async () => {
    await open(2); await menu('Bỏ vào'); assert.strictEqual(said(), 'Đã bỏ "Làng Vạn" và 3 mục con vào thùng rác.'); assert.strictEqual(title(), 'Địa danh'); assert.strictEqual(loc.hash, '#/world/lore_entries/1'); assert.ok(at());
    await toasts.at(-1).opts.onUndo(); assert.strictEqual(title(), 'Làng Vạn'); assert.strictEqual(said(), 'Đã lấy lại "Làng Vạn" cùng 3 mục con.');
    await open(5); await menu('Bỏ vào'); await open(3); await menu('Bỏ vào'); await act('lore-trash'); assert.ok(has('Địa danh › Làng Vạn · bỏ ngày 20/12') && has('kèm 1 mục con') && has('Mục cha "Lều Bà Tư" cũng đang ở thùng rác.'));
    const locked = appRoot.querySelectorAll('[data-act="lore-restore"]')[1]; const before = writes.length; await press(locked); assert.strictEqual(writes.length, before); hold(); const r = appRoot.querySelectorAll('[data-act="lore-restore"]')[0]; r.click(); r.click(); await settle(); release(); await settle(); assert.strictEqual(writes.length, before + 1);
    assert.strictEqual(entry(4).deleted, 0); assert.ok(at()); writeReply = () => {}; answer = false; await act('lore-purge'); assert.ok(entry(5)); answer = true; await act('lore-purge'); assert.ok(!entry(5) && has('Thùng rác trống.')); assert.ok(at()); await act('lore-back'); assert.ok(!has('Thùng rác của Sổ'));
  });

  await loreCheck('đã bỏ mà tải lại hỏng thì cây vẫn đúng; bỏ hỏng thì mục ở lại', async () => {
    await open(2); failGet = '/lore_entries'; await menu('Bỏ vào'); assert.ok(!listed().includes('Làng Vạn') && has('Thùng rác (1)') && has('Chưa tải được bản mới')); await toasts.at(-1).opts.onUndo(); assert.strictEqual(title(), 'Làng Vạn'); assert.ok(node(2).textContent.includes('3 mục con'));
    failGet = ''; writeReply = fail500; await menu('Bỏ vào'); assert.strictEqual(title(), 'Làng Vạn'); assert.ok(!find('[data-act="lore-edit"]').disabled); assert.strictEqual(at(), 'lore-menu');
  });

  await loreCheck('việc khác xong lúc đang gõ: chữ, con trỏ, lời lỗi còn nguyên', async () => {
    await open(2); hold(); await menu('Bỏ vào'); assert.ok(find('[data-act="lore-edit"]').disabled, 'Đang bỏ thì chưa sửa được mục ấy'); await act('lore-new'); await save(); assert.ok(has('Mục cần có tiêu đề.')); type('#lr-c', 'Đang gõ'); const field = find('#lr-c'); release(); await settle();
    assert.strictEqual(find('#lr-c'), field); assert.strictEqual(field.value, 'Đang gõ'); assert.strictEqual(doc.activeElement, field); assert.ok(has('Mục cần có tiêu đề.')); assert.ok(!listed().includes('Làng Vạn'));
  });
"""


def test_lore_payloads_match_old_app(tmp_path: Path) -> None:
    """Mọi thao tác ghi ở Sổ thiết lập gửi đúng gói như trước 8c.10."""
    world_ui._run(_SETUP + _PAYLOAD_CASES, tmp_path, payloads=json.loads(_PAYLOADS.read_text(encoding="utf-8")))


def test_lore_tree_filters_form_and_trash(tmp_path: Path) -> None:
    """Cây, bộ lọc, ô tìm, màn hẹp, biểu mẫu, công tắc, thùng rác, lỗi mạng và con trỏ."""
    world_ui._run(_SETUP + _CHECKS, tmp_path)
