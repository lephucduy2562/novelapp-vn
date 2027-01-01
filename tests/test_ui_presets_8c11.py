"""Kiểm thử 8c.11 phần 1, 2, 3: khung chung của Thiết lập và năm thẻ của nó.

Dùng lại DOM giả và dữ liệu thật của máy chủ thử ở test_ui_presets_8b9b.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

import test_ui_presets_8b9b as base

data = base.data

_WEB = Path(__file__).resolve().parent.parent / "web"

_HELPERS = r"""
const painted = [];
ctxObj.window.LandscapeProps = { sketchImageUrl: (...a) => { painted.push(a); return 'anh:' + a.join(','); } };
const boat = () => ({ inked: Number(appRoot.querySelector('.rd-boat').querySelector('img').dataset.inked),
  title: appRoot.querySelector('.rd-boat').querySelector('h2').textContent, text: appRoot.querySelector('.rd-boat').querySelector('p').textContent });
const setStatus = (list) => { const src = copy(DATA.ready.conditions).filter((c) => c.condition !== 'writing_run').slice(0, list.length);
  ready.conditions = src.map((c, i) => ({ ...c, status: list[i] })); };
const puts = () => sent('PUT /api/presets').map((c) => c.url);
const scopeOf = async (label) => { scopeBtn(label).click(); await settle(); };
const conflictErr = (cfg) => { const e = makeApiErr(409, 'set_conflict', 'x', { time: '10:00' }); e.data.config_json = cfg; return e; };
const acts = () => appRoot.querySelector('.tl-bar-acts');
const labelOf = (id) => appRoot.querySelectorAll('label').find((l) => l.getAttribute('for') === id);
const setRow = (label) => appRoot.querySelectorAll('.set-row').find((r) => r.querySelector('.f-label').textContent.startsWith(label));
const ownLine = (r) => roleRow(r).querySelector('.role-own').textContent;
const goneLine = (r) => roleRow(r).querySelector('.role-gone').textContent;
const lastCfg = () => sent('PUT /api/presets').at(-1).body.config_json;
const saveNow = async () => { barBtn('Lưu').click(); await settle(); };
const groupRows = () => appRoot.querySelectorAll('.rule-group');
const groupTitle = (g) => g.querySelector('.srow-t').textContent;
const total = () => appRoot.querySelector('.rules-page').querySelectorAll('.set-sec-h')[1].querySelector('.small').textContent;
const pairRows = () => appRoot.querySelector('tbody').querySelectorAll('tr');
const inside = (el, tag) => { for (let p = el.parentElement; p; p = p.parentElement) if (p.tagName === tag) return true; return false; };
"""

_CASES: dict[str, str] = {
    "boat_follows_rows": r"""
  const open = async (list) => { setStatus(list); await freshPresets('ready'); await settle(); return boat(); };
  let b = await open(['ok', 'ok', 'soon', 'soon', 'wait']);
  eq(b.inked, 0.4); eq(b.title, '2 trong 5 phần đã đủ');
  eq(b.text, '2 phần nên làm sớm, 1 phần chờ bạn. Chỗ còn là nét phác là phần chưa đủ.');
  b = await open(['miss', 'ok', 'ok', 'wait']);
  eq(b.inked, 0.5); eq(b.text, '1 phần còn thiếu, 1 phần chờ bạn. Chỗ còn là nét phác là phần chưa đủ.');
  eq(appRoot.querySelector('.rd-row').children[1].textContent, 'Còn thiếu');
  b = await open(['miss']);
  eq(b.inked, 0); eq(b.title, '0 trong 1 phần đã đủ');
  b = await open(['ok', 'ok', 'ok']);
  eq(b.inked, 1); eq(b.title, 'Thuyền đã sẵn sàng rời bến'); eq(b.text, 'Cả 3 phần cần cho chương 1 đều đã đủ.');
  const [name, night, , inked] = painted.at(-1);
  eq(name, 'boat'); eq(inked, 1);
  // Đổi nền thì app vẽ lại mọi hình có data-sketch bằng chính hàm này
  doc.documentElement.setAttribute('data-theme', night ? 'light' : 'dark');
  ctxObj._uiPaintSketch(appRoot.querySelector('.rd-boat').querySelector('img'));
  eq(painted.at(-1)[1], !night); eq(painted.at(-1)[3], 1, 'Vẽ lại vẫn giữ phần đã lên mực');
""",
    "row_and_info_button": r"""
  Object.assign(ready.conditions.find((c) => c.condition === 'address_terms').params, { more: 2 });
  await freshPresets('ready'); await settle();
  for (const row of appRoot.querySelectorAll('.rd-row')) {
    const go = row.querySelector('.rd-go'), info = row.querySelector('.i-btn');
    ok(!go.querySelector('.i-btn'), 'Nút i không nằm trong nút khác'); eq(info.parentElement, row);
    const name = row.querySelector('.rd-name').textContent;
    eq(info.getAttribute('aria-label'), `${name}, app xét thế nào`);
    loc.hash = '#/presets/ready'; info.click();
    eq($('ui-pop-t').textContent, name); ok($('ui-pop-b').textContent.startsWith('App xét thế nào: '));
    eq(loc.hash, '#/presets/ready', 'Bấm nút i không đi đâu cả');
  }
  ok(readyRow('Xưng hô').querySelector('.rd-go').textContent.includes('Còn 2 cặp nữa cũng thiếu một chiều.'));
