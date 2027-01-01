"""Kiểm thử X2 cho GD8b-NV09c: chạy mã JS thật của Tủ sách, Sách mới, Bắt đầu trên JSON máy chủ thử."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app import storage
from app.main import create_app
from tests.test_ui_save_safety import _run_ui_case

_COMMON_FILES = [
    "web/js/ui_text.js",
    "web/js/api.js",
    "web/js/app.js",
    "web/js/world.js",
    "web/js/settings.js",
    "web/js/shelf.js",
    "web/js/book_setup.js",
    "web/js/book_setup_world.js",
    "web/js/book_setup_plan.js",
    "web/js/new_book.js",
    "web/js/start.js",
]


def _make_shelf_server(tmp_path: Path) -> tuple[TestClient, Path]:
    db_path = tmp_path / "ui_shelf_8b9c.db"
    cfg_path = tmp_path / "cfg.toml"
    app = create_app(database_path=db_path, config_path=cfg_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "MatKhauThu123!"}).status_code == 204
    return client, db_path


def test_ui_shelf_views_waiting_xss_trash_and_undo(tmp_path: Path) -> None:
    """5.2 & 5.5: Bìa/Danh sách (nhớ mode), ẩn 0/0, 4 loại waiting_item, XSS <b>, sửa/bỏ thùng rác + Hoàn tác, xóa hẳn, dọn lỗi giữa chừng."""
    client, db_path = _make_shelf_server(tmp_path)
    conn = storage.open_database(db_path)
    try:
        b1 = storage.create_book(conn, "<b>Bến đò</b>", "Truyện sông nước")
        ch1 = storage.create_chapter(conn, b1["id"], "Mở đầu")
        storage.save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, error, created_at) "
            "VALUES (?, 'd', 'awaiting_outline_approval', '', '2026-12-23T08:00:00+07:00')",
            (ch1["id"],),
        )
        b2 = storage.create_book(conn, "Sách trống 0/0", "")
        b3 = storage.create_book(conn, "Sách đang chạy", "")
        ch3 = storage.create_chapter(conn, b3["id"], "C1")
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, error, created_at) "
            "VALUES (?, 'd', 'drafting', '', '2026-12-23T09:00:00+07:00')",
            (ch3["id"],),
        )
        b4 = storage.create_book(conn, "Sách thùng rác 1", "")
        b5 = storage.create_book(conn, "Sách thùng rác 2", "")
        storage.delete_book(conn, b4["id"])
        storage.delete_book(conn, b5["id"])
        conn.commit()
    finally:
        conn.close()

    shelf_json = json.dumps(client.get("/api/shelf").json(), ensure_ascii=False)
    res = _run_ui_case(
        f"""
        const serverShelf = {shelf_json};
        const h = createHarness({{ files: {json.dumps(_COMMON_FILES)} }});
        let curShelf = JSON.parse(JSON.stringify(serverShelf));
        let undeleteCalls = 0;
        let purgeCalls = 0;
        let patchBody = null;
        let lastToastOpts = null;
        const origShowToast = h.ctx.showToast;
        h.ctx.showToast = (msg, opts) => {{
          lastToastOpts = {{ msg, opts }};
          return origShowToast(msg, opts);
        }};
        h.setFetch(async (url, opts = {{}}) => {{
          if (url === '/api/shelf') return h.jsonRes(200, curShelf);
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          if (url === '/api/books/{b1["id"]}' && opts.method === 'PATCH') {{
            patchBody = JSON.parse(opts.body);
            return h.jsonRes(200, {{ id: {b1["id"]}, title: patchBody.title }});
          }}
          if (url === '/api/books/{b2["id"]}' && opts.method === 'DELETE') {{
            return h.jsonRes(204, null);
          }}
          if (url === '/api/books/{b2["id"]}/undelete' && opts.method === 'POST') {{
            undeleteCalls += 1;
            return h.jsonRes(200, {{ id: {b2["id"]}, deleted: 0 }});
          }}
          if (url.endsWith('/purge') && opts.method === 'POST') {{
            purgeCalls += 1;
            if (purgeCalls === 2) return h.jsonRes(500, {{ code: 'er_unknown', detail: 'Hỏng giữa chừng' }});
            return h.jsonRes(204, null);
          }}
          return h.jsonRes(200, {{}});
        }});

        await h.ctx.renderShelfScreen(h.appRoot, {{ trash: false }});
        await h.tick();
        const coverCount = h.appRoot.querySelectorAll('.bk').filter(b => !b.classList.contains('is-next')).length;
        const hasZeroZero = h.appRoot.textContent.includes('0 / 0');
        const nextText = (h.appRoot.querySelector('.next-text') || {{ textContent: '' }}).textContent;
        const hasInjectedBold = Boolean(h.appRoot.querySelector('.next-text b b'));
        const nextRule = (h.appRoot.querySelector('.next') || {{ dataset: {{}} }}).dataset.ruleId;

        // Chuyển sang Danh sách -> nhớ ở localStorage
        const listSegBtn = h.findButtonsByText(h.appRoot, 'Danh sách')[0];
        listSegBtn.click();
        await h.tick();
        const savedMode = h.storageMap.get('novelapp_shelf_view');
        const hasTable = Boolean(h.appRoot.querySelector('table.tbl'));
        const hasTableMenuBtn = h.appRoot.querySelectorAll('table.tbl button').some(b => (b.getAttribute('aria-label') || '').startsWith('Việc với sách'));

        const bySub = (root, sub) => root.querySelectorAll('button').filter(b => b.textContent.includes(sub));
        // Bỏ vào thùng rác & Hoàn tác sau khi sang màn khác
        const b2MenuBtn = h.appRoot.querySelectorAll('button').find(b => b.getAttribute('aria-label') === 'Việc với sách Sách trống 0/0');
        b2MenuBtn.click();
        await h.tick();
        const uiMenu = h.doc.getElementById('ui-menu');
        bySub(uiMenu, 'Bỏ vào thùng rác')[0].click();
        await h.tick(4);
        bySub(h.dialog, 'Bỏ vào thùng rác')[0].click();
        await h.tick(4);
        h.win.location.hash = '#/settings';
        if (lastToastOpts && lastToastOpts.opts && lastToastOpts.opts.onUndo) {{
          await lastToastOpts.opts.onUndo();
        }}

        // Mở Thùng rác -> dọn thùng rác hỏng giữa chừng -> báo sh_purge_part
        h.win.location.hash = '#/shelf/trash';
        await h.ctx.renderShelfScreen(h.appRoot, {{ trash: true }});
        await h.tick();
        const trashHasTwo = h.appRoot.querySelectorAll('.trow').length === 2;
        bySub(h.appRoot, 'Dọn thùng rác')[0].click();
        await h.tick(2);
        const hasBackupBtn = h.findButtonsByText(h.dialog, 'Sao lưu trước').length === 1;
        h.findButtonsByText(h.dialog, 'Xóa hẳn 2 sách')[0].click();
        await h.tick(6);
        const purgePartToast = (lastToastOpts && lastToastOpts.msg) || '';

        console.log(JSON.stringify({{
          coverCount,
          hasZeroZero,
          nextRule,
          nextText,
          hasInjectedBold,
          savedMode,
          hasTable,
          hasTableMenuBtn,
          undeleteCalls,
          trashHasTwo,
          hasBackupBtn,
          purgePartToast,
        }}));
        """
    )
    assert res["coverCount"] == 3
    assert res["hasZeroZero"] is False
    assert res["nextRule"] == "book_waiting"
    assert "<b>Bến đò</b>" in res["nextText"]
    assert res["hasInjectedBold"] is False
    assert res["savedMode"] == "list"
    assert res["hasTable"] is True
    assert res["hasTableMenuBtn"] is True
    assert res["undeleteCalls"] == 1
    assert res["trashHasTwo"] is True
    assert res["hasBackupBtn"] is True
    assert "Đã xóa hẳn 1 trong 2 sách." in res["purgePartToast"]


def test_ui_new_book_wizard_validation_draft_and_replace_route(tmp_path: Path) -> None:
    """5.3: 4 bước, báo lỗi tại ô, khóa ngày mở đầu khi Không lịch, nháp hỏng/mở/bỏ, giữ/đổi request_key, replaceState sang Sẵn sàng."""
    client, _db_path = _make_shelf_server(tmp_path)
    client.post("/api/books", json={"title": "Bến đò mùa lũ"})
    shelf_json = json.dumps(client.get("/api/shelf").json(), ensure_ascii=False)
    preset_json = json.dumps(client.get("/api/presets").json(), ensure_ascii=False)

    res = _run_ui_case(
        f"""
        const serverShelf = {shelf_json};
        const serverPreset = {preset_json};
        const h = createHarness({{ files: {json.dumps(_COMMON_FILES)} }});
        let replacedHash = null;
        h.win.history = {{
          replaceState(_s, _t, url) {{ replacedHash = url; }},
        }};
        h.ctx._renderMatchedRoute = async () => {{}};

        const posts = [];
        let failPost = true;
        h.setFetch(async (url, opts = {{}}) => {{
          if (url === '/api/shelf') return h.jsonRes(200, serverShelf);
          if (url === '/api/presets') return h.jsonRes(200, serverPreset);
          if (url === '/api/books' && opts.method === 'POST') {{
            posts.push(JSON.parse(opts.body));
            if (failPost) {{
              failPost = false;
              return h.jsonRes(400, {{ code: 'cn_too_long', params: {{ part: 'fixed_facts', index: 1 }}, detail: 'Dài quá' }});
            }}
            return h.jsonRes(201, {{ id: 99, title: JSON.parse(opts.body).title }});
          }}
          return h.jsonRes(200, {{}});
        }});

        // 1. Nháp hỏng trong localStorage vẫn mở màn bình thường
        h.storageMap.set('novelapp_new_book_draft', '{{not-json');
        await h.ctx.renderNewBookScreen(h.appRoot);
        await h.tick();
        const openedWithCorrupt = Boolean(h.appRoot.querySelector('#wz-name'));

        const bySub = (root, sub) => root.querySelectorAll('button').filter(b => b.textContent.includes(sub));
        // 2. Bấm Tiếp khi tên trống -> báo wz_name_need; bấm thanh tóm tắt vẫn sang bước 4 được, bấm Tạo sách quay về bước 1 báo lỗi
        bySub(h.appRoot, 'Tiếp:')[0].click();
        await h.tick();
        const emptyNameWarn = h.appRoot.textContent.includes('Ghi tên sách trước đã.');
        const sumStep4Btn = h.appRoot.querySelectorAll('.stops button')[3];
        sumStep4Btn.click();
        await h.tick();
        const jumpedToReviewWithEmptyName = Boolean(h.appRoot.querySelector('dl.kv'));
        bySub(h.appRoot, 'Tạo sách')[0].click();
        await h.tick();
        const bouncedToStep1WithError = Boolean(h.appRoot.querySelector('#wz-name')) && h.appRoot.textContent.includes('Ghi tên sách trước đã.');

        // 3. Nhập trùng tên (khác hoa thường) -> báo wz_dup nhưng không chặn, dòng Việc tiếp theo đổi ngay sang name_dup
        const nameInp = h.appRoot.querySelector('#wz-name');
        nameInp.value = '  bến đò mùa lũ  ';
        nameInp.dispatch('input');
        await h.tick();
        const dupWarn = h.appRoot.textContent.includes('Tủ sách đã có');
        const dupNextRule = (h.appRoot.querySelector('.next') || {{ dataset: {{}} }}).dataset.ruleId;

        // Đổi sang tên mới, sang bước 2 kiểm Không lịch khóa ngày mở đầu + lỗi VN cổ đại
        nameInp.value = 'Sông Hồng chiều';
        nameInp.dispatch('input');
        bySub(h.appRoot, 'Tiếp:')[0].click();
        await h.tick();
        const dayLockedWhenNone = h.appRoot.querySelector('#wz-day').disabled === true;
        const pickAnswer = (id) => {{
          const input = h.appRoot.querySelector('#wz-' + id);
          input.checked = true;
          input.dispatch('change');
        }};
        pickAnswer('temporal_era-early_modern_transitional');
        pickAnswer('cultural_sphere-vn_indigenous');
        await h.tick();
        const eraMismatchShown =
          h.appRoot.textContent.includes('Truyện Việt Nam không chọn được Cận đại, nên') &&
          !h.appRoot.querySelector('#wz-temporal_era-early_modern_transitional');
        // Chọn lại thời hợp lệ
        pickAnswer('temporal_era-contemporary_modern');
        await h.tick();

        // Sang bước 3: không đụng gì -> không gửi config_json
        bySub(h.appRoot, 'Tiếp:')[0].click();
        await h.tick();
        // Bấm mật độ đúng mặc định (Cân bằng) -> vẫn coi như chưa đặt riêng
        pickAnswer('density-balanced');
        await h.tick();

        // Sang bước 4 và gửi lần 1 (bị máy chủ báo lỗi ở fixed_facts -> nút Sửa ở bước 2)
        bySub(h.appRoot, 'Tiếp:')[0].click();
        await h.tick();
        bySub(h.appRoot, 'Tạo sách')[0].click();
        await h.tick(6);
        const serverErrShown = h.appRoot.textContent.includes('Chưa tạo được sách.');
        const jumpStep2Btn = bySub(h.appRoot, 'Sửa ở bước 2').length === 1;

        // Thử lại không đổi nội dung -> cùng request_key, thành công -> xóa nháp và replaceState sang #/presets/ready
        bySub(h.appRoot, 'Tạo sách')[0].click();
        await h.tick(6);
        const sameKey = posts[0].request_key === posts[1].request_key;
        const draftCleared = !h.storageMap.has('novelapp_new_book_draft');
        const noConfigSent = !Object.prototype.hasOwnProperty.call(posts[1], 'config_json');

        // 4. Mở lại khi có nháp hợp lệ -> chưa hiện ô nhập cho tới khi chọn
        h.storageMap.set('novelapp_new_book_draft', JSON.stringify({{
          step: 3,
          saved_at: new Date().toISOString(),
          request_key: 'rk-draft-1',
          visited: {{ 1: true, 2: true, 3: true, 4: false }},
          title: 'Bản nháp cũ',
          description: '',
          cultural_sphere: '',
          temporal_era: '',
          world_rule_mode: '',
          narrative_pov: 'third_limited',
          calendar_kind: 'none',
          calendar_start_date_vi: '',
          fixed_facts_text: '',
          chapter_length_raw: '',
          chapter_length_touched: false,
          plot_density_value: null,
          style_note: '',
          style_note_touched: false,
        }}));
        await h.ctx.renderNewBookScreen(h.appRoot);
        await h.tick();
        const hidesFieldsBeforePick = !h.appRoot.querySelector('#wz-len') && h.appRoot.textContent.includes('Bạn đang tạo dở một sách');
        h.findButtonsByText(h.appRoot, 'Làm tiếp bản nháp')[0].click();
        await h.tick();
        const showsStep3AfterResume = Boolean(h.appRoot.querySelector('#wz-len'));

        console.log(JSON.stringify({{
          openedWithCorrupt,
          emptyNameWarn,
          jumpedToReviewWithEmptyName,
          bouncedToStep1WithError,
          dupWarn,
          dupNextRule,
          dayLockedWhenNone,
          eraMismatchShown,
          serverErrShown,
          jumpStep2Btn,
          sameKey,
          draftCleared,
          noConfigSent,
          replacedHash,
          hidesFieldsBeforePick,
          showsStep3AfterResume,
        }}));
        """
    )
    assert res["openedWithCorrupt"] is True
    assert res["emptyNameWarn"] is True
    assert res["jumpedToReviewWithEmptyName"] is True
    assert res["bouncedToStep1WithError"] is True
    assert res["dupWarn"] is True
    assert res["dupNextRule"] == "name_dup"
    assert res["dayLockedWhenNone"] is True
    assert res["eraMismatchShown"] is True
    assert res["serverErrShown"] is True
    assert res["jumpStep2Btn"] is True
    assert res["sameKey"] is True
    assert res["draftCleared"] is True
    assert res["noConfigSent"] is True
    assert res["replacedHash"] == "#/presets/ready"
    assert res["hidesFieldsBeforePick"] is True
    assert res["showsStep3AfterResume"] is True


def test_ui_start_auto_redirect_skip_and_ai_states() -> None:
    """5.4: Tự chuyển #/shelf -> #/start khi trống, không chuyển khi lỗi, Bỏ qua ghi sessionStorage, đủ 4 tình huống bước 1, và bước đang làm (GĐ8c 8c.3: bước ấy giữ nút chính, không còn thanh Việc tiếp theo)."""
    res = _run_ui_case(
        f"""
        const h = createHarness({{ files: {json.dumps(_COMMON_FILES)} }});
        const nowStep = (h) => h.appRoot.querySelectorAll('.steps3 li').find((li) => li.getAttribute('aria-current') === 'step').querySelector('h2').textContent;
        let replacedHash = null;
        h.win.history = {{
          replaceState(_s, _t, url) {{ replacedHash = url; }},
        }};
        h.ctx._renderMatchedRoute = async () => {{}};

        // 1. Tủ trống và thùng rác trống -> thay địa chỉ sang #/start
        h.setFetch(async (url) => {{
          if (url === '/api/shelf') return h.jsonRes(200, {{ books: [], trashed_books: [] }});
          return h.jsonRes(200, {{}});
        }});
        await h.ctx.renderShelfScreen(h.appRoot, {{ trash: false }});
        await h.tick();
        const redirectedToStart = replacedHash === '#/start';

        // 2. Màn Bắt đầu khi chưa có AI -> no_ai; bấm Bỏ qua -> ghi sessionStorage
        h.setFetch(async (url) => {{
          if (url === '/api/providers') return h.jsonRes(200, {{ configured: false }});
          if (url === '/api/shelf') return h.jsonRes(200, {{ books: [], trashed_books: [] }});
          return h.jsonRes(200, {{}});
        }});
        await h.ctx.renderStartScreen(h.appRoot);
        await h.tick();
        const stepNoAi = nowStep(h);
        h.findButtonsByText(h.appRoot, 'Bỏ qua, vào tủ sách')[0].click();
        await h.tick();
        const skippedFlag = h.sessionMap.get('novelapp_start_skipped');

        // 3. Đã có nhà cung cấp nhưng thiếu khóa -> nút mở Cài đặt
        h.setFetch(async (url) => {{
          if (url === '/api/providers') return h.jsonRes(200, {{
            configured: true, name: 'Gemini', chat_model: 'gemini-2.5-flash', api_key_hint: '',
            providers: [{{ name: 'Gemini', base_url: 'https://x', api_key_hint: '' }}],
            models: [{{ name: 'gemini-2.5-flash', provider: 'Gemini', max_output_tokens: 8192, used_by: [] }}],
          }});
          if (url === '/api/shelf') return h.jsonRes(200, {{ books: [], trashed_books: [] }});
          return h.jsonRes(200, {{}});
        }});
        await h.ctx.renderStartScreen(h.appRoot);
        await h.tick();
        const missingKeyGoesSettings = h.findButtonsByText(h.appRoot, 'Mở Cài đặt').length === 1;

        // 4. Có khóa từ trước -> st_ai_saved
        h.setFetch(async (url) => {{
          if (url === '/api/providers') return h.jsonRes(200, {{
            configured: true, name: 'Gemini', chat_model: 'gemini-2.5-flash', api_key_hint: '****abcd',
            providers: [{{ name: 'Gemini', base_url: 'https://x', api_key_hint: '****abcd' }}],
            models: [{{ name: 'gemini-2.5-flash', provider: 'Gemini', max_output_tokens: 8192, used_by: [] }}],
          }});
          if (url === '/api/shelf') return h.jsonRes(200, {{ books: [], trashed_books: [] }});
          return h.jsonRes(200, {{}});
        }});
        await h.ctx.renderStartScreen(h.appRoot);
        await h.tick();
        const hasSavedText = h.appRoot.textContent.includes('Đã lưu kết nối Gemini, model gemini-2.5-flash.');
        const stepNoBook = nowStep(h);

        // 5. Đã có sách nhưng chưa có AI -> vẫn dẫn tới bước 3
        h.setFetch(async (url) => {{
          if (url === '/api/providers') return h.jsonRes(200, {{ configured: false }});
          if (url === '/api/shelf') return h.jsonRes(200, {{ books: [{{ id: 12, title: 'Cuốn Đầu' }}], trashed_books: [] }});
          return h.jsonRes(200, {{}});
        }});
        await h.ctx.renderStartScreen(h.appRoot);
        await h.tick();
        const stepHasBook = nowStep(h);

        console.log(JSON.stringify({{
          redirectedToStart,
          stepNoAi,
          skippedFlag,
          missingKeyGoesSettings,
          hasSavedText,
          stepNoBook,
          stepHasBook,
        }}));
        """
    )
    assert res["redirectedToStart"] is True
    assert res["stepNoAi"] == "Kết nối AI"
    assert res["skippedFlag"] == "1"
    assert res["missingKeyGoesSettings"] is True
    assert res["hasSavedText"] is True
    assert res["stepNoBook"] == "Tạo cuốn sách đầu tiên"
    assert res["stepHasBook"] == "Chuẩn bị chương 1"


