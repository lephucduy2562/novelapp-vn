/* ==========================================================================
   world.js — Màn hình Thiết định (#/world, #/world/<mục>) và nhãn tiếng Việt
   ========================================================================== */

const CURRENT_BOOK_STORAGE_KEY = "novelapp_current_book_id";

/**
 * Chữ tiếng Việt của các giá trị liệt kê (nguồn duy nhất trên giao diện).
 */
const WORLD_CULTURAL_SPHERE_OPTIONS = [
  {
    value: "vn_indigenous",
    label: "Việt Nam",
    note: "Tên người, món ăn, lễ tết và cách cư xử của người Việt.",
  },
  {
    value: "east_asian_sinosphere",
    label: "Trung Hoa",
    note: "Tên Hán Việt, phong tục Trung Hoa. Hầu hết truyện tu tiên, kiếm hiệp thuộc mục này, kể cả khi vùng đất là bịa ra.",
  },
  {
    value: "western_euro_american",
    label: "Phương Tây",
    note: "Hiệp sĩ, lâu đài, pháp sư, hoặc Âu Mỹ thời nay.",
  },
  {
    value: "global_multicultural",
    label: "Nhiều nước cùng có mặt",
    note: "Nhân vật đến từ nhiều nước khác nhau, mỗi người một nếp. Truyện ở một nước không có trong danh sách, như Nhật Bản, cũng chọn mục này.",
  },
  {
    value: "fictional_neutral",
    label: "Không giống nước nào",
    note: "Thế giới có tên gọi và phong tục riêng do bạn đặt.",
  },
];

const WORLD_TEMPORAL_ERA_OPTIONS = [
  {
    value: "pre_modern",
    label: "Thời xưa",
    note: "Vua quan, ngựa xe, đèn dầu. Gồm cả thời thần thoại.",
  },
  {
    value: "early_modern_transitional",
    label: "Cận đại",
    note: "Khoảng cuối thế kỷ 19 đến giữa thế kỷ 20: đã có tàu hỏa, đèn điện, súng.",
  },
  {
    value: "contemporary_modern",
    label: "Thời nay",
    note: "Từ khoảng giữa thế kỷ 20 đến hiện tại.",
    noteVn: "Từ khoảng năm 1990 đến hiện tại.",
  },
  {
    value: "futuristic",
    label: "Tương lai",
    note: "Công nghệ vượt xa bây giờ, có thể đã ra ngoài vũ trụ.",
  },
  {
    value: "apocalypse",
    label: "Tận thế",
    note: "Trật tự cũ đã sụp đổ, con người phải lo sống sót.",
  },
];

const WORLD_RULE_MODE_OPTIONS = [
  {
    value: "mundane_realistic",
    label: "Như đời thật",
    note: "Không có phép màu. Truyện chỉ có công nghệ tương lai cũng chọn mục này.",
  },
  {
    value: "martial_arts",
    label: "Võ công",
    note: "Nội công, khinh công, môn phái giang hồ. Người luyện võ rất giỏi nhưng không thành tiên.",
  },
  {
    value: "cultivation_qi_alchemy",
    label: "Tu tiên",
    note: "Linh khí, cảnh giới, pháp bảo, sống lâu hơn người thường.",
  },
  {
    value: "magic_supernatural_esoteric",
    label: "Phép thuật, dị năng",
    note: "Pháp sư, siêu năng lực, người có khả năng lạ.",
  },
  {
    value: "ghost_occult",
    label: "Ma quỷ, tâm linh",
    note: "Ma, lời nguyền, trừ tà, những luật lệ kỳ quái. Người thường khó hiểu và khó chống lại.",
  },
];

const WORLD_STORY_ELEMENT_OPTIONS = [
  {
    value: "transmigration",
    label: "Xuyên không",
    note: "Có người từ thế giới khác hoặc thời khác đến đây sống, kể cả xuyên vào sách.",
  },
  {
    value: "rebirth",
    label: "Trọng sinh",
    note: "Có người sống lại quãng đời trước của chính mình.",
  },
  {
    value: "system",
    label: "Hệ thống",
    note: "Có người mang một hệ thống giao việc, thưởng, hiện thông báo.",
  },
  {
    value: "game_world",
    label: "Vào trong trò chơi",
    note: "Nhân vật chơi trong thế giới trò chơi. Truyện thi đấu e-sport thì không cần chọn.",
  },
  {
    value: "multi_world",
    label: "Đi qua nhiều thế giới",
    note: "Hết thế giới này sang thế giới khác, như xuyên nhanh, vô hạn lưu.",
  },
];

/** Bốn câu hỏi về bối cảnh, đúng thứ tự hiện trên màn. */
const _WORLD_SETTING_QUESTIONS = [
  {
    field: "cultural_sphere",
    name: "Con người và nếp sống",
    infoKey: "pf_culture",
    question: "Con người và nếp sống trong truyện giống nơi nào?",
    options: WORLD_CULTURAL_SPHERE_OPTIONS,
  },
  {
    field: "temporal_era",
    name: "Thời",
    infoKey: "pf_era",
    question: "Truyện diễn ra thời nào?",
    options: WORLD_TEMPORAL_ERA_OPTIONS,
  },
  {
    field: "world_rule_mode",
    name: "Sức mạnh khác thường",
    infoKey: "pf_law",
    question: "Thế giới này có sức mạnh khác thường không?",
    options: WORLD_RULE_MODE_OPTIONS,
  },
  {
    field: "story_elements",
    name: "Điều đặc biệt",
    infoKey: "pf_elements",
    question: "Truyện có điều gì đặc biệt nữa không?",
    options: WORLD_STORY_ELEMENT_OPTIONS,
    many: true,
  },
];

const WORLD_NARRATIVE_POV_OPTIONS = [
  { value: "first_person", label: "Ngôi thứ nhất" },
  { value: "second_person", label: "Ngôi thứ hai" },
  { value: "third_limited", label: "Ngôi thứ ba, theo một nhân vật" },
];

const WORLD_CALENDAR_KIND_OPTIONS = [
  { value: "none", label: "Không lịch (ngày thứ 1, 2, 3…)" },
  { value: "solar", label: "Dương lịch" },
];

const WORLD_CHAPTER_TONE_OPTIONS = [
  { value: "private", label: "Riêng tư" },
  { value: "formal", label: "Trang trọng" },
];

const WORLD_STORY_LAYER_OPTIONS = [
  { value: "main", label: "Truyện chính" },
  { value: "nested_story", label: "Truyện lồng" },
  { value: "filming", label: "Đóng phim" },
  { value: "game", label: "Trò chơi nhập vai" },
  { value: "dream_or_flashback", label: "Giấc mơ, hồi tưởng" },
];

const WORLD_SUBSECTIONS = [
  {
    id: "setting_profile",
    label: "Bối cảnh",
    comingSoon: false,
  },
  {
    id: "characters",
    label: "Nhân vật",
    comingSoon: false,
  },
  {
    id: "address_terms",
    label: "Xưng hô",
    comingSoon: false,
  },
  {
    id: "story_events",
    label: "Dòng thời gian",
    comingSoon: false,
  },
  {
    id: "lore_entries",
    label: "Sổ thiết lập",
    comingSoon: false,
  },
  {
    id: "plot_ledger",
    label: "Sổ cốt truyện",
    comingSoon: false,
  },
];

const _LEGACY_PLOT_LEDGER_TABS = {
  plot_units: "units",
  plot_threads: "threads",
  foreshadows: "undercurrent",
  story_facts: "facts",
};

let _fixedFactTrashExpanded = false;
let _worldLoadGen = 0;
let _worldBeforeUnloadHandler = null;
let _worldReloadOpenFacts = null;
if (typeof _uiRegisterBookChangeCleanup === "function") {
  _uiRegisterBookChangeCleanup(() => {
    _fixedFactTrashExpanded = false;
    _worldReloadOpenFacts = null;
  });
}

function _worldSetBeforeUnload(isDirtyFn) {
  if (typeof window !== "undefined" && _worldBeforeUnloadHandler) {
    window.removeEventListener("beforeunload", _worldBeforeUnloadHandler);
    _worldBeforeUnloadHandler = null;
  }
  if (typeof window === "undefined" || typeof isDirtyFn !== "function") return;
  _worldBeforeUnloadHandler = (ev) => {
    if (isDirtyFn()) {
      ev.preventDefault();
      ev.returnValue = "";
    }
  };
  window.addEventListener("beforeunload", _worldBeforeUnloadHandler);
}

function _worldRegisterDirtyGuard(isDirtyFn, getWhatFn) {
  _worldSetBeforeUnload(isDirtyFn);
  if (typeof setBeforeLeaveGuard !== "function") return;
  setBeforeLeaveGuard(async () => {
    if (!isDirtyFn()) return true;
    return _worldConfirmDiscardUnsaved(getWhatFn ? getWhatFn() : "");
  });
}

function _worldClearDirtyGuard() {
  _worldSetBeforeUnload(null);
  if (typeof setBeforeLeaveGuard === "function") {
    setBeforeLeaveGuard(null);
  }
}

async function _worldConfirmDiscardUnsaved(whatText) {
  const dirtyMsg =
    typeof _uiGetMessage === "function"
      ? _uiGetMessage("save_dirty", { field: whatText || "thay đổi" })
      : null;
  if (typeof _uiConfirmLeave !== "function") return true;
  return _uiConfirmLeave({
    title: (dirtyMsg && dirtyMsg.title) || "Có thay đổi chưa lưu",
    body: (dirtyMsg && dirtyMsg.body) || "Chữ chưa lưu sẽ mất nếu rời khỏi chỗ này.",
  });
}

function _worldUiMsg(key, params, fallback = "") {
  if (typeof _uiGetMessage === "function") {
    const m = _uiGetMessage(key, params);
    if (m) return m;
  }
  return { key, title: fallback, body: "", button: null };
}

function _worldFormatIsoDateVi(isoStr) {
  if (!isoStr || typeof isoStr !== "string") return "";
  const m = isoStr.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!m) return isoStr;
  return `${Number(m[3])}/${Number(m[2])}/${Number(m[1])}`;
}

function _worldParseDateViToIso(rawStr) {
  const s = String(rawStr || "").trim();
  if (!s) return null;
  const isoMatch = s.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  let year = 0;
  let month = 0;
  let day = 0;
  if (isoMatch) {
    year = Number(isoMatch[1]);
    month = Number(isoMatch[2]);
    day = Number(isoMatch[3]);
  } else {
    const viMatch = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{1,4})$/);
    if (!viMatch) return null;
    day = Number(viMatch[1]);
    month = Number(viMatch[2]);
    year = Number(viMatch[3]);
  }
  if (year < 1 || year > 9999 || month < 1 || month > 12 || day < 1 || day > 31) {
    return null;
  }
  const dt = new Date(Date.UTC(year, month - 1, day));
  if (year < 100) dt.setUTCFullYear(year);
  if (
    dt.getUTCFullYear() !== year ||
    dt.getUTCMonth() !== month - 1 ||
    dt.getUTCDate() !== day
  ) {
    return null;
  }
  const yyyy = String(year).padStart(4, "0");
  const mm = String(month).padStart(2, "0");
  const dd = String(day).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

