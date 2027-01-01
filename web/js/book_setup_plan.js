/* ==========================================================================
   book_setup_plan.js — Màn Thiết lập sách, phần Cách viết và phần Kế hoạch mở đầu.
   Dùng các hàm _bs… chung của book_setup.js và book_setup_world.js.
   ========================================================================== */

const _BOOK_SETUP_PACES = [
  ["slice_of_life", "Đời thường", "Phần lớn là sinh hoạt, trò chuyện và tâm trạng. Chuyện lớn tới từ từ."],
  ["balanced", "Cân bằng", "Vừa có chuyện xảy ra, vừa có lúc nhân vật sống đời của họ."],
  ["driven", "Dồn dập", "Gần như cảnh nào cũng đẩy truyện đi tới, ít cảnh nghỉ."],
];
const _BOOK_SETUP_CAST = [
  ["focus", "Trọng tâm", "Xoay quanh"],
  ["may_appear", "Có thể ghé vào", "Có thể ghé vào"],
  ["absent", "Vắng mặt", "Vắng mặt"],
];
const _BOOK_SETUP_THREAD_KINDS = {
  foreshadow: "Gieo trước",
  secret: "Bí mật",
  misunderstanding: "Hiểu lầm",
  unsaid: "Chưa nói ra",
};
// Trùng giới hạn của máy chủ.
const _BOOK_SETUP_MIN_WORDS = 500;
const _BOOK_SETUP_MAX_WORDS = 20000;
const _BOOK_SETUP_MAX_VOICE = 1000;
const _BOOK_SETUP_MAX_OPENING_CHAPTERS = 60;
const _BOOK_SETUP_MAX_STAGE_CHAPTERS = 20;
const _BOOK_SETUP_MAX_STAGES_TEXT = 3000;
const _BOOK_SETUP_MAX_BOX_TEXT = 2000;
const _BOOK_SETUP_WORDS_PER_MINUTE = 250;

/** Số nguyên trong khoảng cho phép, đọc được cả "3.000"; ngoài khoảng thì trả null. */
function _bsReadCount(text, min, max) {
  const cleaned = text.replace(/[.\s]/g, "");
  const n = /^\d{1,6}$/.test(cleaned) ? Number(cleaned) : NaN;
  return n >= min && n <= max ? n : null;
}

/* --------------------------------------------------------------- Cách viết */

