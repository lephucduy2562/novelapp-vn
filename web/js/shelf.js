/* ==========================================================================
   shelf.js — Màn hình Tủ sách (#/shelf) và Thùng rác (#/shelf/trash)
   ========================================================================== */

const _SHELF_VIEW_STORAGE_KEY = "novelapp_shelf_view";
const _START_SKIPPED_SESSION_KEY = "novelapp_start_skipped";

let _shelfLoadGen = 0;
let _lastShelfSnapshot = null;

const _SHELF_STEP_LABELS = {
  outlining: "Lập dàn ý",
  awaiting_outline_approval: "Chờ duyệt dàn ý",
  briefing: "Chuẩn bị cảnh",
  drafting: "Viết chương",
  refining: "Sửa văn",
  summarizing: "Ghi biên niên",
  updating_state: "Cập nhật sổ truyện",
};

function _shMsg(key, params) {
  if (typeof _uiGetMessage === "function") {
    return _uiGetMessage(key, params);
  }
  return { title: key, body: "", button: "" };
}

function _shIcon(id, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") {
    return _uiCreateIcon(id, cls);
  }
  const sp = document.createElement("span");
  sp.className = cls;
  sp.setAttribute("aria-hidden", "true");
  return sp;
}

function _shGetViewMode() {
  try {
    const val = localStorage.getItem(_SHELF_VIEW_STORAGE_KEY);
    if (val === "list" || val === "covers") return val;
  } catch (_e) {
    // Trình duyệt chặn localStorage
  }
  return "covers";
}

function _shSetViewMode(mode) {
  const safe = mode === "list" ? "list" : "covers";
  try {
    localStorage.setItem(_SHELF_VIEW_STORAGE_KEY, safe);
  } catch (_e) {
    // Trình duyệt chặn localStorage
  }
  return safe;
}

function _shIsStartSkipped() {
  try {
    return sessionStorage.getItem(_START_SKIPPED_SESSION_KEY) === "1";
  } catch (_e) {
    return false;
  }
}

function _shLowerFirstChar(text) {
  const s = String(text || "");
  if (!s) return "";
  const first = Array.from(s)[0];
  return first.toLocaleLowerCase("vi") + s.slice(first.length);
}

function _shTimestampsEqual(a, b) {
  if (!a || !b) return false;
  if (String(a) === String(b)) return true;
  const da = new Date(a).getTime();
  const db = new Date(b).getTime();
  if (Number.isNaN(da) || Number.isNaN(db)) return false;
  return da === db;
}

function _shFormatRelativeWhen(isoStr) {
  if (typeof _worldFormatRelativeTimeVi === "function") {
    return _worldFormatRelativeTimeVi(isoStr);
  }
  if (typeof formatDateTimeVi === "function") {
    return formatDateTimeVi(isoStr);
  }
  return String(isoStr || "");
}

function _shFormatTrashDate(isoStr) {
  if (typeof formatDateTimeVi === "function") {
    const parts = String(formatDateTimeVi(isoStr) || "").split(" ");
    return parts[0] || "";
  }
  return String(isoStr || "").slice(0, 10);
}

function _shFormatEditedLabel(book) {
  const when = _shFormatRelativeWhen(book.last_edited_at || book.created_at);
  if (_shTimestampsEqual(book.last_edited_at, book.created_at)) {
    return _shMsg("sh_created", { when }).title;
  }
  return _shMsg("sh_edited", { when }).title;
}

function _shFormatChapterCount(book) {
  const w = Number(book.written_chapter_count || 0);
  const all = Number(book.planned_total_chapters || 0);
  if (w === 0 && all === 0) return "";
  return _shMsg("sh_chapters", { w, all }).title;
}

function _shFormatActLabel(book) {
  return book.current_act_title ? String(book.current_act_title) : _shMsg("sh_no_act").title;
}

function _shGetWaitingDisplay(book) {
  const w = book && book.waiting_item;
  const writtenCount = Number((book && book.written_chapter_count) || 0);
  const nextNum = Number((book && book.next_chapter_number) || 1);

  if (w && w.kind === "outline_waiting") {
    const m = _shMsg("sh_wait_outline", { n: w.chapter_number });
    return {
      kind: w.kind,
      isWaiting: true,
      isError: false,
      icon: "i-arrow",
      text: m.title,
      button: m.button,
      hash: `#/chapters/${w.chapter_id}/edit`,
      openWriteDialog: false,
      listEmpty: false,
    };
  }
  if (w && w.kind === "run_error") {
    const m = _shMsg("sh_wait_error", { n: w.chapter_number });
    return {
      kind: w.kind,
      isWaiting: true,
      isError: true,
      icon: "i-warn",
      text: m.title,
      button: m.button,
      hash: `#/chapters/${w.chapter_id}/edit`,
      openWriteDialog: false,
      listEmpty: false,
    };
  }
  if (w && w.kind === "run_running") {
    const m = _shMsg("sh_wait_running", { n: w.chapter_number });
    return {
      kind: w.kind,
      isWaiting: false,
      isError: false,
      icon: "i-arrow",
      text: m.title,
      button: m.button,
      hash: `#/chapters/${w.chapter_id}/edit`,
      openWriteDialog: false,
      listEmpty: false,
    };
  }
  if (w && w.kind === "proposals_waiting") {
    const m = _shMsg("sh_wait_proposals", { k: w.count });
    return {
      kind: w.kind,
      isWaiting: true,
      isError: false,
      icon: "i-arrow",
      text: m.title,
      button: m.button,
      hash: `#/chapters/${w.chapter_id}/findings/pending`,
      openWriteDialog: false,
      listEmpty: false,
    };
  }

  const noneBtn = _shMsg("sh_wait_none", { n: nextNum }).button;
  if (writtenCount === 0) {
    return {
      kind: null,
      isWaiting: false,
      isError: false,
      icon: "i-info",
      text: _shMsg("sh_no_chapter").title,
      button: noneBtn,
      hash: null,
      openWriteDialog: true,
      listEmpty: true,
    };
  }
  return {
    kind: null,
    isWaiting: false,
    isError: false,
    icon: "i-info",
    text: _shMsg("sh_wait_none", { n: nextNum }).title,
    button: noneBtn,
    hash: null,
    openWriteDialog: true,
    listEmpty: true,
  };
}

function _shTriggerBookAction(book, display, trigger) {
  if (typeof setCurrentBookId === "function") {
    setCurrentBookId(book.id);
  }
  if (display.openWriteDialog) {
    if (typeof _openStartWritingRunDialog === "function") {
      _openStartWritingRunDialog({
        bookId: book.id,
        chapterId: book.next_chapter_id || null,
        chapterNumber: Number(book.next_chapter_number || 1),
        prevResaveChapter: book.previous_resave_chapter || null,
        trigger: trigger || null,
      });
    } else {
      navigateTo(`#/books/${book.id}`);
    }
    return;
  }
  if (display.hash) {
    _shLeftBookId = book.id;
    navigateTo(display.hash);
  }
}

function _shTriggerDownload(url) {
  if (!url) return;
  if (typeof _triggerDownloadUrl === "function") {
    _triggerDownloadUrl(url);
    return;
  }
  const link = document.createElement("a");
  link.href = url;
  link.setAttribute("download", "");
  link.className = "hidden";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
}

function _shOpenEditBookDialog(book, onSaved, trigger, { titleOnly = false } = {}) {
  if (typeof _uiOpenDialog !== "function") return;

  const body = document.createElement("div");
  body.className = "dlg-stack";

  const titleField = document.createElement("div");
  titleField.className = "field";
  const titleLbl = document.createElement("label");
  titleLbl.className = "f-label";
  titleLbl.htmlFor = "sh-edit-title";
  titleLbl.textContent = "Tên sách";
  titleLbl.appendChild(_uiCreateInfoButton("wz_name", "Tên sách"));
  const titleInp = document.createElement("input");
  titleInp.id = "sh-edit-title";
  titleInp.type = "text";
  titleInp.className = "input";
  titleInp.setAttribute("spellcheck", "false");
  titleInp.value = String(book.title || "");
  const titleErr = document.createElement("div");
  titleErr.id = "sh-edit-title-err";
  titleErr.className = "f-error";
  titleErr.hidden = true;
  titleField.appendChild(titleLbl);
  titleField.appendChild(titleInp);
  titleField.appendChild(titleErr);

  const descField = document.createElement("div");
  descField.className = "field";
  const descLbl = document.createElement("label");
  descLbl.className = "f-label";
  descLbl.htmlFor = "sh-edit-desc";
  descLbl.textContent = "Giới thiệu ngắn";
  descLbl.appendChild(_uiCreateInfoButton("wz_desc", "Giới thiệu ngắn"));
  const descTa = document.createElement("textarea");
  descTa.id = "sh-edit-desc";
  descTa.className = "textarea autogrow";
  descTa.rows = 3;
  descTa.setAttribute("spellcheck", "false");
  descTa.value = String(book.description || "");
  descField.appendChild(descLbl);
  descField.appendChild(descTa);

  body.appendChild(titleField);
  if (!titleOnly) body.appendChild(descField);

  let busy = false;
  let closed = false;
  titleInp.addEventListener("input", () => {
    titleErr.hidden = true;
    titleInp.removeAttribute("aria-invalid");
    titleInp.removeAttribute("aria-describedby");
  });

  const doSave = async () => {
    if (busy || closed) return;
    const nextTitle = titleInp.value.trim();
    if (!nextTitle) {
      titleErr.textContent = _shMsg("sh_title_need").title;
      titleErr.hidden = false;
      titleInp.setAttribute("aria-invalid", "true");
      titleInp.setAttribute("aria-describedby", "sh-edit-title-err");
      titleInp.focus();
      return;
    }
    busy = true;
    const dlgEl = document.getElementById("ui-dialog");
    if (dlgEl) {
      dlgEl.querySelectorAll("button").forEach((b) => {
        b.disabled = true;
      });
    }
    try {
      await callApi(`/api/books/${book.id}`, {
        method: "PATCH",
        body: titleOnly
          ? { title: nextTitle }
          : { title: nextTitle, description: descTa.value },
      });
      busy = false;
      if (closed) return;
      _uiCloseDialog(false, false);
      showToast(_shMsg(titleOnly ? "sh_rename_saved" : "sh_edit_saved").title);
      if (typeof onSaved === "function") onSaved();
    } catch (_err) {
      busy = false;
      if (dlgEl) {
        dlgEl.querySelectorAll("button").forEach((b) => {
          b.disabled = false;
        });
      }
    }
  };

  const requestClose = () => {
    if (busy) return;
    closed = true;
    _uiCloseDialog(true, true);
  };

  _uiOpenDialog({
    title: titleOnly ? "Đổi tên sách" : "Sửa tên và giới thiệu",
    bodyNode: body,
    trigger,
    onRequestClose: requestClose,
    onCancel: () => {
      closed = true;
    },
    actions: [
      {
        label: "Thôi",
        onClick: requestClose,
      },
      {
        label: "Lưu",
        primary: true,
        onClick: () => {
          doSave();
        },
      },
    ],
  });
  setTimeout(() => {
    if (!closed && document.contains(titleInp)) titleInp.focus();
  }, 30);
}

