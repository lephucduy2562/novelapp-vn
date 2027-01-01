/* ==========================================================================
   new_book.js — Màn hình tạo sách mới 4 bước (#/books/new)
   ========================================================================== */

const _NEW_BOOK_DRAFT_STORAGE_KEY = "novelapp_new_book_draft";

const _NB_STEPS = [
  { n: 1, title: "Tên và giới thiệu" },
  { n: 2, title: "Bối cảnh" },
  { n: 3, title: "Cách viết" },
  { n: 4, title: "Xem lại và tạo" },
];

let _nbLoadGen = 0;
let _nbRequestKeySeq = 0;

function _nbMsg(key, params) {
  if (typeof _uiGetMessage === "function") {
    return _uiGetMessage(key, params);
  }
  return { title: key, body: "", button: "" };
}

function _nbIcon(id, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") {
    return _uiCreateIcon(id, cls);
  }
  const sp = document.createElement("span");
  sp.className = cls;
  sp.setAttribute("aria-hidden", "true");
  return sp;
}

function _nbNewRequestKey() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    const arr = new Uint32Array(2);
    crypto.getRandomValues(arr);
    return `bk-${Date.now()}-${arr[0].toString(36)}-${arr[1].toString(36)}`;
  }
  _nbRequestKeySeq += 1;
  return `bk-${Date.now()}-${_nbRequestKeySeq}`;
}

function _nbEmptyState() {
  return {
    step: 1,
    visited: { 1: true, 2: false, 3: false, 4: false },
    request_key: _nbNewRequestKey(),
    saved_at: "",
    title: "",
    description: "",
    cultural_sphere: "",
    temporal_era: "",
    world_rule_mode: "",
    story_elements: null,
    narrative_pov: "third_limited",
    calendar_kind: "none",
    calendar_start_date_vi: "",
    fixed_facts_text: "",
    chapter_length_raw: "",
    chapter_length_touched: false,
    plot_density_value: null,
    style_note: "",
    style_note_touched: false,
  };
}

function _nbParseDraftFromStorage() {
  let raw = null;
  try {
    raw = localStorage.getItem(_NEW_BOOK_DRAFT_STORAGE_KEY);
  } catch (_e) {
    return null;
  }
  if (!raw || typeof raw !== "string") return null;
  let obj = null;
  try {
    obj = JSON.parse(raw);
  } catch (_e) {
    return null;
  }
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) return null;
  const strOrEmpty = (v) => (typeof v === "string" ? v : "");
  // Nháp lưu từ bản app trước có thể còn lựa chọn đã bỏ: coi như chưa chọn.
  const optionOrEmpty = (options, v) => (options.some((o) => o.value === v) ? v : "");
  const stepNum = Number(obj.step);
  if (!Number.isInteger(stepNum) || stepNum < 1 || stepNum > 4) return null;
  const povVal = typeof obj.narrative_pov === "string" ? obj.narrative_pov : "third_limited";
  const calVal = typeof obj.calendar_kind === "string" ? obj.calendar_kind : "none";
  if (calVal !== "none" && calVal !== "solar") return null;
  if (povVal !== "first_person" && povVal !== "second_person" && povVal !== "third_limited") {
    return null;
  }
  const visitedObj =
    obj.visited && typeof obj.visited === "object" && !Array.isArray(obj.visited)
      ? obj.visited
      : {};
  const draft = {
    step: stepNum,
    visited: {
      1: true,
      2: Boolean(visitedObj[2] || visitedObj["2"]),
      3: Boolean(visitedObj[3] || visitedObj["3"]),
      4: Boolean(visitedObj[4] || visitedObj["4"]),
    },
    request_key:
      typeof obj.request_key === "string" && obj.request_key.trim()
        ? obj.request_key.trim()
        : _nbNewRequestKey(),
    saved_at: strOrEmpty(obj.saved_at),
    title: strOrEmpty(obj.title),
    description: strOrEmpty(obj.description),
    cultural_sphere: optionOrEmpty(WORLD_CULTURAL_SPHERE_OPTIONS, obj.cultural_sphere),
    temporal_era: optionOrEmpty(WORLD_TEMPORAL_ERA_OPTIONS, obj.temporal_era),
    world_rule_mode: optionOrEmpty(WORLD_RULE_MODE_OPTIONS, obj.world_rule_mode),
    story_elements: Array.isArray(obj.story_elements)
      ? obj.story_elements.filter((v) => WORLD_STORY_ELEMENT_OPTIONS.some((o) => o.value === v))
      : null,
    narrative_pov: povVal,
    calendar_kind: calVal,
    calendar_start_date_vi: strOrEmpty(obj.calendar_start_date_vi),
    fixed_facts_text: strOrEmpty(obj.fixed_facts_text),
    chapter_length_raw: strOrEmpty(obj.chapter_length_raw),
    chapter_length_touched: Boolean(obj.chapter_length_touched),
    plot_density_value:
      typeof obj.plot_density_value === "string" && obj.plot_density_value
        ? obj.plot_density_value
        : null,
    style_note: strOrEmpty(obj.style_note),
    style_note_touched: Boolean(obj.style_note_touched),
  };
  if (!_nbHasAnyContent(draft)) return null;
  return draft;
}

function _nbHasAnyContent(s) {
  return Boolean(
    s.title.trim() ||
      s.description.trim() ||
      s.cultural_sphere ||
      s.temporal_era ||
      s.world_rule_mode ||
      s.story_elements ||
      s.narrative_pov !== "third_limited" ||
      s.calendar_kind !== "none" ||
      s.calendar_start_date_vi.trim() ||
      s.fixed_facts_text.trim() ||
      (s.chapter_length_touched && s.chapter_length_raw.trim()) ||
      s.plot_density_value !== null ||
      (s.style_note_touched && s.style_note.trim())
  );
}

function _nbSaveDraft(s) {
  if (!_nbHasAnyContent(s)) {
    try {
      localStorage.removeItem(_NEW_BOOK_DRAFT_STORAGE_KEY);
    } catch (_e) {
      // Bỏ qua
    }
    return { saved: false, savedAt: "" };
  }
  const nowIso = new Date().toISOString();
  s.saved_at = nowIso;
  try {
    localStorage.setItem(_NEW_BOOK_DRAFT_STORAGE_KEY, JSON.stringify(s));
    return { saved: true, savedAt: nowIso };
  } catch (_e) {
    return { saved: false, savedAt: "" };
  }
}

