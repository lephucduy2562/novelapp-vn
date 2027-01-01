"""GĐ8c 8c.8 lượt 2: quan hệ và xưng hô nằm trong thẻ, mỗi người kia một dòng thấy cả hai chiều."""
from __future__ import annotations

from tests.test_ui_character_area_8b5 import (  # noqa: F401
    _character_area_book,
    _character_area_responses,
)
from tests.test_ui_character_card_8c8 import _node

_REL_JS = r"""
const {ngoc,minh,tho}=data.ids;
const wait=()=>new Promise(r=>setTimeout(r,30));
const info=key=>dialog.querySelectorAll('[data-info="'+key+'"]').map(n=>n.parentElement.parentElement.querySelector('input,select,textarea'));
const type=(el,value)=>{el.value=value;(el.parentElement).dispatchEvent('input');el.dispatchEvent('input');
  vm.runInContext('_charTyped=true',ctx);};
const press=async id=>{root.querySelector('#'+id).click();await wait();};
const rel=id=>root.querySelector('#ca-rel-'+id);
const hash=()=>h.win.location.hash;
const leaveDialog=async()=>{
  const result=vm.runInContext('_beforeLeaveGuard',ctx)('#/shelf');
  await wait();
  const box=doc.getElementById('ui-confirm-dialog'), asked=box.textContent;
  await click(messages.edit_stay.title,box);
  return {asked,left:await result};
};
"""


def _rel(client, seed, js, **kwargs):
    return _node(client, seed, _REL_JS + js, **kwargs)


def _term(client, seed, speaker, listener, self_term="tôi", call="chị"):
    response = client.post(f"/api/books/{seed['book_id']}/address_terms", json={
        "speaker_character_id": seed[speaker]["id"], "listener_character_id": seed[listener]["id"],
        "self_term": self_term, "listener_term": call})
    assert response.status_code == 201
    return response.json()


def _suggestions(seed, speaker, listener):
    return (f"/api/books/{seed['book_id']}/address_suggestions?speaker_character_id={seed[speaker]['id']}"
            f"&listener_character_id={seed[listener]['id']}")


def test_one_row_shows_both_directions_and_old_links_open_it(_character_area_book):
    client, _, seed = _character_area_book
    _term(client, seed, "minh", "ngoc")
    assert client.put(f"/api/characters/{seed['minh']['id']}", json={"core_json": {
        "identity": "Người đi xa", "knowledge_voice": "Nói nhanh"}}).status_code == 200
    out = _rel(client, seed, r"""
await render(['address']);
const landed=hash(), views=buttons(root.querySelector('.ed-bar')).map(b=>b.textContent.trim());
const row=visibleText(rel(minh)), red=root.querySelectorAll('.ca-miss').map(n=>n.textContent), rule=next.at(-1);
await press('ca-rel-'+minh);
const opened=hash(), body=visibleText(rel(minh).parentElement);
await render([ngoc,'relations',String(minh)]);
const direct=rel(minh).getAttribute('aria-expanded');
root.querySelector('.ca-sheet').dispatchEvent({type:'keydown',key:'Escape'});
await wait();
const escaped=[rel(minh).getAttribute('aria-expanded'),hash()];
await render(['address',minh]);
const other={hash:hash(),rule:next.at(-1)};
await render([ngoc,'relations',String(tho)]);
console.log(JSON.stringify({landed,views,row,red,rule,opened,body,direct,escaped,other,unrelated:!!rel(tho),writes}));
""")
    ngoc, minh = seed["ngoc"]["id"], seed["minh"]["id"]
    base = "#/world/characters/"
    assert out["landed"] == f"{base}{ngoc}/relations"
    assert "Xưng hô" not in out["views"]
    assert "Ngọc nói với Minhchưa có cách gọi" in out["row"] and "Minh nói với Ngọcxưng tôi, gọi chị" in out["row"]
    assert out["red"] == ["1 người mới có một chiều.", "chưa có cách gọi"]
    assert out["rule"] == {"key": "address", "id": "open_missing"}
    assert out["opened"] == f"{base}{ngoc}/relations/{minh}" and out["direct"] == "true"
    for words in ("Đặt cách Ngọc gọi Minh", "Sửa cách gọi", "Đổi từ chương…", "Xóa cách gọi…", "Tạo thẻ đôi", "Mở thẻ của Minh"):
        assert words in out["body"]
    assert out["escaped"] == ["false", f"{base}{ngoc}/relations"]
    assert out["other"] == {"hash": f"{base}{minh}/relations", "rule": {"key": "address", "id": "other_missing"}}
    assert out["unrelated"] and out["writes"] == []


