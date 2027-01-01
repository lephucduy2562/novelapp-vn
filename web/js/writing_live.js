/* ==========================================================================
   writing_live.js — Cảnh AI viết: màn #/writing_runs/{writing_run_id}/live (GĐ8c 8c.6, DESIGN §2.7)
   Lượt viết đang ở bước nào thì hỏi máy chủ theo nhịp; chữ đang nhận thì nghe ở .../stream, chỉ có ở bước Viết chương.
     openWritingLive(runId, origin)       mở cảnh, nhớ nơi mở để quay về đúng chỗ
     renderWritingLiveScreen(root, id)    dựng màn
     _liveOnRouteChange(from, to)         app.js gọi mỗi lần đổi màn: đóng kết nối, giữ chỗ quay về
     _liveTakeReturn(hash)                màn đã mở cảnh gọi khi dựng lại, để về đúng chỗ
   origin: {kind: "editor" | "ai_calls", hash, y, …} — phần còn lại do màn mở cảnh tự ghi và tự đọc.
   ========================================================================== */

const _LIVE_ROUTE = /^#\/writing_runs\/(\d+)\/live$/;
const _LIVE_POLL_MS = 1500;
const _LIVE_IDLE_POLL_MS = 4000;
const _LIVE_RECONNECT_MS = 900;
const _LIVE_AFTER_DRAFT = new Set(["refining", "summarizing", "updating_state", "done"]);
const _LIVE_STAGE_KEYS = ["live_stage_wait", "live_stage_receive", "live_stage_check", "live_stage_ledger"];
/* Hai lỗi này báo sau khi bản viết đã lưu vào chương (app/pipeline/draft.py) */
const _LIVE_SAVED_ERROR_CODES = new Set(["run_draft_cut", "run_draft_mid_sentence"]);
/* AI đang gửi chữ thì ngừng; chưa nhận chữ nào thì là lỗi khác, có câu riêng */
const _LIVE_CUT_KINDS = new Set(["stream_gap_timeout", "gateway_cut"]);
const _LIVE_SAVED_ERROR_TEXT = "Bản đã viết được lưu thành phiên bản AI";

let _livePendingOrigin = null;
let _liveOrigin = null;
let _liveReturn = null;
let _liveClose = null;

/* ---------- mở cảnh, quay về ---------- */

function openWritingLive(runId, origin = null) {
  _livePendingOrigin = origin ? { ...origin, runId: Number(runId), hash: window.location.hash, y: window.scrollY || 0 } : null;
  navigateTo(`#/writing_runs/${Number(runId)}/live`);
}

/** Tác giả chọn ở lại, không mở cảnh nữa. */
function _liveForgetOrigin() {
  _livePendingOrigin = null;
}

/** Đi mà không lưu: lúc về trang viết hiện bản đã lưu, nên chỗ đang xem tính theo bản ấy. */
function _liveUseSavedPlace() {
  if (_livePendingOrigin && _livePendingOrigin.savedAt !== undefined) _livePendingOrigin.at = _livePendingOrigin.savedAt;
}

function _liveOnRouteChange(from, to) {
  const isLeaving = _LIVE_ROUTE.test(from) && from !== to;
  _liveReturn = isLeaving && _liveOrigin && _liveOrigin.hash === to ? _liveOrigin : null;
  if (_liveClose) _liveClose();
  _liveClose = null;
  _liveOrigin = null;
}

function _liveTakeReturn(hash) {
  const place = _liveReturn;
  _liveReturn = null;
  return place && place.hash === hash ? place : null;
}

/** Nơi mở cảnh gắn với mục lịch sử của trình duyệt, nên tải lại trang vẫn còn. */
function _liveReadOrigin(runId) {
  const pending = _livePendingOrigin;
  _livePendingOrigin = null;
  const history = window.history;
  if (pending && pending.runId === runId) {
    if (history && history.replaceState) history.replaceState({ ...(history.state || {}), liveOrigin: pending }, "");
    return pending;
  }
  const kept = history && history.state && history.state.liveOrigin;
  return kept && kept.runId === runId ? kept : null;
}

/* ---------- luật về chữ và chặng ---------- */

const _liveStepOf = (run) => (run.status === "error" ? run.failed_status : run.status);

/** Chữ của lượt này đã nằm trong chương chưa. draftText là bản AI viết mà lượt đã lưu, received là chữ vừa nhận. */
function _isLiveTextSaved(run, received, draftText) {
  const step = _liveStepOf(run);
  if (_LIVE_AFTER_DRAFT.has(step)) return true;
  if (step !== "drafting" || run.status !== "error") return false;
  if (_LIVE_SAVED_ERROR_CODES.has(run.error_code) || String(run.error || "").includes(_LIVE_SAVED_ERROR_TEXT)) return true;
  return Boolean(received && draftText && draftText === received.normalize("NFC"));
}