function _worldLocalDayDiff(isoStr, nowDate = new Date()) {
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return null;
  const localDay = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const today = new Date(nowDate.getFullYear(), nowDate.getMonth(), nowDate.getDate());
  return Math.round((today.getTime() - localDay.getTime()) / 86400000);
}

function _worldFormatClockVi(isoStr) {
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return "";
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

function _worldFormatDayHeadingVi(isoStr, nowDate = new Date()) {
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return "";
  const diff = _worldLocalDayDiff(isoStr, nowDate);
  if (diff === 0) return "Hôm nay";
  if (diff === 1) return "Hôm qua";
  const base = `${d.getDate()}/${d.getMonth() + 1}`;
  if (d.getFullYear() !== nowDate.getFullYear()) {
    return `${base}/${d.getFullYear()}`;
  }
  return base;
}

function _worldFormatShortDateVi(isoStr, nowDate = new Date()) {
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return "";
  const base = `${d.getDate()}/${d.getMonth() + 1}`;
  if (d.getFullYear() !== nowDate.getFullYear()) {
    return `${base}/${d.getFullYear()}`;
  }
  return base;
}

function _worldFormatRelativeTimeVi(isoStr, nowDate = new Date()) {
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return "";
  const clock = _worldFormatClockVi(isoStr);
  const diff = _worldLocalDayDiff(isoStr, nowDate);
  if (diff === 0) return `${clock} hôm nay`;
  if (diff === 1) return `${clock} hôm qua`;
  return `${clock} ngày ${_worldFormatShortDateVi(isoStr, nowDate)}`;
}

function _worldRenderInfoIconButton(infoKey, fallbackName) {
  if (typeof _uiCreateInfoButton === "function") {
    return _uiCreateInfoButton(infoKey, fallbackName);
  }
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "i-btn";
  btn.textContent = "i";
  btn.setAttribute("aria-label", `Giải thích: ${fallbackName}`);
  return btn;
}

function _worldCreateIcon(symbolId, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") {
    return _uiCreateIcon(symbolId, cls);
  }
  return document.createElement("span");
}

function _worldFindLatestWrittenChapter(overview) {
  const chapters = overview && Array.isArray(overview.chapters) ? overview.chapters : [];
  let best = null;
  for (const ch of chapters) {
    if (!ch || !ch.has_text) continue;
    if (!best || Number(ch.number) > Number(best.number)) {
      best = ch;
    }
  }
  return best;
}

const _WORLD_AREA_TABS = [
  { id: "setting_profile", label: "Bối cảnh", hash: "#/world/setting_profile" },
  { id: "lore_entries", label: "Sổ thiết lập", hash: "#/world/lore_entries" },
  { id: "edit_history", label: "Lịch sử sửa", hash: "#/world/edit_history" },
];

const _PLOT_AREA_TABS = [
  { id: "plot_units", label: "Arc và hồi", hash: "#/world/plot_units" },
  { id: "plot_threads", label: "Tuyến truyện", hash: "#/world/plot_threads" },
  { id: "foreshadows", label: "Mạch ngầm", hash: "#/world/foreshadows" },
  { id: "story_facts", label: "Ai biết gì", hash: "#/world/story_facts" },
];

function _buildWorldAreaShell({
  book,
  area = "world",
  activeTab,
  headActions = [],
  title = null,
  infoKey = null,
  showTabs = true,
  narrow = null,
}) {
  const isPlot = area === "plot";
  const isTimeline = area === "timeline";
  const areaTitle =
    title || (isTimeline ? "Biên niên" : isPlot ? "Cốt truyện" : "Thế giới");
  const tabsList = isPlot ? _PLOT_AREA_TABS : _WORLD_AREA_TABS;
  const navLabel = isPlot ? "Các phần của cốt truyện" : "Các phần của thế giới";
  const shouldShowTabs = showTabs && !isTimeline;

  const screen = document.createElement("section");
  screen.className = "screen";

  const head =
    typeof _uiRenderPageHead === "function"
      ? _uiRenderPageHead({
          crumbs: [
            { label: book.title, href: `#/books/${book.id}` },
            areaTitle,
          ],
          title: areaTitle,
          infoKey: infoKey || null,
          actions: shouldShowTabs ? [] : headActions,
        })
      : (() => {
          const h = document.createElement("header");
          h.className = "page-head";
          const h1 = document.createElement("h1");
          h1.className = "page-title";
          h1.textContent = areaTitle;
          h.appendChild(h1);
          return h;
        })();
  screen.appendChild(head);

  const nextSlot = document.createElement("div");
  nextSlot.className = "w-next-slot";
  screen.appendChild(nextSlot);

  if (shouldShowTabs) {
    const subnav = document.createElement("nav");
    subnav.className = "tabs";
    subnav.setAttribute("aria-label", navLabel);

    for (const tab of tabsList) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "tab";
      if (isPlot) {
        btn.dataset.plotTab = tab.id;
      } else {
        btn.dataset.worldTab = tab.id;
      }
      const isActive = tab.id === activeTab;
      btn.setAttribute("aria-selected", isActive ? "true" : "false");
      if (isActive) {
        btn.setAttribute("aria-current", "page");
      }
      btn.textContent = tab.label;
      btn.addEventListener("click", () => {
        if (tab.id !== activeTab) {
          navigateTo(tab.hash);
        }
      });
      subnav.appendChild(btn);
    }
    // Nút thêm nằm ở cuối hàng thẻ, cạnh danh sách mà nút ấy thêm vào.
    const bar = document.createElement("div");
    bar.className = "w-subnav pl-bar";
    const actions = document.createElement("div");
    actions.className = "pl-bar-acts";
    for (const node of headActions) actions.appendChild(node);
    bar.appendChild(subnav);
    bar.appendChild(actions);
    screen.appendChild(bar);
  }

  const isNarrow =
    narrow !== null
      ? Boolean(narrow)
      : isTimeline
        ? false
        : isPlot || activeTab === "edit_history";
  const pad = document.createElement("div");
  pad.className = `w-pad${isNarrow ? " w-narrow" : ""}${isTimeline ? "" : " pl-pad"}`;
  screen.appendChild(pad);

  return { screen, nextSlot, pad, head };
}

function _worldMountNextBar(nextSlot, screenKey, state, params, onAction) {
  nextSlot.replaceChildren();
  if (typeof _uiRenderNextBar === "function") {
    nextSlot.appendChild(_uiRenderNextBar({ screenKey, state, params, onAction }));
  }
}

function _worldMakeInlineFieldError(id, msg) {
  const err = document.createElement("div");
  err.className = "f-error";
  err.id = id;
  err.setAttribute("role", "alert");
  err.appendChild(_worldCreateIcon("i-warn", "ic ic-sm"));
  const parts = [msg.title, msg.body].filter(Boolean).join(" ");
  err.appendChild(document.createTextNode(parts));
  return err;
}

/** Con trỏ rơi mất (nút bị khóa lúc lưu, dòng vừa vẽ lại) thì đưa về `el`; đang ở ô khác thì để yên. */
function _worldFocusIfLost(el) {
  const now = document.activeElement;
  if (el && (!now || now === document.body || !document.contains(now))) {
    el.focus({ preventScroll: true });
  }
}

function _worldBuildSectionHead(id, text, infoKey) {
  const head = document.createElement("div");
  head.className = "w-sec-h";
  const h2 = document.createElement("h2");
  h2.className = "pl-title";
  h2.id = id;
  h2.textContent = text;
  head.appendChild(h2);
  head.appendChild(_worldRenderInfoIconButton(infoKey, text));
  return head;
}

function _findOptionLabel(options, value) {
  if (!value) return null;
  const found = options.find((opt) => opt.value === value);
  return found ? found.label : null;
}

/** Chữ của câu trả lời một câu bối cảnh; chưa chọn thì trả "". */
function _worldSettingAnswerText(field, value) {
  const q = _WORLD_SETTING_QUESTIONS.find((item) => item.field === field);
  if (!q.many) return _findOptionLabel(q.options, value) || "";
  if (!Array.isArray(value)) return "";
  if (value.length === 0) return _worldUiMsg("pf_no_elements").title;
  return value.map((v) => _findOptionLabel(q.options, v)).join(", ");
}

/**
 * Khối bốn câu hỏi gập về bối cảnh (08 §9.7), dùng ở Hồ sơ bối cảnh, Sách mới và Thiết lập sách.
 * `state` giữ bốn trường của hồ sơ (ba trường đầu là chữ, "" là chưa chọn; `story_elements` là null
 * khi chưa chọn, [] khi tác giả chọn "Không có"); khối ghi thẳng vào `state` rồi gọi `onChange`.
 * `unknownLabel` có chữ thì câu nào cũng có thêm ô ấy để quay về chưa chọn.
 * `withInfo` thì mỗi câu có nút "i" giải thích, như lúc xem hồ sơ.
 */
