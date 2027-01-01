"""Kiểm thử giao diện GD8d-NV01: màn Thiết lập sách, nhóm Đang thiết lập ở Tủ sách, bước 2 của Bắt đầu."""

from __future__ import annotations

import json

from tests.test_ui_save_safety import _run_ui_case
from tests.test_ui_shelf_8b9c import _COMMON_FILES

_PRELUDE = f"""
const h = createHarness({{ files: {json.dumps(_COMMON_FILES)} }});
const ready = {{
  configured: true, name: 'P', chat_model: 'm', api_key_hint: '****abcd',
  providers: [{{ name: 'P', base_url: 'https://x', api_key_hint: '****abcd' }}],
  models: [{{ name: 'm', provider: 'P', max_output_tokens: 8192, used_by: [] }}],
}};
const setupRow = (id, extra = {{}}) => ({{
  id, title: 'Sách chưa đặt tên', current_step: 'idea', author_text_excerpt: 'Một ý.',
  last_edited_at: '2026-12-23T10:00:00+07:00', waiting_item: null, ...extra,
}});
const bookRow = (id, edited) => ({{
  id, title: 'Cuốn ' + id, description: '', created_at: '2026-12-20T08:00:00Z', last_edited_at: edited,
  written_chapter_count: 1, planned_total_chapters: 1, next_chapter_number: 2, waiting_item: null,
}});
const setupData = (extra = {{}}) => ({{
  book_id: 7, title: 'Sách chưa đặt tên', setup_status: 'preparing', current_step: 'idea',
  setting_choice_json: {{ cultural_sphere: null, temporal_era: null, world_rule_mode: null, story_elements: null }},
  author_text: '', updated_at: '2026-12-23T10:00:00+07:00', deleted: 0, author_note: '',
  question_rounds_json: [], direction_rounds_json: [], chosen_direction_json: null,
  idea_basis: 'y1', stale_steps: [], ai_run: null, ai_error: null, arc_source: null, is_arc_purpose_cut: false,
  writing: {{ narrative_pov: 'third_limited', pov_character_id: null, plot_density: 'balanced', chapter_length_words: 3000, style_note: '' }},
  opening_draft: null, ...extra,
}});
const serve = (shelf, providers) => h.setFetch(async (url) => {{
  if (url === '/api/shelf') return h.jsonRes(200, {{ books: [], setup_books: [], trashed_books: [], ...shelf }});
  if (url === '/api/providers') return h.jsonRes(200, providers);
  return h.jsonRes(200, []);
}});
const ruleOf = () => (h.appRoot.querySelector('.next') || {{ dataset: {{}} }}).dataset.ruleId;
const type = (text) => {{
  const t = h.doc.getElementById('bs-idea');
  t.value = text;
  t.dispatch('input');
}};
const btn = (root, text) => h.findButtonsByText(root, text)[0];
"""


def test_idea_screen_creates_one_book_and_saves_in_order() -> None:
    """Chưa viết gì thì không tạo sách; viết nhanh trong lúc đang gửi chỉ ra một POST, chữ sau đi bằng PATCH."""
    res = _run_ui_case(
        _PRELUDE
        + """
        const calls = [];
        let releasePost;
        h.setFetch(async (url, opts = {}) => {
          // Tủ sách chỉ được đọc để nhận lại cuốn vừa tạo khi trả lời bị mất (8c.12)
          if (url === '/api/shelf') return h.jsonRes(200, { books: [], setup_books: [], trashed_books: [] });
          calls.push([opts.method || 'GET', url, opts.body ? JSON.parse(opts.body) : null]);
          if (opts.method === 'POST') {
            return new Promise((r) => { releasePost = () => r(h.jsonRes(201, setupData())); });
          }
          return h.jsonRes(200, setupData());
        });
        await h.ctx.renderBookSetupScreen(h.appRoot);
        await h.tick();
        const ruleEmpty = ruleOf();
        type('   ');
        h.flushTimers(700);
        await h.tick();
        const callsWhenBlank = calls.length;

        type('Một');
        h.flushTimers(700);
        await h.tick();
        type('Một cô gái');
        h.flushTimers(700);
        await h.tick();
        const callsWhilePosting = calls.length;
        releasePost();
        await h.tick(10);
        console.log(JSON.stringify({ ruleEmpty, ruleWritten: ruleOf(), callsWhenBlank, callsWhilePosting, calls }));
        """
    )
    assert res["ruleEmpty"] == "idea_empty"
    assert res["ruleWritten"] == "idea_written"
    assert res["callsWhenBlank"] == 0
    assert res["callsWhilePosting"] == 1
    empty_choice = {"cultural_sphere": None, "temporal_era": None, "world_rule_mode": None, "story_elements": None}
    assert res["calls"] == [
        ["POST", "/api/book_setups", {"author_text": "Một", "setting_choice_json": empty_choice}],
        ["PATCH", "/api/books/7/book_setup", {"author_text": "Một cô gái"}],
    ]


