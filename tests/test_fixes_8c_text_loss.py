"""GĐ8c, sửa lỗi nhỏ phần 1: các chỗ làm mất chữ hoặc chặn việc (dòng 12, 15, 16, 17, 43, 50, 59, 71, 86, 95, 117)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import test_ui_presets_8b9b as presets_base
from tests.test_ui_book_setup_8d4 import _run as _setup
from tests.test_ui_character_area_8b5 import _character_area_book  # noqa: F401
from tests.test_ui_character_card_8c8 import _node
from tests.test_ui_presets_8c11 import _HELPERS as _PRESET_HELPERS
from tests.test_ui_world_8c10 import _run as _world
from tests.test_ui_writing_8c5 import _drafts

data = presets_base.data

_MORE = r"""
const KEY = `novelapp_chapter_draft_${C1}`;
const store = () => JSON.parse(h.ctx.localStorage.getItem(KEY) || '[]');
const texts = () => store().map((d) => [d.content.includes(A), d.content.includes(B2), d.content.includes(' Thêm.')]);
// Thẻ khác ghi tiếp vào bản nháp của nó; trình duyệt báo cho thẻ này, hoặc chưa kịp báo
const otherTabTypes = (told) => {
  const list = store(); list[0].content += ' Thêm.'; h.ctx.localStorage.setItem(KEY, JSON.stringify(list));
  if (told) h.win.dispatchEvent({ type: 'storage', key: KEY });
};
const fill = () => { const real = h.ctx.localStorage.setItem; const was = h.ctx.localStorage.getItem(KEY)?.length || 0;
  h.ctx.localStorage.setItem = (k, v) => { if (String(v).length > was + 40) throw new Error('QuotaExceededError'); return real.call(h.ctx.localStorage, k, v); };
  return () => { h.ctx.localStorage.setItem = real; }; };
