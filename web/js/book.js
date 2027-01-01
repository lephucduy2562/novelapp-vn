/* ==========================================================================
   book.js — Màn Tổng quan sách (#/books/{book_id}) theo GĐ8b-NV03
   ========================================================================== */

let _bookLoadGen = 0;
let _lastBookOverviewSnapshot = null;
let _bookOverviewPollTimer = null;
/* những gì tác giả đang mở trên màn, để màn tự hỏi lại không khép mất */
let _ovView = { bookId: null, openActs: null, shownInFull: new Set(), openGroup: "" };
if (typeof _uiRegisterBookChangeCleanup === "function") {
  _uiRegisterBookChangeCleanup(() => {
    _lastBookOverviewSnapshot = null;
    _clearBookOverviewPollTimer();
  });
}

function _clearBookOverviewPollTimer() {
  if (_bookOverviewPollTimer !== null) {
    clearTimeout(_bookOverviewPollTimer);
    _bookOverviewPollTimer = null;
  }
}

function _appendResetPreviewBlocks(wrap, preview) {
  if (!preview || typeof preview !== "object") return;
  const undoLines = [];
  if (Array.isArray(preview.undo)) {
    for (const item of preview.undo) {
      if (item && item.label) undoLines.push(String(item.label));
    }
  }
  const ledgerRows = Number(preview.ledger_rows || 0);
  if (ledgerRows > 0) {
    const ledgerMsg =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("ch_delete_ledger_rows", { k: ledgerRows }).title
        : `${ledgerRows} dòng sổ của chương (tình trạng, quan hệ, mục tiêu, ai biết gì…)`;
    undoLines.push(ledgerMsg);
  }

  const keepLines = [];
  if (Array.isArray(preview.keep)) {
    for (const item of preview.keep) {
      if (item && item.label) keepLines.push(String(item.label));
    }
  }

  if (undoLines.length === 0 && keepLines.length === 0) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("ch_delete_nothing").title
        : "Chương chưa ghi gì vào sổ truyện, nên không có gì phải hoàn tác.";
    wrap.appendChild(p);
    return;
  }

  if (undoLines.length > 0) {
    const h = document.createElement("p");
    const b = document.createElement("strong");
    b.textContent =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("ch_delete_undo_head").title
        : "Sẽ hoàn tác";
    h.appendChild(b);
    wrap.appendChild(h);
    const ul = document.createElement("ul");
    ul.className = "dlg-list";
    for (const line of undoLines) {
      const li = document.createElement("li");
      li.textContent = line;
      ul.appendChild(li);
    }
    wrap.appendChild(ul);
  }

  if (keepLines.length > 0) {
    const h = document.createElement("p");
    const b = document.createElement("strong");
    b.textContent =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("ch_delete_keep_head").title
        : "Sẽ giữ";
    h.appendChild(b);
    wrap.appendChild(h);
    const ul = document.createElement("ul");
    ul.className = "dlg-list";
    for (const line of keepLines) {
      const li = document.createElement("li");
      li.textContent = line;
      ul.appendChild(li);
    }
    wrap.appendChild(ul);
  }
}

function _triggerDownloadUrl(url) {
  if (!url) return;
  const link = document.createElement("a");
  link.href = url;
  link.setAttribute("download", "");
  link.className = "hidden";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
}

function _buildNameLabelRow(inputId, labelText, infoKey) {
  const row = document.createElement("div");
  row.className = "f-label";
  const label = document.createElement("label");
  label.htmlFor = inputId;
  label.textContent = labelText;
  row.append(label, _uiCreateInfoButton(infoKey, labelText));
  return row;
}

function openChapterFormModal(bookId, existingChapter, onSaved, trigger = null) {
  const isEdit = Boolean(existingChapter);
  const inputId = "dlg-chapter-title";
  const errId = "dlg-chapter-title-err";
  const wrap = document.createElement("div");
  wrap.className = "field";

  wrap.appendChild(_buildNameLabelRow(inputId, "Tên chương", "f_ch_title"));

  const inp = document.createElement("input");
  inp.id = inputId;
  inp.type = "text";
  inp.className = "input";
  inp.setAttribute("spellcheck", "false");
  inp.setAttribute("data-autofocus", "true");
  inp.setAttribute("aria-describedby", errId);
  inp.placeholder = "Nhập tên chương";
  inp.value = isEdit ? String(existingChapter.title || "") : "";
  wrap.appendChild(inp);

  const errEl = document.createElement("div");
  errEl.className = "f-error";
  errEl.id = errId;
  errEl.hidden = true;
  wrap.appendChild(errEl);

  let submitting = false;
  const submit = async () => {
    if (submitting) return;
    const titleVal = inp.value.trim();
    if (!titleVal) {
      const m = _uiGetMessage("ch_title_empty");
      errEl.replaceChildren();
      errEl.appendChild(_uiCreateIcon("i-warn", "ic ic-sm"));
      const span = document.createElement("span");
      span.textContent = `${m.title} ${m.body || ""}`.trim();
      errEl.appendChild(span);
      errEl.hidden = false;
      inp.setAttribute("aria-invalid", "true");
      inp.focus();
      return;
    }
    errEl.hidden = true;
    inp.setAttribute("aria-invalid", "false");
    submitting = true;
    try {
      let savedChap;
      if (isEdit) {
        savedChap = await callApi(`/api/chapters/${existingChapter.id}`, {
          method: "PATCH",
          body: { title: titleVal },
        });
        showToast(
          _uiGetMessage("ch_renamed", { n: existingChapter.number || "" }).title
        );
      } else {
        savedChap = await callApi(`/api/books/${bookId}/chapters`, {
          method: "POST",
          body: { title: titleVal },
        });
        showToast(
          _uiGetMessage("ch_new_done", { n: (savedChap && savedChap.number) || "" }).title
        );
      }
      _uiCloseDialog(false, false);
      if (typeof onSaved === "function") onSaved(savedChap);
    } catch (_e) {
      // Lỗi đã hiện qua callApi
    } finally {
      submitting = false;
    }
  };

  inp.addEventListener("input", () => {
    if (!errEl.hidden) {
      errEl.hidden = true;
      inp.setAttribute("aria-invalid", "false");
    }
  });
  inp.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      submit();
    }
  });

  const msg = _uiGetMessage(isEdit ? "ch_rename" : "ch_new");
  _uiOpenDialog({
    title: msg.title,
    bodyNode: wrap,
    actions: [
      { label: "Thôi", onClick: () => _uiCloseDialog(true, true) },
      { label: msg.button || (isEdit ? "Lưu" : "Tạo chương"), primary: true, onClick: submit },
    ],
    trigger,
    initialFocus: inp,
  });
}

