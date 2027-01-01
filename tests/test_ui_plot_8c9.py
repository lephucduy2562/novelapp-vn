"""Kiểm thử 8c.9 phần 2: khung bốn thẻ Cốt truyện, thứ tự hồi, gói gửi và chữ đang gõ ở Arc và hồi.

Dùng lại DOM giả và dữ liệu của test_ui_plot_8b8b, chỉ thay các ca kiểm ở cuối.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests import test_ui_plot_8b8b as base

_CHECKS = r"""
  const arcOf = act => act.parent_id;
  const unit = (over) => ({ ...structuredClone(DATA.plotUnits.find(u => u.id === id)),
    review_fields: [], stage_items: [], awaiting_outline: null, ...over });
  const arcUnit = (over) => ({ ...structuredClone(DATA.plotUnits.find(u => u.level === 'arc')),
    summary: '', summary_so_far: '', close_suggested: false, ...over });
  const order = () => appRoot.querySelectorAll('.pl-row').map(r => r.id).filter(x => /^act-\d+$/.test(x));
  const isOpen = unitId => find('#act-' + unitId).classList.contains('is-open');
  const down = () => { const e = new Error('Máy chủ lỗi'); e.resolved = true; throw e; };
  const net = () => { const e = new TypeError('Failed to fetch'); e.resolved = true; throw e; };

  // ---- Thứ tự và trạng thái mở sẵn ----
  await check('order_writing_first', async c => {
    unitsState = [
      arcUnit({ id: 901, status: 'closed' }),
      arcUnit({ id: 902, status: 'planned' }),
      arcUnit({ id: 903, status: 'active' }),
      unit({ id: 911, parent_id: 901, status: 'closed', act_number: 1 }),
      unit({ id: 912, parent_id: 902, status: 'planned', act_number: 2 }),
      unit({ id: 913, parent_id: 903, status: 'closed', act_number: 3 }),
      unit({ id: 914, parent_id: 903, status: 'planned', act_number: 4 }),
      unit({ id: 915, parent_id: 903, status: 'active', act_number: 5 }),
      unit({ id: 916, parent_id: null, status: 'planned', act_number: 6 }),
    ];
    await c.units();
    assert.deepStrictEqual(order(), ['act-915', 'act-914', 'act-913', 'act-912', 'act-911', 'act-916']);
    assert.ok(isOpen(915), 'Hồi đang viết phải mở sẵn');
    for (const n of [911, 912, 913, 914, 916]) assert.ok(!isOpen(n), 'Hồi khác phải gập: ' + n);
    assert.strictEqual(find('#pu-closed-arcs-h').getAttribute('aria-expanded'), 'false');
    assert.strictEqual(find('#pu-loose-acts-h').getAttribute('aria-expanded'), 'false');
    assert.ok(find('#pu-closed-arcs').contains(find('#act-911')));
    assert.ok(find('#pu-loose-acts').contains(find('#act-916')));
    assert.ok(find('#pu-loose-acts-h').textContent.includes('Hồi chưa gắn arc (1)'));
  });
  await check('order_no_writing', async c => {
    unitsState = [
      arcUnit({ id: 921, status: 'active' }),
      unit({ id: 922, parent_id: 921, status: 'closed', act_number: 1 }),
      unit({ id: 923, parent_id: 921, status: 'planned', act_number: 2 }),
    ];
    await c.units();
    assert.deepStrictEqual(order(), ['act-923', 'act-922']);
    assert.ok(!isOpen(922) && !isOpen(923));
    assert.ok(!appRoot.querySelector('.pl-now'));
  });
  await check('order_many_writing', async c => {
    unitsState = [
      arcUnit({ id: 931, status: 'active' }),
      arcUnit({ id: 932, status: 'closed' }),
      unit({ id: 933, parent_id: 931, status: 'planned', act_number: 1 }),
      unit({ id: 934, parent_id: 932, status: 'active', act_number: 2 }),
      unit({ id: 935, parent_id: null, status: 'active', act_number: 3 }),
      unit({ id: 936, parent_id: 99999, status: 'active', act_number: 4 }),
    ];
    await c.units();
    assert.deepStrictEqual(order(), ['act-935', 'act-936', 'act-934', 'act-933']);
    for (const n of [934, 935, 936]) assert.ok(isOpen(n), 'Mọi hồi đang viết đều mở sẵn: ' + n);
    assert.ok(!appRoot.querySelector('#pu-closed-arcs'), 'Arc còn hồi đang viết không nằm trong nhóm gập');
    assert.ok(!appRoot.querySelector('#pu-loose-acts'));
  });
  await check('order_empty', async c => {
    unitsState = [];
    await c.units();
    assert.deepStrictEqual(order(), []);
    assert.ok(!appRoot.querySelector('.arc'));
    assert.strictEqual(appRoot.querySelectorAll('.pl-bar .tab').length, 4);
    button('Thêm arc', find('.pl-bar-acts'));
    button('Thêm hồi', find('.pl-bar-acts'));
  });
  await check('arc_without_acts', async c => {
    unitsState = [arcUnit({ id: 941, status: 'active' })];
    await c.units();
    assert.ok(find('.arc').textContent.includes('Arc này chưa có hồi nào.'));
  });
  await check('collapse_kept_then_new_writing_opens', async c => {
    unitsState = [
      arcUnit({ id: 951, status: 'active' }),
      unit({ id: 952, parent_id: 951, status: 'active', act_number: 1 }),
      unit({ id: 953, parent_id: 951, status: 'planned', act_number: 2 }),
    ];
    await c.units();
    find('#act-952-h').click();
    await add('Thêm arc');
    assert.ok(!isOpen(952), 'Khép hồi đang viết thì lần vẽ lại vẫn khép');
    unitsState = unitsState.map(u => u.id === 952 ? { ...u, status: 'closed' } : u.id === 953 ? { ...u, status: 'active' } : u);
    type('#pu-add-title', 'Arc mới');
    submit(find('#pu-add-title').closest('form'));
    await pause(); await pause();
    assert.ok(isOpen(953), 'Hồi vừa thành đang viết phải mở');
    assert.ok(!isOpen(952));
  });
  await check('review_in_folded_group', async c => {
    unitsState = [
      arcUnit({ id: 961, status: 'active' }),
      unit({ id: 962, parent_id: null, status: 'planned', act_number: 1, stage_notes: 'Mưa',
        review_fields: ['end_state'], stage_items: [{ line: 'Mưa', needs_review: true }] }),
    ];
    await c.units();
    doc.activeElement = null;
    find('.next button').click();
    await pause();
    assert.strictEqual(find('#pu-loose-acts-h').getAttribute('aria-expanded'), 'true', 'Phải mở nhóm chứa hồi cần xem');
    assert.ok(isOpen(962));
    assert.strictEqual(doc.activeElement.id, 'act-962-h');
  });

  // ---- Gói gửi: giống mã trước 8c.9 ----
  await check('payload_add_arc', async c => {
    await c.units();
    button('Thêm arc').click(); await pause();
    type('#pu-add-title', 'Arc <b>mới</b>');
    type('#pu-add-purpose', 'Mục đích arc');
    submit(find('#pu-add-title').closest('form')); await pause();
    assert.deepStrictEqual(JSON.parse(JSON.stringify(c.writes)), PAYLOADS.addArc);
  });
  await check('payload_add_act', async c => {
    await c.units();
    button('Thêm hồi').click(); await pause();
    type('#pu-add-title', 'Hồi mới');
    type('#pu-add-purpose', 'Vì sao');
    type('#pu-add-start', 'Mở');
    type('#pu-add-end', 'Kết');
    type('#pu-add-turn', 'Ngoặt');
    type('#pu-add-stages', 'Mưa\nLên đê');
    type('#pu-add-plan', '4');
    submit(find('#pu-add-title').closest('form')); await pause();
    assert.deepStrictEqual(JSON.parse(JSON.stringify(c.writes)), PAYLOADS.addAct);
  });
  await check('payload_add_blank_name', async c => {
    await c.units();
    button('Thêm hồi').click(); await pause();
    submit(find('#pu-add-title').closest('form')); await pause();
    assert.deepStrictEqual(JSON.parse(JSON.stringify(c.writes)), PAYLOADS.addBlank);
  });
  await check('payload_edit_act', async c => {
    await c.units();
    await editAct();
    type('#ah-name-' + id, 'Tên khác');
    type('#ah-aim-' + id, 'Mục đích khác');
    submit(find('form.pu-edit-box')); await pause();
    await c.popup()?.actions.at(-1).onClick(); await pause();
    assert.deepStrictEqual(JSON.parse(JSON.stringify(c.writes)), PAYLOADS.editAct);
  });
  await check('payload_edit_arc', async c => {
    await c.units();
    const arcId = arcOf(c.act);
    appRoot.querySelectorAll('button').find(b => b.dataset.act === 'arc-menu' && b.closest('.arc').contains(row())).click();
    c.menu.find(m => m.label.startsWith('Sửa')).onSelect(); await pause();
    type('#arc-t-' + arcId, 'Arc khác');
    submit(find('#arc-t-' + arcId).closest('form')); await pause();
    assert.deepStrictEqual(JSON.parse(JSON.stringify(c.writes)), PAYLOADS.editArc);
  });
  await check('payload_delete', async c => {
    await c.units();
    button('Thêm hồi').click(); await pause();
    for (const [act, box] of [['ah-menu', find('#act-' + planned)], ['arc-menu', row().closest('.arc')]]) {
      const target = box.querySelectorAll('button').filter(b => b.dataset.act === act);
      (act === 'arc-menu' ? target[0] : target.at(-1)).click();
      const item = c.menu.find(m => m.label.startsWith('Xóa'));
      if (item.disabledReason) { c.writes.push({ blocked: item.disabledReason }); continue; }
      item.onSelect(); await pause();
      await c.popup().actions.at(-1).onClick(); await pause();
    }
    assert.deepStrictEqual(JSON.parse(JSON.stringify(c.writes)), PAYLOADS.remove);
  });

  // ---- Không mất chữ đang gõ ----
  for (const [name, broken] of [['500', down], ['mat_mang', net]]) {
    await check('draft_kept_' + name, async c => {
      await c.units();
      await add('Thêm hồi');
      type('#pu-add-title', 'Hồi gõ dở');
      type('#pu-add-start', 'Tình thế gõ dở');
      c.write = broken;
      submit(find('#pu-add-title').closest('form')); await pause();
      assert.strictEqual(find('#pu-add-title').value, 'Hồi gõ dở');
      assert.strictEqual(find('#pu-add-start').value, 'Tình thế gõ dở');
      assert.ok(!find('#pu-add-title').disabled, 'Lưu hỏng thì phải sửa tiếp được');
      assert.strictEqual(await c.leave(), false, 'Đổi thẻ hay bấm Lùi phải hỏi');
      c.write = null;
      submit(find('#pu-add-title').closest('form')); await pause();
      assert.strictEqual(c.writes.length, 2);
      assert.ok(!appRoot.querySelector('#pu-add-title'));
      assert.strictEqual(await c.leave(), true);
    });
    await check('edit_kept_' + name, async c => {
      await c.units();
      await editAct();
      type('#ah-name-' + id, 'Tên gõ dở');
      c.write = broken;
      submit(find('form.pu-edit-box')); await pause();
      assert.strictEqual(find('#ah-name-' + id).value, 'Tên gõ dở');
      assert.strictEqual(await c.leave(), false);
    });
  }
  await check('saved_but_reload_failed', async c => {
    await c.units();
    await add('Thêm hồi');
    type('#pu-add-title', 'Chỉ một hồi');
    c.fail = '/plot_units';
    submit(find('#pu-add-title').closest('form')); await pause(); await pause();
    assert.strictEqual(c.writes.length, 1);
    assert.ok(!appRoot.querySelector('#pu-add-title'), 'Đã ghi thì biểu mẫu phải đóng để không bấm lưu lần nữa');
    c.fail = null;
    button('Tải lại').click(); await pause();
    assert.strictEqual(c.writes.length, 1);
  });
  await check('reload_keeps_draft', async c => {
    await c.units();
    await add('Thêm arc');
    type('#pu-add-title', 'Arc gõ dở');
    c.write = () => c.act;
    find('#act-' + planned + '-h').click();
    const menuBtn = find('#act-more-' + planned);
    menuBtn.click();
    const open = c.menu.find(m => m.label.startsWith('Mở'));
    if (open && !open.disabledReason) { open.onSelect(); await pause(); }
    else { button('Đổi số chương…', row()).click(); const input = find('input', c.popup().bodyNode); input.value = '6'; input.dispatchEvent({ type: 'input' }); await c.popup().actions.at(-1).onClick(); await pause(); }
    assert.strictEqual(c.writes.length, 1, 'Phải có một lần ghi khác làm màn tải lại');
    assert.strictEqual(find('#pu-add-title').value, 'Arc gõ dở');
  });

  // ---- Con trỏ và lời nhắc ----
  await check('focus_returns', async c => {
    await c.units();
    doc.activeElement = null;
    await editAct();
    assert.strictEqual(doc.activeElement.id, 'ah-name-' + id);
    doc.activeElement = null;
    button('Thôi', row()).click(); await pause();
    assert.strictEqual(doc.activeElement.id, 'act-edit-' + id);
    await add('Thêm arc');
    assert.strictEqual(doc.activeElement.id, 'pu-add-title');
    doc.activeElement = null;
    button('Thôi', find('.pu-add-card')).click(); await pause();
    assert.strictEqual(doc.activeElement.id, 'pu-add-arc');
  });
  await check('name_hint', async c => {
    await c.units();
    await add('Thêm hồi');
    const hint = () => find('#pu-add-title-hint').textContent;
    assert.strictEqual(hint(), 'Ghi tên hồi trước khi lưu.');
    type('#pu-add-title', 'Có tên');
    assert.strictEqual(hint(), '');
    type('#pu-add-title', '   ');
    assert.strictEqual(hint(), 'Ghi tên hồi trước khi lưu.');
  });
  await check('major_debts', async c => {
    // GET /foreshadows hiện chưa trả planned_plot_unit_id, nên ca này tự thêm trường ấy.
    const saved = DATA.foreshadows;
    DATA.foreshadows = [
      { id: 71, label: 'Túi vải', content: '', weight: 'major', status: 'open', planned_plot_unit_id: id },
      { id: 72, label: 'Bức thư', content: '', weight: 'major', status: 'resolved', planned_plot_unit_id: id },
      { id: 73, label: 'Của hồi khác', content: '', weight: 'major', status: 'open', planned_plot_unit_id: planned },
      { id: 74, label: 'Mục phụ', content: '', weight: 'minor', status: 'open', planned_plot_unit_id: id },
    ];
    const seen = [];
    const nav = ctxObj.navigateTo;
    ctxObj.navigateTo = hash => seen.push(hash);
    try {
      await c.units();
      const list = find('.pl-list', row());
      assert.deepStrictEqual(list.children.map(li => li.textContent), ['Túi vải đang mở', 'Bức thư đã giải']);
      button('Bức thư', list).click();
      assert.deepStrictEqual(seen, ['#/world/foreshadows']);
    } finally {
      ctxObj.navigateTo = nav;
      DATA.foreshadows = saved;
    }
  });
  await check('actions_beside_tabs', async c => {
    for (const [open, label] of [[c.units, 'Thêm hồi'], [c.threads, 'Thêm tuyến']]) {
      await open();
      const bar = find('.pl-bar');
      assert.deepStrictEqual(bar.querySelectorAll('.tab').map(t => t.textContent), ['Arc và hồi', 'Tuyến truyện', 'Mạch ngầm', 'Ai biết gì']);
      button(label, find('.pl-bar-acts', bar));
      assert.strictEqual(find('.page-head').querySelectorAll('button').filter(b => b.textContent.includes('Thêm')).length, 0);
    }
  });
