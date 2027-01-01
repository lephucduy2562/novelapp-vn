/* ==========================================================================
   book_setup_world.js — Màn Thiết lập sách, phần Thế giới và phần Nhân vật (xưng hô, hồ sơ).
   Dùng các hàm _bs… chung của book_setup.js.
   ========================================================================== */

// Đúng thứ tự VALID_SETTING_GROUPS của app/world/setting_draft.py.
const _BOOK_SETUP_GROUPS = [
  ["power", "Sức mạnh và khả năng đặc biệt"],
  ["place", "Nơi chốn"],
  ["faction", "Thế lực"],
  ["history", "Chuyện đã qua"],
  ["society", "Luật lệ và đời sống"],
  ["item", "Vật phẩm"],
  ["other", "Thông tin khác"],
];
const _BOOK_SETUP_POWER_MODES = [
  ["none", "Không có"],
  ["soft", "Có, không xếp bậc"],
  ["ranked", "Có thang bậc"],
];
const _BOOK_SETUP_SOURCES = {
  author: "ý của bạn",
  direction: "từ hướng truyện",
  ai: "AI thêm",
  memory: "AI nhớ lại",
};
const _BOOK_SETUP_CONTEXT_NAMES = [
  ["cultural_sphere", "Con người và nếp sống"],
  ["temporal_era", "Thời"],
  ["world_rule_mode", "Sức mạnh khác thường"],
  ["story_elements", "Điều đặc biệt"],
];
const _BOOK_SETUP_GENDERS = { female: "nữ", male: "nam", other: "khác" };
const _BOOK_SETUP_RELATION_HINTS = [
  "mẹ", "bố", "anh trai", "chị gái", "em trai", "em gái", "em họ", "dì", "cậu", "chú", "cô", "bác",
  "bà ngoại", "bạn thân", "người yêu", "đồng nghiệp", "hàng xóm", "thầy", "kẻ thù",
];
const _BOOK_SETUP_THIN_CARD = "thin";

/** Một khối của bốn phần sau: tên khối, nút giải thích, rồi nội dung nằm thẳng trên giấy. */
function _bsBlock(title, infoKey, headExtra = []) {
  const block = _bsEl("section", "bs-block");
  const head = _bsEl("div", "bs-h");
  head.appendChild(_bsEl("h2", "", title));
  if (infoKey) head.appendChild(_uiCreateInfoButton(infoKey, title));
  head.append(...headExtra);
  block.appendChild(head);
  return block;
}

function _bsLinks(...links) {
  const acts = _bsEl("div", "acts");
  acts.append(...links);
  return acts;
}

/** Lời báo có vài đường đi tiếp ngay bên dưới. */
function _bsNote(message, ...links) {
  const box = _uiRenderMessage({ kind: "warn", title: message.title, body: message.body });
  if (links.length > 0) box.querySelector(".msg-body").appendChild(_bsLinks(...links));
  return box;
}

function _bsLabelled(label, id, control, infoKey = null) {
  const field = _bsEl("div", "field");
  const row = _bsEl("div", "f-label");
  const labelEl = _bsEl("label", "", label);
  labelEl.htmlFor = id;
  row.appendChild(labelEl);
  if (infoKey) row.appendChild(_uiCreateInfoButton(infoKey, label));
  field.append(row, control);
  return field;
}

function _bsInput(id, value, { tag = "input", placeholder = "" } = {}) {
  const input = _bsEl(tag, tag === "textarea" ? "textarea autogrow" : "input");
  input.id = id;
  input.value = value;
  input.placeholder = placeholder;
  input.setAttribute("spellcheck", "false");
  if (tag === "textarea") input.addEventListener("input", () => _uiAutoGrowTextarea(input));
  return input;
}

function _bsCheckbox(id, checked, label) {
  const input = _bsEl("input");
  input.type = "checkbox";
  input.id = id;
  input.checked = checked;
  if (label) input.setAttribute("aria-label", label);
  return input;
}

/** Nhớ chữ đang gõ trong ô sửa còn mở; gọi hàm trả về sau khi vẽ lại để điền chữ ấy vào ô mới. */
function _bsKeepTyped(...ids) {
  const kept = ids
    .map((id) => document.getElementById(id))
    .filter(Boolean)
    .map(({ id, value, checked }) => ({ id, value, checked }));
  return () =>
    kept.forEach(({ id, ...typed }) => Object.assign(document.getElementById(id), typed));
}

/** Vẽ lại mà giữ chỗ đang bấm đứng yên trên màn hình. */
function _bsRedrawInPlace(root, draw, anchor, focusId) {
  const top = anchor.getBoundingClientRect().top;
  draw();
  root.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea);
  const target = document.getElementById(focusId);
  if (!target) return;
  target.focus({ preventScroll: true });
  window.scrollBy({ top: target.getBoundingClientRect().top - top, behavior: "instant" });
}

/* ---------------------------------------------------------------- Thế giới */

