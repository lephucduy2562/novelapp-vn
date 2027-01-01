"""Kiểm thử giao diện GD8d-NV03: phần Thế giới, phần Nhân vật, hồ sơ và xưng hô ở nơi thiết lập sách."""

from __future__ import annotations

from tests.test_ui_book_setup_8d2 import _PRELUDE as _BASE
from tests.test_ui_save_safety import _run_ui_case

_PRELUDE = (
    _BASE
    + """
Object.getPrototypeOf(h.doc.createElement('div')).getBoundingClientRect = () => ({ top: 0 });
h.win.scrollBy = () => {};
const wItem = (id, group, title, extra = {}) => ({
  id, group, title, content: `Chữ ${title || id}.`, source: 'ai', status: 'picked', is_edited: false, row_id: null, ...extra,
});
const world = (extra = {}) => ({
  summary: 'Một thị trấn.', cultural_sphere: 'vn_indigenous', temporal_era: 'contemporary_modern',
  world_rule_mode: 'mundane_realistic', story_elements: [], is_accepted: false,
  power: { suggested_mode: 'none', suggested_fact: 'Ai cũng thường.', reason: 'Vì đời thường.', mode: 'none',
    is_author_choice: false, fact: 'Ai cũng thường.', items_mode: 'none', fixed_fact_id: null },
  items: [
    wItem(0, 'fact', '', { source: 'author' }), wItem(1, 'fact', '', { source: 'memory', status: 'waiting' }),
    wItem(2, 'place', 'Nhà'), wItem(3, 'society', 'Lệ', { source: 'memory', status: 'waiting' }),
  ],
  ...extra,
});
const person = (id, name, extra = {}) => ({
  id, name, gender: 'female', age: 30, about: `Về ${name}.`, relation_to_main: '', main_to_person: '',
  is_main: false, is_picked: true, character_id: null, ...extra,
});
const folk = () => [
  person(0, 'Hạnh', { is_main: true, age: 27 }), person(1, 'Liên', { relation_to_main: 'dì út', main_to_person: 'cháu', age: 53 }),
  person(2, 'Sáu', { gender: 'male', relation_to_main: 'chủ nợ' }),
];
const people = (extra = {}) => ({
  is_accepted: false, relation_main_id: 0, people: folk(), card_choices: {}, address_sources: {}, pairs: [], ...extra,
});
const terms = (self_term, listener_term) => ({ self_term, listener_term });
const pair = (a, b, extra = {}) => ({
  first_character_id: a, second_character_id: b, is_main_pair: a === 10, relation: '', first: null, second: null, source: null, ...extra,
});
const taken = () => people({
  is_accepted: true,
  people: folk().map((p) => ({ ...p, character_id: 10 + p.id })),
  pairs: [
    pair(10, 11, { relation: 'dì út', first: terms('cháu', 'dì'), second: terms('dì', 'cháu'), source: 'relation' }),
    pair(10, 12, { relation: 'chủ nợ', first: terms('em', 'anh'), second: terms('anh', 'em'), source: 'age' }),
    pair(11, 12),
  ],
});
const card = (id, extra = {}) => ({
  character_id: id, pick: null, routed_indexes: [], other_routed_count: 2,
  options: [0, 1, 2].map((i) => ({ summary: `Bản ${i}`, fields: [{ label: 'Thông tin cơ bản', text: `Chữ hồ sơ ${i}` }, { label: 'Chuyện cũ', text: '' }] })),
  routed: [{ index: 0, kind: 'state', text: 'Vừa về quê.' }, { index: 2, kind: 'goal', text: 'Bán nhà.' }], ...extra,
});
const settled = (step, extra = {}) => setupData({
  title: 'Nhà của dì', current_step: step, author_text: 'Ý.', direction_rounds_json: [three('A')],
  chosen_direction_json: { round_index: 0, direction_index: 0, round_count: 1, ...direction('A1') },
  world_draft: null, people_draft: people(), cards: [], ...extra,
});
// Máy chủ giả của 8d.2 lo PATCH chung; ở đây thêm phần thế giới, người và các nút bấm.
const replies = {};
let finishCard = null;
const serveSetup = async (url, opts = {}) => {
  const body = opts.body ? JSON.parse(opts.body) : undefined;
  const name = url.replace('/api/books/7/book_setup', '').replace('/', '');
  const answer = () => h.jsonRes(200, JSON.parse(JSON.stringify(db)));
  if (opts.method === 'PATCH' && (body.world || body.people || body.character_pair || body.renew_people)) {
    calls.push(['PATCH', '.', body]);
    if (replies.patch) replies.patch(body);
    if (body.world) body.world.items.forEach((x) => Object.assign(db.world_draft.items.find((i) => i.id === x.id), x));
    return replies.status ? h.jsonRes(replies.status, { detail: 'Hỏng.' }) : answer();
  }
  if (opts.method === 'POST' && name === 'setting_suggest') {
    calls.push(['POST', './' + name, body]);
    return new Promise((resolve) => {
      finishAi = async (changes, status = 200) => {
        Object.assign(db, changes, { ai_run: null });
        resolve(h.jsonRes(status, JSON.parse(JSON.stringify(db))));
        await h.tick(10); h.flushTimers(1000); await h.tick(10);
      };
    });
  }
  if (opts.method === 'POST' && name === 'card_suggest') {
    calls.push(['POST', './' + name, body]);
    return new Promise((resolve) => {
      finishCard = async (changes, status = 200) => {
        Object.assign(db, changes, { ai_run: null });
        resolve(h.jsonRes(status, JSON.parse(JSON.stringify(db))));
        await h.tick(12);
      };
    });
  }
  if (opts.method === 'POST' && replies[name]) {
    calls.push(['POST', './' + name, body]);
    replies[name](body);
    return answer();
  }
  return serveBook(url, opts);
};
h.setFetch(serveSetup);
const el = (id) => h.doc.getElementById(id);
const change = (id, value) => { const e = el(id); e.value = value; e.dispatch('input'); e.dispatch('change'); };
const check = (id, on = true) => { const e = el(id); e.checked = on; e.dispatch('change'); };
const save = async () => { h.flushTimers(600); await h.tick(12); };
const cards = () => h.appRoot.querySelectorAll('.bs-h').map((e) => e.children[0]).map((e) => e.textContent.trim());
"""
)


