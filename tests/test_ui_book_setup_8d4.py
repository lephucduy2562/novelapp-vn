"""Kiểm thử giao diện GD8d-NV04: phần Cách viết và phần Kế hoạch mở đầu ở nơi thiết lập sách."""

from __future__ import annotations

from tests.test_ui_book_setup_8d3 import _PRELUDE as _BASE
from tests.test_ui_save_safety import _run_ui_case

_PRELUDE = (
    _BASE
    + """
const folks = [{ id: 10, name: 'Hạnh' }, { id: 11, name: 'Liên' }];
const makePlan = (created_at = 'p1') => ({
  created_at,
  stages: [
    { text: 'Về quê.', chapter_count: 2, is_turn: false }, { text: 'Mặc cả.', chapter_count: 4, is_turn: true },
    { text: 'Ở lại.', chapter_count: 1, is_turn: false },
  ],
  cast: { focus: [10], may_appear: [11], absent: [] },
  hidden_threads: [
    { id: 0, label: 'Khoản vay', content: 'Cậu đứng tên.', category: 'secret', payoff_plan: '', is_picked: true },
    { id: 3, label: 'Đi xa', content: 'Giấu tin.', category: 'unsaid', payoff_plan: '', is_picked: false },
  ],
});
const opening = (extra = {}) => ({
  purpose: 'Chị về nhà.', end_state: 'Chị ở lại.', planned_chapters: 12, plan: null, people: folks, ...extra,
});
const atPart = (step, extra = {}) => settled(step, {
  world_draft: world({ is_accepted: true }), people_draft: taken(), opening_draft: opening(), arc_source: 'direction', ...extra,
});
const told = [];
h.ctx.showToast = (text) => told.push(text);
let finishPlan = null;
let opened = '';
h.ctx._replaceRouteHash = (hash) => { opened = hash; };
h.setFetch(async (url, opts = {}) => {
  const body = opts.body ? JSON.parse(opts.body) : undefined;
  const answer = () => h.jsonRes(200, JSON.parse(JSON.stringify(db)));
  if (opts.method === 'POST' && url.endsWith('/plan_unit')) {
    calls.push(['POST', './plan_unit', body]);
    return new Promise((resolve) => {
      finishPlan = async (changes, status = 200) => {
        Object.assign(db, changes, { ai_run: null });
        resolve(h.jsonRes(status, JSON.parse(JSON.stringify(db))));
        await h.tick(16);
      };
    });
  }
  if (opts.method === 'POST' && url.endsWith('/finish')) {
    calls.push(['POST', './finish', body]);
    return replies.finishStatus ? h.jsonRes(replies.finishStatus, { detail: 'Hỏng.' }) : answer();
  }
  if (opts.method === 'PATCH' && (body.writing || body.opening || body.renew_opening)) {
    calls.push(['PATCH', '.', body]);
    if (body.writing) db.writing = body.writing;
    if (body.opening) {
      const { plan, ...boxes } = body.opening;
      Object.assign(db.opening_draft, boxes);
      if (plan) Object.assign(db.opening_draft.plan, { stages: plan.stages, cast: plan.cast });
    }
    if (body.renew_opening) { db.opening_draft = opening({ purpose: 'Hướng mới.' }); db.stale_steps = []; }
    if (body.current_step) db.current_step = body.current_step;
    return answer();
  }
  return serveSetup(url, opts);
});
const last = () => calls.at(-1)[2];
const titles = () => h.appRoot.querySelectorAll('.bs-block h2').map((e) => e.textContent.trim());
const stages = () => h.appRoot.querySelectorAll('.bs-k-list li').map((e) => e.textContent.trim());
"""
)


def _run(script: str) -> dict:
    return _run_ui_case(_PRELUDE + script)


def test_writing_is_ready_to_skip_and_saves_the_shown_narrator() -> None:
    res = _run(
        """
        const out = {};
        db = atPart('writing');
        await open();
        out.start = [ruleOf(), buttons(), el('bs-c-narrative_pov-third_limited').checked, el('bs-c-who').value, el('bs-c-len').value];
        out.minutes = has('mất chừng 12 phút');
        await press('Tiếp: kế hoạch mở đầu');
        out.sent = calls.filter((c) => c[0] === 'PATCH').map((c) => c[2]);
        out.after = ruleOf();
        console.log(JSON.stringify(out));
        """
    )
    assert res["start"] == ["writing", ["Về nhân vật", "Tiếp: kế hoạch mở đầu"], True, "10", "3.000"]
    assert res["minutes"] is True
    assert {"current_step": "opening"} in res["sent"]
    # Người đang hiện trên màn thì phải vào sách, dù tác giả không đụng tới.
    assert [s["writing"]["pov_character_id"] for s in res["sent"] if "writing" in s] == [10]
    assert res["after"] == "opening_new"


