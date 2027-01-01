/* ==========================================================================
   book_setup.js — Màn hình Thiết lập sách (#/book_setup): phần Ý tưởng (viết, AI hỏi thêm),
   phần Hướng truyện, chờ AI, lưu dở tự động, hộp "Vào viết luôn". Hai phần kế ở book_setup_world.js, hai phần cuối ở
   book_setup_plan.js
   ========================================================================== */

// Đúng thứ tự sáu phần của app/world/book_setup.py. where: chỗ làm bù khi bỏ qua phần ấy;
// Cách viết không có vì mọi thứ ở đó đã có mặc định.
const _BOOK_SETUP_PARTS = [
  { step: "idea", label: "Ý tưởng" },
  { step: "direction", label: "Hướng truyện", where: "mục Cốt truyện" },
  { step: "world", label: "Thế giới", where: "mục Thế giới" },
  { step: "character", label: "Nhân vật", where: "mục Nhân vật" },
  { step: "writing", label: "Cách viết" },
  { step: "opening", label: "Kế hoạch mở đầu", where: "mục Cốt truyện" },
];

// Bốn phần sau nằm ở hai file nạp sau file này.
const _BOOK_SETUP_SCREENS = {
  idea: _bsBuildIdeaPart,
  direction: _bsBuildDirectionPart,
  world: (ctx) => _bsBuildWorldPart(ctx),
  character: (ctx) => _bsBuildCharacterPart(ctx),
  writing: (ctx) => _bsBuildWritingPart(ctx),
  opening: (ctx) => _bsBuildOpeningPart(ctx),
};
// Lượt AI làm cho phần nào thì màn chờ, màn lỗi hiện ở phần ấy. card_suggest và plan_unit không có ở
// đây vì chúng chạy ngay trong thẻ của mình, tác giả vẫn làm tiếp được.
const _BOOK_SETUP_AI_STEPS = {
  story_questions: "idea",
  story_directions: "direction",
  setting_suggest: "world",
};

const _BOOK_SETUP_UNNAMED_TITLE = "Sách chưa đặt tên";
const _BOOK_SETUP_SAVE_DELAY_MS = 600;
// Trùng MAX_QUESTION_ROUNDS của máy chủ.
const _BOOK_SETUP_MAX_ASK_ROUNDS = 2;
const _BOOK_SETUP_AI_PICK = "Để AI chọn giúp";

let _bsLoadGen = 0;
// Chỗ cần mở ở lần dựng màn kế tiếp ({ bookId, place: "ask" | "context" | "card" }), dùng xong thì bỏ.
let _bsOpenAt = null;

function _bsPartIndex(step) {
  return Math.max(0, _BOOK_SETUP_PARTS.findIndex((p) => p.step === step));
}

function _bsEl(tag, className = "", text = "") {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text) el.textContent = text;
  return el;
}

/** Bản chép của phần đã gửi, để so với chữ tác giả sửa tiếp sau đó. */
function _bsCopy(value) {
  return JSON.parse(JSON.stringify(value));
}

function _bsButton(className, label, onClick) {
  const btn = _bsEl("button", className, label);
  btn.type = "button";
  btn.addEventListener("click", () => onClick(btn));
  return btn;
}

function _bsIconButton(className, label, icon, onClick, { iconAfter = false } = {}) {
  const btn = _bsButton(className, "", onClick);
  const text = _bsEl("span", "", label);
  const ic = _uiCreateIcon(icon, "ic ic-sm");
  btn.append(...(iconAfter ? [text, ic] : [ic, text]));
  return btn;
}

/** Lượt hỏi cuối, nếu nó hỏi theo đúng ý tưởng hiện tại. */
function _bsCurrentRound(setup) {
  const last = setup.question_rounds_json[setup.question_rounds_json.length - 1];
  return last && last.basis === setup.idea_basis ? last : null;
}

function _bsHasQuestions(setup) {
  const round = _bsCurrentRound(setup);
  return Boolean(round && (round.questions.length > 0 || round.mismatch));
}

/** Mở sách ra thì vào màn hỏi: chưa có hướng nào, hoặc sửa ý rồi mà còn câu mới chưa trả lời. */
function _bsIsAsking(setup) {
  if (!_bsHasQuestions(setup)) return false;
  if (setup.current_step === "idea") return true;
  const { questions } = _bsCurrentRound(setup);
  return (
    setup.stale_steps.includes("direction") &&
    (questions.length === 0 || questions.some((q) => !q.answer))
  );
}

/** Tác giả chưa viết và chưa trả lời câu nào thì AI đưa bốn cảnh thay cho câu hỏi. */
function _bsWillGetScenes(setup, authorText) {
  return (
    !authorText.trim() &&
    !setup.question_rounds_json.some((round) => round.questions.some((q) => q.answer))
  );
}

/** Bấm Tiếp ở phần Ý tưởng thì đi đâu: mở thứ đã có, hoặc gọi vai AI cùng tên. */
function _bsNextFromIdea(setup) {
  if (setup.direction_rounds_json.length > 0 && !setup.stale_steps.includes("direction")) {
    return "direction";
  }
  if (_bsHasQuestions(setup)) return "ask";
  return _bsCurrentRound(setup) ? "story_directions" : "story_questions";
}

/** Phần đã vào sách; phần bỏ qua hoặc mới có gợi ý thì tính là chưa làm. */
function _bsIsPartDone(setup, step) {
  if (step === "direction") return Boolean(setup.chosen_direction_json);
  if (step === "world") return Boolean(setup.world_draft && setup.world_draft.is_accepted);
  if (step === "character") return Boolean(setup.people_draft && setup.people_draft.is_accepted);
  return false;
}

/** Kết quả AI hay gợi ý của phần xa nhất còn chờ tác giả xem, cùng nghĩa với dòng việc chờ ở Tủ sách. */
function _bsIsPartWaiting(setup, step) {
  if (step === "idea") return _bsIsAsking(setup);
  if (step !== setup.current_step) return false;
  if (step === "direction") {
    const { direction_rounds_json: rounds, chosen_direction_json: chosen } = setup;
    return rounds.length > 0 && !(chosen && chosen.round_count === rounds.length);
  }
  if (step === "world") return Boolean(setup.world_draft && !setup.world_draft.is_accepted);
  if (step === "character") return (setup.cards || []).some((card) => card.pick === null);
  return step === "opening" && Boolean(setup.opening_draft && setup.opening_draft.plan);
}

/** Sáu bến của khúc sông: đang làm, chờ bạn, đã xong, bỏ qua, làm dở hay chưa làm. */
function _bsListStops(setup, { shown, reached, isAiScreen, isLocked }) {
  return _BOOK_SETUP_PARTS.map(({ step, label }, i) => {
    // Ý tưởng và Cách viết không có gì để nhận: đi qua rồi là xong.
    const isDone =
      step === "idea" || step === "writing"
        ? i < Math.max(reached, shown)
        : Boolean(setup) && _bsIsPartDone(setup, step);
    let state = "todo";
    let note = i < reached ? "bỏ qua" : i === reached ? "làm dở" : "chưa làm";
    if (i === shown) note = "đang làm";
    else if (setup && !isAiScreen && _bsIsPartWaiting(setup, step)) {
      state = "wait";
      note = "chờ bạn";
    } else if (isDone) {
      state = "done";
      note = "đã xong";
    }
    return { title: label, note, state, isLocked: i !== shown && (isLocked || i > reached) };
  });
}

/** AI đang bận việc khác của cuốn này. */
function _bsBusyText(run) {
  const key = { plan_unit: "bs_plan_busy", card_suggest: "bs_card_busy" }[run.role];
  return _uiGetMessage(key || "bs_ai_busy").title;
}