function _openRenameBookDialog(book, onSaved, trigger = null) {
  const inputId = "dlg-book-title";
  const errId = "dlg-book-title-err";
  const wrap = document.createElement("div");
  wrap.className = "field";

  wrap.appendChild(_buildNameLabelRow(inputId, "Tên sách", "wz_name"));

  const inp = document.createElement("input");
  inp.id = inputId;
  inp.type = "text";
  inp.className = "input";
  inp.setAttribute("data-autofocus", "true");
  inp.setAttribute("aria-describedby", errId);
  inp.value = String((book && book.title) || "");
  wrap.appendChild(inp);

  const errEl = document.createElement("div");
  errEl.className = "f-error";
  errEl.id = errId;
  errEl.hidden = true;
  wrap.appendChild(errEl);

  let busy = false;
  const submit = async () => {
    if (busy) return;
    const titleVal = inp.value.trim();
    if (!titleVal) {
      errEl.textContent = "Tên sách không được để trống.";
      errEl.hidden = false;
      inp.setAttribute("aria-invalid", "true");
      inp.focus();
      return;
    }
    busy = true;
    try {
      await callApi(`/api/books/${book.id}`, {
        method: "PATCH",
        body: { title: titleVal },
      });
      _uiCloseDialog(false, false);
      showToast("Đã đổi tên sách.");
      if (typeof onSaved === "function") onSaved();
    } catch (_e) {
      // Lỗi đã hiện qua callApi
    } finally {
      busy = false;
    }
  };

  inp.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      submit();
    }
  });

  _uiOpenDialog({
    title: "Đổi tên sách",
    bodyNode: wrap,
    actions: [
      { label: "Thôi", onClick: () => _uiCloseDialog(true, true) },
      { label: "Lưu", primary: true, onClick: submit },
    ],
    trigger,
    initialFocus: inp,
  });
}

async function _openRewriteChapterDialog(container, bookId, chap, trigger = null) {
  let preview = null;
  try {
    preview = await callApi(`/api/chapters/${chap.id}/reset_preview`);
  } catch (_e) {
    return;
  }
  const nextWaiting =
    typeof _findNextChapterWaitingOutline === "function"
      ? await _findNextChapterWaitingOutline(bookId, chap.number, null)
      : null;
  const msg = _uiGetMessage("run_rewrite_confirm", { n: chap.number });
  const body = document.createElement("div");
  body.className = "dlg-stack";

  const p = document.createElement("p");
  p.textContent = msg.body || "";
  body.appendChild(p);

  if (nextWaiting && typeof _appendRewriteNextOutlineNotice === "function") {
    _appendRewriteNextOutlineNotice(body, chap.number, nextWaiting);
  }

  _appendResetPreviewBlocks(body, preview);

  const dirField = _buildDirectionFieldBlock(
    "rewrite-dir-input",
    "rewrite-dir-err",
    "Ví dụ: Viết lại cảnh mở đầu cho nhịp chậm hơn."
  );
  body.appendChild(dirField.wrap);

  let busy = false;
  const doRewrite = async () => {
    if (busy) return;
    const direction = _validateRunDirection(dirField.ta, dirField.errEl);
    if (!direction) return;
    busy = true;
    try {
      const createdRun = await _createRewriteRun(chap.id, direction);
      if (!createdRun) {
        busy = false;
        return;
      }
      _uiCloseDialog(false, false);
      if (typeof _syncWritingRunImmediate === "function" && createdRun && createdRun.id) {
        _syncWritingRunImmediate(createdRun);
      }
      navigateTo(`#/chapters/${chap.id}/edit`);
    } catch (_e) {
      busy = false;
    }
  };

  _uiOpenDialog({
    title: msg.title,
    bodyNode: body,
    wide: true,
    actions: [
      { label: "Thôi", onClick: () => _uiCloseDialog(true, true) },
      { label: msg.button, icon: "i-refresh", primary: true, onClick: doRewrite },
    ],
    trigger,
    initialFocus: dirField.ta,
  });
}

async function _openDeleteChapterDialog(container, bookId, chap, trigger = null) {
  let preview = null;
  try {
    preview = await callApi(`/api/chapters/${chap.id}/reset_preview`);
  } catch (_e) {
    return;
  }
  const msg = _uiGetMessage("ch_delete_confirm", { n: chap.number });
  const body = document.createElement("div");
  body.className = "dlg-stack";

  const p = document.createElement("p");
  p.textContent = msg.body || "";
  body.appendChild(p);

  _appendResetPreviewBlocks(body, preview);

  let busy = false;
  const doDelete = async () => {
    if (busy) return;
    busy = true;
    try {
      await callApi(`/api/chapters/${chap.id}`, { method: "DELETE" });
      _uiCloseDialog(false, false);
      showToast(_uiGetMessage("ch_deleted", { n: chap.number }).title);
      renderBookScreen(container, bookId);
    } catch (_e) {
      busy = false;
      _uiCloseDialog(false, false);
    }
  };

  _uiOpenDialog({
    title: msg.title,
    bodyNode: body,
    actions: [
      { label: "Thôi", autofocus: true, onClick: () => _uiCloseDialog(true, true) },
      { label: msg.button, icon: "i-trash", danger: true, onClick: doDelete },
    ],
    trigger,
  });
}

/* Mỗi việc của một chương chỉ đếm một lần: lỗi "sửa văn chưa đạt" máy chủ đã tính trong số chỗ máy thấy */
function _ovChapterWork(chap) {
  const refine = chap.open_refine_unresolved ? 1 : 0;
  const findings = Math.max(0, Number(chap.open_finding_count || 0) - refine);
  const pending = Number(chap.pending_proposal_count || 0);
  const parts = [];
  if (findings) parts.push(_uiGetMessage("kt_ch_findings", { k: findings }).title);
  if (pending) parts.push(_uiGetMessage("kt_ch_pending", { m: pending }).title);
  if (refine) parts.push(_uiGetMessage("kt_ch_refine_failed").title);
  const text = parts.join(", ").toLowerCase();
  return {
    findings,
    pending,
    refine,
    total: findings + pending + refine,
    text: text.charAt(0).toUpperCase() + text.slice(1),
    hash: `#/chapters/${chap.id}/findings${pending && !findings && !refine ? "/pending" : ""}`,
  };
}

const _OV_NEEDS_YOU = new Set(["wait", "err"]);

function _ovHasWork(chap) {
  return _ovChapterWork(chap).total > 0 || _OV_NEEDS_YOU.has(chap.status_label);
}

function _ovChapterNote(chap) {
  const st = chap.status_label;
  const words = Number(chap.word_count || 0);
  const notes = [];
  if (words > 0) {
    const isManual = chap.current_chapter_version_source === "manual";
    notes.push(_uiGetMessage(isManual ? "ov_ch_manual" : "w_words", { k: _uiFmtInt(words) }).title);
  }
  if (st === "wait") {
    notes.push(words > 0 ? "Dàn ý chờ bạn duyệt" : "Có dàn ý, chưa có chữ");
  } else if (st === "run") {
    notes.push("Lượt viết đang chạy");
  } else if (st === "err") {
    const run = chap.writing_run || {};
    notes.push(
      ["network_error", "gateway_cut"].includes(run.error_kind)
        ? _uiGetMessage("ov_ch_failed").title
        : `Lượt viết dừng ở bước ${_uiStepLabelVi(run.failed_status)}`
    );
  } else if (!words) {
    notes.push("Chưa có chữ");
  }
  return notes.join(" · ");
}

