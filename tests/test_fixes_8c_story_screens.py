"""GĐ8c, sửa lỗi nhỏ phần 4b: Nhân vật, Thế giới, Cốt truyện, Biên niên, Thiết lập."""

from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path

import pytest

from app.storage import open_database
from app.world import delete_character
from tests import test_ui_plot_threads_8c9 as threads_ui
from tests.test_card_suggest import _sample_ai_card_payload
from tests.test_fixes_8c_text_loss import _text
from tests.test_ui_character_area_8b5 import (  # noqa: F401
    _area_node,
    _character_area_book,
    _character_area_responses,
)
from tests.test_ui_character_cast_8c8 import _acts, _cast
from tests.test_ui_character_card_8c8 import _DESK_JS
from tests.test_ui_save_safety import _run_ui_case


def _node(client, seed, js, **kwargs):
    return _area_node(client, seed, _DESK_JS + js, **kwargs)


def test_trashed_person_still_tells_written_chapters(_character_area_book) -> None:
    """Dòng 46: người trong thùng rác vẫn có số chương từng có mặt; bảng Cả dàn thì không tính họ."""
    client, db_path, seed = _character_area_book
    person = seed["ngoc"]["id"]
    usage = f"/api/characters/{person}/usage"
    before = client.get(usage).json()["written_chapter_numbers"]
    with closing(open_database(db_path)) as conn:
        delete_character(conn, person)
    presence = client.get(f"/api/books/{seed['book_id']}/character_presence").json()
    assert before and client.get(usage).json()["written_chapter_numbers"] == before
    assert all(mark["character_id"] != person for mark in presence["marks"])


def test_address_follows_the_person_on_screen(_character_area_book) -> None:
    """Dòng 53: người trong đường dẫn không còn thì đường dẫn theo người đang hiện."""
    client, _, seed = _character_area_book
    out = _node(client, seed, r"""
await render(['999999','relations']);
const onScreen=vm.runInContext('_charScreen.person.id',ctx);
console.log(JSON.stringify({shown:onScreen,hash:h.win.location.hash}));
""")
    assert out["hash"] == f"#/world/characters/{out['shown']}"


def test_keyboard_stays_at_pager_and_tab(_character_area_book) -> None:
    """Dòng 57, 63: hết trang thì con trỏ sang nút bên kia; đổi thẻ con thì con trỏ ở thẻ vừa bấm."""
    client, db_path, seed = _character_area_book
    _acts(db_path, seed, (50, 52, _cast([seed["ngoc"]["id"]]), "active"), chapters=54, written=30)
    out = _node(client, seed, r"""
const at=()=>doc.activeElement?.id;
await render(['cast','1']);
for (let i=0;i<5 && !root.querySelector('#ca-page--1').disabled;i++) {
  root.querySelector('#ca-page--1').focus(); root.querySelector('#ca-page--1').click(); await tick();
}
const page=at();
await render([data.ids.ngoc,'now']);
root.querySelector('#ca-tab-profile').click(); await tick();
await render([data.ids.ngoc,'profile']);
console.log(JSON.stringify({page,tab:at()}));
""")
    assert out == {"page": "ca-page-1", "tab": "ca-tab-profile"}


def test_moving_a_thread_skips_hidden_neighbours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dòng 69: Đưa xuống bỏ qua tuyến đã xong đứng xen giữa; nhóm Cần để ý thì nói vì sao không đổi được."""
    threads_ui._run(tmp_path, monkeypatch, "null", r"""
  await check('bỏ qua tuyến đã xong', async c => {
    set(thread(1, { position: 1 }), thread(2, { position: 2, status: 'done' }), thread(3, { position: 3 }));
    c.write = () => ({ id: 1 });
    await c.threads(); await press(line(1).querySelector('button'));
    await menuOf(c, 1, 'Đưa xuống');
    assert.deepStrictEqual(clone(c.writes.map(w => w.body)), [{ position: 3 }]);
  });
  await check('nhóm Cần để ý', async c => {
    set(thread(1, { position: 1 }), thread(2, { position: 2 }));
    healthState.dormant = [{ plot_thread_id: 1, title: 'Tuyến 1', level: 'sub', rest_chapters: 9 }];
    await c.threads(); await press(line(1).querySelector('button'));
    line(1).querySelectorAll('button').find(b => b.dataset.act === 'th-menu').click();
    assert.ok(c.menu.find(m => m.label === 'Đưa xuống').disabledReason.includes('Cần để ý'));
  });