""",
    "every_ready_code": r"""
  const all = {
    ai_connection: [['ok', 'ready_ai_ok', { provider: 'G', model: 'm' }], ['miss', 'ready_ai_miss', {}]],
    role_models: [['ok', 'ready_models_ok', { k: 12, own: 2 }], ['ok', 'ready_models_ok', { k: 12, own: 0 }], ['soon', 'ready_models_gone', { role: 'draft', model: 'm' }],
      ['soon', 'ready_models_gone_unused', { role: 'draft', model: 'm' }], ['soon', 'ready_models_low_out', { role: 'draft', model: 'm', k: 1, min: 2 }], ['soon', 'ready_models_low_out_role', { role: 'draft', k: 1, min: 2 }]],
    setting_profile: [['soon', 'ready_profile_missing', { fields: ['temporal_era', 'world_rule_mode'] }]],
    main_characters: [['ok', 'ready_main_ok', { k: 2 }], ['ok', 'ready_main_ok_one', { name: 'Lan' }], ['soon', 'ready_main_missing', { name: 'Lan', character_id: 3 }], ['soon', 'ready_main_none', {}]],
    act_plan: [['ok', 'ready_act_ok', { act: 1, k: 2, stage: 1, title: 'a' }], ['ok', 'ready_act_ok_no_stage', { act: 1, k: 2 }], ['ok', 'ready_act_past_stages', { act: 1, k: 2, last: 3 }],
      ['soon', 'ready_act_missing', { act: 1, fields: ['turn'] }], ['soon', 'ready_act_none', {}]],
    writing_run: [['wait', 'ready_outline_wait', { n: 4, chapter_id: 9 }], ['wait', 'ready_run_error', { n: 4, chapter_id: 9, step: 'drafting' }]],
    previous_resave: [['soon', 'ready_resave', { n: 3, chapter_id: 9 }]],
    act_cast: [['ok', 'ready_cast_ok', { act: 1, k: 2 }], ['soon', 'ready_cast_missing', { act: 1 }]],
    address_terms: [['ok', 'ready_address_ok', {}], ['soon', 'ready_address_missing', { a: 'A', b: 'B', more: 1 }], ['soon', 'ready_address_none', {}]],
    writing_style: [['ok', 'ready_style_ok', { k: 5, chapter_length_words: 3000, plot_density: 'balanced' }], ['soon', 'ready_style_empty', { chapter_length_words: 3000, plot_density: 'balanced' }]],
  };
  for (const [condition, list] of Object.entries(all)) {
    for (const [status, code, params] of list) {
      ready.conditions = [{ condition, status, code, params }];
      await freshPresets('ready'); await settle();
      const row = appRoot.querySelector('.rd-row');
      ok(row, code); row.querySelector('.i-btn').click();
      const text = row.textContent + $('ui-pop-b').textContent;
      ok(!/[{}]|undefined|null|NaN/.test(text), `${code}: ${text}`);
      eq(row.children[1].textContent, { ok: 'Đủ', miss: 'Còn thiếu', soon: 'Nên làm sớm', wait: 'Chờ bạn' }[status]);
      loc.hash = ''; row.querySelector('.rd-go').click(); ok(ctxObj._isKnownRoute(loc.hash), `${code}: ${loc.hash}`);
    }
  }
""",
    "scopes_never_mix": r"""
  await freshPresets('style');
  type($('tl-style'), 'của sách'); barBtn('Lưu').click(); await settle();
  await scopeOf('Thiết lập chung');
  eq($('tl-style').value, DATA.globalPreset.effective_preset.style_note || '');
  type($('tl-style'), 'của chung'); barBtn('Lưu').click(); await settle();
  await scopeOf('Thiết lập của sách');
  type($('tl-len'), '4000'); barBtn('Lưu').click(); await settle();
  eq(puts().join(), [`/api/presets?book_id=${DATA.book.id}`, '/api/presets', `/api/presets?book_id=${DATA.book.id}`].join());
  const bodies = sent('PUT /api/presets').map((c) => c.body);
  ok(!JSON.stringify(bodies[1].config_json).includes('của sách'));
  ok(!JSON.stringify(bodies[2].config_json).includes('của chung'));
  // Lưu chậm: bấm nhiều lần chỉ gửi một lần, đổi phạm vi bằng nút hay thanh bên đều chưa được
  const d = defer(); routes['PUT /api/presets'] = () => d.promise;
  type($('tl-len'), '4100'); const save = barBtn('Lưu'); save.click(); save.click();
  ok(appRoot.querySelector('.savebar').textContent.includes('Đang lưu…'));
  type($('tl-len'), '4000');
  scopeBtn('Thiết lập chung').click(); await settle(); ok(!activeConfirm());
  vm.runInContext('_setRailMode("global")', vmCtx); await openTab('style');
  eq(scopeTitle(), 'Thiết lập của sách');
  eq(sent('PUT /api/presets').length, 4);
  d.resolve(echoPreset(sent('PUT /api/presets')[3].body.config_json)); await settle();
  eq($('tl-len').value, '4000'); ok(appRoot.querySelector('.savebar').textContent.includes('1 thay đổi chưa lưu.'));
