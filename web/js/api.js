/* ==========================================================================
   api.js — Hàm gọi API chung, giải mã lỗi theo UI_TEXT và ô thông báo (Toast)
   ========================================================================== */

let _toastTimer = null;
const _TOAST_DURATION_MS = 6000;
const _NOTICE_DURATION_MS = 10000;
const _NOTICE_CHECK_MS = 500;
// Lời báo chờ tới lượt; cái đang hiện nằm ở _shownNotice.
let _noticeQueue = [];
let _shownNotice = null;
let _noticeTimer = null;
let _preserveApiErrorOnce = false;

function _uiInferApiErrorAction(errCode, buttonText) {
  if (!buttonText) return null;
  if (
    errCode === "er_ai_not_set" ||
    errCode === "er_model_none" ||
    errCode === "er_model_bad_config" ||
    errCode === "ai_err_auth_error"
  ) {
    return "open_settings";
  }
  if (
    errCode === "er_model_missing" ||
    errCode === "er_ctx_window" ||
    errCode === "er_input_over_budget" ||
    errCode === "run_no_fallback"
  ) {
    return "open_presets";
  }
  if (
    errCode === "er_session_expired" ||
    errCode === "dn_already_set" ||
    errCode === "dn_not_set"
  ) {
    return "login";
  }
  if (
    errCode === "er_not_found" ||
    errCode === "er_unknown" ||
    errCode === "er_internal_request" ||
    errCode === "er_load_failed" ||
    errCode === "er_stale_page" ||
    errCode === "er_already_handled" ||
    errCode === "er_already_closed" ||
    errCode === "run_already_ended" ||
    errCode === "run_resume_not_error" ||
    errCode === "ol_not_waiting" ||
    errCode === "vh_cast_stale" ||
    errCode === "dn_waiting_long"
  ) {
    return "reload";
  }
  if (
    errCode === "run_ai_encoding" ||
    errCode === "run_draft_cut" ||
    errCode === "run_draft_mid_sentence" ||
    errCode === "sf_run_stale"
  ) {
    return "resume_run";
  }
  const norm = String(buttonText).trim().toLowerCase();
  if (norm.startsWith("tải lại")) return "reload";
  if (norm.includes("cài đặt")) return "open_settings";
  if (norm.includes("vai ai") || norm.includes("thiết lập")) return "open_presets";
  if (norm.includes("đăng nhập") || norm.includes("tạo mật khẩu")) return "login";
  if (norm.includes("chạy tiếp")) return "resume_run";
  return "retry";
}

function _uiStripUnknownTimeoutNumber(text, kind, rawDetail) {
  if (!text || (kind !== "first_token_timeout" && kind !== "stream_gap_timeout")) {
    return text;
  }
  const hasRealSeconds = /(\d+(?:[.,]\d+)?)\s*(?:giây|s\b)/i.test(
    String(rawDetail || "")
  );
  if (hasRealSeconds) return text;
  return String(text)
    .replace(/Chờ quá 120 giây/g, "Chờ quá thời gian chờ")
    .replace(/quá 60 giây/g, "quá thời gian chờ");
}

if (typeof _uiResolveApiError === "function" && !_uiResolveApiError._enhancedByApiJs) {
  const _origUiResolveApiError = _uiResolveApiError;
  _uiResolveApiError = function _uiResolveApiErrorWrapped(errOrPayload, context) {
    const res = _origUiResolveApiError(errOrPayload, context);
    if (!res || typeof res !== "object") return res;
    const rawDetail =
      (errOrPayload &&
        errOrPayload.data &&
        typeof errOrPayload.data.detail === "string" &&
        errOrPayload.data.detail) ||
      (errOrPayload && typeof errOrPayload.detail === "string" && errOrPayload.detail) ||
      (errOrPayload && errOrPayload.rawDetail) ||
      "";
    const out = Object.assign({}, res);
    if (!out.button) {
      out.action = null;
    } else if (!out.action) {
      out.action = _uiInferApiErrorAction(out.code, out.button);
    }
    if (out.errorKind === "first_token_timeout" || out.errorKind === "stream_gap_timeout") {
      out.title = _uiStripUnknownTimeoutNumber(out.title, out.errorKind, rawDetail);
      out.body = _uiStripUnknownTimeoutNumber(out.body, out.errorKind, rawDetail);
    }
    return out;
  };
  _uiResolveApiError._enhancedByApiJs = true;
}

