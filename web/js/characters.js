/* ==========================================================================
   characters.js — Màn hình Thiết định › Nhân vật (#/world/characters)
   ========================================================================== */

const _DIALOGUE_COLOR_SLOTS = [
  { slot: 1, cluster: "main", lightLabel: "Đỏ", darkLabel: "Hồng" },
  { slot: 2, cluster: "main", lightLabel: "Vàng", darkLabel: "Vàng chanh" },
  { slot: 3, cluster: "main", lightLabel: "Xanh lá", darkLabel: "Xanh lá" },
  { slot: 4, cluster: "main", lightLabel: "Xanh dương", darkLabel: "Xanh trời" },
  { slot: 5, cluster: "main", lightLabel: "Tím hồng", darkLabel: "Tím nhạt" },
  { slot: 6, cluster: "main", lightLabel: "Nâu cà phê", darkLabel: "Vàng đất" },
  { slot: 7, cluster: "extra", lightLabel: "Cam", darkLabel: "Đỏ cam" },
  { slot: 8, cluster: "extra", lightLabel: "Xanh ngọc", darkLabel: "Xanh ngọc đậm" },
];

function _getCoreFieldSpecsForTier(tier, cardSchema) {
  if (tier === "extra") {
    const snap = cardSchema && cardSchema.snapshot ? cardSchema.snapshot : null;
    if (!snap) return [];
    return [
      {
        key: "snapshot",
        label: snap.label || "snapshot",
        hint: snap.hint || "",
        max_chars: Number(snap.max_chars || 0),
        isSnapshot: true,
      },
    ];
  }
  const fields = cardSchema && Array.isArray(cardSchema.fields) ? cardSchema.fields : [];
  return fields.filter(
    (f) => Array.isArray(f.tiers) && f.tiers.includes(tier)
  );
}

function _getFieldCap(fieldSpec, tier, gender) {
  if (!fieldSpec) return 0;
  if (fieldSpec.isSnapshot) {
    return Number(fieldSpec.max_chars || 0);
  }
  if (
    gender === "female" &&
    fieldSpec.max_chars_female &&
    typeof fieldSpec.max_chars_female === "object"
  ) {
    return Number(fieldSpec.max_chars_female[tier] || 0);
  }
  if (fieldSpec.max_chars && typeof fieldSpec.max_chars === "object") {
    return Number(fieldSpec.max_chars[tier] || 0);
  }
  return 0;
}

function _buildCharacterShortDescText(character, cardSchema) {
  const core =
    character &&
    character.core_json &&
    typeof character.core_json === "object"
      ? character.core_json
      : {};
  if (character && character.tier === "extra") {
    return typeof core.snapshot === "string" ? core.snapshot.trim() : "";
  }
  const fields =
    cardSchema && Array.isArray(cardSchema.fields) ? cardSchema.fields : [];
  for (const fieldDef of fields) {
    const val = core[fieldDef.key];
    if (typeof val === "string" && val.trim()) {
      return val.trim();
    }
  }
  if (typeof core.identity === "string" && core.identity.trim()) {
    return core.identity.trim();
  }
  return typeof core.snapshot === "string" ? core.snapshot.trim() : "";
}

function _parseAliasesInput(rawString) {
  if (!rawString) return [];
  return String(rawString)
    .split(",")
    .map((part) => part.trim())
    .filter((part) => part.length > 0);
}

function _filterSuggestionVariantsAgainstPrimary(variants, primaryTerm) {
  const list = Array.isArray(variants) ? variants : [];
  const primaryLower = String(primaryTerm || "").trim().toLowerCase();
  if (!primaryLower) return list.slice();
  return list.filter((v) => String(v || "").trim().toLowerCase() !== primaryLower);
}

function _buildAddressSuggestionBox({
  data,
  onUse,
}) {
  if (!data || typeof data !== "object") {
    return null;
  }
  const suggestions = Array.isArray(data.suggestions) ? data.suggestions : [];
  if (suggestions.length === 0 && data.missing_bond_role !== true) {
    return null;
  }

  const box = document.createElement("div");
  box.className = "address-suggestion-box";
  if (suggestions.length === 0) {
    const noneNote = document.createElement("div");
    noneNote.className = "form-hint address-suggestion-missing-note";
    noneNote.textContent = _uiGetMessage("xh_no_suggestion").title;
    box.appendChild(noneNote);
    return box;
  }

  const title = document.createElement("div");
  title.className = "address-suggestion-title";
  title.textContent = "Gợi ý cách xưng hô";
  box.appendChild(title);

  if (data.age_fallback === true) {
    const fbNote = document.createElement("div");
    fbNote.className = "form-hint address-suggestion-fallback-note";
    fbNote.textContent = "Chưa rõ quan hệ của hai người nên gợi ý theo tuổi.";
    box.appendChild(fbNote);
  }
  if (data.age_fallback === true && data.missing_bond_role === true) {
    const missNote = document.createElement("div");
    missNote.className = "form-hint address-suggestion-missing-note";
    missNote.textContent =
      'Muốn có gợi ý, hãy ghi "Quan hệ và vai vế" cho hai người ở thẻ đôi.';
    box.appendChild(missNote);
  }

  for (const sug of suggestions) {
    const itemEl = document.createElement("div");
    itemEl.className = "address-suggestion-item";

    const headRow = document.createElement("div");
    headRow.className = "address-suggestion-head";
    const rolesSpan = document.createElement("span");
    rolesSpan.className = "address-suggestion-roles";
    const condText =
      sug.condition && sug.condition !== "—" ? ` · ${sug.condition}` : "";
    rolesSpan.textContent = `${sug.speaker_label || ""} → ${
      sug.listener_label || ""
    }${condText}`;
    headRow.appendChild(rolesSpan);

    if (sug.level === "restrained") {
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = "Chỉ dùng khi thật hợp";
      headRow.appendChild(badge);
    }
    itemEl.appendChild(headRow);

    const mainRow = document.createElement("div");
    mainRow.className = "address-suggestion-main";
    const termsSpan = document.createElement("span");
    termsSpan.className = "address-suggestion-terms";
    if (sug.self_term && sug.listener_term) {
      termsSpan.textContent = `Xưng "${sug.self_term}", gọi "${sug.listener_term}"`;
    } else if (sug.self_term) {
      termsSpan.textContent = `Xưng "${sug.self_term}", cách gọi bạn tự ghi`;
    } else if (sug.listener_term) {
      termsSpan.textContent = `Cách xưng bạn tự ghi, gọi "${sug.listener_term}"`;
    } else {
      termsSpan.textContent =
        "Dòng này không có sẵn từ, bạn tự ghi cách xưng và gọi";
    }

    const useBtn = document.createElement("button");
    useBtn.type = "button";
    useBtn.className = "btn address-suggestion-use-btn";
    useBtn.textContent = "Dùng";
    useBtn.addEventListener("click", () => {
      if (onUse) onUse(sug, null, null);
    });

    mainRow.appendChild(termsSpan);
    mainRow.appendChild(useBtn);
    itemEl.appendChild(mainRow);

    const otherSelf = Array.isArray(sug.other_self_terms)
      ? sug.other_self_terms
      : [];
    if (otherSelf.length > 0) {
      const altRow = document.createElement("div");
      altRow.className = "address-suggestion-alts";
      const altLbl = document.createElement("span");
      altLbl.className = "form-hint";
      altLbl.textContent = "Hoặc xưng:";
      altRow.appendChild(altLbl);
      for (const altTerm of otherSelf) {
        const altBtn = document.createElement("button");
        altBtn.type = "button";
        altBtn.className = "btn btn-ghost address-suggestion-alt-btn";
        altBtn.textContent = altTerm;
        altBtn.addEventListener("click", () => {
          if (onUse) onUse(sug, "self", altTerm);
        });
        altRow.appendChild(altBtn);
      }
      itemEl.appendChild(altRow);
    }

    const otherListener = Array.isArray(sug.other_listener_terms)
      ? sug.other_listener_terms
      : [];
    if (otherListener.length > 0) {
      const altRow = document.createElement("div");
      altRow.className = "address-suggestion-alts";
      const altLbl = document.createElement("span");
      altLbl.className = "form-hint";
      altLbl.textContent = "Hoặc gọi:";
      altRow.appendChild(altLbl);
      for (const altTerm of otherListener) {
        const altBtn = document.createElement("button");
        altBtn.type = "button";
        altBtn.className = "btn btn-ghost address-suggestion-alt-btn";
        altBtn.textContent = altTerm;
        altBtn.addEventListener("click", () => {
          if (onUse) onUse(sug, "listener", altTerm);
        });
        altRow.appendChild(altBtn);
      }
      itemEl.appendChild(altRow);
    }

    if (sug.usage_note) {
      const noteEl = document.createElement("div");
      noteEl.className = "form-hint address-suggestion-note";
      noteEl.textContent = sug.usage_note;
      itemEl.appendChild(noteEl);
    }

    box.appendChild(itemEl);
  }

  return box;
}

/**
 * Dựng nội dung màn Thiết định › Nhân vật trong vùng nội dung chính.
 */
async function renderCharactersSubsection(container, bookId, profileData) {
  return _characterArea(container, bookId, profileData || []);
}

