/* ==========================================================================
   presets_checks.js — Ba trang con của Thiết lập:
   Sẵn sàng (#/presets/ready), Bộ luật máy (#/presets/rules), Danh sách tránh (#/presets/avoid).
   Khung chung, bản đang sửa và việc lưu nằm ở presets.js; mỗi trang nhận ctx từ đó
   và trả { renderBody, buildNextBar, afterSave }.
   ========================================================================== */

// Luật có ô riêng ở đầu trang Bộ luật máy.
const _NARRATOR_RULE_ID = "NGKE_005";
const _MAX_AVOID_PAIRS = 12;
const _MAX_HITS_PER_RULE = 3;

const _STYLE_RULE_GROUPS = [
  ["broken", "Chữ hỏng"],
  ["convert", "Văn dịch, văn convert"],
  ["phrase", "Cụm từ"],
  ["pattern", "Mẫu câu"],
  ["cooccur", "Cặp từ đi cùng"],
  ["density", "Mật độ"],
  ["repeat", "Lặp"],
  ["position", "Vị trí trong câu, đoạn"],
  ["world_mismatch", "Lệch bối cảnh"],
];
// Luật thuộc nhóm chưa có tên ở trên thì gom vào đây, để không luật nào bị giấu.
const _OTHER_RULE_GROUP = "other";

const _READY_STATUS = {
  miss: { cls: "st-miss", msg: "ready_miss" },
  wait: { cls: "st-wait", msg: "ready_wait" },
  soon: { cls: "st-soon", msg: "ready_soon" },
  ok: { cls: "st-ok", msg: "ready_ok" },
};
const _READY_ORDER = ["miss", "wait", "soon", "ok"];

const _READY_FIELD_LABELS = {
  cultural_sphere: "con người và nếp sống",
  temporal_era: "thời",
  world_rule_mode: "sức mạnh khác thường",
  purpose: "mục đích",
  turn: "điểm ngoặt",
  stage_notes: "các chặng",
};

function _tlLoadError(msgKey, onReload) {
  const msg = _tlMsg(msgKey);
  return _uiRenderMessage({
    kind: "err",
    title: msg.title,
    body: msg.body,
    buttonLabel: msg.button,
    onButton: onReload,
  });
}

function _tlJoinVi(items) {
  if (items.length < 2) return items.join("");
  return `${items.slice(0, -1).join(", ")} và ${items[items.length - 1]}`;
}

function _tlLowerFirst(text) {
  return text.charAt(0).toLowerCase() + text.slice(1);
}

/* ---------- Sẵn sàng ---------- */

function _buildReadyProfileSummary(p) {
  const label = (options, value) => (options.find((o) => o.value === value) || { label: "" }).label;
  const parts = [
    label(WORLD_CULTURAL_SPHERE_OPTIONS, p.cultural_sphere),
    _tlLowerFirst(label(WORLD_TEMPORAL_ERA_OPTIONS, p.temporal_era)),
    _tlLowerFirst(label(WORLD_RULE_MODE_OPTIONS, p.world_rule_mode)),
    ...(p.story_elements || []).map((v) => _tlLowerFirst(label(WORLD_STORY_ELEMENT_OPTIONS, v))),
  ];
  const pov = _tlLowerFirst(label(WORLD_NARRATIVE_POV_OPTIONS, p.narrative_pov));
  return `${parts.join(", ")}; ${pov}${p.pov_name ? ` (${p.pov_name})` : ""}.`;
}

/** Đổi một điều kiện của máy chủ thành dòng hiện trên trang: tên, câu tóm, cách xét, nút và nơi nút dẫn tới. */
function _buildReadyRow(cond, nextNumber, sess) {
  const p = cond.params || {};
  let code = cond.code;
  let nameKey = "";
  let hash = "";
  let onGo = null;
  let extra = "";
  const params = { ...p, next: p.next ?? nextNumber };

  switch (cond.condition) {
    case "ai_connection":
      nameKey = "ready_name_ai";
      hash = "#/settings";
      break;
    case "role_models":
      nameKey = "ready_name_models";
      hash = "#/presets/roles";
      if (p.role) {
        params.role = _PRESET_ROLE_LABELS[p.role] || "";
        if (p.k) {
          params.k = _tlFormatIntVi(p.k);
          params.min = _tlFormatIntVi(p.min);
        }
        if (code === "ready_models_low_out") hash = "#/settings";
        else onGo = () => {
          sess.openRoleKeys.add(p.role);
          sess.pendingFocusId = `m-${p.role}`;
        };
      } else if (!p.own) {
        code = "ready_models_ok_shared";
      }
      break;
    case "setting_profile":
      nameKey = "ready_name_profile";
      hash = "#/world/setting_profile";
      if (p.fields) params.field = _tlJoinVi(p.fields.map((f) => _READY_FIELD_LABELS[f]));
      else params.summary = _buildReadyProfileSummary(p);
      break;
    case "main_characters":
      nameKey = "ready_name_main";
      hash = p.character_id ? `#/world/characters/${p.character_id}/profile` : "#/world/characters";
      break;
    case "act_plan":
      nameKey = p.act ? "ready_name_act" : "ready_name_act_none";
      hash = "#/world/plot_units";
      if (p.fields) params.field = _tlJoinVi(p.fields.map((f) => _READY_FIELD_LABELS[f]));
      break;
    case "writing_run":
      nameKey = p.step ? "ready_name_run" : "ready_name_outline";
      hash = `#/chapters/${p.chapter_id}/edit`;
      params.next = p.n;
      if (p.step) params.step = _uiStepLabelVi(p.step);
      break;
    case "previous_resave":
      nameKey = "ready_name_resave";
      hash = `#/chapters/${p.chapter_id}/edit`;
      break;
    case "act_cast":
      nameKey = "ready_name_cast";
      hash = "#/world/characters/acts";
      break;
    case "address_terms":
      nameKey = "ready_name_address";
      hash = "#/world/characters/address";
      if (p.more > 0) extra = _tlMsg("ready_address_more", { k: p.more }).title;
      break;
    case "writing_style":
      nameKey = "ready_name_style";
      hash = "#/presets/style";
      params.summary = _tlMsg("ready_style_summary", {
        len: _tlFormatIntVi(p.chapter_length_words),
        density: _tlLowerFirst(_PRESET_DENSITY_LABELS[p.plot_density] || ""),
      }).title;
      break;
    default:
      return null;
  }

  const msg = _tlMsg(code, params);
  return {
    condition: cond.condition,
    status: cond.status,
    name: _tlMsg(nameKey, params).title,
    text: msg.title,
    why: msg.body,
    extra,
    button: msg.button,
    go: () => {
      if (onGo) onGo();
      navigateTo(hash);
    },
  };
}