"""


def _text(tmp_path: Path, script: str, **extra) -> dict:
    return _drafts(tmp_path, _MORE + script, **extra)


def test_unreadable_text_never_opens_blank_paper(tmp_path: Path) -> None:
    """Dòng 12: không đọc được chữ thì báo lỗi kèm nút tải lại, không có giấy để gõ đè."""
    out = _text(
        tmp_path,
        """
        const url = `${SAVE}/${replies[`/api/chapters/${C1}`].current_chapter_version_id}`;
        broken.add(url);
        await go(EDIT);
        const bad = [h.appRoot.querySelectorAll('p.para-p').length, h.appRoot.textContent.includes('Chưa tải được chữ của chương')];
        broken.delete(url);
        await click('Tải lại');
        console.log(JSON.stringify({ bad, again: value().length > 0 }));
        """,
    )
    assert out == {"bad": [0, True], "again": True}


@pytest.mark.parametrize("told", [True, False])
def test_draft_typed_on_in_another_tab_is_not_lost(tmp_path: Path, told: bool) -> None:
    """Dòng 15: thẻ khác gõ tiếp sau khi trang này mở thì "Dùng lại" lấy bản mới nhất."""
    out = _text(
        tmp_path,
        """
        await openWithDraftA();
        otherTabTypes(__DATA__.told);
        await click('Dùng lại chữ chưa lưu');
        console.log(JSON.stringify({ text: value().includes(A) && value().endsWith(' Thêm.'), kept: texts() }));
        """,
        told=told,
    )
    assert out == {"text": True, "kept": [[True, False, True]]}


def test_drop_waits_when_draft_just_grew(tmp_path: Path) -> None:
    """Dòng 15: bấm Bỏ mà bản nháp vừa có thêm chữ chưa hiện ra thì chưa bỏ; bấm lần nữa mới bỏ."""
    out = _text(
        tmp_path,
        """
        await openWithDraftA();
        otherTabTypes(false);
        await click('Bỏ bản nháp');
        const first = [asks(), texts()];
        await click('Bỏ bản nháp');
        console.log(JSON.stringify({ first, end: [asks(), texts()] }));
        """,
    )
    assert out == {"first": [True, [[True, False, True]]], "end": [False, []]}


def test_undo_does_not_overwrite_the_other_tab(tmp_path: Path) -> None:
    """Dòng 15: dùng lại bản nháp, thẻ kia ghi tiếp, lùi rồi làm lại: bản của thẻ kia còn nguyên."""
    out = _text(
        tmp_path,
        """
        await openWithDraftA();
        const theirs = store()[0];
        await click('Dùng lại chữ chưa lưu');
        h.ctx.localStorage.setItem(KEY, JSON.stringify([...store(), { ...theirs, content: theirs.content + ' Thêm.' }]));
        await ctrlZ();
        const undone = texts();
        await ctrlZ({ shiftKey: true });
        console.log(JSON.stringify({ undone, redone: texts() }));
        """,
    )
    assert out == {"undone": [[True, False, True], [True, False, False]], "redone": [[True, False, True], [True, False, False]]}


def test_text_typed_before_using_draft_waits_in_the_box(tmp_path: Path) -> None:
    """Dòng 16: chữ gõ trước khi bấm "Dùng lại" còn lấy được sau hơn 80 phím, và sau khi mở lại trang."""
    out = _text(
        tmp_path,
        """
        await openWithDraftA();
        typeAt(1, B2);
        await click('Dùng lại chữ chưa lưu');
        for (let i = 0; i < 90; i += 1) typeAt(0, 'x');
        await pause();
        for (let i = 0; i < 90; i += 1) await ctrlZ();
        await pause();
        const box = [asks(), ...has()];
        await crash();
        await click('Dùng lại chữ chưa lưu');
        const newest = has();
        await click('Dùng lại chữ chưa lưu');
        console.log(JSON.stringify({ box, newest, other: has(), left: texts().length }));
        """,
    )
    assert out["box"] == [True, True, False]
    assert sorted([out["newest"], out["other"]]) == [[False, True], [True, False]]
    assert out["left"] == 2


def test_full_storage_keeps_the_draft_after_undo(tmp_path: Path) -> None:
    """Dòng 17: bộ nhớ đầy, dùng lại rồi lùi thì bản nháp vẫn nằm trong trình duyệt; gõ thêm mà không giữ được thì báo."""
    out = _text(
        tmp_path,
        """
        await openWithDraftA();
        const free = fill();
        await click('Dùng lại chữ chưa lưu');
        await ctrlZ();
        await pause();
        const undone = texts(), quiet = h.toast.textContent.includes('hết chỗ');
        typeAt(1, B2.repeat(30));
        await pause();
        const said = h.toast.textContent.includes('Trình duyệt hết chỗ'), kept = texts();
        h.ctx.window.location.hash = '#/shelf';
        await h.flush(40);
        const leave = h.dialog.textContent.includes('đi mà không lưu thì chữ ấy mất');
        free();
        console.log(JSON.stringify({ undone, quiet, said, kept, leave }));
        """,
    )
    assert out == {"undone": [[True, False, False]], "quiet": False, "said": True, "kept": [[True, False, False]], "leave": True}


def test_draft_is_written_when_page_closes_at_once(tmp_path: Path) -> None:
    """Đóng trang ngay sau phím cuối, chưa tới lượt hẹn giờ: chữ ấy vẫn vào bản nháp."""
    out = _text(
        tmp_path,
        """
        await go(EDIT);
        typeAt(0, A);
        h.win.dispatchEvent({ type: 'beforeunload', preventDefault() {} });
        console.log(JSON.stringify({ kept: texts() }));
        """,
    )
    assert out == {"kept": [[True, False, False]]}


def test_saved_text_in_another_accent_form_leaves_no_draft(tmp_path: Path) -> None:
    """Chữ dán vào ở dạng dấu rời, máy chủ lưu ở dạng dấu chuẩn: lưu xong không còn bản nháp thừa."""
    out = _text(
        tmp_path,
        """
        await go(EDIT);
        typeAt(0, ' tiếng'.normalize('NFD'));
        await pause();
        const before = store().length, typed = h.appRoot.querySelector('#paras p.para-p').textContent;
        const open = h.win.fetch;
        h.win.fetch = async (url, o = {}) => (o.method === 'POST' && url === SAVE
          ? reply(201, { ...__DATA__.ch1V2, id: 999, source: 'manual', content: value().normalize('NFC') }) : open(url, o));
        await click('Lưu');
        await pause();
        console.log(JSON.stringify([typed !== typed.normalize('NFC'), before, store().length]));
        """,
    )
    assert out == [True, 1, 0]


def test_redraw_waits_for_composing(tmp_path: Path) -> None:
    """Dòng 117: đang ghép dấu mà lưu thì đoạn đang gõ giữ nguyên trên trang; ghép xong mới vẽ lại."""
    out = _text(
        tmp_path,
        """
        await go(EDIT);
        const host = h.appRoot.querySelector('#paras'), para = () => h.appRoot.querySelector('#paras p.para-p');
        const first = para();
        host.dispatchEvent({ type: 'compositionstart' });
        typeAt(0, ' đươ');
        await click('Lưu');
        const during = para() === first;
        typeAt(0, 'ng');
        host.dispatchEvent({ type: 'compositionend' });
        await h.advanceTimers(10);
        await h.flush(20);
        console.log(JSON.stringify({ sent: posted.length, during, after: para() !== first, text: value().includes(' đương') }));
        """,
    )
    assert out == {"sent": 1, "during": True, "after": True, "text": True}


@pytest.mark.parametrize("choice", ["Lập dàn ý luôn", "Thôi"])
def test_rewrite_goes_on_when_previous_chapter_changed(tmp_path: Path, choice: str) -> None:
    """Dòng 43: chương trước đã sửa thì hỏi, có lối lập dàn ý luôn; chọn Thôi thì hộp và định hướng còn nguyên."""
    out = _text(
        tmp_path,
        """
        const runs = [], open = h.win.fetch;
        h.win.fetch = async (url, o = {}) => {
          if (o.method !== 'POST' || url !== '/api/writing_runs') return open(url, o);
          runs.push(JSON.parse(o.body));
          return runs.at(-1).ignore_previous_resave ? reply(200, { id: 5, chapter_id: C1, status: 'outlining' })
            : reply(409, { code: 'PREVIOUS_CHAPTER_NEEDS_RESAVE', detail: 'x', previous_chapter_id: 7, previous_chapter_number: 21, chapter_number: 22 });
        };
        const answer = h.ctx._createRewriteRun(C1, 'Chậm lại');
        await h.flush(40);
        const box = h.dialog;
        const said = box.textContent.includes('Chương 21 đã sửa');
        box.querySelectorAll('button').find((b) => b.textContent.trim() === __DATA__.choice).click();
        const run = await answer;
        console.log(JSON.stringify({ said, run: run && run.id, runs: runs.map((r) => [r.direction, r.rewrite, Boolean(r.ignore_previous_resave)]) }));
        """,
        choice=choice,
    )
    first = ["Chậm lại", True, False]
    if choice == "Thôi":
        assert out == {"said": True, "run": None, "runs": [first]}
    else:
        assert out == {"said": True, "run": 5, "runs": [first, ["Chậm lại", True, True]]}


def test_design_sends_only_fields_the_server_knows(_character_area_book) -> None:  # noqa: F811
    """Dòng 50: nhân vật còn mục hồ sơ kiểu cũ vẫn soạn được."""
    client, _, seed = _character_area_book
    out = _node(client, seed, r"""