""",
    "no_book_reason_is_visible": r"""
  currentBookId = null;
  vm.runInContext('_presetsResetSessionState(); _setRailMode("global");', vmCtx);
  await openTab('style');
  eq(tabNames(), 'Cách viết|Vai AI|Bộ luật máy');
  eq(appRoot.querySelector('.tl-shared').textContent, 'Giá trị ở đây dùng cho mọi sách không đặt riêng.');
  const btn = scopeBtn('Thiết lập của sách');
  eq(btn.getAttribute('aria-disabled'), 'true');
  eq($(btn.getAttribute('aria-describedby')).textContent, 'Mở một sách ở Tủ sách trước.');
  ok(!appRoot.querySelector('.locked-why').classList.contains('sr'));
  btn.click(); await settle(); eq(scopeTitle(), 'Thiết lập chung');
""",
    "save_error_and_saved_time": r"""
  await freshPresets('style');
  ok(!acts().textContent.includes('Đã lưu lúc'));
  routes['PUT /api/presets'] = () => { throw makeApiErr(500, 'er_unknown', 'chi tiet'); };
  type($('tl-style'), 'chữ quý'); barBtn('Lưu').click(); await settle();
  const error = appRoot.querySelector('.savebar').querySelector('.msg');
  ok(error.textContent.includes('chi tiet')); eq($('tl-style').value, 'chữ quý'); eq(barBtn('Lưu').disabled, false);
  type($('tl-style'), 'chữ quý thêm');
  eq(appRoot.querySelector('.savebar').querySelector('.msg'), error, 'Gõ tiếp không dựng lại câu báo lỗi');
  const d = defer(); routes['PUT /api/presets'] = () => d.promise;
  barBtn('Lưu').click(); ok(!appRoot.querySelector('.savebar').querySelector('.msg'), 'Đang lưu lại thì câu lỗi cũ mất');
  d.resolve(echoPreset(sent('PUT /api/presets').at(-1).body.config_json)); await settle();
  ok(!appRoot.querySelector('.savebar')); ok(/Đã lưu lúc \d/.test(acts().textContent));
  // Giờ lưu là của riêng từng phạm vi
  await scopeOf('Thiết lập chung'); ok(!acts().textContent.includes('Đã lưu lúc'));
  await scopeOf('Thiết lập của sách'); ok(acts().textContent.includes('Đã lưu lúc'));
  // Trả ô về như đã lưu thì hết câu báo lỗi cũ
  type($('tl-len'), 'x'); barBtn('Lưu').click(); await settle(); ok(appRoot.querySelector('.savebar').querySelector('.msg'));
  btnByText(appRoot.querySelector('.savebar'), 'Bỏ thay đổi').click(); await settle();
  type($('tl-style'), 'khác'); ok(!appRoot.querySelector('.savebar').querySelector('.msg'));
""",
    "conflict_keeps_choices": r"""
  await freshPresets('style');
  const server = { ...copy(DATA.bookPreset.config_json), style_note: 'của họ', chapter_length_words: 2500 };
  routes['PUT /api/presets'] = () => { throw conflictErr(server); };
  type($('tl-style'), 'của tôi'); type($('tl-len'), '3600'); barBtn('Lưu').click(); await settle();
  ok(!appRoot.querySelector('.savebar'), 'Lưu bằng nút của bảng chọn');
  const row = (label) => appRoot.querySelector('.conf').querySelectorAll('tr').find((r) => r.children[0].textContent === label);
  const chosen = (label) => row(label).querySelectorAll('button').find((b) => [b.getAttribute('aria-pressed'), b.getAttribute('aria-checked')].includes('true')).textContent;
  btnByText(row('Độ dài chương'), 'Bản kia').click();
  routes['PUT /api/presets'] = () => { throw makeApiErr(500, 'er_unknown', 'chi tiet'); };
  btnByText(appRoot, 'Lưu theo lựa chọn').click(); await settle();
  ok(appRoot.querySelectorAll('.tl-notice')[1].textContent.includes('Chưa lưu được Thiết lập của sách.'));
  eq(chosen('Độ dài chương'), 'Bản kia'); eq(chosen('Văn phong'), 'Của tôi');
  await openTab('roles'); eq(chosen('Độ dài chương'), 'Bản kia');
  // Lưu chậm: đổi thẻ rồi bấm lại vẫn một lần gửi, đổi phạm vi chưa được
  const d = defer(); routes['PUT /api/presets'] = () => d.promise; const before = sent('PUT /api/presets').length;
  btnByText(appRoot, 'Lưu theo lựa chọn').click(); await openTab('style'); btnByText(appRoot, 'Lưu theo lựa chọn').click();
  scopeBtn('Thiết lập chung').click(); await settle(); eq(scopeTitle(), 'Thiết lập của sách'); ok(!activeConfirm());
  eq(sent('PUT /api/presets').length, before + 1);
  const { config_json: cfg, base_config_json: from } = sent('PUT /api/presets').at(-1).body;
  eq(cfg.chapter_length_words, 2500); eq(cfg.style_note, 'của tôi'); eq(JSON.stringify(from), JSON.stringify(server));
  d.resolve(echoPreset(cfg)); await settle();
  ok(!appRoot.querySelector('.conf')); eq($('tl-len').value, '2500'); eq($('tl-style').value, 'của tôi');
