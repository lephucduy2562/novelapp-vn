/* ==========================================================================
   tools.js — Màn hình Công cụ (#/tools): Sao lưu và khôi phục, Lần gọi AI của mọi sách, Giới thiệu
   ========================================================================== */

let _toolsLoadGen = 0;

const _BACKUPS_SHOWN = 5;

// Hai việc này chạy tiếp cả khi rời màn, nên cờ khóa thuộc về app chứ không thuộc về một lần vẽ màn.
let _toolsBackingUp = false;
let _toolsRestoring = false;
let _toolsBackupCount = 0;
// Màn đang mở tự đặt hàm này; `saved` là bản vừa tạo, hoặc null.
let _toolsRefresh = (_saved) => {};

function _ccMsg(key, params) {
  if (typeof _uiGetMessage === "function") {
    return _uiGetMessage(key, params) || { title: "", body: "", button: "" };
  }
  return { title: key, body: "", button: "" };
}

function _ccIcon(id, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") {
    return _uiCreateIcon(id, cls);
  }
  const sp = document.createElement("span");
  sp.className = cls;
  return sp;
}

function _ccFormatSize(bytes) {
  const b = Number(bytes || 0);
  if (b >= 1024 * 1024) {
    return `${(b / (1024 * 1024)).toFixed(1).replace(".", ",")} MB`;
  }
  const kb = Math.max(1, Math.round(b / 1024));
  return `${kb} KB`;
}

function _ccFormatTokensVi(val) {
  const n = Math.max(0, Math.round(Number(val || 0)));
  if (n >= 999500) {
    const m = (n / 1000000).toFixed(1).replace(/\.0$/, "").replace(".", ",");
    return `${m} triệu`;
  }
  if (n >= 1000) {
    const k = Math.round(n / 1000);
    return `${k} nghìn`;
  }
  return String(n);
}

function _ccFormatLatestBackupWhen(isoStr) {
  if (!isoStr) return "";
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return String(isoStr);
  const now = new Date();
  const pad2 = (x) => String(x).padStart(2, "0");
  const hm = `${pad2(dt.getHours())}:${pad2(dt.getMinutes())}`;
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startOfDay = new Date(dt.getFullYear(), dt.getMonth(), dt.getDate()).getTime();
  const diffDays = Math.round((startOfToday - startOfDay) / 86400000);
  if (diffDays === 0) return `hôm nay lúc ${hm}`;
  if (diffDays === 1) return `hôm qua lúc ${hm}`;
  return `ngày ${pad2(dt.getDate())}/${pad2(dt.getMonth() + 1)}/${dt.getFullYear()} lúc ${hm}`;
}

/** Tên tệp sao lưu mang giờ tạo theo giờ máy, ví dụ novelapp_20270101_093005.zip. */
function _ccBackupTime(backupName) {
  const part = String(backupName || "").match(/_(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)(\d\d)/);
  return part ? formatDateTimeVi(`${part[1]}-${part[2]}-${part[3]}T${part[4]}:${part[5]}:${part[6]}`) : String(backupName || "");
}

function _ccDaysSince(isoStr) {
  if (!isoStr) return 0;
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return 0;
  return Math.max(0, Math.floor((Date.now() - dt.getTime()) / 86400000));
}

