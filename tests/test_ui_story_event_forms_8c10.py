"""Kiểm thử 8c.10 phần 5: hộp thêm, sửa sự kiện; mốc lịch; ngày của chương; thùng rác.

Dùng lại máy chủ giả của test_ui_story_events_8c10.
Gói gửi trong story_event_form_payloads_8c10.json được ghi từ mã ở 8af0e3c, trước khi sửa phần này.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests import test_ui_story_events_8c10 as events_ui
from tests import test_ui_world_8c10 as world_ui

_PAYLOADS = Path(__file__).with_name("story_event_form_payloads_8c10.json")

_FORM = r"""
  const fill = (sel, v, kind = 'input') => { const el = find(sel, dialog()); el.value = v; el.dispatchEvent({ type: kind }); };
  const setPick = (sel, v) => fill(sel, v, 'change');
  const save = () => press(button('Lưu sự kiện', dialog()));
  const addPerson = async (kind, id) => { find(`#bn-dlg-${kind}-select`, dialog()).value = String(id); await press(find('.picker-add button', find(`#bn-dlg-${kind}-select`, dialog()).closest('.field'))); };
  const dropPerson = (kind, i = 0) => press(find(`#bn-dlg-${kind}-select`, dialog()).closest('.field').querySelectorAll('.picker-row button')[i]);
  const flip = i => press(dialog().querySelectorAll('.ui-switch')[i]);
  const openAdd = () => press(button('Thêm sự kiện'));
  const isOpenHead = sel => find(sel).getAttribute('aria-expanded') === 'true';
  const openFoot = async text => { const h = appRoot.querySelectorAll('.bn-foot-wrap .srow-h').find(b => b.textContent.includes(text)); assert.ok(h, text); if (h.getAttribute('aria-expanded') === 'false') await press(h); };
"""

# Chạy được cả trên mã ở 8af0e3c (mốc lịch gõ ngay trong trang, việc trong menu "…") lẫn mã mới.
_PAYLOAD_CASES = r"""
  const recorded = {};
  const scenario = (name, run) => eventCheck('gói ' + name, async () => {
    vm.runInContext('_bnDaysExpanded = false', vmCtx); await open(); await run(); recorded[name] = clone(writes); assert.ok(writes.length, name + ' không gửi gì');
    if (DATA.payloads) assert.deepStrictEqual(recorded[name], DATA.payloads[name], name);
  });
  const markField = (id, v) => { const el = doc.body.querySelector(id); el.value = v; el.dispatchEvent({ type: 'input' }); };
  const markDo = async text => {
    const menuBtn = appRoot.querySelector('.bn-mark-row [aria-haspopup="menu"]'); if (!menuBtn) return press(button(text, find('.bn-foot-row')));
    await press(menuBtn); await press(doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.trim() === text));
  };
  const markSave = text => press(button(text, dialog() && !dialog().hidden ? dialog() : appRoot));
  await scenario('add_full', async () => {
    await openAdd(); fill('#bn-dlg-content', '  Hạnh cất chìa khóa ở mái hiên  '); fill('#bn-dlg-day', '-12'); setPick('#bn-dlg-sure', 'approximate'); setPick('#bn-dlg-tod', 'night'); setPick('#bn-dlg-ch', '82');
    await press(button('Quan trọng', dialog())); await flip(0); await addPerson('chars', 5); await addPerson('chars', 7); await addPerson('spy', 6); await save();
  });
  await scenario('add_unknown_day', async () => { await openAdd(); fill('#bn-dlg-content', 'Không nhớ ngày'); setPick('#bn-dlg-sure', 'unknown'); setPick('#bn-dlg-ch', ''); await press(button('Phụ', dialog())); await save(); });
  await scenario('add_offstage_foreshadow', async () => { await openAdd(); fill('#bn-dlg-content', 'Gửi thư'); fill('#bn-dlg-day', '6'); await flip(1); setPick('#bn-dlg-fs-link', 'fs:50'); await addPerson('chars', 6); await save(); });
  await scenario('add_offstage_fact', async () => { secrets = [{ id: 60, label: 'Ai cắt dây', content: 'x', deleted: 0, is_secret: 1, knowledge: [] }]; await open(); await openAdd(); fill('#bn-dlg-content', 'Cắt dây'); fill('#bn-dlg-day', '6'); await flip(1); setPick('#bn-dlg-fs-link', 'sf:60'); await save(); });
  await scenario('edit_every_field', async () => {
    await evDo(13, 'Sửa'); fill('#bn-dlg-content', 'Hạnh đốt thư'); fill('#bn-dlg-day', '2'); setPick('#bn-dlg-sure', 'approximate'); setPick('#bn-dlg-tod', 'morning'); setPick('#bn-dlg-ch', '81');
    await press(button('Phụ', dialog())); await flip(0); await dropPerson('chars'); await dropPerson('spy'); await addPerson('chars', 6); await addPerson('spy', 5); await save();
  });
  await scenario('edit_clear_day', async () => { await evDo(16, 'Sửa'); setPick('#bn-dlg-sure', 'unknown'); setPick('#bn-dlg-tod', ''); await save(); });
  await scenario('edit_offstage', async () => { await evDo(18, 'Sửa'); fill('#bn-dlg-content', 'Gửi thư lên huyện'); fill('#bn-dlg-day', '8'); await save(); });
  await scenario('edit_swap_people', async () => { await evDo(13, 'Sửa'); await addPerson('chars', 6); await save(); });
  await scenario('mark_add', async () => { await openFoot('mốc lịch'); if (appRoot.querySelector('.bn-mark-add')) { markField('#bn-mk-d', ' -3 '); markField('#bn-mk-l', ' Giỗ tổ '); } else { await press(button('Thêm mốc')); markField('#bn-mk-d', ' -3 '); markField('#bn-mk-l', ' Giỗ tổ '); } await markSave('Thêm mốc'); });
  await scenario('mark_edit', async () => { await openFoot('mốc lịch'); await markDo('Sửa nhãn'); markField('#bn-mk-l', 'Đêm hội làng'); await markSave('Lưu mốc'); });
  await scenario('mark_move', async () => { await openFoot('mốc lịch'); await markDo('Sửa nhãn'); markField('#bn-mk-d', '6'); await markSave('Lưu mốc'); });
  await scenario('mark_delete', async () => { await openFoot('mốc lịch'); answer = false; await markDo('Xóa mốc…'); assert.strictEqual(writes.length, 0); answer = true; await markDo('Xóa mốc…'); });
