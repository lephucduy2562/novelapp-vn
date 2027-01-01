/* ==========================================================================
   outline_review.js — Khối "Viết bằng AI" và màn duyệt dàn ý chương
   ========================================================================== */

const _OUTLINE_TIME_OF_DAY_OPTIONS = [
  { value: "morning", label: "buổi sáng" },
  { value: "noon", label: "buổi trưa" },
  { value: "afternoon", label: "buổi chiều" },
  { value: "evening", label: "buổi tối" },
  { value: "night", label: "ban đêm" },
];

const _OUTLINE_RUNNING_STATUSES = new Set([
  "outlining",
  "briefing",
  "drafting",
  "summarizing",
  "updating_state",
]);

let _outlineReviewContainer = null;
let _outlineReviewChapterId = null;
let _outlineReviewRunBox = null;
let _outlineReviewGeneration = 0;
let _outlineRenderedRunKey = null;
const _outlineDirectionDrafts = new Map();

/* Bản tác giả đang sửa, cất ở trình duyệt tới khi duyệt hoặc lập lại dàn ý:
   {step_id, saved_at, outline, proposals: propState của màn duyệt} */
const _OUTLINE_DRAFT_PREFIX = "novelapp_outline_draft_";

function _readOutlineDraft(runId, stepId) {
  try {
    const draft = JSON.parse(localStorage.getItem(_OUTLINE_DRAFT_PREFIX + runId));
    // Lượt viết chạy lại bước dàn ý thì có dàn ý mới, bản sửa của dàn ý cũ không dùng cho nó được
    const isUsable =
      draft && draft.step_id === stepId && draft.proposals && Array.isArray(draft.outline?.scenes);
    return isUsable ? draft : null;
  } catch (_err) {
    return null;
  }
}

function _writeOutlineDraft(runId, draft) {
  try {
    localStorage.setItem(_OUTLINE_DRAFT_PREFIX + runId, JSON.stringify(draft));
    return true;
  } catch (_err) {
    return false;
  }
}

function _forgetOutlineDraft(runId) {
  try {
    localStorage.removeItem(_OUTLINE_DRAFT_PREFIX + runId);
  } catch (_err) {
    // Trình duyệt không cho dùng chỗ cất thì cũng không có gì để xóa
  }
}

/* Màn duyệt đang mở: {container, part() tên phần đang sửa, isUnsaved()} */
let _outlineEdits = null;

function hasUnsavedOutline() {
  return Boolean(_outlineEdits && _outlineEdits.container.isConnected && _outlineEdits.isUnsaved());
}

/** Hỏi trước khi rời trang mà dàn ý còn chữ chưa lưu; trả true khi được đi. */
async function confirmLeaveOutline() {
  if (!hasUnsavedOutline()) return true;
  const part = _outlineEdits.part();
  return _uiConfirmLeave({
    title: part
      ? _uiGetMessage("ol_editing", { part }).title
      : _uiGetMessage("save_failed", { field: "dàn ý" }).title,
    body: "Chữ chưa lưu sẽ mất nếu rời khỏi chỗ này.",
  });
}

function _olEl(tag, className = "", ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    node.appendChild(typeof child === "object" ? child : document.createTextNode(String(child)));
  }
  return node;
}

function _olButton(label, className, onClick) {
  const btn = _olEl("button", className, label);
  btn.type = "button";
  btn.addEventListener("click", () => onClick(btn));
  return btn;
}

function _getOutlineSyncKey(run) {
  if (typeof _buildOutlineSyncRunKey === "function") {
    return _buildOutlineSyncRunKey(run);
  }
  if (!run || !run.id || run.status === "done") {
    return "";
  }
  return `${run.id}:${run.status}`;
}

function _parseOutlineStepOutput(outputText) {
  if (typeof outputText !== "string") return null;
  let text = outputText.trim();
  if (text.startsWith("```") && text.endsWith("```")) {
    const firstNl = text.indexOf("\n");
    if (firstNl !== -1) {
      const firstLine = text.slice(0, firstNl).trim().toLowerCase();
      if (firstLine === "```" || firstLine === "```json") {
        text = text.slice(firstNl + 1, text.length - 3).trim();
      }
    }
  }
  try {
    const parsed = JSON.parse(text);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return null;
    }
    return parsed;
  } catch (_err) {
    return null;
  }
}

function _parseNonNegativeInt(rawValue) {
  const trimmed = String(rawValue ?? "").trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const num = Number(trimmed);
  if (!Number.isSafeInteger(num) || num < 0) return null;
  return num;
}

function _parseOptionalNonNegativeInt(rawValue) {
  const trimmed = String(rawValue ?? "").trim();
  if (trimmed === "") return 0;
  return _parseNonNegativeInt(trimmed);
}

function _parseOptionalSignedInt(rawValue) {
  const trimmed = String(rawValue ?? "").trim();
  if (trimmed === "") return { valid: true, value: null };
  if (!/^-?\d+$/.test(trimmed)) return { valid: false, value: null };
  const num = Number(trimmed);
  if (!Number.isSafeInteger(num)) return { valid: false, value: null };
  return { valid: true, value: num };
}

function _buildOutlineNameContext(characters, threads, outline, extraCtx) {
  const charMap = new Map();
  for (const item of Array.isArray(characters) ? characters : []) {
    if (item && item.id !== undefined) {
      charMap.set(`C-${item.id}`, String(item.name || ""));
    }
  }
  const threadMap = new Map();
  const anchorNameMap = new Map();
  for (const item of Array.isArray(threads) ? threads : []) {
    if (item && item.id !== undefined) {
      const title = String(item.title || "").trim();
      threadMap.set(`T-${item.id}`, title);
      if (title) anchorNameMap.set(`T-${item.id}`, title);
    }
  }
  const foreshadows = extraCtx && Array.isArray(extraCtx.foreshadows) ? extraCtx.foreshadows : [];
  for (const item of foreshadows) {
    if (item && item.id !== undefined) {
      const label = String(item.label || item.content || "").trim();
      if (label) anchorNameMap.set(`D-${item.id}`, label);
    }
  }
  const storyFacts = extraCtx && Array.isArray(extraCtx.storyFacts) ? extraCtx.storyFacts : [];
  for (const item of storyFacts) {
    if (item && item.id !== undefined) {
      const label = String(item.label || "").trim();
      if (label) anchorNameMap.set(`F-${item.id}`, label);
    }
  }
  const goals = extraCtx && Array.isArray(extraCtx.goals) ? extraCtx.goals : [];
  for (const item of goals) {
    if (item && item.id !== undefined) {
      const content = String(item.content || "").trim();
      if (content) anchorNameMap.set(`G-${item.id}`, content);
    }
  }
  const declaredNewChars = new Set();
  const proposals =
    outline && typeof outline.proposals === "object" ? outline.proposals : {};
  for (const raw of Array.isArray(proposals.new_characters)
    ? proposals.new_characters
    : []) {
    if (typeof raw === "string") {
      const name = raw.trim();
      if (name) declaredNewChars.add(name);
    } else if (raw && typeof raw === "object" && typeof raw.name === "string") {
      const name = raw.name.trim();
      if (name) declaredNewChars.add(name);
    }
  }
  return { charMap, threadMap, anchorNameMap, declaredNewChars };
}

const _OUTLINE_THREAD_LEVEL_OPTIONS = [
  { value: "main", label: "Chính" },
  { value: "sub", label: "Phụ" },
];

const _OUTLINE_THREAD_STAKES_OPTIONS = [
  { value: "low", label: "Thấp" },
  { value: "medium", label: "Vừa" },
  { value: "high", label: "Cao" },
];

const _OUTLINE_DEBT_KIND_OPTIONS = [
  { value: "setup", label: "Chi tiết cài" },
  { value: "question", label: "Câu hỏi mở" },
  { value: "consequence", label: "Hậu quả phải thấy" },
];

const _OUTLINE_DEBT_WEIGHT_OPTIONS = [
  { value: "major", label: "Chính" },
  { value: "minor", label: "Phụ" },
];

function _parseProposedThreads(rawThreads) {
  if (!Array.isArray(rawThreads)) return [];
  const result = [];
  rawThreads.forEach((item, idx) => {
    if (typeof item === "string") {
      const title = item.normalize("NFC").trim();
      if (!title) return;
      result.push({
        origIndex: idx,
        title,
        question: "",
        level: "sub",
        stakes: "medium",
      });
    } else if (item && typeof item === "object") {
      if (typeof item.title !== "string") return;
      const title = item.title.normalize("NFC").trim();
      if (!title) return;
      const question =
        typeof item.question === "string"
          ? item.question.normalize("NFC").trim()
          : "";
      const level = item.level === "main" ? "main" : "sub";
      const stakes =
        item.stakes === "low" || item.stakes === "medium" || item.stakes === "high"
          ? item.stakes
          : "medium";
      result.push({ origIndex: idx, title, question, level, stakes });
    }
  });
  return result;
}

function _parseProposedDebts(rawDebts, activeCharIdSet) {
  if (!Array.isArray(rawDebts)) return [];
  const result = [];
  rawDebts.forEach((item, idx) => {
    if (typeof item === "string") {
      const text = item.normalize("NFC").trim();
      if (!text) return;
      result.push({
        origIndex: idx,
        label: text,
        content: text,
        kind: "setup",
        weight: "minor",
        long_running: false,
        holder: null,
      });
    } else if (item && typeof item === "object") {
      const rawLbl =
        typeof item.label === "string" ? item.label.normalize("NFC").trim() : "";
      const rawCnt =
        typeof item.content === "string" ? item.content.normalize("NFC").trim() : "";
      if (!rawLbl && !rawCnt) return;
      const label = rawLbl || rawCnt;
      const content = rawCnt || rawLbl;
      const kind =
        item.kind === "setup" ||
        item.kind === "question" ||
        item.kind === "consequence"
          ? item.kind
          : "setup";
      const weight = item.weight === "major" ? "major" : "minor";
      const longRunning = item.long_running === true;
      let holder = null;
      if (typeof item.holder === "string") {
        const m = /^C-([1-9][0-9]*)$/.exec(item.holder.normalize("NFC").trim());
        if (m && activeCharIdSet.has(Number(m[1]))) {
          holder = `C-${m[1]}`;
        }
      }
      result.push({
        origIndex: idx,
        label,
        content,
        kind,
        weight,
        long_running: longRunning,
        holder,
      });
    }
  });
  return result;
}

function _parseProposedFacts(rawFacts) {
  if (!Array.isArray(rawFacts)) return [];
  const result = [];
  rawFacts.forEach((item, idx) => {
    if (!item || typeof item !== "object") return;
    const label =
      typeof item.label === "string" ? item.label.normalize("NFC").trim() : "";
    const content =
      typeof item.content === "string" ? item.content.normalize("NFC").trim() : "";
    if (!label || !content) return;
    result.push({ origIndex: idx, label, content });
  });
  return result;
}

function _extractDebtCapBlockedLabels(warnings) {
  const blocked = new Set();
  const marker = "bị giữ lại: ";
  for (const w of Array.isArray(warnings) ? warnings : []) {
    if (!w || w.code !== "debt_cap" || typeof w.message !== "string") continue;
    const idx = w.message.indexOf(marker);
    if (idx === -1) continue;
    const tail = w.message
      .slice(idx + marker.length)
      .replace(/\. Tác giả.*$/, "")
      .replace(/\.$/, "");
    for (const part of tail.split(", ")) {
      const norm = part.normalize("NFC").trim();
      if (norm) blocked.add(norm);
    }
  }
  return blocked;
}

function _createProposalSelect(id, options, selectedValue) {
  const sel = document.createElement("select");
  sel.id = id;
  sel.className = "input";
  for (const optDef of options) {
    const opt = document.createElement("option");
    opt.value = optDef.value;
    opt.textContent = optDef.label;
    sel.appendChild(opt);
  }
  sel.value = selectedValue;
  return sel;
}

function _beatRequiresOutcome(beat) {
  if (!beat || typeof beat !== "object") return false;
  if (Array.isArray(beat.reveals) && beat.reveals.length > 0) return true;
  if (Array.isArray(beat.threads) && beat.threads.length > 0) return true;
  if (
    Array.isArray(beat.debt_actions) &&
    beat.debt_actions.some(
      (act) =>
        act &&
        typeof act === "object" &&
        (act.action === "partial" || act.action === "payoff")
    )
  ) {
    return true;
  }
  return false;
}

function _renderOutlineCardHeader(container, titleText) {
  container.className = "editor-ai-card outline-review";
  container.replaceChildren();
  _outlineEdits = null;
  const title = document.createElement("h2");
  title.className = "editor-ai-card-title";
  title.textContent = titleText;
  container.appendChild(title);
}

