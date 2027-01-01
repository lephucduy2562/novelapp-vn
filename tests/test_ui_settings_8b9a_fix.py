"""Kiểm thử các lỗi giao diện sửa sau kiểm lần 1 của GD8b-NV09a (mục 10.4, 10.5 file nhiệm vụ)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
from typing import Any

import pytest

from app.preset import DEFAULT_PRESET
from test_ui_settings_8b9a import _NODE_HARNESS, _build_fixture, _run_node

REPO_ROOT = Path(__file__).resolve().parent.parent

# Dùng lại phần dựng trang giả của X2, bỏ phần ca thử.
_PRELUDE = _NODE_HARNESS[: _NODE_HARNESS.index("(async () => {")].replace(
    "ctxObj.updateTopbar = () => {};",
    "const realTopbar = ctxObj.updateTopbar; ctxObj.updateTopbar = () => {};",
)

_HELPERS = r"""
const $ = (id) => doc.getElementById(id);
const copy = (v) => JSON.parse(JSON.stringify(v));
const settle = async () => { for (let i = 0; i < 6; i++) await flush(); };
const type = (el, v) => { el.focus(); el.value = v; el.dispatchEvent({ type: 'input' }); };
const pick = (el, v) => { el.value = v; el.dispatchEvent({ type: 'change' }); };
const ok = (v, m) => assert.ok(v, m);
const eq = (a, b, m) => assert.strictEqual(a, b, m);
const defer = () => { const d = {}; d.promise = new Promise((res, rej) => { d.resolve = res; d.reject = rej; }); return d; };
const baseApi = ctxObj.callApi;
// Đặt câu trả lời riêng cho từng đường gọi; đường không đặt thì trả dữ liệu thật của TestClient.
const routes = {};
ctxObj.callApi = async (url, opts = {}) => {
  const key = `${opts.method || 'GET'} ${url.split('?')[0]}`;
  if (routes[key]) {
    apiCalls.push({ url, method: opts.method || 'GET', body: opts.body });
    return routes[key](opts.body, url);
  }
  return baseApi(url, opts);
};
const sent = (key) => apiCalls.filter((c) => `${c.method} ${c.url.split('?')[0]}` === key);
const ticks = [];
ctxObj.setInterval = (fn) => { ticks.push(fn); return ticks.length; };
ctxObj.clearInterval = (id) => { ticks[id - 1] = () => {}; };
const guard = () => vm.runInContext('_beforeLeaveGuard', vmCtx);
const openSettings = async () => { loc.hash = '#/settings'; await ctxObj.renderSettingsScreen(appRoot); };
const openTab = async (tab) => { loc.hash = '#/presets/' + tab; await ctxObj.renderPresetsScreen(appRoot, tab); };
const freshPresets = async (tab) => {
  vm.runInContext('_presetsResetSessionState(); _setRailMode("book");', vmCtx);
  await openTab(tab);
};
const roleRow = (r) => appRoot.querySelector('#rl-' + r);
const provRow = (name) => name === 'Nhà cung cấp mới' ? appRoot.querySelector('.cd-new') : appRoot.querySelectorAll('.srow').find((r) => r.querySelector('.srow-t').textContent === name);
const barBtn = (txt) => btnByText(appRoot.querySelector('.savebar'), txt);
const echoPreset = (cfg, eff) => ({ book_id: DATA.book.id, config_json: copy(cfg), effective_preset: copy(eff || DATA.bookPreset.effective_preset) });
"""


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """Dữ liệu thật từ TestClient, dựng một lần; mỗi ca nhận một bản riêng qua JSON."""
    return _build_fixture(tmp_path_factory.mktemp("du_lieu"))


def _run_case(body: str, data: dict[str, Any], tmp_path: Path) -> None:
    script = (
        _PRELUDE
        + _HELPERS
        + "(async () => {\n"
        + body
        + "\nranToEnd = true;\n})().catch((err) => { console.error(err); process.exit(1); });\n"
    )
    _run_node(script, data, tmp_path)


_CASES: dict[str, str] = {
    "cai_dat_giu_nhap_khi_doi_mac_dinh": r"""
  routes['PUT /api/models/default'] = () => ({ ...copy(DATA.providers), chat_model: 'gemini-2.5-pro' });
  await openSettings();
  type($('cd-key-empty_prov'), 'FAKE-DANG-GO');
  pick($('cd-def'), 'gemini-2.5-pro');
  await settle();
  eq($('cd-def').value, 'gemini-2.5-pro');
  eq($('cd-key-empty_prov').value, 'FAKE-DANG-GO', 'Chữ đang gõ phải còn');
  eq(doc.activeElement, $('cd-key-empty_prov'), 'Ô đang gõ giữ con trỏ sau khi vẽ lại');
  // Rời màn khi còn ô chưa lưu thì hỏi
  const leaving = guard()('#/shelf');
  await flush();
  ok(activeConfirm(), 'Rời Cài đặt phải hỏi');
  btnByText(activeConfirm(), 'Ở lại').click();
  eq(await leaving, false);
