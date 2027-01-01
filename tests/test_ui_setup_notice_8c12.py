"""Kiểm thử 8c.12 phần 5: theo dõi lượt AI của Thiết lập sách ở mọi màn và lời báo khi xong hay hỏng."""

from __future__ import annotations

import pytest

from tests.test_ui_book_setup_8d1 import _PRELUDE
from tests.test_ui_save_safety import _run_ui_case

_HELPERS = (
    _PRELUDE
    + """
const assert = require('assert');
const eq = (a, b, ...note) => assert.deepStrictEqual(JSON.parse(JSON.stringify(a)), b, ...note);
h.ctx.renderToolsScreen = h.ctx.renderStartScreen = async () => {};
// Máy chủ: mỗi cuốn có lượt đang chạy (run), việc chờ (wait) và lúc sửa gần nhất (edited)
const books = new Map();
let edits = 0;
let reads = 0;
let shelfStatus = 200;
let isOnline = true;
let holdShelf = null;
const stamp = () => new Date(Date.now() + 60000 + 1000 * (edits += 1)).toISOString();
const add = (id, title, extra = {}) => books.set(id, { id, title, run: null, wait: null, step: 'idea', edited: '2026-12-23T10:00:00+07:00', ...extra });
const listBooks = () => [...books.values()].map((b) => setupRow(b.id, {
  title: b.title, current_step: b.step, last_edited_at: b.edited,
  waiting_item: b.run ? { kind: b.run + '_running', started_at: new Date().toISOString() } : b.wait ? { kind: b.wait, started_at: null } : null,
}));
const calls = new Map();
h.setFetch(async (url, opts = {}) => {
  if (!isOnline) throw new TypeError('Failed to fetch');
  if (url === '/api/providers') return h.jsonRes(200, ready);
  if (url === '/api/shelf') {
    reads += 1;
    const status = shelfStatus;
    const rows = listBooks();
    if (holdShelf) await holdShelf;
    return h.jsonRes(status, status === 200 ? { books: [], setup_books: rows, trashed_books: [] } : { detail: 'Hỏng' });
  }
  return h.jsonRes(200, {});
});
/** Nhờ AI từ màn thiết lập của cuốn id; máy chủ ghi là đang chạy ngay, trừ khi isLate. */
const ask = (id, subject, { isLate = false } = {}) => {
  if (!isLate) books.get(id).run = subject;
  h.ctx._shTrackSetupRun(id, subject, new Promise((resolve, reject) => calls.set(id, { resolve, reject })));
};
const finish = async (id, wait) => {
  Object.assign(books.get(id), { run: null, wait, edited: stamp() });
  if (calls.has(id)) calls.get(id).resolve({});
  await h.tick(4);
};
const fail = async (id, wait) => {
  Object.assign(books.get(id), { run: null, wait });
  if (calls.has(id)) calls.get(id).reject(Object.assign(new Error('x'), { status: 502 }));
  await h.tick(4);
};
const go = async (hash) => { h.win.location.hash = hash; await h.ctx.handleRouteChange(); await h.tick(8); };
const at = async (hash) => { h.ctx.renderBookSetupScreen = async () => {}; await go(hash); };
const poll = async (n = 1) => { for (let i = 0; i < n; i += 1) { h.flushTimers(2000); await h.tick(8); } };
const expire = async () => { h.flushTimers(10000); await h.tick(4); h.flushTimers(500); await h.tick(4); };
const shown = () => (h.isVisible(h.toast) ? h.toast.textContent : '');
const press = async (text) => { btn(h.toast, text).click(); await h.tick(4); };
(async () => {
"""
)