""")


def _history(script: str):
    return _run_ui_case(
        "const h = createHarness({ files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/world.js', 'web/js/world_history.js'] });"
        + script
    )


def test_history_marks_only_the_changed_words() -> None:
    """Dòng 75, 76: hai chỗ sửa xa nhau thì phần giữa không bị tính là đổi; dòng tóm tắt cho thấy chỗ sửa."""
    out = _history(
        """
        const was = 'Tiệm mở cửa từ bảy giờ sáng đến chín giờ tối, trừ ngày giỗ.';
        const now = 'Tiệm mở cửa từ tám giờ sáng đến chín giờ tối, trừ ngày Tết.';
        const parts = h.ctx._whDiffWords(was, now);
        console.log(JSON.stringify({
          changed: parts.filter((p) => !p.same).map((p) => [p.before, p.after]),
          whole: [parts.map((p) => p.before).join('') === was, parts.map((p) => p.after).join('') === now],
          line: h.ctx._whFirstChangeText(was, now),
          together: h.ctx._whDiffWords('một hai ba', 'một bốn năm').filter((p) => !p.same).length,
        }));
        """
    )
    assert out == {
        "changed": [["bảy", "tám"], ["giỗ.", "Tết."]],
        "whole": [True, True],
        "line": '"… mở cửa từ bảy giờ sáng đến …" → "… mở cửa từ tám giờ sáng đến …", và 1 chỗ khác',
        "together": 1,
    }


def test_back_and_reload_return_to_the_same_settings(tmp_path: Path) -> None:
    """Dòng 83, 85: mục lịch sử nhớ đang ở phần của sách hay phần chung."""
    out = _text(
        tmp_path,
        """
        const seen = [];
        const win = h.ctx.window;
        h.ctx._renderMatchedRoute = async () => seen.push(vm.runInContext('_currentRailMode', h.ctx));
        const open = async (hash, state) => {
          win.history.state = state; win.location.hash = hash; await new Promise((r) => setTimeout(r, 20));
        };
        h.ctx._setRailMode('global');
        await open('#/presets/ready', { railMode: 'book' });
        await open('#/presets/style', { railMode: 'global' });
        await open('#/settings', null);
        console.log(JSON.stringify(seen));
        """,
    )
    assert out == ["book", "global", "global"]


def test_avoid_pair_ignores_letter_case(_character_area_book) -> None:
    """Dòng 90: "Khẽ cười" và "khẽ cười" là một cặp, cả khi thêm lẫn khi sửa."""
    client, _, seed = _character_area_book
    book = seed["book_id"]
    url = f"/api/books/{book}/style_avoid_pairs"
    first = client.post(url, json={"avoid_text": "Khẽ cười", "prefer_text": "cười nhẹ"}).json()
    again = client.post(url, json={"avoid_text": "khẽ cười", "prefer_text": "mỉm cười"}).json()
    assert again["id"] == first["id"] and again["prefer_text"] == "mỉm cười"
    other = client.post(url, json={"avoid_text": "nhếch mép", "prefer_text": "cười"}).json()
    client.put(f"/api/style_avoid_pairs/{other['id']}", json={"avoid_text": "KHẼ CƯỜI"})
    assert len(client.get(url).json()) == 1


def test_missing_bond_is_told_when_nothing_to_suggest(_character_area_book) -> None:
    """Dòng 101: không có gợi ý xưng hô vì chưa ghi quan hệ thì hộp nói cần ghi gì."""
    client, _, seed = _character_area_book
    out = _node(client, seed, r"""
const box=data=>ctx._buildAddressSuggestionBox({data,onUse(){}})?.textContent || '';
console.log(JSON.stringify([box({suggestions:[],missing_bond_role:true}),box({suggestions:[],missing_bond_role:false})]));
""")
    assert "Quan hệ và vai vế" in out[0] and out[1] == ""


def test_merge_lists_what_was_dropped(_character_area_book) -> None:
    """Dòng 100: gộp xong có mục trùng thì kể ra, bấm nút mới sang thẻ của người nhận."""
    client, _, seed = _character_area_book
    out = _node(client, seed, r"""
let went='';
ctx.navigateTo=to=>{went=to;};
ctx._charMergeDone('An','Bình',7,[{message:'Câu một.'},{message:'Câu một.'},{message:'Câu hai.'}]);
const lines=dialog.querySelectorAll('li').map(n=>n.textContent), early=went;
await click('Mở thẻ của Bình',dialog);
console.log(JSON.stringify({lines,early,went}));
""")
    assert out == {"lines": ["Câu một.", "Câu hai."], "early": "", "went": "#/world/characters/7"}


def test_design_shows_what_is_wrong_under_each_field(_character_area_book) -> None:
    """Dòng 99: đề xuất có chữ không phải tiếng Việt thì lời nhắc nằm ngay dưới ô ấy."""
    client, db_path, seed = _character_area_book
    design = dict(_sample_ai_card_payload(), created_at="2020-01-01T00:00:00Z")
    design["options"][0]["fields"]["identity"] += " 你好"
    with closing(open_database(db_path)) as conn:
        conn.execute(
            "UPDATE character SET last_card_suggestion_json=? WHERE id=?",
            (json.dumps(design), seed["ngoc"]["id"]),
        )
        conn.commit()
    out = _node(client, seed, r"""
await render([data.ids.ngoc,'design']);
console.log(JSON.stringify(root.querySelectorAll('.ca-note').map(n=>n.textContent)));
""")
    assert any("你好" in note for note in out)