/** Cuốn này đúng là cuốn vừa tạo từ `payload` và chưa ai làm gì thêm. */
function _bsIsJustCreatedFrom(setup, payload) {
  return (
    setup.current_step === "idea" &&
    setup.question_rounds_json.length === 0 &&
    !setup.ai_run &&
    !setup.ai_error &&
    setup.author_text === payload.author_text.normalize("NFC") &&
    Object.entries(payload.setting_choice_json).every(
      ([key, value]) => JSON.stringify(setup.setting_choice_json[key]) === JSON.stringify(value)
    )
  );
}

/** Bắt đầu viết; trả về phần thiết lập vừa khóa, null khi máy chủ không nhận (lý do đã hiện qua callApi). */
async function _bsFinish(bookId, body) {
  try {
    const finished = await callApi(`/api/books/${bookId}/book_setup/finish`, { method: "POST", body });
    _shForgetSetupRun(bookId);
    return finished;
  } catch (_err) {
    return null;
  }
}

function _bsOpenReadyPage(bookId, title, replaceRoute) {
  setCurrentBookId(bookId);
  _shShowNewBook({ id: bookId, title }, () => {
    if (replaceRoute) {
      // Thay địa chỉ để nút Lùi không quay lại một phần thiết lập đã khóa.
      _replaceRouteHash("#/presets/ready", { railMode: "book" });
    } else {
      _setRailMode("book");
      navigateTo("#/presets/ready");
    }
  });
}

/** Sách vào viết với điều gì: nói đúng theo thứ sách đang có, không theo phần đang mở. */
function _bsListFinishTexts(setup) {
  const key = { direction: "bs_now_ask", idea: "bs_now_idea" }[setup.arc_source];
  const texts = [
    key === "bs_now_ask" ? _uiGetMessage(key).body : _uiGetMessage(key || "bs_now_context").title,
  ];
  if (setup.stale_steps.includes("opening")) texts.push(_uiGetMessage("bs_now_old").title);
  if (setup.is_arc_purpose_cut) {
    const longKey = setup.arc_source === "direction" ? "bs_direction_long" : "bs_now_long";
    texts.push(_uiGetMessage(longKey).title);
  }
  return texts;
}

/**
 * Hộp hỏi "Vào viết luôn?", dùng ở màn Thiết lập sách và menu ⋯ của Tủ sách.
 * beforeFinish trả false thì dừng lại, không vào viết.
 */
function _bsOpenFinishDialog({ bookId, setup, trigger, cancelLabel, beforeFinish = null, replaceRoute = false }) {
  const ask = _uiGetMessage("bs_now_ask");
  const body = _bsEl("div", "dlg-stack bs-finish");
  for (const text of _bsListFinishTexts(setup)) body.appendChild(_bsEl("p", "", text));
  body.appendChild(_bsEl("p", "", _uiGetMessage("bs_now_rest").title));
  const list = _bsEl("ul", "bs-rest");
  for (const part of _BOOK_SETUP_PARTS) {
    if (!part.where || _bsIsPartDone(setup, part.step)) continue;
    const li = _bsEl("li");
    li.appendChild(_uiCreateIcon("i-info", "ic ic-sm"));
    const text = _bsEl("span", "", part.label);
    text.appendChild(_bsEl("small", "", _uiGetMessage("bs_now_where", { where: part.where }).title));
    li.appendChild(text);
    list.appendChild(li);
  }
  body.appendChild(list);

  let busy = false;
  const requestClose = () => {
    if (!busy) _uiCloseDialog(true, true);
  };
  const finish = async (btn) => {
    if (busy) return;
    busy = true;
    btn.disabled = true;
    const isSaved = !beforeFinish || (await beforeFinish());
    const finished = isSaved && (await _bsFinish(bookId));
    if (!finished) {
      busy = false;
      btn.disabled = false;
      return;
    }
    _uiCloseDialog(false, false);
    _bsOpenReadyPage(bookId, finished.title, replaceRoute);
  };

  _uiOpenDialog({
    title: ask.title,
    bodyNode: body,
    trigger,
    onRequestClose: requestClose,
    actions: [
      { label: cancelLabel, onClick: requestClose },
      { label: ask.button, primary: true, onClick: finish },
    ],
  });
}

/** Phần Ý tưởng: ô viết tự do và bốn câu bối cảnh. */
function _bsBuildIdeaPart({ setup, getSetup, isDirty, onChange, saveBook, runAi, goTo, setFoot }) {
  const root = _bsEl("div", "bs-idea");
  const saved = setup ? { author_text: setup.author_text, ...setup.setting_choice_json } : {};
  // Khối bốn câu hỏi dùng chuỗi rỗng cho câu một lựa chọn còn trống, null cho câu nhiều lựa chọn.
  const state = {
    author_text: saved.author_text || "",
    cultural_sphere: saved.cultural_sphere || "",
    temporal_era: saved.temporal_era || "",
    world_rule_mode: saved.world_rule_mode || "",
    story_elements: saved.story_elements || null,
  };
  // Sửa dở thì ý tưởng đã khác, chỉ còn đường hỏi lại; chưa có sách cũng vậy.
  const nextStep = () =>
    !getSetup() || isDirty() ? "story_questions" : _bsNextFromIdea(getSetup());
  const goLabel = () => {
    const nextIs = nextStep();
    if (nextIs === "direction" || nextIs === "story_directions") return "Tiếp: xem ba hướng truyện";
    const rounds = getSetup() || { question_rounds_json: [] };
    const willSeeScenes =
      nextIs === "ask"
        ? _bsCurrentRound(getSetup()).scenes
        : _bsWillGetScenes(rounds, state.author_text);
    if (willSeeScenes) return "Tiếp: xem bốn cảnh gợi ý";
    return nextIs === "ask" ? _uiGetMessage("bs_next_questions").title : "Tiếp: AI hỏi thêm vài câu";
  };
  const goBtn = _bsIconButton(
    "btn btn-primary",
    "",
    "i-arrow",
    async () => {
      if (!(await saveBook())) return;
      const target = _bsNextFromIdea(getSetup());
      if (target === "direction") goTo("direction");
      else if (target === "ask") goTo("idea", "ask");
      else runAi(target);
    },
    { iconAfter: true }
  );

  const ideaMsg = _uiGetMessage("bs_idea_label");
  const ideaBox = _bsEl("section");
  const ideaTitle = _bsEl("h2");
  const ideaLabel = _bsEl("label", "", ideaMsg.title);
  ideaLabel.htmlFor = "bs-idea";
  ideaTitle.appendChild(ideaLabel);
  const ideaHead = _bsEl("div", "bs-h");
  ideaHead.append(ideaTitle, _uiCreateInfoButton("cb_idea", "Ý tưởng của bạn"));
  const ideaLead = _bsEl("p", "small bs-lead", ideaMsg.body);
  ideaLead.id = "bs-idea-lead";
  const textarea = _bsEl("textarea", "textarea autogrow");
  textarea.id = "bs-idea";
  textarea.setAttribute("aria-describedby", ideaLead.id);
  textarea.setAttribute("spellcheck", "false");
  textarea.value = state.author_text;
  textarea.addEventListener("input", () => {
    state.author_text = textarea.value;
    _uiAutoGrowTextarea(textarea);
    onChange();
  });
  ideaBox.append(ideaHead, ideaLead, textarea);

  const ctxBox = _bsEl("section", "bs-ctx");
  const ctxHead = _bsEl("div", "bs-h");
  ctxHead.append(_bsEl("h2", "", "Bối cảnh"), _uiCreateInfoButton("cb_ctx", "Bối cảnh"));
  ctxBox.append(
    ctxHead,
    _bsEl("p", "small bs-lead", _uiGetMessage("bs_ctx_lead").title),
    _worldBuildSettingQuestions({
      idPrefix: "bs",
      state,
      unknownLabel: _uiGetMessage("bs_unknown").title,
      onChange,
    })
  );
  root.append(ideaBox, ctxBox);
  setFoot(null, goBtn);

  return {
    root,
    payload: () => ({
      author_text: state.author_text,
      setting_choice_json: {
        cultural_sphere: state.cultural_sphere || null,
        temporal_era: state.temporal_era || null,
        world_rule_mode: state.world_rule_mode || null,
        story_elements: state.story_elements,
      },
    }),
    onAttached: ({ place }) => {
      _uiAutoGrowTextarea(textarea);
      if (place === "context") ctxBox.scrollIntoView({ block: "start" });
    },
    next: () => {
      goBtn.querySelector("span").textContent = goLabel();
      if (nextStep() === "direction") return { id: "idea_done" };
      return { id: state.author_text.trim() ? "idea_written" : "idea_empty" };
    },
  };
}

