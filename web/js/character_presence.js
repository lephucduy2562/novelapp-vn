/* Khu Nhân vật. Mỗi lần mở màn dùng chung một bộ dữ liệu của sách. */
const _charTiers = {main: "Chính", support: "Phụ", extra: "Thoáng qua"};
const _charFields = {identity:"f_identity", knowledge_voice:"f_knowledge", inner_nature:"f_inner",
  appearance:"f_look", backstory:"f_past", snapshot:"f_sketch", notes:"f_note", name:"f_name",
  aliases:"f_alias", tier:"f_tier", age:"f_age", gender:"f_gender", dialogue_color_slot:"f_color"};
const _charGenders = {"":"Chưa rõ", male:"Nam", female:"Nữ", other:"Khác"};
const _charUrl = "#/world/characters";
const _charText = (key, args) => _uiGetMessage(key, args).title;
const _charWords = (key, args) => {
  const msg = _uiGetMessage(key, args);
  return [msg.title, msg.body].filter(Boolean).join(" ");
};
const _charGo = (part = "") => navigateTo(_charUrl + (part ? "/" + part : ""));
const _charFold = str => str.trim().toLowerCase().normalize("NFD").replace(/\p{M}/gu,"").replace(/đ/g,"d");
const _charName = str => str.trim().toLowerCase().replace(/^(chị|anh|bác|ông|bà|cô|chú|em)\s+/u,"");
const _charWrite = async (path, body, method = "POST") => {
  const result = await callApi(path, {method, body});
  _charTyped = false;
  return result;
};
const _charLabel = key => UI_TEXT.info[_charFields[key]]?.[0] || "";

/* Chữ đang gõ dở ở thẻ của một người. Để ngoài màn, vì ghim một dòng hay nhận một đề xuất là màn vẽ lại. */
let _charDesk = null;
/* Hộp thoại đang mở có chữ vừa gõ */
let _charTyped = false;
let _charDrawSeq = 0;
/* Thẻ đang hiện trên màn, để việc AI chạy lâu xong thì vẽ lại đúng chỗ tác giả đang đứng */
let _charScreen = null;
/* Số đề xuất đã nhận hoặc bỏ qua. Màn đọc dữ liệu trước lần trả lời mới nhất thì phải đọc lại */
let _charAnswered = 0;
/* Thẻ con vừa bấm. Đổi thẻ là đổi đường dẫn nên cả màn vẽ lại, vẽ xong con trỏ về đúng thẻ ấy */
let _charTabNext = "";
/* Đề xuất cần đưa tới ngay sau khi mở phần Đề xuất của AI: {id, edit} */
let _charTarget = null;
/* Ghi chú cho Thiết kế nhân vật của từng người. Rời thẻ lúc AI đang soạn thì phần này vẫn còn. */
const _charNotes = new Map();
const _charNote = id => {
  if (!_charNotes.has(id)) _charNotes.set(id,{text:"",sent:"",running:false,error:"",compose:false,pick:0});
  return _charNotes.get(id);
};
/* Cả dàn: ô tìm, nhóm gập, hàng đang mở và trang chương. Để ngoài màn như danh sách bên trái. */
const _castView = {bookId:null, q:"", extra:false, open:null, page:0};
/* Vai trong hồi đang sửa: {unitId, act, was, roles, error, saving} */
let _castDesk = null;
/* Số hồi cần mở sẵn phần sửa vai ngay khi màn Cả dàn hiện ra */
let _castStart = 0;
const _castRoles = {focus:"Trọng tâm",may_appear:"Có thể xuất hiện",absent:"Vắng mặt cả hồi",none:"Chưa xếp"};
const _castRole = (cast, id) => Object.keys(_castRoles).find(key => cast[key]?.includes(id)) || "none";
const _castAllowed = (a, person, role) => person.id === a.narrator && role === "absent" ? "none" : role;
const _castDirty = () => !!_castDesk && Object.keys(_castDesk.roles).some(id => _castDesk.roles[id] !== (_castDesk.was[id] || "none"));
const _charListView = {bookId:null, q:"", extra:false};
const _charOpenDesk = person => {
  if (_charDesk?.id !== person.id) _charDesk = {id:person.id, fields:{}, goal:null, draftId:null, draft:{}, line:null, choice:null,
    edits:{}, routed:{}, log:[]};
  _charDesk.person = person;
  return _charDesk;
};
const _charSaved = (person, key) => (key === "notes" ? person.notes : person.core_json[key]) || "";

/** Khóa của câu hỏi khi rời đi; chuỗi trống khi không có chữ nào chưa lưu. */
function _charUnsaved() {
  if (_castDirty()) return "cast_edit_leave";
  const d = _charDesk;
  if (d && (Object.entries(d.fields).some(([key,value]) => value !== _charSaved(d.person,key)) ||
    Object.keys(d.draft).length)) return "char_edit_leave";
  const dialog = document.getElementById("ui-dialog");
  const note = d && _charNotes.get(d.id);
  if (d && (Object.values(d.edits).some(_charEdited) || Object.values(d.routed).some(r => "text" in r)) ||
    note?.text.trim() && note.text !== note.sent) return "char_text_leave";
  return d?.goal?.trim() || _charTyped && dialog && !dialog.hidden ? "char_text_leave" : "";
}
/** Đề xuất đang sửa có khác bản của AI không. */
const _charEdited = edit => Object.keys(edit.now).some(key => edit.now[key] !== edit.was[key]);
/** Tác giả đã chịu bỏ chữ đang gõ. Ghi chú đã gửi cho AI thì vẫn giữ. */
function _charDrop() {
  const note = _charDesk && _charNotes.get(_charDesk.id);
  if (note) note.text = note.sent;
  _charDesk = null;
  _castDesk = null;
  _charTyped = false;
}
async function _charMayLeave() {
  const key = _charUnsaved();
  return !key || _uiConfirmLeave(_uiGetMessage(key,_castDesk || {}));
}
window.addEventListener("beforeunload", event => {
  if (!_charUnsaved() && ![..._charNotes.values()].some(note => note.text.trim() && !note.running)) return;
  event.preventDefault();
  event.returnValue = "";
});
/** Trả con trỏ về chỗ vừa bấm sau khi màn vẽ lại, trừ khi tác giả đã sang ô khác. */
function _charFocus(id) {
  if (["INPUT","TEXTAREA","SELECT"].includes(document.activeElement?.tagName)) return;
  document.getElementById(id)?.focus({preventScroll:true});
}

