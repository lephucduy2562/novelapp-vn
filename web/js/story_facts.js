/* ==========================================================================
   story_facts.js — Khu Cốt truyện › Ai biết gì (#/world/story_facts)
   ========================================================================== */

const _SF_STATUS_OPTIONS = [
  { value: "knows", label: "Biết" },
  { value: "suspects", label: "Ngờ" },
  { value: "believes_false", label: "Tin sai" },
];

const _SF_STATUS_LABELS = {
  knows: "Biết",
  suspects: "Ngờ",
  believes_false: "Tin sai",
};

const _SF_STATUS_CLASS = {
  knows: "k",
  suspects: "s",
  believes_false: "f",
};

const _SF_HOW_OPTIONS = [
  { value: "", label: "(Không ghi)" },
  { value: "witnessed", label: "Tận mắt" },
  { value: "told", label: "Được kể" },
  { value: "inferred", label: "Tự suy ra" },
  { value: "lied_to", label: "Bị lừa" },
];

const _SF_HOW_LABELS = {
  witnessed: "Tận mắt",
  told: "Được kể",
  inferred: "Tự suy ra",
  lied_to: "Bị lừa",
};

let _sfLoadGen = 0;
let _sfExpandedIds = new Set();
let _sfRestExpanded = false;
let _sfActiveDirtyCheck = null;

if (typeof _uiRegisterBookChangeCleanup === "function") {
  _uiRegisterBookChangeCleanup(() => {
    _sfExpandedIds = new Set();
    _sfRestExpanded = false;
    _sfActiveDirtyCheck = null;
  });
}

function _sfMsg(key, params = null, fallback = "") {
  if (typeof _uiGetMessage === "function") {
    const m = _uiGetMessage(key, params);
    if (m && m.title) return m;
  }
  return { title: fallback || key, body: "", button: "" };
}

function _sfIcon(symbolId, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") return _uiCreateIcon(symbolId, cls);
  const s = document.createElement("span");
  s.className = cls;
  s.setAttribute("aria-hidden", "true");
  return s;
}

function _sfInfoBtn(key, fallback) {
  if (typeof _uiCreateInfoButton === "function") return _uiCreateInfoButton(key, fallback);
  const b = document.createElement("button");
  b.type = "button";
  b.className = "i-btn";
  b.setAttribute("data-info", key);
  b.textContent = "i";
  return b;
}

function _sfFormatShortDate(isoStr) {
  if (typeof _worldFormatShortDateVi === "function") return _worldFormatShortDateVi(isoStr);
  if (!isoStr || typeof isoStr !== "string") return "";
  const m = isoStr.match(/^\d{4}-(\d{2})-(\d{2})/);
  return m ? `${Number(m[2])}/${Number(m[1])}` : "";
}

function _sfFieldError(slot, msg) {
  slot.replaceChildren();
  if (!msg) return;
  const err = document.createElement("div");
  err.className = "f-error";
  err.setAttribute("role", "alert");
  err.appendChild(_sfIcon("i-warn", "ic ic-sm"));
  err.appendChild(document.createTextNode([msg.title, msg.body].filter(Boolean).join(" ")));
  slot.appendChild(err);
}

function _sfShowDialogApiError(slot, err, field, onRetry) {
  slot.replaceChildren();
  if (typeof _uiShowInlineError === "function") {
    _uiShowInlineError(slot, err, "save_failed", { field }, { onAction: onRetry });
    return;
  }
  const text = (err && (err.detail || err.message)) || _sfMsg("save_failed", { field }).title;
  _sfFieldError(slot, { title: text, body: "" });
}

/** Ai biết, ai ngờ, ai tin sai: mỗi mức một cụm, quá 5 người thì gộp phần thừa bằng số. */
function _sfSummarizeWho(fact) {
  const rows = Array.isArray(fact.knowledge) ? fact.knowledge : [];
  if (rows.length === 0) return [_sfMsg("ab_none_know").title];
  const parts = [];
  for (const { value, label } of _SF_STATUS_OPTIONS) {
    const names = rows.filter((k) => k.status === value).map((k) => k.character_name || "");
    if (names.length === 0) continue;
    const part = document.createElement("span");
    part.className = `kn ${_SF_STATUS_CLASS[value]}`;
    const rest = names.length > 5 ? ` và ${names.length - 5} người nữa` : "";
    const text = document.createElement("span");
    text.textContent = `${names.slice(0, 5).join(", ")}${rest} ${label.toLowerCase()}`;
    part.appendChild(text);
    if (parts.length > 0) parts.push(document.createTextNode(" "));
    parts.push(part);
  }
  return parts;
}

function _sfReaderText(fact) {
  if (fact.reader_knows_from_chapter_number !== null && fact.reader_knows_from_chapter_number !== undefined) {
    return _sfMsg("ab_reader_from", { c: fact.reader_knows_from_chapter_number }).title;
  }
  return _sfMsg("ab_reader_none").title;
}

