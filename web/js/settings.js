/* ==========================================================================
   settings.js — Màn hình Cài đặt (#/settings), Ô chọn model (5.2), Hộp Kết nối AI (5.3.8)
   ========================================================================== */

const _DEFAULT_PROVIDER_NAME = "gemini";
const _DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai";
// Loại nhà cung cấp: chọn loại thì điền sẵn tên gọi và địa chỉ.
const _PROVIDER_KINDS = {
  gemini: { label: "Google Gemini", name: _DEFAULT_PROVIDER_NAME, base_url: _DEFAULT_BASE_URL },
  other: { label: "Nhà cung cấp khác (tự nhập địa chỉ)", name: "", base_url: "" },
};
const _DEFAULT_MAX_OUTPUT_TOKENS = 8192;
const _TEST_ALL_SLOW_MS = 10000;

let _settingsLoadGen = 0;

function _cdMsg(key, params) {
  if (typeof _uiGetMessage === "function") {
    return _uiGetMessage(key, params) || { title: "", body: "", button: "" };
  }
  return { title: key, body: "", button: "" };
}

function _cdIcon(id, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") {
    return _uiCreateIcon(id, cls);
  }
  const sp = document.createElement("span");
  sp.className = cls;
  return sp;
}

function _cdInfoBtn(key, label) {
  if (typeof _uiCreateInfoButton === "function") {
    return _uiCreateInfoButton(key, label);
  }
  return document.createTextNode("");
}

function _cdEl(tag, cls = "", text = "") {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text) el.textContent = text;
  return el;
}

function _cdBtn(cls, text, icon = "") {
  const btn = _cdEl("button", cls);
  btn.type = "button";
  if (icon) btn.appendChild(_cdIcon(icon));
  btn.appendChild(document.createTextNode(text));
  return btn;
}

/** Tên ô kèm nút "i". Nút nằm ngoài <label>, nên bấm vào tên thì con trỏ vào ô. */
function _cdFieldName(label, infoKey, fieldId) {
  const wrap = _cdEl("div", "f-label");
  const name = _cdEl("label", "", label);
  name.setAttribute("for", fieldId);
  wrap.appendChild(name);
  if (infoKey) wrap.appendChild(_cdInfoBtn(infoKey, label));
  return wrap;
}

/** Một mục của màn: tên mục bên trái, nội dung bên phải. */
function _cdSection(title, infoKey, ...nodes) {
  const sec = _cdEl("section", "set-sec app-sec");
  const head = _cdEl("div", "set-sec-h");
  head.appendChild(_cdEl("h2", "", title));
  if (infoKey) head.appendChild(_cdInfoBtn(infoKey, title));
  const body = _cdEl("div", "app-sec-b");
  body.append(...nodes);
  sec.append(head, body);
  return sec;
}

/** Một hàng: tên ô bên trái, ô bên phải. */
function _cdRow(nameNode, control) {
  const row = _cdEl("div", "app-row");
  row.append(nameNode, control);
  return row;
}

function _cdAddKindOptions(select) {
  for (const [value, kind] of Object.entries(_PROVIDER_KINDS)) {
    const opt = _cdEl("option", "", kind.label);
    opt.value = value;
    select.appendChild(opt);
  }
}

function _cdFormatSec(ms) {
  const sec = Math.max(0, Number(ms || 0) / 1000);
  return sec.toFixed(1).replace(".", ",");
}