def test_ui_review1_draft_resume_resets_request_key_on_edit() -> None:
    """10.1.1: Mở lại bản nháp (cả hai nút Làm tiếp), không đổi giữ khóa cũ, sửa thì sinh khóa mới."""
    res = _run_ui_case(
        f"""
        const h = createHarness({{ files: {json.dumps(_COMMON_FILES)} }});
        h.win.history = {{ replaceState() {{}} }};
        h.ctx._renderMatchedRoute = async () => {{}};

        const makeDraft = (key) => JSON.stringify({{
          step: 4,
          saved_at: new Date().toISOString(),
          request_key: key,
          visited: {{ 1: true, 2: true, 3: true, 4: true }},
          title: 'Mat phan hoi',
          description: 'Cu',
          cultural_sphere: '',
          temporal_era: '',
          world_rule_mode: '',
          narrative_pov: 'third_limited',
          calendar_kind: 'none',
          calendar_start_date_vi: '',
          fixed_facts_text: '',
          chapter_length_raw: '',
          chapter_length_touched: false,
          plot_density_value: null,
          style_note: '',
          style_note_touched: false,
        }});

        const posts = [];
        h.setFetch(async (url, opts = {{}}) => {{
          if (url === '/api/shelf') return h.jsonRes(200, {{ books: [], trashed_books: [] }});
          if (url === '/api/presets') return h.jsonRes(200, {{ effective_preset: {{ chapter_length_words: 3000, plot_density: 'balanced', style_note: '' }}, config_json: {{}} }});
          if (url === '/api/books' && opts.method === 'POST') {{
            const body = JSON.parse(opts.body);
            posts.push(body);
            return h.jsonRes(201, {{ id: posts.length, title: body.title }});
          }}
          return h.jsonRes(200, {{}});
        }});

        const bySub = (root, sub) => root.querySelectorAll('button').filter(b => b.textContent.includes(sub));

        // Nhánh A: mở bằng nút trong thẻ, không đổi gì -> giữ nguyên request_key của bản nháp
        h.storageMap.set('novelapp_new_book_draft', makeDraft('rk-old-card'));
        await h.ctx.renderNewBookScreen(h.appRoot);
        await h.tick();
        const cardBtn = bySub(h.appRoot.querySelector('.wz-draft'), 'Làm tiếp bản nháp')[0];
        cardBtn.click();
        await h.tick();
        bySub(h.appRoot, 'Tạo sách')[0].click();
        await h.tick(6);

        // Nhánh B: mở bằng nút trong dòng Việc tiếp theo, sửa tên -> sinh request_key mới
        h.storageMap.set('novelapp_new_book_draft', makeDraft('rk-old-next'));
        await h.ctx.renderNewBookScreen(h.appRoot);
        await h.tick();
        const nextBtn = bySub(h.appRoot.querySelector('.next'), 'Làm tiếp bản nháp')[0];
        nextBtn.click();
        await h.tick();
        h.appRoot.querySelectorAll('.stops button')[0].click();
        await h.tick();
        const nameInp = h.appRoot.querySelector('#wz-name');
        nameInp.value = 'Ten moi';
        nameInp.dispatch('input');
        h.appRoot.querySelectorAll('.stops button')[3].click();
        await h.tick();
        bySub(h.appRoot, 'Tạo sách')[0].click();
        await h.tick(6);

        // Nhánh C: mở bằng nút trong thẻ, sửa văn hóa -> sinh request_key mới
        h.storageMap.set('novelapp_new_book_draft', makeDraft('rk-old-cul'));
        await h.ctx.renderNewBookScreen(h.appRoot);
        await h.tick();
        bySub(h.appRoot.querySelector('.wz-draft'), 'Làm tiếp bản nháp')[0].click();
        await h.tick();
        h.appRoot.querySelectorAll('.stops button')[1].click();
        await h.tick();
        const vnInput = h.appRoot.querySelector('#wz-cultural_sphere-vn_indigenous');
        vnInput.checked = true;
        vnInput.dispatch('change');
        h.appRoot.querySelectorAll('.stops button')[3].click();
        await h.tick();
        bySub(h.appRoot, 'Tạo sách')[0].click();
        await h.tick(6);

        // Nhánh D: nháp của bản app trước còn hai lựa chọn đã bỏ, thêm điều đặc biệt rồi tạo sách
        const oldDraft = JSON.parse(makeDraft('rk-old-values'));
        oldDraft.cultural_sphere = 'east_asian_sinosphere';
        oldDraft.temporal_era = 'gia_tri_da_bo';
        oldDraft.world_rule_mode = 'gia_tri_da_bo';
        h.storageMap.set('novelapp_new_book_draft', JSON.stringify(oldDraft));
        await h.ctx.renderNewBookScreen(h.appRoot);
        await h.tick();
        bySub(h.appRoot.querySelector('.wz-draft'), 'Làm tiếp bản nháp')[0].click();
        await h.tick();
        h.appRoot.querySelectorAll('.stops button')[1].click();
        await h.tick();
        // Chọn "Không có" thì dòng xem lại không ghi chữ ấy đứng một mình
        const noneInput = h.appRoot.querySelector('#wz-story_elements-none');
        noneInput.checked = true;
        noneInput.dispatch('change');
        h.appRoot.querySelectorAll('.stops button')[3].click();
        await h.tick();
        const reviewNone = h.appRoot.textContent;
        h.appRoot.querySelectorAll('.stops button')[1].click();
        await h.tick();
        const systemInput = h.appRoot.querySelector('#wz-story_elements-system');
        systemInput.checked = true;
        systemInput.dispatch('change');
        h.appRoot.querySelectorAll('.stops button')[3].click();
        await h.tick();
        bySub(h.appRoot, 'Tạo sách')[0].click();
        await h.tick(6);

        console.log(JSON.stringify({{
          onlyElementsCounts: h.ctx._nbHasWorldChanges({{ story_elements: ['system'], narrative_pov: 'third_limited', calendar_kind: 'none' }}),
          reviewHasNone: reviewNone.includes('Không có'),
          reviewHasCulture: reviewNone.includes('Trung Hoa · Ngôi thứ ba'),
          oldValuesProfile: posts[3] && posts[3].setting_profile,
          keyUnchanged: posts[0] && posts[0].request_key,
          keyAfterTitleEdit: posts[1] && posts[1].request_key,
          titleAfterEdit: posts[1] && posts[1].title,
          keyAfterCulEdit: posts[2] && posts[2].request_key,
        }}));
        """
    )
    assert res["keyUnchanged"] == "rk-old-card"
    assert res["keyAfterTitleEdit"] != "rk-old-next"
    assert res["titleAfterEdit"] == "Ten moi"
    assert res["keyAfterCulEdit"] != "rk-old-cul"
    assert res["onlyElementsCounts"] is True
    assert res["reviewHasNone"] is False and res["reviewHasCulture"] is True
    old_values = res["oldValuesProfile"]
    assert old_values["cultural_sphere"] == "east_asian_sinosphere"
    assert old_values["temporal_era"] is None and old_values["world_rule_mode"] is None
    assert old_values["story_elements"] == ["system"]


