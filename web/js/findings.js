/* ==========================================================================
   findings.js — Trang Kiểm tra chương (#/chapters/{chapter_id}/findings/{tab})
   ========================================================================== */

const _FINDINGS_TABS = [
  { key: "findings", label: "Phát hiện" },
  { key: "pending", label: "Chờ duyệt" },
  { key: "ledger_changes", label: "Sổ đã đổi" },
  { key: "compare", label: "So hai bản" },
];

function _reportFindingsError(err) {
  if (
    typeof _uiShowApiErrorBanner === "function" &&
    typeof _uiResolveErrorForCaller === "function"
  ) {
    _uiShowApiErrorBanner(_uiResolveErrorForCaller(err, "er_unknown"));
    return;
  }
  const detail =
    typeof _uiGetUserErrorText === "function"
      ? _uiGetUserErrorText(err, "er_unknown")
      : (err && (err.detail || err.message)) ||
        "Việc vừa rồi chưa xong vì một lỗi app không lường trước.";
  showToast(detail, true);
}

const _LEDGER_TABLE_LABELS = {
  state_row: "Tình trạng",
  relation: "Quan hệ",
  character_goal: "Mục tiêu",
  address_term: "Xưng hô",
  lore_entry: "Địa điểm",
  plot_unit: "Hồi",
};

const _PROPOSAL_KIND_LABELS = {
  core_change: "Sửa hồ sơ",
  address_change: "Đổi xưng hô",
  address_new: "Xưng hô cặp mới",
  character_new: "Người mới",
  debt_drop: "Bỏ chi tiết cần nhớ",
  thread_close: "Đóng tuyến chính",
  bond_new: "Thẻ đôi mới",
  core_draft: "Hồ sơ soạn sẵn",
  update_state_bundle: "Gói cập nhật sổ",
};

function _getProposalKindLabel(kind, cardSchema) {
  const proposalsCfg = (cardSchema && cardSchema.proposals) || {};
  if (kind === "bond_new") return proposalsCfg.bond_new_label || _PROPOSAL_KIND_LABELS.bond_new;
  if (kind === "core_draft") return proposalsCfg.core_draft_label || _PROPOSAL_KIND_LABELS.core_draft;
  return _PROPOSAL_KIND_LABELS[kind] || kind || "";
}

function _getLedgerTableLabel(targetTable, cardSchema) {
  const proposalsCfg = (cardSchema && cardSchema.proposals) || {};
  if (targetTable === "character_pair") {
    return proposalsCfg.ledger_character_pair_label || "Thẻ đôi";
  }
  return _LEDGER_TABLE_LABELS[targetTable] || targetTable || "";
}

let _cachedFindingsCardSchema = null;

async function _loadFindingsCardSchema() {
  if (_cachedFindingsCardSchema) {
    return _cachedFindingsCardSchema;
  }
  const schema = await callApi("/api/character_card_schema", {
    silentError: true,
  });
  _cachedFindingsCardSchema = schema || {};
  return _cachedFindingsCardSchema;
}

function _parseLedgerJson(raw) {
  if (!raw) return null;
  if (typeof raw === "object") return raw;
  if (typeof raw !== "string") return null;
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch (_err) {
    return null;
  }
}

function _getLedgerPairKey(row) {
  const obj = _parseLedgerJson(row.after_json) || _parseLedgerJson(row.before_json);
  if (!obj) return null;
  if (row.target_table === "state_row") {
    return `${obj.subject_character_id}:${obj.attr_key}`;
  }
  if (row.target_table === "relation") {
    return `${obj.from_character_id}:${obj.to_character_id}`;
  }
  return null;
}

function _formatUpdateStateTime(isoStr) {
  if (!isoStr) return "";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return String(isoStr);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  const mo = String(d.getMonth() + 1).padStart(2, "0");
  return `${hh}:${mm} ${dd}/${mo}`;
}

function _formatClockHM(dateObj) {
  const d = dateObj || new Date();
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

const _FINDING_SEVERITY_MAP = {
  block: { label: "Ưu tiên sửa", rank: 0 },
  observe: { label: "Nên xem", rank: 1 },
  suggest: { label: "Gợi ý", rank: 2 },
};

const _FINDING_ERROR_CODE_GROUPS = {
  "SAO-001": { key: "SAO-001", label: "Từ ưa dùng lặp nhiều" },
  "SAO-002": { key: "SAO-002", label: "Tả mắt, ánh nhìn theo khuôn" },
  "SAO-003": { key: "SAO-003", label: "Tả giọng nói quá nhiều" },
  "SAO-004": { key: "SAO-004", label: "Tả ngoại hình theo khuôn" },
  "SAO-005": { key: "SAO-005", label: "Tả im lặng, không gian theo khuôn" },
  "SAO-007": { key: "SAO-007", label: "Ví von đã mòn" },
  "CAM-001": { key: "CAM-001", label: "Cảm xúc tả vòng" },
  "CAM-002": { key: "CAM-002", label: "Cử chỉ theo khuôn" },
  "CAM-003": { key: "CAM-003", label: "Phản ứng cơ thể cường điệu" },
  "CAM-005": { key: "CAM-005", label: "Lặp cử chỉ" },
  "NHIN-DAU": { key: "NHIN-DAU", label: "Quá nhiều cái liếc, ngẩng, quay, gật" },
  "DUOI-CAU": { key: "DUOI-CAU", label: "Đuôi câu tả tay, mắt, giọng" },
  "NHIP-DUNG": { key: "NHIP-DUNG", label: "Nhân vật dừng lại một chút quá nhiều lần" },
  "MUI": { key: "MUI", label: "Tả mùi quá nhiều lần" },
  "LM-003": { key: "LM-003", label: "Đồ vật nào cũng được chỉ rõ nằm ở đâu" },
  "KHUON-001": { key: "KHUON-001", label: 'Khuôn "không phải… mà là…"' },
  "KHUON-003": { key: "KHUON-003", label: "Tự hỏi tự đáp" },
  "KHUON-006": { key: "KHUON-006", label: "Cuối chương tổng kết hoặc hẹn trước" },
  "NHIP-005": { key: "NHIP-005", label: "Gọi đủ tên một món đồ nhiều lần" },
  "NHIP-007": { key: "NHIP-007", label: "Câu quá dài" },
  "NHIP-009": { key: "NHIP-009", label: "Từ nối kiểu văn nghị luận" },
  "THOAI-002": { key: "THOAI-002", label: "Người kể giảng lại lời vừa nói" },
  "THOAI-003": { key: "THOAI-003", label: "Nhiều lượt thoại quá dài" },
  "NGKE-005": { key: "NGKE-005", label: "Người kể nhắc tới chính câu chuyện" },
  "NGKE-008": { key: "NGKE-008", label: "Cái dừng đo bằng giây" },
  "DICH-001": { key: "DICH-001", label: 'Bị động "được… bởi"' },
  "DICH-002": { key: "DICH-002", label: 'Chữ "một cách"' },
  "DICH-003": { key: "DICH-003", label: 'Chữ "sự", "việc" dày' },
  "DICH-006": { key: "DICH-006", label: 'Khuôn "đối với… mà nói"' },
  "CONV-001": { key: "CONV", label: "Lối viết convert" },
  "CONV-002": { key: "CONV", label: "Lối viết convert" },
  "CONV-003": { key: "CONV", label: "Lối viết convert" },
  "CONV-003B": { key: "CONV", label: "Lối viết convert" },
  "CONV-004": { key: "CONV", label: "Lối viết convert" },
  "BOI-001": { key: "BOI", label: "Từ không hợp bối cảnh truyện" },
  "BOI-002": { key: "BOI", label: "Từ không hợp bối cảnh truyện" },
  "BOI-003": { key: "BOI", label: "Từ không hợp bối cảnh truyện" },
  "BOI-004": { key: "BOI", label: "Từ không hợp bối cảnh truyện" },
  "BOI-005": { key: "BOI", label: "Từ không hợp bối cảnh truyện" },
  "BS-03": { key: "BS-03", label: "Hình ảnh so sánh lặp qua nhiều chương" },
  "BS-04": { key: "BS-04", label: 'Chữ "tột cùng", "vô bờ"' },
  "BS-05": { key: "BS-05", label: 'Chữ "khô khốc"' },
  "BS-12": { key: "BS-12", label: '"Hít một hơi thật sâu"' },
  "BS-13": { key: "BS-13", label: "Mở chương bằng mốc giờ" },
  "DAU-003": { key: "DAU-003", label: "Gạch ngang chen giữa câu" },
  "DAU-004": { key: "DAU-004", label: 'Dấu câu viết lặp "!!", "??"' },
  "DAU-006": { key: "DAU-006", label: "Tiếng động viết theo âm đọc" },
  "RG-01": { key: "RG-01", label: 'Chữ "nói cách khác"' },
  "RG-03": { key: "RG-03", label: 'Ký ức "ùa về"' },
  "RG-04": { key: "RG-04", label: 'Chữ như "khẽ" lặp nhiều lần' },
  "RG-06": { key: "RG-06", label: 'Chữ "bất giác"' },
  "RG-07": { key: "RG-07", label: "Chú tiếng nước ngoài trong ngoặc đơn" },
  "RG-08": { key: "RG-08", label: "Cặp đối lập quen" },
  "RG-08B": { key: "RG-08B", label: 'Đuôi câu "đến lạ", "hơn bao giờ hết"' },
  "TINH-TU-KEO": { key: "TINH-TU-KEO", label: "Tính từ bị kéo tới mức gắt nhất" },
  "VE-KHOE-MUC": { key: "VE-KHOE-MUC", label: 'Vế "đến mức…" thêm vào cho câu nặng hơn' },
  "CHU-HAN": { key: "CHU-HAN", label: 'Chữ "hẳn" quá dày' },
  "CHU-CHIEC": { key: "CHU-CHIEC", label: 'Chữ "chiếc" quá dày' },
  "CHU-QUEN-TAY": { key: "CHU-QUEN-TAY", label: "Mấy chữ AI hay dùng" },
  "HONG-001": { key: "HONG-001", label: "AI tự nhận là trợ lý" },
  "HONG-002": { key: "HONG-002", label: "Chữ giữ chỗ chưa viết xong" },
  "HONG-003": { key: "HONG-003", label: "Lọt ký hiệu kỹ thuật vào truyện" },
  "HONG-004": { key: "HONG-004", label: "Lặp nguyên một đoạn dài" },
  "HONG-005": { key: "HONG-005", label: "Chương dừng giữa câu" },
  "HONG-006": { key: "HONG-006", label: "Chương ngắn bất thường" },
};

const _REFINE_GATE_CODE_MESSAGES = {
  RF1: "Độ dài hoặc số đoạn của bản sửa lệch quá ngưỡng cho phép",
  RF2: "Bản sửa làm mất tên riêng, con số hoặc tự thêm tên nhân vật lạ",
  RF3: "Bản sửa làm lệch số lời thoại hoặc vỡ dấu ngoặc, ngắt cảnh",
  RF4: "Bản sửa làm tăng số lỗi văn phong so với bản nháp",
  RF5: "Trần token đầu ra của model sửa văn thấp hơn mức khuyến nghị",
  RF6: "Bản vá làm phát sinh lỗi ưu tiên sửa mới mà bản nháp không có",
  RF_TRUNCATED: "Bản sửa bị cắt giữa chừng do chạm trần token đầu ra",
  json: "AI trả về dữ liệu vá không đúng định dạng",
  truncated: "Bản vá bị cắt giữa chừng do chạm trần token đầu ra",
};

const _PATCH_REJECT_CODE_LABELS = {
  RP1: "không tìm thấy đúng đoạn chữ gốc",
  RP2: "đoạn chữ cần thay xuất hiện nhiều hơn một lần trong đoạn",
  RP3: "chồng lên chỗ của một miếng vá đứng trước",
  RP4: "chữ thay vào giống hệt chữ gốc",
  RP5: "số thứ tự đoạn không có trong chương",
  RP6: "chỉ chạm dòng máy đánh dấu để nhắc tác giả",
  RP7: "chữ thay vào chứa dòng trống làm tách đoạn",
};

function _humanizeRefineReasonText(rawText, lastRefine) {
  let text = String(rawText || "").trim();
  if (!text && lastRefine && Array.isArray(lastRefine.errors) && lastRefine.errors.length > 0) {
    text = lastRefine.errors
      .map((err) => {
        if (err && typeof err === "object") {
          return _REFINE_GATE_CODE_MESSAGES[err.code] || err.message || "";
        }
        return String(err || "");
      })
      .filter(Boolean)
      .join("; ");
  }
  if (!text) return "";
  text = text.replace(/\bRF_TRUNCATED\b/g, _REFINE_GATE_CODE_MESSAGES.RF_TRUNCATED);
  text = text.replace(/\bRF([1-6])\b/g, (full, num) => _REFINE_GATE_CODE_MESSAGES[`RF${num}`] || full);
  text = text.replace(/\bRP([1-7])\b/g, (full, num) => _PATCH_REJECT_CODE_LABELS[`RP${num}`] || full);
  text = text.replace(/\*\*\*/g, "").replace(/\b[Cc]ảnh\s+\d+\b/g, "đoạn chữ");
  return text.trim();
}

function _formatPatchSummaryLine(lastRefine) {
  if (!lastRefine || lastRefine.refine_unit !== "patch") {
    return "";
  }
  const applied = lastRefine.patches_applied;
  if (typeof applied !== "number") {
    return "";
  }
  const rejected = Array.isArray(lastRefine.patches_rejected) ? lastRefine.patches_rejected : [];
  if (rejected.length === 0) {
    if (applied === 0) {
      return "Vá từng chỗ: không có miếng vá nào cần áp, giữ nguyên bản nháp.";
    }
    return `Vá từng chỗ: đã áp ${applied} miếng vá, không có miếng nào bị bỏ.`;
  }
  const countsByCode = new Map();
  for (const item of rejected) {
    const code = item && item.code ? String(item.code) : "";
    if (!code) continue;
    countsByCode.set(code, (countsByCode.get(code) || 0) + 1);
  }
  const parts = [];
  for (const [code, cnt] of countsByCode.entries()) {
    const label = _PATCH_REJECT_CODE_LABELS[code] || "không hợp lệ";
    parts.push(`${cnt} miếng ${label}`);
  }
  const detailText = parts.length > 0 ? ` (${parts.join("; ")})` : "";
  return `Vá từng chỗ: đã áp ${applied} miếng vá; bỏ ${rejected.length} miếng${detailText}.`;
}

function _stripRefineNotePrefix(rawAdvice) {
  const text = String(rawAdvice || "").trim();
  if (!text) return "";
  const stripped = text
    .replace(/^\[(?:đã sửa\s*-\s*(?:vụn|lớn)|chưa sửa)\]\s*(?:[:\-–—]\s*)?/i, "")
    .trim();
  return stripped || text;
}

const _REFINE_NOTE_GROUPS = {
  REFINE_NOTE_UNFIXED: {
    key: "REFINE_NOTE_UNFIXED",
    label: "Lỗi logic chưa sửa, cần tác giả xem",
  },
  REFINE_NOTE_MAJOR: {
    key: "REFINE_NOTE_MAJOR",
    label: "Lỗi logic lớn đã sửa",
  },
  REFINE_NOTE_MINOR: {
    key: "REFINE_NOTE_MINOR",
    label: "Lỗi logic nhỏ đã sửa",
  },
  REFINE_NOTE_OTHER: {
    key: "REFINE_NOTE_OTHER",
    label: "Ghi chú khác của bước sửa văn",
  },
};

const _ADDRESS_FINDING_GROUP = { key: "ADDRESS", label: "Xưng hô lệch bảng xưng hô" };
const _SOUND_EFFECT_FINDING_GROUP = { key: "V0_SOUND_EFFECT_REPEAT", label: "Tiếng động lặp lại" };
const _OTHER_STYLE_FINDING_GROUP = { key: "OTHER", label: "Lỗi văn khác" };

/**
 * Hộp hỏi trước khi AI sửa văn cả chương, dùng chung cho trang Kiểm tra và trang viết.
 * Trang viết còn chữ chưa lưu thì truyền hasUnsavedText và saveText: lưu xong mới gọi onConfirm, lưu hỏng thì hộp ở lại.
 */
function _openRefineConfirmDialog({
  chapterNumber,
  isManual,
  onConfirm,
  trigger = null,
  hasUnsavedText = () => false,
  saveText = null,
}) {
  const body = document.createElement("div");
  body.className = "dlg-stack";
  const addLine = (parts, className = "") => {
    const p = document.createElement("p");
    p.className = className;
    p.textContent = parts.filter(Boolean).join(" ");
    body.appendChild(p);
    return p;
  };
  const intro = _uiGetMessage("kt_refine_body", { n: chapterNumber });
  addLine([intro.title, intro.body]);
  const saveFirst = _uiGetMessage("sf_save_first");
  const saveFailed = _uiGetMessage("sf_save_failed");
  const isUnsaved = hasUnsavedText();
  if (isUnsaved) addLine([saveFirst.title, saveFirst.body]);
  if (isManual || isUnsaved) {
    addLine(
      [
        _uiGetMessage("sf_overwrite_manual", { what: `chương ${chapterNumber}` }).title,
        _uiGetMessage("sf_copy_first").title,
      ],
      "msg warn"
    );
  }
  const errorLine = addLine([], "f-error");
  errorLine.setAttribute("role", "alert");

  _uiOpenDialog({
    title: _uiGetMessage("kt_refine_title", { n: chapterNumber }).title,
    infoKey: "kt_refine",
    bodyNode: body,
    trigger,
    actions: [
      { label: "Thôi", onClick: () => _uiCloseDialog(true, true) },
      {
        label: isUnsaved ? saveFirst.button : _uiGetMessage("kt_refine_button").title,
        primary: true,
        autofocus: true,
        onClick: async (btn) => {
          if (hasUnsavedText()) {
            btn.disabled = true;
            btn.textContent = "Đang lưu…";
            errorLine.textContent = "";
            const ok = await saveText();
            // Đóng hộp trong lúc đang lưu nghĩa là thôi không sửa văn nữa
            if (!btn.isConnected) return;
            if (!ok) {
              btn.disabled = false;
              btn.textContent = saveFailed.button;
              errorLine.textContent = `${saveFailed.title} ${saveFailed.body}`;
              btn.focus();
              return;
            }
          }
          _uiCloseDialog(false, false);
          onConfirm();
        },
      },
    ],
  });
}

function _isRefineUnresolvedFinding(item) {
  return Boolean(item && item.source === "refine" && item.rule_id === "REFINE_UNRESOLVED");
}

function _isAutoFixedNoteFinding(item) {
  return Boolean(
    item && (item.rule_id === "REFINE_NOTE_MINOR" || item.rule_id === "REFINE_NOTE_MAJOR")
  );
}

function _resolveFindingGroup(item) {
  if (!item) return _OTHER_STYLE_FINDING_GROUP;
  if (item.source === "address") return _ADDRESS_FINDING_GROUP;
  if (item.source === "refine") {
    if (item.rule_id === "REFINE_UNRESOLVED") {
      return { key: "REFINE_UNRESOLVED", label: "Sửa văn chưa đạt" };
    }
    return _REFINE_NOTE_GROUPS[item.rule_id] || _REFINE_NOTE_GROUPS.REFINE_NOTE_OTHER;
  }
  const errCode = item.error_code ? String(item.error_code).trim() : "";
  if (errCode === "V0") {
    if (item.rule_id === "SOUND_EFFECT_REPEAT") {
      return _SOUND_EFFECT_FINDING_GROUP;
    }
    return _OTHER_STYLE_FINDING_GROUP;
  }
  if (errCode && _FINDING_ERROR_CODE_GROUPS[errCode]) {
    return _FINDING_ERROR_CODE_GROUPS[errCode];
  }
  if (item.rule_id === "SOUND_EFFECT_REPEAT" || item.rule_id === "V0_SOUND_EFFECT_REPEAT") {
    return _SOUND_EFFECT_FINDING_GROUP;
  }
  return _OTHER_STYLE_FINDING_GROUP;
}

function _formatRateNumber(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "0";
  }
  return Number(value).toFixed(1).replace(/\.0$/, "").replace(".", ",");
}

