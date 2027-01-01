/* ==========================================================================
   presets.js — Màn hình Thiết lập (#/presets/style, #/presets/roles và khung chung)
   Năm trang con dùng chung một bản đang sửa; ba trang Sẵn sàng, Bộ luật máy,
   Danh sách tránh nằm ở presets_checks.js.
   ========================================================================== */

const _PRESET_ROLE_LABELS = {
  outline: "Lập dàn ý",
  brief: "Chuẩn bị cảnh",
  draft: "Viết chương",
  hint_select: "Gợi ý",
  refine: "Sửa văn",
  summarize: "Biên niên",
  update_state: "Cập nhật sổ truyện",
  consolidate: "Gộp hồi",
  plan_unit: "Chia chặng",
  quick_chat: "Hỏi nhanh",
  card_suggest: "Thiết kế nhân vật",
  story_questions: "Hỏi ý tác giả",
  story_directions: "Đưa hướng truyện",
  setting_suggest: "Gợi ý bối cảnh",
};

const _PRESET_ROLE_GROUPS = [
  {
    group: "Viết một chương",
    roles: [
      { key: "outline", desc: "Soạn dàn ý chương từ kế hoạch hồi và sổ truyện.", fallback: true },
      { key: "brief", desc: "Soạn bản giao từng cảnh cho bước Viết chương, từ dàn ý bạn đã duyệt.", fallback: true },
      { key: "draft", desc: "Viết chính văn theo bản giao của từng cảnh.", fallback: true },
      { key: "refine", desc: "Sửa chương theo chỗ máy kiểm tra thấy và danh sách tránh của sách.", fallback: true },
    ],
  },
  {
    group: "Sau mỗi chương",
    roles: [
      { key: "summarize", desc: "Ghi cảnh, ngày và sự kiện của chương vào biên niên.", fallback: true },
      { key: "update_state", desc: "Ghi tình trạng, quan hệ, mục tiêu sau chương; đề xuất nào cần bạn thì vào Chờ duyệt.", fallback: true },
    ],
  },
  {
    group: "Khi bạn bấm",
    roles: [
      { key: "plan_unit", desc: "Đề xuất kế hoạch cho một hồi (chặng, vai, mạch ngầm chính), hoặc chia một arc thành các hồi.", fallback: false },
      { key: "consolidate", desc: "Khi bạn gộp một hồi hay một arc: viết tóm tắt, viết lại đoạn \"Con người lúc này\" của nhân vật, soạn hồ sơ cho người vừa nâng hạng.", fallback: false },
      { key: "card_suggest", desc: "Đọc ghi chú bạn dán cùng hồ sơ và truyện đã viết, đề xuất ba hướng hồ sơ cho một nhân vật.", fallback: false },
    ],
  },
  {
    group: "Khi thiết lập sách",
    roles: [
      { key: "story_questions", desc: "Đọc ý tưởng của bạn rồi hỏi thêm vài câu trước khi đưa hướng truyện.", fallback: false },
      { key: "story_directions", desc: "Đưa ba hướng truyện từ ý tưởng, bối cảnh và các câu bạn đã trả lời.", fallback: false },
      { key: "setting_suggest", desc: "Dựng thế giới của truyện theo hướng bạn đã chọn, từng mục để bạn nhận hay bỏ.", fallback: false },
    ],
  },
];

const _PRESET_STYLE_KEYS = [
  "chapter_length_words",
  "plot_density",
  "style_note",
  "auto_refine",
  "refine_unit",
  "brief_enabled",
  "update_state_enabled",
];

const _PRESET_REASONING_EFFORT_OPTIONS = [
  { value: "", label: "Theo model" },
  { value: "none", label: "Tắt" },
  { value: "low", label: "Thấp" },
  { value: "medium", label: "Vừa" },
  { value: "high", label: "Cao" },
];

const _PRESET_ROLE_TABLE_KEYS = new Set([
  "role_models",
  "role_fallback_models",
  "role_temperatures",
  "role_max_output_tokens",
  "role_reasoning_efforts",
  "context_budget_chars",
  "rule_switches",
]);

const _PRESET_TABS = [
  { key: "ready", label: "Sẵn sàng", bookOnly: true },
  { key: "style", label: "Cách viết" },
  { key: "roles", label: "Vai AI" },
  { key: "rules", label: "Bộ luật máy" },
  { key: "avoid", label: "Danh sách tránh", bookOnly: true },
];

const _PRESET_DENSITY_LABELS = { slice_of_life: "Đời thường", balanced: "Cân bằng", driven: "Dồn dập" };

const _PRESET_FIELD_LABELS = {
  chapter_length_words: "Độ dài chương",
  style_note: "Văn phong",
  plot_density: "Mật độ cốt truyện",
  auto_refine: "Tự sửa văn sau khi viết",
  refine_unit: "Cách sửa văn",
  brief_enabled: "Chuẩn bị cảnh trước khi viết",
  update_state_enabled: "Cập nhật sổ truyện sau mỗi chương",
  knowledge_tracking_enabled: "Theo dõi ai biết gì",
  lexicon_reduplicative_enabled: "Gợi ý từ láy",
  lexicon_idiom_enabled: "Gợi ý thành ngữ",
  custom_notes: "Ghi chú cho mọi vai",
  extra_role_prompts: "Lời dặn thêm",
  role_models: "Model",
  role_fallback_models: "Model dự phòng",
  role_temperatures: "Nhiệt độ",
  role_max_output_tokens: "Số chữ ra tối đa",
  role_reasoning_efforts: "Mức suy nghĩ",
  context_budget_chars: "Ngân sách đầu vào",
  looks_absent_chapters: "Số chương vắng mặt để tả lại ngoại hình",
  event_retire_after_chapters: "Số chương nhớ sự kiện",
  brief_text_chars: "Độ dài bản giao",
  brief_card_chars: "Độ dài thẻ nhân vật bản giao",
  rule_switches: "Luật máy",
};

// Giá trị mặc định của app cho các ô hiện trên hai trang.
// Giữ khớp DEFAULT_PRESET ở app/preset/preset.py (test kiểm).
const _PRESET_APP_DEFAULTS = {
  chapter_length_words: 3000,
  plot_density: "balanced",
  style_note: "",
  auto_refine: true,
  refine_unit: "chapter",
  brief_enabled: true,
  update_state_enabled: true,
  custom_notes: "",
  extra_role_prompts: {},
  role_models: {},
  role_fallback_models: {},
  role_temperatures: { summarize: 0.2, update_state: 0.2, consolidate: 0.2 },
  role_max_output_tokens: {},
  role_reasoning_efforts: {},
  context_budget_chars: {
    outline: 110000,
    brief: 366000,
    draft: 90000,
    refine: 110000,
    summarize: 30000,
    update_state: 132000,
    plan_unit: 170000,
    consolidate: 120000,
  },
  rule_switches: {},
};

// Lựa chọn "Không có" của Model dự phòng ở sách, ghi thành null.
const _PRESET_FALLBACK_NONE = "__none__";

let _presetsLoadGen = 0;
let _presetsSession = null;

function _presetsResetSessionState() {
  if (_presetsSession) {
    for (const info of _presetsSession.roleTests.values()) {
      if (info && info.timerId !== null && info.timerId !== undefined) {
        clearInterval(info.timerId);
      }
    }
    _presetsSession.testAllRunGen += 1;
  }
  _presetsSession = null;
}

function _hasUnsavedPresets(sess) {
  return (
    sess.saving ||
    !_arePresetValuesEqual(sess.bookDraft, sess.bookSavedConfig) ||
    !_arePresetValuesEqual(sess.globalDraft, sess.globalSavedConfig)
  );
}

function _tlMsg(key, params) {
  if (typeof _uiGetMessage === "function") {
    return _uiGetMessage(key, params) || { title: "", body: "", button: "" };
  }
  return { title: key, body: "", button: "" };
}

function _tlIcon(id, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") {
    return _uiCreateIcon(id, cls);
  }
  const sp = document.createElement("span");
  sp.className = cls;
  return sp;
}

function _tlEl(tag, cls = "", text = null) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== null) el.textContent = text;
  return el;
}

function _tlBtn(cls, label, icon = null) {
  const btn = _tlEl("button", cls);
  btn.type = "button";
  if (icon) btn.appendChild(_tlIcon(icon));
  btn.appendChild(document.createTextNode(label));
  return btn;
}

function _tlInfoBtn(key, label) {
  if (typeof _uiCreateInfoButton === "function") {
    return _uiCreateInfoButton(key, label);
  }
  return document.createTextNode("");
}

