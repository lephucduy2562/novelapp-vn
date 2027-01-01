"""8c.7: trang Kiểm tra mở việc kế khi xong một việc, giữ nguyên chỗ khi hỏng, số đếm lấy từ một nguồn,
sổ đã đổi gom theo người, so hai bản đi từng chỗ đổi."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.storage import create_book, create_chapter, open_database, save_chapter_content
from app.storage.finding import create_finding
from app.world import create_address_term, create_character
from tests.test_ui_writing_8b6 import _REPO_ROOT, _SAMPLE_PW, _run_node

# Hình vẽ hai đơn vị UTF-16 và chữ có dấu rời (m + dấu huyền) làm lệch vị trí nếu đếm sai
_BEFORE = "Mưa rơi.\n\nHạnh buộc dây.\n\nThành gọi.\n\nĐò rời bến.\n\nGà gáy xa.\n\nChợ tan.\n\nTrời tối."
_AFTER = "Mưa rơi.\n\nHạnh buộc lại dây.\n\nThành gọi.\n\nNước lên.\n\nĐò rời bến.\n\nChợ tan.\n\nTrời đã tối."
_TEXT = "🌧️ Mưa rơi. Anh cười, rồi anh cười.\n\nBến vắng, Hạnh ừm\u0300 một tiếng rồi chờ.\n\nĐò rời bến."

_SETUP = """
const D = __DATA__, CH = D.chapterId, out = {}, fail = {}, sent = [];
const reply = (status, body) => ({ ok: status < 400, status, json: async () => body });
const h = createHarness({
  onFetch: async (url, o = {}) => {
    const m = (o.method || 'GET').toUpperCase(), key = m + ' ' + url;
    if (m !== 'GET') sent.push([m, url, o.body ? JSON.parse(o.body) : null]);
    if (fail[key]) return reply(fail[key], { detail: 'hỏng', code: 'er_unknown' });
    const f = m === 'PUT' && D.findings.find((x) => url === `/api/findings/${x.id}`);
    if (f) { f.status = JSON.parse(o.body).status; return reply(200, f); }
    if (m === 'POST' && url.startsWith(`/api/chapters/${CH}/chapter_versions`)) return reply(200, { id: 99, ledger_notice: '' });
    const act = m === 'POST' && /^\\/api\\/proposals\\/(\\d+)\\/(accept|dismiss)$/.exec(url);
    if (act) {
      const p = D.proposals.find((x) => x.id === Number(act[1]));
      p.status = act[2] === 'accept' ? 'accepted' : 'dismissed';
      return reply(200, p);
    }
    if (key === `POST /api/chapters/${CH}/proposals/accept_batch`) {
      const ids = JSON.parse(o.body).items.map((i) => i.proposal_id);
      for (const p of D.proposals) if (ids.includes(p.id)) p.status = 'accepted';
      return reply(200, { proposals: D.proposals });
    }
    if (url === `/api/books/${D.bookId}/overview`) {
      const ch = D.overview.chapters.find((c) => c.id === CH);
      ch.open_finding_count = D.fixedCount ?? D.findings.filter((x) => x.status === 'open').length;
      ch.pending_proposal_count = D.proposals.filter((x) => x.status === 'pending').length;
      return reply(200, D.overview);
    }
    if (url === `/api/chapters/${CH}/findings`) return reply(200, D.findings);
    if (url === `/api/chapters/${CH}/proposals`) return reply(200, D.proposals);
    if (Object.hasOwn(D.responses, url)) return reply(200, D.responses[url]);
    return reply(200, []);
  },
});
const box = h.doc.createElement('div');
h.appRoot.appendChild(box);
const open = async (tab) => { await h.ctx.renderFindingsScreen(box, CH, { tab }); await h.flush(6); };
const panel = () => box.querySelectorAll('[data-panel]').find((p) => !p.hidden);
const btn = (text, root = panel()) => root.querySelectorAll('button').find((b) => b.textContent.trim() === text);
const opened = () => panel().querySelectorAll('.kt-row.is-open').map((r) => r.id);
const count = (tab) => box.querySelector(`#kt-tab-${tab} .count`)?.childNodes[0].textContent || '0';
const focus = () => h.doc.activeElement.id;
const key = async (k, more = {}, target = h.doc.body) => {
  let used = false;
  h.doc.dispatchEvent({ type: 'keydown', key: k, target, preventDefault: () => { used = true; }, ...more });
  await h.flush(2);
  return used;
};
const undo = async () => { h.doc.getElementById('toast').querySelector('button').click(); await h.flush(8); };
const type = (id, v) => { const el = h.doc.getElementById(id); el.value = v; el.dispatchEvent({ type: 'input' }); };
"""


@pytest.fixture
def screen(tmp_path: Path):
    db_path = tmp_path / "ui.db"
    client = TestClient(create_app(db_path, config_path=tmp_path / "config.toml"))
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Bến đò mùa lũ")["id"]
        chapter = create_chapter(conn, book, "Nước lên", 1)["id"]
        version = save_chapter_content(conn, chapter, _TEXT, source="ai_draft")["id"]
        second_laugh = _TEXT.rindex("anh cười")
        for severity, start, length, excerpt in (
            ("block", second_laugh, len("anh cười"), "anh cười"),
            ("observe", _TEXT.index("một tiếng"), len("một tiếng"), "một tiếng"),
            ("suggest", None, 0, "một câu không rõ ở đâu"),
        ):
            create_finding(conn, version, {
                "source": "rule", "error_code": "CAM-001", "severity": severity, "excerpt": excerpt, "advice": "Xem lại.",
                "start_offset": start, "end_offset": None if start is None else start + length,
            })
        hanh = create_character(conn, book, {"name": "Hạnh", "tier": "main", "core_json": {"identity": "Thợ may"}})["id"]
        thanh = create_character(conn, book, {"name": "Thành", "tier": "main"})["id"]
        dac = create_character(conn, book, {"name": "Ông Đắc", "tier": "extra"})["id"]
        term = create_address_term(conn, book, {
            "speaker_character_id": hanh, "listener_character_id": thanh,
            "self_term": "em", "listener_term": "anh", "valid_from_day": 1,
        })["id"]
        for kind, character, payload in (
            ("core_change", hanh, {"field": "identity", "from": "Thợ may", "to": "Lái đò", "change_reason": "Đổi nghề"}),
            ("address_change", hanh, {"address_term_id": term, "listener_character_id": thanh, "self_term": "tôi", "listener_term": "anh"}),
            ("character_new", dac, {"name": "Ông Đắc", "note": "Thủ kho"}),
        ):
            conn.execute(
                "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'pending', '2026-12-20T10:00:00Z')",
                (book, version, kind, character, json.dumps(payload, ensure_ascii=False)),
            )
        conn.commit()
    finally:
        conn.close()

    base = f"/api/chapters/{chapter}"
    urls = [
        base, f"{base}/refine_view", f"{base}/refine_view?since_refine=true", f"{base}/ledger_changes",
        f"{base}/update_state", f"/api/books/{book}/characters", f"/api/books/{book}/address_terms",
        "/api/character_card_schema",
    ]
    data = {
        "repoRoot": str(_REPO_ROOT), "bookId": book, "chapterId": chapter,
        "overview": client.get(f"/api/books/{book}/overview").json(),
        "findings": client.get(f"{base}/findings").json(),
        "proposals": client.get(f"{base}/proposals").json(),
        "responses": {url: client.get(url).json() for url in urls},
    }

    def run(script: str, **extra) -> dict:
        return _run_node(_SETUP + script + "\nconsole.log(JSON.stringify(out));", {**data, **extra})

    return run


def test_mark_sits_on_the_exact_words(screen) -> None:
    out = screen(
        """
        await open('findings');
        out.rows = [];
        for (const id of panel().querySelectorAll('.kt-row').map((r) => r.id)) {
          if (!opened().includes(id)) h.doc.getElementById(id + '-h').click();
          const q = h.doc.getElementById(id).querySelector('blockquote');
          const mark = q.querySelector('mark.flagged');
          const text = mark && mark.parentNode.textContent;
          out.rows.push([mark && mark.textContent, mark && text.slice(0, text.lastIndexOf(mark.textContent)), q.textContent]);
        }
        """
    )
    repeated, combining, nowhere = out["rows"]
    assert repeated[0] == "anh cười"
    assert repeated[1].endswith("Anh cười, rồi ")
    assert combining[0] == "một tiếng"
    assert combining[1].endswith("ừm\u0300 ")
    assert nowhere[0] is None
    assert "một câu không rõ ở đâu" in nowhere[2]


def test_skipping_opens_the_next_one_and_undo_brings_it_back(screen) -> None:
    out = screen(
        """
        await open('findings');
        const [a, b] = panel().querySelectorAll('.kt-row').map((r) => r.id);
        out.first = opened()[0] === a;
        btn('Bỏ qua chỗ này').click(); await h.flush(8);
        out.next = [opened()[0] === b, focus() === b + '-h', count('findings')];
        await undo();
        out.back = [opened()[0] === a, focus() === a + '-h', count('findings')];
        """
    )
    assert out == {"first": True, "next": [True, True, "2"], "back": [True, True, "3"]}


def test_failed_skip_keeps_the_item_open(screen) -> None:
    out = screen(
        """
        await open('findings');
        const a = opened()[0];
        fail['PUT /api/findings/' + a.split('-').pop()] = 500;
        btn('Bỏ qua chỗ này').click(); await h.flush(8);
        out.kept = opened()[0] === a; out.disabled = btn('Bỏ qua chỗ này').disabled; out.count = count('findings');
        """
    )
    assert out == {"kept": True, "disabled": False, "count": "3"}


def test_skipping_many_stops_at_the_failure_and_can_be_undone(screen) -> None:
    out = screen(
        """
        await open('findings');
        const ids = panel().querySelectorAll('.kt-row').map((r) => r.id.split('-').pop());
        const pickAll = () => {
          h.doc.getElementById('kt-pick-many')?.click();
          const all = h.doc.getElementById('kt-pick-all'); all.checked = true; all.dispatchEvent({ type: 'change' });
        };
        fail['PUT /api/findings/' + ids[1]] = 500;
        pickAll(); btn('Bỏ qua 3 chỗ').click(); await h.flush(10);
        out.partial = D.findings.filter((f) => f.status === 'dismissed').length; out.left = count('findings');
        delete fail['PUT /api/findings/' + ids[1]];
        await undo(); out.partialBack = count('findings');
        D.findings[D.findings.findIndex((f) => String(f.id) === ids[0])].status = 'dismissed'; await open('findings');
        pickAll(); btn('Bỏ qua 2 chỗ').click(); await h.flush(10);
        out.none = count('findings');
        await undo(); out.back = count('findings');
        """
    )
    assert out == {"partial": 1, "left": "2", "partialBack": "3", "none": "0", "back": "2"}


def test_counts_come_from_the_overview(screen) -> None:
    out = screen(
        "await open('findings'); out.tab = count('findings'); out.chapter = box.querySelector('.kt-ch small').textContent;",
        fixedCount=7,
    )
    assert out["tab"] == "7"
    assert out["chapter"].startswith("7 ")


def test_half_typed_proposal_survives_tab_switches_and_is_not_batch_accepted(screen) -> None:
    out = screen(
        """
        await open('pending');
        const [solo, core, address] = panel().querySelectorAll('.kt-row').map((r) => r.id);
        h.doc.getElementById(address + '-h').click();
        btn('Sửa rồi nhận').click();
        const field = `pe-${address.split('-').pop()}-self_term`;
        out.focused = focus() === field;
        type(field, 'tao đây');
        h.doc.getElementById('kt-tab-findings').click(); h.doc.getElementById('kt-tab-pending').click(); await h.flush(4);
        out.kept = h.doc.getElementById(field).value;
        h.doc.getElementById(solo + '-h').click();
        out.mark = h.doc.getElementById(address).textContent.includes('chưa lưu');
        h.doc.getElementById('pd-pick-all').click();
        out.boxes = panel().querySelectorAll('.kt-row input').filter((i) => i.type === 'checkbox').length;
        const run = h.doc.getElementById('pd-batch-run'); out.batch = run.textContent; out.runFocused = focus() === 'pd-batch-run';
        btn('Bỏ chọn').click();
        h.doc.getElementById(address + '-h').click(); btn('Lưu và nhận').click(); await h.flush(10);
        out.body = sent.at(-1)[2]; out.left = count('pending'); out.next = opened()[0] === core;
        """
    )
    assert (out["focused"], out["kept"], out["mark"]) == (True, "tao đây", True)
    assert (out["boxes"], out["batch"], out["runFocused"]) == (1, "Nhận 1 mục", True)
    assert out["body"]["self_term"] == "tao đây"
    assert (out["left"], out["next"]) == ("2", True)


def test_failed_accept_keeps_typed_text(screen) -> None:
    out = screen(
        """
        await open('pending');
        const address = panel().querySelectorAll('.kt-row').at(-1).id, id = address.split('-').pop();
        h.doc.getElementById(address + '-h').click(); btn('Sửa rồi nhận').click();
        type(`pe-${id}-self_term`, 'mình');
        fail[`POST /api/proposals/${id}/accept`] = 500;
        btn('Lưu và nhận').click(); await h.flush(10);
        out.text = h.doc.getElementById(`pe-${id}-self_term`).value; out.left = count('pending');
        """
    )
    assert out == {"text": "mình", "left": "3"}


def test_leaving_with_a_half_typed_proposal_asks_first(screen) -> None:
    out = screen(
        """
        await open('pending');
        const guard = vm.runInContext('_beforeLeaveGuard', h.ctx);
        const address = panel().querySelectorAll('.kt-row').at(-1).id;
        h.doc.getElementById(address + '-h').click(); btn('Sửa rồi nhận').click();
        out.untouched = await guard('#/shelf');
        type(`pe-${address.split('-').pop()}-self_term`, 'mình');
        out.sameScreen = await guard(`#/chapters/${CH}/findings/compare`);
        const leaving = guard('#/shelf'); await h.flush(3);
        out.asked = h.dialog.textContent.includes('Chữ chưa lưu sẽ mất');
        btn('Ở lại sửa', h.dialog).click(); out.left = await leaving;
        """
    )
    assert out == {"untouched": True, "sameScreen": True, "asked": True, "left": False}


@pytest.fixture
def reviewed(tmp_path: Path):
    """Chương có hai mục nhận cùng lượt, một mục nhận riêng, và một bản đã sửa văn; dữ liệu lấy từ API thật."""
    db_path = tmp_path / "ui.db"
    client = TestClient(create_app(db_path, config_path=tmp_path / "config.toml"))
    assert client.post("/api/auth/setup", json={"password": _SAMPLE_PW}).status_code == 204
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Bến đò mùa lũ")["id"]
        chapter = create_chapter(conn, book, "Nước lên", 1)["id"]
        save_chapter_content(conn, chapter, _BEFORE, source="ai_draft")
        version = save_chapter_content(conn, chapter, _AFTER, source="ai_refine")["id"]
        hanh = create_character(conn, book, {"name": "Hạnh", "tier": "main", "core_json": {"identity": "Thợ may"}})["id"]
        thanh = create_character(conn, book, {"name": "Thành", "tier": "main"})["id"]
        term = create_address_term(conn, book, {
            "speaker_character_id": thanh, "listener_character_id": hanh,
            "self_term": "anh", "listener_term": "em", "valid_from_day": 1,
        })["id"]
        ids = [
            conn.execute(
                "INSERT INTO proposal (book_id, chapter_version_id, kind, character_id, payload_json, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'pending', '2026-12-20T10:00:00Z')",
                (book, version, kind, character, json.dumps(payload, ensure_ascii=False)),
            ).lastrowid
            for kind, character, payload in (
                ("core_change", hanh, {"field": "identity", "from": "Thợ may", "to": "Lái đò", "change_reason": "Đổi nghề"}),
                ("address_change", thanh, {"address_term_id": term, "listener_character_id": hanh, "self_term": "tôi", "listener_term": "cô"}),
            )
        ]
        conn.commit()
    finally:
        conn.close()
    base = f"/api/chapters/{chapter}"
    accepted = client.post(f"{base}/proposals/accept_batch", json={"items": [
        {"proposal_id": ids[0], "accept": {"value": "Lái đò"}},
        {"proposal_id": ids[1], "accept": {"self_term": "tôi", "listener_term": "cô", "change_reason": "Giận nhau"}},
    ]})
    assert accepted.status_code == 200, accepted.text
    urls = [
        base, f"{base}/refine_view", f"{base}/refine_view?since_refine=true", f"{base}/ledger_changes",
        f"{base}/update_state", f"/api/books/{book}/characters", f"/api/books/{book}/address_terms",
        "/api/character_card_schema",
    ]
    data = {
        "repoRoot": str(_REPO_ROOT), "bookId": book, "chapterId": chapter, "hanh": hanh, "thanh": thanh,
        "overview": client.get(f"/api/books/{book}/overview").json(), "findings": [], "proposals": [],
        "responses": {url: client.get(url).json() for url in urls},
    }

    def run(script: str) -> dict:
        prelude = """
        const LEDGER = `/api/chapters/${CH}/ledger_changes`, VIEW = `/api/chapters/${CH}/refine_view?since_refine=true`;
        // Bộ giả lập không chép el.hidden sang thuộc tính hidden như trình duyệt
        const layers = ['ui-dialog', 'ui-drawer', 'ui-menu', 'ui-pop'].map((id) => h.doc.getElementById(id));
        layers.forEach((el) => el.setAttribute('hidden', ''));
        const people = () => panel().querySelectorAll('.kt-who').map((w) => [
          w.querySelector('h3').textContent,
          ...w.querySelectorAll('li').map((li) => [...li.children].map((c) => c.textContent).join(' | ')),
        ]);
        const at = () => [panel().querySelector('.kt-cmp-one h2').textContent, panel().querySelector('.kt-cmp-one header small').textContent];
        """
        return _run_node(_SETUP + prelude + script + "\nconsole.log(JSON.stringify(out));", data)

    return run


def test_ledger_groups_by_person_and_reads_old_then_new(reviewed) -> None:
    out = reviewed(
        """
        const pair = D.responses[LEDGER].filter((r) => r.target_table === 'character' || r.target_table === 'character_core_version');
        D.responses[LEDGER].push(...pair.map((r) => ({ ...r, id: r.id + 100 })));
        await open('ledger_changes');
        out.people = people(); out.label = btn('Hoàn tác').getAttribute('aria-label');
        """
    )
    people = {who: rows for who, *rows in out["people"]}
    assert list(people) == ["Hạnh", "Thành"]
    assert [len(people["Hạnh"]), len(people["Thành"])] == [2, 1]
    assert "Thợ mayLái đò" in people["Hạnh"][0]
    assert "với Hạnh" in people["Thành"][0]
    assert "xưng “anh”, gọi “em”xưng “tôi”, gọi “cô”" in people["Thành"][0]
    assert out["label"].startswith("Hoàn tác: Hạnh, ")


def test_ledger_locked_and_undone_rows_have_no_undo_button(reviewed) -> None:
    out = reviewed(
        """
        for (const r of D.responses[LEDGER]) {
          if (r.target_table === 'address_term') r.undone = 1;
          else { r.undo_locked = true; r.undo_lock_reason = 'author_edit'; }
        }
        await open('ledger_changes');
        out.people = people(); out.undo = Boolean(btn('Hoàn tác'));
        out.batch = btn('Hoàn tác cả lượt nhận').getAttribute('aria-disabled');
        out.struck = panel().querySelectorAll('li.is-undone').length;
        """
    )
    text = str(out["people"])
    assert "bạn đã sửa tay mục này" in text
    assert "Đã hoàn tác" in text
    assert (out["undo"], out["batch"], out["struck"]) == (False, "true", 1)


def test_ledger_undo_moves_on_and_failure_keeps_the_row(reviewed) -> None:
    out = reviewed(
        """
        await open('ledger_changes');
        const row = D.responses[LEDGER].find((r) => r.target_table === 'character');
        const path = `/api/ledger_changes/${row.id}/undo`;
        fail['POST ' + path] = 409;
        btn('Hoàn tác').click(); await h.flush(8);
        out.failed = [btn('Hoàn tác').disabled, panel().querySelectorAll('li.is-undone').length];
        delete fail['POST ' + path];
        btn('Hoàn tác').click();
        D.responses[LEDGER].filter((r) => r.target_table.startsWith('character')).forEach((r) => { r.undone = 1; });
        await h.flush(8);
        out.path = sent.at(-1)[1] === path;
        out.next = h.doc.activeElement.getAttribute('aria-label');
        """
    )
    assert out["failed"] == [False, 0]
    assert out["path"] is True
    assert out["next"].startswith("Hoàn tác: Thành, ")


def test_ledger_filter_shows_one_person_and_can_be_cleared(reviewed) -> None:
    out = reviewed(
        """
        await open('ledger_changes');
        const pick = async (v) => { const s = panel().querySelector('#kt-lg-filter'); s.value = String(v); s.dispatchEvent({ type: 'change' }); await h.flush(4); };
        D.responses[LEDGER].forEach((r) => { r.character_ids = r.character_ids.slice(0, 1); });
        await open('ledger_changes');
        await pick(D.thanh);
        out.one = people().map((p) => p[0]); out.note = panel().querySelector('header small').textContent;
        D.responses[LEDGER] = D.responses[LEDGER].filter((r) => r.character_ids[0] === D.hanh);
        await box._findingsController.reloadAll(); await h.flush(6);
        out.none = panel().querySelector('.empty') !== null; out.names = panel().querySelectorAll('#kt-lg-filter option').map((o) => o.textContent);
        panel().querySelector('.empty button').click(); await h.flush(4);
        out.all = people().map((p) => p[0]);
        """
    )
    assert out["one"] == ["Thành"]
    assert "1 trong 2 dòng" in out["note"]
    assert (out["none"], out["all"]) == (True, ["Hạnh"])
    assert "Thành" in out["names"]


def test_undo_whole_batch_asks_then_reports_what_stayed(reviewed) -> None:
    out = reviewed(
        """
        await open('ledger_changes');
        const row = D.responses[LEDGER][0], ids = [...new Set(D.responses[LEDGER].map((r) => r.proposal_id))];
        btn('Hoàn tác cả lượt nhận').click(); await h.flush(3);
        out.before = sent.length;
        const real = h.ctx.callApi;
        h.ctx.callApi = async (url, o) => (url.endsWith('/undo') ? (sent.push(['POST', url]), { undone_proposal_ids: [ids[0]], kept_proposal_ids: [ids[1]] }) : real(url, o));
        btn('Hoàn tác cả lượt', h.dialog).click(); await h.flush(8);
        out.path = sent.at(-1)[1] === `/api/accept_batches/${row.accept_batch_id}/undo`;
        out.toast = h.doc.getElementById('toast').textContent;
        """
    )
    assert out["before"] == 0
    assert out["path"] is True
    assert "Thành" in out["toast"]


def test_compare_walks_changes_with_buttons_and_arrow_keys(reviewed) -> None:
    out = reviewed(
        """
        await open('compare');
        out.walk = [at()];
        h.doc.getElementById('kt-cmp-next').click(); out.walk.push(at());
        out.used = await key('ArrowRight'); out.walk.push(at());
        await key('ArrowRight'); out.walk.push(at());
        out.end = await key('ArrowRight'); out.walk.push(at());
        out.withAlt = await key('ArrowLeft', { altKey: true });
        const field = h.doc.createElement('textarea'); panel().appendChild(field);
        out.typing = await key('ArrowLeft', {}, field);
        layers[2].removeAttribute('hidden'); out.menuOpen = await key('ArrowLeft'); layers[2].setAttribute('hidden', '');
        await key('ArrowLeft'); out.walk.push(at());
        h.doc.getElementById('kt-tab-findings').click(); await h.flush(3);
        out.otherTab = await key('ArrowLeft');
        """
    )
    assert [w[0] for w in out["walk"]] == [
        "Đoạn 2", "Đoạn 4, mới thêm", "Đoạn bị bỏ, từng đứng sau đoạn 5", "Đoạn 7", "Đoạn 7", "Đoạn bị bỏ, từng đứng sau đoạn 5",
    ]
    assert out["walk"][0][1].startswith("1 trong 4")
    assert out["used"] is True
    assert [out[k] for k in ("end", "withAlt", "typing", "menuOpen", "otherTab")] == [False] * 5


def test_arrow_keys_work_once_after_opening_the_screen_again(reviewed) -> None:
    out = reviewed("await open('findings'); await open('compare'); await open('compare'); await key('ArrowRight'); out.at = at();")
    assert out["at"][1].startswith("2 trong 4")


def test_compare_reverts_one_change_and_can_undo(reviewed) -> None:
    out = reviewed(
        """
        await open('compare');
        const cur = D.responses[VIEW].current_chapter_version.id;
        btn('Trả đoạn này').click(); await h.flush(8);
        out.changed = sent.at(-1); out.base = sent.at(-1)[2].base_chapter_version_id === cur;
        await undo(); out.undone = sent.at(-1)[1] === `/api/chapters/${CH}/chapter_versions/${cur}/restore`;
        h.doc.getElementById('kt-cmp-next').click();
        fail[`POST /api/chapters/${CH}/chapter_versions`] = 500;
        const drop = panel().querySelectorAll('.kt-cmp-one .row-act button')[0];
        out.dropLabel = drop.textContent; drop.click(); await h.flush(8);
        out.added = sent.at(-1)[2].content; out.kept = at()[0];
        """
    )
    assert out["changed"][2]["content"] == _AFTER.replace("buộc lại dây", "buộc dây")
    assert (out["base"], out["undone"]) == (True, True)
    assert out["added"] == _AFTER.replace("Nước lên.\n\n", "")
    assert out["dropLabel"] != "Trả đoạn này"
    assert out["kept"] == "Đoạn 4, mới thêm"


def test_compare_whole_chapter_folds_what_is_the_same(reviewed) -> None:
    out = reviewed(
        """
        await open('compare');
        btn('Cả chương').click(); await h.flush(2);
        out.titles = panel().querySelectorAll('.kt-cmp-all h3').map((e) => e.textContent);
        out.folds = panel().querySelectorAll('.kt-cmp-all summary').map((e) => e.textContent);
        out.key = await key('ArrowRight');
        """
    )
    assert out["titles"] == ["Đoạn 2", "Đoạn 4, mới thêm", "Đoạn bị bỏ, từng đứng sau đoạn 5", "Đoạn 7"]
    assert [f.split(".")[0] for f in out["folds"]] == [
        "1 đoạn giống nhau (đoạn 1)", "1 đoạn giống nhau (đoạn 3)", "1 đoạn giống nhau (đoạn 5)",
        "1 đoạn giống nhau (đoạn 6)",
    ]
    assert out["key"] is False