def test_ui_review1_next_bar_spacing_and_lowercase_wait() -> None:
    """10.1.2 & 10.2: So nguyên câu Việc tiếp theo (kể cả khoảng trắng quanh {title}) và chữ đầu {wait} viết thường."""
    res = _run_ui_case(
        f"""
        const h = createHarness({{ files: {json.dumps(_COMMON_FILES)} }});
        const makeBook = (waiting) => ({{
          id: 1,
          title: 'Gió',
          description: '',
          created_at: '2026-12-23T08:00:00Z',
          last_edited_at: '2026-12-23T08:00:00Z',
          written_chapter_count: 1,
          planned_total_chapters: 5,
          current_act_number: null,
          current_act_title: null,
          next_chapter_id: 2,
          next_chapter_number: 2,
          previous_resave_chapter: null,
          waiting_item: waiting,
        }});
        let curBooks = [];
        h.setFetch(async (url) => {{
          if (url === '/api/shelf') return h.jsonRes(200, {{ books: curBooks, trashed_books: [] }});
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          return h.jsonRes(200, {{}});
        }});

        curBooks = [makeBook({{ kind: 'outline_waiting', chapter_id: 9, chapter_number: 9, count: null }})];
        await h.ctx.renderShelfScreen(h.appRoot, {{ trash: false }});
        await h.tick();
        const waitText = h.appRoot.querySelector('.next-text').textContent;

        curBooks = [makeBook({{ kind: 'run_running', chapter_id: 3, chapter_number: 3, count: null }})];
        await h.ctx.renderShelfScreen(h.appRoot, {{ trash: false }});
        await h.tick();
        const runText = h.appRoot.querySelector('.next-text').textContent;

        curBooks = [makeBook(null)];
        await h.ctx.renderShelfScreen(h.appRoot, {{ trash: false }});
        await h.tick();
        const recentText = h.appRoot.querySelector('.next-text').textContent;

        console.log(JSON.stringify({{ waitText, runText, recentText }}));
        """
    )
    assert res["waitText"] == "Bạn đang viết dở Gió: dàn ý chương 9 chờ bạn duyệt."
    assert res["runText"] == "Lượt viết chương 3 của Gió đang chạy. Trong lúc chờ, bạn vẫn mở được sách khác."
    assert res["recentText"] == "Lần trước bạn sửa Gió. Viết tiếp chương 2 khi bạn sẵn sàng."


