"""Kiểm thử 8c.9 phần 6: chỗ bốn thẻ Cốt truyện chạm nhau.

Liên kết qua lại mở đúng mục, chữ chưa lưu đều được hỏi, đổi thẻ nhanh không lẫn nội dung.
"""

from __future__ import annotations

from pathlib import Path

from tests import test_ui_plot_8b8c as base

_CASES = r"""
  const I = DATA.ids, B = `/api/books/${DATA.book.id}`, failures = [], clone = x => JSON.parse(JSON.stringify(x));
  for (const rel of ['web/js/plot_threads.js']) vm.runInContext(fs.readFileSync(path.join(REPO, rel), 'utf8'), vmCtx, { filename: rel });
  const kept = new Map(); ctxObj.localStorage = { getItem: k => kept.get(k) ?? null, setItem: (k, v) => { kept.set(k, String(v)); }, removeItem: k => { kept.delete(k); } };
  const settle = async () => { for (let i = 0; i < 15; i++) await flush(); };
  const ADD = { plot_units: 'pu-add-arc', plot_threads: 'pt-add-btn', foreshadows: 'mn-add-btn', story_facts: 'ab-add-btn' };
  let apis, gate;
  const reset = () => {
    apis = clone(DATA.apis); apis['/api/books'] = [clone(DATA.book)]; gate = null; doc.activeElement = null;
    vm.runInContext('_uiCloseDialog(false); _sfActiveDirtyCheck = null; _mnActiveDirtyCheck = null; _sfExpandedIds.clear()', vmCtx);
    const ask = doc.getElementById('ui-confirm-dialog'); if (ask) ask.hidden = true;
    customApiHandler = async (url, req) => {
      if ((req.method || 'GET') !== 'GET') throw new Error('Không được ghi: ' + url);
      if (gate) await gate(url);
      return url in apis ? clone(apis[url]) : [];
    };
  };
  const go = async tab => { loc.hash = '#/world/' + tab; await ctxObj.renderWorldScreen(appRoot, tab, null); await settle(); };
  const check = async (name, run) => { try { reset(); await run(); } catch (e) { failures.push(name + ' ' + (e && e.stack || e)); } };
  const find = sel => { const el = doc.body.querySelector(sel); assert.ok(el, 'Không thấy ' + sel); return el; };
  const openRow = id => { const r = find('#' + id); if (!r.classList.contains('is-open')) r.querySelector('.srow-h').click(); return r; };
  const landed = id => { const r = find('#' + id); assert.ok(r.classList.contains('is-open'), id + ' phải mở'); assert.ok(r.contains(doc.activeElement), 'Con trỏ phải ở ' + id); };

  await check('liên kết qua lại', async () => {
    await go('story_facts'); openRow('ab-' + I.sfSecret).querySelector('.kv .link').click();
    assert.strictEqual(loc.hash, '#/world/foreshadows'); await go('foreshadows'); landed('mn-' + I.fsDue9);
    vm.runInContext('_sfExpandedIds.clear()', vmCtx);
    const back = find('#mn-' + I.fsDue9).querySelectorAll('.kv .link').find(b => b.textContent.trim() === apis[`${B}/story_facts?include_deleted=true`].find(f => f.id === I.sfSecret).label);
    assert.ok(back); back.click(); assert.strictEqual(loc.hash, '#/world/story_facts'); await go('story_facts'); landed('ab-' + I.sfSecret);
    vm.runInContext('_sfExpandedIds.clear()', vmCtx); await go('story_facts');
    assert.ok(!find('#ab-' + I.sfSecret).classList.contains('is-open'), 'Mở lại màn thì không nhảy lần nữa');
  });

  for (const tab of Object.keys(ADD)) await check('chữ chưa lưu ở ' + tab, async () => {
    await go(tab); assert.strictEqual(vm.runInContext('_worldBeforeUnloadHandler', vmCtx) !== null, true);
    const unload = () => { let held = false; vm.runInContext('_worldBeforeUnloadHandler', vmCtx)({ preventDefault() { held = true; } }); return held; };
    const guard = vm.runInContext('_beforeLeaveGuard', vmCtx);
    assert.strictEqual(unload(), false); assert.strictEqual(await guard(), true);
    find('#' + ADD[tab]).click(); await settle();
    const box = doc.body.querySelectorAll('input,textarea').find(e => (!e.type || e.type === 'text' || e.tagName === 'TEXTAREA') && !e.hidden && !e.disabled && (dialog.hidden ? appRoot : dialog).contains(e));
    assert.ok(box, 'Phải có ô để gõ'); box.value = 'Chữ chưa lưu'; box.dispatchEvent({ type: 'input', target: box }); await settle();
    assert.strictEqual(unload(), true, 'Tải lại trang phải hỏi');
    let answer = null; const leaving = guard().then(v => { answer = v; }); await settle();
    const ask = [doc.getElementById('ui-confirm-dialog'), dialog].find(d => d && !d.hidden && /chưa lưu/i.test(d.textContent)); assert.ok(ask, 'Rời màn phải hỏi'); assert.strictEqual(answer, null);
    ask.querySelectorAll('button').filter(b => !b.dataset.info && b.textContent.trim() && !b.classList.contains('btn-danger'))[0].click(); await settle(); await leaving;
    assert.strictEqual(answer, false, 'Ở lại'); assert.ok(doc.body.contains(box)); assert.strictEqual(box.value, 'Chữ chưa lưu');
  });

  const orders = [['story_facts', 'foreshadows', 'plot_threads', 'plot_units'], ['plot_units', 'plot_threads', 'foreshadows', 'story_facts'], ['foreshadows', 'story_facts', 'foreshadows']];
  for (const order of orders) for (const lateFirst of [true, false]) await check(`đổi nhanh ${order} ${lateFirst}`, async () => {
    const waiting = []; gate = () => new Promise(r => waiting.push(r)); const last = order.at(-1);
    const runs = order.map(tab => { loc.hash = '#/world/' + tab; return ctxObj.renderWorldScreen(appRoot, tab, null); });
    const seen = () => Object.keys(ADD).filter(t => doc.getElementById(ADD[t]));
    for (let n = 0; n < 400; n++) {
      await flush(); if (!waiting.length) { await settle(); if (!waiting.length) break; }
      (lateFirst ? waiting.pop() : waiting.shift())(); await flush();
      assert.ok(appRoot.children.length > 0, 'Màn không được trống'); assert.ok(seen().every(t => t === last), 'Lẫn thẻ ' + seen());
    }
    await Promise.all(runs); await settle(); assert.deepStrictEqual(seen(), [last]);
  });
  assert.ok(!failures.length, failures.join('\n\n'));
})().catch((err) => { console.error(err); process.exit(1); });
"""


def test_plot_tabs_links_unsaved_text_and_fast_switching(tmp_path: Path) -> None:
    """Bốn thẻ mở đúng mục khi đi qua lại, hỏi khi còn chữ, không lẫn khi máy chủ chậm."""
    data = base._build_full_fixture(tmp_path)[0]
    start = base._NODE_HARNESS.split("  // === 1. MẠCH NGẦM ===")[0]
    base._run_node(start + _CASES, data, tmp_path)