function _shOpenBookMenu(btn, book, container, isStale) {
  if (typeof _uiOpenMenu !== "function") return;
  const bookTitle = String(book.title || "");
  _uiOpenMenu(btn, [
    {
      label: "Sửa tên và giới thiệu",
      icon: "i-pen",
      onClick: () => {
        _shOpenEditBookDialog(
          book,
          () => {
            if (!isStale()) renderShelfScreen(container, { trash: false });
          },
          btn
        );
      },
    },
    {
      label: "Tải sách về (chữ thường)",
      icon: "i-download",
      onClick: () => _shTriggerDownload(`/api/books/${book.id}/export?export_format=txt`),
    },
    {
      label: "Tải sách về (có định dạng)",
      icon: "i-download",
      onClick: () => _shTriggerDownload(`/api/books/${book.id}/export?export_format=md`),
    },
    {
      label: "Bỏ vào thùng rác…",
      icon: "i-trash",
      danger: true,
      onClick: () =>
        _shTrashBook(
          book,
          _shMsg("sh_trash_ask", {
            title: bookTitle,
            w: Number(book.written_chapter_count || 0),
          }),
          btn,
          container,
          isStale
        ),
    },
  ]);
}

async function _shTrashBook(book, ask, btn, container, isStale) {
  const bookTitle = String(book.title || "");
  const confirmed =
    typeof _uiConfirm === "function"
      ? await _uiConfirm({
          title: ask.title,
          body: ask.body,
          confirmLabel: ask.button || "Bỏ vào thùng rác",
          cancelLabel: "Thôi",
          danger: true,
          trigger: btn,
        })
      : false;
  if (!confirmed || isStale()) return;
  try {
    await callApi(`/api/books/${book.id}`, { method: "DELETE" });
    _shForgetSetupRun(book.id);
    const trashedMsg = _shMsg("sh_trashed", { title: bookTitle });
    showToast(trashedMsg.title, {
      undoLabel: trashedMsg.button || "Hoàn tác",
      onUndo: async () => {
        try {
          await callApi(`/api/books/${book.id}/undelete`, { method: "POST" });
          showToast(_shMsg("sh_restored", { title: bookTitle }).title);
          const rootEl = document.getElementById("app-root");
          const curHash =
            typeof window !== "undefined" && window.location
              ? window.location.hash
              : "";
          if (rootEl && (curHash === "#/shelf" || curHash === "#/shelf/trash")) {
            renderShelfScreen(rootEl, { trash: curHash === "#/shelf/trash" });
          }
        } catch (_undoErr) {
          // Lỗi đã hiện qua callApi
        }
      },
    });
    if (!isStale()) renderShelfScreen(container, { trash: false });
  } catch (_err) {
    // Lỗi đã hiện qua callApi
  }
}

function _shOpenPurgeSingleDialog(book, container, isStale, trigger) {
  if (typeof _uiOpenDialog !== "function") return;
  const bookTitle = String(book.title || "");
  const msg = _shMsg("sh_purge_ask", { title: bookTitle });
  const body = document.createElement("div");
  const p = document.createElement("p");
  p.textContent = msg.body;
  body.appendChild(p);

  let busy = false;
  const requestClose = () => {
    if (busy) return;
    _uiCloseDialog(true, true);
  };
  _uiOpenDialog({
    title: msg.title,
    bodyNode: body,
    trigger,
    onRequestClose: requestClose,
    actions: [
      {
        label: "Thôi",
        autofocus: true,
        onClick: requestClose,
      },
      {
        label: _shMsg("sh_backup_first").title,
        onClick: () => {
          if (busy) return;
          _uiCloseDialog(false, false);
          navigateTo("#/tools");
        },
      },
      {
        label: msg.button || "Xóa hẳn sách",
        danger: true,
        onClick: async () => {
          if (busy) return;
          busy = true;
          const dlgEl = document.getElementById("ui-dialog");
          if (dlgEl) dlgEl.querySelectorAll("button").forEach((b) => (b.disabled = true));
          try {
            await callApi(`/api/books/${book.id}/purge`, { method: "POST" });
            _uiCloseDialog(false, false);
            showToast(_shMsg("sh_purged", { title: bookTitle }).title);
            if (!isStale()) renderShelfScreen(container, { trash: true });
          } catch (_err) {
            busy = false;
            _uiCloseDialog(false, false);
            if (!isStale()) renderShelfScreen(container, { trash: true });
          }
        },
      },
    ],
  });
}

function _shOpenPurgeAllDialog(trashedBooks, container, isStale, trigger) {
  if (typeof _uiOpenDialog !== "function") return;
  const total = trashedBooks.length;
  const msg = _shMsg("sh_purge_all_ask", { k: total });
  const body = document.createElement("div");

  const ul = document.createElement("ul");
  ul.className = "dlg-list";
  for (const b of trashedBooks) {
    const li = document.createElement("li");
    li.appendChild(_shIcon("i-book", "ic ic-sm"));
    const span = document.createElement("span");
    span.appendChild(document.createTextNode(String(b.title || "")));
    const sm = document.createElement("small");
    const w = Number(b.written_chapter_count || 0);
    sm.textContent = w > 0 ? `${w} chương có chữ` : "Chưa có chương nào";
    span.appendChild(sm);
    li.appendChild(span);
    ul.appendChild(li);
  }
  body.appendChild(ul);

  const p = document.createElement("p");
  p.textContent = msg.body;
  body.appendChild(p);

  let busy = false;
  const requestClose = () => {
    if (busy) return;
    _uiCloseDialog(true, true);
  };
  _uiOpenDialog({
    title: msg.title,
    bodyNode: body,
    trigger,
    onRequestClose: requestClose,
    actions: [
      {
        label: "Thôi",
        autofocus: true,
        onClick: requestClose,
      },
      {
        label: _shMsg("sh_backup_first").title,
        onClick: () => {
          if (busy) return;
          _uiCloseDialog(false, false);
          navigateTo("#/tools");
        },
      },
      {
        label: msg.button || `Xóa hẳn ${total} sách`,
        danger: true,
        onClick: async () => {
          if (busy) return;
          busy = true;
          const dlgEl = document.getElementById("ui-dialog");
          if (dlgEl) dlgEl.querySelectorAll("button").forEach((b) => (b.disabled = true));
          let purgedCount = 0;
          for (const item of trashedBooks) {
            try {
              await callApi(`/api/books/${item.id}/purge`, {
                method: "POST",
                silentError: purgedCount > 0,
              });
              purgedCount += 1;
            } catch (_err) {
              _uiCloseDialog(false, false);
              if (purgedCount > 0) {
                const partMsg = _shMsg("sh_purge_part", { k: purgedCount, all: total });
                showToast(`${partMsg.title} ${partMsg.body}`.trim(), true);
              }
              if (!isStale()) renderShelfScreen(container, { trash: true });
              return;
            }
          }
          _uiCloseDialog(false, false);
          showToast(_shMsg("sh_purged_all", { k: total }).title);
          if (!isStale()) renderShelfScreen(container, { trash: true });
        },
      },
    ],
  });
}

function _markInterruptedDismissed() {
  try {
    sessionStorage.setItem("novelapp_interrupted_dismissed", "1");
  } catch (_e) {
    // Bỏ qua nếu sessionStorage bị chặn
  }
}

function _isInterruptedDismissed() {
  try {
    return sessionStorage.getItem("novelapp_interrupted_dismissed") === "1";
  } catch (_e) {
    return false;
  }
}

function _openInterruptedRunsDialog(interruptedRuns, booksList, onAfterResume) {
  if (typeof _uiOpenDialog !== "function") return;
  const bookTitleById = new Map();
  for (const b of booksList || []) {
    if (b && b.id) bookTitleById.set(b.id, b.title || "");
  }

  const titleMsg = _shMsg("gd_title").title;
  const bodyMsg = _shMsg("gd_body", { k: interruptedRuns.length }).title;
  const laterMsg = _shMsg("gd_later");
  const resumingLabel = _shMsg("gd_resuming").title;

  const bodyNode = document.createElement("div");
  const introP = document.createElement("p");
  introP.textContent = bodyMsg;
  bodyNode.appendChild(introP);

  for (const run of interruptedRuns) {
    const row = document.createElement("div");
    row.className = "gd-item";

    const info = document.createElement("div");
    const bookName = bookTitleById.get(run.book_id) || "";
    const chNum = run.chapter_number || run.chapter_id || "";
    const bEl = document.createElement("b");
    bEl.textContent = bookName
      ? `${bookName} · Lượt viết chương ${chNum}`
      : `Lượt viết chương ${chNum}`;

    const timeText = run.last_activity_at
      ? formatTimeVi(run.last_activity_at)
      : run.created_at
      ? formatTimeVi(run.created_at)
      : "";
    const stepLabel =
      _SHELF_STEP_LABELS[String(run.failed_status || "")] || "đang chạy";
    let rowDesc = "";
    if (run.failed_status === "drafting") {
      rowDesc = _shMsg("gd_row_drafting", { time: timeText }).title;
    } else if (run.failed_status === "updating_state") {
      rowDesc = _shMsg("gd_row_update", { time: timeText }).title;
    } else {
      rowDesc = _shMsg("gd_row", { step: stepLabel, time: timeText }).title;
    }
    const smEl = document.createElement("small");
    smEl.textContent = rowDesc;

    info.appendChild(bEl);
    info.appendChild(smEl);
    row.appendChild(info);

    const openBtn = document.createElement("button");
    openBtn.type = "button";
    openBtn.className = "btn btn-sm";
    openBtn.textContent = `Mở chương ${chNum}`;
    openBtn.addEventListener("click", () => {
      if (typeof _uiCloseDialog === "function") _uiCloseDialog(false);
      navigateTo(`#/chapters/${run.chapter_id}/edit`);
    });
    row.appendChild(openBtn);

    const resumeBtn = document.createElement("button");
    resumeBtn.type = "button";
    resumeBtn.className = "btn btn-sm";
    resumeBtn.appendChild(_shIcon("i-refresh", "ic ic-sm"));
    resumeBtn.appendChild(document.createTextNode("Chạy tiếp"));
    let resuming = false;
    resumeBtn.addEventListener("click", async () => {
      if (resuming) return;
      resuming = true;
      resumeBtn.disabled = true;
      openBtn.disabled = true;
      resumeBtn.textContent = resumingLabel;
      try {
        await callApi(`/api/writing_runs/${run.id}/resume`, { method: "POST" });
        if (typeof _uiCloseDialog === "function") _uiCloseDialog(false);
        if (typeof onAfterResume === "function") onAfterResume(run);
      } catch (_err) {
        resuming = false;
        resumeBtn.disabled = false;
        openBtn.disabled = false;
        resumeBtn.replaceChildren();
        resumeBtn.appendChild(_shIcon("i-refresh", "ic ic-sm"));
        resumeBtn.appendChild(document.createTextNode("Chạy tiếp"));
      }
    });
    row.appendChild(resumeBtn);

    bodyNode.appendChild(row);
  }

  const footNote = document.createElement("p");
  footNote.className = "small";
  footNote.textContent = laterMsg.title;
  bodyNode.appendChild(footNote);

  _uiOpenDialog({
    title: titleMsg,
    bodyNode,
    dismissible: true,
    onCancel: () => {
      _markInterruptedDismissed();
    },
    actions: [
      {
        label: laterMsg.button || "Để sau",
        primary: true,
        autofocus: true,
        onClick: () => {
          _markInterruptedDismissed();
          if (typeof _uiCloseDialog === "function") _uiCloseDialog(true);
        },
      },
    ],
  });
}

