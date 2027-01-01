"""8c.7: Lần gọi AI gom theo lượt, lấy đủ lần gọi cũ hơn mốc 500, lỗi chưa xử lý đứng đầu."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest

from app.storage import create_book, create_chapter, open_database
from tests.test_book_overview import _setup_authed_client
from tests.test_ui_ai_calls_8b4 import REPO_ROOT, _get_json, _run_node


class _Seed:
    """Sách có sẵn hai chương; ghi thẳng lượt viết và lần gọi vào DB tạm, đọc lại qua API thật."""

    def __init__(self, tmp_path: Path) -> None:
        self.client, self.db_path, _ = _setup_authed_client(tmp_path)
        self.minute = 0
        with closing(open_database(self.db_path)) as conn:
            self.book = create_book(conn, title="Bến sông")["id"]
            self.ch = [create_chapter(conn, self.book, t)["id"] for t in ("Qua đò", "Lên đê")]
            conn.commit()

    def write(self, *calls, run=None) -> int | None:
        """calls: (vai, chương hay None, lần thử, loại lỗi). run: (chương, trạng thái, bước hỏng) mở lượt mới, số là lượt đã có."""
        with closing(open_database(self.db_path)) as conn:
            if isinstance(run, tuple):
                run = conn.execute(
                    "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
                    "VALUES (?, '', ?, ?, '', '2026-12-20T08:00:00+07:00')",
                    run,
                ).lastrowid
            for role, chapter_id, attempt, kind in calls:
                self.minute += 1
                conn.execute(
                    "INSERT INTO writing_step (book_id, writing_run_id, chapter_id, role, input_json, output_text, "
                    "input_tokens, output_tokens, elapsed_ms, attempt_index, error, error_kind, created_at) "
                    "VALUES (?, ?, ?, ?, '{}', 'x', 10, 5, 1000, ?, ?, ?, ?)",
                    (
                        self.book, run, chapter_id, role, attempt, "hỏng" if kind else "", kind,
                        f"2026-12-20T{8 + self.minute // 60:02d}:{self.minute % 60:02d}:00+07:00",
                    ),
                )
            conn.commit()
        return run

    def fetch(self, **params) -> list[dict]:
        query = "&".join(f"{k}={v}" for k, v in params.items())
        return _get_json(self.client, f"/api/writing_steps?{query}")

    def fetch_all(self) -> list[dict]:
        found: list[dict] = []
        while page := self.fetch(book_id=self.book, **({"before_id": found[-1]["id"]} if found else {})):
            assert not found or page[0]["id"] < found[-1]["id"], "trang sau lặp lại lần gọi đã có"
            found += page
        return found

    def payload(self) -> dict:
        return {
            "book": self.book,
            "ch": self.ch,
            "steps": self.fetch_all(),
            "overview": _get_json(self.client, f"/api/books/{self.book}/overview"),
            "usage": _get_json(self.client, f"/api/books/{self.book}/token_usage"),
        }


# Máy chủ giả trả đúng khuôn máy chủ thật: mới trước, tối đa 500, chỉ lấy mã nhỏ hơn before_id
_SETUP = (
    "const REPO = " + repr(REPO_ROOT.as_posix()) + ";"
    + r"""
