"""Kiểm thử các lỗi chức năng sửa sau khi chạy chương thật (Điểm dừng 8b, 23/12/2026)."""

from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

from app import preset as preset_module
from app.pipeline.update_state import (
    _strip_codes_for_view,
    _strip_proposal_codes_for_view,
    _validate_bundle_for_checkpoint,
)
from app.storage import create_book, create_chapter, open_database, save_chapter_content
from app.world import create_character
from app.world.foreshadow import create_foreshadow
from app.world.foreshadow_event import create_foreshadow_event
from app.world.ledger_change import create_ledger_change
from app.world.plot_thread import create_plot_thread
from app.world.story_fact import create_story_fact
from tests.test_review_8b7 import _insert_proposal, _setup_app
from tests.test_settings_8b9a import _base_config_toml
from tests.test_style_rules_8b9b import _ready, _setup
from tests.test_ui_writing_8b6 import _run_node, _seed_server_data

_REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    ("caps", "extra", "code", "role"),
    [
        ({"refine": 16000}, {}, "ready_models_low_out_role", "refine"),
        ({"brief": 31999}, {}, "ready_models_low_out_role", "brief"),
        ({"refine": 32000}, {}, "ready_models_ok", None),
        ({"refine": 16000}, {"auto_refine": False}, "ready_models_ok", None),
        ({"draft": 16000}, {}, "ready_models_ok", None),
    ],
)
def test_readiness_warns_low_output_cap(tmp_path: Path, caps, extra, code, role) -> None:
    client, conn, book_id = _setup(tmp_path)
    preset_module.update_preset(conn, book_id, {"role_max_output_tokens": caps, **extra})
    row = _ready(client, book_id)[1]["role_models"]
    assert (row["code"], row["params"].get("role")) == (code, role)
    if role:
        assert row["status"] == "soon"
        assert (row["params"]["k"], row["params"]["min"]) == (caps[role], 32000)


def test_readiness_points_to_settings_when_model_cap_is_low(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path, config_text=_base_config_toml())
    # Nâng riêng vai không vượt được trần của model, nên phải chỉ sang Cài đặt
    preset_module.update_preset(conn, book_id, {"role_max_output_tokens": {"brief": 32000}})
    row = _ready(client, book_id)[1]["role_models"]
    assert (row["status"], row["code"]) == ("soon", "ready_models_low_out")
    assert row["params"] == {"role": "brief", "model": "model-a", "k": 8192, "min": 32000}


def test_bundle_count_labels_match_server_keys() -> None:
    """Mười khóa đếm của máy chủ đều có nhãn, không khóa nào rơi về tên của máy."""
    import inspect

    source = inspect.getsource(_validate_bundle_for_checkpoint)
    server_keys = set(re.findall(r'"(\w+)":', source[source.index("counts = {") :]))
    js = (_REPO_ROOT / "web/js/findings.js").read_text(encoding="utf-8")
    block = js[js.index("const _PD_BUNDLE_COUNT_LABELS") :]
    labels = dict(re.findall(r'^  (\w+): "([^"]+)",', block[: block.index("};")], re.M))
    assert len(server_keys) == 10
    assert set(labels) == server_keys
    assert labels == {
        "state_changes": "Tình trạng",
        "relation_changes": "Quan hệ",
        "bond_proposals": "Thẻ đôi mới",
        "goal_changes": "Mục tiêu",
        "knowledge": "Ai biết gì",
        "thread_updates": "Tuyến truyện",
        "debt_updates": "Chi tiết cần nhớ",
        "new_debts": "Chi tiết cần nhớ mới",
        "address_used": "Xưng hô",
        "core_change_proposals": "Sửa hồ sơ",
    }