def test_half_an_address_stops_the_pair_before_anything_is_sent(_character_area_book):
    client, _, seed = _character_area_book
    out = _rel(client, seed, r"""
await render([ngoc,'relations']);
const steps=[];
await press('ca-pair-add');
type(info('rel_history')[0],'Quen nhau ở bến');
type(info('rel_role')[0],'Chị gái');
type(info('xh_self')[0],'chị');
await click('Lưu thẻ đôi',dialog);
steps.push(dialog.querySelector('.f-error').textContent);
info('xh_self')[0].value='';type(info('xh_call')[0],'em');
await click('Lưu thẻ đôi',dialog);
steps.push(dialog.querySelector('.f-error').textContent);
const pick=info('pair_other')[0];
pick.value=pick.options.map(o=>o.value).find(v=>v!==pick.value);pick.dispatchEvent('change');
console.log(JSON.stringify({steps,writes,open:!dialog.hidden,
  kept:[info('rel_history')[0].value,info('rel_role')[0].value,info('xh_call')[0].value]}));
""")
    assert "Chưa ghi cách gọi người kia." in out["steps"][0]
    assert "Chưa ghi cách tự xưng." in out["steps"][1]
    assert out["writes"] == [] and out["open"]
    assert out["kept"] == ["Quen nhau ở bến", "Chị gái", "em"]


def test_pair_saved_but_address_failed_only_sends_the_rest(_character_area_book):
    client, _, seed = _character_area_book
    book, ngoc, minh = seed["book_id"], seed["ngoc"]["id"], seed["minh"]["id"]
    before = _character_area_responses(client, book)
    pair_body = {"shared_history": "Quen nhau ở bến", "first_to_second": {"bond_role": "Chị gái", "note": ""},
                 "second_to_first": {"bond_role": "", "note": "Nể chị"},
                 "first_character_id": ngoc, "second_character_id": minh}
    pair = client.post(f"/api/books/{book}/character_pairs", json=pair_body)
    assert pair.status_code == 201
    paired = _character_area_responses(client, book)
    terms = [{"speaker_character_id": ngoc, "listener_character_id": minh, "self_term": "chị", "listener_term": "em"},
             {"speaker_character_id": minh, "listener_character_id": ngoc, "self_term": "em", "listener_term": "chị"}]
    made = [client.post(f"/api/books/{book}/address_terms", json=term).json() for term in terms]
    after = _character_area_responses(client, book)
    out = _rel(client, seed, r"""
await render([ngoc,'relations',String(minh)]);
await press('ca-pair-'+minh);
const hint=shown(dialog.querySelector('.ca-hint'));
type(info('rel_history')[0],'Quen nhau ở bến');
const calm=!shown(dialog.querySelector('.ca-hint'));
type(info('rel_role')[0],'Chị gái');type(info('rel_attitude')[1],'Nể chị');
type(info('xh_self')[0],'chị');type(info('xh_call')[0],'em');
type(info('xh_self')[1],'em');type(info('xh_call')[1],'chị');
await click('Lưu thẻ đôi',dialog);
const failed={open:!dialog.hidden,error:dialog.querySelector('.f-error').textContent,self:info('xh_self')[1].value,
  locked:[info('xh_self')[0].disabled,info('xh_self')[1].disabled],row:visibleText(rel(minh))};
const asked=await leaveDialog();
await click('Lưu thẻ đôi',dialog);
console.log(JSON.stringify({hint,calm,failed,asked,writes,closed:dialog.hidden,row:visibleText(rel(minh)),after:(await leave(true)).asked}));
""", responses=before, writes={
        f"POST /api/books/{book}/character_pairs": {"status": 201, "body": pair.json(), "after": paired},
        f"POST /api/books/{book}/address_terms": [
            {"status": 201, "body": made[0]}, {"status": 500, "body": {"detail": "hỏng"}},
            {"status": 201, "body": made[1], "after": after}]})
    assert out["hint"] and out["calm"]
    assert out["failed"]["open"] and out["failed"]["error"] and out["failed"]["self"] == "em"
    assert out["failed"]["locked"] == [True, False]
    assert "Bỏ chữ vừa gõ?" in out["asked"]["asked"] and out["asked"]["left"] is False
    # Cùng dữ liệu với mã cũ ở d13af57; lần bấm sau chỉ gửi chiều chưa lưu được
    assert [w["body"] for w in out["writes"]] == [pair_body, terms[0], terms[1], terms[1]]
    assert out["closed"] and out["after"] == ""
    assert "xưng chị, gọi em" in out["row"] and "xưng em, gọi chị" in out["row"]