function _ktParagraphNumberForFinding(finding, paragraphs) {
  if (!finding || !Array.isArray(paragraphs) || paragraphs.length === 0) return null;
  const start =
    finding.utf16_start != null
      ? Number(finding.utf16_start)
      : finding.start_offset != null
        ? Number(finding.start_offset)
        : null;
  if (start === null || Number.isNaN(start)) return null;
  for (let i = 0; i < paragraphs.length; i += 1) {
    const p = paragraphs[i];
    if (start >= Number(p.utf16_start) && start <= Number(p.utf16_end)) {
      return i + 1;
    }
  }
  return null;
}

function _ktSortFindings(list) {
  return [...list].sort((a, b) => {
    const ra = (_FINDING_SEVERITY_MAP[a.severity] || { rank: 9 }).rank;
    const rb = (_FINDING_SEVERITY_MAP[b.severity] || { rank: 9 }).rank;
    if (ra !== rb) return ra - rb;
    const sa = a.utf16_start != null ? Number(a.utf16_start) : a.start_offset != null ? Number(a.start_offset) : 1e9;
    const sb = b.utf16_start != null ? Number(b.utf16_start) : b.start_offset != null ? Number(b.start_offset) : 1e9;
    if (sa !== sb) return sa - sb;
    return Number(a.id) - Number(b.id);
  });
}

function _ktCleanAdviceText(finding) {
  const raw = finding && finding.source === "refine"
    ? _stripRefineNotePrefix(finding.advice)
    : String((finding && finding.advice) || "");
  return raw.replace(/\bC-(\d+)\b/g, "nhân vật");
}

/** Cụm chữ máy đánh dấu, cắt từ chữ chương; phát hiện không có vị trí thì rỗng. */
function _ktMatchedText(finding, content) {
  const start = finding && finding.utf16_start;
  const end = finding && finding.utf16_end;
  if (!content || !Number.isInteger(start) || !Number.isInteger(end)) return "";
  return content.slice(start, end).trim();
}

/** Mỗi lần lặp của một cụm từ là một phát hiện riêng; gộp lại để mỗi cụm chỉ hiện một dòng. */
function _ktGroupRepeats(findings, content) {
  const groups = [];
  const byPhrase = new Map();
  for (const f of findings) {
    const phrase = f.rule_id === "NHIP_005_NGRAM" ? _ktMatchedText(f, content) : "";
    const key = phrase.toLowerCase();
    if (phrase && byPhrase.has(key)) {
      byPhrase.get(key).items.push(f);
      continue;
    }
    const group = { phrase, items: [f] };
    if (phrase) byPhrase.set(key, group);
    groups.push(group);
  }
  return groups;
}

function _ktFindingLabel(finding, phrase) {
  return phrase
    ? _uiGetMessage("kt_repeat_label", { phrase }).title
    : _resolveFindingGroup(finding).label;
}

/** Câu trong chương có khuyên son đúng cụm chữ máy đánh dấu; không có vị trí thì chỉ hiện câu trích. */
function _ktQuoteText(finding, content) {
  const p = _pdCreateEl("p");
  p.setAttribute("data-author-content", "true");
  if (!_ktMatchedText(finding, content)) {
    p.textContent = finding.excerpt;
    return p;
  }
  const { utf16_start: start, utf16_end: end } = finding;
  let before = content.slice(content.lastIndexOf("\n", start - 1) + 1, start);
  let after = content.slice(end).split("\n", 1)[0];
  if (before.length > 60) before = `…${before.slice(-60).replace(/^\S*\s?/, "")}`;
  if (after.length > 60) after = `${after.slice(0, 60).replace(/[.,;:]?\s?\S*$/, "")}…`;
  p.appendChild(document.createTextNode(before));
  p.appendChild(_pdCreateEl("mark", "flagged", content.slice(start, end)));
  p.appendChild(document.createTextNode(after));
  return p;
}

function _ktBuildMissingAddressPairs(characters, addressTerms) {
  const missing = new Set();
  if (!Array.isArray(characters) || !Array.isArray(addressTerms)) return missing;
  const openPairs = new Set();
  for (const t of addressTerms) {
    if (t && t.valid_to_day == null) {
      openPairs.add(`${t.speaker_character_id}:${t.listener_character_id}`);
    }
  }
  for (const a of characters) {
    for (const b of characters) {
      if (a.id === b.id) continue;
      if (!openPairs.has(`${a.id}:${b.id}`)) {
        missing.add(`${a.id}:${b.id}`);
      }
    }
  }
  return missing;
}

/* Chọn chương ở cột trái thì cả màn dựng lại; nhớ bộ lọc và chỗ con trỏ cho lần dựng ấy */
let _ktChapterJump = null;

function _ktCreateButton(cls, label, onClick) {
  const btn = _pdCreateEl("button", cls, label);
  btn.type = "button";
  btn.addEventListener("click", onClick);
  return btn;
}

/** Khối gập nhớ mình đang mở qua mỗi lần dựng lại màn. */
function _ktCreateFold(state, key, title, ...children) {
  const fold = _pdCreateEl("details", "kt-fold", _pdCreateEl("summary", "", title), ...children);
  fold.open = state.openFolds.has(key);
  fold.addEventListener("toggle", () => {
    if (fold.open) state.openFolds.add(key);
    else state.openFolds.delete(key);
  });
  return fold;
}

/** Một mục trong danh sách của Kiểm tra: mỗi mục một dòng, dòng đang mở thành việc chính. */
function _ktRenderRow({ id, cells, body, onToggle, pick = null }) {
  const row = _pdCreateEl("li", `kt-row${body ? " is-open" : ""}`);
  row.id = id;
  if (pick) {
    const box = document.createElement("input");
    box.type = "checkbox";
    box.id = `${id}-pick`;
    box.checked = pick.checked;
    box.setAttribute("aria-label", `Chọn ${pick.label}`);
    box.addEventListener("change", () => pick.onChange(box.checked));
    row.appendChild(box);
  }
  const head = _ktCreateButton("kt-row-h", "", onToggle);
  head.id = `${id}-h`;
  head.setAttribute("aria-expanded", body ? "true" : "false");
  for (const cell of cells) head.appendChild(cell);
  head.appendChild(_uiCreateIcon("i-down", "ic ic-sm"));
  row.appendChild(head);
  if (body) {
    body.classList.add("kt-row-b");
    row.appendChild(body);
  }
  return row;
}

function _ktFocusOpenRow(panel) {
  const target =
    panel.querySelector(".kt-row.is-open .kt-row-h, .kt-cmp-one h2, .kt-cmp-all button, .kt-undo:not(small)") ||
    document.querySelector('.kt-tabs [aria-selected="true"]');
  if (!target) return;
  target.focus({ preventScroll: true });
  target.scrollIntoView?.({ block: "nearest" });
}

/** Vì sao chưa cho AI sửa văn chương này được; rỗng thì sửa được. */
function _ktGetRefineLock(state) {
  const overview = state.chapterOverview || {};
  const runStatus = overview.writing_run && overview.writing_run.status;
  const say = (key) => {
    const m = _uiGetMessage(key, { n: state.chapterNumber });
    return [m.title, m.body].filter(Boolean).join(" ");
  };
  if (!state.hasText) return say("kt_refine_empty");
  if (state.isRefining) return say("kt_refining");
  if (overview.middle_locked) return say("kt_refine_locked");
  if (runStatus && !["done", "error", "stopped", "cancelled"].includes(runStatus)) return say("kt_refine_busy");
  return "";
}

/** Việc còn lại của một chương, đếm theo Tổng quan sách như thanh bên. */
function _ktGetChapterWork(ch) {
  const isRefineFailed = Boolean(ch.open_refine_unresolved);
  return {
    isRefineFailed,
    findings: Math.max(0, Number(ch.open_finding_count || 0) - (isRefineFailed ? 1 : 0)),
    pending: Number(ch.pending_proposal_count || 0),
  };
}

function _ktRenderChapterList(asideEl, state, onSwitchChapter) {
  const redraw = () =>
    _uiKeepFocus(asideEl, () => _ktRenderChapterList(asideEl, state, onSwitchChapter));
  const closeDrawer = () => {
    asideEl.classList.remove("is-open");
    if (typeof _uiSyncScrim === "function") _uiSyncScrim();
  };
  const closeBtn = _ktCreateButton("btn btn-icon btn-sm only-narrow", "", closeDrawer);
  closeBtn.setAttribute("aria-label", "Đóng danh sách chương");
  closeBtn.appendChild(_uiCreateIcon("i-x", "ic"));
  const head = _pdCreateEl(
    "div",
    "kt-chs-head",
    _pdCreateEl("h2", "", "Chương cần xem"),
    _pdInfoBtn("kt_chs", "Chương cần xem"),
    closeBtn
  );

  const filterBar = _pdCreateEl("div", "filter");
  filterBar.setAttribute("role", "group");
  filterBar.setAttribute("aria-label", "Lọc chương");
  for (const [key, label] of [
    ["all", "Mọi chương"],
    ["fix", "Cần sửa lại"],
  ]) {
    const btn = _ktCreateButton("", label, () => {
      state.chapterFilter = key;
      redraw();
    });
    btn.id = `kt-filter-${key}`;
    btn.setAttribute("aria-pressed", state.chapterFilter === key ? "true" : "false");
    filterBar.appendChild(btn);
  }

  const isFixOnly = state.chapterFilter === "fix";
  const chapters = ((state.overview && state.overview.chapters) || [])
    .filter((c) => c && c.has_text)
    .filter((c) => !isFixOnly || c.open_refine_unresolved || c.max_finding_severity === "block")
    .sort((a, b) => Number(b.number) - Number(a.number));
  const isCurrent = (ch) => Number(ch.id) === Number(state.chapterId);

  const renderChapters = (list) => {
    const ul = _pdCreateEl("ul", "kt-chs-list");
    for (const ch of list) {
      const work = _ktGetChapterWork(ch);
      const parts = [
        work.isRefineFailed ? _uiGetMessage("kt_ch_refine_failed").title : "",
        work.findings > 0 ? _uiGetMessage("kt_ch_findings", { k: work.findings }).title : "",
        work.pending > 0 ? _uiGetMessage("kt_ch_pending", { m: work.pending }).title : "",
      ].filter(Boolean);
      const btn = _ktCreateButton("kt-ch", `${ch.number}. ${ch.title || ""}`, () => {
        closeDrawer();
        _ktChapterJump = { chapterId: Number(ch.id), filter: state.chapterFilter };
        onSwitchChapter(Number(ch.id));
      });
      btn.id = `kt-ch-${ch.id}`;
      if (isCurrent(ch)) btn.setAttribute("aria-current", "true");
      if (parts.length > 0) {
        const text = parts.map((s, i) => (i > 0 ? s.charAt(0).toLowerCase() + s.slice(1) : s)).join(", ");
        btn.appendChild(_pdCreateEl("small", "", text));
      }
      ul.appendChild(_pdCreateEl("li", "", btn));
    }
    return ul;
  };

  const withWork = chapters.filter((ch) => Number(ch.work_count || 0) > 0);
  const done = chapters.filter((ch) => !withWork.includes(ch));
  const parts = [head, filterBar];
  if (isFixOnly) parts.push(_pdCreateEl("p", "note-s", _uiGetMessage("kt_fix_filter_note").title));
  parts.push(
    withWork.length > 0
      ? renderChapters(withWork)
      : _pdCreateEl("p", "note-s", _uiGetMessage(isFixOnly ? "kt_filter_empty" : "kt_chapters_done").title)
  );
  if (done.length > 0) {
    if (done.some(isCurrent)) state.openFolds.add("chapters");
    parts.push(
      _ktCreateFold(
        state,
        "chapters",
        `${_uiGetMessage("kt_ch_clear").title} · ${done.length} chương`,
        renderChapters(done)
      )
    );
  }
  if (!isFixOnly && state.overview && state.overview.next_chapter_number) {
    const note = _uiGetMessage("kt_unwritten_note", { next: state.overview.next_chapter_number });
    parts.push(_pdCreateEl("p", "note-s", note.title));
  }
  asideEl.replaceChildren(...parts);
}

function _ktComputeNextRule(state, ctx) {
  const chNum = state.chapterNumber;
  const openFindings = ctx.openStyleFindings || [];
  const pendingList = (state.proposals || []).filter((p) => p.status === "pending");
  const bundleItem = pendingList.find((p) => p.kind === "update_state_bundle");
  const unresolvedItem = state.openRefineUnresolved || null;
  const lead = openFindings[0] || null;
  const leadPara = lead
    ? _ktParagraphNumberForFinding(lead, ctx.paragraphs || [])
    : null;
  const characters = Array.isArray(state.characters) ? state.characters : [];
  const newChars = (typeof _pdSortSoloProposals === "function"
    ? _pdSortSoloProposals(pendingList.filter((p) => p.kind === "character_new"), characters)
    : pendingList.filter((p) => p.kind === "character_new"));
  const firstNew = newChars[0] || null;
  const firstNewDup =
    firstNew && typeof _pdFindSuspectedDup === "function"
      ? _pdFindSuspectedDup(firstNew, characters)
      : null;
  const coreDraft = pendingList.find((p) => p.kind === "core_draft") || null;
  const manyOpen = pendingList.filter(
    (p) => !["character_new", "core_draft", "update_state_bundle"].includes(p.kind)
  );
  const rvDiff = state.compareRefineView && state.compareRefineView.diff;
  const cmpCounts =
    rvDiff && typeof _cmpSummarizeBlocks === "function"
      ? _cmpSummarizeBlocks(rvDiff.blocks)
      : { changed: 0, added: 0, deleted: 0 };
  const cmpChanges = [["đổi", cmpCounts.changed], ["thêm", cmpCounts.added], ["bỏ", cmpCounts.deleted]]
    .filter(([, count]) => count > 0)
    .map(([verb, count]) => `${verb} ${count} đoạn`)
    .join(", ") || "không đổi đoạn nào";
  const left = [
    openFindings.length > 0 ? `${openFindings.length} chỗ máy kiểm tra thấy ở Phát hiện` : "",
    pendingList.length > 0 ? `${pendingList.length} mục sổ đang đợi bạn ở Chờ duyệt` : "",
  ].filter(Boolean).join(" và ");
  const filterChar =
    state.filterCharacterId &&
    characters.find((c) => Number(c.id) === Number(state.filterCharacterId));
  const tab = state.activeTab;

  const isLatest = !(state.chapterOverview && state.chapterOverview.middle_locked);

  const ledgerPart = pendingList.length > 0 ? ` và ${pendingList.length} mục sổ chờ bạn duyệt` : "";

  return _uiSelectNext("check", {
    load_failed: state.loadFailed ? { time: state.lastLoadedTime || _formatClockHM() } : false,
    no_text: !state.hasText,
    refining: state.isRefining,
    bundle_pending: Boolean(bundleItem),
    refine_failed_latest: Boolean(unresolvedItem && isLatest),
    refine_failed_older: Boolean(unresolvedItem && !isLatest && leadPara != null)
      ? { p: leadPara }
      : false,
    refine_failed_older_nopos: Boolean(unresolvedItem && !isLatest && leadPara == null),
    findings_open: tab === "findings" && openFindings.length > 0 && leadPara != null
      ? { k: openFindings.length, ledger: ledgerPart, p: leadPara }
      : false,
    findings_open_nopos: tab === "findings" && openFindings.length > 0 && leadPara == null
      ? { k: openFindings.length, ledger: ledgerPart }
      : false,
    findings_clear: tab === "findings" && openFindings.length === 0 && pendingList.length > 0
      ? { m: pendingList.length }
      : false,
    pending_new: tab === "pending" && Boolean(firstNew)
      ? {
          m: pendingList.length,
          c: newChars.length,
          name: (firstNew.payload_json && firstNew.payload_json.name) || firstNew.character_name || "",
          dup: firstNewDup ? ", vì có vẻ trùng tên" : "",
        }
      : false,
    pending_core_draft: tab === "pending" && Boolean(coreDraft)
      ? {
          name: coreDraft.character_name || "",
          act: (coreDraft.payload_json && coreDraft.payload_json.plot_unit_title) || "hồi vừa xong",
        }
      : false,
    pending_rest: tab === "pending" && manyOpen.length > 0 && !firstNew && !coreDraft
      ? { m: manyOpen.length }
      : false,
    ledger_filtered: tab === "ledger_changes" && Boolean(state.filterCharacterId)
      ? { name: (filterChar && filterChar.name) || "" }
      : false,
    ledger_empty: tab === "ledger_changes" && (state.ledgerChanges || []).length === 0
      ? { rest: left ? ` Chương ${chNum} còn ${left}.` : "" }
      : false,
    ledger_left: tab === "ledger_changes" && left ? { left } : false,
    ledger: tab === "ledger_changes",
    compare: tab === "compare" && Boolean(rvDiff)
      ? { changes: cmpChanges }
      : false,
    nothing_here: left ? { left } : false,
    nothing: true,
  }, { n: chNum });
}

function _ktGetSeverity(finding) {
  return ["block", "observe"].includes(finding.severity) ? finding.severity : "suggest";
}

/** Khung báo bản sửa văn không đạt, còn hiện tới khi tác giả sửa lại hay giữ bản đang dùng. */
function _ktRenderRefineFailCard(ctx) {
  const { state } = ctx;
  const n = state.chapterNumber;
  const lastRefine = (state.refineView && state.refineView.last_refine) || {};
  const unresolved = state.openRefineUnresolved;
  const reason = _humanizeRefineReasonText(unresolved.advice || "", lastRefine) || "Bản sửa chưa đạt cổng kiểm.";
  const card = _pdCreateEl(
    "section",
    "kt-fail",
    _pdCreateEl("h2", "", _uiGetMessage("kt_refine_fail_card", { n }).title),
    _pdCreateEl(
      "p",
      "",
      _uiGetMessage("kt_refine_failed", { n, reason: /[.!?…]$/.test(reason) ? reason : `${reason}.` }).body
    )
  );
  const lock = _ktGetRefineLock(state);
  if (lock) card.appendChild(_pdCreateEl("p", "", lock));

  const bundle = state.proposals.find((p) => p.kind === "update_state_bundle" && p.status === "pending");
  if (bundle) {
    const debt = _uiGetMessage("kt_refine_debt_note", { n });
    card.appendChild(
      _pdCreateEl(
        "p",
        "",
        `${debt.title} `,
        _ktCreateButton("link", debt.button, () => ctx.openProposal(Number(bundle.id)))
      )
    );
  }

  const acts = _pdCreateEl("div", "row-act");
  if (!lock) {
    acts.appendChild(
      _ktCreateButton("btn", _uiGetMessage("kt_refine_failed", { n }).button, () => ctx.openRefineDialog())
    );
  }
  const keepBtn = _ktCreateButton("btn", _uiGetMessage("kt_keep").title, async () => {
    keepBtn.disabled = true;
    try {
      await callApi(`/api/findings/${unresolved.id}`, { method: "PUT", body: { status: "dismissed" } });
    } catch (err) {
      keepBtn.disabled = false;
      _reportFindingsError(err);
      return;
    }
    const kept = _uiGetMessage("kt_kept", { n });
    showToast(`${kept.title} ${kept.body || ""}`.trim());
    await ctx.reloadAll();
    ctx.focusPanel();
  });
  acts.appendChild(keepBtn);
  acts.appendChild(
    _ktCreateButton("link", "Xem lần gọi AI", () =>
      navigateTo(`#/books/${state.bookId}/writing_steps/${state.chapterId}`)
    )
  );
  card.appendChild(acts);

  const errors = Array.isArray(lastRefine.errors)
    ? lastRefine.errors.map((e) => (typeof e === "object" ? `${e.code || ""}: ${e.message || ""}` : String(e)))
    : [];
  card.appendChild(
    _ktCreateFold(
      state,
      "refine-tech",
      "Chi tiết cho người sửa lỗi",
      _pdCreateEl(
        "pre",
        "",
        [unresolved.advice, _formatPatchSummaryLine(lastRefine), ...errors].filter(Boolean).join("\n")
      )
    )
  );
  return card;
}