def test_strip_codes_for_view(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "strip.db")
    try:
        book = create_book(conn, "Sách thử")
        lan = create_character(conn, book["id"], {"name": "Chị Lan"})
        thread = create_plot_thread(conn, book["id"], {"title": "Món nợ cũ", "question": "Ai trả?"})
        fact = create_story_fact(conn, book["id"], {"label": "Người gửi thư", "content": "Lan gửi thư."})
        c, t, f = f"C-{lan['id']}", f"T-{thread['id']}", f"F-{fact['id']}"
        text = f"- {c} Lan: vui (S-15, S-16).\n- Tuyến {t}: chưa đổi."
        want = "- Chị Lan: vui.\n- Tuyến “Món nợ cũ”: chưa đổi."
        assert _strip_codes_for_view(conn, book["id"], [text, ""]) == [want, ""]

        items = [
            {"book_id": book["id"], "payload_json": {"review": text, "counts": {"knowledge": 1}}},
            {"book_id": book["id"], "payload_json": {"change_reason": f"{c} (S-2) đã khỏi", "value": "S-2"}},
            {"book_id": book["id"], "payload_json": {"reason": f"{c} đã biết {f}"}},
        ]
        out = _strip_proposal_codes_for_view(conn, items)
        assert out[0]["payload_json"] == {"review": want, "counts": {"knowledge": 1}}
        assert out[1]["payload_json"] == {"change_reason": "Chị Lan đã khỏi", "value": "S-2"}
        assert out[2]["payload_json"] == {"reason": "Chị Lan đã biết “Người gửi thư”"}
    finally:
        conn.close()


def test_api_hides_codes_and_flags_pending_bundle(tmp_path: Path) -> None:
    """Đường thật của giao diện: đề xuất, phần tóm và Sổ đã đổi không còn mã; Tổng quan báo gói đang chờ."""
    client, db_path = _setup_app(tmp_path)
    conn = open_database(db_path)
    try:
        book = create_book(conn, "Sách thử")
        lan = create_character(conn, book["id"], {"name": "Chị Lan"})
        ch1 = create_chapter(conn, book["id"], "Bến đò", number=1)
        ver = save_chapter_content(conn, ch1["id"], "Lan ra bến.", source="ai_draft")
        debt = create_foreshadow(conn, book["id"], {"label": "Đèn bão", "content": "Có khắc tên lạ."})
        text, want = f"C-{lan['id']} vui (S-9).", "Chị Lan vui."

        def _get(path: str):
            res = client.get(path)
            assert res.status_code == 200, res.text
            return res.json()

        def _flag() -> bool:
            return _get(f"/api/books/{book['id']}/overview")["chapters"][0]["has_pending_bundle"]

        _insert_proposal(conn, book["id"], ver["id"], "core_change", lan["id"], {"field": "identity", "change_reason": text})
        assert _flag() is False
        bundle_id = _insert_proposal(conn, book["id"], ver["id"], "update_state_bundle", None, {"review": text, "counts": {}})
        assert _flag() is True
        for path in (f"/api/chapters/{ch1['id']}/proposals", f"/api/books/{book['id']}/proposals"):
            payloads = [p["payload_json"] for p in _get(path)]
            assert sorted(p.get("review") or p.get("change_reason") for p in payloads) == [want, want]
        conn.execute("UPDATE proposal SET status = 'dismissed' WHERE id = ?", (bundle_id,))
        conn.execute(
            "INSERT INTO writing_step (chapter_id, book_id, role, model, input_json, output_text, created_at) "
            "VALUES (?, ?, 'update_state', 'm', '{}', ?, '2026-12-23T09:00:00Z')",
            (ch1["id"], book["id"], json.dumps({"review": text}, ensure_ascii=False)),
        )
        conn.commit()
        assert _flag() is False
        assert _get(f"/api/chapters/{ch1['id']}/update_state")["review"] == want

        event = create_foreshadow_event(conn, debt["id"], {"chapter_id": ch1["id"], "action": "hint"})
        create_ledger_change(conn, {
            "chapter_version_id": ver["id"], "target_table": "foreshadow_event", "target_id": event["id"],
            "action": "insert", "before_json": None, "after_json": event,
        })
        conn.commit()
        label = lambda: _get(f"/api/chapters/{ch1['id']}/ledger_changes")[0]["subject_label"]
        assert label() == "Nợ: Đèn bão"
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("DELETE FROM foreshadow WHERE id = ?", (debt["id"],))
        conn.commit()
        assert label() == "Chi tiết đã xóa"
    finally:
        conn.close()