function _ce(tag, cls = "", ...children) {
  const node = document.createElement(tag);
  node.className = cls;
  for (const child of children) {
    if (child == null || child === false) continue;
    const separate = cls === "ca-row" || cls === "ca-stack";
    node.appendChild(typeof child === "object" ? child :
      separate ? _ce("span","",String(child)) : document.createTextNode(String(child)));
  }
  return node;
}
const _cb = (...nodes) => _ce("div","ca-row",...nodes);
const _cc = (...nodes) => _ce("div","ca-stack",...nodes);
const _ct = text => _ce("span","tag",text);
const _ch = (title, key, ...actions) => _cb(_ce("span","label-sm",title),
  key && _uiCreateInfoButton(key,title), _ce("span","ca-space"), ...actions);

function _cbtn(label, handler, cls = "btn btn-sm") {
  const b = _ce("button",cls,label);
  b.type = "button";
  b.addEventListener("click", async () => {
    if (b.disabled || b.getAttribute("aria-disabled")==="true") return;
    b.disabled = true;
    try { await handler(b); }
    catch (err) { showToast(_uiGetUserErrorText(err), true); }
    finally { b.disabled = false; }
  });
  return b;
}
function _charDanger(label, handler) {
  const button = _cbtn("",handler,"btn btn-danger btn-sm");
  button.replaceChildren(_createWorldSvgIcon(_WORLD_TRASH_ICON_PATHS),document.createTextNode(label));
  return button;
}
function _cmenu(items) {
  const b = _cbtn("⋯", anchor => _uiOpenMenu(anchor,items));
  b.setAttribute("aria-label","Thao tác khác");
  return b;
}
function _cselect(box, label, key, options, value) {
  const select = _ce("select","input select");
  select.id = _uiNextId("char");
  for (const [id, name] of Object.entries(options)) {
    const option = _ce("option","",name);
    option.value = id;
    select.appendChild(option);
  }
  select.value = String(value ?? Object.keys(options)[0] ?? "");
  const heading = _ce("label","f-label",label, _uiCreateInfoButton(key,label));
  heading.setAttribute("for",select.id);
  box.appendChild(_ce("div","field",heading,select));
  return select;
}
function _cfield(box, key, value = "", multiline = false, cap = 0, label = "", id = "") {
  const f = _uiRenderField({id,label:label || UI_TEXT.info[key][0], infoKey:key, value:value ?? "", multiline, cap});
  box.appendChild(f.wrap);
  return f.input;
}
function _cdialog(title, box, label, handler, danger = false, wide = false) {
  const from = document.activeElement?.id;
  const close = (id = from) => {
    _charTyped = false;
    _uiCloseDialog();
    if (id) _charFocus(id);
  };
  const submit = _cbtn(label, async () => {
    const done = await handler();
    if (done !== false) close(done || from);
  }, danger ? "btn btn-danger" : "btn btn-primary");
  const cancel = _cbtn("Thôi", () => close());
  box.appendChild(_cb(_ce("span","ca-space"),cancel,submit));
  _charTyped = false;
  box.addEventListener("input",event => {
    if (["INPUT","TEXTAREA"].includes(event.target.tagName)) _charTyped = true;
  });
  _uiOpenDialog({title,bodyNode:box,wide,showCloseButton:true,onCancel:() => {_charTyped = false;},
    onRequestClose:async () => {
      if (!_charTyped || await _uiConfirmLeave(_uiGetMessage("char_text_leave"))) close();
    }});
  if (danger) cancel.focus();
  return submit;
}
function _ctabs(items, selected, select) {
  const tabs = _ce("div","tabs");
  for (const [id,label] of Object.entries(items)) {
    const b = _cbtn(label, () => select(id),"tab");
    b.setAttribute("aria-selected",String(selected === id));
    tabs.appendChild(b);
  }
  return tabs;
}
function _charNext(a, key, id, params, action) {
  a.next.replaceChildren(_uiRenderNextBar({screenKey:key,state:new Set([id]),params,onAction:action}));
}
function _charList(a, inDrawer = false) {
  const view = _charListView;
  const list = _ce("aside","ca-list");
  list.setAttribute("aria-label","Danh sách nhân vật");
  const search = _ce("input","input");
  search.type = "search";
  if (!inDrawer) search.id = "ca-list-search";
  search.value = view.q;
  search.placeholder = "Tìm theo tên";
  search.setAttribute("aria-label",search.placeholder);
  const groups = _ce("div","ca-groups");
  const fill = () => {
    const q = _charFold(search.value || "");
    groups.replaceChildren();
    for (const [tier,label] of Object.entries(_charTiers)) {
      const people = a.people.filter(p => p.tier === tier && [p.name,...p.aliases].some(s => _charFold(s).includes(q)));
      if (!people.length) continue;
      const rows = _ce("div","ca-people");
      const waiting = new Set();
      for (const p of people) {
        const row = _cbtn(p.name, () => {
          _uiCloseDrawer();
          _charGo(a.parts[1] === "relations" ? _charRelPart(p.id) : p.id);
        }, "ca-person");
        if (!inDrawer) row.id = "ca-person-" + p.id;
        if (a.person === p) row.setAttribute("aria-current","page");
        row.title = _buildCharacterShortDescText(p,a.schema);
        if (a.narrator === p.id) row.appendChild(_ce("small",""," Người kể"));
        const mine = a.forPerson(p.id), count = mine.length;
        mine.forEach(item => waiting.add(item.id));
        if (count) row.appendChild(_uiRenderCountBadge(count,_charText("char_count_badge",{k:count})));
        rows.appendChild(row);
      }
      const extra = tier === "extra";
      const group = _uiRenderCollapsible({title:extra ? label : "Nhân vật " + label.toLowerCase(),summary:String(people.length),
        bodyNode:rows,open:!!q || !extra || view.extra || a.person?.tier === tier,onToggle:on => {if (extra) view.extra = on;}});
      if (extra && waiting.size) group.querySelector(".srow-r").appendChild(_uiRenderCountBadge(waiting.size,_charText("char_count_badge",{k:waiting.size})));
      groups.appendChild(group);
    }
    if (!groups.childNodes.length) groups.appendChild(_ce("p","",q ? _charWords("char_list_search_none",{q:search.value}) : _charText("char_list_empty")));
  };
  search.addEventListener("input",() => {view.q = search.value; fill();});
  fill();
  list.appendChild(_cc(search,groups,_cbtn(_charText("char_trash_link",{k:a.trash.length}),() => {
    _uiCloseDrawer(); _charGo("trash");
  },"link")));
  return list;
}