/** Màn AI hỏi thêm: mỗi lúc một câu, câu bỏ trống thì để AI chọn. */
function _bsBuildAskPart({ setup, onChange, runAi, goTo, openDirections, setFoot }) {
  const root = _bsEl("div");
  const rounds = setup.question_rounds_json;
  const roundIndex = rounds.length - 1;
  const round = rounds[roundIndex];
  const isLastRound =
    rounds.filter((r) => r.basis === setup.idea_basis).length >= _BOOK_SETUP_MAX_ASK_ROUNDS ||
    setup.direction_rounds_json.length > 0;
  const answers = round.questions.map((q) => q.answer);
  const firstOpen = answers.indexOf(null);
  let index = firstOpen === -1 ? Math.max(0, answers.length - 1) : firstOpen;

  const answerText = (question, answer) =>
    [
      typeof answer.pick === "number" ? question.options[answer.pick].label : "",
      answer.pick === "ai" ? _BOOK_SETUP_AI_PICK : "",
      answer.text.trim(),
    ]
      .filter(Boolean)
      .join(". ");

  const buildDoneList = () => {
    const list = _bsEl("ul", "bs-done");
    const addRow = (question, answer, onEdit) => {
      const li = _bsEl("li");
      const text = _bsEl("div");
      text.appendChild(_bsEl("small", "", question.question));
      text.appendChild(_bsEl("span", "", answerText(question, answer)));
      li.appendChild(text);
      if (onEdit) {
        const edit = _bsButton("link", "Sửa", onEdit);
        edit.setAttribute("aria-label", `Sửa câu trả lời: ${question.question}`);
        li.appendChild(edit);
      }
      list.appendChild(li);
    };
    for (const old of rounds.slice(0, roundIndex)) {
      for (const question of old.questions) if (question.answer) addRow(question, question.answer);
    }
    round.questions.slice(0, index).forEach((question, i) => {
      if (answers[i]) addRow(question, answers[i], () => showQuestion(i));
    });
    return list;
  };

  const buildQuestion = () => {
    const question = round.questions[index];
    const count = round.questions.length;
    const answer = answers[index] || { pick: "ai", text: "" };
    const box = _bsEl("section", `bs-ask${round.scenes ? " scenes" : ""}`);
    box.appendChild(
      _bsEl(
        "p",
        "small",
        count > 1
          ? `Câu ${index + 1} trong ${count}`
          : round.scenes
            ? "Chọn một cảnh"
            : "AI hỏi bạn"
      )
    );
    const title = _bsEl("h2", "", question.question);
    title.id = "bs-ask-q";
    title.tabIndex = -1;
    box.appendChild(title);

    const radios = new Map();
    const setAnswer = (changes) => {
      Object.assign(answer, changes);
      answers[index] = answer;
      onChange();
    };
    const options = _bsEl("fieldset", "ans-opts");
    options.setAttribute("aria-labelledby", "bs-ask-q");
    const addOption = (pick, label, detail, isWide) => {
      const option = _bsEl("label", `ans-opt${isWide ? " wide" : ""}`);
      const input = _bsEl("input");
      input.type = "radio";
      input.name = "bs-ask";
      input.id = `bs-ask-${pick}`;
      input.checked = answer.pick === pick;
      input.addEventListener("change", () => setAnswer({ pick }));
      radios.set(pick, input);
      const text = _bsEl("span");
      text.appendChild(_bsEl("b", "", label));
      if (detail) text.appendChild(_bsEl("small", "", detail));
      option.append(input, text);
      options.appendChild(option);
    };
    question.options.forEach((option, i) => addOption(i, option.label, option.detail, false));
    addOption("ai", _BOOK_SETUP_AI_PICK, "", question.options.length % 2 === 0);
    box.appendChild(options);

    const field = _bsBuildTextField({
      id: "bs-ask-text",
      label: round.scenes
        ? _uiGetMessage("bs_scene_own").title
        : "Nói thêm, hoặc trả lời theo ý riêng",
      infoKey: "cb_ask",
      value: answer.text,
      onInput: (text) => {
        // Viết ý riêng thì không còn là để AI chọn; xóa hết chữ thì trở lại như cũ.
        let pick = answer.pick;
        if (text.trim() && pick === "ai") pick = null;
        if (!text.trim() && pick === null) pick = "ai";
        radios.get("ai").checked = pick === "ai";
        setAnswer({ pick, text });
      },
    });
    box.appendChild(field);
    return box;
  };

  const confirmAnswer = () => {
    if (!answers[index]) answers[index] = { pick: "ai", text: "" };
    onChange();
  };
  const backToIdea = () =>
    _bsIconButton("btn", "Về phần đã viết", "i-left", () => goTo("idea"));

  const drawFoot = () => {
    const isEnd = index >= round.questions.length - 1;
    const back =
      index > 0
        ? _bsIconButton("btn", "Câu trước", "i-left", () => showQuestion(index - 1))
        : backToIdea();
    const label = !isEnd ? "Câu tiếp" : isLastRound ? "Xem ba hướng truyện" : "Xong, gửi AI";
    setFoot(
      back,
      _bsIconButton(
        "btn btn-primary",
        label,
        "i-arrow",
        () => {
          confirmAnswer();
          if (!isEnd) showQuestion(index + 1);
          else if (isLastRound) openDirections();
          else runAi("story_questions");
        },
        { iconAfter: true }
      )
    );
  };

  const buildClash = () => {
    const clash = _uiGetMessage("bs_clash");
    const box = _uiRenderMessage({
      kind: "warn",
      title: clash.title,
      body: `${round.mismatch} ${clash.body}`,
    });
    const acts = _bsEl("div", "acts");
    acts.appendChild(_bsButton("link", "Đổi bối cảnh", () => goTo("idea", "context")));
    acts.appendChild(_bsButton("link", "Sửa phần đã viết", () => goTo("idea")));
    box.querySelector(".msg-body").appendChild(acts);
    return box;
  };
  /** Cột trái: điều AI hiểu và các câu đã trả lời; chưa có gì thì không có cột này. */
  const buildHeard = () => {
    const heard = _bsEl("section", "bs-heard");
    if (round.understood) {
      heard.append(
        _bsEl("h3", "", "AI hiểu ý bạn thế này"),
        _bsEl("p", "", round.understood)
      );
      if (!round.mismatch) {
        heard.appendChild(_bsButton("link", "Chưa đúng, sửa phần đã viết", () => goTo("idea")));
      }
    }
    const done = buildDoneList();
    if (done.children.length > 0) heard.append(_bsEl("h3", "", "Bạn đã trả lời"), done);
    return heard;
  };

  const draw = () => {
    const heard = buildHeard();
    const main = _bsEl("div", "bs-ask-main");
    if (round.mismatch) main.appendChild(buildClash());
    if (round.questions.length > 0) {
      main.appendChild(buildQuestion());
      drawFoot();
    } else {
      setFoot(
        backToIdea(),
        _bsIconButton("btn btn-primary", "Xem ba hướng truyện", "i-arrow", openDirections, {
          iconAfter: true,
        })
      );
    }
    const hasHeard = heard.children.length > 0;
    root.className = hasHeard ? "bs-ask-cols" : "";
    root.replaceChildren(...(hasHeard ? [heard, main] : [main]));
  };
  const showQuestion = (nextIndex) => {
    index = nextIndex;
    draw();
    growAll();
    const title = root.querySelector("#bs-ask-q");
    title.scrollIntoView({ block: "center" });
    title.focus({ preventScroll: true });
  };
  const growAll = () => root.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea);
  draw();

  return {
    root,
    payload: () => ({ question_answers: { round_index: roundIndex, answers } }),
    onAttached: ({ isUpdate }) => {
      growAll();
      const title = root.querySelector("#bs-ask-q");
      if (!isUpdate || !title) return;
      title.scrollIntoView({ block: "nearest" });
      title.focus({ preventScroll: true });
    },
    next: () => ({
      id: round.scenes ? "ask_scenes" : round.questions.length > 0 ? "ask" : "ask_clash",
      onAction: openDirections,
    }),
  };
}