"""

# Ghi lại từ mã trước 8c.9 trên cùng dữ liệu, để biết bố cục mới không đổi gói gửi.
_PAYLOADS = r"""
  const PAYLOADS = {
    "addArc": [
      {
        "url": "/api/books/1/plot_units",
        "method": "POST",
        "body": {
          "level": "arc",
          "title": "Arc <b>mới</b>",
          "purpose": "Mục đích arc",
          "start_state": "",
          "end_state": "",
          "turn": ""
        }
      }
    ],
    "addAct": [
      {
        "url": "/api/books/1/plot_units",
        "method": "POST",
        "body": {
          "level": "act",
          "title": "Hồi mới",
          "purpose": "Vì sao",
          "start_state": "Mở",
          "end_state": "Kết",
          "turn": "Ngoặt",
          "parent_id": 3,
          "planned_chapters": 4,
          "stage_notes": "Mưa\nLên đê"
        }
      }
    ],
    "addBlank": [
      {
        "url": "/api/books/1/plot_units",
        "method": "POST",
        "body": {
          "level": "act",
          "title": "",
          "purpose": "",
          "start_state": "",
          "end_state": "",
          "turn": "",
          "parent_id": 3,
          "planned_chapters": null,
          "stage_notes": ""
        }
      }
    ],
    "editAct": [
      {
        "url": "/api/plot_units/4",
        "method": "PUT",
        "body": {
          "title": "Tên khác",
          "purpose": "Mục đích khác",
          "start_state": "",
          "end_state": "Kết cũ",
          "turn": "",
          "stage_notes": "Chặng 1 (1 chương): Mưa đầu nguồn\nChặng 2 (1 chương): Lên đê\nChặng 3 (1 chương): Nước lớn"
        }
      }
    ],
    "editArc": [
      {
        "url": "/api/plot_units/3",
        "method": "PUT",
        "body": {
          "title": "Arc khác",
          "purpose": "",
          "start_state": "",
          "end_state": "",
          "turn": ""
        }
      }
    ],
    "remove": [
      {
        "url": "/api/plot_units/5/purge",
        "method": "POST"
      },
      {
        "blocked": "Chỉ xóa được arc khi mọi hồi bên trong còn Dự định và chưa có chương."
      }
    ]
  };
"""


def _script() -> str:
    source = base._NODE_SCRIPT
    start = source.index("  await check('act_guard'")
    end = source.index("  assert.ok(!failures.length")
    return source[:start] + _PAYLOADS + _CHECKS + source[end:]


def test_plot_units_layout_and_drafts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base, "_NODE_SCRIPT", _script())
    base.test_ui_plot_8b8b(tmp_path)