/** Chương mà danh sách của một hồi phải có trước khi viết (GD8c_CHI_TIET mục 7.1). */
function _charActStart(a, number) {
  const act = a.overview.plot_units.find(unit => unit.act_number === number);
  return Math.max(act?.chapters[0]?.number || act?.planned_chapter_numbers?.[0] || 0,a.latest + 1);
}

async function _characterArea(container, bookId, route, first = true) {
  const parts = [...route];
  const book = "/api/books/" + bookId;
  const token = _uiGetRouteToken();
  const seq = ++_charDrawSeq;
  const answered = _charAnswered;
  const isOld = () => _uiGetRouteToken() !== token || seq !== _charDrawSeq;
  const [all,presence,proposals,pairs,terms,overview,profile,schema] = await Promise.all([
    ...["characters?include_deleted=true","character_presence","proposals","character_pairs","address_terms",
      "overview","setting_profile"].map(s => callApi(book + "/" + s)),
    callApi("/api/character_card_schema")]);
  if (isOld()) return;
  const start = _castStart;
  _castStart = 0;
  if (_charListView.bookId !== bookId) Object.assign(_charListView,{bookId,q:"",extra:false});
  if (_castView.bookId !== bookId) Object.assign(_castView,{bookId,q:"",extra:false});
  const people = all.filter(p => !p.deleted).sort((x,y) =>
    Object.keys(_charTiers).indexOf(x.tier) - Object.keys(_charTiers).indexOf(y.tier) || x.name.localeCompare(y.name,"vi"));
  if (parts[0] === "address") {
    // Màn Xưng hô cũ nay là một phần của thẻ. Thay mục đang đứng trong lịch sử để nút Lùi không quay lại đây
    const {missing} = _charLinks({people,terms,presence,overview});
    const to = people.find(p => p.id === Number(parts[1])) || people.find(p => missing(p).length) || people[0];
    parts.splice(0,parts.length,...(to ? [to.id,"relations"] : []));
    _syncRouteHash(_charUrl + (to ? "/" + _charRelPart(to.id) : ""));
  }
  const written = presence.chapters.filter(c => c.has_text);
  if (["acts","presence","cast"].includes(parts[0])) {
    // Hai màn cũ Vai trong hồi và Theo chương nay là màn Cả dàn; hồi không còn thì về bảng cả sách
    const {groups,active} = _charActsData({people,presence,overview,written});
    const act = parts[0] === "acts" ? overview.plot_units.length && (_castMissing({overview},active) || active) :
      groups.find(g => String(g.act_number) === String(parts[1]));
    const to = act ? ["cast",act.act_number] : ["cast"];
    if (to.join("/") !== parts.join("/")) _syncRouteHash(_charUrl + "/" + to.join("/"));
    parts.splice(0,parts.length,...to);
  }
  const page = ["cast","trash"].includes(parts[0]) ? parts[0] : "card";
  const person = people.find(p => p.id === Number(parts[0])) || people[0];
  if (page === "card" && parts[0] && person?.id !== Number(parts[0])) {
    // Người trong đường dẫn đã bỏ hay đã gộp: đường dẫn theo người đang hiện
    parts.splice(0,parts.length,...(person ? [person.id] : []));
    _syncRouteHash(_charUrl + (person ? "/" + person.id : ""));
  }
  const asOf = parts[1] === "as_of" && written.some(c => c.number === Number(parts[2])) ? Number(parts[2]) : null;
  const next = _ce("div");
  const body = _ce("div","ca-body");
  const screen = _ce("section","screen ca-screen");
  const a = {book,bookId,parts,people,person,pairs,terms,overview,presence,schema,next,body,asOf,written,proposals,
    narrator:profile?.pov_character_id,trash:all.filter(p=>p.deleted),latest:written.at(-1)?.number || 0,
    name:id => people.find(p=>p.id === id)?.name || "",
    forPerson:id => proposals.filter(p=>[p.character_id,p.payload_json?.first_character_id,
      p.payload_json?.second_character_id,p.payload_json?.listener_character_id].includes(id)),
    isHere:() => _uiGetRouteToken() === token,
    reload:() => _uiGetRouteToken() === token && _characterArea(container,bookId,parts,false)};
  const head = _uiRenderPageHead({crumbs:[{label:overview.book.title,href:"#/books/"+bookId},"Nhân vật"],
    title:"Nhân vật",stageTag:asOf ? "" : people.length+" nhân vật · "+people.filter(p=>p.tier==="main").length+" chính"});
  const hasList = !asOf && page === "card";
  const views = _ce("div","seg");
  views.setAttribute("role","group");
  views.setAttribute("aria-label",_charText("char_views"));
  for (const [id,label] of Object.entries({card:_charText("char_view_person"),cast:_charText("char_view_cast")})) {
    const button = _cbtn(label,() => _charGo(id === "card" ? "" : id),"");
    button.id = "ca-view-" + id;
    button.setAttribute("aria-pressed",String(page === id));
    views.appendChild(button);
  }
  a.aiSlot = _ce("span","ca-ai");
  const add = _cbtn("",() => _charInfo(a),"btn");
  add.id = "ca-add";
  add.append(_uiCreateIcon("i-plus","ic ic-sm"),"Thêm nhân vật");
  const bar = _ce("div","ed-bar",
    hasList && _cbtn("Danh sách",() => _uiOpenDrawer({title:"Danh sách",bodyNode:_charList(a,true),hideFooter:true}),"btn ca-narrow"),
    views,_ce("span","spacer"),a.aiSlot,!asOf && add,
    !asOf && !hasList && page !== "trash" && _cmenu([{label:"Thùng rác",onSelect:()=>_charGo("trash")}]));
  screen.appendChild(_cc(head,next,_ce("div","ed-top",bar),body));
  if (hasList) {
    body.classList.add("ca-split");
    body.appendChild(_charList(a));
  }
  if (page === "trash") await _charTrash(a);
  else if (page === "cast") _charCast(a,first);
  else if (person) await _charCard(a,parts[1]);
  else {
    _charNext(a,"char_card","no_character",{},()=>_charInfo(a));
    body.appendChild(_uiRenderEmpty({..._uiGetMessage("char_book_empty"),picture:"boat"}));
  }
  if (isOld()) return;
  _refreshBookRailOverview(bookId,overview);
  // Ô sửa hồ sơ có id mới sau mỗi lần vẽ, nên tìm lại theo tên mục
  _uiKeepFocus(container,() => container.replaceChildren(screen),id => {
    const field = id.match(/^ed-(.+)-\d+$/)?.[1];
    return (field && screen.querySelector(`.fb[data-key="${field}"] textarea`)?.id) || id;
  });
  _charScreen = a;
  if (_charTabNext) _charFocus(_charTabNext);
  _charTabNext = "";
  _uiFitClamps(screen);
  if (first && parts[1] === "relations" && parts[2])
    document.getElementById("ca-rel-" + parts[2])?.scrollIntoView({block:"center"});
  screen.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea);
  _charShowTarget();
  if (start && start === parts[1]) a.editCast?.();
  setBeforeLeaveGuard(async () => {
    if (!await _charMayLeave()) return false;
    _charDrop();
    return true;
  });
  if (answered !== _charAnswered) await a.reload();
}