def test_ui_review1_new_book_preserves_input_nodes_effective_preset_and_draft_guard() -> None:
    """10.1.3, 10.1.8, 10.2: Giữ node khi API về muộn / refreshShelfBooks / đổi select bước 2; đọc effective_preset; đổi nội dung sau lỗi tạo khóa mới; không xóa nháp mang khóa khác."""
    res = _run_ui_case(
        f"""
        const h = createHarness({{ files: {json.dumps(_COMMON_FILES)} }});
        h.win.history = {{ replaceState() {{}} }};
        h.ctx._renderMatchedRoute = async () => {{}};

        let resolveInitShelf, resolveInitPreset;
        let initDone = false;
        let failPost = true;
        const posts = [];
        h.setFetch(async (url, opts = {{}}) => {{
          if (url === '/api/shelf') {{
            if (!initDone) {{
              return new Promise(r => {{ resolveInitShelf = () => r(h.jsonRes(200, {{ books: [{{ id: 1, title: 'Sách trùng', written_chapter_count: 2 }}], trashed_books: [] }})); }});
            }}
            return h.jsonRes(200, {{ books: [], trashed_books: [] }});
          }}
          if (url === '/api/presets') {{
            if (!initDone) {{
              return new Promise(r => {{ resolveInitPreset = () => r(h.jsonRes(200, {{ effective_preset: {{ chapter_length_words: 4500, plot_density: 'driven', style_note: 'Gọn' }}, config_json: {{}} }})); }});
            }}
            return h.jsonRes(200, {{ effective_preset: {{ chapter_length_words: 4500, plot_density: 'driven', style_note: 'Gọn' }}, config_json: {{}} }});
          }}
          if (url === '/api/books' && opts.method === 'POST') {{
            const body = JSON.parse(opts.body);
            posts.push(body);
            if (failPost) {{
              failPost = false;
              return h.jsonRes(500, {{ code: 'er_unknown', detail: 'Lỗi tạm' }});
            }}
            // Mô phỏng thẻ khác đã ghi đè bản nháp với request_key mới ngay trước khi tạo xong
            h.storageMap.set('novelapp_new_book_draft', JSON.stringify({{ step: 1, request_key: 'rk-other-tab', title: 'Nháp thẻ khác' }}));
            return h.jsonRes(201, {{ id: 77, title: body.title }});
          }}
          return h.jsonRes(200, {{}});
        }});

        const bySub = (root, sub) => root.querySelectorAll('button').filter(b => b.textContent.includes(sub));

        // (a) Gõ vào #wz-name trước khi /api/shelf và /api/presets trả về -> không mất node, vẫn báo trùng
        const initPromise = h.ctx.renderNewBookScreen(h.appRoot);
        const origNameInp = h.appRoot.querySelector('#wz-name');
        origNameInp.value = 'Sách trùng';
        origNameInp.dispatch('input');
        initDone = true;
        resolveInitShelf();
        resolveInitPreset();
        await initPromise;
        await h.tick();
        const sameNameNodeAfterInit = h.appRoot.querySelector('#wz-name') === origNameInp;
        const dupShownAfterInit = h.appRoot.textContent.includes('Tủ sách đã có "Sách trùng"');

        // (c) Sang bước 2, đổi Văn hóa, Thời đại, Lịch -> giữ nguyên node <select>
        bySub(h.appRoot, 'Tiếp:')[0].click();
        await h.tick();
        const origCul = h.appRoot.querySelector('#wz-cultural_sphere-vn_indigenous');
        const origEra = h.appRoot.querySelector('#wz-temporal_era');
        const origCal = h.appRoot.querySelector('#wz-cal');
        const cd = h.appRoot.querySelector('#wz-temporal_era-early_modern_transitional');
        cd.checked = true;
        cd.dispatch('change');
        origCul.checked = true;
        origCul.dispatch('change');
        const eraErrShown = h.appRoot.textContent.includes('Truyện Việt Nam không chọn được Cận đại, nên');
        const nay = h.appRoot.querySelector('#wz-temporal_era-contemporary_modern');
        nay.checked = true;
        nay.dispatch('change');
        origCal.value = 'solar';
        origCal.dispatch('change');
        const dayEnabledForSolar = h.appRoot.querySelector('#wz-day').disabled === false;
        origCal.value = 'none';
        origCal.dispatch('change');
        const dayDisabledForNone = h.appRoot.querySelector('#wz-day').disabled === true;
        const sameSelectNodes =
          h.appRoot.querySelector('#wz-cultural_sphere-vn_indigenous') === origCul &&
          h.appRoot.querySelector('#wz-temporal_era') === origEra &&
          h.appRoot.querySelector('#wz-cal') === origCal;

        // (10.1.8) Sang bước 3 -> đọc đúng effective_preset (4.500 từ, dồn dập, có văn phong riêng)
        bySub(h.appRoot, 'Tiếp:')[0].click();
        await h.tick();
        const step3Text = h.appRoot.textContent;
        const hasEffectivePreset =
          step3Text.includes('4.500 từ') &&
          step3Text.includes('dồn dập') &&
          step3Text.includes('có văn phong riêng');

        // Tạo lần 1 lỗi -> quay về bước 1 sửa tên (kích hoạt refreshShelfBooks) -> giữ nguyên node #wz-name & sinh khóa mới khi gửi lại
        bySub(h.appRoot, 'Tiếp:')[0].click();
        await h.tick();
        bySub(h.appRoot, 'Tạo sách')[0].click();
        await h.tick(6);
        h.appRoot.querySelectorAll('.stops button')[0].click();
        await h.tick();
        const inpAfterErr = h.appRoot.querySelector('#wz-name');
        inpAfterErr.value = 'Sách đã đổi tên';
        inpAfterErr.dispatch('input');
        await h.tick(4);
        const sameNodeAfterRefresh = h.appRoot.querySelector('#wz-name') === inpAfterErr;
        h.appRoot.querySelectorAll('.stops button')[3].click();
        await h.tick();
        bySub(h.appRoot, 'Tạo sách')[0].click();
        await h.tick(6);

        const changedKeyAfterEdit = Boolean(posts[0] && posts[1] && posts[0].request_key !== posts[1].request_key);
        const otherTabDraftRaw = h.storageMap.get('novelapp_new_book_draft') || '';

        console.log(JSON.stringify({{
          sameNameNodeAfterInit,
          dupShownAfterInit,
          eraErrShown,
          dayEnabledForSolar,
          dayDisabledForNone,
          sameSelectNodes,
          hasEffectivePreset,
          sameNodeAfterRefresh,
          changedKeyAfterEdit,
          keptOtherTabDraft: otherTabDraftRaw.includes('rk-other-tab'),
        }}));
        """
    )
    assert res["sameNameNodeAfterInit"] is True
    assert res["dupShownAfterInit"] is True
    assert res["eraErrShown"] is True
    assert res["dayEnabledForSolar"] is True
    assert res["dayDisabledForNone"] is True
    assert res["sameSelectNodes"] is True
    assert res["hasEffectivePreset"] is True
    assert res["sameNodeAfterRefresh"] is True
    assert res["changedKeyAfterEdit"] is True
    assert res["keptOtherTabDraft"] is True