function _tlFormatIntVi(val) {
  if (val === null || val === undefined || val === "") return "";
  const n = Math.round(Number(val));
  if (!Number.isFinite(n)) return "";
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

function _tlFormatTempVi(val) {
  if (val === null || val === undefined || val === "") return "";
  return String(val).replace(".", ",");
}

function _tlParseIntStrict(raw) {
  const cleaned = String(raw || "").replace(/[.\s]/g, "").trim();
  if (!cleaned) return { empty: true, ok: true, value: null };
  if (!/^-?\d+$/.test(cleaned)) return { empty: false, ok: false, value: null };
  return { empty: false, ok: true, value: parseInt(cleaned, 10) };
}

function _tlParseTempStrict(raw) {
  const cleaned = String(raw || "").trim().replace(",", ".");
  if (!cleaned) return { empty: true, ok: true, value: null };
  if (!/^-?\d+(?:\.\d+)?$/.test(cleaned)) return { empty: false, ok: false, value: null };
  const num = Number(cleaned);
  if (!Number.isFinite(num)) return { empty: false, ok: false, value: null };
  return { empty: false, ok: true, value: num };
}

function _clonePresetValue(value) {
  if (value === null || typeof value !== "object") {
    return value;
  }
  if (Array.isArray(value)) {
    return value.map((item) => _clonePresetValue(item));
  }
  const copy = {};
  for (const key of Object.keys(value)) {
    copy[key] = _clonePresetValue(value[key]);
  }
  return copy;
}

function _arePresetValuesEqual(a, b) {
  if (a === b) return true;
  if (typeof a === "number" && typeof b === "number" && Number.isNaN(a) && Number.isNaN(b)) {
    return true;
  }
  if (a === null || b === null || typeof a !== "object" || typeof b !== "object") {
    return false;
  }
  if (Array.isArray(a) !== Array.isArray(b)) {
    return false;
  }
  if (Array.isArray(a)) {
    if (a.length !== b.length) return false;
    for (let i = 0; i < a.length; i += 1) {
      if (!_arePresetValuesEqual(a[i], b[i])) return false;
    }
    return true;
  }
  const keysA = Object.keys(a).filter((k) => a[k] !== undefined);
  const keysB = Object.keys(b).filter((k) => b[k] !== undefined);
  if (keysA.length !== keysB.length) return false;
  for (const key of keysA) {
    if (!Object.prototype.hasOwnProperty.call(b, key)) return false;
    if (!_arePresetValuesEqual(a[key], b[key])) return false;
  }
  return true;
}

function _setPresetRoleTableEntry(draft, tableKey, role, value) {
  if (!draft[tableKey] || typeof draft[tableKey] !== "object") {
    draft[tableKey] = {};
  }
  draft[tableKey][role] = value;
}

function _deletePresetRoleTableEntry(draft, tableKey, role) {
  if (!draft[tableKey] || typeof draft[tableKey] !== "object") {
    return;
  }
  delete draft[tableKey][role];
  if (Object.keys(draft[tableKey]).length === 0) {
    delete draft[tableKey];
  }
}

/** Câu báo sau khi lưu: chỉ đổi một luật máy thì nói rõ luật ấy, còn lại báo chung. */
function _buildPresetSavedText(sess, savedCfg, sentCfg, getInherited, scopeTitle) {
  const changes = _buildPresetConflictEntries(savedCfg, sentCfg, savedCfg);
  const only = changes.length === 1 && changes[0].key === "rule_switches" ? changes[0] : null;
  const isOn = (has, val) => (has ? val : getInherited("rule_switches", only.role)) !== false;
  if (!only || isOn(only.myHas, only.myVal) === isOn(only.theirHas, only.theirVal)) {
    return _tlMsg("set_saved", { scope: scopeTitle }).title;
  }
  const turnedOn = isOn(only.myHas, only.myVal);
  let key = turnedOn ? "lu_rule_on" : "lu_rule_off";
  if (!turnedOn && only.role === _NARRATOR_RULE_ID && sess.activeScope === "book") key = "lu_ngke_off";
  const msg = _tlMsg(key, { rule: _getStyleRuleTitle(only.role) });
  return `${msg.title} ${msg.body}`;
}

/** Đưa phần sửa thêm sau lúc bấm Lưu (sentCfg -> currentCfg) lên bản máy chủ vừa trả. */
function _rebasePresetDraft(serverCfg, sentCfg, currentCfg) {
  return _applyPresetConflictChoices(
    serverCfg,
    _buildPresetConflictEntries(sentCfg, currentCfg, sentCfg)
  );
}

function _countPresetChanges(savedCfg, draftCfg) {
  let count = 0;
  const allKeys = new Set([...Object.keys(savedCfg || {}), ...Object.keys(draftCfg || {})]);
  for (const key of allKeys) {
    if (_PRESET_ROLE_TABLE_KEYS.has(key) || key === "extra_role_prompts") {
      const sTbl = (savedCfg && typeof savedCfg[key] === "object" && savedCfg[key]) || {};
      const dTbl = (draftCfg && typeof draftCfg[key] === "object" && draftCfg[key]) || {};
      const roles = new Set([...Object.keys(sTbl), ...Object.keys(dTbl)]);
      for (const r of roles) {
        const sHas = Object.prototype.hasOwnProperty.call(sTbl, r);
        const dHas = Object.prototype.hasOwnProperty.call(dTbl, r);
        if (sHas !== dHas || (sHas && !_arePresetValuesEqual(sTbl[r], dTbl[r]))) {
          count += 1;
        }
      }
      continue;
    }
    const sHas = Boolean(savedCfg && Object.prototype.hasOwnProperty.call(savedCfg, key));
    const dHas = Boolean(draftCfg && Object.prototype.hasOwnProperty.call(draftCfg, key));
    if (sHas !== dHas || (sHas && !_arePresetValuesEqual(savedCfg[key], draftCfg[key]))) {
      count += 1;
    }
  }
  return count;
}

function _getStyleRuleTitle(ruleId) {
  const rules = (_presetsSession && _presetsSession.styleRules && _presetsSession.styleRules.rules) || [];
  const found = rules.find((r) => r.id === ruleId);
  return found ? found.title : _PRESET_FIELD_LABELS.rule_switches;
}

function _formatPresetConflictValue(key, val, isSet) {
  if (!isSet) {
    const isGlobal = _presetsSession && _presetsSession.activeScope === "global";
    // Ở Thiết lập chung, luật không ghi gì là luật đang bật.
    if (isGlobal && key === "rule_switches") return "Bật";
    return "Theo Thiết lập chung";
  }
  if (val === null) return key === "role_fallback_models" ? _tlMsg("rl_fb_none").title : "Theo model";
  if (val === true) return "Bật";
  if (val === false) return "Tắt";
  if (key === "chapter_length_words") return `${_tlFormatIntVi(val)} từ`;
  if (key === "plot_density") {
    return _PRESET_DENSITY_LABELS[val] || String(val);
  }
  if (key === "refine_unit") {
    return { chapter: "Viết lại cả chương", patch: "Vá từng chỗ (đang thử)", segment: "Từng đoạn" }[val] || String(val);
  }
  if (key === "role_reasoning_efforts") {
    const found = _PRESET_REASONING_EFFORT_OPTIONS.find((opt) => opt.value === val);
    return found ? found.label : String(val);
  }
  if (key === "role_temperatures") return _tlFormatTempVi(val);
  if (key === "role_max_output_tokens" || key === "context_budget_chars") return _tlFormatIntVi(val);
  return String(val ?? "");
}

function _buildPresetConflictEntries(baseCfg, myCfg, serverCfg) {
  const entries = [];
  const allKeys = Array.from(
    new Set([
      ...Object.keys(baseCfg || {}),
      ...Object.keys(myCfg || {}),
      ...Object.keys(serverCfg || {}),
    ])
  ).sort();

  const pushEntry = (key, role, baseHas, baseVal, myHas, myVal, theirHas, theirVal) => {
    const myChanged = myHas !== baseHas || (myHas && !_arePresetValuesEqual(myVal, baseVal));
    const theirChanged = theirHas !== baseHas || (theirHas && !_arePresetValuesEqual(theirVal, baseVal));
    if (!myChanged && !theirChanged) return;
    if (myChanged && theirChanged && myHas === theirHas && _arePresetValuesEqual(myVal, theirVal)) {
      return;
    }
    const baseLabel = _PRESET_FIELD_LABELS[key] || key;
    let label = role ? `${baseLabel} (${_PRESET_ROLE_LABELS[role] || role})` : baseLabel;
    if (key === "rule_switches") label = _getStyleRuleTitle(role);
    entries.push({
      key,
      role,
      label,
      myChanged,
      theirChanged,
      myHas,
      myVal: _clonePresetValue(myVal),
      theirHas,
      theirVal: _clonePresetValue(theirVal),
      choice: myChanged ? "mine" : "theirs",
    });
  };

  for (const key of allKeys) {
    if (_PRESET_ROLE_TABLE_KEYS.has(key) || key === "extra_role_prompts") {
      const bTbl = (baseCfg && typeof baseCfg[key] === "object" && baseCfg[key]) || {};
      const mTbl = (myCfg && typeof myCfg[key] === "object" && myCfg[key]) || {};
      const sTbl = (serverCfg && typeof serverCfg[key] === "object" && serverCfg[key]) || {};
      const roles = Array.from(
        new Set([...Object.keys(bTbl), ...Object.keys(mTbl), ...Object.keys(sTbl)])
      ).sort();
      for (const role of roles) {
        const bHas = Object.prototype.hasOwnProperty.call(bTbl, role);
        const mHas = Object.prototype.hasOwnProperty.call(mTbl, role);
        const sHas = Object.prototype.hasOwnProperty.call(sTbl, role);
        pushEntry(key, role, bHas, bTbl[role], mHas, mTbl[role], sHas, sTbl[role]);
      }
      continue;
    }
    const bHas = Boolean(baseCfg && Object.prototype.hasOwnProperty.call(baseCfg, key));
    const mHas = Boolean(myCfg && Object.prototype.hasOwnProperty.call(myCfg, key));
    const sHas = Boolean(serverCfg && Object.prototype.hasOwnProperty.call(serverCfg, key));
    pushEntry(
      key,
      null,
      bHas,
      bHas ? baseCfg[key] : undefined,
      mHas,
      mHas ? myCfg[key] : undefined,
      sHas,
      sHas ? serverCfg[key] : undefined
    );
  }
  return entries;
}

function _applyPresetConflictChoices(serverCfg, entries) {
  const merged = _clonePresetValue(serverCfg || {});
  for (const item of entries) {
    if (item.choice !== "mine") continue;
    if (item.role !== null) {
      if (item.myHas) {
        _setPresetRoleTableEntry(merged, item.key, item.role, _clonePresetValue(item.myVal));
      } else {
        _deletePresetRoleTableEntry(merged, item.key, item.role);
      }
    } else if (item.myHas) {
      merged[item.key] = _clonePresetValue(item.myVal);
    } else {
      delete merged[item.key];
    }
  }
  return merged;
}

function _formatPresetPovText(settingProfile) {
  const povValue = settingProfile && settingProfile.narrative_pov;
  if (!povValue || typeof WORLD_NARRATIVE_POV_OPTIONS === "undefined") {
    return "Chưa đặt ngôi kể.";
  }
  const found = WORLD_NARRATIVE_POV_OPTIONS.find((opt) => opt.value === povValue);
  return found ? found.label : "Chưa đặt ngôi kể.";
}

async function _fetchOptionalProvidersInfo() {
  try {
    const data = await callApi("/api/providers", { silentError: true });
    if (data && typeof data === "object") {
      return {
        modelNames: Array.isArray(data.model_names) ? data.model_names : [],
        chatModel: String(data.chat_model || ""),
        models: Array.isArray(data.models) ? data.models : [],
        defaultRoleModels: data.default_role_models || {},
      };
    }
  } catch (_e) {
    // Chưa cài AI (409)
  }
  return { modelNames: [], chatModel: "", models: [], defaultRoleModels: {} };
}

async function _fetchOptionalStyleRules() {
  try {
    const data = await callApi("/api/style_rules", { silentError: true });
    if (data && Array.isArray(data.rules)) return data;
  } catch (_e) {
    // Trang Bộ luật máy tự hiện lỗi kèm nút tải lại
  }
  return null;
}

async function _fetchOptionalRolePrompts() {
  try {
    const data = await callApi("/api/role_prompts", { silentError: true });
    if (data && typeof data === "object") {
      return data;
    }
  } catch (_e) {
    // Bỏ qua nếu chưa lấy được lời dặn gốc
  }
  return {};
}

async function _fetchOptionalSettingProfile(bookId) {
  try {
    const data = await callApi(`/api/books/${bookId}/setting_profile`, {
      silentError: true,
    });
    if (data && typeof data === "object") {
      return data;
    }
  } catch (_e) {
    // Không chặn màn
  }
  return null;
}

async function _countBooksWithStyleOverride(books) {
  const activeBooks = (books || []).filter((b) => b && b.deleted === 0);
  if (activeBooks.length === 0) return 0;
  const results = await Promise.allSettled(
    activeBooks.map((b) => callApi(`/api/presets?book_id=${b.id}`, { silentError: true }))
  );
  let count = 0;
  for (const r of results) {
    if (r.status === "fulfilled" && r.value && r.value.config_json) {
      const cfg = r.value.config_json;
      if (_PRESET_STYLE_KEYS.some((k) => Object.prototype.hasOwnProperty.call(cfg, k))) {
        count += 1;
      }
    }
  }
  return count;
}

function _getAllActiveRoleKeys() {
  const list = [];
  for (const g of _PRESET_ROLE_GROUPS) {
    for (const r of g.roles) list.push(r.key);
  }
  return list;
}

function _formatPresetSec(ms) {
  return Math.max(0, Number(ms || 0) / 1000).toFixed(1).replace(".", ",");
}

/**
 * Hiển thị màn hình Thiết lập; subTab là một khóa của _PRESET_TABS.
 */
async function renderPresetsScreen(container, subTab = "style") {
  let activeTab = subTab;
  _presetsLoadGen += 1;
  const loadGen = _presetsLoadGen;
  const routeToken = typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;
  const isStale = () =>
    loadGen !== _presetsLoadGen ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken);

  const rawCurrentBookId = typeof getCurrentBookId === "function" ? getCurrentBookId() : null;
  const railModeIsGlobal = typeof _currentRailMode === "string" && _currentRailMode === "global";

  // Kiểm tra có thể tái dùng phiên đang mở khi chuyển qua lại giữa Cách viết <-> Vai AI không
  // Thẻ trình duyệt khác vừa mở sách khác: còn phần sửa dở thì ở lại sách đang sửa.
  const canReuseSession =
    _presetsSession &&
    (_presetsSession.bookId === rawCurrentBookId || _hasUnsavedPresets(_presetsSession)) &&
    Boolean(_presetsSession.initialized);

  const showLoadFailed = () => {
    if (isStale()) return;
    const msg = _tlMsg("set_load_failed");
    const pad = document.createElement("div");
    pad.className = "pad app-pad";
    pad.appendChild(
      _uiRenderMessage({
        kind: "err",
        title: msg.title,
        body: msg.body,
        buttonLabel: msg.button,
        onButton: () => renderPresetsScreen(container, subTab),
      })
    );
    container.replaceChildren(pad);
  };

  if (!canReuseSession) {
    let authStatus;
    try {
      authStatus = await callApi("/api/auth/status", { silentError: true });
    } catch (_e) {
      showLoadFailed();
      return;
    }
    if (isStale()) return;
    if (!authStatus || !authStatus.logged_in) {
      navigateTo("#/login");
      return;
    }

    updateTopbar({
      visible: true,
      title: "Thiết lập",
      backHash: null,
    });

    container.replaceChildren(
      typeof _uiRenderSkeleton === "function" ? _uiRenderSkeleton(4) : document.createTextNode("")
    );

    let globalPresetRes;
    let booksRes;
    let provInfo;
    let rolePrompts;
    let styleRules;
    try {
      const [pRes, bRes, prRes, rpRes, srRes] = await Promise.all([
        callApi("/api/presets", { silentError: true }),
        callApi("/api/books", { silentError: true }),
        _fetchOptionalProvidersInfo(),
        _fetchOptionalRolePrompts(),
        _fetchOptionalStyleRules(),
      ]);
      if (isStale()) return;
      globalPresetRes = pRes;
      booksRes = Array.isArray(bRes) ? bRes : [];
      provInfo = prRes;
      rolePrompts = rpRes;
      styleRules = srRes;
    } catch (_e) {
      showLoadFailed();
      return;
    }

    const selectedBook =
      rawCurrentBookId !== null
        ? booksRes.find((b) => b && b.id === rawCurrentBookId && b.deleted === 0) || null
        : null;

    let bookPresetRes = null;
    let settingProfile = null;
    if (selectedBook) {
      try {
        const [bpRes, spRes] = await Promise.all([
          callApi(`/api/presets?book_id=${selectedBook.id}`, { silentError: true }),
          _fetchOptionalSettingProfile(selectedBook.id),
        ]);
        if (isStale()) return;
        bookPresetRes = bpRes;
        settingProfile = spRes;
      } catch (_e) {
        showLoadFailed();
        return;
      }
    }

    const styleOverrideBooksCount = await _countBooksWithStyleOverride(booksRes);
    if (isStale()) return;

    _presetsSession = {
      initialized: true,
      bookId: rawCurrentBookId,
      selectedBook,
      booksRes,
      settingProfile,
      modelNames: provInfo.modelNames,
      defaultChatModel: provInfo.chatModel,
      defaultRoleModels: provInfo.defaultRoleModels,
      styleRules,
      // Bộ lọc, đoạn thử và chữ đang gõ ở hai trang con, để đổi trang rồi quay lại vẫn còn.
      rulesView: null,
      avoidForm: { avoid_text: "", prefer_text: "", note: "" },
      avoidEdit: null,
      avoidBusy: false,
      modelsMeta: provInfo.models,
      rolePrompts,
      styleOverrideBooksCount,
      globalSavedConfig: _clonePresetValue((globalPresetRes && globalPresetRes.config_json) || {}),
      globalEffective: _clonePresetValue((globalPresetRes && globalPresetRes.effective_preset) || {}),
      globalDraft: _clonePresetValue((globalPresetRes && globalPresetRes.config_json) || {}),
      bookSavedConfig: bookPresetRes ? _clonePresetValue(bookPresetRes.config_json || {}) : {},
      bookEffective: bookPresetRes ? _clonePresetValue(bookPresetRes.effective_preset || {}) : {},
      bookDraft: bookPresetRes ? _clonePresetValue(bookPresetRes.config_json || {}) : {},
      activeScope: selectedBook && !railModeIsGlobal ? "book" : "global",
      // Giờ lưu gần nhất của từng phạm vi; chưa lưu lần nào từ lúc mở thì để trống.
      savedAt: { book: "", global: "" },
      saveError: "",
      saveErrorTech: "",
      conflictData: null,
      openRoleKeys: new Set(),
      openNotes: false,
      roleTests: new Map(),
      testAllResults: [],
      testAllTime: "",
      testAllRunning: false,
      testAllRunGen: 0,
      fieldErrors: {},
      // Chữ gõ sai (chưa thành số) của từng ô, để dựng lại màn vẫn còn nguyên.
      rawText: {},
      saving: false,
      pendingFocusId: null,
      // Trang con đang hiện tự gán các hàm vẽ của nó vào đây; việc chạy dài gọi qua đây
      // nên đổi trang con hay dựng lại màn vẫn cập nhật đúng phần đang nhìn thấy.
      renderActive: () => {},
      renderTestAll: () => {},
      renderHead: () => {},
      focusFrame: () => {},
      showConflict: () => {},
      afterSave: () => {},
      roleTestRenderers: new Map(),
    };
  } else {
    updateTopbar({
      visible: true,
      title: "Thiết lập",
      backHash: null,
    });
  }

  const sess = _presetsSession;
  // Phiên còn sống khi người dùng còn ở Thiết lập, kể cả đã đổi trang con.
  const isSessionGone = () => sess !== _presetsSession;
  // Thanh bên vừa đổi giữa sách và chung: theo phạm vi ấy, trừ khi còn thay đổi chưa lưu.
  if (canReuseSession && !sess.saving && sess.selectedBook && (sess.activeScope === "global") !== railModeIsGlobal) {
    const draft = sess.activeScope === "book" ? sess.bookDraft : sess.globalDraft;
    const saved = sess.activeScope === "book" ? sess.bookSavedConfig : sess.globalSavedConfig;
    if (_arePresetValuesEqual(draft, saved)) sess.activeScope = railModeIsGlobal ? "global" : "book";
  }
  if (typeof _setRailMode === "function") {
    _setRailMode(sess.activeScope === "book" && sess.selectedBook ? "book" : "global");
  }

  const isBookOnlyTab = (key) => _PRESET_TABS.some((t) => t.key === key && t.bookOnly);
  if (isBookOnlyTab(activeTab) && !(sess.activeScope === "book" && sess.selectedBook)) {
    activeTab = "style";
    window.history.replaceState(null, "", "#/presets/style");
    _currentHash = "#/presets/style";
  }
  if (typeof _rememberRailMode === "function") _rememberRailMode();

  const getActiveSaved = () => (sess.activeScope === "book" ? sess.bookSavedConfig : sess.globalSavedConfig);
  const getActiveDraft = () => (sess.activeScope === "book" ? sess.bookDraft : sess.globalDraft);
  const getActiveEffective = () => (sess.activeScope === "book" ? sess.bookEffective : sess.globalEffective);
  const isDirty = () => !_arePresetValuesEqual(getActiveDraft(), getActiveSaved());
  const getDirtyCount = () => _countPresetChanges(getActiveSaved(), getActiveDraft());
  const getScopeTitle = () =>
    sess.activeScope === "book" && sess.selectedBook ? "Thiết lập của sách" : "Thiết lập chung";

  const isOverridden = (key, role = null) => {
    const d = getActiveDraft();
    if (role !== null) {
      return Boolean(d[key] && typeof d[key] === "object" && Object.prototype.hasOwnProperty.call(d[key], role));
    }
    return Object.prototype.hasOwnProperty.call(d, key);
  };

  // Giá trị nền khi ô không đặt riêng: ở sách là Thiết lập chung, ở Thiết lập chung là mặc định của app.
  const getInherited = (key, role = null) => {
    const base = sess.activeScope === "book" ? sess.globalEffective : _PRESET_APP_DEFAULTS;
    if (role === null) return base[key];
    return base[key] && typeof base[key] === "object" ? base[key][role] : undefined;
  };

  const getDisplayVal = (key, role = null) => {
    const d = getActiveDraft();
    if (!isOverridden(key, role)) return getInherited(key, role);
    return role === null ? d[key] : d[key][role];
  };

  // Để trống một ô của vai nghĩa là "Theo model". Nền đang có giá trị thì phải ghi null mới bỏ được nó.
  const clearRoleValue = (tableKey, role) => {
    const inherited = getInherited(tableKey, role);
    if (inherited !== undefined && inherited !== null && inherited !== "") {
      _setPresetRoleTableEntry(getActiveDraft(), tableKey, role, null);
    } else {
      _deletePresetRoleTableEntry(getActiveDraft(), tableKey, role);
    }
  };

  // Chữ hiện trong ô số: đang gõ sai thì giữ nguyên chữ đã gõ.
  const numberText = (errKey, val, format) => {
    if (typeof val === "number" && Number.isNaN(val)) return sess.rawText[errKey] || "";
    return val !== undefined && val !== null ? format(val) : "";
  };

  // Model khi cả sách lẫn Thiết lập chung đều không chọn: file cấu hình đặt cho vai, rồi model mặc định.
  const getConfigModel = (roleKey) => sess.defaultRoleModels[roleKey] || sess.defaultChatModel || "";

  const resolveEffectiveModelForRole = (roleKey, forDraft = null) => {
    const d = forDraft !== null ? forDraft : getActiveDraft();
    const own = d.role_models && d.role_models[roleKey];
    if (typeof own === "string" && own.trim()) return own.trim();
    const inherited = getInherited("role_models", roleKey);
    if (typeof inherited === "string" && inherited.trim()) return inherited.trim();
    return getConfigModel(roleKey);
  };

  const findFirstGoneModelRole = () => {
    if (!sess.modelNames || sess.modelNames.length === 0) return null;
    const known = new Set(sess.modelNames);
    for (const rKey of _getAllActiveRoleKeys()) {
      const chosen = resolveEffectiveModelForRole(rKey);
      if (chosen && !known.has(chosen)) {
        return { roleKey: rKey, roleLabel: _PRESET_ROLE_LABELS[rKey] || rKey, model: chosen };
      }
    }
    return null;
  };

  // Nhãn "Theo Thiết lập chung" / "Riêng cho sách này". isOwn là hàm, để nhãn đổi ngay khi ô vừa được sửa.
  let scopeTagSyncs = [];
  const buildScopeTag = (isOwn, onReset) => {
    if (sess.activeScope === "global") return document.createTextNode("");
    const sp = document.createElement("span");
    let shown = null;
    const sync = () => {
      const own = isOwn();
      if (own === shown) return;
      shown = own;
      sp.className = `scope${own ? " own" : ""}`;
      sp.replaceChildren();
      if (!own) {
        sp.textContent = _tlMsg("set_follow").title;
        return;
      }
      sp.appendChild(document.createTextNode(`${_tlMsg("set_own").title} · `));
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "link";
      btn.textContent = _tlMsg("set_follow").title;
      btn.addEventListener("click", () => {
        if (typeof onReset === "function") onReset();
        showToast(_tlMsg("set_back_to_global").title);
      });
      sp.appendChild(btn);
    };
    sync();
    scopeTagSyncs.push(sync);
    return sp;
  };
  // Trang con nằm ở presets_checks.js (Sẵn sàng, Bộ luật máy, Danh sách tránh); hai trang kia vẽ ở dưới.
  let page = null;
  // Phần đổi theo bản nháp ở Vai AI: dòng của từng vai, nút Thử mọi model, dòng Ghi chú.
  let roleHeadSyncs = [];
  let roleOpenSyncs = [];

  const screen = document.createElement("div");
  screen.className = "ca-screen";
  const headSlot = document.createElement("div");
  const subnavSlot = document.createElement("div");
  const nextSlot = document.createElement("div");
  const pad = document.createElement("div");
  const conflictSlot = document.createElement("div");
  const statusSlot = document.createElement("div");
  conflictSlot.className = "tl-notice";
  statusSlot.className = "tl-notice";
  const bodySlot = document.createElement("div");
  const savebarSlot = document.createElement("div");
  savebarSlot.className = "savebar-slot";
  conflictSlot.tabIndex = -1;

  // Thanh lưu dựng một lần rồi chỉ đổi chữ, để câu báo lỗi không bị đọc lại sau mỗi phím gõ.
  const savebar = document.createElement("div");
  savebar.className = "savebar";
  savebar.setAttribute("role", "region");
  savebar.setAttribute("aria-label", "Thay đổi chưa lưu");
  const savebarError = document.createElement("div");
  savebarError.className = "savebar-err";
  const savebarText = document.createElement("span");
  savebarText.className = "savebar-t";
  const discardBtn = document.createElement("button");
  discardBtn.type = "button";
  discardBtn.className = "btn";
  discardBtn.textContent = "Bỏ thay đổi";
  discardBtn.addEventListener("click", () => {
    if (sess.saving) return;
    if (sess.activeScope === "book") {
      sess.bookDraft = _clonePresetValue(sess.bookSavedConfig);
    } else {
      sess.globalDraft = _clonePresetValue(sess.globalSavedConfig);
    }
    sess.fieldErrors = {};
    sess.saveError = "";
    sess.saveErrorTech = "";
    sess.conflictData = null;
    showToast(_tlMsg("set_discarded").title);
    renderAll();
    focusFrame("tab");
  });
  const saveBtn = document.createElement("button");
  saveBtn.type = "button";
  saveBtn.className = "btn btn-primary";
  saveBtn.dataset.frame = "save";
  saveBtn.textContent = "Lưu";
  saveBtn.addEventListener("click", () => doSavePreset());
  savebar.replaceChildren(
    savebarError,
    _tlIcon("i-pen", "ic ic-sm"),
    savebarText,
    discardBtn,
    saveBtn
  );

  pad.appendChild(conflictSlot);
  pad.appendChild(statusSlot);
  pad.appendChild(bodySlot);
  screen.appendChild(headSlot);
  screen.appendChild(nextSlot);
  screen.appendChild(subnavSlot);
  screen.appendChild(pad);
  screen.appendChild(savebarSlot);
  container.replaceChildren(screen);

  // Nút đang giữ con trỏ vừa bị vẽ lại, bị khóa hay biến mất thì đưa con trỏ về nút `key` của khung.
  const focusFrame = (key) => {
    const now = document.activeElement;
    if (now && now !== document.body && document.contains(now) && !now.disabled) return;
    const target = screen.querySelector(`[data-frame="${key}"]`);
    if (target) target.focus({ preventScroll: true });
  };

  const renderHeadAndBars = () => {
    const focused = document.activeElement;
    const focusedKey = focused && screen.contains(focused) ? focused.dataset.frame : "";
    for (const sync of scopeTagSyncs) sync();
    for (const sync of roleHeadSyncs) sync();
    const isGlobal = sess.activeScope === "global";
    const dirty = isDirty();
    const dirtyN = getDirtyCount();
    screen.classList.toggle("is-editing", dirty);
    pad.className = `pad${activeTab === "rules" || activeTab === "ready" ? "" : " narrow"}${dirty ? " is-savebar-pad" : ""}`;

    const switchScope = async (nextScope) => {
      if (sess.saving) return;
      if (isDirty()) {
        const ok = await _uiConfirmLeave({
          title: "Có thay đổi chưa lưu",
          body: "Các ô vừa chỉnh ở phạm vi hiện tại sẽ quay về bản đã lưu gần nhất.",
        });
        if (!ok || isStale()) return;
        if (sess.activeScope === "book") {
          sess.bookDraft = _clonePresetValue(sess.bookSavedConfig);
        } else {
          sess.globalDraft = _clonePresetValue(sess.globalSavedConfig);
        }
      }
      sess.activeScope = nextScope;
      sess.conflictData = null;
      sess.saveError = "";
      sess.saveErrorTech = "";
      sess.fieldErrors = {};
      if (typeof _setRailMode === "function") {
        _setRailMode(nextScope);
      }
      if (nextScope === "global" && isBookOnlyTab(activeTab)) {
        navigateTo("#/presets/style");
        return;
      }
      if (typeof _rememberRailMode === "function") _rememberRailMode();
      renderAll();
    };

    // Đầu màn
    const crumbs = isGlobal
      ? ["Thiết lập chung"]
      : [{ label: sess.selectedBook ? sess.selectedBook.title : "Sách", href: sess.selectedBook ? `#/books/${sess.selectedBook.id}` : "#/shelf" }, "Thiết lập"];

    headSlot.replaceChildren(
      _uiRenderPageHead({
        crumbs,
        title: getScopeTitle(),
        stageTag: isGlobal ? "" : sess.selectedBook.title,
        infoKey: "tl_page",
      })
    );

    // Hàng thẻ: các trang con, giờ lưu và nút sang phạm vi kia
    const bar = document.createElement("div");
    bar.className = "subnav pl-bar";
    const tabs = document.createElement("div");
    tabs.className = "tabs";
    tabs.setAttribute("role", "tablist");
    tabs.setAttribute("aria-label", "Các trang của Thiết lập");
    for (const { key: k, label, bookOnly } of _PRESET_TABS) {
      if (bookOnly && isGlobal) continue;
      const tBtn = document.createElement("button");
      tBtn.type = "button";
      tBtn.className = "tab";
      if (activeTab === k) tBtn.dataset.frame = "tab";
      tBtn.setAttribute("role", "tab");
      tBtn.setAttribute("aria-selected", activeTab === k ? "true" : "false");
      tBtn.textContent = label;
      tBtn.addEventListener("click", () => {
        if (activeTab === k) return;
        navigateTo(`#/presets/${k}`);
      });
      tabs.appendChild(tBtn);
    }
    const barActs = document.createElement("div");
    barActs.className = "pl-bar-acts tl-bar-acts";
    const savedAt = sess.savedAt[sess.activeScope];
    if (savedAt) {
      const savedEl = document.createElement("span");
      savedEl.className = "small";
      savedEl.textContent = _tlMsg("set_saved_at", { time: savedAt }).title;
      barActs.appendChild(savedEl);
    }
    const scopeBtn = document.createElement("button");
    scopeBtn.type = "button";
    scopeBtn.className = "btn btn-sm";
    scopeBtn.dataset.frame = "scope";
    scopeBtn.textContent = isGlobal ? "Thiết lập của sách" : "Thiết lập chung";
    if (sess.selectedBook) {
      scopeBtn.addEventListener("click", () => switchScope(isGlobal ? "book" : "global"));
    } else {
      const noBookWhy = document.createElement("span");
      noBookWhy.className = "locked-why";
      _uiBindLockedButton(scopeBtn, noBookWhy, _tlMsg("set_scope_no_book").title);
      barActs.appendChild(noBookWhy);
    }
    barActs.appendChild(scopeBtn);
    bar.replaceChildren(tabs, barActs);
    subnavSlot.replaceChildren(bar);
    if (isGlobal) {
      const note = document.createElement("p");
      note.className = "note-s tl-shared";
      note.textContent = _tlMsg("set_shared_note").title;
      subnavSlot.appendChild(note);
    }

    // Dòng Việc tiếp theo
    nextSlot.replaceChildren();
    const scopeLabel = getScopeTitle();
    if (page) {
      const bar = page.buildNextBar();
      if (bar) nextSlot.appendChild(bar);
    } else if (activeTab === "style") {
      nextSlot.appendChild(
        _uiRenderNextBar({
          screenKey: "style",
          state: {
            conflict: Boolean(sess.conflictData),
            dirty,
            global: isGlobal,
            nothing: true,
          },
          params: {
            scope: scopeLabel,
            k: dirtyN,
            b: sess.styleOverrideBooksCount,
          },
        })
      );
    } else {
      const goneInfo = findFirstGoneModelRole();
      const failedAll = sess.testAllResults.find((r) => r.status === "error");
      const ownRolesList = [];
      if (!isGlobal) {
        const bRm = getActiveDraft().role_models || {};
        for (const rKey of _getAllActiveRoleKeys()) {
          if (typeof bRm[rKey] === "string" && bRm[rKey].trim()) {
            ownRolesList.push(_PRESET_ROLE_LABELS[rKey] || rKey);
          }
        }
      }
      nextSlot.appendChild(
        _uiRenderNextBar({
          screenKey: "roles",
          state: {
            conflict: Boolean(sess.conflictData),
            dirty,
            model_gone: Boolean(goneInfo),
            test_failed: Boolean(failedAll),
            global: isGlobal,
            own_roles: !isGlobal && ownRolesList.length > 0,
            nothing: true,
          },
          params: {
            scope: scopeLabel,
            k: dirty ? dirtyN : ownRolesList.length,
            role: goneInfo ? goneInfo.roleLabel : "",
            roles: ownRolesList.join(", "),
            model: goneInfo ? goneInfo.model : (failedAll ? failedAll.model : ""),
          },
          onAction: (chosen) => {
            if (chosen.id === "model_gone" && goneInfo) {
              sess.openRoleKeys = new Set([goneInfo.roleKey]);
              renderRolesBody();
              const targetEl = bodySlot.querySelector(`#rl-${goneInfo.roleKey}`);
              if (targetEl && typeof targetEl.scrollIntoView === "function") {
                targetEl.scrollIntoView({ behavior: "smooth", block: "center" });
              }
              focusField(`m-${goneInfo.roleKey}`);
            } else if (chosen.id === "test_failed") {
              navigateTo("#/settings");
            } else if (chosen.id === "global" || chosen.id === "own_roles" || chosen.id === "nothing") {
              runTestAllRoleModels();
            }
          },
        })
      );
    }

    const nextBtn = nextSlot.querySelector("button");
    if (nextBtn) nextBtn.dataset.frame = "next";

    // Không còn gì chưa lưu thì câu báo lỗi của lần lưu trước cũng hết việc.
    if (!dirty && !sess.saving && !sess.conflictData) {
      sess.saveError = "";
      sess.saveErrorTech = "";
    }
    if (!sess.saveError) savebarError.replaceChildren();

    // Thanh lưu dính đáy. Đang phải chọn giữ bên nào thì lưu bằng nút của bảng chọn.
    if ((dirty || sess.saving) && !sess.conflictData) {
      const count = document.createElement("b");
      count.textContent = sess.saving ? "Đang lưu…" : _tlMsg("set_dirty", { k: dirtyN }).title;
      savebarText.replaceChildren(count);
      if (!sess.saving) savebarText.appendChild(document.createTextNode(` ${_tlMsg("set_dirty").body}`));
      discardBtn.disabled = sess.saving;
      saveBtn.disabled = sess.saving;
      if (!savebar.parentNode) savebarSlot.appendChild(savebar);
    } else {
      savebarSlot.replaceChildren();
    }
    if (focusedKey) focusFrame(focusedKey);
  };

  const renderConflictAndStatus = () => {
    conflictSlot.replaceChildren();
    statusSlot.replaceChildren();

    if (sess.conflictData) {
      const { serverConfig, timeText } = sess.conflictData;
      const scopeTitle = getScopeTitle();
      const cMsg = _tlMsg("set_conflict", {
        scope: scopeTitle,
        time: timeText || (typeof formatTimeVi === "function" ? formatTimeVi(new Date()) : ""),
      });
      // Bảng dựng theo bản đang sửa lúc này; ô sửa thêm sau đó vẫn được giữ là chưa lưu.
      const draftInTable = _clonePresetValue(getActiveDraft());
      const entries = _buildPresetConflictEntries(getActiveSaved(), draftInTable, serverConfig);
      // Bên đã chọn cho từng ô, để vẽ lại bảng (đổi thẻ, lưu lỗi) vẫn còn.
      const { choices } = sess.conflictData;
      for (const item of entries) {
        const picked = choices.get(`${item.key}:${item.role}`);
        if (picked && item.myChanged && item.theirChanged) item.choice = picked;
      }
      const table = document.createElement("table");
      table.className = "conf";
      const thead = document.createElement("thead");
      const hr = document.createElement("tr");
      for (const colText of ["Ô", "Bạn vừa sửa", "Bản vừa lưu ở thẻ khác", "Chọn"]) {
        const th = document.createElement("th");
        th.textContent = colText;
        hr.appendChild(th);
      }
      thead.appendChild(hr);
      table.appendChild(thead);

      const tbody = document.createElement("tbody");
      const mineOnlyLabel = _tlMsg("set_conflict_mine_only").title;
      const theirsOnlyLabel = _tlMsg("set_conflict_theirs_only").title;

      for (const item of entries) {
        const tr = document.createElement("tr");
        const tdName = document.createElement("td");
        tdName.textContent = item.label;
        const tdMine = document.createElement("td");
        tdMine.textContent = item.myChanged
          ? _formatPresetConflictValue(item.key, item.myVal, item.myHas)
          : "Không đổi";
        const tdTheirs = document.createElement("td");
        tdTheirs.textContent = item.theirChanged
          ? _formatPresetConflictValue(item.key, item.theirVal, item.theirHas)
          : "Không đổi";
        const tdPick = document.createElement("td");

        if (item.myChanged && item.theirChanged && typeof _uiRenderSegmented === "function") {
          tdPick.appendChild(
            _uiRenderSegmented({
              label: `Giữ bên nào cho ${item.label}`,
              options: [
                { value: "mine", label: "Của tôi" },
                { value: "theirs", label: "Bản kia" },
              ],
              value: item.choice,
              onChange: (val) => {
                item.choice = val;
                choices.set(`${item.key}:${item.role}`, val);
              },
            })
          );
        } else {
          const sp = document.createElement("span");
          sp.className = "small";
          sp.textContent = item.choice === "mine" ? mineOnlyLabel : theirsOnlyLabel;
          tdPick.appendChild(sp);
        }

        tr.appendChild(tdName);
        tr.appendChild(tdMine);
        tr.appendChild(tdTheirs);
        tr.appendChild(tdPick);
        tbody.appendChild(tr);
      }
      table.appendChild(tbody);

      const endpoint =
        sess.activeScope === "book" && sess.selectedBook
          ? `/api/presets?book_id=${sess.selectedBook.id}`
          : "/api/presets";

      conflictSlot.appendChild(
        _uiRenderSafetyBanner({
          kind: "err",
          title: cMsg.title,
          body: cMsg.body,
          extraNode: table,
          actions: [
            {
              label: "Lưu theo lựa chọn",
              primary: true,
              onClick: async (btn) => {
                if (sess.saving) return;
                sess.saving = true;
                sess.saveError = "";
                btn.disabled = true;
                const merged = _applyPresetConflictChoices(serverConfig, entries);
                try {
                  const savedRes = await callApi(endpoint, {
                    method: "PUT",
                    body: { config_json: merged, base_config_json: serverConfig },
                    silentError: true,
                  });
                  sess.saving = false;
                  if (isSessionGone()) return;
                  applySavedResult(savedRes, draftInTable);
                  showToast(_tlMsg("set_conflict_saved").title);
                  sess.focusFrame("tab");
                } catch (err) {
                  sess.saving = false;
                  if (isSessionGone()) return;
                  const cCode = (err && err.data && err.data.code) || (err && err.code) || "";
                  if (cCode === "set_conflict") {
                    sess.conflictData = {
                      serverConfig: (err.data && err.data.config_json) || serverConfig,
                      timeText: (err.data && err.data.params && err.data.params.time) || "",
                      choices: new Map(),
                    };
                  } else {
                    sess.saveError = typeof _uiGetUserErrorText === "function" ? _uiGetUserErrorText(err, "set_save_failed", { scope: scopeTitle }) : "Chưa lưu được.";
                    sess.saveErrorTech = _cdBuildTechDetail(err, null);
                  }
                  sess.renderActive();
                  sess.focusFrame("conflict-save");
                }
              },
            },
            {
              label: "Bỏ của tôi, dùng bản kia",
              onClick: async () => {
                if (sess.saving) return;
                sess.saving = true;
                let latest;
                try {
                  latest = await callApi(endpoint, { silentError: true });
                } catch (_e) {
                  latest = { config_json: serverConfig };
                }
                sess.saving = false;
                if (isSessionGone()) return;
                applySavedResult(latest, draftInTable);
                sess.focusFrame("tab");
                showToast(_tlMsg("set_conflict_took_theirs").title);
              },
            },
          ],
        })
      );
    }

    // Lỗi hiện ngay cạnh nút vừa bấm: trong thanh Lưu, hoặc dưới bảng chọn.
    savebarError.replaceChildren();
    if (sess.saveError) {
      (sess.conflictData ? statusSlot : savebarError).appendChild(
        _uiRenderMessage({ kind: "err", title: sess.saveError, technicalDetail: sess.saveErrorTech })
      );
    }
    const conflictBtn = conflictSlot.querySelector(".msg-actions button");
    if (conflictBtn) conflictBtn.dataset.frame = "conflict-save";
  };

  // sentDraft: bản đã gửi đi. Phần sửa thêm sau lúc gửi được giữ lại và vẫn tính là chưa lưu.
  const applySavedResult = (savedRes, sentDraft) => {
    const cfg = _clonePresetValue((savedRes && savedRes.config_json) || {});
    const eff = _clonePresetValue((savedRes && savedRes.effective_preset) || {});
    const nextDraft = _rebasePresetDraft(cfg, sentDraft, getActiveDraft());
    if (sess.activeScope === "book" && sess.selectedBook) {
      sess.bookSavedConfig = cfg;
      sess.bookDraft = nextDraft;
      if (savedRes && savedRes.effective_preset) sess.bookEffective = eff;
    } else {
      sess.globalSavedConfig = cfg;
      sess.globalDraft = nextDraft;
      if (savedRes && savedRes.effective_preset) sess.globalEffective = eff;
    }
    sess.savedAt[sess.activeScope] = typeof formatTimeVi === "function" ? formatTimeVi(new Date()) : "";
    sess.conflictData = null;
    sess.saveError = "";
    sess.saveErrorTech = "";
    sess.fieldErrors = {};
    sess.renderActive();
    sess.afterSave();
  };

  const validateDraftBeforeSave = () => {
    const d = getActiveDraft();
    const errs = {};
    let firstRole = null;
    let firstFieldId = null;

    const recordErr = (errKey, msg, roleKey = null, fieldId = null) => {
      errs[errKey] = msg;
      if (!firstFieldId && fieldId) {
        firstRole = roleKey;
        firstFieldId = fieldId;
      }
    };

    if (Object.prototype.hasOwnProperty.call(d, "chapter_length_words")) {
      const v = d.chapter_length_words;
      if (typeof v !== "number" || !Number.isInteger(v) || v < 500 || v > 20000) {
        recordErr("chapter_length_words", _tlMsg("set_len_range").title, null, "tl-len");
      }
    }
    if (Object.prototype.hasOwnProperty.call(d, "style_note")) {
      const s = String(d.style_note || "");
      if (Array.from(s).length > 1000) {
        recordErr("style_note", _tlMsg("set_style_long", { k: Array.from(s).length }).title, null, "tl-style");
      }
    }
    if (Object.prototype.hasOwnProperty.call(d, "custom_notes")) {
      const s = String(d.custom_notes || "");
      if (Array.from(s).length > 4000) {
        recordErr("custom_notes", _tlMsg("set_notes_long").title, "__notes__", "tl-notes");
      }
    }

    const temps = d.role_temperatures || {};
    for (const rKey of Object.keys(temps)) {
      const raw = temps[rKey];
      if (raw === null) continue;
      if (typeof raw !== "number" || !Number.isFinite(raw) || raw < 0 || raw > 2) {
        recordErr(`temp:${rKey}`, _tlMsg("set_temp_range", { role: _PRESET_ROLE_LABELS[rKey] || rKey }).title, rKey, `t-${rKey}`);
      }
    }

    const outs = d.role_max_output_tokens || {};
    for (const rKey of Object.keys(outs)) {
      const raw = outs[rKey];
      if (raw === null) continue;
      if (typeof raw !== "number" || !Number.isInteger(raw) || raw <= 0) {
        recordErr(`out:${rKey}`, _tlMsg("set_out_invalid", { role: _PRESET_ROLE_LABELS[rKey] || rKey }).title, rKey, `o-${rKey}`);
        continue;
      }
      const chosenModel = resolveEffectiveModelForRole(rKey, d);
      if (chosenModel && Array.isArray(sess.modelsMeta)) {
        const meta = sess.modelsMeta.find((m) => m && m.name === chosenModel);
        if (meta && typeof meta.max_output_tokens === "number" && meta.max_output_tokens > 0 && raw > meta.max_output_tokens) {
          recordErr(
            `out:${rKey}`,
            _tlMsg("set_out_over_model", {
              role: _PRESET_ROLE_LABELS[rKey] || rKey,
              k: _tlFormatIntVi(raw),
              model: chosenModel,
              cap: _tlFormatIntVi(meta.max_output_tokens),
            }).title,
            rKey,
            `o-${rKey}`
          );
        }
      }
    }

    const budgets = d.context_budget_chars || {};
    for (const rKey of Object.keys(budgets)) {
      const raw = budgets[rKey];
      if (raw === null) continue;
      if (typeof raw !== "number" || !Number.isInteger(raw) || raw < 1000 || raw > 500000) {
        recordErr(`budget:${rKey}`, _tlMsg("set_budget_range", { role: _PRESET_ROLE_LABELS[rKey] || rKey }).title, rKey, `b-${rKey}`);
      }
    }

    const extras = d.extra_role_prompts || {};
    for (const rKey of Object.keys(extras)) {
      const s = String(extras[rKey] || "");
      if (Array.from(s).length > 4000) {
        recordErr(`extra:${rKey}`, _tlMsg("set_extra_long", { role: _PRESET_ROLE_LABELS[rKey] || rKey }).title, rKey, `x-${rKey}`);
      }
    }

    return { ok: Object.keys(errs).length === 0, errs, firstRole, firstFieldId };
  };

  const doSavePreset = async () => {
    if (sess.saving) return;
    sess.saveError = "";
    sess.saveErrorTech = "";
    const check = validateDraftBeforeSave();
    if (!check.ok) {
      sess.fieldErrors = check.errs;
      sess.saveError = Object.values(check.errs)[0] || _tlMsg("set_save_failed", { scope: getScopeTitle() }).title;
      if (check.firstRole === "__notes__") {
        sess.openNotes = true;
      } else if (check.firstRole) {
        sess.openRoleKeys = new Set([check.firstRole]);
      }
      const errTab = check.firstRole ? "roles" : "style";
      if (errTab !== activeTab) {
        // Trang con kia tự đưa con trỏ vào ô này khi dựng xong.
        sess.pendingFocusId = check.firstFieldId;
        navigateTo(`#/presets/${errTab}`);
        return;
      }
      renderAll();
      if (check.firstFieldId) {
        const el = bodySlot.querySelector(`#${check.firstFieldId}`);
        if (el && typeof el.focus === "function") el.focus();
      }
      return;
    }

    const sentDraft = _clonePresetValue(getActiveDraft());
    sess.saving = true;
    renderHeadAndBars();
    const endpoint =
      sess.activeScope === "book" && sess.selectedBook
        ? `/api/presets?book_id=${sess.selectedBook.id}`
        : "/api/presets";
    try {
      const savedRes = await callApi(endpoint, {
        method: "PUT",
        body: {
          config_json: sentDraft,
          base_config_json: getActiveSaved(),
        },
        silentError: true,
      });
      sess.saving = false;
      if (isSessionGone()) return;
      const savedText = _buildPresetSavedText(sess, getActiveSaved(), sentDraft, getInherited, getScopeTitle());
      applySavedResult(savedRes, sentDraft);
      showToast(savedText);
      sess.focusFrame("tab");
    } catch (err) {
      sess.saving = false;
      if (isSessionGone()) return;
      const errCode = (err && err.data && err.data.code) || (err && err.code) || "";
      if (err && err.status === 409 && errCode === "set_conflict") {
        let serverConfig = err.data && err.data.config_json;
        const timeStr = (err.data && err.data.params && err.data.params.time) || "";
        if (!serverConfig || typeof serverConfig !== "object") {
          try {
            const latest = await callApi(endpoint, { silentError: true });
            serverConfig = (latest && latest.config_json) || {};
          } catch (_fe) {
            serverConfig = {};
          }
          if (isSessionGone()) return;
        }
        // Lần lưu trước đã ghi được nhưng câu trả lời bị lỗi: máy chủ đang có đúng bản này rồi, không có gì để chọn
        if (_buildPresetConflictEntries(getActiveSaved(), sentDraft, serverConfig).length === 0) {
          const savedText = _buildPresetSavedText(sess, getActiveSaved(), sentDraft, getInherited, getScopeTitle());
          let latest = { config_json: serverConfig };
          try {
            latest = await callApi(endpoint, { silentError: true });
          } catch (_e) {
            // Đọc lại không được thì dùng bản máy chủ vừa gửi kèm
          }
          if (isSessionGone()) return;
          applySavedResult(latest, sentDraft);
          showToast(savedText);
          sess.focusFrame("tab");
          return;
        }
        sess.conflictData = { serverConfig, timeText: timeStr, choices: new Map() };
        sess.renderActive();
        sess.showConflict();
        return;
      }
      sess.saveError =
        typeof _uiGetUserErrorText === "function"
          ? _uiGetUserErrorText(err, "set_save_failed", { scope: getScopeTitle() })
          : _tlMsg("set_save_failed", { scope: getScopeTitle() }).title;
      sess.saveErrorTech = _cdBuildTechDetail(err, null);
      sess.renderActive();
      sess.focusFrame("save");
    }
  };

  // Bấm tên ô hay trả ô về Thiết lập chung thì con trỏ vào ô ấy; ô chọn liền khối thì vào nút đang chọn.
  const focusField = (id) => {
    const el = document.getElementById(id);
    if (!el) return;
    const buttons = el.classList.contains("seg") ? Array.from(el.querySelectorAll("button")) : [];
    const target = buttons.find((b) => b.getAttribute("aria-pressed") === "true") || buttons[0] || el;
    target.focus({ preventScroll: true });
  };

  // Tên ô kèm nút "i". Nút "i" nằm ngoài <label> nên bấm tên ô không mở lời giải thích.
  const buildFieldName = (label, infoKey, fieldId) => {
    const wrap = _tlEl("div", "f-label");
    const name = _tlEl("label", "", label);
    name.setAttribute("for", fieldId);
    wrap.replaceChildren(name, _tlInfoBtn(infoKey, label));
    return wrap;
  };

  const addFieldError = (wrap, input, errKey) => {
    if (!sess.fieldErrors[errKey]) return;
    const el = _tlEl("div", "f-error", sess.fieldErrors[errKey]);
    el.id = `${input.id}-err`;
    input.setAttribute("aria-invalid", "true");
    input.setAttribute("aria-describedby", el.id);
    wrap.appendChild(el);
  };
  const clearFieldError = (input, errKey) => {
    delete sess.fieldErrors[errKey];
    const el = document.getElementById(`${input.id}-err`);
    if (!el) return;
    el.textContent = "";
    input.removeAttribute("aria-invalid");
    input.removeAttribute("aria-describedby");
  };

  const buildNumberInput = ({ id, errKey, value, format, parse, decimal = false, onValue }) => {
    const input = _tlEl("input", "input");
    input.id = id;
    input.type = "text";
    input.setAttribute("inputmode", decimal ? "decimal" : "numeric");
    input.value = numberText(errKey, value, format);
    input.addEventListener("input", () => {
      sess.rawText[errKey] = input.value;
      const parsed = parse(input.value);
      // Gõ chưa thành số thì ghi NaN: vẫn tính là chưa lưu, và bấm Lưu sẽ báo lỗi ở ô này.
      onValue(parsed.empty ? null : parsed.ok ? parsed.value : NaN);
      clearFieldError(input, errKey);
      renderHeadAndBars();
    });
    return input;
  };

  // Ô chữ đang ẩn thì chưa đo được, nên gọi lại khi vẽ xong và khi mở dòng.
  const growTextAreas = (root) => root.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea);

  const buildTextArea = ({ id, errKey, value, cap, placeholder = "", onValue }) => {
    const area = _tlEl("textarea", "textarea autogrow");
    area.id = id;
    area.dataset.cap = String(cap);
    if (placeholder) area.placeholder = placeholder;
    area.value = String(value ?? "");
    const help = _tlEl("div", "f-help");
    const counter = _tlEl("span", "counter");
    counter.dataset.for = id;
    help.appendChild(counter);
    _uiUpdateCounter(counter, area, cap);
    area.addEventListener("input", () => {
      onValue(area.value);
      clearFieldError(area, errKey);
      _uiAutoGrowTextarea(area);
      _uiUpdateCounter(counter, area, cap);
      renderHeadAndBars();
    });
    return [area, help];
  };

  const buildSection = (title, infoKey, rows) => {
    const sec = _tlEl("section", "set-sec");
    const head = _tlEl("div", "set-sec-h");
    head.appendChild(_tlEl("h2", "", title));
    if (infoKey) head.appendChild(_tlInfoBtn(infoKey, title));
    sec.replaceChildren(head, ...rows);
    return sec;
  };

  const buildRow = (nameNode, tagNode, ...controls) => {
    const row = _tlEl("div", "set-row");
    const left = _tlEl("div", "set-name");
    left.replaceChildren(nameNode, tagNode);
    const right = _tlEl("div", "set-val");
    right.replaceChildren(...controls);
    row.replaceChildren(left, right);
    return row;
  };

  // ==================== TRANG 5.5: CÁCH VIẾT ====================
  const renderStyleBody = () => {
    scopeTagSyncs = [];
    roleHeadSyncs = [];

    const buildKeyTag = (key, fieldId) =>
      buildScopeTag(() => isOverridden(key), () => {
        delete getActiveDraft()[key];
        delete sess.fieldErrors[key];
        renderAll();
        focusField(fieldId);
      });

    const buildSegRow = (key, id, label, infoKey, options, value) => {
      const seg = _uiRenderSegmented({
        label,
        options,
        value,
        onChange: (next) => {
          getActiveDraft()[key] = next;
          renderHeadAndBars();
        },
      }).querySelector(".seg");
      seg.id = id;
      for (const btn of seg.querySelectorAll("button")) btn.id = `${id}-${btn.dataset.value}`;
      const name = _tlEl("div", "f-label");
      const text = _tlEl("span", "set-pick", label);
      text.addEventListener("click", () => focusField(id));
      name.replaceChildren(text, _tlInfoBtn(infoKey, label));
      return buildRow(name, buildKeyTag(key, id), seg);
    };

    const buildSwitchRow = (key, id, label, infoKey) => {
      const sw = _uiRenderSwitch({
        checked: Boolean(getDisplayVal(key)),
        onChange: (next) => {
          getActiveDraft()[key] = Boolean(next);
          renderHeadAndBars();
        },
      });
      sw.id = id;
      sw.setAttribute("aria-label", label);
      return buildRow(buildFieldName(label, infoKey, id), buildKeyTag(key, id), sw);
    };

    const lenInput = buildNumberInput({
      id: "tl-len",
      errKey: "chapter_length_words",
      value: getDisplayVal("chapter_length_words"),
      format: String,
      parse: _tlParseIntStrict,
      onValue: (val) => {
        if (val === null) delete getActiveDraft().chapter_length_words;
        else getActiveDraft().chapter_length_words = val;
      },
    });
    const lenLine = _tlEl("div", "set-num");
    lenLine.replaceChildren(lenInput, _tlEl("span", "", "từ"));
    const lenRow = buildRow(
      buildFieldName("Độ dài chương", "tl_len", "tl-len"),
      buildKeyTag("chapter_length_words", "tl-len"),
      lenLine
    );
    addFieldError(lenRow.querySelector(".set-val"), lenInput, "chapter_length_words");

    const chapterRows = [
      lenRow,
      buildSegRow(
        "plot_density",
        "tl-density",
        "Mật độ cốt truyện",
        "tl_density",
        Object.entries(_PRESET_DENSITY_LABELS).map(([value, label]) => ({ value, label })),
        getDisplayVal("plot_density") || "balanced"
      ),
    ];

    // Ngôi kể chỉ đọc, chỉ có ở Thiết lập của sách
    if (sess.activeScope === "book") {
      const povName = _tlEl("div", "f-label");
      povName.replaceChildren(_tlEl("span", "", "Ngôi kể"), _tlInfoBtn("pf_pov", "Ngôi kể"));
      const povLink = _tlBtn("link", "Sửa ở Hồ sơ bối cảnh");
      povLink.addEventListener("click", () => navigateTo("#/world"));
      chapterRows.push(
        buildRow(
          povName,
          _tlEl("span", "scope", "Đặt ở Thế giới"),
          _tlEl("p", "set-read", _formatPresetPovText(sess.settingProfile)),
          povLink
        )
      );
    }

    const styleNodes = buildTextArea({
      id: "tl-style",
      errKey: "style_note",
      value: getDisplayVal("style_note"),
      cap: 1000,
      onValue: (val) => {
        getActiveDraft().style_note = val;
      },
    });
    const styleRow = buildRow(
      buildFieldName("Văn phong", "tl_style", "tl-style"),
      buildKeyTag("style_note", "tl-style"),
      ...styleNodes
    );
    addFieldError(styleRow.querySelector(".set-val"), styleNodes[0], "style_note");
    chapterRows.push(styleRow);

    // Đang lưu "segment" (cách sửa cũ, không còn nút) thì không nút nào được chọn và giữ nguyên khi lưu ô khác.
    const currentUnit = getDisplayVal("refine_unit") || "chapter";
    const stepRows = [
      buildSwitchRow("brief_enabled", "tl-brief", "Chuẩn bị cảnh trước khi viết", "tl_brief"),
      buildSwitchRow("auto_refine", "tl-refine", "Tự sửa văn sau khi viết", "tl_autorefine"),
      buildSwitchRow("update_state_enabled", "tl-update", "Cập nhật sổ truyện sau mỗi chương", "tl_update"),
      buildSegRow(
        "refine_unit",
        "tl-unit",
        "Cách sửa văn",
        "tl_refine_unit",
        [
          { value: "chapter", label: "Viết lại cả chương" },
          { value: "patch", label: "Vá từng chỗ (đang thử)" },
        ],
        currentUnit === "segment" ? "" : currentUnit
      ),
    ];

    bodySlot.replaceChildren(
      buildSection("Chương", null, chapterRows),
      buildSection("Các bước máy tự làm", "tl_steps", stepRows)
    );
    growTextAreas(bodySlot);
  };

  // ==================== TRANG 5.6: VAI AI ====================
  const runTestAllRoleModels = async () => {
    if (sess.testAllRunning) return;
    const roleModels = _getAllActiveRoleKeys()
      .map((rk) => resolveEffectiveModelForRole(rk))
      .filter(Boolean);
    if (roleModels.length === 0) return;
    const myRunGen = ++sess.testAllRunGen;
    sess.testAllRunning = true;
    sess.testAllTime = typeof formatTimeVi === "function" ? formatTimeVi(new Date()) : "";
    sess.testAllResults = [];
    sess.renderHead();
    sess.renderTestAll();

    await _runTestModelsSequential({
      models: roleModels,
      shouldStop: () => myRunGen !== sess.testAllRunGen,
      onProgress: (rows) => {
        if (myRunGen !== sess.testAllRunGen) return;
        sess.testAllResults = rows;
        sess.renderTestAll();
      },
    });
    if (myRunGen !== sess.testAllRunGen) return;
    sess.testAllRunning = false;
    sess.renderHead();
    sess.renderTestAll();
  };

  const openRolePromptDrawer = (roleKey, trigger) => {
    const label = _PRESET_ROLE_LABELS[roleKey] || roleKey;
    const promptInfo = sess.rolePrompts && sess.rolePrompts[roleKey];
    const body = document.createElement("div");

    if (promptInfo && promptInfo.text) {
      const ver = document.createElement("p");
      ver.className = "small";
      ver.textContent = _tlMsg("rl_prompt_version", { v: promptInfo.version || "" }).title;
      body.appendChild(ver);

      const pre = document.createElement("pre");
      pre.className = "cc-note-drawer-prose";
      pre.textContent = promptInfo.text;
      body.appendChild(pre);
    } else {
      const none = document.createElement("p");
      none.className = "small muted";
      none.textContent = _tlMsg("rl_prompt_none").title;
      body.appendChild(none);
    }

    const noteMsg = _tlMsg("rl_prompt_note");
    body.appendChild(
      _uiRenderMessage({
        kind: "info",
        title: noteMsg.title,
        body: noteMsg.body,
      })
    );

    _uiOpenDrawer({
      subtitle: _tlMsg("rl_prompt_label").title,
      title: label,
      bodyNode: body,
      trigger,
    });
  };

  const addOption = (select, value, label) => {
    const opt = _tlEl("option", "", label);
    opt.value = value;
    select.appendChild(opt);
  };

  // Mục đầu là giá trị nền; model đã chọn mà không còn trong Cài đặt vẫn đứng trong danh sách.
  const addModelOptions = (select, defaultLabel, chosen, extraOptions = []) => {
    addOption(select, "", defaultLabel);
    for (const [value, label] of extraOptions) addOption(select, value, label);
    for (const name of sess.modelNames) addOption(select, name, name);
    if (chosen && !sess.modelNames.includes(chosen)) {
      addOption(select, chosen, _tlMsg("rl_model_gone", { model: chosen }).title);
    }
  };

  // Phần chỉnh thêm của một vai: các ô ít dùng, thử kết nối, lời dặn gốc.
  const buildRoleBody = (roleDef) => {
    const rKey = roleDef.key;
    const isGlobal = sess.activeScope === "global";
    const wrap = document.createElement("div");
    wrap.className = "role-panel-body";
    const grid = document.createElement("div");
    grid.className = "role-grid";

    const addField = (label, infoKey, input, errKey) => {
      const field = _tlEl("div", "field");
      field.replaceChildren(buildFieldName(label, infoKey, input.id), input);
      if (errKey) addFieldError(field, input, errKey);
      grid.appendChild(field);
    };

    // Model dự phòng (chỉ ở 6 vai của lượt viết)
    if (roleDef.fallback) {
      const d = getActiveDraft();
      const fbSel = _tlEl("select", "select");
      fbSel.id = `fb-${rKey}`;
      const draftFb = (d.role_fallback_models && d.role_fallback_models[rKey]) || "";
      const globalFb = (sess.globalEffective.role_fallback_models && sess.globalEffective.role_fallback_models[rKey]) || "";
      const ownsNoFallback = !isGlobal && isOverridden("role_fallback_models", rKey) && !draftFb;
      const noFallback = _tlMsg("rl_fb_none").title;
      addModelOptions(
        fbSel,
        isGlobal ? noFallback : _tlMsg("rl_follow", { model: globalFb || noFallback.toLowerCase() }).title,
        draftFb,
        !isGlobal && (globalFb || ownsNoFallback) ? [[_PRESET_FALLBACK_NONE, noFallback]] : []
      );
      fbSel.value = ownsNoFallback ? _PRESET_FALLBACK_NONE : draftFb;
      fbSel.addEventListener("change", () => {
        if (!fbSel.value) {
          _deletePresetRoleTableEntry(getActiveDraft(), "role_fallback_models", rKey);
        } else {
          _setPresetRoleTableEntry(
            getActiveDraft(),
            "role_fallback_models",
            rKey,
            fbSel.value === _PRESET_FALLBACK_NONE ? null : fbSel.value
          );
        }
        renderHeadAndBars();
      });
      addField("Model dự phòng", "rl_fallback", fbSel);
    }

    const addNumber = ({ id, name, tableKey, label, infoKey, format, parse, decimal, placeholder = "" }) => {
      const errKey = `${name}:${rKey}`;
      const input = buildNumberInput({
        id: `${id}-${rKey}`,
        errKey,
        value: getDisplayVal(tableKey, rKey),
        format,
        parse,
        decimal,
        onValue: (val) => {
          if (val !== null) _setPresetRoleTableEntry(getActiveDraft(), tableKey, rKey, val);
          // Ngân sách không có "Theo model": để trống là về giá trị nền.
          else if (tableKey === "context_budget_chars") _deletePresetRoleTableEntry(getActiveDraft(), tableKey, rKey);
          else clearRoleValue(tableKey, rKey);
        },
      });
      if (placeholder) input.placeholder = placeholder;
      addField(label, infoKey, input, errKey);
    };

    // Nhiệt độ (chấp nhận cả dấu phẩy và dấu chấm)
    addNumber({
      id: "t",
      name: "temp",
      tableKey: "role_temperatures",
      label: "Nhiệt độ",
      infoKey: "rl_temp",
      format: _tlFormatTempVi,
      parse: _tlParseTempStrict,
      decimal: true,
      placeholder: "Theo model",
    });

    const thSel = _tlEl("select", "select");
    thSel.id = `th-${rKey}`;
    for (const optDef of _PRESET_REASONING_EFFORT_OPTIONS) addOption(thSel, optDef.value, optDef.label);
    thSel.value = getDisplayVal("role_reasoning_efforts", rKey) || "";
    thSel.addEventListener("change", () => {
      if (!thSel.value) {
        clearRoleValue("role_reasoning_efforts", rKey);
      } else {
        _setPresetRoleTableEntry(getActiveDraft(), "role_reasoning_efforts", rKey, thSel.value);
      }
      renderHeadAndBars();
    });
    addField("Mức suy nghĩ", "rl_think", thSel);

    addNumber({
      id: "o",
      name: "out",
      tableKey: "role_max_output_tokens",
      label: "Số chữ ra tối đa",
      infoKey: "rl_out",
      format: String,
      parse: _tlParseIntStrict,
      placeholder: "Theo model",
    });

    // Ngân sách đầu vào (chỉ hiện nếu có trong effective_preset.context_budget_chars)
    if (Object.prototype.hasOwnProperty.call(getActiveEffective().context_budget_chars || {}, rKey)) {
      addNumber({
        id: "b",
        name: "budget",
        tableKey: "context_budget_chars",
        label: "Ngân sách đầu vào (ký tự)",
        infoKey: "rl_budget",
        format: _tlFormatIntVi,
        parse: _tlParseIntStrict,
      });
    }
    wrap.appendChild(grid);

    // Lời dặn thêm cho vai này
    const extraNodes = buildTextArea({
      id: `x-${rKey}`,
      errKey: `extra:${rKey}`,
      value: getDisplayVal("extra_role_prompts", rKey),
      cap: 4000,
      placeholder: "Nối sau lời dặn gốc của vai. Để trống nếu không cần.",
      onValue: (val) => {
        if (!val && !getInherited("extra_role_prompts", rKey)) {
          _deletePresetRoleTableEntry(getActiveDraft(), "extra_role_prompts", rKey);
        } else {
          _setPresetRoleTableEntry(getActiveDraft(), "extra_role_prompts", rKey, val);
        }
      },
    });
    const extraWrap = _tlEl("div", "field tl-role-extra");
    extraWrap.replaceChildren(buildFieldName("Lời dặn thêm cho vai này", "rl_extra", `x-${rKey}`), ...extraNodes);
    addFieldError(extraWrap, extraNodes[0], `extra:${rKey}`);
    wrap.appendChild(extraWrap);

    // Trạng thái thử kết nối vai này
    const testSlot = document.createElement("div");
    let testingLine = null;
    const renderRoleTest = () => {
      const info = sess.roleTests.get(rKey);
      if (info && info.status === "testing" && testingLine && testingLine.info === info) {
        testingLine.textEl.textContent = _tlMsg("rl_testing", { model: info.model, s: info.elapsedSec || 0 }).title;
        return;
      }
      testingLine = null;
      testSlot.replaceChildren();
      if (!info || info.status === "idle") return;
      if (info.status === "testing") {
        const line = document.createElement("div");
        line.className = "test-line";
        line.setAttribute("role", "status");
        line.appendChild(_tlIcon("i-refresh", "ic ic-sm"));
        const sp = document.createElement("span");
        sp.textContent = _tlMsg("rl_testing", { model: info.model, s: info.elapsedSec || 0 }).title;
        line.appendChild(sp);
        const stopBtn = document.createElement("button");
        stopBtn.type = "button";
        stopBtn.className = "link";
        stopBtn.textContent = _tlMsg("rl_testing").button || "Thôi";
        stopBtn.addEventListener("click", () => {
          info.gen = (info.gen || 0) + 1;
          if (info.timerId) clearInterval(info.timerId);
          info.status = "cancelled";
          renderRoleTest();
        });
        line.appendChild(stopBtn);
        testSlot.appendChild(line);
        testingLine = { info, textEl: sp };
      } else if (info.status === "cancelled") {
        const line = document.createElement("div");
        line.className = "test-line small";
        line.textContent = _tlMsg("rl_test_cancelled").title;
        testSlot.appendChild(line);
      } else if (info.status === "ok") {
        const line = document.createElement("div");
        line.className = "test-line";
        line.setAttribute("role", "status");
        const st = document.createElement("span");
        st.className = "st-ok";
        st.textContent = _tlMsg("rl_test_ok").title;
        line.appendChild(st);
        const sp = document.createElement("span");
        sp.textContent = _tlMsg("rl_test_ok", { model: info.model, sec: _formatPresetSec(info.elapsedMs) }).body;
        line.appendChild(sp);
        testSlot.appendChild(line);
      } else if (info.status === "fail") {
        const fm = _tlMsg("rl_test_fail", { model: info.model });
        testSlot.appendChild(
          _uiRenderMessage({
            kind: "err",
            title: fm.title,
            body: `${info.reason ? info.reason + " " : ""}${fm.body}`.trim(),
            technicalDetail: info.tech,
          })
        );
      }
    };

    sess.roleTestRenderers.set(rKey, renderRoleTest);
    const showRoleTest = () => sess.roleTestRenderers.get(rKey)();

    const acts = document.createElement("div");
    acts.className = "acts";
    const testBtn = document.createElement("button");
    testBtn.type = "button";
    testBtn.className = "btn btn-sm";
    testBtn.appendChild(_tlIcon("i-pulse", "ic ic-sm"));
    testBtn.appendChild(document.createTextNode("Thử kết nối vai này"));
    testBtn.addEventListener("click", async () => {
      const prev = sess.roleTests.get(rKey);
      if (prev && prev.status === "testing") return;
      const modelToTest = resolveEffectiveModelForRole(rKey);
      const myGen = ((prev && prev.gen) || 0) + 1;
      const startedAt = Date.now();
      const info = { gen: myGen, status: "testing", model: modelToTest, elapsedSec: 0, elapsedMs: 0, reason: "", tech: "", timerId: null };
      sess.roleTests.set(rKey, info);
      info.timerId = setInterval(() => {
        if (isSessionGone() || info.gen !== myGen || info.status !== "testing") {
          clearInterval(info.timerId);
          return;
        }
        info.elapsedSec = Math.floor((Date.now() - startedAt) / 1000);
        showRoleTest();
      }, 1000);
      showRoleTest();
      try {
        const res = await callApi("/api/providers/check_connection", {
          method: "POST",
          body: { model: modelToTest },
          silentError: true,
        });
        if (isSessionGone() || info.gen !== myGen || info.status !== "testing") return;
        clearInterval(info.timerId);
        info.status = "ok";
        info.elapsedMs = res && typeof res.elapsed_ms === "number" ? res.elapsed_ms : Date.now() - startedAt;
        showRoleTest();
      } catch (err) {
        if (isSessionGone() || info.gen !== myGen || info.status !== "testing") return;
        clearInterval(info.timerId);
        info.status = "fail";
        info.reason = _cdIsAuthError(err) ? _cdMsg("cd_key_rejected").title : _cdGetAiErrorSummary(err);
        info.tech = _cdBuildTechDetail(err, Date.now() - startedAt);
        showRoleTest();
      }
    });

    const promptBtn = document.createElement("button");
    promptBtn.type = "button";
    promptBtn.className = "btn btn-sm btn-quiet";
    promptBtn.appendChild(_tlIcon("i-read", "ic ic-sm"));
    promptBtn.appendChild(document.createTextNode("Xem lời dặn gốc"));
    promptBtn.addEventListener("click", () => openRolePromptDrawer(rKey, promptBtn));

    acts.appendChild(testBtn);
    acts.appendChild(promptBtn);

    wrap.appendChild(acts);
    wrap.appendChild(testSlot);
    renderRoleTest();
    return wrap;
  };

  // Bảng kết quả Thử mọi model: vẽ lại riêng phần này để ô đang gõ bên dưới không mất con trỏ.
  const testAllSlot = document.createElement("div");
  const renderTestAllCard = () => {
    testAllSlot.replaceChildren();
    testAllSlot.className = sess.testAllResults.length > 0 ? "tl-testall" : "";
    if (sess.testAllResults.length > 0) {
      const taCard = document.createElement("section");
      taCard.className = "card";
      const taHead = document.createElement("div");
      taHead.className = "card-h";
      const taTitle = document.createElement("h2");
      taTitle.className = "card-t";
      taTitle.textContent = _tlMsg("rl_testall_title").title;
      taHead.appendChild(taTitle);
      const taBody = document.createElement("div");
      taBody.className = "card-b";

      const tblWrap = document.createElement("div");
      tblWrap.className = "tbl-wrap";
      const tbl = document.createElement("table");
      tbl.className = "tbl";
      const thead = document.createElement("thead");
      const hr = document.createElement("tr");
      for (const [label, cls] of [
        ["Model", ""],
        ["Vai dùng", ""],
        ["Kết quả", ""],
        ["Trả lời sau", "r"],
      ]) {
        const th = document.createElement("th");
        if (cls) th.className = cls;
        th.textContent = label;
        hr.appendChild(th);
      }
      thead.appendChild(hr);
      tbl.appendChild(thead);

      const tbody = document.createElement("tbody");
      for (const r of sess.testAllResults) {
        const rolesUsing = _getAllActiveRoleKeys()
          .filter((rk) => resolveEffectiveModelForRole(rk) === r.model)
          .map((rk) => _PRESET_ROLE_LABELS[rk] || rk);
        const tr = document.createElement("tr");
        const tdM = document.createElement("td");
        const chip = document.createElement("span");
        chip.className = "mchip";
        chip.textContent = r.model;
        tdM.appendChild(chip);

        const tdRoles = document.createElement("td");
        tdRoles.textContent = rolesUsing.join(", ");

        const tdRes = document.createElement("td");
        if (r.status === "testing") {
          tdRes.textContent = "Đang thử…";
        } else if (r.status === "ok") {
          const sp = document.createElement("span");
          sp.className = "st-ok";
          sp.textContent = _tlMsg("rl_test_ok").title;
          tdRes.appendChild(sp);
        } else if (r.status === "slow") {
          const sp = document.createElement("span");
          sp.className = "st-soon";
          sp.textContent = _tlMsg("rl_testall_slow").title;
          tdRes.appendChild(sp);
          tdRes.appendChild(document.createTextNode(" "));
          const sm = document.createElement("span");
          sm.className = "small";
          sm.textContent = _tlMsg("rl_testall_slow").body;
          tdRes.appendChild(sm);
        } else {
          const sp = document.createElement("span");
          sp.className = "st-miss";
          sp.textContent = "Lỗi";
          tdRes.appendChild(sp);
          if (r.reason) {
            tdRes.appendChild(document.createTextNode(" "));
            const sm = document.createElement("span");
            sm.className = "small";
            sm.textContent = r.reason;
            tdRes.appendChild(sm);
          }
          if (r.tech) tdRes.appendChild(_cdTechNode(r.tech));
        }

        const tdSec = document.createElement("td");
        tdSec.className = "r";
        tdSec.textContent = r.status === "testing" ? "…" : `${_formatPresetSec(r.elapsed_ms)} giây`;

        tr.appendChild(tdM);
        tr.appendChild(tdRoles);
        tr.appendChild(tdRes);
        tr.appendChild(tdSec);
        tbody.appendChild(tr);
      }
      tbl.appendChild(tbody);
      tblWrap.appendChild(tbl);
      taBody.appendChild(tblWrap);

      const note = document.createElement("p");
      note.className = "note-s";
      note.textContent = _tlMsg("rl_testall_note", { time: sess.testAllTime }).title;
      taBody.appendChild(note);

      taCard.appendChild(taHead);
      taCard.appendChild(taBody);
      testAllSlot.appendChild(taCard);
    }
  };

  // Các ô của một vai mà sách có thể đặt riêng.
  const roleTables = [..._PRESET_ROLE_TABLE_KEYS].filter((key) => key !== "rule_switches").concat("extra_role_prompts");

  // Một dòng của Vai AI: tên và việc của vai, ô chọn model, nút mở phần chỉnh thêm.
  const buildRoleRow = (roleDef) => {
    const rKey = roleDef.key;
    const label = _PRESET_ROLE_LABELS[rKey] || rKey;
    const isGlobal = sess.activeScope === "global";
    const row = _tlEl("div", "role-row");
    row.id = `rl-${rKey}`;

    const nameBtn = _tlEl("button", "role-go");
    nameBtn.type = "button";
    nameBtn.replaceChildren(_tlEl("span", "role-name", label), _tlEl("span", "role-desc", roleDef.desc));

    // Chọn model ở đây chỉ sửa bản nháp; bấm Lưu mới có hiệu lực.
    const mSel = _tlEl("select", "select");
    mSel.id = `m-${rKey}`;
    mSel.setAttribute("aria-label", `Model của vai ${label}`);
    const draftRm = (getActiveDraft().role_models && getActiveDraft().role_models[rKey]) || "";
    const globalRm = (sess.globalEffective.role_models && sess.globalEffective.role_models[rKey]) || "";
    addModelOptions(
      mSel,
      isGlobal
        ? _tlMsg("rl_default", { model: getConfigModel(rKey) || "chưa chọn" }).title
        : _tlMsg("rl_follow", { model: globalRm || getConfigModel(rKey) || "chưa chọn" }).title,
      draftRm
    );
    mSel.value = draftRm;
    mSel.addEventListener("change", () => {
      if (!mSel.value) {
        _deletePresetRoleTableEntry(getActiveDraft(), "role_models", rKey);
      } else {
        _setPresetRoleTableEntry(getActiveDraft(), "role_models", rKey, mSel.value);
      }
      renderHeadAndBars();
      renderTestAllCard();
    });

    const moreBtn = _tlEl("button", "role-more");
    moreBtn.type = "button";
    moreBtn.setAttribute("aria-label", `Phần chỉnh thêm của vai ${label}`);
    moreBtn.appendChild(_tlIcon("i-chev", "ic ic-sm chev"));

    const head = _tlEl("div", "role-head");
    head.replaceChildren(nameBtn, mSel, moreBtn);

    const goneLine = _tlEl("p", "role-gone");
    goneLine.id = `gone-${rKey}`;
    const ownLine = _tlEl("p", "role-own");
    let ownShown = 0;
    const syncRoleHead = () => {
      const model = resolveEffectiveModelForRole(rKey);
      const gone = Boolean(model) && sess.modelNames.length > 0 && !sess.modelNames.includes(model);
      const goneMsg = _tlMsg("rl_model_gone", { model });
      goneLine.textContent = gone ? `${goneMsg.title}. ${goneMsg.body}` : "";
      if (gone) {
        mSel.setAttribute("aria-invalid", "true");
        mSel.setAttribute("aria-describedby", goneLine.id);
      } else {
        mSel.removeAttribute("aria-invalid");
        mSel.removeAttribute("aria-describedby");
      }

      const own = isGlobal ? 0 : roleTables.filter((key) => isOverridden(key, rKey)).length;
      if (own === ownShown) return;
      ownShown = own;
      ownLine.replaceChildren();
      if (own === 0) return;
      ownLine.appendChild(document.createTextNode(`${_tlMsg("rl_own_tag").title} ở ${own} ô · `));
      const resetBtn = _tlBtn("link", _tlMsg("set_follow").title);
      resetBtn.setAttribute("aria-label", `${_tlMsg("set_follow").title}, vai ${label}`);
      resetBtn.addEventListener("click", () => {
        for (const key of roleTables) _deletePresetRoleTableEntry(getActiveDraft(), key, rKey);
        for (const name of ["temp", "out", "budget", "extra"]) delete sess.fieldErrors[`${name}:${rKey}`];
        renderAll();
        focusField(mSel.id);
        showToast(_tlMsg("set_back_to_global").title);
      });
      ownLine.appendChild(resetBtn);
    };
    syncRoleHead();
    roleHeadSyncs.push(syncRoleHead);

    const body = _tlEl("div", "role-body");
    body.id = `more-${rKey}`;
    body.appendChild(buildRoleBody(roleDef));

    const showOpen = () => {
      const isOpen = sess.openRoleKeys.has(rKey);
      row.classList.toggle("is-open", isOpen);
      for (const btn of [nameBtn, moreBtn]) btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    };
    for (const btn of [nameBtn, moreBtn]) {
      btn.setAttribute("aria-controls", body.id);
      btn.addEventListener("click", () => {
        sess.openRoleKeys = new Set(sess.openRoleKeys.has(rKey) ? [] : [rKey]);
        const { top } = btn.getBoundingClientRect();
        for (const sync of roleOpenSyncs) sync();
        _uiScrollBackTo(btn, top);
        growTextAreas(body);
      });
    }
    showOpen();
    roleOpenSyncs.push(showOpen);

    row.replaceChildren(head, goneLine, ownLine, body);
    return row;
  };

  const renderRolesBody = () => {
    scopeTagSyncs = [];
    roleHeadSyncs = [];
    roleOpenSyncs = [];

    // Thử mọi model; chưa có model nào để thử thì nút khóa kèm lý do
    const top = _tlEl("div", "role-top");
    const testAllBtn = _tlBtn("btn btn-sm", "Thử mọi model", "i-pulse");
    const testAllWhy = _tlEl("span", "locked-why");
    _uiBindLockedButton(testAllBtn, testAllWhy);
    testAllBtn.addEventListener("click", () => runTestAllRoleModels());
    const syncTestAll = () => {
      const none = !_getAllActiveRoleKeys().some((rk) => resolveEffectiveModelForRole(rk));
      testAllBtn.setAttribute("aria-disabled", none ? "true" : "false");
      testAllWhy.textContent = none ? _tlMsg("er_model_none").title : "";
    };
    syncTestAll();
    roleHeadSyncs.push(syncTestAll);
    top.replaceChildren(testAllBtn, _tlInfoBtn("rl_testall", "Thử mọi model"), testAllWhy);

    renderTestAllCard();

    // Ghi chú cho mọi vai (dòng gập)
    const notesBody = _tlEl("div", "field");
    const notesNodes = buildTextArea({
      id: "tl-notes",
      errKey: "custom_notes",
      value: getDisplayVal("custom_notes"),
      cap: 4000,
      placeholder: "Ví dụ: Truyện viết cho người lớn đọc, không né chuyện nghèo đói.",
      onValue: (val) => {
        getActiveDraft().custom_notes = val;
      },
    });
    const notesTa = notesNodes[0];
    notesTa.setAttribute("aria-label", "Ghi chú cho mọi vai");
    const notesTag = buildScopeTag(() => isOverridden("custom_notes"), () => {
      delete getActiveDraft().custom_notes;
      delete sess.fieldErrors.custom_notes;
      renderAll();
      focusField("tl-notes");
    });
    notesNodes[1].appendChild(notesTag);
    notesBody.replaceChildren(
      buildFieldName("Điều bạn muốn mọi vai cùng biết.", "rl_notes", "tl-notes"),
      ...notesNodes
    );
    addFieldError(notesBody, notesTa, "custom_notes");
    const notesRow = _uiRenderCollapsible({
      title: "Ghi chú cho mọi vai",
      bodyNode: notesBody,
      open: sess.openNotes,
      onToggle: (isNowOpen) => {
        sess.openNotes = isNowOpen;
      },
    });
    const notesSummary = notesRow.querySelector(".srow-x");
    const syncNotes = () => {
      notesSummary.textContent = _tlMsg("rl_notes_line", {
        state: notesTa.value.trim() ? `${Array.from(notesTa.value).length} ký tự.` : _tlMsg("rl_notes_empty").title,
      }).title;
    };
    syncNotes();
    roleHeadSyncs.push(syncNotes);
    const notesWrap = _tlEl("div", "srows role-notes");
    notesWrap.appendChild(notesRow);

    const groups = _PRESET_ROLE_GROUPS.map((grp) => {
      const sec = _tlEl("section", "set-sec");
      const head = _tlEl("div", "set-sec-h role-cols");
      const modelCol = _tlEl("div", "f-label");
      modelCol.replaceChildren(_tlEl("span", "", "Model"), _tlInfoBtn("rl_model", "Model"));
      head.replaceChildren(_tlEl("h2", "", grp.group), modelCol);
      sec.replaceChildren(head, ...grp.roles.map(buildRoleRow));
      return sec;
    });

    bodySlot.replaceChildren(
      top,
      testAllSlot,
      notesWrap,
      ...groups,
      _tlEl("p", "note-s role-hidden", _tlMsg("rl_hidden_roles").title)
    );
    growTextAreas(bodySlot);
  };

  const pageCtx = {
    sess,
    bodySlot,
    isStale,
    isSessionGone,
    isOverridden,
    getInherited,
    getDisplayVal,
    getActiveDraft,
    buildScopeTag,
    buildSection,
    buildRow,
    buildFieldName,
    focusField,
    resetScopeTags: () => {
      scopeTagSyncs = [];
      roleHeadSyncs = [];
    },
    renderHeadAndBars,
    getNextState: () => ({ conflict: Boolean(sess.conflictData), dirty: isDirty(), global: sess.activeScope === "global" }),
    getNextParams: () => ({ scope: getScopeTitle(), k: getDirtyCount() }),
  };
  if (activeTab === "ready") page = _createReadyPage(pageCtx);
  else if (activeTab === "rules") page = _createRulesPage(pageCtx);
  else if (activeTab === "avoid") page = _createAvoidPage(pageCtx);

  const renderAll = () => {
    renderHeadAndBars();
    renderConflictAndStatus();
    _uiKeepFocus(bodySlot, page ? page.renderBody : activeTab === "roles" ? renderRolesBody : renderStyleBody);
  };
  sess.renderActive = renderAll;
  sess.afterSave = page && page.afterSave ? page.afterSave : () => {};
  sess.renderHead = renderHeadAndBars;
  sess.focusFrame = focusFrame;
  // Bảng chọn nằm ở đầu trang mà nút Lưu ở đáy, nên đưa người dùng tới bảng, trừ khi đang gõ tiếp.
  sess.showConflict = () => {
    if (bodySlot.contains(document.activeElement)) return;
    conflictSlot.focus({ preventScroll: true });
    if (typeof conflictSlot.scrollIntoView === "function") conflictSlot.scrollIntoView({ block: "center" });
  };
  sess.renderTestAll = activeTab === "roles" ? renderTestAllCard : () => {};
  // Trang con khác không có dòng vai nào; kết quả thử vẫn được giữ để hiện khi quay lại Vai AI.
  if (activeTab !== "roles") {
    for (const rKey of sess.roleTestRenderers.keys()) sess.roleTestRenderers.set(rKey, () => {});
  }

  renderAll();
  if (sess.pendingFocusId) {
    const target = document.getElementById(sess.pendingFocusId);
    sess.pendingFocusId = null;
    if (target) target.focus();
  }

  setBeforeLeaveGuard(async (nextHash) => {
    if (typeof nextHash === "string" && _isPresetsRouteHash(nextHash)) {
      return true;
    }
    if (isDirty()) {
      const ok = await _uiConfirmLeave({
        title: "Rời Thiết lập khi còn thay đổi chưa lưu?",
        body: "Các ô bạn vừa sửa sẽ không được lưu lại.",
      });
      if (!ok) return false;
    }
    _presetsResetSessionState();
    return true;
  });
}