function _worldBuildSettingQuestions({ idPrefix, state, unknownLabel = "", disabled = false, withInfo = false, onChange }) {
  const root = document.createElement("div");
  const rowsEl = document.createElement("div");
  rowsEl.className = "srows";
  const noteEl = document.createElement("div");
  noteEl.className = "ctx-note";
  noteEl.setAttribute("role", "status");
  root.appendChild(rowsEl);
  root.appendChild(noteEl);

  const unsetText = unknownLabel || _worldUiMsg("pf_unset").title;
  const rows = [];
  let eraDropped = false;

  const renderNotes = () => {
    const picked = state.story_elements || [];
    const texts = [];
    if (eraDropped) {
      texts.push(_worldUiMsg(unknownLabel ? "pf_era_dropped_ai" : "pf_era_dropped").title);
    }
    // Chọn cả hai thì chỉ nhắc theo nhiều thế giới, vì hai câu nhắc nói ngược nhau.
    if (picked.includes("multi_world")) texts.push(_worldUiMsg("pf_hint_multi_world").title);
    else if (picked.includes("transmigration")) {
      texts.push(_worldUiMsg("pf_hint_transmigration").title);
    }
    noteEl.replaceChildren(...texts.map((title) => _uiRenderMessage({ kind: "info", title })));
  };

  const renderAnswer = (row) => {
    const text = _worldSettingAnswerText(row.q.field, state[row.q.field]);
    row.answer.textContent = text || unsetText;
    row.answer.classList.toggle("set", Boolean(text));
  };

  const syncChecks = (row) => {
    const value = state[row.q.field];
    for (const input of row.inputs) {
      const v = input.dataset.value;
      if (v === "unknown") input.checked = row.q.many ? value === null : !value;
      else if (v === "none") input.checked = Array.isArray(value) && value.length === 0;
      else input.checked = row.q.many ? (value || []).includes(v) : value === v;
    }
  };

  const onPick = (row, input) => {
    const { field, many, options } = row.q;
    const v = input.dataset.value;
    if (v === "unknown") {
      state[field] = many ? null : "";
    } else if (!many) {
      state[field] = v;
    } else if (v === "none") {
      state[field] = input.checked ? [] : null;
    } else {
      const picked = new Set(state[field] || []);
      if (input.checked) picked.add(v);
      else picked.delete(v);
      state[field] = picked.size
        ? options.map((o) => o.value).filter((x) => picked.has(x))
        : null;
    }
    if (field === "temporal_era") eraDropped = false;
    if (field === "cultural_sphere") {
      const eraRow = rows[1];
      eraDropped = v === "vn_indigenous" && state.temporal_era === "early_modern_transitional";
      if (eraDropped) state.temporal_era = "";
      fillOptions(eraRow);
      renderAnswer(eraRow);
    }
    syncChecks(row);
    renderAnswer(row);
    renderNotes();
    onChange();
  };

  const fillOptions = (row) => {
    const { q } = row;
    const isVn = state.cultural_sphere === "vn_indigenous";
    const items = [];
    if (unknownLabel) items.push({ value: "unknown", label: unknownLabel, wide: !q.many });
    if (q.many) items.push({ value: "none", label: _worldUiMsg("pf_no_elements").title });
    for (const opt of q.options) {
      if (q.field === "temporal_era" && isVn) {
        // Truyện Việt Nam không có thời Cận đại (Q98), Thời nay tính từ khoảng năm 1990 (Q253).
        if (opt.value === "early_modern_transitional") continue;
        items.push({ ...opt, note: opt.noteVn || opt.note });
      } else items.push(opt);
    }
    row.inputs = [];
    const legend = document.createElement("legend");
    legend.className = "sr";
    legend.textContent = q.question;
    const labels = items.map((item) => {
      const label = document.createElement("label");
      label.className = item.wide ? "ans-opt wide" : "ans-opt";
      const input = document.createElement("input");
      input.type = q.many ? "checkbox" : "radio";
      input.name = `${idPrefix}-${q.field}`;
      input.id = `${idPrefix}-${q.field}-${item.value}`;
      label.htmlFor = input.id;
      input.dataset.value = item.value;
      input.disabled = disabled;
      input.addEventListener("change", () => onPick(row, input));
      const text = document.createElement("span");
      const name = document.createElement("b");
      name.textContent = item.label;
      text.appendChild(name);
      if (item.note) {
        const note = document.createElement("small");
        note.textContent = item.note;
        text.appendChild(note);
      }
      label.appendChild(input);
      label.appendChild(text);
      row.inputs.push(input);
      return label;
    });
    row.fieldset.replaceChildren(legend, ...labels);
    syncChecks(row);
  };

  const setOpen = (row, open) => {
    row.el.classList.toggle("is-open", open);
    row.head.setAttribute("aria-expanded", String(open));
  };

  for (const q of _WORLD_SETTING_QUESTIONS) {
    const row = { q, inputs: [] };
    row.el = document.createElement("div");
    row.el.className = "srow ans-row";
    row.head = document.createElement("button");
    row.head.type = "button";
    row.head.className = "srow-h";
    row.head.id = `${idPrefix}-${q.field}`;
    row.head.setAttribute("aria-controls", `${idPrefix}-${q.field}-b`);
    row.head.appendChild(_worldCreateIcon("i-chev", "ic ic-sm chev"));
    const title = document.createElement("span");
    title.className = "srow-t";
    title.textContent = q.question;
    row.answer = document.createElement("span");
    row.answer.className = "q-a";
    row.head.appendChild(title);
    row.head.appendChild(row.answer);

    const box = document.createElement("div");
    box.className = "srow-b";
    box.id = `${idPrefix}-${q.field}-b`;
    if (q.many) {
      const hint = document.createElement("p");
      hint.className = "f-hint q-many";
      hint.textContent = _worldUiMsg("pf_pick_many").title;
      box.appendChild(hint);
    }
    row.fieldset = document.createElement("fieldset");
    row.fieldset.className = "ans-opts";
    box.appendChild(row.fieldset);
    row.el.appendChild(row.head);
    if (withInfo) {
      row.el.classList.add("has-info");
      row.el.appendChild(_worldRenderInfoIconButton(q.infoKey, q.name));
    }
    row.el.appendChild(box);

    row.head.addEventListener("click", () => {
      const open = !row.el.classList.contains("is-open");
      const before = row.head.getBoundingClientRect().top;
      for (const other of rows) setOpen(other, other === row && open);
      // Câu phía trên vừa gập lại thì giữ câu đang bấm đứng yên trên màn.
      const moved = row.head.getBoundingClientRect().top - before;
      if (moved) window.scrollBy({ top: moved, behavior: "instant" });
    });
    rows.push(row);
    rowsEl.appendChild(row.el);
    fillOptions(row);
    renderAnswer(row);
    setOpen(row, false);
  }
  renderNotes();
  return root;
}

/**
 * Đọc id sách đang chọn từ localStorage (novelapp_current_book_id).
 */
function getCurrentBookId() {
  try {
    const raw = localStorage.getItem(CURRENT_BOOK_STORAGE_KEY);
    if (raw !== null) {
      const parsed = parseInt(raw, 10);
      if (!Number.isNaN(parsed) && parsed > 0) {
        return parsed;
      }
    }
  } catch (e) {
    // Bỏ qua nếu trình duyệt chặn localStorage
  }
  return null;
}

/**
 * Ghi id sách đang chọn vào localStorage (novelapp_current_book_id).
 */
function setCurrentBookId(bookId) {
  const prevId = getCurrentBookId();
  const parsed = parseInt(bookId, 10);
  const nextId = !Number.isNaN(parsed) && parsed > 0 ? parsed : null;
  try {
    if (nextId !== null) {
      localStorage.setItem(CURRENT_BOOK_STORAGE_KEY, String(nextId));
    } else {
      localStorage.removeItem(CURRENT_BOOK_STORAGE_KEY);
    }
  } catch (e) {
    // Bỏ qua nếu không lưu được
  }
  if (prevId !== nextId && typeof _uiNotifyBookChanged === "function") {
    _uiNotifyBookChanged(nextId);
  }
}

/**
 * Chọn sách đang dùng từ danh sách sách chưa xóa; nếu chưa chọn hoặc sách đã xóa thì lấy sách sửa gần nhất.
 */
function _resolveSelectedBook(activeBooks) {
  if (!Array.isArray(activeBooks) || activeBooks.length === 0) {
    return null;
  }
  const savedId = getCurrentBookId();
  if (savedId !== null) {
    const matched = activeBooks.find((b) => b.id === savedId);
    if (matched) {
      return matched;
    }
  }
  const sortedByRecent = activeBooks.slice().sort((a, b) => {
    const cmp = String(b.updated_at || "").localeCompare(
      String(a.updated_at || "")
    );
    if (cmp !== 0) return cmp;
    return (b.id || 0) - (a.id || 0);
  });
  const chosen = sortedByRecent[0];
  setCurrentBookId(chosen.id);
  return chosen;
}

const _WORLD_TRASH_ICON_PATHS = [
  "M3 6h18",
  "M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2",
  "M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6",
];

function _createWorldSvgIcon(pathDataList) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("width", "18");
  svg.setAttribute("height", "18");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  for (const d of pathDataList) {
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", d);
    svg.appendChild(path);
  }
  return svg;
}

/* ==========================================================================
   Hàm dùng chung về cây (cho Sổ thiết lập và Tuyến truyện)
   ========================================================================== */

const _WORLD_MAX_TREE_DEPTH = 5;

/**
 * Dựng cấu trúc cây từ danh sách phẳng (lấy bằng ?include_deleted=true).
 */
function _buildWorldTreeMaps(allItems) {
  const nodesById = new Map();
  const childrenByParent = new Map();
  const activeChildrenByParent = new Map();

  if (Array.isArray(allItems)) {
    for (const item of allItems) {
      nodesById.set(item.id, item);
      const pid =
        item.parent_id !== null && item.parent_id !== undefined
          ? item.parent_id
          : null;

      if (!childrenByParent.has(pid)) {
        childrenByParent.set(pid, []);
      }
      childrenByParent.get(pid).push(item);

      if (item.deleted === 0) {
        if (!activeChildrenByParent.has(pid)) {
          activeChildrenByParent.set(pid, []);
        }
        activeChildrenByParent.get(pid).push(item);
      }
    }
  }

  return { nodesById, childrenByParent, activeChildrenByParent };
}

/**
 * Tính tầng của một mục (gốc = tầng 1).
 */
function _getTreeNodeDepth(nodesById, nodeId) {
  let depth = 0;
  let currentId = nodeId;
  const visited = new Set();
  while (
    currentId !== null &&
    currentId !== undefined &&
    !visited.has(currentId)
  ) {
    visited.add(currentId);
    depth += 1;
    const node = nodesById.get(currentId);
    if (!node || node.parent_id === null || node.parent_id === undefined) {
      break;
    }
    currentId = node.parent_id;
  }
  return depth;
}

/**
 * Tính chiều cao nhánh của một mục (lá = 1, tính cả con ở thùng rác).
 */
function _getTreeSubtreeHeight(childrenByParent, rootId) {
  const children = childrenByParent.get(rootId) || [];
  if (children.length === 0) {
    return 1;
  }
  let maxChildHeight = 0;
  for (const child of children) {
    const h = _getTreeSubtreeHeight(childrenByParent, child.id);
    if (h > maxChildHeight) {
      maxChildHeight = h;
    }
  }
  return 1 + maxChildHeight;
}

/**
 * Lấy toàn bộ danh sách con cháu của một mục (kể cả đã xóa).
 */
function _getTreeAllDescendants(childrenByParent, rootId) {
  const result = [];
  const visited = new Set();
  const stack = (childrenByParent.get(rootId) || []).slice();
  while (stack.length > 0) {
    const child = stack.pop();
    if (!visited.has(child.id)) {
      visited.add(child.id);
      result.push(child);
      const grandChildren = childrenByParent.get(child.id) || [];
      for (const gc of grandChildren) {
        stack.push(gc);
      }
    }
  }
  return result;
}

/**
 * Đếm số con cháu chưa xóa (deleted = 0) của một mục.
 */
function _countTreeActiveDescendants(childrenByParent, rootId) {
  const allDesc = _getTreeAllDescendants(childrenByParent, rootId);
  let count = 0;
  for (const item of allDesc) {
    if (item.deleted === 0) {
      count += 1;
    }
  }
  return count;
}

/**
 * Đếm số mục con trong thùng rác đi cùng mục gốc nhánh (deleted = 1 và deleted_with_parent = 1).
 */
function _countTreeTrashedWithParentDescendants(childrenByParent, rootId) {
  let count = 0;
  const visited = new Set();
  const stack = (childrenByParent.get(rootId) || []).slice();
  while (stack.length > 0) {
    const child = stack.pop();
    if (
      !visited.has(child.id) &&
      child.deleted === 1 &&
      child.deleted_with_parent === 1
    ) {
      visited.add(child.id);
      count += 1;
      const grandChildren = childrenByParent.get(child.id) || [];
      for (const gc of grandChildren) {
        stack.push(gc);
      }
    }
  }
  return count;
}