""",
    "cai_dat_go_them_trong_luc_luu": r"""
  const d = defer();
  routes['PUT /api/providers/gemini'] = () => d.promise;
  await openSettings();
  type($('cd-key-gemini'), 'FAKE-MOT');
  const saveBtn = btnByText(provRow('gemini'), 'Lưu');
  saveBtn.click(); saveBtn.disabled = false; saveBtn.click();
  type($('cd-key-gemini'), 'FAKE-MOT-HAI');
  d.resolve(copy(DATA.providers));
  await settle();
  eq(sent('PUT /api/providers/gemini').length, 1, 'Bấm đúp chỉ gửi một lần');
  eq($('cd-key-gemini').value, 'FAKE-MOT-HAI', 'Chữ gõ sau lúc bấm Lưu phải còn');
  ok(appRoot.textContent.includes('Có thay đổi chưa lưu'));
  // Lưu nốt thì ô khóa trống lại
  routes['PUT /api/providers/gemini'] = () => copy(DATA.providers);
  btnByText(provRow('gemini'), 'Lưu').click();
  await settle();
  eq($('cd-key-gemini').value, '');
  ok(!appRoot.textContent.includes('Có thay đổi chưa lưu'));
""",
    "cai_dat_luu_xong_doi_cau_ket_qua_thu": r"""
  routes['POST /api/providers/check_connection'] = () => ({ model: 'gemini-2.5-flash', elapsed_ms: 1200 });
  routes['PUT /api/providers/gemini'] = () => copy(DATA.providers);
  await openSettings();
  type($('cd-name-gemini'), 'ten-moi');
  type($('cd-key-gemini'), 'FAKE-THU');
  btnByText(provRow('gemini'), 'Thử kết nối').click();
  await settle();
  eq(sent('POST /api/providers/check_connection')[0].body.name, 'gemini', 'Thử phải gửi tên đang lưu');
  ok(provRow('gemini').textContent.includes('chưa lưu; bấm Lưu'));
  type($('cd-name-gemini'), 'gemini');
  btnByText(provRow('gemini'), 'Lưu').click();
  await settle();
  ok(!provRow('gemini').textContent.includes('chưa lưu; bấm Lưu'), 'Lưu xong không còn câu "chưa lưu"');
  ok(provRow('gemini').textContent.includes('trả lời sau 1,2 giây'));
  // Lưu giá trị khác giá trị đã thử thì bỏ kết quả cũ
  type($('cd-key-gemini'), 'FAKE-KHAC');
  btnByText(provRow('gemini'), 'Lưu').click();
  await settle();
  ok(!provRow('gemini').textContent.includes('trả lời sau'));
