"""Kiểm thử giao diện GD8d-NV02: AI hỏi thêm, màn chờ, màn lỗi, ba hướng truyện, việc chờ ở Tủ sách."""

from __future__ import annotations

from tests.test_ui_book_setup_8d1 import _PRELUDE as _BASE
from tests.test_ui_save_safety import _run_ui_case

# Máy chủ giả: PATCH ghi vào db như máy chủ thật ở mức màn cần; lượt AI do bài thử tự kết thúc.
_PRELUDE = (
    _BASE
    + """
const question = (name, answer = null, n = 4) => ({
  question: name, answer,
  options: Array.from({ length: n }, (_, i) => ({ label: `${name}-L${i}`, detail: `D${i}` })),
});
const askRound = (questions, extra = {}) => ({
  basis: 'y1', scenes: false, understood: 'AI hiểu thế này.', mismatch: '', questions, ...extra,
});
const direction = (title, extra = {}) => ({
  title, premise: `Truyện ${title}.`, engine: 'Dài.', opening: 'Mở.', first_act: 'Hồi.', first_act_end: 'Khác.',
  differs: 'Riêng.', ai_decided: ['Tên người.'], to_check: [],
  people: [{ name: 'Thư', gender: 'female', age: 28, role: 'main', about: 'A.' }], ...extra,
});
const three = (p, extra) => ({ request_note: '', created_at: '', directions: [1, 2, 3].map((i) => direction(p + i, extra)) });
let db = setupData();
const calls = [];
let finishAi = null;
const serveBook = async (url, opts = {}) => {
  const method = opts.method || 'GET';
  const body = opts.body ? JSON.parse(opts.body) : undefined;
  if (method !== 'GET') calls.push([method, url.replace('/api/books/7/book_setup', '.'), body]);
  if (method === 'PATCH') {
    const { question_answers: qa, chosen_direction: pick, keep_step: keep, ...rest } = body;
    Object.assign(db, rest);
    if ('author_text' in rest) db.idea_basis = rest.author_text;
    if (qa) db.question_rounds_json[qa.round_index].questions.forEach((q, i) => { q.answer = qa.answers[i]; });
    if (pick) db.chosen_direction_json = {
      ...pick, round_count: db.direction_rounds_json.length,
      ...db.direction_rounds_json[pick.round_index].directions[pick.direction_index],
    };
    if (keep) db.stale_steps = [];
  }
  if (/story_(questions|directions)$/.test(url)) {
    return new Promise((resolve) => {
      finishAi = async (changes, status = 200) => {
        Object.assign(db, changes, { ai_run: null });
        resolve(h.jsonRes(status, JSON.parse(JSON.stringify(db))));
        await h.tick(10);
        h.flushTimers(1000);
        await h.tick(10);
      };
    });
  }
  if (url.endsWith('/stop_ai')) db.ai_run = null;
  return h.jsonRes(method === 'POST' && url === '/api/book_setups' ? 201 : 200, JSON.parse(JSON.stringify(db)));
};
h.setFetch(serveBook);
const open = async (step = null) => { await h.ctx.renderBookSetupScreen(h.appRoot, 7, step); await h.tick(); };
// Điều hướng thật lưu chữ dở rồi dựng lại màn theo địa chỉ
h.ctx.navigateTo = async (hash) => {
  if (!(await vm.runInContext('_beforeLeaveGuard', h.ctx)())) return;
  h.win.location.hash = hash;
  const m = hash.match(/^#\\/book_setup\\/7(?:\\/(\\w+))?$/);
  if (m) h.ctx.renderBookSetupScreen(h.appRoot, 7, m[1] || null);
};
const press = async (text, root = h.appRoot) => {
  const found = btn(root, text);
  if (!found) throw new Error('Không có nút ' + text + ' trong: ' + root.textContent);
  found.click();
  await h.tick(12);
};
const fill = (id, text) => { const el = h.doc.getElementById(id); el.value = text; el.dispatch('input'); };
const choose = (pick) => { const el = h.doc.getElementById('bs-ask-' + pick); el.checked = true; el.dispatch('change'); };
const has = (text) => h.appRoot.textContent.includes(text);
// Hai nút rời màn phần nào cũng có, nên bài thử chỉ nhìn các nút còn lại
const isLeaving = (text) => ['Để đó, về Tủ sách', 'Vào viết luôn'].includes(text);
const buttons = () => h.appRoot.querySelectorAll('.foot-bar button').map((b) => b.textContent.trim()).filter((t) => !isLeaving(t));
const isLocked = () => h.appRoot.querySelectorAll('.stops button').every((b) => b.disabled || b.getAttribute('aria-current'));
"""
)