def test_writing_choices_length_and_voice() -> None:
    res = _run(
        """
        const out = {};
        db = atPart('writing', { author_text: 'Ý tưởng cũ.' });
        await open();
        check('bs-c-narrative_pov-first_person');
        change('bs-c-who', '11');
        check('bs-c-plot_density-driven');
        out.names = has('Liên tự kể, xưng "tôi"');
        change('bs-c-len', '400');
        out.bad = [el('bs-c-len').getAttribute('aria-invalid'), el('bs-c-len').value];
        calls.length = 0;
        await press('Tiếp: kế hoạch mở đầu');
        out.refused = [told.at(-1), calls.length, ruleOf()];
        change('bs-c-len', '4500');
        out.good = [el('bs-c-len').getAttribute('aria-invalid'), el('bs-c-len').value, has('chừng 18 phút')];
        await press('Xem lại ý tưởng bạn đã viết');
        await press('Chép cả đoạn lên ô trên');
        out.voice = el('bs-c-voice').value;
        await save();
        out.sent = last().writing;
        out.shared = [db.writing.narrative_pov];
        fill('bs-c-voice', 'x'.repeat(995));
        await press('Xem lại ý tưởng bạn đã viết');
        await press('Chép cả đoạn lên ô trên');
        out.long = [told.at(-1), el('bs-c-voice').value.length];
        console.log(JSON.stringify(out));
        """
    )
    assert res["names"] is True
    assert res["bad"] == ["true", "400"]
    assert res["refused"][0] == "Mỗi chương từ 500 đến 20.000 từ."
    assert res["refused"][2] == "writing"
    assert res["good"] == ["false", "4.500", True]
    assert res["voice"] == "Ý tưởng cũ."
    assert res["sent"] == {
        "narrative_pov": "first_person", "pov_character_id": 11, "plot_density": "driven",
        "chapter_length_words": 4500, "style_note": "Ý tưởng cũ.",
    }
    assert res["long"] == ["Ô giọng kể chỉ chứa được 1.000 ký tự. Bạn chép riêng câu cần dùng nhé.", 995]


def test_writing_without_people_does_not_invent_a_narrator() -> None:
    res = _run(
        """
        db = atPart('writing', { people_draft: people(), opening_draft: opening({ people: [] }) });
        await open();
        const out = [has('Bạn chưa thêm nhân vật nào.'), el('bs-c-who'), has('đi theo nhân vật chính')];
        calls.length = 0;
        await press('Về nhân vật');
        console.log(JSON.stringify([...out, calls.filter((c) => c[2] && c[2].writing).length]));
        """
    )
    assert res == [True, None, True, 0]


def test_splitting_runs_inside_the_page_and_shows_everything() -> None:
    res = _run(
        """
        const out = {};
        db = atPart('opening');
        await open();
        out.start = [ruleOf(), titles(), buttons()];
        await press('Sửa');
        fill('bs-k-text', 'Chữ mới.');
        await press('Nhờ AI chia chặng');
        out.blocked = [told.at(-1), calls.filter((c) => c[1] === './plan_unit').length];
        await press('Lưu');
        change('bs-k-chapters', '10');
        await press('Nhờ AI chia chặng');
        out.order = calls.map((c) => [c[1], c[2] && c[2].opening && c[2].opening.purpose]);
        out.running = [ruleOf(), titles(), buttons(), el('bs-k-chapters').disabled, isLocked(), Boolean(btn(h.appRoot, 'Dừng'))];
        await finishPlan({ opening_draft: opening({ purpose: 'Chữ mới.', plan: makePlan() }) });
        out.ready = [ruleOf(), titles(), buttons()];
        out.stages = stages();
        out.total = has('Cộng lại 7 chương.');
        out.cast = has('Xoay quanh: Hạnh. Có thể ghé vào: Liên.');
        out.picks = [el('bs-k-thread-0').checked, el('bs-k-thread-3').checked, has('Chưa nói ra')];
        console.log(JSON.stringify(out));
        """
    )
    assert res["start"] == ["opening_new", ["Phần đầu truyện", "Sách của bạn đã có"], ["Về cách viết", "Bắt đầu viết luôn"]]
    assert res["blocked"] == ["Bạn đang sửa dở một chỗ. Bấm Lưu hoặc Thôi trước đã.", 0]
    assert res["order"] == [[".", "Chữ mới."], ["./plan_unit", None]]
    assert res["running"] == [
        "wait_plan", ["Phần đầu truyện", "Các chặng của phần đầu"], ["Về cách viết", "Bắt đầu viết luôn"], True, False, True,
    ]
    assert res["ready"] == [
        "opening_ready",
        ["Phần đầu truyện", "Các chặng của phần đầu", "Ai có mặt trong phần đầu", "Những điều đang giấu", "Sách của bạn đã có"],
        ["Về cách viết", "Nhận kế hoạch, bắt đầu viết"],
    ]
    assert [("Chương 1 đến 2" in res["stages"][0]), ("Chương 3 đến 6" in res["stages"][1]), ("Chương 7" in res["stages"][2])] == [True] * 3
    assert "Bước ngoặt" in res["stages"][1]
    assert (res["total"], res["cast"], res["picks"]) == (True, True, [True, False, True])


