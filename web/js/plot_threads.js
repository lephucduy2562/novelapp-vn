/* ==========================================================================
   plot_threads.js — Khu Cốt truyện › Tuyến truyện (#/world/plot_threads)
   ========================================================================== */

const PLOT_THREAD_STATUS_OPTIONS = [
  { value: "planned", label: "Dự định" },
  { value: "active", label: "Đang viết" },
  { value: "dropped", label: "Tạm gác" },
  { value: "done", label: "Đã xong" },
];

const PLOT_THREAD_LEVEL_OPTIONS = [
  { value: "main", label: "Chính" },
  { value: "sub", label: "Phụ" },
];

const PLOT_THREAD_STAKES_OPTIONS = [
  { value: "low", label: "Thấp" },
  { value: "medium", label: "Vừa" },
  { value: "high", label: "Cao" },
];

const _SVG_NS_PT = "http://www.w3.org/2000/svg";

let _ptLoadGen = 0;
let _ptExpandedIds = new Set();
let _ptRestExpanded = false;
const _ptCreatedIds = new WeakMap();
const _ptSaving = new WeakSet();

if (typeof _uiRegisterBookChangeCleanup === "function") {
  _uiRegisterBookChangeCleanup(() => {
    _ptExpandedIds = new Set();
    _ptRestExpanded = false;
  });
}

function _ptMsg(key, params = null, fallback = "") {
  if (typeof _uiGetMessage === "function") {
    const m = _uiGetMessage(key, params);
    if (m && m.title) return m;
  }
  return { title: fallback || key, body: "", button: "" };
}

function _ptIcon(symbolId, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") {
    return _uiCreateIcon(symbolId, cls);
  }
  const s = document.createElement("span");
  s.className = cls;
  s.setAttribute("aria-hidden", "true");
  return s;
}

function _ptInfoBtn(key, fallback) {
  if (typeof _uiCreateInfoButton === "function") {
    return _uiCreateInfoButton(key, fallback);
  }
  const b = document.createElement("button");
  b.type = "button";
  b.className = "i-btn";
  b.setAttribute("data-info", key);
  b.textContent = "i";
  return b;
}

function _ptStatusLabel(statusValue) {
  const found = PLOT_THREAD_STATUS_OPTIONS.find((o) => o.value === statusValue);
  return found ? found.label : statusValue || "";
}

function _ptLevelLabel(levelValue) {
  const found = PLOT_THREAD_LEVEL_OPTIONS.find((o) => o.value === levelValue);
  return found ? found.label : levelValue || "";
}

function _ptStakesLabel(stakesValue) {
  const found = PLOT_THREAD_STAKES_OPTIONS.find((o) => o.value === stakesValue);
  return found ? found.label : stakesValue || "";
}

function _ptFormatChapterList(nums) {
  const sorted = Array.from(new Set((nums || []).map((n) => Number(n)).filter((n) => Number.isFinite(n) && n >= 1))).sort((a, b) => a - b);
  if (sorted.length === 0) return "";
  if (sorted.length <= 12) return sorted.join(", ");
  const parts = [];
  let start = sorted[0];
  let prev = sorted[0];
  for (let i = 1; i < sorted.length; i += 1) {
    if (sorted[i] === prev + 1) {
      prev = sorted[i];
    } else {
      parts.push(start === prev ? String(start) : `${start}–${prev}`);
      start = sorted[i];
      prev = sorted[i];
    }
  }
  parts.push(start === prev ? String(start) : `${start}–${prev}`);
  return parts.join(", ");
}

function _ptBuildBookMeta(overviewData, threadsList) {
  const writtenSet = new Set();
  const acts = [];
  let maxCh = 0;

  const ovActs =
    overviewData && Array.isArray(overviewData.plot_units)
      ? overviewData.plot_units
      : [];
  for (const act of ovActs) {
    const nums = [];
    for (const ch of act.chapters || []) {
      const n = Number(ch.number);
      if (n >= 1) {
        nums.push(n);
        if (ch.has_text) writtenSet.add(n);
        if (n > maxCh) maxCh = n;
      }
    }
    for (const pn of act.planned_chapter_numbers || []) {
      const n = Number(pn);
      if (n >= 1) {
        nums.push(n);
        if (n > maxCh) maxCh = n;
      }
    }
    if (nums.length > 0) {
      acts.push({
        n: act.act_number || acts.length + 1,
        from: Math.min(...nums),
        to: Math.max(...nums),
      });
    }
  }
  const unassigned =
    overviewData && Array.isArray(overviewData.unassigned_chapters)
      ? overviewData.unassigned_chapters
      : [];
  for (const ch of unassigned) {
    const n = Number(ch.number);
    if (n >= 1) {
      if (ch.has_text) writtenSet.add(n);
      if (n > maxCh) maxCh = n;
    }
  }
  const totalFromOv =
    overviewData &&
    overviewData.progress_counts &&
    Number(overviewData.progress_counts.planned_total_chapters || 0);
  if (totalFromOv > maxCh) maxCh = totalFromOv;

  for (const t of threadsList || []) {
    for (const n of t.progress_chapter_numbers || []) {
      if (Number(n) > maxCh) maxCh = Number(n);
    }
  }

  return {
    total: Math.max(maxCh, 1),
    writtenSet,
    acts,
  };
}

/** Dải vạch cả sách, rộng chừng `width` điểm ảnh. Vạch cao dày từ 1,4 tới 6 điểm ảnh để sách nào cũng đọc được. */
function _ptBuildBookStrip(progressNums, meta, width, label = "") {
  const hasSet = new Set((progressNums || []).map((n) => Number(n)));
  const total = meta.total;
  const full = total * 3;
  const px = full / width;
  const barWidth = Math.max(px * 1.4, Math.min(2, px * 6));
  const tickWidth = Math.min(2, px * 8);
  const wrap = document.createElement("span");
  wrap.className = "strip-w";

  const svg = document.createElementNS(_SVG_NS_PT, "svg");
  svg.setAttribute("class", "strip");
  svg.setAttribute("viewBox", `0 0 ${full} 14`);
  svg.setAttribute("preserveAspectRatio", "none");
  if (label) {
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", label);
  } else {
    svg.setAttribute("aria-hidden", "true");
  }
  const addRect = (cls, x, y, rectWidth, height) => {
    const rect = document.createElementNS(_SVG_NS_PT, "rect");
    if (cls) rect.setAttribute("class", cls);
    rect.setAttribute("x", String(x));
    rect.setAttribute("y", String(y));
    rect.setAttribute("width", String(rectWidth));
    rect.setAttribute("height", String(height));
    svg.appendChild(rect);
    return rect;
  };

  for (let n = 1; n <= total; n += 1) {
    if (!hasSet.has(n) && meta.writtenSet.has(n)) addRect("", (n - 1) * 3 + 1 - tickWidth / 2, 12, tickWidth, 2);
  }
  for (const a of meta.acts) {
    if (a.from > 1) addRect("sep", (a.from - 1) * 3 - 0.7, 0, px * 0.8, 14);
  }
  for (let n = 1; n <= total; n += 1) {
    if (!hasSet.has(n)) continue;
    const x = Math.min(full - barWidth, Math.max(0, (n - 1) * 3 + 1 - barWidth / 2));
    addRect("o", x, 2, barWidth, 12).setAttribute("data-ch", String(n));
  }

  wrap.appendChild(svg);
  return wrap;
}

