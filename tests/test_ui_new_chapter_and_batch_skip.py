"""Nút Chương mới ở trang viết và chọn nhiều chỗ để bỏ qua một lần ở trang Kiểm tra."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_fixes_8b11 import _HARNESS
from tests.test_ui_writing_8b6 import _run_node, _seed_server_data


@pytest.mark.parametrize("run_status", ["", "drafting"])
def test_new_chapter_menu_ignores_open_findings(tmp_path: Path, run_status: str) -> None:
    """Còn lỗi chưa xem vẫn mở được hộp viết chương; chỉ khóa khi có lượt viết chưa xong."""
    out = _run_node(
        _HARNESS
        + r"""
        replies[OPEN] = __DATA__.ch1Findings;
        const run = __DATA__.runStatus ? makeRun(C2, 2, __DATA__.runStatus) : null;
        replies['/api/writing_runs'] = run ? [run] : [];
        setLedger({ summarized_chapter_version_id: V2 }, { work_count: 3, has_pending_bundle: false });
        patchChapter(C2, { writing_run: run });
        await go(`#/chapters/${C1}/edit`);
        await wait(1);
        pick('Chương mới').click();
        await h.flush(8);
        const items = h.doc.getElementById('ui-menu').querySelectorAll('button');
        const labels = items.map((n) => n.textContent);
        const locked = items[0].getAttribute('aria-disabled') === 'true';
        if (!locked) items[0].click();
        await h.flush(8);
        console.log(JSON.stringify({ labels, locked, dialog: !h.doc.getElementById('ui-dialog')?.hidden && !!h.doc.getElementById('run-start-dir') }));
        """,
        {**_seed_server_data(tmp_path), "runStatus": run_status},
    )
    assert out["labels"][0].startswith("AI viết chương ")
    assert out["labels"][1] == "Tạo chương trống"
    assert ("chưa xong" in out["labels"][0]) is bool(run_status)
    assert out["locked"] is bool(run_status)
    assert out["dialog"] is not bool(run_status)


def test_select_all_findings_and_skip_once(tmp_path: Path) -> None:
    """Chọn tất cả rồi bỏ một ô: chỉ các chỗ còn chọn được gửi đi, và chỉ khi bấm nút bỏ qua."""
    out = _run_node(
        _HARNESS
        + r"""
        const all = replies[`/api/chapters/${C1}/findings`] = __DATA__.ch1Findings;
        await go(`#/chapters/${C1}/findings`);
        const boxes = () => h.appRoot.querySelectorAll('.kt-row input').filter((n) => n.type === 'checkbox');
        const sent = [];
        const callApi = h.ctx.callApi;
        h.ctx.callApi = async (url, o = {}) => {
          if (o.method === 'PUT' && url.startsWith('/api/findings/')) { sent.push([url, o.body.status]); return {}; }
          return callApi(url, o);
        };
        h.doc.getElementById('kt-pick-many').click();
        const pickAll = h.doc.getElementById('kt-pick-all');
        pickAll.checked = true;
        pickAll.dispatchEvent({ type: 'change' });
        const checked = boxes().filter((b) => b.checked).length;
        const box = boxes()[0];
        box.checked = false;
        box.dispatchEvent({ type: 'change' });
        const before = sent.length;
        const label = button('Bỏ qua ' + (all.length - 1)).textContent;
        button('Bỏ qua ' + (all.length - 1)).click();
        await h.flush(24);
        console.log(JSON.stringify({ total: all.length, boxes: checked, before, label, sent }));
        """,
        _seed_server_data(tmp_path),
    )
    assert out["total"] >= 3 and out["boxes"] == out["total"]
    assert out["before"] == 0
    assert out["label"] == f"Bỏ qua {out['total'] - 1} chỗ"
    assert len({url for url, _ in out["sent"]}) == len(out["sent"]) == out["total"] - 1
    assert {status for _, status in out["sent"]} == {"dismissed"}


def test_skip_and_undo_stop_midway_keep_screen_and_undo_right(tmp_path: Path) -> None:
    """Hỏng giữa chừng: chỗ đã bỏ qua vẫn hoàn tác được; hoàn tác hỏng thì màn vẫn nạp lại số thật."""
    out = _run_node(
        _HARNESS
        + r"""
        const url = `/api/chapters/${C1}/findings`;
        const all = replies[url] = __DATA__.ch1Findings;
        await go(`#/chapters/${C1}/findings`);
        const sent = [];
        const toasts = [];
        let left = 2;
        let loads = 0;
        const { callApi, showToast } = h.ctx;
        h.ctx.showToast = (text, opts) => { if (opts?.onUndo) toasts.push([text, opts]); showToast(text, opts); };
        h.ctx.callApi = async (u, o = {}) => {
          if (o.method === 'PUT' && u.startsWith('/api/findings/')) {
            if (left-- <= 0) throw new Error('hỏng');
            sent.push([Number(u.split('/').pop()), o.body.status]);
            return {};
          }
          if (u === url) loads += 1;
          return callApi(u, o);
        };
        h.doc.getElementById('kt-pick-many').click();
        const pickAll = h.doc.getElementById('kt-pick-all');
        pickAll.checked = true;
        pickAll.dispatchEvent({ type: 'change' });
        button('Bỏ qua ' + all.length).click();
        await h.flush(24);
        const skipped = sent.splice(0);
        const label = toasts[0][0];
        left = 1;
        loads = 0;
        await toasts[0][1].onUndo();
        await h.flush(24);
        console.log(JSON.stringify({ skipped, label, undone: sent, loads, toasts: toasts.length }));
        """,
        _seed_server_data(tmp_path),
    )
    assert [status for _, status in out["skipped"]] == ["dismissed", "dismissed"]
    assert out["label"] == "Đã bỏ qua 2 chỗ."
    assert out["undone"] == [[out["skipped"][0][0], "open"]]
    assert out["loads"] >= 1
    assert out["toasts"] == 1