def _run(script: str) -> dict:
    return _run_ui_case(_PRELUDE + script)


def test_direction_leads_to_world_and_never_calls_ai_twice() -> None:
    res = _run(
        """
        const out = {};
        db = settled('direction', { chosen_direction_json: null });
        await open();
        out.before = buttons();
        h.findButtonsByText(h.appRoot, 'Chọn hướng này')[0].click();
        const go = btn(h.appRoot, 'Tiếp: dựng thế giới');
        go.click(); go.click();
        await h.tick(14);
        out.calls = calls.map((c) => c[1]);
        out.wait = [ruleOf(), isLocked()];
        await finishAi({ current_step: 'world', world_draft: world() });
        out.after = [ruleOf(), cards()];
        await press('Về ba hướng truyện');
        calls.length = 0;
        await press('Tiếp: dựng thế giới');
        out.again = [ruleOf(), calls.length];
        console.log(JSON.stringify(out));
        """
    )
    assert "Tiếp: dựng thế giới" not in res["before"]
    assert res["calls"] == [".", "./setting_suggest"]
    assert res["wait"] == ["wait_world", True]
    assert res["after"][0] == "world_new"
    assert res["after"][1] == [
        "Thế giới của truyện",
        "Có ai có sức mạnh khác thường không?",
        "AI nhớ lại, cần bạn kiểm tra",
        "Điều luôn đúng",
        "Nơi chốn, luật lệ, đồ vật",
    ]
    assert res["again"] == ["world_new", 0]