_ROUTED_HARNESS = """
const B = __DATA__.book.id, C1 = __DATA__.ch1.id;
const replies = {
  '/api/auth/status': { has_password: true, logged_in: true },
  [`/api/chapters/${C1}`]: __DATA__.ch1,
  [`/api/chapters/${__DATA__.ch2.id}`]: __DATA__.ch2,
  [`/api/books/${B}`]: __DATA__.book,
  [`/api/books/${B}/chapters`]: __DATA__.chapters,
  [`/api/books/${B}/characters?include_deleted=true`]: __DATA__.characters,
  [`/api/books/${B}/overview`]: __DATA__.overview,
  [`/api/books/${B}/token_usage`]: { total: { call_count: 0 }, roles: [], chapters: [] },
  [`/api/chapters/${C1}/chapter_context`]: __DATA__.ch1Context,
  [`/api/chapters/${C1}/chapter_plan`]: null,
  [`/api/chapters/${C1}/findings?status=open`]: __DATA__.openFindings,
  [`/api/chapters/${C1}/findings`]: __DATA__.openFindings,
  [`/api/chapters/${C1}/refine_view`]: __DATA__.ch1RefineView,
  [`/api/chapters/${C1}/text_parts`]: __DATA__.ch1TextParts,
  [`/api/chapter_versions/${__DATA__.v2Id}/dialogue_speakers`]: __DATA__.ch1Speakers,
  [`/api/chapters/${C1}/update_state`]: null,
  [`/api/chapters/${C1}/chapter_versions/${__DATA__.v2Id}`]: __DATA__.ch1V2,
  [`/api/chapters/${C1}/chapter_versions/${__DATA__.v1Id}`]: __DATA__.ch1V1,
  [`/api/chapters/${C1}/chapter_versions`]: __DATA__.ch1Versions,
};
const posts = {};
const h = createHarness({
  onFetch: async (url, o = {}) => {
    const from = o.method === 'POST' && url in posts ? posts : replies;
    return { ok: true, status: 200, json: async () => (url in from ? from[url] : []) };
  },
});
let curHash = '';
h.win.location = {
  href: 'http://localhost/',
  get hash() { return curHash; },
  set hash(v) {
    const next = String(v || '');
    if (next === curHash) return;
    curHash = next;
    h.win.dispatchEvent({ type: 'hashchange' });
  },
};
h.win.addEventListener('hashchange', () => { h.ctx.handleRouteChange(); });
for (const id of ['page-header', 'page-title', 'btn-back']) {
  const el = h.doc.createElement('div');
  el.id = id;
  h.body.appendChild(el);
}
const go = async (hash) => { h.ctx.navigateTo(hash); await h.flush(16); };
const back = async () => { h.appRoot.querySelectorAll('.crumbs a').find((a) => a.textContent === 'Quay lại').click(); await h.flush(16); return curHash; };
// Chữ ở ô Lượt viết và số ở nút Kiểm tra, đọc trên màn đang mở
const button = (start) => h.appRoot.querySelectorAll('button').find((b) => b.textContent.startsWith(start));
const shown = () => {
  const lines = [];
  const walk = (n) => {
    if (n.nodeType === 3 && /^(Chương 1 đã|Còn \\d+ việc)/.test(n._text || '')) lines.push(n._text);
    for (const c of n.childNodes || []) walk(c);
  };
  walk(h.appRoot);
  const badge = button('Kiểm tra').querySelector('.count');
  return { lines, count: badge ? Number(badge.childNodes[0].textContent) : 0 };
};
const chronLine = () => h.appRoot.querySelectorAll('p').map((p) => p.textContent).find((x) => /biên niên|Biên niên/.test(x));
// Mục lục, thanh bên và dòng Việc tiếp theo của trang viết
const rail = h.doc.createElement('span');
rail.id = 'nav-badge-check';
h.body.appendChild(rail);
const around = () => ({
  toc: h.appRoot.querySelectorAll('.toc-ch').find((b) => b.getAttribute('aria-current')).textContent,
  rail: rail.hidden ? 0 : Number(rail.childNodes[0].textContent),
  next: h.appRoot.querySelectorAll('.next-text').map((n) => n.textContent).join(' '),
  paper: h.visibleText(h.doc.getElementById('paras')) + ` vạch:${h.doc.getElementById('paras').querySelectorAll('.para-bar').length}`,
});
const reopen = async () => { await go('#/shelf'); await go(`#/chapters/${C1}/edit`); return shown(); };
const overviewWith = (fields) => {
  const patch = (list) => (list || []).map((c) => (c.id === C1 ? { ...c, ...fields } : c));
  const o = __DATA__.overview;
  return {
    ...o,
    chapters: patch(o.chapters),
    unassigned_chapters: patch(o.unassigned_chapters),
    plot_units: (o.plot_units || []).map((u) => ({ ...u, chapters: patch(u.chapters) })),
  };
};
const setLedger = (chapterFields, overviewFields) => {
  replies[`/api/chapters/${C1}`] = { ...__DATA__.ch1, needs_resave: false, ledger_undone_pending: false, ...chapterFields };
  replies[`/api/books/${B}/overview`] = {
    ...overviewWith({ status_label: overviewFields.work_count ? 'issue' : 'done', ...overviewFields }),
    check_work_count: overviewFields.work_count || 0,
  };
};
"""


