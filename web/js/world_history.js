/* ==========================================================================
   world_history.js — Màn hình Thế giới › Lịch sử sửa (#/world/edit_history)
   ========================================================================== */

const _WORLD_HISTORY_KIND_LABELS = {
  setting_profile: "Hồ sơ bối cảnh",
  fixed_fact: "Điều luôn đúng",
  lore_entry: "Sổ thiết lập",
};

const _WORLD_HISTORY_PROFILE_FIELD_LABELS = {
  ...Object.fromEntries(_WORLD_SETTING_QUESTIONS.map((q) => [q.field, q.name])),
  narrative_pov: "Ngôi kể",
  pov_character_id: "Người kể",
  calendar_kind: "Lịch",
  calendar_start_date: "Ngày mở đầu",
  custom_year_start: "Năm tự đặt",
  custom_year_template: "Cách ghi năm",
};

const _WORLD_HISTORY_FIELD_LABELS = {
  author_only: "Bí mật của tác giả",
  always_include: "Luôn đưa vào AI",
  parent_id: "Mục cha",
  title: "Tiêu đề",
  content: "Nội dung",
};

const _WORLD_HISTORY_FILTERS = [["all", "Tất cả"], ...Object.entries(_WORLD_HISTORY_KIND_LABELS)];

// Bộ lọc mà nơi mở màn chọn sẵn; dùng một lần rồi trở về Tất cả.
let _worldHistoryStartFilter = "all";

function _worldOpenHistory(kind) {
  _worldHistoryStartFilter = kind;
  navigateTo("#/world/edit_history");
}

function _whFormatCalendarObject(obj) {
  if (!obj || typeof obj !== "object") return "";
  if (obj.calendar_kind !== "solar") return "Không lịch";
  const parts = ["Dương lịch"];
  if (obj.calendar_start_date) {
    parts.push(_worldFormatIsoDateVi(obj.calendar_start_date));
  }
  if (
    obj.custom_year_start !== null &&
    obj.custom_year_start !== undefined &&
    obj.custom_year_template
  ) {
    parts.push(
      String(obj.custom_year_template).replace(/\{n\}/g, String(obj.custom_year_start))
    );
  }
  return parts.join(" · ");
}

function _whFormatProfileValue(field, val, titleOverride) {
  if (field === "calendar_kind") {
    return _whFormatCalendarObject(val);
  }
  if (val === null || val === undefined || val === "") {
    return _worldUiMsg("pf_unset", null, "Chưa chọn").title;
  }
  if (_WORLD_SETTING_QUESTIONS.some((q) => q.field === field)) {
    return _worldSettingAnswerText(field, val);
  }
  if (field === "narrative_pov") {
    return _findOptionLabel(WORLD_NARRATIVE_POV_OPTIONS, val) || String(val);
  }
  if (field === "pov_character_id") {
    return titleOverride || _worldUiMsg("hs_gone", null, "mục đã xóa hẳn").title;
  }
  return String(val);
}

function _whFormatFieldValue(row, side) {
  const val = side === "before" ? row.before : row.after;
  const titleOverride = side === "before" ? row.before_title : row.after_title;
  if (row.target_table === "setting_profile") {
    return _whFormatProfileValue(row.field, val, titleOverride);
  }
  if (row.field === "author_only" || row.field === "always_include") {
    return val ? "Bật" : "Tắt";
  }
  if (row.field === "parent_id") {
    if (val === null || val === undefined || val === "") return "(Gốc)";
    return titleOverride || _worldUiMsg("hs_gone", null, "mục đã xóa hẳn").title;
  }
  if (val === null || val === undefined) return "";
  return String(val);
}

function _whExtractWholeRowContent(row, side) {
  const obj = side === "before" ? row.before : row.after;
  if (!obj || typeof obj !== "object") return "";
  if (row.target_table === "fixed_fact") {
    return String(obj.content || "");
  }
  if (row.target_table === "lore_entry") {
    const content = String(obj.content || "").trim();
    return content || String(obj.title || "");
  }
  return "";
}

