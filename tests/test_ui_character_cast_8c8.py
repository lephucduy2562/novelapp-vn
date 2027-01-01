"""GĐ8c 8c.8 lượt 4: màn Cả dàn và Thùng rác. Vai đang sửa không mất, đường dẫn cũ dẫn đúng chỗ."""
from __future__ import annotations

from contextlib import closing
import json

import pytest

from app.storage import create_chapter, open_database, save_chapter_content
from tests.test_ui_character_area_8b5 import (  # noqa: F401
    _area_node,
    _character_area_book,
    _character_area_responses,
)
from tests.test_ui_character_card_8c8 import _DESK_JS

_CAST_JS = _DESK_JS + r"""
const choose=(id,role)=>{const n=root.querySelector('#ca-role-'+id+'-'+role); n.checked=true; n.dispatchEvent('change');};
const roles=()=>Object.fromEntries(root.querySelectorAll('.ca-roles input').filter(n=>n.checked).map(n=>[n.id.split('-')[2],n.value]));
const remind=()=>root.querySelector('#ca-cast-remind').textContent;
const nextText=()=>visibleText(root.querySelector('.next'));
const {ngoc,minh,tho}=data.ids;
"""


def _node(client, seed, js, **kwargs):
    return _area_node(client, seed, _CAST_JS + js, **kwargs)


def _cast(focus=(), may_appear=(), absent=()):
    return {"focus": list(focus), "may_appear": list(may_appear), "absent": list(absent)}


def _acts(db_path, seed, *acts, chapters=1, written=1):
    """Dựng lại các hồi: mỗi hồi là (số chương đã tạo, số chương dự kiến, danh sách vai, trạng thái)."""
    book = seed["book_id"]
    with closing(open_database(db_path)) as conn:
        first = conn.execute("SELECT id, parent_id FROM plot_unit WHERE book_id=? AND level='act'", (book,)).fetchone()
        ids = [first[0]]
        for _ in acts[1:]:
            ids.append(conn.execute("INSERT INTO plot_unit(book_id,parent_id,level) VALUES (?,?,'act')",
                                    (book, first[1])).lastrowid)
        for number in range(2, chapters + 1):
            chapter = create_chapter(conn, book, f"Qua sông {number}")
            if number <= written:
                save_chapter_content(conn, chapter["id"], "Mưa vẫn rơi.")
        done = 0
        for unit, (made, planned, cast, status) in zip(ids, acts):
            conn.execute("UPDATE plot_unit SET title='',planned_chapters=?,cast_json=?,status=? WHERE id=?",
                         (planned, json.dumps(cast), status, unit))
            conn.execute("UPDATE chapter SET plot_unit_id=? WHERE book_id=? AND number>? AND number<=?",
                         (unit, book, done, done + made))
            done += made
        conn.execute("UPDATE chapter SET plot_unit_id=NULL WHERE book_id=? AND number>?", (book, done))
        conn.commit()
    return ids


def test_old_routes_open_the_right_act(_character_area_book):
    client, db_path, seed = _character_area_book
    ngoc = seed["ngoc"]["id"]
    _acts(db_path, seed, (3, 3, _cast(), "closed"), (2, 4, _cast([ngoc]), "active"), (0, 5, _cast(), "planned"),
          chapters=5, written=4)
    js = r"""
const seen=[];
for (const parts of [['acts'],['presence'],['cast','2'],['cast','99'],['cast','x']]) {
  h.win.location.hash='#/world/characters/'+parts.join('/');
  await render(parts);
  seen.push([parts.join('/'),h.win.location.hash.replace('#/world/characters/',''),
    root.querySelector('.ca-cast .tab[aria-current]').textContent]);
}
console.log(JSON.stringify(seen));
"""
    assert _node(client, seed, js) == [
        ["acts", "cast/3", "Hồi 3"], ["presence", "cast", "Cả sách"], ["cast/2", "cast/2", "Hồi 2"],
        ["cast/99", "cast", "Cả sách"], ["cast/x", "cast", "Cả sách"]]
    with closing(open_database(db_path)) as conn:
        conn.execute("UPDATE plot_unit SET cast_json=? WHERE book_id=? AND status='planned'",
                     (json.dumps(_cast([ngoc])), seed["book_id"]))
        conn.commit()
    # Không hồi nào chờ thì mở hồi đang viết
    assert _node(client, seed, js)[0] == ["acts", "cast/2", "Hồi 2"]