function _sfOpenFactDialog({ bookId, existing, lookupMaps, trigger, onSaved, isStale }) {
  const isEdit = Boolean(existing);
  const origContentDisplay = isEdit ? cleanPlotDisplayText(existing.content || "", lookupMaps) : "";
  const draft = {
    label: isEdit ? existing.label || "" : "",
    content: origContentDisplay,
    is_secret: isEdit ? existing.is_secret === 1 : true,
    author_only: isEdit ? existing.author_only === 1 : false,
    common_knowledge: isEdit ? existing.common_knowledge === 1 : false,
    parallel_reader_reveal: isEdit ? existing.parallel_reader_reveal === 1 : false,
  };
  const initialSnapshot = JSON.stringify(draft);
  let dialogOpen = true;
  let isSaving = false;
  const dirtyEntry = {
    isDirty: () => dialogOpen && JSON.stringify(draft) !== initialSnapshot,
    label: isEdit ? "sự thật" : "sự thật mới",
  };
  _sfActiveDirtyCheck = dirtyEntry;
  const clearDirty = () => {
    if (_sfActiveDirtyCheck === dirtyEntry) _sfActiveDirtyCheck = null;
  };

  const body = document.createElement("div");
  body.className = "bn-dlg-stack";

  const labelErr = document.createElement("div");
  const labelField = _uiRenderField({
    id: "ab-dlg-label",
    label: "Tên gọi",
    infoKey: "ab_label",
    value: draft.label,
    cap: 200,
    onInput: (v) => { draft.label = v; labelErr.replaceChildren(); },
  });
  labelField.wrap.appendChild(labelErr);
  body.appendChild(labelField.wrap);

  const contentErr = document.createElement("div");
  const contentField = _uiRenderField({
    id: "ab-dlg-content",
    label: "Nội dung thật",
    infoKey: "ab_truth",
    multiline: true,
    value: draft.content,
    cap: 4000,
    onInput: (v) => { draft.content = v; contentErr.replaceChildren(); },
  });
  contentField.wrap.appendChild(contentErr);
  body.appendChild(contentField.wrap);

  const flags = document.createElement("div");
  flags.className = "flags";
  for (const [key, label, infoKey] of [
    ["is_secret", "Bí mật", "ab_secret"],
    ["author_only", "Chỉ tác giả thấy", "ab_author_only"],
    ["common_knowledge", "Ai cũng biết", "ab_common"],
    ["parallel_reader_reveal", "Cho người đọc biết trước", "ab_reader_first"],
  ]) {
    const pair = document.createElement("span");
    pair.className = "flag-pair";
    pair.appendChild(_uiRenderSwitch({
      label,
      checked: draft[key],
      onChange: (checked) => { draft[key] = checked; },
    }));
    pair.appendChild(_sfInfoBtn(infoKey, label));
    flags.appendChild(pair);
  }
  body.appendChild(flags);

  if (isEdit) {
    const readerP = document.createElement("p");
    readerP.className = "small";
    readerP.textContent = `${_sfReaderText(existing)}; app tự ghi khi người đọc được biết qua một việc trên trang.`;
    body.appendChild(readerP);
  }

  const generalErr = document.createElement("div");
  generalErr.className = "bn-dlg-err";
  body.appendChild(generalErr);

  const requestClose = async () => {
    if (isSaving) return;
    if (JSON.stringify(draft) !== initialSnapshot) {
      const leave = await _worldConfirmDiscardUnsaved(isEdit ? "sự thật" : "sự thật mới");
      if (!leave) return;
    }
    dialogOpen = false;
    clearDirty();
    _uiCloseDialog(true, false);
  };

  let saveBtnRef = null;
  let cancelBtnRef = null;
  const doSave = _plotAction(isEdit ? `sf-save-${existing.id}` : "sf-create", async () => {
    generalErr.replaceChildren();
    labelErr.replaceChildren();
    contentErr.replaceChildren();

    const lblTrim = draft.label.trim();
    const contentTrim = draft.content.trim();
    let firstBad = null;
    if (!lblTrim || Array.from(lblTrim).length > 200) {
      _sfFieldError(labelErr, _sfMsg("ab_label_empty"));
      firstBad = firstBad || labelField.input;
    }
    if (!contentTrim || Array.from(contentTrim).length > 4000) {
      _sfFieldError(contentErr, _sfMsg("ab_content_empty"));
      firstBad = firstBad || contentField.input;
    }
    if (firstBad) {
      firstBad.focus();
      return;
    }

    const payload = {
      label: lblTrim,
      is_secret: draft.is_secret ? 1 : 0,
      author_only: draft.author_only ? 1 : 0,
      common_knowledge: draft.common_knowledge ? 1 : 0,
      parallel_reader_reveal: draft.parallel_reader_reveal ? 1 : 0,
    };
    if (!isEdit || contentTrim !== origContentDisplay) {
      payload.content = contentTrim;
    }

    const ticket = _plotSaveTicket(draft);
    isSaving = true;
    const origTxt = saveBtnRef ? saveBtnRef.textContent : "Lưu sự thật";
    const unlock = _plotLockDialog(body, [cancelBtnRef, saveBtnRef]);
    if (saveBtnRef && !isEdit) saveBtnRef.textContent = _sfMsg("add_creating", null, "Đang tạo…").title;
    try {
      const saved = isEdit
        ? await callApi(`/api/story_facts/${existing.id}`, { method: "PUT", body: payload, silentError: true })
        : await callApi(`/api/books/${bookId}/story_facts`, { method: "POST", body: payload, silentError: true });
      if (isEdit) {
        showToast(_sfMsg("ab_saved").title);
      } else {
        showToast(_sfMsg("ab_added", { title: lblTrim }).title);
      }
      if (!isStale() && dialogOpen && ticket(draft)) {
        dialogOpen = false;
        clearDirty();
        _uiCloseDialog(true, false);
      }
      await onSaved(saved, payload);
    } catch (err) {
      if (!isStale() && dialogOpen) {
        if (err && err.code === "ab_label_empty") _sfFieldError(labelErr, _sfMsg("ab_label_empty"));
        else if (err && err.code === "ab_content_empty") _sfFieldError(contentErr, _sfMsg("ab_content_empty"));
        else _sfShowDialogApiError(generalErr, err, "sự thật", () => doSave());
      }
    } finally {
      isSaving = false;
      if (saveBtnRef) saveBtnRef.textContent = origTxt;
      unlock();
    }
  });

  const dlg = _uiOpenDialog({
    title: isEdit ? `Sửa sự thật: ${existing.label}` : "Thêm sự thật",
    infoKey: "ab_page",
    infoName: "Ai biết gì",
    wide: true,
    bodyNode: body,
    trigger,
    initialFocus: labelField.input,
    onRequestClose: requestClose,
    onCancel: () => { dialogOpen = false; clearDirty(); },
    actions: [
      { label: "Thôi", onClick: requestClose },
      { label: "Lưu sự thật", primary: true, onClick: doSave },
    ],
  });
  if (dlg && dlg.footerButtons) {
    cancelBtnRef = dlg.footerButtons[0];
    saveBtnRef = dlg.footerButtons[1];
  }
  setTimeout(() => {
    body.querySelectorAll(".autogrow").forEach((ta) => {
      if (typeof _uiAutoGrowTextarea === "function") _uiAutoGrowTextarea(ta);
    });
  }, 0);
}

