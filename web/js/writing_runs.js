/* ==========================================================================
   writing_runs.js — Ô lượt viết 7 bước trên trang viết theo GĐ8b-NV03 (Q236 (3))
   ========================================================================== */

const _WRITING_RUN_STEPS = [
  { status: "outlining", label: "Lập dàn ý", runningLabel: "Đang lập dàn ý" },
  {
    status: "awaiting_outline_approval",
    label: "Bạn duyệt dàn ý",
    runningLabel: "Chờ bạn duyệt dàn ý",
  },
  {
    status: "briefing",
    label: "Chuẩn bị cảnh",
    runningLabel: "Đang chuẩn bị cảnh",
  },
  { status: "drafting", label: "Viết chương", runningLabel: "Đang viết chương" },
  {
    status: "refining",
    label: "Sửa văn",
    runningLabel: "Đang sửa văn",
  },
  {
    status: "summarizing",
    label: "Biên niên",
    runningLabel: "Đang ghi biên niên",
  },
  {
    status: "updating_state",
    label: "Cập nhật sổ truyện",
    runningLabel: "Đang cập nhật sổ truyện",
  },
];

const _WRITING_RUN_RUNNING_STATUSES = new Set([
  "outlining",
  "briefing",
  "drafting",
  "refining",
  "summarizing",
  "updating_state",
]);

const _WRITING_RUN_STOPPED_MESSAGE = "Đã dừng theo yêu cầu.";
const _WRITING_RUN_POLL_RUNNING_MS = 2500;
const _WRITING_RUN_RESUME_POLL_MS = 1000;
const _WRITING_RUN_WAITING_DELAYS_MS = [8000, 15000, 30000];
const _WRITING_RUN_ERROR_DELAYS_MS = [3000, 6000, 12000, 24000, 30000];
const _WRITING_RUN_MAX_POLL_MS = 30000;

let _writingRunGeneration = 0;
let _writingRunPollTimer = null;
let _writingRunElapsedTimer = null;
let _writingRunVisibilityHandler = null;
let _writingRunContainer = null;
let _writingRunChapterId = null;
let _pendingWritingRunActionId = null;
let _pendingWritingRunFallback = false;
let _lastWritingRunsSignature = "";
let _lastWritingRunsSnapshot = [];
let _lastChapterRunState = { chapterId: null, wasRunning: false };
let _lastCompletedRunByChapter = new Map();
let _lastOutlineSyncRunKey = null;
let _waitingPollIndex = 0;
let _transientErrorPollIndex = 0;
let _pollingStoppedPermanent = false;
let _writingRunUpdateListener = null;
let _writingRunChapterContext = null;
const _observedRunStatuses = new Map();

function _setWritingRunUpdateListener(fn) {
  _writingRunUpdateListener = typeof fn === "function" ? fn : null;
}

function _setWritingRunChapterContext(ctx) {
  _writingRunChapterContext = ctx && typeof ctx === "object" ? ctx : null;
}

function _isRunningStepStatus(status) {
  return _WRITING_RUN_RUNNING_STATUSES.has(status);
}

function _clearWritingRunPollTimer() {
  if (_writingRunPollTimer !== null) {
    clearTimeout(_writingRunPollTimer);
    _writingRunPollTimer = null;
  }
}

function _clearWritingRunElapsedTimer() {
  if (_writingRunElapsedTimer !== null) {
    clearTimeout(_writingRunElapsedTimer);
    _writingRunElapsedTimer = null;
  }
}

function _clearWritingRunVisibilityListener() {
  if (
    _writingRunVisibilityHandler &&
    typeof document !== "undefined" &&
    typeof document.removeEventListener === "function"
  ) {
    document.removeEventListener("visibilitychange", _writingRunVisibilityHandler);
  }
  _writingRunVisibilityHandler = null;
}

function _computeAdaptivePollDelayMs(runs) {
  if (_pendingWritingRunActionId !== null) {
    return _WRITING_RUN_RESUME_POLL_MS;
  }
  const list = Array.isArray(runs) ? runs : [];
  const hasRunning = list.some((item) => item && _isRunningStepStatus(item.status));
  const hasWaiting = list.some(
    (item) => item && item.status === "awaiting_outline_approval"
  );
  let baseMs = null;
  if (hasRunning) {
    _waitingPollIndex = 0;
    baseMs = _WRITING_RUN_POLL_RUNNING_MS;
  } else if (hasWaiting) {
    const idx = Math.min(_waitingPollIndex, _WRITING_RUN_WAITING_DELAYS_MS.length - 1);
    baseMs = _WRITING_RUN_WAITING_DELAYS_MS[idx];
    _waitingPollIndex += 1;
  }
  if (baseMs === null) {
    return null;
  }
  const isHidden =
    typeof document !== "undefined" && Boolean(document.hidden);
  if (isHidden) {
    return Math.min(_WRITING_RUN_MAX_POLL_MS, baseMs * 3);
  }
  return baseMs;
}

function _scheduleWritingRunPoll(container, chapterId, generation, delayMs) {
  _clearWritingRunPollTimer();
  if (
    _pollingStoppedPermanent ||
    delayMs === null ||
    generation !== _writingRunGeneration ||
    !container.isConnected
  ) {
    return;
  }
  _writingRunPollTimer = setTimeout(() => {
    _writingRunPollTimer = null;
    if (
      _pollingStoppedPermanent ||
      generation !== _writingRunGeneration ||
      !container.isConnected
    ) {
      return;
    }
    _fetchAndRenderWritingRuns(container, chapterId, generation, {
      silentError: true,
    });
  }, delayMs);
}

function _isRunStopped(run) {
  if (!run || run.status !== "error") return false;
  return (
    run.error_kind === "stopped" ||
    run.error_code === "ai_err_stopped" ||
    run.error === _WRITING_RUN_STOPPED_MESSAGE
  );
}

function _isRunServerOff(run) {
  if (!run || run.status !== "error") return false;
  return (
    run.interrupted_at_startup === true ||
    run.error_kind === "interrupted_at_startup" ||
    run.error_code === "interrupted_at_startup"
  );
}