def test_ui_review1_own_head_css_trash_guard_and_prev_resave() -> None:
    """10.1.4, 10.1.5, 10.1.8, 10.2: isOwnHead cho 4 route; CSS .shelf-tbl; tủ trống còn thùng rác không tự sang Bắt đầu; truyền previous_resave_chapter."""
    app_css = (Path(__file__).resolve().parent.parent / "web" / "css" / "app.css").read_text(encoding="utf-8")
    assert ".shelf-tbl th:first-child" in app_css and "min-width: 180px" in app_css

    res = _run_ui_case(
        f"""
        const h = createHarness({{ files: {json.dumps(_COMMON_FILES)} }});
        let pageHeader = h.doc.getElementById('page-header');
        if (!pageHeader) {{
          pageHeader = new h.El('header');
          pageHeader.id = 'page-header';
          h.doc.body.appendChild(pageHeader);
        }}
        if (!h.doc.getElementById('page-title')) {{
          const pt = new h.El('h1');
          pt.id = 'page-title';
          pageHeader.appendChild(pt);
        }}
        if (!h.doc.getElementById('btn-back')) {{
          const bb = new h.El('button');
          bb.id = 'btn-back';
          pageHeader.appendChild(bb);
        }}
        const hiddenMap = {{}};
        for (const route of ['#/shelf', '#/shelf/trash', '#/books/new', '#/start']) {{
          h.win.location.hash = route;
          pageHeader.classList.remove('hidden');
          h.ctx.updateTopbar({{ visible: true, title: 'T', backHash: '#/shelf' }});
          hiddenMap[route] = pageHeader.classList.contains('hidden');
        }}

        // Tủ sách trống nhưng thùng rác còn 1 cuốn -> không chuyển sang #/start
        let replacedHash = null;
        h.win.history = {{ replaceState(_s, _t, url) {{ replacedHash = url; }} }};
        h.setFetch(async (url) => {{
          if (url === '/api/shelf') return h.jsonRes(200, {{ books: [], trashed_books: [{{ id: 9, title: 'Trong rác', written_chapter_count: 1, updated_at: '2026-12-23T08:00:00Z' }}] }});
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          return h.jsonRes(200, {{}});
        }});
        h.win.location.hash = '#/shelf';
        await h.ctx.renderShelfScreen(h.appRoot, {{ trash: false }});
        await h.tick();
        const stayedOnShelfWithTrash = replacedHash === null && h.appRoot.textContent.includes('Tủ sách chưa có cuốn nào');

        // Bấm Viết chương ở thẻ sách -> truyền đúng previous_resave_chapter
        let receivedDlgArgs = null;
        h.ctx._openStartWritingRunDialog = (args) => {{ receivedDlgArgs = args; }};
        const prevObj = {{ id: 5, number: 5, title: 'C5', needs_resave: true, ledger_undone_pending: false }};
        h.setFetch(async (url) => {{
          if (url === '/api/shelf') return h.jsonRes(200, {{
            books: [{{
              id: 21, title: 'Thử resave', description: '', created_at: '2026-12-23T08:00:00Z', last_edited_at: '2026-12-23T08:00:00Z',
              written_chapter_count: 5, planned_total_chapters: 10, current_act_number: null, current_act_title: null,
              next_chapter_id: 6, next_chapter_number: 6, previous_resave_chapter: prevObj, waiting_item: null,
            }}],
            trashed_books: [],
          }});
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          return h.jsonRes(200, {{}});
        }});
        await h.ctx.renderShelfScreen(h.appRoot, {{ trash: false }});
        await h.tick();
        const mountainLabels = h.appRoot.querySelectorAll('.bk-mountain').map(b => b.getAttribute('aria-label'));
        const cardWriteBtn = h.appRoot.querySelectorAll('.bk .btn').find(b => b.textContent.includes('Viết chương 6'));
        cardWriteBtn.click();
        await h.tick();

        console.log(JSON.stringify({{
          hiddenMap,
          stayedOnShelfWithTrash,
          mountainLabels,
          receivedPrev: receivedDlgArgs && receivedDlgArgs.prevResaveChapter,
        }}));
        """
    )
    assert res["hiddenMap"] == {
        "#/shelf": True,
        "#/shelf/trash": True,
        "#/books/new": True,
        "#/start": True,
    }
    assert res["stayedOnShelfWithTrash"] is True
    assert res["mountainLabels"] == ["Mở sách Thử resave"]
    assert res["receivedPrev"] == {"id": 5, "number": 5, "title": "C5", "needs_resave": True, "ledger_undone_pending": False}