async function renderToolsScreen(container, { isReload = false } = {}) {
  const myGen = ++_toolsLoadGen;
  const routeToken = typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;
  const isStale = () =>
    myGen !== _toolsLoadGen ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken);

  updateTopbar({
    visible: true,
    title: "Công cụ",
    backHash: null,
  });

  container.replaceChildren();
  if (typeof _uiRenderSkeleton === "function") {
    container.appendChild(_uiRenderSkeleton(4));
  }

  let backupsList = [];
  let aboutData = null;
  const countBefore = _toolsBackupCount;
  try {
    const [bRes, aRes] = await Promise.all([
      callApi("/api/backups", { silentError: true }),
      callApi("/api/about", { silentError: true }),
    ]);
    if (isStale()) return;
    backupsList = Array.isArray(bRes) ? bRes : [];
    aboutData = aRes || null;
  } catch (e) {
    if (isStale()) return;
    const errPad = _cdEl("div", "pad app-pad");
    errPad.appendChild(
      _uiRenderMessage({
        kind: "err",
        title: "Chưa tải được phần Công cụ.",
        body: typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(e, "er_unknown") : "",
        buttonLabel: "Tải lại",
        onButton: () => renderToolsScreen(container, { isReload: true }),
      })
    );
    container.replaceChildren(errPad);
    if (isReload) _uiRestoreFocus(errPad.querySelector("button"));
    return;
  }

  let showAllBackups = false;
  let includeConfig = false;
  let usageLoading = true;
  let usageError = null;
  let usageBooks = [];

  const screen = document.createElement("div");
  screen.className = "ca-screen";
  const headSlot = document.createElement("div");
  const nextSlot = document.createElement("div");
  const pad = document.createElement("div");
  pad.className = "pad app-pad";

  // ==================== SAO LƯU VÀ KHÔI PHỤC ====================
  const keyLabel = "Kèm khóa API trong bản sao lưu";
  const keySwitch = _uiRenderSwitch({
    checked: includeConfig,
    onChange: (next) => {
      includeConfig = Boolean(next);
    },
  });
  keySwitch.id = "cc-withkey-switch";
  keySwitch.setAttribute("aria-label", keyLabel);
  const bkListEl = document.createElement("div");
  pad.appendChild(
    _cdSection(
      "Sao lưu và khôi phục",
      "cc_backup",
      _cdRow(_cdFieldName(keyLabel, "cc_withkey", keySwitch.id), keySwitch),
      bkListEl,
      _cdEl("p", "note-s", _ccMsg("cc_backup_where").title)
    )
  );

  // ==================== LẦN GỌI AI CỦA MỌI SÁCH ====================
  const callsBody = document.createElement("div");
  pad.appendChild(_cdSection("Lần gọi AI của mọi sách", "cc_calls", callsBody));

  // ==================== GIỚI THIỆU ====================
  const dl = document.createElement("dl");
  dl.className = "kv";
  const verStr = aboutData && aboutData.app_version ? aboutData.app_version : "";
  const addKv = (k, vNode) => {
    const dt = document.createElement("dt");
    dt.textContent = k;
    const dd = document.createElement("dd");
    dd.appendChild(vNode);
    dl.appendChild(dt);
    dl.appendChild(dd);
  };
  addKv("Phiên bản", document.createTextNode(`NovelApp-VN ${verStr}`.trim()));
  addKv("Giấy phép", document.createTextNode(_ccMsg("cc_license").title));

  const noticeBtn = document.createElement("button");
  noticeBtn.type = "button";
  noticeBtn.className = "link";
  noticeBtn.textContent = "Xem các phần mã và phông chữ app dùng";
  noticeBtn.addEventListener("click", () => {
    const drawerBody = document.createElement("div");
    const pre = document.createElement("pre");
    pre.className = "cc-note-drawer-prose";
    pre.textContent = (aboutData && aboutData.notice_text) || "";
    drawerBody.appendChild(pre);
    _uiOpenDrawer({
      subtitle: "Ghi công",
      title: "Các phần mã và phông chữ app dùng",
      bodyNode: drawerBody,
      trigger: noticeBtn,
    });
  });
  addKv("Ghi công", noticeBtn);

  pad.appendChild(_cdSection("Giới thiệu", "", dl));

  screen.appendChild(headSlot);
  screen.appendChild(nextSlot);
  screen.appendChild(pad);
  container.replaceChildren(screen);

  const renderHeadAndNext = () => {
    const hadFocus = nextSlot.contains(document.activeElement);
    headSlot.replaceChildren();
    headSlot.appendChild(_uiRenderPageHead({ crumbs: ["Công cụ"], title: "Công cụ" }));

    const latest = backupsList.length > 0 ? backupsList[0] : null;
    const daysOld = latest ? _ccDaysSince(latest.created_at) : 0;
    const ruleState = {
      backing_up: _toolsBackingUp,
      no_backup: !_toolsBackingUp && !latest,
      backup_old: !_toolsBackingUp && Boolean(latest) && daysOld > 7,
      nothing: true,
    };
    const params = {
      d: daysOld,
      when: latest ? _ccFormatLatestBackupWhen(latest.created_at) : "",
    };

    nextSlot.replaceChildren();
    const nextBar = _uiRenderNextBar({
      screenKey: "tools",
      state: ruleState,
      params,
      onAction: () => {
        doCreateBackup();
      },
    });
    if (_toolsBackingUp) {
      const waitMsg = _ccMsg("cc_backing_up");
      const lockedBtn = document.createElement("button");
      lockedBtn.type = "button";
      lockedBtn.className = "btn";
      lockedBtn.appendChild(_ccIcon("i-refresh", "ic ic-sm"));
      lockedBtn.appendChild(document.createTextNode(waitMsg.title || "Đang sao lưu…"));
      const why = document.createElement("span");
      why.className = "small";
      _uiBindLockedButton(lockedBtn, why, waitMsg.body || "Xong sau vài giây; bấm thêm không tạo bản thứ hai.");
      nextBar.appendChild(lockedBtn);
      nextBar.appendChild(why);
    }
    nextSlot.appendChild(nextBar);
    if (hadFocus) nextSlot.querySelector("button").focus({ preventScroll: true });
  };

  const openRestoreDialog = (item, trigger) => {
    const dateLabel = item.created_at ? formatDateTimeVi(item.created_at) : item.backup_name || "";
    const askMsg = _ccMsg("cc_restore_ask", { d: dateLabel });
    const replaceMsg = _ccMsg("cc_restore_replace", { d: dateLabel });
    const safetyMsg = _ccMsg("cc_restore_safety");
    const pwMsg = _ccMsg("cc_restore_password");
    const cfgMsg = _ccMsg("cc_restore_config");

    const body = document.createElement("div");
    const ul = document.createElement("ul");
    ul.className = "dlg-list cc-restore";

    const addItem = (iconId, mainText, subText) => {
      const li = document.createElement("li");
      li.appendChild(_ccIcon(iconId, "ic ic-sm"));
      const span = document.createElement("span");
      span.appendChild(document.createTextNode(mainText));
      if (subText) {
        const sm = document.createElement("small");
        sm.textContent = subText;
        span.appendChild(sm);
      }
      li.appendChild(span);
      ul.appendChild(li);
    };
    addItem("i-warn", replaceMsg.title, replaceMsg.body);
    addItem("i-history", safetyMsg.title, safetyMsg.body);
    addItem("i-lock", pwMsg.title, pwMsg.body);
    addItem("i-pulse", cfgMsg.title, cfgMsg.body);
    body.appendChild(ul);

    const errSlot = document.createElement("div");
    body.appendChild(errSlot);

    const opened = _uiOpenDialog({
      title: askMsg.title,
      bodyNode: body,
      trigger,
      // Đang khôi phục thì hộp ở lại cho tới khi có kết quả.
      onRequestClose: () => {
        if (!_toolsRestoring) _uiCloseDialog(true, true);
      },
      actions: [
        {
          label: "Thôi",
          autofocus: true,
          onClick: () => _uiCloseDialog(true),
        },
        {
          label: askMsg.button || "Khôi phục bản này",
          danger: true,
          onClick: async (btn) => {
            if (_toolsRestoring) return;
            _toolsRestoring = true;
            const [stopBtn] = opened.footerButtons;
            btn.disabled = true;
            stopBtn.disabled = true;
            errSlot.replaceChildren();
            let res = null;
            let err = null;
            try {
              res = await callApi(
                `/api/backups/${encodeURIComponent(item.backup_name)}/restore`,
                { method: "POST", silentError: true }
              );
            } catch (e) {
              err = e;
            }
            _toolsRestoring = false;
            btn.disabled = false;
            stopBtn.disabled = false;
            if (!err) {
              // Dữ liệu đã thay: màn nào đang mở cũng phải tải lại, kể cả khi đã rời Công cụ.
              const doneMsg = _ccMsg("cc_restored", { d: dateLabel, time: _ccBackupTime(res && res.safety_backup_name) });
              _uiCloseDialog(false);
              await _uiAlert({ title: doneMsg.title, body: doneMsg.body, okLabel: "Tải lại ứng dụng" });
              window.location.hash = "#/shelf";
              window.location.reload();
              return;
            }
            if (isStale()) {
              if (!err.isSessionExpired) showToast(_uiGetUserErrorText(err, "er_unknown"), true);
              _toolsRefresh(null);
              return;
            }
            errSlot.className = "cd-err-gap";
            const ec = (err.data && err.data.code) || "";
            // Chỉ nói "tệp hỏng" khi máy chủ báo tệp hỏng (400); lỗi 500 hay mất mạng thì chưa biết.
            let knownMsg = null;
            if (ec === "cc_restore_bad" || err.status === 400) knownMsg = _ccMsg("cc_restore_bad");
            else if (ec === "cc_restore_missing" || err.status === 404) knownMsg = _ccMsg("cc_restore_missing");
            else knownMsg = { title: _uiGetUserErrorText(err, "er_unknown"), body: "", button: "" };
            errSlot.appendChild(
              _uiRenderMessage({
                kind: "err",
                title: knownMsg.title,
                body: knownMsg.body,
                technicalDetail: _cdBuildTechDetail(err, null),
                buttonLabel: knownMsg.button || null,
                onButton: () => {
                  _uiCloseDialog(false);
                  renderToolsScreen(container, { isReload: true });
                },
              })
            );
            _uiRestoreFocus(stopBtn);
          },
        },
      ],
    });
  };

  const renderBackupsList = () => {
    bkListEl.replaceChildren();
    if (!backupsList || backupsList.length === 0) {
      const em = document.createElement("p");
      em.className = "small muted";
      em.textContent = _ccMsg("cc_backup_none").title;
      bkListEl.appendChild(em);
      return;
    }

    const shown = showAllBackups ? backupsList : backupsList.slice(0, _BACKUPS_SHOWN);
    for (const item of shown) {
      const dateLabel = item.created_at ? formatDateTimeVi(item.created_at) : item.backup_name || "";
      const left = document.createElement("div");
      left.append(
        _cdEl("b", "", dateLabel),
        _cdEl(
          "small",
          "",
          _ccMsg(item.include_config ? "cc_backup_row_key" : "cc_backup_row_nokey", {
            size: _ccFormatSize(item.size_bytes),
          }).title
        )
      );
      const restoreBtn = _cdBtn("link", "Khôi phục…");
      restoreBtn.id = `cc-restore-${item.backup_name}`;
      restoreBtn.setAttribute("aria-label", `Khôi phục… bản ngày ${dateLabel}`);
      restoreBtn.disabled = _toolsRestoring;
      restoreBtn.addEventListener("click", () => openRestoreDialog(item, restoreBtn));
      const row = _cdEl("div", "trow");
      row.append(left, restoreBtn);
      bkListEl.appendChild(row);
    }

    const olderCount = backupsList.length - shown.length;
    if (olderCount > 0) {
      const moreBtn = _cdBtn("link cc-older", _ccMsg("cc_backup_older", { k: olderCount }).title);
      moreBtn.id = "cc-older";
      moreBtn.addEventListener("click", () => {
        showAllBackups = true;
        renderBackupsList();
        bkListEl.children[_BACKUPS_SHOWN].querySelector("button").focus();
      });
      bkListEl.appendChild(moreBtn);
    }
  };

  const redrawBackups = () => {
    renderHeadAndNext();
    _uiKeepFocus(bkListEl, renderBackupsList);
  };

  _toolsRefresh = async (saved) => {
    if (isStale()) return;
    // Bản vừa tạo hiện ngay, kể cả khi lần tải lại này hỏng.
    if (saved && saved.backup_name && !backupsList.some((b) => b.backup_name === saved.backup_name)) {
      backupsList = [saved, ...backupsList];
    }
    redrawBackups();
    try {
      const latest = await callApi("/api/backups", { silentError: true });
      if (isStale()) return;
      backupsList = Array.isArray(latest) ? latest : [];
      redrawBackups();
    } catch (_e) {
      // Việc đã xong, danh sách đang hiện vẫn dùng được
    }
  };

  const doCreateBackup = async () => {
    if (_toolsBackingUp) return;
    _toolsBackingUp = true;
    renderHeadAndNext();
    let saved = null;
    let err = null;
    try {
      saved = await callApi("/api/backups", {
        method: "POST",
        body: { include_config: includeConfig },
        silentError: true,
      });
    } catch (e) {
      err = e;
    }
    _toolsBackingUp = false;
    _toolsBackupCount += 1;
    if (err && err.isSessionExpired) return;
    // Đã rời màn thì vẫn báo kết quả.
    if (err) showToast(_uiGetUserErrorText(err, "er_unknown"), true);
    else showToast(_ccMsg("cc_backup_done", { time: formatTimeVi(new Date()) }).title);
    _toolsRefresh(saved);
  };

  const renderUsageCard = () => {
    callsBody.replaceChildren();
    if (usageLoading) {
      callsBody.appendChild(_uiRenderSkeleton(3));
      return;
    }
    if (usageError) {
      callsBody.appendChild(
        _uiRenderMessage({
          kind: "err",
          title: "Chưa tải được bảng lần gọi AI.",
          body: typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(usageError, "er_unknown") : "",
          buttonLabel: "Tải lại",
          onButton: () => loadUsage(),
        })
      );
      return;
    }
    if (!usageBooks || usageBooks.length === 0) {
      const em = document.createElement("p");
      em.className = "small muted";
      em.textContent = "Chưa có sách nào.";
      callsBody.appendChild(em);
      return;
    }

    const tblWrap = document.createElement("div");
    tblWrap.className = "tbl-wrap";
    const tbl = document.createElement("table");
    tbl.className = "tbl";
    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    for (const [label, cls] of [
      ["Sách", ""],
      ["Lần gọi, 30 ngày", "r"],
      ["Lần lỗi", "r"],
      ["Token ra", "r"],
      ["Mở", "sr"],
    ]) {
      const th = document.createElement("th");
      if (cls === "sr") {
        const sp = document.createElement("span");
        sp.className = "sr";
        sp.textContent = label;
        th.appendChild(sp);
      } else {
        if (cls) th.className = cls;
        th.textContent = label;
      }
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    tbl.appendChild(thead);

    const tbody = document.createElement("tbody");
    for (const b of usageBooks) {
      const tr = document.createElement("tr");
      const tdTitle = document.createElement("td");
      tdTitle.className = "cd-model-name";
      tdTitle.textContent = b.title || "";
      const tdCalls = document.createElement("td");
      tdCalls.className = "r";
      tdCalls.textContent = String(Number(b.call_count || 0));
      const tdErr = document.createElement("td");
      tdErr.className = "r";
      tdErr.textContent = String(Number(b.error_call_count || 0));
      const tdTok = document.createElement("td");
      tdTok.className = "r";
      tdTok.textContent = _ccFormatTokensVi(b.output_tokens);
      const tdOpen = document.createElement("td");
      tdOpen.className = "tbl-act-cell";
      if (Number(b.call_count || 0) > 0) {
        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "link";
        openBtn.textContent = "Mở";
        openBtn.setAttribute("aria-label", `Mở lần gọi AI của ${b.title || ""}`);
        openBtn.addEventListener("click", () => navigateTo(`#/books/${b.book_id}/writing_steps`));
        tdOpen.appendChild(openBtn);
      }
      tr.appendChild(tdTitle);
      tr.appendChild(tdCalls);
      tr.appendChild(tdErr);
      tr.appendChild(tdTok);
      tr.appendChild(tdOpen);
      tbody.appendChild(tr);
    }
    tbl.appendChild(tbody);
    tblWrap.appendChild(tbl);
    callsBody.appendChild(tblWrap);
  };

  const loadUsage = async () => {
    usageLoading = true;
    usageError = null;
    renderUsageCard();
    try {
      const res = await callApi("/api/token_usage?days=30", { silentError: true });
      if (isStale()) return;
      usageBooks = res && Array.isArray(res.books) ? res.books : [];
    } catch (err) {
      if (isStale()) return;
      usageError = err;
    } finally {
      usageLoading = false;
      if (!isStale()) renderUsageCard();
    }
  };

  redrawBackups();
  renderUsageCard();
  if (isReload) _uiRestoreFocus(nextSlot.querySelector("button"));
  // Bản sao lưu vừa tạo xong trong lúc màn này đang tải thì danh sách vừa nhận có thể thiếu nó.
  if (_toolsBackupCount !== countBefore) _toolsRefresh(null);
  await loadUsage();
}
