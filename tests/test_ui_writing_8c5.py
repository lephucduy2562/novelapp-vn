"""Trang viết 8c.5. Lượt 1: mọi thông tin của chương tải lại qua một hàm (reloadChapterInfo), câu trả lời cũ về muộn thì bỏ.
Lượt 2: tên chương lưu riêng với chữ, mỗi lúc một khung báo, menu Nhờ AI.
Lượt 3: tờ giấy (vạch sửa văn, số khoanh, tìm), cột bên năm chuyện, Sửa văn lại.
Lượt 4: trang đọc (đầu trang, mục lục, nút Aa), đổi Viết | Đọc vẫn ở đoạn đang xem."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.style_check import split_text_parts
from tests.test_fixes_8b11 import _PAPER, _run

_EDITOR = Path(__file__).resolve().parents[1] / "web/js/editor.js"

_TOOLS = (
    _PAPER
    + r"""
const EDIT = `#/chapters/${C1}/edit`, NONE = { work_count: 0, has_pending_bundle: false };
const on = (cur, rec, over = NONE) => setLedger({ current_chapter_version_id: cur, summarized_chapter_version_id: rec, needs_resave: cur !== rec }, over);
const banner = () => Boolean(pick('Mở bản mới'));
const focus = async () => { h.doc.dispatchEvent('visibilitychange'); await h.flush(40); };
const now = () => ({ lines: shown().lines, next: around().next, chron: chronLine(), toc: around().toc, rail: around().rail, count: shown().count });
const broken = new Set(), base = h.win.fetch;
let nextId = 999;
h.win.fetch = async (url, o = {}) => {
  if (o.method === 'POST' && url === SAVE) {
    const v = { ...__DATA__.ch1V2, id: nextId, source: 'manual', content: JSON.parse(o.body).content };
    nextId += 1;
    replies[`${SAVE}/${v.id}`] = v;
    on(v.id, V1);
    return reply(200, v);
  }
  if (broken.has(url)) return reply(500, { detail: 'hỏng' });
  return base(url, o);
};
replies[OPEN] = [];
replies[`${SAVE}/${V2}`] = __DATA__.ch1V2;
"""
)


def _go(tmp_path: Path, script: str, **extra) -> dict:
    return _run(tmp_path, _TOOLS + script, **extra)


def test_only_one_reload_function() -> None:
    """Sau khi màn đã dựng, chỉ reloadChapterInfo được đọc lại chương và Tổng quan."""
    source = _EDITOR.read_text(encoding="utf8")
    after_build = source[source.index("container.appendChild(outlineScreen);") :]
    reads_chapter = re.findall(r"callApi\(`/api/chapters/\$\{chapterId\}`(?!, \{\s*method)", after_build)
    assert len(reads_chapter) == 1
    assert len(re.findall(r"callApi\(`/api/books/\$\{chapter\.book_id\}/overview`", after_build)) == 1
    assert len(re.findall(r"\n\s+needsResave = Boolean\(fresh\.needs_resave\)", after_build)) == 1


@pytest.mark.parametrize("way", ["save", "open"])
def test_old_version_number_after_text_changed(tmp_path: Path, way: str) -> None:
    """Lỗi R: số bản cũ về sau khi đã Lưu hoặc đã mở bản mới thì không mời mở bản cũ, chữ còn nguyên."""
    out = _go(
        tmp_path,
        """
        on(V1, V1);
        await go(EDIT);
        held[CHAPTER] = [];
        await focus();
        const old = held[CHAPTER];
        delete held[CHAPTER];
        if (__DATA__.way === 'save') { typePaper(' Một.'); pick('Lưu').click(); await h.flush(60); }
        else { on(V2, V2); await focus(); pick('Mở bản mới').click(); await h.flush(60); }
        typePaper(' Hai.');
        const before = paper();
        for (const go of old) go();
        await h.flush(60);
        console.log(JSON.stringify({ count: old.length, banner: banner(), same: before === paper() }));
        """,
        way=way,
    )
    assert out == {"count": 1, "banner": False, "same": True}


def test_older_offer_does_not_cover_newer_one(tmp_path: Path) -> None:
    """Nội dung bản 2 về sau khi khung đã mời bản 3: khung vẫn mời bản 3."""
    out = _go(
        tmp_path,
        """
        on(V1, V1);
        await go(EDIT);
        on(V2, V1);
        held[`${SAVE}/${V2}`] = [];
        await focus();
        replies[`${SAVE}/999`] = { ...__DATA__.ch1V2, id: 999, source: 'manual', content: 'Bản ba.' };
        on(999, V1);
        await focus();
        const first = banner(), count = await release(`${SAVE}/${V2}`);
        pick('Mở bản mới').click();
        await h.flush(60);
        console.log(JSON.stringify({ first, count, paper: paper() }));
        """,
    )
    assert out["first"] and out["count"] == 1 and "Bản ba." in out["paper"]


@pytest.mark.parametrize(("part", "when"), [("CHAPTER", "later"), ("OVERVIEW", "later"), ("OVERVIEW", "open")])
def test_failed_read_heals_on_next_ask(tmp_path: Path, part: str, when: str) -> None:
    """Đọc hỏng, kể cả Tổng quan hỏng ngay lúc mở màn: lần quay lại thẻ sau phải khớp lúc mở lại."""
    out = _go(
        tmp_path,
        """
        const url = __DATA__.part === 'CHAPTER' ? CHAPTER : OVERVIEW;
        on(V2, V1);
        if (__DATA__.when === 'open') broken.add(url);
        await go(EDIT);
        on(V2, V2, { work_count: 2, has_pending_bundle: true });
        broken.add(url);
        await focus();
        broken.delete(url);
        await focus();
        const healed = now();
        await reopen();
        console.log(JSON.stringify({ healed, reopened: now() }));
        """,
        part=part,
        when=when,
    )
    for key in ("lines", "next", "chron", "rail", "count"):
        assert out["healed"][key] == out["reopened"][key], key
    assert out["healed"]["count"] == 2


def test_older_answer_still_used_when_newer_ask_failed(tmp_path: Path) -> None:
    """Lần hỏi sau hỏng thì câu trả lời của lần trước vẫn dùng được, không bị bỏ oan."""
    out = _go(
        tmp_path,
        """
        on(V1, V1);
        await go(EDIT);
        on(V2, V2);
        held[CHAPTER] = [];
        await focus();
        const old = held[CHAPTER];
        delete held[CHAPTER];
        broken.add(CHAPTER);
        await focus();
        const before = banner();
        for (const go of old) go();
        await h.flush(60);
        console.log(JSON.stringify({ before, after: banner() }));
        """,
    )
    assert out == {"before": False, "after": True}


def test_ask_dropped_while_saving_is_asked_again(tmp_path: Path) -> None:
    """Quay lại thẻ lúc đang Lưu, rồi Lưu hỏng: app tự hỏi lại, báo được bản mới của thẻ kia mà không cần quay lại lần nữa."""
    out = _go(
        tmp_path,
        """
        on(V1, V1);
        await go(EDIT);
        const inner = h.win.fetch;
        let free = null;
        h.win.fetch = async (url, o = {}) => {
          if (o.method !== 'POST' || url !== SAVE) return inner(url, o);
          await new Promise((done) => { free = done; });
          return reply(500, { detail: 'hỏng' });
        };
        typePaper(' Một.');
        pick('Lưu').click();
        await h.flush(20);
        on(V2, V1);
        await focus();
        const during = banner();
        free();
        await h.flush(60);
        console.log(JSON.stringify({ during, after: banner(), kept: paper().includes('Một.') }));
        """,
    )
    assert out == {"during": False, "after": True, "kept": True}


# ---------- lượt 2: khung trang viết ----------

_FRAME = (
    _TOOLS
    + r"""