/** Chặng đang dở, 0 tới 3; 4 là xong cả lượt; -1 là chưa tới bước Viết chương. */
function _getLiveStage(run, received) {
  const step = _liveStepOf(run);
  if (step === "done") return 4;
  if (step === "summarizing" || step === "updating_state") return 3;
  if (step === "refining") return 2;
  if (step === "drafting") return received ? 1 : 0;
  return -1;
}

/** Ba câu trên màn: tiêu đề, dòng dưới tiêu đề, câu cuối tờ giấy. time là thời gian đã chạy, hoặc đã viết nếu lượt xong. */
function _describeLive(run, { isSaved, received, words, time, isStepTime, scene, doneContext, canResume, isLatest, isLost, isRewritten }) {
  const n = run.chapter_number;
  const step = _liveStepOf(run);
  if (run.status === "done") {
    return {
      title: _buildRunDoneMessage(n, doneContext).title,
      detail: time ? _msgText("live_done_count", { k: words, time }).title : `${words} chữ`,
      note: _msgText(isRewritten ? "live_done_note_old" : "live_done_note", { n }).title,
    };
  }
  if (run.status === "error") {
    const isCut = _LIVE_CUT_KINDS.has(run.error_kind) && step === "drafting" && received && !isSaved;
    const msg = isCut ? _msgText("live_cut") : _buildRunNowMessage(run, n, null);
    return {
      title: msg.title,
      detail: canResume ? msg.body : isLatest ? "" : _msgText("live_older_run").title,
      note: isSaved ? _msgText("live_done_note", { n }).title : received ? _msgText("live_not_saved", { n }).title : "",
    };
  }
  if (isLost) {
    const lost = _msgText("live_lost");
    return { title: lost.title, detail: lost.body, note: isSaved || received ? _msgText(isSaved ? "live_saved_running" : "live_note", { n }).title : "" };
  }
  const msg = _buildRunNowMessage({ ...run, scene_index: null }, n, null);
  if (step !== "drafting" && !isSaved) return { title: msg.title, detail: msg.body, note: "" };
  return {
    title: msg.title,
    detail:
      received || isSaved
        ? `${_msgText(isStepTime ? "live_received_step" : "live_received", { k: words, time }).title}${scene ? ` · cảnh ${scene.index} trong ${scene.count}` : ""}`
        : _msgText("live_waiting_first", { time }).title,
    note: _msgText(isSaved ? "live_saved_running" : "live_note", { n }).title,
  };
}

const _countLiveWords = (text) => (text.trim() ? text.trim().split(/\s+/).length : 0);

/* ---------- màn ---------- */