function _createReadyPage(ctx) {
  const { sess, bodySlot, isStale } = ctx;
  let data = null;
  let rows = [];
  let failed = false;
  let loadGen = 0;

  const load = async () => {
    loadGen += 1;
    const gen = loadGen;
    let res = null;
    try {
      res = await callApi(`/api/books/${sess.selectedBook.id}/readiness`, { silentError: true });
    } catch (_e) {
      // Hiện lỗi kèm nút tải lại ở dưới
    }
    if (isStale() || gen !== loadGen) return;
    failed = !res;
    data = res;
    rows = res
      ? res.conditions
          .map((cond) => _buildReadyRow(cond, res.next_chapter_number, sess))
          .filter(Boolean)
          .sort((a, b) => _READY_ORDER.indexOf(a.status) - _READY_ORDER.indexOf(b.status))
      : [];
    ctx.renderHeadAndBars();
    renderBody();
  };

  const buildNextBar = () => {
    if (!data) return null;
    const find = (condition, status) => rows.find((r) => r.condition === condition && r.status === status);
    const run = data.active_run;
    const runStatus = run ? run.status : "";
    const soon = rows.find((r) => r.status === "soon");
    const resave = data.previous_resave_chapter;
    return _uiRenderNextBar({
      screenKey: "ready",
      state: {
        no_ai: Boolean(find("ai_connection", "miss")),
        run_error: runStatus === "error",
        outline_waiting:
          runStatus === "awaiting_outline_approval" ? { next: run.chapter_number } : false,
        running: Boolean(run),
        resave: resave ? { n: resave.number } : false,
        soon: soon ? { first: soon.text, button: soon.button } : false,
        nothing: true,
      },
      params: {
        next: data.next_chapter_number,
        n: run ? run.chapter_number : "",
        step: run ? _uiStepLabelVi(runStatus === "error" ? run.failed_status : runStatus) : "",
      },
      onAction: async (chosen, btn) => {
        if (chosen.id === "no_ai") navigateTo("#/settings");
        else if (chosen.id === "outline_waiting") navigateTo(`#/chapters/${run.chapter_id}/edit`);
        else if (chosen.id === "resave") navigateTo(`#/chapters/${resave.id}/edit`);
        else if (chosen.id === "soon") soon.go();
        else if (chosen.id === "nothing") {
          _openStartWritingRunDialog({
            bookId: sess.selectedBook.id,
            chapterId: data.next_chapter_id,
            chapterNumber: data.next_chapter_number,
            prevResaveChapter: resave,
          });
        } else if (chosen.id === "run_error" && !btn.disabled) {
          _showRunResuming(btn, run);
          try {
            await _requestRunResume(run);
          } catch (_e) {
            // callApi đã hiện lỗi; xét lại để dòng này theo đúng lượt viết lúc này
            if (!isStale()) load();
            return;
          }
          if (!isStale()) navigateTo(`#/chapters/${run.chapter_id}/edit`);
        }
      },
    });
  };

  // Cả dòng là một nút đi tới chỗ sửa; nút i đứng riêng ở cuối dòng.
  const buildRow = (row) => {
    const li = _tlEl("li", `rd-row is-${row.status}`);
    const go = _tlEl("button", "rd-go");
    go.type = "button";
    go.dataset.condition = row.condition;
    go.appendChild(_tlEl("span", "rd-name", row.name));
    go.appendChild(_tlEl("span", "rd-text", row.text));
    if (row.extra) go.appendChild(_tlEl("span", "rd-text", row.extra));
    go.appendChild(_tlEl("span", row.status === "ok" ? "sr" : "rd-act", row.button));
    go.addEventListener("click", row.go);

    const st = _READY_STATUS[row.status];
    const how = _tlMsg("ready_how").title;
    const info = _tlEl("button", "i-btn", "i");
    info.type = "button";
    info.setAttribute("aria-label", `${row.name}, ${_tlLowerFirst(how).replace(/:$/, "")}`);
    info.setAttribute("aria-expanded", "false");
    info.addEventListener("click", (ev) => {
      ev.stopPropagation();
      _uiOpenPopover(info, { title: row.name, body: `${how} ${row.why}` });
    });
    li.append(go, _tlEl("span", st.cls, _tlMsg(st.msg).title), info);
    return li;
  };

  // Con thuyền lên mực đúng phần đã đủ, phần chưa đủ còn là nét phác.
  const buildBoat = () => {
    const total = rows.length;
    const count = (status) => rows.filter((r) => r.status === status).length;
    const done = count("ok");
    const side = _tlEl("div", "rd-boat");
    const img = _tlEl("img", "sketch");
    img.alt = "";
    img.dataset.sketch = "boat";
    img.dataset.inked = String(done / total);
    if (window.LandscapeProps) _uiPaintSketch(img);
    side.appendChild(img);
    if (done === total) {
      const all = _tlMsg("ready_all", { t: total, n: data.next_chapter_number });
      side.append(_tlEl("h2", "", all.title), _tlEl("p", "", all.body));
      return side;
    }
    const parts = ["miss", "soon", "wait"]
      .filter((status) => count(status) > 0)
      .map((status) => _tlMsg(`ready_count_${status}`, { k: count(status) }).title);
    side.append(
      _tlEl("h2", "", _tlMsg("ready_progress", { k: done, t: total }).title),
      _tlEl("p", "", `${parts.join(", ")}. ${_tlMsg("ready_sketch_note").title}`)
    );
    return side;
  };

  const renderBody = () => {
    ctx.resetScopeTags();
    if (failed) {
      bodySlot.replaceChildren(
        _tlLoadError("ready_load_failed", () => {
          failed = false;
          renderBody();
          load();
        })
      );
      return;
    }
    if (!data) {
      bodySlot.replaceChildren(_uiRenderSkeleton(4));
      return;
    }
    const title = _tlMsg("ready_title", { next: data.next_chapter_number }).title;
    const head = _tlEl("div", "rd-head");
    head.append(_tlEl("h2", "pl-title", title), _tlInfoBtn("rd_page", title));
    const list = _tlEl("ul", "rd-list");
    list.append(...rows.map(buildRow));
    const main = _tlEl("div");
    main.append(head, list, _tlEl("p", "note-s", _tlMsg("ready_note").title));
    const cols = _tlEl("div", "rd-cols");
    cols.append(buildBoat(), main);
    bodySlot.replaceChildren(cols);
  };

  load();
  return { renderBody, buildNextBar, afterSave: load };
}

