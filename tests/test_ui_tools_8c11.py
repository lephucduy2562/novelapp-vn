"""Màn Công cụ 8c.11 phần 5: năm bản sao lưu mới nhất, sao lưu và khôi phục chỉ gửi một lần."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from test_ui_settings_8b9a import _build_fixture
from test_ui_settings_8b9a_fix import _run_case

_HELPERS = r"""
  const makeBackup = (i, withKey = false) => ({
    backup_name: `novelapp_202612${String(i).padStart(2, '0')}_210000.zip`,
    size_bytes: 2 * 1024 * 1024, created_at: `2026-12-${String(i).padStart(2, '0')}T21:00:00`, include_config: withKey,
  });
  let backups = [7, 6, 5, 4, 3, 2, 1].map((i) => makeBackup(i, i === 6));
  routes['GET /api/backups'] = () => copy(backups);
  const openTools = async () => { loc.hash = '#/tools'; await ctxObj.renderToolsScreen(appRoot); await settle(); };
  const rows = () => appRoot.querySelectorAll('.trow');
  const next = () => appRoot.querySelector('.next');
  const dialogOpen = () => !$('ui-dialog').hidden;
"""

_CASES: dict[str, str] = {
    "nam_ban_moi_nhat": r"""
  await openTools();
  eq(rows().length, 5);
  ok(rows()[0].textContent.includes('2,0 MB · không kèm khóa API'));
  ok(rows()[1].textContent.includes('có kèm khóa API'));
  btnByText(appRoot, 'Xem thêm 2 bản cũ hơn').click();
  eq(rows().length, 7);
  ok(!$('cc-older'));
  ok(doc.activeElement === rows()[5].querySelector('button'), 'Con trỏ sang bản cũ đầu tiên');
  backups = backups.slice(0, 5);
  await openTools();
  ok(rows().length === 5 && !$('cc-older'), 'Đúng năm bản thì không có nút xem thêm');
  backups = [];
  await openTools();
  eq(rows().length, 0);
  ok(appRoot.textContent.includes('Chưa có bản sao lưu nào.'));
  eq(next().dataset.ruleId, 'no_backup');
""",
    "sao_luu_xong_ma_tai_lai_hong": r"""
  await openTools();
  $('cc-withkey-switch').click();
  const saved = makeBackup(8, true);
  routes['POST /api/backups'] = () => saved;
  routes['GET /api/backups'] = () => { throw makeApiErr(500, 'er_unknown', 'x'); };
  btnByText(appRoot, 'Sao lưu ngay').click();
  await settle();
  eq(sent('POST /api/backups').length, 1);
  eq(sent('POST /api/backups')[0].body.include_config, true);
  ok(toasts.at(-1).msg.includes('Đã tạo bản sao lưu lúc'));
  eq(toasts.length, 1, 'Không báo lỗi khi bản đã tạo xong');
  ok(rows()[0].textContent.includes('có kèm khóa API'));
  eq(rows().length, 5);
  ok(btnByText(appRoot, 'Xem thêm 3 bản cũ hơn'));
""",
    "roi_man_khi_dang_sao_luu": r"""
  await openTools();
  const d = defer();
  routes['POST /api/backups'] = () => d.promise;
  const btn = btnByText(appRoot, 'Sao lưu ngay');
  btn.focus(); btn.click();
  ok(doc.activeElement === btnByText(appRoot, 'Đang sao lưu'), 'Con trỏ còn ở nút, không phải ' + (doc.activeElement || {}).textContent);
  await openTools();
  eq(next().dataset.ruleId, 'backing_up', 'Quay lại vẫn thấy đang sao lưu');
  btnByText(appRoot, 'Đang sao lưu').click();
  eq(sent('POST /api/backups').length, 1);
  backups = [makeBackup(8), ...backups];
  d.resolve(backups[0]);
  await settle();
  ok(btnByText(appRoot, 'Sao lưu ngay'));
  ok(btnByText(appRoot, 'Xem thêm 3 bản cũ hơn'));
""",
    "sao_luu_xong_trong_luc_man_dang_tai": r"""
  await openTools();
  const post = defer(), list = defer();
  routes['POST /api/backups'] = () => post.promise;
  btnByText(appRoot, 'Sao lưu ngay').click();
  routes['GET /api/backups'] = () => list.promise;
  const opening = openTools();
  const old = copy(backups);
  backups = [makeBackup(8), ...backups];
  routes['GET /api/backups'] = () => copy(backups);
  post.resolve(backups[0]);
  await settle();
  list.resolve(old);
  await opening;
  ok(btnByText(appRoot, 'Xem thêm 3 bản cũ hơn'), 'Bản vừa tạo không bị thiếu');
""",
    "khoi_phuc_mot_lan_roi_tai_lai": r"""
  await openTools();
  let reloads = 0;
  loc.reload = () => { reloads += 1; };
  const key = `POST /api/backups/${backups[0].backup_name}/restore`;
  const d = defer();
  routes[key] = () => d.promise;
  rows()[0].querySelector('button').click();
  btnByText($('ui-dialog'), 'Khôi phục bản này').click();
  vm.runInContext('_uiRequestCloseDialog()', vmCtx);
  ok(dialogOpen(), 'Đang khôi phục thì hộp ở lại');
  ok(btnByText($('ui-dialog'), 'Thôi').disabled);
  // Rời màn rồi quay lại: chưa cho khôi phục lần nữa
  vm.runInContext('_uiCloseAllLayers(false)', vmCtx);
  await openTools();
  ok(rows()[0].querySelector('button').disabled);
  d.resolve({ safety_backup_name: 'novelapp_truoc.zip' });
  await settle();
  ok($('ui-dialog').textContent.includes('Đã khôi phục bản ngày'));
  ok($('ui-dialog').textContent.includes('novelapp_truoc.zip'));
  eq(reloads, 0);
  btnByText($('ui-dialog'), 'Tải lại ứng dụng').click();
  await settle();
  eq(reloads, 1);
  eq(loc.hash, '#/shelf');
  eq(sent(key).length, 1);
""",
    "khoi_phuc_loi_dung_lai_duoc": r"""
  await openTools();
  const key = `POST /api/backups/${backups[0].backup_name}/restore`;
  routes[key] = () => { throw makeApiErr(404, '', 'mất'); };
  rows()[0].querySelector('button').click();
  btnByText($('ui-dialog'), 'Khôi phục bản này').click();
  await settle();
  ok(!btnByText($('ui-dialog'), 'Khôi phục bản này').disabled);
  ok(!btnByText($('ui-dialog'), 'Thôi').disabled);
  backups = backups.slice(1);
  btnByText($('ui-dialog'), 'Tải lại').click();
  await settle();
  ok(!dialogOpen(), 'Tải lại danh sách thì hộp đóng');
  ok(btnByText(appRoot, 'Xem thêm 1 bản cũ hơn'));
""",
    "nut_i_ngoai_label": r"""
  await openTools();
  eq(appRoot.querySelectorAll('.i-btn').length, 3);
  for (const label of appRoot.querySelectorAll('label')) {
    ok(!label.querySelector('button'));
    ok($(label.getAttribute('for')), 'Tên ô gắn đúng ô');
  }
""",
}


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    return _build_fixture(tmp_path_factory.mktemp("du_lieu"))


@pytest.mark.parametrize("name", sorted(_CASES))
def test_tools_8c11(name: str, data: dict[str, Any], tmp_path: Path) -> None:
    _run_case(_HELPERS + _CASES[name], data, tmp_path)