""",
    "cai_dat_thu_xong_khong_dung_lai_o_dang_go": r"""
  const d = defer();
  routes['POST /api/providers/check_connection'] = () => d.promise;
  await openSettings();
  btnByText(provRow('gemini'), 'Thử kết nối').click();
  const other = $('cd-url-empty_prov');
  type(other, 'https://dang-go.test/v1');
  // Thẻ được vẽ lại giữa chừng (mở dòng thêm nhà cung cấp): đồng hồ vẫn chạy ở phần đang thấy
  btnByText(appRoot, 'Thêm nhà cung cấp').click();
  const realNow = Date.now;
  Date.now = () => realNow() + 7000;
  ticks.forEach((fn) => fn());
  Date.now = realNow;
  ok(/đã chờ 7 giây/.test(provRow('gemini').textContent), 'Đồng hồ phải chạy tiếp');
  const box = $('cd-url-empty_prov');
  box.focus();
  d.resolve({ model: 'gemini-2.5-flash', elapsed_ms: 900 });
  await settle();
  ok(provRow('gemini').textContent.includes('trả lời sau 0,9 giây'));
  eq($('cd-url-empty_prov'), box, 'Thử xong không dựng lại ô ở dòng khác');
  eq(box.value, 'https://dang-go.test/v1');
""",
    "hop_them_model_chi_dong_hop_cua_minh": r"""
  const d = defer();
  routes['POST /api/models'] = () => d.promise;
  routes['POST /api/providers/list_models'] = () => ({ model_names: [] });
  await openSettings();
  btnByText(appRoot, 'Thêm model').click();
  type($('mdl-name'), 'model-mot');
  btnByText(dialog, 'Lưu').click();
  btnByText(dialog, 'Thôi').click();
  btnByText(appRoot, 'Thêm model').click();
  type($('mdl-name'), 'dang-go-hop-hai');
  d.resolve(copy(DATA.providers));
  await settle();
  eq(dialog.hidden, false, 'Hộp thứ hai không bị đóng');
  eq($('mdl-name').value, 'dang-go-hop-hai');
""",
    "hop_ket_noi_ai_xong_va_thoi": r"""
  let saved = 0;
  const put = defer();
  routes['PUT /api/providers'] = () => put.promise;
  routes['POST /api/providers/check_connection'] = () => ({ model: 'gemini-2.5-flash', elapsed_ms: 500 });
  // Bấm Thôi lúc đang lưu: máy đã lưu nên màn phải cập nhật
  ctxObj.openQuickAiDialog({ onSaved: () => { saved += 1; } });
  type($('qa-key'), 'FAKE-1');
  btnByText(dialog, 'Thử và lưu').click();
  btnByText(dialog, 'Thôi').click();
  put.resolve({});
  await settle();
  eq(saved, 1, 'Đóng hộp giữa chừng vẫn phải gọi onSaved');
  eq(sent('POST /api/providers/check_connection').length, 0);
  // Thử xong, bấm Xong: chỉ đóng hộp
  ctxObj.openQuickAiDialog({ onSaved: () => { saved += 1; } });
  type($('qa-key'), 'FAKE-1');
  btnByText(dialog, 'Thử và lưu').click();
  await settle();
  const before = apiCalls.length;
  btnByText(dialog, 'Xong').click();
  await settle();
  eq(apiCalls.length, before, 'Xong không gửi thêm yêu cầu nào');
  eq(dialog.hidden, true);
  eq(saved, 2);
""",
    "danh_sach_model_doi_o_giua_chung": r"""
  const d = defer();
  routes['POST /api/providers/list_models'] = () => d.promise;
  ctxObj.openQuickAiDialog({});
  type($('qa-key'), 'FAKE-1');
  const getBtn = btnByText(dialog, 'Lấy danh sách model');
  getBtn.click();
  pick($('qa-prov'), 'other');
  eq(getBtn.disabled, false, 'Đổi loại khi đang tải thì nút phải bấm lại được');
  type($('qa-url'), 'https://mot.test/v1');
  getBtn.click();
  type($('qa-url'), 'https://hai.test/v1');
  d.resolve({ model_names: ['cua-dia-chi-cu'] });
  await settle();
  ok(!dialog.textContent.includes('cua-dia-chi-cu'), 'Không hiện danh sách của địa chỉ cũ');
  // Danh sách đã hiện mà đổi địa chỉ thì bỏ
  routes['POST /api/providers/list_models'] = () => ({ model_names: Array.from({ length: 30 }, (_x, i) => 'm-' + i) });
  $('qa-model').value = '';
  getBtn.click();
  await settle();
  eq(dialog.querySelectorAll('.combo-opt').length, 30);
  // Mũi tên: dòng đang chọn được cuộn vào khung
  const shown = [];
  MiniNode.prototype.scrollIntoView = function () { shown.push(this.textContent); };
  for (let i = 0; i < 20; i++) $('qa-model').dispatchEvent({ type: 'keydown', key: 'ArrowDown' });
  eq(shown.length, 20);
  eq(shown[19], 'm-19');
  type($('qa-url'), 'https://ba.test/v1');
  eq(dialog.querySelectorAll('.combo-opt').length, 0);