function _whGetRowTitle(row) {
  if (row.target_table === "setting_profile") {
    if (row.field === "calendar_kind") {
      const b = row.before && typeof row.before === "object" ? row.before : {};
      const a = row.after && typeof row.after === "object" ? row.after : {};
      const kindSame = b.calendar_kind === a.calendar_kind;
      const yearStartSame = b.custom_year_start === a.custom_year_start;
      const yearTplSame = b.custom_year_template === a.custom_year_template;
      const startSame = b.calendar_start_date === a.calendar_start_date;
      if (kindSame && yearStartSame && yearTplSame && !startSame) {
        return "Ngày mở đầu";
      }
      return "Lịch";
    }
    return _WORLD_HISTORY_PROFILE_FIELD_LABELS[row.field] || "Hồ sơ bối cảnh";
  }
  if (row.target_table === "fixed_fact") {
    if (row.target_position !== null && row.target_position !== undefined) {
      return `Điều số ${row.target_position}`;
    }
    const raw =
      row.target_title ||
      (row.before && typeof row.before === "object" ? row.before.content : "") ||
      (row.after && typeof row.after === "object" ? row.after.content : "") ||
      "";
    const text = String(raw).trim();
    return text.length > 48 ? `${text.slice(0, 48)}…` : text;
  }
  if (row.target_table === "lore_entry") {
    if (row.target_title) return String(row.target_title);
    if (row.field === "title") {
      return String(row.after || row.before || "");
    }
    const obj = row.after && typeof row.after === "object" ? row.after : row.before;
    if (obj && typeof obj === "object" && obj.title) return String(obj.title);
  }
  return "";
}

function _whGetSourceLabel(row) {
  if (row.action === "create") return _worldUiMsg("hs_src_add").title;
  if (row.action === "delete") return _worldUiMsg("hs_src_trash").title;
  if (row.action === "restore") {
    if (!row.field) return _worldUiMsg("hs_src_untrash").title;
    const dateStr = row.restored_from_created_at
      ? _worldFormatShortDateVi(row.restored_from_created_at)
      : "";
    return _worldUiMsg("hs_src_restore", { date: dateStr }).title;
  }
  return _worldUiMsg("hs_src_edit").title;
}

function _whGetBeforeAfterTexts(row) {
  if (!row.field) {
    if (row.action === "create") {
      return {
        before: "",
        after: _whExtractWholeRowContent(row, "after"),
      };
    }
    if (row.action === "delete") {
      return {
        before: _whExtractWholeRowContent(row, "before"),
        after: "",
      };
    }
    // Lấy lại từ thùng rác
    return {
      before: "",
      after: _whExtractWholeRowContent(row, "after"),
    };
  }
  return {
    before: _whFormatFieldValue(row, "before"),
    after: _whFormatFieldValue(row, "after"),
  };
}

function _whGetSummaryText(row) {
  if (!row.field) {
    if (row.action === "create") {
      return _worldUiMsg("hs_sum_add", { to: _whExtractWholeRowContent(row, "after") }).title;
    }
    if (row.action === "delete") {
      return _worldUiMsg("hs_sum_drop", { from: _whExtractWholeRowContent(row, "before") }).title;
    }
    return _whExtractWholeRowContent(row, "after");
  }

  const { before, after } = _whGetBeforeAfterTexts(row);
  if (row.target_table === "setting_profile") {
    return `${before} → ${after}`;
  }
  if (row.field === "content") {
    if (!String(before).trim() && String(after).trim()) {
      return _worldUiMsg("hs_sum_add", { to: after }).title;
    }
    if (String(before).trim() && !String(after).trim()) {
      return _worldUiMsg("hs_sum_drop", { from: before }).title;
    }
    return _whFirstChangeText(String(before), String(after));
  }
  const label = _WORLD_HISTORY_FIELD_LABELS[row.field] || row.field;
  return _worldUiMsg("hs_sum_field", { label, from: before, to: after }).title;
}

// Tên ô đứng trước chữ "trước", "sau". Lần thêm, bỏ, lấy lại là cả mục nên không có tên ô.
function _whGetFieldLabel(row) {
  if (!row.field) return "";
  if (row.target_table === "setting_profile") return _whGetRowTitle(row);
  return _WORLD_HISTORY_FIELD_LABELS[row.field] || "";
}

function _whAppendWordDiffNodes(beforeEl, afterEl, beforeText, afterText) {
  const bStr = String(beforeText || "");
  const aStr = String(afterText || "");

  if (!bStr) {
    const none = document.createElement("span");
    none.className = "none";
    none.textContent = _worldUiMsg("hs_none_before").title;
    beforeEl.appendChild(none);
    if (aStr) afterEl.appendChild(document.createTextNode(aStr));
    return;
  }
  if (!aStr) {
    beforeEl.appendChild(document.createTextNode(bStr));
    const none = document.createElement("span");
    none.className = "none";
    none.textContent = _worldUiMsg("hs_none_after").title;
    afterEl.appendChild(none);
    return;
  }

  const append = (el, tag, cls, text) => {
    if (!text) return;
    const node = tag ? document.createElement(tag) : document.createTextNode(text);
    if (tag) {
      node.className = cls;
      node.textContent = text;
    }
    el.appendChild(node);
  };
  for (const part of _whDiffWords(bStr, aStr)) {
    append(beforeEl, part.same ? "" : "del", "d-cut", part.before);
    append(afterEl, part.same ? "" : "ins", "d-add", part.after);
  }
}

