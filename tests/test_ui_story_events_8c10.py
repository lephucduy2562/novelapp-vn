"""Kiểm thử 8c.10 phần 4: Biên niên (trường story_date_iso, mặt trăng, danh sách sự kiện, bộ lọc).

Dùng lại DOM giả của test_ui_world_8b8a và các hàm thao tác của test_ui_world_8c10.
Gói gửi trong story_event_payloads_8c10.json được ghi từ mã ở 8af0e3c, trước khi sửa phần này.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests import test_ui_world_8c10 as world_ui

_PAYLOADS = Path(__file__).with_name("story_event_payloads_8c10.json")

_SETUP = r"""
  for (const rel of ['web/js/plot_units.js', 'web/js/story_events.js']) vm.runInContext(fs.readFileSync(path.join(REPO, rel), 'utf8'), vmCtx, { filename: rel });
  let events, chapters, acts, backward, resave, marks, secrets;
  FakeElement.prototype.append = function (...nodes) { for (const n of nodes) this.appendChild(typeof n === 'string' ? new FakeNode(3, n) : n); };
  const scrolled = []; FakeElement.prototype.scrollIntoView = function () { scrolled.push(this.id); };
  const isoOf = day => new Date(Date.UTC(1971, 7, 2 + day)).toISOString().slice(0, 10);
  const event = (id, chapter_id, story_day, content, more = {}) => ({ id, book_id: 1, chapter_id, story_day, day_certainty: story_day === null ? 'unknown' : 'exact', time_of_day: null, content, content_display: content, character_ids: [], hidden_witness_ids: [],
    importance: 2, importance_source: 'ai', kind: 'action', quote: null, status: 'active', pinned: 0, offstage: 0, foreshadow_id: null, story_fact_id: null, deleted: 0, story_date_text: story_day === null ? '' : 'ngày lịch ' + story_day, story_date_iso: story_day === null ? null : isoOf(story_day), ...more });
  const makeAct = (id, act_number, title, status, consolidation_state, numbers) => ({ id, act_number, title, status, consolidation_state, chapters: chapters.filter(c => numbers.includes(c.number)) });
  apiMockHandler = async (url, opts) => {
    const method = opts.method || 'GET';
    if (method !== 'GET') {
      writes.push(clone({ url, method, body: opts.body ?? null })); await writeReply(url, method);
      if (url.includes('/calendar_marks')) {
        const mark = marks.find(m => url.includes('/calendar_marks/' + m.id));
        if (!mark) marks.push({ id: nextId++, ...opts.body }); else if (url.endsWith('/purge')) marks = marks.filter(m => m !== mark); else Object.assign(mark, opts.body);
        return {};
      }
      const ev = events.find(e => url.includes('/story_events/' + e.id));
      if (!ev) { const made = event(nextId++, null, null, '', opts.body); made.content_display = made.content; events.push(made); return clone(made); }
      if (url.endsWith('/purge')) events = events.filter(e => e !== ev); else if (url.endsWith('/undelete')) ev.deleted = 0; else if (method === 'DELETE') ev.deleted = 1; else Object.assign(ev, opts.body, opts.body.content ? { content_display: opts.body.content } : {});
      return clone(ev);
    }
    if (failGet && url.includes(failGet)) throw new Error('Tải hỏng');
    if (url === '/api/books') return [{ id: 1, title: 'Sách thử', deleted: 0 }];
    if (url.includes('/story_events')) return clone(events);
    if (url.includes('/calendar_marks')) return clone(marks);
    if (url.includes('/backward_story_days')) return clone(backward);
    if (url.includes('/overview')) return clone({ plot_units: acts, previous_resave_chapter: resave });
    if (url.includes('/chapters')) return clone(chapters);
    if (url.includes('/characters')) return clone(characters);
    if (url.includes('/foreshadows')) return [{ id: 50, label: 'Dây neo', content: 'x', deleted: 0, status: 'open' }];
    if (url.includes('/story_facts')) return clone(secrets);
    if (url.includes('/foreshadow_health')) return { chapter_number: 5 };
    if (url.includes('/presets')) return { effective_preset: { event_retire_after_chapters: 15 } };
    if (url.includes('/setting_profile')) return { calendar_kind: 'solar', calendar_start_date: '1971-08-03' };
    return [];
  };
  const eventCheck = (name, run) => check(name, async () => {
    if (doc.getElementById('ui-dialog')) ctxObj._uiCloseDialog(false, false);
    vm.runInContext("_bnFilterMode = 'all'; _bnFilterChar = ''; _bnFilterKind = ''; _bnOpenGroups = new Map(); _bnTrashExpanded = false; if (typeof _bnOpenEvents !== 'undefined') _bnOpenEvents = new Set()", vmCtx);
    characters = ['Hạnh', 'Thành', 'Lụa', 'Đắc', 'Vạc'].map((name, i) => ({ id: 5 + i, name, deleted: i === 4 ? 1 : 0 }));
    chapters = [1, 2, 3, 4].map(n => ({ id: 80 + n, number: n, deleted: 0, current_chapter_version_id: n, story_day_start: n, story_day_end: n })).concat({ id: 89, number: 9, deleted: 1, current_chapter_version_id: 9 });
    acts = [makeAct(1, 1, 'Hồi 1: Trước mùa nước', 'closed', 'merged', [1, 2]), makeAct(2, 2, 'Lũ về', 'active', 'none', [3, 4])]; backward = []; resave = null; scrolled.length = 0; marks = [{ id: 1, story_day: 4, label: 'Đêm hội' }]; secrets = [];
    events = [
      event(17, null, -2, 'Cha Thành mất'), event(11, 81, 1, 'Nước lên bậc ba', { importance: 3, character_ids: [5], time_of_day: 'morning' }), event(12, 82, 2, 'Lụa <b>cãi</b> nhau', { importance: 1, status: 'retired', character_ids: [7] }),
      event(13, 83, 3, 'Hạnh giấu thư', { pinned: 1, kind: 'talk', time_of_day: 'night', character_ids: [5], hidden_witness_ids: [6], quote: 'Đừng nói với ai.' }), event(14, 83, 3, 'Cả nhà ăn cơm', { importance: 1, day_certainty: 'approximate', character_ids: [5, 6, 7, 8, 9] }),
      event(15, 84, 4, 'Đò trôi', { importance: 3, importance_source: 'manual', kind: 'change' }), event(16, 84, 4, 'Thành gọi đò', { character_ids: [6] }), event(18, null, 5, 'Gửi thư lên tỉnh', { offstage: 1, foreshadow_id: 50 }),
      event(21, 84, 6, 'Vớt được mái chèo', { day_certainty: 'approximate' }), event(19, 89, null, 'Việc ở chương cũ'), event(20, 83, 3, 'Việc nhầm', { deleted: 1, deleted_at: new Date().getFullYear() + '-12-20T10:00:00Z' }),
    ];
    await run();
  });
  const open = async () => { await ctxObj.renderStoryEventsSubsection(appRoot, { id: 1, title: 'Sách thử' }); await settle(); };
  const dialog = () => doc.getElementById('ui-dialog');
  const row = id => appRoot.querySelector('#ev-' + id);
  const showAll = async () => { for (const g of appRoot.querySelectorAll('[data-bn-group]')) { const h = g.querySelector('button[aria-expanded]'); if (h.getAttribute('aria-expanded') === 'false') await press(h); } };
  // Mã cũ để các việc trong menu "…", mã mới để thành nút ở dòng đang mở.
  const evDo = async (id, text) => {
    if (!row(id)) await showAll(); const menuBtn = row(id).querySelector('[aria-haspopup="menu"]');
    if (menuBtn) { await press(menuBtn); await press(doc.getElementById('ui-menu').querySelectorAll('button').find(b => b.textContent.trim() === text)); return; }
    const head = find(`#ev-${id}-h`); if (head.getAttribute('aria-expanded') === 'false') await press(head); await press(button(text, row(id)));
  };
  const undo = async () => { await toasts.at(-1).opts.onAction(); await settle(); };