if (
  typeof _uiResolveWritingRunError === "function" &&
  !_uiResolveWritingRunError._enhancedByApiJs
) {
  const _origUiResolveWritingRunError = _uiResolveWritingRunError;
  _uiResolveWritingRunError = function _uiResolveWritingRunErrorWrapped(run) {
    const res = _origUiResolveWritingRunError(run);
    if (!res || typeof res !== "object") return res;
    const rawError = run && typeof run.error === "string" ? run.error : "";
    const out = Object.assign({}, res);
    if (out.errorKind === "first_token_timeout" || out.errorKind === "stream_gap_timeout") {
      out.title = _uiStripUnknownTimeoutNumber(out.title, out.errorKind, rawError);
      out.body = _uiStripUnknownTimeoutNumber(out.body, out.errorKind, rawError);
    }
    return out;
  };
  _uiResolveWritingRunError._enhancedByApiJs = true;
}

function _uiFallbackResolveError(errOrPayload, context) {
  if (typeof _uiResolveApiError === "function") {
    return _uiResolveApiError(errOrPayload, context);
  }
  const raw =
    (errOrPayload && (errOrPayload.detail || errOrPayload.message)) ||
    "Việc vừa rồi chưa xong vì một lỗi app không lường trước.";
  return {
    code: (errOrPayload && errOrPayload.code) || "er_unknown",
    title: String(raw),
    body: "",
    button: null,
    action: null,
    technical: String(raw),
    isNetworkError: Boolean(context && context.isNetworkError),
    isSessionExpired: Boolean(context && context.isSessionExpired),
  };
}

function _uiCanRetryError(resolved, options) {
  return resolved?.action === "retry" && typeof options.onAction === "function";
}

function _uiCanRunErrorAction(action) {
  return (
    action === "open_settings" ||
    action === "open_presets" ||
    action === "login" ||
    action === "reload"
  );
}

function _uiRunSafeErrorAction(action) {
  if (action === "open_settings") {
    window.location.hash = "#/settings";
  } else if (action === "open_presets") {
    window.location.hash = "#/presets";
  } else if (action === "login") {
    if (typeof _loginRememberRoute === "function") _loginRememberRoute();
    window.location.hash = "#/login";
  } else if (action === "reload") {
    if (window.location && typeof window.location.reload === "function") {
      window.location.reload();
    }
  }
}

function _uiClearApiErrorBanner(force = false) {
  if (!force && _preserveApiErrorOnce) {
    _preserveApiErrorOnce = false;
    return;
  }
  _preserveApiErrorOnce = false;
  const host =
    typeof document !== "undefined" && document.getElementById
      ? document.getElementById("ui-api-error")
      : null;
  if (!host) return;
  host.replaceChildren();
  host.hidden = true;
}

function _uiMaskCustomSecrets(text, secretValues) {
  let out = String(text ?? "");
  if (!out || !Array.isArray(secretValues)) return out;
  for (const rawSecret of secretValues) {
    if (rawSecret === null || rawSecret === undefined) continue;
    const secret = String(rawSecret);
    if (secret.length < 4) continue;
    out = out.split(secret).join("***");
  }
  return out;
}

