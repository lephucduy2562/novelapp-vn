from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path

import pytest

from app.storage import create_book, open_database
from app.world import create_character
from tests.test_book_overview import _setup_authed_client
from tests.test_update_state import _seed_book_with_summarized_ch1

from tests.test_ui_ai_calls_8b4 import _get_json, _run_node

REPO_ROOT = Path(__file__).resolve().parent.parent

def test_character_area_parts_use_real_js_and_api(tmp_path: Path) -> None:
    """X2: các phần khu Nhân vật nạp từ JS thật và dữ liệu API thật."""
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        book = create_book(conn, title="Bến đò mùa lũ")
        character = create_character(conn, book["id"], {"name": "Lan", "tier": "main", "core_json": {"identity": "Giữ chiếc chìa khóa đồng"}})
    book_id = book["id"]
    paths = [
        f"/api/books/{book_id}/characters?include_deleted=true",
        f"/api/books/{book_id}/character_presence", f"/api/books/{book_id}/proposals",
        f"/api/books/{book_id}/character_pairs", f"/api/books/{book_id}/address_terms",
        f"/api/books/{book_id}/overview", f"/api/books/{book_id}/plot_units",
        f"/api/books/{book_id}/setting_profile", "/api/character_card_schema",
        f"/api/characters/{character['id']}/state_rows?open_only=false",
        f"/api/characters/{character['id']}/character_goals",
        f"/api/characters/{character['id']}/edit_history", f"/api/characters/{character['id']}/card_suggest",
    ]
    responses = {path: _get_json(client, path) for path in paths}
    payload = {"repoRoot": str(REPO_ROOT), "bookId": book_id, "characterId": character["id"], "responses": responses}
    out = _run_node(r"""
const fetchCalls = [];
const h = createHarness({repoRoot:data.repoRoot,onFetch: async url => {
  fetchCalls.push(url);
  if (!Object.hasOwn(data.responses,url)) throw new Error("Thiếu API " + url);
  return {body:data.responses[url]};
}});
const {ctx,root:container}=h;
h.win.history={replaceState(_s,_t,hash){h.win.location.hash=hash;}};
for (const rel of ['characters.js','character_presence.js','address_terms.js']) { const full=path.join(data.repoRoot,'web','js',rel); vm.runInContext(fs.readFileSync(full,'utf8'),ctx,{filename:rel}); }

const results={};
for (const parts of [[],['presence'],['address'],['trash'],['acts'],[data.characterId,'history'],[data.characterId,'profile']]) {
  container.replaceChildren();
  await ctx.renderCharactersSubsection(container,data.bookId,parts);
  results[JSON.stringify(parts)] = container.textContent;
}
console.log(JSON.stringify({results,fetchCalls}));
""", payload)
    assert "Lan" in out["results"]["[]"]
    assert "Cả sách" in out["results"]["[\"presence\"]"]
    assert "Lan" in out["results"]["[\"address\"]"]
    assert "Thùng rác" in out["results"]["[\"trash\"]"] or "Lan" in out["results"]["[\"trash\"]"]
    assert "Cả sách" in out["results"]["[\"acts\"]"]
    assert "Lan" in out["results"][f"[{character['id']},\"history\"]"]
    assert "Lan" in out["results"][f"[{character['id']},\"profile\"]"]
    assert all(any(fragment in call for call in out["fetchCalls"]) for fragment in ("characters?include_deleted=true", "character_presence", "address_terms"))


@pytest.fixture
def _character_area_book(tmp_path):
    client, db_path, _ = _setup_authed_client(tmp_path)
    seed = _seed_book_with_summarized_ch1(tmp_path, db_path.name)
    seed['conn'].close()
    return client, db_path, seed


def _character_area_responses(client, book_id, extra_paths=()):
    book = f"/api/books/{book_id}"
    paths = [f"{book}/{part}" for part in (
        "characters?include_deleted=true", "character_presence", "proposals",
        "character_pairs", "address_terms", "overview", "plot_units", "setting_profile",
        "chapters", "characters",
    )]
    paths.append("/api/character_card_schema")
    people = _get_json(client, paths[0])
    for person in people:
        character = f"/api/characters/{person['id']}"
        if person['deleted']:
            paths.append(f"{character}/usage")
        else:
            paths.extend(f"{character}/{part}" for part in (
                "state_rows?open_only=false", "character_goals", "edit_history", "card_suggest", "usage", "impact",
            ))
    return {path: _get_json(client, path) for path in [*paths, *extra_paths]}


_AREA_JS = r"""
const h = createHarness({repoRoot:data.repoRoot, onFetch:async (url, opts) => {
  const method = opts?.method || 'GET';
  if (method !== 'GET') {
    writes.push({url,method,body:opts?.body ? JSON.parse(opts.body) : null});
    if (!Object.hasOwn(data.writes || {},method+' '+url)) throw new Error('Thiếu phản hồi ghi: '+method+' '+url);
    const queue=data.writes[method+' '+url];
    const response=Array.isArray(queue)?queue.shift():queue;
    if (response.after) data.responses=response.after;
    return response;
  }
  if (!Object.hasOwn(data.responses,url)) throw new Error('Thiếu API '+url);
  return {body:data.responses[url]};
}});
const writes = [], next = [];
const {ctx,root,doc,navigated} = h;
h.win.history={replaceState(_s,_t,hash){h.win.location.hash=hash;}};
for (const rel of ['characters.js','character_presence.js','address_terms.js']) {
  vm.runInContext(fs.readFileSync(path.join(data.repoRoot,'web','js',rel),'utf8'),ctx,{filename:rel});
}
const originalNext = ctx._charNext;
ctx._charNext = function(a,key,id,params,action) {
  next.push({key,id}); return originalNext(a,key,id,params,action);
};
const render = async parts => {await ctx.renderCharactersSubsection(root,data.bookId,parts);};
const shown = node => {
  for (let n=node;n;n=n.parentElement) if (n.hidden || n.classList?.contains('hidden')) return false;
  return true;
};
const visibleText = node => shown(node) ? node.childNodes.map(n=>n.nodeType===3?n.nodeValue:visibleText(n)).join('') : '';
const buttons = (node=root) => node.querySelectorAll('button').filter(shown);
const button = (label,node=root) => {
  const b=buttons(node).find(b=>b.textContent.trim()===label);
  if (!b) throw new Error('Thiếu nút '+label+' trong '+visibleText(node));
  return b;
};
const click = async (label,node=root) => { button(label,node).click(); await new Promise(r=>setTimeout(r,30)); };
const openRow = async id => {root.querySelector('#ca-rel-'+id).click(); await new Promise(r=>setTimeout(r,30));};
const input = (node,selector,value) => {
  const el=node.querySelector(selector); if (!el) throw new Error('Thiếu ô '+selector);
  el.value=value; el.dispatchEvent('input'); return el;
};
const messages=ctx._uiTextRef.messages;
const dialog=doc.getElementById('ui-dialog');
const menu=doc.getElementById('ui-menu');
const text = () => visibleText(root);
"""