const person={id:9,tier:'main',core_json:{identity:'Lái đò',look_build:'Cao',values:'Thật thà'}};
const schema=data.responses['/api/character_card_schema'];
data.writes={'POST /api/characters/9/card_suggest':{body:{}}};
await ctx._charDesignRun({person,schema,path:'/api/characters/9',redraw(){}}).catch(()=>{});
console.log(JSON.stringify({sent:writes.map(w=>w.body.current_fields)}));
""")
    assert out == {"sent": [{"identity": "Lái đò"}]}


def test_lifting_asks_before_dropping_the_new_person(_character_area_book) -> None:  # noqa: F811
    """Dòng 59: thẻ "Người mới" còn chữ thì nâng hạng phải hỏi; không có chữ thì không hỏi."""
    client, _, seed = _character_area_book
    out = _node(client, seed, r"""
const confirmBox=()=>doc.getElementById('ui-confirm-dialog');
const asking=()=>Boolean(confirmBox() && !confirmBox().hidden);
await render([]);
await click('Thêm nhân vật');
input(dialog,'input','Lan');
await click('Nâng người thoáng qua',dialog);
await click('Nâng hạng và mở thẻ',dialog);
const asked=[asking(),writes.length];
await click('Ở lại sửa',confirmBox());
const stayed=[dialog.hidden,writes.length];
await click('Người mới',dialog);
const kept=dialog.querySelector('input').value;
input(dialog,'input','');
await click('Nâng người thoáng qua',dialog);
await click('Nâng hạng và mở thẻ',dialog);
console.log(JSON.stringify({asked,stayed,kept,plain:[asking(),writes.length]}));
""")
    assert out == {"asked": [True, 0], "stayed": [False, 0], "kept": "Lan", "plain": [False, 1]}


def test_world_screens_say_when_books_cannot_load(tmp_path: Path) -> None:
    """Dòng 71: không tải được danh sách sách hay bối cảnh thì có lời báo và nút tải lại chạy được."""
    _world(
        r"""
  for (const [part, what] of [['/api/books', 'danh sách sách'], ['/setting_profile', 'bối cảnh của sách']]) {
    await check(what, async () => {
      failGet = part; await render(); assert.ok(has('Chưa tải được ' + what), appRoot.textContent);
      failGet = ''; await press(button('Tải lại')); assert.ok(!has('Chưa tải được') && find('#pf-edit'));
    });
  }