function _resolveWritingRunStepInfo(run) {
  if (!run || typeof run !== "object") {
    return {
      stepNumber: 1,
      totalSteps: _WRITING_RUN_STEPS.length,
      stepDef: _WRITING_RUN_STEPS[0],
      stepIndex: 0,
      isError: false,
      isStopped: false,
      isServerOff: false,
      isWaiting: false,
      isDone: false,
      isRunning: false,
    };
  }
  const status = String(run.status || "");
  const isError = status === "error";
  const isDone = status === "done";
  const isWaiting = status === "awaiting_outline_approval";
  const isRunning = _isRunningStepStatus(status);
  // Luật D554: khi lượt đang chạy, luôn lấy bước hiện tại `status`, bỏ qua lỗi cũ ở `failed_status`.
  const targetStatus = isError ? run.failed_status : status;
  let stepIndex = _WRITING_RUN_STEPS.findIndex(
    (item) => item.status === targetStatus
  );
  if (isDone) {
    stepIndex = _WRITING_RUN_STEPS.length - 1;
  } else if (stepIndex < 0) {
    stepIndex = 0;
  }
  return {
    stepNumber: stepIndex + 1,
    totalSteps: _WRITING_RUN_STEPS.length,
    stepDef: _WRITING_RUN_STEPS[stepIndex],
    stepIndex,
    isError,
    isStopped: _isRunStopped(run),
    isServerOff: _isRunServerOff(run),
    isWaiting,
    isDone,
    isRunning,
  };
}

function _computeRunStepStates(run, hasWrittenText = false) {
  if (!run) {
    if (hasWrittenText) {
      return _WRITING_RUN_STEPS.map(() => "done");
    }
    return _WRITING_RUN_STEPS.map(() => "todo");
  }
  if (Array.isArray(run.step_states) && run.step_states.length === _WRITING_RUN_STEPS.length) {
    return run.step_states.map((step) => step.state);
  }
  const info = _resolveWritingRunStepInfo(run);
  if (info.isDone) {
    return _WRITING_RUN_STEPS.map(() => "done");
  }
  if (info.isRunning) {
    // D554: bước đang chạy là "now", trước đó "done", sau đó "todo" (không còn "err" cũ)
    return _WRITING_RUN_STEPS.map((_s, idx) =>
      idx < info.stepIndex ? "done" : idx === info.stepIndex ? "now" : "todo"
    );
  }
  if (info.isWaiting) {
    return _WRITING_RUN_STEPS.map((_s, idx) =>
      idx === 0 ? "done" : idx === 1 ? "wait" : "todo"
    );
  }
  if (info.isError) {
    return _WRITING_RUN_STEPS.map((_s, idx) =>
      idx < info.stepIndex ? "done" : idx === info.stepIndex ? "err" : "todo"
    );
  }
  return _WRITING_RUN_STEPS.map(() => "todo");
}

function _getRunStepStartMs(run) {
  const startMs = Date.parse(run.step_start_at);
  return Number.isFinite(startMs) ? startMs : Date.now();
}

function _msgText(key, params, fallbackTitle = "", fallbackBody = "") {
  if (typeof _uiGetMessage === "function") {
    const m = _uiGetMessage(key, params);
    if (m && typeof m === "object") {
      return {
        title: m.title || fallbackTitle,
        body: m.body || fallbackBody,
        button: m.button || "",
      };
    }
  }
  return { title: fallbackTitle, body: fallbackBody, button: "" };
}

function _formatRunElapsedText(startMs) {
  if (typeof _uiFormatElapsedVi === "function") {
    return _uiFormatElapsedVi(startMs) || "0 giây";
  }
  const sec = Math.max(0, Math.floor((Date.now() - startMs) / 1000));
  const min = Math.floor(sec / 60);
  const rem = sec % 60;
  return min > 0 ? `${min} phút ${rem} giây` : `${rem} giây`;
}

function _buildOutlineSyncRunKey(run) {
  if (!run || !run.id || run.status === "done") {
    return "";
  }
  return `${run.id}:${run.status}`;
}

function _buildWritingRunsSignature(runs, chapterId, pendingRunId, ctx) {
  const completed = _lastCompletedRunByChapter.get(Number(chapterId));
  const parts = runs.map(
    (run) =>
      `${run.id}:${run.chapter_id}:${run.status}:${run.failed_status || ""}:${run.error_kind || ""}:${run.error_code || ""}:${run.error || ""}:${run.fallback_model || ""}:${run.interrupted_at_startup ? "1" : "0"}:${run.scene_index || ""}:${run.scene_count || ""}`
  );
  for (const run of runs) {
    parts.push(run.step_start_at, JSON.stringify(run.step_states));
  }
  if (completed) parts.push(completed.id, JSON.stringify(completed.step_states));
  const cKey = ctx
    ? `${ctx.chapterNumber || ""}:${ctx.hasText ? "1" : "0"}:${ctx.workCount || 0}:${ctx.ledgerState || ""}`
    : "";
  return `${chapterId}::${pendingRunId || ""}::${_pendingWritingRunFallback ? "fb" : ""}::${cKey}::${parts.join("|")}`;
}

function _notifyWritingRunTransitions(runList, seedOnly = false) {
  if (!Array.isArray(runList)) return;
  for (const run of runList) {
    if (!run || !run.id) continue;
    const prevStatus = _observedRunStatuses.get(run.id);
    _observedRunStatuses.set(run.id, run.status);
    if (run.status === "done") {
      _lastCompletedRunByChapter.set(Number(run.chapter_id), run);
    }
    if (seedOnly) continue;
    if (prevStatus !== undefined && prevStatus !== run.status) {
      if (typeof _uiNotifyWaiting === "function") {
        _uiNotifyWaiting(run);
      }
    }
  }
}

function _dispatchWritingRunUpdate(runList, chapterId) {
  if (typeof _writingRunUpdateListener === "function") {
    const curRun =
      Array.isArray(runList)
        ? runList.find((item) => item && item.chapter_id === chapterId) || null
        : null;
    try {
      _writingRunUpdateListener(runList, curRun);
    } catch (_e) {
      // Không để lỗi giao diện phụ làm kẹt vòng thăm dò
    }
  }
}