def _area_node(client, seed, js, extra_paths=(), writes=None, responses=None):
    book_id = seed['book_id']
    return _run_node(_AREA_JS + js, {
        'repoRoot': str(REPO_ROOT), 'bookId': book_id,
        'responses': responses if responses is not None else _character_area_responses(client, book_id, extra_paths),
        'writes': writes or {},
        'ids': {name: seed[name]['id'] for name in ('ngoc', 'minh', 'tho')},
    })


def test_card_current_extra_and_duplicate_name_dialog(_character_area_book):
    client, _, seed = _character_area_book
    out = _area_node(client, seed, r"""
await render([]);
const current = buttons().map(b=>({label:b.textContent,active:b.getAttribute('aria-selected')}));
const defaultRule = next.at(-1);
await click('Thêm nhân vật');
input(dialog,'input','Ngọc');
const duplicate = visibleText(dialog);
const duplicateButton = buttons(dialog).some(b=>b.textContent==='Vẫn tạo người mới');
await click('Nâng người thoáng qua',dialog);
const liftOptions=dialog.querySelectorAll('option').filter(shown).map(n=>n.textContent);
await click('Thôi',dialog);
await render([data.ids.tho]);
const extra = buttons().map(b=>b.textContent);
console.log(JSON.stringify({current,defaultRule,duplicate,duplicateButton,liftOptions,extra,text:text()}));
""")
    assert any(b['label'] == 'Lúc này' for b in out['current'])
    assert out['defaultRule'] == {'key': 'char_card', 'id': 'open_profile_missing'}
    assert 'Sách đã có Ngọc' in out['duplicate']
    assert out['duplicateButton']
    assert 'Ông Thợ' in out['liftOptions'] and 'Phụ' in out['liftOptions']
    assert 'Phác họa' in out['text'] and 'Lịch sử sửa' not in out['extra']
    assert 'Hồ sơ' not in out['extra'] and 'Quan hệ' not in out['extra']


def test_card_as_of_hides_future_and_profile_and_all_write_buttons(_character_area_book):
    from app.storage import create_chapter, save_chapter_content
    from app.world import create_state_row, create_character_goal

    client, db_path, seed = _character_area_book
    character_id = seed['ngoc']['id']
    with closing(open_database(db_path)) as conn:
        chapter = create_chapter(conn, seed['book_id'], 'Chương hai')
        save_chapter_content(conn, chapter['id'], 'Ngọc trở về nhà.')
        for number, key, value in ((1, 'mood', 'Giữ chìa khóa'), (2, 'location', 'Đã trả chìa khóa')):
            create_state_row(conn, seed['book_id'], {'subject_character_id': character_id,
                'attr_key': key, 'value': value, 'from_chapter_number': number})
            create_character_goal(conn, character_id, {'content': f'Mục tiêu riêng chương {number}',
                'opened_chapter_number': number})
    assert client.put(f'/api/characters/{character_id}', json={'core_json': {'identity': 'Bí mật cuối truyện'}}).status_code == 200
    for speaker, listener, start, word in (("ngoc", "minh", None, "huynh"), ("minh", "ngoc", 2, "muội")):
        assert client.post(f"/api/books/{seed['book_id']}/address_terms", json={
            "speaker_character_id": seed[speaker]["id"], "listener_character_id": seed[listener]["id"],
            "self_term": "ta", "listener_term": word, "from_chapter_number": start,
        }).status_code == 201
    out = _area_node(client, seed, r"""
await render([data.ids.ngoc,'as_of','1']);
const past={text:text(),buttons:buttons().map(n=>({label:n.textContent,disabled:n.disabled})),rule:next.at(-1)};
await click('Hồ sơ');
const profile=text();
await click('Quan hệ và xưng hô');
const relations=text();
await click('Lịch sử sửa');
const history={text:text(),buttons:buttons().map(n=>n.textContent)};
await click('Về lúc này');
console.log(JSON.stringify({past,profile,relations,history,navigated}));
""")
    assert out['past']['rule'] == {'key': 'char_card', 'id': 'viewing_past'}
    assert 'Giữ chìa khóa' in out['past']['text']
    assert 'Đã trả chìa khóa' not in out['past']['text']
    assert 'Mục tiêu riêng chương 1' in out['past']['text']
    assert 'Mục tiêu riêng chương 2' not in out['past']['text']
    for label in ('Sửa thông tin', 'Thêm tình trạng', 'Thêm mục tiêu', 'Thêm nhân vật', 'Nhờ AI'):
        assert all(b['label'] != label or b['disabled'] for b in out['past']['buttons'])
    assert 'Bí mật cuối truyện' not in out['profile']
    assert "huynh" in out["relations"] and "muội" not in out["relations"]
    assert 'Phần này chỉ có ở lúc này.' in out['profile']
    assert 'Khôi phục bản trước' not in out['history']['buttons']
    assert out['navigated'][-1].endswith(f'/characters/{character_id}')


def test_matrix_real_counts_stripe_and_search(_character_area_book):
    client, _, seed = _character_area_book
    out = _area_node(client, seed, r"""
await render(['presence']);
const initial=text();
const bars=root.querySelectorAll('.ca-stripe path').map(p=>p.getAttribute('d'));
const extrasButton=buttons().find(b=>b.textContent.startsWith('Thoáng qua ('));
const before=buttons().filter(b=>b.textContent==='Ông Thợ').length;
extrasButton.click();
const after=buttons().filter(b=>b.textContent==='Ông Thợ').length;
input(root,'.ca-search','ngoc');
const search=text();
console.log(JSON.stringify({initial,bars,before,after,search,rule:next.at(-1)}));
""")
    assert '1/1' in out['initial']
    assert out['bars'] and any(bar.endswith('v-11') or bar.endswith('v-17') for bar in out['bars'])
    assert out['before'] == 0 and out['after'] == 1
    assert 'Ngọc' in out['search'] and 'Minh' not in out['search']