def _run(script: str) -> dict:
    return _run_ui_case(_PRELUDE + script)


def test_empty_idea_creates_one_book_then_shows_four_scenes() -> None:
    res = _run(
        """
        const out = {};
        await h.ctx.renderBookSetupScreen(h.appRoot);
        await h.tick();
        out.label = buttons().at(-1);
        const go = btn(h.appRoot, out.label);
        go.click(); go.click();
        await h.tick(12);
        out.calls = calls.map((c) => c.slice(0, 2));
        out.body = calls[0][2].allow_empty;
        out.wait = [ruleOf(), isLocked(), Boolean(btn(h.appRoot, 'Dừng'))];
        await finishAi({ question_rounds_json: [askRound([question('Cảnh')], { scenes: true, understood: '' })] });
        out.after = [ruleOf(), has('Chọn một cảnh'), h.appRoot.querySelectorAll('.bs-ask.scenes .ans-opt').length];
        out.aiPicked = h.doc.getElementById('bs-ask-ai').checked;
        choose(2);
        await press('Xong, gửi AI');
        out.sent = calls.slice(2);
        out.nextWait = ruleOf();
        console.log(JSON.stringify(out));
        """
    )
    assert res["label"] == "Tiếp: xem bốn cảnh gợi ý"
    assert res["calls"] == [["POST", "/api/book_setups"], ["POST", "./story_questions"]]
    assert res["body"] is True
    assert res["wait"] == ["wait_scenes", True, True]
    assert res["after"] == ["ask_scenes", True, 5]
    assert res["aiPicked"] is True
    assert res["sent"] == [
        ["PATCH", ".", {"question_answers": {"round_index": 0, "answers": [{"pick": 2, "text": ""}]}}],
        ["POST", "./story_questions", None],
    ]
    assert res["nextWait"] == "wait_questions"


def test_questions_one_by_one_keep_place_and_own_words() -> None:
    res = _run(
        """
        const out = {};
        db = setupData({ author_text: 'Ý', question_rounds_json: [askRound([question('Q1'), question('Q2', null, 3)])] });
        await open();
        out.first = [ruleOf(), has('Câu 1 trong 2'), buttons()];
        fill('bs-ask-text', 'Ý riêng');
        out.ownWords = h.doc.getElementById('bs-ask-ai').checked;
        fill('bs-ask-text', '');
        out.backToAi = h.doc.getElementById('bs-ask-ai').checked;
        choose(1);
        fill('bs-ask-text', 'Thêm chút.');
        await press('Câu tiếp');
        out.second = [has('Câu 2 trong 2'), has('Q1-L1. Thêm chút.'), buttons()];
        h.flushTimers(700);
        await h.tick(8);
        await open();
        out.reopened = has('Câu 2 trong 2');
        await press('Sửa');
        out.edited = [has('Câu 1 trong 2'), h.doc.getElementById('bs-ask-text').value, h.doc.getElementById('bs-ask-1').checked];
        await press('Đủ rồi, xem ba hướng truyện');
        out.last = calls.at(-1).slice(0, 2);
        out.answers = db.question_rounds_json[0].questions.map((q) => q.answer);
        console.log(JSON.stringify(out));
        """
    )
    assert res["first"] == ["ask", True, ["Về phần đã viết", "Câu tiếp"]]
    assert res["ownWords"] is False and res["backToAi"] is True
    assert res["second"] == [True, True, ["Câu trước", "Xong, gửi AI"]]
    assert res["reopened"] is True
    assert res["edited"] == [True, "Thêm chút.", True]
    assert res["last"] == ["POST", "./story_directions"]
    assert res["answers"] == [{"pick": 1, "text": "Thêm chút."}, None]


