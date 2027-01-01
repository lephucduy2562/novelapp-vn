"""8c.7: màn Duyệt dàn ý giữ chỗ đã sửa qua các lần tải trang, duyệt hỏng, dừng hỏng, và luôn có lối đi tiếp."""

from pathlib import Path

import pytest

from tests.test_ui_writing_8b6 import _run_node, _seed_server_data

_SETUP = """
const D = __DATA__, RUN = D.ch2Runs[0], KEY = 'novelapp_outline_draft_' + RUN.id, STEP = D.ch2StepDetail.id;
const fail = {}, posts = [], out = {};
let runs = [RUN], terms = [];
const reply = (status, body) => ({ ok: status < 400, status, json: async () => body });
const h = createHarness({
  initialStorage: D.storage || {},
  onFetch: async (url, o = {}) => {
    const m = (o.method || 'GET').toUpperCase(), key = m + ' ' + url;
    if (m === 'POST') posts.push([url, o.body ? JSON.parse(o.body) : null]);
    if (fail[key] === 'mất mạng') throw new TypeError('Failed to fetch');
    if (fail[key]) return reply(fail[key], { detail: 'hỏng', code: 'x' });
    if (m === 'POST' && url.endsWith('/approve_outline')) { runs = [{ ...RUN, status: 'briefing' }]; return reply(200, runs[0]); }
    if (m === 'POST' && url.endsWith('/stop')) { runs = [{ ...RUN, status: 'error' }]; return reply(200, runs[0]); }
    if (key === 'POST /api/writing_runs') { runs = [{ ...RUN, id: 999, status: 'outlining' }, { ...RUN, status: 'error' }]; return reply(200, runs[0]); }
    if (url === `/api/chapters/${D.ch2.id}`) return reply(200, D.ch2);
    if (url === `/api/chapters/${D.ch2.id}/writing_runs`) return reply(200, runs);
    if (url === `/api/writing_steps?chapter_id=${D.ch2.id}`) return reply(200, D.ch2Steps);
    if (url.startsWith('/api/writing_steps/')) return reply(200, D.ch2StepDetail);
    if (url === `/api/books/${D.book.id}`) return reply(200, D.book);
    if (url === `/api/books/${D.book.id}/characters`) return reply(200, D.characters);
    if (url === `/api/books/${D.book.id}/plot_threads`) return reply(200, D.threads);
    if (url === `/api/books/${D.book.id}/story_facts`) return reply(200, D.facts);
    if (url === `/api/books/${D.book.id}/address_terms`) return reply(200, terms);
    if (url === `/api/chapters/${D.ch2.id}/chapter_context`) return reply(200, D.ch2Context);
    if (url === `/api/books/${D.book.id}/overview`) return reply(200, D.overview);
    if (key === 'GET /api/writing_runs') return reply(200, runs);
    if (url.includes('/address_suggestions')) return reply(200, D.hints || { suggestions: [] });
    return reply(200, []);
  },
});
const box = h.doc.createElement('div'), done = [];
box.className = 'outline-screen';
h.appRoot.appendChild(box);
const open = async () => { await h.ctx.renderOutlineReview(box, D.ch2.id, null, { onDone: (why) => done.push(why) }); await h.flush(6); };
const btn = (text, root = box) => root.querySelectorAll('button').find((b) => b.textContent.trim() === text);
const goal = () => box.querySelector('.ol-goal-t').textContent;
const editGoal = (text) => { box.querySelector('#ol-pen-goal').click(); box.querySelector('#outline-goal-input').value = text; };
const saveGoal = (text) => { editGoal(text); btn('Lưu').click(); };
const pickRedo = async () => {
  box.querySelector('#ol-ask-ai').click();
  h.menu.querySelectorAll('button').find((b) => b.textContent.startsWith('Lập lại dàn ý…')).click();
  h.dialog.querySelector('#ol-redo-direction').value = 'Hướng mới';
  btn('Lập lại dàn ý', h.dialog).click();
};
const approve = async () => {
  btn('Duyệt và viết').click(); await h.flush(4);
  btn('Vẫn duyệt và viết', h.dialog)?.click(); await h.flush(8);
};
const fillBeats = async () => {
  for (const [i, j] of [[0, 1], [1, 0]]) {
    box.querySelector(`[data-ol-edit-scene="${i}"]`).click();
    box.querySelector(`#outline-beat-outcome-${i}-${j}`).value = 'Có kết quả.';
    btn('Lưu cảnh').click(); await h.flush(4);
  }
};
"""