def test_world_items_are_ticked_checked_edited_and_accepted_once() -> None:
    res = _run(
        """
        const out = {};
        db = settled('world', { world_draft: world() });
        replies.accept_world = () => { db.world_draft.is_accepted = true; db.current_step = 'character'; };
        await open();
        await save();
        out.idle = calls.length;
        out.start = [buttons().at(-1), has('còn 2 mục')];
        el('bs-w-yes-3').click();
        el('bs-w-no-1').click();
        out.checked = [buttons().at(-1), has('đã xem hết'), has('Sẽ nhận'), has('Đã bỏ')];
        check('bs-w-pick-0', false);
        out.unticked = buttons().at(-1);
        el('bs-w-edit-2').click();
        el('bs-w-title').value = 'Nhà gỗ'; el('bs-w-text').value = '';
        btn(h.appRoot, 'Lưu').click();
        out.blank = Boolean(el('bs-w-text'));
        el('bs-w-text').value = 'Hai gian.';
        btn(h.appRoot, 'Lưu').click();
        out.edited = [Boolean(el('bs-w-text')), has('bạn đã sửa'), has('Hai gian.')];
        await save();
        out.saved = calls.at(-1)[2].world;
        calls.length = 0;
        // Ô sửa còn mở lúc bấm nhận thì chữ vừa gõ cũng được lấy.
        el('bs-w-edit-2').click();
        el('bs-w-text').value = 'Ba gian.';
        const go = btn(h.appRoot, 'Nhận 2 mục, sang nhân vật');
        go.click();
        await h.tick(20);
        out.accept = calls.map((c) => [c[1], c[2] && c[2].world && c[2].world.items.find((x) => x.id === 2).content]);
        out.where = [h.win.location.hash, ruleOf()];
        console.log(JSON.stringify(out));
        """
    )
    assert res["idle"] == 0
    assert res["start"] == ["Nhận 2 mục, sang nhân vật", True]
    assert res["checked"] == ["Nhận 3 mục, sang nhân vật", True, True, True]
    assert res["unticked"] == "Nhận 2 mục, sang nhân vật"
    assert res["blank"] is True
    assert res["edited"] == [False, True, True]
    assert res["saved"] == {
        "items": [
            {"id": 0, "status": "dropped", "title": "", "content": "Chữ 0."},
            {"id": 1, "status": "dropped", "title": "", "content": "Chữ 1."},
            {"id": 2, "status": "picked", "title": "Nhà gỗ", "content": "Hai gian."},
            {"id": 3, "status": "picked", "title": "Lệ", "content": "Chữ Lệ."},
        ]
    }
    assert res["accept"] == [[".", "Ba gian."], ["./accept_world", None]]
    assert res["where"] == ["#/book_setup/7/character", "people_new"]


def test_leaving_keeps_text_typed_in_an_open_box() -> None:
    res = _run(
        """
        const out = {};
        db = settled('world', { world_draft: world() });
        await open();
        el('bs-w-edit-2').click();
        el('bs-w-text').value = 'Gõ dở.';
        await press('Về ba hướng truyện');
        out.kept = db.world_draft.items[2].content;
        out.rule = ruleOf();
        await open('world');
        el('bs-w-edit-2').click();
        el('bs-w-text').value = 'Thôi không lấy.';
        btn(h.appRoot, 'Thôi').click();
        calls.length = 0;
        await press('Về ba hướng truyện');
        out.cancelled = [db.world_draft.items[2].content, calls.length];
        console.log(JSON.stringify(out));
        """
    )
    assert res == {"kept": "Gõ dở.", "rule": "direction_chosen", "cancelled": ["Gõ dở.", 0]}