_CASES: dict[str, str] = {
    "done_while_elsewhere_is_told_once": """
      add(7, 'Nhà cũ');
      await at('#/book_setup/7'); ask(7, 'directions'); await go('#/tools');
      await poll(); eq(shown(), '');
      await finish(7, 'directions_waiting'); await poll();
      eq(shown(), 'Nhà cũ: ba hướng truyện chờ bạn chọn.Làm tiếp');
      const before = reads;
      await expire(); await poll(4);
      eq([shown(), reads], ['', before]);
    """,
    "error_is_told_and_opens_its_part": """
      add(7, 'Nhà cũ', { step: 'opening' });
      for (const [subject, hash] of [['card', '#/book_setup/7/character'], ['plan', '#/book_setup/7/opening'], ['world', '#/book_setup/7']]) {
        await at('#/book_setup/7'); ask(7, subject); await go('#/tools'); await poll();
        await fail(7, subject + '_error'); await poll();
        eq(shown().startsWith('Nhà cũ: AI chưa '), true, shown());
        await press('Làm tiếp'); eq(h.win.location.hash, hash);
        books.get(7).wait = null;
      }
    """,
    "every_kind_of_work_has_its_words": """
      const list = [
        ['scenes', 'scenes_waiting', 'bốn cảnh mở đầu chờ bạn chọn', ''],
        ['questions', 'questions_waiting', 'AI có vài câu muốn hỏi bạn', ''],
        ['questions', 'mismatch_waiting', 'có một chỗ chưa khớp chờ bạn xem', ''],
        ['questions', 'directions_waiting', 'ba hướng truyện chờ bạn chọn', ''],
        ['world', 'world_waiting', 'gợi ý thế giới chờ bạn xem', ''],
        ['card', 'card_waiting', 'hồ sơ nhân vật chờ bạn chọn', ''],
        ['plan', 'plan_waiting', 'kế hoạch mở đầu chờ bạn xem', ''],
        // Sách không còn việc chờ, hay đang chờ việc khác: vẫn nói đúng việc vừa chạy
        ['card', null, 'hồ sơ nhân vật chờ bạn chọn', '/character'],
        ['card', 'plan_waiting', 'hồ sơ nhân vật chờ bạn chọn', '/character'],
        ['world', null, 'gợi ý thế giới chờ bạn xem', '/world'],
        ['directions', 'world_waiting', 'ba hướng truyện chờ bạn chọn', '/direction'],
      ];
      add(7, 'Nhà cũ');
      for (const [subject, wait, words, part] of list) {
        await at('#/book_setup/7'); ask(7, subject); await go('#/tools');
        await finish(7, wait); await poll();
        eq(shown(), `Nhà cũ: ${words}.Làm tiếp`);
        await press('Làm tiếp'); eq(h.win.location.hash, '#/book_setup/7' + part);
      }
    """,
    "asking_then_leaving_before_the_server_knows": """
      add(7, 'Nhà cũ');
      await at('#/book_setup/7'); ask(7, 'world', { isLate: true }); await go('#/tools');
      await poll(3); eq(shown(), '');
      books.get(7).run = 'world'; await poll();
      await finish(7, 'world_waiting'); await poll();
      eq(shown(), 'Nhà cũ: gợi ý thế giới chờ bạn xem.Làm tiếp');
    """,
    "stopping_is_silent_even_with_older_work_waiting": """
      add(7, 'Nhà cũ');
      await at('#/book_setup/7'); ask(7, 'directions'); await poll();
      h.ctx._shMarkRunStopping(7);
      await go('#/tools');
      Object.assign(books.get(7), { run: null, wait: 'questions_waiting' });
      calls.get(7).reject(Object.assign(new Error('x'), { status: 409 })); await h.tick(4);
      await poll(3); eq(shown(), '');
      // Dừng ở cửa sổ khác: sách không được ghi thêm gì nên cũng không báo là xong
      books.get(7).run = 'directions'; calls.clear();
      await go('#/shelf'); await poll();
      books.get(7).run = null; await poll(3); eq(shown(), '');
    """,
    "a_stop_that_failed_still_reports": """
      add(7, 'Nhà cũ');
      await at('#/book_setup/7'); ask(7, 'directions');
      h.ctx._shMarkRunStopping(7);
      await go('#/tools'); await poll();
      await finish(7, 'directions_waiting'); await poll();
      eq(shown(), 'Nhà cũ: ba hướng truyện chờ bạn chọn.Làm tiếp');
    """,
    "reload_reads_once_and_follows": """
      add(7, 'Nhà cũ', { run: 'plan', step: 'opening' });
      await go('#/tools'); eq(reads, 1);
      await poll(2); eq(reads, 3);
      await finish(7, 'plan_waiting'); await poll();
      eq(shown(), 'Nhà cũ: kế hoạch mở đầu chờ bạn xem.Làm tiếp');
      const before = reads;
      await poll(5); await go('#/start'); await go('#/tools'); eq(reads, before);
    """,
    "nothing_running_asks_only_once": """
      add(7, 'Nhà cũ', { wait: 'scenes_waiting' });
      await go('#/tools'); eq(reads, 1);
      await poll(5); await at('#/book_setup/7'); await go('#/tools'); eq(reads, 1);
    """,
    "server_restart_is_not_done": """
      add(7, 'Nhà cũ', { run: 'card', step: 'character' });
      await go('#/tools'); await poll();
      books.get(7).run = null; await poll(3); eq(shown(), '');
    """,
    "seen_on_its_own_screen": """
      add(7, 'Nhà cũ');
      await at('#/book_setup/7/world'); ask(7, 'world'); await finish(7, 'world_waiting');
      await go('#/tools'); await poll(3); eq(shown(), '');
      // Lượt có từ trước khi tải lại trang: màn tự theo dõi, chỗ chung không hỏi chồng
      calls.clear(); Object.assign(books.get(7), { run: 'world', wait: null });
      h.ctx._shStopRunWatch();
      await at('#/book_setup/7'); const before = reads;
      await poll(4); eq(reads, before);
      await finish(7, 'world_waiting'); await go('#/tools'); await poll(3); eq(shown(), '');
      // Còn đang chạy lúc rời màn thì xong là báo
      Object.assign(books.get(7), { run: 'world', wait: null });
      h.ctx._shStopRunWatch();
      await at('#/book_setup/7'); await go('#/tools');
      await finish(7, 'world_waiting'); await poll();
      eq(shown(), 'Nhà cũ: gợi ý thế giới chờ bạn xem.Làm tiếp');
    """,
    "opening_the_book_drops_its_waiting_notice": """
      add(7, 'Nhà cũ', { run: 'world' }); add(8, 'Bến vắng', { run: 'scenes' });
      await go('#/tools');
      await finish(7, 'world_waiting'); await finish(8, 'scenes_waiting'); await poll();
      eq(shown(), 'Nhà cũ: gợi ý thế giới chờ bạn xem.Làm tiếp');
      await at('#/book_setup/8'); await expire(); eq(shown(), '');
      await go('#/tools'); await poll(2); eq(shown(), '');
    """,
    "two_books_told_one_after_the_other": """
      add(7, 'Nhà cũ', { run: 'world' }); add(8, 'Bến vắng', { run: 'card' });
      await go('#/shelf');
      await finish(7, 'world_waiting'); await fail(8, 'card_error'); await poll();
      eq(shown(), 'Nhà cũ: gợi ý thế giới chờ bạn xem.Làm tiếp');
      await go('#/tools');
      await expire(); eq(shown(), 'Bến vắng: AI chưa viết được hồ sơ nhân vật.Làm tiếp');
      await expire(); eq(shown(), '');
    """,
    "undo_is_never_covered": """
      add(7, 'Nhà cũ', { run: 'world' });
      await go('#/tools');
      let undone = 0;
      h.ctx.showToast('Đã bỏ', { onUndo: () => { undone += 1; } });
      await finish(7, 'world_waiting'); await poll(2); eq(shown(), 'Đã bỏHoàn tác');
      await press('Hoàn tác'); eq(undone, 1);
      await poll(); eq(shown(), 'Nhà cũ: gợi ý thế giới chờ bạn xem.Làm tiếp');
    """,
    "other_messages_go_first_and_the_notice_returns": """
      add(7, 'Nhà cũ', { run: 'world' });
      await go('#/tools'); await finish(7, 'world_waiting'); await poll();
      h.ctx.showToast('Chưa lưu được', true); eq(shown(), 'Chưa lưu được');
      await poll(2); eq(shown(), 'Chưa lưu được');
      await expire(); eq(shown(), 'Nhà cũ: gợi ý thế giới chờ bạn xem.Làm tiếp');
      await expire(); await poll(2); eq(shown(), '');
    """,
    "full_screen_scene_and_dialog_wait": """
      add(7, 'Nhà cũ', { run: 'world' });
      let covering = true;
      h.win.LandscapeView = { isCovering: () => covering };
      await go('#/tools'); await finish(7, 'world_waiting'); await poll(2); eq(shown(), '');
      covering = false; h.dialog.hidden = false; await poll(); eq(shown(), '');
      h.dialog.hidden = true; await poll();
      const words = 'Nhà cũ: gợi ý thế giới chờ bạn xem.Làm tiếp';
      eq(shown(), words);
      covering = true;
      let release = h.ctx._uiHoldToast(); eq(shown(), '');
      covering = false; release(); eq(shown(), words);
      // Trong lúc cất có lời báo khác thì lời báo AI quay lại sau lời ấy
      release = h.ctx._uiHoldToast(); h.ctx.showToast('Việc khác'); release(); eq(shown(), 'Việc khác');
      await expire(); eq(shown(), words);
    """,
    "keyboard_focus_keeps_the_notice": """
      add(7, 'Nhà cũ', { run: 'world' });
      await go('#/tools'); await finish(7, 'world_waiting'); await poll();
      h.doc.activeElement = btn(h.toast, 'Làm tiếp');
      h.flushTimers(10000); await h.tick(2); eq(shown() !== '', true);
      h.doc.activeElement = h.doc.body;
      h.flushTimers(500); eq(shown(), '');
    """,
    "network_blips_and_server_errors_are_retried": """
      add(7, 'Nhà cũ', { run: 'world' });
      await go('#/tools');
      isOnline = false; await poll(3); isOnline = true;
      shelfStatus = 500; const before = reads; await poll(2); eq([shown(), reads - before], ['', 2]);
      shelfStatus = 200; await finish(7, 'world_waiting'); await poll();
      eq(shown(), 'Nhà cũ: gợi ý thế giới chờ bạn xem.Làm tiếp');
    """,
    "lost_call_is_judged_by_the_shelf": """
      add(7, 'Nhà cũ');
      await at('#/book_setup/7'); ask(7, 'world'); await go('#/tools'); await poll();
      calls.get(7).reject(Object.assign(new Error('x'), { isNetworkError: true, status: 0 })); await h.tick(4);
      await poll(2); eq(shown(), '');
      calls.clear(); await finish(7, 'world_waiting'); await poll();
      eq(shown(), 'Nhà cũ: gợi ý thế giới chờ bạn xem.Làm tiếp');
      // Lời gọi chưa hề tới máy chủ thì không có gì để báo
      await expire(); books.get(7).edited = '2026-12-23T10:00:00+07:00';
      await at('#/book_setup/7'); ask(7, 'world', { isLate: true });
      calls.get(7).reject(Object.assign(new Error('x'), { isNetworkError: true, status: 0 }));
      await go('#/tools'); await poll(3); eq(shown(), '');
    """,
    "logout_ends_the_old_loop": """
      add(7, 'Nhà cũ', { run: 'world' }); add(8, 'Bến vắng', { run: 'world' });
      h.ctx.renderLoginScreen = async () => {};
      await go('#/tools');
      let release; holdShelf = new Promise((r) => { release = r; });
      await finish(8, 'world_waiting'); await poll();
      await go('#/login'); holdShelf = null; release(); await h.tick(8);
      const before = reads;
      await poll(5); eq([shown(), reads], ['', before]);
      // Đăng nhập lại: Tủ sách đọc một lần rồi theo dõi tiếp bằng đúng một vòng
      await go('#/shelf'); eq(reads, before + 1);
      await poll(3); eq(reads, before + 4);
      await finish(7, 'world_waiting'); await poll(); eq(shown(), 'Nhà cũ: gợi ý thế giới chờ bạn xem.Làm tiếp');
    """,
    "trash_and_start_writing_are_silent": """
      add(7, 'Nhà cũ', { run: 'world' }); add(8, 'Bến vắng', { run: 'card' });
      await go('#/tools'); await poll();
      const old = books.get(7); books.delete(7); h.ctx._shForgetSetupRun(7); await poll();
      books.set(7, { ...old, run: null, wait: 'scenes_waiting' });
      books.delete(8); await poll(3); eq(shown(), '');
    """,
    "stale_shelf_reply_does_not_tell_twice": """
      add(7, 'Nhà cũ', { run: 'world' });
      await go('#/tools');
      let release; holdShelf = new Promise((r) => { release = r; });
      const late = h.ctx.renderShelfScreen(h.appRoot, { trash: false }); await h.tick(4);
      holdShelf = null;
      await finish(7, 'world_waiting'); await poll(); eq(shown() !== '', true);
      await expire(); release(); await late; await h.tick(8);
      await poll(3); eq(shown(), '');
    """,
    "shelf_screen_uses_the_same_reads": """
      add(7, 'Nhà cũ', { run: 'world' });
      await go('#/shelf'); eq(reads, 1);
      for (let i = 1; i <= 4; i += 1) { await poll(); eq(reads, 1 + i); }
      await finish(7, 'world_waiting'); await poll(2);
      eq(h.appRoot.querySelector('.bk-n').textContent, 'Gợi ý thế giới chờ bạn xem');
      eq(shown(), 'Nhà cũ: gợi ý thế giới chờ bạn xem.Làm tiếp');
    """,
    "one_work_after_another_between_two_reads": """
      add(7, 'Nhà cũ', { run: 'questions' });
      await go('#/tools');
      books.get(7).run = 'directions'; books.get(7).edited = stamp(); await poll(2); eq(shown(), '');
      await finish(7, 'directions_waiting'); await poll();
      eq(shown(), 'Nhà cũ: ba hướng truyện chờ bạn chọn.Làm tiếp');
    """,
}


@pytest.mark.parametrize("name", list(_CASES))
def test_ui_setup_notice_8c12_case(name: str) -> None:
    _run_ui_case(
        _HELPERS
        + _CASES[name]
        + "\n console.log('{}');})().catch((err) => { console.error(err && err.stack ? err.stack : err); process.exit(1); });"
    )