""",
    "book_changed_in_other_browser_tab": r"""
  await freshPresets('style');
  type($('tl-style'), 'chưa lưu');
  const mine = currentBookId; currentBookId = null;
  await openTab('roles'); await openTab('style');
  eq($('tl-style').value, 'chưa lưu'); eq(scopeTitle(), 'Thiết lập của sách');
  barBtn('Lưu').click(); await settle();
  eq(puts().at(-1), `/api/presets?book_id=${mine}`);
  await openTab('style'); eq(scopeTitle(), 'Thiết lập chung', 'Lưu xong thì theo sách đang mở');
""",
    "style_rows": r"""
  await freshPresets('style');
  eq(appRoot.querySelectorAll('.set-row').map((r) => r.querySelector('.f-label').children[0].textContent).join('|'),
    'Độ dài chương|Mật độ cốt truyện|Ngôi kể|Văn phong|Chuẩn bị cảnh trước khi viết|Tự sửa văn sau khi viết|Cập nhật sổ truyện sau mỗi chương|Cách sửa văn');
  // Bấm tên ô chọn liền khối: con trỏ vào nút đang chọn, không đổi giá trị
  setRow('Mật độ').querySelector('.set-pick').click();
  eq(doc.activeElement.textContent, 'Cân bằng'); ok(!appRoot.querySelector('.savebar'));
  // Đang lưu "segment": không nút nào được chọn, bấm tên ô vẫn vào nút đầu, lưu ô khác thì giữ nguyên
  setRow('Cách sửa văn').querySelector('.set-pick').click();
  eq(doc.activeElement.textContent, 'Viết lại cả chương'); eq(doc.activeElement.getAttribute('aria-pressed'), 'false');
  // Đặt riêng trùng giá trị với chung vẫn là đặt riêng; trả về chung thì bỏ khóa
  const sw = $('tl-brief'); eq(sw.getAttribute('aria-label'), 'Chuẩn bị cảnh trước khi viết');
  ok(setRow('Chuẩn bị').textContent.includes('Theo Thiết lập chung'));
  sw.click(); sw.click();
  ok(setRow('Chuẩn bị').textContent.includes('Riêng cho sách này')); await saveNow();
  eq(lastCfg().brief_enabled, true); eq(lastCfg().refine_unit, 'segment');
  btnByText(setRow('Chuẩn bị'), 'Theo Thiết lập chung').click();
  eq(doc.activeElement, $('tl-brief')); await saveNow();
  ok(!('brief_enabled' in lastCfg()));
  // Thiết lập chung không có Ngôi kể và không có nhãn phạm vi
  await scopeOf('Thiết lập chung');
  ok(!setRow('Ngôi kể')); ok(!appRoot.querySelector('.scope'));
""",
    "info_buttons_outside_labels": r"""
  for (const tab of ['style', 'roles']) {
    await freshPresets(tab);
    for (const info of appRoot.querySelectorAll('.i-btn')) {
      ok(!inside(info, 'LABEL') && !inside(info, 'BUTTON'), info.getAttribute('aria-label'));
    }
    const ids = tab === 'style' ? ['tl-len', 'tl-style', 'tl-brief', 'tl-refine', 'tl-update']
      : ['tl-notes', 'fb-draft', 't-draft', 'th-draft', 'o-draft', 'b-draft', 'x-draft'];
    for (const id of ids) { ok(labelOf(id), id); ok($(id), id); eq(labelOf(id).children.length, 0, id); }
  }