/* ---------- Hai cách tạo sách và nhóm Đang thiết lập (GĐ8d 8d.1, Q255) ---------- */

/** Mở chỗ kết nối AI: đã có nhà cung cấp nhưng thiếu khóa thì vào Cài đặt, chưa có thì mở hộp nhanh. */
function _shOpenAiConnect(providerData, trigger, onSaved) {
  if (_stExtractProviderInfo(providerData).hasAnyProvider) {
    navigateTo("#/settings");
    return;
  }
  openQuickAiDialog({ trigger, onSaved });
}

function _shPartLabel(step) {
  return _BOOK_SETUP_PARTS[_bsPartIndex(step)].label;
}

function _shOpenSetupMenu(btn, book, container, isStale) {
  _uiOpenMenu(btn, [
    {
      label: "Đổi tên sách",
      icon: "i-pen",
      onClick: () =>
        _shOpenEditBookDialog(
          book,
          () => {
            if (!isStale()) renderShelfScreen(container, { trash: false });
          },
          btn,
          { titleOnly: true }
        ),
    },
    {
      label: _shMsg("bs_skip_note").button,
      icon: "i-arrow",
      onClick: async () => {
        let setup;
        try {
          setup = await callApi(`/api/books/${book.id}/book_setup`);
        } catch (_err) {
          return; // Lý do đã hiện qua callApi
        }
        if (isStale()) return;
        _bsOpenFinishDialog({ bookId: book.id, setup, trigger: btn, cancelLabel: "Thôi" });
      },
    },
    {
      label: "Bỏ vào thùng rác…",
      icon: "i-trash",
      danger: true,
      onClick: () => {
        const ask = _shMsg("sh_setup_trash_ask", { title: book.title });
        const isRunning = book.waiting_item && _shSetupWaitState(book.waiting_item) === "running";
        const runNote = isRunning ? `${_shMsg("sh_setup_trash_running").title} ` : "";
        _shTrashBook(
          book,
          { ...ask, body: `${runNote}${ask.body}` },
          btn,
          container,
          isStale
        );
      },
    },
  ]);
}

function _shSetupWaitText(waitingItem) {
  return _shMsg(`sh_setup_${waitingItem.kind}`).title;
}

/** Việc của sách đang thiết lập: "running" | "error" | "waiting" | "chosen". */
function _shSetupWaitState(waitingItem) {
  return waitingItem.kind.split("_").pop();
}

function _shBuildSetupWaitLine(waitingItem) {
  const state = _shSetupWaitState(waitingItem);
  const line = document.createElement("div");
  line.className = `bk-n ${{ running: "going", error: "err", waiting: "wait" }[state] || "muted"}`;
  if (state === "running") {
    const dot = document.createElement("span");
    dot.className = "run-dot";
    dot.setAttribute("aria-hidden", "true");
    line.appendChild(dot);
  } else {
    line.appendChild(_shIcon({ error: "i-warn", waiting: "i-arrow" }[state] || "i-info", "ic ic-sm"));
  }
  const text = document.createElement("span");
  text.textContent = _shSetupWaitText(waitingItem);
  if (state === "running") {
    const clock = document.createElement("span");
    clock.className = "sh-elapsed";
    clock.dataset.startedAt = waitingItem.started_at;
    text.appendChild(clock);
  }
  line.appendChild(text);
  return line;
}

/* ---- Theo dõi lượt AI của các sách đang thiết lập, chạy ở mọi màn ---- */

const _SH_RUN_WATCH_MS = 2000;
// Rời màn thiết lập là hỏi ngay; lần hỏi ấy thấy AI đã xong thì xong lúc tác giả còn ở màn.
const _SH_RUN_LEAVE_MS = 1000;
// Lượt đọc ý tưởng có thể ra câu hỏi, bốn cảnh, chỗ chưa khớp, hoặc đi luôn tới ba hướng.
const _SH_ASK_SUBJECTS = ["questions", "scenes", "mismatch", "directions"];
const _SH_RUN_STEPS = { directions: "direction", world: "world", card: "character", plan: "opening" };
// Mã sách → lượt đang chạy: { subject, lastEdited } đọc từ máy chủ, mỗi lần đọc ghi mới; lượt nhờ ở cửa sổ này
// có thêm askedAt, isCalling và outcome ("done" | "failed" | "" khi không rõ).
const _shRuns = new Map();
let _shRunTimer = null;
let _shRunReading = null;
// Tăng mỗi khi có việc làm lần đọc bắt đầu trước đó thành cũ.
let _shRunEpoch = 0;
let _shHasReadRuns = false;
let _shLatestSetupBooks = null;

function _shGetSetupIdOf(hash) {
  const match = /^#\/book_setup\/(\d+)/.exec(hash || "");
  return match ? Number(match[1]) : null;
}

function _shStartRead() {
  return { epoch: _shRunEpoch, at: Date.now() };
}

/** Hẹn lần hỏi sau. Màn thiết lập tự hỏi cho cuốn của nó, nên chỉ hỏi khi còn cuốn khác đang chạy. */
function _shScheduleRunWatch() {
  clearTimeout(_shRunTimer);
  _shRunTimer = null;
  if (_shRunReading) return;
  const openId = _shGetSetupIdOf(_currentHash);
  if ([..._shRuns.keys()].some((id) => id !== openId)) {
    _shRunTimer = setTimeout(_shReadRunsNow, _SH_RUN_WATCH_MS);
  }
}

async function _shReadRunsNow() {
  clearTimeout(_shRunTimer);
  _shRunReading?.abort();
  const reading = new AbortController();
  _shRunReading = reading;
  const read = _shStartRead();
  let data = null;
  try {
    data = await callApi("/api/shelf", { silentError: true, signal: reading.signal });
  } catch (err) {
    if (err.isSessionExpired) _shStopRunWatch();
    // Lỗi khác thì lần sau hỏi lại
  }
  if (_shRunReading !== reading) return;
  _shRunReading = null;
  if (data) _shTakeSetupBooks(data.setup_books || [], read);
  _shScheduleRunWatch();
}

/** Nhận danh sách vừa đọc từ GET /api/shelf: nhớ cuốn đang chạy, báo cuốn vừa xong hay hỏng. */
function _shTakeSetupBooks(setupBooks, read) {
  if (read.epoch !== _shRunEpoch) return;
  _shHasReadRuns = true;
  _shLatestSetupBooks = setupBooks;
  const openId = _shGetSetupIdOf(_currentHash);
  const runningIds = new Set();
  for (const book of setupBooks) {
    const item = book.waiting_item;
    if (!item || _shSetupWaitState(item) !== "running") continue;
    const run = _shRuns.get(book.id);
    const now = {
      subject: item.kind.split("_")[0],
      lastEdited: book.last_edited_at,
    };
    if (run && run.isCalling) Object.assign(run, now, { isStopping: false });
    else _shRuns.set(book.id, now);
    runningIds.add(book.id);
  }
  for (const [id, run] of [..._shRuns]) {
    // Lượt vừa nhờ có thể chưa kịp ghi ở máy chủ: đợi chính lời gọi ấy trả về.
    if (run.isCalling || runningIds.has(id)) continue;
    _shRuns.delete(id);
    _shRunEpoch += 1;
    // Không còn trong danh sách là đã vào thùng rác hay đã vào viết.
    const book = setupBooks.find((b) => b.id === id);
    const isSeen = id === openId || read.at - run.leftAt < _SH_RUN_LEAVE_MS;
    const end = book && !isSeen && !run.isStopping && _shDescribeRunEnd(run, book);
    if (end) _shNotifyRunEnd(book, end);
  }
  _shScheduleRunWatch();
}

/** Lượt vừa kết thúc thế nào: { kind, hash } để báo, null khi nó bị dừng chứ không xong hay hỏng. */
function _shDescribeRunEnd(run, book) {
  const base = `#/book_setup/${book.id}`;
  const { kind } = book.waiting_item || { kind: "" };
  const subject = kind.split("_")[0];
  if (kind.endsWith("_error")) {
    // Lỗi viết hồ sơ và chia chặng hiện ngay ở phần của nó; các lỗi khác hiện khi mở sách.
    const isInPart = subject === "card" || subject === "plan";
    return { kind, hash: isInPart ? `${base}/${_SH_RUN_STEPS[subject]}` : base };
  }
  // Không biết lời gọi trả về ra sao thì xem sách có được ghi thêm gì từ lần đọc trước không.
  const isDone = run.outcome
    ? run.outcome === "done"
    : run.lastEdited
      ? book.last_edited_at !== run.lastEdited
      : Date.parse(book.last_edited_at) > run.askedAt;
  if (!isDone) return null;
  const isAsk = _SH_ASK_SUBJECTS.includes(run.subject) && run.subject !== "directions";
  const isOwn = isAsk ? _SH_ASK_SUBJECTS.includes(subject) : subject === run.subject;
  if (isOwn && kind.endsWith("_waiting")) return { kind, hash: base };
  // Sách không còn việc chờ, hay đang chờ việc khác: báo đúng việc vừa chạy và mở phần của nó.
  const step = _SH_RUN_STEPS[run.subject];
  return { kind: `${run.subject}_waiting`, hash: step ? `${base}/${step}` : base };
}

function _shNotifyRunEnd(book, { kind, hash }) {
  const what = _shLowerWait(_shSetupWaitText({ kind }));
  const msg = _shMsg("bs_notice", { title: book.title, what });
  _uiDropNotices(book.id);
  _uiQueueNotice({
    key: book.id,
    text: msg.title,
    actionLabel: msg.button,
    onAction: () => navigateTo(hash),
  });
}