""",
    "cai_dat_thu_lai_nha_moi_va_dia_chi_trong": r"""
  routes['POST /api/providers/check_connection'] = () => { throw makeApiErr(502, 'cd_test_fail', 'x', {}, 'network_error'); };
  await openSettings();
  btnByText(appRoot, 'Thêm nhà cung cấp').click();
  type($('cd-new-name'), 'ten"] la');
  type($('cd-new-url'), 'https://moi.test/v1');
  type($('cd-new-key'), 'FAKE-1');
  btnByText(provRow('Nhà cung cấp mới'), 'Thử kết nối').click();
  await settle();
  ok(!provRow('Nhà cung cấp mới').textContent.includes('Chạy tiếp'), 'Lý do lỗi không dặn việc ở trang viết');
  btnByText(appRoot.querySelector('.next'), 'Thử kết nối').click();
  await settle();
  eq(sent('POST /api/providers/check_connection').length, 2, 'Nút ở Việc tiếp theo phải thử lại');
  // Địa chỉ trống: báo tại chỗ, không gửi
  type($('cd-url-gemini'), '');
  btnByText(provRow('gemini'), 'Thử kết nối').click();
  await settle();
  eq(sent('POST /api/providers/check_connection').length, 2);
  ok(provRow('gemini').textContent.includes(ctxObj._uiGetMessage('cd_url_invalid').title));
""",
    "cai_dat_file_cau_hinh_hong": r"""
  routes['GET /api/providers'] = () => { throw makeApiErr(409, 'cd_config_broken', 'Lỗi khi đọc file cấu hình: dòng 3'); };
  await openSettings();
  ok(appRoot.textContent.includes('Tệp cấu hình kết nối AI (config.toml) bị hỏng.'));
  ok(appRoot.textContent.includes('Lỗi khi đọc file cấu hình: dòng 3'), 'Có Chi tiết kỹ thuật');
  ok(!appRoot.textContent.includes('Chưa kết nối AI'));
  ok(!btnByText(appRoot, 'Kết nối AI'), 'Không mời kết nối, vì sẽ ghi đè file');
""",
    "thu_moi_model_nguong_cham_loi_va_roi_man": r"""
  const waits = [];
  routes['POST /api/providers/check_connection'] = (b) => {
    if (b.model === 'loi') throw makeApiErr(502, 'cd_test_fail', 'chi tiet 123', {}, 'network_error');
    return { model: b.model, elapsed_ms: { cham: 10000, nhanh: 9999 }[b.model] };
  };
  const rows = await ctxObj._runTestModelsSequential({ models: ['cham', 'nhanh', 'loi', 'cham'] });
  eq(rows.map((r) => r.status).join(), 'slow,ok,error');
  ok(!rows[2].reason.includes('Chạy tiếp'));
  let stop = false;
  apiCalls.length = 0;
  const part = await ctxObj._runTestModelsSequential({
    models: ['cham', 'nhanh', 'loi'], shouldStop: () => stop, onProgress: (rs, r) => { if (r.status === 'slow') stop = true; },
  });
  eq(part.length, 1);
  eq(apiCalls.length, 1, 'Rời màn thì không gọi các model còn lại');
  // Bảng ở Cài đặt: có Chi tiết kỹ thuật, và ô đang gõ không bị dựng lại
  routes['POST /api/providers/check_connection'] = () => { throw makeApiErr(502, 'cd_test_fail', 'chi tiet 123', {}, 'network_error'); };
  await openSettings();
  const box = $('cd-url-gemini');
  type(box, 'https://dang-go.test');
  btnByText(appRoot.querySelector('.next'), 'Thử mọi model đang dùng').click();
  await settle();
  eq($('cd-url-gemini'), box);
  ok(appRoot.querySelector('.cd-tests .tech').textContent.includes('chi tiet 123'));
