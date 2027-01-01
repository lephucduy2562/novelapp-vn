/* ==========================================================================
   app.js — Khởi động ứng dụng, chuyển màn bằng dấu #, phông và tiện ích chung
   ========================================================================== */

let _currentHash = "";
// Màn đứng trước khi mở trang đọc, để nút quay lại ở trang đọc về đúng chỗ đó.
let _readerBackHash = "";
let _beforeLeaveGuard = null;
let _suppressHashChange = false;
let _suppressedHash = null;
let _isRenderingRoute = false;
let _hasPendingRoute = false;
let _pendingRouteHash = null;
let _themeMediaQueryBound = false;
let _hasRenderedInitialScreen = false;
let _routeRenderToken = 0;
const _bookChangeCleanups = new Set();

function _uiGetRouteToken() {
  return _routeRenderToken;
}

function _uiRegisterBookChangeCleanup(fn) {
  if (typeof fn === "function") {
    _bookChangeCleanups.add(fn);
  }
}

function _uiNotifyBookChanged(bookId) {
  for (const fn of Array.from(_bookChangeCleanups)) {
    try {
      fn(bookId);
    } catch (_err) {
      // Bỏ qua lỗi dọn dẹp cục bộ khi đổi sách
    }
  }
}

/**
 * Kiểm tra người dùng và hệ điều hành có cho phép chạy hiệu ứng chuyển động hay không.
 */
function _isMotionEnabled() {
  const rootEl = document.documentElement;
  if (rootEl.getAttribute("data-motion") !== "on") return false;
  if (
    window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  ) {
    return false;
  }
  return true;
}

/**
 * Danh sách phông hiện cho người dùng (theo DESIGN.md §3.3).
 */
const APP_THEMES = [
  { id: "system", label: "Theo máy" },
  { id: "light", label: "Giấy dó" },
  { id: "dark", label: "Sơn mài" },
];

/**
 * Đăng ký hàm kiểm tra trước khi rời màn hình hiện tại (ví dụ trình soạn chưa lưu).
 */
function setBeforeLeaveGuard(guardFn) {
  _beforeLeaveGuard = guardFn;
}

/**
 * Định dạng chuỗi ISO thời gian sang kiểu Việt: dd/mm/yyyy hh:mm.
 */