// Thẻ nhân vật theo sách, có thể mở lại phần đang xem bằng đường dẫn.
async function _charCard(a, part) {
  const p = a.person;
  const path = "/api/characters/" + p.id;
  const [states,goals,history,suggest] = await Promise.all(
    ["state_rows?open_only=false","character_goals","edit_history","card_suggest"].map(s=>callApi(path+"/"+s)));
  const past = a.asOf;
  // Lần đổi tên hoặc đổi hạng sau mốc xem không được làm lộ thông tin mới.
  if (past) {
    const earlier = (person, edits) => {
      const copy = {...person};
      for (const row of edits) {
        if (row.chapter_number == null || row.chapter_number <= past) continue;
        if (row.who === "create") return null;
        if (row.field === "name" || row.field === "tier") copy[row.field] = row.before;
      }
      return copy;
    };
    const previous = earlier(p, history);
    if (!previous) {
      a.body.appendChild(_cc(_charWords("asof_current_only",{n:past}),_cbtn("Về lúc này",()=>_charGo(p.id))));
      return;
    }
    Object.assign(p,previous);
    a.terms = a.terms.filter(t=>[t.speaker_character_id,t.listener_character_id].includes(p.id) &&
      (t.from_chapter_number ?? 1)<=past && (!t.to_chapter_number || t.to_chapter_number>past));
    const names = new Map([[p.id,p.name]]);
    const ids = new Set(a.terms.flatMap(t=>[t.speaker_character_id,t.listener_character_id]));
    await Promise.all([...ids].filter(id=>id!==p.id).map(async id=>{
      const person=a.people.find(x=>x.id===id);
      if (!person) return;
      const edits=await callApi("/api/characters/"+id+"/edit_history");
      names.set(id,earlier(person,edits)?.name);
    }));
    a.name=id=>names.get(id);
  }
  const extra = p.tier === "extra";
  const proposals = past ? [] : a.forPerson(p.id);
  const cards = proposals.filter(x=>!["core_draft","character_new"].includes(x.kind));
  const fresh = proposals.find(x=>x.kind==="character_new");
  const draft = proposals.find(x=>x.kind==="core_draft");
  const otherNew = a.proposals.find(x=>x.kind==="character_new" && a.name(x.character_id));
  const other = a.people.filter(x=>x.id!==p.id && a.forPerson(x.id).length)
    .sort((x,y)=>a.forPerson(y.id).length-a.forPerson(x.id).length)[0];
  const missing = !extra && ["identity","knowledge_voice"].find(k=>!p.core_json[k]);
  const key = "novelapp_recheck_"+p.id;
  const desk = past ? null : _charOpenDesk(p);
  let checks = [];
  try { checks = JSON.parse(localStorage.getItem(key) || "[]").filter(x=>!x.done); } catch {}
  const card = _ce("article","ca-card ca-sheet");
  card.setAttribute("aria-label","Thẻ của "+p.name);
  const panel = _ce("div","ca-panel");
  const tabs = {now:extra ? "Phác họa" : "Lúc này",...(!extra && {profile:"Hồ sơ"}),relations:_charText("rel_tab")};
  const known = id => Object.hasOwn(tabs,id) || id==="history" || !past && (id==="proposals" || id==="design" && (suggest || !extra));
  let selected = known(part) ? part : "now";
  for (const id of Object.keys(desk?.edits || {})) if (!cards.some(x=>x.id===Number(id))) delete desk.edits[id];
  const chapterList = Object.fromEntries(a.written.map(c=>[c.number,"Chương "+c.number]));
  const openPast = () => {
    const box = _cc(_uiGetMessage("char_now_pick").body);
    const chapter = _cselect(box,"Xem như sau chương","nv_asof",chapterList,a.latest);
    _cdialog(_charText("asof_menu"),box,"Xem",()=>_charGo(p.id+"/as_of/"+chapter.value));
  };
  const openNew = () => _charGo(otherNew.character_id);
  const current = () => _charGo(p.id);
  const next = a.latest+1;
  const editing = () => {
    const field = desk && Object.keys(desk.fields)[0];
    if (field) return "sửa "+_charLabel(field)+" của "+p.name;
    if (desk && Object.keys(desk.edits).length) return "sửa đề xuất của AI cho "+p.name;
    return desk && desk.goal!=null ? "thêm mục tiêu cho "+p.name : "";
  };
  const task = (what = editing()) => {
    const params = {name:p.name, next, what};
    const show = (id, values, action) => _charNext(a,"char_card",id,{...params,...values},action);
    const ask = (id, values, action) => _charNext(a,"address",id,{...params,...values},action);
    // Mở phần Quan hệ và xưng hô thì luật của màn Xưng hô cũ chen vào
    const atLinks = selected==="relations" && !past;
    const first = atLinks && a.links.missing(p)[0];
    const ready = cards.filter(x=>!_charRegens.has(x.chapter_id));
    const lacking = atLinks && a.people.find(x=>a.links.missing(x).length);
    if (what) show("editing",{});
    else if (past) show("viewing_past",{n:past},current);
    else if (fresh) show("open_is_new",{n:fresh.chapter_number},()=>a.applyNew());
    else if (draft) show("open_core_draft",{act:a.act},()=>_charGo(p.id+"/profile"));
    else if (first) ask("open_missing",{other:first.name,plan:a.links.together(p,first).includes(a.overview.next_chapter_id) ?
      " Dàn ý chương "+a.overview.next_chapter_number+" có cả hai người, nên đặt trước khi viết." : ""},()=>_charAddressForm(a,p,first));
    else if (ready.length) show("open_has_proposals",{k:ready.length,n:Math.max(...ready.map(x=>x.chapter_number))},()=>selected==="proposals" ? document.getElementById("ca-take-"+ready[0].id)?.focus() : a.open("proposals"));
    else if (cards.length) show("open_redrafting",{n:cards[0].chapter_number});
    else if (checks.length) show("open_recheck",{k:checks.length,first:_charImpactName(a,checks[0])},()=>_charOpenImpact(a,checks[0]));
    else if (missing) show("open_profile_missing",{field:_charLabel(missing)},()=>a.edit(missing));
    else if (atLinks && a.people.length<2) ask("need_two",{},()=>_charInfo(a));
    else if (lacking) ask("other_missing",{other:lacking.name,k:a.links.missing(lacking).length},()=>_charGo(_charRelPart(lacking.id)));
    else if (otherNew) show("other_is_new",{other:a.name(otherNew.character_id),n:otherNew.chapter_number},openNew);
    else if (other) show("other_has_proposals",{other:other.name,k:a.forPerson(other.id).length},()=>_charGo(other.id));
    else if (a.overview.next_act_missing_focus && a.overview.next_act_number) show("act_without_cast",{act:a.overview.next_act_number,
      next:_charActStart(a,a.overview.next_act_number)},()=>{_castStart=a.overview.next_act_number; _charGo("cast/"+_castStart);});
    else if (atLinks) ask("nothing",{});
    else show("nothing",{});
  };
  const act = a.overview.plot_units.find(x=>x.chapters.some(c=>c.id===draft?.chapter_id));
  Object.assign(a,{links:_charLinks(a),path,cards,task,checks,key,panel,openPast,history,desk,suggest,states,goals,draft,proposals,act:act?.display_title || "hồi"});
  const name = _ce("div","ca-name",_ce("h2","",p.name));
  if (!past) {
    const color = _DIALOGUE_COLOR_SLOTS.find(x=>x.slot===p.dialogue_color_slot);
    const dot = color && _ce("span","ca-dot","lời thoại màu "+color.lightLabel.toLowerCase());
    if (dot) dot.dataset.slot = color.slot;
    const desc = _buildCharacterShortDescText(p,a.schema);
    // Người thoáng qua chỉ có phác họa, hiện ngay bên dưới rồi
    if (desc && !extra) name.appendChild(_ce("p","ca-tagline",desc));
    const meta = _ce("p","ca-meta");
    for (const part of [_charTiers[p.tier],p.id===a.narrator && "Người kể",p.gender && _charGenders[p.gender],p.age && p.age+" tuổi",
      p.aliases.length && "còn gọi "+p.aliases.join(", "),dot].filter(Boolean)) {
      if (meta.childNodes.length) meta.append(" · ");
      meta.append(part);
    }
    name.appendChild(meta);
  }
  const tools = _ce("div","ca-tools");
  const openHistory = () => past ? a.display("history") : _charGo(p.id+"/history");
  if (past) tools.appendChild(_cbtn("Lịch sử sửa",openHistory));
  else {
    const info = _cbtn("Sửa thông tin",()=>_charInfo(a,p));
    info.id = "ca-info";
    const more = _cmenu([
      {label:_charText("asof_menu"),disabledReason:a.latest ? null : _charWords("asof_no_chapter"),onSelect:openPast},
      {label:"Lịch sử sửa",onSelect:openHistory},
      extra && {label:_uiGetMessage("char_extra_note").button,onSelect:()=>_charInfo(a,null,p.id)},
      {label:"Gộp vào người khác…",onSelect:()=>_charMerge(a)},
      {label:"Bỏ vào thùng rác…",danger:true,onSelect:()=>_charDelete(a)}].filter(Boolean));
    more.id = "ca-more";
    tools.append(info,more);
    const design = _uiGetMessage("char_ai_design");
    const note = _charNote(p.id);
    const ai = _uiRenderAskAi(()=>[
      {label:"Đề xuất của AI",hint:_charText("char_ai_waiting",{k:cards.length}),
        disabledReason:cards.length ? null : _charText("char_ai_none"),onSelect:()=>a.open("proposals")},
      draft && {label:"Hồ sơ soạn sẵn",hint:_charText("core_draft_from",{act:act?.display_title || "hồi"}),onSelect:()=>_charGo(p.id+"/profile")},
      {label:design.title,hint:note.running ? _charText("cs_running") : design.body,
        disabledReason:extra ? _charText("char_extra_note") : null,onSelect:()=>{
          note.compose = true;
          a.open("design");
        }},
      (suggest || !extra) && {label:_charText("cs_last_menu"),hint:_charText("char_ai_last"),onSelect:()=>{
        if (!suggest) return showToast(_charWords("cs_last_none"));
        note.compose = false;
        a.open("design");
      }}].filter(Boolean));
    ai.id = "ca-ask-ai";
    ai.classList.add("ask-ai");
    ai.title = _charWords("ask_ai_character",{name:p.name});
    a.aiSlot.replaceChildren(ai);
  }
  if (past) {
    const bar = _ce("div","ca-past",_charWords("asof_bar",{n:past,n1:past+1}));
    const pick = _cselect(bar,"Xem như sau chương","nv_asof",chapterList,past);
    pick.addEventListener("change",()=>_charGo(p.id+"/as_of/"+pick.value));
    bar.appendChild(_cbtn("Về lúc này",current));
    card.appendChild(bar);
  }
  card.appendChild(_ce("header","ca-head",name,tools));
  if (fresh) card.appendChild(_charNew(a,fresh));
  if (!past && checks.length) card.appendChild(_charRecheck(a));
  const waiting = _ce("p","ca-waiting",_cbtn(_charText("prop_card_waiting",{k:cards.length}),()=>a.open("proposals"),"link"));
  card.appendChild(waiting);
  const draw = () => {
    const nav = _ctabs(tabs,selected,tab=>{
      if (past) return a.display(tab);
      // Còn chữ chưa lưu thì đổi tại chỗ, để quay về ô đang gõ mà không phải bỏ chữ
      if (!_charUnsaved()) {
        _charTabNext = "ca-tab-"+tab;
        return _charGo(p.id+"/"+tab);
      }
      return tab==="relations" ? a.openRow(null) : a.display(tab);
    });
    // Có id thì vẽ lại màn xong con trỏ vẫn ở đúng thẻ vừa bấm
    nav.querySelectorAll("button").forEach((button,i)=>{button.id = "ca-tab-"+Object.keys(tabs)[i];});
    panel.replaceChildren(nav);
    if (selected==="history") _charHistory(a);
    else if (selected==="relations") _charRelations(a);
    else if (selected==="proposals") _charProposals(a);
    else if (selected==="design") _charDesign(a);
    else if (selected==="profile" || extra) _charProfile(a);
    else _charNow(a);
    panel.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea);
    task();
    waiting.hidden = !cards.length || selected==="proposals" || a.next.querySelector(".next")?.dataset.ruleId==="open_has_proposals";
  };
  a.display = id => {
    if (!past && id!==selected) {
      a.parts.splice(0,a.parts.length,p.id,id);
      _syncRouteHash(_charUrl+"/"+p.id+"/"+id);
    }
    selected = id;
    _uiKeepFocus(panel,draw);
  };
  a.redraw = () => _uiKeepFocus(panel,draw);
  /** Sang phần khác của thẻ này. Đang có chữ chưa lưu thì đổi tại chỗ để chữ còn nguyên, không phải hỏi. */
  a.open = id => selected===id || _charUnsaved() ? a.display(id) : _charGo(p.id+"/"+id);
  /** Mở phần Đề xuất của AI ở đúng một đề xuất. */
  a.openProposal = (id, edit) => {
    _charTarget = {id,edit};
    if (selected!=="proposals" && !_charUnsaved()) return a.open("proposals");
    a.display("proposals");
    _charShowTarget();
  };
  /** Mở hoặc đóng dòng của một người kia; đường dẫn đổi theo để tải lại trang vẫn đúng dòng. */
  a.openRow = (id, redraw = true) => {
    a.parts.splice(0,a.parts.length,p.id,"relations",...(id ? [id] : []));
    _syncRouteHash(_charUrl+"/"+_charRelPart(p.id,id));
    selected = "relations";
    if (redraw) _uiKeepFocus(panel,draw);
  };
  /** Mở ô viết của một mục hồ sơ ngay tại chỗ. */
  a.edit = key => {
    if (!(key in desk.fields)) desk.fields[key] = _charSaved(p,key);
    a.display(extra ? "now" : "profile");
    panel.querySelector(`.fb[data-key="${key}"] textarea`)?.focus();
  };
  card.appendChild(panel);
  card.addEventListener("keydown",event => {
    if (event.key!=="Escape" || event.isComposing) return;
    if (past) current();
    else if (desk.line) {
      const line = desk.line;
      desk.line = null;
      a.display(selected);
      document.getElementById("ca-line-"+line)?.focus();
    } else if (selected==="relations" && a.parts[2]) {
      const id = a.parts[2];
      a.openRow(null);
      document.getElementById("ca-rel-"+id)?.focus();
    }
  });
  a.body.appendChild(card);
  draw();
}