function _uiBuildApiErrorNode(resolved, options) {
  const opts = options && typeof options === "object" ? options : {};
  const box = document.createElement("div");
  box.className = "msg err";
  box.setAttribute("role", "alert");

  if (typeof _uiCreateIcon === "function") {
    box.appendChild(_uiCreateIcon("i-warn", "ic"));
  }

  const content = document.createElement("div");
  content.className = "msg-body";

  if (resolved && resolved.title) {
    const titleEl = document.createElement("div");
    titleEl.className = "msg-t";
    titleEl.textContent = String(resolved.title);
    content.appendChild(titleEl);
  }
  if (resolved && resolved.body) {
    const bodyEl = document.createElement("div");
    bodyEl.textContent = String(resolved.body);
    content.appendChild(bodyEl);
  }

  const canRetry = _uiCanRetryError(resolved, opts);
  const hasSafeAction = Boolean(
    resolved && resolved.button && _uiCanRunErrorAction(resolved.action)
  );
  if (resolved && resolved.button && (canRetry || hasSafeAction)) {
    const actRow = document.createElement("div");
    actRow.className = "msg-actions";
    const actBtn = document.createElement("button");
    actBtn.type = "button";
    actBtn.className = "btn btn-sm";
    actBtn.textContent = String(resolved.button);
    let actionBusy = false;
    actBtn.addEventListener("click", async () => {
      if (canRetry) {
        if (actionBusy) return;
        actionBusy = true;
        actBtn.disabled = true;
        try {
          await opts.onAction(resolved);
        } finally {
          actionBusy = false;
          actBtn.disabled = false;
        }
      } else {
        _uiRunSafeErrorAction(resolved.action);
      }
    });
    actRow.appendChild(actBtn);
    content.appendChild(actRow);
  }

  if (resolved && resolved.technical) {
    const det = document.createElement("details");
    det.className = "tech";
    det.open = false;
    const sum = document.createElement("summary");
    sum.textContent = "Chi tiết kỹ thuật";
    const pre = document.createElement("pre");
    pre.setAttribute("data-tech-detail", "true");
    const maskedBase =
      typeof _uiMaskTechnicalSecrets === "function"
        ? _uiMaskTechnicalSecrets(resolved.technical)
        : String(resolved.technical);
    pre.textContent = _uiMaskCustomSecrets(maskedBase, opts.secretValues);
    det.appendChild(sum);
    det.appendChild(pre);
    content.appendChild(det);
  }

  box.appendChild(content);

  if (opts.dismissible) {
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-sm btn-quiet api-error-close";
    closeBtn.setAttribute("aria-label", "Đóng thông báo lỗi");
    closeBtn.textContent = "Đóng";
    closeBtn.addEventListener("click", () => {
      if (typeof opts.onDismiss === "function") {
        opts.onDismiss();
      } else {
        _uiClearApiErrorBanner(true);
      }
    });
    box.appendChild(closeBtn);
  }

  return box;
}

/**
 * Hiển thị lỗi API đầy đủ (tiêu đề, hướng xử lý, nút hành động hợp lệ, Chi tiết kỹ thuật gập)
 * tại vùng đọc đầu màn (#ui-api-error). Nếu môi trường chưa có #ui-api-error thì lùi về toast.
 */
function _uiShowApiErrorBanner(resolved, options) {
  const opts = options && typeof options === "object" ? options : {};
  const host =
    typeof document !== "undefined" && document.getElementById
      ? document.getElementById("ui-api-error")
      : null;
  if (host) {
    host.replaceChildren();
    host.appendChild(
      _uiBuildApiErrorNode(resolved, {
        dismissible: true,
        onAction: opts.onAction,
        secretValues: opts.secretValues,
        onDismiss: () => _uiClearApiErrorBanner(true),
      })
    );
    host.hidden = false;
    if (opts.preserveAcrossHash) {
      _preserveApiErrorOnce = true;
    }
    // Khung nằm ở đầu trang: đang cuộn xuống dưới thì báo thêm ở đáy màn, không thì việc hỏng mà không thấy gì
    const place = host.getBoundingClientRect();
    if (place.height > 0 && place.bottom < 60 && resolved && resolved.title) {
      const above = _uiGetMessage("er_shown_above", { title: resolved.title });
      showToast(above.title, {
        isError: true,
        actionLabel: above.button,
        onAction: () => window.scrollTo({ top: 0, behavior: "instant" }),
      });
    }
    return true;
  }

  const canRetry = _uiCanRetryError(resolved, opts);
  const canAct = Boolean(
    resolved && resolved.button && (canRetry || _uiCanRunErrorAction(resolved.action))
  );
  showToast((resolved && resolved.title) || "", {
    isError: true,
    actionLabel: canAct ? resolved.button : null,
    onAction: canAct
      ? () => {
          if (canRetry) opts.onAction(resolved);
          else _uiRunSafeErrorAction(resolved.action);
        }
      : null,
  });
  return false;
}