@pytest.mark.parametrize(("made", "planned", "written", "act", "first"), [
    (6, 8, 4, 1, 5),   # hồi đang viết dở
    (3, 3, 3, 2, 4),   # hồi sau chưa viết
    (3, 3, 2, 2, 4),   # hồi sau, hồi trước còn chương chưa viết
])
def test_every_reminder_names_the_same_chapter(_character_area_book, made, planned, written, act, first):
    client, db_path, seed = _character_area_book
    ngoc = seed["ngoc"]["id"]
    _acts(db_path, seed, (made, planned, _cast([ngoc] if act == 2 else []), "active"), (0, 5, _cast(), "planned"),
          chapters=made, written=written)
    out = _node(client, seed, r"""
await render(['cast']);
const whole=nextText();
await render(['cast',String(data.act)]);
const one=nextText(), note=visibleText(root.querySelector('.ca-cast-h'));
await click('Lập danh sách hồi '+data.act);
const editing=nextText();
console.log(JSON.stringify([whole,one,note,editing,
  ctx._charActStart(vm.runInContext('_charScreen',ctx),data.act)]));
""".replace("data.act", str(act)))
    assert out.pop() == first
    assert all(f"chương {first}" in words for words in out), out


def test_roles_survive_failed_save_and_redraw_and_leaving_asks(_character_area_book):
    client, db_path, seed = _character_area_book
    ids = {name: seed[name]["id"] for name in ("ngoc", "minh", "tho")}
    [first, second] = _acts(db_path, seed, (1, 3, _cast([ids["ngoc"]], [ids["minh"]]), "active"), (0, 3, _cast(), "planned"))
    url = f"/api/plot_units/{second}"
    before = _character_area_responses(client, seed["book_id"])
    body = {"cast_json": _cast([ids["minh"]], [], [ids["tho"]])}
    saved = client.put(url, json=body)
    assert saved.status_code == 200
    after = _character_area_responses(client, seed["book_id"])
    out = _node(client, seed, r"""
await render(['cast','2']);
await click('Lập danh sách hồi 2');
const clean=await leave(true);
await render(['cast','2']);
await click('Lập danh sách hồi 2');
const warned=remind();
choose(minh,'focus'); choose(tho,'absent');
const calm=remind();
const stay=await leave(true);
await click('Lưu danh sách hồi 2');
const failed={roles:roles(),error:root.querySelector('.ca-cast-h .f-error')?.textContent || ''};
await render(['cast','2']);
const redrawn=roles();
input(root,'#ca-cast-search','ngoc');
await click('Lưu danh sách hồi 2');
const done={asked:(await leave(true)).asked,editing:!!root.querySelector('.ca-roles'),
  summary:root.querySelectorAll('.ca-role-sum dd').map(n=>n.textContent)};
await click(messages.cast_edit.title);
await click(ctx._uiGetMessage('vh_copy',{prev:1}).title);
const copied=roles();
const go=await leave(false);
await render(['cast','2']);
console.log(JSON.stringify({clean,warned,calm,stay,failed,redrawn,done,copied,go,after:!!root.querySelector('.ca-roles'),writes}));
""", responses=before, writes={f"PUT {url}": [
        {"status": 500, "body": {"detail": "Lỗi giả"}},
        {"status": 200, "body": saved.json(), "after": after}]})
    chosen = {str(ids["ngoc"]): "none", str(ids["minh"]): "focus", str(ids["tho"]): "absent"}
    assert out["clean"] == {"asked": "", "left": True}
    assert "Chưa có ai trọng tâm." in out["warned"] and out["calm"] == ""
    assert "Danh sách hồi 2 chưa lưu" in out["stay"]["asked"] and out["stay"]["left"] is False
    assert out["failed"]["roles"] == out["redrawn"] == chosen
    assert "Chưa lưu được danh sách hồi 2" in out["failed"]["error"]
    # Gói gửi đi giống màn Vai trong hồi cũ ở 6fe9a97, kể cả khi ô tìm đang lọc bớt hàng
    assert out["writes"] == [{"url": url, "method": "PUT", "body": body}] * 2
    assert out["done"] == {"asked": "", "editing": False, "summary": ["Minh", "Không có ai", "Ông Thợ", "Ngọc"]}
    assert out["copied"] == {str(ids["ngoc"]): "focus", str(ids["minh"]): "may_appear", str(ids["tho"]): "none"}
    assert out["go"]["left"] is True and out["after"] is False