/** Ô chữ có nhãn và nút giải thích, tự cao theo chữ. */
function _bsBuildTextField({ id, label, infoKey, value, placeholder = "", onInput, tag = "textarea" }) {
  const field = _bsEl("div", "field");
  const row = _bsEl("div", "f-label");
  const labelEl = _bsEl("label", "", label);
  labelEl.htmlFor = id;
  row.append(labelEl, _uiCreateInfoButton(infoKey, label));
  const input = _bsEl(tag, tag === "textarea" ? "textarea autogrow" : "input");
  input.id = id;
  input.value = value;
  input.placeholder = placeholder;
  input.setAttribute("spellcheck", "false");
  input.addEventListener("input", () => {
    if (tag === "textarea") _uiAutoGrowTextarea(input);
    onInput(input.value);
  });
  field.append(row, input);
  return field;
}

/** Màn ba hướng truyện: đọc, chọn một hướng, ghi thêm ý, hoặc xin ba hướng khác. */
function _bsBuildDirectionPart({ setup, onChange, saveBook, runAi, goTo, patch, setFoot }) {
  const root = _bsEl("div");
  const rounds = setup.direction_rounds_json;
  const saved = setup.chosen_direction_json;
  let pick = saved && {
    round_index: saved.round_index,
    direction_index: saved.direction_index,
  };
  // Có hướng mới xin thêm sau lần chọn thì mở các hướng mới trước.
  let shownRound =
    saved && saved.round_count === rounds.length ? saved.round_index : rounds.length - 1;
  let note = setup.author_note;
  let title = setup.title;
  let isOld = setup.stale_steps.includes("direction");
  let isAsking = false;
  let requestNote = "";
  // Hướng đang đọc kỹ, mỗi lúc một hướng.
  let openIndex = null;
  const chosen = () => pick && rounds[pick.round_index].directions[pick.direction_index];

  const buildList = (items) => {
    const list = _bsEl("ul", "bs-list");
    for (const item of items) list.appendChild(_bsEl("li", "", item));
    return list;
  };

  /** Phần còn lại của một hướng, mở ngay dưới các thẻ. */
  const buildReading = (direction, isPicked) => {
    const box = _bsEl("section", "bs-dir-read");
    box.id = "bs-dir-read";
    box.setAttribute("aria-label", direction.title);
    const story = _bsEl("div");
    const facts = _bsEl("div");
    const add = (column, name, ...nodes) => {
      const group = _bsEl("div");
      group.append(_bsEl("h3", "", name), ...nodes);
      column.appendChild(group);
    };
    add(story, "Chương đầu", _bsEl("p", "", direction.opening));
    add(story, "Chục chương đầu", _bsEl("p", "", `${direction.first_act} ${direction.first_act_end}`));
    add(story, "Vì sao đi được đường dài", _bsEl("p", "", direction.engine));
    const people = _bsEl("ul", "bs-dir-people");
    for (const person of direction.people) {
      const li = _bsEl("li");
      li.append(
        _bsEl("b", "", person.name),
        document.createTextNode(`${person.age ? `, ${person.age} tuổi` : ""}. ${person.about}`)
      );
      if (person.later) {
        li.append(
          document.createTextNode(" "),
          _bsEl("small", "", _uiGetMessage("bs_dir_later", { text: person.later }).title)
        );
      }
      people.appendChild(li);
    }
    add(facts, "Nhân vật", people);
    if (direction.ai_decided.length > 0) {
      add(
        facts,
        `AI tự chọn ${direction.ai_decided.length} điều`,
        _bsEl("p", "small", "Những chỗ bạn chưa nói tới."),
        buildList(direction.ai_decided)
      );
    }
    if (direction.to_check.length > 0) {
      add(
        facts,
        `Kiểm tra lại ${direction.to_check.length} điều`,
        _bsEl("p", "small", _uiGetMessage(isPicked ? "bs_dir_check_chosen" : "bs_dir_check").title),
        buildList(direction.to_check)
      );
    }
    box.append(story, facts);
    return box;
  };

  const isPickedAt = (i) =>
    Boolean(pick && pick.round_index === shownRound && pick.direction_index === i);
  const toggleReading = (i) => {
    openIndex = openIndex === i ? null : i;
    draw(`bs-dir-more-${i}`);
    const reading = root.querySelector("#bs-dir-read");
    if (reading) reading.scrollIntoView({ block: "nearest" });
  };
  const buildCard = (direction, i) => {
    const isPicked = isPickedAt(i);
    const isOpen = openIndex === i;
    const card = _bsEl("article", `bs-dir${isPicked ? " picked" : ""}`);
    const top = _bsEl("p", "small", `Hướng ${i + 1}`);
    if (isPicked) {
      const tag = _bsEl("span", "tag accent");
      tag.append(_uiCreateIcon("i-check", "ic ic-sm"), document.createTextNode("Đã chọn"));
      top.appendChild(tag);
    }
    const differs = _bsEl("p", "bs-dir-d");
    differs.append(
      _bsEl("b", "", "Khác hai hướng kia:"),
      document.createTextNode(` ${direction.differs}`)
    );
    const acts = _bsEl("div", "acts");
    if (!isPicked) {
      const pickBtn = _bsButton("btn", "Chọn hướng này", () => choose(i));
      pickBtn.setAttribute("aria-label", `Chọn hướng này: ${direction.title}`);
      acts.appendChild(pickBtn);
    }
    const moreBtn = _bsButton("link", isOpen ? "Thu lại" : "Đọc kỹ hơn", () => toggleReading(i));
    moreBtn.id = `bs-dir-more-${i}`;
    moreBtn.setAttribute("aria-label", `${isOpen ? "Thu lại" : "Đọc kỹ hơn"}: ${direction.title}`);
    moreBtn.setAttribute("aria-expanded", String(isOpen));
    if (isOpen) moreBtn.setAttribute("aria-controls", "bs-dir-read");
    acts.appendChild(moreBtn);
    card.append(
      top,
      _bsEl("h2", "", direction.title),
      _bsEl("p", "bs-dir-p", direction.premise),
      differs,
      acts
    );
    return card;
  };

  const roundLabel = (i) =>
    i === rounds.length - 1
      ? "Ba hướng mới"
      : rounds.length === 2
        ? "Ba hướng lần trước"
        : `Lần ${i + 1}`;
  const buildRoundBar = () => {
    const bar = _bsEl("div", "bs-rounds");
    const seg = _bsEl("div", "seg");
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Các lần AI đưa hướng truyện");
    for (let i = rounds.length - 1; i >= 0; i -= 1) {
      const btn = _bsButton("", roundLabel(i), () => {
        shownRound = i;
        openIndex = null;
        draw(`bs-round-${i}`);
      });
      btn.id = `bs-round-${i}`;
      btn.setAttribute("aria-pressed", i === shownRound ? "true" : "false");
      seg.appendChild(btn);
    }
    bar.appendChild(seg);
    if (pick && pick.round_index !== shownRound) {
      const where =
        pick.round_index === rounds.length - 1
          ? "ba hướng mới"
          : rounds.length === 2
            ? "lần trước"
            : `lần ${pick.round_index + 1}`;
      bar.appendChild(
        _bsEl("span", "small", _uiGetMessage("bs_dir_elsewhere", { title: chosen().title, where }).title)
      );
    }
    return bar;
  };

  const buildOldNote = () => {
    const msg = _uiGetMessage("bs_dir_old");
    const box = _uiRenderMessage({ kind: "warn", title: msg.title, body: msg.body });
    const acts = _bsEl("div", "acts");
    acts.appendChild(_bsButton("link", "Xin ba hướng theo ý mới", () => runAi("story_directions")));
    acts.appendChild(
      _bsButton("link", "Vẫn dùng các hướng này", async () => {
        if (!(await patch({ keep_step: "direction" }))) return;
        isOld = false;
        draw();
      })
    );
    box.querySelector(".msg-body").appendChild(acts);
    return box;
  };

  const buildPickBox = () => {
    const box = _bsEl("section", "bs-box is-pick");
    box.appendChild(
      _bsBuildTextField({
        id: "bs-dir-note",
        label: "Bạn muốn thêm hay đổi gì ở hướng này?",
        infoKey: "cb_note",
        value: note,
        placeholder: "Để trống cũng được. Thích điều gì ở hướng khác thì ghi vào đây.",
        onInput: (text) => {
          note = text;
          onChange();
        },
      })
    );
    const nameField = _bsBuildTextField({
      id: "bs-dir-name",
      label: "Tên sách",
      infoKey: "cb_name",
      value: title,
      tag: "input",
      onInput: (text) => {
        if (!text.trim()) return;
        title = text.trim();
        onChange();
      },
    });
    // Sách phải có tên, nên xóa trống rồi rời ô thì tên gần nhất hiện lại.
    const nameInput = nameField.querySelector("input");
    nameInput.addEventListener("blur", () => {
      nameInput.value = title;
    });
    box.appendChild(nameField);
    return box;
  };

  const buildRequestBox = () => {
    const box = _bsEl("section", "bs-box is-request");
    box.appendChild(
      _bsBuildTextField({
        id: "bs-dir-request",
        label: "Bạn muốn ba hướng mới khác đi thế nào?",
        infoKey: "cb_more",
        value: requestNote,
        placeholder: "Để trống thì AI tự tìm ba hướng khác hẳn.",
        onInput: (text) => {
          requestNote = text;
        },
      })
    );
    const acts = _bsEl("div", "acts");
    acts.appendChild(
      _bsButton("btn", "Xin ba hướng khác", () =>
        runAi("story_directions", { request_note: requestNote })
      )
    );
    acts.appendChild(
      _bsButton("btn btn-quiet", "Thôi", () => {
        isAsking = false;
        draw("bs-dir-ask");
      })
    );
    box.appendChild(acts);
    return box;
  };

  const choose = (i) => {
    const previous = chosen();
    pick = { round_index: shownRound, direction_index: i };
    // Tên tác giả tự đặt thì giữ, chỉ thay tên tạm và tên lấy từ hướng chọn trước đó.
    if (title === _BOOK_SETUP_UNNAMED_TITLE || (previous && title === previous.title)) {
      title = chosen().title;
    }
    // Có điều cần kiểm tra lại thì mở sẵn, để tác giả thấy trước khi đi tiếp.
    if (chosen().to_check.length > 0) openIndex = i;
    else if (openIndex !== i) openIndex = null;
    isAsking = false;
    draw();
    onChange();
    root.querySelector(".bs-dir.picked").scrollIntoView({ block: "start" });
    // Phần đọc kỹ đang mở đẩy ô ghi chú xuống xa, nên con trỏ đứng ở chính hướng vừa chọn.
    const target = root.querySelector(openIndex === i ? `#bs-dir-more-${i}` : "#bs-dir-note");
    target.scrollIntoView({ block: "nearest" });
    target.focus({ preventScroll: true });
  };

  const draw = (focusId = "") => {
    const cards = _bsEl("div", "bs-dirs");
    rounds[shownRound].directions.forEach((direction, i) => {
      cards.appendChild(buildCard(direction, i));
      if (openIndex === i) cards.appendChild(buildReading(direction, isPickedAt(i)));
    });
    root.replaceChildren(
      ...(isOld ? [buildOldNote()] : []),
      ...(rounds.length > 1 ? [buildRoundBar()] : []),
      cards,
      ...(pick ? [buildPickBox()] : []),
      ...(isAsking ? [buildRequestBox()] : [])
    );
    const back = _bsHasQuestions(setup)
      ? _bsIconButton("btn", "Về phần hỏi", "i-left", () => goTo("idea", "ask"))
      : _bsIconButton("btn", "Về phần đã viết", "i-left", () => goTo("idea"));
    const askBtn = _bsIconButton("btn", "Xin ba hướng khác", "i-refresh", () => {
      isAsking = true;
      draw("bs-dir-request");
      root.querySelector("#bs-dir-request").scrollIntoView({ block: "center" });
    });
    askBtn.id = "bs-dir-ask";
    const nextBtn = _bsIconButton(
      "btn btn-primary",
      "Tiếp: dựng thế giới",
      "i-arrow",
      async () => {
        // Đã có gợi ý, hoặc đã bỏ qua phần ấy, thì mở ra xem chứ không tự gọi AI.
        if (setup.world_draft || setup.current_step !== "direction") goTo("world");
        else if (await saveBook()) runAi("setting_suggest");
      },
      { iconAfter: true }
    );
    setFoot(back, ...(isAsking ? [] : [askBtn]), ...(pick ? [nextBtn] : []));
    root.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea);
    const target = focusId && document.getElementById(focusId);
    if (target) target.focus({ preventScroll: true });
  };
  draw();

  return {
    root,
    payload: () => ({ chosen_direction: pick, author_note: note, title }),
    onAttached: () => root.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea),
    next: () => ({ id: pick ? "direction_chosen" : "direction_pick" }),
  };
}