/**
 * Trải phẳng cây các mục chưa xóa theo thứ tự duyệt trước (pre-order), kèm depth, siblings và index.
 */
function _flattenActiveTree(treeMaps) {
  const { activeChildrenByParent } = treeMaps;
  const rows = [];

  const visit = (parentId, depth) => {
    const siblings = activeChildrenByParent.get(parentId) || [];
    for (let i = 0; i < siblings.length; i += 1) {
      const node = siblings[i];
      const activeChildren = activeChildrenByParent.get(node.id) || [];
      rows.push({
        item: node,
        depth,
        siblings,
        siblingIndex: i,
        hasActiveChildren: activeChildren.length > 0,
      });
      visit(node.id, depth + 1);
    }
  };

  visit(null, 1);
  return rows;
}

/**
 * Liệt kê danh sách lựa chọn cho ô chọn "Mục cha" (gồm "(Gốc)" và các mục cha hợp lệ thụt lề bằng "— ").
 */
function _getValidTreeParentOptions(treeMaps, editingItemId = null) {
  const { nodesById, childrenByParent } = treeMaps;
  const branchHeight =
    editingItemId === null || editingItemId === undefined
      ? 1
      : _getTreeSubtreeHeight(childrenByParent, editingItemId);

  const descendantIds = new Set();
  if (editingItemId !== null && editingItemId !== undefined) {
    for (const d of _getTreeAllDescendants(childrenByParent, editingItemId)) {
      descendantIds.add(d.id);
    }
  }

  const options = [{ value: "", label: "(Gốc)" }];
  const flatActive = _flattenActiveTree(treeMaps);

  for (const row of flatActive) {
    const candidate = row.item;
    if (candidate.deleted !== 0) continue;
    if (
      editingItemId !== null &&
      editingItemId !== undefined &&
      (candidate.id === editingItemId || descendantIds.has(candidate.id))
    ) {
      continue;
    }
    const candidateDepth = _getTreeNodeDepth(nodesById, candidate.id);
    if (candidateDepth + branchHeight > _WORLD_MAX_TREE_DEPTH) {
      continue;
    }
    const prefix = "— ".repeat(Math.max(0, candidateDepth - 1));
    options.push({
      value: String(candidate.id),
      label: `${prefix}${candidate.title}`,
    });
  }

  return options;
}

/**
 * Dựng phần "Hồ sơ bối cảnh" trên trang #/world/setting_profile (xem dạng bảng, bấm Sửa mở tại chỗ).
 */
