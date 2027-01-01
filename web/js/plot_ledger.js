/* ==========================================================================
   plot_ledger.js — Màn hình Thiết định › Sổ cốt truyện (#/world/plot_ledger)
   ========================================================================== */

const PLOT_LEDGER_TABS = [
  { id: "units", label: "Arc và hồi" },
  { id: "threads", label: "Tuyến truyện" },
  { id: "undercurrent", label: "Mạch ngầm" },
  { id: "facts", label: "Ai biết gì" },
];

let _plotPendingExpandFactId = null;
let _plotPendingExpandForeshadowId = null;

// Lời gọi từ câu báo cũ chỉ làm mới đúng màn và đúng sách đang mở.
const _plotScreens = new Map();
const _plotPendingWrites = new Set();

// Nút có thể đã được dựng lại trong khi lần bấm trước còn đang lưu.
function _plotAction(key, action) {
  return async (...args) => {
    if (_plotPendingWrites.has(key)) return;
    _plotPendingWrites.add(key);
    try {
      await action(...args);
    } catch (err) {
      // callApi đã hiện lỗi cho yêu cầu không dùng silentError.
      if (!err?.resolved) throw err;
    } finally {
      _plotPendingWrites.delete(key);
    }
  };
}

function _plotRegisterScreen(key, bookId, isStale, refresh) {
  _plotScreens.set(key, { bookId, isStale, refresh });
  return async (...args) => {
    const current = _plotScreens.get(key);
    if (current && current.bookId === bookId && !current.isStale()) await current.refresh(...args);
  };
}

// Chỉ công bố một lần tải đủ dữ liệu. Nếu có thay đổi trong lúc mở màn,
// đọc lại trước khi dựng biểu mẫu và đăng ký chặn rời màn.
function _plotLoader(key, bookId, isStale, fetchData, render) {
  let ready = false;
  let version = 0;
  let time = "";
  let failed = false;
  const refresh = async (background = false) => {
    const request = ++version;
    try {
      const apply = await fetchData();
      if (isStale() || request !== version) return;
      apply();
      time = new Date().toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
      failed = false;
    } catch (_err) {
      if (isStale() || request !== version) return;
      failed = true;
    }
    if (ready) render(background);
  };
  const reload = _plotRegisterScreen(key, bookId, isStale, (background) => {
    if (ready) return refresh(background);
    version++;
  });
  // Bấm Tải lại xong thì nút ấy không còn, nên con trỏ sang nút đầu tiên của màn
  const reloadFrom = async (pad) => {
    await reload();
    _uiRestoreFocus(...pad.querySelectorAll("button:not(.i-btn)"));
  };
  return {
    reload,
    async start() {
      let expected;
      do {
        expected = version + 1;
        await refresh();
      } while (!isStale() && expected !== version);
      ready = true;
    },
    showError(pad, what) {
      if (!failed) return false;
      if (!time) _plotLoadFailure(pad, what, () => reloadFrom(pad));
      else pad.appendChild(_uiRenderLoadError({ timeText: time, onReload: () => reloadFrom(pad) }));
      return !time;
    },
  };
}

function _plotLoadFailure(pad, what, reload) {
  const message = _uiGetMessage("er_load_failed", { what });
  pad.replaceChildren(_uiRenderMessage({
    kind: "warn", title: message.title, body: message.body,
    buttonLabel: message.button, onButton: reload,
  }));
}

// Chỉ đóng bản nháp đã gửi. Người viết có thể đã mở lại chính mục ấy.
function _plotSaveTicket(draft, value = draft) {
  const sent = JSON.stringify(value);
  return (current, latest = current) => current === draft && JSON.stringify(latest) === sent;
}

// Mảnh chung của bốn thẻ: một mục một dòng, bấm mới mở. Nhãn đứng cuối dòng.
function _plotRow({ id, title, note = "", tags = [], body, open = false, onToggle = null }) {
  const row = _uiRenderCollapsible({ title, summary: note, bodyNode: body, open, onToggle });
  row.id = id;
  row.classList.add("pl-row");
  row.querySelector(".srow-h").id = `${id}-h`;
  const right = row.querySelector(".srow-r");
  for (const tag of tags) right.appendChild(tag);
  return row;
}

function _plotTag(text, needsLook = false) {
  const tag = document.createElement("span");
  tag.className = needsLook ? "lvl observe" : "tag";
  tag.textContent = text;
  return tag;
}

function _plotHeading(text, infoKey) {
  const heading = document.createElement("h3");
  heading.className = "pl-h";
  heading.textContent = text;
  heading.appendChild(_uiCreateInfoButton(infoKey, text));
  return heading;
}

// Nút bị khóa trong lúc lưu thì mất con trỏ. Lưu hỏng thì trả con trỏ về chỗ cũ.
function _plotHoldFocus() {
  const held = document.activeElement;
  return () => {
    const now = document.activeElement;
    if (held && held.isConnected && (!now || now === document.body)) held.focus({ preventScroll: true });
  };
}