def test_edit_and_drop_pair_send_the_same_as_before(_character_area_book):
    client, _, seed = _character_area_book
    book, ngoc, minh = seed["book_id"], seed["ngoc"]["id"], seed["minh"]["id"]
    # Ngọc đứng trước trong thẻ đôi, mở từ thẻ của Minh
    pair = client.post(f"/api/books/{book}/character_pairs", json={
        "shared_history": "Cũ", "first_character_id": ngoc, "second_character_id": minh,
        "first_to_second": {"bond_role": "Em", "note": "Nể"}, "second_to_first": {"bond_role": "Chị", "note": "Thương"}}).json()
    path = f"/api/character_pairs/{pair['id']}"
    out = _rel(client, seed, r"""
await render([minh,'relations',String(ngoc)]);
const body=visibleText(rel(ngoc).parentElement);
await press('ca-pair-'+ngoc);
type(info('rel_history')[0],'Mới');
await click('Lưu thẻ đôi',dialog);
const failed=[dialog.hidden,info('rel_history')[0].value];
await click('Lưu thẻ đôi',dialog);
root.querySelector('#ca-unpair-'+ngoc).click();await wait();
const ask=dialog.textContent;
await click('Bỏ thẻ đôi',dialog);
console.log(JSON.stringify({body,failed,ask,writes}));
""", writes={f"PUT {path}": [{"status": 500, "body": {"detail": "hỏng"}}, {"status": 200, "body": pair}],
             f"DELETE {path}": {"status": 200, "body": {}}})
    for words in ("Cũ", "Em", "Nể", "Chị", "Thương", "Sửa thẻ đôi"):
        assert words in out["body"]
    assert out["failed"] == [False, "Mới"]
    assert "Phần lịch sử chung không hoàn tác được." in out["ask"]
    edit = {"shared_history": "Mới", "first_to_second": {"bond_role": "Em", "note": "Nể"},
            "second_to_first": {"bond_role": "Chị", "note": "Thương"}}
    assert out["writes"] == [{"url": path, "method": "PUT", "body": edit}] * 2 + [
        {"url": path, "method": "DELETE", "body": None}]


def test_address_dialog_keeps_text_and_saves_once(_character_area_book):
    client, _, seed = _character_area_book
    book, ngoc, minh = seed["book_id"], seed["ngoc"]["id"], seed["minh"]["id"]
    term = _term(client, seed, "minh", "ngoc")
    path = f"/api/address_terms/{term['id']}"
    out = _rel(client, seed, r"""
await render([ngoc,'relations',String(minh)]);
await press(`ca-term-${minh}-${ngoc}`);
type(info('xh_call')[0],'');
await click('Lưu',dialog);
const empty=dialog.querySelector('.f-error').textContent;
type(info('xh_call')[0],'chị Ngọc');
await click('Lưu',dialog);
const failed=[dialog.hidden,info('xh_call')[0].value];
const asked=(await leaveDialog()).asked;
// Lưu xong mà tải lại hỏng thì hộp vẫn đóng, để không bấm Lưu mà gửi trùng
const keep=data.responses;
data.writes['PUT '+data.path][0].after={};
await click('Lưu',dialog);
const closed=dialog.hidden;
data.responses=keep;
await render([ngoc,'relations',String(minh)]);
await press(`ca-change-${minh}-${ngoc}`);
await click('Lưu',dialog);
const reason=dialog.querySelector('.f-error').textContent;
await click('Thôi',dialog);
await press(`ca-purge-${minh}-${ngoc}`);
const ask=dialog.textContent;
await click('Xóa',dialog);
console.log(JSON.stringify({empty,failed,asked,closed,reason,ask,writes}));
""".replace("data.path", repr(path)), writes={
        f"PUT {path}": [{"status": 500, "body": {"detail": "hỏng"}}, {"status": 200, "body": term}],
        f"POST {path}/purge": {"status": 200, "body": {}}})
    assert "Chưa ghi cách gọi người kia." in out["empty"]
    assert out["failed"] == [False, "chị Ngọc"] and "Bỏ chữ vừa gõ?" in out["asked"]
    assert out["closed"] is True
    assert "Chưa ghi lý do đổi." in out["reason"]
    assert 'xưng "tôi", gọi "chị"' in out["ask"]
    edit = {"self_term": "tôi", "listener_term": "chị Ngọc", "self_term_variants": [], "listener_term_variants": [],
            "usage_note": ""}
    assert out["writes"] == [{"url": path, "method": "PUT", "body": edit}] * 2 + [
        {"url": f"{path}/purge", "method": "POST", "body": None}]