""",
    "thiet_lap_luu_roi_doi_trang_con": r"""
  const d = defer();
  routes['PUT /api/presets'] = () => d.promise;
  await freshPresets('style');
  const before = copy(DATA.bookPreset.config_json);
  type($('tl-style'), 'dòng một');
  barBtn('Lưu').click();
  barBtn('Lưu').disabled = false;
  barBtn('Lưu').click();
  type($('tl-style'), 'dòng một và gõ tiếp');
  eq(sent('PUT /api/presets').length, 1);
  const body = sent('PUT /api/presets')[0].body;
  eq(JSON.stringify(body.base_config_json), JSON.stringify(before), 'Phải gửi bản nền để máy chủ dò xung đột');
  eq(body.config_json.style_note, 'dòng một');
  await openTab('roles');
  d.resolve(echoPreset(body.config_json));
  await settle();
  // Phần gõ sau lúc bấm Lưu còn nguyên và vẫn chưa lưu; lần lưu sau dùng bản nền mới
  ok(appRoot.textContent.includes('1 thay đổi chưa lưu.'));
  await openTab('style');
  eq($('tl-style').value, 'dòng một và gõ tiếp');
  routes['PUT /api/presets'] = (b) => echoPreset(b.config_json);
  barBtn('Lưu').click();
  await settle();
  eq(sent('PUT /api/presets')[1].body.base_config_json.style_note, 'dòng một');
  ok(!appRoot.textContent.includes('thay đổi chưa lưu.'));
  // Lưu xong hẳn khi đang ở trang con kia: không còn báo chưa lưu
  const d2 = defer();
  routes['PUT /api/presets'] = () => d2.promise;
  type($('tl-style'), 'ba');
  barBtn('Lưu').click();
  await openTab('roles');
  d2.resolve(echoPreset(sent('PUT /api/presets')[2].body.config_json));
  await settle();
  ok(!appRoot.textContent.includes('thay đổi chưa lưu.'));
""",
    "vai_ai_theo_model_ghi_null": r"""
  const g = DATA.globalPreset;
  g.config_json = { role_max_output_tokens: { draft: 4000 }, role_reasoning_efforts: { draft: 'high' }, role_fallback_models: { draft: 'gemini-2.5-pro' }, extra_role_prompts: { draft: 'Lời chung' } };
  Object.assign(g.effective_preset, copy(g.config_json));
  let body = null;
  routes['PUT /api/presets'] = (b) => { body = b.config_json; return echoPreset(b.config_json); };
  await freshPresets('roles');
  eq($('t-summarize').value, '0,2');
  type($('t-summarize'), '');
  eq($('o-draft').value, '4000');
  type($('o-draft'), '');
  eq($('th-draft').value, 'high');
  pick($('th-draft'), '');
  ok($('fb-draft').textContent.includes('Theo Thiết lập chung: gemini-2.5-pro'));
  pick($('fb-draft'), '__none__');
  type($('x-draft'), '');
  type($('t-draft'), '');
  barBtn('Lưu').click();
  await settle();
  eq(JSON.stringify(body.role_temperatures), '{"summarize":null}', 'Vai không có nhiệt độ nền thì không ghi gì');
  eq(body.role_max_output_tokens.draft, null);
  eq(body.role_reasoning_efforts.draft, null);
  eq(body.role_fallback_models.draft, null);
  eq(body.extra_role_prompts.draft, '');
  for (const again of [false, true]) {
    if (again) { DATA.bookPreset.config_json = copy(body); await freshPresets('roles'); }
    eq($('t-summarize').value, '');
    eq($('o-draft').value, '');
    eq($('th-draft').value, '');
    eq($('fb-draft').value, '__none__');
    eq($('x-draft').value, '');
  }
  // Ở Thiết lập chung cũng bỏ được 0,2 mặc định của app
  btnByText(appRoot, 'Thiết lập chung').click();
  await settle();
  type($('t-summarize'), '');
  barBtn('Lưu').click();
  await settle();
  eq(body.role_temperatures.summarize, null);
  ok(!$('fb-draft').textContent.includes('Theo Thiết lập chung'));