def test_changing_power_mode_offers_to_redo_only_that_part() -> None:
    res = _run(
        """
        const out = {};
        const ranked = world();
        Object.assign(ranked.power, { suggested_mode: 'ranked', mode: 'ranked', items_mode: 'ranked', suggested_fact: 'Có năm bậc.', fact: 'Có năm bậc.' });
        ranked.items.push(wItem(4, 'power', 'Năm bậc'));
        db = settled('world', { world_draft: ranked });
        await open();
        out.reason = has('Vì đời thường.');
        el('bs-w-mode-none').click();
        out.none = [has('không ai có sức mạnh'), has('1 mục về sức mạnh bên dưới viết theo mức cũ'), Boolean(btn(h.appRoot, 'Bỏ các mục ấy')), has('Vì đời thường.')];
        btn(h.appRoot, 'Bỏ các mục ấy').click();
        out.dropped = [el('bs-w-pick-4').checked, has('viết theo mức cũ')];
        el('bs-w-mode-ranked').click();
        out.back = [has('Có năm bậc.'), has('Chưa có mục nào về sức mạnh')];
        el('bs-w-mode-soft').click();
        await press('Nhờ AI gợi ý phần sức mạnh');
        out.sent = [calls.at(-2)[2].world.power, calls.at(-1)];
        out.wait = ruleOf();
        db.ai_error = { role: 'setting_suggest', scenes: false, request_note: '', power_only: true, character_id: null, detail: 'x', code: null, params: null, error_kind: 'timeout' };
        await finishAi({}, 502);
        out.error = [ruleOf(), buttons()];
        await press('Thử lại');
        out.retry = calls.at(-1);
        // Mở lại màn giữa chừng thì chỉ còn dựa vào lời máy chủ.
        db.ai_run = { role: 'setting_suggest', scenes: false, power_only: true, character_id: null, started_at: new Date().toISOString() };
        await open();
        out.reopened = ruleOf();
        console.log(JSON.stringify(out));
        """
    )
    assert res["reason"] is True
    assert res["none"] == [True, True, True, False]
    assert res["dropped"] == [False, False]
    assert res["back"] == [True, True]
    assert res["sent"] == [
        {"mode": "soft", "fact": "Trong truyện có người có khả năng đặc biệt, nhưng không có cấp bậc.", "items_mode": "none"},
        ["POST", "./setting_suggest", {"power_only": True}],
    ]
    assert res["wait"] == res["reopened"] == "wait_power"
    assert res["error"] == ["error_power", ["Về ba hướng truyện", "Xem các mục đã có"]]
    assert res["retry"] == ["POST", "./setting_suggest", {"power_only": True}]


def test_accepted_world_takes_late_items_one_by_one_and_says_when_old() -> None:
    res = _run(
        """
        const out = {};
        const done = world({ is_accepted: true });
        done.items[0].status = done.items[2].status = 'accepted';
        done.items.push(wItem(4, 'item', 'Vở', { status: 'dropped' }));
        db = settled('character', { world_draft: done, stale_steps: ['world'] });
        await open('world');
        out.start = [ruleOf(), buttons(), has('đã đổi sau khi dựng thế giới'), Boolean(btn(h.appRoot, 'Gợi ý lại')), Boolean(el('bs-w-pick-2'))];
        el('bs-w-yes-4').click();
        await save();
        out.sent = calls.at(-1)[2].world.items;
        out.taken = Boolean(el('bs-w-yes-4'));
        await press('Giữ nguyên các mục này');
        out.keep = [calls.at(-1)[2], has('đã đổi sau khi dựng thế giới')];
        db = settled('character', { world_draft: null });
        await open('world');
        out.empty = [ruleOf(), buttons()];
        await press('Nhờ AI dựng thế giới');
        out.ask = calls.at(-1).slice(0, 2);
        console.log(JSON.stringify(out));
        """
    )
    assert res["start"] == ["world_done", ["Về ba hướng truyện", "Tiếp: nhân vật"], True, False, False]
    assert res["sent"] == [{"id": 4, "status": "picked", "title": "Vở", "content": "Chữ Vở."}]
    assert res["taken"] is False
    assert res["keep"] == [{"keep_step": "world"}, False]
    assert res["empty"] == ["world_none", ["Về ba hướng truyện", "Tiếp: nhân vật"]]
    assert res["ask"] == ["POST", "./setting_suggest"]