function _charHistory(a) {
  const rows = a.history.filter(row=>(!row.field || _charLabel(row.field)) &&
    (!a.asOf || (row.chapter_number != null && row.chapter_number<=a.asOf)));
  a.panel.appendChild(_ch("Lịch sử sửa","s_hist"));
  if (!rows.length) a.panel.appendChild(_uiRenderEmpty(_uiGetMessage("char_hist_empty")));
  const restore = async row => {
    await _charWrite(a.path+"/edit_history/restore",{id:row.id,source:row.source});
    const latest = await callApi(a.path+"/edit_history");
    await _charAfterSave(a);
    const undo = latest.find(x=>x.field===row.field && x.who==="restore");
    showToast(_charText("hist_restored",{field:_charLabel(row.field)}),{onUndo:undo && (()=>restore(undo))});
  };
  for (const row of rows) {
    const value = v => v == null ? _charText("hist_before_none") : row.field==="tier" ? _charTiers[v] :
      row.field==="dialogue_color_slot" ? _DIALOGUE_COLOR_SLOTS.find(s=>s.slot===v)?.lightLabel || _charText("hist_before_none") :
      row.field==="gender" ? _charGenders[v] : Array.isArray(v) ? v.join(", ") : String(v);
    const box = _cc();
    if (row.field) {
      box.appendChild(_ce("div","ca-compare",_cc("Trước",value(row.before)),_cc("Sau",value(row.after))));
      if (!a.asOf) box.appendChild(_cbtn("Khôi phục bản trước",()=>restore(row)));
    }
    a.panel.appendChild(_uiRenderCollapsible({title:_charText("hist_who_"+row.who),
      kindTag:row.field ? _charLabel(row.field) : "",summary:formatDateTimeVi(row.created_at),bodyNode:box}));
  }
}

function _charImpactName(a,item) {
  const pair = a.pairs.find(p=>p.id===item.target_id);
  const chapter = a.presence.chapters.find(c=>c.chapter_id===item.chapter_id);
  return {outline:"Dàn ý chương "+chapter?.number,pair:"Thẻ đôi "+(pair ? a.name(pair.first_character_id)+" — "+a.name(pair.second_character_id) : ""),
    now:"Lúc này",proposal:"Chờ duyệt · chương "+chapter?.number}[item.kind];
}
function _charOpenImpact(a,item) {
  if (item.kind==="outline") return navigateTo("#/chapters/"+item.chapter_id+"/edit");
  if (item.kind==="proposal") return a.openProposal(item.target_id);
  const pair = item.kind==="pair" && a.pairs.find(x=>x.id===item.target_id);
  const other = pair && (pair.first_character_id===a.person.id ? pair.second_character_id : pair.first_character_id);
  _charGo(item.kind==="pair" ? _charRelPart(a.person.id,other) : a.person.id+"/now");
}
function _charRecheck(a) {
  const box = _ce("div","ca-note",_charWords("recheck_box",{k:a.checks.length}));
  for (const item of a.checks) {
    box.appendChild(_cb(_cbtn(_charImpactName(a,item),()=>_charOpenImpact(a,item),"link"),
      _cbtn(_charText("recheck_mark"),async()=>{
        item.done=true;
        if (a.checks.every(x=>x.done)) {
          localStorage.removeItem(a.key);
          showToast(_charText("recheck_all_done"));
        } else localStorage.setItem(a.key,JSON.stringify(a.checks));
        await a.reload();
      })));
  }
  return box;
}
async function _charSaveField(a, field, value) {
  let impact;
  if (a.person.tier!=="extra" && field!=="notes") {
    impact = await callApi(a.path+"/impact");
    const {items,written_chapter_numbers:numbers,next_chapter_number:next} = impact;
    const args = {field:_charLabel(field),name:a.person.name,k:items.length,c:numbers.length,next};
    const lines = [_charText("impact_body",args),...items.map(x=>_charImpactName(a,x))];
    if (numbers.length) lines.push(_charText("impact_written",args)+" ("+numbers.join(", ")+")");
    if ((items.length || numbers.length) && !await _uiConfirm({title:_charText("impact_title",args),body:lines,
      confirmLabel:"Lưu",cancelLabel:_charText("impact_back")})) return false;
  }
  await _charWrite(a.path,field==="notes" ? {notes:value} : {core_json:{[field]:value}},"PUT");
  // Gõ thêm trong lúc đang lưu thì phần gõ thêm vẫn còn trong ô
  if (a.desk.fields[field]===value) delete a.desk.fields[field];
  if (impact?.items.length) {
    const pending = new Map();
    for (const {kind,chapter_id,target_id} of [...a.checks.filter(x=>!x.done),...impact.items]) {
      pending.set(JSON.stringify([kind,chapter_id,target_id]),{kind,chapter_id,target_id,done:false});
    }
    const records = [...pending.values()];
    localStorage.setItem(a.key,JSON.stringify(records));
    showToast(_charText("impact_saved",{k:records.length}));
  }
  await _charAfterSave(a);
  _charFocus("ca-edit-"+field);
}
function _charProfile(a) {
  const p = a.person, desk = a.desk;
  if (a.asOf) return a.panel.appendChild(_ce("p","ca-note",_charWords("asof_current_only",{n:a.asOf})));
  const extra = p.tier==="extra";
  const main = _ce("section","ca-main"), side = _ce("aside","ca-side");
  if (!extra) main.appendChild(_ch("Hồ sơ","s_profile"));
  if (!extra && a.draft) main.appendChild(_charDraft(a));
  const todo = _ce("ul","ca-todo");
  const add = (box, key, label, cap) => {
    const block = _uiRenderInlineEditable({key,label,infoKey:_charFields[key],value:_charSaved(p,key),cap,draftStore:desk.fields,
      beforeSave:async value => {
        await _charSaveField(a,key,value);
        return false; // thẻ đã tự vẽ lại từ dữ liệu mới
      },
      onEditChange:on => {
        if (on) return a.task();
        a.display(extra ? "now" : "profile");
        document.getElementById("ca-edit-"+key)?.focus();
      }});
    const button = !(key in desk.fields) && block.querySelector("button:not(.i-btn)");
    if (button) {
      button.id = "ca-edit-"+key;
      button.setAttribute("aria-label",(_charSaved(p,key) ? "Sửa " : "Viết mục ")+label);
    }
    const text = block.querySelector(".prose");
    if (text) text.classList.remove("clamp");
    box.appendChild(block);
  };
  for (const spec of _getCoreFieldSpecsForTier(p.tier,a.schema)) {
    const key = spec.key;
    if (extra || key in desk.fields || _charSaved(p,key)) add(main,key,spec.label,_getFieldCap(spec,p.tier,p.gender));
    else if (!a.draft?.payload_json.fields[key]) {
      const link = _cbtn(spec.label,()=>a.edit(key),"link");
      link.id = "ca-edit-"+key;
      todo.appendChild(_ce("li","",link));
    }
  }
  if (extra) {
    const note = _uiGetMessage("char_extra_note");
    side.appendChild(_ce("section","ca-quiet",_ce("p","",note.title),_cbtn(note.button,()=>_charInfo(a,null,p.id),"link")));
  } else {
    if (todo.childNodes.length) side.appendChild(_ce("section","",_ce("h3","",_charText("char_core_todo")),todo));
    if (p.notes || "notes" in desk.fields) add(side,"notes",_charLabel("notes"),0);
    else {
      const note = _uiGetMessage("char_notes_empty");
      const link = _cbtn(note.button,()=>a.edit("notes"),"link");
      link.id = "ca-edit-notes";
      side.appendChild(_ce("section","ca-quiet",_ch(_charLabel("notes"),"f_note"),_ce("p","",note.title),link));
    }
  }
  a.panel.appendChild(_ce("div","ca-cols",main,side));
}

/** Một dòng của thẻ: bấm vào chữ thì mới hiện dòng ấy do ai ghi và làm được gì. */
function _charLine(a, id, text, {tag, note, about = [], actions = []}) {
  if (a.asOf) return _ce("div","ca-line",_ce("p","",text),note && _ce("small","",note));
  const open = a.desk.line===id;
  const head = _cbtn("",() => {
    a.desk.line = open ? null : id;
    a.display("now");
  },"ca-line-h");
  head.id = "ca-line-"+id;
  head.setAttribute("aria-expanded",String(open));
  head.append(_ce("span","",text));
  if (tag) head.appendChild(tag);
  if (note) head.appendChild(_ce("small","",note));
  head.appendChild(_uiCreateIcon("i-pen","ic ic-sm"));
  const line = _ce("div","ca-line"+(open ? " is-open" : ""),head);
  if (open) line.appendChild(_ce("div","ca-line-b",...about.filter(Boolean).map(x=>_ce("small","",x)),
    ...actions.map(([label,run])=>_cbtn(label,run,"link"))));
  return line;
}