/** Phần Thế giới: đọc lướt gợi ý của AI, bỏ hay sửa từng mục rồi nhận một lần. */
function _bsBuildWorldPart(ctx) {
  const { setup, onChange, runAi, goTo, patch, post, setFoot } = ctx;
  const root = _bsEl("div");
  const backButton = () =>
    _bsIconButton("btn", "Về ba hướng truyện", "i-left", () => goTo("direction"));
  if (!setup.world_draft) {
    const empty = _uiGetMessage("bs_world_none");
    root.appendChild(
      _uiRenderEmpty({
        picture: "hall",
        title: _uiGetMessage("bs_world_skipped").title,
        body: empty.title,
        buttonLabel: empty.button,
        onButton: () => runAi("setting_suggest"),
      })
    );
    setFoot(
      backButton(),
      _bsIconButton("btn btn-primary", "Tiếp: nhân vật", "i-arrow", () => goTo("character"), {
        iconAfter: true,
      })
    );
    return {
      root,
      payload: () => ({}),
      onAttached: () => {},
      next: () => ({ id: "world_none" }),
    };
  }

  const draft = _bsCopy(setup.world_draft);
  const { power, items } = draft;
  const isDone = draft.is_accepted;
  let isOld = setup.stale_steps.includes("world");
  let isPowerTouched = false;
  const touched = new Set();
  const openRows = new Set();
  _uiKeepOneOpen(root);
  // Mục đang mở ô sửa: id của mục, hoặc "power" cho câu về sức mạnh.
  let editing = null;
  // Mục có ô sửa đang hiện trên màn, để vẽ lại phần khác thì giữ chữ đã gõ trong ô.
  let shownEdit = null;

  // Đã bấm nút nhận chung rồi thì mục nào tích thêm cũng vào sách luôn.
  const isInBook = (x) => x.status === "accepted" || (isDone && x.status === "picked");
  const isTaken = (x) => x.status === "accepted" || x.status === "picked";
  const isPowerItem = (x) => x.group === "power" && isTaken(x);
  const itemName = (x) => x.title || x.content.slice(0, 60);
  const goLabel = () => {
    const count = items.filter((x) => x.status === "picked").length;
    if (isDone) return "Tiếp: nhân vật";
    return count ? `Nhận ${count} mục, sang nhân vật` : "Không lấy mục nào, sang nhân vật";
  };
  const redrawAt = (anchor, focusId) => _bsRedrawInPlace(root, draw, anchor, focusId);
  const setItem = (x, changes) => {
    Object.assign(x, changes);
    touched.add(x.id);
    onChange();
  };
  const setPower = (changes) => {
    Object.assign(power, changes);
    isPowerTouched = true;
    onChange();
  };

  /* ---- Ô sửa ---- */
  const field = (id) => document.getElementById(id);
  const readEdit = () => {
    const text = field("bs-w-text").value.trim();
    if (editing === "power") return { text, before: power.fact };
    const x = items.find((item) => item.id === editing);
    const titleInput = field("bs-w-title");
    const title = titleInput ? titleInput.value.trim() || x.title : x.title;
    return { x, text, title, before: x.content, titleBefore: x.title };
  };
  /** Ghi ô đang sửa; trả false khi ô nội dung trống. */
  const commitEdit = () => {
    if (editing === null) return true;
    const { x, text, title, before, titleBefore } = readEdit();
    if (!text) return false;
    editing = null;
    if (!x) {
      if (text !== before) setPower({ fact: text });
    } else if (text !== before || title !== titleBefore) {
      // Đã bỏ công sửa thì mục ấy được lấy.
      setItem(x, { title, content: text, is_edited: true, status: isInBook(x) ? x.status : "picked" });
    }
    return true;
  };
  const buildEdit = (key, title, text, textLabel) => {
    const box = _bsEl("div", "bs-w-edit");
    if (title !== null) {
      box.appendChild(_bsLabelled("Tên mục", "bs-w-title", _bsInput("bs-w-title", title)));
    }
    box.appendChild(
      _bsLabelled(textLabel, "bs-w-text", _bsInput("bs-w-text", text, { tag: "textarea" }))
    );
    const close = (btn) => redrawAt(btn, `bs-w-edit-${key}`);
    box.appendChild(
      _bsLinks(
        _bsIconButton("btn btn-sm", "Lưu", "i-check", (btn) => {
          if (commitEdit()) close(btn);
          else showToast(_uiGetMessage(key === "power" ? "bs_power_blank" : "bs_item_blank").title);
        }),
        _bsButton("btn btn-sm btn-quiet", "Thôi", (btn) => {
          editing = null;
          close(btn);
        })
      )
    );
    return box;
  };
  const buildEditLink = (key, name) => {
    const link = _bsButton("link", "Sửa", (btn) => {
      // Đang sửa dở mục khác thì giữ chữ của mục ấy trước.
      if (!commitEdit()) editing = null;
      editing = key;
      redrawAt(btn, "bs-w-text");
    });
    link.id = `bs-w-edit-${key}`;
    link.setAttribute("aria-label", `Sửa: ${name}`);
    return link;
  };

  /* ---- Một mục ---- */
  const buildSource = (x) => {
    const isMine = x.is_edited || x.source === "author";
    return _bsEl(
      "span",
      `bs-w-src${isMine ? " you" : ""}`,
      x.is_edited ? "bạn đã sửa" : _BOOK_SETUP_SOURCES[x.source]
    );
  };
  /** needsCheck: mục AI nhớ lại, có nút Nhận và Bỏ thay cho ô tích. */
  const buildItem = (x, needsCheck) => {
    const name = itemName(x);
    const li = _bsEl("li", `bs-w-i${x.status === "dropped" ? " off" : ""}`);
    if (!needsCheck) {
      if (isInBook(x)) li.appendChild(_uiCreateIcon("i-check", "ic"));
      else if (isDone) li.appendChild(_bsEl("span"));
      else {
        const box = _bsCheckbox(`bs-w-pick-${x.id}`, x.status === "picked", `Lấy mục: ${name}`);
        box.addEventListener("change", () => {
          setItem(x, { status: box.checked ? "picked" : "dropped" });
          redrawAt(box, box.id);
        });
        li.appendChild(box);
      }
    }
    const main = _bsEl("div", "bs-w-m");
    const right = needsCheck ? [] : [buildSource(x)];
    if (editing === x.id) {
      const isFact = x.group === "fact";
      main.appendChild(
        buildEdit(x.id, isFact ? null : x.title, x.content, isFact ? "Điều luôn đúng" : "Nội dung")
      );
    } else if (x.group === "fact") {
      const line = _bsEl("div", "bs-w-f");
      const side = _bsEl("span", "r");
      side.append(...right, buildEditLink(x.id, name));
      line.append(_bsEl("p", "", x.content), side);
      main.appendChild(line);
    } else {
      const inner = _bsEl("div");
      inner.append(_bsEl("p", "bs-w-x", x.content), _bsLinks(buildEditLink(x.id, name)));
      const row = _uiRenderCollapsible({
        title: x.title,
        summary: x.content,
        bodyNode: inner,
        open: openRows.has(x.id),
        onToggle: (isOpen) => (isOpen ? openRows.add(x.id) : openRows.delete(x.id)),
      });
      row.querySelector(".srow-r").append(...right);
      main.appendChild(row);
    }
    li.appendChild(main);
    if (editing !== x.id && (needsCheck || (isDone && !isInBook(x)))) {
      li.classList.add("has-do");
      li.appendChild(buildDecision(x, name));
    }
    return li;
  };
  const buildDecision = (x, name) => {
    const box = _bsEl("div", "bs-w-do");
    const add = (action, label, className, status) => {
      const btn = _bsButton(className, label, () => {
        setItem(x, { status });
        redrawAt(btn, `bs-w-${status === "waiting" ? "yes" : "unset"}-${x.id}`);
      });
      btn.id = `bs-w-${action}-${x.id}`;
      btn.setAttribute("aria-label", `${label}: ${name}`);
      box.appendChild(btn);
    };
    if (x.status === "waiting" || (isDone && x.source !== "memory")) {
      add("yes", "Nhận", "btn btn-sm", "picked");
      if (x.status === "waiting") add("no", "Bỏ", "btn btn-sm btn-quiet", "dropped");
    } else {
      const isYes = x.status === "picked";
      const tag = _bsEl("span", `tag${isYes ? " ok" : ""}`);
      if (isYes) tag.appendChild(_uiCreateIcon("i-check", "ic ic-sm"));
      tag.appendChild(document.createTextNode(isYes ? "Sẽ nhận" : "Đã bỏ"));
      box.appendChild(tag);
      add("unset", "Xem lại", "btn btn-sm btn-quiet", "waiting");
    }
    return box;
  };
  const buildItems = (list, needsCheck = false) => {
    const ul = _bsEl("ul", "bs-w-list");
    ul.append(...list.map((x) => buildItem(x, needsCheck)));
    return ul;
  };

  /* ---- Các khối ---- */
  const redo = async () => {
    const edited = items.filter((x) => !isInBook(x) && x.is_edited).length;
    if (edited > 0) {
      const ask = _uiGetMessage("bs_world_redo_ask", { n: edited });
      const isSure = await _uiConfirm({
        title: ask.title,
        body: ask.body,
        confirmLabel: ask.button,
        cancelLabel: "Thôi",
      });
      if (!isSure) return;
    }
    runAi("setting_suggest");
  };
  const keep = async () => {
    if (!(await patch({ keep_step: "world" }))) return;
    isOld = false;
    draw();
  };
  const buildSummary = () => {
    const block = _bsBlock(
      "Thế giới của truyện",
      null,
      isDone
        ? []
        : [
            _bsEl("span", "spacer"),
            _bsIconButton("btn btn-sm btn-quiet", "Gợi ý lại", "i-refresh", redo),
          ]
    );
    block.appendChild(_bsEl("p", "bs-w-sum", draft.summary));
    const texts = _BOOK_SETUP_CONTEXT_NAMES.map(([key, name]) => ({
      name,
      text: _worldSettingAnswerText(key, draft[key]),
      isMine: setup.setting_choice_json[key] !== null,
    }));
    const inner = _bsEl("div");
    const list = _bsEl("ul", "bs-w-pick");
    for (const { name, text, isMine } of texts) {
      const li = _bsEl("li");
      li.append(
        _bsEl("span", "muted", `${name}:`),
        _bsEl("b", "", text),
        _bsEl("span", "bs-w-src", isMine ? "bạn chọn" : "AI gợi ý")
      );
      list.appendChild(li);
    }
    inner.append(
      list,
      _bsLinks(_bsButton("link", "Đổi ở phần Ý tưởng", () => goTo("idea", "context")))
    );
    const rows = _bsEl("div", "srows");
    rows.appendChild(
      _uiRenderCollapsible({
        title: "Bối cảnh",
        summary: texts
          .map(({ text }, i) => (i === 3 && draft.story_elements.length === 0 ? "không có điều đặc biệt" : text))
          .join(" · "),
        bodyNode: inner,
        open: openRows.has("context"),
        onToggle: (isOpen) => (isOpen ? openRows.add("context") : openRows.delete("context")),
      })
    );
    block.appendChild(rows);
    return block;
  };
  const setMode = (mode, btn) => {
    if (mode === power.mode) return;
    if (editing === "power") editing = null;
    const fact =
      mode === power.suggested_mode
        ? power.suggested_fact
        : _uiGetMessage(`bs_power_fact_${mode}`).title;
    setPower({ mode, fact });
    redrawAt(btn, btn.id);
  };
  const buildModeNote = () => {
    const count = items.filter(isPowerItem).length;
    if (power.mode === power.items_mode || (power.mode === "none" && count === 0)) return null;
    const inBook = items.filter((x) => isPowerItem(x) && isInBook(x)).length;
    const settle = (btn) => {
      setPower({ items_mode: power.mode });
      redrawAt(btn, `bs-w-mode-${power.mode}`);
    };
    const links = [];
    if (power.mode !== "none") {
      links.push(
        _bsButton("link", count ? "Gợi ý lại phần sức mạnh" : "Nhờ AI gợi ý phần sức mạnh", () =>
          runAi("setting_suggest", { power_only: true })
        )
      );
    } else if (count > inBook) {
      links.push(
        _bsButton("link", "Bỏ các mục ấy", (btn) => {
          for (const x of items) {
            if (isPowerItem(x) && !isInBook(x)) setItem(x, { status: "dropped" });
          }
          showToast(_uiGetMessage("bs_power_dropped").title);
          settle(btn);
        })
      );
    }
    links.push(_bsButton("link", count ? "Giữ các mục ấy" : "Không cần", settle));
    const key = !count ? "bs_power_none" : inBook ? "bs_power_old_kept" : "bs_power_old";
    return _bsNote({ body: _uiGetMessage(key, { n: inBook || count }).title }, ...links);
  };
  const buildPower = () => {
    const block = _bsBlock("Có ai có sức mạnh khác thường không?", "cb_pow");
    const body = _bsEl("div", "bs-w-pow");
    block.appendChild(body);
    const seg = _bsEl("div", "seg");
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Mức sức mạnh");
    for (const [mode, label] of _BOOK_SETUP_POWER_MODES) {
      const btn = _bsButton("", label, () => setMode(mode, btn));
      btn.id = `bs-w-mode-${mode}`;
      btn.setAttribute("aria-pressed", mode === power.mode ? "true" : "false");
      seg.appendChild(btn);
    }
    const segRow = _bsEl("div");
    segRow.appendChild(seg);
    body.appendChild(segRow);
    if (power.mode === power.suggested_mode) body.appendChild(_bsEl("p", "muted", power.reason));
    const note = buildModeNote();
    if (note) body.appendChild(note);
    if (editing === "power") {
      body.appendChild(buildEdit("power", null, power.fact, "Câu ghi vào điều luôn đúng"));
    } else {
      const line = _bsEl("p");
      line.append(
        _bsEl("b", "", "AI sẽ luôn nhớ:"),
        document.createTextNode(` ${power.fact} `),
        buildEditLink("power", "câu AI sẽ luôn nhớ")
      );
      body.appendChild(line);
    }
    return block;
  };
  const buildCheck = (list) => {
    const waiting = list.filter((x) => x.status === "waiting").length;
    const block = _bsBlock("AI nhớ lại, cần bạn kiểm tra", "cb_chk", [
      _bsEl("small", "", waiting ? `còn ${waiting} mục` : "đã xem hết"),
    ]);
    block.classList.add("bs-w-chk");
    block.append(
      _bsEl("p", "small", _uiGetMessage("bs_world_check").title),
      buildItems(list, true)
    );
    return block;
  };

  const draw = () => {
    const needsCheck = items.filter((x) => x.source === "memory" && !isInBook(x));
    const rest = items.filter((x) => !needsCheck.includes(x));
    const putBackTyped =
      editing !== null && editing === shownEdit
        ? _bsKeepTyped("bs-w-title", "bs-w-text")
        : () => {};
    root.replaceChildren();
    if (isOld) {
      root.appendChild(
        _bsNote(
          _uiGetMessage("bs_world_old"),
          _bsButton("link", "Gợi ý lại theo ý mới", redo),
          _bsButton("link", "Giữ nguyên các mục này", keep)
        )
      );
    }
    const top = _bsEl("div", "bs-w-top");
    top.append(buildSummary(), buildPower());
    root.appendChild(top);
    if (needsCheck.length > 0) root.appendChild(buildCheck(needsCheck));
    const facts = rest.filter((x) => x.group === "fact");
    if (facts.length > 0) {
      const block = _bsBlock("Điều luôn đúng", "cb_fact");
      block.appendChild(buildItems(facts));
      root.appendChild(block);
    }
    if (rest.length > facts.length) {
      const block = _bsBlock("Nơi chốn, luật lệ, đồ vật", "cb_lore");
      block.appendChild(_bsEl("p", "small", "AI chỉ lấy mục nào ra khi cảnh cần tới."));
      for (const [group, label] of _BOOK_SETUP_GROUPS) {
        const list = rest.filter((x) => x.group === group);
        if (list.length === 0) continue;
        const name = _bsEl("h3", "bs-w-g", label);
        name.append(document.createTextNode(" "), _bsEl("small", "", `${list.length} mục`));
        block.append(name, buildItems(list));
      }
      root.appendChild(block);
    }
    putBackTyped();
    shownEdit = editing;
    const goBtn = _bsIconButton(
      "btn btn-primary",
      goLabel(),
      "i-arrow",
      async () => {
        if (!commitEdit()) {
          showToast(_uiGetMessage("bs_item_blank").title);
          return;
        }
        if (isDone || (await post("accept_world"))) goTo("character");
      },
      { iconAfter: true }
    );
    const skipBtn = _bsButton("btn btn-quiet", "Bỏ qua phần này", async () => {
      if (await patch({ current_step: "character" })) goTo("character");
    });
    setFoot(backButton(), ...(isDone ? [] : [skipBtn]), goBtn);
  };
  draw();

  return {
    root,
    payload: () => ({
      world: {
        ...(isPowerTouched && {
          power: { mode: power.mode, fact: power.fact, items_mode: power.items_mode },
        }),
        items: items
          .filter((x) => touched.has(x.id))
          .map(({ id, status, title, content }) => ({ id, status, title, content })),
      },
    }),
    onAttached: () => {},
    // Rời màn khi ô sửa còn mở thì giữ chữ đã gõ; ô để trống thì coi như thôi.
    commitEdit: async () => {
      if (editing !== null && commitEdit()) draw();
      return true;
    },
    isEditing: () => {
      if (editing === null) return false;
      const { text, title, before, titleBefore } = readEdit();
      return text !== before || title !== titleBefore;
    },
    next: () => ({ id: isDone ? "world_done" : "world_new" }),
  };
}

