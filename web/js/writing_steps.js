/* ==========================================================================
   writing_steps.js — Màn "Lần gọi AI" của sách và ngăn chi tiết
   ========================================================================== */

function _formatStepIntVi(value) {
  const num = Math.trunc(Number(value) || 0);
  return String(num).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

/* ==========================================================================
   GĐ8b-NV04 — Màn "Lần gọi AI" của sách, ngăn chi tiết
   ========================================================================== */

const _AI_CALL_ROLE_LABELS = Object.freeze({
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
  one_pass: "Viết một lần",
});

let _aiCallsNextTab = null;
let _aiCallsRenderGen = 0;

function _aiCallRoleLabel(role) {
  return _AI_CALL_ROLE_LABELS[String(role || "")] || "Gọi AI";
}

function _aiMsg(key, params, fallback) {
  if (typeof _uiGetMessage === "function") {
    const res = _uiGetMessage(key, params || {});
    if (res && res.title) return res;
  }
  return { title: fallback || key, body: "" };
}

function _formatCompactTokenVi(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return _aiMsg("ai_token_unknown", {}, "chưa biết").title;
  }
  const n = Number(value);
  if (Math.abs(n) >= 1000000) {
    const m = n / 1000000;
    const rounded = m >= 100 ? Math.round(m).toString() : m.toFixed(2).replace(/\.?0+$/, "");
    return `${rounded.replace(".", ",")} triệu`;
  }
  if (Math.abs(n) >= 1000) {
    const k = n / 1000;
    const rounded = k >= 10 ? Math.round(k).toString() : k.toFixed(1).replace(/\.?0+$/, "");
    return `${rounded.replace(".", ",")} nghìn`;
  }
  return _formatStepIntVi(n);
}

function _formatDurationMsVi(ms, { longStyle = false } = {}) {
  if (ms === null || ms === undefined || Number.isNaN(Number(ms))) {
    return _aiMsg("ai_token_unknown", {}, "chưa biết").title;
  }
  const totalMs = Math.max(0, Number(ms));
  const totalSec = totalMs / 1000;
  if (longStyle || totalSec >= 3600) {
    const wholeSec = Math.floor(totalSec);
    const hours = Math.floor(wholeSec / 3600);
    const mins = Math.floor((wholeSec % 3600) / 60);
    const secs = wholeSec % 60;
    if (hours > 0) {
      return mins > 0 ? `${hours} giờ ${mins} phút` : `${hours} giờ`;
    }
    if (mins > 0) {
      return secs > 0 && !longStyle
        ? `${mins} phút ${String(secs).padStart(2, "0")} giây`
        : `${mins} phút`;
    }
    return `${Math.max(0, Math.round(totalSec))} giây`;
  }
  if (totalSec >= 60) {
    const wholeSec = Math.floor(totalSec);
    const mins = Math.floor(wholeSec / 60);
    const secs = wholeSec % 60;
    return `${mins} phút ${String(secs).padStart(2, "0")} giây`;
  }
  return `${totalSec.toFixed(1).replace(".", ",")} giây`;
}