function _cdFormatIntVi(num) {
  const n = Math.round(Number(num || 0));
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

function _cdFormatTail(hint) {
  const raw = String(hint || "").trim();
  if (!raw) return "";
  const cleaned = raw.replace(/^[•….\s]+/, "");
  return cleaned || raw;
}

function _cdNowHm() {
  if (typeof formatTimeVi === "function") {
    return formatTimeVi(new Date());
  }
  const d = new Date();
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function _cdRoleLabel(roleKey) {
  if (typeof _PRESET_ROLE_LABELS === "object" && _PRESET_ROLE_LABELS && _PRESET_ROLE_LABELS[roleKey]) {
    return _PRESET_ROLE_LABELS[roleKey];
  }
  return roleKey;
}

function _cdIsAuthError(err) {
  const ek = (err && err.data && err.data.error_kind) || (err && err.errorKind) || "";
  if (ek === "auth_error") return true;
  if (err && err.resolved && err.resolved.errorKind === "auth_error") return true;
  return false;
}

function _cdGetAiErrorSummary(err) {
  const ek = (err && err.data && err.data.error_kind) || (err && err.errorKind) || "";
  if (ek && typeof _uiGetMessage === "function") {
    const m = _uiGetMessage(`ai_err_${ek}`);
    if (m && m.title && m.title !== `ai_err_${ek}`) {
      // Chỉ lấy lý do: phần body dặn việc ở trang viết ("bấm Chạy tiếp"), không hợp ở màn thử kết nối.
      return m.title;
    }
  }
  if (typeof _uiGetUserErrorText === "function") {
    return _uiGetUserErrorText(err, "cd_test_fail");
  }
  return (err && (err.detail || err.message)) || "Chưa kết nối được.";
}

function _cdBuildTechDetail(err, elapsedMs) {
  const raw =
    (err && err.data && typeof err.data.detail === "string" && err.data.detail) ||
    (err && (err.rawDetail || err.detail || err.message)) ||
    "";
  const secStr = _cdFormatSec(elapsedMs);
  const parts = [];
  if (err && err.status) parts.push(`HTTP ${err.status}`);
  if (raw) parts.push(raw);
  if (elapsedMs !== undefined && elapsedMs !== null) parts.push(`${secStr} giây`);
  const joined = parts.join(" · ");
  return typeof _uiMaskTechnicalSecrets === "function"
    ? _uiMaskTechnicalSecrets(joined)
    : joined;
}

/** Khối gập "Chi tiết kỹ thuật" nhỏ, dùng trong ô kết quả của hai bảng thử model. */
function _cdTechNode(techText) {
  const det = document.createElement("details");
  det.className = "tech";
  const sum = document.createElement("summary");
  sum.textContent = "Chi tiết kỹ thuật";
  const pre = document.createElement("pre");
  pre.setAttribute("data-tech-detail", "true");
  pre.textContent = techText;
  det.appendChild(sum);
  det.appendChild(pre);
  return det;
}

function _cdFormatUsedBy(modelObj, defaultModelName) {
  const used = Array.isArray(modelObj && modelObj.used_by) ? modelObj.used_by : [];
  const isDefault = Boolean(modelObj && modelObj.name === defaultModelName);
  const parts = [];

  const globalModels = used.filter((u) => !u.book_id && u.usage === "model");
  const globalFallbacks = used.filter((u) => !u.book_id && u.usage === "fallback");
  const bookModels = used.filter((u) => Boolean(u.book_id) && u.usage === "model");
  const bookFallbacks = used.filter((u) => Boolean(u.book_id) && u.usage === "fallback");

  if (isDefault) {
    parts.push(_cdMsg("cd_used_default", { k: globalModels.length }).title);
  } else if (globalModels.length > 0) {
    parts.push(globalModels.map((u) => _cdRoleLabel(u.role)).join(", "));
  }
  if (globalFallbacks.length > 0) {
    parts.push(_cdMsg("cd_used_fallback", { roles: globalFallbacks.map((u) => _cdRoleLabel(u.role)).join(", ") }).title);
  }

  const byBook = new Map();
  for (const u of bookModels) {
    const key = String(u.book_id);
    if (!byBook.has(key)) byBook.set(key, { title: u.book_title || "", roles: [] });
    byBook.get(key).roles.push(_cdRoleLabel(u.role));
  }
  const bookEntries = Array.from(byBook.values());
  const shownBooks = bookEntries.slice(0, 2);
  for (const b of shownBooks) {
    parts.push(_cdMsg("cd_used_book", { roles: b.roles.join(", "), book: b.title }).title);
  }
  if (bookEntries.length > 2) {
    parts.push(`và ${bookEntries.length - 2} sách nữa`);
  }

  if (bookFallbacks.length > 0) {
    const fbByBook = new Map();
    for (const u of bookFallbacks) {
      const key = String(u.book_id);
      if (!fbByBook.has(key)) fbByBook.set(key, { title: u.book_title || "", roles: [] });
      fbByBook.get(key).roles.push(_cdRoleLabel(u.role));
    }
    const fbEntries = Array.from(fbByBook.values());
    for (const b of fbEntries.slice(0, 2)) {
      const roleStr = _cdMsg("cd_used_book", { roles: b.roles.join(", "), book: b.title }).title;
      parts.push(_cdMsg("cd_used_fallback", { roles: roleStr }).title);
    }
    if (fbEntries.length > 2) {
      parts.push(`và ${fbEntries.length - 2} sách nữa`);
    }
  }

  if (parts.length === 0) {
    return _cdMsg("cd_used_none").title;
  }
  return parts.join("; ");
}

/**
 * Thành phần dùng chung (5.2): ô nhập tên model kèm nút lấy danh sách và lọc.
 */
function _createModelPickerField({
  id = "model-picker-input",
  label = "Tên model",
  infoKey = "cd_model",
  initialValue = "",
  readOnly = false,
  existingModels = [],
  markExisting = false,
  getProviderParams = () => ({ name: "", base_url: "", api_key: "", has_key: false }),
  onChange = null,
} = {}) {
  const wrap = document.createElement("div");
  wrap.className = "field model-picker-wrap";

  wrap.appendChild(_cdFieldName(label, infoKey, id));

  const input = document.createElement("input");
  input.type = "text";
  input.id = id;
  input.className = "input";
  input.autocomplete = "off";
  input.setAttribute("spellcheck", "false");
  input.placeholder = "Ví dụ: gemini-2.5-flash";
  input.value = initialValue || "";
  if (readOnly) {
    input.readOnly = true;
    input.disabled = true;
  }
  wrap.appendChild(input);

  const actionsRow = document.createElement("div");
  actionsRow.className = "model-picker-actions";

  const fetchBtn = document.createElement("button");
  fetchBtn.type = "button";
  fetchBtn.className = "btn btn-sm";
  fetchBtn.appendChild(_cdIcon("i-refresh", "ic ic-sm"));
  fetchBtn.appendChild(document.createTextNode(_cdMsg("cd_list_get").title));

  const whyEl = document.createElement("span");
  whyEl.className = "small muted";
  actionsRow.appendChild(fetchBtn);
  actionsRow.appendChild(whyEl);

  const statusSlot = document.createElement("div");
  const listBox = document.createElement("div");
  listBox.className = "model-picker-list";
  listBox.setAttribute("role", "listbox");
  listBox.hidden = true;

  if (!readOnly) {
    wrap.appendChild(actionsRow);
    wrap.appendChild(statusSlot);
    wrap.appendChild(listBox);
  } else {
    const fixedNote = document.createElement("div");
    fixedNote.className = "small muted";
    fixedNote.textContent = _cdMsg("cd_model_name_fixed").title;
    wrap.appendChild(fixedNote);
  }

  let listGen = 0;
  let allModelNames = null;
  let filteredNames = [];
  let activeIndex = -1;
  let isLoading = false;
  const existingSet = new Set(existingModels || []);

  const syncFetchBtnState = () => {
    if (readOnly) return;
    const p = getProviderParams() || {};
    const ready = Boolean(String(p.base_url || "").trim() && (String(p.api_key || "").trim() || p.has_key));
    if (!ready) {
      fetchBtn.setAttribute("aria-disabled", "true");
      if (!whyEl.id) whyEl.id = `mp-why-${id}`;
      fetchBtn.setAttribute("aria-describedby", whyEl.id);
      whyEl.textContent = _cdMsg("cd_list_need_key").title;
    } else {
      fetchBtn.removeAttribute("aria-disabled");
      fetchBtn.removeAttribute("aria-describedby");
      whyEl.textContent = "";
    }
  };

  const renderFilteredList = () => {
    const keepScroll = listBox.scrollTop;
    listBox.replaceChildren();
    if (!Array.isArray(allModelNames)) {
      listBox.hidden = true;
      return;
    }
    if (allModelNames.length === 0) {
      listBox.hidden = true;
      return;
    }
    const q = input.value.trim().toLowerCase();
    filteredNames = q
      ? allModelNames.filter((n) => String(n).toLowerCase().includes(q))
      : allModelNames.slice();

    filteredNames = filteredNames.slice(0, 400);
    if (activeIndex >= filteredNames.length) activeIndex = filteredNames.length - 1;

    if (filteredNames.length === 0) {
      listBox.hidden = true;
      const nm = _cdMsg("cd_list_no_match");
      statusSlot.replaceChildren();
      const p = document.createElement("div");
      p.className = "small muted";
      p.textContent = nm.title;
      statusSlot.appendChild(p);
      return;
    }

    const readyMsg = _cdMsg("cd_list_ready", { k: allModelNames.length });
    statusSlot.replaceChildren();
    const infoEl = document.createElement("div");
    infoEl.className = "small";
    infoEl.textContent = `${readyMsg.title} ${readyMsg.body}`.trim();
    statusSlot.appendChild(infoEl);

    const frag = document.createDocumentFragment();
    for (let i = 0; i < filteredNames.length; i += 1) {
      const mName = filteredNames[i];
      const already = markExisting && existingSet.has(mName);
      const optBtn = document.createElement("button");
      optBtn.type = "button";
      optBtn.className = `combo-opt model-picker-opt${already ? " is-added" : ""}${i === activeIndex ? " is-active" : ""}`;
      optBtn.setAttribute("role", "option");
      optBtn.setAttribute("aria-selected", i === activeIndex ? "true" : "false");

      const nameSpan = document.createElement("span");
      nameSpan.textContent = mName;
      optBtn.appendChild(nameSpan);

      if (already) {
        const tagSpan = document.createElement("span");
        tagSpan.className = "model-picker-added-tag";
        tagSpan.textContent = "Đã thêm";
        optBtn.appendChild(tagSpan);
      }

      optBtn.addEventListener("click", () => {
        input.value = mName;
        activeIndex = i;
        if (typeof onChange === "function") onChange(mName);
        renderFilteredList();
        input.focus();
      });
      frag.appendChild(optBtn);
    }
    listBox.appendChild(frag);
    listBox.hidden = false;
    listBox.scrollTop = keepScroll;
  };

  // Dòng đang chọn bằng phím mũi tên luôn nằm trong khung nhìn.
  const showActiveOption = () => {
    const opt = listBox.children[activeIndex];
    if (opt) opt.scrollIntoView({ block: "nearest" });
  };

  const resetList = () => {
    listGen += 1;
    isLoading = false;
    fetchBtn.disabled = false;
    allModelNames = null;
    filteredNames = [];
    activeIndex = -1;
    statusSlot.replaceChildren();
    listBox.replaceChildren();
    listBox.hidden = true;
    syncFetchBtnState();
  };

  const fetchList = async () => {
    if (readOnly) return;
    syncFetchBtnState();
    const p = getProviderParams() || {};
    const ready = Boolean(String(p.base_url || "").trim() && (String(p.api_key || "").trim() || p.has_key));
    if (!ready) {
      if (typeof _uiPulseLockedReason === "function") _uiPulseLockedReason(whyEl);
      return;
    }
    const myGen = ++listGen;
    isLoading = true;
    fetchBtn.disabled = true;
    statusSlot.replaceChildren();
    const loadEl = document.createElement("div");
    loadEl.className = "small";
    loadEl.setAttribute("role", "status");
    loadEl.textContent = _cdMsg("cd_list_loading").title;
    statusSlot.appendChild(loadEl);
    listBox.hidden = true;

    try {
      const res = await callApi("/api/providers/list_models", {
        method: "POST",
        body: {
          name: String(p.name || "").trim(),
          base_url: String(p.base_url || "").trim(),
          api_key: String(p.api_key || ""),
        },
        silentError: true,
      });
      if (myGen !== listGen) return;
      const names = res && Array.isArray(res.model_names) ? res.model_names : [];
      allModelNames = names;
      activeIndex = -1;
      if (names.length === 0) {
        statusSlot.replaceChildren();
        const em = _cdMsg("cd_list_empty");
        const pEl = document.createElement("div");
        pEl.className = "small";
        pEl.textContent = `${em.title} ${em.body}`.trim();
        statusSlot.appendChild(pEl);
        listBox.hidden = true;
      } else {
        renderFilteredList();
      }
    } catch (err) {
      if (myGen !== listGen) return;
      allModelNames = null;
      listBox.hidden = true;
      const failMsg = _cdMsg("cd_model_list_fail", { name: p.name || "nhà cung cấp AI" });
      statusSlot.replaceChildren();
      if (typeof _uiRenderMessage === "function") {
        statusSlot.appendChild(
          _uiRenderMessage({
            kind: "warn",
            title: failMsg.title,
            body: failMsg.body,
            buttonLabel: failMsg.button || "Thử lại",
            onButton: () => fetchList(),
            technicalDetail: _cdBuildTechDetail(err, null),
          })
        );
      } else {
        const div = document.createElement("div");
        div.className = "small";
        div.textContent = failMsg.title;
        statusSlot.appendChild(div);
      }
    } finally {
      if (myGen === listGen) {
        isLoading = false;
        fetchBtn.disabled = false;
      }
    }
  };

  if (!readOnly) {
    fetchBtn.addEventListener("click", () => {
      if (fetchBtn.getAttribute("aria-disabled") === "true") {
        if (typeof _uiPulseLockedReason === "function") _uiPulseLockedReason(whyEl);
        return;
      }
      if (isLoading) return;
      fetchList();
    });

    input.addEventListener("input", () => {
      activeIndex = -1;
      if (Array.isArray(allModelNames) && allModelNames.length > 0) {
        renderFilteredList();
      }
      if (typeof onChange === "function") onChange(input.value);
    });

    input.addEventListener("keydown", (ev) => {
      if (!Array.isArray(allModelNames) || filteredNames.length === 0 || listBox.hidden) {
        return;
      }
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        activeIndex = activeIndex < filteredNames.length - 1 ? activeIndex + 1 : 0;
        renderFilteredList();
        showActiveOption();
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        activeIndex = activeIndex > 0 ? activeIndex - 1 : filteredNames.length - 1;
        renderFilteredList();
        showActiveOption();
      } else if (ev.key === "Enter" && activeIndex >= 0 && activeIndex < filteredNames.length) {
        ev.preventDefault();
        const picked = filteredNames[activeIndex];
        input.value = picked;
        if (typeof onChange === "function") onChange(picked);
        renderFilteredList();
      }
    });

    syncFetchBtnState();
  }

  return { wrap, input, fetchBtn, fetchList, resetList, syncFetchBtnState, listBox, statusSlot };
}

/**
 * Hàm dùng chung (5.3.7 & 5.6.3): thử lần lượt danh sách model (mỗi model một lần), báo dần từng dòng.
 */
async function _runTestModelsSequential({
  models = [],
  shouldStop = () => false,
  onProgress = () => {},
} = {}) {
  const unique = [];
  const seen = new Set();
  for (const m of models || []) {
    const clean = String(m || "").trim();
    if (!clean || seen.has(clean)) continue;
    seen.add(clean);
    unique.push(clean);
  }
  const results = [];
  for (const modelName of unique) {
    if (shouldStop()) break;
    const row = {
      model: modelName,
      status: "testing",
      elapsed_ms: 0,
      error: null,
      reason: "",
      slow: false,
    };
    results.push(row);
    onProgress(results.slice(), row);

    const startedAt = Date.now();
    try {
      const res = await callApi("/api/providers/check_connection", {
        method: "POST",
        body: { model: modelName },
        silentError: true,
      });
      if (shouldStop()) break;
      const elapsed = res && typeof res.elapsed_ms === "number" ? res.elapsed_ms : Date.now() - startedAt;
      row.elapsed_ms = elapsed;
      row.slow = elapsed >= _TEST_ALL_SLOW_MS;
      row.status = row.slow ? "slow" : "ok";
    } catch (err) {
      if (shouldStop()) break;
      row.elapsed_ms = Date.now() - startedAt;
      row.status = "error";
      row.error = err;
      row.reason = _cdIsAuthError(err) ? _cdMsg("cd_key_rejected").title : _cdGetAiErrorSummary(err);
      row.tech = _cdBuildTechDetail(err, row.elapsed_ms);
    }
    onProgress(results.slice(), row);
  }
  return results;
}

/**
 * Hộp thoại Kết nối AI dùng riêng (5.3.8), để 8b.9c gọi lại từ trang Bắt đầu.
 */
function openQuickAiDialog({ trigger = null, onSaved = null } = {}) {
  const body = document.createElement("div");
  body.className = "card-b-stack-sm";

  const intro = document.createElement("p");
  intro.className = "small";
  intro.textContent = _cdMsg("qa_intro").title;
  body.appendChild(intro);

  // Chọn loại nhà cung cấp
  const kindWrap = document.createElement("div");
  kindWrap.className = "field";
  const kindLbl = _cdFieldName("Nhà cung cấp", "cd_kind", "qa-prov");
  const kindSel = document.createElement("select");
  kindSel.id = "qa-prov";
  kindSel.className = "select";
  _cdAddKindOptions(kindSel);
  kindWrap.appendChild(kindLbl);
  kindSel.value = "gemini";
  kindWrap.appendChild(kindSel);
  body.appendChild(kindWrap);

  // Ô Tên gọi và Địa chỉ khi chọn Nhà cung cấp khác
  const customWrap = document.createElement("div");
  customWrap.className = "card-b-stack-sm";
  customWrap.hidden = true;

  const nameWrap = document.createElement("div");
  nameWrap.className = "field";
  const nameLbl = _cdFieldName("Tên gọi", "cd_name", "qa-name");
  const nameInp = document.createElement("input");
  nameInp.id = "qa-name";
  nameInp.className = "input";
  nameInp.type = "text";
  nameInp.value = "";
  nameWrap.appendChild(nameLbl);
  nameWrap.appendChild(nameInp);

  const urlWrap = document.createElement("div");
  urlWrap.className = "field";
  const urlLbl = _cdFieldName("Địa chỉ", "cd_url", "qa-url");
  const urlInp = document.createElement("input");
  urlInp.id = "qa-url";
  urlInp.className = "input";
  urlInp.type = "text";
  urlInp.value = "";
  urlWrap.appendChild(urlLbl);
  urlWrap.appendChild(urlInp);

  customWrap.appendChild(nameWrap);
  customWrap.appendChild(urlWrap);
  body.appendChild(customWrap);

  // Ô Khóa API
  const keyWrap = document.createElement("div");
  keyWrap.className = "field";
  const keyLbl = _cdFieldName("Khóa API", "cd_key", "qa-key");
  const keyInp = document.createElement("input");
  keyInp.id = "qa-key";
  keyInp.className = "input";
  keyInp.type = "password";
  keyInp.autocomplete = "off";
  keyInp.placeholder = "Dán khóa API vào đây";
  keyWrap.appendChild(keyLbl);
  keyWrap.appendChild(keyInp);
  body.appendChild(keyWrap);

  const getDraftParams = () => ({
    name: kindSel.value === "gemini" ? _DEFAULT_PROVIDER_NAME : nameInp.value.trim(),
    base_url: kindSel.value === "gemini" ? _DEFAULT_BASE_URL : urlInp.value.trim(),
    api_key: keyInp.value,
    has_key: false,
  });

  const modelPicker = _createModelPickerField({
    id: "qa-model",
    label: "Model",
    infoKey: "cd_model",
    initialValue: "gemini-2.5-flash",
    getProviderParams: getDraftParams,
    onChange: () => markEdited(),
  });
  body.appendChild(modelPicker.wrap);

  const resSlot = document.createElement("div");
  body.appendChild(resSlot);

  let previousKind = kindSel.value || "gemini";
  const modelDrafts = { gemini: "gemini-2.5-flash", other: "" };
  const syncKind = () => {
    modelDrafts[previousKind] = modelPicker.input.value;
    previousKind = kindSel.value;
    customWrap.hidden = previousKind === "gemini";
    modelPicker.input.value = modelDrafts[previousKind];
    modelPicker.resetList();
  };
  let busy = false;
  let closed = false;
  let done = false;
  let doneBtn = null;
  let timerId = null;
  let editGen = 0;

  // Sửa ô nào sau khi đã thử xong thì nút "Xong" trở lại thành "Thử và lưu".
  const markEdited = () => {
    editGen += 1;
    stopTimer();
    if (done) {
      done = false;
      doneBtn.textContent = "Thử và lưu";
    }
    resSlot.replaceChildren();
  };
  kindSel.addEventListener("change", () => {
    syncKind();
    markEdited();
  });
  for (const inp of [nameInp, urlInp, keyInp]) {
    inp.addEventListener("input", () => {
      // Danh sách (và phản hồi đang chờ) thuộc giá trị cũ của ô nên bỏ đi.
      modelPicker.resetList();
      markEdited();
    });
  }

  const stopTimer = () => {
    if (timerId !== null) {
      clearInterval(timerId);
      timerId = null;
    }
  };

  /* Đang gõ dở mà lùi trang, nhấn Esc hay bấm ra ngoài thì hỏi trước. Lưu rồi thì khỏi hỏi. */
  let savedKey = "";
  const hasTyped = () => {
    const other = kindSel.value !== "gemini";
    return (
      keyInp.value.trim() !== savedKey ||
      (other && Boolean(nameInp.value.trim() || urlInp.value.trim()) && !savedKey)
    );
  };
  const confirmLeave = async () =>
    closed ||
    !hasTyped() ||
    _uiConfirmLeave({ title: "Bỏ phần kết nối AI đang điền?", body: "Khóa API và các ô bạn vừa gõ chưa được lưu." });
  const guardBefore = _beforeLeaveGuard;
  const guard = async (nextHash) => {
    if (!(await confirmLeave())) return false;
    return guardBefore ? guardBefore(nextHash) : true;
  };
  const endDialog = () => {
    closed = true;
    stopTimer();
    if (_beforeLeaveGuard === guard) setBeforeLeaveGuard(guardBefore);
  };

  let dlgRef = null;
  const doSaveAndTest = async (saveBtn) => {
    if (busy || closed) return;
    if (done) {
      endDialog();
      _uiCloseDialog(true);
      return;
    }
    resSlot.replaceChildren();
    const p = getDraftParams();
    if (!p.api_key.trim()) {
      const m = _cdMsg("qa_no_key");
      resSlot.appendChild(_uiRenderMessage({ kind: "err", title: m.title, body: m.body }));
      keyInp.focus();
      return;
    }
    const chosenModel = modelPicker.input.value.trim();
    const myEditGen = editGen;
    busy = true;
    saveBtn.disabled = true;
    const waitStart = Date.now();
    const showTesting = () => {
      const sec = Math.floor((Date.now() - waitStart) / 1000);
      resSlot.replaceChildren();
      const line = document.createElement("div");
      line.className = "test-line";
      line.setAttribute("role", "status");
      line.appendChild(_cdIcon("i-refresh", "ic ic-sm"));
      const sp = document.createElement("span");
      sp.textContent = _cdMsg("qa_testing", { s: sec }).title;
      line.appendChild(sp);
      resSlot.appendChild(line);
    };
    showTesting();
    timerId = setInterval(showTesting, 1000);

    try {
      await callApi("/api/providers", {
        method: "PUT",
        body: {
          name: p.name,
          base_url: p.base_url,
          api_key: p.api_key,
          chat_model: chosenModel,
          max_output_tokens: _DEFAULT_MAX_OUTPUT_TOKENS,
        },
        silentError: true,
      });
    } catch (saveErr) {
      stopTimer();
      busy = false;
      saveBtn.disabled = false;
      if (closed || myEditGen !== editGen) return;
      resSlot.replaceChildren();
      resSlot.appendChild(
        _uiRenderMessage({
          kind: "err",
          title: typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(saveErr, "cd_config_save_failed") : "Chưa lưu được kết nối AI.",
          technicalDetail: _cdBuildTechDetail(saveErr, Date.now() - waitStart),
        })
      );
      return;
    }

    savedKey = p.api_key.trim();
    // Hộp đã đóng giữa chừng: file đã lưu rồi nên màn vẫn phải cập nhật.
    if (closed || myEditGen !== editGen) {
      stopTimer();
      busy = false;
      saveBtn.disabled = false;
      if (typeof onSaved === "function") {
        onSaved({
          saved: true,
          tested: false,
          ok: false,
          providerName: p.name,
          model: chosenModel,
        });
      }
      return;
    }

    try {
      const checkRes = await callApi("/api/providers/check_connection", {
        method: "POST",
        body: { model: chosenModel },
        silentError: true,
      });
      stopTimer();
      busy = false;
      saveBtn.disabled = false;
      const checkedModel = (checkRes && checkRes.model) || chosenModel;
      const stillOpen = !closed && myEditGen === editGen;
      if (typeof onSaved === "function") {
        onSaved({
          saved: true,
          tested: stillOpen,
          ok: stillOpen,
          providerName: p.name,
          model: checkedModel,
          checkedAt: stillOpen ? new Date() : null,
        });
      }
      if (!stillOpen) return;
      const okMsg = _cdMsg("qa_ok", {
        model: checkedModel,
        sec: _cdFormatSec((checkRes && checkRes.elapsed_ms) || Date.now() - waitStart),
      });
      resSlot.replaceChildren();
      resSlot.appendChild(_uiRenderMessage({ kind: "ok", title: okMsg.title }));
      saveBtn.textContent = okMsg.button || "Xong";
      done = true;
      doneBtn = saveBtn;
    } catch (testErr) {
      stopTimer();
      busy = false;
      saveBtn.disabled = false;
      const stillOpen = !closed && myEditGen === editGen;
      if (typeof onSaved === "function") {
        onSaved({
          saved: true,
          tested: stillOpen,
          ok: false,
          providerName: p.name,
          model: chosenModel,
          checkedAt: stillOpen ? new Date() : null,
        });
      }
      if (!stillOpen) return;
      const failMsg = _cdMsg("qa_fail");
      const reason = _cdIsAuthError(testErr) ? _cdMsg("cd_key_rejected").title : _cdGetAiErrorSummary(testErr);
      resSlot.replaceChildren();
      resSlot.appendChild(
        _uiRenderMessage({
          kind: "warn",
          title: failMsg.title,
          body: `${failMsg.body} ${reason}`.trim(),
          technicalDetail: _cdBuildTechDetail(testErr, Date.now() - waitStart),
        })
      );
    }
  };

  if (typeof _uiOpenDialog === "function") {
    dlgRef = _uiOpenDialog({
      title: "Kết nối AI",
      infoKey: "cd_provider",
      bodyNode: body,
      trigger,
      onCancel: endDialog,
      onRequestClose: async () => {
        if (await confirmLeave()) _uiCloseDialog(true, true);
      },
      actions: [
        {
          label: "Thôi",
          onClick: () => {
            endDialog();
            _uiCloseDialog(true);
          },
        },
        {
          label: "Thử và lưu",
          primary: true,
          onClick: (btn) => doSaveAndTest(btn),
        },
      ],
    });
    setBeforeLeaveGuard(guard);
  }
  return dlgRef;
}

async function renderSettingsScreen(container) {
  const myGen = ++_settingsLoadGen;
  const routeToken = typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;
  const isStale = () =>
    myGen !== _settingsLoadGen ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken);

  updateTopbar({
    visible: true,
    title: "Cài đặt",
    backHash: null,
  });

  container.replaceChildren();
  if (typeof _uiRenderSkeleton === "function") {
    container.appendChild(_uiRenderSkeleton(4));
  }

  let providerData = null;
  try {
    providerData = await callApi("/api/providers", { silentError: true });
  } catch (e) {
    if (isStale()) return;
    if (e && e.status === 409) {
      const errCode = (e.data && e.data.code) || e.code || "";
      providerData = {
        configured: false,
        configBroken: errCode === "cd_config_broken",
        configTech: _cdBuildTechDetail(e, null),
        providers: [],
        models: [],
      };
    } else {
      const pad = _cdEl("div", "pad app-pad");
      pad.appendChild(
        _uiRenderMessage({
          kind: "err",
          title: "Chưa tải được phần Cài đặt.",
          body: typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(e, "er_unknown") : "",
          buttonLabel: "Tải lại",
          onButton: async () => {
            await renderSettingsScreen(container);
            _uiRestoreFocus(container.querySelector("button"));
          },
        })
      );
      container.replaceChildren(pad);
      return;
    }
  }
  if (isStale()) return;
  if (typeof _rememberRailMode === "function") _rememberRailMode();

  // Trạng thái trong phiên màn Cài đặt
  const state = {
    configured: Boolean(providerData && providerData.configured),
    providers: Array.isArray(providerData && providerData.providers) ? providerData.providers.slice() : [],
    models: Array.isArray(providerData && providerData.models) ? providerData.models.slice() : [],
    chatModel: (providerData && providerData.chat_model) || "",
    // File cấu hình đọc không được: chỉ báo lỗi, không mời kết nối (kết nối lại sẽ ghi đè file).
    configBroken: Boolean(providerData && providerData.configBroken),
    configTech: (providerData && providerData.configTech) || "",
    savedAt: _cdNowHm(),
    openProviders: new Set(),
    newProviderDraft: null, // có giá trị là đang thêm nhà cung cấp
    providerDrafts: new Map(),
    providerTests: new Map(),
    savingProviders: new Set(),
    providerSaveErrors: new Map(),
    removing: new Set(),
    savingDefault: "",
    unusedOpen: false,
    testAllTime: "",
    testAllResults: [],
    testAllRunning: false,
    testAllRunGen: 0,
  };

  // Fallback khi dữ liệu cũ chưa có mảng providers/models
  if (state.configured && state.providers.length === 0 && providerData && providerData.name) {
    state.providers = [
      {
        name: providerData.name,
        base_url: providerData.base_url || "",
        api_key_hint: providerData.api_key_hint || "",
      },
    ];
  }

  const getDraftForProvider = (p) => {
    if (!state.providerDrafts.has(p.name)) {
      state.providerDrafts.set(p.name, {
        name: p.name,
        base_url: p.base_url || "",
        api_key: "",
      });
    }
    return state.providerDrafts.get(p.name);
  };

  const isProviderDirty = (p) => {
    const d = state.providerDrafts.get(p.name);
    if (!d) return false;
    return (
      d.name.trim() !== p.name ||
      d.base_url.trim() !== (p.base_url || "") ||
      d.api_key !== ""
    );
  };

  // Đã có nhà tên gemini thì mở sẵn loại tự nhập, khỏi điền một tên bị trùng.
  const createNewDraft = () => {
    const kind = state.providers.some((p) => p.name === _DEFAULT_PROVIDER_NAME) ? "other" : "gemini";
    const { name, base_url } = _PROVIDER_KINDS[kind];
    return { kind, name, base_url, api_key: "", otherKinds: {} };
  };

  // Chữ app điền sẵn theo loại không tính là chữ người dùng gõ.
  const isNewProviderDirty = () => {
    const d = state.newProviderDraft;
    if (!d) return false;
    const typed = { ...d.otherKinds, [d.kind]: d };
    return (
      d.api_key !== "" ||
      Object.entries(typed).some(
        ([kind, v]) =>
          v.name.trim() !== _PROVIDER_KINDS[kind].name || v.base_url.trim() !== _PROVIDER_KINDS[kind].base_url
      )
    );
  };

  const isAnyProviderDirty = () =>
    isNewProviderDirty() || state.providers.some((p) => isProviderDirty(p));

  // Nhận bản vừa lưu của máy chủ. Bản nháp còn chữ chưa lưu của nhà cung cấp khác được giữ nguyên;
  // chỉ bỏ nháp của nhà vừa xong việc (doneName) và các nháp không có gì khác bản đã lưu.
  const applyServerPayload = (res, doneName = null) => {
    for (const p of state.providers) {
      if (p.name === doneName || (!state.savingProviders.has(p.name) && !isProviderDirty(p))) state.providerDrafts.delete(p.name);
    }
    state.configBroken = false;
    state.configured = Boolean(res && res.configured);
    state.providers = Array.isArray(res && res.providers) ? res.providers.slice() : [];
    state.models = Array.isArray(res && res.models) ? res.models.slice() : [];
    state.chatModel = (res && res.chat_model) || "";
    state.savedAt = _cdNowHm();
  };

  // Chữ gõ thêm trong lúc chờ lưu thì giữ lại làm bản nháp mới.
  const keepTypedDuringSave = (draft, sent, savedName) => {
    const typedMore =
      draft.name.trim() !== sent.name ||
      draft.base_url.trim() !== sent.base_url ||
      draft.api_key !== sent.api_key;
    if (!typedMore) return;
    state.providerDrafts.set(savedName, {
      name: draft.name,
      base_url: draft.base_url,
      api_key: draft.api_key === sent.api_key ? "" : draft.api_key,
    });
  };

  const stopTest = (info) => {
    info.gen = (info.gen || 0) + 1;
    if (info.timerId !== null && info.timerId !== undefined) clearInterval(info.timerId);
    info.timerId = null;
  };

  // Kết quả thử chỉ còn đúng khi giá trị vừa lưu chính là giá trị đã thử.
  const carryTestAfterSave = (fromKey, toKey, sent) => {
    const info = state.providerTests.get(fromKey);
    if (!info) return;
    state.providerTests.delete(fromKey);
    const sameValues =
      info.tested.base_url === sent.base_url && info.tested.api_key === sent.api_key;
    if (!sameValues || info.status === "changed" || info.status === "cancelled") {
      stopTest(info);
      return;
    }
    if (info.status === "ok_unsaved") info.status = "ok";
    info.key = toKey;
    info.tested = { base_url: sent.base_url, api_key: "" };
    state.providerTests.set(toKey, info);
  };

  const dropProviderState = (key) => {
    const info = state.providerTests.get(key);
    if (info) stopTest(info);
    state.providerTests.delete(key);
    state.providerSaveErrors.delete(key);
  };

  // Phần đang nhìn thấy của từng dòng nhà cung cấp, để cập nhật mà không dựng lại ô đang gõ.
  const rowUi = new Map();
  const refreshProviderTest = (key) => {
    const ui = rowUi.get(key);
    if (!ui) return;
    ui.renderTestStatus();
    ui.renderSummary();
  };

  const cancelAllProviderTimers = () => {
    for (const info of state.providerTests.values()) {
      if (info.status === "testing") {
        stopTest(info);
        info.status = "idle";
      }
    }
  };

  const cancelTestAll = () => {
    state.testAllRunGen += 1;
    state.testAllRunning = false;
  };

  const getProviderLabel = (key) =>
    key === "__new__" ? (state.newProviderDraft && state.newProviderDraft.name) || "nhà cung cấp mới" : key;

  const computeNextStateAndParams = () => {
    const firstWith = (status) => {
      for (const [key, info] of state.providerTests.entries()) if (info.status === status) return key;
      return null;
    };
    const testingKey = firstWith("testing");
    const rejectedKey = firstWith("key_rejected");
    const failedKey = firstWith("fail");
    const shownKey = testingKey || rejectedKey || failedKey;
    const failedAll = state.testAllResults.find((r) => r.status === "error");
    return {
      // Đang thêm nhà cung cấp mà không có việc nào gấp hơn
      isAdding: Boolean(state.newProviderDraft) && !shownKey,
      ruleState: {
        no_provider: !state.configured && state.providers.length === 0 && !state.configBroken,
        testing: Boolean(testingKey),
        key_rejected: Boolean(rejectedKey),
        test_failed: Boolean(failedKey),
        test_all_failed: Boolean(failedAll),
        nothing: true,
      },
      params: {
        name: shownKey ? getProviderLabel(shownKey) : "",
        model: failedAll ? failedAll.model : "",
      },
      failedKey,
    };
  };

  // Khung của màn: đầu màn, Việc tiếp theo, rồi các mục
  const pageWrap = _cdEl("div", "ca-screen");
  const headSlot = document.createElement("div");
  const nextSlot = document.createElement("div");
  const pad = _cdEl("div", "pad app-pad");
  const aiWrap = document.createElement("div"); // hai mục Kết nối AI và Model
  pad.appendChild(aiWrap);

  // ==================== GIAO DIỆN ====================
  const radioGroup = _cdEl("div", "seg theme-choice");
  radioGroup.setAttribute("role", "radiogroup");
  radioGroup.setAttribute("aria-labelledby", "theme-radiogroup-label");

  const themeName = _cdEl("div", "f-label");
  const themeLbl = _cdEl("span", "set-pick", "Phông");
  themeLbl.id = "theme-radiogroup-label";
  themeLbl.addEventListener("click", () => themeButtons.find((b) => b.tabIndex === 0)?.focus());
  themeName.append(themeLbl, _cdInfoBtn("cd_theme", "Phông"));

  const themeNoteEl = _cdEl("p", "note-s");

  const themeButtons = [];
  const syncThemeNote = () => {
    const isSystem = getAppTheme() === "system";
    const resolved = resolveAppTheme("system");
    themeNoteEl.textContent = isSystem
      ? _cdMsg("cd_theme_system", {
          mode: resolved === "dark" ? "tối" : "sáng",
          theme: resolved === "dark" ? "Sơn mài" : "Giấy dó",
        }).title
      : "";
    themeNoteEl.hidden = !isSystem;
  };
  const updateThemeSelection = (selectedId, focusSelected = false) => {
    for (const btn of themeButtons) {
      const isSelected = btn.dataset.themeId === selectedId;
      btn.setAttribute("aria-checked", isSelected ? "true" : "false");
      btn.setAttribute("aria-pressed", isSelected ? "true" : "false");
      btn.tabIndex = isSelected ? 0 : -1;
      if (focusSelected && isSelected) btn.focus();
    }
    syncThemeNote();
  };

  for (let i = 0; i < APP_THEMES.length; i += 1) {
    const t = APP_THEMES[i];
    const themeBtn = document.createElement("button");
    themeBtn.type = "button";
    themeBtn.setAttribute("role", "radio");
    themeBtn.dataset.themeId = t.id;
    themeBtn.textContent = t.label;
    themeBtn.setAttribute("aria-label", t.label);
    themeBtn.addEventListener("click", (ev) => {
      const originCoords = ev.detail > 0 ? { x: ev.clientX, y: ev.clientY } : {};
      const applied = setAppTheme(t.id, originCoords);
      updateThemeSelection(applied, false);
    });
    themeBtn.addEventListener("keydown", (ev) => {
      let nextIdx = -1;
      if (ev.key === "ArrowRight" || ev.key === "ArrowDown") {
        ev.preventDefault();
        nextIdx = (i + 1) % APP_THEMES.length;
      } else if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") {
        ev.preventDefault();
        nextIdx = (i - 1 + APP_THEMES.length) % APP_THEMES.length;
      } else if (ev.key === " " || ev.key === "Enter") {
        ev.preventDefault();
        const applied = setAppTheme(t.id, {});
        updateThemeSelection(applied, false);
        return;
      }
      if (nextIdx >= 0) {
        const applied = setAppTheme(APP_THEMES[nextIdx].id, {});
        updateThemeSelection(applied, true);
      }
    });
    themeButtons.push(themeBtn);
    radioGroup.appendChild(themeBtn);
  }
  updateThemeSelection(getAppTheme(), false);

  if (window.matchMedia) {
    const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
    const syncSystemChoice = () => {
      if (!radioGroup.isConnected) {
        if (typeof mediaQuery.removeEventListener === "function") {
          mediaQuery.removeEventListener("change", syncSystemChoice);
        } else if (typeof mediaQuery.removeListener === "function") {
          mediaQuery.removeListener(syncSystemChoice);
        }
        return;
      }
      syncThemeNote();
    };
    if (typeof mediaQuery.addEventListener === "function") {
      mediaQuery.addEventListener("change", syncSystemChoice);
    } else if (typeof mediaQuery.addListener === "function") {
      mediaQuery.addListener(syncSystemChoice);
    }
  }

  const motionLabel = "Hiệu ứng chuyển động";
  const motionBtn = _uiRenderSwitch({
    checked: getAppMotion() === "on",
    onChange: (next) => {
      setAppMotion(next ? "on" : "off");
    },
  });
  motionBtn.id = "settings-motion-switch";
  motionBtn.setAttribute("aria-label", motionLabel);

  pad.appendChild(
    _cdSection(
      "Giao diện",
      "",
      _cdRow(themeName, radioGroup),
      themeNoteEl,
      _cdRow(_cdFieldName(motionLabel, "cd_motion", motionBtn.id), motionBtn)
    )
  );

  // ==================== THÔNG BÁO ====================
  const notifyMsgSlot = document.createElement("div");

  const hasNotificationApi =
    typeof window !== "undefined" && typeof window.Notification !== "undefined";
  const savedNotifyPref =
    typeof localStorage !== "undefined" &&
    localStorage.getItem("novelapp_notify_waiting") === "on";
  const initialNotifyChecked =
    savedNotifyPref &&
    hasNotificationApi &&
    window.Notification.permission === "granted";
  if (savedNotifyPref && !initialNotifyChecked && typeof localStorage !== "undefined") {
    localStorage.setItem("novelapp_notify_waiting", "off");
  }

  const showNotifyStatus = (msgKey) => {
    notifyMsgSlot.replaceChildren();
    notifyMsgSlot.className = "cd-err-gap";
    const m = _cdMsg(msgKey);
    notifyMsgSlot.appendChild(_uiRenderMessage({ kind: "warn", title: m.title, body: m.body }));
  };
  const clearNotifyStatus = () => {
    notifyMsgSlot.replaceChildren();
    notifyMsgSlot.className = "";
  };

  const resetSwitchOff = () => {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem("novelapp_notify_waiting", "off");
    }
    notifySwitchBtn.setAttribute("aria-checked", "false");
    const st = notifySwitchBtn.querySelector(".state");
    if (st) st.textContent = "Tắt";
  };

  const notifyLabel = "Báo ra màn hình khi máy dừng chờ bạn";
  let notifyToggling = false;
  const notifySwitchBtn = _uiRenderSwitch({
    checked: initialNotifyChecked,
    onChange: async (next) => {
      if (notifyToggling) return;
      if (!next) {
        if (typeof localStorage !== "undefined") {
          localStorage.setItem("novelapp_notify_waiting", "off");
        }
        clearNotifyStatus();
        return;
      }
      notifyToggling = true;
      try {
        if (!hasNotificationApi) {
          resetSwitchOff();
          showNotifyStatus("cd_notify_unsupported");
          return;
        }
        if (window.Notification.permission === "denied") {
          resetSwitchOff();
          showNotifyStatus("cd_notify_denied");
          return;
        }
        if (window.Notification.permission === "granted") {
          if (typeof localStorage !== "undefined") {
            localStorage.setItem("novelapp_notify_waiting", "on");
          }
          clearNotifyStatus();
          return;
        }
        if (typeof window.Notification.requestPermission === "function") {
          let perm = "default";
          try {
            perm = await window.Notification.requestPermission();
          } catch (_e) {
            perm = "denied";
          }
          if (isStale()) return;
          if (perm === "granted") {
            if (typeof localStorage !== "undefined") {
              localStorage.setItem("novelapp_notify_waiting", "on");
            }
            clearNotifyStatus();
          } else if (perm === "denied") {
            resetSwitchOff();
            showNotifyStatus("cd_notify_denied");
          } else {
            resetSwitchOff();
            clearNotifyStatus();
          }
        } else {
          resetSwitchOff();
          showNotifyStatus("cd_notify_unsupported");
        }
      } finally {
        notifyToggling = false;
      }
    },
  });
  notifySwitchBtn.id = "settings-notify-switch";
  notifySwitchBtn.setAttribute("aria-label", notifyLabel);
  pad.appendChild(
    _cdSection(
      "Thông báo",
      "",
      _cdRow(_cdFieldName(notifyLabel, "cd_notify", notifySwitchBtn.id), notifySwitchBtn),
      notifyMsgSlot
    )
  );

  // ==================== TÀI KHOẢN ====================
  const pwBody = document.createElement("div");
  const pwGrid = _cdEl("div", "form-grid");

  const makePwInput = (id, label, infoKey, ac, placeholder) => {
    const f = _cdEl("div", "field");
    const inp = _cdEl("input", "input");
    inp.id = id;
    inp.type = "password";
    inp.autocomplete = ac;
    if (placeholder) inp.placeholder = placeholder;
    f.append(_cdFieldName(label, infoKey, id), inp);
    pwGrid.appendChild(f);
    return inp;
  };
  const oldPwInp = makePwInput("pw-old-input", "Mật khẩu cũ", "cd_pw_old", "current-password", "");
  const newPwInp = makePwInput("pw-new-input", "Mật khẩu mới", "dn_new", "new-password", "Ít nhất 8 ký tự");
  const newPw2Inp = makePwInput("pw-confirm-input", "Nhập lại mật khẩu mới", "dn_new2", "new-password", "");

  const pwStatusSlot = document.createElement("div");
  const pwActs = _cdEl("div", "acts");
  const changePwBtn = _cdBtn("btn btn-sm", "Đổi mật khẩu");
  pwActs.appendChild(changePwBtn);
  pwBody.append(pwGrid, _cdEl("p", "note-s", _cdMsg("cd_pw_note").title), pwStatusSlot, pwActs);

  let changingPw = false;
  changePwBtn.addEventListener("click", async () => {
    if (changingPw) return;
    pwStatusSlot.replaceChildren();
    if (newPwInp.value !== newPw2Inp.value) {
      pwStatusSlot.appendChild(_uiRenderMessage({ kind: "err", title: _cdMsg("cd_pw_mismatch").title }));
      return;
    }
    changingPw = true;
    changePwBtn.disabled = true;
    try {
      await callApi("/api/auth/change_password", {
        method: "POST",
        body: {
          old_password: oldPwInp.value,
          new_password: newPwInp.value,
        },
        silentError: true,
      });
      if (isStale()) return;
      oldPwInp.value = "";
      newPwInp.value = "";
      newPw2Inp.value = "";
      const okTxt = _cdMsg("cd_pw_changed").title;
      pwStatusSlot.appendChild(_uiRenderMessage({ kind: "ok", title: okTxt }));
      showToast(okTxt);
    } catch (err) {
      if (isStale()) return;
      pwStatusSlot.appendChild(
        _uiRenderMessage({
          kind: "err",
          title: typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(err, "cd_pw_old_wrong") : "Chưa đổi được mật khẩu.",
          technicalDetail: _cdBuildTechDetail(err, null),
        })
      );
    } finally {
      changingPw = false;
      changePwBtn.disabled = false;
      if (!isStale()) _uiRestoreFocus(changePwBtn);
    }
  });

  const pwRows = _cdEl("div", "srows");
  pwRows.appendChild(_uiRenderCollapsible({ title: "Đổi mật khẩu", bodyNode: pwBody, open: false }));

  const logoutActs = _cdEl("div", "acts");
  const logoutBtn = document.createElement("button");
  logoutBtn.type = "button";
  logoutBtn.className = "btn";
  logoutBtn.textContent = "Đăng xuất";
  logoutBtn.addEventListener("click", () => performLogout());
  logoutActs.appendChild(logoutBtn);
  pad.appendChild(_cdSection("Tài khoản", "", pwRows, logoutActs));

  pageWrap.append(headSlot, nextSlot, pad);
  container.replaceChildren(pageWrap);

  // ==================== ĐẦU MÀN VÀ VIỆC TIẾP THEO ====================
  const renderHeadAndNext = () => {
    const wasInNext = nextSlot.contains(document.activeElement);
    headSlot.replaceChildren();
    const dirty = isAnyProviderDirty();
    const saveMarkEl = state.configBroken ? null : _uiRenderSaveMark({
      state: dirty ? "dirty" : "saved",
      timeText: dirty ? "Có thay đổi chưa lưu" : state.savedAt,
    });
    headSlot.appendChild(
      _uiRenderPageHead({
        crumbs: ["Cài đặt"],
        title: "Cài đặt",
        infoKey: "cd_page",
        saveMarkEl,
      })
    );

    const { isAdding, ruleState, params, failedKey } = computeNextStateAndParams();
    nextSlot.replaceChildren();
    if (state.configBroken) return;
    nextSlot.appendChild(
      _uiRenderNextBar({
        screenKey: "settings",
        state: ruleState,
        params,
        rule: isAdding ? { text: _cdMsg("cd_provider_adding").title, calm: true } : null,
        onAction: (chosen, btn) => {
          if (chosen.id === "no_provider") {
            openQuickConnect(btn);
          } else if (chosen.id === "test_failed" && rowUi.has(failedKey)) {
            const ui = rowUi.get(failedKey);
            ui.open();
            ui.testBtn.click();
            _uiRestoreFocus(ui.testBtn);
          } else if (chosen.id === "nothing" || chosen.id === "test_all_failed") {
            runTestAllUsedModels();
          }
        },
      })
    );
    if (wasInNext) _uiRestoreFocus(nextSlot.querySelector("button"));
  };

  const openQuickConnect = (trigger = null) =>
    openQuickAiDialog({
      trigger,
      onSaved: async () => {
        if (isStale()) return;
        await reloadProviders();
      },
    });

  const reloadProviders = async () => {
    try {
      const fresh = await callApi("/api/providers", { silentError: true });
      if (isStale()) return;
      applyServerPayload(fresh);
      renderHeadAndNext();
      renderAiSection();
    } catch (e) {
      if (isStale()) return;
      showToast(typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(e, "er_unknown") : "Chưa tải lại được cài đặt.", true);
    }
  };

  // Thử lần lượt các model, kết quả hiện dần từng dòng. Lần thử mới thay lần đang chạy.
  const runModelTests = async (names) => {
    const myRunGen = ++state.testAllRunGen;
    state.testAllTime = _cdNowHm();
    state.testAllResults = [];
    renderHeadAndNext();
    renderTestAllResults();
    await _runTestModelsSequential({
      models: names,
      shouldStop: () => isStale() || myRunGen !== state.testAllRunGen,
      onProgress: (rows) => {
        if (isStale() || myRunGen !== state.testAllRunGen) return;
        const isFirst = state.testAllResults.length === 0;
        state.testAllResults = rows;
        renderTestAllResults();
        if (isFirst) testAllSlot.scrollIntoView({ block: "nearest" });
      },
    });
    if (isStale() || myRunGen !== state.testAllRunGen) return;
    state.testAllRunning = false;
    renderHeadAndNext();
  };

  const runTestAllUsedModels = () => {
    if (state.testAllRunning) return;
    const usedModels = state.models
      .filter((m) => Array.isArray(m.used_by) && m.used_by.length > 0)
      .map((m) => m.name);
    if (usedModels.length === 0) return;
    state.testAllRunning = true;
    runModelTests(usedModels);
  };

  const openModelDialog = (existingModel, trigger) => {
    const isEdit = Boolean(existingModel);
    const body = _cdEl("div", "card-b-stack-sm");

    // Chọn nhà cung cấp
    const provWrap = _cdEl("div", "field");
    const provSel = _cdEl("select", "select");
    provSel.id = "mdl-prov";
    for (const p of state.providers) {
      const opt = _cdEl("option", "", p.name);
      opt.value = p.name;
      provSel.appendChild(opt);
    }
    if (isEdit) {
      provSel.value = existingModel.provider;
    } else if (state.providers.length > 0) {
      provSel.value = state.providers[0].name;
    }
    provWrap.append(_cdFieldName("Nhà cung cấp", "cd_kind", provSel.id), provSel);
    body.appendChild(provWrap);

    const getProvParams = () => {
      const found = state.providers.find((p) => p.name === provSel.value);
      if (!found) return { name: "", base_url: "", api_key: "", has_key: false };
      return {
        name: found.name,
        base_url: found.base_url || "",
        api_key: "",
        has_key: Boolean(found.api_key_hint),
      };
    };

    const picker = _createModelPickerField({
      id: "mdl-name",
      label: "Tên model",
      infoKey: "cd_model",
      initialValue: isEdit ? existingModel.name : "",
      readOnly: isEdit,
      existingModels: state.models.map((m) => m.name),
      markExisting: !isEdit,
      getProviderParams: getProvParams,
    });
    body.appendChild(picker.wrap);

    // Số chữ ra tối đa
    const tokWrap = _cdEl("div", "field");
    const tokInp = _cdEl("input", "input");
    tokInp.id = "mdl-max";
    tokInp.type = "text";
    tokInp.setAttribute("inputmode", "numeric");
    tokInp.value = String(isEdit ? existingModel.max_output_tokens : _DEFAULT_MAX_OUTPUT_TOKENS);
    tokWrap.append(_cdFieldName("Số chữ ra tối đa", "cd_models", tokInp.id), tokInp);
    body.appendChild(tokWrap);

    const errSlot = document.createElement("div");
    body.appendChild(errSlot);

    if (!isEdit) {
      provSel.addEventListener("change", () => {
        picker.resetList();
        const pp = getProvParams();
        if (pp.base_url && pp.has_key) {
          picker.fetchList();
        }
      });
    }

    let saving = false;
    let closed = false;
    _uiOpenDialog({
      title: isEdit ? "Sửa model" : "Thêm model",
      infoKey: "cd_models",
      bodyNode: body,
      trigger,
      onCancel: () => {
        closed = true;
      },
      actions: [
        {
          label: "Thôi",
          onClick: () => {
            closed = true;
            _uiCloseDialog(true);
          },
        },
        {
          label: "Lưu",
          primary: true,
          onClick: async (saveBtn) => {
            if (saving) return;
            errSlot.replaceChildren();
            const mName = isEdit ? existingModel.name : picker.input.value.trim();
            if (!mName) {
              const em = _cdMsg("cd_model_name_empty");
              errSlot.appendChild(_uiRenderMessage({ kind: "err", title: em.title, body: em.body }));
              picker.input.focus();
              return;
            }
            const rawTok = tokInp.value.replace(/[.\s]/g, "").trim();
            const maxTok = /^\d+$/.test(rawTok) ? parseInt(rawTok, 10) : 0;
            if (maxTok < 256 || maxTok > 65536) {
              errSlot.appendChild(_uiRenderMessage({ kind: "err", title: _cdMsg("cd_max_tokens_range").title }));
              tokInp.focus();
              return;
            }
            saving = true;
            saveBtn.disabled = true;
            try {
              const res = await callApi("/api/models", {
                method: isEdit ? "PUT" : "POST",
                body: {
                  name: mName,
                  provider: provSel.value,
                  max_output_tokens: maxTok,
                },
                silentError: true,
              });
              if (isStale()) return;
              applyServerPayload(res);
              // Model mới chưa vai nào dùng, nên mở nhóm ấy ra để thấy nó.
              if (!isEdit) state.unusedOpen = true;
              if (!closed) {
                closed = true;
                _uiCloseDialog(true);
              }
              renderHeadAndNext();
              renderAiSection();
              showToast(_cdMsg(isEdit ? "cd_model_saved" : "cd_model_added", { model: mName }).title);
            } catch (err) {
              if (isStale() || closed) return;
              const errCode = (err && err.data && err.data.code) || (err && err.code) || "";
              const m = errCode ? _cdMsg(errCode, (err.data && err.data.params) || {}) : null;
              errSlot.appendChild(
                _uiRenderMessage({
                  kind: "err",
                  title: (m && m.title) || (typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(err, "cd_config_save_failed") : "Chưa lưu được model."),
                  body: (m && m.body) || "",
                  technicalDetail: _cdBuildTechDetail(err, null),
                })
              );
            } finally {
              saving = false;
              saveBtn.disabled = false;
              if (!closed) _uiRestoreFocus(saveBtn);
            }
          },
        },
      ],
    });

    if (!isEdit) {
      const initParams = getProvParams();
      if (initParams.base_url && initParams.has_key) {
        picker.fetchList();
      }
    }
  };

  // ==================== KẾT NỐI AI ====================
  // Phần sửa của một nhà cung cấp: các ô, hàng nút, lỗi lưu, kết quả thử. Dùng cho dòng đã có và nhà đang thêm.
  const buildProviderForm = (prov, draft, onChange) => {
    const isNew = !prov;
    const provKey = isNew ? "__new__" : prov.name;
    const idFor = (part) => (isNew ? `cd-new-${part}` : `cd-${part}-${prov.name}`);
    const body = document.createElement("div");

    const grid = _cdEl("div", "form-grid");
    const addField = (part, label, infoKey, val, type, placeholder) => {
      const f = _cdEl("div", "field");
      const inp = _cdEl("input", "input");
      inp.id = idFor(part);
      inp.type = type;
      inp.value = val;
      inp.autocomplete = "off";
      inp.setAttribute("spellcheck", "false");
      if (placeholder) inp.placeholder = placeholder;
      f.append(_cdFieldName(label, infoKey, inp.id), inp);
      grid.appendChild(f);
      return inp;
    };

    if (isNew) {
      const f = _cdEl("div", "field cd-kind");
      const kindSel = _cdEl("select", "select");
      kindSel.id = "cd-new-kind";
      _cdAddKindOptions(kindSel);
      kindSel.value = draft.kind;
      // Mỗi loại giữ chữ đã gõ của mình, đổi qua đổi lại không mất.
      kindSel.addEventListener("change", () => {
        draft.otherKinds[draft.kind] = { name: nameInp.value, base_url: urlInp.value };
        draft.kind = kindSel.value;
        const next = draft.otherKinds[draft.kind] || _PROVIDER_KINDS[draft.kind];
        delete draft.otherKinds[draft.kind];
        nameInp.value = next.name;
        urlInp.value = next.base_url;
        onDraftInput();
      });
      f.append(_cdFieldName("Nhà cung cấp", "cd_kind", kindSel.id), kindSel);
      body.appendChild(f);
    }

    const nameInp = addField("name", "Tên gọi", "cd_name", draft.name, "text", "Ví dụ: gemini");
    const urlInp = addField("url", "Địa chỉ", "cd_url", draft.base_url, "text", "https://...");
    const keyInp = addField("key", "Khóa API", "cd_key", draft.api_key, "password", "");
    const tail = isNew ? "" : _cdFormatTail(prov.api_key_hint);
    const keyNote = _cdEl("p", "note-s", tail ? _cdMsg("cd_key_saved", { tail }).title : _cdMsg("cd_key_hint").title);
    keyNote.id = idFor("key-note");
    keyInp.setAttribute("aria-describedby", keyNote.id);
    body.append(grid, keyNote);

    const acts = _cdEl("div", "acts");
    const saveBtn = _cdBtn("btn btn-sm", "Lưu");
    saveBtn.id = idFor("save");
    saveBtn.disabled = state.savingProviders.has(provKey);
    const testBtn = _cdBtn("btn btn-sm", "Thử kết nối", "i-pulse");
    testBtn.id = idFor("test");
    testBtn.dataset.cdTest = provKey;
    acts.append(saveBtn, testBtn);
    body.appendChild(acts);

    const saveErrorSlot = document.createElement("div");
    const statusSlot = document.createElement("div");

    const renderSaveError = () => {
      saveErrorSlot.replaceChildren();
      saveErrorSlot.className = "";
      const err = state.providerSaveErrors.get(provKey);
      saveErrorSlot.hidden = !err;
      if (!err) return;
      const errCode = (err && err.data && err.data.code) || (err && err.code) || "";
      const m = errCode ? _cdMsg(errCode, (err.data && err.data.params) || {}) : null;
      saveErrorSlot.className = "cd-err-gap";
      saveErrorSlot.appendChild(_uiRenderMessage({
        kind: "err",
        title: (m && m.title) || (typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(err, "cd_config_save_failed") : "Chưa lưu được nhà cung cấp."),
        body: (m && m.body) || "",
        technicalDetail: _cdBuildTechDetail(err, null),
      }));
    };

    const showStatus = (kind, title, bodyText, technicalDetail = "") => {
      statusSlot.className = "cd-err-gap";
      statusSlot.appendChild(_uiRenderMessage({ kind, title, body: bodyText, technicalDetail }));
    };
    const showStatusLine = (cls, ...nodes) => {
      const line = _cdEl("div", cls);
      line.setAttribute("role", "status");
      line.append(...nodes);
      statusSlot.appendChild(line);
    };

    let testingLine = null;
    const drawTestStatus = () => {
      const info = state.providerTests.get(provKey);
      if (info && info.status === "testing" && testingLine && testingLine.info === info) {
        testingLine.textEl.textContent = _cdMsg("cd_testing", { s: info.elapsedSec || 0 }).title;
        return;
      }
      testingLine = null;
      statusSlot.className = "";
      statusSlot.replaceChildren();
      if (!info || info.status === "idle") return;
      if (info.status === "testing") {
        const msg = _cdMsg("cd_testing", { s: info.elapsedSec || 0 });
        const textEl = _cdEl("span", "", msg.title);
        const cancelBtn = _cdBtn("link", msg.button || "Thôi");
        cancelBtn.addEventListener("click", () => {
          stopTest(info);
          info.status = "cancelled";
          refreshProviderTest(info.key);
          renderHeadAndNext();
        });
        showStatusLine("test-line", _cdIcon("i-refresh"), textEl, cancelBtn, _cdEl("span", "small", msg.body));
        testingLine = { info, textEl };
      } else if (info.status === "cancelled") {
        showStatusLine("test-line small", _cdMsg("cd_test_cancelled").title);
      } else if (info.status === "changed") {
        const msg = _cdMsg("cd_test_changed");
        showStatus("warn", msg.title, msg.body);
      } else if (info.status === "ok" || info.status === "ok_unsaved") {
        const msg = _cdMsg(info.status === "ok" ? "cd_test_ok" : "cd_test_ok_unsaved", {
          model: info.model || provKey,
          sec: _cdFormatSec(info.elapsedMs),
          time: info.time,
        });
        showStatusLine("test-line", _cdEl("span", "st-ok", msg.title), _cdEl("span", "", msg.body));
      } else if (info.status === "key_rejected") {
        const msg = _cdMsg("cd_key_rejected");
        showStatus("err", msg.title, msg.body, info.tech || "");
      } else if (info.status === "fail") {
        const msg = _cdMsg("cd_test_fail", { name: draft.name.trim() || provKey });
        showStatus("err", msg.title, `${info.reason ? info.reason + " " : ""}${msg.body}`.trim(), info.tech || "");
      }
    };
    const renderTestStatus = () => {
      const wasInStatus = statusSlot.contains(document.activeElement);
      drawTestStatus();
      if (wasInStatus) _uiRestoreFocus(testBtn);
    };

    let urlErrorShown = false;
    const onDraftInput = () => {
      const connectionChanged = draft.base_url !== urlInp.value || draft.api_key !== keyInp.value;
      draft.name = nameInp.value;
      draft.base_url = urlInp.value;
      draft.api_key = keyInp.value;
      const info = state.providerTests.get(provKey);
      if (connectionChanged && info && info.status === "testing") {
        stopTest(info);
        info.status = "changed";
      } else if (connectionChanged && info && ["ok", "ok_unsaved", "key_rejected", "fail"].includes(info.status)) {
        state.providerTests.delete(provKey);
      }
      if (connectionChanged || urlErrorShown) renderTestStatus();
      urlErrorShown = false;
      onChange();
      renderHeadAndNext();
    };
    for (const inp of [nameInp, urlInp, keyInp]) inp.addEventListener("input", onDraftInput);

    testBtn.addEventListener("click", async () => {
      const prev = state.providerTests.get(provKey);
      if (prev && prev.status === "testing") return;
      if (!draft.base_url.trim()) {
        // Gửi địa chỉ trống thì máy chủ sẽ thử địa chỉ đã lưu, kết quả không đúng với ô đang thấy.
        state.providerTests.delete(provKey);
        refreshProviderTest(provKey);
        renderHeadAndNext();
        const m = _cdMsg("cd_url_invalid");
        showStatus("err", m.title, m.body);
        urlErrorShown = true;
        urlInp.focus();
        return;
      }
      const myTestGen = ((prev && prev.gen) || 0) + 1;
      const startedAt = Date.now();
      const info = {
        key: provKey,
        tested: { base_url: draft.base_url.trim(), api_key: draft.api_key },
        gen: myTestGen,
        status: "testing",
        elapsedSec: 0,
        elapsedMs: 0,
        model: "",
        time: "",
        reason: "",
        tech: "",
        timerId: null,
      };
      const isOver = () => isStale() || info.gen !== myTestGen || info.status !== "testing";
      state.providerTests.set(provKey, info);
      info.timerId = setInterval(() => {
        if (isOver()) {
          clearInterval(info.timerId);
          info.timerId = null;
          return;
        }
        info.elapsedSec = Math.floor((Date.now() - startedAt) / 1000);
        refreshProviderTest(info.key);
      }, 1000);
      refreshProviderTest(provKey);
      renderHeadAndNext();

      try {
        const res = await callApi("/api/providers/check_connection", {
          method: "POST",
          body: {
            name: isNew ? draft.name.trim() : prov.name,
            base_url: draft.base_url.trim(),
            api_key: draft.api_key,
          },
          silentError: true,
        });
        if (isOver()) return;
        info.elapsedMs = res && typeof res.elapsed_ms === "number" ? res.elapsed_ms : Date.now() - startedAt;
        info.model = (res && res.model) || "";
        info.time = _cdNowHm();
        const savedProv = state.providers.find((p) => p.name === info.key);
        info.status = savedProv && !isProviderDirty(savedProv) ? "ok" : "ok_unsaved";
      } catch (err) {
        if (isOver()) return;
        info.elapsedMs = Date.now() - startedAt;
        info.tech = _cdBuildTechDetail(err, info.elapsedMs);
        info.status = _cdIsAuthError(err) ? "key_rejected" : "fail";
        info.reason = _cdGetAiErrorSummary(err);
      }
      clearInterval(info.timerId);
      info.timerId = null;
      renderHeadAndNext();
      refreshProviderTest(info.key);
    });

    saveBtn.addEventListener("click", async () => {
      if (state.savingProviders.has(provKey)) return;
      state.savingProviders.add(provKey);
      state.providerSaveErrors.delete(provKey);
      renderSaveError();
      rowUi.get(provKey).setSaving(true);
      const sent = {
        name: draft.name.trim(),
        base_url: draft.base_url.trim(),
        api_key: draft.api_key,
      };
      // Tác giả có thể đã bấm Thôi rồi mở ô thêm khác trong lúc chờ.
      const isCurrent = () => !isNew || state.newProviderDraft === draft;
      try {
        let res;
        if (isNew) {
          res = await callApi("/api/providers", {
            method: "POST",
            body: { name: sent.name, base_url: sent.base_url, api_key: sent.api_key },
            silentError: true,
          });
          if (isStale()) return;
          if (isCurrent()) {
            state.newProviderDraft = null;
            carryTestAfterSave("__new__", sent.name, sent);
            state.openProviders = new Set([sent.name]);
            keepTypedDuringSave(draft, sent, sent.name);
          }
          applyServerPayload(res);
        } else {
          res = await callApi(`/api/providers/${encodeURIComponent(prov.name)}`, {
            method: "PUT",
            body: {
              base_url: sent.base_url,
              api_key: sent.api_key,
              new_name: sent.name !== prov.name ? sent.name : undefined,
            },
            silentError: true,
          });
          if (isStale()) return;
          carryTestAfterSave(prov.name, sent.name, sent);
          applyServerPayload(res, prov.name);
          if (state.openProviders.delete(prov.name)) state.openProviders.add(sent.name);
          keepTypedDuringSave(draft, sent, sent.name);
        }
        state.savingProviders.delete(provKey);
        showToast(_cdMsg(isNew ? "cd_provider_added" : "cd_saved", { name: sent.name }).title);
        renderHeadAndNext();
        const idMap = {};
        for (const part of ["name", "url", "key", "save", "test", "cancel"]) idMap[idFor(part)] = `cd-${part}-${sent.name}`;
        renderAiSection((id) => idMap[id] || id);
        _uiRestoreFocus(
          document.getElementById(`cd-save-${sent.name}`),
          document.getElementById(`cd-prov-${sent.name}`)
        );
      } catch (err) {
        if (isStale() || !isCurrent()) return;
        state.providerSaveErrors.set(provKey, err);
        const ui = rowUi.get(provKey);
        if (ui) ui.renderSaveError();
      } finally {
        state.savingProviders.delete(provKey);
        const ui = rowUi.get(provKey);
        if (!isStale() && ui) {
          ui.setSaving(false);
          _uiRestoreFocus(ui.saveBtn);
        }
      }
    });

    // Còn chữ chưa lưu thì hỏi trước khi bỏ.
    const cancelBtn = _cdBtn("btn btn-sm", "Thôi");
    cancelBtn.id = idFor("cancel");
    cancelBtn.disabled = !isNew && saveBtn.disabled;
    cancelBtn.addEventListener("click", async () => {
      const dirty = isNew ? isNewProviderDirty() : isProviderDirty(prov);
      if (dirty) {
        const ok = await _uiConfirmLeave({
          title: "Bỏ phần kết nối AI đang điền?",
          body: "Khóa API và các ô bạn vừa gõ chưa được lưu.",
        });
        if (!ok || isStale()) return;
        // Lưu xong trong lúc hộp hỏi đang mở thì không còn gì để bỏ.
        if (isNew ? state.newProviderDraft !== draft : state.providerDrafts.get(provKey) !== draft) return;
      }
      // Không sửa gì thì kết quả thử vẫn đúng với giá trị đã lưu, nên giữ lại.
      if (isNew || dirty) dropProviderState(provKey);
      if (isNew) state.newProviderDraft = null;
      state.providerDrafts.delete(provKey);
      state.openProviders.delete(provKey);
      renderHeadAndNext();
      renderAiSection();
      _uiRestoreFocus(document.getElementById(isNew ? "cd-add-provider" : `cd-prov-${provKey}`));
    });

    if (!isNew) {
      const modelCount = state.models.filter((m) => m.provider === prov.name).length;
      const removeBtn = _cdBtn("btn btn-sm btn-danger", "Bỏ nhà cung cấp");
      removeBtn.id = idFor("remove");
      acts.appendChild(removeBtn);
      if (modelCount > 0 || state.providers.length <= 1) {
        const why = _cdMsg("cd_provider_in_use", { k: modelCount });
        const whyEl = _cdEl("p", "note-s");
        _uiBindLockedButton(removeBtn, whyEl, `${why.title} ${why.body}`);
        body.appendChild(whyEl);
      } else {
        removeBtn.addEventListener("click", async () => {
          if (state.removing.has(provKey)) return;
          state.removing.add(provKey);
          try {
            const ask = _cdMsg("cd_provider_remove_ask", { name: prov.name });
            const ok = await _uiConfirm({
              title: ask.title,
              body: ask.body,
              confirmLabel: ask.button || "Bỏ nhà cung cấp",
              cancelLabel: "Thôi",
              danger: true,
              trigger: removeBtn,
            });
            if (!ok || isStale()) return;
            const res = await callApi(`/api/providers/${encodeURIComponent(prov.name)}`, {
              method: "DELETE",
              silentError: true,
            });
            if (isStale()) return;
            dropProviderState(prov.name);
            applyServerPayload(res, prov.name);
            state.openProviders.delete(prov.name);
            renderHeadAndNext();
            renderAiSection();
            _uiRestoreFocus(document.getElementById("cd-add-provider"), document.getElementById("cd-new-kind"));
            showToast(_cdMsg("cd_provider_removed", { name: prov.name }).title);
          } catch (err) {
            if (isStale()) return;
            showToast(typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(err, "er_unknown") : "Chưa bỏ được nhà cung cấp.", true);
          } finally {
            state.removing.delete(provKey);
          }
        });
      }
    }
    acts.appendChild(cancelBtn);
    body.append(saveErrorSlot, statusSlot);
    renderSaveError();
    renderTestStatus();

    rowUi.set(provKey, {
      renderTestStatus,
      renderSaveError,
      renderSummary: onChange,
      saveBtn,
      testBtn,
      setSaving: (on) => {
        saveBtn.disabled = on;
        cancelBtn.disabled = !isNew && on;
      },
      open: () => {},
    });
    return body;
  };

  // Một nhà cung cấp là một dòng: tên, đuôi khóa, số model, kết quả thử; bấm mới thấy các ô.
  const buildProviderRow = (prov) => {
    const draft = getDraftForProvider(prov);
    const isOpen = state.openProviders.has(prov.name);
    const row = _cdEl("div", `srow${isOpen ? " is-open" : ""}`);
    const hBtn = _cdEl("button", "srow-h");
    hBtn.type = "button";
    hBtn.id = `cd-prov-${prov.name}`;
    hBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    const xSpan = _cdEl("span", "srow-x");
    const rSpan = _cdEl("span", "srow-r");
    hBtn.append(_cdIcon("i-chev", "ic ic-sm chev"), _cdEl("span", "srow-t", prov.name), xSpan, rSpan);

    const renderSummary = () => {
      const tail = _cdFormatTail(prov.api_key_hint);
      const parts = [`${state.models.filter((m) => m.provider === prov.name).length} model`];
      if (tail) parts.unshift(`khóa đuôi …${tail}`);
      if (isProviderDirty(prov)) parts.push("có thay đổi chưa lưu");
      xSpan.textContent = parts.join(", ");

      rSpan.replaceChildren();
      const info = state.providerTests.get(prov.name);
      const tag = {
        ok: ["st-ok", _cdMsg("cd_test_ok").title],
        ok_unsaved: ["st-ok", _cdMsg("cd_test_ok").title],
        key_rejected: ["st-miss", _cdMsg("cd_key_rejected_tag").title],
        fail: ["st-miss", "Chưa kết nối được"],
      }[info && info.status];
      if (tag) rSpan.appendChild(_cdEl("span", ...tag));
    };

    const bDiv = _cdEl("div", "srow-b");
    bDiv.appendChild(buildProviderForm(prov, draft, renderSummary));
    renderSummary();

    // Khép dòng chỉ là che đi: chữ chưa lưu vẫn còn, dòng ghi rõ "có thay đổi chưa lưu".
    hBtn.addEventListener("click", () => {
      const nowOpen = row.classList.toggle("is-open");
      hBtn.setAttribute("aria-expanded", nowOpen ? "true" : "false");
      if (nowOpen) state.openProviders.add(prov.name);
      else state.openProviders.delete(prov.name);
    });
    rowUi.get(prov.name).open = () => {
      if (!row.classList.contains("is-open")) hBtn.click();
    };

    row.append(hBtn, bDiv);
    return row;
  };

  const renderAiSection = (mapId) => _uiKeepFocus(aiWrap, buildAiSection, mapId);

  const buildAiSection = () => {
    rowUi.clear();
    const addSection = (title, infoKey, ...nodes) => aiWrap.appendChild(_cdSection(title, infoKey, ...nodes));
    aiWrap.replaceChildren();

    if (state.configBroken) {
      const m = _cdMsg("cd_config_broken");
      addSection(
        "Kết nối AI",
        "cd_provider",
        _uiRenderMessage({ kind: "err", title: m.title, body: m.body, technicalDetail: state.configTech })
      );
      return;
    }

    if (!state.configured && state.providers.length === 0) {
      const emptyMsg = _cdMsg("cd_no_provider");
      addSection(
        "Kết nối AI",
        "cd_provider",
        _uiRenderEmpty({
          picture: "stork0",
          title: emptyMsg.title,
          body: emptyMsg.body,
          buttonLabel: emptyMsg.button || "Kết nối AI",
          onButton: () => openQuickConnect(),
        })
      );
      return;
    }

    const rows = _cdEl("div", "srows");
    _uiKeepOneOpen(rows);
    for (const prov of state.providers) rows.appendChild(buildProviderRow(prov));

    let addNode;
    if (state.newProviderDraft) {
      addNode = _cdEl("div", "cd-new");
      addNode.append(
        _cdEl("h3", "", _cdMsg("cd_provider_new").title),
        buildProviderForm(null, state.newProviderDraft, () => {})
      );
    } else {
      addNode = _cdEl("div", "acts");
      const addBtn = _cdBtn("btn btn-sm", "Thêm nhà cung cấp", "i-plus");
      addBtn.id = "cd-add-provider";
      addBtn.addEventListener("click", () => {
        state.newProviderDraft = createNewDraft();
        renderHeadAndNext();
        renderAiSection();
        document.getElementById("cd-new-kind").focus();
      });
      addNode.appendChild(addBtn);
    }
    addSection("Kết nối AI", "cd_provider", rows, addNode);
    addSection("Model", "cd_models", ...buildModelNodes());
  };

  // ==================== MODEL ====================
  const saveDefaultModel = async (nextVal) => {
    if (state.savingDefault) return;
    state.savingDefault = nextVal;
    document.getElementById("cd-def").disabled = true;
    try {
      const res = await callApi("/api/models/default", {
        method: "PUT",
        body: { name: nextVal },
        silentError: true,
      });
      if (isStale()) return;
      state.savingDefault = "";
      applyServerPayload(res);
      renderHeadAndNext();
      renderAiSection();
      showToast(_cdMsg("cd_default_saved", { model: nextVal }).title);
    } catch (err) {
      if (isStale()) return;
      showToast(typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(err, "cd_config_save_failed") : "Chưa đổi được model mặc định.", true);
    } finally {
      state.savingDefault = "";
      const sel = isStale() ? null : document.getElementById("cd-def");
      if (sel) {
        sel.value = state.chatModel;
        sel.disabled = false;
        _uiRestoreFocus(sel);
      }
    }
  };

  const removeModel = async (m, trigger) => {
    if (state.removing.has(`model:${m.name}`)) return;
    const ask = _cdMsg("cd_model_remove_ask", { model: m.name });
    const ok = await _uiConfirm({
      title: ask.title,
      body: ask.body,
      confirmLabel: ask.button || "Bỏ model",
      cancelLabel: "Thôi",
      danger: true,
      trigger,
    });
    if (!ok || isStale()) return;
    state.removing.add(`model:${m.name}`);
    try {
      const res = await callApi(`/api/models?name=${encodeURIComponent(m.name)}`, {
        method: "DELETE",
        silentError: true,
      });
      if (isStale()) return;
      applyServerPayload(res);
      renderHeadAndNext();
      renderAiSection();
      _uiRestoreFocus(document.getElementById("cd-add-model"));
      showToast(_cdMsg("cd_model_removed", { model: m.name }).title);
    } catch (err) {
      if (isStale()) return;
      const ec = (err && err.data && err.data.code) || "";
      const em = ec ? _cdMsg(ec) : null;
      showToast((em && em.title) || (typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(err, "er_unknown") : "Chưa bỏ được model."), true);
    } finally {
      state.removing.delete(`model:${m.name}`);
    }
  };

  const openModelMenu = (m, moreBtn) => {
    const hasUsed = Array.isArray(m.used_by) && m.used_by.length > 0;
    let lock = null;
    if (m.name === state.chatModel) lock = _cdMsg("cd_model_is_default");
    else if (hasUsed) lock = _cdMsg("cd_model_in_use");
    _uiOpenMenu(moreBtn, [
      { label: "Sửa model", icon: "i-pen", onClick: () => openModelDialog(m, moreBtn) },
      {
        label: "Thử kết nối model này",
        icon: "i-pulse",
        onClick: () => {
          moreBtn.focus();
          state.testAllRunning = false;
          runModelTests([m.name]);
        },
      },
      {
        label: "Bỏ model",
        icon: "i-trash",
        danger: true,
        disabledReason: lock ? `${lock.title} ${lock.body}` : undefined,
        onClick: () => removeModel(m, moreBtn),
      },
    ]);
  };

  const buildModelTable = (models) => {
    const wrap = _cdEl("div", "tbl-wrap");
    const tbl = _cdEl("table", "tbl cd-models");
    const hr = document.createElement("tr");
    for (const [text, cls] of [
      ["Tên model", ""],
      ["Nhà cung cấp", ""],
      ["Số chữ ra tối đa", "r"],
      ["Đang dùng cho", ""],
      ["Việc", "sr"],
    ]) {
      const th = _cdEl("th", cls === "sr" ? "" : cls);
      th.appendChild(cls === "sr" ? _cdEl("span", "sr", text) : document.createTextNode(text));
      hr.appendChild(th);
    }
    const thead = document.createElement("thead");
    thead.appendChild(hr);

    const tbody = document.createElement("tbody");
    for (const m of models) {
      const tr = document.createElement("tr");
      const moreBtn = _cdEl("button", "btn btn-icon btn-sm");
      moreBtn.type = "button";
      moreBtn.id = `cd-more-${m.name}`;
      moreBtn.setAttribute("aria-label", `Việc với ${m.name}`);
      moreBtn.setAttribute("aria-haspopup", "menu");
      moreBtn.setAttribute("aria-expanded", "false");
      moreBtn.appendChild(_cdIcon("i-more"));
      moreBtn.addEventListener("click", () => openModelMenu(m, moreBtn));
      const tdAct = _cdEl("td", "tbl-act-cell");
      tdAct.appendChild(moreBtn);
      tr.append(
        _cdEl("td", "cd-model-name", m.name),
        _cdEl("td", "", m.provider),
        _cdEl("td", "r", _cdFormatIntVi(m.max_output_tokens)),
        _cdEl("td", "", _cdFormatUsedBy(m, state.chatModel)),
        tdAct
      );
      tbody.appendChild(tr);
    }
    tbl.append(thead, tbody);
    wrap.appendChild(tbl);
    return wrap;
  };

  const buildModelNodes = () => {
    // Model mặc định lưu ngay khi chọn; lỗi thì ô trở về giá trị cũ
    const defField = _cdEl("div", "field cd-def");
    const defSel = _cdEl("select", "select");
    defSel.id = "cd-def";
    for (const m of state.models) {
      const opt = _cdEl("option", "", m.name);
      opt.value = m.name;
      defSel.appendChild(opt);
    }
    defSel.value = state.savingDefault || state.chatModel;
    defSel.disabled = Boolean(state.savingDefault);
    defSel.addEventListener("change", () => saveDefaultModel(defSel.value));
    defField.append(_cdFieldName("Model mặc định", "cd_default", defSel.id), defSel);

    const isUsed = (m) => m.name === state.chatModel || (Array.isArray(m.used_by) && m.used_by.length > 0);
    const unused = state.models.filter((m) => !isUsed(m));
    const nodes = [defField, buildModelTable(state.models.filter(isUsed))];
    if (unused.length > 0) {
      const rows = _cdEl("div", "srows cd-unused");
      rows.appendChild(
        _uiRenderCollapsible({
          title: _cdMsg("cd_models_unused", { k: unused.length }).title,
          bodyNode: buildModelTable(unused),
          open: state.unusedOpen,
          onToggle: (open) => {
            state.unusedOpen = open;
          },
        })
      );
      nodes.push(rows);
    }

    const acts = _cdEl("div", "acts");
    const addModelBtn = _cdBtn("btn btn-sm", "Thêm model", "i-plus");
    addModelBtn.id = "cd-add-model";
    addModelBtn.addEventListener("click", () => openModelDialog(null, addModelBtn));
    acts.appendChild(addModelBtn);

    // Model dự phòng đặt ở Vai AI
    const fbMsg = _cdMsg("cd_fallback_where");
    const fbNote = _cdEl("p", "note-s", `${fbMsg.title} ${fbMsg.body} `);
    const fbLink = _cdBtn("link", fbMsg.button || "Mở Vai AI");
    fbLink.addEventListener("click", () => navigateTo("#/presets/roles"));
    fbNote.appendChild(fbLink);

    renderTestAllResults();
    nodes.push(testAllSlot, acts, fbNote);
    return nodes;
  };

  // Nhà cung cấp trả mã 404 và có nhắc tới model: model đã bị gỡ hoặc sai tên.
  const isModelGone = (err) => {
    const detail = String((err && err.data && err.data.detail) || "");
    return detail.includes("(404)") && /model/i.test(detail);
  };

  // Kết quả thử model: vẽ lại riêng phần này khi có thêm dòng.
  const testAllSlot = _cdEl("div", "cd-tests");
  testAllSlot.setAttribute("aria-live", "polite");
  const renderTestAllResults = () => {
    testAllSlot.replaceChildren();
    if (state.testAllResults.length === 0) return;
    const list = document.createElement("ul");
    for (const r of state.testAllResults) {
      const result = document.createElement("div");
      const time = `${_cdFormatSec(r.elapsed_ms)} giây`;
      if (r.status === "testing") {
        result.textContent = "Đang thử…";
      } else if (r.status === "ok") {
        result.appendChild(_cdEl("span", "st-ok", _cdMsg("cd_reply_ok", { time }).title));
      } else if (r.status === "slow") {
        result.append(
          _cdEl("span", "st-soon", _cdMsg("cd_reply_slow", { time }).title),
          _cdEl("p", "small", _cdMsg("rl_testall_slow").body)
        );
      } else {
        if (isModelGone(r.error)) {
          result.appendChild(_cdEl("span", "st-miss", _cdMsg("cd_all_model_gone").title));
        } else {
          result.append(_cdEl("span", "st-miss", "Lỗi"), " ", _cdEl("span", "small", r.reason));
        }
        if (r.tech) result.appendChild(_cdTechNode(r.tech));
      }
      const li = document.createElement("li");
      li.append(_cdEl("span", "cd-model-name", r.model), result);
      list.appendChild(li);
    }
    testAllSlot.append(_cdEl("h3", "", _cdMsg("cd_test_all", { time: state.testAllTime }).title), list);
  };

  renderHeadAndNext();
  renderAiSection();

  setBeforeLeaveGuard(async () => {
    if (isAnyProviderDirty()) {
      const ok = await _uiConfirmLeave({
        title: "Rời Cài đặt khi còn thay đổi chưa lưu?",
        body: "Các ô nhà cung cấp bạn vừa sửa sẽ không được lưu lại.",
      });
      if (!ok) return false;
    }
    cancelAllProviderTimers();
    cancelTestAll();
    return true;
  });
}