def test_address_missing_and_ai_label_after_manual_edit(_character_area_book):
    client, _, seed = _character_area_book
    book_id, speaker, listener = seed['book_id'], seed['minh']['id'], seed['ngoc']['id']
    response = client.post(f'/api/books/{book_id}/address_terms', json={
        'speaker_character_id': speaker, 'listener_character_id': listener,
        'self_term': 'tôi', 'listener_term': 'chị', 'source': 'ai_suggested',
    })
    assert response.status_code == 201
    before = _area_node(client, seed, r"""
await render(['address',data.ids.ngoc]);
const missing={text:text(),rule:next.at(-1)};
await render(['address',data.ids.minh]);
await openRow(data.ids.ngoc);
console.log(JSON.stringify({missing,speaker:text(),rule:next.at(-1),tag:messages.xh_ai_tag.title,start:messages.xh_from_start.title}));
""")
    assert before['missing']['rule'] == {'key': 'address', 'id': 'open_missing'}
    assert 'Đặt cách Ngọc gọi Minh' in before['missing']['text']
    assert before['tag'] in before['speaker'] and 'AI ghi, chưa xem' not in before['speaker']
    assert 'xưng tôi, gọi chị, ' + before['start'] in before['speaker']
    assert client.put(f"/api/address_terms/{response.json()['id']}", json={'listener_term': 'em'}).status_code == 200
    after = _area_node(client, seed, r"""
await render(['address',data.ids.minh]);
console.log(JSON.stringify({text:text()}));
""")
    assert before['tag'] not in after['text']
    assert 'xưng tôi, gọi em' in after['text']


def test_address_set_and_change_from_chapter_with_and_without_story_day(_character_area_book):
    """Chương có ngày thì dùng ngày đó; chương chưa có ngày cho nhập và dùng mặc định từ chương đã viết."""
    from app.storage import create_chapter

    client, db_path, seed = _character_area_book
    book_id, speaker, listener = seed['book_id'], seed['ngoc']['id'], seed['minh']['id']
    book_path = f'/api/books/{book_id}'
    with closing(open_database(db_path)) as conn:
        conn.execute('UPDATE chapter SET story_day_start=7, story_day_end=9 WHERE id=?', (seed['ch1']['id'],))
        create_chapter(conn, book_id, 'Chương tiếp theo')
        conn.commit()
    reverse = client.post(f'{book_path}/address_terms', json={
        'speaker_character_id': listener, 'listener_character_id': speaker,
        'self_term': 'em', 'listener_term': 'chị',
    })
    assert reverse.status_code == 201
    suggestion_path = f'{book_path}/address_suggestions?speaker_character_id={speaker}&listener_character_id={listener}'
    before = _character_area_responses(client, book_id, [suggestion_path])
    set_path = f'{book_path}/address_terms'
    create_body = {'self_term': 'chị', 'listener_term': 'em', 'self_term_variants': [],
        'listener_term_variants': [], 'usage_note': '', 'from_chapter_number': 1,
        'valid_from_day': 7, 'speaker_character_id': speaker, 'listener_character_id': listener}
    created = client.post(set_path, json=create_body)
    assert created.status_code == 201
    set_result = _area_node(client, seed, r"""
const field = key => {
  const info=dialog.querySelector('[data-info="'+key+'"]');
  if (!info) return null;
  return info.parentElement.parentElement.querySelector('input,select,textarea');
};
const choice = (el,value) => {el.value=String(value);el.dispatchEvent('change');};
await render(['address',data.ids.ngoc]);
await openRow(data.ids.minh);
const missing=root.querySelector(`#ca-term-${data.ids.ngoc}-${data.ids.minh}`);
if (!missing) throw new Error('Thiếu dòng xưng hô với Minh');
missing.click(); await new Promise(r=>setTimeout(r,30));
const pick=field('xh_from');
const options=pick.options.map(n=>n.textContent);
const initial=pick.value;
choice(pick,1);
const known={dayField:!!field('xh_day'),value:pick.value};
choice(pick,2);
const day=field('xh_day');
const unknown={value:String(day.value),required:day.required,disabled:day.disabled,text:visibleText(dialog),
  hasInfo:!!dialog.querySelector('[data-info="xh_day"]')};
choice(pick,1);
field('xh_self').value='chị'; field('xh_call').value='em';
await click('Lưu',dialog);
console.log(JSON.stringify({options,initial,known,unknown,writes}));
""", responses=before, writes={f'POST {set_path}': {'status': 201, 'body': created.json()}})
    assert set_result['initial'] == '' and 'Từ đầu truyện' in set_result['options']
    assert 'Chương 1' in set_result['options'] and 'Chương 2' in set_result['options']
    assert set_result['known'] == {'dayField': False, 'value': '1'}
    assert set_result['unknown']['value'] == '9' and set_result['unknown']['required']
    assert not set_result['unknown']['disabled'] and set_result['unknown']['hasInfo']
    assert 'Ngày truyện' in set_result['unknown']['text']
    assert set_result['writes'] == [{'url': set_path, 'method': 'POST', 'body': create_body}]

    before_change = _character_area_responses(client, book_id)
    change_path = f"/api/address_terms/{created.json()['id']}/change"
    change_body = {'self_term': 'tôi', 'listener_term': 'bạn', 'self_term_variants': [],
        'listener_term_variants': [], 'usage_note': '', 'from_chapter_number': 2,
        'valid_from_day': 10, 'change_reason': 'Đổi vai vế'}
    changed = client.post(change_path, json=change_body)
    assert changed.status_code in (200, 201)
    change_result = _area_node(client, seed, r"""
// Harness mô phỏng kiểm tra ô bắt buộc của trình duyệt, không vá dữ liệu API.
ctx.HTMLElement.prototype.reportValidity=function(){ return !this.required || String(this.value).trim()!==''; };
const field=key=>{
  const info=dialog.querySelector('[data-info="'+key+'"]');
  return info?.parentElement.parentElement.querySelector('input,select,textarea');
};
await render(['address',data.ids.ngoc]);
await openRow(data.ids.minh);
const change=button('Đổi từ chương…');
change.click(); await new Promise(r=>setTimeout(r,30));
const pick=field('xh_from');
const options=pick.options.map(n=>n.textContent);
pick.value='2'; pick.dispatchEvent('change');
const day=field('xh_day');
const defaultDay=String(day.value);
day.value=''; await click('Lưu',dialog);
const writesWhenEmpty=writes.length;
day.value='10';
field('xh_self').value='tôi'; field('xh_call').value='bạn'; field('xh_reason').value='Đổi vai vế';
await click('Lưu',dialog);
console.log(JSON.stringify({options,defaultDay,writesWhenEmpty,writes}));
""", responses=before_change, writes={f'POST {change_path}': {'status': changed.status_code, 'body': changed.json()}})
    assert 'Từ đầu truyện' not in change_result['options']
    assert change_result['defaultDay'] == '9' and change_result['writesWhenEmpty'] == 0
    assert change_result['writes'] == [{'url': change_path, 'method': 'POST', 'body': change_body}]
    after_change = _get_json(client, f'{book_path}/address_terms')
    assert any(t['from_chapter_number'] == 2 and t['valid_from_day'] == 10 for t in after_change)