function _formatStartClockVi(createdAtIso, elapsedMs) {
  if (!createdAtIso) return _aiMsg("ai_token_unknown", {}, "chưa biết").title;
  const endMs = new Date(createdAtIso).getTime();
  if (Number.isNaN(endMs)) return _aiMsg("ai_token_unknown", {}, "chưa biết").title;
  const dur = elapsedMs !== null && elapsedMs !== undefined ? Math.max(0, Number(elapsedMs)) : 0;
  const startDate = new Date(endMs - dur);
  if (typeof formatTimeVi === "function") {
    return formatTimeVi(startDate);
  }
  const hh = String(startDate.getHours()).padStart(2, "0");
  const mm = String(startDate.getMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

function _formatRowClockVi(createdAtIso) {
  if (!createdAtIso) return "—";
  const d = new Date(createdAtIso);
  if (Number.isNaN(d.getTime())) return "—";
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

/** rawText là câu lỗi gốc: số giây đã chờ lấy ở đó, không có thì câu báo không nêu số. */
function _getAiErrorMessageInfo(errorKind, rawText = "") {
  const k = String(errorKind || "").trim();
  const validKey = k ? `ai_err_${k}` : "";
  if (validKey && typeof UI_TEXT === "object" && UI_TEXT && UI_TEXT.messages && UI_TEXT.messages[validKey]) {
    const seconds = String(rawText || "").match(/(\d+(?:[.,]\d+)?)\s*giây/i);
    const msg = _aiMsg(validKey, { s: seconds ? seconds[1] : k === "first_token_timeout" ? 120 : 60 }, "");
    if (msg && msg.title) {
      return { title: _uiStripUnknownTimeoutNumber(msg.title, k, rawText), body: msg.body || "" };
    }
  }
  return {
    title: "Lần gọi gặp lỗi.",
    body: "Xem chi tiết lần gọi để biết thêm thông tin.",
  };
}

function _stripTrailingDot(text) {
  return String(text || "").replace(/\.+$/, "").trim();
}

/** Lần gọi cũ không ghi loại lỗi: câu trả lời chưa đạt chỉ còn dấu ở Cửa kiểm, là "gọi lại" kèm lỗi. */
function _getAiStepErrorKind(step) {
  const kind = String((step && step.error_kind) || "").trim();
  if (kind || !step || String(step.error || "").trim()) return kind;
  const gates = Array.isArray(step.gate_results_json) ? step.gate_results_json : [];
  return gates.some((g) => g && g.result === "retried" && Array.isArray(g.errors) && g.errors.length > 0) ? "gate_failed" : "";
}

function _isEarlierAttempt(a, b) {
  const ai = Number(a.attempt_index || 0);
  const bi = Number(b.attempt_index || 0);
  return ai > 0 && bi > 0 ? ai < bi : Number(a.id) < Number(b.id);
}

function _classifyAiCallOutcome(step, siblings) {
  if (step && step._isRunningPlaceholder) {
    return {
      kind: "now",
      label: _aiMsg("ai_end_running", {}, "Đang nhận chữ").title,
      reason: _aiMsg("ai_reason_running", {}, "Chưa kết thúc").title,
      isError: false,
      errBody: "",
    };
  }
  const gateResults = Array.isArray(step && step.gate_results_json)
    ? step.gate_results_json
    : [];
  const hasErrorText = Boolean(step && String(step.error || "").trim());
  const errorKind = _getAiStepErrorKind(step);
  const hasErrorKind = Boolean(errorKind);
  const hasFellBackGate = gateResults.some(
    (g) => g && g.result === "fell_back"
  );
  const roleName = String((step && step.role) || "");

  // Chỉ gắn "Báo lùi" khi có dấu rõ là bước giữ bản trước (refine/brief) mà không có lỗi cổng AI.
  if (
    !hasErrorText &&
    hasFellBackGate &&
    (roleName === "refine" || roleName === "brief")
  ) {
    return {
      kind: "warn",
      label: _aiMsg("ai_end_fell_back", {}, "Báo lùi").title,
      reason: _aiMsg("ai_end_fell_back", {}, "Báo lùi").title,
      isError: false,
      errBody: "",
    };
  }

  if (hasErrorText || hasErrorKind) {
    const errInfo = _getAiErrorMessageInfo(errorKind, step.error);
    return {
      kind: "err",
      label: _stripTrailingDot(errInfo.title),
      reason: _stripTrailingDot(errInfo.title),
      isError: true,
      errBody: errInfo.body || "",
    };
  }

  const sameGroup = Array.isArray(siblings)
    ? siblings.filter(
        (s) =>
          s &&
          !s._isRunningPlaceholder &&
          (s.writing_run_id ?? null) === (step.writing_run_id ?? null) &&
          s.role === step.role
      )
    : [];
  const hasPriorError = sameGroup.some((s) => _isEarlierAttempt(s, step) && _hasAiCallError(s));
  const hasRetriedGate = gateResults.some((g) => g && g.result === "retried");

  if (hasPriorError || hasRetriedGate) {
    return {
      kind: "ok",
      label: _aiMsg("ai_end_retried", {}, "Gọi lại, rồi đạt").title,
      reason: _aiMsg("ai_reason_done", {}, "AI trả lời xong").title,
      isError: false,
      errBody: "",
    };
  }

  return {
    kind: "ok",
    label: _aiMsg("ai_end_passed", {}, "Đạt").title,
    reason: _aiMsg("ai_reason_done", {}, "AI trả lời xong").title,
    isError: false,
    errBody: "",
  };
}

function _buildAiEndSpan(outcome) {
  const span = document.createElement("span");
  span.className = `end ${outcome.kind === "ok" ? "ok" : outcome.kind === "err" ? "err" : outcome.kind === "warn" ? "warn" : ""}`.trim();
  if (outcome.kind === "ok" && typeof _uiCreateIcon === "function") {
    span.appendChild(_uiCreateIcon("i-check", "ic ic-sm"));
  } else if (outcome.kind === "err" && typeof _uiCreateIcon === "function") {
    span.appendChild(_uiCreateIcon("i-warn", "ic ic-sm"));
  } else if (outcome.kind === "warn") {
    const dot = document.createElement("span");
    dot.className = "lvl observe ai-dot-only";
    span.appendChild(dot);
  }
  span.appendChild(document.createTextNode(outcome.label));
  return span;
}

function _formatTokenCellText(val) {
  if (val === null || val === undefined) {
    const span = document.createElement("span");
    span.className = "muted";
    span.textContent = _aiMsg("ai_token_unknown", {}, "chưa biết").title;
    return span;
  }
  return document.createTextNode(_formatStepIntVi(val));
}

function _makeCollapsibleRow(titleText, rightText, contentNode, { expanded = false, disabled = false, tagEl = null } = {}) {
  const row = document.createElement("div");
  row.className = `srow${expanded && !disabled ? " is-open" : ""}`;

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "srow-h";
  btn.setAttribute("aria-expanded", expanded && !disabled ? "true" : "false");
  if (disabled) {
    btn.disabled = true;
    btn.appendChild(document.createElement("span")).className = "chev";
  } else if (typeof _uiCreateIcon === "function") {
    btn.appendChild(_uiCreateIcon("i-chev", "ic ic-sm chev"));
  }

  const tSpan = document.createElement("span");
  tSpan.className = "srow-t";
  tSpan.textContent = titleText;
  btn.appendChild(tSpan);

  const xSpan = document.createElement("span");
  xSpan.className = "srow-x mono-num";
  xSpan.textContent = rightText || "";
  btn.appendChild(xSpan);

  const rSpan = document.createElement("span");
  rSpan.className = "srow-r";
  if (tagEl) rSpan.appendChild(tagEl);
  btn.appendChild(rSpan);

  const body = document.createElement("div");
  body.className = "srow-b";
  if (contentNode) body.appendChild(contentNode);

  if (!disabled) {
    btn.addEventListener("click", () => {
      const nextOpen = !row.classList.contains("is-open");
      row.classList.toggle("is-open", nextOpen);
      btn.setAttribute("aria-expanded", nextOpen ? "true" : "false");
    });
  }

  row.appendChild(btn);
  row.appendChild(body);
  return { row, btn, body };
}

function _describeRetryReason(step) {
  const ek = _getAiStepErrorKind(step);
  if (ek === "truncated_output" || step.finish_reason === "length") {
    return _aiMsg("ai_retry_draft_cut", {}, "Chữ trả về bị cắt vì trần đầu ra, app gọi tiếp để viết nốt").title;
  }
  if (ek === "empty_response") {
    return _aiMsg("ai_retry_empty", {}, "AI trả rỗng, app gọi lại một lần").title;
  }
  if (ek || String((step && step.error) || "").trim()) {
    return _stripTrailingDot(_getAiErrorMessageInfo(ek, step.error).title);
  }
  return _aiMsg("ai_end_passed", {}, "Đạt").title;
}

function _humanBlockStatusLabel(status, droppedCount) {
  if (status === "trimmed") {
    return _aiMsg("w_pack_cut", { k: droppedCount || 0 }, `Bị cắt bớt, bỏ ${droppedCount || 0} mục`).title;
  }
  if (status === "dropped") {
    return _aiMsg("w_pack_dropped", { k: droppedCount || 0 }, `Bị bỏ, ${droppedCount || 0} mục`).title;
  }
  return _aiMsg("w_pack_need", {}, "Bắt buộc").title;
}

async function openAiCallDetailDrawer(stepId, trigger = null, siblingSteps = null) {
  if (typeof _uiOpenDrawer !== "function") return;

  let detail;
  try {
    detail = await callApi(`/api/writing_steps/${encodeURIComponent(stepId)}`);
  } catch (_err) {
    return;
  }

  let siblings = Array.isArray(siblingSteps) ? siblingSteps : [];
  // Lần gọi không có mã lượt thì cả chương không cho biết lần nào đi với lần nào
  if (siblings.length === 0 && detail.chapter_id && detail.writing_run_id != null) {
    try {
      const chapSteps = await callApi(
        `/api/writing_steps?chapter_id=${encodeURIComponent(detail.chapter_id)}`,
        { silentError: true }
      );
      if (Array.isArray(chapSteps)) siblings = chapSteps;
    } catch (_e) {
      siblings = [];
    }
  }

  const outcome = _classifyAiCallOutcome(detail, siblings);
  const roleLabel = _aiCallRoleLabel(detail.role);
  const subtitle = detail.chapter_number
    ? `Chương ${detail.chapter_number} · ${roleLabel}`
    : roleLabel;

  const hTag = document.createElement("span");
  hTag.className = `tag${outcome.kind === "err" ? " warn" : outcome.kind === "ok" ? " ok" : ""}`;
  hTag.textContent = outcome.kind === "err" ? "Lỗi" : outcome.label;

  const bodyNode = document.createElement("div");

  const retrySiblings = siblings.filter(
    (s) =>
      s &&
      !s._isRunningPlaceholder &&
      (s.writing_run_id ?? null) === (detail.writing_run_id ?? null) &&
      s.role === detail.role
  );

  if (outcome.isError) {
    const recovered = retrySiblings.some(
      (s) => _isEarlierAttempt(detail, s) && !_hasAiCallError(s)
    );
    const errBox = document.createElement("div");
    errBox.className = recovered ? "msg ai-mb-14" : "msg err ai-mb-14";
    if (!recovered && typeof _uiCreateIcon === "function") {
      errBox.appendChild(_uiCreateIcon("i-warn", "ic"));
    }
    const errContent = document.createElement("div");
    const errTitle = document.createElement("div");
    errTitle.className = "msg-t";
    errTitle.textContent = recovered ? _describeRetryReason(detail) : `${outcome.label}.`;
    errContent.appendChild(errTitle);
    if (!recovered && outcome.errBody) {
      errContent.appendChild(document.createTextNode(outcome.errBody));
    }
    errBox.appendChild(errContent);
    bodyNode.appendChild(errBox);
  }

  const unknownTxt = _aiMsg("ai_token_unknown", {}, "chưa biết").title;
  const dl = document.createElement("dl");
  dl.className = "kv tight";
  const addKv = (kText, vText) => {
    const dt = document.createElement("dt");
    dt.textContent = kText;
    const dd = document.createElement("dd");
    dd.textContent = vText;
    dl.appendChild(dt);
    dl.appendChild(dd);
  };

  addKv(
    "Bắt đầu",
    [_formatStartClockVi(detail.created_at, detail.elapsed_ms), _formatAiDay(detail.created_at).toLowerCase()]
      .filter(Boolean)
      .join(", ")
  );
  addKv(
    "Chờ chữ đầu",
    detail.first_token_ms !== null && detail.first_token_ms !== undefined
      ? _formatDurationMsVi(detail.first_token_ms)
      : outcome.isError && !detail.output_text
      ? _aiMsg("ai_no_text_yet").title
      : unknownTxt
  );
  addKv(
    "Tổng thời gian",
    detail.elapsed_ms !== null && detail.elapsed_ms !== undefined
      ? _formatDurationMsVi(detail.elapsed_ms)
      : unknownTxt
  );
  addKv("Model", detail.model ? String(detail.model) : unknownTxt);
  addKv(
    "Trần đầu ra đã gửi",
    detail.max_output_tokens_sent !== null && detail.max_output_tokens_sent !== undefined
      ? `${_formatStepIntVi(detail.max_output_tokens_sent)} token, theo Thiết lập`
      : unknownTxt
  );
  const fmtTok = (v) =>
    v !== null && v !== undefined ? _formatStepIntVi(v) : unknownTxt;
  addKv(_aiMsg("ai_tokens_sent").title, fmtTok(detail.input_tokens));
  addKv(_aiMsg("ai_tokens_received").title, fmtTok(detail.output_tokens));
  addKv(_aiMsg("ai_tokens_thinking").title, fmtTok(detail.reasoning_tokens));
  addKv(_aiMsg("ai_tokens_cached").title, fmtTok(detail.cached_input_tokens));
  addKv("Lý do kết thúc", outcome.reason);
  bodyNode.appendChild(dl);

  // Chuỗi các lần thử của cùng lượt + vai
  if (retrySiblings.length >= 2) {
    retrySiblings.sort((a, b) => {
      const ia = Number(a.attempt_index || 0);
      const ib = Number(b.attempt_index || 0);
      if (ia && ib && ia !== ib) return ia - ib;
      return Number(a.id) - Number(b.id);
    });

    const chainSec = document.createElement("div");
    chainSec.className = "side-sec";
    const chainLbl = document.createElement("div");
    chainLbl.className = "label-sm";
    chainLbl.textContent = "Các lần thử của bước này";
    chainSec.appendChild(chainLbl);

    const ul = document.createElement("ul");
    ul.className = "chain ai-mt-8";
    retrySiblings.forEach((sib, idx) => {
      const li = document.createElement("li");
      const sibOutcome = _classifyAiCallOutcome(sib, retrySiblings);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `link end${sibOutcome.kind === "ok" ? " ok" : sibOutcome.kind === "err" ? " err" : ""}`;
      const attemptNo = sib.attempt_index || idx + 1;
      if (sibOutcome.kind === "ok" && typeof _uiCreateIcon === "function") {
        btn.appendChild(_uiCreateIcon("i-check", "ic ic-sm"));
      }
      btn.appendChild(document.createTextNode(`Lần ${attemptNo} · #${sib.id}`));
      btn.addEventListener("click", () => {
        openAiCallDetailDrawer(sib.id, btn, retrySiblings);
      });
      li.appendChild(btn);

      const reasonSpan = document.createElement("span");
      reasonSpan.className = "muted";
      reasonSpan.textContent = _describeRetryReason(sib);
      li.appendChild(reasonSpan);
      ul.appendChild(li);
    });
    chainSec.appendChild(ul);
    bodyNode.appendChild(chainSec);
  }

  // Gói gửi đi: chỉ hiện khi có packet_log_json
  const packetLog = detail.packet_log_json;
  if (packetLog && typeof packetLog === "object" && Array.isArray(packetLog.blocks) && packetLog.blocks.length > 0) {
    const packSec = document.createElement("div");
    packSec.className = "side-sec";
    const packLbl = document.createElement("div");
    packLbl.className = "label-sm";
    packLbl.textContent = "Gói gửi đi: đã chọn, đã bỏ, đã tóm";
    packSec.appendChild(packLbl);

    const selList = document.createElement("ul");
    selList.className = "sel-list ai-mt-6";
    const allDropped = Array.isArray(packetLog.dropped_items)
      ? packetLog.dropped_items
      : [];
    for (const blk of packetLog.blocks) {
      if (!blk || typeof blk !== "object") continue;
      const li = document.createElement("li");
      const left = document.createElement("span");
      left.textContent = String(blk.label || blk.group || "Phần gói");
      const blkDropped = allDropped.filter((d) => d && d.group === blk.group);
      const status = String(blk.status || "sent");
      const droppedCnt = blkDropped.length;
      const sm = document.createElement("small");
      if (status === "trimmed" || status === "dropped") {
        const stTxt = _humanBlockStatusLabel(status, droppedCnt);
        const rawReason = String(blk.reason || "").trim();
        const isReadableReason =
          rawReason &&
          !/^[a-z0-9_]+$/.test(rawReason) &&
          !/C-\d+|E-\d+|S-\d+|G-\d+|T-\d+|D-\d+|F-\d+/.test(rawReason);
        sm.textContent = isReadableReason ? `${stTxt} · ${rawReason}` : stTxt;
      } else if (!blk.droppable) {
        sm.textContent = _aiMsg("w_pack_need", {}, "Bắt buộc").title;
      }
      if (sm.textContent) left.appendChild(sm);
      const right = document.createElement("span");
      right.className = "mono-num";
      right.textContent = `${_formatStepIntVi(blk.chars || 0)} ký tự`;
      li.appendChild(left);
      li.appendChild(right);
      selList.appendChild(li);
    }
    packSec.appendChild(selList);
    bodyNode.appendChild(packSec);
  }

  // 5 khối gập theo trang mẫu
  const foldsSec = document.createElement("div");
  foldsSec.className = "side-sec srows";

  const makePreText = (text) => {
    const div = document.createElement("div");
    div.className = "pack-text";
    div.textContent = text;
    return div;
  };

  /** Khối chữ có nút Chép. Trình duyệt không cho chép thì bôi đen sẵn để tác giả tự chép. */
  const makeCopyText = (text) => {
    const pre = makePreText(text);
    const btn = _pdCreateEl("button", "btn btn-sm ai-mt-8", _uiCreateIcon("i-copy", "ic ic-sm"), "Chép");
    btn.type = "button";
    btn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(text);
        showToast("Đã chép.");
      } catch (_err) {
        window.getSelection().selectAllChildren(pre);
      }
    });
    return _pdCreateEl("div", "", pre, btn);
  };

  const inputObj = detail.input_json && typeof detail.input_json === "object"
    ? detail.input_json
    : {};
  const msgs = Array.isArray(inputObj.messages) ? inputObj.messages : [];
  const inputText = msgs.length
    ? msgs
        .map((m) => {
          const rLabel =
            m && m.role === "system"
              ? "Hệ thống"
              : m && m.role === "assistant"
              ? "AI"
              : "Người dùng";
          return `${rLabel}: ${String((m && m.content) || "")}`;
        })
        .join("\n\n")
    : unknownTxt;
  foldsSec.appendChild(_makeCollapsibleRow("Đầu vào đã gửi", "", msgs.length ? makeCopyText(inputText) : makePreText(inputText)).row);

  const outputNode = detail.output_text
    ? makeCopyText(String(detail.output_text))
    : makePreText(_aiMsg("ai_no_text").title);
  foldsSec.appendChild(_makeCollapsibleRow("Câu trả lời của AI", "", outputNode).row);

  const paramsObj = inputObj.params && typeof inputObj.params === "object" ? inputObj.params : {};
  const paramParts = [];
  if (paramsObj.temperature !== undefined && paramsObj.temperature !== null) {
    paramParts.push(`nhiệt độ ${String(paramsObj.temperature).replace(".", ",")}`);
  }
  const maxTokVal = paramsObj.max_tokens ?? detail.max_output_tokens_sent;
  if (maxTokVal !== undefined && maxTokVal !== null) {
    paramParts.push(`trần đầu ra ${_formatStepIntVi(maxTokVal)}`);
  }
  const reasoningEff = paramsObj.reasoning_effort;
  if (reasoningEff !== undefined) {
    paramParts.push(
      reasoningEff && reasoningEff !== "none" ? "suy nghĩ bật" : "suy nghĩ tắt"
    );
  }
  foldsSec.appendChild(
    _makeCollapsibleRow("Tham số", "", makePreText(paramParts.length ? paramParts.join(" · ") : unknownTxt)).row
  );

  const pvObj = detail.prompt_version && typeof detail.prompt_version === "object"
    ? detail.prompt_version
    : {};
  const pvEntries = Object.entries(pvObj);
  const pvText = pvEntries.length
    ? pvEntries.map(([k, v]) => `${k}: bản ${v}`).join("\n")
    : unknownTxt;
  foldsSec.appendChild(_makeCollapsibleRow("Phiên bản lời dặn", "", makePreText(pvText)).row);

  const switches = Object.entries(detail.switches_json || {}).map(
    ([key, val]) => `${_PRESET_FIELD_LABELS[key] || key}: ${_formatPresetConflictValue(key, val, true)}`
  );
  foldsSec.appendChild(_makeCollapsibleRow("Công tắc", "", makePreText(switches.join("\n") || "—")).row);

  const gateArr = Array.isArray(detail.gate_results_json) ? detail.gate_results_json : [];
  let gateText;
  if (gateArr.length === 0) {
    gateText = outcome.isError
      ? _aiMsg("ai_gate_none", {}, "Chưa chạy vì lần gọi dừng giữa chừng.").title
      : "—";
  } else {
    gateText = gateArr
      .map((g) => {
        const resLbl =
          g && g.result === "passed"
            ? _aiMsg("ai_end_passed", {}, "Đạt").title
            : g && g.result === "retried"
            ? _aiMsg(Array.isArray(g.errors) && g.errors.length > 0 ? "ai_gate_retry" : "ai_end_retried").title
            : g && g.result === "fell_back"
            ? _aiMsg("ai_end_fell_back", {}, "Báo lùi").title
            : "—";
        const toLines = (list) => (Array.isArray(list) ? list : []).map((e) => `- ${String((e && e.message) || "")}`);
        const notes = toLines(g && g.warnings);
        return [resLbl, ...toLines(g && g.errors), ...(notes.length ? ["Nên xem:", ...notes] : [])].join("\n");
      })
      .join("\n\n");
  }
  foldsSec.appendChild(_makeCollapsibleRow("Cửa kiểm", "", makePreText(gateText)).row);
  bodyNode.appendChild(foldsSec);

  const footNote = document.createElement("p");
  footNote.className = "ai-note ai-mt-12";
  footNote.textContent = _aiMsg("ai_view_only", {}, "Trang này chỉ để xem.").title;
  bodyNode.appendChild(footNote);

  _uiOpenDrawer({
    subtitle,
    title: `Lần gọi #${detail.id}`,
    headerTag: hTag,
    bodyNode,
    trigger,
    hideFooter: true,
  });
}

