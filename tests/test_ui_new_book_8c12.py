"""Kiểm thử 8c.12 phần 1: khúc sông có bến, thanh đáy và màn Sách mới bốn bước."""

from __future__ import annotations

import json

import pytest

from tests.test_ui_save_safety import _run_ui_case
from tests.test_ui_shelf_8b9c import _COMMON_FILES

_HELPERS = """
const assert = require('assert');
const eq = (a, b, note) => assert.deepStrictEqual(JSON.parse(JSON.stringify(a)), b, note);
const ok = (v, note) => assert.ok(v, note);
const h = createHarness({ files: FILES });
const root = h.appRoot, doc = h.ctx.document;
const $ = (sel) => root.querySelector(sel);
const $$ = (sel) => root.querySelectorAll(sel);
const PRESET = { effective_preset: { chapter_length_words: 3000, plot_density: 'balanced', style_note: '' } };
const posts = [];
let presetReply = async () => h.jsonRes(200, PRESET);
let shelfReply = async () => h.jsonRes(200, { books: [], trashed_books: [] });
let postReply = async (body) => h.jsonRes(201, { id: 9, title: body.title });
h.setFetch(async (url, opts = {}) => {
  if (url === '/api/shelf') return shelfReply();
  if (url === '/api/presets') return presetReply();
  if (url === '/api/books' && opts.method === 'POST') {
    posts.push(JSON.parse(opts.body));
    return postReply(posts.at(-1));
  }
  return h.jsonRes(200, {});
});
h.win.history = { replaceState() {} };
h.ctx._renderMatchedRoute = async () => {};
const DRAFT = 'novelapp_new_book_draft';
const open = async () => { await h.ctx.renderNewBookScreen(root); await h.tick(); };
const type = async (sel, text) => { $(sel).value = text; $(sel).dispatch('input'); await h.tick(); };
const btn = (text) => $$('button').filter((b) => b.textContent.includes(text))[0];
const press = async (text) => { btn(text).click(); await h.tick(6); };
const jump = async (n) => { $$('.stops button')[n - 1].click(); await h.tick(); };
const inside = (el, tag) => { for (let p = el.parentElement; p; p = p.parentElement) if (p.tagName === tag) return true; return false; };
const statuses = () => $$('.stops button').map((b) => b.querySelector('.sr').textContent.replace(/[,. ]+/g, ' ').trim());
const notes = () => $$('.stops small').map((s) => s.textContent);
const dots = () => $$('.stop-mark').map((m) => (m.querySelector('img') ? m.querySelector('img').dataset.prop : m.querySelector('i').className || 'phac'));
"""