/** Vừa nhờ AI ở Thiết lập sách; call là lời gọi đang chờ, subject như ở waiting_item.kind. */
function _shTrackSetupRun(bookId, subject, call) {
  const run = { subject, askedAt: Date.now(), isCalling: true };
  _shRuns.set(bookId, run);
  _shRunEpoch += 1;
  const settle = (outcome) => {
    if (_shRuns.get(bookId) !== run) return;
    run.isCalling = false;
    run.outcome = outcome;
    _shRunEpoch += 1;
    if (run.isStopping || (outcome && _shGetSetupIdOf(_currentHash) === bookId)) _shRuns.delete(bookId);
  };
  call.then(
    () => settle("done"),
    // Mất mạng, hay 409 (đã dừng, hoặc sách đang có lượt khác) thì chưa biết lượt này ra sao.
    (err) => settle(err.isNetworkError || err.status === 409 ? "" : "failed")
  );
  _shScheduleRunWatch();
}

/** Tác giả bấm Dừng: lượt này kết thúc thì không báo, trừ khi lần hỏi sau thấy nó vẫn chạy. */
function _shMarkRunStopping(bookId) {
  const run = _shRuns.get(bookId);
  if (run) run.isStopping = true;
}

/** Sách đã vào thùng rác hay đã vào viết: thôi theo dõi, bỏ cả lời báo đang đợi. */
function _shForgetSetupRun(bookId) {
  _shRuns.delete(bookId);
  _shRunEpoch += 1;
  _uiDropNotices(bookId);
}

/** Đăng xuất hay hết phiên: dừng hẳn, lần đăng nhập sau đọc lại từ đầu. */
function _shStopRunWatch() {
  _shRuns.clear();
  _shRunEpoch += 1;
  clearTimeout(_shRunTimer);
  _shRunTimer = null;
  _shRunReading?.abort();
  _shRunReading = null;
  _shHasReadRuns = false;
  _shLatestSetupBooks = null;
  _uiDropNotices();
}

/** Đổi màn, gọi ngay sau khi _currentHash đã là màn mới. */
function _shOnRouteChange(oldHash) {
  if (_currentHash === "#/login") {
    _shStopRunWatch();
    return;
  }
  const openId = _shGetSetupIdOf(_currentHash);
  const leftId = _shGetSetupIdOf(oldHash);
  if (openId !== null) _uiDropNotices(openId);
  const left = leftId !== openId && _shRuns.get(leftId);
  if (left && !left.isCalling) {
    left.leftAt = Date.now();
    _shRunEpoch += 1;
    // Tủ sách tự đọc danh sách lúc dựng màn, không cần hỏi thêm.
    if (!_currentHash.startsWith("#/shelf")) {
      _shReadRunsNow();
      return;
    }
  }
  _shScheduleRunWatch();
}

/** Màn đã dựng xong, tức là đã đăng nhập: mở app hay tải lại trang thì đọc một lần. */
function _shReadRunsOnce() {
  if (_shHasReadRuns || _shRunReading || window.location.hash === "#/login") return;
  _shReadRunsNow();
}

/** Có cuốn AI đang chạy thì đồng hồ chạy theo, xong hay lỗi thì tủ sách tự hiện lại. */
function _shWatchSetupRuns(setupBooks, container, isStale) {
  const readRuns = (books) =>
    JSON.stringify(books.map((b) => [b.id, b.waiting_item && b.waiting_item.kind]));
  const shownRuns = readRuns(setupBooks);
  const showClocks = () => {
    for (const clock of container.querySelectorAll(".sh-elapsed")) {
      const time = _uiFormatElapsedVi(clock.dataset.startedAt);
      clock.textContent = `, ${_shMsg("sh_setup_elapsed", { time }).title}`;
    }
  };
  const tick = () => {
    if (isStale()) return;
    showClocks();
    // Đang mở hộp hay menu thì chờ, để không mất chữ đang gõ.
    const isLayerOpen = ["ui-dialog", "ui-menu"].some((id) => {
      const layer = document.getElementById(id);
      return layer && !layer.hidden;
    });
    // Chỗ theo dõi chung hỏi máy chủ, ở đây chỉ xem lần đọc mới nhất.
    if (!isLayerOpen && _shLatestSetupBooks && readRuns(_shLatestSetupBooks) !== shownRuns) {
      renderShelfScreen(container, { trash: false });
      return;
    }
    setTimeout(tick, 1000);
  };
  showClocks();
  setTimeout(tick, 1000);
}

function _shBuildSetupRow(book, container, isStale) {
  const partIndex = _bsPartIndex(book.current_step);
  const li = document.createElement("li");
  li.className = "pre-i";

  // Ruột sách chưa có bìa, sáu mũi khâu ở gáy ứng với sáu phần.
  const sew = document.createElement("div");
  sew.className = "sew";
  sew.setAttribute("aria-hidden", "true");
  _BOOK_SETUP_PARTS.forEach((_part, index) => {
    const stitch = document.createElement("i");
    stitch.className = index < partIndex ? "ok" : index === partIndex ? "on" : "";
    sew.appendChild(stitch);
  });
  li.appendChild(sew);

  const info = document.createElement("div");
  info.className = "bk-info";
  const h3 = document.createElement("h3");
  h3.className = "bk-t";
  h3.textContent = book.title;
  info.appendChild(h3);
  if (book.title === _BOOK_SETUP_UNNAMED_TITLE && book.author_text_excerpt) {
    const desc = document.createElement("p");
    desc.className = "bk-d";
    desc.textContent = book.author_text_excerpt;
    info.appendChild(desc);
  }
  const meta = document.createElement("div");
  meta.className = "bk-m";
  const partSpan = document.createElement("span");
  partSpan.textContent = _shMsg("sh_setup_part", {
    n: partIndex + 1,
    part: _shPartLabel(book.current_step),
  }).title;
  const whenSpan = document.createElement("span");
  whenSpan.textContent = _shFormatEditedLabel(book);
  meta.appendChild(partSpan);
  meta.appendChild(whenSpan);
  info.appendChild(meta);
  if (book.waiting_item) info.appendChild(_shBuildSetupWaitLine(book.waiting_item));
  li.appendChild(info);

  const acts = document.createElement("div");
  acts.className = "pre-a";
  const goBtn = document.createElement("button");
  goBtn.type = "button";
  goBtn.className = "btn btn-sm";
  goBtn.textContent = "Làm tiếp";
  goBtn.setAttribute("aria-label", `Làm tiếp ${book.title}`);
  goBtn.addEventListener("click", () => navigateTo(`#/book_setup/${book.id}`));
  acts.appendChild(goBtn);
  const moreBtn = document.createElement("button");
  moreBtn.type = "button";
  moreBtn.className = "btn btn-sm btn-quiet btn-icon";
  moreBtn.setAttribute("aria-haspopup", "menu");
  moreBtn.setAttribute("aria-expanded", "false");
  moreBtn.setAttribute("aria-label", `Việc với sách ${book.title}`);
  moreBtn.appendChild(_shIcon("i-more", "ic ic-sm"));
  moreBtn.addEventListener("click", () => _shOpenSetupMenu(moreBtn, book, container, isStale));
  acts.appendChild(moreBtn);
  li.appendChild(acts);
  return li;
}

function _shBuildSetupGroup(setupBooks, container, isStale) {
  const card = document.createElement("section");
  card.className = "card pre-group";
  const head = document.createElement("div");
  head.className = "card-h";
  const h2 = document.createElement("h2");
  h2.className = "card-t";
  h2.textContent = "Đang thiết lập";
  head.appendChild(h2);
  head.appendChild(_uiCreateInfoButton("sh_pre", "Đang thiết lập"));
  const tag = document.createElement("span");
  tag.className = "tag";
  tag.textContent = _shMsg("sh_count", { k: setupBooks.length }).title;
  head.appendChild(tag);
  card.appendChild(head);
  const body = document.createElement("div");
  body.className = "card-b";
  const list = document.createElement("ul");
  list.className = "pre-l";
  for (const book of setupBooks) list.appendChild(_shBuildSetupRow(book, container, isStale));
  body.appendChild(list);
  card.appendChild(body);
  return card;
}

/** Hai cách tạo đứng cạnh nhau dưới mặt nước, hiện khi tủ sách trống. */
function _shBuildWays(aiReady, onAi) {
  const wrap = document.createElement("div");
  wrap.className = "ways";
  const addWay = (msg, note, label, cls, onClick) => {
    const box = document.createElement("section");
    const h3 = document.createElement("h3");
    h3.textContent = msg.title;
    const p = document.createElement("p");
    p.textContent = msg.body;
    box.appendChild(h3);
    box.appendChild(p);
    if (note) {
      const noteP = document.createElement("p");
      noteP.className = "ways-need";
      noteP.textContent = note;
      box.appendChild(noteP);
    }
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = cls;
    btn.textContent = label;
    btn.addEventListener("click", () => onClick(btn));
    box.appendChild(btn);
    wrap.appendChild(box);
  };
  const aiMsg = _shMsg("sh_way_ai");
  const noAi = _shMsg("sh_way_no_ai");
  addWay(
    aiMsg,
    aiReady ? "" : noAi.title,
    aiReady ? aiMsg.button : noAi.button,
    "btn btn-primary",
    onAi
  );
  const manualMsg = _shMsg("sh_way_manual");
  addWay(manualMsg, "", manualMsg.title, "btn", () => navigateTo("#/books/new"));
  return wrap;
}

/* ---------- Dãy núi: mỗi cuốn sách là một hòn núi, chữ trên trời và dưới nước đứng theo núi ---------- */

/** Khung chữ của một hòn núi. Trả về phần dưới nước để màn điền tiếp. */
function _shBuildPeak({ title, act = "", desc = "", openLabel = "", onOpen = null, cls = "" }) {
  const article = document.createElement("article");
  article.className = `bk ${cls}`.trim();
  article.setAttribute("aria-label", title);
  if (onOpen) {
    const mountain = document.createElement("button");
    mountain.type = "button";
    mountain.className = "bk-mountain";
    mountain.setAttribute("aria-label", openLabel);
    mountain.addEventListener("click", () => onOpen(article));
    article.appendChild(mountain);
  }
  const sky = document.createElement("div");
  sky.className = "bk-sky";
  sky.dataset.onLandscape = "sky";
  const h2 = document.createElement("h2");
  h2.className = "bk-t";
  h2.textContent = title;
  h2.title = title;
  sky.appendChild(h2);
  const actP = document.createElement("p");
  actP.className = "bk-act";
  actP.textContent = act;
  sky.appendChild(actP);
  if (desc) {
    const descP = document.createElement("p");
    descP.className = "bk-d";
    descP.textContent = desc;
    sky.appendChild(descP);
  }
  article.appendChild(sky);
  const water = document.createElement("div");
  water.className = "bk-water";
  water.dataset.onLandscape = "water";
  article.appendChild(water);
  return { article, water };
}

function _shBuildMetaLine(...parts) {
  const meta = document.createElement("p");
  meta.className = "bk-m";
  meta.textContent = parts.filter(Boolean).join(", ");
  return meta;
}

