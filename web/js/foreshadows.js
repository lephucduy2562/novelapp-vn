/* ==========================================================================
   foreshadows.js — Khu Cốt truyện › Mạch ngầm (#/world/foreshadows)
   ========================================================================== */

const FORESHADOW_STATUS_OPTIONS = [
  { value: "open", label: "Đang mở" },
  { value: "partially", label: "Giải một phần" },
  { value: "resolved", label: "Đã giải" },
  { value: "dropped", label: "Đã bỏ" },
];

const FORESHADOW_KIND_OPTIONS = [
  { value: "setup", label: "Phục bút" },
  { value: "question", label: "Câu hỏi mở" },
  { value: "consequence", label: "Hậu quả phải thấy" },
];

const FORESHADOW_WEIGHT_OPTIONS = [
  { value: "minor", label: "Phụ" },
  { value: "major", label: "Chính" },
];

const FORESHADOW_EVENT_ACTION_OPTIONS = [
  { value: "plant", label: "Gieo" },
  { value: "hint", label: "Gợi" },
  { value: "mention", label: "Nhắc" },
  { value: "partial", label: "Giải một phần" },
  { value: "payoff", label: "Giải" },
];

const FORESHADOW_EVENT_ACTION_LABELS = {
  plant: "Gieo",
  hint: "Gợi",
  mention: "Nhắc",
  partial: "Giải một phần",
  payoff: "Giải",
  drop: "Bỏ",
};

const FORESHADOW_EVENT_SOURCE_KEYS = {
  author: "mn_touch_src_author",
  outline: "mn_touch_src_outline",
  ai: "mn_touch_src_ai",
  code: "mn_touch_src_code",
};

const FORESHADOW_PLANT_MODE_OPTIONS = [
  { value: "parallel_scene", label: "Sự kiện song song" },
  { value: "passing_detail", label: "Chi tiết lướt qua" },
  { value: "odd_behavior", label: "Cư xử lệch" },
  { value: "third_party", label: "Lời người thứ ba" },
  { value: "unexplained_effect", label: "Hậu quả chưa rõ nguyên nhân" },
  { value: "misread", label: "Hiểu sai" },
];

const FORESHADOW_PAYOFF_MODE_OPTIONS = [
  { value: "recontext", label: "Nhìn lại" },
  { value: "confession", label: "Thú nhận" },
  { value: "evidence", label: "Vật chứng" },
  { value: "overheard", label: "Nghe lỏm" },
  { value: "flashback", label: "Hồi tưởng" },
  { value: "caught", label: "Bắt gặp" },
];

const _MN_FILTERS = [
  { id: "all", label: "Tất cả" },
  { id: "foreshadow", label: "Phục bút" },
  { id: "secret", label: "Bí mật" },
  { id: "misunderstanding", label: "Hiểu lầm" },
  { id: "question", label: "Câu hỏi và hậu quả" },
];

const _MN_PLANT_ACTIONS = new Set(["plant", "hint", "mention"]);
const _MN_TOUCH_INITIAL_LIMIT = 8;
const _MN_BALANCE_MAX_DOTS = 5;
const _MN_BALANCE_OPEN_ACTS = 4;
const _MN_ROW_MAX_DOTS = 6;

let _mnLoadGen = 0;
let _mnActiveFilter = "all";
let _mnExpandedIds = new Set();
let _mnExpandedTouchMoreIds = new Set();
let _mnRestExpanded = false;
let _mnBalanceExpanded = null;
let _mnActiveDirtyCheck = null;

if (typeof _uiRegisterBookChangeCleanup === "function") {
  _uiRegisterBookChangeCleanup(() => {
    _mnActiveFilter = "all";
    _mnExpandedIds = new Set();
    _mnExpandedTouchMoreIds = new Set();
    _mnRestExpanded = false;
    _mnBalanceExpanded = null;
    _mnActiveDirtyCheck = null;
  });
}

function _mnMsg(key, params = null, fallback = "") {
  if (typeof _uiGetMessage === "function") {
    const m = _uiGetMessage(key, params);
    if (m && m.title) return m;
  }
  return { title: fallback || key, body: "", button: "" };
}

function _mnIcon(symbolId, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") return _uiCreateIcon(symbolId, cls);
  const s = document.createElement("span");
  s.className = cls;
  s.setAttribute("aria-hidden", "true");
  return s;
}

function _mnInfoBtn(key, fallback) {
  if (typeof _uiCreateInfoButton === "function") return _uiCreateInfoButton(key, fallback);
  const b = document.createElement("button");
  b.type = "button";
  b.className = "i-btn";
  b.setAttribute("data-info", key);
  b.textContent = "i";
  return b;
}

function _mnOptLabel(options, value) {
  const found = options.find((opt) => opt.value === value);
  return found ? found.label : "";
}

function _mnShortText(text, maxLen = 48) {
  const str = String(text || "").trim();
  const chars = Array.from(str);
  return chars.length <= maxLen ? str : `${chars.slice(0, maxLen).join("")}…`;
}

function _mnFormatShortDate(isoStr) {
  if (typeof _worldFormatShortDateVi === "function") return _worldFormatShortDateVi(isoStr);
  if (!isoStr || typeof isoStr !== "string") return "";
  const m = isoStr.match(/^\d{4}-(\d{2})-(\d{2})/);
  return m ? `${Number(m[2])}/${Number(m[1])}` : "";
}

function _mnDisplayTitle(fs, lookupMaps) {
  const raw = fs.label || _mnShortText(fs.content, 56);
  return cleanPlotDisplayText(raw, lookupMaps) || "Mục mạch ngầm";
}

function _mnFormatChapterListPhrase(nums) {
  const unique = Array.from(new Set((nums || []).map(Number).filter((n) => Number.isFinite(n) && n >= 1))).sort((a, b) => a - b);
  if (unique.length === 0) return "";
  if (unique.length === 1) return `chương ${unique[0]}`;
  if (unique.length === 2) return `chương ${unique[0]} và chương ${unique[1]}`;
  return `chương ${unique.slice(0, -1).join(", ")} và ${unique[unique.length - 1]}`;
}

function _mnFieldError(slot, msg) {
  slot.replaceChildren();
  if (!msg) return;
  const err = document.createElement("div");
  err.className = "f-error";
  err.setAttribute("role", "alert");
  err.appendChild(_mnIcon("i-warn", "ic ic-sm"));
  const text = [msg.title, msg.body].filter(Boolean).join(" ");
  err.appendChild(document.createTextNode(text));
  slot.appendChild(err);
}

function _mnShowDialogApiError(slot, err, field, onRetry) {
  slot.replaceChildren();
  if (typeof _uiShowInlineError === "function") {
    _uiShowInlineError(slot, err, "save_failed", { field }, { onAction: onRetry });
    return;
  }
  const text =
    (err && (err.detail || err.message)) ||
    _mnMsg("save_failed", { field }).title;
  _mnFieldError(slot, { title: text, body: "" });
}