"""

# Chạy được cả trên mã ở 8af0e3c lẫn mã mới.
_PAYLOAD_CASES = r"""
  const recorded = {};
  const scenario = (name, run) => eventCheck('gói ' + name, async () => {
    await open(); await run(); recorded[name] = clone(writes); assert.ok(writes.length, name + ' không gửi gì');
    if (DATA.payloads) assert.deepStrictEqual(recorded[name], DATA.payloads[name], name);
  });
  const fill = (sel, v, kind = 'input') => { const el = find(sel, dialog()); el.value = v; el.dispatchEvent({ type: kind }); };
  const save = () => press(button('Lưu sự kiện', dialog()));
  await scenario('pin', () => evDo(16, 'Ghim'));
  await scenario('unpin', () => evDo(13, 'Bỏ ghim'));
  await scenario('important', async () => { await evDo(16, 'Đặt là quan trọng'); await evDo(12, 'Đặt là quan trọng'); });
  await scenario('trash_undo', async () => { await evDo(11, 'Bỏ vào thùng rác'); await undo(); });
  await scenario('restore', async () => { await press(appRoot.querySelectorAll('.bn-foot-wrap .srow-h').at(-1)); await press(button('Lấy lại')); });
  await scenario('purge', async () => { await press(appRoot.querySelectorAll('.bn-foot-wrap .srow-h').at(-1)); answer = false; await press(button('Xóa hẳn…')); answer = true; await press(button('Xóa hẳn…')); });
  await scenario('edit_text', async () => { await evDo(13, 'Sửa'); fill('#bn-dlg-content', ' Hạnh giấu thư dưới gối '); await save(); });
  await scenario('edit_day', async () => { await evDo(21, 'Sửa'); fill('#bn-dlg-day', '-5'); await save(); });
  await scenario('add', async () => { await press(button('Thêm sự kiện')); fill('#bn-dlg-content', 'Việc mới'); fill('#bn-dlg-day', '7'); await save(); });
