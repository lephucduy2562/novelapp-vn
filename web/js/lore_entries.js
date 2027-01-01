/* ==========================================================================
   lore_entries.js — Màn hình Thế giới › Sổ thiết lập (#/world/lore_entries)
   ========================================================================== */

const _LORE_TEMPLATES = {
  "Quy tắc, phép tắc":
    "Làm được gì:\nCái giá phải trả:\nGiới hạn, điều không làm được:\nAi biết quy tắc này:",
  "Nơi chốn":
    "Ở đâu, đi tới bằng gì:\nTrông thế nào:\nAi sống, ai qua lại ở đó:\nĐiều đặc biệt:",
  "Nhóm người, phe":
    "Gồm những ai:\nMuốn gì:\nĐứng về phía ai, chống ai:\nCái giá khi theo nhóm này:",
  "Đồ vật":
    "Trông thế nào:\nCủa ai, từ đâu mà có:\nDùng để làm gì:\nGiới hạn hoặc cái giá khi dùng:",
};

const _LORE_OPEN_BRANCH_IDS = new Set();
const _LORE_FILTERS = [
  ["", null],
  ["new", "lr_filter_new"],
  ["ai", "lr_filter_ai"],
  ["secret", "lr_filter_secret"],
  ["blank", "lr_filter_blank"],
];
let _loreSearchQuery = "";
let _loreFilter = "";
let _loreInitializedBookId = null;

if (typeof _uiRegisterBookChangeCleanup === "function") {
  _uiRegisterBookChangeCleanup(() => {
    _LORE_OPEN_BRANCH_IDS.clear();
    _loreSearchQuery = "";
    _loreFilter = "";
    _loreInitializedBookId = null;
  });
}

function _loreFoldText(text) {
  return String(text || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[đĐ]/g, "d")
    .toLowerCase();
}

/** Các mục cha, từ gốc xuống. */
function _loreGetAncestors(nodesById, entry) {
  const list = [];
  const visited = new Set();
  let cur = entry ? nodesById.get(entry.parent_id) : null;
  while (cur && !visited.has(cur.id)) {
    visited.add(cur.id);
    list.unshift(cur);
    cur = nodesById.get(cur.parent_id);
  }
  return list;
}

function _loreExpandAncestors(nodesById, entryId) {
  let cur = nodesById.get(entryId);
  const visited = new Set();
  while (cur && cur.parent_id !== null && cur.parent_id !== undefined && !visited.has(cur.id)) {
    visited.add(cur.id);
    _LORE_OPEN_BRANCH_IDS.add(cur.parent_id);
    cur = nodesById.get(cur.parent_id);
  }
}

function _loreCountActiveDescendants(activeChildrenByParent, rootId) {
  let count = 0;
  const stack = (activeChildrenByParent.get(rootId) || []).slice();
  const visited = new Set();
  while (stack.length > 0) {
    const child = stack.pop();
    if (visited.has(child.id)) continue;
    visited.add(child.id);
    count += 1;
    const grand = activeChildrenByParent.get(child.id) || [];
    for (const gc of grand) stack.push(gc);
  }
  return count;
}

let _loreReloadOpenScreen = null;

function _loreSetRouteSilent(hash) {
  if (typeof window === "undefined") return;
  if (window.location.hash !== hash) {
    if (typeof _suppressHashChange !== "undefined") {
      _suppressHashChange = true;
      _suppressedHash = hash;
    }
    if (typeof _currentHash !== "undefined") {
      _currentHash = hash;
    }
    window.location.hash = hash;
  }
}

function _loreHasContent(entry) {
  return String(entry.content || "").trim().length > 0;
}

const _LORE_SWITCHES = [
  ["always_include", "Luôn đưa vào AI", "lr_ai"],
  ["author_only", "Bí mật của tác giả", "lr_secret"],
];

function _loreEl(tag, className = "", text = "") {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text) el.textContent = text;
  return el;
}

function _loreButton(className, act, text, onClick, icon = "") {
  const btn = _loreEl("button", className);
  btn.type = "button";
  if (act) btn.dataset.act = act;
  if (icon) btn.appendChild(_worldCreateIcon(icon, "ic ic-sm"));
  if (text) btn.appendChild(document.createTextNode(text));
  btn.addEventListener("click", onClick);
  return btn;
}