function _sfOpenKnowledgeDialog({ fact, existingRow, availableChars, lookupMaps, trigger, onSaved, isStale }) {
  const isEdit = Boolean(existingRow);
  const origBeliefRaw = isEdit ? String(existingRow.belief_text || "") : "";
  const origBeliefDisplay = isEdit ? cleanPlotDisplayText(origBeliefRaw, lookupMaps) : "";
  const draft = {
    character_id: isEdit ? String(existingRow.character_id) : (availableChars[0] ? String(availableChars[0].id) : ""),
    status: isEdit ? existingRow.status || "knows" : "knows",
    how: isEdit && existingRow.how ? existingRow.how : "",
    since_day: isEdit && existingRow.since_day !== null && existingRow.since_day !== undefined ? String(existingRow.since_day) : "",
    belief_text: origBeliefDisplay,
  };
  const initialSnapshot = JSON.stringify(draft);
  let dialogOpen = true;
  let isSaving = false;
  const dirtyEntry = {
    isDirty: () => dialogOpen && JSON.stringify(draft) !== initialSnapshot,
    label: "điều nhân vật biết",
  };
  _sfActiveDirtyCheck = dirtyEntry;
  const clearDirty = () => {
    if (_sfActiveDirtyCheck === dirtyEntry) _sfActiveDirtyCheck = null;
  };

  const body = document.createElement("div");
  body.className = "bn-dlg-stack";

  const makeLabel = (text, infoKey, htmlForId = null) => {
    const lbl = document.createElement(htmlForId ? "label" : "span");
    lbl.className = "f-label";
    if (htmlForId) lbl.setAttribute("for", htmlForId);
    lbl.appendChild(document.createTextNode(text));
    if (infoKey) lbl.appendChild(_sfInfoBtn(infoKey, text));
    return lbl;
  };

  let whoSel = null;
  if (!isEdit) {
    const whoWrap = document.createElement("div");
    whoWrap.className = "field";
    whoWrap.appendChild(makeLabel("Người", "kn_who", "kn-dlg-who"));
    whoSel = document.createElement("select");
    whoSel.id = "kn-dlg-who";
    whoSel.className = "input select";
    for (const ch of availableChars) {
      const opt = document.createElement("option");
      opt.value = String(ch.id);
      opt.textContent = ch.name;
      if (String(ch.id) === draft.character_id) opt.selected = true;
      whoSel.appendChild(opt);
    }
    whoSel.addEventListener("change", () => { draft.character_id = whoSel.value; });
    whoWrap.appendChild(whoSel);
    body.appendChild(whoWrap);
  }

  const beliefErr = document.createElement("div");
  body.appendChild(_uiRenderSegmented({
    label: "Biết tới đâu",
    infoKey: "kn_level",
    options: _SF_STATUS_OPTIONS,
    value: draft.status,
    onChange: (v) => {
      draft.status = v;
      beliefErr.replaceChildren();
    },
  }));

  const row = document.createElement("div");
  row.className = "form-grid";
  const howWrap = document.createElement("div");
  howWrap.className = "field";
  howWrap.appendChild(makeLabel("Cách biết", "kn_how", "kn-dlg-how"));
  const howSel = document.createElement("select");
  howSel.id = "kn-dlg-how";
  howSel.className = "input select";
  for (const o of _SF_HOW_OPTIONS) {
    const opt = document.createElement("option");
    opt.value = o.value;
    opt.textContent = o.label;
    if (o.value === draft.how) opt.selected = true;
    howSel.appendChild(opt);
  }
  howSel.addEventListener("change", () => { draft.how = howSel.value; });
  howWrap.appendChild(howSel);
  row.appendChild(howWrap);

  const dayErr = document.createElement("div");
  const dayField = _uiRenderField({
    id: "kn-dlg-day",
    label: "Từ ngày truyện",
    infoKey: "ab_day",
    value: draft.since_day,
    placeholder: "Để trống nếu không ghi",
    onInput: (v) => { draft.since_day = v; dayErr.replaceChildren(); },
  });
  dayField.wrap.appendChild(dayErr);
  row.appendChild(dayField.wrap);
  body.appendChild(row);

  const beliefField = _uiRenderField({
    id: "kn-dlg-belief",
    label: "Điều người đó tin",
    infoKey: "kn_belief",
    multiline: true,
    value: draft.belief_text,
    cap: 1000,
    onInput: (v) => { draft.belief_text = v; beliefErr.replaceChildren(); },
  });
  beliefField.wrap.appendChild(beliefErr);
  body.appendChild(beliefField.wrap);

  const generalErr = document.createElement("div");
  generalErr.className = "bn-dlg-err";
  body.appendChild(generalErr);

  const requestClose = async () => {
    if (isSaving) return;
    if (JSON.stringify(draft) !== initialSnapshot) {
      const leave = await _worldConfirmDiscardUnsaved("điều nhân vật biết");
      if (!leave) return;
    }
    dialogOpen = false;
    clearDirty();
    _uiCloseDialog(true, false);
  };

  let saveBtnRef = null;
  let cancelBtnRef = null;
  let resetBtnRef = null;

  const getCharName = () => {
    if (isEdit) return existingRow.character_name || "";
    const ch = availableChars.find((c) => String(c.id) === String(draft.character_id));
    return ch ? ch.name : "";
  };

  const doSave = _plotAction(`kn-save-${fact.id}`, async () => {
    generalErr.replaceChildren();
    dayErr.replaceChildren();
    beliefErr.replaceChildren();

    const rawDay = draft.since_day.trim();
    let parsedDay = null;
    if (rawDay !== "") {
      if (!/^-?\d+$/.test(rawDay)) {
        _sfFieldError(dayErr, _sfMsg("kn_day_invalid"));
        dayField.input.focus();
        return;
      }
      parsedDay = parseInt(rawDay, 10);
    }

    const beliefTrim = draft.belief_text.trim();
    if (Array.from(beliefTrim).length > 1000) {
      _sfFieldError(beliefErr, _sfMsg("kn_belief_long"));
      beliefField.input.focus();
      return;
    }
    const effectiveBelief = isEdit && beliefTrim === origBeliefDisplay ? origBeliefRaw : beliefTrim;
    if (draft.status === "believes_false" && !effectiveBelief.trim()) {
      _sfFieldError(beliefErr, _sfMsg("kn_belief_need"));
      beliefField.input.focus();
      return;
    }

    // Không gửi via, source_story_event_id, told_by_character_id để máy chủ giữ hoặc xóa theo how.
    const payload = {
      status: draft.status,
      how: draft.how || null,
      since_day: parsedDay,
      belief_text: effectiveBelief,
    };

    const targetCharId = Number(draft.character_id);
    const charName = getCharName();
    const ticket = _plotSaveTicket(draft);
    isSaving = true;
    const unlock = _plotLockDialog(body, [resetBtnRef, cancelBtnRef, saveBtnRef]);
    try {
      const saved = await callApi(`/api/story_facts/${fact.id}/knowledge/${targetCharId}`, {
        method: "PUT",
        body: payload,
        silentError: true,
      });
      showToast(_sfMsg("kn_saved", { name: charName }).title);
      if (!isStale() && dialogOpen && ticket(draft)) {
        dialogOpen = false;
        clearDirty();
        _uiCloseDialog(true, false);
      }
      await onSaved(targetCharId, {
        ...existingRow, ...payload, source: "author", ...saved, character_id: targetCharId, character_name: charName,
      });
    } catch (err) {
      if (!isStale() && dialogOpen) {
        if (err && err.code === "kn_belief_need") _sfFieldError(beliefErr, _sfMsg("kn_belief_need"));
        else if (err && err.code === "kn_belief_long") _sfFieldError(beliefErr, _sfMsg("kn_belief_long"));
        else if (err && err.code === "kn_day_invalid") _sfFieldError(dayErr, _sfMsg("kn_day_invalid"));
        else _sfShowDialogApiError(generalErr, err, "mức biết", () => doSave());
      }
    } finally {
      isSaving = false;
      unlock();
    }
  });

  const doReset = _plotAction(`kn-reset-${fact.id}-${isEdit ? existingRow.character_id : 0}`, async () => {
    if (!isEdit) return;
    const oldSnapshot = {
      status: existingRow.status,
      belief_text: existingRow.belief_text || "",
      how: existingRow.how ?? null,
      since_day: existingRow.since_day ?? null,
      via: existingRow.via ?? null,
      source_story_event_id: existingRow.source_story_event_id ?? null,
      told_by_character_id: existingRow.told_by_character_id ?? null,
    };
    const charName = existingRow.character_name || "";
    const ticket = _plotSaveTicket(draft);
    isSaving = true;
    const unlock = _plotLockDialog(body, [resetBtnRef, cancelBtnRef, saveBtnRef]);
    try {
      await callApi(`/api/story_facts/${fact.id}/knowledge/${existingRow.character_id}`, {
        method: "DELETE",
        silentError: true,
      });
      showToast(_sfMsg("kn_reset_done", { name: charName }).title, {
        actionLabel: "Hoàn tác",
        onAction: _plotAction(`kn-undo-${fact.id}-${existingRow.character_id}`, async () => {
          await callApi(`/api/story_facts/${fact.id}/knowledge/${existingRow.character_id}`, {
            method: "PUT",
            body: oldSnapshot,
          });
          showToast(_sfMsg("kn_saved", { name: charName }).title);
          await onSaved(Number(existingRow.character_id), existingRow);
        }),
      });
      if (!isStale() && dialogOpen && ticket(draft)) {
        dialogOpen = false;
        clearDirty();
        _uiCloseDialog(true, false);
      }
      await onSaved(Number(existingRow.character_id), null);
    } catch (err) {
      if (!isStale() && dialogOpen) _sfShowDialogApiError(generalErr, err, "mức biết", () => doReset());
    } finally {
      isSaving = false;
      unlock();
    }
  });

  const actions = [];
  if (isEdit) {
    actions.push({ label: "Đặt về Chưa biết", quiet: true, onClick: doReset });
    actions.push({ spacer: true });
  }
  actions.push({ label: "Thôi", onClick: requestClose });
  actions.push({ label: "Lưu", primary: true, onClick: doSave });

  const dlg = _uiOpenDialog({
    title: isEdit ? `${existingRow.character_name} biết gì về "${fact.label}"` : `Thêm người biết "${fact.label}"`,
    infoKey: "ab_who",
    infoName: "Ai biết",
    bodyNode: body,
    trigger,
    initialFocus: whoSel || howSel,
    onRequestClose: requestClose,
    onCancel: () => { dialogOpen = false; clearDirty(); },
    actions,
  });
  if (dlg && dlg.footerButtons) {
    if (isEdit) {
      resetBtnRef = dlg.footerButtons[0];
      cancelBtnRef = dlg.footerButtons[1];
      saveBtnRef = dlg.footerButtons[2];
    } else {
      cancelBtnRef = dlg.footerButtons[0];
      saveBtnRef = dlg.footerButtons[1];
    }
  }
  setTimeout(() => {
    body.querySelectorAll(".autogrow").forEach((ta) => {
      if (typeof _uiAutoGrowTextarea === "function") _uiAutoGrowTextarea(ta);
    });
  }, 0);
}