/** So hai bản theo từng từ: các đoạn liền nhau, giống (`same`) xen với khác, ghép lại ra đủ hai bản. */
function _whDiffWords(before, after) {
  const cut = (text) => text.split(/(\s+)/).filter(Boolean);
  const parts = [];
  for (const op of _uiDiffParagraphs(cut(before), cut(after))) {
    const same = op.type === "equal";
    const last = parts.at(-1);
    if (last && last.same === same) {
      last.before += op.left;
      last.after += op.right;
    } else parts.push({ same, before: op.left, after: op.right });
  }
  // Khoảng trắng kẹp giữa hai từ cùng đổi thì tính là đổi, để không tô vụn từng từ.
  const merged = [];
  for (let i = 0; i < parts.length; i += 1) {
    const part = parts[i];
    const last = merged.at(-1);
    const isGap = part.same && !part.before.trim() && last && i < parts.length - 1;
    if (last && !last.same && (isGap || !part.same)) {
      last.before += part.before;
      last.after += part.after;
    } else merged.push(part);
  }
  return merged;
}

/** Chỗ sửa đầu tiên kèm vài từ hai bên, để dòng tóm tắt cho biết sửa ở đâu. */
function _whFirstChangeText(before, after) {
  const parts = _whDiffWords(before, after);
  const changed = parts.filter((part) => !part.same);
  if (changed.length === 0) return after;
  const at = parts.indexOf(changed[0]);
  const wordsOf = (part) => (part ? part.before.trim().split(/\s+/).filter(Boolean) : []);
  const lead = wordsOf(parts[at - 1]);
  const tail = wordsOf(parts[at + 1]);
  const hasMoreBefore = lead.length > 3;
  const hasMoreAfter = tail.length > 3 || at + 2 < parts.length;
  const show = (text) => {
    const words = text.trim().split(/\s+/).filter(Boolean);
    const middle = words.length > 12 ? [...words.slice(0, 12), "…"] : words;
    const line = [...lead.slice(-3), ...middle, ...tail.slice(0, 3)].join(" ");
    return `"${hasMoreBefore ? "… " : ""}${line}${hasMoreAfter ? " …" : ""}"`;
  };
  const params = { from: show(changed[0].before), to: show(changed[0].after), k: changed.length - 1 };
  return _worldUiMsg(changed.length > 1 ? "hs_sum_change_more" : "hs_sum_change", params).title;
}

