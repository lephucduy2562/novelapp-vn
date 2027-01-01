/* ==========================================================================
   plot_units.js — Khu Cốt truyện › Arc và hồi (#/world/plot_units)
   ========================================================================== */

const _PLOT_UNIT_STATUS_OPTIONS = [
  { value: "planned", label: "Dự định" },
  { value: "active", label: "Đang viết" },
  { value: "closed", label: "Đã đóng" },
];

const _PLOT_UNIT_FIELD_LABELS = {
  title: "Tên",
  purpose: "Mục đích",
  start_state: "Mở đầu ở tình thế",
  end_state: "Kết ở tình thế",
  turn: "Điểm ngoặt",
  stage_notes: "Các chặng",
};

const _PLOT_UNIT_FIELD_MAX = {
  title: 200,
  purpose: 2000,
  start_state: 2000,
  end_state: 2000,
  turn: 2000,
  stage_notes: 3000,
};

const _HIDDEN_THREAD_CATEGORY_LABELS = {
  foreshadow: "phục bút",
  secret: "bí mật",
  misunderstanding: "hiểu lầm",
  unsaid: "chuyện chưa nói ra",
};

const _ACT_REVISE_FIELD_LABELS = {
  purpose: "Mục đích",
  end_state: "Kết ở tình thế",
  turn: "Điểm ngoặt",
};

const _STAGE_HEADER_RE_JS =
  /^(?:chặng\s+\d+\s*)?\(\s*(?:(\d+)\s+chương(?:\s*[,;:]\s*(?:chương\s+|ch\.?\s*)\d+(?:\s*(?:[–—-]|đến|tới)\s*(?:chương\s+|ch\.?\s*)?\d+)?)?|(?:chương\s+|ch\.?\s*)(\d+)(?:\s*(?:[–—-]|đến|tới)\s*(?:chương\s+|ch\.?\s*)?(\d+))?(?:\s*[,;:]\s*\d+\s+chương)?)\s*\)\s*(?:[:.–—-][\s:–—-]*|\s+|$)(.*)$/i;
const _STAGE_BARE_COUNT_RE_JS =
  /^(?:chặng\s+\d+\s*[:.–—-]\s*)?(\d+)\s+chương\s*[:.–—-][\s:–—-]*(.*)$/i;
const _STAGE_PREFIX_ONLY_RE_JS = /^chặng\s+\d+\s*:\s*(.+)$/i;

let _puLoadGen = 0;
let _puExpandedActIds = new Set();
let _puClosedArcsExpanded = false;
let _puLastConsRunning = new Set();
let _puLastAiRunning = new Set();
let _puConsFailed = new Map(); // Hồi hay arc gộp hỏng lần gần nhất → mã lỗi; máy chủ không lưu tình trạng này.

if (typeof _uiRegisterBookChangeCleanup === "function") {
  _uiRegisterBookChangeCleanup(() => {
    _puExpandedActIds = new Set();
    _puClosedArcsExpanded = false;
    _puLastConsRunning = new Set();
    _puLastAiRunning = new Set();
    _puConsFailed = new Map();
  });
}

function _puMsg(key, params = null, fallback = "") {
  if (typeof _uiGetMessage === "function") {
    const m = _uiGetMessage(key, params);
    if (m && m.title) return m;
  }
  return { title: fallback || key, body: "", button: "" };
}

function _puIcon(symbolId, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") {
    return _uiCreateIcon(symbolId, cls);
  }
  const s = document.createElement("span");
  s.className = cls;
  s.setAttribute("aria-hidden", "true");
  return s;
}

function _puInfoBtn(key, fallback) {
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

function _puMoreBtn(act, label, id) {
  const b = document.createElement("button");
  b.type = "button";
  b.id = id;
  b.className = "btn btn-icon btn-sm";
  b.dataset.act = act;
  b.setAttribute("aria-label", label);
  b.setAttribute("aria-haspopup", "menu");
  b.appendChild(_puIcon("i-more", "ic"));
  return b;
}

function _puNfcTrim(text) {
  return String(text || "").normalize("NFC").trim();
}

function _puSplitStageLines(stageNotes) {
  return String(stageNotes || "")
    .split(/\r?\n/)
    .map((s) => _puNfcTrim(s))
    .filter(Boolean);
}

function _puParseStageLine(rawLine) {
  const line = _puNfcTrim(rawLine);
  if (!line) return { line: "", title: "", chapter_count: null };
  const m = _STAGE_HEADER_RE_JS.exec(line);
  if (m) {
    let count = null;
    if (m[1] !== undefined) {
      const n = parseInt(m[1], 10);
      if (n >= 1) count = n;
    } else if (m[2] !== undefined) {
      const a = parseInt(m[2], 10);
      if (m[3] !== undefined) {
        const b = parseInt(m[3], 10);
        if (a >= 1 && b >= a) count = b - a + 1;
      } else if (a >= 1) {
        count = 1;
      }
    }
    if (count !== null) {
      const rest = (m[4] || "").trim();
      return { line, title: rest || line, chapter_count: count };
    }
    return { line, title: line, chapter_count: null };
  }
  const bm = _STAGE_BARE_COUNT_RE_JS.exec(line);
  if (bm) {
    const n = parseInt(bm[1], 10);
    if (n >= 1) return { line, title: bm[2].trim() || line, chapter_count: n };
    return { line, title: line, chapter_count: null };
  }
  const pm = _STAGE_PREFIX_ONLY_RE_JS.exec(line);
  if (pm) {
    return { line, title: pm[1].trim() || line, chapter_count: null };
  }
  return { line, title: line, chapter_count: null };
}

function _puGetStatusLabel(status) {
  const found = _PLOT_UNIT_STATUS_OPTIONS.find((o) => o.value === status);
  return found ? found.label : "";
}

/** Tình trạng gộp của hồi hay arc đã đóng: [chữ, có cần để ý không]. */
function _puMergeState(unit) {
  const id = Number(unit.id);
  if (_puLastConsRunning.has(id)) return ["Đang gộp…", false];
  if (_puConsFailed.has(id)) return [_puMsg("ah_merge_failed_tag").title, true];
  if (unit.consolidation_state === "redo") return ["Cần gộp lại", true];
  if (unit.consolidation_state === "done") return ["Đã gộp", false];
  return [_puMsg("ah_cons_none").title, false];
}

/** Lời đi kèm bản tóm tắt: đang gộp thì bản cũ vẫn dùng, gộp hỏng thì bản cũ còn giữ. */
function _puMergeNote(unit) {
  const id = Number(unit.id);
  if (_puLastConsRunning.has(id)) {
    const p = document.createElement("p");
    p.className = "pl-note";
    p.setAttribute("role", "status");
    p.textContent = _puMsg("ah_merge_running").title;
    return p;
  }
  if (_puConsFailed.get(id) === "er_ai_shape_twice") {
    const m = _puMsg("ah_cons_failed");
    const box = _uiRenderMessage({ kind: "warn", title: m.title, body: m.body });
    box.classList.add("pu-msg-gap");
    return box;
  }
  return null;
}

function _puJoinViList(items) {
  const clean = items.filter(Boolean);
  if (clean.length === 0) return "";
  if (clean.length === 1) return clean[0];
  if (clean.length === 2) return `${clean[0]} và ${clean[1]}`;
  return `${clean.slice(0, -1).join(", ")} và ${clean[clean.length - 1]}`;
}

function _puFieldLabel(fieldKey) {
  return _PLOT_UNIT_FIELD_LABELS[fieldKey] || fieldKey;
}

function _puReviewFieldsText(fields) {
  const labels = (fields || []).map((f) => _puFieldLabel(f).toLowerCase());
  return _puJoinViList(labels);
}

function _puFormatCastLine(ids, charById) {
  if (!Array.isArray(ids) || ids.length === 0) return "—";
  const names = ids
    .map((id) => {
      const c = charById.get(Number(id));
      return c && c.name ? String(c.name) : "";
    })
    .filter(Boolean);
  return names.length > 0 ? names.join(", ") : "—";
}

function _puHasCast(act) {
  const c = act && act.cast_json;
  if (!c || typeof c !== "object") return false;
  return (
    (Array.isArray(c.focus) && c.focus.length > 0) ||
    (Array.isArray(c.may_appear) && c.may_appear.length > 0) ||
    (Array.isArray(c.absent) && c.absent.length > 0)
  );
}

/**
 * Thứ tự trên màn: hồi đang viết đứng đầu; arc đã đóng và hồi chưa gắn arc xuống cuối.
 * Hồi đang viết mà arc đã đóng, hoặc chưa gắn arc nào, vẫn phải nằm phía trước.
 */
function _puArrange(units) {
  const order = ["active", "planned", "closed"];
  const byStatus = (a, b) => order.indexOf(a.status) - order.indexOf(b.status);
  const isWriting = (act) => act.status === "active";
  const acts = units.filter((u) => u.level === "act").sort(byStatus);
  const arcs = units.filter((u) => u.level === "arc");
  const arcIds = new Set(arcs.map((arc) => Number(arc.id)));
  const groups = arcs.sort(byStatus).map((arc) => ({
    arc,
    acts: acts.filter((act) => act.parent_id != null && Number(act.parent_id) === Number(arc.id)),
  }));
  const loose = acts.filter((act) => act.parent_id == null || !arcIds.has(Number(act.parent_id)));
  const atEnd = (g) => g.arc.status === "closed" && !g.acts.some(isWriting);
  return {
    writing: loose.filter(isWriting),
    open: groups
      .filter((g) => !atEnd(g))
      .sort((a, b) => b.acts.some(isWriting) - a.acts.some(isWriting)),
    closed: groups.filter(atEnd),
    loose: loose.filter((act) => !isWriting(act)),
  };
}

function _puBuildArcSpanMap(unitsList, overviewData) {
  const ovActs =
    overviewData && Array.isArray(overviewData.plot_units)
      ? overviewData.plot_units
      : [];
  const actNumsByArc = new Map();
  for (const ovAct of ovActs) {
    const pid = ovAct.parent_id !== null && ovAct.parent_id !== undefined ? Number(ovAct.parent_id) : null;
    if (pid === null) continue;
    const nums = actNumsByArc.get(pid) || [];
    for (const ch of ovAct.chapters || []) {
      nums.push(Number(ch.number));
    }
    for (const pn of ovAct.planned_chapter_numbers || []) {
      nums.push(Number(pn));
    }
    actNumsByArc.set(pid, nums);
  }
  const spanMap = new Map();
  for (const [arcId, nums] of actNumsByArc.entries()) {
    if (nums.length === 0) continue;
    const lo = Math.min(...nums);
    const hi = Math.max(...nums);
    spanMap.set(arcId, lo === hi ? `chương ${lo}` : `chương ${lo}–${hi}`);
  }
  const actSpanMap = new Map();
  for (const ovAct of ovActs) {
    const realNums = (ovAct.chapters || []).map((c) => Number(c.number));
    const plannedNums = (ovAct.planned_chapter_numbers || []).map((n) => Number(n));
    const writtenNums = (ovAct.chapters || []).filter((c) => c.has_text).map((c) => Number(c.number));
    const nums = realNums.concat(plannedNums);
    if (nums.length > 0) {
      const lo = Math.min(...nums);
      const hi = Math.max(...nums);
      actSpanMap.set(Number(ovAct.id), {
        lo,
        hi,
        label: lo === hi ? `chương ${lo}` : `chương ${lo}–${hi}`,
        writtenNums,
        allRealNums: realNums,
        plannedNums,
      });
    } else {
      actSpanMap.set(Number(ovAct.id), {
        lo: null,
        hi: null,
        label: "",
        writtenNums: [],
        allRealNums: [],
        plannedNums: [],
      });
    }
  }
  return { arcSpanMap: spanMap, actSpanMap };
}

function _puPredictImpact(act, draftValues, actSpanInfo) {
  const changedPlanFields = ["purpose", "start_state", "end_state", "turn"].filter(
    (k) => _puNfcTrim(draftValues[k]) !== _puNfcTrim(act[k])
  );
  if (act.status === "closed" || changedPlanFields.length === 0) {
    return { changedPlanFields, impactedStages: [], impactedOutline: null, writtenNums: [] };
  }

  const oldStageSet = new Set(_puSplitStageLines(act.stage_notes));
  const afterLines = _puSplitStageLines(draftValues.stage_notes);
  const realNums = (actSpanInfo && actSpanInfo.allRealNums) || [];
  const plannedNums = (actSpanInfo && actSpanInfo.plannedNums) || [];
  const writtenSet = new Set((actSpanInfo && actSpanInfo.writtenNums) || []);
  const waitingNum =
    act.awaiting_outline && act.awaiting_outline.chapter_number !== undefined
      ? Number(act.awaiting_outline.chapter_number)
      : null;
  const allNums = realNums.concat(plannedNums);
  const firstUnwritten =
    allNums.length > 0
      ? allNums.find((n) => !writtenSet.has(n)) ?? allNums[allNums.length - 1] + 1
      : null;

  let hitUnknown = false;
  let cursor = 0;
  const impactedStages = [];
  for (let i = 0; i < afterLines.length; i += 1) {
    const parsed = _puParseStageLine(afterLines[i]);
    let state = "unknown";
    if (hitUnknown || parsed.chapter_count === null) {
      hitUnknown = true;
      state = "unknown";
    } else if (allNums.length === 0) {
      state = "upcoming";
    } else {
      const stageNums = [];
      const lastNum = allNums[allNums.length - 1];
      for (let off = 0; off < parsed.chapter_count; off += 1) {
        const idx = cursor + off;
        stageNums.push(idx < allNums.length ? allNums[idx] : lastNum + (idx - allNums.length + 1));
      }
      cursor += parsed.chapter_count;
      if (stageNums.every((n) => writtenSet.has(n))) {
        state = "done";
      } else if (waitingNum !== null && stageNums.includes(waitingNum)) {
        state = "waiting";
      } else if (act.status === "active" && firstUnwritten !== null && stageNums.includes(firstUnwritten)) {
        state = "current";
      } else {
        state = "upcoming";
      }
    }

    if (state !== "done" && oldStageSet.has(parsed.line)) {
      impactedStages.push({ index: i + 1, line: parsed.line, title: parsed.title });
    }
  }

  const impactedOutline = act.awaiting_outline
    ? { chapter_id: act.awaiting_outline.chapter_id, chapter_number: act.awaiting_outline.chapter_number }
    : null;
  const writtenNums = Array.from(writtenSet).sort((a, b) => a - b);

  return { changedPlanFields, impactedStages, impactedOutline, writtenNums };
}

function _puOpenSaveImpactDialog(act, impact, triggerBtn) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (val) => {
      if (settled) return;
      settled = true;
      resolve(val);
    };

    const body = document.createElement("div");
    const fieldNames = _puJoinViList(impact.changedPlanFields.map((f) => _puFieldLabel(f)));
    const pLead = document.createElement("p");
    pLead.textContent = _puMsg("ah_save_impact", { field: fieldNames }).title;
    body.appendChild(pLead);

    const ul = document.createElement("ul");
    ul.className = "dlg-list";

    for (const st of impact.impactedStages) {
      const li = document.createElement("li");
      li.appendChild(_puIcon("i-warn", "ic ic-sm"));
      const sp = document.createElement("span");
      const m = _puMsg("ah_impact_stage", { k: st.index, title: st.title });
      sp.appendChild(document.createTextNode(m.title));
      const sm = document.createElement("small");
      sm.textContent = m.body;
      sp.appendChild(sm);
      li.appendChild(sp);
      ul.appendChild(li);
    }

    if (impact.impactedOutline) {
      const li = document.createElement("li");
      li.appendChild(_puIcon("i-warn", "ic ic-sm"));
      const sp = document.createElement("span");
      const m = _puMsg("ah_impact_outline", { c: impact.impactedOutline.chapter_number });
      sp.appendChild(document.createTextNode(m.title));
      const sm = document.createElement("small");
      sm.textContent = m.body;
      sp.appendChild(sm);
      li.appendChild(sp);
      ul.appendChild(li);
    }

    if (impact.writtenNums.length > 0) {
      const li = document.createElement("li");
      li.appendChild(_puIcon("i-check", "ic ic-sm"));
      const sp = document.createElement("span");
      const m =
        impact.writtenNums.length === 1
          ? _puMsg("ah_impact_written_one", { a: impact.writtenNums[0] })
          : _puMsg("ah_impact_written", {
              a: impact.writtenNums[0],
              b: impact.writtenNums[impact.writtenNums.length - 1],
            });
      sp.appendChild(document.createTextNode(m.title));
      const sm = document.createElement("small");
      sm.textContent = m.body;
      sp.appendChild(sm);
      li.appendChild(sp);
      ul.appendChild(li);
    }

    body.appendChild(ul);
    const note = document.createElement("p");
    note.className = "note-s";
    note.textContent = _puMsg("ah_save_note").title;
    body.appendChild(note);

    const saveBtnLabel = _puMsg("ah_save_note").button || "Lưu và đánh dấu";
    _uiOpenDialog({
      title: _puMsg("ah_save_title", { n: act.act_number || "" }).title,
      bodyNode: body,
      trigger: triggerBtn,
      onCancel: () => finish(false),
      actions: [
        {
          label: "Thôi",
          autofocus: true,
          onClick: () => {
            _uiCloseDialog(true, false);
            finish(false);
          },
        },
        {
          label: saveBtnLabel,
          primary: true,
          onClick: () => {
            _uiCloseDialog(false, false);
            finish(true);
          },
        },
      ],
    });
  });
}

