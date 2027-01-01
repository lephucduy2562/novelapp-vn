"""GĐ8c 8c.8 lượt 1: thẻ của một người. Chữ đang gõ không mất, việc của một dòng chỉ hiện khi bấm."""
from __future__ import annotations

from contextlib import closing
import json

from app.storage import create_chapter, open_database, save_chapter_content
from app.world import create_character, create_character_goal, create_state_row
from tests.test_ui_character_area_8b5 import (  # noqa: F401
    _area_node,
    _character_area_book,
    _character_area_responses,
)

_DESK_JS = r"""
const tick = () => new Promise(r=>setTimeout(r,30));
const leave = async stay => {
  const guard = vm.runInContext('_beforeLeaveGuard',ctx);
  const result = guard('#/shelf');
  await tick();
  const asked = dialog.hidden ? '' : dialog.textContent;
  if (asked) await click(stay ? messages.edit_stay.title : messages.edit_leave.title,dialog);
  return {asked,left:await result};
};
const line = words => root.querySelectorAll('.ca-line').find(n=>n.textContent.includes(words));
const field = key => root.querySelectorAll('.fb').find(n=>n.dataset.key===key);
const typed = key => field(key)?.querySelector('textarea')?.value;
"""


def _node(client, seed, js, **kwargs):
    return _area_node(client, seed, _DESK_JS + js, **kwargs)


def _state(db_path, seed, value, **more):
    with closing(open_database(db_path)) as conn:
        return create_state_row(conn, seed["book_id"], {"subject_character_id": seed["ngoc"]["id"],
                                                        "attr_key": "mood", "value": value, **more})


def _proposal(db_path, seed, person, kind, payload):
    with closing(open_database(db_path)) as conn:
        pid = conn.execute(
            "INSERT INTO proposal(book_id,chapter_version_id,kind,character_id,payload_json,status,created_at) "
            "SELECT book_id,current_chapter_version_id,?,?,?,'pending','2026-01-01' FROM chapter WHERE id=?",
            (kind, seed[person]["id"], json.dumps(payload), seed["ch1"]["id"])).lastrowid
        conn.commit()
        return pid


def test_typed_text_survives_redraw_and_leaving_asks(_character_area_book):
    client, db_path, seed = _character_area_book
    person = seed["ngoc"]["id"]
    path = f"/api/characters/{person}"
    assert client.put(path, json={"core_json": {"identity": "Lái đò"}}).status_code == 200
    out = _node(client, seed, r"""
await render([data.ids.ngoc,'profile']);
const clean=await leave(true);
await click('Sửa',field('identity'));
const untouched=await leave(true);
await render([data.ids.ngoc,'profile']);
await click('Sửa',field('identity'));
input(field('identity'),'textarea','Lái đò đêm');
root.querySelector('.ca-todo').querySelector('button').click();
await tick();
const two=root.querySelectorAll('.fb').filter(n=>n.querySelector('textarea')).length;
await render([data.ids.ngoc,'profile']);
const kept=typed('identity');
const stay=await leave(true);
const still=typed('identity');
const rule=root.querySelector('.next').dataset.ruleId;
const go=await leave(false);
await render([data.ids.ngoc,'profile']);
console.log(JSON.stringify({clean,untouched,two,kept,stay,still,rule,go,after:typed('identity') ?? null,writes}));
""")
    assert out["clean"] == {"asked": "", "left": True}
    assert out["untouched"] == {"asked": "", "left": True}
    assert out["two"] == 2
    assert out["kept"] == out["still"] == "Lái đò đêm"
    assert "Bỏ chữ đang sửa?" in out["stay"]["asked"] and out["stay"]["left"] is False
    assert out["rule"] == "editing"
    assert out["go"]["left"] is True and out["after"] is None
    assert out["writes"] == []