function _renderOutlineStateA(container, chapterId, runBox, generation, chapter) {
  const existingDirInput = container.querySelector("#outline-direction-input");
  const hadFocus =
    existingDirInput &&
    typeof document !== "undefined" &&
    document.activeElement === existingDirInput;
  const selStart =
    hadFocus && typeof existingDirInput.selectionStart === "number"
      ? existingDirInput.selectionStart
      : null;
  const selEnd =
    hadFocus && typeof existingDirInput.selectionEnd === "number"
      ? existingDirInput.selectionEnd
      : null;
  if (
    existingDirInput &&
    existingDirInput.dataset &&
    existingDirInput.dataset.chapterId === String(chapterId)
  ) {
    if (existingDirInput.value) {
      _outlineDirectionDrafts.set(chapterId, existingDirInput.value);
    } else {
      _outlineDirectionDrafts.delete(chapterId);
    }
  }

  _renderOutlineCardHeader(container, "Viết bằng AI");

  const field = document.createElement("div");
  field.className = "form-field";

  const dirLabel = document.createElement("label");
  dirLabel.className = "form-label";
  dirLabel.htmlFor = "outline-direction-input";
  dirLabel.textContent = "Định hướng cho chương";

  const dirInput = document.createElement("textarea");
  dirInput.id = "outline-direction-input";
  dirInput.className = "input textarea";
  dirInput.rows = 3;
  dirInput.maxLength = 2000;
  if (dirInput.dataset) {
    dirInput.dataset.chapterId = String(chapterId);
  }
  const savedDirection = _outlineDirectionDrafts.get(chapterId);
  if (typeof savedDirection === "string" && savedDirection !== "") {
    dirInput.value = savedDirection;
  }
  dirInput.addEventListener("input", () => {
    if (dirInput.value) {
      _outlineDirectionDrafts.set(chapterId, dirInput.value);
    } else {
      _outlineDirectionDrafts.delete(chapterId);
    }
  });

  const dirHint = document.createElement("p");
  dirHint.className = "form-hint";
  dirHint.textContent = "Chương này cần đi tới đâu. Tối đa 2.000 ký tự.";

  const errHint = document.createElement("p");
  errHint.className = "form-hint form-hint-danger hidden";

  field.appendChild(dirLabel);
  field.appendChild(dirInput);
  field.appendChild(dirHint);
  field.appendChild(errHint);
  container.appendChild(field);

  const isMiddleLocked = Boolean(chapter && chapter.middle_locked);

  const submitBtn = document.createElement("button");
  submitBtn.type = "button";
  submitBtn.className = "btn btn-primary";
  submitBtn.textContent = "Lập dàn ý";
  if (isMiddleLocked) {
    const lockedWrap = document.createElement("div");
    lockedWrap.className = "locked";
    const lockedHint = document.createElement("span");
    lockedHint.className = "locked-why";
    const lockedReason =
      "Chỉ chương mới nhất được chạy AI lại hoặc xóa. Chương này vẫn sửa chữ tay được.";
    if (typeof _uiBindLockedButton === "function") {
      _uiBindLockedButton(submitBtn, lockedHint, lockedReason);
    } else {
      submitBtn.disabled = true;
      lockedHint.textContent = lockedReason;
    }
    lockedWrap.appendChild(submitBtn);
    lockedWrap.appendChild(lockedHint);
    container.appendChild(lockedWrap);
  } else {
    container.appendChild(submitBtn);
  }

  if (hadFocus && typeof dirInput.focus === "function") {
    dirInput.focus();
    if (
      selStart !== null &&
      selEnd !== null &&
      typeof dirInput.setSelectionRange === "function"
    ) {
      try {
        dirInput.setSelectionRange(selStart, selEnd);
      } catch (_selErr) {
        // Bỏ qua nếu trình duyệt không hỗ trợ khôi phục con trỏ
      }
    }
  }

  async function _openRewriteConfirmModal(preview, onConfirm, onCancel) {
    const chapNum = (chapter && chapter.number) || "";
    const nextWaiting =
      chapter && chapter.book_id && typeof _findNextChapterWaitingOutline === "function"
        ? await _findNextChapterWaitingOutline(chapter.book_id, chapNum, null)
        : null;
    const rwMsg =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("run_rewrite_confirm", { n: chapNum })
        : {
            title: `Cho AI viết lại chương ${chapNum}?`,
            body: "Chương đã có chữ. Những gì chương đang có sẽ bị thay bằng bản mới.",
            button: "Viết lại chương",
          };

    if (typeof _uiOpenDialog === "function") {
      const bodyWrap = document.createElement("div");
      if (rwMsg.body) {
        const p = document.createElement("p");
        p.textContent = rwMsg.body;
        bodyWrap.appendChild(p);
      }
      if (nextWaiting && typeof _appendRewriteNextOutlineNotice === "function") {
        _appendRewriteNextOutlineNotice(bodyWrap, chapNum, nextWaiting);
      }
      if (typeof _appendResetPreviewBlocks === "function") {
        _appendResetPreviewBlocks(bodyWrap, preview);
      }
      let settled = false;
      _uiOpenDialog({
        title: rwMsg.title,
        bodyNode: bodyWrap,
        trigger: submitBtn,
        onCancel: () => {
          if (!settled) {
            settled = true;
            if (typeof onCancel === "function") onCancel();
          }
        },
        actions: [
          {
            label: "Thôi",
            autofocus: true,
            onClick: () => {
              if (!settled) {
                settled = true;
                _uiCloseDialog(true);
                if (typeof onCancel === "function") onCancel();
              }
            },
          },
          {
            label: rwMsg.button || "Viết lại chương",
            danger: true,
            onClick: async () => {
              if (settled) return;
              settled = true;
              _uiCloseDialog(false);
              await onConfirm();
            },
          },
        ],
      });
      return;
    }

    const wrap = document.createElement("div");
    const titleEl = document.createElement("h2");
    titleEl.className = "modal-title";
    titleEl.textContent = rwMsg.title;
    wrap.appendChild(titleEl);

      const nextOutlineNotice =
        typeof _uiGetMessage === "function" && nextWaiting
          ? _uiGetMessage("run_rewrite_next_outline", {
              n: chapNum,
              next: nextWaiting.number,
            })
          : null;
      if (nextOutlineNotice) {
        const nWrap = document.createElement("p");
        nWrap.textContent = `${nextOutlineNotice.title} ${nextOutlineNotice.body || ""}`.trim();
        wrap.appendChild(nWrap);
      }
      if (typeof _appendResetPreviewBlocks === "function") {
        _appendResetPreviewBlocks(wrap, preview);
    }

    const actions = document.createElement("div");
    actions.className = "modal-actions";

    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn btn-ghost";
    cancelBtn.textContent = "Thôi";
    cancelBtn.addEventListener("click", () => {
      closeModal();
      if (typeof onCancel === "function") onCancel();
    });

    const confirmBtn = document.createElement("button");
    confirmBtn.type = "button";
    confirmBtn.className = "btn btn-danger";
    confirmBtn.textContent = rwMsg.button || "Viết lại chương";
    confirmBtn.addEventListener("click", async () => {
      confirmBtn.disabled = true;
      cancelBtn.disabled = true;
      closeModal();
      await onConfirm();
    });

    actions.appendChild(cancelBtn);
    actions.appendChild(confirmBtn);
    wrap.appendChild(actions);

    openModal(wrap);
    setTimeout(() => cancelBtn.focus(), 50);
  }

  let submitBusy = false;
  submitBtn.addEventListener("click", async () => {
    if (submitBusy || isMiddleLocked) return;
    const direction = dirInput.value.trim();
    if (!direction) {
      errHint.textContent = "Hãy gõ định hướng cho chương.";
      errHint.classList.remove("hidden");
      return;
    }
    errHint.textContent = "";
    errHint.classList.add("hidden");

    submitBusy = true;
    submitBtn.disabled = true;
    let preview = null;
    try {
      preview = await callApi(`/api/chapters/${chapterId}/reset_preview`);
    } catch (_err) {
      submitBusy = false;
      submitBtn.disabled = false;
      return;
    }

    const doStartRun = async () => {
      submitBtn.disabled = true;
      submitBtn.textContent = "Đang lập dàn ý…";

      let finished = false;
      const runBoxTimer = setTimeout(() => {
        if (
          !finished &&
          generation === _outlineReviewGeneration &&
          container.isConnected &&
          typeof renderWritingRunBox === "function" &&
          runBox
        ) {
          renderWritingRunBox(runBox, chapterId);
        }
      }, 1000);

      try {
        const createdRun = await callApi("/api/writing_runs", {
          method: "POST",
          body: {
            chapter_id: chapterId,
            direction,
          },
          silentError: true,
        });
        _outlineDirectionDrafts.delete(chapterId);
        if (createdRun && typeof _syncWritingRunImmediate === "function") {
          _syncWritingRunImmediate(createdRun);
        }
      } catch (err) {
        if (
          err &&
          err.status === 409 &&
          err.code === "PREVIOUS_CHAPTER_NEEDS_RESAVE" &&
          err.data
        ) {
          const prevId = err.data.previous_chapter_id;
          const n = err.data.previous_chapter_number;
          const m = err.data.chapter_number;
          const resaveMsg =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("run_prev_resave", { p: n, n: m })
              : {
                  title: `Chương ${n} đã sửa sau lần ghi biên niên gần nhất.`,
                  body: `Chương ${n} đã sửa sau lần lưu gần nhất, nên sổ truyện có thể chưa khớp với chữ hiện tại.\nLưu lại chương ${n} trước rồi mới lập dàn ý chương ${m}?`,
                  button: `Lưu lại chương ${n} rồi lập dàn ý`,
                };
          const skipLabel =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("run_prev_resave_skip").title
              : `Lập dàn ý chương ${m} luôn, không lưu lại chương ${n}?`;
          const choice =
            typeof _uiChoiceDialog === "function"
              ? await _uiChoiceDialog({
                  title: resaveMsg.title,
                  body: resaveMsg.body,
                  cancelLabel: "Thôi",
                  choices: [
                    {
                      label: skipLabel,
                      value: "skip",
                    },
                    {
                      label:
                        resaveMsg.button || `Lưu lại chương ${n} rồi lập dàn ý`,
                      value: "save_first",
                      primary: true,
                    },
                  ],
                })
              : null;

          if (choice === "save_first") {
            let saveFirstBusy = false;
            const runSaveFirstBranch = async (isRetry = false) => {
              if (saveFirstBusy) return;
              saveFirstBusy = true;
              if (submitBtn && submitBtn.isConnected) {
                submitBtn.disabled = true;
                submitBtn.textContent =
                  typeof _uiGetMessage === "function"
                    ? _uiGetMessage("run_prev_resaving", { p: n }).title
                    : `Đang lưu lại chương ${n}…`;
              }
              try {
                await callApi(`/api/chapters/${prevId}/summarize`, {
                  method: "POST",
                  silentError: true,
                });
              } catch (saveErr) {
                if (
                  typeof _uiShowApiErrorBanner === "function" &&
                  typeof _uiResolveErrorForCaller === "function"
                ) {
                  _uiShowApiErrorBanner(
                    _uiResolveErrorForCaller(saveErr, "run_prev_resave_failed", {
                      p: n,
                      n: m,
                    }),
                    {
                      onAction: () => runSaveFirstBranch(true),
                    }
                  );
                } else {
                  const saveDetail =
                    typeof _uiGetUserErrorText === "function"
                      ? _uiGetUserErrorText(
                          saveErr,
                          "run_prev_resave_failed",
                          { p: n, n: m }
                        )
                      : (saveErr && (saveErr.detail || saveErr.message)) ||
                        "Chưa lưu lại được biên niên chương trước.";
                  showToast(saveDetail, true);
                }
                if (isRetry && submitBtn && submitBtn.isConnected) {
                  if (!isMiddleLocked) submitBtn.disabled = false;
                  submitBtn.textContent = "Lập dàn ý";
                }
                return;
              } finally {
                saveFirstBusy = false;
              }
              if (typeof _uiClearApiErrorBanner === "function") {
                _uiClearApiErrorBanner(true);
              }
              if (submitBtn && submitBtn.isConnected) {
                submitBtn.textContent = "Đang lập dàn ý…";
              }
              try {
                const createdAfterSave = await callApi("/api/writing_runs", {
                  method: "POST",
                  body: {
                    chapter_id: chapterId,
                    direction,
                  },
                });
                _outlineDirectionDrafts.delete(chapterId);
                if (createdAfterSave && typeof _syncWritingRunImmediate === "function") {
                  _syncWritingRunImmediate(createdAfterSave);
                }
                if (
                  isRetry &&
                  _outlineReviewChapterId === chapterId &&
                  _outlineReviewContainer &&
                  _outlineReviewContainer.isConnected
                ) {
                  if (typeof renderWritingRunBox === "function" && _outlineReviewRunBox) {
                    renderWritingRunBox(_outlineReviewRunBox, chapterId);
                  }
                  renderOutlineReview(
                    _outlineReviewContainer,
                    _outlineReviewChapterId,
                    _outlineReviewRunBox
                  );
                }
              } catch (_retryErr) {
                // callApi đã hiển thị thông báo lỗi
              } finally {
                if (isRetry && submitBtn && submitBtn.isConnected) {
                  if (!isMiddleLocked) submitBtn.disabled = false;
                  submitBtn.textContent = "Lập dàn ý";
                }
              }
            };
            await runSaveFirstBranch(false);
          } else if (choice === "skip") {
            try {
              const createdSkip = await callApi("/api/writing_runs", {
                method: "POST",
                body: {
                  chapter_id: chapterId,
                  direction,
                  ignore_previous_resave: true,
                },
              });
              _outlineDirectionDrafts.delete(chapterId);
              if (createdSkip && typeof _syncWritingRunImmediate === "function") {
                _syncWritingRunImmediate(createdSkip);
              }
            } catch (_skipErr) {
              // callApi đã hiển thị thông báo lỗi
            }
          }
        } else {
          if (
            typeof _uiShowApiErrorBanner === "function" &&
            typeof _uiResolveErrorForCaller === "function"
          ) {
            _uiShowApiErrorBanner(_uiResolveErrorForCaller(err, "er_unknown"));
          } else {
            const detail =
              typeof _uiGetUserErrorText === "function"
                ? _uiGetUserErrorText(err, "er_unknown")
                : (err && (err.detail || err.message)) ||
                  "Việc vừa rồi chưa xong vì một lỗi app không lường trước.";
            showToast(detail, true);
          }
        }
      } finally {
        finished = true;
        clearTimeout(runBoxTimer);
        submitBusy = false;
        if (!isMiddleLocked) {
          submitBtn.disabled = false;
        }
        submitBtn.textContent = "Lập dàn ý";
        if (generation === _outlineReviewGeneration && container.isConnected) {
          if (!isMiddleLocked) {
            submitBtn.disabled = false;
          }
          submitBtn.textContent = "Lập dàn ý";
        }
        if (
          _outlineReviewChapterId === chapterId &&
          _outlineReviewContainer &&
          _outlineReviewContainer.isConnected
        ) {
          if (typeof renderWritingRunBox === "function" && runBox) {
            renderWritingRunBox(runBox, chapterId);
          }
          renderOutlineReview(
            _outlineReviewContainer,
            _outlineReviewChapterId,
            _outlineReviewRunBox
          );
        }
      }
    };

    const hasSavedChapter = Boolean(
      chapter &&
        chapter.current_chapter_version_id !== null &&
        chapter.current_chapter_version_id !== undefined
    );
    if ((preview && preview.notable) || hasSavedChapter) {
      _openRewriteConfirmModal(preview, doStartRun, () => {
        submitBusy = false;
        if (!isMiddleLocked) {
          submitBtn.disabled = false;
        }
      });
      return;
    }

    await doStartRun();
  });
}

/** Trả màn về khung duyệt dàn ý, vì các trạng thái của khối "Viết bằng AI" đổi hẳn lớp của nó. */
function _useOutlineScreen(container) {
  container.classList.remove("editor-ai-card", "outline-review");
  container.classList.add("outline-screen");
  container.replaceChildren();
}