def test_ui_review1_dialogs_block_close_while_busy() -> None:
    """10.1.6: Đang gửi thì không đóng được cả 3 hộp (Sửa tên và giới thiệu, Xóa hẳn…, Dọn thùng rác…) qua _uiRequestCloseDialog."""
    res = _run_ui_case(
        f"""
        const h = createHarness({{ files: {json.dumps(_COMMON_FILES)} }});
        let releasePatch, releasePurge;
        h.setFetch(async (url, opts = {{}}) => {{
          if (url === '/api/shelf') return h.jsonRes(200, {{
            books: [{{ id: 1, title: 'S1', description: '', created_at: '2026-12-23T08:00:00Z', last_edited_at: '2026-12-23T08:00:00Z', written_chapter_count: 1, planned_total_chapters: 1, next_chapter_number: 2, waiting_item: null }}],
            trashed_books: [
              {{ id: 2, title: 'R1', written_chapter_count: 1, updated_at: '2026-12-23T08:00:00Z' }},
              {{ id: 3, title: 'R2', written_chapter_count: 0, updated_at: '2026-12-23T08:00:00Z' }},
            ],
          }});
          if (url.startsWith('/api/writing_runs')) return h.jsonRes(200, []);
          if (url === '/api/books/1' && opts.method === 'PATCH') {{
            return new Promise(r => {{ releasePatch = () => r(h.jsonRes(200, {{ id: 1, title: 'S1 mới' }})); }});
          }}
          if (url.endsWith('/purge') && opts.method === 'POST') {{
            return new Promise(r => {{ releasePurge = () => r(h.jsonRes(204, null)); }});
          }}
          return h.jsonRes(200, {{}});
        }});
        const bySub = (root, sub) => root.querySelectorAll('button').filter(b => b.textContent.includes(sub));

        // 1. Hộp Sửa tên và giới thiệu
        await h.ctx.renderShelfScreen(h.appRoot, {{ trash: false }});
        await h.tick();
        h.appRoot.querySelectorAll('button').find(b => b.getAttribute('aria-label') === 'Việc với sách S1').click();
        await h.tick();
        bySub(h.doc.getElementById('ui-menu'), 'Sửa tên và giới thiệu')[0].click();
        await h.tick();
        h.findButtonsByText(h.dialog, 'Lưu')[0].click();
        await h.tick();
        h.ctx._uiRequestCloseDialog();
        const editStayedOpen = !h.dialog.hidden;
        releasePatch();
        await h.tick(4);
        const editClosedAfterDone = h.dialog.hidden;

        // 2. Hộp Xóa hẳn một cuốn
        await h.ctx.renderShelfScreen(h.appRoot, {{ trash: true }});
        await h.tick();
        bySub(h.appRoot, 'Xóa hẳn…')[0].click();
        await h.tick();
        bySub(h.dialog, 'Xóa hẳn sách')[0].click();
        await h.tick();
        h.ctx._uiRequestCloseDialog();
        const purgeOneStayedOpen = !h.dialog.hidden;
        releasePurge();
        await h.tick(4);
        const purgeOneClosedAfterDone = h.dialog.hidden;

        // 3. Hộp Dọn thùng rác
        await h.ctx.renderShelfScreen(h.appRoot, {{ trash: true }});
        await h.tick();
        bySub(h.appRoot, 'Dọn thùng rác')[0].click();
        await h.tick();
        bySub(h.dialog, 'Xóa hẳn 2 sách')[0].click();
        await h.tick();
        h.ctx._uiRequestCloseDialog();
        const purgeAllStayedOpen = !h.dialog.hidden;
        releasePurge();
        await h.tick(2);
        releasePurge();
        await h.tick(4);
        const purgeAllClosedAfterDone = h.dialog.hidden;

        console.log(JSON.stringify({{
          editStayedOpen, editClosedAfterDone,
          purgeOneStayedOpen, purgeOneClosedAfterDone,
          purgeAllStayedOpen, purgeAllClosedAfterDone,
        }}));
        """
    )
    assert res == {
        "editStayedOpen": True,
        "editClosedAfterDone": True,
        "purgeOneStayedOpen": True,
        "purgeOneClosedAfterDone": True,
        "purgeAllStayedOpen": True,
        "purgeAllClosedAfterDone": True,
    }