def test_reader_back_and_type_panel(tmp_path: Path) -> None:
    data = _seed_server_data(tmp_path)
    data["openFindings"] = data["ch1Findings"]
    out = _run_node(
        _ROUTED_HARNESS
        + """
        const out = {};
        await go(`#/chapters/${C1}/read`);
        out.direct = await back();
        await go(`#/chapters/${C1}/edit`);
        await go(`#/chapters/${C1}/read`);
        const aa = h.appRoot.querySelectorAll('.rd-bar button').find((b) => b.textContent.startsWith('Aa'));
        aa.click();
        out.panelOpen = Boolean(h.doc.getElementById('rd-setp'));
        out.fromEditor = await back();
        out.panelLeft = h.body.querySelectorAll('.rd-set').length;
        await go(`#/chapters/${C1}/read`);
        await go(`#/chapters/${__DATA__.ch2.id}/read`);
        out.afterNextChapter = await back();
        console.log(JSON.stringify(out));
        """,
        data,
    )
    ch1 = data["ch1"]["id"]
    assert out == {
        "direct": f"#/books/{data['book']['id']}",
        "panelOpen": True,
        "fromEditor": f"#/chapters/{ch1}/edit",
        "panelLeft": 0,
        "afterNextChapter": f"#/chapters/{ch1}/edit",
    }


def test_editor_check_count_skips_auto_fixed_notes(tmp_path: Path) -> None:
    data = _seed_server_data(tmp_path)
    base = data["ch1Findings"]
    assert base
    data["openFindings"] = base + [
        {**base[0], "id": 9001, "source": "refine", "rule_id": "REFINE_NOTE_MINOR"},
        {**base[0], "id": 9002, "source": "refine", "rule_id": "REFINE_NOTE_MAJOR"},
    ]
    row = next(c for c in data["overview"]["chapters"] if c["id"] == data["ch1"]["id"])
    out = _run_node(
        _ROUTED_HARNESS
        + """
        await go(`#/chapters/${C1}/edit`);
        const btn = h.appRoot.querySelectorAll('button').find((b) => b.textContent.startsWith('Kiểm tra'));
        console.log(JSON.stringify({ count: btn.querySelector('.count').childNodes[0].textContent }));
        """,
        data,
    )
    assert int(out["count"]) == row["open_finding_count"] == len(base)


def test_run_done_message_follows_ledger_state(tmp_path: Path) -> None:
    data = _seed_server_data(tmp_path)
    data["openFindings"] = []
    out = _run_node(
        _ROUTED_HARNESS
        + """
        const say = (ledgerState, workCount) =>
          h.ctx._buildRunNowMessage(null, 25, { hasText: true, workCount, ledgerState });
        console.log(JSON.stringify([say('', 0), say('bundle', 8), say('behind', 0)].map((m) => [m.title, m.body || ''])));
        """,
        data,
    )
    assert out[0][0] == "Chương 25 đã viết xong và đã ghi vào sổ truyện."
    assert out[1] == [
        "Chương 25 đã viết xong. Gói cập nhật sổ đang chờ bạn duyệt.",
        "Còn 8 việc chờ bạn xem ở Kiểm tra.",
    ]
    assert out[2][0] == "Chương 25 đã có chữ, nhưng sổ truyện chưa ghi theo chữ hiện tại."