""",
    "thiet_lap_tra_ve_chung_hien_gia_tri_chung": r"""
  DATA.bookPreset.config_json.chapter_length_words = 3500;
  DATA.bookPreset.effective_preset.chapter_length_words = 3500;
  DATA.bookPreset.effective_preset.role_models = { draft: 'gemini-2.5-pro' };
  await freshPresets('style');
  eq($('tl-len').value, '3500');
  // Ở Thiết lập chung: bỏ số đã đặt thì về mặc định của app, không phải số chung đã lưu
  DATA.globalPreset.config_json = { chapter_length_words: 2222 };
  DATA.globalPreset.effective_preset.chapter_length_words = 2222;
  await freshPresets('style');
  btnByText(appRoot, 'Thiết lập chung').click();
  await settle();
  eq($('tl-len').value, '2222');
  type($('tl-len'), '');
  await openTab('roles');
  await openTab('style');
  eq($('tl-len').value, '3000');
  DATA.globalPreset.config_json = {};
  DATA.globalPreset.effective_preset.chapter_length_words = 3000;
  await freshPresets('style');
  const lenRow = () => appRoot.querySelectorAll('.set-row').find((r) => r.querySelector('#tl-len'));
  btnByText(lenRow(), 'Theo Thiết lập chung').click();
  eq($('tl-len').value, '3000');
  // Nhãn đổi ngay khi sửa, và không dựng lại ô đang gõ
  const box = $('tl-len');
  ok(!lenRow().textContent.includes('Riêng cho sách này'));
  type(box, '4000');
  eq($('tl-len'), box);
  ok(lenRow().textContent.includes('Riêng cho sách này'));
  btnByText(lenRow(), 'Theo Thiết lập chung').click();
  eq($('tl-len').value, '3000');

  routes['POST /api/providers/check_connection'] = (b) => ({ model: b.model, elapsed_ms: 100 });
  await openTab('roles');
  const sel = $('m-draft');
  eq(sel.value, 'gemini-2.5-pro');
  pick(sel, '');
  ok(sel.children[0].textContent.includes('gemini-2.5-flash'));
  ok(!roleRow('draft').textContent.includes('Riêng cho sách ở 2 ô'));
  btnByText(roleRow('draft'), 'Thử kết nối vai này').click();
  await settle();
  eq(sent('POST /api/providers/check_connection')[0].body.model, 'gemini-2.5-flash');
  pick($('m-draft'), 'unused-<b>x</b>');
  btnByText(roleRow('draft'), 'Thử kết nối vai này').click();
  await settle();
  eq(sent('POST /api/providers/check_connection')[1].body.model, 'unused-<b>x</b>', 'Thử model đang chọn dù chưa lưu');
""",
    "thiet_lap_so_go_sai_va_loi_o_trang_con_kia": r"""
  await freshPresets('style');
  type($('tl-len'), '12abc');
  barBtn('Lưu').click();
  await settle();
  eq($('tl-len').value, '12abc');
  eq(doc.activeElement, $('tl-len'));
  eq(sent('PUT /api/presets').length, 0);
  // Sai ở Cách viết, bấm Lưu ở Vai AI: mở Cách viết và đưa con trỏ vào ô sai
  await openTab('roles');
  barBtn('Lưu').click();
  await settle();
  eq(loc.hash, '#/presets/style');
  await openTab('style');
  eq(doc.activeElement, $('tl-len'));
  type($('tl-len'), '3000');
  // Sai ở Vai AI, bấm Lưu ở Cách viết
  await openTab('roles');
  type($('t-draft'), '1,x');
  type($('o-outline'), '9000');
  await openTab('style');
  barBtn('Lưu').click();
  await settle();
  eq(loc.hash, '#/presets/roles');
  await openTab('roles');
  eq($('t-draft').value, '1,x');
  eq(doc.activeElement, $('t-draft'));
  ok(roleRow('draft').classList.contains('is-open'));
  // 9.000 vượt giới hạn 8.192 của model mặc định
  type($('t-draft'), '1');
  barBtn('Lưu').click();
  await settle();
  ok(roleRow('outline').textContent.includes('lớn hơn giới hạn của model gemini-2.5-flash (8.192 token)'));
  eq(sent('PUT /api/presets').length, 0);