function _buildOverviewChapterRow(container, bookId, chap, prevResaveChapter, boatId) {
  const row = document.createElement("li");
  const st = String(chap.status_label || "todo");
  row.className = `chrow${chap.has_text ? "" : " todo"}`;
  row.dataset.stop = _OV_NEEDS_YOU.has(st)
    ? "wait"
    : chap.id === boatId
      ? "now"
      : chap.has_text
        ? "done"
        : "todo";
  const openEditor = () => navigateTo(`#/chapters/${chap.id}/edit`);

  const tt = document.createElement("span");
  tt.className = "tt";
  const nameBtn = document.createElement("button");
  nameBtn.type = "button";
  nameBtn.id = `ov-ch-${chap.id}`;
  nameBtn.textContent = `${chap.number}. ${chap.title || `Chương ${chap.number}`}`;
  nameBtn.title = st === "wait" ? "Mở dàn ý" : "Mở trang viết";
  nameBtn.addEventListener("click", openEditor);
  const sub = document.createElement("small");
  sub.textContent = _ovChapterNote(chap);
  tt.append(nameBtn, sub);
  row.appendChild(tt);

  const work = _ovChapterWork(chap);
  const workCell = document.createElement("span");
  workCell.className = "stline";
  if (work.total > 0) {
    const workBtn = document.createElement("button");
    workBtn.type = "button";
    workBtn.className = "link";
    workBtn.id = `ov-work-${chap.id}`;
    workBtn.textContent = _uiGetMessage("ov_ch_work", { k: work.total }).title;
    workBtn.title = work.text;
    workBtn.setAttribute("aria-label", `${workBtn.textContent} ở chương ${chap.number}: ${work.text}`);
    workBtn.addEventListener("click", () => navigateTo(work.hash));
    workCell.appendChild(workBtn);
  }
  row.appendChild(workCell);

  const acts = document.createElement("span");
  acts.className = "acts";
  const mainBtn = document.createElement("button");
  mainBtn.type = "button";
  mainBtn.className = "btn btn-sm btn-quiet";
  mainBtn.id = `ov-do-${chap.id}`;
  if (chap.has_text && st !== "wait") {
    mainBtn.textContent = "Đọc";
    mainBtn.setAttribute("aria-label", `Đọc chương ${chap.number}`);
    mainBtn.addEventListener("click", () => navigateTo(`#/chapters/${chap.id}/read`));
  } else if (st === "wait") {
    mainBtn.textContent = "Duyệt dàn ý";
    mainBtn.addEventListener("click", openEditor);
  } else {
    mainBtn.textContent = "Viết";
    mainBtn.addEventListener("click", () => {
      if (st === "todo" && typeof _openStartWritingRunDialog === "function") {
        _openStartWritingRunDialog({
          bookId,
          chapterId: chap.id,
          chapterNumber: chap.number,
          prevResaveChapter: prevResaveChapter || null,
          trigger: mainBtn,
        });
      } else {
        openEditor();
      }
    });
  }
  acts.appendChild(mainBtn);

  const moreBtn = document.createElement("button");
  moreBtn.type = "button";
  moreBtn.className = "btn btn-sm btn-icon";
  moreBtn.id = `ov-more-${chap.id}`;
  moreBtn.setAttribute("aria-label", `Thêm việc với chương ${chap.number}`);
  moreBtn.setAttribute("aria-haspopup", "menu");
  moreBtn.appendChild(_uiCreateIcon("i-more", "ic"));
  moreBtn.addEventListener("click", () => {
    const rewriteWhy = chap.rewrite_allowed
      ? null
      : chap.rewrite_lock_code
        ? _uiGetMessage(chap.rewrite_lock_code, { n: chap.number }).title
        : _uiGetMessage("run_middle_locked").title;
    const deleteWhy = chap.delete_allowed
      ? null
      : chap.delete_lock_code
        ? _uiGetMessage(chap.delete_lock_code, { n: chap.number }).title
        : _uiGetMessage("ch_delete_locked").title;

    const write = _uiGetMessage("ov_menu_write");
    _uiOpenMenu(moreBtn, [
      { label: write.title, hint: write.body, icon: "i-pen", onClick: openEditor },
      ...(chap.has_text && st === "wait"
        ? [{ label: "Đọc", icon: "i-read", onClick: () => navigateTo(`#/chapters/${chap.id}/read`) }]
        : []),
      {
        label: "Kiểm tra",
        icon: "i-check-doc",
        hint: work.total > 0 ? `${work.text}.` : _uiGetMessage("ov_ch_no_work").title,
        onClick: () => navigateTo(work.hash),
      },
      {
        label: "Đổi tên chương",
        icon: "i-pen",
        onClick: () => openChapterFormModal(bookId, chap, () => renderBookScreen(container, bookId), moreBtn),
      },
      {
        label: "Tải chương (TXT)",
        icon: "i-download",
        disabledReason: chap.has_text ? null : "Chương chưa có chữ để tải.",
        onClick: () => _triggerDownloadUrl(`/api/chapters/${chap.id}/export?export_format=txt`),
      },
      {
        label: "Tải chương (MD)",
        icon: "i-download",
        disabledReason: chap.has_text ? null : "Chương chưa có chữ để tải.",
        onClick: () => _triggerDownloadUrl(`/api/chapters/${chap.id}/export?export_format=md`),
      },
      {
        label: _uiGetMessage("ov_menu_rewrite").title,
        icon: "i-refresh",
        disabledReason: rewriteWhy,
        onClick: () => _openRewriteChapterDialog(container, bookId, chap, moreBtn),
      },
      {
        label: "Xóa hẳn chương",
        icon: "i-trash",
        danger: true,
        disabledReason: deleteWhy,
        onClick: () => _openDeleteChapterDialog(container, bookId, chap, moreBtn),
      },
    ]);
  });
  acts.appendChild(moreBtn);
  row.appendChild(acts);
  return row;
}

/* ---------- mục lục theo hồi ---------- */

/* Các hồi đã đóng mà tác giả đã biết, nhớ theo từng sách (id của hồi). null: chưa ghi lần nào */
function _ovReadClosedActs(bookId) {
  try {
    const saved = JSON.parse(localStorage.getItem(`novelapp_closed_acts_${bookId}`));
    return Array.isArray(saved) ? saved : null;
  } catch (_e) {
    return null;
  }
}

function _ovWriteClosedActs(bookId, ids) {
  try {
    localStorage.setItem(`novelapp_closed_acts_${bookId}`, JSON.stringify(ids));
  } catch (_e) {
    // Trình duyệt chặn localStorage thì mọi lần đều như lần đầu, không có cảnh
  }
}

/* Chọn hồi để phát cảnh khép hồi: hồi mới đóng có số lớn nhất, null nếu không có hồi nào mới đóng.
   Lần đầu mở sách thì chưa biết hồi nào mới, nên chỉ ghi lại. */