/**
 * Dựng màn Khu Cốt truyện › Ai biết gì (#/world/story_facts).
 */
async function renderStoryFactsSubsection(container, selectedBook, options = {}) {
  const extStale = typeof options.isStaleLoad === "function" ? options.isStaleLoad : () => false;
  const onJumpToForeshadow = typeof options.onJumpToForeshadow === "function" ? options.onJumpToForeshadow : null;
  const initialExpandedFactId = options.initialExpandedFactId ? Number(options.initialExpandedFactId) : null;
  const myGen = ++_sfLoadGen;
  const isStale = () => myGen !== _sfLoadGen || extStale();

  let factsList = [];
  let charactersList = [];
  let foreshadowsList = [];

  const fetchAll = async () => {
    const [sfRes, chRes, fsRes] = await Promise.all([
      callApi(`/api/books/${selectedBook.id}/story_facts?include_deleted=true`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/characters?include_deleted=true`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/foreshadows`, { silentError: true }),
    ]);
    return () => {
      factsList = Array.isArray(sfRes) ? sfRes : [];
      charactersList = Array.isArray(chRes) ? chRes : [];
      foreshadowsList = Array.isArray(fsRes) ? fsRes : [];
    };
  };

  const loader = _plotLoader("story_facts", selectedBook.id, isStale, fetchAll, () => renderContents());
  const reloadAll = loader.reload;
  await loader.start();
  if (isStale()) return;

  let showId = initialExpandedFactId;

  const headAddBtn = document.createElement("button");
  headAddBtn.type = "button";
  headAddBtn.className = "btn";
  headAddBtn.id = "ab-add-btn";
  headAddBtn.appendChild(_sfIcon("i-plus", "ic ic-sm"));
  headAddBtn.appendChild(document.createTextNode("Thêm sự thật"));

  const { screen, nextSlot, pad } = _buildWorldAreaShell({
    book: selectedBook,
    area: "plot",
    activeTab: "story_facts",
    headActions: [headAddBtn],
    narrow: false,
  });

  const getLookupMaps = () => ({
    charById: new Map(charactersList.map((c) => [Number(c.id), c])),
    factById: new Map(factsList.map((f) => [Number(f.id), f])),
    debtById: new Map(foreshadowsList.map((f) => [Number(f.id), f])),
  });

  // Con trỏ cho lần vẽ tới: lấy chỗ đầu tiên còn trên màn. Đang mở hộp thoại thì không giành.
  let focusNext = [];
  const focusOn = (...ids) => {
    focusNext = ids;
  };
  const applyFocus = () => {
    const ids = focusNext;
    focusNext = [];
    if (document.getElementById("ui-dialog")?.hidden === false) return;
    ids.map((id) => id && document.getElementById(id)).find(Boolean)?.focus();
  };

  // Ghi xong thì đổi ngay bản đang giữ, để lần tải lại có hỏng cũng không mời làm lại việc ấy.
  const patchFact = (id, over) => {
    factsList = factsList.map((f) => (Number(f.id) === id ? { ...f, ...over } : f));
  };
  const patchKnowledge = (factId, charId, entry) => {
    const fact = factsList.find((f) => Number(f.id) === factId);
    const rows = (fact?.knowledge || []).filter((k) => Number(k.character_id) !== charId);
    if (entry) rows.push(entry);
    rows.sort((a, b) => a.character_id - b.character_id);
    patchFact(factId, { knowledge: rows });
  };
  const isRestFact = (f) => f.common_knowledge === 1 || f.author_only === 1;

  /** Mở sự thật được dẫn tới ở bất cứ nhóm nào, cuộn tới và đặt con trỏ vào đó. */
  const revealShown = () => {
    if (showId === null || !document.contains(pad)) return;
    const row = pad.querySelector(`#ab-${showId}`);
    if (!row) return;
    showId = null;
    row.querySelector("button")?.focus({ preventScroll: true });
    // Khung chờ của màn cũ được gỡ sau lượt vẽ này, nên đợi rồi mới cuộn cho đúng chỗ
    setTimeout(() => row.scrollIntoView({ block: "start" }), 0);
  };

  const openFactEditor = (existing, trigger) => {
    _sfOpenFactDialog({
      bookId: selectedBook.id,
      existing,
      lookupMaps: getLookupMaps(),
      trigger,
      onSaved: async (saved, payload) => {
        const id = Number(existing ? existing.id : saved?.id);
        if (existing) patchFact(id, payload);
        else if (id) {
          factsList = [...factsList, { deleted: 0, knowledge: [], ...payload, ...saved }];
          _sfExpandedIds = new Set([id]);
        }
        if (isRestFact(payload)) _sfRestExpanded = true;
        focusOn(id && `ab-${id}-h`, "ab-add-btn");
        await reloadAll();
      },
      isStale,
    });
  };
  headAddBtn.addEventListener("click", () => openFactEditor(null, headAddBtn));

  const openKnowledgeEditor = (fact, existingRow, availableChars, trigger) => {
    const fid = Number(fact.id);
    _sfOpenKnowledgeDialog({
      fact,
      existingRow,
      availableChars,
      lookupMaps: getLookupMaps(),
      trigger,
      onSaved: async (charId, entry) => {
        patchKnowledge(fid, charId, entry);
        focusOn(entry && `ab-who-${fid}-${charId}`, `ab-add-who-${fid}`, `ab-${fid}-h`);
        await reloadAll();
      },
      isStale,
    });
  };

  const renderContents = () => {
    const restoreFocus = _plotRememberFocus(pad);
    pad.replaceChildren();
    headAddBtn.hidden = loader.showError(pad, "sự thật");
    if (headAddBtn.hidden) {
      nextSlot.replaceChildren();
      return;
    }

    const shown = factsList.find((f) => Number(f.id) === showId);
    if (shown) {
      _sfExpandedIds = new Set([showId]);
      if (shown.deleted === 1 || isRestFact(shown)) _sfRestExpanded = true;
    }

    const lookupMaps = getLookupMaps();
    const activeChars = charactersList.filter((c) => c.deleted === 0);
    const activeFacts = factsList.filter((f) => f.deleted === 0);
    const trashedFacts = factsList.filter((f) => f.deleted === 1);

    const fsByFactId = new Map();
    for (const fs of foreshadowsList) {
      if (fs.deleted === 0 && fs.story_fact_id) {
        const fid = Number(fs.story_fact_id);
        if (!fsByFactId.has(fid)) fsByFactId.set(fid, []);
        fsByFactId.get(fid).push(fs);
      }
    }

    const isHiddenOrMisbelief = (f) => {
      if (isRestFact(f)) return false;
      const kRows = Array.isArray(f.knowledge) ? f.knowledge : [];
      return f.is_secret === 1 || kRows.some((k) => k.status === "believes_false");
    };

    const hiddenFacts = activeFacts.filter(isHiddenOrMisbelief);
    const watchFacts = activeFacts.filter((f) => !isRestFact(f) && !isHiddenOrMisbelief(f));
    const restActiveFacts = activeFacts.filter(isRestFact);

    // Đếm cho dòng Việc tiếp theo
    const hiddenCount = activeFacts.filter((f) => f.is_secret === 1 && !isRestFact(f)).length;
    const falsePersonNames = new Map();
    for (const f of activeFacts) {
      for (const k of f.knowledge || []) {
        if (k.status === "believes_false") {
          falsePersonNames.set(Number(k.character_id), k.character_name || "");
        }
      }
    }
    const detailParts = [];
    if (hiddenCount > 0) detailParts.push(_sfMsg("kn_hidden_count", { h: hiddenCount }).title);
    if (falsePersonNames.size === 1) {
      const [onlyName] = falsePersonNames.values();
      detailParts.push(_sfMsg("kn_false_one", { name: onlyName }).title);
    } else if (falsePersonNames.size > 1) {
      detailParts.push(_sfMsg("kn_false_many", { k: falsePersonNames.size }).title);
    }

    nextSlot.replaceChildren();
    if (typeof _uiRenderNextBar === "function") {
      nextSlot.appendChild(_uiRenderNextBar({
        screenKey: "knowledge",
        state: {
          empty: activeFacts.length === 0,
        },
        params: { detail: detailParts.join(" ") },
        onAction: (chosen) => {
          if (chosen && chosen.id === "empty") headAddBtn.click();
        },
      }));
    }

    if (activeFacts.length === 0 && trashedFacts.length === 0) {
      const m = _sfMsg("ab_empty");
      pad.appendChild(_uiRenderEmpty({
        picture: "lantern",
        title: m.title,
        body: m.body,
        buttonLabel: m.button,
        onButton: () => headAddBtn.click(),
      }));
      restoreFocus();
      applyFocus();
      return;
    }

    const undelete = async (fact) => {
      const fid = Number(fact.id);
      await callApi(`/api/story_facts/${fid}/undelete`, { method: "POST" });
      patchFact(fid, { deleted: 0 });
      showToast(_sfMsg("ab_restored", { title: fact.label }).title);
    };

    const setCommon = async (fid, value) => {
      const body = { common_knowledge: value };
      await callApi(`/api/story_facts/${fid}`, { method: "PUT", body });
      patchFact(fid, body);
    };

    const makeButton = (id, label, icon) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = id;
      btn.className = "btn btn-sm";
      if (icon) btn.appendChild(_sfIcon(icon, "ic ic-sm"));
      btn.appendChild(document.createTextNode(label));
      return btn;
    };

    const buildDetails = (fact) => {
      const fid = Number(fact.id);
      const dl = document.createElement("dl");
      dl.className = "kv";
      const addKv = (lblText, infoKey, valueNode) => {
        const dt = document.createElement("dt");
        dt.appendChild(document.createTextNode(lblText));
        if (infoKey) {
          dt.appendChild(document.createTextNode(" "));
          dt.appendChild(_sfInfoBtn(infoKey, lblText));
        }
        const dd = document.createElement("dd");
        if (typeof valueNode === "string") dd.textContent = valueNode;
        else dd.appendChild(valueNode);
        dl.appendChild(dt);
        dl.appendChild(dd);
      };

      addKv("Nội dung thật", "ab_truth", cleanPlotDisplayText(fact.content || "", lookupMaps));
      addKv("Người đọc", "ab_reader", _sfReaderText(fact));

      const linkedDebts = fsByFactId.get(fid) || [];
      if (linkedDebts.length > 0) {
        const linksSpan = document.createElement("span");
        linkedDebts.forEach((d, idx) => {
          if (idx > 0) linksSpan.appendChild(document.createTextNode(" · "));
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "link";
          btn.textContent = cleanPlotDisplayText(d.label || d.content || "Mục mạch ngầm", lookupMaps);
          btn.addEventListener("click", () => {
            if (onJumpToForeshadow) onJumpToForeshadow(Number(d.id));
          });
          linksSpan.appendChild(btn);
        });
        addKv("Mạch ngầm nối", null, linksSpan);
      }
      return dl;
    };

    const buildWhoList = (fact) => {
      const fid = Number(fact.id);
      const kRows = fact.knowledge || [];
      const box = document.createElement("div");
      box.appendChild(_plotHeading("Ai biết", "ab_who"));

      for (const k of kRows) {
        const line = document.createElement("div");
        line.className = "ab-who";
        const level = document.createElement("span");
        level.className = `kn ${_SF_STATUS_CLASS[k.status] || "k"}`;
        level.textContent = _SF_STATUS_LABELS[k.status] || "";
        line.appendChild(level);

        const main = document.createElement("div");
        const nameB = document.createElement("b");
        nameB.textContent = k.character_name || "";
        main.appendChild(nameB);
        const meta = [
          (_SF_HOW_LABELS[k.how] || "").toLowerCase(),
          k.since_day !== null && k.since_day !== undefined ? `từ ngày ${k.since_day}` : "",
        ].filter(Boolean).join(", ");
        if (meta) {
          const small = document.createElement("small");
          small.textContent = meta;
          main.appendChild(small);
        }
        if (k.source === "ai") {
          main.appendChild(_uiCreateMachineMark(
            k.ai_chapter_number
              ? _sfMsg("char_by_ai_tag", { n: k.ai_chapter_number }).title
              : _sfMsg("mn_touch_src_ai").title
          ));
        }
        const belief = document.createElement("p");
        const beliefText = cleanPlotDisplayText(k.belief_text || "", lookupMaps);
        belief.textContent = beliefText || "Như sự thật";
        if (!beliefText) belief.className = "muted";
        main.appendChild(belief);
        line.appendChild(main);

        const editBtn = makeButton(`ab-who-${fid}-${k.character_id}`, "Sửa");
        editBtn.setAttribute("aria-label", `Sửa điều ${k.character_name || ""} biết`);
        editBtn.addEventListener("click", () => openKnowledgeEditor(fact, k, [], editBtn));
        line.appendChild(editBtn);
        box.appendChild(line);
      }

      const hint = document.createElement("p");
      hint.className = "pl-note";
      hint.textContent = [
        kRows.length === 0 ? `${_sfMsg("ab_none_know").title}.` : "",
        "Người không có trong bảng là chưa biết.",
      ].filter(Boolean).join(" ");
      box.appendChild(hint);
      return box;
    };

    const buildActions = (fact) => {
      const fid = Number(fact.id);
      const acts = document.createElement("div");
      acts.className = "acts";

      const knownCharIds = new Set((fact.knowledge || []).map((k) => Number(k.character_id)));
      const availableChars = activeChars.filter((c) => !knownCharIds.has(Number(c.id)));
      const addWhoBtn = makeButton(`ab-add-who-${fid}`, "Thêm người", "i-plus");
      if (availableChars.length === 0) {
        const lockWrap = document.createElement("span");
        lockWrap.className = "locked";
        const why = document.createElement("span");
        why.className = "locked-why";
        _uiBindLockedButton(addWhoBtn, why, _sfMsg("kn_all_set").title);
        lockWrap.appendChild(addWhoBtn);
        lockWrap.appendChild(why);
        acts.appendChild(lockWrap);
      } else {
        addWhoBtn.addEventListener("click", () => openKnowledgeEditor(fact, null, availableChars, addWhoBtn));
        acts.appendChild(addWhoBtn);
      }

      const editFactBtn = makeButton(`ab-edit-${fid}`, "Sửa sự thật", "i-pen");
      editFactBtn.addEventListener("click", () => openFactEditor(fact, editFactBtn));
      acts.appendChild(editFactBtn);

      const moreBtn = document.createElement("button");
      moreBtn.type = "button";
      moreBtn.id = `ab-more-${fid}`;
      moreBtn.className = "btn btn-icon btn-sm";
      moreBtn.setAttribute("aria-label", "Việc khác với sự thật này");
      moreBtn.setAttribute("aria-haspopup", "menu");
      moreBtn.setAttribute("aria-expanded", "false");
      moreBtn.appendChild(_sfIcon("i-more", "ic ic-sm"));
      moreBtn.addEventListener("click", () => {
        const menuItems = [];
        if (fact.common_knowledge !== 1) {
          menuItems.push({
            label: "Đánh dấu ai cũng biết",
            icon: "i-users",
            onClick: _plotAction(`sf-common-${fid}`, async () => {
              await setCommon(fid, 1);
              const m = _sfMsg("ab_common_done", { title: fact.label });
              showToast(m.title, {
                actionLabel: m.button || "Hoàn tác",
                onAction: _plotAction(`sf-uncommon-${fid}`, async () => {
                  await setCommon(fid, 0);
                  await reloadAll();
                }),
              });
              focusOn("ab-rest-h", "ab-add-btn");
              await reloadAll();
            }),
          });
        }
        menuItems.push({
          label: "Bỏ vào thùng rác",
          icon: "i-trash",
          danger: true,
          onClick: _plotAction(`sf-trash-${fid}`, async () => {
            await callApi(`/api/story_facts/${fid}`, { method: "DELETE" });
            patchFact(fid, { deleted: 1 });
            const m = _sfMsg("ab_trashed", { title: fact.label });
            showToast(m.title, {
              actionLabel: m.button || "Hoàn tác",
              onAction: _plotAction(`sf-restore-${fid}`, async () => {
                await undelete(fact);
                await reloadAll();
              }),
            });
            focusOn("ab-rest-h", "ab-add-btn");
            await reloadAll();
          }),
        });
        _uiOpenMenu(moreBtn, menuItems);
      });
      acts.appendChild(moreBtn);
      return acts;
    };

    const buildFactRow = (fact) => {
      const fid = Number(fact.id);
      const inRest = isRestFact(fact);
      const isOpen = _sfExpandedIds.has(fid);
      const tags = [];
      if (fact.is_secret === 1) {
        const tag = _plotTag("");
        tag.replaceChildren(_sfIcon("i-lock", "ic ic-sm"), "Bí mật");
        tags.push(tag);
      }
      if (inRest) tags.push(_plotTag(fact.author_only === 1 ? "Chỉ tác giả giữ" : "Ai cũng biết"));

      const body = document.createElement("div");
      const fillBody = () => {
        const cols = document.createElement("div");
        cols.className = "pl-cols";
        const left = document.createElement("div");
        left.appendChild(buildDetails(fact));
        cols.appendChild(left);
        cols.appendChild(buildWhoList(fact));
        body.replaceChildren(cols, buildActions(fact));
      };
      if (isOpen) fillBody();

      const row = _plotRow({
        id: `ab-${fid}`,
        title: fact.label,
        tags,
        body,
        open: isOpen,
        onToggle: (open) => {
          if (open) {
            _sfExpandedIds.add(fid);
            fillBody();
          } else {
            _sfExpandedIds.delete(fid);
          }
        },
      });
      row.classList.add("ab-row");
      const who = row.querySelector(".srow-x");
      // Điều ai cũng biết, chỉ tác giả giữ thì nhãn đã nói đủ, không ghi thêm "Chưa ai biết"
      if ((fact.knowledge || []).length > 0 || !inRest) who.replaceChildren(..._sfSummarizeWho(fact));
      const reader = document.createElement("span");
      reader.className = "ab-reader";
      reader.textContent = _sfReaderText(fact);
      row.querySelector(".srow-r").appendChild(reader);
      return row;
    };

    const buildTrashRow = (fact) => {
      const fid = Number(fact.id);
      const hr = document.createElement("div");
      hr.className = "hrow mn-rest-row";
      hr.id = `ab-${fid}`;
      const left = document.createElement("span");
      const b = document.createElement("b");
      b.textContent = fact.label;
      left.appendChild(b);
      const sm = document.createElement("small");
      const dateText = _sfFormatShortDate(fact.deleted_at);
      sm.textContent = dateText
        ? _sfMsg("mn_trash_date", { date: dateText }).title
        : _sfMsg("mn_trash_plain").title;
      left.appendChild(sm);

      const rActs = document.createElement("span");
      rActs.className = "ev-r";
      const resBtn = makeButton(`ab-restore-${fid}`, "Lấy lại");
      resBtn.addEventListener("click", _plotAction(`sf-restore-${fid}`, async () => {
        await undelete(fact);
        focusOn(`ab-${fid}-h`, "ab-rest-h", "ab-add-btn");
        await reloadAll();
      }));
      const purgeBtn = makeButton(`ab-purge-${fid}`, "Xóa hẳn", "i-trash");
      purgeBtn.classList.add("btn-danger");
      purgeBtn.addEventListener("click", _plotAction(`sf-purge-${fid}`, async () => {
        const m = _sfMsg("ab_purge_title", { title: fact.label });
        const ok = await _uiConfirm({
          title: m.title,
          body: m.body,
          confirmLabel: m.button || "Xóa hẳn",
          danger: true,
          dangerIcon: "i-trash",
          trigger: purgeBtn,
        });
        if (!ok) return;
        await callApi(`/api/story_facts/${fid}/purge`, { method: "POST" });
        factsList = factsList.filter((f) => Number(f.id) !== fid);
        focusOn("ab-rest-h", "ab-add-btn");
        await reloadAll();
      }));
      rActs.appendChild(resBtn);
      rActs.appendChild(purgeBtn);
      hr.appendChild(left);
      hr.appendChild(rActs);
      return hr;
    };

    const addGroup = (title, facts, infoKey) => {
      if (facts.length === 0) return;
      const heading = document.createElement("h3");
      heading.className = "pl-h";
      heading.textContent = title;
      if (infoKey) heading.appendChild(_sfInfoBtn(infoKey, "Ai biết gì"));
      pad.appendChild(heading);
      const list = document.createElement("div");
      list.className = "srows";
      for (const f of facts) list.appendChild(buildFactRow(f));
      pad.appendChild(list);
    };
    addGroup(`Đang giấu hoặc có người hiểu sai (${hiddenFacts.length})`, hiddenFacts, "ab_page");
    addGroup(_sfMsg("ab_group_watch", { k: watchFacts.length }).title, watchFacts);

    const restCount = restActiveFacts.length + trashedFacts.length;
    if (restCount > 0) {
      const restBody = document.createElement("div");
      for (const f of restActiveFacts) restBody.appendChild(buildFactRow(f));
      for (const f of trashedFacts) restBody.appendChild(buildTrashRow(f));
      const rest = document.createElement("div");
      rest.className = "srows pl-end";
      rest.appendChild(_plotRow({
        id: "ab-rest",
        title: _sfMsg("ab_group_done", { k: restCount }).title,
        body: restBody,
        open: _sfRestExpanded,
        onToggle: (open) => { _sfRestExpanded = open; },
      }));
      pad.appendChild(rest);
    }

    restoreFocus();
    applyFocus();
    revealShown();
  };

  _uiKeepOneOpen(pad, "ab-row");
  if (typeof _worldRegisterDirtyGuard === "function") {
    _worldRegisterDirtyGuard(
      () => Boolean(_sfActiveDirtyCheck && _sfActiveDirtyCheck.isDirty()),
      () => (_sfActiveDirtyCheck && _sfActiveDirtyCheck.label) || "sự thật"
    );
  }
  renderContents();
  if (isStale()) return;
  container.replaceChildren(screen);
  revealShown();
}
