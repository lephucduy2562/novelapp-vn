"""Màn Cài đặt 8c.11 phần 4: mỗi nhà cung cấp một dòng, model chia đang dùng và chưa dùng, giữ chữ đang gõ."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from test_ui_settings_8b9a import _build_fixture
from test_ui_settings_8b9a_fix import _run_case

_KEY = "FAKE-KHOA-RIENG-4321"

_HELPERS = r"""
  const KEY = '__KEY__';
  const text = () => appRoot.textContent;
  const isOpen = (name) => $('cd-prov-' + name).getAttribute('aria-expanded') === 'true';
  const goneKey = () => ok(!text().includes(KEY) && !text().includes('4321'), 'Khóa không được hiện ra màn');
  const more = (name) => btnByLabel('Việc với ' + name);
  const btnByLabel = (l) => appRoot.querySelectorAll('button').find((b) => b.getAttribute('aria-label') === l);
  const menu = () => vm.runInContext('_uiEnsureOverlayNodes().menu', vmCtx);
"""

_CASES: dict[str, str] = {
    "dong_nha_cung_cap_gap_san": r"""
  await openSettings();
  ok(!isOpen('gemini') && !isOpen('empty_prov'), 'Mới vào thì các dòng đều gập');
  eq(provRow('gemini').querySelector('.srow-x').textContent, 'khóa đuôi …9999, 3 model');
  eq(provRow('empty_prov').querySelector('.srow-x').textContent, 'khóa đuôi …1111, 0 model');
  eq($('cd-key-gemini').type, 'password');
  eq($('cd-key-gemini').value, '', 'Khóa đã lưu không đổ vào ô');
  // Nhiều dòng mở cùng lúc, vẽ lại vẫn mở
  $('cd-prov-gemini').click(); $('cd-prov-empty_prov').click();
  routes['PUT /api/models/default'] = () => ({ ...copy(DATA.providers), chat_model: 'gemini-2.5-pro' });
  pick($('cd-def'), 'gemini-2.5-pro');
  await settle();
  ok(isOpen('gemini') && isOpen('empty_prov'), 'Vẽ lại không tự gập dòng');
""",
    "gap_dong_van_con_chu": r"""
  await openSettings();
  $('cd-prov-gemini').click();
  type($('cd-key-gemini'), KEY);
  $('cd-prov-gemini').click();
  ok(!isOpen('gemini'));
  ok(provRow('gemini').querySelector('.srow-x').textContent.includes('có thay đổi chưa lưu'));
  routes['PUT /api/models/default'] = () => ({ ...copy(DATA.providers), chat_model: 'gemini-2.5-pro' });
  pick($('cd-def'), 'gemini-2.5-pro');
  await settle();
  eq($('cd-key-gemini').value, KEY, 'Vẽ lại màn khi dòng đang gập vẫn còn chữ');
  goneKey();
""",
    "thoi_hoi_khi_con_chu": r"""
  await openSettings();
  $('cd-prov-gemini').click();
  $('cd-cancel-gemini').click();
  await settle();
  ok(!activeConfirm() && !isOpen('gemini'), 'Không sửa gì thì gập luôn');
  $('cd-prov-gemini').click();
  type($('cd-key-gemini'), KEY);
  $('cd-cancel-gemini').click();
  await settle();
  btnByText(activeConfirm(), 'Ở lại').click();
  await settle();
  eq($('cd-key-gemini').value, KEY, 'Ở lại thì còn chữ');
  $('cd-cancel-gemini').click();
  await settle();
  activeConfirm().querySelectorAll('button').find((b) => /^Bỏ|^Rời/.test(b.textContent.trim())).click();
  await settle();
  eq($('cd-key-gemini').value, '', 'Bỏ thì ô về như đã lưu');
  ok(!isOpen('gemini'));