""",
    "role_model_on_row_needs_save": r"""
  await freshPresets('roles');
  ok(!roleRow('brief').classList.contains('is-open'));
  const sel = $('m-brief'); eq(sel.parentElement, roleRow('brief').querySelector('.role-head'), 'Ô model nằm ngay trên dòng');
  eq(sel.getAttribute('aria-label'), 'Model của vai Chuẩn bị cảnh');
  const calls = apiCalls.length;
  pick(sel, 'gemini-2.5-pro'); await settle();
  eq(apiCalls.length, calls, 'Chưa bấm Lưu thì chưa gửi gì');
  ok(appRoot.querySelector('.savebar').textContent.includes('1 thay đổi chưa lưu.')); ok(ownLine('brief').startsWith('Riêng cho sách ở 1 ô'));
  const leaving = guard()('#/shelf'); await flush(); ok(activeConfirm()); btnByText(activeConfirm(), 'Ở lại').click(); eq(await leaving, false);
  barBtn('Bỏ thay đổi').click(); await settle();
  eq($('m-brief').value, ''); eq(ownLine('brief'), ''); ok(!appRoot.querySelector('.savebar'));
  pick($('m-brief'), 'gemini-2.5-pro'); await saveNow();
  eq(lastCfg().role_models.brief, 'gemini-2.5-pro');
  // Ở Thiết lập chung thì gửi vào chung, dòng không ghi "Riêng cho sách"
  await scopeOf('Thiết lập chung'); pick($('m-brief'), 'gemini-2.5-pro');
  eq(ownLine('brief'), ''); await saveNow();
  eq(puts().at(-1), '/api/presets'); eq(JSON.stringify(lastCfg().role_models), '{"brief":"gemini-2.5-pro"}');
""",
    "role_own_count_and_reset": r"""
  delete DATA.bookPreset.config_json.role_models;
  await freshPresets('roles');
  pick($('m-refine'), 'gemini-2.5-pro'); type($('t-refine'), '0,5'); type($('x-refine'), 'dặn'); type($('b-refine'), 'sai');
  ok(ownLine('refine').startsWith('Riêng cho sách ở 4 ô'));
  roleRow('refine').querySelector('.role-more').click(); await saveNow();
  ok($('b-refine-err')); eq($('b-refine').getAttribute('aria-invalid'), 'true'); eq(sent('PUT /api/presets').length, 0);
  btnByText(roleRow('refine'), 'Theo Thiết lập chung').click();
  eq(ownLine('refine'), ''); eq(doc.activeElement, $('m-refine')); ok(!$('b-refine-err'), 'Trả về chung thì câu lỗi cũ cũng hết');
  eq($('x-refine').value, ''); ok(!appRoot.querySelector('.savebar'));
""",
    "role_row_open_and_order": r"""
  await freshPresets('roles');
  eq(appRoot.querySelectorAll('.role-row').length, 12);
  eq(appRoot.querySelectorAll('.set-sec').map((s) => `${s.querySelector('h2').textContent} ${s.querySelectorAll('.role-row').length}`).join('|'),
    'Viết một chương 4|Sau mỗi chương 2|Khi bạn bấm 3|Khi thiết lập sách 3');
  const row = roleRow('draft'), name = row.querySelector('.role-go'), more = row.querySelector('.role-more');
  ok(name.textContent.includes('Viết chính văn theo bản giao của từng cảnh.'));
  for (const [btn, open] of [[more, true], [name, false], [name, true], [more, false]]) {
    btn.click(); eq(row.classList.contains('is-open'), open);
    eq(name.getAttribute('aria-expanded'), String(open)); eq(more.getAttribute('aria-expanded'), String(open));
  }
  more.click(); await openTab('style'); await openTab('roles'); ok(roleRow('draft').classList.contains('is-open'), 'Đổi thẻ vẫn nhớ vai đang mở');
""",
    "gone_model_on_row": r"""
  DATA.bookPreset.config_json.role_models = { outline: 'cu-roi' };
  DATA.globalPreset.effective_preset.role_models = { brief: 'chung-cu' };
  await freshPresets('roles');
  eq($('m-outline').value, 'cu-roi'); eq($('m-outline').getAttribute('aria-invalid'), 'true');
  ok(goneLine('outline').startsWith('cu-roi (không còn trong Cài đặt). Chọn model khác'));
  ok(goneLine('brief').startsWith('chung-cu (không còn trong Cài đặt).'), 'Model theo chung mà mất cũng báo');
  eq(goneLine('draft'), '');
  btnByText(appRoot.querySelector('.next'), 'Mở vai Lập dàn ý').click();
  eq(doc.activeElement, $('m-outline')); ok(roleRow('outline').classList.contains('is-open'));
  pick($('m-outline'), 'gemini-2.5-pro'); eq(goneLine('outline'), ''); eq($('m-outline').getAttribute('aria-invalid'), null);
  // Từ Sẵn sàng tới đúng vai
  ready.conditions = [{ condition: 'role_models', status: 'soon', code: 'ready_models_gone', params: { role: 'refine', model: 'x' } }];
  await freshPresets('ready'); await settle();
  appRoot.querySelector('.rd-go').click(); await openTab('roles');
  eq(doc.activeElement, $('m-refine')); ok(roleRow('refine').classList.contains('is-open'));