function _puOpenCountDialog({ act, parentArc, spanInfo, triggerBtn, onSaved }) {
  const actNum = act.act_number || "";
  const oldVal =
    act.planned_chapters !== null && act.planned_chapters !== undefined
      ? Number(act.planned_chapters)
      : null;
  const realNums = (spanInfo && spanInfo.allRealNums) || [];
  const writtenSet = new Set((spanInfo && spanInfo.writtenNums) || []);
  const startNum = realNums.length > 0 ? realNums[0] : (spanInfo && spanInfo.lo) || spanInfo?.nextNumber || 1;
  const maxExisting = realNums.length;
  const plannedStart = spanInfo?.plannedNums?.[0] ?? spanInfo?.nextNumber ?? (realNums.at(-1) ?? 0) + 1;
  const chapterAt = (index) => realNums[index] ?? plannedStart + index - maxExisting;

  const body = document.createElement("div");
  const desc = document.createElement("p");
  desc.appendChild(document.createTextNode(_puMsg("ah_count_title", { n: actNum, a: oldVal ?? "chưa đặt", b: "" }).body));
  desc.appendChild(document.createTextNode(" "));
  desc.appendChild(_puInfoBtn("ah_sync", "Đổi số chương dự kiến"));
  body.appendChild(desc);

  const field = document.createElement("div");
  field.className = "field";
  const lbl = document.createElement("label");
  lbl.className = "f-label";
  lbl.setAttribute("for", "ah-count-input");
  lbl.textContent = "Số chương dự kiến ";
  lbl.appendChild(_puInfoBtn("ah_count", "Số chương dự kiến"));
  const input = document.createElement("input");
  input.type = "text";
  input.inputMode = "numeric";
  input.id = "ah-count-input";
  input.className = "input";
  input.placeholder = "Để trống nếu chưa đặt";
  input.value = oldVal !== null ? String(oldVal) : "";
  field.appendChild(lbl);
  field.appendChild(input);
  body.appendChild(field);

  const errSlot = document.createElement("div");
  const warnSlot = document.createElement("div");
  const tableWrap = document.createElement("div");
  tableWrap.className = "tbl-wrap";
  body.appendChild(errSlot);
  body.appendChild(warnSlot);
  body.appendChild(tableWrap);

  let confirmBtnEl = null;

  const buildPreviewRows = (targetCount) => {
    const oldTotal = oldVal !== null ? Math.max(oldVal, maxExisting) : maxExisting;
    const newTotal = targetCount !== null ? Math.max(targetCount, maxExisting) : maxExisting;
    const maxLen = Math.max(oldTotal, newTotal);
    const allRows = [];
    const before = oldVal ?? maxExisting;
    const after = targetCount ?? maxExisting;
    const center = before === after ? maxLen - 1 : Math.min(before, after);
    const lo = Math.max(0, Math.min(center - 4, maxLen - 12));
    for (let idx = lo; idx < Math.min(maxLen, lo + 12); idx += 1) {
      const chNum = chapterAt(idx);
      const inOld = oldVal === null ? idx < maxExisting : idx < oldVal;
      const inNew = targetCount === null ? idx < maxExisting : idx < targetCount;
      let actionKey = "ah_count_row_keep";
      if (!inOld && inNew) actionKey = "ah_count_row_add";
      else if (inOld && !inNew) actionKey = "ah_count_row_drop";
      else if (!inOld && !inNew) actionKey = null; // Chương thật nằm ngoài cả hai số dự kiến.
      const hasText = idx < realNums.length && writtenSet.has(realNums[idx]);
      const exists = idx < realNums.length;
      const curText = hasText ? "đã viết" : exists ? "chưa viết" : "chưa có gì";
      allRows.push({ chNum, actionKey, curText });
    }
    return allRows;
  };

  const syncPreview = () => {
    errSlot.replaceChildren();
    warnSlot.replaceChildren();
    tableWrap.replaceChildren();
    const raw = input.value.trim();
    let parsed = null;
    let invalid = false;
    if (raw !== "") {
      if (!/^\d+$/.test(raw) || !Number.isSafeInteger(Number(raw)) || Number(raw) < 1) {
        invalid = true;
      } else {
        parsed = parseInt(raw, 10);
      }
    }

    if (invalid) {
      const err = document.createElement("div");
      err.className = "f-error";
      err.appendChild(_puIcon("i-warn", "ic ic-sm"));
      err.appendChild(document.createTextNode(_puMsg("ah_count_invalid").title));
      errSlot.appendChild(err);
      if (confirmBtnEl) confirmBtnEl.disabled = true;
      return;
    }

    if (confirmBtnEl) {
      confirmBtnEl.disabled = false;
      confirmBtnEl.textContent =
        parsed === null
          ? _puMsg("ah_count_dialog", { n: actNum }).button || "Bỏ số dự kiến"
          : _puMsg("ah_count_title", { n: actNum, a: oldVal ?? "", b: parsed }).button;
    }

    if (parsed !== null && parsed < maxExisting) {
      const m = _puMsg("ah_count_below_written", { k: maxExisting });
      if (typeof _uiRenderMessage === "function") {
        const w = _uiRenderMessage({ kind: "warn", title: m.title, body: m.body });
        w.classList.add("pu-msg-gap");
        warnSlot.appendChild(w);
      }
    }

    const previewRows = buildPreviewRows(parsed);
    if (previewRows.length > 0) {
      const tbl = document.createElement("table");
      tbl.className = "tbl pu-count-tbl";
      const thead = document.createElement("thead");
      const htr = document.createElement("tr");
      for (const h of ["Chương", "Trong dự kiến", "Hiện có"]) {
        const th = document.createElement("th");
        th.textContent = h;
        htr.appendChild(th);
      }
      thead.appendChild(htr);
      tbl.appendChild(thead);

      const tbody = document.createElement("tbody");
      for (const row of previewRows) {
        const tr = document.createElement("tr");
        const td1 = document.createElement("td");
        td1.textContent = `Chương ${row.chNum}`;
        const td2 = document.createElement("td");
        const bEl = document.createElement("b");
        const rowMsg = row.actionKey ? _puMsg(row.actionKey) : { title: "—" };
        bEl.textContent = rowMsg.title;
        td2.appendChild(bEl);
        if (row.actionKey === "ah_count_row_drop" && row.curText === "chưa có gì" && rowMsg.body) {
          const sm = document.createElement("small");
          sm.className = "pu-drop-note";
          sm.textContent = rowMsg.body;
          td2.appendChild(sm);
        }
        const td3 = document.createElement("td");
        td3.textContent = row.curText;
        tr.appendChild(td1);
        tr.appendChild(td2);
        tr.appendChild(td3);
        tbody.appendChild(tr);
      }
      tbl.appendChild(tbody);
      tableWrap.appendChild(tbl);
    }

    if (parentArc && parsed !== null) {
      const note = document.createElement("p");
      note.className = "small pu-msg-gap";
      const fromCh = startNum;
      const toCh = chapterAt(Math.max(parsed, maxExisting) - 1);
      note.textContent = `Hồi ${actNum} dự kiến chương ${fromCh}–${toCh}.`;
      tableWrap.appendChild(note);
    }
  };

  input.addEventListener("input", syncPreview);

  _uiOpenDialog({
    title: _puMsg("ah_count_dialog", { n: actNum }).title,
    bodyNode: body,
    trigger: triggerBtn,
    wide: true,
    initialFocus: input,
    actions: [
      {
        label: "Thôi",
        onClick: () => _uiCloseDialog(true, true),
      },
      {
        label:
          oldVal === null
            ? _puMsg("ah_count_dialog", { n: actNum }).button
            : _puMsg("ah_count_title", { n: actNum, a: oldVal, b: oldVal }).button,
        primary: true,
        onClick: _plotAction(`count-${act.id}`, async () => {
          const raw = input.value.trim();
          let nextVal = null;
          if (raw !== "") {
            if (!/^\d+$/.test(raw) || !Number.isSafeInteger(Number(raw)) || Number(raw) < 1) return;
            nextVal = parseInt(raw, 10);
          }
          if (confirmBtnEl) confirmBtnEl.disabled = true;
          input.disabled = true;
          try {
            const updated = await callApi(`/api/plot_units/${act.id}`, {
              method: "PUT",
              body: { planned_chapters: nextVal },
            });
            if (input.isConnected) _uiCloseDialog(false, false);
            const message = nextVal === null
              ? _puMsg("ah_count_cleared", { n: actNum })
              : _puMsg("ah_count_done", {
                  n: actNum, b: nextVal, from: startNum, to: chapterAt(Math.max(nextVal, maxExisting) - 1),
                });
            showToast(message.title, {
              undoLabel: "Hoàn tác",
              onUndo: _plotAction(`undo-count-${act.id}`, async () => {
                const back = await callApi(`/api/plot_units/${act.id}`, {
                  method: "PUT",
                  body: { planned_chapters: oldVal },
                });
                if (onSaved) await onSaved(back);
              }),
            });
            if (onSaved) await onSaved(updated);
          } catch (_e) {
            input.disabled = false;
            if (confirmBtnEl) confirmBtnEl.disabled = false;
          }
        }),
      },
    ],
  });

  const dlg = document.getElementById("ui-dialog");
  if (dlg) {
    confirmBtnEl = dlg.querySelector(".dlg-f .btn-primary");
  }
  syncPreview();
}

function _puFirstUnwritten(span) {
  const written = new Set(span?.writtenNums || []);
  return (span?.allRealNums || []).filter((n) => !written.has(n)).sort((a, b) => a - b)[0];
}

function _puPlanChapter(act, span, overview) {
  const first = _puFirstUnwritten(span) ?? span?.plannedNums?.[0];
  if (first != null || act.status !== "active") return first;
  return (overview.chapters || []).reduce((n, chapter) => Math.max(n, chapter.number), 0) + 1;
}

function _puOpenCloseDialog(unit, span, foreshadowsList, triggerBtn, onConfirm, arcNumber) {
  const isArc = unit.level === "arc";
  const body = document.createElement("div");

  if (isArc) {
    const m = _puMsg("ah_close_arc_title", { n: arcNumber });
    const p = document.createElement("p");
    p.textContent = m.body;
    body.appendChild(p);
    _uiOpenDialog({
      title: m.title,
      bodyNode: body,
      trigger: triggerBtn,
      actions: [
        { label: "Thôi", autofocus: true, onClick: () => _uiCloseDialog(true, true) },
        {
          label: m.button || "Đóng arc",
          primary: true,
          onClick: _plotAction(`unit-${unit.id}`, async () => {
            _uiCloseDialog(false, false);
            await onConfirm();
          }),
        },
      ],
    });
    return;
  }

  const openDebts = (foreshadowsList || []).filter(
    (f) =>
      f.weight === "major" &&
      Number(f.planned_plot_unit_id) === Number(unit.id) &&
      (f.status === "open" || f.status === "partially")
  );
  const unwrittenCh = _puFirstUnwritten(span);

  const pBody = document.createElement("p");
  pBody.textContent = _puMsg("ah_close_body").title;
  body.appendChild(pBody);

  if (openDebts.length > 0) {
    const debtNames = openDebts.map((d) => `"${d.label || d.content}"`).join(", ");
    const pDebt = document.createElement("p");
    pDebt.textContent = _puMsg("ah_close_open_debts", {
      k: openDebts.length,
      names: debtNames,
    }).title;
    body.appendChild(pDebt);
  }

  const pNote = document.createElement("p");
  pNote.className = "note-s";
  pNote.textContent = _puMsg("ah_close_note").title;
  body.appendChild(pNote);

  const actNum = unit.act_number;
  const titleText = unwrittenCh
    ? _puMsg("ah_close_title_unwritten", { n: actNum, c: unwrittenCh }).title
    : _puMsg("ah_close_title", { n: actNum }).title;
  const btnLabel =
    unwrittenCh || openDebts.length > 0
      ? _puMsg("ah_close_button_anyway").title
      : _puMsg("ah_close_note").button;

  _uiOpenDialog({
    title: titleText,
    bodyNode: body,
    trigger: triggerBtn,
    actions: [
      { label: "Thôi", autofocus: true, onClick: () => _uiCloseDialog(true, true) },
      {
        label: btnLabel,
        primary: true,
        onClick: _plotAction(`unit-${unit.id}`, async () => {
          _uiCloseDialog(false, false);
          await onConfirm();
        }),
      },
    ],
  });
}

function _puOpenDeleteDialog(unit, triggerBtn, onConfirm) {
  const isArc = unit.level === "arc";
  const m = isArc
    ? _puMsg("ah_delete_arc_title", { title: unit.display_title })
    : _puMsg("ah_delete_title", { title: unit.display_title });

  _uiOpenDialog({
    title: m.title,
    body: m.body,
    trigger: triggerBtn,
    actions: [
      { label: "Thôi", autofocus: true, onClick: () => _uiCloseDialog(true, true) },
      {
        label: m.button || (isArc ? "Xóa arc" : "Xóa hồi"),
        danger: true,
        onClick: _plotAction(`unit-${unit.id}`, async () => {
          _uiCloseDialog(false, false);
          await onConfirm();
        }),
      },
    ],
  });
}

function _puOpenReplaceStagesDialog(oldCount, triggerBtn) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (v) => {
      if (settled) return;
      settled = true;
      resolve(v);
    };
    const m = _puMsg("ah_prop_stage_replace", { k: oldCount });
    _uiOpenDialog({
      title: m.title,
      body: m.body,
      trigger: triggerBtn,
      onCancel: () => finish(false),
      actions: [
        {
          label: "Thôi",
          autofocus: true,
          onClick: () => {
            _uiCloseDialog(true, false);
            finish(false);
          },
        },
        {
          label: m.button || "Thay các chặng",
          primary: true,
          onClick: () => {
            _uiCloseDialog(false, false);
            finish(true);
          },
        },
      ],
    });
  });
}

function _puMakeKvRow(label, valueNodeOrText, infoKey = null, infoLabel = "") {
  const dt = document.createElement("dt");
  dt.textContent = label;
  if (infoKey) {
    dt.appendChild(document.createTextNode(" "));
    dt.appendChild(_puInfoBtn(infoKey, infoLabel || label));
  }
  const dd = document.createElement("dd");
  if (typeof valueNodeOrText === "string") {
    if (valueNodeOrText.trim()) {
      dd.textContent = valueNodeOrText;
    } else {
      const m = document.createElement("span");
      m.className = "muted";
      m.textContent = "Chưa ghi";
      dd.appendChild(m);
    }
  } else if (valueNodeOrText) {
    dd.appendChild(valueNodeOrText);
  }
  return [dt, dd];
}

function _puBuildKv(rows) {
  const dl = document.createElement("dl");
  dl.className = "kv";
  for (const [dt, dd] of rows) {
    dl.appendChild(dt);
    dl.appendChild(dd);
  }
  return dl;
}

function _puMakeField(id, label, infoKey, value, opts = {}) {
  const wrap = document.createElement("div");
  wrap.className = "field";
  const lbl = document.createElement("label");
  lbl.className = "f-label";
  lbl.setAttribute("for", id);
  lbl.textContent = label;
  if (infoKey) {
    lbl.appendChild(document.createTextNode(" "));
    lbl.appendChild(_puInfoBtn(infoKey, label));
  }
  wrap.appendChild(lbl);

  let ctrl;
  if (opts.type === "select") {
    ctrl = document.createElement("select");
    ctrl.className = "input select";
    for (const o of opts.options || []) {
      const opt = document.createElement("option");
      opt.value = String(o.value);
      opt.textContent = o.label;
      if (String(o.value) === String(value)) opt.selected = true;
      ctrl.appendChild(opt);
    }
  } else if (opts.multiline) {
    ctrl = document.createElement("textarea");
    ctrl.className = "textarea autogrow";
    ctrl.rows = opts.rows || 2;
    ctrl.setAttribute("spellcheck", "false");
    ctrl.value = value !== null && value !== undefined ? String(value) : "";
  } else {
    ctrl = document.createElement("input");
    ctrl.type = opts.type || "text";
    if (opts.inputMode) ctrl.inputMode = opts.inputMode;
    ctrl.className = "input";
    ctrl.setAttribute("spellcheck", "false");
    if (opts.placeholder) ctrl.placeholder = opts.placeholder;
    ctrl.value = value !== null && value !== undefined ? String(value) : "";
  }
  ctrl.id = id;
  wrap.appendChild(ctrl);

  const errEl = document.createElement("div");
  wrap.appendChild(errEl);

  return { wrap, ctrl, errEl };
}

/** Xếp các ô vào biểu mẫu: hai tình thế đứng cạnh nhau, tên để trống thì chỉ nhắc chứ vẫn lưu được. */
function _puPlaceFields(form, fields, level) {
  const pair = document.createElement("div");
  pair.className = "pl-two";
  for (const [key, field] of Object.entries(fields)) {
    if (key === "start_state") form.appendChild(pair);
    (key === "start_state" || key === "end_state" ? pair : form).appendChild(field.wrap);
  }
  const { ctrl, wrap } = fields.title;
  const hint = document.createElement("p");
  hint.className = "f-help pl-name-hint";
  hint.id = `${ctrl.id}-hint`;
  const reminder = _puMsg(level === "arc" ? "ah_arc_name_missing" : "ah_name_missing").title;
  ctrl.setAttribute("aria-describedby", hint.id);
  const sync = () => {
    hint.textContent = ctrl.value.trim() ? "" : reminder;
  };
  ctrl.addEventListener("input", sync);
  sync();
  wrap.appendChild(hint);
}

function _puShowFieldError(errEl, text) {
  errEl.replaceChildren();
  const box = document.createElement("div");
  box.className = "f-error";
  box.setAttribute("role", "alert");
  box.appendChild(_puIcon("i-warn", "ic ic-sm"));
  box.appendChild(document.createTextNode(text));
  errEl.appendChild(box);
}

// Thao tác khác có thể vẽ lại cùng một bản nháp trong lúc chờ lưu.
const _puSaving = new WeakMap();
function _puBindSave(target, event, draft, controls, save) {
  const setBusy = (busy) => {
    for (const control of controls) control.disabled = busy;
  };
  if (_puSaving.has(draft)) {
    _puSaving.set(draft, setBusy);
    setBusy(true);
  }
  target.addEventListener(event, async (ev) => {
    ev.preventDefault();
    if (_puSaving.has(draft)) return;
    _puSaving.set(draft, setBusy);
    const giveBack = _plotHoldFocus();
    setBusy(true);
    try {
      await save();
    } catch (err) {
      // callApi đã hiện lỗi, giữ bản nháp để thử lại.
      if (!err?.resolved) throw err;
    } finally {
      _puSaving.get(draft)(false);
      _puSaving.delete(draft);
      giveBack();
    }
  });
}

function _puEditedValue(editState, value) {
  if (JSON.stringify(editState.draft) === editState.original) return {};
  if (typeof editState.draft === "string") return value;
  const original = JSON.parse(editState.original);
  return Object.fromEntries(Object.entries(value).filter(([k]) => editState.draft[k] !== original[k]));
}

/** Còn mục nào của bản đề xuất chưa quyết không. */
function _puSuggestionPending(sug) {
  if (!sug) return false;
  const waiting = (item) => Boolean(item) && item.state === "pending";
  if (sug.task === "split_arc") {
    return (sug.acts || []).some((a) => waiting(a) || (a?.hidden_threads || []).some(waiting));
  }
  if (sug.task !== "split_act") return false;
  return (
    (_puHasStages(sug) && waiting(sug.stages)) ||
    (_puHasCastProposal(sug) && waiting(sug.cast)) ||
    [sug.hidden_threads, sug.no_longer_fits, sug.act_revise].some((list) => (list || []).some(waiting))
  );
}

function _puHasStages(sug) {
  return Boolean(sug.stages && Array.isArray(sug.stages.stages) && sug.stages.stages.length > 0);
}