def test_saves_without_focus_and_keeps_choice_made_while_saving(_character_area_book):
    client, db_path, seed = _character_area_book
    ids = {name: seed[name]["id"] for name in ("ngoc", "minh", "tho")}
    # Danh sách cũ lỡ xếp người kể vào Vắng mặt thì lưu lại thành Chưa xếp, như app cũ
    [act] = _acts(db_path, seed, (1, 3, _cast([], [], [ids["ngoc"]]), "active"))
    url = f"/api/plot_units/{act}"
    before = _character_area_responses(client, seed["book_id"])
    body = {"cast_json": _cast([], [ids["minh"], ids["tho"]])}
    saved = client.put(url, json=body)
    assert saved.status_code == 200
    after = _character_area_responses(client, seed["book_id"])
    out = _node(client, seed, r"""
await render(['cast','1']);
await click('Lập danh sách hồi 1');
choose(tho,'may_appear'); choose(minh,'may_appear');
const warned=remind();
button('Lưu danh sách hồi 1').click();
choose(tho,'focus');
await tick(); await tick();
console.log(JSON.stringify({warned,writes,roles:roles(),asked:(await leave(true)).asked}));
""", responses=before, writes={f"PUT {url}": {"status": 200, "body": saved.json(), "after": after}})
    assert "Vẫn lưu được" in out["warned"]
    assert out["writes"] == [{"url": url, "method": "PUT", "body": body}]
    assert out["roles"] == {str(ids["ngoc"]): "none", str(ids["minh"]): "may_appear", str(ids["tho"]): "focus"}
    assert "hồi 1 chưa lưu" in out["asked"]


def test_card_button_starts_editing_the_waiting_act(_character_area_book):
    client, _, seed = _character_area_book
    profile = {"core_json": {"identity": "Người chở đò", "knowledge_voice": "Nói chậm rãi."}}
    assert client.put(f"/api/characters/{seed['ngoc']['id']}", json=profile).status_code == 200
    out = _node(client, seed, r"""
await render([ngoc]);
const rule=next.at(-1);
await click('Lập danh sách hồi 1');
const to=navigated.at(-1);
await render(['cast','1']);
const editing=next.at(-1).id;
await click('Thôi');
await render([ngoc]);
await render(['cast','1']);
console.log(JSON.stringify({rule,to,editing,later:next.at(-1).id}));
""")
    assert out["rule"]["id"] == "act_without_cast"
    assert out["to"].endswith("#/world/characters/cast/1")
    # Chỉ lần mở từ nút ấy mới vào thẳng phần sửa
    assert out["editing"] == "editing" and out["later"] == "cast_missing"


def test_long_act_timeline_and_unassigned_chapters(_character_area_book):
    client, db_path, seed = _character_area_book
    ngoc = seed["ngoc"]["id"]
    _acts(db_path, seed, (50, 52, _cast([ngoc]), "active"), chapters=54, written=30)
    out = _node(client, seed, r"""
const heads=()=>root.querySelectorAll('thead th').slice(2).map(t=>Number(t.textContent));
await render(['cast','1']);
const pages=[heads()];
root.querySelector('#ca-page--1').click(); await tick(); pages.unshift(heads());
const first=root.querySelector('#ca-page--1').disabled;
root.querySelector('#ca-page-1').click(); await tick(); root.querySelector('#ca-page-1').click(); await tick(); pages.push(heads());
const last=root.querySelector('#ca-page-1').disabled;
root.querySelector('#ca-cast-'+ngoc).click(); await tick();
const story=visibleText(root.querySelector('.ca-tl-box'));
await render(['cast','0']);
const loose={heads:heads(),edit:!!root.querySelector('#ca-cast-edit'),title:root.querySelector('.ca-cast h2').textContent};
await render(['cast']);
const row=root.querySelector('#ca-cast-'+ngoc).parentElement.parentElement;
console.log(JSON.stringify({pages,first,last,story,loose,tabs:root.querySelectorAll('.ca-cast .tab').map(n=>n.textContent),
  cells:row.querySelectorAll('td').map(visibleText)}));
""")
    assert [n for page in out["pages"] for n in page] == list(range(1, 51)) + [55, 56]
    assert out["first"] is True and out["last"] is True
    assert "Có mặt ở 1 trong 30 chương đã viết; trọng tâm của hồi 1" in out["story"]
    assert "Đọc chương 1" in out["story"] and "Chương 2 đến 30Không có mặt (29 chương)" in out["story"]
    assert out["loose"] == {"heads": [51, 52, 53, 54], "edit": False, "title": "Chưa xếp"}
    assert out["tabs"] == ["Cả sách", "Hồi 1", "Chưa xếp"]
    assert out["cells"][0].startswith("1/30trọng tâm") and "mới có mặt ở 1 trong 30" in out["cells"][0]
    assert out["cells"][-1] == "1/30"


def test_same_title_acts_keep_their_numbers(_character_area_book):
    client, db_path, seed = _character_area_book
    ids = _acts(db_path, seed, (1, 1, _cast(), "closed"), (0, 2, _cast(), "active"))
    with closing(open_database(db_path)) as conn:
        conn.execute("UPDATE plot_unit SET title='Hồi 1' WHERE id IN (?,?)", ids)
        conn.commit()
    out = _node(client, seed, r"""
await render(['cast']);
console.log(JSON.stringify(root.querySelectorAll('thead .ca-act').map(n=>n.textContent)));
""")
    assert out == ["Hồi 1", "Hồi 2"]