"""

_MOON_CASES = r"""
  const phase = ctxObj._bnMoonPhase, daysApart = (iso, target) => { const d = Math.abs(phase(iso) - target); return Math.min(d, 1 - d) * 29.530588853; };
  const svgOf = iso => ctxObj._bnMoonIcon(iso), lit = iso => /^M0 -11A11 11 0 0 ([01]) 0 11A([\d.]+) 11 0 0 ([01]) 0 -11Z$/.exec(svgOf(iso).querySelector('.moon-lit').getAttribute('d')).slice(1).map(Number);
  await check('tuổi trăng của các ngày đã biết', async () => {
    for (const [target, dates] of [[0, ['2000-01-06', '2024-04-08', '1999-08-11']], [0.25, ['1969-07-22']], [0.5, ['2000-01-21', '2015-09-28']], [0.75, ['2000-01-28']]]) for (const d of dates) assert.ok(daysApart(d, target) <= 1, `${d} lệch ${daysApart(d, target)} ngày`);
  });
  await check('năm dưới 100 không bị hiểu thành 19xx; hai đầu lịch vẫn tính được', async () => {
    const days = (a, b) => (Date.parse(b) - Date.parse(a)) / 864e5, moved = (a, b) => (((phase(b) - phase(a) - days(a, b) / 29.530588853) % 1) + 1.5) % 1 - 0.5;
    assert.ok(Math.abs(moved('0071-08-03', '1971-08-03')) < 1e-6); assert.ok(Math.abs(phase('0071-08-03') - phase('1971-08-03')) > 0.01);
    for (const d of ['0001-01-01', '0099-12-31', '9999-12-31', '2024-02-29']) { const p = phase(d); assert.ok(p >= 0 && p < 1, d); }
  });
  await check('phía sáng: đang lớn thì bên phải, đang khuyết thì bên trái', async () => {
    // cung ngoài: 1 là nửa phải; cung trong cùng số với cung ngoài thì phần sáng quá nửa
    for (const [iso, side, inner] of [['2000-01-10', 1, 0], ['2000-01-17', 1, 1], ['2000-01-25', 0, 0], ['2000-02-02', 0, 1]]) { const [outer, , edge] = lit(iso); assert.deepStrictEqual([outer, edge], [side, inner], iso); }
    assert.ok(lit('2000-01-21')[1] > 10.8 && lit('2000-01-06')[1] > 10.5 && lit('2000-01-14')[1] < 2.5);
  });
  await check('lời của hình', async () => { const s = svgOf('2000-01-21'); assert.strictEqual(s.getAttribute('role'), 'img'); assert.strictEqual(s.getAttribute('aria-label'), 'Trăng đêm ấy'); assert.strictEqual(find('title', s).textContent, 'Trăng đêm ấy'); });