/** Việc đã ghi xong mà lần đọc lại ngay sau đó hỏng: nói rõ là đã ghi, kẻo tác giả nhập lại lần nữa. */
function _uiShowSavedNotReloaded(err) {
  if (err && err.isSessionExpired) return;
  const msg = _uiGetMessage("er_saved_not_reloaded");
  _uiShowApiErrorBanner({ ...msg, action: "reload", technical: (err && err.technical) || "" });
  showToast(msg.title, true);
}

/** Không tải được thứ mà cả màn cần: lời báo và nút Tải lại nằm ngay trong màn, thay cho khung trống. */
function _uiShowScreenError(container, err, what, onReload) {
  if (err && err.isSessionExpired) return;
  const known = err && err.status === 404 && err.resolved;
  const msg = known || _uiGetMessage("er_load_failed", { what });
  _uiClearApiErrorBanner(true);
  container.replaceChildren(
    _uiRenderMessage({
      kind: "err",
      title: msg.title,
      body: msg.body,
      technicalDetail: (err && err.technical) || "",
      buttonLabel: _uiGetMessage("er_load_failed", { what }).button,
      onButton: onReload,
    })
  );
}

/**
 * Hiển thị thông báo nổi ở đáy giữa màn hình, tự ẩn sau 6 giây.
 * Tương thích: showToast(msg, isErrorBoolean) hoặc showToast(msg, { isError, onUndo, undoLabel, actionLabel, onAction }).
 * Chỉ hiện nút "Hoàn tác" khi có hàm onUndo (việc vừa làm hoàn tác được).
 */
function showToast(message, isErrorOrOptions = false) {
  const toastEl = document.getElementById("toast");
  if (!toastEl) return;
  // App cần báo việc khác thì báo ngay, lời báo xếp hàng đang hiện sẽ quay lại sau.
  if (_shownNotice && !toastEl.hidden) _requeueNotice(_shownNotice);
  _shownNotice = null;

  const opts =
    typeof isErrorOrOptions === "object" && isErrorOrOptions !== null
      ? isErrorOrOptions
      : { isError: Boolean(isErrorOrOptions) };

  const text =
    typeof message === "object" && message !== null && message.title
      ? String(message.title)
      : String(message ?? "");

  toastEl.replaceChildren();
  const msgSpan = document.createElement("span");
  msgSpan.textContent = text;
  toastEl.appendChild(msgSpan);

  if (typeof opts.onUndo === "function") {
    const undoBtn = document.createElement("button");
    undoBtn.type = "button";
    undoBtn.className = "link";
    undoBtn.textContent = opts.undoLabel || "Hoàn tác";
    undoBtn.addEventListener("click", () => {
      toastEl.classList.add("hidden");
      toastEl.hidden = true;
      if (_toastTimer) {
        clearTimeout(_toastTimer);
        _toastTimer = null;
      }
      opts.onUndo();
    });
    toastEl.appendChild(undoBtn);
  } else if (opts.actionLabel && typeof opts.onAction === "function") {
    const actBtn = document.createElement("button");
    actBtn.type = "button";
    actBtn.className = "link";
    actBtn.textContent = String(opts.actionLabel);
    actBtn.addEventListener("click", () => {
      toastEl.classList.add("hidden");
      toastEl.hidden = true;
      if (_toastTimer) {
        clearTimeout(_toastTimer);
        _toastTimer = null;
      }
      opts.onAction();
    });
    toastEl.appendChild(actBtn);
  }

  toastEl.hidden = false;
  toastEl.classList.remove("hidden", "toast-error");
  if (opts.isError) {
    toastEl.classList.add("toast-error");
  }
  if (_toastTimer) {
    clearTimeout(_toastTimer);
  }
  const duration =
    typeof opts.durationMs === "number" && opts.durationMs > 0
      ? opts.durationMs
      : _TOAST_DURATION_MS;
  _startToastTimer(toastEl, duration);
}