function _shBuildMoreButton(book, onClick) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-icon";
  btn.setAttribute("aria-haspopup", "menu");
  btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-label", `Việc với sách ${book.title || ""}`);
  btn.appendChild(_shIcon("i-more", "ic ic-sm"));
  btn.addEventListener("click", () => onClick(btn));
  return btn;
}

function _shOpenBook(book, titleEl = null) {
  _shLeftBookId = book.id;
  const go = () => {
    if (typeof setCurrentBookId === "function") setCurrentBookId(book.id);
    navigateTo(`#/books/${book.id}`);
  };
  if (titleEl && window.LandscapeFull) {
    window.LandscapeFull.openBook({ book: `book-${book.id}`, title: titleEl, go });
  } else {
    go();
  }
}

/** Mốc tạo sách: cuốn mới đứng đầu dãy núi, rồi vào màn kế tiếp. Máy tắt hiệu ứng thì vào thẳng. */
function _shShowNewBook(book, go) {
  if (!window.LandscapeFull) {
    go();
    return;
  }
  const others = _lastShelfSnapshot ? _lastShelfSnapshot.books.slice(0, 3).map(_shMountainOf) : [];
  window.LandscapeFull.raiseBook({
    mountain: window.LandscapeMountain.mountainOf({ id: book.id }),
    others,
    title: book.title,
    go,
  });
}

function _shMountainOf(book) {
  const wait = _shGetWaitingDisplay(book);
  return window.LandscapeMountain.mountainOf({
    id: book.id,
    written: book.written_chapter_count,
    planned: book.planned_total_chapters,
    act: book.current_act_number,
    pending: wait.isError ? "error" : wait.isWaiting ? "waiting" : "",
  });
}

function _shBuildBookPeak(book, container, isStale) {
  const { article, water } = _shBuildPeak({
    title: String(book.title || ""),
    act: _shFormatActLabel(book),
    desc: String(book.description || "").trim() || _shMsg("sh_no_desc").title,
    openLabel: `Mở sách ${book.title || ""}`,
    onOpen: (el) => _shOpenBook(book, el.querySelector(".bk-t")),
  });
  water.appendChild(_shBuildMetaLine(_shFormatChapterCount(book), _shFormatEditedLabel(book)));

  const wait = _shGetWaitingDisplay(book);
  const note = document.createElement("div");
  note.className = wait.isError ? "bk-n err" : wait.isWaiting ? "bk-n wait" : "bk-n muted";
  const noteText = document.createElement("span");
  noteText.textContent = wait.text;
  if (wait.isError) note.appendChild(_shIcon(wait.icon, "ic ic-sm"));
  note.appendChild(noteText);
  water.appendChild(note);

  const acts = document.createElement("div");
  acts.className = "bk-a";
  const mainBtn = document.createElement("button");
  mainBtn.type = "button";
  mainBtn.className = "btn";
  mainBtn.textContent = wait.button;
  mainBtn.addEventListener("click", () => _shTriggerBookAction(book, wait, mainBtn));
  acts.appendChild(mainBtn);
  const openBtn = document.createElement("button");
  openBtn.type = "button";
  openBtn.className = "btn";
  openBtn.textContent = "Mở sách";
  openBtn.addEventListener("click", () => _shOpenBook(book, article.querySelector(".bk-t")));
  acts.appendChild(openBtn);
  acts.appendChild(_shBuildMoreButton(book, (btn) => _shOpenBookMenu(btn, book, container, isStale)));
  water.appendChild(acts);

  return { article, mountain: () => _shMountainOf(book) };
}

function _shBuildSetupPeak(book, container, isStale) {
  const partIndex = _bsPartIndex(book.current_step);
  const goOn = () => navigateTo(`#/book_setup/${book.id}`);
  const isUnnamed = book.title === _BOOK_SETUP_UNNAMED_TITLE;
  const { article, water } = _shBuildPeak({
    title: book.title,
    act: _shMsg("sh_setup_part", { n: partIndex + 1, part: _shPartLabel(book.current_step) }).title,
    desc: isUnnamed ? book.author_text_excerpt : "",
    openLabel: `Làm tiếp ${book.title}`,
    onOpen: goOn,
    cls: "is-setup",
  });
  water.appendChild(_shBuildMetaLine("Đang thiết lập", _shFormatEditedLabel(book)));
  if (book.waiting_item) water.appendChild(_shBuildSetupWaitLine(book.waiting_item));
  const acts = document.createElement("div");
  acts.className = "bk-a";
  const goBtn = document.createElement("button");
  goBtn.type = "button";
  goBtn.className = "btn";
  goBtn.textContent = "Làm tiếp";
  goBtn.addEventListener("click", goOn);
  acts.appendChild(goBtn);
  acts.appendChild(_shBuildMoreButton(book, (btn) => _shOpenSetupMenu(btn, book, container, isStale)));
  water.appendChild(acts);

  const state = book.waiting_item ? _shSetupWaitState(book.waiting_item) : "";
  return {
    article,
    mountain: () =>
      window.LandscapeMountain.mountainOf({
        id: book.id,
        setupDone: partIndex,
        pending: { waiting: "waiting", error: "error" }[state] || "",
      }),
  };
}

/** Hòn núi cuối dãy: cuốn sách chưa có, mới chỉ là nét phác, mang theo hai cách tạo sách. */
function _shBuildNextPeak(isEmpty, makeButtons) {
  const msg = _shMsg(isEmpty ? "sh_first_book" : "sh_next_book");
  const { article, water } = _shBuildPeak({ title: msg.title, act: msg.body, cls: isEmpty ? "is-next is-first" : "is-next" });
  water.appendChild(makeButtons());
  return { article, mountain: () => window.LandscapeMountain.nextBookMountain() };
}

/* chỗ đang đứng xem trong vịnh, tính bằng số hòn đảo; nhớ lại để quay về đúng chỗ */
let _shStandingAt = null;
/* cuốn vừa mở từ Tủ sách, để lùi lại khi màn sách chưa kịp hiện vẫn biết là cuốn nào */
let _shLeftBookId = null;

/**
 * Đặt các hòn đảo lên tranh. Cuốn đang xem đứng gần, chữ và nút của nó nằm trên mặt nước; các cuốn khác
 * lùi vào sương, chỉ còn tên. Các đảo nối thành vòng, nên đi tới cuốn cuối thì gặp lại cuốn đầu.
 * peaks: các hòn đảo theo thứ tự {article, mountain}; bookCount không tính hòn nét phác cuối dãy.
 */