function _nbDropDraft() {
  try {
    localStorage.removeItem(_NEW_BOOK_DRAFT_STORAGE_KEY);
  } catch (_e) {
    // Bỏ qua
  }
}

function _nbClearDraftIfMatchingKey(requestKey) {
  try {
    const raw = localStorage.getItem(_NEW_BOOK_DRAFT_STORAGE_KEY);
    if (!raw) return;
    const obj = JSON.parse(raw);
    if (obj && typeof obj === "object" && obj.request_key === requestKey) {
      localStorage.removeItem(_NEW_BOOK_DRAFT_STORAGE_KEY);
    }
  } catch (_e) {
    // Bỏ qua
  }
}

function _nbNormalizeTitleForDup(text) {
  return String(text || "")
    .normalize("NFC")
    .trim()
    .toLocaleLowerCase("vi");
}

function _nbFormatIntVi(n) {
  const num = Number(n);
  if (!Number.isFinite(num)) return String(n ?? "");
  return Math.trunc(num).toLocaleString("vi-VN");
}

function _nbOptionLabel(options, value) {
  const found = (options || []).find((o) => o.value === value);
  return found ? found.label : "";
}

function _nbDensityLabel(value) {
  return _nbDensityTitleLabel(value).toLocaleLowerCase("vi");
}

function _nbDensityTitleLabel(value) {
  const found = _BOOK_SETUP_PACES.find(([pace]) => pace === value);
  return found ? found[1] : "";
}

function _nbParseIntStrict(rawText) {
  const s = String(rawText || "").trim();
  if (!s) return { empty: true, ok: true, value: null };
  const cleaned = s.replace(/\./g, "").replace(/\s+/g, "");
  if (!/^\d+$/.test(cleaned)) return { empty: false, ok: false, value: null };
  const val = parseInt(cleaned, 10);
  if (!Number.isFinite(val)) return { empty: false, ok: false, value: null };
  return { empty: false, ok: true, value: val };
}