// Đang lưu thì khóa cả hộp để chữ gõ thêm không lọt khỏi lần lưu ấy. Lưu hỏng thì trả con trỏ về chỗ cũ.
function _plotLockDialog(body, buttons) {
  const held = document.activeElement;
  const setLocked = (locked) => {
    body.inert = locked;
    for (const btn of buttons) if (btn) btn.disabled = locked;
  };
  setLocked(true);
  return () => {
    setLocked(false);
    const now = document.activeElement;
    if (now && now !== document.body && document.contains(now)) return;
    const target = held && held !== document.body && document.contains(held) ? held : buttons.at(-1);
    if (target && document.contains(target)) target.focus({ preventScroll: true });
  };
}

function _plotClampedText(text) {
  const view = document.createElement("div");
  view.className = "fb-view";
  const prose = document.createElement("p");
  prose.className = "prose clamp";
  prose.textContent = text;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "link clamp-more";
  button.dataset.act = "clamp";
  button.textContent = "Xem thêm";
  button.setAttribute("aria-expanded", "false");
  button.addEventListener("click", () => {
    const full = view.classList.toggle("is-full");
    button.setAttribute("aria-expanded", String(full));
    button.textContent = full ? "Thu gọn" : "Xem thêm";
  });
  view.appendChild(prose);
  view.appendChild(button);
  return view;
}

function _plotRememberFocus(pad) {
  const field = document.activeElement;
  if (!field || !field.id || !pad.contains(field)) return () => {};
  const { id, selectionStart, selectionEnd } = field;
  return () => {
    const next = document.getElementById(id);
    if (!next || !pad.contains(next)) return;
    next.focus({ preventScroll: true });
    if (selectionStart != null && next.setSelectionRange) next.setSelectionRange(selectionStart, selectionEnd);
  };
}
if (typeof _uiRegisterBookChangeCleanup === "function") {
  _uiRegisterBookChangeCleanup(() => {
    _plotPendingExpandFactId = null;
    _plotPendingExpandForeshadowId = null;
  });
}

/**
 * Đổi mọi mã nội bộ (C-/D-/F-/T-/E-/S-/G-) trong chuỗi sang tên tiếng Việt hoặc xóa bỏ.
 */
function cleanPlotDisplayText(rawText, lookupMaps = {}) {
  const str = String(rawText ?? "").trim();
  if (!str) return "";
  const charById = lookupMaps.charById || new Map();
  const debtById = lookupMaps.debtById || new Map();
  const factById = lookupMaps.factById || new Map();
  const threadById = lookupMaps.threadById || new Map();

  let cleaned = str.replace(/\bC-(\d+)\b/g, (_m, idStr) => {
    const ch = charById.get(Number(idStr));
    return ch && ch.name ? ch.name : "";
  });
  cleaned = cleaned.replace(/\bD-(\d+)\b/g, (_m, idStr) => {
    const fs = debtById.get(Number(idStr));
    if (!fs) return "";
    return fs.label || fs.content || "";
  });
  cleaned = cleaned.replace(/\bF-(\d+)\b/g, (_m, idStr) => {
    const sf = factById.get(Number(idStr));
    return sf && sf.label ? sf.label : "";
  });
  cleaned = cleaned.replace(/\bT-(\d+)\b/g, (_m, idStr) => {
    const pt = threadById.get(Number(idStr));
    return pt && pt.title ? pt.title : "";
  });
  cleaned = cleaned.replace(/\b[ESG]-\d+\b/g, "");
  return cleaned
    .replace(/\s*\(\s*\)/g, "")
    .replace(/\s{2,}/g, " ")
    .trim();
}

/**
 * Tạo bộ chọn nhiều nhân vật theo kiểu thêm từng người (dùng lớp 8b.1).
 */