function _buildSettingProfileCard(
  bookId,
  initialProfile,
  charactersList = [],
  onProfileSaved = null,
  hooks = null
) {
  const card = document.createElement("section");
  card.className = "w-sec";
  card.setAttribute("aria-labelledby", "pf-t");

  const activeCharacters = Array.isArray(charactersList)
    ? charactersList.filter((c) => c.deleted === 0)
    : [];
  const deletedCharacters = Array.isArray(charactersList)
    ? charactersList.filter((c) => c.deleted === 1)
    : [];

  let currentProfile = Object.assign({}, initialProfile || {});
  let isEditing = false;
  let draftState = null;

  const getCharDisplayName = (charId) => {
    if (charId === null || charId === undefined) return null;
    const activeMatch = activeCharacters.find((c) => c.id === charId);
    if (activeMatch) return activeMatch.name;
    const trashedMatch = deletedCharacters.find((c) => c.id === charId);
    if (trashedMatch) {
      return _worldUiMsg(
        "pf_narr_trashed",
        { name: trashedMatch.name },
        `${trashedMatch.name} (đang ở thùng rác)`
      ).title;
    }
    return null;
  };

  const makeInitialDraft = (prof) => ({
    cultural_sphere: prof.cultural_sphere || "",
    temporal_era: prof.temporal_era || "",
    world_rule_mode: prof.world_rule_mode || "",
    story_elements: prof.story_elements || null,
    narrative_pov: prof.narrative_pov || "third_limited",
    pov_character_id:
      prof.pov_character_id !== null && prof.pov_character_id !== undefined
        ? String(prof.pov_character_id)
        : "",
    calendar_kind: prof.calendar_kind || "none",
    calendar_start_date_vi: prof.calendar_start_date
      ? _worldFormatIsoDateVi(prof.calendar_start_date)
      : "",
    custom_year_start:
      prof.custom_year_start !== null && prof.custom_year_start !== undefined
        ? String(prof.custom_year_start)
        : "",
    custom_year_template: prof.custom_year_template || "",
  });

  const isDirty = () => {
    if (!isEditing || !draftState) return false;
    const orig = makeInitialDraft(currentProfile);
    return Object.keys(orig).some((k) => String(orig[k]) !== String(draftState[k]));
  };

  const notifyState = () => {
    if (hooks && typeof hooks.onStateChange === "function") {
      hooks.onStateChange();
    }
  };

  // `openField` là câu bối cảnh cần mở sẵn, khi người viết tới từ dòng Việc tiếp theo.
  const openEdit = (openField = "") => {
    if (isEditing) return;
    isEditing = true;
    draftState = makeInitialDraft(currentProfile);
    renderCard();
    if (typeof _uiSyncScreenEditingState === "function") {
      _uiSyncScreenEditingState(card, card.querySelector(".fb-edit"));
    }
    notifyState();
    const row = card.querySelector(`#pf-${openField || "cultural_sphere"}`);
    if (openField) row.click();
    row.focus();
  };

  const closeEdit = () => {
    isEditing = false;
    draftState = null;
    renderCard();
    if (typeof _uiSyncScreenEditingState === "function") {
      _uiSyncScreenEditingState(card, null);
    }
    _worldFocusIfLost(card.querySelector("#pf-edit"));
  };

  const renderCard = () => {
    card.replaceChildren();

    const head = _worldBuildSectionHead("pf-t", "Hồ sơ bối cảnh", "pf_page");
    if (!isEditing) {
      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.id = "pf-edit";
      editBtn.className = "btn btn-sm";
      editBtn.dataset.act = "pf-edit";
      editBtn.appendChild(_worldCreateIcon("i-pen", "ic ic-sm"));
      editBtn.appendChild(document.createTextNode("Sửa"));
      editBtn.addEventListener("click", () => openEdit());
      head.appendChild(editBtn);
    }
    card.appendChild(head);

    if (!isEditing) {
      const dl = document.createElement("dl");
      dl.className = "kv";
      const unsetText = _worldUiMsg("pf_unset", null, "Chưa chọn").title;

      const addRow = (label, infoKey, valueText) => {
        const dt = document.createElement("dt");
        dt.textContent = label;
        dt.appendChild(_worldRenderInfoIconButton(infoKey, label));
        const dd = document.createElement("dd");
        dd.textContent = valueText;
        dl.appendChild(dt);
        dl.appendChild(dd);
      };

      const isSecondPerson = currentProfile.narrative_pov === "second_person";
      const charName = getCharDisplayName(currentProfile.pov_character_id);
      const narrVal = isSecondPerson
        ? _worldUiMsg("pf_narr_unused", null, "Ngôi thứ hai không dùng người kể.").title
        : charName || unsetText;

      const isSolar = (currentProfile.calendar_kind || "none") === "solar";
      for (const q of _WORLD_SETTING_QUESTIONS) {
        addRow(
          q.name,
          q.infoKey,
          _worldSettingAnswerText(q.field, currentProfile[q.field]) || unsetText
        );
      }
      addRow(
        "Ngôi kể",
        "pf_pov",
        _findOptionLabel(WORLD_NARRATIVE_POV_OPTIONS, currentProfile.narrative_pov) || unsetText
      );
      addRow("Người kể", "pf_narr", narrVal);
      addRow(
        "Lịch",
        "pf_cal",
        _findOptionLabel(WORLD_CALENDAR_KIND_OPTIONS, currentProfile.calendar_kind || "none") || unsetText
      );
      if (isSolar) {
        const dayText = currentProfile.calendar_start_date
          ? `${_worldFormatIsoDateVi(currentProfile.calendar_start_date)} (ngày truyện 1)`
          : unsetText;
        addRow("Ngày mở đầu", "pf_day1", dayText);
        if (
          currentProfile.custom_year_start !== null &&
          currentProfile.custom_year_start !== undefined &&
          currentProfile.custom_year_template
        ) {
          addRow("Năm tự đặt", "pf_year", String(currentProfile.custom_year_start));
          addRow("Cách ghi năm", "pf_year_tpl", String(currentProfile.custom_year_template));
        }
      }

      card.appendChild(dl);
      return;
    }

    // Chế độ sửa tại chỗ
    const form = document.createElement("form");
    form.className = "fb-edit";
    form.autocomplete = "off";

    form.appendChild(
      _worldBuildSettingQuestions({
        idPrefix: "pf",
        state: draftState,
        withInfo: true,
        onChange: () => syncLiveRules(),
      })
    );

    const grid = document.createElement("div");
    grid.className = "form-grid w-mt-md";

    const makeField = (id, label, infoKey, control) => {
      const f = document.createElement("div");
      f.className = "field";
      const lbl = document.createElement("label");
      lbl.className = "f-label";
      lbl.setAttribute("for", id);
      lbl.appendChild(document.createTextNode(label));
      lbl.appendChild(_worldRenderInfoIconButton(infoKey, label));
      f.appendChild(lbl);
      f.appendChild(control);
      return f;
    };

    const makeSelect = (id, options, value) => {
      const sel = document.createElement("select");
      sel.id = id;
      sel.className = "input select";
      for (const item of options) {
        const opt = document.createElement("option");
        opt.value = item.value;
        opt.textContent = item.label;
        if (item.value === value) opt.selected = true;
        sel.appendChild(opt);
      }
      return sel;
    };

    const povSel = makeSelect("pf-pov", WORLD_NARRATIVE_POV_OPTIONS, draftState.narrative_pov);

    const narrSel = document.createElement("select");
    narrSel.id = "pf-narr";
    narrSel.className = "input select";
    const fillNarrOptions = () => {
      narrSel.replaceChildren();
      const emptyOpt = document.createElement("option");
      emptyOpt.value = "";
      emptyOpt.textContent = _worldUiMsg("pf_unset", null, "Chưa chọn").title;
      if (!draftState.pov_character_id) emptyOpt.selected = true;
      narrSel.appendChild(emptyOpt);

      for (const ch of activeCharacters) {
        const opt = document.createElement("option");
        opt.value = String(ch.id);
        opt.textContent = ch.name;
        if (String(ch.id) === String(draftState.pov_character_id)) opt.selected = true;
        narrSel.appendChild(opt);
      }
      if (currentProfile.pov_character_id !== null && currentProfile.pov_character_id !== undefined) {
        const trashedMatch = deletedCharacters.find((c) => c.id === currentProfile.pov_character_id);
        if (trashedMatch) {
          const opt = document.createElement("option");
          opt.value = String(trashedMatch.id);
          opt.textContent = _worldUiMsg(
            "pf_narr_trashed",
            { name: trashedMatch.name },
            `${trashedMatch.name} (đang ở thùng rác)`
          ).title;
          if (String(trashedMatch.id) === String(draftState.pov_character_id)) {
            opt.selected = true;
          }
          narrSel.appendChild(opt);
        }
      }
    };
    fillNarrOptions();

    const calSel = makeSelect("pf-cal", WORLD_CALENDAR_KIND_OPTIONS, draftState.calendar_kind);

    const dayInput = document.createElement("input");
    dayInput.type = "text";
    dayInput.id = "pf-day";
    dayInput.className = "input";
    dayInput.placeholder = "3/8/1971";
    dayInput.setAttribute("spellcheck", "false");
    dayInput.value = draftState.calendar_start_date_vi;

    const yearInput = document.createElement("input");
    yearInput.type = "text";
    yearInput.id = "pf-year";
    yearInput.className = "input";
    yearInput.setAttribute("inputmode", "numeric");
    yearInput.placeholder = "Ví dụ: 3";
    yearInput.setAttribute("spellcheck", "false");
    yearInput.value = draftState.custom_year_start;

    const yearTplInput = document.createElement("input");
    yearTplInput.type = "text";
    yearTplInput.id = "pf-year-t";
    yearTplInput.className = "input";
    yearTplInput.maxLength = 60;
    yearTplInput.placeholder = "năm Thiên Bảo thứ {n}";
    yearTplInput.setAttribute("spellcheck", "false");
    yearTplInput.value = draftState.custom_year_template;

    const povField = makeField("pf-pov", "Ngôi kể", "pf_pov", povSel);
    const narrField = makeField("pf-narr", "Người kể", "pf_narr", narrSel);
    const narrHintSlot = document.createElement("div");
    narrField.appendChild(narrHintSlot);

    const calField = makeField("pf-cal", "Lịch", "pf_cal", calSel);
    const calHintSlot = document.createElement("div");
    calField.appendChild(calHintSlot);

    const dayField = makeField("pf-day", "Ngày mở đầu", "pf_day1", dayInput);
    const dayErrSlot = document.createElement("div");
    dayField.appendChild(dayErrSlot);

    const yearField = makeField("pf-year", "Năm tự đặt", "pf_year", yearInput);
    const yearErrSlot = document.createElement("div");
    yearField.appendChild(yearErrSlot);

    const yearTplField = makeField("pf-year-t", "Cách ghi năm", "pf_year_tpl", yearTplInput);
    const yearTplErrSlot = document.createElement("div");
    yearTplField.appendChild(yearTplErrSlot);

    grid.appendChild(povField);
    grid.appendChild(narrField);
    grid.appendChild(calField);
    grid.appendChild(dayField);
    grid.appendChild(yearField);
    grid.appendChild(yearTplField);
    form.appendChild(grid);

    const vnFictionalSlot = document.createElement("div");
    vnFictionalSlot.className = "w-msg-gap";
    form.appendChild(vnFictionalSlot);

    const serverErrSlot = document.createElement("div");
    serverErrSlot.className = "w-msg-gap";
    form.appendChild(serverErrSlot);

    const foot = document.createElement("div");
    foot.className = "fb-foot w-mt-md";

    const saveBtn = document.createElement("button");
    saveBtn.type = "submit";
    saveBtn.className = "btn btn-primary";
    saveBtn.dataset.editSave = "true";
    saveBtn.dataset.act = "pf-save";
    saveBtn.textContent = "Lưu hồ sơ";

    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn";
    cancelBtn.dataset.act = "pf-cancel";
    cancelBtn.textContent = "Thôi";

    foot.appendChild(saveBtn);
    foot.appendChild(cancelBtn);
    form.appendChild(foot);

    const clearFieldError = (inputEl, slotEl) => {
      inputEl.removeAttribute("aria-invalid");
      inputEl.removeAttribute("aria-describedby");
      slotEl.replaceChildren();
    };

    const setFieldError = (inputEl, slotEl, errId, msgKey) => {
      const m = _worldUiMsg(msgKey);
      slotEl.replaceChildren(_worldMakeInlineFieldError(errId, m));
      inputEl.setAttribute("aria-invalid", "true");
      inputEl.setAttribute("aria-describedby", errId);
    };

    const hasExistingCalendarData = () =>
      Boolean(
        currentProfile.calendar_start_date ||
          (currentProfile.custom_year_start !== null &&
            currentProfile.custom_year_start !== undefined) ||
          currentProfile.custom_year_template
      );

    const syncLiveRules = () => {
      const isVn = draftState.cultural_sphere === "vn_indigenous";
      const showFictional = isVn && draftState.temporal_era === "pre_modern";
      vnFictionalSlot.replaceChildren();
      vnFictionalSlot.hidden = !showFictional;
      if (showFictional && typeof _uiRenderMessage === "function") {
        const m = _worldUiMsg("pf_vn_fictional");
        vnFictionalSlot.appendChild(
          _uiRenderMessage({
            kind: "info",
            title: m.title,
            body: m.body,
            buttonLabel: m.button,
            onButton: () => navigateTo("#/world/lore_entries"),
          })
        );
      }

      const isSecond = draftState.narrative_pov === "second_person";
      narrSel.disabled = isSecond;
      narrHintSlot.replaceChildren();
      if (isSecond) {
        const note = document.createElement("div");
        note.className = "f-hint";
        note.textContent = _worldUiMsg("pf_narr_unused").title;
        narrHintSlot.appendChild(note);
      } else if (activeCharacters.length === 0) {
        const m = _worldUiMsg("pf_narr_none");
        const box = document.createElement("div");
        box.className = "w-msg-gap-sm";
        if (typeof _uiRenderMessage === "function") {
          box.appendChild(
            _uiRenderMessage({
              kind: "info",
              title: m.title,
              body: m.body,
              buttonLabel: m.button,
              onButton: () => navigateTo("#/world/characters"),
            })
          );
        } else {
          box.textContent = `${m.title} ${m.body}`;
        }
        narrHintSlot.appendChild(box);
      }

      const isSolar = draftState.calendar_kind === "solar";
      dayField.hidden = !isSolar;
      yearField.hidden = !isSolar;
      yearTplField.hidden = !isSolar;
      calHintSlot.replaceChildren();
      if (!isSolar && hasExistingCalendarData()) {
        const note = document.createElement("div");
        note.className = "f-hint";
        note.textContent = _worldUiMsg("pf_no_calendar_clears").title;
        calHintSlot.appendChild(note);
      }

      notifyState();
    };

    povSel.addEventListener("change", () => {
      draftState.narrative_pov = povSel.value;
      syncLiveRules();
    });
    narrSel.addEventListener("change", () => {
      draftState.pov_character_id = narrSel.value;
      notifyState();
    });
    calSel.addEventListener("change", () => {
      draftState.calendar_kind = calSel.value;
      clearFieldError(dayInput, dayErrSlot);
      clearFieldError(yearInput, yearErrSlot);
      clearFieldError(yearTplInput, yearTplErrSlot);
      syncLiveRules();
    });
    dayInput.addEventListener("input", () => {
      draftState.calendar_start_date_vi = dayInput.value;
      clearFieldError(dayInput, dayErrSlot);
    });
    yearInput.addEventListener("input", () => {
      draftState.custom_year_start = yearInput.value;
      clearFieldError(yearInput, yearErrSlot);
    });
    yearTplInput.addEventListener("input", () => {
      draftState.custom_year_template = yearTplInput.value;
      clearFieldError(yearTplInput, yearTplErrSlot);
    });

    cancelBtn.addEventListener("click", () => {
      closeEdit();
      notifyState();
    });

    let saving = false;
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (saving) return;
      clearFieldError(dayInput, dayErrSlot);
      clearFieldError(yearInput, yearErrSlot);
      clearFieldError(yearTplInput, yearTplErrSlot);
      serverErrSlot.replaceChildren();

      const isSolar = draftState.calendar_kind === "solar";
      let isoDate = null;
      let yearStart = null;
      let yearTpl = null;

      if (isSolar) {
        const rawDay = draftState.calendar_start_date_vi.trim();
        if (!rawDay) {
          setFieldError(dayInput, dayErrSlot, "pf-day-e", "pf_day1_need");
          dayInput.focus();
          return;
        }
        isoDate = _worldParseDateViToIso(rawDay);
        if (!isoDate) {
          setFieldError(dayInput, dayErrSlot, "pf-day-e", "pf_day1_invalid");
          dayInput.focus();
          return;
        }

        const rawYear = draftState.custom_year_start.trim();
        const rawTpl = draftState.custom_year_template.trim();
        if ((rawYear !== "") !== (rawTpl !== "")) {
          const targetEl = rawYear === "" ? yearInput : yearTplInput;
          const targetSlot = rawYear === "" ? yearErrSlot : yearTplErrSlot;
          const errId = rawYear === "" ? "pf-year-e" : "pf-year-t-e";
          setFieldError(targetEl, targetSlot, errId, "pf_year_need_both");
          targetEl.focus();
          return;
        }
        if (rawYear !== "") {
          if (!/^-?\d+$/.test(rawYear)) {
            setFieldError(yearInput, yearErrSlot, "pf-year-e", "pf_year_invalid");
            yearInput.focus();
            return;
          }
          yearStart = Number(rawYear);
          const nCount = (rawTpl.match(/\{n\}/g) || []).length;
          if (rawTpl.length < 1 || rawTpl.length > 60 || nCount !== 1) {
            setFieldError(yearTplInput, yearTplErrSlot, "pf-year-t-e", "pf_year_tpl_invalid");
            yearTplInput.focus();
            return;
          }
          yearTpl = rawTpl;
        }
      }

      const rawPovIdStr = draftState.pov_character_id;
      const parsedPovId = rawPovIdStr !== "" ? parseInt(rawPovIdStr, 10) : null;
      const payload = {
        cultural_sphere: draftState.cultural_sphere || null,
        temporal_era: draftState.temporal_era || null,
        world_rule_mode: draftState.world_rule_mode || null,
        story_elements: draftState.story_elements,
        narrative_pov: draftState.narrative_pov,
        pov_character_id:
          parsedPovId !== null && !Number.isNaN(parsedPovId) ? parsedPovId : null,
        calendar_kind: draftState.calendar_kind,
        calendar_start_date: isSolar ? isoDate : null,
        custom_year_start: isSolar ? yearStart : null,
        custom_year_template: isSolar ? yearTpl : null,
      };

      const sentDraft = JSON.stringify(draftState);
      const held = document.activeElement;
      saving = true;
      saveBtn.disabled = true;
      cancelBtn.disabled = true;
      try {
        const saved = await callApi(`/api/books/${bookId}/setting_profile`, {
          method: "PUT",
          body: payload,
          silentError: true,
        });
        currentProfile = saved;
        // Trong lúc chờ lưu người viết đã sửa tiếp thì để ô mở, không bỏ phần sửa ấy.
        if (JSON.stringify(draftState) === sentDraft) closeEdit();
        else syncLiveRules();
        const savedMsg = _worldUiMsg("pf_saved");
        showToast(savedMsg.title);
        if (onProfileSaved) onProfileSaved(saved);
        notifyState();
      } catch (err) {
        const code = err && err.code;
        if (code === "pf_day1_need" || code === "pf_day1_invalid") {
          setFieldError(dayInput, dayErrSlot, "pf-day-e", code);
        } else if (code === "pf_year_need_both" || code === "pf_year_invalid") {
          setFieldError(yearInput, yearErrSlot, "pf-year-e", code);
        } else if (code === "pf_year_tpl_invalid") {
          setFieldError(yearTplInput, yearTplErrSlot, "pf-year-t-e", code);
        } else if (code === "pf_narr_invalid") {
          setFieldError(narrSel, narrHintSlot, "pf-narr-e", code);
        } else if (typeof _uiRenderMessage === "function") {
          const text =
            typeof _uiGetUserErrorText === "function"
              ? _uiGetUserErrorText(err, "er_unknown")
              : (err && err.detail) || "Chưa lưu được hồ sơ bối cảnh.";
          serverErrSlot.replaceChildren(_uiRenderMessage({ kind: "err", title: text }));
        }
      } finally {
        saving = false;
        saveBtn.disabled = false;
        cancelBtn.disabled = false;
        if (document.contains(form)) _worldFocusIfLost(held);
      }
    });

    card.appendChild(form);
    syncLiveRules();
  };

  renderCard();
  card._worldProfileApi = {
    getProfile: () => currentProfile,
    isEditing: () => isEditing,
    isDirty,
    openEdit,
  };
  return card;
}