function _shOpenRange(screenEl, rangeEl, peaks, bookCount) {
  const V = window.LandscapeView;
  const M = window.LandscapeMountain;
  const { mix, clamp01 } = V;
  const easeOut = (t) => 1 - Math.pow(1 - t, 3);
  const count = peaks.length;
  const mountains = peaks.map((p) => p.mountain());
  const spots = peaks.map(({ article }, i) => {
    const { peaks: shape, aspect } = M.layoutBookPeaks(mountains[i]);
    const [sky, water] = article.querySelectorAll(".bk-sky, .bk-water");
    const summit = M.findSummit(shape, mountains[i].chapterCount);
    const button = article.querySelector(".bk-mountain");
    return { article, sky, water, button, title: article.querySelector(".bk-t").textContent, openLabel: button?.getAttribute("aria-label"), lean: summit.topX - aspect / 2 };
  });
  /* Vừa rời một cuốn thì đứng lại đúng hòn đảo của cuốn ấy. Màn sách đã hiện xong thì tranh chỉ còn một
     hòn đảo; cảnh mở sách đang chạy hay màn sách tải lỗi thì chưa, lúc ấy hỏi cuốn vừa bấm mở. */
  let backTo = -1;
  if (V.isShown() && (_shLeftBookId !== null || window.LandscapeFull.name() !== "shelf")) {
    const shownBooks = V.state().books;
    const leftId = shownBooks.length === 1 ? shownBooks[0].id : `book-${_shLeftBookId}`;
    backTo = mountains.findIndex((m) => m.id === leftId);
    _shLeftBookId = null;
  }
  const [prevBtn, nextBtn] = rangeEl.querySelectorAll(".range-arrow");
  const nextLine = screenEl.querySelector(":scope > .next");
  let frame = null;
  let slideGoal = null;
  let here = -1;

  /* Đứng ở `at` thì hòn thứ i cách bao xa: 0 là đang xem, dương là bên phải, âm là lùi dần về bên trái.
     Bên phải chỉ có cuốn kế tiếp, bên trái là những cuốn còn lại. */
  const farLeft = Math.min(count - 1.5, 4.5);
  const distance = (i, at) => {
    const d = (((i - at) % count) + count) % count;
    return d > 1.5 && count > 1 ? d - count : d;
  };
  /* đảo sắp vòng sang đầu kia thì tan vào sương trước */
  const clearness = (d) => (count < 2 ? 1 : clamp01(d > 0 ? (1.5 - d) / 0.3 : (farLeft + d) / 0.4));
  const wrap = (at) => ((at % count) + count) % count;

  const settle = (s, at) => {
    mountains.forEach((m, i) => {
      const d = distance(i, at);
      m.slot = at + d;
      m.spread = Math.min(1, frame.aspect / 2.1) * (d > 0 ? 0.78 : 1);
      s.bookAlpha[i] = clearness(d);
    });
    s.camera.x = at * frame.gap;
  };

  const place = (s, f) => {
    frame = f;
    const height = f.height;
    const narrow = window.innerWidth <= 900;
    let at = _shStandingAt === null ? 0 : Math.min(count - 1, Math.round(_shStandingAt));
    if (backTo >= 0) {
      at = backTo;
      const { button } = spots[backTo];
      if (!document.activeElement?.closest("input, textarea, [role=dialog]")) button?.focus({ preventScroll: true });
      backTo = -1;
    }
    _shStandingAt = at;
    /* mặt nước cao vừa đủ chỗ cho chữ dài nhất và dòng Việc tiếp theo; cửa sổ thấp thì bỏ lời giới thiệu */
    const wordsHeight = () => Math.max(...spots.map((spot) => {
      const { article, sky, water } = spot;
      spot.isHere = null;
      sky.style.maxWidth = "";
      article.classList.add("is-here");
      const tall = sky.offsetHeight + water.offsetHeight;
      article.classList.remove("is-here");
      return tall;
    }));
    const nextHeight = nextLine ? nextLine.offsetHeight + 34 : 24;
    rangeEl.classList.remove("is-low");
    let need = (wordsHeight() + nextHeight + 46) / height;
    if (need > 0.56) {
      rangeEl.classList.add("is-low");
      need = (wordsHeight() + nextHeight + 38) / height;
    }
    here = -1;
    const horizon = Math.max(0.43, Math.min(0.6, need));
    const anchorX = (narrow ? 0.66 : 0.7);
    s.camera = { ...V.shelfCamera(at * f.gap, f.rail * height), horizon, anchorX, depth: count > 1 ? 1 : 0, lift: 0.05 };
    s.setBooks(mountains);
    settle(s, at);
    /* đảo đứng cạnh hàng nút đầu màn thì được cao tới gần mép trên; đứng dưới hàng nút thì phải thấp hơn */
    const head = screenEl.querySelector(".page-head .head-row").getBoundingClientRect();
    const headRight = Math.max(...[...screenEl.querySelectorAll(".page-head :is(button, h1, .seg)")].map((el) => el.getBoundingClientRect().right));
    const isBeside = headRight + 0.17 * height < anchorX * window.innerWidth;
    const roof = isBeside ? 34 : head.bottom + 20;
    const summit = Math.max(...mountains.map((_m, i) => V.layer().placeBook(i).summit));
    s.camera.mountainHeight = Math.max(0.16, Math.min(0.68, (1 - horizon + 0.05 - roof / height) / summit));
    const discRadius = f.aspect < 1.15 ? 0.05 : 0.066;
    const sky = 1 - horizon - head.bottom / height;
    Object.assign(s, {
      discX: anchorX - (narrow ? 0.235 : 0.30) / f.aspect,
      discRadius,
      discY: Math.min(0.262, sky - discRadius - 0.01, horizon - discRadius - 0.08),
      storkHeight: Math.min(0.42, sky - 0.07),
      lotus: narrow ? 0 : 1,
      lotusX: f.aspect - 0.2,
      lotusStep: f.gap,
    });
    rangeEl.style.setProperty("--shore", `${Math.round((1 - horizon) * height)}px`);
    rangeEl.style.setProperty("--here-x", `${Math.round(anchorX * window.innerWidth)}px`);
    prevBtn.hidden = nextBtn.hidden = count < 2;
  };

  /* cuốn đang xem: chữ nằm trên mặt nước. Cuốn ở xa: tên đứng trên đỉnh núi */
  const layOut = () => {
    const { innerHeight: height, innerWidth: width } = window;
    const s = V.state();
    const at = s.camera.x / frame.gap;
    const left = screenEl.querySelector(".page-head").getBoundingClientRect().left;
    const shore = (1 - s.camera.horizon) * height;
    const taken = [];
    const byNearness = spots.map((spot, i) => ({ spot, i, d: distance(i, at) })).sort((a, b) => Math.abs(a.d) - Math.abs(b.d));
    for (const { spot, i, d } of byNearness) {
      const { article, sky, water, button } = spot;
      const away = Math.abs(d);
      const isHere = away < 0.5;
      const p = V.layer().placeBook(i);
      const x = p.x * height;
      if (isHere !== spot.isHere) {
        spot.isHere = isHere;
        article.classList.toggle("is-here", isHere);
        button?.setAttribute("aria-label", isHere ? spot.openLabel : `Chọn sách ${spot.title}`);
        sky.style.maxWidth = "";
        spot.skyHeight = isHere ? sky.offsetHeight : 0;
      }
      if (isHere) here = i;
      const isGone = !isHere && (clearness(d) < 0.02 || x < -200 || x > width + 200);
      article.hidden = isGone;
      if (isGone) continue;
      article.style.transform = `translate3d(${x.toFixed(1)}px, 0, 0)`;
      const foot = (1 - p.base) * height;
      const top = (1 - p.top) * height;
      if (button) {
        button.style.width = `${Math.min(isHere ? 460 : 190, p.height * 1.05 * height)}px`;
        button.style.top = `${foot + 10}px`;
        button.style.height = `${Math.max(isHere ? 120 : 70, foot - top + 20)}px`;
      }
      if (isHere) {
        const drift = d * 90;
        sky.style.cssText = `left:${left - x + drift}px;top:${shore + 38}px`;
        water.style.cssText = `left:${left - x + drift}px;top:${shore + 38 + spot.skyHeight}px`;
        article.style.setProperty("--shown", clamp01(1 - away * 2.4));
      } else {
        const lean = spot.lean * p.height * height;
        const tight = Math.max(92, Math.min(190, 250 * p.scale + 30));
        sky.style.cssText = `left:${lean}px;top:${top - 10}px;max-width:${tight}px`;
        /* tên nào chạm mép màn hay đè lên tên gần hơn thì ẩn, đảo vẫn bấm được */
        const half = tight / 2;
        const box = { l: x + lean - half, r: x + lean + half, t: top - 10 - sky.offsetHeight, b: top - 8 };
        const fits = box.l > left - 26 && box.r < width - 8 && !taken.some((t) => t.l < box.r && t.r > box.l && t.t < box.b && t.b > box.t);
        if (fits) taken.push(box);
        article.style.setProperty("--shown", fits ? clamp01((away - 0.55) * 3) * clearness(d) : 0);
      }
    }
  };

  const moveTo = (at) => {
    const s = V.state();
    settle(s, at);
    _shStandingAt = wrap(at);
    V.requestDraw();
  };
  const nowAt = () => V.state().camera.x / frame.gap;
  const slideTo = (goal, seconds = 1.15) => {
    const from = nowAt();
    slideGoal = goal;
    if (Math.abs(goal - from) < 0.001) return;
    V.playTransition("shelf_slide", seconds, (u) => moveTo(mix(from, goal, easeOut(u))), () => {
      moveTo(wrap(goal));
      slideGoal = null;
    });
  };
  const goalNow = () => (V.isPlaying("shelf_slide") && slideGoal !== null ? slideGoal : Math.round(nowAt()));
  const step = (side) => slideTo(goalNow() + side);
  /* tới cuốn thứ i theo đường gần nhất trong vòng */
  const goTo = (i) => {
    const from = goalNow();
    slideTo(from + distance(i, from));
  };
  prevBtn.addEventListener("click", () => step(-1));
  nextBtn.addEventListener("click", () => step(1));

  const indexAt = (target) => spots.findIndex(({ article }) => article.contains(target));
  rangeEl.addEventListener("focusin", (e) => {
    const i = indexAt(e.target);
    if (i >= 0 && i !== here && e.target.matches(":focus-visible")) goTo(i);
  });
  /* chưa chọn gì trên trang thì mũi tên cũng đổi cuốn; rời màn thì thôi nghe */
  const onKey = (e) => {
    if (!rangeEl.isConnected) {
      document.removeEventListener("keydown", onKey);
      return;
    }
    if (e.defaultPrevented || (e.target !== document.body && !rangeEl.contains(e.target))) return;
    if (count < 2 || !["ArrowLeft", "ArrowRight"].includes(e.key) || e.ctrlKey || e.altKey || e.metaKey) return;
    e.preventDefault();
    const goal = goalNow() + (e.key === "ArrowRight" ? 1 : -1);
    slideTo(goal);
    if (e.target.closest(".bk")) spots[wrap(goal)].button?.focus({ preventScroll: true });
  };
  document.addEventListener("keydown", onKey);

  /* kéo ngang bằng chuột hay ngón tay; kéo rồi thả trên đảo thì không tính là bấm */
  let grab = null;
  let justDragged = false;
  let lastRipple = 0;
  let lastWheel = 0;
  const touchWater = (e, strength) => {
    const y = 1 - e.clientY / window.innerHeight;
    if (V.isMoving() && y < V.state().camera.horizon - 0.02) V.state().addRipple(e.clientX / window.innerHeight, y, strength);
  };
  rangeEl.addEventListener("pointerdown", (e) => {
    justDragged = false;
    if (e.button || e.target.closest(".btn, .range-arrow")) return;
    V.dropTransition("shelf_slide");
    grab = { from: e.clientX, at: nowAt(), moved: false };
  });
  rangeEl.addEventListener("pointermove", (e) => {
    if (!grab) {
      const now = performance.now();
      if (now - lastRipple > 550) {
        lastRipple = now;
        touchWater(e, -0.4);
      }
      return;
    }
    const by = e.clientX - grab.from;
    if (count < 2 || (!grab.moved && Math.abs(by) < 5)) return;
    if (!grab.moved) {
      grab.moved = true;
      rangeEl.setPointerCapture(e.pointerId);
    }
    moveTo(grab.at - by / (0.5 * window.innerHeight));
  });
  const letGo = (e) => {
    if (!grab) return;
    justDragged = grab.moved;
    const by = nowAt() - grab.at;
    /* kéo quá một phần năm là sang cuốn bên cạnh */
    const goal = Math.abs(by) > 0.2 ? Math.round(grab.at) + Math.sign(by) * Math.max(1, Math.round(Math.abs(by))) : Math.round(grab.at);
    grab = null;
    if (Math.abs(nowAt() - goal) > 0.001) slideTo(goal, 0.6);
    if (!justDragged && e.target === rangeEl) touchWater(e, -1);
  };
  rangeEl.addEventListener("pointerup", letGo);
  rangeEl.addEventListener("pointercancel", letGo);
  rangeEl.addEventListener("click", (e) => {
    const far = indexAt(e.target);
    const picksFar = far >= 0 && far !== here && e.target.closest(".bk-mountain, .bk-t");
    if (!justDragged && !picksFar) return;
    e.preventDefault();
    e.stopPropagation();
    if (!justDragged) goTo(far);
    justDragged = false;
  }, true);
  rangeEl.addEventListener("wheel", (e) => {
    if (e.ctrlKey) return;
    e.preventDefault();
    const by = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    const now = performance.now();
    /* bàn di chuột bắn ra rất nhiều nấc nhỏ: mỗi cái vuốt chỉ đi một cuốn */
    if (count < 2 || Math.abs(by) < 4 || now - lastWheel < 260) return;
    lastWheel = now;
    slideTo(goalNow() + Math.sign(by), 1);
  }, { passive: false });

  window.LandscapeFull.open(screenEl, { name: "shelf", place, onDraw: layOut, restAfter: 6 });
}

