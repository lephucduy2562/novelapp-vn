"""Kiểm thử giao diện GD8c 8c.12 phần 3: Thế giới, Nhân vật, hồ sơ dưới tên từng người, xưng hô."""

from __future__ import annotations

import pytest

from tests.test_ui_book_setup_8d3 import _run

_CASES = {
    "memory_items_come_first_and_stay_out_of_the_count": """
        db = settled('world', { world_draft: world() });
        await open();
        const heads = h.appRoot.querySelectorAll('.bs-block h2').map((e) => e.textContent);
        eq(heads, ['Thế giới của truyện', 'Có ai có sức mạnh khác thường không?', 'AI nhớ lại, cần bạn kiểm tra', 'Điều luôn đúng', 'Nơi chốn, luật lệ, đồ vật']);
        eq(h.appRoot.querySelector('.bs-w-top').children.length, 2);
        eq(h.appRoot.querySelector('.bs-w-g').textContent, 'Nơi chốn 1 mục');
        eq([buttons().at(-1), Boolean(el('bs-w-pick-1')), Boolean(el('bs-w-yes-1'))], ['Nhận 2 mục, sang nhân vật', false, true]);
        el('bs-w-yes-1').click();
        eq([buttons().at(-1), has('Sẽ nhận'), has('còn 1 mục')], ['Nhận 3 mục, sang nhân vật', true, true]);
    """,
    "skipped_world_says_so_and_offers_the_ai": """
        db = settled('character', { world_draft: null });
        await open('world');
        eq([has('Chưa dựng thế giới cho sách này'), Boolean(btn(h.appRoot, 'Nhờ AI dựng thế giới')), buttons()],
          [true, true, ['Về ba hướng truyện', 'Tiếp: nhân vật']]);
    """,
    "profile_sits_under_its_person": """
        db = settled('character', { people_draft: taken(), cards: [card(10)] });
        await open();
        const lines = rows();
        eq(lines.map((li) => li.querySelectorAll('.bs-h-slot').length), [1, 1, 1]);
        eq([lines[0].textContent.includes('Bản 0'), lines[1].textContent.includes('Bản 0')], [true, false]);
        eq([Boolean(el('bs-h-ask-10')), Boolean(el('bs-h-ask-11')), Boolean(el('bs-h-ask-12'))], [false, true, true]);
    """,
    "people_have_no_profile_before_being_accepted": """
        db = settled('character', { world_draft: world({ is_accepted: true }) });
        await open();
        eq([rows().length, h.appRoot.querySelectorAll('.bs-h-slot').length], [3, 0]);
    """,
    "chosen_profile_folds_and_opens_again": """
        db = settled('character', { people_draft: taken(), cards: [card(10, { pick: 1, routed_indexes: [0] })] });
        await open();
        eq([has('Hồ sơ: Bản 1'), has('Bản 0'), Boolean(btn(h.appRoot, 'Viết lại'))], [true, false, false]);
        el('bs-h-open-10').click();
        eq([has('Bản 0'), el('bs-h-10-1').checked, el('bs-h-10-part-2').checked, Boolean(btn(h.appRoot, 'Viết lại'))], [true, true, false, true]);
        el('bs-h-fold-10').click();
        eq([has('Bản 0'), Boolean(el('bs-h-open-10')), calls.length], [false, true, 0]);
    """,
    "choosing_does_not_fold_by_itself": """
        db = settled('character', { people_draft: taken(), cards: [card(10)] });
        replies.choose_card = (b) => { Object.assign(db.cards[0], { pick: b.pick, routed_indexes: b.routed_indexes }); };
        await open();
        eq(Boolean(el('bs-h-fold-10')), false);
        check('bs-h-10-thin'); await h.tick(12);
        eq([Boolean(el('bs-h-fold-10')), has('Bản 0')], [true, true]);
        el('bs-h-fold-10').click();
        eq([has('Chưa cần hồ sơ kỹ'), has('Bản 0')], [true, false]);
    """,
    "finished_ai_leaves_other_boxes_alone": """
        db = settled('character', { people_draft: taken() });
        await open();
        el('bs-h-ask-10').click(); await h.tick(12);
        const line = rows()[0];
        eq([line.textContent.includes('Đã chạy'), Boolean(btn(line, 'Dừng'))], [true, true]);
        // Trong lúc chờ: đang sửa một người khác và gõ dở một cách gọi.
        el('bs-p-edit-1').click();
        const name = el('bs-p-name'); name.value = 'Liên gõ dở';
        const term = el('bs-x-10-12-first-self_term'); term.value = 'cháu gõ dở';
        await finishCard({ cards: [card(10)] });
        eq([el('bs-p-name') === name, name.value, el('bs-x-10-12-first-self_term') === term, term.value],
          [true, 'Liên gõ dở', true, 'cháu gõ dở']);
        eq([rows()[0].textContent.includes('Bản 0'), Boolean(btn(h.appRoot, 'Dừng'))], [true, false]);
    """,
    "second_profile_waits_and_says_whose_turn_it_is": """
        const toasts = []; h.ctx.showToast = (t) => toasts.push(String(t));
        db = settled('character', { people_draft: taken() });
        await open();
        el('bs-h-ask-10').click(); await h.tick(12);
        el('bs-h-ask-11').click(); await h.tick(12);
        eq([calls.length, toasts.length, toasts[0].startsWith('AI đang viết hồ sơ của một người')], [1, 1, true]);
    """,
    "editing_the_person_keeps_the_running_clock": """
        db = settled('character', { people_draft: taken() });
        await open();
        el('bs-h-ask-10').click(); await h.tick(12);
        el('bs-p-edit-0').click();
        eq([Boolean(el('bs-p-name')), Boolean(btn(rows()[0], 'Dừng'))], [true, true]);
        await finishCard({ cards: [card(10)] });
        eq([Boolean(el('bs-p-name')), rows()[0].textContent.includes('Bản 0')], [true, true]);
    """,
    "failed_profile_is_told_under_its_person": """
        db = settled('character', { people_draft: taken() });
        await open();
        el('bs-h-ask-11').click(); await h.tick(12);
        await finishCard({ ai_error: { role: 'card_suggest', character_id: 11, scenes: false, request_note: '', power_only: false, detail: 'hỏng', code: 'er_ai_shape_twice', params: {}, error_kind: null } }, 502);
        eq(rows().map((li) => li.textContent.includes('AI chưa viết được hồ sơ')), [false, true, false]);
        el('bs-h-again-11').click(); await h.tick(12);
        eq(calls.map((c) => c[2]), [{ character_id: 11 }, { character_id: 11 }]);
    """,
    "guessed_pairs_come_first_and_rows_stay_still": """
        db = settled('character', { people_draft: taken() });
        await open();
        const names = () => h.appRoot.querySelectorAll('.bs-x-r .srow-t').map((e) => e.textContent);
        eq(names(), ['Hạnh và Sáu', 'Hạnh và Liên']);
        replies.patch = () => { db.people_draft.pairs[1] = { ...db.people_draft.pairs[1], relation: 'bác', first: terms('cháu', 'bác'), second: terms('bác', 'cháu'), source: 'relation' }; };
        change('bs-x-10-12-relation', 'bác'); await h.tick(12);
        eq([names(), has('Sáu là bác')], [['Hạnh và Sáu', 'Hạnh và Liên'], true]);
        // Mở lại màn thì cặp ấy không còn là đoán nên về đúng thứ tự.
        await open();
        eq(names(), ['Hạnh và Liên', 'Hạnh và Sáu']);
    """,
    "showing_the_rest_keeps_half_typed_terms": """
        db = settled('character', { people_draft: taken() });
        await open();
        const term = el('bs-x-10-12-first-self_term'); term.value = 'gõ dở';
        eq([el('bs-x-all').textContent, Boolean(el('bs-x-11-12-relation'))], ['Xem 1 cặp chưa đặt', false]);
        el('bs-x-all').click();
        eq([el('bs-x-all').textContent, Boolean(el('bs-x-11-12-relation')), el('bs-x-10-12-first-self_term') === term, term.value],
          ['Thu các cặp còn lại', true, true, 'gõ dở']);
        const rest = el('bs-x-11-12-first-self_term'); rest.value = 'chị';
        el('bs-x-all').click(); el('bs-x-all').click();
        eq([el('bs-x-11-12-first-self_term') === rest, rest.value], [true, 'chị']);
    """,
}


@pytest.mark.parametrize("name", _CASES)
def test_world_and_people(name: str) -> None:
    res = _run(
        """
        const bad = [];
        const eq = (got, want) => {
          if (JSON.stringify(got) !== JSON.stringify(want)) bad.push([got, want]);
        };
        const rows = () => h.appRoot.querySelectorAll('.bs-p-i');
        """
        + _CASES[name]
        + "\nconsole.log(JSON.stringify({ bad }));"
    )
    assert res["bad"] == []