def test_pick_another_person_offers_only_the_missing_direction(_character_area_book):
    client, _, seed = _character_area_book
    _term(client, seed, "minh", "ngoc")
    out = _rel(client, seed, r"""
await render([ngoc,'relations']);
await press('ca-term-add');
const who=info('xh_page')[0];
who.value=String(minh);who.dispatchEvent('change');
const half=info('xh_miss')[0].options.map(o=>o.textContent);
who.value=String(tho);who.dispatchEvent('change');
const both=info('xh_miss')[0].options.map(o=>o.textContent);
who.value=String(minh);who.dispatchEvent('change');
await click('Tiếp tục',dialog);await wait();
console.log(JSON.stringify({half,both,title:dialog.querySelector('.dlg-t').textContent}));
""", extra_paths=[_suggestions(seed, "ngoc", "minh")])
    assert out["half"] == ["Ngọc nói với Minh"] and len(out["both"]) == 2
    assert out["title"] == "Đặt xưng hô: Ngọc gọi Minh"


def test_extra_person_keeps_address_but_not_new_pairs(_character_area_book):
    client, _, seed = _character_area_book
    assert client.put(f"/api/characters/{seed['tho']['id']}", json={"tier": "extra"}).status_code == 200
    _term(client, seed, "minh", "tho")
    out = _rel(client, seed, r"""
await render(['address',tho]);
const text1=text();
console.log(JSON.stringify({text:text1,hash:hash(),pair:!!root.querySelector('#ca-pair-add'),rule:next.at(-1)}));
""")
    assert out["hash"].endswith(f"/{seed['tho']['id']}/relations")
    assert "Phác họa" in out["text"] and "xưng tôi, gọi chị" in out["text"]
    assert not out["pair"] and out["rule"]["id"] == "open_missing"


def test_address_suggestion_fills_every_box_and_asks_for_the_bond(_character_area_book):
    """Nút Dùng ở hộp đặt xưng hô điền đủ năm ô; gợi ý theo tuổi vì thiếu vai vế thì nhắc, không có gì để gợi ý thì để trống."""
    client, _, seed = _character_area_book
    path = _suggestions(seed, "ngoc", "minh")
    note = "Lúc dùng: Giao tiếp công sở. Lúc tránh: Họp trang trọng."
    row = {"code": "XH1-049", "speaker_label": "nhân viên", "listener_label": "cấp trên", "condition": "thường ngày",
           "self_term": "em", "listener_term": "anh", "other_self_terms": ["tôi"], "other_listener_terms": ["chị"],
           "self_term_variants": ["cháu"], "listener_term_variants": ["sếp", "anh"], "usage_note": note,
           "level": "restrained"}
    none = {"suggestions": [], "in_reference": False, "avoid_matches": []}
    out = _rel(client, seed, r"""
const where=data.writes.path, seen=[];
for (const reply of data.writes.replies) {
  data.responses[where]=reply;
  await render([ngoc,'relations',String(minh)]);
  await press(`ca-term-${ngoc}-${minh}`);
  seen.push({text:visibleText(dialog),box:dialog.querySelectorAll('.address-suggestion-box').length});
  if (!reply.age_fallback && reply.suggestions.length) {
    const boxes=()=>['xh_self','xh_call','xh_self_alt','xh_call_alt','xh_note'].map(key=>info(key)[0].value);
    await click('Dùng',dialog);
    seen[0].filled=boxes();
    await click('chị',dialog);
    seen[0].other=boxes();
    await click('tôi',dialog);
    seen[0].self=boxes();
    seen[0].cap=info('xh_note')[0].dataset.cap;
    seen[0].asked=(await leaveDialog()).asked;
  }
  await click('Thôi',dialog);
}
console.log(JSON.stringify({seen,writes}));
""", extra_paths=[path], writes={"path": path, "replies": [
        {**none, "suggestions": [row], "missing_bond_role": False},
        {**none, "suggestions": [row], "missing_bond_role": True, "age_fallback": True},
        {**none, "missing_bond_role": False}]})
    full, by_age, empty = out["seen"]
    for words in ("Gợi ý cách xưng hô", "Chỉ dùng khi thật hợp", "Hoặc xưng:", "Hoặc gọi:"):
        assert words in full["text"]
    assert "XH1-049" not in full["text"]
    assert full["filled"] == ["em", "anh", "cháu", "sếp", note]
    assert full["other"] == ["em", "chị", "cháu", "sếp, anh", note]
    assert full["self"][0] == "tôi" and full["cap"] == "400"
    assert "Bỏ chữ vừa gõ?" in full["asked"] and out["writes"] == []
    ask = 'Muốn có gợi ý, hãy ghi "Quan hệ và vai vế" cho hai người ở thẻ đôi.'
    assert ask in by_age["text"] and "gợi ý theo tuổi" in by_age["text"] and ask not in full["text"]
    assert empty["box"] == 0 and "Gợi ý cách xưng hô" not in empty["text"]