function _renderOutlineStateC(container) {
  if (container._isRedoing) {
    const chapter = container._latestChapter || {};
    const redoing = _uiGetMessage("ol_redo_running", { n: chapter.number || "" });
    _outlineEdits = null;
    _useOutlineScreen(container);
    container.appendChild(_uiRenderPageHead({ title: `Dàn ý chương ${chapter.number || ""}` }));
    container.appendChild(
      _uiRenderEmpty({
        picture: "boat",
        title: redoing.title,
        body: redoing.body,
        buttonLabel: "Mở trang viết",
        onButton: () => container._onOutlineDone?.("open_editor"),
      })
    );
    return;
  }
  _renderOutlineCardHeader(container, "Viết bằng AI");
  const desc = document.createElement("p");
  desc.className = "editor-ai-card-desc";
  desc.textContent = "Lượt viết đang chạy. Theo dõi ở ô phía trên.";
  container.appendChild(desc);
}

/** AI trả sai khuôn: dàn ý không mở được, nhưng vẫn phải lập lại hoặc sang trang viết được. */
function _renderOutlineUnreadable(container, redoOptions) {
  const unreadable = _uiGetMessage("ai_err_invalid_json");
  _useOutlineScreen(container);
  container.appendChild(_uiRenderPageHead({ title: "Dàn ý chờ duyệt" }));
  const box = _uiRenderEmpty({ picture: "lantern", title: unreadable.title, body: unreadable.body });
  box.appendChild(
    _olEl(
      "div",
      "ol-choices",
      _olButton("Mở trang viết", "btn", () => container._onOutlineDone?.("open_editor")),
      _olButton(_uiGetMessage("ol_ai_redo").title, "btn btn-primary", (btn) =>
        _openOutlineRedoDialog({ ...redoOptions, trigger: btn })
      )
    )
  );
  container.appendChild(box);
}

/** Không tải được dữ liệu thì nói ra và cho tải lại, không để màn trắng. */
function _renderOutlineLoadError(container, reload) {
  const failed = _uiGetMessage("er_load_failed", { what: "dàn ý" });
  _useOutlineScreen(container);
  container.appendChild(_uiRenderPageHead({ title: "Dàn ý chờ duyệt" }));
  const msg = _uiRenderMessage({
    kind: "err",
    title: failed.title,
    body: failed.body,
    buttonLabel: failed.button,
    onButton: reload,
  });
  msg.classList.add("ol-alone");
  container.appendChild(msg);
}

/** Hộp lập lại dàn ý: dừng lượt đang chờ duyệt rồi mở lượt mới theo định hướng. */
function _openOutlineRedoDialog({ container, chapterId, chapNum, latestRun, runBox, trigger, isEdited = false }) {
  const redoMsg = _uiGetMessage("ol_redo_confirm", { n: chapNum });
  const bodyNode = _olEl("div", "", _olEl("p", "", redoMsg.body));
  if (isEdited) {
    const manualMsg = _uiGetMessage("sf_overwrite_manual", { what: "dàn ý" });
    bodyNode.appendChild(
      _uiRenderMessage({ kind: "warn", title: manualMsg.title, body: manualMsg.body })
    );
  }

  const dirLbl = _olEl("label", "f-label", "Định hướng cho chương ");
  dirLbl.htmlFor = "ol-redo-direction";
  const dirInfo = _outlineMakeInfoBtn("w_direction", "Định hướng cho chương");
  if (dirInfo) dirLbl.appendChild(dirInfo);

  const dirTa = _olEl("textarea", "textarea autogrow");
  dirTa.id = "ol-redo-direction";
  dirTa.rows = 3;
  dirTa.value = (latestRun && latestRun.direction) || "";
  dirTa.setAttribute("data-cap", "2000");

  const counter = _olEl("span", "counter");
  const syncCounter = () => _uiUpdateCounter(counter, dirTa, 2000);
  syncCounter();
  dirTa.addEventListener("input", () => {
    syncCounter();
    _uiAutoGrowTextarea(dirTa);
  });

  const dirErr = _olEl("div", "f-error");
  dirErr.hidden = true;
  bodyNode.appendChild(
    _olEl("div", "field", dirLbl, dirTa, _olEl("div", "f-help", counter), dirErr)
  );
  const refuse = (msg) => {
    dirErr.textContent = msg.title;
    dirErr.hidden = false;
    dirTa.setAttribute("aria-invalid", "true");
    dirTa.focus();
  };

  let isBusy = false;
  const redo = async () => {
    if (isBusy) return;
    const direction = dirTa.value.trim();
    if (!direction) return refuse(_uiGetMessage("run_direction_empty"));
    if (direction.length > 2000) {
      return refuse(_uiGetMessage("run_direction_long", { k: direction.length }));
    }
    isBusy = true;
    _uiCloseDialog(false);
    const notifyDone = container._onOutlineDone;
    let stopped = false;
    // Báo ngay là đang lập lại; các lần tải lại màn chờ tới khi hai lệnh dưới gửi xong
    _outlineReviewGeneration += 1;
    container._isRedoing = "sending";
    _renderOutlineStateC(container);
    try {
      await callApi(`/api/writing_runs/${latestRun.id}/stop`, { method: "POST" });
      stopped = true;
      const created = await callApi("/api/writing_runs", {
        method: "POST",
        body: { chapter_id: chapterId, direction },
      });
      container._isRedoing = true;
      _forgetOutlineDraft(latestRun.id);
      if (created && typeof _syncWritingRunImmediate === "function") {
        _syncWritingRunImmediate(created);
      }
      if (typeof notifyDone === "function") notifyDone("redo", created);
    } catch (_err) {
      container._isRedoing = false;
      // callApi đã hiện lỗi của lệnh vừa trượt; tải lại để màn không ở trạng thái lửng
      if (stopped && typeof notifyDone === "function") notifyDone("redo_failed", null);
    } finally {
      _reloadOutlineScreen(chapterId, runBox);
    }
  };

  _uiOpenDialog({
    title: redoMsg.title,
    bodyNode,
    trigger,
    initialFocus: dirTa,
    actions: [
      { label: "Thôi", autofocus: true, onClick: () => _uiCloseDialog(true) },
      { label: redoMsg.button, primary: true, onClick: redo },
    ],
  });
}

/** Dựng lại ô lượt viết và màn duyệt khi màn vẫn đang mở đúng chương ấy. */
function _reloadOutlineScreen(chapterId, runBox) {
  if (
    _outlineReviewChapterId !== chapterId ||
    !_outlineReviewContainer ||
    !_outlineReviewContainer.isConnected
  ) {
    return;
  }
  if (typeof renderWritingRunBox === "function" && runBox) {
    renderWritingRunBox(runBox, chapterId);
  }
  renderOutlineReview(_outlineReviewContainer, _outlineReviewChapterId, _outlineReviewRunBox);
}

function _findMissingAddressTermWarnings(outline, characters, addressTerms) {
  if (!Array.isArray(addressTerms)) return [];
  const charById = new Map();
  for (const item of Array.isArray(characters) ? characters : []) {
    if (item && item.id !== undefined) {
      charById.set(Number(item.id), String(item.name || ""));
    }
  }
  const openPairs = new Set();
  for (const term of addressTerms) {
    if (!term || term.valid_to_day !== null) continue;
    const sp = Number(term.speaker_character_id);
    const li = Number(term.listener_character_id);
    if (!Number.isInteger(sp) || !Number.isInteger(li) || sp === li) continue;
    openPairs.add(sp < li ? `${sp}-${li}` : `${li}-${sp}`);
  }
  const warnings = [];
  const seenPairs = new Set();
  const scenes = outline && Array.isArray(outline.scenes) ? outline.scenes : [];
  for (const scene of scenes) {
    const rawPresent = Array.isArray(scene && scene.present) ? scene.present : [];
    const sceneIds = [];
    const seenInScene = new Set();
    for (const rawRef of rawPresent) {
      const match = /^C-(\d+)$/.exec(String(rawRef ?? "").trim());
      if (!match) continue;
      const cid = Number(match[1]);
      if (!charById.has(cid) || seenInScene.has(cid)) continue;
      seenInScene.add(cid);
      sceneIds.push(cid);
    }
    for (let i = 0; i < sceneIds.length; i += 1) {
      for (let j = i + 1; j < sceneIds.length; j += 1) {
        const idA = sceneIds[i];
        const idB = sceneIds[j];
        const pairKey = idA < idB ? `${idA}-${idB}` : `${idB}-${idA}`;
        if (seenPairs.has(pairKey)) continue;
        seenPairs.add(pairKey);
        if (!openPairs.has(pairKey)) {
          const nameA = charById.get(idA) || `C-${idA}`;
          const nameB = charById.get(idB) || `C-${idB}`;
          warnings.push({
            code: "address_term",
            message: `Cặp ${nameA}–${nameB} chưa có xưng hô — điền ở mục Xưng hô`,
            speaker_character_id: idA,
            listener_character_id: idB,
            speaker_name: nameA,
            listener_name: nameB,
          });
        }
      }
    }
  }
  return warnings;
}

/** Cặp có mặt cùng cảnh mà chưa có xưng hô, kèm gợi ý hai chiều (hints); gợi ý hỏng thì vẫn nhắc cặp. */
async function _loadOutlineAddressNotes(bookId, outline, characters, addressTerms) {
  const notes = _findMissingAddressTermWarnings(outline, characters, addressTerms);
  const askHint = async (fromId, from, toId, to) => {
    try {
      const resp = await fetch(
        `/api/books/${bookId}/address_suggestions?speaker_character_id=${encodeURIComponent(
          fromId
        )}&listener_character_id=${encodeURIComponent(toId)}`,
        { credentials: "same-origin" }
      );
      const data = resp.ok ? await resp.json() : null;
      const best = data && Array.isArray(data.suggestions) ? data.suggestions[0] : null;
      if (!best || !best.self_term || !best.listener_term) return null;
      return {
        from,
        to,
        self: best.self_term,
        call: best.listener_term,
        isByAge: data.age_fallback === true,
      };
    } catch (_err) {
      return null;
    }
  };
  await Promise.all(
    notes.map(async (note) => {
      const a = [note.speaker_character_id, note.speaker_name];
      const b = [note.listener_character_id, note.listener_name];
      const hints = await Promise.all([askHint(...a, ...b), askHint(...b, ...a)]);
      note.hints = hints.filter(Boolean);
    })
  );
  return notes;
}

function _outlineFormatTimeOfDayLabel(val) {
  const hit = _OUTLINE_TIME_OF_DAY_OPTIONS.find((o) => o.value === val);
  return hit ? hit.label : String(val || "");
}

function _outlineFormatGapSummary(timePlan) {
  const tp = timePlan && typeof timePlan === "object" ? timePlan : {};
  const parts = [];
  if (tp.gap_years !== null && tp.gap_years !== undefined && Number(tp.gap_years) > 0) {
    parts.push(`${tp.gap_years} năm`);
  }
  if (tp.gap_months !== null && tp.gap_months !== undefined && Number(tp.gap_months) > 0) {
    parts.push(`${tp.gap_months} tháng`);
  }
  const days = tp.gap_days !== null && tp.gap_days !== undefined ? Number(tp.gap_days) : 0;
  if (parts.length === 0 || days > 0) {
    parts.push(`${Number.isFinite(days) ? days : 0} ngày`);
  }
  const base = `Cách cuối chương trước ${parts.join(", ")}`;
  if (tp.certainty === "approximate") return `${base} (ước chừng)`;
  if (tp.certainty === "exact") return `${base} (chắc chắn)`;
  return base;
}

function _outlineResolveCharName(rawRef, nameCtx) {
  const str = String(rawRef == null ? "" : rawRef).trim();
  if (!str) return "";
  if (nameCtx?.charMap.has(str)) return nameCtx.charMap.get(str);
  if (/^C-\d+$/.test(str)) return "nhân vật chưa rõ";
  return str;
}

function _outlineHasStoryDayStart(chapter) {
  if (!chapter) return false;
  const v = chapter.story_day_start;
  return v !== null && v !== undefined && v !== "" && Number.isInteger(Number(v));
}

function _outlineDisplaySceneDay(dayOffset, chapter) {
  const off = Number.isInteger(Number(dayOffset)) ? Number(dayOffset) : 0;
  if (_outlineHasStoryDayStart(chapter)) {
    return Number(chapter.story_day_start) + off;
  }
  return off;
}

function _outlineMakeInfoBtn(infoKey, fallbackLabel) {
  return typeof _uiCreateInfoButton === "function"
    ? _uiCreateInfoButton(infoKey, fallbackLabel)
    : null;
}

function _outlineMakeMsg(key, params, fallbackTitle, fallbackBody) {
  if (typeof _uiGetMessage === "function") {
    return _uiGetMessage(key, params || {});
  }
  return { title: fallbackTitle || "", body: fallbackBody || "" };
}

function _outlineRenderTextClean(raw, nameCtx) {
  return String(raw ?? "").replace(/\bC-\d+\b/g, (ref) => _outlineResolveCharName(ref, nameCtx));
}

function _outlineFindIssueLocation(item, outline) {
  if (!item || typeof item !== "object") return null;
  if (Number.isInteger(item.scene_index) && item.scene_index >= 0) {
    const bIdx =
      Number.isInteger(item.beat_index) && item.beat_index >= 0
        ? item.beat_index
        : null;
    return { sceneIdx: item.scene_index, beatIdx: bIdx };
  }
  const msg = String(item.message || "");
  const m = /cảnh\s*(\d+)(?:\s*[,·]\s*nhịp\s*(\d+))?/i.exec(msg);
  if (m) {
    const sIdx = Number(m[1]) - 1;
    const bIdx = m[2] ? Number(m[2]) - 1 : null;
    if (sIdx >= 0 && Array.isArray(outline.scenes) && sIdx < outline.scenes.length) {
      return { sceneIdx: sIdx, beatIdx: bIdx !== null && bIdx >= 0 ? bIdx : null };
    }
  }
  return null;
}

function _outlineScrollToTarget(targetId) {
  const target = document.getElementById(targetId);
  if (!target) return;
  const isBeat = targetId.startsWith("beat-");
  target.scrollIntoView({
    behavior: _isMotionEnabled() ? "smooth" : "auto",
    block: isBeat ? "center" : "start",
  });
  target.tabIndex = -1;
  target.focus({ preventScroll: true });
  if (isBeat) {
    target.classList.add("hl");
    setTimeout(() => target.classList.remove("hl"), 1800);
  }
}