def test_redo_asks_first_only_when_edits_would_be_lost() -> None:
    res = _run(
        """
        const out = { asks: [] };
        h.ctx._uiConfirm = async (o) => { out.asks.push(o.body); return false; };
        db = settled('world', { world_draft: world() });
        db.world_draft.items[2].is_edited = true;
        await open();
        await press('Gợi ý lại');
        out.refused = calls.length;
        db.world_draft.items[2].is_edited = false;
        await open();
        await press('Gợi ý lại');
        out.sent = calls.map((c) => c[1]);
        console.log(JSON.stringify(out));
        """
    )
    assert len(res["asks"]) == 1 and "1 mục bạn đã sửa" in res["asks"][0]
    assert res["refused"] == 0 and res["sent"] == ["./setting_suggest"]


def test_people_before_accepting_edit_add_and_change_the_main_person() -> None:
    res = _run(
        """
        const out = {};
        db = settled('character', { world_draft: world({ is_accepted: true }) });
        await open();
        await save();
        out.idle = calls.length;
        out.start = [ruleOf(), buttons(), has('dì út của Hạnh'), has('27 tuổi · nữ · nhân vật chính')];
        check('bs-p-pick-2', false);
        out.fewer = buttons().at(-1);
        el('bs-p-add').click();
        btn(h.appRoot, 'Lưu').click();
        out.noName = Boolean(el('bs-p-name'));
        el('bs-p-name').value = 'Tú'; el('bs-p-age').value = 'hai mươi';
        btn(h.appRoot, 'Lưu').click();
        out.badAge = Boolean(el('bs-p-name'));
        el('bs-p-age').value = '20'; el('bs-p-relation').value = 'em trai';
        btn(h.appRoot, 'Lưu').click();
        await h.tick();
        out.added = [Boolean(el('bs-p-name')), has('em trai của Hạnh'), buttons().at(-1)];
        await save();
        out.sent = calls.at(-1)[2].people;
        // Đổi nhân vật chính thì quan hệ ghi theo người cũ không còn dùng.
        el('bs-p-edit-0').click(); el('bs-p-main').checked = false;
        btn(h.appRoot, 'Lưu').click(); await h.tick();
        out.noMain = has('Chưa có ai là nhân vật chính');
        el('bs-p-edit-1').click(); el('bs-p-main').checked = true;
        btn(h.appRoot, 'Lưu').click(); await h.tick(); await save();
        const last = calls.at(-1)[2].people;
        out.main = [last.relation_main_id, last.people.map((p) => p.relation_to_main), has('của Hạnh')];
        console.log(JSON.stringify(out));
        """
    )
    assert res["idle"] == 0
    assert res["start"] == ["people_new", ["Về thế giới", "Bỏ qua phần này", "Nhận 3 người"], True, True]
    assert res["fewer"] == "Nhận 2 người"
    assert res["noName"] is True and res["badAge"] is True
    assert res["added"] == [False, True, "Nhận 3 người"]
    assert res["sent"]["relation_main_id"] == 0
    assert [(p["name"], p["is_picked"]) for p in res["sent"]["people"]] == [
        ("Hạnh", True), ("Liên", True), ("Sáu", False), ("Tú", True),
    ]
    assert res["sent"]["people"][3] == {
        "id": 3, "name": "Tú", "gender": None, "age": 20, "about": "", "relation_to_main": "em trai",
        "main_to_person": "", "is_main": False, "is_picked": True,
    }
    assert res["noMain"] is True
    assert res["main"] == [1, ["", "", "", ""], False]