function _ktRenderFindingsPanel(container, ctx) {
  const { state, paragraphs } = ctx;
  const rv = state.refineView;
  const curVer = rv && rv.current_chapter_version;
  const content = (curVer && curVer.content) || "";
  const groups = _ktGroupRepeats(ctx.openStyleFindings, content);
  const keyOf = (group) => String(group.items[0].id);
  const redraw = () => ctx.rerender();

  // Chưa chọn dòng nào, hay dòng đang mở không còn: mở chỗ cần xem trước nhất
  const isOpen = (group) => group.items.some((f) => String(f.id) === state.openFindingId);
  if (state.openFindingId !== null && !groups.some(isOpen)) {
    state.openFindingId = groups.length > 0 && !state.pickedFindings ? keyOf(groups[0]) : undefined;
  }

  const listParagraphs = (items) =>
    [...new Set(items.map((f) => _ktParagraphNumberForFinding(f, paragraphs)))].filter(Boolean).join(", ");

  // Hỏng giữa chừng thì dừng và báo lỗi, trả những chỗ đã đổi được để còn hoàn tác
  const setStatus = async (items, status) => {
    const done = [];
    try {
      for (const f of items) {
        await callApi(`/api/findings/${f.id}`, { method: "PUT", body: { status } });
        done.push(f);
      }
    } catch (err) {
      _reportFindingsError(err);
    }
    return done;
  };

  const reopen = async (items) => {
    const done = await setStatus(items, "open");
    if (done.length === 0) return false;
    state.pickedFindings = null;
    state.openFindingId = String(done[0].id);
    await ctx.reloadAll();
    ctx.focusPanel();
    return true;
  };

  /** Bỏ qua các chỗ rồi mở chỗ kế tiếp; trả false khi không bỏ được chỗ nào. */
  const skip = async (items, msg, nextId) => {
    const done = await setStatus(items, "dismissed");
    if (done.length === 0) return false;
    const isAll = done.length === items.length;
    const doneMsg = isAll ? msg : _uiGetMessage("kt_skipped_many", { k: done.length });
    showToast(doneMsg.title, { undoLabel: doneMsg.button, onUndo: () => reopen(done) });
    if (isAll) {
      state.pickedFindings = null;
      state.openFindingId = nextId;
    } else if (!state.pickedFindings) {
      state.openFindingId = String(items[done.length].id);
    }
    await ctx.reloadAll();
    ctx.focusPanel();
    return true;
  };

  const renderBody = (group, index) => {
    const { phrase, items } = group;
    const quote = _pdCreateEl("blockquote");
    for (const f of items) {
      if (!f.excerpt && !_ktMatchedText(f, content)) continue;
      const num = _ktParagraphNumberForFinding(f, paragraphs);
      const where = _pdCreateEl("span", "");
      if (num && items.length > 1) {
        const go = _ktCreateButton("link", `Đoạn ${num}`, () =>
          navigateTo(`#/chapters/${state.chapterId}/edit/finding/${f.id}`)
        );
        go.setAttribute("aria-label", _uiGetMessage("kt_open_para", { p: num }).title);
        where.appendChild(go);
      } else if (num) {
        where.textContent = `Đoạn ${num}`;
      }
      quote.appendChild(_pdCreateEl("div", "", where, _ktQuoteText(f, content)));
    }
    const first = items[0];
    const firstNum = _ktParagraphNumberForFinding(first, paragraphs);
    const next = groups[index + 1] || groups[index - 1];
    const skipBtn = _ktCreateButton(
      "btn",
      _uiGetMessage(items.length > 1 ? "kt_skip_repeat" : "kt_skip").title,
      async () => {
        skipBtn.disabled = true;
        skipBtn.disabled = await skip(items, _uiGetMessage("kt_skipped"), next ? keyOf(next) : undefined);
      }
    );
    return _pdCreateEl(
      "div",
      "",
      quote.childNodes.length > 0 ? quote : null,
      _pdCreateEl("p", "", phrase ? _uiGetMessage("kt_repeat_advice").title : _ktCleanAdviceText(first)),
      _pdCreateEl(
        "div",
        "row-act",
        _ktCreateButton(
          "btn",
          firstNum ? _uiGetMessage("kt_open_para", { p: firstNum }).title : "Mở trong trang viết",
          () => navigateTo(`#/chapters/${state.chapterId}/edit${firstNum ? `/finding/${first.id}` : ""}`)
        ),
        skipBtn
      )
    );
  };

  // 1. Bản đang xem, mật độ lỗi văn, chọn nhiều chỗ
  const stat = rv && rv.current_stat;
  const isChecked = Boolean(stat && !(stat.word_count === 0 && stat.block_per_1000 == null));
  const time = curVer ? _formatUpdateStateTime(curVer.created_at) : "";
  const notChecked = _uiGetMessage("kt_not_checked");
  const rate = isChecked
    ? _uiGetMessage("kt_density", {
        b: _formatRateNumber(stat.block_per_1000),
        o: _formatRateNumber(stat.observe_per_1000),
      }).title
    : `${notChecked.title} ${notChecked.body}`;
  const headLine = _pdCreateEl(
    "p",
    "",
    `${isChecked && time ? `Bản lúc ${time}: ` : ""}${rate} `,
    isChecked ? _pdInfoBtn("kt_rate", "Mật độ lỗi văn") : null
  );
  const top = _pdCreateEl("div", "kt-top", headLine);
  if (groups.length > 1 && !state.pickedFindings) {
    const pickBtn = _ktCreateButton("link", _uiGetMessage("kt_pick_many").title, () => {
      state.pickedFindings = new Set();
      state.openFindingId = null;
      redraw();
      container.querySelector("#kt-pick-all").focus();
    });
    pickBtn.id = "kt-pick-many";
    top.appendChild(pickBtn);
  }
  const parts = [top];

  // 2. Sửa văn chưa đạt
  if (state.openRefineUnresolved) parts.push(_ktRenderRefineFailCard(ctx));

  // 3. Thanh chọn nhiều chỗ
  if (state.pickedFindings) {
    const picks = state.pickedFindings;
    const pickedItems = groups.filter((g) => picks.has(keyOf(g))).flatMap((g) => g.items);
    const total = ctx.openStyleFindings.length;
    const all = document.createElement("input");
    all.type = "checkbox";
    all.id = "kt-pick-all";
    all.checked = total > 0 && pickedItems.length === total;
    all.addEventListener("change", () => {
      state.pickedFindings = new Set(all.checked ? groups.map(keyOf) : []);
      redraw();
    });
    const count = _pdCreateEl("span", "", _uiGetMessage("kt_selected", { k: pickedItems.length }).title);
    count.setAttribute("role", "status");
    const skipBtn = _ktCreateButton(
      "btn btn-primary",
      _uiGetMessage("kt_skip_many", { k: pickedItems.length }).title,
      async () => {
        skipBtn.disabled = true;
        skipBtn.disabled = await skip(
          pickedItems,
          _uiGetMessage("kt_skipped_many", { k: pickedItems.length }),
          undefined
        );
      }
    );
    skipBtn.disabled = pickedItems.length === 0;
    const stopBtn = _ktCreateButton("btn", _uiGetMessage("kt_pick_stop").title, () => {
      state.pickedFindings = null;
      state.openFindingId = undefined;
      redraw();
      container.querySelector("#kt-pick-many").focus();
    });
    parts.push(
      _pdCreateEl(
        "div",
        "kt-picks",
        _pdCreateEl("label", "", all, _uiGetMessage("kt_select_all", { k: total }).title),
        count,
        _pdCreateEl("span", "spacer"),
        skipBtn,
        stopBtn
      )
    );
  }

  // 4. Các chỗ máy thấy, mỗi chỗ một dòng
  if (groups.length > 0) {
    const list = _pdCreateEl("ol", "kt-rows");
    groups.forEach((group, index) => {
      const first = group.items[0];
      const key = keyOf(group);
      const label = _ktFindingLabel(first, group.phrase);
      const matched = group.phrase ? "" : _ktMatchedText(first, content) || first.excerpt;
      const paras = listParagraphs(group.items);
      const sev = _ktGetSeverity(first);
      list.appendChild(
        _ktRenderRow({
          id: `kt-f-${key}`,
          cells: [
            _pdCreateEl("span", `kt-kind ${sev}`, (_FINDING_SEVERITY_MAP[sev] || { label: "Gợi ý" }).label),
            _pdCreateEl(
              "span",
              "kt-row-t",
              _pdCreateEl("b", "", label),
              matched ? _pdCreateEl("i", "kt-hit", ` “${matched}”`) : null
            ),
            _pdCreateEl("small", "", paras ? `đoạn ${paras}` : ""),
          ],
          body: isOpen(group) ? renderBody(group, index) : null,
          onToggle: () => {
            state.openFindingId = isOpen(group) ? null : key;
            redraw();
          },
          pick: state.pickedFindings && {
            checked: state.pickedFindings.has(key),
            label: paras ? `${label}, đoạn ${paras}` : label,
            onChange: (on) => {
              if (on) state.pickedFindings.add(key);
              else state.pickedFindings.delete(key);
              redraw();
            },
          },
        })
      );
    });
    parts.push(list);
  } else if (!state.openRefineUnresolved) {
    const none = _uiGetMessage("kt_none");
    parts.push(_uiRenderEmpty({ picture: "sun", title: none.title, body: none.body }));
  }

  // 5. Máy đã tự sửa, và các chỗ đã bỏ qua
  if (ctx.autoFixedFindings.length > 0) {
    const fixed = _uiGetMessage("kt_auto_fixed_head", { k: ctx.autoFixedFindings.length });
    const ul = _pdCreateEl("ul", "kt-small-list");
    for (const f of ctx.autoFixedFindings) {
      ul.appendChild(
        _pdCreateEl(
          "li",
          "",
          _pdCreateEl("b", "", _resolveFindingGroup(f).label),
          _pdCreateEl("span", "", _ktCleanAdviceText(f))
        )
      );
    }
    parts.push(_ktCreateFold(state, "fixed", fixed.title, _pdCreateEl("p", "note-s", fixed.body), ul));
  }
  if (ctx.doneFindings.length > 0) {
    const ul = _pdCreateEl("ul", "kt-small-list");
    for (const { phrase, items } of _ktGroupRepeats(ctx.doneFindings, content)) {
      const first = items[0];
      const isKept = _isRefineUnresolvedFinding(first);
      const label = isKept ? _uiGetMessage("kt_ch_refine_failed").title : _ktFindingLabel(first, phrase);
      const matched = phrase ? "" : _ktMatchedText(first, content) || first.excerpt;
      const paras = listParagraphs(items);
      const about = isKept
        ? "Bạn giữ bản đang dùng"
        : [
            matched ? `“${matched}”` : "",
            paras ? `đoạn ${paras}` : "",
            first.status === "resolved" ? _uiGetMessage("kt_resolved_row").title : "",
          ]
            .filter(Boolean)
            .join(", ");
      const reopenBtn = _ktCreateButton("link", "Mở lại", async () => {
        reopenBtn.disabled = true;
        const ok = await reopen(items);
        reopenBtn.disabled = ok;
        if (ok) showToast(_uiGetMessage(isKept ? "kt_kept_reopened" : "kt_reopened").title);
      });
      reopenBtn.setAttribute("aria-label", `Mở lại ${label}${paras ? `, đoạn ${paras}` : ""}`);
      ul.appendChild(
        _pdCreateEl("li", "", _pdCreateEl("b", "", label), _pdCreateEl("span", "", about), reopenBtn)
      );
    }
    parts.push(
      _ktCreateFold(state, "done", _uiGetMessage("kt_done_head", { k: ctx.doneFindings.length }).title, ul)
    );
  }

  container.replaceChildren(...parts);
}

let _findingsLoadGen = 0;
let _ktArrowHandler = null;
const _KT_OPEN_LAYERS =
  "#ui-dialog:not([hidden]), #ui-confirm-dialog:not([hidden]), #ui-drawer:not([hidden]), #ui-menu:not([hidden]), " +
  "#ui-pop:not([hidden]), #modal-root:not(.hidden), .c-list.is-open, .app-nav.is-open";