function _ovPickClosedAct(acts, saved) {
  const closed = (acts || []).filter((act) => act.status === "closed");
  const fresh = saved ? closed.filter((act) => !saved.includes(act.id)) : [];
  const act = fresh.reduce((a, b) => (a && a.act_number > b.act_number ? a : b), null);
  return { act, ids: closed.map((a) => a.id) };
}

/* Chờ màn đứng yên (mở sách hay đổi màn xong) rồi phát cảnh; tranh đứng yên thì báo bằng một dòng.
   Đang mở hộp hay menu thì để lần sau: chưa ghi nên lần tới vẫn thấy hồi ấy là mới đóng. */
function _ovShowClosedAct(screen, book, closing) {
  const strip = window.LandscapeStrip;
  const msg = _uiGetMessage("ov_act_closed", { h: closing.act.act_number, title: book.title || "" });
  const note = strip.addsPeak() ? msg.body : "";
  let showToastAgain = null;
  const tryNow = () => {
    if (!screen.isConnected) return;
    const isLayerOpen = ["ui-dialog", "ui-confirm-dialog", "ui-drawer", "ui-menu", "ui-pop"].some((id) => {
      const layer = document.getElementById(id);
      return layer && !layer.hidden;
    });
    if (isLayerOpen) {
      strip.holdAct(false);
      return;
    }
    const isDone = strip.closeAct({
      title: msg.title,
      note,
      onStart: (plays) => {
        _ovWriteClosedActs(book.id, closing.ids);
        if (plays) showToastAgain = _uiHoldToast();
        else showToast(note ? `${msg.title}. ${note}.` : `${msg.title}.`);
      },
      onEnd: () => showToastAgain?.(),
    });
    if (!isDone) setTimeout(tryNow, 120);
  };
  tryNow();
}

/* hồi dài hơn mức này thì chỉ hiện vài chương cuối, các chương trước bấm mới mở */
const _OV_LONG_ACT = 14;
const _OV_TAIL = 6;

/* Mục lục chia thành các nhóm: mỗi hồi một nhóm, chương chưa thuộc hồi nào một nhóm;
   sách không chia hồi thì cả sách là một nhóm không có đầu mục. */
function _ovChapterGroups(data) {
  if (!data.has_acts || !Array.isArray(data.plot_units)) {
    return [{ key: "all", title: "", chapters: data.chapters || [], planned: [] }];
  }
  const groups = data.plot_units.map((act) => ({
    key: `act-${act.id}`,
    act,
    title: act.display_title || act.title || `Hồi ${act.act_number}`,
    chapters: act.chapters || [],
    planned: act.planned_chapter_numbers || [],
  }));
  const loose = Array.isArray(data.unassigned_chapters) ? data.unassigned_chapters : [];
  if (loose.length > 0) {
    groups.push({ key: "loose", title: "Chưa thuộc hồi nào", chapters: loose, planned: [] });
  }
  return groups;
}

/* Mới vào màn thì mở hồi đang viết; hồi ấy chưa có chương nào thì mở hồi gần nhất có chương */
function _ovFirstOpenGroup(groups, data) {
  const now = Number((data.progress_counts || {}).current_act_number || 0);
  const filled = groups.filter((g) => g.chapters.length > 0);
  const upToNow = filled.filter((g) => g.act && g.act.act_number <= now);
  return (upToNow.pop() || filled.pop() || groups[0]).key;
}

function _ovSpanText(key, numbers) {
  const a = Math.min(...numbers);
  const b = Math.max(...numbers);
  const text = _uiGetMessage(key, { a, b }).title;
  return a === b ? text.replace(`${a} đến ${b}`, String(a)) : text;
}

function _ovGroupNote(group) {
  const numbers = [...group.chapters.map((ch) => ch.number), ...group.planned];
  if (!group.act) return `${group.chapters.length} chương`;
  if (numbers.length === 0) return group.act.chapter_span_label || "";
  if (group.chapters.length === 0) return _ovSpanText("ov_act_no_outline", numbers);
  return _ovSpanText(group.act.status === "closed" ? "ov_act_done" : "ov_act_writing", numbers);
}

function _buildOverviewGroup(group, ctx) {
  const box = document.createElement("section");
  box.className = "act";
  const hasRows = group.chapters.length > 0;
  const isOpen = hasRows && (!group.title || _ovView.openActs.has(group.key));
  const redraw = (focusId) => {
    const next = _buildOverviewGroup(group, ctx);
    box.replaceWith(next);
    if (focusId) document.getElementById(focusId)?.focus({ preventScroll: true });
  };

  if (group.title) {
    const head = document.createElement(hasRows ? "button" : "div");
    head.className = "act-h";
    const words = document.createElement("span");
    words.className = "act-w";
    const name = document.createElement("span");
    name.className = "act-t";
    name.textContent = group.title;
    const note = document.createElement("span");
    note.className = "act-n";
    note.textContent = _ovGroupNote(group);
    const work = group.chapters.reduce((sum, ch) => sum + _ovChapterWork(ch).total, 0);
    if (work > 0 && !isOpen) {
      const count = document.createElement("em");
      count.textContent = _uiGetMessage("ov_ch_work", { k: _uiFmtInt(work) }).title;
      note.append(", ", count);
    }
    words.append(name, note);
    if (group.act) {
      const img = document.createElement("img");
      img.alt = "";
      img.dataset.act = String(group.act.act_number);
      head.appendChild(img);
    } else {
      head.classList.add("is-plain");
    }
    head.appendChild(words);
    if (hasRows) {
      head.type = "button";
      head.id = `ov-${group.key}`;
      head.setAttribute("aria-expanded", String(isOpen));
      head.appendChild(_uiCreateIcon("i-down", "ic ic-sm chev"));
      head.addEventListener("click", () => {
        if (!_ovView.openActs.delete(group.key)) _ovView.openActs.add(group.key);
        redraw(head.id);
      });
    }
    box.appendChild(head);
  }
  if (!isOpen) return box;

  const isCut = group.chapters.length > _OV_LONG_ACT && !_ovView.shownInFull.has(group.key);
  const rows = isCut ? group.chapters.slice(-_OV_TAIL) : group.chapters;
  if (isCut) {
    const earlier = group.chapters.slice(0, -_OV_TAIL);
    const m = earlier.filter(_ovHasWork).length;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "link ov-earlier";
    btn.id = `ov-earlier-${group.key}`;
    btn.textContent = _uiGetMessage(`${group.act ? "ov_act_earlier" : "ov_earlier"}${m ? "_work" : ""}`, {
      k: earlier.length,
      m,
    }).title;
    btn.addEventListener("click", () => {
      _ovView.shownInFull.add(group.key);
      redraw(`ov-ch-${earlier[0].id}`);
    });
    box.appendChild(btn);
  }
  const list = document.createElement("ul");
  list.className = "ov-chapters";
  for (const ch of rows) {
    list.appendChild(_buildOverviewChapterRow(ctx.container, ctx.bookId, ch, ctx.resave, ctx.boatId));
  }
  _uiMakeRiver(list);
  box.appendChild(list);
  if (group.planned.length > 0) {
    const p = document.createElement("p");
    p.className = "ov-planned";
    p.textContent = `${_ovSpanText("ov_act_no_outline", group.planned)}.`;
    box.appendChild(p);
  }
  return box;
}