"""

_CHECKS = r"""
  const head = id => find(`#ev-${id}-h`), isOpen = el => el.getAttribute('aria-expanded') === 'true';
  const group = key => find(`[data-bn-group="${key}"]`), groupHead = key => find('.act-h', group(key));
  const shown = (root = appRoot) => root.querySelectorAll('.ev').map(r => Number(r.id.slice(3)));
  const meta = id => { const m = row(id).querySelector('.ev-meta'); return m ? m.textContent : ''; };
  const actions = id => row(id).querySelectorAll('.ev-acts button').map(b => b.textContent);
  const filter = async (k, v) => { if (k === 'mode') return press('#bn-f-' + v); find('#bn-' + k).focus(); choose('#bn-' + k, v); await settle(); };
  const at = () => { assert.ok(appRoot.contains(doc.activeElement), 'Con trỏ rơi khỏi màn'); return doc.activeElement.id; };
  const fail500 = () => { const e = new Error('Hỏng'); e.status = 500; e.resolved = true; throw e; };
  let release; const hold = () => { writeReply = () => new Promise(r => { release = r; }); };

  await eventCheck('hồi đã vào tóm tắt thì gập, hồi đang viết thì mở; tên hồi ghép chung', async () => {
    await open(); assert.deepStrictEqual(appRoot.querySelectorAll('[data-bn-group]').map(g => g.dataset.bnGroup), ['pre', 'act-1', 'act-2', 'no-act', 'no-chapter']);
    assert.deepStrictEqual(appRoot.querySelectorAll('.act-t').map(t => t.textContent), ['Trước khi mở truyện (1)', 'Hồi 1 · Trước mùa nước', 'Hồi 2 · Lũ về', 'Chưa thuộc hồi nào', 'Việc không gắn chương (1)']);
    assert.deepStrictEqual(appRoot.querySelectorAll('.act-n').map(t => t.textContent), ['Việc xảy ra trước ngày truyện 1, không có trên trang.', 'chương 1–2 · 2 sự kiện, 1 quan trọng · đã vào tóm tắt hồi', 'chương 3–4 · 5 sự kiện, 1 quan trọng · Đang viết', '1 sự kiện', 'Việc bạn tự ghi mà chưa gắn chương nào, và việc ngoài trang xảy ra sau khi mở truyện.']);
    assert.deepStrictEqual(['pre', 'act-1', 'act-2', 'no-act', 'no-chapter'].map(k => isOpen(groupHead(k))), [false, false, true, false, false]); assert.strictEqual(find('.bn-g-b', group('act-1')).childNodes.length, 0, 'Khép thì chưa dựng');
    await press(groupHead('act-1')); assert.deepStrictEqual(shown(group('act-1')), [11, 12]); assert.ok(group('act-1').textContent.includes('Hồi này đã gộp')); await open(); assert.ok(isOpen(groupHead('act-1')), 'Vào lại vẫn nhớ');
    await showAll(); assert.deepStrictEqual(shown().sort(), [11, 12, 13, 14, 15, 16, 17, 18, 19, 21]);
  });

  await eventCheck('sách chỉ còn hồi đã gộp thì gập cả; sách không chia hồi thì mở sẵn', async () => {
    acts = [makeAct(1, 1, 'Một', 'closed', 'merged', [1, 2, 3, 4])]; await open(); assert.ok(!isOpen(groupHead('act-1')));
    acts = [makeAct(1, 1, 'Một', 'closed', 'none', [1, 2, 3, 4])]; await open(); assert.ok(isOpen(groupHead('act-1'))); acts = []; await open(); assert.ok(isOpen(groupHead('no-act'))); assert.ok(!isOpen(groupHead('pre')));
  });

  await eventCheck('ngày: trăng, ngày lịch, mốc, khoảng, không rõ, thuyền ở ngày cuối', async () => {
    await open(); await showAll(); const days = group('act-2').querySelectorAll('.day'); assert.deepStrictEqual(days.map(d => find('b', d).textContent), ['Ngày 3', 'Ngày 4', 'Khoảng ngày 6']);
    assert.deepStrictEqual(days[1].querySelectorAll('small').slice(0, 2).map(s => s.textContent), ['ngày lịch 4', 'Đêm hội']); assert.deepStrictEqual(days.map(d => d.querySelectorAll('.moon').length), [1, 1, 1], 'Ngày khoảng cũng có trăng');
    assert.deepStrictEqual(days.map(d => d.dataset.stop), ['done', 'done', 'now']); const none = find('.day', group('no-act')); assert.ok(find('b', none).textContent === 'Không rõ ngày' && !none.querySelector('.moon')); assert.strictEqual(find('.day', group('pre')).querySelectorAll('.moon').length, 1);
    for (const e of events) { e.story_date_iso = null; e.story_date_text = ''; } await open(); assert.strictEqual(appRoot.querySelectorAll('.moon').length, 0, 'Sách không dùng lịch thì không vẽ trăng'); assert.strictEqual(find('.day-l', group('act-2')).textContent, 'Ngày 3');
  });

  await eventCheck('mỗi sự kiện hai dòng', async () => {
    await open(); await showAll(); assert.strictEqual(find('.ev-t', row(12)).textContent, 'Lụa <b>cãi</b> nhau'); assert.strictEqual(appRoot.querySelectorAll('.ev-b').length, 0, 'Chưa bấm thì chưa có phần còn lại');
    assert.deepStrictEqual([11, 12, 13, 14, 15, 16, 17, 19, 21].map(meta), ['quan trọng, buổi sáng, chương 1, Hạnh', 'phụ, chương 2, Lụa, tạm quên', 'đã ghim, ban đêm, chương 3, Hạnh, Thành biết lén', 'phụ, chương 3, Hạnh, Thành, Lụa và 2 người nữa', 'quan trọng, chương 4', 'chương 4, Thành', '', 'Chương 9 (đang ở thùng rác)', 'chương 4']);
    assert.ok(row(15).classList.contains('is-hi') && row(12).classList.contains('is-lo'));
  });

  await eventCheck('bấm mới thấy phần còn lại và nút', async () => {
    await open(); await showAll(); await press(head(13)); assert.ok(isOpen(head(13))); const quote = find('blockquote', row(13)); assert.ok(quote.hidden, 'Câu trích mặc định ẩn'); await press(button('Xem câu trong chương', row(13))); assert.ok(!quote.hidden && quote.textContent === 'Đừng nói với ai.');
    const kv = id => row(id).querySelectorAll('dt').map((dt, i) => [dt.textContent.replace(/ i?$/, '').trim(), row(id).querySelectorAll('dd')[i].textContent]);
    assert.deepStrictEqual(kv(13), [['Loại', 'lời nói'], ['Người liên quan', 'Hạnh'], ['Người biết lén', 'Thành'], ['Mức', 'Bình thường']]); assert.deepStrictEqual(actions(13), ['Sửa', 'Bỏ ghim', 'Đặt là quan trọng', 'Mở chương 3', 'Bỏ vào thùng rác']);
    await press(head(15)); assert.deepStrictEqual(kv(15).slice(1), [['Người liên quan', 'Chưa ghi'], ['Mức', 'Quan trọng, do bạn đặt']]); assert.deepStrictEqual(actions(15), ['Sửa', 'Ghim', 'Mở chương 4', 'Bỏ vào thùng rác']);
    await press(head(18)); assert.deepStrictEqual(kv(18)[2], ['Việc ngoài trang', 'gắn với: Dây neo']); await press(head(12)); assert.ok(row(12).textContent.includes('Việc phụ đã 15 chương không được dùng tới')); await press(head(19)); assert.ok(!actions(19).some(t => t.startsWith('Mở chương')));
    await press(head(14)); assert.strictEqual(kv(14)[1][1], 'Hạnh, Thành, Lụa, Đắc, Vạc'); await press('#ev-13-open'); assert.strictEqual(wentTo, '#/chapters/83/read'); await press(head(13)); assert.ok(!isOpen(head(13)) && !row(13).querySelector('.ev-b')); await press(head(13)); assert.strictEqual(row(13).querySelectorAll('.ev-b').length, 1);
  });

  await eventCheck('bộ lọc: số đếm, cộng nhau, Bỏ lọc, không có kết quả', async () => {
    await open(); assert.deepStrictEqual(appRoot.querySelectorAll('[data-bn-filter]').map(b => b.textContent), ['Tất cả 10', 'Quan trọng 2', 'Đã ghim 1']); assert.ok(!appRoot.querySelector('#bn-f-clear'));
    await filter('mode', 'hi'); assert.strictEqual(at(), 'bn-f-hi'); assert.deepStrictEqual(shown(), [11, 15], 'Hồi đang gập mà có kết quả thì tự mở'); assert.strictEqual(find('.act-n', group('pre')).textContent, '0 sự kiện');
    assert.ok(!group('no-act').querySelector('button'), 'Nhóm không có kết quả thì không bấm mở'); await filter('who', '5'); assert.strictEqual(at(), 'bn-who'); assert.deepStrictEqual(shown(), [11]); assert.ok(find('.act-n', group('act-2')).textContent.startsWith('Không có sự kiện nào khớp bộ lọc'));
    await filter('kind', 'reveal'); assert.deepStrictEqual(shown(), []); await press('#bn-f-clear'); assert.strictEqual(at(), 'bn-f-all'); assert.ok(!appRoot.querySelector('#bn-f-clear')); assert.strictEqual(find('#bn-who').value, ''); assert.ok(!isOpen(groupHead('act-1')) && isOpen(groupHead('act-2')), 'Bỏ lọc thì nhóm về như trước');
    await filter('who', '6'); assert.deepStrictEqual(shown(), [13, 14, 16], 'Tính cả người biết lén'); await filter('kind', 'talk'); assert.deepStrictEqual(shown(), [13]); assert.deepStrictEqual(find('#bn-who').options.map(o => o.textContent), ['Mọi nhân vật', 'Đắc', 'Hạnh', 'Lụa', 'Thành', 'Vạc']);
  });

  await eventCheck('bốn sự kiện gần nhất: tới đúng chỗ dù hồi gập hay bộ lọc giấu', async () => {
    await open(); assert.deepStrictEqual(appRoot.querySelectorAll('.recent li').map(l => l.textContent), ['Vớt được mái chèongày 6 · chương 4', 'Thành gọi đòngày 4 · chương 4', 'Đò trôingày 4 · chương 4', 'Cả nhà ăn cơmngày 3 · chương 3']);
    await press(groupHead('act-2')); assert.ok(find('.bn-g-b', group('act-2')).hidden); await press('#bn-recent-16'); assert.strictEqual(at(), 'ev-16-h'); assert.ok(isOpen(head(16)) && isOpen(groupHead('act-2'))); assert.deepStrictEqual(scrolled, ['ev-16-h']);
    await filter('mode', 'pin'); assert.ok(!row(14)); await press('#bn-recent-14'); assert.strictEqual(at(), 'ev-14-h'); assert.ok(isOpen(head(14))); assert.strictEqual(find('#bn-f-all').getAttribute('aria-pressed'), 'true');
    await filter('mode', 'hi'); await press('#bn-recent-15'); assert.strictEqual(find('#bn-f-hi').getAttribute('aria-pressed'), 'true', 'Bộ lọc không giấu thì giữ'); assert.strictEqual(at(), 'ev-15-h');
  });

  await eventCheck('ghim, đặt mức: dòng vẫn mở, con trỏ còn', async () => {
    await open(); await press(head(16)); await press('#ev-16-pin'); assert.ok(isOpen(head(16)) && meta(16).startsWith('đã ghim')); assert.strictEqual(at(), 'ev-16-pin'); assert.strictEqual(find('#ev-16-pin').textContent, 'Bỏ ghim'); assert.ok(said().startsWith('Đã ghim.'));
    await press('#ev-16-imp'); assert.strictEqual(at(), 'ev-16-h', 'Nút đã ẩn thì con trỏ về tên sự kiện'); assert.ok(meta(16).startsWith('quan trọng, đã ghim')); assert.strictEqual(said(), 'Đã đặt là quan trọng.');
    await filter('mode', 'pin'); await press('#ev-16-pin'); assert.ok(!row(16)); assert.strictEqual(at(), 'ev-13-h', 'Bộ lọc giấu mất thì con trỏ sang sự kiện bên cạnh');
  });

  await eventCheck('bỏ, hoàn tác', async () => {
    await open(); await press(head(16)); await press('#ev-16-trash'); assert.ok(!row(16)); assert.strictEqual(at(), 'ev-21-h'); assert.ok(has('Thùng rác (2)')); assert.strictEqual(toasts.at(-1).opts.actionLabel, 'Hoàn tác'); doc.activeElement = doc.body; await undo(); assert.ok(isOpen(head(16))); assert.strictEqual(at(), 'ev-16-h'); assert.strictEqual(said(), 'Đã lấy lại sự kiện.');
    await showAll(); await press(head(17)); await press('#ev-17-trash'); assert.ok(!appRoot.querySelector('[data-bn-group="pre"]')); assert.ok(shown().length === 9);
  });

  await eventCheck('lỗi 500 và chậm mà bấm nhiều lần', async () => {
    await open(); await press(head(16)); writeReply = fail500; await press('#ev-16-pin'); await press('#ev-16-imp'); await press('#ev-16-trash'); assert.strictEqual(writes.length, 3); assert.strictEqual(meta(16), 'chương 4, Thành'); assert.ok(isOpen(head(16)));
    hold(); for (const k of ['pin', 'trash']) { const b = find(`#ev-16-${k}`); b.click(); b.click(); await settle(); b.click(); await settle(); assert.strictEqual(writes.length, k === 'pin' ? 4 : 5); release(); await settle(); } assert.ok(!row(16));
  });

  await eventCheck('đã ghi mà tải lại hỏng: danh sách cũ còn, có nút Tải lại', async () => {
    await open(); await press(head(16)); failGet = '/story_events'; await press('#ev-16-pin'); assert.ok(has('Chưa tải được bản mới') && row(16)); failGet = ''; await press(button('Tải lại')); assert.ok(!has('Chưa tải được bản mới') && meta(16).startsWith('đã ghim'));
  });

  await eventCheck('ngày lùi, việc tiếp theo, sách trống', async () => {
    backward = [{ chapter_id: 84, chapter_number: 4, story_day_start: 2, previous_chapter_number: 3, previous_story_day_start: 3 }]; await open(); assert.ok(find('.bn-warn-box').textContent.includes('Ngày lùi ở chương 4.')); assert.ok(find('.w-next-slot').textContent.includes('Chương 4 bắt đầu ở ngày 2')); await press(find('button', find('.w-next-slot'))); assert.strictEqual(wentTo, '#/chapters/84/edit');
    backward = []; resave = { id: 84, number: 4 }; await open(); assert.ok(find('.w-next-slot').textContent.includes('đã sửa sau lần ghi biên niên')); resave = null; await open(); assert.ok(find('.w-next-slot').textContent.includes('Các hồi đã'), find('.w-next-slot').textContent);
    events = []; await open(); assert.ok(has('Biên niên còn trống.')); assert.strictEqual(appRoot.querySelectorAll('.act').length, 0); assert.ok(!appRoot.querySelector('.recent')); await press(appRoot.querySelectorAll('button').filter(b => b.textContent.trim() === 'Thêm sự kiện').at(-1)); assert.ok(!dialog().hidden);
  });
"""


def test_event_payloads_match_old_app(tmp_path: Path) -> None:
    """Ghim, đặt mức, bỏ, hoàn tác, lấy lại, xóa hẳn, sửa, thêm: gửi đúng gói như trước 8c.10."""
    payloads = json.loads(_PAYLOADS.read_text(encoding="utf-8"))
    world_ui._run(_SETUP + _PAYLOAD_CASES, tmp_path, payloads=payloads)


def test_moon_phase_on_known_dates(tmp_path: Path) -> None:
    """Trăng non, trăng tròn, bán nguyệt đã biết lệch không quá một ngày; đúng phía sáng."""
    world_ui._run(_SETUP + _MOON_CASES, tmp_path)


def test_event_list_filters_and_actions(tmp_path: Path) -> None:
    """Nhóm gập, ngày, hai dòng, bộ lọc, sự kiện gần nhất, các nút, lỗi mạng và con trỏ."""
    world_ui._run(_SETUP + _CHECKS, tmp_path)