function _mnQuoteToggle(quoteText) {
  const wrap = document.createElement("div");
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-quiet btn-sm quote-toggle";
  btn.setAttribute("aria-expanded", "false");
  btn.appendChild(_mnIcon("i-quote", "ic ic-sm"));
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

function _mnMakeKv(rows) {
  const dl = document.createElement("dl");
  dl.className = "kv";
  for (const [label, infoKey, valueNode] of rows) {
    const dt = document.createElement("dt");
    dt.appendChild(document.createTextNode(label));
    if (infoKey) {
      dt.appendChild(document.createTextNode(" "));
      dt.appendChild(_mnInfoBtn(infoKey, label));
    }
    const dd = document.createElement("dd");
    if (typeof valueNode === "string") {
      if (valueNode) {
        dd.textContent = valueNode;
      } else {
        const em = document.createElement("span");
        em.className = "muted";
        em.textContent = "Chưa ghi";
        dd.appendChild(em);
      }
    } else if (valueNode) {
      dd.appendChild(valueNode);
    }
    dl.appendChild(dt);
    dl.appendChild(dd);
  }
  return dl;
}

function _mnMatchesFilter(item, filterId) {
  if (filterId === "all") return true;
  if (item.isFactOnly) {
    if (filterId === "secret") return item.isSecret;
    if (filterId === "misunderstanding") return item.hasMisbelief;
    return false;
  }
  const fs = item.fs;
  if (filterId === "foreshadow") return fs.kind === "setup";
  if (filterId === "question") return fs.kind === "question" || fs.kind === "consequence";
  if (filterId === "secret") return item.linkedIsSecret;
  if (filterId === "misunderstanding") return item.linkedHasMisbelief;
  return true;
}

/** Đếm lần gieo và lần giải tới chương đang viết. Lần gieo chỉ tính khi có câu trong chương, như máy chủ đếm. */
function _mnCountTouches(fs, nextCh) {
  const past = (fs.touches || []).filter((t) => Number(t.chapter_number) < nextCh);
  return {
    planted: past.filter(_mnIsCountedPlant).length,
    resolved: past.filter((t) => t.action === "partial" || t.action === "payoff").length,
  };
}

function _mnIsCountedPlant(t) {
  return (t.action === "plant" || t.action === "hint") && String(t.quote || "") !== "";
}

/** Chấm đặc là lần gieo, chấm rỗng là lần giải. Nhiều quá thì một chấm kèm số. */
function _mnBuildDots(planted, resolved, max) {
  const dots = document.createElement("span");
  dots.className = "mn-dots";
  dots.setAttribute("role", "img");
  dots.setAttribute("aria-label", `gieo ${planted}, giải ${resolved}`);
  for (const [count, cls] of [[planted, "o"], [resolved, ""]]) {
    for (let i = 0; i < (count > max ? 1 : count); i += 1) {
      const dot = document.createElement("i");
      dot.className = cls;
      dots.appendChild(dot);
    }
    if (count > max) dots.appendChild(document.createTextNode(`×${count}`));
  }
  return dots;
}

function _mnParseOptionalPositiveInt(raw, fieldLabel) {
  const s = String(raw || "").trim();
  if (s === "") return { ok: true, value: null };
  if (!/^\d+$/.test(s)) {
    return { ok: false, msg: _mnMsg("mn_num_invalid", { field: fieldLabel }) };
  }
  const n = parseInt(s, 10);
  if (!Number.isSafeInteger(n) || n < 1) {
    return { ok: false, msg: _mnMsg("mn_num_invalid", { field: fieldLabel }) };
  }
  return { ok: true, value: n };
}

function _mnIsWrittenChapter(ch) {
  if (!ch || ch.deleted !== 0) return false;
  return ch.current_chapter_version_id !== null && ch.current_chapter_version_id !== undefined;
}

function _mnOpenAddEditDialog({
  bookId,
  existing,
  charactersList,
  factsList,
  actsList,
  lookupMaps,
  trigger,
  onSaved,
  isStale,
}) {
  const isEdit = Boolean(existing);
  const origContentDisplay = isEdit ? cleanPlotDisplayText(existing.content || "", lookupMaps) : "";
  const origPayoffDisplay = isEdit ? cleanPlotDisplayText(existing.payoff_plan || "", lookupMaps) : "";

  const draft = {
    kind: isEdit ? existing.kind || "setup" : "setup",
    label: isEdit ? existing.label || "" : "",
    content: origContentDisplay,
    weight: isEdit ? existing.weight || "minor" : "minor",
    holder_character_id: isEdit && existing.holder_character_id ? String(existing.holder_character_id) : "",
    status: isEdit ? existing.status || "open" : "open",
    story_fact_id: isEdit && existing.story_fact_id ? String(existing.story_fact_id) : "",
    payoff_plan: origPayoffDisplay,
    long_running: isEdit ? Number(existing.long_running) === 1 : false,
    planted_chapter_number: isEdit && existing.planted_chapter_number != null ? String(existing.planted_chapter_number) : "",
    resolved_chapter_number: isEdit && existing.resolved_chapter_number != null ? String(existing.resolved_chapter_number) : "",
    earliest_chapter_number: isEdit && existing.earliest_chapter_number != null ? String(existing.earliest_chapter_number) : "",
    due_by_chapter_number: isEdit && existing.due_by_chapter_number != null ? String(existing.due_by_chapter_number) : "",
    remind_every: isEdit && existing.remind_every != null ? String(existing.remind_every) : "",
    nurture_min_plants: isEdit && existing.nurture_min_plants != null ? String(existing.nurture_min_plants) : "",
    nurture_min_chapters: isEdit && existing.nurture_min_chapters != null ? String(existing.nurture_min_chapters) : "",
    after_plot_unit_id: isEdit && existing.after_plot_unit_id != null ? String(existing.after_plot_unit_id) : "",
  };
  const initialSnapshot = JSON.stringify(draft);
  const isDirty = () => JSON.stringify(draft) !== initialSnapshot;
  let dialogOpen = true;
  let isSaving = false;
  const dirtyEntry = {
    isDirty: () => dialogOpen && isDirty(),
    label: isEdit ? "mục mạch ngầm" : "mục mạch ngầm mới",
  };
  _mnActiveDirtyCheck = dirtyEntry;
  const clearDirty = () => {
    if (_mnActiveDirtyCheck === dirtyEntry) _mnActiveDirtyCheck = null;
  };

  const body = document.createElement("div");
  body.className = "bn-dlg-stack";

  const makeLabel = (text, infoKey, htmlForId = null) => {
    const lbl = document.createElement(htmlForId ? "label" : "span");
    lbl.className = "f-label";
    if (htmlForId) lbl.setAttribute("for", htmlForId);
    lbl.appendChild(document.createTextNode(text));
    if (infoKey) lbl.appendChild(_mnInfoBtn(infoKey, text));
    return lbl;
  };

  // Loại
  const kindSeg = _uiRenderSegmented({
    label: "Loại",
    infoKey: "mn_type",
    options: FORESHADOW_KIND_OPTIONS,
    value: draft.kind,
    onChange: (v) => { draft.kind = v; },
  });
  body.appendChild(kindSeg);

  // Tên gọi
  const labelErr = document.createElement("div");
  const labelField = _uiRenderField({
    id: "mn-dlg-label",
    label: "Tên gọi",
    infoKey: "mn_name",
    value: draft.label,
    placeholder: "Gọi sao cho không lộ lời giải",
    cap: 200,
    onInput: (v) => { draft.label = v; labelErr.replaceChildren(); },
  });
  labelField.wrap.appendChild(labelErr);
  body.appendChild(labelField.wrap);

  // Nội dung thật
  const contentErr = document.createElement("div");
  const contentField = _uiRenderField({
    id: "mn-dlg-content",
    label: "Nội dung thật",
    infoKey: "mn_truth",
    multiline: true,
    value: draft.content,
    cap: 2000,
    onInput: (v) => { draft.content = v; contentErr.replaceChildren(); },
  });
  contentField.wrap.appendChild(contentErr);
  body.appendChild(contentField.wrap);

  // Mức + Người mang hậu quả
  const row1 = document.createElement("div");
  row1.className = "form-grid";
  row1.appendChild(_uiRenderSegmented({
    label: "Mức",
    infoKey: "mn_lvl",
    options: FORESHADOW_WEIGHT_OPTIONS,
    value: draft.weight,
    onChange: (v) => { draft.weight = v; },
  }));

  const bearerWrap = document.createElement("div");
  bearerWrap.className = "field";
  bearerWrap.appendChild(makeLabel("Người mang hậu quả", "mn_bearer", "mn-dlg-bearer"));
  const bearerSel = document.createElement("select");
  bearerSel.id = "mn-dlg-bearer";
  bearerSel.className = "input select";
  const noneBearer = document.createElement("option");
  noneBearer.value = "";
  noneBearer.textContent = "(Không ai)";
  bearerSel.appendChild(noneBearer);
  for (const ch of charactersList) {
    if (ch.deleted !== 0 && String(ch.id) !== draft.holder_character_id) continue;
    const opt = document.createElement("option");
    opt.value = String(ch.id);
    opt.textContent = ch.deleted === 1 ? `${ch.name} (đang ở thùng rác)` : ch.name;
    if (String(ch.id) === draft.holder_character_id) opt.selected = true;
    bearerSel.appendChild(opt);
  }
  bearerSel.addEventListener("change", () => { draft.holder_character_id = bearerSel.value; });
  bearerWrap.appendChild(bearerSel);
  row1.appendChild(bearerWrap);
  body.appendChild(row1);

  // Trạng thái (khi sửa)
  if (isEdit) {
    body.appendChild(_uiRenderSegmented({
      label: "Trạng thái",
      infoKey: "mn_status",
      options: FORESHADOW_STATUS_OPTIONS,
      value: draft.status,
      onChange: (v) => { draft.status = v; },
    }));
  }

  // Nối với sự thật
  const factWrap = document.createElement("div");
  factWrap.className = "field";
  factWrap.appendChild(makeLabel("Nối với sự thật", "mn_fact", "mn-dlg-fact"));
  const factSel = document.createElement("select");
  factSel.id = "mn-dlg-fact";
  factSel.className = "input select";
  const noFactOpt = document.createElement("option");
  noFactOpt.value = "";
  noFactOpt.textContent = "(Không nối)";
  factSel.appendChild(noFactOpt);
  for (const sf of factsList) {
    if (sf.deleted !== 0 && String(sf.id) !== draft.story_fact_id) continue;
    const opt = document.createElement("option");
    opt.value = String(sf.id);
    opt.textContent = sf.deleted === 1 ? `${sf.label} (đang ở thùng rác)` : sf.label;
    if (String(sf.id) === draft.story_fact_id) opt.selected = true;
    factSel.appendChild(opt);
  }
  factSel.addEventListener("change", () => { draft.story_fact_id = factSel.value; });
  factWrap.appendChild(factSel);
  body.appendChild(factWrap);

  // Lời giải dự kiến
  const payoffErr = document.createElement("div");
  const payoffField = _uiRenderField({
    id: "mn-dlg-payoff",
    label: "Lời giải dự kiến",
    infoKey: "mn_answer",
    multiline: true,
    value: draft.payoff_plan,
    cap: 2000,
    onInput: (v) => { draft.payoff_plan = v; payoffErr.replaceChildren(); },
  });
  payoffField.wrap.appendChild(payoffErr);
  body.appendChild(payoffField.wrap);

  // Chạy qua nhiều hồi
  const longFlags = document.createElement("div");
  longFlags.className = "flag-pair";
  longFlags.appendChild(_uiRenderSwitch({
    label: "Chạy qua nhiều hồi",
    checked: draft.long_running,
    onChange: (checked) => { draft.long_running = checked; },
  }));
  longFlags.appendChild(_mnInfoBtn("mn_long", "Chạy qua nhiều hồi"));
  body.appendChild(longFlags);

  // Nâng cao: chương, cổng và luật nuôi
  const advGrid = document.createElement("div");
  advGrid.className = "form-grid";
  const advErrSlots = {};
  const advInputs = {};
  const advSpecs = [
    ["planted_chapter_number", "Chương gieo", "mn_planted", "Để trống nếu không cần"],
    ["resolved_chapter_number", "Chương giải", "mn_resolved", "Để trống nếu không cần"],
    ["earliest_chapter_number", "Không giải trước chương", "mn_gate", "Để trống nếu không cần"],
    ["due_by_chapter_number", "Nên giải trước chương", "mn_due", "Để trống nếu không cần"],
    ["remind_every", "Nhắc mỗi mấy chương", "mn_every", "Mặc định theo mức"],
    ["nurture_min_plants", "Gieo ít nhất mấy lần", "mn_min", "Mặc định theo mức"],
    ["nurture_min_chapters", "Nuôi ít nhất mấy chương", "mn_feed", "Mặc định theo mức"],
  ];
  for (const [key, label, infoKey, ph] of advSpecs) {
    const fld = document.createElement("div");
    fld.className = "field";
    const fid = `mn-dlg-${key}`;
    fld.appendChild(makeLabel(label, infoKey, fid));
    const inp = document.createElement("input");
    inp.type = "text";
    inp.inputMode = "numeric";
    inp.id = fid;
    inp.className = "input";
    inp.placeholder = ph;
    inp.value = draft[key];
    const es = document.createElement("div");
    advErrSlots[key] = es;
    advInputs[key] = inp;
    inp.addEventListener("input", () => {
      draft[key] = inp.value;
      es.replaceChildren();
    });
    fld.appendChild(inp);
    fld.appendChild(es);
    advGrid.appendChild(fld);
  }

  const afterActWrap = document.createElement("div");
  afterActWrap.className = "field";
  afterActWrap.appendChild(makeLabel("Không giải trước khi mở hồi", "mn_after_act", "mn-dlg-after-act"));
  const afterActSel = document.createElement("select");
  afterActSel.id = "mn-dlg-after-act";
  afterActSel.className = "input select";
  const noActOpt = document.createElement("option");
  noActOpt.value = "";
  noActOpt.textContent = "(Không)";
  afterActSel.appendChild(noActOpt);
  for (const act of actsList) {
    const opt = document.createElement("option");
    opt.value = String(act.id);
    opt.textContent = _uiUnitTitle("act", act.act_number, act.title);
    if (String(act.id) === draft.after_plot_unit_id) opt.selected = true;
    afterActSel.appendChild(opt);
  }
  afterActSel.addEventListener("change", () => { draft.after_plot_unit_id = afterActSel.value; });
  afterActWrap.appendChild(afterActSel);
  advGrid.appendChild(afterActWrap);

  const advWrap = document.createElement("div");
  advWrap.className = "srows mn-adv-wrap";
  const advText = _mnMsg("mn_advanced");
  const advRow = _uiRenderCollapsible({ title: advText.title, summary: advText.body, bodyNode: advGrid });
  advWrap.appendChild(advRow);
  body.appendChild(advWrap);

  const generalErr = document.createElement("div");
  generalErr.className = "bn-dlg-err";
  body.appendChild(generalErr);

  const requestClose = async () => {
    if (isSaving) return;
    if (isDirty()) {
      const leave = await _worldConfirmDiscardUnsaved(isEdit ? "mục mạch ngầm" : "mục mạch ngầm mới");
      if (!leave) return;
    }
    dialogOpen = false;
    clearDirty();
    _uiCloseDialog(true, false);
  };

  let saveBtnRef = null;
  let cancelBtnRef = null;
  const actionKey = isEdit ? `fs-save-${existing.id}` : "fs-create";
  const doSave = _plotAction(actionKey, async () => {
    generalErr.replaceChildren();
    labelErr.replaceChildren();
    contentErr.replaceChildren();
    payoffErr.replaceChildren();
    for (const k of Object.keys(advErrSlots)) advErrSlots[k].replaceChildren();

    let firstBad = null;
    const labelTrim = draft.label.trim();
    if (Array.from(labelTrim).length > 200) {
      _mnFieldError(labelErr, _mnMsg("mn_label_long"));
      firstBad = firstBad || labelField.input;
    }
    const contentTrim = draft.content.trim();
    if (!contentTrim) {
      _mnFieldError(contentErr, _mnMsg("mn_content_empty"));
      firstBad = firstBad || contentField.input;
    } else if (Array.from(contentTrim).length > 2000) {
      _mnFieldError(contentErr, _mnMsg("mn_content_long"));
      firstBad = firstBad || contentField.input;
    }
    const payoffTrim = draft.payoff_plan.trim();
    if (Array.from(payoffTrim).length > 2000) {
      _mnFieldError(payoffErr, _mnMsg("mn_solution_long"));
      firstBad = firstBad || payoffField.input;
    }

    const parsedInts = {};
    for (const [key, label] of advSpecs) {
      const res = _mnParseOptionalPositiveInt(draft[key], label);
      if (!res.ok) {
        _mnFieldError(advErrSlots[key], res.msg);
        firstBad = firstBad || advInputs[key];
      } else {
        parsedInts[key] = res.value;
      }
    }
    if (
      parsedInts.planted_chapter_number !== null &&
      parsedInts.resolved_chapter_number !== null &&
      parsedInts.resolved_chapter_number < parsedInts.planted_chapter_number
    ) {
      _mnFieldError(advErrSlots.resolved_chapter_number, _mnMsg("mn_ch_order"));
      firstBad = firstBad || advInputs.resolved_chapter_number;
    }
    if (firstBad) {
      if (advGrid.contains(firstBad) && !advRow.classList.contains("is-open")) advRow.querySelector(".srow-h").click();
      if (typeof firstBad.focus === "function") firstBad.focus();
      return;
    }

    const payload = {
      label: labelTrim,
      kind: draft.kind,
      weight: draft.weight,
      status: draft.status,
      holder_character_id: draft.holder_character_id ? Number(draft.holder_character_id) : null,
      story_fact_id: draft.story_fact_id ? Number(draft.story_fact_id) : null,
      after_plot_unit_id: draft.after_plot_unit_id ? Number(draft.after_plot_unit_id) : null,
      long_running: draft.long_running ? 1 : 0,
      ...parsedInts,
    };
    if (!isEdit || contentTrim !== origContentDisplay) {
      payload.content = contentTrim;
    }
    if (!isEdit || payoffTrim !== origPayoffDisplay) {
      payload.payoff_plan = payoffTrim;
    }

    const ticket = _plotSaveTicket(draft);
    isSaving = true;
    const origTxt = saveBtnRef ? saveBtnRef.textContent : "Lưu mục";
    const unlock = _plotLockDialog(body, [cancelBtnRef, saveBtnRef]);
    if (saveBtnRef && !isEdit) saveBtnRef.textContent = _mnMsg("add_creating", null, "Đang tạo…").title;
    try {
      const saved = isEdit
        ? await callApi(`/api/foreshadows/${existing.id}`, { method: "PUT", body: payload, silentError: true })
        : await callApi(`/api/books/${bookId}/foreshadows`, { method: "POST", body: payload, silentError: true });
      const titleText = labelTrim || _mnShortText(contentTrim, 48);
      if (isEdit) {
        showToast(_mnMsg("mn_saved").title);
      } else {
        showToast(_mnMsg("mn_added", { title: titleText }).title);
      }
      if (!isStale() && dialogOpen && ticket(draft)) {
        dialogOpen = false;
        clearDirty();
        _uiCloseDialog(true, false);
      }
      await onSaved(saved, payload);
    } catch (err) {
      if (!isStale() && dialogOpen) {
        _mnShowDialogApiError(generalErr, err, "mục mạch ngầm", () => doSave());
      }
    } finally {
      isSaving = false;
      if (saveBtnRef) saveBtnRef.textContent = origTxt;
      unlock();
    }
  });

  const dlg = _uiOpenDialog({
    title: isEdit ? `Sửa mục: ${_mnDisplayTitle(existing, lookupMaps)}` : "Thêm mục mạch ngầm",
    infoKey: "mn_kind",
    infoName: "Các loại mạch ngầm",
    wide: true,
    bodyNode: body,
    trigger,
    initialFocus: labelField.input,
    onRequestClose: requestClose,
    onCancel: () => { dialogOpen = false; clearDirty(); },
    actions: [
      { label: "Thôi", onClick: requestClose },
      { label: "Lưu mục", primary: true, onClick: doSave },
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

function _mnOpenTouchDialog({ fs, writtenChapters, lookupMaps, trigger, onSaved, isStale }) {
  const defaultCh = writtenChapters[writtenChapters.length - 1];
  const draft = {
    chapter_id: defaultCh ? String(defaultCh.id) : "",
    action: "mention",
    mode: "",
    quote: "",
  };
  const initialSnapshot = JSON.stringify(draft);
  let dialogOpen = true;
  let isSaving = false;
  const dirtyEntry = {
    isDirty: () => dialogOpen && JSON.stringify(draft) !== initialSnapshot,
    label: "lần chạm mới",
  };
  _mnActiveDirtyCheck = dirtyEntry;
  const clearDirty = () => {
    if (_mnActiveDirtyCheck === dirtyEntry) _mnActiveDirtyCheck = null;
  };

  const body = document.createElement("div");
  body.className = "bn-dlg-stack";

  const makeLabel = (text, infoKey, htmlForId = null) => {
    const lbl = document.createElement(htmlForId ? "label" : "span");
    lbl.className = "f-label";
    if (htmlForId) lbl.setAttribute("for", htmlForId);
    lbl.appendChild(document.createTextNode(text));
    if (infoKey) lbl.appendChild(_mnInfoBtn(infoKey, text));
    return lbl;
  };

  const grid = document.createElement("div");
  grid.className = "form-grid";

  const chWrap = document.createElement("div");
  chWrap.className = "field";
  chWrap.appendChild(makeLabel("Ở chương", "tc_chapter", "mn-tc-ch"));
  const chSel = document.createElement("select");
  chSel.id = "mn-tc-ch";
  chSel.className = "input select";
  for (const ch of writtenChapters) {
    const opt = document.createElement("option");
    opt.value = String(ch.id);
    opt.textContent = ch.title ? `Chương ${ch.number} · ${ch.title}` : `Chương ${ch.number}`;
    if (String(ch.id) === draft.chapter_id) opt.selected = true;
    chSel.appendChild(opt);
  }
  chSel.addEventListener("change", () => { draft.chapter_id = chSel.value; });
  chWrap.appendChild(chSel);
  grid.appendChild(chWrap);

  const modeWrap = document.createElement("div");
  modeWrap.className = "field";
  modeWrap.appendChild(makeLabel("Cách gieo hoặc giải", "mn_way", "mn-tc-mode"));
  const modeSel = document.createElement("select");
  modeSel.id = "mn-tc-mode";
  modeSel.className = "input select";
  const rebuildModes = () => {
    const opts = _MN_PLANT_ACTIONS.has(draft.action)
      ? FORESHADOW_PLANT_MODE_OPTIONS
      : FORESHADOW_PAYOFF_MODE_OPTIONS;
    modeSel.replaceChildren();
    const emptyOpt = document.createElement("option");
    emptyOpt.value = "";
    emptyOpt.textContent = "(Không ghi)";
    modeSel.appendChild(emptyOpt);
    let kept = false;
    for (const o of opts) {
      const opt = document.createElement("option");
      opt.value = o.value;
      opt.textContent = o.label;
      if (o.value === draft.mode) {
        opt.selected = true;
        kept = true;
      }
      modeSel.appendChild(opt);
    }
    if (!kept) draft.mode = "";
  };
  rebuildModes();
  modeSel.addEventListener("change", () => { draft.mode = modeSel.value; });
  modeWrap.appendChild(modeSel);

  const actSeg = _uiRenderSegmented({
    label: "Việc của lần chạm",
    infoKey: "tc_act",
    options: FORESHADOW_EVENT_ACTION_OPTIONS,
    value: draft.action,
    onChange: (v) => {
      draft.action = v;
      rebuildModes();
    },
  });
  body.appendChild(grid);
  body.appendChild(actSeg);
  body.appendChild(modeWrap);

  const quoteErr = document.createElement("div");
  const quoteField = _uiRenderField({
    id: "mn-tc-quote",
    label: "Câu trong chương",
    infoKey: "tc_quote",
    multiline: true,
    value: "",
    cap: 500,
    onInput: (v) => { draft.quote = v; quoteErr.replaceChildren(); },
  });
  quoteField.wrap.appendChild(quoteErr);
  body.appendChild(quoteField.wrap);

  const generalErr = document.createElement("div");
  generalErr.className = "bn-dlg-err";
  body.appendChild(generalErr);

  const requestClose = async () => {
    if (isSaving) return;
    if (JSON.stringify(draft) !== initialSnapshot) {
      const leave = await _worldConfirmDiscardUnsaved("lần chạm mới");
      if (!leave) return;
    }
    dialogOpen = false;
    clearDirty();
    _uiCloseDialog(true, false);
  };

  let saveBtnRef = null;
  let cancelBtnRef = null;
  const doSave = _plotAction(`fs-touch-${fs.id}`, async () => {
    generalErr.replaceChildren();
    quoteErr.replaceChildren();
    const qTrim = draft.quote.trim();
    if (Array.from(qTrim).length > 500) {
      _mnFieldError(quoteErr, _mnMsg("mn_touch_quote_long"));
      quoteField.input.focus();
      return;
    }
    const isPlantSide = _MN_PLANT_ACTIONS.has(draft.action);
    const payload = {
      chapter_id: Number(draft.chapter_id),
      action: draft.action,
      quote: qTrim,
      plant_mode: isPlantSide && draft.mode ? draft.mode : null,
      payoff_mode: !isPlantSide && draft.mode ? draft.mode : null,
    };
    const chObj = writtenChapters.find((c) => String(c.id) === String(draft.chapter_id));
    const chNum = chObj ? chObj.number : "";
    const ticket = _plotSaveTicket(draft);
    isSaving = true;
    const unlock = _plotLockDialog(body, [cancelBtnRef, saveBtnRef]);
    try {
      const saved = await callApi(`/api/foreshadows/${fs.id}/events`, {
        method: "POST",
        body: payload,
        silentError: true,
      });
      const msgKey =
        draft.action === "payoff"
          ? "mn_touch_resolved"
          : draft.action === "partial"
            ? "mn_touch_partial"
            : "mn_touch_saved";
      showToast(_mnMsg(msgKey, { c: chNum }).title);
      if (!isStale() && dialogOpen && ticket(draft)) {
        dialogOpen = false;
        clearDirty();
        _uiCloseDialog(true, false);
      }
      await onSaved(saved, payload, chNum);
    } catch (err) {
      unlock();
      if (!isStale() && dialogOpen) {
        if (err && err.code === "mn_touch_quote_missing") {
          _mnFieldError(quoteErr, _mnMsg("mn_touch_quote_missing", { c: chNum }));
          quoteField.input.focus();
        } else if (err && err.code === "mn_touch_quote_long") {
          _mnFieldError(quoteErr, _mnMsg("mn_touch_quote_long"));
        } else if (err && err.code === "mn_touch_mode_mismatch") {
          _mnFieldError(generalErr, _mnMsg("mn_touch_mode_mismatch"));
        } else {
          _mnShowDialogApiError(generalErr, err, "lần chạm", () => doSave());
        }
      }
    } finally {
      isSaving = false;
      unlock();
    }
  });

  const dlg = _uiOpenDialog({
    title: `Ghi một lần chạm: ${_mnDisplayTitle(fs, lookupMaps)}`,
    infoKey: "mn_touch",
    infoName: "Lần chạm trên trang",
    bodyNode: body,
    trigger,
    initialFocus: chSel,
    onRequestClose: requestClose,
    onCancel: () => { dialogOpen = false; clearDirty(); },
    actions: [
      { label: "Thôi", onClick: requestClose },
      { label: "Lưu lần chạm", primary: true, onClick: doSave },
    ],
  });
  if (dlg && dlg.footerButtons) {
    cancelBtnRef = dlg.footerButtons[0];
    saveBtnRef = dlg.footerButtons[1];
  }
}

function _mnOpenDueDialog({ fs, lookupMaps, trigger, onSaved, isStale }) {
  const draft = {
    due_by_chapter_number: fs.due_by_chapter_number != null ? String(fs.due_by_chapter_number) : "",
  };
  const initialSnapshot = draft.due_by_chapter_number;
  let dialogOpen = true;
  let isSaving = false;
  const dirtyEntry = {
    isDirty: () => dialogOpen && draft.due_by_chapter_number !== initialSnapshot,
    label: "hạn giải",
  };
  _mnActiveDirtyCheck = dirtyEntry;
  const clearDirty = () => {
    if (_mnActiveDirtyCheck === dirtyEntry) _mnActiveDirtyCheck = null;
  };

  const body = document.createElement("div");
  const errSlot = document.createElement("div");
  const field = _uiRenderField({
    id: "mn-due-input",
    label: "Nên giải trước chương",
    infoKey: "mn_due",
    value: draft.due_by_chapter_number,
    placeholder: "Để trống nếu không đặt hạn",
    onInput: (v) => {
      draft.due_by_chapter_number = v;
      errSlot.replaceChildren();
    },
  });
  field.wrap.appendChild(errSlot);
  body.appendChild(field.wrap);

  const requestClose = async () => {
    if (isSaving) return;
    if (draft.due_by_chapter_number !== initialSnapshot) {
      const leave = await _worldConfirmDiscardUnsaved("hạn giải");
      if (!leave) return;
    }
    dialogOpen = false;
    clearDirty();
    _uiCloseDialog(true, false);
  };

  let saveBtnRef = null;
  let cancelBtnRef = null;
  const doSave = _plotAction(`fs-due-${fs.id}`, async () => {
    errSlot.replaceChildren();
    const res = _mnParseOptionalPositiveInt(draft.due_by_chapter_number, "Nên giải trước chương");
    if (!res.ok) {
      _mnFieldError(errSlot, res.msg);
      field.input.focus();
      return;
    }
    const ticket = _plotSaveTicket(draft);
    isSaving = true;
    const unlock = _plotLockDialog(body, [cancelBtnRef, saveBtnRef]);
    try {
      const payload = { due_by_chapter_number: res.value };
      const saved = await callApi(`/api/foreshadows/${fs.id}`, { method: "PUT", body: payload, silentError: true });
      if (res.value !== null) {
        showToast(_mnMsg("mn_due_moved", { c: res.value }).title);
      } else {
        showToast(_mnMsg("mn_due_cleared").title);
      }
      if (!isStale() && dialogOpen && ticket(draft)) {
        dialogOpen = false;
        clearDirty();
        _uiCloseDialog(true, false);
      }
      await onSaved(saved, payload);
    } catch (err) {
      if (!isStale() && dialogOpen) {
        _mnShowDialogApiError(errSlot, err, "hạn giải", () => doSave());
      }
    } finally {
      isSaving = false;
      unlock();
    }
  });

  const dlgMeta = _mnMsg("mn_due_dialog", { title: _mnDisplayTitle(fs, lookupMaps) });
  const dlg = _uiOpenDialog({
    title: dlgMeta.title,
    bodyNode: body,
    trigger,
    initialFocus: field.input,
    onRequestClose: requestClose,
    onCancel: () => { dialogOpen = false; clearDirty(); },
    actions: [
      { label: "Thôi", onClick: requestClose },
      { label: dlgMeta.button || "Dời hạn", primary: true, onClick: doSave },
    ],
  });
  if (dlg && dlg.footerButtons) {
    cancelBtnRef = dlg.footerButtons[0];
    saveBtnRef = dlg.footerButtons[1];
  }
}

function _mnBuildCheckTable(fs, hItem, writtenMax, nextCh, actById) {
  const wrap = document.createElement("div");
  wrap.appendChild(_plotHeading("Bạn đặt và trên trang", "mn_check"));

  const tblWrap = document.createElement("div");
  tblWrap.className = "tbl-wrap";
  const table = document.createElement("table");
  table.className = "chk";
  const thead = document.createElement("thead");
  const hTr = document.createElement("tr");
  const th1 = document.createElement("th");
  th1.textContent = "Bạn đặt";
  const th2 = document.createElement("th");
  th2.textContent = _mnMsg("mn_chk_head", { n: writtenMax }).title;
  hTr.appendChild(th1);
  hTr.appendChild(th2);
  thead.appendChild(hTr);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  const addRow = (leftText, isDefault, statusClass, statusText, noteText = "") => {
    const tr = document.createElement("tr");
    const td1 = document.createElement("td");
    td1.textContent = leftText;
    if (isDefault) {
      const br = document.createElement("br");
      const sm = document.createElement("span");
      sm.className = "small";
      sm.textContent = _mnMsg("mn_chk_default").title;
      td1.appendChild(br);
      td1.appendChild(sm);
    }
    const td2 = document.createElement("td");
    if (statusClass) {
      const badge = document.createElement("span");
      badge.className = statusClass;
      badge.textContent = statusText;
      td2.appendChild(badge);
    } else {
      const span = document.createElement("span");
      span.className = "muted";
      span.textContent = statusText;
      td2.appendChild(span);
    }
    if (noteText) {
      td2.appendChild(document.createElement("br"));
      const note = document.createElement("span");
      note.className = "small";
      note.textContent = noteText;
      td2.appendChild(note);
    }
    tr.appendChild(td1);
    tr.appendChild(td2);
    tbody.appendChild(tr);
  };

  const plants = hItem ? Number(hItem.plants || 0) : 0;
  const minPlants = hItem ? Number(hItem.min_plants || 0) : Number(fs.nurture_min_plants || 0);
  const plantChapters = (fs.touches || [])
    .filter((t) => _mnIsCountedPlant(t) && Number(t.chapter_number) < nextCh)
    .map((t) => t.chapter_number);
  addRow(
    `Gieo ít nhất ${minPlants} lần`,
    fs.nurture_min_plants === null || fs.nurture_min_plants === undefined,
    plants === 0 ? "st-miss" : plants >= minPlants ? "st-ok" : "st-miss",
    plants === 0
      ? _mnMsg("mn_chk_plant_none").title
      : plants >= minPlants
        ? _mnMsg("mn_chk_plant_ok", { a: plants }).title
        : _mnMsg("mn_chk_plant_miss", { a: plants }).title,
    plantChapters.length > 0 ? _mnFormatChapterListPhrase(plantChapters) : ""
  );

  const minChapters = hItem ? Number(hItem.min_chapters || 0) : Number(fs.nurture_min_chapters || 0);
  const fed = hItem ? hItem.chapters_since_first_plant : null;
  addRow(
    `Nuôi ít nhất ${minChapters} chương trước khi giải`,
    fs.nurture_min_chapters === null || fs.nurture_min_chapters === undefined,
    fed === null || fed === undefined ? "" : Number(fed) >= minChapters ? "st-ok" : "st-miss",
    fed === null || fed === undefined
      ? _mnMsg("mn_chk_feed_none").title
      : Number(fed) >= minChapters
        ? _mnMsg("mn_chk_feed_ok", { a: Number(fed) }).title
        : _mnMsg("mn_chk_feed_miss", { a: Number(fed) }).title
  );

  if (fs.earliest_chapter_number !== null && fs.earliest_chapter_number !== undefined) {
    const gateCh = Number(fs.earliest_chapter_number);
    const waiting = nextCh < gateCh;
    addRow(
      `Không giải trước chương ${gateCh}`,
      false,
      "st-ok",
      waiting ? _mnMsg("mn_chk_gate_wait").title : _mnMsg("mn_chk_gate_open").title
    );
  }

  if (fs.after_plot_unit_id !== null && fs.after_plot_unit_id !== undefined) {
    const act = actById.get(Number(fs.after_plot_unit_id));
    const actNum = act && act.act_number ? act.act_number : "";
    const waiting = Boolean(act && act.status === "planned");
    addRow(
      `Không giải trước hồi ${actNum}`.trim(),
      false,
      "st-ok",
      waiting ? _mnMsg("mn_chk_gate_wait").title : _mnMsg("mn_chk_gate_open").title
    );
  }

  if (fs.due_by_chapter_number !== null && fs.due_by_chapter_number !== undefined) {
    const dueCh = Number(fs.due_by_chapter_number);
    if (nextCh > dueCh) {
      addRow(
        `Nên giải trước chương ${dueCh}`,
        false,
        "st-miss",
        _mnMsg("mn_chk_due_over", { k: nextCh - dueCh }).title
      );
    } else {
      const left = dueCh - writtenMax;
      addRow(
        `Nên giải trước chương ${dueCh}`,
        false,
        left <= 2 ? "st-soon" : "st-ok",
        _mnMsg("mn_chk_due_left", { k: left }).title
      );
    }
  }

  const remindBase = hItem ? hItem.remind_every : null;
  const weight = fs.weight || "minor";
  const remindEvery =
    fs.remind_every !== null && fs.remind_every !== undefined
      ? Number(fs.remind_every)
      : Number(remindBase || (weight === "major" ? 5 : 10));
  const lastTouch = hItem ? hItem.last_touch_chapter_number : null;
  const hasTouches = (fs.touches || []).some((t) => t.action !== "drop");
  const isStaleItem = Boolean(hItem && hItem.stale);
  addRow(
    _mnMsg("mn_chk_remind", { b: remindEvery }).title,
    fs.remind_every === null || fs.remind_every === undefined,
    isStaleItem ? "st-miss" : hasTouches ? "st-ok" : "",
    isStaleItem
      ? _mnMsg("mn_chk_remind_late", { k: Number(hItem.rest_chapters || 0) }).title
      : !hasTouches
        ? _mnMsg("mn_chk_remind_none").title
        : _mnMsg("mn_chk_remind_ok", { c: Number(lastTouch) }).title
  );

  table.appendChild(tbody);
  tblWrap.appendChild(table);
  wrap.appendChild(tblWrap);
  return wrap;
}

/**
 * Dựng màn Khu Cốt truyện › Mạch ngầm (#/world/foreshadows).
 */
async function renderForeshadowsSubsection(container, selectedBook, options = {}) {
  const extStale = typeof options.isStaleLoad === "function" ? options.isStaleLoad : () => false;
  const onJumpToFact = typeof options.onJumpToFact === "function" ? options.onJumpToFact : null;
  const initialExpandId = options.initialExpandedForeshadowId ? Number(options.initialExpandedForeshadowId) : null;
  const myGen = ++_mnLoadGen;
  const isStale = () => myGen !== _mnLoadGen || extStale();

  let foreshadowsList = [];
  let healthData = null;
  let factsList = [];
  let charactersList = [];
  let actsList = [];
  let plotUnitsList = [];
  let chaptersList = [];
  let eventsList = [];

  const fetchAll = async () => {
    const [fsRes, hRes, sfRes, chRes, puRes, cpRes, evRes] = await Promise.all([
      callApi(`/api/books/${selectedBook.id}/foreshadows?include_deleted=true`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/foreshadow_health`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/story_facts?include_deleted=true`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/characters?include_deleted=true`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/plot_units`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/chapters`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/story_events`, { silentError: true }),
    ]);
    return () => {
      foreshadowsList = Array.isArray(fsRes) ? fsRes : [];
      healthData = hRes || null;
      factsList = Array.isArray(sfRes) ? sfRes : [];
      charactersList = Array.isArray(chRes) ? chRes : [];
      plotUnitsList = Array.isArray(puRes) ? puRes : [];
      actsList = plotUnitsList.filter((u) => u && u.level === "act");
      chaptersList = Array.isArray(cpRes) ? cpRes : [];
      eventsList = Array.isArray(evRes) ? evRes : [];
    };
  };

  const loader = _plotLoader("foreshadows", selectedBook.id, isStale, fetchAll, () => renderContents());
  const reloadAll = loader.reload;
  await loader.start();
  if (isStale()) return;

  let showId = initialExpandId;

  const headAddBtn = document.createElement("button");
  headAddBtn.type = "button";
  headAddBtn.className = "btn";
  headAddBtn.id = "mn-add-btn";
  headAddBtn.appendChild(_mnIcon("i-plus", "ic ic-sm"));
  headAddBtn.appendChild(document.createTextNode("Thêm mục"));

  const { screen, nextSlot, pad } = _buildWorldAreaShell({
    book: selectedBook,
    area: "plot",
    activeTab: "foreshadows",
    headActions: [headAddBtn],
    narrow: false,
  });

  const getLookupMaps = () => ({
    charById: new Map(charactersList.map((c) => [Number(c.id), c])),
    factById: new Map(factsList.map((f) => [Number(f.id), f])),
    debtById: new Map(foreshadowsList.map((f) => [Number(f.id), f])),
  });

  // Con trỏ cho lần vẽ tới: lấy chỗ đầu tiên còn trên màn. Đang mở hộp thoại hay đang gõ thì không giành.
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
  const patchItem = (id, over) => {
    foreshadowsList = foreshadowsList.map((f) => (Number(f.id) === id ? { ...f, ...over } : f));
  };
  const isClosedItem = (f) => f.deleted === 1 || f.status === "resolved" || f.status === "dropped";

  /** Mở một mục ở bất cứ nhóm nào, cuộn tới và đặt con trỏ vào đó. */
  const showItem = (id) => {
    showId = Number(id);
    renderContents();
  };
  const revealShown = () => {
    if (showId === null || !document.contains(pad)) return;
    const row = pad.querySelector(`#mn-${showId}`);
    if (!row) return;
    showId = null;
    row.querySelector("button")?.focus({ preventScroll: true });
    // Khung chờ của màn cũ được gỡ sau lượt vẽ này, nên đợi rồi mới cuộn cho đúng chỗ
    setTimeout(() => row.scrollIntoView({ block: "start" }), 0);
  };

  const openEditor = (existing, trigger) => {
    _mnOpenAddEditDialog({
      bookId: selectedBook.id,
      existing,
      charactersList,
      factsList,
      actsList,
      lookupMaps: getLookupMaps(),
      trigger,
      onSaved: async (saved, payload) => {
        const id = existing ? Number(existing.id) : Number(saved?.id);
        if (existing) patchItem(id, payload);
        else if (id) {
          foreshadowsList = [...foreshadowsList, { deleted: 0, touches: [], ...payload, ...saved }];
          _mnActiveFilter = "all";
          _mnExpandedIds = new Set([id]);
        }
        if (isClosedItem(payload)) _mnRestExpanded = true;
        focusOn(id && `mn-${id}-h`, "mn-add-btn");
        await reloadAll();
      },
      isStale,
    });
  };
  headAddBtn.addEventListener("click", () => openEditor(null, headAddBtn));

  const openDue = (fs, trigger) => {
    _mnOpenDueDialog({
      fs,
      lookupMaps: getLookupMaps(),
      trigger,
      onSaved: async (_saved, payload) => {
        patchItem(Number(fs.id), payload);
        focusOn(trigger.id, `mn-${fs.id}-h`);
        await reloadAll();
      },
      isStale,
    });
  };

  const renderContents = () => {
    const restoreFocus = _plotRememberFocus(pad);
    pad.replaceChildren();
    headAddBtn.hidden = loader.showError(pad, "mạch ngầm");
    if (headAddBtn.hidden) {
      nextSlot.replaceChildren();
      return;
    }

    const shown = foreshadowsList.find((f) => Number(f.id) === showId);
    if (shown) {
      _mnActiveFilter = "all";
      _mnExpandedIds = new Set([showId]);
      if (isClosedItem(shown)) _mnRestExpanded = true;
    }

    const lookupMaps = getLookupMaps();
    const { charById, factById } = lookupMaps;
    const actById = new Map(actsList.map((a) => [Number(a.id), a]));
    const unitById = new Map(plotUnitsList.map((u) => [Number(u.id), u]));
    const writtenChapters = chaptersList.filter(_mnIsWrittenChapter).sort((a, b) => a.number - b.number);
    const nextCh = healthData && healthData.chapter_number ? Number(healthData.chapter_number) : 1;
    const writtenMax = Math.max(0, nextCh - 1);
    const limits = (healthData && healthData.limits) || {
      major_open_cap: 5,
      remind_every_major: 5,
      remind_every_minor: 10,
      minor_auto_drop_chapters: 30,
    };

    const healthById = new Map();
    if (healthData && Array.isArray(healthData.items)) {
      for (const it of healthData.items) {
        it.remind_every = limits[`remind_every_${it.weight || "minor"}`];
        healthById.set(Number(it.foreshadow_id), it);
      }
    }
    const autoDroppedById = new Map();
    if (healthData && Array.isArray(healthData.auto_dropped)) {
      for (const ad of healthData.auto_dropped) {
        autoDroppedById.set(Number(ad.foreshadow_id), ad);
      }
    }

    const offstageByFs = new Map();
    for (const ev of eventsList) {
      if (Number(ev.offstage) === 1 && ev.deleted === 0 && ev.foreshadow_id) {
        const fid = Number(ev.foreshadow_id);
        if (!offstageByFs.has(fid)) offstageByFs.set(fid, []);
        offstageByFs.get(fid).push(ev);
      }
    }

    const activeDebts = foreshadowsList.filter((f) => f.deleted === 0);
    const openDebts = activeDebts.filter((f) => f.status === "open" || f.status === "partially");
    const closedDebts = activeDebts.filter((f) => f.status === "resolved" || f.status === "dropped");
    const trashedDebts = foreshadowsList.filter((f) => f.deleted === 1);

    const linkedFactIds = new Set(
      activeDebts.filter((f) => f.story_fact_id).map((f) => Number(f.story_fact_id))
    );
    const standaloneFacts = factsList.filter((sf) => {
      if (sf.deleted !== 0 || linkedFactIds.has(Number(sf.id))) return false;
      const kRows = Array.isArray(sf.knowledge) ? sf.knowledge : [];
      const hasMisbelief = kRows.some((k) => k.status === "believes_false");
      return sf.is_secret === 1 || hasMisbelief;
    });

    // Phân loại cảnh báo của từng mục mở (chỉ 1 nhãn nặng nhất)
    const classifyAlert = (fs) => {
      const h = healthById.get(Number(fs.id));
      const dueBy = fs.due_by_chapter_number !== null && fs.due_by_chapter_number !== undefined
        ? Number(fs.due_by_chapter_number)
        : null;
      const weightRank = fs.weight === "major" ? 0 : 1;
      if (dueBy !== null && nextCh > dueBy) {
        return {
          rank: 0,
          kind: "overdue",
          weightRank,
          age: nextCh - dueBy,
          dueBy,
          level: "block",
          text: _mnMsg("mn_overdue", { c: dueBy }).title,
        };
      }
      if (dueBy !== null && (dueBy - writtenMax) <= 2) {
        return {
          rank: 1,
          kind: "due_soon",
          weightRank,
          age: -(dueBy - writtenMax),
          dueBy,
          level: "observe",
          text: _mnMsg("mn_due_soon", { c: dueBy }).title,
        };
      }
      if (h && h.stale) {
        return {
          rank: 2,
          kind: "stale",
          weightRank,
          age: Number(h.rest_chapters || 0),
          dueBy,
          level: "observe",
          text: _mnMsg("mn_stale", { k: Number(h.rest_chapters || 0) }).title,
        };
      }
      return null;
    };

    const describe = (fs) => {
      const sf = fs.story_fact_id ? factById.get(Number(fs.story_fact_id)) : null;
      const kRows = sf && Array.isArray(sf.knowledge) ? sf.knowledge : [];
      return {
        isFactOnly: false,
        fs,
        hItem: healthById.get(Number(fs.id)) || null,
        alert: classifyAlert(fs),
        linkedFact: sf,
        linkedIsSecret: Boolean(sf && sf.is_secret === 1),
        linkedHasMisbelief: kRows.some((k) => k.status === "believes_false"),
      };
    };
    const allOpenItems = openDebts.map(describe);

    const factItems = standaloneFacts.map((sf) => {
      const kRows = Array.isArray(sf.knowledge) ? sf.knowledge : [];
      const hasMisbelief = kRows.some((k) => k.status === "believes_false");
      return {
        isFactOnly: true,
        sf,
        isSecret: sf.is_secret === 1,
        hasMisbelief,
      };
    });

    const sortedAlerts = allOpenItems
      .filter((it) => it.alert !== null)
      .sort((a, b) => {
        if (a.alert.rank !== b.alert.rank) return a.alert.rank - b.alert.rank;
        if (a.alert.weightRank !== b.alert.weightRank) return a.alert.weightRank - b.alert.weightRank;
        return b.alert.age - a.alert.age;
      });

    // Dòng Việc tiếp theo (9 luật của UI_TEXT.next.foreshadows)
    const firstOverdue = sortedAlerts.find((it) => it.alert.kind === "overdue");
    const firstDueSoon = sortedAlerts.find((it) => it.alert.kind === "due_soon");
    // Luật nuôi gồm đủ lần gieo và đủ số chương; mục nào thiếu thì AI chưa được giải.
    // Chưa gieo lần nào thì máy chủ luôn khóa, kể cả khi số lần gieo tối thiểu là 0.
    const plantsNeeded = (h) => Math.max(1, Number(h.min_plants || 0));
    const isUnplanted = (h) => Number(h.plants || 0) < plantsNeeded(h);
    const isUnfed = (h) => Number(h.chapters_since_first_plant) < Number(h.min_chapters || 0);
    const dueSoonItems = sortedAlerts.filter((it) => it.alert.kind === "due_soon" && it.hItem);
    const firstDueUnnurtured = dueSoonItems.find((it) => isUnplanted(it.hItem)) || null;
    const firstDueUnfed = dueSoonItems.find((it) => !isUnplanted(it.hItem) && isUnfed(it.hItem)) || null;
    const firstStale = sortedAlerts.find((it) => it.alert.kind === "stale");
    const latestAutoDrop =
      writtenMax > 0 && healthData && Array.isArray(healthData.auto_dropped)
        ? healthData.auto_dropped.find((ad) => Number(ad.chapter_number) === writtenMax) || null
        : null;

    const actBalance = healthData && Array.isArray(healthData.act_balance) ? healthData.act_balance : [];
    const activeBalanceRow =
      actBalance.find((b) => {
        const a = actById.get(Number(b.plot_unit_id));
        return a && a.status === "active";
      }) || (actBalance.length > 0 ? actBalance[actBalance.length - 1] : null);
    const activeActObj = activeBalanceRow ? actById.get(Number(activeBalanceRow.plot_unit_id)) : null;
    const hasBalanceImbalance = Boolean(
      activeBalanceRow &&
      activeActObj &&
      activeActObj.status === "active" &&
      (Number(activeBalanceRow.planted) - Number(activeBalanceRow.resolved)) >= 3
    );

    const nextState = {
      overdue: firstOverdue
        ? {
            title: _mnDisplayTitle(firstOverdue.fs, lookupMaps),
            c: firstOverdue.alert.dueBy,
            next: nextCh,
          }
        : false,
      due_unnurtured: firstDueUnnurtured
        ? {
            title: _mnDisplayTitle(firstDueUnnurtured.fs, lookupMaps),
            c: firstDueUnnurtured.alert.dueBy,
            a: Number(firstDueUnnurtured.hItem.plants || 0),
            b: plantsNeeded(firstDueUnnurtured.hItem),
            next: nextCh,
          }
        : false,
      due_unfed: firstDueUnfed
        ? {
            title: _mnDisplayTitle(firstDueUnfed.fs, lookupMaps),
            c: firstDueUnfed.alert.dueBy,
            a: Number(firstDueUnfed.hItem.chapters_since_first_plant),
            b: Number(firstDueUnfed.hItem.min_chapters || 0),
          }
        : false,
      due_soon: firstDueSoon
        ? {
            title: _mnDisplayTitle(firstDueSoon.fs, lookupMaps),
            c: firstDueSoon.alert.dueBy,
            next: nextCh,
          }
        : false,
      stale: firstStale
        ? {
            title: _mnDisplayTitle(firstStale.fs, lookupMaps),
            k: Number(firstStale.hItem.rest_chapters || 0),
            next: nextCh,
          }
        : false,
      auto_dropped: latestAutoDrop
        ? {
            title: cleanPlotDisplayText(latestAutoDrop.label || "", lookupMaps),
            k: limits.minor_auto_drop_chapters,
          }
        : false,
      acts_imbalance: hasBalanceImbalance
        ? {
            n: activeBalanceRow.act_number,
            a: activeBalanceRow.planted,
            b: activeBalanceRow.resolved,
          }
        : false,
      empty: activeDebts.length === 0,
    };

    nextSlot.replaceChildren();
    if (typeof _uiRenderNextBar === "function") {
      nextSlot.appendChild(_uiRenderNextBar({
        screenKey: "foreshadows",
        state: nextState,
        params: {},
        onAction: (chosen) => {
          if (!chosen) return;
          if (chosen.id === "overdue" && firstOverdue) showItem(firstOverdue.fs.id);
          else if (chosen.id === "due_unnurtured" && firstDueUnnurtured) showItem(firstDueUnnurtured.fs.id);
          else if (chosen.id === "due_unfed" && firstDueUnfed) showItem(firstDueUnfed.fs.id);
          else if (chosen.id === "due_soon" && firstDueSoon) showItem(firstDueSoon.fs.id);
          else if (chosen.id === "stale" && firstStale) showItem(firstStale.fs.id);
          else if (chosen.id === "auto_dropped" && latestAutoDrop) showItem(latestAutoDrop.foreshadow_id);
          else if (chosen.id === "empty") headAddBtn.click();
        },
      }));
    }

    // Lời nhắc chung: mỗi lời chỉ nói một lần ở đầu màn
    const topWarnings = [];
    if (healthData && Number(healthData.major_open || 0) > Number(limits.major_open_cap || 5)) {
      const m = _mnMsg("mn_major_cap", {
        k: Number(healthData.major_open),
        cap: Number(limits.major_open_cap),
      });
      topWarnings.push(_uiRenderMessage({ kind: "warn", title: m.title, body: m.body }));
    }
    if (healthData && Array.isArray(healthData.warnings)) {
      for (const w of healthData.warnings) {
        if (w.code === "debt_open_at_arc_close" && w.plot_unit_id && Array.isArray(w.foreshadow_ids)) {
          const arc = unitById.get(Number(w.plot_unit_id));
          const arcLabel = arc ? (arc.display_title || arc.title || "Arc") : "Arc";
          const names = w.foreshadow_ids
            .map((fid) => lookupMaps.debtById.get(Number(fid)))
            .filter(Boolean)
            .map((d) => _mnDisplayTitle(d, lookupMaps));
          if (names.length > 0) {
            const m = _mnMsg("mn_arc_closed_open", {
              arc: arcLabel,
              k: names.length,
              names: names.join(", "),
            });
            topWarnings.push(_uiRenderMessage({ kind: "warn", title: m.title }));
          }
        }
      }
    }
    let lateExplained = false;
    for (const { fs, hItem } of allOpenItems) {
      const firstPlant = hItem ? hItem.first_plant_chapter_number : fs.planted_chapter_number;
      if (fs.weight !== "major" || fs.due_by_chapter_number == null || firstPlant == null) continue;
      if (Number(fs.due_by_chapter_number) - Number(firstPlant) >= 5) continue;
      const m = _mnMsg("mn_planted_late", {
        title: _mnDisplayTitle(fs, lookupMaps),
        a: Number(firstPlant),
        b: Number(fs.due_by_chapter_number),
      });
      const box = _uiRenderMessage({
        kind: "warn",
        title: m.title,
        body: lateExplained ? "" : m.body,
        buttonLabel: "Dời hạn giải…",
        onButton: () => openDue(fs, dueBtn),
      });
      const dueBtn = box.querySelector("button");
      dueBtn.id = `mn-late-${fs.id}`;
      lateExplained = true;
      topWarnings.push(box);
    }

    // Gieo và giải theo hồi
    if (actBalance.length > 0) {
      const balBody = document.createElement("div");
      const gg = document.createElement("div");
      gg.className = "gg";
      for (const row of actBalance) {
        const planted = Math.max(0, Number(row.planted || 0));
        const resolved = Math.max(0, Number(row.resolved || 0));
        const line = document.createElement("div");
        const lbl = document.createElement("span");
        lbl.textContent = `Hồi ${row.act_number}`;
        line.appendChild(lbl);
        const dots = _mnBuildDots(planted, resolved, _MN_BALANCE_MAX_DOTS);
        dots.removeAttribute("role");
        dots.setAttribute("aria-hidden", "true");
        line.appendChild(dots);
        const gn = document.createElement("span");
        gn.className = "gn";
        gn.textContent = `gieo ${planted}, giải ${resolved}`;
        line.appendChild(gn);
        gg.appendChild(line);
      }
      balBody.appendChild(gg);
      if (hasBalanceImbalance) {
        const p = document.createElement("p");
        p.className = "pl-note";
        p.textContent = _mnMsg("mn_acts_imbalance").body;
        balBody.appendChild(p);
      }
      const balWrap = document.createElement("div");
      balWrap.className = "srows";
      balWrap.appendChild(_plotRow({
        id: "mn-balance",
        title: "Gieo và giải theo hồi",
        note: `Hồi ${activeBalanceRow.act_number}: gieo ${activeBalanceRow.planted}, giải ${activeBalanceRow.resolved}`,
        tags: hasBalanceImbalance ? [_plotTag("Gieo nhiều hơn giải", true)] : [],
        body: balBody,
        open: _mnBalanceExpanded ?? (hasBalanceImbalance || actBalance.length <= _MN_BALANCE_OPEN_ACTS),
        onToggle: (open) => { _mnBalanceExpanded = open; },
      }));
      pad.appendChild(balWrap);
    }

    if (topWarnings.length > 0) {
      const warnWrap = document.createElement("div");
      warnWrap.className = "mn-warn-list";
      for (const wn of topWarnings) warnWrap.appendChild(wn);
      pad.appendChild(warnWrap);
    }

    // Trống hoàn toàn
    if (activeDebts.length === 0 && standaloneFacts.length === 0 && trashedDebts.length === 0) {
      const m = _mnMsg("mn_empty");
      pad.appendChild(_uiRenderEmpty({
        picture: "carp1",
        title: m.title,
        body: m.body,
        buttonLabel: m.button,
        onButton: () => headAddBtn.click(),
      }));
      restoreFocus();
      applyFocus();
      return;
    }

    // Thanh lọc theo loại
    const filters = document.createElement("div");
    filters.className = "filters mn-filters";
    const seg = document.createElement("div");
    seg.className = "filter";
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Lọc theo loại");
    for (const f of _MN_FILTERS) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = `mn-filter-${f.id}`;
      btn.dataset.mnFilter = f.id;
      btn.setAttribute("aria-pressed", _mnActiveFilter === f.id ? "true" : "false");
      btn.textContent = `${f.label} `;
      const count = document.createElement("small");
      count.textContent = String([...allOpenItems, ...factItems].filter((it) => _mnMatchesFilter(it, f.id)).length);
      btn.appendChild(count);
      btn.addEventListener("click", () => {
        _mnActiveFilter = f.id;
        focusOn(btn.id);
        renderContents();
      });
      seg.appendChild(btn);
    }
    filters.appendChild(seg);
    filters.appendChild(_mnInfoBtn("mn_kind", "Các loại mạch ngầm"));
    pad.appendChild(filters);

    if (activeDebts.length > 0) {
      const legend = document.createElement("p");
      legend.className = "pl-note";
      legend.textContent = _mnMsg("mn_strip_note").title;
      pad.appendChild(legend);
    }

    const makeButton = (id, label, icon) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = id;
      btn.className = "btn btn-sm";
      if (icon) btn.appendChild(_mnIcon(icon, "ic ic-sm"));
      btn.appendChild(document.createTextNode(label));
      return btn;
    };

    const undelete = async (fs) => {
      const fsId = Number(fs.id);
      await callApi(`/api/foreshadows/${fsId}/undelete`, { method: "POST" });
      patchItem(fsId, { deleted: 0 });
      showToast(_mnMsg("mn_restored", { title: _mnDisplayTitle(fs, lookupMaps) }).title);
    };

    const trashItem = (fs) => _plotAction(`fs-trash-${fs.id}`, async () => {
      const fsId = Number(fs.id);
      await callApi(`/api/foreshadows/${fsId}`, { method: "DELETE" });
      patchItem(fsId, { deleted: 1 });
      const m = _mnMsg("mn_trashed", { title: _mnDisplayTitle(fs, lookupMaps) });
      showToast(m.title, {
        actionLabel: m.button || "Hoàn tác",
        onAction: _plotAction(`fs-restore-${fsId}`, async () => {
          await undelete(fs);
          await reloadAll();
        }),
      });
      focusOn("mn-rest-h", "mn-add-btn");
      await reloadAll();
    });

    const dropItem = (fs) => _plotAction(`fs-drop-${fs.id}`, async () => {
      const fsId = Number(fs.id);
      const title = _mnDisplayTitle(fs, lookupMaps);
      await callApi(`/api/foreshadows/${fsId}`, { method: "PUT", body: { status: "dropped" } });
      patchItem(fsId, { status: "dropped" });
      const m = _mnMsg("mn_dropped", { title });
      showToast(m.title, {
        actionLabel: m.button || "Mở lại",
        onAction: _plotAction(`fs-reopen-${fsId}`, async () => {
          await callApi(`/api/foreshadows/${fsId}`, { method: "PUT", body: { status: fs.status } });
          patchItem(fsId, { status: fs.status });
          showToast(_mnMsg("mn_reopened", { title }).title);
          await reloadAll();
        }),
      });
      focusOn("mn-rest-h", "mn-add-btn");
      await reloadAll();
    });

    const buildTouches = (fs, isClosed, refill) => {
      const fsId = Number(fs.id);
      const touches = Array.isArray(fs.touches) ? fs.touches : [];
      const box = document.createElement("div");
      box.appendChild(_plotHeading(`Lần chạm trên trang (${touches.length})`, "mn_touch"));

      if (touches.length === 0) {
        const m = _mnMsg("mn_touch_empty");
        const p = document.createElement("p");
        p.className = "pl-note";
        p.textContent = `${m.title} ${m.body}`.trim();
        box.appendChild(p);
      }
      const ordered = touches.slice().reverse();
      const showAll = _mnExpandedTouchMoreIds.has(fsId);
      for (const tc of showAll ? ordered : ordered.slice(0, _MN_TOUCH_INITIAL_LIMIT)) {
        const tRow = document.createElement("div");
        tRow.className = "touch";
        const chB = document.createElement("b");
        chB.textContent = `Chương ${tc.chapter_number}`;
        const right = document.createElement("div");
        const metaParts = [FORESHADOW_EVENT_ACTION_LABELS[tc.action] || ""];
        if (tc.plant_mode) metaParts.push(_mnOptLabel(FORESHADOW_PLANT_MODE_OPTIONS, tc.plant_mode));
        if (tc.payoff_mode) metaParts.push(_mnOptLabel(FORESHADOW_PAYOFF_MODE_OPTIONS, tc.payoff_mode));
        const srcKey = FORESHADOW_EVENT_SOURCE_KEYS[tc.source];
        if (srcKey) metaParts.push(_mnMsg(srcKey).title);
        right.appendChild(document.createTextNode(`${metaParts.filter(Boolean).join(" · ")} · `));
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "link";
        delBtn.textContent = "Xóa";
        delBtn.setAttribute("aria-label", `Xóa lần chạm ở chương ${tc.chapter_number}`);
        delBtn.addEventListener("click", _plotAction(`fs-tc-del-${tc.id}`, async () => {
          const m = _mnMsg("mn_touch_delete_title", { c: tc.chapter_number });
          const ok = await _uiConfirm({
            title: m.title,
            body: m.body,
            confirmLabel: m.button || "Xóa",
            danger: true,
            dangerIcon: "i-trash",
            trigger: delBtn,
          });
          if (!ok) return;
          await callApi(`/api/foreshadow_events/${tc.id}/purge`, { method: "POST" });
          patchItem(fsId, { touches: touches.filter((x) => x.id !== tc.id) });
          showToast(_mnMsg("mn_touch_deleted").title);
          focusOn(`mn-touch-${fsId}`, `mn-${fsId}-h`);
          await reloadAll();
        }));
        right.appendChild(delBtn);
        if (tc.quote) right.appendChild(_mnQuoteToggle(tc.quote));
        tRow.appendChild(chB);
        tRow.appendChild(right);
        box.appendChild(tRow);
      }

      const acts = document.createElement("div");
      acts.className = "acts";
      if (!showAll && ordered.length > _MN_TOUCH_INITIAL_LIMIT) {
        const moreBtn = makeButton(`mn-touches-${fsId}`, `Xem thêm (${ordered.length - _MN_TOUCH_INITIAL_LIMIT})`);
        moreBtn.className = "btn btn-quiet btn-sm";
        moreBtn.addEventListener("click", () => {
          _mnExpandedTouchMoreIds.add(fsId);
          refill();
          // Con trỏ đi tiếp ở lần chạm đầu tiên vừa hiện thêm
          pad.querySelectorAll(`#mn-${fsId} .touch`)[_MN_TOUCH_INITIAL_LIMIT]?.querySelector("button")?.focus();
        });
        acts.appendChild(moreBtn);
      }
      if (!isClosed) {
        const addBtn = makeButton(`mn-touch-${fsId}`, "Ghi một lần chạm", "i-plus");
        if (writtenChapters.length === 0) {
          const lockWrap = document.createElement("span");
          lockWrap.className = "locked";
          const why = document.createElement("span");
          why.className = "locked-why";
          _uiBindLockedButton(addBtn, why, _mnMsg("sh_no_chapter").title);
          lockWrap.appendChild(addBtn);
          lockWrap.appendChild(why);
          acts.appendChild(lockWrap);
        } else {
          addBtn.addEventListener("click", () => {
            _mnOpenTouchDialog({
              fs,
              writtenChapters,
              lookupMaps,
              trigger: addBtn,
              onSaved: async (saved, payload, chapterNumber) => {
                const over = { touches: [...touches, { ...payload, source: "author", ...saved, chapter_number: chapterNumber }] };
                if (payload.action === "payoff") Object.assign(over, { status: "resolved", resolved_chapter_number: chapterNumber });
                if (payload.action === "partial") over.status = "partially";
                patchItem(fsId, over);
                if (over.status === "resolved") focusOn("mn-rest-h");
                else focusOn(addBtn.id, `mn-${fsId}-h`);
                await reloadAll();
              },
              isStale,
            });
          });
          acts.appendChild(addBtn);
        }
      }
      if (acts.children.length > 0) box.appendChild(acts);

      // Việc ngoài trang gắn với mục
      const offEvents = offstageByFs.get(fsId) || [];
      if (offEvents.length > 0) {
        const offH = document.createElement("h3");
        offH.className = "pl-h";
        offH.textContent = `Việc ngoài trang (${offEvents.length})`;
        box.appendChild(offH);
        for (const oe of offEvents) {
          const p = document.createElement("p");
          p.className = "cast-line";
          const dayPrefix = oe.story_day !== null && oe.story_day !== undefined
            ? (Number(oe.story_day) <= 0 ? `Ngày ${oe.story_day}, trước khi mở truyện: ` : `Ngày ${oe.story_day}: `)
            : "";
          p.textContent = `${dayPrefix}${cleanPlotDisplayText(oe.content_display || oe.content || "", lookupMaps)}`;
          box.appendChild(p);
        }
      }
      return box;
    };

    const buildActions = (fs, isClosed) => {
      const fsId = Number(fs.id);
      const title = _mnDisplayTitle(fs, lookupMaps);
      const acts = document.createElement("div");
      acts.className = "acts";
      const editBtn = makeButton(`mn-edit-${fsId}`, "Sửa", "i-pen");
      editBtn.addEventListener("click", () => openEditor(fs, editBtn));
      acts.appendChild(editBtn);

      if (isClosed) {
        const reopenBtn = makeButton(`mn-reopen-${fsId}`, "Mở lại");
        reopenBtn.addEventListener("click", _plotAction(`fs-reopen-${fsId}`, async () => {
          const body = { status: "open", resolved_chapter_number: null };
          await callApi(`/api/foreshadows/${fsId}`, { method: "PUT", body });
          patchItem(fsId, body);
          showToast(_mnMsg("mn_reopened", { title }).title);
          focusOn(`mn-${fsId}-h`);
          await reloadAll();
        }));
        acts.appendChild(reopenBtn);
        const trashBtn = makeButton(`mn-trash-${fsId}`, "Bỏ vào thùng rác", "i-trash");
        trashBtn.classList.add("btn-quiet");
        trashBtn.addEventListener("click", trashItem(fs));
        acts.appendChild(trashBtn);
        return acts;
      }

      if (writtenMax > 0) {
        const resBtn = makeButton(`mn-done-${fsId}`, "Đánh dấu đã giải", "i-check");
        resBtn.addEventListener("click", _plotAction(`fs-resolve-${fsId}`, async () => {
          const body = { status: "resolved", resolved_chapter_number: writtenMax };
          await callApi(`/api/foreshadows/${fsId}`, { method: "PUT", body });
          patchItem(fsId, body);
          showToast(_mnMsg("mn_resolved", { c: writtenMax }).title);
          focusOn("mn-rest-h", "mn-add-btn");
          await reloadAll();
        }));
        acts.appendChild(resBtn);
      }

      const moreBtn = document.createElement("button");
      moreBtn.type = "button";
      moreBtn.id = `mn-more-${fsId}`;
      moreBtn.className = "btn btn-icon btn-sm";
      moreBtn.setAttribute("aria-label", "Việc khác với mục này");
      moreBtn.setAttribute("aria-haspopup", "menu");
      moreBtn.setAttribute("aria-expanded", "false");
      moreBtn.appendChild(_mnIcon("i-more", "ic ic-sm"));
      moreBtn.addEventListener("click", () => {
        _uiOpenMenu(moreBtn, [
          { label: "Dời hạn giải…", icon: "i-time", onClick: () => openDue(fs, moreBtn) },
          { label: "Bỏ mục này", hint: _mnMsg("mn_drop_note").title, icon: "i-ban", onClick: dropItem(fs) },
          { label: "Bỏ vào thùng rác", icon: "i-trash", danger: true, onClick: trashItem(fs) },
        ]);
      });
      acts.appendChild(moreBtn);
      return acts;
    };

    const buildDetails = (item, isClosed, body) => {
      const fs = item.fs;
      const fsId = Number(fs.id);
      body.replaceChildren();
      const autoDrop = autoDroppedById.get(fsId);
      if (fs.status === "dropped" && autoDrop) {
        const m = _mnMsg("mn_auto_dropped", {
          c: autoDrop.chapter_number,
          k: limits.minor_auto_drop_chapters,
        });
        body.appendChild(_uiRenderMessage({ kind: "info", title: m.title, body: m.body }));
      }

      const linkedFact = item.linkedFact;
      let factNode = "";
      if (linkedFact) {
        factNode = document.createElement("span");
        const fBtn = document.createElement("button");
        fBtn.type = "button";
        fBtn.className = "link";
        fBtn.textContent = linkedFact.label;
        fBtn.addEventListener("click", () => {
          if (onJumpToFact) onJumpToFact(Number(linkedFact.id));
        });
        factNode.appendChild(fBtn);
        const readerNote = linkedFact.reader_knows_from_chapter_number
          ? _mnMsg("ab_reader_from", { c: linkedFact.reader_knows_from_chapter_number }).title
          : _mnMsg("ab_reader_none").title;
        factNode.appendChild(document.createTextNode(` · ${readerNote.toLowerCase()}`));
      }

      const holder = fs.holder_character_id ? charById.get(Number(fs.holder_character_id)) : null;
      const cols = document.createElement("div");
      cols.className = "pl-cols";
      const left = document.createElement("div");
      left.appendChild(_mnMakeKv([
        ["Nội dung thật", "mn_truth", cleanPlotDisplayText(fs.content || "", lookupMaps)],
        ["Lời giải dự kiến", "mn_answer", cleanPlotDisplayText(fs.payoff_plan || "", lookupMaps)],
        ["Người mang hậu quả", "mn_bearer", holder ? holder.name : ""],
        ["Nối với sự thật", "mn_fact", factNode],
      ]));
      // Bảng "Bạn đặt và trên trang" chỉ có ở mục đang mở
      if (!isClosed) left.appendChild(_mnBuildCheckTable(fs, item.hItem, writtenMax, nextCh, actById));
      cols.appendChild(left);
      cols.appendChild(buildTouches(fs, isClosed, () => buildDetails(item, isClosed, body)));
      body.appendChild(cols);
      body.appendChild(buildActions(fs, isClosed));
    };

    const buildForeshadowRow = (item, isClosed = false) => {
      const { fs, hItem, alert } = item;
      const fsId = Number(fs.id);
      const isOpen = _mnExpandedIds.has(fsId);

      const note = [_mnOptLabel(FORESHADOW_KIND_OPTIONS, fs.kind) || "Phục bút"];
      if (fs.weight === "major") note.push("Chính");
      if (fs.status === "partially") note.push("Giải một phần");
      if (fs.status === "resolved") {
        note.push(fs.resolved_chapter_number ? `Đã giải ở chương ${fs.resolved_chapter_number}` : "Đã giải");
      } else if (fs.status === "dropped") {
        const ad = autoDroppedById.get(fsId);
        note.push(ad ? _mnMsg("mn_auto_dropped", { c: ad.chapter_number }).title : "Đã bỏ");
      }
      if (hItem && hItem.chapters_since_first_plant !== null && hItem.chapters_since_first_plant !== undefined) {
        note.push(`nuôi ${hItem.chapters_since_first_plant} chương`);
      }
      const holder = fs.holder_character_id ? charById.get(Number(fs.holder_character_id)) : null;
      if (holder) note.push(holder.name);

      const tags = [];
      if (alert) {
        const tag = _plotTag(alert.text, true);
        tag.className = `lvl ${alert.level}`;
        tags.push(tag);
      }

      const body = document.createElement("div");
      if (isOpen) buildDetails(item, isClosed, body);
      const row = _plotRow({
        id: `mn-${fsId}`,
        title: _mnDisplayTitle(fs, lookupMaps),
        note: note.join(" · "),
        tags,
        body,
        open: isOpen,
        onToggle: (open) => {
          if (open) {
            _mnExpandedIds.add(fsId);
            buildDetails(item, isClosed, body);
          } else {
            _mnExpandedIds.delete(fsId);
          }
        },
      });
      row.classList.add("mn-row", "mn-item");

      const right = row.querySelector(".srow-r");
      const { planted, resolved } = _mnCountTouches(fs, nextCh);
      const seeds = document.createElement("span");
      seeds.className = "mn-seeds";
      if (planted + resolved > 0) seeds.appendChild(_mnBuildDots(planted, resolved, _MN_ROW_MAX_DOTS));
      if (hItem) {
        const count = document.createElement("span");
        count.textContent = _mnMsg("mn_plants", {
          a: Number(hItem.plants || 0),
          b: Number(hItem.min_plants || 0),
        }).title;
        seeds.appendChild(count);
      }
      if (seeds.children.length > 0) right.appendChild(seeds);
      return row;
    };

    const buildFactRow = (item) => {
      const sf = item.sf;
      const body = document.createElement("div");
      const m = _mnMsg("mn_fact_item");
      const p = document.createElement("p");
      p.className = "pl-note";
      p.textContent = `${m.title} ${m.body}`.trim();
      body.appendChild(p);
      const acts = document.createElement("div");
      acts.className = "acts";
      const jumpBtn = makeButton(`mn-fact-${sf.id}`, m.button || "Mở ở Ai biết gì");
      jumpBtn.addEventListener("click", () => {
        if (onJumpToFact) onJumpToFact(Number(sf.id));
      });
      acts.appendChild(jumpBtn);
      body.appendChild(acts);

      const rowKey = `sf-${sf.id}`;
      const row = _plotRow({
        id: `mn-${rowKey}`,
        title: sf.label,
        note: `${item.hasMisbelief ? "Hiểu lầm" : "Bí mật"} · Xem ở Ai biết gì`,
        body,
        open: _mnExpandedIds.has(rowKey),
        onToggle: (open) => {
          if (open) _mnExpandedIds.add(rowKey);
          else _mnExpandedIds.delete(rowKey);
        },
      });
      row.classList.add("mn-item");
      return row;
    };

    const buildTrashRow = (fs) => {
      const fsId = Number(fs.id);
      const hr = document.createElement("div");
      hr.className = "hrow mn-rest-row";
      hr.id = `mn-${fsId}`;
      const left = document.createElement("span");
      const b = document.createElement("b");
      b.textContent = _mnDisplayTitle(fs, lookupMaps);
      left.appendChild(b);
      const sm = document.createElement("small");
      const dateText = _mnFormatShortDate(fs.deleted_at);
      sm.textContent = dateText
        ? _mnMsg("mn_trash_date", { date: dateText }).title
        : _mnMsg("mn_trash_plain").title;
      left.appendChild(sm);

      const rActs = document.createElement("span");
      rActs.className = "ev-r";
      const resBtn = makeButton(`mn-restore-${fsId}`, "Lấy lại");
      resBtn.addEventListener("click", _plotAction(`fs-restore-${fsId}`, async () => {
        await undelete(fs);
        focusOn(`mn-${fsId}-h`, "mn-rest-h", "mn-add-btn");
        await reloadAll();
      }));
      const purgeBtn = makeButton(`mn-purge-${fsId}`, "Xóa hẳn", "i-trash");
      purgeBtn.classList.add("btn-danger");
      purgeBtn.addEventListener("click", _plotAction(`fs-purge-${fsId}`, async () => {
        const m = _mnMsg("mn_purge_title", { title: _mnDisplayTitle(fs, lookupMaps) });
        const ok = await _uiConfirm({
          title: m.title,
          body: m.body,
          confirmLabel: m.button || "Xóa hẳn",
          danger: true,
          dangerIcon: "i-trash",
          trigger: purgeBtn,
        });
        if (!ok) return;
        await callApi(`/api/foreshadows/${fsId}/purge`, { method: "POST" });
        foreshadowsList = foreshadowsList.filter((f) => Number(f.id) !== fsId);
        focusOn("mn-rest-h", "mn-add-btn");
        await reloadAll();
      }));
      rActs.appendChild(resBtn);
      rActs.appendChild(purgeBtn);
      hr.appendChild(left);
      hr.appendChild(rActs);
      return hr;
    };

    const addGroup = (title, rows) => {
      if (rows.length === 0) return;
      const heading = document.createElement("h3");
      heading.className = "pl-h";
      heading.textContent = `${title} (${rows.length})`;
      pad.appendChild(heading);
      const list = document.createElement("div");
      list.className = "srows";
      for (const row of rows) list.appendChild(row);
      pad.appendChild(list);
    };
    const passes = (it) => _mnMatchesFilter(it, _mnActiveFilter);
    const needItems = sortedAlerts.filter(passes);
    const keepDebts = allOpenItems.filter((it) => it.alert === null && passes(it));
    const keepFacts = factItems.filter(passes);
    addGroup("Cần để ý ngay", needItems.map((it) => buildForeshadowRow(it)));
    addGroup("Đang ủ và theo dõi", [
      ...keepDebts.map((it) => buildForeshadowRow(it)),
      ...keepFacts.map(buildFactRow),
    ]);
    if (needItems.length + keepDebts.length + keepFacts.length === 0 && (activeDebts.length > 0 || standaloneFacts.length > 0)) {
      const emptyF = document.createElement("p");
      emptyF.className = "pl-note";
      emptyF.textContent = _mnMsg("mn_filter_empty").title;
      pad.appendChild(emptyF);
    }

    const closedItems = closedDebts.map((fs) => ({ ...describe(fs), hItem: null, alert: null })).filter(passes);
    const restCount = closedItems.length + trashedDebts.length;
    if (restCount > 0) {
      const restBody = document.createElement("div");
      for (const it of closedItems) restBody.appendChild(buildForeshadowRow(it, true));
      for (const fs of trashedDebts) restBody.appendChild(buildTrashRow(fs));
      const rest = document.createElement("div");
      rest.className = "srows pl-end";
      rest.appendChild(_plotRow({
        id: "mn-rest",
        title: _mnMsg("mn_group_done", { k: restCount }).title,
        body: restBody,
        open: _mnRestExpanded,
        onToggle: (open) => { _mnRestExpanded = open; },
      }));
      pad.appendChild(rest);
    }

    restoreFocus();
    applyFocus();
    revealShown();
  };

  _uiKeepOneOpen(pad, "mn-item");
  if (typeof _worldRegisterDirtyGuard === "function") {
    _worldRegisterDirtyGuard(
      () => Boolean(_mnActiveDirtyCheck && _mnActiveDirtyCheck.isDirty()),
      () => (_mnActiveDirtyCheck && _mnActiveDirtyCheck.label) || "mục mạch ngầm"
    );
  }
  renderContents();
  if (isStale()) return;
  container.replaceChildren(screen);
  revealShown();
}