/* ---------- việc chờ bạn: gom theo loại, mỗi lúc mở một loại ---------- */

const _OV_GROUP_LIMIT = 8;
const _OV_LEVELS = { block: "Ưu tiên sửa", observe: "Nên xem", suggest: "Gợi ý" };

function _ovLink(label, onClick, id = "") {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "link";
  if (id) btn.id = id;
  btn.textContent = label;
  btn.addEventListener("click", onClick);
  return btn;
}

function _ovLevelMark(level) {
  const key = _OV_LEVELS[level] ? level : "observe";
  const mark = document.createElement("span");
  mark.className = `lvl ${key}`;
  mark.setAttribute("role", "img");
  mark.setAttribute("aria-label", _OV_LEVELS[key]);
  mark.title = _OV_LEVELS[key];
  return mark;
}

function _ovTodoLine(level, text, link) {
  const li = document.createElement("li");
  li.className = "todo-one";
  const p = document.createElement("p");
  p.append(_ovLevelMark(level), text);
  li.append(p, link);
  return li;
}

/* rows: [{ chap, level, note, hash }] theo thứ tự cần xem trước */
function _ovTodoGroup(kind, k, rows, extra = []) {
  if (rows.length === 0) return null;
  const top = rows[0];
  if (rows.length === 1 && extra.length === 0) {
    const msg = _uiGetMessage(`${kind}_one`, { k: _uiFmtInt(k), n: top.chap.number });
    return _ovTodoLine(top.level, msg.title, _ovLink(msg.button, () => navigateTo(top.hash), `${kind}-one`));
  }
  const li = document.createElement("li");
  const isOpen = _ovView.openGroup === kind;
  li.className = `srow${isOpen ? " is-open" : ""}`;
  const head = document.createElement("button");
  head.type = "button";
  head.className = "srow-h";
  head.id = kind;
  head.setAttribute("aria-expanded", String(isOpen));
  const title = document.createElement("span");
  title.className = "srow-t";
  title.append(
    _ovLevelMark(top.level),
    rows.length === 1
      ? _uiGetMessage(`${kind}_one`, { k: _uiFmtInt(k), n: top.chap.number }).title
      : _uiGetMessage(kind, { k: _uiFmtInt(k), m: rows.length }).title
  );
  head.append(title, _uiCreateIcon("i-down", "ic ic-sm chev"));
  head.addEventListener("click", () => {
    const open = li.classList.toggle("is-open");
    head.setAttribute("aria-expanded", String(open));
    if (open) _ovView.openGroup = kind;
    else if (_ovView.openGroup === kind) _ovView.openGroup = "";
  });
  const body = document.createElement("div");
  body.className = "srow-b";
  const list = document.createElement("ul");
  for (const row of rows.slice(0, _OV_GROUP_LIMIT)) {
    const item = document.createElement("li");
    const note = document.createElement("small");
    note.textContent = row.note;
    item.append(
      _ovLevelMark(row.level),
      _ovLink(`Chương ${row.chap.number}`, () => navigateTo(row.hash), `${kind}-${row.chap.id}`),
      note
    );
    list.appendChild(item);
  }
  body.appendChild(list);
  if (rows.length > _OV_GROUP_LIMIT) {
    const more = document.createElement("small");
    more.textContent = _uiGetMessage("ov_todo_more", { k: rows.length - _OV_GROUP_LIMIT }).title;
    body.appendChild(more);
  }
  if (extra.length > 0) {
    const people = document.createElement("ul");
    people.append(...extra);
    body.appendChild(people);
  }
  li.append(head, body);
  return li;
}

function _buildTodoList(data, container, bookId) {
  const items = Array.isArray(data.waiting_items) ? data.waiting_items : [];
  const ofKind = (kind) => items.filter((item) => item.kind === kind);
  const lines = [];

  for (const item of ofKind("outline_waiting")) {
    lines.push(
      _ovTodoLine(item.level, `Dàn ý chương ${item.chapter_number} chờ bạn duyệt.`,
        _ovLink("Xem dàn ý", () => navigateTo(item.target_hash)))
    );
  }
  for (const item of ofKind("run_error")) {
    lines.push(
      _ovTodoLine(item.level, `Lượt viết chương ${item.chapter_number} dừng ở bước ${_uiStepLabelVi(item.failed_status)}.`,
        _ovLink("Mở trang viết", () => navigateTo(item.target_hash)))
    );
  }
  for (const item of ofKind("chapter_needs_resave")) {
    lines.push(
      _ovTodoLine(item.level, `Chữ chương ${item.chapter_number} đã sửa sau lần ghi biên niên.`,
        _ovLink("Lưu lại biên niên", async () => {
          try {
            await callApi(`/api/chapters/${item.chapter_id}/summarize`, { method: "POST" });
            showToast("Đã lưu lại biên niên.");
            renderBookScreen(container, bookId);
          } catch (_e) {
            // Lỗi đã hiện qua callApi
          }
        }))
    );
  }

  /* chỗ máy thấy, mục sổ, sửa văn: đếm từ các chương, cùng một số với mục lục và thanh bên */
  const works = (data.chapters || []).map((chap) => ({ chap, work: _ovChapterWork(chap) })).reverse();
  const rank = { block: 0, observe: 1, suggest: 2 };
  const pick = (part, note, level) =>
    works
      .filter(({ work }) => work[part] > 0)
      .map(({ chap, work }) => ({
        chap,
        level: level(chap),
        note: note(work),
        hash: `#/chapters/${chap.id}/findings${part === "pending" ? "/pending" : ""}`,
      }))
      .sort((a, b) => (rank[a.level] ?? 1) - (rank[b.level] ?? 1));
  const total = (part) => works.reduce((sum, { work }) => sum + work[part], 0);

  const refine = pick("refine", () => _uiGetMessage("kt_ch_refine_failed").title, () => "block");
  const findings = pick(
    "findings",
    (work) => _uiGetMessage("kt_ch_findings", { k: work.findings }).title,
    (chap) => chap.max_finding_severity || "observe"
  );
  const pending = pick(
    "pending",
    (work) => _uiGetMessage("kt_ch_pending", { m: work.pending }).title,
    (chap) => (chap.has_pending_bundle ? "observe" : "suggest")
  );
  const people = ofKind("character_proposals").map((item) => {
    const li = document.createElement("li");
    const p = document.createElement("small");
    p.textContent = `${item.character_name || "Nhân vật"}: AI đề xuất bổ sung thẻ ở ${item.count} chỗ.`;
    li.append(p, _ovLink("Xem đề xuất", () => navigateTo(`#/chapters/${item.chapter_id}/findings/pending`)));
    return li;
  });
  lines.push(
    _ovTodoGroup("ov_todo_refine", total("refine"), refine),
    _ovTodoGroup("ov_todo_findings", total("findings"), findings),
    _ovTodoGroup("ov_todo_pending", total("pending"), pending, people)
  );

  for (const item of ofKind("act_without_cast")) {
    const msg = _uiGetMessage("ov_todo_no_focus", { act: `Hồi ${item.act_number}` });
    lines.push(_ovTodoLine(item.level, msg.title, _ovLink(msg.button, () => navigateTo(item.target_hash || "#/world/plot_ledger"))));
  }
  for (const item of ofKind("act_consolidation_needed")) {
    lines.push(
      _ovTodoLine(
        item.level,
        item.consolidation_state === "redo"
          ? `Hồi ${item.act_number} cần gộp lại vì có chương đã đổi sau lần gộp.`
          : `Hồi ${item.act_number} đã đóng mà chưa gộp.`,
        _ovLink("Mở Cốt truyện", () => navigateTo(item.target_hash || "#/world/plot_ledger"))
      )
    );
  }

  const shown = lines.filter(Boolean);
  if (shown.length === 0) return null;
  const ul = document.createElement("ul");
  ul.className = "todo-list";
  ul.append(...shown);
  _uiKeepOneOpen(ul);
  return ul;
}