async function renderLoreEntriesScreen(container, selectedBook, subParam = null, isStaleLoad = () => false) {
  const listUrl = `/api/books/${selectedBook.id}/lore_entries`;
  let entriesList = [];
  let overviewData = null;
  try {
    const [entriesRes, ovRes] = await Promise.all([
      callApi(`${listUrl}?include_deleted=true`),
      callApi(`/api/books/${selectedBook.id}/overview`, { silentError: true }).catch(() => null),
    ]);
    if (isStaleLoad()) return;
    entriesList = Array.isArray(entriesRes) ? entriesRes : [];
    overviewData = ovRes;
  } catch (e) {
    return;
  }

  if (_loreInitializedBookId !== selectedBook.id) {
    _LORE_OPEN_BRANCH_IDS.clear();
    _loreSearchQuery = "";
    _loreFilter = "";
    _loreInitializedBookId = selectedBook.id;
  }

  const latestWritten = _worldFindLatestWrittenChapter(overviewData);
  const latestChapterNumber = latestWritten ? Number(latestWritten.number) : null;

  let mode = "view"; // "view" | "new" | "edit" | "trash"
  let selectedId = null;
  let newDefaultParentId = null;
  let formDraft = null;
  let formOrig = null;
  let drawnDraft = null; // bản nháp của biểu mẫu đang hiện; còn khớp thì không vẽ lại biểu mẫu
  let loadErrorTime = "";
  let loadVersion = 0;
  let filterHadItems = false;
  // Màn có thể vẽ lại lúc đang chờ máy chủ, nên việc đang chờ giữ ở đây.
  const pendingIds = new Set();
  const pendingSwitches = new Map();

  /* ---------- Đọc dữ liệu ---------- */
  const readTree = () => {
    // Cây hiện theo bảng chữ tiếng Việt, "Địa danh" đứng trước "Quy tắc"
    const sorted = entriesList.slice().sort((x, y) => x.title.localeCompare(y.title, "vi"));
    const maps = _buildWorldTreeMaps(sorted);
    return Object.assign(maps, { active: _flattenActiveTree(maps).map((r) => r.item) });
  };
  const kidsOf = (tree, entry) => tree.activeChildrenByParent.get(entry.id) || [];
  const findActive = (id) => entriesList.find((e) => e.id === id && e.deleted === 0) || null;
  const trashedRoots = () => entriesList.filter((e) => e.deleted === 1 && e.deleted_with_parent === 0);

  const matchesFilter = (tree, entry, key) => {
    if (key === "new") {
      return (
        latestChapterNumber !== null &&
        Number(entry.chronicle_chapter_number) === latestChapterNumber &&
        !entry.last_edited_at
      );
    }
    if (key === "ai") return entry.always_include === 1;
    if (key === "secret") return entry.author_only === 1;
    if (key === "blank") return !_loreHasContent(entry) && kidsOf(tree, entry).length === 0;
    return true;
  };

  const listMatches = (tree) => {
    const query = _loreFoldText(_loreSearchQuery.trim());
    return tree.active.filter(
      (e) => matchesFilter(tree, e, _loreFilter) && _loreFoldText(e.title).includes(query)
    );
  };

  /* ---------- Biểu mẫu đang mở ---------- */
  const isFormOpen = () => mode === "new" || mode === "edit";

  const startForm = (entry, parentId = null) => {
    mode = entry ? "edit" : "new";
    if (entry) selectedId = entry.id;
    else newDefaultParentId = parentId;
    formDraft = {
      title: entry ? entry.title || "" : "",
      content: entry ? entry.content || "" : "",
      parent_id: entry ? entry.parent_id ?? null : parentId,
      always_include: Boolean(entry && entry.always_include),
      author_only: Boolean(entry && entry.author_only),
    };
    formOrig = { ...formDraft };
  };

  const showView = (entryId) => {
    mode = "view";
    selectedId = entryId;
    formDraft = null;
    formOrig = null;
    _loreExpandAncestors(readTree().nodesById, entryId);
  };

  const isFormDirty = () =>
    isFormOpen() && Object.keys(formOrig).some((key) => formDraft[key] !== formOrig[key]);

  const getEditingLabel = () => {
    if (mode === "edit") {
      const cur = entriesList.find((e) => e.id === selectedId);
      return cur ? `mục ${cur.title}` : "mục";
    }
    if (mode === "new") {
      const parent = entriesList.find((e) => e.id === newDefaultParentId);
      return parent ? `một mục mới dưới ${parent.title}` : "một mục mới";
    }
    return "";
  };

  const confirmLeaveFormIfDirty = async () =>
    !isFormDirty() || _worldConfirmDiscardUnsaved(getEditingLabel());

  const showFirstOrEmpty = () => {
    const tree = readTree();
    if (tree.active.length > 0) showView((listMatches(tree)[0] || tree.active[0]).id);
    else startForm(null);
  };

  const showInitial = () => {
    const target = /^\d+$/.test(String(subParam)) ? entriesList.find((e) => e.id === Number(subParam)) : null;
    if (target && target.deleted === 1) _loreSetRouteSilent("#/world/lore_entries/trash");
    if (subParam === "trash" || (target && target.deleted === 1)) mode = "trash";
    else if (target) showView(target.id);
    else showFirstOrEmpty();
  };

  /* ---------- Khung màn ---------- */
  const headAddBtn = _loreButton("btn", "lore-new", "Thêm mục", () => {
    const tree = readTree();
    const cur = findActive(selectedId);
    const canHoldNew =
      cur &&
      !_loreHasContent(cur) &&
      kidsOf(tree, cur).length > 0 &&
      _getTreeNodeDepth(tree.nodesById, cur.id) < _WORLD_MAX_TREE_DEPTH;
    openNewForm(canHoldNew ? cur.id : cur ? cur.parent_id ?? null : null);
  }, "i-plus");

  const { screen, nextSlot, pad } = _buildWorldAreaShell({
    book: selectedBook,
    activeTab: "lore_entries",
    headActions: [headAddBtn],
  });

  const libWrap = _loreEl("div", "lib");

  const listBtn = _loreButton("btn lore-list-btn", "lore-list", "", () => {
    setListOpen(!aside.classList.contains("is-open"));
  }, "i-menu");
  listBtn.setAttribute("aria-controls", "lore-list");
  const listLabel = _loreEl("span");
  listBtn.appendChild(listLabel);
  const setListOpen = (open) => {
    aside.classList.toggle("is-open", open);
    listBtn.setAttribute("aria-expanded", open ? "true" : "false");
  };

  const aside = _loreEl("aside", "lore-list");
  aside.id = "lore-list";
  aside.setAttribute("aria-label", "Các mục của Sổ thiết lập");

  const findRow = _loreEl("div", "lore-find");
  const emptyLbl = _loreEl("span", "label-sm", "Sổ thiết lập");
  const searchLbl = _loreEl("label", "sr", "Tìm mục");
  searchLbl.setAttribute("for", "lr-q");
  const searchInput = _loreEl("input", "input");
  searchInput.type = "search";
  searchInput.id = "lr-q";
  searchInput.placeholder = "Tìm theo tiêu đề";
  searchInput.setAttribute("spellcheck", "false");
  searchInput.value = _loreSearchQuery;
  searchInput.addEventListener("input", () => {
    _loreSearchQuery = searchInput.value;
    renderList();
  });
  findRow.appendChild(emptyLbl);
  findRow.appendChild(searchLbl);
  findRow.appendChild(searchInput);
  findRow.appendChild(_worldRenderInfoIconButton("lr_page", "Sổ thiết lập"));
  aside.appendChild(findRow);

  const filterBar = _loreEl("div", "filter");
  filterBar.setAttribute("role", "group");
  filterBar.setAttribute("aria-label", "Lọc mục");
  const filterButtons = _LORE_FILTERS.map(([key, textKey]) => {
    const btn = _loreButton("", "lore-filter", `${textKey ? _worldUiMsg(textKey).title : "Tất cả"} `, () =>
      pickFilter(key)
    );
    btn.dataset.k = key || "all";
    const count = _loreEl("small");
    btn.appendChild(count);
    filterBar.appendChild(btn);
    return { key, btn, count };
  });
  aside.appendChild(filterBar);

  const treeUl = _loreEl("ul", "tree");
  aside.appendChild(treeUl);

  const sideEmpty = _loreEl("div", "empty lore-empty-side");
  const sideSketch = _uiBuildSketch("hall");
  sideEmpty.appendChild(sideSketch);
  sideEmpty.appendChild(_loreEl("p", "", _worldUiMsg("lr_empty").title));
  sideEmpty.appendChild(_loreEl("p", "", _worldUiMsg("lr_empty").body));
  aside.appendChild(sideEmpty);

  const trashNavBtn = _loreButton("link trash-link", "lore-trash", "", () => openTrashView(), "i-trash");
  const trashLabel = _loreEl("span");
  trashNavBtn.appendChild(trashLabel);
  aside.appendChild(trashNavBtn);

  const detail = _loreEl("section", "lore-det");
  detail.setAttribute("aria-label", "Chi tiết mục");
  const errorSlot = _loreEl("div");
  const detailBody = _loreEl("div", "lore-det-body");
  detail.appendChild(errorSlot);
  detail.appendChild(detailBody);

  libWrap.appendChild(listBtn);
  libWrap.appendChild(aside);
  libWrap.appendChild(detail);
  pad.appendChild(libWrap);

  /* ---------- Đi lại trong màn ---------- */
  const isNarrow = () => Boolean(listBtn.offsetParent);

  /** Vẽ lại làm rơi con trỏ thì đưa về chỗ gần nhất còn hiện trên màn. */
  const recoverFocus = (...selectors) => {
    const place = [...selectors, "#lr-edit", "#lr-back", "#lr-t"]
      .map((sel) => detailBody.querySelector(sel))
      .find((el) => el && !el.disabled);
    _worldFocusIfLost(place || headAddBtn);
  };

  /** Màn hẹp: chọn xong thì cây gập lại, bàn phím đứng ở nút mở cây. */
  const settleAfterPick = () => {
    const wasNarrow = isNarrow();
    setListOpen(false);
    if (wasNarrow) listBtn.focus();
    else recoverFocus();
    if (detail.getBoundingClientRect().top < 0) detail.scrollIntoView({ block: "start" });
  };

  const showEntry = (entryId) => {
    showView(entryId);
    _loreSetRouteSilent(`#/world/lore_entries/${entryId}`);
    renderAll();
  };

  const selectEntry = async (entryId) => {
    if (!findActive(entryId) || !(await confirmLeaveFormIfDirty()) || !findActive(entryId)) return;
    if (kidsOf(readTree(), { id: entryId }).length > 0) _LORE_OPEN_BRANCH_IDS.add(entryId);
    showEntry(entryId);
    settleAfterPick();
  };

  const pickFilter = (key) => {
    _loreFilter = key;
    filterHadItems = false;
    const matches = listMatches(readTree());
    const selected = matches.find((e) => e.id === selectedId);
    // Đang mở biểu mẫu thì chỉ đổi danh sách, không rời mục đang sửa
    if (!key || isFormOpen() || matches.length === 0 || (selected && mode === "view")) renderList();
    else showEntry((selected || matches[0]).id);
  };

  const openNewForm = async (parentId) => {
    if (!(await confirmLeaveFormIfDirty())) return;
    startForm(null, parentId);
    setListOpen(false);
    renderAll();
    detailBody.querySelector("#lr-t").focus();
  };

  const openEditForm = (entryId, focusSel = "#lr-c") => {
    const entry = findActive(entryId);
    if (!entry || pendingIds.has(entryId)) return;
    startForm(entry);
    setListOpen(false);
    renderAll();
    detailBody.querySelector(focusSel).focus();
  };

  const openTrashView = async () => {
    if (!(await confirmLeaveFormIfDirty())) return;
    mode = "trash";
    formDraft = null;
    formOrig = null;
    _loreSetRouteSilent("#/world/lore_entries/trash");
    renderAll();
    settleAfterPick();
  };

  /* ---------- Ghi và tải lại ---------- */
  const reloadEntries = async () => {
    const version = ++loadVersion;
    let fresh;
    try {
      fresh = await callApi(`${listUrl}?include_deleted=true`, { silentError: true });
    } catch (e) {
      if (isStaleLoad() || version !== loadVersion) return;
      loadErrorTime = _worldFormatClockVi(new Date().toISOString());
      renderAll();
      return;
    }
    if (isStaleLoad() || version !== loadVersion) return;
    entriesList = Array.isArray(fresh) ? fresh : [];
    loadErrorTime = "";
    renderAll();
  };

  /**
   * Máy chủ đã ghi xong: hiện ngay theo điều vừa ghi rồi mới tải lại, nên tải lại hỏng cũng không hiện bản cũ.
   * Đã rời màn thì chỉ tải lại nếu một màn Sổ thiết lập khác đang mở.
   */
  const refreshAfterWrite = async () => {
    if (isStaleLoad()) {
      if (_loreReloadOpenScreen) await _loreReloadOpenScreen();
      return;
    }
    renderAll();
    await reloadEntries();
  };

  const mergeEntry = (saved, extra = {}) => {
    const found = entriesList.find((e) => e.id === saved.id);
    if (found) Object.assign(found, saved, extra);
    else entriesList.push({ deleted: 0, deleted_with_parent: 0, ...saved, ...extra });
  };

  const setBranchDeleted = (entryId, deleted) => {
    const { nodesById, childrenByParent } = _buildWorldTreeMaps(entriesList);
    const root = nodesById.get(entryId);
    if (!root) return;
    root.deleted = deleted ? 1 : 0;
    if (deleted) root.deleted_at = new Date().toISOString();
    const visit = (parentId) => {
      for (const kid of childrenByParent.get(parentId) || []) {
        if (deleted ? kid.deleted === 1 : kid.deleted_with_parent !== 1) continue;
        kid.deleted = deleted ? 1 : 0;
        kid.deleted_with_parent = deleted ? 1 : 0;
        visit(kid.id);
      }
    };
    visit(entryId);
  };

  /** Chạy một việc ghi của một mục; đang chờ thì khóa các nút của mục ấy, kể cả khi màn vẽ lại. */
  const runForEntry = async (entryId, action) => {
    if (pendingIds.has(entryId)) return;
    pendingIds.add(entryId);
    if (!isStaleLoad()) renderAll();
    try {
      await action();
    } catch (e) {
      // callApi đã báo lỗi
    } finally {
      pendingIds.delete(entryId);
      if (!isStaleLoad()) {
        renderAll();
        recoverFocus("#lr-more");
      }
    }
  };

  const undeleteEntry = async (entryId, title, kidCount) => {
    await callApi(`/api/lore_entries/${entryId}/undelete`, { method: "POST" });
    setBranchDeleted(entryId, false);
    showToast(
      (kidCount > 0
        ? _worldUiMsg("lr_restored_branch", { title, k: kidCount })
        : _worldUiMsg("lr_restored", { title })
      ).title
    );
  };

  const trashEntry = (entry) =>
    runForEntry(entry.id, async () => {
      const kidCount = _countTreeActiveDescendants(readTree().childrenByParent, entry.id);
      await callApi(`/api/lore_entries/${entry.id}`, { method: "DELETE" });
      setBranchDeleted(entry.id, true);
      if (!isStaleLoad() && mode === "view" && !findActive(selectedId)) {
        if (findActive(entry.parent_id)) showView(entry.parent_id);
        else showFirstOrEmpty();
        _loreSetRouteSilent(`#/world/lore_entries${mode === "view" ? `/${selectedId}` : ""}`);
      }
      const msg =
        kidCount > 0
          ? _worldUiMsg("lr_trashed_branch", { title: entry.title, k: kidCount })
          : _worldUiMsg("lr_trashed", { title: entry.title });
      showToast(msg.title, {
        undoLabel: msg.button || "Hoàn tác",
        onUndo: async () => {
          try {
            await undeleteEntry(entry.id, entry.title, kidCount);
          } catch (e) {
            return; // callApi đã báo lỗi
          }
          if (!isStaleLoad() && !isFormDirty() && findActive(entry.id)) showEntry(entry.id);
          await refreshAfterWrite();
        },
      });
      await refreshAfterWrite();
    });

  /* ---------- Cây mục ---------- */
  const lowerFirst = (text) => text.charAt(0).toLowerCase() + text.slice(1);

  const buildTreeButton = (tree, entry, { flat, isOpen = false, kids = [] }) => {
    const btn = _loreEl("button", `tn${isOpen ? " open" : ""}`);
    btn.type = "button";
    btn.id = `lr-n-${entry.id}`;
    btn.dataset.act = "lore-pick";
    btn.dataset.id = String(entry.id);
    if ((mode === "view" || mode === "edit") && selectedId === entry.id) btn.setAttribute("aria-current", "true");

    if (!flat) {
      const tw = _loreEl("span", "tw");
      if (kids.length > 0) {
        tw.appendChild(_worldCreateIcon("i-chev", "ic ic-sm chev"));
        btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
      }
      btn.appendChild(tw);
    }

    const main = _loreEl("span", "tn-t");
    main.appendChild(_loreEl("b", "", entry.title));
    const parts = _LORE_FILTERS.filter(([key]) => key && matchesFilter(tree, entry, key)).map(([key, textKey]) =>
      _loreEl(key === "new" ? "em" : "span", "", lowerFirst(_worldUiMsg(textKey).title))
    );
    const parent = flat ? tree.nodesById.get(entry.parent_id) : null;
    if (parent) parts.push(_loreEl("span", "", `thuộc ${parent.title}`));
    if (parts.length > 0) {
      const note = _loreEl("small");
      parts.forEach((part, i) => {
        note.appendChild(document.createTextNode(i > 0 ? ", " : " "));
        note.appendChild(part);
      });
      main.appendChild(note);
    }
    btn.appendChild(main);

    if (!flat && kids.length > 0) {
      const count = _loreEl("small", "tn-m", String(_loreCountActiveDescendants(tree.activeChildrenByParent, entry.id)));
      count.appendChild(_loreEl("span", "sr", " mục con"));
      btn.appendChild(count);
    }

    btn.addEventListener("click", () => {
      if (!flat && kids.length > 0 && mode === "view" && selectedId === entry.id) {
        if (!_LORE_OPEN_BRANCH_IDS.delete(entry.id)) _LORE_OPEN_BRANCH_IDS.add(entry.id);
        renderList();
      } else {
        selectEntry(entry.id);
      }
    });
    return btn;
  };

  const renderList = () => {
    const tree = readTree();
    const hasActive = tree.active.length > 0;
    const trashCount = trashedRoots().length;

    if (_loreFilter) {
      const left = tree.active.some((e) => matchesFilter(tree, e, _loreFilter));
      // Mục cuối cùng của bộ lọc vừa được xử lý xong thì trở lại cả danh sách
      if (filterHadItems && !left) _loreFilter = "";
      filterHadItems = left;
    }

    listLabel.textContent = _worldUiMsg("lr_list_open", { k: tree.active.length }).title;
    trashLabel.textContent = `Thùng rác (${trashCount})`;
    if (mode === "trash") trashNavBtn.setAttribute("aria-current", "true");
    else trashNavBtn.removeAttribute("aria-current");
    trashNavBtn.hidden = !hasActive && trashCount === 0;

    libWrap.classList.toggle("is-empty", !hasActive);
    emptyLbl.hidden = hasActive;
    for (const el of [listBtn, searchLbl, searchInput, filterBar, treeUl]) el.hidden = !hasActive;
    sideEmpty.hidden = hasActive;
    // Màn thùng rác đã có hình của nó, mỗi màn trống chỉ một hình
    sideSketch.hidden = mode === "trash";

    for (const { key, btn, count } of filterButtons) {
      btn.setAttribute("aria-pressed", key === _loreFilter ? "true" : "false");
      count.textContent = String(tree.active.filter((e) => matchesFilter(tree, e, key)).length);
    }

    const buildBranch = (parentId) =>
      (tree.activeChildrenByParent.get(parentId) || []).map((entry) => {
        const kids = kidsOf(tree, entry);
        const isOpen = kids.length > 0 && _LORE_OPEN_BRANCH_IDS.has(entry.id);
        const li = _loreEl("li");
        li.appendChild(buildTreeButton(tree, entry, { flat: false, isOpen, kids }));
        if (isOpen) {
          const sub = _loreEl("ul");
          sub.replaceChildren(...buildBranch(entry.id));
          li.appendChild(sub);
        }
        return li;
      });

    const isSearching = _loreSearchQuery.trim() !== "";
    let rows;
    if (!_loreFilter && !isSearching) {
      rows = buildBranch(null);
    } else {
      rows = listMatches(tree).map((entry) => {
        const li = _loreEl("li");
        li.appendChild(buildTreeButton(tree, entry, { flat: true }));
        return li;
      });
      if (rows.length === 0) {
        const msg = _worldUiMsg("lr_no_match");
        rows = [_loreEl("li", "w-small lore-tree-empty", isSearching ? `${msg.title} ${msg.body}` : msg.title)];
      }
    }
    _uiKeepFocus(treeUl, () => treeUl.replaceChildren(...rows));
  };

  /* ---------- Biểu mẫu thêm, sửa ---------- */
  const drawForm = () => {
    const tree = readTree();
    const draft = formDraft;
    const isEdit = mode === "edit";
    const entryId = isEdit ? selectedId : null;
    const entry = isEdit ? tree.nodesById.get(entryId) : null;
    const isFirst = !isEdit && tree.active.length === 0;

    const parentNode = isEdit ? null : tree.nodesById.get(draft.parent_id);
    const path = isEdit
      ? _loreGetAncestors(tree.nodesById, entry)
      : parentNode
        ? [..._loreGetAncestors(tree.nodesById, parentNode), parentNode]
        : [];
    const pathText = path.map((e) => e.title).join(" › ") || "Mục gốc";
    detailBody.appendChild(_loreEl("div", "det-path", isFirst ? "Mục đầu tiên" : pathText));
    detailBody.appendChild(_loreEl("h2", "pl-title", isEdit ? `Sửa: ${entry.title}` : "Mục mới"));

    const form = _loreEl("form", "fb-edit lore-form");
    form.autocomplete = "off";

    const buildField = (control, label, infoKey) => {
      const field = _loreEl("div", "field");
      const lbl = _loreEl("label", "f-label", label);
      lbl.setAttribute("for", control.id);
      lbl.appendChild(_worldRenderInfoIconButton(infoKey, label));
      const slot = _loreEl("div");
      field.appendChild(lbl);
      field.appendChild(control);
      field.appendChild(slot);
      const showError = (msg) => {
        slot.replaceChildren(...(msg ? [_worldMakeInlineFieldError(`${control.id}-e`, msg)] : []));
        if (msg) {
          control.setAttribute("aria-invalid", "true");
          control.setAttribute("aria-describedby", `${control.id}-e`);
        } else {
          control.removeAttribute("aria-invalid");
          control.removeAttribute("aria-describedby");
        }
      };
      return { field, control, showError };
    };

    const titleInput = _loreEl("input", "input");
    titleInput.type = "text";
    titleInput.id = "lr-t";
    titleInput.placeholder = "Ví dụ: Chợ huyện";
    titleInput.setAttribute("spellcheck", "false");
    titleInput.value = draft.title;
    const titleField = buildField(titleInput, "Tiêu đề", "lr_title");

    const parentSelect = _loreEl("select", "input select");
    parentSelect.id = "lr-p";
    for (const item of _getValidTreeParentOptions(tree, entryId)) {
      const opt = _loreEl("option", "", item.label);
      opt.value = item.value;
      opt.selected = item.value === String(draft.parent_id ?? "");
      parentSelect.appendChild(opt);
    }
    const parentField = buildField(parentSelect, "Mục cha", "lr_parent");

    const contentInput = _loreEl("textarea", "textarea autogrow");
    contentInput.id = "lr-c";
    contentInput.rows = 8;
    contentInput.placeholder =
      "Viết như ghi chú cho chính mình. Chọn một khuôn ở trên nếu chưa biết bắt đầu từ đâu.";
    contentInput.setAttribute("spellcheck", "false");
    contentInput.value = draft.content;
    const contentField = buildField(contentInput, "Nội dung", "lr_content");
    const fields = [titleField, parentField, contentField];

    const top = _loreEl("div", "pl-two");
    top.appendChild(titleField.field);
    if (!isFirst) top.appendChild(parentField.field);
    form.appendChild(top);

    const tplRow = _loreEl("div", "tpl");
    const tplLbl = _loreEl("span", "f-label", "Bắt đầu từ khuôn");
    tplLbl.appendChild(_worldRenderInfoIconButton("lr_tpl", "Khuôn gợi ý"));
    tplRow.appendChild(tplLbl);
    for (const [name, text] of Object.entries(_LORE_TEMPLATES)) {
      const btn = _loreButton("link", "lore-tpl", name, () => {
        contentInput.value = contentInput.value ? `${contentInput.value}\n${text}` : text;
        contentInput.dispatchEvent(new Event("input"));
        contentInput.focus();
      });
      btn.dataset.k = name;
      tplRow.appendChild(btn);
    }
    form.appendChild(tplRow);
    form.appendChild(contentField.field);

    const flags = _loreEl("div", "flags");
    for (const [key, label, infoKey] of _LORE_SWITCHES) {
      const pair = _loreEl("span", "flag-pair");
      pair.appendChild(
        _uiRenderSwitch({
          label,
          checked: draft[key],
          onChange: (next) => {
            draft[key] = Boolean(next);
            updateSaveMark();
          },
        })
      );
      pair.appendChild(_worldRenderInfoIconButton(infoKey, label));
      flags.appendChild(pair);
    }
    form.appendChild(flags);

    const serverErrSlot = _loreEl("div");
    form.appendChild(serverErrSlot);

    const foot = _loreEl("div", "fb-foot");
    const saveBtn = _loreEl("button", "btn btn-primary", isEdit ? "Lưu" : "Lưu mục");
    saveBtn.type = "submit";
    saveBtn.dataset.editSave = "true";
    const cancelBtn = _loreButton("btn", "lore-cancel", "Thôi", () => {
      if (findActive(selectedId)) showView(selectedId);
      else showFirstOrEmpty();
      if (mode === "view" && window.location.hash.endsWith("/trash")) {
        _loreSetRouteSilent(`#/world/lore_entries/${selectedId}`);
      }
      renderAll();
      recoverFocus();
    });
    foot.appendChild(saveBtn);
    foot.appendChild(cancelBtn);
    foot.appendChild(_loreEl("span", "spacer"));
    const saveMarkEl = isEdit ? _uiRenderSaveMark({ state: "saved", timeText: "" }) : null;
    if (saveMarkEl) foot.appendChild(saveMarkEl);
    form.appendChild(foot);

    const updateSaveMark = () => {
      if (!saveMarkEl) return;
      // Chưa sửa gì thì chưa có lần lưu nào để báo
      saveMarkEl.hidden = !isFormDirty();
      _uiUpdateSaveMark(saveMarkEl, { state: "dirty", timeText: "Có chữ chưa lưu" });
    };

    titleInput.addEventListener("input", () => {
      draft.title = titleInput.value;
      titleField.showError(null);
      updateSaveMark();
    });
    parentSelect.addEventListener("change", () => {
      draft.parent_id = parentSelect.value === "" ? null : Number(parentSelect.value);
      parentField.showError(null);
      updateSaveMark();
    });
    contentInput.addEventListener("input", () => {
      draft.content = contentInput.value;
      contentField.showError(null);
      _uiAutoGrowTextarea(contentInput);
      updateSaveMark();
    });

    const errorPlaces = {
      lr_title_empty: [titleField, "lr_title_empty"],
      lr_title_long: [titleField, "lr_title_long"],
      lr_content_long: [contentField, "lr_content_long"],
      er_parent_loop: [parentField, "lr_parent_self"],
      lr_depth: [parentField, "lr_depth"],
    };
    const showFieldError = (code) => {
      const [place, textKey] = errorPlaces[code];
      place.showError(_worldUiMsg(textKey));
      place.control.focus();
    };

    let saving = false;
    const setSaving = (on) => {
      saving = on;
      saveBtn.disabled = on;
      cancelBtn.disabled = on;
    };

    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (saving) return;
      for (const f of fields) f.showError(null);
      serverErrSlot.replaceChildren();

      const title = draft.title.trim();
      const content = draft.content.trim();
      if (!title) return showFieldError("lr_title_empty");
      if (title.length > 200) return showFieldError("lr_title_long");
      if (content.length > 10000) return showFieldError("lr_content_long");

      const sent = { ...draft };
      setSaving(true);
      let saved;
      try {
        saved = await callApi(isEdit ? `/api/lore_entries/${entryId}` : listUrl, {
          method: isEdit ? "PUT" : "POST",
          body: {
            title,
            content,
            parent_id: sent.parent_id,
            always_include: sent.always_include ? 1 : 0,
            author_only: sent.author_only ? 1 : 0,
          },
          silentError: true,
        });
      } catch (err) {
        setSaving(false);
        const text = _uiGetUserErrorText(err, "er_unknown");
        if (isStaleLoad() || formDraft !== draft) {
          showToast(text, true);
        } else if (err && errorPlaces[err.code]) {
          showFieldError(err.code);
        } else {
          serverErrSlot.appendChild(_uiRenderMessage({ kind: "err", title: text }));
          _worldFocusIfLost(saveBtn);
        }
        return;
      }
      setSaving(false);
      mergeEntry(saved, isEdit ? { last_edited_at: new Date().toISOString() } : {});
      // Trong lúc chờ lưu, người dùng có thể đã gõ tiếp hoặc đã bỏ biểu mẫu này để sang mục khác
      if (!isStaleLoad() && formDraft === draft) {
        const typedMore = Object.keys(sent).some((key) => draft[key] !== sent[key]);
        if (typedMore) {
          if (!isEdit) drawnDraft = null;
          mode = "edit";
          selectedId = saved.id;
          formOrig = sent;
        } else {
          showView(saved.id);
        }
        if (!isEdit) _loreSetRouteSilent(`#/world/lore_entries/${saved.id}`);
        renderAll();
        if (typedMore) updateSaveMark();
        recoverFocus();
      }
      showToast(_worldUiMsg(isEdit ? "lr_saved" : "lr_added", { title: saved.title }).title);
      await refreshAfterWrite();
    });

    detailBody.appendChild(form);
    _uiAutoGrowTextarea(contentInput);
    updateSaveMark();
  };

  /* ---------- Thùng rác ---------- */
  const drawTrash = () => {
    const { nodesById, childrenByParent, active } = readTree();
    const roots = trashedRoots();

    detailBody.appendChild(_loreEl("h2", "pl-title", "Thùng rác của Sổ thiết lập"));
    detailBody.appendChild(_loreEl("p", "pl-note", _worldUiMsg("lr_trash_intro").title));
    if (roots.length === 0) detailBody.appendChild(_uiRenderEmpty({ title: _worldUiMsg("lr_trash_empty").title }));

    for (const entry of roots) {
      const row = _loreEl("div", "cn-trash-item");
      const kidCount = _countTreeTrashedWithParentDescendants(childrenByParent, entry.id);
      const path = _loreGetAncestors(nodesById, entry).map((e) => e.title).join(" › ") || "Mục gốc";
      const left = _loreEl("div");
      left.appendChild(_loreEl("b", "", entry.title));
      const noteKey = !entry.deleted_at ? "lr_trash_row_no_date" : kidCount > 0 ? "lr_trash_row_kids" : "lr_trash_row";
      left.appendChild(
        _loreEl(
          "small",
          "",
          _worldUiMsg(noteKey, {
            path,
            date: entry.deleted_at ? _worldFormatShortDateVi(entry.deleted_at) : "",
            k: kidCount,
          }).title
        )
      );

      const right = _loreEl("div", "ev-r");
      const parent = nodesById.get(entry.parent_id);
      const parentTrashed = Boolean(parent && parent.deleted === 1);
      const restoreBtn = _loreButton("btn btn-sm", "lore-restore", "Lấy lại", () => {
        if (parentTrashed) return;
        runForEntry(entry.id, async () => {
          await undeleteEntry(entry.id, entry.title, kidCount);
          await refreshAfterWrite();
        });
      }, "i-undo");
      restoreBtn.id = `lr-r-${entry.id}`;
      restoreBtn.disabled = pendingIds.has(entry.id);
      if (parentTrashed) {
        const lockWrap = _loreEl("span", "locked");
        const why = _loreEl("span", "locked-why");
        _uiBindLockedButton(restoreBtn, why, _worldUiMsg("lr_restore_parent_first", { parent: parent.title }).title);
        lockWrap.appendChild(restoreBtn);
        lockWrap.appendChild(why);
        right.appendChild(lockWrap);
      } else {
        right.appendChild(restoreBtn);
      }

      const purgeBtn = _loreButton("btn btn-sm btn-quiet", "lore-purge", "Xóa hẳn…", async () => {
        const all = _getTreeAllDescendants(childrenByParent, entry.id);
        const body = all.length > 0
          ? _worldUiMsg("lr_purge_body_branch", { k: all.length })
          : _worldUiMsg("lr_purge_body");
        const ok = await _uiConfirm({
          title: _worldUiMsg("lr_purge_title", { title: entry.title }).title,
          body: [body.title, body.body].filter(Boolean),
          confirmLabel: "Xóa hẳn",
          cancelLabel: "Thôi",
          danger: true,
          dangerIcon: "i-trash",
          trigger: purgeBtn,
        });
        if (!ok) return;
        runForEntry(entry.id, async () => {
          await callApi(`/api/lore_entries/${entry.id}/purge`, { method: "POST" });
          const gone = new Set([entry.id, ...all.map((e) => e.id)]);
          entriesList = entriesList.filter((e) => !gone.has(e.id));
          showToast(_worldUiMsg("lr_purged", { title: entry.title }).title);
          await refreshAfterWrite();
        });
      });
      purgeBtn.id = `lr-x-${entry.id}`;
      purgeBtn.disabled = pendingIds.has(entry.id);
      right.appendChild(purgeBtn);
      row.appendChild(left);
      row.appendChild(right);
      detailBody.appendChild(row);
    }

    if (active.length > 0) {
      const back = _loreButton("btn lore-back", "lore-back", "Về các mục", () =>
        selectEntry((findActive(selectedId) || listMatches(readTree())[0] || active[0]).id)
      );
      back.id = "lr-back";
      detailBody.appendChild(back);
    }
  };

  /* ---------- Nội dung một mục ---------- */
  const syncSwitch = (entryId, key) => {
    const entry = findActive(entryId);
    const btn = detailBody.querySelector(`#lr-sw-${key}`);
    if (!entry || !btn || mode !== "view" || selectedId !== entryId) return;
    const waiting = pendingSwitches.get(`${entryId}:${key}`);
    const on = waiting === undefined ? entry[key] === 1 : waiting;
    btn.setAttribute("aria-checked", on ? "true" : "false");
    btn.querySelector(".state").textContent = on ? "Bật" : "Tắt";
    btn.disabled = waiting !== undefined;
    if (!btn.disabled) _worldFocusIfLost(btn);
  };

  const saveSwitch = async (entryId, key, next) => {
    const pendingKey = `${entryId}:${key}`;
    if (pendingSwitches.has(pendingKey)) return;
    pendingSwitches.set(pendingKey, next);
    syncSwitch(entryId, key);
    let saved;
    try {
      saved = await callApi(`/api/lore_entries/${entryId}`, {
        method: "PUT",
        body: { [key]: next ? 1 : 0 },
        silentError: true,
      });
    } catch (err) {
      showToast(_uiGetUserErrorText(err, "er_unknown"), true);
    }
    pendingSwitches.delete(pendingKey);
    if (saved) mergeEntry(saved, { last_edited_at: new Date().toISOString() });
    syncSwitch(entryId, key);
    if (!saved) return;
    showToast(_worldUiMsg("lr_saved", { title: saved.title }).title);
    await refreshAfterWrite();
  };

  const drawView = (entry) => {
    const tree = readTree();
    const kids = kidsOf(tree, entry);
    const busy = pendingIds.has(entry.id);

    const pathDiv = _loreEl("div", "det-path");
    const ancestors = _loreGetAncestors(tree.nodesById, entry);
    if (ancestors.length === 0) pathDiv.textContent = "Mục gốc";
    ancestors.forEach((parent, i) => {
      if (i > 0) pathDiv.appendChild(document.createTextNode(" › "));
      const link = _loreButton("link", "", parent.title, () => selectEntry(parent.id));
      link.id = `lr-a-${parent.id}`;
      pathDiv.appendChild(link);
    });
    detailBody.appendChild(pathDiv);

    const head = _loreEl("div", "det-h");
    head.appendChild(_loreEl("h2", "pl-title", entry.title));
    const editBtn = _loreButton("btn", "lore-edit", "Sửa", () => openEditForm(entry.id), "i-pen");
    editBtn.id = "lr-edit";
    editBtn.disabled = busy;
    head.appendChild(editBtn);

    const moreBtn = _loreEl("button", "btn btn-icon");
    moreBtn.type = "button";
    moreBtn.id = "lr-more";
    moreBtn.dataset.act = "lore-menu";
    moreBtn.disabled = busy;
    moreBtn.setAttribute("aria-label", "Việc với mục này");
    moreBtn.setAttribute("aria-haspopup", "menu");
    moreBtn.appendChild(_worldCreateIcon("i-more", "ic"));
    moreBtn.addEventListener("click", () => {
      const atMaxDepth = _getTreeNodeDepth(tree.nodesById, entry.id) >= _WORLD_MAX_TREE_DEPTH;
      _uiOpenMenu(moreBtn, [
        {
          label: "Thêm mục con",
          icon: "i-plus",
          disabledReason: atMaxDepth ? _worldUiMsg("lr_depth").title : "",
          onSelect: () => openNewForm(entry.id),
        },
        {
          label: "Chuyển sang mục cha khác",
          icon: "i-arrow",
          onSelect: () => openEditForm(entry.id, "#lr-p"),
        },
        {
          label: "Bỏ vào thùng rác",
          icon: "i-trash",
          danger: true,
          onSelect: () => trashEntry(entry),
        },
      ]);
    });
    head.appendChild(moreBtn);
    detailBody.appendChild(head);

    // Hai công tắc lưu ngay
    const flags = _loreEl("div", "flags");
    for (const [key, label, infoKey] of _LORE_SWITCHES) {
      const pair = _loreEl("span", "flag-pair");
      const waiting = pendingSwitches.get(`${entry.id}:${key}`);
      const btn = _uiRenderSwitch({
        label,
        checked: waiting === undefined ? entry[key] === 1 : waiting,
        onChange: (next) => saveSwitch(entry.id, key, next),
      });
      btn.id = `lr-sw-${key}`;
      btn.disabled = waiting !== undefined;
      pair.appendChild(btn);
      pair.appendChild(_worldRenderInfoIconButton(infoKey, label));
      flags.appendChild(pair);
    }
    detailBody.appendChild(flags);

    // Mục do Biên niên thêm, chưa sửa tay lần nào
    if (entry.chronicle_chapter_number && !entry.last_edited_at) {
      const msg = _worldUiMsg("lr_by_chronicle", { n: entry.chronicle_chapter_number });
      detailBody.appendChild(
        _uiRenderMessage({
          kind: "info",
          title: msg.title,
          body: msg.body,
          buttonLabel: entry.chronicle_chapter_id ? msg.button : null,
          onButton: () => navigateTo(`#/chapters/${entry.chronicle_chapter_id}/findings/ledger_changes`),
        })
      );
    }

    if (_loreHasContent(entry)) {
      detailBody.appendChild(_loreEl("p", "lore-prose", entry.content.trim()));
    } else if (kids.length > 0) {
      const msg = _worldUiMsg("lr_group");
      detailBody.appendChild(_loreEl("p", "pl-note", `${msg.title} ${msg.body}`));
    } else {
      const msg =
        entry.always_include === 1
          ? _worldUiMsg("lr_no_content_ai", { tpl: "Nơi chốn" })
          : _worldUiMsg("lr_no_content");
      detailBody.appendChild(
        _uiRenderMessage({
          kind: "info",
          title: msg.title,
          body: msg.body,
          buttonLabel: msg.button,
          onButton: () => openEditForm(entry.id),
        })
      );
    }

    if (kids.length > 0) {
      detailBody.appendChild(_loreEl("h3", "pl-h", `Mục con (${kids.length})`));
      const list = _loreEl("ul", "lore-kids");
      for (const kid of kids) {
        const li = _loreEl("li");
        const link = _loreButton("link", "lore-kid", kid.title, () => selectEntry(kid.id));
        link.id = `lr-k-${kid.id}`;
        li.appendChild(link);
        const kidCount = kidsOf(tree, kid).length;
        const note = _loreHasContent(kid)
          ? kid.content.trim().split("\n")[0]
          : kidCount > 0
            ? `${kidCount} mục con`
            : lowerFirst(_worldUiMsg("lr_filter_blank").title);
        li.appendChild(_loreEl("small", "", note));
        list.appendChild(li);
      }
      detailBody.appendChild(list);
    }

    const lastEdit = entry.last_edited_at
      ? _worldUiMsg("lr_last_edit", { time: _worldFormatRelativeTimeVi(entry.last_edited_at) }).title
      : _worldUiMsg("lr_never_edited").title;
    const foot = _loreEl("p", "w-small lore-foot", `${lastEdit} `);
    const historyBtn = _loreButton("link", "", "Xem lịch sử sửa", () => _worldOpenHistory("lore_entry"));
    historyBtn.id = "lr-history";
    foot.appendChild(historyBtn);
    detailBody.appendChild(foot);
  };

  /* ---------- Cả màn ---------- */
  const mountNextBar = () => {
    const tree = readTree();
    const firstAiNoContent = tree.active.find(
      (e) => matchesFilter(tree, e, "ai") && matchesFilter(tree, e, "blank")
    );
    const newCount = tree.active.filter((e) => matchesFilter(tree, e, "new")).length;
    const newParent = findActive(newDefaultParentId);
    const editing = entriesList.find((e) => e.id === selectedId);
    const what =
      mode === "edit"
        ? editing ? `sửa mục ${editing.title}` : "sửa mục"
        : newParent ? `thêm một mục dưới ${newParent.title}` : "thêm một mục mới";
    _worldMountNextBar(
      nextSlot,
      "lore",
      {
        editing: isFormOpen() ? { what } : false,
        trash_view: mode === "trash" ? { k: trashedRoots().length } : false,
        empty: tree.active.length === 0,
        ai_no_content: firstAiNoContent ? { title: firstAiNoContent.title } : false,
        chronicle_new: newCount > 0 ? { k: newCount, n: latestChapterNumber } : false,
      },
      { a: tree.active.filter((e) => matchesFilter(tree, e, "ai")).length },
      (chosen) => {
        if (!chosen) return;
        if (chosen.id === "empty") {
          const titleInput = detailBody.querySelector("#lr-t");
          if (titleInput) titleInput.focus();
        } else if (chosen.id === "ai_no_content") {
          selectEntry(firstAiNoContent.id);
        } else if (chosen.id === "chronicle_new") {
          _loreSearchQuery = "";
          searchInput.value = "";
          pickFilter("new");
          settleAfterPick();
        }
      }
    );
  };

  const drawDetail = () => {
    detailBody.replaceChildren();
    if (mode === "trash") drawTrash();
    else if (isFormOpen()) drawForm();
    else drawView(findActive(selectedId));
  };

  const renderAll = () => {
    if (mode === "view" && !findActive(selectedId)) showFirstOrEmpty();
    mountNextBar();
    renderList();
    errorSlot.replaceChildren(
      ...(loadErrorTime
        ? [
            _uiRenderLoadError({
              timeText: loadErrorTime,
              onReload: async () => {
                await reloadEntries();
                recoverFocus();
              },
            }),
          ]
        : [])
    );
    // Biểu mẫu đang mở thì để yên, chữ và con trỏ không bị động tới
    if (isFormOpen() && drawnDraft === formDraft) return;
    drawnDraft = formDraft;
    _uiKeepFocus(detailBody, drawDetail);
    _uiSyncScreenEditingState(screen, detailBody.querySelector(".fb-edit"));
  };

  showInitial();
  _worldRegisterDirtyGuard(isFormDirty, getEditingLabel);
  _loreReloadOpenScreen = async () => {
    if (!isStaleLoad()) await reloadEntries();
  };

  setListOpen(false);
  renderAll();
  if (isStaleLoad()) return;
  container.replaceChildren(screen);
}