def test_trash_keeps_person_when_restore_or_purge_fails(_character_area_book):
    client, _, seed = _character_area_book
    minh = seed["minh"]["id"]
    assert client.delete(f"/api/characters/{minh}").status_code == 204
    out = _node(client, seed, r"""
await render(['trash']);
const back=button(messages.trash_char_back.title);
await click('Lấy lại');
await click('Xóa hẳn…');
await click('Xóa hẳn',dialog);
const rows=root.querySelectorAll('.ca-trash-list li').length, title=root.querySelector('.ca-trash h2').textContent;
back.click(); await tick();
console.log(JSON.stringify({rows,title,to:navigated.at(-1),writes,toasts:h.toasts.map(t=>t.msg)}));
""", writes={f"POST /api/characters/{minh}/{action}": {"status": 500, "body": {"detail": "Lỗi giả"}}
            for action in ("undelete", "purge")})
    assert out["rows"] == 1 and out["title"].startswith("1 người trong thùng rác")
    assert out["to"].endswith("#/world/characters") and not any("Đã" in t for t in out["toasts"]), out["toasts"]
    assert [w["url"].rsplit("/", 1)[1] for w in out["writes"]] == ["undelete", "purge"]


def test_plot_buttons_open_the_act_they_belong_to(_character_area_book):
    client, db_path, seed = _character_area_book
    ngoc = seed["ngoc"]["id"]
    ids = _acts(db_path, seed, (3, 3, _cast([ngoc]), "active"), (1, 4, _cast(), "planned"), (0, 5, _cast(), "planned"),
                chapters=4, written=2)
    book = f"/api/books/{seed['book_id']}"
    out = _node(client, seed, r"""
for (const rel of ['plot_units.js','plot_ledger.js'])
  vm.runInContext(fs.readFileSync(path.join(data.repoRoot,'web','js',rel),'utf8'),ctx,{filename:rel});
const plot='#/world/plot_units';
// Lịch sử trình duyệt giả: sang màn thì thêm một mục, đổi địa chỉ tại chỗ thì thay mục đang đứng
let stack=[];
ctx.navigateTo=hash=>{stack.push(hash);h.win.location.hash=hash;};
h.win.history.replaceState=(_s,_t,hash)=>{stack[stack.length-1]=hash;h.win.location.hash=hash;};
const units=data.responses[data.writes.book+'/plot_units'];
const openPlot=async()=>{
  stack=[plot];h.win.location.hash=plot;
  await ctx.renderPlotUnitsSubsection(root,{id:data.bookId});
  await tick();
  for (const id of data.writes.ids) {
    const row=root.querySelector('#act-'+id);
    if (!row.classList.contains('is-open')) row.querySelector('button').click();
  }
  await tick();
};
const seen=[];
for (const [label,id] of data.writes.clicks) {
  await openPlot();
  await click(label,root.querySelector('#act-'+id));
  const to=stack.at(-1);
  await render(to.split('/').slice(3));
  const act=root.querySelector('.ca-cast .tab[aria-current]').textContent;
  const depth=stack.length;
  stack.pop();
  seen.push([label,to,act,depth,stack.at(-1)]);
}
const odd=[];
for (const number of [0,null,undefined,'']) {
  units.find(u=>u.id===data.writes.ids[1]).act_number=number;
  for (const label of ['Sửa ở Vai trong hồi','Lập danh sách vai']) {
    await openPlot();
    await click(label,root.querySelector('#act-'+data.writes.ids[1]));
    odd.push(stack.at(-1));
  }
}
console.log(JSON.stringify({seen,odd}));
""", extra_paths=[book, f"{book}/plot_threads", f"{book}/foreshadows",
                     *(f"/api/plot_units/{unit['id']}/plan_suggestion" for unit in client.get(f"{book}/plot_units").json())],
        writes={"book": book, "ids": ids, "clicks": [
            ["Sửa ở Vai trong hồi", ids[0]], ["Sửa ở Vai trong hồi", ids[1]], ["Sửa ở Vai trong hồi", ids[2]],
            ["Lập danh sách vai", ids[1]], ["Lập danh sách vai", ids[2]]]})
    base, plot = "#/world/characters/cast/", "#/world/plot_units"
    assert out["seen"] == [
        ["Sửa ở Vai trong hồi", base + "1", "Hồi 1", 2, plot], ["Sửa ở Vai trong hồi", base + "2", "Hồi 2", 2, plot],
        ["Sửa ở Vai trong hồi", base + "3", "Hồi 3", 2, plot], ["Lập danh sách vai", base + "2", "Hồi 2", 2, plot],
        ["Lập danh sách vai", base + "3", "Hồi 3", 2, plot]]
    assert out["odd"] == ["#/world/characters/acts"] * 8