function _buildBackgroundRunRow(bg, container, bookId) {
  const li = document.createElement("li");
  li.className = `ov-bg-item${bg.state === "running" ? " is-running" : ""}`;
  const textEl = document.createElement("div");
  const taskLabel = bg.task_label || `Lượt viết chương ${bg.chapter_number || ""}`;

  if (bg.state === "running") {
    const elapsed = _uiFormatElapsedVi(bg.step_start_at) || "vài giây";
    const msg = _uiGetMessage("ov_bg_running", { task: taskLabel, time: elapsed });
    const title = document.createElement("div");
    title.textContent = msg.title;
    textEl.appendChild(title);
    if (msg.body) {
      const small = document.createElement("div");
      small.className = "muted";
      small.textContent = msg.body;
      textEl.appendChild(small);
    }
    li.appendChild(textEl);
  } else if (bg.state === "failed") {
    const reasonText =
      typeof _uiResolveWritingRunError === "function"
        ? _uiResolveWritingRunError(bg).title
        : bg.error || "Có lỗi khi chạy.";
    const msg = _uiGetMessage("ov_bg_failed", { task: taskLabel, reason: reasonText });
    const title = document.createElement("div");
    title.className = "ov-bg-err";
    title.textContent = msg.title;
    textEl.appendChild(title);
    if (msg.body) {
      const small = document.createElement("div");
      small.className = "muted";
      small.textContent = msg.body;
      textEl.appendChild(small);
    }
    li.appendChild(textEl);

    const actions = document.createElement("div");
    actions.className = "ov-bg-actions";
    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.className = "btn btn-sm";
    retryBtn.textContent = msg.button || "Chạy lại";
    retryBtn.addEventListener("click", async () => {
      retryBtn.disabled = true;
      try {
        await callApi(`/api/writing_runs/${bg.writing_run_id}/resume`, {
          method: "POST",
        });
        showToast(_uiGetMessage("ov_bg_retry_started", { task: taskLabel }).title);
        renderBookScreen(container, bookId);
      } catch (_e) {
        retryBtn.disabled = false;
      }
    });
    actions.appendChild(retryBtn);

    const callsBtn = document.createElement("button");
    callsBtn.type = "button";
    callsBtn.className = "link";
    callsBtn.textContent = "Xem lần gọi";
    callsBtn.addEventListener("click", () =>
      navigateTo(`#/books/${bookId}/writing_steps/${bg.chapter_id}`)
    );
    actions.appendChild(callsBtn);
    li.appendChild(actions);
  } else {
    const doneTime = bg.done_at ? formatTimeVi(bg.done_at) : "";
    const msg = _uiGetMessage("ov_bg_done", {
      task: taskLabel,
      time: doneTime || "vừa xong",
    });
    textEl.textContent = msg.title;
    li.appendChild(textEl);
  }

  return li;
}

function _buildOverviewCardHeader(title, infoKey) {
  const head = document.createElement("div");
  head.className = "ov-card-h";
  const lbl = document.createElement("h2");
  lbl.textContent = title;
  head.appendChild(lbl);
  if (infoKey) {
    head.appendChild(_uiCreateInfoButton(infoKey, title));
  }
  return head;
}

function _hasActiveRunningInOverview(data) {
  if (!data || typeof data !== "object") return false;
  const bg = Array.isArray(data.background_runs) ? data.background_runs : [];
  if (bg.some((item) => item && item.state === "running")) return true;
  const chaps = Array.isArray(data.chapters) ? data.chapters : [];
  return chaps.some(
    (ch) =>
      ch &&
      ch.writing_run &&
      _UI_RUNNING_STEP_SET.has(String(ch.writing_run.status || ""))
  );
}