function _charNow(a) {
  const n = a.asOf || a.latest;
  const main = _ce("section","ca-main"), side = _ce("aside","ca-side");
  const title = _ce("h3","",n ? "Lúc này, sau " : "Lúc này");
  if (a.asOf) title.append("chương "+n);
  else if (n) {
    const pick = _cbtn("chương "+n,a.openPast,"ca-pick");
    pick.id = "ca-pick";
    pick.setAttribute("aria-label","chương "+n+". "+_charText("char_now_pick"));
    pick.appendChild(_uiCreateIcon("i-down","ic ic-sm"));
    title.appendChild(pick);
  }
  const addRow = !a.asOf && _cbtn("Thêm tình trạng",()=>_charState(a),"link");
  if (addRow) addRow.id = "ca-add-state";
  main.appendChild(_ce("div","ca-sub",_ce("div","ca-row",title,_uiCreateInfoButton("s_now","Lúc này")),addRow));
  if (a.asOf) main.appendChild(_ce("p","ca-note",_charWords("asof_current_only",{n})));
  else if (a.person.now_text) main.appendChild(_ce("p","ca-prose",a.person.now_text));
  const rows = a.states.filter(r=>a.asOf ?
    r.from_chapter_number && r.from_chapter_number<=n && (!r.to_chapter_number || r.to_chapter_number>=n) :
    r.to_chapter_number==null);
  const draw = row => {
    const byAi = row.source==="ai" && row.from_chapter_number;
    const chapter = byAi && a.written.find(x=>x.number===byAi);
    const pinned = !a.asOf && row.pinned && _ct(_charText("char_pinned_tag"));
    return _charLine(a,"state-"+row.id,row.value,{tag:pinned,
      about:[byAi ? _charText("char_by_ai_tag",{n:byAi}) : row.source!=="ai" && _charText("char_by_you"),
        pinned && _uiGetMessage("char_pinned_tag").body],
      actions:[["Sửa",()=>_charState(a,row)],
        [_charText(row.pinned ? "char_unpin_action" : "char_pin_action"),async()=>{
          await _charWrite("/api/state_rows/"+row.id,{pinned:row.pinned ? 0 : 1},"PUT");
          showToast(_charText(row.pinned ? "bn_unpinned" : "char_pinned"));
          await _charAfterSave(a);
          _charFocus("ca-line-state-"+row.id);
        }],
        ...(chapter ? [[_charText("char_by_ai_open",{n:byAi}),()=>_charLedger(chapter.chapter_id,a.person.id)]] : [])]});
  };
  const list = _ce("dl","ca-facts");
  for (const [key,label] of Object.entries(a.schema.state.attrs)) {
    const group = key!=="world_knowhow" && rows.filter(r=>r.attr_key===key);
    if (group.length) list.appendChild(_ce("div","",_ce("dt","",label),_ce("dd","",...group.map(draw))));
  }
  if (!list.childNodes.length) main.appendChild(_ce("p","ca-hint",a.asOf ? _charText("char_now_empty") : _charWords("char_now_empty")));
  else {
    main.appendChild(list);
    if (!a.asOf) main.appendChild(_ce("p","ca-hint",_charText("char_line_hint")));
  }
  const know = rows.filter(r=>r.attr_key==="world_knowhow");
  const goals = _charGoals(a);
  if (goals.box) side.appendChild(goals.box);
  if (know.length) side.appendChild(_ce("section","",_ch("Hiểu biết đời thường","s_knowhow"),...know.map(draw)));
  if (!goals.count || !know.length) side.appendChild(_ce("section","ca-quiet",
    _ce("p","",_charText(goals.count ? "char_none_know" : know.length ? "char_none_goal" : "char_none_both")),
    !goals.box && goals.add));
  a.panel.appendChild(_ce("div","ca-cols",main,side));
}

function _charLedger(id,characterId) {
  navigateTo("#/chapters/"+id+"/findings/ledger_changes"+(characterId?"/"+characterId:""));
}

function _charState(a,row) {
  const next = a.latest+1;
  const box = _cc(_charWords(a.latest ? "from_effect":"from_effect_first",{next,n:a.latest}));
  const key = _cselect(box,"Mục","f_state_attr",a.schema.state.attrs,row?.attr_key);
  const value = _cfield(box,"f_state_value",row?.value,true);
  box.appendChild(_ce("p","ca-note",_charText("from_note",{next})));
  _cdialog(row ? _charText("from_title",a.person) : "Thêm tình trạng cho "+a.person.name,box,_charText("from_button",{next}),async()=>{
    await _charWrite(a.path+"/state_rows",{attr_key:key.value,value:value.value,replaces_state_row_id:row?.id});
    showToast(_charText("from_saved",{next}));
    await _charAfterSave(a);
  });
}

/** Phần mục tiêu ở cột phải; box là null khi chưa có gì để hiện ngoài nút thêm. */
function _charGoals(a) {
  const n = a.latest || 1, desk = a.desk;
  const lines = [], closed = _cc();
  for (const g of a.goals) {
    if (a.asOf && (!g.opened_chapter_number || g.opened_chapter_number>a.asOf)) continue;
    if (["achieved","failed","abandoned"].includes(g.status) && (!a.asOf || g.closed_chapter_number<=a.asOf)) {
      if (!a.asOf || g.closed_chapter_number) closed.appendChild(_cb(g.content,_ct(_charText("goal_status_"+g.status))));
      continue;
    }
    lines.push(_charLine(a,"goal-"+g.id,g.content,{
      note:g.opened_chapter_number && _charText("char_goal_since",{n:g.opened_chapter_number}),
      actions:["achieved","failed","abandoned"].map(status=>{
        const args = {status:_charText("goal_status_"+status),goal:g.content,name:a.person.name,n};
        return [_charText("goal_close_menu",args),async()=>{
          if (!await _uiConfirm({title:_charText("goal_close_title",args),body:_charWords("goal_close_body",args),
            confirmLabel:_charText("goal_close_button",args)})) return;
          await _charWrite("/api/character_goals/"+g.id,{status,closed_chapter_number:n},"PUT");
          await _charAfterSave(a);
          _charFocus("ca-add-goal");
        }];
      })}));
  }
  const add = !a.asOf && desk.goal==null && _cbtn(_charText("goal_add_button"),()=>{
    desk.goal = "";
    a.display("now");
    document.getElementById("ca-goal")?.focus();
  },"link");
  if (add) add.id = "ca-add-goal";
  const form = _cc();
  if (!a.asOf && desk.goal!=null) {
    const value = _cfield(form,"f_goal",desk.goal,true,0,"","ca-goal");
    value.addEventListener("input",()=>{desk.goal=value.value;});
    form.appendChild(_cc(_charText(a.latest?"goal_add_since":"goal_add_since_none",{n}),
      _cb(_cbtn("Thôi",()=>{
        desk.goal = null;
        a.display("now");
        document.getElementById("ca-add-goal")?.focus();
      }),_cbtn(_charText("goal_save_button"),async()=>{
        const content = value.value;
        await _charWrite(a.path+"/character_goals",{content,opened_chapter_number:n});
        if (desk.goal===content) desk.goal = null;
        // Lần tải lại có thể hỏng, nên ô phải đóng trước
        a.redraw();
        await _charAfterSave(a);
        _charFocus("ca-add-goal");
      },"btn btn-primary"))));
  }
  const box = (lines.length || closed.childNodes.length || form.childNodes.length) &&
    _ce("section","",_ch("Đang theo đuổi","s_goals"),!!form.childNodes.length && form,...lines,add,
      !!closed.childNodes.length && _uiRenderCollapsible({title:"Đã đóng",bodyNode:closed,summary:String(closed.childNodes.length)}));
  return {box,add,count:lines.length};
}

function _charInfo(a,p,liftId) {
  const box = _cc();
  const extras = a.people.filter(x=>x.tier==="extra");
  const edit = !!p;
  const pane = _cc();
  const tabs = _cc();
  box.appendChild(_cc(tabs,pane));
  let submit, view, saving = false;
  const views = {};
  /* Mỗi thẻ chỉ dựng một lần, nên đổi qua đổi lại vẫn còn chữ vừa gõ. Đang gửi thì chưa cho đổi thẻ. */
  const draw = lift => {
    if (!edit) tabs.replaceChildren(_ctabs({add:"Người mới",lift:"Nâng người thoáng qua"},lift?"lift":"add",id=>saving || draw(id==="lift")));
    if (view) Object.assign(view,{save,label:submit.textContent});
    view = views[lift];
    if (view) {
      pane.replaceChildren(view.form);
      save = view.save;
      submit.textContent = view.label;
      submit.disabled = lift && !extras.length;
      return;
    }
    const form = _cc();
    view = views[lift] = {form};
    pane.replaceChildren(form);
    if (lift) {
      submit.textContent = _charText("lift_button");
      submit.disabled = !extras.length;
      if (!extras.length) return form.appendChild(_ce("p","",_charWords("lift_none")));
      const who = _cselect(form,"Người thoáng qua","nv_lift",Object.fromEntries(extras.map(x=>[x.id,x.name])),liftId);
      const rank = _cselect(form,"Nâng lên hạng","f_tier",{support:"Phụ",main:"Chính"},"support");
      form.appendChild(_ce("p","",_charText("lift_note")));
      save = async()=> {
        // Nâng xong thì hộp đóng, chữ gõ dở ở thẻ "Người mới" đi theo
        const typed = [...(views[false]?.form.querySelectorAll("input,textarea") || [])].some(x=>x.value.trim());
        if (typed && !await _uiConfirmLeave(_uiGetMessage("add_new_leave"))) return false;
        // Nâng hạng thì ô Phác họa đang gõ không còn trên thẻ
        if (Number(who.value)===_charDesk?.id && !await _charLeaveFields()) return false;
        const person = await _charWrite("/api/characters/"+who.value,{tier:rank.value},"PUT");
        await _charAfterSave(a);
        _charGo(person.id);
      };
      return;
    }
    submit.disabled=false;
    submit.textContent = edit ? "Lưu":_charText("add_create");
    const name = _cfield(form,"f_name",p?.name);
    const warning = _cc();
    form.appendChild(warning);
    const tier = _cselect(form,"Hạng","f_tier",_charTiers,p?.tier || "main");
    const gender = _cselect(form,"Giới tính","f_gender",_charGenders,p?.gender || "");
    const age = _cfield(form,"f_age",p?.age);
    age.type="number";
    let aliases, color, intro;
    if (edit) {
      aliases = _cfield(form,"f_alias",p.aliases.join(", "));
      color = _cselect(form,"Màu lời thoại","f_color",{"":"Không chọn",...Object.fromEntries(_DIALOGUE_COLOR_SLOTS.map(s=>[s.slot,s.lightLabel]))},p.dialogue_color_slot || "");
    } else {
      const area = _cc();
      form.appendChild(area);
      const redraw = () => {
        const extra = tier.value==="extra";
        area.replaceChildren();
        intro = _cfield(area,extra?"f_sketch":"nv_add_who",intro?.value,true,extra ? 400 : 0);
        if (extra) intro.maxLength=400;
        area.appendChild(_ce("small","",_charText("add_note_rest")));
      };
      redraw();
      tier.addEventListener("change",redraw);
      name.addEventListener("input",()=>{
        warning.replaceChildren();
        const dup = a.people.find(x=>_charName(x.name)===_charName(name.value));
        submit.textContent = dup ? _uiGetMessage("add_dup").button : _charText("add_create");
        if (dup) warning.appendChild(_ce("div","ca-note",_charWords("add_dup",{other:dup.name,desc:""}),
          _cbtn("Mở thẻ của "+dup.name,()=>{_uiCloseDialog();_charGo(dup.id);},"link")));
      });
    }
    save = async()=>{
      const data = {name:name.value,tier:tier.value,gender:gender.value || null,age:age.value ? Number(age.value) : null};
      if (edit) {
        data.aliases = _parseAliasesInput(aliases.value);
        if (Number(color.value)!==Number(p.dialogue_color_slot)) data.dialogue_color_slot = Number(color.value) || null;
      } else data.core_json = {[tier.value==="extra"?"snapshot":"identity"]:intro.value};
      if (edit && (tier.value==="extra")!==(p.tier==="extra") && !await _charLeaveFields()) return false;
      const person = await _charWrite(edit?a.path:a.book+"/characters",data,edit?"PUT":"POST");
      // Thẻ đang có chữ gõ dở thì tác giả có thể chọn ở lại, nên danh sách phải có người mới ngay
      if (edit || _charUnsaved()) await _charAfterSave(a);
      if (!edit) _charGo(person.id);
    };
  };
  let save;
  submit = _cdialog(edit?_charText("info_dialog_title",p):_charText("add_dialog_title"),box,"Lưu",async()=>{
    saving = true;
    try { return await save(); }
    finally { saving = false; }
  });
  draw(!!liftId);
}

