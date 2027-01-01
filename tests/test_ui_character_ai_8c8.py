"""GĐ8c 8c.8 lượt 3: xem đề xuất của AI liền một mạch và Thiết kế nhân vật ngay trong thẻ."""
from __future__ import annotations

from contextlib import closing
import json

from app.storage import open_database
from tests.test_card_suggest import _sample_ai_card_payload
from tests.test_ui_character_area_8b5 import (  # noqa: F401
    _character_area_book,
    _character_area_responses,
)
from tests.test_ui_character_card_8c8 import _proposal
from tests.test_ui_character_relations_8c8 import _rel, _term

_AI_JS = r"""
const ask=()=>[doc.getElementById('ui-confirm-dialog'),dialog].find(n=>n && !n.hidden);
const see=id=>root.querySelector('#'+id);
const later=()=>{let done;const promise=new Promise(r=>{done=r;});return [promise,done];};
const typeIn=(id,value)=>{const el=see(id);el.value=value;el.dispatchEvent('input');};
"""


def _ai(client, seed, js, **kwargs):
    return _rel(client, seed, _AI_JS + js, **kwargs)


def _four(db_path, seed, term=None):
    """Đủ bốn loại đề xuất: ba về Ngọc và Minh, một về hồ sơ của Ngọc."""
    ngoc, minh = seed["ngoc"]["id"], seed["minh"]["id"]
    bond = {"first_character_id": ngoc, "second_character_id": minh, "shared_history": "Lớn lên cùng bến.",
            "first_to_second": {"bond_role": "chị", "note": "Hay lo"},
            "second_to_first": {"bond_role": "em", "note": "Nể"}}
    return {
        "core": _proposal(db_path, seed, "ngoc", "core_change",
                          {"field": "identity", "to": "Lái đò đêm. Sống một mình.", "reason": "Đổi việc"}),
        "bond": _proposal(db_path, seed, "ngoc", "bond_new", bond),
        "new": _proposal(db_path, seed, "ngoc", "address_new",
                         {"listener_character_id": minh, "self_term": "chị", "listener_term": "em"}),
        "change": _proposal(db_path, seed, "minh", "address_change",
                            {"listener_character_id": ngoc, "self_term": "em", "listener_term": "chị",
                             "change_reason": "Đã thân", "address_term_id": term and term["id"]}),
    }, bond


def _without(responses, book_id, *ids):
    """Dữ liệu sau khi vài đề xuất đã được xử lý."""
    key = f"/api/books/{book_id}/proposals"
    return {**responses, key: [row for row in responses[key] if row["id"] not in ids]}