const _FIXED_FACTS_WARN_COUNT_THRESHOLD = 12;

/**
 * Dựng phần "Điều luôn đúng" (danh sách đánh số, bấm vào câu để sửa, việc khác trong "…", thùng rác gập ở cuối).
 */
function _buildFixedFactsCard(bookId, initialFacts, hooks = null) {
  const card = document.createElement("section");
  card.className = "w-sec";
  card.setAttribute("aria-labelledby", "cn-t");

  let factsState = Array.isArray(initialFacts) ? initialFacts.slice() : [];
  let editingFactId = null;
  let editingDraft = "";
  let editingSecret = false;
  let editingOrigContent = "";
  let editingOrigSecret = false;
  let addDraft = "";
  let loadErrorTime = "";
  let loadErrorActive = false;
  let loadVersion = 0;
  // Danh sách có thể vẽ lại lúc đang chờ lưu, nên việc đang chờ và lời lỗi giữ ở đây.
  let savingFactId = null;
  let adding = false;
  let editErrorNode = null;
  let addErrorNode = null;

  const isEditDirty = () => {
    if (editingFactId === null) return false;
    return editingDraft !== editingOrigContent || Boolean(editingSecret) !== Boolean(editingOrigSecret);
  };

  const isDirty = () => isEditDirty() || addDraft.trim() !== "";

  const findActive = (id) => factsState.find((f) => f.id === id && f.deleted === 0) || null;

  const getEditingPosition = () => {
    const found = editingFactId === null ? null : findActive(editingFactId);
    return found ? found.position : null;
  };

  const getDirtyLabel = () =>
    isEditDirty() ? `điều số ${getEditingPosition() || ""}` : "một điều mới";

  const notifyState = () => {
    if (hooks && typeof hooks.onStateChange === "function") {
      hooks.onStateChange();
    }
  };

  const focusIfLost = (...ids) => {
    for (const id of ids) {
      const el = card.querySelector(`#${id}`);
      if (el) {
        _worldFocusIfLost(el);
        return;
      }
    }
  };

  const reloadFacts = async () => {
    const version = ++loadVersion;
    try {
      const fresh = await callApi(
        `/api/books/${bookId}/fixed_facts?include_deleted=true`,
        { silentError: true }
      );
      if (version !== loadVersion) return factsState;
      factsState = Array.isArray(fresh) ? fresh : [];
      loadErrorActive = false;
      loadErrorTime = "";
      renderCardContents();
      notifyState();
      return factsState;
    } catch (e) {
      if (version !== loadVersion) return null;
      loadErrorActive = true;
      loadErrorTime = _worldFormatClockVi(new Date().toISOString());
      renderCardContents();
      notifyState();
      return null;
    }
  };

  const focusAddInput = () => {
    const el = card.querySelector("#cn-add");
    if (el && typeof el.focus === "function") {
      el.focus();
    }
  };

  const showEditError = (node) => {
    editErrorNode = node;
    const slot = card.querySelector("#cn-e-slot");
    if (slot) slot.replaceChildren(...(node ? [node] : []));
  };

  const showAddError = (node) => {
    addErrorNode = node;
    const slot = card.querySelector("#cn-add-slot");
    if (slot) slot.replaceChildren(...(node ? [node] : []));
  };

  const makeApiError = (err, fallback) => {
    const title =
      typeof _uiGetUserErrorText === "function"
        ? _uiGetUserErrorText(err, "er_unknown")
        : (err && err.detail) || fallback;
    return _uiRenderMessage({ kind: "err", title });
  };

  const openFactEdit = async (factId) => {
    if (editingFactId === factId) return;
    if (isEditDirty() && !(await _worldConfirmDiscardUnsaved(getDirtyLabel()))) return;
    const fact = findActive(factId);
    if (!fact) return;
    editingFactId = fact.id;
    editingDraft = fact.content;
    editingSecret = Boolean(fact.author_only);
    editingOrigContent = fact.content;
    editingOrigSecret = Boolean(fact.author_only);
    editErrorNode = null;
    renderCardContents();
    if (typeof _uiSyncScreenEditingState === "function") {
      _uiSyncScreenEditingState(card, card.querySelector(".fb-edit"));
    }
    notifyState();
    const ta = card.querySelector("#cn-e");
    ta.focus();
    if (typeof ta.setSelectionRange === "function") {
      ta.setSelectionRange(ta.value.length, ta.value.length);
    }
  };

  const closeFactEdit = () => {
    const id = editingFactId;
    editingFactId = null;
    editErrorNode = null;
    renderCardContents();
    if (typeof _uiSyncScreenEditingState === "function") {
      _uiSyncScreenEditingState(card, null);
    }
    notifyState();
    focusIfLost(`cn-t-${id}`);
  };

  const saveFactEdit = async (fact) => {
    if (savingFactId !== null) return;
    showEditError(null);
    const val = editingDraft.trim();
    if (!val || val.length > 500) {
      const m = _worldUiMsg(val ? "cn_too_long" : "cn_content_empty");
      showEditError(_worldMakeInlineFieldError("cn-e-err", m));
      card.querySelector("#cn-e").focus();
      return;
    }
    const sentDraft = editingDraft;
    const sentSecret = editingSecret;
    const setSaving = (saving) => {
      savingFactId = saving ? fact.id : null;
      for (const act of ["cn-save", "cn-cancel"]) {
        const btn = card.querySelector(`[data-act="${act}"]`);
        if (btn) btn.disabled = saving;
      }
    };
    setSaving(true);
    try {
      await callApi(`/api/fixed_facts/${fact.id}`, {
        method: "PUT",
        body: { content: val, author_only: sentSecret ? 1 : 0 },
        silentError: true,
      });
    } catch (err) {
      setSaving(false);
      const node = makeApiError(err, "Chưa lưu được.");
      if (editingFactId === fact.id) {
        showEditError(node);
        focusIfLost("cn-e");
      } else {
        showToast(node.textContent, true);
      }
      return;
    }
    setSaving(false);
    // Trong lúc chờ lưu, người dùng có thể đã gõ tiếp hoặc mở sửa điều khác
    if (editingFactId === fact.id) {
      if (editingDraft === sentDraft && editingSecret === sentSecret) {
        editingFactId = null;
      } else {
        editingOrigContent = val;
        editingOrigSecret = sentSecret;
      }
    }
    factsState = factsState.map((f) =>
      f.id === fact.id ? { ...f, content: val, author_only: sentSecret ? 1 : 0 } : f
    );
    await reloadFacts();
    focusIfLost(editingFactId === fact.id ? "cn-e" : `cn-t-${fact.id}`);
    showToast(_worldUiMsg("cn_saved", { k: fact.position }).title);
  };

  const buildFactEditor = (fact) => {
    const editWrap = document.createElement("div");
    editWrap.className = "edit fb-edit";

    const editLbl = document.createElement("label");
    editLbl.className = "f-label";
    editLbl.setAttribute("for", "cn-e");
    editLbl.textContent = `Sửa điều số ${fact.position}`;
    editWrap.appendChild(editLbl);

    const ta = document.createElement("textarea");
    ta.id = "cn-e";
    ta.className = "textarea autogrow";
    ta.rows = 2;
    ta.maxLength = 500;
    ta.setAttribute("spellcheck", "false");
    ta.value = editingDraft;
    ta.addEventListener("input", () => {
      editingDraft = ta.value;
      if (typeof _uiAutoGrowTextarea === "function") _uiAutoGrowTextarea(ta);
      showEditError(null);
    });
    editWrap.appendChild(ta);

    const secretSwitch = _uiRenderSwitch({
      label: _worldUiMsg("cn_secret_switch").title,
      checked: editingSecret,
      onChange: (nextVal) => {
        editingSecret = Boolean(nextVal);
      },
    });
    secretSwitch.id = "cn-e-secret";
    editWrap.appendChild(secretSwitch);

    const errSlot = document.createElement("div");
    errSlot.id = "cn-e-slot";
    if (editErrorNode) errSlot.appendChild(editErrorNode);
    editWrap.appendChild(errSlot);

    const foot = document.createElement("div");
    foot.className = "fb-foot";

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "btn btn-primary btn-sm";
    saveBtn.dataset.editSave = "true";
    saveBtn.dataset.act = "cn-save";
    saveBtn.textContent = "Lưu";
    saveBtn.disabled = savingFactId === fact.id;
    saveBtn.addEventListener("click", () => saveFactEdit(fact));

    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn btn-sm";
    cancelBtn.dataset.act = "cn-cancel";
    cancelBtn.textContent = "Thôi";
    cancelBtn.disabled = savingFactId === fact.id;
    cancelBtn.addEventListener("click", closeFactEdit);

    foot.appendChild(saveBtn);
    foot.appendChild(cancelBtn);
    editWrap.appendChild(foot);
    return editWrap;
  };

  const moveFact = async (fact, targetPos) => {
    try {
      await callApi(`/api/fixed_facts/${fact.id}`, {
        method: "PUT",
        body: { position: targetPos },
      });
      await reloadFacts();
    } catch (e) {
      // Lỗi đã báo qua toast
    }
    focusIfLost(`cn-m-${fact.id}`);
  };

  const undoTrash = async (fact) => {
    try {
      await callApi(`/api/fixed_facts/${fact.id}/undelete`, {
        method: "POST",
      });
      let sourceList = null;
      if (typeof _worldReloadOpenFacts === "function") {
        sourceList = await _worldReloadOpenFacts();
      }
      if (!Array.isArray(sourceList)) {
        const fetched = await callApi(
          `/api/books/${bookId}/fixed_facts?include_deleted=true`,
          { silentError: true }
        ).catch(() => null);
        sourceList = Array.isArray(fetched) ? fetched : null;
      }
      const listForPos = sourceList || factsState;
      const updated = listForPos.find((f) => f.id === fact.id && f.deleted === 0);
      const newPos = updated
        ? updated.position
        : listForPos.filter((f) => f.deleted === 0).length;
      showToast(_worldUiMsg("cn_restored", { k: newPos }).title);
      focusIfLost(`cn-t-${fact.id}`);
    } catch (e) {
      // Lỗi đã báo
    }
  };

  const trashFact = async (fact) => {
    try {
      await callApi(`/api/fixed_facts/${fact.id}`, {
        method: "DELETE",
      });
    } catch (e) {
      // Lỗi đã báo qua toast
      focusIfLost(`cn-m-${fact.id}`);
      return;
    }
    await reloadFacts();
    const active = factsState.filter((f) => f.deleted === 0);
    const next = active.find((f) => f.position >= fact.position) || active[active.length - 1];
    focusIfLost(next ? `cn-t-${next.id}` : "cn-add", "cn-add");
    const msg = _worldUiMsg("cn_trashed", { k: fact.position });
    showToast(msg.title, {
      undoLabel: msg.button || "Hoàn tác",
      onUndo: () => undoTrash(fact),
    });
  };

  const buildFactRow = (fact, isFirst, isLast) => {
    const li = document.createElement("li");

    const noSpan = document.createElement("span");
    noSpan.className = "no";
    noSpan.textContent = String(fact.position);
    li.appendChild(noSpan);

    if (editingFactId === fact.id) {
      li.appendChild(buildFactEditor(fact));
      return li;
    }

    // Là chữ chứ không là nút, để bôi đen chép được. Bấm vào vẫn mở ô sửa; bàn phím thì có Sửa ở nút bên cạnh.
    const textEl = document.createElement("div");
    textEl.id = `cn-t-${fact.id}`;
    textEl.className = "cn-text";
    textEl.tabIndex = -1;
    textEl.dataset.act = "cn-open";
    textEl.textContent = fact.content;
    if (fact.author_only === 1) {
      textEl.appendChild(document.createTextNode(" "));
      const tag = document.createElement("span");
      tag.className = "tag";
      tag.appendChild(_worldCreateIcon("i-lock", "ic ic-sm"));
      tag.appendChild(document.createTextNode("Bí mật"));
      textEl.appendChild(tag);
    }
    textEl.addEventListener("click", () => {
      if (!String(window.getSelection?.() || "")) openFactEdit(fact.id);
    });
    li.appendChild(textEl);

    const moreBtn = document.createElement("button");
    moreBtn.type = "button";
    moreBtn.id = `cn-m-${fact.id}`;
    moreBtn.className = "btn btn-icon btn-sm";
    moreBtn.dataset.act = "cn-menu";
    moreBtn.dataset.factId = String(fact.id);
    moreBtn.setAttribute("aria-label", `Việc với điều số ${fact.position}`);
    moreBtn.setAttribute("aria-haspopup", "menu");
    moreBtn.appendChild(_worldCreateIcon("i-more", "ic"));
    moreBtn.addEventListener("click", () => {
      _uiOpenMenu(moreBtn, [
        {
          label: "Sửa",
          icon: "i-pen",
          onSelect: () => openFactEdit(fact.id),
        },
        {
          label: "Đưa lên",
          icon: "i-up",
          disabledReason: isFirst ? _worldUiMsg("cn_top").title : "",
          onSelect: () => moveFact(fact, fact.position - 1),
        },
        {
          label: "Đưa xuống",
          icon: "i-down",
          disabledReason: isLast ? _worldUiMsg("cn_bottom").title : "",
          onSelect: () => moveFact(fact, fact.position + 1),
        },
        {
          label: "Bỏ vào thùng rác",
          icon: "i-trash",
          danger: true,
          onSelect: () => trashFact(fact),
        },
      ]);
    });
    li.appendChild(moreBtn);
    return li;
  };

  const paintAddButton = (btn) => {
    btn.disabled = adding;
    if (adding) btn.textContent = _worldUiMsg("add_creating", null, "Đang tạo…").title;
    else btn.replaceChildren(_worldCreateIcon("i-plus", "ic ic-sm"), document.createTextNode("Thêm"));
  };

  const submitAdd = async () => {
    if (adding) return;
    showAddError(null);
    const val = addDraft.trim();
    if (!val || val.length > 500) {
      const m = _worldUiMsg(val ? "cn_too_long" : "cn_add_empty");
      showAddError(_worldMakeInlineFieldError("cn-add-err", m));
      focusAddInput();
      return;
    }
    const setAdding = (value) => {
      adding = value;
      paintAddButton(card.querySelector('[data-act="cn-add"]'));
    };
    setAdding(true);
    try {
      const created = await callApi(`/api/books/${bookId}/fixed_facts`, {
        method: "POST",
        body: { content: val, author_only: 0 },
        silentError: true,
      });
      // Chỉ xóa đúng câu vừa thêm, không xóa chữ gõ tiếp trong lúc chờ
      if (addDraft.trim() === val) {
        addDraft = "";
        card.querySelector("#cn-add").value = "";
      }
      await reloadFacts();
      const count = factsState.filter((f) => f.deleted === 0).length;
      showToast(_worldUiMsg("cn_added", { k: (created && created.position) || count }).title);
    } catch (err) {
      showAddError(makeApiError(err, "Chưa thêm được."));
    } finally {
      setAdding(false);
      focusIfLost("cn-add");
    }
  };

  const buildTrashRow = (delItem) => {
    const tRow = document.createElement("div");
    tRow.className = "cn-trash-item";

    const left = document.createElement("div");
    const txt = document.createElement("div");
    txt.className = "cn-trash-text";
    txt.textContent = delItem.content;
    left.appendChild(txt);
    if (delItem.deleted_at) {
      const sub = document.createElement("small");
      sub.textContent = _worldUiMsg("cn_trash_row", {
        date: _worldFormatShortDateVi(delItem.deleted_at),
      }).title;
      left.appendChild(sub);
    }

    const right = document.createElement("div");
    right.className = "ev-r";

    const restoreBtn = document.createElement("button");
    restoreBtn.type = "button";
    restoreBtn.id = `cn-r-${delItem.id}`;
    restoreBtn.className = "btn btn-sm";
    restoreBtn.appendChild(_worldCreateIcon("i-undo", "ic ic-sm"));
    restoreBtn.appendChild(document.createTextNode("Lấy lại"));
    restoreBtn.addEventListener("click", async () => {
      restoreBtn.disabled = true;
      try {
        await callApi(`/api/fixed_facts/${delItem.id}/undelete`, {
          method: "POST",
        });
        await reloadFacts();
        const restored = findActive(delItem.id);
        const k = restored ? restored.position : factsState.filter((f) => f.deleted === 0).length;
        showToast(_worldUiMsg("cn_restored", { k }).title);
        focusIfLost(`cn-t-${delItem.id}`, "cn-add");
      } catch (e) {
        restoreBtn.disabled = false;
        _worldFocusIfLost(restoreBtn);
      }
    });

    const purgeBtn = document.createElement("button");
    purgeBtn.type = "button";
    purgeBtn.id = `cn-p-${delItem.id}`;
    purgeBtn.className = "btn btn-sm btn-quiet";
    purgeBtn.textContent = "Xóa hẳn…";
    purgeBtn.addEventListener("click", async () => {
      const titleMsg = _worldUiMsg("cn_purge_title", { text: delItem.content });
      const bodyMsg = _worldUiMsg("cn_purge_body");
      const ok = await _uiConfirm({
        title: titleMsg.title,
        body: [bodyMsg.title, bodyMsg.body].filter(Boolean),
        confirmLabel: "Xóa hẳn",
        cancelLabel: "Thôi",
        danger: true,
        dangerIcon: "i-trash",
        trigger: purgeBtn,
      });
      if (!ok) return;
      try {
        await callApi(`/api/fixed_facts/${delItem.id}/purge`, {
          method: "POST",
        });
        await reloadFacts();
        showToast(_worldUiMsg("cn_purged").title);
        focusIfLost("cn-trash-h", "cn-add");
      } catch (e) {
        // Lỗi đã báo
      }
    });

    right.appendChild(restoreBtn);
    right.appendChild(purgeBtn);
    tRow.appendChild(left);
    tRow.appendChild(right);
    return tRow;
  };

  const buildTrash = (deletedFacts) => {
    const box = document.createElement("div");
    const intro = document.createElement("p");
    intro.className = "w-small";
    intro.textContent = _worldUiMsg("cn_trash_intro").title;
    box.appendChild(intro);
    for (const delItem of deletedFacts) box.appendChild(buildTrashRow(delItem));

    const row = _uiRenderCollapsible({
      title: _worldUiMsg("cn_trash_link", { k: deletedFacts.length }).title,
      bodyNode: box,
      open: _fixedFactTrashExpanded,
      onToggle: (open) => {
        _fixedFactTrashExpanded = open;
      },
    });
    const head = row.querySelector(".srow-h");
    head.id = "cn-trash-h";
    head.dataset.act = "cn-trash";
    const group = document.createElement("div");
    group.className = "srows pl-end";
    group.appendChild(row);
    return group;
  };

  const drawContents = () => {
    card.replaceChildren();

    const activeFacts = factsState.filter((f) => f.deleted === 0);
    const deletedFacts = factsState.filter((f) => f.deleted === 1);
    const publicChars = activeFacts
      .filter((f) => !f.author_only)
      .reduce((sum, f) => sum + String(f.content || "").length, 0);

    const head = _worldBuildSectionHead("cn-t", "Điều luôn đúng", "cn_page");
    const count = document.createElement("span");
    count.className = "w-sec-count";
    count.textContent = _worldUiMsg("cn_count", { k: activeFacts.length, c: publicChars }).title;
    head.appendChild(count);
    card.appendChild(head);

    if (loadErrorActive) {
      const box = _uiRenderLoadError({ timeText: loadErrorTime, onReload: reloadFacts });
      box.classList.add("w-msg-gap");
      card.appendChild(box);
    }

    if (activeFacts.length > _FIXED_FACTS_WARN_COUNT_THRESHOLD) {
      const m = _worldUiMsg("cn_long", { k: activeFacts.length });
      const warnBox = _uiRenderMessage({
        kind: "warn",
        title: m.title,
        body: m.body,
        buttonLabel: m.button,
        onButton: () => navigateTo("#/world/lore_entries"),
      });
      warnBox.classList.add("w-msg-gap");
      card.appendChild(warnBox);
    }

    if (activeFacts.length === 0) {
      const emptyMsg = _worldUiMsg("cn_empty");
      card.appendChild(
        _uiRenderEmpty({
          picture: "hall",
          title: emptyMsg.title,
          body: emptyMsg.body,
        })
      );
    } else {
      const ol = document.createElement("ol");
      ol.className = "canon";
      activeFacts.forEach((fact, i) => {
        ol.appendChild(buildFactRow(fact, i === 0, i === activeFacts.length - 1));
      });
      card.appendChild(ol);
    }

    // Ô thêm ở cuối danh sách (Enter cũng thêm)
    const addForm = document.createElement("form");
    addForm.className = "add-row";
    addForm.autocomplete = "off";

    const addLbl = document.createElement("label");
    addLbl.className = "sr";
    addLbl.setAttribute("for", "cn-add");
    addLbl.textContent = "Thêm một điều luôn đúng";

    const addInput = document.createElement("input");
    addInput.type = "text";
    addInput.id = "cn-add";
    addInput.className = "input";
    addInput.setAttribute("spellcheck", "false");
    addInput.placeholder = "Ví dụ: Linh 24 tuổi, là em họ của Nam.";
    addInput.value = addDraft;
    addInput.addEventListener("input", () => {
      addDraft = addInput.value;
      showAddError(null);
    });

    const addBtn = document.createElement("button");
    addBtn.type = "submit";
    addBtn.className = "btn";
    addBtn.dataset.act = "cn-add";
    paintAddButton(addBtn);

    const addErrSlot = document.createElement("div");
    addErrSlot.id = "cn-add-slot";
    if (addErrorNode) addErrSlot.appendChild(addErrorNode);

    addForm.appendChild(addLbl);
    addForm.appendChild(addInput);
    addForm.appendChild(addBtn);
    addForm.addEventListener("submit", (ev) => {
      ev.preventDefault();
      submitAdd();
    });
    card.appendChild(addForm);
    card.appendChild(addErrSlot);

    if (deletedFacts.length > 0) card.appendChild(buildTrash(deletedFacts));
  };

  const renderCardContents = () => {
    _uiKeepFocus(card, drawContents);
    const ta = card.querySelector("#cn-e");
    if (ta) _uiAutoGrowTextarea(ta);
    _uiSyncScreenEditingState(card);
  };

  renderCardContents();
  card._worldFactsApi = {
    getActiveFacts: () => factsState.filter((f) => f.deleted === 0),
    isEditing: () => editingFactId !== null,
    isDirty,
    getDirtyLabel,
    getEditingPosition,
    focusAddInput,
    reload: reloadFacts,
  };
  return card;
}