function formatDateTimeVi(isoStr) {
  if (!isoStr) return "";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return String(isoStr);
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/**
 * Định dạng chuỗi ISO thời gian sang kiểu Việt chỉ ngày: dd/mm/yyyy.
 */
function formatDateVi(isoStr) {
  const full = formatDateTimeVi(isoStr);
  return full ? full.split(" ")[0] : "";
}

/**
 * Định dạng chuỗi ISO hoặc đối tượng Date sang hh:mm.
 */
function formatTimeVi(dateOrIso) {
  const d = dateOrIso instanceof Date ? dateOrIso : new Date(dateOrIso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/**
 * Đếm từ giống máy chủ: số cụm không khoảng trắng có chứa chữ hoặc số.
 */
function countWordsVi(text) {
  if (!text) return 0;
  const tokens = text.match(/\S+/g);
  if (!tokens) return 0;
  const wordRegex = /[\p{L}\p{N}]/u;
  let count = 0;
  for (const token of tokens) {
    if (wordRegex.test(token)) {
      count += 1;
    }
  }
  return count;
}

/**
 * Chuẩn hóa lựa chọn phông về "system" | "light" | "dark" (chuyển giá trị cũ nếu có).
 */
function _normalizeAppTheme(choice) {
  if (choice === "sage") return "light";
  if (choice === "indigo") return "dark";
  if (choice === "light" || choice === "dark" || choice === "system") {
    return choice;
  }
  return "system";
}

/**
 * Trả về phông đang áp ("light" hoặc "dark") cho một lựa chọn phông.
 */
function resolveAppTheme(choice) {
  const normalized = _normalizeAppTheme(choice);
  if (normalized === "light" || normalized === "dark") {
    return normalized;
  }
  if (
    window.matchMedia &&
    window.matchMedia("(prefers-color-scheme: dark)").matches
  ) {
    return "dark";
  }
  return "light";
}

/**
 * Đọc lựa chọn phông đã lưu trong trình duyệt. Thiếu hoặc lạ -> "system".
 */
function getAppTheme() {
  try {
    const saved = localStorage.getItem("novelapp_theme");
    return _normalizeAppTheme(saved);
  } catch (e) {
    // Bỏ qua nếu trình duyệt chặn localStorage
  }
  return "system";
}

/**
 * Lưu lựa chọn phông và gán phông đang áp lên thuộc tính data-theme của <html>.
 * Người dùng chủ động đổi (originCoords khác null) thì ngày đêm trên tranh quay nửa vòng;
 * màn không có tranh thì phông mới loang tròn ra từ nút bấm.
 */
function setAppTheme(choice, originCoords = null) {
  const validTheme = _normalizeAppTheme(choice);
  const nextApplied = resolveAppTheme(validTheme);
  const rootEl = document.documentElement;
  const prevApplied = rootEl.getAttribute("data-theme");
  try {
    localStorage.setItem("novelapp_theme", validTheme);
  } catch (e) {
    // Bỏ qua nếu không lưu được
  }

  if (originCoords !== null && nextApplied !== prevApplied && window.LandscapeView?.isShown()) {
    window.LandscapeView.turnTheme(nextApplied, () => rootEl.setAttribute("data-theme", nextApplied));
    return validTheme;
  }

  if (
    originCoords !== null &&
    prevApplied &&
    nextApplied !== prevApplied &&
    typeof document.startViewTransition === "function" &&
    _isMotionEnabled()
  ) {
    if (
      typeof originCoords.x === "number" &&
      typeof originCoords.y === "number"
    ) {
      rootEl.style.setProperty("--vx", `${originCoords.x}px`);
      rootEl.style.setProperty("--vy", `${originCoords.y}px`);
    } else {
      rootEl.style.removeProperty("--vx");
      rootEl.style.removeProperty("--vy");
    }
    rootEl.classList.add("theme-switching");
    const transition = document.startViewTransition(() => {
      rootEl.setAttribute("data-theme", nextApplied);
    });
    if (transition && transition.ready) {
      transition.ready.catch(() => {});
    }
    (transition && transition.finished
      ? transition.finished
      : Promise.resolve()
    )
      .catch(() => {})
      .finally(() => {
        rootEl.classList.remove("theme-switching");
      });
    return validTheme;
  }

  rootEl.setAttribute("data-theme", nextApplied);
  return validTheme;
}

/**
 * Đọc và lưu trạng thái công tắc Hiệu ứng chuyển động ("on" hoặc "off").
 */
function getAppMotion() {
  try {
    const saved = localStorage.getItem("novelapp_motion");
    return saved === "off" ? "off" : "on";
  } catch (e) {
    // Bỏ qua nếu trình duyệt chặn localStorage
  }
  return "on";
}

function setAppMotion(value) {
  const validMotion = value === "off" ? "off" : "on";
  document.documentElement.setAttribute("data-motion", validMotion);
  try {
    localStorage.setItem("novelapp_motion", validMotion);
  } catch (e) {
    // Bỏ qua nếu không lưu được
  }
  return validMotion;
}

/**
 * Đăng ký một lần bộ nghe đổi sáng/tối của hệ điều hành khi chọn "Theo máy".
 */
function _bindSystemThemeListener() {
  if (_themeMediaQueryBound || !window.matchMedia) return;
  _themeMediaQueryBound = true;
  const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
  const onSystemThemeChange = () => {
    if (getAppTheme() === "system") {
      document.documentElement.setAttribute(
        "data-theme",
        resolveAppTheme("system")
      );
    }
  };
  if (typeof mediaQuery.addEventListener === "function") {
    mediaQuery.addEventListener("change", onSystemThemeChange);
  } else if (typeof mediaQuery.addListener === "function") {
    mediaQuery.addListener(onSystemThemeChange);
  }
}

/**
 * Đọc và lưu cỡ chữ trang đọc (15-24, bước 1, mặc định 18).
 */
const _READER_LINE_HEIGHT_VALUES = {
  tight: 1.6,
  normal: 1.8,
  loose: 2.0,
};
const _READER_WIDTH_VALUES = {
  narrow: 640,
  medium: 760,
  wide: 900,
};

function getReaderFontSize() {
  try {
    const raw = localStorage.getItem("novelapp_reader_font_size");
    if (raw !== null) {
      const parsed = parseInt(raw, 10);
      if (!Number.isNaN(parsed) && parsed >= 15 && parsed <= 24) {
        return parsed;
      }
    }
  } catch (e) {
    // Bỏ qua nếu không đọc được
  }
  return 18;
}

function setReaderFontSize(sizePx) {
  const num = Number(sizePx);
  const clamped = Number.isFinite(num) ? Math.max(15, Math.min(24, Math.round(num))) : 18;
  try {
    localStorage.setItem("novelapp_reader_font_size", String(clamped));
  } catch (e) {
    // Bỏ qua nếu không lưu được
  }
  _applyReaderTypography();
  return clamped;
}

function _getReaderLineHeight() {
  try {
    const raw = localStorage.getItem("novelapp_reader_line_height");
    if (raw && Object.prototype.hasOwnProperty.call(_READER_LINE_HEIGHT_VALUES, raw)) {
      return raw;
    }
  } catch (_e) {
    // Bỏ qua
  }
  return "normal";
}

function _setReaderLineHeight(key) {
  const safeKey =
    key && Object.prototype.hasOwnProperty.call(_READER_LINE_HEIGHT_VALUES, key)
      ? key
      : "normal";
  try {
    localStorage.setItem("novelapp_reader_line_height", safeKey);
  } catch (_e) {
    // Bỏ qua
  }
  _applyReaderTypography();
  return safeKey;
}

function _getReaderWidth() {
  try {
    const raw = localStorage.getItem("novelapp_reader_width");
    if (raw && Object.prototype.hasOwnProperty.call(_READER_WIDTH_VALUES, raw)) {
      return raw;
    }
  } catch (_e) {
    // Bỏ qua
  }
  return "medium";
}

function _setReaderWidth(key) {
  const safeKey =
    key && Object.prototype.hasOwnProperty.call(_READER_WIDTH_VALUES, key)
      ? key
      : "medium";
  try {
    localStorage.setItem("novelapp_reader_width", safeKey);
  } catch (_e) {
    // Bỏ qua
  }
  _applyReaderTypography();
  return safeKey;
}

function _applyReaderTypography() {
  const rootStyle = document.documentElement && document.documentElement.style;
  if (!rootStyle || typeof rootStyle.setProperty !== "function") return;
  const sizePx = getReaderFontSize();
  const lhKey = _getReaderLineHeight();
  const wKey = _getReaderWidth();
  const lhVal = _READER_LINE_HEIGHT_VALUES[lhKey] || 1.8;
  const wVal = _READER_WIDTH_VALUES[wKey] || 760;
  rootStyle.setProperty("--reader-font-size", `${sizePx}px`);
  rootStyle.setProperty("--rd-size", `${sizePx}px`);
  rootStyle.setProperty("--rd-lh", String(lhVal));
  rootStyle.setProperty("--rd-w", `${wVal}px`);
}

function _uiPlaceFloatbar(el, rect, topLimit = 0) {
  if (!el || !rect) return;
  const width = Number(rect.width || 0);
  if (width <= 0) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  const w = el.offsetWidth || 220;
  const h = el.offsetHeight || 38;
  const vw =
    (document.documentElement && document.documentElement.clientWidth) ||
    window.innerWidth ||
    1200;
  const left = Math.max(12, Math.min(rect.left + width / 2 - w / 2, vw - w - 12));
  const above = rect.top - h - 8;
  const top = above < topLimit ? rect.bottom + 8 : Math.max(8, above);
  el.style.left = `${Math.round(left)}px`;
  el.style.top = `${Math.round(top)}px`;
}

async function _findNextChapterWaitingOutline(bookId, currentChapterNumber, overview = null) {
  let ov = overview;
  if (!ov && bookId !== null && bookId !== undefined && typeof callApi === "function") {
    try {
      ov = await callApi(`/api/books/${bookId}/overview`, { silentError: true });
    } catch (_e) {
      ov = null;
    }
  }
  if (!ov || !Array.isArray(ov.chapters)) return null;
  const curNum = Number(currentChapterNumber);
  if (!Number.isFinite(curNum)) return null;
  const nextChapters = ov.chapters
    .filter((c) => c && Number(c.number) > curNum)
    .sort((a, b) => Number(a.number) - Number(b.number));
  const immediateNext = nextChapters.length > 0 ? nextChapters[0] : null;
  if (!immediateNext) return null;
  const isWaiting =
    immediateNext.status_label === "wait" ||
    (immediateNext.writing_run &&
      immediateNext.writing_run.status === "awaiting_outline_approval");
  return isWaiting ? immediateNext : null;
}

function _appendRewriteNextOutlineNotice(bodyNode, currentChapterNumber, nextChapter) {
  if (!bodyNode || !nextChapter) return null;
  const msg =
    typeof _uiGetMessage === "function"
      ? _uiGetMessage("run_rewrite_next_outline", {
          n: currentChapterNumber,
          next: nextChapter.number,
        })
      : {
          title: `Dàn ý chương ${nextChapter.number} đang chờ bạn duyệt.`,
          body: `Dàn ý ấy lập theo chữ hiện tại của chương ${currentChapterNumber}. Viết lại chương ${currentChapterNumber} xong, bạn nên lập lại dàn ý chương ${nextChapter.number} cho khớp.`,
        };
  const noticeEl =
    typeof _uiRenderMessage === "function"
      ? _uiRenderMessage({ kind: "warn", title: msg.title, body: msg.body })
      : null;
  if (noticeEl) {
    noticeEl.setAttribute("data-rewrite-next-outline", String(nextChapter.number));
    bodyNode.appendChild(noticeEl);
  }
  return noticeEl;
}

function _readCurrentBookId() {
  if (typeof getCurrentBookId === "function") {
    try {
      const id = getCurrentBookId();
      if (id !== null && id !== undefined && id !== "") return Number(id);
    } catch (_e) {
      // Dự phòng đọc localStorage
    }
  }
  try {
    const raw = localStorage.getItem("novelapp_current_book_id");
    if (raw) {
      const parsed = parseInt(raw, 10);
      if (!Number.isNaN(parsed) && parsed > 0) return parsed;
    }
  } catch (_e) {
    // Bỏ qua nếu trình duyệt chặn localStorage
  }
  return null;
}

function _writeCurrentBookId(bookId) {
  const numId = bookId ? parseInt(bookId, 10) : null;
  const validId = numId && !Number.isNaN(numId) && numId > 0 ? numId : null;
  if (typeof setCurrentBookId === "function") {
    try {
      setCurrentBookId(validId);
      return validId;
    } catch (_e) {
      // Dự phòng ghi localStorage
    }
  }
  try {
    if (validId) {
      localStorage.setItem("novelapp_current_book_id", String(validId));
    } else {
      localStorage.removeItem("novelapp_current_book_id");
    }
  } catch (_e) {
    // Bỏ qua nếu không lưu được
  }
  return validId;
}

function _readLastChapterId(bookId) {
  if (!bookId) return null;
  try {
    const raw = localStorage.getItem(`novelapp_last_chapter_${bookId}`);
    if (raw) {
      const parsed = parseInt(raw, 10);
      if (!Number.isNaN(parsed) && parsed > 0) return parsed;
    }
  } catch (_e) {
    // Bỏ qua
  }
  return null;
}

function _writeLastChapterId(bookId, chapterId) {
  if (!bookId || !chapterId) return;
  try {
    localStorage.setItem(`novelapp_last_chapter_${bookId}`, String(chapterId));
  } catch (_e) {
    // Bỏ qua
  }
}

function _getRailCollapsePref(isWriting) {
  const key = isWriting ? "novelapp_rail_writing" : "novelapp_rail";
  try {
    const saved = localStorage.getItem(key);
    if (saved === "mini" || saved === "full") return saved;
  } catch (_e) {
    // Bỏ qua
  }
  return isWriting ? "mini" : "full";
}

function _setRailCollapsePref(isWriting, pref) {
  const key = isWriting ? "novelapp_rail_writing" : "novelapp_rail";
  const val = pref === "mini" ? "mini" : "full";
  try {
    localStorage.setItem(key, val);
  } catch (_e) {
    // Bỏ qua
  }
  return val;
}

let _currentRailMode = "global";
let _lastRailBookOverview = null;

function _applyRailCollapsedState(isMini) {
  const shell = document.getElementById("app-shell");
  if (shell) {
    if (isMini) {
      shell.setAttribute("data-rail", "mini");
    } else {
      shell.removeAttribute("data-rail");
    }
  }
  const btn = document.getElementById("btn-rail-mini");
  const labelEl = document.getElementById("rail-mini-t");
  if (labelEl) labelEl.textContent = _uiGetMessage(isMini ? "nav_expand" : "nav_collapse").title;
  if (btn) btn.setAttribute("aria-expanded", String(!isMini));
}

/**
 * Bề rộng thanh bên (DESIGN §2.2): ngoài sách và cửa sổ dưới 1180 px chỉ còn biểu tượng;
 * trong sách theo lựa chọn đã nhớ. Dưới 760 px thanh là ngăn kéo nên luôn có tên mục.
 */
function _syncRailWidth() {
  const width = window.innerWidth || 1280;
  const isDrawer = width < 760;
  const canChoose = _isRailInBook() && width >= 1180;
  const pref = _getRailCollapsePref(_isWritingRouteHash(window.location.hash));
  _applyRailCollapsedState(!isDrawer && (!canChoose || pref === "mini"));
  const btn = document.getElementById("btn-rail-mini");
  if (btn) btn.hidden = !canChoose;
}

function _syncRailThemeButton() {
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const text = _uiGetMessage(isDark ? "nav_theme_day" : "nav_theme_night");
  const btn = document.getElementById("btn-rail-theme");
  const labelEl = document.getElementById("rail-theme-t");
  if (labelEl) labelEl.textContent = text.title;
  if (btn) btn.setAttribute("aria-label", text.body);
}

function _isRailInBook() {
  return _currentRailMode === "book" && Boolean(_readCurrentBookId());
}

/** Ghi vào mục lịch sử đang đứng là đang ở phần của sách hay phần chung, để Lùi và F5 về đúng chỗ. */
function _rememberRailMode() {
  window.history.replaceState({ railMode: _currentRailMode }, "", window.location.hash);
}

function _setRailMode(mode) {
  _currentRailMode = mode === "book" ? "book" : "global";
  const navBook = document.getElementById("nav-book");
  const navGlobal = document.getElementById("nav-global");
  const activeBookId = _readCurrentBookId();
  const showBook = _isRailInBook();
  const bookHead = document.getElementById("nav-book-head");
  if (bookHead) bookHead.hidden = !showBook;
  if (navBook) navBook.hidden = !showBook;
  if (navGlobal) navGlobal.hidden = showBook;

  const reopenBtn = document.getElementById("btn-nav-reopen");
  const reopenSep = document.getElementById("nav-reopen-sep");
  const reopenLbl = document.getElementById("nav-reopen-label");
  if (reopenBtn && reopenSep && reopenLbl) {
    const canReopen = Boolean(activeBookId);
    reopenBtn.hidden = !canReopen;
    reopenSep.hidden = !canReopen;
    if (canReopen) {
      const bookTitle =
        (_lastRailBookOverview &&
          _lastRailBookOverview.book &&
          _lastRailBookOverview.book.id === activeBookId &&
          _lastRailBookOverview.book.title) ||
        "";
      reopenLbl.textContent = bookTitle ? `Mở lại: ${bookTitle}` : "Mở lại sách đang mở";
    }
  }
}

function _updateRailBadgesFromOverview(overviewData) {
  if (!overviewData || typeof overviewData !== "object") return;
  _lastRailBookOverview = overviewData;
  window.LandscapeStrip?.setBook(overviewData);
  const book = overviewData.book || {};
  const titleEl = document.getElementById("nav-book-title");
  if (titleEl) {
    titleEl.textContent = book.title || "";
    titleEl.title = book.title || "";
  }

  const charCount = Number(overviewData.character_proposal_count || 0);
  const checkCount = Number(overviewData.check_work_count || 0);

  const setBadge = (el, n, text, visible = n) => {
    if (!el) return;
    el.replaceChildren();
    el.hidden = !(n > 0);
    if (el.hidden) return;
    if (visible) el.appendChild(document.createTextNode(String(visible)));
    const sr = document.createElement("span");
    sr.className = "sr";
    sr.textContent = ` ${text}`;
    el.appendChild(sr);
  };
  // Đề xuất về nhân vật đã nằm trong số của Kiểm tra, nên Nhân vật chỉ có một chấm (DESIGN §2.2)
  const dotText = _uiGetMessage("nav_char_dot", { k: charCount }).title;
  const dotEl = document.getElementById("nav-badge-char");
  setBadge(dotEl, charCount, dotText, "");
  if (dotEl) dotEl.title = dotText;
  setBadge(document.getElementById("nav-badge-check"), checkCount, "việc cần xem");
  setBadge(document.getElementById("mbar-count"), checkCount, "việc cần xem");

  const reopenLbl = document.getElementById("nav-reopen-label");
  if (reopenLbl) {
    reopenLbl.textContent = book.title ? `Mở lại: ${book.title}` : "Mở lại sách đang mở";
  }
}

let _railOverviewFetchToken = 0;
async function _refreshBookRailOverview(bookId, overviewDataOptional = null) {
  const targetId = bookId ? parseInt(bookId, 10) : _readCurrentBookId();
  if (!targetId) {
    _lastRailBookOverview = null;
    _setRailMode("global");
    return null;
  }
  if (overviewDataOptional && typeof overviewDataOptional === "object") {
    _updateRailBadgesFromOverview(overviewDataOptional);
    return overviewDataOptional;
  }
  const token = ++_railOverviewFetchToken;
  try {
    const data = await callApi(`/api/books/${targetId}/overview`, { silentError: true });
    if (token !== _railOverviewFetchToken) return null;
    if (data && data.book && data.book.id === targetId) {
      _updateRailBadgesFromOverview(data);
      return data;
    }
  } catch (_e) {
    // Không chặn điều hướng nếu lấy tóm tắt thanh bên lỗi
  }
  return null;
}

function _isWritingRouteHash(hash) {
  return /^#\/chapters\/\d+\/(edit(\/finding\/\d+)?|read)$/.test(String(hash || ""));
}

function _isGlobalOnlyRouteHash(hash) {
  return (
    hash === "#/shelf" ||
    hash === "#/shelf/trash" ||
    hash === "#/books/new" ||
    hash === "#/start" ||
    _BOOK_SETUP_ROUTE.test(hash) ||
    hash === "#/tools"
  );
}

function _isPresetsRouteHash(hash) {
  return /^#\/presets(?:\/(?:ready|style|roles|rules|avoid))?$/.test(hash);
}

function _getActiveNavKeyFromHash(hash) {
  if (
    hash === "#/shelf" ||
    hash === "#/shelf/trash" ||
    hash === "#/books/new" ||
    hash === "#/start" ||
    _BOOK_SETUP_ROUTE.test(hash)
  ) {
    return "shelf";
  }
  if (hash === "#/tools") return "tools";
  if (_isPresetsRouteHash(hash)) {
    return _currentRailMode === "book" ? "presets_book" : "presets_global";
  }
  if (hash === "#/settings") {
    return _currentRailMode === "book" ? "settings_book" : "settings_global";
  }
  if (/^#\/books\/\d+$/.test(hash)) return "overview";
  if (/^#\/books\/\d+\/writing_steps(?:\/\d+)?$/.test(hash)) return "ai_calls";
  if (/^#\/chapters\/\d+\/(edit|read)$/.test(hash)) return "write";
  if (/^#\/chapters\/\d+\/findings(?:\/|$)/.test(hash)) return "findings";
  if (/^#\/world\/characters(?:\/|$)/.test(hash)) return "characters";
  if (hash === "#/world/plot_ledger" || hash === "#/world/plot_units" || hash === "#/world/plot_threads" || hash === "#/world/foreshadows" || hash === "#/world/story_facts") {
    return "plot_ledger";
  }
  if (hash === "#/world/story_events") return "story_events";
  if (hash === "#/world" || hash.startsWith("#/world/")) return "world";
  return "";
}

function _closeMobileDrawers() {
  const selectors = [".c-list.is-open", ".toc.is-open", ".side.is-open", ".app-nav.is-open"];
  for (const sel of selectors) {
    document.querySelectorAll(sel).forEach((el) => el.classList.remove("is-open"));
  }
  _uiSyncScrim();
}

let _hasTopbar = false;

function _syncNarrowNote() {
  const note = document.getElementById("narrow-note");
  const textEl = document.getElementById("narrow-note-text");
  const btnEl = document.getElementById("btn-narrow-ok");
  if (!note) return;
  let dismissed = false;
  try {
    dismissed = localStorage.getItem("novelapp_narrow_note_dismissed") === "1";
  } catch (_e) {
    dismissed = false;
  }
  if (textEl && typeof _uiGetMessage === "function") {
    const msg = _uiGetMessage("narrow_note");
    if (msg && msg.title) textEl.textContent = msg.title;
    if (btnEl && msg && msg.button) btnEl.textContent = msg.button;
  }
  const isNarrow =
    typeof window !== "undefined" &&
    typeof window.innerWidth === "number" &&
    window.innerWidth > 0 &&
    window.innerWidth < 760;
  // Đăng nhập và cảnh AI viết chiếm cả cửa sổ, không có chỗ cho lời nhắc
  note.hidden = dismissed || !isNarrow || !_hasTopbar;
}

/**
 * Điều hướng mục "Viết" ở thanh bên theo sách đang mở:
 * mở chương viết gần nhất của sách, rồi fallback chương có chữ mới nhất -> chương mới nhất -> Tổng quan.
 */
async function _navigateToWriteForCurrentBook() {
  const bookId = _readCurrentBookId();
  if (!bookId) {
    navigateTo("#/shelf");
    return;
  }
  let overview =
    _lastRailBookOverview && _lastRailBookOverview.book && _lastRailBookOverview.book.id === bookId
      ? _lastRailBookOverview
      : null;
  if (!overview) {
    overview = await _refreshBookRailOverview(bookId);
  }
  const chapters =
    overview && Array.isArray(overview.chapters) ? overview.chapters : [];
  const lastId = _readLastChapterId(bookId);
  if (lastId && chapters.some((c) => Number(c.id) === Number(lastId))) {
    navigateTo(`#/chapters/${lastId}/edit`);
    return;
  }
  const written = chapters
    .filter((c) => Number(c.word_count || 0) > 0)
    .sort((a, b) => Number(b.number || b.chapter_number || 0) - Number(a.number || a.chapter_number || 0));
  if (written.length > 0) {
    navigateTo(`#/chapters/${written[0].id}/edit`);
    return;
  }
  const byNum = chapters
    .slice()
    .sort((a, b) => Number(b.number || b.chapter_number || 0) - Number(a.number || a.chapter_number || 0));
  if (byNum.length > 0) {
    navigateTo(`#/chapters/${byNum[0].id}/edit`);
    return;
  }
  navigateTo(`#/books/${bookId}`);
}

/**
 * Điều hướng mục "Kiểm tra" ở thanh bên: mở findings của chương cần xem đầu tiên hoặc chương mới nhất.
 */
async function _navigateToFindingsForCurrentBook() {
  const bookId = _readCurrentBookId();
  if (!bookId) {
    navigateTo("#/shelf");
    return;
  }
  let overview =
    _lastRailBookOverview && _lastRailBookOverview.book && _lastRailBookOverview.book.id === bookId
      ? _lastRailBookOverview
      : null;
  if (!overview) {
    overview = await _refreshBookRailOverview(bookId);
  }
  const chapters =
    overview && Array.isArray(overview.chapters) ? overview.chapters : [];
  const withWork = chapters
    .filter((c) => Number(c.work_count || 0) > 0)
    .sort((a, b) => Number(b.number || b.chapter_number || 0) - Number(a.number || a.chapter_number || 0));
  if (withWork.length > 0) {
    navigateTo(`#/chapters/${withWork[0].id}/findings`);
    return;
  }
  const withText = chapters
    .filter((c) => Number(c.word_count || 0) > 0)
    .sort((a, b) => Number(b.number || b.chapter_number || 0) - Number(a.number || a.chapter_number || 0));
  if (withText.length > 0) {
    navigateTo(`#/chapters/${withText[0].id}/findings`);
    return;
  }
  if (chapters.length > 0) {
    navigateTo(`#/chapters/${chapters[chapters.length - 1].id}/findings`);
    return;
  }
  navigateTo(`#/books/${bookId}`);
}

const _APP_TAB_TITLE = document.title;

/**
 * Cập nhật thanh phần bên trái và dòng tiêu đề đầu vùng nội dung.
 */
function updateTopbar({ visible = true, title = "", backHash = null }) {
  const nav = document.getElementById("app-nav");
  const pageHeader = document.getElementById("page-header");
  const titleEl = document.getElementById("page-title");
  const backBtn = document.getElementById("btn-back");
  const contentArea = document.getElementById("content-area");
  const appRoot = document.getElementById("app-root");
  const mbar = document.getElementById("mbar");
  const mbarTitle = document.getElementById("mbar-title");

  const hash = window.location.hash || "#/shelf";
  const isEditor = /^#\/chapters\/\d+\/edit(?:\/finding\/\d+)?$/.test(hash);
  const isReader = /^#\/chapters\/\d+\/read$/.test(hash);
  const isWorld = hash === "#/world" || hash.startsWith("#/world/");
  const isBookOverview = /^#\/books\/(\d+)$/.test(hash);
  const isBookAiCalls = /^#\/books\/(\d+)\/writing_steps(?:\/\d+)?$/.test(hash);
  const isWriting = isEditor || isReader;
  const isFindings = /^#\/chapters\/\d+\/findings(?:\/|$)/.test(hash);

  // Ghi nhận book_id từ đường dẫn Tổng quan sách hoặc Lần gọi AI
  const bookMatch = hash.match(/^#\/books\/(\d+)(?:\/writing_steps(?:\/\d+)?)?$/);
  if (bookMatch) {
    _writeCurrentBookId(parseInt(bookMatch[1], 10));
  }

  // Thẻ trình duyệt ghi tên chương đang viết
  document.title = visible && isEditor && title ? `${title} | NovelApp-VN` : _APP_TAB_TITLE;

  // Khi vào màn khác ngoài trang viết, tắt focus mode (không lưu)
  const shell = document.getElementById("app-shell");
  if (shell && !isEditor && shell.getAttribute("data-focus") === "on") {
    shell.removeAttribute("data-focus");
  }

  if (nav) {
    if (!visible) {
      nav.classList.add("hidden");
      if (mbar) mbar.classList.add("hidden");
    } else {
      nav.classList.remove("hidden");
      if (mbar) mbar.classList.remove("hidden");
      if (mbarTitle) {
        mbarTitle.textContent = title || "NovelApp";
      }

      if (_isGlobalOnlyRouteHash(hash)) {
        _setRailMode("global");
      } else if (isBookOverview || isBookAiCalls || isWriting || isFindings || isWorld) {
        _setRailMode("book");
      } else if (_isPresetsRouteHash(hash) || hash === "#/settings") {
        // Giữ chế độ thanh bên hiện tại (theo sách nếu có sách đang mở từ màn sách)
        _setRailMode(_readCurrentBookId() ? _currentRailMode : "global");
      }

      _syncRailWidth();

      const activeKey = _getActiveNavKeyFromHash(hash);
      const items = nav.querySelectorAll(".nav-item[data-nav-key]");
      for (const item of items) {
        const isCurrent = item.getAttribute("data-nav-key") === activeKey;
        item.classList.toggle("active", isCurrent);
        if (isCurrent) {
          item.setAttribute("aria-current", "page");
        } else {
          item.removeAttribute("aria-current");
        }
      }

      const activeBookId = _readCurrentBookId();
      if (
        activeBookId &&
        _currentRailMode === "book" &&
        (!_lastRailBookOverview ||
          !_lastRailBookOverview.book ||
          _lastRailBookOverview.book.id !== activeBookId) &&
        !isBookOverview
      ) {
        _refreshBookRailOverview(activeBookId);
      }
    }
  }

  _hasTopbar = visible;
  _syncNarrowNote();

  if (contentArea) {
    contentArea.classList.toggle("is-editor-mode", visible && isWriting);
    contentArea.classList.toggle("is-overview-mode", visible && isBookOverview);
    contentArea.classList.toggle("is-login-mode", !visible);
  }
  if (appRoot) {
    appRoot.classList.toggle("is-editor-root", visible && isWriting);
    appRoot.classList.toggle("is-overview-root", visible && isBookOverview);
    appRoot.classList.toggle("is-world-root", visible && isWorld);
  }
  window.LandscapeStrip?.setVisible(visible);

  if (!pageHeader || !titleEl || !backBtn) return;

  // Các màn này tự dựng đầu trang riêng.
  const isOwnHead =
    _isPresetsRouteHash(hash) ||
    hash === "#/settings" ||
    hash === "#/tools" ||
    hash === "#/shelf" ||
    hash === "#/shelf/trash" ||
    hash === "#/books/new" ||
    hash === "#/start" ||
    _BOOK_SETUP_ROUTE.test(hash);
  if (!visible || isWriting || isWorld || isBookOverview || isBookAiCalls || isFindings || isOwnHead) {
    pageHeader.classList.add("hidden");
    return;
  }

  pageHeader.classList.remove("hidden");
  titleEl.textContent = title;

  if (backHash) {
    backBtn.classList.remove("hidden");
    backBtn.onclick = () => {
      navigateTo(backHash);
    };
  } else {
    backBtn.classList.add("hidden");
    backBtn.onclick = null;
  }
}

/**
 * Thực hiện đăng xuất (hỏi bằng hộp thoại nếu màn hiện tại còn thay đổi chưa lưu).
 */
async function performLogout() {
  if (_beforeLeaveGuard) {
    const canLeave = await _beforeLeaveGuard();
    if (!canLeave) {
      return;
    }
  }
  _beforeLeaveGuard = null;
  if (typeof _shStopRunWatch === "function") _shStopRunWatch();
  try {
    await callApi("/api/auth/logout", { method: "POST" });
  } catch (e) {
    // Bỏ qua lỗi khi đăng xuất
  }
  _loginReturnHash = null;
  navigateTo("#/login");
}

let _lastModalTrigger = null;

/**
 * Đóng hộp thoại (modal) đang mở và trả tiêu điểm về nút đã mở.
 */
function closeModal(restoreFocus = true) {
  const modalRoot = document.getElementById("modal-root");
  const modalPanel = document.getElementById("modal-panel");
  const wasOpen = modalRoot && !modalRoot.classList.contains("hidden");
  if (modalRoot) modalRoot.classList.add("hidden");
  if (modalPanel) {
    modalPanel.classList.remove("modal-panel-wide");
    modalPanel.replaceChildren();
  }
  if (wasOpen && restoreFocus && _lastModalTrigger && document.contains(_lastModalTrigger)) {
    _lastModalTrigger.focus();
  }
  _lastModalTrigger = null;
}

/**
 * Mở hộp thoại (modal) với phần tử nội dung được truyền vào.
 */
function openModal(contentNode, options = {}) {
  const modalRoot = document.getElementById("modal-root");
  const modalPanel = document.getElementById("modal-panel");
  if (!modalRoot || !modalPanel) return;
  _lastModalTrigger =
    (options && options.trigger) || document.activeElement || null;
  modalPanel.classList.toggle("modal-panel-wide", Boolean(options && options.wide));
  modalPanel.replaceChildren(contentNode);
  modalRoot.classList.remove("hidden");
  if (!modalPanel.contains(document.activeElement)) {
    const firstFocusable = modalPanel.querySelector(
      "[data-autofocus], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex='-1'])"
    );
    if (firstFocusable && typeof firstFocusable.focus === "function") {
      firstFocusable.focus();
    }
  }
}

/**
 * Chuyển màn theo đường dẫn # (hỗ trợ kiểm tra thay đổi chưa lưu).
 */
function navigateTo(targetHash) {
  if (window.location.hash === targetHash) {
    handleRouteChange();
    return;
  }
  window.location.hash = targetHash;
}

function _replaceRouteHash(targetHash, opts = {}) {
  if (opts.railMode === "book" || opts.railMode === "global") {
    _setRailMode(opts.railMode);
  }
  if (window.history && typeof window.history.replaceState === "function") {
    window.history.replaceState(null, "", targetHash);
  } else if (window.location && typeof window.location.replace === "function") {
    window.location.replace(targetHash);
  } else if (window.location) {
    window.location.hash = targetHash;
  }
  _currentHash = "";
  return handleRouteChange();
}

/** Đổi địa chỉ của màn đang mở mà không dựng lại màn. */
function _syncRouteHash(hash) {
  window.history.replaceState(null, "", hash);
  _currentHash = hash;
}

const _BOOK_SETUP_ROUTE =
  /^#\/book_setup(?:\/(\d+)(?:\/(idea|direction|world|character|writing|opening))?)?$/;

function _isKnownRoute(hash) {
  return (
    hash === "#/login" ||
    hash === "#/shelf" ||
    hash === "#/shelf/trash" ||
    hash === "#/books/new" ||
    hash === "#/start" ||
    _BOOK_SETUP_ROUTE.test(hash) ||
    hash === "#/world" ||
    /^#\/world\/([a-z_]+)$/.test(hash) ||
    /^#\/world\/lore_entries\/(?:trash|\d+)$/.test(hash) ||
    hash.startsWith("#/world/characters/") ||
    _isPresetsRouteHash(hash) ||
    hash === "#/quick_chat" ||
    hash === "#/tools" ||
    hash === "#/settings" ||
    /^#\/books\/(\d+)$/.test(hash) ||
    /^#\/books\/(\d+)\/writing_steps(?:\/(\d+))?$/.test(hash) ||
    /^#\/chapters\/(\d+)\/edit(?:\/finding\/(\d+))?$/.test(hash) ||
    /^#\/chapters\/(\d+)\/read$/.test(hash) ||
    /^#\/writing_runs\/(\d+)\/live$/.test(hash) ||
    /^#\/chapters\/(\d+)\/findings(?:\/(findings|pending|ledger_changes|compare)(?:\/(\d+))?)?$/.test(hash)
  );
}

async function _renderMatchedRoute(root, hash) {
  if (hash === "#/login") {
    await renderLoginScreen(root);
    return;
  }

  if (hash === "#/shelf") {
    await renderShelfScreen(root, { trash: false });
    return;
  }

  if (hash === "#/shelf/trash") {
    await renderShelfScreen(root, { trash: true });
    return;
  }

  if (hash === "#/books/new") {
    await renderNewBookScreen(root);
    return;
  }

  if (hash === "#/start") {
    await renderStartScreen(root);
    return;
  }

  const setupMatch = hash.match(_BOOK_SETUP_ROUTE);
  if (setupMatch) {
    await renderBookSetupScreen(
      root,
      setupMatch[1] ? parseInt(setupMatch[1], 10) : null,
      setupMatch[2] || null
    );
    return;
  }

  if (hash === "#/world") {
    await renderWorldScreen(root, "setting_profile");
    return;
  }

  const loreMatch = hash.match(/^#\/world\/(lore_entries)(?:\/(trash|\d+))?$/);
  if (loreMatch) {
    await renderWorldScreen(root, "lore_entries", loreMatch[2] || null);
    return;
  }

  const worldMatch = hash.match(/^#\/world\/(characters)(?:\/.*)?$/) || hash.match(/^#\/world\/([a-z_]+)$/);
  if (worldMatch) {
    await renderWorldScreen(root, worldMatch[1]);
    return;
  }

  if (hash === "#/presets") {
    // Thay địa chỉ chứ không thêm mục lịch sử, để nút Lùi của trình duyệt không kẹt lại đây.
    const home = getCurrentBookId() !== null && _currentRailMode !== "global" ? "ready" : "style";
    window.history.replaceState(null, "", `#/presets/${home}`);
    _currentHash = `#/presets/${home}`;
    await renderPresetsScreen(root, home);
    return;
  }

  if (_isPresetsRouteHash(hash)) {
    await renderPresetsScreen(root, hash.slice("#/presets/".length));
    return;
  }

  if (hash === "#/quick_chat") {
    if (window.location.hash !== "#/shelf") {
      _suppressHashChange = true;
      _suppressedHash = "#/shelf";
      window.location.hash = "#/shelf";
    }
    _currentHash = "#/shelf";
    await renderShelfScreen(root);
    return;
  }

  if (hash === "#/tools") {
    await renderToolsScreen(root);
    return;
  }

  if (hash === "#/settings") {
    await renderSettingsScreen(root);
    return;
  }

  const bookMatch = hash.match(/^#\/books\/(\d+)$/);
  if (bookMatch) {
    await renderBookScreen(root, parseInt(bookMatch[1], 10));
    return;
  }

  const aiCallsMatch = hash.match(/^#\/books\/(\d+)\/writing_steps(?:\/(\d+))?$/);
  if (aiCallsMatch) {
    const aiBookId = parseInt(aiCallsMatch[1], 10);
    const aiChapterId = aiCallsMatch[2] ? parseInt(aiCallsMatch[2], 10) : null;
    if (typeof _saveCurrentBookId === "function") {
      _saveCurrentBookId(aiBookId);
    }
    _setRailMode("book");
    await renderBookAiCallsScreen(root, aiBookId, aiChapterId);
    return;
  }

  const editMatch = hash.match(/^#\/chapters\/(\d+)\/edit(?:\/finding\/(\d+))?$/);
  if (editMatch) {
    const chId = parseInt(editMatch[1], 10);
    const findingId = editMatch[2] ? parseInt(editMatch[2], 10) : null;
    await renderEditorScreen(root, chId, findingId ? { findingId } : undefined);
    return;
  }

  const readMatch = hash.match(/^#\/chapters\/(\d+)\/read$/);
  if (readMatch) {
    await renderReaderScreen(root, parseInt(readMatch[1], 10));
    return;
  }

  const liveMatch = hash.match(/^#\/writing_runs\/(\d+)\/live$/);
  if (liveMatch) {
    await renderWritingLiveScreen(root, parseInt(liveMatch[1], 10));
    return;
  }

  const findingsMatch = hash.match(
    /^#\/chapters\/(\d+)\/findings(?:\/(findings|pending|ledger_changes|compare)(?:\/(\d+))?)?$/
  );
  if (findingsMatch) {
    const chId = parseInt(findingsMatch[1], 10);
    const tabKey = findingsMatch[2] || "findings";
    const filterCharacterId =
      tabKey === "ledger_changes" && findingsMatch[3]
        ? parseInt(findingsMatch[3], 10)
        : null;
    if (findingsMatch[3] && tabKey !== "ledger_changes") {
      await renderFindingsScreen(root, chId, { tab: "findings", filterCharacterId: null });
      return;
    }
    if (
      root._findingsController &&
      root._findingsController.chapterId === chId &&
      typeof root._findingsController.setTab === "function" &&
      root.querySelector &&
      root.querySelector(".kt-body")
    ) {
      root._findingsController.setTab(tabKey, filterCharacterId);
      return;
    }
    await renderFindingsScreen(root, chId, { tab: tabKey, filterCharacterId });
  }
}

/**
 * Phân tích hash và hiển thị màn hình tương ứng (chỉ một lần dựng tại một thời điểm).
 */
async function handleRouteChange() {
  const rawHash = window.location.hash || "";
  if (_isRenderingRoute) {
    _pendingRouteHash = rawHash;
    _hasPendingRoute = true;
    return;
  }

  _isRenderingRoute = true;
  try {
    let targetRawHash = rawHash;
    while (true) {
      let newHash = targetRawHash;
      if (!targetRawHash || targetRawHash === "#" || targetRawHash === "#/") {
        if (window.location.hash !== "#/shelf") {
          _suppressHashChange = true;
          _suppressedHash = "#/shelf";
          window.location.hash = "#/shelf";
        }
        newHash = "#/shelf";
      }

      if (_beforeLeaveGuard && _currentHash && newHash !== _currentHash) {
        const canLeave = await _beforeLeaveGuard(newHash);
        if (!canLeave) {
          _hasPendingRoute = false;
          _pendingRouteHash = null;
          if (window.location.hash !== _currentHash) {
            _suppressHashChange = true;
            _suppressedHash = _currentHash;
            window.location.hash = _currentHash;
          }
          return;
        }
      }

      if (
        _currentHash &&
        _isPresetsRouteHash(_currentHash) &&
        !_isPresetsRouteHash(newHash) &&
        typeof _presetsResetSessionState === "function"
      ) {
        _presetsResetSessionState();
      }

      _beforeLeaveGuard = null;

      if (!_isKnownRoute(newHash)) {
        if (window.location.hash !== "#/shelf") {
          _suppressHashChange = true;
          _suppressedHash = "#/shelf";
          window.location.hash = "#/shelf";
        }
        newHash = "#/shelf";
      }

      const isReaderHash = (h) => /^#\/chapters\/\d+\/read$/.test(h);
      if (
        isReaderHash(newHash) &&
        _currentHash &&
        _currentHash !== "#/login" &&
        !isReaderHash(_currentHash)
      ) {
        _readerBackHash = _currentHash;
      }

      if (typeof _liveOnRouteChange === "function") _liveOnRouteChange(_currentHash, newHash);
      const oldHash = _currentHash;
      _currentHash = newHash;
      // Lùi, Tới hay F5 vào Thiết lập, Cài đặt: đường dẫn không ghi sách nên đọc lại ở mục lịch sử.
      const railMode = window.history.state?.railMode;
      if (oldHash !== newHash && railMode && window.location.hash === newHash) _setRailMode(railMode);
      if (typeof _shOnRouteChange === "function") _shOnRouteChange(oldHash);
      _routeRenderToken += 1;
      closeModal(false);
      _uiCloseAllLayers(false);
      if (typeof _uiClearApiErrorBanner === "function") {
        _uiClearApiErrorBanner(false);
      }

      const root = document.getElementById("app-root");
      if (!root) return;

      const isInitialRender = !_hasRenderedInitialScreen;
      _hasRenderedInitialScreen = true;

      // Màn mới hiện và bấm được ngay; cảnh đổi màn chạy sau trên tranh (landscape_view.js)
      try {
        await _renderMatchedRoute(root, newHash);
        if (typeof _shReadRunsOnce === "function") _shReadRunsOnce();
        if (!isInitialRender) {
          const activeEl = document.activeElement;
          if (!activeEl || !root.contains(activeEl)) {
            root.focus({ preventScroll: true });
          }
        }
      } catch (err) {
        // Lỗi dựng màn không làm kẹt vòng chuyển màn; người dùng vẫn chuyển màn tiếp được
      }

      if (!_hasPendingRoute) {
        break;
      }
      const nextRaw = _pendingRouteHash;
      _hasPendingRoute = false;
      _pendingRouteHash = null;
      targetRawHash = nextRaw;
    }
  } finally {
    _isRenderingRoute = false;
  }
}

window.addEventListener("DOMContentLoaded", () => {
  setAppTheme(getAppTheme());
  setAppMotion(getAppMotion());
  _bindSystemThemeListener();
  setReaderFontSize(getReaderFontSize());
  _uiBindGlobalUiEvents();

  const rootEl = document.getElementById("app-root");
  if (!rootEl) {
    return;
  }
  rootEl.setAttribute("tabindex", "-1");

  const logoutBtn = document.getElementById("btn-logout");
  if (logoutBtn) {
    logoutBtn.addEventListener("click", () => {
      performLogout();
    });
  }

  const toShelfBtn = document.getElementById("btn-rail-to-shelf");
  if (toShelfBtn) {
    toShelfBtn.addEventListener("click", () => {
      _closeMobileDrawers();
      navigateTo("#/shelf");
    });
  }

  const reopenBtn = document.getElementById("btn-nav-reopen");
  if (reopenBtn) {
    reopenBtn.addEventListener("click", () => {
      _closeMobileDrawers();
      const bookId = _readCurrentBookId();
      navigateTo(bookId ? `#/books/${bookId}` : "#/shelf");
    });
  }

  const railMiniBtn = document.getElementById("btn-rail-mini");
  if (railMiniBtn) {
    railMiniBtn.addEventListener("click", () => {
      const isWriting = _isWritingRouteHash(window.location.hash || "");
      const current = _getRailCollapsePref(isWriting);
      const next = current === "mini" ? "full" : "mini";
      _setRailCollapsePref(isWriting, next);
      _syncRailWidth();
    });
  }

  const openRailBtn = document.getElementById("btn-open-rail");
  if (openRailBtn) {
    openRailBtn.addEventListener("click", () => {
      const nav = document.getElementById("app-nav");
      if (!nav) return;
      nav.classList.add("is-open");
      _uiSyncScrim();
    });
  }

  const narrowOkBtn = document.getElementById("btn-narrow-ok");
  if (narrowOkBtn) {
    narrowOkBtn.addEventListener("click", () => {
      try {
        localStorage.setItem("novelapp_narrow_note_dismissed", "1");
      } catch (_e) {
        // Bỏ qua
      }
      const note = document.getElementById("narrow-note");
      if (note) note.hidden = true;
    });
  }

  const navEl = document.getElementById("app-nav");
  if (navEl) {
    navEl.addEventListener("click", (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest(".nav-item[data-nav-key]") : null;
      if (!btn) return;
      const key = btn.getAttribute("data-nav-key");
      if (key === "reopen_book") return;
      _closeMobileDrawers();
      const bookId = _readCurrentBookId();
      switch (key) {
        case "overview":
          if (bookId) navigateTo(`#/books/${bookId}`);
          else navigateTo("#/shelf");
          break;
        case "write":
          _navigateToWriteForCurrentBook();
          break;
        case "characters":
          navigateTo("#/world/characters");
          break;
        case "world":
          navigateTo("#/world/setting_profile");
          break;
        case "plot_ledger":
          navigateTo("#/world/plot_ledger");
          break;
        case "story_events":
          navigateTo("#/world/story_events");
          break;
        case "findings":
          _navigateToFindingsForCurrentBook();
          break;
        case "ai_calls":
          if (bookId) navigateTo(`#/books/${bookId}/writing_steps`);
          else navigateTo("#/shelf");
          break;
        case "presets_book":
          _setRailMode("book");
          navigateTo("#/presets/ready");
          break;
        case "settings_book":
          _setRailMode("book");
          navigateTo("#/settings");
          break;
        case "shelf":
          _setRailMode("global");
          navigateTo("#/shelf");
          break;
        case "tools":
          _setRailMode("global");
          navigateTo("#/tools");
          break;
        case "presets_global":
          _setRailMode("global");
          navigateTo("#/presets/style");
          break;
        case "settings_global":
          _setRailMode("global");
          navigateTo("#/settings");
          break;
      }
    });
  }

  const railThemeBtn = document.getElementById("btn-rail-theme");
  if (railThemeBtn) {
    railThemeBtn.addEventListener("click", () => {
      setAppTheme(resolveAppTheme(getAppTheme()) === "dark" ? "light" : "dark", {});
    });
    // Phông còn đổi từ Cài đặt và theo máy, nên nhãn nút bám theo thuộc tính đang áp
    new MutationObserver(() => {
      _syncRailThemeButton();
      document.querySelectorAll("img[data-sketch]").forEach(_uiPaintSketch);
      document.querySelectorAll(".river").forEach(_uiDrawRiver);
      document.querySelectorAll("img[data-prop]").forEach(_uiPaintProp);
    }).observe(document.documentElement, {
      attributeFilter: ["data-theme"],
    });
    _syncRailThemeButton();
  }

  window.addEventListener("resize", () => {
    _syncRailWidth();
    _syncNarrowNote();
  });

  const modalRoot = document.getElementById("modal-root");
  if (modalRoot) {
    modalRoot.addEventListener("click", (ev) => {
      if (ev.target === modalRoot) {
        closeModal(true);
      }
    });
  }

  window.addEventListener("hashchange", () => {
    if (_suppressHashChange) {
      _suppressHashChange = false;
      const expectedHash = _suppressedHash;
      _suppressedHash = null;
      if (expectedHash === null || window.location.hash === expectedHash) {
        return;
      }
    }
    handleRouteChange();
  });

  handleRouteChange();
});


/* ==========================================================================
   GĐ8b-NV01 — Bộ thành phần dùng chung, lớp nổi và hộp thoại (DESIGN §6, §9)
   Mọi hàm nội bộ bắt đầu bằng dấu gạch dưới.
   ========================================================================== */

const _UI_SVG_NS = "http://www.w3.org/2000/svg";
let _uiGlobalEventsBound = false;
let _uiPopOwner = null;
let _uiMenuOwner = null;
let _uiDialogTrigger = null;
let _uiDialogCancelCb = null;
let _uiDialogRequestCloseCb = null;
let _uiConfirmTrigger = null;
let _uiConfirmCancelCb = null;
let _uiDrawerTrigger = null;
let _uiDrawerCloseCb = null;
let _uiUidCounter = 0;

function _uiNextId(prefix) {
  _uiUidCounter += 1;
  return `${prefix}-${_uiUidCounter}`;
}

function _uiCharLen(str) {
  return [...String(str ?? "")].length;
}

function _uiFmtInt(n) {
  return Number(n || 0).toLocaleString("vi-VN");
}

function _uiCreateIcon(symbolId, cls = "ic ic-sm") {
  const svg = document.createElementNS(_UI_SVG_NS, "svg");
  svg.setAttribute("class", cls);
  svg.setAttribute("aria-hidden", "true");
  const useEl = document.createElementNS(_UI_SVG_NS, "use");
  useEl.setAttribute("href", `#${symbolId}`);
  svg.appendChild(useEl);
  return svg;
}

/** Dấu nhỏ cho dòng do app tự ghi từ chữ chương; rê chuột vào thì hiện lời giải thích. */
function _uiCreateMachineMark(label) {
  const mark = document.createElement("span");
  mark.className = "machine-mark";
  mark.setAttribute("role", "img");
  mark.setAttribute("aria-label", label);
  mark.title = label;
  mark.appendChild(_uiCreateIcon("i-history", "ic ic-sm"));
  return mark;
}

function _uiEnsureOverlayNodes() {
  const ensure = (id, tag, cls, attrs) => {
    let el = document.getElementById(id);
    if (!el && document.body) {
      el = document.createElement(tag);
      el.id = id;
      if (cls) el.className = cls;
      el.hidden = true;
      for (const [k, v] of Object.entries(attrs || {})) {
        el.setAttribute(k, v);
      }
      document.body.appendChild(el);
    }
    return el;
  };
  const pop = ensure("ui-pop", "div", "pop", { role: "dialog", "aria-modal": "false" });
  if (pop && !document.getElementById("ui-pop-t")) {
    const t = document.createElement("span");
    t.className = "label-sm";
    t.id = "ui-pop-t";
    const b = document.createElement("div");
    b.id = "ui-pop-b";
    pop.appendChild(t);
    pop.appendChild(b);
  }
  const menu = ensure("ui-menu", "div", "menu", { role: "menu" });
  const scrim = ensure("ui-scrim", "div", "scrim", {});
  const dialog = ensure("ui-dialog", "div", "dialog", {
    role: "dialog",
    "aria-modal": "true",
    "aria-labelledby": "ui-dlg-t",
  });
  const drawer = ensure("ui-drawer", "aside", "drawer", {
    role: "dialog",
    "aria-modal": "true",
    "aria-labelledby": "ui-drw-t",
  });
  const confirmScrim = ensure("ui-confirm-scrim", "div", "scrim confirm-scrim", {});
  const confirmDialog = ensure("ui-confirm-dialog", "div", "dialog confirm-dialog", {
    role: "dialog",
    "aria-modal": "true",
    "aria-labelledby": "ui-confirm-t",
  });
  return { pop, menu, scrim, dialog, drawer, confirmScrim, confirmDialog };
}

function _uiPlaceFloating(el, anchor, alignRight = false) {
  if (!el || !anchor || typeof anchor.getBoundingClientRect !== "function") {
    if (el) el.hidden = false;
    return;
  }
  const r = anchor.getBoundingClientRect();
  el.hidden = false;
  const fixed =
    typeof window.getComputedStyle === "function" &&
    window.getComputedStyle(el).position === "fixed";
  const sx = fixed ? 0 : window.scrollX || 0;
  const sy = fixed ? 0 : window.scrollY || 0;
  const pw = el.offsetWidth || 260;
  const ph = el.offsetHeight || 120;
  const vw =
    (document.documentElement && document.documentElement.clientWidth) ||
    window.innerWidth ||
    1200;
  const vh = window.innerHeight || 800;
  let x = alignRight ? r.right + sx - pw : r.left + sx;
  let y = r.bottom + sy + 8;
  if (x + pw > sx + vw - 12) x = sx + vw - pw - 12;
  // Dưới không đủ chỗ thì lên trên; cả hai phía đều chật thì nằm sát đáy màn hình
  if (r.bottom + ph + 8 > vh) y = r.top > ph + 8 ? r.top + sy - ph - 8 : sy + vh - ph - 12;
  el.style.left = `${Math.max(12, Math.round(x))}px`;
  el.style.top = `${Math.max(12, Math.round(y))}px`;
}

function _uiClosePopover(restoreFocus = false) {
  const pop = document.getElementById("ui-pop");
  if (pop) pop.hidden = true;
  const prev = _uiPopOwner;
  _uiPopOwner = null;
  if (prev) {
    prev.setAttribute("aria-expanded", "false");
    if (restoreFocus && document.contains(prev)) prev.focus();
  }
}

function _uiOpenPopover(btn, infoOrKey) {
  const { pop } = _uiEnsureOverlayNodes();
  if (!pop) return;
  if (_uiPopOwner === btn && !pop.hidden) {
    _uiClosePopover(false);
    return;
  }
  _uiClosePopover(false);
  const info =
    typeof infoOrKey === "string"
      ? typeof _uiGetInfo === "function"
        ? _uiGetInfo(infoOrKey)
        : null
      : infoOrKey;
  const title = (info && info.title) || "";
  const body = (info && info.body) || "";
  const tEl = document.getElementById("ui-pop-t");
  const bEl = document.getElementById("ui-pop-b");
  // Một nút i của cả mục: lời của mục, rồi lời của từng ô trong mục
  const more = ((btn && btn.getAttribute("data-info-more")) || "")
    .split(" ")
    .map((key) => _uiGetInfo(key))
    .filter(Boolean)
    .map((item) => `${item.title}: ${item.body}`);
  if (tEl) tEl.textContent = title;
  if (bEl) bEl.textContent = [body, ...more].join("\n\n");
  pop.setAttribute("aria-label", title || "Hướng dẫn");
  const inLayer = Boolean(
    btn && btn.closest && btn.closest(".dialog, .drawer, .modal-panel, .c-list")
  );
  pop.style.position = inLayer ? "fixed" : "absolute";
  pop.style.zIndex = inLayer ? "140" : "130";
  _uiPlaceFloating(pop, btn, false);
  if (btn) btn.setAttribute("aria-expanded", "true");
  _uiPopOwner = btn || null;
}

function _uiCreateInfoButton(infoKey, fallbackName, moreKeys = []) {
  const info = typeof _uiGetInfo === "function" ? _uiGetInfo(infoKey) : null;
  const labelName = (info && info.title) || fallbackName || "Mục này";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "i-btn";
  btn.setAttribute("data-info", infoKey);
  if (moreKeys.length > 0) btn.setAttribute("data-info-more", moreKeys.join(" "));
  btn.setAttribute("aria-label", `${labelName} là gì`);
  btn.setAttribute("aria-expanded", "false");
  btn.textContent = "i";
  return btn;
}

function _uiPulseLockedReason(whyEl) {
  if (!whyEl) return;
  if (typeof whyEl.animate === "function" && _isMotionEnabled()) {
    whyEl.animate(
      [
        { translate: "0 0" },
        { translate: "4px 0" },
        { translate: "-3px 0" },
        { translate: "0 0" },
      ],
      { duration: 280 }
    );
  }
}

function _uiBindLockedButton(btn, whyEl, reasonText) {
  btn.setAttribute("aria-disabled", "true");
  if (whyEl) {
    if (!whyEl.id) whyEl.id = _uiNextId("why");
    btn.setAttribute("aria-describedby", whyEl.id);
    if (reasonText) whyEl.textContent = reasonText;
  }
  const blockHandler = (ev) => {
    if (btn.getAttribute("aria-disabled") !== "true") return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    _uiPulseLockedReason(whyEl);
  };
  btn.addEventListener("click", blockHandler);
  btn.addEventListener("keydown", (ev) => {
    if (
      btn.getAttribute("aria-disabled") === "true" &&
      (ev.key === "Enter" || ev.key === " " || ev.key === "Spacebar")
    ) {
      blockHandler(ev);
    }
  });
}

function _uiCloseMenu(restoreFocus = false) {
  const menu = document.getElementById("ui-menu");
  if (menu) {
    menu.hidden = true;
    menu.replaceChildren();
  }
  const prev = _uiMenuOwner;
  _uiMenuOwner = null;
  if (prev) {
    prev.setAttribute("aria-expanded", "false");
    if (restoreFocus && document.contains(prev)) prev.focus();
  }
}

function _uiOpenMenu(btn, items) {
  const { menu } = _uiEnsureOverlayNodes();
  if (!menu) return;
  if (_uiMenuOwner === btn && !menu.hidden) {
    _uiCloseMenu(false);
    return;
  }
  _uiClosePopover(false);
  _uiCloseMenu(false);
  menu.replaceChildren();

  for (const item of items || []) {
    const mBtn = document.createElement("button");
    mBtn.type = "button";
    mBtn.setAttribute("role", "menuitem");
    if (item.danger) mBtn.classList.add("danger");
    if (item.icon) mBtn.appendChild(_uiCreateIcon(item.icon, "ic ic-sm"));
    const span = document.createElement("span");
    span.textContent = item.label || "";
    let whySpan = null;
    if (item.disabledReason) {
      whySpan = document.createElement("span");
      whySpan.className = "m-why";
      whySpan.textContent = item.disabledReason;
      span.appendChild(whySpan);
    } else if (item.hint) {
      const hintSpan = document.createElement("span");
      hintSpan.className = "m-hint";
      hintSpan.textContent = item.hint;
      span.appendChild(hintSpan);
    }
    mBtn.appendChild(span);

    if (item.disabledReason) {
      _uiBindLockedButton(mBtn, whySpan, item.disabledReason);
    } else {
      mBtn.addEventListener("click", () => {
        _uiCloseMenu(false);
        const handler =
          typeof item.onSelect === "function"
            ? item.onSelect
            : typeof item.onClick === "function"
              ? item.onClick
              : null;
        if (handler) handler(btn);
      });
    }
    menu.appendChild(mBtn);
  }

  const inLayer = Boolean(
    btn && btn.closest && btn.closest(".dialog, .drawer, .modal-panel")
  );
  menu.style.position = inLayer ? "fixed" : "absolute";
  menu.style.zIndex = inLayer ? "135" : "120";
  _uiPlaceFloating(menu, btn, true);
  if (btn) btn.setAttribute("aria-expanded", "true");
  _uiMenuOwner = btn || null;
  const firstBtn = menu.querySelector("button");
  if (firstBtn && typeof firstBtn.focus === "function") firstBtn.focus();
}

function _uiSyncScrim() {
  const scrim = document.getElementById("ui-scrim");
  const dialog = document.getElementById("ui-dialog");
  const drawer = document.getElementById("ui-drawer");
  const openSide = document.querySelector(
    ".c-list.is-open, .toc.is-open, .side.is-open, .app-nav.is-open"
  );
  if (!scrim) return;
  const anyOpen =
    (dialog && !dialog.hidden) ||
    (drawer && !drawer.hidden) ||
    Boolean(openSide);
  scrim.hidden = !anyOpen;
}

/** Đóng các ngăn kéo hai bên ở màn hẹp; màn nào cần biết ngăn của mình vừa đóng thì gắn onPaneClosed. */
function _uiCloseSidePanes() {
  document
    .querySelectorAll(".c-list.is-open, .toc.is-open, .side.is-open, .app-nav.is-open")
    .forEach((el) => {
      el.classList.remove("is-open");
      if (el.onPaneClosed) el.onPaneClosed();
    });
  _uiSyncScrim();
}

function _uiGetFocusables(root) {
  if (!root || !root.querySelectorAll) return [];
  return [...root.querySelectorAll(
    'button:not([disabled]), a[href], area[href], input:not([disabled]), textarea:not([disabled]), select:not([disabled]), summary, [tabindex]:not([tabindex="-1"])'
  )].filter((el) => !el.hidden && el.offsetParent !== null && el.getAttribute("aria-hidden") !== "true");
}

function _uiCloseConfirmDialog(restoreFocus = true, isCancel = false) {
  const confirmDialog = document.getElementById("ui-confirm-dialog");
  const confirmScrim = document.getElementById("ui-confirm-scrim");
  const wasOpen = confirmDialog && !confirmDialog.hidden;
  if (confirmDialog) {
    confirmDialog.hidden = true;
    confirmDialog.replaceChildren();
    confirmDialog.className = "dialog confirm-dialog";
  }
  if (confirmScrim) confirmScrim.hidden = true;
  const cancelCb = _uiConfirmCancelCb;
  const trigger = _uiConfirmTrigger;
  _uiConfirmCancelCb = null;
  _uiConfirmTrigger = null;
  if (wasOpen && isCancel && typeof cancelCb === "function") {
    cancelCb();
  }
  if (wasOpen && restoreFocus && trigger && document.contains(trigger)) {
    trigger.focus();
  }
}

function _uiCloseDialog(restoreFocus = true, isCancel = false) {
  const dialog = document.getElementById("ui-dialog");
  const wasOpen = dialog && !dialog.hidden;
  if (dialog) {
    dialog.hidden = true;
    dialog.replaceChildren();
    dialog.className = "dialog";
  }
  const cancelCb = _uiDialogCancelCb;
  const trigger = _uiDialogTrigger;
  _uiDialogCancelCb = null;
  _uiDialogRequestCloseCb = null;
  _uiDialogTrigger = null;
  _uiClosePopover(false);
  _uiCloseMenu(false);
  _uiSyncScrim();
  if (wasOpen && isCancel && typeof cancelCb === "function") {
    cancelCb();
  }
  if (wasOpen && restoreFocus && trigger && document.contains(trigger)) {
    trigger.focus();
  }
}

function _uiRequestCloseDialog() {
  if (typeof _uiDialogRequestCloseCb === "function") {
    _uiDialogRequestCloseCb();
    return;
  }
  _uiCloseDialog(true, true);
}

function _uiOpenDialog(opts) {
  const { dialog } = _uiEnsureOverlayNodes();
  if (!dialog) return null;
  _uiClosePopover(false);
  _uiCloseMenu(false);
  if (!dialog.hidden && typeof _uiDialogCancelCb === "function") {
    const prevCancel = _uiDialogCancelCb;
    _uiDialogCancelCb = null;
    prevCancel();
  }

  _uiDialogTrigger =
    (opts && opts.trigger) || document.activeElement || null;
  _uiDialogCancelCb =
    opts && typeof opts.onCancel === "function" ? opts.onCancel : null;
  _uiDialogRequestCloseCb =
    opts && typeof opts.onRequestClose === "function" ? opts.onRequestClose : null;
  dialog.className = `dialog${opts && opts.wide ? " wide" : ""}`;
  dialog.dataset.dismissible =
    opts && opts.dismissible === false ? "false" : "true";
  dialog.replaceChildren();

  const head = document.createElement("div");
  head.className = "dlg-h";
  const titleEl = document.createElement("h2");
  titleEl.className = "dlg-t";
  titleEl.id = "ui-dlg-t";
  titleEl.textContent = (opts && opts.title) || "";
  head.appendChild(titleEl);
  if (opts && opts.infoKey) {
    head.appendChild(_uiCreateInfoButton(opts.infoKey, opts.infoName || opts.title || ""));
  }
  if (opts && opts.showCloseButton) {
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-icon btn-sm";
    closeBtn.setAttribute("aria-label", "Đóng");
    closeBtn.appendChild(_uiCreateIcon("i-x", "ic"));
    closeBtn.addEventListener("click", () => _uiRequestCloseDialog());
    head.appendChild(closeBtn);
  }
  dialog.appendChild(head);

  const bodyWrap = document.createElement("div");
  bodyWrap.className = "dlg-b";
  if (opts && opts.bodyNode) {
    bodyWrap.appendChild(opts.bodyNode);
  } else if (opts && opts.body) {
    const parts = Array.isArray(opts.body)
      ? opts.body
      : String(opts.body).split("\n");
    for (const part of parts) {
      if (!part) continue;
      const p = document.createElement("p");
      p.textContent = part;
      bodyWrap.appendChild(p);
    }
  }
  dialog.appendChild(bodyWrap);

  const foot = document.createElement("div");
  foot.className = "dlg-f";
  const footerButtons = [];
  let preferredFocusBtn = null;
  for (const act of (opts && opts.actions) || []) {
    if (act && act.spacer) {
      const sp = document.createElement("span");
      sp.className = "spacer";
      foot.appendChild(sp);
      continue;
    }
    const b = document.createElement("button");
    b.type = "button";
    if (act.id) b.id = act.id;
    b.className = `btn${act.primary ? " btn-primary" : ""}${act.danger ? " btn-danger" : ""}${act.quiet ? " btn-quiet" : ""}`;
    if (act.disabled) b.disabled = true;
    if (act.icon) b.appendChild(_uiCreateIcon(act.icon, "ic ic-sm"));
    b.appendChild(document.createTextNode(act.label || ""));
    if (act.autofocus) {
      b.setAttribute("data-autofocus", "true");
      preferredFocusBtn = b;
    }
    b.addEventListener("click", () => {
      if (typeof act.onClick === "function") act.onClick(b);
    });
    footerButtons.push(b);
    foot.appendChild(b);
  }
  dialog.appendChild(foot);

  dialog.hidden = false;
  _uiSyncScrim();

  // Chỉ đặt tiêu điểm nếu người dùng chưa chuyển tiêu điểm vào bên trong hộp
  if (!dialog.contains(document.activeElement)) {
    const targetFocus =
      (opts && opts.initialFocus) ||
      preferredFocusBtn ||
      dialog.querySelector("[data-autofocus]") ||
      _uiGetFocusables(dialog)[0];
    if (targetFocus && typeof targetFocus.focus === "function") {
      targetFocus.focus();
    }
  }
  return { dialog, foot, footerButtons, titleEl, head, bodyWrap };
}

function _uiCloseDrawer(restoreFocus = true) {
  const drawer = document.getElementById("ui-drawer");
  const wasOpen = drawer && !drawer.hidden;
  if (drawer) {
    drawer.hidden = true;
    drawer.replaceChildren();
    drawer.className = "drawer";
  }
  const closeCb = _uiDrawerCloseCb;
  const trigger = _uiDrawerTrigger;
  _uiDrawerCloseCb = null;
  _uiDrawerTrigger = null;
  _uiClosePopover(false);
  _uiCloseMenu(false);
  _uiSyncScrim();
  if (wasOpen && typeof closeCb === "function") closeCb();
  if (wasOpen && restoreFocus && trigger && document.contains(trigger)) {
    trigger.focus();
  }
}

function _uiOpenDrawer(opts) {
  const { drawer } = _uiEnsureOverlayNodes();
  if (!drawer) return;
  _uiClosePopover(false);
  _uiCloseMenu(false);
  _uiDrawerTrigger =
    (opts && opts.trigger) || document.activeElement || null;
  _uiDrawerCloseCb =
    opts && typeof opts.onClose === "function" ? opts.onClose : null;
  drawer.className = `drawer${opts && opts.className ? ` ${opts.className}` : ""}`;
  drawer.replaceChildren();

  const head = document.createElement("div");
  head.className = "drw-h";
  const headText = document.createElement("div");
  headText.style.flex = "1";
  if (opts && opts.subtitle) {
    const subRow = document.createElement("div");
    subRow.className = "f-label";
    const subSpan = document.createElement("span");
    subSpan.className = "label-sm";
    subSpan.textContent = opts.subtitle;
    subRow.appendChild(subSpan);
    if (opts.infoKey) {
      subRow.appendChild(_uiCreateInfoButton(opts.infoKey, opts.subtitle));
    }
    headText.appendChild(subRow);
  }
  const titleEl = document.createElement("h2");
  titleEl.className = "dlg-t";
  titleEl.id = "ui-drw-t";
  titleEl.textContent = (opts && opts.title) || "";
  headText.appendChild(titleEl);
  head.appendChild(headText);

  if (opts && opts.headerTag) {
    if (typeof opts.headerTag === "string") {
      const hTag = document.createElement("span");
      hTag.className = "tag";
      hTag.textContent = opts.headerTag;
      head.appendChild(hTag);
    } else {
      head.appendChild(opts.headerTag);
    }
  }

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "btn btn-icon btn-sm";
  closeBtn.setAttribute("aria-label", "Đóng");
  closeBtn.appendChild(_uiCreateIcon("i-x", "ic"));
  closeBtn.addEventListener("click", () => _uiCloseDrawer(true));
  head.appendChild(closeBtn);
  drawer.appendChild(head);

  const body = document.createElement("div");
  body.className = "drw-b";
  if (opts && opts.bodyNode) body.appendChild(opts.bodyNode);
  drawer.appendChild(body);

  if (!(opts && opts.hideFooter)) {
    const foot = document.createElement("div");
    foot.className = "drw-f";
    if (opts && opts.footerNode) {
      foot.appendChild(opts.footerNode);
    } else {
      const sp = document.createElement("span");
      sp.className = "spacer";
      const doneBtn = document.createElement("button");
      doneBtn.type = "button";
      doneBtn.className = "btn";
      doneBtn.textContent = "Đóng";
      doneBtn.addEventListener("click", () => _uiCloseDrawer(true));
      foot.appendChild(sp);
      foot.appendChild(doneBtn);
    }
    drawer.appendChild(foot);
  }

  drawer.hidden = false;
  _uiSyncScrim();
  if (!drawer.contains(document.activeElement)) {
    closeBtn.focus();
  }
}

function _uiCloseAllLayers(restoreFocus = false) {
  _uiClosePopover(false);
  _uiCloseMenu(false);
  _uiCloseConfirmDialog(false, true);
  _uiCloseDialog(restoreFocus, true);
  _uiCloseDrawer(restoreFocus);
  _closeMobileDrawers();
}

/**
 * Hộp hỏi lại thay thế window.confirm (5.4).
 * Mặc định focus vào "Thôi"; chỉ trả true duy nhất một lần khi bấm xác nhận.
 * Nếu đang có #ui-dialog mở sẵn, xếp chồng lên #ui-confirm-dialog để giữ nguyên chữ đang gõ bên dưới.
 */
function _uiConfirm(opts) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (val) => {
      if (settled) return;
      settled = true;
      resolve(Boolean(val));
    };

    const isDanger = Boolean(opts && opts.danger);
    const bodyWrap = document.createElement("div");
    bodyWrap.style.display = "grid";
    bodyWrap.style.gap = "10px";
    const lines = Array.isArray(opts && opts.body)
      ? opts.body
      : String((opts && opts.body) || "").split("\n");
    for (const line of lines) {
      if (!line.trim()) continue;
      const p = document.createElement("p");
      p.textContent = line;
      bodyWrap.appendChild(p);
    }
    if (opts && opts.details) {
      const detP = document.createElement("p");
      detP.className = "muted";
      detP.textContent = String(opts.details);
      bodyWrap.appendChild(detP);
    }

    const baseDialog = document.getElementById("ui-dialog");
    if (baseDialog && !baseDialog.hidden) {
      const { confirmScrim, confirmDialog } = _uiEnsureOverlayNodes();
      if (confirmDialog && confirmScrim) {
        _uiClosePopover(false);
        _uiCloseMenu(false);
        _uiConfirmTrigger = (opts && opts.trigger) || document.activeElement || null;
        _uiConfirmCancelCb = () => finish(false);
        confirmDialog.className = `dialog confirm-dialog${opts && opts.wide ? " wide" : ""}`;
        confirmDialog.replaceChildren();

        const head = document.createElement("div");
        head.className = "dlg-h";
        const titleEl = document.createElement("h2");
        titleEl.className = "dlg-t";
        titleEl.id = "ui-confirm-t";
        titleEl.textContent = (opts && opts.title) || "Xác nhận thao tác?";
        head.appendChild(titleEl);
        confirmDialog.appendChild(head);

        const bodyEl = document.createElement("div");
        bodyEl.className = "dlg-b";
        bodyEl.appendChild(bodyWrap);
        confirmDialog.appendChild(bodyEl);

        const foot = document.createElement("div");
        foot.className = "dlg-f";

        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "btn";
        cancelBtn.setAttribute("data-autofocus", "true");
        cancelBtn.textContent = (opts && opts.cancelLabel) || "Thôi";
        cancelBtn.addEventListener("click", () => {
          _uiCloseConfirmDialog(true, false);
          finish(false);
        });

        const okBtn = document.createElement("button");
        okBtn.type = "button";
        okBtn.className = `btn${!isDanger ? " btn-primary" : ""}${isDanger ? " btn-danger" : ""}`;
        if (isDanger) okBtn.appendChild(_uiCreateIcon((opts && opts.dangerIcon) || "i-warn", "ic ic-sm"));
        okBtn.appendChild(document.createTextNode((opts && opts.confirmLabel) || "Tiếp tục"));
        okBtn.addEventListener("click", () => {
          _uiCloseConfirmDialog(true, false);
          finish(true);
        });

        foot.appendChild(cancelBtn);
        foot.appendChild(okBtn);
        confirmDialog.appendChild(foot);

        confirmScrim.hidden = false;
        confirmDialog.hidden = false;
        if (typeof cancelBtn.focus === "function") cancelBtn.focus();
        return;
      }
    }

    _uiOpenDialog({
      title: (opts && opts.title) || "Xác nhận thao tác?",
      bodyNode: bodyWrap,
      wide: Boolean(opts && opts.wide),
      trigger: opts && opts.trigger,
      onCancel: () => finish(false),
      actions: [
        {
          label: (opts && opts.cancelLabel) || "Thôi",
          autofocus: true,
          onClick: () => {
            _uiCloseDialog(true, false);
            finish(false);
          },
        },
        {
          label: (opts && opts.confirmLabel) || "Tiếp tục",
          primary: !isDanger,
          danger: isDanger,
          icon: isDanger ? (opts && opts.dangerIcon) || "i-warn" : null,
          onClick: () => {
            _uiCloseDialog(true, false);
            finish(true);
          },
        },
      ],
    });
  });
}

/**
 * Hộp nhiều lựa chọn rõ ràng (dùng khi giữ đủ nhiều nhánh như 409 PREVIOUS_CHAPTER_NEEDS_RESAVE).
 */
function _uiChoiceDialog(opts) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (val) => {
      if (settled) return;
      settled = true;
      resolve(val);
    };

    const actions = [
      {
        label: (opts && opts.cancelLabel) || "Thôi",
        autofocus: true,
        onClick: () => {
          _uiCloseDialog(true, false);
          finish(null);
        },
      },
    ];
    for (const choice of (opts && opts.choices) || []) {
      actions.push({
        label: choice.label,
        primary: Boolean(choice.primary),
        danger: Boolean(choice.danger),
        icon: choice.icon || null,
        onClick: () => {
          _uiCloseDialog(true, false);
          finish(choice.value);
        },
      });
    }

    _uiOpenDialog({
      title: (opts && opts.title) || "",
      body: (opts && opts.body) || "",
      wide: Boolean(opts && opts.wide),
      trigger: opts && opts.trigger,
      onCancel: () => finish(null),
      actions,
    });
  });
}

/**
 * Hộp thông báo thay thế window.alert (5.4).
 */
function _uiAlert(opts) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      resolve();
    };
    _uiOpenDialog({
      title: (opts && opts.title) || "Thông báo",
      body: (opts && opts.body) || "",
      wide: Boolean(opts && opts.wide),
      trigger: opts && opts.trigger,
      onCancel: finish,
      actions: [
        {
          label: (opts && opts.okLabel) || "Đã hiểu",
          primary: true,
          autofocus: true,
          onClick: () => {
            _uiCloseDialog(true, false);
            finish();
          },
        },
      ],
    });
  });
}

function _uiBindGlobalUiEvents() {
  if (_uiGlobalEventsBound) return;
  _uiGlobalEventsBound = true;
  _uiEnsureOverlayNodes();

  document.addEventListener("click", (ev) => {
    const target = ev.target;
    if (!target || !target.closest) return;

    const infoBtn = target.closest("[data-info]");
    if (infoBtn) {
      ev.stopPropagation();
      _uiOpenPopover(infoBtn, infoBtn.getAttribute("data-info"));
      return;
    }

    const pop = document.getElementById("ui-pop");
    if (pop && !pop.hidden && !target.closest("#ui-pop")) {
      _uiClosePopover(false);
    }

    const menu = document.getElementById("ui-menu");
    if (
      menu &&
      !menu.hidden &&
      !target.closest("#ui-menu") &&
      !(_uiMenuOwner && _uiMenuOwner.contains(target))
    ) {
      _uiCloseMenu(false);
    }

    if (target.id === "ui-confirm-scrim") {
      _uiCloseConfirmDialog(true, true);
      return;
    }

    if (target.id === "ui-scrim") {
      const confirmDialog = document.getElementById("ui-confirm-dialog");
      if (confirmDialog && !confirmDialog.hidden) {
        _uiCloseConfirmDialog(true, true);
        return;
      }
      const dialog = document.getElementById("ui-dialog");
      if (dialog && !dialog.hidden) {
        if (dialog.dataset.dismissible !== "false") {
          _uiRequestCloseDialog();
        }
        return;
      }
      const drawer = document.getElementById("ui-drawer");
      if (drawer && !drawer.hidden) {
        _uiCloseDrawer(true);
        return;
      }
      _uiCloseSidePanes();
    }
  });

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      const _stopEsc = () => {
        ev.preventDefault();
        if (typeof ev.stopPropagation === "function") ev.stopPropagation();
        if (typeof ev.stopImmediatePropagation === "function") {
          ev.stopImmediatePropagation();
        }
      };
      const pop = document.getElementById("ui-pop");
      if (pop && !pop.hidden) {
        _stopEsc();
        _uiClosePopover(true);
        return;
      }
      const menu = document.getElementById("ui-menu");
      if (menu && !menu.hidden) {
        _stopEsc();
        _uiCloseMenu(true);
        return;
      }
      const confirmDialog = document.getElementById("ui-confirm-dialog");
      if (confirmDialog && !confirmDialog.hidden) {
        _stopEsc();
        _uiCloseConfirmDialog(true, true);
        return;
      }
      const dialog = document.getElementById("ui-dialog");
      if (dialog && !dialog.hidden) {
        _stopEsc();
        if (dialog.dataset.dismissible !== "false") {
          _uiRequestCloseDialog();
        }
        return;
      }
      const drawer = document.getElementById("ui-drawer");
      if (drawer && !drawer.hidden) {
        _stopEsc();
        _uiCloseDrawer(true);
        return;
      }
      const modalRoot = document.getElementById("modal-root");
      if (modalRoot && !modalRoot.classList.contains("hidden")) {
        _stopEsc();
        closeModal(true);
        return;
      }
      const openSide = document.querySelector(
        ".c-list.is-open, .toc.is-open, .side.is-open, .app-nav.is-open"
      );
      if (openSide) {
        _stopEsc();
        _uiCloseSidePanes();
        return;
      }
      const shell = document.getElementById("app-shell");
      if (shell && shell.getAttribute("data-focus") === "on") {
        _stopEsc();
        document.getElementById("btn-editor-focus").click();
        return;
      }
      return;
    }

    if (ev.key === "Tab") {
      const confirmDialog = document.getElementById("ui-confirm-dialog");
      const dialog = document.getElementById("ui-dialog");
      const drawer = document.getElementById("ui-drawer");
      const activeLayer =
        confirmDialog && !confirmDialog.hidden
          ? confirmDialog
          : dialog && !dialog.hidden
            ? dialog
            : drawer && !drawer.hidden
              ? drawer
              : null;
      if (activeLayer) {
        const focusables = _uiGetFocusables(activeLayer);
        if (focusables.length > 0) {
          const first = focusables[0];
          const last = focusables[focusables.length - 1];
          if (!activeLayer.contains(document.activeElement)) {
            ev.preventDefault();
            (ev.shiftKey ? last : first).focus();
          } else if (ev.shiftKey && document.activeElement === first) {
            ev.preventDefault();
            last.focus();
          } else if (!ev.shiftKey && document.activeElement === last) {
            ev.preventDefault();
            first.focus();
          }
        }
      }
      return;
    }

    if (["ArrowDown", "ArrowUp", "Home", "End"].includes(ev.key)) {
      const menu = document.getElementById("ui-menu");
      if (!menu || menu.hidden || !menu.contains(document.activeElement)) return;
      const items = [...menu.querySelectorAll("button")];
      const idx = items.indexOf(document.activeElement);
      const next = {
        ArrowDown: (idx + 1) % items.length,
        ArrowUp: (idx - 1 + items.length) % items.length,
        Home: 0,
        End: items.length - 1,
      }[ev.key];
      ev.preventDefault();
      items[next].focus();
      return;
    }

    if (
      (ev.key === "ArrowRight" || ev.key === "ArrowLeft") &&
      ev.target &&
      ev.target.matches &&
      ev.target.matches(".tab[role='tab']")
    ) {
      const parent = ev.target.parentElement;
      if (!parent) return;
      const tabs = [...parent.querySelectorAll(".tab[role='tab']")];
      const idx = tabs.indexOf(ev.target);
      if (idx >= 0 && tabs.length > 1) {
        ev.preventDefault();
        const nextIdx =
          (idx + (ev.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length;
        tabs[nextIdx].click();
        const freshTabs = [...parent.querySelectorAll(".tab[role='tab']")];
        const targetTab = freshTabs[nextIdx] || tabs[nextIdx];
        if (targetTab && typeof targetTab.focus === "function") {
          targetTab.focus();
        }
      }
    }
  });

  window.addEventListener("resize", () => {
    const pop = document.getElementById("ui-pop");
    if (pop && !pop.hidden) _uiClosePopover(false);
    const menu = document.getElementById("ui-menu");
    if (menu && !menu.hidden) _uiCloseMenu(false);
  });
}

/* ---------- Bộ dựng thành phần GĐ8b (5.1) ---------- */

function _uiAutoGrowTextarea(ta) {
  if (!ta) return;
  ta.style.height = "auto";
  if (ta.scrollHeight > 0) {
    ta.style.height = `${ta.scrollHeight + 2}px`;
  }
}

function _uiUpdateCounter(counterEl, inputEl, cap) {
  if (!counterEl || !inputEl) return;
  const n = _uiCharLen(inputEl.value);
  const softCap = Number(cap || inputEl.dataset.cap || 0);
  const isOver = Boolean(softCap && n > softCap);
  counterEl.classList.toggle("over", isOver);
  if (softCap > 0) {
    counterEl.textContent = isOver
      ? `${_uiFmtInt(n)} / ${_uiFmtInt(softCap)} ký tự, dài hơn mức nên có ${_uiFmtInt(n - softCap)} ký tự`
      : `${_uiFmtInt(n)} / ${_uiFmtInt(softCap)} ký tự`;
  } else {
    counterEl.textContent = `${_uiFmtInt(n)} ký tự`;
  }
}

function _uiFitClamps(root) {
  if (!root || !root.querySelectorAll) return;
  root.querySelectorAll(".fb-view").forEach((view) => {
    const p = view.querySelector(".clamp");
    const btn = view.querySelector('[data-act="clamp"]');
    if (!p || !btn || view.classList.contains("is-full")) return;
    if (p.clientHeight > 0) {
      btn.hidden = p.scrollHeight <= p.clientHeight + 2;
    } else {
      btn.hidden = _uiCharLen(p.textContent || "") < 140;
    }
  });
}

function _uiRenderCountBadge(count, srLabel) {
  const span = document.createElement("span");
  span.className = "count";
  span.appendChild(document.createTextNode(String(count)));
  const sr = document.createElement("span");
  sr.className = "sr";
  sr.textContent = ` ${srLabel || "việc cần xem"}`;
  span.appendChild(sr);
  return span;
}

function _uiRenderPageHead({
  crumbs = [],
  title = "",
  stageTag = "",
  infoKey = null,
  actions = [],
  saveMarkEl = null,
  slim = false,
} = {}) {
  const header = document.createElement("header");
  header.className = `page-head${slim ? " slim" : ""}`;

  if (crumbs.length > 0) {
    const crumbDiv = document.createElement("div");
    crumbDiv.className = "crumbs";
    crumbs.forEach((c, idx) => {
      if (idx > 0) {
        const sep = document.createElement("span");
        sep.className = "sep";
        sep.textContent = "/";
        crumbDiv.appendChild(sep);
      }
      if (typeof c === "object" && c && c.href) {
        const a = document.createElement("a");
        a.href = c.href;
        a.textContent = c.label || "";
        if (typeof c.onClick === "function") {
          a.addEventListener("click", (ev) => {
            ev.preventDefault();
            c.onClick(ev);
          });
        }
        crumbDiv.appendChild(a);
      } else {
        const sp = document.createElement("span");
        sp.textContent = typeof c === "object" && c ? c.label : String(c);
        crumbDiv.appendChild(sp);
      }
    });
    header.appendChild(crumbDiv);
  }

  const row = document.createElement("div");
  row.className = "head-row";
  const h1 = document.createElement("h1");
  h1.className = "page-title";
  h1.textContent = title;
  row.appendChild(h1);

  if (infoKey) {
    row.appendChild(_uiCreateInfoButton(infoKey, title));
  }
  if (stageTag) {
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = stageTag;
    row.appendChild(tag);
  }

  if (actions.length > 0 || saveMarkEl) {
    const actWrap = document.createElement("div");
    actWrap.className = "head-actions";
    for (const node of actions) {
      if (node) actWrap.appendChild(node);
    }
    if (saveMarkEl) actWrap.appendChild(saveMarkEl);
    row.appendChild(actWrap);
  }

  header.appendChild(row);
  return header;
}

function _uiFindNextRuleTemplate(screenKey, ruleId) {
  if (
    !screenKey ||
    !ruleId ||
    typeof UI_TEXT === "undefined" ||
    !UI_TEXT.next ||
    !Array.isArray(UI_TEXT.next[screenKey])
  ) {
    return null;
  }
  const found = UI_TEXT.next[screenKey].find((r) => r && r.id === ruleId);
  return found && typeof found.text === "string" ? found.text : null;
}

function _uiAppendFormattedRichNextText(targetEl, rawTemplate, fallbackText, params) {
  const safeParams = params && typeof params === "object" ? params : {};
  const template =
    typeof rawTemplate === "string" && rawTemplate.includes("<b>")
      ? rawTemplate
      : null;
  if (!template) {
    targetEl.textContent = fallbackText || "";
    return;
  }
  const parts = template.split(/(<b>.*?<\/b>)/g);
  for (const part of parts) {
    if (!part) continue;
    if (part.startsWith("<b>") && part.endsWith("</b>")) {
      const inner = part.slice(3, -4);
      const bEl = document.createElement("b");
      bEl.textContent =
        typeof _uiFormatText === "function"
          ? _uiFormatText(inner, safeParams)
          : inner;
      targetEl.appendChild(bEl);
    } else {
      const leadSpace = /^\s/.test(part) ? " " : "";
      const trailSpace = /\s$/.test(part) ? " " : "";
      const formatted =
        typeof _uiFormatText === "function"
          ? _uiFormatText(part, safeParams)
          : part.trim();
      const text = formatted ? `${leadSpace}${formatted}${trailSpace}` : (leadSpace || trailSpace);
      targetEl.appendChild(document.createTextNode(text));
    }
  }
}

function _uiRenderNextBar({ screenKey, state, params, rule, onAction } = {}) {
  const chosen =
    rule ||
    (typeof _uiSelectNext === "function" && screenKey
      ? _uiSelectNext(screenKey, state, params)
      : null);
  const box = document.createElement("div");
  box.className = `next${!chosen || chosen.calm ? " calm" : ""}`;
  if (chosen && chosen.id) box.dataset.ruleId = chosen.id;

  const mark = document.createElement("span");
  mark.className = "next-mark";
  mark.setAttribute("aria-hidden", "true");
  box.appendChild(mark);

  const body = document.createElement("div");
  body.className = "next-body";
  const lbl = document.createElement("span");
  lbl.className = "sr";
  lbl.textContent = "Việc tiếp theo: ";
  const p = document.createElement("p");
  p.className = "next-text";
  const rawTpl =
    (chosen && typeof chosen.textTemplate === "string" && chosen.textTemplate) ||
    (chosen && _uiFindNextRuleTemplate(screenKey, chosen.id)) ||
    null;
  _uiAppendFormattedRichNextText(p, rawTpl, (chosen && chosen.text) || "", params);
  body.appendChild(lbl);
  body.appendChild(p);
  box.appendChild(body);

  if (chosen && chosen.button) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = chosen.calm ? "btn" : "btn btn-primary";
    btn.textContent = chosen.button;
    if (typeof onAction === "function") {
      btn.addEventListener("click", () => onAction(chosen, btn));
    }
    box.appendChild(btn);
  }
  return box;
}

function _uiRenderSaveMark({ state = "saved", timeText = "", onRetry = null } = {}) {
  const wrap = document.createElement("span");
  wrap.className = "save";
  _uiUpdateSaveMark(wrap, { state, timeText, play: false, onRetry });
  return wrap;
}

/* Mặt trời là bản đang sửa, bóng dưới nước là bản đã lưu (DESIGN §6) */
function _uiBuildSaveMark() {
  const svg = document.createElementNS(_UI_SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 30 30");
  const parts = [
    ["circle", { class: "sm-sun", cx: 15, cy: 8.4, r: 5.6 }],
    ["path", { class: "sm-water", d: "M2 15h26" }],
    ["circle", { class: "sm-reflection", cx: 15, cy: 21.6, r: 5.6 }],
    ["circle", { class: "sm-ring", cx: 15, cy: 15, r: 7 }],
  ];
  for (const [tag, attributes] of parts) {
    const el = document.createElementNS(_UI_SVG_NS, tag);
    for (const [name, value] of Object.entries(attributes)) el.setAttribute(name, String(value));
    svg.appendChild(el);
  }
  return svg;
}

function _uiUpdateSaveMark(el, { state = "saved", timeText = "", play = false, onRetry = null } = {}) {
  if (!el) return;
  el.dataset.s = state;
  el.replaceChildren();

  const mark = document.createElement("span");
  mark.className = "save-mark";
  mark.setAttribute("aria-hidden", "true");
  mark.appendChild(_uiBuildSaveMark());
  el.appendChild(mark);

  const labelEl = document.createElement("span");
  labelEl.className = "save-t";
  if (state === "dirty") {
    labelEl.textContent = timeText || "Có thay đổi chưa lưu";
  } else if (state === "saving") {
    labelEl.textContent = timeText || "Đang lưu…";
  } else if (state === "error") {
    labelEl.textContent = timeText || "Chưa lưu được";
  } else {
    const hm = timeText || formatTimeVi(new Date());
    labelEl.textContent = hm ? `Đã lưu lúc ${hm}` : "Đã lưu";
  }
  el.appendChild(labelEl);

  if (state === "error" && onRetry) {
    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.className = "btn btn-sm";
    retryBtn.textContent = "Lưu lại";
    retryBtn.addEventListener("click", onRetry);
    el.appendChild(retryBtn);
  }

  if (play && state === "saved") mark.classList.add("play");
}

function _uiRenderMessage({
  kind = "info",
  title = "",
  body = "",
  buttonLabel = null,
  onButton = null,
  technicalDetail = "",
} = {}) {
  const box = document.createElement("div");
  const clsMap = { info: "msg", warn: "msg warn", err: "msg err", ok: "msg ok" };
  const iconMap = { info: "i-info", warn: "i-warn", err: "i-warn", ok: "i-check" };
  box.className = clsMap[kind] || "msg";
  box.setAttribute("role", kind === "err" ? "alert" : "status");
  box.appendChild(_uiCreateIcon(iconMap[kind] || "i-info", "ic"));

  const content = document.createElement("div");
  content.className = "msg-body";
  if (title) {
    const t = document.createElement("div");
    t.className = "msg-t";
    t.textContent = title;
    content.appendChild(t);
  }
  if (body) {
    const b = document.createElement("div");
    b.textContent = body;
    content.appendChild(b);
  }
  if (buttonLabel) {
    const row = document.createElement("div");
    row.style.marginTop = "8px";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-sm";
    btn.textContent = buttonLabel;
    if (typeof onButton === "function") {
      btn.addEventListener("click", onButton);
    }
    row.appendChild(btn);
    content.appendChild(row);
  }
  if (technicalDetail) {
    const det = document.createElement("details");
    det.className = "tech";
    det.open = false;
    const sum = document.createElement("summary");
    sum.textContent = "Chi tiết kỹ thuật";
    const pre = document.createElement("pre");
    pre.setAttribute("data-tech-detail", "true");
    pre.textContent =
      typeof _uiMaskTechnicalSecrets === "function"
        ? _uiMaskTechnicalSecrets(technicalDetail)
        : String(technicalDetail);
    det.appendChild(sum);
    det.appendChild(pre);
    content.appendChild(det);
  }
  box.appendChild(content);
  return box;
}

/**
 * Nút "Nhờ AI" của màn (DESIGN §2.1): mọi việc gọi AI nằm trong một menu,
 * mỗi mục { label, hint, onSelect, disabledReason } kèm một câu nói AI sẽ làm gì.
 */
/** items là danh sách mục, hoặc hàm trả về danh sách khi mục khóa đổi theo lúc bấm. */
function _uiRenderAskAi(items) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn";
  btn.setAttribute("aria-haspopup", "menu");
  btn.setAttribute("aria-expanded", "false");
  btn.textContent = _uiGetMessage("ask_ai").title;
  btn.appendChild(_uiCreateIcon("i-down", "ic ic-sm"));
  btn.addEventListener("click", () =>
    _uiOpenMenu(btn, typeof items === "function" ? items() : items)
  );
  return btn;
}

/** Hỏi trước khi rời chỗ đang sửa dở; trả true khi tác giả chịu bỏ phần sửa ấy. */
function _uiConfirmLeave({ title, body }) {
  return _uiConfirm({
    title,
    body,
    confirmLabel: _uiGetMessage("edit_leave").title,
    cancelLabel: _uiGetMessage("edit_stay").title,
    danger: true,
  });
}

/** Đưa nút vừa bấm về đúng chỗ `top` của nó trên màn hình, khi các phần quanh nó vừa dài ra hay ngắn lại. */
function _uiScrollBackTo(el, top) {
  const moved = el.getBoundingClientRect().top - top;
  if (moved) window.scrollBy({ top: moved, behavior: "instant" });
}

/**
 * Danh sách mà mỗi lúc chỉ mở một dòng (DESIGN §2.1): mở dòng này thì dòng đang mở tự khép.
 * Khép bằng chính nút của dòng ấy, nên mỗi màn vẫn tự ghi nhớ trạng thái theo cách của nó.
 * `rowClass` là lớp của các dòng cần xét. Nhóm gập chứa dòng ấy và dòng có lớp `keep-open` (đang sửa dở) thì để yên.
 */
function _uiKeepOneOpen(root, rowClass = "srow") {
  let pressed = null;
  // Ghi chỗ của nút trước khi dòng mở ra: mở dòng dài thì trình duyệt có thể tự cuộn nút ấy đi mất.
  root.addEventListener(
    "click",
    (e) => {
      const head = e.target.closest(".srow-h");
      if (head && !pressed) pressed = { head, top: head.getBoundingClientRect().top };
    },
    true
  );
  root.addEventListener("click", (e) => {
    const head = e.target.closest(".srow-h");
    if (!pressed || pressed.head !== head) return;
    const { top } = pressed;
    const row = head.closest(".srow");
    if (row.classList.contains(rowClass) && row.classList.contains("is-open")) {
      for (const other of root.querySelectorAll(`.${rowClass}`)) {
        if (!other.classList.contains("is-open") || other.classList.contains("keep-open")) continue;
        if (!other.contains(row) && !row.contains(other)) other.querySelector(".srow-h").click();
      }
      _uiScrollBackTo(head, top);
    }
    pressed = null;
  });
}

/** Hình nét phác của thứ sẽ có (DESIGN §9.0); vẽ lại khi đổi nền. `data-inked` (0 đến 1): phần đã lên mực. */
function _uiPaintSketch(img) {
  const night = document.documentElement.getAttribute("data-theme") === "dark";
  const name = img.dataset.sketch;
  img.src =
    name === "mountain"
      ? window.LandscapeStill.mountainSketchUrl(night)
      : window.LandscapeProps.sketchImageUrl(name, night, 208, Number(img.dataset.inked || 0));
}

function _uiBuildSketch(name) {
  if (name === "sun" || name === "moon") {
    const svg = name === "sun" ? _uiBuildSaveMark() : document.createElementNS(_UI_SVG_NS, "svg");
    if (name === "moon") {
      svg.setAttribute("viewBox", "0 0 30 30");
      const disc = document.createElementNS(_UI_SVG_NS, "circle");
      disc.setAttribute("cx", "15");
      disc.setAttribute("cy", "15");
      disc.setAttribute("r", "12");
      svg.appendChild(disc);
    }
    svg.setAttribute("class", `sketch sketch-${name}`);
    svg.setAttribute("aria-hidden", "true");
    return svg;
  }
  const img = document.createElement("img");
  img.className = "sketch";
  img.alt = "";
  img.dataset.sketch = name;
  if (window.LandscapeProps) _uiPaintSketch(img);
  return img;
}

/** Màn trống: một hình nét phác, câu đang trống gì, câu làm sao để có, một nút. */
function _uiRenderEmpty({ picture = "lotus", title = "", body = "", buttonLabel = null, onButton = null } = {}) {
  const wrap = document.createElement("div");
  wrap.className = "empty";
  wrap.appendChild(_uiBuildSketch(picture));
  const t = document.createElement("div");
  t.className = "empty-t";
  t.textContent = title;
  wrap.appendChild(t);
  if (body) {
    const p = document.createElement("p");
    p.textContent = body;
    wrap.appendChild(p);
  }
  if (buttonLabel) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn";
    btn.textContent = buttonLabel;
    if (typeof onButton === "function") btn.addEventListener("click", onButton);
    wrap.appendChild(btn);
  }
  return wrap;
}

/**
 * Dòng sông chạy dọc một danh sách (DESIGN §9.0): phần đã đi là nét liền, phần chưa đi là nét phác.
 * Mỗi mục là một bến, trạng thái ở data-stop: done, todo, now (thuyền) hoặc wait (hoa đăng chờ bạn).
 * Hình chỉ để nhìn, nên mục nào cũng phải có chữ nói trạng thái của nó.
 */
const _uiRiverSizes =
  typeof ResizeObserver === "function"
    ? new ResizeObserver((entries) => entries.forEach((entry) => _uiDrawRiver(entry.target)))
    : null;

function _uiMakeRiver(list) {
  list.classList.add("river");
  _uiRiverSizes?.observe(list);
}

function _uiDrawRiver(list) {
  list.querySelector(":scope > .river-water")?.remove();
  const stops = [...list.children].filter((el) => el.dataset.stop);
  if (!stops.length || !list.offsetParent || !window.LandscapeProps) return;
  const night = document.documentElement.getAttribute("data-theme") === "dark";
  const isSteps = list.classList.contains("steps");
  const top = list.getBoundingClientRect().top;
  const points = stops.map((el, i) => {
    const box = el.getBoundingClientRect();
    return {
      x: 20 + 6 * Math.sin(i * 1.9 + (isSteps ? 2 : 0.4)),
      // mục cao cả đoạn văn (data-stop-y) thì bến đứng ngang tên mục, không ở giữa
      y: box.top - top + (isSteps ? 11 : Number(el.dataset.stopY) || box.height / 2),
      stop: el.dataset.stop,
    };
  });
  const ahead = points.findIndex((p) => p.stop === "wait" || p.stop === "todo");
  const here = points.findIndex((p) => p.stop === "now");
  const passed = Math.max(ahead < 0 ? points.length : ahead, isSteps ? here + 1 : 0);
  // mục lục là một khúc giữa dòng: nước chảy vào từ trên và chảy tiếp xuống dưới
  const source = isSteps ? [] : [{ x: 14, y: 0 }];
  const mouth = isSteps ? [] : [{ x: 26, y: list.offsetHeight }];
  const travelled = [...source, ...points.slice(0, passed)];
  const rest = [...travelled.slice(-1), ...points.slice(passed), ...mouth];
  const curve = (path) =>
    path
      .map((p, i) => {
        if (!i) return `M${p.x} ${p.y}`;
        const from = path[i - 1];
        const bend = (p.y - from.y) / 2;
        return `C${from.x} ${from.y + bend} ${p.x} ${p.y - bend} ${p.x} ${p.y}`;
      })
      .join("");

  const water = document.createElement("li");
  water.className = "river-water";
  water.setAttribute("role", "presentation");
  water.setAttribute("aria-hidden", "true");
  const svg = document.createElementNS(_UI_SVG_NS, "svg");
  const draw = (tag, cls, attributes) => {
    const el = document.createElementNS(_UI_SVG_NS, tag);
    el.setAttribute("class", cls);
    for (const [name, value] of Object.entries(attributes)) el.setAttribute(name, String(value));
    svg.appendChild(el);
  };
  draw("path", "river-ahead", { d: curve(rest) });
  draw("path", "river-passed", { d: curve(travelled) });
  water.appendChild(svg);
  for (const p of points) {
    if (p.stop === "now" || p.stop === "wait") {
      const isBoat = p.stop === "now";
      const height = isBoat ? 24 : 34;
      const img = document.createElement("img");
      img.alt = "";
      img.src = window.LandscapeProps.propImageUrl(isBoat ? "boat" : "lantern", night, height * 3);
      img.style.height = `${height}px`;
      img.style.left = `${p.x}px`;
      img.style.top = `${p.y - (isBoat ? 14 : 22)}px`;
      water.appendChild(img);
    } else {
      draw("circle", `river-stop${p.stop === "todo" ? " is-ahead" : ""}`, { cx: p.x, cy: p.y, r: 4 });
    }
  }
  list.prepend(water);
}

function _uiPaintProp(img) {
  const night = document.documentElement.getAttribute("data-theme") === "dark";
  img.src = window.LandscapeProps.propImageUrl(img.dataset.prop, night, 102);
}

/**
 * Khúc sông ngang ở đầu một việc nhiều phần (DESIGN §9.7), dùng ở Sách mới và Thiết lập sách.
 * Mỗi phần là một bến: { title, note, state, status, isLocked }. `state` là done (đặc), todo (nét phác)
 * hoặc wait (hoa đăng, đang chờ tác giả); bến thứ `current` luôn là con thuyền. `note` là dòng chữ
 * nhỏ dưới tên. `status` nói trạng thái cho máy đọc màn hình, bỏ trống khi `note` đã nói rồi.
 */
function _uiRenderStops({ label, stops, current, onPick }) {
  const nav = document.createElement("nav");
  nav.className = "stops";
  nav.setAttribute("aria-label", label);
  nav.style.setProperty("--stops", String(stops.length));

  // Mỗi bến rộng 100 đơn vị, chia tám khúc nhỏ, nên điểm thứ 4 của mỗi bến đứng đúng giữa bến.
  const waterY = (i) => 16 + 6 * Math.sin(i * 0.3875 + 1) * Math.cos(i * 0.1625);
  const line = (last) =>
    Array.from({ length: last + 1 }, (_, i) => `${i ? "L" : "M"}${i * 12.5} ${waterY(i).toFixed(1)}`).join(" ");
  const svg = document.createElementNS(_UI_SVG_NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${stops.length * 100} 32`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-hidden", "true");
  for (const [cls, last] of [["river-ahead", stops.length * 8], ["river-passed", current * 8 + 4]]) {
    const path = document.createElementNS(_UI_SVG_NS, "path");
    path.setAttribute("class", cls);
    path.setAttribute("d", line(last));
    svg.appendChild(path);
  }
  nav.appendChild(svg);

  const list = document.createElement("ol");
  stops.forEach((stop, i) => {
    const li = document.createElement("li");
    const mark = document.createElement("span");
    mark.className = "stop-mark";
    mark.setAttribute("aria-hidden", "true");
    mark.style.setProperty("--water-dy", `${(waterY(i * 8 + 4) - 16).toFixed(1)}px`);
    const prop = i === current ? "boat" : stop.state === "wait" ? "lantern" : "";
    if (prop) {
      const img = document.createElement("img");
      img.alt = "";
      img.dataset.prop = prop;
      if (window.LandscapeProps) _uiPaintProp(img);
      mark.appendChild(img);
    } else {
      const dot = document.createElement("i");
      if (stop.state === "done") dot.className = "is-done";
      mark.appendChild(dot);
    }
    const btn = document.createElement("button");
    btn.type = "button";
    btn.disabled = Boolean(stop.isLocked);
    if (i === current) btn.setAttribute("aria-current", "step");
    const name = document.createElement("b");
    name.textContent = stop.title;
    btn.appendChild(name);
    if (stop.status) {
      const status = document.createElement("span");
      status.className = "sr";
      status.textContent = `, ${stop.status}. `;
      btn.appendChild(status);
    }
    const note = document.createElement("small");
    note.textContent = stop.note;
    if (stop.state === "wait") note.className = "is-wait";
    btn.appendChild(note);
    btn.addEventListener("click", () => {
      if (i !== current) onPick(i);
    });
    li.append(mark, btn);
    list.appendChild(li);
  });
  nav.appendChild(list);
  return nav;
}

/**
 * Thanh đáy luôn thấy của việc nhiều phần: một nút bên trái, các nút còn lại bên phải.
 * Đặt làm con cuối của khung màn; khung ấy mang lớp `has-foot-bar` để thanh nằm sát đáy cả khi trang ngắn.
 */
function _uiRenderFootBar(leftBtn, ...rightBtns) {
  const bar = document.createElement("div");
  bar.className = "savebar foot-bar";
  const spacer = document.createElement("span");
  spacer.className = "spacer";
  bar.append(leftBtn, spacer, ...rightBtns);
  return bar;
}

/** Dựng lại một phần màn mà ô đang gõ vẫn giữ con trỏ và vị trí (tìm lại ô theo id). */
function _uiKeepFocus(root, redraw, mapId = (id) => id) {
  const act = document.activeElement;
  const actId = act && act.id && root.contains(act) ? act.id : "";
  const start = actId ? act.selectionStart : null;
  const end = actId ? act.selectionEnd : null;
  redraw();
  if (!actId) return;
  const next = document.getElementById(mapId(actId));
  if (!next || next === act) return;
  next.focus({ preventScroll: true });
  if (typeof start === "number" && typeof next.setSelectionRange === "function") {
    next.setSelectionRange(start, end);
  }
}

/** Nút vừa bấm bị khóa hay biến mất làm con trỏ rơi mất thì đưa nó vào chỗ đầu tiên còn dùng được. */
function _uiRestoreFocus(...targets) {
  const now = document.activeElement;
  if (now && now !== document.body && document.contains(now) && !now.disabled) return;
  const target = targets.find((el) => el && !el.disabled);
  if (target) target.focus({ preventScroll: true });
}

function _uiRenderSkeleton(lines = 3) {
  const wrap = document.createElement("div");
  wrap.className = "skel";
  wrap.setAttribute("aria-label", "Đang tải");
  for (let idx = 0; idx < lines; idx += 1) {
    wrap.appendChild(document.createElement("i"));
  }
  return wrap;
}

function _uiRenderLoadError({ timeText = "", onReload = null, contentNode = null } = {}) {
  const wrap = document.createElement("div");
  wrap.style.display = "grid";
  wrap.style.gap = "10px";
  const msg = _uiRenderMessage({
    kind: "warn",
    title: "Chưa tải được bản mới của danh sách.",
    body: timeText ? `Đang hiện bản lúc ${timeText}.` : "Đang hiện bản trước đó.",
    buttonLabel: "Tải lại",
    onButton: onReload,
  });
  wrap.appendChild(msg);
  if (contentNode) wrap.appendChild(contentNode);
  return wrap;
}

function _uiRenderCollapsible({
  title = "",
  kindTag = "",
  summary = "",
  bodyNode = null,
  open = false,
  onToggle = null,
} = {}) {
  const row = document.createElement("div");
  row.className = `srow${open ? " is-open" : ""}`;

  const headerBtn = document.createElement("button");
  headerBtn.type = "button";
  headerBtn.className = "srow-h";
  headerBtn.setAttribute("aria-expanded", open ? "true" : "false");
  headerBtn.appendChild(_uiCreateIcon("i-chev", "ic ic-sm chev"));

  const tSpan = document.createElement("span");
  tSpan.className = "srow-t";
  tSpan.textContent = title;
  headerBtn.appendChild(tSpan);

  const xSpan = document.createElement("span");
  xSpan.className = "srow-x";
  xSpan.textContent = summary;
  headerBtn.appendChild(xSpan);

  const rSpan = document.createElement("span");
  rSpan.className = "srow-r";
  if (kindTag) {
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = kindTag;
    rSpan.appendChild(tag);
  }
  headerBtn.appendChild(rSpan);

  const body = document.createElement("div");
  body.className = "srow-b";
  if (bodyNode) body.appendChild(bodyNode);

  headerBtn.addEventListener("click", () => {
    const isNowOpen = row.classList.toggle("is-open");
    headerBtn.setAttribute("aria-expanded", isNowOpen ? "true" : "false");
    if (isNowOpen) {
      _uiFitClamps(row);
      row.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea);
    }
    if (typeof onToggle === "function") onToggle(isNowOpen);
  });

  row.appendChild(headerBtn);
  row.appendChild(body);
  return row;
}

function _uiRenderField({
  id = "",
  label = "",
  infoKey = null,
  multiline = false,
  value = "",
  placeholder = "",
  cap = 0,
  error = "",
  onInput = null,
} = {}) {
  const fieldId = id || _uiNextId("fld");
  const wrap = document.createElement("div");
  wrap.className = "field";

  const lbl = document.createElement("label");
  lbl.className = "f-label";
  lbl.setAttribute("for", fieldId);
  lbl.appendChild(document.createTextNode(label));
  if (infoKey) {
    lbl.appendChild(_uiCreateInfoButton(infoKey, label));
  }
  wrap.appendChild(lbl);

  const input = document.createElement(multiline ? "textarea" : "input");
  input.id = fieldId;
  input.className = multiline ? "textarea autogrow" : "input";
  input.value = value ?? "";
  if (placeholder) input.placeholder = placeholder;
  if (cap > 0) input.dataset.cap = String(cap);
  wrap.appendChild(input);

  let counterEl = null;
  if (multiline || cap > 0) {
    const help = document.createElement("div");
    help.className = "f-help";
    counterEl = document.createElement("span");
    counterEl.className = "counter";
    counterEl.dataset.for = fieldId;
    help.appendChild(counterEl);
    wrap.appendChild(help);
    _uiUpdateCounter(counterEl, input, cap);
  }

  let errEl = null;
  if (error) {
    const errId = `${fieldId}-err`;
    input.setAttribute("aria-invalid", "true");
    input.setAttribute("aria-describedby", errId);
    errEl = document.createElement("div");
    errEl.className = "f-error";
    errEl.id = errId;
    errEl.appendChild(_uiCreateIcon("i-warn", "ic ic-sm"));
    errEl.appendChild(document.createTextNode(error));
    wrap.appendChild(errEl);
  }

  input.addEventListener("input", () => {
    if (multiline) _uiAutoGrowTextarea(input);
    if (counterEl) _uiUpdateCounter(counterEl, input, cap);
    if (typeof onInput === "function") onInput(input.value, input);
  });

  return { wrap, input, counterEl, errEl };
}

function _uiRenderSegmented({ label = "", infoKey = null, options = [], value = "", onChange = null } = {}) {
  const wrap = document.createElement("div");
  wrap.className = "field";

  const lbl = document.createElement("span");
  lbl.className = "f-label";
  lbl.appendChild(document.createTextNode(label));
  if (infoKey) lbl.appendChild(_uiCreateInfoButton(infoKey, label));
  wrap.appendChild(lbl);

  const seg = document.createElement("div");
  seg.className = "seg";
  seg.setAttribute("role", "group");
  seg.setAttribute("aria-label", label);

  let currentVal = value;
  const buttons = [];
  for (const opt of options) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = opt.label;
    btn.dataset.value = opt.value;
    btn.setAttribute("aria-pressed", opt.value === currentVal ? "true" : "false");
    btn.addEventListener("click", () => {
      currentVal = opt.value;
      for (const b of buttons) {
        b.setAttribute("aria-pressed", b === btn ? "true" : "false");
      }
      if (typeof onChange === "function") onChange(currentVal);
    });
    buttons.push(btn);
    seg.appendChild(btn);
  }
  wrap.appendChild(seg);
  return wrap;
}

function _uiRenderSwitch({ label = "", checked = false, onChange = null } = {}) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ui-switch";
  btn.setAttribute("role", "switch");
  btn.setAttribute("aria-checked", checked ? "true" : "false");

  const track = document.createElement("span");
  track.className = "track";
  track.setAttribute("aria-hidden", "true");
  btn.appendChild(track);
  btn.appendChild(document.createTextNode(label));

  const st = document.createElement("span");
  st.className = "state";
  st.textContent = checked ? "Bật" : "Tắt";
  btn.appendChild(st);

  btn.addEventListener("click", () => {
    const next = btn.getAttribute("aria-checked") !== "true";
    btn.setAttribute("aria-checked", next ? "true" : "false");
    st.textContent = next ? "Bật" : "Tắt";
    if (typeof onChange === "function") onChange(next);
  });
  return btn;
}

function _uiSyncScreenEditingState(node, preferredEditor = undefined) {
  if (!node) return;
  const screen =
    typeof node.closest === "function"
      ? node.closest(".screen")
      : null;
  if (!screen) return;

  const isEditorVisible = (ed) => Boolean(ed && !ed.hidden);

  const allEditors = [...screen.querySelectorAll(".fb-edit")];
  const visibleEditors = allEditors.filter(isEditorVisible);
  const anyEditing = allEditors.length > 0;
  screen.classList.toggle("is-editing", anyEditing);

  const isInsideAnyEditor = (el) => {
    for (const ed of allEditors) {
      if (ed === el) return true;
      if (typeof ed.contains === "function" && ed.contains(el)) return true;
    }
    return false;
  };

  if (preferredEditor === null) {
    if (screen._uiActiveEditor && !visibleEditors.includes(screen._uiActiveEditor)) {
      screen._uiActiveEditor = null;
    } else if (preferredEditor === null && !allEditors.includes(screen._uiActiveEditor)) {
      screen._uiActiveEditor = null;
    }
  } else if (preferredEditor && visibleEditors.includes(preferredEditor)) {
    screen._uiActiveEditor = preferredEditor;
  }

  let chosenEditor =
    screen._uiActiveEditor && visibleEditors.includes(screen._uiActiveEditor)
      ? screen._uiActiveEditor
      : visibleEditors[visibleEditors.length - 1] || null;
  screen._uiActiveEditor = chosenEditor;

  if (anyEditing) {
    const externalPrimaries = [...screen.querySelectorAll(".btn-primary")];
    for (const btn of externalPrimaries) {
      if (!isInsideAnyEditor(btn)) {
        btn.classList.remove("btn-primary");
        btn.setAttribute("data-was-primary", "true");
      }
    }
    for (const ed of allEditors) {
      const saveBtns = ed.querySelectorAll('[data-edit-save="true"]');
      const makePrimary = Boolean(chosenEditor && ed === chosenEditor);
      for (const sBtn of saveBtns) {
        sBtn.classList.toggle("btn-primary", makePrimary);
      }
    }
  } else {
    screen._uiActiveEditor = null;
    const demotedBtns = [...screen.querySelectorAll('[data-was-primary="true"]')];
    for (const btn of demotedBtns) {
      btn.classList.add("btn-primary");
      btn.removeAttribute("data-was-primary");
    }
  }
}

/**
 * Khối xem chữ dài 3 dòng + Xem thêm và sửa tại chỗ (5.1.5).
 * Giữ xuống dòng, giữ nháp khi vẽ lại, không chốt phím khi đang gõ bộ gõ (isComposing),
 * chuyển nút chính sang Lưu tại khối và trả lại khi kết thúc.
 */
function _uiRenderInlineEditable({
  key = "field",
  label = "",
  infoKey = null,
  value = "",
  cap = 0,
  emptyLabel = "Chưa ghi.",
  emptyActionLabel = "Viết mục này",
  draftStore = null,
  beforeSave = null,
  onSave = null,
  onEditChange = null,
} = {}) {
  const block = document.createElement("div");
  block.className = "fb";
  block.dataset.key = key;
  let currentText = String(value ?? "");
  let isEditing = Boolean(draftStore && Object.prototype.hasOwnProperty.call(draftStore, key));
  let isComposing = false;

  const syncScreenEditingState = (preferredEditor) => {
    _uiSyncScreenEditingState(block, preferredEditor);
  };

  const render = (shouldFocus = false) => {
    block.replaceChildren();
    const head = document.createElement("div");
    head.className = "fb-h";
    const lbl = document.createElement("span");
    lbl.className = "label-sm";
    lbl.textContent = label;
    head.appendChild(lbl);
    if (infoKey) head.appendChild(_uiCreateInfoButton(infoKey, label));
    const sp = document.createElement("span");
    sp.className = "spacer";
    head.appendChild(sp);

    if (!isEditing && currentText) {
      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "btn btn-sm";
      editBtn.appendChild(_uiCreateIcon("i-pen", "ic ic-sm"));
      editBtn.appendChild(document.createTextNode("Sửa"));
      editBtn.addEventListener("click", () => {
        isEditing = true;
        if (draftStore) draftStore[key] = currentText;
        render(true);
        if (typeof onEditChange === "function") onEditChange(true);
      });
      head.appendChild(editBtn);
    }
    block.appendChild(head);

    if (isEditing) {
      const edWrap = document.createElement("div");
      edWrap.className = "fb-edit";
      const taId = _uiNextId(`ed-${key}`);
      const srLbl = document.createElement("label");
      srLbl.className = "sr";
      srLbl.setAttribute("for", taId);
      srLbl.textContent = label;
      const ta = document.createElement("textarea");
      ta.className = "textarea autogrow";
      ta.id = taId;
      if (cap > 0) ta.dataset.cap = String(cap);
      ta.value =
        draftStore && Object.prototype.hasOwnProperty.call(draftStore, key)
          ? draftStore[key]
          : currentText;

      const foot = document.createElement("div");
      foot.className = "fb-foot";
      const counter = document.createElement("span");
      counter.className = "counter f-help";
      counter.dataset.for = taId;
      _uiUpdateCounter(counter, ta, cap);

      const footSp = document.createElement("span");
      footSp.className = "spacer";

      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "btn btn-sm";
      cancelBtn.textContent = "Thôi";

      const saveBtn = document.createElement("button");
      saveBtn.type = "button";
      saveBtn.className = "btn btn-sm btn-primary";
      saveBtn.setAttribute("data-edit-save", "true");
      saveBtn.textContent = "Lưu";

      const commitSave = async () => {
        if (isComposing || saveBtn.disabled) return;
        if (beforeSave) {
          saveBtn.disabled = true;
          try {
            if (!await beforeSave(ta.value)) return;
          } catch (err) {
            showToast(_uiGetUserErrorText(err), true);
            return;
          } finally {
            saveBtn.disabled = false;
          }
        }
        currentText = ta.value;
        isEditing = false;
        if (draftStore) delete draftStore[key];
        render(false);
        syncScreenEditingState(null);
        if (typeof onSave === "function") onSave(currentText);
        if (typeof onEditChange === "function") onEditChange(false);
      };

      const cancelEdit = () => {
        isEditing = false;
        if (draftStore) delete draftStore[key];
        render(false);
        syncScreenEditingState(null);
        if (typeof onEditChange === "function") onEditChange(false);
      };

      const activateInlineEditor = (ev) => {
        if (
          ev &&
          ev.target &&
          (ev.target === cancelBtn ||
            ev.target === saveBtn ||
            cancelBtn.contains(ev.target) ||
            saveBtn.contains(ev.target))
        ) {
          return;
        }
        syncScreenEditingState(edWrap);
      };
      edWrap.addEventListener("focusin", activateInlineEditor);
      edWrap.addEventListener("mousedown", activateInlineEditor);
      edWrap.addEventListener("click", activateInlineEditor);
      ta.addEventListener("focus", () => syncScreenEditingState(edWrap));

      ta.addEventListener("compositionstart", () => {
        isComposing = true;
      });
      ta.addEventListener("compositionend", () => {
        isComposing = false;
        if (draftStore) draftStore[key] = ta.value;
        _uiAutoGrowTextarea(ta);
        _uiUpdateCounter(counter, ta, cap);
      });
      ta.addEventListener("input", () => {
        if (draftStore) draftStore[key] = ta.value;
        _uiAutoGrowTextarea(ta);
        _uiUpdateCounter(counter, ta, cap);
      });
      ta.addEventListener("keydown", (ev) => {
        if (ev.isComposing || isComposing || ev.keyCode === 229) return;
        if ((ev.ctrlKey || ev.metaKey) && ev.key === "Enter") {
          ev.preventDefault();
          commitSave();
        }
      });

      cancelBtn.addEventListener("click", cancelEdit);
      saveBtn.addEventListener("click", commitSave);

      foot.appendChild(counter);
      foot.appendChild(footSp);
      foot.appendChild(cancelBtn);
      foot.appendChild(saveBtn);
      edWrap.appendChild(srLbl);
      edWrap.appendChild(ta);
      edWrap.appendChild(foot);
      block.appendChild(edWrap);
      _uiAutoGrowTextarea(ta);
      syncScreenEditingState(shouldFocus ? edWrap : undefined);
      if (shouldFocus) ta.focus();
      return;
    }

    if (currentText) {
      const view = document.createElement("div");
      view.className = "fb-view";
      const p = document.createElement("p");
      p.className = "prose clamp";
      p.setAttribute("data-author-content", "true");
      p.textContent = currentText;
      const moreBtn = document.createElement("button");
      moreBtn.type = "button";
      moreBtn.className = "btn btn-quiet clamp-more";
      moreBtn.style.padding = "0";
      moreBtn.dataset.act = "clamp";
      moreBtn.textContent = "Xem thêm";
      moreBtn.addEventListener("click", () => {
        const full = view.classList.toggle("is-full");
        moreBtn.textContent = full ? "Thu gọn" : "Xem thêm";
      });
      view.appendChild(p);
      view.appendChild(moreBtn);
      block.appendChild(view);
      _uiFitClamps(block);
    } else {
      const empty = document.createElement("div");
      empty.className = "fb-empty";
      empty.appendChild(document.createTextNode(`${emptyLabel} `));
      const addLink = document.createElement("button");
      addLink.type = "button";
      addLink.className = "link";
      addLink.textContent = emptyActionLabel;
      addLink.addEventListener("click", () => {
        isEditing = true;
        if (draftStore) draftStore[key] = "";
        render(true);
        if (typeof onEditChange === "function") onEditChange(true);
      });
      empty.appendChild(addLink);
      block.appendChild(empty);
    }
    syncScreenEditingState();
  };

  render(false);
  block._uiRerender = () => render(false);
  return block;
}

/* ==========================================================================
   GĐ8b-NV02 — Tiện ích dùng chung: SHA-256 NFC, so hai bản, khung xương, thông báo
   ========================================================================== */

const _SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function _sha256Hex(rawText) {
  const nfcText = String(rawText ?? "").normalize("NFC");
  const bytes = typeof TextEncoder !== "undefined"
    ? new TextEncoder().encode(nfcText)
    : Array.from(unescape(encodeURIComponent(nfcText)), (ch) => ch.charCodeAt(0));
  const len = bytes.length;
  const bitLenHi = Math.floor((len * 8) / 0x100000000);
  const bitLenLo = (len * 8) >>> 0;
  const totalLen = Math.ceil((len + 9) / 64) * 64;
  const buf = new Uint8Array(totalLen);
  buf.set(bytes);
  buf[len] = 0x80;
  const view = new DataView(buf.buffer);
  view.setUint32(totalLen - 8, bitLenHi, false);
  view.setUint32(totalLen - 4, bitLenLo, false);

  const h = new Uint32Array([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ]);
  const w = new Uint32Array(64);
  const rotr = (x, n) => (x >>> n) | (x << (32 - n));

  for (let offset = 0; offset < totalLen; offset += 64) {
    for (let i = 0; i < 16; i += 1) {
      w[i] = view.getUint32(offset + i * 4, false);
    }
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = h[0], b = h[1], c = h[2], d = h[3];
    let e = h[4], f = h[5], g = h[6], hh = h[7];
    for (let i = 0; i < 64; i += 1) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ ((~e) & g);
      const temp1 = (hh + S1 + ch + _SHA256_K[i] + w[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;
      hh = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    h[0] = (h[0] + a) >>> 0;
    h[1] = (h[1] + b) >>> 0;
    h[2] = (h[2] + c) >>> 0;
    h[3] = (h[3] + d) >>> 0;
    h[4] = (h[4] + e) >>> 0;
    h[5] = (h[5] + f) >>> 0;
    h[6] = (h[6] + g) >>> 0;
    h[7] = (h[7] + hh) >>> 0;
  }

  let out = "";
  for (let i = 0; i < 8; i += 1) {
    out += h[i].toString(16).padStart(8, "0");
  }
  return out;
}

const _notifiedWaitingKeys = new Set();

function _uiNotifyWaiting(run) {
  if (!run || !run.id) return false;
  let enabled = false;
  try {
    enabled = localStorage.getItem("novelapp_notify_waiting") === "on";
  } catch (_e) {
    enabled = false;
  }
  if (!enabled) return false;
  if (typeof document !== "undefined" && !document.hidden) {
    return false;
  }
  if (typeof Notification === "undefined" || Notification.permission !== "granted") {
    return false;
  }
  const status = String(run.status || "");
  if (status !== "awaiting_outline_approval" && status !== "error") {
    return false;
  }
  const isStopped =
    run.error_kind === "stopped" ||
    run.error_code === "ai_err_stopped" ||
    run.error === "Đã dừng theo yêu cầu.";
  if (status === "error" && isStopped) {
    return false;
  }

  const dedupeKey = `${run.id}:${status}:${run.failed_status || ""}`;
  if (_notifiedWaitingKeys.has(dedupeKey)) {
    return false;
  }
  _notifiedWaitingKeys.add(dedupeKey);

  const chNum = run.chapter_number || run.chapter_id || "";
  const stepMap = {
    outlining: "Lập dàn ý",
    briefing: "Chuẩn bị",
    drafting: "Viết chương",
    refining: "Sửa văn",
    summarizing: "Ghi biên niên",
    updating_state: "Cập nhật sổ",
  };
  const stepLabel = stepMap[String(run.failed_status || "")] || "đang chạy";
  let title = "";
  let body = "";
  if (status === "awaiting_outline_approval") {
    const msg =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("run_now_waiting", { n: chNum })
        : { title: `Dàn ý chương ${chNum} đã xong. Bạn đọc rồi duyệt để AI viết tiếp.`, body: "" };
    title = msg.title;
    body = msg.body || "";
  } else {
    const resolved =
      typeof _uiResolveWritingRunError === "function"
        ? _uiResolveWritingRunError(run)
        : { title: "Lượt viết dừng vì lỗi." };
    const msg =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("run_now_error", { n: chNum, step: stepLabel, reason: resolved.title })
        : { title: `Lượt viết chương ${chNum} dừng ở bước ${stepLabel}.`, body: "" };
    title = msg.title;
    body = msg.body || "";
  }

  try {
    const notif = new Notification(title, { body });
    notif.onclick = () => {
      if (typeof window.focus === "function") {
        window.focus();
      }
      if (run.chapter_id) {
        navigateTo(`#/chapters/${run.chapter_id}/edit`);
      }
    };
    return true;
  } catch (_err) {
    return false;
  }
}

function _uiSplitParagraphs(text) {
  const norm = String(text ?? "").replace(/\r\n/g, "\n").normalize("NFC");
  if (!norm.trim()) return [];
  const blocks = norm.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
  if (blocks.length > 1) return blocks;
  return norm.split("\n").map((p) => p.trim()).filter(Boolean);
}

function _uiDiffParagraphs(leftParas, rightParas) {
  const a = Array.isArray(leftParas) ? leftParas : [];
  const b = Array.isArray(rightParas) ? rightParas : [];
  let prefix = 0;
  while (prefix < a.length && prefix < b.length && a[prefix] === b[prefix]) {
    prefix += 1;
  }
  let suffix = 0;
  while (
    suffix < a.length - prefix &&
    suffix < b.length - prefix &&
    a[a.length - 1 - suffix] === b[b.length - 1 - suffix]
  ) {
    suffix += 1;
  }

  const midA = a.slice(prefix, a.length - suffix);
  const midB = b.slice(prefix, b.length - suffix);
  const rawOps = [];

  for (let i = 0; i < prefix; i += 1) {
    rawOps.push({ type: "equal", leftIndex: i, rightIndex: i, left: a[i], right: b[i] });
  }

  const m = midA.length;
  const n = midB.length;
  if (m === 0 && n === 0) {
    // Không có đoạn ở giữa
  } else if (m === 0) {
    for (let j = 0; j < n; j += 1) {
      rawOps.push({ type: "insert", rightIndex: prefix + j, left: "", right: midB[j] });
    }
  } else if (n === 0) {
    for (let i = 0; i < m; i += 1) {
      rawOps.push({ type: "delete", leftIndex: prefix + i, left: midA[i], right: "" });
    }
  } else if (m * n <= 2000000) {
    const stride = n + 1;
    const dp = new Int32Array((m + 1) * stride);
    for (let i = m - 1; i >= 0; i -= 1) {
      const rowOff = i * stride;
      const nextRowOff = (i + 1) * stride;
      for (let j = n - 1; j >= 0; j -= 1) {
        if (midA[i] === midB[j]) {
          dp[rowOff + j] = dp[nextRowOff + j + 1] + 1;
        } else {
          const down = dp[nextRowOff + j];
          const right = dp[rowOff + j + 1];
          dp[rowOff + j] = down >= right ? down : right;
        }
      }
    }
    let i = 0;
    let j = 0;
    while (i < m && j < n) {
      if (midA[i] === midB[j]) {
        rawOps.push({
          type: "equal",
          leftIndex: prefix + i,
          rightIndex: prefix + j,
          left: midA[i],
          right: midB[j],
        });
        i += 1;
        j += 1;
      } else if (dp[(i + 1) * stride + j] >= dp[i * stride + j + 1]) {
        rawOps.push({ type: "delete", leftIndex: prefix + i, left: midA[i], right: "" });
        i += 1;
      } else {
        rawOps.push({ type: "insert", rightIndex: prefix + j, left: "", right: midB[j] });
        j += 1;
      }
    }
    while (i < m) {
      rawOps.push({ type: "delete", leftIndex: prefix + i, left: midA[i], right: "" });
      i += 1;
    }
    while (j < n) {
      rawOps.push({ type: "insert", rightIndex: prefix + j, left: "", right: midB[j] });
      j += 1;
    }
  } else {
    const minLen = Math.min(m, n);
    for (let k = 0; k < minLen; k += 1) {
      if (midA[k] === midB[k]) {
        rawOps.push({
          type: "equal",
          leftIndex: prefix + k,
          rightIndex: prefix + k,
          left: midA[k],
          right: midB[k],
        });
      } else {
        rawOps.push({ type: "delete", leftIndex: prefix + k, left: midA[k], right: "" });
        rawOps.push({ type: "insert", rightIndex: prefix + k, left: "", right: midB[k] });
      }
    }
    for (let k = minLen; k < m; k += 1) {
      rawOps.push({ type: "delete", leftIndex: prefix + k, left: midA[k], right: "" });
    }
    for (let k = minLen; k < n; k += 1) {
      rawOps.push({ type: "insert", rightIndex: prefix + k, left: "", right: midB[k] });
    }
  }

  for (let s = 0; s < suffix; s += 1) {
    const li = a.length - suffix + s;
    const ri = b.length - suffix + s;
    rawOps.push({ type: "equal", leftIndex: li, rightIndex: ri, left: a[li], right: b[ri] });
  }

  const ops = [];
  let delBuf = [];
  let insBuf = [];
  const flushBuffers = () => {
    const paired = Math.min(delBuf.length, insBuf.length);
    for (let p = 0; p < paired; p += 1) {
      ops.push({
        type: "replace",
        leftIndex: delBuf[p].leftIndex,
        rightIndex: insBuf[p].rightIndex,
        left: delBuf[p].left,
        right: insBuf[p].right,
      });
    }
    for (let p = paired; p < delBuf.length; p += 1) {
      ops.push(delBuf[p]);
    }
    for (let p = paired; p < insBuf.length; p += 1) {
      ops.push(insBuf[p]);
    }
    delBuf = [];
    insBuf = [];
  };

  for (const op of rawOps) {
    if (op.type === "delete") {
      delBuf.push(op);
    } else if (op.type === "insert") {
      insBuf.push(op);
    } else {
      flushBuffers();
      ops.push(op);
    }
  }
  flushBuffers();
  return ops;
}

function _uiTokenizeEditorLinesForMirror(text) {
  const norm = String(text ?? "").replace(/\r\n/g, "\n");
  if (!norm) return [];
  const blocks = norm.normalize("NFC").split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
  const useParagraphBlocks = blocks.length > 1;
  const rawLines = norm.split("\n");
  const tokens = [];
  let paraIdx = 0;

  if (!useParagraphBlocks) {
    for (const line of rawLines) {
      if (line.trim() !== "") {
        tokens.push({ kind: "para", paraIndex: paraIdx, rawText: line });
        paraIdx += 1;
      } else {
        tokens.push({ kind: "blank", rawText: line });
      }
    }
    return tokens;
  }

  let curLines = [];
  const flushPara = () => {
    if (curLines.length === 0) return;
    tokens.push({ kind: "para", paraIndex: paraIdx, rawText: curLines.join("\n") });
    paraIdx += 1;
    curLines = [];
  };
  for (const line of rawLines) {
    if (line.trim() !== "") {
      curLines.push(line);
    } else {
      flushPara();
      tokens.push({ kind: "blank", rawText: line });
    }
  }
  flushPara();
  return tokens;
}

function _uiCountChangedParagraphs(baseText, draftText) {
  const a = _uiSplitParagraphs(baseText);
  const b = _uiSplitParagraphs(draftText);
  const ops = _uiDiffParagraphs(a, b);
  let changed = 0;
  for (const op of ops) {
    if (op.type !== "equal") {
      changed += 1;
    }
  }
  return changed || (String(baseText ?? "") !== String(draftText ?? "") ? 1 : 0);
}

function _uiBuildDiffDrawerContent({
  leftLabel = "Bản trước",
  rightLabel = "Bản mới",
  leftText = "",
  rightText = "",
} = {}) {
  const wrap = document.createElement("div");
  const noteMsg =
    typeof _uiGetMessage === "function"
      ? _uiGetMessage("sf_diff_note").title
      : "Chỉ hiện đoạn khác nhau; đoạn giống nhau gập lại.";
  const noteEl = document.createElement("p");
  noteEl.className = "small";
  noteEl.textContent = noteMsg;
  wrap.appendChild(noteEl);

  const leftParas = _uiSplitParagraphs(leftText);
  const rightParas = _uiSplitParagraphs(rightText);
  const ops = _uiDiffParagraphs(leftParas, rightParas);
  let sameStart = null;
  let sameEnd = null;
  let hasDiff = false;

  const flushSame = () => {
    if (sameStart === null) return;
    const rangeLabel = sameStart === sameEnd ? String(sameStart) : `${sameStart}–${sameEnd}`;
    const sameText =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("sf_diff_same", { k: rangeLabel }).title
        : `Đoạn ${rangeLabel} giống nhau.`;
    const p = document.createElement("p");
    p.className = "small";
    p.textContent = sameText;
    wrap.appendChild(p);
    sameStart = null;
    sameEnd = null;
  };

  for (const op of ops) {
    if (op.type === "equal") {
      const idx1 = op.leftIndex + 1;
      if (sameStart === null) sameStart = idx1;
      sameEnd = idx1;
      continue;
    }
    flushSame();
    hasDiff = true;
    const cmp = document.createElement("div");
    cmp.className = "cmp";

    const colL = document.createElement("div");
    colL.className = "cmp-col";
    const lblL = document.createElement("span");
    lblL.className = "label-sm";
    lblL.textContent = leftLabel;
    colL.appendChild(lblL);
    const pL = document.createElement("p");
    if (op.left) {
      pL.className = "chg";
      pL.textContent = op.left;
    } else {
      pL.className = "none";
      pL.textContent = "(trống)";
    }
    colL.appendChild(pL);

    const colR = document.createElement("div");
    colR.className = "cmp-col after";
    const lblR = document.createElement("span");
    lblR.className = "label-sm";
    lblR.textContent = rightLabel;
    colR.appendChild(lblR);
    const pR = document.createElement("p");
    if (op.right) {
      pR.className = "chg";
      pR.textContent = op.right;
    } else {
      pR.className = "none";
      pR.textContent = "(trống)";
    }
    colR.appendChild(pR);

    cmp.appendChild(colL);
    cmp.appendChild(colR);
    wrap.appendChild(cmp);
  }
  flushSame();

  if (!hasDiff && ops.length === 0) {
    const emptyP = document.createElement("p");
    emptyP.className = "small";
    emptyP.textContent = "Hai bản đều chưa có chữ.";
    wrap.appendChild(emptyP);
  }

  return wrap;
}

function _uiCreateSkeletonBlock(kind = "list") {
  if (kind === "shelf") {
    const grid = document.createElement("div");
    grid.className = "skel-shelf";
    grid.setAttribute("aria-label", "Đang tải tủ sách");
    for (let i = 0; i < 3; i += 1) {
      const card = document.createElement("div");
      card.className = "skel-card";
      card.appendChild(_uiRenderSkeleton(3));
      grid.appendChild(card);
    }
    return grid;
  }
  if (kind === "chapters") {
    const list = document.createElement("div");
    list.className = "skel-chapters";
    list.setAttribute("aria-label", "Đang tải danh sách chương");
    for (let i = 0; i < 4; i += 1) {
      const row = document.createElement("div");
      row.className = "skel-card";
      row.appendChild(_uiRenderSkeleton(2));
      list.appendChild(row);
    }
    return list;
  }
  if (kind === "editor") {
    const ed = document.createElement("div");
    ed.className = "skel-editor";
    ed.setAttribute("aria-label", "Đang tải chương");
    ed.appendChild(_uiRenderSkeleton(5));
    return ed;
  }
  return _uiRenderSkeleton(3);
}

function _uiRenderSafetyBanner({
  kind = "info",
  title = "",
  body = "",
  note = "",
  extraNode = null,
  actions = [],
} = {}) {
  const box = document.createElement("div");
  const clsMap = { info: "msg", warn: "msg warn", err: "msg err", ok: "msg ok" };
  const iconMap = { info: "i-info", warn: "i-warn", err: "i-warn", ok: "i-check" };
  box.className = clsMap[kind] || "msg";
  box.setAttribute("role", kind === "err" ? "alert" : "status");
  box.appendChild(_uiCreateIcon(iconMap[kind] || "i-info", "ic"));

  const content = document.createElement("div");
  content.className = "msg-body";

  if (title) {
    const t = document.createElement("div");
    t.className = "msg-t";
    t.textContent = title;
    content.appendChild(t);
  }
  if (body) {
    const b = document.createElement("div");
    b.textContent = body;
    content.appendChild(b);
  }
  if (note) {
    const n = document.createElement("div");
    n.className = "small";
    n.textContent = note;
    content.appendChild(n);
  }
  if (extraNode) {
    content.appendChild(extraNode);
  }
  if (Array.isArray(actions) && actions.length > 0) {
    const actRow = document.createElement("div");
    actRow.className = "msg-actions";
    for (const act of actions) {
      if (!act || !act.label) continue;
      const btn = document.createElement("button");
      btn.type = "button";
      let cls = "btn btn-sm";
      if (act.primary) cls += " btn-primary";
      else if (act.quiet) cls += " btn-quiet";
      else if (act.danger) cls += " btn-danger";
      btn.className = cls;
      if (act.icon) {
        btn.appendChild(_uiCreateIcon(act.icon, "ic ic-sm"));
      }
      btn.appendChild(document.createTextNode(act.label));
      if (typeof act.onClick === "function") {
        btn.addEventListener("click", () => act.onClick(btn));
      }
      actRow.appendChild(btn);
    }
    content.appendChild(actRow);
  }
  box.appendChild(content);
  return box;
}

/* ==========================================================================
   GĐ8b-NV03 — Tên bước Q236 (3), 7 dấu chương, luật Việc tiếp theo, hộp Viết chương
   ========================================================================== */

const _UI_STEP_LABELS = Object.freeze({
  outlining: "Lập dàn ý",
  awaiting_outline_approval: "Bạn duyệt dàn ý",
  briefing: "Chuẩn bị cảnh",
  drafting: "Viết chương",
  refining: "Sửa văn",
  summarizing: "Biên niên",
  updating_state: "Cập nhật sổ truyện",
});

const _UI_STEP_ACTION_WORDS = Object.freeze({
  outlining: "lập dàn ý",
  briefing: "chuẩn bị cảnh",
  drafting: "viết",
  refining: "sửa văn",
  summarizing: "ghi biên niên",
  updating_state: "cập nhật sổ truyện",
});

const _UI_RUNNING_STEP_SET = new Set([
  "outlining",
  "briefing",
  "drafting",
  "refining",
  "summarizing",
  "updating_state",
]);

function _uiStepLabelVi(status) {
  return _UI_STEP_LABELS[String(status || "")] || "Lập dàn ý";
}

function _uiFormatElapsedVi(startedIsoOrMs, nowMs = Date.now()) {
  if (!startedIsoOrMs) return "";
  const startMs =
    typeof startedIsoOrMs === "number"
      ? startedIsoOrMs
      : new Date(startedIsoOrMs).getTime();
  if (Number.isNaN(startMs) || startMs <= 0) return "";
  const totalSec = Math.max(0, Math.floor((nowMs - startMs) / 1000));
  const hour = Math.floor(totalSec / 3600);
  const min = Math.floor((totalSec % 3600) / 60);
  const sec = totalSec % 60;
  if (hour > 0) {
    return min > 0 ? `${hour} giờ ${min} phút` : `${hour} giờ`;
  }
  if (min > 0) {
    return `${min} phút ${sec} giây`;
  }
  return `${sec} giây`;
}

function _uiCreateChapterStatusMark(statusLabel, workCount = 0) {
  const st = String(statusLabel || "todo");
  const n = Number(workCount || 0);
  const labels = {
    done: "Đã viết",
    hand: "Bạn đã sửa tay",
    issue: `${n} việc cần xem`,
    run: "Lượt viết đang chạy",
    wait: "Dàn ý chờ bạn duyệt",
    err: "Lượt viết dừng vì lỗi",
    todo: "Chưa viết",
  };
  let el;
  if (st === "done") {
    el = document.createElement("span");
    el.className = "st st-done";
    el.appendChild(_uiCreateIcon("i-check", "ic ic-sm"));
  } else if (st === "hand") {
    el = document.createElement("span");
    el.className = "st st-hand";
    el.appendChild(_uiCreateIcon("i-pen", "ic ic-sm"));
  } else if (st === "issue") {
    el = document.createElement("span");
    el.className = "count";
    el.textContent = String(n);
  } else if (st === "run") {
    el = document.createElement("span");
    el.className = "st run";
  } else if (st === "wait") {
    el = document.createElement("span");
    el.className = "st st-wait";
    const mark = document.createElement("span");
    mark.className = "next-mark next-mark-sm";
    el.appendChild(mark);
  } else if (st === "err") {
    el = document.createElement("span");
    el.className = "st st-err";
    el.appendChild(_uiCreateIcon("i-warn", "ic ic-sm"));
  } else {
    el = document.createElement("span");
    el.className = "st ring";
  }
  el.setAttribute("aria-hidden", "true");
  return { node: el, text: labels[st] || labels.todo, key: st };
}

function _pickBookActiveWritingRun(overviewData) {
  if (!overviewData || typeof overviewData !== "object") return null;
  const chapters = Array.isArray(overviewData.chapters) ? overviewData.chapters : [];
  const candidates = [];
  for (const ch of chapters) {
    if (ch && ch.middle_locked && ch.writing_run?.status === "error") continue;
    if (ch && ch.writing_run && ch.writing_run.status && ch.writing_run.status !== "done") {
      candidates.push({
        run: ch.writing_run,
        chapterId: Number(ch.id),
        chapterNumber: Number(ch.number || ch.writing_run.chapter_number || 0),
      });
    }
  }
  if (candidates.length === 0 && chapters.length === 0) {
    const latest =
      overviewData.progress_counts &&
      overviewData.progress_counts.latest_writing_run;
    if (latest && latest.status && latest.status !== "done") {
      candidates.push({
        run: latest,
        chapterId: Number(latest.chapter_id || 0),
        chapterNumber: Number(latest.chapter_number || 0),
      });
    }
  }
  if (candidates.length === 0) return null;
  candidates.sort((a, b) => b.chapterNumber - a.chapterNumber);
  return candidates[0];
}

function _evaluateOverviewNextRule(overviewData) {
  const data = overviewData && typeof overviewData === "object" ? overviewData : {};
  const chapters = Array.isArray(data.chapters) ? data.chapters : [];
  const activeEntry = _pickBookActiveWritingRun(data);
  const run = activeEntry ? activeEntry.run : null;
  const runStatus = run ? String(run.status || "") : "";
  const runStepStatus =
    runStatus === "error" ? String(run.failed_status || "outlining") : runStatus;
  const nextNum = Number(data.next_chapter_number || 1);
  const prevResave = data.previous_resave_chapter || null;

  let ruleId = "write_next";
  const params = {
    n: activeEntry ? activeEntry.chapterNumber : nextNum,
    step: _uiStepLabelVi(runStepStatus),
    next: nextNum,
    act: data.next_act_number != null ? String(data.next_act_number) : "",
    p: prevResave ? String(prevResave.number || "") : "",
  };

  if (chapters.length === 0) {
    ruleId = "no_chapter";
  } else if (runStatus === "error") {
    ruleId = "run_error";
  } else if (runStatus === "awaiting_outline_approval") {
    ruleId = "outline_waiting";
  } else if (_UI_RUNNING_STEP_SET.has(runStatus)) {
    ruleId = "run_running";
  } else if (prevResave && prevResave.id) {
    ruleId = "last_needs_resave";
  } else if (data.next_act_missing_focus && data.next_act_id) {
    ruleId = "act_without_cast";
  } else {
    ruleId = "write_next";
  }

  const rule =
    typeof _uiSelectNext === "function"
      ? _uiSelectNext("overview", [ruleId], params)
      : { id: ruleId, text: "", calm: false };
  return {
    ruleId,
    rule: rule || { id: ruleId, text: "", calm: false },
    params,
    activeRunEntry: activeEntry,
  };
}

function _evaluateEditorNextRule(input) {
  const ctx = input && typeof input === "object" ? input : {};
  const curId = Number(ctx.currentChapterId || 0);
  const curNum = Number(ctx.currentChapterNumber || 0);
  const nextNum = Number(ctx.nextChapterNumber || curNum + 1 || 1);
  const activeRun = ctx.activeBookRun || null;
  const runStatus = activeRun ? String(activeRun.status || "") : "";
  const runChapId = activeRun ? Number(activeRun.chapter_id || 0) : 0;
  const runChapNum = activeRun ? Number(activeRun.chapter_number || 0) : 0;
  const runStepStatus =
    runStatus === "error"
      ? String(activeRun.failed_status || "outlining")
      : runStatus;
  const afterDraftSet = new Set(["refining", "summarizing", "updating_state"]);
  const curWorkCount = Number(ctx.currentWorkCount || 0);
  const latestWrittenChap = ctx.latestWrittenChapter || null;
  const latestWrittenId = latestWrittenChap ? Number(latestWrittenChap.id || 0) : 0;
  const latestWrittenNum = latestWrittenChap ? Number(latestWrittenChap.number || 0) : 0;
  const latestWrittenWorkCount = latestWrittenChap
    ? Number(latestWrittenChap.work_count || 0)
    : 0;
  const isLatestWritten =
    Boolean(ctx.isLatestWritten) ||
    (latestWrittenId > 0 && latestWrittenId === curId);

  let ruleId = "write_next";
  let kVal = curWorkCount;
  if (ctx.saveConflict) {
    ruleId = "save_conflict";
  } else if (ctx.hasLocalDraft) {
    ruleId = "local_draft";
  } else if (ctx.hasNewVersion) {
    ruleId = "new_version";
  } else if (
    runChapId === curId &&
    afterDraftSet.has(runStatus)
  ) {
    ruleId = "running_here_after_draft";
  } else if (runStatus === "error") {
    ruleId = "run_error";
  } else if (runStatus === "awaiting_outline_approval") {
    ruleId = "outline_waiting";
  } else if (
    _UI_RUNNING_STEP_SET.has(runStatus) &&
    runChapId === curId
  ) {
    ruleId = "running_here";
  } else if (
    _UI_RUNNING_STEP_SET.has(runStatus) &&
    runChapId > 0 &&
    runChapId !== curId
  ) {
    ruleId = "running_other";
    kVal = Number(ctx.bookWorkCount || 0);
  } else if (
    isLatestWritten &&
    (Boolean(ctx.needsResave) || Boolean(ctx.ledgerUndonePending))
  ) {
    ruleId = "cur_needs_resave";
  } else if (curWorkCount > 0) {
    ruleId = "cur_has_work";
    kVal = curWorkCount;
  } else if (
    latestWrittenId > 0 &&
    latestWrittenId !== curId &&
    latestWrittenWorkCount > 0
  ) {
    ruleId = "last_has_work";
    kVal = latestWrittenWorkCount;
  } else if (latestWrittenId > 0 && !isLatestWritten) {
    ruleId = "middle";
  } else {
    ruleId = "write_next";
  }

  const params = {
    cur: String(curNum),
    n: String(ruleId === "last_has_work" ? latestWrittenNum : runChapNum || curNum),
    step:
      ruleId === "running_here_after_draft"
        ? _UI_STEP_ACTION_WORDS[runStepStatus] || _uiStepLabelVi(runStepStatus)
        : _uiStepLabelVi(runStepStatus),
    k: String(kVal),
    next: String(nextNum),
  };

  let rule =
    typeof _uiSelectNext === "function"
      ? _uiSelectNext("editor", [ruleId], params)
      : { id: ruleId, text: "", calm: false };

  if (ruleId === "running_here" && runStatus !== "drafting") {
    rule = { ...rule, button: null };
  }

  if (ruleId === "running_other" && typeof UI_TEXT === "object" && UI_TEXT && UI_TEXT.next && Array.isArray(UI_TEXT.next.editor)) {
    const rawDef = UI_TEXT.next.editor.find((r) => r && r.id === "running_other");
    if (rawDef) {
      let chosenTpl = rawDef.text || "";
      if (afterDraftSet.has(runStatus) && rawDef.text_after_draft) {
        chosenTpl = rawDef.text_after_draft;
      } else if (kVal === 0 && rawDef.text_no_check) {
        chosenTpl = rawDef.text_no_check;
      }
      const renderedText = chosenTpl.replace(/\{(\w+)\}/g, (_m, k) => (params[k] !== undefined ? String(params[k]) : ""));
      rule = { ...rule, text: renderedText };
    }
  }

  return {
    ruleId,
    rule: rule || { id: ruleId, text: "", calm: false },
    params,
  };
}

function _buildDirectionFieldBlock(inputId, errId, placeholderText) {
  const wrap = document.createElement("div");
  wrap.className = "field";

  const labelRow = document.createElement("div");
  labelRow.className = "f-label";
  const lbl = document.createElement("label");
  lbl.htmlFor = inputId;
  lbl.textContent = "Định hướng cho chương";
  labelRow.appendChild(lbl);
  labelRow.appendChild(
    _uiCreateInfoButton("w_direction", "Định hướng cho chương")
  );
  wrap.appendChild(labelRow);

  const ta = document.createElement("textarea");
  ta.className = "textarea autogrow dir-textarea";
  ta.id = inputId;
  ta.setAttribute("data-cap", "2000");
  ta.setAttribute("data-autofocus", "true");
  ta.setAttribute("aria-describedby", errId);
  ta.placeholder = placeholderText || "";
  ta.rows = 3;
  wrap.appendChild(ta);

  const help = document.createElement("div");
  help.className = "f-help";
  const counter = document.createElement("span");
  counter.className = "counter";
  counter.setAttribute("data-for", inputId);
  help.appendChild(counter);
  wrap.appendChild(help);

  const errEl = document.createElement("div");
  errEl.className = "f-error";
  errEl.id = errId;
  errEl.hidden = true;
  wrap.appendChild(errEl);

  const syncCounter = () => _uiUpdateCounter(counter, ta, 2000);
  ta.addEventListener("input", () => {
    _uiAutoGrowTextarea(ta);
    syncCounter();
    if (!errEl.hidden) {
      errEl.hidden = true;
      ta.setAttribute("aria-invalid", "false");
    }
  });
  syncCounter();

  return { wrap, ta, errEl, counter };
}

function _validateRunDirection(ta, errEl) {
  const val = String((ta && ta.value) || "").trim();
  const len = _uiCharLen(val);
  let msg = "";
  if (!val) {
    msg =
      typeof _uiGetMessage === "function"
        ? `${_uiGetMessage("run_direction_empty").title} ${_uiGetMessage("run_direction_empty").body || ""}`.trim()
        : "Chưa có định hướng cho chương. Gõ một hai câu nói chương này cần đi tới đâu; AI lập dàn ý theo đó.";
  } else if (len > 2000) {
    const m =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("run_direction_long", { k: _uiFmtInt(len) })
        : {
            title: `Định hướng dài ${_uiFmtInt(len)} ký tự, quá mức 2.000.`,
            body: "Rút gọn lại, giữ những điều chương phải đi tới.",
          };
    msg = `${m.title} ${m.body || ""}`.trim();
  }
  if (msg) {
    errEl.replaceChildren();
    errEl.appendChild(_uiCreateIcon("i-warn", "ic ic-sm"));
    const span = document.createElement("span");
    span.textContent = msg;
    errEl.appendChild(span);
    errEl.hidden = false;
    ta.setAttribute("aria-invalid", "true");
    if (typeof ta.focus === "function") ta.focus();
    return null;
  }
  errEl.hidden = true;
  ta.setAttribute("aria-invalid", "false");
  return val;
}

/** Nút "Chương mới": luôn bấm được, không phụ thuộc còn lỗi hay việc chờ nào. */
function _createNewChapterButton({ bookId, getOverview, getActiveRun, onBlankCreated }) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-sm";
  btn.setAttribute("aria-haspopup", "menu");
  btn.setAttribute("aria-expanded", "false");
  btn.appendChild(_uiCreateIcon("i-plus", "ic ic-sm"));
  btn.appendChild(document.createTextNode(_uiGetMessage("ch_new_menu").title));
  btn.addEventListener("click", () => {
    const data = getOverview() || {};
    const run = getActiveRun();
    const next = Number(data.next_chapter_number || 1);
    _uiOpenMenu(btn, [
      {
        label: _uiGetMessage("ch_new_ai", { n: next }).title,
        disabledReason: run
          ? _uiGetMessage("ch_new_ai_busy", { n: run.chapterNumber }).title
          : null,
        onSelect: () =>
          _openStartWritingRunDialog({
            bookId,
            chapterId: data.next_chapter_id || null,
            chapterNumber: next,
            prevResaveChapter: data.previous_resave_chapter || null,
            trigger: btn,
          }),
      },
      {
        label: _uiGetMessage("ch_new").title,
        onSelect: () => openChapterFormModal(bookId, null, onBlankCreated, btn),
      },
    ]);
  });
  return btn;
}