def test_idea_screen_sends_only_changed_field() -> None:
    """Chọn bối cảnh thì không gửi lại ô ý tưởng, để màn cũ không ghi đè chữ mới lưu ở cửa sổ khác."""
    res = _run_ui_case(
        _PRELUDE
        + """
        const bodies = [];
        h.setFetch(async (url, opts = {}) => {
          if (opts.method === 'PATCH') bodies.push(JSON.parse(opts.body));
          return h.jsonRes(200, setupData({ author_text: 'Chữ cũ' }));
        });
        await h.ctx.renderBookSetupScreen(h.appRoot, 7);
        await h.tick();
        const system = h.appRoot.querySelector('#bs-story_elements-system');
        system.checked = true;
        system.dispatch('change');
        h.flushTimers(700);
        await h.tick(8);
        type('Chữ mới');
        h.flushTimers(700);
        await h.tick(8);
        console.log(JSON.stringify({ bodies }));
        """
    )
    assert res["bodies"] == [
        {
            "setting_choice_json": {
                "cultural_sphere": None,
                "temporal_era": None,
                "world_rule_mode": None,
                "story_elements": ["system"],
            }
        },
        {"author_text": "Chữ mới"},
    ]


def test_idea_screen_save_error_blocks_leaving_then_retry() -> None:
    """Lưu lỗi thì hiện Lưu lại và hỏi trước khi rời màn; lưu lại được thì dấu lỗi và khung báo lỗi mất."""
    res = _run_ui_case(
        _PRELUDE
        + """
        let broken = true;
        let patched = null;
        h.setFetch(async (url, opts = {}) => {
          if (opts.method === 'PATCH') {
            if (broken) return h.jsonRes(500, { code: 'er_unknown', detail: 'Hỏng' });
            patched = JSON.parse(opts.body).author_text;
          }
          return h.jsonRes(200, setupData({ author_text: 'Cũ' }));
        });
        await h.ctx.renderBookSetupScreen(h.appRoot, 7);
        await h.tick();
        type('Mới');
        h.flushTimers(700);
        await h.tick(8);
        const hasRetry = Boolean(btn(h.appRoot, 'Lưu lại'));
        const bannerShown = !h.apiErrHost.hidden;

        const guard = vm.runInContext('_beforeLeaveGuard', h.ctx);
        const leaving = guard();
        await h.tick(8);
        const asked = !h.dialog.hidden;
        btn(h.dialog, 'Ở lại').click();
        const allowed = await leaving;

        broken = false;
        btn(h.appRoot, 'Lưu lại').click();
        await h.tick(8);
        console.log(JSON.stringify({
          hasRetry, bannerShown, asked, allowed, patched,
          retryGone: !btn(h.appRoot, 'Lưu lại'), bannerGone: h.apiErrHost.hidden,
        }));
        """
    )
    assert res == {
        "hasRetry": True,
        "bannerShown": True,
        "asked": True,
        "allowed": False,
        "patched": "Mới",
        "retryGone": True,
        "bannerGone": True,
    }