function _syncWritingRunImmediate(runData) {
  if (!runData || typeof runData !== "object" || !runData.id) {
    return;
  }
  const prevList = Array.isArray(_lastWritingRunsSnapshot)
    ? _lastWritingRunsSnapshot.slice()
    : [];
  const nextList = prevList.filter((item) => item && item.id !== runData.id);
  if (runData.status === "done") {
    _lastCompletedRunByChapter.set(Number(runData.chapter_id), runData);
  } else {
    nextList.unshift(runData);
  }
  _lastWritingRunsSnapshot = nextList;
  _waitingPollIndex = 0;
  _transientErrorPollIndex = 0;
  _pollingStoppedPermanent = false;

  const prevStatus = _observedRunStatuses.get(runData.id);
  _observedRunStatuses.set(runData.id, runData.status);
  if (prevStatus !== runData.status && typeof _uiNotifyWaiting === "function") {
    _uiNotifyWaiting(runData);
  }

  const chapterId = _writingRunChapterId || runData.chapter_id;
  if (_writingRunContainer && _writingRunContainer.isConnected && chapterId) {
    const currentRun =
      nextList.find((item) => item.chapter_id === chapterId) || null;
    const outlineSyncRunKey = _buildOutlineSyncRunKey(currentRun);
    const prevOutlineKey = _lastOutlineSyncRunKey;
    _lastOutlineSyncRunKey = outlineSyncRunKey;
    const outlineKeyChanged =
      prevOutlineKey !== null && prevOutlineKey !== outlineSyncRunKey;
    const outlineMismatch =
      typeof _outlineRenderedRunKey === "string" &&
      typeof _outlineReviewChapterId !== "undefined" &&
      _outlineReviewChapterId === chapterId &&
      _outlineRenderedRunKey !== outlineSyncRunKey;
    if (
      (outlineKeyChanged || outlineMismatch) &&
      typeof refreshOutlineReview === "function"
    ) {
      refreshOutlineReview();
    }
    _lastChapterRunState = {
      chapterId,
      wasRunning: Boolean(currentRun && _isRunningStepStatus(currentRun.status)),
    };

    const nextSignature = _buildWritingRunsSignature(
      nextList,
      chapterId,
      _pendingWritingRunActionId,
      _writingRunChapterContext
    );
    if (nextSignature !== _lastWritingRunsSignature) {
      _lastWritingRunsSignature = nextSignature;
      _renderWritingRunsDom(
        _writingRunContainer,
        chapterId,
        _writingRunGeneration,
        nextList
      );
    }
    const nextDelay = runData.status === "done" && runData.chapter_id === chapterId && !runData.step_states
      ? 0
      : _computeAdaptivePollDelayMs(nextList);
    if (nextDelay !== null) {
      _scheduleWritingRunPoll(
        _writingRunContainer,
        chapterId,
        _writingRunGeneration,
        nextDelay
      );
    } else {
      _clearWritingRunPollTimer();
    }
  }

  _dispatchWritingRunUpdate(nextList, chapterId);
}

function _startLongWritingRunRequest(
  container,
  chapterId,
  generation,
  runId,
  requestFn,
  onSuccess
) {
  _pendingWritingRunActionId = runId;
  _scheduleWritingRunPoll(
    container,
    chapterId,
    generation,
    _WRITING_RUN_RESUME_POLL_MS
  );
  Promise.resolve()
    .then(() => requestFn())
    .then((result) => {
      if (result && result.id) {
        _syncWritingRunImmediate(result);
      }
      if (typeof onSuccess === "function") {
        onSuccess(result);
      }
    })
    .catch(() => {
      // Lỗi API đã được callApi hiển thị qua thông báo nổi
    })
    .finally(() => {
      if (_pendingWritingRunActionId === runId) {
        _pendingWritingRunActionId = null;
        _pendingWritingRunFallback = false;
      }
      if (generation !== _writingRunGeneration || !container.isConnected) {
        return;
      }
      _clearWritingRunPollTimer();
      _fetchAndRenderWritingRuns(container, chapterId, generation, {
        silentError: true,
      });
    });
}

function _requestRunResume(run, useFallback = false) {
  return callApi(`/api/writing_runs/${run.id}/resume`, {
    method: "POST",
    body: useFallback ? { use_fallback_model: true } : undefined,
  });
}

function _showRunResuming(btn, run) {
  btn.disabled = true;
  btn.textContent = _msgText("run_resuming", {
    step: _resolveWritingRunStepInfo(run).stepDef.label,
  }).title;
}

function _triggerResumeRunFromUi(container, chapterId, generation, runObj, useFallback) {
  if (!runObj || _pendingWritingRunActionId === runObj.id) return;
  _pendingWritingRunActionId = runObj.id;
  _pendingWritingRunFallback = Boolean(useFallback);
  _lastWritingRunsSignature = _buildWritingRunsSignature(
    _lastWritingRunsSnapshot,
    chapterId,
    _pendingWritingRunActionId,
    _writingRunChapterContext
  );
  _renderWritingRunsDom(
    container,
    chapterId,
    generation,
    _lastWritingRunsSnapshot
  );
  _startLongWritingRunRequest(
    container,
    chapterId,
    generation,
    runObj.id,
    () => _requestRunResume(runObj, useFallback),
    (result) => {
      if (
        result &&
        result.status === "done" &&
        result.chapter_id === chapterId
      ) {
        _lastChapterRunState = { chapterId, wasRunning: true };
        _lastCompletedRunByChapter.set(Number(chapterId), result);
      }
    }
  );
}

function _scheduleElapsedTick(container, generation, elapsedEl, startMs) {
  _clearWritingRunElapsedTimer();
  if (generation !== _writingRunGeneration || !container.isConnected || !elapsedEl) {
    return;
  }
  const update = () => {
    if (
      generation !== _writingRunGeneration ||
      !container.isConnected ||
      !elapsedEl.isConnected
    ) {
      _clearWritingRunElapsedTimer();
      return;
    }
    const elapsedStr = _formatRunElapsedText(startMs);
    elapsedEl.textContent = _msgText(
      "run_elapsed",
      { time: elapsedStr },
      `Đã chạy ${elapsedStr}`
    ).title;
    _writingRunElapsedTimer = setTimeout(update, 1000);
  };
  _writingRunElapsedTimer = setTimeout(update, 1000);
}