function _charActsData(a) {
  const marks = new Map(a.presence.marks.map(m=>[m.character_id+"/"+m.chapter_id,m]));
  const mark=(p,c)=>marks.get(p.id+"/"+c.id);
  const current=a.overview.progress_counts.current_act_number;
  const groups=a.overview.plot_units.map(x=>{
    const chapters=[...x.chapters];
    for (const n of x.planned_chapter_numbers || []) if (!chapters.some(c=>c.number===n))
      chapters.push({number:n,has_text:false});
    chapters.sort((u,v)=>u.number-v.number);
    return {...x,chapters,written:chapters.filter(c=>c.has_text)};
  });
  if (a.overview.unassigned_chapters.length || !groups.length) {
    const chapters=groups.length?a.overview.unassigned_chapters:a.overview.chapters;
    groups.push({act_number:0,display_title:groups.length?"Chưa xếp":"Cả sách",chapters,written:chapters.filter(c=>c.has_text),cast_json:{focus:[]}});
  }
  const active=groups.find(x=>x.act_number===current) || groups[0];
  const stats=(p,g)=>{
    const count=g.written.filter(c=>mark(p,c)).length;
    const focus=g.cast_json.focus.includes(p.id);
    let gap=0;
    for (let i=a.written.length-1;i>=0;i--) {
      if (marks.has(p.id+"/"+a.written[i].chapter_id)) break;
      gap++;
    }
    const w=g.written.length;
    const warn=focus && w>=4 && count/w<0.4 ? _charText("mx_warn_low",{w,k:count}) :
      g===active && gap>=10 ? _charText("mx_warn_gap",{k:gap}):"";
    return {focus,count,w,warn,gap};
  };
  const alerts=a.people.map(p=>({p,...stats(p,active)})).filter(x=>x.warn && x.focus)
    .sort((x,y)=>x.p.tier===y.p.tier ? y.gap-x.gap:0);
  return {groups,mark,stats,active,alert:alerts[0]};
}