/** Màn chờ AI: thời gian đã chạy là số thật, dừng được, rời màn thì AI vẫn làm tiếp. */
function _bsBuildWaitPart({ run, stopAi, watchRun, setFoot }) {
  const root = _bsEl("div");
  const isQuestions = run.role === "story_questions";
  root.className = "bs-wait";
  root.setAttribute("aria-busy", "true");
  const pill = _bsEl("div", "run-pill is-running");
  const dot = _bsEl("span", "run-dot");
  dot.setAttribute("aria-hidden", "true");
  const clock = _bsEl("span");
  const showTime = () => {
    clock.textContent = `Đã chạy ${_uiFormatElapsedVi(run.started_at)}`;
  };
  showTime();
  pill.append(dot, clock, _bsIconButton("btn btn-sm", "Dừng", "i-stop", stopAi));
  root.appendChild(pill);

  const bones = _bsEl(
    "div",
    isQuestions ? "ans-opts" : `bs-bones${run.role === "story_directions" ? " is-three" : ""}`
  );
  bones.setAttribute("aria-hidden", "true");
  for (let i = 0; i < (isQuestions ? 4 : 3); i += 1) {
    const bone = _bsEl("div", "skel");
    for (let line = 0; line < 3; line += 1) bone.appendChild(_bsEl("i"));
    bones.appendChild(bone);
  }
  root.appendChild(bones);
  setFoot(null);
  return {
    root,
    payload: () => ({}),
    onAttached: () => watchRun(showTime),
    next: () => ({
      id: {
        story_questions: run.scenes ? "wait_scenes" : "wait_questions",
        story_directions: "wait_directions",
        setting_suggest: run.power_only ? "wait_power" : "wait_world",
      }[run.role],
    }),
  };
}

