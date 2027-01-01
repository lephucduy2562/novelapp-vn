/* ==========================================================================
   address_terms.js — Màn hình Thiết định › Xưng hô (#/world/address_terms)
   ========================================================================== */

function _parseVariantsInput(rawString) {
  if (!rawString) return [];
  return String(rawString)
    .split(",")
    .map((part) => part.trim())
    .filter((part) => part.length > 0);
}

function _hasContiguousPreviousTerm(targetTerm, allTerms) {
  if (
    targetTerm.valid_to_day !== null &&
    targetTerm.valid_to_day !== undefined
  ) {
    return false;
  }
  if (
    targetTerm.valid_from_day === null ||
    targetTerm.valid_from_day === undefined
  ) {
    return false;
  }
  return allTerms.some(
    (other) =>
      other.id !== targetTerm.id &&
      other.speaker_character_id === targetTerm.speaker_character_id &&
      other.listener_character_id === targetTerm.listener_character_id &&
      other.valid_to_day === targetTerm.valid_from_day
  );
}

/** Cách gọi đang dùng và các cặp còn thiếu một chiều, dùng chung cho cả khu Nhân vật. */
function _charLinks(a) {
  const open = a.asOf ? a.terms : a.terms.filter(t=>t.valid_to_day==null && t.to_chapter_number==null);
  const current = (x,y)=>open.find(t=>t.speaker_character_id===x && t.listener_character_id===y);
  const chapters = new Map(a.people.map(x=>[x.id,new Set()]));
  for (const m of a.presence.marks) chapters.get(m.character_id)?.add(m.chapter_id);
  const together = (x,y)=>[...chapters.get(x.id)].filter(id=>chapters.get(y.id).has(id));
  const score = (x,y)=>{
    const ids = together(x,y);
    return ids.length+(ids.includes(a.overview.next_chapter_id) ? a.presence.chapters.length : 0);
  };
  const missing = x=>a.people.filter(y=>x!==y && current(y.id,x.id) && !current(x.id,y.id)).sort((y,z)=>score(x,z)-score(x,y));
  return {current,together,missing};
}

const _charTermFrom = t => t.from_chapter_number ? _charText("xh_from_ch",{n:t.from_chapter_number}) : _charText("xh_from_start");
/** Câu "xưng …, gọi …" với hai cách gọi in đậm. */
function _charTermWords(term) {
  const [before,middle,after] = _charText("rel_terms",{self:"|",call:"|"}).split("|");
  return [before,_ce("b","",term.self_term),middle,_ce("b","",term.listener_term),after];
}

/** Lời báo ngay trong hộp, kèm con trỏ về ô cần sửa. */
function _charFormError() {
  const node = _ce("p","f-error");
  node.setAttribute("role","alert");
  const show = (text, input) => {
    node.textContent = text;
    input?.focus();
    return false;
  };
  return {node,show,clear:()=>{node.textContent = "";},
    terms:(self, call, optional = false) => {
      const s = self.value.trim(), c = call.value.trim();
      if (s && c || optional && !s && !c) return true;
      return s ? show(_charWords("xh_call_missing"),call) : show(_charWords("xh_self_missing"),self);
    }};
}

/** Đã lưu xong thì hộp phải đóng được, dù lần tải lại thẻ bị hỏng; nếu không, bấm Lưu nữa sẽ gửi trùng. */
async function _charAfterSave(a, otherId) {
  if (otherId) a.openRow?.(otherId,false);
  try { await a.reload(); }
  catch (err) { _uiShowSavedNotReloaded(err); }
}

/** Phần xưng hô của một chiều khi dòng quan hệ đang mở. */
function _charTermDetail(a, x, y, term) {
  const link = (id,label,run) => Object.assign(_cbtn(label,run,"link"),{id:"ca-"+id+"-"+x.id+"-"+y.id});
  if (!term) return [_ce("div","ca-line-b",
    link("term",_charText("rel_set",{name:x.name,other:y.name}),()=>_charAddressForm(a,x,y)))];
  const old = a.terms.filter(t=>t!==term && t.speaker_character_id===x.id && t.listener_character_id===y.id);
  const facts = [["xh_self_alt",term.self_term_variants.join(", ")],["xh_call_alt",term.listener_term_variants.join(", ")],
    ["xh_note",term.usage_note]].filter(([,value])=>value);
  return [_ce("p","",..._charTermWords(term),", ",_charTermFrom(term)),
    ...facts.map(([key,value])=>_ce("p","",_ce("span","ca-hint",UI_TEXT.info[key][0]),_uiCreateInfoButton(key)," ",value)),
    term.source==="ai_suggested" && term.from_chapter_number && _ce("p","ca-hint",_charText("xh_ai_note",{n:term.from_chapter_number})),
    old.length>0 && _ce("div","ca-hint",_charText("xh_hist_head"),
      _ce("ul","",...old.map(t=>_ce("li","",..._charTermWords(t),", ",_charTermFrom(t),t.change_reason && ". "+t.change_reason)))),
    _ce("div","ca-line-b",
      link("term",_charText("rel_edit"),()=>_charAddressForm(a,x,y,term)),
      link("change","Đổi từ chương…",()=>_charAddressForm(a,x,y,term,true)),
      link("purge",_charText("rel_delete"),async()=>{
        const prev = _hasContiguousPreviousTerm(term,a.terms) && old.find(t=>t.valid_to_day===term.valid_from_day);
        const args = {name:x.name,other:y.name,self:term.self_term,call:term.listener_term,
          prev:prev && _charText("rel_terms",{self:'"'+prev.self_term+'"',call:'"'+prev.listener_term+'"'})};
        if (!await _uiConfirm({title:_charText("xh_delete_title"),body:_charWords(prev ? "xh_delete_body_prev" : "xh_delete_body",args),
          danger:true,confirmLabel:"Xóa"})) return;
        await _charWrite("/api/address_terms/"+term.id+"/purge");
        await _charAfterSave(a);
        _charFocus("ca-term-"+x.id+"-"+y.id);
      }))];
}

