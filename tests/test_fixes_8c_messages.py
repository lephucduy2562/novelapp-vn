"""GĐ8c, sửa lỗi nhỏ phần 2: các chỗ app nói sai hoặc im lặng khi hỏng."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest

from app.storage import open_database
from tests.test_fixes_8c_text_loss import _text
from tests.test_ui_character_area_8b5 import _character_area_book, _character_area_responses  # noqa: F401
from tests.test_ui_character_card_8c8 import _node as _card
from tests.test_ui_character_cast_8c8 import _acts, _cast
from tests.test_ui_character_cast_8c8 import _node as _cast_node
from tests.test_ui_findings_8c7 import screen  # noqa: F401
from tests.test_ui_writing_live_8c6 import _go as _live

_LOAD = "const load = (name) => vm.runInContext(fs.readFileSync(path.join(REPO_ROOT, 'web/js/' + name), 'utf8'), h.ctx);\n"


@pytest.mark.parametrize("typed", [True, False])
def test_leave_question_names_what_is_unsaved(tmp_path: Path, typed: bool) -> None:
    """Dòng 4: chỉ tên chương chưa lưu thì tiêu đề hộp hỏi không nói tới chữ của chương."""
    out = _text(
        tmp_path,
        """
        await go(EDIT);
        fail.title = true;
        typeName('Tên mới');
        if (__DATA__.typed) typeAt(0, A);
        h.ctx.navigateTo('#/shelf');
        await h.flush(60);
        console.log(JSON.stringify({ asked: h.dialog.textContent }));
        """,
        typed=typed,
    )
    assert ("khi còn chữ chưa lưu?" in out["asked"]) is typed
    assert ("khi tên chương chưa lưu?" in out["asked"]) is not typed


@pytest.mark.parametrize("choice", ["Lưu rồi đi", "Ở lại"])
def test_save_and_leave_waits_for_the_save_in_flight(tmp_path: Path, choice: str) -> None:
    """Dòng 10: app đang lưu dở mà bấm "Lưu rồi đi" thì lưu xong là đi; đổi ý bấm "Ở lại" thì ở lại."""
    out = _text(
        tmp_path,
        """
        await go(EDIT);
        typeAt(0, A);
        const open = h.win.fetch;
        let answer;
        h.win.fetch = async (url, o = {}) => {
          if (o.method === 'POST' && url === SAVE && !answer) await new Promise((r) => { answer = r; });
          return open(url, o);
        };
        pick('Lưu').click();
        await h.flush(20);
        h.ctx.navigateTo('#/shelf');
        await h.flush(60);
        pick('Lưu rồi đi').click();
        await h.advanceTimers(300);
        await h.flush(20);
        const waiting = [curHash, Boolean(pick('Ở lại'))];
        if (__DATA__.choice === 'Ở lại') await click('Ở lại');
        answer();
        await h.flush(60);
        await h.advanceTimers(300);
        await h.flush(60);
        console.log(JSON.stringify({ edit: EDIT, waiting, end: curHash, posts: posted.length }));
        """,
        choice=choice,
    )
    assert out["waiting"][1] is True
    assert (out["end"] == "#/shelf") is (choice == "Lưu rồi đi")
    assert out["posts"] == 1


@pytest.mark.parametrize("typed", [True, False])
def test_dropping_a_draft_says_what_the_page_shows(tmp_path: Path, typed: bool) -> None:
    """Dòng 14: bỏ bản nháp khi trên giấy còn chữ chưa lưu thì không nói trang đang hiện bản đã lưu."""
    out = _text(
        tmp_path,
        """
        await openWithDraftA();
        if (__DATA__.typed) typeAt(1, B2);
        await click('Bỏ bản nháp');
        console.log(JSON.stringify({ said: h.toast.textContent, has: has() }));
        """,
        typed=typed,
    )
    assert ("chưa lưu" in out["said"]) is typed
    assert ("bản đã lưu lúc" in out["said"]) is not typed
    assert out["has"] == [False, typed]


def test_saved_draft_is_not_offered_again_after_undo(tmp_path: Path) -> None:
    """Dòng 18: dùng lại bản nháp, lưu, gõ thêm, lưu nữa rồi lùi hết: chữ đã nằm trong Phiên bản thì không mời dùng lại."""
    out = _text(
        tmp_path,
        """
        await openWithDraftA();
        await click('Dùng lại chữ chưa lưu');
        await click('Lưu');
        typeAt(1, B2);
        await click('Lưu');
        await ctrlZ();
        const one = [asks(), ...has()];
        await ctrlZ();
        console.log(JSON.stringify({ one, two: [asks(), ...has()] }));
        """,
    )
    assert out == {"one": [False, True, False], "two": [False, False, False]}


def test_live_screen_says_when_it_cannot_reach_the_app(tmp_path: Path) -> None:
    """Dòng 20, 21, 28: mất kết nối thì nói rõ rồi tự về như cũ; lượt cũ không chạy tiếp được thì nói vì sao."""
    out = _live(
        tmp_path,
        """
        setRun('summarizing');
        await go(LIVE);
        const running = screen();
        const server = h.win.fetch;
        h.win.fetch = async () => { throw new TypeError('Failed to fetch'); };
        await tick(); await tick();
        const lost = screen();
        h.win.fetch = server;
        await tick(); await tick();
        const again = screen();
        setRun(...stopped('awaiting_outline_approval'), false);
        await go('#/shelf'); await go(LIVE);
        console.log(JSON.stringify({ running, lost, again, old: screen() }));
        """,
    )
    assert "mất kết nối" in out["lost"]["title"]
    assert out["again"]["title"] == out["running"]["title"] != out["lost"]["title"]
    assert "lượt viết mới hơn" in out["old"]["detail"]


def test_ai_call_says_the_real_reason(tmp_path: Path) -> None:
    """Dòng 39, 102: lần gọi chưa qua cửa kiểm không ghi "đạt"; số giây lấy từ câu lỗi thật, không có thì không nêu số."""
    out = _text(
        tmp_path,
        """
        const step = (more) => ({ writing_run_id: 3, role: 'outline', finish_reason: 'stop', error: '', gate_results_json: [], ...more });
        const first = step({ id: 1, gate_results_json: [{ gate: 'outline', result: 'retried', errors: [{ code: 'K5' }] }] });
        const second = step({ id: 2, gate_results_json: [{ gate: 'outline', result: 'retried', errors: [] }] });
        const say = (s) => { const o = h.ctx._classifyAiCallOutcome(s, [first, second]); return [o.isError, o.label]; };
        const late = (error) => say(step({ id: 9, writing_run_id: 4, error_kind: 'first_token_timeout', error }))[1];
        console.log(JSON.stringify({ first: say(first), second: say(second), real: late('Chờ AI trả lời quá lâu (45 giây)'), unknown: late('Hết giờ') }));
        """,
    )
    assert out["first"][0] is True and "đạt" not in out["first"][1].lower()
    assert out["second"] == [False, "Gọi lại, rồi đạt"]
    assert "45 giây" in out["real"]
    assert not any(ch.isdigit() for ch in out["unknown"])


def test_act_progress_counts_the_threads_listed_in_the_act(tmp_path: Path) -> None:
    """Dòng 66: số mạch ngầm chính của hồi đếm theo mục xếp cho hồi, không tính mục đã bỏ, mục chạy nhiều hồi, mục phụ."""
    out = _text(
        tmp_path,
        _LOAD
        + """
        load('plot_units.js');
        const debt = (status, more = {}) => ({ planned_plot_unit_id: 6, weight: 'major', long_running: 0, status, ...more });
        const act = { id: 6, level: 'act', status: 'active', major_debt_total: 0, major_debt_resolved: 0, close_suggested: false };
        const other = { ...act, id: 7, close_suggested: true };
        h.ctx._puCountActDebts([act, other], [debt('resolved'), debt('dropped'), debt('open', { long_running: 1 }), debt('open', { weight: 'minor' })]);
        const show = (a) => [a.major_debt_resolved, a.major_debt_total, a.close_suggested];
        const done = show(act);
        h.ctx._puCountActDebts([act], [debt('resolved'), debt('open')]);
        console.log(JSON.stringify({ done, other: show(other), half: show(act) }));
        """,
    )
    assert out == {"done": [1, 1, True], "other": [0, 0, False], "half": [1, 2, False]}


def test_restore_message_shows_a_time_not_a_file_name(tmp_path: Path) -> None:
    """Dòng 89: câu báo sau khi khôi phục ghi giờ sao lưu, không ghi tên tệp."""
    out = _text(tmp_path, _LOAD + "load('tools.js'); console.log(JSON.stringify({ said: h.ctx._ccBackupTime('novelapp_20270102_093005.zip') }));")
    assert "02/01/2027" in out["said"] and "09:30" in out["said"] and "zip" not in out["said"]


def test_findings_head_is_complete_after_reload(screen) -> None:  # noqa: F811
    """Dòng 42: lần tải đầu hỏng, bấm Tải lại được thì thanh nút có đủ Đọc và Nhờ AI."""
    out = screen(
        """
        const bar = () => ['Đọc', 'Nhờ AI'].map((t) => box.querySelectorAll('button').some((b) => b.textContent.trim().startsWith(t)));
        fail[`GET /api/chapters/${CH}/findings`] = 500;
        await open('findings');
        out.first = bar();
        delete fail[`GET /api/chapters/${CH}/findings`];
        box.querySelectorAll('button').find((b) => b.textContent.trim() === 'Tải lại').click();
        await h.flush(12);
        out.again = bar();
        """
    )
    assert out["again"] == [True, True]


@pytest.mark.parametrize(("cast", "rule"), [("none", "cast_missing"), ("no_focus", "focus_missing"), ("no_acts", "no_acts")])
def test_cast_next_line_tells_the_three_cases_apart(_character_area_book, cast: str, rule: str) -> None:  # noqa: F811
    """Dòng 48, 58: chưa có danh sách, có danh sách mà thiếu trọng tâm, và sách không chia hồi là ba câu khác nhau."""
    client, db_path, seed = _character_area_book
    people = [seed["minh"]["id"]] if cast == "no_focus" else []
    _acts(db_path, seed, (1, 3, _cast([], people), "active"))
    if cast == "no_acts":
        with closing(open_database(db_path)) as conn:
            conn.execute("UPDATE chapter SET plot_unit_id=NULL")
            conn.execute("DELETE FROM plot_unit WHERE level='act'")
            conn.execute("DELETE FROM plot_unit")
            conn.commit()
    out = _cast_node(client, seed, "await render(['cast']);console.log(JSON.stringify({rule:next.at(-1).id}));")
    assert out["rule"] == rule


def test_saved_goal_is_not_reported_as_failed(_character_area_book) -> None:  # noqa: F811
    """Dòng 60: ghi xong mà lần đọc lại hỏng thì app nói đã lưu, không bảo làm lại."""
    client, _, seed = _character_area_book
    goals = f"/api/characters/{seed['ngoc']['id']}/character_goals"
    before = _character_area_responses(client, seed["book_id"])
    saved = client.post(goals, json={"content": "Tìm em trai", "opened_chapter_number": 1})
    out = _card(client, seed, r"""
await render([data.ids.ngoc]);
await click(messages.goal_add_button.title);
input(root,'#ca-goal','Tìm em trai');
const said=[];
ctx.showToast=(text)=>said.push(String(text));
await click(messages.goal_save_button.title);
console.log(JSON.stringify({said,open:!!root.querySelector('#ca-goal')}));
""", responses=before, writes={f"POST {goals}": {"status": 201, "body": saved.json(), "after": {}}})
    assert not out["open"]
    assert any("Đã lưu xong" in text for text in out["said"]), out