/** Đổi hạng làm đổi các mục hồ sơ, nên chữ đang gõ ở mục cũ phải được hỏi trước. */
async function _charLeaveFields() {
  if (_charUnsaved()==="char_edit_leave" && !await _uiConfirmLeave(_uiGetMessage("char_edit_leave"))) return false;
  if (_charDesk) Object.assign(_charDesk,{fields:{},draft:{}});
  return true;
}

function _charNew(a,item) {
  const p=a.person;
  const others=a.people.filter(x=>x!==p);
  const dup=others.find(x=>_charName(x.name)===_charName(p.name));
  const box=_ce("div","ca-note",_ch(_charText("new_banner",{n:item.chapter_number}),"nv_new"),
    _uiGetMessage("new_banner",{name:p.name}).body);
  if (dup) box.appendChild(_ce("p","",_charText("new_banner_dup",{other:dup.name,desc:""})));
  const choice=a.desk.choice ||= {option:dup?"merge":"keep",to:dup?.id};
  const choices=_cc();
  const target=_cc();
  const pick=_cselect(target,"Gộp vào","nv_merge_to",Object.fromEntries(others.map(x=>[x.id,x.name])),choice.to);
  const draw=()=>{
    choices.replaceChildren();
    for (const [key,id] of Object.entries({merge:"new_opt_old",keep:"new_opt_keep",delete:"new_opt_delete"})) {
      const other=a.name(Number(pick.value)) || dup?.name || others[0]?.name || p.name;
      const message=_uiGetMessage(id,{other});
      if (key==="merge" && dup?.id!==Number(pick.value)) message.body=_charText("new_opt_old_other");
      const radio=_ce("input");
      radio.type="radio";
      radio.name="character_new";
      radio.checked=choice.option===key;
      radio.disabled=key==="merge" && !others.length;
      radio.addEventListener("change",()=>{choice.option=key;draw();});
      choices.appendChild(_ce("label","ca-row",radio,_cc(message.title,_ce("small","",message.body))));
    }
    target.hidden=choice.option!=="merge";
  };
  pick.addEventListener("change",()=>{choice.to=Number(pick.value);draw();});
  draw();
  box.appendChild(_cc(choices,target,_charText("new_also_in_review",{n:item.chapter_number})));
  a.applyNew=async()=>{
    const option=choice.option;
    if (option==="merge") return _charMerge(a,Number(pick.value),item);
    if (option==="delete" && !await _charMayLeave()) return;
    if (option==="delete" && !await _uiConfirm({title:_charText("trash_title",p),body:_charWords("new_opt_delete"),danger:true,confirmLabel:"Xóa"})) return;
    await _charWrite("/api/proposals/"+item.id+(option==="keep"?"/accept":"/dismiss"),{});
    if (option==="delete") _charDrop();
    await _charAfterSave(a);
  };
  return box;
}

async function _charMerge(a,selected,proposal) {
  const box=_cc();
  const p=a.person;
  const others=a.people.filter(x=>x!==p);
  const to=_cselect(box,"Gộp vào","nv_merge_to",Object.fromEntries(others.map(x=>[x.id,x.name])),selected);
  const list=_cc();
  box.appendChild(_cc(list,_charWords("merge_warn",p)));
  const button=_cdialog(_charText("merge_title",p),box,"Gộp",async()=>{
    if (!await _charMayLeave()) return false;
    const id = to.value;
    const result = proposal ? (await _charWrite("/api/proposals/"+proposal.id+"/accept",{merge_into_character_id:Number(id)})).merge_result
      : await _charWrite(a.path+"/merge",{into_character_id:Number(id)});
    _charDrop();
    if (result?.conflicts?.length) {
      _charMergeDone(p.name,a.name(Number(id)),id,result.conflicts);
      return false;
    }
    _charGo(id);
  },true);
  const load=async()=>{
    button.disabled=true;
    const id=Number(to.value);
    if (!id) return;
    const data=await callApi(a.path+"/usage?into_character_id="+id);
    if (id!==Number(to.value)) return;
    const other=a.name(id);
    list.replaceChildren(_ch(_charText("merge_list_head",{other}),"nv_merge"));
    const names={scene:"Cảnh",dialogue_speaker:"Câu thoại",story_event:"Sự kiện",state_row:"Tình trạng",
      character_pair:"Thẻ đôi",address_term:"Xưng hô",character_goal:"Mục tiêu",foreshadow:"Chi tiết cần nhớ"};
    for (const [key,count] of Object.entries(data.merge_counts)) {
      if (count) list.appendChild(_cb(names[key],_ct(count)));
    }
    if (list.childNodes.length===1) list.appendChild(_ce("p","",_charText("merge_nothing",p)));
    button.textContent=_charText("merge_button",{other});
    button.disabled=false;
  };
  to.addEventListener("change",load);
  await load();
}

/** Gộp xong mà có mục trùng đã bỏ: kể từng mục rồi mới sang thẻ của người nhận. */
function _charMergeDone(name, other, id, conflicts) {
  const go = () => {
    _uiCloseDialog();
    _charGo(id);
  };
  const button = _uiGetMessage("merge_done",{other}).button;
  _uiOpenDialog({title:_charText("merge_done",{name,other}),
    bodyNode:_cc(_ce("p","",_uiGetMessage("merge_done").body),_ce("ul","",...[...new Set(conflicts.map(c=>c.message))].map(words=>_ce("li","",words)))),
    onRequestClose:go,actions:[{label:button,primary:true,autofocus:true,onClick:go}]});
}

function _charUsage(a,p,usage) {
  // Người trong thùng rác không có trong a.presence, nên số chương của họ lấy ở máy chủ
  const numbers=new Set([...usage.present_chapter_numbers,...(usage.written_chapter_numbers || [])]);
  for (const m of a.presence.marks) if (m.character_id===p.id && m.mark!=="planned")
    numbers.add(a.written.find(c=>c.chapter_id===m.chapter_id)?.number);
  return [...numbers].filter(Boolean).sort((x,y)=>x-y);
}
async function _charDelete(a) {
  if (!await _charMayLeave()) return;
  const p=a.person, usage=await callApi(a.path+"/usage");
  const numbers=_charUsage(a,p,usage);
  const lines=[_charText("trash_body",p)];
  if (usage.is_pov_character) lines.push(_charWords("trash_narrator",p));
  if (numbers.length) lines.push(_charText("trash_used_in",{name:p.name,k:numbers.length,list:numbers.join(", ")}));
  if (p.dialogue_color_slot) lines.push(_charText("trash_color",{color:_DIALOGUE_COLOR_SLOTS[p.dialogue_color_slot-1].lightLabel}));
  if (!await _uiConfirm({title:_charText("trash_title",p),body:lines,danger:true,confirmLabel:_charText("trash_button")})) return;
  await _charWrite(a.path,undefined,"DELETE");
  _charDrop();
  _charGo();
  await _charAfterSave(a);
}
async function _charTrash(a) {
  const k=a.trash.length;
  _charNext(a,"trash",k?"has_people":"nothing",{k});
  const back=_cbtn(_charText("trash_char_back"),()=>_charGo(),"link");
  back.id="ca-trash-back";
  const box=_ce("section","ca-trash",_ce("div","ca-sub",
    _ce("h2","",k?_charText("trash_char_count",{k}):"Thùng rác",_uiCreateInfoButton("tr_page")),back));
  a.body.appendChild(box);
  if (!k) return box.appendChild(_uiRenderEmpty(_uiGetMessage("tr_empty")));
  const usages=await Promise.all(a.trash.map(p=>callApi("/api/characters/"+p.id+"/usage")));
  /* Dòng vừa bấm mất đi thì con trỏ sang dòng đứng vào chỗ ấy, hết người thì về lối ra */
  const redraw=async(kind,i)=>{
    await _charAfterSave(a);
    const left=document.querySelectorAll(".ca-trash [data-do="+kind+"]");
    (left[Math.min(i,left.length-1)] || document.getElementById("ca-trash-back"))?.focus({preventScroll:true});
  };
  box.appendChild(_ce("ul","ca-trash-list",...a.trash.map((p,i)=>{
    const numbers=_charUsage(a,p,usages[i]), path="/api/characters/"+p.id;
    const usage=numbers.length?_charText("tr_usage",{list:numbers.map(n=>"chương "+n).join(", ")}):_charText("tr_usage_none");
    const label=_charText(p.deleted_at?"tr_row":"tr_row_no_date",{tier:_charTiers[p.tier],usage,
      date:p.deleted_at && new Date(p.deleted_at).toLocaleDateString("vi-VN")});
    const restore=_cbtn("Lấy lại",async()=>{
      await _charWrite(path+"/undelete");
      const people=await callApi(a.book+"/characters");
      const restored=people.find(x=>x.id===p.id);
      const noColor=(p.dialogue_color_slot || p.dialogue_color_hue!=null) &&
        !restored?.dialogue_color_slot && restored?.dialogue_color_hue==null;
      showToast(_charWords(noColor?"tr_restored_no_color":"tr_restored",p));
      await redraw("restore",i);
    });
    const purge=_cbtn("Xóa hẳn…",async()=>{
      if (!await _uiConfirm({title:_charText("tr_purge_title",p),body:_charWords("tr_purge_body",p),danger:true,confirmLabel:"Xóa hẳn"})) return;
      await _charWrite(path+"/purge");
      localStorage.removeItem("novelapp_recheck_"+p.id);
      showToast(_charText("tr_purged",p));
      await redraw("purge",i);
    },"link");
    restore.dataset.do="restore";
    purge.dataset.do="purge";
    for (const b of [restore,purge]) b.setAttribute("aria-label",b.textContent.replace("…","")+" "+p.name);
    return _ce("li","",_ce("div","",_ce("b","",p.name),_ce("small","",label)),restore,purge);
  })));
}

/** Đường dẫn trong thẻ; mở sẵn dòng của một người kia khi có mã người ấy. */
const _charRelPart = (id, otherId) => id+"/relations"+(otherId ? "/"+otherId : "");

