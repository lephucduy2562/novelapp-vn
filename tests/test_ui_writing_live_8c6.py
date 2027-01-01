"""Cảnh AI viết 8c.6 (web/js/writing_live.js): câu trên màn khớp với chữ đã vào chương hay chưa, nối lại không lặp chữ,
mở và quay về đúng nơi, rời cảnh không dừng lượt viết."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.test_fixes_8b11 import _run

_WEB = Path(__file__).resolve().parents[1] / "web"

_TOOLS = r"""
vm.runInContext(fs.readFileSync(path.join(REPO_ROOT, 'web/js/writing_live.js'), 'utf8'), h.ctx);
const RUN = 77, LIVE = `#/writing_runs/${RUN}/live`, RUNS = '/api/writing_runs', ONE = `${RUNS}/${RUN}`;
const EDIT = `#/chapters/${C1}/edit`, STEPS = `/api/writing_steps?chapter_id=${C1}`;
replies[`/api/writing_steps?book_id=${B}`] = [];
/* máy chủ: calls ghi mọi lệnh đổi dữ liệu; missing là các đường trả 404 */
const calls = [], missing = new Set(), base = h.win.fetch;
h.win.fetch = async (url, o = {}) => {
  if (o.method && o.method !== 'GET') calls.push(`${o.method} ${url}`);
  if (missing.has(url)) return reply(404, { detail: 'không có', code: 'er_not_found' });
  if (o.method === 'POST' && url === `${ONE}/resume`) return new Promise(() => {});
  return base(url, o);
};
const streams = [];
h.win.EventSource = class {
  constructor(url) { this.url = url; this.on = {}; this.closed = false; streams.push(this); }
  addEventListener(name, fn) { this.on[name] = fn; }
  close() { this.closed = true; }
  send(name, data = {}) { if (!this.closed) (this.on[name] || this.onmessage)({ data: JSON.stringify(data) }); }
};
const stream = () => streams.filter((s) => !s.closed).at(-1);
/* mục lịch sử của trình duyệt: mỗi lần đổi đường dẫn là một mục mới, state trống */
const entries = [{ hash: '', state: null }];
let at = 0, isBack = false;
h.win.addEventListener('hashchange', () => {
  if (isBack) return;
  if (entries[at].hash !== curHash) { entries.splice(at + 1); entries.push({ hash: curHash, state: null }); at += 1; }
});
h.win.history = {
  get state() { return entries[at].state; },
  replaceState(state, _t, url) { entries[at].state = JSON.parse(JSON.stringify(state)); if (url) entries[at].hash = url; },
  pushState() {},
  back() { at -= 1; isBack = true; h.win.location.hash = entries[at].hash; isBack = false; },
};
h.win.scrollTo = (x) => { h.win.scrollY = typeof x === 'object' ? x.top : 0; };
h.win.scrollBy = () => {};