function _nbParseDateVi(raw) {
  if (typeof _worldParseDateViToIso === "function") {
    return _worldParseDateViToIso(raw);
  }
  const s = String(raw || "").trim();
  if (!s) return null;
  const m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{1,4})$/);
  if (!m) return null;
  const d = Number(m[1]);
  const mo = Number(m[2]);
  const y = Number(m[3]);
  if (y < 1 || y > 9999 || mo < 1 || mo > 12 || d < 1 || d > 31) return null;
  const dt = new Date(Date.UTC(y, mo - 1, d));
  if (y < 100) dt.setUTCFullYear(y);
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== d) {
    return null;
  }
  return `${String(y).padStart(4, "0")}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

function _nbHasWorldChanges(s) {
  return Boolean(
    s.cultural_sphere ||
      s.temporal_era ||
      s.world_rule_mode ||
      s.story_elements ||
      s.narrative_pov !== "third_limited" ||
      s.calendar_kind !== "none" ||
      s.calendar_start_date_vi.trim()
  );
}

function _nbGetFactLines(s) {
  return String(s.fixed_facts_text || "").split(/\r?\n/);
}

function _nbGetNonEmptyFacts(s) {
  return _nbGetFactLines(s)
    .map((line) => line.normalize("NFC"))
    .filter((line) => line.trim().length > 0);
}

function _nbValidateStep1(s, forceTitleRequired) {
  const errs = {};
  if (forceTitleRequired && !s.title.trim()) {
    const m = _nbMsg("wz_name_need");
    errs.title = m.body ? `${m.title} ${m.body}` : m.title;
  }
  return errs;
}

function _nbValidateStep2(s) {
  const errs = {};
  if (s.calendar_kind === "solar") {
    const rawDate = s.calendar_start_date_vi.trim();
    if (!rawDate) {
      const m = _nbMsg("pf_day1_need");
      errs.day1 = m.body ? `${m.title} ${m.body}` : m.title;
    } else if (!_nbParseDateVi(rawDate)) {
      const m = _nbMsg("pf_day1_invalid");
      errs.day1 = m.body ? `${m.title} ${m.body}` : m.title;
    }
  }
  const lines = _nbGetFactLines(s);
  for (let i = 0; i < lines.length; i += 1) {
    const trimmed = lines[i].normalize("NFC").trim();
    if (trimmed && Array.from(trimmed).length > 500) {
      const m = _nbMsg("wz_fact_long", { n: i + 1 });
      errs.facts = m.body ? `${m.title} ${m.body}` : m.title;
      break;
    }
  }
  return errs;
}

function _nbValidateStep3(s) {
  const errs = {};
  if (s.chapter_length_touched && s.chapter_length_raw.trim() !== "") {
    const parsed = _nbParseIntStrict(s.chapter_length_raw);
    if (!parsed.ok || parsed.value < 500 || parsed.value > 20000) {
      errs.len = _nbMsg("wz_len_invalid").title;
    }
  }
  if (s.style_note_touched && Array.from(s.style_note).length > 1000) {
    errs.style = _nbMsg("wz_style_long").title;
  }
  return errs;
}

function _nbBuildPayload(s) {
  const payload = {
    title: s.title.normalize("NFC").trim(),
    description: s.description.normalize("NFC"),
  };
  if (_nbHasWorldChanges(s)) {
    payload.setting_profile = {
      cultural_sphere: s.cultural_sphere || null,
      temporal_era: s.temporal_era || null,
      world_rule_mode: s.world_rule_mode || null,
      story_elements: s.story_elements,
      narrative_pov: s.narrative_pov || "third_limited",
      calendar_kind: s.calendar_kind || "none",
      calendar_start_date:
        s.calendar_kind === "solar" ? _nbParseDateVi(s.calendar_start_date_vi) : null,
    };
  }
  const facts = _nbGetNonEmptyFacts(s);
  if (facts.length > 0) {
    payload.fixed_facts = facts;
  }
  const cfg = {};
  if (s.chapter_length_touched && s.chapter_length_raw.trim() !== "") {
    const parsed = _nbParseIntStrict(s.chapter_length_raw);
    if (parsed.ok && parsed.value !== null) {
      cfg.chapter_length_words = parsed.value;
    }
  }
  if (s.plot_density_value) {
    cfg.plot_density = s.plot_density_value;
  }
  if (s.style_note_touched && s.style_note.trim() !== "") {
    cfg.style_note = s.style_note.normalize("NFC");
  }
  if (Object.keys(cfg).length > 0) {
    payload.config_json = cfg;
  }
  return payload;
}

function _nbPayloadSignature(payload) {
  return JSON.stringify(payload);
}

function _nbPartToStep(part) {
  if (part === "book") return 1;
  if (part === "setting_profile" || part === "fixed_facts") return 2;
  if (part === "config_json") return 3;
  return null;
}

function _nbFormatClock(iso) {
  if (!iso) return "";
  if (typeof formatTimeVi === "function") return formatTimeVi(iso);
  return String(iso).slice(11, 16);
}

/** Nút i đứng cạnh tên ô chứ không nằm trong nhãn, để bấm nút không làm con trỏ nhảy vào ô. */
function _nbMakeField(id, labelText, infoKey, ...nodes) {
  const wrap = document.createElement("div");
  wrap.className = "field";
  const head = document.createElement("div");
  head.className = "f-label";
  const lbl = document.createElement("label");
  lbl.htmlFor = id;
  lbl.textContent = labelText;
  head.append(lbl, _uiCreateInfoButton(infoKey, labelText));
  wrap.append(head, ...nodes);
  return wrap;
}

/** Hiện hoặc gỡ câu báo lỗi của một ô mà không dựng lại ô ấy. */
function _nbShowFieldError(slot, control, text) {
  slot.replaceChildren();
  if (!text) {
    control.removeAttribute("aria-invalid");
    control.removeAttribute("aria-describedby");
    return;
  }
  const errEl = document.createElement("div");
  errEl.id = `${control.id}-err`;
  errEl.className = "f-error";
  errEl.appendChild(_nbIcon("i-warn", "ic ic-sm"));
  const sp = document.createElement("span");
  sp.textContent = text;
  errEl.appendChild(sp);
  slot.appendChild(errEl);
  control.setAttribute("aria-invalid", "true");
  control.setAttribute("aria-describedby", errEl.id);
}

function _nbButton(cls, text, onClick, iconId = "") {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = cls;
  if (iconId) btn.appendChild(_nbIcon(iconId, "ic ic-sm"));
  btn.appendChild(document.createTextNode(text));
  btn.addEventListener("click", onClick);
  return btn;
}

function _nbBuildSelect(id, options, value) {
  const sel = document.createElement("select");
  sel.id = id;
  sel.className = "select";
  for (const item of options || []) {
    const opt = document.createElement("option");
    opt.value = item.value;
    opt.textContent = item.label;
    if (item.value === value) opt.selected = true;
    sel.appendChild(opt);
  }
  return sel;
}

async function renderNewBookScreen(container) {
  _nbLoadGen += 1;
  const gen = _nbLoadGen;
  const routeToken =
    typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;
  const isStale = () =>
    gen !== _nbLoadGen ||
    !container.isConnected ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken);

  if (typeof updateTopbar === "function") {
    updateTopbar({
      visible: true,
      title: "Sách mới",
      backHash: "#/shelf",
    });
  }

  const povOpts =
    typeof WORLD_NARRATIVE_POV_OPTIONS !== "undefined"
      ? WORLD_NARRATIVE_POV_OPTIONS
      : [
          { value: "first_person", label: "Ngôi thứ nhất" },
          { value: "second_person", label: "Ngôi thứ hai" },
          { value: "third_limited", label: "Ngôi thứ ba, theo một nhân vật" },
        ];
  const calOpts =
    typeof WORLD_CALENDAR_KIND_OPTIONS !== "undefined"
      ? WORLD_CALENDAR_KIND_OPTIONS
      : [
          { value: "none", label: "Không lịch (ngày thứ 1, 2, 3…)" },
          { value: "solar", label: "Dương lịch" },
        ];

  let existingBooks = [];
  let globalPreset = null;
  let pendingDraft = _nbParseDraftFromStorage();
  let draftResolved = !pendingDraft;
  let state = _nbEmptyState();
  let creating = false;
  let titleErrorForced = false;
  let submitError = null; // { kind: 'network' | 'server', title, body, part, tech }
  let lastSavedOk = false;
  let lastSavedAt = "";
  let lastSubmittedSig = null;
  let liveHooks = { step1: null, step3: null, summaries: null, nextBar: null };

  const resumePendingDraft = () => {
    if (!pendingDraft) return;
    const titleText = pendingDraft.title.trim() || _nbMsg("wz_unnamed").title;
    state = pendingDraft;
    pendingDraft = null;
    draftResolved = true;
    lastSubmittedSig = _nbPayloadSignature(_nbBuildPayload(state));
    lastSavedOk = true;
    lastSavedAt = state.saved_at || "";
    showToast(_nbMsg("wz_draft_reopened", { title: titleText }).title);
    render();
    focusStep();
  };

  const findDupBook = () => {
    const key = _nbNormalizeTitleForDup(state.title);
    if (!key) return null;
    return existingBooks.find((b) => _nbNormalizeTitleForDup(b && b.title) === key) || null;
  };

  const refreshShelfBooks = async () => {
    try {
      const shelfRes = await callApi("/api/shelf", { silentError: true });
      if (isStale()) return;
      existingBooks = Array.isArray(shelfRes && shelfRes.books) ? shelfRes.books : [];
      if (draftResolved && state.step === 1 && typeof liveHooks.step1 === "function") {
        liveHooks.step1();
      }
    } catch (_e) {
      // Giữ danh sách cũ
    }
  };

  const onUserChanged = () => {
    const sig = _nbPayloadSignature(_nbBuildPayload(state));
    if (lastSubmittedSig !== null && sig !== lastSubmittedSig) {
      state.request_key = _nbNewRequestKey();
      lastSubmittedSig = null;
      refreshShelfBooks();
    }
    const saveRes = _nbSaveDraft(state);
    lastSavedOk = saveRes.saved;
    lastSavedAt = saveRes.savedAt;
    submitError = null;
  };

  // "Không có" ở câu Điều đặc biệt đứng một mình trong dòng tóm tắt thì khó hiểu, nên không ghi.
  const settingAnswerBits = () =>
    _WORLD_SETTING_QUESTIONS.filter((q) => !q.many || (state[q.field] || []).length > 0)
      .map((q) => _worldSettingAnswerText(q.field, state[q.field]))
      .filter(Boolean);

  const stepSummaryText = (k) => {
    if (k === 1) {
      return state.title.trim() || _nbMsg("wz_unnamed").title;
    }
    if (k === 4) {
      return "Xem lại rồi tạo sách";
    }
    if (!state.visited[k]) {
      return _nbMsg("wz_skipped").title;
    }
    if (k === 2) {
      const bits = settingAnswerBits();
      if (bits.length > 0) return bits.join(" · ");
      if (_nbHasWorldChanges(state) || _nbGetNonEmptyFacts(state).length > 0) {
        const parts = [];
        if (state.narrative_pov !== "third_limited") {
          parts.push(_nbOptionLabel(povOpts, state.narrative_pov));
        }
        if (state.calendar_kind === "solar") {
          parts.push("Dương lịch");
        }
        const fCount = _nbGetNonEmptyFacts(state).length;
        if (fCount > 0) parts.push(_nbMsg("wz_facts_count", { k: fCount }).title);
        if (parts.length > 0) return parts.join(" · ");
      }
      return _nbMsg("wz_all_default").title;
    }
    if (k === 3) {
      const hasOwnLen = state.chapter_length_touched && state.chapter_length_raw.trim() !== "";
      const hasOwnDens = Boolean(state.plot_density_value);
      const hasOwnStyle = state.style_note_touched && state.style_note.trim() !== "";
      if (!hasOwnLen && !hasOwnDens && !hasOwnStyle) {
        if (globalPreset) {
          const effLen = _nbFormatIntVi(globalPreset.chapter_length_words || 3000);
          const effDens = _nbDensityLabel(globalPreset.plot_density || "balanced");
          return _nbMsg("wz_style_shared", { len: effLen, density: effDens }).title;
        }
        return _nbMsg("wz_all_default").title;
      }
      const bits = [];
      if (hasOwnLen) {
        const p = _nbParseIntStrict(state.chapter_length_raw);
        bits.push(`${p.ok && p.value !== null ? _nbFormatIntVi(p.value) : state.chapter_length_raw.trim()} từ`);
      } else if (globalPreset) {
        bits.push(`${_nbFormatIntVi(globalPreset.chapter_length_words || 3000)} từ`);
      }
      const densVal = hasOwnDens
        ? state.plot_density_value
        : globalPreset
        ? globalPreset.plot_density || "balanced"
        : null;
      if (densVal) bits.push(_nbDensityTitleLabel(densVal));
      if (hasOwnStyle) bits.push(_nbMsg("wz_style_own_note").title);
      return bits.join(" · ");
    }
    return "";
  };

  /** Vẽ lại làm mất chỗ con trỏ đang đứng, nên đưa nó tới ô sai, ô tên, hoặc tên của bước. */
  const focusStep = () => {
    const invalid = container.querySelector('[aria-invalid="true"]');
    if (invalid) {
      invalid.focus();
      return;
    }
    const target = container.querySelector(state.step === 1 ? "#wz-name" : ".wz-step-h");
    if (target) target.focus({ preventScroll: true });
  };

  const goToStep = (n, { quick = false, requireTitle = false } = {}) => {
    if (creating) return;
    const target = Math.max(1, Math.min(4, Number(n) || 1));
    if (requireTitle && !state.title.trim()) {
      titleErrorForced = true;
      render();
      focusStep();
      return;
    }
    state.step = target;
    state.visited[target] = true;
    const saveRes = _nbSaveDraft(state);
    if (saveRes.saved) {
      lastSavedOk = true;
      lastSavedAt = saveRes.savedAt;
    }
    render();
    if (quick) {
      showToast(_nbMsg("wz_quick").title);
    }
    if (typeof window !== "undefined" && typeof window.scrollTo === "function") {
      window.scrollTo(0, 0);
    }
    focusStep();
  };

  const doCreate = async () => {
    if (creating) return;
    const e1 = _nbValidateStep1(state, true);
    if (Object.keys(e1).length > 0) {
      titleErrorForced = true;
      state.step = 1;
      state.visited[1] = true;
      render();
      focusStep();
      return;
    }
    const e2 = _nbValidateStep2(state);
    if (Object.keys(e2).length > 0) {
      state.step = 2;
      state.visited[2] = true;
      render();
      focusStep();
      return;
    }
    const e3 = _nbValidateStep3(state);
    if (Object.keys(e3).length > 0) {
      state.step = 3;
      state.visited[3] = true;
      render();
      focusStep();
      return;
    }

    const payload = _nbBuildPayload(state);
    const sig = _nbPayloadSignature(payload);
    if (lastSubmittedSig !== null && sig !== lastSubmittedSig) {
      state.request_key = _nbNewRequestKey();
    }
    lastSubmittedSig = sig;
    const usedKey = state.request_key;
    const saveRes = _nbSaveDraft(state);
    if (saveRes.saved) {
      lastSavedOk = true;
      lastSavedAt = saveRes.savedAt;
    }

    creating = true;
    submitError = null;
    _uiKeepFocus(container, render);

    try {
      const created = await callApi("/api/books", {
        method: "POST",
        body: { ...payload, request_key: usedKey },
        silentError: true,
      });
      _nbClearDraftIfMatchingKey(usedKey);
      if (isStale()) return;
      creating = false;
      const createdTitle = (created && created.title) || payload.title;
      showToast(_nbMsg("wz_created", { title: createdTitle }).title);
      if (created && created.id && typeof setCurrentBookId === "function") {
        setCurrentBookId(created.id);
      }
      _shShowNewBook({ id: created && created.id, title: createdTitle }, () => {
        _replaceRouteHash("#/presets/ready", { railMode: "book" });
      });
    } catch (err) {
      creating = false;
      if (isStale()) return;
      const isNet = Boolean(err && (err.isNetworkError || err.status === 0));
      if (isNet) {
        const m = _nbMsg("wz_create_error");
        submitError = {
          kind: "network",
          title: m.title,
          body: m.body,
          part: null,
          tech: err.technical || err.detail || "",
        };
      } else {
        const m = _nbMsg("wz_create_failed");
        const reason =
          typeof _uiGetUserErrorText === "function"
            ? _uiGetUserErrorText(err)
            : err && err.detail
            ? String(err.detail)
            : "";
        const errParams = (err && err.data && err.data.params) || (err && err.params) || null;
        const part = errParams && errParams.part ? String(errParams.part) : null;
        submitError = {
          kind: "server",
          title: m.title,
          body: reason ? `${m.body} ${reason}` : m.body,
          part,
          tech: err && (err.technical || err.rawDetail || err.detail) ? String(err.technical || err.rawDetail || err.detail) : "",
        };
      }
      _uiKeepFocus(container, render);
    }
  };

  const render = () => {
    if (isStale()) return;
    container.replaceChildren();
    const wrap = document.createElement("div");
    wrap.className = "wz-screen has-foot-bar";

    const headEl =
      typeof _uiRenderPageHead === "function"
        ? _uiRenderPageHead({
            crumbs: [
              { label: "Tủ sách", href: "#/shelf", onClick: () => navigateTo("#/shelf") },
              "Sách mới",
            ],
            title: "Sách mới",
            stageTag: draftResolved ? _nbMsg("wz_step", { n: state.step }).title : "",
          })
        : document.createElement("div");
    wrap.appendChild(headEl);

    const nextSlot = document.createElement("div");
    const updateNextBar = () => {
      nextSlot.replaceChildren();
      if (typeof _uiRenderNextBar !== "function") return;
      const dupBook = draftResolved ? findDupBook() : null;
      let nextRuleId = "steps";
      let nextParams = {};
      if (creating) {
        nextRuleId = "creating";
      } else if (submitError) {
        nextRuleId = "create_error";
      } else if (!draftResolved && pendingDraft) {
        nextRuleId = "draft_found";
        const stepInfo = _NB_STEPS[pendingDraft.step - 1] || _NB_STEPS[0];
        nextParams = {
          title: pendingDraft.title.trim() || _nbMsg("wz_unnamed").title,
          step: stepInfo.title,
        };
      } else if (dupBook && state.step === 1) {
        nextRuleId = "name_dup";
        nextParams = { title: dupBook.title || "" };
      } else if (state.step === 4) {
        nextRuleId = "review";
      }
      nextSlot.appendChild(
        _uiRenderNextBar({
          screenKey: "new_book",
          state: new Set([nextRuleId]),
          params: nextParams,
          onAction: (chosen) => {
            if (chosen && chosen.id === "draft_found" && pendingDraft) {
              resumePendingDraft();
            }
          },
        })
      );
    };
    liveHooks.nextBar = updateNextBar;
    updateNextBar();
    wrap.appendChild(nextSlot);

    const pad = document.createElement("div");
    pad.className = "pad";

    // Chưa chọn Làm tiếp / Bỏ nháp: chưa hiện các ô nhập để không ghi đè nháp cũ
    if (!draftResolved && pendingDraft) {
      const stepInfo = _NB_STEPS[pendingDraft.step - 1] || _NB_STEPS[0];
      const titleText = pendingDraft.title.trim() || _nbMsg("wz_unnamed").title;
      const foundMsg = _nbMsg("wz_draft_found", {
        title: titleText,
        step: stepInfo.title,
        time: _nbFormatClock(pendingDraft.saved_at),
      });
      const box = document.createElement("section");
      box.className = "wz-draft";
      const heading = document.createElement("h2");
      heading.textContent = foundMsg.title;
      const body = document.createElement("p");
      body.textContent = foundMsg.body;
      const acts = document.createElement("div");
      acts.className = "acts";
      acts.append(
        // Nút chính của lúc này là nút ở dòng Việc tiếp theo
        _nbButton("btn", foundMsg.button, resumePendingDraft),
        _nbButton("btn", _nbMsg("wz_draft_drop").title, () => {
          _nbDropDraft();
          pendingDraft = null;
          draftResolved = true;
          state = _nbEmptyState();
          lastSavedOk = false;
          lastSavedAt = "";
          showToast(_nbMsg("wz_draft_dropped").title);
          render();
          focusStep();
        })
      );
      box.append(heading, body, acts);
      pad.appendChild(box);
      wrap.appendChild(pad);
      container.appendChild(wrap);
      liveHooks.step1 = null;
      liveHooks.step3 = null;
      liveHooks.summaries = null;
      return;
    }

    const errors = {
      1: _nbValidateStep1(state, true),
      2: _nbValidateStep2(state),
      3: _nbValidateStep3(state),
    };
    const stopStatus = (n) => {
      if (n === state.step) return "đang làm";
      if (n === 4 || !state.visited[n]) return "chưa tới";
      return Object.keys(errors[n]).length > 0 ? "chưa xong" : "đã xong";
    };
    const stopsEl = _uiRenderStops({
      label: "Các bước tạo sách",
      current: state.step - 1,
      stops: _NB_STEPS.map(({ n, title }) => ({
        title,
        note: stepSummaryText(n),
        status: stopStatus(n),
        state: stopStatus(n) === "đã xong" ? "done" : "todo",
        isLocked: creating,
      })),
      onPick: (index) => goToStep(index + 1),
    });
    pad.appendChild(stopsEl);

    const syncSummary = (n) => {
      stopsEl.querySelectorAll("small")[n - 1].textContent = stepSummaryText(n);
    };
    liveHooks.summaries = () => _NB_STEPS.forEach(({ n }) => syncSummary(n));
    liveHooks.step1 = null;
    liveHooks.step3 = null;

    const draftNoteEl = document.createElement("p");
    draftNoteEl.className = "stops-note";
    const updateDraftNote = () => {
      draftNoteEl.textContent =
        lastSavedOk && lastSavedAt
          ? _nbMsg("wz_draft_saved", { time: _nbFormatClock(lastSavedAt) }).title
          : "";
    };
    updateDraftNote();
    pad.appendChild(draftNoteEl);

    const main = document.createElement("section");
    main.className = `wz-main wz-step-${state.step}`;
    const stepTitle = document.createElement("h2");
    stepTitle.className = "wz-step-h";
    stepTitle.tabIndex = -1;
    stepTitle.textContent = _NB_STEPS[state.step - 1].title;
    pad.appendChild(main);

    if (state.step === 1) {
      // Bến đã nói tên bước, nên ở đây tên bước chỉ để máy đọc màn hình đọc.
      stepTitle.classList.add("sr");
      const nameInp = document.createElement("input");
      nameInp.id = "wz-name";
      nameInp.type = "text";
      nameInp.className = "input";
      nameInp.setAttribute("spellcheck", "false");
      nameInp.value = state.title;
      const dupSlot = document.createElement("div");
      const nameErrSlot = document.createElement("div");

      const updateStep1Live = () => {
        if (state.title.trim()) titleErrorForced = false;
        _nbShowFieldError(nameErrSlot, nameInp, _nbValidateStep1(state, titleErrorForced).title);

        dupSlot.replaceChildren();
        const found = findDupBook();
        if (found) {
          const dm = _nbMsg("wz_dup", {
            title: found.title || "",
            w: Number(found.written_chapter_count || 0),
          });
          const dupMsg = _uiRenderMessage({
            kind: "warn",
            title: dm.title,
            body: dm.body,
            buttonLabel: dm.button || "Mở sách đang có",
            onButton: () => {
              if (typeof setCurrentBookId === "function") setCurrentBookId(found.id);
              navigateTo(`#/books/${found.id}`);
            },
          });
          dupMsg.id = "wz-dup";
          dupSlot.appendChild(dupMsg);
        }
        syncSummary(1);
        updateNextBar();
        updateDraftNote();
      };

      nameInp.addEventListener("input", () => {
        state.title = nameInp.value;
        onUserChanged();
        updateStep1Live();
      });
      liveHooks.step1 = updateStep1Live;

      const descTa = document.createElement("textarea");
      descTa.id = "wz-desc";
      descTa.className = "textarea autogrow";
      descTa.rows = 4;
      descTa.setAttribute("spellcheck", "false");
      descTa.placeholder = "Một hai câu: truyện về ai, chuyện gì xảy ra. Để trống cũng được.";
      descTa.value = state.description;
      descTa.addEventListener("input", () => {
        state.description = descTa.value;
        onUserChanged();
        _uiAutoGrowTextarea(descTa);
        updateDraftNote();
      });

      const nameField = _nbMakeField("wz-name", "Tên sách", "wz_name", nameInp, nameErrSlot, dupSlot);
      nameField.classList.add("wz-name-f");
      main.append(stepTitle, nameField, _nbMakeField("wz-desc", "Giới thiệu ngắn", "wz_desc", descTa));
      updateStep1Live();
    } else if (state.step === 2) {
      const left = document.createElement("div");
      const right = document.createElement("div");
      right.className = "wz-fields";
      const stepHead = document.createElement("div");
      stepHead.className = "wz-h";
      stepHead.append(stepTitle, _uiCreateInfoButton("wz_world", "Bối cảnh"));

      const povSel = _nbBuildSelect("wz-pov", povOpts, state.narrative_pov);
      const calSel = _nbBuildSelect("wz-cal", calOpts, state.calendar_kind);
      const dayInp = document.createElement("input");
      dayInp.id = "wz-day";
      dayInp.type = "text";
      dayInp.className = "input";
      dayInp.placeholder = "Ví dụ: 3/8/1971";
      dayInp.setAttribute("spellcheck", "false");
      dayInp.value = state.calendar_start_date_vi;
      const dayErrSlot = document.createElement("div");
      const dayHint = document.createElement("div");
      dayHint.className = "f-help";
      dayHint.textContent = "Chọn Dương lịch ở ô Lịch để nhập ngày mở đầu.";

      const syncStep2 = () => {
        onUserChanged();
        syncSummary(2);
        updateDraftNote();
      };
      const updateDayErr = () => _nbShowFieldError(dayErrSlot, dayInp, _nbValidateStep2(state).day1);
      const updateCalendarUi = () => {
        const isNone = state.calendar_kind === "none";
        dayInp.disabled = isNone;
        dayHint.hidden = !isNone;
        if (isNone) dayInp.value = "";
        updateDayErr();
      };

      povSel.addEventListener("change", () => {
        state.narrative_pov = povSel.value;
        syncStep2();
      });
      calSel.addEventListener("change", () => {
        state.calendar_kind = calSel.value;
        if (state.calendar_kind === "none") state.calendar_start_date_vi = "";
        updateCalendarUi();
        syncStep2();
      });
      dayInp.addEventListener("input", () => {
        state.calendar_start_date_vi = dayInp.value;
        updateDayErr();
        syncStep2();
      });
      updateCalendarUi();

      const narratorNote = document.createElement("p");
      narratorNote.className = "f-help";
      narratorNote.textContent = _nbMsg("wz_narrator_later").title;

      const canonTa = document.createElement("textarea");
      canonTa.id = "wz-canon";
      canonTa.className = "textarea autogrow";
      canonTa.rows = 5;
      canonTa.setAttribute("spellcheck", "false");
      canonTa.placeholder = "Mỗi dòng một điều.";
      canonTa.value = state.fixed_facts_text;
      const canonErrSlot = document.createElement("div");
      const updateCanonErr = () =>
        _nbShowFieldError(canonErrSlot, canonTa, _nbValidateStep2(state).facts);
      canonTa.addEventListener("input", () => {
        state.fixed_facts_text = canonTa.value;
        _uiAutoGrowTextarea(canonTa);
        updateCanonErr();
        syncStep2();
      });
      updateCanonErr();

      left.append(
        stepHead,
        _worldBuildSettingQuestions({ idPrefix: "wz", state, onChange: syncStep2 })
      );
      const calendarRow = document.createElement("div");
      calendarRow.className = "wz-pair";
      calendarRow.append(
        _nbMakeField("wz-cal", "Lịch", "pf_cal", calSel),
        _nbMakeField("wz-day", "Ngày mở đầu", "pf_day1", dayInp, dayErrSlot)
      );
      right.append(
        _nbMakeField("wz-pov", "Ngôi kể", "pf_pov", povSel, narratorNote),
        calendarRow,
        dayHint,
        _nbMakeField("wz-canon", "Điều luôn đúng", "cn_page", canonTa, canonErrSlot)
      );
      main.append(left, right);
    } else if (state.step === 3) {
      stepTitle.classList.add("sr");
      const introP = document.createElement("p");
      introP.className = "small wz-lead";
      const introText = document.createElement("span");
      introP.append(introText, " ", _uiCreateInfoButton("wz_style", "Cách viết"));

      const syncStep3 = () => {
        onUserChanged();
        syncSummary(3);
        updateDraftNote();
      };

      const densWrap = document.createElement("div");
      const densHead = document.createElement("div");
      densHead.className = "wz-h";
      const densTitle = document.createElement("h2");
      densTitle.id = "wz-density-t";
      densTitle.textContent = "Mật độ cốt truyện";
      densHead.append(densTitle, _uiCreateInfoButton("tl_density", "Mật độ cốt truyện"));
      const densSet = document.createElement("div");
      densSet.className = "ans-opts is-three";
      densSet.setAttribute("role", "radiogroup");
      densSet.setAttribute("aria-labelledby", densTitle.id);
      const getGlobalDens = () => (globalPreset && globalPreset.plot_density) || "balanced";
      const densInputs = _BOOK_SETUP_PACES.map(([value, title, detail]) => {
        const box = document.createElement("label");
        box.className = "ans-opt";
        const input = document.createElement("input");
        input.type = "radio";
        input.name = "wz-density";
        input.id = `wz-density-${value}`;
        input.value = value;
        input.addEventListener("change", () => {
          state.plot_density_value = value === getGlobalDens() ? null : value;
          syncStep3();
        });
        const text = document.createElement("span");
        const name = document.createElement("b");
        name.textContent = title;
        const note = document.createElement("small");
        note.textContent = detail;
        text.append(name, note);
        box.append(input, text);
        densSet.appendChild(box);
        return input;
      });
      densWrap.append(densHead, densSet);

      const lenInp = document.createElement("input");
      lenInp.id = "wz-len";
      lenInp.type = "text";
      lenInp.className = "input";
      lenInp.setAttribute("inputmode", "numeric");
      lenInp.setAttribute("spellcheck", "false");
      lenInp.value = state.chapter_length_touched ? state.chapter_length_raw : "";
      const lenErrSlot = document.createElement("div");
      const updateLenErr = () => _nbShowFieldError(lenErrSlot, lenInp, _nbValidateStep3(state).len);
      lenInp.addEventListener("input", () => {
        state.chapter_length_raw = lenInp.value;
        state.chapter_length_touched = lenInp.value.trim() !== "";
        updateLenErr();
        syncStep3();
      });
      updateLenErr();

      const refreshStep3Defaults = () => {
        introText.textContent = globalPreset
          ? _nbMsg("wz_style_default", {
              len: _nbFormatIntVi(globalPreset.chapter_length_words || 3000),
              density: _nbDensityLabel(getGlobalDens()),
              style: _nbMsg(
                String(globalPreset.style_note || "").trim() ? "wz_style_own_note" : "wz_style_none"
              ).title,
            }).title
          : _nbMsg("wz_style_unknown").title;
        lenInp.placeholder = globalPreset
          ? _nbFormatIntVi(globalPreset.chapter_length_words || 3000)
          : "3.000";
        const shown = state.plot_density_value || getGlobalDens();
        for (const input of densInputs) input.checked = input.value === shown;
      };
      refreshStep3Defaults();
      liveHooks.step3 = refreshStep3Defaults;

      const styleTa = document.createElement("textarea");
      styleTa.id = "wz-style";
      styleTa.className = "textarea autogrow";
      styleTa.rows = 4;
      styleTa.dataset.cap = "1000";
      styleTa.setAttribute("spellcheck", "false");
      styleTa.placeholder =
        "Giọng lời kể của cả cuốn. Ví dụ: kể chậm, câu ngắn, ít tính từ; lời thoại theo cách nói của người miền Bắc.";
      styleTa.value = state.style_note_touched ? state.style_note : "";
      const helpDiv = document.createElement("div");
      helpDiv.className = "f-help";
      const counter = document.createElement("span");
      counter.className = "counter";
      helpDiv.appendChild(counter);
      _uiUpdateCounter(counter, styleTa, 1000);
      const styleErrSlot = document.createElement("div");
      const updateStyleErr = () =>
        _nbShowFieldError(styleErrSlot, styleTa, _nbValidateStep3(state).style);
      styleTa.addEventListener("input", () => {
        state.style_note = styleTa.value;
        state.style_note_touched = styleTa.value !== "";
        _uiUpdateCounter(counter, styleTa, 1000);
        _uiAutoGrowTextarea(styleTa);
        updateStyleErr();
        syncStep3();
      });
      updateStyleErr();

      const pair = document.createElement("div");
      pair.className = "wz-pair is-style";
      pair.append(
        _nbMakeField("wz-len", "Độ dài chương (từ)", "tl_len", lenInp, lenErrSlot),
        _nbMakeField("wz-style", "Văn phong", "tl_style", styleTa, helpDiv, styleErrSlot)
      );
      main.append(stepTitle, introP, densWrap, pair);
    } else {
      // Bước 4: Xem lại và tạo
      stepTitle.classList.add("sr");
      main.appendChild(stepTitle);
      if (submitError) {
        const targetStep = _nbPartToStep(submitError.part);
        main.appendChild(
          _uiRenderMessage({
            kind: "err",
            title: submitError.title,
            body: submitError.body,
            buttonLabel: targetStep ? `Sửa ở bước ${targetStep}` : "",
            onButton: targetStep ? () => goToStep(targetStep) : null,
            technicalDetail: submitError.tech || "",
          })
        );
      }

      const dl = document.createElement("dl");
      dl.className = "kv wz-review";
      const addKvRow = (label, valueText, stepTarget, valueNode = null) => {
        const dt = document.createElement("dt");
        dt.textContent = label;
        const dd = document.createElement("dd");
        const value = document.createElement("div");
        value.textContent = valueText;
        if (valueNode) value.appendChild(valueNode);
        const editBtn = _nbButton("link", "Sửa", () => goToStep(stepTarget));
        editBtn.setAttribute("aria-label", `Sửa: ${label}`);
        editBtn.disabled = creating;
        dd.append(value, editBtn);
        dl.append(dt, dd);
      };

      const titleValue = document.createElement("b");
      titleValue.textContent = state.title.trim() || _nbMsg("wz_unnamed").title;
      addKvRow("Tên sách", "", 1, titleValue);
      addKvRow("Giới thiệu", state.description.trim() || _nbMsg("sh_no_desc").title, 1);

      let worldSummary = "";
      if (!state.visited[2]) {
        worldSummary = _nbMsg("wz_skipped").title;
      } else if (!_nbHasWorldChanges(state)) {
        worldSummary = _nbMsg("wz_all_default").title;
      } else {
        const parts = settingAnswerBits();
        parts.push(_nbOptionLabel(povOpts, state.narrative_pov));
        if (state.calendar_kind === "solar") {
          parts.push(
            state.calendar_start_date_vi.trim()
              ? `Dương lịch (${state.calendar_start_date_vi.trim()})`
              : "Dương lịch"
          );
        } else {
          parts.push("Không lịch");
        }
        worldSummary = parts.join(" · ");
      }
      addKvRow("Bối cảnh", worldSummary, 2);

      const facts = _nbGetNonEmptyFacts(state);
      const factList = document.createElement("ul");
      for (const fact of facts) {
        const li = document.createElement("li");
        li.textContent = fact.trim();
        factList.appendChild(li);
      }
      addKvRow(
        "Điều luôn đúng",
        facts.length > 0
          ? _nbMsg("wz_facts_count", { k: facts.length }).title
          : _nbMsg("wz_facts_none").title,
        2,
        facts.length > 0 ? factList : null
      );

      let styleSummary = "";
      const hasOwnLen = state.chapter_length_touched && state.chapter_length_raw.trim() !== "";
      const hasOwnDens = Boolean(state.plot_density_value);
      const hasOwnStyle = state.style_note_touched && state.style_note.trim() !== "";
      if (!state.visited[3]) {
        styleSummary = _nbMsg("wz_skipped").title;
      } else if (!hasOwnLen && !hasOwnDens && !hasOwnStyle) {
        styleSummary = globalPreset
          ? _nbMsg("wz_style_shared", {
              len: _nbFormatIntVi(globalPreset.chapter_length_words || 3000),
              density: _nbDensityLabel(globalPreset.plot_density || "balanced"),
            }).title
          : _nbMsg("wz_all_default").title;
      } else {
        const parts = [];
        if (hasOwnLen) {
          const p = _nbParseIntStrict(state.chapter_length_raw);
          parts.push(
            `${p.ok && p.value !== null ? _nbFormatIntVi(p.value) : state.chapter_length_raw.trim()} từ`
          );
        } else if (globalPreset) {
          parts.push(`${_nbFormatIntVi(globalPreset.chapter_length_words || 3000)} từ (mặc định)`);
        }
        if (hasOwnDens) {
          parts.push(`mật độ ${_nbDensityLabel(state.plot_density_value)}`);
        } else if (globalPreset) {
          parts.push(`mật độ ${_nbDensityLabel(globalPreset.plot_density || "balanced")}`);
        }
        if (hasOwnStyle) {
          parts.push(_nbMsg("wz_style_own_note").title);
        }
        styleSummary = parts.join(", ");
      }
      addKvRow("Cách viết", styleSummary, 3);
      main.appendChild(dl);

      const noteP = document.createElement("p");
      noteP.className = "small wz-lead";
      noteP.textContent = _nbMsg("wz_review_note").title;
      main.appendChild(noteP);
    }

    // Thanh đáy
    const backBtn =
      state.step === 1
        ? _nbButton("btn btn-quiet", "Thôi, về tủ sách", () => navigateTo("#/shelf"))
        : _nbButton("btn", "Quay lại", () => goToStep(state.step - 1), "i-left");
    backBtn.disabled = creating;
    const rightBtns = [];
    if (state.step < 4) {
      rightBtns.push(
        state.step === 1
          ? _nbButton("btn", "Tạo ngay, phần còn lại để mặc định", () =>
              goToStep(4, { quick: true, requireTitle: true })
            )
          : _nbButton("btn btn-quiet", "Bỏ qua bước này", () => goToStep(state.step + 1))
      );
      const nextBtn = _nbButton(
        "btn btn-primary",
        `Tiếp: ${_NB_STEPS[state.step].title.toLowerCase()} `,
        () => goToStep(state.step + 1, { requireTitle: state.step === 1 })
      );
      nextBtn.appendChild(_nbIcon("i-arrow", "ic ic-sm"));
      rightBtns.push(nextBtn);
    } else if (creating) {
      const createMsg = _nbMsg("wz_creating");
      const createBtn = _nbButton("btn btn-primary", createMsg.title, () => {}, "i-refresh");
      createBtn.id = "wz-create";
      const whyEl = document.createElement("span");
      whyEl.className = "locked-why";
      whyEl.textContent = createMsg.body;
      _uiBindLockedButton(createBtn, whyEl, createMsg.body);
      const lockedWrap = document.createElement("span");
      lockedWrap.className = "locked";
      lockedWrap.append(createBtn, whyEl);
      rightBtns.push(lockedWrap);
    } else {
      const createBtn = _nbButton("btn btn-primary", "Tạo sách", () => doCreate(), "i-check");
      createBtn.id = "wz-create";
      rightBtns.push(createBtn);
    }

    wrap.append(pad, _uiRenderFootBar(backBtn, ...rightBtns));
    container.appendChild(wrap);
    wrap.querySelectorAll("textarea.autogrow").forEach(_uiAutoGrowTextarea);
  };

  // Dựng ngay để không bị trắng màn khi chờ API phụ
  render();

  const [shelfRes, presetRes] = await Promise.allSettled([
    callApi("/api/shelf", { silentError: true }),
    callApi("/api/presets", { silentError: true }),
  ]);
  if (isStale()) return;

  if (shelfRes.status === "fulfilled" && shelfRes.value) {
    existingBooks = Array.isArray(shelfRes.value.books) ? shelfRes.value.books : [];
  }
  if (presetRes.status === "fulfilled" && presetRes.value) {
    globalPreset =
      presetRes.value.effective_preset ||
      presetRes.value.effective ||
      presetRes.value.config_json ||
      null;
  }
  if (!draftResolved) return;
  if (state.step === 4) {
    _uiKeepFocus(container, render);
  } else {
    if (typeof liveHooks.step1 === "function") liveHooks.step1();
    if (typeof liveHooks.step3 === "function") liveHooks.step3();
    if (typeof liveHooks.summaries === "function") liveHooks.summaries();
    if (typeof liveHooks.nextBar === "function") liveHooks.nextBar();
  }
}