_DONE = "Chương 1 đã viết xong và đã ghi vào sổ truyện."
_BUNDLE = "Chương 1 đã viết xong. Gói cập nhật sổ đang chờ bạn duyệt."
_BEHIND = "Chương 1 đã có chữ, nhưng sổ truyện chưa ghi theo chữ hiện tại."


def test_run_box_reads_each_ledger_flag(tmp_path: Path) -> None:
    out = _run_node(
        _ROUTED_HARNESS
        + """
        const V2 = __DATA__.v2Id, out = [];
        for (const [chap, over] of [
          [{ summarized_chapter_version_id: V2 }, {}],
          [{ summarized_chapter_version_id: V2 }, { has_pending_bundle: true }],
          [{ summarized_chapter_version_id: V2, needs_resave: true }, { has_pending_bundle: true }],
          [{ summarized_chapter_version_id: V2, ledger_undone_pending: true }, {}],
          [{ summarized_chapter_version_id: null }, {}],
        ]) {
          setLedger(chap, { work_count: 0, has_pending_bundle: false, ...over });
          out.push((await reopen()).lines);
        }
        console.log(JSON.stringify(out));
        """,
        _seed_server_data(tmp_path),
    )
    assert out == [[_DONE], [_BUNDLE], [_BEHIND], [_BEHIND], [_BEHIND]]


@pytest.mark.parametrize(("has_bundle", "title"), [(False, _DONE), (True, _BUNDLE)])
@pytest.mark.parametrize("had_text", [False, True])
def test_run_finishing_on_open_editor(tmp_path: Path, had_text: bool, has_bundle: bool, title: str) -> None:
    """Lượt viết xong lúc trang viết đang mở: ô Lượt viết và nút Kiểm tra phải giống hệt lúc mở lại màn."""
    data = _seed_server_data(tmp_path)
    data["hadText"], data["hasBundle"] = had_text, has_bundle
    out = _run_node(
        _ROUTED_HARNESS
        + """
        const V1 = __DATA__.v1Id, V2 = __DATA__.v2Id;
        const run = { ...__DATA__.ch2Runs[0], id: 77, book_id: B, chapter_id: C1, chapter_number: 1, status: 'updating_state' };
        const before = __DATA__.hadText ? V1 : null;
        setLedger(
          { current_chapter_version_id: before, summarized_chapter_version_id: before, needs_resave: __DATA__.hadText },
          { has_text: __DATA__.hadText, word_count: 0, work_count: 0, has_pending_bundle: false, writing_run: run },
        );
        replies['/api/writing_runs'] = [run];
        replies[`/api/chapters/${C1}/findings?status=open`] = [];
        const refineView = replies[`/api/chapters/${C1}/refine_view`];
        replies[`/api/chapters/${C1}/refine_view`] = null;
        await go(`#/chapters/${C1}/edit`);
        const running = shown();

        setLedger(
          { current_chapter_version_id: V2, summarized_chapter_version_id: V2 },
          { work_count: 4, has_pending_bundle: __DATA__.hasBundle, writing_run: { ...run, status: 'done' } },
        );
        replies['/api/writing_runs'] = [];
        replies[`/api/chapters/${C1}/refine_view`] = refineView;
        replies[`/api/chapters/${C1}/findings?status=open`] = __DATA__.ch1Findings;
        replies[`/api/chapters/${C1}/proposals`] = [{ id: 1, status: 'pending', kind: 'update_state_bundle', payload_json: {} }];
        for (let i = 0; i < 6; i += 1) { await h.advanceTimers(5000); await h.flush(16); }
        const finished = shown(), chronFinished = chronLine();
        button('Mở bản mới').click();
        await h.flush(16);
        const opened = shown(), aroundOpened = around();
        const reopened = await reopen();
        console.log(JSON.stringify({
          running, finished, opened, reopened, chron: [chronFinished, chronLine()], around: [aroundOpened, around()],
        }));
        """,
        data,
    )
    assert out["running"] == {"lines": [], "count": 0}
    want = {"lines": [title, "Còn 4 việc chờ bạn xem ở Kiểm tra."], "count": 4}
    assert out["reopened"] == want
    assert out["finished"] == want
    assert out["opened"] == want
    assert out["chron"][0] == out["chron"][1]
    assert "chưa ghi" not in out["chron"][0]
    assert out["around"][0] == out["around"][1]
    assert out["around"][0]["next"]
    assert "4 việc cần xem" in out["around"][0]["toc"]
    assert out["around"][0]["rail"] == 4
    assert "vạch:1" in out["around"][0]["paper"]