def test_second_round_ends_with_directions_and_mismatch_links_back() -> None:
    res = _run(
        """
        const out = {};
        const done = askRound([question('Q1', { pick: 0, text: '' }), question('Bỏ', { pick: 'ai', text: '' })]);
        db = setupData({ author_text: 'Ý', question_rounds_json: [done, askRound([question('R1')], { mismatch: 'Chỗ lệch.' })] });
        await open();
        out.foot = buttons();
        out.shows = [has('Q1-L0'), has('Để AI chọn giúp'), has('Chỗ lệch. Bạn đổi một trong hai')];
        await press('Đổi bối cảnh');
        out.idea = [h.win.location.hash, Boolean(h.doc.getElementById('bs-idea')), buttons().at(-1)];
        await press('Tiếp: xem câu AI hỏi');
        out.backToAsk = [has('AI hỏi bạn'), calls.length];
        db.question_rounds_json.push(askRound([], { mismatch: 'Lệch.' }));
        await open();
        out.clashOnly = [ruleOf(), buttons()];
        await press('Xem ba hướng truyện');
        out.calls = calls.map((c) => c[1]);
        console.log(JSON.stringify(out));
        """
    )
    assert res["foot"] == ["Về phần đã viết", "Xem ba hướng truyện"]
    assert res["shows"] == [True, True, True]
    assert res["idea"] == ["#/book_setup/7/idea", True, "Tiếp: xem câu AI hỏi"]
    assert res["backToAsk"] == [True, 0]
    assert res["clashOnly"] == ["ask_clash", ["Về phần đã viết", "Xem ba hướng truyện"]]
    assert res["calls"] == ["./story_directions"]


def test_wait_screen_follows_server_and_stops() -> None:
    """Mở lại lúc AI còn chạy thì thấy màn chờ; AI chuyển việc hay xong thì màn đổi theo; Dừng thì quay về."""
    res = _run(
        """
        const out = {};
        const second = async () => { h.flushTimers(1000); await h.tick(8); };
        db = setupData({ author_text: 'Ý', ai_run: { role: 'story_questions', scenes: false, started_at: new Date(Date.now() - 65000).toISOString() } });
        await open('idea');
        out.wait = [ruleOf(), h.appRoot.querySelector('.run-pill').textContent.startsWith('Đã chạy 1 phút 5 giây'), Boolean(h.doc.getElementById('bs-idea'))];
        db.ai_run = { role: 'story_directions', scenes: false, started_at: new Date().toISOString() };
        await second(); await second();
        out.switched = [ruleOf(), has('Phần 2 trong 6')];
        Object.assign(db, { ai_run: null, current_step: 'direction', direction_rounds_json: [three('A')] });
        await second(); await second();
        out.done = ruleOf();

        Object.assign(db, { ai_run: { role: 'story_directions', scenes: false, started_at: new Date().toISOString() } });
        await open();
        const toasts = [];
        h.ctx.showToast = (m) => toasts.push(m);
        await press('Dừng');
        out.stopped = [calls.at(-1)[1], ruleOf(), toasts.length];
        console.log(JSON.stringify(out));
        """
    )
    assert res["wait"] == ["wait_questions", True, False]
    assert res["switched"] == ["wait_directions", True]
    assert res["done"] == "direction_pick"
    assert res["stopped"] == ["./stop_ai", "direction_pick", 1]