function _startToastTimer(toastEl, duration) {
  _toastTimer = setTimeout(() => {
    // Đang đứng ở nút của lời báo thì chờ, để đi bằng bàn phím vẫn kịp bấm.
    if (_shownNotice && toastEl.contains(document.activeElement)) {
      _startToastTimer(toastEl, _NOTICE_CHECK_MS);
      return;
    }
    toastEl.classList.add("hidden");
    toastEl.hidden = true;
    _toastTimer = null;
  }, duration);
}

/**
 * Cất lời báo đang hiện trong lúc một cảnh che cả màn. Trả về hàm để hiện lại, đủ thời gian như mới;
 * trong lúc cất mà có lời báo khác thì thôi, không hiện lại lời cũ.
 */
function _uiHoldToast() {
  const toastEl = document.getElementById("toast");
  if (!toastEl || toastEl.hidden || !toastEl.childNodes.length) return null;
  const words = toastEl.childNodes[0];
  const notice = _shownNotice;
  clearTimeout(_toastTimer);
  _toastTimer = null;
  toastEl.classList.add("hidden");
  toastEl.hidden = true;
  return () => {
    if (toastEl.childNodes[0] !== words || _toastTimer) {
      if (notice) _requeueNotice(notice);
      return;
    }
    toastEl.classList.remove("hidden");
    toastEl.hidden = false;
    _startToastTimer(toastEl, notice ? _NOTICE_DURATION_MS : _TOAST_DURATION_MS);
  };
}

/* ---------- Lời báo xếp hàng: chờ ô trống rồi mới hiện, không đè lên lời báo khác ---------- */

/** Báo một việc không gấp: { key, text, actionLabel, onAction }; key để bỏ khi không còn cần. */
function _uiQueueNotice(notice) {
  _noticeQueue.push(notice);
  _checkNoticeQueue();
}

/** Bỏ các lời báo mang key này, cả cái đang hiện; không đưa key thì bỏ hết. */
function _uiDropNotices(key) {
  const isGone = (notice) => key === undefined || notice.key === key;
  _noticeQueue = _noticeQueue.filter((notice) => !isGone(notice));
  if (!_shownNotice || !isGone(_shownNotice)) return;
  _shownNotice.isDropped = true;
  _shownNotice = null;
  clearTimeout(_toastTimer);
  _toastTimer = null;
  const toastEl = document.getElementById("toast");
  toastEl.classList.add("hidden");
  toastEl.hidden = true;
  toastEl.replaceChildren();
}

function _requeueNotice(notice) {
  if (notice.isDropped) return;
  _noticeQueue.unshift(notice);
  clearTimeout(_noticeTimer);
  _noticeTimer = setTimeout(_checkNoticeQueue, _NOTICE_CHECK_MS);
}

function _canShowNotice(toastEl) {
  if (!toastEl.hidden && !toastEl.classList.contains("hidden")) return false;
  if (document.hidden || window.LandscapeView?.isCovering()) return false;
  // Hộp thoại đang mở thì đợi: nút của lời báo sẽ đóng hộp, làm mất chữ đang gõ trong đó.
  return ["ui-dialog", "ui-confirm-dialog", "ui-drawer", "modal-root"].every((id) => {
    const layer = document.getElementById(id);
    return !layer || layer.hidden || layer.classList.contains("hidden");
  });
}