function _buildRunTagInfo(run, ctx) {
  if (!run) {
    const hasDone = Boolean(ctx && ctx.hasText);
    return hasDone
      ? { cls: "tag ok", text: _msgText("run_tag_done", {}, "Xong").title, icon: "i-check" }
      : { cls: "tag", text: _msgText("run_tag_idle", {}, "Chưa chạy").title, icon: null };
  }
  const info = _resolveWritingRunStepInfo(run);
  if (info.isDone) {
    return { cls: "tag ok", text: _msgText("run_tag_done", {}, "Xong").title, icon: "i-check" };
  }
  if (info.isWaiting) {
    return { cls: "tag accent", text: _msgText("run_tag_wait", {}, "Chờ bạn").title, icon: null };
  }
  if (info.isRunning) {
    return { cls: "tag", text: _msgText("run_tag_running", {}, "Đang chạy").title, icon: null };
  }
  if (info.isStopped) {
    return { cls: "tag warn", text: _msgText("run_tag_stopped", {}, "Đã dừng").title, icon: null };
  }
  if (info.isError) {
    return { cls: "tag warn", text: _msgText("run_tag_error", {}, "Dừng vì lỗi").title, icon: null };
  }
  return { cls: "tag", text: _msgText("run_tag_idle", {}, "Chưa chạy").title, icon: null };
}

const _RUN_NOW_LEDGER_KEYS = { behind: "run_now_behind", bundle: "run_now_bundle" };

function _buildRunDoneMessage(chNum, ctx) {
  const workCount = Number((ctx && ctx.workCount) || 0);
  const done =
    workCount > 0
      ? _msgText("run_now_done_work", { n: chNum, k: workCount })
      : _msgText("run_now_done", { n: chNum });
  const ledgerKey = _RUN_NOW_LEDGER_KEYS[(ctx && ctx.ledgerState) || ""];
  return ledgerKey ? { ...done, title: _msgText(ledgerKey, { n: chNum }).title } : done;
}

function _buildRunNowMessage(run, chNum, ctx) {
  if (!run) {
    if (ctx && ctx.hasText) {
      return _buildRunDoneMessage(chNum, ctx);
    }
    return _msgText("run_now_idle", { n: chNum });
  }

  const info = _resolveWritingRunStepInfo(run);
  const stepName = info.stepDef.label;

  if (info.isDone) {
    return _buildRunDoneMessage(chNum, ctx);
  }
  if (info.isWaiting) {
    return _msgText("run_now_waiting", { n: chNum });
  }
  if (info.isRunning) {
    if (run.status === "outlining") return _msgText("run_now_outlining", { n: chNum });
    if (run.status === "briefing") return _msgText("run_now_briefing", { n: chNum });
    if (run.status === "drafting") {
      if (run.scene_index && run.scene_count) {
        return _msgText("run_now_drafting_scene", {
          n: chNum,
          s: run.scene_index,
          t: run.scene_count,
        });
      }
      return _msgText("run_now_drafting", { n: chNum });
    }
    if (run.status === "refining") return _msgText("run_now_refining", { n: chNum });
    return _msgText("run_now_ledger", { n: chNum });
  }
  if (info.isServerOff) {
    return _msgText("run_now_server_off", { n: chNum, step: stepName });
  }
  if (info.isStopped) {
    return _msgText("run_now_stopped", { n: chNum, step: stepName });
  }
  const resolved =
    typeof _uiResolveWritingRunError === "function"
      ? _uiResolveWritingRunError(run)
      : { title: "Có lỗi xảy ra." };
  return _msgText("run_now_error", {
    n: chNum,
    step: stepName,
    reason: resolved.title,
  });
}

function _buildRunStepNote(run, stepIdx, stepState) {
  if (!run) return "";
  if (stepState === "wait") {
    return _msgText("run_step_waiting", {}, "Đang chờ bạn").title;
  }
  if (stepState === "err") {
    if (_isRunStopped(run)) return "Bạn đã dừng";
    if (_isRunServerOff(run)) return "App tắt giữa chừng";
    return _msgText("run_step_failed", {}, "Dừng vì lỗi").title;
  }
  if (stepState === "done") {
    const stepDef = _WRITING_RUN_STEPS[stepIdx];
    const step = run.step_states?.find((item) => item.status === stepDef.status);
    const rawTs = step?.done_at;
    if (rawTs) {
      const hm = typeof formatTimeVi === "function" ? formatTimeVi(rawTs) : String(rawTs);
      if (stepIdx === 1) {
        return _msgText("run_step_approved_at", { time: hm }).title;
      }
      return _msgText("run_step_done_at", { time: hm }).title;
    }
  }
  return "";
}