def test_error_screen_retries_same_request_and_guides() -> None:
    res = _run(
        """
        const out = {};
        const err = (extra) => ({ role: 'story_questions', scenes: false, request_note: '', detail: 'chi tiết', code: null, params: null, error_kind: 'server_error', ...extra });
        db = setupData({ author_text: 'Ý' });
        await open();
        await press('Tiếp: AI hỏi thêm vài câu');
        await finishAi({ ai_error: err() }, 502);
        out.first = [ruleOf(), h.apiErrHost.hidden, has('Máy chủ của nhà cung cấp gặp lỗi.'), has('Chạy tiếp'), buttons()];
        await press('Thử lại');
        out.retry = [calls.at(-1)[1], ruleOf()];
        await finishAi({ ai_error: err({ scenes: true, error_kind: null, code: 'er_ai_not_set' }) }, 409);
        out.noAi = [Boolean(btn(h.appRoot, 'Mở Cài đặt')), buttons()];
        await press('Về phần đã viết');
        out.idea = Boolean(h.doc.getElementById('bs-idea'));

        db = setupData({ current_step: 'direction', direction_rounds_json: [three('A')], ai_error: err({ role: 'story_directions', request_note: 'Vui hơn.', code: 'bs_ai_incomplete', error_kind: null }) });
        await open();
        out.dir = [ruleOf(), has('AI trả lời dở dang.'), buttons()];
        await press('Thử lại');
        out.note = calls.at(-1);
        await finishAi({ ai_error: db.ai_error }, 502);
        await press('Xem các hướng đã có');
        out.old = ruleOf();
        console.log(JSON.stringify(out));
        """
    )
    assert res["first"] == [
        "error_questions", True, True, False, ["Về phần đã viết", "Bỏ qua phần hỏi, xem ba hướng truyện"],
    ]
    assert res["retry"] == ["./story_questions", "wait_questions"]
    assert res["noAi"] == [True, ["Về phần đã viết"]]
    assert res["idea"] is True
    assert res["dir"] == ["error_directions", True, ["Về phần đã viết", "Xem các hướng đã có"]]
    assert res["note"] == ["POST", "./story_directions", {"request_note": "Vui hơn."}]
    assert res["old"] == "direction_pick"


def test_choose_direction_names_book_and_asks_for_more() -> None:
    res = _run(
        """
        const out = {};
        const crumb = () => h.appRoot.querySelectorAll('.crumbs span').at(-1).textContent;
        db = setupData({ current_step: 'direction', direction_rounds_json: [three('A', { to_check: ['Nhớ lại.'] })] });
        await open();
        out.start = [ruleOf(), h.appRoot.querySelectorAll('.bs-dir').length, h.appRoot.querySelectorAll('.stops button').length];
        h.appRoot.querySelectorAll('.bs-dir button').filter((b) => b.textContent === 'Chọn hướng này')[1].click();
        out.picked = [ruleOf(), h.appRoot.querySelectorAll('.bs-dir').length, h.doc.getElementById('bs-dir-name').value, crumb(),
          h.appRoot.querySelectorAll('.bs-dir-read').map((e) => e.textContent.includes('Kiểm tra lại 1 điều'))];
        fill('bs-dir-note', 'Thêm mưa.');
        h.flushTimers(700);
        await h.tick(8);
        out.saved = calls.map((c) => c[2]);
        const name = h.doc.getElementById('bs-dir-name');
        name.value = ' '; name.dispatch('input'); name.dispatch('blur');
        out.blankName = name.value;
        fill('bs-dir-name', 'Tên tôi');
        h.appRoot.querySelectorAll('.bs-dir button').find((b) => b.textContent === 'Chọn hướng này').click();
        out.ownName = [h.doc.getElementById('bs-dir-name').value, h.doc.getElementById('bs-dir-note').value, crumb()];

        await press('Xin ba hướng khác');
        fill('bs-dir-request', 'Vui hơn.');
        await press('Xin ba hướng khác');
        out.more = [calls.at(-1), calls.at(-2)[2]];
        await finishAi({ direction_rounds_json: [...db.direction_rounds_json, three('B')] });
        out.second = [has('B1'), has('Bạn đang chọn "A1" ở lần trước.')];
        await press('Ba hướng lần trước');
        out.back = [has('Đã chọn'), h.appRoot.querySelectorAll('.bs-dir.picked').length];
        console.log(JSON.stringify(out));
        """
    )
    assert res["start"] == ["direction_pick", 3, 6]
    assert res["picked"] == ["direction_chosen", 3, "A2", "A2", [True]]
    pick = {"round_index": 0, "direction_index": 1}
    assert res["saved"] == [{"chosen_direction": pick, "author_note": "Thêm mưa.", "title": "A2"}]
    assert res["blankName"] == "A2"
    assert res["ownName"] == ["Tên tôi", "Thêm mưa.", "Tên tôi"]
    assert res["more"] == [
        ["POST", "./story_directions", {"request_note": "Vui hơn."}],
        {"chosen_direction": {"round_index": 0, "direction_index": 0}, "title": "Tên tôi"},
    ]
    assert res["second"] == [True, True]
    assert res["back"] == [True, 1]