async function renderBookScreen(container, bookId, options = {}) {
  _clearBookOverviewPollTimer();
  const silentPoll = Boolean(options && options.silentPoll);
  const myGen = ++_bookLoadGen;
  const routeToken = typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;
  const isStaleLoad = () =>
    myGen !== _bookLoadGen ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken);

  const cachedSameBook =
    _lastBookOverviewSnapshot && _lastBookOverviewSnapshot.bookId === bookId
      ? _lastBookOverviewSnapshot.data
      : null;

  if (!cachedSameBook && !silentPoll) {
    container.replaceChildren();
    if (typeof _uiCreateSkeletonBlock === "function") {
      container.appendChild(_uiCreateSkeletonBlock("chapters"));
    }
  }

  let data = null;
  let tokenUsage = null;
  let loadError = null;
  try {
    const [ovRes, tokRes] = await Promise.all([
      callApi(`/api/books/${bookId}/overview`, {
        silentError: Boolean(cachedSameBook) || silentPoll,
      }),
      callApi(`/api/books/${bookId}/token_usage`, { silentError: true }).catch(
        () => null
      ),
    ]);
    data = ovRes;
    tokenUsage = tokRes;
    if (isStaleLoad()) return;
    _lastBookOverviewSnapshot = { bookId, data };
  } catch (e) {
    if (isStaleLoad()) return;
    loadError = e;
    if (cachedSameBook) {
      data = cachedSameBook;
    } else {
      const loadMsg = _uiGetMessage("er_load_failed", { what: "tổng quan sách" });
      container.replaceChildren();
      container.appendChild(
        _uiRenderMessage({
          kind: "err",
          title: loadMsg.title,
          body: loadMsg.body,
          buttonLabel: loadMsg.button,
          onButton: () => renderBookScreen(container, bookId),
        })
      );
      return;
    }
  }

  const book = data.book || {};
  if (book.id && book.deleted === 0) {
    _writeCurrentBookId(book.id);
  }
  const closing = _ovPickClosedAct(data.plot_units, _ovReadClosedActs(bookId));
  if (!closing.act) _ovWriteClosedActs(bookId, closing.ids);
  window.LandscapeStrip?.holdAct(Boolean(closing.act));
  if (typeof _refreshBookRailOverview === "function") {
    _refreshBookRailOverview(bookId, data);
  }

  updateTopbar({
    visible: true,
    title: book.title || "Tổng quan sách",
    backHash: "#/shelf",
  });

  const screen = document.createElement("div");
  screen.className = "ov-screen";

  if (loadError) {
    screen.appendChild(
      _uiRenderLoadError({
        timeText: formatTimeVi(new Date()),
        onReload: () => renderBookScreen(container, bookId),
      })
    );
  }

  const chapters = Array.isArray(data.chapters) ? data.chapters : [];
  const firstWritten = chapters.find((ch) => ch.has_text);

  const readAllBtn = document.createElement("button");
  readAllBtn.type = "button";
  readAllBtn.className = "btn";
  readAllBtn.appendChild(_uiCreateIcon("i-read", "ic ic-sm"));
  readAllBtn.appendChild(document.createTextNode("Đọc cả sách"));
  if (firstWritten) {
    readAllBtn.addEventListener("click", () => navigateTo(`#/chapters/${firstWritten.id}/read`));
  } else {
    const whySpan = document.createElement("span");
    whySpan.className = "sr";
    const lockMsg = _uiGetMessage("ov_reader_locked").title;
    _uiBindLockedButton(readAllBtn, whySpan, lockMsg);
    readAllBtn.title = lockMsg;
  }

  const bookMoreBtn = document.createElement("button");
  bookMoreBtn.type = "button";
  bookMoreBtn.className = "btn btn-icon";
  bookMoreBtn.setAttribute("aria-label", "Thêm việc với sách");
  bookMoreBtn.setAttribute("aria-haspopup", "menu");
  bookMoreBtn.appendChild(_uiCreateIcon("i-more", "ic"));
  bookMoreBtn.addEventListener("click", () => {
    _uiOpenMenu(bookMoreBtn, [
      {
        label: "Đổi tên sách",
        icon: "i-pen",
        onClick: () => _openRenameBookDialog(book, () => renderBookScreen(container, bookId), bookMoreBtn),
      },
      {
        label: "Tải cả sách (TXT)",
        icon: "i-download",
        disabledReason: firstWritten ? null : _uiGetMessage("ov_reader_locked").title,
        onClick: () => _triggerDownloadUrl(`/api/books/${bookId}/export?export_format=txt`),
      },
      {
        label: "Tải cả sách (MD)",
        icon: "i-download",
        disabledReason: firstWritten ? null : _uiGetMessage("ov_reader_locked").title,
        onClick: () => _triggerDownloadUrl(`/api/books/${bookId}/export?export_format=md`),
      },
    ]);
  });

  const head = _uiRenderPageHead({
    crumbs: [{ label: "Tủ sách", href: "#/shelf", onClick: () => navigateTo("#/shelf") }, "Tổng quan"],
    title: book.title || "Sách chưa đặt tên",
    stageTag: data.stage_label || "",
    actions: [readAllBtn, bookMoreBtn],
  });
  if (String(book.title || "").length > 40) head.classList.add("has-long-title");
  if (book.description) {
    const about = document.createElement("p");
    about.className = "ov-about";
    about.textContent = book.description;
    head.querySelector(".page-title").after(about);
  }
  screen.appendChild(head);

  // Tên hồi trên từng đỉnh núi; landscape_view.js đặt đúng chỗ. Mục lục đã có đủ chữ nên trình đọc màn hình bỏ qua
  const acts = data.has_acts && Array.isArray(data.plot_units) ? data.plot_units : [];
  for (const act of acts) {
    const label = document.createElement("span");
    label.className = "peak-label";
    label.dataset.act = String(act.act_number);
    label.setAttribute("aria-hidden", "true");
    label.textContent = `Hồi ${act.act_number}`;
    const name = _uiUnitName("act", act.title);
    if (acts.length <= 3 && name) {
      const small = document.createElement("small");
      small.textContent = name;
      label.appendChild(small);
    }
    screen.appendChild(label);
  }

  const nextEval = _evaluateOverviewNextRule(data);
  const nextBar = _uiRenderNextBar({
    rule: nextEval.rule,
    onAction: async (chosen, btn) => {
      const id = chosen && chosen.id;
      const runEntry = nextEval.activeRunEntry;
      if (id === "no_chapter" || id === "write_next") {
        _openStartWritingRunDialog({
          bookId,
          chapterId: data.next_chapter_id || null,
          chapterNumber: Number(data.next_chapter_number || 1),
          prevResaveChapter: data.previous_resave_chapter || null,
        });
      } else if (id === "run_error" && runEntry && runEntry.chapterId) {
        if (btn.disabled) return;
        _showRunResuming(btn, runEntry.run);
        try {
          await _requestRunResume(runEntry.run);
        } catch (_err) {
          // callApi đã hiện lỗi. Hỏi lại để cả thẻ việc nền và dòng tiếp theo cùng đổi.
        } finally {
          if (!isStaleLoad()) await renderBookScreen(container, bookId, { silentPoll: true });
        }
      } else if (id === "outline_waiting" && runEntry && runEntry.chapterId) {
        navigateTo(`#/chapters/${runEntry.chapterId}/edit`);
      } else if (id === "last_needs_resave" && data.previous_resave_chapter) {
        try {
          await callApi(`/api/chapters/${data.previous_resave_chapter.id}/summarize`, {
            method: "POST",
          });
          showToast("Đã lưu lại biên niên.");
          renderBookScreen(container, bookId);
        } catch (_e) {
          // Lỗi đã hiện qua callApi
        }
      } else if (id === "act_without_cast") {
        navigateTo("#/world/plot_ledger");
      }
    },
  });
  nextBar.classList.add("on-paper");
  screen.appendChild(nextBar);

  const body = document.createElement("div");
  body.className = "ov-body";

  // Cột trái: Mục lục
  const tocCard = document.createElement("section");
  tocCard.className = "ov-toc";
  const tocCardHead = _buildOverviewCardHeader("Mục lục", "w_toc");
  tocCard.appendChild(tocCardHead);

  if (chapters.length === 0) {
    const emptyMsg = _uiGetMessage("ov_toc_empty");
    tocCard.appendChild(
      _uiRenderEmpty({
        picture: "mountain",
        title: emptyMsg.title,
        body: emptyMsg.body,
        buttonLabel: emptyMsg.button,
        onButton: () => openChapterFormModal(bookId, null, () => renderBookScreen(container, bookId)),
      })
    );
  } else {
    const headSpacer = document.createElement("span");
    headSpacer.className = "spacer";
    tocCardHead.appendChild(headSpacer);
    tocCardHead.appendChild(
      _createNewChapterButton({
        bookId,
        getOverview: () => data,
        getActiveRun: () => nextEval.activeRunEntry,
        onBlankCreated: () => renderBookScreen(container, bookId),
      })
    );
    const groups = _ovChapterGroups(data);
    if (_ovView.bookId !== bookId || !_ovView.openActs) {
      _ovView = { bookId, openActs: new Set([_ovFirstOpenGroup(groups, data)]), shownInFull: new Set(), openGroup: "" };
    }
    const running = chapters.find((ch) => ch.status_label === "run");
    const ctx = {
      container,
      bookId,
      resave: data.previous_resave_chapter || null,
      boatId: (running || chapters.filter((ch) => ch.has_text).pop() || {}).id,
    };
    for (const group of groups) tocCard.appendChild(_buildOverviewGroup(group, ctx));
  }
  body.appendChild(tocCard);

  // Cột phải đứng thẳng dưới nước: 4 khối (gồm "AI đã dùng cho sách" từ 8b.4)
  const side = document.createElement("div");
  side.className = "ov-side";
  side.dataset.onLandscape = "water";

  const todoCard = document.createElement("section");
  todoCard.appendChild(_buildOverviewCardHeader("Việc chờ bạn", "ov_todo"));
  const todoList = _buildTodoList(data, container, bookId);
  if (todoList) {
    todoCard.appendChild(todoList);
  } else {
    const em = _uiGetMessage(chapters.length ? "ov_todo_done" : "ov_todo_empty");
    const box = document.createElement("div");
    box.className = "ov-card-b muted";
    box.textContent = `${em.title} ${em.body || ""}`.trim();
    todoCard.appendChild(box);
  }
  side.appendChild(todoCard);

  const bgCard = document.createElement("section");
  bgCard.appendChild(_buildOverviewCardHeader("Máy đang làm", "ov_bg"));
  const bgRuns = Array.isArray(data.background_runs) ? data.background_runs : [];
  if (bgRuns.length === 0) {
    const em = _uiGetMessage("ov_bg_empty");
    const box = document.createElement("div");
    box.className = "ov-card-b muted";
    box.textContent = em.title;
    bgCard.appendChild(box);
  } else {
    const ul = document.createElement("ul");
    ul.className = "ov-bg-list";
    for (const bg of bgRuns) {
      ul.appendChild(_buildBackgroundRunRow(bg, container, bookId));
    }
    bgCard.appendChild(ul);
  }
  side.appendChild(bgCard);

  const numsCard = document.createElement("section");
  numsCard.appendChild(_buildOverviewCardHeader("Sách đang ở đâu", "ov_nums"));
  const pc = data.progress_counts || {};
  const numsGrid = document.createElement("div");
  numsGrid.className = "nums";

  const addNum = (val, label) => {
    const d = document.createElement("div");
    const b = document.createElement("b");
    b.textContent = val;
    const s = document.createElement("span");
    s.textContent = label;
    d.appendChild(b);
    d.appendChild(s);
    numsGrid.appendChild(d);
  };

  const plan = pc.current_act_number && pc.planned_act_end_chapter
    ? `; hồi ${pc.current_act_number} dự kiến kết ở chương ${pc.planned_act_end_chapter}`
    : "";
  addNum(
    _uiFmtInt(pc.written_chapter_count || 0),
    `${_uiGetMessage("ov_num_chapters", { t: _uiFmtInt(pc.planned_total_chapters || 0) }).title}${plan}`
  );
  addNum(_uiFmtInt(pc.word_count || 0), _uiGetMessage("ov_num_words").title);
  const latestRun = pc.latest_writing_run;
  if (latestRun && latestRun.chapter_number) {
    let status = "đang chạy";
    if (latestRun.status === "done") {
      status = `xong lúc ${formatTimeVi(latestRun.done_at)}`;
    } else if (latestRun.status === "awaiting_outline_approval") {
      status = "chờ bạn duyệt dàn ý";
    } else if (latestRun.status === "error") {
      status = _isRunStopped(latestRun) ? "đã dừng" : "dừng vì lỗi";
    }
    addNum(`Chương ${latestRun.chapter_number}`, `lượt viết gần nhất, ${status}`);
  } else {
    addNum("Chưa có", "lượt viết nào");
  }
  numsCard.appendChild(numsGrid);
  side.appendChild(numsCard);

  const costCard = document.createElement("section");
  costCard.appendChild(_buildOverviewCardHeader("AI đã dùng cho sách", "ov_cost"));
  const costBody = document.createElement("div");
  costBody.className = "ov-card-b ov-cost-body";
  const tot = (tokenUsage && tokenUsage.total) || null;
  const callCount = tot ? Number(tot.call_count || 0) : 0;
  if (!tot || callCount === 0) {
    costBody.textContent = _uiGetMessage("ov_cost_empty").title;
  } else {
    const fmtTokCompact = (v) =>
      typeof _formatCompactTokenVi === "function"
        ? _formatCompactTokenVi(v)
        : v === null || v === undefined
        ? _uiGetMessage("ai_token_unknown").title
        : _uiFmtInt(v);
    const bCalls = document.createElement("b");
    bCalls.className = "mono-num";
    bCalls.textContent = _uiFmtInt(callCount);
    const bIn = document.createElement("b");
    bIn.className = "mono-num";
    bIn.textContent = fmtTokCompact(tot.input_tokens);
    const bOut = document.createElement("b");
    bOut.className = "mono-num";
    bOut.textContent = fmtTokCompact(tot.output_tokens);

    costBody.appendChild(bCalls);
    costBody.appendChild(document.createTextNode(" lần gọi, gửi đi "));
    costBody.appendChild(bIn);
    costBody.appendChild(document.createTextNode(" token, nhận về "));
    costBody.appendChild(bOut);
    costBody.appendChild(document.createTextNode(" token. "));

    const detailBtn = document.createElement("button");
    detailBtn.type = "button";
    detailBtn.className = "link";
    detailBtn.textContent = "Xem chi tiết";
    detailBtn.addEventListener("click", () => {
      if (typeof _aiCallsNextTab !== "undefined") {
        _aiCallsNextTab = "cost";
      }
      navigateTo(`#/books/${bookId}/writing_steps`);
    });
    costBody.appendChild(detailBtn);

    const missCnt = Number(tot.missing_token_calls || 0);
    if (missCnt > 0) {
      const missMsg = _uiGetMessage("ov_cost_missing", { k: missCnt });
      const missP = document.createElement("div");
      missP.className = "muted ov-cost-missing";
      missP.textContent = `${missMsg.title} ${missMsg.body || ""}`.trim();
      costBody.appendChild(missP);
    }
  }
  costCard.appendChild(costBody);
  side.appendChild(costCard);

  body.appendChild(side);
  screen.appendChild(body);

  // ô đang chọn vẫn được chọn sau khi vẽ lại
  _uiKeepFocus(container, () => container.replaceChildren(screen));
  if (closing.act && window.LandscapeStrip) _ovShowClosedAct(screen, book, closing);

  // Chỉ tự hỏi lại khi có lượt đang chạy thật trên máy chủ (phục vụ X4)
  if (_hasActiveRunningInOverview(data) && container.isConnected) {
    _bookOverviewPollTimer = setTimeout(() => {
      _bookOverviewPollTimer = null;
      if (isStaleLoad() || !container.isConnected) return;
      renderBookScreen(container, bookId, { silentPoll: true });
    }, 2500);
  }
}