/** Phần Cách viết: mọi thứ có mặc định, không gọi AI, ghi thẳng vào thiết lập của sách. */
function _bsBuildWritingPart({ setup, getSetup, onChange, goTo, patch, setFoot }) {
  const root = _bsEl("div");
  const people = setup.opening_draft ? setup.opening_draft.people : [];
  const state = _bsCopy(setup.writing);
  if (state.pov_character_id === null && people.length > 0) {
    const main =
      setup.people_draft.people.find((p) => p.is_main && p.character_id !== null) || null;
    state.pov_character_id = main ? main.character_id : people[0].id;
  }
  // Chữ trong ô độ dài; sai thì giữ nguyên để tác giả sửa, state chỉ giữ số đúng gần nhất.
  let wordsText = state.chapter_length_words.toLocaleString("vi-VN");
  let isIdeaShown = false;
  const readWords = () => _bsReadCount(wordsText, _BOOK_SETUP_MIN_WORDS, _BOOK_SETUP_MAX_WORDS);

  const buildQuestion = (title, infoKey, infoLabel, inputId = null) => {
    const box = _bsEl("section", "bs-block");
    const head = _bsEl("div", "bs-h");
    const heading = _bsEl("h2", "", inputId ? "" : title);
    if (inputId) {
      const label = _bsEl("label", "", title);
      label.htmlFor = inputId;
      heading.appendChild(label);
    } else heading.id = `bs-c-${infoKey}`;
    head.append(heading, _uiCreateInfoButton(infoKey, infoLabel));
    box.appendChild(head);
    return box;
  };
  const buildChoices = (key, labelledBy, options) => {
    const group = _bsEl("fieldset", "ans-opts is-three bs-c-opts");
    group.setAttribute("aria-labelledby", labelledBy);
    for (const [value, title, detail, sample] of options) {
      const box = _bsEl("label", "ans-opt");
      const input = _bsEl("input");
      input.type = "radio";
      input.name = `bs-c-${key}`;
      input.id = `bs-c-${key}-${value}`;
      input.checked = state[key] === value;
      input.addEventListener("change", () => {
        state[key] = value;
        onChange();
      });
      const text = _bsEl("span");
      text.append(_bsEl("b", "", title), _bsEl("small", "", detail));
      if (sample) text.appendChild(_bsEl("em", "", sample));
      box.append(input, text);
      group.appendChild(box);
    }
    return group;
  };

  const buildPov = () => {
    const box = buildQuestion("Ai kể câu chuyện này?", "cb_pov", "Ngôi kể");
    const person = people.find((p) => p.id === state.pov_character_id);
    const name = person ? person.name : "nhân vật chính";
    box.appendChild(
      buildChoices("narrative_pov", "bs-c-cb_pov", [
        [
          "third_limited",
          `Người kể đứng ngoài, đi theo ${name}`,
          `Ngôi thứ ba. Người đọc biết những gì ${name} thấy và nghĩ.`,
          `${person ? name : "Người ấy"} đẩy cửa bước vào. Trong nhà không có ai.`,
        ],
        [
          "first_person",
          `${person ? name : "Nhân vật chính"} tự kể, xưng "tôi"`,
          "Ngôi thứ nhất. Gần gũi, nghe được giọng riêng của người kể.",
          "Tôi đẩy cửa bước vào. Trong nhà không có ai.",
        ],
        [
          "second_person",
          `Gọi ${name} là "bạn"`,
          "Ngôi thứ hai. Ít gặp, hợp truyện muốn kéo người đọc vào vai.",
          "Bạn đẩy cửa bước vào. Trong nhà không có ai.",
        ],
      ])
    );
    if (people.length === 0) {
      box.appendChild(_bsEl("p", "small", _uiGetMessage("bs_pov_nobody").title));
    } else if (people.length > 1) {
      const row = _bsEl("div", "bs-c-row");
      const label = _bsEl("label", "", "Truyện đi theo");
      label.htmlFor = "bs-c-who";
      const select = _bsEl("select", "input select");
      select.id = "bs-c-who";
      for (const p of people) {
        const option = _bsEl("option", "", p.name);
        option.value = String(p.id);
        select.appendChild(option);
      }
      select.value = String(state.pov_character_id);
      select.addEventListener("change", () => {
        state.pov_character_id = Number(select.value);
        onChange();
        _bsRedrawInPlace(root, draw, select, "bs-c-who");
      });
      row.append(label, select);
      box.appendChild(row);
    }
    return box;
  };
  const buildPace = () => {
    const box = buildQuestion("Truyện đi nhanh hay chậm?", "cb_pace", "Mật độ cốt truyện");
    box.appendChild(buildChoices("plot_density", "bs-c-cb_pace", _BOOK_SETUP_PACES));
    return box;
  };
  const buildLength = () => {
    const box = buildQuestion("Mỗi chương dài bao nhiêu từ?", "cb_len", "Độ dài chương", "bs-c-len");
    const row = _bsEl("div", "bs-c-row");
    const input = _bsInput("bs-c-len", wordsText);
    input.setAttribute("inputmode", "numeric");
    const minutes = _bsEl("span", "muted");
    const error = _bsEl("p", "f-error", _uiGetMessage("bs_words_range").title);
    error.setAttribute("role", "alert");
    const show = () => {
      const words = readWords();
      const n = Math.max(1, Math.round(words / _BOOK_SETUP_WORDS_PER_MINUTE));
      minutes.textContent = words ? `Đọc hết một chương mất chừng ${n} phút.` : "";
      error.hidden = Boolean(words);
      input.setAttribute("aria-invalid", words ? "false" : "true");
    };
    input.addEventListener("change", () => {
      wordsText = input.value.trim();
      const words = readWords();
      if (words) {
        wordsText = words.toLocaleString("vi-VN");
        input.value = wordsText;
        state.chapter_length_words = words;
        onChange();
      }
      show();
    });
    show();
    row.append(input, minutes);
    box.append(row, error);
    return box;
  };
  const buildVoice = () => {
    const box = buildQuestion("Bạn thích giọng kể thế nào?", "cb_voice", "Giọng kể", "bs-c-voice");
    const input = _bsInput("bs-c-voice", state.style_note, {
      tag: "textarea",
      placeholder: "Để trống cũng được. Ví dụ: kể chậm, câu ngắn, ít tính từ, có chút hài.",
    });
    input.maxLength = _BOOK_SETUP_MAX_VOICE;
    input.addEventListener("input", () => {
      state.style_note = input.value;
      onChange();
    });
    box.appendChild(input);
    const idea = setup.author_text.trim();
    if (!idea) return box;
    const toggle = _bsButton(
      "link",
      isIdeaShown ? "Thu ý tưởng lại" : "Xem lại ý tưởng bạn đã viết",
      () => {
        isIdeaShown = !isIdeaShown;
        _bsRedrawInPlace(root, draw, toggle, "bs-c-idea");
      }
    );
    toggle.id = "bs-c-idea";
    toggle.setAttribute("aria-expanded", isIdeaShown ? "true" : "false");
    box.appendChild(_bsLinks(toggle));
    if (isIdeaShown) {
      const shown = _bsEl("div", "bs-c-idea");
      shown.append(
        _bsEl("p", "bs-c-text", idea),
        _bsEl("p", "small", _uiGetMessage("bs_voice_from_idea").title),
        _bsIconButton("btn btn-sm", "Chép cả đoạn lên ô trên", "i-copy", (btn) => {
          const text = [state.style_note.trim(), idea].filter(Boolean).join("\n");
          if (text.length > _BOOK_SETUP_MAX_VOICE) {
            showToast(_uiGetMessage("bs_voice_long").title);
            return;
          }
          state.style_note = text;
          isIdeaShown = false;
          onChange();
          _bsRedrawInPlace(root, draw, btn, "bs-c-voice");
        })
      );
      box.appendChild(shown);
    }
    return box;
  };

  const draw = () => {
    const pair = _bsEl("div", "bs-c-pair");
    pair.append(buildLength(), buildVoice());
    root.replaceChildren(buildPov(), buildPace(), pair);
    setFoot(
      _bsIconButton("btn", "Về nhân vật", "i-left", () => goTo("character")),
      _bsIconButton(
        "btn btn-primary",
        "Tiếp: kế hoạch mở đầu",
        "i-arrow",
        async () => {
          if (!readWords()) {
            showToast(_uiGetMessage("bs_words_range").title);
            document.getElementById("bs-c-len").focus();
            return;
          }
          if (await patch({ current_step: "opening" })) goTo("opening");
        },
        { iconAfter: true }
      )
    );
  };
  draw();

  return {
    root,
    payload: () => ({ writing: state }),
    onAttached: () => root.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea),
    // Người được chọn sẵn cũng là điều đang hiện trên màn, nên rời màn thì ghi luôn.
    commitEdit: async () =>
      state.pov_character_id === getSetup().writing.pov_character_id || patch({ writing: state }),
    next: () => ({ id: "writing" }),
  };
}