async function renderWorldHistoryScreen(container, selectedBook, isStaleLoad = () => false) {
  const historyUrl = `/api/books/${selectedBook.id}/edit_history`;
  let historyRows = [];
  let overviewData = null;
  try {
    const [histRes, ovRes] = await Promise.all([
      callApi(historyUrl),
      callApi(`/api/books/${selectedBook.id}/overview`, { silentError: true }).catch(() => null),
    ]);
    if (isStaleLoad()) return;
    historyRows = Array.isArray(histRes) ? histRes : [];
    overviewData = ovRes;
  } catch (e) {
    return;
  }

  const latestWritten = _worldFindLatestWrittenChapter(overviewData);
  let activeFilter = _worldHistoryStartFilter;
  _worldHistoryStartFilter = "all";
  let loadedAt = new Date().toISOString();
  let loadFailed = false;
  let loadVersion = 0;
  const openIds = new Set();

  const { screen, nextSlot, pad } = _buildWorldAreaShell({
    book: selectedBook,
    activeTab: "edit_history",
  });
  const wrap = document.createElement("div");
  wrap.className = "hs-wrap";
  pad.appendChild(wrap);

  /* ---------- Hàng lọc ---------- */
  const filtersRow = document.createElement("div");
  filtersRow.className = "hs-filters";
  const seg = document.createElement("div");
  seg.className = "filter";
  seg.setAttribute("role", "group");
  seg.setAttribute("aria-label", "Lọc theo phần");
  const filterButtons = _WORLD_HISTORY_FILTERS.map(([key, label]) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.dataset.act = "hf";
    btn.dataset.k = key;
    btn.textContent = `${label} `;
    const count = document.createElement("small");
    btn.appendChild(count);
    btn.addEventListener("click", () => {
      activeFilter = key;
      renderList();
    });
    seg.appendChild(btn);
    return { key, btn, count };
  });
  filtersRow.appendChild(seg);
  filtersRow.appendChild(_worldRenderInfoIconButton("hs_page", "Lịch sử sửa"));
  wrap.appendChild(filtersRow);

  const errorSlot = document.createElement("div");
  wrap.appendChild(errorSlot);
  const listEl = document.createElement("div");
  wrap.appendChild(listEl);

  /* ---------- Lời nhắc cuối trang ---------- */
  const notes = document.createElement("div");
  notes.className = "hs-notes";
  const charNote = document.createElement("p");
  charNote.className = "w-small";
  charNote.textContent = _worldUiMsg("hs_char_note").title;
  notes.appendChild(charNote);
  const chronNote = document.createElement("p");
  chronNote.className = "w-small";
  const chronMsg = _worldUiMsg("hs_chronicle_note");
  chronNote.textContent = `${chronMsg.title} `;
  if (latestWritten && chronMsg.button) {
    const openLedgerBtn = document.createElement("button");
    openLedgerBtn.type = "button";
    openLedgerBtn.className = "link";
    openLedgerBtn.textContent = chronMsg.button;
    openLedgerBtn.addEventListener("click", () =>
      navigateTo(`#/chapters/${latestWritten.id}/findings/ledger_changes`)
    );
    chronNote.appendChild(openLedgerBtn);
  }
  notes.appendChild(chronNote);
  wrap.appendChild(notes);

  /* ---------- Khôi phục ---------- */
  const reloadHistory = async () => {
    const version = ++loadVersion;
    try {
      const fresh = await callApi(historyUrl, { silentError: true });
      if (isStaleLoad() || version !== loadVersion) return;
      historyRows = Array.isArray(fresh) ? fresh : [];
      loadedAt = new Date().toISOString();
      loadFailed = false;
    } catch (e) {
      if (isStaleLoad() || version !== loadVersion) return;
      loadFailed = true;
    }
    renderList();
  };

  const openRestoreDialog = (row, triggerBtn) => {
    const what = _whGetRowTitle(row);
    const msg = _worldUiMsg("hs_restore_body", {
      kind: _WORLD_HISTORY_KIND_LABELS[row.target_table] || "",
      what,
      time: _worldFormatRelativeTimeVi(row.created_at),
    });
    const body = document.createElement("div");
    body.className = "hs-dlg-body";
    const lead = document.createElement("p");
    lead.textContent = msg.title;
    body.appendChild(lead);
    const more = document.createElement("p");
    more.className = "w-small";
    more.textContent = msg.body;
    body.appendChild(more);
    const errSlot = document.createElement("div");
    body.appendChild(errSlot);

    const restore = async () => {
      const unlock = _plotLockDialog(body, opened.footerButtons);
      try {
        await callApi(`${historyUrl}/restore`, {
          method: "POST",
          body: { id: row.id },
          silentError: true,
        });
      } catch (err) {
        const text = _uiGetUserErrorText(err, "er_unknown");
        // Hộp đã đóng bằng phím Esc trong lúc chờ thì lỗi hiện ở lời báo cuối màn.
        if (!document.contains(body)) {
          showToast(text, true);
          return;
        }
        // Khung lỗi cũ chỉ được thay ở đây, để hộp không co lại dưới con chuột khi bấm nhiều lần.
        errSlot.replaceChildren(_uiRenderMessage({ kind: "err", title: text }));
        unlock();
        return;
      }
      if (document.contains(body)) _uiCloseDialog(true, false);
      showToast(_worldUiMsg("hs_restored").title);
      await reloadHistory();
    };
    const opened = _uiOpenDialog({
      title: _worldUiMsg("hs_restore_title", { what }).title,
      bodyNode: body,
      trigger: triggerBtn,
      actions: [
        { label: "Thôi", autofocus: true, onClick: () => _uiCloseDialog(true, true) },
        { label: msg.button, primary: true, icon: "i-undo", onClick: restore },
      ],
    });
  };

  /* ---------- Một lần sửa ---------- */
  const buildSide = (label, side) => {
    const col = document.createElement("div");
    const name = document.createElement("small");
    name.textContent = label ? `${label}, ${side}` : side === "trước" ? "Trước" : "Sau";
    const text = document.createElement("p");
    col.appendChild(name);
    col.appendChild(text);
    return { col, text };
  };

  const fillBody = (body, row) => {
    const label = _whGetFieldLabel(row);
    const { before, after } = _whGetBeforeAfterTexts(row);
    const two = document.createElement("div");
    two.className = "hs-two";
    const left = buildSide(label, "trước");
    const right = buildSide(label, "sau");
    _whAppendWordDiffNodes(left.text, right.text, before, after);
    two.appendChild(left.col);
    two.appendChild(right.col);
    body.appendChild(two);
    if (two.querySelector(".d-cut, .d-add")) {
      const legend = document.createElement("p");
      legend.className = "w-small";
      legend.textContent = _worldUiMsg("hs_legend").title;
      body.appendChild(legend);
    }
    if (!row.restore_state) return;

    const acts = document.createElement("div");
    acts.className = "hs-acts";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = `hs-r-${row.id}`;
    btn.className = "btn";
    btn.dataset.act = "hs-restore";
    btn.appendChild(_worldCreateIcon("i-undo", "ic ic-sm"));
    btn.appendChild(document.createTextNode("Khôi phục bản trước"));
    acts.appendChild(btn);
    if (row.restore_state === "ok") {
      btn.addEventListener("click", () => openRestoreDialog(row, btn));
    } else {
      const reason = _worldUiMsg(
        row.restore_state === "trashed" ? "hs_restore_trashed" : "hs_restore_same"
      );
      const why = document.createElement("span");
      why.className = "locked-why";
      _uiBindLockedButton(btn, why, `${reason.title} ${reason.body}`);
      acts.appendChild(why);
    }
    body.appendChild(acts);
  };

  const buildRow = (row) => {
    const by = document.createElement("span");
    by.className = "hs-by";
    by.textContent = `${_whGetSourceLabel(row)}, ${_worldFormatClockVi(row.created_at)}`;
    const kind = document.createElement("small");
    kind.textContent = _WORLD_HISTORY_KIND_LABELS[row.target_table] || "";
    by.appendChild(kind);

    // Chỉ dựng hai bản khi dòng được mở, vì lịch sử có thể rất dài.
    const body = document.createElement("div");
    const open = openIds.has(row.id);
    if (open) fillBody(body, row);
    return _plotRow({
      id: `hs-${row.id}`,
      title: _whGetRowTitle(row),
      note: _whGetSummaryText(row),
      tags: [by],
      body,
      open,
      onToggle: (isOpen) => {
        if (!isOpen) {
          openIds.delete(row.id);
          return;
        }
        openIds.add(row.id);
        if (!body.firstChild) fillBody(body, row);
      },
    });
  };

  const renderList = () => _uiKeepFocus(wrap, () => {
    _worldMountNextBar(nextSlot, "world_history", { empty: historyRows.length === 0 });

    filtersRow.hidden = historyRows.length === 0;
    for (const { key, btn, count } of filterButtons) {
      btn.setAttribute("aria-pressed", key === activeFilter ? "true" : "false");
      count.textContent = String(
        key === "all" ? historyRows.length : historyRows.filter((r) => r.target_table === key).length
      );
    }

    errorSlot.replaceChildren();
    if (loadFailed) {
      errorSlot.appendChild(
        _uiRenderLoadError({
          timeText: _worldFormatClockVi(loadedAt),
          onReload: async () => {
            await reloadHistory();
            _worldFocusIfLost(
              errorSlot.querySelector("button") || seg.querySelector('[aria-pressed="true"]')
            );
          },
        })
      );
    }

    listEl.replaceChildren();
    const shown = historyRows.filter((r) => activeFilter === "all" || r.target_table === activeFilter);
    if (shown.length === 0) {
      const msg = _worldUiMsg(historyRows.length === 0 ? "hs_empty" : "hs_filter_empty");
      listEl.appendChild(_uiRenderEmpty({ title: msg.title, body: msg.body }));
      return;
    }
    let dayLabel = null;
    let rowsEl = null;
    for (const row of shown) {
      const label = _worldFormatDayHeadingVi(row.created_at);
      if (label !== dayLabel) {
        dayLabel = label;
        const day = document.createElement("section");
        day.className = "hs-day";
        const heading = document.createElement("h2");
        heading.textContent = label;
        day.appendChild(heading);
        rowsEl = document.createElement("div");
        rowsEl.className = "srows";
        day.appendChild(rowsEl);
        listEl.appendChild(day);
      }
      rowsEl.appendChild(buildRow(row));
    }
  });

  renderList();
  container.replaceChildren(screen);
}
