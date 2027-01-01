"""Kiểm thử 8c.12 phần 2: khung Thiết lập sách, thanh đáy, ba hướng cạnh nhau, không tạo sách thừa."""

from __future__ import annotations

import pytest

from tests.test_ui_book_setup_8d2 import _PRELUDE
from tests.test_ui_save_safety import _run_ui_case

_HELPERS = (
    _PRELUDE
    + """
const assert = require('assert');
const eq = (a, b, note) => assert.deepStrictEqual(JSON.parse(JSON.stringify(a)), b, note);
const ok = (v, note) => assert.ok(v, note);
const $$ = (sel) => h.appRoot.querySelectorAll(sel);
const notes = () => $$('.stops small').map((s) => s.textContent);
const openable = () => $$('.stops button').filter((b) => !b.disabled).map((b) => b.querySelector('b').textContent);
const foot = () => $$('.foot-bar button').map((b) => b.textContent.trim());
const primaries = () => $$('.btn-primary').map((b) => b.textContent.trim());
const run = (role, extra = {}) => ({ role, scenes: false, started_at: new Date().toISOString(), ...extra });
const picked = { round_index: 0, direction_index: 0, round_count: 1, ...direction('A1') };
// Máy chủ có Tủ sách: sách tạo ra nằm lại dù trình duyệt không nhận được trả lời
const books = new Map();
const posts = [];
const lines = [];
let online = true;
let loseReply = 0;
let shelfStatus = 200;
const addBook = (id, extra) => books.set(id, setupData({ book_id: id, ...extra }));
const serveMany = async (url, opts = {}) => {
  const method = opts.method || 'GET';
  const body = opts.body ? JSON.parse(opts.body) : undefined;
  lines.push(method + ' ' + url);
  if (!online) throw new TypeError('Failed to fetch');
  if (url === '/api/shelf') {
    if (shelfStatus !== 200) return h.jsonRes(shelfStatus, { detail: 'Hỏng' });
    return h.jsonRes(200, { books: [], setup_books: [...books.keys()].map((id) => setupRow(id)), trashed_books: [] });
  }
  if (method === 'POST' && url === '/api/book_setups') {
    posts.push(body);
    const id = 100 + posts.length;
    addBook(id, { author_text: body.author_text, setting_choice_json: body.setting_choice_json });
    if (loseReply > 0) { loseReply -= 1; throw new TypeError('Failed to fetch'); }
    return h.jsonRes(201, books.get(id));
  }
  const book = books.get(Number(url.split('/')[3]));
  if (method === 'PATCH') Object.assign(book, body);
  if (method === 'POST') book.ai_run = run('story_questions');
  return h.jsonRes(200, book);
};
const openNew = async () => { h.setFetch(serveMany); await h.ctx.renderBookSetupScreen(h.appRoot); await h.tick(6); };
const settle = async () => { h.flushTimers(700); await h.tick(16); };
(async () => {
"""
)

