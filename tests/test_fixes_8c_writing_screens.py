"""GĐ8c, sửa lỗi nhỏ phần 4a: trang viết, trang đọc, Kiểm tra, cảnh AI viết, Lần gọi AI."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.test_fixes_8c_text_loss import _text
from tests.test_ui_ai_calls_8c7 import _fill, _Seed
from tests.test_ui_ai_calls_8c7 import _run as _calls
from tests.test_ui_findings_8c7 import reviewed, screen as findings  # noqa: F401
from tests.test_ui_outline_8c7 import screen as outline  # noqa: F401
from tests.test_ui_writing_live_8c6 import _go as _live

_CSS = (Path(__file__).resolve().parents[1] / "web/css/app.css").read_text(encoding="utf8")


def test_check_button_tells_the_two_counts_apart(tmp_path: Path) -> None:
    """Dòng 6: số ở nút Kiểm tra gồm cả đề xuất chờ duyệt, rê chuột thì thấy từng loại; loại bằng 0 thì không kể."""
    out = _text(
        tmp_path,
        """
        const read = (row) => { const b = h.doc.createElement('button'); h.ctx._updateFindingsButtonUi(b, row); return [b.title, b.getAttribute('aria-label')]; };
        console.log(JSON.stringify([
          read({ work_count: 5, open_finding_count: 3, pending_proposal_count: 2 }),
          read({ work_count: 2, open_finding_count: 0, pending_proposal_count: 2 }),
          read(null),
        ]));
        """,
    )
    both = "3 chỗ nên xem và 2 đề xuất chờ duyệt"
    assert out == [[both, f"Kiểm tra, {both}"], ["2 đề xuất chờ duyệt", "Kiểm tra, 2 đề xuất chờ duyệt"], ["", None]]


def test_focus_button_is_right_after_moving_to_another_chapter(tmp_path: Path) -> None:
    """Dòng 11: đang viết tập trung mà trang dựng lại thì nút vẫn ghi Thoát, bấm là thoát."""
    out = _text(
        tmp_path,
        """
        const shell = h.doc.getElementById('app-shell');
        const btn = () => h.appRoot.querySelector('#btn-editor-focus');
        const look = () => [shell.getAttribute('data-focus'), btn().getAttribute('aria-pressed'), btn().textContent];
        await go(EDIT);
        btn().click();
        const inFocus = look();
        await go('#/shelf'); shell.setAttribute('data-focus', 'on'); await go(EDIT);
        const again = look();
        btn().click();
        console.log(JSON.stringify({ on: inFocus, again, off: look()[0] }));
        """,
    )
    assert out["on"] == out["again"] == ["on", "true", "Thoát viết tập trung"]
    assert out["off"] is None


def test_second_press_while_the_picture_sinks_calls_it_off(tmp_path: Path) -> None:
    """Dòng 115: tranh chìm xong thì báo vào; thôi giữa chừng thì bỏ mọi hiệu ứng và không vào nữa."""
    out = _text(
        tmp_path,
        """
        h.ctx._isMotionEnabled = () => true;
        let moves = [], done = 0;
        const head = { getBoundingClientRect: () => ({ bottom: 200 }), animate() {
          const move = { isOff: false, cancel() { this.isOff = true; this.stop(new Error('AbortError')); } };
          move.finished = new Promise((ok, stop) => { Object.assign(move, { ok, stop }); });
          moves.push(move); return move;
        } };
        const sink = () => { moves = []; return h.ctx._sinkPicture(head, () => { done += 1; }); };
        sink(); moves.forEach((m) => m.ok()); await h.flush(5);
        const whole = done;
        sink().cancel(); await h.flush(5);
        console.log(JSON.stringify({ whole, after: done, off: moves.every((m) => m.isOff) }));
        """,
    )
    assert out == {"whole": 1, "after": 1, "off": True}


def test_next_button_stays_while_the_title_is_saved(tmp_path: Path) -> None:
    """Dòng 31: rời ô tên chương thì nút ở dòng Việc tiếp theo không bị thay, kẻo cú bấm đang dở rơi mất."""
    out = _text(
        tmp_path,
        """
        await go(EDIT);
        // Lưu một lần cho trang đọc lại sách xong đã
        typeName('Tên một'); nameBox().blur(); await h.flush(60);
        const next = () => h.appRoot.querySelector('.next');
        const before = next();
        typeName('Tên mới');
        nameBox().blur();
        const during = next() === before;
        await h.flush(60);
        console.log(JSON.stringify([Boolean(before), during, next() === before]));
        """,
    )
    assert out == [True, True, True]


def test_pasted_loose_accents_count_as_saved(tmp_path: Path) -> None:
    """Dòng 119: chữ dấu rời lưu xong thì trang coi là đã lưu; gõ thêm thì lại là chưa lưu."""
    out = _text(
        tmp_path,
        """
        await go(EDIT);
        typeAt(0, ' tiếng gió'.normalize('NFD'));
        const open = h.win.fetch;
        h.win.fetch = async (url, o = {}) => (o.method === 'POST' && url === SAVE
          ? reply(201, { ...__DATA__.ch1V2, id: 999, source: 'manual', content: JSON.parse(o.body).content.normalize('NFC') }) : open(url, o));
        const typed = h.ctx.isEditorDirty();
        await click('Lưu');
        const saved = h.ctx.isEditorDirty();
        typeAt(0, 'X');
        console.log(JSON.stringify([typed, saved, h.ctx.isEditorDirty()]));
        """,
    )
    assert out == [True, False, True]


def test_step_time_waits_for_the_real_clock(tmp_path: Path) -> None:
    """Dòng 26: tải lại ở bước Sửa văn thì chưa ghi giờ tới khi máy chủ báo; kênh hỏng thì ghi giờ của bước."""
    out = _live(
        tmp_path,
        """
        setRun('refining');
        await go(LIVE);
        const early = screen();
        stream().send('state', { stage: 'receiving', elapsed_ms: 17000, first_token_ms: 900 });
        const told = screen().detail;
        await go('#/shelf'); await go(LIVE);
        const reloaded = screen().detail;
        stream().onerror(); await h.flush(40);
        console.log(JSON.stringify({ title: early.title, early: early.detail, told, wait: reloaded, broken: screen().detail }));
        """,
    )
    assert out["title"] and out["early"] == out["wait"] == ""
    assert "đã chạy 17 giây" in out["told"]
    assert "bước này đã chạy" in out["broken"]


@pytest.mark.parametrize(("later", "wrote"), [(True, True), (True, False), (False, False)])
def test_old_run_shows_its_own_text(tmp_path: Path, later: bool, wrote: bool) -> None:
    """Dòng 27: lượt đã xong của chương đã viết lại thì hiện chữ của lượt ấy, không hiện chữ mới của chương.

    Lượt sau hỏng trước khi viết ra chữ thì chương chưa được viết lại.
    """
    out = _live(
        tmp_path,
        """
        setRun('done', { draft_chapter_version_id: 501, created_at: '2026-12-01T08:00:00+07:00' });
        const mine = replies[ONE], own = `/api/chapters/${C1}`;
        const later = { ...mine, id: RUN + 5, draft_chapter_version_id: __DATA__.wrote ? 504 : null, created_at: '2026-12-02T08:00:00+07:00' };
        replies[`${own}/writing_runs`] = __DATA__.later ? [later, mine] : [mine];
        replies[`${own}/chapter_versions`] = [
          { id: 500, source: 'ai_refine', created_at: '2026-11-30T08:00:00+07:00' },
          { id: 501, source: 'ai_draft', created_at: '2026-12-01T08:10:00+07:00' },
          { id: 502, source: 'ai_refine', created_at: '2026-12-01T08:20:00+07:00' },
          { id: 503, source: 'manual', created_at: '2026-12-01T09:00:00+07:00' },
          { id: 504, source: 'ai_draft', created_at: '2026-12-02T08:10:00+07:00' },
        ];
        for (const id of [500, 501, 502, 503, 504]) replies[`${own}/chapter_versions/${id}`] = { id, content: `Bản ${id}.` };
        await go(LIVE);
        console.log(JSON.stringify(screen()));
        """,
        later=later,
        wrote=wrote,
    )
    assert (out["text"] == "Bản 502.") is wrote
    assert ("đã được viết lại sau đó" in out["note"]) is wrote


def test_first_draft_does_not_name_a_missing_save(tmp_path: Path) -> None:
    """Dòng 121: chương chưa lưu lần nào thì khung bản nháp không nói "Bản đã lưu lúc chưa lưu"."""
    out = _text(
        tmp_path,
        """
        const chapter = replies[`/api/chapters/${C1}`];
        replies[`/api/chapters/${C1}`] = { ...chapter, current_chapter_version_id: null };
        await openWithDraftA();
        console.log(JSON.stringify([asks(), h.appRoot.textContent]));
        """,
    )
    assert out[0] is True
    assert "Chương này chưa có bản lưu nào." in out[1]
    assert "lúc chưa lưu" not in out[1]


@pytest.mark.parametrize(
    ("drop", "want"),
    [("", "Còn 1 chỗ ưu tiên sửa và 1 chỗ nên xem. "), ("warnings", "Còn 1 chỗ ưu tiên sửa. "), ("errors", "Còn 1 chỗ nên xem. ")],
)
def test_outline_next_line_only_names_what_there_is(outline, drop: str, want: str) -> None:  # noqa: F811
    """Dòng 33: loại chỗ cần xem nào bằng 0 thì không kể."""
    out = outline(
        """
        for (const gate of D.ch2StepDetail.gate_results_json) if (D.drop) gate[D.drop] = [];
        await open(); await fillBeats();
        out.next = box.querySelector('.next-text').textContent;
        """,
        drop=drop,
    )
    assert out["next"].startswith(want)


def test_reason_is_not_said_twice(outline) -> None:  # noqa: F811
    """Dòng 38: AI đã viết sẵn chữ "vì" thì chi tiết cảnh không ghi "Vì vì"."""
    out = outline(
        """
        const plan = JSON.parse(D.ch2StepDetail.output_text);
        plan.scenes[0].beats[0].because = 'vì Hiền cần tìm linh kiện';
        plan.scenes[0].beats[1].because = 'Vị khách hẹn trước';
        D.ch2StepDetail.output_text = JSON.stringify(plan);
        await open();
        box.querySelectorAll('button').filter((b) => b.textContent.includes('Xem chi tiết cảnh')).forEach((b) => b.click());
        out.all = box.textContent;
        """
    )
    assert "VìHiền cần tìm linh kiện" in out["all"]
    assert "VìVị khách hẹn trước" in out["all"]


def test_ai_call_detail_shows_switches_and_notes(tmp_path: Path) -> None:
    """Dòng 103: ngăn chi tiết có phần công tắc đã dùng và các điều Nên xem của bước tự kiểm."""
    seed = _Seed(tmp_path)
    seed.write(("outline", seed.ch[0], 1, None))
    out = _calls(
        seed,
        """
        vm.runInContext(fs.readFileSync(path.join(REPO, 'web/js/presets.js'), 'utf8'), h.ctx);
        await open();
        await h.ctx.openAiCallDetailDrawer(data.steps[0].id);
        show(h.doc.querySelectorAll('.srow').map((r) => [r.querySelector('.srow-t').textContent, r.querySelector('.srow-b').textContent]));
        """,
        detail={
            "switches_json": {"brief_enabled": True, "auto_refine": False, "refine_unit": "chapter"},
            "gate_results_json": [{"gate": "outline", "result": "passed", "errors": [], "warnings": [{"code": "K6", "message": "Thiếu lý do."}]}],
        },
    )
    rows = dict(out)
    assert rows["Công tắc"].split("\n") == [
        "Chuẩn bị cảnh trước khi viết: Bật",
        "Tự sửa văn sau khi viết: Tắt",
        "Cách sửa văn: Viết lại cả chương",
    ]
    assert rows["Cửa kiểm"] == "Đạt\nNên xem:\n- Thiếu lý do."


@pytest.mark.parametrize("moved", [True, False])
def test_filter_changed_while_loading_opens_nothing(tmp_path: Path, moved: bool) -> None:
    """Dòng 45: phần cũ đang tải mà đổi bộ lọc thì lượt đầu của bộ lọc mới không tự mở; không đổi thì vẫn mở sẵn."""
    seed = _Seed(tmp_path)
    run = seed.write(("outline", seed.ch[0], 1, None), run=(seed.ch[0], "done", None))
    _fill(seed, 505)
    seed.write(("draft", seed.ch[0], 1, None), run=run)
    seed.write(("draft", seed.ch[1], 1, None), run=(seed.ch[1], "done", None))
    out = _calls(
        seed,
        """
        let release;
        waitOlder = new Promise((r) => { release = r; });
        h.ctx.renderBookAiCallsScreen(h.root, data.book, String(data.ch[0]));
        await wait();
        if (data.moved) {
          const pick = h.root.querySelectorAll('select')[0];
          pick.value = String(data.ch[1]);
          pick.dispatchEvent('change');
        }
        release();
        await wait(); await wait();
        show(runs()[0].isOpen);
        """,
        moved=moved,
    )
    assert out is not moved


def test_reverting_shows_it_is_saving(reviewed) -> None:  # noqa: F811
    """Dòng 44: trả một đoạn thì nút ghi Đang lưu và khóa; hỏng thì trở lại như cũ để bấm lại."""
    out = reviewed(
        """
        await open('compare');
        const find = () => panel().querySelector('.kt-cmp-one .row-act button');
        const label = find().textContent;
        fail[`POST /api/chapters/${CH}/chapter_versions`] = 500;
        const b = find();
        b.click();
        out.during = [b.textContent, b.disabled, btn('Dùng lại cả bản trước…').disabled];
        await h.flush(12);
        out.failed = [find().textContent === label, find().disabled];
        """
    )
    assert out == {"during": ["Đang lưu…", True, True], "failed": [True, False]}


def test_narrow_note_stays_off_the_writing_scene(tmp_path: Path) -> None:
    """Dòng 30: thu hẹp cửa sổ lúc ở cảnh AI viết thì lời nhắc màn hẹp không đè lên cảnh; sang màn thường thì hiện."""
    out = _live(
        tmp_path,
        """
        const note = h.doc.createElement('div');
        note.id = 'narrow-note';
        h.body.appendChild(note);
        h.win.innerWidth = 700;
        const narrow = () => { h.ctx._syncNarrowNote(); return note.hidden; };
        setRun('refining');
        await go(LIVE);
        const live = narrow();
        await go(EDIT);
        console.log(JSON.stringify([live, narrow()]));
        """,
    )
    assert out == [True, False]


def test_writing_scene_reaches_the_window_edge() -> None:
    """Dòng 29: cảnh AI viết không chừa lề cho thanh cuộn."""
    rule = re.search(r"html:has\(([^)]*)\) \{\s*scrollbar-gutter: auto;", _CSS)
    assert rule and ".live-screen" in rule.group(1)