/** Chọn người kia và chiều còn thiếu, rồi mở hộp đặt xưng hô. */
function _charAddressPick(a, rows) {
  const p = a.person;
  const box = _cc();
  const pick = _cselect(box,"Người kia","xh_page",Object.fromEntries(rows.map(r=>[r.q.id,r.q.name])));
  const area = _cc();
  box.appendChild(area);
  const row = () => rows.find(r=>r.q.id===Number(pick.value));
  let side;
  const draw = () => {
    const {q,out,back} = row();
    area.replaceChildren();
    side = _cselect(area,"Ai nói với ai","xh_miss",{...(!out && {out:_charText("rel_side",{name:p.name,other:q.name})}),
      ...(!back && {back:_charText("rel_side",{name:q.name,other:p.name})})});
  };
  draw();
  pick.addEventListener("change",draw);
  _cdialog("Đặt xưng hô",box,"Tiếp tục",async()=>{
    const {q} = row();
    const people = side.value==="out" ? [p,q] : [q,p];
    _uiCloseDialog();
    await _charAddressForm(a,...people);
    return false;
  });
}

/** Hộp đặt, sửa, đổi cách gọi; màn dàn ý cũng mở hộp này. */
async function _charAddressForm(a,x,y,term,change=false) {
  const args = {name:x.name,other:y.name};
  const box = _cc();
  const isEdit = term && !change;
  const token = _uiGetRouteToken();
  const chapters = await callApi(a.book+"/chapters");
  let pick, day;
  const selected = ()=>chapters.find(c=>c.number===Number(pick.value));
  if (!isEdit) {
    const choices = Object.fromEntries(chapters.filter(c=>!c.deleted).map(c=>[c.number,"Chương "+c.number]));
    if (!change) choices[""]="Từ đầu truyện";
    pick = _cselect(box,"Bắt đầu từ","xh_from",choices,change ? chapters.at(-1)?.number : "");
    const days = _cc();
    box.appendChild(days);
    const update = ()=>{
      days.replaceChildren();
      day=null;
      const chapter=selected();
      if (!chapter || chapter.story_day_start!=null) return;
      const latest=chapters.find(c=>c.number===a.latest);
      day=_cfield(days,"xh_day",latest?.story_day_end ?? "");
      day.type="number";
      day.step="1";
      day.required=true;
      days.appendChild(_ce("small","",_charWords("xh_from_no_day",{n:chapter.number,m:a.latest})));
    };
    update();
    pick.addEventListener("change",update);
  } else box.appendChild(_ce("p","",_charText("xh_edit_note")));
  const suggestions = _cc();
  box.appendChild(suggestions);
  const main = _ce("div","ca-two"), more = _ce("div","ca-two");
  box.append(main,more);
  const self = _cfield(main,"xh_self",term?.self_term);
  const call = _cfield(main,"xh_call",term?.listener_term);
  const selfAlt = _cfield(more,"xh_self_alt",term?.self_term_variants.join(", "));
  const callAlt = _cfield(more,"xh_call_alt",term?.listener_term_variants.join(", "));
  const note = _cfield(box,"xh_note",term?.usage_note,true,400);
  const reason = change && _cfield(box,"xh_reason","",true,200);
  const fail = _charFormError();
  box.appendChild(fail.node);
  if (!term) {
    const data = await callApi(a.book+"/address_suggestions?speaker_character_id="+x.id+"&listener_character_id="+y.id);
    const hint = _buildAddressSuggestionBox({data,onUse:(s,side,alt)=>{
      self.value=side==="self"?alt:s.self_term;
      call.value=side==="listener"?alt:s.listener_term;
      selfAlt.value=_filterSuggestionVariantsAgainstPrimary(s.self_term_variants,self.value).join(", ");
      callAlt.value=_filterSuggestionVariantsAgainstPrimary(s.listener_term_variants,call.value).join(", ");
      note.value=s.usage_note || "";
      _charTyped = true;
    }});
    if (hint) suggestions.appendChild(hint);
  }
  if (_uiGetRouteToken()!==token) return;
  _cdialog(_charText(change?"xh_change_title":term?"xh_edit_title":"xh_set_title",args),box,"Lưu",async()=>{
    fail.clear();
    if (!fail.terms(self,call)) return false;
    if (change && !reason.value.trim()) return fail.show(_charWords("xh_change_reason_missing"),reason);
    if (day && !day.reportValidity()) return false;
    const body = {self_term:self.value, listener_term:call.value, self_term_variants:_parseVariantsInput(selfAlt.value),
      listener_term_variants:_parseVariantsInput(callAlt.value),usage_note:note.value};
    if (!isEdit) {
      body.from_chapter_number = selected()?.number ?? null;
      body.valid_from_day = day ? Number(day.value) : selected()?.story_day_start ?? null;
    }
    if (change) body.change_reason=reason.value;
    if (!term) Object.assign(body,{speaker_character_id:x.id,listener_character_id:y.id});
    await _charWrite(term?"/api/address_terms/"+term.id+(change?"/change":""):a.book+"/address_terms",body,isEdit?"PUT":"POST");
    const other = a.person?.id===x.id ? y.id : x.id;
    await _charAfterSave(a,other);
    return "ca-rel-"+other;
  },false,true);
}