function _renderWritingRunsDom(container, chapterId, generation, runs) {
  _clearWritingRunElapsedTimer();
  container.replaceChildren();
  container.hidden = false;
  container.classList.remove("hidden");

  const list = Array.isArray(runs) ? runs : [];
  const ctx = _writingRunChapterContext;
  const activeRun = list.find((item) => item && item.chapter_id === chapterId) || null;
  const completedRun = !activeRun ? _lastCompletedRunByChapter.get(Number(chapterId)) || null : null;
  const currentRun = activeRun || completedRun;
  const otherRuns = list.filter((item) => {
    if (!item || item.chapter_id === chapterId) return false;
    if (ctx && ctx.bookId && Number(item.book_id) !== Number(ctx.bookId)) {
      return false;
    }
    const isMiddle =
      Boolean(item.middle_locked) ||
      Boolean(
        ctx &&
          ctx.middleLockedChapterIds &&
          ctx.middleLockedChapterIds.has(Number(item.chapter_id))
      );
    if (item.status === "error" && isMiddle) {
      return false;
    }
    return true;
  });
  const chNum =
    (currentRun && currentRun.chapter_number) ||
    (ctx && ctx.chapterNumber) ||
    chapterId;

  const section = document.createElement("section");
  section.className = "run";
  section.setAttribute("aria-live", "polite");

  const tagInfo = _buildRunTagInfo(currentRun, ctx);
  if (ctx && typeof ctx.onChipSync === "function") {
    ctx.onChipSync(
      _msgText("run_chip", { state: tagInfo.text }, `Lượt viết: ${tagInfo.text}`).title
    );
  }

  // Header
  const head = document.createElement("div");
  head.className = "run-h";
  const lbl = document.createElement("span");
  lbl.className = "label-sm";
  lbl.textContent = `Lượt viết · chương ${chNum}`;
  head.appendChild(lbl);
  if (typeof _uiCreateInfoButton === "function") {
    head.appendChild(_uiCreateInfoButton("w_run", "Lượt viết"));
  }
  const spacer = document.createElement("span");
  spacer.className = "spacer";
  head.appendChild(spacer);

  const tag = document.createElement("span");
  tag.className = tagInfo.cls;
  if (tagInfo.icon && typeof _uiCreateIcon === "function") {
    tag.appendChild(_uiCreateIcon(tagInfo.icon, "ic ic-sm"));
  }
  tag.appendChild(document.createTextNode(tagInfo.text));
  head.appendChild(tag);
  section.appendChild(head);

  // Câu trạng thái chính
  const nowMsg = _buildRunNowMessage(currentRun, chNum, ctx);
  const nowP = document.createElement("p");
  nowP.className = "run-now";
  nowP.textContent = nowMsg.title;
  if (nowMsg.body) {
    const small = document.createElement("small");
    small.textContent = nowMsg.body;
    nowP.appendChild(small);
  }
  section.appendChild(nowP);

  const info = _resolveWritingRunStepInfo(currentRun);

  // Dòng đồng hồ + nút Dừng khi đang chạy (không dùng thanh phần trăm)
  if (currentRun && info.isRunning) {
    const pill = document.createElement("div");
    pill.className = "run-pill is-running";
    const dot = document.createElement("span");
    dot.className = "run-dot";
    dot.setAttribute("aria-hidden", "true");

    const startMs = _getRunStepStartMs(currentRun);
    const elText = document.createElement("span");
    elText.className = "num spacer";
    elText.textContent = _msgText(
      "run_elapsed",
      { time: _formatRunElapsedText(startMs) },
      `Đã chạy ${_formatRunElapsedText(startMs)}`
    ).title;

    const stopBtn = document.createElement("button");
    stopBtn.type = "button";
    stopBtn.className = "btn btn-sm";
    if (typeof _uiCreateIcon === "function") {
      stopBtn.appendChild(_uiCreateIcon("i-stop", "ic ic-sm"));
    }
    stopBtn.appendChild(document.createTextNode("Dừng"));
    let stopBusy = false;
    stopBtn.addEventListener("click", async () => {
      if (stopBusy) return;
      stopBusy = true;
      stopBtn.disabled = true;
      const stopMsg = _msgText(
        "run_stop_confirm",
        { n: chNum },
        `Dừng lượt viết chương ${chNum}?`
      );
      const keepLabel = _msgText("run_stop_keep", {}, "Để chạy tiếp").title;
      const confirmed =
        typeof _uiConfirm === "function"
          ? await _uiConfirm({
              title: stopMsg.title,
              body: stopMsg.body || "",
              confirmLabel: stopMsg.button || "Dừng lượt viết",
              cancelLabel: keepLabel,
              danger: true,
              trigger: stopBtn,
            })
          : false;
      if (!confirmed) {
        stopBusy = false;
        stopBtn.disabled = false;
        return;
      }
      try {
        const stoppedRun = await callApi(`/api/writing_runs/${currentRun.id}/stop`, {
          method: "POST",
        });
        if (stoppedRun && stoppedRun.id) {
          _syncWritingRunImmediate(stoppedRun);
        }
        if (typeof showToast === "function") {
          showToast(_msgText("run_stopped", { n: chNum }).title);
        }
      } catch (_err) {
        // Lỗi đã hiện qua callApi
      } finally {
        stopBusy = false;
        if (generation === _writingRunGeneration && container.isConnected) {
          await _fetchAndRenderWritingRuns(container, chapterId, generation, {
            silentError: true,
          });
        }
      }
    });

    pill.appendChild(dot);
    pill.appendChild(elText);
    pill.appendChild(stopBtn);
    section.appendChild(pill);
    _scheduleElapsedTick(container, generation, elText, startMs);
  }

  // Chi tiết lỗi + nút Chạy tiếp + nút kỹ thuật
  if (currentRun && info.isError) {
    const resolved =
      typeof _uiResolveWritingRunError === "function"
        ? _uiResolveWritingRunError(currentRun)
        : {
            title: "Có lỗi xảy ra, app chưa hoàn tất việc này.",
            body: "",
            button: "",
            actionHref: null,
            technical: currentRun.error || "",
          };

    if (!info.isStopped && !info.isServerOff) {
      const errorBox = document.createElement("div");
      errorBox.className = "msg err";
      const errBodyWrap = document.createElement("div");
      errBodyWrap.className = "msg-body";

      const errTitle = document.createElement("div");
      errTitle.className = "msg-t";
      errTitle.textContent = resolved.title;
      errBodyWrap.appendChild(errTitle);

      if (resolved.body) {
        const errBody = document.createElement("p");
        errBody.textContent = resolved.body;
        errBodyWrap.appendChild(errBody);
      }

      if (resolved.actionHref && resolved.button) {
        const actLink = document.createElement("a");
        actLink.className = "btn btn-sm";
        actLink.href = resolved.actionHref;
        actLink.textContent = resolved.button;
        errBodyWrap.appendChild(actLink);
      }

      if (resolved.technical) {
        const details = document.createElement("details");
        details.className = "tech";
        const summary = document.createElement("summary");
        summary.textContent = _msgText(
          "run_tech_details",
          {},
          "Chi tiết kỹ thuật"
        ).title;
        const pre = document.createElement("pre");
        pre.setAttribute("data-tech-detail", "true");
        pre.textContent =
          typeof _uiMaskTechnicalSecrets === "function"
            ? _uiMaskTechnicalSecrets(resolved.technical)
            : resolved.technical;
        details.appendChild(summary);
        details.appendChild(pre);
        errBodyWrap.appendChild(details);
      }

      errorBox.appendChild(errBodyWrap);
      section.appendChild(errorBox);
    }

    const isResuming = _pendingWritingRunActionId === currentRun.id;
    const locked = ctx && ctx.middleLocked;
    const why = document.createElement("div");
    if (locked) {
      why.className = "locked-why";
      const msg = _msgText("run_middle_locked");
      why.textContent = `${msg.title} ${msg.body}`;
    }
    const resumeRow = document.createElement("div");
    resumeRow.className = "ov-bg-actions";
    const resumeBtn = document.createElement("button");
    resumeBtn.type = "button";
    resumeBtn.className = "btn btn-sm";
    if (isResuming) {
      resumeBtn.disabled = true;
      resumeBtn.textContent = _pendingWritingRunFallback
        ? _msgText("run_resuming_fallback", {
            step: info.stepDef.label,
            model: currentRun.fallback_model || "",
          }).title
        : _msgText("run_resuming", { step: info.stepDef.label }).title;
    } else {
      if (typeof _uiCreateIcon === "function") {
        resumeBtn.appendChild(_uiCreateIcon("i-play", "ic ic-sm"));
      }
      resumeBtn.appendChild(
        document.createTextNode(_msgText("run_resume", {}, "Chạy tiếp").title)
      );
      if (locked) _uiBindLockedButton(resumeBtn, why);
      else resumeBtn.addEventListener("click", () => {
        resumeBtn.disabled = true;
        _triggerResumeRunFromUi(container, chapterId, generation, currentRun, false);
      });
    }
    resumeRow.appendChild(resumeBtn);
    section.appendChild(resumeRow);

    if (currentRun.fallback_model && !isResuming) {
      const fbWrap = document.createElement("div");
      fbWrap.className = "run-fb";
      const fbMsg = _msgText("run_resume_fallback", {
        step: info.stepDef.label,
        model: currentRun.fallback_model,
      });
      const fbBtn = document.createElement("button");
      fbBtn.type = "button";
      fbBtn.className = "btn btn-sm run-fallback-btn";
      fbBtn.textContent = fbMsg.title;
      if (locked) _uiBindLockedButton(fbBtn, why);
      else fbBtn.addEventListener("click", () => {
        fbBtn.disabled = true;
        resumeBtn.disabled = true;
        _triggerResumeRunFromUi(container, chapterId, generation, currentRun, true);
      });
      fbWrap.appendChild(fbBtn);
      if (fbMsg.body) {
        const fbNote = document.createElement("small");
        fbNote.textContent = fbMsg.body;
        fbWrap.appendChild(fbNote);
      }
      section.appendChild(fbWrap);
    }
    if (locked) section.appendChild(why);
  }

  // Danh sách 7 bước (D554)
  const stepStates = _computeRunStepStates(
    currentRun,
    Boolean(ctx && ctx.hasText)
  );
  const srStateLabel = {
    done: "xong",
    wait: "đang chờ bạn",
    now: "đang làm",
    err: "dừng vì lỗi",
    todo: "chưa tới",
  };
  const ol = document.createElement("ol");
  ol.className = "steps";
  _uiMakeRiver(ol);
  _WRITING_RUN_STEPS.forEach((stepDef, idx) => {
    const st = stepStates[idx];
    const li = document.createElement("li");
    li.setAttribute("data-s", st);
    if (st !== "err") li.setAttribute("data-stop", st);
    if (st === "now" || st === "wait" || st === "err") {
      li.setAttribute("aria-current", "step");
    }

    const sm = document.createElement("span");
    sm.className = "sm";
    sm.setAttribute("aria-hidden", "true");
    if (typeof _uiCreateIcon === "function") {
      if (st === "done") sm.appendChild(_uiCreateIcon("i-check", "ic ic-sm"));
      else if (st === "err") sm.appendChild(_uiCreateIcon("i-warn", "ic ic-sm"));
    }

    const textWrap = document.createElement("div");
    const nameDiv = document.createElement("div");
    nameDiv.className = "st-n";
    nameDiv.appendChild(document.createTextNode(stepDef.label));
    const sr = document.createElement("span");
    sr.className = "sr";
    sr.textContent = `, ${srStateLabel[st] || ""}`;
    nameDiv.appendChild(sr);
    textWrap.appendChild(nameDiv);

    const note = _buildRunStepNote(currentRun, idx, st);
    if (note) {
      const noteDiv = document.createElement("div");
      noteDiv.className = "st-x";
      noteDiv.textContent = note;
      textWrap.appendChild(noteDiv);
    }

    li.appendChild(sm);
    li.appendChild(textWrap);
    ol.appendChild(li);
  });
  section.appendChild(ol);

  // Chân ô lượt viết
  const foot = document.createElement("div");
  foot.className = "run-f";
  if (!currentRun && !(ctx && ctx.hasText)) {
    const startBtn = document.createElement("button");
    startBtn.type = "button";
    startBtn.className = "btn btn-sm";
    startBtn.textContent = `Viết chương ${chNum}`;
    startBtn.addEventListener("click", () => {
      if (ctx && typeof ctx.onStartClick === "function") {
        ctx.onStartClick(startBtn);
      } else if (typeof _openStartWritingRunDialog === "function" && ctx && ctx.bookId) {
        _openStartWritingRunDialog({
          bookId: ctx.bookId,
          chapterId,
          chapterNumber: chNum,
          prevResaveChapter: ctx.prevResaveChapter || null,
          trigger: startBtn,
        });
      }
    });
    foot.appendChild(startBtn);
  } else if (currentRun && currentRun.status === "drafting") {
    const liveBtn = document.createElement("button");
    liveBtn.type = "button";
    liveBtn.className = "btn btn-quiet btn-sm";
    if (typeof _uiCreateIcon === "function") {
      liveBtn.appendChild(_uiCreateIcon("i-eye", "ic ic-sm"));
    }
    liveBtn.appendChild(document.createTextNode("Xem chữ đang hiện"));
    liveBtn.addEventListener("click", () => {
      if (ctx && typeof ctx.onOpenLiveDraft === "function") {
        ctx.onOpenLiveDraft(currentRun);
      } else if (typeof showDraftStream === "function") {
        showDraftStream(currentRun.id);
      }
    });
    foot.appendChild(liveBtn);
  } else if (currentRun && info.isWaiting) {
    const outlineBtn = document.createElement("button");
    outlineBtn.type = "button";
    outlineBtn.className = "btn btn-quiet btn-sm";
    outlineBtn.textContent = "Mở dàn ý";
    outlineBtn.addEventListener("click", () => {
      if (ctx && typeof ctx.onOpenOutline === "function") {
        ctx.onOpenOutline();
      }
    });
    foot.appendChild(outlineBtn);
  }

  const callsLink = document.createElement("a");
  callsLink.className = "btn btn-quiet btn-sm";
  callsLink.href =
    ctx && ctx.bookId
      ? `#/books/${ctx.bookId}/writing_steps/${chapterId}`
      : "#/shelf";
  callsLink.textContent = "Lần gọi AI";
  foot.appendChild(callsLink);
  section.appendChild(foot);

  // Lượt ở chương khác
  if (otherRuns.length > 0) {
    const othersBlock = document.createElement("div");
    othersBlock.className = "run-others";

    const othersHeading = document.createElement("div");
    othersHeading.className = "label-sm";
    othersHeading.textContent = _msgText(
      "run_others_head",
      {},
      "Lượt ở chương khác"
    ).title;
    othersBlock.appendChild(othersHeading);

    for (const run of otherRuns) {
      const oInfo = _resolveWritingRunStepInfo(run);
      const row = document.createElement("div");
      row.className = "run-other-row";
      const link = document.createElement("a");
      link.href = `#/chapters/${run.chapter_id}/edit`;
      let statusLabel;
      if (oInfo.isError) {
        statusLabel = oInfo.isStopped
          ? `Đã dừng · ${oInfo.stepDef.label}`
          : `Dừng vì lỗi · ${oInfo.stepDef.label}`;
      } else if (oInfo.isWaiting) {
        statusLabel = "Chờ duyệt dàn ý";
      } else {
        statusLabel = oInfo.stepDef.runningLabel;
      }
      link.textContent = `Chương ${run.chapter_number}: ${run.chapter_title || ""} — ${statusLabel}`;
      row.appendChild(link);
      othersBlock.appendChild(row);
    }

    section.appendChild(othersBlock);
  }

  container.appendChild(section);
}