_CASES: dict[str, str] = {
    "stops_before_anything": """
      await openNew();
      eq(notes(), ['đang làm', 'chưa làm', 'chưa làm', 'chưa làm', 'chưa làm', 'chưa làm']);
      eq(openable(), ['Ý tưởng']);
      eq(foot(), ['Để đó, về Tủ sách', 'Vào viết luôn', 'Tiếp: xem bốn cảnh gợi ý']); eq(primaries().length, 1);
    """,
    "stops_tell_done_from_skipped": """
      db = setupData({ current_step: 'opening', direction_rounds_json: [three('A')], chosen_direction_json: picked });
      await open('idea');
      eq(notes(), ['đang làm', 'đã xong', 'bỏ qua', 'bỏ qua', 'đã xong', 'làm dở']);
      eq(openable().length, 6);
      db.chosen_direction_json = null; db.world_draft = { is_accepted: true }; db.people_draft = { is_accepted: false };
      await open('idea');
      eq(notes(), ['đang làm', 'bỏ qua', 'đã xong', 'bỏ qua', 'đã xong', 'làm dở']);
    """,
    "stops_show_what_waits_for_the_author": """
      db = setupData({ current_step: 'direction', direction_rounds_json: [three('A')] });
      await open('idea');
      eq(notes().slice(0, 3), ['đang làm', 'chờ bạn', 'chưa làm']);
      ok($$('.stop-mark')[1].querySelector('img').dataset.prop === 'lantern');
      db.chosen_direction_json = picked; await open('idea'); eq(notes()[1], 'đã xong');
      Object.assign(db, { current_step: 'world', world_draft: { is_accepted: false } });
      await open('idea'); eq(notes()[2], 'chờ bạn');
      Object.assign(db, { current_step: 'direction', author_text: 'y1', stale_steps: ['direction'], question_rounds_json: [askRound([question('Q')])] });
      await open('direction'); eq(notes()[0], 'chờ bạn');
    """,
    "stop_opens_its_part": """
      db = setupData({ author_text: 'y1', current_step: 'direction', direction_rounds_json: [three('A')] });
      await open(); $$('.stops button')[0].click(); await h.tick(8);
      eq(h.win.location.hash, '#/book_setup/7/idea'); ok(h.doc.getElementById('bs-idea'));
      $$('.stops button')[1].click(); await h.tick(8); eq(ruleOf(), 'direction_pick');
    """,
    "waiting_locks_stops_but_not_leaving": """
      db = setupData({ current_step: 'direction', direction_rounds_json: [three('A')], chosen_direction_json: picked, ai_run: run('setting_suggest') });
      await open();
      eq(openable(), ['Thế giới']); eq(notes().slice(0, 3), ['đã xong', 'đã xong', 'đang làm']);
      eq(foot(), ['Để đó, về Tủ sách', 'Vào viết luôn']); eq(primaries(), []);
      db.ai_run = null; db.ai_error = { role: 'setting_suggest', detail: 'x', code: null, params: null, error_kind: 'server_error' };
      await open(); eq(openable(), ['Ý tưởng', 'Hướng truyện', 'Thế giới']); eq(primaries(), ['Thử lại']);
    """,
    "one_direction_read_at_a_time": """
      db = setupData({ current_step: 'direction', direction_rounds_json: [three('A')] });
      await open();
      const more = (i) => h.doc.getElementById('bs-dir-more-' + i);
      const reading = () => $$('.bs-dir-read').map((e) => e.getAttribute('aria-label'));
      eq(reading(), []); eq(primaries(), []);
      more(0).click(); eq(reading(), ['A1']); eq(more(0).getAttribute('aria-expanded'), 'true');
      more(2).click(); eq(reading(), ['A3']); eq(more(0).getAttribute('aria-expanded'), 'false');
      ok($$('.bs-dirs')[0].children[3].id === 'bs-dir-read', 'Phần đọc kỹ đứng ngay sau thẻ của nó');
      ok($$('.bs-dir-read')[0].textContent.includes('AI tự chọn 1 điều')); ok(!has('Kiểm tra lại'));
      ok(h.doc.activeElement === more(2)); more(2).click(); eq(reading(), []);
      more(1).click(); btn($$('.bs-dir')[0], 'Chọn hướng này').click();
      eq(reading(), [], 'Hướng vừa chọn không có gì phải kiểm tra thì không để hướng khác mở');
      eq(primaries(), ['Tiếp: dựng thế giới']); ok(h.doc.activeElement === h.doc.getElementById('bs-dir-note'));
    """,
    "changing_direction_does_not_ask": """
      db = setupData({ current_step: 'opening', direction_rounds_json: [three('A')], chosen_direction_json: picked, title: 'A1' });
      await open('direction'); btn($$('.bs-dir')[1], 'Chọn hướng này').click();
      ok(h.dialog.hidden, 'App cũ đổi ngay, không hỏi'); eq(h.doc.getElementById('bs-dir-name').value, 'A2');
    """,
    "scenes_have_their_own_label": """
      db = setupData({ question_rounds_json: [askRound([question('Cảnh')], { scenes: true, understood: '' })] });
      await open(); ok(has('Nói thêm, hoặc viết điều bạn thích hơn')); ok(!has('trả lời theo ý riêng'));
      eq($$('.bs-heard').length, 0);
    """,
    "leaving_untouched_makes_no_book": """
      await openNew(); ok(await vm.runInContext('_beforeLeaveGuard', h.ctx)());
      type('  '); await settle(); ok(await vm.runInContext('_beforeLeaveGuard', h.ctx)());
      eq(posts, []);
    """,
    "lost_reply_is_found_again": """
      addBook(5, { author_text: 'Một' });
      await openNew(); loseReply = 1;
      type('Một'); await settle(); eq(posts.length, 1);
      ok(has('Chưa lưu được phần vừa sửa.')); ok(btn(h.appRoot, 'Lưu lại'));
      type('Một cô gái'); await settle();
      eq(posts.length, 1, 'Không tạo cuốn thứ hai'); eq(books.size, 2);
      eq(books.get(101).author_text, 'Một cô gái'); eq(books.get(5).author_text, 'Một');
      ok(!has('Chưa lưu được')); ok(h.apiErrHost.hidden);
    """,
    "lost_reply_on_empty_next": """
      await openNew(); loseReply = 1;
      await press('Tiếp: xem bốn cảnh gợi ý'); eq(posts.length, 1); ok(posts[0].allow_empty);
      await press('Tiếp: xem bốn cảnh gợi ý');
      eq(posts.length, 1); ok(lines.includes('POST /api/books/101/book_setup/story_questions'));
    """,
    "unsure_book_is_never_taken": """
      await openNew(); loseReply = 1; type('Một'); await settle();
      addBook(200, { author_text: 'Một' }); type('Một nữa'); await settle();
      eq(posts.length, 2, 'Hai cuốn cùng giống thì không đoán'); eq(books.get(101).author_text, 'Một'); eq(books.get(200).author_text, 'Một');
    """,
    "touched_book_is_never_taken": """
      await openNew(); loseReply = 1; type('Một'); await settle();
      books.get(101).question_rounds_json = [askRound([question('Q')])];
      type('Một nữa'); await settle(); eq(posts.length, 2); eq(books.get(101).author_text, 'Một');
    """,
    "offline_never_posts_blindly": """
      await openNew(); loseReply = 1; type('Một'); await settle();
      online = false; type('Một hai'); await settle(); await settle();
      ok(!lines.slice(lines.indexOf('POST /api/book_setups') + 1).includes('POST /api/book_setups')); ok(btn(h.appRoot, 'Lưu lại'));
      online = true; btn(h.appRoot, 'Lưu lại').click(); await h.tick(16);
      eq(posts.length, 1); eq(books.get(101).author_text, 'Một hai');
    """,
    "broken_shelf_does_not_block_saving": """
      shelfStatus = 500; await openNew(); loseReply = 1; type('Một'); await settle();
      type('Một hai'); await settle(); eq(posts.length, 2, 'Không hỏi được Tủ sách thì như app cũ');
    """,
}


@pytest.mark.parametrize("name", _CASES)
def test_book_setup_frame_and_idea_to_direction(name: str) -> None:
    script = _HELPERS + _CASES[name] + """
      console.log(JSON.stringify({ done: true }));
    })().catch((err) => { console.error(err); process.exit(1); });
    """
    assert _run_ui_case(script) == {"done": True}