async function renderWritingLiveScreen(container, writingRunId) {
  const runId = Number(writingRunId);
  const routeToken = _uiGetRouteToken();
  const isStale = () => _uiGetRouteToken() !== routeToken || !container.isConnected;
  if (_liveClose) _liveClose(); // màn dựng lại tại chỗ, ví dụ vừa đăng nhập lại
  const origin = _liveReadOrigin(runId);
  _liveOrigin = origin;

  /* Mọi điều màn này biết. Chữ, chặng, câu và nút đều tính lại từ đây trong sync(). */
  const live = {
    run: null,
    isLatest: false,
    isMissing: false,
    loadFailed: false,
    isLost: false, // lần hỏi vừa rồi không tới được app: không biết lượt viết đang ở đâu
    received: "",
    savedText: null,
    draftText: null,
    chapter: null,
    overview: null,
    draftMs: 0,
    clock: null, // {ms, at}: giờ máy chủ báo lúc at
    firstTokenMs: null,
    scene: null,
    sceneTotal: 0,
    isResuming: false,
    follow: true,
  };
  let source = null;
  let reconnectTimer = null;
  let pollTimer = null;
  let tickTimer = null;
  let pollSeq = 0;
  let isClosed = false;
  let didReadBuffer = false;
  let isTextKnown = false; // chưa biết đã có bao nhiêu chữ thì chưa đặt thuyền, kẻo tải lại trang là chèo lại từ đầu

  window.LandscapeFull?.prepare();
  updateTopbar({ visible: false });

  /* ---------- dựng khung ---------- */

  const make = (tag, className, parent) => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (parent) parent.appendChild(el);
    return el;
  };
  const setText = (el, text) => {
    if (el.textContent !== text) el.textContent = text;
  };

  const screen = make("div", "live-screen");
  const head = make("div", "live-head", screen);
  const titleEl = make("h1", "", head);
  titleEl.setAttribute("aria-live", "polite");
  titleEl.setAttribute("tabindex", "-1");
  const countEl = make("p", "live-count", head);
  const actionsEl = make("div", "live-actions", screen);

  const sheet = make("section", "live-sheet", screen);
  const sheetLabel = _uiGetInfo("ed_live").title;
  sheet.setAttribute("aria-label", sheetLabel);
  const sheetHead = make("div", "live-sheet-head", sheet);
  const sheetTitle = make("h2", "", sheetHead);
  sheetTitle.appendChild(document.createTextNode(`${sheetLabel} `));
  sheetTitle.appendChild(_uiCreateInfoButton("ed_live", sheetLabel));

  const followBtn = make("button", "ui-switch", sheetHead);
  followBtn.type = "button";
  followBtn.setAttribute("role", "switch");
  make("span", "track", followBtn);
  followBtn.appendChild(document.createTextNode(_msgText("live_follow").title));
  const followState = make("span", "state", followBtn);

  const textBox = make("div", "live-text", sheet);
  textBox.setAttribute("tabindex", "0");
  textBox.setAttribute("role", "log");
  textBox.setAttribute("aria-live", "off");
  textBox.setAttribute("aria-label", sheetLabel);
  const textNode = document.createTextNode("");
  textBox.appendChild(textNode);
  const caret = make("span", "draft-caret", textBox);
  caret.setAttribute("aria-hidden", "true");

  const sheetFoot = make("div", "live-sheet-foot", sheet);
  const stagesEl = make("ol", "live-steps", sheetFoot);
  const stageEls = _LIVE_STAGE_KEYS.map(() => make("li", "", stagesEl));
  const noteEl = make("p", "live-foot-note", sheetFoot);

  /* ---------- tự cuộn: kéo ngược lên đọc thì tự tắt, bật lại thì tới chữ mới nhất ---------- */

  let lastScrollTop = 0;
  let lastScrollHeight = 0;
  const scrollToNewest = () => {
    textBox.scrollTop = textBox.scrollHeight;
    lastScrollTop = textBox.scrollTop;
    lastScrollHeight = textBox.scrollHeight;
  };
  const setFollow = (on) => {
    live.follow = on;
    followBtn.setAttribute("aria-checked", on ? "true" : "false");
    followState.textContent = on ? "Bật" : "Tắt";
    if (on) scrollToNewest();
  };
  followBtn.addEventListener("click", () => setFollow(!live.follow));
  textBox.addEventListener("scroll", () => {
    /* đổi cỡ cửa sổ hay phông vừa nạp xong thì chữ xếp lại dòng, trình duyệt tự dời chỗ cuộn: không phải tác giả kéo lên */
    if (live.follow && live.run && live.run.status !== "done" && textBox.scrollHeight !== lastScrollHeight) {
      scrollToNewest();
      return;
    }
    const isAtBottom = textBox.scrollTop + textBox.clientHeight >= textBox.scrollHeight - 24;
    if (textBox.scrollTop < lastScrollTop && !isAtBottom && live.follow) setFollow(false);
    lastScrollTop = textBox.scrollTop;
  });

  /* ---------- quay về ---------- */

  const goBack = () => {
    if (live.isMissing && !origin) {
      navigateTo("#/shelf");
    } else if (origin && window.history && window.history.state && window.history.state.liveOrigin) {
      window.history.back();
    } else if (origin) {
      navigateTo(origin.hash);
    } else if (live.run) {
      navigateTo(`#/books/${live.run.book_id}/writing_steps/${live.run.chapter_id}`);
    } else {
      navigateTo("#/shelf");
    }
  };
  const backLabel = () => {
    if (origin) return _msgText(origin.kind === "editor" ? "live_back_editor" : "live_back_ai").title;
    return live.run ? _msgText("live_back_ai").title : "Về Tủ sách";
  };
  /* bắt ở lượt xuống để biết hộp thoại hay lời giải thích nào còn mở; phím Esc ấy là của chúng */
  const onKey = (event) => {
    if (event.key !== "Escape" || _isUserBusyOnScreen()) return;
    event.preventDefault();
    goBack();
  };
  window.addEventListener("keydown", onKey, true);

  /* ---------- nút ---------- */

  const stopRun = async (btn) => {
    const n = live.run.chapter_number;
    const msg = _msgText("run_stop_confirm", { n });
    const isSure = await _uiConfirm({
      title: msg.title,
      body: msg.body,
      confirmLabel: msg.button,
      cancelLabel: _msgText("run_stop_keep").title,
      danger: true,
      trigger: btn,
    });
    if (!isSure || isClosed) return;
    btn.disabled = true;
    try {
      await callApi(`/api/writing_runs/${runId}/stop`, { method: "POST" });
    } catch (_err) {
      btn.disabled = false; // callApi đã báo lỗi
    }
    await poll();
  };

  const resumeRun = async () => {
    live.isResuming = true;
    sync();
    /* lệnh này chỉ trả lời khi lượt viết dừng hẳn, nên vừa chờ vừa hỏi trạng thái */
    const request = _requestRunResume(live.run);
    schedulePoll(400);
    try {
      await request;
    } catch (_err) {
      // callApi đã báo lỗi
    }
    live.isResuming = false;
    await poll();
  };

  let shownActions = "";
  const renderActions = () => {
    const { run } = live;
    const info = run ? _resolveWritingRunStepInfo(run) : null;
    const isLocked = Boolean(live.chapter && live.chapter.middle_locked);
    const buttons = [];
    const add = (id, label, onClick, options = {}) => buttons.push({ id, label, onClick, ...options });
    if (run && run.status === "done") {
      add("read", _msgText("tl_read", { n: run.chapter_number }).title, () => navigateTo(`#/chapters/${run.chapter_id}/read`), { primary: true });
    } else if (run && info.isWaiting) {
      add("outline", "Mở dàn ý", () => navigateTo(`#/chapters/${run.chapter_id}/edit`), { primary: true });
    } else if (run && info.isError && live.isLatest) {
      const label = live.isResuming ? _msgText("run_resuming", { step: info.stepDef.label }).title : _msgText("run_resume").title;
      add("resume", label, resumeRun, { primary: true, busy: live.isResuming, locked: isLocked });
    } else if (live.loadFailed) {
      add("reload", _msgText("er_load_failed", { what: "" }).button, () => poll(), { primary: true });
    }
    add("back", backLabel(), goBack);
    if (run && info.isRunning) add("stop", _msgText("run_stop_confirm", {}).button, stopRun, { icon: "i-stop" });

    const key = JSON.stringify(buttons);
    if (key === shownActions) return;
    shownActions = key;
    const hadFocus = actionsEl.contains(document.activeElement);
    actionsEl.replaceChildren();
    for (const b of buttons) {
      const btn = make("button", b.primary ? "btn btn-primary" : "btn", actionsEl);
      btn.type = "button";
      if (b.icon) btn.appendChild(_uiCreateIcon(b.icon, "ic ic-sm"));
      btn.appendChild(document.createTextNode(b.label));
      if (b.locked) {
        const why = make("p", "live-locked", actionsEl);
        const msg = _msgText("run_middle_locked");
        why.textContent = `${msg.title} ${msg.body}`;
        _uiBindLockedButton(btn, why);
      } else {
        btn.disabled = Boolean(b.busy);
        btn.addEventListener("click", () => b.onClick(btn));
      }
    }
    if (hadFocus) titleEl.focus({ preventScroll: true });
  };

  /* ---------- vẽ lại chữ trên màn ---------- */

  const isSavedNow = () => Boolean(live.run) && _isLiveTextSaved(live.run, live.received, live.draftText);

  const getShownText = () => (isSavedNow() && live.savedText !== null ? live.savedText : live.received);

  const getElapsedMs = () => {
    if (live.clock) return live.clock.ms + Math.max(0, Date.now() - live.clock.at);
    return Math.max(0, Date.now() - _getRunStepStartMs(live.run));
  };

  const getDoneContext = () => {
    const { chapter, overview } = live;
    const row = ((overview && overview.chapters) || []).find((c) => Number(c.id) === Number(live.run.chapter_id));
    const isBehind = Boolean(chapter && (chapter.needs_resave || chapter.ledger_undone_pending || !chapter.summarized_chapter_version_id));
    return { ledgerState: isBehind ? "behind" : row && row.has_pending_bundle ? "bundle" : "" };
  };

  const sync = () => {
    if (isClosed) return;
    const { run } = live;
    renderActions();
    sheet.hidden = !run;
    followBtn.hidden = Boolean(run) && run.status === "done";
    if (!run) {
      const thing = _msgText("er_thing_run").title;
      const msg = live.isMissing ? _msgText("er_not_found", { thing }) : live.loadFailed ? _msgText("er_load_failed", { what: thing }) : null;
      setText(titleEl, msg ? msg.title : "");
      setText(countEl, msg ? msg.body : "");
      return;
    }
    const isSaved = isSavedNow();
    const text = getShownText();
    const stage = _getLiveStage(run, live.received);
    const isError = run.status === "error";
    const isReceiving = run.status === "drafting";
    const ms = run.status === "done" ? live.draftMs : getElapsedMs();
    const says = _describeLive(run, {
      isSaved,
      received: live.received,
      words: _formatStepIntVi(_countLiveWords(text)),
      time: ms ? _formatDurationMsVi(Math.round(ms / 1000) * 1000).replace(",0 giây", " giây") : "",
      isStepTime: !live.clock && !isReceiving, // chạy tiếp giữa chừng thì chỉ biết giờ của bước đang chạy
      scene: isReceiving ? live.scene : null,
      doneContext: getDoneContext(),
      canResume: live.isLatest && !(live.chapter && live.chapter.middle_locked),
      isLatest: live.isLatest,
      isLost: live.isLost,
      isRewritten: Boolean(live.isRewritten),
    });
    setText(titleEl, says.title);
    titleEl.classList.toggle("is-long", says.title.length > 26);
    /* tải lại trang ở bước sau: chờ máy chủ báo giờ của cả lượt, giờ của riêng bước này thì sai */
    const isClockComing = !live.clock && !didReadBuffer && !isError && !live.isLost && _LIVE_AFTER_DRAFT.has(run.status) && run.status !== "done";
    setText(countEl, isClockComing ? "" : says.detail || "");
    setText(noteEl, says.note);
    if (textNode.nodeValue !== text) textNode.nodeValue = text;
    textBox.classList.toggle("is-dropped", isError && !isSaved);
    caret.classList.toggle("ai-is-hidden", !isReceiving || live.isLost);
    if (live.follow && run.status !== "done") scrollToNewest();

    stageEls.forEach((el, i) => {
      const name = _msgText(_LIVE_STAGE_KEYS[i]).title;
      const isFailed = isError && i === stage;
      let label = isFailed ? _msgText(_isRunStopped(run) ? "live_stage_stopped" : "live_stage_failed", { stage: name }).title : name;
      if (i === 0 && stage > 0 && live.firstTokenMs !== null) label += `: ${_formatDurationMsVi(live.firstTokenMs)}`;
      el.className = isFailed ? "is-failed" : i < stage ? "is-done" : "";
      if (i === stage && !isError) el.setAttribute("aria-current", "step");
      else el.removeAttribute("aria-current");
      if (el.dataset.label === label && el.dataset.state === el.className) return;
      el.dataset.label = label;
      el.dataset.state = el.className;
      el.replaceChildren();
      if (i < stage) el.appendChild(_uiCreateIcon("i-check", "ic ic-sm"));
      el.appendChild(document.createTextNode(label));
    });
    if (live.run && !openedFor) placeLandscape();
    sail();
  };

  /* ---------- hỏi trạng thái ---------- */

  const quiet = { silentError: true };

  /* Danh sách lượt chưa xong chỉ có lượt mới nhất của mỗi chương: lượt cũ hơn thì không cho chạy tiếp, vì sẽ viết đè chương */
  const fetchRun = async () => {
    const unfinished = await callApi("/api/writing_runs", quiet);
    const run = (Array.isArray(unfinished) ? unfinished : []).find((r) => Number(r.id) === runId);
    if (run) return { run, isLatest: true };
    return { run: await callApi(`/api/writing_runs/${runId}`, quiet), isLatest: false };
  };

  /* Lượt cũ của chương đã viết lại: chữ của nó là bản AI cuối cùng có trước lượt kế tiếp. null khi chưa có lượt nào sau nó viết ra chữ */
  const findOldVersionId = async (run) => {
    const runs = await callApi(`/api/chapters/${run.chapter_id}/writing_runs`, quiet);
    const next = runs.filter((r) => Number(r.id) > runId && r.draft_chapter_version_id).at(-1);
    if (!next) return null;
    const versions = await callApi(`/api/chapters/${run.chapter_id}/chapter_versions`, quiet);
    const own = versions.filter(
      (v) => v.id >= run.draft_chapter_version_id && String(v.source).startsWith("ai_") && v.created_at < next.created_at
    );
    return own.length ? own.at(-1).id : run.draft_chapter_version_id;
  };

  const fetchDetails = async (run) => {
    const found = {};
    const step = _liveStepOf(run);
    const isAfterDraft = _LIVE_AFTER_DRAFT.has(step);
    if (isAfterDraft || run.status === "error") {
      found.chapter = await callApi(`/api/chapters/${run.chapter_id}`, quiet);
      const oldVersionId = run.status === "done" ? await findOldVersionId(run) : null;
      found.isRewritten = Boolean(oldVersionId);
      const versionId = oldVersionId || (isAfterDraft ? found.chapter.current_chapter_version_id : run.draft_chapter_version_id);
      const version = versionId
        ? await callApi(`/api/chapters/${run.chapter_id}/chapter_versions/${versionId}`, quiet)
        : null;
      found.savedText = version ? version.content : "";
      found.draftText = isAfterDraft ? null : found.savedText;
    }
    if (run.status === "done") {
      const steps = await callApi(`/api/writing_steps?chapter_id=${run.chapter_id}`, quiet);
      found.draftMs = (Array.isArray(steps) ? steps : [])
        .filter((s) => Number(s.writing_run_id) === runId && s.role === "draft")
        .reduce((sum, s) => sum + Number(s.elapsed_ms || 0), 0);
    }
    if (!live.overview || run.status === "done") {
      found.overview = await callApi(`/api/books/${run.book_id}/overview`, quiet);
    }
    return found;
  };

  const getRunKey = (run) =>
    [run.status, run.failed_status, run.draft_chapter_version_id, run.error, run.error_code].join("|");

  const schedulePoll = (delay) => {
    clearTimeout(pollTimer);
    if (!isClosed) pollTimer = setTimeout(poll, delay);
  };

  const poll = async () => {
    const seq = ++pollSeq;
    clearTimeout(pollTimer);
    const isOld = () => isClosed || isStale() || seq !== pollSeq;
    try {
      const { run, isLatest } = await fetchRun();
      if (isOld()) return;
      const before = live.run;
      const isNew = !before || getRunKey(before) !== getRunKey(run);
      const found = isNew ? await fetchDetails(run) : {};
      if (isOld()) return;
      if (before && before.status === "error" && run.status !== "error") {
        live.clock = null;
        /* chạy tiếp bước Viết chương là viết lại từ đầu */
        if (run.status === "drafting") {
          closeStream();
          Object.assign(live, { received: "", savedText: null, draftText: null, firstTokenMs: null, scene: null });
        }
      }
      Object.assign(live, found, { run, isLatest, loadFailed: false, isLost: false });
      onRunRead(isNew);
    } catch (err) {
      if (isOld()) return;
      if (err && (err.status === 401 || err.isSessionExpired)) return;
      if (err && err.status === 404) {
        live.isMissing = true;
        live.run = null;
        closeStream();
        onRunRead(true);
        return;
      }
      live.loadFailed = !live.run;
      live.isLost = Boolean(live.run);
      if (live.loadFailed) onRunRead(true);
      else sync();
      schedulePoll(_LIVE_IDLE_POLL_MS);
    }
  };

  const onRunRead = (isNew) => {
    if (isNew && live.run) _writeCurrentBookId(live.run.book_id);
    sync();
    if (!live.run) {
      if (isNew) placeLandscape();
      return;
    }
    const { status } = live.run;
    const step = _liveStepOf(live.run);
    /* tải lại trang giữa chừng: máy chủ còn giữ chữ đã nhận và giờ bắt đầu, đọc một lần là đủ */
    const hasBuffer = status !== "done" && (step === "drafting" || _LIVE_AFTER_DRAFT.has(step));
    if (status === "drafting" || (hasBuffer && !didReadBuffer)) connectStream();
    else isTextKnown = true;
    if (isNew) placeLandscape();
    if (status !== "done") schedulePoll(_resolveWritingRunStepInfo(live.run).isRunning ? _LIVE_POLL_MS : _LIVE_IDLE_POLL_MS);
  };

  /* ---------- nghe chữ ---------- */

  const closeStream = () => {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
    if (source) source.close();
    source = null;
  };

  const connectStream = () => {
    if (isClosed || source || reconnectTimer) return;
    const es = new EventSource(`/api/writing_runs/${runId}/stream`);
    source = es;
    let part = "";
    /* vừa bấm Chạy tiếp thì máy chủ còn phát lại lần trước, mở đầu bằng "done"; giữ riêng, chưa đưa lên màn */
    let isReplay = null;
    const read = (event) => {
      try {
        return JSON.parse(event.data) || {};
      } catch (_err) {
        return {};
      }
    };
    const setClock = (data) => {
      if (data.elapsed_ms !== undefined && data.elapsed_ms !== null) live.clock = { ms: Number(data.elapsed_ms), at: Date.now() };
      live.firstTokenMs = data.first_token_ms === undefined || data.first_token_ms === null ? null : Number(data.first_token_ms);
      live.scene = data.scene_index && data.scene_count ? { index: Number(data.scene_index), count: Number(data.scene_count) } : null;
      if (live.scene) live.sceneTotal = live.scene.count;
    };
    let lastState = null;
    es.addEventListener("reset", () => {
      part = "";
      isReplay = false;
      Object.assign(live, { received: "", firstTokenMs: null, scene: null, clock: { ms: 0, at: Date.now() } });
      sync();
    });
    es.addEventListener("state", (event) => {
      lastState = read(event);
      if (isReplay === null) isReplay = lastState.stage === "done";
      if (isReplay) return;
      if (lastState.stage === "waiting_first") {
        live.received = "";
        isTextKnown = true;
      }
      setClock(lastState);
      sync();
    });
    es.onmessage = (event) => {
      const { text } = read(event);
      if (typeof text !== "string" || !text) return;
      part += text;
      if (isReplay) return;
      live.received = part;
      isTextKnown = true;
      sync();
    };
    /* hết chữ hay mất kết nối: hỏi lại lượt viết; vẫn ở bước Viết chương thì nối lại sau một nhịp */
    const finish = async () => {
      if (source !== es) return;
      closeStream();
      const timer = setTimeout(() => {
        reconnectTimer = null;
        if (live.run && live.run.status === "drafting") connectStream();
      }, _LIVE_RECONNECT_MS);
      reconnectTimer = timer;
      await poll();
      if (isClosed || !live.run || live.run.status === "drafting") return;
      if (reconnectTimer === timer) closeStream();
      didReadBuffer = true;
      isTextKnown = true;
      if (isReplay && part) {
        live.received = part;
        setClock(lastState);
      }
      sync();
    };
    es.addEventListener("done", finish);
    es.onerror = finish;
  };

  /* ---------- tranh ---------- */

  let openedFor = ""; // hòn núi đang vẽ
  let berth = null; // bến đi, bến tới của thuyền
  let voyage = null; // chỗ thuyền đang hiện trên tranh; đích thì tính từ live

  const getVoyageGoal = () => _getLiveVoyage(live.run, getShownText(), live.sceneTotal, isSavedNow());

  const placeLandscape = () => {
    const Full = window.LandscapeFull;
    if (!Full || (live.run && !isTextKnown)) return;
    const M = window.LandscapeMountain;
    const { book, progress_counts: counts = {} } = live.overview || {};
    const mountain = book
      ? M.mountainOf({ id: book.id, written: counts.written_chapter_count, planned: counts.planned_total_chapters, act: counts.current_act_number })
      : M.nextBookMountain();
    const key = JSON.stringify([mountain, sheet.hidden]);
    if (key === openedFor) return;
    openedFor = key;
    if (live.run && !voyage) voyage = getVoyageGoal();
    Full.open(screen, {
      name: "live",
      restAfter: 6,
      place: (s, f, element) => {
        berth = _livePlaceLandscape(s, f, element, mountain);
        if (voyage) _paintLiveVoyage(s, berth, voyage);
      },
    });
  };

  /* Đưa thuyền tới chỗ mới theo từng nhịp chèo; đang chèo dở thì hết nhịp mới tính tiếp. */
  const sail = () => {
    const V = window.LandscapeView;
    if (isClosed || !berth || !voyage || !live.run || V.isPlaying("enter") || V.isPlaying("live_boat")) return;
    const from = voyage;
    const to = getVoyageGoal();
    const isSameScene = JSON.stringify([from.lanterns, from.mist, from.water]) === JSON.stringify([to.lanterns, to.mist, to.water]);
    const isArriving = to.p === 1 && from.p < 1;
    /* tranh đứng yên phải vẽ lại cả tấm mỗi lần, nên chờ thuyền đi xa hơn mới vẽ */
    if (isSameScene && !isArriving && Math.abs(to.p - from.p) < (V.isMoving() ? 0.002 : 0.012)) return;
    const s = V.state();
    const ripple = (strength) => V.isMoving() && s.addRipple(s.activeBoat.x, s.camera.horizon - berth.boat.y, strength);
    if (to.lanterns.length > from.lanterns.length) ripple(-0.8);
    V.playTransition(
      "live_boat",
      isArriving ? 3.6 : 2.4,
      (u) => {
        voyage = u < 1 ? _blendLiveVoyage(from, to, V.easeInOut(u)) : to;
        _paintLiveVoyage(s, berth, voyage);
      },
      () => {
        if (isArriving && !isClosed) ripple(1);
        sail();
      }
    );
  };

  const close = () => {
    isClosed = true;
    closeStream();
    clearTimeout(pollTimer);
    clearInterval(tickTimer);
    window.removeEventListener("keydown", onKey, true);
  };
  _liveClose = close;

  container.replaceChildren(screen);
  sheet.hidden = true;
  setFollow(true);
  tickTimer = setInterval(() => {
    if (isStale()) close();
    else if (live.run && live.run.status === "done") sail();
    else if (live.run) sync();
  }, 1000);
  await poll();
}