def test_goal_text_survives_pin_and_failed_save(_character_area_book):
    client, db_path, seed = _character_area_book
    person = seed["ngoc"]["id"]
    row = _state(db_path, seed, "Bồn chồn")
    pin = f"/api/state_rows/{row['id']}"
    goals = f"/api/characters/{person}/character_goals"
    before = _character_area_responses(client, seed["book_id"])
    pinned = client.put(pin, json={"pinned": 1})
    after = _character_area_responses(client, seed["book_id"])
    saved = client.post(goals, json={"content": "Tìm em trai", "opened_chapter_number": 1})
    assert saved.status_code == 201
    out = _node(client, seed, r"""
await render([data.ids.ngoc]);
await click(messages.goal_add_button.title);
input(root,'#ca-goal','Tìm em trai');
line('Bồn chồn').querySelector('.ca-line-h').click();
await tick();
const about=visibleText(line('Bồn chồn'));
await click(messages.char_pin_action.title,line('Bồn chồn'));
const kept=root.querySelector('#ca-goal').value;
const tag=visibleText(line('Bồn chồn')).includes(messages.char_pinned_tag.title);
const asked=(await leave(true)).asked;
await click(messages.goal_save_button.title);
const failed=root.querySelector('#ca-goal').value;
await click(messages.goal_save_button.title);
console.log(JSON.stringify({about,kept,tag,asked,failed,open:!!root.querySelector('#ca-goal'),writes,after:(await leave(true)).asked}));
""", responses=before, writes={
        f"PUT {pin}": {"body": pinned.json(), "after": after},
        f"POST {goals}": [{"status": 500, "body": {"detail": "hỏng"}}, {"status": 201, "body": saved.json()}],
    })
    assert "Bạn ghi dòng này" in out["about"]
    assert out["tag"] and out["kept"] == out["failed"] == "Tìm em trai"
    assert "Bỏ chữ vừa gõ?" in out["asked"]
    assert not out["open"] and out["after"] == ""
    assert [w["body"] for w in out["writes"]] == [
        {"pinned": 1}] + [{"content": "Tìm em trai", "opened_chapter_number": 1}] * 2


def test_saving_one_field_keeps_the_other_and_failure_keeps_both(_character_area_book):
    client, _, seed = _character_area_book
    path = f"/api/characters/{seed['ngoc']['id']}"
    assert client.put(path, json={"core_json": {"identity": "Lái đò", "appearance": "Áo nâu"},
                                  "notes": "Nhớ nối với chương 3"}).status_code == 200
    before = _character_area_responses(client, seed["book_id"])
    saved = client.put(path, json={"notes": "Ghi chú mới"})
    after = _character_area_responses(client, seed["book_id"])
    out = _node(client, seed, r"""
await render([data.ids.ngoc,'profile']);
await click('Sửa',field('appearance'));
input(field('appearance'),'textarea','Áo chàm');
await click('Sửa',field('notes'));
input(field('notes'),'textarea','Ghi chú mới');
await click('Lưu',field('notes'));
const failed=[typed('appearance'),typed('notes')];
await click('Lưu',field('notes'));
console.log(JSON.stringify({failed,left:typed('appearance'),notes:typed('notes') ?? null,text:visibleText(field('notes')),writes}));
""", responses=before, writes={f"PUT {path}": [{"status": 500, "body": {"detail": "hỏng"}},
                                               {"body": saved.json(), "after": after}]})
    assert out["failed"] == ["Áo chàm", "Ghi chú mới"]
    assert out["left"] == "Áo chàm" and out["notes"] is None and "Ghi chú mới" in out["text"]
    assert [w["body"] for w in out["writes"]] == [{"notes": "Ghi chú mới"}] * 2


def test_core_draft_edits_survive_redraw(_character_area_book):
    client, db_path, seed = _character_area_book
    pid = _proposal(db_path, seed, "minh", "core_draft", {"fields": {"identity": "Người chèo đò"}})
    out = _node(client, seed, r"""
await render([data.ids.minh,'profile']);
const clean=(await leave(true)).asked;
await render([data.ids.minh,'profile']);
input(root,'#ca-draft-identity','Người chèo đò thuê');
await render([data.ids.minh,'profile']);
const kept=root.querySelector('#ca-draft-identity').value;
const asked=(await leave(true)).asked;
input(root,'#ca-draft-identity','Người chèo đò');
const back=(await leave(true)).asked;
await render([data.ids.minh,'profile']);
input(root,'#ca-draft-identity','Người chèo đò thuê');
await click('Lưu hồ sơ');
console.log(JSON.stringify({clean,kept,asked,back,writes}));
""", writes={f"POST /api/proposals/{pid}/accept": {"body": {}}})
    assert out["clean"] == out["back"] == ""
    assert out["kept"] == "Người chèo đò thuê" and "Bỏ chữ đang sửa?" in out["asked"]
    assert out["writes"][0]["body"] == {"fields": {"identity": "Người chèo đò thuê"}}


