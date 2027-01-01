/* ==========================================================================
   demo.js — Chỉ có ở bản xem thử trên web. Trả lời thay máy chủ bằng dữ liệu
   chụp sẵn (demo_data.json), chặn mọi việc ghi và các màn không cho xem.
   ========================================================================== */

const _DEMO_HOME = "#/books/1";
const _DEMO_SOURCE_URL = "https://github.com/lephucduy2562/novelapp-vn";
const _DEMO_READ_ONLY_TEXT = "Đây là bản xem thử nên không lưu được và không gọi AI.";
const _DEMO_MISSING_TEXT = "Bản xem thử không có phần này.";
const _DEMO_HIDDEN_ROUTE_RE =
  /^#\/(login|settings|tools|start|quick_chat|book_setup|books\/new|shelf\/trash|books\/\d+\/writing_steps|writing_runs|presets\/(ready|roles)$|presets$)/;
const _DEMO_HIDDEN_BUTTON_RE = /^(Tự tạo sách|Tạo sách cùng AI|Thùng rác \(\d+\)|Vai AI|Sẵn sàng.*|Xem AI sẽ nhận gì.*|Lần gọi AI.*)$/s;

const _demoRealFetch = window.fetch.bind(window);
const _demoAnswers = _demoRealFetch("demo_data.json").then((response) => response.json());

function _demoReply(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

window.fetch = async function demoFetch(url, options) {
  const method = ((options && options.method) || "GET").toUpperCase();
  if (method !== "GET") return _demoReply(403, { detail: _DEMO_READ_ONLY_TEXT, code: "demo" });
  const answers = await _demoAnswers;
  if (Object.hasOwn(answers, url)) return _demoReply(200, answers[url]);
  return _demoReply(404, { detail: _DEMO_MISSING_TEXT, code: "demo" });
};

function downloadDemoFile(url) {
  const link = document.createElement("a");
  link.href = url;
  link.setAttribute("download", "");
  link.click();
}

/** Đổi địa chỉ màn không cho xem trước khi app đọc tới. */
function _demoGuardRoute() {
  const hash = window.location.hash;
  if (!hash || hash === "#" || hash === "#/") {
    window.history.replaceState(null, "", _DEMO_HOME);
  } else if (_DEMO_HIDDEN_ROUTE_RE.test(hash)) {
    const isPresets = hash.startsWith("#/presets");
    window.history.replaceState(window.history.state, "", isPresets ? "#/presets/rules" : _DEMO_HOME);
    if (!isPresets && typeof showToast === "function") showToast(_DEMO_MISSING_TEXT);
  }
}

_demoGuardRoute();
window.addEventListener("hashchange", _demoGuardRoute);

/** Lỗi do bản xem thử trả về thì nói đúng lý do, không bảo tải lại trang. */
function _demoExplainErrors() {
  const resolveApiError = _uiResolveApiError;
  _uiResolveApiError = function _demoResolveApiError(errOrPayload, context) {
    const resolved = resolveApiError(errOrPayload, context);
    const payload = (errOrPayload && errOrPayload.data) || errOrPayload;
    if (!payload || payload.code !== "demo") return resolved;
    return { ...resolved, title: payload.detail, body: "", button: null, action: null, technical: "" };
  };
}

function _demoHideButtons() {
  for (const button of document.querySelectorAll("#app-root button, #ui-menu button")) {
    if (_DEMO_HIDDEN_BUTTON_RE.test(button.textContent.trim())) button.hidden = true;
  }
}

function _demoShowBar() {
  const bar = document.createElement("div");
  bar.className = "demo-bar";
  const text = document.createElement("span");
  text.textContent = "Bản xem thử: không lưu, không gọi AI.";
  const link = document.createElement("a");
  link.href = _DEMO_SOURCE_URL;
  link.target = "_blank";
  link.rel = "noopener";
  link.textContent = "Mã nguồn và cách cài";
  const closeButton = document.createElement("button");
  closeButton.type = "button";
  closeButton.className = "btn btn-icon btn-sm";
  closeButton.setAttribute("aria-label", "Ẩn dải báo bản xem thử");
  closeButton.append(_uiCreateIcon("i-x", "ic ic-sm"));
  closeButton.addEventListener("click", () => bar.remove());
  bar.append(text, link, closeButton);
  document.body.append(bar);
}

window.addEventListener("DOMContentLoaded", () => {
  _demoExplainErrors();
  _demoShowBar();
  new MutationObserver(_demoHideButtons).observe(document.getElementById("app-shell").parentNode, {
    childList: true,
    subtree: true,
  });
});