/** Khối báo lỗi của một lượt AI; title, body thay cho câu chung khi màn có lời riêng. */
function _bsBuildAiError(error, task, { title = "", body: ownBody = "" } = {}) {
  const resolved = _uiResolveApiError({ status: 502, ...error }, { task });
  const needsSettings = error.code === "er_ai_not_set" || error.error_kind === "auth_error";
  const settings = _uiGetMessage("bs_ai_settings");
  const again = _uiGetMessage("bs_ai_again").title;
  // Phần thân của lỗi chung nhắc nút "Chạy tiếp" ở trang viết, không có ở màn này.
  const body = needsSettings
    ? settings.title
    : ownBody ||
      (error.code === "bs_ai_incomplete" ? `${resolved.body} ${again}` : again);
  return _uiRenderMessage({
    kind: "err",
    title: title || resolved.title,
    body: title ? `${resolved.title} ${body}` : body,
    buttonLabel: needsSettings ? settings.button : null,
    onButton: () => navigateTo("#/settings"),
    technicalDetail: `${error.role}: ${error.detail}`,
  });
}

/** Màn báo lần gọi AI vừa lỗi: nói lý do, cho thử lại, không mất gì đã làm. */
function _bsBuildErrorPart({ setup, runAi, goTo, patch, openDirections, setFoot }) {
  const root = _bsEl("div");
  const error = setup.ai_error;
  if (error.role === "setting_suggest") {
    const skip = async () => {
      if (await patch({ current_step: "character" })) goTo("character");
    };
    root.appendChild(_bsBuildAiError(error, "Lượt dựng thế giới"));
    setFoot(
      _bsIconButton("btn", "Về ba hướng truyện", "i-left", () => goTo("direction")),
      setup.world_draft
        ? _bsButton("btn", "Xem các mục đã có", () => goTo("world"))
        : _bsButton("btn", "Bỏ qua phần này", skip)
    );
    return {
      root,
      payload: () => ({}),
      onAttached: () => {},
      next: () => ({
        id: error.power_only ? "error_power" : "error_world",
        onAction: () => runAi("setting_suggest", { power_only: error.power_only }),
      }),
    };
  }
  const isDirections = error.role === "story_directions";
  const task = isDirections
    ? "Lượt đưa ba hướng"
    : error.scenes
      ? "Lượt đưa bốn cảnh"
      : "Lượt hỏi thêm";
  root.appendChild(_bsBuildAiError(error, task));
  const back = _bsHasQuestions(setup)
    ? _bsIconButton("btn", "Về phần hỏi", "i-left", () => goTo("idea", "ask"))
    : _bsIconButton("btn", "Về phần đã viết", "i-left", () => goTo("idea"));
  const right = [];
  if (setup.direction_rounds_json.length > 0) {
    right.push(_bsButton("btn", "Xem các hướng đã có", () => goTo("direction")));
  } else if (!isDirections && !error.scenes) {
    right.push(_bsButton("btn", "Bỏ qua phần hỏi, xem ba hướng truyện", openDirections));
  }
  setFoot(back, ...right);
  return {
    root,
    payload: () => ({}),
    onAttached: () => {},
    next: () => ({
      id: isDirections ? "error_directions" : "error_questions",
      onAction: () =>
        runAi(error.role, isDirections ? { request_note: error.request_note } : undefined),
    }),
  };
}

/**
 * pending: lượt AI màn này vừa gọi ({ role, scenes, started_at, settled }).
 * isUpdate: dựng lại tại chỗ khi AI trả lời hay bị dừng, không phải mở màn từ nơi khác.
 */