/** Tên các hồi đứng thẳng dưới dải vạch, kể cả khi có chương chưa thuộc hồi nào. */
function _ptBuildActBarTable(meta) {
  if (!meta.acts.length) return null;
  const tbl = document.createElement("table");
  tbl.className = "thr-acts";
  tbl.setAttribute("aria-hidden", "true");
  const colgroup = document.createElement("colgroup");
  const tbody = document.createElement("tbody");
  const tr = document.createElement("tr");

  let next = 1;
  const addCell = (span, text) => {
    const col = document.createElement("col");
    col.setAttribute("span", String(span));
    colgroup.appendChild(col);
    const td = document.createElement("td");
    td.setAttribute("colspan", String(span));
    if (text) td.textContent = text;
    else td.className = "gap";
    tr.appendChild(td);
  };
  for (const a of meta.acts.slice().sort((x, y) => x.from - y.from)) {
    const from = Math.max(next, a.from);
    if (a.to < from) continue;
    if (from > next) addCell(from - next, "");
    const span = a.to - from + 1;
    // Hồi quá hẹp thì chỉ ghi số.
    addCell(span, span / meta.total < 0.08 ? String(a.n) : `Hồi ${a.n}`);
    next = a.to + 1;
  }
  if (next <= meta.total) addCell(meta.total - next + 1, "");
  tbody.appendChild(tr);
  tbl.appendChild(colgroup);
  tbl.appendChild(tbody);
  return tbl;
}

/** Trải cây tuyến theo thứ tự cha trước con. Tuyến có cha ở thùng rác vẫn phải có trong danh sách. */
function _ptFlatten(threads) {
  const active = threads.filter((t) => t.deleted === 0);
  const ids = new Set(active.map((t) => Number(t.id)));
  const seen = new Set();
  const rows = [];
  const visit = (t) => {
    if (seen.has(Number(t.id))) return;
    seen.add(Number(t.id));
    rows.push(t);
    for (const kid of active) {
      if (kid.parent_id != null && Number(kid.parent_id) === Number(t.id)) visit(kid);
    }
  };
  for (const t of active) if (t.parent_id == null || !ids.has(Number(t.parent_id))) visit(t);
  return rows;
}

function _ptShowFieldErr(errSlot, text) {
  errSlot.replaceChildren();
  const box = document.createElement("div");
  box.className = "f-error";
  box.setAttribute("role", "alert");
  box.appendChild(_ptIcon("i-warn", "ic ic-sm"));
  box.appendChild(document.createTextNode(text));
  errSlot.appendChild(box);
}

function _ptParsePositiveIntOrNull(raw) {
  const s = String(raw || "").trim();
  if (s === "") return { ok: true, value: null };
  if (!/^\d+$/.test(s)) return { ok: false, value: null };
  const n = parseInt(s, 10);
  if (!Number.isSafeInteger(n) || n < 1) return { ok: false, value: null };
  return { ok: true, value: n };
}