function _renderPermanentPollStopped(container, err) {
  _pollingStoppedPermanent = true;
  _clearWritingRunPollTimer();
  _clearWritingRunElapsedTimer();
  _clearWritingRunVisibilityListener();
  container.hidden = false;
  container.classList.remove("hidden");
  container.replaceChildren();
  const fallbackCode =
    err && (err.status === 401 || err.isSessionExpired)
      ? "er_session_expired"
      : "er_not_found";
  const resolved =
    typeof _uiResolveErrorForCaller === "function"
      ? _uiResolveErrorForCaller(err, fallbackCode, { thing: "lượt viết" })
      : {
          title:
            fallbackCode === "er_session_expired"
              ? "Phiên đăng nhập đã hết."
              : "Không tìm thấy lượt viết.",
          body: "Tải lại trang hoặc đăng nhập lại.",
          button: fallbackCode === "er_session_expired" ? "Đăng nhập lại" : "Tải lại",
        };
  if (typeof _uiRenderMessage === "function") {
    container.appendChild(
      _uiRenderMessage({
        kind: "err",
        title: resolved.title,
        body: resolved.body,
        buttonLabel: resolved.button || null,
        onButton:
          fallbackCode === "er_session_expired"
            ? () => navigateTo("#/login")
            : () => {
                if (window.location && typeof window.location.reload === "function") {
                  window.location.reload();
                }
              },
      })
    );
  } else {
    container.textContent = resolved.title;
  }
}