def test_accepting_people_starts_the_main_card_without_locking() -> None:
    res = _run(
        """
        const out = {};
        db = settled('character', { world_draft: world({ is_accepted: true }) });
        replies.accept_people = () => { db.people_draft = taken(); };
        await open();
        await press('Nhận 3 người');
        await h.tick(20);
        out.calls = calls.map((c) => [c[1], c[2] || null]);
        out.running = [ruleOf(), isLocked(), cards(), Boolean(btn(h.appRoot, 'Dừng')), buttons()];
        // Đang viết hồ sơ vẫn sửa xưng hô được.
        replies.patch = () => { db.people_draft.pairs[1] = { ...db.people_draft.pairs[1], relation: 'bác', first: terms('cháu', 'bác'), second: terms('bác', 'cháu'), source: 'relation' }; };
        change('bs-x-10-12-relation', 'bác');
        await h.tick(12);
        out.pair = [calls.at(-1)[2], el('bs-x-10-12-first-self_term').value, Boolean(btn(h.appRoot, 'Dừng')), has('chỉ đoán cách gọi')];
        await finishCard({ cards: [card(10)] });
        out.ready = [cards(), Boolean(btn(h.appRoot, 'Dừng')), Boolean(btn(h.appRoot, 'Viết lại'))];
        console.log(JSON.stringify(out));
        """
    )
    assert res["calls"] == [["./accept_people", None], ["./card_suggest", {"character_id": 10}]]
    assert res["running"] == [
        "people_done", False, ["Những người trong truyện", "Hồ sơ của Hạnh", "Họ gọi nhau thế nào"], True, ["Về thế giới", "Tiếp: cách viết"],
    ]
    assert res["pair"] == [
        {"character_pair": {"first_character_id": 10, "second_character_id": 12, "relation": "bác"}}, "cháu", True, False,
    ]
    assert res["ready"][1:] == [False, True]


def test_card_choice_sends_ticked_parts_and_can_change() -> None:
    res = _run(
        """
        const out = {};
        db = settled('character', { people_draft: taken(), cards: [card(10)] });
        replies.choose_card = (b) => { Object.assign(db.cards[0], { pick: b.pick, routed_indexes: b.routed_indexes }); };
        await open();
        out.before = [has('AI tách riêng'), has('Chữ hồ sơ 1')];
        el('bs-h-read-10-1').click();
        out.read = [has('Chữ hồ sơ 1'), has('Bạn chưa kể gì về phần này')];
        check('bs-h-10-1'); await h.tick(12);
        out.first = [calls.at(-1)[2], has('AI tách riêng'), has('AI còn tách ra 2 điều khác')];
        check('bs-h-10-part-0', false); await h.tick(12);
        out.fewer = calls.at(-1)[2];
        check('bs-h-10-thin'); await h.tick(12);
        out.thin = [calls.at(-1)[2], has('AI tách riêng')];
        console.log(JSON.stringify(out));
        """
    )
    assert res["before"] == [False, False]
    assert res["read"] == [True, True]
    assert res["first"] == [{"character_id": 10, "pick": 1, "routed_indexes": [0, 2]}, True, True]
    assert res["fewer"] == {"character_id": 10, "pick": 1, "routed_indexes": [2]}
    assert res["thin"] == [{"character_id": 10, "pick": "thin", "routed_indexes": []}, False]


def test_card_error_busy_stop_and_a_run_started_elsewhere() -> None:
    res = _run(
        """
        const out = { toasts: [] };
        h.ctx.showToast = (t) => out.toasts.push(String(t));
        db = settled('character', { people_draft: taken(), ai_error: {
          role: 'card_suggest', character_id: 11, scenes: false, request_note: '', power_only: false, detail: 'hỏng', code: 'er_ai_shape_twice', params: {}, error_kind: null } });
        await open();
        out.error = [ruleOf(), cards(), has('AI chưa viết được hồ sơ của Liên.')];
        h.findButtonsByText(h.appRoot, 'Thử lại')[0].click(); await h.tick(12);
        out.retry = calls.at(-1)[2];
        const others = h.findButtonsByText(h.appRoot, 'Nhờ AI viết hồ sơ');
        others.at(-1).click(); await h.tick(12);
        out.busy = [calls.length, out.toasts.length];
        replies.stop_ai = () => { db.ai_error = null; };
        await press('Dừng');
        out.stopped = [calls.at(-1)[1], Boolean(btn(h.appRoot, 'Dừng')), cards().length];

        db = settled('character', { people_draft: taken(), ai_run: { role: 'card_suggest', character_id: 10, scenes: false, started_at: new Date().toISOString() } });
        await open();
        out.elsewhere = [isLocked(), Boolean(btn(h.appRoot, 'Dừng'))];
        Object.assign(db, { ai_run: null, cards: [card(10)] });
        for (let i = 0; i < 3; i += 1) { h.flushTimers(1000); await h.tick(12); }
        out.arrived = [Boolean(btn(h.appRoot, 'Dừng')), has('Bản 0')];
        console.log(JSON.stringify(out));
        """
    )
    assert res["error"] == [
        "people_done",
        ["Những người trong truyện", "Hồ sơ của Liên", "Họ gọi nhau thế nào"],
        True,
    ]
    assert res["retry"] == {"character_id": 11}
    assert res["busy"] == [1, 1]
    assert res["stopped"] == ["./stop_ai", False, 2]
    assert res["elsewhere"] == [False, True]
    assert res["arrived"] == [False, True]