def test_trash_uses_real_dates_and_has_restore_and_purge(_character_area_book):
    client, db_path, seed = _character_area_book
    book_id = seed['book_id']
    first = client.post(f'/api/books/{book_id}/characters', json={'name': 'Người có ngày'}).json()
    second = client.post(f'/api/books/{book_id}/characters', json={'name': 'Người không ngày'}).json()
    for person in (first, second):
        assert client.delete(f"/api/characters/{person['id']}").status_code == 204
    with closing(open_database(db_path)) as conn:
        conn.execute("DELETE FROM author_edit WHERE target_id=? AND action='delete'", (second['id'],))
        conn.commit()
    before = _character_area_responses(client, book_id)
    restore_url = f"/api/characters/{first['id']}/undelete"
    purge_url = f"/api/characters/{second['id']}/purge"
    restored = client.post(restore_url)
    assert restored.status_code == 204
    after_restore = _character_area_responses(client, book_id)
    purged = client.post(purge_url)
    assert purged.status_code == 204
    after_purge = _character_area_responses(client, book_id)
    out = _area_node(client, seed, r"""
await render(['trash']);
const rows=root.querySelectorAll('.ca-trash-list li').map(row=>visibleText(row));
const current=next.at(-1);
const initialButtons=buttons().map(n=>n.textContent);
const personRow=name=>root.querySelectorAll('.ca-trash-list li').find(row=>row.querySelector('b').textContent===name);
await click('Lấy lại',personRow('Người có ngày'));
const restoredText=text();
await click('Xóa hẳn…',personRow('Người không ngày'));
const confirmation={body:visibleText(dialog),writes:writes.length};
await click('Thôi',dialog);
const cancelled={text:text(),writes:writes.length};
await click('Xóa hẳn…',personRow('Người không ngày'));
await click('Xóa hẳn',dialog);
console.log(JSON.stringify({rows,current,buttons:initialButtons,restoredText,confirmation,cancelled,
  writes,finalText:text(),finalRule:next.at(-1)}));
""", responses=before, writes={
        f'POST {restore_url}': [{'status': restored.status_code, 'body': None, 'after': after_restore}],
        f'POST {purge_url}': [{'status': purged.status_code, 'body': None, 'after': after_purge}],
    })
    assert out['current'] == {'key': 'trash', 'id': 'has_people'}
    assert out['buttons'].count('Lấy lại') == 2
    assert any('Xóa hẳn' in label for label in out['buttons'])
    assert any('Người có ngày' in row and 'bỏ vào ngày' in row for row in out['rows'])
    assert any('Người không ngày' in row and 'bỏ vào ngày' not in row for row in out['rows'])
    assert 'Người có ngày' not in out['restoredText'] and 'Người không ngày' in out['restoredText']
    assert 'Xóa hẳn Người không ngày?' in out['confirmation']['body']
    assert 'Việc này không lấy lại được.' in out['confirmation']['body']
    assert out['confirmation']['writes'] == out['cancelled']['writes'] == 1
    assert 'Người không ngày' in out['cancelled']['text']
    assert out['writes'] == [{'url': restore_url, 'method': 'POST', 'body': None},
                             {'url': purge_url, 'method': 'POST', 'body': None}]
    assert 'Người không ngày' not in out['finalText']
    assert out['finalRule'] == {'key': 'trash', 'id': 'nothing'}


def test_acts_editor_has_four_roles_and_narrator_lock(_character_area_book):
    client, db_path, seed = _character_area_book
    book_id = seed['book_id']
    with closing(open_database(db_path)) as conn:
        act = conn.execute("SELECT id FROM plot_unit WHERE book_id=? AND level='act' AND status='active'",
                           (book_id,)).fetchone()
        assert act
        create_character(conn, book_id, {'name': 'Người chưa xếp', 'tier': 'support'})
    before = _character_area_responses(client, book_id)
    url = f"/api/plot_units/{act['id']}"
    body = {'cast_json': {'focus': [seed['ngoc']['id']], 'may_appear': [seed['minh']['id']],
                          'absent': [seed['tho']['id']]}}
    saved = client.put(url, json=body)
    assert saved.status_code == 200
    after = _character_area_responses(client, book_id)
    out = _area_node(client, seed, r"""
await render(['acts']);
const initial=next.at(-1);
await click('Lập danh sách hồi 1');
const editing=next.at(-1);
const picks=()=>root.querySelectorAll('.ca-roles input');
const labels=root.querySelectorAll('.ca-roles label').map(n=>n.textContent);
const locked=picks().filter(n=>n.disabled).map(n=>({role:n.value,person:n.parentElement.parentElement.getAttribute('aria-label'),
  why:root.querySelector('#'+n.getAttribute('aria-describedby')).textContent}));
const choose=(id,role)=>{const n=root.querySelector('#ca-role-'+id+'-'+role); n.checked=true; n.dispatchEvent('change');};
choose(data.ids.ngoc,'focus');
choose(data.ids.minh,'may_appear');
choose(data.ids.tho,'absent');
await click('Lưu danh sách hồi 1');
const summary=root.querySelectorAll('.ca-role-sum dd').map(n=>n.textContent);
await click(messages.cast_edit.title);
const storedRoles=picks().filter(n=>n.checked).map(n=>({role:n.value,person:n.parentElement.parentElement.getAttribute('aria-label')}));
console.log(JSON.stringify({initial,editing,labels,locked,writes,summary,storedRoles}));
""", responses=before, writes={f'PUT {url}': [{'status': saved.status_code, 'body': saved.json(), 'after': after}]})
    assert out['initial']['key'] == 'acts' and out['initial']['id'] != 'nothing'
    assert out['editing'] == {'key': 'acts', 'id': 'editing'}
    for role in ('Trọng tâm', 'Có thể xuất hiện', 'Vắng mặt cả hồi', 'Chưa xếp'):
        assert out['labels'].count(role) == 4
    [locked] = out['locked']
    assert locked['role'] == 'absent' and 'Ngọc' in locked['person'] and 'là người kể' in locked['why']
    assert out['summary'] == ['Ngọc', 'Minh', 'Ông Thợ', 'Người chưa xếp']
    assert out['writes'] == [{'url': url, 'method': 'PUT', 'body': body}]
    for name, role in (('Ngọc', 'focus'), ('Minh', 'may_appear'), ('Ông Thợ', 'absent'), ('Người chưa xếp', 'none')):
        assert any(row['role'] == role and name in row['person'] for row in out['storedRoles'])


