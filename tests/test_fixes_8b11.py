"""Test cho lỗi I–Q và các chỗ phá thử từng lọt sau các lần kiểm độc lập ở Điểm dừng 8b (23/12/2026)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_fixes_8b10 import _ROUTED_HARNESS
from tests.test_ui_writing_8b6 import _run_node, _seed_server_data

_HARNESS = (
    _ROUTED_HARNESS
    + r"""
const V1 = __DATA__.v1Id, V2 = __DATA__.v2Id, C2 = __DATA__.ch2.id;
const OVERVIEW = `/api/books/${B}/overview`, CHAPTER = `/api/chapters/${C1}`, SAVE = `${CHAPTER}/chapter_versions`;
const USAGE = `/api/books/${B}/token_usage`;
replies[USAGE] = { total: { call_count: 0 }, roles: [], chapters: [] };
const OPEN = `${CHAPTER}/findings?status=open`, REFINE = `${CHAPTER}/refine_view`;
const text = () => h.visibleText(h.appRoot).replace(/\s+/g, ' ').trim();
const paper = () => h.visibleText(h.doc.getElementById('paras')) + ` vạch:${h.doc.getElementById('paras').querySelectorAll('.para-bar').length}`;
const pick = (label) => h.body.querySelectorAll('button').find((b) => b.textContent.trim() === label);
const wait = async (n = 4) => { for (let i = 0; i < n; i += 1) { await h.advanceTimers(5000); await h.flush(24); } };
const makeRun = (chapterId, number, status, more = {}) => ({
  ...__DATA__.ch2Runs[0], id: 77, book_id: B, chapter_id: chapterId, chapter_number: number, status, ...more,
});
const patchChapter = (id, fields, book = {}) => {
  const patch = (list) => (list || []).map((c) => (c.id === id ? { ...c, ...fields } : c));
  const o = replies[OVERVIEW];
  replies[OVERVIEW] = {
    ...o, ...book, chapters: patch(o.chapters), unassigned_chapters: patch(o.unassigned_chapters),
    plot_units: (o.plot_units || []).map((u) => ({ ...u, chapters: patch(u.chapters) })),
  };
};
const typeText = (extra) => {
  const p = h.appRoot.querySelector('#paras p.para-p[data-para-index="0"]');
  p.focus();
  p.textContent += extra;
  p.dispatchEvent({ type: 'input' });
};
// Giữ câu trả lời của một đường lại để thả sau
const held = {};
const plainFetch = h.win.fetch;
h.win.fetch = async (url, o = {}) => {
  const res = await plainFetch(url, o);
  const body = await res.text();
  if (held[url] && (o.method || 'GET') === 'GET') await new Promise((go) => held[url].push(go));
  return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => JSON.parse(body), text: async () => body };
};
const release = async (url, order = (list) => list) => {
  const list = order(held[url]);
  delete held[url];
  for (const go of list) { go(); await h.flush(20); }
  return list.length;
};
const reply = (status, body) => ({
  ok: status < 400, status, headers: { get: () => 'application/json' }, json: async () => body, text: async () => JSON.stringify(body),
});
"""
)


def _run(tmp_path: Path, script: str, **extra) -> dict:
    return _run_node(_HARNESS + script, {**_seed_server_data(tmp_path), **extra})


def test_other_chapter_run_updates_open_editor(tmp_path: Path) -> None:
    """Lỗi I: đang mở chương 1 thì lượt viết chương 2 đổi bước rồi xong; lượt của sách khác thì không tải lại."""
    out = _run(
        tmp_path,
        """
        const run = makeRun(C2, 2, 'outlining');
        const other = { ...makeRun(900, 4, 'drafting'), id: 88, book_id: 55 };
        const around2 = () => ({
          next: around().next, rail: around().rail,
          toc: h.appRoot.querySelectorAll('.toc-ch').map((b) => b.textContent),
        });
        replies[OPEN] = [];
        setLedger({ summarized_chapter_version_id: V2 }, { work_count: 0, has_pending_bundle: false });
        patchChapter(C2, { writing_run: run, has_text: false, word_count: 0, status_label: 'run', work_count: 0 },
          { next_chapter_number: 2, next_chapter_id: C2 });
        replies['/api/writing_runs'] = [run, other];
        await go(`#/chapters/${C1}/edit`);
        await wait();
        const running = around2();
        let calls = 0;
        const counted = h.win.fetch;
        h.win.fetch = async (url, o) => { if (url === OVERVIEW) calls += 1; return counted(url, o); };
        replies['/api/writing_runs'] = [run, { ...other, status: 'refining' }];
        await wait();
        const callsForOtherBook = calls;
        const waiting = { ...run, status: 'awaiting_outline_approval' };
        patchChapter(C2, { writing_run: waiting, status_label: 'wait' });
        replies['/api/writing_runs'] = [waiting];
        await wait();
        const stepped = around2();
        const writing = { ...run, status: 'drafting' };
        patchChapter(C2, { writing_run: writing, status_label: 'run' });
        replies['/api/writing_runs'] = [writing];
        await wait(8);
        patchChapter(C2, { writing_run: { ...run, status: 'done' }, has_text: true, word_count: 900, status_label: 'issue', work_count: 5 },
          { next_chapter_number: 3, next_chapter_id: null, check_work_count: 5 });
        replies['/api/writing_runs'] = [];
        await wait();
        const finished = around2();
        await reopen();
        console.log(JSON.stringify({ callsForOtherBook, running, stepped, finished, reopened: around2() }));
        """,
    )
    assert out["callsForOtherBook"] == 0
    assert out["stepped"]["toc"][1] != out["running"]["toc"][1]
    assert out["finished"] == out["reopened"]
    assert "5 việc cần xem" in out["finished"]["toc"][1]
    assert out["finished"]["rail"] == 5
    assert out["finished"]["next"] == "Chương 2 còn 5 việc chờ bạn xem ở Kiểm tra."


@pytest.mark.parametrize("late", ["overview", "chapter"])
def test_late_answer_does_not_replace_newer_one(tmp_path: Path, late: str) -> None:
    """Lỗi J: lưu hai lần liền nhau, câu trả lời của lần trước về sau thì bị bỏ."""
    out = _run(
        tmp_path,
        """
        const all = __DATA__.ch1Findings, url = __DATA__.late === 'overview' ? OVERVIEW : CHAPTER;
        const serve = (left) => {
          setLedger({ summarized_chapter_version_id: V2, needs_resave: true }, { work_count: left.length, has_pending_bundle: false });
          replies[OPEN] = [];
          replies[`${CHAPTER}/proposals`] = left.map((f) => ({ id: f.id, status: 'pending' }));
        };
        const save = async (id) => {
          posts[SAVE] = { ...__DATA__.ch1V2, id, source: 'manual' };
          typeText(' Thêm.');
          pick('Lưu').click();
          await h.flush(30);
        };
        serve(all);
        await go(`#/chapters/${C1}/edit`);
        held[url] = [];
        serve(all.slice(0, 2));
        await save(998);
        serve([]);
        await save(999);
        const count = await release(url, (list) => list.reverse());
        const now = { ...shown(), rail: around().rail, toc: around().toc };
        await reopen();
        console.log(JSON.stringify({ count, now, reopened: { ...shown(), rail: around().rail, toc: around().toc } }));
        """,
        late=late,
    )
    assert out["count"] >= 2
    assert out["now"] == out["reopened"]
    assert out["now"]["count"] == 0


def test_save_while_chapter_reloads_after_run(tmp_path: Path) -> None:
    """Lỗi J: lượt viết vừa xong, app đang đọc lại chương thì tác giả lưu chữ; ô Lượt viết phải báo sổ chưa khớp."""
    out = _run(
        tmp_path,
        """
        const run = makeRun(C1, 1, 'updating_state');
        const over = { work_count: 0, has_pending_bundle: false };
        setLedger({ summarized_chapter_version_id: null }, { ...over, writing_run: run });
        replies['/api/writing_runs'] = [run];
        await go(`#/chapters/${C1}/edit`);
        setLedger({ summarized_chapter_version_id: V2 }, { ...over, writing_run: { ...run, status: 'done' } });
        replies['/api/writing_runs'] = [];
        held[CHAPTER] = [];
        await wait(1);
        posts[SAVE] = { ...__DATA__.ch1V2, id: 999, source: 'manual' };
        setLedger({ current_chapter_version_id: 999, summarized_chapter_version_id: V2, needs_resave: true }, over);
        typeText(' Thêm.');
        pick('Lưu').click();
        await h.flush(30);
        const count = await release(CHAPTER);
        await h.flush(30);
        console.log(JSON.stringify({ count, lines: shown().lines }));
        """,
    )
    assert out["count"] >= 1
    assert out["lines"] == ["Chương 1 đã có chữ, nhưng sổ truyện chưa ghi theo chữ hiện tại."]


@pytest.mark.parametrize("kind", ["stopped", "other"])
def test_run_stopping_on_open_editor(tmp_path: Path, kind: str) -> None:
    """Lượt viết dừng vì lỗi hoặc do tác giả bấm dừng lúc trang viết đang mở: khớp từng chữ với lúc mở lại."""
    out = _run(
        tmp_path,
        """
        const run = makeRun(C1, 1, 'refining');
        replies[OPEN] = [];
        setLedger({ current_chapter_version_id: V1, summarized_chapter_version_id: V1 }, { work_count: 0, has_pending_bundle: false, writing_run: run });
        replies['/api/writing_runs'] = [run];
        await go(`#/chapters/${C1}/edit`);
        const failed = {
          ...run, status: 'error', failed_status: 'refining', error_kind: __DATA__.kind,
          error: __DATA__.kind === 'stopped' ? 'Đã dừng theo yêu cầu.' : 'Lỗi',
        };
        setLedger({ current_chapter_version_id: V2, summarized_chapter_version_id: V1, needs_resave: true },
          { work_count: 2, has_pending_bundle: false, writing_run: failed });
        replies[OPEN] = __DATA__.ch1Findings.slice(0, 2);
        replies['/api/writing_runs'] = [failed];
        await wait();
        const beforeOpen = { count: shown().count, toc: around().toc, rail: around().rail };
        pick('Mở bản mới').click();
        await h.flush(30);
        const now = text();
        await reopen();
        console.log(JSON.stringify({ beforeOpen, now, reopened: text() }));
        """,
        kind=kind,
    )
    assert "2 việc cần xem" in out["beforeOpen"]["toc"]
    assert (out["beforeOpen"]["count"], out["beforeOpen"]["rail"]) == (2, 2)
    assert out["now"] == out["reopened"]
    assert "2 việc cần xem" in out["now"]


def test_leaving_while_overview_loads(tmp_path: Path) -> None:
    """Sang chương khác lúc Tổng quan của lần tải lại đang về: không đụng thanh bên và màn mới."""
    out = _run(
        tmp_path,
        """
        replies[OPEN] = __DATA__.ch1Findings;
        setLedger({ summarized_chapter_version_id: V2 }, { work_count: 3, has_pending_bundle: false });
        await go(`#/chapters/${C1}/edit/finding/${__DATA__.f2Id}`);
        setLedger({ summarized_chapter_version_id: V2 }, { work_count: 9, has_pending_bundle: false });
        held[OVERVIEW] = [];
        button('Bỏ qua chỗ này').click();
        await h.flush(16);
        const late = held[OVERVIEW];
        delete held[OVERVIEW];
        setLedger({ summarized_chapter_version_id: V2 }, { work_count: 1, has_pending_bundle: false });
        await go(`#/chapters/${C2}/edit`);
        const before = [text(), rail.textContent];
        for (const go of late) { go(); await h.flush(20); }
        console.log(JSON.stringify({ count: late.length, before, after: [text(), rail.textContent] }));
        """,
    )
    assert out["count"] >= 1
    assert out["after"] == out["before"]


@pytest.mark.parametrize("way", ["use_saved", "restore", "open_new"])
def test_paper_marks_follow_shown_version(tmp_path: Path, way: str) -> None:
    """Trang đổi sang bản khác: dấu sửa văn và số việc theo bản ấy; mở bản mới thì con trỏ ở lại đoạn đang đứng."""
    out = _run(
        tmp_path,
        """
        const refine = replies[REFINE], way = __DATA__.way, base = h.win.fetch, written = way === 'restore' ? V2 : V1;
        const ledger = (id, count) => setLedger(
          { current_chapter_version_id: id, summarized_chapter_version_id: written, needs_resave: id !== written },
          { work_count: count, has_pending_bundle: false },
        );
        const toV2 = () => {
          replies[OPEN] = __DATA__.ch1Findings;
          replies[REFINE] = refine;
          ledger(V2, 3);
        };
        const toV1 = () => {
          replies[OPEN] = [];
          replies[REFINE] = null;
          ledger(V1, 0);
        };
        replies[`${SAVE}/${V2}`] = __DATA__.ch1V2;
        if (way === 'restore') toV2(); else toV1();
        h.win.fetch = async (url, o = {}) => {
          if (o.method === 'POST' && url === SAVE) {
            return JSON.parse(o.body).base_chapter_version_id === V2
              ? reply(200, { ...__DATA__.ch1V2, id: 998, source: 'manual' })
              : reply(409, { code: 'sf_conflict', detail: 'x', current_chapter_version_id: V2 });
          }
          if (o.method === 'POST' && url.endsWith('/restore')) {
            if (way === 'restore') toV1(); else toV2();
            return reply(200, way === 'restore' ? __DATA__.ch1V1 : __DATA__.ch1V2);
          }
          return base(url, o);
        };
        h.ctx._uiConfirm = async () => true;
        await go(`#/chapters/${C1}/edit`);
        const before = paper();
        let caret = null;
        if (way === 'use_saved') {
          typeText(' Gõ.');
          pick('Lưu').click();
          await h.flush(40);
          pick('Dùng bản vừa lưu').click();
        } else if (way === 'restore') {
          h.appRoot.querySelectorAll('button').find((b) => b.getAttribute('aria-label') === 'Thêm việc với chương').click();
          h.menu.querySelectorAll('button').find((b) => b.textContent.includes('Phiên bản của chương')).click();
          await h.flush(40);
          h.body.querySelectorAll('.ver-row').find((r) => r.dataset.versionId === String(V1)).click();
          await h.flush(40);
          pick('Khôi phục bản này').click();
        } else {
          toV2();
          h.doc.dispatchEvent('visibilitychange');
          await h.flush(20);
          pick('Mở bản mới').click();
          const p = h.doc.getElementById('paras').querySelectorAll('p').filter((x) => x.getAttribute('data-para-index') === '1')[0];
          p.focus();
        }
        await h.flush(60);
        const active = h.doc.activeElement;
        caret = active && active.isConnected ? active.getAttribute('data-para-index') : 'mất';
        const now = { paper: paper(), ...shown() };
        await reopen();
        console.log(JSON.stringify({ before, now, reopened: { paper: paper(), ...shown() }, caret }));
        """,
        way=way,
    )
    assert out["now"] == out["reopened"]
    assert out["now"]["paper"] != out["before"]
    assert ("vạch:1" in out["now"]["paper"]) is (way != "restore")
    if way == "open_new":
        assert out["caret"] == "1"


def test_pending_edit_survives_run_finish(tmp_path: Path) -> None:
    """Đang sửa một mục ở Chờ duyệt thì lượt viết xong: chữ còn nguyên, thôi sửa rồi màn mới tự mới."""
    out = _run(
        tmp_path,
        """
        const run = makeRun(C1, 1, 'updating_state');
        replies[`${CHAPTER}/proposals`] = [{
          id: 31, status: 'pending', kind: 'core_change', character_id: __DATA__.characters[0].id, book_id: B, chapter_id: C1,
          payload_json: { field: 'identity', from: 'a', to: 'bản AI đề xuất', change_reason: 'x' },
        }];
        replies[`${CHAPTER}/findings`] = [];
        setLedger({ summarized_chapter_version_id: V2 }, { work_count: 1, writing_run: run });
        replies['/api/writing_runs'] = [run];
        await go(`#/chapters/${C1}/findings/pending`);
        await h.flush(20);
        if (!pick('Sửa rồi nhận')) h.appRoot.querySelectorAll('.srow-h')[0].click();
        pick('Sửa rồi nhận').click();
        const area = () => h.appRoot.querySelectorAll('textarea')[0];
        area().value = 'chữ đang gõ';
        setLedger({ summarized_chapter_version_id: V2 }, { work_count: 4, writing_run: { ...run, status: 'done' } });
        replies['/api/writing_runs'] = [];
        replies[`${CHAPTER}/findings`] = __DATA__.ch1Findings;
        await wait();
        const kept = area() ? area().value : null;
        pick('Thôi').click();
        await wait();
        console.log(JSON.stringify({ kept, after: text() }));
        """,
    )
    assert out["kept"] == "chữ đang gõ"
    assert "Phát hiện 3 việc" in out["after"]


def test_watch_writing_runs_rules(tmp_path: Path) -> None:
    """Vòng theo dõi: đổi bước thì làm mới, đang gõ thì đợi, mất mạng thì hỏi tiếp, hết phiên, rời màn hoặc xong thì dừng."""
    out = _run(
        tmp_path,
        """
        const URL = '/api/writing_runs', base = h.win.fetch, out = {};
        let calls = 0, mode = 'ok';
        h.win.fetch = async (url, o) => {
          if (url !== URL) return base(url, o);
          calls += 1;
          if (mode === 'offline') throw new TypeError('Failed to fetch');
          if (mode === 'expired') return reply(401, { detail: 'x' });
          return base(url, o);
        };
        const start = async () => {
          const box = { changes: 0, stale: false };
          mode = 'ok';
          replies[URL] = [makeRun(C1, 1, 'drafting')];
          h.ctx._watchWritingRuns(() => box.stale, async () => { box.changes += 1; });
          await wait(1);
          return box;
        };
        const count = async (n) => { const from = calls; await wait(n); return calls - from; };

        let box = await start();
        replies[URL] = [makeRun(C1, 1, 'refining')];
        await wait(2);
        out.step = box.changes;
        const field = h.doc.createElement('input');
        h.body.appendChild(field);
        field.focus();
        replies[URL] = [];
        await wait(2);
        out.whileTyping = box.changes;
        h.doc.activeElement = h.body;
        await wait(2);
        out.afterTyping = box.changes;
        out.callsAfterDone = await count(3);

        box = await start();
        mode = 'offline';
        out.callsOffline = await count(3);
        mode = 'ok';
        replies[URL] = [];
        await wait(2);
        out.afterOffline = box.changes;

        box = await start();
        mode = 'expired';
        await wait(2);
        out.callsExpired = await count(3);
        box.stale = true;

        box = await start();
        held[URL] = [];
        replies[URL] = [];
        await wait(1);
        box.stale = true;
        await release(URL);
        out.changesAfterLeave = box.changes;
        out.callsAfterLeave = await count(3);
        console.log(JSON.stringify(out));
        """,
    )
    assert out == {
        "step": 1,
        "whileTyping": 1,
        "afterTyping": 2,
        "callsAfterDone": 0,
        "callsOffline": 3,
        "afterOffline": 1,
        "callsExpired": 0,
        "changesAfterLeave": 0,
        "callsAfterLeave": 0,
    }


def test_ai_calls_screen_shows_reason_and_rail_when_run_stops(tmp_path: Path) -> None:
    """Lỗi L: lượt viết dừng lúc Lần gọi AI đang mở thì hiện ngay lý do, và thanh bên đổi số."""
    out = _run(
        tmp_path,
        """
        const run = makeRun(C1, 1, 'refining'), STEPS = `/api/writing_steps?book_id=${B}`;
        setLedger({ summarized_chapter_version_id: V2 }, { work_count: 0, writing_run: run });
        replies['/api/writing_runs'] = [run];
        replies[STEPS] = [];
        await go('#/tools');
        await go(`#/books/${B}/writing_steps`);
        await wait(1);
        const railBefore = rail.textContent;
        const failed = { ...run, status: 'error', failed_status: 'refining', error_kind: 'truncated_output', error: 'x' };
        setLedger({ summarized_chapter_version_id: V2 }, { work_count: 4, writing_run: failed });
        replies['/api/writing_runs'] = [failed];
        replies[STEPS] = [{ id: 5, writing_run_id: run.id, chapter_id: C1, chapter_number: 1, role: 'refine', error: 'x', error_kind: 'truncated_output', created_at: '2026-12-23T09:00:00Z' }];
        await wait();
        const line = () => h.appRoot.querySelectorAll('.next-text').map((n) => n.textContent).join(' ');
        const now = [line(), rail.textContent];
        await go('#/tools');
        await go(`#/books/${B}/writing_steps`);
        await h.flush(24);
        console.log(JSON.stringify({ railBefore, now, reopened: [line(), rail.textContent] }));
        """,
    )
    assert out["now"] == out["reopened"]
    assert "Sửa văn" in out["now"][0]
    assert "Chưa rõ nguyên nhân" not in out["now"][0]
    assert out["now"][1] != out["railBefore"]
    assert "4" in out["now"][1]


_PAPER = r"""
const typePaper = typeText;
const paperNow = () => (h.doc.getElementById('paras') ? paper() : '');
"""


@pytest.mark.parametrize("held_at", ["none", "overview", "steps"])
def test_ai_calls_screen_never_draws_over_next_screen(tmp_path: Path, held_at: str) -> None:
    """Lỗi O: mở Lần gọi AI lúc lượt đang chạy rồi sang trang viết; lượt đổi bước thì trang viết còn nguyên, màn cũ thôi hỏi máy chủ."""
    out = _run(
        tmp_path,
        _PAPER
        + """
        const run = makeRun(C1, 1, 'refining'), STEPS = `/api/writing_steps?book_id=${B}`;
        const url = { overview: OVERVIEW, steps: STEPS }[__DATA__.heldAt];
        const step = (status, count) => {
          const now = { ...run, status, failed_status: status === 'error' ? 'refining' : null };
          setLedger({ summarized_chapter_version_id: V2 }, { work_count: count, writing_run: now });
          replies['/api/writing_runs'] = [now];
        };
        step('refining', 0);
        replies[STEPS] = [];
        await go(`#/books/${B}/writing_steps`);
        await wait(2);
        const opened = text().includes('Trang này chỉ để xem');
        if (url) {
          held[url] = [];
          step('error', 4);
          await wait(2);
        }
        const count = url ? held[url].length : 1;
        const late = held[url];
        delete held[url];
        await go(`#/chapters/${C1}/edit`);
        await h.flush(30);
        typePaper(' Gõ dở.');
        const before = paperNow();
        // Chỉ màn Lần gọi AI hỏi hai đường này
        const asked = [], counted = h.win.fetch;
        h.win.fetch = async (u, o) => { if (u === STEPS || u.endsWith('/token_usage')) asked.push(u); return counted(u, o); };
        for (const go2 of late || []) go2();
        step('error', 5);
        await wait(3);
        console.log(JSON.stringify({ opened, count, before, after: paperNow(), asked }));
        """,
        heldAt=held_at,
    )
    assert out["opened"] and out["count"] >= 1
    assert "Gõ dở." in out["before"]
    assert out["after"] == out["before"]
    if held_at != "steps":  # đang đọc dở các bước thì còn đọc nốt một lần, không vẽ gì
        assert out["asked"] == []


@pytest.mark.parametrize("recorded", [True, False])
def test_open_new_version_reads_ledger_mark_again(tmp_path: Path, recorded: bool) -> None:
    """Lỗi N: bản mới tới từ thẻ khác, sổ đã ghi hoặc chưa ghi theo bản ấy; bấm "Mở bản mới" phải khớp lúc mở lại."""
    out = _run(
        tmp_path,
        """
        const over = { work_count: 0, has_pending_bundle: false }, rec = __DATA__.recorded;
        replies[OPEN] = [];
        replies[`${SAVE}/${V2}`] = __DATA__.ch1V2;
        setLedger({ current_chapter_version_id: V1, summarized_chapter_version_id: V1 }, over);
        await go(`#/chapters/${C1}/edit`);
        setLedger({ current_chapter_version_id: V2, summarized_chapter_version_id: V1, needs_resave: true }, over);
        h.doc.dispatchEvent('visibilitychange');
        await h.flush(30);
        // Thẻ kia ghi sổ sau khi khung báo bản mới đã hiện
        if (rec) setLedger({ current_chapter_version_id: V2, summarized_chapter_version_id: V2 }, over);
        pick('Mở bản mới').click();
        await h.flush(60);
        const now = { lines: shown().lines, next: around().next, chron: chronLine() };
        await reopen();
        console.log(JSON.stringify({ now, reopened: { lines: shown().lines, next: around().next, chron: chronLine() } }));
        """,
        recorded=recorded,
    )
    assert out["now"] == out["reopened"]
    assert ("đã ghi vào sổ truyện" in out["now"]["lines"][0]) is recorded


def test_late_chapter_answer_does_not_replace_newer_one(tmp_path: Path) -> None:
    """Phần sót của lỗi J: hai lần đọc lại chương liền nhau, lần trước về sau thì bị bỏ."""
    out = _run(
        tmp_path,
        """
        const mine = makeRun(C1, 1, 'updating_state'), other = { ...makeRun(C2, 2, 'outlining'), id: 78 };
        const moved = { ...other, status: 'briefing' }, over = { work_count: 0, has_pending_bundle: false };
        replies[OPEN] = [];
        setLedger({ summarized_chapter_version_id: V1, needs_resave: true }, { ...over, writing_run: mine });
        replies['/api/writing_runs'] = [mine, other];
        await go(`#/chapters/${C1}/edit`);
        held[CHAPTER] = [];
        replies['/api/writing_runs'] = [mine, moved];
        await wait(1);
        setLedger({ summarized_chapter_version_id: V2 }, { ...over, writing_run: { ...mine, status: 'done' } });
        replies['/api/writing_runs'] = [moved];
        await wait(1);
        const count = await release(CHAPTER, (list) => list.reverse());
        await h.flush(40);
        const now = [shown().lines, chronLine()];
        await reopen();
        console.log(JSON.stringify({ count, now, reopened: [shown().lines, chronLine()] }));
        """,
    )
    assert out["count"] >= 2
    assert out["now"] == out["reopened"]

@pytest.mark.parametrize("change", ["recorded", "undone"])
def test_ledger_change_from_other_tab_same_version(tmp_path: Path, change: str) -> None:
    """Lỗi P: thẻ khác ghi sổ hoặc hoàn tác sổ mà không đổi chữ; quay lại thẻ này phải khớp lúc mở lại, và chỉ tải lại khi có đổi."""
    out = _run(
        tmp_path,
        """
        const over = { work_count: 0, has_pending_bundle: false }, rec = __DATA__.change === 'recorded';
        const mark = (done) => ({ current_chapter_version_id: V2, summarized_chapter_version_id: rec && !done ? V1 : V2,
          needs_resave: rec && !done, ledger_undone_pending: !rec && done });
        const now = () => ({ lines: shown().lines, next: around().next, chron: chronLine() });
        replies[OPEN] = [];
        setLedger(mark(false), over);
        await go(`#/chapters/${C1}/edit`);
        let calls = 0;
        const counted = h.win.fetch;
        h.win.fetch = async (url, o) => { if (url === OVERVIEW) calls += 1; return counted(url, o); };
        const focus = async () => { calls = 0; h.doc.dispatchEvent('visibilitychange'); await h.flush(40); return calls; };
        const before = now(), idle = await focus();
        setLedger(mark(true), over);
        const changed = await focus(), after = now(), again = await focus();
        await reopen();
        console.log(JSON.stringify({ before, after, reopened: now(), idle, changed, again }));
        """,
        change=change,
    )
    assert out["after"] == out["reopened"] != out["before"]
    assert (out["idle"], out["changed"], out["again"]) == (0, 1, 0)


@pytest.mark.parametrize("answer", ["while_saving", "after_save", "after_open"])
def test_new_version_banner_never_offers_open_version(tmp_path: Path, answer: str) -> None:
    """Lỗi Q: nội dung bản mới về muộn, khi bản ấy là bản trang này đang lưu, vừa lưu hoặc vừa mở: không mời mở lại."""
    out = _run(
        tmp_path,
        _PAPER
        + """
        const over = { work_count: 0, has_pending_bundle: false }, how = __DATA__.answer, NEW = how === 'after_open' ? V2 : 999;
        const cur = how === 'after_open' ? V1 : V2, url = `${SAVE}/${NEW}`;
        const banner = () => Boolean(pick('Mở bản mới'));
        const focus = async () => { h.doc.dispatchEvent('visibilitychange'); await h.flush(30); };
        replies[OPEN] = [];
        replies[url] = { ...__DATA__.ch1V2, id: NEW, source: 'manual' };
        setLedger({ current_chapter_version_id: cur, summarized_chapter_version_id: cur }, over);
        await go(`#/chapters/${C1}/edit`);
        const server = () => setLedger({ current_chapter_version_id: NEW, summarized_chapter_version_id: cur, needs_resave: true }, over);
        let answerSave = null, offered = null;
        const plain = h.win.fetch;
        h.win.fetch = async (u, o = {}) => {
          if (o.method !== 'POST' || u !== SAVE) return plain(u, o);
          server();
          await new Promise((done) => { answerSave = done; });
          return reply(200, replies[url]);
        };
        held[url] = [];
        if (how === 'after_open') {
          server();
          await focus();
          await focus();
          const [first, second] = held[url];
          delete held[url];
          first();
          await h.flush(30);
          pick('Mở bản mới').click();
          await h.flush(40);
          second();
        } else {
          typePaper(' Một.');
          pick('Lưu').click();
          await h.flush(20);
          await focus();
          if (how === 'after_save') { answerSave(); await h.flush(40); }
          await release(url);
          offered = banner();
          answerSave();
        }
        await h.flush(40);
        console.log(JSON.stringify({ offered, end: banner() }));
        """,
        answer=answer,
    )
    assert not out["offered"] and not out["end"]