""",
    "no_models_yet": r"""
  routes['GET /api/providers'] = () => { throw makeApiErr(409, 'er_unknown', 'x'); };
  DATA.bookPreset.config_json.role_models = {};
  await freshPresets('roles');
  const btn = appRoot.querySelector('.role-top').querySelector('.btn');
  eq(btn.getAttribute('aria-disabled'), 'true'); ok(appRoot.querySelector('.role-top').textContent.includes('Chưa có model mặc định.'));
  btn.click(); await settle(); eq(sent('POST /api/providers/check_connection').length, 0);
  eq($('m-draft').children.length, 1); eq($('m-draft').children[0].textContent, 'Theo Thiết lập chung: chưa chọn');
""",
    "test_all_button": r"""
  const d = defer(); routes['POST /api/providers/check_connection'] = () => d.promise;
  await freshPresets('roles');
  const box = $('x-brief'); type(box, 'đang gõ');
  const btn = appRoot.querySelector('.role-top').querySelector('.btn'); btn.click(); btn.click(); await settle();
  box.focus();
  eq(sent('POST /api/providers/check_connection').length, 1, 'Đang thử thì bấm lại không thử thêm');
  d.resolve({ model: 'm', elapsed_ms: 300 }); await settle(); await settle();
  ok(appRoot.querySelector('.tl-testall').textContent.includes('Kết nối được'));
  eq($('x-brief'), box); eq(doc.activeElement, box); eq(box.value, 'đang gõ');
""",
    "notes_line": r"""
  await freshPresets('roles');
  const row = appRoot.querySelector('.role-notes');
  type($('tl-notes'), 'bốn chữ'); ok(row.querySelector('.srow-x').textContent.includes('7 ký tự.'), 'Tóm tắt theo chữ đang gõ');
  type($('tl-notes'), 'a'.repeat(4001)); await saveNow();
  eq(sent('PUT /api/presets').length, 0); ok($('tl-notes-err')); ok(appRoot.querySelector('.role-notes').querySelector('.srow').classList.contains('is-open'));
  eq(doc.activeElement, $('tl-notes'));
  btnByText(appRoot.querySelector('.role-notes'), 'Theo Thiết lập chung').click();
  ok(!appRoot.querySelector('.savebar')); ok(!$('tl-notes-err'));
""",
    "rules_nine_groups_hold_every_rule": r"""
  await freshPresets('rules');
  eq(rules.length, 85); eq(groupRows().length, 9); eq(appRoot.querySelectorAll('.rule').length, 0, 'Nhóm gập sẵn');
  eq(groupRows().map((g) => Number(g.querySelector('.srow-x').textContent.split(' ')[0])).reduce((a, b) => a + b, 0), 85);
  for (const g of groupRows()) {
    g.querySelector('.srow-h').click();
    const count = Number(g.querySelector('.srow-x').textContent.split(' ')[0]);
    eq(g.querySelectorAll('.rule').length, count, groupTitle(g));
    const block = g.querySelectorAll('.rule').filter((r) => r.querySelector('.lvl').classList.contains('block')).length;
    eq(g.querySelector('.srow-x').textContent, `${count} luật${block ? `, ${block} ưu tiên sửa` : ''}`);
  }
  const shown = appRoot.querySelectorAll('.rule').map((r) => r.querySelector('.rule-t').textContent);
  eq([...shown].sort().join('\n'), rules.map((r) => r.title).sort().join('\n'));
  // Gạt một luật: số ở đầu nhóm, ở bộ lọc và ở đầu mục đổi theo
  ruleSwitch(rules[0].title).click();
  ok(groupRows()[0].querySelector('.srow-x').textContent.endsWith(', 1 đang tắt')); eq(levelCounts(), '85,32,53,1');
  eq(total(), '85 luật trong bộ, 1 đang tắt ở sách này');
""",
    "rules_unknown_group_is_visible": r"""
  DATA.styleRules.rules[0].rule_group = 'nhom_moi'; const title = rules[0].title;
  await freshPresets('rules');
  eq(groupRows().length, 10); eq(groupTitle(groupRows()[9]), 'Khác');
  groupRows()[9].querySelector('.srow-h').click();
  eq(groupRows()[9].querySelector('.rule-t').textContent, title);
  pick($('lu-g'), 'other'); eq(appRoot.querySelectorAll('.rule').length, 1);
