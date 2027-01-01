/* ==========================================================================
   login.js — Màn hình Tạo mật khẩu lần đầu và Đăng nhập (#/login)
   ========================================================================== */

let _loginWaitTimer = null;
let _loginUnlockTimer = null;
let _loginRenderGen = 0;
let _loginWaiting = null;
// Màn đang mở lúc app đòi đăng nhập; đăng nhập xong thì về đúng màn ấy.
let _loginReturnHash = null;

function _loginRememberRoute() {
  const hash = window.location.hash || "";
  if (hash !== "#/login") _loginReturnHash = hash;
}

/** Chỉ nhận đường dẫn có trong app; không có thì về Tủ sách. */
function _loginGoBack() {
  const hash = _loginReturnHash;
  _loginReturnHash = null;
  navigateTo(hash && hash !== "#/login" && _isKnownRoute(hash) ? hash : "#/shelf");
}

function _clearLoginTimers() {
  if (_loginWaitTimer !== null) {
    clearTimeout(_loginWaitTimer);
    _loginWaitTimer = null;
  }
  if (_loginUnlockTimer !== null) {
    clearTimeout(_loginUnlockTimer);
    _loginUnlockTimer = null;
  }
}

/* Khung màn là cánh cửa trên mặt nước (LandscapeFull): nửa trên chứa lời mời và ô thứ nhất,
   nửa dưới chứa ô thứ hai, lời báo lỗi và các nút. kind: first, login, locked, waiting. */
function _buildLoginShell(container, kind, boxTag = "div") {
  const wrap = document.createElement("div");
  wrap.className = "login";
  wrap.dataset.kind = kind;

  const brand = document.createElement("div");
  brand.className = "lg-brand";

  const seal = document.createElement("span");
  seal.className = "seal";
  seal.setAttribute("aria-hidden", "true");
  seal.textContent = "Nv";

  const brandText = document.createElement("div");
  const brandTitle = document.createElement("b");
  brandTitle.textContent = "NovelApp";
  const brandSub = document.createElement("small");
  brandSub.textContent = "bàn viết";
  brandText.appendChild(brandTitle);
  brandText.appendChild(brandSub);

  brand.appendChild(seal);
  brand.appendChild(brandText);

  const box = document.createElement(boxTag);
  box.className = "lg-box";
  const top = document.createElement("div");
  top.className = "lg-top";
  const low = document.createElement("div");
  low.className = "lg-low";
  box.appendChild(top);
  box.appendChild(low);

  wrap.appendChild(brand);
  wrap.appendChild(box);
  container.replaceChildren(wrap);
  return { wrap, box, top, low };
}

function _buildLoginPasswordField({ id, labelEl, labelText, infoKey, autocomplete, hintText = "" }) {
  const field = document.createElement("div");
  field.className = "field";

  const labelRow = document.createElement("div");
  labelRow.className = "f-label";

  labelRow.appendChild(labelEl);

  if (infoKey && typeof _uiCreateInfoButton === "function") {
    labelRow.appendChild(_uiCreateInfoButton(infoKey, labelText));
  }

  const pwRow = document.createElement("div");
  pwRow.className = "lg-pw-row";

  const input = document.createElement("input");
  input.id = id;
  input.type = "password";
  input.className = "input";
  input.placeholder = "Nhập mật khẩu";
  if (autocomplete) {
    input.autocomplete = autocomplete;
  }

  const toggleBtn = document.createElement("button");
  toggleBtn.type = "button";
  toggleBtn.className = "link lg-show";
  toggleBtn.setAttribute("aria-pressed", "false");
  toggleBtn.textContent = "Hiện";
  toggleBtn.addEventListener("click", () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    toggleBtn.setAttribute("aria-pressed", show ? "true" : "false");
    toggleBtn.textContent = show ? "Ẩn" : "Hiện";
  });

  input.addEventListener("input", () => window.LandscapeDoor?.ripple(input));

  pwRow.appendChild(input);
  field.appendChild(labelRow);
  field.appendChild(pwRow);

  if (hintText) {
    const hint = document.createElement("span");
    hint.id = `${id}-hint`;
    hint.className = "lg-hint";
    hint.textContent = hintText;
    input.setAttribute("aria-describedby", hint.id);
    labelRow.appendChild(hint);
  }
  labelRow.appendChild(toggleBtn);

  return { field, input, toggleBtn };
}

