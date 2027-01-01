"""Kiểm thử giao diện GD8c 8c.12 phần 4: Cách viết, Kế hoạch mở đầu và chữ đang gõ dở ở bốn phần sau."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_ui_book_setup_8d4 import _run

_WEB = Path(__file__).resolve().parents[1] / "web"

_CASES = {
    "writing_has_two_rows_of_three_then_length_beside_voice": """
        db = atPart('writing');
        await open();
        const rows = h.appRoot.querySelectorAll('.ans-opts');
        eq(rows.map((r) => [r.classList.contains('is-three'), r.children.length]), [[true, 3], [true, 3]]);
        eq(titles(), ['Ai kể câu chuyện này?', 'Truyện đi nhanh hay chậm?', 'Mỗi chương dài bao nhiêu từ?', 'Bạn thích giọng kể thế nào?']);
        const both = h.appRoot.querySelector('.bs-c-pair');
        eq([Boolean(both.querySelector('#bs-c-len')), Boolean(both.querySelector('#bs-c-voice'))], [true, true]);
        // Nút giải thích không nằm trong nhãn của ô.
        eq(both.querySelectorAll('label .i-btn').length, 0);
    """,
    "turning_stage_is_marked_in_words_and_shape": """
        db = atPart('opening', { opening_draft: opening({ plan: makePlan() }) });
        await open();
        const list = h.appRoot.querySelectorAll('.bs-k-list li');
        eq(list.map((li) => [li.classList.contains('is-turn'), li.textContent.includes('Bước ngoặt')]), [[false, false], [true, true], [false, false]]);
    """,
    "typing_in_a_stage_survives_changes_elsewhere": """
        db = atPart('opening', { opening_draft: opening({ plan: makePlan() }) });
        await open();
        el('bs-k-edit-1').click();
        el('bs-k-text').value = 'Chữ đang gõ'; el('bs-k-count').value = '5'; el('bs-k-turn').checked = true;
        const typed = () => [el('bs-k-text').value, el('bs-k-count').value, el('bs-k-turn').checked];
        el('bs-k-cast').click();
        eq(typed(), ['Chữ đang gõ', '5', true]);
        el('bs-k-cast-11-absent').click();
        eq(typed(), ['Chữ đang gõ', '5', true]);
        // Thôi rồi mở lại thì là chữ đã lưu, không phải chữ gõ dở lần trước.
        await press('Thôi');
        el('bs-k-edit-1').click();
        eq(typed(), ['Về quê.', '2', false]);
    """,
    "keeping_the_old_plan_does_not_drop_typing": """
        db = atPart('opening', { opening_draft: opening({ plan: makePlan() }), stale_steps: ['opening'] });
        replies.patch = () => {};
        await open();
        el('bs-k-edit-purpose').click();
        el('bs-k-text').value = 'Chữ đang gõ';
        await press('Giữ kế hoạch này');
        eq([has('Bạn đã đổi hướng truyện'), el('bs-k-text').value], [false, 'Chữ đang gõ']);
    """,
    "leaving_with_a_wrong_count_keeps_the_words": """
        db = atPart('opening', { opening_draft: opening({ plan: makePlan() }) });
        await open();
        el('bs-k-edit-1').click();
        el('bs-k-text').value = 'Viết lại.'; el('bs-k-count').value = '99';
        await press('Về cách viết');
        eq([ruleOf(), last().opening.plan.stages[0]], ['writing', { text: 'Viết lại.', chapter_count: 2, is_turn: false }]);
    """,
    "leaving_with_an_empty_box_is_a_cancel": """
        db = atPart('opening', { opening_draft: opening({ plan: makePlan() }) });
        await open();
        el('bs-k-edit-1').click();
        el('bs-k-text').value = ' ';
        await press('Về cách viết');
        eq([ruleOf(), calls.length], ['writing', 0]);
    """,
    "leaving_while_saving_still_asks_the_ai": """
        db = atPart('opening');
        await open();
        h.findButtonsByText(h.appRoot, 'Nhờ AI chia chặng')[0].click();
        // Đồng hồ đã chạy thì rời màn ngay, máy chủ vẫn phải nhận được lời nhờ (8c.12 phần 5)
        h.ctx.renderBookSetupScreen(h.appRoot);
        await h.tick(16);
        eq(calls.filter((c) => c[1] === './plan_unit').length, 1);
    """,
    "focus_follows_the_ai_buttons": """
        db = atPart('opening');
        await open();
        await press('Nhờ AI chia chặng');
        h.doc.activeElement = h.doc.body;
        eq(Boolean(el('bs-k-stop')), true);
        await press('Dừng');
        eq(h.doc.activeElement.textContent.trim(), 'Nhờ AI chia chặng');
    """,
    "half_typed_terms_survive_saving_a_person": """
        db = atPart('character', { cards: [] });
        await open();
        const id = 'bs-x-11-12-first-self_term';
        el('bs-x-all').click();
        change(id, 'chị');
        change('bs-x-10-12-second-listener_term', '');
        eq(calls.length, 0);
        el('bs-p-edit-0').click();
        el('bs-p-about').value = 'Chữ mới.';
        await press('Lưu');
        eq([calls.length, Boolean(calls[0][2].people)], [1, true]);
        eq([el(id).value, el('bs-x-10-12-second-listener_term').value], ['chị', '']);
        // Đủ hai ô thì gửi như thường.
        change('bs-x-11-12-first-listener_term', 'chú');
        await h.tick(12);
        eq(calls[1][2].character_pair.first, { self_term: 'chị', listener_term: 'chú' });
    """,
    "late_answer_reaches_the_redrawn_pair": """
        db = atPart('character', { cards: [] });
        await open();
        // Lượt gửi cách gọi còn đang chờ thì khối đã vẽ lại vì tác giả lưu một người.
        replies.patch = (body) => {
          if (body.character_pair) {
            Object.assign(db.people_draft.pairs[2], { first: terms('tôi', 'ông'), source: 'author' });
          }
        };
        let answerPair;
        h.setFetch(async (url, opts = {}) => {
          if (opts.body && opts.body.includes('character_pair')) await new Promise((r) => { answerPair = r; });
          return serveSetup(url, opts);
        });
        el('bs-x-all').click();
        el('bs-x-11-12-first-self_term').value = 'tôi';
        change('bs-x-11-12-first-listener_term', 'ông');
        await h.tick(12);
        el('bs-p-edit-0').click();
        el('bs-p-about').value = 'Chữ mới.';
        await press('Lưu');
        eq([Boolean(el('bs-p-about')), has('Liên xưng tôi, gọi ông')], [false, false]);
        answerPair(); await h.tick(20);
        eq([has('Liên xưng tôi, gọi ông'), el('bs-x-11-12-first-self_term').value], [true, 'tôi']);
    """,
    "typing_in_a_world_item_survives_ticking_another": """
        db = settled('world', { world_draft: world() });
        await open();
        el('bs-w-edit-2').click();
        el('bs-w-title').value = 'Nhà cũ'; el('bs-w-text').value = 'Chữ đang gõ';
        check('bs-w-pick-0', false);
        eq([el('bs-w-title').value, el('bs-w-text').value], ['Nhà cũ', 'Chữ đang gõ']);
        el('bs-w-yes-1').click();
        eq([el('bs-w-title').value, el('bs-w-text').value], ['Nhà cũ', 'Chữ đang gõ']);
        await press('Thôi');
        el('bs-w-edit-2').click();
        eq(el('bs-w-text').value, 'Chữ Nhà.');
    """,
    "leaving_a_person_with_a_wrong_age_keeps_the_rest": """
        db = settled('character', { world_draft: world({ is_accepted: true }) });
        await open();
        el('bs-p-edit-1').click();
        el('bs-p-about').value = 'Viết lại.'; el('bs-p-age').value = 'năm ba'; el('bs-p-name').value = '';
        await press('Về thế giới');
        const sent = last().people.people[1];
        eq([sent.name, sent.age, sent.about], ['Liên', 53, 'Viết lại.']);
    """,
    "keeping_old_people_waits_for_the_open_form": """
        db = settled('character', { world_draft: world({ is_accepted: true }), stale_steps: ['character'] });
        await open();
        el('bs-p-edit-1').click();
        el('bs-p-about').value = 'Đang gõ.';
        await press('Giữ nguyên những người này');
        eq([calls.length, el('bs-p-about').value], [0, 'Đang gõ.']);
    """,
}


@pytest.mark.parametrize("name", _CASES)
def test_last_parts(name: str) -> None:
    res = _run(
        """
        const bad = [];
        const eq = (got, want) => {
          if (JSON.stringify(got) !== JSON.stringify(want)) bad.push([got, want]);
        };
        """
        + _CASES[name]
        + "\nconsole.log(JSON.stringify({ bad }));"
    )
    assert res["bad"] == []


def test_old_card_frame_is_gone() -> None:
    """Khung thẻ cũ của Thiết lập sách đã thay hết bằng khối nằm thẳng trên giấy."""
    scripts = "".join(p.read_text(encoding="utf-8") for p in (_WEB / "js").glob("book_setup*.js"))
    css = (_WEB / "css" / "app.css").read_text(encoding="utf-8")
    assert "_bsCard" not in scripts
    assert "bs-sec" not in scripts + css