async function renderFindingsScreen(container, chapterId, opts = {}) {
  _findingsLoadGen += 1;
  const loadGen = _findingsLoadGen;
  let routeToken =
    typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;
  const isStale = () =>
    loadGen !== _findingsLoadGen ||
    (container.isConnected === false) ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken);

  if (typeof _closeMobileDrawers === "function") _closeMobileDrawers();

  const jump = _ktChapterJump && _ktChapterJump.chapterId === Number(chapterId) ? _ktChapterJump : null;
  _ktChapterJump = null;

  const initialTab = _FINDINGS_TABS.some((t) => t.key === opts.tab)
    ? opts.tab
    : "findings";
  const initialFilterCharId =
    initialTab === "ledger_changes" && opts.filterCharacterId
      ? Number(opts.filterCharacterId)
      : null;

  const state = {
    chapterId: Number(chapterId),
    chapterNumber: null,
    chapterTitle: "",
    bookId: null,
    bookTitle: "",
    hasText: false,
    overview: null,
    chapterOverview: null,
    findings: [],
    refineView: null,
    compareRefineView: null,
    proposals: [],
    ledgerChanges: [],
    updateStateStep: null,
    characters: [],
    addressTerms: [],
    missingAddressPairs: new Set(),
    storyFacts: [],
    cardSchema: {},
    openRefineUnresolved: null,
    hasOpenRefineUnresolved: false,
    activeTab: initialTab,
    filterCharacterId: initialFilterCharId,
    chapterFilter: jump ? jump.filter : "all",
    openFolds: new Set(),
    openFindingId: undefined,
    pickedFindings: null,
    compareMode: "changed",
    compareAt: 0,
    isSavingVersion: false,
    isPickingProposals: false,
    selectedProposalIds: new Set(),
    recentProposalIds: new Set(),
    isSavingProposal: false,
    editDrafts: {},
    addressHints: {},
    openProposalId: undefined,
    newChoices: {},
    newTargets: {},
    newKeepAlias: {},
    isRefining: false,
    refinePostSaveWarn: false,
    loadFailed: false,
    lastLoadedTime: "",
  };

  let chapter = null;
  try {
    chapter = await callApi(`/api/chapters/${chapterId}`, { silentError: true });
  } catch (err) {
    if (isStale()) return;
    container.replaceChildren();
    const missMsg = _uiGetMessage("kt_chapter_missing");
    const box = document.createElement("div");
    box.className = "card";
    const empty = document.createElement("div");
    empty.className = "empty";
    const et = document.createElement("div");
    et.className = "empty-t";
    et.textContent = missMsg.title;
    const ep = document.createElement("p");
    ep.textContent = missMsg.body || "";
    empty.appendChild(et);
    empty.appendChild(ep);
    box.appendChild(empty);
    container.appendChild(box);
    return;
  }
  if (isStale()) return;

  state.bookId = Number(chapter.book_id);
  state.chapterNumber = Number(chapter.number);
  state.chapterTitle = String(chapter.title || "");
  if (typeof _writeCurrentBookId === "function") _writeCurrentBookId(state.bookId);
  if (typeof _setRailMode === "function") _setRailMode("book");
  if (typeof updateTopbar === "function") {
    updateTopbar({
      visible: true,
      title: `Kiểm tra chương ${state.chapterNumber}`,
      backHash: `#/books/${state.bookId}`,
    });
  }

  async function _fetchAll(keepOnError) {
    try {
      const [
        overviewRes,
        findingsRes,
        refineRes,
        compareRes,
        proposalsRes,
        ledgerRes,
        updateStepRes,
        charsRes,
        addrRes,
        factsRes,
        schemaRes,
      ] = await Promise.all([
        callApi(`/api/books/${state.bookId}/overview`, { silentError: true }),
        callApi(`/api/chapters/${state.chapterId}/findings`, { silentError: true }),
        callApi(`/api/chapters/${state.chapterId}/refine_view`, { silentError: true }),
        callApi(`/api/chapters/${state.chapterId}/refine_view?since_refine=true`, { silentError: true }),
        callApi(`/api/chapters/${state.chapterId}/proposals`, { silentError: true }),
        callApi(`/api/chapters/${state.chapterId}/ledger_changes`, { silentError: true }),
        callApi(`/api/chapters/${state.chapterId}/update_state`, { silentError: true }).catch(() => null),
        callApi(`/api/books/${state.bookId}/characters`, { silentError: true }).catch(() => []),
        callApi(`/api/books/${state.bookId}/address_terms`, { silentError: true }).catch(() => []),
        callApi(`/api/books/${state.bookId}/story_facts`, { silentError: true }).catch(() => []),
        _loadFindingsCardSchema().catch(() => ({})),
      ]);
      if (isStale()) return false;
      state.overview = overviewRes || null;
      state.bookTitle = (overviewRes && overviewRes.book && overviewRes.book.title) || "";
      state.chapterOverview =
        (overviewRes &&
          Array.isArray(overviewRes.chapters) &&
          overviewRes.chapters.find((c) => Number(c.id) === Number(state.chapterId))) ||
        null;
      state.findings = Array.isArray(findingsRes) ? findingsRes : [];
      state.refineView = refineRes || null;
      state.compareRefineView = compareRes || null;
      state.proposals = Array.isArray(proposalsRes) ? proposalsRes : [];
      state.ledgerChanges = Array.isArray(ledgerRes) ? ledgerRes : [];
      state.updateStateStep = updateStepRes || null;
      state.characters = Array.isArray(charsRes) ? charsRes : [];
      state.addressTerms = Array.isArray(addrRes) ? addrRes : [];
      state.missingAddressPairs = _ktBuildMissingAddressPairs(state.characters, state.addressTerms);
      state.storyFacts = Array.isArray(factsRes) ? factsRes : [];
      state.cardSchema = schemaRes || {};
      state.hasText = Boolean(
        (state.chapterOverview && state.chapterOverview.has_text) ||
          (state.refineView &&
            state.refineView.current_chapter_version &&
            String(state.refineView.current_chapter_version.content || "").trim())
      );
      state.openRefineUnresolved =
        state.findings.find((f) => _isRefineUnresolvedFinding(f) && f.status === "open") || null;
      state.hasOpenRefineUnresolved = Boolean(state.openRefineUnresolved);
      state.loadFailed = false;
      state.lastLoadedTime = _formatClockHM();
      if (state.overview && typeof _refreshBookRailOverview === "function") {
        _refreshBookRailOverview(state.bookId, state.overview);
      }
      return true;
    } catch (_err) {
      if (isStale()) return false;
      if (keepOnError) {
        state.loadFailed = true;
        return false;
      }
      state.loadFailed = true;
      return false;
    }
  }

  await _fetchAll(false);
  if (isStale()) return;

  // Khung DOM chính (chỉ dựng một lần cho chương này; đổi thẻ con không dựng lại cột chương)
  const nextSlot = _pdCreateEl("div", "kt-next-slot");
  const chAside = _pdCreateEl("aside", "c-list kt-chs");
  chAside.id = "kt-chs";
  chAside.setAttribute("aria-label", "Các chương");
  const tabsBar = _pdCreateEl("div", "tabs kt-tabs");
  tabsBar.setAttribute("role", "tablist");
  tabsBar.setAttribute("aria-label", "Các phần của Kiểm tra");
  const loadErrSlot = _pdCreateEl("div", "kt-load-err-slot");

  const panelEls = {};
  const panelsWrap = _pdCreateEl("div", "kt-panels");
  for (const t of _FINDINGS_TABS) {
    const p = document.createElement("div");
    p.dataset.panel = `kt:${t.key}`;
    p.hidden = t.key !== state.activeTab;
    panelEls[t.key] = p;
    panelsWrap.appendChild(p);
  }

  const createBarButton = (cls, icon, label, onClick) => {
    const btn = _ktCreateButton(cls, "", onClick);
    btn.appendChild(_uiCreateIcon(icon, "ic ic-sm"));
    btn.appendChild(_pdCreateEl("span", "bar-label", label));
    btn.setAttribute("aria-label", label);
    return btn;
  };
  const askPack = _uiGetMessage("ask_ai_pack");
  const askCalls = _uiGetMessage("ask_ai_calls");
  const askAiBtn = _uiRenderAskAi(() => [
    {
      label: "Sửa văn lại",
      hint: "AI viết lại cả chương cho bớt lỗi văn, giữ nguyên nội dung.",
      icon: "i-pen",
      disabledReason: _ktGetRefineLock(state) || null,
      onClick: () => _openRefineDialog(),
    },
    {
      label: askPack.title,
      hint: askPack.body,
      icon: "i-eye",
      onClick: () => openEditorWithPack(state.chapterId),
    },
    {
      label: askCalls.title,
      hint: askCalls.body,
      icon: "i-pulse",
      onClick: () => navigateTo(`#/books/${state.bookId}/writing_steps/${state.chapterId}`),
    },
  ]);
  askAiBtn.classList.add("ask-ai");
  askAiBtn.title = _uiGetMessage("ask_ai_chapter", { n: state.chapterNumber }).title;
  // Đầu màn cần tên sách và biết chương có chữ chưa: lần tải đầu hỏng thì tải lại được rồi mới dựng đủ
  const buildBar = () => _pdCreateEl(
    "div",
    "ed-bar",
    createBarButton("btn only-narrow", "i-menu", "Chương", () => {
      chAside.classList.add("is-open");
      if (typeof _uiSyncScrim === "function") _uiSyncScrim();
    }),
    createBarButton("btn", "i-pen", "Về trang viết", () => navigateTo(`#/chapters/${state.chapterId}/edit`)),
    state.hasText
      ? createBarButton("btn", "i-read", "Đọc", () => navigateTo(`#/chapters/${state.chapterId}/read`))
      : null,
    _pdCreateEl("span", "spacer"),
    state.hasText ? askAiBtn : null
  );

  const buildPageHead = () => _uiRenderPageHead({
    crumbs: [
      {
        label: state.bookTitle || "Sách",
        href: `#/books/${state.bookId}`,
        onClick: () => navigateTo(`#/books/${state.bookId}`),
      },
      "Kiểm tra",
      `Chương ${state.chapterNumber}`,
    ],
    title: _uiGetMessage("kt_title", { n: state.chapterNumber }).title,
    infoKey: "kt_page",
    stageTag: state.chapterTitle,
  });

  let pageHead = buildPageHead();
  const barSlot = _pdCreateEl("div", "ed-top", buildBar());
  let isHeadStale = state.loadFailed;
  const syncHead = () => {
    if (!isHeadStale || state.loadFailed) return;
    isHeadStale = false;
    const fresh = buildPageHead();
    pageHead.parentNode.insertBefore(fresh, pageHead);
    pageHead.remove();
    pageHead = fresh;
    barSlot.replaceChildren(buildBar());
  };
  container.replaceChildren(
    _pdCreateEl(
      "div",
      "kt-screen",
      pageHead,
      nextSlot,
      barSlot,
      _pdCreateEl(
        "div",
        "kt-body",
        chAside,
        _pdCreateEl("div", "kt-main", tabsBar, loadErrSlot, panelsWrap)
      )
    )
  );

  function _partitionFindings() {
    const openStyle = _ktSortFindings(
      state.findings.filter(
        (f) => f.status === "open" && !_isRefineUnresolvedFinding(f) && !_isAutoFixedNoteFinding(f)
      )
    );
    const autoFixed = state.findings.filter((f) => _isAutoFixedNoteFinding(f));
    const done = state.findings.filter(
      (f) =>
        (f.status === "dismissed" || f.status === "resolved") &&
        !_isAutoFixedNoteFinding(f)
    );
    return { openStyle, autoFixed, done };
  }

  function _switchTab(tabKey, filterCharId = null) {
    if (!_FINDINGS_TABS.some((t) => t.key === tabKey)) tabKey = "findings";
    if (tabKey !== state.activeTab) state.recentProposalIds.clear();
    state.activeTab = tabKey;
    state.filterCharacterId = tabKey === "ledger_changes" && filterCharId ? Number(filterCharId) : null;
    const targetHash =
      tabKey === "findings"
        ? `#/chapters/${state.chapterId}/findings`
        : tabKey === "ledger_changes" && state.filterCharacterId
          ? `#/chapters/${state.chapterId}/findings/ledger_changes/${state.filterCharacterId}`
          : `#/chapters/${state.chapterId}/findings/${tabKey}`;
    if (window.location.hash !== targetHash) {
      navigateTo(targetHash);
    }
    _renderMainContent();
  }

  async function _openRefineDialog() {
    const runRefine = async () => {
      state.isRefining = true;
      state.refinePostSaveWarn = false;
      _renderMainContent();
      try {
        const refineRes = await callApi(`/api/chapters/${state.chapterId}/refine`, {
          method: "POST",
          silentError: true,
        });
        state.isRefining = false;
        state.refinePostSaveWarn = Boolean(
          refineRes &&
            Array.isArray(refineRes.warnings) &&
            refineRes.warnings.some((w) => w && w.code === "kt_refine_saved_check_failed")
        );
        await _fetchAll(true);
        if (state.openRefineUnresolved) {
          _renderAll();
        } else {
          const okMsg = _uiGetMessage("kt_refined", { n: state.chapterNumber });
          showToast(okMsg.title, {
            undoLabel: okMsg.button || "Xem So hai bản",
            onUndo: () => _switchTab("compare"),
          });
          _renderAll();
        }
      } catch (err) {
        state.isRefining = false;
        _renderMainContent();
        const code = err && err.code;
        const m = code ? _uiGetMessage(code, { n: state.chapterNumber }) : null;
        if (m && m.title && m.title !== code) {
          showToast([m.title, m.body].filter(Boolean).join(" "), true);
        } else {
          _reportFindingsError(err);
        }
      }
    };
    _openRefineConfirmDialog({
      chapterNumber: state.chapterNumber,
      isManual: state.refineView?.current_chapter_version?.source === "manual",
      onConfirm: runRefine,
    });
  }

  const sharedCtx = {
    state,
    openStyleFindings: [],
    autoFixedFindings: [],
    doneFindings: [],
    paragraphs: [],
    scrollToProposal: (pid) => {
      const el = panelEls.pending.querySelector(`#pd-${pid}`);
      if (el && typeof el.scrollIntoView === "function") {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    },
    switchTab: _switchTab,
    openRefineDialog: _openRefineDialog,
    openProposal: (pid) => {
      state.openProposalId = pid;
      _switchTab("pending");
      sharedCtx.scrollToProposal(pid);
    },
    rerender: () => _renderMainContent(),
    focusPanel: () => _ktFocusOpenRow(panelEls[state.activeTab]),
    focusEdit: (pid) => panelEls.pending.querySelector(`#pd-${pid} textarea`)?.focus(),
    pickAllProposals: () => {
      state.isPickingProposals = true;
      state.openProposalId = null;
      for (const p of _pdSplitPending(state).many) state.selectedProposalIds.add(Number(p.id));
      _renderMainContent();
      panelEls.pending.querySelector("#pd-batch-run").focus();
    },
    reloadAfterAccept: async () => {
      const ok = await _fetchAll(true);
      if (!ok) {
        // Giữ trạng thái vừa nhận và hiện khung lỗi tải lại (ghi chú 13)
        state.loadFailed = true;
      }
      _renderAll();
    },
    reloadAll: async () => {
      await _fetchAll(true);
      _renderAll();
    },
  };

  // Dựng lại mà con trỏ vẫn ở nút hay ô đang đứng
  function _renderMainContent() {
    _uiKeepFocus(container, _drawMainContent);
  }

  function _drawMainContent() {
    syncHead();
    const part = _partitionFindings();
    sharedCtx.openStyleFindings = part.openStyle;
    sharedCtx.autoFixedFindings = part.autoFixed;
    sharedCtx.doneFindings = part.done;
    sharedCtx.paragraphs =
      (state.refineView &&
        state.refineView.current_chapter_version &&
        state.refineView.current_chapter_version.paragraphs) ||
      [];

    // Dòng Việc tiếp theo
    nextSlot.replaceChildren();
    const rule = _ktComputeNextRule(state, sharedCtx);
    nextSlot.appendChild(
      _uiRenderNextBar({
        rule,
        onAction: (r) => {
          if (!r) return;
          if (r.id === "load_failed") {
            sharedCtx.reloadAll();
          } else if (r.id === "no_text") {
            navigateTo(`#/chapters/${state.chapterId}/edit`);
          } else if (r.id === "bundle_pending") {
            const bItem = state.proposals.find(
              (p) => p.status === "pending" && p.kind === "update_state_bundle"
            );
            if (bItem) sharedCtx.openProposal(Number(bItem.id));
          } else if (r.id === "refine_failed_latest") {
            _openRefineDialog();
          } else if (
            r.id === "refine_failed_older" ||
            r.id === "refine_failed_older_nopos" ||
            r.id === "findings_open" ||
            r.id === "findings_open_nopos"
          ) {
            const lead = part.openStyle[0];
            navigateTo(
              lead
                ? `#/chapters/${state.chapterId}/edit/finding/${lead.id}`
                : `#/chapters/${state.chapterId}/edit`
            );
          } else if (r.id === "findings_clear") {
            _switchTab("pending");
          } else if (r.id === "pending_new") {
            const firstNew = _pdSplitPending(state).solo.find((p) => p.kind === "character_new");
            if (firstNew) {
              sharedCtx.openProposal(Number(firstNew.id));
              sharedCtx.focusPanel();
            }
          } else if (r.id === "pending_core_draft") {
            const cd = state.proposals.find(
              (p) => p.status === "pending" && p.kind === "core_draft"
            );
            if (cd) navigateTo(`#/world/characters/${cd.character_id}/profile`);
          } else if (r.id === "pending_rest") {
            sharedCtx.pickAllProposals();
          }
        },
      })
    );

    // Hàng thẻ con: số đếm cùng nguồn với cột chương và thanh bên
    const work = _ktGetChapterWork(state.chapterOverview || {});
    const counts = { findings: work.findings, pending: work.pending };
    tabsBar.hidden = !state.hasText;
    tabsBar.replaceChildren(
      ..._FINDINGS_TABS.map((t) => {
        const count = counts[t.key];
        const btn = _ktCreateButton("tab", t.label, () => _switchTab(t.key));
        btn.id = `kt-tab-${t.key}`;
        btn.setAttribute("role", "tab");
        btn.dataset.tab = t.key;
        btn.setAttribute("aria-selected", t.key === state.activeTab ? "true" : "false");
        if (count > 0) {
          btn.appendChild(_pdCreateEl("span", "count", count, _pdCreateEl("span", "sr", " việc")));
        }
        return btn;
      })
    );

    for (const t of _FINDINGS_TABS) {
      panelEls[t.key].hidden = t.key !== state.activeTab;
    }

    loadErrSlot.replaceChildren();
    if (state.loadFailed) {
      const errMsg = _uiGetMessage("kt_load_failed", { time: state.lastLoadedTime || _formatClockHM() });
      const box = document.createElement("div");
      box.className = "msg err";
      box.setAttribute("role", "alert");
      if (typeof _uiCreateIcon === "function") box.appendChild(_uiCreateIcon("i-warn", "ic"));
      const body = document.createElement("div");
      body.className = "msg-body";
      const t = document.createElement("div");
      t.className = "msg-t";
      t.textContent = errMsg.title;
      body.appendChild(t);
      body.appendChild(document.createTextNode(errMsg.body || ""));
      const ra = document.createElement("div");
      ra.className = "row-act";
      const rl = document.createElement("button");
      rl.type = "button";
      rl.className = "btn btn-sm";
      if (typeof _uiCreateIcon === "function") rl.appendChild(_uiCreateIcon("i-refresh", "ic ic-sm"));
      rl.appendChild(document.createTextNode(errMsg.button || "Tải lại"));
      rl.addEventListener("click", () => sharedCtx.reloadAll());
      ra.appendChild(rl);
      body.appendChild(ra);
      box.appendChild(body);
      loadErrSlot.appendChild(box);
    }
    if (state.refinePostSaveWarn) {
      const wMsg = _uiGetMessage("kt_refine_saved_check_failed", { n: state.chapterNumber });
      const wBox = document.createElement("div");
      wBox.className = "msg warn";
      wBox.setAttribute("role", "status");
      if (typeof _uiCreateIcon === "function") wBox.appendChild(_uiCreateIcon("i-warn", "ic"));
      const wBody = document.createElement("div");
      wBody.className = "msg-body";
      const wt = document.createElement("div");
      wt.className = "msg-t";
      wt.textContent = wMsg.title;
      wBody.appendChild(wt);
      if (wMsg.body) wBody.appendChild(document.createTextNode(wMsg.body));
      wBox.appendChild(wBody);
      loadErrSlot.appendChild(wBox);
    }

    if (!state.hasText) {
      const noText = _uiGetMessage("kt_no_text", { n: state.chapterNumber });
      panelEls[state.activeTab].replaceChildren();
      if (state.overview) {
        panelEls[state.activeTab].appendChild(
          _uiRenderEmpty({ picture: "boat", title: noText.title, body: noText.body })
        );
      }
      return;
    }

    if (state.activeTab === "findings") {
      _ktRenderFindingsPanel(panelEls.findings, sharedCtx);
    } else if (state.activeTab === "pending" && typeof _pdRenderPendingPanel === "function") {
      _pdRenderPendingPanel(panelEls.pending, sharedCtx);
    } else if (state.activeTab === "ledger_changes" && typeof _lgRenderLedgerPanel === "function") {
      _lgRenderLedgerPanel(panelEls.ledger_changes, sharedCtx);
    } else if (state.activeTab === "compare" && typeof _cmpRenderComparePanel === "function") {
      _cmpRenderComparePanel(panelEls.compare, sharedCtx);
    }
  }

  function _renderAll() {
    const drawList = () => _ktRenderChapterList(chAside, state, (targetChId) => {
      if (Number(targetChId) === Number(state.chapterId)) return;
      const suffix = state.activeTab === "findings" ? "" : `/${state.activeTab}`;
      navigateTo(`#/chapters/${targetChId}/findings${suffix}`);
    });
    _uiKeepFocus(chAside, drawList);
    _renderMainContent();
  }

  if (
    typeof _watchWritingRuns === "function" &&
    typeof _hasActiveRunningInOverview === "function" &&
    _hasActiveRunningInOverview(state.overview)
  ) {
    _watchWritingRuns(
      isStale,
      () => sharedCtx.reloadAll(),
      // Đang mở ô sửa ở Chờ duyệt thì đợi, kẻo mất chữ tác giả đã gõ
      () => state.activeTab === "pending" && Boolean(panelEls.pending.querySelector("textarea"))
    );
  }

  // Đổi thẻ trong màn thì chữ đang sửa còn nguyên; rời hẳn màn thì hỏi trước
  const screenHash = `#/chapters/${state.chapterId}/findings`;
  const guardEdits = () =>
    setBeforeLeaveGuard(async (nextHash) => {
      const edited = _pdFindUnsavedEdit(state);
      if (!edited || nextHash === screenHash || String(nextHash || "").startsWith(`${screenHash}/`)) return true;
      const { fullTitle } = _pdFormatProposalHeading(edited, {
        chapterNumber: state.chapterNumber,
        charById: new Map(state.characters.map((c) => [Number(c.id), c])),
        cardSchema: state.cardSchema,
      });
      return _uiConfirmLeave({
        title: _uiGetMessage("ol_editing", { part: fullTitle }).title,
        body: "Chữ chưa lưu sẽ mất nếu rời khỏi chỗ này.",
      });
    });
  guardEdits();

  // Phím mũi tên đi từng chỗ đổi ở So hai bản, trừ lúc đang gõ, đang đi trên hàng thẻ hay có hộp, menu mở
  document.removeEventListener("keydown", _ktArrowHandler);
  _ktArrowHandler = (ev) => {
    const id = { ArrowLeft: "#kt-cmp-prev", ArrowRight: "#kt-cmp-next" }[ev.key];
    const btn = id && !panelEls.compare.hidden && panelEls.compare.querySelector(id);
    if (!btn || !btn.isConnected || btn.disabled || ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
    if (ev.target.closest?.('input, select, textarea, [role="tablist"]') || document.querySelector(_KT_OPEN_LAYERS)) return;
    ev.preventDefault();
    btn.click();
  };
  document.addEventListener("keydown", _ktArrowHandler);

  container._findingsController = {
    chapterId: state.chapterId,
    reloadAll: sharedCtx.reloadAll,
    setTab: (tabKey, filterCharId) => {
      if (typeof _uiGetRouteToken === "function") {
        routeToken = _uiGetRouteToken();
      }
      guardEdits();
      state.activeTab = _FINDINGS_TABS.some((t) => t.key === tabKey) ? tabKey : "findings";
      state.filterCharacterId =
        state.activeTab === "ledger_changes" && filterCharId ? Number(filterCharId) : null;
      _renderMainContent();
    },
  };

  _renderAll();
  // Đo lại dải tranh ngay, kẻo phần dưới hiện thấp rồi mới nhảy lên
  window.LandscapeStrip?.sync();
  if (jump) chAside.querySelector(`#kt-ch-${state.chapterId}`)?.focus({ preventScroll: true });
}
/* ==========================================================================
   findings_pending.js — Thẻ con Chờ duyệt và Nhận nhiều mục (8b.7)
   ========================================================================== */

const _SOLO_PROPOSAL_KINDS = new Set([
  "character_new",
  "core_draft",
  "update_state_bundle",
]);

const _EDITABLE_PROPOSAL_KINDS = new Set([
  "core_change",
  "address_change",
  "address_new",
  "bond_new",
]);

function _pdFmt(key, params) {
  if (typeof _uiGetMessage === "function") {
    return _uiGetMessage(key, params) || { title: "", body: "", button: "" };
  }
  return { title: key, body: "", button: "" };
}

function _pdCreateEl(tag, cls, ...children) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  for (const child of children) {
    if (child === undefined || child === null) continue;
    el.appendChild(typeof child === "object" ? child : document.createTextNode(String(child)));
  }
  return el;
}

function _pdInfoBtn(infoKey, fallbackName) {
  if (typeof _uiCreateInfoButton === "function") {
    return _uiCreateInfoButton(infoKey, fallbackName);
  }
  return document.createTextNode("");
}

function _pdCharFieldLabel(fieldKey, cardSchema) {
  const fields = (cardSchema && cardSchema.fields) || [];
  const found = fields.find((f) => f && f.key === fieldKey);
  if (found && found.label) return found.label;
  if (typeof _charLabel === "function") {
    const lbl = _charLabel(fieldKey);
    if (lbl) return lbl;
  }
  return fieldKey || "";
}

function _pdKindLabel(kind) {
  const msg = _pdFmt(`pd_kind_${kind}`);
  if (msg && msg.title && msg.title !== `pd_kind_${kind}`) return msg.title;
  return typeof _getProposalKindLabel === "function"
    ? _getProposalKindLabel(kind, _cachedFindingsCardSchema)
    : kind;
}

function _pdDupCompareName(str) {
  const s = String(str || "");
  if (typeof _charName === "function") return _charName(s);
  return s.trim().toLowerCase().replace(/^(chị|anh|bác|ông|bà|cô|chú|em)\s+/u, "");
}

function _pdFindSuspectedDup(item, characters) {
  if (!item || item.kind !== "character_new") return null;
  const payload = item.payload_json || {};
  const myId = Number(item.character_id);
  const myName = payload.name || item.character_name || "";
  const myNorm = _pdDupCompareName(myName);
  const others = (Array.isArray(characters) ? characters : []).filter(
    (c) => c && Number(c.deleted || 0) === 0 && Number(c.id) !== myId
  );
  const suspectedIds = Array.isArray(payload.suspected_duplicate_ids)
    ? payload.suspected_duplicate_ids.map((x) => Number(x))
    : [];
  const byName = others.find((c) => myNorm && _pdDupCompareName(c.name) === myNorm);
  if (byName) return byName;
  const byId = others.find((c) => suspectedIds.includes(Number(c.id)));
  return byId || null;
}

