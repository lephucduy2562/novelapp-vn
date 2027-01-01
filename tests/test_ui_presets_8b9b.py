"""Kiểm thử X2 (GD8b-NV09b): ba trang Sẵn sàng, Bộ luật máy, Danh sách tránh và khung Thiết lập."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app import main as app_main
from app import storage
from app import world
from tests.test_settings_8b9a import _base_config_toml
from test_ui_settings_8b9a import _NODE_HARNESS, _build_fixture, _run_node
from test_ui_settings_8b9a_fix import _HELPERS, _PRELUDE

_OLD_FILES = "'web/js/settings.js', 'web/js/presets.js', 'web/js/tools.js'"
assert _OLD_FILES in _NODE_HARNESS

_PAGE_PRELUDE = _PRELUDE.replace(
    _OLD_FILES,
    "'web/js/world.js', 'web/js/character_presence.js', 'web/js/writing_runs.js', "
    "'web/js/settings.js', 'web/js/presets.js', 'web/js/presets_checks.js', 'web/js/tools.js'",
)

_PAGE_HELPERS = r"""
ctxObj.showToast = (msg, opts) => { toasts.push({ msg, isErr: opts === true, opts }); };
const lastToast = () => toasts.at(-1);
const scopeTitle = () => appRoot.querySelector('.page-title').textContent;
const scopeBtn = (label) => btnByText(appRoot.querySelector('.tl-bar-acts'), label);
const tabNames = () => appRoot.querySelectorAll('.tab').map((t) => t.textContent).join('|');
const nextText = () => appRoot.querySelector('.next-text').textContent;
const rules = DATA.styleRules.rules;
// Luật nằm trong nhóm gập sẵn: chưa thấy thì mở hết các nhóm rồi tìm lại.
const openGroups = () => appRoot.querySelectorAll('.rule-group').forEach((g) => { if (!g.classList.contains('is-open')) g.querySelector('.srow-h').click(); });
const findRule = (title) => appRoot.querySelectorAll('.rule').find((r) => r.querySelector('.rule-t').textContent === title);
const ruleRow = (title) => findRule(title) || (openGroups(), findRule(title));
const levelBtn = (label) => btnByText(appRoot.querySelector('.filters'), label);
const levelCounts = () => appRoot.querySelector('.filter').querySelectorAll('small').map((s) => s.textContent).join();
const ruleSwitch = (title) => ruleRow(title).querySelector('.ui-switch');
const titleOf = (id) => rules.find((r) => r.id === id).title;
const book = `/api/books/${DATA.book.id}`;
const pairsUrl = `${book}/style_avoid_pairs`;
// Bản tự ghi của danh sách tránh, để thêm, sửa, bỏ có kết quả như máy chủ.
let pairs = copy(DATA.pairs);
routes['GET /api/style_rules'] = () => copy(DATA.styleRules);
routes[`GET ${pairsUrl}`] = () => copy(pairs);
let ready = copy(DATA.ready);
routes[`GET ${book}/readiness`] = () => copy(ready);
routes['PUT /api/presets'] = (b) => echoPreset(b.config_json);
const readyRow = (name) => appRoot.querySelectorAll('.rd-row').find((r) => r.querySelector('.rd-name').textContent === name);
// Chữ của một dòng kèm lời "App xét thế nào" ở nút i cuối dòng.
const readyText = (name) => { readyRow(name).querySelector('.i-btn').click(); return readyRow(name).textContent + ' ' + $('ui-pop-b').textContent; };
"""


def _get_readiness(client: TestClient, book_id: int) -> dict[str, Any]:
    res = client.get(f"/api/books/{book_id}/readiness")
    assert res.status_code == 200
    return res.json()


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """JSON thật của máy chủ thử, gồm trang Sẵn sàng ở nhiều tình huống."""
    base = _build_fixture(tmp_path_factory.mktemp("settings"))
    folder = tmp_path_factory.mktemp("pages")
    db_path, cfg_path = folder / "x.db", folder / "config.toml"
    cfg_path.write_text(
        _base_config_toml().replace("max_output_tokens = 8192", "max_output_tokens = 40000"),
        encoding="utf-8",
    )
    client = TestClient(app_main.create_app(database_path=db_path, config_path=cfg_path))
    client.post("/api/auth/setup", json={"password": "mat-khau-thu-123"})
    book_id = client.post("/api/books", json={"title": "Sông Cái mùa cạn"}).json()["id"]
    assert book_id == base["book"]["id"]

    conn = storage.open_database(db_path)
    world.update_setting_profile(
        conn,
        book_id,
        {
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
            "story_elements": ["system"],
        },
    )
    lan = world.create_character(conn, book_id, {"name": "Lan", "tier": "main"})["id"]
    minh = world.create_character(
        conn, book_id, {"name": "Minh", "tier": "main", "core_json": {"identity": "Lái đò."}}
    )["id"]
    world.create_address_term(
        conn,
        book_id,
        {
            "speaker_character_id": minh,
            "listener_character_id": lan,
            "self_term": "tôi",
            "listener_term": "cô",
        },
    )
    chapter_id = storage.create_chapter(conn, book_id, "Một")["id"]
    for avoid, prefer, note in (("khẽ cười", "cười", "Chương 4"), ("bất <b>giác</b>", "", "")):
        storage.create_style_avoid_pair(
            conn, book_id, {"avoid_text": avoid, "prefer_text": prefer, "note": note}
        )
    base["pairs"] = storage.list_style_avoid_pairs(conn, book_id)
    base["styleRules"] = client.get("/api/style_rules").json()
    base["ready"] = _get_readiness(client, book_id)

    writing_run_id = conn.execute(
        "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
        "VALUES (?, '', 'awaiting_outline_approval', NULL, '', '2026-12-23T00:00:00+07:00')",
        (chapter_id,),
    ).lastrowid
    conn.commit()
    base["readyWait"] = _get_readiness(client, book_id)
    for key, status, failed in (
        ("readyRunning", "drafting", None),
        ("readyError", "error", "refining"),
    ):
        conn.execute(
            "UPDATE writing_run SET status = ?, failed_status = ? WHERE id = ?",
            (status, failed, writing_run_id),
        )
        conn.commit()
        base[key] = _get_readiness(client, book_id)
    conn.execute("DELETE FROM writing_run")
    first = storage.save_chapter_content(conn, chapter_id, "Lan mở cửa.")
    conn.execute(
        "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
        (first["id"], chapter_id),
    )
    conn.commit()
    storage.save_chapter_content(conn, chapter_id, "Lan đóng cửa.")
    base["readyResave"] = _get_readiness(client, book_id)
    cfg_path.unlink()
    base["readyNoAi"] = _get_readiness(client, book_id)
    conn.close()
    return base


def _run_page_case(body: str, data: dict[str, Any], tmp_path: Path) -> None:
    script = (
        _PAGE_PRELUDE
        + _HELPERS.replace("strictEqual(a, b, m)", "strictEqual(a, b, m || `${a} !== ${b}`)")
        + _PAGE_HELPERS
        + "(async () => {\n"
        + body
        + "\nranToEnd = true;\n})().catch((err) => { console.error(err); process.exit(1); });\n"
    )
    _run_node(script, data, tmp_path)


_CASES: dict[str, str] = {
    # ------------------------------------------------------------ Khung
    "tabs_and_scope": r"""
  await freshPresets('ready');
  eq(tabNames(), 'Sẵn sàng|Cách viết|Vai AI|Bộ luật máy|Danh sách tránh');
  ok(!appRoot.textContent.includes('Đã lưu lúc'), 'Chưa lưu lần nào thì không ghi "đã lưu"');
  eq(scopeTitle(), 'Thiết lập của sách');
  scopeBtn('Thiết lập chung').click(); await settle();
  eq(loc.hash, '#/presets/style');
  await openTab('style');
  eq(tabNames(), 'Cách viết|Vai AI|Bộ luật máy');
  // Đường dẫn chỉ của sách mà đang ở Thiết lập chung thì sang Cách viết
  ctxObj.window.history.replaceState = (_s, _t, h) => { loc.hash = h; };
  for (const t of ['ready', 'avoid']) {
    await openTab(t);
    eq(loc.hash, '#/presets/style');
    ok($('tl-len'));
  }
  // Không có sách
  currentBookId = null;
  vm.runInContext('_presetsResetSessionState(); _setRailMode("global");', vmCtx);
  await openTab('avoid');
  eq(loc.hash, '#/presets/style');