def test_proposals_run_in_one_pass_and_send_the_same_bodies(_character_area_book):
    client, db_path, seed = _character_area_book
    assert client.put(f"/api/characters/{seed['ngoc']['id']}",
                      json={"core_json": {"identity": "Lái đò. Sống một mình."}}).status_code == 200
    _term(client, seed, "minh", "ngoc", "tôi", "cô")
    ids, bond = _four(db_path, seed)
    order = [ids[key] for key in ("core", "bond", "new", "change")]
    start = _character_area_responses(client, seed["book_id"])
    assert [row["id"] for row in start[f"/api/books/{seed['book_id']}/proposals"]] == order
    ends = [_without(start, seed["book_id"], *order[:i + 1]) for i in range(4)]
    out = _ai(client, seed, r"""
await render([ngoc,'proposals']);
const [core,bond,add,change]=data.writes.order;
const marks=see('ca-prop-'+core).querySelectorAll('mark').map(n=>n.textContent);
const focus=[];
const act=async id=>{see(id).focus();await press(id);focus.push(doc.activeElement?.id);};
await act('ca-take-'+core);
await press('ca-fix-'+bond);
typeIn(`ca-fix-${bond}-shared_history`,'Lớn lên cùng xóm.');
await act('ca-take-'+bond);
await act('ca-take-'+add);
const log=root.querySelector('.ca-log').querySelectorAll('li').map(n=>n.textContent);
await act('ca-skip-'+change);
console.log(JSON.stringify({marks,focus,log,writes,end:visibleText(root.querySelector('.ca-props')),hash:hash(),toasts:h.toasts.length}));
""", responses=start, writes={
        "order": order,
        f"POST /api/proposals/{ids['core']}/accept": {"body": {}, "after": ends[0]},
        f"POST /api/proposals/{ids['bond']}/accept": {"body": {}, "after": ends[1]},
        f"POST /api/proposals/{ids['new']}/accept": {"body": {}, "after": ends[2]},
        f"POST /api/proposals/{ids['change']}/dismiss": {"body": {}, "after": ends[3]}})
    assert out["marks"] == ["Lái đò.", "Lái đò đêm."]
    assert out["focus"] == [f"ca-take-{i}" for i in order[1:]] + ["ca-prop-head"]
    assert out["log"] == ["Đã nhận: Thông tin cơ bản", "Đã nhận: Ngọc và Minh", "Đã nhận: Ngọc nói với Minh"]
    # Đúng các gói mà ngăn kéo cũ gửi (chạy lại bằng mã ở 3e2120a)
    assert [(w["url"].rsplit("/", 1)[1], w["body"]) for w in out["writes"]] == [
        ("accept", {"value": "Lái đò đêm. Sống một mình."}),
        ("accept", {"shared_history": "Lớn lên cùng xóm.", "first_to_second": bond["first_to_second"],
                    "second_to_first": bond["second_to_first"]}),
        ("accept", {"self_term": "chị", "listener_term": "em"}),
        ("dismiss", None)]
    assert "Bạn đã xem hết đề xuất cho Ngọc." in out["end"]


def test_edited_address_change_keeps_reason_and_server_accepts(_character_area_book):
    client, db_path, seed = _character_area_book
    ids, _ = _four(db_path, seed, _term(client, seed, "minh", "ngoc", "tôi", "cô"))
    path = f"/api/proposals/{ids['change']}/accept"
    out = _ai(client, seed, r"""
await render([minh,'proposals']);
const id=data.writes.id;
await press('ca-fix-'+id);
typeIn(`ca-fix-${id}-listener_term`,'chị Ngọc');
await press('ca-take-'+id);
console.log(JSON.stringify(writes));
""", writes={"id": ids["change"], f"POST {path}": {"body": {}}})
    body = {"self_term": "em", "listener_term": "chị Ngọc", "change_reason": "Đã thân"}
    assert [w["body"] for w in out] == [body]
    done = client.post(path, json=body)
    assert done.status_code == 200, done.text


def test_failed_answer_stays_in_place_and_typed_text_survives(_character_area_book):
    client, db_path, seed = _character_area_book
    ids, _ = _four(db_path, seed)
    accept = f"POST /api/proposals/{ids['core']}/accept"
    skip = f"POST /api/proposals/{ids['core']}/dismiss"
    out = _ai(client, seed, r"""
await render([ngoc,'proposals']);
const id=data.writes.id, area=`ca-fix-${id}-value`;
await press('ca-fix-'+id);
const untouched=(await leave(true)).asked;
await render([ngoc,'proposals']);
await press('ca-fix-'+id);
typeIn(area,'Lái đò thuê');
await press('ca-take-'+id);
const failed=[see(area).value,see(area).disabled,see('ca-prop-'+id).querySelector('.f-error').textContent];
await render([ngoc,'proposals']);
const kept=see(area).value;
const stay=await leave(true);
const rule=next.at(-1).id;
await press('ca-back-'+id);
const back=[!!see(area),(await leave(true)).asked];
await render([ngoc,'proposals']);
await press('ca-skip-'+id);
const skipped=see('ca-prop-'+id).querySelector('.f-error').textContent;
await press('ca-fix-'+id);typeIn(area,'Bỏ đi');
const gone=(await leave(false)).left;
await render([ngoc,'proposals']);
console.log(JSON.stringify({untouched,failed,kept,stay,rule,back,skipped,gone,open:!!see(area),list:root.querySelectorAll('.ca-prop').length}));
""", writes={"id": ids["core"], accept: {"status": 500, "body": {"detail": "hỏng"}},
             skip: {"status": 500, "body": {"detail": "hỏng"}}})
    assert out["untouched"] == ""
    assert out["failed"][:2] == ["Lái đò thuê", False] and out["failed"][2]
    assert out["kept"] == "Lái đò thuê" and out["rule"] == "editing"
    assert "Bỏ chữ vừa gõ?" in out["stay"]["asked"] and out["stay"]["left"] is False
    assert out["back"] == [False, ""] and out["skipped"]
    assert out["gone"] is True and out["open"] is False and out["list"] == 4