""",
    "vai_ai_dang_thu_ma_sua_vai_khac": r"""
  const d = defer();
  routes['POST /api/providers/check_connection'] = () => d.promise;
  await freshPresets('roles');
  btnByText(roleRow('draft'), 'Thử kết nối vai này').click();
  pick($('m-outline'), 'gemini-2.5-pro');
  // Đổi sang trang con kia rồi quay lại: lần thử vẫn sống
  await openTab('style');
  await openTab('roles');
  const box = $('x-brief');
  type(box, 'đang gõ');
  d.resolve({ model: 'gemini-2.5-pro', elapsed_ms: 700 });
  await settle();
  ok(roleRow('draft').textContent.includes('0,7 giây'), 'Kết quả hiện ở phần đang thấy');
  ok(!roleRow('draft').textContent.includes('Đang thử'));
  // Thử mọi model đang chạy không dựng lại ô đang gõ
  btnByText(appRoot, 'Bỏ thay đổi').click();
  const box2 = $('x-brief');
  routes['POST /api/providers/check_connection'] = () => { throw makeApiErr(502, 'cd_test_fail', 'chi tiet 9', {}, 'network_error'); };
  btnByText(appRoot.querySelector('.next'), 'Thử mọi model').click();
  await settle();
  eq($('x-brief'), box2);
  ok(appRoot.querySelector('td .tech').textContent.includes('chi tiet 9'));
""",
    "thiet_lap_hoi_khi_roi_va_bang_xung_dot": r"""
  await freshPresets('style');
  type($('tl-style'), 'sửa dở');
  eq(await guard()('#/presets/roles'), true, 'Đổi trang con không hỏi');
  const leaving = guard()('#/shelf');
  await flush();
  ok(activeConfirm());
  btnByText(activeConfirm(), 'Ở lại').click();
  eq(await leaving, false);
  const show = (k, v) => ctxObj._formatPresetConflictValue(k, v, true);
  eq(show('role_reasoning_efforts', 'high'), 'Cao');
  eq(show('role_temperatures', 0.5), '0,5');
  eq(show('role_max_output_tokens', 4000), '4.000');
  eq(show('role_temperatures', null), 'Theo model');
  eq(show('role_fallback_models', null), 'Không có');
  // Sửa thêm trong lúc bảng xung đột đang mở không bị mất
  const server = { ...copy(DATA.bookPreset.config_json), chapter_length_words: 2500 };
  routes['PUT /api/presets'] = () => { const e = makeApiErr(409, 'set_conflict', 'x', { time: '10:00' }); e.data.config_json = server; throw e; };
  barBtn('Lưu').click();
  await settle();
  type($('tl-style'), 'sửa dở thêm');
  routes['PUT /api/presets'] = (b) => echoPreset(b.config_json);
  btnByText(appRoot, 'Lưu theo lựa chọn').click();
  await settle();
  eq($('tl-len').value, '2500');
  eq($('tl-style').value, 'sửa dở thêm');
  ok(appRoot.textContent.includes('1 thay đổi chưa lưu.'));