def test_state_ai_pinned_tag_matches_words_and_unpin_menu_writes(_character_area_book):
    from app.world import create_state_row

    client, db_path, seed = _character_area_book
    with closing(open_database(db_path)) as conn:
        row = create_state_row(conn, seed['book_id'], {'subject_character_id': seed['ngoc']['id'],
            'attr_key': 'mood', 'value': 'Chờ tin từ bến đò', 'source': 'ai', 'from_chapter_number': 1})
    url = f"/api/state_rows/{row['id']}"
    response = client.put(url, json={'pinned': 0})
    assert response.status_code == 200
    assert client.put(url, json={'pinned': 1}).status_code == 200
    out = _area_node(client, seed, r"""
await render([data.ids.ngoc]);
const initial=text();
const line=()=>root.querySelectorAll('.ca-line').find(n=>n.textContent.includes('Chờ tin từ bến đò'));
line().querySelector('.ca-line-h').click();
await new Promise(r=>setTimeout(r,30));
const opened=visibleText(line());
const actions=buttons(line()).map(b=>b.textContent);
await click(messages.char_unpin_action.title,line());
console.log(JSON.stringify({initial,opened,actions,writes}));
""", writes={f'PUT {url}': {'status': response.status_code, 'body': response.json()}})
    assert 'Đã ghim' in out['initial']
    assert 'Cập nhật sổ truyện vẫn sửa' in out['opened'] and 'vẫn sửa' not in out['initial']
    assert 'máy ghi sau chương 1' in out['opened'] and 'máy ghi' not in out['initial']
    assert 'Xem ở Sổ đã đổi, chương 1' in out['actions']
    assert 'câu làm chứng' not in out['initial']
    assert 'Bỏ ghim' in out['actions']
    assert out['writes'] == [{'url': url, 'method': 'PUT', 'body': {'pinned': 0}}]

def test_character_screens_info_and_labels(_character_area_book):
    client, _, seed = _character_area_book
    result = _area_node(client, seed, r"""
const scans=[];
for(const parts of [[],[data.ids.ngoc,'profile'],[data.ids.ngoc,'relations'],[data.ids.ngoc,'history'],
                    ['presence'],['acts'],['address'],['trash']]) {
  await render(parts);
  const audit=ctx._uiAuditKitDom(root);
  scans.push({parts,issues:ctx._uiScanDisplayText(text(),{checkSampleStory:false}).issues,
    missing:audit.missingInfoKeys,fields:audit.fieldsMissingInfo,count:root.querySelectorAll('.i-btn').length});
}
console.log(JSON.stringify({scans,next}));
""")
    for row in result["scans"]:
        assert not row["issues"], row
        assert not row["missing"] and not row["fields"], row
        assert row["count"] > 0, row
    assert result["next"][-1] == {"key": "trash", "id": "nothing"}


def test_inline_profile_impact_and_checklist(_character_area_book):
    client, _, seed = _character_area_book
    person = seed["ngoc"]["id"]
    path = f"/api/characters/{person}"
    assert client.put(path, json={"core_json": {"identity": "Lái đò"}}).status_code == 200
    assert client.post(path + "/state_rows", json={"attr_key": "mood", "value": "Bồn chồn"}).status_code == 201
    before = _character_area_responses(client, seed["book_id"])
    body = {"core_json": {"identity": "Người giữ đèn"}}
    saved = client.put(path, json=body)
    assert saved.status_code == 200
    out = _area_node(client, seed, r"""
await render([data.ids.ngoc,'profile']);
const first=root.querySelector('.fb');
await click('Sửa',first);
const editing=next.at(-1).id;
input(first,'textarea','Người giữ đèn');
await click('Lưu',first);
const confirmation=visibleText(dialog);
await click('Lưu',dialog);
const key='novelapp_recheck_'+data.ids.ngoc;
const stored=JSON.parse(ctx.localStorage.getItem(key));
const pending=text();
const rule=root.querySelector('.next').dataset.ruleId;
await click('Đánh dấu đã xem');
console.log(JSON.stringify({editing,confirmation,stored,pending,rule,writes,left:ctx.localStorage.getItem(key),done:text()}));
""", responses=before, writes={f"PUT {path}": {"body": saved.json()}})
    assert out["editing"] == "editing"
    assert 'Lưu "Thông tin cơ bản" của Ngọc?' in out["confirmation"]
    assert out["writes"] == [{"url": path, "method": "PUT", "body": body}]
    assert out["stored"] == [{"kind": "now", "chapter_id": None, "target_id": person, "done": False}]
    assert "Nên xem lại" in out["pending"] and out["rule"] == "open_recheck"
    assert out["left"] is None and "Đánh dấu đã xem" not in out["done"]