async function _fetchAndRenderWritingRuns(
  container,
  chapterId,
  generation,
  options = {}
) {
  if (
    _pollingStoppedPermanent ||
    generation !== _writingRunGeneration ||
    !container.isConnected
  ) {
    return;
  }

  const silentError = Boolean(options.silentError);
  let runs;
  try {
    runs = await callApi("/api/writing_runs", { silentError });
    if (generation !== _writingRunGeneration || !container.isConnected) return;
    const ctx = _writingRunChapterContext;
    const previous = _lastWritingRunsSnapshot.find((run) => run.chapter_id === chapterId)
      || (options.isInitialSeed && ctx?.latestRun?.status !== "done" && ctx?.latestRun);
    const completed = _lastCompletedRunByChapter.get(Number(chapterId));
    if (ctx && ctx.bookId && Array.isArray(runs) &&
        !runs.some((run) => run.chapter_id === chapterId) &&
        (previous || (completed && !completed.step_states))) {
      // Lượt vừa xong đã rời danh sách thăm dò. Đọc lại giờ các bước đúng một lần.
      const data = await callApi(`/api/books/${ctx.bookId}/overview`, { silentError });
      if (generation !== _writingRunGeneration || !container.isConnected) return;
      const latest = data.chapters?.find((ch) => ch.id === chapterId)?.writing_run;
      if (latest?.status === "done") _lastCompletedRunByChapter.set(Number(chapterId), latest);
    }
  } catch (err) {
    if (generation !== _writingRunGeneration || !container.isConnected) {
      return;
    }
    const status = err ? Number(err.status || 0) : 0;
    if (status === 401 || status === 404 || (err && err.isSessionExpired)) {
      _renderPermanentPollStopped(container, err);
      return;
    }
    if (silentError) {
      const idx = Math.min(
        _transientErrorPollIndex,
        _WRITING_RUN_ERROR_DELAYS_MS.length - 1
      );
      let delayMs = _WRITING_RUN_ERROR_DELAYS_MS[idx];
      _transientErrorPollIndex += 1;
      if (typeof document !== "undefined" && document.hidden) {
        delayMs = Math.min(_WRITING_RUN_MAX_POLL_MS, delayMs * 3);
      }
      _scheduleWritingRunPoll(container, chapterId, generation, delayMs);
    }
    return;
  }

  if (generation !== _writingRunGeneration || !container.isConnected) {
    return;
  }

  _transientErrorPollIndex = 0;
  const runList = Array.isArray(runs) ? runs : [];
  _lastWritingRunsSnapshot = runList;

  _notifyWritingRunTransitions(runList, Boolean(options.isInitialSeed));

  const currentRun =
    runList.find((item) => item.chapter_id === chapterId) || null;
  const outlineSyncRunKey = _buildOutlineSyncRunKey(currentRun);
  const outlineKeyChanged =
    _lastOutlineSyncRunKey !== null &&
    _lastOutlineSyncRunKey !== outlineSyncRunKey;
  const outlineMismatch =
    typeof _outlineRenderedRunKey === "string" &&
    typeof _outlineReviewChapterId !== "undefined" &&
    _outlineReviewChapterId === chapterId &&
    _outlineRenderedRunKey !== outlineSyncRunKey;
  _lastOutlineSyncRunKey = outlineSyncRunKey;
  if ((outlineKeyChanged || outlineMismatch) && typeof refreshOutlineReview === "function") {
    refreshOutlineReview();
  }
  if (
    _lastChapterRunState.chapterId === chapterId &&
    _lastChapterRunState.wasRunning &&
    !currentRun
  ) {
    const chNum = (_writingRunChapterContext && _writingRunChapterContext.chapterNumber) || chapterId;
    if (typeof showToast === "function") {
      showToast(_msgText("run_done_toast", { n: chNum }, `Lượt viết chương ${chNum} xong.`).title);
    }
  }
  _lastChapterRunState = {
    chapterId,
    wasRunning: Boolean(currentRun && _isRunningStepStatus(currentRun.status)),
  };

  const nextSignature = _buildWritingRunsSignature(
    runList,
    chapterId,
    _pendingWritingRunActionId,
    _writingRunChapterContext
  );
  if (nextSignature !== _lastWritingRunsSignature) {
    _lastWritingRunsSignature = nextSignature;
    _renderWritingRunsDom(container, chapterId, generation, runList);
  }

  _dispatchWritingRunUpdate(runList, chapterId);

  const nextDelay = _computeAdaptivePollDelayMs(runList);
  if (nextDelay !== null) {
    _scheduleWritingRunPoll(container, chapterId, generation, nextDelay);
  } else {
    _clearWritingRunPollTimer();
  }
}