/* ------------------------------------------------- Nhân vật, hồ sơ, xưng hô */

/**
 * Hồ sơ nằm ngay dưới tên từng người đã nhận: AI viết tại chỗ, không khóa cả màn.
 * Mỗi người một ô giữ nguyên suốt lúc mở màn; vẽ lại hồ sơ không đụng tới danh sách người hay xưng hô.
 */
function _bsBuildProfiles({ setup, getSetup, reload, post, isStale, getPeople }) {
  const slots = new Map();
  // Lượt màn này vừa gọi ({ role, character_id, started_at }); lượt gọi từ trước thì đọc ở ai_run.
  let ownRun = null;
  let clock = null;
  const opened = new Set();
  // Người đã chọn hồ sơ thì hồ sơ thu còn một dòng; ở đây là những người đang mở ra xem.
  const unfolded = new Set();
  const unfoldOnly = (id) => {
    unfolded.clear();
    unfolded.add(id);
  };
  const routedPicks = new Map();
  let isWatching = false;

  const findRun = () => {
    const { ai_run: run } = getSetup();
    return ownRun || (run && run.role === "card_suggest" ? run : null);
  };
  const findError = (id) => {
    const { ai_error: error } = getSetup();
    return error && error.role === "card_suggest" && error.character_id === id ? error : null;
  };
  const watch = () => {
    if (isWatching) return;
    isWatching = true;
    let seconds = 0;
    const tick = async () => {
      if (isStale() || !findRun()) {
        isWatching = false;
        return;
      }
      if (clock) clock.textContent = `Đã chạy ${_uiFormatElapsedVi(findRun().started_at)}`;
      seconds += 1;
      if (!ownRun && seconds % 2 === 0) {
        await reload();
        if (!isStale() && !findRun()) draw();
      }
      setTimeout(tick, 1000);
    };
    setTimeout(tick, 1000);
  };
  const run = async (characterId) => {
    // Lượt chia chặng của Kế hoạch mở đầu cũng giữ chỗ; có thể nó vừa xong nên đọc lại trước.
    if (!findRun() && getSetup().ai_run) await reload();
    const busy = findRun() || getSetup().ai_run;
    if (busy) {
      showToast(_bsBusyText(busy));
      return;
    }
    const started = {
      role: "card_suggest",
      character_id: characterId,
      started_at: new Date().toISOString(),
    };
    ownRun = started;
    routedPicks.delete(characterId);
    unfoldOnly(characterId);
    draw();
    watch();
    const call = callApi(`/api/books/${setup.book_id}/book_setup/card_suggest`, {
      method: "POST",
      body: { character_id: characterId },
      silentError: true,
    });
    _shTrackSetupRun(setup.book_id, "card", call);
    // Lỗi được máy chủ giữ ở ai_error, đọc lại là có.
    await call.catch(() => {});
    await reload();
    if (ownRun === started) ownRun = null;
    if (!isStale()) draw();
  };
  const stop = async (btn) => {
    btn.disabled = true;
    _shMarkRunStopping(setup.book_id);
    if (!(await post("stop_ai"))) {
      btn.disabled = false;
      return;
    }
    const stopped = findRun();
    ownRun = null;
    showToast(_uiGetMessage("bs_stopped").title);
    await reload();
    if (isStale()) return;
    draw();
    // Nút Dừng bị khóa lúc chờ nên con trỏ đã rơi mất.
    if (stopped) _uiRestoreFocus(firstControl(slotOf(stopped.character_id)));
  };

  const buildRunning = (body, id) => {
    body.appendChild(_bsEl("p", "small", _uiGetMessage("bs_card_running").title));
    const pill = _bsEl("div", "run-pill is-running");
    const dot = _bsEl("span", "run-dot");
    dot.setAttribute("aria-hidden", "true");
    clock = _bsEl("span", "", `Đã chạy ${_uiFormatElapsedVi(findRun().started_at)}`);
    const stopBtn = _bsIconButton("btn btn-sm", "Dừng", "i-stop", stop);
    stopBtn.id = `bs-h-stop-${id}`;
    pill.append(dot, clock, stopBtn);
    const bone = _bsEl("div", "skel");
    bone.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 3; i += 1) bone.appendChild(_bsEl("i"));
    body.append(pill, bone);
  };

  const buildOptions = (body, person, card) => {
    const id = person.character_id;
    const allRouted = card.routed.map((item) => item.index);
    if (!routedPicks.has(id)) {
      routedPicks.set(id, new Set(typeof card.pick === "number" ? card.routed_indexes : allRouted));
    }
    const routed = routedPicks.get(id);
    const send = async (pick, control) => {
      const isSaved = await post("choose_card", {
        character_id: id,
        pick,
        routed_indexes:
          pick === _BOOK_SETUP_THIN_CARD ? [] : [...routed].sort((a, b) => a - b),
      });
      if (isSaved) unfoldOnly(id);
      if (!isStale()) draw();
      return isSaved;
    };
    body.appendChild(_bsEl("p", "small", _uiGetMessage("bs_card_pick").title));
    const group = _bsEl("div", "bs-h-list");
    group.setAttribute("role", "radiogroup");
    group.setAttribute("aria-label", `Hồ sơ của ${person.name}`);
    const addOption = (pick, text, fields) => {
      const isOn = card.pick === pick;
      const box = _bsEl("div", `bs-h-o${isOn ? " on" : ""}`);
      const label = _bsEl("label");
      const radio = _bsEl("input");
      radio.type = "radio";
      radio.name = `bs-h-${id}`;
      radio.id = `bs-h-${id}-${pick}`;
      radio.checked = isOn;
      radio.addEventListener("change", () => send(pick, radio));
      label.append(radio, _bsEl("span", "", text));
      box.appendChild(label);
      if (fields) {
        const key = `${id}-${pick}`;
        const isOpen = opened.has(key);
        const link = _bsButton("link", isOpen ? "Thu lại" : "Đọc hồ sơ này", () => {
          if (isOpen) opened.delete(key);
          else {
            opened.clear();
            opened.add(key);
          }
          draw();
        });
        link.id = `bs-h-read-${key}`;
        link.setAttribute("aria-expanded", isOpen ? "true" : "false");
        box.appendChild(link);
        if (isOpen) {
          const sheet = _bsEl("div", "bs-h-b");
          for (const { label: name, text: value } of fields) {
            const part = _bsEl("div");
            part.append(
              _bsEl("span", "label-sm", name),
              _bsEl("p", value ? "" : "muted", value || _uiGetMessage("bs_card_blank").title)
            );
            sheet.appendChild(part);
          }
          box.appendChild(sheet);
        }
      }
      group.appendChild(box);
    };
    card.options.forEach((option, i) => addOption(i, option.summary, option.fields));
    addOption(_BOOK_SETUP_THIN_CARD, _uiGetMessage("bs_card_thin").title, null);
    body.appendChild(group);
    if (typeof card.pick !== "number") return;
    if (card.routed.length > 0) {
      const more = _bsEl("div", "bs-h-more");
      more.appendChild(_bsEl("p", "small", _uiGetMessage("bs_card_split").title));
      const list = _bsEl("ul", "bs-w-list");
      for (const item of card.routed) {
        const li = _bsEl("li", `bs-w-i${routed.has(item.index) ? "" : " off"}`);
        const box = _bsCheckbox(
          `bs-h-${id}-part-${item.index}`,
          routed.has(item.index),
          `Lấy: ${item.text}`
        );
        box.addEventListener("change", async () => {
          const isOn = box.checked;
          if (isOn) routed.add(item.index);
          else routed.delete(item.index);
          if (!(await send(card.pick, box))) {
            if (isOn) routed.delete(item.index);
            else routed.add(item.index);
            if (!isStale()) draw();
          }
        });
        const line = _bsEl("div", "bs-w-f");
        const text = _bsEl("p");
        text.append(
          _bsEl("b", "", item.kind === "state" ? "Lúc này:" : "Đang muốn:"),
          document.createTextNode(` ${item.text}`)
        );
        line.appendChild(text);
        li.append(box, line);
        list.appendChild(li);
      }
      more.appendChild(list);
      body.appendChild(more);
    }
    if (card.other_routed_count > 0) {
      body.appendChild(
        _bsEl(
          "p",
          "small bs-h-other",
          _uiGetMessage("bs_card_other", { n: card.other_routed_count, name: person.name }).title
        )
      );
    }
  };

  const buildFoldLink = (person, textKey, isOpen) => {
    const id = person.character_id;
    const link = _bsButton("link", _uiGetMessage(textKey).title, () => {
      if (isOpen) unfolded.delete(id);
      else unfoldOnly(id);
      draw();
      show(id);
    });
    link.id = `bs-h-${isOpen ? "fold" : "open"}-${id}`;
    link.setAttribute("aria-expanded", isOpen ? "true" : "false");
    link.setAttribute("aria-label", `${link.textContent}: ${person.name}`);
    return link;
  };
  /** Hồ sơ chưa viết, hoặc đã chọn và thu lại: một dòng dưới tên. */
  const buildLine = (person, card) => {
    const id = person.character_id;
    const line = _bsEl("div", "bs-h-line");
    const text = _bsEl("span");
    if (!card) {
      const ask = _bsButton("link", "Nhờ AI viết hồ sơ", () => run(id));
      ask.id = `bs-h-ask-${id}`;
      ask.setAttribute("aria-label", `Nhờ AI viết hồ sơ của ${person.name}`);
      text.textContent = _uiGetMessage("bs_card_none", { name: person.name }).title;
      line.append(text, ask, _uiCreateInfoButton("cb_prof", `Hồ sơ của ${person.name}`));
      return line;
    }
    text.appendChild(_uiCreateIcon("i-check", "ic ic-sm"));
    if (card.pick === _BOOK_SETUP_THIN_CARD) {
      text.appendChild(document.createTextNode(_uiGetMessage("bs_card_thin").title));
    } else {
      const { summary } = card.options[card.pick];
      text.append(_bsEl("b", "", "Hồ sơ:"), document.createTextNode(` ${summary}`));
    }
    line.append(text, buildFoldLink(person, "bs_card_reopen", false));
    return line;
  };
  const buildProfile = (person) => {
    const id = person.character_id;
    const running = findRun();
    const error = running ? null : findError(id);
    const card = getSetup().cards.find((c) => c.character_id === id);
    const isRunning = Boolean(running && running.character_id === id);
    const isChosen = Boolean(card) && card.pick !== null;
    if (!isRunning && !error && (!card || (isChosen && !unfolded.has(id)))) {
      return buildLine(person, card);
    }
    const box = _bsEl("div", "bs-h-box");
    const head = _bsEl("div", "bs-h");
    head.append(
      _bsEl("h3", "", `Hồ sơ của ${person.name}`),
      _uiCreateInfoButton("cb_prof", `Hồ sơ của ${person.name}`)
    );
    box.appendChild(head);
    if (isRunning) {
      box.setAttribute("aria-busy", "true");
      buildRunning(box, id);
      return box;
    }
    if (error) {
      const failed = _uiGetMessage("bs_card_error", { name: person.name });
      const retry = _bsIconButton("btn btn-sm", "Thử lại", "i-refresh", () => run(id));
      retry.id = `bs-h-again-${id}`;
      box.append(
        _bsBuildAiError(error, "Lượt viết hồ sơ", { title: failed.title, body: failed.body }),
        _bsLinks(retry)
      );
    } else {
      const again = _bsIconButton("btn btn-sm btn-quiet", "Viết lại", "i-refresh", () => run(id));
      again.id = `bs-h-again-${id}`;
      head.append(_bsEl("span", "spacer"), again);
    }
    if (card) buildOptions(box, person, card);
    if (isChosen && !error) box.appendChild(_bsLinks(buildFoldLink(person, "bs_card_fold", true)));
    return box;
  };

  const firstControl = (slot) =>
    slot.querySelector("input:checked") ||
    slot.querySelector("input") ||
    slot.querySelector("button:not(.i-btn)");
  const slotOf = (id) => {
    if (!slots.has(id)) slots.set(id, _bsEl("div", "bs-h-slot"));
    return slots.get(id);
  };
  const draw = () => {
    clock = null;
    const now = document.activeElement;
    const top = now ? now.getBoundingClientRect().top : 0;
    for (const person of getPeople()) {
      const slot = slotOf(person.character_id);
      const focusId = now && slot.contains(now) ? now.id : null;
      slot.replaceChildren(buildProfile(person));
      if (focusId === null) continue;
      // Nút vừa bấm có thể không còn (Dừng, Thử lại…): con trỏ sang chỗ đầu tiên của chính hồ sơ ấy.
      const target = (focusId && document.getElementById(focusId)) || firstControl(slot);
      if (target) target.focus({ preventScroll: true });
    }
    // Hồ sơ dài ra hay ngắn lại ở phía trên thì ô đang gõ vẫn đứng yên trên màn hình.
    if (now && now.isConnected) {
      window.scrollBy({ top: now.getBoundingClientRect().top - top, behavior: "instant" });
    }
    if (findRun()) watch();
  };
  const show = (id) => slotOf(id).closest("li")?.scrollIntoView({ block: "nearest" });
  return { draw, run, slotOf, show };
}