function _ptBuildThreadForm({
  bookId,
  treeMaps,
  existingThread,
  draftState,
  onCancel,
  onSaved,
  idPrefix,
}) {
  const isEdit = Boolean(existingThread);
  const form = document.createElement("form");
  form.className = "fb-edit pl-form pt-form";
  form.autocomplete = "off";

  const pair = () => {
    const box = document.createElement("div");
    box.className = "pl-two";
    form.appendChild(box);
    return box;
  };

  const makeWrap = (labelText, infoKey, htmlForId = null) => {
    const field = document.createElement("div");
    field.className = "field";
    const lbl = document.createElement(htmlForId ? "label" : "span");
    lbl.className = "f-label";
    if (htmlForId) lbl.setAttribute("for", htmlForId);
    lbl.textContent = labelText;
    if (infoKey) {
      lbl.appendChild(document.createTextNode(" "));
      lbl.appendChild(_ptInfoBtn(infoKey, labelText));
    }
    field.appendChild(lbl);
    const errSlot = document.createElement("div");
    return { field, errSlot };
  };

  const nameRow = pair();

  // 1. Tiêu đề
  const titleId = `${idPrefix}-t`;
  const titleF = makeWrap("Tiêu đề", "th_title", titleId);
  const titleIn = document.createElement("input");
  titleIn.type = "text";
  titleIn.id = titleId;
  titleIn.className = "input";
  titleIn.setAttribute("spellcheck", "false");
  titleIn.value = draftState.title;
  titleIn.addEventListener("input", () => {
    draftState.title = titleIn.value;
    titleF.errSlot.replaceChildren();
  });
  titleF.field.appendChild(titleIn);
  titleF.field.appendChild(titleF.errSlot);
  nameRow.appendChild(titleF.field);

  // 2. Thuộc tuyến cha
  const parentId = `${idPrefix}-p`;
  const parentF = makeWrap("Thuộc tuyến cha", "th_parent", parentId);
  const parentSel = document.createElement("select");
  parentSel.id = parentId;
  parentSel.className = "input select";
  const parentOptions =
    typeof _getValidTreeParentOptions === "function"
      ? _getValidTreeParentOptions(treeMaps, isEdit ? existingThread.id : null)
      : [{ value: "", label: "(Không có, là tuyến gốc)" }];
  for (const optItem of parentOptions) {
    const opt = document.createElement("option");
    opt.value = optItem.value;
    opt.textContent = optItem.label;
    if (optItem.value === String(draftState.parent_id)) opt.selected = true;
    parentSel.appendChild(opt);
  }
  parentSel.addEventListener("change", () => {
    draftState.parent_id = parentSel.value;
    parentF.errSlot.replaceChildren();
  });
  parentF.field.appendChild(parentSel);
  parentF.field.appendChild(parentF.errSlot);
  nameRow.appendChild(parentF.field);

  // 3. Trạng thái (segmented)
  const buildSeg = (labelText, infoKey, options, key) => {
    const wrap = makeWrap(labelText, infoKey, null);
    const seg = document.createElement("div");
    seg.className = "seg";
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", labelText);
    const btns = [];
    for (const opt of options) {
      const b = document.createElement("button");
      b.type = "button";
      b.id = `${idPrefix}-${key}-${opt.value}`;
      b.setAttribute("aria-pressed", draftState[key] === opt.value ? "true" : "false");
      b.textContent = opt.label;
      b.addEventListener("click", () => {
        draftState[key] = opt.value;
        for (const other of btns) other.setAttribute("aria-pressed", other === b ? "true" : "false");
      });
      btns.push(b);
      seg.appendChild(b);
    }
    wrap.field.appendChild(seg);
    return wrap.field;
  };
  // Hai ô chữ đứng trước, các lựa chọn và số chương đứng sau.
  const textRow = document.createElement("div");
  form.appendChild(textRow);
  const pickRow = document.createElement("div");
  pickRow.className = "pt-picks";
  form.appendChild(pickRow);
  pickRow.appendChild(buildSeg("Trạng thái", "th_state", PLOT_THREAD_STATUS_OPTIONS, "status"));
  pickRow.appendChild(buildSeg("Mức", "th_lvl", PLOT_THREAD_LEVEL_OPTIONS, "level"));
  pickRow.appendChild(buildSeg("Độ nặng", "th_weight", PLOT_THREAD_STAKES_OPTIONS, "stakes"));

  const chapterRow = pair();

  // 6. Chương mở
  const openId = `${idPrefix}-o`;
  const openF = makeWrap("Chương mở", "th_open", openId);
  const openIn = document.createElement("input");
  openIn.type = "text";
  openIn.inputMode = "numeric";
  openIn.id = openId;
  openIn.className = "input";
  openIn.value = draftState.opened_chapter_number;
  openIn.addEventListener("input", () => {
    draftState.opened_chapter_number = openIn.value;
    openF.errSlot.replaceChildren();
  });
  openF.field.appendChild(openIn);
  openF.field.appendChild(openF.errSlot);
  chapterRow.appendChild(openF.field);

  // 7. Chương đóng
  const closeId = `${idPrefix}-c`;
  const closeF = makeWrap("Chương đóng", "th_close", closeId);
  const closeIn = document.createElement("input");
  closeIn.type = "text";
  closeIn.inputMode = "numeric";
  closeIn.id = closeId;
  closeIn.className = "input";
  closeIn.value = draftState.closed_chapter_number;
  closeIn.addEventListener("input", () => {
    draftState.closed_chapter_number = closeIn.value;
    closeF.errSlot.replaceChildren();
  });
  closeF.field.appendChild(closeIn);
  closeF.field.appendChild(closeF.errSlot);
  chapterRow.appendChild(closeF.field);

  const chapterNote = document.createElement("p");
  chapterNote.className = "pl-note";
  chapterNote.textContent = _ptMsg("th_chapters_optional").title;
  form.appendChild(chapterNote);

  // 8. Câu hỏi của tuyến
  const qId = `${idPrefix}-q`;
  const qF = makeWrap("Câu hỏi của tuyến", "th_q", qId);
  const qIn = document.createElement("input");
  qIn.type = "text";
  qIn.id = qId;
  qIn.className = "input";
  qIn.setAttribute("spellcheck", "false");
  qIn.value = draftState.question;
  qIn.addEventListener("input", () => {
    draftState.question = qIn.value;
    qF.errSlot.replaceChildren();
  });
  qF.field.appendChild(qIn);
  qF.field.appendChild(qF.errSlot);
  textRow.appendChild(qF.field);

  // 9. Nội dung
  const nId = `${idPrefix}-n`;
  const nF = makeWrap("Nội dung", "th_content", nId);
  const nIn = document.createElement("textarea");
  nIn.id = nId;
  nIn.className = "textarea autogrow";
  nIn.rows = 3;
  nIn.setAttribute("spellcheck", "false");
  nIn.value = draftState.content;
  nIn.addEventListener("input", () => {
    draftState.content = nIn.value;
    nF.errSlot.replaceChildren();
    if (typeof _uiAutoGrowTextarea === "function") _uiAutoGrowTextarea(nIn);
  });
  nF.field.appendChild(nIn);
  nF.field.appendChild(nF.errSlot);
  textRow.appendChild(nF.field);

  const foot = document.createElement("div");
  foot.className = "fb-foot pt-foot-gap";
  const saveBtn = document.createElement("button");
  saveBtn.type = "submit";
  saveBtn.className = "btn btn-primary";
  saveBtn.dataset.act = "th-save";
  saveBtn.textContent = "Lưu";
  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "btn";
  cancelBtn.dataset.act = "th-cancel";
  cancelBtn.textContent = "Thôi";
  cancelBtn.addEventListener("click", () => onCancel());
  foot.appendChild(saveBtn);
  foot.appendChild(cancelBtn);
  form.appendChild(foot);

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (_ptSaving.has(draftState)) return;
    const titleVal = draftState.title.trim();
    const qVal = draftState.question.trim();
    const cVal = draftState.content.trim();
    const oParsed = _ptParsePositiveIntOrNull(draftState.opened_chapter_number);
    const clParsed = _ptParsePositiveIntOrNull(draftState.closed_chapter_number);
    let bad = false;

    if (!titleVal) {
      _ptShowFieldErr(titleF.errSlot, _ptMsg("th_title_empty").title);
      bad = true;
    } else if (titleVal.length > 200) {
      _ptShowFieldErr(titleF.errSlot, _ptMsg("th_title_long").title);
      bad = true;
    }
    if (qVal.length > 1000) {
      _ptShowFieldErr(qF.errSlot, _ptMsg("th_q_long").title);
      bad = true;
    }
    if (cVal.length > 10000) {
      _ptShowFieldErr(nF.errSlot, _ptMsg("th_content_long").title);
      bad = true;
    }
    if (!oParsed.ok) {
      _ptShowFieldErr(openF.errSlot, _ptMsg("th_ch_invalid").title);
      bad = true;
    }
    if (!clParsed.ok) {
      _ptShowFieldErr(closeF.errSlot, _ptMsg("th_ch_invalid").title);
      bad = true;
    }
    if (bad) return;

    const parentVal = draftState.parent_id !== "" ? Number(draftState.parent_id) : null;
    const matches = _plotSaveTicket(draftState);
    const giveFocusBack = _plotHoldFocus();
    _ptSaving.add(draftState);
    saveBtn.disabled = true;
    cancelBtn.disabled = true;
    try {
      const targetId = isEdit ? existingThread.id : _ptCreatedIds.get(draftState);
      if (targetId) {
        const body = {
          title: titleVal,
          parent_id: parentVal,
          status: draftState.status,
          level: draftState.level,
          stakes: draftState.stakes,
          opened_chapter_number: oParsed.value,
          closed_chapter_number: clParsed.value,
          question: qVal,
          content: cVal,
        };
        await callApi(`/api/plot_threads/${targetId}`, {
          method: "PUT",
          body,
          silentError: true,
        });
        showToast(_ptMsg("th_saved").title);
        await onSaved(matches, { id: Number(targetId), ...body });
      } else {
        const body = {
          parent_id: parentVal,
          title: titleVal,
          content: cVal,
          status: draftState.status,
          question: qVal,
          level: draftState.level,
          stakes: draftState.stakes,
        };
        const created = await callApi(`/api/books/${bookId}/plot_threads`, {
          method: "POST",
          body,
          silentError: true,
        });
        _ptCreatedIds.set(draftState, created.id);
        if (created && created.id && (oParsed.value !== null || clParsed.value !== null)) {
          await callApi(`/api/plot_threads/${created.id}`, {
            method: "PUT",
            body: {
              opened_chapter_number: oParsed.value,
              closed_chapter_number: clParsed.value,
            },
            silentError: true,
          });
        }
        showToast(_ptMsg("th_added", { title: titleVal }).title);
        await onSaved(matches, {
          id: Number(created.id),
          ...body,
          opened_chapter_number: oParsed.value,
          closed_chapter_number: clParsed.value,
        });
      }
    } catch (err) {
      const code = err && err.code;
      if (code === "er_parent_loop") {
        _ptShowFieldErr(parentF.errSlot, _ptMsg("th_parent_invalid").title);
      } else if (code === "th_depth") {
        _ptShowFieldErr(parentF.errSlot, _ptMsg("th_depth").title);
      } else if (code === "th_parent_trashed") {
        _ptShowFieldErr(parentF.errSlot, _ptMsg("th_parent_trashed").title);
      } else if (code === "th_move_both") {
        showToast(_ptMsg("th_move_both").title, true);
      } else if (code === "er_trashed") {
        const msg = _ptMsg("er_trashed", { thing: "tuyến cha" });
        _ptShowFieldErr(parentF.errSlot, msg.title);
      } else if (code === "th_title_empty" || code === "th_title_long") {
        _ptShowFieldErr(titleF.errSlot, _ptMsg(code).title);
      } else if (code === "th_q_long") {
        _ptShowFieldErr(qF.errSlot, _ptMsg(code).title);
      } else if (code === "th_content_long") {
        _ptShowFieldErr(nF.errSlot, _ptMsg(code).title);
      } else if (code === "th_ch_invalid") {
        _ptShowFieldErr(closeF.errSlot, _ptMsg(code).title);
      } else {
        showToast(_uiGetUserErrorText(err, "er_unknown"), true);
      }
    } finally {
      _ptSaving.delete(draftState);
      saveBtn.disabled = false;
      cancelBtn.disabled = false;
      giveFocusBack();
    }
  });

  return { form, focusInput: titleIn };
}