function _charRelations(a) {
  const p = a.person, links = a.links;
  const openId = !a.asOf && a.parts[1]==="relations" ? Number(a.parts[2]) : 0;
  const main = _ce("div","ca-rels");
  a.panel.appendChild(main);
  if (a.people.length<2) return main.appendChild(_uiRenderEmpty({..._uiGetMessage("xh_need_two"),picture:"boat"}));
  const rows = a.people.filter(q=>q!==p && a.name(q.id)).map(q=>({q,name:a.name(q.id),out:links.current(p.id,q.id),back:links.current(q.id,p.id),
    pair:a.asOf ? null : a.pairs.find(x=>[x.first_character_id,x.second_character_id].every(id=>id===p.id || id===q.id)),
    count:links.together(p,q).length,offers:a.asOf ? [] : a.cards.filter(x=>_charOfferPeople(x).includes(q.id))}));
  const known = r=>r.out || r.back || r.pair;
  const half = r=>!r.out!==!r.back;
  const score = r=>(half(r) ? 1e6 : 0)+(r.pair ? 1e5 : 0)+r.count;
  const shown = r=>known(r) || r.offers.length || r.q.id===openId;
  const list = rows.filter(shown).sort((r,s)=>score(s)-score(r));
  const linked = rows.filter(known).length, halves = a.asOf ? 0 : rows.filter(half).length;
  const lead = _ce("p","ca-hint",linked ? _charText("rel_count",{name:p.name,k:linked}) :
    a.asOf ? "Lúc ấy chưa ghi cách gọi." : _charWords("xh_out_empty",p),_uiCreateInfoButton("xh_page"));
  if (halves) lead.append(_ce("span","ca-miss",_charText("rel_half_count",{k:halves})),_uiCreateInfoButton("xh_miss"));
  const top = _ce("div","ca-sub",lead);
  main.appendChild(top);
  if (!a.asOf) {
    const free = rows.filter(r=>!r.pair).map(r=>r.q);
    const lacking = rows.filter(r=>!r.out || !r.back);
    const link = (id,label,run) => Object.assign(_cbtn(label,run,"link"),{id});
    // Người thoáng qua không tạo thẻ đôi từ thẻ của mình; ghép từ thẻ của người Chính hoặc Phụ
    const pairing = p.tier!=="extra" && (free.length ? link("ca-pair-add","Tạo thẻ đôi",()=>_charPairForm(a,free)) :
      _ce("small","",_charText("pair_other_none",p)));
    const tools = _ce("div","ca-line-b",pairing,pairing && _uiCreateInfoButton("s_rel"),
      lacking.length>0 && link("ca-term-add",_charText("rel_set_other"),()=>_charAddressPick(a,lacking)));
    top.appendChild(tools);
  }
  if (list.length) main.appendChild(_ce("ul","ca-rel-list",...list.map(r=>_charRelRow(a,r,r.q.id===openId))));
  if (a.asOf) return main.append(_ce("h3","","Thẻ đôi"),_ce("p","ca-note",_charWords("asof_current_only",{n:a.asOf})));
  const met = rows.filter(r=>!shown(r) && r.count).sort((r,s)=>s.count-r.count);
  if (!met.length) return;
  const body = _ce("ul","ca-met",...met.map(r=>{
    const set = _cbtn("Đặt cách gọi",()=>_charAddressForm(a,p,r.q),"link");
    set.id = "ca-term-"+p.id+"-"+r.q.id;
    set.setAttribute("aria-label",_charText("rel_set",{name:p.name,other:r.name}));
    return _ce("li","",_ce("span","",_ce("b","",r.name)," ",_charText("rel_met_count",{k:r.count})),set);
  }));
  main.appendChild(_uiRenderCollapsible({title:_charText("rel_met",{k:met.length}),open:!!a.desk.met,
    onToggle:on=>{a.desk.met = on;},bodyNode:_cc(_ce("p","ca-hint",_uiGetMessage("rel_met").body),body)}));
}

/** Một người kia: hai chiều xưng gọi trên cùng một dòng, bấm để mở phần còn lại. */
function _charRelRow(a, {q,name,out,back,pair,offers}, open) {
  const p = a.person;
  const feel = from => pair && (pair.first_character_id===from ? pair.first_to_second : pair.second_to_first);
  const side = (from, to, term, reverse) => _ce("span","ca-rel-w",_ce("small","",_charText("rel_side",{name:from,other:to})),
    term ? _ce("span","",..._charTermWords(term),!a.asOf && term.source==="ai_suggested" && _ct(_charText("xh_ai_tag"))) :
      _ce("span",reverse && !a.asOf ? "ca-miss" : "ca-hint",_charText("rel_terms_none")));
  const role = feel(q.id)?.bond_role;
  const cells = [_ce("span","ca-rel-n",_ce("b","",name),role && _ce("small","",role)),
    side(p.name,name,out,back),side(name,p.name,back,out)];
  if (a.asOf) return _ce("li","",_ce("div","ca-rel-h",...cells));
  const head = _cbtn("",()=>a.openRow(open ? null : q.id),"ca-rel-h");
  head.id = "ca-rel-"+q.id;
  head.setAttribute("aria-expanded",String(open));
  head.append(...cells,_uiCreateIcon("i-chev","ic ic-sm chev"));
  const row = _ce("li",open ? "is-open" : "",head,...offers.map(item=>_charOfferLine(a,item,q.id)));
  if (!open) return row;
  const part = (x, y, term) => {
    const d = feel(x.id);
    return _ce("section","",_ce("h4","",_charText("pair_dir_title",{name:x.name,other:y.name})),
      d?.bond_role && _ce("p","",d.bond_role),d?.note && _ce("p","",d.note),..._charTermDetail(a,x,y,term));
  };
  const link = (id,label,run) => Object.assign(_cbtn(label,run,"link"),{id:"ca-"+id+"-"+q.id});
  row.appendChild(_ce("div","ca-rel-b",
    pair?.shared_history && _ce("p","ca-prose",pair.shared_history),
    _ce("div","ca-two",part(p,q,out),part(q,p,back)),
    _ce("div","ca-line-b",
      pair ? link("pair","Sửa thẻ đôi",()=>_charPairForm(a,[q],pair)) :
        p.tier!=="extra" && link("pair","Tạo thẻ đôi",()=>_charPairForm(a,[q])),
      pair && link("unpair",_charText("pair_delete_menu"),async()=>{
        if (!await _uiConfirm({title:_charText("pair_delete_title",{name:p.name,other:q.name}),
          body:_charWords("pair_delete_body"),danger:true,confirmLabel:_charText("pair_delete_button")})) return;
        await _charWrite("/api/character_pairs/"+pair.id,undefined,"DELETE");
        await _charAfterSave(a);
        _charFocus("ca-rel-"+q.id);
      }),
      link("open",_charText("tl_open_card",q),()=>_charGo(q.id)))));
  return row;
}

/** Tạo hoặc sửa thẻ đôi. Lưu hỏng giữa chừng thì hộp còn mở, bấm Lưu lần nữa chỉ gửi phần chưa lưu được. */
function _charPairForm(a, others, pair) {
  const p = a.person;
  const form = _cc();
  const pick = !pair && others.length>1 && _cselect(form,"Người kia","pair_other",Object.fromEntries(others.map(x=>[x.id,x.name])));
  const history = _cfield(form,"rel_history",pair?.shared_history,true);
  const hint = _ce("p","ca-hint",_charText("pair_start_missing"));
  const remind = () => {hint.hidden = !!history.value.trim();};
  history.addEventListener("input",remind);
  remind();
  const directions = _ce("div","ca-two");
  const fail = _charFormError();
  form.append(hint,directions,fail.node);
  let inputs = [], saved = pair, sent = "";
  const draw = () => {
    const other = pick ? others.find(x=>x.id===Number(pick.value)) : others[0];
    const people = pair && pair.first_character_id!==p.id ? [other,p] : [p,other];
    const typed = inputs;
    directions.replaceChildren();
    inputs = people.map((x,i)=>{
      const y = people[1-i], was = typed[i];
      const d = pair?.[i ? "second_to_first" : "first_to_second"];
      const part = _ce("section","ca-stack",_ce("h4","",_charText("pair_dir_title",{name:x.name,other:y.name})));
      const role = _cfield(part,"rel_role",was ? was.role.value : d?.bond_role);
      const note = _cfield(part,"rel_attitude",was ? was.note.value : d?.note,true);
      const term = a.links.current(x.id,y.id);
      let self, call;
      if (term) part.appendChild(_ce("p","ca-hint",..._charTermWords(term)));
      else if (!pair) {
        self = _cfield(part,"xh_self",was?.self?.value);
        call = _cfield(part,"xh_call",was?.call?.value);
      }
      directions.appendChild(part);
      return {x,y,role,note,self,call};
    });
    directions.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea);
  };
  const args = () => ({name:p.name,other:inputs.map(r=>r.x).find(x=>x.id!==p.id).name});
  draw();
  if (pick) pick.addEventListener("change",draw);
  _cdialog(pair ? _charText("pair_edit_title",args()) : _charText("pair_new_title",p),form,_charText("pair_save_button"),async()=>{
    // Ghi một nửa xưng hô thì báo trước khi gửi bất cứ thứ gì
    for (const r of inputs) if (r.self && !r.termSaved && !fail.terms(r.self,r.call,true)) return false;
    fail.clear();
    const data = inputs.map(r=>({bond_role:r.role.value,note:r.note.value}));
    const body = {shared_history:history.value,first_to_second:data[0],second_to_first:data[1]};
    const other = inputs.map(r=>r.x).find(x=>x.id!==p.id);
    const text = JSON.stringify(body);
    try {
      if (text!==sent) {
        const result = await _charWrite(saved ? "/api/character_pairs/"+saved.id : a.book+"/character_pairs",
          saved ? body : {...body,first_character_id:inputs[0].x.id,second_character_id:inputs[1].x.id},saved ? "PUT" : "POST");
        saved ||= result;
        sent = text;
        if (pick) pick.disabled = true;
      }
      for (const r of inputs) if (r.self && !r.termSaved && r.self.value.trim()) {
        await _charWrite(a.book+"/address_terms",{speaker_character_id:r.x.id,listener_character_id:r.y.id,
          self_term:r.self.value,listener_term:r.call.value});
        r.termSaved = r.self.disabled = r.call.disabled = true;
      }
    } catch (err) {
      _charTyped = true;
      fail.show(_uiGetUserErrorText(err));
      // Phần đã lưu phải hiện ngay trên thẻ, dù tác giả bấm Thôi
      if (sent) await _charAfterSave(a,other.id);
      return false;
    }
    await _charAfterSave(a,other.id);
    return "ca-rel-"+other.id;
  },false,true);
}

function _charDraft(a) {
  const item=a.draft, fields=item.payload_json.fields;
  const box=_ce("div","ca-note",_ch("Hồ sơ soạn sẵn","s_core_draft"),
    _charText("core_draft_from",{act:a.act}),_ce("p","",_charText("core_draft_hint")));
  const inputs={}, desk=a.desk;
  if (desk.draftId!==item.id) Object.assign(desk,{draftId:item.id,draft:{}});
  for (const spec of _getCoreFieldSpecsForTier(a.person.tier,a.schema)) {
    const k=spec.key;
    if (!fields[k]) {
      box.appendChild(_cb(spec.label,_charText("core_draft_skipped_field")));
      continue;
    }
    inputs[k]=_cfield(box,_charFields[k],desk.draft[k] ?? fields[k],true,_getFieldCap(spec,a.person.tier,a.person.gender),"","ca-draft-"+k);
    box.appendChild(_ce("p","ca-hint",_charText("core_draft_cur")+": "+(a.person.core_json[k] || _charText("char_field_empty"))));
    inputs[k].addEventListener("input",()=>{
      if (inputs[k].value===fields[k]) delete desk.draft[k];
      else desk.draft[k]=inputs[k].value;
    });
    inputs[k].addEventListener("focus",()=>a.task("xem hồ sơ AI soạn sẵn cho "+a.person.name));
  }
  const path="/api/proposals/"+item.id;
  box.appendChild(_cb(_cbtn("Lưu hồ sơ",async()=>{
    const fields=Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.value]));
    const changed=Object.entries(fields).some(([key,value])=>value.trim()!==(a.person.core_json[key] || "").trim());
    await _charWrite(path+"/accept",{fields});
    desk.draft={};
    showToast(_charText("core_draft_saved",{name:a.person.name}),{onUndo:changed ? async()=>{
      await _charWrite(a.path+"/core_undo");
      await _charAfterSave(a);
    } : undefined});
    await _charAfterSave(a);
  },"btn btn-primary"),_charDanger("Bỏ bản soạn sẵn…",async()=>{
    if (!await _uiConfirm({title:_charText("core_draft_drop_title",a.person),body:_charWords("core_draft_drop_body"),
      danger:true,confirmLabel:_charText("core_draft_drop_button")})) return;
    await _charWrite(path+"/dismiss");
    desk.draft={};
    await _charAfterSave(a);
  })));
  return box;
}