function _buildForgotCommandParagraph(bodyText) {
  const cmd = "python -m app.auth.reset_password";
  const box = document.createElement("div");
  box.id = "lg-forgot-b";
  box.hidden = true;
  const idx = bodyText.indexOf(cmd);
  if (idx >= 0) {
    box.appendChild(document.createTextNode(bodyText.slice(0, idx)));
    const code = document.createElement("code");
    code.textContent = cmd;
    box.appendChild(code);
    box.appendChild(document.createTextNode(bodyText.slice(idx + cmd.length)));
  } else {
    box.textContent = bodyText;
  }
  return box;
}

async function renderLoginScreen(container, waitStartMs = null) {
  _clearLoginTimers();
  _loginRenderGen += 1;
  const gen = _loginRenderGen;
  const routeToken =
    typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;

  window.LandscapeFull?.prepare();
  updateTopbar({ visible: false });
  /* đang chờ máy chủ mà thử lại thì giữ nguyên chữ, không nháy màn */
  const isRetry = Boolean(_loginWaiting && _loginWaiting.wrap.isConnected && _loginWaiting.wrap.parentNode === container);
  if (!isRetry) {
    _loginWaiting = null;
    container.replaceChildren();
  }

  let authStatus;
  try {
    authStatus = await callApi("/api/auth/status", { silentError: true });
  } catch (err) {
    if (
      gen !== _loginRenderGen ||
      !container.isConnected ||
      (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken)
    ) {
      return;
    }

    if (err && (err.isNetworkError || err.status === 0)) {
      const startedAt = typeof waitStartMs === "number" ? waitStartMs : Date.now();
      const elapsedSec = Math.floor((Date.now() - startedAt) / 1000);
      if (!isRetry) {
        const { wrap, top, low } = _buildLoginShell(container, "waiting");
        const waitMsg =
          typeof _uiGetMessage === "function"
            ? _uiGetMessage("dn_waiting")
            : {
                title: "Đang chờ app khởi động",
                body: "Máy chủ của app chưa trả lời. Thường mất vài giây sau khi bạn chạy app.",
              };

        const h1 = document.createElement("h1");
        h1.textContent = waitMsg.title;
        const sub = document.createElement("p");
        sub.className = "small";
        sub.textContent = waitMsg.body;
        top.appendChild(h1);
        top.appendChild(sub);

        const longNote = document.createElement("p");
        longNote.className = "lg-note";
        longNote.setAttribute("role", "status");
        low.appendChild(longNote);

        const reloadBtn = document.createElement("button");
        reloadBtn.type = "button";
        reloadBtn.className = "btn";
        reloadBtn.textContent =
          typeof _uiGetMessage === "function"
            ? _uiGetMessage("dn_waiting_long", { s: 20 }).button || "Tải lại trang"
            : "Tải lại trang";
        reloadBtn.addEventListener("click", () => {
          renderLoginScreen(container, startedAt);
        });
        low.appendChild(reloadBtn);
        _loginWaiting = { wrap, longNote };
        window.LandscapeDoor?.show(wrap, "waiting");
      }

      if (elapsedSec >= 20 && typeof _uiGetMessage === "function") {
        const longMsg = _uiGetMessage("dn_waiting_long", { s: elapsedSec });
        _loginWaiting.longNote.textContent = `${longMsg.title} ${longMsg.body}`;
      }

      _loginWaitTimer = setTimeout(() => {
        _loginWaitTimer = null;
        if (
          gen === _loginRenderGen &&
          container.isConnected &&
          (typeof _uiGetRouteToken !== "function" || _uiGetRouteToken() === routeToken)
        ) {
          renderLoginScreen(container, startedAt);
        }
      }, 2000);
      return;
    }

    _loginWaiting = null;
    window.LandscapeDoor?.show(_buildLoginShell(container, "locked").wrap, "locked");
    if (typeof _uiShowApiErrorBanner === "function" && err && err.resolved) {
      _uiShowApiErrorBanner(err.resolved, {
        onAction: () => renderLoginScreen(container),
      });
    }
    return;
  }

  if (
    gen !== _loginRenderGen ||
    !container.isConnected ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken)
  ) {
    return;
  }

  if (authStatus && authStatus.logged_in) {
    _loginGoBack();
    return;
  }

  _loginWaiting = null;
  const kind = authStatus && !authStatus.password_set ? "first" : "login";
  const { wrap, box: form, top, low } = _buildLoginShell(container, kind, "form");
  const errorBox = document.createElement("div");
  errorBox.className = "form-error hidden";
  errorBox.hidden = true;

  const showInlineFieldError = (msgText) => {
    errorBox.replaceChildren();
    const row = document.createElement("div");
    row.className = "f-error";
    if (typeof _uiCreateIcon === "function") {
      row.appendChild(_uiCreateIcon("i-warn", "ic ic-sm"));
    }
    const sp = document.createElement("span");
    sp.textContent = msgText;
    row.appendChild(sp);
    errorBox.appendChild(row);
    errorBox.classList.remove("hidden");
    errorBox.hidden = false;
  };

  const clearErrorBox = () => {
    errorBox.replaceChildren();
    errorBox.classList.add("hidden");
    errorBox.hidden = true;
  };

  if (kind === "first") {
    const firstMsg =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("dn_first")
        : {
            title: "Tạo mật khẩu cho app",
            body: "Đây là lần đầu bạn mở app. Mật khẩu giữ sách của bạn khi có người khác dùng chung máy hay mở app qua mạng.",
            button: "Tạo mật khẩu và vào app",
          };

    const heading = document.createElement("h1");
    heading.textContent = firstMsg.title;
    const sub = document.createElement("p");
    sub.className = "small";
    sub.textContent = firstMsg.body;

    top.appendChild(heading);
    top.appendChild(sub);

    const pwNewInfo =
      typeof _uiGetInfo === "function" ? _uiGetInfo("dn_new") : { title: "Mật khẩu mới" };
    const pwNew2Info =
      typeof _uiGetInfo === "function" ? _uiGetInfo("dn_new2") : { title: "Nhập lại mật khẩu" };

    const lblNew = document.createElement("label");
    lblNew.htmlFor = "login-password-new";
    lblNew.textContent = pwNewInfo.title || "Mật khẩu mới";
    const f1 = _buildLoginPasswordField({
      id: "login-password-new",
      labelEl: lblNew,
      labelText: lblNew.textContent,
      infoKey: "dn_new",
      autocomplete: "new-password",
      hintText: "Ít nhất 8 ký tự.",
    });
    const lblConfirm = document.createElement("label");
    lblConfirm.htmlFor = "login-password-confirm";
    lblConfirm.textContent = pwNew2Info.title || "Nhập lại mật khẩu";
    const f2 = _buildLoginPasswordField({
      id: "login-password-confirm",
      labelEl: lblConfirm,
      labelText: lblConfirm.textContent,
      infoKey: "dn_new2",
      autocomplete: "new-password",
    });

    const submitBtn = document.createElement("button");
    submitBtn.type = "submit";
    submitBtn.className = "btn";
    submitBtn.textContent = firstMsg.button || "Tạo mật khẩu và vào app";

    const forgotHint = document.createElement("p");
    forgotHint.className = "lg-forgot";
    forgotHint.textContent =
      "Quên mật khẩu thì đặt lại được bằng một lệnh trong thư mục app, sách không mất.";

    /* ô thứ hai soi bóng ô thứ nhất: ô nhập sát mép nước, nhãn nằm dưới ô */
    f2.field.classList.add("lg-mirror");
    top.appendChild(f1.field);
    low.appendChild(f2.field);
    low.appendChild(errorBox);
    low.appendChild(submitBtn);
    low.appendChild(forgotHint);

    for (const input of [f1.input, f2.input]) {
      input.addEventListener("input", () => {
        clearErrorBox();
        window.LandscapeDoor?.setMismatch(Boolean(f2.input.value) && f1.input.value !== f2.input.value);
      });
    }

    let submitting = false;
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (submitting) return;
      clearErrorBox();
      f1.input.removeAttribute("aria-invalid");
      f2.input.removeAttribute("aria-invalid");

      const pw1 = f1.input.value;
      const pw2 = f2.input.value;

      if (pw1 !== pw2) {
        const msg =
          typeof _uiGetMessage === "function"
            ? _uiGetMessage("dn_pw_mismatch")
            : { title: "Hai ô mật khẩu chưa khớp.", body: "" };
        window.LandscapeDoor?.setMismatch(true);
        f2.input.setAttribute("aria-invalid", "true");
        showInlineFieldError(msg.body ? `${msg.title} ${msg.body}` : msg.title);
        return;
      }
      if (pw1.length < 8) {
        const msg =
          typeof _uiGetMessage === "function"
            ? _uiGetMessage("dn_pw_short")
            : { title: "Mật khẩu phải có ít nhất 8 ký tự." };
        window.LandscapeDoor?.shake();
        f1.input.setAttribute("aria-invalid", "true");
        showInlineFieldError(msg.title);
        return;
      }

      submitting = true;
      submitBtn.disabled = true;
      try {
        await callApi("/api/auth/setup", {
          method: "POST",
          body: { password: pw1 },
          silentError: true,
        });
        _loginGoBack();
      } catch (err) {
        if (typeof _uiShowInlineError === "function") {
          _uiShowInlineError(errorBox, err, "dn_error", null, {
            secretValues: [pw1, pw2],
          });
        } else {
          showInlineFieldError(
            typeof _uiGetUserErrorText === "function"
              ? _uiGetUserErrorText(err, "dn_error")
              : (err && (err.detail || err.message)) || "Không thể tạo mật khẩu."
          );
        }
      } finally {
        submitting = false;
        submitBtn.disabled = false;
      }
    });

    setTimeout(() => f1.input.focus(), 50);
  } else {
    const loginMsg =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("dn_login")
        : {
            title: "Mời bạn đăng nhập",
            body: "Nhập mật khẩu đã tạo lần đầu mở app.",
            button: "Đăng nhập",
          };

    const heading = document.createElement("h1");
    heading.textContent = loginMsg.title;
    const sub = document.createElement("p");
    sub.className = "small";
    sub.textContent = loginMsg.body;

    top.appendChild(heading);
    top.appendChild(sub);

    const pwInfo =
      typeof _uiGetInfo === "function" ? _uiGetInfo("dn_pw") : { title: "Mật khẩu" };
    const lblPw = document.createElement("label");
    lblPw.htmlFor = "login-password";
    lblPw.textContent = pwInfo.title || "Mật khẩu";
    const fPw = _buildLoginPasswordField({
      id: "login-password",
      labelEl: lblPw,
      labelText: lblPw.textContent,
      infoKey: "dn_pw",
      autocomplete: "current-password",
    });

    const lockBannerSlot = document.createElement("p");
    lockBannerSlot.className = "lg-note";
    lockBannerSlot.setAttribute("role", "alert");
    lockBannerSlot.hidden = true;

    const actionHolder = document.createElement("div");
    const submitBtn = document.createElement("button");
    submitBtn.type = "submit";
    submitBtn.className = "btn";
    submitBtn.textContent = loginMsg.button || "Đăng nhập";
    actionHolder.appendChild(submitBtn);

    const forgotWrap = document.createElement("div");
    forgotWrap.className = "lg-forgot";
    const forgotMsg =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("dn_forgot")
        : {
            title: "Quên mật khẩu?",
            body: "Mở cửa sổ lệnh trong thư mục app, chạy python -m app.auth.reset_password rồi nhập mật khẩu mới hai lần. Sách không mất; mọi nơi đang đăng nhập sẽ phải đăng nhập lại.",
          };
    const forgotBtn = document.createElement("button");
    forgotBtn.type = "button";
    forgotBtn.className = "link";
    forgotBtn.setAttribute("aria-expanded", "false");
    forgotBtn.textContent = forgotMsg.title;
    const forgotBody = _buildForgotCommandParagraph(forgotMsg.body || "");
    forgotBtn.addEventListener("click", () => {
      const nextOpen = forgotBody.hidden;
      forgotBody.hidden = !nextOpen;
      forgotBtn.setAttribute("aria-expanded", nextOpen ? "true" : "false");
    });
    forgotWrap.appendChild(forgotBtn);
    forgotWrap.appendChild(forgotBody);

    top.appendChild(fPw.field);
    low.appendChild(errorBox);
    low.appendChild(lockBannerSlot);
    low.appendChild(actionHolder);
    low.appendChild(forgotWrap);
    fPw.input.addEventListener("input", clearErrorBox);

    let isLockedOut = false;
    let submitting = false;

    const applyLockedView = (err) => {
      isLockedOut = true;
      clearErrorBox();
      fPw.input.disabled = true;
      fPw.toggleBtn.disabled = true;
      fPw.input.removeAttribute("aria-invalid");

      const mins =
        (err && err.data && err.data.params && err.data.params.m) || 10;
      const lockMsg =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("dn_locked", { m: mins })
          : {
              title: "App tạm khóa đăng nhập vì nhập sai nhiều lần.",
              body: `Thử lại sau ${mins} phút. Đây là cách giữ sách an toàn, không phải lỗi.`,
            };

      heading.textContent = lockMsg.title;
      sub.hidden = true;
      fPw.field.hidden = true;
      lockBannerSlot.textContent = lockMsg.body;
      lockBannerSlot.hidden = false;
      wrap.dataset.kind = "locked";
      window.LandscapeDoor?.show(wrap, "locked");

      const lockedUntil = err && err.data ? err.data.locked_until : null;
      const unlockTimeStr = lockedUntil ? formatTimeVi(lockedUntil) : "";
      const untilText =
        unlockTimeStr && typeof _uiGetMessage === "function"
          ? _uiGetMessage("dn_locked_until", { time: unlockTimeStr }).title
          : lockMsg.body;

      actionHolder.replaceChildren();
      const lockedWrap = document.createElement("div");
      lockedWrap.className = "locked";
      const lockedSubmit = document.createElement("button");
      lockedSubmit.type = "submit";
      lockedSubmit.className = "btn";
      lockedSubmit.textContent = loginMsg.button || "Đăng nhập";
      const whyEl = document.createElement("span");
      whyEl.className = "locked-why";
      if (typeof _uiBindLockedButton === "function") {
        _uiBindLockedButton(lockedSubmit, whyEl, untilText);
      } else {
        lockedSubmit.disabled = true;
        whyEl.textContent = untilText;
      }
      lockedWrap.appendChild(lockedSubmit);
      lockedWrap.appendChild(whyEl);
      actionHolder.appendChild(lockedWrap);

      if (lockedUntil) {
        const msLeft = new Date(lockedUntil).getTime() - Date.now();
        if (!Number.isNaN(msLeft) && msLeft > 0) {
          _loginUnlockTimer = setTimeout(() => {
            _loginUnlockTimer = null;
            if (
              gen === _loginRenderGen &&
              container.isConnected &&
              (typeof _uiGetRouteToken !== "function" || _uiGetRouteToken() === routeToken)
            ) {
              renderLoginScreen(container);
            }
          }, Math.min(msLeft + 500, 3600000));
        }
      }
    };

    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (isLockedOut || submitting) return;
      clearErrorBox();
      fPw.input.removeAttribute("aria-invalid");
      const pw = fPw.input.value;

      submitting = true;
      submitBtn.disabled = true;
      try {
        await callApi("/api/auth/login", {
          method: "POST",
          body: { password: pw },
          silentError: true,
        });
        _loginGoBack();
      } catch (err) {
        const code = (err && err.data && err.data.code) || (err && err.code) || "";
        if ((err && err.status === 429) || code === "dn_locked") {
          applyLockedView(err);
          return;
        }
        if ((err && err.status === 401) || code === "dn_wrong") {
          const wrongMsg =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("dn_wrong")
              : {
                  title: "Mật khẩu chưa đúng.",
                  body: "Nhập lại; sai 8 lần trong 10 phút thì app tạm khóa đăng nhập 10 phút.",
                };
          fPw.input.setAttribute("aria-invalid", "true");
          window.LandscapeDoor?.shake();
          showInlineFieldError(`${wrongMsg.title} ${wrongMsg.body || ""}`.trim());
          return;
        }
        if (typeof _uiShowInlineError === "function") {
          _uiShowInlineError(errorBox, err, "dn_error", null, {
            secretValues: [pw],
          });
        } else {
          showInlineFieldError(
            typeof _uiGetUserErrorText === "function"
              ? _uiGetUserErrorText(err, "dn_error")
              : (err && (err.detail || err.message)) || "Chưa đăng nhập được."
          );
        }
      } finally {
        submitting = false;
        if (!isLockedOut) {
          submitBtn.disabled = false;
        }
      }
    });

    setTimeout(() => fPw.input.focus(), 50);
  }

  window.LandscapeDoor?.show(wrap, kind);
}