def test_idea_screen_skip_to_writing_and_ready_book() -> None:
    """Chưa viết gì thì Vào viết luôn chỉ nhắc; hộp hỏi nêu bốn phần làm bù; sách đã sẵn sàng thì sang màn sách."""
    res = _run_ui_case(
        _PRELUDE
        + """
        const posts = [];
        let current = setupData({ author_text: 'Một ý' });
        h.setFetch(async (url, opts = {}) => {
          if (opts.method === 'POST') posts.push(url);
          if (opts.method === 'PATCH') posts.push(JSON.parse(opts.body).author_text);
          return h.jsonRes(200, current);
        });
        let replaced = null;
        h.ctx._replaceRouteHash = (hash) => { replaced = hash; };
        const toasts = [];
        h.ctx.showToast = (m) => toasts.push(m);

        await h.ctx.renderBookSetupScreen(h.appRoot);
        btn(h.appRoot, 'Vào viết luôn').click();
        await h.tick();
        const emptyOnlyTold = toasts.length === 1 && h.dialog.hidden && posts.length === 0;

        await h.ctx.renderBookSetupScreen(h.appRoot, 7);
        btn(h.appRoot, 'Vào viết luôn').click();
        await h.tick(8);
        const rows = h.dialog.querySelectorAll('.bs-rest li').length;
        // Chữ gõ sát lúc bấm, chưa tới giờ tự lưu, phải được lưu trước khi vào viết
        type('Một ý vừa gõ');
        btn(h.dialog, 'Vào viết').click();
        await h.tick(8);
        const finished = [...posts, replaced];

        current = setupData({ setup_status: 'ready' });
        await h.ctx.renderBookSetupScreen(h.appRoot, 7);
        const readyGoes = replaced;

        current = setupData({ deleted: 1 });
        await h.ctx.renderBookSetupScreen(h.appRoot, 7);
        const trashed = [Boolean(h.doc.getElementById('bs-idea')), Boolean(btn(h.appRoot, 'Mở Thùng rác'))];
        console.log(JSON.stringify({ emptyOnlyTold, rows, finished, readyGoes, trashed }));
        """
    )
    assert res["emptyOnlyTold"] is True
    assert res["rows"] == 4
    assert res["finished"] == ["Một ý vừa gõ", "/api/books/7/book_setup/finish", "#/presets/ready"]
    assert res["readyGoes"] == "#/books/7"
    assert res["trashed"] == [False, True]


def test_shelf_setup_group_next_bar_and_empty_cards() -> None:
    """Tủ sách tách hai nhóm, nhắc cuốn sửa gần nhất, đếm cả hai nhóm; tủ trống có hai cách tạo.

    Từ GĐ8c 8c.3 cách bày thường là dãy núi (.bk); thẻ sáu mũi khâu (.pre-i) còn ở Danh sách."""
    res = _run_ui_case(
        _PRELUDE
        + """
        const out = {};
        const show = async () => {
          h.win.location.hash = '#/shelf';
          await h.ctx.renderShelfScreen(h.appRoot, { trash: false });
          await h.tick();
        };
        serve({ books: [bookRow(1, '2026-12-22T08:00:00+07:00')], setup_books: [setupRow(7, { current_step: 'world' })] }, ready);
        await show();
        out.setupNewest = ruleOf();
        const peaks = h.appRoot.querySelectorAll('.bk');
        out.peaks = peaks.map((a) => a.className);
        out.peakTexts = ['Phần 3 trong 6: Thế giới', 'Một ý.', 'Đang thiết lập'].map((s) => peaks[0].textContent.includes(s));
        peaks[0].querySelectorAll('button').find((b) => b.textContent === 'Làm tiếp').click();
        out.peakGoes = h.win.location.hash;
        h.storageMap.set('novelapp_shelf_view', 'list');
        await show();
        out.rows = h.appRoot.querySelectorAll('.pre-i').length;
        out.tableRows = h.appRoot.querySelectorAll('.shelf-tbl tbody tr').length;
        out.stitches = h.appRoot.querySelectorAll('.sew i').map((i) => i.className);
        const text = h.appRoot.textContent;
        out.hasTexts = ['2 cuốn', 'Phần 3 trong 6: Thế giới', 'Một ý.', 'Đang viết'].map((s) => text.includes(s));
        h.appRoot.querySelectorAll('.pre-i button').find((b) => b.textContent === 'Làm tiếp').click();
        out.goes = h.win.location.hash;
        btn(h.appRoot, 'Tạo sách cùng AI').click();
        out.aiGoes = h.win.location.hash;
        h.storageMap.set('novelapp_shelf_view', 'covers');

        const olderAndNewer = [bookRow(1, '2026-12-23T12:00:00+07:00'), bookRow(2, '2026-12-01T12:00:00+07:00')];
        serve({ books: olderAndNewer, setup_books: [setupRow(7)] }, ready);
        await show();
        out.bookNewest = ruleOf();

        serve({ setup_books: [setupRow(7)] }, ready);
        await show();
        out.onlySetup = [h.win.location.hash, h.appRoot.textContent.includes('Đang viết'), h.appRoot.textContent.includes('Cách bày sách')];

        h.sessionMap.set('novelapp_start_skipped', '1');
        serve({}, { configured: false });
        await show();
        out.ways = h.appRoot.querySelectorAll('.ways section').length;
        out.primaries = h.appRoot.querySelectorAll('.btn-primary').length;
        btn(h.appRoot, 'Kết nối AI').click();
        await h.tick();
        out.connectOpens = [!h.dialog.hidden, h.win.location.hash];
        console.log(JSON.stringify(out));
        """
    )
    assert res["setupNewest"] == "setup_recent"
    assert res["bookNewest"] == "recent_book"
    assert res["peaks"] == ["bk is-setup", "bk", "bk is-next"]
    assert res["peakTexts"] == [True, True, True]
    assert res["peakGoes"] == "#/book_setup/7"
    assert res["rows"] == 1 and res["tableRows"] == 1
    assert res["stitches"] == ["ok", "ok", "on", "", "", ""]
    assert res["hasTexts"] == [True, True, True, True]
    assert res["goes"] == "#/book_setup/7"
    assert res["aiGoes"] == "#/book_setup"
    assert res["onlySetup"] == ["#/shelf", False, True]
    assert res["ways"] == 2
    assert res["primaries"] == 1
    assert res["connectOpens"] == [True, "#/shelf"]