function _buildAiCallsSkeleton() {
  const wrap = document.createElement("div");
  wrap.className = "ai-body pad";
  const row1 = document.createElement("div");
  row1.className = "skeleton sk-line ai-sk-38";
  const row2 = document.createElement("div");
  row2.className = "skeleton sk-line ai-sk-56";
  const row3 = document.createElement("div");
  row3.className = "skeleton sk-line ai-sk-180";
  wrap.appendChild(row1);
  wrap.appendChild(row2);
  wrap.appendChild(row3);
  return wrap;
}

function _pickAiNextState(overview, usage, lastErrorStep) {
  const chapters = overview && Array.isArray(overview.chapters) ? overview.chapters : [];
  const activeRuns = chapters
    .filter((c) => c && c.writing_run)
    .map((c) => ({ ch: c, run: c.writing_run }));

  const runningEntry = activeRuns.find(
    ({ run }) =>
      run.status === "outlining" ||
      run.status === "briefing" ||
      run.status === "drafting" ||
      run.status === "refining" ||
      run.status === "summarizing" ||
      run.status === "updating_state"
  );
  const errorEntry = activeRuns.find(
    ({ ch, run }) => run.status === "error" && !ch.middle_locked
  );

  if (errorEntry) {
    const errStep = lastErrorStep || null;
    const reasonText = errStep
      ? _getAiErrorMessageInfo(errStep.error_kind, errStep.error).title
      : "Chưa rõ nguyên nhân.";
    const stepLabel =
      typeof _uiStepLabelVi === "function"
        ? _uiStepLabelVi(errorEntry.run.failed_status || "outlining")
        : "Viết chương";
    const rule =
      typeof _uiSelectNext === "function"
        ? _uiSelectNext("ai", ["run_error"], {
            n: errorEntry.ch.number,
            step: stepLabel,
            reason: reasonText,
          })
        : null;
    return {
      rule,
      targetChapterId: errorEntry.ch.id,
      runningRun: null,
    };
  }

  if (runningEntry) {
    const stepLabel =
      typeof _uiStepLabelVi === "function"
        ? _uiStepLabelVi(runningEntry.run.status)
        : "Viết chương";
    let rule =
      typeof _uiSelectNext === "function"
        ? _uiSelectNext("ai", ["run_running"], {
            n: runningEntry.ch.number,
            step: stepLabel,
          })
        : null;
    if (rule && runningEntry.run.status !== "drafting") {
      rule = { ...rule, button: null };
    }
    return {
      rule,
      targetChapterId: runningEntry.ch.id,
      runningRun: runningEntry.run,
    };
  }

  const lastAt = usage && usage.last_call_at ? usage.last_call_at : null;
  const timeText = lastAt
    ? typeof formatTimeVi === "function"
      ? formatTimeVi(lastAt)
      : lastAt
    : _aiMsg("ai_token_unknown", {}, "chưa biết").title;
  const rule =
    typeof _uiSelectNext === "function"
      ? _uiSelectNext("ai", ["nothing"], { time: timeText })
      : null;
  return { rule, targetChapterId: null, runningRun: null };
}