function _charStripe(chapters,p,mark) {
  const box=_ce("div","ca-stripe");
  if (!chapters.length) return box;
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 "+chapters.length*10+" 18");
  svg.setAttribute("preserveAspectRatio","none");
  svg.setAttribute("width","100%");
  svg.setAttribute("height","18");
  svg.style.maxWidth=chapters.length*10+"px";
  chapters.forEach((c,i)=>{
    const type=mark(p,c)?.mark;
    if (!c.has_text && !type) return;
    const bar=document.createElementNS(svg.namespaceURI,"path");
    const height=type==="pov"?17:type==="present"?11:type==="planned"?15:2;
    bar.setAttribute("d","M"+(i*10+4)+" 18v-"+height);
    bar.setAttribute("stroke","currentColor");
    bar.setAttribute("stroke-width",type?"7":"5");
    if (!type) bar.setAttribute("class","ca-gone");
    if (type==="planned") bar.setAttribute("stroke-dasharray","2 3");
    svg.appendChild(bar);
  });
  box.appendChild(svg);
  return box;
}

/** Hồi đầu tiên chưa có người trọng tâm, xét từ hồi đang viết trở đi. */
const _castMissing = (a, active) =>
  a.overview.plot_units.find(g => g.act_number >= active.act_number && !g.cast_json.focus.length);
const _castHasPeople = g => Object.keys(_castRoles).some(key => g.cast_json[key]?.length);
/** Tên hồi luôn có số hồi. Nhóm chương chưa xếp vào hồi nào mang số 0. */
const _castName = g => g.act_number ? _uiUnitTitle("act",g.act_number,g.title) : g.display_title;
function _castRange(g) {
  const from=g.chapters[0]?.number, to=g.chapters.at(-1)?.number, all=g.chapters.length, k=g.written.length;
  if (!all) return g.chapter_span_label || "0 chương";
  const some=k>0 && k<all;
  if (!g.act_number) return all+" chương"+(some?", đã viết "+k:k?"":", "+_charText("mx_cell_unwritten"));
  if (some) return _charText("cast_range_written",{a:from,b:to,k});
  return (from===to?"chương "+from:_charText("cast_range",{a:from,b:to}))+(k?"":", "+_charText("mx_cell_unwritten"));
}