""",
        tmp_path,
    )


@pytest.mark.parametrize("same", [True, False])
def test_saving_again_after_a_lost_answer(same: bool, data, tmp_path: Path) -> None:  # noqa: F811
    """Dòng 86: máy chủ đã ghi đúng bản này thì coi như lưu xong; khác thật thì vẫn hiện bảng chọn."""
    presets_base._run_page_case(
        _PRESET_HELPERS
        + "const SAME = "
        + json.dumps(same)
        + r""";
  await freshPresets('style'); await settle();
  type($('tl-style'), 'Giọng mới'); await settle();
  let n = 0;
  routes['PUT /api/presets'] = (b) => { n += 1; if (n === 1) throw makeApiErr(500, 'er_unknown', 'x');
    throw conflictErr(SAME ? b.config_json : { ...b.config_json, [Object.keys(b.config_json).find((k) => b.config_json[k] === 'Giọng mới')]: 'Giọng khác' }); };
  await saveNow(); ok(barBtn('Lưu'), 'Lần đầu lỗi thì thanh Lưu còn');
  const stored = copy(lastCfg()), read = routes['GET /api/presets'];
  routes['GET /api/presets'] = (...a) => ({ ...read(...a), config_json: stored });
  await saveNow();
  eq(Boolean(appRoot.querySelector('table')), !SAME);
  ok(!appRoot.querySelector('.savebar'), 'Không còn thanh Lưu');
  eq($('tl-style').value, 'Giọng mới');
""",
        data,
        tmp_path,
    )


def test_half_typed_terms_ask_before_leaving() -> None:
    """Dòng 95: cặp mới điền một ô thì rời phần phải hỏi một lần; ở lại thì chữ còn, bỏ thì đi được."""
    res = _setup(
        """
        const out = {}, id = 'bs-x-10-12-second-listener_term';
        const box = () => [h.doc.getElementById('ui-confirm-dialog'), h.dialog || h.doc.getElementById('ui-dialog')].find((d) => d && !d.hidden);
        const pick = async (label) => { h.findButtonsByText(box(), label)[0].click(); await h.tick(20); };
        Object.getPrototypeOf(h.appRoot).blur = () => { h.doc.activeElement = h.body; };
        db = atPart('character', { cards: [] });
        await open();
        const saved = el(id).value;
        el(id).value = '';
        await press('Về thế giới');
        out.asked = [Boolean(box()), box() && box().textContent.includes('còn chữ chưa lưu')];
        await pick('Ở lại sửa');
        out.stayed = [Boolean(box()), el(id).value, h.doc.activeElement.id === id];
        await press('Về thế giới');
        await pick('Bỏ và đi tiếp');
        out.left = [Boolean(box()), Boolean(el(id)), calls.length, saved !== ''];
        console.log(JSON.stringify(out));
        """
    )
    assert res == {"asked": [True, True], "stayed": [False, "", True], "left": [False, False, 0, True]}