def test_dialog_text_asks_before_closing_and_saves_same_body(_character_area_book):
    client, db_path, seed = _character_area_book
    row = _state(db_path, seed, "Bồn chồn")
    url = f"/api/characters/{seed['ngoc']['id']}/state_rows"
    out = _node(client, seed, r"""
await render([data.ids.ngoc]);
line('Bồn chồn').querySelector('.ca-line-h').click();
await tick();
await click('Sửa',line('Bồn chồn'));
const words=input(dialog,'textarea','Yên lòng');
dialog.querySelector('.dlg-b').querySelector('.ca-stack').dispatchEvent({type:'input',target:words}); // khung thử không nổi sự kiện lên
ctx._uiRequestCloseDialog();
await tick();
const confirm=doc.getElementById('ui-confirm-dialog');
const asked=confirm.textContent;
await click(messages.edit_stay.title,confirm);
const kept=dialog.querySelector('textarea').value;
await click(ctx._uiGetMessage('from_button',{next:2}).title,dialog);
console.log(JSON.stringify({asked,kept,writes,hidden:dialog.hidden,left:(await leave(true)).asked}));
""", writes={f"POST {url}": {"status": 201, "body": {}}})
    assert "Bỏ chữ vừa gõ?" in out["asked"] and out["kept"] == "Yên lòng"
    assert out["writes"] == [{"url": url, "method": "POST",
                              "body": {"attr_key": "mood", "value": "Yên lòng", "replaces_state_row_id": row["id"]}}]
    assert out["hidden"] and out["left"] == ""


def test_act_reminder_uses_the_later_of_act_start_and_next_chapter(_character_area_book):
    client, _, seed = _character_area_book
    out = _node(client, seed, r"""
const start=(latest,act)=>ctx._charActStart({latest,overview:{plot_units:act ? [act] : []}},2);
const act=(chapters,planned=[])=>({act_number:2,chapters:chapters.map(number=>({number})),planned_chapter_numbers:planned});
console.log(JSON.stringify([start(12,act([10,11,12,13])),start(8,act([],[11,12])),start(20,act([10,11])),
  start(8,act([])),start(0,act([],[1])),start(3,null)]));
""")
    assert out == [13, 11, 21, 9, 1, 4]


def test_past_view_hides_new_people_and_names_everywhere(_character_area_book):
    client, db_path, seed = _character_area_book
    person = seed["ngoc"]["id"]
    with closing(open_database(db_path)) as conn:
        chapter = create_chapter(conn, seed["book_id"], "Chương hai")
        save_chapter_content(conn, chapter["id"], "Ngọc về.")
        create_character(conn, seed["book_id"], {"name": "Kẻ đến sau", "tier": "main"})
        create_character_goal(conn, person, {"content": "Mục tiêu cũ", "opened_chapter_number": 1})
    _state(db_path, seed, "Bồn chồn", from_chapter_number=1)
    out = _node(client, seed, r"""
await render([data.ids.ngoc,'as_of','1']);
const now=text(), labels=buttons().map(b=>b.textContent);
const search=!!root.querySelector('.ca-list');
console.log(JSON.stringify({now,labels,search,lines:root.querySelectorAll('.ca-line-h').length}));
""")
    assert "Kẻ đến sau" not in out["now"] and not out["search"]
    assert "Bồn chồn" in out["now"] and "Mục tiêu cũ" in out["now"]
    assert out["lines"] == 0
    assert set(out["labels"]) <= {"Từng người", "Cả dàn", "i", "", "Lịch sử sửa",
                                  "Về lúc này", "Lúc này", "Hồ sơ", "Quan hệ và xưng hô"}, out["labels"]


def test_ask_ai_menu_and_waiting_line(_character_area_book):
    client, db_path, seed = _character_area_book
    _proposal(db_path, seed, "ngoc", "core_change", {"field": "identity", "to": "Giữ đèn"})
    out = _node(client, seed, r"""
await render([data.ids.ngoc]);
const waiting=root.querySelector('.ca-waiting');
const quiet=waiting.hidden, rule=root.querySelector('.next').dataset.ruleId;
await click(messages.goal_add_button.title);
const shownNow=!root.querySelector('.ca-waiting').hidden;
await click(messages.ask_ai.title);
const items=buttons(menu).map(b=>b.textContent);
await render([data.ids.tho]);
await click(messages.ask_ai.title);
const extra=buttons(menu).map(b=>({label:b.textContent,locked:b.getAttribute('aria-disabled')==='true'}));
console.log(JSON.stringify({quiet,rule,shownNow,items,extra}));
""")
    assert out["quiet"] and out["rule"] == "open_has_proposals"
    assert out["shownNow"] is True
    assert out["items"][0] == "Đề xuất của AI1 chỗ đang chờ bạn xem."
    assert [item["locked"] for item in out["extra"]] == [True, True]