/**
 * Dựng màn Tuyến truyện (#/world/plot_threads).
 */
async function renderPlotThreadsSubsection(container, selectedBook, options = {}) {
  const extStale = typeof options.isStaleLoad === "function" ? options.isStaleLoad : () => false;
  const myGen = ++_ptLoadGen;
  const isStale = () => myGen !== _ptLoadGen || extStale();

  let threadsList = [];
  let healthData = null;
  let overviewData = null;
  let focusDraft = null;

  const fetchAll = async () => {
    const [tRes, hRes, ovRes] = await Promise.all([
      callApi(`/api/books/${selectedBook.id}/plot_threads?include_deleted=true`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/plot_thread_health`, { silentError: true }),
      callApi(`/api/books/${selectedBook.id}/overview`, { silentError: true }),
    ]);
    return () => {
      threadsList = tRes;
      healthData = hRes;
      overviewData = ovRes;
    };
  };
  const loader = _plotLoader("plot_threads", selectedBook.id, isStale, fetchAll, () => renderContents());
  const reloadAll = loader.reload;
  await loader.start();
  if (isStale()) return;

  let isAdding = false;
  let addDraft = null;
  let addOrig = null;
  let editingId = null;
  let editDraft = null;
  let editOrig = null;

  const isDirty = () => {
    if (isAdding && addDraft && addOrig) {
      return Object.keys(addOrig).some((k) => String(addDraft[k]) !== String(addOrig[k]));
    }
    if (editingId !== null && editDraft && editOrig) {
      return Object.keys(editOrig).some((k) => String(editDraft[k]) !== String(editOrig[k]));
    }
    return false;
  };

  const getDirtyLabel = () => {
    if (isAdding) return "tuyến mới";
    if (editingId !== null) {
      const t = threadsList.find((x) => Number(x.id) === editingId);
      return t ? `tuyến "${t.title}"` : "tuyến đang sửa";
    }
    return "thay đổi";
  };

  const confirmDiscard = async () => {
    if (!isDirty()) return true;
    if (typeof _worldConfirmDiscardUnsaved === "function") {
      return _worldConfirmDiscardUnsaved(getDirtyLabel());
    }
    return true;
  };

  const makeEmptyDraft = (parentId = null) => ({
    title: "",
    parent_id: parentId !== null && parentId !== undefined ? String(parentId) : "",
    status: "planned",
    level: "sub",
    stakes: "medium",
    opened_chapter_number: "",
    closed_chapter_number: "",
    question: "",
    content: "",
  });

  const makeDraftFromThread = (t) => ({
    title: t.title || "",
    parent_id: t.parent_id !== null && t.parent_id !== undefined ? String(t.parent_id) : "",
    status: t.status || "planned",
    level: t.level || "sub",
    stakes: t.stakes || "medium",
    opened_chapter_number: t.opened_chapter_number !== null && t.opened_chapter_number !== undefined ? String(t.opened_chapter_number) : "",
    closed_chapter_number: t.closed_chapter_number !== null && t.closed_chapter_number !== undefined ? String(t.closed_chapter_number) : "",
    question: t.question || "",
    content: t.content || "",
  });

  const headAddBtn = document.createElement("button");
  headAddBtn.type = "button";
  headAddBtn.className = "btn";
  headAddBtn.id = "pt-add-btn";
  headAddBtn.appendChild(_ptIcon("i-plus", "ic ic-sm"));
  headAddBtn.appendChild(document.createTextNode("Thêm tuyến"));

  const { screen, nextSlot, pad } = _buildWorldAreaShell({
    book: selectedBook,
    area: "plot",
    activeTab: "plot_threads",
    headActions: [headAddBtn],
    narrow: false,
  });

  // Con trỏ cho lần vẽ tới: lấy chỗ đầu tiên còn trên màn. Người viết đang ở một ô khác thì không giành.
  let focusNext = [];
  const focusOn = (...ids) => {
    focusNext = ids;
  };
  const applyFocus = () => {
    const ids = focusNext;
    focusNext = [];
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    ids.map((id) => id && document.getElementById(id)).find(Boolean)?.focus();
  };

  // Ghi xong thì đổi ngay bản đang giữ, để lần tải lại có hỏng cũng không mời làm lại việc ấy.
  const patchThreads = (ids, over) => {
    threadsList = threadsList.map((t) => (ids.has(Number(t.id)) ? { ...t, ...over } : t));
  };
  const branchOf = (tid) =>
    _getTreeAllDescendants(_buildWorldTreeMaps(threadsList).childrenByParent, tid);

  let openedFrom = "";
  const openAdd = async (parentId = null) => {
    const from = parentId === null ? "pt-add-btn" : `pt-sub-${parentId}`;
    if (!(await confirmDiscard())) return;
    openedFrom = from;
    isAdding = true;
    editingId = null;
    addOrig = makeEmptyDraft(parentId);
    addDraft = Object.assign({}, addOrig);
    focusDraft = addDraft;
    renderContents();
    if (typeof pad.scrollIntoView === "function") pad.querySelector(".pt-add-card")?.scrollIntoView({ block: "nearest" });
  };

  headAddBtn.addEventListener("click", () => openAdd(null));

  const onSaved = async (matches, saved) => {
    const old = threadsList.find((t) => Number(t.id) === saved.id);
    if (old) patchThreads(new Set([saved.id]), saved);
    else {
      threadsList = [...threadsList, {
        source: "user", deleted: 0, deleted_with_parent: 0, position: threadsList.length + 1,
        progress_chapter_numbers: [], ...saved,
      }];
    }
    if (matches(isAdding ? addDraft : editDraft)) {
      if (editingId !== null) _ptExpandedIds = new Set([saved.id]);
      isAdding = false;
      editingId = null;
      addDraft = addOrig = editDraft = editOrig = null;
      if (["done", "dropped"].includes(saved.status)) _ptRestExpanded = true;
      focusOn(`pt-${saved.id}-h`, "pt-add-btn");
    }
    await reloadAll();
  };

  /** Mở một tuyến ở bất cứ nhóm nào, cuộn tới và đặt con trỏ vào đó. */
  const showThread = (tid) => {
    const t = threadsList.find((x) => Number(x.id) === tid);
    if (!t) return;
    if (t.deleted || ["done", "dropped"].includes(t.status)) _ptRestExpanded = true;
    _ptExpandedIds = new Set([tid]);
    renderContents();
    const row = pad.querySelector(`#pt-${tid}`);
    if (row && typeof row.scrollIntoView === "function") row.scrollIntoView({ block: "start" });
    row?.querySelector("button")?.focus({ preventScroll: true });
  };

  const focusNewForm = (draft, input) => {
    if (focusDraft !== draft) return;
    focusDraft = null;
    setTimeout(() => {
      if (input.isConnected && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) input.focus();
    }, 0);
  };

  const renderContents = () => {
    const restore = _plotRememberFocus(pad);
    pad.replaceChildren();
    headAddBtn.hidden = loader.showError(pad, "tuyến truyện");
    if (headAddBtn.hidden) {
      nextSlot.replaceChildren();
      return;
    }

    const treeMaps = _buildWorldTreeMaps(threadsList);
    const { nodesById, childrenByParent } = treeMaps;
    const flatRows = _ptFlatten(threadsList);
    const meta = _ptBuildBookMeta(overviewData, threadsList);

    const overdueById = new Map();
    const overdueList = healthData && Array.isArray(healthData.overdue) ? healthData.overdue : [];
    for (const o of overdueList) {
      if (o && o.plot_thread_id !== undefined) overdueById.set(Number(o.plot_thread_id), o);
    }
    const dormantById = new Map();
    const dormantList = healthData && Array.isArray(healthData.dormant) ? healthData.dormant : [];
    for (const d of dormantList) {
      if (d && d.plot_thread_id !== undefined) dormantById.set(Number(d.plot_thread_id), d);
    }
    const nextChNum =
      healthData && healthData.next_chapter_number
        ? Number(healthData.next_chapter_number)
        : meta.writtenSet.size > 0
          ? Math.max(...meta.writtenSet) + 1
          : 1;

    const activeThreads = threadsList.filter((t) => t.deleted === 0);
    const activeMainCount = activeThreads.filter((t) => t.status === "active" && t.level === "main").length;
    const activeSubCount = activeThreads.filter((t) => t.status === "active" && t.level === "sub").length;
    let mainCap = 3;
    let subCap = 8;
    const warningsList = healthData && Array.isArray(healthData.warnings) ? healthData.warnings : [];
    for (const w of warningsList) {
      const msg = String((w && w.message) || "");
      const mCap = /nên không quá\s+(\d+)/i.exec(msg);
      if (mCap) {
        const parsedCap = parseInt(mCap[1], 10);
        if (parsedCap >= 1) {
          if (/tuyến chính/i.test(msg)) mainCap = parsedCap;
          else if (/tuyến phụ/i.test(msg)) subCap = parsedCap;
        }
      }
    }

    // Dòng Việc tiếp theo (UI_TEXT.next.threads)
    const state = {};
    let focusTargetId = null;
    if (isAdding || editingId !== null) {
      const tTitle = isAdding
        ? (addDraft && addDraft.title.trim()) || "mới"
        : (editDraft && editDraft.title.trim()) || "";
      state.editing = { title: tTitle };
    } else if (overdueList.length > 0) {
      const top = overdueList[0];
      focusTargetId = Number(top.plot_thread_id);
      state.overdue = { title: top.title, c: top.closed_chapter_number, next: nextChNum };
    } else {
      const dormantMain = dormantList.find((d) => d.level === "main");
      const dormantSub = dormantList.find((d) => d.level !== "main");
      if (dormantMain) {
        focusTargetId = Number(dormantMain.plot_thread_id);
        state.dormant_main = { title: dormantMain.title, k: dormantMain.rest_chapters, next: nextChNum };
      } else if (activeMainCount > mainCap) {
        state.count = { k: activeMainCount, level: "chính", cap: mainCap };
      } else if (activeSubCount > subCap) {
        state.count = { k: activeSubCount, level: "phụ", cap: subCap };
      } else if (dormantSub) {
        focusTargetId = Number(dormantSub.plot_thread_id);
        state.dormant_sub = { title: dormantSub.title, k: dormantSub.rest_chapters };
      } else if (activeThreads.length === 0) {
        state.empty = true;
      } else {
        state.nothing = true;
      }
    }

    if (typeof _worldMountNextBar === "function") {
      _worldMountNextBar(nextSlot, "threads", state, {}, (chosen) => {
        if (!chosen) return;
        if ((chosen.id === "overdue" || chosen.id === "dormant_main" || chosen.id === "dormant_sub") && focusTargetId) {
          showThread(focusTargetId);
        } else if (chosen.id === "empty") {
          openAdd(null);
        }
      });
    }

    // Cảnh báo quá số tuyến nên có
    if (activeMainCount > mainCap && typeof _uiRenderMessage === "function") {
      const m = _ptMsg("th_count_main", { k: activeMainCount, cap: mainCap });
      const box = _uiRenderMessage({ kind: "warn", title: m.title, body: m.body });
      box.classList.add("pt-msg-gap");
      pad.appendChild(box);
    }
    if (activeSubCount > subCap && typeof _uiRenderMessage === "function") {
      const m = _ptMsg("th_count_sub", { k: activeSubCount, cap: subCap });
      const box = _uiRenderMessage({ kind: "warn", title: m.title, body: m.body });
      box.classList.add("pt-msg-gap");
      pad.appendChild(box);
    }

    // Biểu mẫu thêm tuyến tại chỗ
    if (isAdding && addDraft) {
      const addCard = document.createElement("section");
      addCard.className = "pt-add-card";
      const h2 = document.createElement("h2");
      h2.className = "pl-title";
      h2.textContent = addDraft.parent_id ? "Thêm tuyến con" : "Thêm tuyến mới";
      addCard.appendChild(h2);
      const { form, focusInput } = _ptBuildThreadForm({
        bookId: selectedBook.id,
        treeMaps,
        existingThread: null,
        draftState: addDraft,
        idPrefix: "pt-add",
        onCancel: async () => {
          if (!(await confirmDiscard())) return;
          const wasCreated = _ptCreatedIds.has(addDraft);
          isAdding = false;
          addDraft = null;
          addOrig = null;
          focusOn(openedFrom, "pt-add-btn");
          renderContents();
          // Tuyến đã tạo xong trước khi lưu số chương lỗi thì phải hiện ra.
          if (wasCreated) await reloadAll();
        },
        onSaved,
      });
      addCard.appendChild(form);
      pad.appendChild(addCard);
      focusNewForm(addDraft, focusInput);
    }

    if (activeThreads.length === 0 && !isAdding) {
      const m = _ptMsg("th_empty");
      pad.appendChild(
        _uiRenderEmpty({
          picture: "bamboo",
          title: m.title,
          body: m.body,
          buttonLabel: m.button,
          onButton: () => openAdd(null),
        })
      );
    }

    // Chia ba nhóm. Cần để ý xếp đúng thứ tự máy chủ đưa: quá chương đóng trước, đứng yên sau.
    const activeById = new Map(flatRows.filter((t) => t.status === "active").map((t) => [Number(t.id), t]));
    const watchRows = [...new Set([...overdueById.keys(), ...dormantById.keys()])]
      .map((tid) => activeById.get(tid))
      .filter(Boolean);
    const watchIds = new Set(watchRows.map((t) => Number(t.id)));
    const normalRows = flatRows.filter(
      (t) => (t.status === "active" || t.status === "planned") && !watchIds.has(Number(t.id))
    );
    const normalIds = new Set(normalRows.map((t) => Number(t.id)));
    const doneRows = flatRows.filter((t) => t.status === "done" || t.status === "dropped");
    const trashedRoots = threadsList.filter((t) => t.deleted === 1 && t.deleted_with_parent === 0);

    const linkTo = (t) => {
      const link = document.createElement("button");
      link.type = "button";
      link.className = "link";
      link.textContent = t.title;
      link.addEventListener("click", () => showThread(Number(t.id)));
      return link;
    };
    const makeButton = (id, label, icon) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = id;
      btn.className = "btn btn-sm";
      if (icon) btn.appendChild(_ptIcon(icon, "ic ic-sm"));
      btn.appendChild(document.createTextNode(label));
      return btn;
    };

    /** Đổi trạng thái, báo kèm nút trả lại trạng thái cũ. */
    const changeStatus = (t, status, msgKey) => {
      const tid = Number(t.id);
      const only = new Set([tid]);
      return _plotAction(`thread-${tid}`, async () => {
        await callApi(`/api/plot_threads/${tid}`, { method: "PUT", body: { status } });
        patchThreads(only, { status });
        const m = _ptMsg(msgKey, { title: t.title });
        if (msgKey === "th_reopened") {
          showToast(m.title);
          focusOn(`pt-${tid}-h`);
        } else {
          showToast(m.title, {
            undoLabel: m.button || "Mở lại",
            onUndo: _plotAction(`undo-thread-${tid}`, async () => {
              await callApi(`/api/plot_threads/${tid}`, { method: "PUT", body: { status: t.status } });
              patchThreads(only, { status: t.status });
              await reloadAll();
            }),
          });
          focusOn("pt-rest-h", "pt-add-btn");
        }
        await reloadAll();
      });
    };

    const undelete = async (tid) => {
      await callApi(`/api/plot_threads/${tid}/undelete`, { method: "POST" });
      const back = branchOf(tid).filter((x) => x.deleted_with_parent).map((x) => Number(x.id));
      patchThreads(new Set([tid, ...back]), { deleted: 0, deleted_with_parent: 0 });
    };

    /** Phần việc của một tuyến đang viết hay dự định. */
    const buildActions = (t) => {
      const tid = Number(t.id);
      const allSiblings = (childrenByParent.get(t.parent_id ?? null) || []).filter((x) => x.deleted === 0);
      // Chỉ đổi chỗ với tuyến cùng cha đang hiện cùng nhóm, để bấm là thấy danh sách đổi.
      // Nhóm Cần để ý xếp theo mức cần xem trước nên thứ tự ấy không đổi bằng tay được.
      const isWatched = watchIds.has(tid);
      const siblings = allSiblings.filter((x) => normalIds.has(Number(x.id)));
      const siblingIdx = siblings.findIndex((x) => Number(x.id) === tid);
      const acts = document.createElement("div");
      acts.className = "acts";

      const editBtn = makeButton(`pt-edit-${tid}`, "Sửa", "i-pen");
      editBtn.dataset.act = "th-edit";
      editBtn.addEventListener("click", async () => {
        if (!(await confirmDiscard())) return;
        isAdding = false;
        editingId = tid;
        editOrig = makeDraftFromThread(t);
        editDraft = Object.assign({}, editOrig);
        focusDraft = editDraft;
        _ptExpandedIds = new Set([tid]);
        renderContents();
      });
      acts.appendChild(editBtn);

      const doneBtn = makeButton(`pt-done-${tid}`, "Đánh dấu đã xong", "i-check");
      doneBtn.addEventListener("click", changeStatus(t, "done", "th_done"));
      acts.appendChild(doneBtn);

      const subBtn = makeButton(`pt-sub-${tid}`, "Tuyến con", "i-plus");
      if (_getTreeNodeDepth(nodesById, t.id) >= _WORLD_MAX_TREE_DEPTH) {
        const lockWrap = document.createElement("span");
        lockWrap.className = "locked";
        const why = document.createElement("span");
        why.className = "locked-why";
        _uiBindLockedButton(subBtn, why, _ptMsg("th_depth").title);
        lockWrap.appendChild(subBtn);
        lockWrap.appendChild(why);
        acts.appendChild(lockWrap);
      } else {
        subBtn.addEventListener("click", () => openAdd(tid));
        acts.appendChild(subBtn);
      }

      const moreBtn = document.createElement("button");
      moreBtn.type = "button";
      moreBtn.id = `pt-more-${tid}`;
      moreBtn.className = "btn btn-icon btn-sm";
      moreBtn.dataset.act = "th-menu";
      moreBtn.dataset.threadId = String(tid);
      moreBtn.setAttribute("aria-label", `Việc khác với tuyến ${t.title}`);
      moreBtn.setAttribute("aria-haspopup", "menu");
      moreBtn.appendChild(_ptIcon("i-more", "ic"));
      const moveTo = (step) => _plotAction(`thread-${tid}`, async () => {
        const other = siblings[siblingIdx + step];
        await callApi(`/api/plot_threads/${tid}`, { method: "PUT", body: { position: other.position } });
        const order = allSiblings.filter((x) => x !== t);
        order.splice(allSiblings.indexOf(other), 0, t);
        const slots = new Map(allSiblings.map((x, i) => [x, { ...order[i], position: x.position }]));
        threadsList = threadsList.map((x) => slots.get(x) || x);
        focusOn(moreBtn.id);
        await reloadAll();
      });
      const trash = _plotAction(`thread-${tid}`, async () => {
        const descCount = _countTreeActiveDescendants(childrenByParent, tid);
        if (descCount > 0) {
          const m = _ptMsg("th_trash_title", { title: t.title, k: descCount });
          const ok = await _uiConfirm({
            title: m.title,
            body: m.body,
            confirmLabel: m.button || "Bỏ vào thùng rác",
            danger: true,
            trigger: moreBtn,
          });
          if (!ok) return;
        }
        await callApi(`/api/plot_threads/${tid}`, { method: "DELETE" });
        patchThreads(new Set(branchOf(tid).filter((x) => !x.deleted).map((x) => Number(x.id))), { deleted: 1, deleted_with_parent: 1 });
        patchThreads(new Set([tid]), { deleted: 1, deleted_with_parent: 0 });
        const tm = _ptMsg("th_trashed", { k: descCount + 1 });
        showToast(tm.title, {
          undoLabel: tm.button || "Hoàn tác",
          onUndo: _plotAction(`undo-thread-${tid}`, async () => {
            await undelete(tid);
            await reloadAll();
          }),
        });
        focusOn("pt-rest-h", "pt-add-btn");
        await reloadAll();
      });
      moreBtn.addEventListener("click", () => {
        _uiOpenMenu(moreBtn, [
          { label: "Tạm gác", icon: "i-stop", onSelect: changeStatus(t, "dropped", "th_paused") },
          {
            label: "Đưa lên",
            icon: "i-up",
            disabledReason: isWatched ? _ptMsg("th_move_watch").title : siblingIdx <= 0 ? _ptMsg("cn_top").title : "",
            onSelect: moveTo(-1),
          },
          {
            label: "Đưa xuống",
            icon: "i-down",
            disabledReason: isWatched
              ? _ptMsg("th_move_watch").title
              : siblingIdx === siblings.length - 1 ? _ptMsg("cn_bottom").title : "",
            onSelect: moveTo(1),
          },
          { label: "Bỏ vào thùng rác", icon: "i-trash", danger: true, onSelect: trash },
        ]);
      });
      acts.appendChild(moreBtn);
      return acts;
    };

    const buildDetails = (t, parentObj, progressNums) => {
      const tid = Number(t.id);
      const body = document.createElement("div");
      const cols = document.createElement("div");
      cols.className = "pl-cols";

      const left = document.createElement("div");
      left.appendChild(_plotHeading("Câu hỏi của tuyến", "th_q"));
      const question = document.createElement("p");
      question.className = t.question ? "pt-question" : "pl-note";
      question.textContent = t.question || _ptMsg("th_no_question").title;
      left.appendChild(question);
      if (t.content && String(t.content).trim()) {
        left.appendChild(_plotHeading("Nội dung", "th_content"));
        left.appendChild(_plotClampedText(String(t.content).trim()));
      }
      cols.appendChild(left);

      const dl = document.createElement("dl");
      dl.className = "kv";
      const addKv = (label, infoKey, ...values) => {
        const dt = document.createElement("dt");
        dt.textContent = label;
        if (infoKey) {
          dt.appendChild(document.createTextNode(" "));
          dt.appendChild(_ptInfoBtn(infoKey, label));
        }
        const dd = document.createElement("dd");
        values.forEach((value, i) => {
          if (i) dd.appendChild(document.createTextNode(" · "));
          dd.appendChild(typeof value === "string" ? document.createTextNode(value) : value);
        });
        dl.appendChild(dt);
        dl.appendChild(dd);
      };
      addKv("Mức và độ nặng", "th_weight", _ptLevelLabel(t.level), _ptStakesLabel(t.stakes));
      const state = [_ptStatusLabel(t.status)];
      if (t.opened_chapter_number) state.push(`mở ở chương ${t.opened_chapter_number}`);
      if (t.closed_chapter_number) state.push(`định khép ở chương ${t.closed_chapter_number}`);
      addKv("Trạng thái", "th_state", ...state);
      if (parentObj) addKv("Tuyến cha", "th_parent", linkTo(parentObj));
      const kids = (childrenByParent.get(t.id) || []).filter((c) => c.deleted === 0);
      if (kids.length > 0) addKv("Tuyến con", null, ...kids.map(linkTo));
      cols.appendChild(dl);
      body.appendChild(cols);

      body.appendChild(_plotHeading("Tuyến tiến ở chương nào", "th_strip"));
      const stripBox = document.createElement("div");
      stripBox.className = "thr-strip";
      stripBox.appendChild(_ptBuildBookStrip(progressNums, meta, 700));
      const actBar = _ptBuildActBarTable(meta);
      if (actBar) stripBox.appendChild(actBar);
      body.appendChild(stripBox);
      const chNote = document.createElement("p");
      chNote.className = "pl-note";
      chNote.textContent = chapterText(progressNums);
      body.appendChild(chNote);

      if (["done", "dropped"].includes(t.status)) {
        const acts = document.createElement("div");
        acts.className = "acts";
        const btn = makeButton(`pt-reopen-${tid}`, "Mở lại", "i-undo");
        btn.addEventListener("click", changeStatus(t, "active", "th_reopened"));
        acts.appendChild(btn);
        body.appendChild(acts);
      } else {
        body.appendChild(buildActions(t));
      }
      return body;
    };

    const chapterText = (nums) =>
      nums.length > 0
        ? _ptMsg("th_chapters", { list: _ptFormatChapterList(nums) }).title
        : _ptMsg("th_chapters_none").title;

    // nestIds: nhóm có thụt tuyến con vào dưới tuyến cha. Nhóm khác thì ghi tên tuyến cha ngay trên dòng.
    const buildThreadRow = (t, nestIds = null) => {
      const tid = Number(t.id);
      const overdue = overdueById.get(tid);
      const dormant = dormantById.get(tid);
      const progressNums = Array.isArray(t.progress_chapter_numbers) ? t.progress_chapter_numbers : [];
      const parentObj = t.parent_id != null ? nodesById.get(Number(t.parent_id)) : null;
      let nest = 0;
      if (nestIds) {
        for (let up = parentObj; up && nestIds.has(Number(up.id)) && nest < _WORLD_MAX_TREE_DEPTH; up = nodesById.get(Number(up.parent_id))) nest += 1;
      }

      const tags = [];
      if (watchIds.has(tid) && overdue) tags.push(_plotTag(_ptMsg("th_overdue", { c: overdue.closed_chapter_number }).title, true));
      if (watchIds.has(tid) && dormant) tags.push(_plotTag(_ptMsg("th_dormant", { k: dormant.rest_chapters }).title, true));

      const note = [_ptLevelLabel(t.level)];
      if (t.status === "done" && t.closed_chapter_number) note.push(`Đã xong ở chương ${t.closed_chapter_number}`);
      else if (t.status !== "active") note.push(_ptStatusLabel(t.status));
      if (t.source === "ai") note.push(_ptMsg("th_ai_source").title);
      if (!tags.length && ["active", "planned"].includes(t.status)) {
        note.push(progressNums.length
          ? _ptMsg("th_last", { n: Math.max(...progressNums) }).title
          : _ptMsg("th_not_started").title);
      }
      if (parentObj && !nest) note.push(`Tuyến cha: ${parentObj.title}${parentObj.deleted ? " (thùng rác)" : ""}`);

      let body;
      if (editingId === tid && editDraft) {
        const { form, focusInput } = _ptBuildThreadForm({
          bookId: selectedBook.id,
          treeMaps,
          existingThread: t,
          draftState: editDraft,
          idPrefix: `pt-e-${tid}`,
          onCancel: async () => {
            if (!(await confirmDiscard())) return;
            editingId = null;
            editDraft = null;
            editOrig = null;
            _ptExpandedIds = new Set([tid]);
            focusOn(`pt-edit-${tid}`);
            renderContents();
          },
          onSaved,
        });
        body = form;
        focusNewForm(editDraft, focusInput);
      } else {
        body = buildDetails(t, parentObj, progressNums);
      }

      const row = _plotRow({
        id: `pt-${tid}`,
        title: t.title,
        note: note.join(" · "),
        tags,
        body,
        open: _ptExpandedIds.has(tid) || editingId === tid,
        onToggle: (open) => {
          if (open) _ptExpandedIds.add(tid);
          else _ptExpandedIds.delete(tid);
        },
      });
      row.classList.add("thr");
      if (editingId === tid) row.classList.add("keep-open");
      if (nest) row.style.setProperty("--tree-level", String(nest));
      row.querySelector(".srow-r").appendChild(_ptBuildBookStrip(progressNums, meta, 220, chapterText(progressNums)));
      return row;
    };

    const addGroup = (heading, rows) => {
      pad.appendChild(heading);
      const list = document.createElement("div");
      list.className = "srows";
      for (const row of rows) list.appendChild(row);
      pad.appendChild(list);
    };
    if (watchRows.length > 0) {
      addGroup(_plotHeading(`Cần để ý (${watchRows.length})`, "th_watch"), watchRows.map((t) => buildThreadRow(t)));
    }
    if (normalRows.length > 0) {
      const heading = document.createElement("h3");
      heading.className = "pl-h";
      heading.textContent = `Đang tiến bình thường (${normalRows.length})`;
      addGroup(heading, normalRows.map((t) => buildThreadRow(t, normalIds)));
    }
    if (watchRows.length + normalRows.length > 0) {
      const legend = document.createElement("p");
      legend.className = "pl-note pt-legend";
      legend.textContent = `${_ptMsg("th_strip_note").title} `;
      legend.appendChild(_ptInfoBtn("th_strip", "Tuyến tiến ở chương nào"));
      pad.appendChild(legend);
    }

    const buildTrashRow = (t) => {
      const tid = Number(t.id);
      const hr = document.createElement("div");
      hr.className = "hrow pt-rest-row";
      hr.id = `pt-${tid}`;
      const info = document.createElement("span");
      const b = document.createElement("b");
      b.textContent = t.title;
      info.appendChild(b);
      const parentObj = t.parent_id != null ? nodesById.get(Number(t.parent_id)) : null;
      const sm = document.createElement("small");
      sm.textContent = parentObj ? `Thùng rác · Tuyến cha: ${parentObj.title}` : "Thùng rác";
      info.appendChild(sm);
      const rActs = document.createElement("span");
      rActs.className = "ev-r";

      const restoreBtn = makeButton(`pt-restore-${tid}`, "Lấy lại");
      if (parentObj && parentObj.deleted === 1) {
        const lockWrap = document.createElement("span");
        lockWrap.className = "locked";
        const why = document.createElement("span");
        why.className = "locked-why";
        _uiBindLockedButton(restoreBtn, why, _ptMsg("th_restore_parent_first").title);
        lockWrap.appendChild(restoreBtn);
        lockWrap.appendChild(why);
        rActs.appendChild(lockWrap);
      } else {
        restoreBtn.addEventListener("click", _plotAction(`thread-${tid}`, async () => {
          await undelete(tid);
          showToast(_ptMsg("th_restored", { title: t.title }).title);
          focusOn(`pt-${tid}-h`);
          await reloadAll();
        }));
        rActs.appendChild(restoreBtn);
      }

      const purgeBtn = document.createElement("button");
      purgeBtn.type = "button";
      purgeBtn.className = "btn btn-sm btn-danger";
      purgeBtn.appendChild(_ptIcon("i-trash", "ic ic-sm"));
      purgeBtn.appendChild(document.createTextNode("Xóa hẳn"));
      purgeBtn.addEventListener("click", _plotAction(`thread-${tid}`, async () => {
        const m = _ptMsg("th_purge_title", { title: t.title });
        const ok = await _uiConfirm({
          title: m.title,
          body: m.body,
          confirmLabel: m.button || "Xóa hẳn",
          danger: true,
          trigger: purgeBtn,
        });
        if (!ok) return;
        await callApi(`/api/plot_threads/${tid}/purge`, { method: "POST" });
        const gone = new Set([tid, ...branchOf(tid).map((x) => Number(x.id))]);
        threadsList = threadsList.filter((x) => !gone.has(Number(x.id)));
        focusOn("pt-rest-h", "pt-add-btn");
        await reloadAll();
      }));
      rActs.appendChild(purgeBtn);

      hr.appendChild(info);
      hr.appendChild(rActs);
      return hr;
    };

    const restCount = doneRows.length + trashedRoots.length;
    if (restCount > 0) {
      const restBody = document.createElement("div");
      for (const t of doneRows) restBody.appendChild(buildThreadRow(t));
      for (const t of trashedRoots) restBody.appendChild(buildTrashRow(t));
      const rest = document.createElement("div");
      rest.className = "srows pl-end";
      rest.appendChild(_plotRow({
        id: "pt-rest",
        title: _ptMsg("th_group_done", { k: restCount }).title,
        body: restBody,
        open: _ptRestExpanded,
        onToggle: (open) => {
          _ptRestExpanded = open;
        },
      }));
      pad.appendChild(rest);
    }

    if (typeof _uiFitClamps === "function") _uiFitClamps(pad);
    pad.querySelectorAll(".autogrow").forEach((ta) => {
      if (typeof _uiAutoGrowTextarea === "function") _uiAutoGrowTextarea(ta);
    });
    restore();
    applyFocus();
  };

  _uiKeepOneOpen(pad, "thr");
  if (typeof _worldRegisterDirtyGuard === "function") {
    _worldRegisterDirtyGuard(isDirty, getDirtyLabel);
  }

  renderContents();
  if (isStale()) return;
  container.replaceChildren(screen);
}