/**
 * Hiển thị màn hình Thiết định (#/world và #/world/<mục>).
 */
/** Chưa tải được dữ liệu của màn: báo ngay trên trang kèm nút tải lại, không để khung chờ đứng mãi. */
function _worldShowLoadError(container, what, reload) {
  const failed = _uiGetMessage("er_load_failed", { what });
  container.replaceChildren(
    _uiRenderMessage({
      kind: "err",
      title: failed.title,
      body: failed.body,
      buttonLabel: failed.button,
      onButton: () => {
        _uiClearApiErrorBanner(true);
        reload();
      },
    })
  );
}

async function renderWorldScreen(
  container,
  subSection = "setting_profile",
  subParam = null
) {
  const myGen = ++_worldLoadGen;
  const routeToken = typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;
  const isStaleLoad = () =>
    myGen !== _worldLoadGen ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken);

  _worldClearDirtyGuard();
  _worldReloadOpenFacts = null;

  const legacyLedgerTab = _LEGACY_PLOT_LEDGER_TABS[subSection] || null;
  const isEditHistory = subSection === "edit_history";
  const targetSubId = legacyLedgerTab ? "plot_ledger" : subSection;
  const validSub = isEditHistory
    ? { id: "edit_history", label: "Lịch sử sửa" }
    : WORLD_SUBSECTIONS.find((s) => s.id === targetSubId) || WORLD_SUBSECTIONS[0];

  const topbarTitle =
    validSub.id === "characters" || validSub.id === "address_terms"
      ? "Nhân vật"
      : validSub.id === "plot_ledger"
        ? "Cốt truyện"
        : validSub.id === "story_events"
          ? "Biên niên"
          : "Thế giới";

  container.replaceChildren();
  if (typeof _uiCreateSkeletonBlock === "function") {
    container.appendChild(_uiCreateSkeletonBlock("list"));
  }

  let activeBooks = [];
  try {
    const booksRes = await callApi("/api/books");
    if (isStaleLoad()) return;
    activeBooks = Array.isArray(booksRes)
      ? booksRes.filter((b) => b.deleted === 0 && b.setup_status !== "preparing")
      : [];
  } catch (e) {
    if (isStaleLoad()) return;
    _worldShowLoadError(container, "danh sách sách", () => renderWorldScreen(container, subSection, subParam));
    return;
  }

  const selectedBook = _resolveSelectedBook(activeBooks);

  updateTopbar({
    visible: true,
    title: topbarTitle,
    backHash: null,
  });

  // Chưa có sách nào
  if (!selectedBook) {
    container.replaceChildren();
    const emptyWrap = document.createElement("div");
    emptyWrap.className = "world-empty-wrap";

    const card = document.createElement("section");
    card.className = "settings-card world-no-book-card";

    const msg = document.createElement("p");
    msg.className = "world-no-book-text";
    msg.textContent = "Chưa có sách. Tạo sách ở Tủ sách.";

    const goShelfBtn = document.createElement("a");
    goShelfBtn.href = "#/shelf";
    goShelfBtn.className = "btn btn-primary";
    goShelfBtn.textContent = "Mở Tủ sách";

    card.appendChild(msg);
    card.appendChild(goShelfBtn);
    emptyWrap.appendChild(card);
    container.appendChild(emptyWrap);
    return;
  }

  if (validSub.id === "characters" || validSub.id === "address_terms") {
    const parts = validSub.id === "address_terms" ? ["address"] : window.location.hash.split("/").slice(3);
    await renderCharactersSubsection(container, selectedBook.id, parts);
    return;
  }

  // Ba thẻ con mới của khu Thế giới (GĐ8b-NV08a)
  if (validSub.id === "setting_profile") {
    let profileData = null;
    let factsData = [];
    let charactersData = [];
    try {
      const [profRes, factsRes, charsRes] = await Promise.all([
        callApi(`/api/books/${selectedBook.id}/setting_profile`),
        callApi(`/api/books/${selectedBook.id}/fixed_facts?include_deleted=true`),
        callApi(`/api/books/${selectedBook.id}/characters?include_deleted=true`),
      ]);
      if (isStaleLoad()) return;
      profileData = profRes;
      factsData = Array.isArray(factsRes) ? factsRes : [];
      charactersData = Array.isArray(charsRes) ? charsRes : [];
    } catch (e) {
      if (isStaleLoad()) return;
      _worldShowLoadError(container, "bối cảnh của sách", () => renderWorldScreen(container, subSection, subParam));
      return;
    }

    const { screen, nextSlot, pad } = _buildWorldAreaShell({
      book: selectedBook,
      activeTab: "setting_profile",
    });

    let profileCard = null;
    let factsCard = null;

    const refreshNextBar = () => {
      const pApi = profileCard && profileCard._worldProfileApi;
      const fApi = factsCard && factsCard._worldFactsApi;
      const prof = pApi ? pApi.getProfile() : profileData;
      const activeFacts = fApi ? fApi.getActiveFacts() : [];

      // Điều đặc biệt để trống thì coi như không có, nên không nhắc.
      const unsetQuestions = _WORLD_SETTING_QUESTIONS.filter((q) => !q.many && !prof[q.field]);

      const activeChars = charactersData.filter((c) => c.deleted === 0);
      const hasValidNarrator =
        prof.pov_character_id !== null &&
        prof.pov_character_id !== undefined &&
        activeChars.some((c) => c.id === prof.pov_character_id);
      const needsNarrator =
        (prof.narrative_pov === "first_person" || prof.narrative_pov === "third_limited") &&
        !hasValidNarrator;

      const isEditingProfile = Boolean(pApi && pApi.isEditing());
      const isEditingFact = Boolean(fApi && fApi.isEditing());

      const state = {
        editing:
          isEditingProfile
            ? { what: "sửa hồ sơ bối cảnh" }
            : isEditingFact
              ? { what: `sửa điều số ${fApi.getEditingPosition()}` }
              : false,
        profile_unset:
          unsetQuestions.length > 0
            ? { fields: unsetQuestions.map((q) => q.name).join(", ") }
            : false,
        narrator_missing: needsNarrator
          ? {
              pov:
                _findOptionLabel(WORLD_NARRATIVE_POV_OPTIONS, prof.narrative_pov) || "",
            }
          : false,
        canon_long:
          activeFacts.length > _FIXED_FACTS_WARN_COUNT_THRESHOLD
            ? { k: activeFacts.length }
            : false,
        canon_empty: activeFacts.length === 0,
      };

      _worldMountNextBar(nextSlot, "world", state, {}, (chosen) => {
        if (!chosen) return;
        if (chosen.id === "profile_unset") {
          if (pApi) pApi.openEdit(unsetQuestions[0].field);
        } else if (chosen.id === "narrator_missing") {
          if (pApi) pApi.openEdit();
        } else if (chosen.id === "canon_long") {
          navigateTo("#/world/lore_entries");
        } else if (chosen.id === "canon_empty") {
          if (fApi) fApi.focusAddInput();
        }
      });
    };

    profileCard = _buildSettingProfileCard(
      selectedBook.id,
      profileData,
      charactersData,
      () => refreshNextBar(),
      { onStateChange: refreshNextBar }
    );
    factsCard = _buildFixedFactsCard(selectedBook.id, factsData, {
      onStateChange: refreshNextBar,
    });

    const cols = document.createElement("div");
    cols.className = "w-setting";
    cols.appendChild(profileCard);
    cols.appendChild(factsCard);
    pad.appendChild(cols);
    refreshNextBar();

    _worldReloadOpenFacts = async () => {
      if (isStaleLoad() || !factsCard || !factsCard._worldFactsApi) return null;
      return factsCard._worldFactsApi.reload();
    };

    _worldRegisterDirtyGuard(
      () =>
        Boolean(
          (profileCard._worldProfileApi && profileCard._worldProfileApi.isDirty()) ||
            (factsCard._worldFactsApi && factsCard._worldFactsApi.isDirty())
        ),
      () =>
        profileCard._worldProfileApi && profileCard._worldProfileApi.isDirty()
          ? "hồ sơ bối cảnh"
          : factsCard._worldFactsApi.getDirtyLabel()
    );

    if (isStaleLoad()) return;
    container.replaceChildren(screen);
    return;
  }

  if (validSub.id === "lore_entries") {
    await renderLoreEntriesScreen(container, selectedBook, subParam, isStaleLoad);
    return;
  }

  if (validSub.id === "edit_history") {
    await renderWorldHistoryScreen(container, selectedBook, isStaleLoad);
    return;
  }

  // Khu Cốt truyện dùng khung mới 4 thẻ con (GĐ8b-NV08b)
  if (validSub.id === "plot_ledger") {
    await renderPlotLedgerSubsection(
      container,
      selectedBook,
      legacyLedgerTab || "units",
      isStaleLoad
    );
    return;
  }

  // Biên niên dùng chung _buildWorldAreaShell (GĐ8b-NV08c)
  if (validSub.id === "story_events") {
    await renderStoryEventsSubsection(container, selectedBook, {
      isStaleLoad,
    });
    return;
  }
}