/** Xưng hô: mỗi cặp một dòng, ghi quan hệ thì app đổi cách gọi theo. */
function _bsBuildAddressArea({ getSetup, patch, isStale, getPerson, onRelation }) {
  const area = _bsEl("div");
  _uiKeepOneOpen(area);
  const openRows = new Set();
  let isAllShown = false;
  // Thứ tự gửi giữ đúng thứ tự tác giả sửa.
  let queue = Promise.resolve();

  // Giá trị đang có ở máy chủ của từng ô (theo id ô), để không đè chữ tác giả vừa gõ tiếp.
  const saved = new Map();
  // Chữ chưa lưu được của từng ô, giữ lại khi cả khối vẽ lại.
  const typed = new Map();
  // Cách vẽ lại dòng đang hiện của từng cặp: lượt gửi có thể về sau khi khối đã vẽ lại.
  const shows = new Map();

  const readPairs = () => getSetup().people_draft.pairs;
  const keyOf = (pair) => `${pair.first_character_id}-${pair.second_character_id}`;
  const buildWarning = () => {
    const count = readPairs().filter((p) => p.is_main_pair && p.source === "age").length;
    if (count > 0) {
      const box = _uiRenderMessage({
        kind: "warn",
        body: _uiGetMessage("bs_addr_age", { n: count }).title,
      });
      return box;
    }
    return _bsEl("p", "small", _uiGetMessage("bs_addr_lead").title);
  };
  const warningBox = _bsEl("div", "bs-x-lead");

  const buildRow = (pair) => {
    const key = keyOf(pair);
    const ids = { first_character_id: pair.first_character_id, second_character_id: pair.second_character_id };
    const first = getPerson(pair.first_character_id).name;
    const second = getPerson(pair.second_character_id).name;
    const inner = _bsEl("div", "bs-x-f");
    const relation = _bsInput(`bs-x-${key}-relation`, pair.relation, {
      placeholder: "Ví dụ: chị gái, bạn thân, chủ nợ",
    });
    relation.setAttribute("list", "bs-relations");
    inner.appendChild(_bsLabelled(`${second} là gì của ${first}?`, relation.id, relation));
    const addLine = (side, speaker, listener) => {
      const line = _bsEl("div", "bs-x-l");
      line.setAttribute("role", "group");
      line.setAttribute("aria-label", `${speaker} nói với ${listener}`);
      const who = _bsEl("p");
      who.append(_bsEl("b", "", speaker), document.createTextNode(` nói với ${listener}`));
      line.appendChild(who);
      const inputs = [
        ["self_term", "Tự xưng"],
        ["listener_term", `Gọi ${listener} là`],
      ].map(([term, label]) => {
        const input = _bsInput(`bs-x-${key}-${side}-${term}`, "");
        line.appendChild(_bsLabelled(label, input.id, input));
        return input;
      });
      inner.appendChild(line);
      return inputs;
    };
    const lines = { first: addLine("first", first, second), second: addLine("second", second, first) };
    const hint = _bsEl("p", "small bs-x-half", _uiGetMessage("bs_addr_half").title);
    inner.appendChild(hint);

    const row = _uiRenderCollapsible({
      title: `${first} và ${second}`,
      summary: "",
      bodyNode: inner,
      open: openRows.has(key),
      onToggle: (isOpen) => (isOpen ? openRows.add(key) : openRows.delete(key)),
    });
    row.classList.add("bs-x-r");
    const summary = row.querySelector(".srow-x");
    const source = row.querySelector(".srow-r");
    const inputs = [relation, ...lines.first, ...lines.second];
    for (const input of inputs) saved.set(input.id, input.value);

    const show = (now) => {
      const values = [
        now.relation,
        ...["first", "second"].flatMap((side) =>
          now[side] ? [now[side].self_term, now[side].listener_term] : ["", ""]
        ),
      ];
      inputs.forEach((input, i) => {
        if (input.value === saved.get(input.id)) input.value = values[i];
        saved.set(input.id, values[i]);
      });
      summary.replaceChildren();
      if (!now.first && !now.second) summary.textContent = "chưa đặt";
      else {
        [[first, now.first], [second, now.second]].forEach(([name, terms], i) => {
          if (i > 0) summary.append(document.createTextNode(" · "));
          if (!terms) summary.append(document.createTextNode(`${name}: chưa đặt`));
          else {
            summary.append(
              document.createTextNode(`${name} xưng `),
              _bsEl("b", "", terms.self_term),
              document.createTextNode(", gọi "),
              _bsEl("b", "", terms.listener_term)
            );
          }
        });
      }
      const isGuess = now.source === "age";
      const sourceText = {
        age: "đoán theo tuổi",
        author: "bạn đã sửa",
        relation: `${second} là ${now.relation}`,
      }[now.source];
      source.replaceChildren(_bsEl("span", `bs-w-src${isGuess ? " bs-x-warn" : ""}`, sourceText || ""));
      syncHint();
    };
    const readSide = (side) => {
      const [self, listener] = lines[side].map((input) => input.value.trim());
      if (!self && !listener) return null;
      return self && listener ? { self_term: self, listener_term: listener } : undefined;
    };
    const syncHint = () => {
      hint.hidden = readSide("first") !== undefined && readSide("second") !== undefined;
    };
    const send = (change, onSaved) => {
      queue = queue.then(async () => {
        if (!(await patch({ character_pair: { ...ids, ...change } })) || isStale()) return;
        const now = readPairs().find((p) => keyOf(p) === key);
        if (now) {
          shows.get(key)(now);
          onSaved(now);
        }
        warningBox.replaceChildren(buildWarning());
      });
    };
    relation.addEventListener("change", () => {
      send({ relation: relation.value.trim() }, (now) => {
        if (now.relation && now.source !== "relation") {
          showToast(_uiGetMessage("bs_addr_unsure").title);
        }
        onRelation();
      });
    });
    for (const input of [...lines.first, ...lines.second]) {
      input.addEventListener("input", syncHint);
      input.addEventListener("change", () => {
        const change = { first: readSide("first"), second: readSide("second") };
        // Mới điền một ô thì chờ đủ hai ô rồi mới lưu.
        if (change.first === undefined || change.second === undefined) return;
        send(change, () => {});
      });
    }
    show(pair);
    shows.set(key, show);
    for (const input of inputs) {
      if (typed.has(input.id)) input.value = typed.get(input.id);
      typed.delete(input.id);
    }
    syncHint();
    return row;
  };

  // Bấm nút chỉ hiện hay cất các cặp còn lại; các dòng ở trên và chữ đang gõ dở đứng yên.
  const buildRest = (total) => {
    const box = _bsEl("div", "bs-x-rest");
    const rows = _bsEl("div", "srows");
    const list = _bsEl("div");
    list.append(_bsEl("p", "small", _uiGetMessage("bs_addr_rest").title), rows);
    const syncToggle = () => {
      const unset = readPairs().filter((p) => !p.is_main_pair && !p.first && !p.second).length;
      toggle.textContent = isAllShown
        ? "Thu các cặp còn lại"
        : unset === total
          ? `Xem ${unset} cặp chưa đặt`
          : `Xem ${total} cặp còn lại${unset ? `, ${unset} cặp chưa đặt` : ""}`;
      toggle.setAttribute("aria-expanded", isAllShown ? "true" : "false");
      list.hidden = !isAllShown;
      if (isAllShown && rows.children.length === 0) {
        rows.append(...readPairs().filter((p) => !p.is_main_pair).map(buildRow));
      }
    };
    const toggle = _bsButton("link", "", () => {
      isAllShown = !isAllShown;
      syncToggle();
    });
    toggle.id = "bs-x-all";
    syncToggle();
    box.append(toggle, list);
    return box;
  };
  const draw = () => {
    const pairs = readPairs();
    for (const input of area.querySelectorAll("input")) {
      if (input.value !== saved.get(input.id)) typed.set(input.id, input.value);
    }
    area.replaceChildren();
    if (pairs.length === 0) return;
    const block = _bsBlock("Họ gọi nhau thế nào", "cb_addr");
    warningBox.replaceChildren(buildWarning());
    // Cặp chỉ đoán theo tuổi dễ sai nhất nên đứng trước. Chỉ xếp lúc vẽ, sửa xong thì dòng vẫn đứng yên.
    const isGuess = (p) => p.source === "age";
    const main = pairs.filter((p) => p.is_main_pair);
    const mainRows = _bsEl("div", "srows");
    mainRows.append(
      ...[...main.filter(isGuess), ...main.filter((p) => !isGuess(p))].map(buildRow)
    );
    block.append(warningBox, mainRows);
    if (main.length < pairs.length) block.appendChild(buildRest(pairs.length - main.length));
    area.appendChild(block);
  };
  const findUnsaved = () =>
    [...area.querySelectorAll("input")].find((input) => input.value.trim() !== (saved.get(input.id) || "").trim());
  /** Dùng trước khi rời màn: chờ gửi xong, còn chữ chưa lưu được thì hỏi. Trả false khi tác giả ở lại. */
  const mayLeave = async () => {
    // Đi bằng nút Lùi thì ô đang gõ chưa kịp gửi
    if (area.contains(document.activeElement)) document.activeElement.blur();
    await queue;
    const input = findUnsaved();
    if (!input) return true;
    const row = input.closest(".bs-x-r");
    const pair = row.querySelector(".srow-t").textContent;
    if (await _uiConfirmLeave(_uiGetMessage("bs_addr_leave", { pair }))) {
      for (const left of area.querySelectorAll("input")) left.value = saved.get(left.id);
      return true;
    }
    if (!row.classList.contains("is-open")) row.querySelector(".srow-h").click();
    input.focus();
    return false;
  };
  return { area, draw, mayLeave, isUnsaved: () => Boolean(findUnsaved()) };
}