def test_offer_about_two_people_shows_on_both_and_counts_once(_character_area_book):
    client, db_path, seed = _character_area_book
    for who in ("minh", "tho"):
        assert client.put(f"/api/characters/{seed[who]['id']}", json={"tier": "extra"}).status_code == 200
    pid = _proposal(db_path, seed, "minh", "address_new",
                    {"listener_character_id": seed["tho"]["id"], "self_term": "cháu", "listener_term": "ông"})
    start = _character_area_responses(client, seed["book_id"])
    out = _ai(client, seed, r"""
const id=data.writes.id;
const badges=()=>root.querySelector('.ca-groups').querySelectorAll('.count').map(n=>n.textContent.trim()[0]);
await render([minh,'relations']);
const first=visibleText(root.querySelector('.ca-offer'));
const count=badges();
await render([tho,'relations']);
const second=visibleText(root.querySelector('.ca-offer'));
await press('ca-take-'+id);
const failed=visibleText(root.querySelector('.ca-offer'));
await press('ca-take-'+id);
const here=!!root.querySelector('.ca-offer');
await render([minh,'relations']);
console.log(JSON.stringify({first,second,count,failed,here,there:!!root.querySelector('.ca-offer'),after:badges(),writes,toast:h.toasts.at(-1).msg}));
""", responses=start, writes={"id": pid, f"POST /api/proposals/{pid}/accept": [
        {"status": 500, "body": {"detail": "hỏng"}}, {"body": {}, "after": _without(start, seed["book_id"], pid)}]})
    assert 'Minh xưng "cháu", gọi "ông".' in out["first"]
    assert out["second"] == out["first"] and "Nhận" in out["failed"] and len(out["failed"]) > len(out["second"])
    assert out["count"] == ["1", "1", "1"]  # hai người, và nhóm gập đếm đề xuất ấy một lần
    assert not out["here"] and not out["there"] and out["after"] == []
    assert out["writes"] == [{"url": f"/api/proposals/{pid}/accept", "method": "POST",
                              "body": {"self_term": "cháu", "listener_term": "ông"}}] * 2
    assert out["toast"].startswith("Đã nhận: Minh nói với")


def test_offer_in_relation_row_opens_the_right_proposal(_character_area_book):
    client, db_path, seed = _character_area_book
    ids, _ = _four(db_path, seed)
    out = _ai(client, seed, r"""
const {bond,add}=data.writes;
await render([ngoc,'relations']);
await press('ca-offer-'+bond);
const to=navigated.at(-1);
await render([ngoc,'proposals']);
const focus=doc.activeElement?.id;
await render([ngoc,'relations']);
await press('ca-fix-'+add);
await render([ngoc,'proposals']);
console.log(JSON.stringify({to,focus,edit:doc.activeElement?.id,fields:root.querySelectorAll('.ca-prop').filter(n=>n.querySelector('input')).length}));
""", writes={"bond": ids["bond"], "add": ids["new"]})
    assert out["to"].endswith(f"/{seed['ngoc']['id']}/proposals")
    assert out["focus"] == f"ca-take-{ids['bond']}"
    assert out["edit"] == f"ca-fix-{ids['new']}-self_term" and out["fields"] == 1