def test_design_fills_fields_without_saving(_character_area_book):
    from tests.test_card_suggest import _sample_ai_card_payload

    client, db_path, seed = _character_area_book
    with closing(open_database(db_path)) as conn:
        design = dict(_sample_ai_card_payload(), created_at="2020-01-01T00:00:00Z")
        conn.execute("UPDATE character SET last_card_suggestion_json=? WHERE id=?",
                     (json.dumps(design), seed["ngoc"]["id"]))
        conn.commit()
    out = _node(client, seed, r"""
await render([data.ids.ngoc]);
await click(messages.ask_ai.title);
await click(messages.cs_last_menu.title+messages.char_ai_last.title,menu);
await render([data.ids.ngoc,'design']);
await click(ctx._uiGetMessage('cs_apply_option',{k:1}).title);
const failed=h.toasts.map(t=>t.msg);
const filled=root.querySelectorAll('.fb').filter(n=>n.querySelector('textarea')).length;
console.log(JSON.stringify({failed,filled,first:typed('identity'),writes,hash:h.win.location.hash,asked:(await leave(true)).asked}));
""")
    assert out["hash"].endswith("/profile")
    assert out["filled"] >= 1, out
    assert out["first"] == design["options"][0]["fields"]["identity"]
    assert out["writes"] == [] and "Bỏ chữ đang sửa?" in out["asked"]


def test_tabs_bring_back_typed_text_without_asking(_character_area_book):
    client, db_path, seed = _character_area_book
    assert client.put(f"/api/characters/{seed['ngoc']['id']}", json={"core_json": {"identity": "Lái đò"}}).status_code == 200
    assert client.post(f"/api/books/{seed['book_id']}/address_terms", json={
        "speaker_character_id": seed["ngoc"]["id"], "listener_character_id": seed["minh"]["id"],
        "self_term": "chị", "listener_term": "em"}).status_code == 201
    _proposal(db_path, seed, "ngoc", "core_change", {"field": "appearance", "to": "Áo nâu"})
    out = _node(client, seed, r"""
const ask=doc.getElementById('ui-confirm-dialog');
const fromAi=async label=>{await click('Nhờ AI');
  menu.querySelectorAll('button').find(b=>b.textContent.startsWith(label)).click();await tick();};
const tab=async label=>{await click(label,root.querySelector('.tabs'));
  return [h.win.location.hash.split('/').pop(),navigated.length,!!ask && !ask.hidden];};
await render([data.ids.ngoc,'profile']);
await click('Sửa',field('identity'));
input(field('identity'),'textarea','Lái đò đêm');
await fromAi('Đề xuất của AI');
const away=typed('identity') ?? null;
const back=[await tab('Hồ sơ'),typed('identity')];
await fromAi(messages.char_ai_design.title);
const again=[await tab('Hồ sơ'),typed('identity')];
const asked=[(await leave(true)).asked,(await leave(false)).left];

await render([data.ids.ngoc]);
await click(messages.goal_add_button.title);
input(root,'#ca-goal','Tìm em trai');
await fromAi('Đề xuất của AI');
const goal=[await tab('Lúc này'),root.querySelector('#ca-goal').value];
await tab('Quan hệ và xưng hô');
await openRow(data.ids.minh);
const row=h.win.location.hash.split('/').slice(-2).join('/');
const closed=[await tab('Quan hệ và xưng hô'),!!root.querySelector('.ca-rel-b')];
await leave(false);
await render([data.ids.ngoc]);
await tab('Hồ sơ');
console.log(JSON.stringify({away,back,again,asked,goal,row,closed,clean:navigated}));
""")
    assert out["away"] is None
    assert out["back"] == out["again"] == [["profile", 0, False], "Lái đò đêm"]
    assert "Bỏ chữ đang sửa?" in out["asked"][0] and out["asked"][1] is True
    assert out["goal"] == [["now", 0, False], "Tìm em trai"]
    assert out["row"] == f"relations/{seed['minh']['id']}"
    assert out["closed"] == [["relations", 0, False], False]
    assert out["clean"] == [f"#/world/characters/{seed['ngoc']['id']}/profile"]