function _pdFormatProposalHeading(item, ctx) {
  const payload = item.payload_json || {};
  const kind = item.kind;
  const kindText = _pdKindLabel(kind);
  const chNum = ctx.chapterNumber || "";
  const charById = ctx.charById || new Map();
  const nameOf = (cid, fallback) => {
    const c = charById.get(Number(cid));
    return (c && c.name) || fallback || "";
  };

  let title = "";
  let sub = "";
  if (kind === "core_change") {
    const fLabel = _pdCharFieldLabel(payload.field, ctx.cardSchema);
    title = `${item.character_name || nameOf(item.character_id)}${fLabel ? ` · ${fLabel}` : ""}`;
    sub = payload.change_reason || "";
  } else if (kind === "address_change" || kind === "address_new") {
    const sp = item.character_name || nameOf(item.character_id);
    const li = item.listener_name || nameOf(payload.listener_character_id);
    title = `${sp} → ${li}`;
    sub = payload.change_reason || (payload.self_term || payload.listener_term
      ? `xưng ${payload.self_term || ""}, gọi ${payload.listener_term || ""}`
      : "");
  } else if (kind === "bond_new") {
    const f1 = nameOf(payload.first_character_id, item.character_name);
    const f2 = nameOf(payload.second_character_id, item.listener_name);
    title = `${f1} — ${f2}`;
    sub = (payload.first_to_second && payload.first_to_second.bond_role) || payload.shared_history || "";
  } else if (kind === "debt_drop") {
    title = payload.label || payload.content || "Chi tiết cần nhớ";
    sub = payload.reason || payload.change_reason || "";
  } else if (kind === "thread_close") {
    title = payload.title || payload.content || "Tuyến chính";
    sub = payload.reason || payload.change_reason || "";
  } else if (kind === "character_new") {
    title = payload.name || item.character_name || "Người mới";
    sub = payload.note || "";
  } else if (kind === "core_draft") {
    title = item.character_name || nameOf(item.character_id);
    const fieldsObj = payload.fields || {};
    const count = Object.values(fieldsObj).filter((v) => String(v || "").trim()).length;
    sub = payload.plot_unit_title
      ? `AI soạn ${count} mục khi gộp ${payload.plot_unit_title}`
      : `AI soạn ${count} mục`;
  } else if (kind === "update_state_bundle") {
    title = `sau chương ${chNum}`;
    sub = _pdFmt("pd_bundle_sub").title;
  }

  return {
    kindText,
    title,
    fullTitle: title ? `${kindText}: ${title}` : kindText,
    sub: String(sub || "").trim(),
  };
}

function _pdDefaultAcceptBody(item) {
  const payload = item.payload_json || {};
  if (item.kind === "core_change") {
    return { value: String(payload.to || "") };
  }
  if (item.kind === "address_change") {
    return {
      self_term: String(payload.self_term || ""),
      listener_term: String(payload.listener_term || ""),
      change_reason: String(payload.change_reason || ""),
    };
  }
  if (item.kind === "address_new") {
    return {
      self_term: String(payload.self_term || ""),
      listener_term: String(payload.listener_term || ""),
    };
  }
  if (item.kind === "bond_new") {
    return {
      shared_history: String(payload.shared_history || ""),
      first_to_second: payload.first_to_second || { bond_role: "", note: "" },
      second_to_first: payload.second_to_first || { bond_role: "", note: "" },
    };
  }
  return {};
}

function _pdExtractBeforeAfter(item, cardSchema) {
  const payload = item.payload_json || {};
  const cur = item.current || {};
  if (item.kind === "core_change") {
    return {
      before: cur.value ? String(cur.value) : "",
      after: payload.to ? String(payload.to) : "",
    };
  }
  if (item.kind === "address_change" || item.kind === "address_new") {
    const fmtAddr = (o) => {
      if (!o || (!o.self_term && !o.listener_term)) return "";
      return `xưng ${o.self_term || ""}, gọi ${o.listener_term || ""}`;
    };
    return { before: fmtAddr(cur), after: fmtAddr(payload) };
  }
  if (item.kind === "bond_new") {
    const parts = [];
    if (payload.shared_history) parts.push(payload.shared_history);
    if (payload.first_to_second && (payload.first_to_second.bond_role || payload.first_to_second.note)) {
      parts.push(
        [payload.first_to_second.bond_role, payload.first_to_second.note].filter(Boolean).join(" — ")
      );
    }
    if (payload.second_to_first && (payload.second_to_first.bond_role || payload.second_to_first.note)) {
      parts.push(
        [payload.second_to_first.bond_role, payload.second_to_first.note].filter(Boolean).join(" — ")
      );
    }
    return { before: "", after: parts.join("\n") };
  }
  if (item.kind === "debt_drop") {
    return {
      before: cur.content || payload.content || payload.label || "Đang mở",
      after: "Bỏ khỏi danh sách cần nhớ",
    };
  }
  if (item.kind === "thread_close") {
    return {
      before: cur.title || payload.title || "Đang mở",
      after: `Đóng ở chương ${payload.chapter_number || ""}`.trim(),
    };
  }
  return { before: "", after: "" };
}

function _pdBuildAcceptedLedgerView(item, ledgerChanges, cardSchema) {
  const rows = (Array.isArray(ledgerChanges) ? ledgerChanges : []).filter(
    (r) => Number(r.proposal_id) === Number(item.id)
  );
  if (rows.length === 0) {
    const fallback = _pdExtractBeforeAfter(item, cardSchema);
    return { hasLinked: false, beforeText: "", afterText: fallback.after, inBatch: false };
  }
  const inBatch = rows.some((r) => r.accept_batch_id != null);
  const beforeParts = [];
  const afterParts = [];
  for (const r of rows) {
    if (r.target_table === "character_core_version") continue;
    const bf = typeof _parseLedgerJson === "function" ? _parseLedgerJson(r.before_json) : null;
    const af = typeof _parseLedgerJson === "function" ? _parseLedgerJson(r.after_json) : null;
    if (r.target_table === "character" && af && af.core_field) {
      beforeParts.push((bf && bf.value) || "");
      afterParts.push(af.value || "");
    } else if (r.target_table === "address_term") {
      if (r.action === "close" && bf) {
        beforeParts.push(`xưng ${bf.self_term || ""}, gọi ${bf.listener_term || ""}`);
      } else if (r.action === "insert" && af) {
        afterParts.push(`xưng ${af.self_term || ""}, gọi ${af.listener_term || ""}`);
      }
    } else if (r.target_table === "character_pair" && af) {
      afterParts.push(af.shared_history || "Đã thêm thẻ đôi mới");
    } else if (r.target_table === "foreshadow" && af) {
      beforeParts.push((bf && bf.content) || "");
      afterParts.push("Đã bỏ khỏi danh sách cần nhớ");
    } else if (r.target_table === "plot_thread" && af) {
      beforeParts.push((bf && bf.title) || "");
      afterParts.push(`Đóng ở chương ${af.closed_chapter_number || ""}`.trim());
    }
  }
  return {
    hasLinked: true,
    beforeText: beforeParts.filter(Boolean).join("\n"),
    afterText: afterParts.filter(Boolean).join("\n"),
    inBatch,
  };
}

function _pdIsCoreChangeStale(item) {
  if (!item || item.kind !== "core_change") return false;
  const payload = item.payload_json || {};
  if (!payload.input_hash || typeof _sha256Hex !== "function") return false;
  const curVal = (item.current && item.current.value) || "";
  return _sha256Hex(String(curVal)) !== String(payload.input_hash);
}

// Nhãn của mười khóa đếm trong gói cập nhật sổ (khớp _validate_bundle_for_checkpoint ở máy chủ).
const _PD_BUNDLE_COUNT_LABELS = {
  state_changes: "Tình trạng",
  relation_changes: "Quan hệ",
  bond_proposals: "Thẻ đôi mới",
  goal_changes: "Mục tiêu",
  knowledge: "Ai biết gì",
  thread_updates: "Tuyến truyện",
  debt_updates: "Chi tiết cần nhớ",
  new_debts: "Chi tiết cần nhớ mới",
  address_used: "Xưng hô",
  core_change_proposals: "Sửa hồ sơ",
};

function _pdSortSoloProposals(soloList, characters) {
  return [...soloList].sort((a, b) => {
    const aDup = _pdFindSuspectedDup(a, characters) ? 0 : 1;
    const bDup = _pdFindSuspectedDup(b, characters) ? 0 : 1;
    const aIsNew = a.kind === "character_new" ? 0 : 1;
    const bIsNew = b.kind === "character_new" ? 0 : 1;
    if (aIsNew !== bIsNew) return aIsNew - bIsNew;
    if (aIsNew === 0 && aDup !== bDup) return aDup - bDup;
    return Number(a.id) - Number(b.id);
  });
}