async function renderBookSetupScreen(
  container,
  initialBookId = null,
  step = null,
  { pending = null, isUpdate = false } = {}
) {
  _bsLoadGen += 1;
  const gen = _bsLoadGen;
  const routeToken = _uiGetRouteToken();
  const isStale = () =>
    gen !== _bsLoadGen || !container.isConnected || _uiGetRouteToken() !== routeToken;

  updateTopbar({ visible: true, title: "Thiết lập sách", backHash: null });
  if (!isUpdate) container.replaceChildren(_uiCreateSkeletonBlock("list"));
  const place = _bsOpenAt && _bsOpenAt.bookId === initialBookId ? _bsOpenAt.place : null;
  _bsOpenAt = null;

  let bookId = initialBookId;
  let setup = null;
  if (bookId !== null) {
    try {
      let wasSettled;
      do {
        // Lượt gọi AI kết thúc đúng lúc đang đọc thì bản vừa đọc có thể đã cũ.
        wasSettled = !pending || pending.settled;
        setup = await callApi(`/api/books/${bookId}/book_setup`, { silentError: true });
      } while (pending && pending.settled !== wasSettled);
    } catch (err) {
      if (isStale()) return;
      const errMsg = _uiGetMessage("er_load_failed", { what: "phần thiết lập của sách" });
      container.replaceChildren(
        _uiRenderMessage({
          kind: "err",
          title: err.status === 404 ? err.detail : errMsg.title,
          body: err.status === 404 ? "" : errMsg.body,
          buttonLabel: err.status === 404 ? "Về Tủ sách" : "Tải lại",
          onButton: () =>
            err.status === 404
              ? navigateTo("#/shelf")
              : renderBookSetupScreen(container, bookId, step),
          technicalDetail: err.technical || "",
        })
      );
      return;
    }
    if (isStale()) return;
    if (setup.deleted) {
      const trashed = _uiGetMessage("er_trashed", { thing: "sách này" });
      container.replaceChildren(
        _uiRenderMessage({
          kind: "err",
          title: trashed.title,
          body: trashed.body,
          buttonLabel: "Mở Thùng rác",
          onButton: () => navigateTo("#/shelf/trash"),
        })
      );
      return;
    }
    if (setup.setup_status === "ready") {
      _replaceRouteHash(`#/books/${bookId}`, { railMode: "book" });
      return;
    }
  }

  // AI đang chạy thì mở màn nào cũng thấy màn chờ; lỗi thì chỉ hiện khi không chỉ rõ phần cần mở.
  const isWholeScreen = (work) => work && work.role in _BOOK_SETUP_AI_STEPS;
  const latestRun = setup && (setup.ai_run || (pending && !pending.settled ? pending : null));
  const aiRun = isWholeScreen(latestRun) ? latestRun : null;
  const aiError =
    setup && !aiRun && step === null && isWholeScreen(setup.ai_error) ? setup.ai_error : null;
  const aiWork = aiRun || aiError;

  // Chỉ mở được phần đã tới; phần chưa có màn thì lùi về phần gần nhất đã có.
  const reached = _bsPartIndex(setup ? setup.current_step : "idea");
  let shown = step === null ? reached : Math.min(_bsPartIndex(step), reached);
  const isAsking =
    setup && !aiWork && (step === null ? _bsIsAsking(setup) : place === "ask" && _bsHasQuestions(setup));
  if (isAsking) shown = 0;
  if (aiWork) shown = _bsPartIndex(_BOOK_SETUP_AI_STEPS[aiWork.role]);
  while (!_BOOK_SETUP_SCREENS[_BOOK_SETUP_PARTS[shown].step]) shown -= 1;
  const shownStep = _BOOK_SETUP_PARTS[shown].step;
  let buildPart = _BOOK_SETUP_SCREENS[shownStep];
  if (aiRun) buildPart = _bsBuildWaitPart;
  else if (aiError) buildPart = _bsBuildErrorPart;
  else if (isAsking) buildPart = _bsBuildAskPart;

  /* ---- Đi giữa các màn và gọi AI ---- */
  const goTo = async (nextStep, nextPlace = null) => {
    const hash = `#/book_setup/${bookId}/${nextStep}`;
    // Địa chỉ không đổi thì app không hỏi trước khi rời màn, nên phải lưu ở đây.
    const isSaved = await saveAll();
    if (isStale() || isSaved === null || (!isSaved && window.location.hash === hash)) return;
    if (nextPlace) _bsOpenAt = { bookId, place: nextPlace };
    navigateTo(hash);
  };
  const reopen = (nextPending = null) => {
    _syncRouteHash(`#/book_setup/${bookId}`);
    renderBookSetupScreen(container, bookId, null, { pending: nextPending, isUpdate: true });
  };
  let isCallingAi = false;
  const runAi = async (role, body) => {
    if (isCallingAi) return;
    isCallingAi = true;
    if (!(await saveAll()) || isStale()) {
      isCallingAi = false;
      return;
    }
    // Một sách mỗi lúc một lượt AI: hồ sơ đang viết dở thì đợi xong đã.
    if (_bsPartIndex(current.current_step) >= _bsPartIndex("character")) {
      const isRead = await reload();
      if (!isRead || current.ai_run) {
        if (isRead) showToast(_bsBusyText(current.ai_run));
        isCallingAi = false;
        return;
      }
    }
    const nextPending = {
      role,
      scenes: role === "story_questions" && _bsWillGetScenes(current, current.author_text),
      power_only: Boolean(body && body.power_only),
      started_at: new Date().toISOString(),
      settled: false,
    };
    // Rời màn thì máy chủ vẫn làm tiếp; kết quả hay lỗi đều đọc lại từ book_setup.
    const call = callApi(`/api/books/${bookId}/book_setup/${role}`, {
      method: "POST",
      body,
      silentError: true,
    });
    const subject = { story_directions: "directions", setting_suggest: "world" }[role];
    _shTrackSetupRun(bookId, subject || (nextPending.scenes ? "scenes" : "questions"), call);
    call
      .catch(() => {})
      .finally(() => {
        nextPending.settled = true;
      });
    reopen(nextPending);
  };
  const openDirections = () =>
    current.direction_rounds_json.length > 0 ? goTo("direction") : runAi("story_directions");
  const stopAi = async (btn) => {
    btn.disabled = true;
    _shMarkRunStopping(bookId);
    try {
      await callApi(`/api/books/${bookId}/book_setup/stop_ai`, { method: "POST" });
    } catch (_err) {
      btn.disabled = false;
      return;
    }
    showToast(_uiGetMessage("bs_stopped").title);
    if (!isStale()) reopen();
  };
  /** Mỗi giây cập nhật đồng hồ, cứ hai giây hỏi máy chủ một lần; có thay đổi thì dựng lại màn. */
  const watchRun = (showTime) => {
    let seconds = 0;
    const tick = async () => {
      if (isStale()) return;
      showTime();
      seconds += 1;
      const isOurs = pending && !pending.settled;
      let isChanged = Boolean(pending && pending.settled);
      if (!isChanged && seconds % 2 === 0) {
        try {
          const { ai_run: run } = await callApi(`/api/books/${bookId}/book_setup`, {
            silentError: true,
          });
          isChanged = run ? run.role !== aiRun.role || run.scenes !== aiRun.scenes : !isOurs;
        } catch (_err) {
          // Mất kết nối thoáng qua thì lần sau hỏi lại
        }
        if (isStale()) return;
      }
      if (isChanged) reopen(isOurs ? pending : null);
      else setTimeout(tick, 1000);
    };
    setTimeout(tick, 1000);
  };

  /* ---- Thanh đáy ---- */
  const openFinishDialog = async (btn) => {
    if (bookId === null && !hasContent()) {
      showToast(_uiGetMessage("bs_now_empty").title);
      return;
    }
    if (!(await saveAll()) || isStale()) return;
    _bsOpenFinishDialog({
      bookId,
      setup: current,
      trigger: btn,
      cancelLabel: "Làm tiếp phần này",
      beforeFinish: saveAll,
      replaceRoute: true,
    });
  };
  const canSkipRest = shown < _BOOK_SETUP_PARTS.length - 1;
  const footSlot = _bsEl("div", "savebar-slot");
  /** Mỗi phần lo nút lùi (có thể không có) và các nút đi tiếp; hai đường rời màn thì phần nào cũng có. */
  const setFoot = (backBtn, ...rightBtns) => {
    const laterBtn = _bsButton("btn btn-quiet", _uiGetMessage("bs_later").title, () =>
      navigateTo("#/shelf")
    );
    const bar = _uiRenderFootBar(
      backBtn || laterBtn,
      ...(canSkipRest
        ? [_bsButton("btn btn-quiet", _uiGetMessage("bs_skip_note").button, openFinishDialog)]
        : []),
      ...rightBtns
    );
    if (backBtn) bar.insertBefore(laterBtn, backBtn.nextSibling);
    footSlot.replaceChildren(bar);
  };

  /* ---- Lưu dở tự động ---- */
  // Bản mới nhất máy chủ trả về; phần Ý tưởng dựa vào đây để biết bấm Tiếp thì đi đâu.
  let current = setup;
  const part = buildPart({
    setup,
    run: aiRun,
    getSetup: () => current,
    isDirty: () => isDirty(),
    onChange: () => {
      syncNext();
      clearTimeout(saveTimer);
      if (isDirty()) setMark("saving");
      saveTimer = setTimeout(save, _BOOK_SETUP_SAVE_DELAY_MS);
    },
    syncNext: () => syncNext(),
    saveBook: () => saveBook(),
    patch: (body) => patch(body),
    post: (name, body) => post(name, body),
    reload: () => reload(),
    rebuild: (nextPlace = null) => {
      if (nextPlace) _bsOpenAt = { bookId, place: nextPlace };
      return renderBookSetupScreen(container, bookId, shownStep, { isUpdate: true });
    },
    isStale,
    runAi,
    goTo,
    openDirections,
    stopAi,
    watchRun,
    setFoot,
  });
  const buildPayload = () => part.payload();
  const hasContent = () => {
    const { author_text: text, setting_choice_json: choice } = buildPayload();
    return Boolean(text.trim()) || Object.values(choice).some((v) => v !== null);
  };
  // Tác giả bấm Tiếp khi chưa viết gì: vẫn tạo sách để AI đưa bốn cảnh.
  let allowEmpty = false;
  let savedPayload = _bsCopy(buildPayload());
  let saveTimer = null;
  let saving = null;
  let saveFailed = false;

  const saveMark = _uiRenderSaveMark({
    state: "saved",
    timeText: setup ? formatTimeVi(setup.updated_at) : "",
  });
  saveMark.hidden = !setup;
  const setMark = (markState, play = false) => {
    saveMark.hidden = false;
    _uiUpdateSaveMark(saveMark, {
      state: markState,
      timeText: markState === "error" ? _uiGetMessage("bs_save_failed").title : "",
      play,
      onRetry: () => save(),
    });
  };

  // Chỉ gửi trường vừa đổi, để màn mở từ trước không ghi đè chữ mới lưu ở cửa sổ khác.
  const pickChanged = (payload) =>
    Object.fromEntries(
      Object.entries(payload).filter(
        ([key, value]) => JSON.stringify(value) !== JSON.stringify(savedPayload[key])
      )
    );
  // Chưa viết và chưa chọn gì thì chưa có sách nào để lưu.
  const isDirty = () =>
    bookId === null ? allowEmpty || hasContent() : Object.keys(pickChanged(buildPayload())).length > 0;

  // Máy chủ có thể đã tạo sách mà trả lời bị mất giữa đường. Lần lưu sau tìm lại cuốn ấy trong những
  // cuốn mới có từ lúc mở màn; không chắc đúng là nó thì tạo cuốn mới.
  const knownIds =
    bookId === null
      ? callApi("/api/shelf", { silentError: true })
          .then((shelf) => [...shelf.setup_books, ...shelf.trashed_books].map((book) => book.id))
          .catch(() => null)
      : null;
  let lostPayload = null;
  const findLostBook = async () => {
    const before = await knownIds;
    if (!before) return null;
    try {
      const { setup_books: books } = await callApi("/api/shelf");
      const found = [];
      for (const { id } of books.filter((book) => !before.includes(book.id))) {
        const book = await callApi(`/api/books/${id}/book_setup`);
        if (_bsIsJustCreatedFrom(book, lostPayload)) found.push(book);
      }
      return found.length === 1 ? found[0] : null;
    } catch (err) {
      if (err.isNetworkError) throw err;
      return null;
    }
  };
  const createBook = async (payload) => {
    try {
      return await callApi("/api/book_setups", {
        method: "POST",
        body: allowEmpty ? { ...payload, allow_empty: true } : payload,
      });
    } catch (err) {
      lostPayload = payload;
      throw err;
    }
  };

  const saveUntilClean = async () => {
    while (isDirty()) {
      let payload = _bsCopy(buildPayload());
      setMark("saving");
      try {
        if (bookId === null) {
          const found = lostPayload && (await findLostBook());
          // Chữ gõ thêm từ lần gửi bị mất thành lần sửa của chính cuốn ấy, ở vòng kế tiếp.
          if (found) payload = lostPayload;
          current = found || (await createBook(payload));
          bookId = current.book_id;
          if (!isStale()) _syncRouteHash(`#/book_setup/${bookId}`);
        } else {
          current = await callApi(`/api/books/${bookId}/book_setup`, {
            method: "PATCH",
            body: pickChanged(payload),
          });
        }
      } catch (_err) {
        setMark("error");
        saveFailed = true;
        return false;
      }
      if (saveFailed) {
        saveFailed = false;
        _uiClearApiErrorBanner(true);
      }
      savedPayload = payload;
    }
    syncNext();
    if (bookId !== null) setMark("saved", true);
    else saveMark.hidden = true;
    return true;
  };
  // Mỗi lúc chỉ một lần gửi, để chữ đầu tiên không tạo ra hai cuốn sách.
  const save = () => {
    clearTimeout(saveTimer);
    if (!saving) {
      saving = saveUntilClean().finally(() => {
        saving = null;
      });
    }
    return saving;
  };
  const saveBook = async () => {
    allowEmpty = true;
    const isSaved = await save();
    allowEmpty = false;
    return isSaved && !isStale();
  };
  /** Lưu cả chữ trong ô sửa còn đang mở, dùng trước khi rời màn. Trả null khi tác giả đã chọn ở lại. */
  const saveAll = async () => {
    const isDone = part.commitEdit ? await part.commitEdit() : true;
    if (!isDone) return isDone;
    return save();
  };
  const send = async (path, options) => {
    if (!(await save())) return false;
    try {
      current = await callApi(`/api/books/${bookId}/book_setup${path}`, options);
    } catch (_err) {
      return false;
    }
    return !isStale();
  };
  const patch = (body) => send("", { method: "PATCH", body });
  const post = (name, body) => send(`/${name}`, { method: "POST", body });
  const reload = async () => {
    try {
      current = await callApi(`/api/books/${bookId}/book_setup`, { silentError: true });
    } catch (_err) {
      return false;
    }
    return !isStale();
  };

  /* ---- Dựng màn ---- */
  container.replaceChildren();
  const wrap = _bsEl("div", "bs-screen has-foot-bar");
  const pageHead = _uiRenderPageHead({
    crumbs: [
      { label: "Tủ sách", href: "#/shelf", onClick: () => navigateTo("#/shelf") },
      setup ? setup.title : _BOOK_SETUP_UNNAMED_TITLE,
    ],
    title: "Thiết lập sách",
    stageTag: _uiGetMessage("bs_part", { n: shown + 1 }).title,
    infoKey: "cb_page",
  });
  const crumbTitle = [...pageHead.querySelectorAll(".crumbs span")].pop();
  wrap.appendChild(pageHead);

  const nextSlot = _bsEl("div");
  nextSlot.setAttribute("role", "status");
  wrap.appendChild(nextSlot);

  const pad = _bsEl("div", "pad");
  const stops = _uiRenderStops({
    label: "Các phần thiết lập",
    stops: _bsListStops(setup, {
      shown,
      reached,
      isAiScreen: Boolean(aiWork),
      // Đang chờ AI thì phần nào cũng chỉ hiện màn chờ, nên không cho bấm.
      isLocked: Boolean(aiRun),
    }),
    current: shown,
    onPick: (index) => goTo(_BOOK_SETUP_PARTS[index].step),
  });
  const note = _bsEl("div", "stops-note bs-note");
  note.appendChild(saveMark);
  if (canSkipRest) note.appendChild(_bsEl("span", "", _uiGetMessage("bs_skip_note").title));

  let ruleId = "";
  const syncNext = () => {
    const { id, onAction } = part.next();
    const { title } = buildPayload();
    if (title) crumbTitle.textContent = title;
    if (id === ruleId) return;
    ruleId = id;
    nextSlot.replaceChildren(
      _uiRenderNextBar({ screenKey: "book_setup", state: new Set([id]), onAction })
    );
  };
  syncNext();
  pad.append(stops, note, part.root);
  wrap.append(pad, footSlot);
  container.appendChild(wrap);
  // Màn trước có thể đang cuộn dở; mở màn mới thì đọc từ đầu trang.
  document.documentElement.scrollTop = 0;
  part.onAttached({ place, isUpdate });
  // Dựng lại tại chỗ làm mất nút đang đứng (Dừng, Thử lại…) thì con trỏ về đầu màn, như khi đổi màn.
  if (isUpdate) _uiRestoreFocus(container);

  /* ---- Rời màn, đóng cửa sổ ---- */
  setBeforeLeaveGuard(async () => {
    const isSaved = await saveAll();
    if (isSaved !== false) return Boolean(isSaved);
    const ask = _uiGetMessage("bs_leave_ask");
    return _uiConfirm({
      title: ask.title,
      body: ask.body,
      confirmLabel: ask.button,
      cancelLabel: "Ở lại",
      danger: true,
    });
  });
  const saveOnHide = () => {
    if (isStale()) document.removeEventListener("visibilitychange", saveOnHide);
    else if (document.visibilityState === "hidden") save();
  };
  document.addEventListener("visibilitychange", saveOnHide);
  const warnOnClose = (ev) => {
    if (isStale()) {
      window.removeEventListener("beforeunload", warnOnClose);
      return;
    }
    if (!isDirty() && !saving && !(part.isEditing && part.isEditing())) return;
    save();
    ev.preventDefault();
    ev.returnValue = "";
  };
  window.addEventListener("beforeunload", warnOnClose);
}