def test_terms_wait_for_both_boxes_and_never_overwrite_typing() -> None:
    res = _run(
        """
        const out = {};
        db = settled('character', { people_draft: taken() });
        await open();
        out.guess = [has('1 cặp app chỉ đoán cách gọi theo tuổi'), has('Xem 1 cặp chưa đặt'), Boolean(el('bs-x-11-12-relation'))];
        el('bs-x-all').click();
        change('bs-x-11-12-first-self_term', 'chị');
        await h.tick(12);
        out.half = [calls.length, h.appRoot.querySelectorAll('.bs-x-half').map((e) => Boolean(e.hidden))];
        replies.patch = (b) => {
          db.people_draft.pairs[2] = { ...db.people_draft.pairs[2], ...b.character_pair, source: 'author' };
          // Trong lúc máy chủ trả lời, tác giả gõ tiếp ô khác.
          el('bs-x-11-12-second-self_term').value = 'em gõ dở';
        };
        change('bs-x-11-12-first-listener_term', 'em');
        await h.tick(12);
        out.full = [calls.at(-1)[2].character_pair, el('bs-x-11-12-second-self_term').value, has('bạn đã sửa'), has('Liên xưng chị, gọi em')];
        console.log(JSON.stringify(out));
        """
    )
    assert res["guess"] == [True, True, False]
    assert res["half"] == [0, [True, True, False]]
    assert res["full"] == [
        {"first_character_id": 11, "second_character_id": 12, "first": {"self_term": "chị", "listener_term": "em"}, "second": None},
        "em gõ dở", True, True,
    ]


def test_editing_an_accepted_person_sends_only_that_person() -> None:
    res = _run(
        """
        const out = {};
        db = settled('character', { people_draft: taken(), stale_steps: ['character'] });
        await open();
        out.old = has('Bạn đã đổi hướng truyện');
        replies.patch = (b) => { if (b.people) db.people_draft.people[2] = { ...db.people_draft.people[2], ...b.people.people[0] }; };
        el('bs-p-edit-2').click(); el('bs-p-age').value = '61';
        btn(h.appRoot, 'Lưu').click(); await h.tick(14);
        out.sent = calls.at(-1)[2].people;
        out.shown = [has('61 tuổi'), Boolean(el('bs-p-name'))];
        // Máy chủ không nhận thì ô sửa vẫn mở với chữ đã gõ.
        replies.status = 400;
        el('bs-p-edit-2').click(); el('bs-p-name').value = 'Liên';
        btn(h.appRoot, 'Lưu').click(); await h.tick(14);
        out.failed = el('bs-p-name') && el('bs-p-name').value;
        delete replies.status;
        btn(h.appRoot, 'Thôi').click();
        replies.patch = (b) => { if (b.renew_people) db.people_draft = people({ people: [person(5, 'Vy', { is_main: true })], relation_main_id: 5 }); db.stale_steps = []; };
        await press('Xem người của hướng mới');
        out.renewed = [ruleOf(), has('Vy'), buttons().at(-1), has('Bạn đã đổi hướng truyện')];
        console.log(JSON.stringify(out));
        """
    )
    assert res["old"] is True
    assert [p["id"] for p in res["sent"]["people"]] == [2]
    assert res["sent"]["people"][0]["age"] == 61 and "character_id" not in res["sent"]["people"][0]
    assert res["shown"] == [True, False]
    assert res["failed"] == "Liên"
    assert res["renewed"] == ["people_new", True, "Nhận 1 người", False]