def test_pending_character_and_stale_proposal_drawer(_character_area_book):
    from app.storage import create_chapter, save_chapter_content

    client, db_path, seed = _character_area_book
    with closing(open_database(db_path)) as conn:
        version = conn.execute("SELECT current_chapter_version_id FROM chapter WHERE id=?",
                               (seed["ch1"]["id"],)).fetchone()[0]
        for who, kind, payload in (
            ("ngoc", "core_change", {"field": "identity", "to": "Người giữ đèn", "reason": "Đổi việc", "input_hash": "old"}),
            ("minh", "core_draft", {"fields": {"identity": "Thuyền trưởng"}}),
            ("minh", "core_change", {"field": "identity", "to": "Người lái tàu", "reason": "Việc riêng của Minh"}),
            ("tho", "character_new", {"name": "Ông Thợ"}),
        ):
            conn.execute("INSERT INTO proposal(book_id,chapter_version_id,kind,character_id,payload_json,status,created_at) "
                         "VALUES (?,?,?,?,?,'pending','2026-01-01T00:00:00Z')",
                         (seed["book_id"], version, kind, seed[who]["id"], json.dumps(payload)))
        conn.commit()
    script = r"""
await render([data.ids.tho]);
const options=root.querySelectorAll('.ca-card input').filter(b=>b.type==='radio').map(b=>b.checked);
await render([data.ids.minh,'profile']);
const draft=text();
await render([data.ids.ngoc]);
root.querySelector('.next button').click();
const opened=navigated.at(-1);
await render([data.ids.ngoc,'proposals']);
const panel=root.querySelector('.ca-props');
const regen=button('Soạn lại đề xuất',panel);
console.log(JSON.stringify({options,draft,opened,next,stale:visibleText(panel),all:panel.textContent,
    locked:regen.disabled || regen.getAttribute('aria-disabled')==='true'}));
"""
    fresh = _area_node(client, seed, script)
    assert fresh["options"] == [False, True, False]
    assert "Hồ sơ soạn sẵn" in fresh["draft"]
    assert [row["id"] for row in fresh["next"]] == ["open_is_new", "open_core_draft"] + ["open_has_proposals"] * 2
    assert fresh["opened"].endswith("/proposals")
    assert "Đề xuất này có thể đã cũ." in fresh["stale"] and not fresh["locked"]
    assert "Người giữ đèn" in fresh["stale"] and "Đổi việc" in fresh["stale"]
    assert "Minh" not in fresh["all"] and "Người lái tàu" not in fresh["all"] and "undefined" not in fresh["all"]
    with closing(open_database(db_path)) as conn:
        later = create_chapter(conn, seed["book_id"], "Sang sông")
        save_chapter_content(conn, later["id"], "Mưa tạnh.")
    older = _area_node(client, seed, script)
    assert older["locked"] and "Chỉ chương mới nhất" in older["stale"]

def test_history_accept_restore_and_undo_with_server_snapshots(_character_area_book):
    client, db_path, seed = _character_area_book
    book, person = seed["book_id"], seed["ngoc"]["id"]
    path = f"/api/characters/{person}"
    history = path + "/edit_history"
    assert client.put(path, json={"core_json": {"identity": "Lái đò"}}).status_code == 200
    with closing(open_database(db_path)) as conn:
        version = conn.execute("SELECT current_chapter_version_id FROM chapter WHERE id=?",
                               (seed["ch1"]["id"],)).fetchone()[0]
        proposal = conn.execute(
            "INSERT INTO proposal(book_id,chapter_version_id,kind,character_id,payload_json,status,created_at) "
            "VALUES (?,?,'core_change',?,?,'pending','2026-01-01T00:00:00Z')",
            (book, version, person, json.dumps({"field": "identity", "to": "Giữ đèn"}))).lastrowid
        conn.commit()
    assert client.post(f"/api/proposals/{proposal}/accept", json={"value": "Giữ đèn"}).status_code == 200
    before = _character_area_responses(client, book)
    queue, expected = [], []
    for value in ("Lái đò", "Giữ đèn"):
        latest = _get_json(client, history)[0]
        body = {key: latest[key] for key in ("source", "id")}
        response = client.post(history + "/restore", json=body)
        assert response.json()["core_json"]["identity"] == value
        expected.append(body)
        queue.append({"body": response.json(), "after": _character_area_responses(client, book)})
    out = _area_node(client, seed, r"""
await render([data.ids.ngoc,'history']);
const initial=text();
const first=root.querySelector('.ca-card .srow-h');
first.click();
await click('Khôi phục bản trước',root.querySelector('.ca-card'));
const toast=h.toasts.at(-1);
await toast.opts.onUndo();
console.log(JSON.stringify({initial,writes,restored:toast.msg}));
""", responses=before, writes={"POST " + history + "/restore": queue})
    assert "Bạn sửa" in out["initial"] and "Bạn nhận đề xuất của AI" in out["initial"]
    assert [w["body"] for w in out["writes"]] == expected
    assert "Đã khôi phục" in out["restored"]


def test_matrix_long_act_focus_threshold_and_gap(_character_area_book):
    from app.storage import create_chapter, save_chapter_content

    client, db_path, seed = _character_area_book
    book = seed["book_id"]
    with closing(open_database(db_path)) as conn:
        act = conn.execute("SELECT id FROM plot_unit WHERE book_id=? AND level='act'", (book,)).fetchone()[0]
        cast = dict(focus=[seed["ngoc"]["id"]], may_appear=[], absent=[])
        conn.execute("UPDATE plot_unit SET planned_chapters=26,cast_json=? WHERE id=?", (json.dumps(cast), act))
        conn.execute("UPDATE chapter SET plot_unit_id=? WHERE book_id=?", (act, book))
        for number in range(2, 27):
            chapter = create_chapter(conn, book, f"Qua sông {number}")
            conn.execute("UPDATE chapter SET plot_unit_id=? WHERE id=?", (act, chapter["id"]))
            if number <= 11:
                save_chapter_content(conn, chapter["id"], "Mưa vẫn rơi.")
        conn.commit()
    result = _area_node(client, seed, r"""
await render(['presence']);
const warnings=root.querySelectorAll('.ca-warn').map(c=>c.textContent);
const rules=[next.at(-1).id];
await render(['cast','1']);
const headings=()=>root.querySelectorAll('thead th').slice(2).map(t=>t.textContent);
const page1=headings();
root.querySelector('#ca-page-1').click();
await new Promise(r=>setTimeout(r,30));
const page2=headings();
await render(['acts']);
rules.push(next.at(-1).id);
console.log(JSON.stringify({rules,warnings,page1,page2}));
""")
    assert result["rules"] == ["focus_flag", "focus_flag"]
    assert any("1 trong 11" in w for w in result["warnings"])
    assert any("vắng 10 chương" in w for w in result["warnings"])
    assert result["page1"] == [str(i) for i in range(1, 25)]
    assert result["page2"] == ["25", "26"]