def test_regenerate_shows_running_then_new_list(_character_area_book):
    client, db_path, seed = _character_area_book
    pid = _proposal(db_path, seed, "ngoc", "core_change", {"field": "identity", "to": "Giữ đèn", "input_hash": "cũ"})
    chapter = f"/api/chapters/{seed['ch1']['id']}/update_state?ignore_checkpoint=true"
    out = _ai(client, seed, r"""
const {id,url}=data.writes;
const start=async()=>{await click(messages.prop_stale.button);await click(messages.prop_regen_title.button,ask());};
await render([ngoc,'proposals']);
await press('ca-fix-'+id);
typeIn(`ca-fix-${id}-value`,'Giữ hải đăng');
let [promise,done]=later();
data.writes['POST '+url]=promise;
await click(messages.prop_stale.button);
await click(messages.prop_regen_title.button,ask());
const asked=ask().textContent;
await click(messages.edit_leave.title,ask());
const running=visibleText(see('ca-prop-'+id));
await render([minh]);await render([ngoc,'proposals']);
const again=visibleText(see('ca-prop-'+id));
done({status:502,body:{detail:'hỏng'}});await wait();
const failed=[!!see('ca-take-'+id),h.toasts.at(-1).msg];
[promise,done]=later();
data.writes['POST '+url]=promise;
await start();
data.responses[`/api/books/${data.bookId}/proposals`]=[];
done({body:{}});await wait();
console.log(JSON.stringify({asked,running,again,failed,left:!!see('ca-prop-'+id),writes}));
""", writes={"id": pid, "url": chapter})
    assert "Bỏ chữ vừa gõ?" in out["asked"]
    assert "AI đang soạn lại đề xuất" in out["running"] and "Nhận" not in out["running"].replace("Sau khi nhận", "")
    assert out["again"] == out["running"]
    assert out["failed"][0] and "chưa xong" in out["failed"][1]
    assert not out["left"]
    assert out["writes"] == [{"url": chapter, "method": "POST", "body": None}] * 2


def _design(client, db_path, seed, **parts):
    with closing(open_database(db_path)) as conn:
        conn.execute("UPDATE character SET last_card_suggestion_json=? WHERE id=?",
                     (json.dumps(dict(_sample_ai_card_payload(**parts), created_at="2020-01-01T00:00:00Z")),
                      seed["ngoc"]["id"]))
        conn.commit()
    return client.get(f"/api/characters/{seed['ngoc']['id']}/card_suggest").json()