def test_idea_changed_after_directions() -> None:
    """Sửa ý thì báo hướng cũ và cho giữ; hỏi lại theo ý mới thì màn hỏi không bị ba hướng che mất."""
    res = _run(
        """
        const out = {};
        db = setupData({ author_text: 'y1', current_step: 'direction', direction_rounds_json: [three('A')], stale_steps: ['direction'] });
        await open();
        out.note = has('Bạn đã sửa ý tưởng hoặc câu trả lời');
        await press('Vẫn dùng các hướng này');
        out.kept = [calls.at(-1)[2], has('Bạn đã sửa ý tưởng hoặc câu trả lời')];

        await open('idea');
        out.same = [ruleOf(), buttons().at(-1)];
        type('Ý khác');
        out.changed = [ruleOf(), buttons().at(-1)];
        db.stale_steps = ['direction'];
        await press('Tiếp: AI hỏi thêm vài câu');
        out.calls = calls.slice(-2).map((c) => c[1]);
        await finishAi({ question_rounds_json: [askRound([question('N1')], { basis: 'Ý khác' })] });
        out.asks = [ruleOf(), has('N1'), buttons()];
        choose(0);
        await press('Xem ba hướng truyện');
        out.last = [ruleOf(), calls.at(-1)[0], has('Bạn đã sửa ý tưởng hoặc câu trả lời')];
        await open();
        out.answered = ruleOf();
        console.log(JSON.stringify(out));
        """
    )
    assert res["note"] is True
    assert res["kept"] == [{"keep_step": "direction"}, False]
    assert res["same"] == ["idea_done", "Tiếp: xem ba hướng truyện"]
    assert res["changed"] == ["idea_written", "Tiếp: AI hỏi thêm vài câu"]
    assert res["calls"] == [".", "./story_questions"]
    assert res["asks"] == ["ask", True, ["Về phần đã viết", "Xem ba hướng truyện"]]
    assert res["last"] == ["direction_pick", "PATCH", True]
    assert res["answered"] == "direction_pick"


def test_later_line_shows_only_when_a_person_has_one() -> None:
    res = _run(
        """
        const person = (extra) => ({ name: 'Thư', gender: 'female', age: 28, role: 'main', about: 'A.', ...extra });
        const seen = [];
        for (const extra of [{ later: 'Gặp {n} $& <b>Lợi</b>.' }, { later: '' }, {}]) {
          db = setupData({ current_step: 'direction', direction_rounds_json: [three('A', { people: [person(extra)] })] });
          await open();
          await press('Đọc kỹ hơn');
          seen.push(h.appRoot.querySelectorAll('.bs-dir-read li').map((li) => li.textContent).find((t) => t.startsWith('Thư')));
        }
        console.log(JSON.stringify(seen));
        """
    )
    assert res == ["Thư, 28 tuổi. A. Về sau: Gặp {n} $& <b>Lợi</b>.", "Thư, 28 tuổi. A.", "Thư, 28 tuổi. A."]


def test_ai_text_is_shown_as_plain_text() -> None:
    res = _run(
        """
        const evil = '<img src=x onerror=1>';
        // Con thuyền, hoa đăng của khúc sông là ảnh của app
        const imgs = () => h.appRoot.querySelectorAll('img').filter((img) => !img.dataset.prop).length;
        db = setupData({ author_text: 'Ý', question_rounds_json: [askRound([question(evil)], { understood: evil, mismatch: evil })] });
        await open();
        const ask = [imgs(), h.appRoot.textContent.split(evil).length - 1];
        db = setupData({ current_step: 'direction', direction_rounds_json: [three(evil, { premise: evil, ai_decided: [evil] })] });
        await open();
        await press('Đọc kỹ hơn');
        console.log(JSON.stringify({ ask, dir: [imgs(), has(evil + '1')] }));
        """
    )
    assert res["ask"][0] == 0 and res["ask"][1] >= 3
    assert res["dir"] == [0, True]