function stopWritingRunPolling() {
  _clearWritingRunPollTimer();
  _clearWritingRunElapsedTimer();
  _clearWritingRunVisibilityListener();
  _writingRunGeneration += 1;
  _pendingWritingRunActionId = null;
  _pendingWritingRunFallback = false;
  _writingRunContainer = null;
  _writingRunChapterId = null;
  _pollingStoppedPermanent = false;
  _waitingPollIndex = 0;
  _transientErrorPollIndex = 0;
  _lastOutlineSyncRunKey = null;
  _writingRunUpdateListener = null;
  _writingRunChapterContext = null;
}

const _WATCH_RUNS_MS = 5000;

/** Tác giả đang mở hộp, menu hay đang gõ thì chưa dựng lại màn. */
function _isUserBusyOnScreen() {
  const open = ["ui-dialog", "ui-confirm-dialog", "ui-drawer", "ui-menu", "ui-pop"].some((id) => {
    const el = document.getElementById(id);
    return Boolean(el && !el.hidden);
  });
  const tag = String((document.activeElement && document.activeElement.tagName) || "").toLowerCase();
  return open || tag === "input" || tag === "textarea" || tag === "select";
}

/** Cho màn không có ô Lượt viết: gọi khi màn vừa dựng lúc có lượt đang chạy; lượt đổi bước hoặc xong thì gọi onChange. */
async function _watchWritingRuns(isStale, onChange, isBusy = () => false) {
  let shown = null;
  while (!isStale()) {
    let runs = null;
    try {
      runs = await callApi("/api/writing_runs", { silentError: true });
    } catch (err) {
      if (err && (err.status === 401 || err.isSessionExpired)) return;
    }
    if (isStale()) return;
    if (Array.isArray(runs)) {
      const now = runs
        .filter((r) => _isRunningStepStatus(r.status))
        .map((r) => `${r.id}:${r.status}`)
        .sort()
        .join("|");
      // Lần hỏi đầu chỉ ghi mốc; lượt đã xong ngay sau lúc dựng màn thì lần hỏi sau mới làm mới
      if (shown === null) shown = now || "xong";
      else if (now !== shown && !_isUserBusyOnScreen() && !isBusy()) {
        shown = now;
        await onChange();
        if (!now) return;
      }
    }
    await new Promise((resolve) => setTimeout(resolve, _WATCH_RUNS_MS));
  }
}

/** Dựng lại ô Lượt viết tại chỗ khi trạng thái sổ của chương đổi, không gọi máy chủ. */
function _rerenderWritingRunBox() {
  if (!_writingRunContainer || !_writingRunContainer.isConnected) return;
  _renderWritingRunsDom(
    _writingRunContainer,
    _writingRunChapterId,
    _writingRunGeneration,
    _lastWritingRunsSnapshot
  );
}

async function renderWritingRunBox(container, chapterId) {
  const prevListener = _writingRunUpdateListener;
  const prevCtx = _writingRunChapterContext;
  const prevChapterId = _writingRunChapterId;
  const prevOutlineKey = _lastOutlineSyncRunKey;
  stopWritingRunPolling();
  _writingRunUpdateListener = prevListener;
  _writingRunChapterContext = prevCtx;
  if (prevCtx?.latestRun?.status === "done") {
    _lastCompletedRunByChapter.set(Number(chapterId), prevCtx.latestRun);
  } else {
    _lastCompletedRunByChapter.delete(Number(chapterId));
  }
  const generation = _writingRunGeneration;
  _writingRunContainer = container;
  _writingRunChapterId = chapterId;
  _lastWritingRunsSignature = "";
  _lastWritingRunsSnapshot = [];
  _lastChapterRunState = { chapterId, wasRunning: false };
  _lastOutlineSyncRunKey = prevChapterId === chapterId ? prevOutlineKey : null;

  if (
    typeof document !== "undefined" &&
    typeof document.addEventListener === "function"
  ) {
    _writingRunVisibilityHandler = () => {
      if (
        !document.hidden &&
        !_pollingStoppedPermanent &&
        generation === _writingRunGeneration &&
        container.isConnected
      ) {
        _waitingPollIndex = 0;
        _fetchAndRenderWritingRuns(container, chapterId, generation, {
          silentError: true,
        });
      }
    };
    document.addEventListener("visibilitychange", _writingRunVisibilityHandler);
  }

  _renderWritingRunsDom(container, chapterId, generation, []);

  await _fetchAndRenderWritingRuns(container, chapterId, generation, {
    silentError: false,
    isInitialSeed: true,
  });
}