def test_editing_the_plan_then_starting_sends_the_screen() -> None:
    res = _run(
        """
        const out = {};
        db = atPart('opening', { opening_draft: opening({ plan: makePlan() }) });
        await open();
        el('bs-k-edit-1').click();
        el('bs-k-text').value = 'Về nhà cũ.';
        el('bs-k-count').value = '21';
        el('bs-k-turn').checked = true;
        await press('Lưu');
        out.count = [told.at(-1), Boolean(el('bs-k-text'))];
        el('bs-k-count').value = '3';
        await press('Lưu');
        h.appRoot.querySelectorAll('.bs-k-list li')[2].querySelectorAll('button')[1].click();
        out.dropped = told.at(-1);
        await press('Thêm chặng');
        await press('Thôi');
        out.left = stages().length;
        await press('Thêm chặng');
        await press('Lưu');
        out.blank = told.at(-1);
        await press('Thôi');
        el('bs-k-cast').click();
        el('bs-k-cast-11-absent').click();
        check('bs-k-thread-0', false);
        calls.length = 0;
        await press('Nhận kế hoạch, bắt đầu viết');
        out.sent = calls.map((c) => [c[1], c[2]]);
        out.hash = opened;
        console.log(JSON.stringify(out));
        """
    )
    assert res["count"] == ["Mỗi chặng từ 1 đến 20 chương.", True]
    assert res["dropped"] == "Đã bỏ chặng 3. Bấm Chia lại nếu muốn AI đề xuất lại."
    assert res["left"] == 2
    assert res["blank"] == "Ô này đang trống."
    assert res["sent"][0][1]["opening"]["plan"] == {
        "created_at": "p1",
        "stages": [
            {"text": "Về nhà cũ.", "chapter_count": 3, "is_turn": True},
            {"text": "Mặc cả.", "chapter_count": 4, "is_turn": False},
        ],
        "cast": {"focus": [10], "may_appear": [], "absent": [11]},
        "hidden_threads": [{"id": 0, "is_picked": False}, {"id": 3, "is_picked": False}],
    }
    assert res["sent"][1] == ["./finish", {"accept_opening": True}]
    assert res["hash"] == "#/presets/ready"


def test_unsaved_new_stage_is_never_sent() -> None:
    res = _run(
        """
        db = atPart('opening', { opening_draft: opening({ plan: makePlan() }) });
        await open();
        await press('Thêm chặng');
        change('bs-k-chapters', '9');
        await save();
        console.log(JSON.stringify([last().opening.plan.stages.length, Boolean(el('bs-k-text'))]));
        """
    )
    assert res == [3, True]


def test_error_and_stop_keep_the_page_usable() -> None:
    res = _run(
        """
        const out = {};
        db = atPart('opening');
        await open();
        await press('Nhờ AI chia chặng');
        await finishPlan({ ai_error: { role: 'plan_unit', detail: 'x', code: null, error_kind: null } }, 502);
        out.error = [ruleOf(), has('Phần bạn viết ở trên vẫn còn.'), buttons(), Boolean(btn(h.appRoot, 'Sửa'))];
        db.ai_error = null;
        await press('Thử lại');
        await press('Dừng');
        out.stopped = [ruleOf(), titles(), calls.at(-1)[1]];
        console.log(JSON.stringify(out));
        """
    )
    assert res["error"] == ["error_plan", True, ["Về cách viết", "Bắt đầu viết luôn"], True]
    assert res["stopped"] == ["opening_new", ["Phần đầu truyện", "Sách của bạn đã có"], "./stop_ai"]