""",
    "rules_search_opens_matches": r"""
  await freshPresets('rules');
  const q = $('lu-q'), want = rules.filter((r) => r.title.toLowerCase().includes('đồ vật')).map((r) => r.title);
  ok(want.length > 0);
  for (const text of ['đồ vật', 'do vat', 'DO VAT', 'ĐỒ VẬT']) {
    type(q, text);
    const shown = appRoot.querySelectorAll('.rule').map((r) => r.querySelector('.rule-t').textContent);
    ok(want.every((t) => shown.includes(t)), text); ok(!groupRows().length, 'Luật khớp không nằm trong nhóm gập');
    eq($('lu-q'), q); eq(doc.activeElement, q);
  }
  type(q, rules[0].bad_example); eq(appRoot.querySelectorAll('.rule').length, 0, 'Như app cũ: chỉ tìm trong tên luật');
  type(q, '   '); eq(groupRows().length, 9);
  // Nhóm và luật đang mở còn mở sau khi tìm xong và sau khi lưu
  groupRows()[1].querySelector('.srow-h').click();
  const row = groupRows()[1].querySelector('.rule'), title = row.querySelector('.rule-t').textContent;
  row.querySelector('.srow-h').click(); type(q, 'do vat'); type(q, '');
  ok(groupRows()[1].classList.contains('is-open')); eq(findRule(title), row); ok(row.classList.contains('is-open'));
  ruleSwitch(title).click(); await saveNow();
  ok(groupRows()[1].classList.contains('is-open')); ok(findRule(title).classList.contains('is-open'));
""",
    "rules_off_filter_follows_scope": r"""
  const [a, b] = rules;
  routes['GET /api/presets'] = (_b, url) => url.includes('?')
    ? { ...copy(DATA.bookPreset), config_json: { rule_switches: { [a.id]: true } } }
    : { ...copy(DATA.globalPreset), config_json: { rule_switches: { [a.id]: false, [b.id]: false } },
        effective_preset: { ...copy(DATA.globalPreset.effective_preset), rule_switches: { [a.id]: false, [b.id]: false } } };
  await freshPresets('rules'); levelBtn('Đang tắt').click();
  const shown = () => appRoot.querySelectorAll('.rule').map((r) => r.querySelector('.rule-t').textContent).join();
  eq(shown(), b.title); eq(total(), '85 luật trong bộ, 1 đang tắt ở sách này');
  await scopeOf('Thiết lập chung');
  eq(shown(), [a.title, b.title].join()); eq(total(), '85 luật trong bộ, 2 đang tắt ở mọi sách');
""",
    "rules_never_mix_scopes": r"""
  const [a, b] = rules;
  routes['PUT /api/presets'] = (x) => echoPreset(x.config_json, { ...DATA.bookPreset.effective_preset, ...x.config_json });
  await freshPresets('rules');
  ruleSwitch(a.title).click(); await saveNow();
  await scopeOf('Thiết lập chung');
  ruleSwitch(b.title).click(); $('lu-ngke').click(); await saveNow();
  eq(puts().join(), [`/api/presets?book_id=${DATA.book.id}`, '/api/presets'].join());
  assert.deepStrictEqual(copy(sent('PUT /api/presets')[0].body.config_json.rule_switches), { [a.id]: false });
  assert.deepStrictEqual(copy(lastCfg().rule_switches), { [b.id]: false, NGKE_005: false });
  await scopeOf('Thiết lập của sách');
  eq(ruleSwitch(b.title).getAttribute('aria-checked'), 'false', 'Theo Thiết lập chung vừa lưu');
  ruleSwitch(b.title).click(); await saveNow();
  assert.deepStrictEqual(copy(lastCfg().rule_switches), { [a.id]: false, [b.id]: true });
""",
    "rules_info_buttons_and_focus": r"""
  await freshPresets('rules'); openGroups();
  for (const i of appRoot.querySelectorAll('.i-btn')) { ok(!inside(i, 'LABEL')); ok(!inside(i, 'BUTTON')); }
  for (const sw of appRoot.querySelectorAll('.ui-switch')) { ok(!inside(sw, 'BUTTON')); ok(sw.getAttribute('aria-label')); }
  ok(labelOf('lu-ngke')); ok(labelOf('lu-text'));
  // Trả về Thiết lập chung thì con trỏ ở lại đúng luật
  ruleSwitch(rules[0].title).click();
  btnByText(ruleRow(rules[0].title).querySelector('.scope'), 'Theo Thiết lập chung').click();
  eq(doc.activeElement, ruleSwitch(rules[0].title)); ok(!appRoot.querySelector('.savebar'));
  $('lu-ngke').click(); btnByText(setRow('Bắt lỗi').querySelector('.scope'), 'Theo Thiết lập chung').click();
  eq(doc.activeElement, $('lu-ngke')); eq($('lu-ngke').getAttribute('aria-checked'), 'true');
""",
    "rules_test_is_folded": r"""
  await freshPresets('rules');
  const fold = () => $('lu-test').parentElement;
  ok(!fold().classList.contains('is-open')); $('lu-test').click();
  type($('lu-text'), 'Đoạn đang gõ'); await openTab('style'); await openTab('rules');
  ok(fold().classList.contains('is-open')); eq($('lu-text').value, 'Đoạn đang gõ');
  routes['POST /api/style_rules/check'] = () => { throw makeApiErr(500, 'er_unknown', 'x'); };
  $('lu-check').click(); await settle();
  ok(appRoot.querySelector('.tres-slot').querySelector('.msg')); eq($('lu-text').value, 'Đoạn đang gõ'); eq($('lu-check').disabled, false);