def test_next_rules_by_book_and_pending_person(_character_area_book):
    client, db_path, seed = _character_area_book
    book = seed["book_id"]
    with closing(open_database(db_path)) as conn:
        empty = create_book(conn, "Chưa mở truyện")
    result = _area_node(client, {**seed, "book_id": empty["id"]}, r"""
for(const parts of [[],['address'],['presence'],['trash']]) await render(parts);
console.log(JSON.stringify(next.map(n=>n.id)));
""")
    assert result == ["no_character", "no_character", "no_character", "nothing"]
    path = f"/api/characters/{seed['ngoc']['id']}"
    body = {"core_json": {"identity": "Người chở đò", "knowledge_voice": "Nói chậm rãi."}}
    assert client.put(path, json=body).status_code == 200
    rules = _area_node(client, seed, r"""
for (const parts of [[],['presence'],['acts'],['address']]) await render(parts);
console.log(JSON.stringify(next.map(n=>n.id)));
""")
    assert rules == ["act_without_cast", "cast_missing", "cast_missing", "act_without_cast"]
    with closing(open_database(db_path)) as conn:
        cast = dict(focus=[seed["ngoc"]["id"]], may_appear=[], absent=[])
        conn.execute("UPDATE plot_unit SET cast_json=? WHERE book_id=? AND level='act'", (json.dumps(cast), book))
        conn.commit()
    calm = _area_node(client, seed, r"""
for(const parts of [[],['presence'],['acts']]) await render(parts);
console.log(JSON.stringify(next.map(n=>n.id)));
""")
    assert calm == ["nothing", "nothing", "nothing"]
    with closing(open_database(db_path)) as conn:
        version = conn.execute("SELECT current_chapter_version_id FROM chapter WHERE id=?",
                               (seed["ch1"]["id"],)).fetchone()[0]
        for person, kind, payload in (("minh", "core_change", {"field": "identity", "to": "Người đi xa"}),
                                      ("tho", "character_new", {"name": "Ông Thợ"})):
            conn.execute("INSERT INTO proposal(book_id,chapter_version_id,kind,character_id,payload_json,status,created_at) "
                         "VALUES (?,?,?,?,?,'pending','2026-01-01')",
                         (book, version, kind, seed[person]["id"], json.dumps(payload)))
            conn.commit()
            result = _area_node(client, seed, "await render([]);console.log(JSON.stringify(next.at(-1)));")
            assert result["id"] == ("other_is_new" if person == "tho" else "other_has_proposals")



def test_extra_promotion_and_last_design(_character_area_book):
    from tests.test_card_suggest import _sample_ai_card_payload

    client, db_path, seed = _character_area_book
    extra = f"/api/characters/{seed['tho']['id']}"
    assert client.put(extra, json={"core_json": {"snapshot": "Thợ đóng đò."}}).status_code == 200
    with closing(open_database(db_path)) as conn:
        design = dict(_sample_ai_card_payload(), created_at="2020-01-01T00:00:00Z")
        conn.execute("UPDATE character SET last_card_suggestion_json=? WHERE id=?",
                     (json.dumps(design), seed["ngoc"]["id"]))
        conn.commit()
    assert client.put(f"/api/characters/{seed['ngoc']['id']}",
                      json={"core_json": {"identity": "Người giữ đèn"}}).status_code == 200
    before = _character_area_responses(client, seed["book_id"])
    saved = client.put(extra, json={"tier": "support"})
    assert saved.json()["core_json"]["identity"] == "Thợ đóng đò."
    out = _area_node(client, seed, r"""
await render([data.ids.ngoc,'profile']);
await click('Nhờ AI');
await click(messages.cs_last_menu.title+messages.char_ai_last.title,menu);
await render([data.ids.ngoc,'design']);
const design=visibleText(root.querySelector('.ca-props'));
await click('Thêm nhân vật');
await click('Nâng người thoáng qua',dialog);
await click(messages.lift_button.title,dialog);
console.log(JSON.stringify({design,writes,navigated}));
""", responses=before, writes={"PUT " + extra: {"body": saved.json()}})
    assert "Bản thiết kế này có thể đã cũ" in out["design"]
    assert "Thông tin cơ bản" in out["design"] and "Bạn sửa mục này lúc" in out["design"]
    assert out["writes"] == [{"url": extra, "method": "PUT", "body": {"tier": "support"}}]
    assert out["navigated"][-1].endswith(f"/characters/{seed['tho']['id']}")


def test_new_person_matching_name_merge_counts(_character_area_book):
    client, db_path, seed = _character_area_book
    person, target = seed["tho"]["id"], seed["ngoc"]["id"]
    with closing(open_database(db_path)) as conn:
        conn.execute("UPDATE character SET name='Bác Ngọc' WHERE id=?", (person,))
        conn.execute("INSERT INTO proposal(book_id,chapter_version_id,kind,character_id,payload_json,status,created_at) "
                     "SELECT book_id,current_chapter_version_id,'character_new',?,?,'pending','2026-01-01' "
                     "FROM chapter WHERE id=?", (person, json.dumps({"name": "Bác Ngọc"}), seed["ch1"]["id"]))
        conn.commit()
    usage = f"/api/characters/{person}/usage?into_character_id={target}"
    out = _area_node(client, seed, r"""
await render([data.ids.tho]);
const radios=root.querySelectorAll('.ca-card input').filter(b=>b.type==='radio');
const optionsText=text();
const words=['new_opt_old','new_opt_keep','new_opt_delete'].map(id=>ctx._uiGetMessage(id,{other:'Ngọc'}));
await click('Làm theo lựa chọn');
console.log(JSON.stringify({options:radios.map(b=>b.checked),dialog:visibleText(dialog),optionsText,words}));
""", extra_paths=[usage])
    assert out["options"] == [True, False, False]
    for message in out["words"]:
        assert message["title"] in out["optionsText"] and message["body"] in out["optionsText"]
    assert "Gộp vào Ngọc" in out["dialog"] and "Cảnh1" in out["dialog"]
    assert "không hoàn tác được" in out["dialog"]