def test_design_keeps_running_while_away_and_keeps_note_on_failure(_character_area_book):
    client, db_path, seed = _character_area_book
    path = f"/api/characters/{seed['ngoc']['id']}"
    assert client.put(path, json={"core_json": {"identity": "Lái đò"}}).status_code == 200
    before = _character_area_responses(client, seed["book_id"])
    result = _design(client, db_path, seed)
    out = _ai(client, seed, r"""
const url=data.writes.url, note=()=>see('ca-design-text');
const page=()=>visibleText(root.querySelector('.ca-props'));
await render([ngoc,'design']);
await click(messages.cs_run_button.title);
const empty=page().includes(messages.cs_input_empty.title);
typeIn('ca-design-text','Cô lái đò ít nói');
const stay=await leave(true);
await render([ngoc,'design']);
const kept=note().value;
let [promise,done]=later();
data.writes['POST '+url]=promise;
await click(messages.cs_run_button.title);
const running=[page().includes(messages.cs_running.title),note().readOnly];
const away=await leave(true);
await render([minh]);
await render([ngoc,'design']);
const back=[page().includes(messages.cs_running.title),note().value,buttons().some(b=>b.textContent===messages.cs_run_button.title)];
await leave(true);await render([minh]);
done({status:502,body:{detail:'hỏng'}});await wait();
const other=text();
await render([ngoc,'design']);
const failed=[page(),note().value,(await leave(true)).asked];
await render([ngoc,'design']);
[promise,done]=later();
data.writes['POST '+url]=promise;
await click(messages.cs_run_button.title);
data.responses[url]=data.writes.result;
done({body:{}});await wait();
const shown1=page();
console.log(JSON.stringify({empty,stay,kept,running,away,back,other,failed,shown1,after:(await leave(true)).asked,writes}));
""", responses=before, writes={"url": path + "/card_suggest", "result": result})
    assert out["empty"] and out["kept"] == "Cô lái đò ít nói"
    assert "Bỏ chữ vừa gõ?" in out["stay"]["asked"] and out["stay"]["left"] is False
    assert out["running"] == [True, True] and out["away"] == {"asked": "", "left": True}
    assert out["back"] == [True, "Cô lái đò ít nói", False]
    assert "Thiết kế nhân vật chưa xong" not in out["other"]
    assert "Thiết kế nhân vật chưa xong" in out["failed"][0] and out["failed"][1:] == ["Cô lái đò ít nói", ""]
    assert "Tóm tắt hướng 1." in out["shown1"] and out["after"] == ""
    fields = client.get(f"/api/books/{seed['book_id']}/characters").json()
    core = next(p["core_json"] for p in fields if p["id"] == seed["ngoc"]["id"])
    assert out["writes"] == [{"url": path + "/card_suggest", "method": "POST",
                              "body": {"author_text": "Cô lái đò ít nói", "current_fields": core}}] * 2


def test_design_routed_items_keep_text_and_send_same_body(_character_area_book):
    client, db_path, seed = _character_area_book
    _design(client, db_path, seed, routed=[{"kind": "goal", "text": "Tìm em", "other_name": ""},
                                           {"kind": "state", "text": "Mệt", "other_name": ""}])
    path = f"/api/characters/{seed['ngoc']['id']}/card_suggest"
    out = _ai(client, seed, r"""
await render([ngoc,'design']);
typeIn('ca-routed-0','Tìm em trai');
const box=root.querySelectorAll('.ca-routed')[1].querySelector('input');
box.checked=false;box.dispatchEvent('change');
await press('ca-way-1');
const kept=[see('ca-routed-0').value,root.querySelectorAll('.ca-routed').map(n=>n.querySelector('input').checked),
  visibleText(root.querySelector('.ca-way')),see('ca-routed-take').textContent];
const asked=(await leave(true)).asked;
await render([ngoc,'design']);
await press('ca-routed-take');
const failed=[see('ca-routed-0').value,!!root.querySelector('.ca-side').querySelector('.f-error').textContent];
await press('ca-routed-take');
console.log(JSON.stringify({kept,asked,failed,writes,after:(await leave(true)).asked}));
""", writes={f"POST {path}/accept_routed": [{"status": 500, "body": {"detail": "hỏng"}}, {"body": {}}]})
    assert out["kept"] == ["Tìm em trai", [True, False], out["kept"][2], "Nhận 1 mục đã chọn"]
    assert "Tóm tắt hướng 2." in out["kept"][2]
    assert "Bỏ chữ vừa gõ?" in out["asked"] and out["failed"] == ["Tìm em trai", True] and out["after"] == ""
    body = {"items": [{"index": 0, "text": "Tìm em trai"}]}
    assert out["writes"] == [{"url": f"{path}/accept_routed", "method": "POST", "body": body}] * 2
    assert client.post(f"{path}/accept_routed", json=body).status_code == 200