""",
    "dia_chi_presets_va_tieu_de_mot_lan": r"""
  const replaced = [];
  ctxObj.window.history = { replaceState: (_s, _t, h) => { replaced.push(h); loc.hash = h; } };
  vm.runInContext('_presetsResetSessionState()', vmCtx);
  loc.hash = '#/presets';
  await ctxObj._renderMatchedRoute(appRoot, '#/presets');
  ok(replaced.every((to) => to === '#/presets/style'), 'Thay địa chỉ, không thêm mục lịch sử');
  const nav = doc.createElement('nav'); nav.id = 'app-nav';
  const head = doc.createElement('header'); head.id = 'page-header';
  const title = doc.createElement('h1'); title.id = 'page-title';
  const back = doc.createElement('button'); back.id = 'btn-back';
  doc.body.append(nav, head, title, back);
  for (const h of ['#/settings', '#/tools', '#/presets/style', '#/presets/roles']) {
    head.classList.remove('hidden');
    loc.hash = h;
    realTopbar({ visible: true, title: 'X' });
    ok(head.classList.contains('hidden'), h + ' chỉ có một tiêu đề');
  }
  head.classList.remove('hidden');
  loc.hash = '#/shelf';
  realTopbar({ visible: true, title: 'X' });
  ok(head.classList.contains('hidden'), '#/shelf chỉ có một tiêu đề');
""",
    "cong_cu_so_token_va_loi_khoi_phuc": r"""
  eq(ctxObj._ccFormatTokensVi(999499), '999 nghìn');
  eq(ctxObj._ccFormatTokensVi(999500), '1 triệu');
  const name = DATA.backups[0].backup_name;
  const key = `POST /api/backups/${encodeURIComponent(name)}/restore`;
  loc.hash = '#/tools';
  await ctxObj.renderToolsScreen(appRoot);
  const texts = {};
  for (const [label, err] of [
    ['bad', makeApiErr(400, '', 'hỏng')],
    ['missing', makeApiErr(404, '', 'mất')],
    ['server', makeApiErr(500, 'er_unknown', 'boom')],
    ['network', Object.assign(new Error('Failed to fetch'), { status: 0 })],
  ]) {
    apiCalls.length = 0;
    const d = defer();
    routes[key] = () => d.promise;
    btnByText(appRoot, 'Khôi phục…').click();
    const go = btnByText(dialog, 'Khôi phục bản này');
    go.click(); go.disabled = false; go.click();
    eq(sent(key).length, 1, 'Bấm đúp chỉ gửi một lần');
    d.reject(err);
    await settle();
    texts[label] = dialog.textContent;
    vm.runInContext('_uiCloseDialog(false)', vmCtx);
  }
  const bad = 'Bản sao lưu này không dùng được.';
  ok(texts.bad.includes(bad));
  ok(texts.missing.includes('Không còn thấy tệp sao lưu này.'));
  ok(!texts.server.includes(bad) && !texts.server.includes('chưa đụng vào dữ liệu'));
  ok(!texts.network.includes(bad) && !texts.network.includes('chưa đụng vào dữ liệu'));
""",
}


@pytest.mark.parametrize("name", list(_CASES))
def test_ui_fix_case(name: str, data: dict[str, Any], tmp_path: Path) -> None:
    _run_case(_CASES[name], data, tmp_path)


def test_backup_button_ignores_second_click(data: dict[str, Any], tmp_path: Path) -> None:
    """Gọi thẳng nút cũ sau khi thanh Việc tiếp theo đã vẽ lại: vẫn chỉ gửi một yêu cầu."""
    _run_case(
        r"""
  const d = defer();
  routes['POST /api/backups'] = () => d.promise;
  loc.hash = '#/tools';
  await ctxObj.renderToolsScreen(appRoot);
  const old = btnByText(appRoot, 'Sao lưu ngay');
  old.click();
  old.disabled = false;
  old.click();
  eq(sent('POST /api/backups').length, 1);
  d.resolve({ ok: true });
  await settle();
""",
        data,
        tmp_path,
    )


def test_js_defaults_match_default_preset() -> None:
    """_PRESET_APP_DEFAULTS ở presets.js phải khớp DEFAULT_PRESET của máy chủ."""
    script = (
        "const vm=require('vm'),fs=require('fs');const c=vm.createContext({console});"
        "vm.runInContext(fs.readFileSync('web/js/presets.js','utf8'),c);"
        "console.log(vm.runInContext('JSON.stringify(_PRESET_APP_DEFAULTS)',c));"
    )
    proc = subprocess.run(
        ["node", "-e", script], cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8", check=True
    )
    js_defaults: dict[str, Any] = json.loads(proc.stdout)
    assert js_defaults == {key: DEFAULT_PRESET[key] for key in js_defaults}