def test_locked_past_button_cannot_open_dialog_or_navigate(tmp_path):
    client, db_path, _ = _setup_authed_client(tmp_path)
    with closing(open_database(db_path)) as conn:
        book = create_book(conn, "Chưa viết")
        person = create_character(conn, book["id"], {"name": "Ngọc", "tier": "main"})
    seed = dict(book_id=book["id"], ngoc=person, minh=person, tho=person)
    out = _area_node(client, seed, r"""
await render([data.ids.ngoc]);
await click('⋯',root.querySelector('.ca-card'));
const past=buttons(menu).find(b=>b.textContent.startsWith(messages.asof_menu.title));
let blocked=false;
past.dispatchEvent({type:'click',target:past,preventDefault(){},stopImmediatePropagation(){blocked=true;}});
await new Promise(r=>setTimeout(r,30));
console.log(JSON.stringify({blocked,hidden:dialog.hidden,navigated,reason:past.textContent.includes(messages.asof_no_chapter.title)}));
""")
    assert out == {"blocked": True, "hidden": True, "navigated": [], "reason": True}


def test_state_effect_and_draft_save_with_undo(_character_area_book):
    client, db_path, seed = _character_area_book
    person = seed["minh"]["id"]
    body = {"fields": {"identity": "Người chèo đò"}}
    with closing(open_database(db_path)) as conn:
        proposal = conn.execute(
            "INSERT INTO proposal(book_id,chapter_version_id,kind,character_id,payload_json,status,created_at) "
            "SELECT book_id,current_chapter_version_id,'core_draft',?,?,'pending','2026-01-01' FROM chapter WHERE id=?",
            (person, json.dumps(body), seed["ch1"]["id"])).lastrowid
        conn.commit()
    before = _character_area_responses(client, seed["book_id"])
    accept = f"/api/proposals/{proposal}/accept"
    undo = f"/api/characters/{person}/core_undo"
    saved = client.post(accept, json=body)
    assert saved.status_code == 200
    after = _character_area_responses(client, seed["book_id"])
    restored = client.post(undo)
    assert restored.status_code == 200 and restored.json()["core_json"] == seed["minh"]["core_json"]
    out = _area_node(client, seed, r"""
await render([data.ids.ngoc]);
await click('Thêm tình trạng');
const effect=visibleText(dialog);
await click('Thôi',dialog);
await render([data.ids.minh,'profile']);
await click('Lưu hồ sơ');
const toast=h.toasts.at(-1);
await toast.opts.onUndo();
console.log(JSON.stringify({effect,msg:toast.msg,writes}));
""", responses=before, writes={"POST " + accept: {"body": saved.json(), "after": after},
                                "POST " + undo: {"body": restored.json()}})
    assert "Từ chương 2 trở đi." in out["effect"] and "Chương 1 đến chương 1 và sổ" in out["effect"]
    assert out["msg"] == "Đã lưu hồ sơ của Minh."
    assert [w["url"] for w in out["writes"]] == [accept, undo] and out["writes"][0]["body"] == body


def test_history_only_shows_editable_fields_and_color_name(_character_area_book):
    client, db_path, seed = _character_area_book
    person = seed["ngoc"]["id"]
    path = f"/api/characters/{person}"
    assert client.put(path, json={"generation": "young_adult", "dialogue_color_slot": 2}).status_code == 200
    with closing(open_database(db_path)) as conn:
        assert conn.execute("SELECT 1 FROM author_edit WHERE target_table='character' AND target_id=? AND field='generation'",
                            (person,)).fetchone()
    history = _get_json(client, path + "/edit_history")
    assert {r["field"] for r in history} >= {"generation", "dialogue_color_slot"}
    out = _area_node(client, seed, r"""
await render([data.ids.ngoc,'history']);
const card=root.querySelector('.ca-card');
console.log(JSON.stringify({all:card.textContent,rows:card.querySelectorAll('.srow-h').length,
  restore:card.querySelectorAll('button').filter(b=>b.textContent==='Khôi phục bản trước').length}));
""")
    assert out["rows"] == out["restore"] == 1
    assert "young_adult" not in out["all"] and "generation" not in out["all"]
    assert "Màu lời thoại" in out["all"] and "Vàng" in out["all"]


def test_two_profile_saves_merge_pending_and_reopen_reviewed_items(_character_area_book):
    client, db_path, seed = _character_area_book
    person, book = seed["ngoc"]["id"], seed["book_id"]
    path = f"/api/characters/{person}"
    assert client.post(path + "/state_rows", json={"attr_key": "mood", "value": "Lo"}).status_code == 201

    def _proposal(field, value):
        with closing(open_database(db_path)) as conn:
            pid = conn.execute(
                "INSERT INTO proposal(book_id,chapter_version_id,kind,character_id,payload_json,status,created_at) "
                "SELECT book_id,current_chapter_version_id,'core_change',?,?,'pending','2026-01-01' FROM chapter WHERE id=?",
                (person, json.dumps({"field": field, "to": value}), seed["ch1"]["id"])).lastrowid
            conn.commit()
            return pid

    first, shared = _proposal("identity", "Lái đò"), _proposal("appearance", "Áo xanh")
    assert client.put(path, json={"core_json": {"identity": "Lái đò", "knowledge_voice": "Ít nói"}}).status_code == 200
    before = _character_area_responses(client, book)
    saved = client.put(path, json={"core_json": {"identity": "Canh bến"}})
    assert saved.status_code == 200
    assert client.post(f"/api/proposals/{first}/dismiss").status_code == 200
    last = _proposal("knowledge_voice", "Nói nhanh")
    middle = _character_area_responses(client, book)
    second = client.put(path, json={"core_json": {"knowledge_voice": "Nói chậm"}})
    assert second.status_code == 200
    out = _area_node(client, seed, r"""
await render([data.ids.ngoc,'profile']);
const save=async(i,value)=>{
  const field=root.querySelectorAll('.fb')[i];
  await click('Sửa',field);
  input(field,'textarea',value);
  await click('Lưu',field);
  await click('Lưu',dialog);
};
const items=()=>JSON.parse(ctx.localStorage.getItem('novelapp_recheck_'+data.ids.ngoc));
await save(0,'Canh bến');
await click('Đánh dấu đã xem');
const marked=items();
await save(1,'Nói chậm');
console.log(JSON.stringify({marked,items:items(),count:buttons().filter(b=>b.textContent==='Đánh dấu đã xem').length,writes}));
""", responses=before, writes={"PUT " + path: [{"body": saved.json(), "after": middle}, {"body": second.json()}]})
    assert out["marked"][0]["kind"] == "now" and out["marked"][0]["done"]
    assert len(out["writes"]) == 2 and out["count"] == len(out["items"]) == 4
    assert all(not item["done"] for item in out["items"])
    assert {(item["kind"], item["target_id"]) for item in out["items"]} == {
        ("now", person), ("proposal", first), ("proposal", shared), ("proposal", last),
    }