/* --------------------------------------------------------- Kế hoạch mở đầu */

/** Đúng khuôn máy chủ ghi vào mục Cốt truyện, chỉ để biết dài quá hay chưa. */
function _bsMeasureStages(stages) {
  return stages
    .map((s, i) => `Chặng ${i + 1} (${s.chapter_count} chương): ${s.text}${s.is_turn ? " (điểm ngoặt)" : ""}`)
    .join("\n").length;
}

/** Phần Kế hoạch mở đầu: hai ô của phần đầu truyện, rồi AI chia chặng ngay trong màn. */
function _bsBuildOpeningPart(ctx) {
  const { setup, getSetup, onChange, syncNext, saveBook, goTo, patch, reload, rebuild, isStale, setFoot } =
    ctx;
  const root = _bsEl("div", "bs-k");
  const draft = _bsCopy(setup.opening_draft);
  const { people, plan } = draft;
  let isOld = setup.stale_steps.includes("opening");
  // Lượt màn này vừa gọi; lượt gọi từ trước thì đọc ở ai_run.
  let ownRun = null;
  let clock = null;
  let isWatching = false;
  let isAttached = false;
  // Chỗ đang mở ô sửa: "purpose", "end_state", hoặc chính chặng trong danh sách.
  let editing = null;
  // Chỗ có ô sửa đang hiện trên màn, để vẽ lại phần khác thì giữ chữ đã gõ trong ô.
  let shownEdit = null;
  // Chặng vừa bấm Thêm mà chưa Lưu, bấm Thôi thì bỏ.
  let freshStage = null;
  let isCastOpen = false;

  const field = (id) => document.getElementById(id);
  const redrawAt = (anchor, focusId) => _bsRedrawInPlace(root, draw, anchor, focusId);
  const findRun = () => {
    const { ai_run: run } = getSetup();
    return ownRun || (run && run.role === "plan_unit" ? run : null);
  };
  const findError = () => {
    const { ai_error: error } = getSetup();
    return !findRun() && error && error.role === "plan_unit" ? error : null;
  };

  /* ---- Ô sửa ---- */
  /** Đọc ô đang mở; trả { problem, focusId } khi chưa lưu được. */
  const readEdit = () => {
    const text = field("bs-k-text").value.trim();
    const blank = text ? null : { problem: "bs_box_blank", focusId: "bs-k-text" };
    if (typeof editing === "string") return { ...blank, text, isChanged: text !== draft[editing] };
    const count = _bsReadCount(field("bs-k-count").value, 1, _BOOK_SETUP_MAX_STAGE_CHAPTERS);
    const next = { text, chapter_count: count, is_turn: field("bs-k-turn").checked };
    const stages = plan.stages.map((s) =>
      s === editing ? next : { ...s, is_turn: s.is_turn && !next.is_turn }
    );
    const isChanged = Object.keys(next).some((key) => next[key] !== editing[key]);
    if (blank) return { ...blank, isChanged };
    if (!count) return { problem: "bs_stage_count", focusId: "bs-k-count", isChanged };
    if (_bsMeasureStages(stages) > _BOOK_SETUP_MAX_STAGES_TEXT) {
      return { problem: "bs_stages_long", focusId: "bs-k-text", isChanged };
    }
    return { stages, isChanged };
  };
  /** Ghi ô đang sửa vào bản nháp; trả câu báo khi chưa lưu được. */
  const commitEdit = () => {
    if (editing === null) return null;
    const result = readEdit();
    if (result.problem) return result;
    if (typeof editing === "string") draft[editing] = result.text;
    else plan.stages = result.stages;
    editing = null;
    freshStage = null;
    if (result.isChanged) onChange();
    return null;
  };
  const isBusyEditing = () => editing !== null && readEdit().isChanged;
  const refuseWhileEditing = () => {
    if (!isBusyEditing()) return false;
    showToast(_uiGetMessage("bs_box_editing").title);
    return true;
  };
  const cancelEdit = () => {
    if (freshStage) plan.stages = plan.stages.filter((s) => s !== freshStage);
    editing = null;
    freshStage = null;
  };
  const startEdit = (target, btn) => {
    if (refuseWhileEditing()) return;
    cancelEdit();
    editing = target;
    redrawAt(btn, "bs-k-text");
  };
  /** editId: nút Sửa được trỏ tới sau khi đóng ô. */
  const buildEditButtons = (editId) =>
    _bsLinks(
      _bsIconButton("btn btn-sm", "Lưu", "i-check", (btn) => {
        const failed = commitEdit();
        if (failed) {
          showToast(_uiGetMessage(failed.problem).title);
          field(failed.focusId).focus();
        } else redrawAt(btn, editId);
      }),
      _bsButton("btn btn-sm btn-quiet", "Thôi", (btn) => {
        const focusId = freshStage ? "bs-k-add" : editId;
        cancelEdit();
        redrawAt(btn, focusId);
      })
    );

  /* ---- Nhờ AI chia chặng ---- */
  /** Nút vừa bấm biến mất khi vẽ lại thì con trỏ sang nút nhờ AI đang có. */
  const focusAsk = () => _uiRestoreFocus(field("bs-k-again"), document.querySelector(".next .btn"));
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
        if (!isStale() && !findRun()) {
          rebuild("plan");
          return;
        }
      }
      setTimeout(tick, 1000);
    };
    setTimeout(tick, 1000);
  };
  const run = async () => {
    if (refuseWhileEditing() || findRun()) return;
    cancelEdit();
    const started = { started_at: new Date().toISOString() };
    ownRun = started;
    draw();
    field("bs-k-plan").scrollIntoView({ block: "center" });
    _uiRestoreFocus(field("bs-k-stop"));
    // Một sách mỗi lúc một lượt AI: hồ sơ nhân vật đang viết dở thì đợi xong đã.
    const isReady = (await saveBook()) && (await reload());
    const other = isReady && getSetup().ai_run;
    // Rời màn trong lúc đang lưu thì vẫn nhờ AI: đồng hồ đã chạy, tác giả tin là AI đang làm.
    if (!isStale() && (!isReady || other)) {
      ownRun = null;
      if (other) showToast(_bsBusyText(other));
      draw();
      focusAsk();
      return;
    }
    watch();
    const call = callApi(`/api/books/${setup.book_id}/book_setup/plan_unit`, {
      method: "POST",
      silentError: true,
    });
    _shTrackSetupRun(setup.book_id, "plan", call);
    // Lỗi được máy chủ giữ ở ai_error, đọc lại là có.
    await call.catch(() => {});
    if (ownRun !== started) return;
    await reload();
    ownRun = null;
    if (!isStale()) rebuild("plan");
  };
  const stop = async (btn) => {
    btn.disabled = true;
    _shMarkRunStopping(setup.book_id);
    if (!(await ctx.post("stop_ai"))) {
      btn.disabled = false;
      return;
    }
    ownRun = null;
    showToast(_uiGetMessage("bs_stopped").title);
    if (isStale()) return;
    draw();
    focusAsk();
  };

  /* ---- Phần đầu truyện ---- */
  const buildBox = (key, label, isLocked) => {
    if (editing === key) {
      const input = _bsInput("bs-k-text", draft[key], { tag: "textarea" });
      input.maxLength = _BOOK_SETUP_MAX_BOX_TEXT;
      const box = _bsLabelled(label, "bs-k-text", input);
      box.appendChild(buildEditButtons(`bs-k-edit-${key}`));
      return box;
    }
    const box = _bsEl("div");
    const head = _bsEl("div", "bs-k-h");
    head.appendChild(_bsEl("h3", "", label));
    if (!isLocked) {
      const edit = _bsButton("link", "Sửa", (btn) => startEdit(key, btn));
      edit.id = `bs-k-edit-${key}`;
      edit.setAttribute("aria-label", `Sửa: ${label}`);
      head.appendChild(edit);
    }
    box.append(head, _bsEl("p", "", draft[key]));
    return box;
  };
  const buildAct = (isLocked) => {
    const block = _bsBlock("Phần đầu truyện", "cb_act");
    const boxes = _bsEl("div", "bs-k-act");
    const row = _bsEl("div", "bs-c-row");
    const label = _bsEl("label", "", "Dài khoảng mấy chương?");
    label.htmlFor = "bs-k-chapters";
    const input = _bsInput("bs-k-chapters", String(draft.planned_chapters));
    input.className = "input bs-k-num";
    input.setAttribute("inputmode", "numeric");
    input.disabled = isLocked;
    input.addEventListener("change", () => {
      const count = _bsReadCount(input.value, 1, _BOOK_SETUP_MAX_OPENING_CHAPTERS);
      if (count) {
        draft.planned_chapters = count;
        onChange();
      } else showToast(_uiGetMessage("bs_opening_count").title);
      input.value = String(draft.planned_chapters);
    });
    row.append(label, input, _bsEl("span", "small", "8 đến 20 chương là vừa."));
    boxes.append(
      buildBox("purpose", "Chuyện gì xảy ra?", isLocked),
      buildBox("end_state", "Hết phần đầu thì điều gì đã khác?", isLocked)
    );
    block.append(boxes, row);
    return block;
  };

  /* ---- Các chặng, ai có mặt, những điều đang giấu ---- */
  const buildStageForm = (stage, number) => {
    const box = _bsEl("div", "bs-w-edit");
    const row = _bsEl("div", "bs-c-row");
    const label = _bsEl("label", "", "Số chương");
    label.htmlFor = "bs-k-count";
    const count = _bsInput("bs-k-count", String(stage.chapter_count));
    count.className = "input bs-k-num";
    count.setAttribute("inputmode", "numeric");
    const turn = _bsEl("label", "check");
    turn.append(
      _bsCheckbox("bs-k-turn", stage.is_turn, ""),
      document.createTextNode("Bước ngoặt nằm ở đây")
    );
    row.append(label, count, turn);
    box.append(
      _bsLabelled(
        "Chuyện xảy ra ở chặng này",
        "bs-k-text",
        _bsInput("bs-k-text", stage.text, { tag: "textarea" })
      ),
      row,
      buildEditButtons(`bs-k-edit-${number}`)
    );
    return box;
  };
  const buildStage = (stage, number, from) => {
    const li = _bsEl("li", stage.is_turn ? "is-turn" : "");
    li.appendChild(_bsEl("span", "bs-k-no", String(number)));
    if (editing === stage) {
      li.appendChild(buildStageForm(stage, number));
      return li;
    }
    const to = from + stage.chapter_count - 1;
    const main = _bsEl("div");
    const meta = _bsEl("div", "bs-k-m");
    meta.appendChild(_bsEl("span", "", from === to ? `Chương ${from}` : `Chương ${from} đến ${to}`));
    if (stage.is_turn) meta.appendChild(_bsEl("b", "", "Bước ngoặt"));
    main.append(meta, _bsEl("p", "", stage.text));
    const acts = _bsEl("div", "bs-k-do");
    const edit = _bsButton("link", "Sửa", (btn) => startEdit(stage, btn));
    edit.id = `bs-k-edit-${number}`;
    edit.setAttribute("aria-label", `Sửa chặng ${number}`);
    const drop = _bsButton("link", "Bỏ", (btn) => {
      if (refuseWhileEditing()) return;
      cancelEdit();
      plan.stages = plan.stages.filter((s) => s !== stage);
      onChange();
      redrawAt(btn, number <= plan.stages.length ? `bs-k-edit-${number}` : "bs-k-add");
      showToast(_uiGetMessage("bs_stage_dropped", { n: number }).title);
    });
    drop.setAttribute("aria-label", `Bỏ chặng ${number}`);
    acts.append(edit, drop);
    li.append(main, acts);
    return li;
  };
  const buildStages = () => {
    const again = _bsIconButton("btn btn-sm btn-quiet", "Chia lại", "i-refresh", run);
    again.id = "bs-k-again";
    const block = _bsBlock("Các chặng của phần đầu", "cb_stage", [again]);
    const list = _bsEl("ol", "bs-k-list");
    let from = 1;
    plan.stages.forEach((stage, i) => {
      list.appendChild(buildStage(stage, i + 1, from));
      from += stage.chapter_count;
    });
    const row = _bsEl("div", "bs-c-row");
    if (editing === null || typeof editing === "string") {
      const add = _bsIconButton("btn btn-sm", "Thêm chặng", "i-plus", (btn) => {
        if (refuseWhileEditing()) return;
        freshStage = { text: "", chapter_count: 2, is_turn: false };
        plan.stages = [...plan.stages, freshStage];
        editing = freshStage;
        redrawAt(btn, "bs-k-text");
      });
      add.id = "bs-k-add";
      row.appendChild(add);
    }
    row.appendChild(_bsEl("span", "small", `Cộng lại ${from - 1} chương.`));
    block.append(list, row);
    return block;
  };
  const buildCast = () => {
    if (people.length === 0) {
      const empty = _bsBlock("Ai có mặt trong phần đầu", "cb_cast");
      empty.appendChild(_bsEl("p", "small", _uiGetMessage("bs_cast_nobody").title));
      return empty;
    }
    const toggle = _bsButton("link", isCastOpen ? "Xong" : "Sửa", (btn) => {
      isCastOpen = !isCastOpen;
      redrawAt(btn, "bs-k-cast");
    });
    toggle.id = "bs-k-cast";
    const block = _bsBlock("Ai có mặt trong phần đầu", "cb_cast", [toggle]);
    if (!isCastOpen) {
      toggle.setAttribute("aria-label", "Sửa ai có mặt");
      const line = _bsEl("p", "bs-k-line");
      for (const [key, , lead] of _BOOK_SETUP_CAST) {
        const names = people.filter((p) => plan.cast[key].includes(p.id)).map((p) => p.name);
        if (names.length === 0) continue;
        line.append(
          document.createTextNode(`${lead}: `),
          _bsEl("b", "", names.join(", ")),
          document.createTextNode(". ")
        );
      }
      block.appendChild(line);
      return block;
    }
    const rows = _bsEl("ul", "bs-k-cast");
    for (const person of people) {
      const row = _bsEl("li");
      const seg = _bsEl("div", "seg");
      seg.setAttribute("role", "group");
      seg.setAttribute("aria-label", person.name);
      for (const [key, label] of _BOOK_SETUP_CAST) {
        const btn = _bsButton("", label, () => {
          for (const [other] of _BOOK_SETUP_CAST) {
            plan.cast[other] = plan.cast[other].filter((id) => id !== person.id);
          }
          plan.cast[key].push(person.id);
          onChange();
          redrawAt(btn, btn.id);
        });
        btn.id = `bs-k-cast-${person.id}-${key}`;
        btn.setAttribute("aria-pressed", plan.cast[key].includes(person.id) ? "true" : "false");
        seg.appendChild(btn);
      }
      row.append(_bsEl("b", "", person.name), seg);
      rows.appendChild(row);
    }
    block.appendChild(rows);
    return block;
  };
  const buildThreads = () => {
    const block = _bsBlock("Những điều đang giấu", "cb_thread");
    block.appendChild(_bsEl("p", "small", _uiGetMessage("bs_threads_lead").title));
    const list = _bsEl("ul", "bs-w-list");
    for (const thread of plan.hidden_threads) {
      const li = _bsEl("li", `bs-w-i${thread.is_picked ? "" : " off"}`);
      const box = _bsCheckbox(`bs-k-thread-${thread.id}`, thread.is_picked, `Dùng: ${thread.label}`);
      box.addEventListener("change", () => {
        thread.is_picked = box.checked;
        li.classList.toggle("off", !box.checked);
        onChange();
      });
      const main = _bsEl("div", "bs-k-t");
      main.append(
        _bsEl("b", "", thread.label),
        _bsEl("span", "bs-w-src", _BOOK_SETUP_THREAD_KINDS[thread.category]),
        _bsEl("p", "", thread.content)
      );
      li.append(box, main);
      list.appendChild(li);
    }
    block.appendChild(list);
    return block;
  };
  const buildRunning = () => {
    const block = _bsBlock("Các chặng của phần đầu", null);
    block.setAttribute("aria-busy", "true");
    const pill = _bsEl("div", "run-pill is-running");
    const dot = _bsEl("span", "run-dot");
    dot.setAttribute("aria-hidden", "true");
    clock = _bsEl("span", "", `Đã chạy ${_uiFormatElapsedVi(findRun().started_at)}`);
    const stopBtn = _bsIconButton("btn btn-sm", "Dừng", "i-stop", stop);
    stopBtn.id = "bs-k-stop";
    pill.append(dot, clock, stopBtn);
    const bone = _bsEl("div", "skel");
    bone.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 4; i += 1) bone.appendChild(_bsEl("i"));
    block.append(pill, bone);
    return block;
  };

  /* ---- Sách đã có gì, còn thiếu gì ---- */
  const buildHave = () => {
    const block = _bsBlock("Sách của bạn đã có", null);
    const list = _bsEl("ul", "bs-k-have");
    const addRow = (label, text, missingKey = null, step = null) => {
      const li = _bsEl("li", text ? "" : "no");
      li.append(
        _uiCreateIcon(text ? "i-check" : "i-info", "ic"),
        _bsEl("b", "", label),
        _bsEl("span", "", text || _uiGetMessage(missingKey).title)
      );
      if (!text && step) {
        const link = _bsButton("link", "Làm phần này", () => goTo(step));
        link.setAttribute("aria-label", `Làm phần ${label}`);
        li.appendChild(link);
      }
      list.appendChild(li);
    };
    const taken = _bsIsPartDone(setup, "world")
      ? setup.world_draft.items.filter((x) => x.status === "accepted").length
      : null;
    const words = setup.writing.chapter_length_words.toLocaleString("vi-VN");
    addRow("Hướng truyện", setup.chosen_direction_json.title);
    addRow(
      "Thế giới",
      taken === null ? "" : taken ? `${taken} mục` : "Không lấy mục nào",
      "bs_have_no_world",
      "world"
    );
    addRow("Nhân vật", people.map((p) => p.name).join(", "), "bs_have_no_people", "character");
    addRow("Cách viết", `${words} từ mỗi chương`);
    addRow(
      "Kế hoạch mở đầu",
      plan && plan.stages.length ? `${plan.stages.length} chặng` : "",
      "bs_have_no_stages"
    );
    block.appendChild(list);
    return block;
  };

  const buildOldNote = () => {
    const { title } = _uiGetMessage("bs_opening_old");
    const { title: body } = _uiGetMessage(plan ? "bs_opening_old_stages" : "bs_opening_old_boxes");
    return _bsNote(
      { title, body },
      _bsButton("link", plan ? "Lập lại theo hướng mới" : "Viết lại hai ô theo hướng mới", async () => {
        if (refuseWhileEditing()) return;
        if (await patch({ renew_opening: true })) rebuild(plan ? "plan_run" : null);
      }),
      _bsButton("link", "Giữ kế hoạch này", async () => {
        if (!(await patch({ keep_step: "opening" }))) return;
        isOld = false;
        draw();
        _uiRestoreFocus(field("bs-k-edit-purpose"), field("bs-k-text"));
      })
    );
  };

  const start = async (btn) => {
    if (refuseWhileEditing()) return;
    btn.disabled = true;
    const finished = (await saveBook()) && (await _bsFinish(setup.book_id, { accept_opening: true }));
    if (finished) {
      _bsOpenReadyPage(setup.book_id, finished.title, true);
    } else btn.disabled = false;
  };
  const draw = () => {
    clock = null;
    const putBackTyped =
      editing !== null && editing === shownEdit
        ? _bsKeepTyped("bs-k-text", "bs-k-count", "bs-k-turn")
        : () => {};
    const running = Boolean(findRun());
    const error = findError();
    root.replaceChildren();
    if (isOld && !running) root.appendChild(buildOldNote());
    if (getSetup().is_arc_purpose_cut) {
      root.appendChild(
        _uiRenderMessage({ kind: "warn", body: _uiGetMessage("bs_direction_long").title })
      );
    }
    root.appendChild(buildAct(running));
    const planBox = _bsEl("div", "bs-k-plan");
    planBox.id = "bs-k-plan";
    if (running) planBox.appendChild(buildRunning());
    if (error) {
      const failed = _uiGetMessage("bs_plan_error");
      planBox.appendChild(_bsBuildAiError(error, "Lượt chia chặng", failed));
    }
    if (plan && !running) {
      planBox.append(buildStages(), buildCast());
      if (plan.hidden_threads.length > 0) planBox.appendChild(buildThreads());
    }
    root.appendChild(planBox);
    if (!running) root.appendChild(buildHave());
    putBackTyped();
    shownEdit = editing;
    const isReady = Boolean(plan) && !running;
    setFoot(
      _bsIconButton("btn", "Về cách viết", "i-left", () => goTo("writing")),
      _bsIconButton(
        isReady ? "btn btn-primary" : "btn",
        isReady ? "Nhận kế hoạch, bắt đầu viết" : "Bắt đầu viết luôn",
        "i-arrow",
        start,
        { iconAfter: true }
      )
    );
    root.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea);
    if (running) watch();
    if (isAttached) syncNext();
  };
  draw();

  return {
    root,
    payload: () => ({
      opening: {
        purpose: draft.purpose,
        end_state: draft.end_state,
        planned_chapters: draft.planned_chapters,
        ...(plan && {
          plan: {
            created_at: plan.created_at,
            // Chặng mới thêm mà chưa Lưu thì chưa gửi.
            stages: plan.stages.filter((s) => s !== freshStage),
            cast: plan.cast,
            hidden_threads: plan.hidden_threads.map(({ id, is_picked }) => ({ id, is_picked })),
          },
        }),
      },
    }),
    onAttached: ({ place }) => {
      isAttached = true;
      root.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea);
      if (place === "plan") field("bs-k-plan").scrollIntoView({ block: "start" });
      if (place === "plan_run") run();
    },
    // Rời màn khi ô sửa còn mở thì giữ phần đã gõ. Chỉ sai số chương thì giữ chữ với số chương cũ;
    // còn lại mà chưa lưu được thì coi như thôi.
    commitEdit: async () => {
      if (editing === null) return true;
      let failed = commitEdit();
      if (failed && failed.problem === "bs_stage_count") {
        field("bs-k-count").value = String(editing.chapter_count);
        failed = commitEdit();
      }
      if (failed) cancelEdit();
      draw();
      return true;
    },
    isEditing: isBusyEditing,
    next: () => {
      if (findRun()) return { id: "wait_plan" };
      if (findError()) return { id: "error_plan", onAction: run };
      return plan ? { id: "opening_ready" } : { id: "opening_new", onAction: run };
    },
  };
}