""",
    "them_nha_chon_loai": r"""
  await openSettings();
  $('cd-add-provider').click();
  eq(doc.activeElement, $('cd-new-kind'));
  eq($('cd-new-kind').value, 'other', 'Đã có gemini thì mở sẵn loại tự nhập');
  ok(text().includes('Bạn đang thêm một nhà cung cấp AI.'));
  eq(guard() ? await guard()('#/shelf') : true, true, 'Chưa gõ gì thì rời màn không hỏi');
  type($('cd-new-name'), 'nha_rieng');
  type($('cd-new-url'), 'https://rieng.example.test/v1');
  pick($('cd-new-kind'), 'gemini');
  eq($('cd-new-name').value, 'gemini');
  ok($('cd-new-url').value.startsWith('https://generativelanguage'));
  pick($('cd-new-kind'), 'other');
  eq($('cd-new-name').value, 'nha_rieng', 'Đổi loại qua lại không mất chữ');
  eq($('cd-new-url').value, 'https://rieng.example.test/v1');
  // Thôi: còn chữ thì hỏi
  $('cd-new-cancel').click();
  await settle();
  ok(activeConfirm(), 'Nhà mới còn chữ thì phải hỏi');
  btnByText(activeConfirm(), 'Ở lại').click();
  await settle();
  // Lưu: bấm nhiều lần chỉ một gói, đúng gói app cũ gửi
  type($('cd-new-key'), KEY);
  const d = defer();
  routes['POST /api/providers'] = () => d.promise;
  const save = $('cd-new-save');
  for (let i = 0; i < 4; i++) { save.disabled = false; save.click(); }
  const after = copy(DATA.providers);
  after.providers.push({ name: 'nha_rieng', base_url: 'https://rieng.example.test/v1', api_key_hint: '…4321' });
  d.resolve(after);
  await settle();
  const posts = sent('POST /api/providers');
  eq(posts.length, 1);
  assert.deepStrictEqual(copy(posts[0].body), { name: 'nha_rieng', base_url: 'https://rieng.example.test/v1', api_key: KEY });
  ok(isOpen('nha_rieng') && !appRoot.querySelector('.cd-new'));
  eq($('cd-key-nha_rieng').value, '', 'Lưu xong ô khóa trống');
""",
    "luu_loi_con_chu_khong_lo_khoa": r"""
  routes['PUT /api/providers/gemini'] = () => { const e = new Error('x'); e.status = 500; e.data = { code: 'cd_config_save_failed', detail: 'ghi file hỏng' }; throw e; };
  await openSettings();
  $('cd-prov-gemini').click();
  type($('cd-key-gemini'), KEY);
  $('cd-save-gemini').click();
  await settle();
  eq($('cd-key-gemini').value, KEY);
  ok(provRow('gemini').querySelector('.msg'), 'Có câu báo lỗi ở đúng dòng');
  ok(!$('cd-save-gemini').disabled, 'Lưu lại được');
  goneKey();
  const stored = JSON.stringify(vm.runInContext('Object.values(localStorage).map(String)', vmCtx));
  ok(!stored.includes(KEY), 'Khóa không vào localStorage');
""",
    "model_dang_dung_va_chua_dung": r"""
  // Model chỉ làm dự phòng cũng là đang dùng
  const names = (t) => t.querySelectorAll('.cd-model-name').map((n) => n.textContent);
  await openSettings();
  const tables = appRoot.querySelectorAll('.cd-models');
  assert.deepStrictEqual(copy(names(tables[0])).sort(), ['gemini-2.5-flash', 'gemini-2.5-pro']);
  assert.deepStrictEqual(copy(names(tables[1])), ['unused-<b>x</b>']);
  ok(text().includes('Model chưa vai nào dùng (1)'));
  const head = btnByText(appRoot.querySelector('.cd-unused'), 'Model chưa vai nào dùng');
  eq(head.getAttribute('aria-expanded'), 'false', 'Nhóm chưa dùng gập sẵn');
  head.click();
  routes['PUT /api/models/default'] = () => ({ ...copy(DATA.providers), chat_model: 'gemini-2.5-pro' });
  pick($('cd-def'), 'gemini-2.5-pro');
  await settle();
  eq(btnByText(appRoot.querySelector('.cd-unused'), 'Model chưa vai nào dùng').getAttribute('aria-expanded'), 'true', 'Vẽ lại vẫn mở');