/** Lập dàn ý để viết lại một chương; trả về null khi tác giả chọn thôi. Lỗi đã hiện trước khi ném ra. */
async function _createRewriteRun(chapterId, direction) {
  const send = (more, options) =>
    callApi("/api/writing_runs", {
      method: "POST",
      body: { chapter_id: chapterId, direction, rewrite: true, ...more },
      ...options,
    });
  try {
    return await send({}, { silentError: true });
  } catch (err) {
    if (err.code !== "PREVIOUS_CHAPTER_NEEDS_RESAVE") {
      if (err.resolved) _uiShowApiErrorBanner(err.resolved, { preserveAcrossHash: Boolean(err.isSessionExpired) });
      throw err;
    }
    // Chương này đã có chữ nên máy chủ không cho lưu lại biên niên chương trước: chỉ còn lập luôn hoặc thôi
    const ask = _uiGetMessage("run_rewrite_prev_resave", {
      p: err.data.previous_chapter_number,
      n: err.data.chapter_number,
    });
    const isAgreed = await _uiConfirm({ title: ask.title, body: ask.body, confirmLabel: ask.button });
    return isAgreed ? send({ ignore_previous_resave: true }) : null;
  }
}

function _openStartWritingRunDialog({
  bookId,
  chapterId = null,
  chapterNumber = 1,
  prevResaveChapter = null,
  onStarted = null,
  trigger = null,
} = {}) {
  const msgStart =
    typeof _uiGetMessage === "function"
      ? _uiGetMessage("run_start", { n: chapterNumber })
      : {
          title: `Viết chương ${chapterNumber}`,
          body: "AI lập dàn ý theo định hướng của bạn rồi dừng chờ bạn duyệt. Chưa có gì ghi vào sổ truyện cho tới khi bạn bấm Duyệt và viết.",
          button: "Lập dàn ý",
        };
  const body = document.createElement("div");
  body.className = "dlg-stack";

  const intro = document.createElement("p");
  intro.textContent = msgStart.body || "";
  body.appendChild(intro);

  const hasPrev = Boolean(prevResaveChapter && prevResaveChapter.id);
  const bannerHost = document.createElement("div");
  body.appendChild(bannerHost);

  const renderPrevBanner = (stateKind = "warn") => {
    bannerHost.replaceChildren();
    if (!hasPrev) return;
    if (stateKind === "warn") {
      const m = _uiGetMessage("run_prev_resave", {
        p: prevResaveChapter.number,
        n: chapterNumber,
      });
      bannerHost.appendChild(
        _uiRenderSafetyBanner({ kind: "warn", title: m.title, body: m.body })
      );
    } else if (stateKind === "saving") {
      const m = _uiGetMessage("run_prev_resaving", {
        p: prevResaveChapter.number,
      });
      bannerHost.appendChild(_uiRenderSafetyBanner({ kind: "info", title: m.title }));
    } else if (stateKind === "failed") {
      const m = _uiGetMessage("run_prev_resave_failed", {
        p: prevResaveChapter.number,
        n: chapterNumber,
      });
      bannerHost.appendChild(
        _uiRenderSafetyBanner({ kind: "err", title: m.title, body: m.body })
      );
    }
  };
  if (hasPrev) renderPrevBanner("warn");

  const placeholder =
    chapterNumber === 1
      ? "Ví dụ: Nhân vật chính mở đầu hành trình trước biến cố lớn."
      : "Ví dụ: Nêu một hai câu về điều chương này cần đi tới.";
  const dirField = _buildDirectionFieldBlock("run-start-dir", "run-start-dir-err", placeholder);
  body.appendChild(dirField.wrap);

  let busy = false;
  const setDialogBusy = (isBusy, labelText) => {
    busy = isBusy;
    const dialog = document.getElementById("ui-dialog");
    if (!dialog) return;
    dialog.querySelectorAll("button").forEach((b) => {
      b.disabled = isBusy;
    });
    const prim = dialog.querySelector(".btn-primary");
    if (prim && labelText) prim.textContent = labelText;
  };

  const executeStart = async (resaveFirst) => {
    if (busy) return;
    const direction = _validateRunDirection(dirField.ta, dirField.errEl);
    if (!direction) return;

    if (resaveFirst && hasPrev) {
      const savingMsg = _uiGetMessage("run_prev_resaving", {
        p: prevResaveChapter.number,
      });
      setDialogBusy(true, savingMsg.title);
      renderPrevBanner("saving");
      try {
        await callApi(`/api/chapters/${prevResaveChapter.id}/summarize`, {
          method: "POST",
        });
      } catch (_err) {
        setDialogBusy(false);
        renderPrevBanner("failed");
        const dialog = document.getElementById("ui-dialog");
        const prim = dialog && dialog.querySelector(".btn-primary");
        if (prim) {
          prim.textContent = _uiGetMessage("run_prev_resave_failed", {
            p: prevResaveChapter.number,
            n: chapterNumber,
          }).button;
        }
        return;
      }
    }

    const startingMsg = _uiGetMessage("run_starting", { n: chapterNumber });
    setDialogBusy(true, startingMsg.title);
    try {
      if (!chapterId) {
        const created = await callApi(`/api/books/${bookId}/chapters`, {
          method: "POST",
          body: { title: "Chưa đặt tên" },
        });
        chapterId = created && created.id;
        if (chapterId && created.number && created.number !== chapterNumber) {
          chapterNumber = created.number;
          const msg = _uiGetMessage("run_start", { n: chapterNumber });
          const title = document.getElementById("ui-dlg-t");
          if (title) title.textContent = msg.title;
          intro.textContent = msg.body;
          if (hasPrev && !resaveFirst) renderPrevBanner();
          setDialogBusy(true, _uiGetMessage("run_starting", { n: chapterNumber }).title);
        }
      }
      if (!chapterId) {
        setDialogBusy(false);
        return;
      }
      const createdRun = await callApi("/api/writing_runs", {
        method: "POST",
        body: { chapter_id: chapterId, direction, ...(hasPrev && !resaveFirst && { ignore_previous_resave: true }) },
      });
      _uiCloseDialog(false, false);
      if (typeof _syncWritingRunImmediate === "function" && createdRun && createdRun.id) {
        _syncWritingRunImmediate(createdRun);
      }
      if (typeof onStarted === "function") {
        onStarted(createdRun, chapterId);
      } else {
        navigateTo(`#/chapters/${chapterId}/edit`);
      }
    } catch (_err) {
      setDialogBusy(false);
      const dialog = document.getElementById("ui-dialog");
      const prim = dialog && dialog.querySelector(".btn-primary");
      if (prim) {
        prim.textContent = hasPrev
          ? _uiGetMessage("run_prev_resave", {
              p: prevResaveChapter.number,
              n: chapterNumber,
            }).button
          : msgStart.button;
      }
    }
  };

  const actions = [
    {
      label: "Thôi",
      onClick: () => {
        if (!busy) _uiCloseDialog(true, true);
      },
    },
  ];
  if (hasPrev) {
    actions.push({
      label: _uiGetMessage("run_prev_resave_skip").title,
      onClick: () => executeStart(false),
    });
    actions.push({
      label: _uiGetMessage("run_prev_resave", {
        p: prevResaveChapter.number,
        n: chapterNumber,
      }).button,
      primary: true,
      onClick: () => executeStart(true),
    });
  } else {
    actions.push({
      label: msgStart.button,
      primary: true,
      onClick: () => executeStart(false),
    });
  }

  _uiOpenDialog({
    title: msgStart.title,
    bodyNode: body,
    actions,
    trigger,
    initialFocus: dirField.ta,
  });
}