_CASES: dict[str, str] = {
    "stops_show_state_and_choice": """
  await open();
  eq(statuses(), ['đang làm', 'chưa tới', 'chưa tới', 'chưa tới']);
  eq(dots(), ['boat', 'phac', 'phac', 'phac']);
  await type('#wz-name', 'Bến lạ'); eq(notes()[0], 'Bến lạ');
  await press('Tiếp:');
  eq(statuses(), ['đã xong', 'đang làm', 'chưa tới', 'chưa tới']);
  eq(dots(), ['is-done', 'boat', 'phac', 'phac']);
  eq($$('.stops button').map((b) => b.getAttribute('aria-current')), [null, 'step', null, null]);
  eq(notes()[2], 'Chưa xem, sẽ dùng mặc định');
  await type('#wz-canon', 'Một điều'); eq(notes()[1], '1 điều');
  await jump(4);
  eq(statuses(), ['đã xong', 'đã xong', 'chưa tới', 'đang làm'], 'Nhảy qua bước 3 thì bước ấy vẫn là chưa tới');
""",
    "wrong_field_does_not_block_jump": """
  await open(); await type('#wz-name', 'Tên'); await jump(3);
  await type('#wz-len', '10'); await jump(4);
  ok($('dl.wz-review'), 'Như app cũ: còn ô sai vẫn nhảy bước được');
  eq(statuses()[2], 'chưa xong'); eq(dots()[2], 'phac');
  await press('Tạo sách');
  ok($('#wz-len')); ok(doc.activeElement === $('#wz-len'), 'Con trỏ vào đúng ô sai'); eq(posts.length, 0);
""",
    "shared_stops_wait_lock_and_same_stop": """
  const picked = [];
  const nav = h.ctx._uiRenderStops({ label: 'Các phần', current: 1, onPick: (i) => picked.push(i), stops: [
    { title: 'A', note: 'chờ bạn', state: 'wait' }, { title: 'B', note: 'đang làm', state: 'todo' },
    { title: 'C', note: 'chưa làm', state: 'todo', isLocked: true } ] });
  eq(nav.getAttribute('aria-label'), 'Các phần');
  eq(nav.querySelectorAll('.stop-mark').map((m) => (m.querySelector('img') || { dataset: {} }).dataset.prop || ''), ['lantern', 'boat', '']);
  eq(nav.querySelectorAll('.sr').length, 0, 'Dòng nhỏ đã nói trạng thái thì không đọc hai lần');
  const [a, b, c] = nav.querySelectorAll('button');
  ok(c.disabled); a.click(); b.click(); eq(picked, [0], 'Bấm bến đang đứng thì không làm gì');
""",
    "foot_bar_per_step": """
  const labels = () => $('.foot-bar').querySelectorAll('button').map((b) => b.textContent.trim());
  const main = () => $$('.foot-bar .btn-primary').length;
  await open(); await type('#wz-name', 'Tên');
  eq(labels(), ['Thôi, về tủ sách', 'Tạo ngay, phần còn lại để mặc định', 'Tiếp: bối cảnh']); eq(main(), 1);
  await press('Tiếp:'); eq(labels(), ['Quay lại', 'Bỏ qua bước này', 'Tiếp: cách viết']); eq(main(), 1);
  await press('Bỏ qua bước này'); eq(labels(), ['Quay lại', 'Bỏ qua bước này', 'Tiếp: xem lại và tạo']);
  await press('Bỏ qua bước này'); eq(labels(), ['Quay lại', 'Tạo sách']); eq(main(), 1);
  const screen = $('.has-foot-bar'); ok(screen.children[screen.children.length - 1] === $('.foot-bar'));
""",
    "skip_keeps_what_was_typed": """
  await open(); await type('#wz-name', 'Tên'); await press('Tiếp:');
  await type('#wz-canon', 'Giữ lại'); await press('Bỏ qua bước này'); await press('Quay lại');
  eq($('#wz-canon').value, 'Giữ lại', 'Bỏ qua chỉ là đi tiếp, như app cũ');
""",
    "density_default_is_not_sent": """
  presetReply = async () => h.jsonRes(200, { effective_preset: { ...PRESET.effective_preset, plot_density: 'driven' } });
  await open(); await type('#wz-name', 'Tên'); await jump(3);
  const pick = async (v) => { const i = $('#wz-density-' + v); i.checked = true; i.dispatch('change'); await h.tick(); };
  ok($('#wz-density-driven').checked);
  await pick('slice_of_life'); await pick('driven'); await jump(4); await press('Tạo sách');
  eq(Object.keys(posts[0]).sort(), ['description', 'request_key', 'title']);
""",
    "preset_unavailable": """
  presetReply = async () => h.jsonRes(500, { code: 'er_unknown', detail: 'x' });
  await open(); await type('#wz-name', 'Tên'); await jump(3);
  ok($('.wz-step-3').textContent.includes('Để nguyên thì sách theo Thiết lập chung. Sửa lúc nào cũng được'));
  eq(notes()[2], 'Để mặc định'); ok($('#wz-density-balanced').checked);
  await jump(4); await press('Tạo sách'); eq(posts.length, 1); ok(!posts[0].config_json);
""",
    "create_once_while_waiting": """
  let done; postReply = () => new Promise((r) => { done = r; });
  await open(); await type('#wz-name', 'Tên'); await press('Tạo ngay');
  btn('Tạo sách').click(); await h.tick();
  for (let i = 0; i < 4; i += 1) { $('#wz-create').click(); await h.tick(); }
  eq(posts.length, 1); eq($('#wz-create').getAttribute('aria-disabled'), 'true');
  ok($$('.stops button').every((b) => b.disabled)); ok(btn('Quay lại').disabled);
  ok($$('.wz-review button').every((b) => b.disabled));
  ok(h.storageMap.has(DRAFT), 'Chưa tạo xong thì nháp còn');
  done(h.jsonRes(201, { id: 9, title: 'Tên' })); await h.tick(6);
  ok(!h.storageMap.has(DRAFT));
""",
    "create_error_shows_reason_and_keeps_key": """
  postReply = async () => h.jsonRes(500, { code: 'er_unknown', detail: 'x' });
  await open(); await type('#wz-name', 'Tên'); await press('Tạo ngay'); await press('Tạo sách');
  const main = $('.wz-step-4');
  ok(main.textContent.includes('Chưa tạo được sách.')); ok(main.children[1].classList.contains('msg'), 'Lỗi đứng trên các mục');
  postReply = async (b) => h.jsonRes(201, { id: 9, title: b.title });
  await press('Tạo sách'); eq(posts.length, 2); eq(posts[0].request_key, posts[1].request_key);
""",
    "draft_waits_for_choice": """
  await open(); await type('#wz-name', 'Đang dở'); await press('Tiếp:'); await type('#wz-canon', 'Điều đang gõ');
  await open();
  ok(!$('.stops') && !$('.foot-bar')); eq($$('.btn-primary').length, 1, 'Mỗi lúc một nút chính');
  await press('Làm tiếp bản nháp'); eq($('#wz-canon').value, 'Điều đang gõ');
  await open(); await press('Bỏ nháp'); eq($('#wz-name').value, ''); ok(!h.storageMap.has(DRAFT));
""",
    "late_replies_keep_nodes": """
  let shelfDone; shelfReply = () => new Promise((r) => { shelfDone = r; });
  const first = h.ctx.renderNewBookScreen(root); await h.tick();
  const input = $('#wz-name'); await type('#wz-name', 'bến ĐÒ');
  shelfDone(h.jsonRes(200, { books: [{ id: 3, title: 'Bến đò', written_chapter_count: 2 }], trashed_books: [] }));
  await first; await h.tick();
  ok($('#wz-name') === input); ok($('#wz-dup')); eq(statuses()[0], 'đang làm');
""",
    "names_and_info_buttons": """
  await open(); await type('#wz-name', 'Tên');
  for (const step of [1, 2, 3, 4]) {
    await jump(step);
    for (const i of $$('.i-btn')) { ok(!inside(i, 'LABEL')); ok(!inside(i, 'BUTTON')); }
    for (const id of { 1: ['wz-name', 'wz-desc'], 2: ['wz-pov', 'wz-cal', 'wz-day', 'wz-canon'], 3: ['wz-len', 'wz-style'], 4: [] }[step])
      ok($$('label').some((l) => l.htmlFor === id), id);
  }
  eq($$('.wz-review button').map((b) => b.getAttribute('aria-label'))[0], 'Sửa: Tên sách');
""",
}


@pytest.mark.parametrize("name", list(_CASES))
def test_ui_new_book_8c12_case(name: str) -> None:
    script = _HELPERS.replace("FILES", json.dumps(_COMMON_FILES), 1) + _CASES[name]
    _run_ui_case(script + "\nconsole.log(JSON.stringify({ done: true }));")