""",
    "avoid_info_buttons": r"""
  await freshPresets('avoid'); await settle();
  const infos = () => appRoot.querySelector('.set-sec').querySelectorAll('.i-btn');
  eq(infos().length, 4); for (const i of infos()) ok(!inside(i, 'LABEL'));
  eq(labelOf('av-a').textContent, 'Tránh');
  pairs = []; await openTab('avoid'); await settle();
  eq(infos().length, 4); for (const i of infos()) ok(!inside(i, 'LABEL')); ok(labelOf('av-n'));
""",
    "avoid_edit_survives_tab": r"""
  await freshPresets('avoid'); await settle();
  btnByText(pairRows()[1], 'Sửa').click(); type($('ave-a'), 'đang sửa dở'); type($('av-a'), 'đang thêm dở');
  await openTab('rules'); await openTab('avoid'); await settle();
  eq($('ave-a').value, 'đang sửa dở'); eq($('av-a').value, 'đang thêm dở');
  // Lưu rồi đổi thẻ trước khi có trả lời: hàng sửa đóng lại
  const url = `PUT /api/style_avoid_pairs/${DATA.pairs[1].id}`, d = defer(); routes[url] = () => d.promise;
  btnByText(pairRows()[1], 'Lưu').click(); await openTab('style'); await openTab('avoid'); await settle();
  pairs[1] = { ...pairs[1], avoid_text: 'đang sửa dở' }; d.resolve(copy(pairs[1])); await settle();
  ok(!$('ave-a')); eq(pairRows()[1].children[0].textContent, 'đang sửa dở'); eq(sent(url).length, 1);
  // Cặp đang sửa bị bỏ ở nơi khác thì thôi sửa
  btnByText(pairRows()[1], 'Sửa').click(); pairs.pop(); await openTab('avoid'); await settle();
  ok(!$('ave-a')); eq(pairRows().length, 1);
""",
    "avoid_edit_asks_before_switching": r"""
  await freshPresets('avoid'); await settle();
  const edit = async (i) => { btnByText(pairRows()[i], 'Sửa').click(); await settle(); };
  await edit(0); const first = $('ave-a').value;
  await edit(1); ok(!activeConfirm(), 'Chưa đổi chữ thì không hỏi'); ok($('ave-a').value !== first);
  await edit(0); type($('ave-n'), 'ghi chú dở'); await edit(1);
  btnByText(activeConfirm(), 'Ở lại').click(); await settle();
  eq($('ave-n').value, 'ghi chú dở'); eq($('ave-a').value, first); eq(doc.activeElement, $('ave-a'));
  await edit(1); btnByText(activeConfirm(), 'Bỏ và đi tiếp').click(); await settle();
  ok($('ave-a').value !== first); eq(pairRows()[0].children[0].textContent, first);
""",
    "avoid_undo_shows_even_if_reload_fails": r"""
  await freshPresets('avoid'); await settle();
  routes[`DELETE /api/style_avoid_pairs/${DATA.pairs[0].id}`] = () => null;
  const del = btnByText(pairRows()[0], 'Bỏ'); del.focus(); del.click(); btnByText(pairRows()[0], 'Bỏ').click(); await settle();
  eq(sent(`DELETE /api/style_avoid_pairs/${DATA.pairs[0].id}`).length, 1);
  eq(doc.activeElement, btnByText(pairRows()[0], 'Bỏ'), 'Con trỏ sang cặp kế bên');
  routes[`POST ${pairsUrl}`] = (b) => ({ id: 50, ...b });
  routes[`GET ${pairsUrl}`] = () => { throw makeApiErr(500, 'er_unknown', 'x'); };
  await lastToast().opts.onUndo(); await settle();
  eq(pairRows().length, 2); eq(pairRows()[1].children[0].textContent, 'khẽ cười');
""",
}


@pytest.mark.parametrize("name", list(_CASES))
def test_ui_presets_8c11_case(name: str, data: dict[str, Any], tmp_path: Path) -> None:
    base._run_page_case(_HELPERS + _CASES[name], data, tmp_path)


def test_ready_codes_all_have_text() -> None:
    """Mọi mã dòng Sẵn sàng máy chủ có thể trả đều có câu ở ui_text.js."""
    server = (_WEB.parent / "app").rglob("*.py")
    codes = {c for f in server for c in re.findall(r'"(ready_[a-z_]+)"', f.read_text("utf-8"))}
    text = (_WEB / "js" / "ui_text.js").read_text(encoding="utf-8")
    assert len(codes) >= 20
    assert [c for c in sorted(codes) if f"    {c}: " not in text] == []