/* ---------- Bộ luật máy ---------- */

function _createRulesPage(ctx) {
  const { sess, bodySlot, isStale, isSessionGone } = ctx;
  if (!sess.rulesView) {
    sess.rulesView = {
      q: "",
      level: "all",
      group: "",
      openIds: new Set(),
      openGroups: new Set(),
      testOpen: false,
      text: "",
      result: null,
      error: "",
      busy: false,
      renderTest: () => {},
    };
  }
  const view = sess.rulesView;
  const isGlobal = () => sess.activeScope === "global";
  const allRules = () => (sess.styleRules ? sess.styleRules.rules : []);
  let visible = [];
  let visibleScope = "";
  let syncs = [];
  let syncGroups = () => {};
  // Mỗi luật dựng một dòng, lọc hay mở nhóm chỉ chuyển chỗ dòng ấy.
  let rowCache = new Map();
  let loading = false;

  const isOn = (ruleId) => ctx.getDisplayVal("rule_switches", ruleId) !== false;
  const countOff = (rules) => rules.filter((r) => !isOn(r.id)).length;
  const countBlock = (rules) => rules.filter((r) => r.severity === "block").length;

  const getGroupKey = (rule) =>
    _STYLE_RULE_GROUPS.some(([key]) => key === rule.rule_group) ? rule.rule_group : _OTHER_RULE_GROUP;
  const splitByGroup = (rules) =>
    [..._STYLE_RULE_GROUPS, [_OTHER_RULE_GROUP, "Khác"]]
      .map(([key, label]) => ({ key, label, rules: rules.filter((r) => getGroupKey(r) === key) }))
      .filter((group) => group.rules.length > 0);

  const resetRule = (ruleId) => {
    _deletePresetRoleTableEntry(ctx.getActiveDraft(), "rule_switches", ruleId);
    syncAll();
  };
  const setRule = (ruleId, on) => {
    if (on === (ctx.getInherited("rule_switches", ruleId) !== false)) {
      _deletePresetRoleTableEntry(ctx.getActiveDraft(), "rule_switches", ruleId);
    } else {
      _setPresetRoleTableEntry(ctx.getActiveDraft(), "rule_switches", ruleId, on);
    }
    syncAll();
  };

  // Gạt công tắc chỉ đổi đúng những chỗ liên quan, không dựng lại danh sách.
  const syncAll = () => {
    for (const sync of syncs) sync();
    syncGroups();
    ctx.renderHeadAndBars();
    view.renderTest();
  };

  const buildSwitch = (rule, id, label) => {
    const btn = _uiRenderSwitch({ checked: isOn(rule.id), onChange: (on) => setRule(rule.id, on) });
    btn.id = id;
    btn.setAttribute("aria-label", label);
    syncs.push(() => {
      const on = isOn(rule.id);
      btn.setAttribute("aria-checked", on ? "true" : "false");
      btn.querySelector(".state").textContent = on ? "Bật" : "Tắt";
    });
    return btn;
  };

  const buildLevel = (severity) =>
    _tlEl("span", `lvl ${severity}`, _tlMsg(severity === "block" ? "lu_block" : "lu_observe").title);

  const buildKeys = () => {
    const rows = [];
    const narratorRule = allRules().find((r) => r.id === _NARRATOR_RULE_ID);
    if (narratorRule) {
      const label = "Bắt lỗi người kể nhắc tới chính câu chuyện";
      rows.push(
        ctx.buildRow(
          ctx.buildFieldName(label, "lu_ngke", "lu-ngke"),
          ctx.buildScopeTag(
            () => ctx.isOverridden("rule_switches", _NARRATOR_RULE_ID),
            () => {
              resetRule(_NARRATOR_RULE_ID);
              ctx.focusField("lu-ngke");
            }
          ),
          buildSwitch(narratorRule, "lu-ngke", label),
          _tlEl("p", "note-s", _tlMsg("lu_ngke_note").title)
        )
      );
    }

    return rows;
  };

  const buildRuleRow = (rule) => {
    const isOpen = view.openIds.has(rule.id);
    const refine = _tlMsg(`lu_rf_${rule.refine_authority}`);
    const row = _tlEl("div", `srow rule${isOpen ? " is-open" : ""}`);

    // Nút gập và công tắc đứng cạnh nhau, không lồng nút trong nút.
    const head = _tlEl("div", "rule-h");
    const btn = _tlEl("button", "srow-h");
    btn.type = "button";
    btn.id = `lu-r-${rule.id}`;
    btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    btn.appendChild(_tlIcon("i-chev", "ic ic-sm chev"));
    const titleWrap = _tlEl("span", "srow-t");
    const inner = document.createElement("span");
    const meta = _tlEl("span", "rule-meta");
    const ownTag = _tlEl("span", "tag accent", _tlMsg("rl_own_tag").title);
    meta.append(buildLevel(rule.severity), _tlEl("span", "", refine.title), ownTag);
    inner.append(_tlEl("span", "rule-t", rule.title), meta);
    titleWrap.appendChild(inner);
    btn.appendChild(titleWrap);
    btn.addEventListener("click", () => {
      const open = row.classList.toggle("is-open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) view.openIds.add(rule.id);
      else view.openIds.delete(rule.id);
    });

    const right = _tlEl("span", "rule-sw");
    let aboveText = null;
    if (rule.id === _NARRATOR_RULE_ID) {
      aboveText = _tlEl("span", "small");
      right.appendChild(aboveText);
    } else {
      right.appendChild(buildSwitch(rule, `lu-s-${rule.id}`, rule.title));
    }
    head.append(btn, right);

    const body = _tlEl("div", "srow-b");
    const ex = _tlEl("div", "ex");
    for (const [label, text] of [
      ["Câu bị bắt", rule.bad_example],
      ["Viết thế này thì không", rule.good_example],
    ]) {
      const box = document.createElement("div");
      box.append(_tlEl("span", "label-sm", label), document.createTextNode(text));
      ex.appendChild(box);
    }
    const addNote = (label, text) => {
      const p = _tlEl("p", "note-s");
      p.append(_tlEl("b", "", label), document.createTextNode(` ${text}`));
      body.appendChild(p);
    };
    body.appendChild(ex);
    addNote("Cách sửa:", rule.fix_hint);
    addNote("Khi sửa văn:", `${refine.title}. ${refine.body}`);
    if (!isGlobal()) {
      const scopeWrap = _tlEl("p", "note-s");
      scopeWrap.appendChild(
        ctx.buildScopeTag(
          () => ctx.isOverridden("rule_switches", rule.id),
          () => {
            resetRule(rule.id);
            ctx.focusField(rule.id === _NARRATOR_RULE_ID ? btn.id : `lu-s-${rule.id}`);
          }
        )
      );
      body.appendChild(scopeWrap);
    }

    const sync = () => {
      const on = isOn(rule.id);
      row.classList.toggle("off", !on);
      ownTag.hidden = isGlobal() || !ctx.isOverridden("rule_switches", rule.id);
      if (aboveText) aboveText.textContent = _tlMsg("lu_set_above", { state: on ? "Bật" : "Tắt" }).title;
    };
    sync();
    syncs.push(sync);
    row.append(head, body);
    return row;
  };

  const getRuleRow = (rule) => {
    if (!rowCache.has(rule.id)) rowCache.set(rule.id, buildRuleRow(rule));
    return rowCache.get(rule.id);
  };

  const hasFilter = () => Boolean(_charFold(view.q)) || view.level !== "all" || Boolean(view.group);
  const applyFilter = () => {
    const q = _charFold(view.q);
    visibleScope = sess.activeScope;
    visible = allRules().filter(
      (r) =>
        (view.level === "all" || (view.level === "off" ? !isOn(r.id) : r.severity === view.level)) &&
        (!view.group || getGroupKey(r) === view.group) &&
        (!q || _charFold(r.title).includes(q))
    );
  };

  // Không lọc: mỗi nhóm một dòng gập, mở nhóm nào mới dựng các dòng của nhóm ấy.
  const buildGroupRow = ({ key, label, rules }) => {
    const body = document.createElement("div");
    const fill = () => {
      if (body.children.length === 0) body.append(...rules.map(getRuleRow));
    };
    const isOpen = view.openGroups.has(key);
    if (isOpen) fill();
    const row = _uiRenderCollapsible({
      title: label,
      bodyNode: body,
      open: isOpen,
      onToggle: (open) => {
        if (open) {
          view.openGroups.add(key);
          fill();
        } else {
          view.openGroups.delete(key);
        }
      },
    });
    row.classList.add("rule-group");
    row.querySelector(".srow-h").id = `lu-g-${key}`;
    const summary = row.querySelector(".srow-x");
    const sync = () => {
      const block = countBlock(rules);
      const off = countOff(rules);
      summary.replaceChildren(document.createTextNode(`${rules.length} luật${block ? `, ${block} ưu tiên sửa` : ""}`));
      if (off) summary.append(document.createTextNode(", "), _tlEl("b", "", `${off} đang tắt`));
    };
    sync();
    return { row, sync };
  };

  // Đang tìm hay lọc: mọi luật khớp hiện ra ngay dưới tên nhóm của nó.
  const buildFoundGroup = ({ label, rules }) => {
    const sec = _tlEl("section", "rule-found");
    const head = _tlEl("h3", "", `${label} `);
    head.appendChild(_tlEl("span", "small", `${rules.length} luật`));
    const list = _tlEl("div", "srows");
    list.append(...rules.map(getRuleRow));
    sec.append(head, list);
    return sec;
  };

  const buildList = () => {
    const filters = _tlEl("div", "filters hs-filters");
    const listSlot = document.createElement("div");
    _uiKeepOneOpen(listSlot);

    const drawList = () => {
      syncGroups = () => {};
      if (!hasFilter()) {
        const groups = splitByGroup(allRules()).map(buildGroupRow);
        syncGroups = () => groups.forEach((group) => group.sync());
        const list = _tlEl("div", "srows");
        list.append(...groups.map((group) => group.row));
        listSlot.replaceChildren(list);
        return;
      }
      if (visible.length > 0) {
        listSlot.replaceChildren(...splitByGroup(visible).map(buildFoundGroup));
        return;
      }
      const none = _tlMsg("lu_filter_none");
      const p = _tlEl("p", "small rule-none", `${none.title} `);
      const reset = _tlBtn("link", none.button);
      reset.addEventListener("click", () => {
        view.q = "";
        view.level = "all";
        view.group = "";
        search.value = "";
        groupSel.value = "";
        for (const b of levelBtns) b.setAttribute("aria-pressed", b.dataset.value === "all" ? "true" : "false");
        refilter();
        search.focus();
      });
      p.appendChild(reset);
      listSlot.replaceChildren(p);
    };
    const refilter = () => {
      applyFilter();
      drawList();
    };

    const searchLabel = _tlEl("label", "sr", "Tìm luật");
    searchLabel.setAttribute("for", "lu-q");
    const search = _tlEl("input", "input");
    search.id = "lu-q";
    search.type = "search";
    search.placeholder = "Tìm theo tên luật";
    search.value = view.q;
    search.addEventListener("input", () => {
      view.q = search.value;
      refilter();
    });

    const levels = _tlEl("div", "filter");
    levels.setAttribute("role", "group");
    levels.setAttribute("aria-label", "Lọc theo mức");
    const blockCount = countBlock(allRules());
    const levelBtns = [
      ["all", "Tất cả", () => allRules().length],
      ["block", _tlMsg("lu_block").title, () => blockCount],
      ["observe", _tlMsg("lu_observe").title, () => allRules().length - blockCount],
      ["off", "Đang tắt", () => countOff(allRules())],
    ].map(([value, label, getCount]) => {
      const btn = _tlBtn("", `${label} `);
      btn.id = `lu-lv-${value}`;
      btn.dataset.value = value;
      const count = _tlEl("small");
      btn.appendChild(count);
      const sync = () => {
        count.textContent = String(getCount());
      };
      sync();
      syncs.push(sync);
      btn.setAttribute("aria-pressed", view.level === value ? "true" : "false");
      btn.addEventListener("click", () => {
        view.level = value;
        for (const b of levelBtns) b.setAttribute("aria-pressed", b === btn ? "true" : "false");
        refilter();
      });
      levels.appendChild(btn);
      return btn;
    });

    const groupLabel = _tlEl("label", "sr", "Nhóm luật");
    groupLabel.setAttribute("for", "lu-g");
    const groupSel = _tlEl("select", "select");
    groupSel.id = "lu-g";
    const groupOptions = splitByGroup(allRules()).map(({ key, label, rules }) => [key, `${label} (${rules.length})`]);
    for (const [value, label] of [["", "Mọi nhóm"], ...groupOptions]) {
      const opt = _tlEl("option", "", label);
      opt.value = value;
      groupSel.appendChild(opt);
    }
    groupSel.value = view.group;
    groupSel.addEventListener("change", () => {
      view.group = groupSel.value;
      refilter();
    });

    filters.append(searchLabel, search, levels, groupLabel, groupSel);
    drawList();

    const section = ctx.buildSection("Các luật", "lu_list", [filters, listSlot]);
    const total = _tlEl("span", "small");
    const syncTotal = () => {
      const off = _tlMsg(isGlobal() ? "lu_off_global" : "lu_off_book").title;
      total.textContent = `${allRules().length} ${_tlMsg("lu_count").title}, ${countOff(allRules())} ${off}`;
    };
    syncTotal();
    syncs.push(syncTotal);
    section.querySelector(".set-sec-h").appendChild(total);
    return section;
  };

  const getTestRequest = () => {
    const switches = {};
    for (const rule of allRules()) if (!isOn(rule.id)) switches[rule.id] = false;
    return {
      text: view.text,
      book_id: isGlobal() ? null : sess.selectedBook.id,
      rule_switches: switches,
    };
  };

  const runTest = async () => {
    if (view.busy) return;
    if (!view.text.trim()) {
      showToast(_tlMsg("lu_test_empty").title, true);
      return;
    }
    const request = getTestRequest();
    view.busy = true;
    view.error = "";
    view.renderTest();
    try {
      const res = await callApi("/api/style_rules/check", { method: "POST", body: request, silentError: true });
      view.result = { request, findings: res.findings };
    } catch (err) {
      view.result = null;
      view.error = _uiGetUserErrorText(err);
    }
    view.busy = false;
    if (isSessionGone()) return;
    view.renderTest();
    _uiRestoreFocus(document.getElementById("lu-check"));
  };

  const buildTestResult = () => {
    if (view.error) return [_uiRenderMessage({ kind: "err", title: view.error })];
    if (!view.result) return [];
    const nodes = [];
    if (!_arePresetValuesEqual(view.result.request, getTestRequest())) {
      nodes.push(_uiRenderMessage({ kind: "warn", title: _tlMsg("lu_test_stale").title }));
    }
    const byRule = new Map();
    for (const item of view.result.findings) {
      if (!byRule.has(item.rule_id)) byRule.set(item.rule_id, []);
      byRule.get(item.rule_id).push(item);
    }
    if (byRule.size === 0) {
      nodes.push(_tlEl("p", "note-s", _tlMsg("lu_test_none").title));
      return nodes;
    }
    const ul = _tlEl("ul", "tres");
    for (const [ruleId, items] of byRule) {
      const rule = allRules().find((r) => r.id === ruleId);
      if (!rule) continue;
      const li = document.createElement("li");
      const head = _tlEl("span", "tres-h");
      // Mức lấy theo lần bắt này: bối cảnh truyện có thể làm một luật nhẹ đi.
      head.append(buildLevel(items[0].severity), _tlEl("b", "", rule.title));
      li.appendChild(head);
      for (const item of items.slice(0, _MAX_HITS_PER_RULE)) {
        const line = document.createElement("span");
        line.append(
          document.createTextNode(item.before_text),
          _tlEl("mark", "hit", item.matched_text),
          document.createTextNode(item.after_text)
        );
        li.appendChild(line);
      }
      if (items.length > _MAX_HITS_PER_RULE) {
        li.appendChild(_tlEl("span", "small", _tlMsg("lu_test_more", { k: items.length - _MAX_HITS_PER_RULE }).title));
      }
      li.appendChild(_tlEl("span", "small", _tlMsg("lu_test_fix", { fix: rule.fix_hint }).title));
      ul.appendChild(li);
    }
    nodes.push(ul);
    return nodes;
  };

  const buildTest = () => {
    const body = document.createElement("div");
    const area = _tlEl("textarea", "textarea autogrow");
    area.id = "lu-text";
    area.placeholder = "Dán một đoạn văn vào đây.";
    area.value = view.text;
    const acts = _tlEl("div", "acts");
    const btn = _tlBtn("btn", "", "i-check-doc");
    btn.id = "lu-check";
    const btnText = document.createElement("span");
    btn.appendChild(btnText);
    btn.addEventListener("click", runTest);
    acts.appendChild(btn);
    const resultSlot = _tlEl("div", "tres-slot");
    resultSlot.setAttribute("role", "status");
    area.addEventListener("input", () => {
      view.text = area.value;
      if (!view.result && !view.error) return;
      view.error = "";
      view.renderTest();
    });
    view.renderTest = () => {
      btn.disabled = view.busy;
      btnText.textContent = view.busy
        ? "Đang kiểm tra…"
        : view.result
          ? "Kiểm tra lại"
          : "Kiểm tra đoạn này";
      resultSlot.replaceChildren(...buildTestResult());
    };
    view.renderTest();
    body.append(
      ctx.buildFieldName("Đoạn cần thử", "lu_test", "lu-text"),
      _tlEl("p", "note-s", _tlMsg("lu_test_note").title),
      area,
      acts,
      resultSlot
    );
    const row = _uiRenderCollapsible({
      title: "Thử bộ luật trên một đoạn",
      bodyNode: body,
      open: view.testOpen,
      onToggle: (open) => {
        view.testOpen = open;
      },
    });
    row.querySelector(".srow-h").id = "lu-test";
    const wrap = _tlEl("div", "srows rule-test");
    wrap.appendChild(row);
    return wrap;
  };

  const reload = async () => {
    if (loading) return;
    loading = true;
    const rules = await _fetchOptionalStyleRules();
    loading = false;
    if (isSessionGone()) return;
    sess.styleRules = rules;
    if (isStale()) return;
    applyFilter();
    renderBody();
    _uiRestoreFocus(document.getElementById("lu-q"), bodySlot.querySelector("button"));
  };

  const renderBody = () => {
    ctx.resetScopeTags();
    syncs = [];
    syncGroups = () => {};
    rowCache = new Map();
    if (!sess.styleRules) {
      bodySlot.replaceChildren(_tlLoadError("lu_load_failed", reload));
      return;
    }
    // Đổi phạm vi thì luật đang tắt cũng khác, phải lọc lại.
    if (visibleScope !== sess.activeScope) applyFilter();
    const wrap = _tlEl("div", "rules-page");
    wrap.append(
      ctx.buildSection(isGlobal() ? "Đặt theo từng truyện" : "Riêng của truyện này", "lu_keys", buildKeys()),
      buildList(),
      buildTest()
    );
    bodySlot.replaceChildren(wrap);
    const area = bodySlot.querySelector("#lu-text");
    if (view.testOpen && area.value) _uiAutoGrowTextarea(area);
  };

  const buildNextBar = () =>
    _uiRenderNextBar({
      screenKey: "rules",
      state: { ...ctx.getNextState(), nothing: true },
      params: ctx.getNextParams(),
    });

  applyFilter();
  return { renderBody, buildNextBar };
}

/* ---------- Danh sách tránh ---------- */

// Trang đang mở tự đặt hàm này, để Hoàn tác bấm sau khi trang dựng lại vẫn cập nhật đúng bảng đang thấy.
let _reloadAvoidPage = (_added) => {};

function _createAvoidPage(ctx) {
  const { sess, bodySlot, isStale } = ctx;
  const listUrl = `/api/books/${sess.selectedBook.id}/style_avoid_pairs`;
  const form = sess.avoidForm;
  let pairs = null;
  let failed = false;
  let errorText = "";
  let loadGen = 0;

  const load = async () => {
    loadGen += 1;
    const gen = loadGen;
    let res = null;
    try {
      res = await callApi(listUrl, { silentError: true });
    } catch (_e) {
      // Hiện lỗi kèm nút tải lại ở dưới
    }
    if (isStale() || gen !== loadGen) return;
    // Đã có danh sách trên màn thì một lần tải lại hỏng không xóa nó đi.
    if (res) pairs = res;
    failed = !pairs;
    // Cặp đang sửa đã bị bỏ ở nơi khác thì thôi sửa.
    if (res && !sess.avoidBusy && sess.avoidEdit && !pairs.some((p) => p.id === sess.avoidEdit.id)) sess.avoidEdit = null;
    redraw();
  };
  _reloadAvoidPage = (added) => {
    if (isStale()) return;
    // Cặp vừa ghi xong thì hiện ngay, kể cả khi lần tải lại này hỏng.
    if (added && pairs && !pairs.some((p) => p.id === added.id)) pairs.push(added);
    load();
  };

  const redraw = () => {
    ctx.renderHeadAndBars();
    _uiKeepFocus(bodySlot, renderBody);
  };

  /**
   * Gửi một thay đổi; lỗi thì hiện ngay trên thẻ, chữ đang gõ còn nguyên.
   * Đổi trang trong lúc gửi thì vẫn báo kết quả, và trang Danh sách tránh đang mở (nếu có) tải lại.
   * getFocusIds trả các chỗ đón con trỏ khi nút vừa bấm bị khóa hay biến mất.
   */
  const send = async (url, options, onDone, getFocusIds) => {
    if (sess.avoidBusy) return;
    sess.avoidBusy = true;
    errorText = "";
    redraw();
    let res = null;
    let err = null;
    try {
      res = await callApi(url, { ...options, silentError: true });
    } catch (e) {
      err = e;
    }
    sess.avoidBusy = false;
    if (isStale()) {
      if (err) showToast(_uiGetUserErrorText(err), true);
      else onDone(res);
      _reloadAvoidPage();
      return;
    }
    if (err) {
      errorText = _uiGetUserErrorText(err);
      // Nơi khác vừa thêm đủ 12 cặp, hay vừa bỏ cặp này: tải lại để bảng đúng với máy chủ.
      if (err.status === 409 || err.status === 404) load();
      else redraw();
    } else {
      onDone(res);
      redraw();
    }
    restoreFocus(...getFocusIds(Boolean(err)));
  };
  const restoreFocus = (...ids) => _uiRestoreFocus(...ids.map((id) => document.getElementById(id)));

  const submitAdd = () => {
    const sent = { ...form };
    if (!sent.avoid_text.trim()) {
      showToast(_tlMsg("av_need_a").title, true);
      const el = document.getElementById("av-a");
      if (el) el.focus();
      return;
    }
    send(listUrl, { method: "POST", body: sent }, (saved) => {
      const at = pairs.findIndex((p) => p.id === saved.id);
      if (at >= 0) pairs[at] = saved;
      else pairs.push(saved);
      // Chữ gõ thêm trong lúc đang gửi thì giữ lại.
      for (const key of Object.keys(form)) if (form[key] === sent[key]) form[key] = "";
      showToast(_tlMsg(at >= 0 ? "av_merged" : "av_added", { a: saved.avoid_text }).title);
    }, (hasError) => (hasError ? ["av-add"] : ["av-a", `av-edit-${pairs[pairs.length - 1].id}`]));
  };

  const submitEdit = () => {
    if (!sess.avoidEdit.avoid_text.trim()) {
      showToast(_tlMsg("av_need_a").title, true);
      document.getElementById("ave-a").focus();
      return;
    }
    const sent = { ...sess.avoidEdit };
    const { id, avoid_text, prefer_text, note } = sent;
    let savedId = id;
    send(`/api/style_avoid_pairs/${id}`, { method: "PUT", body: { avoid_text, prefer_text, note } }, (saved) => {
      const isMerged = saved.id !== id;
      pairs = pairs.filter((p) => p.id === saved.id || p.id !== id).map((p) => (p.id === saved.id ? saved : p));
      // Chữ gõ thêm trong lúc đang lưu thì giữ hàng sửa lại.
      if (Object.keys(sent).some((key) => sess.avoidEdit[key] !== sent[key])) sess.avoidEdit.id = saved.id;
      else sess.avoidEdit = null;
      savedId = saved.id;
      showToast(_tlMsg(isMerged ? "av_merged" : "av_edited", { a: saved.avoid_text }).title);
    }, () => ["ave-save", `av-edit-${savedId}`]);
  };

  const removePair = (pair) => {
    const at = pairs.findIndex((p) => p.id === pair.id);
    send(`/api/style_avoid_pairs/${pair.id}`, { method: "DELETE" }, () => {
      pairs = pairs.filter((p) => p.id !== pair.id);
      if (sess.avoidEdit && sess.avoidEdit.id === pair.id) sess.avoidEdit = null;
      const msg = _tlMsg("av_removed", { a: pair.avoid_text });
      showToast(msg.title, {
        undoLabel: msg.button,
        onUndo: async () => {
          const { avoid_text, prefer_text, note } = pair;
          let added = null;
          try {
            added = await callApi(listUrl, { method: "POST", body: { avoid_text, prefer_text, note } });
          } catch (_e) {
            return; // callApi đã hiện lỗi
          }
          _reloadAvoidPage(added);
        },
      });
    }, () => {
      const near = pairs[at] || pairs[at - 1];
      return near ? [`av-del-${near.id}`] : ["av-a"];
    });
  };

  // Chuyển sang sửa cặp khác; cặp đang sửa đã đổi chữ thì hỏi trước.
  const openEdit = async (pairId) => {
    const toEdit = (p) => ({
      id: p.id,
      avoid_text: p.avoid_text,
      prefer_text: p.prefer_text || "",
      note: p.note || "",
    });
    const edit = sess.avoidEdit;
    const current = edit && pairs.find((p) => p.id === edit.id);
    if (current && Object.entries(toEdit(current)).some(([key, value]) => edit[key] !== value)) {
      const ok = await _uiConfirmLeave(_uiGetMessage("char_text_leave"));
      if (isStale()) return;
      if (!ok) {
        const input = document.getElementById("ave-a");
        if (input) input.focus();
        return;
      }
    }
    // Danh sách có thể vừa tải lại trong lúc hộp hỏi đang mở.
    const pair = pairs.find((p) => p.id === pairId);
    if (!pair) return;
    sess.avoidEdit = toEdit(pair);
    redraw();
    document.getElementById("ave-a").focus();
  };

  const buildEditRow = () => {
    const edit = sess.avoidEdit;
    const tr = _tlEl("tr", "is-edit");
    const cancel = () => {
      sess.avoidEdit = null;
      redraw();
      restoreFocus(`av-edit-${edit.id}`);
    };
    for (const [key, id, label] of [
      ["avoid_text", "ave-a", "Tránh"],
      ["prefer_text", "ave-b", "Dùng thay"],
      ["note", "ave-n", "Ghi chú"],
    ]) {
      const input = _tlEl("input", "input");
      input.id = id;
      input.value = edit[key];
      input.setAttribute("aria-label", label);
      input.addEventListener("input", () => {
        edit[key] = input.value;
      });
      input.addEventListener("keydown", (ev) => {
        // Enter hay Esc đang dùng để chốt dấu của bộ gõ tiếng Việt thì để yên.
        if (ev.isComposing) return;
        if (ev.key === "Enter") {
          ev.preventDefault();
          submitEdit();
        } else if (ev.key === "Escape" && !sess.avoidBusy) {
          ev.preventDefault();
          cancel();
        }
      });
      const td = document.createElement("td");
      td.appendChild(input);
      tr.appendChild(td);
    }
    const td = _tlEl("td", "av-acts");
    const save = _tlBtn("btn btn-sm btn-primary", "Lưu");
    save.id = "ave-save";
    save.disabled = sess.avoidBusy;
    save.addEventListener("click", submitEdit);
    const stop = _tlBtn("btn btn-sm", "Thôi");
    stop.disabled = sess.avoidBusy;
    stop.addEventListener("click", cancel);
    td.append(save, stop);
    tr.appendChild(td);
    return tr;
  };

  // Tên cột hay tên ô kèm nút "i"; có bảng thì nút "i" ở đầu cột, chưa có thì ở ô thêm.
  const columns = [
    ["avoid_text", "Tránh", "av_a", "av-a", "Ví dụ: khẽ cười"],
    ["prefer_text", "Dùng thay", "av_b", "av-b", "Không bắt buộc"],
    ["note", "Ghi chú", "av_n", "av-n", "Không bắt buộc"],
  ];

  const buildTable = () => {
    const wrap = _tlEl("div", "tbl-wrap");
    const table = _tlEl("table", "tbl av-tbl");
    const headRow = document.createElement("tr");
    for (const [, label, infoKey] of columns) {
      const th = _tlEl("th", "", `${label} `);
      th.appendChild(_tlInfoBtn(infoKey, label));
      headRow.appendChild(th);
    }
    const thAct = document.createElement("th");
    thAct.appendChild(_tlEl("span", "sr", "Việc"));
    headRow.appendChild(thAct);
    const thead = document.createElement("thead");
    thead.appendChild(headRow);
    const tbody = document.createElement("tbody");
    for (const pair of pairs) {
      if (sess.avoidEdit && sess.avoidEdit.id === pair.id) {
        tbody.appendChild(buildEditRow());
        continue;
      }
      const tr = document.createElement("tr");
      const prefer = pair.prefer_text
        ? _tlEl("td", "", pair.prefer_text)
        : _tlEl("td", "muted", _tlMsg("av_prefer_auto").title);
      const td = _tlEl("td", "av-acts");
      const addAction = (id, label, onClick) => {
        const btn = _tlBtn("link", label);
        btn.id = `${id}-${pair.id}`;
        btn.setAttribute("aria-label", `${label} cặp ${pair.avoid_text}`);
        btn.disabled = sess.avoidBusy;
        btn.addEventListener("click", onClick);
        td.appendChild(btn);
      };
      addAction("av-edit", "Sửa", () => openEdit(pair.id));
      addAction("av-del", "Bỏ", () => removePair(pair));
      tr.append(_tlEl("td", "", pair.avoid_text), prefer, _tlEl("td", "small", pair.note || ""), td);
      tbody.appendChild(tr);
    }
    table.append(thead, tbody);
    wrap.appendChild(table);
    return wrap;
  };

  const buildAddForm = () => {
    if (pairs.length >= _MAX_AVOID_PAIRS) return _tlEl("p", "note-s av-full", _tlMsg("av_full").title);
    const el = _tlEl("form", "add-pair");
    el.appendChild(_tlEl("h3", "", "Thêm cặp"));
    for (const [key, label, infoKey, id, placeholder] of columns) {
      const field = _tlEl("div", "field");
      let name = null;
      if (pairs.length === 0) {
        name = ctx.buildFieldName(label, infoKey, id);
      } else {
        name = _tlEl("label", "f-label", label);
        name.setAttribute("for", id);
      }
      const input = _tlEl("input", "input");
      input.id = id;
      input.placeholder = placeholder;
      input.value = form[key];
      input.addEventListener("input", () => {
        form[key] = input.value;
      });
      field.append(name, input);
      el.appendChild(field);
    }
    const btn = _tlBtn("btn", "Thêm", "i-plus");
    btn.type = "submit";
    btn.id = "av-add";
    btn.disabled = sess.avoidBusy;
    el.appendChild(btn);
    el.addEventListener("submit", (ev) => {
      ev.preventDefault();
      submitAdd();
    });
    return el;
  };

  const renderBody = () => {
    ctx.resetScopeTags();
    if (failed) {
      bodySlot.replaceChildren(
        _tlLoadError("av_load_failed", () => {
          failed = false;
          renderBody();
          load();
        })
      );
      return;
    }
    if (!pairs) {
      bodySlot.replaceChildren(_uiRenderSkeleton(3));
      return;
    }
    const empty = _tlMsg("av_empty");
    const isFull = pairs.length >= _MAX_AVOID_PAIRS;
    const nodes = [
      pairs.length > 0
        ? buildTable()
        : _uiRenderEmpty({ title: empty.title, body: empty.body }),
    ];
    if (errorText) nodes.push(_uiRenderMessage({ kind: "err", title: errorText }));
    nodes.push(buildAddForm());
    const section = ctx.buildSection("Danh sách tránh", "av_page", nodes);
    section
      .querySelector(".set-sec-h")
      .appendChild(_tlEl("span", `tag${isFull ? " warn" : ""}`, _tlMsg("av_count", { k: pairs.length }).title));
    bodySlot.replaceChildren(section);
  };

  const buildNextBar = () => {
    if (!pairs) return null;
    return _uiRenderNextBar({
      screenKey: "avoid",
      state: { full: pairs.length >= _MAX_AVOID_PAIRS, empty: pairs.length === 0, nothing: true },
      params: { k: pairs.length },
    });
  };

  load();
  return { renderBody, buildNextBar };
}