function _puHasCastProposal(sug) {
  const cast = sug.cast || {};
  return [cast.focus, cast.may_appear, cast.absent].some((ids) => ids && ids.length > 0);
}

/** Ghi trạng thái đã quyết vào bản đang giữ, phòng khi lần tải lại sau đó hỏng. */
function _puMarkDecided(sug, item, state) {
  const target =
    item.kind === "stages" ? sug.stages
      : item.kind === "cast" ? sug.cast
        : item.kind === "act" ? sug.acts?.[item.index]
          : item.kind === "hidden_thread"
            ? (item.act_index == null ? sug : sug.acts?.[item.act_index])?.hidden_threads?.[item.index]
            : item.kind === "no_longer_fits" ? sug.no_longer_fits?.[item.index]
              : sug.act_revise?.[item.index];
  if (target) target.state = state;
}

/** Phần dùng chung cho đề xuất của hồi và của arc: dòng gập có nhãn đã quyết hay chưa, nút nhận, sửa, bỏ qua. */
function _puPropParts({ unit, editState, openRows, onAcceptItem, onDismissItem, onReload, onStateChange }) {
  const lock = `proposal-${unit.id}`;
  const rows = document.createElement("div");
  rows.className = "srows";

  const button = (id, text, cls, onClick) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = id;
    btn.className = `btn btn-sm${cls ? ` ${cls}` : ""}`;
    btn.textContent = text;
    if (onClick) btn.addEventListener("click", () => onClick(btn));
    return btn;
  };
  const line = (text, cls = "cast-line") => {
    const p = document.createElement("p");
    p.className = cls;
    p.textContent = text;
    return p;
  };
  const why = (text) => {
    const p = document.createElement("p");
    p.className = "why";
    const b = document.createElement("b");
    b.textContent = "Vì sao: ";
    p.appendChild(b);
    p.appendChild(document.createTextNode(text));
    return p;
  };
  const bar = (...buttons) => {
    const acts = document.createElement("div");
    acts.className = "acts";
    for (const btn of buttons) acts.appendChild(btn);
    return acts;
  };
  const block = () => {
    const el = document.createElement("div");
    el.className = "pu-sug-item";
    return el;
  };
  const compare = (now, next) => {
    const cmp = document.createElement("div");
    cmp.className = "cmp";
    for (const [label, lines, none] of [["Đang có", now, true], ["Đề xuất", next, false]]) {
      const col = document.createElement("div");
      col.className = `cmp-col${none ? "" : " after"}`;
      const lbl = document.createElement("span");
      lbl.className = "label-sm";
      lbl.textContent = label;
      col.appendChild(lbl);
      const p = document.createElement("p");
      if (none && lines.empty) p.className = "none";
      lines.forEach((text, i) => {
        if (i > 0) p.appendChild(document.createElement("br"));
        p.appendChild(document.createTextNode(text));
      });
      col.appendChild(p);
      cmp.appendChild(col);
    }
    return cmp;
  };

  /** Gửi một lần quyết. Hỏng thì báo và giữ nguyên đề xuất. */
  const send = (rowKey, call, done, before = null) => (btn) => _plotAction(lock, async () => {
    if (before && !(await before(btn))) return;
    const giveBack = _plotHoldFocus();
    btn.disabled = true;
    try {
      await call();
      showToast(done);
      await onReload(rowKey);
    } catch (err) {
      showToast(_uiGetUserErrorText(err, "er_unknown"), true);
    } finally {
      btn.disabled = false;
      giveBack();
    }
  })();

  const accept = (rowKey, item, { label = "Nhận", cls = "btn-primary", done = _puMsg("ah_prop_accepted").title, before = null, id = rowKey } = {}) =>
    button(`${id}-yes`, label, cls, send(rowKey, () => onAcceptItem(unit.id, item, {}), done, before));
  const dismiss = (rowKey, item, { label = "Bỏ qua", done = _puMsg("ah_prop_dismissed").title, id = rowKey } = {}) =>
    button(`${id}-no`, label, "btn-quiet", send(rowKey, () => onDismissItem(unit.id, item), done));
  const edit = (rowKey, makeDraft, id = rowKey) =>
    button(`${id}-edit`, "Sửa rồi nhận", "", async () => {
      if (await editState.begin(unit.id, id, makeDraft())) {
        openRows.add(rowKey);
        onStateChange(`${id}-ctrl`);
      }
    });

  /**
   * Biểu mẫu sửa rồi nhận. `fields` là {khóa: trường}; khóa rỗng nghĩa là bản nháp chỉ có một chuỗi.
   * `read` trả giá trị sẽ gửi, hoặc null khi đã báo lỗi dưới ô.
   */
  const editForm = (rowKey, item, fields, okText, read, before = null) => {
    const box = document.createElement("div");
    const list = Object.entries(fields);
    list[0][1].ctrl.id = `${editState.key}-ctrl`;
    list[0][1].wrap.querySelector("label")?.setAttribute("for", list[0][1].ctrl.id);
    for (const [key, f] of list) {
      f.ctrl.addEventListener("input", () => {
        if (key) editState.draft[key] = f.ctrl.value;
        else editState.draft = f.ctrl.value;
        f.errEl.replaceChildren();
        if (f.ctrl.classList.contains("autogrow")) _uiAutoGrowTextarea(f.ctrl);
      });
      box.appendChild(f.wrap);
    }
    const fail = (text) => _puShowFieldError(list.at(-1)[1].errEl, text);
    const ok = button(`${editState.key}-ok`, okText, "btn-primary");
    const cancel = button(`${editState.key}-cancel`, "Thôi", "", () => editState.cancel());
    _puBindSave(ok, "click", editState.session, [ok, cancel, ...list.map(([, f]) => f.ctrl)], _plotAction(lock, async () => {
      const matches = _plotSaveTicket(editState.session, editState.draft);
      const value = read();
      if (!value) return;
      // AI vừa ra bản mới thì số thứ tự trỏ sang mục khác, không được ghi chữ này vào đó.
      if (item.kind !== "stages" && editState.outdated?.()) {
        const m = _puMsg("er_stale_page");
        fail(`${m.title} ${m.body}`);
        return;
      }
      if (before && !(await before(ok))) return;
      try {
        await onAcceptItem(unit.id, item, _puEditedValue(editState, value));
        if (matches(editState.session, editState.draft)) editState.key = null;
        showToast(_puMsg("ah_prop_accepted").title);
        await onReload(rowKey);
      } catch (err) {
        fail(_uiGetUserErrorText(err, "er_unknown"));
      }
    }));
    box.appendChild(bar(ok, cancel));
    return box;
  };

  const decided = (state) => line(_puMsg(state === "accepted" ? "ah_prop_accepted" : "ah_prop_dismissed").title, "small");

  /** Một phần của bản đề xuất. `items` là các mục phải quyết trong phần ấy. */
  const addRow = (key, title, note, items, body) => {
    const left = items.filter((x) => x.state === "pending").length;
    const same = (state) => items.every((x) => x.state === state);
    const tag = left === 0
      ? _plotTag(same("accepted") ? "Đã nhận" : same("dismissed") ? "Đã bỏ qua" : "Đã xong")
      : _plotTag(left === items.length ? "Chưa quyết" : `Còn ${left} mục chưa quyết`, true);
    const row = _plotRow({
      id: key,
      title,
      note,
      tags: items.length > 0 ? [tag] : [],
      body,
      open: openRows.has(key),
      onToggle: (open) => (open ? openRows.add(key) : openRows.delete(key)),
    });
    if (left > 0) row.dataset.pending = "1";
    rows.appendChild(row);
  };

  return { lock, rows, button, line, why, bar, block, compare, accept, dismiss, edit, editForm, decided, addRow };
}

/** Vỏ của một bản đề xuất: tiêu đề, nút i, câu báo số mục AI trả không dùng được. */
function _puPropShell(unit, suggestion, title, infoKey, infoLabel) {
  const card = document.createElement("section");
  card.className = "pl-prop";
  card.id = `prop-${unit.id}`;
  card.setAttribute("aria-labelledby", `prop-${unit.id}-t`);
  const head = document.createElement("div");
  head.className = "pl-prop-h";
  const h2 = document.createElement("h2");
  h2.className = "pl-title";
  h2.id = `prop-${unit.id}-t`;
  h2.textContent = title;
  head.appendChild(h2);
  head.appendChild(_puInfoBtn(infoKey, infoLabel));
  card.appendChild(head);
  const invalid = Number(suggestion.invalid_item_count || 0);
  if (invalid > 0) {
    card.appendChild(_uiRenderMessage({ kind: "warn", title: _puMsg("ah_ai_invalid", { k: invalid }).title }));
  }
  return { card, head };
}

/**
 * Đếm mạch ngầm chính của hồi theo mục được xếp cho hồi, khớp với danh sách hiện trong hồi.
 * Số máy chủ trả về đếm theo chương gieo và có vào gói gửi AI, nên chỉ thay ở màn này.
 */
function _puCountActDebts(units, foreshadows) {
  for (const act of units) {
    if (act.level !== "act") continue;
    const debts = foreshadows.filter(
      (f) => Number(f.planned_plot_unit_id) === Number(act.id) && f.weight === "major" && Number(f.long_running) !== 1 && f.status !== "dropped"
    );
    act.major_debt_total = debts.length;
    act.major_debt_resolved = debts.filter((f) => f.status === "resolved").length;
    act.close_suggested = act.status === "active" && debts.length > 0 && act.major_debt_resolved * 5 >= debts.length * 4;
  }
}

/** Đề xuất cho một hồi: các chặng, danh sách vai, mạch ngầm chính, không còn hợp, đề xuất sửa hồi. */
function _puBuildSplitActSuggestionCard({
  act,
  suggestion,
  charById,
  threadById = new Map(),
  debtById,
  onAcceptItem,
  onDismissItem,
  onReload,
  openRows,
  editState,
  onStateChange,
}) {
  if (!suggestion || suggestion.task !== "split_act") return null;
  const editing = editState.key && editState.unitId === act.id;
  if (!_puSuggestionPending(suggestion) && !editing) return null;

  const clean = (raw) => cleanPlotDisplayText(raw, { charById, threadById, debtById });
  const debtName = (id) => {
    const debt = id ? debtById.get(Number(id)) : null;
    return debt ? debt.label || debt.content : "";
  };
  const actNum = act.act_number || "";
  const curStages = _puSplitStageLines(act.stage_notes);
  const { card, head } = _puPropShell(act, suggestion, _puMsg("ah_prop_act", { n: actNum }).title, "ah_prop", "Đề xuất của AI");
  const ui = _puPropParts({ unit: act, editState, openRows, onAcceptItem, onDismissItem, onReload, onStateChange });
  const askReplace = async (btn) => curStages.length === 0 || _puOpenReplaceStagesDialog(curStages.length, btn);

  const stagesObj = _puHasStages(suggestion) ? suggestion.stages : null;
  const castObj = _puHasCastProposal(suggestion) ? suggestion.cast : null;
  const list = (items) => (Array.isArray(items) ? items : []).map((x, i) => ({ x, i })).filter(({ x }) => x);
  const hts = list(suggestion.hidden_threads);
  const nlfs = list(suggestion.no_longer_fits);
  const revs = list(suggestion.act_revise);
  const isPending = (item) => Boolean(item) && item.state === "pending";

  const queue = [];
  if (isPending(stagesObj)) queue.push({ kind: "stages" });
  if (isPending(castObj)) queue.push({ kind: "cast" });
  for (const { x, i } of hts) if (isPending(x)) queue.push({ kind: "hidden_thread", index: i });
  if (queue.length > 0) {
    const allBtn = ui.button(`prop-${act.id}-all`, "Nhận cả ba phần", "btn-primary", _plotAction(ui.lock, async () => {
      if (isPending(stagesObj) && !(await askReplace(allBtn))) return;
      if (editState.key && editState.unitId === act.id) {
        if (!(await editState.discard())) return;
        onStateChange();
      }
      allBtn.disabled = true;
      try {
        for (const item of queue) {
          await onAcceptItem(act.id, item, {});
        }
        // Đếm theo phần, vì phần mạch ngầm có thể gồm nhiều mục.
        const k = new Set(queue.map((item) => item.kind)).size;
        const all = [stagesObj, castObj, hts.length > 0].filter(Boolean).length;
        showToast(_puMsg(k > 1 && k === all ? "ah_prop_all_done" : "ah_prop_rest_done", { k, n: actNum }).title);
      } catch (err) {
        showToast(_uiGetUserErrorText(err, "er_unknown"), true);
      }
      await onReload(`sug-${act.id}-stages`);
      allBtn.disabled = false;
    }));
    allBtn.dataset.act = "ah-prop-all";
    head.appendChild(allBtn);
    card.appendChild(ui.line('"Nhận cả ba phần" nhận các chặng, danh sách vai và mạch ngầm chính; hai phần cuối bạn quyết từng mục.', "pl-note"));
  }

  // 1. Các chặng
  if (stagesObj) {
    const key = `sug-${act.id}-stages`;
    const item = { kind: "stages" };
    let body;
    if (editState.key === key) {
      const f = _puMakeField(key, _puMsg("ah_beats_edit").title, "ah_stage", editState.draft, { multiline: true, rows: 4 });
      body = ui.editForm(key, item, { "": f }, "Nhận bản đã sửa", () => {
        const lines = _puSplitStageLines(editState.draft);
        if (lines.length > 0) return { stages: lines };
        _puShowFieldError(f.errEl, _puMsg("ah_prop_stages_empty").title);
        return null;
      }, askReplace);
    } else {
      body = document.createElement("div");
      const now = curStages.map((text, i) => `${i + 1}. ${clean(text)}`);
      if (now.length === 0) {
        now.push("Chưa có chặng nào.");
        now.empty = true;
      }
      const next = stagesObj.stages.map((text, i) =>
        `${i + 1}. ${clean(text)}${stagesObj.turn_stage === i + 1 ? " (điểm ngoặt)" : ""}`);
      body.appendChild(ui.compare(now, next));
      body.appendChild(isPending(stagesObj)
        ? ui.bar(
            ui.accept(key, item, { before: askReplace }),
            ui.edit(key, () => stagesObj.stages.map(clean).join("\n")),
            ui.dismiss(key, item)
          )
        : ui.decided(stagesObj.state));
    }
    ui.addRow(
      key,
      `Các chặng (${stagesObj.stages.length})`,
      stagesObj.stages.slice(0, 3).map((s) => clean(_puParseStageLine(s).title)).join(" · "),
      [stagesObj],
      body
    );
  }

  // 2. Danh sách vai
  if (castObj) {
    const key = `sug-${act.id}-cast`;
    const item = { kind: "cast" };
    const body = document.createElement("div");
    body.appendChild(ui.line(
      `Trọng tâm: ${_puFormatCastLine(castObj.focus, charById)}. ` +
      `Có thể xuất hiện: ${_puFormatCastLine(castObj.may_appear, charById)}. ` +
      `Vắng mặt cả hồi: ${_puFormatCastLine(castObj.absent, charById)}.`
    ));
    if (isPending(castObj)) {
      body.appendChild(ui.line(_puMsg("ah_prop_cast_note").title, "small"));
      body.appendChild(ui.bar(ui.accept(key, item), ui.dismiss(key, item)));
    } else {
      body.appendChild(ui.decided(castObj.state));
    }
    ui.addRow(key, "Danh sách vai", `Trọng tâm: ${_puFormatCastLine(castObj.focus, charById)}`, [castObj], body);
  }

  // 3. Mạch ngầm chính
  if (hts.length > 0) {
    const key = `sug-${act.id}-ht`;
    const body = document.createElement("div");
    const perKind = new Map();
    for (const { x } of hts) {
      if (isPending(x)) perKind.set(x.category || "foreshadow", (perKind.get(x.category || "foreshadow") || 0) + 1);
    }
    for (const [kind, k] of perKind) {
      if (k <= 2) continue;
      const m = _puMsg("ah_prop_too_many", { k, kind: _HIDDEN_THREAD_CATEGORY_LABELS[kind] || "phục bút" });
      body.appendChild(_uiRenderMessage({ kind: "warn", title: m.title }));
    }
    for (const { x: h, i } of hts) {
      const id = `${key}-${i}`;
      const item = { kind: "hidden_thread", index: i };
      const known = debtName(h.debt);
      const box = ui.block();
      if (editState.key === id) {
        const label = _puMakeField(`${id}-l`, "Nhãn", null, editState.draft.label);
        const content = _puMakeField(`${id}-c`, "Nội dung", null, editState.draft.content, { multiline: true, rows: 2 });
        box.appendChild(ui.editForm(key, item, { label, content }, "Nhận bản đã sửa", () => {
          if (editState.draft.content.trim()) {
            return { label: editState.draft.label.trim(), content: editState.draft.content.trim() };
          }
          _puShowFieldError(content.errEl, _puMsg("ah_prop_content_empty").title);
          return null;
        }));
      } else {
        box.appendChild(ui.line(
          `${h.action === "resolve" ? "Nên giải trong hồi: " : "Nên mở: "}"${known || clean(h.label || h.content)}"`
        ));
        if (!known && h.label && h.content) box.appendChild(ui.line(clean(h.content), "small"));
        if (isPending(h)) {
          box.appendChild(ui.line(_puMsg(known ? "ah_prop_debt_existing" : "ah_prop_debt_new").title, "small"));
          const buttons = [ui.accept(key, item, { id }), ui.dismiss(key, item, { id })];
          if (!known) {
            buttons.splice(1, 0, ui.edit(key, () => ({ label: clean(h.label), content: clean(h.content) }), id));
          }
          box.appendChild(ui.bar(...buttons));
        } else {
          box.appendChild(ui.decided(h.state));
        }
      }
      body.appendChild(box);
    }
    const fresh = hts.filter(({ x }) => !x.debt).length;
    ui.addRow(
      key,
      `Mạch ngầm chính (${hts.length}${fresh > 0 ? `, ${_puMsg("ah_prop_new", { k: fresh }).title}` : ""})`,
      hts.map(({ x }) => debtName(x.debt) || `mới: "${clean(x.label || x.content)}"`).join(" · "),
      hts.map(({ x }) => x),
      body
    );
  }

  // 4. Không còn hợp
  if (nlfs.length > 0) {
    const key = `sug-${act.id}-nlf`;
    const body = document.createElement("div");
    const intro = ui.line("Mục mạch ngầm AI thấy không còn hợp với kế hoạch hồi. ", "small");
    intro.appendChild(_puInfoBtn("ah_nlf", "Không còn hợp"));
    body.appendChild(intro);
    for (const { x: n, i } of nlfs) {
      const id = `${key}-${i}`;
      const item = { kind: "no_longer_fits", index: i };
      const title = debtName(n.debt) || "Mục mạch ngầm";
      const kept = _puMsg("ah_nlf_kept", { title }).title;
      const dropped = _puMsg("ah_nlf_dropped", { title }).title;
      const box = ui.block();
      const name = document.createElement("p");
      const strong = document.createElement("b");
      strong.textContent = title;
      name.appendChild(strong);
      box.appendChild(name);
      box.appendChild(ui.why(clean(n.reason || "")));
      box.appendChild(isPending(n)
        ? ui.bar(
            ui.accept(key, item, { id, label: "Bỏ mục này", cls: "", done: dropped }),
            ui.dismiss(key, item, { id, label: "Giữ lại", done: kept })
          )
        : ui.line(n.state === "accepted" ? dropped : kept, "small"));
      body.appendChild(box);
    }
    // "Đã nhận" ở phần này dễ hiểu ngược, nên quyết xong chỉ ghi "Đã xong".
    ui.addRow(
      key,
      `Không còn hợp (${nlfs.length})`,
      nlfs.map(({ x }) => debtName(x.debt)).filter(Boolean).join(" · "),
      nlfs.map(({ x }) => ({ state: isPending(x) ? "pending" : "done" })),
      body
    );
  }

  // 5. Đề xuất sửa hồi
  if (revs.length > 0) {
    const key = `sug-${act.id}-rev`;
    const nameOf = (field) => _ACT_REVISE_FIELD_LABELS[field] || _puFieldLabel(field);
    const body = document.createElement("div");
    const intro = ui.line(`Chỗ AI đề xuất sửa trong kế hoạch hồi ${actNum}. `, "small");
    intro.appendChild(_puInfoBtn("ah_revise", "Đề xuất sửa hồi"));
    body.appendChild(intro);
    for (const { x: r, i } of revs) {
      const id = `${key}-${i}`;
      const item = { kind: "act_revise", index: i };
      const box = ui.block();
      if (editState.key === id) {
        const f = _puMakeField(id, nameOf(r.field), null, editState.draft, { multiline: true, rows: 3 });
        box.appendChild(ui.editForm(key, item, { "": f }, "Nhận bản đã sửa", () => {
          if (editState.draft.trim()) return { value: editState.draft.trim() };
          _puShowFieldError(f.errEl, _puMsg("ah_prop_revise_empty").title);
          return null;
        }));
      } else {
        const name = document.createElement("p");
        const strong = document.createElement("b");
        strong.textContent = nameOf(r.field);
        name.appendChild(strong);
        box.appendChild(name);
        const cur = clean(_puNfcTrim(act[r.field]));
        const now = [cur || "Chưa ghi."];
        now.empty = !cur;
        box.appendChild(ui.compare(now, [clean(r.value || "")]));
        box.appendChild(ui.why(clean(r.reason || "")));
        if (r.source) box.appendChild(ui.line(`Dựa vào: ${clean(r.source)}`, "small"));
        box.appendChild(isPending(r)
          ? ui.bar(
              ui.accept(key, item, { id }),
              ui.edit(key, () => clean(r.value), id),
              ui.dismiss(key, item, { id })
            )
          : ui.decided(r.state));
      }
      body.appendChild(box);
    }
    ui.addRow(
      key,
      `Đề xuất sửa hồi (${revs.length})`,
      revs.map(({ x }) => nameOf(x.field)).join(" · "),
      revs.map(({ x }) => x),
      body
    );
  }

  card.appendChild(ui.rows);
  return card;
}