function _shBuildBookTable(books, withHeading, container, isStale) {
  const card = document.createElement("section");
  card.className = "card";
  if (withHeading) {
    const msg = _shMsg("sh_writing_group", { k: books.length });
    const head = document.createElement("div");
    head.className = "card-h";
    const h2 = document.createElement("h2");
    h2.className = "card-t";
    h2.textContent = msg.title;
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = msg.body;
    head.appendChild(h2);
    head.appendChild(tag);
    card.appendChild(head);
  }
  const wrap = document.createElement("div");
  wrap.className = "tbl-wrap";
  const table = document.createElement("table");
  table.className = "tbl shelf-tbl";

  const thead = document.createElement("thead");
  const hRow = document.createElement("tr");
  for (const [label, cls] of [
    ["Sách", ""],
    ["Chương có chữ", "r"],
    ["Đang ở", ""],
    ["Việc chờ", ""],
    ["Sửa lần cuối", ""],
    ["Việc", "sr"],
  ]) {
    const th = document.createElement("th");
    if (cls === "sr") {
      const sr = document.createElement("span");
      sr.className = "sr";
      sr.textContent = label;
      th.appendChild(sr);
    } else {
      if (cls) th.className = cls;
      th.textContent = label;
    }
    hRow.appendChild(th);
  }
  thead.appendChild(hRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  for (const book of books) {
    const tr = document.createElement("tr");
    const wait = _shGetWaitingDisplay(book);

    const tdTitle = document.createElement("td");
    const titleBtn = document.createElement("button");
    titleBtn.type = "button";
    titleBtn.className = "link bk-tbl-link";
    titleBtn.textContent = String(book.title || "");
    titleBtn.addEventListener("click", () => {
      if (typeof setCurrentBookId === "function") setCurrentBookId(book.id);
      navigateTo(`#/books/${book.id}`);
    });
    tdTitle.appendChild(titleBtn);
    tr.appendChild(tdTitle);

    const tdCh = document.createElement("td");
    tdCh.className = "r mono-num";
    const wCount = Number(book.written_chapter_count || 0);
    const allCount = Number(book.planned_total_chapters || 0);
    tdCh.textContent = wCount === 0 && allCount === 0 ? "—" : `${wCount} / ${allCount}`;
    tr.appendChild(tdCh);

    const tdAct = document.createElement("td");
    tdAct.textContent = _shFormatActLabel(book);
    tr.appendChild(tdAct);

    const tdWait = document.createElement("td");
    if (wait.listEmpty) {
      const m = document.createElement("span");
      m.className = "muted";
      m.textContent = "Không có";
      tdWait.appendChild(m);
    } else {
      const sp = document.createElement("span");
      sp.className = wait.isError ? "st-miss" : "st-wait";
      sp.textContent = wait.text;
      tdWait.appendChild(sp);
    }
    tr.appendChild(tdWait);

    const tdWhen = document.createElement("td");
    tdWhen.textContent = _shFormatRelativeWhen(book.last_edited_at || book.created_at);
    tr.appendChild(tdWhen);

    const tdActCell = document.createElement("td");
    tdActCell.className = "tbl-act-cell";
    const actWrap = document.createElement("div");
    actWrap.className = "bk-tbl-acts";

    const actBtn = document.createElement("button");
    actBtn.type = "button";
    actBtn.className = "btn btn-sm";
    actBtn.textContent = wait.button;
    actBtn.addEventListener("click", () => _shTriggerBookAction(book, wait, actBtn));
    actWrap.appendChild(actBtn);

    const moreBtn = document.createElement("button");
    moreBtn.type = "button";
    moreBtn.className = "btn btn-sm btn-quiet btn-icon";
    moreBtn.setAttribute("aria-haspopup", "menu");
    moreBtn.setAttribute("aria-expanded", "false");
    moreBtn.setAttribute("aria-label", `Việc với sách ${book.title || ""}`);
    moreBtn.appendChild(_shIcon("i-more", "ic ic-sm"));
    moreBtn.addEventListener("click", () => _shOpenBookMenu(moreBtn, book, container, isStale));
    actWrap.appendChild(moreBtn);

    tdActCell.appendChild(actWrap);
    tr.appendChild(tdActCell);
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  wrap.appendChild(table);
  card.appendChild(wrap);
  return card;
}

/** Câu việc chờ đứng sau dấu hai chấm thì viết thường chữ đầu, trừ chữ "AI". */
function _shLowerWait(text) {
  return text.startsWith("AI ") ? text : _shLowerFirstChar(text);
}

function _shEvaluateNextBar(books, trashedBooks, setupBooks, { isTrash, loadError, snapshotTime }) {
  if (loadError) {
    return {
      state: new Set(["load_error"]),
      params: { time: snapshotTime || "" },
      targetBook: null,
      targetWait: null,
    };
  }
  if (isTrash) {
    return {
      state: new Set([trashedBooks.length > 0 ? "trash_view" : "trash_empty"]),
      params: { k: trashedBooks.length },
      targetBook: null,
      targetWait: null,
    };
  }
  // Cuốn đang thiết lập sửa sau mọi cuốn đang viết thì nhắc cuốn ấy trước.
  const setupBook = setupBooks[0];
  if (
    setupBook &&
    books.every((b) => new Date(b.last_edited_at) <= new Date(setupBook.last_edited_at))
  ) {
    const wait = setupBook.waiting_item;
    const ruleId = !wait
      ? "setup_recent"
      : { running: "setup_running", error: "setup_error" }[_shSetupWaitState(wait)] || "setup_waiting";
    return {
      state: new Set([ruleId]),
      params: {
        title: setupBook.title,
        part: _shPartLabel(setupBook.current_step),
        wait: wait ? _shLowerWait(_shSetupWaitText(wait)) : "",
      },
      targetBook: setupBook,
      targetWait: null,
    };
  }
  if (books.length === 0) {
    return {
      state: new Set(["no_books"]),
      params: {},
      targetBook: null,
      targetWait: null,
    };
  }

  const waitingKinds = new Set(["outline_waiting", "run_error", "proposals_waiting"]);
  const waitingBook = books.find((b) => b && b.waiting_item && waitingKinds.has(b.waiting_item.kind));
  if (waitingBook) {
    const wDisp = _shGetWaitingDisplay(waitingBook);
    return {
      state: new Set(["book_waiting"]),
      params: {
        title: String(waitingBook.title || ""),
        wait: _shLowerFirstChar(wDisp.text),
        action: wDisp.button,
      },
      targetBook: waitingBook,
      targetWait: wDisp,
    };
  }

  const topBook = books[0];
  if (topBook && topBook.waiting_item && topBook.waiting_item.kind === "run_running") {
    const wDisp = _shGetWaitingDisplay(topBook);
    return {
      state: new Set(["book_running"]),
      params: {
        title: String(topBook.title || ""),
        n: topBook.waiting_item.chapter_number,
      },
      targetBook: topBook,
      targetWait: wDisp,
    };
  }

  const topWait = _shGetWaitingDisplay(topBook);
  return {
    state: new Set(["recent_book"]),
    params: {
      title: String(topBook.title || ""),
      next: Number(topBook.next_chapter_number || 1),
    },
    targetBook: topBook,
    targetWait: topWait,
  };
}

async function renderShelfScreen(container, options = {}) {
  const curHash =
    typeof window !== "undefined" && window.location ? window.location.hash : "";
  const isTrash =
    options && typeof options.trash === "boolean"
      ? options.trash
      : curHash === "#/shelf/trash";

  _shelfLoadGen += 1;
  const gen = _shelfLoadGen;
  const routeToken =
    typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;
  const isStale = () =>
    gen !== _shelfLoadGen ||
    !container.isConnected ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken);

  if (!isTrash && _shGetViewMode() === "covers") window.LandscapeFull?.prepare();
  if (typeof updateTopbar === "function") {
    updateTopbar({
      visible: true,
      title: isTrash ? "Thùng rác" : "Tủ sách",
      backHash: null,
    });
  }

  const hasCache = Boolean(
    _lastShelfSnapshot &&
      Array.isArray(_lastShelfSnapshot.books) &&
      Array.isArray(_lastShelfSnapshot.trashedBooks)
  );

  if (!hasCache) {
    container.replaceChildren(
      typeof _uiCreateSkeletonBlock === "function"
        ? _uiCreateSkeletonBlock("shelf")
        : document.createTextNode("")
    );
  }

  let data = null;
  let loadError = null;
  // Không đọc được phần kết nối AI thì coi như đã nối, để không chặn đường tạo sách.
  const providersPromise = callApi("/api/providers", { silentError: true }).catch(() => null);
  const read = _shStartRead();
  try {
    data = await callApi("/api/shelf", { silentError: true });
  } catch (err) {
    loadError = err;
  }
  if (data) _shTakeSetupBooks(data.setup_books || [], read);
  const providerData = await providersPromise;

  if (isStale()) return;

  const aiReady = !providerData || _stExtractProviderInfo(providerData).hasAnyKey;
  const createWithAi = (trigger) => {
    if (aiReady) {
      navigateTo("#/book_setup");
      return;
    }
    _shOpenAiConnect(providerData, trigger, () => {
      if (!isStale()) renderShelfScreen(container, { trash: isTrash });
    });
  };

  let books = [];
  let setupBooks = [];
  let trashedBooks = [];
  if (loadError) {
    if (!hasCache) {
      container.replaceChildren(_uiRenderPageHead({ crumbs: ["Tủ sách"], title: "Tủ sách", infoKey: "sh_page" }));
      window.LandscapeFull?.cancel();
      const errMsg = _shMsg("er_load_failed", { what: "tủ sách" });
      if (typeof _uiRenderMessage === "function") {
        container.appendChild(
          _uiRenderMessage({
            kind: "err",
            title: errMsg.title,
            body: errMsg.body || loadError.detail || "",
            buttonLabel: "Tải lại",
            onButton: () => renderShelfScreen(container, { trash: isTrash }),
            technicalDetail: loadError.technical || loadError.detail || "",
          })
        );
      }
      return;
    }
    books = _lastShelfSnapshot.books;
    setupBooks = _lastShelfSnapshot.setupBooks;
    trashedBooks = _lastShelfSnapshot.trashedBooks;
  } else {
    books = Array.isArray(data && data.books) ? data.books : [];
    setupBooks = Array.isArray(data && data.setup_books) ? data.setup_books : [];
    trashedBooks = Array.isArray(data && data.trashed_books) ? data.trashed_books : [];
    _lastShelfSnapshot = {
      books,
      setupBooks,
      trashedBooks,
      loadedAt: new Date(),
    };
  }

  const shelfCount = books.length + setupBooks.length;

  // Tự hiện trang Bắt đầu khi tủ sách và thùng rác đều trống (chỉ khi tải thành công)
  if (!isTrash && !loadError && shelfCount === 0 && trashedBooks.length === 0 && !_shIsStartSkipped()) {
    if (typeof _replaceRouteHash === "function") {
      await _replaceRouteHash("#/start", { railMode: "global" });
    } else {
      navigateTo("#/start");
    }
    return;
  }

  // Bức tranh là cách bày thường; tủ trống thì luôn là bức tranh, vì danh sách chưa có gì để liệt kê.
  const isRange = !isTrash && (shelfCount === 0 || _shGetViewMode() === "covers");

  container.replaceChildren();
  const screenWrap = document.createElement("div");
  screenWrap.className = isRange ? "shelf-screen is-range" : "shelf-screen";

  const makeCreateBtn = (label, onClick) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn";
    btn.appendChild(_shIcon("i-plus", "ic ic-sm"));
    btn.appendChild(document.createTextNode(label));
    btn.addEventListener("click", () => onClick(btn));
    return btn;
  };
  const makeCreateBtns = () => [
    makeCreateBtn(_shMsg("sh_way_manual").title, () => navigateTo("#/books/new")),
    makeCreateBtn(_shMsg("sh_way_ai").title, createWithAi),
  ];

  const headActions = [];
  if (!isTrash) {
    const trashBtn = document.createElement("button");
    trashBtn.type = "button";
    trashBtn.className = "btn btn-quiet";
    trashBtn.appendChild(_shIcon("i-trash", "ic ic-sm"));
    trashBtn.appendChild(document.createTextNode(`Thùng rác (${trashedBooks.length})`));
    trashBtn.addEventListener("click", () => navigateTo("#/shelf/trash"));
    if (shelfCount > 0) {
      headActions.push(
        _uiRenderSegmented({
          label: "Cách bày sách",
          options: [
            { value: "covers", label: "Bức tranh" },
            { value: "list", label: "Danh sách" },
          ],
          value: isRange ? "covers" : "list",
          onChange: (nextMode) => {
            _shSetViewMode(nextMode);
            renderShelfScreen(container, { trash: false });
          },
        })
      );
    }
    headActions.push(trashBtn);
  }
  // Tủ sách trống thì hai cách tạo đã nằm dưới hòn núi nét phác.
  if (shelfCount > 0 || isTrash) headActions.push(...makeCreateBtns());

  const pageHead = _uiRenderPageHead({
    crumbs: ["Tủ sách"],
    title: "Tủ sách",
    stageTag: shelfCount > 0 && !isTrash ? _shMsg("sh_count", { k: shelfCount }).title : "",
    infoKey: "sh_page",
    actions: headActions,
  });
  screenWrap.appendChild(pageHead);

  const snapshotTime = _lastShelfSnapshot
    ? formatTimeVi(_lastShelfSnapshot.loadedAt)
    : "";
  const nextEval = _shEvaluateNextBar(books, trashedBooks, setupBooks, {
    isTrash,
    loadError,
    snapshotTime,
  });

  const nextBar = _uiRenderNextBar({
    screenKey: "shelf",
    state: nextEval.state,
    params: nextEval.params,
    onAction: (chosen, btn) => {
      const id = chosen && chosen.id;
      if (id === "load_error") {
        renderShelfScreen(container, { trash: isTrash });
      } else if (id.startsWith("setup_")) {
        navigateTo(`#/book_setup/${nextEval.targetBook.id}`);
      } else if (
        (id === "book_waiting" || id === "book_running" || id === "recent_book") &&
        nextEval.targetBook &&
        nextEval.targetWait
      ) {
        _shTriggerBookAction(nextEval.targetBook, nextEval.targetWait, btn);
      }
    },
  });

  const pad = document.createElement("div");
  pad.className = "pad";

  if (loadError && hasCache) {
    const loadErrMsg = _shMsg("sh_load_error", { time: snapshotTime });
    if (typeof _uiRenderMessage === "function") {
      const msgEl = _uiRenderMessage({
        kind: "err",
        title: loadErrMsg.title,
        body: loadErrMsg.body,
        buttonLabel: loadErrMsg.button || "Tải lại",
        onButton: () => renderShelfScreen(container, { trash: isTrash }),
        technicalDetail:
          loadError.technical || loadError.rawDetail || loadError.detail || "",
      });
      msgEl.classList.add("sh-err-gap");
      pad.appendChild(msgEl);
    }
  }

  if (isTrash) {
    const card = document.createElement("section");
    card.className = "card";

    const cardH = document.createElement("div");
    cardH.className = "card-h";
    const h2 = document.createElement("h2");
    h2.className = "card-t";
    h2.textContent = "Thùng rác";
    cardH.appendChild(h2);
    if (typeof _uiCreateInfoButton === "function") {
      cardH.appendChild(_uiCreateInfoButton("sh_trash", "Thùng rác"));
    }
    const sp = document.createElement("span");
    sp.className = "spacer";
    cardH.appendChild(sp);

    if (trashedBooks.length > 0) {
      const emptyBtn = document.createElement("button");
      emptyBtn.type = "button";
      emptyBtn.className = "btn btn-sm btn-danger";
      emptyBtn.appendChild(_shIcon("i-trash", "ic ic-sm"));
      emptyBtn.appendChild(document.createTextNode("Dọn thùng rác…"));
      emptyBtn.addEventListener("click", () =>
        _shOpenPurgeAllDialog(trashedBooks, container, isStale, emptyBtn)
      );
      cardH.appendChild(emptyBtn);
    }
    card.appendChild(cardH);

    const cardB = document.createElement("div");
    cardB.className = "card-b";
    if (trashedBooks.length === 0) {
      cardB.appendChild(_uiRenderEmpty(_shMsg("sh_trash_empty")));
    } else {
      for (const b of trashedBooks) {
        const row = document.createElement("div");
        row.className = "trow";

        const left = document.createElement("div");
        const bEl = document.createElement("b");
        bEl.textContent = String(b.title || "");
        left.appendChild(bEl);
        const sm = document.createElement("small");
        const dStr = _shFormatTrashDate(b.updated_at);
        const wCount = Number(b.written_chapter_count || 0);
        if (b.title === _BOOK_SETUP_UNNAMED_TITLE && b.author_text_excerpt) {
          const excerpt = document.createElement("small");
          excerpt.textContent = b.author_text_excerpt;
          left.appendChild(excerpt);
        }
        sm.textContent = b.current_step
          ? _shMsg("sh_trash_row_setup", { part: _shPartLabel(b.current_step), d: dStr }).title
          : wCount > 0
            ? _shMsg("sh_trash_row", { w: wCount, d: dStr }).title
            : _shMsg("sh_trash_row_none", { d: dStr }).title;
        left.appendChild(sm);

        const right = document.createElement("div");
        right.className = "trow-acts";

        const backBtn = document.createElement("button");
        backBtn.type = "button";
        backBtn.className = "btn btn-sm";
        backBtn.appendChild(_shIcon("i-undo", "ic ic-sm"));
        backBtn.appendChild(document.createTextNode("Lấy lại"));
        let restoreBusy = false;
        backBtn.addEventListener("click", async () => {
          if (restoreBusy) return;
          restoreBusy = true;
          backBtn.disabled = true;
          try {
            await callApi(`/api/books/${b.id}/undelete`, { method: "POST" });
            showToast(_shMsg("sh_restored", { title: b.title || "" }).title);
            if (!isStale()) renderShelfScreen(container, { trash: true });
          } catch (_err) {
            restoreBusy = false;
            backBtn.disabled = false;
          }
        });

        const purgeBtn = document.createElement("button");
        purgeBtn.type = "button";
        purgeBtn.className = "btn btn-sm btn-danger";
        purgeBtn.textContent = "Xóa hẳn…";
        purgeBtn.addEventListener("click", () =>
          _shOpenPurgeSingleDialog(b, container, isStale, purgeBtn)
        );

        right.appendChild(backBtn);
        right.appendChild(purgeBtn);
        row.appendChild(left);
        row.appendChild(right);
        cardB.appendChild(row);
      }
    }
    card.appendChild(cardB);
    pad.appendChild(card);

    const backNote = document.createElement("p");
    backNote.className = "note-s";
    const backLink = document.createElement("button");
    backLink.type = "button";
    backLink.className = "link";
    backLink.appendChild(_shIcon("i-left", "ic ic-sm"));
    backLink.appendChild(document.createTextNode(" Về tủ sách"));
    backLink.addEventListener("click", () => navigateTo("#/shelf"));
    backNote.appendChild(backLink);
    pad.appendChild(backNote);
  } else if (!isRange) {
    if (setupBooks.length > 0) {
      pad.appendChild(_shBuildSetupGroup(setupBooks, container, isStale));
    }
    if (books.length > 0) {
      pad.appendChild(_shBuildBookTable(books, setupBooks.length > 0, container, isStale));
    }
  }

  if (isRange) {
    const range = document.createElement("div");
    range.className = "range";
    const peaks = [
      ...setupBooks.map((b) => _shBuildSetupPeak(b, container, isStale)),
      ...books.map((b) => _shBuildBookPeak(b, container, isStale)),
      _shBuildNextPeak(shelfCount === 0, () => {
        if (shelfCount === 0) {
          // Tủ trống: dòng Việc tiếp theo mời chọn "hai cách dưới đây" nên đứng ngay trên hai cách ấy.
          const start = document.createElement("div");
          start.append(nextBar, _shBuildWays(aiReady, createWithAi));
          return start;
        }
        const acts = document.createElement("div");
        acts.className = "bk-a";
        for (const btn of makeCreateBtns()) acts.appendChild(btn);
        return acts;
      }),
    ];
    for (const { article } of peaks) range.appendChild(article);
    for (const [side, icon, label] of [
      ["prev", "i-left", "Xem các cuốn phía trước"],
      ["next", "i-chev", "Xem các cuốn tiếp theo"],
    ]) {
      const arrow = document.createElement("button");
      arrow.type = "button";
      arrow.className = `range-arrow is-${side}`;
      arrow.dataset.onLandscape = "sky";
      arrow.setAttribute("aria-label", label);
      arrow.appendChild(_shIcon(icon, "ic"));
      range.appendChild(arrow);
    }
    pageHead.dataset.onLandscape = "sky";
    nextBar.dataset.onLandscape = "water";
    if (pad.children.length > 0) screenWrap.appendChild(pad);
    screenWrap.appendChild(range);
    if (shelfCount > 0) screenWrap.appendChild(nextBar);
    container.appendChild(screenWrap);
    if (window.LandscapeFull) _shOpenRange(screenWrap, range, peaks, shelfCount);
  } else {
    screenWrap.appendChild(nextBar);
    screenWrap.appendChild(pad);
    container.appendChild(screenWrap);
  }

  if (
    !isTrash &&
    setupBooks.some((b) => b.waiting_item && _shSetupWaitState(b.waiting_item) === "running")
  ) {
    _shWatchSetupRuns(setupBooks, container, isStale);
  }
  if (
    typeof _watchWritingRuns === "function" &&
    !isTrash &&
    books.some((b) => b.waiting_item && b.waiting_item.kind === "run_running")
  ) {
    _watchWritingRuns(isStale, () => renderShelfScreen(container, { trash: false }));
  }

  if (!isTrash && !loadError) {
    try {
      const unfinishedRuns = await callApi("/api/writing_runs", { silentError: true });
      if (isStale()) return;
      const interrupted = Array.isArray(unfinishedRuns)
        ? unfinishedRuns.filter(
            (r) => r && r.interrupted_at_startup === true && r.status === "error"
          )
        : [];
      if (interrupted.length === 0) return;
      const openDialog = () =>
        _openInterruptedRunsDialog(interrupted, books, () => {
          renderShelfScreen(container, { trash: false });
        });
      const againBtn = document.createElement("button");
      againBtn.type = "button";
      againBtn.className = "btn btn-quiet";
      againBtn.textContent = `${_shMsg("sh_interrupted").title} (${interrupted.length})`;
      againBtn.addEventListener("click", openDialog);
      pageHead.querySelector(".head-row").appendChild(againBtn);
      if (!_isInterruptedDismissed()) openDialog();
    } catch (_err) {
      // Bỏ qua nếu kiểm tra việc bị gián đoạn gặp lỗi phụ
    }
  }
}