function _checkNoticeQueue() {
  clearTimeout(_noticeTimer);
  const toastEl = document.getElementById("toast");
  if (!toastEl || _noticeQueue.length === 0) return;
  if (_canShowNotice(toastEl)) {
    const notice = _noticeQueue.shift();
    showToast(notice.text, {
      actionLabel: notice.actionLabel,
      onAction: notice.onAction,
      durationMs: _NOTICE_DURATION_MS,
    });
    _shownNotice = notice;
  }
  if (_noticeQueue.length > 0) _noticeTimer = setTimeout(_checkNoticeQueue, _NOTICE_CHECK_MS);
}

/**
 * Giải mã lỗi đầy đủ cho các chỗ bắt lỗi cục bộ (hỗ trợ cả fallbackCode và fallbackParams).
 */
function _uiResolveErrorForCaller(err, fallbackCode, fallbackParams) {
  const resolveContext = {
    method: err && err.method ? err.method : undefined,
    path: err && err.path ? err.path : undefined,
    isNetworkError: Boolean(err && err.isNetworkError),
    isSessionExpired: Boolean(err && err.isSessionExpired),
    fallbackCode,
    params: fallbackParams,
  };
  const hasSpecificResolved = Boolean(
    err &&
      err.resolved &&
      err.resolved.title &&
      err.resolved.code &&
      err.resolved.code !== "er_unknown" &&
      err.resolved.code !== "er_internal_request"
  );
  if (hasSpecificResolved) {
    if (
      fallbackCode &&
      err.resolved.code === fallbackCode &&
      fallbackParams &&
      typeof fallbackParams === "object"
    ) {
      const updated = _uiFallbackResolveError(err, resolveContext);
      if (updated && !updated.technical && err.resolved.technical) {
        updated.technical = err.resolved.technical;
      }
      return updated;
    }
    return err.resolved;
  }

  let payloadForResolve = err;
  if (err && typeof err === "object" && fallbackCode) {
    const rawCode = (err.data && err.data.code) || err.code || null;
    if (!rawCode || rawCode === "er_unknown" || rawCode === "er_internal_request") {
      payloadForResolve = Object.assign({}, err, {
        code: fallbackCode,
        data:
          err.data && typeof err.data === "object"
            ? Object.assign({}, err.data, { code: fallbackCode })
            : err.data,
      });
    }
  }
  const out = _uiFallbackResolveError(payloadForResolve, resolveContext);
  if (out && !out.technical && err && err.technical) {
    out.technical = err.technical;
  }
  return out;
}

/**
 * Chuẩn hóa câu hiển thị an toàn từ lỗi (dùng cho các chỗ bắt lỗi cục bộ).
 */
function _uiGetUserErrorText(err, fallbackCode, fallbackParams) {
  const resolved = _uiResolveErrorForCaller(err, fallbackCode, fallbackParams);
  return resolved.body ? `${resolved.title} ${resolved.body}` : resolved.title;
}

/**
 * Hiển thị lỗi đầy đủ (tiêu đề, hướng xử lý, nút hợp lệ và Chi tiết kỹ thuật gập)
 * ngay trong hộp lỗi cục bộ của màn/biểu mẫu khi nơi gọi dùng silentError.
 */