/** Đề xuất chia hồi cho một arc: từng hồi một, kèm mạch ngầm của hồi ấy. */
function _puBuildSplitArcSuggestionCard({
  arc,
  arcOrder,
  suggestion,
  charById,
  threadById,
  debtById,
  onAcceptItem,
  onDismissItem,
  onReload,
  openRows,
  editState,
  onStateChange,
}) {
  if (!suggestion || suggestion.task !== "split_arc") return null;
  const editing = editState.key && editState.unitId === arc.id;
  if (!_puSuggestionPending(suggestion) && !editing) return null;

  const clean = (raw) => cleanPlotDisplayText(raw, { charById, threadById, debtById });
  const { card } = _puPropShell(arc, suggestion, _puMsg("ah_prop_arc", { n: arcOrder }).title, "ah_split_arc", "Đề xuất chia hồi");
  card.classList.add("pu-arc-prop");
  const ui = _puPropParts({ unit: arc, editState, openRows, onAcceptItem, onDismissItem, onReload, onStateChange });
  const isPending = (item) => Boolean(item) && item.state === "pending";

  (Array.isArray(suggestion.acts) ? suggestion.acts : []).forEach((a, i) => {
    if (!a) return;
    const key = `split-${arc.id}-${i}`;
    const item = { kind: "act", index: i };
    const threads = (Array.isArray(a.hidden_threads) ? a.hidden_threads : []).map((h, hi) => ({ h, hi })).filter(({ h }) => h);
    const body = document.createElement("div");

    if (editState.key === key) {
      const d = editState.draft;
      const fields = {
        title: _puMakeField(`${key}-t`, "Tên", "ah_name", d.title),
        planned_chapters: _puMakeField(`${key}-p`, "Số chương dự kiến", "ah_count", d.planned_chapters, { inputMode: "numeric" }),
        purpose: _puMakeField(`${key}-pu`, "Mục đích", "ah_aim", d.purpose, { multiline: true, rows: 2 }),
        end_state: _puMakeField(`${key}-e`, "Kết ở tình thế", "ah_end", d.end_state, { multiline: true, rows: 2 }),
        turn: _puMakeField(`${key}-tu`, "Điểm ngoặt", "ah_turn", d.turn, { multiline: true, rows: 2 }),
        stages: _puMakeField(`${key}-st`, _puMsg("ah_beats_edit").title, "ah_stage", d.stages, { multiline: true, rows: 3 }),
      };
      body.appendChild(ui.editForm(key, item, fields, "Nhận hồi này", () => {
        const draft = editState.draft;
        const plan = draft.planned_chapters.trim();
        if (plan !== "" && (!/^\d+$/.test(plan) || parseInt(plan, 10) < 1)) {
          _puShowFieldError(fields.planned_chapters.errEl, _puMsg("ah_count_invalid").title);
          return null;
        }
        return {
          title: draft.title.trim(),
          planned_chapters: plan === "" ? null : parseInt(plan, 10),
          purpose: draft.purpose.trim(),
          end_state: draft.end_state.trim(),
          turn: draft.turn.trim(),
          stages: _puSplitStageLines(draft.stages),
        };
      }));
    } else {
      const stages = document.createElement("span");
      (a.stages || []).forEach((st, si) => {
        if (si > 0) stages.appendChild(document.createElement("br"));
        stages.appendChild(document.createTextNode(`${si + 1}. ${clean(st)}`));
      });
      const cast = a.cast || {};
      body.appendChild(
        _puBuildKv([
          _puMakeKvRow("Số chương dự kiến", a.planned_chapters ? `${a.planned_chapters} chương` : ""),
          _puMakeKvRow("Mục đích", clean(a.purpose || "")),
          _puMakeKvRow("Kết ở tình thế", clean(a.end_state || "")),
          _puMakeKvRow("Điểm ngoặt", clean(a.turn || "")),
          _puMakeKvRow("Các chặng", (a.stages || []).length ? stages : ""),
          _puMakeKvRow(
            "Danh sách vai",
            `Trọng tâm: ${_puFormatCastLine(cast.focus, charById)} · ` +
              `Có thể xuất hiện: ${_puFormatCastLine(cast.may_appear, charById)} · ` +
              `Vắng mặt: ${_puFormatCastLine(cast.absent, charById)}`
          ),
        ])
      );
      body.appendChild(isPending(a)
        ? ui.bar(
            ui.accept(key, item, { label: "Nhận hồi này" }),
            ui.edit(key, () => ({
              title: clean(a.title),
              planned_chapters: a.planned_chapters ? String(a.planned_chapters) : "",
              purpose: clean(a.purpose),
              end_state: clean(a.end_state),
              turn: clean(a.turn),
              stages: (a.stages || []).map(clean).join("\n"),
            })),
            ui.dismiss(key, item)
          )
        : ui.line(a.state === "accepted" ? "Đã nhận hồi này." : "Đã bỏ qua hồi này.", "small"));
    }

    if (threads.length > 0) {
      const sub = document.createElement("h3");
      sub.className = "pl-h";
      sub.textContent = "Mạch ngầm của hồi này";
      body.appendChild(sub);
    }
    for (const { h, hi } of threads) {
      const id = `${key}-ht-${hi}`;
      const htItem = { kind: "hidden_thread", act_index: i, index: hi };
      const debt = h.debt ? debtById.get(Number(h.debt)) : null;
      const box = ui.block();
      box.appendChild(ui.line(debt
        ? `Nên giải: "${debt.label || debt.content}"`
        : `Nên mở: "${clean(h.label || h.content)}" (mục mới)`));
      if (!debt && h.label && h.content) box.appendChild(ui.line(clean(h.content), "small"));
      if (!isPending(h)) {
        box.appendChild(ui.decided(h.state));
      } else {
        let yes;
        if (a.state === "accepted") {
          yes = ui.accept(key, htItem, { id, cls: "" });
        } else {
          // Nút khóa mờ hơn chữ thường, nên lý do phải nằm ngay cạnh và đọc rõ.
          const locked = ui.button(`${id}-yes`, "Nhận", "");
          const reason = document.createElement("span");
          reason.className = "locked-why";
          _uiBindLockedButton(locked, reason, _puMsg("ah_prop_need_act").title);
          yes = document.createElement("span");
          yes.className = "locked";
          yes.appendChild(locked);
          yes.appendChild(reason);
        }
        box.appendChild(ui.bar(yes, ui.dismiss(key, htItem, { id })));
      }
      body.appendChild(box);
    }

    const firstKey = `split-first-${arc.id}-${suggestion.created_at || ""}`;
    if (!openRows.has(firstKey)) {
      openRows.add(firstKey);
      openRows.add(key);
    }
    ui.addRow(
      key,
      [`Hồi đề xuất ${i + 1}`, clean(_uiUnitName("act", a.title))].filter(Boolean).join(" · "),
      a.planned_chapters ? `${a.planned_chapters} chương` : "",
      [a, ...threads.map(({ h }) => h)],
      body
    );
  });

  const closeObj = suggestion.close_in_this_arc || {};
  const closeT = (closeObj.threads || []).map((id) => threadById.get(Number(id))).filter(Boolean);
  const closeD = (closeObj.debts || []).map((id) => debtById.get(Number(id))).filter(Boolean);
  if (closeT.length > 0 || closeD.length > 0) {
    const body = document.createElement("div");
    if (closeT.length > 0) body.appendChild(ui.line(`Tuyến: ${closeT.map((t) => t.title).join(", ")}.`));
    if (closeD.length > 0) {
      body.appendChild(ui.line(`Mạch ngầm chính: ${closeD.map((d) => d.label || d.content).join(", ")}.`));
    }
    body.appendChild(ui.line("Phần này chỉ để bạn biết; app không đổi gì.", "small"));
    ui.addRow(
      `close-${arc.id}`,
      "Nên khép trong arc này",
      `${closeT.length} tuyến · ${closeD.length} mạch ngầm chính`,
      [],
      body
    );
  }

  card.appendChild(ui.rows);
  return card;
}

/**
 * Dựng màn Arc và hồi (#/world/plot_units).
 */