/* ---------- gom lần gọi thành lượt ---------- */

const _AI_RUNS_STEP = 20;

function _hasAiCallError(step) {
  return Boolean(String(step.error || "").trim() || _getAiStepErrorKind(step));
}

/**
 * Gom các lần gọi (cũ trước, mới sau) thành lượt. Có mã lượt viết thì gom theo mã.
 * Không có mã: lần thử lại đi với lần trước nó, Cập nhật sổ đi với Biên niên liền trước cùng chương.
 */
function _groupAiCalls(steps) {
  const groups = new Map();
  const lastLoose = new Map();
  for (const step of steps) {
    let group;
    if (step.writing_run_id != null) {
      group = groups.get(`run-${step.writing_run_id}`);
    } else {
      const last = lastLoose.get(step.chapter_id ?? step.role);
      const before = last && last.steps.at(-1).role;
      const isRetry = Number(step.attempt_index || 1) > 1 && before === step.role;
      if (isRetry || (step.role === "update_state" && before === "summarize")) group = last;
    }
    if (!group) {
      group = {
        key: step.writing_run_id != null ? `run-${step.writing_run_id}` : `call-${step.id}`,
        runId: step.writing_run_id ?? null,
        chapterId: step.chapter_id ?? null,
        chapterNumber: step.chapter_number ?? null,
        steps: [],
        lastId: 0,
      };
      groups.set(group.key, group);
    }
    group.steps.push(step);
    group.lastId = step.id;
    if (group.runId === null) lastLoose.set(step.chapter_id ?? step.role, group);
  }
  return [...groups.values()].sort((a, b) => b.lastId - a.lastId);
}