const patched = [], posted = [], fail = { title: false, text: false };
const inner = h.win.fetch;
h.win.fetch = async (url, o = {}) => {
  if (o.method === 'PATCH' && url === CHAPTER) {
    patched.push(JSON.parse(o.body));
    if (fail.title) return reply(500, { detail: 'hỏng' });
    setLedger({ title: patched.at(-1).title }, { title: patched.at(-1).title });
    return reply(200, replies[CHAPTER]);
  }
  if (o.method === 'POST' && url === SAVE) {
    posted.push(JSON.parse(o.body));
    if (fail.text) return reply(500, { detail: 'hỏng' });
  }
  return inner(url, o);
};
const nameBox = () => h.appRoot.querySelector('.ch-name');
const wireName = () => { nameBox().blur = () => { h.doc.activeElement = h.body; nameBox().dispatchEvent({ type: 'blur' }); }; };
const typeName = (v) => { wireName(); nameBox().focus(); nameBox().value = v; nameBox().dispatchEvent({ type: 'input' }); };
const key = async (el, k, more = {}) => { el.dispatchEvent({ type: 'keydown', key: k, preventDefault() {}, stopPropagation() {}, ...more }); await h.flush(40); };
const saveBox = () => h.appRoot.querySelector('.save');
const saveButton = () => pick('Lưu') || pick('Lưu lại');
const state = () => ({ mark: saveBox().dataset.s, both: saveBox().title.replace(/ lúc [\d:]+/g, ''), button: saveButton().textContent.trim() });
on(V2, V2);
"""
)


def _frame(tmp_path: Path, script: str, **extra) -> dict:
    return _run(tmp_path, _FRAME + script, **extra)


@pytest.mark.parametrize("how", ["button", "ctrl_s"])
@pytest.mark.parametrize(("bad_title", "bad_text"), [(False, False), (True, False), (False, True), (True, True)])
def test_title_and_text_saved_apart(tmp_path: Path, bad_title: bool, bad_text: bool, how: str) -> None:
    """Phần này hỏng thì phần kia vẫn được lưu; dấu báo đúng phần hỏng; Lưu lại chỉ gửi phần còn dở."""
    out = _frame(
        tmp_path,
        """
        await go(EDIT);
        typeName('Tên mới');
        typePaper(' Chữ mới.');
        const dirty = state();
        fail.title = __DATA__.bad_title; fail.text = __DATA__.bad_text;
        const save = async () => {
          if (__DATA__.how === 'button') { saveButton().click(); await h.flush(60); }
          else { h.win.dispatchEvent({ type: 'keydown', key: 's', ctrlKey: true, preventDefault() {} }); await h.flush(60); }
        };
        await save();
        const first = { ...state(), sent: [patched.length, posted.length] };
        const kept = [nameBox().value, paper().includes('Chữ mới.')];
        fail.title = false; fail.text = false;
        await save();
        console.log(JSON.stringify({ dirty, first, kept, second: { ...state(), sent: [patched.length, posted.length] } }));
        """,
        bad_title=bad_title,
        bad_text=bad_text,
        how=how,
    )
    words = {True: "chưa lưu được", False: "đã lưu"}
    assert out["dirty"] == {
        "mark": "dirty",
        "both": "Tên chương: có thay đổi chưa lưu. Chữ chương: có thay đổi chưa lưu.",
        "button": "Lưu",
    }
    broken = bad_title or bad_text
    assert out["first"] == {
        "mark": "error" if broken else "saved",
        "both": f"Tên chương: {words[bad_title]}. Chữ chương: {words[bad_text]}.",
        "button": "Lưu lại" if broken else "Lưu",
        "sent": [1, 1],
    }
    assert out["kept"] == ["Tên mới", True]
    assert out["second"] == {
        "mark": "saved",
        "both": "Tên chương: đã lưu. Chữ chương: đã lưu.",
        "button": "Lưu",
        "sent": [1 + bad_title, 1 + bad_text],
    }


@pytest.mark.parametrize(
    ("typed", "end", "sent", "shown", "toast"),
    [
        ("", "blur", [], "cũ", True),
        ("   ", "blur", [], "cũ", True),
        ("  Tên   mới  ", "Enter", ["Tên mới"], "Tên mới", False),
        ("Một\nhai", "blur", ["Một hai"], "Một hai", False),
        ("Tên bỏ", "Escape", [], "cũ", False),
        ("cũ", "blur", [], "cũ", False),
    ],
)
def test_title_box_rules(tmp_path: Path, typed: str, end: str, sent: list, shown: str, toast: bool) -> None:
    """Enter hoặc rời ô thì lưu, Esc trả tên cũ, ô trống thì giữ tên cũ; không lần nào lưu chữ chương."""
    out = _frame(
        tmp_path,
        """
        await go(EDIT);
        const old = nameBox().value;
        typeName(__DATA__.typed === 'cũ' ? old : __DATA__.typed);
        if (__DATA__.end === 'blur') { nameBox().blur(); await h.flush(40); } else await key(nameBox(), __DATA__.end);
        console.log(JSON.stringify({
          sent: patched, posts: posted.length, value: nameBox().value === old ? 'cũ' : nameBox().value,
          mark: state().mark, heading: h.appRoot.querySelector('h1').textContent, toc: around().toc,
          toast: h.toasts.some((t) => t.msg.includes('giữ tên cũ')),
        }));
        """,
        typed=typed,
        end=end,
    )
    assert [p["title"] for p in out["sent"]] == sent and all(set(p) == {"title"} for p in out["sent"])
    assert (out["posts"], out["value"], out["mark"], out["toast"]) == (0, shown, "saved", toast)
    if sent:
        assert sent[0] in out["heading"] and sent[0] in out["toc"]


def test_enter_while_composing_vietnamese_keeps_typing(tmp_path: Path) -> None:
    """Bộ gõ đang ghép dấu mà bấm Enter thì chưa phải lưu tên."""
    out = _frame(
        tmp_path,
        """
        await go(EDIT);
        typeName('Tê');
        await key(nameBox(), 'Enter', { isComposing: true });
        console.log(JSON.stringify({ sent: patched.length, value: nameBox().value }));
        """,
    )
    assert out == {"sent": 0, "value": "Tê"}


def test_unnamed_chapter_shows_empty_box(tmp_path: Path) -> None:
    """Chương chưa đặt tên: ô trống, rời ô mà không gõ gì thì không lưu, không nhắc giữ tên cũ."""
    out = _frame(
        tmp_path,
        """
        setLedger({ title: 'Chưa đặt tên' }, { title: 'Chưa đặt tên', work_count: 0, has_pending_bundle: false });
        await go(EDIT);
        const before = nameBox().value;
        typeName('');
        nameBox().blur();
        await h.flush(40);
        console.log(JSON.stringify({ before, hint: nameBox().placeholder, sent: patched.length, toasts: h.toasts.length }));
        """,
    )
    assert out == {"before": "", "hint": "Chưa đặt tên", "sent": 0, "toasts": 0}


def test_save_without_changes_makes_no_version(tmp_path: Path) -> None:
    out = _frame(
        tmp_path,
        """
        await go(EDIT);
        saveButton().click();
        await h.flush(40);
        console.log(JSON.stringify({ posts: posted.length, sent: patched.length, toasts: h.toasts.map((t) => t.msg) }));
        """,
    )
    assert out == {"posts": 0, "sent": 0, "toasts": ["Không có thay đổi nào cần lưu."]}


def test_text_typed_while_title_is_saving_stays(tmp_path: Path) -> None:
    """Tên đang trên đường lưu thì gõ chữ và gõ tên khác: chữ còn, tên gõ sau là tên cuối cùng."""
    out = _frame(
        tmp_path,
        """
        await go(EDIT);
        const now2 = h.win.fetch;
        const gates = [];
        h.win.fetch = async (url, o = {}) => { if (o.method === 'PATCH') await new Promise((d) => gates.push(d)); return now2(url, o); };
        typeName('Tên một'); nameBox().blur(); await h.flush(20);
        typePaper(' Gõ thêm.');
        typeName('Tên hai');
        gates.shift()(); await h.flush(60);
        const mid = { name: nameBox().value, text: paper().includes('Gõ thêm.'), mark: state().mark };
        nameBox().blur(); await h.flush(20);
        gates.shift()(); await h.flush(60);
        console.log(JSON.stringify({ mid, sent: patched.map((p) => p.title), name: nameBox().value, text: paper().includes('Gõ thêm.'), posts: posted.length }));
        """,
    )
    assert out["mid"] == {"name": "Tên hai", "text": True, "mark": "dirty"}
    assert out["sent"] == ["Tên một", "Tên hai"]
    assert (out["name"], out["text"], out["posts"]) == ("Tên hai", True, 0)


@pytest.mark.parametrize("choice", ["Ở lại", "Đi mà không lưu", "Lưu rồi đi"])
def test_leaving_when_title_not_saved(tmp_path: Path, choice: str) -> None:
    """Tên lưu hỏng rồi rời trang: app hỏi trước khi đi, nói rõ phần nào chưa lưu, và làm đúng lựa chọn."""
    out = _frame(
        tmp_path,
        """
        await go(EDIT);
        fail.title = true;
        typeName('Tên mới');
        h.ctx.navigateTo('#/shelf');
        await h.flush(60);
        const asked = h.dialog.textContent, tries = patched.length;
        fail.title = false;
        pick(__DATA__.choice).click();
        await h.flush(60);
        console.log(JSON.stringify({ asked, tries, sent: patched.length, stayed: curHash !== '#/shelf', name: nameBox() ? nameBox().value : null }));
        """,
        choice=choice,
    )
    assert "Tên chương: chưa lưu được." in out["asked"] and "bản nháp" not in out["asked"]
    assert out["tries"] == 1
    assert out["stayed"] is (choice == "Ở lại")
    assert out["sent"] == (2 if choice == "Lưu rồi đi" else 1)
    if out["stayed"]:
        assert out["name"] == "Tên mới"


def test_leaving_from_title_box_saves_it(tmp_path: Path) -> None:
    """Con trỏ còn trong ô tên mà bấm Lùi: tên được lưu, không hỏi gì."""
    out = _frame(
        tmp_path,
        """
        await go(EDIT);
        typeName('Tên mới');
        h.ctx.navigateTo('#/shelf');
        await h.flush(60);
        console.log(JSON.stringify({ sent: patched.map((p) => p.title), left: curHash === '#/shelf', asked: h.dialog.open === true }));
        """,
    )
    assert out == {"sent": ["Tên mới"], "left": True, "asked": False}


def test_one_notice_at_a_time(tmp_path: Path) -> None:
    """Lưu trùng, bản nháp, bản mới cùng có: mỗi lúc một khung, việc gấp trước, xử lý xong thì khung kế hiện."""
    out = _frame(
        tmp_path,
        """
        on(V1, V1);
        h.ctx._writeChapterDrafts(C1, [{ content: 'Nháp cũ.', base_chapter_version_id: V1, saved_at: '2026-12-20T08:00:00Z', draft_token: 'thẻ khác' }]);
        const boxes = () => {
          const labels = ['Giữ bản của tôi', 'Bỏ bản nháp', 'Mở bản mới'].filter((t) => pick(t));
          return { labels, count: h.appRoot.querySelectorAll('.msg-t').length };
        };
        await go(EDIT);
        const draft = boxes();
        on(V2, V2);
        await focus();
        const draftAndNew = boxes();
        typePaper(' Gõ.');
        const open = h.win.fetch;
        h.win.fetch = async (url, o = {}) => (o.method === 'POST' && url === SAVE
          ? reply(409, { code: 'sf_conflict', detail: 'x', current_chapter_version_id: V2 }) : open(url, o));
        saveButton().click();
        await h.flush(60);
        const all = boxes(), kept = paper().includes('Gõ.');
        h.win.fetch = async (url, o = {}) => {
          if (o.method !== 'POST' || !url.endsWith('/restore')) return open(url, o);
          on(V2, V1);
          return reply(200, __DATA__.ch1V2);
        };
        pick('Dùng bản vừa lưu').click();
        await h.flush(60);
        const afterConflict = boxes();
        pick('Bỏ bản nháp').click();
        await h.flush(20);
        if (h.dialog.open && pick('Bỏ bản nháp')) pick('Bỏ bản nháp').click();
        await h.flush(20);
        console.log(JSON.stringify({ draft, draftAndNew, all, kept, afterConflict, last: boxes() }));
        """,
    )
    assert out["draft"]["labels"] == ["Bỏ bản nháp"]
    assert out["draftAndNew"] == out["draft"]
    assert out["all"]["labels"] == ["Giữ bản của tôi"] and out["kept"]
    assert out["afterConflict"]["labels"] == ["Bỏ bản nháp"]
    assert out["last"]["labels"] == []


def test_open_new_version_keeps_typed_text(tmp_path: Path) -> None:
    """Đang gõ dở mà mở bản mới: chữ đang gõ thành bản nháp, dùng lại được ngay và còn khi mở lại trang."""
    out = _frame(
        tmp_path,
        """
        on(V1, V1);
        await go(EDIT);
        typePaper(' Gõ dở.');
        on(V2, V2);
        await focus();
        pick('Mở bản mới').click();
        await h.flush(60);
        const opened = { typed: paper().includes('Gõ dở.'), drop: Boolean(pick('Bỏ bản nháp')) };
        await reopen();
        const again = Boolean(pick('Bỏ bản nháp'));
        pick('Dùng lại chữ chưa lưu').click();
        await h.flush(40);
        console.log(JSON.stringify({ opened, again, back: paper().includes('Gõ dở.'), mark: state().mark }));
        """,
    )
    assert out == {"opened": {"typed": False, "drop": True}, "again": True, "back": True, "mark": "dirty"}


@pytest.mark.parametrize("empty", [False, True])
def test_ask_ai_menu_says_why_locked(tmp_path: Path, empty: bool) -> None:
    """Menu Nhờ AI: việc không làm được thì khóa và nói đúng lý do."""
    out = _frame(
        tmp_path,
        """
        if (__DATA__.empty) {
          replies[`${SAVE}/${V2}`] = { ...__DATA__.ch1V2, content: '' };
          setLedger({ content: '' }, { ...NONE, has_text: false, word_count: 0, rewrite_allowed: false, rewrite_lock_code: null });
        } else setLedger({}, { ...NONE, rewrite_allowed: true, rewrite_lock_code: null });
        await go(EDIT);
        h.appRoot.querySelector('.ask-ai').click();
        await h.flush();
        console.log(JSON.stringify(h.menu.querySelectorAll('button').map((b) => ({ text: b.textContent, off: b.disabled || b.getAttribute('aria-disabled') === 'true' }))));
        """,
        empty=empty,
    )
    texts = [i["text"] for i in out]
    assert len(out) == 5 and texts[0].startswith("Sửa văn lại") and texts[1].startswith("Viết lại chương này")
    for item in out[:2]:
        assert item["off"] is empty
        assert ("chưa có chữ" in item["text"]) is empty


# ---------- lượt 3: tờ giấy và cột bên ----------

_SIDE = (
    _FRAME
    + r"""