function _renderOutlineStateB(
  container,
  chapterId,
  runBox,
  latestRun,
  outline,
  remainingErrors,
  warnings,
  characters,
  threads,
  generation,
  extraCtx
) {
  const chapter = (container && container._latestChapter) || null;
  const chapNum =
    (latestRun && latestRun.chapter_number) || (chapter && chapter.number) || "";
  const bookTitle = (extraCtx && extraCtx.bookTitle) || "";
  const actLabel = (extraCtx && extraCtx.actLabel) || "";
  const actNumber = (extraCtx && extraCtx.actNumber) || "";
  const { draft = null, stepId = null } = extraCtx || {};
  const nameCtx = _buildOutlineNameContext(characters, threads, outline, extraCtx);

  const workOutline = JSON.parse(
    JSON.stringify(draft ? draft.outline : outline && typeof outline === "object" ? outline : {})
  );
  if (!Array.isArray(workOutline.scenes)) workOutline.scenes = [];
  if (!workOutline.time_plan || typeof workOutline.time_plan !== "object") {
    workOutline.time_plan = {};
  }
  if (!workOutline.ends_on || typeof workOutline.ends_on !== "object") {
    workOutline.ends_on = {};
  }
  if (!workOutline.proposals || typeof workOutline.proposals !== "object") {
    workOutline.proposals = {};
  }

  const activeCharsForLink = (Array.isArray(characters) ? characters : [])
    .filter((ch) => ch && ch.deleted !== 1 && ch.id != null)
    .slice()
    .sort((a, b) => Number(a.id) - Number(b.id));
  const activeCharIdSet = new Set(activeCharsForLink.map((ch) => Number(ch.id)));

  const proposals = workOutline.proposals;
  const newChars = Array.isArray(proposals.new_characters)
    ? proposals.new_characters
    : [];
  const parsedThreads = _parseProposedThreads(
    Array.isArray(proposals.new_threads) ? proposals.new_threads : []
  );
  const parsedDebts = _parseProposedDebts(
    Array.isArray(proposals.new_debts) ? proposals.new_debts : [],
    activeCharIdSet
  );
  const parsedFacts = _parseProposedFacts(
    Array.isArray(proposals.new_facts) ? proposals.new_facts : []
  );
  const debtCapBlocked = _extractDebtCapBlockedLabels(warnings);

  const k13SingleByName = {};
  for (const w of Array.isArray(warnings) ? warnings : []) {
    if (
      w &&
      w.code === "K13" &&
      typeof w.name === "string" &&
      Array.isArray(w.character_ids) &&
      w.character_ids.length === 1
    ) {
      const normWarnName = w.name.normalize("NFC").trim();
      const suggestedId = Number(w.character_ids[0]);
      if (normWarnName && activeCharIdSet.has(suggestedId)) {
        k13SingleByName[normWarnName] = suggestedId;
      }
    }
  }

  const propState = {
    chars: newChars.map((entry, idx) => {
      const charName =
        typeof entry === "string"
          ? entry.trim()
          : String((entry && entry.name) || "").trim();
      const charNote =
        entry && typeof entry === "object" && typeof entry.note === "string"
          ? entry.note.trim()
          : "";
      const suggestedLinkId = k13SingleByName[charName.normalize("NFC").trim()];
      return {
        origIndex: idx,
        origName: charName,
        name: charName,
        note: charNote,
        choice: suggestedLinkId !== undefined ? "old" : "new",
        linkId:
          suggestedLinkId !== undefined
            ? String(suggestedLinkId)
            : activeCharsForLink[0]
              ? String(activeCharsForLink[0].id)
              : "",
      };
    }),
    threads: parsedThreads.map((th) => ({
      origIndex: th.origIndex,
      on: th.level !== "main",
      title: th.title,
      question: th.question,
      level: th.level,
      stakes: th.stakes,
    })),
    debts: parsedDebts.map((db) => {
      const blocked = debtCapBlocked.has(db.label);
      return {
        origIndex: db.origIndex,
        on: !blocked,
        blocked,
        label: db.label,
        content: db.content,
        kind: db.kind,
        weight: db.weight,
        longRunning: db.long_running,
        holder: db.holder,
      };
    }),
    facts: parsedFacts.map((sf) => ({
      origIndex: sf.origIndex,
      origLabel: sf.label,
      on: true,
      label: sf.label,
      content: sf.content,
    })),
    hasClosesAct: proposals.closes_act === true,
    closesAct: proposals.closes_act === true,
  };
  if (draft) {
    for (const group of ["chars", "threads", "debts", "facts"]) {
      propState[group].forEach((item, idx) => {
        const kept = draft.proposals[group]?.[idx];
        // Người từng chọn nay đã vào thùng rác thì trả đề xuất về như AI đưa ra
        const isGone = kept && kept.choice === "old" && !activeCharIdSet.has(Number(kept.linkId));
        if (kept && !isGone) Object.assign(item, kept);
      });
    }
    propState.closesAct = draft.proposals.closesAct === true;
  }

  // Mục Sổ thiết lập theo cảnh: tắt "Luôn đưa vào AI", có nội dung, không bí mật
  const loreTitles = new Map();
  for (const item of (extraCtx && extraCtx.loreEntries) || []) {
    if (!item.always_include && !item.author_only && String(item.content || "").trim()) {
      loreTitles.set(`L-${item.id}`, item.title);
    }
  }
  const sceneLoreIds = (s) =>
    (Array.isArray(s.lore_ids) ? s.lore_ids : []).filter((ref) => loreTitles.has(ref));

  let outlineManuallyEdited = Boolean(draft || (latestRun && latestRun.outline_manually_edited));
  let addressTerms = (extraCtx && extraCtx.addressTerms) || null;
  let addressNotes = (extraCtx && extraCtx.addressNotes) || [];
  let approveBusy = false;
  let proposalErrorText = "";
  const hasStoryDayStart = _outlineHasStoryDayStart(chapter);
  const baseStoryDay = hasStoryDayStart ? Number(chapter.story_day_start) : 0;
  const dayLabel = hasStoryDayStart
    ? "Ngày thứ (tính từ đầu truyện)"
    : "Ngày thứ (tính từ đầu chương)";

  /** Mọi chỗ cần xem: {level, code, text, loc}; cặp chưa có xưng hô thì có note thay cho text. */
  const buildAllIssues = () => {
    const list = [];
    const addGateNotes = (level, items) => {
      for (const item of Array.isArray(items) ? items : []) {
        list.push({
          level,
          code: (item && item.code) || "",
          text: _outlineRenderTextClean((item && item.message) || "", nameCtx),
          loc: _outlineFindIssueLocation(item, workOutline),
        });
      }
    };
    addGateNotes("block", remainingErrors);
    for (const note of addressNotes) {
      list.push({ level: "block", code: "address_term", note, loc: null });
    }
    addGateNotes("observe", warnings);
    workOutline.scenes.forEach((sc, sIdx) => {
      const beats = Array.isArray(sc && sc.beats) ? sc.beats : [];
      beats.forEach((bt, bIdx) => {
        if (_beatRequiresOutcome(bt) && !String(bt.outcome || "").trim()) {
          const alreadyListed = list.some(
            (it) => it.loc && it.loc.sceneIdx === sIdx && it.loc.beatIdx === bIdx
          );
          if (!alreadyListed) {
            const firstReveal =
              Array.isArray(bt.reveals) && bt.reveals[0] && bt.reveals[0].fact_id
                ? String(bt.reveals[0].fact_id)
                : "";
            const fact = nameCtx.anchorNameMap.get(firstReveal);
            const beatMsg = _uiGetMessage("ol_issue_beat_result", {
              s: sIdx + 1,
              b: bIdx + 1,
              fact: fact || "",
            });
            // Câu nằm dưới tên nhóm "Nên xem" nên bỏ phần đầu ấy
            const what = beatMsg.title.replace(/^Nên xem: c/, "C");
            list.push({
              level: "observe",
              code: "beat_needs_result",
              text: fact ? `${what} ${beatMsg.body}` : what,
              loc: { sceneIdx: sIdx, beatIdx: bIdx },
            });
          }
        }
      });
    });
    return list;
  };

  /* ---------- Cất chỗ đã sửa ---------- */
  let edit = null; // phần đang sửa: {kind, index, part, node, values(), save(), start, done}
  let isStoreFailed = false;
  let savedAt = draft ? draft.saved_at : latestRun && latestRun.created_at;
  let saveMarkEl = null;

  const updateSaveMark = (play = false) => {
    if (!saveMarkEl) return;
    _uiUpdateSaveMark(saveMarkEl, {
      state: edit ? "dirty" : isStoreFailed ? "error" : "saved",
      timeText: edit
        ? _uiGetMessage("ol_editing", { part: edit.part }).title
        : isStoreFailed || !savedAt
          ? ""
          : formatTimeVi(savedAt),
      play,
      onRetry: () => keepDraft(true),
    });
  };

  const keepDraft = (play = false) => {
    outlineManuallyEdited = true;
    savedAt = new Date().toISOString();
    isStoreFailed = !_writeOutlineDraft(latestRun.id, {
      step_id: stepId,
      saved_at: savedAt,
      outline: workOutline,
      proposals: propState,
    });
    updateSaveMark(play);
  };

  _outlineEdits = {
    container,
    part: () => (edit && edit.values() !== edit.start ? edit.part : ""),
    isUnsaved: () => isStoreFailed || Boolean(edit && edit.values() !== edit.start),
  };

  /* ---------- Sửa từng phần, mỗi lúc một phần ---------- */
  const penId = (kind, index) => `ol-pen-${kind}${index < 0 ? "" : `-${index}`}`;

  const openEdit = (kind, index = -1) => {
    const form =
      kind === "goal"
        ? buildGoalForm()
        : kind === "time"
          ? buildTimeForm()
          : buildSceneForm(workOutline.scenes[index], index);
    edit = { kind, index, start: form.values(), ...form };
    // Enter ở ô một dòng thì lưu luôn, như một biểu mẫu
    edit.node.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter" || ev.isComposing || ev.target.tagName !== "INPUT") return;
      ev.preventDefault();
      saveEdit();
    });
    renderAll();
    const first = edit.node.querySelector("textarea");
    (first || edit.node.querySelector("input")).focus();
  };

  const closeEdit = () => {
    const id = penId(edit.kind, edit.index);
    edit = null;
    renderAll();
    document.getElementById(id)?.focus();
  };

  const saveEdit = () => {
    const wrongControl = edit.save();
    if (wrongControl) {
      wrongControl.focus();
      return;
    }
    const doneText = edit.done;
    const isScene = edit.kind === "scene";
    closeEdit();
    keepDraft(true);
    if (!isStoreFailed) showToast(doneText);
    if (isScene) refreshAddressNotes();
  };

  const makePen = (kind, index, label) => {
    if (edit) return null;
    const btn = _olButton("", "btn-icon", () => openEdit(kind, index));
    btn.id = penId(kind, index);
    btn.title = label;
    btn.setAttribute("aria-label", label);
    btn.appendChild(_uiCreateIcon("i-pen", "ic ic-sm"));
    if (kind === "scene") btn.setAttribute("data-ol-edit-scene", String(index));
    return btn;
  };

  const makeField = (labelText, infoKey, control, className = "") => {
    const label = _olEl("label", "f-label", labelText);
    label.htmlFor = control.id;
    const info = infoKey && _outlineMakeInfoBtn(infoKey, labelText);
    if (info) label.appendChild(info);
    return _olEl("div", `field ${className}`.trim(), label, control);
  };

  const makeGroup = (labelText, infoKey, node, className = "") => {
    const label = _olEl("span", "f-label", labelText);
    const info = infoKey && _outlineMakeInfoBtn(infoKey, labelText);
    if (info) label.appendChild(info);
    return _olEl("div", `field ${className}`.trim(), label, node);
  };

  const makeInput = (id, value, type = "text") => {
    const input = _olEl("input", "input");
    input.type = type;
    if (type === "number") input.step = "1";
    input.id = id;
    input.value = value;
    return input;
  };

  const makeTextarea = (id, value, rows = 2) => {
    const area = _olEl("textarea", "textarea autogrow");
    area.id = id;
    area.rows = rows;
    area.value = value;
    return area;
  };

  const makeSelect = (id, options, value) => _createProposalSelect(id, options, value);

  /** Báo lỗi ngay dưới ô; text rỗng thì xóa lỗi. Trả về ô khi có lỗi. */
  const markControl = (control, text) => {
    const errId = `${control.id}-err`;
    let err = control.parentNode.querySelector(".f-error");
    if (!text) {
      control.removeAttribute("aria-invalid");
      control.removeAttribute("aria-describedby");
      if (err) err.remove();
      return null;
    }
    if (!err) {
      err = _olEl("div", "f-error");
      err.id = errId;
      control.parentNode.appendChild(err);
    }
    err.textContent = text;
    control.setAttribute("aria-invalid", "true");
    control.setAttribute("aria-describedby", errId);
    return control;
  };

  const buildGoalForm = () => {
    const goal = makeTextarea("outline-goal-input", String(workOutline.chapter_goal || ""), 3);
    return {
      part: "mục tiêu chương",
      done: "Đã lưu mục tiêu.",
      node: _olEl("div", "ol-form", makeField("Chương này cần đi tới đâu?", "ol_goal", goal)),
      values: () => goal.value,
      save: () => {
        workOutline.chapter_goal = goal.value;
        return null;
      },
    };
  };

  const buildTimeForm = () => {
    const plan = workOutline.time_plan;
    const asText = (val) => (val === null || val === undefined ? "" : String(val));
    const days = makeInput("outline-gap-days", asText(plan.gap_days ?? 0), "number");
    const months = makeInput("outline-gap-months", asText(plan.gap_months), "number");
    const years = makeInput("outline-gap-years", asText(plan.gap_years), "number");
    for (const input of [days, months, years]) input.min = "0";
    const certainty = makeSelect(
      "outline-gap-certainty",
      [
        { value: "exact", label: "Chắc chắn" },
        { value: "approximate", label: "Ước chừng" },
      ],
      plan.certainty === "approximate" ? "approximate" : "exact"
    );
    return {
      part: "thời gian",
      done: "Đã lưu thời gian.",
      node: _olEl(
        "div",
        "ol-form",
        makeGroup(
          "Cách cuối chương trước",
          "ol_time",
          _olEl(
            "div",
            "ol-row4",
            makeField("Số ngày", null, days),
            makeField("Số tháng", null, months),
            makeField("Số năm", null, years),
            makeField("Khoảng cách này", null, certainty)
          )
        )
      ),
      values: () => JSON.stringify([days.value, months.value, years.value, certainty.value]),
      save: () => {
        const gapDays = _parseNonNegativeInt(days.value);
        const gapMonths = _parseOptionalNonNegativeInt(months.value);
        const gapYears = _parseOptionalNonNegativeInt(years.value);
        const complain = (control, value, unit) =>
          markControl(control, value === null ? _uiGetMessage("ol_gap_invalid", { unit }).title : "");
        const wrong = [
          complain(days, gapDays, "ngày"),
          complain(months, gapMonths, "tháng"),
          complain(years, gapYears, "năm"),
        ].find(Boolean);
        if (wrong) return wrong;
        plan.gap_days = gapDays;
        if (gapMonths > 0) plan.gap_months = gapMonths;
        else delete plan.gap_months;
        if (gapYears > 0) plan.gap_years = gapYears;
        else delete plan.gap_years;
        plan.certainty = certainty.value;
        return null;
      },
    };
  };

  const makeChipPicker = ({ picked, options, resolveName, addId, addLabel, placeholder, onChange }) => {
    const wrap = _olEl("div", "chips ol-chips");
    const draw = (isMoved) => {
      wrap.replaceChildren();
      picked.forEach((ref, idx) => {
        const name = resolveName(ref) || ref;
        const remove = _olButton("", "", () => {
          picked.splice(idx, 1);
          draw(true);
        });
        remove.setAttribute("aria-label", `Bỏ ${name}`);
        remove.appendChild(_uiCreateIcon("i-x", "ic ic-sm"));
        wrap.appendChild(_olEl("span", "chip", name, remove));
      });
      const rest = options.filter(([ref]) => !picked.includes(ref));
      if (rest.length > 0) {
        const add = makeSelect(
          addId,
          [{ value: "", label: placeholder }, ...rest.map(([value, label]) => ({ value, label }))],
          ""
        );
        add.setAttribute("aria-label", addLabel);
        add.addEventListener("change", () => {
          if (!add.value) return;
          picked.push(add.value);
          draw(true);
        });
        wrap.appendChild(add);
      }
      if (onChange) onChange();
      if (isMoved) (wrap.querySelector("select") || wrap.querySelector("button"))?.focus();
    };
    draw(false);
    return wrap;
  };

  const buildSceneForm = (scene, i) => {
    const purpose = makeTextarea(`outline-scene-aim-${i}`, String(scene.purpose || ""));
    const place = makeInput(`outline-scene-loc-${i}`, String(scene.location || ""));
    const timeOfDay = makeSelect(
      `outline-scene-tod-${i}`,
      _OUTLINE_TIME_OF_DAY_OPTIONS.map(({ value, label }) => ({ value, label: capitalize(label) })),
      String(scene.time_of_day || "morning")
    );
    const day = makeInput(
      `outline-scene-day-${i}`,
      String(_outlineDisplaySceneDay(scene.day_offset, chapter)),
      "number"
    );
    const flashback = makeInput(
      `outline-scene-flashback-${i}`,
      scene.flashback_day !== null && scene.flashback_day !== undefined
        ? String(scene.flashback_day)
        : "",
      "number"
    );
    const curPov = String(scene.pov || "");
    const people = activeCharsForLink.map((ch) => [`C-${ch.id}`, String(ch.name || "")]);
    const povOptions = people.map(([value, label]) => ({ value, label }));
    if (curPov && !people.some(([ref]) => ref === curPov)) {
      povOptions.push({ value: curPov, label: _outlineResolveCharName(curPov, nameCtx) || curPov });
    }
    const pov = makeSelect(`outline-scene-pov-${i}`, povOptions, curPov);

    const present = Array.isArray(scene.present) ? scene.present.slice() : [];
    const needPerson = _olEl("p", "ol-need", _uiGetMessage("ol_scene_need_person").title);
    const presentField = makeGroup(
      "Có mặt",
      "ol_cast",
      makeChipPicker({
        picked: present,
        options: people,
        resolveName: (ref) => _outlineResolveCharName(ref, nameCtx),
        addId: `outline-scene-add-char-${i}`,
        addLabel: "Thêm người có mặt",
        placeholder: "Thêm người…",
        onChange: () => {
          needPerson.hidden = present.length > 0;
        },
      }),
      "ol-wide3"
    );
    presentField.appendChild(needPerson);

    const lore = sceneLoreIds(scene);
    const loreField =
      loreTitles.size > 0
        ? makeGroup(
            "Thông tin thế giới dùng ở cảnh này",
            "ol_lore",
            makeChipPicker({
              picked: lore,
              options: Array.from(loreTitles),
              resolveName: (ref) => loreTitles.get(ref),
              addId: `outline-scene-add-lore-${i}`,
              addLabel: "Thêm mục thông tin thế giới",
              placeholder: "Thêm mục…",
            })
          )
        : null;

    const beats = Array.isArray(scene.beats) ? scene.beats : [];
    const beatFields = beats.map((beat, j) => {
      const setup = makeTextarea(`outline-beat-setup-${i}-${j}`, String(beat.setup || ""));
      const outcome = makeTextarea(
        `outline-beat-outcome-${i}-${j}`,
        typeof beat.outcome === "string" ? beat.outcome : ""
      );
      setup.setAttribute("aria-label", `Nhịp ${j + 1}, tình huống`);
      outcome.setAttribute("aria-label", `Nhịp ${j + 1}, kết quả, để trống là nhịp mở`);
      const row = _olEl(
        "div",
        "ol-beat-form",
        _olEl("span", "ol-beat-no", `Nhịp ${j + 1}`),
        _olEl("div", "", setup),
        _olEl("div", "", outcome)
      );
      row.id = `beat-${i}-${j}`;
      return { beat, setup, outcome, row };
    });
    const beatHead = _olEl(
      "div",
      "ol-beat-heads",
      _olEl("span", "f-label", "Tình huống", _outlineMakeInfoBtn("ol_sit", "Tình huống")),
      _olEl(
        "span",
        "f-label",
        "Kết quả (để trống là nhịp mở)",
        _outlineMakeInfoBtn("ol_res", "Kết quả")
      )
    );

    const simple = [purpose, place, timeOfDay, day, flashback, pov];
    return {
      part: `cảnh ${i + 1}`,
      done: _uiGetMessage("ol_scene_saved", { s: i + 1 }).title,
      node: _olEl(
        "div",
        "ol-form",
        _olEl("h3", "", _olEl("span", "ol-scene-no", `Cảnh ${i + 1} `), "Đang sửa"),
        makeField("Cảnh này để làm gì?", "ol_aim", purpose),
        _olEl(
          "div",
          "ol-row4",
          makeField("Nơi", "ol_where", place),
          makeField("Buổi", "ol_when", timeOfDay),
          makeField(dayLabel, "ol_day", day),
          makeField("Ngày hồi tưởng", null, flashback)
        ),
        _olEl("div", "ol-row4", makeField("Điểm nhìn", "ol_pov", pov), presentField),
        loreField,
        beatFields.length > 0 ? beatHead : null,
        ...beatFields.map((f) => f.row)
      ),
      values: () =>
        JSON.stringify([
          simple.map((control) => control.value),
          present,
          lore,
          beatFields.map((f) => [f.setup.value, f.outcome.value]),
        ]),
      save: () => {
        const rawDay = day.value.trim();
        const dayOffset = /^-?\d+$/.test(rawDay) ? parseInt(rawDay, 10) - baseStoryDay : -1;
        const flashbackDay = _parseOptionalSignedInt(flashback.value);
        const wrong = [
          markControl(day, dayOffset < 0 ? _uiGetMessage("ol_day_invalid").title : ""),
          markControl(
            flashback,
            flashbackDay.valid ? "" : _uiGetMessage("ol_flash_invalid").title
          ),
          ...beatFields.map((f) =>
            markControl(
              f.outcome,
              _beatRequiresOutcome(f.beat) && !f.outcome.value.trim()
                ? _uiGetMessage("ol_beat_needs_result").title
                : ""
            )
          ),
        ].find(Boolean);
        if (wrong) return wrong;

        scene.purpose = purpose.value;
        scene.location = place.value;
        scene.time_of_day = timeOfDay.value;
        scene.day_offset = dayOffset;
        scene.pov = pov.value;
        scene.present = present.slice();
        if (loreTitles.size > 0) scene.lore_ids = lore.slice();
        scene.flashback_day = flashbackDay.value;
        for (const { beat, setup, outcome } of beatFields) {
          const result = outcome.value.trim();
          beat.setup = setup.value;
          beat.mode = result ? "fixed" : "open";
          beat.outcome = result || null;
        }
        return null;
      },
    };
  };

  /* ---------- Khung nhắc: một dòng, bấm mới mở ---------- */
  let isNotesOpen = false;

  const refreshAddressNotes = async (terms = addressTerms) => {
    addressTerms = terms;
    const next = await _loadOutlineAddressNotes(
      chapter && chapter.book_id,
      workOutline,
      characters,
      terms
    );
    if (generation !== _outlineReviewGeneration || !container.isConnected) return;
    addressNotes = next;
    redraw();
  };

  /** Đặt xưng hô bằng đúng hộp của khu Nhân vật; xong thì chỉ tính lại lời nhắc. */
  const openAddressForm = async (note) => {
    const book = `/api/books/${chapter.book_id}`;
    let latest = 0;
    try {
      const chapters = await callApi(`${book}/chapters`);
      for (const ch of chapters) {
        if (!ch.deleted && ch.story_day_end != null) latest = Math.max(latest, ch.number);
      }
    } catch (_err) {
      return;
    }
    await _charAddressForm(
      {
        book,
        latest,
        reload: async () => {
          await refreshAddressNotes(await callApi(`${book}/address_terms`));
          // Nút vừa bấm đã biến khỏi danh sách, nên đưa con trỏ về khung nhắc sau khi hộp đóng
          setTimeout(() => document.getElementById("ol-notes-toggle")?.focus(), 0);
        },
      },
      { id: note.speaker_character_id, name: note.speaker_name },
      { id: note.listener_character_id, name: note.listener_name }
    );
  };

  const countNotes = (issues) => ({
    blockCount: issues.filter((it) => it.level === "block").length,
    observeCount: issues.filter((it) => it.level === "observe").length,
  });

  /** Chỉ kể loại có thật: "2 chỗ ưu tiên sửa và 3 chỗ nên xem", hay một trong hai. */
  const nameNotes = ({ blockCount, observeCount }) =>
    blockCount && observeCount
      ? _uiGetMessage("ol_notes_both", { k: blockCount, m: observeCount }).title
      : _uiGetMessage(blockCount ? "ol_notes_block" : "ol_notes_observe", { k: blockCount || observeCount }).title;

  const renderNotes = (issues) => {
    const { blockCount, observeCount } = countNotes(issues);
    if (blockCount + observeCount === 0) return null;
    const isPair = (it) => it.code === "address_term";
    const pairs = issues.filter(isPair);

    const toggle = _olButton("", "ol-notes-h", () => {
      isNotesOpen = !isNotesOpen;
      redraw();
    });
    toggle.id = "ol-notes-toggle";
    toggle.setAttribute("aria-expanded", isNotesOpen ? "true" : "false");
    toggle.appendChild(_uiCreateIcon("i-warn", "ic"));
    toggle.appendChild(
      _olEl(
        "span",
        "ol-notes-sum",
        _olEl("b", "", nameNotes({ blockCount, observeCount })),
        pairs.length ? `, ${_uiGetMessage("ol_notes_pairs", { c: pairs.length }).title}.` : "."
      )
    );
    toggle.appendChild(
      _olEl("span", "ol-notes-more", _uiGetMessage(isNotesOpen ? "ol_notes_close" : "ol_notes_open").title)
    );
    toggle.appendChild(_uiCreateIcon("i-down", "ic ic-sm"));
    const box = _olEl("section", `ol-notes${isNotesOpen ? " is-open" : ""}`, toggle);
    box.setAttribute("aria-label", "Chỗ cần xem trong dàn ý");
    if (!isNotesOpen) return box;

    const body = _olEl("div", "ol-notes-b");
    const makeList = (items) =>
      _olEl(
        "ul",
        "ol-notes-list",
        ...items.map((it) => {
          const row = _olEl("li", "", _olEl("p", "", it.text));
          if (it.loc) {
            const isBeat = it.loc.beatIdx !== null;
            row.appendChild(
              _olButton(isBeat ? "Đến nhịp này" : "Đến chỗ này", "link", () =>
                _outlineScrollToTarget(
                  isBeat ? `beat-${it.loc.sceneIdx}-${it.loc.beatIdx}` : `sc-${it.loc.sceneIdx}`
                )
              )
            );
          }
          return row;
        })
      );
    const lasting = issues.filter((it) => it.level === "block" && !isPair(it));
    if (lasting.length > 0) {
      body.appendChild(_olEl("h3", "", _uiGetMessage("ol_lvl_block").title));
      body.appendChild(makeList(lasting));
      body.appendChild(_olEl("p", "ol-hint", _uiGetMessage("ol_issues_after_retry").title));
    }
    if (pairs.length > 0) {
      const pairMsg = _uiGetMessage("ol_pairs");
      const issueMsg = _uiGetMessage("ol_issue_address");
      const hints = pairs.flatMap(({ note }) => note.hints || []);
      const isAllByAge = hints.length > 0 && hints.every((h) => h.isByAge);
      body.appendChild(_olEl("h3", "", pairMsg.title));
      body.appendChild(_olEl("p", "ol-hint", issueMsg.body));
      body.appendChild(
        _olEl(
          "ul",
          "ol-notes-list ol-pairs",
          ...pairs.map(({ note }) => {
            const set = _olButton(issueMsg.button, "link", () => openAddressForm(note));
            set.setAttribute("aria-label", `${issueMsg.button} ${note.speaker_name} với ${note.listener_name}`);
            return _olEl(
              "li",
              "",
              _olEl(
                "div",
                "",
                _olEl("b", "", `${note.speaker_name} và ${note.listener_name}`),
                ...(note.hints || []).map((h) =>
                  _olEl(
                    "small",
                    "",
                    `${h.from} xưng “${h.self}”, gọi ${h.to} là “${h.call}”`,
                    h.isByAge && !isAllByAge ? " (theo tuổi)" : ""
                  )
                )
              ),
              set
            );
          })
        )
      );
      if (isAllByAge) body.appendChild(_olEl("p", "ol-hint", pairMsg.body));
    }
    const observed = issues.filter((it) => it.level === "observe");
    if (observed.length > 0) {
      body.appendChild(_olEl("h3", "", _uiGetMessage("ol_lvl_observe").title));
      body.appendChild(makeList(observed));
    }
    box.appendChild(body);
    return box;
  };

  const showNotes = () => {
    isNotesOpen = true;
    renderAll();
    const toggle = document.getElementById("ol-notes-toggle");
    toggle.focus({ preventScroll: true });
    toggle.scrollIntoView({ block: "center" });
  };

  /* ---------- Đọc từng cảnh ---------- */
  const openSceneIdx = new Set();
  const capitalize = (text) => text.charAt(0).toUpperCase() + text.slice(1);
  const nameOf = (ref) => _outlineResolveCharName(ref, nameCtx);
  const makeRow = (term, text) =>
    _olEl("div", "", _olEl("dt", "", term), _olEl("dd", "", text));

  const renderBeat = (beat, i, j, isMore) => {
    const setup = _olEl("p", "", _outlineRenderTextClean(beat.setup, nameCtx));
    const li = _olEl("li", "", setup);
    li.id = `beat-${i}-${j}`;
    const outcome = String(beat.outcome || "").trim();
    if (outcome) {
      li.appendChild(
        _olEl(
          "p",
          "ol-result",
          _olEl("span", "sr", "Kết quả: "),
          _outlineRenderTextClean(outcome, nameCtx)
        )
      );
    } else if (_beatRequiresOutcome(beat)) {
      li.appendChild(_olEl("p", "ol-result is-missing", "Chưa có kết quả, mà nhịp này cần ghi kết quả."));
    } else {
      li.appendChild(_olEl("p", "ol-result is-open-end", _uiGetMessage("ol_beat_open_line").title));
    }
    if (!isMore) return li;

    const wants = (Array.isArray(beat.wants) ? beat.wants : [])
      .map((w) => {
        const want = String((w && w.want) || "").trim().replace(/\.$/, "");
        const who = w && w.who ? nameOf(w.who) : "";
        return who && want ? `${who}: ${want}` : who || want;
      })
      .filter(Boolean)
      .join("; ");
    const rows = [
      ["Muốn", wants],
      ["Để", _outlineRenderTextClean(beat.aim, nameCtx).trim()],
      // AI hay viết sẵn chữ "vì" ở đầu câu, mà nhãn đã ghi "Vì"
      ["Vì", _outlineRenderTextClean(beat.because, nameCtx).trim().replace(/^vì\s+/i, "")],
    ].filter(([, text]) => text);
    if (rows.length > 0) {
      li.appendChild(_olEl("dl", "ol-why", ...rows.map(([term, text]) => makeRow(term, text))));
    }
    return li;
  };

  const renderSceneView = (s, i) => {
    const isMore = openSceneIdx.has(i);
    const isParallel = Boolean(s.anchor && typeof s.anchor === "object");
    const isFlashback = s.flashback_day !== null && s.flashback_day !== undefined;
    const present = (Array.isArray(s.present) ? s.present : []).map(nameOf).filter(Boolean);
    const title = _olEl(
      "h3",
      "",
      _olEl("span", "ol-scene-no", `Cảnh ${i + 1} `),
      String(s.location || "")
    );
    const heading = _olEl(
      "div",
      "ol-title",
      title,
      i === 0 ? _outlineMakeInfoBtn("ol_scene", "Cảnh") : null
    );
    const li = _olEl(
      "li",
      "ol-scene",
      _olEl("header", "", heading, makePen("scene", i, `Sửa cảnh ${i + 1}`)),
      _olEl(
        "dl",
        "ol-sum",
        _olEl(
          "div",
          "",
          _olEl("dt", "sr", "Lúc"),
          _olEl(
            "dd",
            "",
            `${capitalize(_outlineFormatTimeOfDayLabel(s.time_of_day))}, ngày ${_outlineDisplaySceneDay(s.day_offset, chapter)}`
          )
        ),
        makeRow("Điểm nhìn: ", nameOf(s.pov) || "—"),
        makeRow("Có mặt: ", present.join(", ") || "—"),
        isParallel ? _olEl("div", "", _olEl("dd", "", "Có sự kiện song song")) : null,
        isFlashback ? _olEl("div", "", _olEl("dd", "", "Có hồi tưởng")) : null
      ),
      present.length === 0
        ? _olEl("p", "ol-need", _uiGetMessage("ol_scene_need_person").title)
        : null,
      _olEl("p", "ol-aim", _outlineRenderTextClean(s.purpose, nameCtx)),
      _olEl(
        "ol",
        "ol-beats",
        ...(Array.isArray(s.beats) ? s.beats : []).map((b, j) => renderBeat(b, i, j, isMore))
      )
    );
    if (isMore) {
      const loreTerm = _olEl("dt", "", "Thông tin thế giới dùng ở cảnh này");
      const loreInfo = _outlineMakeInfoBtn("ol_lore", "Thông tin thế giới dùng ở cảnh này");
      if (loreInfo) loreTerm.appendChild(loreInfo);
      li.appendChild(
        _olEl(
          "dl",
          "ol-extra",
          loreTitles.size > 0 && _olEl(
            "div",
            "",
            loreTerm,
            _olEl(
              "dd",
              "",
              sceneLoreIds(s).map((ref) => loreTitles.get(ref)).join(", ") || "Không có mục nào"
            )
          ),
          makeRow(
            "Sự kiện song song",
            isParallel
              ? nameCtx.anchorNameMap.get(s.anchor.id) || String(s.anchor.label || "").trim() || "Có"
              : "Không có"
          ),
          makeRow("Hồi tưởng", isFlashback ? `Về ngày ${s.flashback_day}` : "Không hồi tưởng")
        )
      );
    }
    const more = _olButton(
      _uiGetMessage(isMore ? "ol_scene_less" : "ol_scene_more").title,
      "link ol-more",
      () => {
        if (isMore) openSceneIdx.delete(i);
        else openSceneIdx.add(i);
        redraw();
      }
    );
    more.id = `ol-more-${i}`;
    more.setAttribute("aria-expanded", isMore ? "true" : "false");
    more.appendChild(_olEl("span", "sr", ` ${i + 1}`));
    li.appendChild(more);
    return li;
  };

  /* ---------- Đề xuất của AI: công tắc ngay trên dòng, mỗi lúc mở một mục ---------- */
  let openProposalKey = "";

  const findFirstReveal = (label) => {
    for (let s = 0; s < workOutline.scenes.length; s += 1) {
      const beats = Array.isArray(workOutline.scenes[s].beats) ? workOutline.scenes[s].beats : [];
      const b = beats.findIndex((beat) =>
        (Array.isArray(beat.reveals) ? beat.reveals : []).some(
          (r) => r && String(r.fact_id || "").trim() === label
        )
      );
      if (b >= 0) return { s: s + 1, b: b + 1 };
    }
    return null;
  };

  /** Ô nhập gắn thẳng vào một trường của đề xuất; đổi là cất ngay và chữ trên dòng đổi theo. */
  const bindProposal = (control, item, field, refreshHead) => {
    const eventName = control.tagName === "SELECT" ? "change" : "input";
    control.addEventListener(eventName, () => {
      item[field] = control.value;
      proposalErrorText = "";
      refreshHead();
      keepDraft();
    });
    return control;
  };

  const renderProposal = ({ key, titleOf, hintOf, isOn, makeControl, makeBody, note }) => {
    const isOpen = openProposalKey === key;
    const title = _olEl("b");
    const hint = _olEl("small");
    const refreshHead = () => {
      title.textContent = titleOf();
      hint.textContent = hintOf();
    };
    refreshHead();
    const head = _olButton("", "ol-prop-t", () => {
      openProposalKey = isOpen ? "" : key;
      redraw();
    });
    head.id = `ol-prop-${key}`;
    head.setAttribute("aria-expanded", isOpen ? "true" : "false");
    head.appendChild(title);
    head.appendChild(hint);
    const li = _olEl(
      "li",
      `ol-prop${isOn ? "" : " is-off"}${isOpen ? " is-open" : ""}`,
      _olEl("div", "ol-prop-h", head, makeControl()),
      note ? _olEl("p", "ol-need", note) : null
    );
    if (isOpen) {
      const body = _olEl("div", "ol-prop-b");
      for (const node of makeBody(refreshHead)) if (node) body.appendChild(node);
      li.appendChild(body);
    }
    return li;
  };

  const makeTake = (key, label, isOn, isLocked, onChange) => {
    const box = _olEl("input", "switch");
    box.type = "checkbox";
    box.id = `ol-take-${key}`;
    box.checked = isOn;
    box.disabled = isLocked;
    box.setAttribute("role", "switch");
    box.setAttribute("aria-label", label);
    box.addEventListener("change", () => {
      onChange(box.checked);
      proposalErrorText = "";
      keepDraft();
      redraw();
    });
    const wrap = _olEl(
      "label",
      `ol-take${isLocked ? " is-locked" : ""}`,
      _olEl("span", "", _uiGetMessage(isOn ? "ol_prop_take" : "ol_prop_skip").title),
      box
    );
    wrap.htmlFor = box.id;
    return wrap;
  };

  const listProposals = () => {
    const rows = [];
    const linkOptions = activeCharsForLink.map((ch) => ({
      value: String(ch.id),
      label: String(ch.name || ""),
    }));
    const linkName = (c) => (linkOptions.find((o) => o.value === c.linkId) || {}).label || "";

    for (const c of propState.chars) {
      const key = `char-${c.origIndex}`;
      rows.push({
        key,
        isOn: c.choice !== "no",
        titleOf: () => `Người mới: ${c.name}`,
        hintOf: () =>
          c.choice === "old"
            ? _uiGetMessage("ol_person_known", { name: linkName(c) }).title
            : c.note || "Chưa có phác họa ngắn",
        makeControl: () => {
          const options = [
            { value: "new", label: "Tạo người mới" },
            { value: "old", label: "Là người cũ" },
            { value: "no", label: "Không nhận" },
          ];
          const way = makeSelect(
            `ol-take-${key}`,
            linkOptions.length > 0 ? options : options.filter((o) => o.value !== "old"),
            c.choice
          );
          way.className = "input ol-way";
          way.setAttribute("aria-label", `Cách nhận ${c.name}`);
          way.addEventListener("change", () => {
            c.choice = way.value;
            // Chọn "Là người cũ" thì mở luôn ô chọn người, để không nhận nhầm người đứng đầu danh sách
            if (c.choice === "old") openProposalKey = key;
            keepDraft();
            redraw();
          });
          return way;
        },
        makeBody: (refreshHead) => {
          if (c.choice === "old") {
            return [
              makeField(
                "Là ai trong sách?",
                "ol_p_old",
                bindProposal(makeSelect(`outline-char-old-${c.origIndex}`, linkOptions, c.linkId), c, "linkId", refreshHead)
              ),
            ];
          }
          const about = _olEl("p", "ol-hint", UI_TEXT.info.ol_p_person[1]);
          return [about];
        },
      });
    }

    for (const th of propState.threads) {
      const key = `thread-${th.origIndex}`;
      const id = (name) => `outline-thread-${name}-${th.origIndex}`;
      rows.push({
        key,
        isOn: th.on,
        titleOf: () => `Tuyến mới: ${th.title || "Chưa có tên"}`,
        hintOf: () => th.question || "",
        makeControl: () =>
          makeTake(key, `Mở tuyến này: ${th.title}`, th.on, false, (on) => {
            th.on = on;
          }),
        makeBody: (refreshHead) => {
          const bind = (control, field) => bindProposal(control, th, field, refreshHead);
          return [
            _olEl(
              "div",
              "ol-row3",
              makeField("Tên tuyến", "ol_th_name", bind(makeInput(id("title"), th.title), "title")),
              makeField("Mức", "ol_th_level", bind(makeSelect(id("level"), _OUTLINE_THREAD_LEVEL_OPTIONS, th.level), "level")),
              makeField("Độ nặng", "ol_th_weight", bind(makeSelect(id("stakes"), _OUTLINE_THREAD_STAKES_OPTIONS, th.stakes), "stakes"))
            ),
            makeField("Câu hỏi của tuyến", "ol_th_q", bind(makeTextarea(id("question"), th.question), "question")),
          ];
        },
      });
    }

    for (const db of propState.debts) {
      const key = `debt-${db.origIndex}`;
      const id = (name) => `outline-debt-${name}-${db.origIndex}`;
      rows.push({
        key,
        isOn: db.on,
        titleOf: () => `Chi tiết cần nhớ: ${db.label || "Chưa có nhãn"}`,
        hintOf: () => db.content || "",
        note: db.blocked ? _uiGetMessage("ol_debt_cap").title : "",
        makeControl: () =>
          makeTake(key, `Nhận chi tiết này: ${db.label}`, db.on, db.blocked, (on) => {
            db.on = on;
          }),
        makeBody: (refreshHead) => {
          const bind = (control, field) => {
            control.disabled = db.blocked;
            return bindProposal(control, db, field, refreshHead);
          };
          return [
            db.blocked ? _olEl("p", "ol-hint", _uiGetMessage("ol_debt_cap").body) : null,
            _olEl(
              "div",
              "ol-row3",
              makeField("Nhãn", "ol_db_label", bind(makeInput(id("label"), db.label), "label")),
              makeField("Loại", "ol_db_kind", bind(makeSelect(id("kind"), _OUTLINE_DEBT_KIND_OPTIONS, db.kind), "kind")),
              makeField("Mức", "mn_lvl", bind(makeSelect(id("weight"), _OUTLINE_DEBT_WEIGHT_OPTIONS, db.weight), "weight"))
            ),
            makeField("Nội dung", "ol_db_content", bind(makeTextarea(id("content"), db.content), "content")),
          ];
        },
      });
    }

    for (const sf of propState.facts) {
      const key = `fact-${sf.origIndex}`;
      const reveal = findFirstReveal(sf.origLabel);
      rows.push({
        key,
        isOn: sf.on,
        titleOf: () => `Sự thật mới: ${sf.label || "Chưa có nhãn"}`,
        hintOf: () => sf.content || "",
        note: !sf.on && reveal ? _uiGetMessage("ol_fact_off", reveal).title : "",
        makeControl: () =>
          makeTake(key, `Nhận sự thật này: ${sf.label}`, sf.on, false, (on) => {
            sf.on = on;
          }),
        makeBody: (refreshHead) => {
          const bind = (control, field) => bindProposal(control, sf, field, refreshHead);
          return [
            makeField("Nhãn", "ol_fc_label", bind(makeInput(`outline-fact-label-${sf.origIndex}`, sf.label), "label")),
            makeField("Nội dung", "ol_fc_content", bind(makeTextarea(`outline-fact-content-${sf.origIndex}`, sf.content), "content")),
          ];
        },
      });
    }

    rows.push({
      key: "close-act",
      isOn: propState.closesAct,
      titleOf: () => "Đóng hồi sau chương này",
      hintOf: () =>
        propState.hasClosesAct
          ? "AI đề xuất chương này là chương cuối hồi."
          : "AI không đề xuất đóng hồi ở chương này.",
      makeControl: () =>
        makeTake("close-act", "Đóng hồi sau chương này", propState.closesAct, false, (on) => {
          propState.closesAct = on;
        }),
      makeBody: () => [
        _olEl("p", "", _uiGetMessage("ol_close_act", { n: chapNum, act: actNumber || "hiện tại" }).title),
      ],
    });
    return rows;
  };

  const renderProposals = (rows) => {
    const title = _olEl("h2", "", "Đề xuất của AI", _outlineMakeInfoBtn("ol_props", "Đề xuất của AI"));
    const sec = _olEl(
      "section",
      "ol-props",
      title,
      _olEl("p", "ol-hint", _uiGetMessage("ol_prop_note").title)
    );
    sec.id = "ol-props";
    if (proposalErrorText) {
      const err = _olEl("p", "f-error", proposalErrorText);
      err.setAttribute("role", "alert");
      sec.appendChild(err);
    }
    sec.appendChild(_olEl("ul", "ol-prop-list", ...rows.map(renderProposal)));
    return sec;
  };

  /* ---------- Duyệt ---------- */
  const handleApprove = async (approveBtn) => {
    if (approveBusy) return;
    approveBusy = true;
    approveBtn.disabled = true;
    proposalErrorText = "";
    const release = () => {
      approveBusy = false;
      approveBtn.disabled = false;
      approveBtn.textContent = "Duyệt và viết";
    };

    let wrongKey = "";
    const markWrong = (key) => {
      wrongKey = wrongKey || key;
    };
    const seenFactLabels = new Set();
    for (const th of propState.threads) {
      if (th.on && !th.title.normalize("NFC").trim()) markWrong(`thread-${th.origIndex}`);
    }
    for (const db of propState.debts) {
      if (db.on && (!db.label.normalize("NFC").trim() || !db.content.normalize("NFC").trim())) {
        markWrong(`debt-${db.origIndex}`);
      }
    }
    for (const sf of propState.facts) {
      const fl = sf.label.normalize("NFC").trim();
      const fc = sf.content.normalize("NFC").trim();
      if (sf.on && (!fl || !fc)) markWrong(`fact-${sf.origIndex}`);
      if (fl) {
        const folded = fl.toLowerCase();
        if (seenFactLabels.has(folded)) markWrong(`fact-${sf.origIndex}`);
        seenFactLabels.add(folded);
      }
    }
    if (wrongKey) {
      proposalErrorText = _outlineMakeMsg(
        "ol_prop_invalid",
        null,
        "Mục được nhận phải có tên và nội dung, và không trùng nhãn với mục khác."
      ).title;
      release();
      openProposalKey = wrongKey;
      renderAll();
      _outlineScrollToTarget("ol-props");
      document.getElementById(`ol-prop-${wrongKey}`)?.focus({ preventScroll: true });
      return;
    }

    for (let sIdx = 0; sIdx < workOutline.scenes.length; sIdx += 1) {
      const beats = Array.isArray(workOutline.scenes[sIdx].beats)
        ? workOutline.scenes[sIdx].beats
        : [];
      for (let bIdx = 0; bIdx < beats.length; bIdx += 1) {
        if (_beatRequiresOutcome(beats[bIdx]) && !String(beats[bIdx].outcome || "").trim()) {
          const msg = _outlineMakeMsg("ol_beat_needs_result", null, "Nhịp này cần có kết quả.");
          if (typeof showToast === "function") showToast(msg.title, true);
          _outlineScrollToTarget(`beat-${sIdx}-${bIdx}`);
          release();
          return;
        }
      }
    }

    if (typeof isEditorDirty === "function" && isEditorDirty()) {
      const unsavedMsg = _outlineMakeMsg(
        "ol_approve_unsaved",
        { n: chapNum },
        `Chương ${chapNum} còn chữ chưa lưu. Vẫn viết?`,
        "Bản AI viết sẽ thành phiên bản mới; chữ chưa lưu sẽ mất."
      );
      const okUnsaved =
        typeof _uiConfirm === "function"
          ? await _uiConfirm({
              title: unsavedMsg.title,
              body: unsavedMsg.body,
              confirmLabel: unsavedMsg.button || "Vẫn viết",
              cancelLabel: "Thôi",
              danger: true,
              trigger: approveBtn,
            })
          : false;
      if (!okUnsaved) {
        release();
        return;
      }
    }

    const curIssues = buildAllIssues();
    const { blockCount } = countNotes(curIssues);
    if (blockCount > 0 || (Array.isArray(remainingErrors) && remainingErrors.length > 0)) {
      const kCount = Math.max(blockCount, (remainingErrors && remainingErrors.length) || 0);
      const warnMsg = _outlineMakeMsg(
        "ol_approve_with_issues",
        { k: kCount },
        "Dàn ý còn chỗ chưa sửa. Vẫn duyệt và viết?",
        `Còn ${kCount} chỗ ưu tiên sửa. Nếu duyệt bây giờ, AI sẽ tự xử lý những chỗ đó theo cách nó đoán.`
      );
      const backLabel = _outlineMakeMsg("ol_approve_back", null, "Quay lại sửa").title;
      const okErr =
        typeof _uiConfirm === "function"
          ? await _uiConfirm({
              title: warnMsg.title,
              body: warnMsg.body,
              confirmLabel: warnMsg.button || "Vẫn duyệt và viết",
              cancelLabel: backLabel,
              trigger: approveBtn,
            })
          : false;
      if (!okErr) {
        release();
        return;
      }
    }

    const payloadOutline = JSON.parse(JSON.stringify(workOutline));
    if (!payloadOutline.proposals || typeof payloadOutline.proposals !== "object") {
      payloadOutline.proposals = {};
    }
    payloadOutline.proposals.closes_act = Boolean(propState.closesAct);

    const acceptedNames = [];
    const linkedNewCharacters = {};
    for (const c of propState.chars) {
      if (c.choice === "new" && c.name) {
        acceptedNames.push(c.name);
      } else if (c.choice === "old" && c.name && c.linkId) {
        const targetId = Number(c.linkId);
        if (Number.isInteger(targetId) && targetId >= 1) {
          linkedNewCharacters[c.name] = targetId;
        }
      }
    }

    const acceptedNewThreads = [];
    if (Array.isArray(payloadOutline.proposals.new_threads)) {
      for (const th of propState.threads) {
        const tTitle = th.title.normalize("NFC").trim();
        const tQuestion = th.question.normalize("NFC").trim();
        if (tTitle) {
          payloadOutline.proposals.new_threads[th.origIndex] = {
            title: tTitle,
            question: tQuestion,
            level: th.level,
            stakes: th.stakes,
          };
        }
        if (th.on && tTitle) acceptedNewThreads.push(tTitle);
      }
    }

    const acceptedNewDebts = [];
    if (Array.isArray(payloadOutline.proposals.new_debts)) {
      for (const db of propState.debts) {
        const dLabel = db.label.normalize("NFC").trim();
        const dContent = db.content.normalize("NFC").trim();
        if (dLabel && dContent) {
          payloadOutline.proposals.new_debts[db.origIndex] = {
            label: dLabel,
            content: dContent,
            kind: db.kind,
            weight: db.weight,
            long_running: db.longRunning,
            holder: db.holder,
          };
        }
        if (db.on && dLabel) acceptedNewDebts.push(dLabel);
      }
    }

    const acceptedNewFacts = [];
    const factLabelMap = {};
    if (Array.isArray(payloadOutline.proposals.new_facts)) {
      for (const sf of propState.facts) {
        const fLabel = sf.label.normalize("NFC").trim();
        const fContent = sf.content.normalize("NFC").trim();
        if (fLabel && fContent) {
          payloadOutline.proposals.new_facts[sf.origIndex] = {
            label: fLabel,
            content: fContent,
          };
          if (fLabel !== sf.origLabel) factLabelMap[sf.origLabel] = fLabel;
        }
        if (sf.on && fLabel) acceptedNewFacts.push(fLabel);
      }
    }

    if (Object.keys(factLabelMap).length > 0 && Array.isArray(payloadOutline.scenes)) {
      for (const sc of payloadOutline.scenes) {
        if (!sc || !Array.isArray(sc.beats)) continue;
        for (const bt of sc.beats) {
          if (!bt || typeof bt !== "object") continue;
          if (Array.isArray(bt.reveals)) {
            for (const rev of bt.reveals) {
              if (rev && typeof rev.fact_id === "string") {
                const nf = rev.fact_id.normalize("NFC").trim();
                if (Object.prototype.hasOwnProperty.call(factLabelMap, nf)) {
                  rev.fact_id = factLabelMap[nf];
                }
              }
            }
          }
          if (Array.isArray(bt.relies_on)) {
            for (const rel of bt.relies_on) {
              if (rel && typeof rel.fact_id === "string") {
                const nf = rel.fact_id.normalize("NFC").trim();
                if (Object.prototype.hasOwnProperty.call(factLabelMap, nf)) {
                  rel.fact_id = factLabelMap[nf];
                }
              }
            }
          }
        }
      }
    }

    approveBtn.textContent = _outlineMakeMsg("ol_approving", null, "Đang duyệt…").title;
    let finished = false;
    let mustReload = true;
    const runBoxTimer = setTimeout(() => {
      // Không cất được bản đang sửa thì chờ máy chủ trả lời, dựng lại màn bây giờ là mất chỗ sửa
      if (
        !finished &&
        !isStoreFailed &&
        generation === _outlineReviewGeneration &&
        container.isConnected
      ) {
        if (typeof renderWritingRunBox === "function" && runBox) {
          renderWritingRunBox(runBox, chapterId);
        }
        refreshOutlineReview();
      }
    }, 1000);

    try {
      const approvedRun = await callApi(`/api/writing_runs/${latestRun.id}/approve_outline`, {
        method: "POST",
        body: {
          outline: payloadOutline,
          accepted_new_characters: acceptedNames,
          linked_new_characters: linkedNewCharacters,
          accepted_new_threads: acceptedNewThreads,
          accepted_new_debts: acceptedNewDebts,
          accepted_new_facts: acceptedNewFacts,
        },
      });
      _forgetOutlineDraft(latestRun.id);
      _outlineEdits = null;
      if (approvedRun && typeof _syncWritingRunImmediate === "function") {
        _syncWritingRunImmediate(approvedRun);
      }
      if (container.isConnected) {
        showToast(_outlineMakeMsg("ol_approved", { n: chapNum }, "Đã duyệt dàn ý.").title);
      }
      container._onOutlineDone?.("approved", approvedRun);
    } catch (err) {
      if (err && err.status === 409) {
        const nw = _outlineMakeMsg("ol_not_waiting", null, "Lượt viết không còn ở bước chờ duyệt dàn ý.");
        showToast(nw.title, true);
      } else {
        // Duyệt hỏng mà lượt vẫn chờ thì giữ nguyên màn cùng mọi chỗ vừa sửa
        mustReload = generation !== _outlineReviewGeneration;
      }
    } finally {
      finished = true;
      clearTimeout(runBoxTimer);
      release();
      if (mustReload) _reloadOutlineScreen(chapterId, runBox);
      else redraw();
    }
  };

  /* ---------- Cả màn ---------- */
  let isNavOpen = window.innerWidth > 1180;

  const renderNav = (issues, proposalCount) => {
    const levelAt = (sceneIdx) => {
      const here = issues.filter((it) => it.loc && it.loc.sceneIdx === sceneIdx);
      return here.some((it) => it.level === "block") ? "block" : here.length > 0 ? "observe" : "";
    };
    const items = [
      ["ol-goal", "Chương này cần đi tới đâu"],
      ...workOutline.scenes.map((sc, i) => {
        const place = String((sc && sc.location) || "").split(",")[0].trim();
        return [`sc-${i}`, `Cảnh ${i + 1}${place ? `, ${place}` : ""}`, levelAt(i)];
      }),
      ["ol-end", "Chương kết ở đâu"],
      ["ol-props", `Đề xuất của AI (${proposalCount})`],
    ];
    const list = _olEl("ol");
    for (const [id, label, level] of items) {
      const go = _olButton(label, "", () => _outlineScrollToTarget(id));
      if (level) {
        const why = level === "block" ? "Có chỗ ưu tiên sửa" : "Có chỗ nên xem";
        const mark = _olEl("span", `ol-nav-mark ${level}`, _uiCreateIcon("i-warn", "ic ic-sm"), _olEl("span", "sr", why));
        mark.title = why;
        go.appendChild(mark);
      }
      list.appendChild(_olEl("li", "", go));
    }
    const fold = _olEl("details", "", _olEl("summary", "", "Trong dàn ý"), list);
    fold.open = isNavOpen;
    fold.addEventListener("toggle", () => {
      isNavOpen = fold.open;
    });
    const nav = _olEl("nav", "ol-nav", fold);
    nav.setAttribute("aria-label", "Các phần của dàn ý");
    return nav;
  };

  const renderGoal = () => {
    const sec = _olEl("section", "ol-goal");
    sec.id = "ol-goal";
    if (edit && edit.kind === "goal") {
      sec.appendChild(edit.node);
    } else {
      sec.appendChild(
        _olEl(
          "div",
          "ol-title",
          _olEl("h2", "", "Chương này cần đi tới đâu?"),
          _outlineMakeInfoBtn("ol_goal", "Chương này cần đi tới đâu"),
          makePen("goal", -1, "Sửa mục tiêu chương")
        )
      );
      sec.appendChild(_olEl("p", "ol-goal-t", _outlineRenderTextClean(workOutline.chapter_goal, nameCtx)));
    }
    if (edit && edit.kind === "time") {
      sec.appendChild(edit.node);
    } else {
      sec.appendChild(
        _olEl(
          "div",
          "ol-gap",
          _olEl("span", "", `${_outlineFormatGapSummary(workOutline.time_plan)}.`),
          _outlineMakeInfoBtn("ol_time", "Thời gian"),
          makePen("time", -1, "Sửa thời gian")
        )
      );
    }
    return sec;
  };

  const renderScenes = () => {
    const list = _olEl("ol", "ol-scenes");
    workOutline.scenes.forEach((s, i) => {
      const isEditing = Boolean(edit && edit.kind === "scene" && edit.index === i);
      const li = isEditing ? _olEl("li", "ol-scene is-editing", edit.node) : renderSceneView(s, i);
      li.id = `sc-${i}`;
      li.dataset.stop = isEditing ? "now" : "todo";
      li.dataset.stopY = isEditing ? "30" : "22";
      list.appendChild(li);
    });
    const ending = workOutline.ends_on;
    const end = _olEl(
      "li",
      "ol-scene",
      _olEl(
        "div",
        "ol-title",
        _olEl("h3", "", "Chương kết ở đâu?"),
        _outlineMakeInfoBtn("ol_end", "Chương kết ở đâu")
      ),
      _olEl("p", "ol-end-t", _outlineRenderTextClean(ending.text, nameCtx)),
      ending.kind ? _olEl("p", "ol-hint", `Kiểu kết: ${ending.kind}.`) : null
    );
    end.id = "ol-end";
    end.dataset.stop = "todo";
    end.dataset.stopY = "22";
    list.appendChild(end);
    _uiMakeRiver(list);
    return list;
  };

  const renderNextLine = ({ blockCount, observeCount }) => {
    const params = {
      n: chapNum,
      notes: nameNotes({ blockCount, observeCount }),
      what: edit ? edit.part : "",
    };
    const state = edit ? "editing" : blockCount + observeCount > 0 ? "has_issues" : "clean";
    // Nút Duyệt nằm ở thanh đáy, luôn thấy, nên dòng này chỉ nói
    const rule = { ..._uiSelectNext("outline", new Set([state]), params), button: null, calm: true };
    return _uiRenderNextBar({ screenKey: "outline", rule, params });
  };

  const renderBar = ({ blockCount, observeCount }) => {
    saveMarkEl = _olEl("span", "save");
    saveMarkEl.id = "ol-save";
    saveMarkEl.setAttribute("role", "status");
    updateSaveMark();
    const bar = _olEl("div", "ol-bar", saveMarkEl);
    bar.setAttribute("role", "group");
    bar.setAttribute("aria-label", "Duyệt dàn ý");

    if (edit) {
      const saveBtn = _olButton(edit.kind === "scene" ? "Lưu cảnh" : "Lưu", "btn btn-primary", saveEdit);
      const cancelBtn = _olButton("Thôi", "btn", closeEdit);
      bar.appendChild(_olEl("div", "ol-bar-btns", cancelBtn, saveBtn));
      return bar;
    }

    const counts = [
      blockCount ? _uiGetMessage("ol_notes_block", { k: blockCount }).title : "",
      observeCount ? _uiGetMessage("ol_notes_observe", { k: observeCount }).title : "",
    ].filter(Boolean);
    if (counts.length > 0) bar.appendChild(_olButton(counts.join(", "), "link", showNotes));

    const askRedo = _uiGetMessage("ol_ai_redo");
    const askPack = _uiGetMessage("ask_ai_pack");
    const askCalls = _uiGetMessage("ask_ai_calls");
    const askBtn = _uiRenderAskAi([
      {
        label: askRedo.title,
        hint: askRedo.body,
        icon: "i-refresh",
        onClick: () =>
          _openOutlineRedoDialog({
            container,
            chapterId,
            chapNum,
            latestRun,
            runBox,
            trigger: askBtn,
            isEdited: outlineManuallyEdited,
          }),
      },
      {
        label: askPack.title,
        hint: askPack.body,
        icon: "i-eye",
        onClick: () => container._onOutlineDone?.("open_pack", askBtn),
      },
      {
        label: askCalls.title,
        hint: askCalls.body,
        icon: "i-pulse",
        onClick: () => navigateTo(`#/books/${chapter.book_id}/writing_steps`),
      },
    ]);
    askBtn.id = "ol-ask-ai";
    askBtn.title = _uiGetMessage("ask_ai_outline", { n: chapNum }).title;

    const approveBtn = _olButton("", "btn btn-primary", handleApprove);
    approveBtn.id = "ol-approve";
    approveBtn.textContent = "Duyệt và viết";
    if (approveBusy) {
      approveBtn.disabled = true;
      approveBtn.textContent = _uiGetMessage("ol_approving").title;
    }
    bar.appendChild(_olEl("div", "ol-bar-btns", askBtn, approveBtn));
    return bar;
  };

  const renderAll = () => {
    _useOutlineScreen(container);
    const issues = buildAllIssues();
    const counts = countNotes(issues);
    const proposalRows = listProposals();

    const bookId = chapter ? chapter.book_id : "";
    const crumbs = [];
    if (bookTitle) crumbs.push({ label: bookTitle, href: `#/books/${bookId}` });
    if (actLabel) crumbs.push(actLabel);
    crumbs.push({
      label: `Chương ${chapNum}`,
      href: `#/chapters/${chapterId}/edit`,
      onClick: () => container._onOutlineDone?.("open_editor"),
    });
    container.appendChild(
      _uiRenderPageHead({
        crumbs,
        title: `Dàn ý chương ${chapNum}`,
        stageTag: _uiGetMessage("ol_tag_waiting").title,
      })
    );
    container.appendChild(renderNextLine(counts));

    const main = _olEl(
      "div",
      "ol-main",
      edit ? null : renderNotes(issues),
      renderGoal(),
      renderScenes(),
      renderProposals(proposalRows)
    );
    container.appendChild(_olEl("div", "ol-body", main, renderNav(issues, proposalRows.length)));
    container.appendChild(renderBar(counts));
    container.querySelectorAll("textarea.autogrow").forEach(_uiAutoGrowTextarea);
  };

  const redraw = () => _uiKeepFocus(container, renderAll);

  renderAll();
}