/* Các chương mà AI đang soạn lại đề xuất */
const _charRegens = new Set();

/** Vẽ lại thẻ đang hiện sau khi một việc AI chạy lâu kết thúc; fresh: tải lại dữ liệu mới. */
async function _charRefresh(fresh, personId) {
  const a = _charScreen;
  if (!a?.redraw || personId && a.person?.id!==personId) return;
  try { if (fresh) return await a.reload(); }
  catch (err) { showToast(_uiGetUserErrorText(err),true); }
  a.redraw();
}

/** Soạn lại đề xuất của một chương; chỉ chương mới nhất mới soạn lại được. */
function _charRegenButton(a, item) {
  const n = item.chapter_number, chapterId = item.chapter_id;
  const text = _uiGetMessage("prop_regen_title",{n});
  const label = _uiGetMessage("prop_stale").button;
  const button = _cbtn(label,async()=>{
    if (!await _uiConfirm({title:text.title,body:text.body,confirmLabel:text.button})) return;
    // Đề xuất của chương này sẽ được thay hết, nên chữ đang sửa ở đó phải được hỏi trước
    const mine = a.cards.filter(x=>x.chapter_id===chapterId && a.desk.edits[x.id]);
    if (mine.some(x=>_charEdited(a.desk.edits[x.id])) && !await _uiConfirmLeave(_uiGetMessage("char_text_leave"))) return;
    for (const x of mine) delete a.desk.edits[x.id];
    _charRegens.add(chapterId);
    a.redraw();
    let done = false;
    try {
      await callApi("/api/chapters/"+chapterId+"/update_state?ignore_checkpoint=true",{method:"POST"});
      done = true;
      showToast(_charWords("prop_regen_done",{n}));
    } catch (err) {
      showToast(_charWords("er_ai_action",{task:label,reason:_uiGetUserErrorText(err)}),true);
    }
    _charRegens.delete(chapterId);
    await _charRefresh(done);
  });
  if (n===a.latest) return [button];
  const reason = _ce("small","",_charWords("prop_regen_locked",{n}));
  _uiBindLockedButton(button,reason,reason.textContent);
  return [button,reason];
}

/** Hai người mà một đề xuất thẻ đôi hoặc xưng hô nói tới; đề xuất sửa hồ sơ thì trống. */
function _charOfferPeople({kind, character_id:id, payload_json:data}) {
  return kind==="core_change" ? [] : kind==="bond_new" ? [data.first_character_id,data.second_character_id] : [id,data.listener_character_id];
}
function _charOfferName(a, item) {
  if (item.kind==="core_change") return _charLabel(item.payload_json.field);
  const [name,other] = _charOfferPeople(item).map(a.name);
  return item.kind==="bond_new" ? name+" và "+other : _charText("rel_side",{name,other});
}
/** Phần sửa được của một đề xuất. */
function _charOfferFields({kind, payload_json:data}) {
  return kind==="core_change" ? {value:data.to} : kind==="bond_new" ? {shared_history:data.shared_history || ""} :
    {self_term:data.self_term,listener_term:data.listener_term};
}

/** Nhận hoặc bỏ qua một đề xuất; hỏng thì đề xuất ở nguyên chỗ, lời báo hiện ở fail. */
async function _charAnswer(a, item, accept, box, fail) {
  const data = item.payload_json;
  const typed = [...box.querySelectorAll("input"),...box.querySelectorAll("textarea")];
  const body = {...(item.kind==="bond_new" && {first_to_second:data.first_to_second,second_to_first:data.second_to_first}),
    ...(item.kind==="address_change" && {change_reason:data.change_reason}),
    ...(a.desk.edits[item.id]?.now || _charOfferFields(item))};
  fail.clear();
  typed.forEach(input=>{input.disabled = true;});
  try {
    await _charWrite("/api/proposals/"+item.id+(accept ? "/accept" : "/dismiss"),accept ? body : undefined);
  } catch (err) {
    if (!a.isHere()) showToast(_uiGetUserErrorText(err),true);
    typed.forEach(input=>{input.disabled = false;});
    fail.show(_uiGetUserErrorText(err),typed[0]);
    return "";
  }
  _charAnswered += 1;
  delete a.desk.edits[item.id];
  const done = _charText(accept ? "prop_log_accepted" : "prop_log_skipped",{what:_charOfferName(a,item)});
  // Đã gửi xong mà lần tải lại hỏng thì vẫn phải bỏ các nút, để không gửi trùng
  box.replaceChildren(_ce("p","ca-hint",done));
  if (a.isHere()) return done;
  // Tác giả đã sang thẻ khác trong lúc chờ: báo ở đó, và số đề xuất ở đó cũng phải đổi theo
  showToast(done+".");
  await _charRefresh(true);
  return "";
}

/** Tô những câu không có ở bản kia, để thấy ngay chỗ đổi. */
function _charDiff(text, other) {
  if (!text || !other) return [text];
  const cut = value => value.split(/(?<=[.;!?…]\s+|\n)(?=\S)/u);
  const same = new Set(cut(other).map(part=>part.trim()));
  return cut(text).flatMap(part=>{
    const words = part.trim();
    return same.has(words) ? [part] : [_ce("mark","",words),part.slice(part.indexOf(words)+words.length)];
  });
}

/** Các nút của một đề xuất, hoặc câu đang soạn lại khi AI sắp thay nó. */
function _charOfferTools(a, item, answer, edit) {
  if (_charRegens.has(item.chapter_id)) return _ce("p","ca-hint",_charText("prop_regen_running",{n:item.chapter_number}));
  const editing = !!a.desk.edits[item.id];
  const link = (id,label,run,cls) => Object.assign(_cbtn(label,run,cls),{id:"ca-"+id+"-"+item.id});
  return _ce("div","ca-row",link("take",editing ? "Lưu và nhận" : "Nhận",()=>answer(true),"btn btn-primary btn-sm"),
    editing ? link("back","Thôi",()=>{
      delete a.desk.edits[item.id];
      a.redraw();
      document.getElementById("ca-fix-"+item.id)?.focus();
    }) : link("fix","Sửa rồi nhận",edit),link("skip","Bỏ qua",()=>answer(false),"link"));
}

/** Đề xuất về hai người, hiện ngay ở dòng quan hệ của họ. */
function _charOfferLine(a, item, otherId) {
  const data = item.payload_json, n = item.chapter_number;
  const box = _ce("div","ca-offer");
  if (item.kind==="bond_new") {
    const text = _uiGetMessage("rel_prop_pair");
    const open = _cbtn(text.button,()=>a.openProposal(item.id));
    open.id = "ca-offer-"+item.id;
    box.append(_ce("p","",text.title),open);
    return box;
  }
  const fail = _charFormError();
  const why = data.change_reason || data.reason;
  box.append(_ce("p","",_charText("rel_prop_terms",{n,name:a.name(item.character_id),self:data.self_term,call:data.listener_term}),
    why && _ce("small",""," ",why)),
  _charOfferTools(a,item,async accept=>{
    const done = await _charAnswer(a,item,accept,box,fail);
    if (!done) return;
    showToast(done+".");
    await _charAfterSave(a);
    _charFocus(document.getElementById("ca-rel-"+otherId) ? "ca-rel-"+otherId : "ca-term-add");
  },()=>a.openProposal(item.id,true)),fail.node);
  return box;
}

function _charStartEdit(a, item) {
  const was = _charOfferFields(item);
  a.desk.edits[item.id] ||= {was,now:{...was}};
}
/** Đưa màn và con trỏ tới đề xuất vừa được chọn. */
function _charShowTarget() {
  const target = _charTarget;
  _charTarget = null;
  if (!target) return;
  const box = document.getElementById("ca-prop-"+target.id);
  (box?.querySelector("textarea") || box?.querySelector("input") || document.getElementById("ca-take-"+target.id))?.focus({preventScroll:true});
  box?.scrollIntoView({block:"center"});
}

/** Xem đề xuất của AI về một người: nhận hoặc bỏ qua xong thì tới ngay đề xuất kế tiếp. */
function _charProposals(a) {
  const p = a.person, desk = a.desk;
  if (_charTarget?.edit) {
    const item = a.cards.find(x=>x.id===_charTarget.id);
    if (item && !_charRegens.has(item.chapter_id)) _charStartEdit(a,item);
  }
  const box = _ce("div","ca-props");
  a.panel.appendChild(box);
  const head = _ce("h3","",a.cards.length ? a.cards.length+" đề xuất của AI" : "Đề xuất của AI");
  head.id = "ca-prop-head";
  head.tabIndex = -1;
  box.appendChild(_ce("div","ca-row",head,_uiCreateInfoButton("s_prop","Đề xuất của AI")));
  if (a.cards.length) box.appendChild(_ce("p","ca-hint",_charText("prop_drawer_intro")));
  if (desk.log.length) box.appendChild(_ce("ul","ca-log",...desk.log.map(text=>_ce("li","",_uiCreateIcon("i-check","ic ic-sm"),text))));
  if (a.cards.length) return box.appendChild(_ce("ol","ca-prop-list",...a.cards.map((item,i)=>_charProposal(a,item,a.cards[i+1] || a.cards[i-1]))));
  const left = id => a.forPerson(id).filter(x=>!["core_draft","character_new"].includes(x.kind)).length;
  const others = a.people.filter(x=>x!==p && left(x.id));
  box.appendChild(_ce("p","",_charText(desk.log.length ? "prop_card_done" : "char_ai_none",p)));
  if (others.length) box.append(_ce("p","ca-hint",_charText("prop_card_others")),
    _ce("div","ca-row",...others.map(x=>_cbtn(x.name+" ("+left(x.id)+")",()=>_charGo(x.id+"/proposals")))));
}