const asked = [], fail = new Set();
let waitOlder = null;
const h = createHarness({ repoRoot: REPO, onFetch: async (url) => {
  const u = new URL(url, 'http://x');
  if (u.pathname.endsWith('/overview')) return { body: data.overview };
  if (u.pathname.endsWith('/token_usage')) return { body: data.usage };
  if (u.pathname === '/api/writing_steps') {
    asked.push(u.search);
    const before = u.searchParams.get('before_id');
    if (before && waitOlder) await waitOlder;
    if (before && fail.has('older')) return { ok: false, status: 500, body: { detail: 'hỏng', code: 'er_unknown' } };
    return { body: data.steps.filter((s) => !before || s.id < Number(before)).slice(0, 500) };
  }
  const id = /\/api\/writing_steps\/(\d+)$/.exec(u.pathname);
  if (id) return { body: { ...data.steps.find((s) => s.id === Number(id[1])), ...(data.detail || {}) } };
  return { body: [] };
} });
const wait = () => new Promise((r) => setTimeout(r, 10));
const open = async (chapter = null) => { await h.ctx.renderBookAiCallsScreen(h.root, data.book, chapter); await wait(); };
const runs = () => h.root.querySelectorAll('.ai-run-h').map((b) => ({
  name: b.querySelector('b').textContent, meta: (b.querySelector('small') || { textContent: '' }).textContent,
  state: b.querySelector('.ai-run-state').textContent, count: parseInt((b.querySelector('small') || { textContent: '0' }).textContent, 10),
  isOpen: b.getAttribute('aria-expanded') === 'true',
}));
// getElementById của trang giả còn nhớ nút đã gỡ, nên tìm từ gốc
const moreButton = () => h.root.querySelector('#ai-more');
const more = async () => { moreButton().click(); await wait(); };
const set = async (id, change) => { const el = h.doc.getElementById(id); change(el); el.dispatchEvent('change'); await wait(); };
const openErrors = () => h.root.querySelectorAll('.kt-fail').map((el) => el.textContent);
const next = () => h.root.querySelector('.next-text').textContent;
const show = (value) => { console.log(JSON.stringify(value)); process.exit(0); };
"""
)


def _run(seed: _Seed, script: str, **extra) -> dict:
    return _run_node(_SETUP + script, {**seed.payload(), **extra})


def _fill(seed: _Seed, count: int) -> None:
    """Nhiều việc nhỏ không gắn chương."""
    seed.write(*[("plan_unit", None, 1, None)] * count)


def test_before_id_walks_every_page(tmp_path: Path) -> None:
    seed = _Seed(tmp_path)
    ch1, ch2 = seed.ch
    seed.write(*[("draft", ch1, 1, None)] * 300, run=(ch1, "done", None))
    _fill(seed, 700)
    seed.write(*[("outline", ch2, 1, None)] * 120, run=(ch2, "done", None))

    first = seed.fetch(book_id=seed.book)
    ids = [s["id"] for s in first]
    assert len(ids) == 500 and ids == sorted(ids, reverse=True)
    # Lần gọi mới chen vào giữa hai lần tải thì trang sau không đổi
    before = seed.fetch(book_id=seed.book, before_id=ids[-1])
    seed.write(("draft", ch1, 1, None))
    assert seed.fetch(book_id=seed.book, before_id=ids[-1]) == before

    everything = [s["id"] for s in seed.fetch_all()]
    assert len(everything) == len(set(everything)) == 1121
    usage = _get_json(seed.client, f"/api/books/{seed.book}/token_usage")
    assert usage["total"]["call_count"] == 1121

    oldest = [s["id"] for s in seed.fetch(chapter_id=ch1, before_id=100)]
    assert oldest == list(range(99, 0, -1))
    assert seed.fetch(book_id=seed.book, before_id=1) == []
    assert seed.client.get("/api/writing_steps?before_id=x").status_code == 422


def test_calls_are_grouped_into_runs(tmp_path: Path) -> None:
    """Việc khác chen giữa một lượt; lần thử lại nằm chung lượt; mỗi lần bấm là một lượt riêng."""
    seed = _Seed(tmp_path)
    ch1, ch2 = seed.ch
    run = seed.write(("outline", ch1, 1, None), run=(ch1, "done", None))
    seed.write(("summarize", ch2, 1, "invalid_json"), ("plan_unit", None, 1, "server_error"))
    seed.write(("summarize", ch2, 2, None), ("plan_unit", None, 2, None))
    seed.write(("update_state", ch2, 1, None))
    seed.write(("draft", ch1, 1, None), ("update_state", ch1, 1, None), run=run)
    seed.write(("summarize", ch2, 1, None), ("update_state", ch2, 1, None))
    seed.write(("refine", ch2, 1, None), ("refine", ch2, 2, None), ("refine", ch2, 1, None))
    seed.write(("plan_unit", None, 1, None), ("consolidate", None, 1, None), ("update_state", ch2, 1, None))
    out = _run(
        seed,
        """
        await open();
        const all = runs();
        h.root.querySelectorAll('.ai-run-h').at(-1).click();
        const rows = h.root.querySelectorAll('.ai-run tbody tr').map((r) => r.children.slice(1, 3).map((c) => c.textContent));
        show({ all, rows, days: h.root.querySelectorAll('.ai-sec h2').map((x) => x.textContent) });
        """,
    )
    assert [(r["name"], r["count"]) for r in out["all"]] == [
        ("Cập nhật sổ truyện chương 2", 1),
        ("Gộp hồi", 1),
        ("Chia chặng", 1),
        ("Sửa văn lại chương 2", 1),
        ("Sửa văn lại chương 2", 2),
        ("Lưu lại biên niên chương 2", 2),
        ("Viết chương 1", 3),
        ("Lưu lại biên niên chương 2", 3),
        ("Chia chặng", 2),
    ]
    assert out["all"][7]["meta"] == "3 lần gọi, 1 lần lỗi, 3,0 giây, gửi đi 30, nhận về 15 token"
    assert {r["state"] for r in out["all"]} == {"Đã xong"}
    assert [r[0] for r in out["rows"]] == ["Chia chặng", "Chia chặng"]
    assert out["rows"][1][1] == "Gọi lại, rồi đạt"
    assert out["days"] == ["20/12/2026"]


def test_run_across_the_500_mark_and_no_call_is_missed(tmp_path: Path) -> None:
    seed = _Seed(tmp_path)
    ch1, ch2 = seed.ch
    _fill(seed, 530)
    run = seed.write(("outline", ch1, 1, None), ("outline", ch1, 2, None), run=(ch1, "done", None))
    _fill(seed, 495)
    seed.write(("brief", ch1, 1, None), ("draft", ch1, 1, None), ("update_state", ch1, 1, None), run=run)
    seed.write(("outline", ch2, 1, None), run=(ch2, "awaiting_outline_approval", None))
    out = _run(
        seed,
        """
        const seen = [];
        const render = h.root.replaceChildren.bind(h.root);
        h.root.replaceChildren = (...n) => { render(...n); seen.push((runs().find((r) => r.name === 'Viết chương 1') || {}).meta); };
        await open();
        const first = { asked: [...asked], shown: runs().slice(0, 2), length: runs().length };
        const steps = [];
        while (moreButton()) { await more(); steps.push(asked.length); }
        show({ first, seen, steps, total: runs().reduce((a, r) => a + r.count, 0), length: runs().length, asked });
        """,
    )
    assert out["first"]["shown"][0]["state"] == "Chờ bạn duyệt dàn ý"
    assert out["first"]["shown"][1]["count"] == 5
    # Chưa tải đủ thì chưa nói số, tuyệt đối không nói số thiếu
    assert [m for m in out["seen"] if m] and all("5 lần gọi" in m for m in out["seen"] if m)
    assert "" in out["seen"]
    assert out["first"]["length"] == 20 and len(out["first"]["asked"]) == 2
    assert out["total"] == 1031
    assert out["length"] == 1027
    assert len(out["asked"]) == 3
    assert all("chapter_id" not in q for q in out["asked"])


def test_retry_cut_at_the_500_mark_is_joined(tmp_path: Path) -> None:
    """Lần thử lại đứng ngay đầu trang mới thì lần trước nó nằm ở trang cũ, hai lần vẫn là một lượt."""
    seed = _Seed(tmp_path)
    seed.write(("setting_suggest", None, 1, "server_error"), ("setting_suggest", None, 2, None))
    _fill(seed, 499)
    out = _run(
        seed,
        """
        const seen = new Set();
        const render = h.root.replaceChildren.bind(h.root);
        const note = () => runs().filter((r) => r.name === 'Gợi ý bối cảnh').forEach((r) => seen.add(r.count));
        h.root.replaceChildren = (...n) => { render(...n); note(); };
        await open();
        while (moreButton()) await more();
        show({ last: runs().at(-1), seen: [...seen] });
        """,
    )
    assert (out["last"]["name"], out["last"]["count"]) == ("Gợi ý bối cảnh", 2)
    # 0 là lúc chưa nói số; không lúc nào được nói 1
    assert 1 not in out["seen"]


def test_filters_reach_old_calls(tmp_path: Path) -> None:
    seed = _Seed(tmp_path)
    ch1, ch2 = seed.ch
    seed.write(("outline", ch1, 1, None), ("draft", ch1, 1, "network_error"), ("draft", ch1, 2, None), run=(ch1, "done", None))
    _fill(seed, 520)
    seed.write(("outline", ch2, 1, None), run=(ch2, "done", None))
    out = _run(
        seed,
        """
        await open();
        const out = { start: asked.length };
        await set('ai-only-errors', (el) => { el.checked = true; });
        out.errors = [runs(), h.root.querySelectorAll('.ai-run tbody tr').length, asked.length];
        out.focus = (h.doc.getElementById('ai-only-errors').focus(), await set('ai-only-errors', (el) => { el.checked = false; }), h.doc.activeElement === h.doc.getElementById('ai-only-errors'));
        const options = h.doc.getElementById('ai-chapter').children.map((o) => o.textContent);
        await set('ai-chapter', (el) => { el.value = 'outside'; });
        out.outside = [...new Set(runs().map((r) => r.name))];
        await set('ai-chapter', (el) => { el.value = String(data.ch[1]); });
        out.second = runs().map((r) => r.name);
        out.noMore = !moreButton();
        await set('ai-only-errors', (el) => { el.checked = true; });
        out.none = h.root.textContent.includes('Không có lần gọi nào bị lỗi.');
        await open(data.ch[0]);
        out.direct = runs();
        show({ ...out, options });
        """,
    )
    assert out["start"] == 1
    assert [r["name"] for r in out["errors"][0]] == ["Viết chương 1"]
    assert out["errors"][0][0]["count"] == 3 and out["errors"][1:] == [1, 2]
    assert out["focus"] is True
    assert out["options"] == ["Mọi chương", "Chương 2", "Chương 1", "Việc ngoài chương"]
    assert out["outside"] == ["Chia chặng"]
    assert out["second"] == ["Viết chương 2"] and out["noMore"] and out["none"]
    assert [(r["name"], r["isOpen"]) for r in out["direct"]] == [("Viết chương 1", True)]


def test_old_pages_fail_then_retry(tmp_path: Path) -> None:
    seed = _Seed(tmp_path)
    run = seed.write(("outline", seed.ch[0], 1, None), run=(seed.ch[0], "done", None))
    _fill(seed, 505)
    seed.write(("draft", seed.ch[0], 1, None), run=run)
    out = _run(
        seed,
        """
        fail.add('older');
        await open();
        const broken = [runs()[0].meta, Boolean(h.root.querySelector('.msg')), runs().length, asked.length];
        fail.clear();
        await more();
        show({ broken, fixed: [runs()[0].count, Boolean(h.root.querySelector('.msg')), runs().length] });
        """,
    )
    assert out["broken"] == ["", True, 20, 2]
    assert out["fixed"] == [2, False, 20]


def test_slow_old_page_does_not_hold_the_screen(tmp_path: Path) -> None:
    """Phần cũ tải chậm thì màn vẫn mở xong, để bấm sang màn khác đi được ngay; tải xong thì tự hiện đủ."""
    seed = _Seed(tmp_path)
    run = seed.write(("outline", seed.ch[0], 1, None), run=(seed.ch[0], "done", None))
    _fill(seed, 505)
    seed.write(("draft", seed.ch[0], 1, None), run=run)
    out = _run(
        seed,
        """
        let release;
        waitOlder = new Promise((r) => { release = r; });
        let opened = false;
        h.ctx.renderBookAiCallsScreen(h.root, data.book, String(data.ch[0])).then(() => { opened = true; });
        await wait();
        const early = [opened, runs().length, runs()[0].meta, asked.length];
        release();
        await wait();
        show({ early, late: [runs()[0].count, runs()[0].isOpen] });
        """,
    )
    assert out["early"] == [True, 1, "", 2]
    assert out["late"] == [2, True]


@pytest.mark.parametrize("locked", [False, True])
def test_open_errors_come_first(tmp_path: Path, locked: bool) -> None:
    """Chương đang lỗi nằm ở phần cũ hơn mốc 500 vẫn có lý do; chương bị khóa thì không báo."""
    seed = _Seed(tmp_path)
    ch1, ch2 = seed.ch
    seed.write(("outline", ch1, 1, None), ("draft", ch1, 1, "stream_gap_timeout"), run=(ch1, "error", "drafting"))
    _fill(seed, 510)
    seed.write(("outline", ch2, 1, "server_error"), run=(ch2, "done", None))
    seed.write(("outline", ch2, 1, None), run=(ch2, "done", None))
    out = _run(
        seed,
        """
        for (const list of [data.overview.chapters]) list[0].middle_locked = data.locked;
        await open();
        const boxes = openErrors();
        const buttons = h.root.querySelectorAll('.kt-fail button').map((b) => b.textContent);
        const nextButtons = h.root.querySelectorAll('.next button').length;
        if (boxes.length) h.root.querySelector('.kt-fail button').click();
        const goes = h.navigated.at(-1) || '';
        h.doc.getElementById('ai-tab-cost').click();
        const costNext = h.root.querySelectorAll('.next button').map((b) => b.textContent);
        show({ boxes, buttons, nextButtons, goes, costNext, next: next() });
        """,
        locked=locked,
    )
    if locked:
        assert out["boxes"] == [] and "Không có lần gọi nào đang lỗi" in out["next"]
        return
    assert len(out["boxes"]) == 1
    assert out["boxes"][0].startswith("Viết chương 1 dừng ở bước Viết chương, lúc ")
    assert "AI ngừng gửi chữ giữa chừng" in out["boxes"][0] and "Chạy tiếp" in out["boxes"][0]
    assert out["buttons"] == ["Về trang viết", "Chi tiết lần gọi"]
    assert out["nextButtons"] == 0 and out["costNext"] == ["Về trang viết"]
    assert out["goes"] == f"#/chapters/{ch1}/edit"


@pytest.mark.parametrize(
    ("calls", "waiting", "shown"),
    [
        ([(1, "empty_response")], True, True),
        ([(1, "empty_response")], False, False),
        ([(1, "empty_response"), (2, None)], True, False),
        ([(1, "empty_response"), (1, None)], True, False),
        ([(1, None), (1, "invalid_json"), (2, "invalid_json")], True, True),
    ],
)
def test_failed_consolidation_is_an_open_error(tmp_path: Path, calls: list, waiting: bool, shown: bool) -> None:
    seed = _Seed(tmp_path)
    seed.write(*[("consolidate", None, attempt, kind) for attempt, kind in calls])
    _fill(seed, 510)
    out = _run(
        seed,
        """
        if (data.waiting) data.overview.waiting_items.push({ kind: 'act_consolidation_needed', act_number: 1 });
        await open();
        const boxes = openErrors();
        if (boxes.length) h.root.querySelector('.kt-fail button').click();
        show({ boxes, next: next(), goes: h.navigated.at(-1) || '' });
        """,
        waiting=waiting,
    )
    assert len(out["boxes"]) == int(shown)
    if shown:
        assert "Gộp hồi dừng ở bước Gộp hồi" in out["boxes"][0] and "Mở Tổng quan để chạy lại" in out["boxes"][0]
        assert "Gộp hồi dừng" in out["next"]
        assert out["goes"] == f"#/books/{seed.book}"
    else:
        assert "Không có lần gọi nào đang lỗi" in out["next"]


@pytest.mark.parametrize("waiting", [False, True])
def test_consolidation_error_is_dropped_once_the_act_is_done(tmp_path: Path, waiting: bool) -> None:
    seed = _Seed(tmp_path)
    seed.write(("consolidate", None, 1, "empty_response"))
    out = _run(
        seed,
        """
        if (data.waiting) data.overview.waiting_items.push({ kind: 'act_consolidation_needed', act_number: 1 });
        await open();
        show({ boxes: openErrors().length, states: runs().map((r) => r.state) });
        """,
        waiting=waiting,
    )
    assert out == {"boxes": int(waiting), "states": ["Dừng vì lỗi"]}


def test_refresh_reads_every_new_call(tmp_path: Path) -> None:
    """Hơn 500 lần gọi mới giữa hai lần làm mới thì đoạn giữa không bị bỏ qua."""
    seed = _Seed(tmp_path)
    _fill(seed, 5)
    seed.write(("outline", seed.ch[0], 1, None), run=(seed.ch[0], "drafting", None))
    before = seed.payload()
    _fill(seed, 1100)
    out = _run_node(
        _SETUP
        + """
        let refresh = null;
        h.ctx._watchWritingRuns = (_isStale, onChange) => { refresh = onChange; };
        await open();
        Object.assign(data, data.later);
        await refresh();
        while (moreButton()) await more();
        show(runs().reduce((a, r) => a + r.count, 0));
        """,
        {**before, "later": seed.payload()},
    )
    assert out == 1106


def test_running_step_and_refresh(tmp_path: Path) -> None:
    """Lượt đang viết có dòng "Đang nhận chữ"; làm mới thì gộp thêm lần gọi mới, không đóng lượt đang mở, không mất phần cũ."""
    seed = _Seed(tmp_path)
    ch1 = seed.ch[0]
    _fill(seed, 505)
    seed.write(("outline", ch1, 1, None), run=(ch1, "drafting", None))
    _fill(seed, 1)  # việc khác xong sau đó vẫn không đẩy lượt đang chạy xuống
    before = seed.payload()
    with closing(open_database(seed.db_path)) as conn:
        run = conn.execute("SELECT id FROM writing_run").fetchone()[0]
        conn.execute("UPDATE writing_run SET status = 'refining' WHERE id = ?", (run,))
        conn.commit()
    seed.write(("draft", ch1, 1, None), run=run)
    out = _run_node(
        _SETUP
        + """
        let refresh = null;
        h.ctx._watchWritingRuns = (_isStale, onChange) => { refresh = onChange; };
        const rows = () => h.root.querySelectorAll('.ai-run tbody tr').map((r) => r.children[2].textContent);
        await open();
        while (moreButton()) await more();
        const first = [runs()[0], rows(), runs().length];
        Object.assign(data, data.later);
        await refresh();
        show({ first, then: [runs()[0], rows(), runs().length] });
        """,
        {**before, "later": seed.payload()},
    )
    first, then = out["first"], out["then"]
    assert first[0]["state"] == then[0]["state"] == "Đang chạy"
    assert first[0]["isOpen"] and then[0]["isOpen"]
    assert first[1] == ["Đạt", "Đang nhận chữ"] and then[1] == ["Đạt", "Đạt"]
    assert (first[0]["count"], then[0]["count"]) == (1, 2)
    assert first[2] == then[2] == 507


def test_empty_book_and_cost_table(tmp_path: Path) -> None:
    seed = _Seed(tmp_path)
    empty = _run(seed, "await open(); show([h.root.textContent, h.root.querySelectorAll('.tab').length]);")
    assert "Mỗi lần app gọi AI cho sách này" in empty[0] and empty[1] == 0

    seed.write(("outline", seed.ch[0], 1, None), run=(seed.ch[0], "done", None))
    _fill(seed, 3)
    out = _run(
        seed,
        """
        await open();
        h.doc.getElementById('ai-tab-cost').click();
        show(h.root.querySelectorAll('.ai-cost').map((t) => t.querySelectorAll('tbody tr').map((r) => [
          ...r.children.slice(0, 2).map((c) => c.textContent), r.querySelector('rect').getAttribute('width')])));
        """,
    )
    assert out[1] == [["1 · Qua đò", "1", "33.3%"], ["Việc ngoài chương", "3", "100.0%"]]
    assert sorted(int(r[1]) for r in out[0]) == [1, 3]


def test_detail_sheet_joins_retries_and_copies(tmp_path: Path) -> None:
    seed = _Seed(tmp_path)
    seed.write(("plan_unit", None, 1, "server_error"), ("plan_unit", None, 2, None), ("plan_unit", None, 1, None))
    out = _run(
        seed,
        """
        const copied = [];
        h.ctx.navigator.clipboard.writeText = async (t) => { copied.push(t); };
        await open();
        h.root.querySelectorAll('.ai-run-h').at(-1).click();
        h.root.querySelectorAll('.ai-run tbody button')[0].click();
        await wait();
        const sheet = h.doc.getElementById('ui-drawer');
        const chain = sheet.querySelectorAll('.chain li').length;
        const text = sheet.textContent;
        for (const b of sheet.querySelectorAll('button')) if (b.textContent === 'Chép') b.click();
        await wait();
        // Mở thẳng, không biết lượt nào: không được đoán
        await h.ctx.openAiCallDetailDrawer(data.steps[0].id);
        show({ chain, text, copied, alone: sheet.querySelectorAll('.chain li').length });
        """,
        detail={
            "input_json": {"messages": [{"role": "user", "content": "Chia giúp"}], "params": {}},
            "output_text": "Ba chặng",
        },
    )
    assert out["chain"] == 2 and out["alone"] == 0
    assert out["copied"] == ["Người dùng: Chia giúp", "Ba chặng"]
    assert "20/12/2026" in out["text"]