async function renderOutlineReview(container, chapterId, runBox, options = null) {
  if (!container) return;
  if (options && typeof options.onDone === "function") {
    container._onOutlineDone = options.onDone;
  } else if (options !== null && options !== undefined && typeof options === "object" && !options.onDone) {
    container._onOutlineDone = null;
  }
  if (_outlineReviewChapterId !== chapterId || _outlineReviewContainer !== container) {
    _outlineRenderedRunKey = null;
  }
  _outlineReviewContainer = container;
  _outlineReviewChapterId = chapterId;
  _outlineReviewRunBox = runBox;
  if (container._isRedoing === "sending") return;
  _outlineReviewGeneration += 1;
  const generation = _outlineReviewGeneration;
  const isStale = () => generation !== _outlineReviewGeneration || !container.isConnected;
  const showLoadError = () => {
    if (isStale()) return;
    _outlineEdits = null;
    _renderOutlineLoadError(container, () => renderOutlineReview(container, chapterId, runBox));
  };

  let chapter = null;
  let runs = null;
  try {
    [chapter, runs] = await Promise.all([
      callApi(`/api/chapters/${chapterId}`),
      callApi(`/api/chapters/${chapterId}/writing_runs`),
    ]);
  } catch (_err) {
    showLoadError();
    return;
  }

  if (isStale()) return;

  container._latestChapter = chapter;

  const runList = Array.isArray(runs) ? runs : [];
  const latestRun = runList.length > 0 ? runList[0] : null;

  const isDrawingAgain = Boolean(container._isRedoing);
  if (!latestRun || !_OUTLINE_RUNNING_STATUSES.has(latestRun.status)) container._isRedoing = false;
  // Đã qua bước duyệt thì bản sửa của dàn ý không còn việc gì
  if (latestRun && latestRun.status !== "awaiting_outline_approval" && latestRun.status !== "error") {
    _forgetOutlineDraft(latestRun.id);
  }

  if (!latestRun || latestRun.status === "done" || latestRun.status === "error") {
    // Lập lại dàn ý mà lượt mới hỏng thì về trang viết, nơi có lời báo lỗi và nút chạy tiếp
    if (isDrawingAgain) container._onOutlineDone?.("redo_failed");
    _outlineRenderedRunKey = _getOutlineSyncKey(latestRun);
    _renderOutlineStateA(container, chapterId, runBox, generation, chapter);
    return;
  }

  if (_OUTLINE_RUNNING_STATUSES.has(latestRun.status)) {
    _outlineRenderedRunKey = _getOutlineSyncKey(latestRun);
    _renderOutlineStateC(container);
    return;
  }

  if (latestRun.status === "awaiting_outline_approval") {
    const redoOptions = { container, chapterId, chapNum: chapter.number, latestRun, runBox };
    let steps = null;
    try {
      steps = await callApi(`/api/writing_steps?chapter_id=${chapterId}`);
    } catch (_err) {
      showLoadError();
      return;
    }
    if (isStale()) return;

    const stepItem = Array.isArray(steps)
      ? steps.find(
          (item) =>
            item &&
            item.writing_run_id === latestRun.id &&
            item.role === "outline" &&
            item.error === ""
        )
      : null;
    if (!stepItem) {
      _outlineRenderedRunKey = _getOutlineSyncKey(latestRun);
      _outlineEdits = null;
      _renderOutlineUnreadable(container, redoOptions);
      return;
    }

    let detail = null;
    try {
      detail = await callApi(`/api/writing_steps/${stepItem.id}`);
    } catch (_err) {
      showLoadError();
      return;
    }
    if (isStale()) return;

    const gateResults =
      detail && Array.isArray(detail.gate_results_json)
        ? detail.gate_results_json
        : [];
    const firstGate = gateResults.length > 0 ? gateResults[0] : null;
    const rawNormalized = firstGate ? firstGate.normalized_outline : null;
    const hasNormalizedOutline =
      rawNormalized !== null &&
      typeof rawNormalized === "object" &&
      !Array.isArray(rawNormalized);
    const outline = hasNormalizedOutline
      ? rawNormalized
      : _parseOutlineStepOutput(detail ? detail.output_text : null);
    if (!outline) {
      _outlineRenderedRunKey = _getOutlineSyncKey(latestRun);
      _outlineEdits = null;
      _renderOutlineUnreadable(container, redoOptions);
      return;
    }

    const remainingErrors =
      firstGate &&
      firstGate.result === "fell_back" &&
      Array.isArray(firstGate.errors)
        ? firstGate.errors
        : [];
    const warnings =
      firstGate && Array.isArray(firstGate.warnings) ? firstGate.warnings : [];

    let characters = [];
    let threads = [];
    try {
      [characters, threads] = await Promise.all([
        callApi(`/api/books/${chapter.book_id}/characters`),
        callApi(`/api/books/${chapter.book_id}/plot_threads`),
      ]);
    } catch (_err) {
      showLoadError();
      return;
    }
    if (isStale()) return;

    let addressTerms = null;
    let settingProfile = null;
    let foreshadows = [];
    let storyFacts = [];
    let loreEntries = [];
    let bookTitle = "";
    let actLabel = "";
    let actNumber = "";
    const goals = [];
    try {
      const [addrResp, spResp, fsResp, sfResp, bookResp, overviewResp, loreResp] = await Promise.all([
        fetch(`/api/books/${chapter.book_id}/address_terms`, {
          credentials: "same-origin",
        }),
        fetch(`/api/books/${chapter.book_id}/setting_profile`, {
          credentials: "same-origin",
        }),
        fetch(`/api/books/${chapter.book_id}/foreshadows`, {
          credentials: "same-origin",
        }),
        fetch(`/api/books/${chapter.book_id}/story_facts`, {
          credentials: "same-origin",
        }),
        fetch(`/api/books/${chapter.book_id}`, {
          credentials: "same-origin",
        }).catch(() => null),
        fetch(`/api/books/${chapter.book_id}/overview`, {
          credentials: "same-origin",
        }).catch(() => null),
        fetch(`/api/books/${chapter.book_id}/lore_entries`, {
          credentials: "same-origin",
        }).catch(() => null),
      ]);
      if (bookResp && bookResp.ok) {
        const bData = await bookResp.json();
        if (bData && bData.title) bookTitle = String(bData.title);
      }
      if (overviewResp && overviewResp.ok) {
        const acts = (await overviewResp.json())?.plot_units || [];
        const hit = acts.find((act) => act.chapters?.some((c) => Number(c.id) === Number(chapter.id)));
        if (hit) {
          actNumber = hit.act_number;
          actLabel = hit.display_title;
        }
      }
      if (loreResp && loreResp.ok) {
        const data = await loreResp.json();
        if (Array.isArray(data)) loreEntries = data;
      }
      if (addrResp.ok) {
        const data = await addrResp.json();
        if (Array.isArray(data)) addressTerms = data;
      }
      if (spResp.ok) {
        settingProfile = await spResp.json();
      }
      if (fsResp.ok) {
        const data = await fsResp.json();
        if (Array.isArray(data)) foreshadows = data;
      }
      if (sfResp.ok) {
        const data = await sfResp.json();
        if (Array.isArray(data)) storyFacts = data;
      }
      const goalPovIds = new Set();
      for (const sc of Array.isArray(outline.scenes) ? outline.scenes : []) {
        if (
          sc &&
          sc.anchor &&
          typeof sc.anchor === "object" &&
          sc.anchor.kind === "goal"
        ) {
          const mPov = /^C-(\d+)$/.exec(String(sc.pov ?? "").trim());
          if (mPov) goalPovIds.add(mPov[1]);
        }
      }
      if (goalPovIds.size > 0) {
        const goalLists = await Promise.all(
          Array.from(goalPovIds).map(async (cid) => {
            try {
              const gResp = await fetch(
                `/api/characters/${cid}/character_goals`,
                { credentials: "same-origin" }
              );
              if (!gResp.ok) return [];
              const gData = await gResp.json();
              return Array.isArray(gData) ? gData : [];
            } catch (_err) {
              return [];
            }
          })
        );
        for (const list of goalLists) {
          for (const g of list) goals.push(g);
        }
      }
    } catch (_err) {
      showLoadError();
      return;
    }
    if (isStale()) return;

    const draft = _readOutlineDraft(latestRun.id, stepItem.id);
    const addressNotes = await _loadOutlineAddressNotes(
      chapter.book_id,
      draft ? draft.outline : outline,
      characters,
      addressTerms
    );
    if (isStale()) return;

    _outlineRenderedRunKey = _getOutlineSyncKey(latestRun);
    _renderOutlineStateB(
      container,
      chapterId,
      runBox,
      latestRun,
      outline,
      remainingErrors,
      warnings,
      characters,
      threads,
      generation,
      {
        settingProfile,
        foreshadows,
        storyFacts,
        goals,
        loreEntries,
        bookTitle,
        actLabel,
        actNumber,
        addressTerms,
        addressNotes,
        draft,
        stepId: stepItem.id,
      }
    );
    if (isDrawingAgain) showToast(_uiGetMessage("ol_redo_done").title);
    return;
  }

  _outlineRenderedRunKey = _getOutlineSyncKey(latestRun);
  _renderOutlineStateA(container, chapterId, runBox, generation, chapter);
}

function refreshOutlineReview() {
  if (
    _outlineReviewContainer &&
    _outlineReviewContainer.isConnected &&
    _outlineReviewChapterId !== null
  ) {
    renderOutlineReview(
      _outlineReviewContainer,
      _outlineReviewChapterId,
      _outlineReviewRunBox
    );
  }
}