function _nameAiRun(group) {
  const n = group.chapterNumber;
  const role = group.steps.length ? group.steps[0].role : "";
  if (n !== null) {
    if (group.runId !== null) return _aiMsg("ai_run_write", { n }).title;
    if (role === "refine") return _aiMsg("ai_run_refine", { n }).title;
    if (role === "summarize") return _aiMsg("ai_run_resave", { n }).title;
  }
  if (role === "consolidate") return _aiMsg("ai_run_consolidate").title;
  return n === null ? _aiCallRoleLabel(role) : `${_aiCallRoleLabel(role)} chương ${n}`;
}

/** Lượt mới nhất của chương thì máy chủ biết trạng thái; lượt cũ hơn chỉ đoán được từ các lần gọi của nó. */
function _getAiRunState(group, writingRun) {
  const last = group.steps.at(-1);
  let status = "";
  if (writingRun && writingRun.id === group.runId) status = writingRun.status;
  else if (last && _hasAiCallError(last)) status = "error";
  else if (group.runId === null || (last && last.role === "update_state")) status = "done";
  else return null;
  if (status === "error") return { cls: "is-warn", label: "Dừng vì lỗi" };
  if (status === "done") return { cls: "", label: "Đã xong" };
  if (status === "awaiting_outline_approval") return { cls: "is-warn", label: "Chờ bạn duyệt dàn ý" };
  return { cls: "", label: "Đang chạy" };
}

function _sumAiCalls(steps, field) {
  const known = steps.map((s) => s[field]).filter((v) => v !== null && v !== undefined);
  return known.length ? known.reduce((a, b) => a + Number(b), 0) : null;
}

function _formatAiDay(iso) {
  const day = formatDateVi(iso);
  const now = new Date();
  if (day === formatDateVi(now.toISOString())) return "Hôm nay";
  now.setDate(now.getDate() - 1);
  return day === formatDateVi(now.toISOString()) ? "Hôm qua" : day;
}

function _formatAiRunMeta(group) {
  const errors = group.steps.filter(_hasAiCallError).length;
  return _pdCreateEl(
    "small",
    "",
    `${_formatStepIntVi(group.steps.length)} lần gọi`,
    errors ? ", " : null,
    errors ? _pdCreateEl("em", "", `${_formatStepIntVi(errors)} lần lỗi`) : null,
    `, ${_formatDurationMsVi(_sumAiCalls(group.steps, "elapsed_ms"))}, gửi đi ` +
      `${_formatCompactTokenVi(_sumAiCalls(group.steps, "input_tokens"))}, nhận về ` +
      `${_formatCompactTokenVi(_sumAiCalls(group.steps, "output_tokens"))} token`
  );
}

function _buildAiTable(cls, heads, rows) {
  const headRow = _pdCreateEl("tr", "");
  for (const [label, cellCls, isHidden] of heads) {
    headRow.appendChild(_pdCreateEl("th", cellCls, isHidden ? _pdCreateEl("span", "sr", label) : label));
  }
  return _pdCreateEl(
    "div",
    "tbl-wrap",
    _pdCreateEl("table", `tbl ${cls}`, _pdCreateEl("thead", "", headRow), _pdCreateEl("tbody", "", ...rows))
  );
}

function _buildAiCallsTable(rows, siblings) {
  const lastDay = formatDateVi((siblings.at(-1) || rows.at(-1)).created_at);
  return _buildAiTable(
    "ai-calls",
    [
      ["Giờ", ""],
      ["Bước", ""],
      ["Kết thúc", ""],
      ["Thời gian", "r"],
      [_aiMsg("ai_col_sent").title, "r"],
      [_aiMsg("ai_col_received").title, "r"],
      ["Chi tiết", "r", true],
    ],
    rows.map((step) => {
      const day = formatDateVi(step.created_at);
      const isRunning = step._isRunningPlaceholder;
      const act = _pdCreateEl("td", "r");
      if (!isRunning) {
        const btn = _pdCreateEl("button", "link", "Chi tiết");
        btn.type = "button";
        btn.setAttribute("aria-label", `Chi tiết lần gọi ${step.id}, ${_aiCallRoleLabel(step.role)}`);
        btn.addEventListener("click", () => openAiCallDetailDrawer(step.id, btn, siblings));
        act.appendChild(btn);
      }
      return _pdCreateEl(
        "tr",
        "",
        // Lượt kéo qua nhiều ngày thì dòng của ngày khác ghi thêm ngày
        _pdCreateEl(
          "td",
          "mono-num",
          `${day && day !== lastDay ? `${day.slice(0, 5)} ` : ""}${_formatRowClockVi(step.created_at)}`
        ),
        _pdCreateEl("td", "", _aiCallRoleLabel(step.role)),
        _pdCreateEl("td", "", _buildAiEndSpan(_classifyAiCallOutcome(step, siblings))),
        _pdCreateEl(
          "td",
          "r",
          isRunning ? _uiFormatElapsedVi(step.started_at) || "—" : _formatDurationMsVi(step.elapsed_ms)
        ),
        _pdCreateEl("td", "r", _formatTokenCellText(step.input_tokens)),
        _pdCreateEl("td", "r", _formatTokenCellText(step.output_tokens)),
        act
      );
    })
  );
}

/** Phần của sách không thuộc chương nào: tổng cả sách trừ đi tổng các chương. */
function _getAiOutsideUsage(usage) {
  const chapters = usage.chapters || [];
  const rest = {};
  for (const field of ["call_count", "error_call_count", "input_tokens", "output_tokens", "elapsed_ms"]) {
    const total = usage.total ? usage.total[field] : null;
    rest[field] = total == null ? null : total - (_sumAiCalls(chapters, field) || 0);
  }
  return rest;
}

function _buildAiCostPanel(usage) {
  const buildTable = (firstHead, items, withReasoning) => {
    const most = Math.max(1, ...items.map(([, u]) => Number(u.input_tokens || 0)));
    return _buildAiTable(
      "ai-cost",
      [
        [firstHead, ""],
        ["Số lần gọi", "r"],
        [_aiMsg("ai_col_sent").title, "r"],
        [_aiMsg("ai_col_received").title, "r"],
        ...(withReasoning ? [["Suy nghĩ", "r"]] : []),
        ["Thời gian", "r"],
        ["So với dòng nhiều nhất", "ai-share", true],
      ],
      items.map(([label, u]) => {
        const bar = document.createElementNS(_UI_SVG_NS, "svg");
        const fill = document.createElementNS(_UI_SVG_NS, "rect");
        fill.setAttribute("width", `${Math.max(1, (Number(u.input_tokens || 0) / most) * 100).toFixed(1)}%`);
        fill.setAttribute("height", "100%");
        bar.setAttribute("aria-hidden", "true");
        bar.appendChild(fill);
        return _pdCreateEl(
          "tr",
          "",
          _pdCreateEl("td", "", label),
          _pdCreateEl("td", "r", _formatStepIntVi(u.call_count || 0)),
          _pdCreateEl("td", "r", _formatTokenCellText(u.input_tokens)),
          _pdCreateEl("td", "r", _formatTokenCellText(u.output_tokens)),
          withReasoning ? _pdCreateEl("td", "r", _formatTokenCellText(u.reasoning_tokens)) : null,
          _pdCreateEl("td", "r", _formatDurationMsVi(u.elapsed_ms, { longStyle: true })),
          _pdCreateEl("td", "ai-share", bar)
        );
      })
    );
  };
  const roles = (usage.roles || []).map((r) => [_aiCallRoleLabel(r.role), r]);
  const chapters = (usage.chapters || []).map((c) => [`${c.chapter_number} · ${c.chapter_title || ""}`, c]);
  const outside = _getAiOutsideUsage(usage);
  if (outside.call_count > 0) chapters.push([_aiMsg("ai_outside_chapter").title, outside]);
  const panel = _pdCreateEl(
    "div",
    "",
    _pdCreateEl("section", "ai-sec", _pdCreateEl("h2", "", "Theo bước"), buildTable("Bước", roles, true)),
    _pdCreateEl("section", "ai-sec", _pdCreateEl("h2", "", "Theo chương"), buildTable("Chương", chapters, false))
  );
  const k = Number((usage.total && usage.total.missing_token_calls) || 0);
  if (k > 0) {
    const missing = _aiMsg("ov_cost_missing", { k });
    panel.appendChild(_pdCreateEl("p", "ai-note ai-mt-12", `${missing.title} ${missing.body || ""}`.trim()));
  }
  return panel;
}

