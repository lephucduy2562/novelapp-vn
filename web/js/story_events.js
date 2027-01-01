/* ==========================================================================
   story_events.js — Màn Biên niên (#/world/story_events)
   ========================================================================== */

const STORY_EVENT_TIME_OF_DAY_OPTIONS = [
  { value: "morning", label: "buổi sáng" },
  { value: "noon", label: "buổi trưa" },
  { value: "afternoon", label: "buổi chiều" },
  { value: "evening", label: "buổi tối" },
  { value: "night", label: "ban đêm" },
];

const STORY_EVENT_DAY_CERTAINTY_OPTIONS = [
  { value: "exact", label: "Chắc chắn" },
  { value: "approximate", label: "Khoảng" },
  { value: "unknown", label: "Không rõ" },
];

const STORY_EVENT_IMPORTANCE_OPTIONS = [
  { value: "1", label: "Phụ" },
  { value: "2", label: "Bình thường" },
  { value: "3", label: "Quan trọng" },
];

const STORY_EVENT_KIND_LABELS = {
  action: "hành động",
  talk: "lời nói",
  decision: "quyết định",
  reveal: "lộ ra",
  change: "thay đổi",
  detail: "chi tiết",
  hard_fact: "chi tiết cứng",
};

const _BN_FILTER_OPTIONS = [
  { id: "all", label: "Tất cả" },
  { id: "hi", label: "Quan trọng" },
  { id: "pin", label: "Đã ghim" },
];

const _BN_WEEKDAYS = ["thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật"];

let _bnLoadGen = 0;
let _bnFilterMode = "all";
let _bnFilterChar = "";
let _bnFilterKind = "";
let _bnOpenGroups = new Map();
let _bnOpenEvents = new Set();
let _bnDaysExpanded = false;
let _bnDayActOpen = new Map();
let _bnTrashExpanded = false;
let _bnActiveDirtyCheck = null;

if (typeof _uiRegisterBookChangeCleanup === "function") {
  _uiRegisterBookChangeCleanup(() => {
    _bnFilterMode = "all";
    _bnFilterChar = "";
    _bnFilterKind = "";
    _bnOpenGroups = new Map();
    _bnOpenEvents = new Set();
    _bnDaysExpanded = false;
    _bnDayActOpen = new Map();
    _bnTrashExpanded = false;
    _bnActiveDirtyCheck = null;
  });
}

function _bnMsg(key, params = null, fallback = "") {
  if (typeof _uiGetMessage === "function") {
    const m = _uiGetMessage(key, params);
    if (m && m.title) return m;
  }
  return { title: fallback || key, body: "", button: "" };
}

function _bnIcon(symbolId, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") return _uiCreateIcon(symbolId, cls);
  const s = document.createElement("span");
  s.className = cls;
  s.setAttribute("aria-hidden", "true");
  return s;
}

function _bnInfoBtn(key, fallback) {
  if (typeof _uiCreateInfoButton === "function") return _uiCreateInfoButton(key, fallback);
  const b = document.createElement("button");
  b.type = "button";
  b.className = "i-btn";
  b.setAttribute("data-info", key);
  b.textContent = "i";
  return b;
}

function _bnFormatShortDate(isoStr) {
  if (typeof _worldFormatShortDateVi === "function") return _worldFormatShortDateVi(isoStr);
  if (!isoStr || typeof isoStr !== "string") return "";
  const m = isoStr.match(/^\d{4}-(\d{2})-(\d{2})/);
  return m ? `${Number(m[2])}/${Number(m[1])}` : "";
}

function _bnShortText(content, maxLen = 60) {
  const str = String(content || "").trim();
  const chars = Array.from(str);
  return chars.length <= maxLen ? str : `${chars.slice(0, maxLen).join("")}…`;
}

function _bnAreIntArraysEqual(a, b) {
  const arrA = Array.isArray(a) ? a : [];
  const arrB = Array.isArray(b) ? b : [];
  if (arrA.length !== arrB.length) return false;
  for (let i = 0; i < arrA.length; i += 1) {
    if (Number(arrA[i]) !== Number(arrB[i])) return false;
  }
  return true;
}

function _bnFormatCalendarDateFromProfile(storyDay, profile) {
  if (storyDay === null || storyDay === undefined || !profile || profile.calendar_kind !== "solar") return "";
  const rawStart = String(profile.calendar_start_date || "");
  const m = rawStart.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!m) return "";
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  d.setUTCDate(d.getUTCDate() + (Number(storyDay) - 1));
  const wd = _BN_WEEKDAYS[(d.getUTCDay() + 6) % 7];
  const day = d.getUTCDate();
  const mon = d.getUTCMonth() + 1;
  const yr = d.getUTCFullYear();
  if (profile.custom_year_start !== null && profile.custom_year_start !== undefined && profile.custom_year_template) {
    const customYr = Number(profile.custom_year_start) + (yr - Number(m[1]));
    if (customYr >= 1) {
      return `${wd}, ${day}/${mon}, ${String(profile.custom_year_template).replace(/\{n\}/g, String(customYr))}`;
    }
  }
  return `${wd}, ${day}/${mon}/${yr}`;
}

// Tuổi trăng lúc khoảng 21 giờ Việt Nam của một ngày YYYY-MM-DD: 0 là trăng non, 0,5 là trăng tròn.
function _bnMoonPhase(isoDate) {
  const [year, month, day] = isoDate.split("-").map(Number);
  const date = new Date(0);
  date.setUTCFullYear(year, month - 1, day); // Date.UTC tự hiểu năm 71 thành 1971
  const julianDay = date.getTime() / 864e5 + 2440588.08;
  return ((((julianDay - 2451550.26) / 29.530588853) % 1) + 1) % 1;
}

function _bnMoonIcon(isoDate) {
  const label = _bnMsg("bn_moon").title;
  const phase = _bnMoonPhase(isoDate);
  const isWaxing = phase < 0.5;
  const isCrescent = phase < 0.25 || phase > 0.75;
  const edge = (Math.abs(Math.cos(phase * Math.PI * 2)) * 11).toFixed(2);
  const node = (tag, attributes) => {
    const el = document.createElementNS(_UI_SVG_NS, tag);
    for (const [name, value] of Object.entries(attributes)) el.setAttribute(name, value);
    return el;
  };
  const svg = node("svg", { class: "moon", viewBox: "-13 -13 26 26", role: "img", "aria-label": label });
  const title = node("title", {});
  title.textContent = label;
  svg.appendChild(title);
  svg.appendChild(node("circle", { class: "moon-dark", r: "11" }));
  // Trăng đang lớn sáng bên phải, đang khuyết sáng bên trái; cung thứ hai là ranh giới sáng tối.
  svg.appendChild(node("path", {
    class: "moon-lit",
    d: `M0 -11A11 11 0 0 ${isWaxing ? 1 : 0} 0 11A${edge} 11 0 0 ${isWaxing === isCrescent ? 0 : 1} 0 -11Z`,
  }));
  svg.appendChild(node("circle", { class: "moon-rim", r: "11" }));
  return svg;
}

// Mục đang giữ con trỏ có thể mất sau khi vẽ lại: đi tới mục kế bên, rồi tới tên nhóm.
function _bnRememberNearby(pad) {
  const held = document.activeElement;
  const row = held && pad.contains(held) ? held.closest(".ev, .bn-foot-row") : null;
  if (!row) return () => {};
  const isEvent = row.classList.contains("ev");
  const group = row.closest(isEvent ? "[data-bn-group]" : ".srow");
  const rows = [...group.querySelectorAll(isEvent ? ".ev" : ".bn-foot-row")];
  const at = rows.indexOf(row);
  const ids = [row, rows[at + 1], rows[at - 1]].filter(Boolean).map((el) => el.querySelector("button").id);
  ids.push(group.querySelector(isEvent ? ".act-h" : ".srow-h").id, "bn-days-h");
  return () => {
    if (pad.contains(document.activeElement)) return;
    const next = ids.map((id) => document.getElementById(id)).find(Boolean);
    if (next) next.focus({ preventScroll: true });
  };
}

function _bnFieldError(slot, msg) {
  slot.replaceChildren();
  if (!msg) return;
  const err = document.createElement("div");
  err.className = "f-error";
  err.setAttribute("role", "alert");
  err.appendChild(_bnIcon("i-warn", "ic ic-sm"));
  err.appendChild(document.createTextNode([msg.title, msg.body].filter(Boolean).join(" ")));
  slot.appendChild(err);
}

function _bnShowDialogApiError(slot, err, field, onRetry) {
  slot.replaceChildren();
  if (typeof _uiShowInlineError === "function") {
    _uiShowInlineError(slot, err, "save_failed", { field }, { onAction: onRetry });
    return;
  }
  const text = (err && (err.detail || err.message)) || _bnMsg("save_failed", { field }).title;
  _bnFieldError(slot, { title: text, body: "" });
}

function _bnQuoteToggle(quoteText) {
  const wrap = document.createElement("div");
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-quiet btn-sm quote-toggle";
  btn.setAttribute("aria-expanded", "false");
  btn.appendChild(_bnIcon("i-quote", "ic ic-sm"));
  const lbl = document.createElement("span");
  lbl.textContent = "Xem câu trong chương";
  btn.appendChild(lbl);

  const block = document.createElement("blockquote");
  block.className = "quote";
  block.hidden = true;
  block.textContent = quoteText;

  btn.addEventListener("click", () => {
    const show = block.hidden;
    block.hidden = !show;
    btn.setAttribute("aria-expanded", show ? "true" : "false");
    lbl.textContent = show ? "Ẩn câu trong chương" : "Xem câu trong chương";
  });

  wrap.appendChild(btn);
  wrap.appendChild(block);
  return wrap;
}