"""

_CHECKS = r"""
  const fail500 = () => { const e = new Error('Hỏng'); e.status = 500; e.resolved = {}; throw e; };
  let release; const hold = () => { writeReply = () => new Promise(r => { release = r; }); };
  const value = sel => find(sel, dialog()).value;
  const extra = () => dialog().querySelector('.srows .srow');
  const said2 = text => dialog().textContent.includes(text);
  const at = () => { assert.ok(doc.body.contains(doc.activeElement), 'Con trỏ rơi mất'); return doc.activeElement.id; };
  const rowsOf = () => appRoot.querySelectorAll('.bn-foot-row').map(r => find('b', r).textContent);
  const formCheck = (name, run) => eventCheck(name, async () => { vm.runInContext('_bnDaysExpanded = false; _bnDayActOpen = new Map()', vmCtx); await run(); });

  await formCheck('hộp thêm: ô hay dùng hiện sẵn, phần chi tiết gập', async () => {
    await open(); await openAdd(); assert.strictEqual(find('.dlg-t', dialog()).textContent, 'Thêm sự kiện'); assert.deepStrictEqual(['#bn-dlg-content', '#bn-dlg-day', '#bn-dlg-sure', '#bn-dlg-tod', '#bn-dlg-ch'].map(value), ['', '', 'exact', '', '84']);
    assert.ok(!extra().classList.contains('is-open')); assert.strictEqual(find('.srow-x', extra()).textContent, 'người liên quan, người biết lén, việc ngoài trang');
    for (const sel of ['#bn-dlg-chars-select', '#bn-dlg-spy-select', '#bn-dlg-fs-link']) assert.ok(extra().contains(find(sel, dialog())), sel); assert.ok(!extra().contains(find('#bn-dlg-day', dialog())));
  });

  await formCheck('hộp sửa: có người thì phần chi tiết mở sẵn', async () => {
    await open(); await evDo(13, 'Sửa'); assert.ok(extra().classList.contains('is-open')); assert.deepStrictEqual(extra().querySelectorAll('.picker-row span').map(e => e.textContent), ['Hạnh', 'Thành']); await press(button('Thôi', dialog())); assert.ok(dialog().hidden); assert.strictEqual(asked.length, 0); assert.strictEqual(at(), 'ev-13-edit');
    await evDo(15, 'Sửa'); assert.ok(!extra().classList.contains('is-open')); await save(); assert.strictEqual(writes.length, 0, 'Không sửa gì thì không gửi'); assert.ok(dialog().hidden);
  });

  await formCheck('các lời lỗi, lỗi ở phần gập thì phần ấy mở', async () => {
    await open(); await openAdd(); const refused = async text => { await save(); assert.ok(said2(text), text + ' | ' + dialog().textContent); assert.strictEqual(writes.length, 0); };
    await refused('Ghi việc đã xảy ra trước khi lưu.'); assert.strictEqual(at(), 'bn-dlg-content'); fill('#bn-dlg-content', 'x'.repeat(3001)); await refused('tối đa 3.000 ký tự'); fill('#bn-dlg-content', 'Việc mới'); await refused('Ngày và độ chắc chưa khớp.'); fill('#bn-dlg-day', '1,5'); await refused('phải là một số nguyên'); assert.strictEqual(at(), 'bn-dlg-day'); fill('#bn-dlg-day', '7');
    await flip(1); await press(find('.srow-h', extra())); await press(find('.srow-h', extra())); if (extra().classList.contains('is-open')) await press(find('.srow-h', extra())); assert.ok(!extra().classList.contains('is-open'));
    await refused('Việc ngoài trang cần gắn một mục mạch ngầm.'); assert.ok(extra().classList.contains('is-open')); assert.strictEqual(at(), 'bn-dlg-fs-link'); assert.ok(find('#bn-dlg-ch', dialog()).disabled && value('#bn-dlg-ch') === '');
  });

  await formCheck('máy chủ báo người biết lén trùng: phần chi tiết mở, chữ còn', async () => {
    await open(); await openAdd(); fill('#bn-dlg-content', 'Việc mới'); fill('#bn-dlg-day', '7'); writeReply = () => { throw Object.assign(new Error('x'), { code: 'bn_spy_same', params: { name: 'Hạnh' }, resolved: {} }); };
    await save(); assert.ok(extra().classList.contains('is-open')); assert.ok(find('.srow-b', extra()).textContent.includes('Hạnh đã có trong Nhân vật liên quan.')); assert.strictEqual(value('#bn-dlg-content'), 'Việc mới');
  });

  await formCheck('lỗi 500: chữ còn, lưu lại gửi một lần', async () => {
    await open(); await openAdd(); fill('#bn-dlg-content', 'Việc mới'); fill('#bn-dlg-day', '7'); writeReply = fail500; await save(); assert.ok(!dialog().hidden && value('#bn-dlg-content') === 'Việc mới' && value('#bn-dlg-day') === '7'); assert.ok(!find('.bn-dlg-stack', dialog()).inert);
    writeReply = () => {}; await save(); assert.strictEqual(writes.length, 2); assert.ok(dialog().hidden); assert.strictEqual(events.filter(e => e.content === 'Việc mới').length, 1);
  });

  await formCheck('chậm: ô khóa, bấm Lưu nhiều lần hay Thôi vẫn chỉ gửi một lần', async () => {
    await open(); await openAdd(); fill('#bn-dlg-content', 'Việc mới'); fill('#bn-dlg-day', '7'); hold(); const b = button('Lưu sự kiện', dialog()); b.click(); b.click(); await settle(); assert.ok(find('.bn-dlg-stack', dialog()).inert); b.click(); button('Thôi', dialog()).click(); await settle(); assert.ok(!dialog().hidden); assert.strictEqual(asked.length, 0);
    release(); await settle(); assert.ok(dialog().hidden); assert.strictEqual(writes.length, 1);
  });

  await formCheck('đã ghi mà tải lại hỏng: hộp đóng, không ghi lần hai', async () => {
    await open(); await openAdd(); fill('#bn-dlg-content', 'Việc mới'); fill('#bn-dlg-day', '7'); failGet = '/story_events'; await save(); assert.ok(dialog().hidden && has('Chưa tải được bản mới')); failGet = ''; await press(button('Tải lại')); assert.strictEqual(events.filter(e => e.content === 'Việc mới').length, 1);
    await openFoot('mốc lịch'); await press('#bn-mk-add'); fill('#bn-mk-d', '9'); fill('#bn-mk-l', 'Tết'); failGet = '/calendar_marks'; await press(button('Thêm mốc', dialog())); assert.ok(dialog().hidden && has('Chưa tải được bản mới')); assert.strictEqual(marks.length, 2);
  });

  await formCheck('danh sách còn đang tải lại thì thêm việc nữa vẫn gửi', async () => {
    await open(); const serve = apiMockHandler; let go; const wait = new Promise(r => { go = r; });
    apiMockHandler = async (url, opts) => { if (!opts.method && writes.length) await wait; return serve(url, opts); };
    try { for (const text of ['Việc một', 'Việc hai']) { await openAdd(); fill('#bn-dlg-content', text); fill('#bn-dlg-day', '7'); await save(); assert.ok(dialog().hidden, text); } } finally { apiMockHandler = serve; go(); }
    await settle(); assert.deepStrictEqual(writes.map(w => w.body.content), ['Việc một', 'Việc hai']); assert.ok(events.every(e => e.content !== 'Việc hai' || row(e.id)));
  });

  await formCheck('còn chữ thì hỏi khi đóng và khi rời màn', async () => {
    await open(); await openAdd(); fill('#bn-dlg-content', 'Đang gõ'); answer = false; await press(button('Thôi', dialog())); assert.strictEqual(asked.length, 1); assert.strictEqual(value('#bn-dlg-content'), 'Đang gõ'); assert.strictEqual(await guard(), false); assert.strictEqual(asked.length, 2); answer = true; await press(button('Thôi', dialog())); assert.ok(dialog().hidden); asked = []; assert.notStrictEqual(await guard(), false); assert.strictEqual(asked.length, 0);
    await open(); await openFoot('mốc lịch'); await press('#bn-mk-add'); fill('#bn-mk-l', 'Tết'); answer = false; assert.strictEqual(await guard(), false); assert.strictEqual(value('#bn-mk-l'), 'Tết');
  });

  await formCheck('mốc lịch: dòng, thêm, sửa, xóa, các lời lỗi, con trỏ', async () => {
    marks = [{ id: 1, story_day: 4, label: 'Đêm hội', story_date_text: 'thứ Sáu, 6/8/1971' }, { id: 2, story_day: 9, label: 'Tết' }]; await open(); assert.strictEqual(find('#bn-days-h .srow-x').textContent, '4 chương, 2 mốc'); await openFoot('mốc lịch');
    assert.deepStrictEqual(rowsOf(), ['Đêm hội', 'Tết', 'Việc nhầm']); assert.deepStrictEqual(appRoot.querySelectorAll('.bn-foot-row small').slice(0, 2).map(e => e.textContent), ['Ngày 4, thứ Sáu, 6/8/1971', 'Ngày 9']);
    await press('#bn-mk-add'); assert.strictEqual(find('.dlg-t', dialog()).textContent, 'Thêm mốc lịch'); const add = () => press(button('Thêm mốc', dialog()));
    await add(); assert.ok(said2('phải là một số nguyên')); assert.strictEqual(at(), 'bn-mk-d'); fill('#bn-mk-d', '4'); await add(); assert.ok(said2('Ghi nhãn cho mốc')); assert.strictEqual(at(), 'bn-mk-l'); fill('#bn-mk-l', 'x'.repeat(101)); await add(); assert.ok(said2('tối đa 100 ký tự')); fill('#bn-mk-l', 'Giỗ'); await add(); assert.ok(said2('Ngày 4 đã có mốc "Đêm hội".')); assert.strictEqual(writes.length, 0);
    fill('#bn-mk-d', '5'); await add(); assert.strictEqual(said(), 'Đã thêm mốc ngày 5.'); assert.strictEqual(marks.length, 3); assert.strictEqual(at(), 'bn-mk-add');
    await press('#bn-mk-2-edit'); assert.strictEqual(find('.dlg-t', dialog()).textContent, 'Sửa nhãn mốc lịch'); assert.deepStrictEqual([value('#bn-mk-d'), value('#bn-mk-l')], ['9', 'Tết']); fill('#bn-mk-l', 'Tết cả'); await press(button('Lưu mốc', dialog())); assert.strictEqual(said(), 'Đã lưu mốc ngày 9.'); assert.strictEqual(at(), 'bn-mk-2-edit');
    await press('#bn-mk-1-del'); assert.ok(asked.at(-1)[0].includes('Xóa mốc ngày 4?')); assert.strictEqual(said(), 'Đã xóa mốc ngày 4.'); assert.strictEqual(at(), 'bn-mk-2-edit');
  });

  await formCheck('ngày của chương: 4 chương hiện hết, nhãn lùi ngày; 31 chương hiện 12 chương cuối và chia theo hồi', async () => {
    const shownChapters = root => (root || appRoot).querySelectorAll('.tbl tbody tr').map(r => r.querySelectorAll('td').map(d => d.textContent).join('|'));
    backward = [{ chapter_id: 84, chapter_number: 4, story_day_start: 4, previous_chapter_number: 3, previous_story_day_start: 5 }]; chapters[1].story_day_start = null; await open(); await openFoot('mốc lịch'); const all = shownChapters(); assert.strictEqual(all.length, 4); assert.ok(all[1].includes('chưa có ngày')); assert.ok(all[3].startsWith('Chương 4|4 lùi ngày|')); assert.ok(!has('12 chương gần nhất'));
    await press(button('Chương 3', find('.tbl'))); assert.strictEqual(wentTo, '#/chapters/83/edit');
    const longBook = n => { chapters = Array.from({ length: n }, (_, i) => ({ id: 101 + i, number: i + 1, deleted: 0, current_chapter_version_id: 1, story_day_start: i + 1, story_day_end: i + 2 })); acts = [makeAct(1, 1, 'Một', 'closed', 'merged', Array.from({ length: 20 }, (_, i) => i + 1)), makeAct(2, 2, 'Hai', 'active', 'none', [21, 22, 23, 24, 25])]; };
    longBook(30); await open(); assert.strictEqual(shownChapters().length, 30);
    longBook(31); await open(); assert.ok(has('12 chương gần nhất')); assert.deepStrictEqual([shownChapters().length, shownChapters()[0].split('|')[0], shownChapters().at(-1).split('|')[0]], [12, 'Chương 20', 'Chương 31']);
    const groups = appRoot.querySelectorAll('.bn-foot-wrap .srow .srow'); assert.deepStrictEqual(groups.map(g => find('.srow-t', g).textContent + ' ' + find('.srow-x', g).textContent), ['Hồi 1 · Một 20 chương', 'Hồi 2 · Hai 5 chương', 'Chưa thuộc hồi nào 6 chương']); await press(find('.srow-h', groups[0])); assert.strictEqual(shownChapters(groups[0]).length, 20); assert.strictEqual(shownChapters(groups[1]).length, 0);
  });

  await formCheck('thùng rác: gập ở cuối, lấy lại, xóa hẳn, con trỏ', async () => {
    events.push(event(22, null, 2, 'Việc bỏ thứ hai', { deleted: 1 }), event(23, 84, 2, 'Việc bỏ thứ ba', { deleted: 1 })); await open(); const last = appRoot.querySelectorAll('.bn-foot-wrap .srow-h').at(-1); assert.strictEqual(last.id, 'bn-trash-h'); assert.strictEqual(last.getAttribute('aria-expanded'), 'false'); await press(last);
    assert.deepStrictEqual(appRoot.querySelectorAll('.bn-foot-row small').map(e => e.textContent), ['chương 3 · bỏ ngày 20/12', 'chương 4']);
    await press('#ev-20-restore'); assert.strictEqual(said(), 'Đã lấy lại sự kiện.'); assert.strictEqual(at(), 'ev-22-restore'); assert.ok(isOpenHead('#bn-trash-h')); answer = false; await press('#ev-22-purge'); assert.ok(find('#ev-22-purge')); answer = true; await press('#ev-22-purge'); assert.ok(asked.at(-1)[0].includes('Việc bỏ thứ hai')); assert.strictEqual(at(), 'ev-23-restore');
    writeReply = fail500; await press('#ev-23-restore'); assert.ok(find('#ev-23-restore')); writeReply = () => {}; await press('#ev-23-restore'); assert.ok(!appRoot.querySelector('#bn-trash-h')); assert.strictEqual(at(), 'bn-days-h');
  });

  await formCheck('ranh giới của chương sắp viết', async () => { await open(); const side = find('.bn-side'); assert.ok(side.textContent.includes('Ranh giới của chương 5')); assert.ok(find('.info, [data-info-key], button', side)); failGet = '/plot_units'; await open(); assert.ok(find('.bn-side').textContent.includes('kế hoạch hồi')); });
"""


def test_form_payloads_match_old_app(tmp_path: Path) -> None:
    """Thêm, sửa sự kiện đủ mọi ô, việc ngoài trang, mốc lịch: gửi đúng gói như trước 8c.10."""
    payloads = json.loads(_PAYLOADS.read_text(encoding="utf-8"))
    world_ui._run(events_ui._SETUP + _FORM + _PAYLOAD_CASES, tmp_path, payloads=payloads)


def test_forms_marks_days_and_trash(tmp_path: Path) -> None:
    """Hộp sự kiện, mốc lịch, bảng ngày, thùng rác: lời lỗi, lỗi mạng, chữ đang gõ và con trỏ."""
    world_ui._run(events_ui._SETUP + _FORM + _CHECKS, tmp_path)