@pytest.mark.parametrize("ledger_undone", [False, True])
def test_next_bar_moves_on_after_first_draft(tmp_path: Path, ledger_undone: bool) -> None:
    """Viết xong một chương mới, sạch lỗi: Việc tiếp theo phải khớp lúc mở lại màn, sổ ghi rồi thì sang chương kế."""
    data = _seed_server_data(tmp_path)
    data["ledgerUndone"] = ledger_undone
    out = _run_node(
        _ROUTED_HARNESS
        + """
        const V2 = __DATA__.v2Id;
        const run = { ...__DATA__.ch2Runs[0], id: 77, book_id: B, chapter_id: C1, chapter_number: 1, status: 'updating_state' };
        const serve = (chap, fields, next) => {
          setLedger(chap, { work_count: 0, has_pending_bundle: false, ...fields });
          const ov = replies[`/api/books/${B}/overview`];
          const only = (list) => (list || []).map((c) => (c.id === C1 ? c : { ...c, has_text: false, word_count: 0, work_count: 0, writing_run: null }));
          ov.chapters = only(ov.chapters);
          ov.unassigned_chapters = only(ov.unassigned_chapters);
          ov.plot_units = ov.plot_units.map((u) => ({ ...u, chapters: only(u.chapters) }));
          ov.next_chapter_number = next;
          ov.previous_resave_chapter = null;
        };
        replies[`/api/chapters/${C1}/findings?status=open`] = [];
        serve({ current_chapter_version_id: null, summarized_chapter_version_id: null }, { has_text: false, word_count: 0, writing_run: run }, 1);
        replies['/api/writing_runs'] = [run];
        await go(`#/chapters/${C1}/edit`);
        const running = around().next;
        serve({ current_chapter_version_id: V2, summarized_chapter_version_id: V2, ledger_undone_pending: __DATA__.ledgerUndone }, { has_text: true, writing_run: { ...run, status: 'done' } }, 2);
        replies['/api/writing_runs'] = [];
        for (let i = 0; i < 6; i += 1) { await h.advanceTimers(5000); await h.flush(16); }
        button('Mở bản mới').click();
        await h.flush(16);
        const opened = around().next;
        await reopen();
        console.log(JSON.stringify({ running, opened, reopened: around().next }));
        """,
        data,
    )
    assert out["opened"] == out["reopened"]
    assert out["opened"] != out["running"]
    assert ("chương 2" in out["opened"].lower()) is not ledger_undone


def test_work_count_follows_skip_and_save(tmp_path: Path) -> None:
    """Bỏ qua một chỗ hoặc lưu chữ: ô Lượt viết và nút Kiểm tra cùng đổi số."""
    data = _seed_server_data(tmp_path)
    out = _run_node(
        _ROUTED_HARNESS
        + """
        const V2 = __DATA__.v2Id, all = __DATA__.ch1Findings;
        const serve = (left, chap = {}) => {
          setLedger({ summarized_chapter_version_id: V2, ...chap }, { work_count: left.length, has_pending_bundle: false });
          replies[`/api/chapters/${C1}/findings?status=open`] = left;
        };
        serve(all);
        await go(`#/chapters/${C1}/edit/finding/${__DATA__.f2Id}`);
        const opened = shown();
        serve(all.filter((f) => f.id !== __DATA__.f2Id));
        button('Bỏ qua chỗ này').click();
        await h.flush(16);
        const skipped = shown(), aroundSkipped = around(), aroundReopened = (await reopen(), around());

        const save = async (id) => {
          posts[`/api/chapters/${C1}/chapter_versions`] = { ...__DATA__.ch1V2, id, source: 'manual' };
          const paper = h.appRoot.querySelector('#paras p.para-p[data-para-index="0"]');
          paper.focus();
          paper.textContent += ' Thêm.';
          paper.dispatchEvent({ type: 'input' });
          h.appRoot.querySelectorAll('button').find((b) => b.textContent.trim() === 'Lưu').click();
          await h.flush(24);
          return shown();
        };
        serve(all.filter((f) => f.id !== __DATA__.f2Id), { needs_resave: true });
        const savedSameCount = await save(998);
        serve([], { needs_resave: true });
        console.log(JSON.stringify({ total: all.length, opened, skipped, savedSameCount, aroundSkipped, aroundReopened, saved: await save(999) }));
        """,
        data,
    )
    n = out["total"]
    assert n == 3
    assert out["opened"] == {"lines": [_DONE, f"Còn {n} việc chờ bạn xem ở Kiểm tra."], "count": n}
    assert out["skipped"] == {"lines": [_DONE, f"Còn {n - 1} việc chờ bạn xem ở Kiểm tra."], "count": n - 1}
    assert out["aroundSkipped"] == out["aroundReopened"]
    assert out["aroundSkipped"]["rail"] == n - 1
    assert out["savedSameCount"] == {"lines": [_BEHIND, f"Còn {n - 1} việc chờ bạn xem ở Kiểm tra."], "count": n - 1}
    assert out["saved"] == {"lines": [_BEHIND], "count": 0}