function _bnOpenEventDialog({
  bookId,
  existing,
  chaptersList,
  charactersList,
  offstageTargets,
  lookupMaps,
  trigger,
  onSaved,
  isStale,
}) {
  const isEdit = Boolean(existing);
  const origContentDisplay = isEdit
    ? String(existing.content_display ?? cleanPlotDisplayText(existing.content || "", lookupMaps)).trim()
    : "";
  const activeChapters = chaptersList.filter((c) => c.deleted === 0).sort((a, b) => a.number - b.number);
  const lastWritten = activeChapters.filter((c) => c.current_chapter_version_id != null).slice(-1)[0];

  const draft = {
    content: origContentDisplay,
    story_day: isEdit && existing.story_day !== null && existing.story_day !== undefined
      ? String(existing.story_day)
      : "",
    day_certainty: isEdit
      ? (existing.day_certainty || (existing.story_day != null ? "exact" : "unknown"))
      : "exact",
    time_of_day: isEdit && existing.time_of_day ? existing.time_of_day : "",
    chapter_id: isEdit && existing.chapter_id != null
      ? String(existing.chapter_id)
      : (lastWritten ? String(lastWritten.id) : ""),
    importance: isEdit ? String(existing.importance ?? 2) : "2",
    pinned: isEdit ? Number(existing.pinned) === 1 : false,
    offstage: isEdit ? Number(existing.offstage) === 1 : false,
    offstage_target: "",
  };
  let dialogOpen = true;
  let isSaving = false;

  const body = document.createElement("div");
  body.className = "bn-dlg-stack";

  const makeLabel = (text, infoKey, htmlForId = null) => {
    const lbl = document.createElement(htmlForId ? "label" : "span");
    lbl.className = "f-label";
    if (htmlForId) lbl.setAttribute("for", htmlForId);
    lbl.appendChild(document.createTextNode(text));
    if (infoKey) lbl.appendChild(_bnInfoBtn(infoKey, text));
    return lbl;
  };

  // Việc gì đã xảy ra
  const contentErr = document.createElement("div");
  const contentField = _uiRenderField({
    id: "bn-dlg-content",
    label: "Việc gì đã xảy ra",
    infoKey: "bn_what",
    multiline: true,
    value: draft.content,
    placeholder: "Ghi kèm nơi chốn nếu cần",
    cap: 3000,
    onInput: (v) => { draft.content = v; contentErr.replaceChildren(); },
  });
  contentField.wrap.appendChild(contentErr);
  body.appendChild(contentField.wrap);

  // Lưới ngày, độ chắc, buổi, chương
  const grid1 = document.createElement("div");
  grid1.className = "form-grid";

  const dayErr = document.createElement("div");
  const dayField = _uiRenderField({
    id: "bn-dlg-day",
    label: "Ngày truyện",
    infoKey: "bn_day",
    value: draft.story_day,
    onInput: (v) => {
      draft.story_day = v;
      dayErr.replaceChildren();
    },
  });
  dayField.wrap.appendChild(dayErr);

  const sureWrap = document.createElement("div");
  sureWrap.className = "field";
  sureWrap.appendChild(makeLabel("Độ chắc của ngày", "bn_sure", "bn-dlg-sure"));
  const sureSel = document.createElement("select");
  sureSel.id = "bn-dlg-sure";
  sureSel.className = "input select";
  for (const o of STORY_EVENT_DAY_CERTAINTY_OPTIONS) {
    const opt = document.createElement("option");
    opt.value = o.value;
    opt.textContent = o.label;
    if (o.value === draft.day_certainty) opt.selected = true;
    sureSel.appendChild(opt);
  }
  const syncDayLock = () => {
    const isUnknown = sureSel.value === "unknown";
    dayField.input.disabled = isUnknown;
    if (isUnknown) {
      dayField.input.value = "";
      draft.story_day = "";
    }
  };
  sureSel.addEventListener("change", () => {
    draft.day_certainty = sureSel.value;
    dayErr.replaceChildren();
    syncDayLock();
  });
  syncDayLock();
  sureWrap.appendChild(sureSel);

  const todWrap = document.createElement("div");
  todWrap.className = "field";
  todWrap.appendChild(makeLabel("Buổi", "bn_part", "bn-dlg-tod"));
  const todSel = document.createElement("select");
  todSel.id = "bn-dlg-tod";
  todSel.className = "input select";
  const noneTod = document.createElement("option");
  noneTod.value = "";
  noneTod.textContent = "Chưa rõ";
  todSel.appendChild(noneTod);
  for (const o of STORY_EVENT_TIME_OF_DAY_OPTIONS) {
    const opt = document.createElement("option");
    opt.value = o.value;
    opt.textContent = o.label;
    if (o.value === draft.time_of_day) opt.selected = true;
    todSel.appendChild(opt);
  }
  todSel.addEventListener("change", () => { draft.time_of_day = todSel.value; });
  todWrap.appendChild(todSel);

  const chWrap = document.createElement("div");
  chWrap.className = "field";
  chWrap.appendChild(makeLabel("Chương", "bn_chapter", "bn-dlg-ch"));
  const chSel = document.createElement("select");
  chSel.id = "bn-dlg-ch";
  chSel.className = "input select";
  const noChOpt = document.createElement("option");
  noChOpt.value = "";
  noChOpt.textContent = "Không gắn chương";
  chSel.appendChild(noChOpt);
  for (const ch of chaptersList) {
    if (ch.deleted !== 0 && String(ch.id) !== draft.chapter_id) continue;
    const opt = document.createElement("option");
    opt.value = String(ch.id);
    const titlePart = ch.title ? ` · ${ch.title}` : "";
    opt.textContent = ch.deleted === 1
      ? _bnMsg("bn_chapter_trashed", { n: ch.number }).title
      : `Chương ${ch.number}${titlePart}`;
    if (String(ch.id) === draft.chapter_id) opt.selected = true;
    chSel.appendChild(opt);
  }
  if (draft.offstage) chSel.disabled = true;
  chSel.addEventListener("change", () => { draft.chapter_id = chSel.value; });
  chWrap.appendChild(chSel);

  grid1.appendChild(dayField.wrap);
  grid1.appendChild(sureWrap);
  grid1.appendChild(todWrap);
  grid1.appendChild(chWrap);
  body.appendChild(grid1);

  // Mức quan trọng + Ghim
  const grid2 = document.createElement("div");
  grid2.className = "form-grid";
  grid2.appendChild(_uiRenderSegmented({
    label: "Mức quan trọng",
    infoKey: "bn_imp",
    options: STORY_EVENT_IMPORTANCE_OPTIONS,
    value: draft.importance,
    onChange: (v) => { draft.importance = v; },
  }));

  const pinWrap = document.createElement("div");
  pinWrap.className = "field";
  pinWrap.appendChild(makeLabel("Ghim", "bn_pin"));
  pinWrap.appendChild(_uiRenderSwitch({
    label: "Ghim sự kiện này",
    checked: draft.pinned,
    onChange: (checked) => { draft.pinned = checked; },
  }));
  grid2.appendChild(pinWrap);
  body.appendChild(grid2);

  // Khối gập Thêm chi tiết: Nhân vật liên quan, Người biết lén, Việc ngoài trang
  const storedCharIds = isEdit && Array.isArray(existing.character_ids)
    ? existing.character_ids.map(Number)
    : [];
  const storedWitnessIds = isEdit && Array.isArray(existing.hidden_witness_ids)
    ? existing.hidden_witness_ids.map(Number)
    : [];

  let charsPicker = null;
  let witnessPicker = null;
  charsPicker = createCharacterMultiPicker({
    idPrefix: "bn-dlg-chars",
    labelText: "Nhân vật liên quan",
    infoKey: "bn_who",
    charactersList,
    initialIds: storedCharIds,
    onChanged: (act, cid) => {
      if (act === "add" && witnessPicker) {
        witnessPicker.removeCharacterId(cid);
        witnessPicker.refresh();
      }
    },
  });
  witnessPicker = createCharacterMultiPicker({
    idPrefix: "bn-dlg-spy",
    labelText: "Người biết lén",
    infoKey: "bn_spy",
    charactersList,
    initialIds: storedWitnessIds,
    onChanged: (act, cid) => {
      if (act === "add" && charsPicker) {
        charsPicker.removeCharacterId(cid);
        charsPicker.refresh();
      }
    },
  });

  const extraBox = document.createElement("div");
  extraBox.className = "bn-dlg-stack";
  const pickGrid = document.createElement("div");
  pickGrid.className = "form-grid";
  pickGrid.appendChild(charsPicker.field);
  pickGrid.appendChild(witnessPicker.field);
  extraBox.appendChild(pickGrid);
  const spyErr = document.createElement("div");
  extraBox.appendChild(spyErr);

  const offErr = document.createElement("div");
  let offLinkSel = null;
  if (!isEdit) {
    const offWrap = document.createElement("div");
    offWrap.className = "flag-pair";
    const linkWrap = document.createElement("div");
    linkWrap.className = "field";
    linkWrap.hidden = !draft.offstage;
    linkWrap.appendChild(makeLabel("Gắn với mục mạch ngầm", "bn_fs_link", "bn-dlg-fs-link"));
    offLinkSel = document.createElement("select");
    offLinkSel.id = "bn-dlg-fs-link";
    offLinkSel.className = "input select";
    if (offstageTargets.length === 0) {
      const emptyOpt = document.createElement("option");
      emptyOpt.value = "";
      emptyOpt.textContent = "Chưa có mục mạch ngầm nào";
      offLinkSel.appendChild(emptyOpt);
      offLinkSel.disabled = true;
    } else {
      const ph = document.createElement("option");
      ph.value = "";
      ph.textContent = "Chọn mục…";
      offLinkSel.appendChild(ph);
      for (const t of offstageTargets) {
        const opt = document.createElement("option");
        opt.value = t.value;
        opt.textContent = t.label;
        if (t.value === draft.offstage_target) opt.selected = true;
        offLinkSel.appendChild(opt);
      }
    }
    offLinkSel.addEventListener("change", () => {
      draft.offstage_target = offLinkSel.value;
      offErr.replaceChildren();
    });
    linkWrap.appendChild(offLinkSel);
    if (offstageTargets.length === 0) {
      const mNo = _bnMsg("bn_offstage_no_items");
      linkWrap.appendChild(_uiRenderMessage({
        kind: "info",
        title: mNo.title,
        body: mNo.body,
        buttonLabel: mNo.button || "Mở Mạch ngầm",
        onButton: async () => {
          if (draft.content.trim() && !(await _worldConfirmDiscardUnsaved("sự kiện mới"))) return;
          dialogOpen = false;
          clearDirty();
          _uiCloseDialog(false, false);
          navigateTo("#/world/foreshadows");
        },
      }));
    }
    linkWrap.appendChild(offErr);

    const offSw = _uiRenderSwitch({
      label: "Việc ngoài trang (không có trên trang, gắn với một mục mạch ngầm)",
      checked: draft.offstage,
      onChange: (checked) => {
        draft.offstage = checked;
        linkWrap.hidden = !checked;
        chSel.disabled = checked;
        if (checked) {
          chSel.value = "";
          draft.chapter_id = "";
        }
        offErr.replaceChildren();
      },
    });
    offWrap.appendChild(offSw);
    offWrap.appendChild(_bnInfoBtn("bn_offstage", "Việc ngoài trang"));
    extraBox.appendChild(offWrap);
    extraBox.appendChild(linkWrap);
  }

  const extraWrap = document.createElement("div");
  extraWrap.className = "srows";
  const extraRow = _uiRenderCollapsible({
    title: "Thêm chi tiết",
    summary: _bnMsg("bn_more_fields").title,
    bodyNode: extraBox,
    open: storedCharIds.length > 0 || storedWitnessIds.length > 0,
  });
  extraWrap.appendChild(extraRow);
  body.appendChild(extraWrap);
  // Lỗi nằm trong phần gập thì phần ấy phải mở, kẻo bấm Lưu mà không thấy gì.
  const showExtraError = (slot, msg) => {
    _bnFieldError(slot, msg);
    if (!extraRow.classList.contains("is-open")) extraRow.querySelector(".srow-h").click();
  };

  const generalErr = document.createElement("div");
  generalErr.className = "bn-dlg-err";
  body.appendChild(generalErr);

  const getSnapshot = () => JSON.stringify({
    draft,
    chars: charsPicker.getSelectedIds(),
    spy: witnessPicker.getSelectedIds(),
  });
  const initialSnapshot = getSnapshot();
  const dirtyEntry = {
    isDirty: () => dialogOpen && getSnapshot() !== initialSnapshot,
    label: isEdit ? "sự kiện" : "sự kiện mới",
  };
  _bnActiveDirtyCheck = dirtyEntry;
  const clearDirty = () => {
    if (_bnActiveDirtyCheck === dirtyEntry) _bnActiveDirtyCheck = null;
  };

  const requestClose = async () => {
    if (isSaving) return;
    if (getSnapshot() !== initialSnapshot) {
      const leave = await _worldConfirmDiscardUnsaved(isEdit ? "sự kiện" : "sự kiện mới");
      if (!leave) return;
    }
    dialogOpen = false;
    clearDirty();
    _uiCloseDialog(true, false);
  };

  let saveBtnRef = null;
  let cancelBtnRef = null;
  const doSave = _plotAction(isEdit ? `ev-save-${existing.id}` : "ev-create", async () => {
    generalErr.replaceChildren();
    contentErr.replaceChildren();
    dayErr.replaceChildren();
    offErr.replaceChildren();
    spyErr.replaceChildren();

    const contentTrim = draft.content.trim();
    if (!contentTrim) {
      _bnFieldError(contentErr, _bnMsg("bn_what_empty"));
      contentField.input.focus();
      return;
    }
    if (Array.from(contentTrim).length > 3000) {
      _bnFieldError(contentErr, _bnMsg("bn_what_long"));
      contentField.input.focus();
      return;
    }

    const rawDay = draft.story_day.trim();
    let parsedDay = null;
    if (draft.day_certainty !== "unknown" && rawDay !== "") {
      if (!/^-?\d+$/.test(rawDay)) {
        _bnFieldError(dayErr, _bnMsg("bn_day_invalid"));
        dayField.input.focus();
        return;
      }
      parsedDay = parseInt(rawDay, 10);
    }
    if (draft.day_certainty === "unknown" && rawDay !== "") {
      _bnFieldError(dayErr, _bnMsg("bn_day_sure_rule"));
      dayField.input.focus();
      return;
    }
    if (draft.day_certainty !== "unknown" && parsedDay === null) {
      _bnFieldError(dayErr, _bnMsg("bn_day_sure_rule"));
      sureSel.focus();
      return;
    }

    if (!isEdit && draft.offstage) {
      if (offstageTargets.length === 0) {
        showExtraError(offErr, _bnMsg("bn_offstage_no_items"));
        return;
      }
      if (!draft.offstage_target) {
        showExtraError(offErr, _bnMsg("bn_offstage_need_link"));
        if (offLinkSel) offLinkSel.focus();
        return;
      }
    }

    const charIds = charsPicker.getSelectedIds();
    const spyIds = witnessPicker.getSelectedIds();
    const parsedImportance = parseInt(draft.importance, 10) || 2;
    const parsedChapterId = draft.chapter_id ? parseInt(draft.chapter_id, 10) : null;

    let payload = {};
    if (!isEdit) {
      payload = {
        content: contentTrim,
        story_day: parsedDay,
        day_certainty: draft.day_certainty,
        time_of_day: draft.time_of_day || null,
        chapter_id: draft.offstage ? null : parsedChapterId,
        character_ids: charIds,
        hidden_witness_ids: spyIds,
        importance: parsedImportance,
      };
      if (draft.offstage) {
        payload.offstage = true;
        if (draft.offstage_target.startsWith("fs:")) {
          payload.foreshadow_id = Number(draft.offstage_target.slice(3));
        } else if (draft.offstage_target.startsWith("sf:")) {
          payload.story_fact_id = Number(draft.offstage_target.slice(3));
        }
      }
    } else {
      // Không gửi content khi không sửa để giữ nguyên mã C-<id> trong DB.
      if (contentTrim !== origContentDisplay) {
        payload.content = contentTrim;
      }
      if (parsedDay !== (existing.story_day ?? null) || draft.day_certainty !== (existing.day_certainty || "unknown")) {
        payload.story_day = parsedDay;
        payload.day_certainty = draft.day_certainty;
      }
      if ((draft.time_of_day || null) !== (existing.time_of_day ?? null)) {
        payload.time_of_day = draft.time_of_day || null;
      }
      if (Number(existing.offstage) !== 1 && parsedChapterId !== (existing.chapter_id ?? null)) {
        payload.chapter_id = parsedChapterId;
      }
      if (!_bnAreIntArraysEqual(charIds, existing.character_ids || [])) {
        payload.character_ids = charIds;
      }
      if (!_bnAreIntArraysEqual(spyIds, existing.hidden_witness_ids || [])) {
        payload.hidden_witness_ids = spyIds;
      }
      if (parsedImportance !== (existing.importance ?? 2)) {
        payload.importance = parsedImportance;
      }
      const newPin = draft.pinned ? 1 : 0;
      const oldPin = Number(existing.pinned) === 1 ? 1 : 0;
      if (newPin !== oldPin) {
        payload.pinned = newPin;
      }
    }

    isSaving = true;
    const origTxt = saveBtnRef ? saveBtnRef.textContent : "Lưu sự kiện";
    // Khóa ô lúc đang gửi: gõ thêm lúc này thì hộp không đóng, bấm Lưu lần nữa sẽ thành hai sự kiện.
    const unlock = _plotLockDialog(body, [cancelBtnRef, saveBtnRef]);
    if (saveBtnRef && !isEdit) saveBtnRef.textContent = _bnMsg("add_creating", null, "Đang tạo…").title;
    try {
      if (!isEdit) {
        const created = await callApi(`/api/books/${bookId}/story_events`, { method: "POST", body: payload, silentError: true });
        if (draft.pinned && created && created.id) {
          // Sự kiện đã tạo xong: ghim lỗi thì chỉ báo, không giữ hộp thoại kẻo lưu lại thành hai sự kiện.
          try {
            await callApi(`/api/story_events/${created.id}`, { method: "PUT", body: { pinned: 1 } });
          } catch (err) {
            if (!err?.resolved) throw err;
          }
        }
        showToast(_bnMsg("bn_added").title);
      } else {
        if (Object.keys(payload).length > 0) {
          await callApi(`/api/story_events/${existing.id}`, { method: "PUT", body: payload, silentError: true });
        }
        showToast(_bnMsg("bn_saved").title);
      }
      if (!isStale() && dialogOpen) {
        dialogOpen = false;
        clearDirty();
        _uiCloseDialog(true, false);
      }
      onSaved(); // không chờ: danh sách còn đang tải mà đã mở hộp thêm nữa thì nút Lưu vẫn phải gửi
    } catch (err) {
      if (!isStale() && dialogOpen) {
        if (err && err.code === "bn_what_empty") _bnFieldError(contentErr, _bnMsg("bn_what_empty"));
        else if (err && err.code === "bn_what_long") _bnFieldError(contentErr, _bnMsg("bn_what_long"));
        else if (err && err.code === "bn_day_invalid") _bnFieldError(dayErr, _bnMsg("bn_day_invalid"));
        else if (err && err.code === "bn_day_sure_rule") _bnFieldError(dayErr, _bnMsg("bn_day_sure_rule"));
        else if (err && err.code === "bn_offstage_need_link") showExtraError(offErr, _bnMsg("bn_offstage_need_link"));
        else if (err && err.code === "bn_offstage_no_items") showExtraError(offErr, _bnMsg("bn_offstage_no_items"));
        else if (err && err.code === "bn_spy_same") {
          showExtraError(spyErr, _bnMsg("bn_spy_same", err.params || {}));
        } else _bnShowDialogApiError(generalErr, err, "sự kiện", () => doSave());
      }
    } finally {
      isSaving = false;
      if (saveBtnRef) saveBtnRef.textContent = origTxt;
      unlock();
    }
  });

  const dlg = _uiOpenDialog({
    title: isEdit ? "Sửa sự kiện" : "Thêm sự kiện",
    infoKey: "bn_page",
    infoName: "Biên niên",
    wide: true,
    bodyNode: body,
    trigger,
    initialFocus: contentField.input,
    onRequestClose: requestClose,
    onCancel: () => { dialogOpen = false; clearDirty(); },
    actions: [
      { label: "Thôi", onClick: requestClose },
      { label: "Lưu sự kiện", primary: true, onClick: doSave },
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

function _bnOpenMarkDialog({ bookId, existing, marksList, trigger, onSaved, isStale }) {
  const draft = existing
    ? { story_day: String(existing.story_day), label: existing.label || "" }
    : { story_day: "", label: "" };
  const initial = { ...draft };
  let dialogOpen = true;
  let isSaving = false;

  const body = document.createElement("div");
  body.className = "bn-dlg-stack";
  const errSlot = document.createElement("div");
  const makeField = (key, id, label, infoKey, placeholder = "") => {
    const field = _uiRenderField({
      id,
      label,
      infoKey,
      value: draft[key],
      placeholder,
      onInput: (v) => { draft[key] = v; errSlot.replaceChildren(); },
    });
    body.appendChild(field.wrap);
    return field.input;
  };
  const dayInput = makeField("story_day", "bn-mk-d", "Ngày truyện", "bn_day");
  const labelInput = makeField("label", "bn-mk-l", "Nhãn", "bn_mark", "Ví dụ: ngày 40, Tết");
  body.appendChild(errSlot);

  const isDirty = () =>
    draft.story_day.trim() !== initial.story_day || draft.label.trim() !== initial.label.trim();
  const dirtyEntry = { isDirty: () => dialogOpen && isDirty(), label: "mốc lịch" };
  _bnActiveDirtyCheck = dirtyEntry;
  const close = () => {
    dialogOpen = false;
    if (_bnActiveDirtyCheck === dirtyEntry) _bnActiveDirtyCheck = null;
  };
  const requestClose = async () => {
    if (isSaving) return;
    if (isDirty() && !(await _worldConfirmDiscardUnsaved("mốc lịch"))) return;
    close();
    _uiCloseDialog(true, false);
  };

  let buttons = [];
  const doSave = _plotAction("mk-save", async () => {
    errSlot.replaceChildren();
    const fail = (msg, input) => {
      _bnFieldError(errSlot, msg);
      input.focus();
    };
    const rawDay = draft.story_day.trim();
    if (!/^-?\d+$/.test(rawDay)) return fail(_bnMsg("bn_day_invalid"), dayInput);
    const day = parseInt(rawDay, 10);
    const label = draft.label.trim();
    if (!label) return fail(_bnMsg("bn_mark_label_empty"), labelInput);
    if (Array.from(label).length > 100) return fail(_bnMsg("bn_mark_label_long"), labelInput);
    const dup = marksList.find((m) => Number(m.story_day) === day && m.id !== existing?.id);
    if (dup) return fail(_bnMsg("bn_mark_dup", { d: day, label: dup.label }), dayInput);

    isSaving = true;
    const unlock = _plotLockDialog(body, buttons);
    try {
      await callApi(
        existing ? `/api/calendar_marks/${existing.id}` : `/api/books/${bookId}/calendar_marks`,
        { method: existing ? "PUT" : "POST", body: { story_day: day, label }, silentError: true }
      );
      showToast(_bnMsg(existing ? "bn_mark_saved" : "bn_mark_added", { d: day }).title);
      if (dialogOpen) {
        close();
        if (!isStale()) _uiCloseDialog(true, false);
      }
      onSaved();
    } catch (err) {
      if (!isStale() && dialogOpen) _bnShowDialogApiError(errSlot, err, "mốc ngày", () => doSave());
    } finally {
      isSaving = false;
      unlock();
    }
  });

  const dlg = _uiOpenDialog({
    title: _bnMsg(existing ? "bn_mark_edit" : "bn_mark_add").title,
    bodyNode: body,
    trigger,
    initialFocus: existing ? labelInput : dayInput,
    onRequestClose: requestClose,
    onCancel: close,
    actions: [
      { label: "Thôi", onClick: requestClose },
      { label: existing ? "Lưu mốc" : "Thêm mốc", primary: true, onClick: doSave },
    ],
  });
  if (dlg) buttons = dlg.footerButtons;
}

/**
 * Dựng màn Biên niên (#/world/story_events).
 */
async function renderStoryEventsSubsection(container, selectedBook, options = {}) {
  const extStale = typeof options.isStaleLoad === "function" ? options.isStaleLoad : () => false;
  const myGen = ++_bnLoadGen;
  const isStale = () => myGen !== _bnLoadGen || extStale();

  let eventsList = [];
  let marksList = [];
  let backwardList = [];
  let chaptersList = [];
  let charactersList = [];
  let profileData = null;
  let plotUnitsList = [];
  let plotUnitsErr = false;
  let foreshadowsList = [];
  let foreshadowsErr = false;
  let factsList = [];
  let healthData = null;
  let overviewData = null;
  let retireAfter = 20;
  let chapterPlanData = null;
  let chapterPlanErr = false;

  const fetchAll = async () => {
    const [evRes, mkRes, bwRes, chRes, crRes, ovRes] = await Promise.all([
      callApi(`/api/books/${selectedBook.id}/story_events?include_deleted=true`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/calendar_marks`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/backward_story_days`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/chapters?include_deleted=true`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/characters?include_deleted=true`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/overview`, { silentError: true }),
    ]);

    const optResults = await Promise.allSettled([
      callApi(`/api/books/${selectedBook.id}/setting_profile`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/plot_units`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/foreshadows`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/story_facts`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/foreshadow_health`, { silentError: true }),
      callApi(`/api/presets?book_id=${selectedBook.id}`, { silentError: true }),
    ]);

    const chaptersArr = Array.isArray(chRes) ? chRes : [];
    const writtenSorted = chaptersArr
      .filter((c) => c.deleted === 0 && c.current_chapter_version_id != null)
      .sort((a, b) => a.number - b.number);
    const latestWritten = writtenSorted[writtenSorted.length - 1] || null;
    let planRes = null;
    let planFailed = false;
    if (latestWritten) {
      try {
        planRes = await callApi(`/api/chapters/${latestWritten.id}/chapter_plan`, { silentError: true });
      } catch (_err) {
        planFailed = true;
      }
    }

    return () => {
      eventsList = Array.isArray(evRes) ? evRes : [];
      marksList = Array.isArray(mkRes) ? mkRes : [];
      backwardList = Array.isArray(bwRes) ? bwRes : [];
      chaptersList = chaptersArr;
      charactersList = Array.isArray(crRes) ? crRes : [];

      profileData = optResults[0].status === "fulfilled" ? optResults[0].value : null;
      plotUnitsErr = optResults[1].status === "rejected";
      plotUnitsList = optResults[1].status === "fulfilled" && Array.isArray(optResults[1].value) ? optResults[1].value : [];
      foreshadowsErr = optResults[2].status === "rejected";
      foreshadowsList = optResults[2].status === "fulfilled" && Array.isArray(optResults[2].value) ? optResults[2].value : [];
      factsList = optResults[3].status === "fulfilled" && Array.isArray(optResults[3].value) ? optResults[3].value : [];
      healthData = optResults[4].status === "fulfilled" ? optResults[4].value : null;
      overviewData = ovRes || null;
      const presetRes = optResults[5].status === "fulfilled" ? optResults[5].value : null;
      const rawRetire = presetRes && presetRes.effective_preset && presetRes.effective_preset.event_retire_after_chapters;
      retireAfter = Number.isFinite(Number(rawRetire)) && Number(rawRetire) >= 1 ? Number(rawRetire) : 20;

      chapterPlanErr = planFailed;
      chapterPlanData = planRes;
    };
  };

  const loader = _plotLoader("story_events", selectedBook.id, isStale, fetchAll, () => renderContents());
  const reloadAll = loader.reload;
  await loader.start();
  if (isStale()) return;

  const headAddBtn = document.createElement("button");
  headAddBtn.type = "button";
  headAddBtn.className = "btn";
  headAddBtn.appendChild(_bnIcon("i-plus", "ic ic-sm"));
  headAddBtn.appendChild(document.createTextNode("Thêm sự kiện"));

  const { screen, nextSlot, pad } = _buildWorldAreaShell({
    book: selectedBook,
    area: "timeline",
    title: "Biên niên",
    infoKey: "bn_page",
    showTabs: false,
    narrow: false,
    headActions: [headAddBtn],
  });

  const getLookupMaps = () => ({
    charById: new Map(charactersList.map((c) => [Number(c.id), c])),
    factById: new Map(factsList.map((f) => [Number(f.id), f])),
    debtById: new Map(foreshadowsList.map((f) => [Number(f.id), f])),
  });

  const getOffstageTargets = () => {
    const targets = [];
    const lookup = getLookupMaps();
    for (const fs of foreshadowsList) {
      if (fs.deleted === 0) {
        targets.push({
          value: `fs:${fs.id}`,
          label: `${cleanPlotDisplayText(fs.label || _bnShortText(fs.content, 48), lookup)} (Phục bút)`,
        });
      }
    }
    const linked = new Set(foreshadowsList.filter((f) => f.deleted === 0 && f.story_fact_id).map((f) => Number(f.story_fact_id)));
    for (const sf of factsList) {
      if (sf.deleted === 0 && !linked.has(Number(sf.id))) {
        const hasMis = (sf.knowledge || []).some((k) => k.status === "believes_false");
        if (sf.is_secret === 1 || hasMis) {
          targets.push({
            value: `sf:${sf.id}`,
            label: `${sf.label} (${hasMis ? "Hiểu lầm" : "Bí mật"})`,
          });
        }
      }
    }
    return targets;
  };

  headAddBtn.addEventListener("click", () => {
    _bnOpenEventDialog({
      bookId: selectedBook.id,
      existing: null,
      chaptersList,
      charactersList,
      offstageTargets: getOffstageTargets(),
      lookupMaps: getLookupMaps(),
      trigger: headAddBtn,
      onSaved: reloadAll,
      isStale,
    });
  });

  const renderContents = () => {
    const restoreFocus = _plotRememberFocus(pad);
    const focusNearby = _bnRememberNearby(pad);
    pad.replaceChildren();
    headAddBtn.hidden = loader.showError(pad, "biên niên");
    if (headAddBtn.hidden) {
      nextSlot.replaceChildren();
      return;
    }

    const lookupMaps = getLookupMaps();
    const { charById, debtById, factById } = lookupMaps;
    const chapterById = new Map(chaptersList.map((c) => [Number(c.id), c]));
    const activeChapters = chaptersList.filter((c) => c.deleted === 0).sort((a, b) => a.number - b.number);
    const writtenChapters = activeChapters.filter((c) => c.current_chapter_version_id != null);
    const writtenMax = writtenChapters.length > 0 ? writtenChapters[writtenChapters.length - 1].number : 0;
    const nextCh = healthData && healthData.chapter_number ? Number(healthData.chapter_number) : (writtenMax + 1);
    // Hồi lấy từ overview vì GET /chapters không trả plot_unit_id; plot_units chỉ dùng cho dòng Theo kế hoạch.
    const actsList = (overviewData && overviewData.plot_units) || [];
    const actById = new Map(actsList.map((a) => [Number(a.id), a]));
    const marksByDay = new Map(marksList.map((m) => [Number(m.story_day), m]));

    const activeEvents = eventsList.filter((e) => e.deleted === 0);
    const trashedEvents = eventsList.filter((e) => e.deleted === 1);

    const chapterActById = new Map();
    for (const act of actsList) {
      for (const c of act.chapters || []) chapterActById.set(Number(c.id), Number(act.id));
    }

    // Xác định hồi có chương chưa xóa
    const actChapterNums = new Map();
    for (const ch of activeChapters) {
      const aid = chapterActById.get(Number(ch.id));
      if (aid !== undefined && aid !== null) {
        if (!actChapterNums.has(aid)) actChapterNums.set(aid, []);
        actChapterNums.get(aid).push(ch.number);
      }
    }
    const visibleActs = actsList.filter((a) => actChapterNums.has(Number(a.id)));
    const visibleActIds = new Set(visibleActs.map((a) => Number(a.id)));
    const hasDigestedAct = visibleActs.some(
      (a) => a.status === "closed" && a.consolidation_state && a.consolidation_state !== "none"
    );

    // Dòng Việc tiếp theo (5 luật UI_TEXT.next.timeline)
    const firstBw = backwardList[0] || null;
    const resaveCh = overviewData && overviewData.previous_resave_chapter ? overviewData.previous_resave_chapter : null;
    nextSlot.replaceChildren();
    if (typeof _uiRenderNextBar === "function") {
      nextSlot.appendChild(_uiRenderNextBar({
        screenKey: "timeline",
        state: {
          backward: firstBw
            ? {
                c: firstBw.chapter_number,
                d: firstBw.story_day_start,
                p: firstBw.previous_chapter_number,
                pd: firstBw.previous_story_day_start,
              }
            : false,
          stale: resaveCh ? { n: resaveCh.number } : false,
          empty: activeEvents.length === 0,
          long: hasDigestedAct,
        },
        params: { n: writtenMax },
        onAction: (chosen) => {
          if (!chosen) return;
          if (chosen.id === "backward" && firstBw) navigateTo(`#/chapters/${firstBw.chapter_id}/edit`);
          else if (chosen.id === "stale" && resaveCh) navigateTo(`#/chapters/${resaveCh.id}/edit`);
        },
      }));
    }

    // Lưới 2 cột: main + side (thẻ Ranh giới)
    const bnGrid = document.createElement("div");
    bnGrid.className = "bn";
    const mainCol = document.createElement("div");
    mainCol.className = "bn-main";

    // Bộ lọc (luôn hiện khi có sự kiện)
    const presentCharIds = new Set();
    for (const ev of activeEvents) {
      for (const cid of ev.character_ids || []) presentCharIds.add(Number(cid));
      for (const cid of ev.hidden_witness_ids || []) presentCharIds.add(Number(cid));
    }
    const filterChars = Array.from(presentCharIds)
      .map((cid) => charById.get(cid))
      .filter(Boolean)
      .sort((a, b) => String(a.name).localeCompare(String(b.name), "vi"));
    // Người đang lọc không còn sự kiện nào thì bỏ lọc, kẻo ô chọn ghi "Mọi nhân vật" mà vẫn đang lọc.
    if (_bnFilterChar !== "" && !presentCharIds.has(Number(_bnFilterChar))) _bnFilterChar = "";

    const isFiltering = _bnFilterMode !== "all" || _bnFilterChar !== "" || _bnFilterKind !== "";
    const matchesFilter = (ev) => {
      if (_bnFilterMode === "hi" && Number(ev.importance) !== 3) return false;
      if (_bnFilterMode === "pin" && Number(ev.pinned) !== 1) return false;
      if (_bnFilterChar !== "") {
        const cid = Number(_bnFilterChar);
        const inWho = (ev.character_ids || []).some((x) => Number(x) === cid);
        const inSpy = (ev.hidden_witness_ids || []).some((x) => Number(x) === cid);
        if (!inWho && !inSpy) return false;
      }
      if (_bnFilterKind !== "" && ev.kind !== _bnFilterKind) return false;
      return true;
    };

    const clearFilters = () => {
      _bnFilterMode = "all";
      _bnFilterChar = "";
      _bnFilterKind = "";
    };

    const filtersBar = document.createElement("div");
    filtersBar.className = "filters hs-filters bn-filters";
    const seg = document.createElement("div");
    seg.className = "filter";
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Lọc sự kiện");
    const filterCounts = {
      all: activeEvents.length,
      hi: activeEvents.filter((e) => Number(e.importance) === 3).length,
      pin: activeEvents.filter((e) => Number(e.pinned) === 1).length,
    };
    for (const f of _BN_FILTER_OPTIONS) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = `bn-f-${f.id}`;
      btn.dataset.bnFilter = f.id;
      btn.setAttribute("aria-pressed", _bnFilterMode === f.id ? "true" : "false");
      btn.textContent = `${f.label} `;
      const count = document.createElement("small");
      count.textContent = _uiFmtInt(filterCounts[f.id]);
      btn.appendChild(count);
      btn.addEventListener("click", () => {
        _bnFilterMode = f.id;
        renderContents();
      });
      seg.appendChild(btn);
    }
    filtersBar.appendChild(seg);

    const whoLbl = document.createElement("label");
    whoLbl.className = "sr";
    whoLbl.setAttribute("for", "bn-who");
    whoLbl.textContent = "Nhân vật";
    const whoSel = document.createElement("select");
    whoSel.id = "bn-who";
    whoSel.className = "input select";
    const allWhoOpt = document.createElement("option");
    allWhoOpt.value = "";
    allWhoOpt.textContent = "Mọi nhân vật";
    whoSel.appendChild(allWhoOpt);
    for (const ch of filterChars) {
      const opt = document.createElement("option");
      opt.value = String(ch.id);
      opt.textContent = ch.name;
      if (String(ch.id) === _bnFilterChar) opt.selected = true;
      whoSel.appendChild(opt);
    }
    whoSel.addEventListener("change", () => {
      _bnFilterChar = whoSel.value;
      renderContents();
    });
    filtersBar.appendChild(whoLbl);
    filtersBar.appendChild(whoSel);

    const kindLbl = document.createElement("label");
    kindLbl.className = "sr";
    kindLbl.setAttribute("for", "bn-kind");
    kindLbl.textContent = "Loại";
    const kindSel = document.createElement("select");
    kindSel.id = "bn-kind";
    kindSel.className = "input select";
    const allKindOpt = document.createElement("option");
    allKindOpt.value = "";
    allKindOpt.textContent = "Mọi loại";
    kindSel.appendChild(allKindOpt);
    for (const [k, label] of Object.entries(STORY_EVENT_KIND_LABELS)) {
      const opt = document.createElement("option");
      opt.value = k;
      opt.textContent = label;
      if (k === _bnFilterKind) opt.selected = true;
      kindSel.appendChild(opt);
    }
    kindSel.addEventListener("change", () => {
      _bnFilterKind = kindSel.value;
      renderContents();
    });
    filtersBar.appendChild(kindLbl);
    filtersBar.appendChild(kindSel);
    if (isFiltering) {
      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.className = "link";
      clearBtn.id = "bn-f-clear";
      clearBtn.textContent = "Bỏ lọc";
      clearBtn.addEventListener("click", () => {
        clearFilters();
        renderContents();
        document.getElementById("bn-f-all")?.focus({ preventScroll: true });
      });
      filtersBar.appendChild(clearBtn);
    }
    mainCol.appendChild(filtersBar);

    // Cảnh báo ngày lùi
    if (backwardList.length > 0) {
      const bwWrap = document.createElement("div");
      bwWrap.className = "bn-warn-box";
      for (const bw of backwardList) {
        const m = _bnMsg("bn_backward", {
          n: bw.chapter_number,
          d: bw.story_day_start,
          p: bw.previous_chapter_number,
          pd: bw.previous_story_day_start,
        });
        bwWrap.appendChild(_uiRenderMessage({
          kind: "warn",
          title: m.title,
          body: m.body,
          buttonLabel: m.button,
          onButton: () => navigateTo(`#/chapters/${bw.chapter_id}/edit`),
        }));
      }
      mainCol.appendChild(bwWrap);
    }

    const eventText = (ev) => ev.content_display ?? cleanPlotDisplayText(ev.content || "", lookupMaps);
    const namesOf = (ids) => (ids || []).map((cid) => charById.get(Number(cid))).filter(Boolean).map((c) => c.name);
    const chapterOf = (ev) => (ev.chapter_id != null ? chapterById.get(Number(ev.chapter_id)) : null);
    const levelOf = (ev) => STORY_EVENT_IMPORTANCE_OPTIONS.find((o) => o.value === String(ev.importance || 2)).label;

    // Dòng nhỏ dưới câu kể: mức, ghim, buổi, chương, người, người biết lén, tạm quên.
    const buildEventMeta = (ev) => {
      const parts = [];
      const level = Number(ev.importance);
      if (level === 3) parts.push({ text: levelOf(ev).toLowerCase(), tag: "em" });
      if (level === 1) parts.push({ text: levelOf(ev).toLowerCase(), cls: "sr" });
      if (Number(ev.pinned) === 1) parts.push({ text: _bnMsg("bn_tag_pinned").title.toLowerCase(), tag: "em" });
      const tod = STORY_EVENT_TIME_OF_DAY_OPTIONS.find((o) => o.value === ev.time_of_day);
      if (tod) parts.push({ text: tod.label });
      const ch = chapterOf(ev);
      if (ch) {
        parts.push({ text: ch.deleted === 1 ? _bnMsg("bn_chapter_trashed", { n: ch.number }).title : `chương ${ch.number}` });
      }
      const who = namesOf(ev.character_ids);
      if (who.length > 0) {
        parts.push({ text: who.slice(0, 3).join(", ") + (who.length > 3 ? ` và ${who.length - 3} người nữa` : "") });
      }
      const spies = namesOf(ev.hidden_witness_ids);
      if (spies.length > 0) parts.push({ text: _bnMsg("bn_tag_spy", { name: spies.join(", ") }).title });
      if (ev.status === "retired") parts.push({ text: _bnMsg("bn_tag_retired", { k: retireAfter }).title.toLowerCase() });

      const meta = document.createElement("small");
      meta.className = "ev-meta";
      parts.forEach((part, i) => {
        const el = document.createElement(part.tag || "span");
        if (part.cls) el.className = part.cls;
        el.textContent = part.text + (i < parts.length - 1 ? ", " : "");
        meta.appendChild(el);
      });
      return meta;
    };

    const buildEventBody = (ev) => {
      const evId = Number(ev.id);
      const body = document.createElement("div");
      body.className = "ev-b";
      if (ev.quote) body.appendChild(_bnQuoteToggle(ev.quote));

      const rows = [];
      if (STORY_EVENT_KIND_LABELS[ev.kind]) rows.push(_puMakeKvRow("Loại", STORY_EVENT_KIND_LABELS[ev.kind]));
      rows.push(_puMakeKvRow("Người liên quan", namesOf(ev.character_ids).join(", "), "bn_who"));
      const spies = namesOf(ev.hidden_witness_ids);
      if (spies.length > 0) rows.push(_puMakeKvRow("Người biết lén", spies.join(", "), "bn_spy"));
      if (Number(ev.offstage) === 1) {
        const debt = debtById.get(Number(ev.foreshadow_id));
        const fact = factById.get(Number(ev.story_fact_id));
        const item = debt ? cleanPlotDisplayText(debt.label || debt.content || "", lookupMaps) : (fact && fact.label) || "";
        if (item) rows.push(_puMakeKvRow("Việc ngoài trang", _bnMsg("bn_tag_linked", { item }).title, "bn_offstage"));
      }
      const level = levelOf(ev);
      rows.push(_puMakeKvRow(
        "Mức",
        ev.importance_source === "manual" ? _bnMsg("bn_tag_manual", { level }).title : level,
        "bn_imp",
        "Mức quan trọng"
      ));
      body.appendChild(_puBuildKv(rows));

      if (ev.status === "retired") {
        const m = _bnMsg("bn_tag_retired", { k: retireAfter });
        const note = document.createElement("p");
        note.className = "small";
        note.textContent = `${m.title}. ${m.body}`;
        body.appendChild(note);
      }

      const acts = document.createElement("div");
      acts.className = "ev-acts";
      const addAction = (key, label, onClick) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-sm";
        btn.id = `ev-${evId}-${key}`;
        btn.textContent = label;
        btn.addEventListener("click", onClick);
        acts.appendChild(btn);
        return btn;
      };
      const editBtn = addAction("edit", "Sửa", () => _bnOpenEventDialog({
        bookId: selectedBook.id,
        existing: ev,
        chaptersList,
        charactersList,
        offstageTargets: getOffstageTargets(),
        lookupMaps,
        trigger: editBtn,
        onSaved: reloadAll,
        isStale,
      }));
      const isPinned = Number(ev.pinned) === 1;
      addAction("pin", isPinned ? "Bỏ ghim" : "Ghim", _plotAction(`ev-pin-${evId}`, async () => {
        await callApi(`/api/story_events/${evId}`, { method: "PUT", body: { pinned: isPinned ? 0 : 1 } });
        showToast(_bnMsg(isPinned ? "bn_unpinned" : "bn_pinned").title);
        await reloadAll();
      }));
      if (Number(ev.importance) !== 3) {
        addAction("imp", "Đặt là quan trọng", _plotAction(`ev-imp-${evId}`, async () => {
          await callApi(`/api/story_events/${evId}`, { method: "PUT", body: { importance: 3 } });
          showToast(_bnMsg("bn_set_important").title);
          await reloadAll();
        }));
      }
      const ch = chapterOf(ev);
      if (ch && ch.deleted === 0) {
        addAction("open", `Mở chương ${ch.number}`, () => navigateTo(`#/chapters/${ch.id}/read`));
      }
      addAction("trash", "Bỏ vào thùng rác", _plotAction(`ev-trash-${evId}`, async () => {
        await callApi(`/api/story_events/${evId}`, { method: "DELETE" });
        const m = _bnMsg("bn_trashed");
        showToast(m.title, {
          actionLabel: m.button || "Hoàn tác",
          onAction: _plotAction(`ev-restore-${evId}`, async () => {
            await callApi(`/api/story_events/${evId}/undelete`, { method: "POST" });
            showToast(_bnMsg("bn_restored").title);
            await reloadAll();
            _worldFocusIfLost(document.getElementById(`ev-${evId}-h`));
          }),
        });
        await reloadAll();
      }));
      body.appendChild(acts);
      return body;
    };

    // Mỗi sự kiện hai dòng, bấm mới dựng phần còn lại.
    const buildEventRow = (ev) => {
      const evId = Number(ev.id);
      const row = document.createElement("li");
      row.className = `ev ${{ 3: "is-hi", 1: "is-lo" }[Number(ev.importance)] || ""}`.trim();
      row.id = `ev-${evId}`;

      const head = document.createElement("button");
      head.type = "button";
      head.className = "ev-h";
      head.id = `ev-${evId}-h`;
      const text = document.createElement("span");
      text.className = "ev-t";
      text.textContent = eventText(ev);
      head.appendChild(text);
      const meta = buildEventMeta(ev);
      if (meta.childNodes.length > 0) head.appendChild(meta);
      row.appendChild(head);

      const isOpen = _bnOpenEvents.has(evId);
      head.setAttribute("aria-expanded", String(isOpen));
      let body = isOpen ? row.appendChild(buildEventBody(ev)) : null;
      head.addEventListener("click", () => {
        const open = head.getAttribute("aria-expanded") !== "true";
        head.setAttribute("aria-expanded", String(open));
        if (open) {
          _bnOpenEvents.add(evId);
          body = row.appendChild(buildEventBody(ev));
        } else {
          _bnOpenEvents.delete(evId);
          row.removeChild(body);
        }
      });
      return row;
    };

    // Mỗi ngày một bến bên dòng sông; ngày cuối của hồi đang viết có con thuyền.
    const buildDaysListNode = (list, isCurrent) => {
      const byDay = new Map();
      for (const ev of list) {
        const day = ev.story_day ?? Infinity;
        if (!byDay.has(day)) byDay.set(day, []);
        byDay.get(day).push(ev);
      }
      const days = [...byDay.keys()].sort((a, b) => a - b); // không rõ ngày thì đứng cuối
      const ol = document.createElement("ol");
      ol.className = "days";
      days.forEach((day, i) => {
        const evs = byDay.get(day);
        const li = document.createElement("li");
        li.className = "day";
        li.dataset.stop = isCurrent && i === days.length - 1 ? "now" : "done";
        li.dataset.stopY = "17";

        const left = document.createElement("div");
        left.className = "day-l";
        const words = document.createElement("div");
        const name = document.createElement("b");
        words.appendChild(name);
        if (day === Infinity) {
          name.textContent = _bnMsg("bn_day_unknown").title;
        } else {
          const isAbout = evs.every((e) => e.day_certainty === "approximate");
          name.textContent = _bnMsg(isAbout ? "bn_day_about" : "bn_day_label", { d: day }).title;
          const { story_date_iso: isoDate, story_date_text: dateText } = evs[0];
          if (isoDate) left.appendChild(_bnMoonIcon(isoDate));
          for (const [text, cls] of [[dateText, ""], [marksByDay.get(Number(day))?.label, "day-mark"]]) {
            if (!text) continue;
            const small = document.createElement("small");
            small.className = cls;
            small.textContent = text;
            words.appendChild(small);
          }
        }
        left.appendChild(words);

        const ul = document.createElement("ul");
        ul.className = "evs";
        for (const ev of evs) ul.appendChild(buildEventRow(ev));
        li.appendChild(left);
        li.appendChild(ul);
        ol.appendChild(li);
      });
      _uiMakeRiver(ol);
      return ol;
    };

    // Phân nhóm: mỗi sự kiện chưa xóa có đúng 1 chỗ
    const preEvents = [];
    const actEventsMap = new Map(visibleActs.map((a) => [Number(a.id), []]));
    const noActEvents = [];
    const noChapterEvents = [];

    for (const ev of activeEvents) {
      if (ev.chapter_id !== null && ev.chapter_id !== undefined) {
        const ch = chapterById.get(Number(ev.chapter_id));
        const aid = ch ? (chapterActById.get(Number(ch.id)) ?? null) : null;
        if (ch && ch.deleted === 0 && aid !== null && visibleActIds.has(aid)) {
          actEventsMap.get(aid).push(ev);
        } else {
          noActEvents.push(ev);
        }
      } else if (ev.story_day !== null && ev.story_day !== undefined && Number(ev.story_day) <= 0) {
        preEvents.push(ev);
      } else {
        noChapterEvents.push(ev);
      }
    }

    const countText = (list) => `${list.length} sự kiện`;
    const groupDefs = [];
    if (preEvents.length > 0) {
      groupDefs.push({
        key: "pre",
        title: (all) => _bnMsg("bn_prestory", { k: all.length }).title,
        summary: (filtered) => (isFiltering ? countText(filtered) : _bnMsg("bn_prestory", { k: preEvents.length }).body),
        events: preEvents,
        isAct: false,
      });
    }
    for (const act of visibleActs) {
      const aid = Number(act.id);
      const chNums = actChapterNums.get(aid) || [];
      const fromCh = Math.min(...chNums);
      const toCh = Math.max(...chNums);
      const isDigested = Boolean(
        act.status === "closed" && act.consolidation_state && act.consolidation_state !== "none"
      );
      groupDefs.push({
        key: `act-${aid}`,
        act,
        isAct: true,
        isActive: act.status === "active",
        isDigested,
        title: () => _uiUnitTitle("act", act.act_number, act.title),
        summary: (filtered) => {
          if (isFiltering && filtered.length === 0) return _bnMsg("bn_act_filter_empty").title;
          const hi = filtered.filter((e) => Number(e.importance) === 3).length;
          const chapters = fromCh === toCh ? fromCh : `${fromCh}–${toCh}`;
          let txt = hi > 0
            ? _bnMsg("bn_act_row_hi", { chapters, k: filtered.length, h: hi }).title
            : _bnMsg("bn_act_row", { chapters, k: filtered.length }).title;
          if (isDigested) txt += ` · ${_bnMsg("bn_tag_digested").title}`;
          return txt;
        },
        events: actEventsMap.get(aid) || [],
      });
    }
    if (noActEvents.length > 0) {
      groupDefs.push({
        key: "no-act",
        title: () => _bnMsg("bn_group_no_act").title,
        summary: countText,
        events: noActEvents,
        isAct: false,
      });
    }
    if (noChapterEvents.length > 0) {
      groupDefs.push({
        key: "no-chapter",
        title: (all) => _bnMsg("bn_group_no_chapter", { k: all.length }).title,
        summary: (filtered) => (isFiltering ? countText(filtered) : _bnMsg("bn_group_no_chapter", { k: noChapterEvents.length }).body),
        events: noChapterEvents,
        isAct: false,
      });
    }

    // Xác định nhóm mở mặc định khi không lọc
    const hasActiveAct = visibleActs.some((a) => a.status === "active");
    const recentEvents = activeEvents
      .filter((e) => chapterById.get(Number(e.chapter_id))?.deleted === 0)
      .sort((a, b) => {
        const chA = Number(chapterById.get(Number(a.chapter_id)).number);
        const chB = Number(chapterById.get(Number(b.chapter_id)).number);
        if (chB !== chA) return chB - chA;
        const dA = a.story_day ?? -Infinity;
        const dB = b.story_day ?? -Infinity;
        if (dB !== dA) return dB - dA;
        return Number(b.id) - Number(a.id);
      })
      .slice(0, 4);
    const newestGroup =
      groupDefs.find((g) => g.events.includes(recentEvents[0])) || groupDefs[groupDefs.length - 1];
    const newestGroupKey = newestGroup ? newestGroup.key : null;

    const isGroupOpen = (g, filteredCount) => {
      if (isFiltering) return filteredCount > 0;
      if (_bnOpenGroups.has(g.key)) return _bnOpenGroups.get(g.key);
      if (visibleActs.length === 0) return g.key === "no-act" || g.key === newestGroupKey;
      if (hasActiveAct) return Boolean(g.isActive);
      return g.key === newestGroupKey && !g.isDigested;
    };

    // Sự kiện có thể đang nằm trong hồi gập hoặc bị bộ lọc giấu.
    const goToEvent = (ev) => {
      if (!matchesFilter(ev)) clearFilters();
      _bnOpenGroups.set(groupDefs.find((g) => g.events.includes(ev)).key, true);
      _bnOpenEvents.add(Number(ev.id));
      renderContents();
      const head = document.getElementById(`ev-${ev.id}-h`);
      head.focus({ preventScroll: true });
      head.scrollIntoView({ block: "center" });
    };

    if (activeEvents.length === 0) {
      const m = _bnMsg("bn_empty");
      mainCol.appendChild(_uiRenderEmpty({
        picture: "moon",
        title: m.title,
        body: m.body,
        buttonLabel: m.button,
        onButton: () => headAddBtn.click(),
      }));
    } else {
      const listWrap = document.createElement("div");
      listWrap.className = "bn-groups";
      for (const g of groupDefs) {
        const filtered = g.events.filter(matchesFilter);
        const canOpen = !isFiltering || filtered.length > 0;
        const open = isGroupOpen(g, filtered.length);

        const box = document.createElement("section");
        box.className = "act";
        box.dataset.bnGroup = g.key;

        const head = document.createElement(canOpen ? "button" : "div");
        head.className = `act-h${g.isAct ? "" : " is-plain"}`;
        head.id = `bn-g-${g.key}`;
        if (g.isAct) {
          const img = document.createElement("img");
          img.alt = "";
          img.dataset.act = String(g.act.act_number);
          head.appendChild(img);
        }
        const words = document.createElement("span");
        words.className = "act-w";
        const name = document.createElement("span");
        name.className = "act-t";
        name.textContent = g.title(g.events);
        const note = document.createElement("span");
        note.className = "act-n";
        note.textContent = g.summary(filtered);
        if (g.isActive) {
          const now = document.createElement("em");
          now.textContent = "Đang viết";
          note.append(isFiltering && filtered.length === 0 ? " " : " · ", now);
        }
        words.append(name, note);
        head.appendChild(words);
        box.appendChild(head);

        if (canOpen) {
          const body = document.createElement("div");
          body.className = "bn-g-b";
          body.hidden = !open;
          // Nhóm khép thì chưa dựng nội dung.
          const buildGroupBody = () => {
            if (g.isDigested) {
              const p = document.createElement("p");
              p.className = "small bn-digested-note";
              p.textContent = _bnMsg("bn_tag_digested").body;
              body.appendChild(p);
            }
            if (filtered.length === 0) {
              const p = document.createElement("p");
              p.className = "small";
              p.textContent = countText(filtered);
              body.appendChild(p);
            } else {
              body.appendChild(buildDaysListNode(filtered, g.isActive && !isFiltering));
            }
          };
          if (open) buildGroupBody();
          head.type = "button";
          head.setAttribute("aria-expanded", String(open));
          head.appendChild(_bnIcon("i-down", "ic ic-sm chev"));
          head.addEventListener("click", () => {
            const nowOpen = body.hidden;
            body.hidden = !nowOpen;
            head.setAttribute("aria-expanded", String(nowOpen));
            if (!isFiltering) _bnOpenGroups.set(g.key, nowOpen);
            if (nowOpen && body.childNodes.length === 0) buildGroupBody();
          });
          box.appendChild(body);
        }
        listWrap.appendChild(box);
      }
      mainCol.appendChild(listWrap);
    }

    // Dòng gập Ngày truyện của các chương và mốc lịch
    const footWrap = document.createElement("div");
    footWrap.className = "srows bn-foot-wrap";
    const bwIds = new Set(backwardList.map((b) => Number(b.chapter_id)));

    const buildDaysTable = (chaps) => {
      const wrap = document.createElement("div");
      wrap.className = "tbl-wrap";
      const tbl = document.createElement("table");
      tbl.className = "tbl";
      const thead = document.createElement("thead");
      const hTr = document.createElement("tr");
      for (const h of ["Chương", "Ngày truyện", "Ngày lịch"]) {
        const th = document.createElement("th");
        th.textContent = h;
        hTr.appendChild(th);
      }
      thead.appendChild(hTr);
      tbl.appendChild(thead);
      const tbody = document.createElement("tbody");
      for (const ch of chaps) {
        const tr = document.createElement("tr");
        const tdC = document.createElement("td");
        const link = document.createElement("button");
        link.type = "button";
        link.className = "link";
        link.textContent = `Chương ${ch.number}`;
        link.addEventListener("click", () => navigateTo(`#/chapters/${ch.id}/edit`));
        tdC.appendChild(link);

        const tdD = document.createElement("td");
        const s = ch.story_day_start;
        const e = ch.story_day_end;
        const dText = s === null || s === undefined
          ? _bnMsg("bn_days_none").title
          : (e !== null && e !== undefined && Number(e) !== Number(s) ? `${s}–${e}` : String(s));
        tdD.appendChild(document.createTextNode(dText));
        if (bwIds.has(Number(ch.id))) {
          tdD.appendChild(document.createTextNode(" "));
          const bwTag = document.createElement("span");
          bwTag.className = "lvl observe";
          bwTag.textContent = _bnMsg("bn_days_backward").title;
          tdD.appendChild(bwTag);
        }

        const tdCal = document.createElement("td");
        tdCal.textContent = s !== null && s !== undefined ? _bnFormatCalendarDateFromProfile(s, profileData) : "";

        tr.appendChild(tdC);
        tr.appendChild(tdD);
        tr.appendChild(tdCal);
        tbody.appendChild(tr);
      }
      tbl.appendChild(tbody);
      wrap.appendChild(tbl);
      return wrap;
    };

    const daysBody = document.createElement("div");
    const buildDaysPanelContent = () => {
      daysBody.replaceChildren();
      if (activeChapters.length > 30) {
        const recentP = document.createElement("p");
        recentP.className = "small";
        recentP.textContent = _bnMsg("bn_recent_chapters").title;
        daysBody.appendChild(recentP);
        daysBody.appendChild(buildDaysTable(activeChapters.slice(-12)));

        const subWrap = document.createElement("div");
        subWrap.className = "srows bn-gap-top";
        const groups = [];
        for (const act of visibleActs) {
          const cs = activeChapters.filter((c) => chapterActById.get(Number(c.id)) === Number(act.id));
          if (cs.length > 0) groups.push({ key: `d-act-${act.id}`, title: _uiUnitTitle("act", act.act_number, act.title), chaps: cs });
        }
        const loose = activeChapters.filter((c) => {
          const aid = chapterActById.get(Number(c.id));
          return aid === undefined || aid === null || !visibleActIds.has(aid);
        });
        if (loose.length > 0) groups.push({ key: "d-loose", title: _bnMsg("bn_group_no_act").title, chaps: loose });
        for (const dg of groups) {
          const isOpen = Boolean(_bnDayActOpen.get(dg.key));
          const holder = document.createElement("div");
          if (isOpen) holder.appendChild(buildDaysTable(dg.chaps));
          subWrap.appendChild(_uiRenderCollapsible({
            title: dg.title,
            summary: `${dg.chaps.length} chương`,
            bodyNode: holder,
            open: isOpen,
            onToggle: (open) => {
              _bnDayActOpen.set(dg.key, open);
              if (open && holder.childNodes.length === 0) holder.appendChild(buildDaysTable(dg.chaps));
            },
          }));
        }
        daysBody.appendChild(subWrap);
      } else if (activeChapters.length > 0) {
        daysBody.appendChild(buildDaysTable(activeChapters));
      }

      const noteP = document.createElement("p");
      noteP.className = "small bn-gap-top";
      noteP.textContent = _bnMsg("bn_days_note").title;
      daysBody.appendChild(noteP);

      const mkH = document.createElement("div");
      mkH.className = "sub-h";
      mkH.appendChild(document.createTextNode("Mốc lịch "));
      mkH.appendChild(_bnInfoBtn("bn_mark", "Mốc lịch"));
      daysBody.appendChild(mkH);

      const openMarkDialog = (existing, trigger) => _bnOpenMarkDialog({
        bookId: selectedBook.id,
        existing,
        marksList,
        trigger,
        onSaved: reloadAll,
        isStale,
      });
      const addText = (parent, tag, text) => {
        const el = document.createElement(tag);
        el.textContent = text;
        parent.appendChild(el);
      };
      for (const mk of marksList) {
        const row = document.createElement("div");
        row.className = "hrow bn-foot-row";
        const words = document.createElement("span");
        addText(words, "b", mk.label);
        const dayText = _bnMsg("bn_day_label", { d: mk.story_day }).title;
        addText(words, "small", mk.story_date_text ? `${dayText}, ${mk.story_date_text}` : dayText);
        const acts = document.createElement("span");
        acts.className = "ev-r";
        const editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.className = "btn btn-sm";
        editBtn.id = `bn-mk-${mk.id}-edit`;
        editBtn.textContent = "Sửa nhãn";
        editBtn.addEventListener("click", () => openMarkDialog(mk, editBtn));
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn btn-sm btn-quiet";
        delBtn.id = `bn-mk-${mk.id}-del`;
        delBtn.textContent = "Xóa mốc…";
        delBtn.addEventListener("click", _plotAction(`mk-del-${mk.id}`, async () => {
          const t = _bnMsg("bn_mark_purge_title", { d: mk.story_day });
          const b = _bnMsg("bn_mark_purge_body", { label: mk.label });
          const ok = await _uiConfirm({
            title: t.title,
            body: `${b.title} ${b.body}`.trim(),
            confirmLabel: "Xóa mốc",
            danger: true,
            dangerIcon: "i-trash",
            trigger: delBtn,
          });
          if (!ok || isStale()) return;
          await callApi(`/api/calendar_marks/${mk.id}/purge`, { method: "POST" });
          showToast(_bnMsg("bn_mark_deleted", { d: mk.story_day }).title);
          await reloadAll();
        }));
        acts.appendChild(editBtn);
        acts.appendChild(delBtn);
        row.appendChild(words);
        row.appendChild(acts);
        daysBody.appendChild(row);
      }
      const addBtn = document.createElement("button");
      addBtn.type = "button";
      addBtn.className = "btn btn-sm bn-gap-top";
      addBtn.id = "bn-mk-add";
      addBtn.textContent = "Thêm mốc";
      addBtn.addEventListener("click", () => openMarkDialog(null, addBtn));
      daysBody.appendChild(addBtn);
    };

    if (_bnDaysExpanded) buildDaysPanelContent();
    const addFootRow = (id, row) => {
      row.querySelector(".srow-h").id = id;
      footWrap.appendChild(row);
    };
    addFootRow("bn-days-h", _uiRenderCollapsible({
      title: _bnMsg("bn_days_title").title,
      summary: `${activeChapters.length} chương, ${marksList.length} mốc`,
      bodyNode: daysBody,
      open: _bnDaysExpanded,
      onToggle: (open) => {
        _bnDaysExpanded = open;
        if (open && daysBody.childNodes.length === 0) buildDaysPanelContent();
      },
    }));

    // Thùng rác (ẩn khi rỗng)
    if (trashedEvents.length > 0) {
      const trashBody = document.createElement("div");
      for (const ev of trashedEvents) {
        const evId = Number(ev.id);
        const hr = document.createElement("div");
        hr.className = "hrow bn-foot-row";
        const left = document.createElement("span");
        const b = document.createElement("b");
        const evText = ev.content_display ?? cleanPlotDisplayText(ev.content || "", lookupMaps);
        b.textContent = evText;
        left.appendChild(b);

        const ch = ev.chapter_id !== null && ev.chapter_id !== undefined ? chapterById.get(Number(ev.chapter_id)) : null;
        const dateText = _bnFormatShortDate(ev.deleted_at);
        let subText = "";
        if (ch && dateText) subText = _bnMsg("bn_trash_row", { n: ch.number, date: dateText }).title;
        else if (ch) subText = _bnMsg("bn_trash_chapter", { n: ch.number }).title;
        else if (dateText) subText = _bnMsg("bn_trash_date", { date: dateText }).title;
        if (subText) {
          const sm = document.createElement("small");
          sm.textContent = subText;
          left.appendChild(sm);
        }

        const rActs = document.createElement("span");
        rActs.className = "ev-r";
        const resBtn = document.createElement("button");
        resBtn.type = "button";
        resBtn.className = "btn btn-sm";
        resBtn.id = `ev-${evId}-restore`;
        resBtn.textContent = "Lấy lại";
        resBtn.addEventListener("click", _plotAction(`ev-restore-${evId}`, async () => {
          await callApi(`/api/story_events/${evId}/undelete`, { method: "POST" });
          showToast(_bnMsg("bn_restored").title);
          await reloadAll();
        }));
        const purgeBtn = document.createElement("button");
        purgeBtn.type = "button";
        purgeBtn.className = "btn btn-sm btn-quiet";
        purgeBtn.id = `ev-${evId}-purge`;
        purgeBtn.textContent = "Xóa hẳn…";
        purgeBtn.addEventListener("click", _plotAction(`ev-purge-${evId}`, async () => {
          const t = _bnMsg("bn_purge_title", { text: _bnShortText(evText, 60) });
          const pb = _bnMsg("bn_purge_body");
          const ok = await _uiConfirm({
            title: t.title,
            body: `${pb.title} ${pb.body}`.trim(),
            confirmLabel: "Xóa hẳn",
            danger: true,
            dangerIcon: "i-trash",
            trigger: purgeBtn,
          });
          if (!ok) return;
          await callApi(`/api/story_events/${evId}/purge`, { method: "POST" });
          showToast(_bnMsg("bn_purged").title);
          await reloadAll();
        }));
        rActs.appendChild(resBtn);
        rActs.appendChild(purgeBtn);
        hr.appendChild(left);
        hr.appendChild(rActs);
        trashBody.appendChild(hr);
      }
      addFootRow("bn-trash-h", _uiRenderCollapsible({
        title: `Thùng rác (${trashedEvents.length})`,
        summary: "Sự kiện đã bỏ, không còn gửi cho AI",
        bodyNode: trashBody,
        open: _bnTrashExpanded,
        onToggle: (open) => { _bnTrashExpanded = open; },
      }));
    }
    mainCol.appendChild(footWrap);

    // Thẻ bên phải: Ranh giới của chương sắp viết
    const side = document.createElement("aside");
    side.className = "bn-side";
    const card = document.createElement("section");
    card.className = "card";
    const cardH = document.createElement("div");
    cardH.className = "card-h";
    const cardT = document.createElement("h2");
    cardT.className = "card-t";
    cardT.textContent = _bnMsg("bn_bound_title", { next: nextCh }).title;
    cardH.appendChild(cardT);
    cardH.appendChild(_bnInfoBtn("bn_bound", "Ranh giới của chương"));
    card.appendChild(cardH);

    const cardB = document.createElement("div");
    cardB.className = "card-b";
    const boundItems = [];

    // 1. Cần đón tiếp
    if (chapterPlanErr) {
      boundItems.push({
        icon: "i-arrow",
        label: _bnMsg("bn_bound_follow").title,
        text: _bnMsg("er_load_failed", { what: "dàn ý chương trước" }).title,
      });
    } else if (chapterPlanData) {
      const outlineObj =
        chapterPlanData.outline_json && typeof chapterPlanData.outline_json === "object"
          ? chapterPlanData.outline_json
          : null;
      const briefObj =
        chapterPlanData.brief_json && typeof chapterPlanData.brief_json === "object"
          ? chapterPlanData.brief_json
          : null;
      const rawEnds =
        (outlineObj && outlineObj.ends_on && typeof outlineObj.ends_on.text === "string" && outlineObj.ends_on.text) ||
        (briefObj && briefObj.ends_on && typeof briefObj.ends_on.text === "string" && briefObj.ends_on.text) ||
        (chapterPlanData.ends_on && typeof chapterPlanData.ends_on.text === "string" && chapterPlanData.ends_on.text) ||
        "";
      const endsText = rawEnds ? cleanPlotDisplayText(rawEnds, lookupMaps) : "";
      if (endsText) {
        boundItems.push({
          icon: "i-arrow",
          label: _bnMsg("bn_bound_follow").title,
          text: `Chương ${writtenMax} kết ở: ${endsText}`,
        });
      }
    }

    // 2. Theo kế hoạch
    if (plotUnitsErr) {
      boundItems.push({
        icon: "i-route",
        label: _bnMsg("bn_bound_plan").title,
        text: _bnMsg("er_load_failed", { what: "kế hoạch hồi" }).title,
      });
    } else {
      let matchedStage = null;
      const openActs = plotUnitsList.filter((u) => u.level === "act" && u.status !== "closed");
      for (const act of openActs) {
        const items = Array.isArray(act.stage_items) ? act.stage_items : [];
        items.forEach((st, idx) => {
          if (
            !matchedStage &&
            st.from_chapter_number != null &&
            st.to_chapter_number != null &&
            Number(st.from_chapter_number) <= nextCh &&
            nextCh <= Number(st.to_chapter_number)
          ) {
            matchedStage = { act, st, idx: idx + 1 };
          }
        });
      }
      if (!matchedStage) {
        const activeAct = openActs.find((a) => a.status === "active");
        if (activeAct && Array.isArray(activeAct.stage_items)) {
          activeAct.stage_items.forEach((st, idx) => {
            if (!matchedStage && (st.state === "current" || st.state === "waiting")) {
              matchedStage = { act: activeAct, st, idx: idx + 1 };
            }
          });
        }
      }
      if (matchedStage) {
        boundItems.push({
          icon: "i-route",
          label: _bnMsg("bn_bound_plan").title,
          text: _bnMsg("bn_bound_stage", {
            i: matchedStage.idx,
            n: matchedStage.act.act_number || "",
            title: cleanPlotDisplayText(matchedStage.st.title || matchedStage.st.line || "", lookupMaps),
          }).title,
          onClick: () => navigateTo("#/world/plot_units"),
        });
      }
    }

    // 3. Chưa được xảy ra
    if (foreshadowsErr) {
      boundItems.push({
        icon: "i-ban",
        label: _bnMsg("bn_bound_not_yet").title,
        text: _bnMsg("er_load_failed", { what: "cổng mạch ngầm" }).title,
      });
    } else {
      const gated = [];
      for (const fs of foreshadowsList) {
        if (fs.deleted !== 0 || (fs.status !== "open" && fs.status !== "partially")) continue;
        const afterAct = fs.after_plot_unit_id != null ? actById.get(Number(fs.after_plot_unit_id)) : null;
        const gateActWaiting = Boolean(afterAct && afterAct.status === "planned");
        const gateChWaiting =
          fs.earliest_chapter_number != null && Number(fs.earliest_chapter_number) > nextCh;
        if (!gateActWaiting && !gateChWaiting) continue;
        const title = fs.label
          ? cleanPlotDisplayText(fs.label, lookupMaps)
          : "Một mục mạch ngầm";
        gated.push({
          weightRank: fs.weight === "major" ? 0 : 1,
          text: gateActWaiting
            ? _bnMsg("bn_bound_gate_act", { title, n: afterAct.act_number || "" }).title
            : _bnMsg("bn_bound_gate_chapter", { title, c: Number(fs.earliest_chapter_number) }).title,
        });
      }
      gated.sort((a, b) => a.weightRank - b.weightRank);
      if (gated.length > 0) {
        const shown = gated.slice(0, 3);
        const extra = gated.length - shown.length;
        boundItems.push({
          icon: "i-ban",
          label: _bnMsg("bn_bound_not_yet").title,
          text: shown.map((g) => g.text).join(" "),
          moreText: extra > 0 ? _bnMsg("bn_bound_gate_more", { k: extra }).title : "",
          onClick: () => navigateTo("#/world/foreshadows"),
        });
      }
    }

    if (boundItems.length === 0) {
      const m = _bnMsg("bn_bound_none", { next: nextCh });
      const p = document.createElement("p");
      p.className = "small";
      p.textContent = `${m.title} ${m.body}`.trim();
      cardB.appendChild(p);
    } else {
      const ul = document.createElement("ul");
      ul.className = "bound";
      for (const bi of boundItems) {
        const li = document.createElement("li");
        li.appendChild(_bnIcon(bi.icon, "ic"));
        const right = document.createElement("span");
        const b = document.createElement("b");
        b.textContent = bi.label;
        right.appendChild(b);
        if (bi.onClick) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "link bn-bound-link";
          btn.textContent = bi.text;
          btn.addEventListener("click", bi.onClick);
          right.appendChild(btn);
          if (bi.moreText) {
            const moreBtn = document.createElement("button");
            moreBtn.type = "button";
            moreBtn.className = "link bound-more";
            moreBtn.textContent = bi.moreText;
            moreBtn.addEventListener("click", bi.onClick);
            right.appendChild(moreBtn);
          }
        } else {
          right.appendChild(document.createTextNode(bi.text));
        }
        li.appendChild(right);
        ul.appendChild(li);
      }
      cardB.appendChild(ul);
    }

    // Bốn sự kiện gần nhất
    if (recentEvents.length > 0) {
      const rH = document.createElement("div");
      rH.className = "sub-h bn-recent-h";
      rH.textContent = _bnMsg("bn_recent").title;
      cardB.appendChild(rH);
      const ol = document.createElement("ol");
      ol.className = "recent";
      for (const re of recentEvents) {
        const li = document.createElement("li");
        const link = document.createElement("button");
        link.type = "button";
        link.className = "link";
        link.id = `bn-recent-${re.id}`;
        link.textContent = eventText(re);
        link.addEventListener("click", () => goToEvent(re));
        li.appendChild(link);
        const sm = document.createElement("small");
        const parts = [];
        if (re.story_day != null) parts.push(`ngày ${re.story_day}`);
        parts.push(`chương ${chapterOf(re).number}`);
        sm.textContent = parts.join(" · ");
        li.appendChild(sm);
        ol.appendChild(li);
      }
      cardB.appendChild(ol);
    }

    card.appendChild(cardB);
    side.appendChild(card);

    bnGrid.appendChild(mainCol);
    bnGrid.appendChild(side);
    pad.appendChild(bnGrid);
    restoreFocus();
    focusNearby();
  };

  if (typeof _worldRegisterDirtyGuard === "function") {
    _worldRegisterDirtyGuard(
      () => Boolean(_bnActiveDirtyCheck && _bnActiveDirtyCheck.isDirty()),
      () => _bnActiveDirtyCheck.label
    );
  }
  renderContents();
  if (isStale()) return;
  container.replaceChildren(screen);
}