""",
    "menu_model_ly_do_khoa_bo": r"""
  const why = (key) => { const m = vm.runInContext(`_cdMsg('${key}')`, vmCtx); return `${m.title} ${m.body}`; };
  await openSettings();
  more('gemini-2.5-flash').click();
  let del = btnByText(menu(), 'Bỏ model');
  ok(del.disabled || del.getAttribute('aria-disabled') === 'true');
  eq(del.querySelector('.m-why').textContent, why('cd_model_is_default'), 'Nói rõ đang là model mặc định');
  more('gemini-2.5-pro').click();
  del = btnByText(menu(), 'Bỏ model');
  ok(del.disabled || del.getAttribute('aria-disabled') === 'true');
  eq(del.querySelector('.m-why').textContent, why('cd_model_in_use'));
  more('unused-<b>x</b>').click();
  del = btnByText(menu(), 'Bỏ model');
  ok(!del.disabled && !del.querySelector('.m-why'), 'Model chưa dùng thì bỏ được');
  routes['DELETE /api/models'] = () => { const p = copy(DATA.providers); p.models = p.models.filter((m) => !m.name.startsWith('unused')); return p; };
  del.click();
  await settle();
  btnByText(activeConfirm(), 'Bỏ model').click();
  await settle();
  eq(sent('DELETE /api/models')[0].url, '/api/models?name=' + encodeURIComponent('unused-<b>x</b>'));
  ok(!appRoot.querySelector('.cd-unused'));
""",
    "thu_model_404_va_loi_khac": r"""
  const fail = (detail) => { const e = new Error('x'); e.status = 502; e.data = { code: 'ai_error', detail }; throw e; };
  await openSettings();
  routes['POST /api/providers/check_connection'] = (b) => {
    const name = JSON.stringify(b);
    if (name.includes('flash')) fail('Lỗi (404): model not found');
    fail('Lỗi (500): hỏng');
  };
  btnByText(appRoot, 'Thử mọi model đang dùng').click();
  await settle(); await settle();
  const rows = appRoot.querySelector('.cd-tests').querySelectorAll('li');
  eq(rows.length, 2, 'Chỉ thử model có vai dùng');
  const by = (n) => rows.find((r) => r.textContent.includes(n)).textContent;
  ok(by('flash').includes('không còn được phục vụ'), by('flash'));
  ok(by('pro').includes('Lỗi') && !by('pro').includes('không còn được phục vụ'), by('pro'));
""",
    "ten_o_va_nut_i_tach_nhau": r"""
  await openSettings();
  $('cd-add-provider').click();
  for (const lb of appRoot.querySelectorAll('label')) {
    ok(!lb.querySelector('button'), 'Nút "i" không nằm trong label: ' + lb.textContent);
    const id = lb.getAttribute('for') || lb.htmlFor;
    ok(id && $(id), 'Tên ô phải gắn với ô có thật: ' + lb.textContent);
  }
  ok(appRoot.querySelectorAll('label').length >= 15);
  for (const b of appRoot.querySelectorAll('button')) ok(!b.querySelector('button'), 'Nút lồng trong nút: ' + b.textContent);
""",
    "bo_nha_cung_cap_mot_goi": r"""
  const d = defer();
  routes['DELETE /api/providers/empty_prov'] = () => d.promise;
  await openSettings();
  ok($('cd-remove-gemini').disabled || $('cd-remove-gemini').getAttribute('aria-disabled') === 'true', 'Còn model thì khóa');
  $('cd-prov-empty_prov').click();
  $('cd-remove-empty_prov').click();
  await settle();
  btnByText(activeConfirm(), 'Bỏ').click();
  await settle();
  $('cd-remove-empty_prov').click();
  await settle();
  ok(!activeConfirm(), 'Đang bỏ thì không hỏi lần nữa');
  const after = copy(DATA.providers);
  after.providers = after.providers.filter((p) => p.name !== 'empty_prov');
  d.resolve(after);
  await settle();
  eq(sent('DELETE /api/providers/empty_prov').length, 1);
  ok(!$('cd-prov-empty_prov'));
""",
}


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    return _build_fixture(tmp_path_factory.mktemp("du_lieu"))


@pytest.mark.parametrize("name", sorted(_CASES))
def test_settings_8c11(name: str, data: dict[str, Any], tmp_path: Path) -> None:
    _run_case(_HELPERS.replace("__KEY__", _KEY) + _CASES[name], data, tmp_path)


def test_model_only_as_fallback_counts_as_used(data: dict[str, Any], tmp_path: Path) -> None:
    """Model chỉ được chọn làm dự phòng vẫn nằm ở bảng đang dùng."""
    changed = {**data, "providers": {**data["providers"], "models": [
        {**m, "used_by": [{"role": "draft", "book_id": None, "usage": "fallback"}]} if m["name"].startswith("unused") else m
        for m in data["providers"]["models"]
    ]}}
    _run_case(
        "await openSettings();"
        "ok(!appRoot.querySelector('.cd-unused'), 'Không còn nhóm chưa dùng');"
        "eq(appRoot.querySelectorAll('.cd-models').length, 1);",
        changed,
        tmp_path,
    )
