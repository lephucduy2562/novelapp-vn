"""Kiểm thử 8c.9 phần 6: danh sách sự thật, chữ trên dòng, gói gửi và chữ đang gõ ở Ai biết gì.

Dùng lại DOM giả và dữ liệu của test_ui_plot_8b8c.
Gói gửi trong story_fact_payloads_8c9.json được ghi từ mã ở 7f47adf, trước khi sửa phần này.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_ui_plot_8b8c as base

_PAYLOADS = Path(__file__).with_name("story_fact_payloads_8c9.json")

_SETUP = r"""
  const I = DATA.ids, B = `/api/books/${DATA.book.id}`, failures = [];
  const clone = x => JSON.parse(JSON.stringify(x));
  const LIST = `${B}/story_facts?include_deleted=true`, CHARS = `${B}/characters?include_deleted=true`;
  let apis, writes, writeReply, failGet;
  const settle = async () => { for (let i = 0; i < 12; i++) await flush(); };
  const fact = id => apis[LIST].find(f => f.id === id);
  const saved = { id: 990, deleted: 0, knowledge: [], common_knowledge: 0, author_only: 0 };
  const reset = () => {
    apis = clone(DATA.apis); writes = []; writeReply = () => clone(saved); failGet = '';
    toasts.length = 0; loc.hash = '#/world/story_facts';
    vm.runInContext(`_uiCloseMenu(); _uiCloseDialog(false); _plotPendingWrites.clear(); _sfExpandedIds = new Set();
      _sfRestExpanded = false; _sfActiveDirtyCheck = null`, vmCtx);
    const ask = doc.getElementById('ui-confirm-dialog'); if (ask) ask.hidden = true;
    doc.activeElement = null;
    customApiHandler = async (url, req) => {
      const method = req.method || 'GET';
      if (method !== 'GET') { writes.push(clone({ url, method, body: req.body ?? null })); return writeReply(url, req); }
      if (failGet && url.includes(failGet)) { const e = new Error('Tải hỏng'); e.resolved = true; throw e; }
      return url in apis ? clone(apis[url]) : [];
    };
  };
  const render = async (o = {}) => { await ctxObj.renderStoryFactsSubsection(appRoot, DATA.book, { ...o }); await settle(); };
  const check = async (name, run) => { try { reset(); await run(); } catch (e) { failures.push(name + ' ' + (e && e.stack || e)); } };
  const find = (sel, root = doc.body) => { const el = root.querySelector(sel); assert.ok(el, 'Không thấy ' + sel); return el; };
  const button = (text, root = appRoot) => {
    const b = root.querySelectorAll('button').find(x => x.textContent.trim() === text); assert.ok(b, 'Không thấy nút ' + text); return b;
  };
  const press = async b => { b.focus(); b.click(); await settle(); };
  const row = id => find('#ab-' + id);
  const openRest = () => {
    const g = appRoot.querySelectorAll('.srow').find(r => /^Ai cũng biết.*hùng rác \(/.test(r.querySelector('.srow-t').textContent));
    assert.ok(g, 'Không thấy nhóm cuối'); if (!g.classList.contains('is-open')) g.querySelector('.srow-h').click(); return g;
  };
  const open = id => { const r = row(id); if (!r.classList.contains('is-open')) r.querySelector('.srow-h').click(); return r; };
  const act = async (id, text) => press(button(text, open(id)));
  const viaMenu = async (id, text) => {
    const m = open(id).querySelector('[aria-haspopup="menu"]'); m.focus(); m.click();
    const it = menu.querySelectorAll('button').find(b => b.textContent.trim().startsWith(text)); assert.ok(it, text); it.click(); await settle();
  };
  const asking = () => { const a = doc.getElementById('ui-confirm-dialog'); return a && !a.hidden ? a : dialog; };
  const type = (sel, v) => { const el = find(sel); el.focus(); el.value = v; el.dispatchEvent({ type: 'input', target: el }); return el; };
  const choose = (sel, v) => { const el = find(sel); el.value = String(v); el.dispatchEvent({ type: 'change', target: el }); };
  const save = async text => press(button(text, dialog));
  const undo = async () => { const o = toasts.at(-1).opts; await (o.onAction || o.onUndo)(); await settle(); };
"""

# Chạy được cả trên mã cũ lẫn mã mới, vì chỉ tìm nút theo chữ.
_PAYLOAD_CASES = r"""
  const recorded = {};
  const scenario = (name, run) => check('payload_' + name, async () => {
    fact(I.sfUnlinked).content = 'Nói về C-' + I.hanh;
    Object.assign(fact(I.sfSecret).knowledge[0], { via: 'overheard', source_story_event_id: 5, told_by_character_id: I.hanh, belief_text: 'Tưởng C-' + I.hanh + ' đi rồi' });
    await render(); await run();
    recorded[name] = clone(writes);
    if (DATA.payloads) assert.deepStrictEqual(recorded[name], DATA.payloads[name], name);
  });
  const flags = () => dialog.querySelectorAll('.ui-switch').forEach(s => s.click());
  const adding = () => press(button('Thêm sự thật'));
  await scenario('add_min', async () => { await adding(); type('#ab-dlg-label', ' Tên '); type('#ab-dlg-content', ' Một\nHai '); await save('Lưu sự thật'); });
  await scenario('add_flags', async () => { await adding(); type('#ab-dlg-label', '<b>T</b>'); type('#ab-dlg-content', 'X'); flags(); await save('Lưu sự thật'); });
  await scenario('add_bad', async () => {
    await adding(); await save('Lưu sự thật'); type('#ab-dlg-label', 'x'.repeat(201)); type('#ab-dlg-content', 'A'); await save('Lưu sự thật');
    type('#ab-dlg-label', 'T'); type('#ab-dlg-content', 'x'.repeat(4001)); await save('Lưu sự thật'); assert.strictEqual(writes.length, 0);
    type('#ab-dlg-content', 'x'.repeat(4000)); await save('Lưu sự thật');
  });
  await scenario('edit_untouched', async () => { await act(I.sfUnlinked, 'Sửa sự thật'); await save('Lưu sự thật'); });
  await scenario('edit_full', async () => { await act(I.sfUnlinked, 'Sửa sự thật'); type('#ab-dlg-label', 'Khác'); type('#ab-dlg-content', 'Khác hẳn'); flags(); await save('Lưu sự thật'); });
  await scenario('edit_rest', async () => { openRest(); await act(I.sfCommon, 'Sửa sự thật'); type('#ab-dlg-label', 'Chợ'); await save('Lưu sự thật'); });
  await scenario('common_and_back', async () => { await viaMenu(I.sfUnlinked, 'Đánh dấu ai cũng biết'); await undo(); });
  await scenario('trash_and_back', async () => { await viaMenu(I.sfUnlinked, 'Bỏ vào thùng rác'); await undo(); });
  await scenario('restore', async () => press(button('Lấy lại', openRest())));
  await scenario('purge', async () => { await press(button('Xóa hẳn', openRest())); await press(button('Xóa hẳn', asking())); });
  await scenario('who_add_default', async () => { await act(I.sfUnlinked, 'Thêm người'); await save('Lưu'); });
  for (const [status, how] of [['Ngờ', 'told'], ['Tin sai', 'lied_to'], ['Biết', 'witnessed'], ['Ngờ', 'inferred']]) await scenario('who_add_' + how, async () => {
    await act(I.sfUnlinked, 'Thêm người'); choose('#kn-dlg-who', I.hanh); button(status, dialog).click(); choose('#kn-dlg-how', how);
    type('#kn-dlg-day', ' -12 '); type('#kn-dlg-belief', ' Tin thế '); await save('Lưu');
  });
  await scenario('who_bad', async () => {
    await act(I.sfUnlinked, 'Thêm người'); type('#kn-dlg-day', '1.5'); await save('Lưu'); type('#kn-dlg-day', ''); button('Tin sai', dialog).click(); await save('Lưu');
    type('#kn-dlg-belief', 'x'.repeat(1001)); await save('Lưu'); assert.strictEqual(writes.length, 0); type('#kn-dlg-belief', 'x'.repeat(1000)); await save('Lưu');
  });
  await scenario('who_edit_untouched', async () => { await act(I.sfSecret, 'Sửa'); await save('Lưu'); });
  await scenario('who_edit', async () => { await act(I.sfSecret, 'Sửa'); button('Biết', dialog).click(); choose('#kn-dlg-how', ''); type('#kn-dlg-day', ''); type('#kn-dlg-belief', ''); await save('Lưu'); });
  await scenario('who_reset_and_back', async () => { await act(I.sfSecret, 'Sửa'); await save('Đặt về Chưa biết'); await undo(); });
"""

_CHECKS = r"""
  const who = (id, status, name, more = {}) => ({ id: 7000 + id, story_fact_id: I.sfWatch, character_id: id, character_name: name, status, how: null, since_day: null, belief_text: '', source: 'author', ...more });
  const lineOf = id => row(id).querySelector('.srow-x');
  const groups = r => r.querySelector('.srow-x').querySelectorAll('.kn').map(k => k.className + '|' + k.textContent);
  const errorOnce = network => () => { const e = new Error('Hỏng'); e.resolved = true; if (!network) e.status = 500; throw e; };

  await check('thứ tự dòng và nhóm', async () => {
    fact(I.sfWatch).knowledge = [who(I.thanh, 'knows', 'Thành')]; await render();
    const all = appRoot.querySelectorAll('.srow'), pos = id => all.indexOf(row(id));
    assert.ok(Math.max(pos(I.sfSecret), pos(I.sfUnlinked)) < pos(I.sfWatch)); const rest = find('#ab-rest');
    assert.ok(pos(I.sfWatch) < all.indexOf(rest)); assert.ok(!rest.classList.contains('is-open')); assert.ok(rest.contains(row(I.sfCommon)) && rest.contains(row(I.sfTrash)));
    assert.ok(!all.some(r => /^ab-\d/.test(r.id) && r.classList.contains('is-open')), 'Mục phải gập sẵn');
    fact(I.sfWatch).knowledge = [who(I.thanh, 'believes_false', 'Thành')]; await render();
    assert.ok(appRoot.textContent.includes('Đang giấu hoặc có người hiểu sai (3)'), 'Có người tin sai thì lên nhóm đầu');
  });

  await check('ai biết, ai ngờ, ai tin sai trên dòng', async () => {
    fact(I.sfWatch).knowledge = [...Array.from({ length: 6 }, (_, i) => who(20 + i, 'knows', 'Người ' + i)), who(40, 'suspects', '<b>Hạnh</b>'), who(41, 'believes_false', 'Lụa'), who(42, 'believes_false', 'Toàn')];
    fact(I.sfWatch).reader_knows_from_chapter_number = 4; fact(I.sfUnlinked).knowledge = [];
    Object.assign(fact(I.sfCommon), { knowledge: [] }); await render();
    assert.deepStrictEqual(groups(row(I.sfWatch)), ['kn k|Người 0, Người 1, Người 2, Người 3, Người 4 và 1 người nữa biết', 'kn s|<b>Hạnh</b> ngờ', 'kn f|Lụa, Toàn tin sai']);
    assert.ok(row(I.sfWatch).querySelector('.srow-r').textContent.includes('Người đọc biết từ chương 4'));
    assert.strictEqual(lineOf(I.sfUnlinked).textContent, 'Chưa ai biết'); assert.ok(row(I.sfUnlinked).querySelector('.srow-r').textContent.includes('Bí mật'));
    assert.strictEqual(lineOf(I.sfCommon).textContent, ''); assert.ok(row(I.sfCommon).querySelector('.srow-r').textContent.includes('Ai cũng biết'));
  });

  await check('mở một sự thật', async () => {
    fact(I.sfWatch).knowledge = [who(I.thanh, 'suspects', 'Thành', { how: 'told', since_day: -3, belief_text: 'Tin thế', source: 'ai', ai_chapter_number: 4 }), who(I.hanh, 'knows', 'Hạnh', { since_day: 0 })];
    await render(); const lines = open(I.sfWatch).querySelectorAll('.ab-who');
    assert.strictEqual(lines.length, 2); assert.strictEqual(lines[0].querySelector('small').textContent, 'được kể, từ ngày -3'); assert.ok(lines[0].querySelector('.machine-mark')); assert.ok(lines[0].textContent.includes('Tin thế'));
    assert.strictEqual(lines[1].querySelector('small').textContent, 'từ ngày 0'); assert.ok(lines[1].textContent.includes('Như sự thật'));
    assert.ok(!row(I.sfWatch).querySelectorAll('.srow-h [data-info]').length);
  });

  await check('mọi nhân vật đã có dòng thì khóa Thêm người', async () => {
    fact(I.sfUnlinked).knowledge = apis[CHARS].filter(c => !c.deleted).map(c => who(c.id, 'knows', c.name)); await render(); open(I.sfUnlinked);
    assert.strictEqual(find('#ab-add-who-' + I.sfUnlinked).getAttribute('aria-disabled'), 'true'); assert.ok(row(I.sfUnlinked).textContent.includes('Mọi nhân vật đã có dòng trong bảng.'));
  });

  await check('liên kết mở đúng sự thật ở mọi nhóm', async () => {
    let went; for (const id of [I.sfWatch, I.sfCommon, I.sfTrash]) {
      vm.runInContext('_sfRestExpanded = false; _sfExpandedIds.clear()', vmCtx); await render({ initialExpandedFactId: id });
      assert.ok(row(id).contains(doc.activeElement), 'Con trỏ vào ' + id);
      if (id !== I.sfWatch) assert.ok(find('#ab-rest').classList.contains('is-open'));
      if (id !== I.sfTrash) assert.ok(row(id).classList.contains('is-open') && row(id).querySelector('.kv'));
    }
    await render({ onJumpToForeshadow: id => { went = id; } }); await press(find('.kv .link', open(I.sfSecret))); assert.strictEqual(went, I.fsDue9);
  });

  const actions = [
    ['ai cũng biết', () => { open(I.sfUnlinked).querySelector('[aria-haspopup="menu"]').click(); return menu.querySelectorAll('button')[0]; }, () => find('#ab-rest').contains(row(I.sfUnlinked))],
    ['thùng rác', () => { open(I.sfUnlinked).querySelector('[aria-haspopup="menu"]').click(); return menu.querySelectorAll('button')[1]; }, () => find('#ab-restore-' + I.sfUnlinked)],
    ['lấy lại', () => { openRest(); return find('#ab-restore-' + I.sfTrash); }, () => !appRoot.querySelector('#ab-restore-' + I.sfTrash)],
  ];
  for (const [name, get, moved] of actions) {
    await check('ghi hai lần: ' + name, async () => {
      await render(); let go; writeReply = () => new Promise(r => { go = () => r({}); });
      const b = get(); b.click(); b.click(); await settle(); go(); await settle(); assert.strictEqual(writes.length, 1);
    });
    await check('tải lại hỏng: ' + name, async () => {
      await render(); const b = get(); failGet = '/story_facts'; await press(b); assert.strictEqual(writes.length, 1); assert.ok(moved(), 'Màn phải đổi theo việc đã ghi');
      assert.ok(doc.activeElement?.id && appRoot.contains(doc.activeElement), 'Con trỏ không được rơi');
    });
    for (const network of [true, false]) await check(`lỗi ${network ? 'mạng' : '500'}: ${name}`, async () => {
      await render(); const b = get(); writeReply = errorOnce(network); await press(b); writeReply = () => ({}); await press(get()); assert.strictEqual(writes.length, 2);
    });
  }

  const dialogs = [
    ['thêm sự thật', async () => { await press(button('Thêm sự thật')); type('#ab-dlg-label', 'Tên mới'); }, '#ab-dlg-content', 'Chữ mới', 'Lưu sự thật', () => row(990).textContent.includes('Tên mới')],
    ['sửa sự thật', () => act(I.sfUnlinked, 'Sửa sự thật'), '#ab-dlg-content', 'Chữ sửa', 'Lưu sự thật', () => open(I.sfUnlinked).textContent.includes('Chữ sửa')],
    ['thêm người', () => act(I.sfUnlinked, 'Thêm người'), '#kn-dlg-belief', 'Tin mới', 'Lưu', () => row(I.sfUnlinked).querySelector('.ab-who').textContent.includes('Tin mới')],
    ['sửa người', () => act(I.sfSecret, 'Sửa'), '#kn-dlg-belief', 'Tin sửa', 'Lưu', () => row(I.sfSecret).querySelector('.ab-who').textContent.includes('Tin sửa')],
  ];
  const reply = () => ({ id: 990 });
  for (const [name, start, sel, text, label, shows] of dialogs) {
    for (const network of [true, false]) await check(`hộp ${name}: lỗi ${network ? 'mạng' : '500'} giữ chữ`, async () => {
      await render(); await start(); type(sel, text); writeReply = errorOnce(network); await save(label);
      assert.ok(!dialog.hidden); assert.strictEqual(find(sel).value, text); assert.ok(!dialog.querySelectorAll('*').some(e => e.inert === true), 'Hộp phải mở khóa lại');
      writeReply = reply; await save(label); assert.ok(dialog.hidden); assert.strictEqual(writes.length, 2);
    });
    await check(`hộp ${name}: bấm hai lần, tải lại hỏng`, async () => {
      await render(); await start(); type(sel, text); let go; writeReply = () => new Promise(r => { go = () => r(reply()); });
      const b = button(label, dialog); b.click(); b.click(); await settle(); assert.strictEqual(writes.length, 1); assert.ok(dialog.querySelectorAll('*').some(e => e.inert === true), 'Đang lưu thì khóa hộp');
      failGet = '/story_facts'; go(); await settle(); assert.ok(dialog.hidden); assert.strictEqual(writes.length, 1); assert.ok(shows(), 'Màn phải có chữ vừa ghi'); assert.ok(appRoot.contains(doc.activeElement));
    });
    await check(`hộp ${name}: đóng, Thôi, đổi thẻ đều hỏi`, async () => {
      await render(); await start();
      for (const close of [() => ctxObj._uiRequestCloseDialog(), () => button('Thôi', dialog).click()]) {
        type(sel, text); close(); await settle(); const a = doc.getElementById('ui-confirm-dialog');
        assert.ok(a && !a.hidden, 'Phải hỏi'); a.querySelectorAll('button').find(b => !b.classList.contains('btn-danger') && !b.dataset.info && b.textContent.trim()).click(); await settle();
        assert.ok(!dialog.hidden); assert.strictEqual(find(sel).value, text);
      }
      assert.ok(vm.runInContext('_sfActiveDirtyCheck && _sfActiveDirtyCheck.isDirty()', vmCtx), 'Đổi thẻ, bấm Lùi phải biết còn chữ');
    });
  }

  await check('đặt về chưa biết: tải lại hỏng, rồi hoàn tác', async () => {
    await render(); const before = groups(row(I.sfSecret)); await act(I.sfSecret, 'Sửa'); failGet = '/story_facts'; await save('Đặt về Chưa biết');
    assert.ok(dialog.hidden); assert.ok(!row(I.sfSecret).querySelector('#ab-who-' + I.sfSecret + '-' + I.thanh)); await undo(); assert.deepStrictEqual(groups(row(I.sfSecret)), before); assert.strictEqual(writes.length, 2);
  });

  await check('lần đầu tải hỏng, rồi sách trống', async () => {
    failGet = '/story_facts'; await render({ initialExpandedFactId: I.sfCommon }); assert.ok(find('#ab-add-btn').hidden);
    failGet = ''; await press(find('.msg button', appRoot)); assert.ok(!find('#ab-add-btn').hidden); assert.ok(row(I.sfCommon).contains(doc.activeElement));
    apis[LIST] = []; await render(); await press(find('.pl-pad').querySelectorAll('button').find(b => b.textContent.trim() === 'Thêm sự thật')); assert.ok(find('#ab-dlg-label', dialog));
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
    return base._build_full_fixture(tmp_path_factory.mktemp("ai_biet_gi"))[0]


def _run(cases: str, data: dict, tmp_path: Path) -> None:
    start = base._NODE_HARNESS.split("  // === 1. MẠCH NGẦM ===")[0]
    base._run_node(start + _SETUP + cases + _END, data, tmp_path)


def test_story_fact_payloads_match_old_app(screen_data: dict, tmp_path: Path) -> None:
    """Mọi thao tác ghi gửi đúng gói như trước 8c.9."""
    payloads = json.loads(_PAYLOADS.read_text(encoding="utf-8"))
    _run(_PAYLOAD_CASES, {**screen_data, "payloads": payloads}, tmp_path)


def test_story_fact_list_and_states(screen_data: dict, tmp_path: Path) -> None:
    """Thứ tự dòng, ai biết trên dòng, bấm hai lần, lỗi và con trỏ."""
    _run("  const recorded = {};\n" + _CHECKS, screen_data, tmp_path)