def test_shelf_reports_setup_work_and_refreshes() -> None:
    res = _run(
        """
        const out = {};
        const wait = (kind, extra = {}) => setupRow(7, { title: 'Nhà cũ', current_step: 'direction', waiting_item: { kind, started_at: null }, ...extra });
        let rows = [];
        let reads = 0;
        h.setFetch(async (url) => {
          if (url === '/api/providers') return h.jsonRes(200, ready);
          reads += 1;
          return h.jsonRes(200, { books: [], setup_books: rows, trashed_books: [] });
        });
        const show = async () => { h.win.location.hash = '#/shelf'; await h.ctx.renderShelfScreen(h.appRoot, { trash: false }); await h.tick(8); };
        const next = () => [ruleOf(), h.appRoot.querySelector('.next-text').textContent, (h.appRoot.querySelector('.next button') || {}).textContent || ''];
        const line = () => h.appRoot.querySelector('.bk-n').className + '|' + h.appRoot.querySelector('.bk-n').textContent;
        rows = [wait('directions_error')]; await show(); out.error = [next(), line()];
        rows = [wait('questions_waiting')]; await show(); out.waiting = [next(), line()];
        rows = [wait('direction_chosen')]; await show(); out.chosen = [next(), line()];
        rows = [wait('directions_running', { waiting_item: { kind: 'directions_running', started_at: new Date(Date.now() - 48000).toISOString() } })];
        await show(); out.running = [next(), line()];
        h.appRoot.querySelectorAll('.bk-a button')[1].click();
        h.doc.getElementById('ui-menu').querySelectorAll('button').at(-1).click();
        await h.tick(4);
        out.trash = h.dialog.textContent.includes('AI đang chạy cho cuốn này sẽ dừng lại.');
        // Đang mở hộp thì chỗ theo dõi chung vẫn hỏi, nhưng Tủ sách không vẽ lại
        const drawn = h.appRoot.querySelector('.bk-n');
        rows = [wait('directions_waiting')];
        for (let i = 0; i < 4; i += 1) { h.flushTimers(2000); await h.tick(6); }
        out.quietWhileOpen = h.appRoot.querySelector('.bk-n') === drawn;
        btn(h.dialog, 'Thôi').click();
        await h.tick(4);
        for (let i = 0; i < 2; i += 1) { h.flushTimers(2000); await h.tick(8); }
        out.after = ruleOf();
        const readsDone = reads;
        for (let i = 0; i < 4; i += 1) { h.flushTimers(2000); await h.tick(6); }
        out.stopsReading = reads === readsDone;
        console.log(JSON.stringify(out));
        """
    )
    assert res["error"] == [
        ["setup_error", "Nhà cũ: AI chưa đưa được ba hướng truyện. Những gì bạn đã viết vẫn còn nguyên.", "Mở để thử lại"],
        "bk-n err|AI chưa đưa được ba hướng truyện",
    ]
    assert res["waiting"] == [
        ["setup_waiting", "Nhà cũ: AI có vài câu muốn hỏi bạn.", "Làm tiếp"], "bk-n wait|AI có vài câu muốn hỏi bạn",
    ]
    assert res["chosen"][0][1] == "Nhà cũ: đã chọn hướng truyện, chưa dựng thế giới."
    assert res["chosen"][1].startswith("bk-n muted|")
    assert res["running"][0] == [
        "setup_running", "Nhà cũ: AI đang nghĩ ba hướng truyện. Bạn làm việc khác cũng được, xong thì app báo ở đây.", "",
    ]
    assert res["running"][1].startswith("bk-n going|AI đang nghĩ ba hướng truyện, đã chạy 4")
    assert res["trash"] is True
    assert res["quietWhileOpen"] is True
    assert res["after"] == "setup_waiting"
    assert res["stopsReading"] is True