def test_add_person_dialog_keeps_both_forms_when_switching(_character_area_book):
    client, _, seed = _character_area_book
    url = f"/api/books/{seed['book_id']}/characters"
    out = _node(client, seed, r"""
const lift='Nâng người thoáng qua', add='Người mới';
const selects=()=>dialog.querySelectorAll('select');
const pick=(node,value)=>{node.value=value;node.dispatchEvent('change');};
const main=()=>dialog.querySelectorAll('.btn-primary')[0].textContent;
await render([]);
await click('Thêm nhân vật');
pick(selects()[0],'support');
pick(selects()[1],'female');
const boxes=dialog.querySelectorAll('input');
boxes[1].value='31';
input(dialog,'textarea','Bán nước đầu bến');
input(dialog,'input','Ngọc');
const before=[main(),visibleText(dialog).includes('Sách đã có Ngọc')];
await click(lift,dialog);
const liftMain=main();
pick(selects()[1],'main');
await click(add,dialog);
const kept=[...dialog.querySelectorAll('input').map(n=>n.value),dialog.querySelector('textarea').value,...selects().map(n=>n.value)];
const after=[main(),visibleText(dialog).includes('Sách đã có Ngọc')];
await click(lift,dialog);
const rank=selects()[1].value;
await click(add,dialog);
input(dialog,'input','Lan');
await click(messages.add_create.title,dialog);
console.log(JSON.stringify({before,liftMain,after,kept,rank,writes}));
""", writes={f"POST {url}": {"status": 201, "body": {"id": 99}}})
    assert out["before"] == out["after"] == ["Vẫn tạo người mới", True]
    assert out["liftMain"] == "Nâng hạng và mở thẻ"
    assert out["kept"] == ["Ngọc", "31", "Bán nước đầu bến", "support", "female"]
    assert out["rank"] == "main"
    assert out["writes"] == [{"url": url, "method": "POST", "body": {
        "name": "Lan", "tier": "support", "gender": "female", "age": 31,
        "core_json": {"identity": "Bán nước đầu bến"}}}]


def test_add_person_tabs_wait_while_saving(_character_area_book):
    client, _, seed = _character_area_book
    url = f"/api/books/{seed['book_id']}/characters"
    out = _node(client, seed, r"""
let done;
data.writes={['POST '+data.writes.url]:new Promise(r=>{done=r;})};
await render([]);
await click('Thêm nhân vật');
input(dialog,'input','Lan');
await click(messages.add_create.title,dialog);
await click('Nâng người thoáng qua',dialog);
await click('Người mới',dialog);
await click(messages.add_create.title,dialog);
const sent=writes.length;
done({status:500,body:{detail:'hỏng'}});
await tick();
const kept=[dialog.hidden,dialog.querySelector('input').value];
await click('Nâng người thoáng qua',dialog);
console.log(JSON.stringify({sent,kept,lift:dialog.querySelectorAll('input').length}));
""", writes={"url": url})
    assert out == {"sent": 1, "kept": [False, "Lan"], "lift": 0}


def test_saved_but_reload_failed_never_writes_twice(_character_area_book):
    client, _, seed = _character_area_book
    person = f"/api/characters/{seed['ngoc']['id']}"
    people = f"/api/books/{seed['book_id']}/characters"
    before = _character_area_responses(client, seed["book_id"])
    # Máy chủ đã ghi, nhưng lần tải lại ngay sau đó thiếu một phần nên hỏng
    broken = {k: v for k, v in before.items() if not k.endswith("/character_presence")}
    saved = {"status": 201, "body": {"id": 99}, "after": broken}
    out = _node(client, seed, r"""
const before=data.responses;
// Bấm Lưu, rồi bấm lần nữa nếu nút ấy vẫn còn
const twice=async(label,node)=>{
  await click(label,node);
  const errors=h.toasts.filter(t=>t.opts===true).length, count=writes.length;
  if (buttons(node).some(b=>b.textContent.trim()===label)) await click(label,node);
  const result={errors,again:writes.length-count,urls:writes.map(w=>w.url)};
  data.responses=before;h.toasts.length=0;writes.length=0;
  return result;
};
await render([data.ids.ngoc]);
await click('Thêm tình trạng');
input(dialog,'textarea','Yên lòng');
const state=[await twice(ctx._uiGetMessage('from_button',{next:2}).title,dialog),dialog.hidden];

await render([data.ids.ngoc]);
await click(messages.goal_add_button.title);
input(root,'#ca-goal','Học bơi');
const goal=[await twice(messages.goal_save_button.title,root),!root.querySelector('#ca-goal'),ctx._charUnsaved()];

await render([data.ids.ngoc]);
await click(messages.goal_add_button.title);
input(root,'#ca-goal','Đang gõ');
await click('Thêm nhân vật');
input(dialog,'input','Lan');
const person=[await twice(messages.add_create.title,dialog),dialog.hidden,root.querySelector('#ca-goal').value,navigated.at(-1)];
console.log(JSON.stringify({state,goal,person}));
""", responses=before, writes={
        f"POST {person}/state_rows": [saved, saved],
        f"POST {person}/character_goals": [saved, saved],
        f"POST {people}": [saved, saved],
    })

    def once(url):
        return {"errors": 1, "again": 0, "urls": [url]}

    assert out["state"] == [once(f"{person}/state_rows"), True]
    assert out["goal"] == [once(f"{person}/character_goals"), True, ""]
    assert out["person"] == [once(people), True, "Đang gõ", "#/world/characters/99"]