def test_other_ai_run_blocks_splitting_and_the_other_way_round() -> None:
    res = _run(
        """
        const out = {};
        const busy = (role) => ({ role, started_at: '2026-12-23T10:00:00+07:00', character_id: 10 });
        db = atPart('opening', { ai_run: busy('card_suggest') });
        await open();
        await press('Nhờ AI chia chặng');
        out.plan = [told.at(-1), calls.filter((c) => c[0] === 'POST').length, ruleOf()];
        db = atPart('character', { ai_run: busy('plan_unit') });
        await open('character');
        await press('Nhờ AI viết hồ sơ');
        out.card = [told.at(-1), calls.filter((c) => c[0] === 'POST').length];
        console.log(JSON.stringify(out));
        """
    )
    assert "hồ sơ" in res["plan"][0]
    assert res["plan"][1:] == [0, "opening_new"]
    assert res["card"] == [
        "AI đang chia chặng cho phần đầu truyện. Đợi xong, hoặc bấm Dừng ở phần Kế hoạch mở đầu trước.", 0,
    ]


def test_changed_direction_offers_two_ways() -> None:
    res = _run(
        """
        const out = {};
        db = atPart('opening', { opening_draft: opening({ plan: makePlan() }), stale_steps: ['opening'] });
        await open();
        out.note = has('Bạn đã đổi hướng truyện sau khi lập kế hoạch này.');
        await press('Giữ kế hoạch này');
        out.kept = [last(), has('Bạn đã đổi hướng truyện'), stages().length];
        db.stale_steps = ['opening'];
        await open();
        await press('Lập lại theo hướng mới');
        await h.tick(16);
        out.renewed = [calls.slice(-2).map((c) => [c[1], c[2] || null]), ruleOf(), has('Hướng mới.')];
        console.log(JSON.stringify(out));
        """
    )
    assert res["note"] is True
    assert res["kept"] == [{"keep_step": "opening"}, False, 3]
    assert res["renewed"] == [[[".", {"renew_opening": True}], ["./plan_unit", None]], "wait_plan", True]


def test_have_card_names_what_is_missing() -> None:
    res = _run(
        """
        db = atPart('opening', { world_draft: null, people_draft: people(), opening_draft: opening({ people: [] }), is_arc_purpose_cut: true });
        await open();
        const rows = h.appRoot.querySelectorAll('.bs-k-have li').map((li) => [li.classList.contains('no'), Boolean(li.querySelector('button'))]);
        console.log(JSON.stringify([rows, has('dài hơn 2.000 ký tự')]));
        """
    )
    assert res == [[[False, False], [True, True], [True, True], [False, False], [True, False]], True]


def test_long_text_warning_names_what_the_author_can_shorten() -> None:
    res = _run(
        """
        const texts = (arc_source) =>
          vm.runInContext('_bsListFinishTexts', h.ctx)({ arc_source, is_arc_purpose_cut: true, stale_steps: [] }).at(-1);
        console.log(JSON.stringify([texts('direction'), texts('idea')]));
        """
    )
    assert res[0].startswith("Lời bạn nói thêm dài hơn 2.000 ký tự") and "ở phần Hướng truyện" in res[0]
    assert res[1].startswith("Phần này dài hơn 2.000 ký tự")


def test_failed_start_stays_on_the_page() -> None:
    res = _run(
        """
        db = atPart('opening');
        replies.finishStatus = 400;
        await open();
        await press('Bắt đầu viết luôn');
        const go = btn(h.appRoot, 'Bắt đầu viết luôn');
        console.log(JSON.stringify([go.disabled, opened]));
        """
    )
    assert res == [False, ""]


def test_finish_dialog_says_when_the_old_plan_is_left_out() -> None:
    res = _run(
        """
        const said = (stale_steps) => {
          db = atPart('writing', { stale_steps });
          h.ctx._bsOpenFinishDialog({ bookId: 7, setup: db, trigger: null, cancelLabel: 'Thôi' });
          const text = h.doc.querySelector('.bs-finish').textContent;
          h.ctx._uiCloseDialog(false, false);
          return text.includes('nên kế hoạch ấy không vào sách');
        };
        console.log(JSON.stringify([said([]), said(['world']), said(['opening'])]));
        """
    )
    assert res == [False, False, True]