@pytest.fixture
def screen(tmp_path: Path):
    data = _seed_server_data(tmp_path)

    def run(script: str, **extra) -> dict:
        return _run_node(_SETUP + script + "\nconsole.log(JSON.stringify(out));", {**data, **extra})

    return run


def test_saved_edits_and_proposal_choices_survive_a_reload(screen) -> None:
    out = screen(
        """
        await open();
        saveGoal('Đích mới');
        box.querySelector('#ol-pen-time').click();
        box.querySelector('#outline-gap-days').value = '4';
        box.querySelector('#outline-gap-certainty').value = 'approximate';
        btn('Lưu').click();
        const take = box.querySelector('#ol-take-fact-0'); take.checked = false; take.dispatchEvent({ type: 'change' });
        const way = box.querySelector('#ol-take-char-0'); way.value = 'no'; way.dispatchEvent({ type: 'change' });
        out.draft = JSON.parse(h.storage.get(KEY));
        await open();
        out.goal = goal(); out.gap = box.querySelector('.ol-gap').textContent;
        out.fact = box.querySelector('#ol-take-fact-0').checked; out.way = box.querySelector('#ol-take-char-0').value;
        out.unsaved = h.ctx.hasUnsavedOutline(); out.step = STEP;
        """
    )
    assert out["draft"]["step_id"] == out["step"]
    assert out["draft"]["outline"]["time_plan"]["certainty"] == "approximate"
    assert (out["goal"], out["fact"], out["way"], out["unsaved"]) == ("Đích mới", False, "no", False)
    assert "4 ngày (ước chừng)" in out["gap"]


def test_draft_of_an_older_outline_or_a_broken_one_is_ignored(screen) -> None:
    out = screen(
        """
        await open(); const original = goal();
        saveGoal('Bản sửa của dàn ý cũ');
        const draft = JSON.parse(h.storage.get(KEY));
        h.storage.set(KEY, JSON.stringify({ ...draft, step_id: STEP + 1 })); await open(); out.other = goal() === original;
        h.storage.set(KEY, '{hỏng'); await open(); out.broken = goal() === original;
        """
    )
    assert out == {"other": True, "broken": True}


def test_full_browser_storage_is_shown_and_asked_about_before_leaving(screen) -> None:
    out = screen(
        """
        await open();
        const keep = h.win.localStorage.setItem;
        h.win.localStorage.setItem = () => { throw new Error('đầy'); };
        saveGoal('Chưa cất được');
        out.mark = box.querySelector('#ol-save').textContent; out.unsaved = h.ctx.hasUnsavedOutline(); out.goal = goal();
        const leaving = h.ctx.confirmLeaveOutline(); await h.flush(2);
        out.asked = h.dialog.textContent; btn('Ở lại sửa', h.dialog).click(); out.left = await leaving;
        await fillBeats(); fail[`POST /api/writing_runs/${RUN.id}/approve_outline`] = 500;
        await approve(); out.refused = goal();
        h.win.localStorage.setItem = keep;
        btn('Lưu lại').click(); out.after = [h.ctx.hasUnsavedOutline(), h.storage.has(KEY)];
        """
    )
    assert "Chưa lưu được" in out["mark"]
    assert (out["unsaved"], out["goal"], out["left"]) == (True, "Chưa cất được", False)
    assert "Chữ chưa lưu sẽ mất" in out["asked"]
    assert out["refused"] == "Chưa cất được"
    assert out["after"] == [False, True]


def test_half_typed_edit_is_asked_about_and_kept_through_a_redraw(screen) -> None:
    out = screen(
        """
        await open();
        box.querySelector('#ol-pen-goal').click(); out.untouched = h.ctx.hasUnsavedOutline();
        box.querySelector('#outline-goal-input').value = 'gõ dở'; out.typed = h.ctx.hasUnsavedOutline();
        out.pens = box.querySelectorAll('[data-ol-edit-scene]').length; out.approve = Boolean(btn('Duyệt và viết'));
        box.querySelectorAll('button').find((b) => b.textContent.startsWith('Xem chi tiết cảnh')).click();
        out.kept = box.querySelector('#outline-goal-input').value;
        btn('Thôi').click(); out.cancelled = h.ctx.hasUnsavedOutline(); out.stored = h.storage.has(KEY);
        """
    )
    assert out == {
        "untouched": False, "typed": True, "pens": 0, "approve": False,
        "kept": "gõ dở", "cancelled": False, "stored": False,
    }