def test_browser_asks_before_reload_or_close_only_with_unsaved_text(_character_area_book):
    client, _, seed = _character_area_book
    assert client.put(f"/api/characters/{seed['ngoc']['id']}", json={"core_json": {"identity": "Lái đò"}}).status_code == 200
    out = _node(client, seed, r"""
const unload=()=>{
  let stopped=false;
  const event={preventDefault(){stopped=true;}};
  for (const fn of h.winListeners.beforeunload || []) fn(event);
  return stopped && event.returnValue==='';
};
await render([data.ids.ngoc,'profile']);
const clean=unload();
await click('Sửa',field('identity'));
const untouched=unload();
input(field('identity'),'textarea','Lái đò đêm');
const profile=unload();
await leave(false);
const dropped=unload();
await render([data.ids.ngoc]);
await click(messages.goal_add_button.title);
input(root,'#ca-goal','Học bơi');
const goal=unload();
await leave(false);
await render([data.ids.ngoc,'design']);
input(root,'#ca-design-text','Cô lái đò');
const note=unload();
console.log(JSON.stringify({clean,untouched,profile,dropped,goal,note}));
""")
    assert out == {"clean": False, "untouched": False, "profile": True, "dropped": False, "goal": True, "note": True}


def test_knowhow_has_its_own_part_and_hides_the_quote(_character_area_book):
    """Hiểu biết đời thường đứng riêng khỏi tình trạng; câu làm chứng chỉ để máy kiểm nên không hiện."""
    client, db_path, seed = _character_area_book
    quote = "Ngọc lắc đầu bảo mình không biết bơi."
    _state(db_path, seed, "Bình tĩnh")
    _state(db_path, seed, "Không biết bơi", attr_key="world_knowhow", quote=quote)
    out = _node(client, seed, r"""
await render([data.ids.ngoc,'now']);
console.log(JSON.stringify({facts:root.querySelector('.ca-facts').textContent,all:root.textContent,
  part:root.querySelectorAll('section').find(n=>n.textContent.startsWith('Hiểu biết đời thường'))?.textContent}));
""")
    assert "Bình tĩnh" in out["facts"] and "Không biết bơi" not in out["facts"]
    assert "Không biết bơi" in out["part"] and "Bình tĩnh" not in out["part"]
    assert quote not in out["all"]


def test_over_cap_only_warns_and_still_saves(_character_area_book):
    """Phần dài hơn mức nên có thì bộ đếm nói dài hơn bao nhiêu, bấm Lưu vẫn ghi đủ chữ."""
    client, _, seed = _character_area_book
    path = f"/api/characters/{seed['ngoc']['id']}"
    assert client.put(path, json={"core_json": {"identity": "Lái đò"}}).status_code == 200
    long_text = "a" * 9000
    saved = client.put(path, json={"core_json": {"identity": long_text}})
    assert saved.status_code == 200
    out = _node(client, seed, r"""
await render([data.ids.ngoc,'profile']);
await click('Sửa',field('identity'));
input(field('identity'),'textarea','a'.repeat(9000));
const counter=field('identity').querySelector('.counter');
const warned=[counter.textContent,counter.classList.contains('over')];
await click('Lưu',field('identity'));
const asked=dialog.textContent;  // hộp hỏi về các chương bị ảnh hưởng, không nói gì về độ dài
if (!dialog.hidden) await click('Lưu',dialog);
console.log(JSON.stringify({warned,asked,sizes:writes.map(w=>w.body.core_json.identity.length)}));
""", writes={f"PUT {path}": {"body": saved.json()}})
    assert "dài hơn mức nên có" in out["warned"][0] and out["warned"][1] is True
    assert "dài" not in out["asked"] and "rút gọn" not in out["asked"] and out["sizes"] == [9000]