/* ---------- chuyến thuyền: tranh đang ở đâu trong lượt viết ---------- */

/* Phần đường dành cho bước Viết chương; còn lại là sửa văn và ghi sổ. Tới 1 thì mặt trời chạm nước,
   nên chỉ lượt đã xong mới được 1. */
const _LIVE_DRAFT_SHARE = 0.82;
const _LIVE_STEP_PLACES = { refining: 0.88, summarizing: 0.92, updating_state: 0.96, done: 1 };

/** p: thuyền đi được bao nhiêu phần đường; lanterns: chỗ thả hoa đăng của từng cảnh đã xong.
    Tính lại từ chữ đang có, nên tải lại trang thì thuyền và hoa đăng vẫn ở chỗ cũ. */
function _getLiveVoyage(run, text, sceneTotal, isSaved) {
  const step = _liveStepOf(run);
  /* dòng *** ngăn hai cảnh, như split_chapter_scenes ở máy chủ */
  const scenes = text.split(/^[ \t]*\*{3}[ \t\r]*$/m).map(_countLiveWords).filter(Boolean);
  const finished = isSaved ? scenes.length : Math.max(0, scenes.length - 1);
  const total = Math.max(1, scenes.length, isSaved ? 0 : sceneTotal);
  /* chưa biết cảnh đang viết dài bao nhiêu: càng nhiều chữ càng gần chỗ hết cảnh, không vượt qua */
  const words = isSaved ? 0 : scenes[scenes.length - 1] || 0;
  const drafted = (finished + 1 - Math.exp(-words / 1100)) / total;
  const isError = run.status === "error";
  return {
    p: _LIVE_STEP_PLACES[step] || drafted * _LIVE_DRAFT_SHARE,
    lanterns: Array.from({ length: finished }, (_, i) => ({
      at: ((i + 1) / total) * _LIVE_DRAFT_SHARE,
      alpha: isError && !isSaved ? 0.28 : 1,
    })),
    mist: isError && !_isRunStopped(run) ? 2.6 : 1,
    water: isError ? 0.16 : 1,
  };
}