function _pdRenderReviewParagraphs(text) {
  const box = _pdCreateEl("div", "review");
  const paras = String(text || "")
    .split(/\n{2,}|\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
  for (const p of paras) {
    box.appendChild(_pdCreateEl("p", "", p));
  }
  return box;
}

function _pdResolveErrorText(err, fallbackKey, params) {
  const errData = (err && err.data && typeof err.data === "object") ? err.data : {};
  const code = (err && err.code) || errData.code;
  const mergedParams = { ...(errData.params || (err && err.params) || {}), ...(params || {}) };
  if (code) {
    const m = _pdFmt(code, mergedParams);
    if (m && m.title && m.title !== code) {
      return [m.title, m.body].filter(Boolean).join(" ");
    }
  }
  if (typeof _uiGetUserErrorText === "function") {
    return _uiGetUserErrorText(err, fallbackKey || "er_unknown", params);
  }
  return (err && (err.detail || err.message)) || "Chưa làm được việc này.";
}

/** Các ô sửa được của một đề xuất: tên ô, khóa nút "i", chữ AI đề xuất. */
function _pdGetEditFields(item) {
  const payload = item.payload_json || {};
  if (item.kind === "core_change") return [["value", "pd_edit", payload.to]];
  if (item.kind === "bond_new") return [["shared_history", "rel_history", payload.shared_history]];
  return [
    ["self_term", "xh_self", payload.self_term],
    ["listener_term", "xh_call", payload.listener_term],
  ];
}

/** Đề xuất đầu tiên có chữ tác giả đã sửa mà chưa nhận; không có thì undefined. */
function _pdFindUnsavedEdit(state) {
  return state.proposals.find((item) => {
    const draft = item.status === "pending" && state.editDrafts[Number(item.id)];
    return (
      draft &&
      _pdGetEditFields(item).some(([key, , value]) => draft[key] !== undefined && draft[key] !== String(value || ""))
    );
  });
}

/** Việc riêng trước (gói, người mới, hồ sơ soạn sẵn), rồi tới các mục nhận được một lần. */
function _pdSplitPending(state) {
  const pending = state.proposals.filter((p) => p.status === "pending");
  const solo = _pdSortSoloProposals(
    pending.filter((p) => _SOLO_PROPOSAL_KINDS.has(p.kind)),
    state.characters
  );
  const isBundle = (p) => p.kind === "update_state_bundle";
  return {
    solo: [...solo.filter(isBundle), ...solo.filter((p) => !isBundle(p))],
    many: pending.filter((p) => !_SOLO_PROPOSAL_KINDS.has(p.kind)),
  };
}

/** Một mục đã nhận hay đã bỏ, kể cả mục xử lý ở màn khác. */
function _pdRenderHandledLine(item, headingCtx, state) {
  const info = _pdFormatProposalHeading(item, headingCtx);
  const isAccepted = item.status === "accepted";
  const payload = item.payload_json || {};
  let detail = "";
  if (item.kind === "character_new") {
    const target = headingCtx.charById.get(Number(payload.merged_into_character_id));
    const dup = _pdFindSuspectedDup(item, state.characters);
    if (!isAccepted) detail = _pdFmt("new_done_delete", { name: info.title }).title;
    else if (payload.merged_into_character_id)
      detail = _pdFmt("pd_new_done_merge", { name: info.title, other: target ? target.name : "" }).title;
    else detail = _pdFmt("new_done_keep", { name: info.title, other: dup ? dup.name : "người cũ" }).title;
  } else if (item.kind === "core_draft") {
    detail = _pdFmt("core_draft_dropped").title;
  } else if (isAccepted && item.kind !== "update_state_bundle") {
    const view = _pdBuildAcceptedLedgerView(item, state.ledgerChanges, headingCtx.cardSchema);
    detail = [view.hasLinked && view.beforeText, view.afterText].filter(Boolean).join(" → ");
  }
  const linked =
    isAccepted &&
    state.ledgerChanges.some((r) => Number(r.proposal_id) === Number(item.id) && r.accept_batch_id != null);
  const status = _pdFmt(
    isAccepted ? (linked ? "pd_tag_accepted_batch" : "pd_tag_accepted") : "pd_tag_skipped"
  ).title;
  return _pdCreateEl(
    "li",
    "",
    _pdCreateEl("b", "", status),
    _pdCreateEl("span", "", info.fullTitle, detail ? _pdCreateEl("small", "", detail) : null)
  );
}

function _pdRenderPendingPanel(container, ctx) {
  const { state } = ctx;
  const { characters, cardSchema } = state;
  const chNum = state.chapterNumber;
  const charById = new Map(characters.map((c) => [Number(c.id), c]));
  const headingCtx = { chapterNumber: chNum, charById, cardSchema };
  const { solo, many } = _pdSplitPending(state);
  const shown = [...solo, ...many];

  // Mục đã xử lý, hay đang sửa dở, thì không nằm trong lượt nhận nhiều mục
  const pickable = many.filter((p) => !state.editDrafts[Number(p.id)]);
  for (const id of [...state.selectedProposalIds]) {
    if (!pickable.some((p) => Number(p.id) === id)) state.selectedProposalIds.delete(id);
  }
  if (pickable.length === 0) state.isPickingProposals = false;

  // Chưa chọn mục nào, hay mục đang mở đã xử lý xong: mở mục đầu
  if (state.openProposalId !== null && !shown.some((p) => Number(p.id) === state.openProposalId)) {
    state.openProposalId = shown.length > 0 && !state.isPickingProposals ? Number(shown[0].id) : undefined;
  }

  /** Ghi một mục lên máy chủ; xong thì mở mục kế tiếp, hỏng thì mục ở nguyên chỗ và báo lỗi. */
  const settle = async (item, action, body, onDone) => {
    if (state.isSavingProposal) return;
    state.isSavingProposal = true;
    try {
      const updated = await callApi(`/api/proposals/${item.id}/${action}`, {
        method: "POST",
        ...(body ? { body } : {}),
        silentError: true,
      });
      const at = shown.indexOf(item);
      const next = shown[at + 1] || shown[at - 1];
      const id = Number(item.id);
      state.selectedProposalIds.delete(id);
      delete state.editDrafts[id];
      state.recentProposalIds.add(id);
      state.openProposalId = next ? Number(next.id) : undefined;
      // Đổi trạng thái tại chỗ, để tải lại hỏng thì mục vừa xử lý vẫn không hiện như còn chờ
      state.proposals = state.proposals.map((p) =>
        Number(p.id) === id
          ? { ...p, ...(updated || {}), status: action === "accept" ? "accepted" : "dismissed" }
          : p
      );
      onDone();
      await ctx.reloadAfterAccept();
      ctx.focusPanel();
    } catch (err) {
      showActionError(err);
    } finally {
      state.isSavingProposal = false;
    }
  };

  const showActionError = (err) => {
    const code = (err && err.code) || (err && err.data && err.data.code);
    const offers = {
      pd_already: () => ctx.reloadAll(),
      er_already_handled: () => ctx.reloadAll(),
      pd_address_closed: () => navigateTo("#/world/characters/address"),
      pd_bundle_stale: () => navigateTo(`#/chapters/${state.chapterId}/edit`),
    };
    if (offers[code]) {
      const m = _pdFmt(code === "er_already_handled" ? "pd_already" : code, { n: chNum });
      showToast(`${m.title} ${m.body || ""}`.trim(), { undoLabel: m.button, onUndo: offers[code] });
    } else {
      showToast(_pdResolveErrorText(err, "er_unknown", { n: chNum }), true);
    }
  };

  const handleAcceptSingle = (item, body, wasEdited, customToastMsg) =>
    settle(item, "accept", body, () => {
      if (customToastMsg) {
        showToast(customToastMsg);
        return;
      }
      const msg = _pdFmt(
        item.kind === "update_state_bundle" ? "pd_bundle_accepted" : wasEdited ? "pd_accepted_edit" : "pd_accepted"
      );
      showToast(msg.title, { undoLabel: msg.button, onUndo: () => ctx.switchTab("ledger_changes") });
    });

  const handleDismissSingle = (item, toastMsg) =>
    settle(item, "dismiss", null, () => showToast(toastMsg || _pdFmt("pd_skipped").title));

  const renderBody = (item) => {
    const bodyEl = _pdCreateEl("div");
    const payload = item.payload_json || {};
    const draft = state.editDrafts[Number(item.id)];

    if (item.kind === "update_state_bundle") {
      const whyMsg = _pdFmt("pd_bundle_why", { n: chNum });
      bodyEl.appendChild(_pdCreateEl("p", "", `${whyMsg.title} ${whyMsg.body || ""}`));

      const cHead = _pdCreateEl("div", "pd-inline-head");
      cHead.appendChild(_pdCreateEl("span", "label-sm", _pdFmt("pd_bundle_counts_head").title));
      cHead.appendChild(_pdInfoBtn("pd_bundle", "Gói cập nhật sổ"));
      bodyEl.appendChild(cHead);

      const counts = payload.counts && typeof payload.counts === "object" ? payload.counts : {};
      const countEntries = Object.entries(counts).filter(([, v]) => Number(v) > 0);
      if (countEntries.length === 0) {
        const eMsg = _pdFmt("pd_bundle_empty");
        bodyEl.appendChild(_pdCreateEl("p", "note-s", `${eMsg.title} ${eMsg.body || ""}`.trim()));
      } else {
        const tags = _pdCreateEl("div", "pd-tag-list");
        for (const [fk, fv] of countEntries) {
          tags.appendChild(
            _pdCreateEl(
              "span",
              "tag",
              _pdFmt("pd_bundle_count", { field: _PD_BUNDLE_COUNT_LABELS[fk] || "Mục khác", k: fv }).title
            )
          );
        }
        bodyEl.appendChild(tags);
      }

      if (payload.review) {
        const rWrap = _pdCreateEl("div", "pd-review-wrap");
        rWrap.appendChild(_pdCreateEl("span", "label-sm", "AI tóm lần cập nhật sổ"));
        rWrap.appendChild(_pdRenderReviewParagraphs(payload.review));
        bodyEl.appendChild(rWrap);
      }

      bodyEl.appendChild(_pdCreateEl("p", "note-s", _pdFmt("pd_bundle_no_edit").title));
      bodyEl.appendChild(_pdCreateEl("p", "note-s", _pdFmt("pd_bundle_redo").title));

      const act = _pdCreateEl("div", "row-act");
      const dropBtn = _pdCreateEl("button", "btn", `${_pdFmt("pd_bundle_dismiss").title}…`);
      dropBtn.type = "button";
      dropBtn.addEventListener("click", async () => {
        const dTitle = _pdFmt("pd_bundle_drop_title", { n: chNum }).title;
        const dBody = _pdFmt("pd_bundle_drop_body", { n: chNum, next: Number(chNum) + 1 });
        const ok = await _uiConfirm({
          title: dTitle,
          body: [dBody.title, dBody.body].filter(Boolean).join(" "),
          danger: true,
          confirmLabel: _pdFmt("pd_bundle_drop_button").title,
        });
        if (!ok) return;
        await handleDismissSingle(item, _pdFmt("pd_bundle_dismissed", { n: chNum }).title);
      });
      const accBtn = _pdCreateEl("button", "btn btn-primary", _pdFmt("pd_bundle_accept").title);
      accBtn.type = "button";
      accBtn.addEventListener("click", () => handleAcceptSingle(item, {}, false));
      act.appendChild(accBtn);
      act.appendChild(dropBtn);
      bodyEl.appendChild(act);
    } else if (item.kind === "core_draft") {
      const cObj = charById.get(Number(item.character_id)) || {};
      const tierLabel =
        { main: "Chính", support: "Phụ", extra: "Thoáng qua" }[cObj.tier] || "Phụ";
      const fieldsObj = payload.fields && typeof payload.fields === "object" ? payload.fields : {};
      const filled = Object.entries(fieldsObj).filter(([, v]) => String(v || "").trim());
      bodyEl.appendChild(
        _pdCreateEl(
          "p",
          "",
          _pdFmt("pd_core_draft_intro", {
            name: item.character_name || cObj.name || "",
            tier: tierLabel,
            act: payload.plot_unit_title || "hồi vừa xong",
            k: filled.length,
          }).title
        )
      );
      const dl = _pdCreateEl("dl", "kv tight");
      for (const [fk, fv] of filled.slice(0, 4)) {
        dl.appendChild(_pdCreateEl("dt", "", _pdCharFieldLabel(fk, cardSchema)));
        const dd = _pdCreateEl("dd", "");
        dd.appendChild(_pdCreateEl("span", "clamp", String(fv)));
        dl.appendChild(dd);
      }
      bodyEl.appendChild(dl);
      bodyEl.appendChild(
        _pdCreateEl("p", "note-s", _pdFmt("pd_core_draft_hint", { name: item.character_name || "" }).title)
      );
      const act = _pdCreateEl("div", "row-act");
      const dropBtn = _pdCreateEl("button", "btn", "Bỏ bản soạn sẵn…");
      dropBtn.type = "button";
      dropBtn.addEventListener("click", async () => {
        const name = item.character_name || cObj.name || "";
        const ok = await _uiConfirm({
          title: _pdFmt("core_draft_drop_title", { name }).title,
          body: _pdFmt("core_draft_drop_body").title,
          danger: true,
          confirmLabel: _pdFmt("core_draft_drop_button").title,
        });
        if (!ok) return;
        await handleDismissSingle(item, _pdFmt("core_draft_dropped").title);
      });
      const openBtn = _pdCreateEl("button", "btn btn-primary", _pdFmt("pd_core_draft_open").title);
      openBtn.type = "button";
      openBtn.addEventListener("click", () => {
        navigateTo(`#/world/characters/${item.character_id}/profile`);
      });
      act.appendChild(openBtn);
      act.appendChild(dropBtn);
      bodyEl.appendChild(act);
    } else if (item.kind === "character_new") {
      const dup = _pdFindSuspectedDup(item, characters);
      const others = characters.filter(
        (c) => Number(c.deleted || 0) === 0 && Number(c.id) !== Number(item.character_id)
      );
      const myName = payload.name || item.character_name || "";
      if (dup) {
        const dWrap = _pdCreateEl("div", "dup");
        if (typeof _uiCreateIcon === "function") dWrap.appendChild(_uiCreateIcon("i-warn", "ic ic-sm"));
        dWrap.appendChild(
          _pdCreateEl("span", "", _pdFmt("pd_new_dup", { other: dup.name, desc: "" }).title)
        );
        bodyEl.appendChild(dWrap);
      }
      const nameWarnings = Array.isArray(item.current && item.current.name_warnings) ? item.current.name_warnings : [];
      for (const nw of nameWarnings) {
        if (!nw || !nw.message) continue;
        const nwWrap = _pdCreateEl("div", "dup");
        if (typeof _uiCreateIcon === "function") nwWrap.appendChild(_uiCreateIcon("i-warn", "ic ic-sm"));
        nwWrap.appendChild(_pdCreateEl("span", "", String(nw.message)));
        bodyEl.appendChild(nwWrap);
      }
      if (payload.note) {
        const why = _pdCreateEl("p", "why");
        why.appendChild(_pdCreateEl("b", "", `${_pdFmt("prop_why").title} `));
        why.appendChild(document.createTextNode(payload.note));
        bodyEl.appendChild(why);
      }
      let choice = state.newChoices[item.id] || (dup ? "old" : "keep");
      let mergeTargetId = state.newTargets[item.id] || (dup ? Number(dup.id) : others[0] ? Number(others[0].id) : 0);
      let keepAlias = Boolean(state.newKeepAlias[item.id]);

      const group = _pdCreateEl("div", "pd-choices");
      group.setAttribute("role", "radiogroup");
      group.setAttribute("aria-label", `Xử lý ${myName}`);

      const targetWrap = _pdCreateEl("div", "pd-merge-target");
      const targetSel = document.createElement("select");
      targetSel.className = "select";
      targetSel.setAttribute("aria-label", "Chọn người để gộp vào");
      for (const o of others) {
        const opt = document.createElement("option");
        opt.value = String(o.id);
        opt.textContent = o.name;
        if (Number(o.id) === Number(mergeTargetId)) opt.selected = true;
        targetSel.appendChild(opt);
      }
      targetWrap.appendChild(targetSel);

      const aliasRow = _pdCreateEl("div", "pd-alias-row");
      const aliasLbl = _pdCreateEl("label", "check");
      const aliasCb = document.createElement("input");
      aliasCb.type = "checkbox";
      aliasCb.checked = keepAlias;
      aliasLbl.appendChild(aliasCb);
      const aliasTxt = document.createTextNode("");
      aliasLbl.appendChild(aliasTxt);
      aliasRow.appendChild(aliasLbl);
      aliasRow.appendChild(_pdInfoBtn("pd_keep_alias", "Giữ tên làm tên gọi khác"));

      const syncAliasText = () => {
        const tgt = charById.get(Number(mergeTargetId));
        const otherName = (tgt && tgt.name) || (dup && dup.name) || "";
        aliasTxt.nodeValue = _pdFmt("pd_new_alias_label", {
          name: myName,
          other: otherName,
        }).title;
        targetWrap.hidden = choice !== "old" || dup != null || others.length === 0;
        aliasRow.hidden = choice !== "old" || others.length === 0;
      };

      const optsDef = dup
        ? [
            ["old", _pdFmt("new_opt_old", { other: dup.name })],
            ["keep", _pdFmt("new_opt_keep")],
            ["del", _pdFmt("new_opt_delete")],
          ]
        : [
            ["keep", _pdFmt("new_opt_keep")],
            ["old", { title: "Là người đã có: chọn người để gộp vào", body: "" }],
            ["del", _pdFmt("new_opt_delete")],
          ];

      for (const [val, m] of optsDef) {
        const radio = document.createElement("input");
        radio.type = "radio";
        radio.name = `pd-choice-${item.id}`;
        radio.id = `pd-choice-${item.id}-${val}`;
        radio.checked = choice === val;
        radio.disabled = val === "old" && others.length === 0;
        radio.addEventListener("change", () => {
          choice = val;
          state.newChoices[item.id] = val;
          syncAliasText();
        });
        const text = _pdCreateEl("span", "", m.title, m.body ? _pdCreateEl("small", "", m.body) : null);
        group.appendChild(_pdCreateEl("label", "", radio, text));
      }
      targetSel.addEventListener("change", () => {
        mergeTargetId = Number(targetSel.value);
        state.newTargets[item.id] = mergeTargetId;
        syncAliasText();
      });
      aliasCb.addEventListener("change", () => {
        keepAlias = aliasCb.checked;
        state.newKeepAlias[item.id] = keepAlias;
      });
      syncAliasText();

      bodyEl.appendChild(group);
      bodyEl.appendChild(targetWrap);
      bodyEl.appendChild(aliasRow);

      const act = _pdCreateEl("div", "row-act");
      const openBtn = _pdCreateEl("button", "btn", "Mở thẻ");
      openBtn.type = "button";
      openBtn.addEventListener("click", () => navigateTo(`#/world/characters/${item.character_id}`));
      const doBtn = _pdCreateEl("button", "btn btn-primary", _pdFmt("pd_new_do").title);
      doBtn.type = "button";
      doBtn.addEventListener("click", async () => {
        if (choice === "del") {
          const ok = await _uiConfirm({
            title: _pdFmt("trash_title", { name: myName }).title,
            body: _pdFmt("new_opt_delete").title,
            danger: true,
            confirmLabel: "Xóa",
          });
          if (!ok) return;
          await handleDismissSingle(item, _pdFmt("new_done_delete", { name: myName }).title);
          return;
        }
        if (choice === "keep") {
          const kMsg = _pdFmt("new_done_keep", { name: myName, other: dup ? dup.name : "người cũ" });
          await handleAcceptSingle(item, {}, false, kMsg.title);
          return;
        }
        if (choice === "old") {
          const targetObj = charById.get(Number(mergeTargetId));
          const targetName = (targetObj && targetObj.name) || "";
          if (!mergeTargetId) return;
          const ok = await _uiConfirm({
            title: _pdFmt("merge_title", { name: myName }).title,
            body: _pdFmt("merge_warn", { name: myName }).title,
            danger: true,
            confirmLabel: _pdFmt("merge_button", { other: targetName }).title,
          });
          if (!ok) return;
          const msg = _pdFmt(keepAlias ? "pd_new_done_merge_alias" : "pd_new_done_merge", {
            name: myName,
            other: targetName,
          });
          await handleAcceptSingle(
            item,
            {
              merge_into_character_id: Number(mergeTargetId),
              keep_names_as_aliases: Boolean(keepAlias),
            },
            false,
            msg.title
          );
        }
      });
      act.appendChild(doBtn);
      act.appendChild(openBtn);
      bodyEl.appendChild(act);
    } else if (draft) {
      // Sửa rồi nhận: chữ gõ tới đâu cất tới đó, nên dựng lại màn hay đổi thẻ cũng không mất
      const inputs = {};
      const form = _pdCreateEl("div", "pd-edit-form");
      for (const [key, infoKey, value] of _pdGetEditFields(item)) {
        const label = UI_TEXT.info[infoKey][0];
        const ta = _pdCreateEl("textarea", "textarea autogrow");
        ta.id = `pe-${item.id}-${key}`;
        ta.value = draft[key] !== undefined ? draft[key] : String(value || "");
        ta.addEventListener("input", () => {
          draft[key] = ta.value;
          if (typeof _uiAutoGrowTextarea === "function") _uiAutoGrowTextarea(ta);
        });
        const lbl = _pdCreateEl("label", "", label);
        lbl.htmlFor = ta.id;
        inputs[key] = ta;
        form.appendChild(
          _pdCreateEl("div", "field", _pdCreateEl("div", "f-label", lbl, _pdInfoBtn(infoKey, label)), ta)
        );
      }
      bodyEl.appendChild(form);
      const saveBtn = _ktCreateButton("btn btn-primary", "Lưu và nhận", () => {
        const body = _pdDefaultAcceptBody(item);
        for (const [key, ta] of Object.entries(inputs)) body[key] = ta.value;
        handleAcceptSingle(item, body, true);
      });
      const cancelBtn = _ktCreateButton("btn", "Thôi", () => {
        delete state.editDrafts[Number(item.id)];
        ctx.rerender();
        ctx.focusPanel();
      });
      bodyEl.appendChild(_pdCreateEl("div", "row-act", saveBtn, cancelBtn));
    } else {
      const pair = _pdExtractBeforeAfter(item, cardSchema);
      const cmp = _pdCreateEl("div", "cmp");
      const colB = _pdCreateEl("div", "cmp-col");
      colB.appendChild(_pdCreateEl("span", "label-sm", _pdFmt("pd_before_label").title));
      colB.appendChild(
        _pdCreateEl("p", pair.before ? "" : "none", pair.before || _pdFmt("prop_before_none").title)
      );
      const colA = _pdCreateEl("div", "cmp-col after");
      colA.appendChild(_pdCreateEl("span", "label-sm", _pdFmt("pd_after_label").title));
      colA.appendChild(_pdCreateEl("p", "", pair.after || "—"));
      cmp.appendChild(colB);
      cmp.appendChild(colA);
      bodyEl.appendChild(cmp);

      if (payload.change_reason || payload.reason) {
        const why = _pdCreateEl("p", "why");
        why.appendChild(_pdCreateEl("b", "", `${_pdFmt("prop_why").title} `));
        why.appendChild(document.createTextNode(payload.change_reason || payload.reason));
        bodyEl.appendChild(why);
      }

      if (_pdIsCoreChangeStale(item)) {
        const fLbl = _pdCharFieldLabel(payload.field, cardSchema);
        const sMsg = _pdFmt("prop_stale", {
          time: typeof formatDateTimeVi === "function" ? formatDateTimeVi(item.created_at) : item.created_at,
          field: fLbl,
        });
        const warn = _pdCreateEl("div", "msg warn");
        if (typeof _uiCreateIcon === "function") warn.appendChild(_uiCreateIcon("i-warn", "ic"));
        const wBody = _pdCreateEl("div", "");
        wBody.appendChild(_pdCreateEl("div", "msg-t", sMsg.title));
        wBody.appendChild(document.createTextNode(`${sMsg.body || ""} `));
        const regenBtn = _pdCreateEl("button", "link", sMsg.button || "Soạn lại đề xuất");
        regenBtn.type = "button";
        regenBtn.addEventListener("click", async () => {
          regenBtn.disabled = true;
          try {
            await callApi(`/api/chapters/${state.chapterId}/update_state?ignore_checkpoint=true`, {
              method: "POST",
            });
            await ctx.reloadAll();
          } catch (err) {
            regenBtn.disabled = false;
            if (typeof showToast === "function") {
              showToast(_pdResolveErrorText(err, "er_unknown", { n: chNum }), true);
            }
          }
        });
        wBody.appendChild(regenBtn);
        warn.appendChild(wBody);
        bodyEl.appendChild(warn);
      }

      if (item.kind === "address_new" && state.bookId && item.character_id && payload.listener_character_id) {
        const refSlot = _pdCreateEl("div", "pd-addr-ref");
        bodyEl.appendChild(refSlot);
        (async () => {
          try {
            state.addressHints[item.id] ??= callApi(
              `/api/books/${state.bookId}/address_suggestions?speaker_character_id=${encodeURIComponent(item.character_id)}&listener_character_id=${encodeURIComponent(payload.listener_character_id)}&self_term=${encodeURIComponent(payload.self_term || "")}&listener_term=${encodeURIComponent(payload.listener_term || "")}`,
              { silentError: true }
            );
            const data = await state.addressHints[item.id];
            if (refSlot.isConnected === false || !data || typeof data !== "object" || data.in_reference === true) return;
            const avoidList = Array.isArray(data.avoid_matches) ? data.avoid_matches : [];
            for (const m of avoidList) {
              const row = _pdCreateEl("div", "msg warn");
              const lvl = _pdCreateEl("span", "lvl observe", "Nên xem");
              row.appendChild(lvl);
              row.appendChild(
                document.createTextNode(
                  ` Cách xưng gọi này nên tránh giữa ${m.speaker_label || ""} và ${m.listener_label || ""}: ${m.avoid_when || ""}`
                )
              );
              refSlot.appendChild(row);
            }
            if (typeof _buildAddressSuggestionBox === "function") {
              const sugBox = _buildAddressSuggestionBox({
                data,
                onUse: (sug, altSide, altTerm) => {
                  const prevDraft = state.editDrafts[Number(item.id)] || {};
                  const sameCode = prevDraft.appliedCode === sug.code;
                  let nextSelf = prevDraft.self_term !== undefined ? prevDraft.self_term : String(payload.self_term || "");
                  let nextList = prevDraft.listener_term !== undefined ? prevDraft.listener_term : String(payload.listener_term || "");
                  if (altSide === "self" && sameCode) {
                    nextSelf = String(altTerm || "");
                  } else if (altSide === "listener" && sameCode) {
                    nextList = String(altTerm || "");
                  } else {
                    nextSelf = altSide === "self" ? String(altTerm || "") : String(sug.self_term || "");
                    nextList = altSide === "listener" ? String(altTerm || "") : String(sug.listener_term || "");
                  }
                  state.editDrafts[Number(item.id)] = {
                    self_term: nextSelf,
                    listener_term: nextList,
                    appliedCode: sug.code,
                  };
                  ctx.rerender();
                  ctx.focusEdit(item.id);
                },
              });
              if (sugBox) refSlot.appendChild(sugBox);
            }
          } catch (_e) {
            // Không tra được bảng gợi ý thì thôi; lần mở sau tra lại
            delete state.addressHints[item.id];
          }
        })();
      }

      if (item.kind === "bond_new" && state.missingAddressPairs) {
        const aId = Number(payload.first_character_id);
        const bId = Number(payload.second_character_id);
        const keyAB = `${aId}:${bId}`;
        const keyBA = `${bId}:${aId}`;
        if (state.missingAddressPairs.has(keyAB) || state.missingAddressPairs.has(keyBA)) {
          const wMsg = _pdFmt("pd_bond_warn");
          const warn = _pdCreateEl("div", "msg");
          if (typeof _uiCreateIcon === "function") warn.appendChild(_uiCreateIcon("i-info", "ic"));
          const wBody = _pdCreateEl("div", "");
          wBody.appendChild(document.createTextNode(`${wMsg.title} `));
          const link = _pdCreateEl("button", "link", wMsg.button || "Mở Xưng hô");
          link.type = "button";
          link.addEventListener("click", () => navigateTo("#/world/characters/address"));
          wBody.appendChild(link);
          warn.appendChild(wBody);
          bodyEl.appendChild(warn);
        }
      }

      const act = _pdCreateEl(
        "div",
        "row-act",
        _ktCreateButton("btn btn-primary", "Nhận", () =>
          handleAcceptSingle(item, _pdDefaultAcceptBody(item), false)
        )
      );
      if (_EDITABLE_PROPOSAL_KINDS.has(item.kind)) {
        act.appendChild(
          _ktCreateButton("btn", "Sửa rồi nhận", () => {
            state.editDrafts[Number(item.id)] = {};
            ctx.rerender();
            ctx.focusEdit(item.id);
          })
        );
      }
      act.appendChild(_ktCreateButton("btn", "Bỏ qua", () => handleDismissSingle(item)));
      bodyEl.appendChild(act);
    }
    return bodyEl;
  };

  const renderRow = (item) => {
    const info = _pdFormatProposalHeading(item, headingCtx);
    const id = Number(item.id);
    const isOpen = state.openProposalId === id;
    const note = state.editDrafts[id]
      ? _pdFmt("ol_editing", { part: "đề xuất này" }).title
      : _pdIsCoreChangeStale(item)
        ? "Dựa trên bản cũ"
        : "";
    return _ktRenderRow({
      id: `pd-${id}`,
      cells: [
        _pdCreateEl("span", "kt-kind", info.kindText),
        _pdCreateEl(
          "span",
          "kt-row-t",
          _pdCreateEl("b", "", item.kind === "update_state_bundle" ? info.fullTitle : info.title),
          note ? _pdCreateEl("span", "tag warn", note) : null,
          !isOpen && info.sub ? _pdCreateEl("i", "", ` ${info.sub}`) : null
        ),
      ],
      body: isOpen ? renderBody(item) : null,
      onToggle: () => {
        state.openProposalId = isOpen ? null : id;
        ctx.rerender();
      },
      pick: state.isPickingProposals &&
        pickable.includes(item) && {
          checked: state.selectedProposalIds.has(id),
          label: info.fullTitle,
          onChange: (on) => {
            if (on) state.selectedProposalIds.add(id);
            else state.selectedProposalIds.delete(id);
            ctx.rerender();
          },
        },
    });
  };

  const renderRows = (items) => {
    const list = _pdCreateEl("ol", "kt-rows kt-rows-kind");
    for (const item of items) list.appendChild(renderRow(item));
    return list;
  };

  const openBatchDialog = () => {
    const selectedItems = pickable.filter((p) => state.selectedProposalIds.has(Number(p.id)));
    if (selectedItems.length === 0) return;
    const ul = _pdCreateEl("ul", "dlg-list");
    for (const p of selectedItems) {
      const pInfo = _pdFormatProposalHeading(p, headingCtx);
      const li = document.createElement("li");
      if (typeof _uiCreateIcon === "function") li.appendChild(_uiCreateIcon("i-check", "ic ic-sm"));
      const sp = document.createElement("span");
      sp.appendChild(_pdCreateEl("b", "", pInfo.kindText));
      sp.appendChild(document.createTextNode(`: ${pInfo.title}`));
      if (pInfo.sub) {
        sp.appendChild(document.createTextNode(" · "));
        sp.appendChild(_pdCreateEl("small", "", pInfo.sub));
      }
      li.appendChild(sp);
      li.appendChild(_pdCreateEl("span", ""));
      ul.appendChild(li);
    }
    const dlgBody = _pdCreateEl("div", "");
    dlgBody.appendChild(ul);
    dlgBody.appendChild(_pdCreateEl("p", "note-s", _pdFmt("pd_batch_note").title));

    let submitting = false;
    const confirmBatch = async () => {
      if (submitting) return;
      submitting = true;
      try {
        const itemsPayload = selectedItems.map((p) => ({
          proposal_id: Number(p.id),
          accept: _pdDefaultAcceptBody(p),
        }));
        const res = await callApi(`/api/chapters/${state.chapterId}/proposals/accept_batch`, {
          method: "POST",
          body: { items: itemsPayload },
          silentError: true,
        });
        state.selectedProposalIds.clear();
        state.isPickingProposals = false;
        state.openProposalId = undefined;
        for (const p of selectedItems) state.recentProposalIds.add(Number(p.id));
        if (res && Array.isArray(res.proposals)) {
          state.proposals = res.proposals;
        }
        const dMsg = _pdFmt("pd_batch_done", { k: selectedItems.length });
        if (typeof showToast === "function") {
          showToast(dMsg.title, {
            undoLabel: dMsg.button || "Xem Sổ đã đổi",
            onUndo: () => ctx.switchTab("ledger_changes"),
          });
        }
        await ctx.reloadAfterAccept();
        ctx.focusPanel();
      } catch (err) {
        const errData = (err && err.data && typeof err.data === "object") ? err.data : {};
        const failPid = errData.proposal_id != null ? errData.proposal_id : (err && err.proposal_id);
        const failItem = failPid
          ? selectedItems.find((p) => Number(p.id) === Number(failPid))
          : null;
        const failTitle = failItem
          ? _pdFormatProposalHeading(failItem, headingCtx).fullTitle
          : "mục đã chọn";
        const reasonText = _pdResolveErrorText(err, "er_unknown", { n: chNum });
        const fMsg = _pdFmt("pd_batch_failed", { item: failTitle, reason: reasonText });
        if (typeof showToast === "function") {
          showToast(`${fMsg.title} ${fMsg.body || ""}`.trim(), true);
        }
        if (failItem) {
          state.openProposalId = Number(failItem.id);
          ctx.rerender();
          ctx.focusPanel();
        }
      } finally {
        submitting = false;
      }
    };
    _uiOpenDialog({
      title: _pdFmt("pd_batch_title", { k: selectedItems.length }).title,
      infoKey: "kt_batch",
      bodyNode: dlgBody,
      actions: [
        {
          label: "Thôi",
          onClick: () => {
            if (typeof _uiCloseDialog === "function") _uiCloseDialog(true, true);
          },
        },
        {
          label: _pdFmt("pd_batch_button", { k: selectedItems.length }).title,
          primary: true,
          autofocus: true,
          onClick: () => {
            if (typeof _uiCloseDialog === "function") _uiCloseDialog(false, false);
            confirmBatch();
          },
        },
      ],
    });
  };

  const parts = [];
  const recent = [...state.recentProposalIds]
    .map((id) => state.proposals.find((p) => Number(p.id) === id && p.status !== "pending"))
    .filter(Boolean);
  if (recent.length > 0) {
    parts.push(
      _pdCreateEl(
        "ul",
        "kt-small-list pd-recent",
        ...recent.map((p) => _pdRenderHandledLine(p, headingCtx, state))
      )
    );
  }
  if (shown.length === 0) {
    parts.push(_uiRenderEmpty({ picture: "sun", title: _pdFmt("pd_empty", { n: chNum }).title }));
  }
  if (solo.length > 0) {
    parts.push(
      _pdCreateEl(
        "section",
        "kt-group",
        _pdCreateEl("header", "", _pdCreateEl("h2", "", _pdFmt("pd_solo_head", { k: solo.length }).title)),
        renderRows(solo)
      )
    );
  }
  if (many.length > 0) {
    const head = _pdCreateEl(
      "header",
      "",
      _pdCreateEl("h2", "", _pdFmt("pd_many_head", { k: many.length }).title),
      _pdInfoBtn("kt_batch", "Nhận nhiều mục một lần")
    );
    const group = _pdCreateEl("section", "kt-group", head);
    const k = state.selectedProposalIds.size;
    if (state.isPickingProposals) {
      const count = _pdCreateEl("span", "", _pdFmt("pd_selected", { k }).title);
      count.setAttribute("role", "status");
      const runBtn = _ktCreateButton("btn btn-primary", _pdFmt("pd_batch_button", { k }).title, openBatchDialog);
      runBtn.id = "pd-batch-run";
      runBtn.disabled = k === 0;
      const clearBtn = _ktCreateButton("btn", _pdFmt("pd_clear").title, () => {
        state.isPickingProposals = false;
        state.selectedProposalIds.clear();
        state.openProposalId = undefined;
        ctx.rerender();
        container.querySelector("#pd-pick-all").focus();
      });
      group.appendChild(
        _pdCreateEl("div", "kt-picks", count, _pdCreateEl("span", "spacer"), runBtn, clearBtn)
      );
    } else if (pickable.length > 0) {
      const pickBtn = _ktCreateButton("link", _pdFmt("pd_select_all", { k: pickable.length }).title, () =>
        ctx.pickAllProposals()
      );
      pickBtn.id = "pd-pick-all";
      head.appendChild(pickBtn);
    }
    group.appendChild(renderRows(many));
    parts.push(group);
  }
  if (shown.length > 0 && state.chapterOverview && state.chapterOverview.needs_resave) {
    parts.push(_pdCreateEl("p", "kt-foot", _pdFmt("pd_resave_note", { n: chNum }).title));
  }
  const older = state.proposals.filter((p) => p.status !== "pending" && !recent.includes(p));
  if (older.length > 0) {
    const labels = [
      ["accepted", "pd_tag_accepted"],
      ["dismissed", "pd_tag_skipped"],
    ]
      .map(([status, key]) => [_pdFmt(key).title, older.filter((p) => p.status === status).length])
      .filter(([, count]) => count > 0)
      .map(([label, count]) => `${label} (${count})`);
    parts.push(
      _ktCreateFold(
        state,
        "handled",
        labels.join(", "),
        _pdCreateEl("ul", "kt-small-list", ...older.map((p) => _pdRenderHandledLine(p, headingCtx, state)))
      )
    );
  }
  container.replaceChildren(...parts);
}
/* ==========================================================================
   findings_ledger.js — Thẻ con Sổ đã đổi và Hoàn tác cả lượt nhận (8b.7)
   ========================================================================== */

function _lgStripSubjectPrefix(rawLabel) {
  const s = String(rawLabel || "").trim();
  return s.replace(/^(Xưng hô|Thẻ đôi|Tuyến|Nợ|Địa điểm|Hồi):\s*/u, "");
}

function _lgGroupEntries(rows) {
  const list = Array.isArray(rows) ? rows : [];
  const entries = [];
  for (let i = 0; i < list.length; i += 1) {
    const cur = list[i];
    const nxt = i + 1 < list.length ? list[i + 1] : null;
    // Cặp sửa hồ sơ (character + character_core_version)
    if (
      nxt &&
      cur.target_table === "character" &&
      cur.action === "update" &&
      nxt.target_table === "character_core_version" &&
      nxt.action === "insert" &&
      Number(cur.undone) === Number(nxt.undone) &&
      (cur.proposal_id || null) === (nxt.proposal_id || null)
    ) {
      entries.push({ kind: "core_pair", row: cur, extraRow: nxt });
      i += 1;
      continue;
    }
    // Cặp đóng + mở (state_row, relation, address_term)
    if (
      nxt &&
      cur.action === "close" &&
      nxt.action === "insert" &&
      cur.target_table === nxt.target_table &&
      (cur.target_table === "state_row" ||
        cur.target_table === "relation" ||
        cur.target_table === "address_term") &&
      Number(cur.undone) === Number(nxt.undone)
    ) {
      const cObj = typeof _parseLedgerJson === "function" ? _parseLedgerJson(cur.after_json) || _parseLedgerJson(cur.before_json) : null;
      const nObj = typeof _parseLedgerJson === "function" ? _parseLedgerJson(nxt.after_json) || _parseLedgerJson(nxt.before_json) : null;
      const samePair =
        cur.target_table === "address_term"
          ? cObj && nObj && cObj.speaker_character_id === nObj.speaker_character_id && cObj.listener_character_id === nObj.listener_character_id
          : typeof _getLedgerPairKey === "function" &&
            _getLedgerPairKey(cur) !== null &&
            _getLedgerPairKey(cur) === _getLedgerPairKey(nxt);
      if (samePair) {
        entries.push({ kind: "pair", closeRow: cur, insertRow: nxt });
        i += 1;
        continue;
      }
    }
    // Gộp dòng thẻ đôi mới (character_pair + relation cùng proposal_id)
    if (cur.target_table === "character_pair" && cur.action === "insert" && cur.proposal_id != null) {
      const relRows = [];
      while (
        i + 1 < list.length &&
        list[i + 1].target_table === "relation" &&
        Number(list[i + 1].proposal_id) === Number(cur.proposal_id)
      ) {
        relRows.push(list[i + 1]);
        i += 1;
      }
      entries.push({ kind: "bond_group", row: cur, relRows });
      continue;
    }
    entries.push({ kind: "single", row: cur });
  }
  return entries;
}

function _lgBaseRow(entry) {
  if (entry.kind === "pair") return entry.insertRow;
  return entry.row;
}

function _lgAllRowsOfEntry(entry) {
  if (entry.kind === "pair") return [entry.closeRow, entry.insertRow];
  if (entry.kind === "core_pair") return [entry.row, entry.extraRow];
  if (entry.kind === "bond_group") return [entry.row, ...(entry.relRows || [])];
  return [entry.row];
}

function _lgTableTypeLabel(targetTable, cardSchema) {
  const map = {
    state_row: "Tình trạng",
    relation: "Quan hệ",
    character_goal: "Mục tiêu",
    character: "Hồ sơ",
    character_core_version: "Hồ sơ",
    address_term: "Xưng hô",
    foreshadow: "Chi tiết cần nhớ",
    foreshadow_event: "Chi tiết cần nhớ",
    plot_thread: "Tuyến truyện",
    character_knowledge: "Ai biết gì",
    lore_entry: "Địa điểm",
    plot_unit: "Hồi",
    character_pair: "Thẻ đôi",
  };
  return map[targetTable] || _getLedgerTableLabel(targetTable, cardSchema);
}

/**
 * Một dòng sổ thành chữ cho tác giả: mục nào (about), trước là gì, sau là gì.
 * Tên người ở hai đầu lấy từ subject_label ("Hạnh → Thành"), nên người đã gộp hay đã xóa vẫn có tên.
 */
function _lgDescribeEntry(entry, state) {
  const base = _lgBaseRow(entry);
  const schema = state.cardSchema || {};
  const before = _parseLedgerJson((entry.closeRow || base).before_json) || {};
  const after = _parseLedgerJson(base.after_json) || {};
  const subject = _lgStripSubjectPrefix(base.subject_label);
  const other = subject.split(/ → | — /)[1];
  const withOther = other ? `với ${other}` : "";
  const dropped = "Bỏ";
  // Dòng chỉ đóng mục cũ thì phía sau là "Bỏ"
  const change = (about, read) => ({
    about,
    before: Object.keys(before).length > 0 ? read(before) : "",
    after: base.action === "close" ? dropped : read(after),
  });
  const atChapter = (label, chapter) => (chapter ? `${label} ở chương ${chapter}` : label);

  switch (base.target_table) {
    case "state_row": {
      const key = after.attr_key || before.attr_key || "";
      return change(((schema.state && schema.state.attrs) || {})[key] || key, (o) => o.value || "");
    }
    case "relation":
      return change(withOther, (o) => String(o.note || "").trim());
    case "address_term":
      return change(withOther, (o) => `xưng “${o.self_term || ""}”, gọi “${o.listener_term || ""}”`);
    case "character_pair":
      return {
        about: withOther,
        before: "",
        // Thẻ đôi chưa ghi chuyện cũ thì kể thái độ đi kèm
        after:
          after.shared_history ||
          _lgAllRowsOfEntry(entry)
            .slice(1)
            .map((r) => `${_lgStripSubjectPrefix(r.subject_label)}: ${(_parseLedgerJson(r.after_json) || {}).note || "(trống)"}`)
            .join("; "),
      };
    case "character_goal":
      return base.action === "close"
        ? {
            about: "",
            before: before.content || "",
            after: ((schema.goal && schema.goal.status_labels) || {})[after.status] || dropped,
          }
        : { about: "", before: "", after: after.content || "" };
    case "character_knowledge": {
      const fact = state.storyFacts.find((f) => Number(f.id) === Number(after.story_fact_id));
      return {
        about: (fact && fact.label) || "",
        before: "",
        after: [_SF_HOW_LABELS[after.how], after.belief_text].filter(Boolean).join(": "),
      };
    }
    case "character": {
      if (after.core_field || before.core_field) {
        const key = after.core_field || before.core_field;
        return change(_pdCharFieldLabel(key, schema), (o) => o.value || "");
      }
      if (after.merged_into_character_id) {
        const target = state.characters.find((c) => Number(c.id) === Number(after.merged_into_character_id));
        const merged = { name: subject, other: target ? target.name : "" };
        return { about: "", before: "", after: _uiGetMessage("pd_new_done_merge", merged).title };
      }
      const names = (o) => [].concat(_parseLedgerJson(o.aliases) || o.aliases || []).join(", ");
      return change("Tên gọi khác", names);
    }
    case "foreshadow": {
      if (base.action === "insert") return { about: subject, before: "", after: after.content || "" };
      const status = {
        dropped: "Bỏ khỏi danh sách cần nhớ",
        resolved: atChapter("Đã giải", after.resolved_chapter_number),
      }[after.status];
      return { about: subject, before: "", after: status || after.content || "" };
    }
    case "foreshadow_event":
      return {
        about: subject,
        before: "",
        after: [FORESHADOW_EVENT_ACTION_LABELS[after.action], after.quote && `“${after.quote}”`]
          .filter(Boolean)
          .join(": "),
      };
    case "plot_thread":
      return {
        about: subject,
        before: "",
        after:
          after.status === "done"
            ? atChapter("Đóng", after.closed_chapter_number)
            : atChapter(FORESHADOW_EVENT_ACTION_LABELS.mention, after.last_progress_chapter_number),
      };
    case "plot_unit":
      return { about: subject, before: "", after: "Đóng hồi" };
    case "lore_entry":
      return { about: subject, before: "", after: after.content || "" };
    default:
      return { about: subject, before: "", after: "" };
  }
}

/** Người chủ của dòng; chi tiết cần nhớ, tuyến, địa điểm là việc chung của truyện. */
function _lgOwnerId(row) {
  if (row.target_table === "foreshadow" || row.target_table === "foreshadow_event") return null;
  return (Array.isArray(row.character_ids) && row.character_ids[0]) || null;
}

function _lgOwnerName(row) {
  return _lgStripSubjectPrefix(row.subject_label).split(/ → | — /)[0];
}

function _lgRenderEntry(entry, ctx) {
  const { state } = ctx;
  const base = _lgBaseRow(entry);
  const rows = _lgAllRowsOfEntry(entry);
  const isUndone = rows.every((r) => Number(r.undone) === 1);
  const locked = rows.find((r) => Number(r.undone) === 0 && r.undo_locked);
  const type = _lgTableTypeLabel(base.target_table, state.cardSchema);
  const info = _lgDescribeEntry(entry, state);

  const change = _pdCreateEl("div", "kt-chg");
  if (info.before) {
    change.appendChild(_pdCreateEl("span", "", info.before));
    change.appendChild(_uiCreateIcon("i-chev", "ic ic-sm"));
  }
  change.appendChild(_pdCreateEl("b", "", info.after || "(trống)"));

  let action = null;
  if (isUndone) {
    action = _pdCreateEl("small", "kt-undo", _uiGetMessage("lg_undone_row").title);
  } else if (locked) {
    change.appendChild(
      _pdCreateEl(
        "small",
        "",
        _uiGetMessage(locked.undo_lock_reason === "author_edit" ? "lg_locked_note" : "lg_locked_note_later").title
      )
    );
  } else {
    action = _ktCreateButton("link kt-undo", _uiGetMessage("lg_undo").title, async () => {
      action.disabled = true;
      try {
        await callApi(`/api/ledger_changes/${base.id}/undo`, { method: "POST", silentError: true });
      } catch (err) {
        action.disabled = false;
        showToast(_uiGetUserErrorText(err, "lg_locked"), true);
        return;
      }
      showToast(_uiGetMessage("lg_undone").title);
      await ctx.reloadAll();
      ctx.focusPanel();
    });
    action.setAttribute(
      "aria-label",
      ["Hoàn tác", [_lgOwnerId(base) ? _lgOwnerName(base) : "", type, info.about].filter(Boolean).join(", ")].join(": ")
    );
  }
  return _pdCreateEl(
    "li",
    isUndone ? "is-undone" : "",
    _pdCreateEl(
      "div",
      "kt-what",
      _pdCreateEl("b", "", info.about || type),
      info.about ? _pdCreateEl("small", "", type) : null
    ),
    change,
    action
  );
}

/** Hoàn tác cả một lượt nhận; rows là mọi dòng của lượt, kể cả dòng đang bị lọc. */
function _lgOpenUndoBatchDialog({ batchId, rows, count, time }, ctx) {
  const undoBatch = async () => {
    let res = null;
    try {
      res = (await callApi(`/api/accept_batches/${batchId}/undo`, { method: "POST", silentError: true })) || {};
    } catch (err) {
      showToast(_uiGetUserErrorText(err, "lg_locked"), true);
      return;
    }
    const undone = res.undone_proposal_ids || [];
    const kept = res.kept_proposal_ids || [];
    const nameOf = (pid) => {
      const row = rows.find((r) => Number(r.proposal_id) === Number(pid));
      return (row && _lgStripSubjectPrefix(row.subject_label)) || `#${pid}`;
    };
    const key =
      undone.length === 0 ? "lg_undo_batch_blocked" : kept.length > 0 ? "lg_undo_batch_partial" : "lg_undo_batch_done";
    const m = _uiGetMessage(key, {
      k: undone.length,
      t: undone.length + kept.length,
      list: kept.map(nameOf).join(", "),
    });
    showToast(`${m.title} ${m.body || ""}`.trim(), undone.length === 0);
    await ctx.reloadAll();
    ctx.focusPanel();
  };
  const body = _uiGetMessage("lg_undo_batch_body", { time });
  _uiOpenDialog({
    title: _uiGetMessage("lg_undo_batch_title", { k: count }).title,
    bodyNode: _pdCreateEl("p", "", `${body.title} ${body.body}`),
    actions: [
      { label: "Thôi", onClick: () => _uiCloseDialog(true, true) },
      {
        label: "Hoàn tác cả lượt",
        primary: true,
        autofocus: true,
        onClick: () => {
          _uiCloseDialog(false, false);
          undoBatch();
        },
      },
    ],
  });
}

/** Các đợt ghi sổ của chương: từng lượt nhận nhiều mục, nhận từng mục, nhận gói, AI tự ghi. */
function _lgSplitRounds(rows, chapterNumber) {
  const say = (key, params) => _uiGetMessage(key, { n: chapterNumber, ...params });
  const rounds = [];
  const batches = new Map();
  for (const r of rows) {
    if (r.change_group !== "batch" || r.accept_batch_id == null) continue;
    const id = Number(r.accept_batch_id);
    if (!batches.has(id)) batches.set(id, []);
    batches.get(id).push(r);
  }
  for (const [batchId, own] of [...batches].sort((a, b) => b[0] - a[0])) {
    const time = _formatUpdateStateTime(own[0].accept_batch_created_at || own[0].created_at);
    const count = new Set(own.map((r) => r.proposal_id).filter((id) => id != null)).size;
    rounds.push({ rows: own, batchId, count, time, head: say("lg_batch_head", { k: count, time }) });
  }
  for (const [group, key] of [["single", "lg_single_head"], ["bundle", "lg_bundle_head"], ["ai_update", "lg_ai_head"]]) {
    const own = rows.filter((r) => r.change_group === group);
    if (own.length === 0) continue;
    const time = _formatUpdateStateTime(own[0].created_at);
    rounds.push({ rows: own, time, head: say(key, { time, k: _lgGroupEntries(own).length }) });
  }
  return rounds;
}

function _lgRenderRound(round, ctx) {
  const personId = Number(ctx.state.filterCharacterId) || null;
  const shown = personId ? round.rows.filter((r) => (r.character_ids || []).includes(personId)) : round.rows;
  const entries = _lgGroupEntries(shown);
  if (entries.length === 0) return null;
  const total = _lgGroupEntries(round.rows).length;
  const note = entries.length < total ? `lúc ${round.time} · ${entries.length} trong ${total} dòng` : round.head.body;

  let undoBtn = null;
  const active = round.rows.filter((r) => Number(r.undone) === 0);
  if (round.batchId && active.length > 0) {
    const isBlocked = active.every((r) => r.undo_locked);
    const blocked = _uiGetMessage("lg_undo_batch_blocked");
    undoBtn = _ktCreateButton("btn btn-sm", round.head.button, () => {
      if (isBlocked) showToast(`${blocked.title} ${blocked.body}`, true);
      else _lgOpenUndoBatchDialog(round, ctx);
    });
    if (isBlocked) {
      undoBtn.setAttribute("aria-disabled", "true");
      undoBtn.title = blocked.title;
    }
  }

  // Gom theo người, giữ thứ tự ghi sổ; việc chung của truyện đứng cuối
  const people = new Map();
  for (const entry of entries) {
    const base = _lgBaseRow(entry);
    const owner = _lgOwnerId(base);
    if (!people.has(owner)) people.set(owner, { name: owner && _lgOwnerName(base), entries: [] });
    people.get(owner).entries.push(entry);
  }
  const groups = [...people].sort(([a], [b]) => (a === null) - (b === null)).map(([, group]) => group);
  return _pdCreateEl(
    "section",
    "kt-group",
    _pdCreateEl(
      "header",
      "",
      _pdCreateEl("h2", "", round.head.title),
      note ? _pdCreateEl("small", "", note) : null,
      undoBtn
    ),
    ...groups.map((group) =>
      _pdCreateEl(
        "div",
        "kt-who",
        _pdCreateEl("h3", "", group.name || _uiGetMessage("lc_shared").title),
        _pdCreateEl("ul", "", ...group.entries.map((entry) => _lgRenderEntry(entry, ctx)))
      )
    )
  );
}

function _lgRenderLedgerPanel(container, ctx) {
  const { state } = ctx;
  const n = state.chapterNumber;
  const rows = state.ledgerChanges;

  if (rows.length === 0) {
    let key = "lg_empty";
    let onClick = null;
    if (state.proposals.some((p) => p.kind === "update_state_bundle" && p.status === "pending")) {
      key = "lg_bundle_waiting";
      onClick = () => ctx.switchTab("pending");
    } else if (!state.updateStateStep) {
      key = "lg_no_update";
      onClick = () => navigateTo(`#/chapters/${state.chapterId}/edit`);
    }
    const m = _uiGetMessage(key, { n });
    container.replaceChildren(
      _uiRenderEmpty({
        picture: "lotus",
        title: m.title,
        body: m.body,
        buttonLabel: onClick && m.button,
        onButton: onClick,
      })
    );
    return;
  }

  // Lọc theo người: người đang lọc luôn có trong ô chọn, kể cả khi chương này không đổi gì của họ
  const personId = Number(state.filterCharacterId) || null;
  const ids = new Set(rows.flatMap((r) => r.character_ids || []));
  if (personId) ids.add(personId);
  const select = _pdCreateEl("select", "select");
  select.id = "kt-lg-filter";
  const addOption = (value, label) => {
    const option = _pdCreateEl("option", "", label);
    option.value = value;
    select.appendChild(option);
  };
  addOption("", _uiGetMessage("lc_filter_all").title);
  for (const c of state.characters) if (ids.has(Number(c.id))) addOption(String(c.id), c.name);
  select.value = personId ? String(personId) : "";
  select.addEventListener("change", () => ctx.switchTab("ledger_changes", select.value || null));

  const review = String((state.updateStateStep && state.updateStateStep.review) || "").trim();
  const reviewHead = _uiGetMessage("lg_review_head");
  const rounds = _lgSplitRounds(rows, n)
    .map((round) => _lgRenderRound(round, ctx))
    .filter(Boolean);
  if (rounds.length === 0) {
    const m = _uiGetMessage("lg_filter", { name: select.selectedOptions?.[0]?.textContent || "" });
    rounds.push(
      _uiRenderEmpty({
        picture: "lotus",
        title: _uiGetMessage("lg_empty").title,
        body: m.title,
        buttonLabel: m.button,
        onButton: () => ctx.switchTab("ledger_changes"),
      })
    );
  }
  container.replaceChildren(
    _pdCreateEl(
      "div",
      "kt-top",
      _pdCreateEl("label", "", `${_uiGetMessage("lc_filter").title} `, select),
      _pdInfoBtn("kt_ledger", "Sổ đã đổi")
    ),
    ...(review ? [_ktCreateFold(state, "review", reviewHead.title, _pdRenderReviewParagraphs(review))] : []),
    ...rounds
  );
}
/* ==========================================================================
   findings_compare.js — Thẻ con So hai bản, trả từng đoạn và dùng lại bản trước (8b.7)
   ========================================================================== */

function _cmpRenderSegments(container, segs) {
  for (const seg of Array.isArray(segs) ? segs : []) {
    const text = String(seg.text || "");
    if (seg.op === "delete") {
      const del = document.createElement("del");
      del.className = "d-cut";
      del.textContent = text;
      container.appendChild(del);
    } else if (seg.op === "insert") {
      const ins = document.createElement("ins");
      ins.className = "d-add";
      ins.textContent = text;
      container.appendChild(ins);
    } else {
      container.appendChild(document.createTextNode(text));
    }
  }
}

function _cmpSummarizeBlocks(blocks) {
  let changed = 0;
  let added = 0;
  let deleted = 0;
  for (const b of Array.isArray(blocks) ? blocks : []) {
    if (b.kind === "replace") changed += 1;
    else if (b.kind === "insert") added += 1;
    else if (b.kind === "delete") deleted += 1;
  }
  return { changed, added, deleted };
}

function _cmpComputeRevertedText(diff, blockIndex) {
  const beforeDoc = _splitPaperDocument(diff.before_text || "");
  const afterDoc = _splitPaperDocument(diff.after_text || "");
  const blocks = diff.blocks || [];

  let lStart = 0;
  let rStart = 0;
  for (let i = 0; i < blockIndex; i += 1) {
    const b = blocks[i];
    lStart += Array.isArray(b.left_paragraphs) ? b.left_paragraphs.length : 0;
    rStart += Array.isArray(b.right_paragraphs) ? b.right_paragraphs.length : 0;
  }
  const target = blocks[blockIndex];
  const lCount = Array.isArray(target.left_paragraphs) ? target.left_paragraphs.length : 0;
  const rCount = Array.isArray(target.right_paragraphs) ? target.right_paragraphs.length : 0;

  const replacementParas = beforeDoc.isEmptyDoc && lCount === 0
    ? []
    : beforeDoc.paras.slice(lStart, lStart + lCount);
  const replacementSeps = replacementParas.length > 1
    ? beforeDoc.seps.slice(lStart, lStart + replacementParas.length - 1)
    : [];

  const nextParas = [
    ...afterDoc.paras.slice(0, rStart),
    ...replacementParas,
    ...afterDoc.paras.slice(rStart + rCount),
  ];

  // Dựng lại seps giữ nguyên từng ký tự phân cách ngoài vùng thay
  const nextSeps = [];
  if (nextParas.length > 1) {
    const rightTailStart = rStart + rCount;
    const leftSeps = afterDoc.seps.slice(0, Math.max(0, rStart - 1));
    const rightSeps =
      rightTailStart < afterDoc.paras.length
        ? rightTailStart === 0
          ? afterDoc.seps.slice(0)
          : afterDoc.seps.slice(rightTailStart)
        : [];
    const sepBefore =
      rStart > 0 && replacementParas.length > 0
        ? afterDoc.seps[rStart - 1] !== undefined
          ? afterDoc.seps[rStart - 1]
          : "\n\n"
        : null;
    const sepAfter =
      replacementParas.length > 0 && rightTailStart < afterDoc.paras.length
        ? rCount === 0
          ? beforeDoc.seps[lStart + lCount - 1] !== undefined
            ? beforeDoc.seps[lStart + lCount - 1]
            : "\n\n"
          : afterDoc.seps[rightTailStart - 1] !== undefined
            ? afterDoc.seps[rightTailStart - 1]
            : "\n\n"
        : null;
    const bridgeSep =
      replacementParas.length === 0 && rStart > 0 && rightTailStart < afterDoc.paras.length
        ? afterDoc.seps[rStart - 1] !== undefined
          ? afterDoc.seps[rStart - 1]
          : "\n\n"
        : null;

    nextSeps.push(...leftSeps);
    if (sepBefore !== null) nextSeps.push(sepBefore);
    nextSeps.push(...replacementSeps);
    if (sepAfter !== null) nextSeps.push(sepAfter);
    if (bridgeSep !== null) nextSeps.push(bridgeSep);
    nextSeps.push(...rightSeps);
  }

  return _joinPaperDocument({
    isEmptyDoc: nextParas.length === 0,
    leadingSep: afterDoc.leadingSep,
    paras: nextParas,
    seps: nextSeps,
    trailingSep: afterDoc.trailingSep,
  });
}

/** Chữ của một đoạn, để làm dòng ngữ cảnh. */
function _cmpPlainText(segs) {
  return segs.map((seg) => String(seg.text || "")).join("");
}

/** Số đoạn theo bản đang dùng; chỗ đổi gồm nhiều đoạn liền nhau thì ghi khoảng. */
function _cmpRange(row) {
  return row.count > 1 ? `${row.start}–${row.start + row.count - 1}` : String(row.start);
}

function _cmpRowTitle(row) {
  if (row.block.kind === "insert") return _uiGetMessage("cmp_para_added", { p: _cmpRange(row) }).title;
  if (row.block.kind !== "delete") return `Đoạn ${_cmpRange(row)}`;
  // Đoạn bị bỏ ở ngay đầu chương thì không đứng sau đoạn nào
  return row.start > 1 ? _uiGetMessage("cmp_para_dropped", { p: row.start - 1 }).title : "Đoạn bị bỏ";
}

function _cmpRenderSides({ block }) {
  const side = (title, paragraphs) => {
    const col = _pdCreateEl("div", "", _pdCreateEl("small", "", title));
    for (const segs of paragraphs) {
      const p = _pdCreateEl("p");
      _cmpRenderSegments(p, segs);
      col.appendChild(p);
    }
    if (paragraphs.length === 0) col.appendChild(_pdCreateEl("p", "none", _uiGetMessage("cmp_para_none").title));
    return col;
  };
  return _pdCreateEl(
    "div",
    "kt-sides",
    side("Trước khi sửa văn", block.left_paragraphs || []),
    side("Sau khi sửa văn", block.right_paragraphs || [])
  );
}

function _cmpRenderComparePanel(container, ctx) {
  const { state } = ctx;
  const n = state.chapterNumber;
  const rv = state.compareRefineView || {};
  const { diff, current_chapter_version: curVer, previous_chapter_version: prevVer } = rv;
  if (!diff || !prevVer || !curVer) {
    const m = _uiGetMessage(state.hasOpenRefineUnresolved ? "cmp_no_refine_failed" : "cmp_no_refine", { n });
    container.replaceChildren(_uiRenderEmpty({ picture: "boat", title: m.title, body: m.body }));
    return;
  }

  let start = 1;
  const rows = (diff.blocks || []).map((block, index) => {
    const row = { block, index, start, count: (block.right_paragraphs || []).length };
    start += row.count;
    return row;
  });
  const changes = rows.filter((row) => row.block.kind !== "equal");
  state.compareAt = Math.max(0, Math.min(state.compareAt, changes.length - 1));
  const at = state.compareAt;
  const isOneByOne = state.compareMode === "changed" && changes.length > 0;

  /** Đổi chữ chương rồi tải lại; Hoàn tác đưa về đúng bản và đúng chỗ vừa rồi. btn là nút vừa bấm. */
  const saveVersion = async (path, body, msg, btn) => {
    if (state.isSavingVersion) return;
    state.isSavingVersion = true;
    const label = btn.textContent;
    const setSaving = (isSaving) => {
      container.querySelectorAll("[data-saves]").forEach((el) => {
        el.disabled = isSaving;
      });
      btn.textContent = isSaving ? "Đang lưu…" : label;
    };
    setSaving(true);
    const base = `/api/chapters/${state.chapterId}/chapter_versions`;
    const post = async (url, payload) => {
      try {
        return (await callApi(url, { method: "POST", ...(payload ? { body: payload } : {}), silentError: true })) || {};
      } catch (err) {
        showToast(_uiGetUserErrorText(err, "er_unknown"), true);
        return null;
      }
    };
    const refresh = async () => {
      await ctx.reloadAll();
      ctx.focusPanel();
    };
    const saved = await post(`${base}${path}`, body);
    if (saved) {
      showToast([msg.title, saved.ledger_notice].filter(Boolean).join(" "), {
        undoLabel: msg.button,
        onUndo: async () => {
          if (!(await post(`${base}/${curVer.id}/restore`))) return;
          state.compareAt = at;
          await refresh();
        },
      });
      await refresh();
    } else {
      setSaving(false);
      btn.focus({ preventScroll: true });
    }
    state.isSavingVersion = false;
  };

  const createSaveButton = (cls, label, onClick) => {
    const btn = _ktCreateButton(cls, label, () => onClick(btn));
    btn.dataset.saves = "";
    return btn;
  };

  const createRevertButton = (row) =>
    createSaveButton("btn", _uiGetMessage(row.block.kind === "insert" ? "cmp_drop_added" : "cmp_revert").title, (btn) =>
      saveVersion(
        "",
        { content: _cmpComputeRevertedText(diff, row.index), base_chapter_version_id: curVer.id },
        _uiGetMessage("cmp_reverted", { p: _cmpRange(row) }),
        btn
      )
    );

  const openRestoreDialog = (btn) => {
    const body = _uiGetMessage("cmp_restore_body", { n, time: _formatUpdateStateTime(prevVer.created_at) });
    _uiOpenDialog({
      title: _uiGetMessage("cmp_restore_title").title,
      bodyNode: _pdCreateEl("p", "", `${body.title} ${body.body}`),
      actions: [
        { label: "Thôi", onClick: () => _uiCloseDialog(true, true) },
        {
          label: _uiGetMessage("cmp_restore").title,
          primary: true,
          autofocus: true,
          onClick: () => {
            _uiCloseDialog(false, false);
            saveVersion(`/${prevVer.id}/restore`, null, _uiGetMessage("cmp_restored"), btn);
          },
        },
      ],
    });
  };

  // 1. Tóm tắt hai bản
  const counts = _cmpSummarizeBlocks(diff.blocks);
  const rate = (stat) =>
    _uiGetMessage("kt_density", {
      b: stat ? _formatRateNumber(stat.block_per_1000) : "—",
      o: stat ? _formatRateNumber(stat.observe_per_1000) : "—",
    }).title;
  const summary = _uiGetMessage("cmp_summary", { c: counts.changed, a: counts.added, d: counts.deleted }).title;
  const top = _pdCreateEl(
    "div",
    "kt-top",
    _pdCreateEl(
      "p",
      "",
      `${summary}. Trước: ${rate(rv.previous_stat)}. Sau: ${rate(rv.current_stat)}. `,
      _pdInfoBtn("kt_cmp", "So hai bản")
    )
  );

  // 2. Cách xem, dùng lại cả bản trước
  const modes = _pdCreateEl("div", "filter");
  modes.setAttribute("role", "group");
  modes.setAttribute("aria-label", "Cách xem");
  for (const [mode, label] of [
    ["changed", _uiGetMessage("cmp_by_change").title],
    ["all", "Cả chương"],
  ]) {
    const btn = _ktCreateButton("", label, () => {
      state.compareMode = mode;
      ctx.rerender();
    });
    btn.id = `kt-cmp-${mode}`;
    btn.disabled = changes.length === 0;
    btn.setAttribute("aria-pressed", String(isOneByOne === (mode === "changed")));
    modes.appendChild(btn);
  }
  const bar = _pdCreateEl(
    "div",
    "kt-cmp-bar",
    modes,
    createSaveButton("link", `${_uiGetMessage("cmp_restore").title}…`, openRestoreDialog)
  );
  container.replaceChildren(
    top,
    bar,
    isOneByOne ? renderOne(changes[at]) : renderAll()
  );

  function go(step) {
    state.compareAt = at + step;
    ctx.rerender();
    // Tới chỗ đầu hay cuối thì nút vừa bấm bị khóa: đưa con trỏ về tên chỗ đổi
    if (document.activeElement === document.body) container.querySelector("h2")?.focus({ preventScroll: true });
  }

  // 3a. Mỗi lúc một chỗ đổi, kèm đoạn liền trước và liền sau để giữ mạch đọc
  function renderOne(row) {
    const title = _pdCreateEl("h2", "", _cmpRowTitle(row));
    title.tabIndex = -1;
    const position = _pdCreateEl("small", "", _uiGetMessage("cmp_position", { i: at + 1, k: changes.length }).title);
    position.setAttribute("role", "status");
    const prevBtn = _ktCreateButton("btn", "", () => go(-1));
    prevBtn.id = "kt-cmp-prev";
    prevBtn.disabled = at === 0;
    prevBtn.setAttribute("aria-label", _uiGetMessage("cmp_prev").title);
    prevBtn.appendChild(_uiCreateIcon("i-left", "ic ic-sm"));
    const nextBtn = _ktCreateButton("btn", _uiGetMessage("cmp_next").title, () => go(1));
    nextBtn.id = "kt-cmp-next";
    nextBtn.disabled = at === changes.length - 1;
    nextBtn.appendChild(_uiCreateIcon("i-chev", "ic ic-sm"));

    const track = _pdCreateEl("div", "kt-track");
    track.setAttribute("aria-hidden", "true");
    for (const r of rows) {
      const cls = r === row ? "is-now" : r.block.kind === "equal" ? "" : "is-changed";
      for (let i = 0; i < (cls ? 1 : r.count); i += 1) track.appendChild(_pdCreateEl("i", cls));
    }

    const withText = (r) => r.count > 0;
    const before = rows.slice(0, row.index).filter(withText).at(-1);
    const after = rows.slice(row.index + 1).find(withText);
    const hint = _uiGetMessage("cmp_hint");
    return _pdCreateEl(
      "section",
      "kt-cmp-one",
      _pdCreateEl("header", "", title, position, prevBtn, nextBtn),
      track,
      before ? _pdCreateEl("p", "kt-near", _cmpPlainText(before.block.right_paragraphs.at(-1))) : null,
      _cmpRenderSides(row),
      after ? _pdCreateEl("p", "kt-near", _cmpPlainText(after.block.right_paragraphs[0])) : null,
      _pdCreateEl("div", "row-act", createRevertButton(row)),
      _pdCreateEl("p", "note-s", `${hint.title} ${hint.body}`)
    );
  }

  // 3b. Cả chương: chỗ đổi mở sẵn, các đoạn giống nhau gập lại
  function renderAll() {
    const list = _pdCreateEl("ol", "kt-cmp-all");
    let same = [];
    const flushSame = () => {
      if (same.length === 0) return;
      const paragraphs = same.flatMap((r) => r.block.right_paragraphs);
      const key = `same-${same[0].start}`;
      const range = `đoạn ${_cmpRange({ start: same[0].start, count: paragraphs.length })}`;
      const [gap, hint] = _uiGetMessage("cmp_gap", { k: paragraphs.length, range }).title.split(/(?<=\.) /);
      list.appendChild(
        _pdCreateEl(
          "li",
          "",
          _ktCreateFold(
            state,
            key,
            _pdCreateEl("span", "", `${gap} `, _pdCreateEl("span", "kt-when-closed", hint)),
            ...paragraphs.map((segs) => _pdCreateEl("p", "", _cmpPlainText(segs)))
          )
        )
      );
      same = [];
    };
    for (const row of rows) {
      if (row.block.kind === "equal") {
        same.push(row);
        continue;
      }
      flushSame();
      list.appendChild(
        _pdCreateEl(
          "li",
          "",
          _pdCreateEl("header", "", _pdCreateEl("h3", "", _cmpRowTitle(row)), createRevertButton(row)),
          _cmpRenderSides(row)
        )
      );
    }
    flushSame();
    return list;
  }
}