def test_ui_review1_start_load_error_and_ai_check_rules() -> None:
    """10.1.7 & 10.2: Lỗi tải đầu ở Bắt đầu hiện er_load_failed; reload lỗi giữ dữ liệu cũ; thử OK -> tới bước tạo sách + st_ai_done; thử lỗi -> ở lại bước Kết nối AI + st_ai_failed."""
    res = _run_ui_case(
        f"""
        const h = createHarness({{ files: {json.dumps(_COMMON_FILES)} }});

        const nowStep = (h) => h.appRoot.querySelectorAll('.steps3 li').find((li) => li.getAttribute('aria-current') === 'step').querySelector('h2').textContent;
        // 1. Lỗi tải /api/shelf lần đầu -> er_load_failed, không vẽ .steps3
        h.setFetch(async (url) => {{
          if (url === '/api/providers') return h.jsonRes(200, {{ configured: false }});
          if (url === '/api/shelf') return h.jsonRes(500, {{ code: 'er_unknown', detail: 'Lỗi kho' }});
          return h.jsonRes(200, {{}});
        }});
        await h.ctx.renderStartScreen(h.appRoot);
        await h.tick();
        const shelfErrShown = h.appRoot.textContent.includes('Chưa tải được trang bắt đầu') && !h.appRoot.querySelector('.steps3');

        // 2. Lỗi tải /api/providers lần đầu -> er_load_failed, không vẽ .steps3
        h.setFetch(async (url) => {{
          if (url === '/api/providers') return h.jsonRes(500, {{ code: 'er_unknown', detail: 'Lỗi cấu hình' }});
          if (url === '/api/shelf') return h.jsonRes(200, {{ books: [], trashed_books: [] }});
          return h.jsonRes(200, {{}});
        }});
        await h.ctx.renderStartScreen(h.appRoot);
        await h.tick();
        const provErrShown = h.appRoot.textContent.includes('Chưa tải được trang bắt đầu') && !h.appRoot.querySelector('.steps3');

        // 3. Thử kết nối AI lỗi -> ở lại bước 1 + st_ai_failed; đồng thời reload /api/shelf lỗi thì giữ dữ liệu cũ (1 cuốn sách? test riêng nhánh không sách)
        let savedCb = null;
        h.ctx.openQuickAiDialog = (opts) => {{ savedCb = opts.onSaved; }};
        let failShelfOnReload = false;
        h.setFetch(async (url) => {{
          if (url === '/api/providers') return h.jsonRes(200, {{ configured: false }});
          if (url === '/api/shelf') {{
            if (failShelfOnReload) return h.jsonRes(500, {{ code: 'er_unknown', detail: 'Lỗi' }});
            return h.jsonRes(200, {{ books: [], trashed_books: [] }});
          }}
          return h.jsonRes(200, {{}});
        }});
        await h.ctx.renderStartScreen(h.appRoot);
        await h.tick();
        h.findButtonsByText(h.appRoot, 'Kết nối')[0].click();
        await savedCb({{ saved: true, tested: true, ok: false, providerName: 'Gemini', model: 'gemini-2.5-flash', checkedAt: new Date() }});
        await h.tick();
        const failStep = nowStep(h);
        const failStepText = h.appRoot.textContent.includes('lần thử vừa rồi chưa được');

        // 4. Thử kết nối AI thành công -> tới bước 2 + st_ai_done
        await savedCb({{ saved: true, tested: true, ok: true, providerName: 'Gemini', model: 'gemini-2.5-flash', checkedAt: new Date() }});
        await h.tick();
        const okStep = nowStep(h);
        const okStepText = h.appRoot.textContent.includes('Thử kết nối được lúc');

        // 5. Có sách rồi, reload lỗi sau khi lưu AI -> vẫn giữ sách cũ (bước 3)
        h.setFetch(async (url) => {{
          if (url === '/api/providers') return h.jsonRes(200, {{ configured: false }});
          if (url === '/api/shelf') {{
            if (failShelfOnReload) return h.jsonRes(500, {{ code: 'er_unknown', detail: 'Lỗi' }});
            return h.jsonRes(200, {{ books: [{{ id: 5, title: 'Giữ nguyên' }}], trashed_books: [] }});
          }}
          return h.jsonRes(200, {{}});
        }});
        failShelfOnReload = false;
        await h.ctx.renderStartScreen(h.appRoot);
        await h.tick();
        h.findButtonsByText(h.appRoot, 'Kết nối')[0].click();
        failShelfOnReload = true;
        await savedCb({{ saved: true, tested: true, ok: true, providerName: 'Gemini', model: 'gemini-2.5-flash', checkedAt: new Date() }});
        await h.tick();
        const keptOldBookOnReloadErr = h.appRoot.textContent.includes('Giữ nguyên') && nowStep(h) === 'Chuẩn bị chương 1';

        console.log(JSON.stringify({{
          shelfErrShown,
          provErrShown,
          failStep,
          failStepText,
          okStep,
          okStepText,
          keptOldBookOnReloadErr,
        }}));
        """
    )
    assert res == {
        "shelfErrShown": True,
        "provErrShown": True,
        "failStep": "Kết nối AI",
        "failStepText": True,
        "okStep": "Tạo cuốn sách đầu tiên",
        "okStepText": True,
        "keptOldBookOnReloadErr": True,
    }