""",
    "route_home_and_guard": r"""
  const replaced = [];
  ctxObj.window.history = { replaceState: (_s, _t, h) => { replaced.push(h); loc.hash = h; } };
  for (const [mode, want] of [['book', 'ready'], ['global', 'style']]) {
    vm.runInContext(`_presetsResetSessionState(); _setRailMode('${mode}')`, vmCtx);
    await ctxObj._renderMatchedRoute(appRoot, '#/presets');
    eq(replaced.at(-1), '#/presets/' + want);
  }
  vm.runInContext('_setRailMode("book")', vmCtx);
  for (const t of ['ready', 'style', 'roles', 'rules', 'avoid']) {
    ok(ctxObj._isKnownRoute('#/presets/' + t));
    await ctxObj._renderMatchedRoute(appRoot, '#/presets/' + t);
    eq(appRoot.querySelector('.tab[aria-selected="true"]').textContent, tabNames().split('|')[['ready', 'style', 'roles', 'rules', 'avoid'].indexOf(t)]);
  }
  ok(!ctxObj._isKnownRoute('#/presets/khac'));
  await freshPresets('rules');
  ruleSwitch(rules[0].title).click();
  for (const t of ['ready', 'style', 'roles', 'avoid']) eq(await guard()('#/presets/' + t), true);
  const leaving = guard()('#/shelf'); await flush();
  btnByText(activeConfirm(), 'Ở lại').click();
  eq(await leaving, false);
  // Đổi trang con vẫn còn thay đổi và thanh lưu
  for (const t of ['ready', 'style', 'roles', 'avoid', 'rules']) {
    await openTab(t); await settle();
    ok(appRoot.querySelector('.savebar'), t);
  }
""",
    "rail_switch_changes_scope": r"""
  await freshPresets('rules');
  vm.runInContext('_setRailMode("global")', vmCtx);
  await openTab('style');
  eq(scopeTitle(), 'Thiết lập chung');
  vm.runInContext('_setRailMode("book")', vmCtx);
  await openTab('ready');
  eq(scopeTitle(), 'Thiết lập của sách');
  ok(tabNames().startsWith('Sẵn sàng'));
  eq(vm.runInContext('_currentRailMode', vmCtx), 'book', 'Thanh bên và trang phải cùng một phạm vi');
""",
    "load_failed_then_reload": r"""
  for (const key of ['GET /api/auth/status', 'GET /api/presets', 'GET /api/books']) {
    routes[key] = () => { throw makeApiErr(500, 'er_unknown', 'x'); };
    await freshPresets('style');
    ok(appRoot.textContent.includes('Chưa tải được Thiết lập.'), key);
    ok(!appRoot.querySelector('.skel'));
    delete routes[key];
    btnByText(appRoot, 'Tải lại').click(); await settle(); await settle();
    ok($('tl-len'), key);
  }
""",
    "role_model_from_config_file": r"""
  routes['GET /api/providers'] = () => ({ ...copy(DATA.providers), default_role_models: { outline: 'gemini-2.5-pro', draft: 'unused-<b>x</b>' } });
  await freshPresets('roles');
  // Model đang dùng nằm ngay trong ô chọn của dòng
  const chip = (r) => { const sel = $('m-' + r); return sel.value || sel.children[0].textContent.replace('Theo Thiết lập chung: ', ''); };
  eq(chip('outline'), 'gemini-2.5-pro', 'Model của file cấu hình');
  eq($('m-outline').children[0].textContent, 'Theo Thiết lập chung: gemini-2.5-pro');
  eq(chip('draft'), 'gemini-2.5-pro', 'Sách đặt riêng thì thắng file cấu hình');
  eq(chip('refine'), 'gemini-2.5-flash');
  vm.runInContext('_setRailMode("global")', vmCtx);
  await openTab('roles');
  eq($('m-outline').children[0].textContent, 'gemini-2.5-pro (mặc định)');
""",
    "frame_unsaved_changes_and_errors": r"""
  await freshPresets('rules');
  ruleSwitch(rules[0].title).click();
  // Còn thay đổi chưa lưu thì bấm thanh bên không đổi phạm vi, và trang Sẵn sàng vẫn có thanh Lưu
  vm.runInContext('_setRailMode("global")', vmCtx);
  await openTab('ready'); await settle();
  eq(scopeTitle(), 'Thiết lập của sách');
  ok(appRoot.querySelector('.savebar').textContent.includes('1 thay đổi chưa lưu.'));
  // Thiết lập của riêng sách tải lỗi
  routes['GET /api/presets'] = (_b, url) => { if (url.includes('?')) throw makeApiErr(500, 'er_unknown', 'x'); return copy(DATA.globalPreset); };
  await freshPresets('style');
  ok(appRoot.textContent.includes('Chưa tải được Thiết lập.'));
  delete routes['GET /api/presets'];