/** Khoảng giữa hai chỗ của chuyến thuyền; hoa đăng mới thì hiện dần. */
function _blendLiveVoyage(from, to, t) {
  const mix = window.LandscapeView.mix;
  return {
    p: mix(from.p, to.p, t),
    lanterns: to.lanterns.map((d, i) => ({ at: d.at, alpha: mix(from.lanterns[i]?.alpha || 0, d.alpha, t) })),
    mist: mix(from.mist, to.mist, t),
    water: mix(from.water, to.water, t),
  };
}

/** Núi, mặt trời đứng ở đâu; trả về bến đi, bến tới của thuyền cho _paintLiveVoyage. */
function _livePlaceLandscape(s, f, element, mountain) {
  const narrow = window.innerWidth <= 900;
  const sheetWidth = narrow ? 0 : element.querySelector(".live-sheet").offsetWidth / f.height;
  const free = f.aspect - sheetWidth;
  const horizon = narrow ? 0.62 : 0.43;
  const zoom = Math.min(1.3, ((1 - horizon) * 0.62) / (f.mountainHeight * 0.6));
  const radius = narrow ? 0.036 : 0.06;
  const top = 1 - horizon - radius - (narrow ? 0.13 : 0.05);
  s.setBooks([mountain]);
  s.camera = { x: 0.4, zoom, horizon, anchorX: (free * 0.27 + 0.4 * zoom) / f.aspect, mountainHeight: f.mountainHeight, gap: f.gap };
  Object.assign(s, {
    discRadius: radius,
    discX: (free * 0.7) / f.aspect,
    discY: top * 0.92,
    farAlpha: 0.8,
    lotus: 0,
    storkHeight: narrow ? 1.2 : 0.3,
    hideBookLanterns: true,
  });
  element.style.setProperty("--head-end", `${Math.round((free * 0.7 - radius) * f.height - 24)}px`);
  return {
    start: 0.16,
    end: free - 0.16,
    sunHigh: top * 0.92,
    sunLow: radius + 0.004,
    boat: narrow ? { y: 0.052, h: 0.095 } : { y: 0.105, h: 0.15 },
  };
}

function _paintLiveVoyage(s, berth, voyage) {
  const mix = window.LandscapeView.mix;
  const xOf = (at) => mix(berth.start, berth.end, at);
  Object.assign(s, {
    activeBoat: { ...berth.boat, x: xOf(voyage.p), alpha: 1 },
    extraLanterns: voyage.lanterns.map((d, i) => ({ x: xOf(d.at) - 0.115, y: 0.05 + 0.022 * (i % 2), h: 0.085, alpha: d.alpha })),
    discY: mix(berth.sunHigh, berth.sunLow, voyage.p ** 1.15),
    mist: voyage.mist,
    waterSpeed: voyage.water,
  });
}