replies[OPEN] = __DATA__.ch1Findings;
const row = (n) => h.appRoot.querySelector(`#para-${n}`);
const bar = (n) => row(n).querySelector('.para-bar');
const para = (n) => row(n).querySelector('.para-p');
const marks = () => h.visibleText(h.appRoot.querySelector('.paper-marks')).replace(/\s+/g, ' ').trim();
const side = () => h.appRoot.querySelector('aside.side');
const isOpen = () => h.appRoot.querySelector('.w-grid').classList.contains('has-side') || side().classList.contains('is-open');
const sideText = () => h.visibleText(side()).replace(/\s+/g, ' ').trim();
const topic = () => {
  const shows = (sel) => h.isVisible(side().querySelector(sel));
  const seen = [shows('.run-box') && 'luot', shows('.srows') && !shows('.side-ctx-body') && 'chuong', shows('.side-ctx-body') && sideText().split(' Về chương này')[0]];
  return seen.filter(Boolean).join('+');
};
const say = (label) => pick(label).click();
"""
)


def _side(tmp_path: Path, script: str, **extra) -> dict:
    return _run(tmp_path, _SIDE + script, **extra)


def test_paper_marks_count_and_leave_when_typing(tmp_path: Path) -> None:
    """Số khoanh, vạch và dòng đầu giấy khớp nhau; ghi chú AI đã tự sửa không tính; gõ vào đoạn thì dấu của đoạn ấy mất."""
    out = _side(
        tmp_path,
        """
        replies[OPEN] = [...__DATA__.ch1Findings, { ...__DATA__.ch1Findings[0], id: 9001, source: 'refine', rule_id: 'REFINE_NOTE_MINOR' }];
        await go(EDIT);
        const look = () => ({ marks: marks(), ring: [1, 2, 3, 4].map((n) => (row(n).querySelector('.pd') || {}).className || ''), nums: [1, 2, 3, 4].map((n) => row(n).querySelector('.pn').textContent), bars: [1, 2, 3, 4].map((n) => Boolean(bar(n))) });
        const first = look();
        h.appRoot.querySelectorAll('.paper-marks button')[1].click();
        const rows = side().querySelectorAll('.issue-card').length + side().querySelectorAll('.side-ctx-body .srow-h').length;
        typePaper(' Gõ.');
        para(3).textContent += ' Gõ.'; para(3).dispatchEvent({ type: 'input' });
        console.log(JSON.stringify({ first, rows, typed: look() }));
        """,
    )
    assert out["first"] == {
        "marks": "1 đoạn AI vừa sửa văn 3 chỗ máy thấy nên xem",
        "ring": ["pd observe", "", "", "pd block"],
        "nums": ["1", "2", "3", "4"],
        "bars": [False, False, True, False],
    }
    assert out["rows"] == 3
    assert out["typed"] == {
        "marks": "2 chỗ máy thấy nên xem",
        "ring": ["", "", "", "pd block"],
        "nums": ["1", "2", "3", "4"],
        "bars": [False] * 4,
    }


def test_flagged_words_are_underlined(tmp_path: Path) -> None:
    """Mở một chỗ máy thấy thì gạch chân đúng cụm chữ của nó; đóng cột bên thì hết gạch."""
    out = _side(
        tmp_path,
        """
        await go(EDIT);
        const words = () => h.appRoot.querySelectorAll('mark.flagged').map((m) => m.textContent);
        row(4).querySelector('.pd').click();
        const four = [words(), para(4).textContent];
        row(1).querySelector('.pd').click();
        const one = words();
        h.win.dispatchEvent({ type: 'keydown', key: 'Escape' });
        console.log(JSON.stringify({ four, one, closed: [isOpen(), words()] }));
        """,
    )
    assert out == {
        "four": [["Anh Thà"], '"Anh Thành ơi!" Toàn gọi lớn đều đều.'],
        "one": ["Đoạn một"],
        "closed": [False, []],
    }


def test_old_paragraph_follows_its_paragraph(tmp_path: Path) -> None:
    """Đang mở đoạn cũ mà đoạn phía trên bị tách làm hai thì ô đoạn cũ vẫn ở dưới đúng đoạn của nó."""
    out = _side(
        tmp_path,
        """
        await go(EDIT);
        bar(3).click();
        const where = () => h.appRoot.querySelectorAll('.para').filter((r) => r.querySelector('.para-old')).map((r) => r.id);
        const before = [where(), bar(3).getAttribute('aria-expanded')];
        para(1).dispatchEvent({ type: 'keydown', key: 'Enter', shiftKey: false });
        await h.flush();
        const after = where();
        say('Ẩn đoạn cũ');
        console.log(JSON.stringify({ before, after, hidden: where() }));
        """,
    )
    assert out == {"before": [["para-3"], "true"], "after": ["para-4"], "hidden": []}


@pytest.mark.parametrize("bad", [False, True])
def test_put_old_paragraph_back(tmp_path: Path, bad: bool) -> None:
    """Trả đoạn cũ: giấy hiện đúng chữ đang giữ kể cả khi lưu hỏng; Hoàn tác và Ctrl+Z đều đưa bản sửa văn trở lại."""
    out = _side(
        tmp_path,
        """
        await go(EDIT);
        const held3 = () => [para(3).textContent, h.ctx._editorState.textarea.value.includes(para(3).textContent)];
        fail.text = __DATA__.bad;
        bar(3).click(); say('Trả đoạn cũ'); await h.flush(60);
        const old = [...held3(), state().mark, Boolean(bar(3))];
        fail.text = false;
        if (__DATA__.bad) { para(3).dispatchEvent({ type: 'keydown', key: 'z', ctrlKey: true, preventDefault() {} }); await h.flush(20); }
        else { h.toast.querySelectorAll('button').find((b) => b.textContent === 'Hoàn tác').click(); await h.flush(60); }
        console.log(JSON.stringify({ back: old, undone: [...held3(), state().mark, Boolean(bar(3))], sent: posted.length }));
        """,
        bad=bad,
    )
    assert out["back"] == ["Đoạn ba cũ trước khi sửa văn.", True, "error" if bad else "saved", False]
    assert out["undone"][:2] == ["Đoạn ba đã được sửa văn mượt hơn.", True]
    assert out["undone"][3] is True
    assert out["sent"] == (1 if bad else 2)


def test_typing_place_kept_after_save(tmp_path: Path) -> None:
    """Lưu xong giấy được vẽ lại, con trỏ vẫn ở đoạn đang gõ."""
    out = _side(
        tmp_path,
        """
        await go(EDIT);
        para(2).focus(); para(2).textContent += ' Gõ.'; para(2).dispatchEvent({ type: 'input' });
        h.win.dispatchEvent({ type: 'keydown', key: 's', ctrlKey: true, preventDefault() {} }); await h.flush(60);
        const at = h.doc.activeElement;
        console.log(JSON.stringify({ sent: posted.length, at: at.getAttribute('data-para-index'), live: at.isConnected }));
        """,
    )
    assert out == {"sent": 1, "at": "1", "live": True}


def test_find_scrolls_only_when_asked(tmp_path: Path) -> None:
    """Thanh tìm mở sẵn: gõ chữ truyện không làm trang tự cuộn; Enter, Shift+Enter đi tới và lùi."""
    out = _side(
        tmp_path,
        """
        await go(EDIT);
        h.win.dispatchEvent({ type: 'keydown', key: 'f', ctrlKey: true, preventDefault() {} });
        let scrolls = 0;
        const proto = Object.getPrototypeOf(h.appRoot);
        proto.scrollIntoView = () => { scrolls += 1; };
        const count = async (act) => { const was = scrolls; await act(); return [scrolls - was, h.doc.getElementById('fhits').textContent]; };
        const q = () => h.doc.getElementById('fq');
        q().value = 'đều';
        const typed = await count(() => q().dispatchEvent({ type: 'input' }));
        const next = await count(() => key(q(), 'Enter'));
        const prev = await count(() => key(q(), 'Enter', { shiftKey: true }));
        const ime = await count(() => key(q(), 'Enter', { isComposing: true }));
        const story = await count(async () => { typePaper(' Gõ.'); pick('Lưu').click(); await h.flush(60); });
        console.log(JSON.stringify({ typed, next, back: prev, ime, story }));
        """,
    )
    assert out["typed"] == [1, "1 trong 4 chỗ"]
    assert out["next"] == [1, "2 trong 4 chỗ"]
    assert out["back"] == [1, "1 trong 4 chỗ"]
    assert out["ime"] == [0, "1 trong 4 chỗ"]
    assert out["story"] == [0, "1 trong 4 chỗ"]


@pytest.mark.parametrize(
    ("status", "where", "width", "opens"),
    [
        ("drafting", "here", 1360, True),
        ("error", "here", 1360, True),
        ("stopped", "here", 1360, True),
        ("done", "here", 1360, False),
        ("drafting", "other", 1360, False),
        ("drafting", "here", 1000, False),
    ],
)
def test_side_opens_itself_for_this_chapter_run(tmp_path: Path, status: str, where: str, width: int, opens: bool) -> None:
    """Cột bên chỉ tự mở ở màn rộng, khi lượt viết của đúng chương này đang chạy, lỗi hoặc đã dừng."""
    out = _side(
        tmp_path,
        """
        h.win.innerWidth = __DATA__.width;
        const st = __DATA__.status, bad = { status: 'error', failed_status: 'refining', error_kind: 'other', error: 'Lỗi' };
        const more = st === 'error' ? bad : st === 'stopped' ? { ...bad, error_kind: 'stopped', error_code: 'ai_err_stopped' } : {};
        const here = __DATA__.where === 'here', run = makeRun(here ? C1 : C2, here ? 1 : 2, more.status || st, more);
        on(V2, V2);
        patchChapter(here ? C1 : C2, { writing_run: run });
        replies['/api/writing_runs'] = st === 'done' ? [] : [run];
        await go(EDIT); await wait(2);
        console.log(JSON.stringify({ open: isOpen(), topic: topic(), chip: h.appRoot.querySelector('.run-chip').textContent.trim() }));
        """,
        status=status,
        where=where,
        width=width,
    )
    assert out["open"] is opens
    assert out["topic"] == ("luot" if opens else "chuong")
    if status == "done" or where == "other":
        assert out["chip"] == "Chi tiết chương"
    else:
        assert out["chip"].startswith("Lượt viết: ")


def test_side_stays_closed_until_run_changes(tmp_path: Path) -> None:
    """Tác giả đóng thì cột bên không tự mở lại khi lượt sang bước khác; lượt gặp lỗi thì mới mở; đang xem chuyện khác thì không giành chỗ."""
    out = _side(
        tmp_path,
        """
        const set = async (status, more = {}) => {
          const run = makeRun(C1, 1, status, more);
          on(V2, V2); patchChapter(C1, { writing_run: run });
          replies['/api/writing_runs'] = [run];
          if (h.appRoot.querySelector('.w-grid')) await wait(3);
        };
        const bad = { failed_status: 'refining', error_kind: 'other', error: 'Lỗi' };
        await set('drafting'); await go(EDIT); await wait(2);
        const seen = [isOpen()];
        side().querySelectorAll('button').find((b) => b.getAttribute('aria-label') === 'Đóng cột bên').click();
        seen.push(isOpen());
        await wait(2); seen.push(isOpen());
        await set('refining'); seen.push(isOpen());
        await set('error', bad); seen.push(isOpen() && topic());
        await go('#/shelf'); await set('drafting'); await go(EDIT); await wait(2);
        row(1).querySelector('.pd').click();
        await set('error', bad);
        console.log(JSON.stringify({ seen, other: topic(), chip: h.appRoot.querySelector('.run-chip').textContent.includes('lỗi') }));
        """,
    )
    assert out == {"seen": [True, False, False, False, "luot"], "other": "Chỗ máy kiểm thấy", "chip": True}


def test_side_tells_one_thing_at_a_time(tmp_path: Path) -> None:
    """Năm chuyện của cột bên: mỗi lúc chỉ một chuyện hiện, kể cả sau khi ô lượt viết được vẽ lại."""
    out = _side(
        tmp_path,
        """
        await go(EDIT);
        const seen = [], note = async () => { h.ctx.renderWritingRunBox(side().querySelector('.run-box'), C1); await h.flush(40); seen.push([isOpen(), topic()]); };
        await note();
        h.appRoot.querySelector('.run-chip').click(); await note();
        say('Lượt viết'); await note();
        row(4).querySelector('.pd').click(); await note();
        say('Về chương này'); await note();
        h.appRoot.querySelector('.paper-marks button').click(); await note();
        h.selectionState.isCollapsed = false; h.selectionState.text = 'Buộc rồi'; h.selectionState.anchorNode = para(2).childNodes[0];
        h.doc.dispatchEvent({ type: 'selectionchange' });
        h.floatbar.querySelectorAll('button')[0].click(); await note();
        h.win.dispatchEvent({ type: 'keydown', key: 'Escape' }); await note();
        console.log(JSON.stringify(seen));
        """,
    )
    assert out == [
        [False, "chuong"],
        [True, "chuong"],
        [True, "luot"],
        [True, "Chỗ máy kiểm thấy"],
        [True, "chuong"],
        [True, "Vừa sửa văn"],
        [True, "Đoạn đang chọn"],
        [False, "chuong"],
    ]

@pytest.mark.parametrize("way", ["number", "marks", "run"])
def test_side_opened_from_focus_mode(tmp_path: Path, way: str) -> None:
    """Đang viết tập trung mà bấm số khoanh hay dòng đếm: thoát ra để thấy cột bên, đoạn đang xem đứng yên. Lượt viết tự chạy thì không kéo tác giả ra."""
    out = _side(
        tmp_path,
        """
        const shell = h.doc.getElementById('app-shell') || h.body.appendChild(Object.assign(h.doc.createElement('div'), { id: 'app-shell' }));
        const set = (status, more = {}) => {
          const run = makeRun(C1, 1, status, more);
          on(V2, V2); patchChapter(C1, { writing_run: run });
          replies['/api/writing_runs'] = [run];
        };
        if (__DATA__.way === 'run') set('drafting');
        await go(EDIT); await wait(2);
        if (isOpen()) side().querySelectorAll('button').find((b) => b.getAttribute('aria-label') === 'Đóng cột bên').click();
        const quiet = () => shell.getAttribute('data-focus') === 'on';
        let y = 0;
        h.win.scrollBy = ({ top }) => { y += top; };
        const proto = Object.getPrototypeOf(h.appRoot), rect = proto.getBoundingClientRect;
        proto.getBoundingClientRect = function () {
          if (this.classList.contains('ed-top')) return { top: 0, bottom: 50 };
          const i = h.doc.getElementById('paras').children.indexOf(this);
          if (i < 0) return rect.call(this);
          const top = (quiet() ? 60 : 330) + i * 100 - y;
          return { top, bottom: top + 100 };
        };
        h.doc.getElementById('btn-editor-focus').click();
        y = 150;
        const top = () => row(3).getBoundingClientRect().top, before = [quiet(), isOpen(), top()];
        if (__DATA__.way === 'number') row(4).querySelector('.pd').click();
        else if (__DATA__.way === 'marks') h.appRoot.querySelectorAll('.paper-marks button').at(-1).click();
        else { set('error', { failed_status: 'refining', error_kind: 'other', error: 'Lỗi' }); await wait(3); }
        console.log(JSON.stringify([before, [quiet(), isOpen(), top()]]));
        """,
        way=way,
    )
    assert out[0] == [True, False, 110]
    assert out[1] == ([True, True, 110] if way == "run" else [False, True, 110])


def test_side_drawer_closed_by_app_frame(tmp_path: Path) -> None:
    """Màn hẹp: khung app đóng ngăn kéo thì trang viết cũng biết; đổi bề rộng thì cột và ngăn kéo không cùng mở."""
    out = _side(
        tmp_path,
        """
        h.win.innerWidth = 1000;
        await go(EDIT);
        const scrim = h.doc.getElementById('ui-scrim'), chip = h.appRoot.querySelector('.run-chip');
        const look = () => [side().classList.contains('is-open'), h.appRoot.querySelector('.w-grid').classList.contains('has-side'), scrim.hidden, chip.getAttribute('aria-expanded'), topic()];
        row(4).querySelector('.pd').click();
        const seen = [look()];
        h.ctx._uiCloseSidePanes(); seen.push(look());
        chip.click(); seen.push(look());
        h.win.innerWidth = 1360; h.win.dispatchEvent('resize'); seen.push(look());
        h.win.innerWidth = 1000; h.win.dispatchEvent('resize'); seen.push(look());
        console.log(JSON.stringify(seen));
        """,
    )
    assert out == [
        [True, False, False, "true", "Chỗ máy kiểm thấy"],
        [False, False, True, "false", "chuong"],
        [True, False, False, "true", "chuong"],
        [False, True, True, "true", "chuong"],
        [False, False, True, "false", "chuong"],
    ]


_REFINE = """
const REF = `${CHAPTER}/refine`, asked = [];
let answer = () => reply(200, { warnings: [] }), release3 = null;
const under = h.win.fetch;
h.win.fetch = async (url, o = {}) => {
  if (o.method === 'POST' && url === REF) {
    asked.push(posted.length);
    await new Promise((go) => { release3 = go; });
    return answer();
  }
  return under(url, o);
};
const openRefine = async () => {
  h.appRoot.querySelector('.ask-ai').click();
  h.menu.querySelectorAll('button').find((b) => b.textContent.startsWith('Sửa văn lại')).click();
  await h.flush(20);
};
const dialogButton = () => h.dialog.querySelectorAll('button').at(-1);
const canType = () => para(1).getAttribute('contenteditable') === 'true';
const V3 = 3003, newText = 'Bản AI vừa sửa.';
const newVersion = () => {
  replies[`${SAVE}/${V3}`] = { ...__DATA__.ch1V2, id: V3, source: 'ai_refine', content: newText };
  on(V3, V2);
};
"""


@pytest.mark.parametrize("why", ["middle", "run", "new_version"])
def test_refine_locked_with_reason(tmp_path: Path, why: str) -> None:
    """Sửa văn lại khóa và nói lý do: không phải chương mới nhất, lượt viết đang chạy, có bản mới chưa mở."""
    out = _side(
        tmp_path,
        _REFINE
        + """
        if (__DATA__.why === 'middle') setLedger({ middle_locked: true }, NONE);
        if (__DATA__.why === 'run') { const run = makeRun(C1, 1, 'drafting'); patchChapter(C1, { writing_run: run }); replies['/api/writing_runs'] = [run]; }
        await go(EDIT); await wait(1);
        if (__DATA__.why === 'new_version') { newVersion(); await focus(); }
        h.appRoot.querySelector('.ask-ai').click();
        const b = h.menu.querySelectorAll('button').find((x) => x.textContent.startsWith('Sửa văn lại'));
        console.log(JSON.stringify({ off: b.disabled || b.getAttribute('aria-disabled') === 'true', why: b.textContent }));
        """,
        why=why,
    )
    words = {"middle": "chữ mới nhất", "run": "lượt viết", "new_version": "vừa lưu"}[why]
    assert out["off"] is True and words in out["why"].lower()


@pytest.mark.parametrize("bad", [False, True])
def test_refine_saves_typed_text_first(tmp_path: Path, bad: bool) -> None:
    """Còn chữ chưa lưu: lưu trước rồi mới gọi AI; lưu hỏng thì hộp ở lại, không gọi AI, bấm lại thì làm tiếp."""
    out = _side(
        tmp_path,
        _REFINE
        + """
        await go(EDIT);
        typePaper(' Gõ dở.');
        fail.text = __DATA__.bad;
        await openRefine();
        const first = [dialogButton().textContent, h.dialog.textContent.includes('sửa tay')];
        dialogButton().click(); await h.flush(60);
        const failed = [h.dialog.hidden, asked.length, h.dialog.hidden ? '' : dialogButton().textContent];
        if (__DATA__.bad) { fail.text = false; dialogButton().click(); await h.flush(60); }
        console.log(JSON.stringify({ first, failed, closed: h.dialog.hidden, asked, kept: paper().includes('Gõ dở.') }));
        """,
        bad=bad,
    )
    assert out["first"] == ["Lưu rồi sửa văn", True]
    assert out["failed"] == ([False, 0, "Lưu lại rồi sửa văn"] if bad else [True, 1, ""])
    assert out["closed"] is True and out["kept"] is True
    assert out["asked"] == [2 if bad else 1]


@pytest.mark.parametrize("end", ["ok", "error", "leave"])
def test_refine_from_writing_page(tmp_path: Path, end: str) -> None:
    """Lúc AI sửa văn giấy chỉ để đọc; xong thì mở luôn bản mới; hỏng thì giữ bản cũ; đã rời trang thì chỉ báo tin."""
    out = _side(
        tmp_path,
        _REFINE
        + """
        await go(EDIT);
        await openRefine();
        const manual = h.dialog.textContent.includes('sửa tay');
        dialogButton().click(); await h.flush(20);
        const during = [canType(), marks().startsWith('AI đang sửa văn')];
        if (__DATA__.end === 'error') answer = () => reply(502, { detail: 'hỏng' }); else newVersion();
        if (__DATA__.end === 'leave') await go('#/shelf');
        const shelf = text(), after = [], before = h.win.fetch;
        h.win.fetch = async (url, o = {}) => { after.push(url); return before(url, o); };
        release3(); await h.flush(80);
        const left = __DATA__.end === 'leave';
        console.log(JSON.stringify({ manual, during, after: left ? [text() === shelf, after.length] : [canType(), paper().includes(newText), banner(), marks().includes('đang sửa')], told: h.toasts.map((t) => t.msg) }));
        """,
        end=end,
    )
    assert out["manual"] is False
    assert out["during"] == [False, True]
    assert out["after"] == {"ok": [True, True, False, False], "error": [True, False, False, False], "leave": [True, 0]}[end]
    assert any("Đã sửa văn xong chương 1" in msg for msg in out["told"]) is (end != "error")


def test_one_info_button_for_each_side_row(tmp_path: Path) -> None:
    """Mỗi mục gập một nút i; nút của Bối cảnh gộp đủ lời của sáu ô."""
    out = _side(
        tmp_path,
        """
        await go(EDIT);
        const rows = side().querySelectorAll('.srows .srow').map((r) => r.querySelectorAll('[data-info]').length);
        const b = side().querySelector('[data-info="ed_ctx"]');
        const missing = b.getAttribute('data-info-more').split(' ').filter((k) => !h.ctx._uiGetInfo(k));
        console.log(JSON.stringify({ rows, more: b.getAttribute('data-info-more').split(' ').length, missing }));
        """,
    )
    assert set(out["rows"]) == {1}
    assert out["more"] == 6 and out["missing"] == []


# ---------- Lượt 4: trang đọc ----------

# Dòng trống, tiêu đề, ký tự hai mã UTF-16, ngắt cảnh, thư nhiều dòng, lời hệ thống: hai trang chia đoạn khác nhau
_MIXED = "\n\n# Đầu đề\n\nĐoạn một 😀😀.\n\n\n\"Chào,\" người ấy nói.\n> Thư dòng một\n> Thư dòng hai\n> Thư dòng ba\n\n   \n***\n\n[Lời hệ thống]\nẦm!\n" + "".join(
    f"Đoạn kể {i} 😀.\n\n" for i in range(2, 12)
)

# Màn hình giả: mỗi đoạn cao 100 (theo cỡ chữ), thanh công cụ cao 50 dính ở đỉnh khi cuộn quá 200
_READ = (
    _FRAME
    + r"""