def test_start_two_ways_and_resume_setup_book() -> None:
    """Q260: bước 2 có hai nút; chưa nối AI thì nút đầu mở chỗ kết nối; có sách thiết lập dở thì nút Làm tiếp."""
    res = _run_ui_case(
        _PRELUDE
        + """
        const out = {};
        // Bước đang làm giữ nút chính, không còn thanh Việc tiếp theo (GĐ8c 8c.3)
        const nowStep = () => h.appRoot.querySelectorAll('.steps3 li').find((li) => li.getAttribute('aria-current') === 'step').querySelector('h2').textContent;
        const show = async (shelf, providers) => {
          h.win.location.hash = '#/start';
          serve(shelf, providers);
          await h.ctx.renderStartScreen(h.appRoot);
          await h.tick();
        };
        const stepBtns = () => h.appRoot.querySelectorAll('.st-acts button').map((b) => b.textContent);
        await show({}, ready);
        out.stepReady = nowStep();
        out.steps = stepBtns();
        h.appRoot.querySelectorAll('.st-acts button').find((b) => b.textContent === 'Tạo sách cùng AI').click();
        out.ai = h.win.location.hash;
        btn(h.appRoot, 'Tự tạo sách').click();
        out.manual = h.win.location.hash;

        await show({}, { configured: false });
        out.stepNoAi = nowStep();
        btn(h.appRoot, 'Tạo sách cùng AI').click();
        await h.tick();
        out.noAi = [!h.dialog.hidden, h.win.location.hash];

        await show({ setup_books: [setupRow(7, { current_step: 'direction' })] }, { configured: false });
        out.stepSetup = nowStep();
        out.said = h.appRoot.textContent.includes('ở phần Hướng truyện');
        h.appRoot.querySelectorAll('.st-acts button').find((b) => b.textContent === 'Làm tiếp').click();
        out.resume = h.win.location.hash;
        console.log(JSON.stringify(out));
        """
    )
    assert res["stepReady"] == "Tạo cuốn sách đầu tiên"
    assert "Tạo sách cùng AI" in res["steps"] and "Tự tạo sách" in res["steps"]
    assert res["ai"] == "#/book_setup"
    assert res["manual"] == "#/books/new"
    assert res["stepNoAi"] == "Kết nối AI"
    assert res["noAi"] == [True, "#/start"]
    assert res["stepSetup"] == "Tạo cuốn sách đầu tiên"
    assert res["said"] is True
    assert res["resume"] == "#/book_setup/7"