def test_ask_ai_menu_opens_parts_and_keeps_typed_profile_text(_character_area_book):
    client, db_path, seed = _character_area_book
    _four(db_path, seed)
    _design(client, db_path, seed)
    out = _ai(client, seed, r"""
const choose=async key=>{await click('Nhờ AI');
  menu.querySelectorAll('button').find(b=>b.textContent.includes(key)).click();await wait();};
await render([ngoc,'profile']);
await choose('Đề xuất của AI');
const clean=[navigated.at(-1),navigated.length];
root.querySelector('.ca-todo').querySelector('button').click();await wait();
const key=root.querySelectorAll('.fb').find(n=>n.querySelector('textarea')).dataset.key;
input(field(key),'textarea','Đang viết dở');
await choose(messages.cs_last_menu.title);
const last=[hash(),navigated.length,visibleText(root.querySelector('.ca-props')).includes('Tóm tắt hướng 1.')];
await choose(messages.char_ai_design.title);
const blank=!!see('ca-design-text');
await render([ngoc,'profile']);
console.log(JSON.stringify({clean,last,blank,kept:typed(key)}));
""")
    person = f"#/world/characters/{seed['ngoc']['id']}"
    assert out["clean"] == [f"{person}/proposals", 1]
    assert out["last"] == [f"{person}/design", 1, True]
    assert out["blank"] and out["kept"] == "Đang viết dở"


def test_design_shows_every_note_and_locks_taken_items(_character_area_book):
    """Bản thiết kế nói đủ điều cần để ý; mục đã nhận thì khóa, mục còn lại vẫn chọn được."""
    client, db_path, seed = _character_area_book
    ngoc, minh = seed["ngoc"]["id"], seed["minh"]["id"]
    assert client.post(f"/api/books/{seed['book_id']}/character_pairs", json={
        "first_character_id": ngoc, "second_character_id": minh, "shared_history": "Cùng bến."}).status_code == 201
    routed = [{"kind": "state", "text": "Đang mỏi gối", "accepted": True},
              {"kind": "bond", "with": f"C-{minh}", "text": "Cùng canh tháp năm đầu.", "accepted": False},
              {"kind": "bond", "with": "C-9999", "text": "Người lạ ngoài đảo.", "accepted": False}]
    result = _design(client, db_path, seed, routed=routed,
                     fields_override={"appearance": "a" * 5000, "identity": "người thầy " * 6},
                     filtered=[{"original": "cứ nheo mắt", "action": "đổi thành nét tính nết", "reason": "tránh lặp cử chỉ"}],
                     similar_to=[{"character": f"C-{minh}", "how": "cùng ít nói"}])
    assert result["checks"]["options"][0]["card_warnings"] and result["checks"]["options"][0]["role_words"]
    out = _ai(client, seed, r"""
await render([ngoc,'design']);
const page=root.querySelector('.ca-props');
const items=()=>root.querySelectorAll('.ca-routed').map((n,i)=>[n.querySelector('input').checked,n.querySelector('input').disabled,
  see('ca-routed-'+i).disabled]);
const first={text:page.textContent,items:items(),over:page.querySelector('.ca-main').querySelectorAll('.ca-miss').length};
await press('ca-way-3');
const thin=visibleText(root.querySelector('.ca-way'));
await press('ca-routed-take');
console.log(JSON.stringify({first,thin,writes,tag:messages.cs_routed_accepted.title}));
""", writes={f"POST /api/characters/{ngoc}/card_suggest/accept_routed": {"body": {}}})
    text = out["first"]["text"]
    for words in ("Khung mỏng", "cùng ít nói", "người thầy (", "Phần này đang dài", "Chất liệu đã lọc", "cứ nheo mắt",
                  "tránh lặp cử chỉ", "Ngọc và Minh đã có thẻ đôi", "Người được nhắc tới chưa có trong sách"):
        assert words in text, words
    assert text.count(out["tag"]) == 1 and out["first"]["over"] >= 1
    assert out["first"]["items"] == [[False, True, True], [True, False, False], [False, True, True]]
    assert "không viết thêm" in out["thin"]
    assert [w["body"] for w in out["writes"]] == [{"items": [{"index": 1, "text": "Cùng canh tháp năm đầu."}]}]