def test_ui_review2_step3_late_preset_highlights_matching_density_and_keeps_info_clean() -> None:
    """12.1: Dữ liệu /api/presets tới sau khi đã sang bước 3 -> chọn sẵn đúng ô mật độ, và mục ấy vẫn có nút 'i'."""
    res = _run_ui_case(
        f"""
        async function runCase(plotDensity) {{
          const h = createHarness({{ files: {json.dumps(_COMMON_FILES)} }});
          let resolvePreset;
          const presetPromise = new Promise((r) => {{ resolvePreset = r; }});
          h.setFetch(async (url) => {{
            if (url === '/api/shelf') return h.jsonRes(200, {{ books: [], trashed_books: [] }});
            if (url === '/api/presets') return presetPromise;
            return h.jsonRes(200, {{}});
          }});

          const initPromise = h.ctx.renderNewBookScreen(h.appRoot);
          await h.tick();
          // Chuyển sang bước 3 trước khi /api/presets trả lời
          h.appRoot.querySelectorAll('.stops button')[2].click();
          await h.tick();

          resolvePreset(h.jsonRes(200, {{
            effective_preset: {{
              chapter_length_words: 3000,
              plot_density: plotDensity,
              style_note: '',
            }},
          }}));
          await initPromise;
          await h.tick();

          const choices = h.appRoot.querySelector('.is-three').querySelectorAll('label').map((label) => ({{
            value: label.querySelector('input').value,
            label: label.querySelector('b').textContent,
            checked: Boolean(label.querySelector('input').checked),
          }}));
          return {{
            choices,
            infoBtnExists: Boolean(h.appRoot.querySelector('[data-info="tl_density"]')),
            introText: h.appRoot.textContent,
          }};
        }}

        const balanced = await runCase('balanced');
        const driven = await runCase('driven');
        console.log(JSON.stringify({{ balanced, driven }}));
        """
    )
    assert res["balanced"]["infoBtnExists"] is True
    assert res["balanced"]["choices"] == [
        {"value": "slice_of_life", "label": "Đời thường", "checked": False},
        {"value": "balanced", "label": "Cân bằng", "checked": True},
        {"value": "driven", "label": "Dồn dập", "checked": False},
    ]
    assert "mật độ cân bằng" in res["balanced"]["introText"]

    assert res["driven"]["infoBtnExists"] is True
    assert res["driven"]["choices"] == [
        {"value": "slice_of_life", "label": "Đời thường", "checked": False},
        {"value": "balanced", "label": "Cân bằng", "checked": False},
        {"value": "driven", "label": "Dồn dập", "checked": True},
    ]
    assert "mật độ dồn dập" in res["driven"]["introText"]