/** Màn Cả dàn: ai có mặt ở đâu và giữ vai gì trong từng hồi. */
function _charCast(a, first) {
  const view=_castView, size=24;
  if (!a.people.length) {
    _charNext(a,"char_card","no_character",{},()=>_charInfo(a));
    return a.body.appendChild(_uiRenderEmpty({..._uiGetMessage("mx_no_chars"),picture:"boat"}));
  }
  const {groups,mark,stats,active,alert}=_charActsData(a);
  const group=a.parts.length>1 ? groups.find(g=>g.act_number===Number(a.parts[1])) : null;
  const pages=group ? Math.ceil(group.chapters.length/size) : 0;
  if (first) {
    // Mở một hồi dài thì đứng sẵn ở trang có chương mới nhất
    const now=group ? group.chapters.findIndex(c=>c.number===a.latest) : -1;
    Object.assign(view,{open:null,page:now<0?0:Math.floor(now/size)});
  }
  view.page=Math.max(0,Math.min(view.page,pages-1));
  if (_castDesk && _castDesk.unitId!==group?.id) _castDesk=null;
  const editing=()=>_castDesk && _castDesk.unitId===group?.id ? _castDesk : null;
  const attended=p=>a.presence.marks.filter(m=>m.character_id===p.id && m.mark!=="planned").length;
  const roleOf=(g,p)=>g===group && editing() ? editing().roles[p.id] || "none" : _castRole(g.cast_json,p.id);
  const focusOn=id=>document.getElementById(id)?.focus({preventScroll:true});

  const edit=()=>{
    // Người kể luôn có mặt, nên danh sách cũ lỡ xếp vào Vắng mặt thì đưa về Chưa xếp
    const was=Object.fromEntries(a.people.map(p=>[p.id,_castAllowed(a,p,_castRole(group.cast_json,p.id))]));
    _castDesk={unitId:group.id,act:group.act_number,was,roles:{...was},error:"",saving:false};
    search.value=view.q="";
    draw();
    a.body.querySelector(".ca-roles input:checked")?.focus({preventScroll:true});
  };
  const openEdit=number=>{
    if (group?.act_number===number) return edit();
    _castStart=number;
    _charGo("cast/"+number);
  };
  const stop=()=>{
    _castDesk=null;
    draw();
    focusOn("ca-cast-edit");
  };
  const copy=()=>{
    const from=a.overview.plot_units.find(g=>g.act_number===group.act_number-1), prev=from.act_number;
    if (!_castHasPeople(from)) return showToast(_charText("vh_copy_none",{prev}));
    for (const p of a.people) editing().roles[p.id]=_castAllowed(a,p,_castRole(from.cast_json,p.id));
    _uiKeepFocus(a.body,draw);
    showToast(_charText("vh_copied",{prev,act:group.act_number}));
  };
  const save=async()=>{
    const desk=editing();
    if (!desk || desk.saving) return;
    const sent={...desk.roles}, words={act:desk.act,first:_charActStart(a,desk.act)};
    const cast={focus:[],may_appear:[],absent:[]};
    for (const p of a.people) cast[sent[p.id]]?.push(p.id);
    Object.assign(desk,{saving:true,error:""});
    try {
      await _charWrite("/api/plot_units/"+desk.unitId,{cast_json:cast},"PUT");
    } catch (err) {
      desk.error=_charWords("vh_save_failed",words)+" "+_uiGetUserErrorText(err);
      _uiKeepFocus(a.body,draw);
      return;
    } finally {desk.saving=false;}
    group.cast_json=cast;
    // Vai vừa đổi thêm trong lúc chờ lưu thì vẫn còn ở phần sửa
    desk.was=sent;
    if (_castDesk===desk && !_castDirty()) _castDesk=null;
    showToast(_charText("vh_saved",words));
    draw();
    await _charAfterSave(a);
    if (!editing()) _charFocus("ca-cast-edit");
  };
  const openPerson=(p,keep)=>{
    view.open=view.open===p.id && !keep ? null : p.id;
    if (keep) {
      search.value=view.q="";
      if (p.tier==="extra") view.extra=true;
    }
    fill();
    focusOn("ca-cast-"+p.id);
    if (keep) document.getElementById("ca-cast-"+p.id)?.scrollIntoView({block:"center"});
  };

  const next=()=>{
    const desk=editing(), missing=_castMissing(a,active);
    if (desk) _charNext(a,"acts","editing",{act:desk.act,first:_charActStart(a,desk.act)},save);
    else if (missing) _charNext(a,"acts",_castHasPeople(missing) ? "focus_missing" : "cast_missing",{act:missing.act_number,first:_charActStart(a,missing.act_number)},
      ()=>openEdit(missing.act_number));
    else if (!a.written.length) _charNext(a,"matrix","no_written",{},()=>navigateTo("#/books/"+a.bookId));
    else if (alert) _charNext(a,"matrix","focus_flag",{act:active.act_number,name:alert.p.name,warn:alert.warn,
      plan:" Nếu đúng ý bạn thì cứ để vậy."},()=>openPerson(alert.p,true));
    else _charNext(a,"acts",a.overview.plot_units.length ? "nothing" : "no_acts",{});
    return missing;
  };

  const label=g=>g.act_number ? "Hồi "+g.act_number : groups.length>1 ? g.display_title : "Từng chương";
  const tabs=_ce("div","tabs");
  tabs.setAttribute("role","group");
  tabs.setAttribute("aria-label","Xem hồi nào");
  for (const g of [null,...groups]) {
    const part=g ? "cast/"+g.act_number : "cast";
    const tab=_cbtn(g ? label(g) : "Cả sách",()=>g===group || _charGo(part),"tab");
    tab.id="ca-tab-"+part.replace("/","-");
    if (g===group) tab.setAttribute("aria-current","true");
    tabs.appendChild(tab);
  }
  const search=_ce("input","input ca-search");
  search.type="search";
  search.id="ca-cast-search";
  search.value=view.q;
  search.placeholder="Tìm theo tên";
  search.setAttribute("aria-label",search.placeholder);
  search.addEventListener("input",()=>{view.q=search.value; fill();});
  const remind=_ce("p");
  remind.id="ca-cast-remind";
  remind.setAttribute("role","status");
  const head=_ce("div"), summary=_ce("div"), tools=_ce("div","ca-cast-tools"), table=_ce("table","ca-table");
  const scroll=_ce("div","ca-scroll",table);
  scroll.setAttribute("role","region");
  scroll.setAttribute("aria-label","Bảng cả dàn nhân vật");
  scroll.tabIndex=0;
  if (group) table.classList.add("ca-one-act");
  const box=_ce("section","ca-cast",_ce("div","ca-cast-top",tabs,search),head,summary,tools,scroll);
  a.body.appendChild(box);

  /** Bốn nhóm vai bằng tên người, và lời nhắc khi đang sửa mà chưa có ai trọng tâm. */
  const sum=()=>{
    const desk=editing();
    summary.replaceChildren();
    remind.textContent=desk && !a.people.some(p=>desk.roles[p.id]==="focus") ? _charWords("vh_focus_none") : "";
    if (!group?.id || !desk && !_castHasPeople(group)) return;
    const list=_ce("dl","ca-role-sum");
    const infos={focus:"vh_focus",may_appear:"vh_may",absent:"vh_absent"};
    for (const [key,label] of Object.entries(_castRoles)) {
      const names=a.people.filter(p=>roleOf(group,p)===key).map(p=>p.name);
      list.appendChild(_ce("div","",_ce("dt","",label,infos[key] && _uiCreateInfoButton(infos[key],label)),
        _ce("dd","",names.join(", ") || _charText("vh_nobody"))));
    }
    summary.appendChild(list);
  };
  const draw=()=>{
    const desk=editing(), missing=next();
    head.className=desk ? "ca-cast-h is-editing" : group ? "ca-cast-h" : "";
    head.replaceChildren();
    tools.replaceChildren();
    if (group) {
      const lacking=group.id && !desk && !group.cast_json.focus.length;
      head.appendChild(_ce("div","",_ce("h2","",group.act_number ? _castName(group) : label(group)),_ce("p","ca-hint",_ce("span","ca-range",_castRange(group)+"."),
        lacking && " "+_uiGetMessage("vh_none",{act:group.act_number,first:_charActStart(a,group.act_number)}).body),remind));
      const controls=_cb();
      if (desk) {
        // Nút Lưu của dòng Việc tiếp theo dời xuống đây, cạnh bảng đang sửa
        const button=a.next.querySelector("button");
        button.id="ca-cast-save";
        controls.appendChild(button);
        if (group.act_number>1) controls.appendChild(Object.assign(_cbtn(_charText("vh_copy",{prev:group.act_number-1}),copy,"btn"),{id:"ca-cast-copy"}));
        controls.appendChild(_cbtn("Thôi",stop,"btn"));
      } else if (group.id && group!==missing) {
        const button=_cbtn(lacking ? _uiGetMessage("vh_none",{act:group.act_number,first:""}).button : _charText("cast_edit"),edit,"btn");
        button.id="ca-cast-edit";
        controls.appendChild(button);
      }
      head.appendChild(controls);
      if (desk?.error) {
        const error=_ce("p","f-error",desk.error);
        error.setAttribute("role","alert");
        head.appendChild(error);
      }
    }
    if (!desk) {
      const key=(cls,...words)=>_ce("span","",_ce("i",cls),...words);
      const legend=_ce("p","ca-legend",...(group ?
        [key("ca-pov","giữ điểm nhìn"),key("ca-here","có mặt"),key("ca-plan","mới có trong dàn ý")] :
        [_ce("span","",_ce("span","ca-focus",_charText("cast_focus_mark")),_uiCreateInfoButton("mx_focus")),
          _ce("span","",_charText("cast_strip_note")+", vạch đứt là mới có trong dàn ý")]),
        _ce("span","",_charText("cast_help"),_uiCreateInfoButton("mx_page")));
      tools.appendChild(legend);
      if (pages>1) {
        const pager=_ce("div","ca-pager");
        for (const step of [-1,1]) {
          const label=step<0 ? "Các chương trước" : "Các chương sau", to=view.page+step;
          const b=_cbtn("",()=>{view.page=to; draw(); focusOn("ca-page-"+step);
            // Tới trang đầu hay trang cuối thì nút vừa bấm bị khóa, con trỏ sang nút bên kia
            _uiRestoreFocus(document.getElementById("ca-page-"+(-step)));});
          b.id="ca-page-"+step;
          b.appendChild(_uiCreateIcon(step<0 ? "i-left" : "i-chev"));
          b.setAttribute("aria-label",label);
          b.title=label;
          if (to<0 || to>=pages) {
            b.disabled=true;
            b.title=_charText(step<0 ? "mx_page_first" : "mx_page_last");
          }
          pager.appendChild(b);
          if (step<0) pager.appendChild(_ce("span","","trang "+(view.page+1)+" trong "+pages));
        }
        tools.appendChild(pager);
      }
    }
    sum();
    fill();
  };

  const warned=words=>_ce("small","ca-warn",_uiCreateIcon("i-warn"),_ce("span","",words));
  const roleCell=p=>{
    const desk=editing(), role=roleOf(group,p), {count,w,warn}=stats(p,group);
    const cell=_ce("td","ca-role"+(role==="focus" ? " ca-focus" : ""));
    if (!desk) {
      if (group.id) cell.appendChild(_ce("span",role==="none" ? "ca-hint" : "",_castRoles[role]));
      if (w) cell.appendChild(_ce("small","","có mặt "+count+"/"+w+" chương"));
      if (warn) cell.appendChild(warned(warn));
      return cell;
    }
    const choices=_ce("div","ca-roles");
    choices.setAttribute("role","radiogroup");
    choices.setAttribute("aria-label","Vai của "+p.name+" trong hồi "+group.act_number);
    const why=p.id===a.narrator && _ce("small","",_charText("vh_pov_lock",p));
    for (const [key,label] of Object.entries(_castRoles)) {
      const pick=_ce("input");
      Object.assign(pick,{type:"radio",name:"ca-role-"+p.id,id:"ca-role-"+p.id+"-"+key,value:key,checked:role===key});
      if (why && key==="absent") {
        why.id="ca-role-why";
        pick.disabled=true;
        pick.setAttribute("aria-describedby",why.id);
      }
      pick.addEventListener("change",()=>{
        desk.roles[p.id]=key;
        cell.classList.toggle("ca-focus",key==="focus");
        sum();
      });
      choices.appendChild(_ce("label","",pick,_ce("span","",label)));
    }
    cell.appendChild(choices);
    if (why) cell.appendChild(why);
    return cell;
  };
  const kinds={pov:["ca-pov","giữ điểm nhìn"],present:["ca-here","có mặt"],planned:["ca-plan","có trong dàn ý"]};
  const chapterCell=(p,c)=>{
    const [cls,words]=kinds[mark(p,c)?.mark] || ["",c.has_text ? "không có mặt" : _charText("mx_cell_unwritten")];
    return _ce("td","ca-ch",cls && _ce("i",cls),_ce("span","sr","Chương "+c.number+": "+words));
  };
  const actCell=(p,g)=>{
    const {focus,count,w,warn}=stats(p,g), role=_castRole(g.cast_json,p.id);
    return _ce("td",(focus ? "ca-focus" : "")+(w && !count ? " ca-absent" : ""),w>0 && _ce("b","",count+"/"+w),
      role!=="none" && _ce("small","",_castRoles[role].toLowerCase()),_charStripe(g.chapters,p,mark),warn && warned(warn));
  };
  /** Một người qua các chương, mở ngay dưới hàng của người ấy. */
  const timeline=p=>{
    const acts=groups.filter(g=>g.cast_json.focus.includes(p.id)).map(g=>"hồi "+g.act_number);
    const all=groups.flatMap(g=>g.chapters).sort((x,y)=>x.number-y.number || !!x.id-!!y.id);
    const list=_ce("ol","ca-tl");
    let absent=[];
    const flush=()=>{
      if (!absent.length) return;
      const [from,to]=[absent[0],absent.at(-1)];
      list.appendChild(_ce("li","ca-hint",_ce("span","","Chương "+from+(to>from ? " đến "+to : "")),
        _ce("span","",_charText("tl_absent_run",{k:absent.length}))));
      absent=[];
    };
    for (const c of new Map(all.map(c=>[c.number,c])).values()) {
      const m=mark(p,c);
      if (!m && c.has_text) {absent.push(c.number); continue;}
      flush();
      if (!m) continue;
      list.appendChild(_ce("li","",_ce("span","","Chương "+c.number),
        _ce("span","",c.title,m.mark==="pov" && _ce("small","",_charText("tl_pov").toLowerCase()),
          _ce("small","",c.has_text ? m.scene_count+" cảnh, "+m.dialogue_count+" câu thoại" : _charText("mx_cell_plan"))),
        c.has_text && _cbtn(_charText("tl_read",{n:c.number}),()=>navigateTo("#/chapters/"+c.id+"/read"),"link")));
    }
    flush();
    return _ce("div","ca-tl-box",_ce("div","ca-sub",_ce("h3","",_charText("tl_title",p)),
      _ce("div","ca-line-b",_cbtn(_charText("tl_open_card",p),()=>_charGo(p.id),"link"),_cbtn("Đóng",()=>openPerson(p),"link"))),
      _ce("p","ca-hint",_charText("tl_intro",{k:attended(p),w:a.written.length,
        focus:acts.length ? _charText("tl_focus_part",{acts:acts.join(", ")}) : ""})),list);
  };
  const fill=()=>{
    const desk=editing(), cols=!group ? groups : desk ? [] : group.chapters.slice(view.page*size,view.page*size+size);
    const cell=(tag,cls,scope,...nodes)=>{
      const node=_ce(tag,cls,...nodes);
      if (scope) node.setAttribute("scope",scope);
      return node;
    };
    const header=_ce("tr","",cell("th","","col","Người"));
    if (group) header.appendChild(cell("th","ca-role","col",...(group.id ? ["Vai trong hồi",_uiCreateInfoButton("vh_page")] : ["Có mặt"])));
    for (const col of cols) header.appendChild(group ? cell("th","ca-ch"+(col.has_text ? "" : " ca-hint"),"col",String(col.number)) :
      cell("th","","col",_cbtn(_castName(col),()=>_charGo("cast/"+col.act_number),"ca-act"),
        _ce("small","ca-range",_castRange(col)),col===active && col.act_number>0 && _ce("small","",_charText("vh_tag_now")),
        // Hồi đã viết xong thì chỉ ghi cho biết, không báo đỏ
        col.id && !col.cast_json.focus.length && _ce("small",col.act_number<active.act_number ? "" : "ca-miss",_charText("cast_no_roles"))));
    if (!group) header.appendChild(cell("th","","col","Có mặt"));
    table.replaceChildren(_ce("thead","",header));
    const wide=header.children.length;
    const span=(tag,cls,node)=>{
      const only=_ce(tag,cls,node);
      only.colSpan=wide;
      return _ce("tr","",only);
    };
    const q=_charFold(view.q);
    const people=a.people.filter(p=>[p.name,...p.aliases].some(s=>_charFold(s).includes(q)));
    if (!people.length) table.appendChild(_ce("tbody","",span("td","ca-hint",_charWords("mx_search_none",{q:view.q}))));
    for (const tier of Object.keys(_charTiers)) {
      const rows=people.filter(p=>p.tier===tier);
      if (!rows.length) continue;
      const folds=tier==="extra" && !q && !desk, open=!folds || view.extra;
      const title=folds ? _cbtn(_charText("mx_extra_group",{k:rows.length}),()=>{view.extra=!view.extra; fill(); focusOn("ca-cast-extra");},"ca-fold") :
        tier==="extra" ? _charTiers.extra : "Nhân vật "+_charTiers[tier].toLowerCase();
      if (folds) {
        title.id="ca-cast-extra";
        title.setAttribute("aria-expanded",String(open));
        title.appendChild(_uiCreateIcon("i-down"));
      }
      const body=_ce("tbody","",span("th","ca-group",title));
      table.appendChild(body);
      if (open) for (const p of rows) {
        const name=_cbtn(p.name,()=>openPerson(p),"ca-act"), shown=view.open===p.id;
        name.id="ca-cast-"+p.id;
        name.setAttribute("aria-expanded",String(shown));
        const row=_ce("tr","",cell("th","","row",name,a.narrator===p.id && _ce("small","","người kể")));
        if (group) row.appendChild(roleCell(p));
        for (const col of cols) row.appendChild(group ? chapterCell(p,col) : actCell(p,col));
        if (!group) row.appendChild(_ce("td","ca-hint",attended(p)+"/"+a.written.length));
        body.appendChild(row);
        if (shown) body.appendChild(span("td","ca-tl-cell",timeline(p)));
      }
    }
  };

  box.addEventListener("keydown",async event=>{
    if (event.key!=="Escape" || event.isComposing || event.target===search) return;
    // Ô chú giải đang mở thì phím này chỉ đóng ô ấy
    if (document.getElementById("ui-pop")?.hidden===false || !editing() && !view.open && !group) return;
    event.stopPropagation();
    if (editing()) {
      if (!_castDirty() || await _uiConfirmLeave(_uiGetMessage("cast_edit_leave",_castDesk))) stop();
    } else if (view.open) openPerson({id:view.open});
    else _charGo("cast");
  });
  a.editCast=edit;
  draw();
}