@pytest.mark.parametrize("screen", ["findings", "writing_steps", "shelf"])
def test_screens_refresh_when_run_finishes(tmp_path: Path, screen: str) -> None:
    """Màn không có ô Lượt viết vẫn tự cập nhật khi lượt viết xong; đang mở hộp thì đợi đóng hộp."""
    data = _seed_server_data(tmp_path)
    data["screen"] = screen
    out = _run_node(
        _ROUTED_HARNESS
        + """
        for (const f of ['start', 'book_setup', 'shelf']) vm.runInContext(fs.readFileSync(path.join(REPO_ROOT, `web/js/${f}.js`), 'utf8'), h.ctx);
        const V2 = __DATA__.v2Id;
        const run = { ...__DATA__.ch2Runs[0], id: 77, book_id: B, chapter_id: C1, chapter_number: 1, status: 'updating_state' };
        const serve = (status, left, waiting) => {
          setLedger({ summarized_chapter_version_id: V2 }, { work_count: left.length, writing_run: { ...run, status } });
          replies[`/api/chapters/${C1}/findings`] = left;
          replies['/api/writing_runs'] = status === 'done' ? [] : [{ ...run, status }];
          replies['/api/shelf'] = { books: [{ ...__DATA__.book, chapter_count: 2, written_chapter_count: 1, waiting_item: waiting }], trashed_books: [] };
        };
        const hash = {
          findings: `#/chapters/${C1}/findings`, writing_steps: `#/books/${B}/writing_steps`, shelf: '#/shelf',
        }[__DATA__.screen];
        const text = () => h.visibleText(h.appRoot);
        const wait = async () => { for (let i = 0; i < 3; i += 1) { await h.advanceTimers(5000); await h.flush(24); } };
        serve('updating_state', [], { kind: 'run_running', chapter_id: C1, chapter_number: 1, count: null });
        await go('#/tools');
        await go(hash);
        await h.flush(24);
        const before = text();
        await wait();
        const same = text() === before;
        serve('done', __DATA__.ch1Findings, { kind: 'findings', chapter_id: C1, chapter_number: 1, count: 3 });
        h.dialog.hidden = false;
        await wait();
        const held = text() === before;
        h.dialog.hidden = true;
        await wait();
        const after = text();
        await go('#/tools');
        await go(hash);
        await h.flush(24);
        const reopened = text();
        await go('#/shelf/trash');
        console.log(JSON.stringify({ same, held, changed: after !== before, after, reopened, trash: text() }));
        """,
        data,
    )
    assert (out["same"], out["held"], out["changed"]) == (True, True, True)
    assert out["after"] == out["reopened"]
    if screen == "findings":
        assert "Chương 1 còn 3 chỗ máy kiểm tra thấy." in out["after"]
    if screen == "shelf":
        assert "Thùng rác đang trống." in out["trash"]
        assert "0 cuốn" not in out["trash"]