def test_failed_approval_keeps_the_screen_and_success_forgets_the_draft(screen) -> None:
    out = screen(
        """
        await open(); saveGoal('Đích mới'); await fillBeats();
        const url = `/api/writing_runs/${RUN.id}/approve_outline`;
        fail['POST ' + url] = 500; await approve();
        out.failed = [goal(), h.storage.has(KEY), btn('Duyệt và viết').disabled, done.length];
        fail['POST ' + url] = 'mất mạng'; await approve(); out.offline = [goal(), h.storage.has(KEY)];
        delete fail['POST ' + url]; await approve();
        const bodies = posts.filter(([u]) => u === url).map(([, b]) => JSON.stringify(b));
        out.same = new Set(bodies).size === 1 && bodies.length === 3; out.goal = JSON.parse(bodies[2]).outline.chapter_goal; out.after = [h.storage.has(KEY), done, h.ctx.hasUnsavedOutline()];
        """
    )
    assert out["failed"] == ["Đích mới", True, False, 0]
    assert out["same"] is True and out["goal"] == "Đích mới"
    assert out["offline"] == ["Đích mới", True]
    assert out["after"] == [False, ["approved"], False]


def test_redo_shows_progress_and_a_failed_stop_keeps_the_edits(screen) -> None:
    out = screen(
        """
        await open(); saveGoal('Đích mới');
        const stop = `POST /api/writing_runs/${RUN.id}/stop`;
        fail[stop] = 500; await pickRedo(); await h.flush(10); out.kept = goal();
        delete fail[stop]; await pickRedo(); out.now = box.textContent; await h.flush(10);
        out.running = box.textContent; out.done = done.slice(); out.stored = h.storage.has(KEY);
        btn('Mở trang viết').click(); out.last = done.at(-1);
        runs = [{ ...RUN, id: 999, status: 'error' }]; h.ctx.refreshOutlineReview(); await h.flush(6); out.broken = done.at(-1);
        """
    )
    assert out["kept"] == "Đích mới"
    assert "AI đang lập lại dàn ý chương 2" in out["now"] and "AI đang lập lại dàn ý chương 2" in out["running"]
    assert (out["done"], out["stored"], out["last"], out["broken"]) == (["redo"], False, "open_editor", "redo_failed")


def test_load_error_and_unreadable_outline_always_offer_a_way_on(screen) -> None:
    out = screen(
        """
        const url = `GET /api/books/${D.book.id}/plot_threads`;
        fail[url] = 500; await open(); out.error = box.textContent;
        delete fail[url]; btn('Tải lại').click(); await h.flush(8); out.loaded = Boolean(goal());
        D.ch2StepDetail.output_text = 'không phải JSON'; D.ch2StepDetail.gate_results_json = [];
        await open(); out.buttons = box.querySelectorAll('button').map((b) => b.textContent.trim());
        """
    )
    assert "Chưa tải được dàn ý" in out["error"]
    assert out["loaded"] is True
    assert out["buttons"] == ["Mở trang viết", "Lập lại dàn ý…"]


def test_notes_are_one_line_until_opened_and_pair_hints_show_both_ways(screen) -> None:
    out = screen(
        """
        const [a, b] = D.characters.map((c) => 'C-' + c.id);
        const outline = JSON.parse(D.ch2StepDetail.output_text); outline.scenes[0].present = [a, b];
        D.ch2StepDetail.output_text = JSON.stringify(outline);
        await open(); const text = () => box.querySelector('.ol-notes').textContent;
        out.closed = text(); box.querySelector('#ol-notes-toggle').click(); out.open = text();
        out.set = box.querySelectorAll('.ol-pairs button').length;
        """,
        hints={"suggestions": [{"self_term": "em", "listener_term": "anh"}], "age_fallback": True},
    )
    assert "chưa có xưng hô" in out["closed"] and "xưng “em”" not in out["closed"]
    assert out["open"].count("xưng “em”") == 2
    assert out["set"] == 1