async function renderPlotUnitsSubsection(container, book, options = {}) {
  const extStale = typeof options.isStaleLoad === "function" ? options.isStaleLoad : () => false;
  const myGen = ++_puLoadGen;
  const isStale = () => myGen !== _puLoadGen || extStale();

  let currentBook = book;
  let unitsList = [];
  let overviewData = null;
  let charactersList = [];
  let threadsList = [];
  let foreshadowsList = [];
  let suggestionsByUnit = new Map();
  let reports = new Map();

  const fetchAllData = async () => {
    const [freshBook, unitsRes, ovRes, charsRes, threadsRes, debtsRes] = await Promise.all([
      callApi(`/api/books/${book.id}`, { silentError: true }),
      callApi(`/api/books/${book.id}/plot_units`, { silentError: true }),
      callApi(`/api/books/${book.id}/overview`, { silentError: true }),
      callApi(`/api/books/${book.id}/characters?include_deleted=true`, { silentError: true }),
      callApi(`/api/books/${book.id}/plot_threads`, { silentError: true }),
      callApi(`/api/books/${book.id}/foreshadows`, { silentError: true }),
    ]);
    const suggestions = new Map();
    const freshReports = new Map();
    await Promise.all(unitsRes.map(async (unit) => {
      const id = Number(unit.id);
      if (unit.status !== "closed") {
        const suggestion = await callApi(`/api/plot_units/${id}/plan_suggestion`, { silentError: true });
        if (suggestion) suggestions.set(id, suggestion);
      } else if (unit.level === "arc") {
        const report = await callApi(`/api/plot_units/${id}/close_report`, { silentError: true });
        freshReports.set(id, report);
      }
    }));
    return () => {
      // Hồi vừa thành đang viết thì mở sẵn. Hồi đã mở sẵn mà bạn khép lại thì để yên.
      const before = new Set(unitsList.filter((u) => u.status === "active").map((u) => Number(u.id)));
      for (const u of unitsRes) {
        if (u.level === "act" && u.status === "active" && !before.has(Number(u.id))) _puExpandedActIds.add(Number(u.id));
      }
      currentBook = freshBook;
      unitsList = unitsRes;
      overviewData = ovRes;
      charactersList = charsRes;
      threadsList = threadsRes;
      foreshadowsList = debtsRes;
      _puCountActDebts(unitsList, foreshadowsList);
      suggestionsByUnit = suggestions;
      reports = freshReports;
    };
  };

  const loader = _plotLoader("plot_units", book.id, isStale, fetchAllData, (background) => {
    if (!background || !isAnyDirty()) renderScreenContents();
    else showRunning();
  });
  const reloadAll = loader.reload;
  await loader.start();
  if (isStale()) return;

  // Trạng thái biểu mẫu tại chỗ
  let addingMode = null; // null | "arc" | "act"
  let addingDraft = null;
  let editingActId = null;
  let editingActDraft = null;
  let editingActOrig = null;
  let editingArcId = null;
  let editingArcDraft = null;
  let editingArcOrig = null;
  let editingStageKey = null; // Giữ cả danh sách gốc để phát hiện thay đổi khi lưu.
  let editingStageDraft = "";
  let editingStageOrig = "";
  let openedFrom = ""; // Nút đã mở biểu mẫu, để trả con trỏ về đó khi xong.
  let focusNext = [];
  let proposalNext = null; // Mục đề xuất vừa quyết, để đặt con trỏ sau khi tải lại.
  let drawNextBar = () => {};
  const sugOpenRows = new Set();
  const folds = new Set();
  const foldState = (key) => ({
    open: folds.has(key),
    onToggle: (open) => open ? folds.add(key) : folds.delete(key),
  });
  const sugEditState = {
    key: null, draft: null, original: null, session: null,
    async discard() {
      if (!(await confirmDiscard())) return false;
      clearEditStates();
      return true;
    },
    async cancel() {
      if (!(await confirmDiscard())) return;
      focusOn(`${this.key}-edit`);
      clearEditStates();
      renderScreenContents();
    },
    async begin(unitId, key, draft) {
      if (!(await this.discard())) return false;
      Object.assign(this, { unitId, key, draft, original: JSON.stringify(draft), session: {} });
      this.madeAt = suggestionsByUnit.get(Number(unitId))?.created_at;
      return true;
    },
    outdated() {
      return this.madeAt !== suggestionsByUnit.get(Number(this.unitId))?.created_at;
    },
  };
  let addingOrig = null;
  const currentDraft = () => addingDraft || editingActDraft || editingArcDraft || editingStageKey;
  const saveTicket = () => _plotSaveTicket(currentDraft(), editingStageKey ? editingStageDraft : currentDraft());
  const finishSave = (matches) => {
    if (matches(currentDraft(), editingStageKey ? editingStageDraft : currentDraft())) clearEditStates();
  };
  const bindSubmit = (form, draft, controls, save) => {
    _puBindSave(form, "submit", draft, controls, () => {
      if (draft === currentDraft()) return save();
    });
  };

  const isAnyDirty = () => {
    if (sugEditState.key) return JSON.stringify(sugEditState.draft) !== sugEditState.original;
    if (addingMode && addingDraft) {
      return JSON.stringify(addingDraft) !== addingOrig;
    }
    if (editingActId !== null && editingActDraft && editingActOrig) {
      return Object.keys(editingActOrig).some(
        (k) => String(editingActDraft[k] || "") !== String(editingActOrig[k] || "")
      );
    }
    if (editingArcId !== null && editingArcDraft && editingArcOrig) {
      return Object.keys(editingArcOrig).some(
        (k) => String(editingArcDraft[k] || "") !== String(editingArcOrig[k] || "")
      );
    }
    if (editingStageKey !== null) {
      return editingStageDraft !== editingStageOrig;
    }
    return false;
  };

  const getDirtyLabel = () => {
    if (sugEditState.key) return "đề xuất của AI";
    if (addingMode === "arc") return "arc mới";
    if (addingMode === "act") return "hồi mới";
    if (editingActId !== null) {
      const a = unitsList.find((u) => Number(u.id) === editingActId);
      return a ? `kế hoạch hồi ${a.act_number || ""}` : "kế hoạch hồi";
    }
    if (editingArcId !== null) return "kế hoạch arc";
    if (editingStageKey !== null) return `chặng ${editingStageKey.index + 1}`;
    return "thay đổi";
  };

  /** Lần vẽ tới đưa con trỏ tới mục đầu tiên còn trên màn, trừ khi bạn đang gõ ở ô khác. */
  const focusOn = (...ids) => {
    focusNext = ids;
  };
  const applyFocus = () => {
    const ids = focusNext;
    focusNext = [];
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    ids.map((id) => id && document.getElementById(id)).find(Boolean)?.focus();
  };

  /** Đưa tới khung đề xuất của một hồi hay arc, con trỏ vào phần đầu tiên chưa quyết. */
  const showProposal = (unitId) => {
    const card = pad.querySelector(`#prop-${unitId}`);
    if (!card) return;
    if (typeof card.scrollIntoView === "function") card.scrollIntoView({ block: "start" });
    const row = [...card.querySelectorAll(".pl-row")].find((x) => x.dataset.pending);
    (row || card).querySelector(".srow-h")?.focus({ preventScroll: true });
  };

  /** Mở sẵn một hồi, kể cả khi hồi ấy nằm trong nhóm đang gập ở cuối màn. */
  const revealAct = (actId) => {
    _puExpandedActIds.add(actId);
    const isIt = (act) => Number(act.id) === actId;
    const { closed, loose } = _puArrange(unitsList);
    if (loose.some(isIt)) folds.add("loose");
    if (closed.some((group) => group.acts.some(isIt))) _puClosedArcsExpanded = true;
  };

  const confirmDiscard = async () => {
    if (!isAnyDirty()) return true;
    if (typeof _worldConfirmDiscardUnsaved === "function") {
      return _worldConfirmDiscardUnsaved(getDirtyLabel());
    }
    return true;
  };

  const clearEditStates = () => {
    sugEditState.key = null;
    sugEditState.draft = null;
    sugEditState.session = null;
    addingMode = null;
    addingDraft = null;
    editingActId = null;
    editingActDraft = null;
    editingActOrig = null;
    editingArcId = null;
    editingArcDraft = null;
    editingArcOrig = null;
    editingStageKey = null;
    editingStageDraft = "";
    editingStageOrig = "";
  };

  const headAddArcBtn = document.createElement("button");
  headAddArcBtn.type = "button";
  headAddArcBtn.className = "btn";
  headAddArcBtn.id = "pu-add-arc";
  headAddArcBtn.appendChild(_puIcon("i-plus", "ic ic-sm"));
  headAddArcBtn.appendChild(document.createTextNode("Thêm arc"));

  const headAddActBtn = document.createElement("button");
  headAddActBtn.type = "button";
  headAddActBtn.className = "btn";
  headAddActBtn.id = "pu-add-act";
  headAddActBtn.appendChild(_puIcon("i-plus", "ic ic-sm"));
  headAddActBtn.appendChild(document.createTextNode("Thêm hồi"));

  const { screen, nextSlot, pad } = _buildWorldAreaShell({
    book: currentBook,
    area: "plot",
    activeTab: "plot_units",
    narrow: false,
    headActions: [headAddArcBtn, headAddActBtn],
  });

  const openAddForm = async (mode, defaultParentId = null, from = `pu-add-${mode}`) => {
    if (!(await confirmDiscard())) return;
    clearEditStates();
    openedFrom = from;
    focusOn("pu-add-title");
    addingMode = mode;
    addingDraft = {
      parent_id: defaultParentId !== null ? String(defaultParentId) : "",
      title: "",
      planned_chapters: "",
      purpose: "",
      start_state: "",
      end_state: "",
      turn: "",
      stage_notes: "",
    };
    addingOrig = JSON.stringify(addingDraft);
    renderScreenContents();
  };

  headAddArcBtn.addEventListener("click", () => openAddForm("arc", null));
  headAddActBtn.addEventListener("click", () => {
    const openArcs = unitsList.filter((u) => u.level === "arc" && u.status !== "closed");
    openAddForm("act", openArcs.length > 0 ? openArcs[0].id : null);
  });

  const arcNumber = (unit) => unitsList.filter((u) => u.level === "arc").findIndex((u) => u.id === unit.id) + 1;

  const closeUnit = (unit, trigger = null) => {
    const isArc = unit.level === "arc";
    const n = isArc ? arcNumber(unit) : unit.act_number;
    const span = _puBuildArcSpanMap(unitsList, overviewData).actSpanMap.get(Number(unit.id));
    _puOpenCloseDialog(unit, span, foreshadowsList, trigger, async () => {
      keepUnit(await callApi(`/api/plot_units/${unit.id}/close`, { method: "POST" }));
      const planned = unitsList.find((u) => u.level === "act" && u.status === "planned");
      const msg = _puMsg(isArc ? "ah_arc_closed" : "ah_closed", { n, m: planned?.act_number || "mới" });
      showToast(msg.title, { undoLabel: msg.button, onUndo: () => runConsolidate(unit, null) });
      if (isArc) _puClosedArcsExpanded = true;
      focusOn(isArc ? `arc-more-${unit.id}` : `act-${unit.id}-h`);
      await reloadAll();
    }, n);
  };

  /** Giữ bản máy chủ vừa trả, để lần tải lại sau đó có hỏng thì màn vẫn không mời làm lại việc đã xong. */
  const keepUnit = (updated) => {
    if (!updated?.id) return;
    if (updated.status && updated.status !== "closed") _puConsFailed.delete(Number(updated.id));
    unitsList = unitsList.map((u) => (Number(u.id) === Number(updated.id) ? { ...u, ...updated } : u));
  };

  /** Nút chạy AI: lúc đang chạy thì khóa và đổi chữ, kể cả khi rời màn rồi quay lại. */
  const markRunning = (btn, kind, unitId, idle) => {
    btn.dataset[kind] = String(unitId);
    btn.dataset.idle = idle;
    btn.appendChild(document.createElement("span"));
    syncRunning(btn);
  };
  const syncRunning = (btn) => {
    const isAi = Boolean(btn.dataset.aiUnit);
    const running = (isAi ? _puLastAiRunning : _puLastConsRunning).has(Number(btn.dataset.aiUnit || btn.dataset.consUnit));
    btn.disabled = running;
    btn.querySelector("span").textContent = running ? (isAi ? "Đang đề xuất…" : "Đang gộp…") : btn.dataset.idle;
  };
  /** Vẽ lại sau khi việc của AI đổi trạng thái; còn chữ chưa lưu thì chỉ đổi những chỗ không chứa chữ ấy. */
  const showRunning = () => {
    if (isStale() || !pad.childElementCount) return;
    if (!isAnyDirty()) {
      renderScreenContents();
      return;
    }
    for (const btn of pad.querySelectorAll("button")) {
      if (btn.dataset.aiUnit || btn.dataset.consUnit) syncRunning(btn);
    }
    drawProposals();
    drawNextBar();
    applyFocus();
  };

  /** Chạy một việc của AI cho hồi hay arc. Trạng thái nằm ở cấp file nên rời màn rồi quay lại vẫn đúng. */
  const runAi = async (unit, trigger, runningSet, runningText, call) => {
    const unitId = Number(unit.id);
    const fromId = trigger?.id;
    // Bấm từ dòng Việc tiếp theo thì nút ấy mất ngay, nên con trỏ sang nút kế tiếp hoặc hồi đang chạy
    const keepFocus = () => {
      if (!fromId && !isStale()) {
        _uiRestoreFocus(nextSlot.querySelector("button"), document.getElementById(`act-${unitId}-h`), document.getElementById(`arc-more-${unitId}`));
      }
    };
    runningSet.add(unitId);
    showToast(runningText);
    showRunning();
    keepFocus();
    try {
      await call(unitId);
    } finally {
      runningSet.delete(unitId);
      const now = document.activeElement;
      if (fromId && (!now || now === document.body)) focusOn(fromId);
      await reloadAll(true);
      keepFocus();
    }
  };
  const showAiError = (err) => _uiShowApiErrorBanner(_uiResolveErrorForCaller(err, "er_unknown"));

  const runAiPlan = async (unit, aiBtn) => {
    const isArc = unit.level === "arc";
    if (_puLastAiRunning.has(Number(unit.id))) return;
    if (sugEditState.key && sugEditState.unitId === unit.id) {
      if (!(await sugEditState.discard())) return;
    }
    const n = isArc ? arcNumber(unit) : unit.act_number;
    await runAi(unit, aiBtn, _puLastAiRunning, _puMsg(isArc ? "ah_ai_arc_running" : "ah_ai_running", { n }).title, async (unitId) => {
      try {
        const sug = await callApi(`/api/plot_units/${unitId}/plan_suggestion`, {
          method: "POST",
          silentError: true,
        });
        if (!_puLastAiRunning.has(unitId)) return; // đã sang sách khác
        if (sug && typeof sug === "object") suggestionsByUnit.set(unitId, sug);
        if (!isArc) {
          revealAct(unitId);
          sugOpenRows.add(`sug-${unitId}-stages`);
        }
        // Bản đề xuất không còn mục nào dùng được thì không có khung để ghi, nên nói ngay ở lời báo.
        if (!_puSuggestionPending(sug) && Number(sug?.invalid_item_count || 0) > 0) {
          showToast(_puMsg("ah_ai_invalid", { k: sug.invalid_item_count }).title, true);
          return;
        }
        const k = Array.isArray(sug?.acts) ? sug.acts.length : 0;
        // Đã rời màn thì chỉ báo xong, vì khung đề xuất không còn trên màn để đưa tới.
        const see = isStale() ? {} : { undoLabel: "Xem đề xuất", onUndo: () => showProposal(unitId) };
        showToast(_puMsg(isArc ? "ah_ai_arc_done" : "ah_ai_done", { k, n }).title, see);
      } catch (err) {
        showAiError(err);
      }
    });
  };

  const runConsolidate = async (unit, consBtn) => {
    const isArc = unit.level === "arc";
    if (_puLastConsRunning.has(Number(unit.id))) return;
    const n = isArc ? arcNumber(unit) : unit.act_number;
    _puConsFailed.delete(Number(unit.id));
    await runAi(unit, consBtn, _puLastConsRunning, _puMsg(isArc ? "ah_cons_arc_running" : "ah_cons_running", { n }).title, async (unitId) => {
      try {
        const result = await callApi(`/api/plot_units/${unitId}/consolidate`, {
          method: "POST",
          silentError: true,
        });
        if (!_puLastConsRunning.has(unitId)) return; // đã sang sách khác
        keepUnit({ id: unitId, consolidation_state: "done", ...(result?.summary ? { summary: result.summary } : {}) });
        showToast(_puMsg(isArc ? "ah_cons_arc_done" : "ah_cons_done", { n }).title);
      } catch (err) {
        _puConsFailed.set(unitId, err?.code || "er_unknown");
        if (err?.code === "er_ai_shape_twice") showToast(_puMsg("ah_cons_failed").title, true);
        else showAiError(err);
      }
    });
  };

  const hasPendingSuggestion = (unit) =>
    unit.status !== "closed" && _puSuggestionPending(suggestionsByUnit.get(Number(unit.id)));

  const countSaved = (updated, fromId) => {
    keepUnit(updated);
    focusOn(fromId);
    return reloadAll();
  };

  /** Gửi một lần quyết đề xuất, rồi giữ bản máy chủ vừa trả. */
  const decideProposal = async (unitId, action, body) => {
    const res = await callApi(`/api/plot_units/${unitId}/plan_suggestion/${action}`, {
      method: "POST",
      body,
      silentError: true,
    });
    if (res?.task) suggestionsByUnit.set(Number(unitId), res);
    else {
      const sug = suggestionsByUnit.get(Number(unitId));
      if (sug) _puMarkDecided(sug, body.item, action === "accept" ? "accepted" : "dismissed");
    }
    return res;
  };

  /**
   * Khung đề xuất ở đầu trang: mỗi hồi, mỗi arc còn mục chưa quyết là một khối, xếp theo thứ tự trong sách.
   * Vẽ lại lúc còn chữ chưa lưu thì khối đang có chữ ấy được giữ nguyên.
   */
  const drawProposals = () => {
    let frame = pad.querySelector("#pu-proposals");
    if (!frame) {
      frame = document.createElement("div");
      frame.id = "pu-proposals";
      pad.appendChild(frame);
    }
    const restore = _plotRememberFocus(pad);
    const kept = sugEditState.key && isAnyDirty() ? frame.querySelector(`#prop-${sugEditState.unitId}`) : null;
    const maps = {
      charById: new Map(charactersList.map((c) => [Number(c.id), c])),
      threadById: new Map(threadsList.map((t) => [Number(t.id), t])),
      debtById: new Map(foreshadowsList.map((f) => [Number(f.id), f])),
    };
    const cards = [];
    for (const unit of unitsList) {
      if (kept && Number(sugEditState.unitId) === Number(unit.id)) {
        cards.push(kept);
        continue;
      }
      if (unit.status === "closed") continue;
      const common = {
        ...maps,
        suggestion: suggestionsByUnit.get(Number(unit.id)),
        openRows: sugOpenRows,
        editState: sugEditState,
        onStateChange: (focusId) => {
          focusOn(focusId);
          renderScreenContents();
        },
        onReload: (rowKey) => {
          proposalNext = { unitId: Number(unit.id), rowKey };
          return reloadAll();
        },
        onAcceptItem: (unitId, item, value) => decideProposal(unitId, "accept", { item, value }),
        onDismissItem: (unitId, item) => decideProposal(unitId, "dismiss", { item }),
      };
      const card = unit.level === "arc"
        ? _puBuildSplitArcSuggestionCard({ ...common, arc: unit, arcOrder: arcNumber(unit) })
        : _puBuildSplitActSuggestionCard({ ...common, act: unit });
      if (card) cards.push(card);
    }
    for (const old of [...frame.children]) if (old !== kept) old.remove();
    const at = cards.indexOf(kept);
    cards.forEach((card, i) => {
      if (card === kept) return;
      if (at >= 0 && i < at) frame.insertBefore(card, kept);
      else frame.appendChild(card);
    });
    frame.hidden = cards.length === 0;
    restore();
  };

  /** Quyết xong một mục thì con trỏ ở lại phần ấy nếu còn mục, không thì sang phần kế tiếp chưa quyết. */
  const focusAfterDecision = () => {
    if (!proposalNext) return;
    const { unitId, rowKey } = proposalNext;
    proposalNext = null;
    const rows = [...pad.querySelectorAll(`#prop-${unitId} .pl-row`)];
    const from = Math.max(0, rows.findIndex((row) => row.id === rowKey));
    const next = [...rows.slice(from), ...rows.slice(0, from)].find((row) => row.dataset.pending);
    focusOn(next && `${next.id}-h`, `act-${unitId}-h`, `arc-more-${unitId}`);
  };

  /** Dòng ở hồi, ở arc dẫn lên khung đề xuất. */
  const buildProposalLink = (unit, title) => {
    const p = document.createElement("p");
    p.className = "pl-note";
    p.appendChild(document.createTextNode(`${title}. `));
    const link = document.createElement("button");
    link.type = "button";
    link.className = "link";
    link.id = `prop-link-${unit.id}`;
    link.textContent = "Xem đề xuất";
    link.addEventListener("click", () => showProposal(Number(unit.id)));
    p.appendChild(link);
    return p;
  };

  const renderNextBar = (arcs, acts, actSpanMap) => {
    const isEditing = editingActId !== null || editingStageKey !== null;
    const editingAct = editingActId !== null
      ? acts.find((a) => Number(a.id) === editingActId)
      : editingStageKey !== null
        ? acts.find((a) => Number(a.id) === editingStageKey.actId)
        : null;

    const reviewAct = acts.find((a) => Array.isArray(a.review_fields) && a.review_fields.length > 0);
    const propUnit = unitsList.find((u) => hasPendingSuggestion(u));
    const closedActs = acts.filter((a) => a.status === "closed");
    const redoAct = closedActs.length > 0
      ? closedActs.slice().reverse().find((a) => a.consolidation_state === "redo")
      : null;
    const noneAct = closedActs.length > 0
      ? closedActs.slice().reverse().find((a) => a.consolidation_state === "none" && a.chapter_count > 0)
      : null;

    const activeAct = acts.find((a) => a.status === "active") || null;
    const nextPlannedAct = acts.find((a) => a.status === "planned") || null;
    const checkPlanMissing = (act) => {
      if (!act) return null;
      const missingStages = _puSplitStageLines(act.stage_notes).length === 0;
      const missingCast = !_puHasCast(act);
      if (!missingStages && !missingCast) return null;
      const parts = [];
      if (missingStages) parts.push("các chặng");
      if (missingCast) parts.push("danh sách vai");
      const span = actSpanMap.get(Number(act.id));
      const ch = _puPlanChapter(act, span, overviewData);
      return { act, what: parts.join(" và "), ch };
    };
    const missingPlan = checkPlanMissing(activeAct) || checkPlanMissing(nextPlannedAct);
    const closeSuggestedAct = activeAct && (activeAct.close_suggested || activeAct.length_reminder) ? activeAct : null;
    const closeArc = arcs.find((a) => a.close_suggested) || null;
    const fallbackAct = activeAct || acts[0] || null;

    const runningId = [..._puLastAiRunning, ..._puLastConsRunning].find((id) => unitsList.some((u) => Number(u.id) === id));
    if (!isEditing && runningId !== undefined) {
      const unit = unitsList.find((u) => Number(u.id) === runningId);
      const isArc = unit.level === "arc";
      const key = _puLastAiRunning.has(runningId)
        ? isArc ? "ah_ai_arc_running" : "ah_ai_running"
        : isArc ? "ah_cons_arc_running" : "ah_cons_running";
      const text = _puMsg(key, { n: isArc ? arcNumber(unit) : unit.act_number }).title;
      nextSlot.replaceChildren(_uiRenderNextBar({ screenKey: "arc", state: {}, params: {}, rule: { id: "running", text, calm: true } }));
      return;
    }

    const state = {};
    if (isEditing) {
      state.editing = { n: (editingAct && editingAct.act_number) || "" };
    } else if (reviewAct) {
      const revStages = (reviewAct.stage_items || [])
        .map((s, idx) => (s.needs_review ? { idx: idx + 1, s } : null))
        .filter(Boolean);
      const revParts = revStages.map((x) => `Chặng ${x.idx}`);
      const hasOutline = Boolean(reviewAct.awaiting_outline && reviewAct.awaiting_outline.needs_review);
      if (hasOutline) revParts.push(`dàn ý chương ${reviewAct.awaiting_outline.chapter_number}`);
      const firstLabel = hasOutline
        ? `dàn ý chương ${reviewAct.awaiting_outline.chapter_number}`
        : revStages.length > 0
          ? `chặng ${revStages[0].idx}`
          : "chỗ cần xem";
      state.needs_review = {
        list: _puJoinViList(revParts).replace(/^./, (c) => c.toUpperCase()),
        n: reviewAct.act_number || "",
        field: _puReviewFieldsText(reviewAct.review_fields),
        first: firstLabel,
      };
    } else if (propUnit) {
      const unitLabel = propUnit.level === "arc"
        ? `arc ${arcs.findIndex((a) => Number(a.id) === Number(propUnit.id)) + 1}`
        : `hồi ${propUnit.act_number || ""}`;
      state.proposal = { unit: unitLabel };
    } else if (redoAct) {
      state.cons_redo = { n: redoAct.act_number || "" };
    } else if (noneAct) {
      state.cons_none = { n: noneAct.act_number || "" };
    } else if (missingPlan) {
      state.plan_missing = {
        n: missingPlan.act.act_number || "",
        what: missingPlan.what,
        c: missingPlan.ch,
      };
    } else if (closeSuggestedAct) {
      const reason = closeSuggestedAct.close_suggested
        ? `đã giải ${closeSuggestedAct.major_debt_resolved} trong ${closeSuggestedAct.major_debt_total} mạch ngầm chính`
        : "đã đủ số chương dự kiến";
      state.close_suggested = { n: closeSuggestedAct.act_number || "", reason };
    } else if (closeArc) {
      const arcIdx = arcs.findIndex((a) => Number(a.id) === Number(closeArc.id)) + 1;
      state.arc_close = { n: arcIdx };
    } else if (unitsList.length === 0) {
      state.empty = true;
    } else {
      state.nothing = { n: (fallbackAct && fallbackAct.act_number) || 1 };
    }

    if (typeof _worldMountNextBar === "function") {
      _worldMountNextBar(nextSlot, "arc", state, {}, (chosen) => {
        if (!chosen) return;
        if (chosen.id === "needs_review" && reviewAct) {
          if (reviewAct.awaiting_outline && reviewAct.awaiting_outline.needs_review) {
            navigateTo(`#/chapters/${reviewAct.awaiting_outline.chapter_id}/edit`);
          } else {
            revealAct(Number(reviewAct.id));
            focusOn(`act-${reviewAct.id}-h`);
            renderScreenContents();
            const row = pad.querySelector(`#act-${reviewAct.id}`);
            if (row && typeof row.scrollIntoView === "function") row.scrollIntoView({ block: "start" });
          }
        } else if (chosen.id === "cons_redo" && redoAct) {
          runConsolidate(redoAct, null);
        } else if (chosen.id === "cons_none" && noneAct) {
          runConsolidate(noneAct, null);
        } else if (chosen.id === "plan_missing" && missingPlan) {
          runAiPlan(missingPlan.act, null);
        } else if (chosen.id === "close_suggested" && closeSuggestedAct) {
          closeUnit(closeSuggestedAct);
        } else if (chosen.id === "arc_close" && closeArc) {
          closeUnit(closeArc);
        } else if (chosen.id === "empty") {
          openAddForm("arc", null);
        }
      });
      if (state.proposal) {
        const see = document.createElement("button");
        see.type = "button";
        see.className = "btn btn-primary";
        see.textContent = "Xem đề xuất";
        see.addEventListener("click", () => showProposal(Number(propUnit.id)));
        nextSlot.querySelector(".next").appendChild(see);
      }
      if (state.plan_missing && state.plan_missing.c == null) {
        const line = nextSlot.querySelector(".next-text");
        if (line) line.textContent = _puMsg("ah_plan_missing", state.plan_missing).title;
      }
      if (state.nothing && !activeAct) {
        const line = nextSlot.querySelector(".next-text");
        if (line) line.textContent = _puMsg("ah_next_no_active").title;
      }
    }
  };

  const renderScreenContents = () => {
    const restore = _plotRememberFocus(pad);
    pad.replaceChildren();
    headAddArcBtn.hidden = loader.showError(pad, "arc và hồi");
    if (headAddArcBtn.hidden) {
      headAddActBtn.hidden = true;
      nextSlot.replaceChildren();
      return;
    }

    const charById = new Map(charactersList.map((c) => [Number(c.id), c]));
    const threadById = new Map(threadsList.map((t) => [Number(t.id), t]));
    const debtById = new Map(foreshadowsList.map((f) => [Number(f.id), f]));
    const display = (raw) => cleanPlotDisplayText(raw, { charById, threadById, debtById });
    const displayLines = (raw) => String(raw || "").split("\n").map((line) =>
      /\b[CDTFESG]-\d+\b/.test(line) ? display(line) : line
    ).join("\n");
    const cancelButton = () => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn";
      button.textContent = "Thôi";
      button.addEventListener("click", async () => {
        if (!(await confirmDiscard())) return;
        clearEditStates();
        focusOn(openedFrom);
        renderScreenContents();
      });
      return button;
    };
    const arcsRaw = unitsList.filter((u) => u.level === "arc");
    const actsRaw = unitsList.filter((u) => u.level === "act");
    const openArcs = arcsRaw.filter((a) => a.status !== "closed");
    const arcOrderMap = new Map(arcsRaw.map((a, i) => [Number(a.id), i + 1]));
    const { arcSpanMap, actSpanMap } = _puBuildArcSpanMap(unitsList, overviewData);
    let nextNumber = (overviewData.chapters || []).reduce((n, ch) => Math.max(n, ch.number), 0) + 1;
    for (const span of actSpanMap.values()) {
      span.nextNumber = nextNumber;
      nextNumber += span.plannedNums.length;
    }

    // Ẩn/hiện nút Thêm hồi nếu không có arc chưa đóng
    headAddActBtn.hidden = openArcs.length === 0;

    drawNextBar = () => renderNextBar(arcsRaw, actsRaw, actSpanMap);
    drawNextBar();

    // Khối biểu mẫu thêm arc / thêm hồi tại chỗ
    if (addingMode && addingDraft) {
      const isArc = addingMode === "arc";
      const formCard = document.createElement("section");
      formCard.className = "pu-add-card";
      const h2 = document.createElement("h2");
      h2.className = "pl-title";
      h2.textContent = isArc ? "Thêm arc mới" : "Thêm hồi mới";
      formCard.appendChild(h2);

      const form = document.createElement("form");
      form.className = "fb-edit pl-form";
      form.autocomplete = "off";

      const fields = {};
      if (!isArc && openArcs.length >= 2) {
        fields.parent_id = _puMakeField(
          "pu-add-parent",
          "Thuộc arc",
          "ah_arc",
          addingDraft.parent_id || String(openArcs[0].id),
          {
            type: "select",
            options: openArcs.map((a) => ({
              value: String(a.id),
              label: _uiUnitTitle("arc", arcOrderMap.get(Number(a.id)), a.title),
            })),
          }
        );
        fields.parent_id.ctrl.addEventListener("change", () => {
          addingDraft.parent_id = fields.parent_id.ctrl.value;
        });
      }

      fields.title = _puMakeField("pu-add-title", "Tên", "ah_name", addingDraft.title);
      fields.purpose = _puMakeField("pu-add-purpose", "Mục đích", "ah_aim", addingDraft.purpose, { multiline: true, rows: 2 });
      fields.start_state = _puMakeField("pu-add-start", "Mở đầu ở tình thế", "ah_open", addingDraft.start_state, { multiline: true, rows: 2 });
      fields.end_state = _puMakeField("pu-add-end", "Kết ở tình thế", "ah_end", addingDraft.end_state, { multiline: true, rows: 2 });
      fields.turn = _puMakeField("pu-add-turn", "Điểm ngoặt", "ah_turn", addingDraft.turn, { multiline: true, rows: 2 });
      if (!isArc) {
        fields.planned_chapters = _puMakeField("pu-add-plan", "Số chương dự kiến", "ah_count", addingDraft.planned_chapters, { inputMode: "numeric", placeholder: "Để trống nếu chưa đặt" });
        fields.stage_notes = _puMakeField("pu-add-stages", "Các chặng", "ah_stage", addingDraft.stage_notes, { multiline: true, rows: 3 });
      }

      for (const [k, f] of Object.entries(fields)) {
        if (k === "parent_id") continue;
        f.ctrl.addEventListener("input", () => {
          addingDraft[k] = f.ctrl.value;
          f.errEl.replaceChildren();
          if (f.ctrl.classList.contains("autogrow") && typeof _uiAutoGrowTextarea === "function") {
            _uiAutoGrowTextarea(f.ctrl);
          }
        });
      }
      _puPlaceFields(form, fields, addingMode);

      const foot = document.createElement("div");
      foot.className = "fb-foot";
      const saveBtn = document.createElement("button");
      saveBtn.type = "submit";
      saveBtn.className = "btn btn-primary";
      saveBtn.textContent = "Lưu";
      const cancelBtn = cancelButton();
      foot.appendChild(saveBtn);
      foot.appendChild(cancelBtn);
      form.appendChild(foot);

      const controls = [saveBtn, cancelBtn, ...Object.values(fields).map((field) => field.ctrl)];
      bindSubmit(form, addingDraft, controls, async () => {
        const matches = saveTicket();
        let hasErr = false;
        for (const k of ["title", "purpose", "start_state", "end_state", "turn", "stage_notes"]) {
          if (!fields[k]) continue;
          const val = String(addingDraft[k] || "").trim();
          const max = _PLOT_UNIT_FIELD_MAX[k];
          if (val.length > max) {
            _puShowFieldError(fields[k].errEl, _puMsg("ah_field_too_long", { field: _puFieldLabel(k), max }).title);
            hasErr = true;
          }
        }
        let plannedVal = null;
        if (!isArc && fields.planned_chapters) {
          const rawP = String(addingDraft.planned_chapters || "").trim();
          if (rawP !== "") {
            if (!/^\d+$/.test(rawP) || parseInt(rawP, 10) < 1) {
              _puShowFieldError(fields.planned_chapters.errEl, _puMsg("ah_count_invalid").title);
              hasErr = true;
            } else {
              plannedVal = parseInt(rawP, 10);
            }
          }
        }
        if (hasErr) return;

        const payload = {
          level: isArc ? "arc" : "act",
          title: String(addingDraft.title || "").trim(),
          purpose: String(addingDraft.purpose || "").trim(),
          start_state: String(addingDraft.start_state || "").trim(),
          end_state: String(addingDraft.end_state || "").trim(),
          turn: String(addingDraft.turn || "").trim(),
        };
        if (!isArc) {
          payload.parent_id = Number(addingDraft.parent_id || (openArcs[0] && openArcs[0].id));
          payload.planned_chapters = plannedVal;
          payload.stage_notes = String(addingDraft.stage_notes || "").trim();
        }
        const created = await callApi(`/api/books/${book.id}/plot_units`, {
          method: "POST",
          body: payload,
        });
        finishSave(matches);
        focusOn(created && (isArc ? `arc-more-${created.id}` : `act-${created.id}-h`), openedFrom);
        if (isArc) {
          showToast(_puMsg("ah_arc_added", { n: arcsRaw.length + 1 }).title);
        } else {
          showToast(_puMsg("ah_act_added", { n: (created && created.act_number) || actsRaw.length + 1 }).title);
        }
        await reloadAll();
      });

      formCard.appendChild(form);
      pad.appendChild(formCard);
    }

    // Tóm tắt tới nay nằm sau các arc đang mở
    const summaries = [["Toàn truyện tới nay", currentBook && currentBook.summary_so_far]];
    const activeArc = arcsRaw.find((a) => a.status === "active");
    if (activeArc) summaries.push([`Arc ${arcOrderMap.get(Number(activeArc.id))} tới nay`, activeArc.summary_so_far]);
    const summaryBody = document.createElement("div");
    for (const [title, text] of summaries) {
      if (!_puNfcTrim(text)) continue;
      summaryBody.appendChild(_plotHeading(title, "ah_sofar"));
      const p = document.createElement("p");
      p.className = "prose";
      p.textContent = _puNfcTrim(text);
      summaryBody.appendChild(p);
    }

    if (unitsList.length === 0 && !addingMode) {
      const m = _puMsg("ah_empty");
      pad.appendChild(
        _uiRenderEmpty({
          picture: "mountain",
          title: m.title,
          body: m.body,
          buttonLabel: m.button,
          onButton: () => openAddForm("arc", null),
        })
      );
      return;
    }

    const buildActRow = (act, parentArc) => {
      const actId = Number(act.id);
      const actNum = act.act_number || "";
      const castHash = "#/world/characters/" + (actNum ? "cast/" + actNum : "acts");
      const span = actSpanMap.get(actId) || { lo: null, hi: null, label: "", writtenNums: [] };
      const isClosed = act.status === "closed";
      const isActive = act.status === "active";
      const isPlanned = act.status === "planned";
      const reviewFields = Array.isArray(act.review_fields) ? act.review_fields : [];
      const stageItems = editingStageKey?.actId === actId ? editingStageKey.items : act.stage_items || [];
      const reviewStageCount = stageItems.filter((s) => s.needs_review).length;
      const reviewOutlineFlag = Boolean(act.awaiting_outline && act.awaiting_outline.needs_review);
      const totalReviewCount = reviewStageCount + (reviewOutlineFlag ? 1 : 0);
      const missingStages = stageItems.length === 0;
      const missingCast = !_puHasCast(act);
      const needsPlan = !isClosed && (missingStages || missingCast);

      const isOpen =
        _puExpandedActIds.has(actId) ||
        editingActId === actId ||
        (editingStageKey && editingStageKey.actId === actId);

      const notes = [];
      if (span.label) notes.push(span.label);
      if (isClosed) notes.push("đã đóng");
      else if (isActive) notes.push(`${span.writtenNums.length} chương đã viết`);
      else {
        if (missingStages) notes.push("chưa có chặng");
        if (missingCast) notes.push("chưa có danh sách vai");
        if (_puNfcTrim(act.purpose)) notes.push(displayLines(act.purpose));
      }

      const tags = [];
      if (totalReviewCount > 0) tags.push(_plotTag(`${totalReviewCount} chỗ cần xem lại`, true));
      if (isClosed) {
        tags.push(_plotTag(..._puMergeState(act)));
      } else {
        if (needsPlan) tags.push(_plotTag("Cần lập", true));
        const status = _plotTag(_puGetStatusLabel(act.status));
        if (isActive) status.classList.add("accent");
        tags.push(status);
      }

      const body = document.createElement("div");

      const openActMenu = (btn) => {
        const hasOtherActiveAct = actsRaw.some((a) => a.status === "active" && Number(a.id) !== actId);
        const items = [];
        if (isActive) {
          items.push({
            label: "Gộp hồi",
            icon: "i-refresh",
            disabledReason: _puMsg("ah_cons_need_closed").title,
          });
          items.push({
            label: "Đổi số chương…",
            icon: "i-pen",
            onSelect: () => _puOpenCountDialog({ act, parentArc, spanInfo: span, triggerBtn: btn, onSaved: (unit) => countSaved(unit, btn.id) }),
          });
          items.push({
            label: "Xóa hồi",
            icon: "i-trash",
            danger: true,
            disabledReason:
              act.chapter_count > 0
                ? _puMsg("ah_delete_locked").title
                : _puMsg("ah_delete_need_planned").title,
          });
        } else if (isClosed) {
          let reopenReason = "";
          if (hasOtherActiveAct) reopenReason = _puMsg("ah_reopen_blocked").title;
          else if (parentArc && parentArc.status !== "active") reopenReason = _puMsg("ah_reopen_arc_not_active").title;
          items.push({
            label: `Mở lại hồi ${actNum}`,
            icon: "i-refresh",
            disabledReason: reopenReason,
            onSelect: _plotAction(`unit-${actId}`, async () => {
              keepUnit(await callApi(`/api/plot_units/${actId}/reopen`, { method: "POST" }));
              showToast(_puMsg("ah_reopened", { n: actNum }).title);
              focusOn(btn.id);
              await reloadAll();
            }),
          });
          items.push({
            label: "Xóa hồi",
            icon: "i-trash",
            danger: true,
            disabledReason:
              act.chapter_count > 0
                ? _puMsg("ah_delete_locked").title
                : _puMsg("ah_delete_need_planned").title,
          });
        } else {
          let openReason = "";
          if (hasOtherActiveAct) openReason = _puMsg("ah_open_blocked").title;
          else if (parentArc && parentArc.status === "closed") openReason = _puMsg("ah_open_arc_closed").title;
          items.push({
            label: "Mở viết hồi này",
            icon: "i-pen",
            disabledReason: openReason,
            onSelect: _plotAction(`unit-${actId}`, async () => {
              keepUnit(await callApi(`/api/plot_units/${actId}/open`, { method: "POST" }));
              showToast(_puMsg("ah_opened", { n: actNum }).title);
              focusOn(btn.id);
              await reloadAll();
            }),
          });
          items.push({
            label: "Đổi số chương…",
            icon: "i-pen",
            onSelect: () => _puOpenCountDialog({ act, parentArc, spanInfo: span, triggerBtn: btn, onSaved: (unit) => countSaved(unit, btn.id) }),
          });
          items.push({
            label: "Xóa hồi…",
            icon: "i-trash",
            danger: true,
            disabledReason: act.chapter_count > 0 ? _puMsg("ah_delete_locked").title : "",
            onSelect: () => {
              _puOpenDeleteDialog(act, btn, async () => {
                await callApi(`/api/plot_units/${actId}/purge`, { method: "POST" });
                showToast(_puMsg("ah_deleted").title);
                focusOn(parentArc && `arc-more-${parentArc.id}`, "pu-add-arc");
                await reloadAll();
              });
            },
          });
        }
        _uiOpenMenu(btn, items);
      };

      const renderActBody = () => {
        body.replaceChildren();

        if (isClosed) {
          body.appendChild(_plotHeading("Tóm tắt hồi", "ah_sum"));

          if (_puNfcTrim(act.summary)) {
            body.appendChild(_plotClampedText(_puNfcTrim(act.summary)));
          } else {
            const emptyP = document.createElement("p");
            emptyP.className = "small muted";
            emptyP.textContent = "Chưa có tóm tắt hồi.";
            body.appendChild(emptyP);
          }

          const mergeNote = _puMergeNote(act);
          if (mergeNote) {
            body.appendChild(mergeNote);
          } else if (act.consolidation_state === "redo" && !_puConsFailed.has(actId)) {
            const rm = _puMsg("ah_cons_redo");
            const rBox = _uiRenderMessage({ kind: "warn", title: rm.title, body: rm.body });
            rBox.classList.add("pu-msg-gap");
            body.appendChild(rBox);
          }

          const actsRow = document.createElement("div");
          actsRow.className = "acts";
          const consBtn = document.createElement("button");
          consBtn.type = "button";
          consBtn.id = `act-cons-${actId}`;
          consBtn.className = `btn btn-sm${act.consolidation_state === "redo" ? " btn-primary" : ""}`;
          consBtn.appendChild(_puIcon("i-refresh", "ic ic-sm"));
          const consLabel = _puConsFailed.has(actId)
            ? _puMsg("ah_cons_failed").button
            : act.consolidation_state === "redo" || act.consolidation_state === "done"
              ? `Gộp lại hồi ${actNum}`
              : `Gộp hồi ${actNum}`;
          if (act.chapter_count === 0) {
            const lockWrap = document.createElement("span");
            lockWrap.className = "locked";
            const why = document.createElement("span");
            why.className = "locked-why";
            const reason = _puMsg("ah_cons_need_closed").title;
            consBtn.appendChild(document.createTextNode(consLabel));
            _uiBindLockedButton(consBtn, why, reason);
            lockWrap.appendChild(consBtn);
            lockWrap.appendChild(why);
            actsRow.appendChild(lockWrap);
          } else {
            markRunning(consBtn, "consUnit", actId, consLabel);
            consBtn.addEventListener("click", () => runConsolidate(act, consBtn));
            actsRow.appendChild(consBtn);
          }
          const mBtn = _puMoreBtn("ah-menu", `Việc khác với hồi ${actNum}`, `act-more-${actId}`);
          mBtn.addEventListener("click", () => openActMenu(mBtn));
          actsRow.appendChild(mBtn);
          const meta = document.createElement("span");
          meta.className = "small";
          meta.textContent = `${_puMergeState(act)[0]} · ${act.chapter_count} chương`;
          actsRow.appendChild(meta);
          body.appendChild(actsRow);

          // Kế hoạch và các chặng xem trong một dòng gập
          const planView = document.createElement("div");
          planView.appendChild(
            _puBuildKv([
              _puMakeKvRow("Mục đích", displayLines(act.purpose), "ah_aim"),
              _puMakeKvRow("Mở đầu ở tình thế", displayLines(act.start_state), "ah_open"),
              _puMakeKvRow("Kết ở tình thế", displayLines(act.end_state), "ah_end"),
              _puMakeKvRow("Điểm ngoặt", displayLines(act.turn), "ah_turn"),
            ])
          );
          if (stageItems.length > 0) {
            const ol = document.createElement("ol");
            ol.className = "stages";
            for (const s of stageItems) {
              const li = document.createElement("li");
              li.textContent = display(s.title);
              ol.appendChild(li);
            }
            planView.appendChild(ol);
          }
          body.appendChild(
            _plotRow({
              id: `act-plan-${actId}`,
              title: "Kế hoạch và các chặng",
              note: `${stageItems.length} chặng`,
              body: planView,
              ...foldState(`plan-${actId}`),
            })
          );
          return;
        }

        // Hồi chưa đóng — đang sửa kế hoạch tại chỗ
        if (editingActId === actId && editingActDraft) {
          const editBox = document.createElement("form");
          editBox.className = "fb-edit pl-form pu-edit-box";
          editBox.autocomplete = "off";

          const fields = {};
          fields.title = _puMakeField(`ah-name-${actId}`, "Tên", "ah_name", editingActDraft.title);
          fields.purpose = _puMakeField(`ah-aim-${actId}`, "Mục đích", "ah_aim", editingActDraft.purpose, { multiline: true, rows: 2 });
          fields.start_state = _puMakeField(`ah-open-${actId}`, "Mở đầu ở tình thế", "ah_open", editingActDraft.start_state, { multiline: true, rows: 2 });
          fields.end_state = _puMakeField(`ah-end-${actId}`, "Kết ở tình thế", "ah_end", editingActDraft.end_state, { multiline: true, rows: 2 });
          fields.turn = _puMakeField(`ah-turn-${actId}`, "Điểm ngoặt", "ah_turn", editingActDraft.turn, { multiline: true, rows: 2 });
          fields.stage_notes = _puMakeField(`ah-stage-${actId}`, "Các chặng", "ah_stage", editingActDraft.stage_notes, { multiline: true, rows: 4 });

          for (const [k, f] of Object.entries(fields)) {
            f.ctrl.addEventListener("input", () => {
              editingActDraft[k] = f.ctrl.value;
              f.errEl.replaceChildren();
              if (f.ctrl.classList.contains("autogrow") && typeof _uiAutoGrowTextarea === "function") {
                _uiAutoGrowTextarea(f.ctrl);
              }
            });
          }
          _puPlaceFields(editBox, fields, "act");

          const foot = document.createElement("div");
          foot.className = "fb-foot";
          const saveBtn = document.createElement("button");
          saveBtn.type = "submit";
          saveBtn.className = "btn btn-primary";
          saveBtn.dataset.act = "ah-save";
          saveBtn.textContent = "Lưu";
          const cancelBtn = cancelButton();
          foot.appendChild(saveBtn);
          foot.appendChild(cancelBtn);
          editBox.appendChild(foot);

          bindSubmit(editBox, editingActDraft, [saveBtn, cancelBtn], async () => {
            const matches = saveTicket();
            let hasErr = false;
            for (const [k, f] of Object.entries(fields)) {
              const val = _puNfcTrim(editingActDraft[k]);
              const max = _PLOT_UNIT_FIELD_MAX[k];
              if (val.length > max) {
                _puShowFieldError(f.errEl, _puMsg("ah_field_too_long", { field: _puFieldLabel(k), max }).title);
                hasErr = true;
              }
            }
            if (hasErr) return;

            // Dự đoán và lưu cùng một bản. Ô chưa sửa giữ nguyên mã trong dữ liệu.
            const bodyPayload = {};
            for (const [key, value] of Object.entries(editingActDraft)) {
              bodyPayload[key] = value === editingActOrig[key] ? act[key] || "" : _puNfcTrim(value);
            }
            const impact = _puPredictImpact(act, bodyPayload, span);
            for (const stage of impact.impactedStages) stage.title = display(stage.title);
            const totalMarks = impact.impactedStages.length + (impact.impactedOutline ? 1 : 0);
            if (impact.changedPlanFields.length > 0 && totalMarks > 0) {
              const ok = await _puOpenSaveImpactDialog(act, impact, saveBtn);
              if (!ok || !matches(editingActDraft)) return;
            }

            const updated = await callApi(`/api/plot_units/${actId}`, {
              method: "PUT",
              body: bodyPayload,
            });
            const realMarks =
              ((updated && updated.stage_items) || []).filter((s) => s.needs_review).length +
              (updated && updated.awaiting_outline && updated.awaiting_outline.needs_review ? 1 : 0);
            finishSave(matches);
            focusOn(openedFrom);
            _puExpandedActIds.add(actId);
            if (realMarks > 0 && impact.changedPlanFields.length > 0) {
              showToast(_puMsg("ah_saved", { n: actNum, k: realMarks }).title);
            } else {
              showToast(_puMsg("ah_saved_plain", { n: actNum }).title);
            }
            await reloadAll();
          });

          body.appendChild(editBox);
          return;
        }

        // Hồi chưa đóng — chế độ xem
        if (totalReviewCount > 0 && typeof _uiRenderMessage === "function") {
          const sm = _puMsg("ah_saved", { n: actNum, k: totalReviewCount });
          const box = _uiRenderMessage({ kind: "warn", title: sm.title, body: sm.body });
          box.classList.add("pu-msg-gap-b");
          body.appendChild(box);
        }

        if (needsPlan && typeof _uiRenderMessage === "function") {
          const miss = [];
          if (missingStages) miss.push("các chặng");
          if (missingCast) miss.push("danh sách vai");
          const c = _puPlanChapter(act, span, overviewData);
          const pm = _puMsg("ah_plan_missing", { n: actNum, what: miss.join(" và "), c });
          const box = _uiRenderMessage({ kind: "warn", title: pm.title, body: c == null ? "" : pm.body });
          box.classList.add("pu-msg-gap-b");
          body.appendChild(box);
        }

        const progress = [];
        if (act.close_suggested || act.length_reminder) {
          const m = act.close_suggested
            ? _puMsg("ah_close_hint", { a: act.major_debt_resolved, b: act.major_debt_total })
            : _puMsg("ah_length_hint", { k: act.chapter_count });
          const box = _uiRenderMessage({
            kind: "warn",
            title: m.title,
            body: m.body,
            buttonLabel: m.button,
            onButton: () => closeUnit(act),
          });
          box.classList.add("pu-msg-gap-b");
          progress.push(box);
        } else {
          const m = _puMsg("ah_progress", {
            k: act.chapter_count,
            p: act.planned_chapters ?? 15,
            a: act.major_debt_resolved || 0,
            b: act.major_debt_total || 0,
          });
          const line = document.createElement("p");
          line.className = "pl-note";
          line.textContent = `${m.title} ${m.body}`;
          progress.push(line);
        }
        for (const node of progress) body.appendChild(node);

        const cols = document.createElement("div");
        cols.className = "pl-cols";
        const plan = document.createElement("div");
        const beats = document.createElement("div");
        cols.appendChild(plan);
        cols.appendChild(beats);
        body.appendChild(cols);

        const countDd = document.createElement("span");
        const countLabel =
          act.planned_chapters !== null && act.planned_chapters !== undefined
            ? `${act.planned_chapters} chương${span.label ? ` (${span.label})` : ""}`
            : span.label
              ? `${span.label} (chưa đặt số dự kiến)`
              : "Chưa đặt";
        countDd.appendChild(document.createTextNode(`${countLabel} `));
        const countBtn = document.createElement("button");
        countBtn.type = "button";
        countBtn.className = "link";
        countBtn.id = `act-count-${actId}`;
        countBtn.dataset.act = "ah-count";
        countBtn.textContent = "Đổi số chương…";
        countBtn.addEventListener("click", () =>
          _puOpenCountDialog({ act, parentArc, spanInfo: span, triggerBtn: countBtn, onSaved: (unit) => countSaved(unit, countBtn.id) })
        );
        countDd.appendChild(countBtn);

        plan.appendChild(
          _puBuildKv([
            _puMakeKvRow("Mục đích", displayLines(act.purpose), "ah_aim"),
            _puMakeKvRow("Mở đầu ở tình thế", displayLines(act.start_state), "ah_open"),
            _puMakeKvRow("Kết ở tình thế", displayLines(act.end_state), "ah_end"),
            _puMakeKvRow("Điểm ngoặt", displayLines(act.turn), "ah_turn"),
            _puMakeKvRow("Số chương dự kiến", countDd, "ah_count"),
          ])
        );

        const editPlanBtn = document.createElement("button");
        editPlanBtn.type = "button";
        editPlanBtn.className = "btn";
        editPlanBtn.id = `act-edit-${actId}`;
        editPlanBtn.dataset.act = "ah-edit";
        editPlanBtn.textContent = "Sửa kế hoạch hồi";
        editPlanBtn.addEventListener("click", async () => {
          if (!(await confirmDiscard())) return;
          clearEditStates();
          openedFrom = editPlanBtn.id;
          focusOn(`ah-name-${actId}`);
          editingActId = actId;
          editingActOrig = {
            title: displayLines(act.title),
            purpose: displayLines(act.purpose),
            start_state: displayLines(act.start_state),
            end_state: displayLines(act.end_state),
            turn: displayLines(act.turn),
            stage_notes: displayLines(act.stage_notes),
          };
          editingActDraft = Object.assign({}, editingActOrig);
          _puExpandedActIds.add(actId);
          renderScreenContents();
        });

        // Các chặng
        beats.appendChild(_plotHeading("Các chặng", "ah_stage"));

        if (stageItems.length === 0) {
          const emptyS = document.createElement("p");
          emptyS.className = "small muted";
          emptyS.textContent = _puMsg("ah_stages_none").title;
          beats.appendChild(emptyS);
        } else {
          const ol = document.createElement("ol");
          ol.className = "stages";
          let shownNoCount = false;

          for (let si = 0; si < stageItems.length; si += 1) {
            const st = stageItems[si];
            const li = document.createElement("li");
            if (st.needs_review) li.className = "review";

            const isEditingThis =
              editingStageKey &&
              editingStageKey.actId === actId &&
              editingStageKey.index === si;

            if (isEditingThis) {
              const editWrap = document.createElement("div");
              editWrap.className = "pu-stage-edit";
              const stF = _puMakeField(`ah-st-e-${actId}-${si}`, `Sửa chặng ${si + 1}`, "ah_stage", editingStageDraft);
              stF.ctrl.addEventListener("input", () => {
                editingStageDraft = stF.ctrl.value;
                stF.errEl.replaceChildren();
              });
              editWrap.appendChild(stF.wrap);
              const sActs = document.createElement("div");
              sActs.className = "acts";
              const sSave = document.createElement("button");
              sSave.type = "button";
              sSave.className = "btn btn-sm btn-primary";
              sSave.textContent = "Lưu";
              sSave.addEventListener("click", _plotAction(`unit-${actId}`, async () => {
                if (sSave.disabled) return;
                const matches = saveTicket();
                const original = editingStageKey.notes;
                const lines = _puSplitStageLines(original);
                if (editingStageDraft !== editingStageOrig) lines[si] = _puNfcTrim(editingStageDraft);
                const nextNotes = lines.filter(Boolean).join("\n");
                if (nextNotes.length > _PLOT_UNIT_FIELD_MAX.stage_notes) {
                  _puShowFieldError(
                    stF.errEl,
                    _puMsg("ah_field_too_long", { field: "Các chặng", max: _PLOT_UNIT_FIELD_MAX.stage_notes }).title
                  );
                  return;
                }
                const giveBack = _plotHoldFocus();
                sSave.disabled = true;
                try {
                  const latest = await callApi(`/api/books/${book.id}/plot_units`);
                  const current = latest.find((u) => Number(u.id) === actId);
                  if (!current || current.status === "closed" || current.stage_notes !== original) {
                    _puShowFieldError(stF.errEl, _puMsg("er_stale_page").title);
                    sSave.disabled = false;
                    giveBack();
                    return;
                  }
                  await callApi(`/api/plot_units/${actId}`, {
                    method: "PUT",
                    body: { stage_notes: nextNotes },
                  });
                  finishSave(matches);
                  focusOn(openedFrom, `act-${actId}-h`);
                  showToast(_puMsg("ah_stages_saved", { n: actNum }).title);
                  await reloadAll();
                } catch (_e) {
                  sSave.disabled = false;
                  giveBack();
                }
              }));
              const sCancel = cancelButton();
              sCancel.classList.add("btn-sm");
              sActs.appendChild(sSave);
              sActs.appendChild(sCancel);
              editWrap.appendChild(sActs);
              li.appendChild(editWrap);
              ol.appendChild(li);
              continue;
            }

            const left = document.createElement("span");
            left.appendChild(document.createTextNode(display(st.title)));

            if (st.from_chapter_number !== null && st.to_chapter_number !== null) {
              const spanTxt =
                st.from_chapter_number === st.to_chapter_number
                  ? _puMsg("ah_stage_span_one", { from: st.from_chapter_number }).title
                  : _puMsg("ah_stage_span", { from: st.from_chapter_number, to: st.to_chapter_number }).title;
              const stKey =
                st.state === "done"
                  ? "ah_stage_done"
                  : st.state === "waiting"
                    ? "ah_stage_waiting"
                    : st.state === "current"
                      ? "ah_stage_current"
                      : "ah_stage_upcoming";
              const sm = document.createElement("small");
              sm.textContent = `${spanTxt} · ${_puMsg(stKey).title}`;
              left.appendChild(sm);
            } else if (st.state === "unknown" && !shownNoCount) {
              shownNoCount = true;
              const sm = document.createElement("small");
              const nc = _puMsg("ah_stage_no_count");
              sm.textContent = `${nc.title} ${nc.body}`;
              left.appendChild(sm);
            }

            if (st.needs_review) {
              const rvSm = document.createElement("small");
              const badge = document.createElement("span");
              badge.className = "lvl observe";
              badge.textContent = _puMsg("ah_review_label").title;
              rvSm.appendChild(badge);
              rvSm.appendChild(
                document.createTextNode(
                  ` ${_puMsg("ah_review_label", { field: _puReviewFieldsText(reviewFields) }).body}`
                )
              );
              left.appendChild(rvSm);
            }
            li.appendChild(left);

            const right = document.createElement("span");
            right.className = "ev-r";
            if (st.needs_review) {
              const keepBtn = document.createElement("button");
              keepBtn.type = "button";
              keepBtn.className = "btn btn-sm";
              keepBtn.dataset.act = "ah-keep";
              keepBtn.textContent = "Giữ như cũ";
              keepBtn.addEventListener("click", _plotAction(`unit-${actId}`, async () => {
                const giveBack = _plotHoldFocus();
                keepBtn.disabled = true;
                try {
                  await callApi(`/api/plot_units/${actId}/plan_review/keep`, {
                    method: "POST",
                    body: { kind: "stage", line: st.line },
                  });
                  showToast(_puMsg("ah_review_kept", { k: si + 1 }).title);
                  focusOn(`act-${actId}-h`);
                  await reloadAll();
                } catch (_e) {
                  keepBtn.disabled = false;
                  giveBack();
                }
              }));
              const fixBtn = document.createElement("button");
              fixBtn.type = "button";
              fixBtn.className = "btn btn-sm";
              fixBtn.id = `act-stage-${actId}-${si}`;
              fixBtn.textContent = "Sửa chặng";
              fixBtn.addEventListener("click", async () => {
                if (!(await confirmDiscard())) return;
                clearEditStates();
                openedFrom = fixBtn.id;
                focusOn(`ah-st-e-${actId}-${si}`);
                editingStageKey = { actId, index: si, notes: act.stage_notes, items: stageItems };
                editingStageOrig = display(st.line);
                editingStageDraft = editingStageOrig;
                renderScreenContents();
              });
              right.appendChild(keepBtn);
              right.appendChild(fixBtn);
            }
            li.appendChild(right);
            ol.appendChild(li);
          }
          beats.appendChild(ol);
        }

        // Dàn ý chờ duyệt bị đánh dấu
        if (reviewOutlineFlag && act.awaiting_outline) {
          const ao = act.awaiting_outline;
          const aoBox = document.createElement("div");
          aoBox.className = "pu-outline-review";
          const aoLeft = document.createElement("span");
          const rvBadge = document.createElement("span");
          rvBadge.className = "lvl observe";
          rvBadge.textContent = _puMsg("ah_review_label").title;
          aoLeft.appendChild(rvBadge);
          aoLeft.appendChild(
            document.createTextNode(` Dàn ý chương ${ao.chapter_number} (đang chờ bạn duyệt)`)
          );
          const aoRight = document.createElement("span");
          aoRight.className = "ev-r";
          const keepAoBtn = document.createElement("button");
          keepAoBtn.type = "button";
          keepAoBtn.className = "btn btn-sm";
          keepAoBtn.textContent = "Giữ như cũ";
          keepAoBtn.addEventListener("click", _plotAction(`unit-${actId}`, async () => {
            const giveBack = _plotHoldFocus();
            keepAoBtn.disabled = true;
            try {
              await callApi(`/api/plot_units/${actId}/plan_review/keep`, {
                method: "POST",
                body: { kind: "outline" },
              });
              showToast(_puMsg("ah_review_outline_kept", { c: ao.chapter_number }).title);
              focusOn(`act-${actId}-h`);
              await reloadAll();
            } catch (_e) {
              keepAoBtn.disabled = false;
              giveBack();
            }
          }));
          const openAoBtn = document.createElement("button");
          openAoBtn.type = "button";
          openAoBtn.className = "btn btn-sm";
          openAoBtn.textContent = `Mở chương ${ao.chapter_number}`;
          openAoBtn.addEventListener("click", () => {
            navigateTo(`#/chapters/${ao.chapter_id}/edit`);
          });
          aoRight.appendChild(keepAoBtn);
          aoRight.appendChild(openAoBtn);
          aoBox.appendChild(aoLeft);
          aoBox.appendChild(aoRight);
          beats.appendChild(aoBox);
        }

        // Vai trong hồi
        plan.appendChild(_plotHeading("Vai trong hồi", "ah_cast"));
        const castP = document.createElement("p");
        castP.className = "cast-line";
        if (_puHasCast(act)) {
          for (const [label, ids] of [
            ["Trọng tâm", act.cast_json.focus],
            ["Có thể xuất hiện", act.cast_json.may_appear],
            ["Vắng mặt cả hồi", act.cast_json.absent],
          ]) {
            const names = (ids || []).map((cid) => charById.get(Number(cid))?.name).filter(Boolean);
            if (names.length === 0) continue;
            const b = document.createElement("b");
            b.textContent = `${label}: `;
            castP.appendChild(b);
            castP.appendChild(document.createTextNode(`${names.join(", ")}. `));
          }
        } else {
          castP.appendChild(document.createTextNode("Chưa lập danh sách vai. "));
        }
        const castLink = document.createElement("button");
        castLink.type = "button";
        castLink.className = "link";
        castLink.textContent = "Sửa ở Vai trong hồi";
        castLink.addEventListener("click", () => navigateTo(castHash));
        castP.appendChild(castLink);
        plan.appendChild(castP);

        // Mạch ngầm chính của hồi
        const actDebts = foreshadowsList.filter(
          (f) => f.weight === "major" && Number(f.planned_plot_unit_id) === actId
        );
        if (actDebts.length > 0) {
          plan.appendChild(_plotHeading("Mạch ngầm chính của hồi", "ah_major"));
          const list = document.createElement("ul");
          list.className = "pl-list";
          for (const d of actDebts) {
            const li = document.createElement("li");
            const link = document.createElement("button");
            link.type = "button";
            link.className = "link";
            link.textContent = d.label || d.content;
            link.addEventListener("click", () => {
              _plotPendingExpandForeshadowId = Number(d.id);
              navigateTo("#/world/foreshadows");
            });
            li.appendChild(link);
            const state = document.createElement("small");
            const isLong = Number(d.long_running) === 1;
            state.textContent = ` ${d.status === "resolved" ? "đã giải" : d.status === "dropped" ? "đã bỏ" : "đang mở"}${isLong ? ", chạy qua nhiều hồi nên không tính cho hồi này" : ""}`;
            li.appendChild(state);
            list.appendChild(li);
          }
          plan.appendChild(list);
        }

        if (hasPendingSuggestion(act)) {
          body.appendChild(buildProposalLink(act, _puMsg("ah_prop_act", { n: actNum }).title));
        }

        // Hàng nút hành động
        const actsBar = document.createElement("div");
        actsBar.className = "acts";
        actsBar.appendChild(editPlanBtn);

        const aiBtn = document.createElement("button");
        aiBtn.type = "button";
        aiBtn.className = "btn";
        aiBtn.id = `act-ai-${actId}`;
        aiBtn.dataset.act = "ah-ai";
        markRunning(aiBtn, "aiUnit", actId, "AI chia chặng");
        aiBtn.addEventListener("click", () => runAiPlan(act, aiBtn));
        actsBar.appendChild(aiBtn);

        if (isActive) {
          const closeBtn = document.createElement("button");
          closeBtn.type = "button";
          closeBtn.className = "btn";
          closeBtn.id = `act-close-${actId}`;
          closeBtn.dataset.act = "ah-close";
          closeBtn.textContent = "Đóng hồi…";
          closeBtn.addEventListener("click", () => closeUnit(act, closeBtn));
          actsBar.appendChild(closeBtn);
        }

        if (missingCast || isPlanned) {
          const castBtn = document.createElement("button");
          castBtn.type = "button";
          castBtn.className = "btn";
          castBtn.textContent = "Lập danh sách vai";
          castBtn.addEventListener("click", () => navigateTo(castHash));
          actsBar.appendChild(castBtn);
        }

        const mBtn = _puMoreBtn("ah-menu", `Việc khác với hồi ${actNum}`, `act-more-${actId}`);
        mBtn.addEventListener("click", () => openActMenu(mBtn));
        actsBar.appendChild(mBtn);
        body.appendChild(actsBar);
      };

      renderActBody();
      const row = _plotRow({
        id: `act-${actId}`,
        title: displayLines(_uiUnitTitle("act", act.act_number, act.title)),
        note: notes.join(" · "),
        tags,
        body,
        open: isOpen,
        onToggle: (open) => (open ? _puExpandedActIds.add(actId) : _puExpandedActIds.delete(actId)),
      });
      if (isActive) row.classList.add("pl-now");
      return row;
    };

    const buildActList = (acts, arc) => {
      const list = document.createElement("div");
      list.className = "srows";
      for (const act of acts) list.appendChild(buildActRow(act, arc));
      return list;
    };

    const buildArcCard = ({ arc, acts: children }) => {
      const arcId = Number(arc.id);
      const arcOrder = arcOrderMap.get(arcId) || 1;
      const isClosed = arc.status === "closed";
      const isActive = arc.status === "active";

      const card = document.createElement("section");
      card.className = "arc";
      card.setAttribute("aria-labelledby", `arc-${arcId}`);

      const arcH = document.createElement("div");
      arcH.className = "arc-h";
      const h2 = document.createElement("h2");
      h2.className = "pl-title";
      h2.id = `arc-${arcId}`;
      h2.textContent = _uiUnitTitle("arc", arcOrder, arc.title);
      arcH.appendChild(h2);
      arcH.appendChild(_puInfoBtn("ah_arc", "Arc"));

      const mBtn = _puMoreBtn("arc-menu", `Việc với arc ${arcOrder}`, `arc-more-${arcId}`);
      mBtn.addEventListener("click", () => {
        const hasOtherActiveArc = arcsRaw.some((a) => a.status === "active" && Number(a.id) !== arcId);
        const openChildren = children.filter((c) => c.status !== "closed");
        const unmergedChildren = children.filter((c) => c.chapter_count > 0 && c.consolidation_state !== "done");
        const canDeleteArc =
          arc.status === "planned" &&
          children.every((c) => c.status === "planned" && c.chapter_count === 0);

        const items = [
          {
            label: "AI chia hồi",
            hint: _puMsg("ah_ai_arc_note").title,
            disabledReason: isClosed ? _puMsg("ah_plan_closed").title :
              _puLastAiRunning.has(arcId) ? _puMsg("ah_ai_arc_running", { n: arcOrder }).title : "",
            onSelect: () => runAiPlan(arc, mBtn),
          },
          {
            label: "Sửa arc",
            icon: "i-pen",
            onSelect: async () => {
              if (!(await confirmDiscard())) return;
              clearEditStates();
              openedFrom = mBtn.id;
              focusOn(`arc-t-${arcId}`);
              editingArcId = arcId;
              editingArcOrig = {
                title: arc.title || "",
                purpose: arc.purpose || "",
                start_state: arc.start_state || "",
                end_state: arc.end_state || "",
                turn: arc.turn || "",
              };
              editingArcDraft = Object.assign({}, editingArcOrig);
              renderScreenContents();
            },
          },
          {
            label: "Thêm hồi",
            icon: "i-plus",
            disabledReason: isClosed ? _puMsg("ah_add_arc_closed").title : "",
            onSelect: () => openAddForm("act", arcId, mBtn.id),
          },
        ];

        if (arc.status === "planned") {
          items.push({
            label: "Mở viết arc này",
            icon: "i-pen",
            disabledReason: hasOtherActiveArc ? _puMsg("ah_open_arc_blocked").title : "",
            onSelect: _plotAction(`unit-${arcId}`, async () => {
              keepUnit(await callApi(`/api/plot_units/${arcId}/open`, { method: "POST" }));
              showToast(_puMsg("ah_arc_opened", { n: arcOrder }).title);
              focusOn(mBtn.id);
              await reloadAll();
            }),
          });
        } else if (isActive) {
          items.push({
            label: "Đóng arc",
            icon: "i-check",
            disabledReason:
              openChildren.length > 0 ? _puMsg("ah_close_arc_locked").title : "",
            onSelect: () => closeUnit(arc, mBtn),
          });
        } else if (isClosed) {
          items.push({
            label: `Mở lại arc ${arcOrder}`,
            icon: "i-refresh",
            disabledReason: hasOtherActiveArc ? _puMsg("ah_reopen_arc_other").title : "",
            onSelect: _plotAction(`unit-${arcId}`, async () => {
              keepUnit(await callApi(`/api/plot_units/${arcId}/reopen`, { method: "POST" }));
              showToast(_puMsg("ah_arc_reopened", { n: arcOrder }).title);
              focusOn(mBtn.id);
              await reloadAll();
            }),
          });
        }

        items.push({
          label: ["done", "redo"].includes(arc.consolidation_state) ? _puMsg("ah_arc_merge_again").title : "Gộp arc",
          icon: "i-refresh",
          disabledReason: !isClosed
            ? _puMsg("ah_cons_arc_need_closed").title
            : unmergedChildren.length > 0
              ? _puMsg("ah_cons_acts_first").title
                : _puLastConsRunning.has(arcId) ? _puMsg("ah_cons_arc_running", { n: arcOrder }).title : "",
          onSelect: () => runConsolidate(arc, mBtn),
        });

        items.push({
          label: "Xóa arc",
          icon: "i-trash",
          danger: true,
          disabledReason: canDeleteArc ? "" : _puMsg("ah_delete_arc_locked").title,
          onSelect: () =>
            _puOpenDeleteDialog(arc, mBtn, async () => {
              await callApi(`/api/plot_units/${arcId}/purge`, { method: "POST" });
              showToast(_puMsg("ah_arc_deleted").title);
              focusOn("pu-add-arc");
              await reloadAll();
            }),
        });

        _uiOpenMenu(mBtn, items);
      });
      arcH.appendChild(mBtn);
      card.appendChild(arcH);

      const about = document.createElement("p");
      about.className = "pl-note";
      about.textContent = [_puGetStatusLabel(arc.status), arcSpanMap.get(arcId)].filter(Boolean).join(" · ");
      card.appendChild(about);
      // Mục đích dài thì gập bớt, để hồi đang viết không bị đẩy xuống xa.
      if (_puNfcTrim(arc.purpose)) card.appendChild(_plotClampedText(displayLines(_puNfcTrim(arc.purpose))));

      if (editingArcId === arcId && editingArcDraft) {
        const fBox = document.createElement("form");
        fBox.className = "fb-edit pl-form";
        fBox.autocomplete = "off";
        const fields = {
          title: _puMakeField(`arc-t-${arcId}`, "Tên", "ah_name", editingArcDraft.title),
          purpose: _puMakeField(`arc-p-${arcId}`, "Mục đích", "ah_aim", editingArcDraft.purpose, { multiline: true, rows: 2 }),
          start_state: _puMakeField(`arc-s-${arcId}`, "Mở đầu ở tình thế", "ah_open", editingArcDraft.start_state, { multiline: true, rows: 2 }),
          end_state: _puMakeField(`arc-e-${arcId}`, "Kết ở tình thế", "ah_end", editingArcDraft.end_state, { multiline: true, rows: 2 }),
          turn: _puMakeField(`arc-tu-${arcId}`, "Điểm ngoặt", "ah_turn", editingArcDraft.turn, { multiline: true, rows: 2 }),
        };
        for (const [k, f] of Object.entries(fields)) {
          f.ctrl.addEventListener("input", () => {
            editingArcDraft[k] = f.ctrl.value;
            f.errEl.replaceChildren();
          });
        }
        _puPlaceFields(fBox, fields, "arc");
        const foot = document.createElement("div");
        foot.className = "fb-foot";
        const saveBtn = document.createElement("button");
        saveBtn.type = "submit";
        saveBtn.className = "btn btn-primary";
        saveBtn.textContent = "Lưu";
        const cancelBtn = cancelButton();
        foot.appendChild(saveBtn);
        foot.appendChild(cancelBtn);
        fBox.appendChild(foot);
        bindSubmit(fBox, editingArcDraft, [saveBtn, cancelBtn], async () => {
          const matches = saveTicket();
          let bad = false;
          for (const [k, f] of Object.entries(fields)) {
            const max = _PLOT_UNIT_FIELD_MAX[k];
            if (_puNfcTrim(editingArcDraft[k]).length > max) {
              _puShowFieldError(f.errEl, _puMsg("ah_field_too_long", { field: _puFieldLabel(k), max }).title);
              bad = true;
            }
          }
          if (bad) return;
          await callApi(`/api/plot_units/${arcId}`, {
            method: "PUT",
            body: {
              title: _puNfcTrim(editingArcDraft.title),
              purpose: _puNfcTrim(editingArcDraft.purpose),
              start_state: _puNfcTrim(editingArcDraft.start_state),
              end_state: _puNfcTrim(editingArcDraft.end_state),
              turn: _puNfcTrim(editingArcDraft.turn),
            },
          });
          finishSave(matches);
          focusOn(openedFrom);
          showToast(_puMsg("ah_arc_saved", { n: arcOrder }).title);
          await reloadAll();
        });
        card.appendChild(fBox);
      } else {
        const childIds = new Set(children.map((c) => Number(c.id)));
        const openMajorCount = foreshadowsList.filter(
          (f) =>
            f.weight === "major" &&
            childIds.has(Number(f.planned_plot_unit_id)) &&
            (f.status === "open" || f.status === "partially")
        ).length;
        const openThreadCount = threadsList.filter(
          (t) => t.deleted === 0 && (t.status === "active" || t.status === "planned")
        ).length;

        const sumLine = document.createElement("p");
        sumLine.className = "pl-note";
        if (isClosed) {
          sumLine.textContent = `${_puMergeState(arc)[0]} · ${arc.chapter_count} chương`;
        } else {
          sumLine.textContent = `Mạch ngầm chính chưa giải: ${openMajorCount} · Tuyến đang mở: ${openThreadCount} · Đóng arc khi mọi hồi đã đóng.`;
        }
        card.appendChild(sumLine);

        if (_puLastAiRunning.has(arcId)) {
          const wait = document.createElement("p");
          wait.className = "pl-note";
          wait.setAttribute("role", "status");
          wait.textContent = _puMsg("ah_ai_arc_running", { n: arcOrder }).title;
          card.appendChild(wait);
        }
        if (hasPendingSuggestion(arc)) {
          card.appendChild(buildProposalLink(arc, _puMsg("ah_prop_arc", { n: arcOrder }).title));
        }

        if (isClosed) {
          const wrapS = document.createElement("div");
          wrapS.className = "pl-note";
          if (_puNfcTrim(arc.summary)) wrapS.appendChild(_plotClampedText(_puNfcTrim(arc.summary)));
          else wrapS.textContent = _puMsg("ah_arc_not_merged").title;
          card.appendChild(wrapS);
          const mergeNote = _puMergeNote(arc);
          if (mergeNote) card.appendChild(mergeNote);
        }

        if (isClosed) {
          const repBox = document.createElement("div");
          repBox.className = "pl-note";
          card.appendChild(repBox);
          const renderReport = (rep) => {
            repBox.replaceChildren();
            if (!rep) return;
            const openT = Array.isArray(rep.open_threads) ? rep.open_threads : [];
            const namesPart = openT.length > 0 ? `: ${openT.map((t) => t.title).filter(Boolean).join(", ")}` : "";
            const p = document.createElement("p");
            p.className = "small";
            p.textContent = _puMsg("ah_arc_report", {
              k: openT.length,
              names: namesPart,
              a: Number(rep.opened_in_arc || 0),
              b: Number(rep.closed_in_arc || 0),
            }).title;
            const openD = Array.isArray(rep.open_major_debts) ? rep.open_major_debts : [];
            if (openD.length > 0) {
              p.appendChild(
                document.createTextNode(
                  ` ${_puMsg("ah_arc_report_debts", {
                    k: openD.length,
                    names: openD.map((d) => d.label).filter(Boolean).join(", "),
                  }).title}`
                )
              );
            }
            repBox.appendChild(p);
          };
          renderReport(reports.get(arcId));
        }

        if (arc.close_suggested && typeof _uiRenderMessage === "function") {
          const cm = _puMsg("ah_arc_close_hint");
          const cBox = _uiRenderMessage({
            kind: "warn",
            title: cm.title,
            buttonLabel: cm.button,
            onButton: () => closeUnit(arc),
          });
          cBox.classList.add("pu-msg-gap");
          card.appendChild(cBox);
        }
      }

      if (children.length > 0) card.appendChild(buildActList(children, arc));
      else {
        const none = document.createElement("p");
        none.className = "pl-note";
        none.textContent = _puMsg("ah_arc_empty").title;
        card.appendChild(none);
      }

      return card;
    };

    drawProposals();
    const arranged = _puArrange(unitsList);
    if (arranged.writing.length > 0) pad.appendChild(buildActList(arranged.writing, null));
    for (const group of arranged.open) pad.appendChild(buildArcCard(group));

    const endGroups = document.createElement("div");
    endGroups.className = "srows pl-end";
    if (summaryBody.childElementCount > 0) {
      endGroups.appendChild(
        _plotRow({
          id: "pu-summary",
          title: "Tóm tắt tới nay",
          note: _puMsg("ah_summary_use").title,
          body: summaryBody,
          ...foldState("summary"),
        })
      );
    }
    if (arranged.closed.length > 0) {
      const closedBody = document.createElement("div");
      for (const group of arranged.closed) closedBody.appendChild(buildArcCard(group));
      endGroups.appendChild(
        _plotRow({
          id: "pu-closed-arcs",
          title: `Arc đã đóng (${arranged.closed.length})`,
          note: "Bấm để xem tóm tắt và gộp lại",
          body: closedBody,
          open: _puClosedArcsExpanded,
          onToggle: (open) => {
            _puClosedArcsExpanded = open;
          },
        })
      );
    }
    if (arranged.loose.length > 0) {
      endGroups.appendChild(
        _plotRow({
          id: "pu-loose-acts",
          title: _puMsg("ah_loose_acts", { k: arranged.loose.length }).title,
          body: buildActList(arranged.loose, null),
          ...foldState("loose"),
        })
      );
    }
    if (endGroups.childElementCount > 0) pad.appendChild(endGroups);

    if (typeof _uiFitClamps === "function") _uiFitClamps(pad);
    pad.querySelectorAll(".autogrow").forEach((ta) => {
      if (typeof _uiAutoGrowTextarea === "function") _uiAutoGrowTextarea(ta);
    });
    restore();
    focusAfterDecision();
    applyFocus();
  };

  if (typeof _worldRegisterDirtyGuard === "function") {
    _worldRegisterDirtyGuard(isAnyDirty, getDirtyLabel);
  }

  renderScreenContents();
  if (isStale()) return;
  container.replaceChildren(screen);
}