function createCharacterMultiPicker({
  idPrefix,
  labelText,
  infoKey = null,
  charactersList = [],
  initialIds = [],
  getExcludedIds = null,
  onChanged = null,
}) {
  const field = document.createElement("div");
  field.className = "field";

  const selectId = `${idPrefix}-select`;
  const lbl = document.createElement("label");
  lbl.className = "f-label";
  lbl.setAttribute("for", selectId);
  lbl.appendChild(document.createTextNode(labelText));
  if (infoKey && typeof _uiCreateInfoButton === "function") {
    lbl.appendChild(_uiCreateInfoButton(infoKey, labelText));
  }
  field.appendChild(lbl);

  const selectedSet = new Set();
  for (const rawId of initialIds || []) {
    const cid = Number(rawId);
    if (Number.isInteger(cid) && cid > 0) {
      selectedSet.add(cid);
    }
  }

  const charById = new Map();
  for (const ch of charactersList || []) {
    if (ch && ch.id !== undefined && ch.id !== null) {
      charById.set(Number(ch.id), ch);
    }
  }
  const activeChars = (charactersList || []).filter((c) => c && c.deleted === 0);

  const listEl = document.createElement("div");
  listEl.className = "picker-list";
  listEl.hidden = true;
  field.appendChild(listEl);

  const addBar = document.createElement("div");
  addBar.className = "picker-add";

  const select = document.createElement("select");
  select.id = selectId;
  select.className = "input select";

  const addBtn = document.createElement("button");
  addBtn.type = "button";
  addBtn.className = "btn btn-sm";
  addBtn.textContent = "Thêm";

  addBar.appendChild(select);
  addBar.appendChild(addBtn);
  field.appendChild(addBar);

  const refresh = () => {
    const excluded = typeof getExcludedIds === "function" ? getExcludedIds() : null;

    listEl.replaceChildren();
    const orderedSelected = [];
    for (const cid of selectedSet) {
      const ch = charById.get(cid);
      if (ch) orderedSelected.push(ch);
    }
    listEl.hidden = orderedSelected.length === 0;

    for (const ch of orderedSelected) {
      const row = document.createElement("div");
      row.className = "picker-row";

      const nameEl = document.createElement("span");
      nameEl.textContent =
        ch.deleted === 1 ? `${ch.name} (đang ở thùng rác)` : ch.name;

      const rmBtn = document.createElement("button");
      rmBtn.type = "button";
      rmBtn.className = "btn btn-quiet btn-sm";
      rmBtn.setAttribute("aria-label", `Bỏ ${ch.name}`);
      rmBtn.textContent = "Bỏ";
      rmBtn.addEventListener("click", () => {
        selectedSet.delete(Number(ch.id));
        refresh();
        if (typeof onChanged === "function") onChanged("remove", Number(ch.id));
      });

      row.appendChild(nameEl);
      row.appendChild(rmBtn);
      listEl.appendChild(row);
    }

    select.replaceChildren();
    const available = activeChars.filter(
      (ch) => !selectedSet.has(Number(ch.id)) && (!excluded || !excluded.has(Number(ch.id)))
    );

    if (available.length === 0) {
      const emptyOpt = document.createElement("option");
      emptyOpt.value = "";
      emptyOpt.textContent =
        activeChars.length === 0
          ? "(Chưa có nhân vật nào)"
          : "(Không còn nhân vật để thêm)";
      select.appendChild(emptyOpt);
      select.disabled = true;
      addBtn.disabled = true;
    } else {
      const placeholderOpt = document.createElement("option");
      placeholderOpt.value = "";
      placeholderOpt.textContent = "Chọn người…";
      select.appendChild(placeholderOpt);
      for (const ch of available) {
        const opt = document.createElement("option");
        opt.value = String(ch.id);
        opt.textContent = ch.name;
        select.appendChild(opt);
      }
      select.disabled = false;
      addBtn.disabled = false;
    }
  };

  addBtn.addEventListener("click", () => {
    const cid = Number(select.value);
    if (!Number.isInteger(cid) || cid <= 0) return;
    selectedSet.add(cid);
    refresh();
    if (typeof onChanged === "function") onChanged("add", cid);
  });

  refresh();

  return {
    field,
    getSelectedIds: () => Array.from(selectedSet),
    removeCharacterId: (cid) => {
      selectedSet.delete(Number(cid));
    },
    refresh,
  };
}

/**
 * Dựng khu Cốt truyện với 4 thẻ con dùng chung khung _buildWorldAreaShell.
 */
async function renderPlotLedgerSubsection(
  container,
  selectedBook,
  initialTab,
  isStaleLoad = () => false
) {
  const activeTab = PLOT_LEDGER_TABS.some((t) => t.id === initialTab)
    ? initialTab
    : "units";

  if (activeTab === "units") {
    await renderPlotUnitsSubsection(container, selectedBook, {
      isStaleLoad,
    });
    return;
  }

  if (activeTab === "threads") {
    await renderPlotThreadsSubsection(container, selectedBook, {
      isStaleLoad,
    });
    return;
  }

  if (activeTab === "undercurrent") {
    const expandFsId = _plotPendingExpandForeshadowId;
    _plotPendingExpandForeshadowId = null;
    await renderForeshadowsSubsection(container, selectedBook, {
      isStaleLoad,
      initialExpandedForeshadowId: expandFsId,
      onJumpToFact: (factId) => {
        _plotPendingExpandFactId = factId || null;
        if (typeof navigateTo === "function") {
          navigateTo("#/world/story_facts");
        }
      },
    });
    return;
  }

  const expandId = _plotPendingExpandFactId;
  _plotPendingExpandFactId = null;
  await renderStoryFactsSubsection(container, selectedBook, {
    isStaleLoad,
    initialExpandedFactId: expandId,
    onJumpToForeshadow: (foreshadowId) => {
      _plotPendingExpandForeshadowId = foreshadowId || null;
      if (typeof navigateTo === "function") {
        navigateTo("#/world/foreshadows");
      }
    },
  });
}