def test_shelf_watch_does_not_hammer_server(tmp_path: Path) -> None:
    """Tủ sách còn báo lượt đang chạy mà danh sách lượt đã trống: vẫn hỏi theo nhịp, không gọi dồn dập."""
    data = _seed_server_data(tmp_path)
    out = _run_node(
        _ROUTED_HARNESS
        + """
        for (const f of ['start', 'book_setup', 'shelf']) vm.runInContext(fs.readFileSync(path.join(REPO_ROOT, `web/js/${f}.js`), 'utf8'), h.ctx);
        let calls = 0;
        replies['/api/writing_runs'] = [];
        const shelf = { books: [{ ...__DATA__.book, chapter_count: 2, written_chapter_count: 1, waiting_item: { kind: 'run_running', chapter_id: C1, chapter_number: 1, count: null } }], trashed_books: [] };
        Object.defineProperty(replies, '/api/shelf', { enumerable: true, configurable: true, get() { calls += 1; if (calls > 60) throw new Error('goi don dap'); return shelf; } });
        await go('#/shelf');
        await h.flush(400);
        const atOnce = calls;
        for (let i = 0; i < 4; i += 1) { await h.advanceTimers(5000); await h.flush(24); }
        console.log(JSON.stringify({ atOnce, later: calls }));
        """,
        data,
    )
    assert out["atOnce"] <= 2
    assert out["atOnce"] < out["later"] <= 12


def test_check_screen_next_line_tells_the_truth(tmp_path: Path) -> None:
    """Việc tiếp theo ở trang Kiểm tra không báo hết việc khi thẻ khác còn việc, và kể cả đoạn bị bỏ."""
    data = _seed_server_data(tmp_path)
    out = _run_node(
        _ROUTED_HARNESS
        + """
        const note = { id: 9, status: 'pending', kind: 'core_change', payload_json: {} };
        const finding = __DATA__.ch1Findings[0];
        const block = (kind) => ({ kind, left_paragraphs: [], right_paragraphs: [] });
        const say = (activeTab, findings, pending, kinds, ledgerChanges = [{}]) => {
          const ctx = { state: {
            activeTab, chapterNumber: 1, hasText: true, characters: [], findings, proposals: pending, ledgerChanges,
            compareRefineView: kinds ? { diff: { blocks: kinds.map(block) } } : null,
          } };
          return h.ctx._ktComputeNextRule(ctx.state, {
            openStyleFindings: findings, paragraphs: [],
          }).text;
        };
        console.log(JSON.stringify({
          ledgerPending: say('ledger_changes', [], [note]),
          ledgerFindings: say('ledger_changes', [finding], []),
          ledgerEmpty: say('ledger_changes', [], [], null, []),
          ledgerEmptyPending: say('ledger_changes', [], [note], null, []),
          ledger: say('ledger_changes', [], []),
          compare: say('compare', [], [], ['replace', 'delete', 'delete', 'equal']),
          same: say('compare', [], [], ['equal']),
          elsewhere: say('pending', [finding], []),
          done: say('pending', [], []),
        }));
        """,
        data,
    )
    assert out["ledgerPending"].endswith("Chương 1 còn 1 mục sổ đang đợi bạn ở Chờ duyệt.")
    assert out["ledgerFindings"].endswith("Chương 1 còn 1 chỗ máy kiểm tra thấy ở Phát hiện.")
    assert "Không có việc gì" not in out["ledgerPending"] + out["ledgerFindings"]
    assert out["ledgerEmpty"] == "Sổ chưa ghi thay đổi nào từ chương 1."
    assert out["ledgerEmptyPending"] == "Sổ chưa ghi thay đổi nào từ chương 1. Chương 1 còn 1 mục sổ đang đợi bạn ở Chờ duyệt."
    assert "Không có việc gì phải làm" in out["ledger"]
    assert out["compare"].startswith("Bước sửa văn đổi 1 đoạn, bỏ 2 đoạn.")
    assert out["same"].startswith("Bước sửa văn không đổi đoạn nào.")
    assert out["elsewhere"] == "Ở đây không có việc gì. Chương 1 còn 1 chỗ máy kiểm tra thấy ở Phát hiện."
    assert "không còn việc gì" in out["done"]