function _charProposal(a, item, nextItem) {
  const data = item.payload_json, kind = item.kind, current = item.current || {};
  const core = kind==="core_change", pair = kind==="bond_new";
  const edit = a.desk.edits[item.id];
  const [first,second] = _charOfferPeople(item);
  const words = (term, other) => _charTermWords(term).map(part=>
    part.nodeType===1 && other.self_term && ![other.self_term,other.listener_term].includes(part.textContent) ? _ce("mark","",part) : part);
  const direction = (from, to, d) => (d?.bond_role || d?.note) && _ce("p","",_ce("b","",_charText("pair_dir_title",
    {name:a.name(from),other:a.name(to)}),": "),[d.bond_role?.replace(/\.$/,""),d.note].filter(Boolean).join(". "));
  const before = core ? (current.value ? _charDiff(current.value,data.to) : [_charText("prop_before_none")]) :
    pair ? [_charText("prop_before_no_pair")] : current.self_term ? words(current,data) : [_charText("prop_before_none")];
  const after = _ce("div","");
  if (edit) for (const [key,value] of Object.entries(edit.now)) {
    const input = _cfield(after,({shared_history:"rel_history",self_term:"xh_self",listener_term:"xh_call"})[key] || "pd_edit",
      value,core || pair,0,"","ca-fix-"+item.id+"-"+key);
    input.addEventListener("input",()=>{edit.now[key] = input.value;});
  }
  if (!edit) after.appendChild(_ce("p","",...(core ? _charDiff(data.to,current.value) : pair ? [data.shared_history] : words(data,current))));
  if (pair) after.append(...[direction(first,second,data.first_to_second),direction(second,first,data.second_to_first)].filter(Boolean));
  const box = _ce("li","ca-prop",_ce("h4","",_charText("pd_kind_"+kind)+": "+_charOfferName(a,item)));
  box.id = "ca-prop-"+item.id;
  box.appendChild(_ce("small","","Chương "+item.chapter_number));
  if (core && data.input_hash && _sha256Hex(current.value || "")!==data.input_hash && !_charRegens.has(item.chapter_id))
    box.appendChild(_ce("div","ca-note",_charWords("prop_stale",{time:formatDateTimeVi(item.created_at),field:_charLabel(data.field)}),
      _ce("div","ca-row",..._charRegenButton(a,item))));
  box.appendChild(_ce("div","ca-compare",_ce("div","",_ce("small","","Đang có"),_ce("p","",...before)),
    _ce("div","",_ce("small","","Sau khi nhận"),after)));
  const why = data.change_reason || data.reason;
  if (why) box.appendChild(_ce("p","ca-hint",_charText("prop_why")," ",why));
  const fail = _charFormError();
  box.append(_charOfferTools(a,item,async accept=>{
    const done = await _charAnswer(a,item,accept,box,fail);
    if (!done) return;
    a.desk.log.push(done);
    await _charAfterSave(a);
    _charFocus(nextItem ? "ca-take-"+nextItem.id : "ca-prop-head");
    document.getElementById(nextItem ? "ca-prop-"+nextItem.id : "ca-prop-head")?.scrollIntoView({block:"nearest"});
  },()=>{
    _charStartEdit(a,item);
    a.redraw();
    _charTarget = {id:item.id};
    _charShowTarget();
  }),fail.node);
  return box;
}

/** Gửi ghi chú cho AI. Tác giả rời thẻ thì việc vẫn chạy, quay lại thấy đúng trạng thái. */
async function _charDesignRun(a) {
  const p = a.person, note = _charNote(p.id);
  Object.assign(note,{running:true,error:"",sent:note.text});
  a.redraw();
  let done = false;
  try {
    // Nhân vật tạo từ lâu còn mục hồ sơ kiểu cũ, máy chủ không nhận các mục ấy
    const fields = Object.fromEntries(_getCoreFieldSpecsForTier(p.tier,a.schema).filter(f=>f.key in p.core_json).map(f=>[f.key,p.core_json[f.key]]));
    await callApi(a.path+"/card_suggest",{method:"POST",body:{author_text:note.text,current_fields:fields}});
    Object.assign(note,{text:"",sent:"",compose:false,pick:0});
    if (_charDesk?.id===p.id) _charDesk.routed = {};
    done = true;
  } catch (err) {
    note.error = _charWords("er_ai_action",{task:_charText("cs_open_button"),reason:_uiGetUserErrorText(err)});
  }
  note.running = false;
  await _charRefresh(done,p.id);
}

function _charDesign(a) {
  const p = a.person, result = a.suggest, note = _charNote(p.id);
  const box = _ce("div","ca-props");
  a.panel.appendChild(box);
  box.appendChild(_ce("div","ca-row",_ce("h3","",_charText("cs_open_button")),_uiCreateInfoButton("cs_tool",_charText("cs_open_button"))));
  if (result && !note.compose && !note.running && !note.error) return _charDesignResult(a,result,box);
  box.appendChild(_ce("p","ca-hint",_charText("cs_intro",p)));
  const form = _ce("div","ca-stack");
  const text = _cfield(form,"cs_input",note.text,true,0,"","ca-design-text");
  text.readOnly = note.running;
  const status = _ce("p",note.error ? "f-error" : "ca-hint",note.running ? _charWords("cs_running") : note.error);
  status.setAttribute("role","status");
  text.addEventListener("input",()=>{note.text = text.value;});
  const run = !note.running && _cbtn(_charText("cs_run_button"),()=>{
    if (note.text.trim()) return _charDesignRun(a);
    status.textContent = _charText("cs_input_empty");
    text.focus();
  },"btn btn-primary");
  const last = result && !note.running && _cbtn(_charText("cs_last_menu"),()=>{
    Object.assign(note,{compose:false,error:""});
    a.redraw();
  },"link");
  form.append(status,_ce("div","ca-row",run,last));
  box.appendChild(form);
}

function _charDesignResult(a, result, box) {
  const p = a.person, note = _charNote(p.id);
  const stale = result.stale_fields || [];
  if (stale.length) box.appendChild(_ce("div","ca-note",_charWords("cs_stale",{name:p.name,
    time:formatDateTimeVi(result.created_at),field:stale.map(_charLabel).join(", ")}),
  p.tier!=="extra" && _ce("div","ca-row",_cbtn(_uiGetMessage("cs_stale").button,()=>{
    note.compose = true;
    a.redraw();
    document.getElementById("ca-design-text")?.focus();
  }))));
  const choices = [...result.options,{fields:result.thin}], checks = [...result.checks.options,result.checks.thin];
  const pick = Math.min(note.pick,choices.length-1), thin = pick===choices.length-1;
  const choice = choices[pick], check = checks[pick];
  box.appendChild(_ce("p","ca-hint",_uiGetMessage("cs_directions").body));
  const tabs = _ctabs(choices.map((_,i)=>{
    const count = checks[i].card_warnings.length+checks[i].role_words.length+Object.values(checks[i].field_warnings || {}).flat().length;
    return (i===choices.length-1 ? _charText("cs_tab_thin") : _charText("cs_tab_option",{k:i+1}))+(count ? " · "+_charText("cs_tab_issue",{k:count}) : "");
  }),String(pick),i=>{
    note.pick = Number(i);
    a.redraw();
  });
  tabs.querySelectorAll("button").forEach((button,i)=>{button.id = "ca-way-"+i;});
  box.appendChild(tabs);
  const main = _ce("section","ca-main"), side = _ce("aside","ca-side");
  const apply = _cbtn(_charText(thin ? "cs_apply_thin" : "cs_apply_option",{k:pick+1}),async()=>{
    const filled = Object.fromEntries(Object.entries(choice.fields).filter(([,value])=>value));
    if (!Object.keys(filled).length) return;
    const typed = Object.entries(a.desk.fields).some(([key,value])=>key in filled && value!==filled[key] && value!==_charSaved(p,key));
    if (typed && !await _uiConfirmLeave(_uiGetMessage("char_edit_leave"))) return;
    Object.assign(a.desk.fields,filled);
    a.edit(Object.keys(filled)[0]);
    showToast(_charText("cs_applied"));
  },"btn btn-primary");
  main.appendChild(_ce("div","ca-way",_ce("p","",choice.summary || _uiGetMessage("cs_tab_thin").body),
    p.tier==="extra" ? _ce("small","",_charText("char_extra_note")) : apply));
  if (check.role_words.length) main.appendChild(_ce("p","ca-note",_charText("cs_role_word",{
    items:check.role_words.map(r=>r.word+" ("+r.count+")").join(", ")})));
  for (const field of _getCoreFieldSpecsForTier(p.tier,a.schema)) {
    const key = field.key, value = choice.fields[key] || "", saved = _charSaved(p,key);
    const cap = _getFieldCap(field,p.tier,p.gender), k = _uiCharLen(value);
    const edited = stale.includes(key) && a.history.find(x=>x.field===key && x.source==="author_edit")?.created_at;
    main.appendChild(_ce("section","ca-design-f",_ce("div","ca-row",_ce("h4","",field.label),
      value && _ce("small",k>cap ? "ca-miss" : "",_charWords(k>cap ? "cs_field_over" : "cs_field_len",{k,cap})),
      edited && _ct(_charText("cs_stale_field",{time:formatDateTimeVi(edited)}))),
    _ce("p",value ? "ca-prose" : "ca-hint",value || _charWords("cs_field_empty")),
    ...(check.field_warnings?.[key] || []).map(w=>_ce("p","ca-note",w.message)),
    saved!==value && _ce("p","ca-now",_ce("small","",_charText("cs_field_current"))," ",saved || _charText("char_field_empty"))));
  }
  if (result.routed.length) side.appendChild(_charRouted(a,result));
  if (result.similar_to.length) side.appendChild(_ce("section","",_ce("h3","",_charText("cs_similar")),
    _ce("p","ca-hint",_uiGetMessage("cs_similar").body),
    ...result.similar_to.map((s,i)=>_ce("p","",_ce("b","",result.checks.similar_to[i]?.character_name || ""),": ",s.how))));
  if (result.filtered.length) side.appendChild(_uiRenderCollapsible({title:_charText("cs_filtered_row"),summary:String(result.filtered.length),
    bodyNode:_cc(_uiCreateInfoButton("cs_filtered"),...result.filtered.map(x=>_ce("p","",_charText("cs_filtered_original",x)," ",x.reason)))}));
  box.appendChild(_ce("div","ca-cols",main,side));
}

/** Các mục AI tách khỏi hồ sơ để ghi sang sổ khác. */
function _charRouted(a, result) {
  const p = a.person, kept = a.desk.routed;
  const box = _ce("section","",_ch(UI_TEXT.info.cs_routed[0],"cs_routed"),_ce("p","ca-hint",_charText("cs_routed_intro")));
  const inputs = result.routed.map((r,index)=>{
    const check = result.checks.routed[index];
    const kind = r.kind==="bond" ? (check.valid_bond ? check.has_existing_pair ? "bond_existing" : "bond_new" : "bond_unknown") : r.kind;
    const keep = (key, value, same) => {
      const row = kept[index] ||= {};
      if (same) delete row[key];
      else row[key] = value;
    };
    const cb = _ce("input");
    cb.type = "checkbox";
    cb.disabled = r.accepted || !check.selectable;
    cb.checked = !cb.disabled && !kept[index]?.off;
    const label = a.schema.card_suggest.routed_labels[r.kind].replace("{other_name}",check.other_character_name || "");
    cb.setAttribute("aria-label",label);
    const row = _ce("div");
    const text = _cfield(row,"cs_routed",cb.disabled ? r.text : kept[index]?.text ?? r.text,true,0,label,"ca-routed-"+index);
    text.disabled = cb.disabled;
    row.appendChild(_ce("small","",_charText("cs_routed_"+kind,{name:p.name,other:check.other_character_name})));
    if (r.accepted) row.appendChild(_ct(_charText("cs_routed_accepted")));
    text.addEventListener("input",()=>keep("text",text.value,text.value===r.text));
    cb.addEventListener("change",()=>{
      keep("off",true,cb.checked);
      update();
    });
    box.appendChild(_ce("div","ca-routed",cb,row));
    return {cb,text,index};
  });
  const fail = _charFormError();
  const accept = _cbtn("",async()=>{
    fail.clear();
    const items = inputs.filter(x=>x.cb.checked).map(x=>({index:x.index,text:x.text.value}));
    if (!items.length) return fail.show(_charText("cs_routed_none"));
    try { await _charWrite(a.path+"/card_suggest/accept_routed",{items}); }
    catch (err) { return fail.show(_uiGetUserErrorText(err)); }
    for (const item of items) delete kept[item.index];
    showToast(_charText("cs_routed_done",{k:items.length}));
    await _charAfterSave(a);
  });
  accept.id = "ca-routed-take";
  const update = () => {accept.textContent = _charText("cs_routed_button",{k:inputs.filter(x=>x.cb.checked).length});};
  update();
  box.append(fail.node,accept);
  return box;
}