/** Phần Nhân vật: nhận người vào sách, rồi xem hồ sơ và cách họ gọi nhau. */
function _bsBuildCharacterPart(ctx) {
  const { setup, getSetup, onChange, goTo, patch, post, rebuild, setFoot } = ctx;
  const root = _bsEl("div");
  let draft = _bsCopy(setup.people_draft);
  const isDone = draft.is_accepted;
  let isOld = setup.stale_steps.includes("character");
  // Người đang mở ô sửa: chính đối tượng trong danh sách, hoặc người mới chưa vào danh sách.
  let editing = null;

  const isInBook = (p) => p.character_id !== null;
  const listTaken = () => draft.people.filter((p) => isInBook(p) || p.is_picked);
  const getMain = () => {
    const taken = listTaken();
    return taken.find((p) => p.is_main) || taken[0] || null;
  };
  const getPerson = (characterId) => draft.people.find((p) => p.character_id === characterId);

  const listBox = _bsEl("div");
  const profiles = _bsBuildProfiles({ ...ctx, getPeople: () => draft.people });
  const address = _bsBuildAddressArea({
    ...ctx,
    getPerson,
    onRelation: () => {
      // Quan hệ của cặp với nhân vật chính cũng hiện ở danh sách người.
      if (editing) return;
      draft = _bsCopy(getSetup().people_draft);
      const now = document.activeElement;
      _uiKeepFocus(root, drawList);
      // Hồ sơ dời theo dòng của người ấy nên nút đang đứng vẫn là nút cũ, chỉ mất con trỏ.
      if (root.contains(now)) _uiRestoreFocus(now);
    },
  });

  const describe = (p, main) => {
    let role = "chưa ghi là gì của nhân vật chính";
    if (p === main) role = "nhân vật chính";
    else if (p.is_main) role = "cũng là nhân vật chính";
    else if (p.relation_to_main && main && (isDone || draft.relation_main_id === main.id)) {
      role = `${p.relation_to_main} của ${main.name}`;
    }
    return [p.age === null ? "" : `${p.age} tuổi`, _BOOK_SETUP_GENDERS[p.gender] || "", role]
      .filter(Boolean)
      .join(" · ");
  };

  /* ---- Ô sửa một người ---- */
  const field = (id) => document.getElementById(id);
  /** Đọc các ô; trả { problem } khi chưa lưu được. */
  const readForm = () => {
    const ageText = field("bs-p-age").value.trim();
    const relation = field("bs-p-relation");
    const old = editing;
    const form = {
      ...old,
      name: field("bs-p-name").value.trim(),
      age: ageText ? Number(ageText) : null,
      gender: field("bs-p-gender").value || null,
      about: field("bs-p-about").value.trim(),
      is_main: field("bs-p-main").checked,
    };
    if (relation && relation.value.trim() !== relation.defaultValue) {
      form.relation_to_main = relation.value.trim();
      form.main_to_person = "";
    }
    if (!form.name) return { form, problem: "bs_person_no_name" };
    if (ageText && !/^\d{1,4}$/.test(ageText)) return { form, problem: "bs_person_age" };
    return { form, problem: null };
  };
  const isFormChanged = () => {
    const { form } = readForm();
    return Object.keys(form).some((key) => form[key] !== editing[key]);
  };
  /** Ghi người đang sửa; trả false khi máy chủ không nhận. */
  const saveForm = async (form) => {
    const mainBefore = getMain();
    if (isDone) {
      const { character_id: _id, ...person } = form;
      const isSaved = await patch({
        people: { relation_main_id: draft.relation_main_id, people: [person] },
      });
      if (!isSaved) return false;
      editing = null;
      draft = _bsCopy(getSetup().people_draft);
      return true;
    }
    const index = draft.people.indexOf(editing);
    if (index === -1) draft.people.push(form);
    else draft.people[index] = form;
    editing = null;
    const main = getMain();
    if (main && main.id !== draft.relation_main_id) {
      // Các quan hệ đã ghi tính theo nhân vật chính cũ nên không dùng lại.
      const isSameMain = mainBefore && mainBefore.id === main.id;
      for (const p of draft.people) {
        if (p.id === form.id && isSameMain) continue;
        p.relation_to_main = "";
        p.main_to_person = "";
      }
      draft.relation_main_id = main.id;
    }
    onChange();
    return true;
  };

  const buildForm = (p, main) => {
    const box = _bsEl("div", "bs-p-form");
    const grid = _bsEl("div", "bs-p-grid");
    const age = _bsInput("bs-p-age", p.age === null ? "" : String(p.age));
    age.setAttribute("inputmode", "numeric");
    const gender = _bsEl("select", "input select");
    gender.id = "bs-p-gender";
    for (const [value, label] of [["", "chưa rõ"], ...Object.entries(_BOOK_SETUP_GENDERS)]) {
      const option = _bsEl("option", "", label);
      option.value = value;
      gender.appendChild(option);
    }
    gender.value = p.gender || "";
    grid.append(
      _bsLabelled("Tên", "bs-p-name", _bsInput("bs-p-name", p.name)),
      _bsLabelled("Tuổi", "bs-p-age", age),
      _bsLabelled("Giới tính", "bs-p-gender", gender)
    );
    if (main && p.id !== main.id) {
      const known = isDone || draft.relation_main_id === main.id ? p.relation_to_main : "";
      const relation = _bsInput("bs-p-relation", known, { placeholder: "Ví dụ: chị gái, bạn thân" });
      relation.defaultValue = known;
      relation.setAttribute("list", "bs-relations");
      grid.appendChild(_bsLabelled(`Là gì của ${main.name}?`, relation.id, relation));
    }
    const mainLabel = _bsEl("label", "check");
    mainLabel.append(
      _bsCheckbox("bs-p-main", p.is_main, ""),
      document.createTextNode("Là nhân vật chính")
    );
    box.append(
      grid,
      _bsLabelled(
        "Người này là ai trong truyện?",
        "bs-p-about",
        _bsInput("bs-p-about", p.about, { tag: "textarea" })
      ),
      mainLabel,
      _bsLinks(
        _bsIconButton("btn btn-sm", "Lưu", "i-check", async (btn) => {
          const { form, problem } = readForm();
          if (problem) {
            showToast(_uiGetMessage(problem).title);
            field(problem === "bs_person_age" ? "bs-p-age" : "bs-p-name").focus();
            return;
          }
          btn.disabled = true;
          const isSaved = await saveForm(form);
          btn.disabled = false;
          if (!isSaved || ctx.isStale()) return;
          _bsRedrawInPlace(root, draw, btn, `bs-p-edit-${form.id}`);
        }),
        _bsButton("btn btn-sm btn-quiet", "Thôi", (btn) => {
          const isNew = !draft.people.includes(editing);
          editing = null;
          _bsRedrawInPlace(root, drawList, btn, isNew ? "bs-p-add" : `bs-p-edit-${p.id}`);
        })
      )
    );
    return box;
  };

  const startEdit = (person, btn) => {
    if (editing && isFormChanged()) {
      showToast(_uiGetMessage("bs_person_editing").title);
      return;
    }
    editing = person;
    _bsRedrawInPlace(root, drawList, btn, "bs-p-name");
  };
  const buildPerson = (p, main) => {
    const li = _bsEl("li", `bs-p-i${isInBook(p) || p.is_picked ? "" : " off"}`);
    // Đã nhận rồi thì ai thêm sau cũng vào sách ngay, không cần tích.
    if (isInBook(p) || isDone) li.appendChild(_uiCreateIcon("i-check", "ic"));
    else {
      const box = _bsCheckbox(`bs-p-pick-${p.id}`, p.is_picked, `Lấy ${p.name || "người này"}`);
      box.addEventListener("change", () => {
        if (editing) {
          box.checked = p.is_picked;
          showToast(_uiGetMessage("bs_person_editing").title);
          return;
        }
        p.is_picked = box.checked;
        onChange();
        _bsRedrawInPlace(root, drawList, box, box.id);
      });
      li.appendChild(box);
    }
    const profile = isDone && isInBook(p) ? [profiles.slotOf(p.character_id)] : [];
    if (editing === p) {
      li.append(buildForm(p, main), ...profile);
      return li;
    }
    const name = _bsEl("div", "bs-p-n");
    name.append(_bsEl("b", "", p.name), _bsEl("span", "", describe(p, main)));
    const edit = _bsButton("link", "Sửa", (btn) => startEdit(p, btn));
    edit.id = `bs-p-edit-${p.id}`;
    edit.setAttribute("aria-label", `Sửa ${p.name}`);
    li.append(name, edit, _bsEl("p", "bs-p-x", p.about), ...profile);
    return li;
  };
  const drawList = () => {
    const main = getMain();
    listBox.replaceChildren();
    if (listTaken().length > 0 && !listTaken().some((p) => p.is_main)) {
      listBox.appendChild(
        _uiRenderMessage({ kind: "warn", body: _uiGetMessage("bs_people_no_main").title })
      );
    }
    const block = _bsBlock("Những người trong truyện", "cb_who");
    const list = _bsEl("ul", "bs-w-list");
    list.append(...draft.people.map((p) => buildPerson(p, main)));
    if (editing && !draft.people.includes(editing)) list.appendChild(buildPerson(editing, main));
    block.appendChild(list);
    if (!editing) {
      const add = _bsIconButton("btn btn-sm bs-p-add", "Thêm người", "i-plus", (btn) =>
        startEdit(
          {
            id: Math.max(-1, ...draft.people.map((p) => p.id)) + 1,
            name: "", gender: null, age: null, about: "", relation_to_main: "", main_to_person: "",
            is_main: false, is_picked: true, character_id: null,
          },
          btn
        )
      );
      add.id = "bs-p-add";
      block.appendChild(add);
    }
    listBox.appendChild(block);
    drawFoot();
  };

  const drawFoot = () => {
    const back = _bsIconButton("btn", "Về thế giới", "i-left", () => goTo("world"));
    const openWriting = async () => {
      if (await patch({ current_step: "writing" })) goTo("writing");
    };
    if (isDone) {
      const next = _bsIconButton("btn btn-primary", "Tiếp: cách viết", "i-arrow", openWriting, {
        iconAfter: true,
      });
      setFoot(back, next);
      return;
    }
    const skip = _bsButton("btn btn-quiet", "Bỏ qua phần này", openWriting);
    const count = listTaken().filter((p) => !isInBook(p)).length;
    const accept = _bsIconButton("btn btn-primary", `Nhận ${count} người`, "i-check", async (btn) => {
      if (editing && isFormChanged()) {
        showToast(_uiGetMessage("bs_person_editing").title);
        return;
      }
      if (listTaken().length === 0) {
        showToast(_uiGetMessage("bs_people_nobody").title);
        return;
      }
      btn.disabled = true;
      if (await post("accept_people")) rebuild("card");
      else btn.disabled = false;
    });
    if (count === 0 && listTaken().length > 0) accept.querySelector("span").textContent = "Giữ những người này";
    setFoot(back, skip, accept);
  };

  const buildOldNote = () =>
    _bsNote(
      _uiGetMessage("bs_people_old"),
      _bsButton("link", "Xem người của hướng mới", async () => {
        if (await patch({ renew_people: true })) rebuild();
      }),
      _bsButton("link", "Giữ nguyên những người này", async () => {
        if (editing && isFormChanged()) {
          showToast(_uiGetMessage("bs_person_editing").title);
          return;
        }
        if (!(await patch({ keep_step: "character" }))) return;
        isOld = false;
        draw();
      })
    );
  const draw = () => {
    root.replaceChildren();
    const relations = _bsEl("datalist");
    relations.id = "bs-relations";
    for (const text of _BOOK_SETUP_RELATION_HINTS) {
      const option = _bsEl("option");
      option.value = text;
      relations.appendChild(option);
    }
    root.appendChild(relations);
    if (isOld) root.appendChild(buildOldNote());
    root.appendChild(listBox);
    if (isDone) {
      profiles.draw();
      address.draw();
      root.appendChild(address.area);
    }
    drawList();
  };
  draw();

  return {
    root,
    payload: () =>
      isDone
        ? {}
        : {
            people: {
              relation_main_id: draft.relation_main_id,
              people: draft.people.map(({ character_id: _id, ...person }) => person),
            },
          },
    onAttached: ({ place }) => {
      const main = getMain();
      if (place !== "card" || !isDone || !main) return;
      if (getSetup().cards.length === 0) profiles.run(main.character_id);
      profiles.show(main.character_id);
    },
    // Rời màn khi ô sửa còn mở thì giữ phần đã gõ; tuổi sai hay thiếu tên thì
    // dùng lại tuổi, tên cũ; người mới chưa có tên thì coi như thôi.
    commitEdit: async () => {
      if (!(await address.mayLeave())) return null;
      if (!editing || !isFormChanged()) return true;
      const { form, problem } = readForm();
      if (problem && !/^\d{0,4}$/.test(field("bs-p-age").value.trim())) form.age = editing.age;
      form.name = form.name || editing.name;
      if (!form.name) return true;
      const isSaved = await saveForm(form);
      if (isSaved) drawList();
      return isSaved;
    },
    isEditing: () => (Boolean(editing) && isFormChanged()) || address.isUnsaved(),
    next: () => ({ id: isDone ? "people_done" : "people_new" }),
  };
}