""",
    # ------------------------------------------------------------ Sẵn sàng
    "ready_rows_and_buttons": r"""
  await freshPresets('ready'); await settle();
  const names = appRoot.querySelectorAll('.rd-name').map((x) => x.textContent);
  const status = appRoot.querySelectorAll('.rd-row').map((x) => x.children[1].textContent);
  eq(status.join(), [...status].sort((a, b) => ['Còn thiếu', 'Chờ bạn', 'Nên làm sớm', 'Đủ'].indexOf(a) - ['Còn thiếu', 'Chờ bạn', 'Nên làm sớm', 'Đủ'].indexOf(b)).join());
  ok(readyRow('Hồ sơ bối cảnh').textContent.includes('Việt Nam, thời nay, như đời thật, hệ thống; ngôi thứ ba, theo một nhân vật.'));
  ok(readyRow('Xưng hô').textContent.includes('Minh đã có cách gọi Lan, mà Lan gọi Minh thế nào thì chưa có.'));
  ok(readyRow('Nhân vật chính').textContent.includes('Lan là nhân vật chính mà Thông tin cơ bản còn trống.'));
  ok(nextText().startsWith('Sách đủ điều kiện để viết chương 1. Nên làm trước: Lan là'));
  const scan = ctxObj._uiScanDisplayText(appRoot);
  ok(scan.ok, JSON.stringify(scan.issues));
  ok(!/\{|undefined|null|NaN/.test(appRoot.textContent), appRoot.textContent);
  const lanId = ready.conditions.find((c) => c.condition === 'main_characters').params.character_id;
  for (const [name, hash] of [
    ['Kết nối AI', '#/settings'], ['Model cho các vai', '#/presets/roles'], ['Hồ sơ bối cảnh', '#/world/setting_profile'],
    ['Nhân vật chính', `#/world/characters/${lanId}/profile`], ['Kế hoạch hồi 1', '#/world/plot_units'],
    ['Vai trong hồi 1', '#/world/characters/acts'], ['Xưng hô', '#/world/characters/address'], ['Cách viết', '#/presets/style'],
  ]) {
    loc.hash = '';
    readyRow(name).querySelector('.rd-go').click();
    eq(loc.hash, hash, name);
    ok(ctxObj._isKnownRoute(hash), hash);
  }
  eq(names.length, 8);
""",
    "ready_next_step_rules": r"""
  const show = async (key) => { ready = copy(DATA[key]); await freshPresets('ready'); await settle(); return appRoot.querySelector('.next').dataset.ruleId; };
  eq(await show('readyNoAi'), 'no_ai');
  eq(appRoot.querySelectorAll('.rd-name')[0].textContent, 'Kết nối AI', 'Dòng còn thiếu đứng đầu');
  ok(!readyRow('Model cho các vai'));
  btnByText(appRoot.querySelector('.next'), 'Kết nối AI').click(); eq(loc.hash, '#/settings');
  eq(await show('readyWait'), 'outline_waiting');
  ok(readyRow('Dàn ý chương 1').textContent.includes('Chờ bạn'));
  const ch = DATA.readyWait.active_run.chapter_id;
  btnByText(appRoot.querySelector('.next'), 'Duyệt dàn ý chương 1').click(); eq(loc.hash, `#/chapters/${ch}/edit`);
  eq(await show('readyRunning'), 'running');
  ok(nextText().includes('AI đang làm bước Viết chương của chương 1.'), nextText());
  ok(!readyRow('Lượt viết chương 1'));
  eq(await show('readyResave'), 'resave');
  ok(readyText('Biên niên chương 1').includes('Viết chương 2 lúc này'));
  btnByText(appRoot.querySelector('.next'), 'Mở chương 1').click(); eq(loc.hash, `#/chapters/${ch}/edit`);
  // Lỗi: chạy tiếp một lần rồi sang trang viết; hỏng thì xét lại
  eq(await show('readyError'), 'run_error');
  ok(readyRow('Lượt viết chương 1').textContent.includes('dừng ở bước Sửa văn'));
  const run = DATA.readyError.active_run;
  const d = defer(); const key = `POST /api/writing_runs/${run.id}/resume`;
  routes[key] = () => d.promise;
  loc.hash = '#/presets/ready';
  const btn = btnByText(appRoot.querySelector('.next'), 'Chạy tiếp');
  btn.click(); btn.click();
  eq(sent(key).length, 1);
  d.resolve({}); await settle();
  eq(loc.hash, `#/chapters/${ch}/edit`);
  await show('readyError');
  routes[key] = () => { throw makeApiErr(500, 'er_unknown', 'x'); };
  const before = sent(`GET ${book}/readiness`).length;
  btnByText(appRoot.querySelector('.next'), 'Chạy tiếp').click(); await settle();
  eq(sent(`GET ${book}/readiness`).length, before + 1);
  eq(btnByText(appRoot.querySelector('.next'), 'Chạy tiếp').disabled, false);
""",
    "ready_low_output_cap": r"""
  const low = (code) => ({ condition: 'role_models', status: 'soon', code, params: { role: 'refine', model: 'model-a', k: 16000, min: 32000 } });
  for (const [code, button, where] of [
    ['ready_models_low_out', 'Mở Cài đặt', '#/settings'],
    ['ready_models_low_out_role', 'Mở Vai AI', '#/presets/roles'],
  ]) {
    ready.conditions = [low(code)];
    loc.hash = '#/presets/ready';
    await freshPresets('ready'); await settle();
    const row = readyRow('Model cho các vai');
    ok(row.textContent.includes('Sửa văn') && row.textContent.includes('16.000') && row.textContent.includes('32.000'));
    eq(row.querySelector('.rd-act').textContent, button);
    row.querySelector('.rd-go').click(); await settle();
    eq(loc.hash, where);
  }
""",
    "ready_write_and_gone_model": r"""
  ready.conditions = ready.conditions.filter((c) => c.status === 'ok');
  const opened = [];
  await freshPresets('ready'); await settle();
  ctxObj._openStartWritingRunDialog = (o) => opened.push(o);
  btnByText(appRoot.querySelector('.next'), 'Viết chương 1').click();
  eq(opened.length, 1);
  eq(opened[0].bookId, DATA.book.id); eq(opened[0].chapterNumber, 1); eq(opened[0].chapterId, ready.next_chapter_id);
  ready.conditions.push({ condition: 'role_models', status: 'soon', code: 'ready_models_gone', params: { role: 'refine', model: 'model-cu' } });
  await openTab('ready'); await settle();
  btnByText(appRoot.querySelector('.next'), 'Mở vai Sửa văn').click();
  eq(loc.hash, '#/presets/roles');
  await openTab('roles');
  ok(roleRow('refine').classList.contains('is-open'));
  eq(doc.activeElement, $('m-refine'));
""",
    "ready_row_details": r"""
  const cond = (name) => ready.conditions.find((c) => c.condition === name);
  Object.assign(cond('address_terms').params, { more: 2 });
  cond('role_models').params.own = 0;
  Object.assign(cond('act_plan'), { status: 'ok', code: 'ready_act_past_stages', params: { act: 1, next: 4, k: 2, last: 3 } });
  await freshPresets('ready'); await settle();
  ok(readyRow('Xưng hô').textContent.includes('Còn 2 cặp nữa cũng thiếu một chiều.'));
  ok(readyRow('Model cho các vai').textContent.includes('sách không đặt riêng vai nào'));
  ok(readyText('Kế hoạch hồi 1').includes('Các chặng đã ghi chỉ tới chương 3, nên chương 4 chưa thuộc chặng nào.'));
  cond('role_models').params.own = 2;
  Object.assign(cond('address_terms').params, { more: 0 });
  await openTab('ready'); await settle();
  ok(readyRow('Model cho các vai').textContent.includes('2 vai đặt riêng cho sách này'));
  ok(!readyRow('Xưng hô').textContent.includes('cặp nữa'));
  // Vai mà lượt viết không dùng
  Object.assign(cond('role_models'), { status: 'soon', code: 'ready_models_gone_unused', params: { role: 'card_suggest', model: 'model-cu' } });
  await openTab('ready'); await settle();
  const row = readyRow('Model cho các vai'), text = readyText('Model cho các vai');
  ok(text.includes('khi bạn gọi vai Thiết kế nhân vật thì sẽ báo lỗi'));
  ok(!text.includes('dừng vì lỗi'));
  eq(row.querySelector('.rd-act').textContent, 'Mở vai Thiết kế nhân vật');
  row.querySelector('.rd-go').click(); eq(loc.hash, '#/presets/roles');
""",
    "ready_resume_after_leaving": r"""
  ready = copy(DATA.readyError);
  await freshPresets('ready'); await settle();
  const d = defer(); routes[`POST /api/writing_runs/${ready.active_run.id}/resume`] = () => d.promise;
  btnByText(appRoot.querySelector('.next'), 'Chạy tiếp').click();
  await openTab('style');
  d.resolve({}); await settle();
  eq(loc.hash, '#/presets/style', 'Đã sang trang khác thì không bị kéo sang trang viết');
""",
    "ready_reload_and_stale": r"""
  routes[`GET ${book}/readiness`] = () => { throw makeApiErr(500, 'er_unknown', 'x'); };
  await freshPresets('ready'); await settle();
  ok(appRoot.textContent.includes('Chưa xét được sách đã sẵn sàng chưa.'));
  const slow = defer();
  routes[`GET ${book}/readiness`] = () => slow.promise;
  btnByText(appRoot, 'Tải lại').click(); await settle();
  ok(appRoot.querySelector('.skel'));
  // Rời trang trước khi tải xong: không vẽ đè lên trang sau
  await openTab('style');
  slow.resolve(copy(ready)); await settle();
  ok($('tl-len')); ok(!appRoot.querySelector('.rd-cols'));
  // Lưu xong ở trang này thì xét lại
  type($('tl-style'), 'mới');
  routes[`GET ${book}/readiness`] = () => copy(ready);
  await openTab('ready'); await settle();
  const before = sent(`GET ${book}/readiness`).length;
  barBtn('Lưu').click(); await settle();
  eq(sent(`GET ${book}/readiness`).length, before + 1);
""",
    # ------------------------------------------------------------ Bộ luật máy
    "rules_switch_save_and_message": r"""
  await freshPresets('rules');
  eq(levelCounts(), '85,32,53,0'); openGroups();
  // Câu ví dụ của luật "Lọt ký hiệu kỹ thuật" cố ý có mã trong văn; ngoài hai ô ví dụ thì không được có mã.
  const issues = ctxObj._uiScanDisplayText(appRoot).issues.filter((i) => !i.location.includes('div.ex'));
  eq(issues.length, 0, JSON.stringify(issues));
  const rule = rules[0];
  const sw = ruleSwitch(rule.title);
  sw.focus(); sw.click();
  eq(doc.activeElement, sw); eq(ruleSwitch(rule.title), sw, 'Gạt không dựng lại dòng');
  eq(sent('PUT /api/presets').length, 0, 'Bấm Lưu mới lưu');
  ok(ruleRow(rule.title).classList.contains('off'));
  eq(levelCounts(), '85,32,53,1');
  ok(ruleRow(rule.title).textContent.includes('Riêng cho sách này'));
  barBtn('Lưu').click(); await settle();
  eq(sent('PUT /api/presets')[0].body.config_json.rule_switches[rule.id], false);
  ok(lastToast().msg.startsWith(`Đã tắt luật "${rule.title}".`));
  ruleSwitch(rule.title).click();
  barBtn('Lưu').click(); await settle();
  ok(!('rule_switches' in sent('PUT /api/presets')[1].body.config_json), 'Về đúng giá trị chung thì thôi đặt riêng');
  ok(lastToast().msg.startsWith(`Đã bật lại luật "${rule.title}".`));
  // Đổi hai luật thì báo chung
  ruleSwitch(rules[0].title).click(); ruleSwitch(rules[1].title).click();
  barBtn('Lưu').click(); await settle();
  eq(lastToast().msg, 'Đã lưu Thiết lập của sách.');
  // Nút trả về Thiết lập chung
  btnByText(ruleRow(rules[0].title).querySelector('.scope'), 'Theo Thiết lập chung').click();
  eq(ruleSwitch(rules[0].title).getAttribute('aria-checked'), 'true');
  ok(!ruleRow(rules[0].title).classList.contains('off'));
""",
    "rules_narrator_switch": r"""
  await freshPresets('rules');
  const key = $('lu-ngke');
  key.click();
  type($('lu-q'), 'người kể nhắc');
  eq(ruleRow(titleOf('NGKE_005')).querySelector('.rule-sw').textContent, 'Tắt, đặt ở ô trên');
  ok(!ruleRow(titleOf('NGKE_005')).querySelector('.rule-sw').querySelector('button'));
  barBtn('Lưu').click(); await settle();
  ok(lastToast().msg.startsWith('Đã tắt luật người kể nhắc tới chính câu chuyện cho sách này.'));
  eq(Object.keys(sent('PUT /api/presets')[0].body.config_json.rule_switches).join(), 'NGKE_005');
""",
    "rules_book_follows_global_per_rule": r"""
  const [a, b] = rules;
  routes['GET /api/presets'] = (_b, url) => {
    if (!url.includes('?')) return { ...copy(DATA.globalPreset), effective_preset: { ...copy(DATA.globalPreset.effective_preset), rule_switches: { [a.id]: false, [b.id]: false } } };
    if (!url.endsWith('=' + DATA.book.id)) return copy(DATA.book2Preset);
    return { ...copy(DATA.bookPreset), config_json: { rule_switches: { [b.id]: true } } };
  };
  await freshPresets('rules');
  eq(ruleSwitch(a.title).getAttribute('aria-checked'), 'false');
  eq(ruleSwitch(b.title).getAttribute('aria-checked'), 'true');
  eq(ruleRow(a.title).querySelector('.scope').textContent, 'Theo Thiết lập chung');
  ok(ruleRow(b.title).querySelector('.scope').textContent.startsWith('Riêng cho sách này'));
  ruleSwitch(a.title).click();
  barBtn('Lưu').click(); await settle();
  assert.deepStrictEqual(copy(sent('PUT /api/presets')[0].body.config_json), { rule_switches: { [b.id]: true, [a.id]: true } });
""",
    "rules_back_to_global_message": r"""
  const [a] = rules;
  routes['GET /api/presets'] = (_b, url) =>
    url.includes('?') ? { ...copy(DATA.bookPreset), config_json: { rule_switches: { [a.id]: true } } } : copy(DATA.globalPreset);
  await freshPresets('rules');
  // Trả luật về Thiết lập chung mà luật vẫn bật như cũ thì báo chung
  btnByText(ruleRow(a.title).querySelector('.scope'), 'Theo Thiết lập chung').click();
  barBtn('Lưu').click(); await settle();
  eq(lastToast().msg, 'Đã lưu Thiết lập của sách.');
""",
    "rules_search_filter_and_more": r"""
  await freshPresets('rules');
  eq(appRoot.querySelectorAll('.rule').length, 0, 'Nhóm gập sẵn');
  openGroups();
  eq(appRoot.querySelectorAll('.rule').length, 85);
  const q = $('lu-q');
  const opened = ruleRow(titleOf('DUOI_CAU'));
  opened.querySelector('.srow-h').click(); ok(opened.classList.contains('is-open'));
  type(q, 'DUOI CAU');
  ok(ruleRow(titleOf('DUOI_CAU')).classList.contains('is-open'), 'Dòng đang mở vẫn mở khi lọc');
  eq($('lu-q'), q); eq(doc.activeElement, q);
  ok(ruleRow(titleOf('DUOI_CAU')), 'Tìm không phân biệt dấu, hoa thường, chữ đ');
  type(q, 'không có luật nào thế này');
  ok(appRoot.textContent.includes('Không có luật nào khớp bộ lọc.'));
  btnByText(appRoot, 'Bỏ lọc').click();
  eq(q.value, ''); eq(appRoot.querySelectorAll('.rule').length, 85); eq(doc.activeElement, q);
  pick($('lu-g'), 'broken');
  eq(appRoot.querySelectorAll('.rule').length, 6);
  levelBtn('Nên xem').click();
  eq(appRoot.querySelectorAll('.rule').length, 1);
  pick($('lu-g'), '');
  levelBtn('Đang tắt').click();
  eq(appRoot.querySelectorAll('.rule').length, 0);
  btnByText(appRoot, 'Bỏ lọc').click();
  ruleSwitch(rules[0].title).click(); ruleSwitch(rules[1].title).click();
  levelBtn('Đang tắt').click();
  eq(appRoot.querySelectorAll('.rule').length, 2);
  ruleSwitch(rules[0].title).click();
  eq(appRoot.querySelectorAll('.rule').length, 2, 'Dòng vừa gạt không biến mất dưới tay');
  // Lưu xong hay đổi trang con: bộ lọc còn nguyên
  barBtn('Lưu').click(); await settle();
  eq(appRoot.querySelectorAll('.rule').length, 2);
  await openTab('style'); await openTab('rules');
  eq(appRoot.querySelectorAll('.rule').length, 1);
  eq(levelBtn('Đang tắt').getAttribute('aria-pressed'), 'true');
""",
    "rules_test_pasted_text": r"""
  const url = 'POST /api/style_rules/check';
  await freshPresets('rules');
  const run = () => btnByText(appRoot.querySelector('.acts'), 'Kiểm tra');
  run().click(); await settle();
  eq(sent(url).length, 0); eq(lastToast().msg, 'Dán một đoạn vào ô trước đã.');
  ruleSwitch(rules[0].title).click();
  type($('lu-text'), 'Một <b>đoạn</b>.');
  const hit = (i) => ({ rule_id: 'NGKE_005', severity: 'block', before_text: `${i} `, matched_text: '<b>đoạn</b>', after_text: ' x' });
  const d = defer(); routes[url] = () => d.promise;
  run().click(); btnByText(appRoot, 'Đang kiểm tra').click();
  eq(sent(url).length, 1);
  assert.deepStrictEqual(copy(sent(url)[0].body), { text: 'Một <b>đoạn</b>.', book_id: DATA.book.id, rule_switches: { [rules[0].id]: false } });
  // Đổi trang con trong lúc kiểm tra, quay lại vẫn có kết quả
  await openTab('style'); await openTab('rules');
  d.resolve({ findings: [1, 2, 3, 4, 5].map(hit) }); await settle();
  const li = appRoot.querySelector('.tres').children;
  eq(li.length, 1); eq(li[0].querySelectorAll('mark').length, 3);
  ok(li[0].textContent.includes('và 2 chỗ nữa')); ok(li[0].textContent.includes(titleOf('NGKE_005')));
  eq(li[0].querySelector('mark').textContent, '<b>đoạn</b>');
  ok(!appRoot.textContent.includes('đã đổi sau lần kiểm tra'));
  type($('lu-text'), 'Một <b>đoạn</b>. Thêm');
  ok(appRoot.textContent.includes('Đoạn chữ hoặc bộ luật đã đổi sau lần kiểm tra này.'));
  type($('lu-text'), 'Một <b>đoạn</b>.');
  ok(!appRoot.textContent.includes('đã đổi sau lần kiểm tra'));
  ruleSwitch(rules[1].title).click();
  ok(appRoot.textContent.includes('đã đổi sau lần kiểm tra'));
  routes[url] = () => ({ findings: [] });
  run().click(); await settle();
  ok(appRoot.textContent.includes('Máy không bắt chỗ nào trong đoạn này'));
  routes[url] = () => { const e = makeApiErr(400, 'lu_test_long', 'x'); e.resolved = { code: 'lu_test_long', title: ctxObj._uiGetMessage('lu_test_long').title }; throw e; };
  run().click(); await settle();
  ok(appRoot.textContent.includes('Đoạn này dài quá 20.000 ký tự.'));
  eq($('lu-text').value, 'Một <b>đoạn</b>.'); eq(run().disabled, false);
  type($('lu-text'), 'Ngắn hơn.');
  ok(!appRoot.textContent.includes('Đoạn này dài quá'), 'Sửa đoạn rồi thì câu báo cũ mất');
  ok(!appRoot.textContent.includes('Máy không bắt chỗ nào'), 'Kết quả trước lúc lỗi không hiện lại');
  run().click(); await settle(); ok(appRoot.textContent.includes('Đoạn này dài quá'));
  // Bối cảnh truyện làm luật nhẹ đi: mức hiện theo lần bắt, không theo mức gốc
  routes[url] = () => ({ findings: [{ ...hit(1), severity: 'observe' }] });
  run().click(); await settle();
  ok(!appRoot.textContent.includes('Đoạn này dài quá'));
  ok(appRoot.querySelector('.tres').querySelector('.lvl').classList.contains('observe'));
""",
    "rules_global_scope_conflict_and_load_error": r"""
  routes['GET /api/style_rules'] = () => { throw makeApiErr(500, 'er_unknown', 'x'); };
  await freshPresets('rules');
  ok(appRoot.textContent.includes('Chưa tải được bộ luật máy.'));
  routes['GET /api/style_rules'] = () => copy(DATA.styleRules);
  btnByText(appRoot, 'Tải lại').click(); await settle();
  openGroups(); eq(appRoot.querySelectorAll('.rule').length, 85);
  const [a, b] = rules;
  ruleSwitch(a.title).click();
  const server = { ...copy(DATA.bookPreset.config_json), rule_switches: { [a.id]: true, [b.id]: false } };
  routes['PUT /api/presets'] = () => { const e = makeApiErr(409, 'set_conflict', 'x', { time: '10:00' }); e.data.config_json = server; throw e; };
  barBtn('Lưu').click(); await settle();
  const cells = appRoot.querySelector('.conf').querySelectorAll('tr').slice(1).map((tr) => tr.children.slice(0, 3).map((td) => td.textContent).join('|'));
  ok(cells.includes(`${a.title}|Tắt|Bật`), cells.join('\n'));
  ok(cells.includes(`${b.title}|Không đổi|Tắt`));
  ok(!appRoot.querySelector('.conf').textContent.includes(a.id));
  routes['PUT /api/presets'] = (x) => echoPreset(x.config_json);
  btnByText(appRoot, 'Bỏ của tôi, dùng bản kia').click(); await settle();
  // Thiết lập chung: không có nhãn phạm vi, câu báo không nói "cho sách này"
  vm.runInContext('_presetsResetSessionState(); _setRailMode("global");', vmCtx);
  await openTab('rules');
  ok(!appRoot.querySelector('.scope')); ok(appRoot.textContent.includes('đang tắt ở mọi sách'));
  eq(ctxObj._formatPresetConflictValue('rule_switches', undefined, false), 'Bật');
  type($('lu-text'), 'Đoạn thử.');
  routes['POST /api/style_rules/check'] = () => ({ findings: [] });
  btnByText(appRoot, 'Kiểm tra đoạn này').click(); await settle();
  eq(sent('POST /api/style_rules/check')[0].body.book_id, null);
  ruleSwitch(a.title).click(); eq(ruleRow(a.title).querySelector('.tag').hidden, true);
  ruleSwitch(a.title).click();
  $('lu-ngke').click();
  barBtn('Lưu').click(); await settle();
  ok(lastToast().msg.startsWith('Đã tắt luật "Người kể nhắc tới chính câu chuyện".'), lastToast().msg);
""",
    # ------------------------------------------------------------ Danh sách tránh
    "avoid_add_merge_edit": r"""
  await freshPresets('avoid'); await settle();
  const cells = () => appRoot.querySelector('tbody').querySelectorAll('tr').map((tr) => tr.children.slice(0, 3).map((td) => td.textContent).join('|'));
  eq(cells().join('\n'), 'khẽ cười|cười|Chương 4\nbất <b>giác</b>|Để AI tự chọn|');
  const scan = ctxObj._uiScanDisplayText(appRoot);
  ok(scan.ok, JSON.stringify(scan.issues));
  const submit = () => appRoot.querySelector('.add-pair').dispatchEvent({ type: 'submit' });
  submit(); await settle();
  eq(sent(`POST ${pairsUrl}`).length, 0); eq(doc.activeElement, $('av-a'));
  type($('av-a'), 'thoáng qua'); type($('av-b'), 'lướt qua');
  const d = defer(); routes[`POST ${pairsUrl}`] = () => d.promise;
  submit(); submit();
  type($('av-n'), 'gõ thêm lúc đang gửi');
  eq(sent(`POST ${pairsUrl}`).length, 1);
  d.resolve({ id: 99, avoid_text: 'thoáng qua', prefer_text: 'lướt qua', note: '' }); await settle();
  eq(cells().length, 3); eq($('av-a').value, ''); eq($('av-n').value, 'gõ thêm lúc đang gửi');
  eq(lastToast().msg, 'Đã thêm "thoáng qua" vào danh sách tránh.');
  // Trùng chữ đã có thì ghi vào dòng cũ
  type($('av-a'), 'khẽ cười');
  routes[`POST ${pairsUrl}`] = () => ({ ...copy(DATA.pairs[0]), prefer_text: 'cười nhẹ' });
  submit(); await settle();
  eq(cells().length, 3); ok(cells()[0].includes('cười nhẹ')); ok(lastToast().msg.includes('đã có trong danh sách'));
  // Lỗi: chữ còn nguyên, bấm lại được
  type($('av-a'), 'lỗi mạng');
  routes[`POST ${pairsUrl}`] = () => { throw makeApiErr(500, 'er_unknown', 'x'); };
  submit(); await settle();
  eq($('av-a').value, 'lỗi mạng'); ok(appRoot.querySelector('.msg'));
  // Đổi trang con: chữ đang gõ còn
  await openTab('rules'); await openTab('avoid'); await settle();
  eq($('av-a').value, 'lỗi mạng');
""",
    "avoid_edit_row": r"""
  await freshPresets('avoid'); await settle();
  const openEdit = (i) => { appRoot.querySelector('tbody').querySelectorAll('tr')[i].querySelector('button').click(); };
  const press = (id, key, more = {}) => $(id).dispatchEvent({ type: 'keydown', key, ...more });
  const url = `PUT /api/style_avoid_pairs/${DATA.pairs[1].id}`;
  openEdit(1);
  eq(doc.activeElement, $('ave-a')); eq($('ave-a').value, 'bất <b>giác</b>');
  type($('ave-a'), 'đổi'); press('ave-a', 'Escape');
  ok(!$('ave-a')); ok(appRoot.textContent.includes('bất <b>giác</b>'));
  openEdit(1);
  type($('ave-a'), 'vô thức');
  routes[url] = (b) => ({ id: DATA.pairs[1].id, ...b });
  press('ave-a', 'Enter', { isComposing: true }); await settle();
  eq(sent(url).length, 0, 'Enter chốt dấu tiếng Việt không phải là lưu');
  press('ave-a', 'Enter'); press('ave-a', 'Enter'); await settle();
  eq(sent(url).length, 1); eq(lastToast().msg, 'Đã sửa cặp "vô thức".'); ok(!$('ave-a'));
  // Lỗi thì ô sửa còn nguyên chữ
  openEdit(1); type($('ave-b'), 'chưa lưu được');
  routes[url] = () => { throw makeApiErr(500, 'er_unknown', 'x'); };
  press('ave-b', 'Enter'); await settle();
  eq($('ave-b').value, 'chưa lưu được'); eq(btnByText(appRoot.querySelector('.is-edit'), 'Lưu').disabled, false);
  // Sửa thành chữ của cặp khác thì gộp
  type($('ave-a'), 'khẽ cười');
  routes[url] = () => ({ ...copy(DATA.pairs[0]), prefer_text: 'chưa lưu được' });
  btnByText(appRoot.querySelector('.is-edit'), 'Lưu').click(); await settle();
  eq(appRoot.querySelector('tbody').querySelectorAll('tr').length, 1);
  ok(lastToast().msg.includes('đã có trong danh sách'));
""",
    "avoid_remove_undo_and_full": r"""
  await freshPresets('avoid'); await settle();
  const first = DATA.pairs[0];
  routes[`DELETE /api/style_avoid_pairs/${first.id}`] = () => null;
  const remove = () => btnByText(appRoot.querySelector('tbody'), 'Bỏ').click();
  remove(); await settle();
  eq(appRoot.querySelector('tbody').querySelectorAll('tr').length, 1);
  eq(lastToast().msg, 'Đã bỏ cặp "khẽ cười".'); eq(lastToast().opts.undoLabel, 'Hoàn tác');
  const undo = lastToast().opts.onUndo;
  // Trang đã dựng lại trước khi bấm Hoàn tác
  await openTab('rules'); await openTab('avoid'); await settle();
  routes[`POST ${pairsUrl}`] = (b) => { pairs = [...copy(DATA.pairs).slice(1), { id: 50, ...b }]; return pairs.at(-1); };
  await undo(); await settle();
  assert.deepStrictEqual(copy(sent(`POST ${pairsUrl}`)[0].body), { avoid_text: 'khẽ cười', prefer_text: 'cười', note: 'Chương 4' });
  ok(appRoot.textContent.includes('khẽ cười'));
  // Đầy 12 cặp ở nơi khác: báo lỗi, tải lại, khóa nút Thêm
  type($('av-a'), 'nữa');
  routes[`POST ${pairsUrl}`] = () => { throw makeApiErr(409, 'av_full', 'x'); };
  pairs = Array.from({ length: 12 }, (_x, i) => ({ id: i + 1, avoid_text: 'chữ ' + i, prefer_text: '', note: '' }));
  appRoot.querySelector('.add-pair').dispatchEvent({ type: 'submit' }); await settle();
  ok(!appRoot.querySelector('.add-pair')); ok(appRoot.textContent.includes('12 / 12 cặp'));
  ok(appRoot.textContent.includes('Đã đủ 12 cặp. Bỏ một cặp cũ thì thêm được cặp mới.'));
  eq(appRoot.querySelector('.next').dataset.ruleId, 'full');
  pairs = [];
  await openTab('avoid'); await settle();
  eq(appRoot.querySelector('.next').dataset.ruleId, 'empty'); ok(appRoot.querySelector('.empty')); ok($('av-a'));
  eq($('av-a').value, 'nữa', 'Chữ chưa thêm được vẫn còn');
  routes[`GET ${pairsUrl}`] = () => { throw makeApiErr(500, 'er_unknown', 'x'); };
  await openTab('avoid'); await settle();
  ok(appRoot.textContent.includes('Chưa tải được danh sách tránh.'));
""",
    "avoid_leave_while_sending": r"""
  const submit = () => appRoot.querySelector('.add-pair').dispatchEvent({ type: 'submit' });
  const count = () => appRoot.querySelector('tbody').querySelectorAll('tr').length;
  await freshPresets('avoid'); await settle();
  // Thêm rồi đổi trang, quay lại trước khi máy chủ trả lời
  let d = defer(); routes[`POST ${pairsUrl}`] = () => d.promise;
  type($('av-a'), 'thoáng qua'); submit();
  await openTab('rules'); await openTab('avoid'); await settle();
  submit(); eq(sent(`POST ${pairsUrl}`).length, 1, 'Đang gửi thì chưa gửi lần nữa');
  const added = { id: 99, avoid_text: 'thoáng qua', prefer_text: '', note: '' };
  pairs.push(added); d.resolve(copy(added)); await settle();
  eq(lastToast().msg, 'Đã thêm "thoáng qua" vào danh sách tránh.');
  eq(count(), 3); eq($('av-a').value, '');
  eq(btnByText(appRoot.querySelector('.add-pair'), 'Thêm').disabled, false);
  // Bỏ rồi đổi trang: vẫn có nút Hoàn tác
  d = defer(); routes[`DELETE /api/style_avoid_pairs/${pairs[0].id}`] = () => d.promise;
  btnByText(appRoot.querySelector('tbody'), 'Bỏ').click();
  await openTab('style');
  pairs.shift(); d.resolve(null); await settle();
  eq(lastToast().msg, 'Đã bỏ cặp "khẽ cười".'); eq(lastToast().opts.undoLabel, 'Hoàn tác');
  ok($('tl-len'), 'Không vẽ đè lên trang đang mở');
  // Lỗi sau khi đã đổi trang: báo ra, chữ còn nguyên
  await openTab('avoid'); await settle();
  d = defer(); type($('av-a'), 'chưa gửi được'); submit();
  await openTab('style');
  d.reject(makeApiErr(500, 'er_unknown', 'x')); await settle();
  eq(lastToast().isErr, true);
  await openTab('avoid'); await settle();
  eq($('av-a').value, 'chưa gửi được'); eq(count(), 2);
  // Danh sách đọc trước lúc thêm xong mà về muộn thì không đè lên danh sách mới
  d = defer(); submit();
  const old = defer(); const oldPairs = copy(pairs); let gets = 0;
  routes[`GET ${pairsUrl}`] = () => { gets += 1; return gets === 1 ? old.promise : copy(pairs); };
  await openTab('style'); await openTab('avoid');
  const late = { id: 100, avoid_text: 'chưa gửi được', prefer_text: '', note: '' };
  pairs.push(late); d.resolve(copy(late)); await settle();
  eq(count(), 3);
  old.resolve(oldPairs); await settle(); eq(count(), 3);
""",
    "avoid_edit_while_saving_and_missing_pair": r"""
  await freshPresets('avoid'); await settle();
  const press = (id, key) => $(id).dispatchEvent({ type: 'keydown', key });
  const url = `PUT /api/style_avoid_pairs/${DATA.pairs[1].id}`;
  const openEdit = () => { appRoot.querySelector('tbody').querySelectorAll('tr')[1].querySelector('button').click(); };
  openEdit();
  type($('ave-a'), '  '); press('ave-a', 'Enter'); await settle();
  eq(sent(url).length, 0); ok(lastToast().isErr);
  const d = defer(); routes[url] = () => d.promise;
  type($('ave-a'), 'vô thức'); press('ave-a', 'Enter');
  press('ave-a', 'Escape'); ok($('ave-a'), 'Đang lưu thì Esc không đóng hàng');
  type($('ave-n'), 'gõ thêm khi đang lưu');
  eq(btnByText(appRoot.querySelector('.is-edit'), 'Thôi').disabled, true, 'Đang lưu thì chưa đóng được hàng');
  appRoot.querySelector('tbody').querySelector('button').click();
  eq($('ave-a').value, 'vô thức', 'Đang lưu thì chưa mở được cặp khác');
  d.resolve({ id: DATA.pairs[1].id, avoid_text: 'vô thức', prefer_text: '', note: '' }); await settle();
  eq($('ave-n').value, 'gõ thêm khi đang lưu', 'Chữ gõ thêm không mất');
  routes[url] = (b) => ({ id: DATA.pairs[1].id, ...b });
  press('ave-n', 'Enter'); await settle();
  eq(sent(url)[1].body.note, 'gõ thêm khi đang lưu'); ok(!$('ave-n'));
  // Gộp vào cặp khác trong lúc gõ thêm: hàng sửa chuyển sang cặp đã gộp
  openEdit(); const merge = defer(); routes[url] = () => merge.promise;
  type($('ave-a'), 'khẽ cười'); press('ave-a', 'Enter'); type($('ave-n'), 'thêm nữa');
  merge.resolve({ ...copy(DATA.pairs[0]) }); await settle();
  eq($('ave-n').value, 'thêm nữa'); eq(appRoot.querySelector('tbody').querySelectorAll('tr').length, 1);
  const mergedUrl = `PUT /api/style_avoid_pairs/${DATA.pairs[0].id}`;
  routes[mergedUrl] = (b) => ({ id: DATA.pairs[0].id, ...b });
  press('ave-n', 'Enter'); await settle(); eq(sent(mergedUrl)[0].body.note, 'thêm nữa');
  await openTab('avoid'); await settle();
  // Cặp vừa bị bỏ ở nơi khác: tải lại; tải lại hỏng thì bảng đang có không mất
  openEdit(); routes[url] = () => { throw makeApiErr(404, 'er_not_found', 'x', { thing_key: 'er_thing_avoid' }); };
  routes[`GET ${pairsUrl}`] = () => { throw makeApiErr(500, 'er_unknown', 'x'); };
  const before = sent(`GET ${pairsUrl}`).length;
  press('ave-a', 'Enter'); await settle();
  eq(sent(`GET ${pairsUrl}`).length, before + 1);
  eq(appRoot.querySelector('tbody').querySelectorAll('tr').length, 2);
""",
    # ------------------------------------------------------------ Còn thiếu của 8b.9a
    "provider_save_error_survives_redraw": r"""
  await openSettings();
  type($('cd-url-gemini'), 'https://draft.example.test/v1');
  routes['PUT /api/providers/gemini'] = () => { throw makeApiErr(500, 'cd_config_save_failed', 'chi tiet luu'); };
  btnByText(provRow('gemini'), 'Lưu').click(); await settle();
  ok(provRow('gemini').textContent.includes('chi tiet luu'));
  routes['PUT /api/models/default'] = () => ({ ...copy(DATA.providers), chat_model: 'gemini-2.5-pro' });
  pick($('cd-def'), 'gemini-2.5-pro'); await settle();
  ok(provRow('gemini').textContent.includes('chi tiet luu'), 'Câu lỗi còn sau khi vẽ lại');
  eq($('cd-url-gemini').value, 'https://draft.example.test/v1');
""",
    "provider_draft_being_saved_survives_other_job": r"""
  await openSettings();
  type($('cd-url-gemini'), 'https://draft.example.test/v1');
  const d = defer(); routes['PUT /api/providers/gemini'] = () => d.promise;
  btnByText(provRow('gemini'), 'Lưu').click();
  routes['PUT /api/models/default'] = () => ({ ...copy(DATA.providers), chat_model: 'gemini-2.5-pro' });
  pick($('cd-def'), 'gemini-2.5-pro'); await settle();
  eq($('cd-url-gemini').value, 'https://draft.example.test/v1', 'Việc khác lưu xong không bỏ bản nháp đang gửi');
  d.reject(makeApiErr(500, 'cd_config_save_failed', 'x')); await settle();
  eq($('cd-url-gemini').value, 'https://draft.example.test/v1');
""",
    "quick_dialog_edit_while_saving": r"""
  const d = defer(); routes['PUT /api/providers'] = () => d.promise;
  routes['POST /api/providers/list_models'] = () => ({ model_names: [] });
  routes['POST /api/providers/check_connection'] = () => ({ model: 'm', elapsed_ms: 100 });
  ctxObj.openQuickAiDialog({});
  type($('qa-key'), 'FAKE-MOT');
  btnByText(dialog, 'Thử và lưu').click();
  type($('qa-key'), 'FAKE-HAI');
  d.resolve({}); await settle();
  eq(sent('POST /api/providers/check_connection').length, 0, 'Ô đã đổi thì không gọi thử nữa');
  eq(btnByText(dialog, 'Thử và lưu').disabled, false);
  routes['PUT /api/providers'] = () => ({});
  btnByText(dialog, 'Thử và lưu').click(); await settle();
  eq(sent('POST /api/providers/check_connection').length, 1);
""",
    "quick_dialog_model_kept_per_kind": r"""
  routes['POST /api/providers/list_models'] = () => ({ model_names: [] });
  ctxObj.openQuickAiDialog({});
  pick($('qa-prov'), 'gemini'); type($('qa-model'), 'gemini-rieng');
  pick($('qa-prov'), 'other'); type($('qa-model'), 'model-khac');
  pick($('qa-prov'), 'gemini'); eq($('qa-model').value, 'gemini-rieng');
  pick($('qa-prov'), 'other'); eq($('qa-model').value, 'model-khac');
""",
}


@pytest.mark.parametrize("name", list(_CASES))
def test_ui_presets_case(name: str, data: dict[str, Any], tmp_path: Path) -> None:
    _run_page_case(_CASES[name], data, tmp_path)


def test_sidebar_book_settings_opens_ready_page() -> None:
    source = Path("web/js/app.js").read_text(encoding="utf-8")
    case = source.split('case "presets_book":', 1)[1].split("break;", 1)[0]
    assert 'navigateTo("#/presets/ready");' in case