const runAs = (status, more = {}) => makeRun(C1, 1, status, { error: '', failed_status: null, ...more });
/* đặt lượt viết trên máy chủ; isLatest = false là chương đã có lượt mới hơn */
const setRun = (status, more, isLatest = true) => {
  const run = runAs(status, more);
  replies[ONE] = run;
  replies[RUNS] = isLatest && status !== 'done' ? [run] : [];
};
const failed = (step, kind, more = {}) => ['error', { failed_status: step, error_kind: kind, error: 'Hỏng.', ...more }];
const stopped = (step) => failed(step, 'stopped', { error_code: 'ai_err_stopped' });
const one = (s) => h.appRoot.querySelector(s);
const screen = () => ({
  title: one('.live-head h1').textContent,
  detail: one('.live-count').textContent,
  note: one('.live-foot-note').textContent,
  stages: one('.live-steps').querySelectorAll('li').map((li) => (li.getAttribute('aria-current') ? '>' : { 'is-done': '+', 'is-failed': '!' }[li.className] || '-')).join(''),
  buttons: one('.live-actions').querySelectorAll('button').map((b) => b.textContent),
  text: one('.live-text').textContent,
});
const tick = async (ms = 1600) => { await h.advanceTimers(ms); await h.flush(20); };
replies[STEPS] = [];
"""


def _go(tmp_path: Path, script: str, **extra) -> dict:
    return _run(tmp_path, _TOOLS + script, **extra)


_SAVED = "Chữ đã vào chương 1."
_NOT_SAVED = "Chữ ở trên chỉ để xem, chưa vào chương 1."


def test_every_stop_and_error_says_where_the_text_is(tmp_path: Path) -> None:
    """Dừng, lỗi ở từng bước: câu cuối tờ giấy nói đúng chữ đã vào chương hay chưa, tiêu đề nói đúng nguyên nhân."""
    out = _go(
        tmp_path,
        """
        const cases = {
          stop_draft: stopped('drafting'),
          cut: failed('drafting', 'stream_gap_timeout'),
          gateway: failed('drafting', 'gateway_cut'),
          auth: failed('drafting', 'auth_error'),
          short_twice: failed('drafting', 'truncated_output', { error_code: 'run_draft_cut' }),
          mid_sentence: failed('drafting', null, { error_code: 'run_draft_mid_sentence' }),
          short_after_restart: failed('drafting', null, { error: 'Chương vẫn bị cắt. Bản đã viết được lưu thành phiên bản AI; bấm Chạy tiếp để viết lại.' }),
          server_off: failed('drafting', null, { interrupted_at_startup: true }),
          stop_outline: stopped('outlining'),
          stop_brief: stopped('briefing'),
          stop_refine: stopped('refining'),
          stop_chron: stopped('summarizing'),
          stop_ledger: stopped('updating_state'),
          old_draft: failed('drafting', 'auth_error', { draft_chapter_version_id: V1 }),
        };
        const out = {};
        for (const [name, [status, more]] of Object.entries(cases)) {
          setRun(status, more);
          await go(LIVE);
          const s = stream();
          if (s) {
            s.send('state', { stage: 'done', elapsed_ms: 9000, first_token_ms: 1500 });
            s.send('message', { text: 'Chữ vừa nhận.' });
            s.send('done');
            await h.flush(20);
          }
          out[name] = screen();
          await go('#/shelf');
        }
        console.log(JSON.stringify(out));
        """,
    )
    saved = {k for k, s in out.items() if s["note"].startswith(_SAVED)}
    assert saved == {"short_twice", "mid_sentence", "short_after_restart", "stop_refine", "stop_chron", "stop_ledger"}
    assert {k for k, s in out.items() if s["note"] == _NOT_SAVED} == {
        "stop_draft", "cut", "gateway", "auth", "server_off", "old_draft",
    }
    assert {k for k, s in out.items() if s["note"] == ""} == {"stop_outline", "stop_brief"}
    assert {k for k, s in out.items() if s["title"] == "AI ngừng gửi chữ giữa chừng."} == {"cut", "gateway"}
    assert out["stop_draft"]["title"] == "Bạn đã dừng lượt viết chương 1 ở bước Viết chương."
    assert "vì app tắt" in out["server_off"]["title"]
    assert all("viết xong" not in s["title"] for s in out.values())
    assert all(s["buttons"] == ["Chạy tiếp", "Về Lần gọi AI"] for s in out.values())
    stages = {k: out[k]["stages"] for k in ("stop_outline", "stop_draft", "stop_refine", "stop_chron", "stop_ledger")}
    assert stages == {
        "stop_outline": "----", "stop_draft": "+!--", "stop_refine": "++!-", "stop_chron": "+++!", "stop_ledger": "+++!",
    }


def test_run_from_first_word_to_ledger(tmp_path: Path) -> None:
    """Đi hết lượt viết: chờ, nhận, viết lại từ đầu, sửa văn, ghi sổ, xong. Lời "đã viết xong" chỉ có khi lượt done."""
    out = _go(
        tmp_path,
        """
        setLedger({ current_chapter_version_id: V2, summarized_chapter_version_id: V2 }, { work_count: 0 });
        const seen = [];
        setRun('briefing');
        await go(LIVE);
        seen.push(screen());
        const noStream = streams.length;
        setRun('drafting');
        await tick();
        const s = stream();
        s.send('state', { stage: 'waiting_first', elapsed_ms: 2000, first_token_ms: null });
        seen.push(screen());
        s.send('state', { stage: 'receiving', elapsed_ms: 5000, first_token_ms: 1500, scene_index: 1, scene_count: 3 });
        s.send('message', { text: 'Bản cũ hỏng' });
        s.send('reset');
        s.send('state', { stage: 'receiving', elapsed_ms: 6000, first_token_ms: 1500, scene_index: 2, scene_count: 3 });
        s.send('message', { text: 'Chữ mới ' });
        s.send('message', { text: 'chuẩn rồi.' });
        seen.push(screen());
        setRun('refining', { draft_chapter_version_id: V1 });
        s.send('state', { stage: 'done', elapsed_ms: 8000, first_token_ms: 1500 });
        s.send('done');
        await h.flush(20);
        seen.push(screen());
        setRun('summarizing');
        await tick();
        seen.push(screen());
        setRun('updating_state');
        await tick();
        seen.push(screen());
        replies[STEPS] = [
          { writing_run_id: RUN, role: 'draft', elapsed_ms: 60000 }, { writing_run_id: RUN, role: 'draft', elapsed_ms: 12000 },
          { writing_run_id: RUN, role: 'refine', elapsed_ms: 99000 }, { writing_run_id: 5, role: 'draft', elapsed_ms: 99000 },
        ];
        setRun('done');
        await tick();
        seen.push(screen());
        const asked = streams.length;
        await tick(60000);
        console.log(JSON.stringify({ seen, noStream, asked, after: streams.length, v1: __DATA__.ch1V1.content, v2: __DATA__.ch1V2.content }));
        """,
    )
    brief, waiting, receiving, refining, chron, ledger, done = out["seen"]
    assert out["noStream"] == 0
    assert [s["stages"] for s in out["seen"]] == ["----", ">---", "+>--", "++>-", "+++>", "+++>", "++++"]
    assert brief["note"] == ""
    assert waiting["detail"].startswith("Đang chờ chữ đầu, đã 2")
    assert waiting["note"].startswith("Đây là bản đang nhận, chưa phải chữ của chương.")
    assert receiving["text"] == "Chữ mới chuẩn rồi."
    assert receiving["detail"] == "Đã nhận 4 chữ · đã chạy 6 giây · cảnh 2 trong 3"
    for s in (refining, chron, ledger):
        assert s["note"] == f"{_SAVED} Rời màn này không làm dừng lượt viết."
        assert s["text"] == out["v2"]
        assert s["buttons"] == ["Về Lần gọi AI", "Dừng lượt viết"]
    assert [("viết xong" in s["title"]) for s in out["seen"]] == [False] * 6 + [True]
    assert done["detail"].endswith("viết trong 1 phút 12 giây")
    assert done["buttons"] == ["Đọc chương 1", "Về Lần gọi AI"]
    assert out["asked"] == out["after"] == 1


@pytest.mark.parametrize(("ledger", "words"), [("behind", "sổ truyện chưa ghi"), ("bundle", "đang chờ bạn duyệt"), ("", "đã ghi vào sổ")])
def test_done_title_matches_ledger(tmp_path: Path, ledger: str, words: str) -> None:
    out = _go(
        tmp_path,
        """
        const rec = __DATA__.ledger === 'behind' ? V1 : V2;
        setLedger({ current_chapter_version_id: V2, summarized_chapter_version_id: rec, needs_resave: rec === V1 },
          { work_count: 0, has_pending_bundle: __DATA__.ledger === 'bundle' });
        setRun('done');
        await go(LIVE);
        console.log(JSON.stringify(screen()));
        """,
        ledger=ledger,
    )
    assert words in out["title"]


def test_reconnect_never_repeats_text_and_resume_hides_old_text(tmp_path: Path) -> None:
    """Mất kết nối thì nối lại, chữ không lặp. Vừa Chạy tiếp, máy chủ phát lại lần trước kèm "done": không hiện, không coi là xong."""
    out = _go(
        tmp_path,
        """
        const receiving = { stage: 'receiving', elapsed_ms: 5000, first_token_ms: 900 };
        setRun('drafting');
        await go(LIVE);
        stream().send('state', receiving);
        stream().send('message', { text: 'Một hai' });
        stream().onerror();
        await h.flush(20);
        const waitingToReconnect = Boolean(stream());
        await tick(1000);
        stream().send('state', { ...receiving, elapsed_ms: 7000 });
        stream().send('message', { text: 'Một hai ba' });
        const again = screen();
        setRun(...stopped('drafting'));
        stream().send('done');
        await h.flush(20);
        const halted = screen();
        pick('Chạy tiếp').click();
        await h.flush(20);
        const pressed = screen().buttons;
        setRun('drafting');
        await tick(500);
        stream().send('state', { stage: 'done', elapsed_ms: 9000, first_token_ms: 900 });
        stream().send('message', { text: 'Một hai ba' });
        const replay = screen();
        stream().send('done');
        await h.flush(20);
        await tick(1000);
        const next = screen();
        stream().send('state', { stage: 'waiting_first', elapsed_ms: 100, first_token_ms: null });
        stream().send('state', { ...receiving, elapsed_ms: 3000 });
        stream().send('message', { text: 'Bản mới' });
        console.log(JSON.stringify({ waitingToReconnect, again, halted, pressed, replay, next, last: screen(), calls, open: streams.filter((s) => !s.closed).length }));
        """,
    )
    assert out["waitingToReconnect"] is False
    assert out["again"]["text"] == "Một hai ba"
    assert out["halted"]["note"] == _NOT_SAVED and out["halted"]["text"] == "Một hai ba"
    assert out["pressed"][0].startswith("Đang chạy tiếp")
    for s in (out["replay"], out["next"]):
        assert s["text"] == "" and s["title"] == "AI đang viết chương 1." and s["stages"] == ">---"
    assert out["last"]["text"] == "Bản mới" and out["last"]["stages"] == "+>--"
    assert out["calls"] == ["POST /api/writing_runs/77/resume"]
    assert out["open"] == 1


def test_links_to_other_runs(tmp_path: Path) -> None:
    """Lượt không có, chờ duyệt dàn ý, lượt cũ của chương đã có lượt mới, chương giữa truyện: đều có màn và lối ra."""
    out = _go(
        tmp_path,
        """
        const out = {};
        missing.add(ONE);
        await go(LIVE);
        out.missing = { title: one('.live-head h1').textContent, buttons: one('.live-actions').querySelectorAll('button').map((b) => b.textContent), sheet: h.isVisible(one('.live-sheet')) };
        const count = streams.length;
        await tick(20000);
        out.quiet = streams.length === count && count === 0;
        pick('Về Tủ sách').click();
        out.missingGoes = curHash;
        missing.clear();
        setRun('awaiting_outline_approval');
        await go(LIVE);
        out.outline = screen();
        await go('#/shelf');
        setRun(...stopped('drafting').concat(false));
        await go(LIVE);
        out.old = screen();
        pick('Về Lần gọi AI').click();
        out.goes = curHash;
        await h.flush(20);
        replies[CHAPTER] = { ...replies[CHAPTER], middle_locked: true };
        setRun(...stopped('refining'));
        await go(LIVE);
        const resume = pick('Chạy tiếp');
        resume.dispatchEvent({ type: 'click', stopImmediatePropagation() {} });
        await h.flush(10);
        out.locked = [resume.getAttribute('aria-disabled'), one('.live-locked').textContent, one('.live-count').textContent];
        out.calls = calls;
        console.log(JSON.stringify(out));
        """,
    )
    assert out["missing"] == {"title": "Không tìm thấy lượt viết này.", "buttons": ["Về Tủ sách"], "sheet": False}
    assert out["quiet"] and out["missingGoes"] == "#/shelf"
    assert out["outline"]["buttons"][0] == "Mở dàn ý" and out["outline"]["note"] == ""
    assert out["old"]["buttons"] == ["Về Lần gọi AI"] and "Chạy tiếp" not in out["old"]["detail"]
    assert re.fullmatch(r"#/books/\d+/writing_steps/\d+", out["goes"])
    assert out["locked"][0] == "true" and "Chương sau đã có chữ" in out["locked"][1]
    assert "Chạy tiếp" not in out["locked"][2]
    assert out["calls"] == []


@pytest.mark.parametrize("way", ["button", "escape", "browser_back"])
def test_leaving_goes_back_and_never_stops_the_run(tmp_path: Path, way: str) -> None:
    """Từ trang viết và Lần gọi AI: về đúng nơi, đúng nhãn, đúng chỗ cuộn, kể cả sau khi tải lại trang ở trong cảnh."""
    out = _go(
        tmp_path,
        """
        setRun('drafting');
        patchChapter(C1, { writing_run: runAs('drafting') });
        const leave = async (label) => {
          if (__DATA__.way === 'button') pick(label).click();
          else if (__DATA__.way === 'escape') h.win.dispatchEvent({ type: 'keydown', key: 'Escape' });
          else h.win.history.back();
          await h.flush(40);
        };
        const out = { opened: [] };
        await go(EDIT);
        await wait(1);
        out.beforeClick = [curHash === EDIT, streams.length];
        h.win.scrollY = 640;
        pick('Xem chữ đang hiện').click();
        await h.flush(30);
        out.opened.push(curHash, ...screen().buttons);
        /* tải lại trang: trình duyệt còn state của mục lịch sử, còn trí nhớ của trang thì mất */
        await h.ctx.renderWritingLiveScreen(h.appRoot, RUN);
        await h.flush(20);
        out.afterReload = screen().buttons[0];
        await leave('Về chương đang sửa');
        out.editor = [curHash, h.win.scrollY, streams.every((s) => s.closed)];
        const reads = streams.length;
        await tick(20000);
        out.quiet = streams.length === reads;

        const CALLS = `#/books/${B}/writing_steps`;
        const onlyErrors = () => h.doc.getElementById('ai-only-errors');
        await go(CALLS);
        onlyErrors().checked = true;
        onlyErrors().dispatchEvent('change');
        await h.flush(10);
        h.win.scrollY = 300;
        pick('Xem chữ đang hiện').click();
        await h.flush(30);
        out.opened.push(...screen().buttons);
        await leave('Về Lần gọi AI');
        out.aiCalls = [curHash === CALLS, h.win.scrollY, onlyErrors().checked];
        await go('#/shelf');
        await go(CALLS);
        out.freshVisit = onlyErrors().checked;
        out.calls = calls.filter((c) => c.includes('writing_runs'));
        console.log(JSON.stringify({ ...out, edit: EDIT, live: LIVE }));
        """,
        way=way,
    )
    assert out["beforeClick"] == [True, 0]
    assert out["opened"] == [
        out["live"], "Về chương đang sửa", "Dừng lượt viết", "Về Lần gọi AI", "Dừng lượt viết",
    ]
    assert out["afterReload"] == "Về chương đang sửa"
    assert out["editor"] == [out["edit"], 640, True]
    assert out["quiet"]
    assert out["aiCalls"] == [True, 300, True]
    assert out["freshVisit"] is False
    assert out["calls"] == []


@pytest.mark.parametrize("choice", ["Ở lại", "Đi mà không lưu", "Lưu rồi đi"])
def test_unsaved_text_is_asked_before_opening(tmp_path: Path, choice: str) -> None:
    out = _go(
        tmp_path,
        """
        setRun('drafting');
        patchChapter(C1, { writing_run: runAs('drafting') });
        posts[SAVE] = { ...__DATA__.ch1V2, id: 999, source: 'manual' };
        await go(EDIT);
        await wait(1);
        typeText(' Gõ dở.');
        // Máy chủ thật trả lại đúng chữ vừa lưu
        posts[SAVE].content = h.ctx._editorState.textarea.value;
        pick('Xem chữ đang hiện').click();
        await h.flush(20);
        const asked = curHash;
        h.dialog.querySelectorAll('button').find((b) => b.textContent.trim() === __DATA__.choice).click();
        await h.flush(60);
        const drafts = JSON.stringify([...h.storage.entries()]).includes('Gõ dở.');
        const out = { asked: asked === EDIT, where: curHash === LIVE, saves: calls.filter((c) => c === `POST ${SAVE}`).length, drafts };
        if (curHash === EDIT) {
          out.kept = paper().includes('Gõ dở.');
          h.doc.activeElement = h.body;
          await go(EDIT);
        } else out.label = screen().buttons[0];
        console.log(JSON.stringify(out));
        """,
        choice=choice,
    )
    if choice == "Ở lại":
        assert (out["where"], out["saves"], out["kept"]) == (False, 0, True)
    else:
        assert out["where"] and out["label"] == "Về chương đang sửa"
        assert out["saves"] == (1 if choice == "Lưu rồi đi" else 0)
        assert out["drafts"] is (choice == "Đi mà không lưu")


def test_follow_switch_turns_off_when_pulled_up(tmp_path: Path) -> None:
    out = _go(
        tmp_path,
        """
        setRun('drafting');
        await go(LIVE);
        const box = one('.live-text'), sw = one('.ui-switch');
        box.scrollHeight = 900; box.clientHeight = 300;
        stream().send('state', { stage: 'receiving', elapsed_ms: 5000, first_token_ms: 900 });
        stream().send('message', { text: 'Một.' });
        const bottom = box.scrollTop;
        box.scrollTop = 400;
        box.dispatchEvent('scroll');
        const off = sw.getAttribute('aria-checked');
        stream().send('message', { text: ' Hai.' });
        const kept = box.scrollTop;
        sw.click();
        console.log(JSON.stringify([bottom, off, kept, sw.getAttribute('aria-checked'), box.scrollTop]));
        """,
    )
    assert out == [900, "false", 400, "true", 900]


def test_follow_switch_stays_on_when_the_window_changes(tmp_path: Path) -> None:
    """Đổi cỡ cửa sổ hay phông vừa nạp xong thì chữ xếp lại dòng, trình duyệt tự dời chỗ cuộn: không phải tác giả kéo lên."""
    out = _go(
        tmp_path,
        """
        setRun('drafting');
        await go(LIVE);
        const box = one('.live-text'), sw = one('.ui-switch');
        box.scrollHeight = 900; box.clientHeight = 300;
        stream().send('state', { stage: 'receiving', elapsed_ms: 5000, first_token_ms: 900 });
        stream().send('message', { text: 'Một.' });
        box.scrollHeight = 1600; box.scrollTop = 500;
        box.dispatchEvent('scroll');
        const afterResize = [sw.getAttribute('aria-checked'), box.scrollTop];
        box.scrollTop = 700;
        box.dispatchEvent('scroll');
        console.log(JSON.stringify([afterResize, sw.getAttribute('aria-checked'), box.scrollTop]));
        """,
    )
    assert out == [["true", 1600], "false", 700]


def test_boat_and_sun_follow_the_text(tmp_path: Path) -> None:
    """Thuyền theo số chữ, mỗi cảnh xong một hoa đăng; mặt trời chỉ chạm nước khi cả lượt xong."""
    out = _go(
        tmp_path,
        """
        const words = (n) => Array(n).fill('chữ').join(' ');
        const trip = (status, more, text, total, saved) => h.ctx._getLiveVoyage(runAs(status, more), text, total, saved);
        const scene = words(1500), two = scene + '\\n\\n***\\n\\n' + words(800), all = [scene, scene, scene].join('\\n***\\n');
        const gap = failed('drafting', 'stream_gap_timeout'), stop = stopped('drafting');
        console.log(JSON.stringify({
          steps: [
            trip('briefing', {}, '', 0, false), trip('drafting', {}, words(10), 3, false), trip('drafting', {}, scene, 3, false),
            trip('drafting', {}, two, 3, false), trip('drafting', {}, all, 3, false), trip('refining', {}, all, 3, true),
            trip('summarizing', {}, all, 0, true), trip('updating_state', {}, all, 0, true), trip('done', {}, all, 0, true),
          ],
          noPlan: trip('drafting', {}, words(90000), 0, false).p,
          gap: trip(...gap, two, 3, false), stop: trip(...stop, two, 3, false), late: trip(...stopped('summarizing'), all, 0, true),
        }));
        """,
    )
    places = [s["p"] for s in out["steps"]]
    assert places[0] == 0 and places == sorted(set(places)) and places[-1] == 1
    assert out["noPlan"] < 0.88
    assert [len(s["lanterns"]) for s in out["steps"]] == [0, 0, 0, 1, 2, 3, 3, 3, 3]
    assert all(d["alpha"] == 1 and d["at"] <= s["p"] for s in out["steps"] for d in s["lanterns"])
    assert out["gap"]["p"] == out["stop"]["p"] == places[3]
    assert out["gap"]["mist"] > 1 and out["stop"]["mist"] == out["late"]["mist"] == 1
    assert out["gap"]["lanterns"][0]["alpha"] < 0.5 and out["late"]["lanterns"][0]["alpha"] == 1
    assert out["gap"]["water"] == out["stop"]["water"] < 1 and out["late"]["p"] < 1


def test_reload_puts_the_boat_where_it_was(tmp_path: Path) -> None:
    """Tải lại trang: chờ có chữ cũ rồi mới đặt tranh, nên thuyền không chèo lại từ bến đầu."""
    out = _go(
        tmp_path,
        """
        const placed = [], sailed = [];
        const picture = { camera: { horizon: 0.4 }, addRipple() {}, setBooks() {} };
        h.ctx.window.LandscapeMountain = { mountainOf: () => ({}), nextBookMountain: () => ({}) };
        h.ctx.window.LandscapeView = {
          mix: (a, b, t) => a + (b - a) * t, easeInOut: (t) => t, isPlaying: () => false, isMoving: () => false, state: () => picture,
          playTransition: (name, _s, step, done) => { step(1); sailed.push(picture.activeBoat.x); done(); },
        };
        h.ctx.window.LandscapeFull = {
          prepare() {}, cancel() {},
          open: (el, o) => { o.place(picture, { aspect: 1.6, height: 800, mountainHeight: 0.4, gap: 0.5 }, el); placed.push([picture.activeBoat?.x, picture.extraLanterns?.length]); },
        };
        const draft = Array(1500).fill('chữ').join(' ') + '\\n***\\n' + Array(500).fill('chữ').join(' ');
        const read = async (status, more, firstStage) => {
          placed.length = sailed.length = 0;
          setRun(status, more);
          await go(LIVE);
          const before = placed.length;
          stream().send('state', { stage: firstStage, elapsed_ms: 9000, first_token_ms: 900, scene_index: 2, scene_count: 3 });
          const afterState = placed.length;
          stream().send('message', { text: draft });
          if (firstStage === 'done') { stream().send('done'); await h.flush(20); }
          const out = { before, afterState, placed: [...placed], sailed: [...sailed] };
          await go('#/shelf');
          return out;
        };
        console.log(JSON.stringify([await read('drafting', {}, 'receiving'), await read(...stopped('drafting'), 'done')]));
        """,
    )
    for seen in out:
        assert (seen["before"], seen["afterState"], len(seen["placed"])) == (0, 0, 1)
        x, lanterns = seen["placed"][0]
        assert x > 0.4 and lanterns == 1
        assert seen["sailed"] == []


def test_only_stop_and_resume_change_anything() -> None:
    """Cảnh chỉ gửi đúng hai lệnh có sẵn: dừng và chạy tiếp; ngăn cũ đã gỡ hết."""
    source = (_WEB / "js/writing_live.js").read_text(encoding="utf8")
    assert re.findall(r'method: "(\w+)"', source) == ["POST"]
    assert source.count("/stop`") == 1 and source.count("_requestRunResume(") == 1
    for name in ("editor.js", "writing_steps.js"):
        text = (_WEB / "js" / name).read_text(encoding="utf8")
        assert "iveDraftDrawer" not in text and "live_ended" not in text