const READ = `#/chapters/${C1}/read`, PARTS = `/api/chapters/${C1}/text_parts`;
let y = 0, scrolls = 0;
const rows = () => (curHash === READ ? h.appRoot.querySelector('.reader-prose')?.children || []
  : h.doc.getElementById('paras') ? h.appRoot.querySelectorAll('#paras .para') : []);
const tall = () => 100 * (Number(h.storage.get('novelapp_reader_font_size')) || 18) / 18;
const clamp = (v) => Math.max(0, Math.min(v, 300 + rows().length * tall() - 500));
h.win.scrollBy = ({ top }) => { scrolls += 1; y = clamp(y + top); };
const plainRect = Object.getPrototypeOf(h.appRoot).getBoundingClientRect;
Object.getPrototypeOf(h.appRoot).getBoundingClientRect = function () {
  if (this.classList.contains('ed-top')) { const top = Math.max(0, 200 - y); return { top, bottom: top + 50, left: 0, right: 900, width: 900, height: 50 }; }
  const i = rows().indexOf(this);
  if (i < 0) return plainRect.call(this);
  const top = 300 + i * tall() - y;
  return { top, bottom: top + tall(), left: 0, right: 900, width: 900, height: tall() };
};
Object.defineProperty(Object.getPrototypeOf(h.appRoot), 'offsetHeight', { configurable: true, get() { return this.getBoundingClientRect().height; }, set() {} });
const words = (el) => (el.classList.contains('reader-break') ? '***' : el.querySelector('.p-text, .para-p')?.textContent ?? el.textContent).replace(/^Hệ thống|[>#[\]\s]/g, '');
const first = () => { const r = rows().find((el) => el.getBoundingClientRect().bottom > 74); return { text: words(r), top: Math.round(r.getBoundingClientRect().top) }; };
const turn = async (label) => { h.appRoot.querySelectorAll('.ed-bar button').find((b) => b.textContent.trim() === label).click(); await h.flush(60); };
const aa = () => h.appRoot.querySelector('.aa-btn').click();
const inPanel = (start) => h.body.querySelector('.rd-set').querySelectorAll('button').find((b) => b.textContent.trim().startsWith(start));
const showText = (content, parts) => {
  replies[`${SAVE}/${V2}`] = { ...__DATA__.ch1V2, content };
  replies[PARTS] = parts;
};
replies[`/api/books/${B}/characters`] = __DATA__.characters;
if (__DATA__.mixed) showText(__DATA__.mixed, __DATA__.mixedParts);
"""
)


def _read(tmp_path: Path, script: str, mixed: str | None = None, **extra) -> dict:
    parts = split_text_parts(mixed) if mixed else None
    return _run(tmp_path, _READ + script, mixed=mixed, mixedParts=parts, **extra)


@pytest.mark.parametrize(
    ("start", "text", "other"),
    [
        (0, "Đầuđề", "Đầuđề"),
        (1, "Đoạnmột😀😀.", "Đoạnmột😀😀."),
        (2, '"Chào,"ngườiấynói.', '"Chào,"ngườiấynói.'),
        (4, "Thưdònghai", "ThưdòngmộtThưdònghaiThưdòngba"),
        (7, "***", "***"),
        (8, "Lờihệthống", "Lờihệthống"),
        (13, "Đoạnkể5😀.", "Đoạnkể5😀."),
    ],
)
def test_switch_keeps_paragraph(tmp_path: Path, start: int, text: str, other: str) -> None:
    """Đổi Viết | Đọc qua lại ba lần: đoạn đang xem vẫn là đoạn đầu tiên dưới thanh công cụ, không trôi dần."""
    out = _read(
        tmp_path,
        """
        await go(EDIT);
        y = 300 + __DATA__.start * 100 - 40;
        const seen = [first()];
        for (let i = 0; i < 3; i += 1) for (const to of ['Đọc', 'Viết']) { await turn(to); seen.push({ ...first(), at: curHash === READ ? 'Đọc' : 'Viết' }); }
        console.log(JSON.stringify(seen));
        """,
        mixed=_MIXED,
        start=start,
    )
    assert out[0]["text"] == text
    assert [(o["at"], o["text"]) for o in out[1::2]] == [("Đọc", other)] * 3
    # Về trang viết thì đứng ở đúng dòng đã xem, kể cả dòng nằm giữa một lá thư mà trang đọc gộp làm một
    assert [(o["at"], o["text"]) for o in out[2::2]] == [("Viết", text)] * 3
    assert {o["top"] for o in out[1:]} == {64}


@pytest.mark.parametrize(("where", "scrolled"), [("top", 0), ("end", None)])
def test_switch_at_both_ends(tmp_path: Path, where: str, scrolled: int | None) -> None:
    """Đang ở đầu chương thì không cuộn; ở cuối chương (không cuộn thêm được) thì qua lại vẫn ở cuối."""
    out = _read(
        tmp_path,
        """
        await go(READ);
        y = __DATA__.where === 'top' ? 150 : clamp(1e9);
        const seen = [first().text];
        for (let i = 0; i < 3; i += 1) for (const to of ['Viết', 'Đọc']) { await turn(to); if (to === 'Đọc') seen.push(first().text); }
        console.log(JSON.stringify({ seen, scrolls, y }));
        """,
        mixed=_MIXED,
        where=where,
    )
    assert len(set(out["seen"])) == 1
    if scrolled is not None:
        assert (out["scrolls"], out["y"]) == (scrolled, 150)


@pytest.mark.parametrize("choice", ["Ở lại", "Đi mà không lưu", "Lưu rồi đi"])
def test_switch_with_unsaved_text(tmp_path: Path, choice: str) -> None:
    """Còn chữ chưa lưu thì vẫn hỏi; đi mà không lưu thì trang đọc hiện chữ cũ ở đúng đoạn đang xem."""
    out = _read(
        tmp_path,
        """
        await go(EDIT);
        typePaper(' Gõ thêm rất nhiều chữ để mọi đoạn phía sau dời đi.'.repeat(4));
        y = 300 + 13 * 100;
        const before = first().text;
        await turn('Đọc');
        const asked = Boolean(pick('Đi mà không lưu')), inert = h.appRoot.children.some((el) => el.inert);
        if (__DATA__.choice === 'Lưu rồi đi') replies[PARTS] = __DATA__.savedParts;
        pick(__DATA__.choice).click();
        await h.flush(80);
        const out = { asked, inert, before, after: first().text, reading: curHash === READ, posts: posted.length };
        if (out.reading === false) {
          // Lần sau rời trang bằng đường khác thì không được nhảy tới chỗ cũ
          scrolls = 0;
          h.ctx.navigateTo(READ); await h.flush(60); pick('Đi mà không lưu').click(); await h.flush(80);
          out.laterScrolls = scrolls;
        }
        console.log(JSON.stringify(out));
        """,
        mixed=_MIXED,
        choice=choice,
        savedParts=split_text_parts(_MIXED.replace("Đầu đề", "Đầu đề" + " Gõ thêm rất nhiều chữ để mọi đoạn phía sau dời đi." * 4)),
    )
    assert (out["asked"], out["inert"]) == (True, False)
    assert out["before"] == out["after"] == "Đoạnkể5😀."
    assert out["reading"] is (choice != "Ở lại")
    assert out["posts"] == (1 if choice == "Lưu rồi đi" else 0)
    assert out.get("laterScrolls", 0) == 0


@pytest.mark.parametrize("bad", [False, True])
def test_old_page_stays_until_new_one_is_ready(tmp_path: Path, bad: bool) -> None:
    """Đang tải thì màn cũ còn đó nhưng không bấm được; tải hỏng thì màn cũ được dọn đi."""
    out = _read(
        tmp_path,
        """
        await go(EDIT);
        if (__DATA__.bad) broken.add(CHAPTER); else held[CHAPTER] = [];
        await turn('Đọc');
        const old = h.appRoot.querySelector('#paras');
        const out = { old: Boolean(old), inert: h.appRoot.children.length > 0 && h.appRoot.children.every((el) => el.inert) };
        if (!__DATA__.bad) { await release(CHAPTER); await h.flush(60); out.after = [Boolean(h.appRoot.querySelector('#paras')), h.appRoot.querySelectorAll('.rd-paper').length, h.appRoot.children.some((el) => el.inert)]; }
        console.log(JSON.stringify(out));
        """,
        bad=bad,
    )
    assert out == ({"old": False, "inert": False} if bad else {"old": True, "inert": True, "after": [False, 1, False]})


def test_place_is_used_once(tmp_path: Path) -> None:
    """Đổi trang xong, đi chỗ khác rồi mở lại chương thì đọc từ đầu, không nhảy tới chỗ cũ."""
    out = _read(
        tmp_path,
        """
        await go(EDIT);
        y = 300 + 9 * 100;
        await turn('Đọc');
        const used = scrolls;
        await go('#/shelf'); y = 0; await go(READ);
        console.log(JSON.stringify([used, scrolls, y]));
        """,
        mixed=_MIXED,
    )
    assert out == [1, 1, 0]


def test_reader_head(tmp_path: Path) -> None:
    """Tên chương hiện một lần trên tranh, Quay lại đứng đầu đường dẫn, thanh công cụ gọn, không có nút sửa riêng."""
    out = _read(
        tmp_path,
        """
        await go(EDIT);
        await go(READ);
        const bar = h.appRoot.querySelector('.ed-bar');
        console.log(JSON.stringify({
          crumbs: h.appRoot.querySelectorAll('.crumbs a').map((a) => a.textContent),
          title: h.appRoot.querySelectorAll('h1').map((x) => x.textContent), name: replies[CHAPTER].title,
          meta: h.appRoot.querySelector('.ch-meta').textContent,
          bar: bar.querySelectorAll('button').map((b) => b.textContent.trim() || b.getAttribute('aria-label')),
          paper: h.appRoot.querySelector('.rd-paper').textContent.includes('Chương 1'),
          picture: h.appRoot.querySelector('.page-head').dataset.chapter,
        }));
        """,
    )
    assert out["crumbs"][:2] == ["Quay lại", "Tủ sách"] and len(out["crumbs"]) == 3
    assert out["title"] == [out["name"]] and not out["paper"]
    assert re.fullmatch(r"Chương 1 · [\d.]+ chữ", out["meta"])
    assert out["bar"] == ["Mục lục", "Viết", "Đọc", "Aa Chữ đọc", "Thêm việc với chương"]
    assert out["picture"] == "1"


def test_back_to_writing_page_keeps_paragraph(tmp_path: Path) -> None:
    """Từ trang viết sang đọc rồi bấm Quay lại: cũng về đúng đoạn đang đọc như bấm Viết."""
    out = _read(
        tmp_path,
        """
        await go(EDIT);
        await turn('Đọc');
        y = 300 + 9 * 100;
        const before = first().text;
        h.appRoot.querySelectorAll('.crumbs a')[0].click();
        await h.flush(60);
        console.log(JSON.stringify({ before, after: first().text, edit: curHash === EDIT }));
        """,
        mixed=_MIXED,
    )
    assert out["edit"] and out["before"] == out["after"]


def test_reader_toc(tmp_path: Path) -> None:
    """Mục lục đóng sẵn; không có nút Chương mới; bấm một chương thì mở trang đọc của chương ấy; tải cả sách ở cuối."""
    out = _read(
        tmp_path,
        """
        await go(READ);
        const grid = () => h.appRoot.querySelector('.w-grid'), toc = () => h.appRoot.querySelector('.toc');
        const press = () => h.appRoot.querySelectorAll('.ed-bar button').find((b) => b.textContent.trim() === 'Mục lục').click();
        const look = () => [grid().classList.contains('has-toc'), toc().classList.contains('is-open')];
        const esc = async () => { h.doc.dispatchEvent({ type: 'keydown', key: 'Escape', preventDefault() {} }); await h.flush(); };
        const seen = [look()];
        press(); seen.push(look());
        aa(); await esc(); seen.push(look());
        await esc(); seen.push(look());
        h.win.innerWidth = 900;
        press(); seen.push(look());
        h.win.innerWidth = 1360; h.win.dispatchEvent('resize'); seen.push(look());
        const last = toc().children.at(-1);
        const out = { seen, addNew: toc().textContent.includes('Chương mới'), files: last.querySelectorAll('a').map((a) => a.href.split('/api')[1]) };
        toc().querySelectorAll('.toc-ch').find((b) => !b.getAttribute('aria-current')).click();
        await h.flush(60);
        out.next = curHash === `#/chapters/${C2}/read`;
        console.log(JSON.stringify(out));
        """,
    )
    closed, column, drawer = [False, False], [True, False], [False, True]
    assert out["seen"] == [closed, column, column, closed, drawer, closed]
    assert out["addNew"] is False and out["next"] is True
    assert [f.split("?")[-1] for f in out["files"]] == ["export_format=txt", "export_format=md"]


def test_reading_choices_live_in_one_panel(tmp_path: Path) -> None:
    """Bảy lựa chọn nằm trong bảng Aa, có tác dụng ngay và còn nguyên khi mở lại trang; đoạn đang đọc đứng yên."""
    out = _read(
        tmp_path,
        """
        await go(READ);
        y = 300 + 8 * 100 - 40;
        const top = () => rows()[8].getBoundingClientRect().top, before = top();
        const outside = h.appRoot.querySelectorAll('[role="switch"]').length;
        aa();
        const panel = h.body.querySelector('.rd-set');
        const labels = panel.querySelectorAll('.f-label').map((x) => x.childNodes[0].textContent || x.textContent);
        panel.querySelectorAll('button').find((b) => b.getAttribute('aria-label') === 'Lớn hơn').click();
        const still = Math.abs(top() - before) < 1, grown = tall() > 100;
        for (const s of ['Thoáng', 'Rộng', 'Chữ trơn', 'Tên bên lề']) inPanel(s).click();
        const why = panel.querySelectorAll('.locked-why').map((x) => x.textContent), color = inPanel('Màu lời thoại');
        color.click();
        const locked = [color.getAttribute('aria-disabled'), color.getAttribute('aria-checked')];
        const look = () => [h.appRoot.querySelector('.rd-paper').className.split(' ').sort().join(' '), h.appRoot.querySelector('.reader-prose').classList.contains('is-plain')];
        const shownNow = look();
        await go('#/shelf'); await go(READ);
        const again = look();
        aa(); inPanel('Sinh động').click();
        console.log(JSON.stringify({ outside, labels, still, grown, why, locked, now: shownNow, again,
          unlocked: [inPanel('Màu lời thoại').getAttribute('aria-disabled'), h.body.querySelector('.rd-set').querySelectorAll('.locked-why').map((x) => x.textContent).join('')],
          stored: ['font_size', 'line_height', 'width'].map((k) => h.storage.get('novelapp_reader_' + k)) }));
        """,
        mixed=_MIXED,
    )
    assert out["outside"] == 0
    assert [name.strip() for name in out["labels"]] == ["Chữ", "Cỡ chữ", "Khoảng cách dòng", "Bề rộng trang", "Trình bày"]
    assert out["still"] and out["grown"]
    assert out["why"][0].startswith("Kiểu Chữ trơn không tô màu lời thoại") and out["why"][1] == ""
    assert out["locked"][0] == "true"
    assert out["now"] == out["again"] == ["colors-off names-on plain rd-paper", True]
    assert out["unlocked"] == [None, ""]
    assert out["stored"] == ["19", "loose", "wide"]


def test_speaker_names_carry_their_color(tmp_path: Path) -> None:
    """Tên ở lề và ở dòng Ai đang nói mang màu của chính người ấy, không có chấm; tắt màu thì tên về màu thường."""
    out = _read(
        tmp_path,
        """
        await go(READ);
        aa(); inPanel('Tên bên lề').click();
        const names = ['.mg-who', '.who-row button'].flatMap((s) => h.appRoot.querySelectorAll(s));
        console.log(JSON.stringify({ count: names.length, ids: names.every((x) => x.getAttribute('data-speaker-id')),
          dots: h.appRoot.querySelectorAll('.reader-speaker-dot').length, css: h.body.querySelector('#reader-speaker-colors').textContent }));
        """,
    )
    assert out["count"] > 1 and out["ids"] and out["dots"] == 0
    rule = r' \.rd-paper:not\(\.colors-off\) :is\(\.mg-who, \.reader-speaker-chip\)\[data-speaker-id="\d+"\] \{ color: (#|var\(--sp-c\d\))'
    for theme in (r':root:not\(\[data-theme="dark"\]\)', r'\n\[data-theme="dark"\]'):
        assert re.search(theme + rule, out["css"])


def test_copied_text_has_no_labels() -> None:
    """Tên bên lề không lọt vào chữ chép ra; hộp chọn người nói dài thì cuộn bên trong."""
    css = (_EDITOR.parents[1] / "css/app.css").read_text(encoding="utf8")
    rule = lambda selector: css[css.index("\n" + selector + " {") :].split("}")[0]
    assert "user-select: none" in rule(".rd-paper .rp .mg")
    assert "max-height" in rule(".reader-speaker-popover") and "overflow: auto" in rule(".reader-speaker-popover")


# ---------- sau lượt 5: ba cách mất chữ ----------

_DRAFTS = (
    _FRAME
    + r"""
const A = ' Chữ A.', B2 = ' Chữ B.';
const value = () => h.ctx._editorState.textarea.value;
const typeAt = (i, extra) => {
  const p = h.appRoot.querySelector(`#paras p.para-p[data-para-index="${i}"]`);
  p.focus();
  p.textContent += extra;
  p.dispatchEvent({ type: 'input' });
};
const ctrlZ = async (more = {}) => { h.appRoot.querySelector('#paras p.para-p').dispatchEvent({ type: 'keydown', key: 'z', ctrlKey: true, preventDefault() {}, ...more }); await h.flush(20); };
const pause = async () => { await h.advanceTimers(500); await h.flush(20); };
// Đóng hẳn trang khi chưa lưu rồi mở lại: không qua hộp hỏi, chỉ còn thứ đã nằm trong trình duyệt
const crash = async () => { h.ctx.setBeforeLeaveGuard(null); await go('#/shelf'); await go(EDIT); };
const asks = () => Boolean(pick('Bỏ bản nháp'));
const click = async (label) => { pick(label).click(); await h.flush(60); };
const toastUndo = async () => { h.toast.querySelectorAll('button').find((b) => b.textContent === 'Hoàn tác').click(); await h.flush(20); };
const has = () => [value().includes(A), value().includes(B2)];
const openWithDraftA = async () => { await go(EDIT); typeAt(0, A); await pause(); await crash(); };
"""
)


def _drafts(tmp_path: Path, script: str, **extra) -> dict:
    return _run(tmp_path, _DRAFTS + script, **extra)


@pytest.mark.parametrize("save", ["button", "auto"])
def test_old_draft_survives_saving_other_text(tmp_path: Path, save: str) -> None:
    """Bản nháp A chưa xử lý, gõ B rồi lưu: khung còn, A lấy lại được, kể cả sau khi mở lại trang."""
    out = _drafts(
        tmp_path,
        """
        await openWithDraftA();
        const found = [asks(), ...has()];
        typeAt(1, B2);
        if (__DATA__.save === 'button') await click('Lưu');
        else { await h.advanceTimers(20100); await h.flush(60); }
        const saved = [asks(), ...has(), posted.length];
        await crash();
        const again = [asks(), ...has()];
        await click('Dùng lại chữ chưa lưu');
        console.log(JSON.stringify({ found, saved, again, used: [asks(), ...has()] }));
        """,
        save=save,
    )
    assert out["found"] == [True, False, False]
    assert out["saved"] == [True, False, True, 1]
    assert out["again"][0] is True
    assert out["used"][:2] == [False, True]


def test_two_drafts_are_kept_apart(tmp_path: Path) -> None:
    """Bản nháp A còn đó, gõ B nửa giây rồi đóng trang: cả hai còn, hiện lần lượt, bản mới nhất trước."""
    out = _drafts(
        tmp_path,
        """
        await openWithDraftA();
        typeAt(1, B2);
        await pause();
        await crash();
        await click('Dùng lại chữ chưa lưu');
        const first = [...has(), asks()];
        await crash();
        const stillTwo = asks();
        await click('Bỏ bản nháp');
        const next = asks();
        await click('Dùng lại chữ chưa lưu');
        const second = [...has(), asks()];
        await click('Lưu');
        await crash();
        console.log(JSON.stringify({ first, stillTwo, next, second, end: asks(), store: h.ctx.localStorage.getItem(`novelapp_chapter_draft_${C1}`) }));
        """,
    )
    assert out["first"] == [False, True, True]
    assert out["stillTwo"] and out["next"]
    assert out["second"] == [True, False, False]
    assert out["end"] is False and out["store"] is None


def test_draft_box_returns_after_save_conflict(tmp_path: Path) -> None:
    """Lưu trùng, bấm "Giữ bản của tôi": khung bản nháp hiện kế tiếp, còn chữ trong đó."""
    out = _drafts(
        tmp_path,
        """
        await openWithDraftA();
        typeAt(1, B2);
        const open = h.win.fetch;
        h.win.fetch = async (url, o = {}) => (o.method === 'POST' && url === SAVE
          ? reply(409, { code: 'sf_conflict', detail: 'x', current_chapter_version_id: V2 }) : open(url, o));
        await click('Lưu');
        h.win.fetch = open;
        await click('Giữ bản của tôi');
        const kept = [asks(), ...has()];
        await click('Dùng lại chữ chưa lưu');
        console.log(JSON.stringify({ kept, used: has() }));
        """,
    )
    assert out == {"kept": [True, False, True], "used": [True, False]}


def test_draft_goes_when_saved_text_is_the_same(tmp_path: Path) -> None:
    """Chữ vừa lưu giống hệt bản nháp thì bản nháp hết việc, khung tự đi."""
    out = _drafts(
        tmp_path,
        """
        await openWithDraftA();
        typeAt(0, A);
        await click('Lưu');
        const box = asks();
        await crash();
        console.log(JSON.stringify({ box, again: asks() }));
        """,
    )
    assert out == {"box": False, "again": False}


def test_opening_new_version_keeps_both_drafts(tmp_path: Path) -> None:
    """Mở bản mới khi còn chữ gõ dở: chữ ấy thành bản nháp riêng, gõ tiếp không ghi đè lên nó."""
    out = _drafts(
        tmp_path,
        """
        on(V1, V1);
        await go(EDIT);
        typeAt(0, A);
        on(V2, V2);
        await focus();
        await click('Mở bản mới');
        typeAt(1, B2);
        await pause();
        await crash();
        await click('Bỏ bản nháp');
        const next = asks();
        await click('Dùng lại chữ chưa lưu');
        console.log(JSON.stringify({ next, used: has() }));
        """,
    )
    assert out == {"next": True, "used": [True, False]}


def test_restoring_a_version_keeps_the_draft(tmp_path: Path) -> None:
    """Khôi phục phiên bản không hỏi gì về bản nháp cũ, nên không được bỏ nó."""
    out = _drafts(
        tmp_path,
        """
        await openWithDraftA();
        const open = h.win.fetch;
        h.win.fetch = async (url, o = {}) => (o.method === 'POST' && url.endsWith('/restore')
          ? reply(200, __DATA__.ch1V2) : open(url, o));
        replies[`${SAVE}/${V1}`] = { ...__DATA__.ch1V2, id: V1, content: 'Bản cũ.' };
        h.appRoot.querySelectorAll('button').find((b) => b.getAttribute('aria-label') === 'Thêm việc với chương').click();
        h.menu.querySelectorAll('button').find((b) => b.textContent.includes('Phiên bản của chương')).click();
        await h.flush(60);
        h.body.querySelectorAll('.ver-row').find((b) => b.dataset.versionId === String(V1)).click();
        await h.flush(40);
        await click('Khôi phục bản này');
        h.dialog.querySelectorAll('button').find((b) => b.textContent.trim() === 'Khôi phục bản này')?.click();
        await h.flush(60);
        const box = asks(), restored = value();
        await crash();
        console.log(JSON.stringify({ box, restored: restored === __DATA__.ch1V2.content, again: asks() }));
        """,
    )
    assert out == {"box": True, "restored": True, "again": True}


def test_using_draft_can_be_undone(tmp_path: Path) -> None:
    """Gõ B rồi dùng lại bản nháp A: Ctrl+Z đưa B về và khung A hiện lại; làm lại thì A về. Lúc A trên giấy thì B chờ trong khung."""
    out = _drafts(
        tmp_path,
        """
        await openWithDraftA();
        typeAt(1, B2);
        h.doc.activeElement = h.body;
        await click('Dùng lại chữ chưa lưu');
        const used = [asks(), ...has()], onPaper = h.doc.activeElement.classList.contains('para-p');
        await ctrlZ();
        const undone = [asks(), ...has()];
        await ctrlZ({ shiftKey: true });
        const redone = [asks(), ...has()];
        await ctrlZ();
        typeAt(1, ' Nữa.');
        await click('Lưu');
        await crash();
        const later = asks();
        await click('Dùng lại chữ chưa lưu');
        console.log(JSON.stringify({ used, onPaper, undone, redone, later, back: has() }));
        """,
    )
    assert out["used"] == [True, True, False] and out["onPaper"]
    assert out["undone"] == [True, False, True]
    assert out["redone"] == [True, True, False]
    assert out["later"] is True and out["back"][0] is True


def test_used_draft_is_still_in_browser_before_saving(tmp_path: Path) -> None:
    """Dùng lại bản nháp rồi đóng trang ngay, chưa kịp lưu: chữ vẫn còn trong trình duyệt."""
    out = _drafts(
        tmp_path,
        """
        await openWithDraftA();
        await click('Dùng lại chữ chưa lưu');
        await crash();
        const box = asks();
        await click('Dùng lại chữ chưa lưu');
        console.log(JSON.stringify({ box, more: asks(), back: has() }));
        """,
    )
    assert out == {"box": True, "more": False, "back": [True, False]}


@pytest.mark.parametrize("redo", [False, True])
def test_used_draft_does_not_come_back(tmp_path: Path, redo: bool) -> None:
    """Dùng lại bản nháp, gõ thêm rồi lưu: bản nháp đã dùng không hiện lại, kể cả khi vừa lùi rồi làm lại."""
    out = _drafts(
        tmp_path,
        """
        await openWithDraftA();
        await click('Dùng lại chữ chưa lưu');
        if (__DATA__.redo) { await ctrlZ(); await ctrlZ({ shiftKey: true }); }
        typeAt(1, B2);
        await click('Lưu');
        const kept = has();
        await crash();
        console.log(JSON.stringify({ kept, again: asks() }));
        """,
        redo=redo,
    )
    assert out == {"kept": [True, True], "again": False}


@pytest.mark.parametrize("which", ["Thay hết", "Thay"])
@pytest.mark.parametrize("where", ["other", "same", "none", "saved"])
def test_undo_replace_keeps_text_typed_after(tmp_path: Path, which: str, where: str) -> None:
    """Hoàn tác thay chữ: đoạn chưa sửa thêm trở về, đoạn vừa gõ giữ nguyên và app nói rõ; Ctrl+Z lùi được cả bước ấy."""
    out = _drafts(
        tmp_path,
        """
        await go(EDIT);
        h.ctx._editorState.textarea.value = 'Mèo một.\\n\\nMèo hai.\\n\\nKhông có.';
        pick('Tìm và thay') ? pick('Tìm và thay').click() : h.appRoot.querySelectorAll('.ed-bar button').find((b) => b.textContent.includes('Tìm')).click();
        for (const [id, v] of [['#fq', 'Mèo'], ['#fr', 'Chó']]) { const el = h.appRoot.querySelector(id); el.value = v; el.dispatchEvent({ type: 'input' }); }
        h.appRoot.querySelectorAll('.findbar button').find((b) => b.textContent === __DATA__.which).click();
        const replaced = value();
        const at = { other: 2, same: 0, saved: 2 }[__DATA__.where];
        if (at !== undefined) typeAt(at, ' Gõ thêm.');
        const undo = h.toast.querySelectorAll('button').find((b) => b.textContent === 'Hoàn tác');
        if (__DATA__.where === 'saved') await click('Lưu');
        const before = value();
        undo.click();
        await h.flush(20);
        const after = value(), said = h.toast.textContent;
        await ctrlZ();
        console.log(JSON.stringify({ replaced, before, after, said, z: value() }));
        """,
        which=which,
        where=where,
    )
    second = "Chó hai." if which == "Thay hết" else "Mèo hai."
    assert out["replaced"] == f"Chó một.\n\n{second}\n\nKhông có."
    typed = " Gõ thêm."
    assert out["after"] == {
        "other": f"Mèo một.\n\nMèo hai.\n\nKhông có.{typed}",
        "saved": f"Mèo một.\n\nMèo hai.\n\nKhông có.{typed}",
        "same": f"Chó một.{typed}\n\nMèo hai.\n\nKhông có.",
        "none": "Mèo một.\n\nMèo hai.\n\nKhông có.",
    }[where]
    assert ("1 đoạn" in out["said"]) is (where == "same" and which == "Thay hết")
    assert ("Chưa hoàn tác được" in out["said"]) is (where == "same" and which == "Thay")
    if not (where == "same" and which == "Thay"):  # ca này không có đoạn nào trả lại nên không có bước để lùi
        assert out["z"] == out["before"]