def test_ai_for_another_part_waits_for_the_running_card() -> None:
    res = _run(
        """
        const out = { toasts: [] };
        h.ctx.showToast = (t) => out.toasts.push(String(t));
        db = settled('character', { people_draft: taken(), world_draft: null, ai_run: { role: 'card_suggest', character_id: 10, scenes: false, started_at: '2026-12-23T10:00:00+07:00' } });
        await open('world');
        await press('Nhờ AI dựng thế giới');
        out.held = [calls.length, out.toasts.length, ruleOf()];
        db.ai_run = null;
        await press('Nhờ AI dựng thế giới');
        out.sent = calls.map((c) => c[1]);
        console.log(JSON.stringify(out));
        """
    )
    assert res["held"] == [0, 1, "world_none"] and res["sent"] == ["./setting_suggest"]


def test_shelf_names_the_new_waits() -> None:
    res = _run(
        """
        const out = {};
        for (const kind of ['world_running', 'world_error', 'world_waiting', 'card_running', 'card_error', 'card_waiting']) {
          out[kind] = h.ctx._shSetupWaitText({ kind });
        }
        console.log(JSON.stringify(out));
        """
    )
    assert res["world_waiting"] == "Gợi ý thế giới chờ bạn xem"
    assert res["card_running"] == "AI đang viết hồ sơ nhân vật"
    assert all(res.values()) and len(set(res.values())) == 6


def test_finish_dialog_lists_what_the_book_really_lacks() -> None:
    """Đứng ở phần nào, mở từ đâu cũng kể đúng: phần đã nhận thì thôi, phần bỏ qua thì có."""
    res = _run(
        """
        db = settled('character', { people_draft: taken(), arc_source: 'direction' });
        const rest = () => h.doc.querySelectorAll('.bs-rest li').map((e) => e.textContent.split('Làm bù')[0].trim());
        const said = () => h.doc.querySelector('.bs-finish').querySelector('p').textContent;
        const out = {};
        h.ctx._bsOpenFinishDialog({ bookId: 7, setup: db, trigger: null, cancelLabel: 'Thôi' });
        out.skippedWorld = rest(); out.said = said();
        h.ctx._uiCloseDialog(false, false);
        db = setupData({ author_text: 'Ý.', current_step: 'direction', direction_rounds_json: [three('A')], world_draft: null, people_draft: people(), arc_source: 'idea', is_arc_purpose_cut: true });
        h.ctx._bsOpenFinishDialog({ bookId: 7, setup: db, trigger: null, cancelLabel: 'Thôi' });
        out.noDirection = rest(); out.saidEarly = said(); out.saidLong = h.doc.querySelector('.bs-finish').textContent;
        h.ctx._uiCloseDialog(false, false);
        db = setupData({ world_draft: null, people_draft: people() });
        h.ctx._bsOpenFinishDialog({ bookId: 7, setup: db, trigger: null, cancelLabel: 'Thôi' });
        out.saidContext = said();
        console.log(JSON.stringify(out));
        """
    )
    assert res["skippedWorld"] == ["Thế giới", "Kế hoạch mở đầu"]
    assert res["said"].startswith("Những gì bạn đã chọn")
    assert res["noDirection"] == ["Hướng truyện", "Thế giới", "Nhân vật", "Kế hoạch mở đầu"]
    assert res["saidEarly"].startswith("Sách mới có ý tưởng của bạn.")
    assert "Phần này dài hơn 2.000 ký tự" in res["saidLong"]
    assert res["saidContext"].startswith("Sách mới chỉ có bối cảnh")