def test_accepted_proposal_without_a_name_opens_that_row_and_sends_nothing(screen) -> None:
    out = screen(
        """
        await open(); await fillBeats();
        box.querySelector('#ol-prop-fact-0').click();
        const label = box.querySelector('#outline-fact-label-0'); label.value = ' '; label.dispatchEvent({ type: 'input' });
        box.querySelector('#ol-prop-close-act').click();
        await approve();
        out.open = box.querySelector('#ol-prop-fact-0').getAttribute('aria-expanded');
        out.alert = box.querySelector('#ol-props [role="alert"]').textContent; out.posts = posts.length;
        """
    )
    assert out["open"] == "true" and out["posts"] == 0
    assert "phải có tên và nội dung" in out["alert"]


def test_setting_a_pair_from_the_notes_only_updates_the_notes(screen) -> None:
    out = screen(
        """
        const [x, y] = D.characters;
        const outline = JSON.parse(D.ch2StepDetail.output_text); outline.scenes[0].present = ['C-' + x.id, 'C-' + y.id];
        D.ch2StepDetail.output_text = JSON.stringify(outline);
        await open(); saveGoal('Đích mới');
        h.ctx._charAddressForm = async (a, from, to) => {
          out.args = [a.book === `/api/books/${D.book.id}`, a.latest, from.id !== to.id];
          terms = [{ speaker_character_id: from.id, listener_character_id: to.id, self_term: 'em', listener_term: 'anh', valid_to_day: null }];
          await a.reload();
        };
        box.querySelector('#ol-notes-toggle').click(); out.before = box.querySelectorAll('.ol-pairs li').length;
        box.querySelector('.ol-pairs button').click(); await h.flush(8);
        out.after = box.querySelectorAll('.ol-pairs li').length; out.goal = goal();
        """
    )
    assert out == {"args": [True, 0, True], "before": 1, "after": 0, "goal": "Đích mới"}


def test_author_can_step_over_to_the_chapter_and_come_back(screen) -> None:
    out = screen(
        """
        h.win.scrollTo = () => {};
        await h.ctx.renderEditorScreen(h.appRoot, D.ch2.id); await h.flush(8);
        const shell = h.appRoot.querySelector('.w-screen'), page = h.appRoot.querySelector('.outline-screen');
        const showing = () => (page.hidden ? 'chapter' : 'outline') + (shell.hidden === page.hidden ? ' both' : '');
        out.start = showing();
        page.querySelector('#ol-pen-goal').click(); page.querySelector('#outline-goal-input').value = 'gõ dở';
        page.querySelectorAll('a').find((a) => a.textContent === 'Chương 2').click(); out.aside = showing();
        await h.advanceTimers(6000); await h.flush(6); out.later = showing();
        shell.querySelectorAll('button').find((b) => b.textContent === 'Duyệt dàn ý').click(); out.back = showing();
        out.kept = page.querySelector('#outline-goal-input').value;
        """
    )
    assert out == {"start": "outline", "aside": "chapter", "later": "chapter", "back": "outline", "kept": "gõ dở"}


def test_untouched_outline_is_sent_back_as_the_ai_wrote_it(screen) -> None:
    """Kết quả mong đợi này đúng cả với màn duyệt trước 8c.7 (chạy trên mã 54f8465)."""
    out = screen(
        """
        const outline = JSON.parse(D.ch2StepDetail.output_text);
        for (const scene of outline.scenes) for (const beat of scene.beats) { beat.mode = 'fixed'; beat.outcome = beat.outcome || 'Xong.'; }
        D.ch2StepDetail.output_text = JSON.stringify(outline);
        await open(); await approve();
        out.sent = posts.at(-1)[1]; out.original = outline;
        """
    )
    sent, original = out["sent"], out["original"]
    proposals = sent["outline"].pop("proposals")
    original.pop("proposals")
    assert sent["outline"] == original
    assert proposals["new_threads"] == [
        {"title": "Món nợ thóc", "question": "Trả bằng gì?", "level": "sub", "stakes": "medium"}
    ]
    assert proposals["closes_act"] is True
    assert {k: v for k, v in sent.items() if k != "outline"} == {
        "accepted_new_characters": ["Ông Cả"],
        "linked_new_characters": {},
        "accepted_new_threads": ["Món nợ thóc"],
        "accepted_new_debts": ["Đèn bão"],
        "accepted_new_facts": ["Đêm cha mất"],
    }