function _uiShowInlineError(boxEl, err, fallbackCode, fallbackParams, options) {
  if (!boxEl) return;
  const opts = options && typeof options === "object" ? options : {};
  const resolved = _uiResolveErrorForCaller(err, fallbackCode, fallbackParams);
  const tag = String(boxEl.tagName || "").toUpperCase();
  if (tag === "P" || tag === "SPAN") {
    boxEl.textContent = resolved.body
      ? `${resolved.title} ${resolved.body}`
      : resolved.title;
  } else {
    boxEl.replaceChildren();
    boxEl.appendChild(
      _uiBuildApiErrorNode(resolved, {
        dismissible: Boolean(opts.dismissible),
        onAction: opts.onAction,
        secretValues: opts.secretValues,
      })
    );
  }
  if (boxEl.classList && typeof boxEl.classList.remove === "function") {
    boxEl.classList.remove("hidden");
  }
  boxEl.hidden = false;
}

/**
 * Gọi API máy chủ bằng fetch với credentials: "same-origin".
 */
async function callApi(path, options = {}) {
  const method = options.method || "GET";
  const headers = Object.assign({}, options.headers || {});
  const fetchOptions = {
    method,
    credentials: "same-origin",
    headers,
    signal: options.signal,
  };

  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    fetchOptions.body = JSON.stringify(options.body);
  }

  let response;
  try {
    response = await fetch(path, fetchOptions);
  } catch (err) {
    const resolved = _uiFallbackResolveError(
      { isNetworkError: true, message: err && err.message ? err.message : "" },
      { method, path, isNetworkError: true }
    );
    if (!options.silentError) {
      _uiShowApiErrorBanner(resolved);
    }
    const netErr = new Error(resolved.title);
    netErr.status = 0;
    netErr.method = method;
    netErr.path = path;
    netErr.code = resolved.code;
    netErr.detail = resolved.title;
    netErr.rawDetail = (err && err.message) || "";
    netErr.technical = resolved.technical;
    netErr.isNetworkError = true;
    netErr.resolved = resolved;
    throw netErr;
  }

  const isAuthAction =
    path === "/api/auth/login" ||
    path === "/api/auth/setup" ||
    path === "/api/auth/change_password";

  if (response.status === 401 && !isAuthAction) {
    const resolved = _uiFallbackResolveError(
      { status: 401, code: "er_session_expired" },
      { method, path, isSessionExpired: true }
    );
    if (!options.silentError) {
      _uiShowApiErrorBanner(resolved, { preserveAcrossHash: true });
    }
    if (typeof _loginRememberRoute === "function") _loginRememberRoute();
    window.location.hash = "#/login";
    const authErr = new Error(resolved.title);
    authErr.status = 401;
    authErr.method = method;
    authErr.path = path;
    authErr.code = "er_session_expired";
    authErr.detail = resolved.title;
    authErr.technical = resolved.technical;
    authErr.isSessionExpired = true;
    authErr.resolved = resolved;
    throw authErr;
  }

  if (response.status === 204) {
    return null;
  }

  let data = null;
  let rawText = "";
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      data = await response.json();
    } catch (e) {
      data = null;
      rawText = "Phản hồi JSON từ máy chủ bị hỏng.";
    }
  } else if (!response.ok) {
    try {
      rawText = await response.text();
    } catch (e) {
      rawText = "";
    }
  }

  if (!response.ok) {
    const resolved = _uiFallbackResolveError(
      {
        status: response.status,
        data,
        detail: data && data.detail !== undefined ? data.detail : rawText,
        code: (data && data.code) || null,
        error_kind: (data && data.error_kind) || null,
      },
      {
        method,
        path,
        task: options.task || null,
        fallbackCode: options.fallbackCode || null,
        params: options.params || null,
      }
    );
    if (!options.silentError) {
      _uiShowApiErrorBanner(resolved);
    }
    const error = new Error(resolved.title);
    error.status = response.status;
    error.method = method;
    error.path = path;
    error.detail = resolved.title;
    error.rawDetail =
      data && typeof data.detail === "string" ? data.detail : rawText;
    error.data = data;
    error.code = (data && data.code) || resolved.code || null;
    error.error_kind =
      (data && data.error_kind) || resolved.errorKind || null;
    error.technical = resolved.technical;
    error.resolved = resolved;
    throw error;
  }

  return data;
}