async function renderBookAiCallsScreen(container, bookId, initialChapterId = null) {
  const gen = ++_aiCallsRenderGen;
  const routeToken = typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;
  // Mọi màn dùng chung một khung, nên phải xét cả việc đã sang màn khác
  const isStale = () =>
    gen !== _aiCallsRenderGen ||
    !container.isConnected ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken);
  if (typeof stopWritingRunPolling === "function") {
    stopWritingRunPolling();
  }
  if (typeof _setWritingRunUpdateListener === "function") {
    _setWritingRunUpdateListener(null);
  }

  const livePlace = typeof _liveTakeReturn === "function" ? _liveTakeReturn(window.location.hash) : null;
  let activeTab = (livePlace ? livePlace.tab : _aiCallsNextTab) === "cost" ? "cost" : "runs";
  _aiCallsNextTab = null;
  if (typeof updateTopbar === "function") {
    updateTopbar({
      visible: true,
      title: "Lần gọi AI",
      backHash: `#/books/${bookId}`,
    });
  }
  let onlyErrors = livePlace ? livePlace.onlyErrors : false;
  // "" là mọi chương, "outside" là việc ngoài chương, còn lại là mã chương
  let selectedChapterId = livePlace ? livePlace.chapterId : initialChapterId != null ? String(initialChapterId) : "";
  let limit = (livePlace && livePlace.limit) || _AI_RUNS_STEP;
  const expanded = new Set(livePlace ? livePlace.expanded : []);
  // Lọc lỗi thì lượt nào cũng mở sẵn, nên nhớ riêng lượt đã gập
  const foldedErrors = new Set(livePlace ? livePlace.foldedErrors : []);

  const skScreen = _pdCreateEl("div", "screen", _buildAiCallsSkeleton());
  container.replaceChildren(skScreen);

  let overview = null;
  let usage = null;
  let groups = [];
  const stepById = new Map();
  let reachedEnd = false;
  let loading = false;
  let loadError = null;
  let isShowingOld = false;

  const fetchCalls = (beforeId = null) =>
    callApi(
      `/api/writing_steps?book_id=${encodeURIComponent(bookId)}${beforeId === null ? "" : `&before_id=${beforeId}`}`,
      { silentError: true }
    );
  const keepCalls = (page) => page.forEach((s) => stepById.set(s.id, s));

  /** Lần gọi mới nhất trước, rồi mới lấy số tổng: nhờ vậy số tổng không bao giờ thiếu lần gọi đã tải. */
  const loadNewest = async () => {
    const newestKnown = Math.max(0, ...stepById.keys());
    let page = await fetchCalls();
    const found = [...page];
    while (newestKnown && page.length && page.at(-1).id > newestKnown) {
      page = await fetchCalls(page.at(-1).id);
      found.push(...page);
    }
    const [ov, us] = await Promise.all([
      callApi(`/api/books/${encodeURIComponent(bookId)}/overview`, { silentError: true }),
      callApi(`/api/books/${encodeURIComponent(bookId)}/token_usage`, { silentError: true }),
    ]);
    if (isStale()) return;
    keepCalls(found);
    overview = ov;
    usage = us;
    regroup();
  };

  const loadOlder = async () => {
    const page = await fetchCalls(Math.min(...stepById.keys()));
    const known = stepById.size;
    keepCalls(page);
    if (stepById.size === known) reachedEnd = true;
    regroup();
  };

  const getChapters = () => overview.chapters || [];
  const getChapter = (cid) => getChapters().find((c) => Number(c.id) === Number(cid)) || null;
  const isStepRunning = (run) => Boolean(run) && !["done", "error", "awaiting_outline_approval"].includes(run.status);

  const regroup = () => {
    const steps = [...stepById.values()].sort((a, b) => a.id - b.id);
    groups = _groupAiCalls(steps);
    for (const ch of getChapters()) {
      const run = ch.writing_run;
      if (!isStepRunning(run)) continue;
      let group = groups.find((g) => g.runId === run.id);
      if (!group) {
        group = { key: `run-${run.id}`, runId: run.id, chapterId: ch.id, chapterNumber: ch.number, steps: [] };
        groups.push(group);
      }
      group.lastId = Infinity;
      group.startedAt = run.step_start_at || run.created_at;
      group.isDrafting = run.status === "drafting";
    }
    groups.sort((a, b) => (a.lastId === b.lastId ? 0 : b.lastId - a.lastId));
  };

  /* ---------- đã tải đủ chưa ---------- */

  const hasMore = () => !reachedEnd && stepById.size > 0 && stepById.size < Number(usage.total.call_count || 0);
  const getChapterUsage = (cid) => (usage.chapters || []).find((c) => Number(c.chapter_id) === Number(cid));
  const isChapterComplete = (cid) => {
    const known = [...stepById.values()].filter((s) => Number(s.chapter_id) === Number(cid)).length;
    const info = getChapterUsage(cid);
    return !hasMore() || known >= Number((info && info.call_count) || 0);
  };
  const isComplete = (group) =>
    !hasMore() ||
    (group.chapterId === null
      ? Number(group.steps[0].attempt_index || 1) <= 1
      : isChapterComplete(group.chapterId));

  const matchesChapter = (item) => {
    const cid = item.chapterId === undefined ? item.chapter_id : item.chapterId;
    if (selectedChapterId === "outside") return cid == null;
    return !selectedChapterId || String(cid) === selectedChapterId;
  };
  const getVisible = () =>
    groups.filter((g) => matchesChapter(g) && (!onlyErrors || g.steps.some(_hasAiCallError)));
  /** Mọi lần gọi hợp bộ lọc đã tải hết, nên khỏi tìm thêm ở phần cũ. */
  const isFilterComplete = () => {
    const source =
      selectedChapterId === "outside"
        ? _getAiOutsideUsage(usage)
        : selectedChapterId
        ? getChapterUsage(selectedChapterId) || {}
        : usage.total;
    const known = [...stepById.values()].filter((s) => matchesChapter(s) && (!onlyErrors || _hasAiCallError(s)));
    return !hasMore() || known.length >= Number(source[onlyErrors ? "error_call_count" : "call_count"] || 0);
  };

  /* ---------- lỗi chưa xử lý ---------- */

  const findLastError = (group) => (group ? group.steps.filter(_hasAiCallError).at(-1) || null : null);
  const getFailedChapters = () =>
    getChapters().filter((c) => c.writing_run && c.writing_run.status === "error" && !c.middle_locked);
  const isWaitingToConsolidate = () =>
    (overview.waiting_items || []).some((item) => item.kind === "act_consolidation_needed");
  const findConsolidateGroup = () => groups.find((g) => g.steps.length && g.steps[0].role === "consolidate");

  const getOpenErrors = () => {
    const list = getFailedChapters().map((ch) => {
      const step = findLastError(groups.find((g) => g.runId === ch.writing_run.id));
      return {
        chapterId: ch.id,
        step,
        name: _aiMsg("ai_run_write", { n: ch.number }).title,
        at: _uiStepLabelVi(ch.writing_run.failed_status || "outlining"),
        fix: step ? _getAiErrorMessageInfo(step.error_kind).body : "",
      };
    });
    const merge = isWaitingToConsolidate() ? findConsolidateGroup() : null;
    if (merge && _hasAiCallError(merge.steps.at(-1))) {
      list.push({
        chapterId: null,
        step: merge.steps.at(-1),
        name: _nameAiRun(merge),
        at: _aiCallRoleLabel("consolidate"),
        fix: _aiMsg("ai_background_fix").title,
      });
    }
    for (const item of list) {
      item.reason = item.step ? _getAiErrorMessageInfo(item.step.error_kind, item.step.error).title : "Chưa rõ nguyên nhân.";
      item.title = item.step
        ? _aiMsg("ai_error_at", { name: item.name, step: item.at, time: formatTimeVi(item.step.created_at) }).title
        : `${item.name} dừng ở bước ${item.at}`;
    }
    return list;
  };

  const needsMore = () => {
    if (!hasMore()) return false;
    const failed = getFailedChapters().some(
      (c) => !findLastError(groups.find((g) => g.runId === c.writing_run.id)) && !isChapterComplete(c.id)
    );
    const merges = (usage.roles || []).find((r) => r.role === "consolidate");
    if (failed || (merges && merges.error_call_count && isWaitingToConsolidate() && !findConsolidateGroup())) return true;
    if (activeTab === "cost") return false;
    const visible = getVisible().slice(0, limit);
    return (visible.length < limit && !isFilterComplete()) || visible.some((g) => !isComplete(g));
  };

  /** Vẽ ngay phần đã có, thiếu thì tải thêm rồi vẽ lại. Bộ lọc đổi giữa chừng thì vòng lặp tự theo. */
  const update = async () => {
    renderBody();
    if (loading || !needsMore()) return;
    loading = true;
    loadError = null;
    renderBody();
    try {
      while (!isStale() && needsMore()) await loadOlder();
    } catch (err) {
      loadError = err;
    }
    loading = false;
    renderBody();
  };

  /* ---------- vẽ ---------- */

  const createButton = (cls, label, onClick) => {
    const btn = _pdCreateEl("button", cls, label);
    btn.type = "button";
    btn.addEventListener("click", () => onClick(btn));
    return btn;
  };

  const buildNextBar = (openErrors) => {
    const nextInfo = _pickAiNextState(overview, usage, openErrors.length ? openErrors[0].step : null);
    let { rule } = nextInfo;
    if (rule && rule.id === "nothing" && openErrors.length) {
      rule = { id: "background_error", text: `${openErrors[0].title}. ${openErrors[0].reason}` };
    } else if (rule && rule.id === "run_error" && activeTab === "runs") {
      // Khung Lỗi chưa xử lý ngay dưới đã có nút này
      rule = { ...rule, button: null };
    }
    return _uiRenderNextBar({
      rule,
      onAction: (chosen) => {
        if (chosen.id === "run_error" && nextInfo.targetChapterId) {
          navigateTo(`#/chapters/${nextInfo.targetChapterId}/edit`);
        } else if (chosen.id === "run_running" && nextInfo.runningRun && nextInfo.runningRun.status === "drafting") {
          openWritingLive(nextInfo.runningRun.id, {
            kind: "ai_calls",
            tab: activeTab,
            onlyErrors,
            chapterId: selectedChapterId,
            limit,
            expanded: [...expanded],
            foldedErrors: [...foldedErrors],
          });
        }
      },
    });
  };

  const buildOpenErrors = (openErrors) =>
    _pdCreateEl(
      "section",
      "ai-sec",
      _pdCreateEl("h2", "", _aiMsg("ai_open_errors").title),
      ...openErrors.map((item, idx) => {
        const cls = idx === 0 ? "btn btn-primary" : "btn";
        const step = item.step;
        const group = step && groups.find((g) => g.steps.includes(step));
        return _pdCreateEl(
          "div",
          "kt-fail",
          _pdCreateEl("h3", "", item.title),
          _pdCreateEl("p", "", _pdCreateEl("b", "", item.reason), ` ${item.fix}`),
          _pdCreateEl(
            "div",
            "row-act",
            item.chapterId === null
              ? createButton(cls, "Mở Tổng quan", () => navigateTo(`#/books/${bookId}`))
              : createButton(cls, "Về trang viết", () => navigateTo(`#/chapters/${item.chapterId}/edit`)),
            step
              ? createButton("btn", _aiMsg("ai_call_detail").title, (btn) =>
                  openAiCallDetailDrawer(step.id, btn, group.steps)
                )
              : null
          )
        );
      })
    );

  const buildRunTable = (group) => {
    let rows = group.steps.slice().sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at) || a.id - b.id);
    if (onlyErrors) rows = rows.filter(_hasAiCallError);
    else if (group.isDrafting) {
      rows.push({
        _isRunningPlaceholder: true,
        role: "draft",
        created_at: group.startedAt,
        started_at: group.startedAt,
        input_tokens: null,
        output_tokens: null,
      });
    }
    return rows.length
      ? _buildAiCallsTable(rows, group.steps)
      : _pdCreateEl("p", "muted", _aiMsg("ai_reason_running").title);
  };

  const buildRun = (group) => {
    const chapter = group.chapterId === null ? null : getChapter(group.chapterId);
    const state = _getAiRunState(group, chapter && chapter.writing_run);
    const isOpen = () => (onlyErrors ? !foldedErrors.has(group.key) : expanded.has(group.key));
    const row = _pdCreateEl("li", "ai-run");
    const head = createButton("ai-run-h", "", () => {
      const set = onlyErrors ? foldedErrors : expanded;
      if (set.has(group.key)) set.delete(group.key);
      else set.add(group.key);
      sync();
    });
    head.id = `ai-${group.key}`;
    const title = _pdCreateEl("b", "", _nameAiRun(group));
    if (chapter && chapter.title) title.title = chapter.title;
    const at = group.steps.length ? group.steps.at(-1).created_at : group.startedAt;
    for (const cell of [
      _pdCreateEl("span", "mono-num ai-run-time", _formatRowClockVi(at)),
      // Chưa tải đủ lượt này thì chưa nói số
      _pdCreateEl("span", "ai-run-t", title, isComplete(group) && group.steps.length ? _formatAiRunMeta(group) : null),
      _pdCreateEl("span", `ai-run-state ${state ? state.cls : ""}`.trim(), state ? state.label : ""),
      _uiCreateIcon("i-down", "ic ic-sm"),
    ]) {
      head.appendChild(cell);
    }
    const sync = () => {
      row.classList.toggle("is-open", isOpen());
      head.setAttribute("aria-expanded", isOpen() ? "true" : "false");
      row.replaceChildren(head, ...(isOpen() ? [buildRunTable(group)] : []));
    };
    sync();
    return row;
  };

  const buildRuns = () => {
    const box = _pdCreateEl("div", "");
    const all = getVisible();
    const visible = all.slice(0, limit);
    let day = null;
    let list = null;
    for (const group of visible) {
      const label = _formatAiDay(group.steps.length ? group.steps.at(-1).created_at : group.startedAt);
      if (label !== day) {
        day = label;
        list = _pdCreateEl("ol", "ai-runs");
        box.appendChild(_pdCreateEl("section", "ai-sec", _pdCreateEl("h2", "", label), list));
      }
      list.appendChild(buildRun(group));
    }
    if (loading) {
      box.appendChild(_pdCreateEl("div", "skeleton sk-line ai-sk-56 ai-mt-12"));
    } else if (!visible.length && !loadError) {
      box.appendChild(
        _uiRenderEmpty({ picture: "stork0", title: _aiMsg(onlyErrors ? "ai_only_errors_empty" : "ai_empty").title })
      );
    }
    if (loadError) {
      const errBox = _pdCreateEl("div", "msg err ai-mt-12");
      _uiShowInlineError(errBox, loadError, "er_unknown");
      box.appendChild(errBox);
    }
    if (!loading && (all.length > limit || loadError || !isFilterComplete())) {
      const more = createButton("btn ai-mt-12", _aiMsg("clamp_more").title, () => {
        if (!loadError) limit += _AI_RUNS_STEP;
        update();
      });
      more.id = "ai-more";
      box.appendChild(more);
    }
    return box;
  };

  const buildFilters = () => {
    const check = _pdCreateEl("input", "");
    check.type = "checkbox";
    check.id = "ai-only-errors";
    check.checked = onlyErrors;
    check.addEventListener("change", () => {
      onlyErrors = check.checked;
      limit = _AI_RUNS_STEP;
      update();
    });
    const select = _pdCreateEl("select", "input select");
    select.id = "ai-chapter";
    select.setAttribute("aria-label", "Chọn chương");
    const addOption = (value, label) => {
      const option = _pdCreateEl("option", "", label);
      option.value = value;
      select.appendChild(option);
    };
    addOption("", "Mọi chương");
    const chapters = (usage.chapters || []).slice().sort((a, b) => b.chapter_number - a.chapter_number);
    const opened = selectedChapterId && getChapter(selectedChapterId);
    if (opened && !getChapterUsage(selectedChapterId)) addOption(selectedChapterId, `Chương ${opened.number}`);
    for (const c of chapters) addOption(String(c.chapter_id), `Chương ${c.chapter_number}`);
    if (_getAiOutsideUsage(usage).call_count > 0) addOption("outside", _aiMsg("ai_outside_chapter").title);
    select.value = selectedChapterId;
    select.addEventListener("change", () => {
      selectedChapterId = select.value;
      limit = _AI_RUNS_STEP;
      update();
    });
    return [_pdCreateEl("label", "ai-filter", check, " Chỉ lần có lỗi"), select];
  };

  const buildTotal = () => {
    const total = usage.total;
    const msg = _aiMsg("ai_total", {
      k: _formatStepIntVi(total.call_count || 0),
      a: _formatCompactTokenVi(total.input_tokens),
      b: _formatCompactTokenVi(total.output_tokens),
      c: _formatCompactTokenVi(total.reasoning_tokens),
      d: _formatCompactTokenVi(total.cached_input_tokens),
      time: _formatDurationMsVi(total.elapsed_ms, { longStyle: true }),
    });
    return _pdCreateEl(
      "p",
      "ai-total",
      _pdCreateEl("b", "", msg.title),
      ` ${msg.body} `,
      _uiCreateInfoButton("ai_tokens", "Token")
    );
  };

  const buildTabs = () => {
    const tabs = _pdCreateEl("div", "tabs");
    tabs.setAttribute("role", "tablist");
    tabs.setAttribute("aria-label", "Cách xem");
    for (const [key, label] of [["runs", "Theo lượt viết"], ["cost", "Chi phí cả sách"]]) {
      const tab = createButton("tab", label, () => {
        activeTab = key;
        update();
      });
      tab.id = `ai-tab-${key}`;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-selected", activeTab === key ? "true" : "false");
      tabs.appendChild(tab);
    }
    return tabs;
  };

  const renderBody = () => {
    if (isStale()) return;
    const focused = document.activeElement && container.contains(document.activeElement) ? document.activeElement.id : "";
    const openErrors = getOpenErrors();
    const body = _pdCreateEl("div", "ai-screen");
    if (isShowingOld) {
      body.appendChild(
        _pdCreateEl("div", "msg ai-mb-12", "Đang hiện bản trước vì chưa tải lại được dữ liệu mới.")
      );
    }
    if (Number(usage.total.call_count || 0) === 0 && groups.length === 0 && openErrors.length === 0) {
      const empty = _aiMsg("ai_empty");
      body.appendChild(_uiRenderEmpty({ picture: "stork0", title: empty.title, body: empty.body }));
    } else {
      body.appendChild(buildTotal());
      body.appendChild(
        _pdCreateEl("div", "ai-bar", buildTabs(), ...(activeTab === "runs" ? buildFilters() : []))
      );
      if (activeTab === "cost") {
        body.appendChild(_buildAiCostPanel(usage));
      } else {
        if (openErrors.length) body.appendChild(buildOpenErrors(openErrors));
        body.appendChild(buildRuns());
      }
    }
    body.appendChild(_pdCreateEl("p", "ai-note ai-foot", _aiMsg("ai_view_only").title));
    container.replaceChildren(
      _pdCreateEl(
        "div",
        "screen",
        _uiRenderPageHead({
          crumbs: [
            { label: (overview.book && overview.book.title) || "Sách", href: `#/books/${bookId}` },
            { label: "Lần gọi AI" },
          ],
          title: "Lần gọi AI",
          infoKey: "ai_page",
          stageTag: "Chỉ để xem",
        }),
        buildNextBar(openErrors),
        body
      )
    );
    const again = focused && document.getElementById(focused);
    if (again) again.focus({ preventScroll: true });
  };

  try {
    await loadNewest();
  } catch (err) {
    if (isStale()) return;
    const errBox = _pdCreateEl("div", "msg err");
    _uiShowInlineError(errBox, err, "er_unknown");
    container.replaceChildren(_pdCreateEl("div", "screen", errBox));
    return;
  }
  if (isStale()) return;
  if (typeof _updateRailBadgesFromOverview === "function") _updateRailBadgesFromOverview(overview);

  if (!livePlace) {
    // Mở sẵn lượt đang chạy, lượt vừa lỗi, và lượt mới nhất của chương được chỉ tới
    for (const ch of getChapters()) {
      const run = ch.writing_run;
      if (isStepRunning(run) || (run && run.status === "error" && !ch.middle_locked)) expanded.add(`run-${run.id}`);
    }
  }
  let placedY = 0;
  const returnToPlace = () => {
    window.LandscapeStrip?.sync();
    window.scrollTo({ top: livePlace.y, behavior: "instant" });
    placedY = window.scrollY;
  };

  const finish = async () => {
    const firstChapterId = selectedChapterId;
    const updating = update();
    if (livePlace) returnToPlace();
    watchRuns();
    await updating;
    if (isStale()) return;
    // Tác giả đã đổi bộ lọc hay tự cuộn trong lúc chờ thì để yên
    if (!livePlace && selectedChapterId && selectedChapterId === firstChapterId && getVisible().length) {
      expanded.add(getVisible()[0].key);
      renderBody();
    }
    if (livePlace && window.scrollY === placedY) returnToPlace();
  };

  // Tự làm mới khi lượt đang chạy
  const watchRuns = () => {
    if (typeof _watchWritingRuns === "function" && _hasActiveRunningInOverview(overview)) {
      _watchWritingRuns(isStale, async () => {
        try {
          await loadNewest();
          if (isStale()) return;
          if (typeof _refreshBookRailOverview === "function") _refreshBookRailOverview(bookId, overview);
          isShowingOld = false;
        } catch (_err) {
          isShowingOld = true;
        }
        await update();
      });
    }
  };
  // Đang tải thêm phần cũ thì không giữ chân việc đổi màn: bấm sang màn khác phải đi được ngay
  const finishing = finish();
  if (!loading) await finishing;
}
